"""#1479: session-start in a linked worktree adds the main checkout's uncommitted corrections."""
import json
import os
import shutil
import subprocess

from test_fleet_hooks import HOOKS
from helpers import ROOT
from helpers.hooks import run_hook
from hook_cmd import hook_argv

HEAD = "Project corrections (binding, from the user; docs/superlite/corrections.md):"
BASH = shutil.which("bash")


def put(root, *rules):
    p = root / "docs" / "superlite" / "corrections.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("# Corrections\n\n" + "".join(f"- {r}\n" for r in rules), encoding="utf-8")


def git(cwd, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                    "-c", "core.hooksPath=/dev/null", *args], cwd=cwd, env=env, check=True, capture_output=True)


def repos(tmp_path, main_rules=None, wt_rules=None):
    main, wt = tmp_path / "main", tmp_path / "wt"
    main.mkdir()
    git(main, "init", "-q")
    git(main, "commit", "-q", "--allow-empty", "-m", "init")
    git(main, "worktree", "add", "-q", str(wt))
    if main_rules:
        put(main, *main_rules)
    if wt_rules:
        put(wt, *wt_rules)
    return main, wt


def ctx(proj, **env):
    stdin = json.dumps({"session_id": "s1", "source": "startup", "cwd": str(proj)})
    r = run_hook("session-start", stdin, env, proj)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]


def state_line(text):
    return [line for line in text.splitlines() if line.startswith("Project state:")]


def test_worktree_gets_the_main_checkouts_line(tmp_path):
    _, wt = repos(tmp_path, ["Use uv", "German UI"], ["Use uv"])
    t = ctx(wt)
    assert HEAD + "\n- Use uv\n- German UI" in t
    assert t.count("- Use uv") == 1 and t.count("- German UI") == 1


def test_worktree_without_own_file(tmp_path):
    _, wt = repos(tmp_path, ["Use uv"])
    assert HEAD + "\n- Use uv" in ctx(wt)


def test_case_insensitive_duplicate_dropped(tmp_path):
    _, wt = repos(tmp_path, ["use uv"], ["Use uv"])
    t = ctx(wt)
    assert HEAD + "\n- Use uv" in t and "- use uv" not in t


def test_relative_gitdir_file(tmp_path):
    main, wt = tmp_path / "main", tmp_path / "wt2"
    (main / ".git" / "worktrees" / "wt2").mkdir(parents=True)
    wt.mkdir()
    (wt / ".git").write_text("gitdir: ../main/.git/worktrees/wt2\r\n", encoding="utf-8")
    put(main, "Use uv")
    assert HEAD + "\n- Use uv" in ctx(wt)


def test_oversize_main_file_skipped(tmp_path):
    _, wt = repos(tmp_path, ["é" * 1100], ["Use uv"])
    t = ctx(wt, LC_ALL="en_US.UTF-8", LANG="en_US.UTF-8")
    assert HEAD + "\n- Use uv\n\nWhen the user corrects you" in t
    assert "é" not in t


def test_main_checkout_unchanged(tmp_path):
    main, _ = repos(tmp_path, ["Use uv"], ["German UI"])
    t = ctx(main)
    assert HEAD + "\n- Use uv\n\nWhen the user corrects you" in t
    assert "German UI" not in t


def test_no_fork_in_a_worktree(tmp_path):
    _, wt = repos(tmp_path, ["Use uv"])
    normal = ctx(wt)
    stdin = json.dumps({"session_id": "s1", "source": "startup", "cwd": str(wt)})
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") and k != "CLAUDE_ENV_FILE"}
    env.update(CLAUDE_PLUGIN_ROOT=str(ROOT), PATH="")
    r = subprocess.run([BASH, *hook_argv("session-start")], input=stdin, capture_output=True, text=True, env=env, cwd=wt)
    assert r.returncode == 0 and r.stderr == "", r.stderr
    empty = json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
    assert empty == normal and HEAD + "\n- Use uv" in empty


def test_nocasematch_left_off(tmp_path):
    main, wt = repos(tmp_path, None, ["Use uv"])
    without = ctx(wt)
    put(main, "USE UV", "Other")
    t = ctx(wt)
    assert t.count("- Other") == 1 and "- USE UV" not in t
    assert state_line(t) == state_line(without) != []


def test_nocasematch_restored_before_later_matches(tmp_path):
    # the lead id check runs after the corrections block: a leaked nocasematch would accept "w3" as a worker id
    _, wt = repos(tmp_path, ["Other"], ["Use uv"])
    t = ctx(wt, SUPERLITE_FLEET_ROLE="lead", SUPERLITE_FLEET_WORKER="w3")
    assert "- Other" in t
    assert "You are superlite batch lead W?." in t
