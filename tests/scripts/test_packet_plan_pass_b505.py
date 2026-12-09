"""Packet fixes from the B505 plan pass: seen_failing rows, the --since range, its cap, the fast path and the reviewed head (#1570, #1621)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

SD = Path(__file__).resolve().parent.parent.parent / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SD))
import pt_review  # noqa: E402

SPEC = "# Spec\n\nDoubles z.\n\n## Review Focus\n\n- a: numeric\n"
PLAN = "# p\n\n### T1 thing · Complexity 1\n**Owns:** a.py\n\n## Review Focus\n- none\n"


def git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commit(repo: Path, files: dict[str, str], msg: str) -> str:
    for name, body in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(body, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", msg)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.name", "T")
    git(tmp_path, "config", "user.email", "t@example.com")
    git(tmp_path, "config", "commit.gpgsign", "false")
    (tmp_path / ".gitignore").write_text("out.md\nspec.md\nplan.md\nlog.txt\nreview-since.diff\n.superlite/\n", encoding="utf-8")
    (tmp_path / "spec.md").write_text(SPEC, encoding="utf-8")
    (tmp_path / "plan.md").write_text(PLAN, encoding="utf-8")
    (tmp_path / ".superlite").mkdir()
    commit(tmp_path, {"a.py": "x = 1\n"}, "A")
    return tmp_path


def run(repo: Path, mode: str, *extra: str) -> subprocess.CompletedProcess:
    base = git(repo, "rev-list", "--max-parents=0", "HEAD")
    head = ["--inline", "--spec", str(repo / "spec.md")] if mode == "inline" else ["--plan", str(repo / "plan.md")]
    r = subprocess.run([sys.executable, str(SD / "pt_review.py"), "packet", *head, "--root", str(repo), "--out", str(repo / "out.md"),
                        "--wait-timeout", "1", "--base", base, *extra], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    return r


def packet(repo: Path, mode: str, *extra: str) -> str:
    run(repo, mode, *extra)
    return (repo / "out.md").read_text(encoding="utf-8")


def section(text: str, title: str) -> str:
    i = text.index(title)
    j = text.find("\n## ", i + len(title))
    return text[i: j if j != -1 else len(text)]


def test_seen_failing_reads_run_tests_rows():
    rows = [{"file": "tests/t.py", "line": 3, "context": "tests/t.py::test_a: assert 1 == 2", "kind": "test-failure", "agent": "run_tests", "resolution": "open"},
            {"file": "tests/t.py", "line": 3, "context": "fixed: passed on a later run", "kind": "test-failure", "agent": "run_tests", "resolution": "fixed"}]
    assert pt_review.seen_failing(rows) == ["tests/t.py::test_a"]


def test_since_shows_edits_after_a_checkpoint(repo):
    b = commit(repo, {"a.py": "x = 1\nSECOND = 2\n"}, "B")
    c = commit(repo, {"a.py": "x = 1\nSECOND = 2\nTHIRD = 3\n"}, "C")
    (repo / ".superlite" / "checkpoints.json").write_text(json.dumps({"head": b, "entries": [{"sha": c}]}), encoding="utf-8")
    (repo / "a.py").write_text("x = 1\nSECOND = 2\nTHIRD = 3\nUNCOMMITTED_EDIT = 4\n", encoding="utf-8")
    text = packet(repo, "inline", "--since", b)
    assert "+UNCOMMITTED_EDIT = 4" in section(text, "## 0e. ")
    assert "+UNCOMMITTED_EDIT = 4" in (repo / "review-since.diff").read_text(encoding="utf-8")


def test_since_section_caps_the_stat_too(repo):
    base = git(repo, "rev-parse", "HEAD")
    names = [f"dir/file_{i:04d}_with_a_long_padding_name.txt" for i in range(300)]
    commit(repo, {n: "y\n" for n in names}, "B")
    text = packet(repo, "inline", "--since", base)
    s = section(text, "## 0e. ")
    assert len(s) < 9000
    assert "## 4. Test summary" in text.split("## 0e. ")[1]
    diff = (repo / "review-since.diff").read_text(encoding="utf-8")
    assert all(n in diff for n in names)


def test_text_log_withdraws_the_fast_path(repo):
    (repo / "log.txt").write_text("1 passed\n", encoding="utf-8")
    text = packet(repo, "plan", "--tests", str(repo / "log.txt"))
    assert text.splitlines()[0] == "# Review packet: REVIEW REQUIRED"
    assert "a --tests log the packet cannot check" in text.split("\n## ")[0]


def test_since_withdraws_the_fast_path(repo):
    text = packet(repo, "plan", "--since", git(repo, "rev-parse", "HEAD"))
    assert text.splitlines()[0] == "# Review packet: REVIEW REQUIRED"
    assert "a second pass (--since)" in text.split("\n## ")[0]


def test_packet_prints_the_reviewed_head(repo):
    head = git(repo, "rev-parse", "HEAD")
    out = run(repo, "plan").stdout
    assert f"reviewed head: {head}\n" in out
    assert "uncommitted changes" not in out
    (repo / "a.py").write_text("x = 2\n", encoding="utf-8")
    out = run(repo, "plan").stdout
    assert f"reviewed head: {head} (the tree has uncommitted changes, which a later --since <sha> shows again)" in out
