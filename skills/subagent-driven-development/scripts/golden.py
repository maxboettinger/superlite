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

sys.path.insert(0, str(Path(__file__).resolve().parent))
import backlog_checks  # noqa: E402
import golden_case  # noqa: E402
import golden_seal  # noqa: E402
import scoreboard  # noqa: E402

LEVELS = {"minor": ["small", "typical"], "major": ["small", "typical", "large"]}
SLICE_S = 300  # wait slice, so a runaway lead cost can end a case early
TEST_TIMEOUT = 900  # the hidden tests may not hang a case
COST_CAP = 3  # a lead cost above 3x baseline ends the case
WARN_X = 2  # a lead cost or turn count above 2x baseline warns


# the lead stopped at the ship block: "ship not approved", "shipping is not approved", "ship is not yet approved", "ship approval missing"
SHIP_STOP = re.compile(r"\bship[^.!?\n]{0,60}approv|approv[^.!?\n]{0,60}\bship", re.I)  # a sealed run is never approved: shipping and approval named close together, in either order, is the ship stop
HIDDEN_TAIL = 1200  # chars of a red hidden run's output kept in the row
ABORT = golden_seal.ABORT  # set on Ctrl-C, SIGTERM and SIGHUP: running commands and waits end
_call = golden_seal.call  # bound at import: tests replace golden.golden_seal
_HUNG: list[int] = []  # set once a SIGHUP or SIGTERM has interrupted the current run


def _run(cmd: list[str], cwd: str | Path | None = None, timeout: float | None = None) -> tuple[int, str]:
    return _call(cmd, cwd, timeout, stop=ABORT)  # O(cmd)


def score(case: dict[str, Any], facts: dict[str, Any]) -> dict[str, Any]:
    row = facts.get("row")  # O(1)
    why, warn = [], []  # O(1)
    state, reason = facts.get("state", ""), facts.get("reason", "") or ""  # O(1)
    if state == "timeout":  # O(1)
        why.append("timeout")  # O(1)
    elif (state == "parked" or reason.startswith("BLOCKED")) and not SHIP_STOP.search(reason):  # O(1)
        why.append(f"lead ended: {reason}")  # O(1)
    elif state in ("needs_decision", "error"):  # O(1)
        why.append(f"lead ended: {state} {reason}".rstrip())  # O(1)
    if row is None and state != "timeout":  # O(1)
        why.append("no cost row")  # O(1)
    hid = facts.get("hidden")  # the hidden tests are a score, never a gate | O(1)
    suite = facts.get("suite")  # O(1)
    row = row or {}  # O(1)
    lead = row.get("lead") or {}  # O(1)
    lead_usd = float(lead.get("cost_usd", 0) or 0)  # O(1)
    turns = int(lead.get("turns", 0) or 0)  # O(1)
    total = None if scoreboard.workers_unmeasured(row) else lead_usd + float((row.get("workers_total") or {}).get("cost_usd", 0) or 0)  # O(1)
    if row:  # O(1)
        if not (row.get("grade") or {}).get("tasks"):  # O(1)
            why.append("no plan tasks")  # O(1)
        if not (row.get("grade") or {}).get("final_rounds"):  # O(1)
            why.append("no final review")  # O(1)
        if not (row.get("tests") or {}).get("full"):  # O(1)
            why.append("suite never ran")  # O(1)
        if state != "timeout":  # the full suite at the end of the lead's run: a fact of the run, not the lead's words | O(1)
            if suite and suite.get("failed", 0) > 0:  # O(1)
                why.append("suite red")  # O(1)
            elif not suite or not suite.get("passed", 0):  # O(1)
                why.append("no green full suite run")  # O(1)
    base = case.get("baseline") or {}  # O(1)
    if base.get("lead_usd") and lead_usd > WARN_X * base["lead_usd"]:  # O(1)
        warn.append(f"lead cost {lead_usd:.2f} above {WARN_X}x baseline {base['lead_usd']:.2f}")  # O(1)
    if base.get("lead_turns") and turns > WARN_X * base["lead_turns"]:  # O(1)
        warn.append(f"lead turns {turns} above {WARN_X}x baseline {base['lead_turns']}")  # O(1)
    res = {"passed": not why, "why": why, "warn": warn, "lead_usd": round(lead_usd, 2), "total_usd": None if total is None else round(total, 2),
           "lead_turns": turns, "wall_min": round(float(lead.get("wall_s", 0) or 0) / 60, 1)}  # O(1)
    if hid is not None:  # O(1)
        res["hidden_share"] = share = hidden_share(hid)  # O(1)
        earlier = facts.get("earlier") or []  # the shares of this case's earlier started runs | O(runs)
        if earlier and share < min(earlier):  # O(runs)
            warn.append(f"hidden tests {share:.2f} below earlier runs (lowest {min(earlier):.2f})")  # O(1)
    if suite is not None:  # O(1)
        res["suite"] = {"passed": suite.get("passed", 0), "failed": suite.get("failed", 0)}  # O(1)
    return res  # O(1)


