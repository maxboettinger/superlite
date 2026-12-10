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
# Complexity notation:
#   R = lines in the progress ledger, I = lines in the incident log, C = commits and G = rulings found,
#   w = width of one line, F = failures listed in the newest test summary
from __future__ import annotations  # O(1)
import argparse  # O(1)
import json  # O(1)
from datetime import datetime, timedelta  # O(1)
import re  # O(1)
import subprocess  # O(1)
import io  # O(1)
import sys  # O(1)
import time  # O(1)
from collections import Counter  # O(1)
from pathlib import Path  # O(1)
from types import ModuleType  # O(1)
from typing import TYPE_CHECKING, Any  # O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Callable, Collection, Iterable, Mapping, Sequence  # O(1)

DEFAULT_LEDGER = ".superlite/progress.md"  # O(1)
DEFAULT_LOG = ".superlite/incidents.jsonl"  # O(1)
DEFAULT_LINT_LOG = ".superlite/lint-log.jsonl"  # O(1)
END_TAIL = " (archives the run markers; the coordinator guard blocks every edit, a merge-conflict fix too, until it runs)"  # O(1)
UNBLOCKED = re.compile(r"^\s*[-*+]?\s*unblocked:\s*dispatched\s+((?:[A-Z]{1,3}\d+[A-Za-z]?\s*)+?)\s*at\s+(\d\d:\d\d:\d\d)")  # O(1)

RULING = re.compile(r"^\s*(?:[-*+]\s+)?(?:\*\*)?Ruling:(?:\*\*)?\s*(.*?)\s*$")  # O(1)
COMMIT = re.compile(r"^\s*[-*+]?\s*commit\s+([A-Z]{1,3}\d+[A-Za-z]?)\s+([0-9a-f]{7,40})\s*(.*?)\s*$")  # O(1)
TESTS = re.compile(r"^\s*[-*+]?\s*tests\s+(\w+)\s+passed=(\d+)\s+failed=(\d+)"  # O(1)
                   r"\s+skipped=(\d+)\s+seconds=([\d.]+)(\s+recorded)?")  # O(1)


SCOPE = re.compile(r"^\[scope\]\s*(.*)$", re.I | re.S)  # O(1)


def scope_rulings(rulings: Iterable[str]) -> list[str]:  # O(G*w) the texts of the rulings tagged `[scope]`; an empty text is not one
    out: list[str] = []  # O(1)
    for r in rulings:  # O(G)
        m = SCOPE.match(r.strip())  # O(w)
        if m and m.group(1).strip():  # O(1)
            out.append(m.group(1).strip())  # O(1)
    return out  # O(1)


def read_ledger(path: str | Path) -> tuple[list[str], list[tuple[str | Any, ...]], tuple[str | Any, ...] | None]:  # O(R*w)
    p = Path(path)  # O(1)
    if not p.exists():  # O(1) stat
        return [], [], None  # O(1)
    rulings, commits, tests = [], [], None  # O(1)
    for line in p.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").split("\n"):  # O(R) iterations; read + split O(ledger bytes)
        m = RULING.match(line)  # O(w) regex
        if m:  # O(1)
            rulings.append(m.group(1))  # O(1)
            continue  # O(1)
        m = COMMIT.match(line)  # O(w) regex
        if m:  # O(1)
            commits.append(m.groups())  # O(1)
            continue  # O(1)
        m = TESTS.match(line)  # O(w) regex
        if m:  # O(1)
            tests = m.groups()  # O(1)
    return rulings, commits, tests  # O(1)


def test_result(ledger: str | Path) -> tuple[dict[str, Any] | None, dict[str, Any] | None, int]:  # O(R*w) (result, newer run, count of runs after the result); (None, None, 0) when no tests line
    p = Path(ledger)  # O(1)
    try:  # O(1)
        text = p.read_text(encoding="utf-8", errors="replace")  # O(ledger bytes)
    except OSError:  # O(1)
        return None, None, 0  # O(1)
    runs = []  # O(1)
    for line in text.replace("\r\n", "\n").split("\n"):  # O(R)
        m = TESTS.match(line)  # O(w) regex
        if m:  # O(1)
            mode, pa, fa, sk, sec, rec = m.groups()  # O(1)
            runs.append({"mode": mode, "passed": int(pa), "failed": int(fa), "skipped": int(sk), "seconds": float(sec), "recorded": bool(rec)})  # O(1)
    if not runs:  # O(1)
        return None, None, 0  # O(1)
    i = max((k for k, r in enumerate(runs) if r["mode"] == "full" and not r["recorded"]), default=len(runs) - 1)  # a recorded run never counts as the full run (#593) | O(R)
    after = runs[i + 1:]  # O(R)
    return runs[i], (after[-1] if after else None), len(after)  # O(1)


def commits_after_full(ledger: str | Path) -> list[str]:  # O(R*w) task ids committed after the last full (non-recorded) tests line, first-seen order; [] when none
    try:  # O(1)
        text = Path(ledger).read_text(encoding="utf-8", errors="replace")  # O(ledger bytes)
    except OSError:  # O(1)
        return []  # O(1)
    out: list[str] = []  # O(1)
    seen_full = False  # O(1)
    for line in text.replace("\r\n", "\n").split("\n"):  # O(R)
        m = TESTS.match(line)  # O(w) regex
        if m:  # O(1)
            if m.group(1) == "full" and not m.group(6):  # O(1)
                out = []  # O(1)
                seen_full = True  # O(1)
            continue  # O(1)
        m = COMMIT.match(line)  # O(w) regex
        if m and seen_full and m.group(1) not in out:  # O(C)
            out.append(m.group(1))  # O(1)
    return out  # O(1)


def _pt_review() -> ModuleType | None:  # O(1) after the first import; None when pt_review cannot be imported
    """pt_review (it pulls in plan_tools and more), or None: the closing summary must not die over its filter."""
    here = str(Path(__file__).resolve().parent)  # O(1)
    if here not in sys.path:  # O(path entries)
        sys.path.insert(0, here)  # O(1)
    try:  # O(1)
        import pt_review  # lazy | O(1)
    except Exception:  # noqa: BLE001 (ImportError, or any error raised while it loads) | O(1)
        return None  # O(1)
    return pt_review  # O(1)


def load_test_summary(sl_dir: str | Path) -> dict[str, Any] | None:  # O(file) the newest test summary, as the review packet reads it; None when absent or unreadable
    pt = _pt_review()  # O(1)
    if pt is None:  # O(1)
        return None  # O(1)
    return pt.load_summary(pt.newest_summary_path(Path(sl_dir) / "test-summary.json"))  # O(file)


def load_run_summaries(sl_dir: str | Path) -> list[dict[str, Any]]:  # O(S*file) every test summary of the run, newest first; [] when none
    pt = _pt_review()  # O(1)
    if pt is None:  # O(1)
        return []  # O(1)
    return pt.run_summaries(Path(sl_dir) / "test-summary.json")  # O(S*file)


def _stale(pt: ModuleType, entry: dict[str, Any], summary: dict[str, Any] | list[dict[str, Any]] | None) -> bool:  # O(S*F) summary: one summary dict, or a newest-first list of them
    try:  # O(1)
        runs = summary if isinstance(summary, list) else [summary]  # O(1)
        stale: bool = pt.stale_in_run(entry, [r for r in runs if r])  # O(S*F)
        return stale  # O(1)
    except (TypeError, ValueError, AttributeError):  # a structurally malformed summary keeps the incident open | O(1)
        return False  # O(1)


def _logged_open(path: str | Path) -> list[dict[str, Any]]:  # O(I*w) the plain filter, used when pt_review cannot be imported
    p = Path(path)  # O(1)
    out = []  # O(1)
    if not p.exists():  # O(1) stat
        return out  # O(1)
    for ln in p.read_text(encoding="utf-8", errors="replace").splitlines():  # O(I) iterations; read O(log bytes)
        try:  # O(1)
            e = json.loads(ln)  # O(w)
        except json.JSONDecodeError:  # O(1)
            continue  # O(1)
        if (isinstance(e, dict) and "file" in e and e.get("kind") != "verified"  # O(1)
                and e.get("resolution") in (None, "open", "unresolved")):  # O(1)
            out.append(e)  # O(1)
    return out  # O(1)


def _git_top(path: Path) -> Path | None:  # O(1) + spawn; the git toplevel of the log's folder, None outside git or on any error
    try:  # O(1)
        import worktree  # O(1)
        rc, top, _ = worktree.git(path.resolve().parent, "rev-parse", "--show-toplevel")  # O(1) + spawn
        return Path(top.strip()) if not rc and top.strip() else None  # O(1)
    except Exception:  # noqa: BLE001 | O(1)
        return None  # O(1)


def _drop_gone_and_ruled(pt: ModuleType, path: Path, entries: list[dict[str, Any]], top: Path | None, ledger: str | Path | None = None) -> list[dict[str, Any]]:  # O(I*R*m + I) outside git (top None) the gone-file filter is skipped
    try:  # O(1)
        if top is not None:  # O(1)
            entries = pt.split_gone(top, entries, None)[0]  # O(I)
        rulings = pt.ledger_rulings(Path(ledger) if ledger else path.with_name("progress.md"))  # O(ledger bytes)
        return [e for e in entries if not pt.ruled(e, rulings)]  # O(I*R*m)
    except Exception:  # noqa: BLE001 | O(1)
        return entries  # O(1)


