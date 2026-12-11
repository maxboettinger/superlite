"""Backlog ship."""
import json
import os
import pytest
import subprocess
import sys
import types

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from backlog_fixtures import APPROVED, batch
from helpers import SCRIPTS
from helpers.backlog import AG, b1, issues, locked, quiet, sh, ship, VIEW, view

from unit.backlog_support import (
    B2, dn, fm, g, GIT_SHIP_TREE as GIT, go, pr, put_ship_tree as put, real, seq, setb, SHIPPED,
)

from superlite.backlog import (
    cli as backlog, run as backlog_run, ship as backlog_ship, shipped as backlog_shipped, state as backlog_state,
)
from superlite.gitops import ship_lock


# --- backlog_ship ---------------------------------------------------------------------------------------------------

def test_only_the_batch_lead_with_an_approval_ships(sh, capsys, monkeypatch):
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W2")
    assert ship(capsys, "B1", "lock") == (2, "refused: sl backlog ship B1 runs only in its lead W1\n")
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W1"); monkeypatch.delenv("SUPERLITE_FLEET_ROLE")
    assert ship(capsys, "B1", "lock")[0] == 2
    monkeypatch.setenv("SUPERLITE_FLEET_ROLE", "lead"); backlog_state.update(backlog_state.path(sh.root), lambda d: d.update({"approved_ship": None}))
    assert ship(capsys, "B1", "lock") == (2, "refused: no ship approval recorded (sl backlog decide)\n") and sh.calls == [] and not sh.lock.exists()


def test_lock_rebases_and_names_stale_layers(sh, capsys):
    sh.replies = {"git symbolic-ref": (0, "origin/main\n"), "python3 scripts/test_layers.py check": (2, "headless stale: x\ntui stale: y\n")}
    assert ship(capsys, "B1", "lock") == (0, "LAYERS: headless tui\nB1 lock held\n")
    assert ["git", "fetch", "origin"] in sh.calls and ["git", "rebase", "origin/main"] in sh.calls
    assert ship_lock.holder(sh.lock) == {"batch": "B1", "lead": "W1", "agent": AG, "repo": "o/r", "time": 10_000}


def test_lock_waits_for_a_live_holder_and_takes_over_a_dead_one(sh, capsys):
    ship_lock.acquire(sh.lock, B2, None, 9_000); sh.live = {AG, "sl-x-w5"}
    assert ship(capsys, "B1", "lock", "--wait", "0") == (0, "WAIT: ship lock held by B2 (W5), queue place 1 of 1; run sl backlog ship B1 lock again, or add --wait to queue until free\n") and sh.calls == [["git", "status", "--porcelain"]]
    sh.live = {AG}
    rc, out = ship(capsys, "B1", "lock")
    assert rc == 0 and out.startswith("took over the stale ship lock of B2 (W5)\n")
    inc = json.loads((sh.sd / "incidents.jsonl").read_text().splitlines()[-1])
    assert inc["kind"] == "workaround" and "B2" in inc["context"]


def test_rebase_conflict_keeps_the_lock(sh, capsys):
    sh.replies = {"git rebase": (1, "CONFLICT"), "git diff --name-only --diff-filter=U": (0, "a.py\nb.py\n")}
    assert ship(capsys, "B1", "lock") == (5, "CONFLICT: a.py b.py; lock held: resolve with fixers, git rebase --continue, then run lock again\n")
    assert ship_lock.holder(sh.lock)["batch"] == "B1"


def test_bump(sh, capsys):
    assert ship(capsys, "B1", "bump") == (2, "refused: B1 does not hold the ship lock (run lock first)\n")
    locked(sh, capsys)
    assert ship(capsys, "B1", "bump") == (0, "B1 bump: skipped (no scripts/bump-version.sh)\n")
    (sh.wt / "scripts" / "bump-version.sh").write_text(""); (sh.wt / "package.json").write_text('{"version": "1.5.7"}')
    (sh.wt / ".version-bump.json").write_text(json.dumps({"files": [{"path": "a.yaml", "field": "version"}, {"path": "package.json", "field": "version"}]}))
    sh.replies = {"python3 scripts/test_layers.py check": (2, "tui stale: y\n")}
    assert ship(capsys, "B1", "bump") == (2, "refused: stale layers tui (run them first)\n")
    sh.replies = {"git status --porcelain": (0, " M a.py\n")}
    assert ship(capsys, "B1", "bump") == (2, "refused: uncommitted changes in the worktree\n")
    sh.replies = {}
    assert ship(capsys, "B1", "bump") == (0, "B1 version 1.5.8\n") and b1(sh)["version"] == "1.5.8"
    assert ["bash", "scripts/bump-version.sh", "1.5.8"] in sh.calls and ["git", "commit", "-am", "Bump version to 1.5.8"] in sh.calls
    assert ship(capsys, "B1", "bump", "--version", "1.5.9")[0] == 0 and b1(sh)["version"] == "1.5.9"


def test_bump_refuses_a_version_step_it_cannot_prove_is_a_patch(sh, capsys):
    locked(sh, capsys)
    (sh.wt / "scripts" / "bump-version.sh").write_text("")  # no version file: the current version is unreadable
    assert ship(capsys, "B1", "bump", "--version", "2.0.0") == (2, "refused: a lead bumps the patch number only (sl release minor|major)\n")
    assert not [c for c in sh.calls if c[:2] == ["bash", "scripts/bump-version.sh"]] and not b1(sh).get("version")


def test_merge_records_the_pr_writes_the_summary_and_releases(sh, capsys):
    locked(sh, capsys); backlog_state.update(backlog_state.path(sh.root), lambda d: backlog_state.batch(d, "B1").update({"version": "1.5.8"}))
    (sh.wt / ".superlite").mkdir(); (sh.wt / ".superlite" / "notes.md").write_text("Ruling: x\n")
    body = sh.wt / "b.md"; body.write_text("Batch B1.\n")
    sh.replies = {"maxapp ship": (0, "pr https://github.com/o/r/pull/201\nmerged #201 as abc\nnext: maxapp ship -C /wt (from outside the worktree)\n")}
    s, pb = sh.sd / "backlog" / "B1.md", sh.sd / "backlog" / "B1.pr-body.md"
    assert ship(capsys, "B1", "merge", "--title", "B1: leads", "--body-file", str(body)) == (0, f"tag v1.5.8 skipped: no merge commit\nB1 shipped PR #201 1.5.8 summary={s}\n")
    assert ["maxapp", "ship", "-C", str(sh.wt), "--timeout", "8", "--title", "B1: leads", "--body-file", str(pb)] in sh.calls
    assert pb.read_text() == "Batch B1.\n\nCloses #5\n" and ["gh", "issue", "view", "5", "-R", "o/r", "--json", "state", "-q", ".state"] in sh.calls
    assert s.read_text().startswith("B1 shipped: #5") and (b1(sh)["pr"], b1(sh)["merged"], b1(sh)["state"], b1(sh)["open_issues"]) == (201, True, "running", [])
    assert ship_lock.holder(sh.lock) is None


def test_merge_says_when_the_patch_tag_is_skipped_for_a_bad_merge_sha(sh, capsys):
    locked(sh, capsys); backlog_state.update(backlog_state.path(sh.root), lambda d: backlog_state.batch(d, "B1").update({"version": "1.5.8"}))
    body = sh.wt / "b.md"; body.write_text("Batch B1.\n")
    sh.replies = {"maxapp ship": (0, "merged #201 as abc\n"), "gh pr view 201": (0, "null\n")}
    rc, out = ship(capsys, "B1", "merge", "--title", "B1: leads", "--body-file", str(body))
    assert rc == 0 and out.startswith("tag v1.5.8 skipped: no merge commit\nB1 shipped PR #201 1.5.8")


def test_with_closes_adds_one_keyword_line_per_missing_issue():
    assert backlog_ship.with_closes("Fixes #1, #2\n", [1, 2]) == "Fixes #1, #2\n\nCloses #2\n"
    assert backlog_ship.with_closes("", [5, 6]) == "Closes #5\nCloses #6\n"
    assert backlog_ship.with_closes("closes: #5, Resolved #6", [5, 6]) == "closes: #5, Resolved #6"
    assert backlog_ship.with_closes("Closes #20 and fixes#2", [2]) == "Closes #20 and fixes#2\n\nCloses #2\n"


def test_merge_uses_the_pr_body_file_and_reports_issues_left_open(sh, capsys):
    locked(sh, capsys); backlog_state.update(backlog_state.path(sh.root), lambda d: backlog_state.batch(d, "B1").update({"issues": [5, 6]}))
    (sh.wt / ".superlite").mkdir(); (sh.wt / ".superlite" / "pr-body.md").write_text("Fixes #5, #6\n")
    sh.replies = {"maxapp ship": (0, "merged #201 as abc\n"), "gh issue view 6": (0, "OPEN\n")}
    assert ship(capsys, "B1", "merge") == (0, f"B1 shipped PR #201 - summary={sh.sd / 'backlog' / 'B1.md'}\nOPEN #6\n")
    assert (sh.sd / "backlog" / "B1.pr-body.md").read_text() == "Fixes #5, #6\n\nCloses #6\n"
    assert [c[3] for c in sh.calls if c[:3] == ["gh", "issue", "view"]] == ["5", "6", "6"]
    assert (b1(sh)["open_issues"], b1(sh)["merged"]) == ([6], True)


def test_merge_counts_a_failed_issue_check_as_open(sh, capsys):
    locked(sh, capsys); sh.replies = {"maxapp ship": (0, "merged #201\n"), "gh issue view": (1, "HTTP 502")}
    assert ship(capsys, "B1", "merge")[1].endswith("\nOPEN #5\n") and b1(sh)["open_issues"] == [5]


def test_merge_refuses_an_unreadable_body_file(sh, capsys):
    locked(sh, capsys); f = sh.wt / "nope.md"
    assert ship(capsys, "B1", "merge", "--body-file", str(f)) == (2, f"refused: cannot read {f}\n")
    assert not any(c[:2] == ["maxapp", "ship"] for c in sh.calls)