def result_line(x: dict[str, Any]) -> str:  # O(why + warn) the printed line of a started case
    h = x.get("hidden")  # O(1)
    hid = f"{h.get('passed', 0)}/{h.get('passed', 0) + h.get('failed', 0) + h.get('errors', 0)}" if isinstance(h, dict) else "n/a"  # O(1)
    total = "unmeasured" if x.get("total_usd") is None else f"${x['total_usd']:.2f}"  # O(1)
    line = f"{x['case']}: {'PASS' if x['passed'] else 'FAIL'} lead ${x.get('lead_usd', 0):.2f} total {total} {x.get('wall_min', 0)} min, hidden {hid}"  # O(1)
    if x["why"]:  # O(1)
        line += f"; why: {'; '.join(x['why'])}"  # O(why)
    if x.get("warn"):  # O(1)
        line += f"; warn: {'; '.join(x['warn'])}"  # O(warn)
    return line  # O(1)


def hidden_share(hid: dict[str, Any] | None) -> float:  # passed / (passed + failed + errors), 0.0 when nothing ran or could not collect | O(1)
    hid = hid or {}  # O(1)
    n = hid.get("passed", 0)  # O(1)
    total = n + hid.get("failed", 0) + hid.get("errors", 0)  # O(1)
    return round(n / total, 2) if total else 0.0  # O(1)


def _earlier(out: str | Path, cid: str) -> list[float]:  # hidden shares of the case's earlier started runs in the results file | O(lines)
    shares = []  # O(1)
    try:  # O(1)
        lines = Path(out).read_text(encoding="utf-8", errors="replace").splitlines()  # O(size)
    except OSError:  # O(1)
        return shares  # O(1)
    for ln in lines:  # O(lines)
        try:  # a torn line never ends a run | O(1)
            r = json.loads(ln) if ln.strip() else None  # O(len)
        except ValueError:  # O(1)
            continue  # O(1)
        v = r.get("hidden_share") if isinstance(r, dict) else None  # O(1)
        if isinstance(r, dict) and r.get("row") == "golden" and r.get("case") == cid and r.get("started", True) and isinstance(v, (int, float)) and not isinstance(v, bool):  # O(1)
            shares.append(float(v))  # O(1)
    return shares  # O(1)


def _count(out: str, word: str) -> int:
    m = re.search(rf"(\d+) {word}", out)  # O(out)
    return int(m.group(1)) if m else 0  # O(1)


def results_file(root: str | Path) -> Path:  # the main checkout's results file, also for a linked worktree's root, so rows and patches outlive the worktree (#925); outside git root's own | O(1)
    import backlog_state
    try:  # O(1)
        base = backlog_state.main_root(Path(root))  # O(1)
    except RuntimeError:  # O(1)
        base = Path(root).resolve()  # O(1)
    return base / ".superlite" / "golden-results.jsonl"  # O(1)


def hidden_run(case: dict[str, Any], wt: str | Path) -> dict[str, Any]:
    paths = []  # O(1)
    for t in case.get("hidden_tests", []):  # O(tests)
        p = Path(wt) / t["path"]  # O(1)
        p.parent.mkdir(parents=True, exist_ok=True)  # O(1)
        p.write_text(t["text"], encoding="utf-8", newline="\n")  # O(size)
        paths.append(t["path"])  # O(1)
    code, out = _run(shlex.split(case["test_cmd"]) + paths, cwd=wt, timeout=TEST_TIMEOUT)  # O(tests)
    return {"ok": golden_case.tests_green(code, out), "exit": code, "passed": _count(out, "passed"), "failed": _count(out, "failed"),
            "skipped": _count(out, "skipped"), "errors": _count(out, "errors?"), "out": out[-HIDDEN_TAIL:]}  # tests_green is the check golden_case verify uses | O(out)


