"""#1443: sl orchestrator end names the run it ended (folder, branch, plan); from another repository's worktree with
no run of its own it never ends the session's bound run."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from test_plan_tools import SCRIPTS
from test_session_state import A, repo, sl, state  # noqa: F401  (repo is a fixture)

sys.path.insert(0, str(SCRIPTS))
import orchestrator  # noqa: E402


def git(where: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(where), "-c", "user.name=T", "-c", "user.email=t@example.com",
                    "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)


def run_folder(root: Path) -> Path:
    sd = root / ".superlite"
    sd.mkdir(parents=True)
    (sd / "pool.json").write_text("{}", encoding="utf-8")
    return sd


def test_line_names_folder_branch_and_plan(tmp_path):
    git(tmp_path, "init", "-q", "-b", "feat/x")
    git(tmp_path, "commit", "-q", "--allow-empty", "-m", "base")
    sd = run_folder(tmp_path)
    plan = tmp_path / "plan.md"
    plan.write_text("# p\n", encoding="utf-8")
    line = orchestrator.end(sd, str(plan))
    assert line.startswith("orchestrator: run ended; 1 files moved to ")
    assert line.endswith(f"; run {sd.resolve()} (branch feat/x, plan {plan.resolve()})")


def test_line_leaves_out_an_unknown_branch_and_plan(tmp_path):
    sd = run_folder(tmp_path / "nogit")
    assert orchestrator.end(sd).endswith(f"; run {sd.resolve()}")


def test_run_part_comes_before_the_scratch_tail(tmp_path):
    sd = run_folder(tmp_path / "nogit")
    (sd / "scratch").mkdir()
    assert orchestrator.end(sd).endswith(f"; run {sd.resolve()}; scratch folder archived")


def test_end_from_another_repositorys_worktree_leaves_the_bound_run(repo, tmp_path):
    main, _, wb = (p.resolve() for p in repo)
    assert sl(main, A, "set", "ai", "--plan", wb / "docs" / "superpowers" / "plans" / "p.md").returncode == 0
    sb = wb / ".superlite"
    (sb / "stable.json").write_text("{}\n")
    other = tmp_path / "other"
    (other / ".git").mkdir(parents=True)
    wx = other / ".claude" / "worktrees" / "wx"
    wx.mkdir(parents=True)
    (wx / ".git").write_text(f"gitdir: {other}/.git/worktrees/wx\n")
    r = sl(wx, A, "end")
    assert r.returncode == 0, r.stderr
    assert str(sb) not in r.stdout
    assert (sb / "stable.json").exists() and state.bound(A) == sb