def test_ship_accepts_and_ignores_plan(sh, capsys):
    assert ship(capsys, "B1", "release", "--plan", ".superlite") == (0, "B1 lock not held\n")


def test_merge_timeouts_red_checks_and_release(sh, capsys):
    locked(sh, capsys); sh.replies = {"maxapp ship": (3, "check tests failed\nsee https://x\n")}
    assert ship(capsys, "B1", "merge") == (6, "RED: check tests failed / see https://x; lock held: fix with fixers, commit, run merge again\n")
    sh.replies = {"maxapp ship": (4, "still running")}
    for k in range(1, 5):
        assert ship(capsys, "B1", "merge") == (0, f"RERUN: sl backlog ship B1 merge (run {k} of 5)\n")
    assert ship(capsys, "B1", "merge") == (3, "BLOCKED: maxapp ship timed out 5 times; lock released\n")
    assert ship_lock.holder(sh.lock) is None and b1(sh)["state"] == "parked"
    backlog_state.update(backlog_state.path(sh.root), lambda d: backlog_state.batch(d, "B1").update({"state": "running"})); locked(sh, capsys)
    assert ship(capsys, "B1", "release", "--park", "conflict in a.py") == (0, "B1 lock released, parked\n")
    assert ship_lock.holder(sh.lock) is None and (b1(sh)["state"], b1(sh)["reason"]) == ("parked", "conflict in a.py")


def test_merge_refuses_a_body_file_that_is_not_utf8_and_keeps_utf8_intact(sh, capsys):
    locked(sh, capsys); f = sh.wt / "bad.md"; f.write_bytes(b"\xff\xfe bad")
    assert ship(capsys, "B1", "merge", "--body-file", str(f)) == (2, f"refused: cannot read {f}\n")
    assert not any(c[:2] == ["maxapp", "ship"] for c in sh.calls)
    (sh.wt / ".superlite").mkdir(); pb = sh.wt / ".superlite" / "pr-body.md"; pb.write_bytes(b"\xff")
    assert ship(capsys, "B1", "merge")[0] == 2 and not any(c[:2] == ["maxapp", "ship"] for c in sh.calls)
    pb.write_text("Umlaut ä ✓\n", encoding="utf-8"); sh.replies = {"maxapp ship": (0, "merged #201\n")}
    assert ship(capsys, "B1", "merge")[0] == 0
    assert (sh.sd / "backlog" / "B1.pr-body.md").read_text(encoding="utf-8").startswith("Umlaut ä ✓")


LOST = ("refused: this session has no fleet environment (SUPERLITE_FLEET_ROLE and SUPERLITE_FLEET_WORKER unset), as a lead "
        "resumed after a crash has none, so it cannot ship as lead W1; B1 is parked: end your turn with Status: BLOCKED "
        "fleet env lost, then main runs sl backlog " + "start B1\n")
PLAIN = "refused: sl backlog ship B1 runs only in its lead W1\n"


