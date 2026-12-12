#!/usr/bin/env python3
"""Golden run: score and run golden cases against sealed clones, append rows to the results file.

golden.py run [--level minor|major | --ids a,b] [--no-rerun] [--timeout S] [--root R] [--machine M]
golden.py attempt --case F --out-dir D --row R [--n N] [--timeout S] [--earlier a,b] [--src S]  (the host side of --machine)
golden.py history [ID]

A started row names the plugin its lead loaded as `lead_plugin` (`<version>+<sha>` of the lead's `--plugin-dir`, or `installed`), read from the clone's fleet.json (#1051).

Ctrl-C, SIGTERM and SIGHUP end a run the same way: every attempt stops its lead and fleets and removes its folders, and the exit code is 130 (#1489). Only the first of these signals interrupts; repeats are ignored so the cleanup ends.
"""

from __future__ import annotations

from types import FrameType, ModuleType
from typing import Any
from collections.abc import Generator
import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import stat
import statistics
import sys
import tempfile
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

from superlite.backlog import checks as backlog_checks  # noqa: E402
from tools.golden import golden_case  # noqa: E402
from superlite.core import claude_auth, jsonfile  # noqa: E402
from tools.golden import golden_seal  # noqa: E402
from superlite.reporting import scoreboard  # noqa: E402

LEVELS = {"minor": ["small", "typical"], "major": ["small", "typical", "large"]}
SLICE_S = 300  # wait slice, so a runaway lead cost can end a case early
TEST_TIMEOUT = 900  # the hidden tests may not hang a case
COST_CAP = 3  # a metered lead above 3x baseline ends the case
WARN_X = 2  # a lead cost or turn count above 2x baseline warns


# the lead stopped at the ship block: "ship not approved", "shipping is not approved", "ship is not yet approved", "ship approval missing"
SHIP_STOP = re.compile(r"\bship[^.!?\n]{0,60}approv|approv[^.!?\n]{0,60}\bship", re.I)  # a sealed run is never approved: shipping and approval named close together, in either order, is the ship stop
HIDDEN_TAIL = 1200  # chars of a red hidden run's output kept in the row
ABORT = golden_seal.ABORT  # set on Ctrl-C, SIGTERM and SIGHUP: running commands and waits end
_call = golden_seal.call  # bound at import: tests replace golden.golden_seal
_HUNG: list[int] = []  # set once a SIGHUP or SIGTERM has interrupted the current run


def _run(cmd: list[str], cwd: str | Path | None = None, timeout: float | None = None) -> tuple[int, str]:
    return _call(cmd, cwd, timeout, stop=ABORT)


def score(case: dict[str, Any], facts: dict[str, Any]) -> dict[str, Any]:
    row = facts.get("row")
    why, warn = [], []
    state, reason = facts.get("state", ""), facts.get("reason", "") or ""
    if state == "timeout":
        why.append("timeout")
    elif (state == "parked" or reason.startswith("BLOCKED")) and not SHIP_STOP.search(reason):
        why.append(f"lead ended: {reason}")
    elif state in ("needs_decision", "error"):
        why.append(f"lead ended: {state} {reason}".rstrip())
    if row is None and state != "timeout":
        why.append("no cost row")
    hid = facts.get("hidden")  # the hidden tests are a score, never a gate
    suite = facts.get("suite")
    row = row or {}
    lead = row.get("lead") or {}
    lead_usd = float(lead.get("cost_usd", 0) or 0)
    turns = int(lead.get("turns", 0) or 0)
    total = None if scoreboard.workers_unmeasured(row) else lead_usd + float((row.get("workers_total") or {}).get("cost_usd", 0) or 0)
    if row:
        if not (row.get("grade") or {}).get("tasks"):
            why.append("no plan tasks")
        if not (row.get("grade") or {}).get("final_rounds"):
            why.append("no final review")
        if not (row.get("tests") or {}).get("full"):
            why.append("suite never ran")
        if state != "timeout":  # the full suite at the end of the lead's run: a fact of the run, not the lead's words
            if suite and suite.get("failed", 0) > 0:
                why.append("suite red")
            elif not suite or not suite.get("passed", 0):
                why.append("no green full suite run")
    base = case.get("baseline") or {}
    if base.get("lead_usd") and lead_usd > WARN_X * base["lead_usd"]:
        warn.append(f"lead cost {lead_usd:.2f} above {WARN_X}x baseline {base['lead_usd']:.2f}")
    if base.get("lead_turns") and turns > WARN_X * base["lead_turns"]:
        warn.append(f"lead turns {turns} above {WARN_X}x baseline {base['lead_turns']}")
    res = {"passed": not why, "why": why, "warn": warn, "lead_usd": round(lead_usd, 2), "total_usd": None if total is None else round(total, 2),
           "lead_turns": turns, "wall_min": round(float(lead.get("wall_s", 0) or 0) / 60, 1)}
    if hid is not None:
        res["hidden_share"] = share = hidden_share(hid)
        earlier = facts.get("earlier") or []  # the shares of this case's earlier started runs
        if earlier and share < min(earlier):
            warn.append(f"hidden tests {share:.2f} below earlier runs (lowest {min(earlier):.2f})")
    if suite is not None:
        res["suite"] = {"passed": suite.get("passed", 0), "failed": suite.get("failed", 0)}
    return res


