#!/usr/bin/env python3
"""Print the closing summary of a run.

    finish.py [--plan PLAN] [--ledger .superlite/progress.md] [--log .superlite/incidents.jsonl] [--trailer "Key: value"]...

Collects, from the progress ledger, every `Ruling:` line (in order), the
commits and the run's test result (the last `tests full` line that is not a recorded one, else the newest line; a newer run, a recorded one too, prints beside it with the commits made after the full run, #498, #593), plus the open incidents from the log. Open means what the
review packet counts: an incident on a file no longer on disk (inside a git checkout) or at a location a ledger `Ruling:` names, a location whose newest entry is resolved, and a test-failure the newest
covering test summary shows green (a later full run covers every run_tests failure) or a run_tests test-failure whose test file changed after it was logged (as `sl incident resolve` rules, #1775), are not open.
Ledger and log default to the run folder of `--plan` once it holds a run (else the session's run, #178). The
superlite-side stops of the run (guard blocks and rewrites, guard errors, test runs with no result, commit scope
blocks) print as one line, `superlite stops this run: N kind (tool), ...`, and each is also logged as an `auto`
feedback entry (`feedback.add_auto`; a failure to write feedback never fails finish, #140).
A task held by `sl hold` (and not committed) is listed with its reason.
The output ends with the takeover hint (only when another live session owns the run) and then the last line,
`next: sl orchestrator end [--plan PLAN]` (#497): the guard blocks every edit until it runs, a merge-conflict fix too.
Before the takeover hint, `moved_lines` adds one `WARNING:` line per ref of the default branch (local, then `origin/`) that changed files this run owns since the branch left it (#493; warn only, never fails finish).
Idle test trees of the run and orphaned DerivedData are dropped afterwards (#614).
The archives it copies into the plans folder are committed with the plan and its build report (only those paths; hooks run; each
stored `autocommit trailers` line and `--trailer` ends the message), not in checkpoint mode. It always prints one `stamp:` line (the run the ship tool's stamp needs, else `stamp: none (<why>)`, #1246) and warns about
other uncommitted work (#1175).
Deterministic: the same files give the same text. Stdlib only.
"""
from __future__ import annotations
import argparse
import json
from datetime import datetime, timedelta
import re
import subprocess
import io
import sys
import time
from collections import Counter
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Mapping, Sequence

DEFAULT_LEDGER = ".superlite/progress.md"
DEFAULT_LOG = ".superlite/incidents.jsonl"
DEFAULT_LINT_LOG = ".superlite/lint-log.jsonl"
END_TAIL = " (archives the run markers; the coordinator guard blocks every edit, a merge-conflict fix too, until it runs)"
UNBLOCKED = re.compile(r"^\s*[-*+]?\s*unblocked:\s*dispatched\s+((?:[A-Z]{1,3}\d+[A-Za-z]?\s*)+?)\s*at\s+(\d\d:\d\d:\d\d)")

RULING = re.compile(r"^\s*(?:[-*+]\s+)?(?:\*\*)?Ruling:(?:\*\*)?\s*(.*?)\s*$")
COMMIT = re.compile(r"^\s*[-*+]?\s*commit\s+([A-Z]{1,3}\d+[A-Za-z]?)\s+([0-9a-f]{7,40})\s*(.*?)\s*$")
TESTS = re.compile(r"^\s*[-*+]?\s*tests\s+(\w+)\s+passed=(\d+)\s+failed=(\d+)"
                   r"\s+skipped=(\d+)\s+seconds=([\d.]+)(\s+recorded)?")


SCOPE = re.compile(r"^\[scope\]\s*(.*)$", re.I | re.S)


def scope_rulings(rulings: Iterable[str]) -> list[str]:  # the texts of the rulings tagged `[scope]`; an empty text is not one
    out: list[str] = []
    for r in rulings:
        m = SCOPE.match(r.strip())
        if m and m.group(1).strip():
            out.append(m.group(1).strip())
    return out


def read_ledger(path: str | Path) -> tuple[list[str], list[tuple[str | Any, ...]], tuple[str | Any, ...] | None]:
    p = Path(path)
    if not p.exists():
        return [], [], None
    rulings, commits, tests = [], [], None
    for line in p.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").split("\n"):
        m = RULING.match(line)
        if m:
            rulings.append(m.group(1))
            continue
        m = COMMIT.match(line)
        if m:
            commits.append(m.groups())
            continue
        m = TESTS.match(line)
        if m:
            tests = m.groups()
    return rulings, commits, tests


def test_result(ledger: str | Path) -> tuple[dict[str, Any] | None, dict[str, Any] | None, int]:  # (result, newer run, count of runs after the result); (None, None, 0) when no tests line
    p = Path(ledger)
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None, None, 0
    runs = []
    for line in text.replace("\r\n", "\n").split("\n"):
        m = TESTS.match(line)
        if m:
            mode, pa, fa, sk, sec, rec = m.groups()
            runs.append({"mode": mode, "passed": int(pa), "failed": int(fa), "skipped": int(sk), "seconds": float(sec), "recorded": bool(rec)})
    if not runs:
        return None, None, 0
    i = max((k for k, r in enumerate(runs) if r["mode"] == "full" and not r["recorded"]), default=len(runs) - 1)  # a recorded run never counts as the full run (#593)
    after = runs[i + 1:]
    return runs[i], (after[-1] if after else None), len(after)


def commits_after_full(ledger: str | Path) -> list[str]:  # task ids committed after the last full (non-recorded) tests line, first-seen order; [] when none
    try:
        text = Path(ledger).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out: list[str] = []
    seen_full = False
    for line in text.replace("\r\n", "\n").split("\n"):
        m = TESTS.match(line)
        if m:
            if m.group(1) == "full" and not m.group(6):
                out = []
                seen_full = True
            continue
        m = COMMIT.match(line)
        if m and seen_full and m.group(1) not in out:
            out.append(m.group(1))
    return out


def _pt_review() -> ModuleType | None:  # after the first import; None when pt_review cannot be imported
    """pt_review (it pulls in plan_tools and more), or None: the closing summary must not die over its filter."""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    try:
        import pt_review  # lazy
    except Exception:  # noqa: BLE001 (ImportError, or any error raised while it loads)
        return None
    return pt_review


def load_test_summary(sl_dir: str | Path) -> dict[str, Any] | None:  # the newest test summary, as the review packet reads it; None when absent or unreadable
    pt = _pt_review()
    if pt is None:
        return None
    return pt.load_summary(pt.newest_summary_path(Path(sl_dir) / "test-summary.json"))


def load_run_summaries(sl_dir: str | Path) -> list[dict[str, Any]]:  # every test summary of the run, newest first; [] when none
    pt = _pt_review()
    if pt is None:
        return []
    return pt.run_summaries(Path(sl_dir) / "test-summary.json")


def _stale(pt: ModuleType, entry: dict[str, Any], summary: dict[str, Any] | list[dict[str, Any]] | None) -> bool:  # summary: one summary dict, or a newest-first list of them
    try:
        runs = summary if isinstance(summary, list) else [summary]
        stale: bool = pt.stale_in_run(entry, [r for r in runs if r])
        return stale
    except (TypeError, ValueError, AttributeError):  # a structurally malformed summary keeps the incident open
        return False


def _logged_open(path: str | Path) -> list[dict[str, Any]]:  # the plain filter, used when pt_review cannot be imported
    p = Path(path)
    out = []
    if not p.exists():
        return out
    for ln in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            e = json.loads(ln)
        except json.JSONDecodeError:
            continue
        if (isinstance(e, dict) and "file" in e and e.get("kind") != "verified"
                and e.get("resolution") in (None, "open", "unresolved")):
            out.append(e)
    return out


def _git_top(path: Path) -> Path | None:  # spawn; the git toplevel of the log's folder, None outside git or on any error
    try:
        import worktree
        rc, top, _ = worktree.git(path.resolve().parent, "rev-parse", "--show-toplevel")
        return Path(top.strip()) if not rc and top.strip() else None
    except Exception:  # noqa: BLE001
        return None


