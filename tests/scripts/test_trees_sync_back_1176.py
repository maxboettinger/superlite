"""trees.drop_references and trees.sync_back: a record run's references come back to the run root (#1176)."""
from __future__ import annotations

import os
import subprocess
import sys

import pytest

from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import trees  # noqa: E402

SNAP = "Tests/AppTests/__Snapshots__/CardTests/"
CARD = SNAP + "testCard.1.png"
OLD = SNAP + "testOld.1.png"
LIST = "Tests/AppTests/__Snapshots__/ListTests/testList.1.png"
TEST = "Tests/AppTests/CardTests.swift"


def git(root, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True, env=env).stdout


@pytest.fixture(autouse=True)
def clean_git_env(monkeypatch):
    for k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture
def root(tmp_path):
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.email", "t@t")
    git(tmp_path, "config", "user.name", "t")
    (tmp_path / ".git" / "info").mkdir(exist_ok=True)
    (tmp_path / ".git" / "info" / "exclude").write_text(".superlite/\n")
    for p, v in ((CARD, "v1"), (OLD, "old"), (LIST, "l1"), (TEST, "t")):
        f = tmp_path / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(v)
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "base")
    return tmp_path


@pytest.fixture
def tree(root):
    return trees.prepare(root, "T1", ["Tests/**/*"])


def put(base, p, text):
    f = base / p
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)


def test_drop_references_removes_owned_snapshot_files(tree):
    assert trees.drop_references(tree, [TEST], ["Tests/AppTests/**/*"]) == [CARD, OLD]
    assert not (tree / CARD).exists()
    assert (tree / LIST).exists()


def test_drop_references_keeps_unowned_and_missing(tree):
    assert trees.drop_references(tree, [TEST], ["Sources/**"]) == []
    assert (tree / CARD).exists()
    assert trees.drop_references(tree, ["Tests/AppTests/NoTests.swift"], ["Tests/**/*"]) == []


def test_sync_back_copies_new_and_changed_owned_files(root, tree):
    put(tree, CARD, "v2")
    put(tree, SNAP + "testNew.1.png", "new")
    r = trees.sync_back(root, tree, ["Tests/**/*"])
    assert r == {"copied": [CARD, SNAP + "testNew.1.png"], "removed": [], "not_copied": []}
    assert (root / CARD).read_text() == "v2"
    assert (root / SNAP / "testNew.1.png").read_text() == "new"


def test_sync_back_outside_owns_not_copied(root, tree):
    put(tree, CARD, "v2")
    r = trees.sync_back(root, tree, ["Sources/**"])
    assert r == {"copied": [], "removed": [], "not_copied": [CARD + ": outside the task's Owns"]}
    assert (root / CARD).read_text() == "v1"


def test_sync_back_skips_a_root_file_changed_during_the_run(root, tree):
    put(root, CARD, "mine")
    put(tree, CARD, "v2")
    r = trees.sync_back(root, tree, ["Tests/**/*"])
    assert r["not_copied"] == [CARD + ": changed in the run root while the run ran"]
    assert r["copied"] == []
    assert (root / CARD).read_text() == "mine"


def test_sync_back_removes_deleted_reference(root, tree):
    (tree / OLD).unlink()
    r = trees.sync_back(root, tree, ["Tests/**/*"])
    assert r == {"copied": [], "removed": [OLD], "not_copied": []}
    assert not (root / OLD).exists()


def test_sync_back_keeps_deleted_reference_without_deletions(root, tree):
    (tree / OLD).unlink()
    r = trees.sync_back(root, tree, ["Tests/**/*"], deletions=False)
    assert r == {"copied": [], "removed": [], "not_copied": [OLD + ": kept, the run counted no test"]}
    assert (root / OLD).exists()


def test_sync_back_equal_bytes_no_entry(root, tree):
    put(root, CARD, "same")
    put(tree, CARD, "same")
    git(tree, "add", CARD)
    put(root, CARD, "v1")
    put(tree, CARD, "v1")
    put(tree, SNAP + "testNew.1.png", "x")
    put(root, SNAP + "testNew.1.png", "x")
    assert trees.sync_back(root, tree, ["Tests/**/*"]) == {"copied": [], "removed": [], "not_copied": []}


def test_sync_back_ignores_tool_paths(root, tree):
    put(tree, ".build/x", "b")
    put(tree, "node_modules/x", "n")
    r = trees.sync_back(root, tree, ["**/*"])
    assert r == {"copied": [], "removed": [], "not_copied": []}
    assert not (root / ".build").exists()
    assert not (root / "node_modules").exists()


def record(root, p, text):  # one record run: prepare, the run writes p in the tree, sync back
    t = trees.prepare(root, "T1", ["Tests/**/*"])
    put(t, p, text)
    return trees.sync_back(root, t, ["Tests/**/*"])


def test_sync_back_second_run_copies_over_the_uncommitted_reference(root):
    assert record(root, CARD, "v2")["copied"] == [CARD]
    assert record(root, CARD, "v3") == {"copied": [CARD], "removed": [], "not_copied": []}
    assert (root / CARD).read_text() == "v3"


def test_sync_back_rewrites_an_untracked_root_reference(root):
    new = SNAP + "testNew.1.png"
    put(root, new, "n1")
    assert record(root, new, "n2") == {"copied": [new], "removed": [], "not_copied": []}
    assert (root / new).read_text() == "n2"


def test_sync_back_copies_over_an_uncommitted_reference_behind_a_clean_filter(root):
    git(root, "config", "filter.ptr.clean", "tr a-z A-Z")  # as git-lfs: the index blob differs from the file
    (root / ".git" / "info" / "attributes").write_text("*.png filter=ptr\n")
    new = SNAP + "testNew.1.png"
    put(root, CARD, "mine")
    put(root, new, "n1")
    t = trees.prepare(root, "T1", ["Tests/**/*"])
    put(t, CARD, "v2")
    put(t, new, "n2")
    assert trees.sync_back(root, t, ["Tests/**/*"]) == {"copied": [CARD, new], "removed": [], "not_copied": []}
    t = trees.prepare(root, "T1", ["Tests/**/*"])
    (t / CARD).unlink()
    put(t, new, "n3")
    put(root, new, "other")  # changed during the run: still refused
    r = trees.sync_back(root, t, ["Tests/**/*"])
    assert r == {"copied": [], "removed": [CARD], "not_copied": [new + ": changed in the run root while the run ran"]}