def open_incidents(path: str | Path, summary: dict[str, Any] | list[dict[str, Any]] | None = None, ledger: str | Path | None = None) -> list[dict[str, Any]]:  # O(I*w + I*F)
    """Open incidents as the review packet counts them: with a test summary, a test-failure the newest run shows green
    is not open; a location's entries count only after its newest resolved entry; a resolution outside
    pt_review.RESOLVED (`partial` too) is open."""
    pt = _pt_review()  # O(1)
    if pt is None:  # O(1)
        return _logged_open(path)  # O(I*w)
    top = _git_top(Path(path))  # O(1) + spawn
    entries = pt.read_incidents(Path(path), top)  # O(I) every parsed entry, resolved ones included; paths as the packet normalizes them
    entries = _drop_gone_and_ruled(pt, Path(path), entries, top, ledger)  # O(I*R*m + I) as the packet leaves them out (B127)
    entries = [e for e in entries if not _stale(pt, e, summary)]  # the packet drops stale test failures before it counts open entries | O(I*F)
    try:  # a run_tests failure whose test file changed after it was logged is outdated, as `sl incident resolve` rules (#1775) | O(K*(B + F*d))
        import state  # O(1) a sibling script, on sys.path since _pt_review | O(1)
        outdated = {id(e) for e, _ in pt.outdated_incidents(top or state.project(Path(path).resolve().parent), entries, None)}  # a private log has no git top: the launch checkout | O(K*(B + F*d))
        entries = [e for e in entries if id(e) not in outdated]  # O(I)
    except Exception:  # noqa: BLE001 | O(1)
        pass  # O(1) keep the entries
    return pt.open_entries(entries, [])  # O(I) the packet's open filter; the stale ones are gone already


def ranked_incidents(incidents: Iterable[dict[str, Any]]) -> list[tuple[tuple[Any, ...], int]]:  # O(I) hashing + O(G log G) sort
    """Distinct (file, line, kind, context) groups with their counts, most frequent first, ties in log order."""
    counts = {}  # group -> count, insertion order is log order | O(1)
    for e in incidents:  # O(I) iterations
        key = (e["file"], e["line"], e.get("kind") or "unknown", e.get("context", ""))  # O(w) hash
        counts[key] = counts.get(key, 0) + 1  # O(1)
    return sorted(counts.items(), key=lambda kv: -kv[1])  # O(G log G); stable sort keeps log order on ties


def group_incidents(incidents: Iterable[dict[str, Any]], limit: int = 15) -> list[str]:  # O(I + G log G + limit*w)
    """Summary lines for the open incidents: identical ones collapse to `Nx`, at most `limit` lines then a more line."""
    ranked = ranked_incidents(incidents)  # O(I + G log G)
    lines = []  # O(1)
    for (file, line, kind, context), n in ranked[:limit]:  # O(limit) iterations
        prefix = f"{n}x " if n > 1 else ""  # O(1)
        lines.append(f"- {prefix}{file}:{line} [{kind}] {context}")  # O(w)
    if len(ranked) > limit:  # O(1)
        lines.append(f"- (+{len(ranked) - limit} more)")  # O(1)
    return lines  # O(1)


STOP_KINDS = ("rule-block", "rule-rewrite", "guard-error", "no-result")  # incident kinds the hooks, lint and run_tests log for a stop | O(1)
UNRESOLVED = ("", "none", "open", "unresolved")  # as commit_task reads a block's state | O(1)


def _is_scope_block(e: Mapping[str, Any]) -> bool:  # O(w) a commit_task block of the raw row that names no error: its context is `change outside Owns` or `blocked by commit_task`
    reason = re.sub(r"^[A-Z]{1,3}\d+[A-Za-z]?:\s*", "", " ".join(str(e.get("context") or "").split()))  # O(w)
    reason = reason.removesuffix("; nothing committed").strip()  # O(w)
    return reason.startswith("change outside Owns") or "blocked by commit_task" in reason  # O(w)


def _error_target(file: str, line: str | int | None, context: object) -> str:  # O(w) a commit_task block's target: file[:line] plus the error, cut at 150 chars
    reason = re.sub(r"^[A-Z]{1,3}\d+[A-Za-z]?:\s*", "", " ".join(str(context or "").split()))  # drop the task prefix | O(w)
    reason = reason.removesuffix("; nothing committed").strip()  # O(w)
    if reason.startswith("change outside Owns") or "blocked by commit_task" in reason:  # a scope block names no error | O(1)
        reason = ""  # O(1)
    try:  # O(1)
        n = int(line or 0)  # O(1)
    except (TypeError, ValueError):  # O(1)
        n = 0  # O(1)
    head = f"{file}:{n}" if n > 0 else file  # O(1)
    return f"{head} {reason[:150]}" if reason else head  # O(1)


def _stop_pairs(path: str | Path, commands: bool = False, close: bool = False) -> list[tuple[tuple[str, ...], dict[str, Any]]]:  # O(I*w) (row, log entry) per stop, in log order; see read_stops; `close` drops commit_task blocks a later row of their file and line resolved
    """Superlite-side stops from the incident log: the kinds in STOP_KINDS, and an open `exception` of commit_task (a
    commit scope block or a refused commit). `tool` is the entry's `tool` (the hook or command that stopped), else its
    `agent`; hook entries carry no file, so `target` is the entry's `target`, else its file.
    A rule-block row's `rule` and `cwd` follow the target as ` (rule R, cwd C)`, ` (rule R)` or ` (cwd C)` (#233).
    With `commands`, each tuple gains the row's `command` (B428) as a 4th item on one line, "" for a row without one (#1398).
    With `close`, a commit_task block is open only until a later row of the same file and line carries a resolution (feedback, #1558)."""
    p = Path(path)  # O(1)
    out: list[tuple[tuple[str, ...], dict[str, Any]]] = []  # O(1)
    if not p.is_file():  # O(1)
        return out  # O(1)
    entries: list[dict[str, Any]] = []  # O(1)
    for ln in p.read_text(encoding="utf-8", errors="replace").splitlines():  # O(I) iterations
        try:  # O(1)
            e = json.loads(ln)  # O(w)
        except ValueError:  # O(1)
            continue  # O(1)
        if isinstance(e, dict):  # O(1)
            entries.append(e)  # O(1)
    open_at: dict[tuple[str, str], list[int]] = {}  # (file, line) -> positions of its open commit_task blocks | O(1)
    for i, e in enumerate(entries if close else ()):  # O(I) a later resolution closes the earlier open blocks of its location, the newest row decides
        loc = (str(e.get("file") or ""), str(e.get("line") or 0))  # O(1)
        if str(e.get("resolution") or "").lower() in UNRESOLVED:  # O(1)
            if e.get("kind") == "exception" and e.get("agent") == "commit_task":  # O(1)
                open_at.setdefault(loc, []).append(i)  # O(1)
        elif e.get("kind") != "verified":  # a row of any agent (`incident resolve` writes the coordinator's) closes the location | O(1)
            open_at.pop(loc, None)  # O(1)
    live = {i for v in open_at.values() for i in v}  # O(I)
    for i, e in enumerate(entries):  # O(I) iterations
        kind = e.get("kind")  # O(1)
        if kind == "exception" and e.get("agent") == "commit_task":  # O(1)
            if (i not in live) if close else (str(e.get("resolution") or "").lower() not in UNRESOLVED):  # a resolved block is no stop | O(1)
                continue  # O(1)
        elif kind not in STOP_KINDS:  # O(1)
            continue  # O(1)
        if kind == "no-result" and e.get("signal"):  # a signal-killed run is no bug (#548) | O(1)
            continue  # O(1)
        file = str(e.get("file") or "")  # O(1)
        target = str(e.get("target") or ("" if file in ("", "-") else file))  # O(1)
        if kind == "exception" and e.get("agent") == "commit_task" and file not in ("", "-") and not e.get("target"):  # O(1)
            target = _error_target(file, e.get("line"), e.get("context"))  # O(w)
        extra = [f"{k} {' '.join(str(e[k]).split())}" for k in ("rule", "cwd") if e.get(k)]  # O(w)
        if extra:  # O(1)
            target += " (" + ", ".join(extra) + ")"  # O(w)
        row: tuple[str, ...] = (kind, str(e.get("tool") or e.get("agent") or "unknown"), target)  # O(1)
        out.append((row + (" ".join(str(e.get("command") or "").split()),) if commands else row, e))  # O(w)
    return out  # O(1)


def read_stops(path: str | Path, commands: bool = False) -> list[tuple[str, ...]]:  # O(I*w) the stops of a run: (kind, tool, target) per incident, in log order
    return [row for row, _ in _stop_pairs(path, commands, close=True)]  # O(I)


def stops_line(stops: Iterable[Sequence[str]]) -> str | None:  # O(I + G log G) None when the run had no stops
    """`superlite stops this run: 2 rule-block (block-coordinator-edits), 1 no-result (run_tests)`: most frequent first."""
    counts = {}  # (kind, tool) -> count, insertion order is log order | O(1)
    for kind, tool, *_ in stops:  # O(I) iterations
        counts[(kind, tool)] = counts.get((kind, tool), 0) + 1  # O(1)
    if not counts:  # O(1)
        return None  # O(1)
    ranked = sorted(counts.items(), key=lambda kv: -kv[1])  # O(G log G); stable: ties keep log order
    return "superlite stops this run: " + ", ".join(f"{n} {kind} ({tool})" for (kind, tool), n in ranked)  # O(G)


def auto_stops(path: str | Path) -> list[tuple[str, ...]]:  # O(I*w) the stops to feed feedback: every open commit_task scope block folded into one entry (#1558); other stops as read_stops(commands=True)
    out: list[tuple[str, ...]] = []  # O(1)
    names: list[str] = []  # O(1)
    slot = -1  # index of the folded entry in out | O(1)
    for st, e in _stop_pairs(path, commands=True, close=True):  # O(I) iterations
        file = str(e.get("file") or "")  # O(1)
        if st[0] == "exception" and e.get("agent") == "commit_task" and file not in ("", "-") and not e.get("target") and _is_scope_block(e):  # O(w)
            if file not in names:  # O(F)
                names.append(file)  # O(1)
            if slot < 0:  # O(1)
                slot = len(out)  # O(1)
                out.append(st)  # placeholder, filled below | O(1)
            continue  # O(1)
        out.append(st)  # O(1)
    if slot >= 0:  # O(1)
        more = f", +{len(names) - 3} more" if len(names) > 3 else ""  # O(1)
        shown = ", ".join(names[:3])  # O(F)
        out[slot] = ("exception", "commit_task", f"scope blocks: {len(names)} file{'' if len(names) == 1 else 's'} outside Owns ({shown}{more})", "")  # O(1)
    return out  # O(I)


