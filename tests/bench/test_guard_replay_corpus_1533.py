"""Guard replay corpus types and file helpers (#1533, D1)."""

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bench"))

from guard_replay import corpus  # noqa: E402


def test_scored_rules():
    assert corpus.SCORED == {
        "research-bash": "researcher-bash",
        "kill-pattern": "block-unsafe-kill",
        "worker-git": "block-unsafe-kill",
        "worker-ps": "block-unsafe-kill",
    }
    assert (corpus.ROOT / "hooks" / "hooks.json").exists()
    assert corpus.DEFAULT_DIR == Path.home() / ".superlite" / "hillclimb" / "guard"


def test_entry_id_stable():
    got = corpus.entry_id("kill-pattern", None, "Bash", "pkill x")
    blob = json.dumps(["kill-pattern", None, "Bash", "pkill x"]).encode()
    assert got == hashlib.sha256(blob).hexdigest()[:16]
    assert len(got) == 16
    assert set(got) <= set("0123456789abcdef")
    assert got != corpus.entry_id("kill-pattern", "lead", "Bash", "pkill x")


def test_fixture_for():
    assert corpus.fixture_for("research-bash", None, None, "Bash", "touch x") == corpus.Fixture(
        tool="Bash",
        command="touch x",
        role=None,
        worker=None,
        agent_type="superlite:researcher",
        agent_id="guard-replay-agent",
    )
    assert corpus.fixture_for("worker-ps", "implementer", "W3", "Bash", "ps aux") == corpus.Fixture(
        tool="Bash",
        command="ps aux",
        role="implementer",
        worker="W3",
        agent_type=None,
        agent_id=None,
    )
    research = corpus.fixture_for("research-bash", "research", "W2", "Bash", "touch x")
    assert research.agent_type == "superlite:researcher"
    assert research.agent_id is None


def test_outcome_properties():
    refusal = corpus.Refusal("block-unsafe-kill", "kill-pattern", "pkill -f x")
    blocked = corpus.Outcome(
        runs=(corpus.HookRun("block-unsafe-kill", 2, 12.0, True, None),), refusals=(refusal,)
    )
    assert blocked.refused is True
    assert blocked.crash is None
    mixed = corpus.Outcome(
        runs=(
            corpus.HookRun("a", 0, 1.0, False, None),
            corpus.HookRun("b", 1, 1.0, False, "first"),
            corpus.HookRun("c", 1, 1.0, False, "second"),
        ),
        refusals=(),
    )
    assert mixed.refused is False
    assert mixed.crash == "first"
    later = corpus.Outcome(
        runs=(
            corpus.HookRun("a", 0, 1.0, False, None),
            corpus.HookRun("b", 2, 1.0, True, None),
        ),
        refusals=(),
    )
    assert later.refused is True


def test_row_round_trip():
    entry = corpus.Entry(
        id="0123456789abcdef",
        rule="research-bash",
        hook="researcher-bash",
        target="touch x",
        segment_only=True,
        fixture=corpus.fixture_for("research-bash", None, None, "Bash", "touch x"),
    )
    row = corpus.entry_to_row(entry)
    assert set(row) == {"id", "rule", "hook", "target", "segment_only", "fixture"}
    assert corpus.entry_from_row(json.loads(json.dumps(row))) == entry


def test_jsonl_round_trip(tmp_path):
    path = tmp_path / "a" / "b" / "rows.jsonl"
    rows = [{"text": "é", "n": 1}, {"text": "x", "n": 2}]
    corpus.write_jsonl(path, rows)
    assert corpus.read_jsonl(path) == rows
    assert "é" in path.read_text(encoding="utf-8")
    assert list(path.parent.glob("*.tmp")) == []
    path.write_text('\n{"n": 1}\n\n   \n{"n": 2}\n', encoding="utf-8")
    assert corpus.read_jsonl(path) == [{"n": 1}, {"n": 2}]