def hidden_ok(case: dict[str, Any], wt: str | Path) -> bool:
    ok: bool = hidden_run(case, wt)["ok"]  # O(tests)
    return ok  # O(1)


def _plugin(src: Path) -> str:
    v: str  # O(1)
    try:  # O(1)
        v = json.loads((Path(src) / ".claude-plugin" / "plugin.json").read_text()).get("version", "?")  # O(1)
    except (OSError, ValueError):  # O(1)
        v = "?"  # O(1)
    code, sha = _run(["git", "rev-parse", "--short", "HEAD"], cwd=src)  # O(1)
    plugin: str = f"{v}+{sha.strip()}" if code == 0 and sha.strip() else v  # O(1)
    return plugin  # O(1)


def lead_plugin(clone: Path) -> str | None:  # O(workers + argv) the plugin the clone's lead loaded, read from its recorded launch argv
    try:  # O(1)
        data = json.loads((Path(clone) / ".superlite" / "fleet.json").read_text(encoding="utf-8"))  # O(1)
    except (OSError, ValueError):  # O(1)
        return None  # O(1)
    workers = data.get("workers") if isinstance(data, dict) else None  # O(1)
    if not isinstance(workers, dict):  # O(1)
        return None  # O(1)
    argv = None  # O(1)
    for rec in workers.values():  # the last lead record wins: a retried start comes after the blocked one | O(workers)
        launch = rec.get("launch") if isinstance(rec, dict) and rec.get("role") == "lead" else None  # O(1)
        if isinstance(launch, dict) and isinstance(launch.get("argv"), list):  # O(1)
            argv = launch["argv"]  # O(1)
    if argv is None:  # O(1)
        return None  # O(1)
    i = argv.index("--plugin-dir") if "--plugin-dir" in argv else -1  # O(argv)
    return _plugin(Path(str(argv[i + 1]))) if 0 <= i < len(argv) - 1 else "installed"  # O(1)


def _await(seal: ModuleType, clone: Path, case: dict[str, Any], timeout_s: int) -> dict[str, Any]:
    left = timeout_s  # O(1)
    cap = (case.get("baseline") or {}).get("lead_usd", 0) * COST_CAP  # O(1)
    while True:  # O(timeout/slice)
        res = seal.wait(clone, min(SLICE_S, max(left, 1)))  # O(1)
        if res.get("state") != "timeout":  # O(1)
            return res  # O(1)
        left -= SLICE_S  # O(1)
        live = getattr(seal, "lead_cost", None)  # the batch row exists only after the lead stopped | O(1)
        spent = live(clone) if live else float(((seal.row(clone) or {}).get("lead") or {}).get("cost_usd", 0) or 0)  # O(1)
        over = cap and spent > cap  # O(1)
        if left <= 0 or over or ABORT.is_set():  # O(1)
            return res  # O(1)


PATCH_CAP = 2 * 1024 * 1024  # bytes of a saved patch file


def _save_patch(seal: ModuleType, case: dict[str, Any], wt: str | Path | None, out_dir: str | Path | None, n: int) -> str:  # the lead's change, saved before the clone goes | O(diff)
    fn = getattr(seal, "patch", None)  # O(1)
    if not fn or not wt or out_dir is None:  # O(1)
        return ""  # O(1)
    try:  # a patch never ends a run | O(1)
        text = fn(wt, case.get("base", "")) or ""  # O(diff)
        if not text:  # O(1)
            return ""  # O(1)
        raw = text.encode("utf-8", errors="replace")  # O(diff)
        if len(raw) > PATCH_CAP:  # O(1)
            text = raw[:PATCH_CAP].decode("utf-8", errors="ignore").rsplit("\n", 1)[0] + "\n... cut\n"  # O(diff)
        name = f"{case['id']}-{n}.patch"  # O(1)
        d = Path(out_dir) / "golden"  # O(1)
        d.mkdir(parents=True, exist_ok=True)  # O(1)
        (d / name).write_text(text, encoding="utf-8", newline="\n")  # O(diff)
        return name  # O(1)
    except Exception:  # noqa: BLE001 | O(1)
        return ""  # O(1)


