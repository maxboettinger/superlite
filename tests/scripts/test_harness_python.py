"""state.harness_key / harness_profile / run_entry_refusal and feedback.harness() (T3 harness profile)."""
import importlib.util
import sys
from pathlib import Path

import pytest

import _fixtures

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import state  # noqa: E402

VARS = ("SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_ROLE", "SUPERLITE_HARNESS", "CLAUDE_CODE_ENTRYPOINT",
        "T3CODE_THREAD_ID", "T3CODE_CLI_PATH", "CLAUDECODE")
CHILD = ("superlite: this T3 thread is a delegated child; superlite runs start only in a top-level T3 thread. "
         "Do the brief yourself.")
UNKNOWN = ("superlite: this T3 thread's identity is unknown (the T3 check failed or has not run yet); "
           "send any message to retry it, or run /clear.")


@pytest.fixture
def env(monkeypatch, tmp_path):
    for v in VARS:
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))

    def put(cache=None, tid="mcp:abc", **kw):
        monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "t3-code")
        if tid is not None:
            monkeypatch.setenv("T3CODE_THREAD_ID", tid)
        for k, v in kw.items():
            monkeypatch.setenv(k, v)
        if cache is not None:
            d = tmp_path / "harness"
            d.mkdir(exist_ok=True)
            (d / state.harness_key(tid or "")).write_bytes(cache.encode())
    return put


def feedback():
    spec = importlib.util.spec_from_file_location("feedback_t2", SCRIPTS / "feedback.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_key_examples():
    assert state.harness_key("mcp:170468a3-f63c") == "mcp_170468a3-f63c"
    assert (state.harness_key("thread:delegated-task:command%3Ax")
            == "thread_delegated-task_command_3Ax")


def test_key_cut_200():
    assert state.harness_key("a" * 250) == "a" * 200
    assert state.harness_key("") == ""


def test_profile_table(monkeypatch, tmp_path, env):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "w")
    monkeypatch.setenv("SUPERLITE_FLEET_ROLE", "lead")
    assert state.harness_profile() == "fleet-lead"
    monkeypatch.setenv("SUPERLITE_FLEET_ROLE", "x")
    assert state.harness_profile() == "fleet-worker"
    monkeypatch.delenv("SUPERLITE_FLEET_ROLE")
    assert state.harness_profile() == "fleet-worker"
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER")
    for word in ("t3", "t3-child", "t3-unknown"):
        monkeypatch.setenv("SUPERLITE_HARNESS", word)
        assert state.harness_profile() == word
    monkeypatch.setenv("SUPERLITE_HARNESS", "codex")
    assert state.harness_profile() == "claude-code"
    monkeypatch.delenv("SUPERLITE_HARNESS")
    assert state.harness_profile() == "claude-code"  # no entrypoint
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "cli")
    assert state.harness_profile() == "claude-code"
    env(tid="")  # empty thread id
    assert state.harness_profile() == "t3-unknown"
    env(cache="t3\n", tid="mcp:abc")
    assert state.harness_profile() == "t3"
    env(cache="t3-child\n", tid="mcp:abc")
    assert state.harness_profile() == "t3-child"


def test_cache_missing_unknown(env):
    env()
    assert state.harness_profile() == "t3-unknown"


def test_cache_crlf(env):
    env(cache="t3-child\r\n")
    assert state.harness_profile() == "t3-child"


def test_cache_other_text_unknown(env):
    env(cache="yes\n")
    assert state.harness_profile() == "t3-unknown"
    env(cache="t3-unknown\n")
    assert state.harness_profile() == "t3-unknown"


def test_python_never_writes_cache(env, tmp_path):
    env()
    state.harness_profile()
    assert not (tmp_path / "harness").exists()


