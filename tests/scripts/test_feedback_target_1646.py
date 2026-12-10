"""feedback_target: named feedback targets and their resolution (#1646)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))
import feedback_target as ft  # noqa: E402

EXAMPLE = '{"targets": {"max-core": {"repo": "o/max-core", "commands": ["council"]}}}'


def test_bad_repo_refused():
    with pytest.raises(ft.TargetError):
        ft.parse_targets('{"targets": {"a": {"repo": "no-slash"}}}')


def test_path_glob():
    targets = {"tools": ft.Target("tools", "o/tools", (), ("~/src/tools/**",))}
    assert ft.resolve("~/src/tools/hooks/x.sh", targets, "o/s").name == "tools"


def test_parse_example():
    assert ft.parse_targets(EXAMPLE) == {"max-core": ft.Target("max-core", "o/max-core", ("council",), ())}


def test_resolve_command_alias():
    got = ft.resolve("council", ft.parse_targets(EXAMPLE), "o/superlite")
    assert got == ft.Target("max-core", "o/max-core", ("council",), ())


def test_default_superlite():
    assert ft.resolve(None, {}, "o/superlite") == ft.Target("superlite", "o/superlite")


def test_unknown_names_known():
    with pytest.raises(ft.TargetError) as e:
        ft.resolve("nope", {"a": ft.Target("a", "o/a")}, "o/s")
    assert "unknown feedback target nope" in str(e.value)
    assert "a" in str(e.value)


def test_missing_file_empty(tmp_path):
    assert ft.load_targets(tmp_path) == {}


def test_bad_file_warns(tmp_path, capsys):
    (tmp_path / "feedback-targets.json").write_text("{")
    assert ft.load_targets(tmp_path) == {}
    assert f"feedback: ignoring {tmp_path / 'feedback-targets.json'}:" in capsys.readouterr().err


def test_no_default_repo():
    with pytest.raises(ft.TargetError):
        ft.resolve(None, {}, None)


def test_none_key_returns_configured_superlite():
    configured = {"superlite": ft.Target("superlite", "o/own")}
    assert ft.resolve(None, configured, "o/superlite") == ft.Target("superlite", "o/own")
    assert ft.resolve(None, configured, None) == ft.Target("superlite", "o/own")


def test_none_key_other_targets_no_default():
    with pytest.raises(ft.TargetError):
        ft.resolve(None, {"a": ft.Target("a", "o/a")}, None)


def test_read_targets_names_file_and_error(tmp_path):
    (tmp_path / "feedback-targets.json").write_text("{", encoding="utf-8")
    with pytest.raises(ft.TargetError) as e:
        ft.read_targets(tmp_path)
    assert "feedback-targets.json" in str(e.value) and "not valid JSON" in str(e.value)
    assert ft.read_targets(tmp_path / "none") == {}


def test_deeply_nested_json_is_a_target_error():
    with pytest.raises(ft.TargetError):
        ft.parse_targets("[" * 100000 + "]" * 100000)  # 5000 parses on Python 3.12
