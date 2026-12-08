#!/usr/bin/env python3
"""Append-only incident log: add, hotspots, summary. Stdlib only.
--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)."""
# Complexity notation:
#   i = entries in the log, B = bytes of the log, f = distinct files in the log, d = distinct values of one field,
#   k = entries printed (--max), c = length of the context text, w = width of one log line, a = length of --files
from __future__ import annotations  # O(1)
from types import ModuleType  # O(1)
from typing import Any, IO, NoReturn  # O(1)
import argparse  # O(1)
import json  # O(1)
import os  # O(1)
import subprocess  # O(1)
import sys  # O(1)
import time  # O(1)
from collections import Counter  # O(1)
from pathlib import Path  # O(1)

KINDS = ("test-failure", "exception", "workaround", "spec-ambiguity",  # O(1)
         "assumption", "flaky", "perf", "unsure", "verified")  # O(1)
CONFIDENCE = ("low", "medium", "high")  # O(1)
MAX_CONTEXT = 200  # O(1)

if os.name == "nt":  # O(1)
    import msvcrt  # O(1)

    def _lock(f: IO[Any]) -> None:  # O(1) per attempt
        f.seek(0)  # O(1)
        while True:  # O(1) per attempt: retries until the lock is free (contention wait)
            try:  # O(1)
                msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)  # O(1)
                return  # O(1)
            except OSError:  # O(1)
                time.sleep(0.01)  # O(1) 10 ms sleep per retry

    def _unlock(f: IO[Any]) -> None:  # O(1)
        f.seek(0)  # O(1)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)  # O(1)
else:  # O(1)
    import fcntl  # O(1)

    def _lock(f: IO[Any]) -> None:  # O(1)
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)  # O(1) + blocks until the lock is free

    def _unlock(f: IO[Any]) -> None:  # O(1)
        fcntl.flock(f.fileno(), fcntl.LOCK_UN)  # O(1)


def _die(msg: str) -> NoReturn:  # O(1)
    print(f"error: {msg}", file=sys.stderr)  # O(1)
    sys.exit(2)  # O(1)


def _clean(s: str | None) -> str | None:  # O(len(s))
    return s.encode("utf-8", "surrogateescape").decode("utf-8", "replace") if isinstance(s, str) else s  # O(len(s))


def make_entry(file: str, line: int, context: str, agent: str | None = None, kind: str | None = None, resolution: str | None = None, confidence: str | None = None) -> dict[str, Any]:  # O(c)
    """One validated log entry; ValueError on bad input."""
    file, context = _clean(file) or "", _clean(context) or ""  # O(c)
    agent, resolution = _clean(agent), _clean(resolution)  # O(c)
    if line < 0:  # O(1)
        raise ValueError("line must be >= 0")  # O(1)
    if kind is not None and kind not in KINDS:  # O(1)
        raise ValueError(f"kind must be one of: {', '.join(KINDS)}")  # O(1)
    if confidence is not None and confidence not in CONFIDENCE:  # O(1)
        raise ValueError(f"confidence must be one of: {', '.join(CONFIDENCE)}")  # O(1)
    if not file or not context:  # O(1)
        raise ValueError("file and context are required")  # O(1)
    ctx = context  # O(1)
    if len(ctx) > MAX_CONTEXT:  # O(1)
        ctx = ctx[:MAX_CONTEXT - 1] + "…"  # O(c)
    entry = {"file": file, "line": int(line), "context": ctx}  # O(c)
    for key, val in (("agent", agent), ("kind", kind), ("resolution", resolution),  # O(1) iterations (4)
                     ("confidence", confidence)):
        if val is not None:  # O(1)
            entry[key] = val  # O(1)
    now = time.time()  # O(1)
    entry["time"] = time.strftime("%H:%M:%S", time.localtime(now))  # O(1)
    entry["epoch"] = now  # comparable with a test run's start, across midnight too (#101) | O(1)
    return entry  # O(1)


def append(log: str | Path, entries: list[dict[str, Any]]) -> None:  # O(total c) + one open, lock and fsync for the whole batch
    """Append entries (dicts from make_entry) under one lock: one open and one fsync."""
    if not entries:  # O(1)
        return  # O(1)
    data = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries).encode("utf-8")  # O(total c)
    path = Path(log)  # O(1)
    path.parent.mkdir(parents=True, exist_ok=True)  # O(1)
    with open(path, "ab+") as f:  # O(1)
        _lock(f)  # O(1)
        try:  # O(1)
            f.seek(0, os.SEEK_END)  # O(1)
            f.write(data)  # O(total c) append
            f.flush()  # O(1)
            os.fsync(f.fileno())  # O(total c) I/O flush
        finally:  # O(1)
            _unlock(f)  # O(1)


