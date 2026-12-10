import json
import re
import shlex
import sys

import pytest

from test_backlog_cli import bk  # noqa: F401  bk is the CLI fixture
from test_backlog_sync_590 import repos, git, commit  # noqa: F401
from test_backlog_sync_corrections_1479 import C, incoming, tracked, write  # noqa: F401  tracked is the fixture
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import backlog_run  # noqa: E402
import backlog_state as bs  # noqa: E402
from superlite.backlog import shipped as _backlog_shipped  # noqa: E402


def head(r):
    return git(r.root, "rev-parse", "HEAD")


def test_detached_ancestor_moves_after_ship(repos):
    git(repos.root, "checkout", "-q", "--detach")
    repos.push(2)
    out = backlog_run.sync_after_ship(repos.root, "", "B1")
    assert len(out) == 1 and re.match(r"^sync: main checkout moved [0-9a-f]{7}\.\.[0-9a-f]{7} to origin/main \(detached, 2 new\)$", out[0])
    assert head(repos) == git(repos.root, "rev-parse", "origin/main")
    r = __import__("subprocess").run(["git", "-C", str(repos.root), "symbolic-ref", "-q", "HEAD"], capture_output=True)
    assert r.returncode != 0


def test_plan_sync_moves_a_detached_ancestor(repos):
    git(repos.root, "checkout", "-q", "--detach")
    repos.push(1)
    out = backlog_run.sync_main(repos.root)
    assert len(out) == 1 and out[0].endswith("to origin/main (detached, 1 new)") and "triage reads" not in out[0]


def test_dirty_tree_skips(repos):
    git(repos.root, "checkout", "-q", "--detach")
    repos.push(1)
    h = head(repos)
    (repos.root / "a.txt").write_text("edited")
    assert backlog_run.sync_after_ship(repos.root, "", "B1") == ["sync: main checkout is 1 behind origin/main and has uncommitted changes; not moved"]
    assert head(repos) == h and (repos.root / "a.txt").read_text() == "edited"


def test_foreign_branch_skips(repos):
    git(repos.root, "switch", "-q", "-c", "feature")
    repos.push(1)
    h = head(repos)
    assert backlog_run.sync_after_ship(repos.root, "", "B1") == ["sync: main checkout is on feature, not main; not fast-forwarded"]
    assert head(repos) == h


def test_detached_ahead_skips(repos):
    git(repos.root, "checkout", "-q", "--detach")
    commit(repos.root, "l1.txt")
    repos.push(1)
    h = head(repos)
    assert backlog_run.sync_after_ship(repos.root, "", "B1") == ["sync: main checkout is 1 behind and 1 ahead of origin/main; not moved"]
    assert head(repos) == h


def test_branch_ahead_skips(repos):
    commit(repos.root, "l1.txt")
    repos.push(1)
    assert backlog_run.sync_after_ship(repos.root, "", "B1") == ["sync: main checkout is 1 behind and 1 ahead of origin/main; not fast-forwarded"]


def test_bisect_in_progress_skips(repos):
    git(repos.root, "checkout", "-q", "--detach")
    repos.push(1)
    h = head(repos)
    p = repos.root / git(repos.root, "rev-parse", "--git-path", "BISECT_LOG")
    p.write_text("x")
    assert backlog_run.sync_after_ship(repos.root, "", "B1") == ["sync: main checkout has a git bisect, rebase or merge in progress; not moved"]
    assert head(repos) == h
    p.unlink()
    (repos.root / git(repos.root, "rev-parse", "--git-path", "rebase-merge")).mkdir()
    assert backlog_run.sync_after_ship(repos.root, "", "B1") == ["sync: main checkout has a git bisect, rebase or merge in progress; not moved"]
    assert head(repos) == h


def test_bisect_in_progress_skips_on_branch(repos):
    repos.push(1)
    h = head(repos)
    (repos.root / git(repos.root, "rev-parse", "--git-path", "BISECT_LOG")).write_text("x")
    assert backlog_run.sync_after_ship(repos.root, "", "B1") == ["sync: main checkout has a git bisect, rebase or merge in progress; not fast-forwarded"]
    assert head(repos) == h


def test_own_lock_does_not_block_another_does(repos, monkeypatch):
    import ship_lock
    monkeypatch.setattr(ship_lock, "holder", lambda p: {"batch": "B1"})
    monkeypatch.setattr(ship_lock, "lock_path", lambda repo, home=None: repos.tmp / "x.lock")
    git(repos.root, "checkout", "-q", "--detach")
    repos.push(1)
    out = backlog_run.sync_after_ship(repos.root, "o/r", "B1")
    assert len(out) == 1 and "moved" in out[0]
    monkeypatch.setattr(ship_lock, "holder", lambda p: {"batch": "B7"})
    commit(repos.other, "again.txt")
    git(repos.other, "push", "-q", "origin", "main")
    h = head(repos)
    assert backlog_run.sync_after_ship(repos.root, "o/r", "B1") == ["sync: B7 holds the ship lock; not moved (its merge moves the checkout)"]
    assert head(repos) == h


