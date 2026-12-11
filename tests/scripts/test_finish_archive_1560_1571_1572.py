"""#1560 #1571 #1572: finish archives beside the plan, copies an inline follow-up's ledger and commits the plan's spec."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import finish  # noqa: E402
import run_archive  # noqa: E402
import superlite.core.stores.archive as core_archive  # noqa: E402


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "SUPERLITE_AUTOCOMMIT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(finish, "drop_trees", lambda sd: None)
    monkeypatch.setattr(finish, "log_auto", lambda *a, **k: 0)
    monkeypatch.setattr(finish, "ci_line", lambda sd: None)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "repo"
    root.mkdir()
    git(root, "init", "-q")
    for key, value in (("user.name", "t"), ("user.email", "t@example.invalid"), ("commit.gpgsign", "false"),
                       ("core.hooksPath", ".git/hooks")):
        git(root, "config", key, value)
    (root / ".git" / "info").mkdir(exist_ok=True)
    (root / ".git" / "info" / "exclude").write_text(".superlite/\n", encoding="utf-8")
    (root / "README.md").write_text("r\n", encoding="utf-8")
    git(root, "add", "README.md")
    git(root, "commit", "-q", "-m", "init")
    sd = root / ".superlite"
    sd.mkdir()
    (sd / "progress.md").write_text("- Ruling: x\n", encoding="utf-8")
    runs = tmp_path.resolve() / "runs"
    monkeypatch.setattr(run_archive, "archive_dir", lambda sd: runs)
    monkeypatch.setattr(core_archive, "archive_dir", lambda sd: runs)  # run_dirs moved there (W2.0) and calls its own archive_dir
    monkeypatch.chdir(root)
    return root


def finish_out(root, plan):
    sd = root / ".superlite"
    return finish.summary(sd / "progress.md", sd / "incidents.jsonl", sd / "lint.jsonl", plan, archive=True)


def line(out, prefix):
    found = [ln for ln in out.splitlines() if ln.startswith(prefix)]
    return found[0] if found else None


def test_untracked_spec_is_committed(repo):
    (repo / "docs" / "plans").mkdir(parents=True)
    (repo / "docs" / "specs").mkdir()
    (repo / "docs" / "specs" / "s.md").write_text("spec\n", encoding="utf-8")
    plan = repo / "docs" / "plans" / "p.md"
    plan.write_text("# P\n**Spec:** docs/specs/s.md\n\n## Tasks\n", encoding="utf-8")
    out = finish_out(repo, str(plan))
    assert git(repo, "ls-files", "docs/specs/s.md") == "docs/specs/s.md"
    assert git(repo, "ls-files", "docs/plans/p.md") == "docs/plans/p.md"
    assert "docs/specs/s.md" in line(out, "archived: ")


def test_spec_under_superlite_is_not_committed(repo):
    (repo / "docs" / "plans").mkdir(parents=True)
    (repo / ".superlite" / "spec.md").write_text("spec\n", encoding="utf-8")
    plan = repo / "docs" / "plans" / "p.md"
    plan.write_text("# P\n**Spec:** .superlite/spec.md\n\n## Tasks\n", encoding="utf-8")
    out = finish_out(repo, str(plan))
    assert ".superlite/spec.md" not in line(out, "archived: ")
    assert git(repo, "ls-files", ".superlite") == ""


def test_no_plans_folder_says_why(repo, tmp_path):
    plan = repo / ".superlite" / "plan.md"
    plan.write_text("# plan\n", encoding="utf-8")
    out = finish_out(repo, str(plan))
    assert line(out, "archived: ") == (
        "archived: none (no plans folder in the checkout (docs/plans, docs/superpowers/plans or docs/*/plans); "
        f"sl orchestrator end keeps the plan, build report and progress.md in {tmp_path.resolve()}/runs)")
    lines = out.splitlines()
    assert lines[lines.index(line(out, "archived: ")) + 1].startswith("stamp:")
    assert not (repo / "docs").exists()


def test_archive_none_says_why(repo):
    (repo / "docs" / "plans").mkdir(parents=True)
    plan = repo / "docs" / "plans" / "p.md"
    plan.write_text("# P\n**Archive:** none\n\n## Tasks\n", encoding="utf-8")
    out = finish_out(repo, str(plan))
    assert line(out, "archived: ").startswith("archived: none (plan header **Archive:** none; ")


def test_superlite_plan_subject_uses_topic(repo):
    (repo / "docs" / "plans").mkdir(parents=True)
    plan = repo / ".superlite" / "plan.md"
    plan.write_text("# B9 topic\n", encoding="utf-8")
    finish_out(repo, str(plan))
    subject = git(repo, "log", "-1", "--format=%s")
    assert subject.split("archive run ")[-1].lower().split(":")[0].endswith("-b9-topic")
    assert not subject.lower().split("run ")[-1].startswith("plan")


def archived_run(tmp_path, repo, plan):
    run = tmp_path.resolve() / "runs" / "20260101-000000"
    run.mkdir(parents=True)
    (run / "run.json").write_text(json.dumps({"worktree": str(repo), "plan": str(plan)}), encoding="utf-8")


def earlier_plan(repo):
    (repo / "docs" / "plans").mkdir(parents=True)
    plan = repo / "docs" / "plans" / "p.md"
    plan.write_text("# P\n**Spec:** docs/specs/s.md\n\n## Tasks\n", encoding="utf-8")
    (repo / "docs" / "plans" / "p.build-report.md").write_text("report\n", encoding="utf-8")
    (repo / "docs" / "specs").mkdir()
    (repo / "docs" / "specs" / "s.md").write_text("spec\n", encoding="utf-8")
    git(repo, "add", "docs")
    git(repo, "commit", "-q", "-m", "plan")
    return plan


def test_inline_followup_archives_progress(repo, tmp_path):
    plan = earlier_plan(repo)
    archived_run(tmp_path, repo, plan)
    out = finish_out(repo, "")
    assert "history: no plan document (inline run); nothing recorded" in out or "history:" not in out
    assert line(out, "archived: docs/plans/p.followup.progress.md (committed ")
    assert git(repo, "ls-files", "docs/plans/p.followup.progress.md")


def test_followup_commits_only_its_ledger(repo, tmp_path):
    plan = earlier_plan(repo)
    archived_run(tmp_path, repo, plan)
    for f in (plan, repo / "docs" / "plans" / "p.build-report.md", repo / "docs" / "specs" / "s.md"):
        f.write_text(f.read_text(encoding="utf-8") + "edit\n", encoding="utf-8")
    finish_out(repo, "")
    assert git(repo, "show", "--name-only", "--format=", "HEAD").splitlines() == ["docs/plans/p.followup.progress.md"]
    assert sorted(ln.split()[-1] for ln in git(repo, "status", "--porcelain").splitlines()) == [
        "docs/plans/p.build-report.md", "docs/plans/p.md", "docs/specs/s.md"]


def test_inline_without_earlier_run_says_where(repo, tmp_path):
    out = finish_out(repo, "")
    assert ("progress.md: not archived in the repository (no earlier planned run of this checkout); "
            f"sl orchestrator end moves it to {tmp_path.resolve()}/runs/") in out
