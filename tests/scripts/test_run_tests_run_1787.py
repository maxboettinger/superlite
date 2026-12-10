"""#1787: `run_tests --run CMD` records an ad-hoc command with an exit-code verdict."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
GREEN = "printf '=== 3 passed, 1 skipped in 0.50s ===\\n'"
RED = "printf '=== 1 failed, 2 passed in 0.40s ===\\n'; exit 1"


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


def tests_lines(proj):
    p = proj / ".superlite" / "progress.md"
    return [ln for ln in p.read_text(encoding="utf-8").splitlines() if ln.startswith("- tests")] if p.exists() else []


def incidents(proj):
    p = proj / ".superlite" / "incidents.jsonl"
    return p.read_bytes() if p.exists() else b""


def test_run_green_without_count_is_one_passed(proj):
    r = run(proj, "--run", "true")
    assert r.returncode == 0, r.stderr
    s = summary(proj)
    assert (s["passed"], s["failed"], s["mode"], s["scope"], s["recorded"]) == (1, 0, "recorded", "adhoc", "true")
    lines = tests_lines(proj)
    assert len(lines) == 1 and re.match(r"^- tests adhoc passed=1 failed=0 skipped=0 seconds=[\d.]+ recorded$", lines[0])
    assert incidents(proj) == b""


def test_run_red_without_count_is_one_failed(proj):
    r = run(proj, "--run", "exit 3")
    assert r.returncode == 1
    s = summary(proj)
    assert (s["failed"], s["passed"]) == (1, 0)
    assert any("exit 3 from `exit 3`" in str(f) for f in s["failures"])
    assert "failed=1" in tests_lines(proj)[-1]
    assert incidents(proj) == b""


def test_run_counted_output_uses_counts(proj):
    r = run(proj, "--run", GREEN)
    assert r.returncode == 0, r.stderr
    s = summary(proj)
    assert (s["passed"], s["skipped"]) == (3, 1)
    r = run(proj, "--run", RED)
    assert r.returncode == 1
    s = summary(proj)
    assert (s["failed"], s["passed"]) == (1, 2)


def test_run_scope_word(proj):
    assert run(proj, "--run", "true", "--scope", "loop").returncode == 0
    assert summary(proj)["scope"] == "loop"
    assert tests_lines(proj)[-1].startswith("- tests loop ")
    assert run(proj, "--run", "true", "--scope", "full").returncode == 2


@pytest.mark.parametrize("extra", [["--task", "T1"], ["--fast", "x.py"], ["--full"], ["--affected"], ["--record"], ["--wait"],
                                   ["--remote", "true"], ["--base-skips"], ["--", "-x"]])
def test_run_refuses_other_modes(proj, extra):
    r = run(proj, "--run", "true", *extra)
    assert r.returncode == 2, r.stderr
    assert f"run_tests: --run runs alone; it cannot be combined with {extra[0]}\n" in r.stderr
    assert tests_lines(proj) == []


def test_run_background_then_wait(proj):
    r = run(proj, "--run", "printf '2 passed\\n'", "--background")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip().splitlines()[-1].startswith("wait:")
    path = re.search(r"^summary: (.+)$", r.stdout, re.M).group(1)
    w = run(proj, "--wait", path)
    assert w.returncode == 0, w.stderr + w.stdout
    assert json.loads(w.stdout)["passed"] == 2
    r = run(proj, "--run", "exit 1", "--background")
    path = re.search(r"^summary: (.+)$", r.stdout, re.M).group(1)
    assert run(proj, "--wait", path).returncode == 1


def test_run_writes_no_full_summary_or_stamp(proj):
    r = run(proj, "--run", "true")
    assert r.returncode == 0
    assert not (proj / ".superlite" / "test-summary-full.json").exists()
    assert "unit layer stamped" not in r.stderr


def test_remote_count_less_unchanged(proj):
    r = run(proj, "--remote", "true")
    assert r.returncode == 1
    assert "no tests ran:" in r.stderr
    assert tests_lines(proj) == []


def test_run_zero_total_is_no_pass(proj):
    r = run(proj, "--run", "printf 'Executed 0 tests, with 0 failures\\n'")
    assert r.returncode == 1, r.stderr
    assert "no tests ran:" in r.stderr
    assert tests_lines(proj) == []
    assert summary(proj)["passed"] == 0


@pytest.mark.parametrize("code", [126, 127])
def test_run_start_errors_stay_stops(proj, code):
    r = run(proj, "--run", f"exit {code}")
    assert r.returncode == 2, r.stderr
    assert tests_lines(proj) == []
    assert incidents(proj) == b""


def test_run_fleet_wait_reports_green_and_red(proj, monkeypatch, capsys):
    sys.path.insert(0, str(SCRIPTS))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import fleet_io as io
    s1, s2 = proj / "s1.json", proj / "s2.json"
    assert run(proj, "--run", "true", "--background", "--summary", s1).returncode == 0
    assert run(proj, "--run", "exit 1", "--background", "--summary", s2).returncode == 0
    for s in (s1, s2):
        assert run(proj, "--wait", s).returncode in (0, 1)
    sd = proj / ".superlite"
    (sd / "fleet").mkdir(exist_ok=True)
    (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {}}), encoding="utf-8")
    monkeypatch.chdir(proj)
    io.main(["wait", "--wave", "--tests", str(s1), "--tests", str(s2), "--timeout", "120000", "--plan", str(sd)])
    out = capsys.readouterr().out.splitlines()
    assert any(ln.startswith(f"tests {s1} GREEN") for ln in out), out
    assert any(ln.startswith(f"tests {s2} RED") for ln in out), out
