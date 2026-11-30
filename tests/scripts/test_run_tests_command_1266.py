"""run_tests: --command without --record exits 2 and runs nothing (#1266)."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import run_tests  # noqa: E402

CMD = "touch ran.txt && echo '1 passed'"


def rt(cwd, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SUPERLITE_FLEET_", "SUPERLITE_STATE_DIR"))}
    env.update(SUPERLITE_HOME=str(Path(cwd) / "_home"), PYTHONIOENCODING="utf-8")
    cp = subprocess.run([sys.executable, str(SCRIPTS / "run_tests.py"), *map(str, args)], cwd=cwd, capture_output=True,
                        text=True, env=env, timeout=120)
    cp.both = cp.stdout + cp.stderr
    return cp


@pytest.fixture
def proj(tmp_path):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(
        json.dumps({"language": "shell", "test": CMD, "test_file": CMD, "lock": False}), encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    return tmp_path


def nothing_ran(proj):
    sd = proj / ".superlite"
    return not (proj / "ran.txt").exists() and not (sd / "test-summary.json").exists() and not (sd / "progress.md").exists()


def test_full_command_without_record_exits_2_and_runs_nothing(proj):
    cp = rt(proj, "--full", "--command", "lockwrap")
    assert cp.returncode == 2
    assert cp.stderr.strip().splitlines() == [run_tests.COMMAND_NEEDS_RECORD]
    assert cp.stdout == ""
    assert nothing_ran(proj)


def test_background_full_command_starts_nothing(proj):
    cp = rt(proj, "--full", "--background", "--command", "lockwrap")
    assert cp.returncode == 2
    assert cp.stdout == ""
    assert nothing_ran(proj)


@pytest.mark.parametrize("argv", [["--fast", "tests/test_a.py", "--command", "x"], ["--wait", "--command", "x"],
                                  ["--base-skips", "--command", "x"]])
def test_fast_wait_and_base_skips_refuse_command_too(proj, argv):
    cp = rt(proj, *argv)
    assert cp.returncode == 2
    assert run_tests.COMMAND_NEEDS_RECORD in cp.stderr
    assert not (proj / "ran.txt").exists()


def test_message_names_record_and_test_cmd_json():
    m = run_tests.COMMAND_NEEDS_RECORD
    assert m.startswith("run_tests: --command needs --record")
    assert "test-cmd.json" in m and '"test"' in m and "lock prefix" in m and "\n" not in m


def test_record_with_command_still_records(proj):
    cp = rt(proj, "--record", "--passed", "1", "--command", "x.sh")
    assert cp.returncode == 0, cp.both
    s = json.loads((proj / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert s["recorded"] == "x.sh"


def test_record_task_command_keeps_old_message(proj):
    cp = rt(proj, "--record", "--task", "T1", "--command", "x")
    assert cp.returncode == 2
    assert "re-records Tn's reference files" in cp.stderr


def test_tools_md_names_the_wrapper():
    text = (Path(__file__).resolve().parents[2] / "docs" / "tools.md").read_text(encoding="utf-8")
    rows = [ln for ln in text.splitlines() if ln.startswith("| `run_tests` | ")]
    assert len(rows) == 1
    assert "`--command` without `--record` exits 2" in rows[0] and "#1266" in rows[0]


def test_wrapper_advice_names_test_file_which_a_fast_run_runs_instead(proj):
    cfg = {"language": "shell", "test": "touch full.txt && echo '1 passed'",
           "test_file": "touch fast.txt && echo '1 passed' {files}", "lock": False}
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps(cfg), encoding="utf-8")
    cp = rt(proj, "--fast", "tests/test_a.py")
    assert cp.returncode == 0, cp.both
    assert (proj / "fast.txt").exists() and not (proj / "full.txt").exists()
    text = (Path(__file__).resolve().parents[2] / "docs" / "tools.md").read_text(encoding="utf-8")
    clause = text.split("`--command` without `--record` exits 2", 1)[1].split("(#1266)", 1)[0]
    assert '"test_file"' in run_tests.COMMAND_NEEDS_RECORD
    assert "`test_file`" in clause