def _drop_gone_and_ruled(pt: ModuleType, path: Path, entries: list[dict[str, Any]], top: Path | None, ledger: str | Path | None = None) -> list[dict[str, Any]]:  # outside git (top None) the gone-file filter is skipped
    try:
        if top is not None:
            entries = pt.split_gone(top, entries, None)[0]
        rulings = pt.ledger_rulings(Path(ledger) if ledger else path.with_name("progress.md"))
        return [e for e in entries if not pt.ruled(e, rulings)]
    except Exception:  # noqa: BLE001
        return entries


def open_incidents(path: str | Path, summary: dict[str, Any] | list[dict[str, Any]] | None = None, ledger: str | Path | None = None) -> list[dict[str, Any]]:
    """Open incidents as the review packet counts them: with a test summary, a test-failure the newest run shows green
    is not open; a location's entries count only after its newest resolved entry; a resolution outside
    pt_review.RESOLVED (`partial` too) is open."""
    pt = _pt_review()
    if pt is None:
        return _logged_open(path)
    top = _git_top(Path(path))
    entries = pt.read_incidents(Path(path), top)  # every parsed entry, resolved ones included; paths as the packet normalizes them
    entries = _drop_gone_and_ruled(pt, Path(path), entries, top, ledger)  # as the packet leaves them out (B127)
    entries = [e for e in entries if not _stale(pt, e, summary)]  # the packet drops stale test failures before it counts open entries
    try:  # a run_tests failure whose test file changed after it was logged is outdated, as `sl incident resolve` rules (#1775)
        import state  # a sibling script, on sys.path since _pt_review
        outdated = {id(e) for e, _ in pt.outdated_incidents(top or state.project(Path(path).resolve().parent), entries, None)}  # a private log has no git top: the launch checkout
        entries = [e for e in entries if id(e) not in outdated]
    except Exception:  # noqa: BLE001
        pass  # keep the entries
    return pt.open_entries(entries, [])  # the packet's open filter; the stale ones are gone already


def ranked_incidents(incidents: Iterable[dict[str, Any]]) -> list[tuple[tuple[Any, ...], int]]:
    """Distinct (file, line, kind, context) groups with their counts, most frequent first, ties in log order."""
    counts = {}  # group -> count, insertion order is log order
    for e in incidents:
        key = (e["file"], e["line"], e.get("kind") or "unknown", e.get("context", ""))  # hash
        counts[key] = counts.get(key, 0) + 1
    return sorted(counts.items(), key=lambda kv: -kv[1])  # stable sort keeps log order on ties


def group_incidents(incidents: Iterable[dict[str, Any]], limit: int = 15) -> list[str]:
    """Summary lines for the open incidents: identical ones collapse to `Nx`, at most `limit` lines then a more line."""
    ranked = ranked_incidents(incidents)
    lines = []
    for (file, line, kind, context), n in ranked[:limit]:
        prefix = f"{n}x " if n > 1 else ""
        lines.append(f"- {prefix}{file}:{line} [{kind}] {context}")
    if len(ranked) > limit:
        lines.append(f"- (+{len(ranked) - limit} more)")
    return lines


STOP_KINDS = ("rule-block", "rule-rewrite", "guard-error", "no-result")  # incident kinds the hooks, lint and run_tests log for a stop
UNRESOLVED = ("", "none", "open", "unresolved")  # as commit_task reads a block's state


def _is_scope_block(e: Mapping[str, Any]) -> bool:  # a commit_task block of the raw row that names no error: its context is `change outside Owns` or `blocked by commit_task`
    reason = re.sub(r"^[A-Z]{1,3}\d+[A-Za-z]?:\s*", "", " ".join(str(e.get("context") or "").split()))
    reason = reason.removesuffix("; nothing committed").strip()
    return reason.startswith("change outside Owns") or "blocked by commit_task" in reason


def _error_target(file: str, line: str | int | None, context: object) -> str:  # a commit_task block's target: file[:line] plus the error, cut at 150 chars
    reason = re.sub(r"^[A-Z]{1,3}\d+[A-Za-z]?:\s*", "", " ".join(str(context or "").split()))  # drop the task prefix
    reason = reason.removesuffix("; nothing committed").strip()
    if reason.startswith("change outside Owns") or "blocked by commit_task" in reason:  # a scope block names no error
        reason = ""
    try:
        n = int(line or 0)
    except (TypeError, ValueError):
        n = 0
    head = f"{file}:{n}" if n > 0 else file
    return f"{head} {reason[:150]}" if reason else head


def _stop_pairs(path: str | Path, commands: bool = False, close: bool = False) -> list[tuple[tuple[str, ...], dict[str, Any]]]:  # (row, log entry) per stop, in log order; see read_stops; `close` drops commit_task blocks a later row of their file and line resolved
    """Superlite-side stops from the incident log: the kinds in STOP_KINDS, and an open `exception` of commit_task (a
    commit scope block or a refused commit). `tool` is the entry's `tool` (the hook or command that stopped), else its
    `agent`; hook entries carry no file, so `target` is the entry's `target`, else its file.
    A rule-block row's `rule` and `cwd` follow the target as ` (rule R, cwd C)`, ` (rule R)` or ` (cwd C)` (#233).
    With `commands`, each tuple gains the row's `command` (B428) as a 4th item on one line, "" for a row without one (#1398).
    With `close`, a commit_task block is open only until a later row of the same file and line carries a resolution (feedback, #1558)."""
    p = Path(path)
    out: list[tuple[tuple[str, ...], dict[str, Any]]] = []
    if not p.is_file():
        return out
    entries: list[dict[str, Any]] = []
    for ln in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        if isinstance(e, dict):
            entries.append(e)
    open_at: dict[tuple[str, str], list[int]] = {}  # (file, line) -> positions of its open commit_task blocks
    for i, e in enumerate(entries if close else ()):  # a later resolution closes the earlier open blocks of its location, the newest row decides
        loc = (str(e.get("file") or ""), str(e.get("line") or 0))
        if str(e.get("resolution") or "").lower() in UNRESOLVED:
            if e.get("kind") == "exception" and e.get("agent") == "commit_task":
                open_at.setdefault(loc, []).append(i)
        elif e.get("kind") != "verified":  # a row of any agent (`incident resolve` writes the coordinator's) closes the location
            open_at.pop(loc, None)
    live = {i for v in open_at.values() for i in v}
    for i, e in enumerate(entries):
        kind = e.get("kind")
        if kind == "exception" and e.get("agent") == "commit_task":
            if (i not in live) if close else (str(e.get("resolution") or "").lower() not in UNRESOLVED):  # a resolved block is no stop
                continue
        elif kind not in STOP_KINDS:
            continue
        if kind == "no-result" and e.get("signal"):  # a signal-killed run is no bug (#548)
            continue
        file = str(e.get("file") or "")
        target = str(e.get("target") or ("" if file in ("", "-") else file))
        if kind == "exception" and e.get("agent") == "commit_task" and file not in ("", "-") and not e.get("target"):
            target = _error_target(file, e.get("line"), e.get("context"))
        extra = [f"{k} {' '.join(str(e[k]).split())}" for k in ("rule", "cwd") if e.get(k)]
        if extra:
            target += " (" + ", ".join(extra) + ")"
        row: tuple[str, ...] = (kind, str(e.get("tool") or e.get("agent") or "unknown"), target)
        out.append((row + (" ".join(str(e.get("command") or "").split()),) if commands else row, e))
    return out


def read_stops(path: str | Path, commands: bool = False) -> list[tuple[str, ...]]:  # the stops of a run: (kind, tool, target) per incident, in log order
    return [row for row, _ in _stop_pairs(path, commands, close=True)]


