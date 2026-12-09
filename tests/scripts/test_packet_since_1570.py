"""packet --since: a second pass gets the delta since the reviewed head (#1570)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent.parent / "skills" / "subagent-driven-development" / "scripts" / "pt_review.py"
SPEC = "# Spec\n\nDoubles z.\n\n## Review Focus\n\n- a: numeric\n"


def git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commit(repo: Path, body: str, msg: str) -> str:
    (repo / "a.py").write_text(body, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", msg)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.name", "T")
    git(tmp_path, "config", "user.email", "t@example.com")
    git(tmp_path, "config", "commit.gpgsign", "false")
    (tmp_path / ".gitignore").write_text("out.md\nspec.md\nreview-since.diff\n.superlite/\n", encoding="utf-8")
    (tmp_path / "spec.md").write_text(SPEC, encoding="utf-8")
    (tmp_path / ".superlite").mkdir()
    commit(tmp_path, "x = 1\n", "A")
    return tmp_path


def run(repo: Path, *extra: str) -> subprocess.CompletedProcess:
    base = git(repo, "rev-list", "--max-parents=0", "HEAD")
    return subprocess.run([sys.executable, str(SCRIPT), "packet", "--inline", "--spec", str(repo / "spec.md"), "--root", str(repo),
                           "--out", str(repo / "out.md"), "--wait-timeout", "1", "--base", base, *extra],
                          capture_output=True, text=True, timeout=60)


def packet(repo: Path, *extra: str) -> str:
    r = run(repo, *extra)
    assert r.returncode == 0, r.stderr
    return (repo / "out.md").read_text(encoding="utf-8")


def section(text: str, title: str) -> str:
    i = text.index(title)
    j = text.find("\n## ", i + len(title))
    return text[i: j if j != -1 else len(text)]


def two_commits(repo: Path) -> str:
    b = commit(repo, "x = 1\nSECOND_CHANGE = 2\n", "B")
    (repo / "a.py").write_text("x = 1\nSECOND_CHANGE = 2\nTHIRD_CHANGE = 3\n", encoding="utf-8")
    return b


def test_since_adds_section_0e(repo):
    b = two_commits(repo)
    s = section(packet(repo, "--since", b), f"## 0e. Changes since the reviewed head {b[:12]}")
    assert "+THIRD_CHANGE = 3" in s and "SECOND_CHANGE" not in s.replace(" SECOND_CHANGE = 2", "")
    assert "a.py" in s


def test_since_writes_the_whole_delta(repo):
    b = two_commits(repo)
    packet(repo, "--since", b)
    assert "+THIRD_CHANGE = 3" in (repo / "review-since.diff").read_text(encoding="utf-8")
    packet(repo)
    assert not (repo / "review-since.diff").exists()


def test_since_caps_section_0e(repo):
    b = commit(repo, "x = 1\ny = 2\n", "B")
    (repo / "a.py").write_text("".join(f"line_{i:05d} = {i}\n" for i in range(2000)), encoding="utf-8")
    text = packet(repo, "--since", b)
    s = section(text, "## 0e. ")
    assert len(s) < 9000
    assert "(truncated: since delta cut at 8000 of" in s and "review-since.diff" in s
    assert len((repo / "review-since.diff").read_text(encoding="utf-8")) > 8000


def test_since_not_a_commit(repo):
    r = run(repo, "--since", "nope")
    assert r.returncode == 2 and "--since nope" in r.stderr


def test_since_fills_0b_from_the_findings_ledger(repo):
    b = two_commits(repo)
    row = {"id": "F1", "round": 1, "fp": "abc", "file": "a.py", "line": 1, "problem": "bad", "tier": 1, "state": "open"}
    (repo / ".superlite" / "findings.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    text = packet(repo, "--since", b)
    assert "## Round 1" in text.split("## 0b.")[1].split("## 0e.")[0]


def test_since_without_findings_says_so(repo):
    b = two_commits(repo)
    text = packet(repo, "--since", b)
    assert "No earlier findings given" in text.split("## ")[0]
    assert "Second pass: section 0e holds the changes since the reviewed head" in text.split("## ")[0]


def test_since_files_are_not_new_untracked_files(repo):
    """review-since.diff and the tests shard next to --out never list as new files, without a gitignore line (F-T1-4)."""
    (repo / ".gitignore").write_text("out.md\nspec.md\n.superlite/\n", encoding="utf-8")
    git(repo, "commit", "-qa", "--amend", "--no-edit")  # the base commit itself drops the ignore line
    b = two_commits(repo)
    packet(repo, "--since", b)
    assert (repo / "review-since.diff").exists()
    text = packet(repo, "--since", b)
    assert "review-since.diff" not in text
    assert "out-tests.md" not in text


def test_since_section_fences_the_delta(repo):
    """A fenced markdown hunk in the delta cannot close or break section 0e's fence (F-T1-5)."""
    b = commit(repo, "x = 1\ny = 2\n", "B")
    (repo / "a.py").write_text("x = 1\n```\n# Heading in a hunk\n````\n", encoding="utf-8")
    s = section(packet(repo, "--since", b), "## 0e. ")
    lines = s.splitlines()
    fences = [ln for ln in lines if ln.startswith("`")]
    assert len(fences) == 2 and fences[0] == fences[1] and len(fences[0]) >= 5
    assert lines.index(fences[0]) < lines.index("+# Heading in a hunk")
