#!/usr/bin/env python3
"""`sl opinion`: second opinions from astra and sol, through T3 Codex threads in a `t3` thread, else `codex exec`.

  run --stage plan|review --plan P --input FILE --member astra,sol [--round N]
  reject --plan P --id ID --why TEXT
  cleanup --plan P [--wait]
"""

# Complexity notation:
# m = members, b = brief length, k = findings of one answer, f = files in the checkout, o = open records,
# r = rows of a thread list, s = bytes of one results file
from __future__ import annotations  # O(1)

import argparse  # O(1)
import json  # O(1)
import os  # O(1)
import shutil  # O(1)
import sys  # O(1)
from concurrent.futures import ThreadPoolExecutor  # O(1)
from pathlib import Path  # O(1)
from typing import TYPE_CHECKING, Any  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import autocommit  # noqa: E402 | O(1)
import opinion_cleanup  # noqa: E402 | O(1)
import opinion_codex  # noqa: E402 | O(1)
import opinion_git  # noqa: E402 | O(1)
import opinion_records  # noqa: E402 | O(1)
import opinion_results  # noqa: E402 | O(1)
import opinion_t3  # noqa: E402 | O(1)
import state  # noqa: E402 | O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Sequence  # O(1)

MEMBERS = opinion_results.MEMBERS  # astra and sol with their model ids | O(1)
TIMEOUT_S = 900.0  # one member's limit, both transports | O(1)
WAIT_LIMIT_S = 120.0  # cleanup --wait | O(1)
REFUSED = ("t3-child", "t3-unknown", "fleet-worker")  # only a lead asks | O(1)


class Usage(Exception):  # a refused call: exit 2 with the message on stderr | O(1)
    pass  # O(1)


def _member(name: str, stage: str, n: int, sd: Path, root: Path, run: str, brief: str, t3_brief: str, schema: Path) -> dict[str, Any]:  # O(b + k + f + r)
    """One member: {status, why, verdict, findings, nonce (its T3 record or None), out (stdout lines), err (stderr lines)}."""
    model = MEMBERS[name]  # O(1)
    out: list[str] = []  # O(1)
    err: list[str] = []  # O(1)
    worktree: str | None = None  # O(1)
    nonce: str | None = None  # O(1)
    answer: object = None  # O(1)
    why = ""  # O(1)
    fallback = "codex"  # the transport outside a `t3` thread | O(1)
    if state.harness_profile() == "t3":  # O(1)
        res = _via_t3(name, stage, sd, root, run, t3_brief, schema)  # O(b + f + r)
        out += res["lines"]  # O(1)
        nonce = res.get("nonce")  # O(1)
        if res["status"] == "fallback":  # O(1)
            err.append(f"opinion: {name} via codex exec ({res['why']})")  # O(1)
        elif res["status"] == "skipped":  # O(1)
            fallback, why = "", res["why"]  # O(1)
        else:  # O(1)
            fallback, answer, worktree = "", res["output"], res["worktree"]  # O(1)
    if fallback:  # O(1)
        dest = sd / "opinions" / f"out-{stage}-{n}-{name}.json"  # O(1)
        answer, why = opinion_codex.ask(model, brief, schema, dest, root, TIMEOUT_S)  # O(b + k)
    if not why:  # O(1)
        try:  # O(1)
            got = opinion_results.check_output(stage, answer)  # O(k)
        except ValueError as e:  # O(1)
            why = str(e)  # O(1)
        else:  # O(1)
            found = [{**f, "file": opinion_results.rel_file(f["file"], root, worktree)} for f in got["findings"]]  # O(k)
            return {"status": "ok", "why": "", "verdict": got["verdict"], "findings": found, "nonce": nonce, "out": out, "err": err}  # O(1)
    return {"status": "skipped", "why": why, "verdict": "", "findings": [], "nonce": nonce, "out": out, "err": err}  # O(1)


def _close(root: Path, sd: Path, nonce: str) -> None:  # a claimed record that never got a thread | O(1)
    try:  # a ref the snapshot wrote before a later step failed: no cleanup visits a failed record | O(1)
        opinion_git.delete_ref(root, opinion_git.OPINION_REF + nonce)  # O(1)
    except opinion_git.SnapshotError:  # O(1)
        pass  # O(1)
    opinion_records.move(sd, nonce, "starting", state="failed")  # O(1)


