"""#1252: a fleet research worker may write its brief's Output: file and, with --web, use WebSearch and WebFetch."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "subagent-driven-development" / "scripts"))
import fleet_roles as fr  # noqa: E402
import routing  # noqa: E402

CFG = routing.load_cfg()
GATED = ["Edit", "Write", "NotebookEdit", "WebSearch", "WebFetch"]
HEAD = ["--permission-mode", "dontAsk", "--allowedTools", "Read", "Grep", "Glob"]
LINE1 = ("Blocked: the researcher writes no file and uses no web tool outside a fleet research worker "
         "(hooks/researcher-bash, #1252): %s.")
LINE2 = ("A fleet research worker may: its brief's `Output:` line names the one file it may write, and "
         "`sl fleet spawn --role research --web` gives it WebSearch and WebFetch.")
LINE3 = "A refused call is an answer: say what you could not do and never retry it another way."


def deny():
    return ["--disallowedTools", "AskUserQuestion", *fr.GIT_DENY, *fr.RESEARCH_DENY]


def payload(tool, agent="superlite:researcher", **tool_input):
    return json.dumps({"agent_type": agent, "tool_name": tool, "tool_input": tool_input})


def test_research_tail_output_allows_one_file():
    out = "/p/out.md"
    assert fr.research_tail(out) == [*HEAD, *fr.RESEARCH_BASH, "Edit(/" + Path(out).as_posix() + ")",
                                     *deny(), "NotebookEdit", "WebSearch", "WebFetch"]
    assert fr.research_tail(out)[len(HEAD) + len(fr.RESEARCH_BASH)] == "Edit(//p/out.md)"


def test_research_tail_default_is_research_tail():
    assert fr.research_tail() == fr.RESEARCH_TAIL
    assert fr.RESEARCH_TAIL[-5:] == GATED


def test_research_tail_web_allows_both():
    assert fr.research_tail(web=True) == [*HEAD, *fr.RESEARCH_BASH, "WebSearch", "WebFetch",
                                          *deny(), "Edit", "Write", "NotebookEdit"]
    both = fr.research_tail("/p/out.md", True)
    allowed = both[:both.index("--disallowedTools")]
    assert allowed[-3:] == ["Edit(//p/out.md)", "WebSearch", "WebFetch"]
    assert both == [*allowed, *deny(), "NotebookEdit"]


def test_launch_research_output_web():
    assert fr.launch("research", None, {}, output="/p/out.md", web=True)["argv"] == (
        ["--agent", "superlite:researcher", "--model", "sonnet", "--effort", "low"] + fr.research_tail("/p/out.md", True))
    argv = fr.launch("research", "opus", {}, output="/p/o.md")["argv"]
    tail = fr.research_tail("/p/o.md")
    assert argv[-len(tail):] == tail


@pytest.mark.parametrize("role,output", [("implementer", None), ("fixer", None), ("writer", "/p/o.md"),
                                         ("checker", None), ("package-reviewer", None)])
def test_launch_web_other_roles_raise(role, output):
    with pytest.raises(ValueError, match="--web works for the research role only"):
        fr.launch(role, None, {}, output=output, web=True)


def test_launch_writer_unchanged():
    assert fr.launch("writer", None, {}, output="/p/o.md")["argv"] == [
        "--agent", "superlite:writer", "--model", "sonnet", "--effort", "medium", "--permission-mode", "default",
        "--allowedTools", "Edit(//p/o.md)", "--disallowedTools", "AskUserQuestion", "Bash", "NotebookEdit"]


def test_research_hook_notebook_refused_in_process():
    text = payload("NotebookEdit", file_path="/p/x")
    for env in ({}, {"SUPERLITE_FLEET_ROLE": "implementer"}):
        code, msg = fr.research_hook(text, env)
        assert code == 2
        assert msg.splitlines() == [LINE1 % "NotebookEdit", LINE2, LINE3]
    assert fr.research_hook(text, {"SUPERLITE_FLEET_ROLE": "research"}) == (0, "")


@pytest.mark.parametrize("tool", ["WebSearch", "WebFetch"])
def test_research_hook_web_passes_in_process(tool):
    assert fr.research_hook(payload(tool, query="x"), {}) == (0, "")


@pytest.mark.parametrize("tool", ["Write", "Edit"])
def test_research_hook_write_needs_output(tool):
    code, msg = fr.research_hook(payload(tool, file_path="/p/x"), {})
    assert code == 2
    assert msg.splitlines()[0] == ("Blocked: the researcher writes only its brief's `Output:` file "
                                   "(hooks/researcher-bash, #1538): %s /p/x." % tool)
    assert "no `Output:` line" in msg.splitlines()[1]
    assert msg.splitlines()[2] == LINE3
    assert fr.research_hook(payload(tool, file_path="/p/x"), {"SUPERLITE_FLEET_ROLE": "research"}) == (0, "")


@pytest.mark.parametrize("tool", GATED)
def test_research_hook_fleet_research_worker_passes(tool, monkeypatch):
    monkeypatch.setenv("SUPERLITE_FLEET_ROLE", "research")
    assert fr.research_hook(payload(tool)) == (0, "")
    monkeypatch.delenv("SUPERLITE_FLEET_ROLE")
    assert fr.research_hook(payload(tool))[0] == (2 if tool in ("Write", "Edit", "NotebookEdit") else 0)


def test_research_hook_other_agents_and_tools_pass():
    assert fr.research_hook(payload("Write", agent="superlite:implementer"), {}) == (0, "")
    assert fr.research_hook(payload("Read"), {}) == (0, "")


def test_research_hook_bash_ignores_env():
    env = {"SUPERLITE_FLEET_ROLE": "research"}
    assert fr.research_hook(payload("Bash", command="rm -rf x"), env)[0] == 2
    for e in ({}, env):
        assert fr.research_hook(payload("Bash", command="git log -1"), e) == (0, "")


def test_skills_read_with_output_rule():
    argv = fr.skills_read(fr.launch("research", None, {}, output="/p/o.md")["argv"], "/plug/skills")
    i = argv.index("Edit(//p/o.md)")
    assert argv[i + 1:i + 3] == ["Read(//plug/skills/**)", "--disallowedTools"]
    assert argv.count("--allowedTools") == 1


def test_agent_file_tools_and_text():
    _, front, body = (ROOT / "agents" / "researcher.md").read_text(encoding="utf-8").split("---", 2)
    assert "tools: Read, Grep, Glob, Bash, Write, Edit, WebSearch, WebFetch\n" in front
    for s in ("Output:", "--web", "at most 300 words"):
        assert s in body, s
