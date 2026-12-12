#!/usr/bin/env python3
"""`sl opinion`: second opinions from astra and sol, each as a step of the `member-call` T3 workflow in a `t3` thread, else `codex exec`.

  run --stage plan|review --plan P --input FILE --member astra,sol [--round N]
  reject --plan P --id ID --why TEXT
  cleanup --plan P [--wait]
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Any

from superlite.gitops import autocommit  # noqa: E402
from superlite.fleet import member_call  # noqa: E402
from superlite.fleet import opinion_cleanup  # noqa: E402
from superlite.opinion import codex as opinion_codex  # noqa: E402
from superlite.opinion import git as opinion_git  # noqa: E402
from superlite.opinion import records as opinion_records  # noqa: E402
from superlite.opinion import results as opinion_results  # noqa: E402
from superlite.core import state  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Sequence

MEMBERS = opinion_results.MEMBERS  # astra and sol with their model ids
TIMEOUT_S = 900.0  # one member's limit, both transports
WAIT_LIMIT_S = 120.0  # cleanup --wait
REFUSED = ("t3-child", "t3-unknown", "fleet-worker")  # only a lead asks


class Usage(Exception):  # a refused call: exit 2 with the message on stderr
    pass


def _space(sd: Path) -> member_call.Space:  # the opinion callers' space: its records, its snapshot refs, its run titles
    return member_call.Space(sd / "opinions", opinion_git.OPINION_REF, "sl opinion", exclude=sd)


def _member(name: str, stage: str, n: int, sd: Path, root: Path, run: str, brief: str, t3_brief: str, schema: Path) -> dict[str, Any]:
    """One member: {status, why, verdict, findings, nonce (its T3 record or None), out (stdout lines), err (stderr lines)}."""
    model = MEMBERS[name]
    out: list[str] = []
    err: list[str] = []
    worktree: str | None = None
    nonce: str | None = None
    answer: object = None
    why = ""
    fallback = "codex"  # the transport outside a `t3` thread
    if state.harness_profile() == "t3":
        res = _via_t3(name, stage, sd, root, run, t3_brief, schema)
        out += res["lines"]
        nonce = res.get("nonce")
        if res["status"] == "fallback":
            err.append(f"opinion: {name} via codex exec ({res['why']})")
        elif res["status"] == "skipped":
            fallback, why = "", res["why"]
        else:
            fallback, answer, worktree = "", res["output"], res["worktree"]
    if fallback:
        dest = sd / "opinions" / f"out-{stage}-{n}-{name}.json"
        answer, why = opinion_codex.ask(model, brief, schema, dest, root, TIMEOUT_S)
    if not why:
        try:
            got = opinion_results.check_output(stage, answer)
        except ValueError as e:
            why = str(e)
        else:
            found = [{**f, "file": opinion_results.rel_file(f["file"], root, worktree)} for f in got["findings"]]
            return {"status": "ok", "why": "", "verdict": got["verdict"], "findings": found, "nonce": nonce, "out": out, "err": err}
    return {"status": "skipped", "why": why, "verdict": "", "findings": [], "nonce": nonce, "out": out, "err": err}


def _via_t3(name: str, stage: str, sd: Path, root: Path, run: str, brief: str, schema: Path) -> dict[str, Any]:
    """member_call.start's result on the opinion space: ok, skipped, or `fallback` with the reason codex exec runs instead."""
    return member_call.start(_space(sd), name, MEMBERS[name], brief, schema, root, stage=stage, run=run, timeout=TIMEOUT_S)


def _ran_round(sd: Path, rnd: int) -> Path | None:  # the results file of an earlier or still running review run for this round
    d = sd / "opinions"
    for p in sorted(d.glob("review-*.round")):  # a running run has no results yet; a dead one's mark counts for nothing
        try:
            mark = json.loads(p.read_text(encoding="utf-8"))
            if mark["round"] == rnd and opinion_records.pid_alive(mark["pid"]):
                return p.with_suffix(".json")
        except (OSError, ValueError, KeyError, TypeError):
            continue
    for p in sorted(d.glob("review-*.json")):
        try:
            if json.loads(p.read_text(encoding="utf-8")).get("round") == rnd:
                return p
        except (OSError, ValueError, AttributeError):
            continue
    return None


