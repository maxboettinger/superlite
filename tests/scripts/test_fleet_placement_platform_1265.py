# tests/scripts/test_fleet_placement_platform_1265.py
import json, subprocess, sys
from pathlib import Path
import pytest
from test_fleet_placement import env, workers  # noqa: F401 | env is a fixture
from test_fleet_placement_testcmd_1265 import _cmd, _two_boxes  # noqa: F401
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import fleet_placement as fp  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
FILE = "uv run pytest {files}"


def _os(monkeypatch, answer=("Linux", [])):
    """Stub the remote probe: answer is (os, missing); returns the recorded calls. This machine is Darwin."""
    calls = []

    def fake(label, words):
        calls.append((label, list(words)))
        return list(answer[1]), answer[0]
    monkeypatch.setattr(fp, "_probe_remote", fake, raising=False)
    monkeypatch.setattr(fp.platform, "system", lambda: "Darwin")
    return calls


@pytest.mark.parametrize("cfg, want", [
    ({}, None), ({"platform": None}, None), ({"platform": "Darwin"}, ("darwin",)), ({"platform": "macos"}, ("darwin",)),
    ({"platform": ["linux", "MacOS", "darwin"]}, ("darwin", "linux")),
])
def test_platforms(cfg, want):
    assert fp.platforms(cfg) == want


@pytest.mark.parametrize("val", ["", [], [""], 3, ["darwin", 1]])
def test_platforms_malformed(val):
    with pytest.raises(ValueError):
        fp.platforms({"platform": val})


def test_platform_skips_other_os(env, monkeypatch, capsys):
    _os(monkeypatch, ("Linux", []))
    _cmd(env.sd, {"test_file": FILE, "platform": "darwin"})
    workers(env, None, None, None)
    assert fp.choose(env.sd, "implementer", env.proj, now=1.0) is None
    assert ('placement: implementer worker skips box: test-cmd.json "platform" is darwin and the machine runs Linux (#1265)'
            in capsys.readouterr().err)


def test_platform_match_places(env, monkeypatch):
    _os(monkeypatch, ("Darwin", []))
    _cmd(env.sd, {"test_file": FILE, "platform": "darwin"})
    workers(env, None, None, None)
    assert fp.choose(env.sd, "implementer", env.proj, now=1.0) == "box"


def test_platform_without_words_still_probes(env, monkeypatch):
    calls = _os(monkeypatch, ("Linux", []))
    _cmd(env.sd, {"test": "./scripts/t.sh", "platform": "darwin"})
    workers(env, None, None, None)
    assert fp.choose(env.sd, "implementer", env.proj, now=1.0) is None
    assert calls == [("box", [])]


def test_platform_unknown_os_fails_closed(env, monkeypatch, capsys):
    _os(monkeypatch, ("", []))
    _cmd(env.sd, {"test": "uv x", "platform": "darwin"})
    workers(env, None, None, None)
    assert fp.choose(env.sd, "implementer", env.proj, now=1.0) is None
    assert "the machine runs an unknown OS" in capsys.readouterr().err


@pytest.mark.parametrize("role", ["implementer", "fixer", "package-reviewer"])
def test_platform_malformed_stays_local(env, monkeypatch, capsys, role):
    calls = _os(monkeypatch, ("Darwin", []))
    _cmd(env.sd, {"test": "uv x", "platform": 3})
    workers(env, None, None, None)
    assert fp.choose(env.sd, role, env.proj, now=1.0) is None
    assert fp.PLATFORM_LINE.format(role=role) in capsys.readouterr().err
    assert calls == []


@pytest.mark.parametrize("role", ["research", "final-reviewer"])
def test_platform_ignored_for_readers(env, monkeypatch, role):
    calls = _os(monkeypatch, ("Linux", []))
    _cmd(env.sd, {"test": "uv x", "platform": "darwin"})
    workers(env, None, None, None)
    assert fp.choose(env.sd, role, env.proj, now=1.0) == "box"
    assert calls == []


