"""#1304: session-start exits 0 with its bootstrap JSON when the launch folder was deleted."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
BASH = shutil.which("bash")
HOOK = REPO / "hooks" / "session-start"
DROP = ("SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_AGENT",
        "CLAUDE_ENV_FILE", "SUPERLITE_HOME", "CLAUDE_PID", "CLAUDE_PROJECT_DIR",
        "SUPERLITE_STATE_DIR", "SUPERLITE_NO_AUTOCOMPACT")
PLUGIN_FILES = ("hooks/session-start", "hooks/telemetry.sh", "hooks/superlite-state.sh",
                "skills/using-superlite/SKILL.md", "package.json")
COMPACTED = "The context was compacted automatically"
needs_removable_cwd = pytest.mark.skipif(sys.platform == "win32", reason="Windows keeps a folder in use")


def _env(tmp_path):
    env = {k: v for k, v in os.environ.items() if k not in DROP}
    env.update(CLAUDE_PLUGIN_ROOT=str(REPO), HOME=str(tmp_path))
    return env


def _input(source):
    return json.dumps({"session_id": "s1304", "source": source})


def _plugin_copy(tmp_path):
    """A minimal plugin tree whose own corrections and run state must never reach a session."""
    root = tmp_path / "plugin"
    for rel in PLUGIN_FILES:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / rel, root / rel)
    (root / "docs" / "superlite").mkdir(parents=True)
    (root / "docs" / "superlite" / "corrections.md").write_text("- PLUGIN-RULE\n", encoding="utf-8")
    (root / ".superlite").mkdir()
    (root / ".superlite" / "orchestrator.json").write_text("{}", encoding="utf-8")
    return root


def _run(tmp_path, cwd, source="startup", hook=HOOK):
    return subprocess.run([BASH, str(hook)], input=_input(source), text=True, capture_output=True,
                          cwd=cwd, env=_env(tmp_path), timeout=60)


def _run_gone(tmp_path, source="startup", hook=HOOK, before_exec=""):
    """Start the hook from a folder removed after the cd, so it inherits a removed cwd."""
    d = tmp_path / "gone"
    d.mkdir()
    script = 'cd "$1" && rmdir "$1" && ' + before_exec + 'exec "$0" "$2"'
    r = subprocess.run([BASH, "-c", script, BASH, str(d), str(hook)], input=_input(source), text=True,
                       capture_output=True, env=_env(tmp_path), timeout=60)
    assert not d.exists()
    return r


def _context(r):
    assert r.returncode == 0, r.stderr
    ctx = json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
    assert "superlite" in ctx
    assert "Project state:" in ctx
    return ctx


@needs_removable_cwd
def test_deleted_launch_folder_startup(tmp_path):
    _context(_run_gone(tmp_path))


@needs_removable_cwd
def test_deleted_launch_folder_compact(tmp_path):
    _context(_run_gone(tmp_path, source="compact"))


@needs_removable_cwd
def test_deleted_launch_folder_skips_plugin_corrections(tmp_path):
    hook = _plugin_copy(tmp_path) / "hooks" / "session-start"
    ctx = _context(_run_gone(tmp_path, hook=hook))
    assert "PLUGIN-RULE" not in ctx
    assert "sl corrections add" in ctx


@needs_removable_cwd
def test_deleted_launch_folder_skips_plugin_run_state(tmp_path):
    root = _plugin_copy(tmp_path)
    hook = root / "hooks" / "session-start"
    assert COMPACTED in _context(_run(tmp_path, cwd=root, source="compact", hook=hook))  # the run is detectable
    assert COMPACTED not in _context(_run_gone(tmp_path, source="compact", hook=hook))


@needs_removable_cwd
@pytest.mark.parametrize("source", ["startup", "compact"])
def test_no_old_folder_name_skips_plugin_reads(tmp_path, source):
    """Without PWD and OLDPWD in the environment the shell has no folder name to return to."""
    hook = _plugin_copy(tmp_path) / "hooks" / "session-start"
    ctx = _context(_run_gone(tmp_path, source=source, hook=hook, before_exec="unset PWD OLDPWD && "))
    assert "PLUGIN-RULE" not in ctx
    assert COMPACTED not in ctx


def test_inline_flow_only_folder_startup(tmp_path):
    work = tmp_path / "work"
    (work / ".superlite").mkdir(parents=True)
    (work / ".superlite" / "inline-flow.json").write_text("{}", encoding="utf-8")
    _context(_run(tmp_path, cwd=work))
    assert not (work / ".superlite" / "inline-flow.json").exists()


def test_normal_start_unchanged(tmp_path):
    work = tmp_path / "work"
    (work / "docs" / "superlite").mkdir(parents=True)
    (work / "docs" / "superlite" / "corrections.md").write_text("- KEEP-RULE\n", encoding="utf-8")
    ctx = _context(_run(tmp_path, cwd=work, hook=_plugin_copy(tmp_path) / "hooks" / "session-start"))
    assert "- KEEP-RULE" in ctx
    assert "PLUGIN-RULE" not in ctx
