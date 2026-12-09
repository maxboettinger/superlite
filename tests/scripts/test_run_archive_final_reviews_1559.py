"""run_archive.keep_final_reviews: final-reviewer stops outlive `orchestrator end` for the final-review-check hook."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

from test_final_review_check import big, repo, run  # noqa: F401
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import orchestrator  # noqa: E402
import run_archive  # noqa: E402

FLEET = "fleet:superlite:final-reviewer"
LAUNCH = {"ev": "launch", "t": 1000, "agent_id": "W5", "type": FLEET}
SUB = {"ev": "stop", "t": 3000, "agent_id": "a1", "type": "superlite:final-reviewer"}
IMPL = {"ev": "stop", "t": 3500, "agent_id": "a2", "type": "superlite:implementer"}
W5 = {"ev": "stop", "t": 2000, "agent_id": "W5", "type": FLEET, "last": "Verdict: APPROVED"}


def put(sd, rel, *objs):
    p = Path(sd) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join((o if isinstance(o, str) else json.dumps(o)) + "\n" for o in objs))


def kept(sd):
    p = Path(sd) / run_archive.FINAL_REVIEWS
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def two(sd):
    put(sd, "metrics.jsonl", LAUNCH, SUB, IMPL)
    put(sd, "remote/W5/metrics.jsonl", W5)


def test_keeps_remote_and_local_reviewer_stops(tmp_path):
    two(tmp_path)
    assert run_archive.keep_final_reviews(tmp_path) == 2
    assert sorted(kept(tmp_path), key=lambda d: d["t"]) == [W5, SUB]


def test_fleet_stop_without_verdict_is_not_kept(tmp_path):
    put(tmp_path, "remote/W5/metrics.jsonl", {**W5, "last": "working"})
    assert run_archive.keep_final_reviews(tmp_path) == 0
    assert not (tmp_path / run_archive.FINAL_REVIEWS).exists()


def test_launch_only_creates_no_file(tmp_path):
    put(tmp_path, "metrics.jsonl", LAUNCH)
    assert run_archive.keep_final_reviews(tmp_path) == 0
    assert not (tmp_path / run_archive.FINAL_REVIEWS).exists()


def test_second_call_adds_nothing(tmp_path):
    two(tmp_path)
    assert run_archive.keep_final_reviews(tmp_path) == 2
    assert run_archive.keep_final_reviews(tmp_path) == 0
    assert len(kept(tmp_path)) == 2


def test_invalid_lines_are_skipped(tmp_path):
    put(tmp_path, "metrics.jsonl", "not json", "[]", SUB)
    assert run_archive.keep_final_reviews(tmp_path) == 1


def test_cap_keeps_newest_100(tmp_path):
    put(tmp_path, run_archive.FINAL_REVIEWS, *({**SUB, "t": i, "agent_id": f"k{i}"} for i in range(1, 101)))
    put(tmp_path, "metrics.jsonl", {**SUB, "t": 101, "agent_id": "k101"})
    assert run_archive.keep_final_reviews(tmp_path) == 1
    assert [d["t"] for d in kept(tmp_path)] == list(range(2, 102))


def test_unwritable_state_dir_returns_zero(tmp_path):
    f = tmp_path / "file"
    f.write_text("x")
    assert run_archive.keep_final_reviews(f / "sd") == 0


def test_end_keeps_verdict_before_moving_metrics(repo):
    sd = repo / ".superlite"
    put(sd, "stable.json", {})
    two(sd)
    orchestrator.end(sd)
    assert not (sd / "metrics.jsonl").exists()
    assert len(kept(sd)) == 2


def test_end_then_hook_is_silent(repo):
    big(repo)
    sd = repo / ".superlite"
    put(sd, "stable.json", {})
    put(sd, "metrics.jsonl", LAUNCH)
    put(sd, "remote/W5/metrics.jsonl", {**W5, "t": int(time.time() * 1000) + 5000})
    orchestrator.end(sd)
    import shutil
    shutil.rmtree(sd / "remote", ignore_errors=True)
    r = run(repo)
    assert r.returncode == 0 and r.stdout == ""