def test_hint_once_per_fresh_probe(env, monkeypatch, capsys):
    calls = _os(monkeypatch, ("Linux", []))
    _cmd(env.sd, {"test": "uv x"})
    workers(env, None, None, None)
    hint = ('placement: box runs Linux, this machine Darwin; a test command that needs Darwin sets '
            '"platform": "darwin" in test-cmd.json (#1265)')
    assert fp.choose(env.sd, "implementer", env.proj, now=1.0) == "box"
    assert hint in capsys.readouterr().err
    assert fp.choose(env.sd, "implementer", env.proj, now=1.0) == "box"
    assert "runs Linux" not in capsys.readouterr().err
    assert len(calls) == 1


def test_same_os_no_hint(env, monkeypatch, capsys):
    _os(monkeypatch, ("Darwin", []))
    _cmd(env.sd, {"test": "uv x"})
    workers(env, None, None, None)
    assert fp.choose(env.sd, "implementer", env.proj, now=1.0) == "box"
    assert "runs Darwin" not in capsys.readouterr().err


def test_cache_entry_without_os_reprobes(env, monkeypatch):
    calls = _os(monkeypatch, ("Linux", []))
    (env.sd / "probe.json").write_text(json.dumps({"box": {"words": ["uv"], "missing": [], "error": "", "at": 1.0}}))
    assert fp.probe(env.sd, "box", ["uv"], now=2.0) == ""
    assert len(calls) == 1
    assert json.loads((env.sd / "probe.json").read_text())["box"]["os"] == "Linux"


def test_fleet_md_and_config_md():
    fleet = (REPO / "docs" / "fleet.md").read_text(encoding="utf-8").splitlines()
    assert any(all(s in x for s in ("(#1265)", "probe.json", '"platform"')) for x in fleet)
    cfg = (REPO / "docs" / "config.md").read_text(encoding="utf-8").splitlines()
    assert any('"platform"' in x and "uname -s" in x for x in cfg)


def _linked_worktree(tmp_path, monkeypatch):
    """A main repo with one commit and a linked worktree of it; returns (main, worktree)."""
    for k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(k, raising=False)
    main, wt = tmp_path / "main", tmp_path / "wt"
    main.mkdir()
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    for args in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "x"], ["worktree", "add", "-q", "--detach", str(wt)]):
        subprocess.run([*git, *args], cwd=main, check=True, capture_output=True)
    return main, wt


def test_linked_worktree_follows_main_platform(env, monkeypatch, capsys, tmp_path):
    _os(monkeypatch, ("Linux", []))
    main, wt = _linked_worktree(tmp_path, monkeypatch)
    (main / ".superlite").mkdir()
    _cmd(main / ".superlite", {"test": "uv run pytest", "test_file": FILE, "platform": "darwin"})
    sd = wt / ".superlite"
    sd.mkdir()
    workers(type("E", (), {"sd": sd}), None, None, None)
    assert fp.choose(sd, "implementer", wt, now=1.0) is None
    assert 'test-cmd.json "platform" is darwin and the machine runs Linux (#1265)' in capsys.readouterr().err


def test_worktree_platform_only_file_wins(env, monkeypatch, tmp_path):
    _os(monkeypatch, ("Linux", []))
    main, wt = _linked_worktree(tmp_path, monkeypatch)
    (main / ".superlite").mkdir()
    _cmd(main / ".superlite", {"test": "uv run pytest", "test_file": FILE})
    sd = wt / ".superlite"
    sd.mkdir()
    _cmd(sd, {"platform": "darwin"})
    workers(type("E", (), {"sd": sd}), None, None, None)
    assert fp.choose(sd, "implementer", wt, now=1.0) is None


def test_seed_without_platform_takes_main(env, monkeypatch, tmp_path):
    calls = _os(monkeypatch, ("Linux", []))
    main, wt = _linked_worktree(tmp_path, monkeypatch)
    (main / ".superlite").mkdir()
    _cmd(main / ".superlite", {"test": "other x", "test_file": "other {files}", "platform": "darwin"})
    sd = wt / ".superlite"
    sd.mkdir()
    _cmd(sd, {"test_file": FILE})
    workers(type("E", (), {"sd": sd}), None, None, None)
    assert fp.choose(sd, "implementer", wt, now=1.0) is None
    assert calls and all(words == ["uv"] for _label, words in calls)