def _via_t3(name: str, stage: str, sd: Path, root: Path, run: str, brief: str, schema: Path) -> dict[str, Any]:  # O(b + f + r)
    """opinion_t3.ask's result, or a `fallback` one with the reason codex exec runs instead."""
    def fall(why: str) -> dict[str, Any]:  # O(1)
        return {"status": "fallback", "why": why, "output": None, "worktree": None, "lines": []}  # O(1)

    instance = opinion_t3.codex_instance()  # O(i)
    if not instance:  # O(1)
        return fall("no codex instance")  # O(1)
    project = opinion_t3.calling_project()  # O(1)
    if not project:  # O(1)
        return fall("no T3 project for this thread")  # O(1)
    if opinion_t3.fleet_owned(project):  # O(e)
        return fall(f"fleet-owned project {project}")  # O(1)
    rec = opinion_records.claim(sd, name, stage, {"root": str(root), "project": project, "run": run})  # O(o)
    if rec is None:  # O(1)
        return {"status": "skipped", "why": "previous thread not finished", "output": None, "worktree": None, "lines": []}  # O(1)
    nonce = rec["nonce"]  # O(1)
    try:  # O(1)
        opinion_records.update(sd, nonce, ref=opinion_git.OPINION_REF + nonce)  # stored first: a cleanup finds the ref | O(1)
        snap = opinion_git.snapshot(root, sd, nonce)  # O(f)
        checkpoints = opinion_git.checkpoint_refs(root, run)  # O(r)
    except opinion_git.SnapshotError as e:  # O(1)
        _close(root, sd, nonce)  # O(1)
        return {**fall(f"snapshot failed: {e}"), "nonce": nonce}  # O(1)
    rec = opinion_records.update(sd, nonce, ref=snap["ref"], sha=snap["sha"], tree=snap["tree"], head=snap["head"],  # O(1)
                                 checkpoints=checkpoints)  # O(1)
    res = opinion_t3.ask(sd, rec, brief, schema, instance, MEMBERS[name], TIMEOUT_S)  # O(b + r)
    if opinion_cleanup.pending_line(name, nonce) in res["lines"]:  # T3 may list the thread later: an empty list proves nothing | O(1)
        opinion_records.move(sd, nonce, "submitted", state="pending")  # a `starting` one never reached T3: cleanup closes it | O(1)
    return {**res, "nonce": nonce}  # O(1)


def _ran_round(sd: Path, rnd: int) -> Path | None:  # the results file of an earlier or still running review run for this round | O(f * s)
    d = sd / "opinions"  # O(1)
    for p in sorted(d.glob("review-*.round")):  # a running run has no results yet; a dead one's mark counts for nothing | O(f) iterations
        try:  # O(1)
            mark = json.loads(p.read_text(encoding="utf-8"))  # O(s)
            if mark["round"] == rnd and opinion_records.pid_alive(mark["pid"]):  # O(1)
                return p.with_suffix(".json")  # O(1)
        except (OSError, ValueError, KeyError, TypeError):  # O(1)
            continue  # O(1)
    for p in sorted(d.glob("review-*.json")):  # O(f) iterations
        try:  # O(1)
            if json.loads(p.read_text(encoding="utf-8")).get("round") == rnd:  # O(s)
                return p  # O(1)
        except (OSError, ValueError, AttributeError):  # O(1)
            continue  # O(1)
    return None  # O(1)