def resolution_rulings(log: str | Path) -> list[str]:  # O(I*w) the accepted or wontfix resolutions of the incident log as rulings, `<text> (incident <file>:<line>, <resolution>)`; commit_task entries are not rulings (#1580)
    out: list[str] = []  # O(1)
    try:  # O(1)
        lines = Path(log).read_text(encoding="utf-8", errors="replace").splitlines()  # O(size)
    except OSError:  # O(1)
        return out  # O(1)
    for ln in lines:  # O(I) iterations
        try:  # O(1)
            e = json.loads(ln)  # O(w)
        except ValueError:  # O(1)
            continue  # O(1)
        res = str(e.get("resolution") or "").strip().lower() if isinstance(e, dict) else ""  # O(1)
        if res not in ("accepted", "wontfix") or e.get("agent") == "commit_task":  # O(1)
            continue  # O(1)
        text = " ".join(str(e.get("context") or "").split())  # O(w)
        text = text[len(res) + 1:].strip() if text.lower().startswith(res + ":") else text  # O(w)
        r = f"{text} (incident {e.get('file')}:{e.get('line')}, {res})"  # O(w)
        if r not in out:  # O(G)
            out.append(r)  # O(1)
    return out  # O(I)


def log_auto(stops: Iterable[Sequence[str]], run: str = "") -> int:  # O(I*w) one `feedback.add_auto` per stop; the number written; never raises
    """Each stop becomes one `auto` feedback entry (tool, kind as the reason, target); triage groups the repeats.
    The target already carries a rule-block's ` (rule R, cwd C)` suffix from `read_stops` (#233)."""
    try:  # feedback is optional here: finish must not die over it | O(1)
        sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
        import feedback  # lazy | O(1)
        version = feedback.version()  # O(size of package.json)
    except Exception:  # noqa: BLE001 | O(1)
        return 0  # O(1)
    marker = Path(run).with_name("finish-auto.json") if run else None  # per run folder: stops already fed to feedback | O(1)
    have = {}  # "tool|kind|target" -> how many a finish of this run already logged: a repeat adds only the new ones | O(1)
    try:  # O(1)
        have = json.loads(marker.read_text(encoding="utf-8")) if marker and marker.is_file() else {}  # O(size)
        have = have if isinstance(have, dict) else {}  # O(1)
    except (OSError, ValueError):  # O(1)
        have = {}  # O(1)
    seen = {}  # stops of this call per key | O(1)
    written = 0  # O(1)
    for s in stops:  # O(I) iterations
        k = ""  # stays empty for a stop that fails before its key is built | O(1)
        try:  # O(1)
            kind, tool, target = s[:3]  # O(1)
            cmd = s[3] if len(s) > 3 else ""  # O(1)
            k = "|".join((tool, kind, "scope blocks" if target.startswith("scope blocks: ") else target))  # the folded scope entry has one key per run | O(w)
            seen[k] = seen.get(k, 0) + 1  # O(1)
            if seen[k] <= int(have.get(k, 0)):  # an earlier finish of this run logged it | O(1)
                continue  # O(1)
            extra = {"command": cmd} if cmd else {}  # O(1)
            if feedback.add_auto(tool, kind, target, version, **extra):  # O(w) + locked append
                written += 1  # O(1)
            else:  # not written: a later finish tries again | O(1)
                seen[k] -= 1  # O(1)
        except Exception:  # noqa: BLE001 | O(1)
            if k:  # only a counted stop gives its count back | O(1)
                seen[k] -= 1  # O(1)
    if marker:  # O(1)
        try:  # O(1)
            marker.write_text(json.dumps({k: max(n, int(have.get(k, 0))) for k, n in seen.items()}), encoding="utf-8")  # O(k)
        except OSError:  # O(1)
            pass  # O(1)
    return written  # O(1)


def _clock(t: datetime) -> str:  # O(1) HH:MM:SS
    return t.strftime("%H:%M:%S")  # O(1)


def _dispatched(path: str | Path) -> dict[str, datetime]:  # O(D*w) task -> time of its first prime dispatch in dispatch-log.jsonl; bad lines are skipped, {} when no file
    out = {}  # O(1)
    try:  # O(1)
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()  # O(size)
    except OSError:  # O(1)
        return out  # O(1)
    for ln in lines:  # O(D)
        try:  # O(1)
            e = json.loads(ln)  # O(w)
            when = datetime.fromisoformat(e["time"]).replace(tzinfo=None)  # naive like the writers, so ty 1.3 can compare | O(1)
            for t in e["fresh"]:  # O(n)
                if isinstance(t, str) and (t not in out or when < out[t]):  # O(1)
                    out[t] = when  # O(1)
        except (ValueError, KeyError, TypeError):  # O(1)
            continue  # O(1)
    return out  # O(D)


def unblocked_report(ledger: str | Path, lint_log: str | Path, dispatch_log: str | Path | None = None) -> str:  # O(R*w + L*n + D*w)
    """One line: were all stable tasks dispatched before the next patch, with the lint and ledger times behind a NO."""
    lp = Path(lint_log)  # O(1)
    if not lp.exists():  # O(1)
        return "unblocked: no lint log recorded"  # O(1)
    lints = []  # (time, pending) per lint, in file order | O(1)
    for ln in lp.read_text(encoding="utf-8", errors="replace").splitlines():  # O(L) iterations
        try:  # O(1)
            e = json.loads(ln)  # O(w)
            lints.append((datetime.fromisoformat(e["time"]).replace(tzinfo=None), list(e.get("pending") or [])))  # O(n)
        except (ValueError, KeyError, TypeError):  # O(1)
            continue  # O(1)
    if not lints:  # O(1)
        return "unblocked: no lint log recorded"  # O(1)
    ledger_p = Path(ledger)  # O(1)
    sent_at, committed, any_sent = {}, set(), False  # O(1)
    prev = lints[0][0]  # the ledger clock is read forward from the first lint | O(1)
    for line in (ledger_p.read_text(encoding="utf-8", errors="replace").splitlines() if ledger_p.exists() else []):  # O(R)
        m = UNBLOCKED.match(line)  # O(w)
        if m:  # O(1)
            any_sent = True  # O(1)
            at = datetime.combine(prev.date(), datetime.strptime(m.group(2), "%H:%M:%S").time(), tzinfo=None)  # O(1)
            at = at + timedelta(days=1) if at < prev - timedelta(hours=12) else at  # O(1)
            prev = max(prev, at)  # O(1)
            for t in m.group(1).split():  # O(tasks)
                sent_at.setdefault(t, at)  # first time naming t | O(1)
            continue  # O(1)
        m = COMMIT.match(line)  # O(w)
        if m:  # O(1)
            committed.add(m.group(1))  # O(1)
    dispatched = _dispatched(dispatch_log or Path(lint_log).with_name("dispatch-log.jsonl"))  # the prime dispatch is the decision (#804) | O(D*w)
    for t, dt in dispatched.items():  # O(n)
        any_sent = True  # O(1)
        if t not in sent_at or dt < sent_at[t]:  # O(1)
            sent_at[t] = dt  # O(1)
    offered = {}  # task -> time of the first lint whose pending holds it | O(1)
    for when, pending in lints:  # O(L)
        for t in pending:  # O(n)
            offered.setdefault(t, when)  # O(1)
    held = {}  # task -> (offered, next lint, sent) at its first pair still unsent | O(1)
    for (_, a), (bt, b) in zip(lints, lints[1:]):  # O(L)
        for t in a:  # O(n)
            if t in b and t not in held and not (t in sent_at and sent_at[t] <= bt + timedelta(seconds=1)):  # O(1)
                held[t] = (offered[t], bt, sent_at.get(t))  # O(1)
    lags = [max(0, (sent_at[t] - offered[t]).total_seconds()) for t in sent_at if t in offered]  # O(tasks)
    if lags:  # O(1)
        worst = f"max lag {max(lags):.0f}s"  # O(1)
    else:  # O(1)
        worst = "max lag n/a (no `unblocked:` lines)" if not any_sent else "max lag n/a (no logged task was offered by a lint)"  # O(1)
    missing = [t for t in lints[-1][1] if t not in sent_at and t not in committed]  # O(n)
    if held:  # O(1)
        groups = {}  # (offered, next, sent) -> ids, first-seen order | O(1)
        for t, key in held.items():  # O(h)
            groups.setdefault(key, []).append(t)  # O(1)
        parts = []  # O(1)
        for i, ((o, nx, s), ids) in enumerate(list(groups.items())[:3]):  # O(1) at most 3 groups
            why = f"sent {_clock(s)}" if s else "no unblocked: line names it"  # O(1)
            parts.append(f"{' '.join(ids)}{' still waiting at the next lint' if i == 0 else ''} (offered {_clock(o)}, next lint {_clock(nx)}, {why})")  # O(n)
        more = f", +{len(groups) - 3} more" if len(groups) > 3 else ""  # O(1)
        return f"unblocked: NO - {', '.join(parts)}{more}; {worst}"  # O(1)
    if missing:  # O(1)
        return (f"unblocked: NO - never dispatched: {' '.join(missing)} (pending at the last lint {_clock(lints[-1][0])}; "  # O(1)
                f"no unblocked: line or commit names them); {worst}")
    return f"unblocked: yes - every stable task was dispatched before the next patch; {worst}"  # O(1)


