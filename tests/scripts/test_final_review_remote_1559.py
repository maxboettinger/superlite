import json
import time
from pathlib import Path

import pytest

from helpers.workflow import big, commit_files, final_review_check_git as git, repo, final_review_check_run as run  # noqa: F401

OLD = int((time.time() - 3600) * 1000)
FLEET = "fleet:superlite:final-reviewer"


def new():
    return int(time.time() * 1000) + 5000


def rec(t=None, typ=FLEET, last="Verdict: APPROVED, 0 findings", ev="stop", compact=False, branch=None, **extra):
    d = {"ev": ev, "t": new() if t is None else t, "agent_id": "W5", "type": typ}
    if last is not None:
        d["last"] = last
    d.update(extra)
    if branch is not None:
        d["branch"] = branch
    return json.dumps(d, separators=(",", ":")) if compact else json.dumps(d)


def put(repo, rel, *lines):
    p = Path(repo) / ".superlite" / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(x + "\n" for x in lines))


def silent(repo):
    r = run(repo)
    assert r.returncode == 0
    warned = Path(repo) / ".superlite" / "final-review-warned"
    return r.stdout == "" and not (warned.exists() and "feat" in warned.read_text())


def blocked(repo):
    r = run(repo)
    return r.returncode == 0 and r.stdout != "" and json.loads(r.stdout)["decision"] == "block"


def test_remote_mirror_stop_with_verdict_is_silent(repo):
    big(repo)
    put(repo, "metrics.jsonl", rec(OLD, ev="launch", last=None))
    put(repo, "remote/W5/metrics.jsonl", rec())
    assert silent(repo)


def test_remote_mirror_compact_form_is_silent(repo):
    big(repo)
    put(repo, "remote/W2/metrics.jsonl", rec(compact=True))
    assert silent(repo)


def test_remote_mirror_stop_without_verdict_blocks(repo):
    big(repo)
    put(repo, "remote/W5/metrics.jsonl", rec(last="still working"))
    assert blocked(repo)


def test_second_mirror_folder_counts(repo):
    big(repo)
    put(repo, "remote/W1/metrics.jsonl", rec(typ="fleet:superlite:implementer"))
    put(repo, "remote/W7/metrics.jsonl", rec())
    assert silent(repo)


def test_kept_file_counts_without_metrics(repo):
    big(repo)
    put(repo, "final-reviews.jsonl", rec(typ="superlite:final-reviewer", last=None, branch="feat"))
    assert silent(repo)


def test_kept_fleet_line_needs_verdict(repo):
    big(repo)
    put(repo, "final-reviews.jsonl", rec(last="no verdict here", branch="feat"))
    assert blocked(repo)


def test_old_stop_in_every_file_blocks(repo):
    big(repo)
    put(repo, "metrics.jsonl", rec(OLD))
    put(repo, "final-reviews.jsonl", rec(OLD, branch="feat"))
    put(repo, "remote/W5/metrics.jsonl", rec(OLD))
    assert blocked(repo)


def test_remote_folder_without_metrics_blocks(repo):
    big(repo)
    (Path(repo) / ".superlite" / "remote" / "W3").mkdir(parents=True)
    put(repo, "remote/stray.jsonl", rec())
    assert blocked(repo)


def test_kept_line_of_another_branch_blocks(repo):
    big(repo)
    put(repo, "final-reviews.jsonl", rec(branch="other"))
    assert blocked(repo)


def test_kept_line_without_branch_blocks(repo):
    big(repo)
    put(repo, "final-reviews.jsonl", rec())
    assert blocked(repo)


def test_kept_line_of_this_branch_compact_form_is_silent(repo):
    big(repo)
    put(repo, "final-reviews.jsonl", rec(compact=True, branch="feat"))
    assert silent(repo)


def test_kept_line_branch_with_quote_is_matched(repo):
    git(repo, "switch", "-c", 'fe"at')
    big(repo)
    put(repo, "final-reviews.jsonl", rec(branch='fe"at'))
    assert run(repo).stdout == ""


def test_subagent_launch_line_does_not_count(repo):
    big(repo)
    put(repo, "metrics.jsonl", rec(typ="superlite:final-reviewer", ev="launch", last=None, agent_id="a1"))
    assert blocked(repo)


def test_verdict_outside_last_does_not_count(repo):
    big(repo)
    put(repo, "remote/W5/metrics.jsonl", rec(last="working", transcript="/t/Verdict:/x.jsonl"))
    assert blocked(repo)
    (Path(repo) / ".superlite" / "final-review-warned").unlink()  # one block per branch
    put(repo, "remote/W5/metrics.jsonl", rec(transcript="/t/Verdict:/x.jsonl", last="working", compact=True))
    assert blocked(repo)


def test_end_written_kept_line_is_silent(repo):
    import shutil
    import sys
    from helpers import SCRIPTS
    sys.path.insert(0, str(SCRIPTS))
    import run_archive
    big(repo)
    put(repo, "remote/W5/metrics.jsonl", rec())
    assert run_archive.keep_final_reviews(repo / ".superlite", "feat") == 1
    shutil.rmtree(repo / ".superlite" / "remote")
    assert silent(repo)


def test_default_time_is_taken_at_call_time(monkeypatch):
    later = time.time() + 60
    monkeypatch.setattr(time, "time", lambda: later)
    assert json.loads(rec())["t"] > later * 1000