def test_refusal_texts(env, monkeypatch):
    env(cache="t3-child\n")
    assert state.run_entry_refusal() == CHILD
    env(cache="x\n")
    assert state.run_entry_refusal() == UNKNOWN
    env(cache="t3\n")
    assert state.run_entry_refusal() is None
    monkeypatch.delenv("CLAUDE_CODE_ENTRYPOINT")
    assert state.run_entry_refusal() is None
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "w")
    assert state.run_entry_refusal() is None


def test_feedback_harness_t3(env):
    env(cache="t3\n")
    assert feedback().harness() == "t3"


def test_feedback_override_wins(env, monkeypatch):
    env(cache="t3\n", SUPERLITE_HARNESS="codex")
    assert feedback().harness() == "codex"


def test_feedback_claude_code(monkeypatch, env):
    monkeypatch.setenv("CLAUDECODE", "1")
    assert feedback().harness() == "claude-code"


def test_host_vars_scrub():
    # Load under a unique name: another test may already have a different `harness` in sys.modules.
    sys.modules.setdefault("harness", type(sys)("harness"))  # a colliding module, as in the full suite
    path = Path(__file__).resolve().parents[2] / "tests" / "e2e" / "harness.py"
    spec = importlib.util.spec_from_file_location("_e2e_harness_scrub", path)
    harness = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(harness)
    for v in ("T3CODE_THREAD_ID", "T3CODE_CLI_PATH"):
        assert v in _fixtures.HOST_VARS
        assert v in harness.SCRUB


PARITY_CASES = [
    {},
    {"SUPERLITE_FLEET_WORKER": "1"},
    {"SUPERLITE_FLEET_WORKER": "1", "SUPERLITE_FLEET_ROLE": "lead"},
    {"SUPERLITE_HARNESS": "t3-child"},
    {"SUPERLITE_HARNESS": "bogus"},
    {"CLAUDE_CODE_ENTRYPOINT": "t3-code", "T3CODE_THREAD_ID": ""},
    {"CLAUDE_CODE_ENTRYPOINT": "t3-code", "T3CODE_THREAD_ID": "mcp:abc", "cache": "t3\n"},
    {"CLAUDE_CODE_ENTRYPOINT": "t3-code", "T3CODE_THREAD_ID": "mcp:abc", "cache": "t3-child\r\n"},
    {"CLAUDE_CODE_ENTRYPOINT": "t3-code", "T3CODE_THREAD_ID": "mcp:abc", "cache": "junk\n"},
    {"CLAUDE_CODE_ENTRYPOINT": "t3-code", "T3CODE_THREAD_ID": "mcp:abc"},
    {"CLAUDE_CODE_ENTRYPOINT": "t3-code", "T3CODE_THREAD_ID": "thräd-日本-\U0001f600", "cache": "t3-child\n"},
    {"CLAUDE_CODE_ENTRYPOINT": "t3-code", "T3CODE_THREAD_ID": "é" * 150, "cache": "t3\n"},
]


@pytest.mark.parametrize("case", PARITY_CASES)
def test_shell_python_parity(case, monkeypatch, tmp_path):
    """The shell superlite_harness and state.harness_profile agree on one env table, non-ASCII thread ids included."""
    import os
    import subprocess
    for v in VARS:
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    case = dict(case)
    cache = case.pop("cache", None)
    for k, v in case.items():
        monkeypatch.setenv(k, v)
    if cache is not None:
        (tmp_path / "harness").mkdir()
        (tmp_path / "harness" / state.harness_key(case["T3CODE_THREAD_ID"])).write_bytes(cache.encode())
    hook = SCRIPTS.parents[2] / "hooks" / "superlite-state.sh"
    out = subprocess.run(["bash", "-c", f'. "{hook}"; superlite_harness; printf %s "$SL_HARNESS"'],
                         env=dict(os.environ), capture_output=True, check=True, timeout=20).stdout.decode()
    assert out == state.harness_profile()


def test_key_non_ascii_per_byte():
    assert state.harness_key("éa") == "__a"
    assert state.harness_key("é" * 150) == "_" * 200
