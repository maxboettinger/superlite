"""#1579 --fast paths a task cmd= does not run are named; #1617 a bare --fast runs the task cmd=, through maxapp remote when the fast command does."""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))
import run_tests as rt  # noqa: E402
from _fixtures import DISK_FREE  # noqa: E402

RUN_TESTS = (rt.SCRIPTS / "run_tests.py")
PLAN = "# Plan\n\n### T1 a\n**Owns:** x.py\n**Tests:** fast {tests}\n"
FAKE_MAXAPP = '#!/bin/sh\nfor a in "$@"; do printf \'%s\\n\' "$a" >> "$MAXAPP_ARGS"; last=$a; done\nsh -c "$last"\n'


def setup(tmp_path, cmd, config=None, tests=None):
    sl = tmp_path / ".superlite"
    sl.mkdir(exist_ok=True)
    (sl / "test-cmd.json").write_text(json.dumps(config or {"language": "python", "test": "pytest"}), encoding="utf-8")
    (sl / "plan.md").write_text(PLAN.format(tests=tests if tests is not None else (f"cmd={cmd}" if cmd else "")), encoding="utf-8")
    return sl


def run(tmp_path, *args, path=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env.update(DISK_FREE, SUPERLITE_HOME=str(tmp_path / "home"), SUPERLITE_SHIP_TOOL="maxapp", PYTHONIOENCODING="utf-8", MAXAPP_ARGS=str(tmp_path / "maxapp.args"))
    if path:
        env["PATH"] = f"{path}{os.pathsep}{env['PATH']}"
    sl = tmp_path / ".superlite"
    return subprocess.run([sys.executable, str(RUN_TESTS), *map(str, args), "--log", str(sl / "i.jsonl"), "--ledger", str(sl / "l.md"),
                           "--summary", str(sl / "test-summary.json")], capture_output=True, cwd=tmp_path, env=env, timeout=120, text=True)


def summary(tmp_path):
    return json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))


def fake_maxapp(tmp_path):
    d = tmp_path / "bin"
    d.mkdir()
    p = d / "maxapp"
    p.write_text(FAKE_MAXAPP, encoding="utf-8")
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return d


REMOTE = {"language": "typescript", "test": "maxapp remote 'vitest run'", "test_file": "maxapp remote --kind file 'vitest run {files}'"}


def test_bare_fast_runs_task_cmd(tmp_path):
    setup(tmp_path, "echo hi > ran.txt")
    cp = run(tmp_path, "--fast", "--task", "T1", "--plan", ".superlite/plan.md")
    assert cp.returncode == 0, cp.stderr
    assert (tmp_path / "ran.txt").exists()
    assert "run_tests: T1 runs its **Tests:** cmd: " in cp.stderr


def test_bare_fast_needs_cmd(tmp_path):
    setup(tmp_path, None, tests="")
    msg = "--fast needs PATHS; only --task Tn whose **Tests:** line has cmd= runs without them"
    cp = run(tmp_path, "--fast", "--task", "T1", "--plan", ".superlite/plan.md")
    assert cp.returncode == 2 and msg in cp.stderr, cp.stderr
    cp = run(tmp_path, "--fast")
    assert cp.returncode == 2 and msg in cp.stderr, cp.stderr


def test_paths_not_named_are_listed(tmp_path):
    setup(tmp_path, "sh tests/a.sh")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "a.sh").write_text("exit 0\n", encoding="utf-8")
    cp = run(tmp_path, "--fast", "tests/a.sh", "tests/b.sh", "tests/c.py", "--task", "T1", "--plan", ".superlite/plan.md")
    assert ("run_tests: --fast paths not run: tests/b.sh, tests/c.py (T1's **Tests:** cmd= runs instead); "
            "run them without --task: run_tests --fast tests/b.sh tests/c.py") in cp.stderr, cp.stderr
    assert "--fast paths are not passed to T1's **Tests:** cmd=" in cp.stderr
    assert summary(tmp_path)["paths_not_run"] == ["tests/b.sh", "tests/c.py"]


