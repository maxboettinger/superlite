"""Implementer, fixer and package-reviewer agents inherit the session's MCP tools (S1 spike, #98)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills/subagent-driven-development/scripts"))
import fleet  # noqa: E402
AGENTS = ["implementer", "implementer-haiku", "implementer-opus", "fixer-sonnet", "fixer-sonnet-high", "fixer-opus", "package-reviewer",
          "checker"]
DISALLOWED = ("disallowedTools: Agent, Task, Workflow, AskUserQuestion, SendMessage, EnterWorktree, ExitWorktree, "
              "EnterPlanMode, ExitPlanMode, CronCreate, CronDelete, ScheduleWakeup, RemoteTrigger, PushNotification, "
              "TaskCreate, TaskUpdate, TaskStop, mcp__t3-code__delegate_task, mcp__t3-code__t3_thread_launch, "
              "mcp__t3-code__create_threads, mcp__t3-code__t3_thread_send, mcp__t3-code__t3_thread_send_attachments, "
              "mcp__t3-code__pull_request_merge, mcp__t3-code__watch_pull_request, Artifact, ArtifactComments, ArtifactData")


def frontmatter(name):
    lines = (ROOT / "agents" / f"{name}.md").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "---"
    return lines[1:lines.index("---", 1)]


def test_agents_admit_mcp_tools():
    """No `tools:` allow-list (it hides every MCP tool); the exact deny-list instead; final-reviewer stays read-only."""
    for name in AGENTS:
        fm = frontmatter(name)
        assert not any(line.startswith("tools:") for line in fm), name
        assert fm.count(DISALLOWED) == 1, name
    assert "tools: Read, Grep, Glob" in frontmatter("final-reviewer")


def test_agents_deny_lean_artifact_tools():
    """In-process subagents drop the Artifact schemas fleet workers already deny through LEAN_DENY (#1680)."""
    names = [t.strip() for t in DISALLOWED.split(":", 1)[1].split(",")]
    artifact = tuple(n for n in fleet.LEAN_DENY if n.startswith("Artifact"))
    assert artifact == ("Artifact", "ArtifactComments", "ArtifactData")
    assert [n for n in artifact if n not in names] == []


def test_agents_never_get_agent_tool():
    """No agent file admits `Agent`: either no allow-list entry for it or it is on the deny-list."""
    for path in sorted((ROOT / "agents").glob("*.md")):
        fm = frontmatter(path.stem)
        allow = [line.split(":", 1)[1] for line in fm if line.startswith("tools:")]
        deny = [line.split(":", 1)[1] for line in fm if line.startswith("disallowedTools:")]
        for line in allow:
            assert "Agent" not in [t.strip() for t in line.split(",")], path.name
        if not allow:
            assert deny and "Agent" in [t.strip() for t in deny[0].split(",")], path.name


def test_plans_may_name_mcp_checks():
    """writing-plans: an MCP-only check is a task step only when the project configures that server."""
    t = (ROOT / "skills/writing-plans/probe-plan.md").read_text(encoding="utf-8")
    line = next((x for x in t.splitlines() if "RenderPreview" in x), "")
    assert "MCP-only check" in line and "task step" in line and "needs that MCP server" in line
    assert "coordinator's step" in line


def test_sdd_names_inherited_mcp_tools():
    """subagent-driven-development: agents inherit the session's MCP tools; approve project servers before dispatch."""
    t = (ROOT / "skills/subagent-driven-development/SKILL.md").read_text(encoding="utf-8")
    line = next((x for x in t.splitlines() if "inherit the session's MCP tools" in x), "")
    assert "approved before dispatch" in line and "background agents" in line
