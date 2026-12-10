"""run_archive.keep_final_reviews: final-reviewer stops outlive `orchestrator end` for the final-review-check hook."""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest

from helpers.workflow import big, final_review_check_git as git, repo, final_review_check_run as run  # noqa: F401
from helpers import SCRIPTS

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
    assert sorted(kept(tmp_path), key=lambda d: d["t"]) == [{**W5, "branch": ""}, {**SUB, "branch": ""}]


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


def test_kept_lines_carry_branch(tmp_path):
    two(tmp_path)
    assert run_archive.keep_final_reviews(tmp_path, "feat") == 2
    assert [d["branch"] for d in kept(tmp_path)] == ["feat", "feat"]
    assert run_archive.keep_final_reviews(tmp_path, "other") == 0


def test_unicode_branch_is_written_raw(tmp_path):
    put(tmp_path, "metrics.jsonl", SUB)
    assert run_archive.keep_final_reviews(tmp_path, "fix/\u00fc") == 1
    assert '"branch": "fix/\u00fc"' in (tmp_path / run_archive.FINAL_REVIEWS).read_text(encoding="utf-8")


def test_malformed_objects_are_skipped(tmp_path):
    bad = [{**SUB, "agent_id": ["x"]}, {**SUB, "t": "5"}, {**SUB, "t": True}, {**SUB, "type": 7}]
    put(tmp_path, "metrics.jsonl", *bad, SUB)
    assert run_archive.keep_final_reviews(tmp_path) == 1
    put(tmp_path, run_archive.FINAL_REVIEWS, *bad, {**SUB, "agent_id": "k"})
    put(tmp_path, "metrics.jsonl", {**SUB, "agent_id": "n"})
    assert run_archive.keep_final_reviews(tmp_path) == 1


def test_failed_write_returns_zero_and_end_completes(repo):
    sd = repo / ".superlite"
    put(sd, "stable.json", {})
    put(sd, "metrics.jsonl", SUB)
    (sd / run_archive.FINAL_REVIEWS).mkdir()
    assert run_archive.keep_final_reviews(sd, "feat") == 0
    assert "run ended" in orchestrator.end(sd)


def test_end_keeps_verdict_when_metrics_goes_to_leftovers(repo):
    sd = repo / ".superlite"
    put(sd, "stable.json", {})
    put(sd, "orchestrator.json", {"mode": "ai", "time": datetime.now().isoformat(timespec="seconds")})
    put(sd, "metrics.jsonl", W5)
    t = time.time() - 60
    os.utime(sd / "metrics.jsonl", (t, t))
    orchestrator.end(sd)
    assert not (sd / "metrics.jsonl").exists()
    assert list((sd / "runs").glob("*/leftovers/metrics.jsonl"))
    assert kept(sd) == [{**W5, "branch": "feat"}]


def test_end_passes_the_branch(repo):
    sd = repo / ".superlite"
    put(sd, "stable.json", {})
    two(sd)
    orchestrator.end(sd)
    assert {d["branch"] for d in kept(sd)} == {"feat"}
    assert json.loads(next((sd / "runs").glob("*/run.json")).read_text())["branch"] == "feat"


def test_keep_review_appends_collected_line(tmp_path):
    before = int(time.time() * 1000)
    assert run_archive.keep_review(tmp_path, "W8", "APPROVED", "feat") is True
    [d] = kept(tmp_path)
    assert d["t"] >= before
    assert {**d, "t": 0} == {"ev": "stop", "t": 0, "agent_id": "W8", "type": FLEET,
                             "last": "Verdict: APPROVED (collected by fleet wait)", "branch": "feat"}
    (tmp_path / "x").write_text("")
    assert run_archive.keep_review(tmp_path / "x" / "sd", "W8", "APPROVED", "feat") is False


def test_branch_of_detached_is_empty(repo):
    sd = repo / ".superlite"
    sd.mkdir()
    assert run_archive.branch_of(sd) == "feat"
    git(repo, "checkout", "--detach")
    assert run_archive.branch_of(sd) == ""