def test_all_named_lists_nothing(tmp_path):
    setup(tmp_path, "sh tests/a.sh")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "a.sh").write_text("exit 0\n", encoding="utf-8")
    cp = run(tmp_path, "--fast", "tests/a.sh", "--task", "T1", "--plan", ".superlite/plan.md")
    assert "paths not run" not in cp.stderr and "paths_not_run" not in summary(tmp_path)
    setup(tmp_path, "cd sub && sh ./a.sh")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "a.sh").write_text("exit 0\n", encoding="utf-8")
    cp = run(tmp_path, "--fast", "sub/a.sh", "--task", "T1", "--plan", ".superlite/plan.md")
    assert "--fast paths not run: sub/a.sh " in cp.stderr and summary(tmp_path)["paths_not_run"] == ["sub/a.sh"]


def test_summary_line_names_paths_not_run():
    got = rt.summary_line({"mode": "fast", "passed": 1, "failed": 0, "paths_not_run": ["a", "b", "c", "d"]})
    assert got == "tests (fast): 1 passed, 0 failed; --fast paths not run: a, b, c (+1 more)"


def test_remote_wrap():
    assert rt.remote_wrap("maxapp remote --timeout 40 --kind file 'bunx vitest run {files}'", "bun run check:adr") == \
        "maxapp remote --timeout 40 --kind file 'bun run check:adr'"
    assert rt.remote_wrap("uv run pytest {files}", "bun x") is None
    assert rt.remote_wrap("maxapp remote 'a {files}'", "maxapp remote 'b'") is None


def test_task_cmd_goes_remote(tmp_path):
    setup(tmp_path, "echo hi > ran.txt", config=REMOTE)
    cp = run(tmp_path, "--task", "T1", "--plan", ".superlite/plan.md", path=fake_maxapp(tmp_path))
    assert cp.returncode == 0, cp.stderr
    assert (tmp_path / "maxapp.args").read_text(encoding="utf-8").splitlines() == ["remote", "--kind", "file", "echo hi > ran.txt"]
    assert ("run_tests: T1's **Tests:** cmd= runs through maxapp remote, as the project's fast command does: "
            "maxapp remote --kind file 'echo hi > ran.txt'") in cp.stderr


def test_local_fast_command_keeps_cmd_local(tmp_path):
    setup(tmp_path, "echo hi > ran.txt", config={"language": "python", "test": "maxapp remote 'pytest'", "test_file": "pytest {files}"})
    cp = run(tmp_path, "--task", "T1", "--plan", ".superlite/plan.md", path=fake_maxapp(tmp_path))
    assert not (tmp_path / "maxapp.args").exists()
    assert "runs through maxapp remote" not in cp.stderr, cp.stderr


def test_remote_cmd_not_wrapped_twice(tmp_path):
    setup(tmp_path, "maxapp remote 'echo hi'", config=REMOTE)
    run(tmp_path, "--task", "T1", "--plan", ".superlite/plan.md", path=fake_maxapp(tmp_path))
    lines = (tmp_path / "maxapp.args").read_text(encoding="utf-8").splitlines()
    assert lines.count("remote") == 1 and lines[-1] == "echo hi"


def test_bare_fast_background_refused_in_parent(tmp_path):
    setup(tmp_path, None, tests="")
    cp = run(tmp_path, "--fast", "--background")
    assert cp.returncode == 2 and "--fast needs PATHS" in cp.stderr, cp.stderr
    assert not (tmp_path / ".superlite" / "test-summary.json").exists()
    assert not list((tmp_path / ".superlite").glob("*.pid")) and "background" not in cp.stdout.lower()


def test_bare_fast_usage_error_summary_is_fast(tmp_path):
    setup(tmp_path, None, tests="")
    cp = run(tmp_path, "--fast")
    assert cp.returncode == 2, cp.stderr
    assert summary(tmp_path)["mode"] == "fast"


def test_bare_fast_mutation_tree_skips_module_links(tmp_path, monkeypatch):
    setup(tmp_path, None, tests="")
    linked = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(rt.mutate, "tree_of", lambda _p: (tmp_path, tmp_path))
    monkeypatch.setattr(rt, "enter_mutation_tree", lambda *_a: None)
    monkeypatch.setattr(rt, "link_mutation_modules", lambda *a: linked.append(a))
    rt.main(["--fast", "--summary", str(tmp_path / ".superlite" / "s.json")])
    assert linked == []
