"""A tree run writes failed-snapshot images into its tree, and a red run names the folder (GitHub #1203)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from test_plan_tools import SCRIPTS, make_plan, run
from test_run_tests_plan_fallback import OUT
from test_run_tests_record_1176 import FAST, git

sys.path.insert(0, str(SCRIPTS))
import run_tests  # noqa: E402

RUN_TESTS = SCRIPTS / "run_tests.py"
RED = "Executed 2 tests, with 1 failure (0 unexpected) in 0.1 (0.1) seconds"
SCRIPT = f'''
import os, pathlib, sys
here = pathlib.Path(__file__).parent
mode = (here / "mode").read_text() if (here / "mode").exists() else "red"
folder = os.environ.get("SNAPSHOT_ARTIFACTS", "")
(here / "seen.txt").write_text(folder)
if os.environ.get("TEST_RUNNER_SNAPSHOT_ARTIFACTS", "") != folder:
    (here / "seen.txt").write_text("mismatch")
(here / "old.txt").write_text(str((pathlib.Path(folder) / "old.png").exists()))
if mode in ("red", "green"):
    d = pathlib.Path(folder) / "A"
    d.mkdir(parents=True, exist_ok=True)
    (d / "x.png").write_text("png")
if mode == "red":
    print({RED!r})
    sys.exit(1)
print({OUT!r})
'''


def setup(tmp_path, env=None):
    (tmp_path / FAST).parent.mkdir(parents=True)
    (tmp_path / FAST).write_text("// test", encoding="utf-8")
    (tmp_path / ".gitignore").write_text(".superlite/\n", encoding="utf-8")
    (tmp_path / "docs" / "plans").mkdir(parents=True)
    plan = make_plan(tmp_path / "docs" / "plans", [{"id": "T1", "owns": "Tests/AppTests/"}], name="p.md")
    sl = tmp_path / ".superlite"
    sl.mkdir()
    (sl / "rec.py").write_text(SCRIPT, encoding="utf-8")
    cmd = f"{sys.executable} {sl / 'rec.py'}"
    cfg = {"language": "swift", "test": cmd, "test_file": cmd, "isolate": True}
    if env:
        cfg["env"] = env
    (sl / "test-cmd.json").write_text(json.dumps(cfg), encoding="utf-8")
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "init")
    return plan


def mode(tmp_path, text):
    (tmp_path / ".superlite" / "mode").write_text(text, encoding="utf-8")


def fast(tmp_path, plan, *args):
    return run(RUN_TESTS, "--fast", FAST, "--task", "T1", "--plan", plan, *args, cwd=tmp_path)


def summary(tmp_path):
    return json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))


def seen(tmp_path):
    return (tmp_path / ".superlite" / "seen.txt").read_text(encoding="utf-8")


def test_artifacts_path():
    assert run_tests.snapshot_artifacts_path(Path("/t")) == Path("/t/.build/snapshot-artifacts")


def test_snapshot_artifacts_counts_files(tmp_path):
    assert run_tests.snapshot_artifacts(tmp_path / "missing") is None
    folder = tmp_path / "art"
    (folder / "sub").mkdir(parents=True)
    assert run_tests.snapshot_artifacts(folder) is None
    (folder / "a.png").write_text("a", encoding="utf-8")
    (folder / "sub" / "b.png").write_text("b", encoding="utf-8")
    assert run_tests.snapshot_artifacts(folder) == {"path": str(folder), "files": 2}


def test_artifacts_line():
    data = {"snapshot_artifacts": {"path": "/t/.build/snapshot-artifacts", "files": 1}}
    assert run_tests.artifacts_line(data) == "run_tests: failed-snapshot images: /t/.build/snapshot-artifacts (1 file)"
    data["snapshot_artifacts"]["files"] = 3
    assert run_tests.artifacts_line(data) == "run_tests: failed-snapshot images: /t/.build/snapshot-artifacts (3 files)"
    assert run_tests.artifacts_line({}) is None


def test_red_tree_run_names_images(tmp_path):
    plan = setup(tmp_path)
    cp = fast(tmp_path, plan)
    assert cp.returncode == 1, cp.both
    folder = seen(tmp_path)
    data = summary(tmp_path)
    assert Path(folder).resolve() == (tmp_path / data["tree"] / ".build" / "snapshot-artifacts").resolve(), cp.both
    assert f"run_tests: failed-snapshot images: {folder} (1 file)" in cp.err
    assert data["snapshot_artifacts"] == {"path": folder, "files": 1}


def test_tree_run_empties_old_images(tmp_path):
    plan = setup(tmp_path)
    fast(tmp_path, plan)
    assert Path(seen(tmp_path)).is_absolute()
    old = Path(seen(tmp_path)) / "old.png"
    old.write_text("stale", encoding="utf-8")
    fast(tmp_path, plan)
    assert (tmp_path / ".superlite" / "old.txt").read_text(encoding="utf-8") == "False"
    assert not old.exists()


def test_green_tree_run_prints_no_image_line(tmp_path):
    plan = setup(tmp_path)
    mode(tmp_path, "green")
    cp = fast(tmp_path, plan)
    assert cp.returncode == 0, cp.both
    assert seen(tmp_path)
    assert "failed-snapshot images" not in cp.err


def test_test_cmd_env_wins(tmp_path):
    elsewhere = str(tmp_path / ".superlite" / "elsewhere")
    plan = setup(tmp_path, env={"SNAPSHOT_ARTIFACTS": elsewhere, "TEST_RUNNER_SNAPSHOT_ARTIFACTS": elsewhere})
    fast(tmp_path, plan)
    assert seen(tmp_path) == elsewhere


def test_record_run_prints_no_image_line(tmp_path):
    plan = setup(tmp_path)
    cp = fast(tmp_path, plan, "--record")
    assert "run_tests: record:" in cp.err, cp.both
    assert "failed-snapshot images" not in cp.err


def waited(tmp_path, **over):
    sl = tmp_path / ".superlite"
    sl.mkdir()
    done = sl / "test-summary-x.json"
    data = {"passed": 0, "failed": 1, "skipped": 0, "seconds": 0.1, "mode": "fast", "failures": [],
            "skipped_tests": [], "files": {},
            "snapshot_artifacts": {"path": "/t/.build/snapshot-artifacts", "files": 2}, **over}
    done.write_text(json.dumps(data), encoding="utf-8")
    return run(RUN_TESTS, "--wait", done, cwd=tmp_path)


def test_wait_names_images_on_red(tmp_path):
    cp = waited(tmp_path)
    assert cp.returncode == 1, cp.both
    assert "run_tests: failed-snapshot images: /t/.build/snapshot-artifacts (2 files)" in cp.err


def test_wait_names_no_images_on_green(tmp_path):
    cp = waited(tmp_path, failed=0, passed=1)
    assert cp.returncode == 0, cp.both
    assert "failed-snapshot images" not in cp.err
