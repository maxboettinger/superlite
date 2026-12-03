import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SD = ROOT / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SD))
import corrections  # noqa: E402


def NEXT(b):
    return (f"; not committed: {b} is the default branch of a checkout with a remote; next: commit "
            "docs/superlite/corrections.md on a branch and open a pull request")


def genv():
    return {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}


def git(root, *a):
    return subprocess.run(["git", "-C", str(root), *a], capture_output=True, text=True, env=genv())


def ok(root, *a):
    p = git(root, *a)
    assert p.returncode == 0, p.stderr
    return p.stdout


def work(tmp_path, branch="main"):
    r = tmp_path / "work"
    r.mkdir()
    ok(r, "init", "-q", "-b", branch)
    ok(r, "config", "user.email", "t@t.example")
    ok(r, "config", "user.name", "t")
    ok(r, "config", "commit.gpgsign", "false")
    (r / "other.txt").write_text("a\n")
    ok(r, "add", "other.txt")
    ok(r, "commit", "-q", "-m", "init")
    return r


def clone(tmp_path, branch="main"):
    bare = tmp_path / "origin.git"
    ok(tmp_path, "init", "-q", "--bare", "-b", branch, str(bare))
    r = work(tmp_path, branch)
    ok(r, "remote", "add", "origin", str(bare))
    ok(r, "push", "-q", "-u", "origin", branch)
    ok(r, "remote", "set-head", "origin", branch)
    return r


def head(r, ref="HEAD"):
    return ok(r, "rev-parse", ref).strip()


def subject(r):
    return ok(r, "log", "-1", "--format=%s").strip()


def status(r):
    return ok(r, "status", "--porcelain", "-uall").rstrip("\n")


def test_add_on_the_default_branch_commits_nothing(tmp_path):
    r = clone(tmp_path)
    before = head(r)
    code, msg = corrections.add(r, "Use uv")
    assert code == 0 and msg.startswith("corrections: added (1 line, ") and msg.endswith(NEXT("main"))
    assert head(r) == before and corrections.lines(r) == ["Use uv"]
    assert status(r) == "?? docs/superlite/corrections.md"
    assert ok(r, "diff", "--cached", "--name-only") == ""


def test_rm_on_the_default_branch_commits_nothing(tmp_path):
    r = clone(tmp_path)
    ok(r, "checkout", "-q", "-b", "feat")
    corrections.add(r, "first")
    corrections.add(r, "second")
    ok(r, "checkout", "-q", "main")
    ok(r, "merge", "-q", "--ff-only", "feat")
    before = head(r)
    code, msg = corrections.remove(r, 1)
    assert code == 0 and msg.startswith("corrections: removed line 1 (1 left, ") and msg.endswith(NEXT("main"))
    assert head(r) == before and corrections.lines(r) == ["second"]
    assert status(r) == " M docs/superlite/corrections.md"
    assert ok(r, "diff", "--cached", "--name-only") == ""


def test_second_add_on_the_default_branch_keeps_both_lines(tmp_path):
    r = clone(tmp_path)
    before = head(r)
    msgs = [corrections.add(r, t)[1] for t in ("first", "second")]
    assert head(r) == before and corrections.lines(r) == ["first", "second"]
    assert all(m.endswith(NEXT("main")) for m in msgs)


def test_feature_branch_still_commits(tmp_path):
    r = clone(tmp_path)
    main = head(r, "main")
    ok(r, "checkout", "-q", "-b", "feat", "origin/main")
    assert "not committed" not in corrections.add(r, "Use uv")[1]
    assert subject(r) == "corrections: Use uv" and status(r) == ""
    assert "not committed" not in corrections.remove(r, 1)[1]
    assert subject(r) == "corrections: remove Use uv" and status(r) == ""
    assert head(r, "main") == main


def test_without_a_remote_the_default_branch_still_commits(tmp_path):
    r = clone(tmp_path)
    ok(r, "remote", "remove", "origin")
    assert "not committed" not in corrections.add(r, "Use uv")[1]
    assert subject(r) == "corrections: Use uv"


def test_origin_head_names_the_default_branch(tmp_path):
    r = clone(tmp_path, "trunk")
    before = head(r)
    assert corrections.add(r, "Use uv")[1].endswith(NEXT("trunk"))
    assert head(r) == before
    ok(r, "checkout", "-q", "-b", "main")
    assert "not committed" not in corrections.add(r, "Never pip")[1]
    assert subject(r) == "corrections: Never pip"


def test_without_origin_head_main_counts(tmp_path):
    r = work(tmp_path)
    ok(r, "remote", "add", "origin", str(tmp_path / "never-fetched.git"))
    before = head(r)
    assert corrections.add(r, "Use uv")[1].endswith(NEXT("main"))
    assert head(r) == before


def test_detached_head_still_commits(tmp_path):
    r = clone(tmp_path)
    main = head(r, "main")
    ok(r, "checkout", "-q", "--detach")
    assert "not committed" not in corrections.add(r, "Use uv")[1]
    assert subject(r) == "corrections: Use uv" and head(r, "main") == main


def test_linked_worktree_on_a_branch_still_commits(tmp_path):
    r = clone(tmp_path)
    main = head(r)
    wt = tmp_path / "wt"
    ok(r, "worktree", "add", "-q", "-b", "feat", str(wt))
    corrections.add(wt, "Use uv")
    assert subject(wt) == "corrections: Use uv" and head(r) == main


def test_git_dir_in_the_environment_is_ignored(tmp_path, monkeypatch):
    r = clone(tmp_path)
    other = tmp_path / "elsewhere"
    other.mkdir()
    ok(other, "init", "-q")
    before = head(r)
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    assert corrections.add(r, "Use uv")[1].endswith(NEXT("main"))
    assert head(r) == before


def test_default_branch_names_the_branch(tmp_path):
    r = clone(tmp_path)
    assert corrections._default_branch(r) == "main"
    ok(r, "checkout", "-q", "-b", "feat")
    assert corrections._default_branch(r) is None
    ok(r, "checkout", "-q", "--detach")
    assert corrections._default_branch(r) is None
    plain = tmp_path / "plain"
    plain.mkdir()
    assert corrections._default_branch(plain) is None


def test_cli_says_what_to_do(tmp_path):
    r = clone(tmp_path)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    p = subprocess.run([sys.executable, str(SD / "corrections.py"), "add", "Use uv", "--root", str(r)],
                       capture_output=True, text=True, cwd=cwd, env=genv())
    assert p.returncode == 0 and p.stdout.strip().endswith(NEXT("main")) and p.stderr == ""


def test_docs_1468():
    text = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")
    rows = [ln for ln in text.split("\n") if ln.startswith("| `corrections` default branch (#1468) | ")]
    assert len(rows) == 1 and "uncommitted" in rows[0] and "pull request" in rows[0]


def test_a_tag_named_like_the_default_branch_changes_nothing(tmp_path):
    r = clone(tmp_path)
    ok(r, "tag", "main")
    before = head(r, "refs/heads/main")
    assert corrections.add(r, "Use uv")[1].endswith(NEXT("main"))
    assert head(r, "refs/heads/main") == before


def test_a_local_branch_named_like_the_remote_ref_changes_nothing(tmp_path):
    r = clone(tmp_path)
    ok(r, "branch", "origin/main")
    before = head(r)
    assert corrections.add(r, "Use uv")[1].endswith(NEXT("main"))
    assert head(r) == before
