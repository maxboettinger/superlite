"""#1252: hooks/researcher-bash refuses write and web tools to a superlite:researcher outside a fleet research worker."""
import json
import os
import subprocess

import pytest

from test_researcher_bash_hook_987 import BASH, HOOK, ROOT

GATED = ["NotebookEdit"]
OPEN = ["Edit", "Write", "NotebookEdit", "WebSearch", "WebFetch"]  # pass for a fleet research worker


def run(home, tool, agent="superlite:researcher", env=None):
    p = {"session_id": "s1", "cwd": str(ROOT), "hook_event_name": "PreToolUse", "tool_name": tool,
         "tool_input": {"file_path": "/p/x"}, "agent_type": agent, "agent_id": "a1"}
    e = dict(os.environ)
    e.pop("SUPERLITE_FLEET_ROLE", None)
    e["SUPERLITE_HOME"] = str(home)
    e.update(env or {})
    r = subprocess.run([BASH, str(HOOK)], input=json.dumps(p), capture_output=True, text=True, env=e, cwd=ROOT)
    return r.returncode, r.stdout, r.stderr


@pytest.mark.parametrize("tool", GATED)
def test_hook_refuses_in_process_write_and_web(tmp_path, tool):
    code, out, err = run(tmp_path, tool)
    assert (code, out) == (2, "")
    assert err.startswith("Blocked: the researcher writes no file")
    assert err.splitlines()[0].endswith("#1252): %s." % tool)


@pytest.mark.parametrize("tool", OPEN)
def test_hook_lets_fleet_research_worker_write(tmp_path, tool):
    assert run(tmp_path, tool, env={"SUPERLITE_FLEET_ROLE": "research"}) == (0, "", "")


def test_hook_web_passes_in_process(tmp_path):
    assert run(tmp_path, "WebFetch") == (0, "", "")
    assert run(tmp_path, "WebSearch") == (0, "", "")


def test_hook_other_agent_write_passes(tmp_path):
    assert run(tmp_path, "Write", agent="superlite:implementer") == (0, "", "")


@pytest.mark.parametrize("tool", ["NotebookEdit"])
def test_hook_telemetry_reason_for_write(tmp_path, tool):
    run(tmp_path, tool)
    lines = [json.loads(x) for x in (tmp_path / "events.jsonl").read_text().splitlines()]
    gates = [x for x in lines if x["kind"] == "gate"]
    assert [(g["hook"], g["decision"], g["rule"], g["tool"], g["target"]) for g in gates] == [
        ("researcher-bash", "block", "research-tools", tool, tool)]


@pytest.mark.skipif(os.name == "nt", reason="the fake interpreter is a sh script")
@pytest.mark.parametrize("tool", GATED)
@pytest.mark.parametrize("body", ["exit 1", "exit 3", "echo oops >&2; exit 2"])
def test_broken_helper_still_refuses_gated_tool(tmp_path, tool, body):
    import sys
    sys.path.insert(0, str(ROOT / "skills" / "subagent-driven-development" / "scripts"))
    import fleet_roles
    fake = tmp_path / "fakepy"
    fake.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
    fake.chmod(0o755)
    payload = {"session_id": "s1", "cwd": str(ROOT), "hook_event_name": "PreToolUse", "tool_name": tool,
               "tool_input": {"file_path": "/p/x"}, "agent_type": "superlite:researcher", "agent_id": "a1"}
    code, out, err = run(tmp_path, tool, env={"SUPERLITE_PYTHON": str(fake)})
    assert (code, out) == (2, "")
    assert err == fleet_roles.research_hook(json.dumps(payload), {})[1] + "\n"
    assert run(tmp_path, tool, env={"SUPERLITE_PYTHON": str(fake), "SUPERLITE_FLEET_ROLE": "research"}) == (0, "", "")
    assert run(tmp_path, "WebFetch", env={"SUPERLITE_PYTHON": str(fake)}) == (0, "", "")