def stops_line(stops: Iterable[Sequence[str]]) -> str | None:  # None when the run had no stops
    """`superlite stops this run: 2 rule-block (block-coordinator-edits), 1 no-result (run_tests)`: most frequent first."""
    counts = {}  # (kind, tool) -> count, insertion order is log order
    for kind, tool, *_ in stops:
        counts[(kind, tool)] = counts.get((kind, tool), 0) + 1
    if not counts:
        return None
    ranked = sorted(counts.items(), key=lambda kv: -kv[1])  # stable: ties keep log order
    return "superlite stops this run: " + ", ".join(f"{n} {kind} ({tool})" for (kind, tool), n in ranked)


def auto_stops(path: str | Path) -> list[tuple[str, ...]]:  # the stops to feed feedback: every open commit_task scope block folded into one entry (#1558); other stops as read_stops(commands=True)
    out: list[tuple[str, ...]] = []
    names: list[str] = []
    slot = -1  # index of the folded entry in out
    for st, e in _stop_pairs(path, commands=True, close=True):
        file = str(e.get("file") or "")
        if st[0] == "exception" and e.get("agent") == "commit_task" and file not in ("", "-") and not e.get("target") and _is_scope_block(e):
            if file not in names:
                names.append(file)
            if slot < 0:
                slot = len(out)
                out.append(st)  # placeholder, filled below
            continue
        out.append(st)
    if slot >= 0:
        more = f", +{len(names) - 3} more" if len(names) > 3 else ""
        shown = ", ".join(names[:3])
        out[slot] = ("exception", "commit_task", f"scope blocks: {len(names)} file{'' if len(names) == 1 else 's'} outside Owns ({shown}{more})", "")
    return out


def resolution_rulings(log: str | Path) -> list[str]:  # the accepted or wontfix resolutions of the incident log as rulings, `<text> (incident <file>:<line>, <resolution>)`; commit_task entries are not rulings (#1580)
    out: list[str] = []
    try:
        lines = Path(log).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return out
    for ln in lines:
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        res = str(e.get("resolution") or "").strip().lower() if isinstance(e, dict) else ""
        if res not in ("accepted", "wontfix") or e.get("agent") == "commit_task":
            continue
        text = " ".join(str(e.get("context") or "").split())
        text = text[len(res) + 1:].strip() if text.lower().startswith(res + ":") else text
        r = f"{text} (incident {e.get('file')}:{e.get('line')}, {res})"
        if r not in out:
            out.append(r)
    return out


def log_auto(stops: Iterable[Sequence[str]], run: str = "") -> int:  # one `feedback.add_auto` per stop; the number written; never raises
    """Each stop becomes one `auto` feedback entry (tool, kind as the reason, target); triage groups the repeats.
    The target already carries a rule-block's ` (rule R, cwd C)` suffix from `read_stops` (#233)."""
    try:  # feedback is optional here: finish must not die over it
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import feedback  # lazy
        version = feedback.version()
    except Exception:  # noqa: BLE001
        return 0
    marker = Path(run).with_name("finish-auto.json") if run else None  # per run folder: stops already fed to feedback
    have = {}  # "tool|kind|target" -> how many a finish of this run already logged: a repeat adds only the new ones
    try:
        have = json.loads(marker.read_text(encoding="utf-8")) if marker and marker.is_file() else {}
        have = have if isinstance(have, dict) else {}
    except (OSError, ValueError):
        have = {}
    seen = {}  # stops of this call per key
    written = 0
    for s in stops:
        k = ""  # stays empty for a stop that fails before its key is built
        try:
            kind, tool, target = s[:3]
            cmd = s[3] if len(s) > 3 else ""
            k = "|".join((tool, kind, "scope blocks" if target.startswith("scope blocks: ") else target))  # the folded scope entry has one key per run
            seen[k] = seen.get(k, 0) + 1
            if seen[k] <= int(have.get(k, 0)):  # an earlier finish of this run logged it
                continue
            extra = {"command": cmd} if cmd else {}
            if feedback.add_auto(tool, kind, target, version, **extra):
                written += 1
            else:  # not written: a later finish tries again
                seen[k] -= 1
        except Exception:  # noqa: BLE001
            if k:  # only a counted stop gives its count back
                seen[k] -= 1
    if marker:
        try:
            marker.write_text(json.dumps({k: max(n, int(have.get(k, 0))) for k, n in seen.items()}), encoding="utf-8")
        except OSError:
            pass
    return written


def _clock(t: datetime) -> str:  # HH:MM:SS
    return t.strftime("%H:%M:%S")


def _dispatched(path: str | Path) -> dict[str, datetime]:  # task -> time of its first prime dispatch in dispatch-log.jsonl; bad lines are skipped, {} when no file
    out = {}
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return out
    for ln in lines:
        try:
            e = json.loads(ln)
            when = datetime.fromisoformat(e["time"]).replace(tzinfo=None)  # naive like the writers, so ty 1.3 can compare
            for t in e["fresh"]:
                if isinstance(t, str) and (t not in out or when < out[t]):
                    out[t] = when
        except (ValueError, KeyError, TypeError):
            continue
    return out


def unblocked_report(ledger: str | Path, lint_log: str | Path, dispatch_log: str | Path | None = None) -> str:
    """One line: were all stable tasks dispatched before the next patch, with the lint and ledger times behind a NO."""
    lp = Path(lint_log)
    if not lp.exists():
        return "unblocked: no lint log recorded"
    lints = []  # (time, pending) per lint, in file order
    for ln in lp.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            e = json.loads(ln)
            lints.append((datetime.fromisoformat(e["time"]).replace(tzinfo=None), list(e.get("pending") or [])))
        except (ValueError, KeyError, TypeError):
            continue
    if not lints:
        return "unblocked: no lint log recorded"
    ledger_p = Path(ledger)
    sent_at, committed, any_sent = {}, set(), False
    prev = lints[0][0]  # the ledger clock is read forward from the first lint
    for line in (ledger_p.read_text(encoding="utf-8", errors="replace").splitlines() if ledger_p.exists() else []):
        m = UNBLOCKED.match(line)
        if m:
            any_sent = True
            at = datetime.combine(prev.date(), datetime.strptime(m.group(2), "%H:%M:%S").time(), tzinfo=None)
            at = at + timedelta(days=1) if at < prev - timedelta(hours=12) else at
            prev = max(prev, at)
            for t in m.group(1).split():
                sent_at.setdefault(t, at)  # first time naming t
            continue
        m = COMMIT.match(line)
        if m:
            committed.add(m.group(1))
    dispatched = _dispatched(dispatch_log or Path(lint_log).with_name("dispatch-log.jsonl"))  # the prime dispatch is the decision (#804)
    for t, dt in dispatched.items():
        any_sent = True
        if t not in sent_at or dt < sent_at[t]:
            sent_at[t] = dt
    offered = {}  # task -> time of the first lint whose pending holds it
    for when, pending in lints:
        for t in pending:
            offered.setdefault(t, when)
    held = {}  # task -> (offered, next lint, sent) at its first pair still unsent
    for (_, a), (bt, b) in zip(lints, lints[1:]):
        for t in a:
            if t in b and t not in held and not (t in sent_at and sent_at[t] <= bt + timedelta(seconds=1)):
                held[t] = (offered[t], bt, sent_at.get(t))
    lags = [max(0, (sent_at[t] - offered[t]).total_seconds()) for t in sent_at if t in offered]
    if lags:
        worst = f"max lag {max(lags):.0f}s"
    else:
        worst = "max lag n/a (no `unblocked:` lines)" if not any_sent else "max lag n/a (no logged task was offered by a lint)"
    missing = [t for t in lints[-1][1] if t not in sent_at and t not in committed]
    if held:
        groups = {}  # (offered, next, sent) -> ids, first-seen order
        for t, key in held.items():
            groups.setdefault(key, []).append(t)
        parts = []
        for i, ((o, nx, s), ids) in enumerate(list(groups.items())[:3]):  # at most 3 groups
            why = f"sent {_clock(s)}" if s else "no unblocked: line names it"
            parts.append(f"{' '.join(ids)}{' still waiting at the next lint' if i == 0 else ''} (offered {_clock(o)}, next lint {_clock(nx)}, {why})")
        more = f", +{len(groups) - 3} more" if len(groups) > 3 else ""
        return f"unblocked: NO - {', '.join(parts)}{more}; {worst}"
    if missing:
        return (f"unblocked: NO - never dispatched: {' '.join(missing)} (pending at the last lint {_clock(lints[-1][0])}; "
                f"no unblocked: line or commit names them); {worst}")
    return f"unblocked: yes - every stable task was dispatched before the next patch; {worst}"


