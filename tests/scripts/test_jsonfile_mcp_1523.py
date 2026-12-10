"""fleet_mcp, mcp_check and fleet.write_gh_seal go through the shared jsonfile helpers (#1523)."""
from __future__ import annotations

import json
import sys

from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
from superlite.fleet import panes as _fleet_panes  # noqa: E402
import fleet  # noqa: E402
import fleet_mcp  # noqa: E402
import jsonfile  # noqa: E402
import mcp_check  # noqa: E402


def record(monkeypatch):
    calls = []
    real = jsonfile.write_atomic

    def rec(path, data, **kw):
        calls.append((str(path), data, kw))
        return real(path, data, **kw)

    monkeypatch.setattr(jsonfile, "write_atomic", rec)
    return calls


def test_fleet_mcp_load_and_write_config_use_helpers(tmp_path, monkeypatch):
    calls = record(monkeypatch)
    servers = {"docs": {"command": "npx"}}
    p = fleet_mcp.write_config(tmp_path, servers)
    body = json.dumps({"mcpServers": servers}, sort_keys=True, indent=2)
    assert p.read_text() == body + "\n"
    assert p.name.startswith("mcp-") and p.parent == tmp_path / "fleet"
    assert len(calls) == 1 and calls[0][1] == body + "\n" and calls[0][2] == {}
    assert [x.name for x in p.parent.iterdir()] == [p.name]
    seen = []
    monkeypatch.setattr(jsonfile, "read_object", lambda path, **kw: seen.append(str(path)) or {"k": 1})
    assert fleet_mcp._load(tmp_path / "x.json") == {"k": 1} and seen == [str(tmp_path / "x.json")]


def test_mcp_check_store_swallows_oserror(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise OSError("disk")

    monkeypatch.setattr(jsonfile, "write_atomic", boom)
    assert mcp_check._store(tmp_path / "c.json", {"a": 1}) is None


def test_mcp_check_store_writes_json(tmp_path):
    p = tmp_path / "d" / "c.json"
    mcp_check._store(p, {"a": 1})
    assert json.loads(p.read_text()) == {"a": 1}


def test_mcp_check_load_uses_read_object(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(jsonfile, "read_object", lambda path, **kw: seen.append(str(path)) or {"z": 2})
    assert mcp_check._load(tmp_path / "c.json") == {"z": 2} and seen == [str(tmp_path / "c.json")]


def test_write_gh_seal_uses_write_atomic_mkdir_false(tmp_path, monkeypatch):
    calls = record(monkeypatch)
    env = {"GH_TOKEN": "x"}
    monkeypatch.setattr(_fleet_panes, "gh_seal_env", lambda base: env)
    p = fleet.write_gh_seal(tmp_path, {})
    text = json.dumps({"env": env}, indent=2) + "\n"
    assert p == tmp_path / fleet.GH_SEAL_FILE and p.read_text() == text
    assert calls[0][1] == text and calls[0][2] == {"mkdir": False}
    import fleet_lead as fl  # noqa: PLC0415
    assert fl.write_gh_seal is fleet.write_gh_seal
