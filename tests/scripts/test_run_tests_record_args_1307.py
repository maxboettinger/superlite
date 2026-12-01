"""#1307: `--record --task Tn` takes `-- ARGS`; a record run keeps the references of a folder it never rewrote."""
from __future__ import annotations

import json
import sys

from test_plan_tools import make_plan, run
from test_run_tests_plan_fallback import OUT
from test_run_tests_record_1176 import FAST, RUN_TESTS, SNAP, git

SCRIPT = f'''
import os, pathlib, sys
here = pathlib.Path(__file__).parent
(here / "argv.txt").write_text(" ".join(sys.argv[1:]))
if os.environ.get("SNAPSHOT_TESTING_RECORD") == "all":
    d = pathlib.Path("{SNAP}") / "iOS"
    d.mkdir(parents=True, exist_ok=True)
    (d / "new.png").write_text("new")
print({OUT!r})
'''


def setup(tmp_path):
    (tmp_path / FAST).parent.mkdir(parents=True)
    (tmp_path / FAST).write_text("// test", encoding="utf-8")
    for rel in ("iOS/old.png", "macOS/m.png"):
        f = tmp_path / SNAP / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("v1", encoding="utf-8")
    (tmp_path / ".gitignore").write_text(".superlite/\n", encoding="utf-8")
    (tmp_path / "docs" / "plans").mkdir(parents=True)
    plan = make_plan(tmp_path / "docs" / "plans", [{"id": "T1", "owns": "Tests/AppTests/"}], name="p.md")
    sl = tmp_path / ".superlite"
    sl.mkdir()
    (sl / "rec.py").write_text(SCRIPT, encoding="utf-8")
    cmd = f"{sys.executable} {sl / 'rec.py'}"
    (sl / "test-cmd.json").write_text(json.dumps({"language": "swift", "test": cmd, "test_file": cmd, "isolate": True}), encoding="utf-8")
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "init")
    return plan


def rec(tmp_path, plan, *args):
    return run(RUN_TESTS, "--task", "T1", "--plan", plan, "--record", "--fast", FAST, *args, cwd=tmp_path)


def test_record_task_accepts_passthrough(tmp_path):
    plan = setup(tmp_path)
    cp = rec(tmp_path, plan, "--", "--ios-only")
    assert cp.returncode == 0, cp.both
    assert "--ios-only" in (tmp_path / ".superlite" / "argv.txt").read_text()


def test_record_external_refuses_passthrough(tmp_path):
    cp = run(RUN_TESTS, "--record", "--passed", "1", "--command", "x", "--", "-x", cwd=tmp_path)
    assert cp.returncode == 2
    assert "pass-through args (after --) need a test run" in cp.both


def test_record_background_forwards_passthrough(tmp_path):
    plan = setup(tmp_path)
    cp = rec(tmp_path, plan, "--background", "--", "--ios-only")
    assert cp.returncode == 0, cp.both
    wait = [ln for ln in cp.both.splitlines() if ln.startswith("wait:")]
    assert wait, cp.both
    done = run(RUN_TESTS, "--wait", wait[0].split("--wait", 1)[1].split()[0], cwd=tmp_path)
    assert "--ios-only" in (tmp_path / ".superlite" / "argv.txt").read_text(), done.both


def test_record_next_line_keeps_passthrough(tmp_path):
    plan = setup(tmp_path)
    cp = rec(tmp_path, plan, "--", "--ios-only")
    nxt = [ln for ln in cp.both.splitlines() if ln.startswith("next:")]
    assert nxt and nxt[0].endswith("-- --ios-only"), cp.both


def test_record_keeps_unwritten_folder(tmp_path):
    plan = setup(tmp_path)
    cp = rec(tmp_path, plan)
    assert cp.returncode == 0, cp.both
    assert (tmp_path / SNAP / "macOS" / "m.png").read_text() == "v1"
    assert not (tmp_path / SNAP / "iOS" / "old.png").exists()
    assert (tmp_path / SNAP / "iOS" / "new.png").read_text() == "new"
    assert "kept 1" in cp.both, cp.both


def test_record_drops_stale_in_written_folder(tmp_path):
    plan = setup(tmp_path)
    cp = rec(tmp_path, plan)
    assert cp.returncode == 0, cp.both
    assert not (tmp_path / SNAP / "iOS" / "old.png").exists()


def test_record_absolute_fast_path_under_root(tmp_path):
    plan = setup(tmp_path)
    cp = run(RUN_TESTS, "--task", "T1", "--plan", plan, "--record", "--fast", str(tmp_path / FAST), cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert "Traceback" not in cp.both
    assert (tmp_path / SNAP / "iOS" / "new.png").read_text() == "new"
    assert not (tmp_path / SNAP / "iOS" / "old.png").exists()


def test_record_keeps_uncommitted_references_when_overlay_not_staged(tmp_path):
    plan = setup(tmp_path)
    changed = tmp_path / SNAP / "macOS" / "m.png"
    fresh = changed.with_name("fresh.png")
    changed.write_text("uncommitted change", encoding="utf-8")
    fresh.write_text("uncommitted new", encoding="utf-8")
    # a required clean filter that fails its first call in a task tree: the overlay's `git add` fails, the run goes on
    flag = (tmp_path / ".superlite" / "filter-failed").as_posix()
    git(tmp_path, "config", "filter.once.clean", f'case "$PWD" in */trees/*) [ -e "{flag}" ] || {{ : > "{flag}"; exit 1; }};; esac; cat')
    git(tmp_path, "config", "filter.once.smudge", "cat")
    git(tmp_path, "config", "filter.once.required", "true")
    (tmp_path / ".git" / "info" / "attributes").write_text("*.png filter=once\n", encoding="utf-8")
    cp = rec(tmp_path, plan)
    assert "tree index not updated" in cp.both, cp.both
    assert cp.returncode == 0 and "Traceback" not in cp.both, cp.both
    assert changed.read_text() == "uncommitted change" and fresh.read_text() == "uncommitted new"
    assert "not copied 0" in cp.both, cp.both


def test_record_kept_line_names_folder(tmp_path):
    plan = setup(tmp_path)
    cp = rec(tmp_path, plan)
    assert "wrote nothing into" in cp.both and "macOS" in cp.both, cp.both
