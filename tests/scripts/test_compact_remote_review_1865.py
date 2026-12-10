"""The inline block reads a final reviewer's verdict from remote mirrors and final-reviews.jsonl (#1865)."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "subagent-driven-development" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import compact_text  # noqa: E402
from test_compact_inline_1573 import AT, _git, _sd, _stop, _utc, _wt  # noqa: E402

APPROVED = f"final review: approved at {_utc(AT + 60)}"
OWED = f"final review: owed, no superlite:final-reviewer approved since {_utc(AT)}"


def _remote(folder, t_s, last="Verdict: APPROVED"):
    d = folder / "remote" / "W3"
    d.mkdir(parents=True, exist_ok=True)
    _stop(d / "metrics.jsonl", t_s, "fleet:superlite:final-reviewer", last)


def _kept(sd, branch):
    e = {"ev": "stop", "t": (AT + 60) * 1000, "type": "superlite:final-reviewer", "last": "Verdict: APPROVED"}
    if branch is not None:
        e["branch"] = branch
    (sd / "final-reviews.jsonl").write_text(json.dumps(e) + "\n", encoding="utf-8")


def test_remote_mirror_approves(tmp_path):
    sd = _sd(tmp_path, link=False)
    _remote(sd, AT + 60)
    assert compact_text.review_lines(sd) == ["final review: approved at 2025-12-08 05:01 UTC"]
    assert compact_text.inline_lines(sd)[-1] == "final review: approved at 2025-12-08 05:01 UTC"


def test_kept_verdict_on_branch_approves(tmp_path):
    sd = _sd(tmp_path, w2=_wt(tmp_path))
    _kept(sd, "superlite/foo")
    assert compact_text.review_lines(sd) == [APPROVED]


def test_kept_verdict_other_branch_owed(tmp_path):
    sd = _sd(tmp_path, w2=_wt(tmp_path))
    _kept(sd, "other")
    assert compact_text.review_lines(sd)[0] == OWED


def test_kept_verdict_without_branch_owed(tmp_path):
    sd = _sd(tmp_path, w2=_wt(tmp_path))
    _kept(sd, None)
    assert compact_text.review_lines(sd)[0] == OWED


def test_kept_verdict_without_worktree_uses_parent_branch(tmp_path):
    sd = _wt(tmp_path) / ".superlite-state"
    sd.mkdir()
    (sd / "inline-flow.json").write_text(json.dumps({"flow": "tdd", "at": AT}), encoding="utf-8")
    _kept(sd, "superlite/foo")
    assert compact_text.review_lines(sd) == [APPROVED]


def test_remote_stop_before_start_owed(tmp_path):
    sd = _sd(tmp_path, link=False)
    _remote(sd, AT - 60)
    assert compact_text.review_lines(sd)[0] == OWED


def test_worktree_remote_mirror_approves(tmp_path):
    w2 = _wt(tmp_path)
    sd = _sd(tmp_path, w2=w2)
    _remote(w2 / ".superlite", AT + 60)
    assert compact_text.review_lines(sd) == [APPROVED]


def test_changes_requested_from_remote(tmp_path):
    sd = _sd(tmp_path, link=False)
    _remote(sd, AT + 60, "Verdict: CHANGES_REQUESTED")
    assert compact_text.review_lines(sd)[0] == (f"final review: owed, the superlite:final-reviewer at {_utc(AT + 60)} "
                                              "requested changes")


def test_review_lines_examples(tmp_path):
    none = tmp_path / "none"
    none.mkdir()
    assert compact_text.review_lines(_sd(none, flow=None, link=False)) == []
    owed = tmp_path / "owed"
    owed.mkdir()
    assert compact_text.review_lines(_sd(owed, link=False)) == [
        "final review: owed, no superlite:final-reviewer approved since 2025-12-08 05:00 UTC",
        "next: before a commit to the default branch, a push or a ship: save the design as .superlite/design.md, run sl "
        "plan_tools packet --inline --spec .superlite/design.md --base <start-sha>, then a fresh superlite:final-reviewer "
        "(a trivial change: say so and skip it)"]
    small = tmp_path / "small"
    small.mkdir()
    assert compact_text.review_lines(_sd(small, flow="small", link=False)) == [
        "review: small flow: one superlite:package-reviewer on the diff closes it; a build that grew into a feature owes a "
        "fresh superlite:final-reviewer instead"]


def test_inline_lines_ends_with_review_lines(tmp_path):
    sd = _sd(tmp_path, w2=_wt(tmp_path))
    lines = compact_text.review_lines(sd)
    assert lines
    assert compact_text.inline_lines(sd)[-len(lines):] == lines


@pytest.mark.parametrize("where", ["private", "nested"])
def test_kept_verdict_without_worktree_uses_project_branch(tmp_path, monkeypatch, where):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "feat")
    if where == "private":
        monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo))
        sd = tmp_path / "home" / "sessions" / "s1.d" / ".superlite"
    else:
        sd = repo / "pkg" / ".superlite"
    sd.mkdir(parents=True)
    (sd / "inline-flow.json").write_text(json.dumps({"flow": "tdd", "at": 1000}), encoding="utf-8")
    (sd / "final-reviews.jsonl").write_text(json.dumps(
        {"ev": "stop", "t": 2000000, "agent_id": "W5", "type": "fleet:superlite:final-reviewer",
         "last": "Verdict: APPROVED", "branch": "feat"}) + "\n", encoding="utf-8")
    assert compact_text.review_lines(sd) == ["final review: approved at 1970-01-01 00:33 UTC"]
