"""backlog reads issues from origin's repository, not gh's default (#1306)."""
import os
import subprocess

import pytest

from test_backlog_cli import ISSUES, bk, cli, bl  # noqa: F401  bk is the CLI fixture
from test_backlog_plan_pin_433 import rest
from superlite.backlog import base as _backlog_base  # noqa: E402


def git(root, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, env=env)


def repo_with(tmp_path, origin=None, upstream=None):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    if origin:
        git(root, "remote", "add", "origin", origin)
    if upstream:
        git(root, "remote", "add", "upstream", upstream)
    return root


@pytest.mark.parametrize("url,slug", [
    ("git@github.com:me/fork.git", "me/fork"),
    ("https://github.com/me/fork", "me/fork"),
    ("ssh://git@github.com/me/fork.git", "me/fork"),
    ("https://tok@github.com/me/fork.git/", "me/fork"),
    ("/srv/git/fork.git", None),
    ("file:///srv/fork.git", None),
    ("https://gitlab.com/me/fork.git", None),
])
def test_origin_slug_forms(tmp_path, url, slug):
    assert bl.origin_slug(repo_with(tmp_path, url)) == slug


def test_origin_slug_no_origin(tmp_path):
    assert bl.origin_slug(repo_with(tmp_path)) is None


@pytest.mark.parametrize("url", ["https://github.com/me/../x", "git@github.com:me/fo;rk.git", "git@github.com:./x.git"])
def test_origin_slug_rejects_odd_names(tmp_path, url):
    assert bl.origin_slug(repo_with(tmp_path, url)) is None


@pytest.mark.parametrize("url", ["ssh://git@github.com:22/me/fork.git", "https://github.com:443/me/fork"])
def test_origin_slug_drops_a_url_port(tmp_path, url):
    assert bl.origin_slug(repo_with(tmp_path, url)) == "me/fork"


def test_origin_slug_relative_path_is_no_remote_host(tmp_path):
    assert bl.origin_slug(repo_with(tmp_path, "github.com/me/fork")) is None


def test_origin_slug_undecodable_url_is_none(tmp_path):
    root = repo_with(tmp_path)
    cfg = root / ".git" / "config"
    cfg.write_bytes(cfg.read_bytes() + b'[remote "origin"]\n\turl = git@github.com:me/f\xff.git\n')
    assert bl.origin_slug(root) is None


def fork_gh(bk, monkeypatch, read=None):
    def gh(args):
        bk.gh.append(args)
        if args[:2] == ["repo", "view"]:
            return {"nameWithOwner": "me/fork", "visibility": bk.vis}
        if args[0] == "api" and args[1].startswith("repos/me/fork/issues/"):
            n = int(args[1].rsplit("/", 1)[1])
            if n in (read or {}):
                return read[n]
            raise RuntimeError(f"gh api {args[1]} failed: gh: Not Found (HTTP 404)")
        return ISSUES
    monkeypatch.setattr(_backlog_base, "_gh", gh)


def test_plan_views_origin_repo(bk, capsys, monkeypatch, tmp_path):
    root = repo_with(tmp_path, "git@github.com:me/fork.git", "git@github.com:up/base.git")
    monkeypatch.setattr(_backlog_base, "_root", lambda: root)
    (root / ".superlite").mkdir()
    bk.sd = root / ".superlite"
    bk.root = root
    fork_gh(bk, monkeypatch)
    cli(capsys, "plan")
    assert bk.gh[0][:3] == ["repo", "view", "me/fork"] and bk.gh[0][3] == "--json"
    assert ["api", "--paginate", "repos/me/fork/issues?state=open&per_page=100"] == bk.gh[1][:3]
    assert ["api", "repos/me/fork/issues/4", "--jq", bl.ISSUE_JQ] in bk.gh  # the plain plan's probe reads origin too


def test_plan_pin_reads_by_number_on_origin(bk, capsys, monkeypatch, tmp_path):
    root = repo_with(tmp_path, "git@github.com:me/fork.git", "git@github.com:up/base.git")
    monkeypatch.setattr(_backlog_base, "_root", lambda: root)
    (root / ".superlite").mkdir()
    bk.sd = root / ".superlite"
    bk.root = root
    fork_gh(bk, monkeypatch, {9: rest(9, "Nine")})
    cli(capsys, "plan", "--issues", "9")
    assert ["api", "repos/me/fork/issues/9", "--jq", bl.ISSUE_JQ] in bk.gh


def test_plan_without_origin_keeps_default(bk, capsys):
    cli(capsys, "plan")
    assert bk.gh[0][:4] == ["repo", "view", "--json", "nameWithOwner,visibility,defaultBranchRef"]
    assert bk.gh[1][2] == "repos/o/r/issues?state=open&per_page=100"


def test_probe_uses_repo(monkeypatch):
    seen = []

    def gh(args):
        seen.append(args[1])
        raise RuntimeError("gh api failed: HTTP 404")
    monkeypatch.setattr(_backlog_base, "_gh", gh)
    bl.probe_new(3, 2, "me/fork")
    assert seen == ["repos/me/fork/issues/4"]
    seen.clear()
    monkeypatch.setattr(_backlog_base, "_gh", lambda args: seen.append(args[1]) or {"number": int(args[1].rsplit("/", 1)[1]), "title": "t", "state": "closed"})
    bl.probe_new(3, 2, "me/fork")
    assert seen == ["repos/me/fork/issues/4", "repos/me/fork/issues/5"]
