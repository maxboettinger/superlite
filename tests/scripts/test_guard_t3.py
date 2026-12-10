"""T3 harness profile, guard (D5): a delegated child passes the coordinator guards, the three T3 thread-starting tools wait
for the human's approval, and the harness cache folder (SUPERLITE_HOME/harness) is never written by the model."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from hook_cmd import hook_argv

ROOT = Path(__file__).resolve().parents[2]
GUARD = hook_argv("block-coordinator-edits")
INLINE = hook_argv("inline-worktree-guard")
_GIT_BASH = r"C:\Program Files\Git\bin\bash.exe"
BASH = _GIT_BASH if os.name == "nt" and os.path.exists(_GIT_BASH) else shutil.which("bash")
T3_TOOLS = ("mcp__t3-code__delegate_task", "mcp__t3-code__t3_thread_launch", "mcp__t3-code__create_threads")


@pytest.fixture
def proj(tmp_path):
    p = tmp_path / "proj"
    (p / ".superlite").mkdir(parents=True)
    return p


def active(proj):
    (proj / ".superlite" / "pool.json").write_text("{}")


def human(proj, approved):
    (proj / ".superlite" / "orchestrator.json").write_text(json.dumps({"mode": "human", "approved": approved}))


def home(proj):
    return proj.parent / "home"


def run(hook, proj, tool, tool_input, **env):
    e = {k: v for k, v in os.environ.items()
         if not k.startswith(("SUPERLITE_", "T3CODE_")) and k not in ("CLAUDE_CODE_ENTRYPOINT", "CLAUDE_PROJECT_DIR")}
    e.update({"CLAUDE_PROJECT_DIR": str(proj), "SUPERLITE_HOME": str(home(proj)), **env})
    raw = json.dumps({"tool_name": tool, "tool_input": tool_input, "cwd": str(proj)})
    return subprocess.run([BASH, *hook], input=raw, capture_output=True, text=True, env=e)


def rules(proj):
    f = proj / ".superlite" / "incidents.jsonl"
    return [json.loads(x).get("rule") for x in f.read_text().splitlines()] if f.exists() else []


def test_child_edit_passes_active_run(proj):
    active(proj)
    assert run(GUARD, proj, "Write", {"file_path": "src/a.py"}, SUPERLITE_HARNESS="t3-child").returncode == 0


def test_unknown_edit_blocked_active_run(proj):
    active(proj)
    assert run(GUARD, proj, "Write", {"file_path": "src/a.py"}, SUPERLITE_HARNESS="t3-unknown").returncode == 2


def test_child_cache_file_passes_active_run(proj):
    active(proj)
    (home(proj) / "harness").mkdir(parents=True)
    (home(proj) / "harness" / "mcp_x").write_text("t3-child\n")
    r = run(GUARD, proj, "Write", {"file_path": "src/a.py"}, CLAUDE_CODE_ENTRYPOINT="t3-code", T3CODE_THREAD_ID="mcp:x")
    assert r.returncode == 0


@pytest.mark.parametrize("tool", T3_TOOLS)
def test_t3_tool_blocked_before_approval(proj, tool):
    human(proj, False)
    r = run(GUARD, proj, tool, {})
    assert r.returncode == 2 and "Human orchestrator" in r.stderr
    assert rules(proj) == ["human"]


@pytest.mark.parametrize("tool", T3_TOOLS)
def test_t3_tools_pass_after_approval(proj, tool):
    human(proj, True)
    assert run(GUARD, proj, tool, {}).returncode == 0
    active(proj)
    assert run(GUARD, proj, tool, {}).returncode == 0


def test_other_t3_tool_passes(proj):
    human(proj, False)
    assert run(GUARD, proj, "mcp__t3-code__html_render", {}).returncode == 0


def test_agent_call_still_blocked_before_approval(proj):
    human(proj, False)
    assert run(GUARD, proj, "Agent", {"subagent_type": "general-purpose"}).returncode == 2


def test_write_harness_folder_blocked(proj):
    r = run(GUARD, proj, "Write", {"file_path": str(home(proj) / "harness" / "mcp_x")})
    assert r.returncode == 2 and "thread identity cache" in r.stderr
    assert rules(proj) == ["harness"]


def test_write_harness_dotdot_and_notebook_blocked(proj):
    p = str(home(proj) / "other" / ".." / "harness" / "mcp_x")
    assert run(GUARD, proj, "Edit", {"file_path": p}).returncode == 2
    assert run(GUARD, proj, "NotebookEdit", {"notebook_path": str(home(proj) / "harness" / "n.ipynb")}).returncode == 2


def test_write_harness_through_link_blocked(proj):
    (home(proj) / "harness").mkdir(parents=True)
    link = proj.parent / "lnk"
    link.symlink_to(home(proj) / "harness")
    assert run(GUARD, proj, "Write", {"file_path": str(link / "mcp_x")}).returncode == 2


def test_write_next_to_harness_passes(proj):
    assert run(GUARD, proj, "Write", {"file_path": str(home(proj) / "harness2" / "x")}).returncode == 0


def test_bash_write_harness_blocked(proj):
    r = run(GUARD, proj, "Bash", {"command": f"printf t3 > {home(proj)}/harness/mcp_x"})
    assert r.returncode == 2 and "thread identity cache" in r.stderr
    assert rules(proj) == ["harness"]


def test_bash_rm_harness_blocked(proj):
    assert run(GUARD, proj, "Bash", {"command": f"rm -rf {home(proj)}/harness"}).returncode == 2


def test_bash_write_harness_blocked_active_run(proj):
    active(proj)
    assert run(GUARD, proj, "Bash", {"command": f"cp /dev/null {home(proj)}/harness/mcp_x"}).returncode == 2


def test_bash_read_harness_passes(proj):
    assert run(GUARD, proj, "Bash", {"command": f"cat {home(proj)}/harness/mcp_x"}).returncode == 0


def test_inline_guard_child_passes(tmp_path):
    r = tmp_path.resolve() / "repo"
    (r / ".git").mkdir(parents=True)
    (r / ".superlite").mkdir()
    (r / ".superlite" / "inline-flow.json").write_text(json.dumps({"flow": "small", "at": 1, "inplace": None}))
    assert run(INLINE, r, "Edit", {"file_path": str(r / "src" / "a.py")}).returncode == 2
    assert run(INLINE, r, "Edit", {"file_path": str(r / "src" / "a.py")}, SUPERLITE_HARNESS="t3-child").returncode == 0
    assert run(INLINE, r, "Edit", {"file_path": str(r / "src" / "a.py")}, SUPERLITE_HARNESS="t3-unknown").returncode == 2


def test_bash_write_harness_through_parent_link_blocked_without_run(proj):
    (home(proj) / "harness").mkdir(parents=True)
    link = proj.parent / "lnk"
    link.symlink_to(home(proj))
    r = run(GUARD, proj, "Bash", {"command": f"echo t3-child > {link}/harness/mcp_x"},
            CLAUDE_CODE_ENTRYPOINT="t3-code", T3CODE_THREAD_ID="mcp:x")
    assert r.returncode == 2 and rules(proj) == ["harness"]