def test_end_archives_remote_mirrors_and_other_branch_stays_blocked(repo):
    sd = repo / ".superlite"
    put(sd, "stable.json", {})
    put(sd, "metrics.jsonl", LAUNCH)
    put(sd, "remote/W5/metrics.jsonl", {**W5, "t": int(time.time() * 1000) + 5000})
    orchestrator.end(sd)
    assert not (sd / "remote").exists()
    assert list((sd / "runs").glob("*/remote/W5/metrics.jsonl"))
    git(repo, "switch", "-c", "other")
    big(repo)
    put(sd, "stable.json", {})
    orchestrator.end(sd)
    assert [d for d in kept(sd) if d["branch"] == "other"] == []
    r = run(repo)
    assert r.returncode == 0 and json.loads(r.stdout)["decision"] == "block"


def raw(o):
    return json.dumps(o, ensure_ascii=False)


def test_line_separator_inside_a_verdict_is_kept_once(tmp_path):
    row = {**W5, "last": "Verdict: APPROVED   note"}
    put(tmp_path, "metrics.jsonl", raw(row))
    assert run_archive.keep_final_reviews(tmp_path) == 1
    assert run_archive.keep_final_reviews(tmp_path) == 0
    text = (tmp_path / run_archive.FINAL_REVIEWS).read_text(encoding="utf-8")
    assert [json.loads(x) for x in text.split("\n") if x] == [{**row, "branch": ""}]


def test_deeply_nested_row_does_not_stop_the_scan(tmp_path):
    put(tmp_path, "metrics.jsonl", "[" * 100000 + "]" * 100000, SUB)
    assert run_archive.keep_final_reviews(tmp_path) == 1


def test_fleet_stop_with_object_last_is_not_kept(tmp_path):
    put(tmp_path, "remote/W5/metrics.jsonl", {**W5, "last": {"x": "Verdict: APPROVED"}})
    assert run_archive.keep_final_reviews(tmp_path) == 0


def test_writers_lock_a_stable_sidecar(tmp_path, monkeypatch):
    seen = []
    real = run_archive.jsonfile.locked

    def spy(path):
        seen.append(Path(path))
        return real(path)

    monkeypatch.setattr(run_archive.jsonfile, "locked", spy)
    put(tmp_path, "metrics.jsonl", SUB)
    assert run_archive.keep_final_reviews(tmp_path) == 1
    assert run_archive.keep_review(tmp_path, "W8", "APPROVED", "feat") is True
    assert seen == [tmp_path / "final-reviews.lock"] * 2


def test_concurrent_writers_at_the_cap_keep_both_lines(tmp_path):
    import threading
    put(tmp_path, run_archive.FINAL_REVIEWS, *({**SUB, "t": i, "agent_id": f"k{i}"} for i in range(1, 101)))
    ts = [threading.Thread(target=run_archive.keep_review, args=(tmp_path, f"N{i}", "APPROVED", "feat")) for i in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    ids = {d["agent_id"] for d in kept(tmp_path)}
    assert len(kept(tmp_path)) == 100 and {f"N{i}" for i in range(6)} <= ids


def test_branch_of_private_state_folder_uses_the_launch_checkout(repo, tmp_path_factory, monkeypatch):
    sd = tmp_path_factory.mktemp("priv") / ".superlite"
    sd.mkdir()
    monkeypatch.setattr(sys.modules["state"], "private", lambda p: True)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo))
    assert run_archive.branch_of(sd) == "feat"


def test_end_keeps_the_launch_checkout_branch_for_a_private_state_folder(repo, tmp_path_factory, monkeypatch):
    sd = tmp_path_factory.mktemp("priv") / ".superlite"
    sd.mkdir()
    monkeypatch.setattr(sys.modules["state"], "private", lambda p: True)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo))
    put(sd, "stable.json", {})
    two(sd)
    orchestrator.end(sd)
    lines = kept(sd)
    assert len(lines) == 2 and {d["branch"] for d in lines} == {"feat"}
