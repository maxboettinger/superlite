"""ship_tool (#1648): the configured ship tool name comes from SUPERLITE_SHIP_TOOL or <home>/machine.json."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))
import ship_tool  # noqa: E402


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    monkeypatch.delenv("SUPERLITE_SHIP_TOOL", raising=False)
    return tmp_path


def test_env_wins(home, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "maxapp")
    assert ship_tool.name() == "maxapp"


def test_machine_json(home):
    (home / "machine.json").write_text('{"ship_tool": "acme"}', encoding="utf-8")
    assert ship_tool.name() == "acme"


def test_invalid_name_ignored(home, capsys):
    (home / "machine.json").write_text('{"ship_tool": "a b"}', encoding="utf-8")
    assert ship_tool.name() is None
    assert capsys.readouterr().err == "superlite: ignoring ship_tool a b: not a command name\n"


def test_empty_env_is_unset(home, monkeypatch):
    (home / "machine.json").write_text('{"ship_tool": "acme"}', encoding="utf-8")
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "")
    assert ship_tool.name() is None


def test_no_config(home):
    assert ship_tool.name() is None


def test_valid():
    assert ship_tool.valid("maxapp")
    assert not ship_tool.valid("../x")
    assert not ship_tool.valid("a b")
    assert not ship_tool.valid("")


def test_missing(home):
    assert ship_tool.missing("ship") == (
        f'no ship tool configured for ship: set "ship_tool" in {home}/machine.json or SUPERLITE_SHIP_TOOL (docs/config.md)')


def test_invalid_name_warns_once_per_process(home, capsys, monkeypatch):
    monkeypatch.setattr(ship_tool, "_WARNED", set())
    (home / "machine.json").write_text('{"ship_tool": "a b"}', encoding="utf-8")
    for _ in range(3):
        assert ship_tool.name() is None
    assert capsys.readouterr().err.count("ignoring ship_tool") == 1
