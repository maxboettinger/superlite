"""#1593: `run_tests --wait PATH` ends at once when PATH is a summary no run writes."""
from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parents[1] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import run_tests as rt  # noqa: E402
from _fixtures import DISK_FREE  # noqa: E402


def run(*args, cwd=None, timeout=120):
    env = {k: v for k, v in os.environ.items() if k != "SUPERLITE_SL"}
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run([sys.executable, str(SCRIPTS / "run_tests.py"), *map(str, args)],
                          capture_output=True, text=True, cwd=cwd, env=env, encoding="utf-8", timeout=timeout)


def test_missing_path_fails_fast(tmp_path):
    p = tmp_path / "nope.json"
    t0 = time.monotonic()
    r = run("--wait", p, "--timeout", "30", cwd=tmp_path)
    assert r.returncode == 2
    assert time.monotonic() - t0 < 5
    assert "run_tests: no such summary: " in r.stderr and str(p) in r.stderr and "(no run writes it)" in r.stderr


def test_missing_folder_fails_fast(tmp_path):
    p = tmp_path / "gone" / "s.json"
    r = run("--wait", p, "--timeout", "30", cwd=tmp_path)
    assert r.returncode == 2
    assert "run_tests: no such summary: " in r.stderr and str(p) in r.stderr and "(no run writes it)" in r.stderr


def test_meta_beside_keeps_waiting(tmp_path):
    (tmp_path / "s.meta").write_text("{}\n", encoding="utf-8")
    r = run("--wait", tmp_path / "s.json", "--timeout", "1", cwd=tmp_path)
    assert "no such summary" not in r.stderr
    assert "no result yet" in r.stderr + r.stdout


def test_pid_beside_keeps_waiting(tmp_path):
    sleeper = subprocess.Popen(["sleep", "30"])
    try:
        (tmp_path / "s.pid").write_text(f"{sleeper.pid}\n", encoding="utf-8")
        r = run("--wait", tmp_path / "s.json", "--timeout", "1", cwd=tmp_path)
        assert "no such summary" not in r.stderr
        assert "no result yet" in r.stderr + r.stdout
    finally:
        sleeper.kill()
        sleeper.wait()


def test_pointer_names_path_keeps_waiting(tmp_path):
    proj = tmp_path / "proj"
    sd = proj / ".superlite"
    sd.mkdir(parents=True)
    target = tmp_path / "elsewhere" / "run.json"
    rt.pointer_path(sd / "test-summary.json").write_text(
        json.dumps({"id": "x", "summary": str(target)}), encoding="utf-8")
    r = run("--wait", target, "--timeout", "1", cwd=proj)
    assert "no such summary" not in r.stderr
    assert "no result yet" in r.stderr + r.stdout


