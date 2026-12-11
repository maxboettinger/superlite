"""#1508: a task or worker tree keeps at base a new file a running sibling points at."""
from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2] / "skills/subagent-driven-development/scripts"))

import next_tasks as nt  # noqa: E402
import run_tests as rt  # noqa: E402
import trees  # noqa: E402
from test_plan_tools import make_plan  # noqa: E402
from test_run_tests_plan_fallback import git  # noqa: E402

NEW = "Tests/FooTests/BarTests.swift"
HELD = ([], {NEW: ["T2"]})


def setup(tmp_path, t2_text="write BarTests.swift first", t4_text="", t2_owns="Sources/Foo/Bar.swift", dispatched=True):
    for f in ("Sources/Foo/A.swift", "Sources/Foo/Bar.swift", "README.md"):
        p = tmp_path / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("base", encoding="utf-8")
    (tmp_path / ".gitignore").write_text(".superlite/\n", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    t4_owns = "Sources/Other/C.swift"
    plan = make_plan(tmp_path / "docs", [{"id": "T2", "owns": t2_owns}, {"id": "T4", "owns": t4_owns}], name="p.md")
    text = plan.read_text(encoding="utf-8")
    text = text.replace(f"**Owns:** {t2_owns}\n", f"**Owns:** {t2_owns}\n{t2_text}\n").replace(f"**Owns:** {t4_owns}\n", f"**Owns:** {t4_owns}\n{t4_text}\n")
    plan.write_text(text, encoding="utf-8")
    (tmp_path / ".superlite").mkdir()
    if dispatched:
        (tmp_path / ".superlite/dispatch-log.jsonl").write_text('broken\n{"time": "2026-12-08T10:00:00", "fresh": ["T2"]}\n', encoding="utf-8")
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "init")
    return plan


def change(tmp_path, *files):
    for f in files:
        p = tmp_path / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("new", encoding="utf-8")


