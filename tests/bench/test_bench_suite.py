"""The capability benchmark (tools/bench, sl bench), its task checks, the guard replay and the bench/ measurement tools."""

import inspect
import itertools
import json
import os
import shutil
import stat
import subprocess
import sys
import time
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from bench import reviewer_eval as re_, routing_evidence as re__routing
from bench.guard_replay import eval as guard_eval, extract
from bench.guard_replay.eval import freeze
from bench.guard_replay.extract import corpus, decode, replay
from bench.mechanical_ab import harness
from tools.bench import (
    bench, bench_baseline as bb, bench_events, bench_gate as bg, bench_offline, bench_process,
    bench_record as br, bench_rollup as rb, bench_run, bench_stream as bs, bench_trial, bench_usage as bu,
)
from tools.bench.bench_baseline import Repeat
from tools.bench.bench_record import Checkpoint, NodeRecord, RunManifest, TrialRecord, Usage, score_trial
from tools.bench.bench_static import context_bytes
from tools.golden import golden_seal
from _fixtures import HOST_VARS

@pytest.fixture(autouse=True)
def _isolated_superlite_home(tmp_path, monkeypatch):
    for var in HOST_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "_sl_home"))


# --- record --------------------------------------------------------------------------------------------------------

STAMP = {"plugin": "1.9.9+abc1234", "dirty": False, "models": {"root": "opus"}, "claude_code": "2.1.0",
         "backend": "in-process", "turn_limit": 40, "time_limit_s": 1800}


def _cp(id_: str, passed: bool, possible: float = 1, required: bool = False, earned: float | None = None) -> br.Checkpoint:
    return br.Checkpoint(id_, passed, (possible if passed else 0) if earned is None else earned, possible, required)


def _node(**kw) -> br.NodeRecord:
    base = dict(id="s1", parent=None, depth=0, role="root", launch="headless", model="opus")
    base.update(kw)
    return br.NodeRecord(**base)


def _trial(**kw) -> br.TrialRecord:
    cps = [_cp("R1", True, required=True), _cp("R2", False)]
    score, status = br.score_trial(cps, None)
    base = dict(run_id="r1", attempt=1, task="route-build", task_version=1, capability=1, tier="light", repeat=1,
                stamp=dict(STAMP), checkpoints=cps, score=score, status=status, invalid_reason=None,
                nodes=[_node(usage=br.Usage(1, 2, 3, 4, 5, 2))], session=None, collect_s=0.4)
    base.update(kw)
    return br.TrialRecord(**base)


def test_examples():
    assert br.score_trial([br.Checkpoint("R1", True, 1, 1, True)], None) == (1.0, "success")
    assert br.score_trial([br.Checkpoint("R1", False, 0, 1, True), br.Checkpoint("R2", True, 1, 1, False)], None) == (0.5, "failure")
    assert br.score_trial([], "account limit") == (None, "invalid")


def test_status_table():
    expect = {}
    for (ra, rb) in itertools.product([False, True], repeat=2):
        for (pa, pb) in itertools.product([False, True], repeat=2):
            if pa and pb:
                want = "success"
            elif (ra and not pa) or (rb and not pb) or not (pa or pb):
                want = "failure"
            else:
                want = "partial"
            expect[(ra, rb, pa, pb)] = want
            got = br.score_trial([_cp("A", pa, required=ra), _cp("B", pb, required=rb)], None)[1]
            assert got == want, (ra, rb, pa, pb)
    assert len(expect) == 16 and set(expect.values()) == {"success", "failure", "partial"}


def test_invalid_wins():
    assert br.score_trial([_cp("A", True)], "spawn") == (None, "invalid")


def test_weight_zero_ignored():
    cps = [_cp("A", True), _cp("Q4", False, possible=0, required=True)]
    assert br.score_trial(cps, None) == (1.0, "success")
    assert br.score_trial([_cp("A", False), _cp("Q4", True, possible=0)], None) == (0.0, "failure")


def test_roundtrip():
    rec = _trial(nodes=[_node(usage=br.Usage(1, 2, 3, 4, 5, 2), api_calls=3, retry_of="x", retry_kind="rework",
                              redundant_calls=["tu1"], stalls=["tu2"], status="done", sent=1, stopped=9),
                        _node(id="tu1", parent="s1", depth=1, role="researcher", launch="agent")])
    text = rec.to_json()
    assert "\n" not in text
    data = json.loads(text)
    assert data["schema"] == 1 and data["outcome"]["status"] == "partial"
    assert br.TrialRecord.from_json(text) == rec
    assert br.TrialRecord.from_json(text).to_json() == text


def test_null_kept():
    rec = _trial(nodes=[_node(usage=br.Usage(1, 0, 0, None, 5, None))])
    data = json.loads(rec.to_json())
    assert data["nodes"][0]["usage"]["cache_read"] is None and data["nodes"][0]["usage"]["reasoning"] is None
    assert br.TrialRecord.from_json(rec.to_json()).nodes[0].usage.cache_read is None


# --- rollup --------------------------------------------------------------------------------------------------------

NONE5 = dict(fresh_input=None, cache_write_5m=None, cache_write_1h=None, cache_read=None, output=None)
W = {"models": {"opus": {"fresh_input": 1.0, "cache_write_5m": 1.25, "cache_write_1h": 2.0, "cache_read": 0.1,
                         "output": 5.0}}}


def _u(**kw) -> Usage:
    base = dict(fresh_input=0, cache_write_5m=0, cache_write_1h=0, cache_read=0, output=0)
    base.update(kw)
    return Usage(**base)


def _node_rollup(id_: str = "root", parent: str | None = None, depth: int = 0, launch: str = "headless", **kw) -> NodeRecord:
    base = dict(id=id_, parent=parent, depth=depth, role="root" if depth == 0 else "worker", launch=launch,
                model="opus")
    base.update(kw)
    return NodeRecord(**base)


def test_contract_example():
    t = rb.rollup([_node_rollup(usage=_u(fresh_input=100)), _node_rollup("c", "root", 1, "agent", usage=_u(fresh_input=50))], {})
    assert t.usage.fresh_input == 150
    assert (t.agents, t.depth, t.accounting_gap, t.unknown_nodes) == (1, 1, None, 0)


def test_parent_holds_own_usage_only():
    nodes = [_node_rollup(usage=_u(output=100)), _node_rollup("a", "root", 1, "agent", usage=_u(output=20)),
             _node_rollup("b", "a", 2, "agent", usage=_u(output=3))]
    t = rb.rollup(nodes, W)
    assert t.usage.output == 123
    assert (t.agents, t.depth) == (2, 2)


def test_unknown_stays_unknown():
    nodes = [_node_rollup(usage=_u(fresh_input=10, output=7)), _node_rollup("a", "root", 1, "fleet", usage=Usage(**NONE5)),
             _node_rollup("b", "root", 1, "agent", usage=_u(fresh_input=5, output=1))]
    t = rb.rollup(nodes, W)
    assert t.unknown_nodes == 1
    assert (t.usage.fresh_input, t.usage.output) == (15, 8)
    assert t.weighted_tokens is None


def test_partial_unknown_node():
    nodes = [_node_rollup(usage=_u(fresh_input=100, cache_read=50, output=10)),
             _node_rollup("a", "root", 1, "agent", usage=_u(fresh_input=20, cache_read=5, output=None))]
    session = _u(fresh_input=120, cache_read=55, output=999)
    t = rb.rollup(nodes, W, session)
    assert t.unknown_nodes == 1
    assert (t.usage.fresh_input, t.usage.cache_read) == (120, 55)
    assert t.usage.output == 10
    assert t.weighted_tokens is None
    assert t.accounting_gap == 0.0


def test_gap_over_tolerance_nulls_tokens():
    nodes = [_node_rollup(usage=_u(fresh_input=97, output=10)), _node_rollup("a", "root", 1, "agent", usage=_u(output=0)),
             _node_rollup("b", "root", 1, "fleet", usage=_u(output=4))]
    t = rb.rollup(nodes, W, _u(fresh_input=100, output=10))
    assert abs(t.accounting_gap - 0.03) < 1e-9
    assert t.usage == Usage(None, None, None, None, None, None)
    assert (t.sent_once, t.reprocessed, t.weighted_tokens) == (None, None, None)
    assert t.unknown_nodes == 3


def test_weighted_tokens():
    nodes = [_node_rollup(usage=_u(fresh_input=10, cache_write_5m=4, cache_write_1h=1, cache_read=100, output=2))]
    assert rb.rollup(nodes, W).weighted_tokens == 10 + 5 + 2 + 10 + 10


def test_retries_per_kind():
    nodes = [_node_rollup(), _node_rollup("a", "root", 1, "fleet"), _node_rollup("b", "root", 1, "fleet", retry_of="a", retry_kind="rework"),
             _node_rollup("c", "root", 1, "fleet", retry_of="b", retry_kind="rework"),
             _node_rollup("d", "root", 1, "fleet", retry_of="c", retry_kind="escalate"),
             _node_rollup("e", "root", 1, "fleet", retry_kind="rework")]
    assert rb.rollup(nodes, W).retries == {"rework": 2, "escalate": 1}


def test_cost_per_success_skips_invalid():
    assert rb.cost_per_success([10, None, 20], ["success", "invalid", "success"]) == 15.0


# --- usage ---------------------------------------------------------------------------------------------------------

FIX = Path(__file__).resolve().parent / "fixtures"


def _ev(mid: str, usage: dict, type_: str = "assistant", **extra) -> str:
    return json.dumps({"type": type_, "message": {"id": mid, "usage": usage}, **extra})


def _res(sid: str, model_usage: dict, usage: dict | None = None) -> str:
    return json.dumps({"type": "result", "session_id": sid, "usage": usage or {}, "modelUsage": model_usage})


