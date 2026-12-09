# tests/scripts/test_fleet_remote_tree_path_1648.py: the remote tree path comes from the remote_tree command, the host home from ssh (#1648)
import json, os, re, stat, subprocess, sys
import pytest
from _fixtures import FIXTURES
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import fleet_remote as fr  # noqa: E402

TREE = str(FIXTURES / "fleet" / "remote-tree")


@pytest.fixture
def env(tmp_path, monkeypatch):
    home = tmp_path / "home"; home.mkdir()
    th = tmp_path / "t"; th.mkdir()
    proj = tmp_path / "proj"; proj.mkdir()
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    monkeypatch.setenv("FAKE_TREE_HOME", str(th))
    monkeypatch.setenv("FAKE_TREE_LOG", str(tmp_path / "log"))
    (home / "machine.json").write_text(json.dumps({"remote_tree": [TREE]}))
    return type("E", (), {"th": th, "proj": proj, "log": tmp_path / "log", "tmp": tmp_path})


def verbs(env):
    return [json.loads(x)["argv"][0] for x in env.log.read_text().splitlines()]


def test_tree_path_pushes_then_drops(env):
    assert fr.tree_path("mxn", env.proj, "r/w3", "abc") == str(env.th / "r/w3")
    assert verbs(env) == ["list", "push", "drop"]
    assert not (env.th / "r/w3").exists()


def test_drop_failure_blocks(env, monkeypatch):
    monkeypatch.setenv("FAKE_TREE_DROP_FAIL", "disk error")
    with pytest.raises(fr.RemoteError, match="mxn: remote_tree drop: disk error"):
        fr.tree_path("mxn", env.proj, "r/w3", "abc")


def ssh(env, body, monkeypatch):
    f = env.tmp / "ssh"; f.write_text("#!/bin/sh\n" + body + "\n"); f.chmod(f.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("SUPERLITE_SSH", str(f))
    monkeypatch.setattr(fr.hc, "machines", lambda: [{"label": "mxn", "target": "u@mxn", "enabled": True}])
    return f


def test_host_home(env, monkeypatch):
    ssh(env, 'echo "$@" > "$0.args"; printf %s /home/u', monkeypatch)
    assert fr.host_home("mxn") == "/home/u"
    assert (env.tmp / "ssh.args").read_text().strip() == '-o BatchMode=yes -o ConnectTimeout=10 u@mxn printf %s "$HOME"'


def test_host_home_failure(env, monkeypatch):
    ssh(env, "echo denied >&2; exit 255", monkeypatch)
    with pytest.raises(fr.RemoteError, match="mxn: cannot read the host home: denied"):
        fr.host_home("mxn")


def test_remote_home_and_repo_name_deleted():
    import fleet_remote_worker as rw
    assert not hasattr(fr, "remote_home") and not hasattr(rw, "_repo_name")


def test_existing_tree_is_kept(env):
    (env.th / "r/w3").mkdir(parents=True); (env.th / "r/w3/edit.txt").write_text("uncollected\n")
    with pytest.raises(fr.RemoteError, match="tree r/w3 exists on mxn; sl fleet collect or drop it first"):
        fr.tree_path("mxn", env.proj, "r/w3", "abc")
    assert (env.th / "r/w3/edit.txt").read_text() == "uncollected\n" and "drop" not in verbs(env)


def test_tree_name_differs_per_state_folder_and_per_call(tmp_path):
    a, b = tmp_path / "proj" / ".superlite", tmp_path / "proj" / "state2"
    assert fr.tree_name(a, "W1").split("/")[0] != fr.tree_name(b, "W1").split("/")[0]
    first, second = fr.tree_name(a, "W1"), fr.tree_name(a, "W1")
    assert first != second  # a reset W counter must not share a tree name with an earlier spawn
    assert first.startswith("proj-") and re.fullmatch(r"W1-[0-9a-f]{6}", first.split("/")[1])
