"""Shell identity of a T3 Code thread (hooks/superlite-state.sh superlite_harness*, hooks/telemetry.sh harness field)."""
import json
import os
import shutil
import stat
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
STATE = ROOT / "hooks" / "superlite-state.sh"
TEL = ROOT / "hooks" / "telemetry.sh"
BASH = shutil.which("bash")
GIT_VARS = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")
SCRUB = ("SUPERLITE_HARNESS", "SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_ROLE", "CLAUDE_CODE_ENTRYPOINT",
         "T3CODE_THREAD_ID", "T3CODE_CLI_PATH", "CLAUDECODE", "SUPERLITE_HOME", "SUPERLITE_TELEMETRY",
         "PYTEST_CURRENT_TEST", "SUPERLITE_STATE_DIR", "SL_SD", "CLAUDE_CODE_SESSION_ID", "SUPERLITE_SESSION_ID")
TOP = '{"thread":{"threadId":"x","relationshipToParent":null}}'
CHILD = '{"thread":{"threadId":"x","relationshipToParent":"subagent"}}'


def fake_t3(tmp_path, out="", code=0, sleep=0):
    """A fake t3: logs its arguments, prints OUT, exits CODE (or `exec sleep`s)."""
    log = tmp_path / "t3.log"
    script = tmp_path / "fake-t3"
    body = f"#!/bin/bash\nprintf '%s\\n' \"$*\" >> '{log}'\n"
    if sleep:
        body += f"exec sleep {sleep}\n"
    body += f"printf '%s' '{out}'\nexit {code}\n"
    script.write_text(body)
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script, log


def run(script, tmp_path, lib=STATE, path=None, **env):
    e = {k: v for k, v in os.environ.items() if k not in SCRUB + GIT_VARS}
    e["HOME"] = str(tmp_path / "home")
    e["SUPERLITE_HOME"] = str(tmp_path / "sl")
    if path is not None:
        e["PATH"] = path
    e.update(env)
    return subprocess.run([BASH, "-c", f". '{lib}'; {script}"], capture_output=True, text=True, env=e, timeout=30)


def harness(tmp_path, cache=None, tid="mcp:abc", **env):
    if cache is not None:
        d = tmp_path / "sl" / "harness"
        d.mkdir(parents=True, exist_ok=True)
        (d / "mcp_abc").write_text(cache)
    if tid is not None:
        env["T3CODE_THREAD_ID"] = tid
    r = run('superlite_harness; printf %s "$SL_HARNESS"', tmp_path, **env)
    assert r.returncode == 0, r.stderr
    return r.stdout


T3 = {"CLAUDE_CODE_ENTRYPOINT": "t3-code"}


@pytest.mark.parametrize("env,cache,expected", [
    ({"SUPERLITE_FLEET_WORKER": "w1", "SUPERLITE_FLEET_ROLE": "lead", **T3}, "t3\n", "fleet-lead"),
    ({"SUPERLITE_FLEET_WORKER": "w1", **T3}, "t3\n", "fleet-worker"),
    ({"SUPERLITE_FLEET_WORKER": "w1", "SUPERLITE_FLEET_ROLE": "x"}, None, "fleet-worker"),
    ({"SUPERLITE_FLEET_ROLE": "lead"}, None, "claude-code"),
    ({"SUPERLITE_HARNESS": "t3"}, None, "t3"),
    ({"SUPERLITE_HARNESS": "t3-child"}, None, "t3-child"),
    ({"SUPERLITE_HARNESS": "t3-unknown", **T3}, "t3\n", "t3-unknown"),
    ({"SUPERLITE_HARNESS": "pi", **T3}, "t3\n", "claude-code"),
    ({}, None, "claude-code"),
    ({"CLAUDE_CODE_ENTRYPOINT": "cli"}, "t3\n", "claude-code"),
    (T3, "t3\n", "t3"),
    (T3, "t3-child\n", "t3-child"),
    (T3, "t3-child\r\n", "t3-child"),
    (T3, "t3-unknown\n", "t3-unknown"),
    (T3, "weird\n", "t3-unknown"),
    (T3, None, "t3-unknown"),
])
def test_profile_table(tmp_path, env, cache, expected):
    assert harness(tmp_path, cache, **env) == expected


