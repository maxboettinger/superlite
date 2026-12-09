"""An inline packet takes the run folder as --plan (#1575)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SD = HERE.parent.parent / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SD))
import plan_tools  # noqa: E402
import pt_review  # noqa: E402

SPEC = "# Spec\n\nDoubles z.\n\n## Review Focus\n\n- a: numeric\n"


def git(repo: Path, *args: str) -> None:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.name", "T")
    git(tmp_path, "config", "user.email", "t@example.com")
    git(tmp_path, "config", "commit.gpgsign", "false")
    (tmp_path / "spec.md").write_text(SPEC, encoding="utf-8")
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "base")
    return tmp_path


@pytest.fixture()
def folder(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("run")
    (d / "progress.md").write_text("# progress\n", encoding="utf-8")
    (d / "test-summary.json").write_text(json.dumps({"passed": 77, "failed": 0, "skipped": 0, "files": {}}), encoding="utf-8")
    return d


def argv(repo: Path, plan: Path, cmd: str = "packet") -> list[str]:
    return [cmd, "--inline", "--spec", str(repo / "spec.md"), "--plan", str(plan), "--root", str(repo),
            "--out", str(repo / "out.md"), "--wait-timeout", "1"]


def test_inline_takes_a_run_folder(repo, folder):
    r = subprocess.run([sys.executable, str(SD / "pt_review.py"), *argv(repo, folder)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    text = (repo / "out.md").read_text(encoding="utf-8")
    assert "passed 77" in text.split("## 4. Test summary")[1].split("\n## 5.")[0]


def test_inline_with_a_plan_file_is_refused(repo):
    r = subprocess.run([sys.executable, str(SD / "pt_review.py"), *argv(repo, repo / "spec.md")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 2 and "--spec in place of --plan" in r.stderr and "run folder" in r.stderr


def test_plan_tools_keeps_the_run_folder_for_inline(repo, folder):
    assert plan_tools.main(argv(repo, folder)) == 0


def test_pt_review_contract_resolves_a_run_folder(repo, folder, monkeypatch):
    folder = folder / ".superlite"  # state.plan_dir reads a bare folder as a project folder
    folder.mkdir()
    plan = folder / "plan.md"
    plan.write_text("# Plan\n", encoding="utf-8")
    seen = []
    monkeypatch.setattr(pt_review, "cmd_contract", lambda a: seen.append(a.plan) or 0)
    assert pt_review.main(["contract", "--plan", str(folder), "--root", str(repo)]) == 0
    assert seen == [str(plan)]


def test_packet_state_defaults(tmp_path):
    from argparse import Namespace
    assert pt_review.packet_state(Namespace(inline=True, plan=str(tmp_path)), tmp_path / "w") == tmp_path
    assert pt_review.packet_state(Namespace(inline=True, plan=None), tmp_path) == tmp_path / ".superlite"