def _default_ref(g: Callable[..., tuple[int, str, str]], top: str | Path) -> str | None:  # O(1) + spawns: the default branch ref a run branched from, None when none exists
    rc, out, _ = g(top, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD")  # O(1) + spawn
    names = ([out] if not rc and out else []) + ["origin/main", "main", "master"]  # O(1)
    for n in names:  # O(1) iterations
        if g(top, "rev-parse", "--verify", "-q", f"{n}^{{commit}}")[0] == 0:  # O(1) + spawn
            return n  # O(1)
    return None  # O(1)


def inline_base(sd: str | Path) -> str | None:  # O(1) + git spawns
    """-> the base commit of an inline run: checkpoints.json `base`, else the merge-base of HEAD with the default branch. None when there is no base or any error."""
    try:  # O(1)
        sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
        import worktree  # O(1)
        g = worktree.git  # O(1)
        top = _git_top(Path(sd) / "x")  # O(1) + spawn
        if top is None:  # O(1)
            return None  # O(1)
        try:  # O(1)
            b = json.loads((Path(sd) / "checkpoints.json").read_text(encoding="utf-8")).get("base")  # O(size)
            if isinstance(b, str) and b and g(top, "rev-parse", "--verify", "-q", f"{b}^{{commit}}")[0] == 0:  # O(1) + spawn
                return g(top, "rev-parse", f"{b}^{{commit}}")[1] or None  # O(1) + spawn
        except (OSError, ValueError, AttributeError):  # O(1)
            pass  # O(1)
        ref = _default_ref(g, top)  # O(1) + spawns
        rc, mb, _ = g(top, "merge-base", "HEAD", ref) if ref else (1, "", "")  # O(1) + spawn
        return None if rc or not mb else mb  # O(1)
    except Exception:  # noqa: BLE001 | O(1)
        return None  # O(1)


def inline_commits(sd: str | Path) -> tuple[str, list[tuple[str, ...]]] | None:  # O(C) + git spawns
    """-> (base, [(sha, subject), ...]) the branch commits since the run's base (inline_base), oldest first (an inline run has no commit lines, #668).
    None when there is no base, no commit or any error."""
    try:  # O(1)
        sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
        import worktree  # O(1)
        g = worktree.git  # O(1)
        top = _git_top(Path(sd) / "x")  # O(1) + spawn
        base = inline_base(sd)  # O(1) + spawns
        if top is None or base is None:  # O(1)
            return None  # O(1)
        rc, out, _ = g(top, "log", "--reverse", "--format=%H%x00%s", f"{base}..HEAD")  # O(C) + spawn
        rows = [tuple(ln.split("\0", 1)) for ln in out.split("\n") if "\0" in ln] if not rc else []  # O(C)
        return (base, rows) if rows else None  # O(1)
    except Exception:  # noqa: BLE001 | O(1)
        return None  # O(1)


def inline_review(sd: str | Path) -> list[str]:  # O(B)
    """-> the compaction block's closing-review lines of an inline build whose final review is not approved (#1794), each `next: X` as `- X`.
    [] when approved, for the small flow, with no inline marker or on any error."""
    try:  # O(1)
        sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
        import compact_text  # O(1)
        rows = compact_text.review_lines(Path(sd))  # O(B)
        if not rows or not rows[0].startswith("final review:") or rows[0].startswith("final review: approved"):  # O(1)
            return []  # O(1)
        return [f"- {r[6:]}" if r.startswith("next: ") else r for r in rows]  # O(rows)
    except Exception:  # noqa: BLE001 | O(1)
        return []  # O(1)


def inline_red(sd: str | Path, base: str, log: str | Path) -> list[str]:  # O(files) + git spawns
    """-> the missing red runs of an inline run (fleet_io.inline_red_gaps, #1793): files changed since BASE (committed, uncommitted, untracked) against the open test-failure incidents of LOG, and the run's fixer reports. [] on any error."""
    try:  # O(1)
        sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
        import fleet_io  # O(1)
        import worktree  # O(1)
        g = worktree.git  # O(1)
        top = _git_top(Path(sd) / "x")  # O(1) + spawn
        if top is None:  # O(1)
            return []  # O(1)
        rc, ct, _ = g(top, "show", "-s", "--format=%ct", base)  # O(1) + spawn
        if rc:  # O(1)
            return []  # O(1)
        rc, changed, _ = g(top, "diff", "-z", "--name-only", "--diff-filter=AMR", base)  # O(files) + spawn
        rc2, new, _ = g(top, "ls-files", "-z", "--others", "--exclude-standard")  # O(files) + spawn
        if rc or rc2:  # O(1)
            return []  # O(1)
        files = list(dict.fromkeys(n for n in (changed + "\0" + new).split("\0") if n.strip()))  # O(files)
        return fleet_io.inline_red_gaps(sd, float(ct.strip()), files, log)  # O(r*B + n)
    except Exception:  # noqa: BLE001 | O(1)
        return []  # O(1)


def spec_rulings(sd: str | Path) -> list[str]:  # O(spec bytes) the `Ruling:` lines of <run folder>/spec.md, in order; [] when none or unreadable
    try:  # O(1)
        text = (Path(sd) / "spec.md").read_text(encoding="utf-8", errors="replace")  # O(size)
    except OSError:  # O(1)
        return []  # O(1)
    return [m.group(1) for m in (RULING.match(ln) for ln in text.replace("\r\n", "\n").split("\n")) if m]  # O(lines)


def plan_rulings(plan: str | Path | None) -> list[str]:  # O(plan bytes) the `Ruling:` lines of the plan outside fenced code blocks, in order; [] when none or unreadable
    if not plan:  # O(1)
        return []  # O(1)
    try:  # O(1)
        text = Path(plan).read_text(encoding="utf-8", errors="replace")  # O(size)
    except OSError:  # O(1)
        return []  # O(1)
    out: list[str] = []  # O(1)
    fence = None  # O(1)
    for ln in text.replace("\r\n", "\n").split("\n"):  # O(lines)
        mark = ln.lstrip()[:3]  # O(1)
        if mark in ("```", "~~~"):  # O(1)
            fence = None if fence == mark else (fence or mark)  # O(1)
            continue  # O(1)
        m = None if fence else RULING.match(ln)  # O(w)
        if m:  # O(1)
            out.append(m.group(1))  # O(1)
    return out  # O(lines)


OK_CONCLUSIONS = ("success", "skipped", "neutral")  # O(1)


def ci_full_run(top: str | Path, sha: str) -> dict[str, Any] | None:  # O(runs) + spawn (timeout 15 s)
    """-> {"name", "id", "url", "more"} when `gh run list --commit SHA` shows every run completed with success, skipped or neutral
    and one success; None on any error, timeout or other result. Never raises."""
    try:  # O(1)
        cp = subprocess.run(["gh", "run", "list", "--commit", sha, "--json", "databaseId,workflowName,name,status,conclusion,url", "--limit", "20"],  # O(1) + spawn
                            cwd=str(top), capture_output=True, text=True, timeout=15)
        if cp.returncode:  # O(1)
            return None  # O(1)
        runs = json.loads(cp.stdout)  # O(size)
        if not isinstance(runs, list) or not runs or not all(isinstance(r, dict) for r in runs):  # O(runs)
            return None  # O(1)
        if any(r.get("status") != "completed" or r.get("conclusion") not in OK_CONCLUSIONS for r in runs):  # O(runs)
            return None  # O(1)
        first = next((r for r in runs if r.get("conclusion") == "success"), None)  # O(runs)
        if first is None:  # O(1)
            return None  # O(1)
        return {"name": first.get("workflowName") or first.get("name") or "ci", "id": first.get("databaseId"),  # O(1)
                "url": first.get("url") or "", "more": len(runs) - 1}
    except Exception:  # noqa: BLE001 (OSError, timeout, bad JSON) | O(1)
        return None  # O(1)


def ci_line(sd: str | Path) -> str | None:  # O(runs) + git spawns; the `tests (full, CI)` line when HEAD is clean, pushed and its CI runs are green, else None
    try:  # O(1)
        sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
        import worktree  # O(1)
        top = _git_top(Path(sd) / "x")  # O(1) + spawn
        if top is None:  # O(1)
            return None  # O(1)
        g = worktree.git  # O(1)
        rc, st, _ = g(top, "status", "--porcelain", "--untracked-files=no")  # O(files) + spawn
        if rc or st:  # O(1)
            return None  # O(1)
        rc, sha, _ = g(top, "rev-parse", "HEAD")  # O(1) + spawn
        if rc or not sha:  # O(1)
            return None  # O(1)
        rc, rem, _ = g(top, "branch", "-r", "--contains", sha)  # O(refs) + spawn
        if rc or not rem:  # O(1)
            return None  # O(1)
        r = ci_full_run(top, sha)  # O(runs) + spawn
        if r is None:  # O(1)
            return None  # O(1)
        more = f" and {r['more']} more" if r["more"] else ""  # O(1)
        return f"tests (full, CI): {r['name']} run {r['id']}{more} green on HEAD {sha[:10]} ({r['url']})"  # O(1)
    except Exception:  # noqa: BLE001 | O(1)
        return None  # O(1)


def history_section(plan: str | None, sl_dir: str | Path) -> str:  # O(M + B + n*(n + e))
    """Append the run's rows to history (global and project), refresh stats, and report predicted against actual."""
    sl = Path(sl_dir)  # O(1)
    if plan == "":  # a run without a plan document (#668) | O(1)
        return "history: no plan document (inline run); nothing recorded"  # O(1)
    if not plan or not (sl / "metrics.jsonl").is_file():  # O(1)
        return "history: no metrics.jsonl or plan, nothing recorded"  # O(1)
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
    try:  # O(1)
        import history  # O(1)
        rows = history.record_run(plan, sl_dir)  # O(M + B)
    except Exception as e:  # noqa: BLE001 | O(1)
        return f"history: not recorded ({e})"  # O(1)
    out = [f"history: {len(rows)} rows appended"]  # predicted vs actual is the build report's job | O(1)
    try:  # O(1)
        import report  # O(1)
        out += ["", report.report_text(plan, sl_dir).rstrip("\n")]  # O(M + B + n*(n + e))
    except Exception as e:  # noqa: BLE001 | O(1)
        out.append(f"report: not produced ({e})")  # O(1)
    return chr(10).join(out)  # O(n)


def checkpoint_note(ledger: str | Path) -> list[str]:  # O(files) + git spawns; [] unless this run took hidden checkpoints
    """Lines saying nothing was committed and how to commit, when state is in checkpoint mode."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
    import autocommit  # O(1)
    sl = Path(ledger).resolve().parent  # O(1)
    try:  # O(1)
        st = json.loads((sl / "checkpoints.json").read_text(encoding="utf-8", errors="replace"))  # O(size)
    except (OSError, ValueError):  # O(1)
        return []  # O(1)
    if autocommit.is_on() or not st.get("entries"):  # O(1)
        return []  # O(1)
    files = sorted({f for e in st["entries"] for f in e["files"]})  # O(files)
    try:  # O(1)
        groups = autocommit.squash_entries(st["entries"])  # O(E + files)
        subj = autocommit.entry_subjects(groups, st.get("plan"), root=str(sl.parent))  # O(E)
    except (KeyError, TypeError, ValueError, OSError):  # O(1)
        subj = [str(e.get("title", "")) for e in st["entries"]]  # O(E)
    shown = [f"- {x}" for x in subj[:5]]  # O(1)
    if len(subj) > 5:  # O(1)
        shown.append(f"- ... +{len(subj) - 5} more")  # O(1)
    return ["", "NOTHING WAS COMMITTED: your branch is untouched and the work is uncommitted in the tree.",  # O(1)
            f"changed files: {len(files)}; hidden checkpoint refs: refs/superlite/{st['run']}/* ({len(st['entries'])})",
            "to commit: `sl autocommit apply` (one commit per task, subjects below; add `--trailer \"Key: value\"`, repeatable, for each attribution line your harness requires) or `git add -A && git commit`",
            "subjects (apply rebuilds them from the plan: edit its **Ticket:** fields or subject template before apply to change them):",
            *shown,
            "to discard the checkpoints: `sl autocommit clean`"]


def _ended(d: Mapping[str, Any]) -> float | None:  # O(1) a summary's end time (started + seconds); None when it has none
    st, sec = d.get("started"), d.get("seconds")  # O(1)
    if any(isinstance(x, bool) or not isinstance(x, (int, float)) for x in (st, sec)):  # O(1)
        return None  # O(1)
    assert isinstance(st, (int, float)) and isinstance(sec, (int, float))  # checked above | O(1)
    return st + sec  # O(1)


def _fail_ids(d: Mapping[str, Any]) -> set[str]:  # O(F)
    return {str(x).split(": ", 1)[0] for x in d.get("failures") or []}  # O(F)


def packet_lines(sl_dir: str | Path) -> list[str]:  # O(S*F + F log F)
    """Say so when the review packet predates a full run that changed the test results (#416); [] otherwise."""
    try:  # O(1)
        mtime = (Path(sl_dir) / "review-packet.md").stat().st_mtime  # O(1)
        runs = [(e, d) for d in load_run_summaries(sl_dir) if isinstance(d, dict) and (e := _ended(d)) is not None]  # O(S)
        full = [(e, d) for e, d in runs if d.get("mode") == "full" and not d.get("recorded") and e > mtime]  # O(S)
        if not full:  # O(1)
            return []  # O(1)
        end, last = max(full, key=lambda x: x[0])  # O(S)
        before = [(e, d) for e, d in runs if e <= mtime]  # O(S)
        old = _fail_ids(max(before, key=lambda x: x[0])[1]) if before else set()  # O(S + F)
        new = _fail_ids(last)  # O(F)
        green, red = sorted(old - new), sorted(new - old)  # O(F log F)
        if not green and not red:  # O(1)
            return []  # O(1)
        clock = lambda t: time.strftime("%H:%M:%S", time.localtime(t))  # O(1)
        changes = [f"- green since the packet: {i}" for i in green] + [f"- red since the packet: {i}" for i in red]  # O(F)
        out = [f"review packet: older than the last full run (packet {clock(mtime)}, full run done {clock(end)}: "  # O(1)
               f"{last.get('passed')} passed, {last.get('failed')} failed); rebuild it with `sl plan_tools packet` before trusting its test findings"]
        out += changes[:5]  # O(1)
        if len(changes) > 5:  # O(1)
            out.append(f"- (+{len(changes) - 5} more)")  # O(1)
        return out  # O(1)
    except (OSError, TypeError, ValueError, AttributeError):  # O(1)
        return []  # O(1)


def review_lines(sl_dir: str | Path) -> list[str]:  # see review_gap.gap
    """The commits made after the last final review (#1384); [] without any."""
    here = str(Path(__file__).resolve().parent)  # O(1)
    if here not in sys.path:  # O(path entries)
        sys.path.insert(0, here)  # O(1)
    import review_gap  # lazy | O(1)
    text = review_gap.line(Path(sl_dir))  # spawns
    return [text] if text else []  # O(1)


def bulk_close_line(incidents: Iterable[dict[str, Any]]) -> str | None:  # O(I)
    """The `sl incident resolve --kind K` offer with the open kinds and agents, one per (file, line); None for none."""
    last = {(e["file"], e["line"]): e for e in incidents}  # O(I)
    if not last:  # O(1)
        return None  # O(1)
    kinds = Counter(e.get("kind") or "unknown" for e in last.values())  # O(I)
    tools = Counter(t for e in last.values() if (t := e.get("agent") or e.get("tool")))  # O(I)
    parts = ["open by kind: " + ", ".join(f"{k}={n}" for k, n in sorted(kinds.items()))]  # O(k log k)
    if tools:  # O(1)
        parts.append("by agent: " + ", ".join(f"{k}={n}" for k, n in sorted(tools.items())))  # O(t log t)
    return ("- close all of one kind or tool: sl incident resolve --kind K --reason \"TEXT\" "  # O(1)
            f"({'; '.join(parts)})")


def _git_files(top: str | Path, *args: str) -> list[str]:  # O(files) + spawn: NUL-separated names of a git command, [] on failure
    import worktree  # O(1)
    rc, out, _ = worktree.git(top, *args)  # O(files) + spawn
    return [f for f in out.split("\0") if f] if not rc else []  # O(files)


def moved_lines(sd: str | Path, plan: str | None = None) -> list[str]:  # O(files) + git spawns
    """-> WARNING lines for the default branch moving in files the run owns (local ref, then origin/<name>); [] on any failure."""
    try:  # O(1)
        sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
        import worktree  # O(1)
        g = worktree.git  # O(1)
        rc, top, _ = g(Path(sd).resolve().parent, "rev-parse", "--show-toplevel")  # O(1) + spawn
        if rc or not top:  # O(1)
            return []  # O(1)
        head = g(top, "symbolic-ref", "-q", "refs/remotes/origin/HEAD")[1].rsplit("/", 1)[-1]  # O(1) + spawn
        names = [head] if head else []  # O(1)
        names += [n for n in ("main", "master") if n not in names and g(top, "show-ref", "--verify", "-q", f"refs/heads/{n}")[0] == 0 and not head]  # O(1) + spawns
        if not names:  # O(1)
            return []  # O(1)
        name = names[0]  # O(1)
        owned = None  # computed once, only when a ref moved | O(1)
        seen = set()  # O(1)
        out = []  # O(1)
        for label, ref in ((name, f"refs/heads/{name}"), (f"origin/{name}", f"refs/remotes/origin/{name}")):  # O(1)
            rc, sha, _ = g(top, "rev-parse", "--verify", "-q", ref)  # O(1) + spawn
            if rc or not sha or sha in seen:  # O(1)
                continue  # O(1)
            seen.add(sha)  # O(1)
            rc, base, _ = g(top, "merge-base", "HEAD", ref)  # O(1) + spawn
            if rc or not base or base == sha:  # O(1) unrelated, or already merged (the ref is the merge-base)
                continue  # O(1)
            moved = _git_files(top, "diff", "--name-only", "-z", base, ref)  # O(files) + spawn
            if owned is None:  # O(1)
                owned = (worktree._plan_owns(plan) if plan else []) + _git_files(top, "diff", "--name-only", "-z", base, "HEAD") + _git_files(top, "diff", "--name-only", "-z", "HEAD")  # O(files) + spawns
            hits = worktree.overlaps(moved, owned)  # O(files^2)
            if not hits:  # O(1)
                continue  # O(1)
            k = g(top, "rev-list", "--count", f"{base}..{ref}")[1]  # O(1) + spawn
            n, c = len(hits), int(k or 0)  # O(1)
            out.append(f"WARNING: {label} moved in {n} file{'s' if n != 1 else ''} this run owns ({c} commit{'s' if c != 1 else ''} "  # O(1)
                       f"since this branch left it at {base[:10]}): {worktree.shown_list(hits)}; merge {label} into this branch before shipping (finishing skill: conflict step)")
        return out  # O(1)
    except Exception:  # O(1) warn only
        return []  # O(1)


def corrections_line(ledger: str | Path, plan: str | Path | None = None) -> str:  # O(file) + spawn; size of the project's corrections file and the capture reminder
    try:  # fail open | O(1)
        sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
        import corrections  # O(1)
        if plan:  # O(1)
            import plan_tools as pt  # O(1)
            root = pt.stable_root(str(plan))  # O(d)
        else:  # O(1)
            root = _git_top(Path(ledger)) or Path(ledger).resolve().parent  # O(1) + spawn
        try:  # O(1)
            size = (Path(root) / corrections.FILE).stat().st_size  # O(1)
        except OSError:  # O(1)
            size = 0  # O(1)
        n = len(corrections.lines(root))  # O(file)
        return (f"corrections: {n} {'line' if n == 1 else 'lines'}, {size}/{corrections.MAX_BYTES} bytes ({corrections.FILE}); a user correction from this run "
                'that later runs need: sl corrections add "<rule>"')  # O(1)
    except Exception:  # O(1)
        return "corrections: unreadable"  # O(1)


def _run_plan(run_sd: Path) -> str:  # O(1) the plan file of the run folder as a string, "" when none
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
    import orchestrator  # O(1)
    found = orchestrator.plan_file(run_sd)  # O(1)
    return str(found) if found else ""  # O(1)


def plan_spec(plan: str | Path, root: Path) -> Path | None:  # O(file) the plan's `**Spec:**` file when it is a file in the checkout outside .superlite/ (root first, then the plan's folder), else None
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
    import autocommit  # O(1)
    value = autocommit.header_fields(plan).get("spec", "").split(None, 1)  # O(file)
    word = value[0].strip("`'\"") if value else ""  # O(1)
    if not word:  # O(1)
        return None  # O(1)
    top = root.resolve()  # O(d)
    for base in (root, Path(plan).resolve().parent):  # O(1) iterations
        cand = base / word  # O(1)
        res = cand.resolve()  # O(d)
        if res.is_file() and res.is_relative_to(top) and not res.is_relative_to(top / ".superlite"):  # O(d)
            return cand  # O(1)
    return None  # O(1)


def after_split(ledger: str | Path, root: Path, plan: str | Path | None) -> tuple[list[str], list[str]]:  # O(C) + git spawns; the ids committed after the full run as (needing a rerun, quiet): quiet when every file of each of its commits is the plan, its spec, a file beside it or a not_code path (#1588)
    ids = commits_after_full(ledger)  # O(R*w)
    if not ids:  # O(1)
        return [], []  # O(1)
    shas: dict[str, list[str]] = {}  # id -> its commits after the full run | O(1)
    seen_full = False  # O(1)
    for line in Path(ledger).read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").split("\n"):  # O(R)
        m = TESTS.match(line)  # O(w)
        if m:  # O(1)
            if m.group(1) == "full" and not m.group(6):  # O(1)
                shas, seen_full = {}, True  # O(1)
            continue  # O(1)
        m = COMMIT.match(line)  # O(w)
        if m and seen_full:  # O(1)
            shas.setdefault(m.group(1), []).append(m.group(2))  # O(1)
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
    import suite_stamp  # O(1)
    import testcmd  # O(1)
    globs = testcmd.not_code_globs(testcmd.config_source(root)[0])  # O(g)
    top = root.resolve()  # O(d)
    keep: set[str] = set()  # repo-relative quiet files | O(1)
    beside = None  # the plan's folder, root-relative ("." at the top) | O(1)
    own = None  # the plan's own archive files by name | O(1)
    if plan and Path(plan).is_file():  # O(1)
        pp = Path(plan).resolve()  # O(d)
        own = re.compile(re.escape(pp.stem) + r"\.(build-report\.(md|json)|progress\.md|followup(-\d+)?\.progress\.md)")  # O(1)
        beside = pp.parent.relative_to(top).as_posix() if pp.parent.is_relative_to(top) else None  # O(d)
        spec = plan_spec(pp, root)  # O(file)
        for q in (pp, spec.resolve() if spec else None):  # O(1) iterations
            if q is not None and q.is_relative_to(top):  # O(d)
                keep.add(q.relative_to(top).as_posix())  # O(d)

    def quiet_file(f: str) -> bool:  # O(g)
        if f in keep or suite_stamp.is_not_code(f, globs):  # O(g)
            return True  # O(1)
        if beside is not None:  # O(1)
            folder, _, name = f.rpartition("/")  # O(w)
            return (folder or ".") == beside and own is not None and own.fullmatch(name) is not None  # O(w)
        return False  # O(1)

    import worktree  # O(1)
    prefix = worktree.git(root, "rev-parse", "--show-prefix")[1].strip()  # root's path under the git toplevel ("" at the top); diff-tree names start at the toplevel | O(1) + spawn
    code: list[str] = []  # O(1)
    quiet: list[str] = []  # O(1)
    for i in ids:  # O(C) iterations
        ok = bool(shas.get(i))  # O(1)
        for sha in shas.get(i, []):  # O(c) iterations
            files = _git_files(root, "diff-tree", "--no-commit-id", "--name-only", "-r", "-z", "--root", sha)  # O(files) + spawn
            files = [f[len(prefix):] if f.startswith(prefix) else "../" + f for f in files]  # O(files); names relative to root, outside it as ../ so none counts as quiet by accident
            if not files or not all(quiet_file(f) for f in files):  # O(files*g)
                ok = False  # O(1)
                break  # O(1)
        (quiet if ok else code).append(i)  # O(1)
    return code, quiet  # O(C)


def archive_files(root: Path, plan_path: str | Path, kept: Iterable[str]) -> list[str]:  # O(F) kept plus the plan and its build report, each when in the checkout outside .superlite/
    plan = Path(plan_path).resolve()  # O(d)
    beside = (plan, plan.with_name(plan.stem + ".build-report.md"), plan.with_name(plan.stem + ".build-report.json"))  # O(1)
    extra = [p.relative_to(root).as_posix() for p in beside  # O(1) iterations
             if p.is_file() and p.is_relative_to(root) and not p.is_relative_to(root / ".superlite")]  # O(d)
    spec = plan_spec(plan, root)  # the plan's spec joins the archive commit (#1572) | O(file)
    if spec is not None:  # O(1)
        extra.append(spec.resolve().relative_to(root.resolve()).as_posix())  # O(d)
    return list(dict.fromkeys([*kept, *extra]))  # O(F)


def commit_archives(root: Path, files: list[str], subject: str, trailers: list[str]) -> tuple[str, str]:  # O(files + repo) + spawns
    """-> ("committed", sha), ("unchanged", "") or ("failed", reason). Commits only `files`; the project's commit hooks run."""
    try:  # O(1)
        sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
        import autocommit  # O(1)
        import state  # O(1)
        import worktree  # O(1)
        trailers = autocommit.with_stored(trailers, state.git_root(root) or root)  # the run's stored lines first, from the checkout's top, where `autocommit trailers --plan` writes them (#1218) | O(d + file + t*s)
        message = subject + ("\n\n" + "\n".join(trailers) if trailers else "")  # O(t)
        rc, out, err = worktree.git(root, "add", "--", *files)  # O(files) + spawn
        if not rc:  # O(1)
            rc, out, err = worktree.git(root, "diff", "--cached", "--quiet", "--", *files)  # O(files) + spawn
            if not rc:  # O(1)
                return "unchanged", ""  # O(1)
            if rc == 1:  # 1 = there is a staged change; anything else is an error | O(1)
                rc, out, err = worktree.git(root, "commit", "-q", "-m", message, "--", *files)  # O(repo) + spawn and hooks
                if not rc:  # O(1)
                    rc, out, err = worktree.git(root, "rev-parse", "HEAD")  # O(1) + spawn
                    if not rc:  # O(1)
                        return "committed", out  # O(1)
    except OSError as e:  # git missing | O(1)
        return "failed", str(e)[:200]  # O(1)
    lines = [ln.strip() for ln in (err or out).splitlines() if ln.strip() and not ln.startswith("hint:")]  # git's advice is no reason | O(output)
    return "failed", (lines[-1] if lines else f"git exit {rc}")[:200]  # O(1)


def _ci_docs_only_on(root: Path) -> bool:  # O(file) maxapp-get's reading of ci_docs_only in the top-level marker file: first key wins, off only for the exact value `no` (#1588)
    try:  # O(1)
        import testcmd  # O(1)
        marker = testcmd.tool_file()  # O(1)
        top = subprocess.run(["git", "-C", str(root), "rev-parse", "--show-toplevel"], capture_output=True, text=True)  # O(1) + spawn
        base = Path(top.stdout.strip()) if top.returncode == 0 and top.stdout.strip() else root  # O(1)
        lines = (base / marker).read_text(encoding="utf-8", errors="replace").splitlines() if marker else []  # O(file)
    except (OSError, ImportError):  # a missing file or key means on | O(1)
        return True  # O(1)
    for raw in lines:  # O(lines)
        line = raw.strip()  # O(1)
        if not line or line.startswith("#") or "=" not in line:  # O(1)
            continue  # O(1)
        key, _, value = line.partition("=")  # O(1)
        if key.rstrip() == "ci_docs_only":  # O(1)
            return value.lstrip() != "no"  # O(1)
    return True  # O(1)


def _docs_only_parent(root: Path, sha: str) -> str | None:  # O(git) the archive commit's parent sha when it changed only docs and ci_docs_only is on (#1588)
    if not _ci_docs_only_on(root):  # O(file)
        return None  # O(1)
    try:  # a git error is not docs only | O(git)
        names = subprocess.run(["git", "-C", str(root), "diff-tree", "--no-commit-id", "--name-only", "-r", "-z", "--no-renames", sha],  # O(git)
                               capture_output=True)
        parent = subprocess.run(["git", "-C", str(root), "rev-parse", f"{sha}^"], capture_output=True, text=True)  # O(git)
    except OSError:  # O(1)
        return None  # O(1)
    files = [n for n in names.stdout.split(b"\0") if n]  # O(files)
    if names.returncode or parent.returncode or not files or not all(n.endswith(b".md") or n.startswith(b"docs/") for n in files):  # O(files)
        return None  # O(files)
    return parent.stdout.strip() or None  # O(1)


def stamp_line(root: Path, sha: str, state: str = "committed") -> str:  # O(file) the one `stamp:` line of a finish: the run to make, or `stamp: none (<why>)` (#1246)
    try:  # a read error means no gates | O(1)
        import ship_tool  # O(1)
        import testcmd  # O(1)
        tool = ship_tool.name()  # O(1)
        kv = testcmd.read_maxapp(root)  # O(file)
    except Exception:  # noqa: BLE001 | O(1)
        tool, kv = None, {}  # O(1)
    if tool is None:  # O(1)
        return "stamp: none (no ship tool configured: set \"ship_tool\" in machine.json or SUPERLITE_SHIP_TOOL, docs/config.md)"  # O(1)
    gates = ((f"{tool} test", kv.get("test_paths")), (f"{tool} smoke", kv.get("smoke_plan") and kv.get("ui_paths")))  # O(1)
    cmds = " and ".join(cmd for cmd, on in gates if on)  # O(1)
    if not cmds:  # O(1)
        return f"stamp: none (no ship gate: {root}/.{tool} sets no test_paths and no smoke_plan with ui_paths)"  # O(1)
    if state == "committed":  # O(1)
        parent = _docs_only_parent(root, sha)  # O(git)
        if parent:  # O(1)
            return (f"stamp: the archive commit {sha[:10]} changed only docs (*.md or docs/; ci_docs_only is on): {tool} ship "  # O(1)
                    f"may take the {cmds} stamp of its parent {parent[:10]} for HEAD and checks that stamp itself; run {cmds} in "
                    f"{root} only when {tool} ship reports a missing stamp, and commit nothing after it (#1175, #1588)")
        return (f"stamp: the archive commit {sha[:10]} is newer than every full run; {tool} ship needs a stamp for HEAD's "  # O(1)
                f"exact tree: run {cmds} in {root} now and commit nothing after it (#1175)")
    if state == "failed":  # O(1)
        return f"stamp: the archives are not committed; commit them, then run {cmds} in {root} and commit nothing after it (#1246)"  # O(1)
    if state == "checkpoints":  # O(1)
        return "stamp: none (no archive commit: this run's tasks are checkpoints; finish names the run after sl autocommit apply)"  # O(1)
    return f"stamp: no archive commit; {tool} ship needs a stamp for HEAD's exact tree: run {cmds} in {root} unless they already ran green on it, and commit nothing after it (#1246)"  # O(1)


def dirty_line(root: Path, files: Collection[str]) -> str | None:  # O(changes*F) + spawns; warns of uncommitted paths outside `files` and .superlite/; None when none or git fails
    try:  # O(1)
        sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
        import worktree  # O(1)
        prefix = worktree.git(root, "rev-parse", "--show-prefix")[1]  # status names are relative to the git toplevel | O(1) + spawn
        r = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "-z", "--untracked-files=normal", "--", ".", ":!.build"],  # O(repo) + spawn
                           capture_output=True, text=True, encoding="utf-8", errors="replace")  # unstripped: a status code may start with a space | O(output)
    except OSError:  # O(1)
        return None  # O(1)
    if r.returncode:  # O(1)
        return None  # O(1)
    entries = iter(r.stdout.split("\0"))  # O(output)
    others = []  # O(1)
    for entry in entries:  # O(changes)
        if not entry:  # O(1)
            continue  # O(1)
        if "R" in entry[:2] or "C" in entry[:2]:  # O(1)
            next(entries, None)  # the old name of a rename or copy | O(1)
        name = entry[3:].removeprefix(prefix)  # O(w)
        if name not in files and not name.startswith(".superlite/"):  # O(F)
            others.append(name)  # O(1)
    if not others:  # O(1)
        return None  # O(1)
    more = f" (+{len(others) - 5} more)" if len(others) > 5 else ""  # O(1)
    return (f"WARNING: uncommitted changes outside the archives: {len(others)} file(s) ({', '.join(others[:5])}{more}); "  # O(1)
            "commit them before the full run: a dirty tree gets no test stamp (#1175)")