def cmd_add(a: argparse.Namespace) -> int:  # O(c) + file append O(c) + fsync
    try:  # O(1)
        entry = make_entry(a.file, a.line, a.context, a.agent, a.kind, a.resolution,  # O(c)
                           a.confidence)
    except ValueError as e:  # O(1)
        _die(str(e))  # O(1)
    append(a.log, [entry])  # O(c) + fsync
    return 0  # O(1)


def _read(log: str | Path) -> list[dict[str, Any]]:  # O(B)
    path = Path(log)  # O(1)
    if not path.exists():  # O(1)
        return []  # O(1)
    out = []  # O(1)
    with open(path, encoding="utf-8", errors="replace") as f:  # O(1) open
        for ln in f:  # O(i) iterations
            ln = ln.strip()  # O(w)
            if not ln:  # O(1)
                continue  # O(1)
            try:  # O(1)
                e = json.loads(ln)  # O(w)
            except json.JSONDecodeError:  # O(1)
                continue  # O(1)
            if isinstance(e, dict) and "file" in e and "line" in e:  # O(1)
                out.append(e)  # O(1)
    return out  # O(1)


def _norm(p: object) -> str:  # O(len(path))
    return str(p).replace("\\", "/")  # O(len(path))


TOOL_KINDS = {"probe": "probe_run", "contract": "pt_review"}  # --kind names for the tools that log without a kind | O(1)


def _tool(e: dict[str, Any]) -> str | None:  # O(1)
    tool: str | None = e.get("agent") or e.get("tool")  # O(1)
    return tool  # O(1)