def test_empty_key_unknown(tmp_path):
    assert harness(tmp_path, "t3\n", tid="", **T3) == "t3-unknown"
    assert harness(tmp_path, "t3\n", tid=None, **T3) == "t3-unknown"


def test_unset_set_u_returns_zero(tmp_path):
    r = run("set -euo pipefail; superlite_harness; superlite_harness_file; superlite_harness_check; echo ok",
            tmp_path)
    assert (r.returncode, r.stdout) == (0, "ok\n")


def test_key_sanitized(tmp_path):
    r = run('superlite_harness_file; printf %s "$SL_HARNESS_FILE"', tmp_path,
            T3CODE_THREAD_ID="thread:delegated-task:command%3Ax")
    assert r.stdout == str(tmp_path / "sl" / "harness" / "thread_delegated-task_command_3Ax")
    r = run('superlite_harness_file; printf %s "$SL_HARNESS_FILE"', tmp_path, T3CODE_THREAD_ID="a" * 250)
    assert len(Path(r.stdout).name) == 200
    r = run('superlite_harness_file; printf %s "[$SL_HARNESS_FILE]"', tmp_path)
    assert r.stdout == "[]"


def check(tmp_path, out="", code=0, sleep=0, cache=None, tid="mcp:abc", **env):
    fake, log = fake_t3(tmp_path, out, code, sleep)
    if cache is not None:
        d = tmp_path / "sl" / "harness"
        d.mkdir(parents=True, exist_ok=True)
        (d / "mcp_abc").write_text(cache)
    e = {**T3, "T3CODE_THREAD_ID": tid, "T3CODE_CLI_PATH": str(fake), **env}
    r = run('superlite_harness_check; printf %s "$SL_HARNESS"', tmp_path, **e)
    f = tmp_path / "sl" / "harness" / "mcp_abc"
    return r, (f.read_text() if f.exists() else None), log


def test_check_child(tmp_path):
    r, cache, _ = check(tmp_path, CHILD)
    assert (r.returncode, r.stdout, cache) == (0, "t3-child", "t3-child\n")


def test_check_top_level(tmp_path):
    r, cache, _ = check(tmp_path, TOP)
    assert (r.returncode, r.stdout, cache) == (0, "t3", "t3\n")
    assert not list((tmp_path / "sl" / "harness").glob("*.*"))


def test_check_fork(tmp_path):
    r, cache, _ = check(tmp_path, '{"thread":{"threadId":"x","relationshipToParent":"fork"}}')
    assert (r.stdout, cache) == ("t3", "t3\n")


def test_check_escaped_text_not_child(tmp_path):
    out = '{"thread":{"threadId":"x","relationshipToParent":null,"title":"\\"relationshipToParent\\":\\"subagent\\""}}'
    r, cache, _ = check(tmp_path, out)
    assert (r.stdout, cache) == ("t3", "t3\n")


def test_check_failure_unknown(tmp_path):
    r, cache, _ = check(tmp_path, "", code=1)
    assert (r.returncode, r.stdout, cache) == (0, "t3-unknown", "t3-unknown\n")


def test_check_timeout(tmp_path):
    start = time.monotonic()
    r, cache, _ = check(tmp_path, sleep=5)
    assert time.monotonic() - start < 4
    assert (r.stdout, cache) == ("t3-unknown", "t3-unknown\n")


def test_check_args(tmp_path):
    _, _, log = check(tmp_path, TOP, tid="mcp:abc")
    assert log.read_text().splitlines() == ["thread show mcp:abc --json --messages 0"]


@pytest.mark.parametrize("cache,word", [("t3\n", "t3"), ("t3-child\n", "t3-child")])
def test_check_skips_known(tmp_path, cache, word):
    r, after, log = check(tmp_path, CHILD, cache=cache)
    assert (r.stdout, after, log.exists()) == (word, cache, False)


