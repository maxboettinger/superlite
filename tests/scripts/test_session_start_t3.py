"""T3 profiles in the SessionStart hook: page, child note, unknown note, probe, resume."""
import json
import os
import shutil
import subprocess
from pathlib import Path

from superlite.hooks.dispatch import (
    legacy_hooks,  # the old per-script registration, rebuilt from hooks.json
)

REPO = Path(__file__).resolve().parents[2]
BASH = shutil.which("bash")
HOOK = str(REPO / "hooks" / "session-start")
CHILD = ("You are a delegated T3 child thread. Do the brief yourself: start no superlite run, no reviewer and no "
         "subagents unless the brief asks for them.")
UNKNOWN = ("superlite could not identify this T3 thread (the T3 check failed): superlite run starts refuse until the "
           "check succeeds, which every prompt retries; if it keeps failing, run /clear.")
PAGE_HEAD = "# T3 Code Tool Notes"
DROP = ("SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_AGENT", "CLAUDE_ENV_FILE", "SUPERLITE_HOME",
        "CLAUDE_PID", "SUPERLITE_HARNESS", "CLAUDE_CODE_ENTRYPOINT", "T3CODE_THREAD_ID", "T3CODE_CLI_PATH")
KEY = "mcp_abc"


def _fake(tmp_path, body):
    log = tmp_path / "fake.log"
    f = tmp_path / "fake-t3"
    f.write_text('#!/bin/sh\necho "$@" >> "%s"\n%s\n' % (log, body), encoding="utf-8")
    f.chmod(0o755)
    return f, log


def _run(tmp_path, source="startup", t3=False, fake=None, **extra):
    cwd = tmp_path / "work"
    cwd.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k not in DROP}
    env.update(CLAUDE_PLUGIN_ROOT=str(REPO), HOME=str(tmp_path), SUPERLITE_HOME=str(tmp_path / "home"))
    if t3:
        env.update(CLAUDE_CODE_ENTRYPOINT="t3-code", T3CODE_THREAD_ID="mcp:abc")
    if fake is not None:
        env["T3CODE_CLI_PATH"] = str(fake)
    env.update(extra)
    stdin = json.dumps({"session_id": "s1", "source": source})
    return subprocess.run([BASH, HOOK], input=stdin, text=True, capture_output=True, cwd=cwd, env=env)


def _ctx(r):
    assert r.returncode == 0
    return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]


def _cache(tmp_path):
    return tmp_path / "home" / "harness" / KEY


def _marker(tmp_path):
    """An inline-flow marker in the state folder the hook would find for the work folder."""
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    sd = work / ".superlite"
    sd.mkdir(exist_ok=True)
    m = sd / "inline-flow.json"
    m.write_text("{}", encoding="utf-8")
    return m


def test_claude_code_output_unchanged(tmp_path):
    ctx = _ctx(_run(tmp_path))
    assert PAGE_HEAD not in ctx
    assert not (tmp_path / "home" / "harness").exists()


def test_t3_appends_page(tmp_path):
    ctx = _ctx(_run(tmp_path, SUPERLITE_HARNESS="t3"))
    skill = ctx.index("You have superlite")
    page = ctx.index(PAGE_HEAD)
    state = ctx.index("Project state:")
    assert skill < page < state
    assert UNKNOWN not in ctx


def test_child_note_only(tmp_path):
    marker = _marker(tmp_path)
    r = _run(tmp_path, SUPERLITE_HARNESS="t3-child")
    assert _ctx(r) == CHILD
    assert marker.exists()


def test_unknown_full_text_keeps_marker(tmp_path):
    marker = _marker(tmp_path)
    ctx = _ctx(_run(tmp_path, SUPERLITE_HARNESS="t3-unknown"))
    assert ctx.index("You have superlite") < ctx.index(PAGE_HEAD) < ctx.index(UNKNOWN) < ctx.index("Project state:")
    assert marker.exists()


def test_probe_child_at_start(tmp_path):
    fake, log = _fake(tmp_path, 'echo \'{"thread":{"threadId":"x","relationshipToParent":"subagent"}}\'')
    r = _run(tmp_path, t3=True, fake=fake)
    assert _ctx(r) == CHILD
    assert _cache(tmp_path).read_text(encoding="utf-8") == "t3-child\n"


def test_probe_top_level_at_start(tmp_path):
    fake, log = _fake(tmp_path, 'echo \'{"thread":{"threadId":"x","relationshipToParent":null}}\'')
    ctx = _ctx(_run(tmp_path, t3=True, fake=fake))
    assert _cache(tmp_path).read_text(encoding="utf-8") == "t3\n"
    assert PAGE_HEAD in ctx and UNKNOWN not in ctx


def test_probe_failure_at_start(tmp_path):
    fake, log = _fake(tmp_path, "exit 1")
    ctx = _ctx(_run(tmp_path, t3=True, fake=fake))
    assert _cache(tmp_path).read_text(encoding="utf-8") == "t3-unknown\n"
    assert UNKNOWN in ctx


def test_resume_probe_only(tmp_path):
    fake, log = _fake(tmp_path, 'echo \'{"thread":{"threadId":"x"}}\'')
    env_file = tmp_path / "env"
    r = _run(tmp_path, source="resume", t3=True, fake=fake, CLAUDE_ENV_FILE=str(env_file))
    assert r.returncode == 0 and r.stdout == ""
    assert len(log.read_text(encoding="utf-8").splitlines()) == 1
    assert _cache(tmp_path).read_text(encoding="utf-8") == "t3\n"
    assert not env_file.exists()


def test_resume_cached_silent(tmp_path):
    fake, log = _fake(tmp_path, "exit 1")
    _cache(tmp_path).parent.mkdir(parents=True)
    _cache(tmp_path).write_text("t3\n", encoding="utf-8")
    r = _run(tmp_path, source="resume", t3=True, fake=fake)
    assert r.returncode == 0 and r.stdout == ""
    assert not log.exists()


def test_resume_outside_t3_silent(tmp_path):
    env_file = tmp_path / "env"
    r = _run(tmp_path, source="resume", CLAUDE_ENV_FILE=str(env_file))
    assert r.returncode == 0 and r.stdout == ""
    assert not env_file.exists()


def test_hooks_json_matchers():
    hooks = legacy_hooks()["hooks"]
    assert hooks["SessionStart"][0]["matcher"] == "startup|clear|compact|resume"
    pre = [e for e in hooks["PreToolUse"] if "block-coordinator-edits" in e["hooks"][0]["command"]]
    assert pre[0]["matcher"].endswith(
        "|mcp__t3-code__delegate_task|mcp__t3-code__t3_thread_launch|mcp__t3-code__create_threads")


def test_probe_command_line(tmp_path):
    fake, log = _fake(tmp_path, 'echo \'{"thread":{"threadId":"x"}}\'')
    _ctx(_run(tmp_path, t3=True, fake=fake))
    assert log.read_text(encoding="utf-8").splitlines() == ["thread show mcp:abc --json --messages 0"]