def _mark_round(results: Path, rnd: int) -> None:  # a run without a sol report still claims its round
    data = json.loads(results.read_text(encoding="utf-8"))
    if data.get("round") != rnd:  # write_fr stored it already when sol answered
        results.write_text(json.dumps({**data, "round": rnd}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def _inputs(stage: str, sd: Path, n: int, given: Path) -> tuple[list[Path], list[str]]:  # (brief inputs, stderr lines)
    if stage == "plan":
        return [sd / "opinions" / f"plan-{n}.md"], []
    full = given.parent / "review-full.diff"  # the packet writes its diff next to --out
    if full.is_file():
        return [given, full], []
    return [given], [f"opinion: no {full}; build the packet with --full-diff"]


def cmd_run(a: argparse.Namespace) -> int:
    if a.stage == "review" and a.round is None:
        raise Usage("opinion: the review stage needs --round N")
    if a.stage == "plan" and a.round is not None:
        raise Usage("opinion: --round belongs to the review stage")
    names = [x.strip() for x in a.member.split(",") if x.strip()]
    bad = [x for x in names if x not in MEMBERS]
    if bad or not names:
        raise Usage(f"opinion: unknown member {', '.join(bad) or '(none)'}; members: {', '.join(MEMBERS)}")
    given = Path(a.input).resolve()
    if not given.is_file():
        raise Usage(f"opinion: no input file {given}")
    sd = state.resolve(a.plan).resolve()
    root = state.project(sd).resolve()  # a private run folder lies outside the repository it belongs to
    with opinion_records.locked(sd):  # the round check, the number, its round mark and the input copy, in one hold
        earlier = _ran_round(sd, a.round) if a.stage == "review" else None
        if earlier:
            raise Usage(f"opinion: review round {a.round} already ran ({earlier})")
        n = opinion_results.next_run(sd, a.stage)
        if a.stage == "review":
            mark = json.dumps({"round": a.round, "pid": os.getpid()})
            (sd / "opinions" / f"review-{n}.round").write_text(mark, encoding="utf-8")
        shutil.copyfile(given, sd / "opinions" / f"{a.stage}-{n}.md")
    _, lines = opinion_cleanup.cleanup(sd)  # earlier records first
    for line in lines:
        print(line)
    head = opinion_git.head(root) if a.stage == "review" else ""  # before the members start: the commit they see (#1970)
    inputs, notes = _inputs(a.stage, sd, n, given)
    for line in notes:
        print(line, file=sys.stderr)
    schema = opinion_results.write_schema(sd, a.stage)
    brief = opinion_results.brief(a.stage, root, inputs)  # codex exec
    t3_brief = opinion_results.brief(a.stage, None, inputs)
    run = autocommit.run_id(a.plan)
    with ThreadPoolExecutor(max_workers=len(names)) as pool:  # the members run in parallel
        futures = {x: pool.submit(_member, x, a.stage, n, sd, root, run, brief, t3_brief, schema) for x in names}
        got = {x: f.result() for x, f in futures.items()}
    own = {got[x]["nonce"] for x in names if got[x]["nonce"]}  # this run's records
    _, lines = opinion_cleanup.cleanup(sd, only=own) if own else (0, [])  # guard and remove this run's threads
    unguarded = [x for x in opinion_records.open_records(sd) if x["nonce"] in own and not x.get("guarded")]  # may still write
    for x in names:
        for line in got[x]["err"]:
            print(line, file=sys.stderr)
    for line in lines:
        print(line)
    for x in names:
        m = got[x]
        print(f"opinion: {x} {m['verdict']} findings={len(m['findings'])}" if m["status"] == "ok" else f"opinion: {x} skipped: {m['why']}")
    stops = [line for x in names for line in got[x]["out"]]
    stops += [opinion_cleanup.stop_line(x["thread"]) if x.get("thread") else opinion_cleanup.pending_line(x["member"], x["nonce"])
              for x in unguarded]
    for line in dict.fromkeys(stops):  # the t3-stop lines last, where the lead acts on them
        if line not in lines:
            print(line)
    members = {x: {k: got[x][k] for k in ("status", "why", "verdict", "findings")} for x in names}
    results = opinion_results.write_results(sd, a.stage, n, inputs[0], members, head)
    print(f"results: {results}")
    if a.stage == "review":
        report = opinion_results.write_fr(sd, a.round, n)
        _mark_round(results, a.round)
        sol = got.get("sol")
        why = f"sol skipped: {sol['why']}" if sol else "sol not asked"
        held = f"held until `sl opinion cleanup --plan {a.plan} --wait` exits 0: " if unguarded else ""  # route nothing before the guard
        print(f"report: {held}{report}" if report else f"report: none ({why})")
    return 0


def cmd_reject(a: argparse.Namespace) -> int:
    sd = state.resolve(a.plan).resolve()
    try:
        opinion_results.reject(sd, a.id, a.why)
    except KeyError:
        raise Usage(f"opinion: no finding {a.id}") from None
    except ValueError as e:
        raise Usage(f"opinion: {e}") from None
    print(f"rejected {a.id}")
    return 0


def cmd_cleanup(a: argparse.Namespace) -> int:
    sd = state.resolve(a.plan).resolve()
    code, lines = member_call.close(_space(sd), wait=a.wait, limit_s=WAIT_LIMIT_S)
    for line in lines:
        print(line)
    return code


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="sl opinion", description="Second opinions from astra and sol.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="ask the members")
    r.add_argument("--stage", required=True, choices=("plan", "review"))
    r.add_argument("--plan", required=True)
    r.add_argument("--input", required=True, help="the plan (plan stage) or the review packet (review stage)")
    r.add_argument("--member", required=True, help="comma-separated: astra, sol")
    r.add_argument("--round", type=int, help="review stage: the final review round")
    j = sub.add_parser("reject", help="move a finding to rejected, with the reason")
    j.add_argument("--plan", required=True)
    j.add_argument("--id", required=True)
    j.add_argument("--why", required=True)
    c = sub.add_parser("cleanup", help="close open records whose threads stopped")
    c.add_argument("--plan", required=True)
    c.add_argument("--wait", action="store_true", help=f"poll until every thread stopped, at most {int(WAIT_LIMIT_S)} s; exit 3 otherwise")
    return ap


def main(argv: Sequence[str] | None = None) -> int:
    profile = state.harness_profile()
    if profile in REFUSED:
        print(f"opinion: refused in {profile}: only a lead asks for opinions", file=sys.stderr)
        return 2
    a = build_parser().parse_args(argv)
    try:
        return {"run": cmd_run, "reject": cmd_reject, "cleanup": cmd_cleanup}[a.cmd](a)
    except Usage as e:
        print(str(e), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
