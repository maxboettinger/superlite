# tests/scripts/test_golden_seal_base_patch_1681.py
import os
import subprocess
import sys

import pytest
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
from tools.golden import golden_seal as gs  # noqa: E402

ENV = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}


def git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, env=ENV, capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR",
              "GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(k, raising=False)
    yield
    gs.drop_gh()


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "src"
    r.mkdir()
    git(r, "init", "-q", "-b", "trunk")
    git(r, "config", "user.email", "a@b.c")
    git(r, "config", "user.name", "t")
    (r / "a.txt").write_text("1")
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "base")
    base = git(r, "rev-parse", "HEAD")
    (r / "a.txt").write_text("2")
    git(r, "commit", "-qam", "later")
    return r, base


def case_for(base, **extra):
    return {"id": "small", "topic": "golden-small", "base": base,
            "issues": [{"number": 866, "title": "t", "body": "b"}], **extra}


@pytest.fixture
def bp(repo, tmp_path):
    r, base = repo
    s = tmp_path / "scratch"
    git(tmp_path, "clone", "-q", str(r), str(s))
    git(s, "checkout", "-q", base)
    (s / "a.txt").write_text("9")
    return git(s, "diff") + "\n"


def test_seal_applies_and_commits_base_patch(repo, bp, tmp_path):
    r, base = repo
    case = case_for(base, base_patch=bp)
    c = gs.seal(case, r, tmp_path / "w")
    assert git(c, "rev-parse", "HEAD^") == base
    assert (c / "a.txt").read_text() == "9"
    assert git(c, "log", "-1", "--format=%s") == "golden base patch"
    subprocess.run(["git", "diff", "--quiet", "HEAD"], cwd=c, env=ENV, check=True)
    assert git(c, "for-each-ref", "--format=%(refname)") == "refs/heads/main"
    assert gs.sealed_base(c, case) == git(c, "rev-parse", "HEAD")


def test_seal_without_base_patch_keeps_base(repo, tmp_path):
    r, base = repo
    case = case_for(base)
    c = gs.seal(case, r, tmp_path / "w")
    assert git(c, "rev-parse", "HEAD") == base
    assert gs.sealed_base(c, case) == base


def test_patch_against_sealed_base_leaves_base_patch_out(repo, bp, tmp_path):
    r, base = repo
    case = case_for(base, base_patch=bp)
    c = gs.seal(case, r, tmp_path / "w")
    (c / "b.txt").write_text("x")
    out = gs.patch(c, gs.sealed_base(c, case))
    assert "b.txt" in out and "a.txt" not in out
    assert "a.txt" in gs.patch(c, base)


def test_seal_refuses_a_base_patch_that_does_not_apply(repo, tmp_path):
    r, base = repo
    bad = ("diff --git a/missing.txt b/missing.txt\n--- a/missing.txt\n+++ b/missing.txt\n"
           "@@ -1 +1 @@\n-1\n+2\n")
    with pytest.raises(RuntimeError, match="^git apply"):
        gs.seal(case_for(base, base_patch=bad), r, tmp_path / "w")
    assert not (tmp_path / "w" / "small").exists()


def test_sealed_base_falls_back_on_a_bad_file(repo, tmp_path):
    r, base = repo
    case = case_for(base)
    c = gs.seal(case, r, tmp_path / "w")
    f = c / ".superlite" / "golden" / "base"
    f.write_text("junk\n")
    assert gs.sealed_base(c, case) == base
    f.unlink()
    assert gs.sealed_base(c, case) == base


def test_seal_ignores_global_hooks_and_signing(repo, bp, tmp_path, monkeypatch):
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    marker = tmp_path / "marker"
    for h in ("pre-commit", "commit-msg"):
        f = hooks / h
        f.write_text(f"#!/bin/sh\ntouch {marker}\nexit 1\n")
        f.chmod(0o755)
    cfg = tmp_path / "gitconfig"
    cfg.write_text(f"[commit]\n\tgpgsign = true\n[user]\n\tsigningkey = none\n[core]\n\thooksPath = {hooks}\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(cfg))
    r, base = repo
    c = gs.seal(case_for(base, base_patch=bp), r, tmp_path / "w")
    assert not marker.exists()
    assert git(c, "log", "-1", "--format=%G?") == "N"
