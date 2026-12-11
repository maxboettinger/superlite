"""bench_usage: per-message-id usage with nullable buckets and session totals from `result.modelUsage`."""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_usage as bu  # noqa: E402
from tools.bench.bench_record import Usage  # noqa: E402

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


def test_largest_snapshot_wins_any_order():
    text = "\n".join([_ev("m1", {**FULL, "output_tokens": 410}), _ev("m1", {**FULL, "output_tokens": 3})])
    assert bu.parse_usage_lines(text)["m1"].output == 410


def test_unsplit_cache_write():
    text = _ev("m1", {"input_tokens": 1, "cache_creation_input_tokens": 50, "cache_read_input_tokens": 0, "output_tokens": 2})
    got = bu.parse_usage_lines(text)["m1"]
    assert (got.cache_write_5m, got.cache_write_1h) == (50, 0)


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


def test_missing_then_reported_keeps_value():
    text = "\n".join([_ev("m1", {"output_tokens": 2}), _ev("m1", {"output_tokens": 2, "cache_read_input_tokens": 7})])
    assert bu.parse_usage_lines(text)["m1"].cache_read == 7


def test_reasoning_subset():
    got = bu.parse_usage_lines(_ev("m1", {**FULL, "output_tokens_details": {"thinking_tokens": 30}}))["m1"]
    assert got.reasoning == 30
    assert got.output == 5


def test_no_char_estimate():
    text = "\n".join([
        json.dumps({"type": "assistant", "message": {"id": "m1", "content": [{"type": "text", "text": "x" * 4000}]}}),
        json.dumps({"type": "assistant", "message": {"id": "m2", "content": [{"type": "thinking", "thinking": "y" * 900}],
                                                     "usage": {"output_tokens": 4}}}),
        "not json", "", "[1, 2]",
    ])
    got = bu.parse_usage_lines(text)
    assert set(got) == {"m2"}
    assert got["m2"].reasoning is None
    assert got["m2"].output == 4


def test_transcript_lines():
    line = {"parentUuid": "p", "isSidechain": False, "type": "assistant", "uuid": "u1", "sessionId": "s1",
            "timestamp": "2026-12-09T10:00:00.000Z",
            "message": {"id": "msg_01", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
                        "content": [{"type": "text", "text": "hi"}], "usage": {**FULL, "output_tokens_details": {"thinking_tokens": 3}}}}
    stream = {"type": "assistant", "parent_tool_use_id": None, "session_id": "s1",
              "message": {"id": "msg_01", "model": "claude-opus-5-5", "content": [{"type": "text", "text": "hi"}],
                          "usage": {**FULL, "output_tokens_details": {"thinking_tokens": 3}}}}
    a = bu.parse_usage_lines(json.dumps(line))
    b = bu.parse_usage_lines(json.dumps(stream))
    assert a == b == {"msg_01": Usage(fresh_input=1, cache_write_5m=2, cache_write_1h=3, cache_read=4, output=5, reasoning=3)}


def test_session_totals_two_sessions():
    text = "\n".join([_res("a", {"opus": {"outputTokens": 10}}), _res("a", {"opus": {"outputTokens": 30}}),
                      _res("b", {"opus": {"outputTokens": 5}})])
    got = bu.session_totals(text)
    assert got is not None
    assert got.output == 35


def test_no_result_none():
    assert bu.session_totals(_ev("m1", FULL)) is None
    assert bu.session_totals("") is None


def test_totals_from_model_usage():
    text = _res("s1", {"claude-opus-5-5": {"outputTokens": 1601}, "claude-haiku-5-5": {"outputTokens": 9}},
                usage={"output_tokens": 1244})
    got = bu.session_totals(text)
    assert got is not None
    assert got.output == 1610


def test_totals_bucket_mapping():
    mu = {"opus": {"inputTokens": 12, "cacheCreationEphemeral5mInputTokens": 25128, "cacheCreationEphemeral1hInputTokens": 18732,
                   "cacheReadInputTokens": 119149, "outputTokens": 1601, "thinkingTokens": 175, "costUSD": 1.5}}
    got = bu.session_totals(_res("s1", mu))
    assert got == Usage(fresh_input=12, cache_write_5m=25128, cache_write_1h=18732, cache_read=119149, output=1601, reasoning=175)
    unsplit = bu.session_totals(_res("s1", {"opus": {"inputTokens": 1, "cacheCreationInputTokens": 50, "cacheReadInputTokens": 0,
                                                     "outputTokens": 2}}))
    assert unsplit is not None
    assert (unsplit.cache_write_5m, unsplit.cache_write_1h) == (50, 0)
    assert unsplit.reasoning is None


def test_deeply_nested_line_is_skipped():
    deep = "[" * 100000 + "]" * 100000
    text = "\n".join([deep, _ev("m1", FULL), _res("s1", {"opus": {"outputTokens": 7}}), deep])
    assert set(bu.parse_usage_lines(text)) == {"m1"}
    got = bu.session_totals(text)
    assert got is not None
    assert got.output == 7
