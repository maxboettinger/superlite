"""#1602: `run_tests --remote CMD` runs a command, parses its output and records it as a recorded run."""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parents[1] / "skills" / "subagent-driven-development" / "scripts"
GREEN = "printf '=== 3 passed, 1 skipped in 0.50s ===\\n'"
RED = "printf '=== 1 failed, 2 passed in 0.40s ===\\n'; exit 1"


def finish_mod():
    spec = importlib.util.spec_from_file_location("finish_for_1602", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "finish.py")
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(SCRIPTS))
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def proj(tmp_path):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(
        json.dumps({"language": "python", "test": "pytest -q", "setup": "touch setup.ran"}), encoding="utf-8")
    return tmp_path


def run(proj, *args, timeout=120):
    env = {k: v for k, v in os.environ.items() if k not in ("SUPERLITE_SL", "GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run([sys.executable, str(SCRIPTS / "run_tests.py"), *map(str, args)],
                          capture_output=True, text=True, cwd=proj, env=env, encoding="utf-8", timeout=timeout)


def summary(proj):
    return json.loads((proj / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))


def ledger(proj):
    p = proj / ".superlite" / "progress.md"
    return p.read_text(encoding="utf-8") if p.exists() else ""


def tests_lines(proj):
    return [ln for ln in ledger(proj).splitlines() if ln.startswith("- tests")]


def incidents(proj):
    p = proj / ".superlite" / "incidents.jsonl"
    return p.read_bytes() if p.exists() else b""


def test_remote_records_green(proj):
    r = run(proj, "--remote", GREEN)
    assert r.returncode == 0, r.stderr
    s = summary(proj)
    assert (s["passed"], s["failed"], s["skipped"]) == (3, 0, 1)
    assert s["scope"] == "remote" and s["recorded"] == GREEN
    assert re.match(r"^- tests remote passed=3 failed=0 skipped=1 seconds=[\d.]+ recorded$", tests_lines(proj)[-1])
    res, _, _ = finish_mod().test_result(proj / ".superlite" / "progress.md")
    assert res["mode"] == "remote" and res["recorded"] is True
    assert not (proj / "setup.ran").exists()
    assert r.stdout.strip().splitlines()[-1].startswith("3 0 1 ")


def test_remote_red(proj):
    r = run(proj, "--remote", RED)
    assert r.returncode == 1
    s = summary(proj)
    assert s["failed"] == 1 and s["passed"] == 2
    assert re.match(r"^- tests remote passed=2 failed=1 skipped=0 seconds=[\d.]+ recorded$", tests_lines(proj)[-1])


def test_remote_no_count_stops(proj):
    r = run(proj, "--remote", "echo hello")
    assert r.returncode == 1
    assert summary(proj)["error"].startswith("no tests ran:")
    assert tests_lines(proj) == []


def test_remote_scope(proj):
    r = run(proj, "--remote", GREEN, "--scope", "full")
    assert r.returncode == 2
    assert "--scope must be one word other than full or fast" in r.stderr
    r = run(proj, "--remote", GREEN, "--scope", "ci")
    assert r.returncode == 0
    assert tests_lines(proj)[-1].startswith("- tests ci passed=3")


@pytest.mark.parametrize("extra", [["--task", "T1"], ["--fast", "a.py"], ["--full"], ["--record"]])
def test_remote_refuses_other_modes(proj, extra):
    r = run(proj, "--remote", GREEN, *extra)
    assert r.returncode == 2, r.stderr
    assert tests_lines(proj) == []


def test_remote_opens_no_incident(proj):
    run(proj, "--remote", RED)
    assert incidents(proj) == b""


def test_remote_background_then_wait(proj):
    r = run(proj, "--remote", GREEN, "--background")
    assert r.returncode == 0, r.stderr
    path = re.search(r"^summary: (.+)$", r.stdout, re.M).group(1)
    w = run(proj, "--wait", path)
    assert w.returncode == 0, w.stderr + w.stdout
    assert "3 passed" in w.stdout + w.stderr


def test_remote_takes_env(proj):
    r = run(proj, "--remote", "sh -c 'printf \"=== $N passed in 0.1s ===\\n\"'", "--env", "N=4")
    assert r.returncode == 0, r.stderr
    assert summary(proj)["passed"] == 4


def test_remote_red_exit_without_count_records_nothing(proj):
    r = run(proj, "--remote", "echo 'ssh: connect to host x port 22: Connection refused'; exit 255")
    assert r.returncode == 1
    s = summary(proj)
    assert s["error"].startswith("no tests ran:")
    assert s["failed"] == 0
    assert tests_lines(proj) == []


def test_remote_every_exit_keeps_incidents(proj):
    inc = proj / ".superlite" / "incidents.jsonl"
    inc.write_text(json.dumps({"id": "I1", "file": "a.py", "line": 1, "context": "x", "kind": "test-failure", "status": "open"}) + "\n", encoding="utf-8")
    before = inc.read_bytes()
    for cmd, extra in ((GREEN, []), (RED, []), ("echo hello", []), ("no-such-cmd-1602", []), ("sleep 5", ["--limit", "1"])):
        run(proj, "--remote", cmd, *extra)
        assert inc.read_bytes() == before, cmd
    assert not list((proj / ".superlite").glob("no-result-*.log"))


def test_remote_background_summary_has_scope(proj):
    r = run(proj, "--remote", GREEN, "--background")
    path = re.search(r"^summary: (.+)$", r.stdout, re.M).group(1)
    w = run(proj, "--wait", path)
    assert w.returncode == 0, w.stderr
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    assert data["scope"] == "remote" and data["recorded"] == GREEN