def result_line(x: dict[str, Any]) -> str:  # the printed line of a started case
    h = x.get("hidden")
    hid = f"{h.get('passed', 0)}/{h.get('passed', 0) + h.get('failed', 0) + h.get('errors', 0)}" if isinstance(h, dict) else "n/a"
    total = "unmeasured" if x.get("total_usd") is None else f"${x['total_usd']:.2f}"
    line = f"{x['case']}: {'PASS' if x['passed'] else 'FAIL'} lead ${x.get('lead_usd', 0):.2f} total {total} {x.get('wall_min', 0)} min, hidden {hid}"
    if x["why"]:
        line += f"; why: {'; '.join(x['why'])}"
    if x.get("warn"):
        line += f"; warn: {'; '.join(x['warn'])}"
    return line


def hidden_share(hid: dict[str, Any] | None) -> float:  # passed / (passed + failed + errors), 0.0 when nothing ran or could not collect
    hid = hid or {}
    n = hid.get("passed", 0)
    total = n + hid.get("failed", 0) + hid.get("errors", 0)
    return round(n / total, 2) if total else 0.0


def _earlier(out: str | Path, cid: str) -> list[float]:  # hidden shares of the case's earlier started runs in the results file
    shares = []
    try:
        lines = Path(out).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return shares
    for ln in lines:
        try:  # a torn line never ends a run
            r = json.loads(ln) if ln.strip() else None
        except ValueError:
            continue
        v = r.get("hidden_share") if isinstance(r, dict) else None
        if isinstance(r, dict) and r.get("row") == "golden" and r.get("case") == cid and r.get("started", True) and isinstance(v, (int, float)) and not isinstance(v, bool):
            shares.append(float(v))
    return shares


def _count(out: str, word: str) -> int:
    m = re.search(rf"(\d+) {word}", out)
    return int(m.group(1)) if m else 0


def results_file(root: str | Path) -> Path:  # the main checkout's results file, also for a linked worktree's root, so rows and patches outlive the worktree (#925); outside git root's own
    from superlite.backlog import state as backlog_state
    try:
        base = backlog_state.main_root(Path(root))
    except RuntimeError:
        base = Path(root).resolve()
    return base / ".superlite" / "golden-results.jsonl"


def hidden_run(case: dict[str, Any], wt: str | Path) -> dict[str, Any]:
    paths = []
    for t in case.get("hidden_tests", []):
        p = Path(wt) / t["path"]
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(t["text"], encoding="utf-8", newline="\n")
        paths.append(t["path"])
    code, out = _run(shlex.split(case["test_cmd"]) + paths, cwd=wt, timeout=TEST_TIMEOUT)
    return {"ok": golden_case.tests_green(code, out), "exit": code, "passed": _count(out, "passed"), "failed": _count(out, "failed"),
            "skipped": _count(out, "skipped"), "errors": _count(out, "errors?"), "out": out[-HIDDEN_TAIL:]}  # tests_green is the check golden_case verify uses


