#!/usr/bin/env python3
"""`sl bench`: run, gate, collect, report, score and baseline record for the CORE-9 capability benchmark (design section 11)."""
from __future__ import annotations
from dataclasses import asdict
from pathlib import Path
from types import ModuleType
from typing import Any, NoReturn
import argparse
import importlib
import json
import os
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
ROOT = HERE.parents[2]  # the checkout that holds this script


def _home() -> Path:
    return Path(os.environ.get("SUPERLITE_HOME") or Path.home() / ".superlite")


def _mod(name: str) -> ModuleType:  # modules load on first use
    return importlib.import_module(name)


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:  # usage errors exit 2 without a traceback
        self.print_usage(sys.stderr)
        print(f"bench: {message}", file=sys.stderr)
        raise SystemExit(2)


def build_parser() -> argparse.ArgumentParser:
    ap = _Parser(prog="bench.py", epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call")
    ap.add_argument("--plan", help="accepted and ignored")
    sub = ap.add_subparsers(dest="cmd", required=True, parser_class=_Parser)

    def leaf(parent: "argparse._SubParsersAction[_Parser]", name: str, help_: str) -> _Parser:
        p = parent.add_parser(name, help=help_)
        p.add_argument("--plan", help="accepted and ignored")
        return p

    r = leaf(sub, "run", "run trials of a tier or one task and append them to the ledger")
    g = r.add_mutually_exclusive_group(required=True)
    g.add_argument("--tier", choices=["light", "release"])
    g.add_argument("--task")
    r.add_argument("--reps", type=int, help="repeats per task (default 1, or 3 for the release tier)")
    r.add_argument("--resume", action="store_true", help="continue the latest incomplete matching run")
    gt = leaf(sub, "gate", "apply alarms A1 to A3 and the guard to one run")
    gt.add_argument("--run", required=True)
    gt.add_argument("--accept", action="store_true")
    c = leaf(sub, "collect", "run tree and totals of a real run folder")
    c.add_argument("--run", required=True, metavar="DIR")
    rp = leaf(sub, "report", "per task outcome and metric medians from the ledger")
    rp.add_argument("--last", type=int, default=5)
    s = leaf(sub, "score", "flat JSON for an optimisation session")
    s.add_argument("--task", required=True)
    s.add_argument("--reps", type=int, default=1)
    b = leaf(sub, "baseline", "baseline commands")
    bsub = b.add_subparsers(dest="action", required=True, parser_class=_Parser)
    rec = leaf(bsub, "record", "write the baseline from a run or the static sizes")
    bg = rec.add_mutually_exclusive_group(required=True)
    bg.add_argument("--run")
    bg.add_argument("--static", action="store_true")
    return ap


def _git(*args: str) -> str:  # stdout of git in the checkout
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", *args], cwd=ROOT, env=env, capture_output=True, text=True, check=True).stdout


def _int(value: object) -> int:  # a module result as an exit code
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _run(a: argparse.Namespace) -> int:
    reps = a.reps if a.reps is not None else (3 if a.tier == "release" else 1)
    if reps < 1:
        print("bench: --reps must be at least 1", file=sys.stderr)
        return 2
    request: dict[str, Any] = {"tier": a.tier, "reps": reps} if a.tier else {"task": a.task, "reps": reps}
    shown: list[str] = []

    def start(run_id: str) -> None:
        shown.append(run_id)
        print(run_id, flush=True)

    code, run_id = _mod("bench_run").run(request, _home(), ROOT, a.resume, on_start=start)
    if run_id:
        if not shown:
            print(run_id)
        print(f"run_id={run_id}")
    return int(code)


def _collect(a: argparse.Namespace) -> int:
    folder = Path(a.run)
    if not folder.is_dir():
        print(f"bench: {a.run} is not a folder", file=sys.stderr)
        return 2
    nodes, session, totals = _mod("bench_collect").collect_nodes(None, [folder])
    data = {"nodes": [n.to_dict() for n in nodes], "session": None if session is None else session.to_dict(), "totals": asdict(totals)}
    print(json.dumps(data, sort_keys=True, indent=None if not sys.stdout.isatty() else 2))
    return 0


def main(argv: list[str]) -> int:
    try:
        a = build_parser().parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    if a.cmd == "run":
        return _run(a)
    if a.cmd == "collect":
        return _collect(a)
    if a.cmd == "report":
        print(json.dumps(_mod("bench_report").report(_home(), a.last), sort_keys=True))
        return 0
    if a.cmd == "score":
        return _int(_mod("bench_score").score(a.task, a.reps, _home(), ROOT))
    try:
        head = _git("rev-parse", "HEAD").strip()
    except (subprocess.CalledProcessError, OSError):
        print(f"bench: {ROOT} is not a git checkout", file=sys.stderr)
        return 3
    if a.cmd == "gate":
        clean = _git("status", "--porcelain").strip() == ""
        return _int(_mod("bench_gate").gate(a.run, _home(), ROOT, head, clean, a.accept))
    return _int(_mod("bench_baseline").record(None if a.static else a.run, _home(), ROOT, head))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
