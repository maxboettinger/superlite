"""#1588: the stamp line names a docs-only archive commit and its parent's green stamp."""
from __future__ import annotations

import subprocess
import sys

import pytest

from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import finish  # noqa: E402


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(name, raising=False)
    top = tmp_path / "top"
    top.mkdir()
    git(top, "init", "-q")
    for key, value in (("user.name", "t"), ("user.email", "t@example.invalid"), ("commit.gpgsign", "false")):
        git(top, "config", key, value)
    return top


def commit(top, *names):
    for name in names:
        p = top / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(name + "\n", encoding="utf-8")
    git(top, "add", "-A")
    git(top, "commit", "-q", "-m", "c")
    return git(top, "rev-parse", "HEAD")


def old(root, sha):
    return (f"stamp: the archive commit {sha[:10]} is newer than every full run; maxapp ship needs a stamp for HEAD's "
            f"exact tree: run maxapp test in {root} now and commit nothing after it (#1175)")


def docs(root, sha, parent):
    return (f"stamp: the archive commit {sha[:10]} changed only docs (*.md or docs/; ci_docs_only is on): maxapp ship "
            f"may take the maxapp test stamp of its parent {parent[:10]} for HEAD and checks that stamp itself; run "
            f"maxapp test in {root} only when maxapp ship reports a missing stamp, and commit nothing after it (#1175, #1588)")


@pytest.fixture(autouse=True)
def tool(monkeypatch):
    import ship_tool
    monkeypatch.setattr(ship_tool, "name", lambda: "maxapp")


def test_docs_only_archive_names_parent_stamp(repo):
    (repo / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    a = commit(repo, "Sources/a.swift")
    b = commit(repo, "docs/plans/p.md", "docs/plans/p.build-report.json")
    assert finish.stamp_line(repo, b) == docs(repo, b, a)


def test_markdown_outside_docs_counts(repo):
    (repo / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    a = commit(repo, "Sources/a.swift")
    b = commit(repo, "plans/p.md")
    assert finish.stamp_line(repo, b) == docs(repo, b, a)


def test_json_outside_docs_keeps_old_line(repo):
    (repo / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    commit(repo, "Sources/a.swift")
    b = commit(repo, "plans/p.md", "plans/p.build-report.json")
    assert finish.stamp_line(repo, b) == old(repo, b)


def test_ci_docs_only_no_keeps_old_line(repo):
    (repo / ".maxapp").write_text("test_paths=Sources\nci_docs_only=no\n", encoding="utf-8")
    commit(repo, "Sources/a.swift")
    b = commit(repo, "docs/p.md")
    assert finish.stamp_line(repo, b) == old(repo, b)


def test_quoted_no_keeps_rule_on(repo):
    (repo / ".maxapp").write_text('test_paths=Sources\nci_docs_only="no"\n', encoding="utf-8")
    a = commit(repo, "Sources/a.swift")
    b = commit(repo, "docs/p.md")
    assert finish.stamp_line(repo, b) == docs(repo, b, a)


@pytest.mark.parametrize("first,second,expect_docs", [("no", "yes", False), ("yes", "no", True)])
def test_first_key_wins(repo, first, second, expect_docs):
    (repo / ".maxapp").write_text(f"test_paths=Sources\nci_docs_only={first}\nci_docs_only={second}\n", encoding="utf-8")
    a = commit(repo, "Sources/a.swift")
    b = commit(repo, "docs/p.md")
    assert finish.stamp_line(repo, b) == (docs(repo, b, a) if expect_docs else old(repo, b))


def test_toplevel_marker_governs_nested_root(repo):
    app = repo / "app"
    app.mkdir()
    (repo / ".maxapp").write_text("ci_docs_only=no\n", encoding="utf-8")
    (app / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    commit(repo, "app/Sources/a.swift")
    b = commit(repo, "app/docs/x.md")
    assert finish.stamp_line(app, b) == old(app, b)
    (repo / ".maxapp").write_text("x=1\n", encoding="utf-8")
    (app / ".maxapp").write_text("test_paths=Sources\nci_docs_only=no\n", encoding="utf-8")
    a = commit(repo, "app/Sources/b.swift")
    c = commit(repo, "app/docs/y.md")
    assert finish.stamp_line(app, c) == docs(app, c, a)


def test_non_utf8_markdown_name(repo):
    (repo / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    a = commit(repo, "Sources/a.swift")
    blob = subprocess.run(["git", "-C", str(repo), "hash-object", "-w", "--stdin"],
                          input=b"x\n", capture_output=True, check=True).stdout.strip()
    subprocess.run(["git", "-C", str(repo), "update-index", "-z", "--index-info"],
                   input=b"100644 " + blob + b"\tbad\xff.md\0", capture_output=True, check=True)
    git(repo, "commit", "-q", "-m", "c")
    b = git(repo, "rev-parse", "HEAD")
    assert finish.stamp_line(repo, b) == docs(repo, b, a)


def test_empty_commit_keeps_old_line(repo):
    (repo / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    commit(repo, "Sources/a.swift")
    git(repo, "commit", "-q", "--allow-empty", "-m", "e")
    b = git(repo, "rev-parse", "HEAD")
    assert finish.stamp_line(repo, b) == old(repo, b)


def test_unknown_sha_keeps_old_line(repo):
    (repo / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    commit(repo, "Sources/a.swift")
    assert finish.stamp_line(repo, "abc1234") == old(repo, "abc1234")


def test_nested_root_uses_toplevel_names(repo):
    app = repo / "app"
    commit(repo, "app/Sources/a.swift")
    (app / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "m")
    a = git(repo, "rev-parse", "HEAD")
    b = commit(repo, "app/docs/x.md")
    assert finish.stamp_line(app, b) == docs(app, b, a)
    c = commit(repo, "app/docs/x.json")
    assert finish.stamp_line(app, c) == old(app, c)
