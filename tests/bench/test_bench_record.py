"""bench_record: usage, node, checkpoint, trial and manifest records, JSON round trip and the scoring rule."""
import itertools
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_record as br  # noqa: E402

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


def test_weight_zero_passed_roundtrip():
    for passed in (True, False):
        rec = _trial(checkpoints=[_cp("A", True), br.Checkpoint("Q4", passed, 0, 0, False)])
        rec = _trial(checkpoints=rec.checkpoints, score=1.0, status="success")
        back = br.TrialRecord.from_json(rec.to_json())
        assert back.checkpoints[1].passed is passed
        assert (back.score, back.status) == (rec.score, rec.status) == br.score_trial(back.checkpoints, None)


def test_fraction_earned():
    cp = br.Checkpoint("T2", True, 2.0, 3, False)
    assert br.score_trial([cp], None) == (2 / 3, "partial")
    back = br.TrialRecord.from_json(_trial(checkpoints=[cp]).to_json())
    assert back.checkpoints[0].earned == 2.0 and back.checkpoints[0].possible == 3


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


def test_stamp_fields():
    data = json.loads(_trial().to_json())
    assert set(data["stamp"]) == {"plugin", "dirty", "models", "claude_code", "backend", "turn_limit", "time_limit_s"}
    assert "auth" not in data["stamp"] and "auth" not in data


def test_manifest_accepted_alarms():
    m = br.RunManifest(request={"tier": "release", "reps": 3}, stamp=dict(STAMP), verdicts={"t": "ok"}, accepted_alarms=["A3"])
    back = br.RunManifest.from_json(m.to_json())
    assert back == m and back.accepted_alarms == ["A3"]
    assert br.RunManifest.from_json(br.RunManifest(request={}, stamp={}).to_json()).accepted_alarms == []


def test_session_roundtrip():
    with_s = _trial(session=br.Usage(10, 0, 0, 5, 7, None))
    assert br.TrialRecord.from_json(with_s.to_json()) == with_s
    without = _trial(session=None)
    assert json.loads(without.to_json())["session"] is None
    assert br.TrialRecord.from_json(without.to_json()) == without


def test_meta_and_call():
    meta = br.TrialMeta("r1", ("route-build", 1, 1), dict(STAMP), None, None, "/checkout")
    assert meta.config_dir is None and meta.slot == ("route-build", 1, 1)
    assert br.Call("s1", 0, br.Usage(1, 2, 3, 4, 5, None)).usage.output == 5
