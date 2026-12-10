"""#1808: run_tests keeps the host's state folder and session ids out of every test subprocess."""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
RUN_TESTS = SCRIPTS / "run_tests.py"
sys.path.insert(0, str(SCRIPTS))
import run_tests  # noqa: E402
from test_run_tests_mutate_1178 import go, printing, repo  # noqa: E402

HOST = ("SUPERLITE_STATE_DIR", "SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PROJECT_DIR", "SUPERLITE_PROJECT_DIR")
DUMP = '''import json, os, sys
keys = ["SUPERLITE_STATE_DIR", "SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PROJECT_DIR", "SUPERLITE_PROJECT_DIR"]
with open(sys.argv[1], "w", encoding="utf-8") as fh:
    fh.write(json.dumps({k: os.environ[k] for k in keys if k in os.environ}))
print("1 passed")
'''


def rt(cwd, host, *args):
    env = {k: v for k, v in os.environ.items() if k not in HOST}
    env.update({k: str(host) for k in HOST}, PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, str(RUN_TESTS), *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=120)


def counts(cp):
    return cp.stdout.strip().splitlines()[-1].split()[:2]


def project(tmp_path, with_setup=True):
    (tmp_path / "dump.py").write_text(DUMP, encoding="utf-8")
    run = f"{shlex.quote(sys.executable)} {shlex.quote(str(tmp_path / 'dump.py'))}"
    spec = {"language": "go", "test": f"{run} {shlex.quote(str(tmp_path / 'test.json'))}"}
    if with_setup:
        spec["setup"] = f"{run} {shlex.quote(str(tmp_path / 'setup.json'))}"
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(spec), encoding="utf-8")
    return run


def test_child_env_drops_host_state_and_session(monkeypatch):
    for k in (*HOST, "SUPERLITE_FLEET_ROLE"):
        monkeypatch.setenv(k, "/host/x" if k != "SUPERLITE_FLEET_ROLE" else "lead")
    env = run_tests.child_env()
    assert not [k for k in (*HOST, "SUPERLITE_FLEET_ROLE") if k in env]
    assert "PATH" in env
    assert all(k in os.environ for k in (*HOST, "SUPERLITE_FLEET_ROLE"))
    assert tuple(run_tests.HOST_VARS) == HOST


def test_child_env_extra_wins(monkeypatch):
    for k in HOST:
        monkeypatch.setenv(k, "/host/x")
    assert run_tests.child_env({"SUPERLITE_STATE_DIR": "/mine"})["SUPERLITE_STATE_DIR"] == "/mine"


def test_cli_test_command_and_setup_see_no_host_vars(tmp_path):
    host = tmp_path / "host"
    host.mkdir()
    proj = tmp_path / "proj"
    proj.mkdir()
    project(proj)
    cp = rt(proj, host, "--full")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert json.loads((proj / "test.json").read_text(encoding="utf-8")) == {}
    assert json.loads((proj / "setup.json").read_text(encoding="utf-8")) == {}
    assert list(host.iterdir()) == []


def test_run_command_sees_no_host_vars(tmp_path):
    host = tmp_path / "host"
    host.mkdir()
    (tmp_path / "dump.py").write_text(DUMP, encoding="utf-8")
    out = tmp_path / "run.json"
    cp = rt(tmp_path, host, "--run", f"{shlex.quote(sys.executable)} {shlex.quote(str(tmp_path / 'dump.py'))} {shlex.quote(str(out))}")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert json.loads(out.read_text(encoding="utf-8")) == {}


def test_env_flag_sets_one_back(tmp_path):
    host = tmp_path / "host"
    host.mkdir()
    proj = tmp_path / "proj"
    proj.mkdir()
    project(proj, with_setup=False)
    cp = rt(proj, host, "--full", "--env", "SUPERLITE_STATE_DIR=/explicit")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert json.loads((proj / "test.json").read_text(encoding="utf-8")) == {"SUPERLITE_STATE_DIR": "/explicit"}


def test_mutation_tree_child_keeps_tree_state_dir(tmp_path):
    x, tree, plan = repo(tmp_path, cmd=printing(before="import os;open('seen.txt','w').write(os.environ.get('SUPERLITE_STATE_DIR',''));"))
    host = tmp_path / "host"
    host.mkdir()
    env = {k: v for k, v in os.environ.items() if k not in HOST and k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    env.update(SUPERLITE_STATE_DIR=str(host), PYTHONIOENCODING="utf-8")
    cp = subprocess.run([sys.executable, str(RUN_TESTS), "--plan", str(plan), "--fast", "src/b.py"], cwd=tree, env=env, capture_output=True, text=True, timeout=120)
    assert cp.returncode == 0, cp.stderr
    assert (tree / "seen.txt").read_text(encoding="utf-8") == str(tree / ".superlite")
    assert list(host.iterdir()) == []
