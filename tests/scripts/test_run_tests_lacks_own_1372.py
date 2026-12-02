"""#1372: a tree run that lacks the caller's own files warns on its summary line (GitHub #1372)."""
from __future__ import annotations

import json

from test_isolated_review_builds_479 import go, repo, rewrite  # noqa: E402  # puts the scripts folder on sys.path

import run_tests as rt  # noqa: E402

INFO = {"T1": {"owns": ["src/a.py"]}, "T2": {"owns": ["src/b.py"]}}


def fleet(tmp_path, label="T1"):
    (tmp_path / ".superlite" / "fleet.json").write_text(
        json.dumps({"workers": {"W3": {"role": "fixer", "task": label, "label": label, "state": "busy"}}}), encoding="utf-8")


def summary(tmp_path):
    return json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))


def test_caller_owns():
    assert rt.caller_owns(INFO, None, None, "T1", ["tests/t.py"]) == ("T1", ["src/a.py", "tests/t.py"])
    task, files = rt.caller_owns(INFO, None, None, "T1,T2", ["tests/t.py"])
    assert files == ["src/a.py", "src/b.py", "tests/t.py"] and task == "T1"
    assert rt.caller_owns(INFO, None, "W3", "rev-T1", ["tests/t.py"]) == (None, ["tests/t.py"])
    assert rt.caller_owns(INFO, None, "W3", None, ["tests/t.py"]) == (None, ["tests/t.py"])
    assert rt.caller_owns(INFO, None, "T1", None, ["tests/t.py"]) == ("T1", ["src/a.py", "tests/t.py"])


def test_green_tree_run_warns_lacking_own(tmp_path):
    plan = repo(tmp_path)
    fleet(tmp_path)
    rewrite(tmp_path, "src/a.py")
    cp = go(tmp_path, plan, "--fast", "src/b.py", WORKER="W3", AGENT="fixer-sonnet")
    assert cp.returncode == 0, cp.err
    line = next(ln for ln in cp.err.splitlines() if ln.startswith("run_tests: WARNING:"))
    assert "src/a.py" in line and "T1" in line and "--task T1" in line
    data = summary(tmp_path)
    assert line.removeprefix("run_tests: WARNING: ") in data["warning"]
    assert data["lacks_own"] == {"task": "T1", "files": ["src/a.py"]}
    assert rt.summary_line(data).endswith("; WARNING: tested without your changes to 1 file (src/a.py); rerun with --task T1")


def test_no_warning_when_tree_holds_own(tmp_path):
    plan = repo(tmp_path)
    fleet(tmp_path)
    rewrite(tmp_path, "src/a.py")
    cp = go(tmp_path, plan, "--fast", "src/b.py", "--task", "T1", WORKER="W3", AGENT="fixer-sonnet")
    assert cp.returncode == 0, cp.err
    assert "lacks_own" not in summary(tmp_path)
    assert "run_tests: WARNING:" not in cp.err


def test_worker_flag_ignored_named(tmp_path):
    plan = repo(tmp_path)
    cp = go(tmp_path, plan, "--fast", "src/b.py", "--worker", "T1", WORKER="W3", AGENT="fixer-sonnet")
    assert cp.err.count("run_tests: --worker T1 ignored: fleet worker W3 tests in tree worker-W3") == 1