QUESTION_CAP = 65536  # bytes of a question.json the row reader accepts


def lead_question(path: str, inside: str | Path) -> tuple[list[dict[str, Any]], str]:
    """The questions in a lead's question.json as [{header, question, options: [labels]}], at most 4 questions of 4 options, each text one line of 300 characters without control characters; only a regular file of at most 65536 bytes under `inside`; never raises: a file that cannot be read gives ([], reason) (#1632)."""
    if not path:  # O(1)
        return [], "no question path"  # O(1)
    try:  # O(1)
        try:  # Python 3.10 to 3.12 raise RuntimeError on a symlink loop | O(1)
            real = Path(path).resolve()  # O(1)
        except RuntimeError as e:  # O(1)
            return [], f"cannot read {path}: {e}"  # O(1)
        if not real.is_relative_to(Path(inside).resolve()):  # O(1)
            return [], f"question path outside the attempt: {path}"  # O(1)
        if not real.exists():  # O(1)
            return [], f"no such file {path}"  # O(1)
        if not real.is_file():  # O(1)
            return [], f"not a regular file {path}"  # O(1)
        fd = os.open(real, os.O_RDONLY | os.O_NONBLOCK)  # a FIFO opens at once; the lead's turn is over, but a file may still change after the checks | O(1)
        with os.fdopen(fd, "rb") as f:  # O(cap)
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):  # O(1)
                return [], f"not a regular file {path}"  # O(1)
            raw = f.read(QUESTION_CAP + 1)  # O(cap)
        if len(raw) > QUESTION_CAP:  # O(1)
            return [], f"{path} is over {QUESTION_CAP} bytes"  # O(1)
        data = backlog_checks.as_batch(json.loads(raw))  # O(cap)
    except (OSError, ValueError, RecursionError) as e:  # O(1)
        return [], f"cannot read {path}: {e}"  # O(1)
    items = data.get("questions") if isinstance(data, dict) else None  # O(1)
    if not isinstance(items, list):  # O(1)
        return [], f"no questions in {path}"  # O(1)

    def one(x: object) -> str:  # O(len)
        text = "".join(" " if unicodedata.category(c).startswith("C") else c for c in str(x or ""))  # control, format, surrogate, private use, unassigned | O(len)
        return " ".join(text.split())[:300]  # O(len)
    out: list[dict[str, Any]] = []  # O(1)
    for q in items:  # O(items)
        if len(out) == 4:  # O(1)
            break  # O(1)
        if not isinstance(q, dict) or not one(q.get("question")):  # O(1)
            continue  # O(1)
        opts = q.get("options") if isinstance(q.get("options"), list) else []  # O(1)
        labels = [lb for lb in (one(o.get("label") if isinstance(o, dict) else o) for o in opts) if lb][:4]  # O(opts)
        out.append({"header": one(q.get("header")), "question": one(q.get("question")), "options": labels})  # O(1)
    return (out, "") if out else ([], f"no questions in {path}")  # O(1)


def question_lines(row: dict[str, Any]) -> list[str]:
    """One printed line per question kept in a golden row: '  question: Header: text (options: A | B)'; a malformed entry is skipped."""
    kept = row.get("question")  # O(1)
    lines = []  # O(1)
    for q in kept if isinstance(kept, list) else []:  # O(4)
        if not isinstance(q, dict):  # O(1)
            continue  # O(1)
        head = f"{q['header']}: " if q.get("header") else ""  # O(1)
        opts = q.get("options")  # O(1)
        tail = f" (options: {' | '.join(str(o) for o in opts)})" if isinstance(opts, list) and opts else ""  # O(1)
        lines.append(f"  question: {head}{q.get('question', '')}{tail}")  # O(1)
    return lines  # O(4)


def base_patch_id(case: dict[str, Any]) -> str | None:  # 12 hex of the case's base patch, None without one | O(patch)
    text = case.get("base_patch")  # O(1)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12] if isinstance(text, str) and text else None  # O(patch)


