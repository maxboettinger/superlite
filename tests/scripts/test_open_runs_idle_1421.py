"""#1421: an idle leftover worktree (no commit beyond the default branch, no change outside .superlite, no live session or worker) is not an open run."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from test_owns_overlap_493 import SCRIPTS, backlog, git, repo

sys.path.insert(0, str(SCRIPTS))
import worktree  # noqa: E402
from superlite.gitops import worktree as wt_l1  # noqa: E402 | idle_run lives in the L1 part (W2-B)

OWNS = "src/x.py"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "caller")
    monkeypatch.delenv("SUPERLITE_SESSION_ID", raising=False)
    monkeypatch.delenv("CLAUDE_PID", raising=False)
    monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)


@pytest.fixture
def child():
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    yield p
    p.kill()
    p.wait()


def dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def plan_in_superlite(root, owns=OWNS):
    sd = root / ".superlite"
    sd.mkdir(exist_ok=True)
    plan = sd / "plan.md"
    plan.write_text(f"# P\n\n### T1 a\n**Owns:** {owns}\n", encoding="utf-8")
    (sd / "stable.json").write_text(json.dumps({"plan": str(plan)}), encoding="utf-8")


def idle_wt(main, name, owns=OWNS):
    """A worktree at main's HEAD whose plan sits in its .superlite: no commit, no change outside .superlite."""
    wt = main / ".claude" / "worktrees" / name
    git(main, "worktree", "add", "-q", "-b", f"superlite/{name}", str(wt), "HEAD")
    plan_in_superlite(wt, owns)
    return wt


def bind(wt, sid, pid):
    """Session `sid` owns wt/.superlite; line 2 of its binding is `pid` ("" for none)."""
    sd = wt / ".superlite"
    (sd / "session").write_text(sid + "\n", encoding="utf-8")
    b = Path(os.environ["SUPERLITE_HOME"]) / "sessions"
    b.mkdir(parents=True, exist_ok=True)
    (b / sid).write_text(f"{sd.as_posix()}\n{pid}\n{wt.as_posix()}\n", encoding="utf-8")


def labels(main):
    return [r["label"] for r in worktree.open_runs(main)]


def test_idle_worktree_is_not_an_open_run(tmp_path):
    main = repo(tmp_path)
    wt = idle_wt(main, "old")
    (wt / ".superlite" / "progress.md").write_text("- start x\n", encoding="utf-8")
    assert worktree.open_runs(main) == []
    assert worktree.idle_run(wt, "main") is True
    assert worktree.idle_run(wt, None) is False


def test_only_the_live_owner_gives_an_overlap_line(tmp_path, child):
    main = repo(tmp_path)
    idle_wt(main, "old")
    bind(idle_wt(main, "live"), "owner", child.pid)
    me = idle_wt(main, "me")
    lines = worktree.ensure_lines(me, "exists")
    assert len(lines) == 1
    assert lines[0].startswith("worktree: WARNING: OVERLAP: src/x.py also owned by open run superlite/live at ")


def test_dead_owner_does_not_keep_an_idle_worktree(tmp_path):
    main = repo(tmp_path)
    bind(idle_wt(main, "old"), "gone", dead_pid())
    assert worktree.open_runs(main) == []


def test_owner_without_a_recorded_pid_counts(tmp_path):
    main = repo(tmp_path)
    bind(idle_wt(main, "new"), "nopid", "")
    assert labels(main) == ["superlite/new"]


def test_owner_bound_elsewhere_does_not_count(tmp_path, child):
    main = repo(tmp_path)
    bind(idle_wt(main, "old"), "moved", child.pid)
    other = tmp_path / "elsewhere" / ".superlite"
    other.mkdir(parents=True)
    (Path(os.environ["SUPERLITE_HOME"]) / "sessions" / "moved").write_text(f"{other.as_posix()}\n{child.pid}\n{tmp_path.as_posix()}\n", encoding="utf-8")
    assert worktree.open_runs(main) == []


