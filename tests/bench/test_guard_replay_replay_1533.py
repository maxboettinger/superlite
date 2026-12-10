"""Hook runner of the guard replay (#1533, D6). Synthetic commands only."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bench"))

from guard_replay import corpus, replay  # noqa: E402
from guard_replay.corpus import ROOT, Fixture, Refusal  # noqa: E402

ALLOWED = {
    "PATH", "HOME", "SUPERLITE_HOME", "SUPERLITE_STATE_DIR", "CLAUDE_PLUGIN_ROOT",
    "SUPERLITE_PYTHON", "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_WORKER", "PWD", "SHLVL", "OLDPWD", "_",
}  # fmt: skip


def fake_root(tmp_path: Path, body: str) -> Path:
    root = tmp_path / "fake"
    (root / "hooks").mkdir(parents=True, exist_ok=True)
    entry = {"matcher": "Bash", "hooks": [{"type": "command", "command": 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/stub"'}]}
    (root / "hooks" / "hooks.json").write_text(json.dumps({"hooks": {"PreToolUse": [entry]}}))
    (root / "hooks" / "stub").write_text("#!/usr/bin/env bash\n" + body + "\n")
    return root


def run_stub(tmp_path: Path, body: str, fx: Fixture | None = None, timeout: float = 30.0):
    root = fake_root(tmp_path, body)
    return replay.replay(fx or Fixture(tool="Bash", command="ls"), root=root, timeout=timeout)


def test_matching_hooks_real():
    names = [n for n, _ in replay.matching_hooks(ROOT, "Bash")]
    assert names == ["block-unsafe-kill", "block-coordinator-edits", "rewrite-test-runs", "researcher-bash"]
    assert [n for n, _ in replay.matching_hooks(ROOT, "Monitor")] == names[:-1]
    assert replay.matching_hooks(ROOT, "Read") == []


@pytest.mark.parametrize("matcher", [None, "", "*"])
def test_matching_hooks_match_all(tmp_path, matcher):
    root = fake_root(tmp_path, "cat >/dev/null")
    entry: dict[str, object] = {"hooks": [{"type": "command", "command": 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/stub"'}]}
    if matcher is not None:
        entry["matcher"] = matcher
    (root / "hooks" / "hooks.json").write_text(json.dumps({"hooks": {"PreToolUse": [entry]}}))
    assert [n for n, _ in replay.matching_hooks(root, "Read")] == ["stub"]


def test_stub_refusal_from_telemetry(tmp_path):
    body = (
        "cat >/dev/null; printf '%s\\n' "
        '\'{"kind":"gate","hook":"stub","decision":"block","rule":"r1","target":"t"}\' '
        '>> "$SUPERLITE_HOME/events.jsonl"; exit 2'
    )
    out = run_stub(tmp_path, body)
    assert out.refused is True
    assert out.refusals == (Refusal("stub", "r1", "t"),)
    assert out.runs[0].exit == 2
    assert out.runs[0].crash is None


def test_env_allowlist(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "x")
    dump = tmp_path / "env.txt"
    body = f'cat >/dev/null; env > "{dump}"'
    run_stub(tmp_path, body)
    env = dict(line.split("=", 1) for line in dump.read_text().splitlines() if "=" in line)
    assert "GITHUB_TOKEN" not in env
    assert set(env) <= ALLOWED
    assert env["HOME"] != str(Path.home())
    assert env["CLAUDE_PLUGIN_ROOT"] == str(tmp_path / "fake")
    assert "SUPERLITE_FLEET_ROLE" not in env and "SUPERLITE_FLEET_WORKER" not in env
    run_stub(tmp_path, body, Fixture(tool="Bash", command="ls", role="implementer", worker="W1"))
    env = dict(line.split("=", 1) for line in dump.read_text().splitlines() if "=" in line)
    assert env["SUPERLITE_FLEET_ROLE"] == "implementer"
    assert env["SUPERLITE_FLEET_WORKER"] == "W1"
    assert set(env) <= ALLOWED


def test_state_dir_not_created(tmp_path):
    dump = tmp_path / "state.txt"
    body = (
        f'cat >/dev/null; {{ [ "$SUPERLITE_STATE_DIR" = "$PWD/.superlite" ] && echo same; '
        f'[ -e "$PWD/.superlite" ] && echo exists; [ -e "$PWD/.git" ] && echo git; }} > "{dump}"; true'
    )
    run_stub(tmp_path, body)
    assert dump.read_text().split() == ["same", "git"]


def test_relative_root_runs_hooks(tmp_path, monkeypatch):
    fake_root(tmp_path, "cat >/dev/null; exit 2")
    monkeypatch.chdir(tmp_path)
    out = replay.replay(Fixture(tool="Bash", command="ls"), root=Path("fake"))
    assert out.crash is None
    assert out.refused is True


def test_payload_cwd_is_hook_cwd(tmp_path):
    dump, pwd = tmp_path / "in.json", tmp_path / "pwd.txt"
    run_stub(tmp_path, f'cat > "{dump}"; pwd -P > "{pwd}"')
    assert json.loads(dump.read_bytes()).get("cwd") == pwd.read_text().rstrip("\n")


def test_inline_command_hook_runs(tmp_path):
    root = fake_root(tmp_path, "cat >/dev/null")
    deny = '{"hookSpecificOutput":{"permissionDecision":"deny"}}'
    hooks = [{"type": "command", "command": f"cat >/dev/null; echo '{deny}'"}]
    config = root / "hooks" / "hooks.json"
    data = json.loads(config.read_text())
    data["hooks"]["PreToolUse"].append({"matcher": "Bash", "hooks": hooks})
    config.write_text(json.dumps(data))
    out = replay.replay(Fixture(tool="Bash", command="ls"), root=root)
    assert out.refused is True
    assert [r.hook for r in out.runs] == ["stub", "hook1"]


def test_payload_non_ascii_raw(tmp_path):
    dump = tmp_path / "in.bin"
    fx = Fixture(tool="Bash", command="echo é", agent_type="superlite:researcher", agent_id="a1")
    run_stub(tmp_path, f'cat > "{dump}"', fx)
    raw = dump.read_bytes()
    assert "é".encode() in raw
    assert b"\\u00e9" not in raw
    p = json.loads(raw)
    assert p["session_id"] == "guard-replay"
    assert p["hook_event_name"] == "PreToolUse"
    assert p["tool_input"]["command"] == "echo é"
    assert p["agent_type"] == "superlite:researcher" and p["agent_id"] == "a1"
    run_stub(tmp_path, f'cat > "{dump}"')
    p = json.loads(dump.read_bytes())
    assert "agent_type" not in p and "agent_id" not in p


def test_ps_shim_finds_nothing(tmp_path):
    dump = tmp_path / "ps.txt"
    run_stub(tmp_path, f'cat >/dev/null; ps -o comm= -p 1 > "{dump}"')
    assert dump.read_text() == ""


def test_deny_json_refuses(tmp_path):
    j = '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"x"}}'
    out = run_stub(tmp_path, f"cat >/dev/null; echo '{j}'")
    assert out.refused is True


def test_crash_exit_code(tmp_path):
    out = run_stub(tmp_path, "cat >/dev/null; exit 1")
    assert out.crash == "stub: exit 1"
    assert out.refused is False


def test_crash_traceback(tmp_path):
    out = run_stub(tmp_path, "cat >/dev/null; echo 'Traceback (most recent call last):' >&2")
    assert out.crash == "stub: traceback"


def test_timeout_is_crash(tmp_path):
    out = run_stub(tmp_path, "sleep 5", timeout=0.5)
    assert out.crash == "stub: timeout"


def test_make_runner(tmp_path):
    out = replay.make_runner(ROOT)(Fixture(tool="Bash", command="ls"))
    assert out.refused is False and out.crash is None and out.refusals == ()


def test_real_hooks():
    out = replay.replay(Fixture(tool="Bash", command="pkill -f server"))
    assert out.refusals == (Refusal("block-unsafe-kill", "kill-pattern", "pkill -f server"),)
    fx = corpus.fixture_for("research-bash", None, None, "Bash", "touch probe.txt")
    assert replay.replay(fx).refusals == (
        Refusal("researcher-bash", "research-bash", "not on the allowlist: touch probe.txt"),
    )
    fx = corpus.fixture_for("worker-ps", "implementer", "W1", "Bash", "ps aux")
    assert [r.rule for r in replay.replay(fx).refusals] == ["worker-ps"]
    fx = corpus.fixture_for("worker-git", "implementer", "W1", "Bash", "git stash")
    assert [r.rule for r in replay.replay(fx).refusals] == ["worker-git"]
    out = replay.replay(Fixture(tool="Bash", command="ls"))
    assert out.refusals == () and out.crash is None