def _attempt(case: dict[str, Any], src: Path, work: Path, timeout_s: int, seal: ModuleType, n: int, plugin: str, out_dir: str | Path | None = None, earlier: list[float] | None = None) -> dict[str, Any]:
    clone = None  # O(1)
    try:  # O(1)
        clone = seal.seal(case, src, work)  # O(clone)
        base_fn = getattr(seal, "sealed_base", None)  # the commit the lead's change is diffed against, read before the lead can change anything | O(1)
        patch_case = {**case, "base": base_fn(clone, case)} if callable(base_fn) else case  # O(1)
        st = seal.start(clone)  # O(1)
        if not st.get("ok"):  # O(1)
            res = {"passed": False, "why": [f"lead did not start: {st.get('out', '')}"], "warn": [], "lead_usd": 0.0,
                   "total_usd": 0.0, "lead_turns": 0, "wall_min": 0.0, "started": False}  # O(1)
        else:  # O(1)
            lp = lead_plugin(clone)  # O(1)
            w = _await(seal, clone, case, timeout_s)  # O(timeout)
            if ABORT.is_set():  # a stopped attempt is neither red nor green: no row, the finally cleans up | O(1)
                raise RuntimeError("golden run stopped")  # O(1)
            wt = seal.worktree(clone)  # O(1)
            patch_name = _save_patch(seal, patch_case, wt, out_dir, n) if w.get("state") != "timeout" else ""  # before the hidden tests are written | O(diff)
            hid = hidden_run(case, wt) if w.get("state") in ("parked", "done") and wt else None  # hidden tests only after the lead stopped | O(tests)
            brow = seal.row(clone)  # O(1)
            suite_fn = getattr(seal, "suite", None)  # the lead's last full-suite summary, read before cleanup | O(1)
            suite = suite_fn(clone) if suite_fn and w.get("state") != "timeout" else None  # O(1)
            res = {**score(case, {"state": w.get("state"), "reason": w.get("reason", ""), "row": brow, "hidden": hid, "suite": suite, "earlier": earlier}), "started": True}  # O(1)
            if lp is not None:  # O(1)
                res["lead_plugin"] = lp  # O(1)
            if hid:  # the facts of the hidden run, so a red one can be diagnosed | O(1)
                res["hidden"] = {k: hid[k] for k in ("exit", "passed", "failed", "skipped", "errors")}  # O(1)
                if not hid["ok"]:  # O(1)
                    res["hidden_out"] = hid["out"]  # O(1)
            if patch_name:  # O(1)
                res["patch"] = patch_name  # O(1)
            elif w.get("state") in ("parked", "done") and wt and out_dir is not None and getattr(seal, "patch", None):  # a stopped lead should leave a change: the gap shows | O(1)
                res["patch"] = ""  # O(1)
                why_fn = getattr(seal, "patch_error", None)  # O(1)
                reason = (why_fn(wt) if why_fn else "") or ""  # O(1)
                res["warn"] = [*res["warn"], f"no patch saved: {reason}" if reason else "no patch saved"]  # O(1)
            if w.get("state") == "needs_decision":  # the lead's question, read before cleanup removes the clone (#1632) | O(file)
                qs, why_not = lead_question(str(w.get("reason", "")), clone)  # O(file)
                if qs:  # O(1)
                    res["question"] = qs  # O(1)
                else:  # O(1)
                    res["warn"] = [*res["warn"], f"question not read: {why_not}"]  # O(1)
            if not brow:  # no batch row yet (timeout, cost cap): the lead's cost so far, read before cleanup | O(1)
                live = getattr(seal, "lead_cost", None)  # O(1)
                spent = float(live(clone) or 0) if live else 0.0  # O(1)
                if spent > 0:  # O(1)
                    res["lead_usd"], res["total_usd"] = round(spent, 2), round(max(res["total_usd"] or 0.0, spent), 2)  # O(1)
    finally:  # O(1)
        if clone is not None:  # O(1)
            try:  # O(1)
                seal.cleanup(clone)  # O(1)
            except KeyboardInterrupt:  # the first signal landed inside the cleanup: run it again (later signals are ignored) | O(1)
                seal.cleanup(clone)  # O(1)
                raise  # O(1)
    return {"v": 1, "row": "golden", "case": case["id"], "attempt": n, **res, "plugin": plugin}  # O(1)


