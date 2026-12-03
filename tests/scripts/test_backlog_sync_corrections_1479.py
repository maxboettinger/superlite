"""backlog's main checkout sync allows an uncommitted corrections file (#1479)."""
from __future__ import annotations

import re
import shlex
import subprocess
import sys

import pytest

from test_backlog_sync_590 import TAIL, commit, git, repos  # noqa: F401  repos is the fixture
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import backlog_run  # noqa: E402

C = "docs/superlite/corrections.md"
FF = rf"^sync: main checkout fast-forwarded [0-9a-f]{{7}}\.\.[0-9a-f]{{7}} to origin/main \(1 new\); {C} keeps its uncommitted lines$"


def write(root, *items):
    (root / C).write_text("".join(f"- {x}\n" for x in items))


def head(root):
    return git(root, "rev-parse", "HEAD")


@pytest.fixture
def tracked(repos):  # noqa: F811
    (repos.other / "docs/superlite").mkdir(parents=True)
    commit(repos.other, C, "- A\n")
    git(repos.other, "push", "-q", "origin", "main")
    git(repos.root, "pull", "-q", "--ff-only")
    return repos


def incoming(r, *items):
    write(r.other, *items)
    git(r.other, "commit", "-q", "-am", "corrections")
    git(r.other, "push", "-q", "origin", "main")


def test_only_corrections_dirty_fast_forwards(tracked):
    fast_forwards_keeping_the_edit(tracked, staged=False)


def test_staged_corrections_edit_fast_forwards(tracked):
    fast_forwards_keeping_the_edit(tracked, staged=True)


def fast_forwards_keeping_the_edit(tracked, staged):
    root = tracked.root
    write(root, "A", "B")
    if staged:
        git(root, "add", C)
    tracked.push(1)
    out = backlog_run.sync_main(root)
    assert len(out) == 1 and re.match(FF, out[0])
    assert head(root) == git(root, "rev-parse", "origin/main")
    assert "- B" in (root / C).read_text()
    assert git(root, "diff", "--cached", "--name-only") == (C if staged else "")


def test_other_dirty_file_still_blocks(tracked):
    root = tracked.root
    write(root, "A", "B")
    (root / "a.txt").write_text("edited")
    tracked.push(1)
    before = head(root)
    assert backlog_run.sync_main(root) == ["sync: main checkout is 1 behind origin/main and has uncommitted changes; not fast-forwarded" + TAIL]
    assert head(root) == before


def held_line(root):
    return (f"sync: main checkout is 1 behind origin/main; not fast-forwarded: origin/main changes {C}, whose uncommitted edit "
            f"origin/main already holds; next: git -C {shlex.quote(str(root))} checkout HEAD -- {C}; triage reads the local files")


def missing_line(root):
    return (f"sync: main checkout is 1 behind origin/main; not fast-forwarded: origin/main changes {C}, whose uncommitted edit "
            f"origin/main lacks; next: git -C {shlex.quote(str(root))} merge --ff-only --autostash origin/main "
            "(keeps the edit; a conflict leaves both sides in the file); triage reads the local files")


def test_incoming_change_with_edit_on_origin_names_checkout(tracked):
    root = tracked.root
    write(root, "A", "B")
    incoming(tracked, "A", "B")
    before, text = head(root), (root / C).read_text()
    assert backlog_run.sync_main(root) == [held_line(root)]
    assert head(root) == before and (root / C).read_text() == text


def assert_autostash(root):
    before, text = head(root), (root / C).read_text()
    assert backlog_run.sync_main(root) == [missing_line(root)]
    assert head(root) == before and (root / C).read_text() == text and git(root, "stash", "list") == ""


@pytest.mark.parametrize("mine", [["B"], ["B", "D"]])
def test_incoming_change_with_missing_lines_names_autostash(tracked, mine):
    write(tracked.root, "A", *mine)
    incoming(tracked, "A", "C")
    assert_autostash(tracked.root)


def test_uncommitted_removal_never_names_checkout(tracked):
    write(tracked.root)  # `- A` removed, not committed; origin still holds it
    incoming(tracked, "A", "C")
    assert_autostash(tracked.root)


def test_committed_line_origin_removed_names_autostash(tracked):  # F-T3-1: HEAD A, worktree A,B, origin B
    write(tracked.root, "A", "B")
    incoming(tracked, "B")
    assert_autostash(tracked.root)


def test_staged_new_file_origin_also_adds_names_autostash(repos):  # F-T3-2: the file is not in HEAD
    root = repos.root
    (root / "docs/superlite").mkdir(parents=True)
    write(root, "A")
    git(root, "add", C)
    with (root / C).open("a") as f:
        f.write("a note\n")  # git refuses the merge: the index differs from origin's file, which is not in HEAD
    (repos.other / "docs/superlite").mkdir(parents=True)
    commit(repos.other, C, "- A\n- B\n")
    git(repos.other, "push", "-q", "origin", "main")
    assert_autostash(root)


def test_different_prose_line_names_autostash(tracked):  # F-T3-3
    root = tracked.root
    write(root, "A", "B")
    with (root / C).open("a") as f:
        f.write("a note\n")
    incoming(tracked, "A", "B")
    assert_autostash(root)


def test_staged_line_the_worktree_lost_names_autostash(tracked):  # F-T3-3
    root = tracked.root
    write(root, "A", "B")
    git(root, "add", C)
    write(root, "A", "C")
    incoming(tracked, "A", "C")
    assert_autostash(root)


def test_unmerged_corrections_file_keeps_the_dirty_line(tracked):  # F-T3-4
    root = tracked.root
    write(root, "A", "B")
    incoming(tracked, "A", "C")
    out = backlog_run.sync_main(root)
    subprocess.run(shlex.split(out[0].split("next: ")[1].split(" (keeps")[0]), check=True, capture_output=True)
    assert git(root, "diff", "--name-only", "--diff-filter=U") == C  # the autostash conflict
    incoming(tracked, "A", "C", "E")
    assert backlog_run.sync_main(root) == ["sync: main checkout is 1 behind origin/main and has uncommitted changes; not fast-forwarded" + TAIL]


def test_merge_autostash_config_never_stashes(tracked):  # F-T3-5
    root = tracked.root
    git(root, "config", "merge.autoStash", "true")
    write(root, "A", "B")
    incoming(tracked, "A", "C")
    assert_autostash(root)


@pytest.mark.parametrize("theirs", [["A", "B"], ["A", "C"]], ids=["held", "missing"])
def test_the_named_command_settles_it(tracked, theirs):
    root = tracked.root
    write(root, "A", "B")
    incoming(tracked, *theirs)
    out = backlog_run.sync_main(root)
    command = out[0].split("next: ")[1].removesuffix(TAIL).split(" (keeps the edit")[0]
    subprocess.run(shlex.split(command), check=True, capture_output=True)
    after = backlog_run.sync_main(root)
    assert after == [] or (len(after) == 1 and "fast-forwarded " in after[0])
    assert head(root) == git(root, "rev-parse", "origin/main")
    text = (root / C).read_text()
    assert "- A" in text and "- B" in text


def test_unrelated_merge_failure_keeps_todays_line(tracked):
    root = tracked.root
    write(root, "A", "B")
    (root / "n0.txt").write_text("untracked")
    tracked.push(1)
    before = head(root)
    out = backlog_run.sync_main(root)
    assert len(out) == 1 and out[0].startswith("sync: git merge --ff-only origin/main failed (")
    assert head(root) == before and "- B" in (root / C).read_text()
