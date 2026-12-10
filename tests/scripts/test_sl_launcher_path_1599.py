"""#1599: the plugin root keeps no bin/ folder, and AGENTS.md names the sl launcher path instead."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = "skills/subagent-driven-development/scripts/sl"


def _agents() -> str:
    return (ROOT / "AGENTS.md").read_text(encoding="utf-8")


def test_plugin_root_has_no_bin_folder():
    # `claude plugin validate --strict .` fails on any file in the plugin root's bin/ (claude.ai refuses such a
    # plugin), and `sl release` runs that check before its golden batches (#1253).
    assert not (ROOT / "bin").exists()
    text = _agents()
    assert "- The plugin root has no `bin/` folder." in text
    assert "So no plugin `bin/` puts `sl` on PATH (#1599); in Claude Code, hooks/session-start appends " \
           "`skills/subagent-driven-development/shim/`, which holds only `sl`, to the Bash tool's PATH (#1799)." in text


def test_feedback_loop_names_the_launcher():
    text = _agents()
    assert f"Each `sl` in this file is the launcher `{LAUNCHER}`. In a Claude Code session with this plugin a bare `sl` " \
           "runs the installed copy (#1799). To run this checkout's copy, run " in text
    assert f"`bash {LAUNCHER} feedback add" in text
    assert (ROOT / LAUNCHER).is_file()


def test_quoted_session_start_line_is_the_hook_text():
    hook = (ROOT / "hooks" / "session-start").read_text(encoding="utf-8")
    assert "run its tools as ${root}/" + LAUNCHER + " <tool>" in hook
    assert "`run its tools as <root>/" + LAUNCHER + " <tool>`" in _agents()