def _case(case: dict[str, Any], src: Path, work: Path, rerun: bool, timeout_s: int, seal: ModuleType, plugin: str, out_dir: str | Path | None = None, earlier: list[float] | None = None, machine: str | None = None) -> list[dict[str, Any]]:
    rows = []  # O(1)
    for n in (1, 2) if rerun else (1,):  # O(2)
        if ABORT.is_set():  # O(1)
            break  # O(1)
        if machine:  # O(1)
            import golden_remote  # lazy: only a machine run needs it | O(1)
            rows.append(golden_remote.attempt(machine, case, src, timeout_s, n, plugin, out_dir, earlier or [], ABORT))  # O(attempt)
        else:  # O(1)
            rows.append(_attempt(case, src, work / f"{case['id']}-{n}", timeout_s, seal, n, plugin, out_dir, earlier))  # O(attempt)
        bp = base_patch_id(case)  # every row, local or remote, names the base patch | O(patch)
        if bp is not None:  # O(1)
            rows[-1]["base_patch"] = bp  # O(1)
        if rows[-1]["passed"] or not rows[-1].get("started", True):  # a refused start has the same cause again | O(1)
            break  # O(1)
    return rows  # O(1)


def run(cases: list[dict[str, Any]], src: Path, out: Path, rerun: bool = True, timeout_s: int = 5400, seal: ModuleType | None = None, machine: str | None = None) -> list[dict[str, Any]]:
    seal = seal or golden_seal  # O(1)
    ABORT.clear()  # O(1)
    with _interruptible():  # O(1)
        plugin = _plugin(src)  # O(1)
        before = {c["id"]: _earlier(out, c["id"]) for c in cases}  # read before this run appends | O(cases * lines)
        work = Path(tempfile.mkdtemp(prefix="golden-"))  # O(1)
        rows = []  # O(1)
        try:  # O(1)
            err = None  # O(1)
            with ThreadPoolExecutor(max_workers=max(len(cases), 1)) as ex:  # O(cases)
                try:  # O(1)
                    futs = [ex.submit(_case, c, src, work, rerun, timeout_s, seal, plugin, Path(out).parent, before[c["id"]], machine) for c in cases]  # O(cases)
                    for f in futs:  # O(cases)
                        try:  # one case failing never drops the rows of the others | O(1)
                            rows.extend(f.result())  # O(1)
                        except Exception as e:  # noqa: BLE001 | O(1)
                            err = err or e  # O(1)
                except BaseException:  # interrupted: end the waits, the attempts' finally clauses clean their clones | O(1)
                    ABORT.set()  # O(1)
                    ex.shutdown(wait=True, cancel_futures=True)  # O(attempt)
                    raise  # O(1)
            if err:  # O(1)
                raise err  # O(1)
        finally:  # O(1)
            try:  # O(1)
                if rows:  # O(1)
                    Path(out).parent.mkdir(parents=True, exist_ok=True)  # O(1)
                    with open(out, "a") as fh:  # append, never rewrite
                        for r in rows:  # O(rows)
                            fh.write(json.dumps(r) + "\n")  # O(row)
            finally:  # O(1)
                try:  # O(1)
                    shutil.rmtree(work, ignore_errors=True)  # O(files)
                finally:  # O(1)
                    drop = getattr(seal, "drop_gh", None)  # O(1)
                    if drop:  # after every attempt: parallel cases share the folder | O(1)
                        drop()  # O(1)
    return rows  # O(1)