def test_check_retries_unknown(tmp_path):
    r, cache, log = check(tmp_path, TOP, cache="t3-unknown\n")
    assert (r.stdout, cache, log.exists()) == ("t3", "t3\n", True)


def test_check_skips_override(tmp_path):
    r, cache, log = check(tmp_path, CHILD, SUPERLITE_HARNESS="t3")
    assert (r.stdout, cache, log.exists()) == ("t3", None, False)


def test_check_skips_fleet(tmp_path):
    r, cache, log = check(tmp_path, CHILD, SUPERLITE_FLEET_WORKER="w")
    assert (r.stdout, cache, log.exists()) == ("fleet-worker", None, False)


def test_check_skips_outside_t3(tmp_path):
    fake, log = fake_t3(tmp_path, CHILD)
    r = run('superlite_harness_check; printf %s "$SL_HARNESS"', tmp_path, T3CODE_THREAD_ID="mcp:abc",
            T3CODE_CLI_PATH=str(fake))
    assert (r.stdout, log.exists(), (tmp_path / "sl" / "harness").exists()) == ("claude-code", False, False)


def test_check_empty_key_no_probe(tmp_path):
    r, cache, log = check(tmp_path, TOP, tid="")
    assert (r.stdout, cache, log.exists()) == ("t3-unknown", None, False)


def test_check_no_perl_unknown(tmp_path):
    fake, log = fake_t3(tmp_path, TOP)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for tool in ("mkdir", "mv", "rm", "cat"):
        (bindir / tool).symlink_to(shutil.which(tool))
    r = run('superlite_harness_check; printf %s "$SL_HARNESS"', tmp_path, path=str(bindir), **T3,
            T3CODE_THREAD_ID="mcp:abc", T3CODE_CLI_PATH=str(fake))
    assert r.returncode == 0
    assert (r.stdout, (tmp_path / "sl" / "harness" / "mcp_abc").read_text()) == ("t3-unknown", "t3-unknown\n")


def test_check_failed_write_keeps_old_file(tmp_path):
    d = tmp_path / "sl" / "harness"
    d.mkdir(parents=True)
    (d / "mcp_abc").write_text("weird\n")
    d.chmod(0o500)
    try:
        r, cache, _ = check(tmp_path, TOP)
    finally:
        d.chmod(0o700)
    assert (r.returncode, r.stdout, cache) == (0, "t3-unknown", "weird\n")


def emit(tmp_path, **env):
    e = {"CLAUDECODE": "1", **env}
    r = run('sl_tel_emit mode ""', tmp_path, lib=TEL, **e)
    assert r.returncode == 0, r.stderr
    lines = (tmp_path / "sl" / "events.jsonl").read_text().splitlines()
    return json.loads(lines[-1])


def test_telemetry_harness_t3(tmp_path):
    d = tmp_path / "sl" / "harness"
    d.mkdir(parents=True)
    (d / "mcp_abc").write_text("t3-child\n")
    line = emit(tmp_path, **T3, T3CODE_THREAD_ID="mcp:abc")
    assert line["harness"] == "t3-child"


def test_telemetry_t3_unknown_without_cache(tmp_path):
    assert emit(tmp_path, **T3, T3CODE_THREAD_ID="mcp:abc")["harness"] == "t3-unknown"


def test_telemetry_override_wins(tmp_path):
    d = tmp_path / "sl" / "harness"
    d.mkdir(parents=True)
    (d / "mcp_abc").write_text("t3-child\n")
    assert emit(tmp_path, SUPERLITE_HARNESS="pi", **T3, T3CODE_THREAD_ID="mcp:abc")["harness"] == "pi"


def test_telemetry_claude_code_unchanged(tmp_path):
    assert emit(tmp_path)["harness"] == "claude-code"
    assert emit(tmp_path, CLAUDE_CODE_ENTRYPOINT="cli")["harness"] == "claude-code"


def test_telemetry_fleet_in_t3_keeps_old_rule(tmp_path):
    line = emit(tmp_path, SUPERLITE_FLEET_WORKER="w", **T3, T3CODE_THREAD_ID="mcp:abc")
    assert line["harness"] == "claude-code"