def _mark_round(results: Path, rnd: int) -> None:  # a run without a sol report still claims its round | O(s)
    data = json.loads(results.read_text(encoding="utf-8"))  # O(s)
    if data.get("round") != rnd:  # write_fr stored it already when sol answered | O(1)
        results.write_text(json.dumps({**data, "round": rnd}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")  # O(s)


def _inputs(stage: str, sd: Path, n: int, given: Path) -> tuple[list[Path], list[str]]:  # (brief inputs, stderr lines) | O(size of input)
    if stage == "plan":  # O(1)
        return [sd / "opinions" / f"plan-{n}.md"], []  # O(1)
    full = given.parent / "review-full.diff"  # the packet writes its diff next to --out | O(1)
    if full.is_file():  # O(1)
        return [given, full], []  # O(1)
    return [given], [f"opinion: no {full}; build the packet with --full-diff"]  # O(1)


def cmd_run(a: argparse.Namespace) -> int:  # O(m * (b + k + f + r) + o * (r + f))
    if a.stage == "review" and a.round is None:  # O(1)
        raise Usage("opinion: the review stage needs --round N")  # O(1)
    if a.stage == "plan" and a.round is not None:  # O(1)
        raise Usage("opinion: --round belongs to the review stage")  # O(1)
    names = [x.strip() for x in a.member.split(",") if x.strip()]  # O(m)
    bad = [x for x in names if x not in MEMBERS]  # O(m)
    if bad or not names:  # O(1)
        raise Usage(f"opinion: unknown member {', '.join(bad) or '(none)'}; members: {', '.join(MEMBERS)}")  # O(m)
    given = Path(a.input).resolve()  # O(1)
    if not given.is_file():  # O(1)
        raise Usage(f"opinion: no input file {given}")  # O(1)
    sd = state.resolve(a.plan).resolve()  # O(d)
    root = state.project(sd).resolve()  # a private run folder lies outside the repository it belongs to | O(d)
    with opinion_records.locked(sd):  # the round check, the number, its round mark and the input copy, in one hold | O(1)
        earlier = _ran_round(sd, a.round) if a.stage == "review" else None  # O(f * s)
        if earlier:  # O(1)
            raise Usage(f"opinion: review round {a.round} already ran ({earlier})")  # O(1)
        n = opinion_results.next_run(sd, a.stage)  # O(f)
        if a.stage == "review":  # O(1)
            mark = json.dumps({"round": a.round, "pid": os.getpid()})  # O(1)
            (sd / "opinions" / f"review-{n}.round").write_text(mark, encoding="utf-8")  # O(1)
        shutil.copyfile(given, sd / "opinions" / f"{a.stage}-{n}.md")  # O(size of input)
    _, lines = opinion_cleanup.cleanup(sd)  # earlier records first | O(o * (r + f))
    for line in lines:  # O(o) iterations
        print(line)  # O(1)
    inputs, notes = _inputs(a.stage, sd, n, given)  # O(1)
    for line in notes:  # O(1) iterations
        print(line, file=sys.stderr)  # O(1)
    schema = opinion_results.write_schema(sd, a.stage)  # O(1)
    brief = opinion_results.brief(a.stage, root, inputs)  # codex exec | O(b)
    t3_brief = opinion_results.brief(a.stage, None, inputs)  # O(b)
    run = autocommit.run_id(a.plan)  # O(1)
    with ThreadPoolExecutor(max_workers=len(names)) as pool:  # the members run in parallel | O(1)
        futures = {x: pool.submit(_member, x, a.stage, n, sd, root, run, brief, t3_brief, schema) for x in names}  # O(m)
        got = {x: f.result() for x, f in futures.items()}  # O(m * (b + k + f + r))
    own = {got[x]["nonce"] for x in names if got[x]["nonce"]}  # this run's records | O(m)
    _, lines = opinion_cleanup.cleanup(sd, only=own) if own else (0, [])  # guard and remove this run's threads | O(o * (r + f))
    unguarded = [x for x in opinion_records.open_records(sd) if x["nonce"] in own and not x.get("guarded")]  # may still write | O(o)
    for x in names:  # O(m) iterations
        for line in got[x]["err"]:  # O(1) iterations
            print(line, file=sys.stderr)  # O(1)
    for line in lines:  # O(o) iterations
        print(line)  # O(1)
    for x in names:  # O(m) iterations
        m = got[x]  # O(1)
        print(f"opinion: {x} {m['verdict']} findings={len(m['findings'])}" if m["status"] == "ok" else f"opinion: {x} skipped: {m['why']}")  # O(1)
    stops = [line for x in names for line in got[x]["out"]]  # O(m)
    stops += [opinion_cleanup.stop_line(x["thread"]) if x.get("thread") else opinion_cleanup.pending_line(x["member"], x["nonce"])  # O(o)
              for x in unguarded]  # O(o)
    for line in dict.fromkeys(stops):  # the t3-stop lines last, where the lead acts on them | O(m + o) iterations
        if line not in lines:  # O(o)
            print(line)  # O(1)
    members = {x: {k: got[x][k] for k in ("status", "why", "verdict", "findings")} for x in names}  # O(m * k)
    results = opinion_results.write_results(sd, a.stage, n, inputs[0], members)  # O(m * k + s)
    print(f"results: {results}")  # O(1)
    if a.stage == "review":  # O(1)
        report = opinion_results.write_fr(sd, a.round, n)  # O(k + s)
        _mark_round(results, a.round)  # O(s)
        sol = got.get("sol")  # O(1)
        why = f"sol skipped: {sol['why']}" if sol else "sol not asked"  # O(1)
        held = f"held until `sl opinion cleanup --plan {a.plan} --wait` exits 0: " if unguarded else ""  # route nothing before the guard | O(1)
        print(f"report: {held}{report}" if report else f"report: none ({why})")  # O(1)
    return 0  # O(1)


def cmd_reject(a: argparse.Namespace) -> int:  # O(k + s)
    sd = state.resolve(a.plan).resolve()  # O(d)
    try:  # O(1)
        opinion_results.reject(sd, a.id, a.why)  # O(k + s)
    except KeyError:  # O(1)
        raise Usage(f"opinion: no finding {a.id}") from None  # O(1)
    except ValueError as e:  # O(1)
        raise Usage(f"opinion: {e}") from None  # O(1)
    print(f"rejected {a.id}")  # O(1)
    return 0  # O(1)


def cmd_cleanup(a: argparse.Namespace) -> int:  # O(w * o * (r + f))
    sd = state.resolve(a.plan).resolve()  # O(d)
    code, lines = opinion_cleanup.cleanup(sd, wait=a.wait, limit_s=WAIT_LIMIT_S)  # O(w * o * (r + f))
    for line in lines:  # O(o) iterations
        print(line)  # O(1)
    return code  # O(1)


def build_parser() -> argparse.ArgumentParser:  # O(1)
    ap = argparse.ArgumentParser(prog="sl opinion", description="Second opinions from astra and sol.")  # O(1)
    sub = ap.add_subparsers(dest="cmd", required=True)  # O(1)
    r = sub.add_parser("run", help="ask the members")  # O(1)
    r.add_argument("--stage", required=True, choices=("plan", "review"))  # O(1)
    r.add_argument("--plan", required=True)  # O(1)
    r.add_argument("--input", required=True, help="the plan (plan stage) or the review packet (review stage)")  # O(1)
    r.add_argument("--member", required=True, help="comma-separated: astra, sol")  # O(1)
    r.add_argument("--round", type=int, help="review stage: the final review round")  # O(1)
    j = sub.add_parser("reject", help="move a finding to rejected, with the reason")  # O(1)
    j.add_argument("--plan", required=True)  # O(1)
    j.add_argument("--id", required=True)  # O(1)
    j.add_argument("--why", required=True)  # O(1)
    c = sub.add_parser("cleanup", help="close open records whose threads stopped")  # O(1)
    c.add_argument("--plan", required=True)  # O(1)
    c.add_argument("--wait", action="store_true", help=f"poll until every thread stopped, at most {int(WAIT_LIMIT_S)} s; exit 3 otherwise")  # O(1)
    return ap  # O(1)


def main(argv: Sequence[str] | None = None) -> int:  # O(dispatched command)
    profile = state.harness_profile()  # O(1)
    if profile in REFUSED:  # O(1)
        print(f"opinion: refused in {profile}: only a lead asks for opinions", file=sys.stderr)  # O(1)
        return 2  # O(1)
    a = build_parser().parse_args(argv)  # O(len argv)
    try:  # O(1)
        return {"run": cmd_run, "reject": cmd_reject, "cleanup": cmd_cleanup}[a.cmd](a)  # O(dispatched command)
    except Usage as e:  # O(1)
        print(str(e), file=sys.stderr)  # O(1)
        return 2  # O(1)


if __name__ == "__main__":  # O(1)
    sys.exit(main())  # O(1)