def _default_ref(g: Callable[..., tuple[int, str, str]], top: str | Path) -> str | None:  # spawns: the default branch ref a run branched from, None when none exists
    rc, out, _ = g(top, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD")
    names = ([out] if not rc and out else []) + ["origin/main", "main", "master"]
    for n in names:
        if g(top, "rev-parse", "--verify", "-q", f"{n}^{{commit}}")[0] == 0:
            return n
    return None


def inline_base(sd: str | Path) -> str | None:
    """-> the base commit of an inline run: checkpoints.json `base`, else the merge-base of HEAD with the default branch. None when there is no base or any error."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import worktree
        g = worktree.git
        top = _git_top(Path(sd) / "x")
        if top is None:
            return None
        try:
            b = json.loads((Path(sd) / "checkpoints.json").read_text(encoding="utf-8")).get("base")
            if isinstance(b, str) and b and g(top, "rev-parse", "--verify", "-q", f"{b}^{{commit}}")[0] == 0:
                return g(top, "rev-parse", f"{b}^{{commit}}")[1] or None
        except (OSError, ValueError, AttributeError):
            pass
        ref = _default_ref(g, top)
        rc, mb, _ = g(top, "merge-base", "HEAD", ref) if ref else (1, "", "")
        return None if rc or not mb else mb
    except Exception:  # noqa: BLE001
        return None


def inline_commits(sd: str | Path) -> tuple[str, list[tuple[str, ...]]] | None:
    """-> (base, [(sha, subject), ...]) the branch commits since the run's base (inline_base), oldest first (an inline run has no commit lines, #668).
    None when there is no base, no commit or any error."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import worktree
        g = worktree.git
        top = _git_top(Path(sd) / "x")
        base = inline_base(sd)
        if top is None or base is None:
            return None
        rc, out, _ = g(top, "log", "--reverse", "--format=%H%x00%s", f"{base}..HEAD")
        rows = [tuple(ln.split("\0", 1)) for ln in out.split("\n") if "\0" in ln] if not rc else []
        return (base, rows) if rows else None
    except Exception:  # noqa: BLE001
        return None


def inline_review(sd: str | Path) -> list[str]:
    """-> the compaction block's closing-review lines of an inline build whose final review is not approved (#1794), each `next: X` as `- X`.
    [] when approved, for the small flow, with no inline marker or on any error."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import compact_text
        rows = compact_text.review_lines(Path(sd))
        if not rows or not rows[0].startswith("final review:") or rows[0].startswith("final review: approved"):
            return []
        return [f"- {r[6:]}" if r.startswith("next: ") else r for r in rows]
    except Exception:  # noqa: BLE001
        return []


def inline_red(sd: str | Path, base: str, log: str | Path) -> list[str]:
    """-> the missing red runs of an inline run (fleet_io.inline_red_gaps, #1793): files changed since BASE (committed, uncommitted, untracked) against the open test-failure incidents of LOG, and the run's fixer reports. [] on any error."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import fleet_io
        import worktree
        g = worktree.git
        top = _git_top(Path(sd) / "x")
        if top is None:
            return []
        rc, ct, _ = g(top, "show", "-s", "--format=%ct", base)
        if rc:
            return []
        rc, changed, _ = g(top, "diff", "-z", "--name-only", "--diff-filter=AMR", base)
        rc2, new, _ = g(top, "ls-files", "-z", "--others", "--exclude-standard")
        if rc or rc2:
            return []
        files = list(dict.fromkeys(n for n in (changed + "\0" + new).split("\0") if n.strip()))
        return fleet_io.inline_red_gaps(sd, float(ct.strip()), files, log)
    except Exception:  # noqa: BLE001
        return []


def spec_rulings(sd: str | Path) -> list[str]:  # the `Ruling:` lines of <run folder>/spec.md, in order; [] when none or unreadable
    try:
        text = (Path(sd) / "spec.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return [m.group(1) for m in (RULING.match(ln) for ln in text.replace("\r\n", "\n").split("\n")) if m]


def plan_rulings(plan: str | Path | None) -> list[str]:  # the `Ruling:` lines of the plan outside fenced code blocks, in order; [] when none or unreadable
    if not plan:
        return []
    try:
        text = Path(plan).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out: list[str] = []
    fence = None
    for ln in text.replace("\r\n", "\n").split("\n"):
        mark = ln.lstrip()[:3]
        if mark in ("```", "~~~"):
            fence = None if fence == mark else (fence or mark)
            continue
        m = None if fence else RULING.match(ln)
        if m:
            out.append(m.group(1))
    return out


OK_CONCLUSIONS = ("success", "skipped", "neutral")


def ci_full_run(top: str | Path, sha: str) -> dict[str, Any] | None:
    """-> {"name", "id", "url", "more"} when `gh run list --commit SHA` shows every run completed with success, skipped or neutral
    and one success; None on any error, timeout or other result. Never raises."""
    try:
        cp = subprocess.run(["gh", "run", "list", "--commit", sha, "--json", "databaseId,workflowName,name,status,conclusion,url", "--limit", "20"],
                            cwd=str(top), capture_output=True, text=True, timeout=15)
        if cp.returncode:
            return None
        runs = json.loads(cp.stdout)
        if not isinstance(runs, list) or not runs or not all(isinstance(r, dict) for r in runs):
            return None
        if any(r.get("status") != "completed" or r.get("conclusion") not in OK_CONCLUSIONS for r in runs):
            return None
        first = next((r for r in runs if r.get("conclusion") == "success"), None)
        if first is None:
            return None
        return {"name": first.get("workflowName") or first.get("name") or "ci", "id": first.get("databaseId"),
                "url": first.get("url") or "", "more": len(runs) - 1}
    except Exception:  # noqa: BLE001 (OSError, timeout, bad JSON)
        return None


def ci_line(sd: str | Path) -> str | None:  # git spawns; the `tests (full, CI)` line when HEAD is clean, pushed and its CI runs are green, else None
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import worktree
        top = _git_top(Path(sd) / "x")
        if top is None:
            return None
        g = worktree.git
        rc, st, _ = g(top, "status", "--porcelain", "--untracked-files=no")
        if rc or st:
            return None
        rc, sha, _ = g(top, "rev-parse", "HEAD")
        if rc or not sha:
            return None
        rc, rem, _ = g(top, "branch", "-r", "--contains", sha)
        if rc or not rem:
            return None
        r = ci_full_run(top, sha)
        if r is None:
            return None
        more = f" and {r['more']} more" if r["more"] else ""
        return f"tests (full, CI): {r['name']} run {r['id']}{more} green on HEAD {sha[:10]} ({r['url']})"
    except Exception:  # noqa: BLE001
        return None


def history_section(plan: str | None, sl_dir: str | Path) -> str:
    """Append the run's rows to history (global and project), refresh stats, and report predicted against actual."""
    sl = Path(sl_dir)
    if plan == "":  # a run without a plan document (#668)
        return "history: no plan document (inline run); nothing recorded"
    if not plan or not (sl / "metrics.jsonl").is_file():
        return "history: no metrics.jsonl or plan, nothing recorded"
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import history
        rows = history.record_run(plan, sl_dir)
    except Exception as e:  # noqa: BLE001
        return f"history: not recorded ({e})"
    out = [f"history: {len(rows)} rows appended"]  # predicted vs actual is the build report's job
    try:
        import report
        out += ["", report.report_text(plan, sl_dir).rstrip("\n")]
    except Exception as e:  # noqa: BLE001
        out.append(f"report: not produced ({e})")
    return chr(10).join(out)


def checkpoint_note(ledger: str | Path) -> list[str]:  # git spawns; [] unless this run took hidden checkpoints
    """Lines saying nothing was committed and how to commit, when state is in checkpoint mode."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import autocommit
    sl = Path(ledger).resolve().parent
    try:
        st = json.loads((sl / "checkpoints.json").read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return []
    if autocommit.is_on() or not st.get("entries"):
        return []
    files = sorted({f for e in st["entries"] for f in e["files"]})
    try:
        groups = autocommit.squash_entries(st["entries"])
        subj = autocommit.entry_subjects(groups, st.get("plan"), root=str(sl.parent))
    except (KeyError, TypeError, ValueError, OSError):
        subj = [str(e.get("title", "")) for e in st["entries"]]
    shown = [f"- {x}" for x in subj[:5]]
    if len(subj) > 5:
        shown.append(f"- ... +{len(subj) - 5} more")
    return ["", "NOTHING WAS COMMITTED: your branch is untouched and the work is uncommitted in the tree.",
            f"changed files: {len(files)}; hidden checkpoint refs: refs/superlite/{st['run']}/* ({len(st['entries'])})",
            "to commit: `sl autocommit apply` (one commit per task, subjects below; add `--trailer \"Key: value\"`, repeatable, for each attribution line your harness requires) or `git add -A && git commit`",
            "subjects (apply rebuilds them from the plan: edit its **Ticket:** fields or subject template before apply to change them):",
            *shown,
            "to discard the checkpoints: `sl autocommit clean`"]


def _ended(d: Mapping[str, Any]) -> float | None:  # a summary's end time (started + seconds); None when it has none
    st, sec = d.get("started"), d.get("seconds")
    if any(isinstance(x, bool) or not isinstance(x, (int, float)) for x in (st, sec)):
        return None
    assert isinstance(st, (int, float)) and isinstance(sec, (int, float))  # checked above
    return st + sec


def _fail_ids(d: Mapping[str, Any]) -> set[str]:
    return {str(x).split(": ", 1)[0] for x in d.get("failures") or []}


def packet_lines(sl_dir: str | Path) -> list[str]:
    """Say so when the review packet predates a full run that changed the test results (#416); [] otherwise."""
    try:
        mtime = (Path(sl_dir) / "review-packet.md").stat().st_mtime
        runs = [(e, d) for d in load_run_summaries(sl_dir) if isinstance(d, dict) and (e := _ended(d)) is not None]
        full = [(e, d) for e, d in runs if d.get("mode") == "full" and not d.get("recorded") and e > mtime]
        if not full:
            return []
        end, last = max(full, key=lambda x: x[0])
        before = [(e, d) for e, d in runs if e <= mtime]
        old = _fail_ids(max(before, key=lambda x: x[0])[1]) if before else set()
        new = _fail_ids(last)
        green, red = sorted(old - new), sorted(new - old)
        if not green and not red:
            return []
        clock = lambda t: time.strftime("%H:%M:%S", time.localtime(t))
        changes = [f"- green since the packet: {i}" for i in green] + [f"- red since the packet: {i}" for i in red]
        out = [f"review packet: older than the last full run (packet {clock(mtime)}, full run done {clock(end)}: "
               f"{last.get('passed')} passed, {last.get('failed')} failed); rebuild it with `sl plan_tools packet` before trusting its test findings"]
        out += changes[:5]
        if len(changes) > 5:
            out.append(f"- (+{len(changes) - 5} more)")
        return out
    except (OSError, TypeError, ValueError, AttributeError):
        return []


def review_lines(sl_dir: str | Path) -> list[str]:  # see review_gap.gap
    """The commits made after the last final review (#1384); [] without any."""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import review_gap  # lazy
    text = review_gap.line(Path(sl_dir))  # spawns
    return [text] if text else []


def bulk_close_line(incidents: Iterable[dict[str, Any]]) -> str | None:
    """The `sl incident resolve --kind K` offer with the open kinds and agents, one per (file, line); None for none."""
    last = {(e["file"], e["line"]): e for e in incidents}
    if not last:
        return None
    kinds = Counter(e.get("kind") or "unknown" for e in last.values())
    tools = Counter(t for e in last.values() if (t := e.get("agent") or e.get("tool")))
    parts = ["open by kind: " + ", ".join(f"{k}={n}" for k, n in sorted(kinds.items()))]
    if tools:
        parts.append("by agent: " + ", ".join(f"{k}={n}" for k, n in sorted(tools.items())))
    return ("- close all of one kind or tool: sl incident resolve --kind K --reason \"TEXT\" "
            f"({'; '.join(parts)})")


def _git_files(top: str | Path, *args: str) -> list[str]:  # spawn: NUL-separated names of a git command, [] on failure
    import worktree
    rc, out, _ = worktree.git(top, *args)
    return [f for f in out.split("\0") if f] if not rc else []


def moved_lines(sd: str | Path, plan: str | None = None) -> list[str]:
    """-> WARNING lines for the default branch moving in files the run owns (local ref, then origin/<name>); [] on any failure."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import worktree
        g = worktree.git
        rc, top, _ = g(Path(sd).resolve().parent, "rev-parse", "--show-toplevel")
        if rc or not top:
            return []
        head = g(top, "symbolic-ref", "-q", "refs/remotes/origin/HEAD")[1].rsplit("/", 1)[-1]
        names = [head] if head else []
        names += [n for n in ("main", "master") if n not in names and g(top, "show-ref", "--verify", "-q", f"refs/heads/{n}")[0] == 0 and not head]
        if not names:
            return []
        name = names[0]
        owned = None  # computed once, only when a ref moved
        seen = set()
        out = []
        for label, ref in ((name, f"refs/heads/{name}"), (f"origin/{name}", f"refs/remotes/origin/{name}")):
            rc, sha, _ = g(top, "rev-parse", "--verify", "-q", ref)
            if rc or not sha or sha in seen:
                continue
            seen.add(sha)
            rc, base, _ = g(top, "merge-base", "HEAD", ref)
            if rc or not base or base == sha:  # unrelated, or already merged (the ref is the merge-base)
                continue
            moved = _git_files(top, "diff", "--name-only", "-z", base, ref)
            if owned is None:
                owned = (worktree._plan_owns(plan) if plan else []) + _git_files(top, "diff", "--name-only", "-z", base, "HEAD") + _git_files(top, "diff", "--name-only", "-z", "HEAD")
            hits = worktree.overlaps(moved, owned)
            if not hits:
                continue
            k = g(top, "rev-list", "--count", f"{base}..{ref}")[1]
            n, c = len(hits), int(k or 0)
            out.append(f"WARNING: {label} moved in {n} file{'s' if n != 1 else ''} this run owns ({c} commit{'s' if c != 1 else ''} "
                       f"since this branch left it at {base[:10]}): {worktree.shown_list(hits)}; merge {label} into this branch before shipping (finishing skill: conflict step)")
        return out
    except Exception:  # warn only
        return []


def corrections_line(ledger: str | Path, plan: str | Path | None = None) -> str:  # spawn; size of the project's corrections file and the capture reminder
    try:  # fail open
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import corrections
        if plan:
            import plan_tools as pt
            root = pt.stable_root(str(plan))
        else:
            root = _git_top(Path(ledger)) or Path(ledger).resolve().parent
        try:
            size = (Path(root) / corrections.FILE).stat().st_size
        except OSError:
            size = 0
        n = len(corrections.lines(root))
        return (f"corrections: {n} {'line' if n == 1 else 'lines'}, {size}/{corrections.MAX_BYTES} bytes ({corrections.FILE}); a user correction from this run "
                'that later runs need: sl corrections add "<rule>"')
    except Exception:
        return "corrections: unreadable"


def _run_plan(run_sd: Path) -> str:  # the plan file of the run folder as a string, "" when none
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import orchestrator
    found = orchestrator.plan_file(run_sd)
    return str(found) if found else ""


def plan_spec(plan: str | Path, root: Path) -> Path | None:  # the plan's `**Spec:**` file when it is a file in the checkout outside .superlite/ (root first, then the plan's folder), else None
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import autocommit
    value = autocommit.header_fields(plan).get("spec", "").split(None, 1)
    word = value[0].strip("`'\"") if value else ""
    if not word:
        return None
    top = root.resolve()
    for base in (root, Path(plan).resolve().parent):
        cand = base / word
        res = cand.resolve()
        if res.is_file() and res.is_relative_to(top) and not res.is_relative_to(top / ".superlite"):
            return cand
    return None


def after_split(ledger: str | Path, root: Path, plan: str | Path | None) -> tuple[list[str], list[str]]:  # git spawns; the ids committed after the full run as (needing a rerun, quiet): quiet when every file of each of its commits is the plan, its spec, a file beside it or a not_code path (#1588)
    ids = commits_after_full(ledger)
    if not ids:
        return [], []
    shas: dict[str, list[str]] = {}  # id -> its commits after the full run
    seen_full = False
    for line in Path(ledger).read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").split("\n"):
        m = TESTS.match(line)
        if m:
            if m.group(1) == "full" and not m.group(6):
                shas, seen_full = {}, True
            continue
        m = COMMIT.match(line)
        if m and seen_full:
            shas.setdefault(m.group(1), []).append(m.group(2))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import suite_stamp
    import testcmd
    globs = testcmd.not_code_globs(testcmd.config_source(root)[0])
    top = root.resolve()
    keep: set[str] = set()  # repo-relative quiet files
    beside = None  # the plan's folder, root-relative ("." at the top)
    own = None  # the plan's own archive files by name
    if plan and Path(plan).is_file():
        pp = Path(plan).resolve()
        own = re.compile(re.escape(pp.stem) + r"\.(build-report\.(md|json)|progress\.md|followup(-\d+)?\.progress\.md)")
        beside = pp.parent.relative_to(top).as_posix() if pp.parent.is_relative_to(top) else None
        spec = plan_spec(pp, root)
        for q in (pp, spec.resolve() if spec else None):
            if q is not None and q.is_relative_to(top):
                keep.add(q.relative_to(top).as_posix())

    def quiet_file(f: str) -> bool:
        if f in keep or suite_stamp.is_not_code(f, globs):
            return True
        if beside is not None:
            folder, _, name = f.rpartition("/")
            return (folder or ".") == beside and own is not None and own.fullmatch(name) is not None
        return False

    import worktree
    prefix = worktree.git(root, "rev-parse", "--show-prefix")[1].strip()  # root's path under the git toplevel ("" at the top); diff-tree names start at the toplevel
    code: list[str] = []
    quiet: list[str] = []
    for i in ids:
        ok = bool(shas.get(i))
        for sha in shas.get(i, []):
            files = _git_files(root, "diff-tree", "--no-commit-id", "--name-only", "-r", "-z", "--root", sha)
            files = [f[len(prefix):] if f.startswith(prefix) else "../" + f for f in files]  # names relative to root, outside it as ../ so none counts as quiet by accident
            if not files or not all(quiet_file(f) for f in files):
                ok = False
                break
        (quiet if ok else code).append(i)
    return code, quiet


def archive_files(root: Path, plan_path: str | Path, kept: Iterable[str]) -> list[str]:  # kept plus the plan and its build report, each when in the checkout outside .superlite/
    plan = Path(plan_path).resolve()
    beside = (plan, plan.with_name(plan.stem + ".build-report.md"), plan.with_name(plan.stem + ".build-report.json"))
    extra = [p.relative_to(root).as_posix() for p in beside
             if p.is_file() and p.is_relative_to(root) and not p.is_relative_to(root / ".superlite")]
    spec = plan_spec(plan, root)  # the plan's spec joins the archive commit (#1572)
    if spec is not None:
        extra.append(spec.resolve().relative_to(root.resolve()).as_posix())
    return list(dict.fromkeys([*kept, *extra]))


def commit_archives(root: Path, files: list[str], subject: str, trailers: list[str]) -> tuple[str, str]:
    """-> ("committed", sha), ("unchanged", "") or ("failed", reason). Commits only `files`; the project's commit hooks run."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import autocommit
        import state
        import worktree
        trailers = autocommit.with_stored(trailers, state.git_root(root) or root)  # the run's stored lines first, from the checkout's top, where `autocommit trailers --plan` writes them (#1218)
        message = subject + ("\n\n" + "\n".join(trailers) if trailers else "")
        rc, out, err = worktree.git(root, "add", "--", *files)
        if not rc:
            rc, out, err = worktree.git(root, "diff", "--cached", "--quiet", "--", *files)
            if not rc:
                return "unchanged", ""
            if rc == 1:  # 1 = there is a staged change; anything else is an error
                rc, out, err = worktree.git(root, "commit", "-q", "-m", message, "--", *files)
                if not rc:
                    rc, out, err = worktree.git(root, "rev-parse", "HEAD")
                    if not rc:
                        return "committed", out
    except OSError as e:  # git missing
        return "failed", str(e)[:200]
    lines = [ln.strip() for ln in (err or out).splitlines() if ln.strip() and not ln.startswith("hint:")]  # git's advice is no reason
    return "failed", (lines[-1] if lines else f"git exit {rc}")[:200]


def _ci_docs_only_on(root: Path) -> bool:  # maxapp-get's reading of ci_docs_only in the top-level marker file: first key wins, off only for the exact value `no` (#1588)
    try:
        import testcmd
        marker = testcmd.tool_file()
        top = subprocess.run(["git", "-C", str(root), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
        base = Path(top.stdout.strip()) if top.returncode == 0 and top.stdout.strip() else root
        lines = (base / marker).read_text(encoding="utf-8", errors="replace").splitlines() if marker else []
    except (OSError, ImportError):  # a missing file or key means on
        return True
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        if key.rstrip() == "ci_docs_only":
            return value.lstrip() != "no"
    return True


def _docs_only_parent(root: Path, sha: str) -> str | None:  # the archive commit's parent sha when it changed only docs and ci_docs_only is on (#1588)
    if not _ci_docs_only_on(root):
        return None
    try:  # a git error is not docs only
        names = subprocess.run(["git", "-C", str(root), "diff-tree", "--no-commit-id", "--name-only", "-r", "-z", "--no-renames", sha],
                               capture_output=True)
        parent = subprocess.run(["git", "-C", str(root), "rev-parse", f"{sha}^"], capture_output=True, text=True)
    except OSError:
        return None
    files = [n for n in names.stdout.split(b"\0") if n]
    if names.returncode or parent.returncode or not files or not all(n.endswith(b".md") or n.startswith(b"docs/") for n in files):
        return None
    return parent.stdout.strip() or None


def stamp_line(root: Path, sha: str, state: str = "committed") -> str:  # the one `stamp:` line of a finish: the run to make, or `stamp: none (<why>)` (#1246)
    try:  # a read error means no gates
        import ship_tool
        import testcmd
        tool = ship_tool.name()
        kv = testcmd.read_maxapp(root)
    except Exception:  # noqa: BLE001
        tool, kv = None, {}
    if tool is None:
        return "stamp: none (no ship tool configured: set \"ship_tool\" in machine.json or SUPERLITE_SHIP_TOOL, docs/config.md)"
    gates = ((f"{tool} test", kv.get("test_paths")), (f"{tool} smoke", kv.get("smoke_plan") and kv.get("ui_paths")))
    cmds = " and ".join(cmd for cmd, on in gates if on)
    if not cmds:
        return f"stamp: none (no ship gate: {root}/.{tool} sets no test_paths and no smoke_plan with ui_paths)"
    if state == "committed":
        parent = _docs_only_parent(root, sha)
        if parent:
            return (f"stamp: the archive commit {sha[:10]} changed only docs (*.md or docs/; ci_docs_only is on): {tool} ship "
                    f"may take the {cmds} stamp of its parent {parent[:10]} for HEAD and checks that stamp itself; run {cmds} in "
                    f"{root} only when {tool} ship reports a missing stamp, and commit nothing after it (#1175, #1588)")
        return (f"stamp: the archive commit {sha[:10]} is newer than every full run; {tool} ship needs a stamp for HEAD's "
                f"exact tree: run {cmds} in {root} now and commit nothing after it (#1175)")
    if state == "failed":
        return f"stamp: the archives are not committed; commit them, then run {cmds} in {root} and commit nothing after it (#1246)"
    if state == "checkpoints":
        return "stamp: none (no archive commit: this run's tasks are checkpoints; finish names the run after sl autocommit apply)"
    return f"stamp: no archive commit; {tool} ship needs a stamp for HEAD's exact tree: run {cmds} in {root} unless they already ran green on it, and commit nothing after it (#1246)"


def dirty_line(root: Path, files: Collection[str]) -> str | None:  # spawns; warns of uncommitted paths outside `files` and .superlite/; None when none or git fails
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import worktree
        prefix = worktree.git(root, "rev-parse", "--show-prefix")[1]  # status names are relative to the git toplevel
        r = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "-z", "--untracked-files=normal", "--", ".", ":!.build"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")  # unstripped: a status code may start with a space
    except OSError:
        return None
    if r.returncode:
        return None
    entries = iter(r.stdout.split("\0"))
    others = []
    for entry in entries:
        if not entry:
            continue
        if "R" in entry[:2] or "C" in entry[:2]:
            next(entries, None)  # the old name of a rename or copy
        name = entry[3:].removeprefix(prefix)
        if name not in files and not name.startswith(".superlite/"):
            others.append(name)
    if not others:
        return None
    more = f" (+{len(others) - 5} more)" if len(others) > 5 else ""
    return (f"WARNING: uncommitted changes outside the archives: {len(others)} file(s) ({', '.join(others[:5])}{more}); "
            "commit them before the full run: a dirty tree gets no test stamp (#1175)")


CONVENTIONAL_SUBJECT = re.compile(r"^(?:\{type\}|[a-z]+)(?:\([^)]*\))?!?: ")
COMMITLINT_FILES = (".commitlintrc", *(f".commitlintrc.{x}" for x in ("json", "yaml", "yml", "js", "cjs", "mjs", "ts", "cts")),
                    *(f"commitlint.config.{x}" for x in ("js", "cjs", "mjs", "ts", "cts")))


def archive_subject(plan: str, root: Path, stem: str) -> str:  # conventional `chore(superlite): archive run <stem>` when the project's commit subjects are conventional, else the plain archive subject (#1375)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import autocommit
    root = Path(root)
    conventional = bool(CONVENTIONAL_SUBJECT.match(autocommit.subject_template(plan, str(root))))
    if not conventional:
        conventional = any((root / name).is_file() for name in COMMITLINT_FILES)
    if not conventional:
        try:
            pkg = json.loads((root / "package.json").read_text(encoding="utf-8"))
            conventional = isinstance(pkg, dict) and "commitlint" in pkg
        except (OSError, ValueError):
            pass
    if conventional:
        return f"chore(superlite): archive run {stem}"
    return f"Archive run {stem}: plan, build report and ledger"


def archive_lines(root: Path, plan_path: str, kept: Iterable[str], checkpoints: bool, trailers: Iterable[str] = (), only: bool = False) -> list[str]:  # spawns; commits the archives and says what is left to do; `only` commits and lists exactly `kept` (a follow-up ledger, #1571)
    files = list(kept) if only else archive_files(root, plan_path, kept)
    listed = f"archived: {', '.join(files)}"
    if checkpoints:  # the run's work is uncommitted by design: no git call
        return [f"{listed} (not committed: this run's tasks are checkpoints; run sl autocommit apply, then sl finish again)",
                stamp_line(root, "", "checkpoints")]
    import run_archive
    stem = run_archive.archive_target(plan_path, str(root / ".superlite"))[1] or Path(plan_path).stem  # the topic stem of a .superlite plan (#1560)
    subject = archive_subject(plan_path, root, stem)
    state, detail = commit_archives(root, files, subject, list(trailers))
    out: list[str | None]
    if state == "committed":
        out = [f"{listed} (committed {detail[:10]}: they outlive the worktree)", stamp_line(root, detail)]
    elif state == "unchanged":
        out = [f"{listed} (already committed: no change)", stamp_line(root, "", "unchanged")]
    else:
        out = [f"{listed} (not committed: {detail}; commit them with the branch before the full run)", stamp_line(root, "", "failed")]
    out.append(dirty_line(root, files))
    return [ln for ln in out if ln]


def summary(ledger: str | Path, log: str | Path, lint_log: str | Path | None = None, plan: str | None = None, sl_dir: str | Path | None = None, end_plan: str | None = None, archive: bool = False, trailers: Iterable[str] = ()) -> str:
    if lint_log is None:  # the state folder's lint log (#1131)
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import state
        lint_log = state.default_dir() / "lint-log.jsonl"
    rulings, commits, _ = read_ledger(ledger)
    plan_path = plan if plan is not None else _run_plan(Path(ledger).resolve().parent)  # "" means none
    have = set(rulings)
    rulings = rulings + [r for r in dict.fromkeys(plan_rulings(plan_path)) if r not in have]
    have = set(rulings)
    rulings = rulings + [r for r in dict.fromkeys(plan_rulings(Path(ledger).resolve().parent / "notes.md")) if r not in have]
    incidents = open_incidents(log, load_run_summaries(sl_dir or Path(ledger).parent), ledger)
    out = ["# superlite run summary", ""]
    run_sd = Path(ledger).resolve().parent
    inline = None  # (base, commits) of a run with no plan document and no commit line (#668)
    inline_rev: list[str] = []
    inline_run_base = None  # base of such a run, also with zero commits (#1793)
    if not commits and not plan:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import orchestrator
        if plan == "" or orchestrator.plan_file(run_sd) is None:
            inline = inline_commits(run_sd)
            inline_rev = inline_review(run_sd)  # the owed final review of an inline build (#1794)
            inline_run_base = inline[0] if inline else inline_base(run_sd)
            have = set(rulings)
            rulings = rulings + [r for r in spec_rulings(run_sd) if r not in have]
    have = set(rulings)
    rulings = rulings + [r for r in resolution_rulings(log) if r not in have]  # accepted or wontfix resolutions (#1580)
    cp = checkpoint_note(ledger)  # checkpoint mode: nothing was committed
    if inline:
        out.append(f"commits: {len(inline[1])} (branch commits since {inline[0][:10]}, inline run)")
        out += [f"- {sha[:10]} {subject}".rstrip() for sha, subject in inline[1]]
    else:
        out.append(f"{'checkpoints' if cp else 'commits'}: {len(commits)}")
        out += [f"- {t} {sha[:10]} {title}".rstrip() for t, sha, title in commits]
    if inline_run_base:
        gaps = inline_red(run_sd, inline_run_base, log)
        if gaps:
            out.append(f"red runs: {len(gaps)} missing")
            out += [f"- {gap}" for gap in gaps]
    out += cp
    out.append("")
    out.append(f"rulings: {len(rulings)}")
    out += [f"- {r}" for r in rulings]
    if not rulings:
        out.append("- none recorded: finish reads Ruling: lines in progress.md, notes.md, the plan and spec.md, and incidents closed with sl incident resolve --file F --line N --resolution accepted --ruling \"TEXT\" (or wontfix)")
    out.append("")
    scope = scope_rulings(rulings)
    if scope:
        out.append(f"scope rulings: {len(scope)}")
        out += [f"- {r}" for r in scope]
        out.append("")
    out.append(corrections_line(ledger, plan))
    out.append("")
    import next_tasks  # lazy
    held = {t: r for t, r in next_tasks.held_tasks(ledger).items() if t not in {c[0] for c in commits}}
    if held:
        out.append(f"held: {len(held)} (still waiting for a human step)")
        out += [f"- {t}: {r}" for t, r in held.items()]
        out.append("- release one: sl hold --release Tn")
        out.append("")
    res, newer, n_newer = test_result(ledger)
    nm = lambda r: f"recorded {r['mode']}" if r["recorded"] else r["mode"]
    fmt = lambda r: f"{r['passed']} passed, {r['failed']} failed, {r['skipped']} skipped in {r['seconds']:.1f}s"
    after, after_quiet = after_split(ledger, run_sd.parent, plan_path or None) if res and res["mode"] == "full" and not res["recorded"] else ([], [])
    ci = None if res and res["mode"] == "full" and not res["recorded"] and not after else ci_line(run_sd)  # a green CI run of HEAD is the full run (#668)
    if ci:
        out.append(ci)
        if res:
            out.append(f"- local {nm(res)} run (not the run's result): {fmt(res)}")
    elif res:
        out.append(f"tests ({res['mode']}{', recorded' if res['recorded'] else ''}): {fmt(res)}")
        if newer:
            out.append(f"- newer {nm(newer)} run (not the run's result): {fmt(newer)}" if n_newer == 1
                       else f"- {n_newer} newer {nm(newer)} runs (not the run's result), newest: {fmt(newer)}")
        if after:
            out.append(f"- committed after this full run: {', '.join(after)} (it does not cover them; rerun sl run_tests --full)")
        if after_quiet:
            out.append(f"- committed after this full run, no test input changed: {', '.join(after_quiet)} (plan, spec or not_code paths only; no rerun needed)")
    else:
        out.append("tests: none recorded")
    out += packet_lines(sl_dir or Path(ledger).parent)
    out += review_lines(sl_dir or Path(ledger).parent)  # spawns
    out += inline_rev
    out.append("")
    out.append(unblocked_report(ledger, lint_log))  # see unblocked_report
    out.append("")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import orchestrator
    out.append(orchestrator.summary_line(Path(ledger).resolve().parent))  # mode, and the approval time in human mode
    stops = stops_line(read_stops(log))
    if stops:
        out.append(stops)
    out.append("superlite friction this run (broken, slow, unclear, repeated work)? "
               "`sl feedback add \"<what, where, expected>\"` once per finding")
    out.append("")
    cr = Path(ledger).with_name("chain-rulings.json")  # sequential rulings lint accepted, with the minutes they cost
    try:
        accepted = json.loads(cr.read_text(encoding="utf-8", errors="replace")) if cr.is_file() else []
    except ValueError:
        accepted = []
    out.append(f"sequential rulings accepted: {len(accepted)}")
    out += [f"- {a}" for a in accepted]
    out.append("")
    if plan is not None:
        out.append(history_section(plan, sl_dir or str(Path(ledger).parent)))  # see history_section
        out.append("")
    kept = []
    why = ""
    root = run_sd.parent
    if archive and plan_path and Path(plan_path).is_file():
        import run_archive
        kept = run_archive.keep_in_plans(str(plan_path), str(run_sd))  # fails open
        if not kept:
            why = run_archive.archive_target(str(plan_path), str(run_sd))[2]
            if why:
                out.append(f"archived: none ({why}; sl orchestrator end keeps the plan, build report and progress.md in {run_archive.archive_dir(run_sd)})")
    if kept:
        out += archive_lines(root, plan_path, kept, bool(cp), trailers)
        out.append("")
    elif archive and not plan_path and run_sd.name == ".superlite":  # an inline run: its ledger goes beside the earlier planned run's plan (#1571)
        import run_archive
        earlier, files = run_archive.keep_followup(str(run_sd))  # fails open
        if files:
            out += archive_lines(root, earlier, files, bool(cp), trailers, only=True)
        else:
            out += ["progress.md: not archived in the repository (no earlier planned run of this checkout); "
                    f"sl orchestrator end moves it to {run_archive.archive_dir(run_sd)}/",
                    stamp_line(root, "", "none")]
        out.append("")
    elif archive:  # nothing archived: the stamp line still answers (#1246)
        out += [stamp_line(root, "", "none"), ""]
    out.append(f"open incidents: {len(incidents)} ({len(ranked_incidents(incidents))} distinct)")
    out += group_incidents(incidents)
    if incidents:  # the close form for one an obsolete or fixed one (#116)
        out.append("- close one: sl incident resolve --file F --line N --ruling \"TEXT\" (file and line as listed)")
        bulk = bulk_close_line(incidents)
        assert bulk is not None  # None only without incidents
        out.append(bulk)
    try:  # warn only (#493)
        out += moved_lines(Path(ledger).resolve().parent, plan or None)
    except Exception:
        pass
    try:  # a hint only: finish never fails over it
        import state
        sd = Path(ledger).resolve().parent
        other = state.live_owner(sd)
        if other:
            out.append(f"this run belongs to session {other}: run `sl orchestrator takeover --plan {sd}` before `sl orchestrator end`")
    except Exception:
        pass
    end_plan = plan if end_plan is None else end_plan
    out.append(f"next: sl orchestrator end{' --plan ' + end_plan if end_plan else ''}" + END_TAIL)  # the last line (#497)
    return "\n".join(out) + "\n"


def drop_trees(sd: str | Path) -> None:  # best effort: drop the run's idle test trees and orphaned DerivedData, one stderr line (#614)
    try:
        if Path(sd).name != ".superlite":
            return
        import trees
        dropped = trees.clean_idle(Path(sd).parent)
        n, freed = trees.sweep_derived_data()
        if dropped or n:
            print(f"finish: removed {len(dropped)} test tree(s) and {n} orphaned DerivedData folder(s), {freed / 1024 ** 3:.1f} GB", file=sys.stderr)
    except Exception:  # cleanup never changes the exit code or stdout
        pass


def open_render_edits(sd: str | Path) -> list[str]:  # the root-relative files of `.superlite/render-edits.json` still applied (#547); [] when none or unreadable
    try:
        files = json.loads((Path(sd) / "render-edits.json").read_text(encoding="utf-8")).get("files")
    except (OSError, ValueError, AttributeError):
        return []
    return sorted(files) if isinstance(files, dict) else []


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import state
    ap.add_argument("--ledger", help="default: progress.md in the run folder (--plan's own, else the session's run)")
    ap.add_argument("--log", help="default: incidents.jsonl in the run folder")
    ap.add_argument("--plan", help="record this run into history (needs .superlite/metrics.jsonl); its run folder is the default")
    ap.add_argument("--lint-log", help="default: lint-log.jsonl next to the ledger")
    ap.add_argument("--trailer", action="append", default=[], help='"Key: value" line ending the archive commit message; repeatable')
    a = ap.parse_args(argv)
    sd = state.for_plan(a.plan) if a.plan else state.resolve()  # the defaults follow --plan once its run started (#178)
    ledger, log = a.ledger or str(sd / "progress.md"), a.log or str(sd / "incidents.jsonl")
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    import autocommit
    _, trailers, error = autocommit.apply_options([f"--trailer={v}" for v in a.trailer])  # the check `autocommit apply` makes
    if error:  # before anything is written
        print(f"finish: {error.removeprefix('apply: ')}")  # the check is autocommit's, the command is not
        return 2
    open_edits = open_render_edits(Path(ledger).parent)  # the ledger sits in the run folder (#547)
    if open_edits:
        print(f"BLOCKED: render edits still applied: {', '.join(open_edits)}; run sl render_edit restore first")
        return 2
    plan = a.plan
    import orchestrator
    if plan and (Path(plan).is_dir() or Path(plan).name == ".superlite"):  # a run folder, also a bare `.superlite` that state resolves from a subfolder: its plan file, "" when it has none (an inline run, #668)
        found = orchestrator.plan_file(state.plan_dir(plan))
        plan = str(found) if found else ""
    elif not plan and orchestrator.plan_file(sd) is None:
        plan = ""
    sys.stdout.write(summary(ledger, log, a.lint_log or str(Path(ledger).with_name("lint-log.jsonl")), plan, end_plan=a.plan or "", archive=True, trailers=trailers))
    log_auto(auto_stops(log), str(Path(log).resolve()))  # after the summary: a feedback failure never costs the closing text (#140)
    drop_trees(sd)  # the run's trees are not needed after the summary (#614)
    return 0


if __name__ == "__main__":
    sys.exit(main())
