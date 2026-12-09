import json
import time
from pathlib import Path

import pytest

from test_final_review_check import big, commit_files, git, repo, run  # noqa: F401

NEW = int(time.time() * 1000) + 5000
OLD = int((time.time() - 3600) * 1000)
FLEET = "fleet:superlite:final-reviewer"


def rec(t=NEW, typ=FLEET, last="Verdict: APPROVED, 0 findings", ev="stop", compact=False):
    d = {"ev": ev, "t": t, "agent_id": "W5", "type": typ}
    if last is not None:
        d["last"] = last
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
    put(repo, "final-reviews.jsonl", rec(typ="superlite:final-reviewer", last=None))
    assert silent(repo)


def test_kept_fleet_line_needs_verdict(repo):
    big(repo)
    put(repo, "final-reviews.jsonl", rec(last="no verdict here"))
    assert blocked(repo)


def test_old_stop_in_every_file_blocks(repo):
    big(repo)
    put(repo, "metrics.jsonl", rec(OLD))
    put(repo, "final-reviews.jsonl", rec(OLD))
    put(repo, "remote/W5/metrics.jsonl", rec(OLD))
    assert blocked(repo)


def test_remote_folder_without_metrics_blocks(repo):
    big(repo)
    (Path(repo) / ".superlite" / "remote" / "W3").mkdir(parents=True)
    put(repo, "remote/stray.jsonl", rec())
    assert blocked(repo)