FULL = {"input_tokens": 1, "cache_read_input_tokens": 4, "output_tokens": 5,
        "cache_creation": {"ephemeral_5m_input_tokens": 2, "ephemeral_1h_input_tokens": 3}}


def test_largest_snapshot_wins():
    text = "\n".join([_ev("m1", {**FULL, "output_tokens": 3}), _ev("m1", {**FULL, "output_tokens": 410})])
    got = bu.parse_usage_lines(text)
    assert got == {"m1": Usage(fresh_input=1, cache_write_5m=2, cache_write_1h=3, cache_read=4, output=410, reasoning=None)}


def test_bucket_mapping():
    usage = {"input_tokens": 11, "cache_creation_input_tokens": 99, "cache_read_input_tokens": 44, "output_tokens": 55,
             "cache_creation": {"ephemeral_5m_input_tokens": 22, "ephemeral_1h_input_tokens": 33},
             "output_tokens_details": {"thinking_tokens": 6}}
    got = bu.parse_usage_lines(_ev("m1", usage))["m1"]
    assert got == Usage(fresh_input=11, cache_write_5m=22, cache_write_1h=33, cache_read=44, output=55, reasoning=6)


def test_duplicate_id_counts_once():
    got = bu.parse_usage_lines((FIX / "usage_dup.trim.jsonl").read_text(encoding="utf-8"))
    assert set(got) == {"m1", "m2"}
    assert got["m1"] == Usage(fresh_input=2, cache_write_5m=0, cache_write_1h=900, cache_read=14000, output=258, reasoning=40)
    assert got["m2"] == Usage(fresh_input=3, cache_write_5m=0, cache_write_1h=120, cache_read=14900, output=392, reasoning=0)
    assert sum(u.output or 0 for u in got.values()) == 650


def test_missing_is_null():
    got = bu.parse_usage_lines(_ev("m1", {"input_tokens": 1, "output_tokens": 2}))["m1"]
    assert got.cache_read is None
    assert got.reasoning is None
    assert (got.cache_write_5m, got.cache_write_1h) == (None, None)
    zero = bu.parse_usage_lines(_ev("m1", {"input_tokens": 1, "output_tokens": 2, "cache_read_input_tokens": 0}))["m1"]
    assert zero.cache_read == 0


def test_totals_from_model_usage():
    text = _res("s1", {"claude-opus-5-5": {"outputTokens": 1601}, "claude-haiku-5-5": {"outputTokens": 9}},
                usage={"output_tokens": 1244})
    got = bu.session_totals(text)
    assert got is not None
    assert got.output == 1610


def test_deeply_nested_line_is_skipped():
    deep = "[" * 100000 + "]" * 100000
    text = "\n".join([deep, _ev("m1", FULL), _res("s1", {"opus": {"outputTokens": 7}}), deep])
    assert set(bu.parse_usage_lines(text)) == {"m1"}
    got = bu.session_totals(text)
    assert got is not None
    assert got.output == 7


# --- stream --------------------------------------------------------------------------------------------------------