CONVENTIONAL_SUBJECT = re.compile(r"^(?:\{type\}|[a-z]+)(?:\([^)]*\))?!?: ")  # O(1)
COMMITLINT_FILES = (".commitlintrc", *(f".commitlintrc.{x}" for x in ("json", "yaml", "yml", "js", "cjs", "mjs", "ts", "cts")),  # O(1)
                    *(f"commitlint.config.{x}" for x in ("js", "cjs", "mjs", "ts", "cts")))  # O(1)


def archive_subject(plan: str, root: Path, stem: str) -> str:  # O(file) conventional `chore(superlite): archive run <stem>` when the project's commit subjects are conventional, else the plain archive subject (#1375)
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
    import autocommit  # O(1)
    root = Path(root)  # O(1)
    conventional = bool(CONVENTIONAL_SUBJECT.match(autocommit.subject_template(plan, str(root))))  # O(file)
    if not conventional:  # O(1)
        conventional = any((root / name).is_file() for name in COMMITLINT_FILES)  # O(1)
    if not conventional:  # O(1)
        try:  # O(1)
            pkg = json.loads((root / "package.json").read_text(encoding="utf-8"))  # O(file)
            conventional = isinstance(pkg, dict) and "commitlint" in pkg  # O(1)
        except (OSError, ValueError):  # O(1)
            pass  # O(1)
    if conventional:  # O(1)
        return f"chore(superlite): archive run {stem}"  # O(1)
    return f"Archive run {stem}: plan, build report and ledger"  # O(1)


