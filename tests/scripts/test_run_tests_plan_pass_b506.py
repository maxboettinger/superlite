"""B506 plan-pass fixes in run_tests: --wait on a publication destination, a bad pointer, exact path naming, the background parent's gates."""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parents[1] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
from _fixtures import DISK_FREE  # noqa: E402

RUN_TESTS = SCRIPTS / "run_tests.py"
PLAN = "# Plan\n\n### T1 a\n**Owns:** x.py\n**Tests:** cmd={cmd}\n"
FAKE_MAXAPP = '#!/bin/sh\nfor a in "$@"; do printf \'%s\\n\' "$a" >> "$MAXAPP_ARGS"; last=$a; done\nsh -c "$last"\n'


def run(tmp_path, *args, path=None, timeout=120):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env.update(DISK_FREE, SUPERLITE_HOME=str(tmp_path / "home"), SUPERLITE_SHIP_TOOL="maxapp", PYTHONIOENCODING="utf-8", MAXAPP_ARGS=str(tmp_path / "maxapp.args"))
    if path:
        env["PATH"] = f"{path}{os.pathsep}{env['PATH']}"
    return subprocess.run([sys.executable, str(RUN_TESTS), *map(str, args)], capture_output=True, cwd=tmp_path, env=env, timeout=timeout, text=True)


def test_wait_on_publication_destination(tmp_path):
    (tmp_path / "test_slow.py").write_text("import time\n\n\ndef test_a():\n    time.sleep(2)\n", encoding="utf-8")
    cp = run(tmp_path, "--fast", "test_slow.py", "--background")
    assert cp.returncode == 0, cp.stderr
    r = run(tmp_path, "--wait", ".superlite/test-summary.json")
    assert "no such summary" not in r.stderr, r.stderr
    assert r.returncode == 0, r.stderr + r.stdout


def test_bad_pointer_summary(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    for bad in ({"id": "x"}, {"id": "x", "summary": 3}):
        (sd / "test-summary.latest").write_text(json.dumps(bad), encoding="utf-8")
        r = run(tmp_path, "--wait", tmp_path / "nope.json", "--timeout", "5")
        assert r.returncode == 2 and "no such summary" in r.stderr, r.stderr
        assert "Traceback" not in r.stderr


def test_duplicate_basenames_listed(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "test-cmd.json").write_text(json.dumps({"language": "python", "test": "pytest"}), encoding="utf-8")
    (sd / "plan.md").write_text(PLAN.format(cmd="cd unit && sh a.sh"), encoding="utf-8")
    (tmp_path / "unit").mkdir()
    (tmp_path / "unit" / "a.sh").write_text("exit 0\n", encoding="utf-8")
    cp = run(tmp_path, "--fast", "unit/a.sh", "integration/a.sh", "--task", "T1", "--plan", ".superlite/plan.md", "--summary", ".superlite/s.json")
    assert "--fast paths not run: unit/a.sh, integration/a.sh " in cp.stderr, cp.stderr
    (sd / "plan.md").write_text(PLAN.format(cmd="sh tests/a.sh"), encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "a.sh").write_text("exit 0\n", encoding="utf-8")
    cp = run(tmp_path, "--fast", "tests/a.sh", "--task", "T1", "--plan", ".superlite/plan.md", "--summary", ".superlite/s.json")
    assert "paths not run" not in cp.stderr, cp.stderr


def test_background_task_cmd_skips_parent_node_guard(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    cfg = {"language": "typescript", "test": "npx vitest run", "test_file": "maxapp remote --kind file 'vitest run {files}'"}
    (sd / "test-cmd.json").write_text(json.dumps(cfg), encoding="utf-8")
    (sd / "plan.md").write_text(PLAN.format(cmd="echo hi > ran.txt"), encoding="utf-8")
    (tmp_path / "package.json").write_text(json.dumps({"devDependencies": {"vitest": "1"}}), encoding="utf-8")
    d = tmp_path / "bin"
    d.mkdir()
    (d / "maxapp").write_text(FAKE_MAXAPP, encoding="utf-8")
    (d / "maxapp").chmod(0o755 | stat.S_IEXEC)
    cp = run(tmp_path, "--fast", "--task", "T1", "--plan", ".superlite/plan.md", "--background", path=d)
    assert cp.returncode == 0 and "node_modules missing" not in cp.stderr, cp.stderr
    wait = next(ln for ln in cp.stdout.splitlines() if ln.startswith("wait: "))[len("wait: "):]
    w = run(tmp_path, *wait.split()[1:] if wait.split()[0] == "run_tests" else wait.split()[2:], path=d)
    assert w.returncode == 0, w.stderr + w.stdout
    assert (tmp_path / "maxapp.args").read_text(encoding="utf-8").splitlines()[-1] == "echo hi > ran.txt"


def test_background_parent_prints_no_task_cmd_note(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    cfg = {"language": "typescript", "test": "npx vitest run", "test_file": "maxapp remote --kind file 'vitest run {files}'"}
    (sd / "test-cmd.json").write_text(json.dumps(cfg), encoding="utf-8")
    (sd / "plan.md").write_text(PLAN.format(cmd="echo hi > ran.txt"), encoding="utf-8")
    d = tmp_path / "bin"
    d.mkdir()
    (d / "maxapp").write_text(FAKE_MAXAPP, encoding="utf-8")
    (d / "maxapp").chmod(0o755 | stat.S_IEXEC)
    cp = run(tmp_path, "--fast", "--task", "T1", "--plan", ".superlite/plan.md", "--background", path=d)
    assert cp.returncode == 0, cp.stderr
    assert "runs through maxapp remote" not in cp.stderr, cp.stderr
    gone = run(tmp_path, "--fast", "x.py", "--task", "T1", "--plan", ".superlite/none.md", "--background", path=d)
    assert "no plan found" not in gone.stderr, gone.stderr