def _git_root(log: Path) -> Path | None:  # O(1) + one git spawn
    """The git top of the log's folder; None outside git."""
    try:  # O(1)
        r = subprocess.run(["git", "-C", str(log.parent), "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=30)  # O(1) + spawn
        if r.returncode == 0 and r.stdout.strip():  # O(1)
            return Path(r.stdout.strip())  # O(1)
    except (OSError, subprocess.TimeoutExpired):  # O(1)
        pass  # O(1)
    return None  # O(1)


class _View:  # O(1)
    """The log as the packet and `finish` read it (#1506): paths normalized against the git top, open entries by
    pt_review.open_entries against the run summaries beside the log, and the newest logged entry per location."""

    def __init__(self, log: str | Path, pt_review: ModuleType) -> None:  # O(B + i*S*F) + one git spawn
        path = Path(log)  # O(1)
        top = _git_root(path)  # O(1) + spawn
        self.root = top or path.parent.parent  # outside git, the log folder's parent | O(1)
        self.pt = pt_review  # O(1)
        entries = [e for e in pt_review.read_incidents(path, self.root) if e.get("kind") != "verified"]  # a `verified` entry is no incident | O(B)
        try:  # O(1)
            runs = [pt_review.norm_summary(r, self.root) for r in pt_review.run_summaries(path.parent / "test-summary.json")]  # O(S*file size)
        except (OSError, TypeError, ValueError, AttributeError):  # an unreadable summary means no runs | O(1)
            runs = []  # O(1)
        try:  # a file no longer on disk and a spot a progress.md `Ruling:` names are no open incident, as in the packet and `finish` | O(1)
            if top is not None:  # outside git the gone-file filter is skipped, as in `finish` | O(1)
                entries = pt_review.split_gone(top, entries, None)[0]  # O(i)
            rulings = pt_review.ledger_rulings(path.with_name("progress.md"))  # O(ledger bytes)
            entries = [e for e in entries if not pt_review.ruled(e, rulings)]  # O(i*R*m)
            gone = {id(e) for e, _ in pt_review.outdated_incidents(self.root, entries, None)}  # a run_tests failure whose test file changed after it, as the packet moves it out; no base here, so the test file alone (#1506) | O(i*B)
            entries = [e for e in entries if id(e) not in gone]  # O(i)
        except Exception:  # noqa: BLE001 | O(1)
            pass  # O(1)
        self.opened = pt_review.open_entries(entries, runs)  # O(i*S*F)
        self.logged: dict[tuple[str, int], dict[str, Any]] = {}  # location -> its newest entry, as logged | O(1)
        for e in _read(path):  # O(i)
            if e.get("kind") != "verified":  # O(1)
                try:  # O(1)
                    self.logged[(pt_review.norm_path(self.root, _norm(e["file"])), int(e["line"] or 0))] = e  # a later entry overwrites | O(len(path))
                except (TypeError, ValueError):  # O(1)
                    continue  # O(1)

    def open_locs(self) -> list[str]:  # O(l log l)
        return sorted({f"{e['file']}:{e['line']}" for e in self.opened})  # O(l log l)

    def ruling(self, a: argparse.Namespace, loc: tuple[str, int], kind: str | None) -> dict[str, Any]:  # O(c)
        """The resolve record for a location, in its newest entry's logged spelling."""
        base = self.logged.get(loc, {"file": loc[0]})  # O(1)
        try:  # O(1)
            return make_entry(base["file"], loc[1], f"{a.resolution}: {a.ruling}", a.agent, kind if kind in KINDS else None, a.resolution)  # O(c)
        except ValueError as e:  # O(1)
            _die(str(e))  # O(1)


def _bulk_resolve(a: argparse.Namespace, view: _View) -> int:  # O(i) + one locked append
    """Close every open location holding an open entry of kind K or logged by tool K, one ruling per location (#416, #1506)."""
    want = TOOL_KINDS.get(a.kind, a.kind)  # O(1)
    hit: dict[tuple[str, int], dict[str, Any]] = {}  # location -> its newest matching open entry, first-seen order | O(1)
    for e in view.opened:  # O(l)
        if e.get("kind") == a.kind or want in (e.get("kind"), _tool(e)) or (a.kind == "unknown" and not e.get("kind")):  # `unknown` is how the no-match list names a kind-less entry | O(1)
            hit[(e["file"], e["line"])] = e  # O(1)
    if not hit:  # O(1)
        kinds = Counter(e.get("kind") or "unknown" for e in view.opened)  # O(l)
        tools = Counter(_tool(e) for e in view.opened if _tool(e))  # O(l)
        lists = [f"open by kind: {', '.join(f'{k}={n}' for k, n in sorted(kinds.items()))}"]  # O(k log k)
        if tools:  # O(1)
            lists.append(f"by agent: {', '.join(f'{k}={n}' for k, n in sorted(tools.items()))}")  # O(t log t)
        _die(f"no open incident of kind {a.kind}; " + ("; ".join(lists) if view.opened else "none is open"))  # O(1)
    batch = [view.ruling(a, loc, e.get("kind")) for loc, e in hit.items()]  # O(l*c)
    append(a.log, batch)  # O(total c) + one fsync
    for r in batch:  # O(l)
        print(f"{a.resolution} {r['file']}:{r['line']}")  # O(1)
    print(f"closed {len(batch)} of kind {a.kind} ({a.resolution})")  # O(1)
    return 0  # O(1)


def cmd_resolve(a: argparse.Namespace) -> int:  # O(B + i*S*F) + one locked append
    """Close the incident at --file/--line, every kind at it (or every open one of --kind K), with a ruling: append an
    entry with the location's kind and a resolved resolution, so the packet and `finish` (newest non-verified entry per
    location) stop counting it as open. Open is decided as the packet decides it (#1506)."""
    import pt_review  # the resolutions the packet counts as closed; lazy, `add` stays light | O(module)
    if a.resolution not in pt_review.RESOLVED:  # O(1)
        _die(f"--resolution must be one of: {', '.join(sorted(pt_review.RESOLVED))}")  # O(1)
    if not a.ruling:  # O(1)
        _die("give the ruling: --ruling TEXT (or --reason TEXT)")  # O(1)
    if a.kind and (a.file is not None or a.line is not None):  # O(1)
        _die("give --file F --line N, or --kind K, not both")  # O(1)
    if not a.kind and (a.file is None or a.line is None):  # O(1)
        _die("give --file F --line N, or --kind K")  # O(1)
    view = _View(a.log, pt_review)  # O(B + i*S*F)
    if a.kind:  # O(1)
        return _bulk_resolve(a, view)  # O(i)
    want = (pt_review.norm_path(view.root, _norm(a.file)), a.line)  # any logged spelling of the file matches | O(len(path))
    if want not in view.logged:  # O(1)
        opened = view.open_locs()  # O(l log l)
        _die(f"no incident at {want[0]}:{a.line}" + (f"; open: {', '.join(opened[:20])}" if opened else "; none is open"))  # O(1)
    entry = view.ruling(a, want, view.logged[want].get("kind"))  # the location's newest entry: its logged spelling and kind | O(c)
    append(a.log, [entry])  # O(c) + fsync
    print(f"{a.resolution} {entry['file']}:{a.line}")  # O(1)
    return 0  # O(1)


def cmd_hotspots(a: argparse.Namespace) -> int:  # O(B + i log i)
    entries = _read(a.log)  # O(B)
    if a.files:  # O(1)
        wanted = {_norm(x.strip()) for arg in a.files for x in arg.split(",") if x.strip()}  # O(a + f)
        entries = [e for e in entries if _norm(e["file"]) in wanted]  # O(i)
    counts = Counter((_norm(e["file"]), e["line"]) for e in entries  # O(i) Counter
                     if e.get("kind") != "verified")  # O(1)
    import pt_review  # the resolutions the packet counts as closed; lazy | O(module)
    newest = {}  # location -> its newest non-verified entry, as the packet and `finish` count open | O(1)
    for e in entries:  # O(i)
        if e.get("kind") != "verified":  # O(1)
            newest[(_norm(e["file"]), e["line"])] = e  # O(1)
    entries = [e for e in entries  # one entry per location, none of the resolved | O(i)
               if e.get("kind") == "verified"
               or (newest[(_norm(e["file"]), e["line"])] is e
                   and str(e.get("resolution", "")).lower() not in pt_review.RESOLVED)]

    def key(e: dict[str, Any]) -> tuple[int, int, int, str, object]:  # O(1) per call
        loc = (_norm(e["file"]), e["line"])  # O(1)
        verified = e.get("kind") == "verified"  # O(1)
        repeated = not verified and counts[loc] > 1  # O(1)
        unresolved = not verified and e.get("resolution") in (None, "open")  # O(1)
        low = e.get("confidence") == "low"  # O(1)
        return (0 if repeated else 1, 0 if unresolved else 1,  # O(1)
                0 if low else 1, loc[0], loc[1])  # O(1)

    entries.sort(key=key)  # O(i log i)
    for e in entries[:a.max]:  # O(min(i, k)) iterations
        print(json.dumps(e, ensure_ascii=False))  # O(w)
    return 0  # O(1)


def cmd_summary(a: argparse.Namespace) -> int:  # O(B + i + d log d + f)
    entries = _read(a.log)  # O(B)
    print(f"total: {len(entries)}")  # O(1)
    for name in ("kind", "resolution"):  # O(1) iterations (2)
        c = Counter(e.get(name, "-") for e in entries)  # O(i)
        print(f"{name}: " + ", ".join(f"{k}={v}" for k, v in sorted(c.items())))  # O(d log d)
    c = Counter(_norm(e["file"]) for e in entries)  # O(i)
    print("files: " + ", ".join(f"{k}={v}" for k, v in c.most_common(10)))  # O(f) most_common(10)
    return 0  # O(1)


def main(argv: list[str] | None = None) -> int:  # O(1) parser setup + command cost
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
    import autocommit  # O(1)
    import state  # O(1)
    argv = list(sys.argv[1:] if argv is None else argv)  # O(len argv)
    argv, plan = autocommit.split_plan(argv)  # --plan P is accepted and ignored (#336) | O(len argv)
    if plan == "":  # O(1) --plan without a value
        print("usage: incident.py add|resolve|hotspots|summary ... [--plan P]", file=sys.stderr)  # O(1)
        return 2  # O(1)
    p = argparse.ArgumentParser(prog="incident.py", epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")  # O(1)
    log = state.incident_log()  # the session's run, else ./.superlite (#87) | O(d)
    sub = p.add_subparsers(dest="cmd", required=True)  # O(1)
    s = sub.add_parser("add")  # O(1)
    s.add_argument("--file", required=True)  # O(1)
    s.add_argument("--line", type=int, required=True)  # O(1)
    s.add_argument("--context", required=True)  # O(1)
    s.add_argument("--agent")  # O(1)
    s.add_argument("--kind", choices=KINDS)  # `--help` lists them (#85) | O(1)
    s.add_argument("--resolution")  # O(1)
    s.add_argument("--confidence")  # O(1)
    s.add_argument("--log", default=log)  # O(1)
    s.set_defaults(fn=cmd_add)  # O(1)
    s = sub.add_parser("resolve", help="close the incident at FILE:LINE, or every open one of --kind K, with a ruling (#116, #416)")  # O(1)
    s.add_argument("--file")  # O(1)
    s.add_argument("--line", type=int)  # O(1)
    s.add_argument("--kind", help="close every open incident of this kind or logged by this tool (probe = probe_run, contract = pt_review); not with --file/--line")  # O(1)
    s.add_argument("--ruling", "--reason", dest="ruling", help="why it is closed; becomes the entry's context")  # O(1)
    s.add_argument("--resolution", default="resolved", help="fixed, resolved, closed, wontfix or accepted")  # O(1)
    s.add_argument("--agent")  # O(1)
    s.add_argument("--log", default=log)  # O(1)
    s.set_defaults(fn=cmd_resolve)  # O(1)
    s = sub.add_parser("hotspots")  # O(1)
    s.add_argument("--files", nargs="+", help="paths, separate or comma-separated")  # O(1)
    s.add_argument("--log", default=log)  # O(1)
    s.add_argument("--max", type=int, default=30)  # O(1)
    s.set_defaults(fn=cmd_hotspots)  # O(1)
    s = sub.add_parser("summary")  # O(1)
    s.add_argument("--log", default=log)  # O(1)
    s.set_defaults(fn=cmd_summary)  # O(1)
    a = p.parse_args(argv)  # O(len(argv))
    code: int = a.fn(a)  # O(cmd cost)
    return code  # O(1)


if __name__ == "__main__":  # O(1)
    sys.exit(main())  # O(1)