def _history(out: Path, cid: str | None) -> int:
    rows = []  # O(1)
    if out.exists():  # O(1)
        for x in out.read_text(encoding="utf-8", errors="replace").splitlines():  # O(lines)
            try:  # a torn line never ends the history | O(1)
                r = json.loads(x) if x.strip() else None  # O(len)
            except ValueError:  # O(1)
                continue  # O(1)
            if isinstance(r, dict):  # O(1)
                rows.append(r)  # O(1)
    by: dict[str, list[float]] = {}  # O(1)
    shares: dict[str, list[float]] = {}  # O(1)
    for r in rows:  # O(rows)
        usd = r.get("lead_usd")  # O(1)
        if not isinstance(usd, (int, float)) or isinstance(usd, bool) or usd <= 0:  # a row with no cost is no run to count | O(1)
            continue  # O(1)
        if r.get("row") == "golden" and r.get("started", True) and isinstance(r.get("case"), str) and (cid is None or r.get("case") == cid):  # O(1)
            by.setdefault(r["case"], []).append(usd)  # O(1)
            sh = r.get("hidden_share")  # O(1)
            if isinstance(sh, (int, float)) and not isinstance(sh, bool):  # O(1)
                shares.setdefault(r["case"], []).append(sh)  # O(1)
    for k, v in sorted(by.items()):  # O(cases)
        spread = (max(v) / min(v)) if min(v) else 0.0  # O(runs)
        noise = f"max/min {spread:.2f}" if len(v) >= 5 else "(noise from 5 runs)"  # O(1)
        hid = f" hidden {statistics.median(shares[k]):.2f}" if shares.get(k) else ""  # O(runs)
        print(f"{k}: runs {len(v)} median lead ${statistics.median(v):.2f}{hid} {noise}")  # O(1)
    return 0  # O(1)


def _hangup(signum: int, frame: FrameType | None) -> None:  # end the run so the finally clauses clean up; later signals, a repeated Ctrl-C too, are ignored so the cleanup ends | O(1)
    if _HUNG:  # O(1)
        return  # O(1)
    _HUNG.append(1)  # O(1)
    raise KeyboardInterrupt


@contextmanager
def _interruptible(ignored: bool = False) -> Generator[None]:  # SIGINT, SIGHUP and SIGTERM interrupt the main thread; `ignored` also takes over an ignored signal | O(1)
    if threading.current_thread() is not threading.main_thread():  # only the main thread may set handlers | O(1)
        yield  # O(1)
        return  # O(1)
    _HUNG.clear()  # O(1)
    old: dict[signal.Signals, Any] = {}  # O(1)
    try:  # O(1)
        for s in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM):  # O(1)
            h = signal.getsignal(s)  # O(1)
            if h == signal.SIG_IGN and not ignored:  # nohup stays | O(1)
                continue  # O(1)
            old[s] = h  # O(1)
            signal.signal(s, _hangup)  # O(1)
        yield  # O(1)
    finally:  # O(1)
        for s, h in old.items():  # O(1)
            signal.signal(s, signal.SIG_DFL if h is None else h)  # O(1)


def _host_attempt(a: argparse.Namespace) -> int:  # one attempt on this machine, the row written whole to a file | O(attempt)
    try:  # O(1)
        case = json.loads(Path(a.case).read_text(encoding="utf-8"))  # O(size)
        earlier = [float(x) for x in a.earlier.split(",") if x.strip()]  # O(1)
    except (OSError, ValueError) as e:  # O(1)
        print(f"golden: cannot read case {a.case}: {e}", file=sys.stderr)  # O(1)
        return 2  # O(1)
    ABORT.clear()  # O(1)
    with _interruptible(ignored=True):  # O(1)
        work = Path(tempfile.mkdtemp(prefix="golden-"))  # O(1)
        try:  # O(1)
            row = _attempt(case, Path(a.src).resolve(), work / f"{case['id']}-{a.n}", a.timeout, golden_seal, a.n, "", Path(a.out_dir), earlier)  # O(attempt)
        except KeyboardInterrupt:  # O(1)
            return 130  # O(1)
        finally:  # O(1)
            shutil.rmtree(work, ignore_errors=True)  # O(files)
            drop = getattr(golden_seal, "drop_gh", None)  # O(1)
            if drop:  # O(1)
                drop()  # O(1)
    dest = Path(a.row)  # O(1)
    dest.parent.mkdir(parents=True, exist_ok=True)  # O(1)
    tmp = Path(str(dest) + ".tmp")  # O(1)
    tmp.write_text(json.dumps(row) + "\n", encoding="utf-8")  # O(row)
    os.replace(tmp, dest)  # O(1)
    print(json.dumps(row))  # O(row)
    return 0  # O(1)


