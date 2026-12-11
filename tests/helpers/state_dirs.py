"""Shared helpers: state folder resolution and its repositories."""

import os
from pathlib import Path
import subprocess
import sys
import pytest

from helpers import SCRIPTS
from helpers import ENTRY  # noqa: E402 | runs one packaged tool: [python, ENTRY, <tool>]


from superlite.core import state


# --- from test_session_state.py -------------------------------------------------------------------------------

ORCH = "orchestrator"

A, B = "aaaa-1111", "bbbb-2222"


@pytest.fixture
def repo(tmp_path):
    """A main checkout with two linked worktrees (`.git` is a file there, as git writes it)."""
    main = tmp_path / "main"
    (main / ".git").mkdir(parents=True)
    trees = {}
    for name in ("wa", "wb"):
        w = main / ".claude" / "worktrees" / name
        (w / "docs" / "superpowers" / "plans").mkdir(parents=True)
        (w / ".git").write_text(f"gitdir: {main}/.git/worktrees/{name}\n")
        trees[name] = w
    return main, trees["wa"], trees["wb"]


def sl(cwd, sid, *args):
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    if sid:
        env["CLAUDE_CODE_SESSION_ID"] = sid
    return subprocess.run([sys.executable, str(ENTRY), ORCH, *map(str, args)], capture_output=True, text=True,
                          cwd=cwd, env=env, timeout=60)


# --- from test_state_plugin_folder_1116.py --------------------------------------------------------------------

STATE_PLUGIN_FOLDER_A = "a1"


@pytest.fixture
def plug(tmp_path, monkeypatch):
    plugin = tmp_path / "plugin"
    (plugin / ".git").mkdir(parents=True)
    skills = plugin / "skills"
    scripts = skills / "subagent-driven-development" / "scripts"
    scripts.mkdir(parents=True)
    proj = tmp_path / "proj"
    (proj / ".git").mkdir(parents=True)
    monkeypatch.setattr(state, "PLUGIN_SKILLS", skills)
    for v in ("SUPERLITE_STATE_DIR", "CLAUDE_PROJECT_DIR", "SUPERLITE_PROJECT_DIR"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("SUPERLITE_SESSION_ID", STATE_PLUGIN_FOLDER_A)
    monkeypatch.chdir(scripts)
    monkeypatch.setenv("PWD", str(scripts))
    return tmp_path, plugin, scripts, proj
