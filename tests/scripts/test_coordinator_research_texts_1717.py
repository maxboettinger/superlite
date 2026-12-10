import json
import os
import shutil
import subprocess
from pathlib import Path

from hook_cmd import hook_argv

ROOT = Path(__file__).resolve().parents[2]
GUARD = hook_argv("block-coordinator-edits")
SDD = ROOT / "skills" / "subagent-driven-development" / "SKILL.md"
TOOLS = ROOT / "skills" / "using-superlite" / "references" / "claude-code-tools.md"
_GIT_BASH = r"C:\Program Files\Git\bin\bash.exe"
BASH = _GIT_BASH if os.name == "nt" and os.path.exists(_GIT_BASH) else shutil.which("bash")


def agent(proj, subagent_type):
    ti = {"subagent_type": subagent_type, "model": "sonnet"}
    raw = json.dumps({"tool_name": "Agent", "tool_input": ti})
    env = {k: v for k, v in os.environ.items()
           if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "CLAUDE_CODE_ENTRYPOINT")
           and not k.startswith("SUPERLITE_")}
    env["CLAUDE_PROJECT_DIR"] = str(proj)
    env["SUPERLITE_STATE_DIR"] = str(Path(proj) / ".superlite")
    return subprocess.run([BASH, *GUARD], input=raw, capture_output=True, text=True, env=env)


def test_researcher_block_names_explore(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "orchestrator.json").write_text('{"mode": "human", "approved": false}')
    r = agent(tmp_path, "superlite:researcher")
    assert r.returncode == 2
    assert "Human orchestrator: no build starts until the human approves the plan." in r.stderr
    assert "Until the approval, read with Agent Explore (model: sonnet)." in r.stderr
    for ok in ("Explore", "Plan", "claude-code-guide"):
        assert agent(tmp_path, ok).returncode == 0, ok


def test_tools_row_names_researcher_limits():
    line = next(l for l in TOOLS.read_text().splitlines() if l.startswith("| Dispatch an agent |"))
    clause = ("; fleet on or off, the researcher's full command list is in `agents/researcher.md`; "
              "a read that needs another command, ssh, or a path the researcher cannot open stays in main")
    assert clause in line
    assert line.index(clause) > line.index("(its built-in default is haiku)")
    assert "fleet on or off" in line.split("fleet off:")[1].split("(its built-in default is haiku)")[1]


def test_sdd_order_line_keeps_then_log():
    line = next(l for l in SDD.read_text().splitlines() if l.startswith("Order: plan ->"))
    assert line.endswith("repeat until lint passes. Run each round's `THEN LOG` line.")