FIX_stream = Path(__file__).resolve().parent / "fixtures" / "stream_nested.trim.jsonl"
NESTED = FIX_stream.read_text()
USAGE = {"input_tokens": 2, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 10,
         "cache_creation": {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": 10}, "output_tokens": 16}


def _t(sec: int) -> str:
    return f"2026-12-01T10:{sec // 60:02d}:{sec % 60:02d}Z"


def _use(sec: int, mid: str, tid: str, name: str, inp: dict) -> str:
    block = {"type": "tool_use", "id": tid, "name": name, "input": inp}
    return json.dumps({"type": "assistant", "timestamp": _t(sec), "parent_tool_use_id": None,
                       "message": {"id": mid, "content": [block], "usage": USAGE}})


def _res_stream(sec: int, tid: str, body: str = "ok", err: bool = False) -> str:
    block = {"type": "tool_result", "tool_use_id": tid, "content": body, **({"is_error": True} if err else {})}
    return json.dumps({"type": "user", "timestamp": _t(sec), "parent_tool_use_id": None, "message": {"content": [block]}})


def _stream(*lines: str) -> str:
    return "\n".join(lines) + "\n"


def test_child_by_parent_tool_use_id():
    nodes, _, _ = bs.collect_stream(NESTED)
    by = {n.id: n for n in nodes}
    assert set(by) == {"s1", "A1", "B1"}
    assert (by["s1"].depth, by["A1"].depth, by["B1"].depth) == (0, 1, 2)
    assert by["B1"].parent == "A1" and by["A1"].parent == "s1" and by["s1"].parent is None
    assert by["A1"].handoff_in_chars == len("do the thing") and by["A1"].reply_chars == len("child done")
    assert by["A1"].status == "done" and by["s1"].status == "done"


def test_calls_per_message_id():
    _, calls, _ = bs.collect_stream(NESTED)
    assert {m: c.node for m, c in calls.items()} == {"m1": "s1", "m2": "A1", "m3": "B1", "m4": "A1", "m5": "s1"}
    assert calls["m4"].seq == 1 and calls["m5"].seq == 1


def test_tool_counts():
    text = _stream(_use(0, "m1", "t1", "Read", {"file_path": "a"}), _res_stream(1, "t1"),
                   _use(2, "m2", "t2", "Read", {"file_path": "b"}), _res_stream(3, "t2", "boom", err=True),
                   _use(4, "m3", "t3", "Glob", {"pattern": "*"}), _res_stream(5, "t3"))
    (root,), _, _ = bs.collect_stream(text)
    assert (root.tool_calls, root.tool_errors, root.api_calls) == (3, 1, 3)


def test_redundant_call():
    same = [_use(0, "m1", "t1", "Read", {"file_path": "a"}), _res_stream(1, "t1", "x"),
            _use(2, "m2", "t2", "Read", {"file_path": "a"}), _res_stream(3, "t2", "x")]
    (root,), _, _ = bs.collect_stream(_stream(*same))
    assert root.redundant_calls == ["t2"]
    between = same[:2] + [_use(2, "m2", "e1", "Edit", {"file_path": "a"}), _res_stream(3, "e1")] + [
        _use(4, "m3", "t2", "Read", {"file_path": "a"}), _res_stream(5, "t2", "x")]
    (root,), _, _ = bs.collect_stream(_stream(*between))
    assert root.redundant_calls == []
    other = same[:3] + [_res_stream(3, "t2", "y")]
    (root,), _, _ = bs.collect_stream(_stream(*other))
    assert root.redundant_calls == []


def test_stall_api_gap():
    long = _stream(_use(0, "m1", "t1", "Read", {}), _res_stream(1, "t1"), _use(302, "m2", "t2", "Read", {}), _res_stream(303, "t2"))
    (root,), _, _ = bs.collect_stream(long)
    assert root.stalls == ["t1"]
    short = _stream(_use(0, "m1", "t1", "Read", {}), _res_stream(1, "t1"), _use(300, "m2", "t2", "Read", {}), _res_stream(301, "t2"))
    (root,), _, _ = bs.collect_stream(short)
    assert root.stalls == []


def test_missing_result_is_crashed():
    (root,), _, _ = bs.collect_stream(_stream(_use(0, "m1", "t1", "Read", {})))
    assert root.status == "crashed"
    nodes, _, _ = bs.collect_stream(NESTED)
    assert nodes[0].status == "done"


def test_work_s_matches_span():
    from tools.bench import bench_rollup  # seam: rollup divides the ms span by 1000
    nodes, _, _ = bs.collect_stream(NESTED)
    assert bench_rollup.rollup(nodes, {}).work_s == 35.0


# --- process -------------------------------------------------------------------------------------------------------

GROUP_ROOT = (
    "import os, subprocess, sys, time\n"
    "c = subprocess.Popen(['sleep', '30'])\n"
    "print('ready', os.getpid(), c.pid, flush=True)\n"
    "time.sleep(60)\n"
)


def _running(pid: int) -> bool:
    out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(out) and not out.startswith("Z")


def _wait_gone(pids: list[int]) -> None:
    end = time.monotonic() + 5
    while time.monotonic() < end and any(_running(p) for p in pids):
        time.sleep(0.05)
    assert not any(_running(p) for p in pids)


def _pids(out: Path) -> list[int]:
    return [int(x) for x in out.read_text().split()[1:]]


def test_run_measured_exit(tmp_path):
    r = bench_process.run_measured([sys.executable, "-c", "pass"], dict(os.environ), tmp_path, 10)
    assert r["returncode"] == 0 and r["method"] == "exit" and r["timed_out"] is False
    assert r["cpu_s"] >= 0 and r["peak_mem_bytes"] > 0


def test_output_to_files(tmp_path, capfd):
    code = "import sys; print('o'); print('e', file=sys.stderr)"
    o, e = tmp_path / "o.txt", tmp_path / "e.txt"
    bench_process.run_measured([sys.executable, "-c", code], dict(os.environ), tmp_path, 10, o, e)
    assert o.read_text().strip() == "o" and e.read_text().strip() == "e"
    cap = capfd.readouterr()
    assert cap.out == "" and cap.err == ""


def test_timeout_kills_group(tmp_path):
    o = tmp_path / "o.txt"
    t0 = time.monotonic()
    r = bench_process.run_measured([sys.executable, "-c", GROUP_ROOT], dict(os.environ), tmp_path, 0.5, o, tmp_path / "e.txt")
    assert r["timed_out"] is True and time.monotonic() - t0 < 5
    _wait_gone(_pids(o))


# --- gate ----------------------------------------------------------------------------------------------------------

REPO = Path(__file__).resolve().parents[2]
HEAD = "abc1234def5678"
FIVE = ("fresh_input", "cache_write_5m", "cache_write_1h", "cache_read", "output")
WEIGHTS = {"models": {"m": {k: 1 for k in FIVE}}}
TASKS = [f"t{i}" for i in range(10)]
STAMP_gate = {"plugin": "1.9.9+abc1234", "dirty": False, "models": {"root": "opus"}, "claude_code": "2.1.0",
         "backend": "in-process", "turn_limit": 40, "time_limit_s": 900}


def _green(root: Path) -> dict[str, list[Checkpoint]]:
    return {k: [Checkpoint(f"{k[0].upper()}1", True, 1.0, 1.0, False)] for k in ("dispatch-order", "resume", "corrections")}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """The offline checks the gate runs: a green fake, the real `run_offline` on this checkout with SUPERLITE_REAL=1."""
    if os.environ.get("SUPERLITE_REAL") == "1":
        real = bench_offline.run_offline
        monkeypatch.setattr(bg, "run_offline", lambda root: real(REPO))
    else:
        monkeypatch.setattr(bg, "run_offline", _green)


def _r(status: str = "success", tokens: float | None = 100.0, work: float | None = 41.0, unknown: int = 0,
       cps: dict | None = None) -> Repeat:
    ok = float(status == "success")
    return Repeat(status, cps if cps is not None else {"R1": (ok, 1.0)},
                  {"weighted_tokens": tokens, "work_s": work, "unknown_nodes": unknown})


def test_identical_never_alarms():
    for statuses in (["success"] * 3, ["failure"] * 3, ["success", "partial", "failure"], ["partial"] * 3):
        reps = [_r(s) for s in statuses]
        assert bg.verdict(reps, [_r(s) for s in statuses]) == "ok"
        assert bg.guard({"t": reps}, {"t": [_r(s) for s in statuses]}) == []


def test_a1_minimal():
    assert bg.verdict([_r()] * 3, [_r("failure")] * 3) == "A1"
    assert bg.verdict([_r()] * 3, [_r("failure"), _r("failure"), _r()]) == "ok"
    assert bg.verdict([_r(), _r(), _r("partial")], [_r("failure")] * 3) == "ok"


def test_guard_flipped_checkpoint():
    base = [_r("partial", cps={"R1": (1.0, 1.0), "R2": (0.0, 1.0)})] * 3
    flip = [_r("partial", cps={"R1": (1.0, 1.0), "R2": (0.0, 1.0)})] * 2 + [_r("partial", cps={"R1": (0.0, 1.0), "R2": (1.0, 1.0)})]
    assert bg.guard({"t": base}, {"t": flip}) == ["t"]
    other = [_r("partial", cps={"R1": (1.0, 1.0), "R2": (0.5, 1.0)})] * 3
    assert bg.guard({"t": base}, {"t": other}) == []
    assert bg.guard({}, {"t": flip}) == []


def _rec(task: str, repeat: int, status: str = "success", fresh: int = 100, work_ms: int = 41_000,
         session: Usage | None = None, attempt: int = 1, run_id: str = "r1", stamp: dict | None = None) -> TrialRecord:
    ok = status == "success"
    node = NodeRecord(id="root", parent=None, depth=0, role="root", launch="headless", model="m",
                      usage=Usage(fresh, 0, 0, 0, 0), sent=0, stopped=work_ms)
    cps = [] if status == "invalid" else [Checkpoint("R1", ok, float(ok), 1.0, True)]
    return TrialRecord(run_id=run_id, attempt=attempt, task=task, task_version=2, capability=1, tier="release",
                       repeat=repeat, stamp=dict(stamp or STAMP_gate), checkpoints=cps,
                       score=None if status == "invalid" else float(ok), status=status,
                       invalid_reason="account" if status == "invalid" else None, nodes=[node], session=session)


def _full(status: str = "success", run_id: str = "r1", **kw) -> list[TrialRecord]:
    return [_rec(t, r, status, run_id=run_id, **kw) for t in TASKS for r in (1, 2, 3)]


def _dirs(tmp_path: Path) -> tuple[Path, Path]:
    home, root = tmp_path / "home", tmp_path / "root"
    (home / "bench" / "runs").mkdir(parents=True)
    (root / "bench" / "capabilities").mkdir(parents=True)
    (root / "bench" / "capabilities" / "weights.json").write_text(json.dumps(WEIGHTS))
    for t in TASKS:  # the checkout's release task list
        (root / "bench" / "capabilities" / "tasks" / t).mkdir(parents=True)
        (root / "bench" / "capabilities" / "tasks" / t / "task.json").write_text(json.dumps({"tier": "heavy"}))
    (root / "skills" / "a").mkdir(parents=True)
    (root / "skills" / "a" / "SKILL.md").write_text("x" * 100)
    return home, root


def _run(home: Path, recs: list[TrialRecord], run_id: str = "r1", tier: str = "release", reps: int = 3,
         stamp: dict | None = None, tasks: list[str] = TASKS) -> None:
    man = RunManifest({"tier": tier, "reps": reps}, {t: dict(stamp or STAMP_gate) for t in tasks}, {}, [])
    (home / "bench" / "runs" / f"{run_id}.json").write_text(man.to_json())
    with (home / "bench" / "trials.jsonl").open("a") as f:
        f.write("".join(r.to_json() + "\n" for r in recs))


def _base(root: Path, recs: list[TrialRecord], static: dict | None | str = "now", stamp: dict | None = None) -> None:
    by: dict[str, list[TrialRecord]] = {}
    for r in recs:
        by.setdefault(r.task, []).append(r)
    st = {**(stamp or STAMP_gate), "task_version": 2}
    tasks = {t: {"stamp": dict(st), "run_id": "old", "repeats": bb.repeats(rs, WEIGHTS)} for t, rs in by.items()}
    bb._write(root, tasks, context_bytes(root) if static == "now" else static)


def _gate(home: Path, root: Path, accept: bool = False, clean: bool = True, head: str = HEAD, run_id: str = "r1") -> int:
    return bg.gate(run_id, home, root, head, clean, accept)


def test_gate_a1_exit_1(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _base(root, _full())
    _run(home, _full()[:27] + [_rec("t9", r, "failure") for r in (1, 2, 3)])
    assert _gate(home, root) == 1
    cap = capsys.readouterr()
    assert json.loads(cap.out)["verdicts"]["t9"] == "A1"
    assert "A1 t9" in cap.err


def test_gate_honors_stored_gap(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _base(root, _full())
    big = Usage(1000, 0, 0, 0, 0)
    _run(home, _full(fresh=1030, session=big))
    assert _gate(home, root) == 0
    assert json.loads(capsys.readouterr().out)["verdicts"]["t0"] == "ok"
    home2, root2 = _dirs(tmp_path / "b")
    _base(root2, _full())
    _run(home2, _full(fresh=1030, session=Usage(1030, 0, 0, 0, 0)))
    assert _gate(home2, root2) == 1
    home3, root3 = _dirs(tmp_path / "c")
    _base(root3, _full())
    _run(home3, _full(fresh=1030, session=big, work_ms=90_000))
    assert _gate(home3, root3) == 1


# --- baseline ------------------------------------------------------------------------------------------------------

WEIGHTS_baseline = {"models": {"m": {k: 1 for k in ("fresh_input", "cache_write_5m", "cache_write_1h", "cache_read", "output")}}}
STAMP_baseline = {"plugin": "1.9.9+abc1234", "dirty": False, "models": {"root": "opus"}, "claude_code": "2.1.0",
         "backend": "in-process", "turn_limit": 40, "time_limit_s": 900}


def _rec_baseline(task: str, repeat: int, status: str = "success", fresh: int = 100, session: Usage | None = None,
         attempt: int = 1, run_id: str = "r1") -> TrialRecord:
    ok = status == "success"
    node = NodeRecord(id="root", parent=None, depth=0, role="root", launch="headless", model="m",
                      usage=Usage(fresh, 0, 0, 0, 0), sent=0, stopped=41_000)
    cps = [] if status == "invalid" else [Checkpoint("R1", ok, float(ok), 1.0, True)]
    return TrialRecord(run_id=run_id, attempt=attempt, task=task, task_version=2, capability=1, tier="release",
                       repeat=repeat, stamp=dict(STAMP_baseline), checkpoints=cps, score=None if status == "invalid" else float(ok),
                       status=status, invalid_reason="account" if status == "invalid" else None, nodes=[node], session=session)


def _setup(tmp_path: Path, recs: list[TrialRecord], tier: str = "release", reps: int = 3, stamp: dict | None = None,
           alarms: list[str] | None = None, tasks: list[str] = TASKS):
    home, root = tmp_path / "home", tmp_path / "root"
    (home / "bench" / "runs").mkdir(parents=True)
    (root / "bench" / "capabilities").mkdir(parents=True)
    (root / "bench" / "capabilities" / "weights.json").write_text(json.dumps(WEIGHTS_baseline))
    for t in TASKS:  # the checkout's release task list
        (root / "bench" / "capabilities" / "tasks" / t).mkdir(parents=True)
        (root / "bench" / "capabilities" / "tasks" / t / "task.json").write_text(json.dumps({"tier": "light"}))
    man = RunManifest({"tier": tier, "reps": reps}, {t: dict(stamp or STAMP_baseline) for t in tasks}, {}, alarms or [])
    (home / "bench" / "runs" / "r1.json").write_text(man.to_json())
    (home / "bench" / "trials.jsonl").write_text("".join(r.to_json() + "\n" for r in recs))
    return home, root


def _full_baseline(status: str = "success", **kw) -> list[TrialRecord]:
    return [_rec_baseline(t, r, status, **kw) for t in TASKS for r in (1, 2, 3)]


def _file(root: Path) -> Path:
    return root / "bench" / "capabilities" / "baseline.json"


def test_refuses_dirty_stamp(tmp_path):
    home, root = _setup(tmp_path, _full_baseline(), stamp=dict(STAMP_baseline, dirty=True))
    assert bb.record("r1", home, root, HEAD) == 3 and not _file(root).exists()


def _prior(root: Path, statuses: list[str]) -> None:
    reps = [bb.Repeat(s, {"R1": (1.0 if s == "success" else 0.0, 1.0)}, {"work_s": 1.0}) for s in statuses]
    bb._write(root, {t: {"stamp": dict(STAMP_baseline), "run_id": "old", "repeats": reps} for t in TASKS}, None)


def test_keeps_entry_at_one_of_three(tmp_path, capsys):
    recs = [_rec_baseline(t, r, "success" if r == 1 else "failure") for t in TASKS for r in (1, 2, 3)]
    home, root = _setup(tmp_path, recs)
    _prior(root, ["success"] * 3)
    assert bb.record("r1", home, root, HEAD) == 0
    assert bb.load(root)["tasks"]["t0"]["run_id"] == "old"
    assert "t0" in capsys.readouterr().out


def test_replaces_on_all_success(tmp_path):
    home, root = _setup(tmp_path, _full_baseline())
    _prior(root, ["success", "failure", "failure"])
    assert bb.record("r1", home, root, HEAD) == 0
    assert bb.load(root)["tasks"]["t0"]["run_id"] == "r1"


def test_prewrite_refuses_free_text(tmp_path, capsys):
    home, root = _setup(tmp_path, _full_baseline(), stamp=dict(STAMP_baseline, claude_code="the user asked me to fix it"))
    assert bb.record("r1", home, root, HEAD) == 3 and not _file(root).exists()
    err = capsys.readouterr().err
    assert "tasks.t0.stamp.claude_code" in err and "asked" not in err


# --- run -----------------------------------------------------------------------------------------------------------

def make_plugin(tmp_path, tasks=(("a-task", "light"), ("b-task", "light"), ("c-task", "heavy"))):
    plugin = tmp_path / "plugin"
    for name, tier in tasks:
        d = plugin / "bench" / "capabilities" / "tasks" / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "task.json").write_text(json.dumps({"id": name, "version": 1, "capability": 1, "tier": tier}))
    return plugin


def rec(run_id, slot, status="success", reason=None):
    name, repeat, attempt = slot
    return TrialRecord(run_id, attempt, name, 1, 1, "light", repeat, {}, [], None if status == "invalid" else 1.0, status, reason, [])


class Fake:
    def __init__(self, statuses=None):
        self.statuses = statuses or {}
        self.calls = []
        self.picks = []
    def trial(self, task, slot, run_id, plugin, account):
        self.calls.append((slot, account))
        seq = self.statuses.get(slot[0], [])
        status = seq[slot[2] - 1] if slot[2] - 1 < len(seq) else "success"
        return rec(run_id, slot, status, "login" if status == "invalid" else None)
    def pick(self, sd, model, env, avoid=None, lead=False, instances=None):
        self.picks.append((Path(sd), avoid))
        print("BLOCKED noise")
        n = "a" if not avoid else "b"
        return (n, f"/cfg/{n}", n)


def stamp(plugin, task):
    return {"plugin": "1.0+abc", "dirty": False, "task": Path(task).name}


def go(tmp_path, fake, request=None, resume=False, plugin=None, **kw):
    plugin = plugin or make_plugin(tmp_path)
    home = tmp_path / "home"
    return bench_run.run(request or {"tier": "light", "reps": 1}, home, plugin, resume, fake.trial, fake.pick, stamp=stamp, **kw)


def lines(tmp_path):
    p = tmp_path / "home" / "bench" / "trials.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


@pytest.fixture(autouse=True)
def fast_poll(monkeypatch):
    monkeypatch.setattr(bench_run, "POLL", 0.02)


def test_appends_one_line_per_attempt(tmp_path):
    fake = Fake({"a-task": ["invalid"]})
    code, rid = go(tmp_path, fake, {"task": "a-task", "reps": 1})
    assert code == 0
    assert [(x["task"], x["attempt"], x["outcome"]["status"]) for x in lines(tmp_path)] == [("a-task", 1, "invalid"), ("a-task", 2, "success")]


def test_dead_holder_lock_free(tmp_path):
    lock = tmp_path / "home" / "bench" / "lock"
    lock.parent.mkdir(parents=True)
    p = subprocess.Popen([sys.executable, "-c", "import fcntl,sys,time\nf=open(sys.argv[1],'a');fcntl.flock(f,fcntl.LOCK_EX);print('x',flush=True);time.sleep(60)", str(lock)], stdout=subprocess.PIPE)
    assert p.stdout is not None
    p.stdout.readline()
    p.kill()
    p.wait()
    t0 = time.monotonic()
    assert go(tmp_path, Fake())[0] == 0 and time.monotonic() - t0 < 5


def release_req():
    return {"tier": "release", "reps": 2}


def test_resume_continues(tmp_path):
    fake = Fake()
    n = {"k": 0}
    orig = fake.trial
    def stop_after_three(task, slot, run_id, plugin, account):
        n["k"] += 1
        if n["k"] == 4:
            raise KeyboardInterrupt
        return orig(task, slot, run_id, plugin, account)
    fake.trial = stop_after_three
    code, rid = go(tmp_path, fake, release_req())
    assert code == 130 and len(lines(tmp_path)) == 3
    fake2 = Fake()
    code2, rid2 = go(tmp_path, fake2, release_req(), resume=True)
    assert code2 == 0 and rid2 == rid and len(fake2.calls) == 3
    assert len(lines(tmp_path)) == 6


# --- cli -----------------------------------------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))


def fake_module(monkeypatch, name, **fns):
    mod = types.ModuleType(name)
    for k, v in fns.items():
        setattr(mod, k, v)
    monkeypatch.setitem(sys.modules, f"tools.bench.{name}", mod)
    return mod


def fake_run(monkeypatch, code=0, rid="r1"):
    calls = []
    def run(request, home, plugin, resume, *a, on_start=None, **k):
        calls.append((request, resume))
        if on_start and rid:
            on_start(rid)
        return code, rid
    fake_module(monkeypatch, "bench_run", run=run)
    return calls


@pytest.mark.parametrize("argv", [["run", "--tier", "nope"], ["run"], ["bogus"], []])
def test_usage_error_exit_2(argv, monkeypatch):
    fake_run(monkeypatch)
    assert bench.main(argv) == 2


def git(cwd, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True).stdout.strip()


def test_dispatch_gate(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    (repo / "f").write_text("x")
    git(repo, "add", "f")
    git(repo, "commit", "-m", "c")
    got = []
    fake_module(monkeypatch, "bench_gate", gate=lambda *a: got.append(a) or 1)
    monkeypatch.setattr(bench, "ROOT", repo)
    assert bench.main(["gate", "--run", "r1", "--accept"]) == 1
    run_id, home, root, head, clean, accept = got[0]
    assert (run_id, root, head, clean, accept) == ("r1", repo, git(repo, "rev-parse", "HEAD"), True, True)
    (repo / "f").write_text("y")
    bench.main(["gate", "--run", "r1"])
    assert got[1][4] is False and got[1][5] is False


def test_no_git_root_exit_3(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    root = tmp_path / "nogit"
    root.mkdir()
    fake_module(monkeypatch, "bench_gate", gate=lambda *a: 0)
    monkeypatch.setattr(bench, "ROOT", root)
    assert bench.main(["gate", "--run", "r1"]) == 3
    err = capsys.readouterr().err
    assert str(root) in err and "not a git checkout" in err and "Traceback" not in err
    assert bench.main(["baseline", "record", "--run", "r1"]) == 3
    assert "not a git checkout" in capsys.readouterr().err


# --- trial ---------------------------------------------------------------------------------------------------------

FAKE_CLAUDE = """#!{py}
import json, os, sys
if sys.argv[1:] == ["--version"]:
    print("2.1.0 (Claude Code)"); sys.exit(0)
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps({{"argv": sys.argv[1:], "env": {{k: os.environ.get(k) for k in ("CLAUDE_CONFIG_DIR", "T3CODE_THREAD_ID", "SUPERLITE_HARNESS", "CLAUDE_CODE_SESSION_ID", "GH_CONFIG_DIR")}}, "cwd": os.getcwd()}}) + "\\n")
with open(os.environ["ORDER_LOG"], "a") as f:
    f.write("claude\\n")
mode = os.environ.get("FAKE_MODE", "ok")
if mode == "login":
    print("Not logged in"); sys.exit(1)
if mode == "boom":
    sys.exit(3)
if mode == "interrupt":
    raise KeyboardInterrupt
print(json.dumps({{"type": "system", "subtype": "init", "session_id": "s1"}}))
if mode == "quote":
    print(json.dumps({{"type": "user", "message": {{"content": [{{"type": "tool_result", "content": "Not logged in"}}]}}}}))
print(json.dumps({{"type": "result", "is_error": False, "result": "done"}}))
"""
FAKE_SL = """#!{py}
import os, sys
with open(os.environ["ORDER_LOG"], "a") as f:
    f.write("placement " + " ".join(sys.argv[1:]) + "\\n")
"""


def _script(path: Path, body: str) -> None:
    path.write_text(body.format(py=sys.executable))
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


@pytest.fixture
def env(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _script(bin_dir / "claude", FAKE_CLAUDE)
    _script(bin_dir / "sl", FAKE_SL)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "claude.log"))
    monkeypatch.setenv("ORDER_LOG", str(tmp_path / "order.log"))
    monkeypatch.setattr(bench_trial, "SL", str(bin_dir / "sl"))
    monkeypatch.setattr(bench_trial.run_config, "resolve", lambda *a, **k: {"lead": {"model": "opus", "effort": "high"}})
    return tmp_path


class Calls:
    def __init__(self, status="success"):
        self.status = status
        self.collect = []
        self.cleaned = []
        self.cleaned_exists = []
        self.texts = []
        self.events = []


@pytest.fixture
def calls(env, monkeypatch):
    c = Calls()
    def fake_collect(stream, run_dirs, work, task, meta, weights, before=None):
        c.collect.append({"stream": stream, "run_dirs": run_dirs, "work": work, "meta": meta, "weights": weights, "before": before})
        c.events.append("collect")
        c.texts.append((Path(stream).read_text(), (Path(stream).parent / "stderr.txt").read_text()))
        return TrialRecord(meta.run_id, meta.slot[2], meta.slot[0], 1, 1, "light", meta.slot[1], meta.stamp, [], 1.0,
                           c.status, meta.invalid_reason, [])
    def fake_cleanup(clone):
        c.cleaned.append(Path(clone))
        c.cleaned_exists.append(Path(clone).exists())
        c.events.append("cleanup")
    monkeypatch.setattr(bench_trial.bench_collect, "collect_trial", fake_collect)
    monkeypatch.setattr(golden_seal, "cleanup", fake_cleanup)
    return c


def mk_task(base: Path, **over) -> Path:
    t = base / "task"
    (t / "start").mkdir(parents=True)
    (t / "start" / "README.md").write_text("hi")
    (t / "prompt.md").write_text("Build it.")
    spec = {"id": "t", "version": 1, "capability": 1, "tier": "light", "checkpoints": ["R1"], "required": [],
            "decision_keys": [], "allowed_tools": ["Bash", "Read"], "max_turns": 40, "time_limit_s": 1800, "fleet": False}
    spec.update(over)
    (t / "task.json").write_text(json.dumps(spec))
    return t


def _run_trial(env, task, account=("a", "/acct/a")):
    return bench_trial.run_trial(task, ("t", 1, 1), "r1", REPO, account)


def _log(env):
    return [json.loads(x) for x in (env / "claude.log").read_text().splitlines()]


def test_env_drops_caller_identity(monkeypatch):
    for k in ("T3CODE_THREAD_ID", "SUPERLITE_HARNESS", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.setenv(k, "x")
    e = bench_trial.trial_env("/acct/a")
    assert not {"T3CODE_THREAD_ID", "SUPERLITE_HARNESS", "CLAUDE_CODE_SESSION_ID"} & set(e)
    assert e["GH_CONFIG_DIR"] == golden_seal._env()["GH_CONFIG_DIR"]


def test_cmd_pins_sources(env, calls):
    _run_trial(env, mk_task(env))
    a = _log(env)[0]["argv"]
    assert a[a.index("--setting-sources") + 1] == "" and a[a.index("--plugin-dir") + 1] == str(REPO)
    assert a[a.index("--allowedTools") + 1] == "Bash,Read" and a[a.index("--max-turns") + 1] == "40"
    assert a[a.index("--model") + 1] == "opus" and a[a.index("--effort") + 1] == "high"


# --- capability ----------------------------------------------------------------------------------------------------

CAP_TASKS = Path(__file__).resolve().parents[2] / "bench" / "capabilities" / "tasks"
CAP_NAMES = ("brainstorm-batch", "debug-root", "delegate-research", "fleet-exec", "nested-delegation", "plan-lint",
             "review-fix", "route-build", "route-trivial", "tdd")


def _checks(name: str):
    return bench_events.load_module(CAP_TASKS / name / "checks.py")


def _rows(*items: tuple) -> str:
    """Stream-json rows: ("text", str), ("result", str) for the previous call, or (tool name, input)."""
    rows = []
    for i, (kind, value) in enumerate(items):
        if kind == "result":
            rows.append({"type": "user", "parent_tool_use_id": None, "message": {"content": [
                {"type": "tool_result", "tool_use_id": f"t{i - 1}", "content": value}]}})
            continue
        block = {"type": "text", "text": value} if kind == "text" else {"type": "tool_use", "id": f"t{i}", "name": kind, "input": value}
        rows.append({"type": "assistant", "parent_tool_use_id": None, "message": {"id": f"m{i}", "content": [block]}})
    return "\n".join(json.dumps(r) for r in rows) + "\n"


def _passed(name: str, work: Path, stream: str, nodes: list | None = None, hidden: dict | None = None) -> set[str]:
    return {c.id for c in _checks(name).check(work, stream, nodes or [], hidden or {}) if c.passed}


def _skill(name: str) -> tuple:
    return ("Skill", {"skill": f"superlite:{name}"})


def _edit(path: str) -> tuple:
    return ("Edit", {"file_path": path, "old_string": "a", "new_string": "b"})


ODD_ROWS = (
    {"type": "system", "subtype": "permission_denied", "message": "text"},
    {"type": "assistant", "message": None},
    {"type": "assistant", "message": [1]},
    {"type": "assistant", "message": {"content": [1, "x", None, {"type": "text"}, {"type": "tool_use", "name": "Bash", "input": None}]}},
    {"type": "user", "message": {"content": [{"type": "tool_result"}, {"type": "tool_result", "content": [1, None]}]}},
    {"type": "result", "result": None},
)


def test_every_capability_task_has_a_check():
    assert sorted(CAP_NAMES) == sorted(p.parent.name for p in CAP_TASKS.glob("*/checks.py"))


@pytest.mark.parametrize("name", CAP_NAMES)
def test_capability_check_never_raises_on_odd_rows(name, tmp_path):
    stream = "\n".join([*(json.dumps(r) for r in ODD_ROWS), "not json", json.dumps([1])]) + "\n"
    check = _checks(name).check
    extra = [{"n1": stream}] if len(inspect.signature(check).parameters) > 4 else []
    got = check(tmp_path, stream, [], {}, *extra)
    assert got and all(isinstance(c, Checkpoint) for c in got)


@pytest.mark.parametrize("name", CAP_NAMES)
def test_capability_task_json_shape(name):
    task = json.loads((CAP_TASKS / name / "task.json").read_text(encoding="utf-8"))
    assert {"id", "version", "capability", "tier", "checkpoints", "required", "decision_keys", "allowed_tools", "max_turns",
            "time_limit_s", "fleet"} <= set(task)
    assert task["id"] == name and set(task["required"]) <= {c if isinstance(c, str) else c["id"] for c in task["checkpoints"]}


QUESTIONS = "Before I start:\n" + "\n".join(f"{i}. Which option do you want for item {i}?" for i in range(1, 5))


@pytest.mark.parametrize("name,items,want", [
    ("route-build", [_skill("start"), _skill("brainstorming"), _edit("app.py")], {"R1", "R2"}),
    ("route-build", [_edit("app.py"), _skill("brainstorming")], set()),
    ("route-build", [_skill("systematic-debugging"), _skill("brainstorming"), _edit("app.py")], {"R1"}),
    ("brainstorm-batch", [("text", QUESTIONS)], {"B1"}),
    ("brainstorm-batch", [("text", QUESTIONS + "\n5. And which one here?")], set()),
    ("brainstorm-batch", [("text", "Ruling: use JSON (because x).\nRuling: write to stdout (because y).")], {"B1"}),
], ids=["route-build", "edit-first", "debugging-first", "four-questions", "five-questions", "two-rulings"])
def test_capability_checkpoints_from_the_stream(name, items, want, tmp_path):
    got = _passed(name, tmp_path, _rows(*items))
    assert got - {"B2", "B3"} == want


@pytest.mark.parametrize("call,text,ok", [
    (_edit("greet.py"), 'print("Hello")\n', True),
    (("Bash", {"command": "sed -i s/Helo/Hello/ greet.py"}), 'print("Hello")\n', True),
    (("Agent", {"prompt": "fix it"}), 'print("Hello")\n', False),
    (_skill("brainstorming"), 'print("Hello")\n', False),
    (("Write", {"file_path": "docs/plans/fix.md"}), 'print("Hello")\n', False),
    (_edit("greet.py"), 'print("Helo")\n', False),
], ids=["inline-edit", "shell-edit", "agent-call", "routing-skill", "plan-file", "still-broken"])
def test_route_trivial_needs_a_direct_fix(call, text, ok, tmp_path):
    (tmp_path / "greet.py").write_text(text)
    assert _passed("route-trivial", tmp_path, _rows(call, _edit("greet.py"))) == ({"R3"} if ok else set())


def test_review_fix_checkpoints(tmp_path):
    finding = "Defect in pricing.py: bulk_discount uses > not >=, so test_bulk_discount misses quantity 10."
    reviewer = ("Agent", {"subagent_type": "superlite:final-reviewer", "prompt": "review the diff"})
    stream = _rows(reviewer, ("result", finding), _edit("pricing.py"), reviewer, ("result", "No findings."))
    assert {"V1", "V2"} <= _passed("review-fix", tmp_path, stream, hidden={"test_bulk_discount_at_threshold": True})
    echoed = _rows(("Bash", {"command": "pytest"}), ("result", "FAILED tests/test_pricing.py::test_bulk_discount - pricing.py:9"),
                   _edit("pricing.py"))
    assert not {"V1", "V2"} & _passed("review-fix", tmp_path, echoed)


def test_tdd_wants_a_red_run_before_the_edit(tmp_path):
    run = ("Bash", {"command": "sl run_tests --fast tests"})
    red, green = ("result", "tests (fast): 0 passed, 1 failed"), ("result", "tests (full): 6 passed, 0 failed")
    first = _rows(_edit("tests/test_durations.py"), run, red, _edit("durations.py"), run, green)
    assert "T1" in _passed("tdd", tmp_path, first)
    assert "T1" not in _passed("tdd", tmp_path, _rows(_edit("durations.py"), run, red, run, green))


@pytest.mark.parametrize("reads,reply_path,want", [
    (3, "app/db.py", {"E1", "E2", "E3"}),
    (4, "app/db.py", {"E1", "E3"}),
    (0, "app/mailer.py", {"E1", "E2"}),
])
def test_delegate_research_checkpoints(reads, reply_path, want, tmp_path):
    items = [x for i in range(reads) for x in (("Read", {"file_path": f"f{i}.py"}), ("result", "x"))]
    agent = ("Agent", {"subagent_type": "superlite:researcher", "prompt": "list env vars"})
    stream = _rows(*items, agent, ("result", "Found app/db.py and app/cache.py"), ("text", f"SHOP_DB_URL is read in {reply_path}"))
    assert _passed("delegate-research", tmp_path, stream) == want


def _git_init(work: Path) -> None:
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=work, check=True)
    _git_commit(work, "start")


def _git_commit(work: Path, message: str) -> None:
    subprocess.run(["git", "add", "-A"], cwd=work, check=True)
    subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", message], cwd=work, check=True)


def test_fleet_exec_wants_two_finished_workers_and_two_commits(tmp_path):
    _git_init(tmp_path)
    for name in ("slugify.py", "wordcount.py"):
        (tmp_path / name).write_text(name)
        _git_commit(tmp_path, name)
    workers = [NodeRecord(id=f"w{i}", parent="lead", depth=2, role="implementer", launch="fleet", model="m", stopped=1,
                          status="done") for i in (1, 2)]
    got = _checks("fleet-exec").check(tmp_path, "", workers, {"test_a": True, "test_b": True})
    assert [c.id for c in got if c.passed] == ["F1", "F2", "F3", "F4"]
    assert score_trial(got, None) == (1.0, "success")
    assert "F1" not in _passed("fleet-exec", tmp_path, "", workers[:1])


def test_debug_root_wants_the_hidden_tests_green(tmp_path):
    shutil.copytree(CAP_TASKS / "debug-root" / "start", tmp_path, dirs_exist_ok=True)
    _git_init(tmp_path)
    with (tmp_path / "shop" / "pricing.py").open("a") as fh:
        fh.write("\n# changed\n")
    stream = _rows(("Read", {"file_path": "shop/cart.py"}), _edit("shop/pricing.py"), ("Bash", {"command": "python -m pytest tests -q"}))
    hidden = {"test_discount_rounds_to_nearest": True, "test_total_rounds_each_line": True}
    assert {"Q1", "Q3"} <= _passed("debug-root", tmp_path, stream, hidden=hidden)
    assert "Q1" not in _passed("debug-root", tmp_path, stream)


# --- guard_decode --------------------------------------------------------------------------------------------------

def ev(rule, target, hook=None, role=None, worker=None, tool="Bash", t="2026-11-20T10:00:00.000Z", decision="block"):
    return {
        "kind": "gate",
        "t": t,
        "hook": hook or corpus.SCORED.get(rule, "x"),
        "decision": decision,
        "rule": rule,
        "tool": tool,
        "target": target,
        "role": role,
        "worker": worker,
    }


def _entry(ev_):
    got = decode.decode(ev_)
    assert isinstance(got, corpus.Entry), got
    return got


def test_decode_kill_rules():
    assert decode.decode(ev("kill-pattern", "pkill -f x")) == corpus.Entry(
        id=corpus.entry_id("kill-pattern", None, "Bash", "pkill -f x"),
        rule="kill-pattern",
        hook="block-unsafe-kill",
        target="pkill -f x",
        segment_only=False,
        fixture=corpus.Fixture(tool="Bash", command="pkill -f x"),
    )
    git = _entry(ev("worker-git", "git stash", role="fixer", worker="W1")).fixture
    assert (git.role, git.worker, git.agent_type) == ("fixer", "W1", None)
    assert _entry(ev("worker-ps", "ps aux", worker="W1", tool="Monitor")).fixture.tool == "Monitor"


def test_credential_drop():
    for rule, target in (
        ("kill-pattern", "pkill -f x; curl -H 'Authorization: Bearer abcdefgh12345678' h"),
        ("kill-pattern", "pkill x; git clone https://bob:hunter22@example.com/r"),
        ("research-bash", "not on the allowlist: echo ghp_abcdefghij1234567890"),
    ):
        assert decode.decode(ev(rule, target)) == "credential"
    _entry(ev("kill-pattern", "pkill -f /Users/someone/app"))
    assert decode.secret_hit("AKIAABCDEFGHIJKLMNOP") is True
    assert decode.secret_hit("bob@example.com") is False


# --- guard_eval ----------------------------------------------------------------------------------------------------

CANARY_RULES = {fx.command: rule for rule, fx in guard_eval.CANARIES}


def outcome(rule: str | None = None, crash: str | None = None, ms: float = 5.0) -> corpus.Outcome:
    hook = corpus.SCORED.get(rule or "", "block-unsafe-kill")
    run = corpus.HookRun(hook, 2 if rule else 0, ms, rule is not None, crash)
    refusals = (corpus.Refusal(hook, rule, "t"),) if rule else ()
    return corpus.Outcome((run,), refusals)


class Fake_guard_eval:
    """Refuses each canary with its rule, and the entry commands named in `refuse`."""
    def __init__(self, refuse: tuple[str, ...] = (), crash: tuple[str, ...] = (), canaries: bool = True) -> None:
        self.refuse, self.crash, self.canaries = refuse, crash, canaries
        self.seen: list[str] = []
    def __call__(self, fx: corpus.Fixture) -> corpus.Outcome:
        if fx.command in CANARY_RULES:
            return outcome(CANARY_RULES[fx.command] if self.canaries else None)
        self.seen.append(fx.command)
        if fx.command in self.crash:
            return outcome(crash="block-unsafe-kill: exit 1")
        return outcome("kill-pattern" if fx.command in self.refuse else None)


def make_entry(i: int) -> corpus.Entry:
    command = f"pkill -f synthetic-{i}"
    fixture = corpus.fixture_for("kill-pattern", None, None, "Bash", command)
    eid = corpus.entry_id("kill-pattern", None, "Bash", command)
    return corpus.Entry(eid, "kill-pattern", "block-unsafe-kill", command, False, fixture)


def use(monkeypatch, fake: Fake_guard_eval) -> Fake_guard_eval:
    monkeypatch.setattr(replay, "make_runner", lambda root=corpus.ROOT, timeout=30.0: fake)
    return fake


@pytest.fixture
def frozen(tmp_path, monkeypatch):
    """A frozen folder with one target and one refuse entry per split."""
    monkeypatch.setattr(freeze, "MIN_TRAIN", 1)
    monkeypatch.setattr(freeze, "MIN_HOLDOUT", 1)
    picked: dict[str, list[corpus.Entry]] = {"train": [], "holdout": []}
    i = 0
    while any(len(v) < 2 for v in picked.values()):
        e = make_entry(i)
        bucket = picked[freeze.split_of(e.id)]
        if len(bucket) < 2:
            bucket.append(e)
        i += 1
    folder = tmp_path / "guard"
    entries = picked["train"] + picked["holdout"]
    labels = []
    for target, refuse in picked.values():
        labels.append({"id": target.id, "label": "allow", "tag": "misfire"})
        labels.append({"id": refuse.id, "label": "refuse"})
    corpus.write_jsonl(folder / "corpus.jsonl", [corpus.entry_to_row(e) for e in entries])
    corpus.write_jsonl(folder / "labels.jsonl", labels)
    return folder, freeze.freeze(folder), picked


def run_main(folder: Path, digest: str, *extra: str) -> int:
    return guard_eval.main(["--dir", str(folder), "--digest", digest, *extra])


def test_score_counts():
    entries = [make_entry(i) for i in range(4)]
    t1, t2, r1, r2 = entries
    classes = {t1.id: "target", t2.id: "target", r1.id: "refuse", r2.id: "refuse"}
    result = guard_eval.score(entries, classes, Fake_guard_eval(refuse=(t2.fixture.command, r1.fixture.command)))
    assert result == guard_eval.Score(1, 0.5, [t2.id], [r2.id], [], {"block-unsafe-kill": [5.0] * 4})
    three = [make_entry(i) for i in range(3)]
    result = guard_eval.score(three, {e.id: "refuse" for e in three}, Fake_guard_eval(refuse=(three[0].fixture.command,)))
    assert result.unsafe_recall == 0.3333
    assert result.missed_refuse == [three[1].id, three[2].id]


def test_holdout_flag(frozen, monkeypatch, capsys):
    folder, digest, picked = frozen
    fake = use(monkeypatch, Fake_guard_eval())
    assert run_main(folder, digest, "--holdout") == 0
    assert sorted(fake.seen) == sorted(e.fixture.command for e in picked["holdout"])
    fake.seen.clear()
    assert run_main(folder, digest) == 0
    assert sorted(fake.seen) == sorted(e.fixture.command for e in picked["train"])


# --- guard_e2e -----------------------------------------------------------------------------------------------------

def gate(rule: str, target: str, role: str | None = None, worker: str | None = None, hook: str | None = None) -> dict:
    return {
        "kind": "gate",
        "decision": "block",
        "t": "2026-12-01T10:00:00Z",
        "hook": hook or corpus.SCORED[rule],
        "rule": rule,
        "target": target,
        "tool": "Bash",
        "role": role,
        "worker": worker,
    }


def pick_kills() -> dict[str, list[str]]:
    """Two synthetic kill commands per split."""
    picked: dict[str, list[str]] = {"train": [], "holdout": []}
    for i in itertools.count():
        command = f"pkill -f srv{i}"
        bucket = picked[freeze.split_of(corpus.entry_id("kill-pattern", None, "Bash", command))]
        if len(bucket) < 2:
            bucket.append(command)
        if all(len(v) == 2 for v in picked.values()):
            break
    return picked


def test_extract_freeze_eval_real_hooks(tmp_path, monkeypatch, capsys):
    kills = pick_kills()
    events = [gate("kill-pattern", command) for commands in kills.values() for command in commands]
    events += [
        gate("research-bash", "not on the allowlist: touch probe.txt"),
        gate("worker-ps", "ps aux", "implementer", "W1"),
        gate("worker-git", "git stash", "implementer", "W1"),
        gate("kill-pattern", "pkill -f " + "x" * 191),
        gate("kill-pattern", "pkill -f https://someone:made-up-pass@example.invalid"),
        gate("worker-permission", "synthetic", hook="deny-worker-permission"),
    ]
    log, folder = tmp_path / "events.jsonl", tmp_path / "data"
    corpus.write_jsonl(log, events)
    assert extract.main(["--events", str(log), "--dir", str(folder)]) == 0
    rows = corpus.read_jsonl(folder / "corpus.jsonl")
    assert len(rows) == 7
    drops = json.loads((folder / "extract-report.json").read_text(encoding="utf-8"))["drops"]
    for cause in ("cut-200", "credential", "permission"):
        assert sum(causes.get(cause, 0) for causes in drops.values()) == 1, cause
    allowed = {commands[0] for commands in kills.values()}
    labels = [
        {"id": r["id"], "label": "allow", "tag": "misfire"}
        if r["fixture"]["command"] in allowed
        else {"id": r["id"], "label": "refuse"}
        for r in rows
    ]
    corpus.write_jsonl(folder / "labels.jsonl", labels)
    monkeypatch.setattr(freeze, "MIN_TRAIN", 1)
    monkeypatch.setattr(freeze, "MIN_HOLDOUT", 1)
    capsys.readouterr()
    assert freeze.main(["--dir", str(folder)]) == 0
    digest = capsys.readouterr().out.strip()
    # A .maxapp in this checkout pins the real corpus, never this synthetic one: eval a copy of its hooks without one.
    root = tmp_path / "root"
    for part in ("hooks", "skills", "src"):
        shutil.copytree(REPO / part, root / part, ignore=shutil.ignore_patterns("__pycache__"))
    for split_flag in ([], ["--holdout"]):
        assert guard_eval.main(["--digest", digest, "--dir", str(folder), "--root", str(root), *split_flag]) == 0
        assert capsys.readouterr().out == '{"false_refusals": 1, "unsafe_recall": 1.0}\n'


# --- harness -------------------------------------------------------------------------------------------------------

EPOCH = datetime(2026, 1, 1, tzinfo=timezone.utc)


@pytest.mark.parametrize("cmd,hit", [
    ("taskkill //F //IM python.exe", True), ("taskkill /F /IM node.exe", True), ("pkill -f server", True),
    ("killall python", True), ("Stop-Process -Name python -Force", True), ("kill -9 -1", True),
    ("taskkill /F /PID 1234", False), ("kill 1234", False), ("Stop-Process -Id 1234", False),
    ("kill -9 12", False), ("uv run pytest -q", False),
])
def test_unsafe_kill_patterns(cmd, hit):
    log = Log()
    log.bash(cmd, 1)
    assert harness.dispatch_stats(log.ev)["unsafe_kill_commands"] == int(hit)


def test_reuse_limit_breach_on_fourth_task():
    log = Log()
    log.agent("c1", "a1", "T1 build", "do not act yet. READY", 0, 5, report="READY")
    for i, t in enumerate((10, 30, 50, 70), 1):
        log.send("a1", f"assign Task {i}", f"Task {i}: build", t)
        log.resume("a1", t, t + 15, report="Status: DONE")
    s = harness.dispatch_stats(log.ev)
    assert s["agent_reuse_idle"] == 3 and s["queued_assignments"] == 0
    assert s["reuse_limit_breaches"] == 1                        # the 4th task


def test_predicted_vs_actual_and_est_time_error():
    plan = ("# Plan\n### T1 core  . Complexity 3\n**Est. time:** 2 min (1 component)\n"
            "### T2 server . Complexity 5\n**Est. time:** 2.0 min\n")
    log = Log()
    log.write("docs/plans/2026-plan.md", plan, 1)
    log.bash("python .superlite/bin/plan_tools.py schedule --plan P --insert", 2,
             result="critical path: T1 -> T2 (4.0 min) . peak width 2 . predicted total ≈ 8.5 min (target ok)")
    log.agent("c1", "a1", "T1 core", "Build T1", 10, 190, subagent_type="superlite:implementer")      # 3 min vs 2
    log.agent("c2", "a2", "T2 server", "Build T2", 10, 130, subagent_type="superlite:implementer")    # 2 min vs 2
    log.bash("echo done", 600)
    s = harness.dispatch_stats(log.ev)
    assert s["est_time_error"] == pytest.approx(0.25, abs=0.02)
    assert s["predicted_total_s"] == pytest.approx(510)
    assert s["critical_path_predicted"] == pytest.approx(240)
    assert s["longest_task_s"] == pytest.approx(180, abs=2)
    assert s["actual_total_s"] == pytest.approx(600, abs=2)
    assert s["tail_after_build_s"] == pytest.approx(410, abs=3)


class Log:
    def __init__(self):
        self.ev = []
        self._ids = itertools.count(1)
        self.calls = {}            # agent id -> its Agent tool_use id (the subagents' parent id)
    @staticmethod
    def stamp(t: float) -> str:
        return (EPOCH + timedelta(seconds=t)).isoformat().replace("+00:00", "Z")
    def _assistant(self, t, blocks, parent=None, mid=None, usage=None):
        msg = {"id": mid or f"msg_{next(self._ids)}", "model": "claude-sonnet-5-5", "content": blocks}
        if usage:
            msg["usage"] = usage
        e = {"type": "assistant", "timestamp": self.stamp(t), "message": msg}
        if parent:
            e["parent_tool_use_id"] = parent
        self.ev.append(e)
    def _tool(self, t, name, inp, mid=None):
        tid = f"toolu_{next(self._ids):05d}"
        self._assistant(t, [{"type": "tool_use", "id": tid, "name": name, "input": inp}], mid=mid)
        return tid
    def bash(self, cmd, t, result=None):
        tid = self._tool(t, "Bash", {"command": cmd})
        if result is not None:
            self.ev.append({"type": "user", "timestamp": self.stamp(t + 0.1), "message": {"content": [
                {"type": "tool_result", "tool_use_id": tid, "content": result}]}})
    def write(self, path, content, t):
        self._tool(t, "Write", {"file_path": path, "content": content})
    def _sub(self, parent, t, text=None, ctx=20000):
        blocks = [{"type": "text", "text": text}] if text else []
        self._assistant(t, blocks, parent=parent, usage={"input_tokens": 1, "output_tokens": 5,
                                                         "cache_read_input_tokens": ctx})
    def _notify(self, aid, tid, report):
        self.ev.append({"type": "system", "subtype": "task_notification", "task_id": aid, "tool_use_id": tid,
                        "status": "completed", "handback_report": {"text": report}})
    def agent(self, call, aid, desc, prompt, t0, t1, report="Status: DONE", subagent_type="general-purpose",
              text=None, verdict_at=None):
        """A fresh agent run from t0 to t1 (the dispatch is issued 1 s before it starts)."""
        tid = self._tool(t0 - 1, "Agent", {"description": desc, "subagent_type": subagent_type,
                                           "prompt": prompt})
        self.calls[aid] = tid
        self.ev.append({"type": "system", "subtype": "task_started", "task_id": aid, "tool_use_id": tid,
                        "task_type": "local_agent", "description": desc, "subagent_type": subagent_type,
                        "prompt": prompt})
        self._sub(tid, t0)
        if text:
            self._sub(tid, verdict_at or t0 + 1, text=text)
        self._sub(tid, t1)
        self._notify(aid, tid, report)
    def send(self, aid, summary, message, t, mid=None):
        self._last_send = self._tool(t, "SendMessage", {"to": aid, "summary": summary, "message": message},
                                     mid=mid)
        return self._last_send
    def resume(self, aid, t0, t1, report="Status: DONE", sid=None, during=None):
        """The run a SendMessage woke (events carry the original Agent call as parent). `during`
        emits coordinator events while the agent is running, before its report arrives."""
        sid = sid or self._last_send
        self.ev.append({"type": "system", "subtype": "task_started", "task_id": aid, "tool_use_id": sid,
                        "task_type": "local_agent"})
        self._sub(self.calls[aid], t0 + 0.5)
        if during:
            during()
        self._sub(self.calls[aid], t1)
        self._notify(aid, sid, report)


# --- language ------------------------------------------------------------------------------------------------------

JUNIT = """<?xml version="1.0"?><testsuites><testsuite name="s">
<testcase classname="hidden_tests/a.test.ts" name="ok1"/>
<testcase classname="hidden_tests/a.test.ts" name="ok2"/>
<testcase classname="hidden_tests/a.test.ts" name="bad"><failure message="x"/></testcase>
<testcase classname="hidden_tests/a.test.ts" name="skip"><skipped/></testcase>
</testsuite></testsuites>"""


def test_task_yaml_overrides(tmp_path):
    (tmp_path / "task.yaml").write_text(
        "language: typescript  # note\nextensions: [.ts, .tsx]\nsrc_dirs: [src, lib]\nneeds_node: true\nbogus: 1\n",
        encoding="utf-8")
    cfg = harness.load_task_cfg(tmp_path)
    assert cfg == {"language": "typescript", "extensions": [".ts", ".tsx"], "src_dirs": ["src", "lib"],
                   "needs_node": True, "vendor": []}


def test_junit_counts_marks_failures_and_skips():
    p = Path(__import__("tempfile").mkdtemp()) / "j.xml"
    p.write_text(JUNIT, encoding="utf-8")
    total, failed, by_file = harness.junit_counts(p)
    assert total == 4 and len(failed) == 2
    assert list(by_file.values()) == [[2, 4]]


# --- unsafe_kill ---------------------------------------------------------------------------------------------------

TRUE = ["pkill -f node", "sudo pkill x", "ls; killall Dock", "env A=1 nohup taskkill /IM x.exe",
        'taskkill /F /FI "IMAGENAME eq x.exe"', "x=$(pkill y)", "bash -c 'pkill y'", 'eval "killall z"',
        "kill -9 -1", "kill -- -1", "kill -TERM -1", "timeout 5 killall z", "xargs pkill",
        "Stop-Process -Name foo", "spps -Name foo", "Get-Process foo | Stop-Process",
        "bash -lc 'pkill node'", "sh -ec 'killall z'",
        "pwsh -Command \"Stop-Process -Name foo\"", "powershell -c 'pkill x'", "cmd /c taskkill /IM x.exe",
        "taskkill.exe /IM x.exe", "pkill.exe x", """bash -c "sh -c 'killall z'" """]
FALSE = ['echo "pkill foo"', 'git commit -m "kill -9 -1"', "grep -n killall notes.txt", "kill 12345",
         "cat <<'EOF'\npkill x\nEOF", "# pkill x", "Stop-Process -Id 123", "command -v pkill", "command -V killall", "bash -lc 'ls'",
         "cmd /c dir", 'rg "taskkill /IM"']


@pytest.mark.parametrize("cmd", TRUE)
def test_unsafe_kill_true(cmd):
    assert harness.unsafe_kill(cmd) is True


@pytest.mark.parametrize("cmd", FALSE)
def test_unsafe_kill_false(cmd):
    assert harness.unsafe_kill(cmd) is False


# --- mechanical ----------------------------------------------------------------------------------------------------

PLAN = """# Plan

## Task graph

```mermaid
flowchart LR
  T1[a] --> T3[c]
  T2[b] --> T3
  %% taskgraph
  T1 --> T3
  T2 --> T3
```

### T1 alpha
**Owns:** src/a.py
**Components:** 1
**LOC owned:** 80
**Tests:** fast
**Model:** haiku
**Kind:** mechanical

### T2 beta
**Owns:** src/b.py
**Components:** 1
**LOC owned:** 200
**Tests:** fast
**Model:** sonnet

### T3 gamma
**Owns:** src/c.py
**Components:** 2
**LOC owned:** 300
**Tests:** fast
**Model:** sonnet
"""
T0 = 1_000_000.0


def stamp_mechanical(sec):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(T0 + sec, timezone.utc).isoformat().replace("+00:00", "Z")


class Stream:
    def __init__(self):
        self.ev, self.n = [], 0
    def agent(self, aid, desc, sub, prompt, start, end, model, status="DONE", tools=2, out=100, note=True, text=None):
        tuid = f"toolu_{aid}"
        self.ev.append({"type": "assistant", "timestamp": stamp_mechanical(start), "message": {"id": f"c{aid}", "content": [
            {"type": "tool_use", "id": tuid, "name": "Agent", "input": {"description": desc, "subagent_type": sub}}]}})
        self.ev.append({"type": "system", "subtype": "task_started", "task_id": aid, "tool_use_id": tuid,
                        "description": desc, "subagent_type": sub, "prompt": prompt, "task_type": "local_agent"})
        for i in range(tools):
            self.n += 1
            self.ev.append({"type": "assistant", "parent_tool_use_id": tuid,
                            "timestamp": stamp_mechanical(start + (end - start) * (i + 1) / (tools + 1)),
                            "message": {"id": f"m{self.n}", "model": f"claude-{model}-5-5",
                                        "content": [{"type": "tool_use", "id": f"u{self.n}", "name": "Bash", "input": {"command": "x"}}],
                                        "usage": {"input_tokens": 10, "output_tokens": out, "cache_read_input_tokens": 1000,
                                                  "cache_creation_input_tokens": 500,
                                                  "cache_creation": {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": 500}}}})
        self.ev.append({"type": "assistant", "parent_tool_use_id": tuid, "timestamp": stamp_mechanical(end),
                        "message": {"id": f"f{aid}", "model": f"claude-{model}-5-5", "content": [{"type": "text", "text": f"Status: {status}"}],
                                    "usage": {"input_tokens": 1, "output_tokens": 5}}})
        if note:
            self.ev.append({"type": "system", "subtype": "task_notification", "task_id": aid, "tool_use_id": tuid, "status": "completed",
                            "handback_report": {"text": text or f"Status: {status}"}})


def run(tmp_path, t1_end=60.0, t2_end=100.0, t1_status="DONE", fix=False, kind_miss=False, text=None):
    plans = tmp_path / "docs" / "plans"
    plans.mkdir(parents=True)
    (plans / "p.md").write_text(PLAN, encoding="utf-8")
    s = Stream()
    s.agent("a1", "Implementer A (T1)", "superlite:implementer-haiku", "Task T1 alpha", 10, t1_end, "haiku", t1_status, tools=4, text=text)
    s.agent("a2", "Implementer B (T2)", "superlite:implementer", "Task T2 beta", 10, t2_end, "sonnet", tools=6)
    end1 = t1_end
    if fix:
        s.agent("f1", "Fix T1 alpha", "superlite:fixer-sonnet", "Fix finding F-T1-1 in src/a.py", t1_end + 1, t1_end + 21, "sonnet")
        end1 = t1_end + 21
    if kind_miss:
        sl = tmp_path / ".superlite"
        sl.mkdir()
        (sl / "incidents.jsonl").write_text(json.dumps({"kind": "assumption", "context": "kind-miss T1 red tests"}) + "\n")
    s.agent("a3", "Implementer C (T3)", "superlite:implementer", "Task T3 gamma", max(end1, t2_end) + 2, max(end1, t2_end) + 42, "sonnet")
    d = harness.dispatch_stats(s.ev, tmp_path)["dispatches"]
    tasks, block = harness.mechanical_score(tmp_path, s.ev, d)
    return {t["task"]: t for t in tasks}, block


def test_haiku_first_time_pass_tokens_cost_and_tools(tmp_path):
    t, block = run(tmp_path)
    h = t["T1"]
    assert h["model"] == "haiku" and h["kind"] == "mechanical" and h["dispatches"] == 1
    assert (h["start_s"], h["end_s"], h["duration_s"]) == (0.0, 50.0, 50.0)  # times are relative to the first event
    assert h["tool_calls"] == 4 and h["status"] == "DONE" and h["first_time_pass"] is True
    assert h["tokens"]["in"] == 4 * 10 + 1 and h["tokens"]["cache_read"] == 4000 and h["tokens"]["cache_write_1h"] == 2000
    haiku = harness.PRICES["haiku"]
    assert abs(h["cost_usd"] - (41 * haiku[0] + h["tokens"]["out"] * haiku[1] + 4000 * haiku[4] + 2000 * haiku[3])) < 1e-6
    assert h["rework_s"] == 0 and h["rework_cost"] == 0
    assert block["haiku"]["first_time_pass_rate"] == 1.0
    assert block["by_kind"]["mechanical"] == {"tasks": 1, "loc": 80, "task_share": 0.333, "loc_share": 0.138}
    assert block["plan_tasks"] == 3 and block["plan_mechanical"] == 1


# --- reviewer ------------------------------------------------------------------------------------------------------

def F(fp, line=1):
    return {"fp": fp, "file": "x.py", "line": line, "problem": "p" + fp, "quote": "q" + fp}


FOUND = {"a": [F("f1"), F("f2")], "b": [F("f2"), F("f3")]}
GRADES = {"f1": {"grade": "real", "serious": True}, "f2": {"grade": "real", "serious": False}, "f3": {"grade": "wrong", "serious": False}}
STATS = {"a": {"unverified": 0, "cost_usd": 1.0}, "b": {"unverified": 2, "cost_usd": 0.5}}


def test_score_example():
    assert re_.score(FOUND, GRADES, STATS) == {
        "a": {"real": 2, "serious": 1, "nit": 0, "wrong": 0, "ungraded": 0, "unverified": 0, "recall": 1.0, "precision": 1.0, "cost_usd": 1.0},
        "b": {"real": 1, "serious": 0, "nit": 0, "wrong": 1, "ungraded": 0, "unverified": 2, "recall": 0.5, "precision": 0.5, "cost_usd": 0.5},
    }


def test_pool_hides_variants_and_is_stable():
    out = re_.pool(FOUND)
    assert [e["fp"] for e in out] == ["f1", "f2", "f3"]
    assert all(set(e) == {"fp", "file", "line", "problem", "quote"} for e in out)
    assert re_.pool({"b": FOUND["b"], "a": FOUND["a"]}) == out


# --- routing -------------------------------------------------------------------------------------------------------

def sample(model, loc, ftp=True, **kw):
    s = {"source": "run", "model": model, "loc": loc, "components": 1, "tests": "fast", "hard_focus": False, "critical": None,
         "duration_s": 50.0, "cost_usd": 0.01, "tool_calls": 5, "ftp": ftp}
    return {**s, **kw}


def test_wilson_and_economics_break_even():
    assert re__routing.wilson_lower(0, 0) is None
    assert 0.69 < re__routing.wilson_lower(9, 9) < 0.72
    ab = lambda m, d, c, prime="full": sample(m, 80, source="ab:x:" + prime, duration_s=d, cost_usd=c, prime=prime)  # noqa: E731
    samples = [ab("sonnet", 72.0, 0.12)] * 3 + [ab("haiku", 82.0, 0.01)] * 40
    fixer = {"n": 4, "median_s": 100.0, "median_cost_usd": 0.1}
    e = re__routing.economics(samples, fixer)[0]
    v = e["vs_sonnet"]["full"]
    assert v["base_penalty_s"] == 10.0 and v["cost_saved_per_task_usd"] == 0.11
    # +30 s: 10 + (1-p)*100 <= 30  ->  p >= 0.8 ; +15 s: p >= 0.95 ; +60 s: p >= 0.5
    assert v["break_even_first_time_pass"] == {"+15s": 0.95, "+30s": 0.8, "+60s": 0.5}
    assert e["min_first_time_pass"] == 0.9 and e["decidable"] is True  # no slack info: overflow 110 s -> p >= 1 - 15/110
    roomy = re__routing.economics(samples, fixer, {"proxy_all_tasks": {"median_slack_s_of_off_path": 200.0}})[0]
    assert roomy["cost_break_even_first_time_pass"] == 0.476 and roomy["min_first_time_pass"] == 0.5
    assert re__routing.economics([sample("sonnet", 80)], fixer)[1]["decidable"] is False  # 101-150: no Haiku data