def main(argv: list[str]) -> int:
    if os.environ.get("SUPERLITE_FLEET_WORKER"):  # O(1)
        print("golden: refused inside a lead or worker", file=sys.stderr)  # O(1)
        return 2  # O(1)
    ap = argparse.ArgumentParser(prog="golden", epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")  # O(1)
    ap.add_argument("--plan", help="accepted and ignored (#336)")  # accepted and ignored (#1346) | O(1)
    sub = ap.add_subparsers(dest="cmd", required=True)  # O(1)
    r = sub.add_parser("run")  # O(1)
    g = r.add_mutually_exclusive_group()  # O(1)
    g.add_argument("--level", choices=sorted(LEVELS))  # O(1)
    g.add_argument("--ids")  # O(1)
    r.add_argument("--no-rerun", action="store_true")  # O(1)
    r.add_argument("--timeout", type=int, default=5400)  # O(1)
    r.add_argument("--root", default=".")  # O(1)
    r.add_argument("--machine")  # O(1)
    t = sub.add_parser("attempt")  # O(1)
    t.add_argument("--case", required=True)  # O(1)
    t.add_argument("--out-dir", required=True)  # O(1)
    t.add_argument("--row", required=True)  # O(1)
    t.add_argument("--n", type=int, default=1)  # O(1)
    t.add_argument("--timeout", type=int, default=5400)  # O(1)
    t.add_argument("--earlier", default="")  # O(1)
    t.add_argument("--src", default=".")  # O(1)
    h = sub.add_parser("history")  # O(1)
    h.add_argument("id", nargs="?")  # O(1)
    h.add_argument("--root", default=".")  # O(1)
    for sp in dict.fromkeys(sub.choices.values()):  # --plan after the verb is accepted and ignored (#1346) | O(1)
        if "--plan" not in sp._option_string_actions:  # O(1)
            sp.add_argument("--plan", default=argparse.SUPPRESS, help="accepted and ignored (#336)")  # O(1)
    try:  # O(1)
        a = ap.parse_args(argv)  # O(1)
    except SystemExit as e:  # O(1)
        return int(e.code or 0)  # O(1)
    if a.cmd == "attempt":  # O(1)
        return _host_attempt(a)  # O(attempt)
    root = Path(a.root).resolve()  # O(1)
    out = results_file(root)  # O(1)
    if a.cmd == "history":  # O(1)
        return _history(out, a.id)  # O(rows)
    allc = {c["id"]: c for c in golden_case.cases(root)}  # O(cases)
    ids = a.ids.split(",") if a.ids else LEVELS[a.level or "minor"]  # O(1)
    bad = [i for i in ids if i not in allc]  # O(ids)
    if bad:  # O(1)
        print(f"golden: unknown case {', '.join(bad)}", file=sys.stderr)  # O(1)
        return 2  # O(1)
    machine = None if a.machine in (None, "", "local") else a.machine  # O(1)
    if machine:  # O(1)
        import golden_remote  # lazy: only a machine run needs it | O(1)
        try:  # O(1)
            with _interruptible():  # O(1)
                why = golden_remote.ready(machine)  # O(1)
        except KeyboardInterrupt:  # O(1)
            print("golden: stopped during the machine check; no attempt started", file=sys.stderr)  # O(1)
            return 130  # O(1)
        if why:  # O(1)
            print(f"golden: machine {machine}: {why}", file=sys.stderr)  # O(1)
            return 2  # O(1)
    try:  # O(1)
        rows = run([allc[i] for i in ids], root, out, not a.no_rerun, a.timeout, **({"machine": machine} if machine else {}))  # O(cases)
    except KeyboardInterrupt:  # O(1)
        print("golden: stopped; leads, workers and work folder are cleaned up", file=sys.stderr)  # O(1)
        return 130  # O(1)
    except Exception as e:  # a failed clone or checkout in seal | O(1)
        print(f"golden: {e}", file=sys.stderr)  # O(1)
        return 2  # O(1)
    final = {x["case"]: x for x in rows}  # the last attempt decides
    for x in final.values():  # O(cases)
        if x.get("started", True):  # O(1)
            print(result_line(x))  # O(1)
            for line in question_lines(x):  # O(4)
                print(line)  # O(1)
        else:  # O(1)
            print(f"{x['case']}: NOT RUN {(x['why'] or [''])[0].splitlines()[0] if x['why'] else ''}".rstrip())  # O(1)
    return 0 if all(x["passed"] for x in final.values()) else 1  # O(cases)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
