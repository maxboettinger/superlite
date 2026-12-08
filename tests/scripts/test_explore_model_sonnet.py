# tests/scripts/test_explore_model_sonnet.py: an Explore research sweep runs on sonnet or above, never haiku
import json

import pytest
from test_fleet_hooks import run_hook, sd  # noqa: F401  (sd is a fixture)


def explore(cwd, model=None, env=None, **extra):
    ti = {"subagent_type": "Explore", "description": "d", "prompt": "p"}
    if model is not None:
        ti["model"] = model
    payload = json.dumps({"session_id": "s1", "tool_name": "Agent", "cwd": str(cwd), "tool_input": ti, **extra})
    return run_hook("block-coordinator-edits", payload, env or {}, cwd)


@pytest.mark.parametrize("model", [None, "", "haiku", "claude-haiku-5-5", "Haiku"])
def test_explore_without_sonnet_is_refused(tmp_path, model):
    r = explore(tmp_path, model)
    assert r.returncode == 2
    assert 'Explore runs on haiku unless the call sets a model: add model: "sonnet"' in r.stderr


@pytest.mark.parametrize("model", ["sonnet", "opus", "fable", "claude-sonnet-5-5"])
def test_explore_on_sonnet_or_above_passes(tmp_path, model):
    assert explore(tmp_path, model).returncode == 0


def test_explore_refused_inside_a_run_too(sd):  # noqa: F811
    r = explore(sd.parent, None, {"SUPERLITE_STATE_DIR": str(sd)})
    assert r.returncode == 2 and 'add model: "sonnet"' in r.stderr
    assert explore(sd.parent, "sonnet", {"SUPERLITE_STATE_DIR": str(sd)}).returncode == 0


def test_explore_from_a_subagent_or_fleet_worker_is_refused_too(tmp_path):
    assert explore(tmp_path, None, agent_id="a1", agent_type="implementer").returncode == 2
    assert explore(tmp_path, None, {"SUPERLITE_FLEET_WORKER": "W1", "SUPERLITE_FLEET_ROLE": "implementer"}).returncode == 2
    assert explore(tmp_path, "sonnet", agent_id="a1", agent_type="implementer").returncode == 0


@pytest.mark.parametrize("agent", ["explore", "EXPLORE"])
def test_explore_in_any_letter_case_is_refused(tmp_path, agent):
    assert call(tmp_path, agent).returncode == 2
    assert call(tmp_path, agent, "sonnet").returncode == 0


def test_a_200_kb_prompt_is_read_in_time(tmp_path):
    import time
    ti = {"subagent_type": "Explore", "description": "d", "prompt": 'word "q" {x} \\ ' * 13000, "model": "haiku"}
    payload = json.dumps({"session_id": "s1", "tool_name": "Agent", "cwd": str(tmp_path), "tool_input": ti})
    assert len(payload) > 200_000
    t = time.monotonic()
    r = run_hook("block-coordinator-edits", payload, {}, tmp_path)
    assert r.returncode == 2 and time.monotonic() - t < 3


def call(cwd, agent, model=None, top=None):
    ti = {"subagent_type": agent, "description": "d", "prompt": "p"}
    if model is not None:
        ti["model"] = model
    head = {"model": top} if top is not None else {}
    payload = json.dumps({**head, "session_id": "s1", "tool_name": "Agent", "cwd": str(cwd), "tool_input": ti})
    return run_hook("block-coordinator-edits", payload, {}, cwd)


@pytest.mark.parametrize("agent", ["superlite:researcher", "researcher", "Superlite:Researcher"])
def test_researcher_on_haiku_is_refused(tmp_path, agent):
    r = call(tmp_path, agent, "haiku")
    assert r.returncode == 2 and "superlite:researcher runs on sonnet or above" in r.stderr


@pytest.mark.parametrize("model", [None, "sonnet", "opus"])
def test_researcher_on_sonnet_or_its_agent_file_passes(tmp_path, model):
    assert call(tmp_path, "superlite:researcher", model).returncode == 0


def test_a_model_key_outside_tool_input_does_not_decide(tmp_path):
    assert call(tmp_path, "Explore", None, top="sonnet").returncode == 2
    assert call(tmp_path, "Explore", "sonnet", top="haiku").returncode == 0
    assert call(tmp_path, "superlite:researcher", "haiku", top="sonnet").returncode == 2


def test_prompt_text_naming_a_model_does_not_decide(tmp_path):
    ti = {"subagent_type": "Explore", "prompt": 'say {"model": "sonnet"} } and "model": "sonnet"'}
    payload = json.dumps({"session_id": "s1", "tool_name": "Agent", "cwd": str(tmp_path), "tool_input": ti})
    assert run_hook("block-coordinator-edits", payload, {}, tmp_path).returncode == 2
    ti["model"] = "sonnet"
    payload = json.dumps({"session_id": "s1", "tool_name": "Agent", "cwd": str(tmp_path), "tool_input": ti})
    assert run_hook("block-coordinator-edits", payload, {}, tmp_path).returncode == 0


def test_neon_command_lives_in_the_tool_table_only():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    hits = [p for p in sorted((root / "skills").rglob("*.md")) if "gemini-4-neon-high" in p.read_text(encoding="utf-8")]
    assert [p.relative_to(root).as_posix() for p in hits] == ["skills/using-superlite/references/claude-code-tools.md"]
    row = next(x for x in hits[0].read_text(encoding="utf-8").splitlines() if x.startswith("| Research by Gemini 4 Neon |"))
    assert "`agy --model gemini-4-neon-high --mode plan -p '<question>'`" in row
    for f in ("skills/subagent-driven-development/backlog-main.md",):
        assert 'claude-code-tools.md`, row "Research by Gemini 4 Neon"' in (root / f).read_text(encoding="utf-8"), f


def research_call(cwd, agent, model, tool="Agent", env=None, **extra):
    ti = {"subagent_type": agent, "description": "d", "prompt": "p", **({"model": model} if model is not None else {})}
    payload = json.dumps({"session_id": "s1", "tool_name": tool, "cwd": str(cwd), "tool_input": ti, **extra})
    return run_hook("block-coordinator-edits", payload, env or {}, cwd)


CALLERS = [({}, {}), ({}, {"agent_id": "a1", "agent_type": "implementer"}),
           ({"SUPERLITE_FLEET_WORKER": "W1", "SUPERLITE_FLEET_ROLE": "implementer"}, {}),
           ({"CLAUDE_CODE_ENTRYPOINT": "t3-code", "SUPERLITE_HARNESS": "t3-child"}, {})]


@pytest.mark.parametrize("tool", ["Agent", "Task"])
@pytest.mark.parametrize("env,extra", CALLERS)
@pytest.mark.parametrize("agent,model", [("Explore", None), ("Explore", "haiku"), ("superlite:researcher", "haiku")])
def test_haiku_research_is_refused_for_every_caller_and_tool(tmp_path, tool, env, extra, agent, model):
    assert research_call(tmp_path, agent, model, tool, env, **extra).returncode == 2


@pytest.mark.parametrize("tool", ["Agent", "Task"])
@pytest.mark.parametrize("env,extra", CALLERS)
@pytest.mark.parametrize("agent", ["Explore", "superlite:researcher"])
def test_sonnet_research_passes_for_every_caller_and_tool(tmp_path, tool, env, extra, agent):
    assert research_call(tmp_path, agent, "sonnet", tool, env, **extra).returncode == 0
