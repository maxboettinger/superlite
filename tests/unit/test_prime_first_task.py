"""#1962: a fresh in-process implementer gets the prime path and its first task in one message, with no READY turn.
Fleet transports still send a prime-only handshake, so the prime and the agent prompts keep READY for that case only."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from superlite.metrics import usage
from superlite.workflow import build_prime as bp

ROOT = Path(__file__).resolve().parents[2]
SDD = ROOT / "skills" / "subagent-driven-development" / "SKILL.md"
IMPLEMENTERS = ("implementer.md", "implementer-opus.md", "implementer-haiku.md")
PRIME_RULE = "- Do the task that follows this prime in your first message. A message that asks only for READY: reply READY, then wait for your task."


def _sdd() -> str:
    return SDD.read_text(encoding="utf-8")


def test_sdd_step2_sends_the_prime_path_and_the_task_in_one_message():
    step2 = next(ln for ln in _sdd().splitlines() if ln.startswith("2. Per line:"))
    assert 'one message: "Read <abs>/.superlite/prime.md, then do this task:"' in step2
    assert "then the task message (step 3)" in step2 and "never paste the prime" in step2
    assert "READY" not in step2


def test_sdd_loop_diagram_has_no_ready_turn():
    assert "-- READY -->" not in _sdd()


@pytest.mark.parametrize("pre", [bp.PREAMBLE, bp.PREAMBLE_SLIM, bp.PREAMBLE_MINI])
def test_each_prime_does_the_task_and_keeps_ready_for_a_prime_only_message(pre):
    assert pre.splitlines().count(PRIME_RULE) == 1
    assert "Reply READY after reading this prime" not in pre and "after you reply READY" not in pre


def test_slim_intro_names_both_ways_the_task_arrives():
    assert "your task comes in the message that names this prime, or after a READY handshake." in bp.PREAMBLE_SLIM


@pytest.mark.parametrize("name", IMPLEMENTERS)
def test_implementer_does_its_first_task_with_the_prime(name):
    text = (ROOT / "agents" / name).read_text(encoding="utf-8")
    desc = re.search(r"^description: (.*)$", text, re.M).group(1)
    assert "(READY)" not in desc and "first task in one message" in desc
    assert "Read the prime in full, then do the task." in text
    assert "A message that asks only for READY (a fleet start): reply exactly READY and nothing else" in text
    assert "relevance poll" not in text


def test_a_combined_message_hands_over_its_task():
    msg = "Read /work/app/.superlite/prime.md, then do this task:\n\nTask T4 parser.\n\nSUPERLITE=/work/superlite"
    assert usage.handover(msg) == ["T4"]


@pytest.mark.parametrize("tier,prime,usage_on,want", [
    ("sonnet", "prime.md", True, 32.0),        # first context 30k + prime 2k
    ("haiku", "prime-haiku.md", True, 32.0),   # haiku reads its own prime
    ("haiku", "prime.md", True, 30.0),         # no prime-haiku.md: first context alone
    ("sonnet", None, True, 30.0),              # no prime: first context alone
    ("sonnet", "prime.md", False, None),       # no usage anywhere: the baseline stays unset
])
def test_sync_baseline_without_a_ready_turn_is_the_first_context_plus_the_prime(tmp_path, tier, prime, usage_on, want):
    """A combined first message has no READY reply: the baseline is the first assistant record's context plus the prime it reads."""
    import json
    from superlite.orchestrator import pool
    sd = tmp_path / ".superlite"
    sd.mkdir()
    if prime:
        (sd / prime).write_text("p" * 8000, encoding="utf-8")  # 2.0k
    tr = tmp_path / "agent-a1.jsonl"

    def asst(content, k):
        msg = {"role": "assistant", "content": content}
        if usage_on:
            msg["usage"] = {"input_tokens": 3, "cache_read_input_tokens": k * 1000 - 3}
        return {"type": "assistant", "message": msg}
    rows = [{"type": "user", "message": {"role": "user", "content": "Read /x/.superlite/prime.md, then do this task:\n\nTask T1 parser."}},
            asst([{"type": "tool_use", "id": "u1", "name": "Read", "input": {}}], 30),
            asst([{"type": "text", "text": "Status: DONE"}], 55)]
    tr.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    (sd / "metrics.jsonl").write_text(json.dumps({"ev": "stop", "t": 1000, "agent_id": "a1", "type": "superlite:implementer",
                                                  "transcript": str(tr), "last": "DONE"}) + "\n", encoding="utf-8")
    data = {"agents": [{"id": "a1", "tier": tier, "tasks": ["T1"], "files": [], "context_k": 20, "idle_min": 0, "busy": False}]}
    pool.sync(data, sd, 2000)
    ag = data["agents"][0]
    assert ag.get("baseline_k") == want and ag["context_k"] == (55.0 if usage_on else 20)
