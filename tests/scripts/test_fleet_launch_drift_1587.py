"""fleet_waits finds recorded launch flags a pane's live claude lacks (#1587)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills/subagent-driven-development/scripts"))
import fleet_waits  # noqa: E402

REC = ["--agent", "superlite:researcher", "--model", "sonnet", "--strict-mcp-config", "--resume", "s0"]


def test_missing_in_order():
    assert fleet_waits.missing_flags(REC, "claude --resume s1") == ["--agent", "--model", "--strict-mcp-config"]
    assert fleet_waits.missing_flags(["--a", "x", "--a", "y"], "claude") == ["--a"]


def test_equals_forms_match():
    assert fleet_waits.missing_flags(["--agent", "x", "--model=sonnet"], "claude --agent x --model sonnet --resume s1") == []
    assert fleet_waits.missing_flags(["--model", "sonnet"], "claude --model=claude-sonnet-5-5") == []


def test_value_like_flag_word_ignored():
    assert fleet_waits.missing_flags(["--allowedTools", "Bash(git log *)"], "claude --allowedTools x") == []


def test_resume_and_double_dash_ignored():
    assert fleet_waits.missing_flags(["--resume", "s", "--"], "claude") == []


def test_claude_args_nearest():
    procs = [(11, 10, 5, "claude --resume s1"), (12, 11, 5, "claude --x")]
    assert fleet_waits.claude_args(10, procs) == "claude --resume s1"
    assert fleet_waits.claude_args(10, [(11, 10, 5, "/Users/u/.local/bin/claude --a")]) == "/Users/u/.local/bin/claude --a"
    assert fleet_waits.claude_args(10, [(11, 10, 5, "claude-helper --a"), (12, 10, 5, "node claude")]) is None


def test_claude_args_none():
    assert fleet_waits.claude_args(10, [(11, 10, 5, "zsh -c sleep 1")]) is None
    assert fleet_waits.claude_args(10, [(21, 20, 5, "claude --x")]) is None


def _info(monkeypatch, shell_pid="10"):
    monkeypatch.setattr(fleet_waits.hc, "call", lambda args, *a, **k: {"process_info": {"shell_pid": shell_pid}})


def test_drift_found(monkeypatch):
    _info(monkeypatch)
    assert fleet_waits.launch_drift("w1:p2", ["--agent", "a", "--model", "m"], [(11, 10, 5, "claude --resume s1")]) == ["--agent", "--model"]


def test_drift_clean(monkeypatch):
    _info(monkeypatch)
    assert fleet_waits.launch_drift("w1:p2", ["--agent", "a"], [(11, 10, 5, "claude --agent a --resume s1")]) == []


def test_no_claude_is_none(monkeypatch):
    _info(monkeypatch)
    assert fleet_waits.launch_drift("w1:p2", ["--agent", "a"], [(11, 10, 5, "zsh")]) is None


def test_no_flags_is_none(monkeypatch):
    _info(monkeypatch)
    assert fleet_waits.launch_drift("w1:p2", [], [(11, 10, 5, "claude")]) is None


def test_herdr_error_is_none(monkeypatch):
    def boom(*a, **k):
        raise fleet_waits.hc.HerdrError("timeout", "x")
    monkeypatch.setattr(fleet_waits.hc, "call", boom)
    assert fleet_waits.launch_drift("w1:p2", ["--a"], [(11, 10, 5, "claude")]) is None


def test_bad_shell_pid_is_none(monkeypatch):
    _info(monkeypatch, "x")
    assert fleet_waits.launch_drift("w1:p2", ["--a"], [(11, 10, 5, "claude")]) is None


def test_ps_called_once_when_procs_none(monkeypatch):
    _info(monkeypatch)
    n = []
    monkeypatch.setattr(fleet_waits, "_ps", lambda: n.append(1) or [(11, 10, 5, "claude --resume s1")])
    assert fleet_waits.launch_drift("w1:p2", ["--a"]) == ["--a"] and n == [1]


def test_no_resume_is_unknown(monkeypatch):
    _info(monkeypatch)
    assert fleet_waits.launch_drift("w1:p2", ["--agent", "a"], [(11, 10, 5, "claude")]) is None


def test_normal_launch_without_resume_is_clean(monkeypatch):
    _info(monkeypatch)
    assert fleet_waits.launch_drift("w1:p2", ["--agent", "a", "--model", "m"], [(11, 10, 5, "claude --agent a --model m")]) == []


def test_resume_equals_form(monkeypatch):
    _info(monkeypatch)
    assert fleet_waits.launch_drift("w1:p2", ["--agent", "a"], [(11, 10, 5, "claude --resume=s1")]) == ["--agent"]