def archive_lines(root: Path, plan_path: str, kept: Iterable[str], checkpoints: bool, trailers: Iterable[str] = (), only: bool = False) -> list[str]:  # O(changes*F) + spawns; commits the archives and says what is left to do; `only` commits and lists exactly `kept` (a follow-up ledger, #1571)
    files = list(kept) if only else archive_files(root, plan_path, kept)  # O(F)
    listed = f"archived: {', '.join(files)}"  # O(F)
    if checkpoints:  # the run's work is uncommitted by design: no git call | O(1)
        return [f"{listed} (not committed: this run's tasks are checkpoints; run sl autocommit apply, then sl finish again)",  # O(1)
                stamp_line(root, "", "checkpoints")]  # O(file)
    import run_archive  # O(1)
    stem = run_archive.archive_target(plan_path, str(root / ".superlite"))[1] or Path(plan_path).stem  # the topic stem of a .superlite plan (#1560) | O(file)
    subject = archive_subject(plan_path, root, stem)  # O(file)
    state, detail = commit_archives(root, files, subject, list(trailers))  # O(files + repo) + spawns
    out: list[str | None]  # O(1)
    if state == "committed":  # O(1)
        out = [f"{listed} (committed {detail[:10]}: they outlive the worktree)", stamp_line(root, detail)]  # O(file)
    elif state == "unchanged":  # O(1)
        out = [f"{listed} (already committed: no change)", stamp_line(root, "", "unchanged")]  # O(file)
    else:  # O(1)
        out = [f"{listed} (not committed: {detail}; commit them with the branch before the full run)", stamp_line(root, "", "failed")]  # O(file)
    out.append(dirty_line(root, files))  # O(changes*F) + spawns
    return [ln for ln in out if ln]  # O(1)