def test_fleet_worker_never_moves_after_ship(repos, monkeypatch):
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W3")
    git(repos.root, "checkout", "-q", "--detach")
    repos.push(1)
    h = head(repos)
    assert backlog_run.sync_after_ship(repos.root, "", "B1") == [] and head(repos) == h


def test_shipped_appends_the_sync_lines(bk, monkeypatch):  # noqa: F811
    root, sd = bk.root, bk.sd
    p = bs.path(root)
    b = {"id": "B1", "topic": "t", "issues": [1], "files": [], "depends": [], "decisions": [], "state": "planned"}
    p.write_text(json.dumps({**bs.default(), "repo": "o/r", "batches": [b]}))
    calls = []
    monkeypatch.setattr(_backlog_shipped, "sync_after_ship", lambda r, repo, bid: calls.append((r, repo, bid)) or ["sync: X"])
    out = backlog_run._shipped(p, sd, root, b, None)
    assert "sync: X" in out and calls == [(root, "o/r", "B1")]
    calls.clear()
    out = backlog_run._shipped(p, sd, root, {**b, "no_change": "duplicate of #2"}, None)
    assert calls == [] and "sync: X" not in out


def fail_once(monkeypatch, match):
    real = backlog_run._git

    def fake(root, args, *a, **k):
        if args[:len(match)] == match:
            return 1, "", "boom"
        return real(root, args, *a, **k)
    monkeypatch.setattr(_backlog_shipped, "_git", fake)


def test_failed_branch_lookup_moves_nothing(repos, monkeypatch):
    git(repos.root, "switch", "-q", "-c", "feature")
    repos.push(1)
    h = head(repos)
    fail_once(monkeypatch, ["branch", "--show-current"])
    assert backlog_run.sync_after_ship(repos.root, "", "B1") == ["sync: git branch --show-current failed (boom)"]
    assert head(repos) == h and git(repos.root, "branch", "--show-current") == "feature"


@pytest.mark.parametrize("detach", [False, True])
def test_strictly_ahead_moves_nothing(repos, detach):
    if detach:
        git(repos.root, "checkout", "-q", "--detach")
    commit(repos.root, "l1.txt")
    h = head(repos)
    assert backlog_run.sync_after_ship(repos.root, "", "B1") == [] and head(repos) == h


def test_failed_operation_probe_moves_nothing(repos, monkeypatch):
    git(repos.root, "checkout", "-q", "--detach")
    repos.push(1)
    h = head(repos)
    fail_once(monkeypatch, ["rev-parse", "--git-path"])
    assert backlog_run.sync_after_ship(repos.root, "", "B1") == ["sync: git rev-parse --git-path failed (boom); not moved"]
    assert head(repos) == h


def test_detached_move_keeps_an_ignored_file(repos):
    git(repos.root, "checkout", "-q", "--detach")
    (repos.root / ".git/info/exclude").write_text("ign.txt\n")
    (repos.root / "ign.txt").write_text("mine")
    commit(repos.other, "ign.txt", "theirs")
    git(repos.other, "push", "-q", "origin", "main")
    h = head(repos)
    out = backlog_run.sync_after_ship(repos.root, "", "B1")
    assert len(out) == 1 and out[0].startswith("sync: git checkout --detach origin/main failed (")
    assert head(repos) == h and (repos.root / "ign.txt").read_text() == "mine"


def test_detached_move_keeps_a_corrections_edit(tracked):
    root = tracked.root
    git(root, "checkout", "-q", "--detach")
    write(root, "A", "B")
    tracked.push(1)
    out = backlog_run.sync_after_ship(root, "", "B1")
    assert len(out) == 1 and out[0].endswith(f"(detached, 1 new); {C} keeps its uncommitted lines")
    assert "- B" in (root / C).read_text()


def test_detached_corrections_conflict_names_the_command(tracked):
    root = tracked.root
    git(root, "checkout", "-q", "--detach")
    write(root, "A", "B")
    incoming(tracked, "A", "B")
    before, text = head(tracked), (root / C).read_text()
    out = backlog_run.sync_after_ship(root, "", "B1")
    assert len(out) == 1 and f"not moved: origin/main changes {C}" in out[0]
    assert f"; next: git -C {shlex.quote(str(root))} " in out[0] and "triage reads the local files" not in out[0]
    assert "not fast-forwarded" not in out[0]
    assert head(tracked) == before and (root / C).read_text() == text


def test_no_git_root_spawns_nothing(tmp_path, monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)

    def boom(*a, **k):
        raise AssertionError("git spawned for a root that is no checkout")

    monkeypatch.setattr(backlog_run.subprocess, "run", boom)
    assert backlog_run.sync_after_ship(tmp_path, "o/r", "B1") == []
    assert backlog_run.sync_main(tmp_path) == []
