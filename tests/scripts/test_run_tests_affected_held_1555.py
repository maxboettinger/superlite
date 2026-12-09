"""#1555: run_tests --affected in a task or worker tree drops the picks the tree keeps at base."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import run_tests as rt  # noqa: E402

PLAN = """# Plan

### T1 a
**Owns:** src/a.sh

### T2 b
**Owns:** tests/test_b.sh
"""
STRIP = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "SUPERLITE_STATE_DIR")


def env_for(tmp_path, **extra):
    env = {k: v for k, v in os.environ.items() if k not in STRIP and not k.startswith("SUPERLITE_FLEET_")}
    env["SUPERLITE_HOME"] = str(tmp_path / "home")
    env.update(extra)
    return env


def git(root, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=root, check=True,
                   capture_output=True, text=True, env=env_for(root))


def write(root, rel, text):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def repo(tmp_path, files, cfg=True):
    root = tmp_path / "repo"
    for rel, text in files.items():
        write(root, rel, text)
    git(root, "init", "-q")
    write(root, ".git/info/exclude", ".superlite/\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "base")
    write(root, ".superlite/plan.md", PLAN)
    if cfg:
        got = tmp_path / "got.txt"
        cmd = f"printf '%s\\n' {{files}} > {got}; echo '1 passed'"
        write(root, ".superlite/test-cmd.json", json.dumps({"language": "shell", "lock": False, "isolate": True,
                                                            "test": f"echo FULL > {got}; echo '1 passed'", "test_file": cmd}))
    return root


SHELL = {"src/a.sh": "echo a\n", "tests/test_a.sh": "echo test a\n", "tests/test_b.sh": "# uses a.sh\necho b\n"}


def args(root):
    sl = root / ".superlite"
    return ["--plan", str(sl / "plan.md"), "--log", str(sl / "incidents.jsonl"), "--ledger", str(sl / "ledger.md"),
            "--summary", str(sl / "test-summary.json")]


def run(root, *argv, env=None):
    return subprocess.run([sys.executable, str(SCRIPTS / "run_tests.py"), *argv, *args(root)], cwd=root,
                          capture_output=True, text=True, timeout=120, env=env or env_for(root.parent))


def summary(root):
    return json.loads((root / ".superlite/test-summary.json").read_text(encoding="utf-8"))


def got(root):
    p = root.parent / "got.txt"
    return p.read_text(encoding="utf-8").split() if p.exists() else None


def test_affected_drops_sibling_owned_pick(tmp_path):
    root = repo(tmp_path, SHELL)
    write(root, "src/a.sh", "echo a2\n")
    write(root, "tests/test_b.sh", "# uses a.sh\necho b2\n")
    r = run(root, "--affected", "--task", "T1")
    assert r.returncode == 0, r.stderr
    assert "1 changed, 2 selected" in r.stderr, r.stderr
    assert got(root) == ["tests/test_a.sh"], r.stderr
    assert "--affected: kept at base in T1's tree, not run: tests/test_b.sh (of unfinished T2)" in r.stderr
    s = summary(root)
    assert s["affected"]["held"] == {"tests/test_b.sh": ["T2"]}
    assert s["affected"]["selected"] == ["tests/test_a.sh", "tests/test_b.sh"]


def test_affected_drops_running_sibling_new_file(tmp_path):
    root = repo(tmp_path, {**SHELL, "tests/test_b.sh": "echo b\n"})
    write(root, ".superlite/dispatch-log.jsonl", '{"time": "2026-12-08T10:00:00", "fresh": ["T2"]}\n')
    write(root, "src/a.sh", "echo a2\n")
    write(root, "tests/test_new.sh", "# runs a.sh\necho new\n")
    r = run(root, "--affected", "--task", "T1")
    assert r.returncode == 0, r.stderr
    assert got(root) == ["tests/test_a.sh"], r.stderr
    assert "--affected: kept at base in T1's tree, not run: tests/test_new.sh (of unfinished T2)" in r.stderr
    assert summary(root)["affected"]["held"] == {"tests/test_new.sh": ["T2"]}


def test_affected_all_held_exits_2(tmp_path):
    files = {k: v for k, v in SHELL.items() if k != "tests/test_a.sh"}
    root = repo(tmp_path, files)
    write(root, "src/a.sh", "echo a2\n")
    write(root, "tests/test_b.sh", "# uses a.sh\necho b2\n")
    r = run(root, "--affected", "--task", "T1")
    assert r.returncode == 2, r.stderr
    err = summary(root)["error"]
    assert err.startswith("--affected: every selected test file is kept at base in T1's tree:"), err
    assert err.endswith("if T1 needs one, rerun with --also F"), err
    assert "tests/test_b.sh" in err
    assert got(root) is None
    log = root / ".superlite/incidents.jsonl"
    assert not log.exists() or not log.read_text(encoding="utf-8").strip()


def test_affected_worker_tree_all_held_tail(tmp_path):
    root = repo(tmp_path, SHELL)
    write(root, "tests/test_b.sh", "echo b2\n")
    env = env_for(tmp_path, SUPERLITE_FLEET_WORKER="W7", SUPERLITE_FLEET_AGENT="superlite:implementer")
    r = run(root, "--affected", env=env)
    assert r.returncode == 2, r.stderr
    err = summary(root)["error"]
    assert err.startswith("--affected: every selected test file is kept at base in worker-W7's tree:"), err
    assert err.endswith("they stay at base while their task or worker is busy; rerun after it commits"), err
    assert got(root) is None


def test_affected_overlay_once(tmp_path, monkeypatch):
    root = repo(tmp_path, SHELL)
    write(root, "src/a.sh", "echo a2\n")
    write(root, "tests/test_b.sh", "# uses a.sh\necho b2\n")
    for k in (*STRIP, "SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_AGENT", "SUPERLITE_FLEET_ROLE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(root)
    calls, real = [], rt.fast_overlay

    def spy(*a, **kw):
        calls.append(a)
        return real(*a, **kw)

    monkeypatch.setattr(rt, "fast_overlay", spy)
    assert rt.main(["--affected", "--task", "T1", *args(root)]) == 0
    assert len(calls) == 1
    assert got(root) == ["tests/test_a.sh"]


def test_fast_paths_unchanged(tmp_path):
    root = repo(tmp_path, SHELL)
    write(root, "src/a.sh", "echo a2\n")
    write(root, "tests/test_b.sh", "# uses a.sh\necho b2\n")
    r = run(root, "--fast", "tests/test_b.sh", "--task", "T1")
    assert r.returncode == 0, r.stderr
    assert got(root) == ["tests/test_b.sh"]
    assert "--affected" not in r.stderr
    assert "affected" not in summary(root)


def test_python_runner_no_drop(tmp_path):
    files = {"src/a.py": "A = 1\n", "tests/test_a.py": "def test_a():\n    assert True\n",
             "tests/test_b.py": "# uses a\ndef test_b():\n    assert True\n"}
    root = repo(tmp_path, files, cfg=False)
    write(root, ".superlite/plan.md", PLAN.replace("src/a.sh", "src/a.py").replace("tests/test_b.sh", "tests/test_b.py"))
    write(root, "src/a.py", "A = 2\n")
    write(root, "tests/test_b.py", "# uses a\ndef test_b():\n    assert 1\n")
    r = run(root, "--affected", "--task", "T1")
    assert r.returncode == 0, r.stderr
    s = summary(root)
    assert s["passed"] == 2, s
    assert "held" not in s["affected"]
    assert "kept at base" not in r.stderr


def test_marker_local_pytest_runner_keeps_held_pick(tmp_path):
    slow = "import pytest\n\n\n@pytest.mark.slow\ndef test_x():\n    assert True\n"
    files = {"src/a.py": "A = 1\n", "tests/test_a.py": slow, "tests/test_b.py": "# uses a\n" + slow}
    root = repo(tmp_path, files, cfg=False)
    write(root, ".superlite/plan.md", PLAN.replace("src/a.sh", "src/a.py").replace("tests/test_b.sh", "tests/test_b.py"))
    write(root, ".superlite/test-cmd.json", json.dumps({"language": "python", "lock": False, "isolate": True, "test": "echo REMOTE; echo '1 passed'"}))
    write(root, "src/a.py", "A = 2\n")
    write(root, "tests/test_b.py", "# uses a\n" + slow + "\n")
    r = run(root, "--affected", "--task", "T1", "-m", "slow")
    assert r.returncode == 0, r.stderr
    assert "local pytest runner" in r.stderr, r.stderr
    assert "kept at base" not in r.stderr, r.stderr
    s = summary(root)
    assert s["passed"] == 2, s
    assert "held" not in s["affected"]


def test_whole_command_runner_says_dropped_not_run(tmp_path):
    root = repo(tmp_path, SHELL)
    got_file = tmp_path / "got.txt"
    write(root, ".superlite/test-cmd.json", json.dumps({"language": "shell", "lock": False, "isolate": True,
                                                        "test": f"echo FULL > {got_file}; echo '1 passed'",
                                                        "test_file": f"echo WHOLE > {got_file}; echo '1 passed'"}))
    write(root, "src/a.sh", "echo a2\n")
    write(root, "tests/test_b.sh", "# uses a.sh\necho b2\n")
    r = run(root, "--affected", "--task", "T1")
    assert r.returncode == 0, r.stderr
    assert "dropped from the selection" in r.stderr, r.stderr
    assert "tests/test_b.sh (of unfinished T2)" in r.stderr
    assert "not run" not in r.stderr, r.stderr