@pytest.mark.parametrize("state, counts", [("busy", True), ("starting", True), ("ready", False), ("stopped", False), ("blocked", False)])
def test_worker_with_a_task_in_flight_counts(tmp_path, state, counts):
    main = repo(tmp_path)
    wt = idle_wt(main, "fl")
    (wt / ".superlite" / "fleet.json").write_text(json.dumps({"on": True, "workers": {"W1": {"state": state}}}), encoding="utf-8")
    assert labels(main) == (["superlite/fl"] if counts else [])


def test_commit_beyond_the_default_branch_counts(tmp_path):
    main = repo(tmp_path)
    wt = idle_wt(main, "work")
    (wt / "b.py").write_text("b\n", encoding="utf-8")
    git(wt, "add", "b.py")
    git(wt, "commit", "-q", "-m", "b")
    assert labels(main) == ["superlite/work"]


def test_branch_behind_the_default_branch_is_idle(tmp_path):
    main = repo(tmp_path)
    idle_wt(main, "old")
    (main / "c.py").write_text("c\n", encoding="utf-8")
    git(main, "add", "c.py")
    git(main, "commit", "-q", "-m", "c")
    assert worktree.open_runs(main) == []


@pytest.mark.parametrize("change", ["modified", "staged", "untracked"])
def test_uncommitted_change_counts(tmp_path, change):
    main = repo(tmp_path)
    wt = idle_wt(main, "dirty")
    if change == "untracked":
        (wt / "new.py").write_text("n\n", encoding="utf-8")
    else:
        (wt / "a.py").write_text("changed\n", encoding="utf-8")
        if change == "staged":
            git(wt, "add", "a.py")
    assert labels(main) == ["superlite/dirty"]


def test_no_default_branch_counts(tmp_path):
    main = repo(tmp_path)
    git(main, "branch", "-m", "main", "trunk")
    idle_wt(main, "old")
    assert worktree.default_ref(main) is None
    assert labels(main) == ["superlite/old"]


def test_live_batch_keeps_an_idle_worktree_with_its_plan_owns(tmp_path):
    main = repo(tmp_path)
    wt = idle_wt(main, "lead")
    backlog(main, {"id": "B9", "state": "running", "worktree": str(wt), "files": ["docs/y.md"]})
    assert [(r["label"], r["files"]) for r in worktree.open_runs(main)] == [("B9 (running)", ["docs/y.md", OWNS])]


def test_shipped_batch_leftover_is_idle(tmp_path):
    main = repo(tmp_path)
    wt = idle_wt(main, "shipped")
    backlog(main, {"id": "B8", "state": "shipped", "worktree": str(wt), "files": ["docs/y.md"]})
    assert worktree.open_runs(main) == []


def test_idle_main_checkout_is_not_an_open_run(tmp_path):
    main = repo(tmp_path)
    me = idle_wt(main, "me")
    with open(main / ".git" / "info" / "exclude", "a", encoding="utf-8") as f:
        f.write(".claude/\n")
    plan_in_superlite(main)
    assert worktree.open_runs(me, here=me) == []
    (main / "a.py").write_text("changed\n", encoding="utf-8")
    assert [r["label"] for r in worktree.open_runs(me, here=me)] == ["main"]


def test_a_failing_status_counts(tmp_path, monkeypatch):
    main = repo(tmp_path)
    idle_wt(main, "old")
    real = wt_l1.git
    monkeypatch.setattr(wt_l1, "git", lambda root, *a: (128, "", "boom") if a[:1] == ("status",) else real(root, *a))
    assert labels(main) == ["superlite/old"]


@pytest.mark.parametrize("pid", ["abc", "0", "-5", "1x"])
def test_owner_with_an_unusable_pid_counts(tmp_path, pid):
    main = repo(tmp_path)
    bind(idle_wt(main, "odd"), "oddpid", pid)
    assert labels(main) == ["superlite/odd"]


def test_owner_on_windows_counts(tmp_path, monkeypatch):
    main = repo(tmp_path)
    bind(idle_wt(main, "win"), "winpid", dead_pid())

    class NtOs:
        name = "nt"

        def __getattr__(self, attr):
            return getattr(os, attr)

    monkeypatch.setattr(wt_l1, "os", NtOs())
    assert labels(main) == ["superlite/win"]