def summary(ledger: str | Path, log: str | Path, lint_log: str | Path | None = None, plan: str | None = None, sl_dir: str | Path | None = None, end_plan: str | None = None, archive: bool = False, trailers: Iterable[str] = ()) -> str:  # O(R*w + I*w + C + G)
    if lint_log is None:  # the state folder's lint log (#1131) | O(d)
        sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
        import state  # O(1)
        lint_log = state.default_dir() / "lint-log.jsonl"  # O(d)
    rulings, commits, _ = read_ledger(ledger)  # O(R*w)
    plan_path = plan if plan is not None else _run_plan(Path(ledger).resolve().parent)  # "" means none | O(1)
    have = set(rulings)  # O(R)
    rulings = rulings + [r for r in dict.fromkeys(plan_rulings(plan_path)) if r not in have]  # O(R + G)
    have = set(rulings)  # O(R)
    rulings = rulings + [r for r in dict.fromkeys(plan_rulings(Path(ledger).resolve().parent / "notes.md")) if r not in have]  # O(R + G)
    incidents = open_incidents(log, load_run_summaries(sl_dir or Path(ledger).parent), ledger)  # O(I*w + I*S*F)
    out = ["# superlite run summary", ""]  # O(1)
    run_sd = Path(ledger).resolve().parent  # O(d)
    inline = None  # (base, commits) of a run with no plan document and no commit line (#668) | O(1)
    inline_rev: list[str] = []  # O(1)
    inline_run_base = None  # base of such a run, also with zero commits (#1793) | O(1)
    if not commits and not plan:  # O(1)
        sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
        import orchestrator  # O(1)
        if plan == "" or orchestrator.plan_file(run_sd) is None:  # O(1)
            inline = inline_commits(run_sd)  # O(C) + spawns
            inline_rev = inline_review(run_sd)  # the owed final review of an inline build (#1794) | O(B)
            inline_run_base = inline[0] if inline else inline_base(run_sd)  # O(1) + spawns
            have = set(rulings)  # O(R)
            rulings = rulings + [r for r in spec_rulings(run_sd) if r not in have]  # O(R)
    have = set(rulings)  # O(R)
    rulings = rulings + [r for r in resolution_rulings(log) if r not in have]  # accepted or wontfix resolutions (#1580) | O(R + I*w)
    cp = checkpoint_note(ledger)  # checkpoint mode: nothing was committed | O(1) + git spawns
    if inline:  # O(1)
        out.append(f"commits: {len(inline[1])} (branch commits since {inline[0][:10]}, inline run)")  # O(1)
        out += [f"- {sha[:10]} {subject}".rstrip() for sha, subject in inline[1]]  # O(C)
    else:  # O(1)
        out.append(f"{'checkpoints' if cp else 'commits'}: {len(commits)}")  # O(1)
        out += [f"- {t} {sha[:10]} {title}".rstrip() for t, sha, title in commits]  # O(C)
    if inline_run_base:  # O(1)
        gaps = inline_red(run_sd, inline_run_base, log)  # O(files) + spawns
        if gaps:  # O(1)
            out.append(f"red runs: {len(gaps)} missing")  # O(1)
            out += [f"- {gap}" for gap in gaps]  # O(g)
    out += cp  # O(1)
    out.append("")  # O(1)
    out.append(f"rulings: {len(rulings)}")  # O(1)
    out += [f"- {r}" for r in rulings]  # O(G)
    if not rulings:  # O(1)
        out.append("- none recorded: finish reads Ruling: lines in progress.md, notes.md, the plan and spec.md, and incidents closed with sl incident resolve --file F --line N --resolution accepted --ruling \"TEXT\" (or wontfix)")  # O(1)
    out.append("")  # O(1)
    scope = scope_rulings(rulings)  # O(G*w)
    if scope:  # O(1)
        out.append(f"scope rulings: {len(scope)}")  # O(1)
        out += [f"- {r}" for r in scope]  # O(G)
        out.append("")  # O(1)
    out.append(corrections_line(ledger, plan))  # O(file) + spawn
    out.append("")  # O(1)
    import next_tasks  # lazy | O(1)
    held = {t: r for t, r in next_tasks.held_tasks(ledger).items() if t not in {c[0] for c in commits}}  # O(R + C)
    if held:  # O(1)
        out.append(f"held: {len(held)} (still waiting for a human step)")  # O(1)
        out += [f"- {t}: {r}" for t, r in held.items()]  # O(h)
        out.append("- release one: sl hold --release Tn")  # O(1)
        out.append("")  # O(1)
    res, newer, n_newer = test_result(ledger)  # O(R*w)
    nm = lambda r: f"recorded {r['mode']}" if r["recorded"] else r["mode"]  # O(1)
    fmt = lambda r: f"{r['passed']} passed, {r['failed']} failed, {r['skipped']} skipped in {r['seconds']:.1f}s"  # O(1)
    after, after_quiet = after_split(ledger, run_sd.parent, plan_path or None) if res and res["mode"] == "full" and not res["recorded"] else ([], [])  # O(R*w) + git spawns
    ci = None if res and res["mode"] == "full" and not res["recorded"] and not after else ci_line(run_sd)  # a green CI run of HEAD is the full run (#668) | O(runs) + spawns
    if ci:  # O(1)
        out.append(ci)  # O(1)
        if res:  # O(1)
            out.append(f"- local {nm(res)} run (not the run's result): {fmt(res)}")  # O(1)
    elif res:  # O(1)
        out.append(f"tests ({res['mode']}{', recorded' if res['recorded'] else ''}): {fmt(res)}")  # O(1)
        if newer:  # O(1)
            out.append(f"- newer {nm(newer)} run (not the run's result): {fmt(newer)}" if n_newer == 1
                       else f"- {n_newer} newer {nm(newer)} runs (not the run's result), newest: {fmt(newer)}")  # O(1)
        if after:  # O(1)
            out.append(f"- committed after this full run: {', '.join(after)} (it does not cover them; rerun sl run_tests --full)")  # O(C)
        if after_quiet:  # O(1)
            out.append(f"- committed after this full run, no test input changed: {', '.join(after_quiet)} (plan, spec or not_code paths only; no rerun needed)")  # O(C)
    else:  # O(1)
        out.append("tests: none recorded")  # O(1)
    out += packet_lines(sl_dir or Path(ledger).parent)  # O(S*F)
    out += review_lines(sl_dir or Path(ledger).parent)  # spawns
    out += inline_rev  # O(rows)
    out.append("")  # O(1)
    out.append(unblocked_report(ledger, lint_log))  # see unblocked_report
    out.append("")  # O(1)
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
    import orchestrator  # O(1)
    out.append(orchestrator.summary_line(Path(ledger).resolve().parent))  # mode, and the approval time in human mode | O(file)
    stops = stops_line(read_stops(log))  # O(I*w)
    if stops:  # O(1)
        out.append(stops)  # O(1)
    out.append("superlite friction this run (broken, slow, unclear, repeated work)? "  # O(1)
               "`sl feedback add \"<what, where, expected>\"` once per finding")
    out.append("")  # O(1)
    cr = Path(ledger).with_name("chain-rulings.json")  # sequential rulings lint accepted, with the minutes they cost | O(1)
    try:  # O(1)
        accepted = json.loads(cr.read_text(encoding="utf-8", errors="replace")) if cr.is_file() else []  # O(size)
    except ValueError:  # O(1)
        accepted = []  # O(1)
    out.append(f"sequential rulings accepted: {len(accepted)}")  # O(1)
    out += [f"- {a}" for a in accepted]  # O(accepted)
    out.append("")  # O(1)
    if plan is not None:  # O(1)
        out.append(history_section(plan, sl_dir or str(Path(ledger).parent)))  # see history_section
        out.append("")  # O(1)
    kept = []  # O(1)
    why = ""  # O(1)
    root = run_sd.parent  # O(1)
    if archive and plan_path and Path(plan_path).is_file():  # O(1)
        import run_archive  # O(1)
        kept = run_archive.keep_in_plans(str(plan_path), str(run_sd))  # fails open | O(F)
        if not kept:  # O(1)
            why = run_archive.archive_target(str(plan_path), str(run_sd))[2]  # O(file)
            if why:  # O(1)
                out.append(f"archived: none ({why}; sl orchestrator end keeps the plan, build report and progress.md in {run_archive.archive_dir(run_sd)})")  # O(1)
    if kept:  # O(1)
        out += archive_lines(root, plan_path, kept, bool(cp), trailers)  # O(changes*F) + spawns
        out.append("")  # O(1)
    elif archive and not plan_path and run_sd.name == ".superlite":  # an inline run: its ledger goes beside the earlier planned run's plan (#1571) | O(R)
        import run_archive  # O(1)
        earlier, files = run_archive.keep_followup(str(run_sd))  # fails open | O(R + size)
        if files:  # O(1)
            out += archive_lines(root, earlier, files, bool(cp), trailers, only=True)  # O(changes*F) + spawns
        else:  # O(1)
            out += ["progress.md: not archived in the repository (no earlier planned run of this checkout); "  # O(1)
                    f"sl orchestrator end moves it to {run_archive.archive_dir(run_sd)}/",
                    stamp_line(root, "", "none")]  # O(file)
        out.append("")  # O(1)
    elif archive:  # nothing archived: the stamp line still answers (#1246) | O(file)
        out += [stamp_line(root, "", "none"), ""]  # O(file)
    out.append(f"open incidents: {len(incidents)} ({len(ranked_incidents(incidents))} distinct)")  # O(I + G log G)
    out += group_incidents(incidents)  # O(I + G log G)
    if incidents:  # the close form for one an obsolete or fixed one (#116) | O(1)
        out.append("- close one: sl incident resolve --file F --line N --ruling \"TEXT\" (file and line as listed)")  # O(1)
        bulk = bulk_close_line(incidents)  # O(I)
        assert bulk is not None  # None only without incidents | O(1)
        out.append(bulk)  # O(1)
    try:  # warn only (#493) | O(files) + spawns
        out += moved_lines(Path(ledger).resolve().parent, plan or None)  # O(files) + spawns
    except Exception:  # O(1)
        pass  # O(1)
    try:  # a hint only: finish never fails over it | O(d)
        import state  # O(1)
        sd = Path(ledger).resolve().parent  # O(d)
        other = state.live_owner(sd)  # O(d)
        if other:  # O(1)
            out.append(f"this run belongs to session {other}: run `sl orchestrator takeover --plan {sd}` before `sl orchestrator end`")  # O(1)
    except Exception:  # O(1)
        pass  # O(1)
    end_plan = plan if end_plan is None else end_plan  # O(1)
    out.append(f"next: sl orchestrator end{' --plan ' + end_plan if end_plan else ''}" + END_TAIL)  # the last line (#497) | O(1)
    return "\n".join(out) + "\n"  # O(R + C + G + I) join


