"""A packet shows a --tests log and the tests seen failing, then fixed (#1621)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

SD = Path(__file__).resolve().parent.parent.parent / "skills" / "subagent-driven-development" / "scripts"
SPEC = "# Spec\n\nDoubles z.\n\n## Review Focus\n\n- a: numeric\n"


def git(repo: Path, *args: str) -> None:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.name", "T")
    git(tmp_path, "config", "user.email", "t@example.com")
    git(tmp_path, "config", "commit.gpgsign", "false")
    (tmp_path / ".gitignore").write_text("out.md\nspec.md\nlog.txt\nsum.json\n", encoding="utf-8")
    (tmp_path / "spec.md").write_text(SPEC, encoding="utf-8")
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "base")
    (tmp_path / ".superlite").mkdir()
    return tmp_path


def section4(repo: Path, *extra: str) -> str:
    r = subprocess.run([sys.executable, str(SD / "pt_review.py"), "packet", "--inline", "--spec", str(repo / "spec.md"), "--root", str(repo),
                        "--out", str(repo / "out.md"), "--wait-timeout", "1", *extra], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    text = (repo / "out.md").read_text(encoding="utf-8")
    return text.split("## 4. Test summary")[1].split("\n## 5.")[0]


def log_failures(repo: Path, names: list[str]) -> None:
    rows = []
    for n in names:
        f = f"tests/{n}.py"
        rows.append({"file": f, "line": 3, "context": f"{f}::test_{n}: assert 1 == 2", "kind": "test-failure", "agent": "run_tests", "resolution": "open"})
        rows.append({"file": f, "line": 3, "context": "fixed: passed on a later run", "kind": "test-failure", "resolution": "fixed"})
    (repo / ".superlite" / "incidents.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def test_tests_log_is_shown(repo):
    (repo / "log.txt").write_text("".join(f"line {i}\n" for i in range(1, 61)), encoding="utf-8")
    s = section4(repo, "--tests", str(repo / "log.txt"))
    assert "cannot check it" in s and "line 60" in s and "line 1\n" not in s


def test_tests_json_summary_unchanged(repo):
    (repo / "sum.json").write_text(json.dumps({"passed": 5, "failed": 0, "skipped": 0, "files": {}}), encoding="utf-8")
    s = section4(repo, "--tests", str(repo / "sum.json"))
    assert "passed" in s and "cannot check it" not in s


def test_seen_failing_listed(repo):
    log_failures(repo, ["a"])
    assert "seen failing, then fixed: 1 test(s): tests/a.py::test_a" in section4(repo)


def test_seen_failing_caps_at_ten(repo):
    log_failures(repo, [f"t{i:02d}" for i in range(12)])
    s = section4(repo)
    assert "12 test(s)" in s and "+2 more" in s and "test_t09" in s and "test_t10" not in s


def test_seen_failing_bare_name_gets_file_prefix(repo):
    rows = [{"file": "tests/t.py", "line": 3, "context": "test_a: assert 1 == 2", "kind": "test-failure", "agent": "run_tests", "resolution": "open"},
            {"file": "tests/t.py", "line": 3, "context": "fixed: passed on a later run", "kind": "test-failure", "resolution": "fixed"}]
    (repo / ".superlite" / "incidents.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    assert "tests/t.py::test_a" in section4(repo)


def test_open_failure_not_listed(repo):
    row = {"file": "tests/a.py", "line": 3, "context": "tests/a.py::test_a: boom", "kind": "test-failure", "agent": "run_tests", "resolution": "open"}
    (repo / ".superlite" / "incidents.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    assert "seen failing" not in section4(repo)
