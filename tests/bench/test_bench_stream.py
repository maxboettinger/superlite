"""bench_stream: nodes, calls, init fields, tool counts and flags from a stream-json text; no model runs."""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))
sys.path.insert(0, str(REPO / "bench"))

from tools.bench import bench_stream as bs  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures" / "stream_nested.trim.jsonl"
NESTED = FIX.read_text()
USAGE = {"input_tokens": 2, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 10,
         "cache_creation": {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": 10}, "output_tokens": 16}


def _t(sec: int) -> str:
    return f"2026-12-01T10:{sec // 60:02d}:{sec % 60:02d}Z"


def _use(sec: int, mid: str, tid: str, name: str, inp: dict) -> str:
    block = {"type": "tool_use", "id": tid, "name": name, "input": inp}
    return json.dumps({"type": "assistant", "timestamp": _t(sec), "parent_tool_use_id": None,
                       "message": {"id": mid, "content": [block], "usage": USAGE}})


def _res(sec: int, tid: str, body: str = "ok", err: bool = False) -> str:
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


def test_stream_output_null():
    _, calls, _ = bs.collect_stream(NESTED)
    u = calls["m1"].usage
    assert u.output is None and u.reasoning is None
    assert (u.fresh_input, u.cache_write_5m, u.cache_write_1h, u.cache_read) == (2, 0, 10, 100)


def test_init_session_id():
    _, _, init = bs.collect_stream(NESTED)
    assert init["session_id"] == "s1" and init["model"] == "claude-opus-5-5"


def test_calls_per_message_id():
    _, calls, _ = bs.collect_stream(NESTED)
    assert {m: c.node for m, c in calls.items()} == {"m1": "s1", "m2": "A1", "m3": "B1", "m4": "A1", "m5": "s1"}
    assert calls["m4"].seq == 1 and calls["m5"].seq == 1


def test_init_plugin_path():
    _, _, init = bs.collect_stream(NESTED)
    assert init["plugins"] == [{"name": "superlite", "path": "/p/superlite"}]


def test_tool_counts():
    text = _stream(_use(0, "m1", "t1", "Read", {"file_path": "a"}), _res(1, "t1"),
                   _use(2, "m2", "t2", "Read", {"file_path": "b"}), _res(3, "t2", "boom", err=True),
                   _use(4, "m3", "t3", "Glob", {"pattern": "*"}), _res(5, "t3"))
    (root,), _, _ = bs.collect_stream(text)
    assert (root.tool_calls, root.tool_errors, root.api_calls) == (3, 1, 3)


def test_redundant_call():
    same = [_use(0, "m1", "t1", "Read", {"file_path": "a"}), _res(1, "t1", "x"),
            _use(2, "m2", "t2", "Read", {"file_path": "a"}), _res(3, "t2", "x")]
    (root,), _, _ = bs.collect_stream(_stream(*same))
    assert root.redundant_calls == ["t2"]
    between = same[:2] + [_use(2, "m2", "e1", "Edit", {"file_path": "a"}), _res(3, "e1")] + [
        _use(4, "m3", "t2", "Read", {"file_path": "a"}), _res(5, "t2", "x")]
    (root,), _, _ = bs.collect_stream(_stream(*between))
    assert root.redundant_calls == []
    other = same[:3] + [_res(3, "t2", "y")]
    (root,), _, _ = bs.collect_stream(_stream(*other))
    assert root.redundant_calls == []


def test_stall_tool_gap():
    (root,), _, _ = bs.collect_stream(_stream(_use(0, "m1", "t1", "Bash", {"command": "x"}), _res(601, "t1")))
    assert root.stalls == ["t1"]
    (root,), _, _ = bs.collect_stream(_stream(_use(0, "m1", "t1", "Bash", {"command": "x"}), _res(599, "t1")))
    assert root.stalls == []


def test_stall_api_gap():
    long = _stream(_use(0, "m1", "t1", "Read", {}), _res(1, "t1"), _use(302, "m2", "t2", "Read", {}), _res(303, "t2"))
    (root,), _, _ = bs.collect_stream(long)
    assert root.stalls == ["t1"]
    short = _stream(_use(0, "m1", "t1", "Read", {}), _res(1, "t1"), _use(300, "m2", "t2", "Read", {}), _res(301, "t2"))
    (root,), _, _ = bs.collect_stream(short)
    assert root.stalls == []


def test_missing_result_is_crashed():
    (root,), _, _ = bs.collect_stream(_stream(_use(0, "m1", "t1", "Read", {})))
    assert root.status == "crashed"
    nodes, _, _ = bs.collect_stream(NESTED)
    assert nodes[0].status == "done"


def test_turns_from_result():
    nodes, _, _ = bs.collect_stream(NESTED.replace('"num_turns": 3', '"num_turns": 7'))
    assert nodes[0].turns == 7


def test_dispatch_stats_unchanged():
    import harness  # seam: the harness parser reads the same fixture

    events = [json.loads(line) for line in NESTED.splitlines()]
    stats = harness.dispatch_stats(events)
    assert [d["api_calls"] for d in stats["dispatches"]] == [2, 1]
    assert [d["description"] for d in stats["dispatches"]] == [None, None]


def test_deeply_nested_line_is_skipped():
    deep = "[" * 100000 + "]" * 100000
    nodes, _, _ = bs.collect_stream(_stream(deep, _use(0, "m1", "t1", "Read", {})))
    assert nodes[0].tool_calls == 1


def test_seq_zero_based_like_session():
    _, calls, _ = bs.collect_stream(NESTED)
    assert calls["m1"].seq == 0 and calls["m4"].seq == 1 and calls["m5"].seq == 1


def test_times_are_epoch_ms():
    nodes, _, _ = bs.collect_stream(NESTED)
    root = nodes[0]
    assert isinstance(root.sent, int) and isinstance(root.stopped, int)
    assert root.sent > 10**12 and root.stopped > 10**12
    assert root.stopped - root.sent == 35_000


def test_work_s_matches_span():
    from tools.bench import bench_rollup  # seam: rollup divides the ms span by 1000

    nodes, _, _ = bs.collect_stream(NESTED)
    assert bench_rollup.rollup(nodes, {}).work_s == 35.0


def test_root_launch_headless():
    nodes, _, _ = bs.collect_stream(NESTED)
    assert (nodes[0].role, nodes[0].launch) == ("root", "headless")
