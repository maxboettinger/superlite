#!/usr/bin/env python3
"""Append-only incident log: add, hotspots, summary. Stdlib only.
--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)."""
from __future__ import annotations
from types import ModuleType
from typing import Any, NoReturn
import argparse
import json
import os
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

KINDS = ("test-failure", "exception", "workaround", "spec-ambiguity",
         "assumption", "flaky", "perf", "unsure", "verified")
CONFIDENCE = ("low", "medium", "high")
MAX_CONTEXT = 200

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.append(HERE)
from jsonfile import _lock, _unlock  # noqa: E402,F401


def _die(msg: str) -> NoReturn:
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(2)


def _clean(s: str | None) -> str | None:
    return s.encode("utf-8", "surrogateescape").decode("utf-8", "replace") if isinstance(s, str) else s


def make_entry(file: str, line: int, context: str, agent: str | None = None, kind: str | None = None, resolution: str | None = None, confidence: str | None = None) -> dict[str, Any]:
    """One validated log entry; ValueError on bad input."""
    file, context = _clean(file) or "", _clean(context) or ""
    agent, resolution = _clean(agent), _clean(resolution)
    if line < 0:
        raise ValueError("line must be >= 0")
    if kind is not None and kind not in KINDS:
        raise ValueError(f"kind must be one of: {', '.join(KINDS)}")
    if confidence is not None and confidence not in CONFIDENCE:
        raise ValueError(f"confidence must be one of: {', '.join(CONFIDENCE)}")
    if not file or not context:
        raise ValueError("file and context are required")
    ctx = context
    if len(ctx) > MAX_CONTEXT:
        ctx = ctx[:MAX_CONTEXT - 1] + "…"
    entry = {"file": file, "line": int(line), "context": ctx}
    for key, val in (("agent", agent), ("kind", kind), ("resolution", resolution),
                     ("confidence", confidence)):
        if val is not None:
            entry[key] = val
    now = time.time()
    entry["time"] = time.strftime("%H:%M:%S", time.localtime(now))
    entry["epoch"] = now  # comparable with a test run's start, across midnight too (#101)
    return entry


def append(log: str | Path, entries: list[dict[str, Any]]) -> None:  # one open, lock and fsync for the whole batch
    """Append entries (dicts from make_entry) under one lock: one open and one fsync."""
    if not entries:
        return
    data = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries).encode("utf-8")
    path = Path(log)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "ab+") as f:
        _lock(f)
        try:
            f.seek(0, os.SEEK_END)
            f.write(data)  # append
            f.flush()
            os.fsync(f.fileno())
        finally:
            _unlock(f)


def cmd_add(a: argparse.Namespace) -> int:
    try:
        entry = make_entry(a.file, a.line, a.context, a.agent, a.kind, a.resolution,
                           a.confidence)
    except ValueError as e:
        _die(str(e))
    append(a.log, [entry])
    return 0


def _read(log: str | Path) -> list[dict[str, Any]]:
    path = Path(log)
    if not path.exists():
        return []
    out = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                e = json.loads(ln)
            except json.JSONDecodeError:
                continue
            if isinstance(e, dict) and "file" in e and "line" in e:
                out.append(e)
    return out


def _norm(p: object) -> str:
    return str(p).replace("\\", "/")


TOOL_KINDS = {"probe": "probe_run", "contract": "pt_review"}  # --kind names for the tools that log without a kind


def _tool(e: dict[str, Any]) -> str | None:
    tool: str | None = e.get("agent") or e.get("tool")
    return tool