def overlay(tmp_path, plan, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    return rt.fast_overlay(".", "T4", nt.parse_plan(str(plan)), str(tmp_path / ".superlite/l.md"))


def test_test_first_sibling_new_file_held(tmp_path, monkeypatch):
    plan = setup(tmp_path)
    change(tmp_path, NEW)
    assert overlay(tmp_path, plan, monkeypatch) == HELD


def test_busy_fleet_worker_counts_as_running(tmp_path, monkeypatch):
    plan = setup(tmp_path, dispatched=False)
    (tmp_path / ".superlite/fleet.json").write_text(json.dumps({"workers": {"W1": {"state": "busy", "role": "implementer", "task": "T2"}}}), encoding="utf-8")
    change(tmp_path, NEW)
    assert overlay(tmp_path, plan, monkeypatch) == HELD


def test_folder_hint_holds_new_file(tmp_path, monkeypatch):
    plan = setup(tmp_path, t2_text="", t2_owns="Tests/FooTests/OtherTests.swift")
    change(tmp_path, NEW)
    assert overlay(tmp_path, plan, monkeypatch) == HELD


def test_folder_named_in_text_holds_new_file(tmp_path, monkeypatch):
    plan = setup(tmp_path, t2_text="Add the tests under Tests/FooTests/.")
    change(tmp_path, NEW)
    assert overlay(tmp_path, plan, monkeypatch) == HELD


def test_root_folder_is_no_hint(tmp_path, monkeypatch):
    plan = setup(tmp_path, t2_text="", t2_owns="README.md")
    change(tmp_path, "NOTES.md")
    assert overlay(tmp_path, plan, monkeypatch) == (["NOTES.md"], {})


def test_own_text_names_file_overlays(tmp_path, monkeypatch):
    plan = setup(tmp_path, t4_text="Run BarTests.swift.")
    change(tmp_path, NEW)
    assert overlay(tmp_path, plan, monkeypatch) == ([NEW], {})


def test_modified_tracked_file_not_held_by_hint(tmp_path, monkeypatch):
    plan = setup(tmp_path, t2_text="")
    change(tmp_path, "Sources/Foo/A.swift")
    assert overlay(tmp_path, plan, monkeypatch) == (["Sources/Foo/A.swift"], {})


def test_unstarted_sibling_does_not_hold(tmp_path, monkeypatch):
    plan = setup(tmp_path, dispatched=False)
    change(tmp_path, NEW)
    assert overlay(tmp_path, plan, monkeypatch) == ([NEW], {})


def test_committed_sibling_does_not_hold(tmp_path, monkeypatch):
    plan = setup(tmp_path)
    (tmp_path / ".superlite/l.md").write_text("- commit T2 5e9dd8b464 x\n", encoding="utf-8")
    change(tmp_path, NEW)
    assert overlay(tmp_path, plan, monkeypatch) == ([NEW], {})


def test_worker_overlay_holds_running_sibling_new_file(tmp_path, monkeypatch):
    plan = setup(tmp_path)
    change(tmp_path, NEW)
    monkeypatch.chdir(tmp_path)
    got = rt.worker_overlay(".", "worker-W9", nt.parse_plan(str(plan)), str(tmp_path / ".superlite/l.md"))
    assert got == HELD


def test_new_files_lists_added_and_untracked(tmp_path):
    setup(tmp_path)
    change(tmp_path, NEW, "Sources/Foo/New.swift", "Sources/Foo/A.swift")
    git(tmp_path, "add", "Sources/Foo/New.swift")
    assert trees.new_files(tmp_path, "HEAD") == {NEW, "Sources/Foo/New.swift"}


def test_own_basename_beats_sibling_full_path(tmp_path, monkeypatch):
    plan = setup(tmp_path, t2_text=f"write {NEW} first", t4_text="Run BarTests.swift.")
    change(tmp_path, NEW)
    assert overlay(tmp_path, plan, monkeypatch) == ([NEW], {})


def test_worker_own_brief_names_new_file_overlays(tmp_path, monkeypatch):
    plan = setup(tmp_path, t2_text="", t2_owns="Tests/FooTests/OtherTests.swift")
    sd = tmp_path / ".superlite"
    (sd / "briefs").mkdir()
    (sd / "briefs/F1.md").write_text("Fix BarTests.swift.\n", encoding="utf-8")
    (sd / "fleet.json").write_text(json.dumps({"workers": {"W7": {"state": "busy", "role": "fixer", "task": "F1"}}}), encoding="utf-8")
    change(tmp_path, NEW)
    monkeypatch.chdir(tmp_path)
    info, ledger = nt.parse_plan(str(plan)), str(sd / "l.md")
    assert rt.worker_overlay(".", "worker-W7", info, ledger) == ([NEW], {})
    assert NEW in rt.worker_overlay(".", "worker-W9", info, ledger)[1]


def test_modified_tracked_file_held_despite_own_basename(tmp_path, monkeypatch):
    plan = setup(tmp_path, t2_text="edit Sources/Foo/A.swift", t4_text="Read A.swift.")
    change(tmp_path, "Sources/Foo/A.swift")
    assert overlay(tmp_path, plan, monkeypatch) == ([], {"Sources/Foo/A.swift": ["T2"]})


def test_new_files_skips_file_of_an_off_branch_checkpoint(tmp_path):
    setup(tmp_path)
    change(tmp_path, "Sources/Foo/Committed.swift", NEW)
    git(tmp_path, "add", "Sources/Foo/Committed.swift")
    git(tmp_path, "commit", "-q", "-m", "checkpoint")
    base = trees.git(tmp_path, "rev-parse", "HEAD").strip()
    git(tmp_path, "reset", "-q", "HEAD~1")
    assert trees.new_files(tmp_path, base) == {NEW}


@pytest.mark.parametrize("who", [("--task", "T4"), ("--worker", "rev1")])
def test_asked_new_file_is_in_the_tree(tmp_path, who):
    plan = setup(tmp_path, t2_text="", t2_owns="Tests/FooTests/OtherTests.swift")
    cmd = f'{sys.executable} -c "print(\'Executed 1 test, with 0 failures (0 unexpected) in 0.1 (0.1) seconds\')"'
    (tmp_path / ".superlite/test-cmd.json").write_text(json.dumps({"language": "swift", "test": cmd, "test_file": cmd, "isolate": True}), encoding="utf-8")
    sibling = "Tests/FooTests/SiblingTests.swift"
    change(tmp_path, NEW, sibling)
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "SUPERLITE_STATE_DIR") and not k.startswith("SUPERLITE_FLEET_")}
    env["SUPERLITE_HOME"] = str(tmp_path / ".superlite/home")
    cp = subprocess.run([sys.executable, str(rt.SCRIPTS / "run_tests.py"), "--fast", NEW, *who, "--plan", str(plan)], cwd=tmp_path, capture_output=True, text=True, env=env, timeout=120)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    tree = tmp_path / ".superlite/trees" / ("T4" if who[1] == "T4" else "worker-rev1")
    assert (tree / NEW).is_file(), cp.stderr
    assert not (tree / sibling).exists(), cp.stderr


def count_calls(monkeypatch, module, name):
    calls, real = [], getattr(module, name)

    def counted(*args, **kw):
        calls.append(args)
        return real(*args, **kw)

    monkeypatch.setattr(module, name, counted)
    return calls


def test_fast_overlay_reads_running_siblings_once(tmp_path, monkeypatch):
    plan = setup(tmp_path)
    change(tmp_path, NEW)
    calls = count_calls(monkeypatch, rt, "running_siblings")
    assert overlay(tmp_path, plan, monkeypatch) == HELD
    assert len(calls) == 1


def test_worker_overlay_reads_busy_briefs_once(tmp_path, monkeypatch):
    plan = setup(tmp_path)
    change(tmp_path, NEW)
    monkeypatch.chdir(tmp_path)
    calls = count_calls(monkeypatch, rt.ct, "busy_briefs")
    assert rt.worker_overlay(".", "worker-W9", nt.parse_plan(str(plan)), str(tmp_path / ".superlite/l.md")) == HELD
    assert len(calls) == 1


def test_new_file_holders_uses_names_file(tmp_path, monkeypatch):
    plan = setup(tmp_path)
    calls = count_calls(monkeypatch, rt, "names_file")
    assert rt.new_file_holders([NEW], {NEW}, "T4", nt.parse_plan(str(plan)), ["T2"]) == {NEW: ["T2"]}
    assert calls
