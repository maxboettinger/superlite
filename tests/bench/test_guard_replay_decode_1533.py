"""Decode, drops, dedup and sample of the guard replay corpus (#1533, D1, D3, D7)."""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bench"))

from guard_replay import corpus, decode  # noqa: E402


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


def test_decode_research_bash():
    got = _entry(ev("research-bash", "not on the allowlist: touch x", role="research", worker="W2"))
    assert got.target == "not on the allowlist: touch x"
    assert got.segment_only is True
    assert got.fixture == corpus.fixture_for("research-bash", "research", "W2", "Bash", "touch x")
    assert got.id == corpus.entry_id("research-bash", "research", "Bash", "touch x")
    assert _entry(ev("research-bash", "not on the allowlist: touch x")).fixture.agent_id == "guard-replay-agent"
    assert decode.decode(ev("research-bash", "expands a value: touch $X")) == "other-reason"


def test_out_of_scope_and_permission():
    for hook, rule in (
        ("block-coordinator-edits", "guard-judge"),
        ("researcher-bash", "research-tools"),
        ("block-unsafe-kill", "shared-service"),
        ("rewrite-test-runs", "isolated-test-run"),
    ):
        assert decode.decode(ev(rule, "touch x", hook=hook)) == "out-of-scope"
    assert decode.decode(ev("worker-permission", "x", hook="deny-worker-permission")) == "permission"
    assert decode.decode(ev("kill-pattern", "pkill x", hook="researcher-bash")) == "out-of-scope"


def test_cut_200_bytes():
    assert decode.decode(ev("kill-pattern", "pkill " + "a" * 194)) == "cut-200"
    assert decode.decode(ev("kill-pattern", "pkill " + "é" * 97)) == "cut-200"
    _entry(ev("kill-pattern", "pkill " + "a" * 193))


def test_cut_heredoc():
    assert decode.decode(ev("kill-pattern", "pkill -f x; cat ")) == "cut-heredoc"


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


def test_missing_field():
    assert decode.decode(ev("worker-git", "git stash", role="fixer")) == "missing-field"
    assert decode.decode(ev("worker-ps", "ps aux")) == "missing-field"
    assert decode.decode(ev("kill-pattern", "pkill x", tool=None)) == "missing-field"
    assert decode.decode(ev("kill-pattern", "")) == "no-target"
    assert decode.decode(ev("kill-pattern", None)) == "no-target"


def test_extract_dedup_first_event():
    events = [
        ev("kill-pattern", "pkill -f x", worker="W2", t="2026-11-20T11:00:00.000Z"),
        ev("kill-pattern", "pkill -f x", worker="W1", t="2026-11-20T10:00:00.000Z"),
        ev("kill-pattern", "pkill -f x", t="2026-12-09T10:00:00.000Z"),
        {**ev("kill-pattern", "pkill -f y"), "kind": "review"},
        ev("kill-pattern", "pkill -f z", decision="allow"),
    ]
    entries, report = decode.extract(events)
    assert [e.fixture.worker for e in entries] == ["W1"]
    assert report == Counter(
        {("kill-pattern", "duplicate"): 1, ("kill-pattern", "outside-window"): 1, ("kill-pattern", "extracted"): 1}
    )


def test_extract_window_bounds_deny_and_causes():
    events = [
        ev("kill-pattern", "pkill a", t="2026-11-16T00:00:00.000Z"),
        ev("kill-pattern", "pkill b", t="2026-12-08T23:59:59.000Z", decision="deny"),
        ev("kill-pattern", "pkill c", t="2026-11-15T23:59:59.000Z"),
        ev("worker-permission", "x", hook="deny-worker-permission", decision="deny"),
    ]
    entries, report = decode.extract(events)
    assert [e.target for e in entries] == ["pkill a", "pkill b"]
    assert report == Counter(
        {
            ("kill-pattern", "extracted"): 2,
            ("kill-pattern", "outside-window"): 1,
            ("worker-permission", "permission"): 1,
        }
    )


def _entries(rule, n):
    return [_entry(ev(rule, f"{rule} {i}", worker="W1")) for i in range(n)]


def _research(n):
    return [_entry(ev("research-bash", f"not on the allowlist: touch f{i}")) for i in range(n)]


def test_sample_caps_and_seed():
    entries = _entries("kill-pattern", 70) + _entries("worker-git", 70) + _entries("worker-ps", 10)
    got = decode.sample(entries, seed=1)
    assert Counter(e.rule for e in got) == {"kill-pattern": 60, "worker-git": 60, "worker-ps": 10}
    ids = [e.id for e in got]
    assert ids == sorted(ids)
    assert [e.id for e in decode.sample(entries[::-1], seed=1)] == ids
    assert [e.id for e in decode.sample(entries, seed=2)] != ids


def test_sample_keeps_all_under_caps():
    entries = _entries("kill-pattern", 60) + _entries("worker-ps", 5)
    assert decode.sample(entries) == sorted(entries, key=lambda e: e.id)


def test_sample_total_cap():
    entries = _entries("kill-pattern", 70) + _research(70) + _entries("worker-git", 70)
    got = decode.sample(entries, per_rule=60, total=100)
    assert Counter(e.rule for e in got) == {"kill-pattern": 33, "research-bash": 33, "worker-git": 34}


def test_report_lines():
    report = Counter({("research-bash", "credential"): 1, ("kill-pattern", "cut-200"): 2})
    assert decode.report_lines(report) == ["kill-pattern cut-200: 2", "research-bash credential: 1"]


def test_event_files_and_read(tmp_path):
    for name in ("events.jsonl", "events.jsonl.1", "events.jsonl.3"):
        (tmp_path / name).write_text("", encoding="utf-8")
    assert decode.event_files(tmp_path) == [
        tmp_path / "events.jsonl",
        tmp_path / "events.jsonl.1",
        tmp_path / "events.jsonl.3",
    ]
    path = tmp_path / "events.jsonl"
    path.write_bytes(b'{"kind": "gate", "rule": "kill-pattern"}\n\nnot json\n[1]\n\xff\n')
    assert list(decode.read_events([path])) == [{"kind": "gate", "rule": "kill-pattern"}]
