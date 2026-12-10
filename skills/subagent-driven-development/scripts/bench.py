#!/usr/bin/env python3
"""`sl bench`: run, gate, collect, report, score and baseline record for the CORE-9 capability benchmark (design section 11)."""
from __future__ import annotations  # O(1)
from dataclasses import asdict  # O(1)
from pathlib import Path  # O(1)
from types import ModuleType  # O(1)
from typing import Any, NoReturn  # O(1)
import argparse  # O(1)
import importlib  # O(1)
import json  # O(1)
import os  # O(1)
import subprocess  # O(1)
import sys  # O(1)

HERE = Path(__file__).resolve().parent  # O(1)
sys.path.insert(0, str(HERE))  # O(1)
ROOT = HERE.parents[2]  # O(1) the checkout that holds this script


def _home() -> Path:  # O(1)
    return Path(os.environ.get("SUPERLITE_HOME") or Path.home() / ".superlite")  # O(1)


def _mod(name: str) -> ModuleType:  # O(import) modules load on first use
    return importlib.import_module(name)  # O(import)


class _Parser(argparse.ArgumentParser):  # O(1)
    def error(self, message: str) -> NoReturn:  # O(1) usage errors exit 2 without a traceback
        self.print_usage(sys.stderr)  # O(1)
        print(f"bench: {message}", file=sys.stderr)  # O(1)
        raise SystemExit(2)  # O(1)


def build_parser() -> argparse.ArgumentParser:  # O(1)
    ap = _Parser(prog="bench.py", epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call")  # O(1)
    ap.add_argument("--plan", help="accepted and ignored")  # O(1)
    sub = ap.add_subparsers(dest="cmd", required=True, parser_class=_Parser)  # O(1)

    def leaf(parent: "argparse._SubParsersAction[_Parser]", name: str, help_: str) -> _Parser:  # O(1)
        p = parent.add_parser(name, help=help_)  # O(1)
        p.add_argument("--plan", help="accepted and ignored")  # O(1)
        return p  # O(1)

    r = leaf(sub, "run", "run trials of a tier or one task and append them to the ledger")  # O(1)
    g = r.add_mutually_exclusive_group(required=True)  # O(1)
    g.add_argument("--tier", choices=["light", "release"])  # O(1)
    g.add_argument("--task")  # O(1)
    r.add_argument("--reps", type=int, help="repeats per task (default 1, or 3 for the release tier)")  # O(1)
    r.add_argument("--resume", action="store_true", help="continue the latest incomplete matching run")  # O(1)
    gt = leaf(sub, "gate", "apply alarms A1 to A3 and the guard to one run")  # O(1)
    gt.add_argument("--run", required=True)  # O(1)
    gt.add_argument("--accept", action="store_true")  # O(1)
    c = leaf(sub, "collect", "run tree and totals of a real run folder")  # O(1)
    c.add_argument("--run", required=True, metavar="DIR")  # O(1)
    rp = leaf(sub, "report", "per task outcome and metric medians from the ledger")  # O(1)
    rp.add_argument("--last", type=int, default=5)  # O(1)
    s = leaf(sub, "score", "flat JSON for an optimisation session")  # O(1)
    s.add_argument("--task", required=True)  # O(1)
    s.add_argument("--reps", type=int, default=1)  # O(1)
    b = leaf(sub, "baseline", "baseline commands")  # O(1)
    bsub = b.add_subparsers(dest="action", required=True, parser_class=_Parser)  # O(1)
    rec = leaf(bsub, "record", "write the baseline from a run or the static sizes")  # O(1)
    bg = rec.add_mutually_exclusive_group(required=True)  # O(1)
    bg.add_argument("--run")  # O(1)
    bg.add_argument("--static", action="store_true")  # O(1)
    return ap  # O(1)


def _git(*args: str) -> str:  # O(git) stdout of git in the checkout
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}  # O(env)
    return subprocess.run(["git", *args], cwd=ROOT, env=env, capture_output=True, text=True, check=True).stdout  # O(git)


def _int(value: object) -> int:  # O(1) a module result as an exit code
    return value if isinstance(value, int) and not isinstance(value, bool) else 0  # O(1)


def _run(a: argparse.Namespace) -> int:  # O(trials)
    reps = a.reps if a.reps is not None else (3 if a.tier == "release" else 1)  # O(1)
    if reps < 1:  # O(1)
        print("bench: --reps must be at least 1", file=sys.stderr)  # O(1)
        return 2  # O(1)
    request: dict[str, Any] = {"tier": a.tier, "reps": reps} if a.tier else {"task": a.task, "reps": reps}  # O(1)
    shown: list[str] = []  # O(1)

    def start(run_id: str) -> None:  # O(1)
        shown.append(run_id)  # O(1)
        print(run_id, flush=True)  # O(1)

    code, run_id = _mod("bench_run").run(request, _home(), ROOT, a.resume, on_start=start)  # O(trials)
    if run_id:  # O(1)
        if not shown:  # O(1)
            print(run_id)  # O(1)
        print(f"run_id={run_id}")  # O(1)
    return int(code)  # O(1)


def _collect(a: argparse.Namespace) -> int:  # O(L)
    folder = Path(a.run)  # O(1)
    if not folder.is_dir():  # O(1)
        print(f"bench: {a.run} is not a folder", file=sys.stderr)  # O(1)
        return 2  # O(1)
    nodes, session, totals = _mod("bench_collect").collect_nodes(None, [folder])  # O(L)
    data = {"nodes": [n.to_dict() for n in nodes], "session": None if session is None else session.to_dict(), "totals": asdict(totals)}  # O(n)
    print(json.dumps(data, sort_keys=True, indent=None if not sys.stdout.isatty() else 2))  # O(n)
    return 0  # O(1)


def main(argv: list[str]) -> int:  # O(command)
    try:  # O(1)
        a = build_parser().parse_args(argv)  # O(1)
    except SystemExit as e:  # O(1)
        return 0 if e.code == 0 else 2  # O(1)
    if a.cmd == "run":  # O(1)
        return _run(a)  # O(trials)
    if a.cmd == "collect":  # O(1)
        return _collect(a)  # O(L)
    if a.cmd == "report":  # O(1)
        print(json.dumps(_mod("bench_report").report(_home(), a.last), sort_keys=True))  # O(t * n)
        return 0  # O(1)
    if a.cmd == "score":  # O(1)
        return _int(_mod("bench_score").score(a.task, a.reps, _home(), ROOT))  # O(score)
    try:  # O(1)
        head = _git("rev-parse", "HEAD").strip()  # O(git)
    except (subprocess.CalledProcessError, OSError):  # O(1)
        print(f"bench: {ROOT} is not a git checkout", file=sys.stderr)  # O(1)
        return 3  # O(1)
    if a.cmd == "gate":  # O(1)
        clean = _git("status", "--porcelain").strip() == ""  # O(git)
        return _int(_mod("bench_gate").gate(a.run, _home(), ROOT, head, clean, a.accept))  # O(gate)
    return _int(_mod("bench_baseline").record(None if a.static else a.run, _home(), ROOT, head))  # O(baseline)


if __name__ == "__main__":  # O(1)
    sys.exit(main(sys.argv[1:]))  # O(1)
