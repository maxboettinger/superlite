"""#1538: hooks/researcher-bash lets the in-process researcher write its Output file and use the web, and fails closed."""
import json
import os
import subprocess

import pytest

from test_researcher_bash_hook_987 import BASH, HOOK, ROOT


def setup(tmp_path, out=None, prompt=None):
    out = out or str(tmp_path / "out" / "R1.md")
    sub = tmp_path / "s1" / "subagents"
    sub.mkdir(parents=True, exist_ok=True)
    text = prompt if prompt is not None else "Research it.\nOutput: %s\n" % out
    line = json.dumps({"type": "user", "message": {"role": "user", "content": text}})
    (sub / "agent-a1.jsonl").write_text(line + "\n", encoding="utf-8")
    return out


def run(tmp_path, tool, path=None, env=None, agent="superlite:researcher", transcript=True, **tool_input):
    ti = dict(tool_input)
    if path is not None:
        ti["file_path"] = path
    p = {"session_id": "s1", "cwd": str(ROOT), "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": ti,
         "agent_type": agent, "agent_id": "a1"}
    if transcript:
        p["transcript_path"] = str(tmp_path / "s1.jsonl")
    e = dict(os.environ)
    e.pop("SUPERLITE_FLEET_ROLE", None)
    e["SUPERLITE_HOME"] = str(tmp_path / "home")
    e.update(env or {})
    r = subprocess.run([BASH, str(HOOK)], input=json.dumps(p), capture_output=True, text=True, env=e, cwd=ROOT)
    return r.returncode, r.stdout, r.stderr


def fake(tmp_path, body):
    f = tmp_path / "fakepy"
    f.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
    f.chmod(0o755)
    return {"SUPERLITE_PYTHON": str(f)}


@pytest.mark.parametrize("tool", ["Write", "Edit"])
def test_write_output_passes(tmp_path, tool):
    out = setup(tmp_path)
    assert run(tmp_path, tool, out) == (0, "", "")


def test_write_other_refused(tmp_path):
    out = setup(tmp_path)
    code, o, err = run(tmp_path, "Write", str(tmp_path / "other.md"))
    assert (code, o) == (2, "")
    assert err.startswith("Blocked: the researcher writes only its brief's `Output:` file (hooks/researcher-bash, #1538): Write ")
    assert out in err


def test_no_output_refused(tmp_path):
    setup(tmp_path, prompt="Research it, no label.")
    code, _, err = run(tmp_path, "Write", str(tmp_path / "x.md"))
    assert code == 2 and "no `Output:` line" in err
    code, _, err = run(tmp_path, "Write", str(tmp_path / "x.md"), transcript=False)
    assert code == 2 and "no `Output:` line" in err


def test_symlink_target(tmp_path):
    out = setup(tmp_path)
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "R1.md").write_text("x")
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "link.md").symlink_to(out)
    (tmp_path / "other" / "bad.md").symlink_to(tmp_path / "out" / "elsewhere.md")
    assert run(tmp_path, "Write", str(tmp_path / "other" / "link.md")) == (0, "", "")
    assert run(tmp_path, "Write", str(tmp_path / "other" / "bad.md"))[0] == 2


@pytest.mark.parametrize("tool", ["WebSearch", "WebFetch"])
def test_web_passes_in_process(tmp_path, tool):
    assert run(tmp_path, tool, transcript=False) == (0, "", "")


def test_notebook_refused(tmp_path):
    out = setup(tmp_path)
    code, o, err = run(tmp_path, "NotebookEdit", out)
    assert (code, o) == (2, "")
    assert err.splitlines()[0].endswith("#1252): NotebookEdit.")


@pytest.mark.skipif(os.name == "nt", reason="the fake interpreter is a sh script")
def test_broken_helper_refuses_write(tmp_path):
    out = setup(tmp_path)
    for body in ("exit 1", "exit 3", "echo oops >&2; exit 2"):
        code, o, err = run(tmp_path, "Write", out, env=fake(tmp_path, body))
        assert (code, o) == (2, "")
        assert err.startswith("Blocked: the researcher call could not be checked (hooks/researcher-bash, #1538): Write.")
    assert run(tmp_path, "WebFetch", env=fake(tmp_path, "exit 1")) == (0, "", "")


def test_fleet_role_unchanged(tmp_path):
    setup(tmp_path)
    env = {"SUPERLITE_FLEET_ROLE": "research"}
    for tool in ("Write", "Edit", "NotebookEdit", "WebFetch"):
        assert run(tmp_path, tool, "/anywhere/x", env=env) == (0, "", "")
    assert run(tmp_path, "Write", "/anywhere/x", env={**env, **fake(tmp_path, "exit 1")}) == (0, "", "")


def test_telemetry_rule(tmp_path):
    setup(tmp_path)
    run(tmp_path, "Write", str(tmp_path / "other.md"))
    lines = [json.loads(x) for x in (tmp_path / "home" / "events.jsonl").read_text().splitlines()]
    gates = [x for x in lines if x["kind"] == "gate"]
    assert [(g["hook"], g["decision"], g["rule"], g["tool"]) for g in gates] == [
        ("researcher-bash", "block", "research-tools", "Write")]


@pytest.mark.skipif(os.name == "nt", reason="symlinks")
def test_resolved_dot_git_refused(tmp_path):
    hooks = tmp_path / "repo" / ".git" / "hooks"
    hooks.mkdir(parents=True)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "R1.md").symlink_to(hooks / "pre-commit")
    out = setup(tmp_path, out=str(out_dir / "R1.md"))
    assert run(tmp_path, "Write", out)[0] == 2
    (tmp_path / "lnk").symlink_to(hooks)
    out = setup(tmp_path, out=str(tmp_path / "lnk" / "R2.md"))
    assert run(tmp_path, "Write", out)[0] == 2


@pytest.mark.skipif(os.name == "nt", reason="symlinks")
def test_resolved_upper_dot_git_refused(tmp_path):
    hooks = tmp_path / "repo" / ".GIT" / "hooks"
    hooks.mkdir(parents=True)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "R1.md").symlink_to(hooks / "pre-commit")
    out = setup(tmp_path, out=str(out_dir / "R1.md"))
    assert run(tmp_path, "Write", out)[0] == 2


@pytest.mark.skipif(os.name == "nt", reason="the fake interpreter is a sh script")
def test_bash_fails_closed(tmp_path):
    setup(tmp_path)
    env = fake(tmp_path, "exit 1")
    for extra in ({}, {"SUPERLITE_FLEET_ROLE": "research"}):
        code, o, err = run(tmp_path, "Bash", env={**env, **extra}, command="git log -1")
        assert (code, o) == (2, "")
        assert err.startswith("Blocked: the researcher call could not be checked")
    marker = tmp_path / "ran"
    env = fake(tmp_path, "touch %s; exit 1" % marker)
    assert run(tmp_path, "Bash", env=env, agent="superlite:implementer", command="rm -rf x") == (0, "", "")
    assert not marker.exists()