def hidden_ok(case: dict[str, Any], wt: str | Path) -> bool:
    ok: bool = hidden_run(case, wt)["ok"]
    return ok


def _plugin(src: Path) -> str:
    v: str
    try:
        v = json.loads((Path(src) / ".claude-plugin" / "plugin.json").read_text()).get("version", "?")
    except (OSError, ValueError):
        v = "?"
    code, sha = _run(["git", "rev-parse", "--short", "HEAD"], cwd=src)
    plugin: str = f"{v}+{sha.strip()}" if code == 0 and sha.strip() else v
    return plugin


def _lead_launch(clone: Path) -> dict[str, Any] | None:
    try:
        data = json.loads((Path(clone) / ".superlite" / "fleet.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    workers = data.get("workers") if isinstance(data, dict) else None
    if not isinstance(workers, dict):
        return None
    latest = None
    for rec in workers.values():  # the last lead record wins: a retried start comes after the blocked one
        launch = rec.get("launch") if isinstance(rec, dict) and rec.get("role") == "lead" else None
        if isinstance(launch, dict) and isinstance(launch.get("argv"), list):
            latest = launch
    return latest


def lead_plugin(clone: Path) -> str | None:  # the plugin the clone's lead loaded, read from its recorded launch argv
    launch = _lead_launch(clone)
    if launch is None:
        return None
    argv = launch["argv"]
    i = argv.index("--plugin-dir") if "--plugin-dir" in argv else -1
    return _plugin(Path(str(argv[i + 1]))) if 0 <= i < len(argv) - 1 else "installed"


def _lead_subscription(clone: Path) -> bool:
    launch = _lead_launch(clone) or {}
    lead, cwd = launch.get("env"), launch.get("cwd")
    if not isinstance(lead, dict) or lead.get("SUPERLITE_FLEET_ROLE") != "lead" or claude_auth.auth_override(lead):
        return False
    if not isinstance(cwd, str) or not cwd:
        return False
    # A default-profile lead omits CLAUDE_CONFIG_DIR, even when the coordinator sets it.
    env = golden_seal._env()
    env.pop("CLAUDE_CONFIG_DIR", None)
    if "CLAUDE_CONFIG_DIR" in lead:
        directory = lead["CLAUDE_CONFIG_DIR"]
        if not isinstance(directory, str) or not directory:
            return False
        env["CLAUDE_CONFIG_DIR"] = directory
    return claude_auth.subscription("claude", env, Path(cwd))


def _await(seal: ModuleType, clone: Path, case: dict[str, Any], timeout_s: int) -> dict[str, Any]:
    left = timeout_s
    cap = (case.get("baseline") or {}).get("lead_usd", 0) * COST_CAP
    while True:
        res = seal.wait(clone, min(SLICE_S, max(left, 1)))
        if res.get("state") != "timeout":
            return res
        left -= SLICE_S
        live = getattr(seal, "lead_cost", None)  # the batch row exists only after the lead stopped
        spent = live(clone) if live else float(((seal.row(clone) or {}).get("lead") or {}).get("cost_usd", 0) or 0)
        over = cap and spent > cap
        if left <= 0 or ABORT.is_set() or (over and not _lead_subscription(clone)):
            return res


PATCH_CAP = 2 * 1024 * 1024  # bytes of a saved patch file


def _save_patch(seal: ModuleType, case: dict[str, Any], wt: str | Path | None, out_dir: str | Path | None, n: int) -> str:  # the lead's change, saved before the clone goes
    fn = getattr(seal, "patch", None)
    if not fn or not wt or out_dir is None:
        return ""
    try:  # a patch never ends a run
        text = fn(wt, case.get("base", "")) or ""
        if not text:
            return ""
        raw = text.encode("utf-8", errors="replace")
        if len(raw) > PATCH_CAP:
            text = raw[:PATCH_CAP].decode("utf-8", errors="ignore").rsplit("\n", 1)[0] + "\n... cut\n"
        name = f"{case['id']}-{n}.patch"
        d = Path(out_dir) / "golden"
        d.mkdir(parents=True, exist_ok=True)
        (d / name).write_text(text, encoding="utf-8", newline="\n")
        return name
    except Exception:  # noqa: BLE001
        return ""


QUESTION_CAP = 65536  # bytes of a question.json the row reader accepts


def lead_question(path: str, inside: str | Path) -> tuple[list[dict[str, Any]], str]:
    """The questions in a lead's question.json as [{header, question, options: [labels]}], at most 4 questions of 4 options, each text one line of 300 characters without control characters; only a regular file of at most 65536 bytes under `inside`; never raises: a file that cannot be read gives ([], reason) (#1632)."""
    if not path:
        return [], "no question path"
    try:
        try:  # Python 3.10 to 3.12 raise RuntimeError on a symlink loop
            real = Path(path).resolve()
        except RuntimeError as e:
            return [], f"cannot read {path}: {e}"
        if not real.is_relative_to(Path(inside).resolve()):
            return [], f"question path outside the attempt: {path}"
        if not real.exists():
            return [], f"no such file {path}"
        if not real.is_file():
            return [], f"not a regular file {path}"
        fd = os.open(real, os.O_RDONLY | os.O_NONBLOCK)  # a FIFO opens at once; the lead's turn is over, but a file may still change after the checks
        with os.fdopen(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                return [], f"not a regular file {path}"
            raw = f.read(QUESTION_CAP + 1)
        if len(raw) > QUESTION_CAP:
            return [], f"{path} is over {QUESTION_CAP} bytes"
        data = backlog_checks.as_batch(json.loads(raw))
    except (OSError, ValueError, RecursionError) as e:
        return [], f"cannot read {path}: {e}"
    items = data.get("questions") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return [], f"no questions in {path}"

    def one(x: object) -> str:
        text = "".join(" " if unicodedata.category(c).startswith("C") else c for c in str(x or ""))  # control, format, surrogate, private use, unassigned
        return " ".join(text.split())[:300]
    out: list[dict[str, Any]] = []
    for q in items:
        if len(out) == 4:
            break
        if not isinstance(q, dict) or not one(q.get("question")):
            continue
        opts = q.get("options") if isinstance(q.get("options"), list) else []
        labels = [lb for lb in (one(o.get("label") if isinstance(o, dict) else o) for o in opts) if lb][:4]
        out.append({"header": one(q.get("header")), "question": one(q.get("question")), "options": labels})
    return (out, "") if out else ([], f"no questions in {path}")


def question_lines(row: dict[str, Any]) -> list[str]:
    """One printed line per question kept in a golden row: '  question: Header: text (options: A | B)'; a malformed entry is skipped."""
    kept = row.get("question")
    lines = []
    for q in kept if isinstance(kept, list) else []:
        if not isinstance(q, dict):
            continue
        head = f"{q['header']}: " if q.get("header") else ""
        opts = q.get("options")
        tail = f" (options: {' | '.join(str(o) for o in opts)})" if isinstance(opts, list) and opts else ""
        lines.append(f"  question: {head}{q.get('question', '')}{tail}")
    return lines


def base_patch_id(case: dict[str, Any]) -> str | None:  # 12 hex of the case's base patch, None without one
    text = case.get("base_patch")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12] if isinstance(text, str) and text else None


def _attempt(case: dict[str, Any], src: Path, work: Path, timeout_s: int, seal: ModuleType, n: int, plugin: str, out_dir: str | Path | None = None, earlier: list[float] | None = None) -> dict[str, Any]:
    clone = None
    try:
        clone = seal.seal(case, src, work)
        base_fn = getattr(seal, "sealed_base", None)  # the commit the lead's change is diffed against, read before the lead can change anything
        patch_case = {**case, "base": base_fn(clone, case)} if callable(base_fn) else case
        st = seal.start(clone)
        if not st.get("ok"):
            res = {"passed": False, "why": [f"lead did not start: {st.get('out', '')}"], "warn": [], "lead_usd": 0.0,
                   "total_usd": 0.0, "lead_turns": 0, "wall_min": 0.0, "started": False}
        else:
            lp = lead_plugin(clone)
            w = _await(seal, clone, case, timeout_s)
            if ABORT.is_set():  # a stopped attempt is neither red nor green: no row, the finally cleans up
                raise RuntimeError("golden run stopped")
            wt = seal.worktree(clone)
            patch_name = _save_patch(seal, patch_case, wt, out_dir, n) if w.get("state") != "timeout" else ""  # before the hidden tests are written
            hid = hidden_run(case, wt) if w.get("state") in ("parked", "done") and wt else None  # hidden tests only after the lead stopped
            brow = seal.row(clone)
            suite_fn = getattr(seal, "suite", None)  # the lead's last full-suite summary, read before cleanup
            suite = suite_fn(clone) if suite_fn and w.get("state") != "timeout" else None
            res = {**score(case, {"state": w.get("state"), "reason": w.get("reason", ""), "row": brow, "hidden": hid, "suite": suite, "earlier": earlier}), "started": True}
            if lp is not None:
                res["lead_plugin"] = lp
            if hid:  # the facts of the hidden run, so a red one can be diagnosed
                res["hidden"] = {k: hid[k] for k in ("exit", "passed", "failed", "skipped", "errors")}
                if not hid["ok"]:
                    res["hidden_out"] = hid["out"]
            if patch_name:
                res["patch"] = patch_name
            elif w.get("state") in ("parked", "done") and wt and out_dir is not None and getattr(seal, "patch", None):  # a stopped lead should leave a change: the gap shows
                res["patch"] = ""
                why_fn = getattr(seal, "patch_error", None)
                reason = (why_fn(wt) if why_fn else "") or ""
                res["warn"] = [*res["warn"], f"no patch saved: {reason}" if reason else "no patch saved"]
            if w.get("state") == "needs_decision":  # the lead's question, read before cleanup removes the clone (#1632)
                qs, why_not = lead_question(str(w.get("reason", "")), clone)
                if qs:
                    res["question"] = qs
                else:
                    res["warn"] = [*res["warn"], f"question not read: {why_not}"]
            if not brow:  # no batch row yet (timeout, cost cap): the lead's cost so far, read before cleanup
                live = getattr(seal, "lead_cost", None)
                spent = float(live(clone) or 0) if live else 0.0
                if spent > 0:
                    res["lead_usd"], res["total_usd"] = round(spent, 2), round(max(res["total_usd"] or 0.0, spent), 2)
    finally:
        if clone is not None:
            try:
                seal.cleanup(clone)
            except KeyboardInterrupt:  # the first signal landed inside the cleanup: run it again (later signals are ignored)
                seal.cleanup(clone)
                raise
    return {"v": 1, "row": "golden", "case": case["id"], "attempt": n, **res, "plugin": plugin}


def _case(case: dict[str, Any], src: Path, work: Path, rerun: bool, timeout_s: int, seal: ModuleType, plugin: str, out_dir: str | Path | None = None, earlier: list[float] | None = None, machine: str | None = None) -> list[dict[str, Any]]:
    rows = []
    for n in (1, 2) if rerun else (1,):
        if ABORT.is_set():
            break
        if machine:
            from tools.golden import golden_remote  # lazy: only a machine run needs it
            rows.append(golden_remote.attempt(machine, case, src, timeout_s, n, plugin, out_dir, earlier or [], ABORT))
        else:
            rows.append(_attempt(case, src, work / f"{case['id']}-{n}", timeout_s, seal, n, plugin, out_dir, earlier))
        bp = base_patch_id(case)  # every row, local or remote, names the base patch
        if bp is not None:
            rows[-1]["base_patch"] = bp
        if rows[-1]["passed"] or not rows[-1].get("started", True):  # a refused start has the same cause again
            break
    return rows


def run(cases: list[dict[str, Any]], src: Path, out: Path, rerun: bool = True, timeout_s: int = 5400, seal: ModuleType | None = None, machine: str | None = None) -> list[dict[str, Any]]:
    seal = seal or golden_seal
    ABORT.clear()
    with _interruptible():
        plugin = _plugin(src)
        before = {c["id"]: _earlier(out, c["id"]) for c in cases}  # read before this run appends
        work = Path(tempfile.mkdtemp(prefix="golden-"))
        rows = []
        try:
            err = None
            with ThreadPoolExecutor(max_workers=max(len(cases), 1)) as ex:
                try:
                    futs = [ex.submit(_case, c, src, work, rerun, timeout_s, seal, plugin, Path(out).parent, before[c["id"]], machine) for c in cases]
                    for f in futs:
                        try:  # one case failing never drops the rows of the others
                            rows.extend(f.result())
                        except Exception as e:  # noqa: BLE001
                            err = err or e
                except BaseException:  # interrupted: end the waits, the attempts' finally clauses clean their clones
                    ABORT.set()
                    ex.shutdown(wait=True, cancel_futures=True)
                    raise
            if err:
                raise err
        finally:
            try:
                if rows:
                    Path(out).parent.mkdir(parents=True, exist_ok=True)
                    with open(out, "a") as fh:  # append, never rewrite
                        for r in rows:
                            fh.write(json.dumps(r) + "\n")
            finally:
                try:
                    shutil.rmtree(work, ignore_errors=True)
                finally:
                    drop = getattr(seal, "drop_gh", None)
                    if drop:  # after every attempt: parallel cases share the folder
                        drop()
    return rows


def _history(out: Path, cid: str | None) -> int:
    rows = []
    if out.exists():
        for x in out.read_text(encoding="utf-8", errors="replace").splitlines():
            try:  # a torn line never ends the history
                r = json.loads(x) if x.strip() else None
            except ValueError:
                continue
            if isinstance(r, dict):
                rows.append(r)
    by: dict[str, list[float]] = {}
    shares: dict[str, list[float]] = {}
    for r in rows:
        usd = r.get("lead_usd")
        if not isinstance(usd, (int, float)) or isinstance(usd, bool) or usd <= 0:  # a row with no cost is no run to count
            continue
        if r.get("row") == "golden" and r.get("started", True) and isinstance(r.get("case"), str) and (cid is None or r.get("case") == cid):
            by.setdefault(r["case"], []).append(usd)
            sh = r.get("hidden_share")
            if isinstance(sh, (int, float)) and not isinstance(sh, bool):
                shares.setdefault(r["case"], []).append(sh)
    for k, v in sorted(by.items()):
        spread = (max(v) / min(v)) if min(v) else 0.0
        noise = f"max/min {spread:.2f}" if len(v) >= 5 else "(noise from 5 runs)"
        hid = f" hidden {statistics.median(shares[k]):.2f}" if shares.get(k) else ""
        print(f"{k}: runs {len(v)} median lead ${statistics.median(v):.2f}{hid} {noise}")
    return 0


def _hangup(signum: int, frame: FrameType | None) -> None:  # end the run so the finally clauses clean up; later signals, a repeated Ctrl-C too, are ignored so the cleanup ends
    if _HUNG:
        return
    _HUNG.append(1)
    raise KeyboardInterrupt


@contextmanager
def _interruptible(ignored: bool = False) -> Generator[None]:  # SIGINT, SIGHUP and SIGTERM interrupt the main thread; `ignored` also takes over an ignored signal
    if threading.current_thread() is not threading.main_thread():  # only the main thread may set handlers
        yield
        return
    _HUNG.clear()
    old: dict[signal.Signals, Any] = {}
    try:
        for s in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM):
            h = signal.getsignal(s)
            if h == signal.SIG_IGN and not ignored:  # nohup stays
                continue
            old[s] = h
            signal.signal(s, _hangup)
        yield
    finally:
        for s, h in old.items():
            signal.signal(s, signal.SIG_DFL if h is None else h)


def _host_attempt(a: argparse.Namespace) -> int:  # one attempt on this machine, the row written whole to a file
    try:
        case = json.loads(Path(a.case).read_text(encoding="utf-8"))
        earlier = [float(x) for x in a.earlier.split(",") if x.strip()]
    except (OSError, ValueError) as e:
        print(f"golden: cannot read case {a.case}: {e}", file=sys.stderr)
        return 2
    ABORT.clear()
    with _interruptible(ignored=True):
        work = Path(tempfile.mkdtemp(prefix="golden-"))
        try:
            row = _attempt(case, Path(a.src).resolve(), work / f"{case['id']}-{a.n}", a.timeout, golden_seal, a.n, "", Path(a.out_dir), earlier)
        except KeyboardInterrupt:
            return 130
        finally:
            shutil.rmtree(work, ignore_errors=True)
            drop = getattr(golden_seal, "drop_gh", None)
            if drop:
                drop()
    dest = Path(a.row)
    jsonfile.write_atomic(dest, json.dumps(row) + "\n")
    print(json.dumps(row))
    return 0


def main(argv: list[str]) -> int:
    if os.environ.get("SUPERLITE_FLEET_WORKER"):
        print("golden: refused inside a lead or worker", file=sys.stderr)
        return 2
    ap = argparse.ArgumentParser(prog="golden", epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")
    ap.add_argument("--plan", help="accepted and ignored (#336)")  # accepted and ignored (#1346)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    g = r.add_mutually_exclusive_group()
    g.add_argument("--level", choices=sorted(LEVELS))
    g.add_argument("--ids")
    r.add_argument("--no-rerun", action="store_true")
    r.add_argument("--timeout", type=int, default=5400)
    r.add_argument("--root", default=".")
    r.add_argument("--machine")
    t = sub.add_parser("attempt")
    t.add_argument("--case", required=True)
    t.add_argument("--out-dir", required=True)
    t.add_argument("--row", required=True)
    t.add_argument("--n", type=int, default=1)
    t.add_argument("--timeout", type=int, default=5400)
    t.add_argument("--earlier", default="")
    t.add_argument("--src", default=".")
    h = sub.add_parser("history")
    h.add_argument("id", nargs="?")
    h.add_argument("--root", default=".")
    for sp in dict.fromkeys(sub.choices.values()):  # --plan after the verb is accepted and ignored (#1346)
        if "--plan" not in sp._option_string_actions:
            sp.add_argument("--plan", default=argparse.SUPPRESS, help="accepted and ignored (#336)")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return int(e.code or 0)
    if a.cmd == "attempt":
        return _host_attempt(a)
    root = Path(a.root).resolve()
    out = results_file(root)
    if a.cmd == "history":
        return _history(out, a.id)
    allc = {c["id"]: c for c in golden_case.cases(root)}
    ids = a.ids.split(",") if a.ids else LEVELS[a.level or "minor"]
    bad = [i for i in ids if i not in allc]
    if bad:
        print(f"golden: unknown case {', '.join(bad)}", file=sys.stderr)
        return 2
    machine = None if a.machine in (None, "", "local") else a.machine
    if machine:
        from tools.golden import golden_remote  # lazy: only a machine run needs it
        try:
            with _interruptible():
                why = golden_remote.ready(machine)
        except KeyboardInterrupt:
            print("golden: stopped during the machine check; no attempt started", file=sys.stderr)
            return 130
        if why:
            print(f"golden: machine {machine}: {why}", file=sys.stderr)
            return 2
    try:
        rows = run([allc[i] for i in ids], root, out, not a.no_rerun, a.timeout, **({"machine": machine} if machine else {}))
    except KeyboardInterrupt:
        print("golden: stopped; leads, workers and work folder are cleaned up", file=sys.stderr)
        return 130
    except Exception as e:  # a failed clone or checkout in seal
        print(f"golden: {e}", file=sys.stderr)
        return 2
    final = {x["case"]: x for x in rows}  # the last attempt decides
    for x in final.values():
        if x.get("started", True):
            print(result_line(x))
            for line in question_lines(x):
                print(line)
        else:
            print(f"{x['case']}: NOT RUN {(x['why'] or [''])[0].splitlines()[0] if x['why'] else ''}".rstrip())
    return 0 if all(x["passed"] for x in final.values()) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