def drop_trees(sd: str | Path) -> None:  # best effort: drop the run's idle test trees and orphaned DerivedData, one stderr line (#614) | O(T + folders)
    try:  # O(1)
        if Path(sd).name != ".superlite":  # O(1)
            return  # O(1)
        import trees  # O(1)
        dropped = trees.clean_idle(Path(sd).parent)  # O(T)
        n, freed = trees.sweep_derived_data()  # O(folders + files)
        if dropped or n:  # O(1)
            print(f"finish: removed {len(dropped)} test tree(s) and {n} orphaned DerivedData folder(s), {freed / 1024 ** 3:.1f} GB", file=sys.stderr)  # O(1)
    except Exception:  # cleanup never changes the exit code or stdout | O(1)
        pass  # O(1)


def open_render_edits(sd: str | Path) -> list[str]:  # O(a) the root-relative files of `.superlite/render-edits.json` still applied (#547); [] when none or unreadable
    try:  # O(1)
        files = json.loads((Path(sd) / "render-edits.json").read_text(encoding="utf-8")).get("files")  # O(file)
    except (OSError, ValueError, AttributeError):  # O(1)
        return []  # O(1)
    return sorted(files) if isinstance(files, dict) else []  # O(a log a)


def main(argv: Sequence[str] | None = None) -> int:  # O(R*w + I*w)
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])  # O(1)
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
    import state  # O(1)
    ap.add_argument("--ledger", help="default: progress.md in the run folder (--plan's own, else the session's run)")  # O(1)
    ap.add_argument("--log", help="default: incidents.jsonl in the run folder")  # O(1)
    ap.add_argument("--plan", help="record this run into history (needs .superlite/metrics.jsonl); its run folder is the default")  # O(1)
    ap.add_argument("--lint-log", help="default: lint-log.jsonl next to the ledger")  # O(1)
    ap.add_argument("--trailer", action="append", default=[], help='"Key: value" line ending the archive commit message; repeatable')  # O(1)
    a = ap.parse_args(argv)  # O(1)
    sd = state.for_plan(a.plan) if a.plan else state.resolve()  # the defaults follow --plan once its run started (#178) | O(d)
    ledger, log = a.ledger or str(sd / "progress.md"), a.log or str(sd / "incidents.jsonl")  # O(1)
    if isinstance(sys.stdout, io.TextIOWrapper):  # O(1)
        sys.stdout.reconfigure(encoding="utf-8")  # O(1)
    import autocommit  # O(1)
    _, trailers, error = autocommit.apply_options([f"--trailer={v}" for v in a.trailer])  # the check `autocommit apply` makes | O(t)
    if error:  # before anything is written | O(1)
        print(f"finish: {error.removeprefix('apply: ')}")  # the check is autocommit's, the command is not | O(1)
        return 2  # O(1)
    open_edits = open_render_edits(Path(ledger).parent)  # the ledger sits in the run folder (#547) | O(a log a)
    if open_edits:  # O(1)
        print(f"BLOCKED: render edits still applied: {', '.join(open_edits)}; run sl render_edit restore first")  # O(a)
        return 2  # O(1)
    plan = a.plan  # O(1)
    import orchestrator  # O(1)
    if plan and (Path(plan).is_dir() or Path(plan).name == ".superlite"):  # a run folder, also a bare `.superlite` that state resolves from a subfolder: its plan file, "" when it has none (an inline run, #668) | O(d)
        found = orchestrator.plan_file(state.plan_dir(plan))  # O(d + file)
        plan = str(found) if found else ""  # O(1)
    elif not plan and orchestrator.plan_file(sd) is None:  # O(d)
        plan = ""  # O(1)
    sys.stdout.write(summary(ledger, log, a.lint_log or str(Path(ledger).with_name("lint-log.jsonl")), plan, end_plan=a.plan or "", archive=True, trailers=trailers))  # O(output)
    log_auto(auto_stops(log), str(Path(log).resolve()))  # after the summary: a feedback failure never costs the closing text (#140) | O(I*w)
    drop_trees(sd)  # the run's trees are not needed after the summary (#614) | O(T + folders)
    return 0  # O(1)


if __name__ == "__main__":  # O(1)
    sys.exit(main())  # O(1)