def _git_root(log: Path) -> Path | None:
    """The git top of the log's folder; None outside git."""
    try:
        r = subprocess.run(["git", "-C", str(log.parent), "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=30)
        if r.returncode == 0 and r.stdout.strip():
            return Path(r.stdout.strip())
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


class _View:
    """The log as the packet and `finish` read it (#1506): paths normalized against the git top, open entries by
    pt_review.open_entries against the run summaries beside the log, and the newest logged entry per location."""

    def __init__(self, log: str | Path, pt_review: ModuleType) -> None:
        path = Path(log)
        top = _git_root(path)
        self.root = top or path.parent.parent  # outside git, the log folder's parent
        self.pt = pt_review
        entries = [e for e in pt_review.read_incidents(path, self.root) if e.get("kind") != "verified"]  # a `verified` entry is no incident
        try:
            runs = [pt_review.norm_summary(r, self.root) for r in pt_review.run_summaries(path.parent / "test-summary.json")]
        except (OSError, TypeError, ValueError, AttributeError):  # an unreadable summary means no runs
            runs = []
        try:  # a file no longer on disk and a spot a progress.md `Ruling:` names are no open incident, as in the packet and `finish`
            if top is not None:  # outside git the gone-file filter is skipped, as in `finish`
                entries = pt_review.split_gone(top, entries, None)[0]
            rulings = pt_review.ledger_rulings(path.with_name("progress.md"))
            entries = [e for e in entries if not pt_review.ruled(e, rulings)]
            gone = {id(e) for e, _ in pt_review.outdated_incidents(self.root, entries, None)}  # a run_tests failure whose test file changed after it, as the packet moves it out; no base here, so the test file alone (#1506)
            entries = [e for e in entries if id(e) not in gone]
        except Exception:  # noqa: BLE001
            pass
        self.opened = pt_review.open_entries(entries, runs)
        self.logged: dict[tuple[str, int], dict[str, Any]] = {}  # location -> its newest entry, as logged
        for e in _read(path):
            if e.get("kind") != "verified":
                try:
                    self.logged[(pt_review.norm_path(self.root, _norm(e["file"])), int(e["line"] or 0))] = e  # a later entry overwrites
                except (TypeError, ValueError):
                    continue

    def open_locs(self) -> list[str]:
        return sorted({f"{e['file']}:{e['line']}" for e in self.opened})

    def ruling(self, a: argparse.Namespace, loc: tuple[str, int], kind: str | None) -> dict[str, Any]:
        """The resolve record for a location, in its newest entry's logged spelling."""
        base = self.logged.get(loc, {"file": loc[0]})
        try:
            return make_entry(base["file"], loc[1], f"{a.resolution}: {a.ruling}", a.agent, kind if kind in KINDS else None, a.resolution)
        except ValueError as e:
            _die(str(e))


def _bulk_resolve(a: argparse.Namespace, view: _View) -> int:
    """Close every open location holding an open entry of kind K or logged by tool K, one ruling per location (#416, #1506)."""
    want = TOOL_KINDS.get(a.kind, a.kind)
    hit: dict[tuple[str, int], dict[str, Any]] = {}  # location -> its newest matching open entry, first-seen order
    for e in view.opened:
        if e.get("kind") == a.kind or want in (e.get("kind"), _tool(e)) or (a.kind == "unknown" and not e.get("kind")):  # `unknown` is how the no-match list names a kind-less entry
            hit[(e["file"], e["line"])] = e
    if not hit:
        kinds = Counter(e.get("kind") or "unknown" for e in view.opened)
        tools = Counter(_tool(e) for e in view.opened if _tool(e))
        lists = [f"open by kind: {', '.join(f'{k}={n}' for k, n in sorted(kinds.items()))}"]
        if tools:
            lists.append(f"by agent: {', '.join(f'{k}={n}' for k, n in sorted(tools.items()))}")
        _die(f"no open incident of kind {a.kind}; " + ("; ".join(lists) if view.opened else "none is open"))
    batch = [view.ruling(a, loc, e.get("kind")) for loc, e in hit.items()]
    append(a.log, batch)
    for r in batch:
        print(f"{a.resolution} {r['file']}:{r['line']}")
    print(f"closed {len(batch)} of kind {a.kind} ({a.resolution})")
    return 0


def cmd_resolve(a: argparse.Namespace) -> int:
    """Close the incident at --file/--line, every kind at it (or every open one of --kind K), with a ruling: append an
    entry with the location's kind and a resolved resolution, so the packet and `finish` (newest non-verified entry per
    location) stop counting it as open. Open is decided as the packet decides it (#1506)."""
    import pt_review  # the resolutions the packet counts as closed; lazy, `add` stays light
    if a.resolution not in pt_review.RESOLVED:
        _die(f"--resolution must be one of: {', '.join(sorted(pt_review.RESOLVED))}")
    if not a.ruling:
        _die("give the ruling: --ruling TEXT (or --reason TEXT)")
    if a.kind and (a.file is not None or a.line is not None):
        _die("give --file F --line N, or --kind K, not both")
    if not a.kind and (a.file is None or a.line is None):
        _die("give --file F --line N, or --kind K")
    view = _View(a.log, pt_review)
    if a.kind:
        return _bulk_resolve(a, view)
    want = (pt_review.norm_path(view.root, _norm(a.file)), a.line)  # any logged spelling of the file matches
    if want not in view.logged:
        opened = view.open_locs()
        _die(f"no incident at {want[0]}:{a.line}" + (f"; open: {', '.join(opened[:20])}" if opened else "; none is open"))
    entry = view.ruling(a, want, view.logged[want].get("kind"))  # the location's newest entry: its logged spelling and kind
    append(a.log, [entry])
    print(f"{a.resolution} {entry['file']}:{a.line}")
    return 0


def cmd_hotspots(a: argparse.Namespace) -> int:
    entries = _read(a.log)
    if a.files:
        wanted = {_norm(x.strip()) for arg in a.files for x in arg.split(",") if x.strip()}
        entries = [e for e in entries if _norm(e["file"]) in wanted]
    counts = Counter((_norm(e["file"]), e["line"]) for e in entries  # Counter
                     if e.get("kind") != "verified")
    import pt_review  # the resolutions the packet counts as closed; lazy
    newest = {}  # location -> its newest non-verified entry, as the packet and `finish` count open
    for e in entries:
        if e.get("kind") != "verified":
            newest[(_norm(e["file"]), e["line"])] = e
    entries = [e for e in entries  # one entry per location, none of the resolved
               if e.get("kind") == "verified"
               or (newest[(_norm(e["file"]), e["line"])] is e
                   and str(e.get("resolution", "")).lower() not in pt_review.RESOLVED)]

    def key(e: dict[str, Any]) -> tuple[int, int, int, str, object]:
        loc = (_norm(e["file"]), e["line"])
        verified = e.get("kind") == "verified"
        repeated = not verified and counts[loc] > 1
        unresolved = not verified and e.get("resolution") in (None, "open")
        low = e.get("confidence") == "low"
        return (0 if repeated else 1, 0 if unresolved else 1,
                0 if low else 1, loc[0], loc[1])

    entries.sort(key=key)
    for e in entries[:a.max]:
        print(json.dumps(e, ensure_ascii=False))
    return 0


def cmd_summary(a: argparse.Namespace) -> int:
    entries = _read(a.log)
    print(f"total: {len(entries)}")
    for name in ("kind", "resolution"):
        c = Counter(e.get(name, "-") for e in entries)
        print(f"{name}: " + ", ".join(f"{k}={v}" for k, v in sorted(c.items())))
    c = Counter(_norm(e["file"]) for e in entries)
    print("files: " + ", ".join(f"{k}={v}" for k, v in c.most_common(10)))  # most_common(10)
    return 0


def main(argv: list[str] | None = None) -> int:  # parser setup + command cost
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import autocommit
    import state
    argv = list(sys.argv[1:] if argv is None else argv)
    argv, plan = autocommit.split_plan(argv)  # --plan P is accepted and ignored (#336)
    if plan == "":  # --plan without a value
        print("usage: incident.py add|resolve|hotspots|summary ... [--plan P]", file=sys.stderr)
        return 2
    p = argparse.ArgumentParser(prog="incident.py", epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")
    log = state.incident_log()  # the session's run, else ./.superlite (#87)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("add")
    s.add_argument("--file", required=True)
    s.add_argument("--line", type=int, required=True)
    s.add_argument("--context", required=True)
    s.add_argument("--agent")
    s.add_argument("--kind", choices=KINDS)  # `--help` lists them (#85)
    s.add_argument("--resolution")
    s.add_argument("--confidence")
    s.add_argument("--log", default=log)
    s.set_defaults(fn=cmd_add)
    s = sub.add_parser("resolve", help="close the incident at FILE:LINE, or every open one of --kind K, with a ruling (#116, #416)")
    s.add_argument("--file")
    s.add_argument("--line", type=int)
    s.add_argument("--kind", help="close every open incident of this kind or logged by this tool (probe = probe_run, contract = pt_review); not with --file/--line")
    s.add_argument("--ruling", "--reason", dest="ruling", help="why it is closed; becomes the entry's context")
    s.add_argument("--resolution", default="resolved", help="fixed, resolved, closed, wontfix or accepted")
    s.add_argument("--agent")
    s.add_argument("--log", default=log)
    s.set_defaults(fn=cmd_resolve)
    s = sub.add_parser("hotspots")
    s.add_argument("--files", nargs="+", help="paths, separate or comma-separated")
    s.add_argument("--log", default=log)
    s.add_argument("--max", type=int, default=30)
    s.set_defaults(fn=cmd_hotspots)
    s = sub.add_parser("summary")
    s.add_argument("--log", default=log)
    s.set_defaults(fn=cmd_summary)
    a = p.parse_args(argv)
    code: int = a.fn(a)
    return code


if __name__ == "__main__":
    sys.exit(main())