def lose_env(monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_ROLE"); monkeypatch.delenv("SUPERLITE_FLEET_WORKER")


def test_a_lead_resumed_without_its_fleet_env_parks_its_batch_and_names_start(sh, capsys, monkeypatch):
    locked(sh, capsys); lose_env(monkeypatch); monkeypatch.chdir(sh.wt / "scripts")
    assert ship(capsys, "B1", "bump") == (2, LOST) and sh.calls == []
    x = b1(sh)
    assert (x["state"], x["reason"], x["parked_at"]) == ("parked", "lead W1 lost its fleet env (resumed after a crash)", 10_000)
    assert not ship_lock.holder(sh.lock)


def test_lost_env_parks_only_a_running_batch_from_inside_its_worktree(sh, capsys, monkeypatch):
    lose_env(monkeypatch); monkeypatch.chdir(sh.root)
    assert ship(capsys, "B1", "lock") == (2, PLAIN) and b1(sh)["state"] == "running"
    monkeypatch.chdir(sh.wt); monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W2")
    assert ship(capsys, "B1", "lock") == (2, PLAIN) and b1(sh)["state"] == "running"
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER")
    backlog_state.update(backlog_state.path(sh.root), lambda d: backlog_state.batch(d, "B1").update({"state": "needs_decision"}))
    assert ship(capsys, "B1", "lock") == (2, PLAIN) and b1(sh)["state"] == "needs_decision"


def test_lost_env_with_a_held_lock_of_another_batch_keeps_that_lock(sh, capsys, monkeypatch):
    ship_lock.acquire(sh.lock, B2, None, 9_000); lose_env(monkeypatch); monkeypatch.chdir(sh.wt)
    assert ship(capsys, "B1", "release") == (2, LOST)
    assert ship_lock.holder(sh.lock)["batch"] == "B2" and b1(sh)["state"] == "parked"


def test_env_lost_needs_both_vars_unset_and_the_worktree_cwd(sh, monkeypatch):
    b = b1(sh); monkeypatch.chdir(sh.wt)
    assert not backlog_ship._env_lost(b)
    lose_env(monkeypatch)
    assert backlog_ship._env_lost(b) and not backlog_ship._env_lost({**b, "worktree": None}) and not backlog_ship._env_lost({**b, "state": "parked"})
    monkeypatch.chdir(sh.root)
    assert not backlog_ship._env_lost(b)


# --- backlog_ship_582 -----------------------------------------------------------------------------------------------

def test_note_items_unverified_and_kind():
    assert backlog_ship.note_items("Unverified: app check (#12)\nKind: design (docs/plans/a.md)\n") == {"followups": [], "undone": [], "unverified": ["app check (#12)"], "scope": [], "kind": "design"}
    assert backlog_ship.note_items("") == {"followups": [], "undone": [], "unverified": [], "scope": [], "kind": None}
    assert backlog_ship.note_items("- unverified: suite green\nKind: code") == {"followups": [], "undone": [], "unverified": ["suite green"], "scope": [], "kind": None}


def test_with_closes_keeps_refs_and_kept_issues_open():
    assert backlog_ship.with_closes("Refs #5\n", [5, 6]) == "Refs #5\n\nCloses #6\n"
    assert backlog_ship.with_closes("", [5], keep_open=(5,)) == ""
    assert backlog_ship.with_closes("refs: #5", [5]) == "refs: #5"


def test_kept_open_examples():
    assert backlog_ship.kept_open("Refs #5", [5, 6], {"unverified": [], "kind": None}) == [5]
    assert backlog_ship.kept_open("", [5, 6], {"unverified": ["app check (#6)"], "kind": None}) == [6]
    assert backlog_ship.kept_open("", [5, "PIX-1"], {"unverified": [], "kind": "design"}) == [5, "PIX-1"]
    assert backlog_ship.kept_open("Refs PIX-1", [5, "PIX-1"], {"unverified": [], "kind": None}) == ["PIX-1"]
    assert backlog_ship.kept_open("", [56], {"unverified": ["check (#5)"], "kind": None}) == []


def notes(sh, text, body=None):
    d = sh.wt / ".superlite"; d.mkdir(exist_ok=True); (d / "notes.md").write_text(text)
    if body is not None:
        (d / "pr-body.md").write_text(body)


def test_merge_adds_no_closes_for_an_unverified_issue(sh, capsys):
    locked(sh, capsys); backlog_state.update(backlog_state.path(sh.root), lambda d: backlog_state.batch(d, "B1").update({"issues": [5, 6]}))
    notes(sh, "Unverified: running-app check (#6)\n", "Fixes #5\nRefs #6\n")
    sh.replies = {"maxapp ship": (0, "merged #201 as abc\n"), "gh issue view 6": (0, "OPEN\n")}
    rc, out = ship(capsys, "B1", "merge")
    assert rc == 0 and out.endswith("OPEN #6\n")
    assert (sh.sd / "backlog" / "B1.pr-body.md").read_text() == "Fixes #5\nRefs #6\n"
    assert (b1(sh)["unverified"], b1(sh)["kind"], b1(sh)["open_issues"]) == (["running-app check (#6)"], None, [6])


def test_merge_refuses_a_body_closing_a_kept_issue(sh, capsys):
    locked(sh, capsys)
    notes(sh, "Unverified: suite green (#5)\n", "Closes #5\n")
    rc, out = ship(capsys, "B1", "merge")
    assert rc == 2 and out.startswith("refused: #5 stays open") and "Refs #5" in out
    assert not any(c[:2] == ["maxapp", "ship"] for c in sh.calls)


def test_design_batch_closes_nothing(sh, capsys):
    locked(sh, capsys); notes(sh, "Kind: design (docs/plans/x.md)\n", "Refs #5\n")
    sh.replies = {"maxapp ship": (0, "merged #201 as abc\n"), "gh issue view 5": (0, "OPEN\n")}
    assert ship(capsys, "B1", "merge")[0] == 0
    assert "Closes" not in (sh.sd / "backlog" / "B1.pr-body.md").read_text() and b1(sh)["kind"] == "design"


def test_notes_prints_reason_and_full_notes_anywhere(sh, capsys, monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_ROLE")
    backlog_state.update(backlog_state.path(sh.root), lambda d: backlog_state.batch(d, "B1").update({"state": "parked", "reason": "Status: BLOCKED " + "a" * 900}))
    assert ship(capsys, "B1", "notes") == (0, "reason: Status: BLOCKED " + "a" * 900 + "\nno notes\n")
    notes(sh, "Ruling: " + "r" * 700 + "\n")
    assert ship(capsys, "B1", "notes")[1].endswith("Ruling: " + "r" * 700 + "\n")
    (sh.sd / "backlog").mkdir(exist_ok=True); (sh.sd / "backlog" / "B1.notes.md").write_text("Ruling: kept\n")
    assert ship(capsys, "B1", "notes")[1].endswith("Ruling: kept\n")
    assert ship(capsys, "B9", "notes")[0] == 2


def test_notes_ignores_cwd_when_batch_has_no_worktree(sh, capsys, monkeypatch, tmp_path):
    monkeypatch.delenv("SUPERLITE_FLEET_ROLE")
    (tmp_path / ".superlite").mkdir(); (tmp_path / ".superlite" / "notes.md").write_text("Ruling: stray\n")
    monkeypatch.chdir(tmp_path)
    backlog_state.update(backlog_state.path(sh.root), lambda d: backlog_state.batch(d, "B1").update({"worktree": None}))
    assert ship(capsys, "B1", "notes") == (0, "no notes\n")


def test_notes_strips_control_characters(sh, capsys, monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_ROLE")
    backlog_state.update(backlog_state.path(sh.root), lambda d: backlog_state.batch(d, "B1").update({"state": "parked", "reason": "r\x1b[31mx", "no_change": "n\x1b]0;t\x07y"}))
    (sh.sd / "backlog").mkdir(exist_ok=True); (sh.sd / "backlog" / "B1.notes.md").write_text("Ruling: k\x1b[2Jz\n")
    rc, out = ship(capsys, "B1", "notes")
    assert rc == 0 and "\x1b" not in out and "\x07" not in out and "Ruling: k[2Jz" in out


# --- backlog_ship_587_588 -------------------------------------------------------------------------------------------
# #587 (pushed branch merges, done only cleans up) and #588 (queue place, bare --wait, healthy waits) of sl backlog ship.

PUSHED = {"git rev-parse --abbrev-ref HEAD": (0, "superlite/b1\n"), "git branch -r --list origin/superlite/b1": (0, "  origin/superlite/b1\n"),
          "git symbolic-ref": (0, "origin/main\n")}


def test_pushed_branch_merges_not_rebases(sh, capsys):
    sh.replies = dict(PUSHED)
    rc, out = ship(capsys, "B1", "lock")
    assert rc == 0 and out == "B1 merged origin/main into superlite/b1 (on origin: no rebase)\nB1 lock held\n"
    i, j = sh.calls.index(["git", "merge", "--no-edit", "origin/superlite/b1"]), sh.calls.index(["git", "merge", "--no-edit", "origin/main"])
    assert i < j and not any(c[:2] == ["git", "rebase"] for c in sh.calls)


def test_unpushed_branch_still_rebases(sh, capsys):
    sh.replies = {"git rev-parse --abbrev-ref HEAD": (0, "superlite/b1\n"), "git branch -r --list": (0, ""), "git symbolic-ref": (0, "origin/main\n")}
    assert ship(capsys, "B1", "lock") == (0, "B1 lock held\n")
    assert ["git", "rebase", "origin/main"] in sh.calls and not any(c[:2] == ["git", "merge"] for c in sh.calls)


def test_merge_conflict_keeps_lock(sh, capsys):
    sh.replies = {"git merge --no-edit origin/main": (1, "CONFLICT"), "git diff --name-only --diff-filter=U": (0, "a.py\n"), **PUSHED}
    assert ship(capsys, "B1", "lock") == (5, "CONFLICT: a.py; lock held: resolve with fixers, git commit, then run lock again\n")
    assert ship_lock.holder(sh.lock)["batch"] == "B1" and ["git", "merge", "--abort"] not in sh.calls


def test_from_main_merge_conflict_aborts(fm, capsys):
    sh = fm
    sh.replies = {"git merge --no-edit origin/main": (1, "CONFLICT"), "git diff --name-only --diff-filter=U": (0, "a.py\n"), **PUSHED, "maxapp ship -C": (0, SHIPPED)}
    assert go(capsys) == (5, "CONFLICT: a.py; merge aborted; lock released, B1 parked: sl backlog start B1 resumes its lead to fix it\n")
    assert ["git", "merge", "--abort"] in sh.calls and ship_lock.holder(sh.lock) is None and b1(sh)["state"] == "parked"
    assert not any(c[:2] == ["git", "rebase"] for c in sh.calls)


def test_from_main_pushed_merge_succeeds(fm, capsys):
    sh = fm
    sh.replies.update(PUSHED)
    rc, out = go(capsys)
    assert rc == 0 and out.startswith("B1 merged origin/main into superlite/b1 (on origin: no rebase)\n")


def test_bare_wait_blocks_until_free(sh, capsys, monkeypatch):
    ship_lock.acquire(sh.lock, B2, None, 9_000); sh.live = {AG, "sl-x-w5"}
    slept = []
    def sleep(s):
        slept.append(s)
        if len(slept) == 50:
            ship_lock.release(sh.lock, "B2")
    monkeypatch.setattr(backlog_ship, "_sleep", sleep)
    rc, out = ship(capsys, "B1", "lock", "--wait")
    assert rc == 0 and len(slept) == 50 and sum(slept) > 500 and out.endswith("B1 lock held\n")


def test_wait_line_names_queue_place(sh, capsys):
    ship_lock.acquire(sh.lock, B2, None, 9_000)
    b3 = {"batch": "B3", "lead": "W6", "agent": "sl-x-w6", "repo": "o/r"}
    sh.live = {AG, "sl-x-w5", "sl-x-w6"}
    assert ship(capsys, "B1", "lock", "--wait", "0") == (0, "WAIT: ship lock held by B2 (W5), queue place 1 of 1; run sl backlog ship B1 lock again, or add --wait to queue until free\n")
    ship_lock.release(sh.lock, "B1")
    assert not ship_lock.acquire(sh.lock, b3, sh.live, 9_500)["acquired"]
    ship_lock.release(sh.lock, "B2")
    assert ship(capsys, "B1", "lock", "--wait", "0") == (0, "WAIT: ship lock free, B3 (W6) is first in the queue, queue place 2 of 2; run sl backlog ship B1 lock again, or add --wait to queue until free\n")


def test_healthy_wait_not_counted(sh, capsys):
    locked(sh, capsys)
    sh.replies = {"maxapp ship": (4, "still running"), "gh pr view": pr()}
    rc, out = ship(capsys, "B1", "merge")
    assert (rc, out) == (0, "RERUN: sl backlog ship B1 merge (PR #12 BEHIND, 2 checks pending; healthy wait 1 of 30, not counted)\n")
    assert not b1(sh).get("ship_runs") and b1(sh)["ship_waits"] == 1
    assert any(c[:3] == ["gh", "pr", "view"] and "-R" in c and "number,state,mergeStateStatus,statusCheckRollup" in c for c in sh.calls)


def test_red_check_counts(sh, capsys):
    locked(sh, capsys)
    sh.replies = {"maxapp ship": (4, "x"), "gh pr view": pr(rollup=[{"status": "COMPLETED", "conclusion": "FAILURE"}])}
    assert ship(capsys, "B1", "merge") == (0, "RERUN: sl backlog ship B1 merge (run 1 of 5)\n")
    assert b1(sh)["ship_runs"] == 1 and not b1(sh).get("ship_waits")


@pytest.mark.parametrize("reply", [pr(merge="DIRTY"), pr(state="CLOSED"), (1, "boom"), (0, "not json")])
def test_dirty_or_unreadable_pr_counts(sh, capsys, reply):
    locked(sh, capsys)
    sh.replies = {"maxapp ship": (4, "x"), "gh pr view": reply}
    assert ship(capsys, "B1", "merge") == (0, "RERUN: sl backlog ship B1 merge (run 1 of 5)\n")
    assert b1(sh)["ship_runs"] == 1


def test_thirty_healthy_waits_then_counted(sh, capsys):
    locked(sh, capsys)
    sh.replies = {"maxapp ship": (4, "x"), "gh pr view": pr()}
    for k in range(1, 31):
        rc, out = ship(capsys, "B1", "merge")
        assert rc == 0 and f"healthy wait {k} of 30, not counted" in out
    assert ship(capsys, "B1", "merge") == (0, "RERUN: sl backlog ship B1 merge (run 1 of 5)\n")
    assert b1(sh)["ship_waits"] == 30 and b1(sh)["ship_runs"] == 1


def test_done_never_runs_maxapp(dn, capsys, monkeypatch):
    sh = dn
    seen = []
    monkeypatch.setattr(backlog_shipped, "_shipped", lambda p, sd, root, b, wt, push=True, head=None: seen.append((push, head, wt)) or ["B1 shipped"])
    sh.replies = {"gh pr view 262 -R o/r --json headRefOid": (0, "abc123\n"), "gh pr view": (0, "MERGED\n")}
    assert ship(capsys, "B1", "done", "--pr", "262") == (0, "B1 shipped\n")
    assert not any(c[:1] == ["maxapp"] for c in sh.calls)
    assert seen == [(False, "abc123", seen[0][2])]


# --- backlog_ship_conflict_retry_1074_1075 --------------------------------------------------------------------------
# #1074: a lock rerun after a resolved CONFLICT compares the tree before the first sync; #1075: merge retries a transient GitHub error once.

GQL = "gh pr merge 201 failed: GraphQL: Something went wrong while executing your query. (mergePullRequest)"
RETRY = "maxapp ship hit a transient GitHub error; retried once after 15 s"


def test_transient():
    assert backlog_ship.transient(GQL)
    assert backlog_ship.transient("HTTP 502: Bad Gateway (https://api.github.com/graphql)")
    assert backlog_ship.transient("was submitted too quickly")
    assert backlog_ship.transient("Service Unavailable")
    assert not backlog_ship.transient("gh pr merge 201 failed: Pull request is not mergeable")
    assert not backlog_ship.transient("")


def test_transient_ignores_a_bare_timeout():
    assert not backlog_ship.transient("gh pr merge 201 failed: context deadline exceeded (timeout)")
    assert backlog_ship.transient("504 Gateway Timeout")


def test_conflict_rerun_names_the_rebased_tree(real, capsys):
    put(real.seed, "f.txt", "origin\n")
    g(real.seed, "push", "origin", "main")
    rc, out = ship(capsys, "B1", "lock")
    assert rc == 5 and out.startswith("CONFLICT: f.txt")
    (real.wt / "f.txt").write_text("both\n")
    g(real.wt, "add", "f.txt")
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@e", "rebase", "--continue"], cwd=str(real.wt), check=True, capture_output=True, env={**env, "GIT_EDITOR": "true"})
    rc, out = ship(capsys, "B1", "lock")
    first = out.splitlines()[0]
    assert rc == 0 and first.startswith("TREE: changed by the sync (") and first.endswith("run the full suite once (sl run_tests --full) before bump")
    assert b1(real).get("sync_before_tree") is None


def test_second_conflict_keeps_the_first_tree(sh, capsys, monkeypatch):
    seq(sh, monkeypatch, trees=["t1", "t2"])
    sh.replies = {"git rebase": (1, "CONFLICT"), "git diff --name-only --diff-filter=U": (0, "a.py\n")}
    assert ship(capsys, "B1", "lock")[0] == 5 and b1(sh)["sync_before_tree"] == "t1"
    assert ship(capsys, "B1", "lock")[0] == 5 and b1(sh)["sync_before_tree"] == "t1"


def test_clean_rerun_uses_and_clears_the_stored_tree(sh, capsys, monkeypatch):
    backlog_state.update(backlog_state.path(sh.root), lambda d: backlog_state.batch(d, "B1").update({"sync_before_tree": "t1"}))
    seen = []
    monkeypatch.setattr(backlog_ship, "tree_line", lambda wt, before: seen.append(before))
    seq(sh, monkeypatch, trees=["t2"])
    assert ship(capsys, "B1", "lock")[0] == 0
    assert seen == ["t1"] and b1(sh).get("sync_before_tree") is None


def test_release_clears_the_stored_tree(sh, capsys):
    locked(sh, capsys)
    backlog_state.update(backlog_state.path(sh.root), lambda d: backlog_state.batch(d, "B1").update({"sync_before_tree": "t1"}))
    assert ship(capsys, "B1", "release")[0] == 0
    assert b1(sh).get("sync_before_tree") is None


def merge(sh, capsys, monkeypatch, ships):
    locked(sh, capsys)
    sleeps = seq(sh, monkeypatch, ships=ships)
    body = sh.wt / "b.md"
    body.write_text("Batch B1.\n")
    rc, out = ship(capsys, "B1", "merge", "--title", "B1: leads", "--body-file", str(body))
    return rc, out, sleeps, len([c for c in sh.calls if c[:2] == ["maxapp", "ship"]])


def test_merge_retries_a_graphql_error_once(sh, capsys, monkeypatch):
    rc, out, sleeps, n = merge(sh, capsys, monkeypatch, [(1, GQL), (0, "merged #201 as abc\n")])
    assert rc == 0 and RETRY in out and "B1 shipped PR #201" in out and sleeps == [15] and n == 2
    assert out.splitlines()[0] == RETRY


def test_merge_blocks_after_a_second_transient_error(sh, capsys, monkeypatch):
    rc, out, sleeps, n = merge(sh, capsys, monkeypatch, [(1, GQL), (1, GQL)])
    lines = out.splitlines()
    assert rc == 3 and lines[0] == RETRY and lines[-1].startswith("BLOCKED: maxapp ship failed (") and lines[-1].endswith("); lock held") and n == 2


def test_merge_never_retries_a_real_refusal(sh, capsys, monkeypatch):
    rc, out, sleeps, n = merge(sh, capsys, monkeypatch, [(1, "gh pr merge 201 failed: Pull request is not mergeable")])
    assert rc == 3 and n == 1 and sleeps == [] and RETRY not in out


@pytest.mark.parametrize("code", [3, 4])
def test_merge_never_retries_red_or_timeout(sh, capsys, monkeypatch, code):
    rc, out, sleeps, n = merge(sh, capsys, monkeypatch, [(code, "Something went wrong")])
    assert n == 1 and sleeps == [] and RETRY not in out and rc in (0, 6, 3)
    if code == 3:
        assert rc == 6 and out.startswith("RED:")


# --- backlog_ship_done ----------------------------------------------------------------------------------------------

def test_done_records_a_hand_shipped_batch(dn, capsys):
    sh = dn
    setb(sh, state="parked", reason="merge denied", version="1.5.20")
    ship_lock.acquire(sh.lock, {"batch": "B1", "lead": "W1", "agent": AG, "repo": "o/r"}, None, 9_000)
    sh.replies = {"gh pr view": (0, "MERGED\n")}
    rc, out = ship(capsys, "B1", "done", "--pr", "262")
    assert rc == 0 and out.splitlines()[0] == f"B1 shipped PR #262 1.5.20 summary={sh.sd / 'backlog' / 'B1.md'}"
    assert out.splitlines()[1].startswith(f"B1 worktree {sh.wt} removed")
    r = b1(sh)
    assert (r["state"], r["pr"], r["merged"], r["version"], r["open_issues"]) == ("shipped", 262, True, "1.5.20", [])
    assert ship_lock.holder(sh.lock) is None
    assert ("stop", ["W1"]) in sh.stops
    assert not any(c[:1] == ["maxapp"] for c in sh.calls)
    assert (sh.sd / "backlog" / "B1.md").is_file()


def test_done_is_main_only_and_needs_a_merged_pr(dn, capsys, monkeypatch):
    sh = dn
    def check(expect):
        out = ship(capsys, *expect[0])
        if isinstance(expect[1], tuple):
            assert out == expect[1]
        else:
            assert out[0] == 3 and out[1].startswith("BLOCKED: cannot read PR #262")
        assert b1(sh)["merged"] is False or not b1(sh).get("merged")
        assert sh.stops == []
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W1")
    check((("B1", "done", "--pr", "262"), (2, "refused: sl backlog ship B1 done runs only in the main session\n")))
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER")
    check((("B1", "done"), (2, "refused: done needs --pr N\n")))
    sh.replies = {"gh pr view": (0, "OPEN\n")}
    check((("B1", "done", "--pr", "262"), (2, "refused: PR #262 is OPEN, not merged\n")))
    sh.replies = {"gh pr view": (1, "no such PR")}
    check((("B1", "done", "--pr", "262"), None))
    setb(sh, state="shipped")
    check((("B1", "done", "--pr", "262"), (2, "refused: B1 is shipped, not planned, running or parked\n")))


def test_done_takes_the_version_flag_and_names_open_issues(dn, capsys):
    sh = dn
    sh.replies = {"gh pr view": (0, "MERGED\n"), "gh issue view": (0, "OPEN\n")}
    rc, out = ship(capsys, "B1", "done", "--pr", "262", "--version", "1.6.0")
    assert rc == 0
    assert f"B1 shipped PR #262 1.6.0 summary={sh.sd / 'backlog' / 'B1.md'}" in out.splitlines()
    assert "B1 OPEN #5" in out.splitlines()
    r = b1(sh)
    assert r["version"] == "1.6.0" and r["open_issues"] == [5]


def test_done_still_refuses_a_shipped_batch(dn, capsys):
    setb(dn, state="shipped")
    assert ship(capsys, "B1", "done", "--pr", "262") == (2, "refused: B1 is shipped, not planned, running or parked\n")


def test_done_records_a_planned_batch_without_lead_or_worktree(dn, capsys):
    sh = dn
    setb(sh, state="planned", lead=None, worktree=None, agent=None)
    sh.replies = {"gh pr view": (0, "MERGED\n")}
    rc, out = ship(capsys, "B1", "done", "--pr", "262", "--version", "1.2.3")
    assert rc == 0 and out.splitlines()[0].startswith("B1 shipped PR #262")
    r = b1(sh)
    assert r["state"] == "shipped" and r["merged"] is True
    assert sh.stops == []
    assert not any(c[:2] == ["maxapp", "ship"] for c in sh.calls)
    assert (sh.sd / "backlog" / "B1.md").is_file()


def test_done_with_a_vanished_worktree_folder_never_runs_maxapp_on_none(dn, capsys):
    sh = dn
    setb(sh, state="parked", worktree=str(sh.root / "gone"), version="1.2.3")
    sh.replies = {"gh pr view": (0, "MERGED\n")}
    assert ship(capsys, "B1", "done", "--pr", "262")[0] == 0
    assert not any(c[:2] == ["maxapp", "ship"] for c in sh.calls)


# --- backlog_ship_from_main -----------------------------------------------------------------------------------------

def test_from_main_ships_a_parked_batch(fm, capsys):
    sh = fm
    assert go(capsys) == (0, f"tag v1.5.8 skipped: no merge commit\nB1 shipped PR #301 1.5.8 summary={sh.sd / 'backlog' / 'B1.md'}\n")
    r = b1(sh)
    assert (r["state"], r["pr"], r["merged"], r["version"], r["open_issues"]) == ("shipped", 301, True, "1.5.8", [])
    assert ship_lock.holder(sh.lock) is None
    assert ("stop", ["W1"]) in sh.stops
    pb = sh.sd / "backlog" / "B1.pr-body.md"
    assert ["git", "fetch", "origin"] in sh.calls and ["git", "rebase", "origin/main"] in sh.calls
    assert ["maxapp", "ship", "-C", str(sh.wt), "--timeout", "8", "--title", "B1: #5", "--body-file", str(pb)] in sh.calls
    assert ["bash", "scripts/bump-version.sh", "1.5.9"] not in sh.calls
    assert pb.read_text() == "Closes #5\n" and (sh.sd / "backlog" / "B1.md").is_file()


def test_from_main_bumps_again_when_main_has_the_version(fm, capsys):
    sh = fm
    sh.replies["git show origin/main:package.json"] = (0, '{"version": "1.5.8"}\n')
    rc, out = go(capsys)
    lines = out.splitlines()
    assert rc == 0 and lines[0] == "B1 version 1.5.9 (origin/main is at 1.5.8)"
    assert lines[1] == "tag v1.5.9 skipped: no merge commit"
    assert lines[2] == f"B1 shipped PR #301 1.5.9 summary={sh.sd / 'backlog' / 'B1.md'}"
    assert ["bash", "scripts/bump-version.sh", "1.5.9"] in sh.calls and ["git", "commit", "-am", "Bump version to 1.5.9"] in sh.calls
    assert b1(sh)["version"] == "1.5.9"
    setb(sh, state="parked", merged=False, version="1.5.8")
    sh.replies["git show origin/main:package.json"] = (0, '{"version": "1.5.10"}\n')
    rc, out = go(capsys)
    assert out.splitlines()[0] == "B1 version 1.5.11 (origin/main is at 1.5.10)"
    setb(sh, state="parked", merged=False, version="1.5.8")
    sh.replies["git show origin/main:package.json"] = (1, "fatal")
    assert go(capsys) == (3, "BLOCKED: cannot read the version on origin/main; lock released, B1 parked: run sl backlog ship B1 merge --from-main again\n")
    assert ship_lock.holder(sh.lock) is None and b1(sh)["state"] == "parked"


def test_from_main_refusals(fm, capsys, monkeypatch):
    sh = fm
    assert ship(capsys, "B1", "lock", "--from-main") == (2, "refused: --from-main goes only with merge\n")
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W1")
    assert go(capsys) == (2, "refused: sl backlog ship B1 merge --from-main runs only in the main session\n")
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER")
    backlog_state.update(backlog_state.path(sh.root), lambda d: d.update({"approved_ship": None}))
    assert go(capsys) == (2, "refused: no ship approval recorded (sl backlog decide)\n")
    backlog_state.update(backlog_state.path(sh.root), lambda d: d.update({"approved_ship": APPROVED}))
    setb(sh, state="running")
    assert go(capsys) == (2, "refused: B1 is running, not parked (main ships a parked batch only)\n")
    setb(sh, state="parked", version=None)
    assert go(capsys) == (2, "refused: B1 has no version yet (its lead never ran bump)\n")
    setb(sh, version="1.5.8")
    sh.replies["git status --porcelain"] = (0, " M a.py\n")
    assert go(capsys) == (2, "refused: uncommitted changes in the worktree\n")
    del sh.replies["git status --porcelain"]
    gone = sh.wt / "gone"
    setb(sh, worktree=str(gone))
    assert go(capsys) == (2, f"refused: worktree {gone} is gone\n")
    assert sh.stops == [] and not sh.lock.exists() and b1(sh)["state"] == "parked"
    assert not any(c[:3] == ["maxapp", "ship", "-C"] for c in sh.calls)


def test_from_main_waits_for_another_batch(fm, capsys):
    sh = fm
    ship_lock.acquire(sh.lock, B2, None, 9_000); sh.live = {AG, "sl-x-w5"}
    assert go(capsys, "--wait", "0") == (0, "WAIT: ship lock held by B2 (W5), queue place 1 of 1; run sl backlog ship B1 merge --from-main again, or add --wait to queue until free\n")
    assert ship_lock.holder(sh.lock)["batch"] == "B2"
    assert ["git", "fetch", "origin"] not in sh.calls


def test_from_main_rerun_keeps_the_lock_as_main(fm, capsys):
    sh = fm
    sh.replies["maxapp ship -C"] = (4, "running")
    assert go(capsys) == (0, "RERUN: sl backlog ship B1 merge --from-main (run 1 of 5)\n")
    assert ship_lock.holder(sh.lock) == {"batch": "B1", "lead": "main", "agent": None, "repo": "o/r", "time": 10_000}
    assert b1(sh)["state"] == "parked" and sh.stops == []
    assert go(capsys) == (0, "RERUN: sl backlog ship B1 merge --from-main (run 2 of 5)\n")


def test_from_main_conflict_aborts_and_releases(fm, capsys):
    sh = fm
    sh.replies["git rebase origin"] = (1, "CONFLICT")
    sh.replies["git diff --name-only --diff-filter=U"] = (0, "a.py\nb.py\n")
    assert go(capsys) == (5, "CONFLICT: a.py b.py; rebase aborted; lock released, B1 parked: sl backlog start B1 resumes its lead to fix it\n")
    assert ["git", "rebase", "--abort"] in sh.calls and ship_lock.holder(sh.lock) is None
    assert b1(sh)["reason"].startswith("CONFLICT: a.py b.py")
    assert not any(c[:3] == ["maxapp", "ship", "-C"] for c in sh.calls)


def test_from_main_red_and_failure_release_and_park(fm, capsys):
    sh = fm
    sh.replies["maxapp ship -C"] = (3, "check unit failed")
    assert go(capsys) == (6, "RED: check unit failed; lock released, B1 parked: sl backlog start B1 resumes its lead to fix it\n")
    r = b1(sh)
    assert r["reason"] == "RED: check unit failed" and not r["merged"] and ship_lock.holder(sh.lock) is None
    sh.replies["maxapp ship -C"] = (1, "gh failed")
    assert go(capsys) == (3, "BLOCKED: maxapp ship failed (gh failed); lock released, B1 parked: run sl backlog ship B1 merge --from-main again\n")
    assert ship_lock.holder(sh.lock) is None


def test_from_main_names_open_issues(fm, capsys):
    sh = fm
    sh.replies["gh issue view"] = (0, "OPEN\n")
    rc, out = go(capsys)
    assert rc == 0 and "B1 OPEN #5" in out.splitlines() and b1(sh)["open_issues"] == [5]


def test_from_main_compares_versions_as_integers(fm, capsys):
    sh = fm
    setb(sh, version="1.5.10")
    (sh.wt / "package.json").write_text('{"version": "1.5.10"}')
    sh.replies["git show origin/main:package.json"] = (0, '{"version": "1.5.9"}\n')
    rc, out = go(capsys)
    assert rc == 0 and any(ln.startswith("B1 shipped PR #301 1.5.10 ") for ln in out.splitlines())
    assert ["bash", "scripts/bump-version.sh", "1.5.10"] not in sh.calls and not any(c[:2] == ["bash", "scripts/bump-version.sh"] for c in sh.calls)


def test_from_main_failed_bump_resets_the_worktree(fm, capsys):
    sh = fm
    sh.replies["git show origin/main:package.json"] = (0, '{"version": "1.5.8"}\n')
    sh.replies["bash scripts/bump-version.sh"] = (1, "boom")
    assert go(capsys) == (3, "BLOCKED: bash scripts/bump-version.sh failed: boom; lock released, B1 parked: run sl backlog ship B1 merge --from-main again\n")
    reset = ["git", "reset", "--hard", "HEAD"]
    assert reset in sh.calls and sh.calls.index(reset) > sh.calls.index(["bash", "scripts/bump-version.sh", "1.5.9"])
    assert ship_lock.holder(sh.lock) is None and not any(c[:2] == ["maxapp", "ship"] for c in sh.calls)
    del sh.replies["bash scripts/bump-version.sh"]
    sh.calls.clear()
    setb(sh, state="parked", merged=False, version="1.5.8")
    sh.replies["git commit -am"] = (1, "nothing")
    assert go(capsys) == (3, "BLOCKED: git commit failed: nothing; lock released, B1 parked: run sl backlog ship B1 merge --from-main again\n")
    assert reset in sh.calls and ship_lock.holder(sh.lock) is None


def test_from_main_rerun_skips_sync_and_bump(fm, capsys):
    sh = fm
    sh.replies["git show origin/main:package.json"] = (0, '{"version": "1.5.8"}\n')
    sh.replies["maxapp ship -C"] = (4, "running")
    rc, out = go(capsys)
    assert rc == 0 and out.splitlines() == ["B1 version 1.5.9 (origin/main is at 1.5.8)", "RERUN: sl backlog ship B1 merge --from-main (run 1 of 5)"]
    sh.calls.clear()
    sh.replies["maxapp ship -C"] = (0, SHIPPED)
    assert go(capsys) == (0, f"tag v1.5.9 skipped: no merge commit\nB1 shipped PR #301 1.5.9 summary={sh.sd / 'backlog' / 'B1.md'}\n")
    assert not any(c[:2] in (["git", "fetch"], ["git", "rebase"], ["git", "show"], ["bash", "scripts/bump-version.sh"]) for c in sh.calls)
    assert any(c[:3] == ["maxapp", "ship", "-C"] for c in sh.calls)
    assert b1(sh)["version"] == "1.5.9"


def test_from_main_takes_over_its_lead_lock(fm, capsys):
    sh = fm
    ship_lock.acquire(sh.lock, {"batch": "B1", "lead": "W1", "agent": AG, "repo": "o/r"}, None, 9_000)
    sh.live = {AG}
    sh.replies["maxapp ship -C"] = (4, "running")
    assert go(capsys) == (0, "RERUN: sl backlog ship B1 merge --from-main (run 1 of 5)\n")
    assert ["git", "fetch", "origin"] in sh.calls and ["git", "rebase", "origin/main"] in sh.calls
    assert ship_lock.holder(sh.lock) == {"batch": "B1", "lead": "main", "agent": None, "repo": "o/r", "time": 10_000}
    sh.replies["maxapp ship -C"] = (0, SHIPPED)
    assert go(capsys)[0] == 0 and ship_lock.holder(sh.lock) is None


# --- backlog_ship_jira_469 ------------------------------------------------------------------------------------------

def acli(sh, *verbs):
    return [c for c in sh.calls if c[:1] == ["acli"] and (not verbs or c[3] in verbs)]


def test_with_closes_skips_jira_keys():
    assert backlog_ship.with_closes("", [5, "PIX-1"]) == "Closes #5\n"
    assert backlog_ship.with_closes("", ["PIX-1"]) == ""


def test_open_issues_reads_gh_and_acli(sh):
    sh.replies = {"gh issue view 5": (0, "CLOSED\n"), "gh issue view 6": (0, "OPEN\n"),
                  "acli jira workitem view PIX-1": view("done"), "acli jira workitem view PIX-2": view("new")}
    assert backlog_ship.open_issues("o/r", [5, 6], sh.root) == [6]
    assert backlog_ship.open_issues("o/r", ["PIX-1", "PIX-2"], sh.root) == ["PIX-2"]
    assert ["acli", "jira", "workitem", "view", "PIX-1", "--fields", "status", "--json"] in sh.calls
    sh.replies = {"acli jira workitem view PIX-1": (1, "boom"), "acli jira workitem view PIX-2": view("new")}
    assert backlog_ship.open_issues("o/r", ["PIX-1", "PIX-2"], sh.root) == ["PIX-1", "PIX-2"]


def test_open_issues_retries_only_github_numbers(sh, monkeypatch):
    sleeps = []
    monkeypatch.setattr(backlog_ship, "_sleep", sleeps.append)
    sh.replies = {"gh issue view": (0, "OPEN\n"), "acli jira workitem view": view("new")}
    assert backlog_ship.open_issues("o/r", [5, "PIX-1"], sh.root) == [5, "PIX-1"] and sleeps == [10]
    assert len(acli(sh)) == 1
    sleeps.clear()
    assert backlog_ship.open_issues("o/r", ["PIX-1"], sh.root) == ["PIX-1"] and sleeps == []
    assert backlog_ship.open_issues("o/r", [5], sh.root, retry=False) == [5] and sleeps == []
    sh.replies = {"gh issue view": (0, "CLOSED\n")}
    assert backlog_ship.open_issues("o/r", [5], sh.root) == [] and sleeps == []


def test_close_jira_comments_then_transitions_each_open_key(sh):
    sh.replies = {"acli jira workitem view": view("new")}
    assert backlog_ship.close_jira("o/r", [5, "PIX-1"], 201, {"id": "B1", "version": "1.5.8"}, sh.root) == []
    assert sh.calls == [
        ["acli", "jira", "workitem", "view", "PIX-1", "--fields", "status", "--json"],
        ["acli", "jira", "workitem", "comment", "create", "--key", "PIX-1", "--body",
         "Shipped in https://github.com/o/r/pull/201 (superlite batch B1, version 1.5.8)."],
        ["acli", "jira", "workitem", "transition", "--key", "PIX-1", "--status", "Done", "--yes"]]


def test_close_jira_skips_a_key_already_done(sh):
    sh.replies = {"acli jira workitem view": view("done")}
    assert backlog_ship.close_jira("o/r", ["PIX-1"], 201, {"id": "B1"}, sh.root) == []
    assert [c[3] for c in acli(sh)] == ["view"]


def test_close_jira_names_each_failed_step(sh):
    sh.replies = {"acli jira workitem view": view("new"), "acli jira workitem comment": (1, "boom\n"),
                  "acli jira workitem transition": (1, "denied\n")}
    assert backlog_ship.close_jira("o/r", ["PIX-1"], 201, {"id": "B1"}, sh.root) == ["jira PIX-1: comment failed: boom", "jira PIX-1: transition failed: denied"]
    assert [c[3] for c in acli(sh)] == ["view", "comment", "transition"]


def test_merge_runs_the_cleanup_before_maxapp_ship_and_marks_cleaned(sh, capsys, monkeypatch):
    locked(sh, capsys)
    def fake(root, wt, branch, bid):
        sh.calls.append(("cleanup", str(wt), branch, bid)); return "B1 project cleanup: exit 3"
    monkeypatch.setattr(backlog_shipped, "project_cleanup", fake)
    backlog_state.update(backlog_state.path(sh.root), lambda d: backlog_state.batch(d, "B1").update({"branch": "superlite/b1-x"}))
    sh.replies = {"maxapp ship": (0, "merged #201\n")}
    rc, out = ship(capsys, "B1", "merge")
    assert rc == 0 and out.splitlines()[0] == "B1 project cleanup: exit 3"
    names = [c[0] for c in sh.calls]
    assert ("cleanup", str(sh.wt), "superlite/b1-x", "B1") in sh.calls and names.index("cleanup") < names.index("maxapp")
    assert b1(sh)["cleaned"] is True


def test_merge_jira_batch_closes_and_reports(sh, capsys, quiet, monkeypatch):
    locked(sh, capsys); issues(sh, "PIX-1", "PIX-2")
    states = {"PIX-1": [view("new"), view("done")], "PIX-2": [view("new")]}
    def run(cmd, cwd, timeout=None):
        sh.calls.append(cmd)
        if cmd[:1] == ["maxapp"]:
            return 0, "merged #201\n"
        if cmd[:4] == VIEW:
            s = states[cmd[4]]; return s.pop(0) if len(s) > 1 else s[0]
        if cmd[:4] == ["acli", "jira", "workitem", "transition"] and cmd[5] == "PIX-2":
            return 1, "no transition\nfor you\n"
        return 0, ""
    monkeypatch.setattr(backlog_ship, "_run", run)
    rc, out = ship(capsys, "B1", "merge")
    assert rc == 0 and out.endswith("OPEN PIX-2\njira PIX-2: transition failed: no transition / for you\n")
    maxapp = next(c for c in sh.calls if c[:1] == ["maxapp"])
    assert maxapp[maxapp.index("--title") + 1] == "B1: PIX-1 PIX-2"
    assert "Closes" not in (sh.sd / "backlog" / "B1.pr-body.md").read_text()
    assert b1(sh)["open_issues"] == ["PIX-2"]


def test_done_closes_jira_too(sh, capsys, quiet, monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_ROLE", raising=False); monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setitem(sys.modules, "superlite.fleet.cli", types.SimpleNamespace(stop=lambda sd, ids: None))
    monkeypatch.setattr(backlog_shipped, "_run", lambda cmd, cwd, timeout=None: (0, ""))
    issues(sh, "PIX-1", state="parked")
    ship_lock.acquire(sh.lock, {"batch": "B1", "lead": "W1", "agent": AG, "repo": "o/r"}, None, 9_000)
    sh.replies = {"gh pr view": (0, "MERGED\n"), "acli jira workitem view": view("new")}
    rc, out = ship(capsys, "B1", "done", "--pr", "201")
    assert rc == 0
    assert [c[3] for c in acli(sh)][:3] == ["view", "comment", "transition"]


def test_red_ship_leaves_cleaned_unset_so_done_cleans_later(sh, capsys, quiet):
    locked(sh, capsys)
    sh.replies = {"maxapp ship": (3, "RED: tests\n")}
    rc, out = ship(capsys, "B1", "merge")
    assert rc == 6
    assert not b1(sh).get("cleaned")


# --- backlog_ship_lock_dirty_1134 -----------------------------------------------------------------------------------
# #1134: lock refuses uncommitted work before it takes the lock; a sync that fails without a conflict stores no base tree.

STATUS = ["git", "status", "--porcelain"]
OWNER = {"batch": "B1", "lead": "W1", "agent": AG, "repo": "o/r"}
BOOM = {"git rebase": (1, "fatal: boom"), "git diff --name-only --diff-filter=U": (0, "")}
BLOCKED = "BLOCKED: git rebase origin/main failed: fatal: boom; lock held: fix it, then run sl backlog ship B1 lock again\n"


def store(sh, tree):
    backlog_state.update(backlog_state.path(sh.root), lambda d: backlog_state.batch(d, "B1").update({"sync_before_tree": tree}))


def test_dirty_first_lock_refused_then_clean_rerun_ships_tested_tree(real, capsys):
    (real.wt / "f.txt").write_text("changed\n")
    head = g(real.wt, "rev-parse", "HEAD")
    rc, out = ship(capsys, "B1", "lock")
    assert (rc, out) == (2, "refused: uncommitted changes in the worktree (f.txt): commit them first, then run sl backlog ship B1 lock again; lock not taken\n")
    assert ship_lock.holder(real.lock) is None and b1(real).get("sync_before_tree") is None
    assert g(real.wt, "rev-parse", "HEAD") == head
    g(real.wt, "commit", "-am", "work")
    rc, out = ship(capsys, "B1", "lock")
    assert rc == 0 and out.splitlines()[0] == "TREE: unchanged by the sync: the tested tree ships, no full rerun"


def test_untracked_file_refused(sh, capsys):
    sh.replies = {"git status --porcelain": (0, "?? new.txt\n")}
    rc, out = ship(capsys, "B1", "lock")
    assert rc == 2 and "(new.txt)" in out and out.endswith("lock not taken\n")
    assert sh.calls == [STATUS] and ship_lock.holder(sh.lock) is None


def test_refusal_names_five_paths_and_the_rest(sh, capsys):
    sh.replies = {"git status --porcelain": (0, "".join(f" M {c}\n" for c in "abcdefg"))}
    rc, out = ship(capsys, "B1", "lock")
    assert rc == 2 and "(a, b, c, d, e, +2 more)" in out


def test_dirty_while_holding_after_conflict_keeps_lock_and_tree(sh, capsys):
    ship_lock.acquire(sh.lock, OWNER, None, 9_000)
    store(sh, "t1")
    sh.replies = {"git status --porcelain": (0, "UU a.py\n")}
    rc, out = ship(capsys, "B1", "lock")
    assert rc == 2 and out.endswith("; lock held\n")
    assert ship_lock.holder(sh.lock)["batch"] == "B1" and b1(sh)["sync_before_tree"] == "t1"
    assert not any(c[:2] == ["git", "fetch"] for c in sh.calls)


def test_failed_sync_without_conflict_blocks_and_stores_no_tree(sh, capsys, monkeypatch):
    seq(sh, monkeypatch, trees=["t1"])
    sh.replies = dict(BOOM)
    assert ship(capsys, "B1", "lock") == (3, BLOCKED)
    assert "sync_before_tree" not in b1(sh) and ship_lock.holder(sh.lock)["batch"] == "B1"


def test_failed_sync_keeps_a_stored_tree(sh, capsys, monkeypatch):
    store(sh, "t1")
    seq(sh, monkeypatch, trees=["t2"])
    sh.replies = dict(BOOM)
    assert ship(capsys, "B1", "lock") == (3, BLOCKED)
    assert b1(sh)["sync_before_tree"] == "t1"


def test_conflict_still_stores_the_tree(sh, capsys, monkeypatch):
    seq(sh, monkeypatch, trees=["t1"])
    sh.replies = {"git rebase": (1, "CONFLICT"), "git diff --name-only --diff-filter=U": (0, "a.py\n")}
    rc, out = ship(capsys, "B1", "lock")
    assert rc == 5 and out.startswith("CONFLICT: a.py") and b1(sh)["sync_before_tree"] == "t1"


# --- backlog_ship_notes_476 -----------------------------------------------------------------------------------------

def test_note_items_examples():
    assert backlog_ship.note_items("Ruling: x\nFollow-up: docs/tools.md lacks tell\n- Left undone: run the migration on prod\n") == {"followups": ["docs/tools.md lacks tell"], "undone": ["run the migration on prod"], "unverified": [], "scope": [], "kind": None}
    assert backlog_ship.note_items("Ruling: a; follow-up (outside B27's files): fix SKILL.md") == {"followups": [], "undone": [], "unverified": [], "scope": [], "kind": None}
    assert backlog_ship.note_items("Follow-up issue: x\x1b[2J\ty") == {"followups": ["x[2J y"], "undone": [], "unverified": [], "scope": [], "kind": None}
    assert backlog_ship.note_items("") == {"followups": [], "undone": [], "unverified": [], "scope": [], "kind": None}
    assert backlog_ship.note_items("Left undone: a") == {"followups": [], "undone": ["a"], "unverified": [], "scope": [], "kind": None}


def test_merge_keeps_notes_and_items(sh, capsys):
    locked(sh, capsys)
    (sh.wt / ".superlite").mkdir(exist_ok=True); (sh.wt / ".superlite" / "notes.md").write_text("Ruling: x\nFollow-up: y\nLeft undone: z\x07\n")
    sh.replies = {"maxapp ship": (0, "merged #201 as abc\n")}
    assert ship(capsys, "B1", "merge")[0] == 0
    assert (sh.sd / "backlog" / "B1.notes.md").read_text() == "Ruling: x\nFollow-up: y\nLeft undone: z\n"
    assert (b1(sh)["followups"], b1(sh)["undone"]) == (["y"], ["z"])


def test_merge_without_notes_writes_no_file(sh, capsys):
    locked(sh, capsys)
    sh.replies = {"maxapp ship": (0, "merged #201 as abc\n")}
    assert ship(capsys, "B1", "merge")[0] == 0
    assert not (sh.sd / "backlog" / "B1.notes.md").exists()
    assert (b1(sh).get("followups"), b1(sh).get("undone")) == ([], [])


def test_done_records_items(dn, capsys, monkeypatch):
    sh, seen = dn, []
    (sh.wt / ".superlite").mkdir(exist_ok=True); (sh.wt / ".superlite" / "notes.md").write_text("Follow-up: q")
    sh.replies = {"gh pr view": (0, "MERGED\n")}
    monkeypatch.setattr(backlog_shipped, "_shipped", lambda p, sd, root, b, wt, **kw: seen.append((b, kw)) or ["x"])
    assert ship(capsys, "B1", "done", "--pr", "262")[0] == 0
    assert b1(sh)["followups"] == ["q"] and seen[0][0]["followups"] == ["q"] and seen[0][0]["undone"] == []
    assert seen[0][1].get("push") is False


# --- backlog_ship_stuck_1291 ----------------------------------------------------------------------------------------
# #1291: sl backlog ship B merge stops on a check run that has a conclusion but is not COMPLETED (stuck) and names its rerun command.

STUCK = {"__typename": "CheckRun", "name": "test", "workflowName": "CI", "status": "IN_PROGRESS", "conclusion": "SUCCESS",
         "completedAt": "2026-11-20T10:00:00Z", "detailsUrl": "https://github.com/o/r/actions/runs/123456/job/789"}
DONE = {"__typename": "CheckRun", "name": "lint", "status": "COMPLETED", "conclusion": "SUCCESS", "detailsUrl": "https://github.com/o/r/actions/runs/123456/job/790"}
TEXT = "BLOCKED: PR #12 stuck check: test (status IN_PROGRESS, conclusion SUCCESS); rerun: gh run rerun 123456 -R o/r"
LEAD_TAIL = "; lock released, B1 parked: main runs the rerun, then sl backlog ship B1 merge --from-main\n"


@pytest.mark.parametrize("waits", [0, 30])
def test_stuck_check_stops_the_lead_merge(sh, capsys, waits):
    locked(sh, capsys)
    backlog_state.update(backlog_state.path(sh.root), lambda d: backlog_state.batch(d, "B1").update({"ship_waits": waits}))
    sh.replies = {"maxapp ship": (4, "timed out"), "gh pr view": pr(rollup=[STUCK, DONE])}
    assert ship(capsys, "B1", "merge") == (3, TEXT + LEAD_TAIL)
    r = b1(sh)
    assert (r["state"], r["reason"], r["parked_at"], r["ship_waits"]) == ("parked", TEXT, 10_000, waits)
    assert not r.get("ship_runs") and ship_lock.holder(sh.lock) is None


def test_stuck_checks_named_and_reruns_deduped(sh, capsys):
    locked(sh, capsys)
    build = {**STUCK, "name": "build", "status": "QUEUED", "detailsUrl": "https://github.com/o/r/actions/runs/123456/job/791"}
    ext = {"__typename": "CheckRun", "name": "ext", "status": "IN_PROGRESS", "conclusion": "NEUTRAL", "detailsUrl": "https://ci.example.com/b/7"}
    sh.replies = {"maxapp ship": (4, "timed out"), "gh pr view": pr(merge="DIRTY", rollup=[STUCK, build, ext])}
    assert ship(capsys, "B1", "merge") == (3, "BLOCKED: PR #12 stuck checks: test (status IN_PROGRESS, conclusion SUCCESS), "
                                              "build (status QUEUED, conclusion SUCCESS), ext (status IN_PROGRESS, conclusion NEUTRAL); "
                                              "rerun: gh run rerun 123456 -R o/r, ext at https://ci.example.com/b/7" + LEAD_TAIL)


def test_stuck_unit_cases():
    assert backlog_ship._stuck([STUCK], "o/r") == "stuck check: test (status IN_PROGRESS, conclusion SUCCESS); rerun: gh run rerun 123456 -R o/r"
    assert backlog_ship._stuck([{"context": "ci/x", "status": "in_progress", "conclusion": "success"}], "o/r") == \
        "stuck check: ci/x (status IN_PROGRESS, conclusion SUCCESS); rerun: ci/x on GitHub"
    pending = {"__typename": "CheckRun", "name": "p", "status": "IN_PROGRESS", "conclusion": ""}
    status_context = {"__typename": "StatusContext", "context": "ci/y", "state": "SUCCESS", "targetUrl": "https://ci.example.com/1"}
    assert backlog_ship._stuck([DONE, pending, status_context], "o/r") == ""


def test_completed_and_pending_checks_stay_a_healthy_wait(sh, capsys):
    locked(sh, capsys)
    roll = [DONE, {"__typename": "CheckRun", "name": "p", "status": "IN_PROGRESS", "conclusion": ""},
            {"__typename": "StatusContext", "context": "ci/x", "state": "SUCCESS"}]
    sh.replies = {"maxapp ship": (4, "x"), "gh pr view": pr(rollup=roll)}
    assert ship(capsys, "B1", "merge") == (0, "RERUN: sl backlog ship B1 merge (PR #12 BEHIND, 1 checks pending; healthy wait 1 of 30, not counted)\n")
    assert b1(sh)["state"] == "running" and ship_lock.holder(sh.lock)["batch"] == "B1"


def test_stuck_check_on_a_closed_pr_counts_as_a_run(sh, capsys):
    locked(sh, capsys)
    sh.replies = {"maxapp ship": (4, "x"), "gh pr view": pr(state="CLOSED", rollup=[STUCK])}
    assert ship(capsys, "B1", "merge") == (0, "RERUN: sl backlog ship B1 merge (run 1 of 5)\n")
    assert b1(sh)["ship_runs"] == 1


def test_stuck_check_from_main_parks_and_names_the_rerun(fm, capsys):
    sh = fm
    sh.replies.update({"maxapp ship -C": (4, "timed out"), "gh pr view": pr(rollup=[STUCK])})
    rc, out = go(capsys)
    assert rc == 3 and out.endswith(TEXT + "; lock released, B1 parked: run sl backlog ship B1 merge --from-main again\n")
    r = b1(sh)
    assert (r["state"], r["reason"]) == ("parked", TEXT) and ship_lock.holder(sh.lock) is None


SHA = "0123456789abcdef0123456789abcdef01234567"


def _tagged(monkeypatch):
    monkeypatch.setitem(sys.modules, "superlite.gitops.release_tag", types.SimpleNamespace(tag=lambda root, version, sha: f"tag v{version} at {sha}"))


def _every_gh_call_names_the_repo(calls):
    gh = [c for c in calls if c[:1] == ["gh"]]
    assert gh and all("-R" in c and c[c.index("-R") + 1] == "o/r" for c in gh), gh


def test_merge_commit_read_names_the_repo_1342(sh, capsys, monkeypatch):
    """#1342: the patch tag's merge-commit read names the repository, as every other gh call in backlog ship does."""
    locked(sh, capsys)
    _tagged(monkeypatch)
    backlog_state.update(backlog_state.path(sh.root), lambda d: backlog_state.batch(d, "B1").update({"version": "1.5.8"}))
    body = sh.wt / "b.md"
    body.write_text("Batch B1.\n")
    sh.replies = {"maxapp ship": (0, "merged #201 as abc\n"), "gh pr view 201 -R o/r": (0, SHA + "\n")}
    rc, out = ship(capsys, "B1", "merge", "--title", "B1: leads", "--body-file", str(body))
    assert rc == 0 and out.startswith(f"tag v1.5.8 at {SHA}\nB1 shipped PR #201 1.5.8")
    assert ["gh", "pr", "view", "201", "-R", "o/r", "--json", "mergeCommit", "-q", ".mergeCommit.oid"] in sh.calls
    _every_gh_call_names_the_repo(sh.calls)


def test_from_main_merge_commit_read_names_the_repo_1342(fm, capsys, monkeypatch):
    """#1342: merge --from-main reads the merge commit from the batch's repository too."""
    sh = fm
    _tagged(monkeypatch)
    sh.replies["gh pr view 301 -R o/r"] = (0, SHA + "\n")
    rc, out = go(capsys)
    assert rc == 0 and f"tag v1.5.8 at {SHA}\n" in out
    assert ["gh", "pr", "view", "301", "-R", "o/r", "--json", "mergeCommit", "-q", ".mergeCommit.oid"] in sh.calls
    _every_gh_call_names_the_repo(sh.calls)


# --- backlog_ship_title_1694 ----------------------------------------------------------------------------------------
# #1694: sl backlog ship B merge keeps the --title and --body-file given earlier for the batch on a rerun and in merge --from-main.

TITLE = "fix(x): y"
SLOW = {"maxapp ship": (4, "still running"),
        "gh pr view": (0, json.dumps({"number": 12, "state": "OPEN", "mergeStateStatus": "BEHIND", "statusCheckRollup": []}))}


def ships(sh):  # the merge runs; backlog_run._shipped's cleanup run has no --title
    return [c for c in sh.calls if c[:2] == ["maxapp", "ship"] and "--title" in c]


def titles(sh):
    return [c[c.index("--title") + 1] for c in ships(sh)]


def body(sh):
    return (sh.sd / "backlog" / "B1.pr-body.md").read_text()


def test_rerun_keeps_title(sh, capsys):
    locked(sh, capsys)
    sh.replies = dict(SLOW)
    assert ship(capsys, "B1", "merge", "--title", TITLE)[1].startswith("RERUN: sl backlog ship B1 merge ")
    assert ship(capsys, "B1", "merge")[1].startswith("RERUN: sl backlog ship B1 merge ")
    assert titles(sh) == [TITLE, TITLE] and b1(sh)["ship_title"] == TITLE


def test_new_title_replaces_stored(sh, capsys):
    locked(sh, capsys)
    sh.replies = dict(SLOW)
    ship(capsys, "B1", "merge", "--title", TITLE)
    ship(capsys, "B1", "merge", "--title", "fix(x): z")
    ship(capsys, "B1", "merge")
    assert titles(sh) == [TITLE, "fix(x): z", "fix(x): z"]


def test_no_title_default(sh, capsys):
    locked(sh, capsys)
    sh.replies = dict(SLOW)
    ship(capsys, "B1", "merge")
    assert titles(sh) == ["B1: #5"] and "ship_title" not in b1(sh)


def test_from_main_uses_lead_title(fm, capsys):
    sh = fm
    setb(sh, ship_title=TITLE)
    assert go(capsys)[0] == 0
    assert titles(sh) == [TITLE]


def test_body_file_reused(sh, capsys, tmp_path, monkeypatch):
    locked(sh, capsys)
    sh.replies = dict(SLOW)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "f.md").write_text("body A\n")
    ship(capsys, "B1", "merge", "--body-file", "f.md")
    assert b1(sh)["ship_body_file"] == str((tmp_path / "f.md").resolve())
    (sh.wt / ".superlite").mkdir(exist_ok=True)
    (sh.wt / ".superlite" / "pr-body.md").write_text("body B\n")
    ship(capsys, "B1", "merge")
    assert "body A" in body(sh) and "body B" not in body(sh)


def test_gone_body_file_falls_back(sh, capsys, tmp_path):
    locked(sh, capsys)
    sh.replies = dict(SLOW)
    f = tmp_path / "f.md"
    f.write_text("body A\n")
    ship(capsys, "B1", "merge", "--body-file", str(f))
    f.unlink()
    (sh.wt / ".superlite").mkdir(exist_ok=True)
    (sh.wt / ".superlite" / "pr-body.md").write_text("body B\n")
    rc, out = ship(capsys, "B1", "merge")
    assert rc == 0 and out.splitlines()[0] == f"B1 body file {f.resolve()} is unreadable; used .superlite/pr-body.md"
    assert "body B" in body(sh) and len(ships(sh)) == 2


def test_given_unreadable_body_file_refused(sh, capsys, tmp_path):
    locked(sh, capsys)
    sh.replies = dict(SLOW)
    gone = tmp_path / "gone.md"
    assert ship(capsys, "B1", "merge", "--body-file", str(gone), "--title", TITLE) == (2, f"refused: cannot read {gone}\n")
    assert ships(sh) == [] and "ship_title" not in b1(sh) and "ship_body_file" not in b1(sh)


def test_refused_merge_stores_nothing(sh, capsys, tmp_path):
    locked(sh, capsys)
    sh.replies = dict(SLOW)
    (sh.wt / ".superlite").mkdir(exist_ok=True)
    (sh.wt / ".superlite" / "notes.md").write_text("Unverified: device check (#5)\n")
    f = tmp_path / "f.md"
    f.write_text("Closes #5\n")
    rc, out = ship(capsys, "B1", "merge", "--body-file", str(f), "--title", TITLE)
    assert rc == 2 and out.startswith("refused: #5 stays open")
    assert ships(sh) == [] and "ship_title" not in b1(sh) and "ship_body_file" not in b1(sh)


def test_unknown_option_exits_2(sh, capsys):
    locked(sh, capsys)
    with pytest.raises(SystemExit) as e:
        backlog.main(["ship", "B1", "merge", "--titel", "x"])
    assert e.value.code == 2 and "unrecognized arguments: --titel x" in capsys.readouterr().err
    assert sh.calls == []


def test_from_main_reads_lead_body_file(fm, capsys, tmp_path, monkeypatch):
    sh = fm
    lead_cwd = tmp_path / "lead"
    lead_cwd.mkdir()
    (lead_cwd / "f.md").write_text("body A\n")
    monkeypatch.setenv("SUPERLITE_FLEET_ROLE", "lead")
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W1")
    setb(sh, state="running")
    locked(sh, capsys)
    sh.replies.update(SLOW)
    sh.replies["maxapp ship -C"] = SLOW["maxapp ship"]  # fm's own key matches first
    monkeypatch.chdir(lead_cwd)
    assert ship(capsys, "B1", "merge", "--body-file", "f.md")[1].startswith("RERUN: ")
    monkeypatch.delenv("SUPERLITE_FLEET_ROLE")
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER")
    setb(sh, state="parked")
    monkeypatch.chdir(sh.root)
    sh.replies["maxapp ship -C"] = (0, SHIPPED)
    assert go(capsys)[0] == 0
    assert "body A" in body(sh)


def test_body_file_resolve_error_refused_and_lock_released(fm, capsys, tmp_path, monkeypatch):
    sh = fm
    loop = tmp_path / "loop.md"
    loop.symlink_to(loop)

    class LoopPath(type(loop)):  # Python 3.12 resolve() raises RuntimeError on a symlink loop; 3.13 does not
        def resolve(self, strict=False):
            if self.name == "loop.md":
                raise RuntimeError(f"Symlink loop from {str(self)!r}")
            return super().resolve(strict)

    monkeypatch.setattr(backlog_ship, "Path", LoopPath)
    assert go(capsys, "--body-file", str(loop)) == (2, f"refused: cannot read {loop}\n")
    assert ship_lock.holder(sh.lock) is None and ships(sh) == [] and "ship_body_file" not in b1(sh)


# --- backlog_ship_tree_639 ------------------------------------------------------------------------------------------
# #639: `sl backlog ship lock` says whether the sync changed the tree.

def move_origin(real, *files):
    for f in files:
        put(real.seed, f)
    g(real.seed, "push", "origin", "main")


def test_lock_prints_tree_unchanged(real, capsys):
    rc, out = ship(capsys, "B1", "lock")
    assert rc == 0 and out == "TREE: unchanged by the sync: the tested tree ships, no full rerun\nB1 lock held\n"


def test_lock_tree_changed_names_rerun(real, capsys):
    move_origin(real, "docs/x.md", "src/a.py")
    rc, out = ship(capsys, "B1", "lock")
    assert rc == 0 and out.splitlines()[0] == "TREE: changed by the sync (2 files: docs/x.md, src/a.py): run the full suite once (sl run_tests --full) before bump"


def test_lock_not_code_change(real, capsys):
    (real.wt / ".superlite").mkdir(exist_ok=True)
    (real.wt / ".superlite" / "test-cmd.json").write_text('{"test": "true", "not_code": ["docs/**"]}')
    move_origin(real, "docs/x.md")
    assert ship(capsys, "B1", "lock")[1].splitlines()[0] == "TREE: changed by the sync only in not-code paths (1 file): no full rerun"


def test_no_tree_line_with_layer_checker(sh, capsys):
    rc, out = ship(capsys, "B1", "lock")
    assert rc == 0 and "TREE:" not in out


def test_tree_line_lists_five(real):
    before = g(real.wt, "rev-parse", "HEAD^{tree}")
    move_origin(real, *[f"s/f{i}.py" for i in range(7)])
    g(real.wt, "fetch", "origin")
    g(real.wt, "rebase", "origin/main")
    line = backlog_ship.tree_line(real.wt, before)
    assert "(7 files: s/f0.py, s/f1.py, s/f2.py, s/f3.py, s/f4.py, +2 more)" in line


def test_no_line_without_before(real):
    assert backlog_ship.tree_line(real.wt, "") is None