def test_existing_summary_unchanged(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"passed": 3, "failed": 0, "skipped": 0, "task": "T1", "mode": "fast"}), encoding="utf-8")
    r = run("--wait", p, "--timeout", "5", cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    assert "tests (" in r.stdout + r.stderr


def test_atomic_write_uses_jsonfile(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(rt.jsonfile, "write_atomic", lambda *a, **k: calls.append((a, k)))
    p = tmp_path / "a.txt"
    rt.atomic_write(p, "x")
    assert calls == [((p, "x"), {})]


# F-T3-4..8: --remote and task cmd= fixes of the run_tests selection batch (b506)
FAKE_MAXAPP = '#!/bin/sh\nfor a in "$@"; do printf \'%s\\n\' "$a" >> "$MAXAPP_ARGS"; last=$a; done\nsh -c "$last"\n'
ZERO = "echo 'Executed 0 tests, with 0 failures (0 unexpected) in 0.0 (0.0) seconds'; exit 1"
PASSED_RED = "echo '3 passed'; exit 1"


def proj_run(proj, *args, path=None, timeout=120):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") and k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    env.update(DISK_FREE, SUPERLITE_HOME=str(proj / "home"), SUPERLITE_SHIP_TOOL="maxapp", PYTHONIOENCODING="utf-8", MAXAPP_ARGS=str(proj / "maxapp.args"))
    if path:
        env["PATH"] = f"{path}{os.pathsep}{env['PATH']}"
    return subprocess.run([sys.executable, str(SCRIPTS / "run_tests.py"), *map(str, args)],
                          capture_output=True, text=True, cwd=proj, env=env, encoding="utf-8", timeout=timeout)


def fake_maxapp(proj):
    d = proj / "bin"
    d.mkdir(exist_ok=True)
    f = d / "maxapp"
    f.write_text(FAKE_MAXAPP, encoding="utf-8")
    f.chmod(f.stat().st_mode | stat.S_IEXEC)
    return d


def plan_project(proj, cmd, config):
    sl = proj / ".superlite"
    sl.mkdir(exist_ok=True)
    (sl / "test-cmd.json").write_text(json.dumps(config), encoding="utf-8")
    (sl / "plan.md").write_text(f"# Plan\n\n### T1 a\n**Owns:** x.py\n**Tests:** fast cmd={cmd}\n", encoding="utf-8")


def ledger_tests(proj):
    p = proj / ".superlite" / "progress.md"
    return [ln for ln in p.read_text(encoding="utf-8").splitlines() if ln.startswith("- tests")] if p.exists() else []


@pytest.mark.parametrize("config", [
    {"language": "typescript", "test": "vitest run"},
    {"language": "swift", "test": "xcodebuild test {only_testing}"},
])
def test_remote_background_skips_default_runner_gates(tmp_path, config):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(config), encoding="utf-8")
    (tmp_path / "package.json").write_text(json.dumps({"devDependencies": {"vitest": "1"}}), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, env=env, check=True)  # has_swift reads the git tree
    fg = proj_run(tmp_path, "--remote", "echo '3 passed'")
    assert fg.returncode == 0, fg.stderr
    bg = proj_run(tmp_path, "--remote", "echo '3 passed'", "--background")
    assert bg.returncode == 0, bg.stderr
    path = re.search(r"^summary: (.+)$", bg.stdout, re.M).group(1)
    w = proj_run(tmp_path, "--wait", path)
    assert w.returncode == 0, w.stderr + w.stdout


def test_remote_wrap_keeps_prefix_assignment():
    assert rt.remote_wrap("MODE='hello world' maxapp remote --kind file 'vitest run {files}'", "bun run x") == \
        "MODE='hello world' maxapp remote --kind file 'bun run x'"
    assert rt.remote_wrap("maxapp remote 'a'", "b c") == "maxapp remote 'b c'"


def test_task_cmd_remote_prefix_assignment_reaches_maxapp(tmp_path):
    plan_project(tmp_path, "echo $MODE > mode.txt", {"language": "python", "test": "MODE='hello world' maxapp remote 'pytest'"})
    cp = proj_run(tmp_path, "--task", "T1", "--plan", ".superlite/plan.md", path=fake_maxapp(tmp_path))
    assert cp.returncode == 0, cp.stderr
    assert (tmp_path / "mode.txt").read_text(encoding="utf-8").strip() == "hello world"


@pytest.mark.parametrize("cmd", [ZERO, "echo 'Executed 0 tests, with 0 failures'"])
def test_remote_zero_total_stops_foreground(tmp_path, cmd):
    (tmp_path / ".superlite").mkdir()
    cp = proj_run(tmp_path, "--remote", cmd)
    assert cp.returncode == 1, cp.stderr
    data = json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert data["error"].startswith("no tests ran:") and data["failed"] == 0
    assert ledger_tests(tmp_path) == []
    assert not (tmp_path / ".superlite" / "incidents.jsonl").exists()


def test_remote_zero_total_stops_background_and_wait(tmp_path):
    (tmp_path / ".superlite").mkdir()
    bg = proj_run(tmp_path, "--remote", ZERO, "--background")
    path = re.search(r"^summary: (.+)$", bg.stdout, re.M).group(1)
    w = proj_run(tmp_path, "--wait", path)
    assert w.returncode == 1, w.stderr + w.stdout
    assert json.loads(Path(path).read_text(encoding="utf-8"))["error"].startswith("no tests ran:")
    assert ledger_tests(tmp_path) == []


def test_remote_counted_red_exit_keeps_synthesized_failure(tmp_path):
    (tmp_path / ".superlite").mkdir()
    cp = proj_run(tmp_path, "--remote", PASSED_RED)
    assert cp.returncode == 1
    assert re.match(r"^- tests remote passed=3 failed=1 skipped=0 ", ledger_tests(tmp_path)[-1])


def test_paths_not_run_compared_before_remote_wrap(tmp_path):
    plan_project(tmp_path, "sh tests/a.sh", {"language": "typescript", "test": "maxapp remote 'vitest run'", "test_file": "maxapp remote --kind file 'vitest run {files}'"})
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "a.sh").write_text("exit 0\n", encoding="utf-8")
    cp = proj_run(tmp_path, "--fast", "tests/a.sh", "tests/b.sh", "--task", "T1", "--plan", ".superlite/plan.md", path=fake_maxapp(tmp_path))
    assert "run_tests: --fast paths not run: tests/b.sh (T1's" in cp.stderr, cp.stderr
    data = json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert data["paths_not_run"] == ["tests/b.sh"]


@pytest.mark.parametrize("spelling", ["src/index.ts", "./src/index.ts", "ABS"])
def test_fast_spellings_find_the_same_importers(tmp_path, monkeypatch, spelling):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "typescript", "test": "vitest run"}), encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "index.ts").write_text("export const x = 1\n", encoding="utf-8")
    (tmp_path / "test").mkdir()
    (tmp_path / "test" / "index.test.ts").write_text("import { x } from '../src/index'\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    arg = str(tmp_path / "src" / "index.ts") if spelling == "ABS" else spelling
    assert rt.expand_fast_paths([arg]) == ["test/index.test.ts"]
    assert rt.expand_fast_paths(["nope/x.ts"]) == ["nope/x.ts"]
