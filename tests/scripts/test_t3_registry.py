# tests/scripts/test_t3_registry.py
from __future__ import annotations

import json
import re
import sys

import pytest
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
from superlite.fleet import panes as _fleet_panes  # noqa: E402
import fleet  # noqa: E402
import fleet_roles  # noqa: E402
import routing  # noqa: E402
import t3_registry as reg  # noqa: E402

N = "0123456789abcdef"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    return tmp_path


def _write(n=N, role="implementer"):
    return reg.write(n, {"SUPERLITE_FLEET_WORKER": "W1"}, ["--agent", "superlite:implementer"],
                     {"instance": "claudeAgent_c1", "account": "claude1", "project": "proj-1",
                      "state_dir": "/r/.superlite", "role": role, "wid": "W1"})


def test_root(home):
    assert reg.root() == home / "harness" / "workers"


def test_new_nonce_shape():
    a, b = reg.new_nonce(), reg.new_nonce()
    assert re.fullmatch(r"[0-9a-f]{16}", a) and a != b


def test_title_and_nonce():
    t = reg.title("sl-superlite-wt-w1", "implementer", N)
    assert t == "sl-superlite-wt-w1 implementer " + N
    assert reg.TITLE_RE.match(t)
    assert not reg.TITLE_RE.match("sl-a-w1 Writer " + N)
    assert not reg.TITLE_RE.match("sl-a-w1 writer " + N[:15])
    assert reg.nonce_from_title("sl-a-w1 writer " + N) == N
    assert reg.nonce_from_title("Fix the login bug") is None


def test_write_files():
    d = reg.write(N, {"SUPERLITE_FLEET_WORKER": "W1", "CLAUDE_CONFIG_DIR": "/c"}, ["--agent", "superlite:writer"], {"wid": "W1"})
    assert d == reg.root() / N
    assert (d / "env").read_bytes() == b"SUPERLITE_FLEET_WORKER=W1\0"
    assert (d / "argv").read_bytes() == b"--agent\0superlite:writer\0"
    assert json.loads((d / "meta").read_text()) == {"wid": "W1"}


def test_write_refuses_unknown():
    with pytest.raises(ValueError, match="EVIL"):
        reg.write(N, {"EVIL": "1"}, [], {})
    with pytest.raises(ValueError, match="--dangerously-skip-permissions"):
        reg.write(N, {}, ["--agent", "x", "--dangerously-skip-permissions"], {})
    assert not (reg.root() / N).exists()


def test_write_value_is_not_a_flag():
    d = reg.write(N, {}, ["--agent", "--weird", "--add-dir", "--x"], {})
    assert (d / "argv").read_bytes().startswith(b"--agent\0--weird\0")


def test_bind_noclobber():
    _write()
    assert reg.thread_of(N) is None
    assert reg.bind(N, "thr-1") is True
    assert reg.bind(N, "thr-2") is False
    assert reg.thread_of(N) == "thr-1"
    assert reg.bind(N, "thr-1") is True


def test_bind_writes_by_thread():
    _write()
    f = reg.root() / "by-thread" / "mcp_thr-1"
    assert not f.exists()
    reg.bind(N, "mcp:thr-1")
    assert f.read_text().strip() == N


def test_retire():
    _write()
    assert reg.retired(N) is False
    reg.retire(N)
    assert reg.retired(N) is True
    reg.bind(N, "thr-1")
    assert reg.entries() == [{"nonce": N, "thread": "thr-1", "retired": True,
                              "meta": {"instance": "claudeAgent_c1", "account": "claude1", "project": "proj-1",
                                       "state_dir": "/r/.superlite", "role": "implementer", "wid": "W1"}}]


def test_entries_empty():
    assert reg.entries() == []


def test_strip_argv():
    argv = ["--agent", "superlite:implementer", "--model", "sonnet", "--effort", "high", "--strict-mcp-config",
            "--append-system-prompt", "note"]
    assert reg.strip_argv(argv) == ["--agent", "superlite:implementer", "--strict-mcp-config"]


def _flags(argv):
    return {a for a in argv if a.startswith("--")}


def test_allowlists_equal_spawn_constants(tmp_path, monkeypatch):
    cfg = routing.load_cfg()
    argvs = [fleet_roles.launch(r, None, cfg, output="/o/out.md")["argv"] for r in fleet_roles.ROLES]
    argvs.append(fleet_roles.launch("research", None, cfg, web=True)["argv"])
    argvs.append(fleet_roles.launch("research", None, cfg, output="/o/out.md", web=True)["argv"])
    argvs.append(fleet_roles.launch("implementer", "haiku", cfg)["argv"])
    flags = set().union(*map(_flags, argvs)) | set(fleet.LEAN_FLAGS) | {"--mcp-config", "--add-dir", "--allowedTools"}
    assert reg.ARGV_FLAGS == frozenset(flags - set(reg.STRIPPED_FLAGS))
    assert set(reg.STRIPPED_FLAGS) == {"--model", "--effort", "--settings", "--plugin-dir", "--append-system-prompt"}

    monkeypatch.setattr(_fleet_panes, "root_session", lambda base: "sess-1")
    base = {k: "x" for k in fleet.PASS_THROUGH}
    keys = set(fleet.worker_env(tmp_path, "W1", "superlite:implementer", "/c", base))
    assert "CLAUDE_CONFIG_DIR" in keys
    for role in fleet_roles.ROLES:
        keys |= set(fleet_roles.env(role))
    keys |= {"CLAUDE_CODE_PROMPT_CACHE_TTL", "SUPERLITE_FLEET_MCP_NOTE"}
    assert reg.ENV_KEYS == frozenset(keys - {"CLAUDE_CONFIG_DIR"})


def test_bind_never_exposes_empty_thread_file(monkeypatch):
    _write()
    seen: list[str] = []
    real = reg.os.link

    def spy(src, dst, *a, **k):
        seen.append(open(src).read())
        return real(src, dst, *a, **k)

    monkeypatch.setattr(reg.os, "link", spy)
    assert reg.bind(N, "thr-1") is True
    assert seen == ["thr-1"]
    assert sorted(p.name for p in (reg.root() / N).iterdir()) == ["argv", "env", "meta", "thread"]


def test_bind_after_empty_leftover_file():
    _write()
    (reg.root() / N / "thread").write_text("")
    assert reg.thread_of(N) is None
    assert reg.bind(N, "thr-1") is True
    assert reg.thread_of(N) == "thr-1"
