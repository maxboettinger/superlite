"""Remote workers: placement on other machines, worker scripts and cleanup."""
import contextlib
import hashlib
import json
import os
import pytest
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from _fixtures import FIXTURES
from helpers import make_plan, SCRIPTS
from helpers.fleet import (
    BRIEF, BUILT, built, git as cgit, commit, done, entries, env, FakeHerdr, FIXED, fixed, fixer,
    fleet_remote_worker_world, frc, fs, git, host_snapshot, NAME, FLEET_REMOTE_RECHECKPOINT_PLAN as PLAN, plan_for,
    record, REF, report, Routed, TREE, worker,
)

from unit.fleet_support import files_of, pushes, show, start_files, started

from superlite.backends import herdr as herdr_client
from superlite.core import accounts
from superlite.fleet import (
    cli as fleet, io as fleet_io, panes as fleet_panes, placement as fleet_placement, remote as fleet_remote,
    remote_account as fleet_remote_account, remote_collect as fleet_remote_collect,
    remote_shell as fleet_remote_shell, remote_worker as fleet_remote_worker, roles as fleet_roles,
    state as fleet_state, wire as fleet_wire,
)
from superlite.gitops import trees


# --- fleet_remote ---------------------------------------------------------------------------------------------------

TREE_REMOTE = str(FIXTURES / "fleet" / "remote-tree")


@pytest.fixture
def env_remote(tmp_path, monkeypatch):
    home = tmp_path / "home"; home.mkdir()
    th = tmp_path / "trees"; th.mkdir()
    proj = tmp_path / "proj"; sd = proj / ".superlite"; sd.mkdir(parents=True)
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    monkeypatch.setenv("FAKE_TREE_HOME", str(th))
    monkeypatch.setenv("FAKE_TREE_LOG", str(tmp_path / "log"))
    (home / "machine.json").write_text(json.dumps({"remote_tree": [TREE_REMOTE]}))
    monkeypatch.chdir(proj)
    return type("E", (), {"home": home, "trees": th, "proj": proj, "sd": sd, "log": tmp_path / "log"})


def calls(e):
    return [json.loads(x) for x in e.log.read_text().splitlines()] if e.log.exists() else []


def test_tree_argv(env_remote):
    assert fleet_remote.tree_argv() == [TREE_REMOTE]
    (env_remote.home / "machine.json").write_text(json.dumps({"remote_tree": "x"}))
    assert fleet_remote.tree_argv() is None
    (env_remote.home / "machine.json").write_text(json.dumps({"remote_tree": [1]}))
    assert fleet_remote.tree_argv() is None
    (env_remote.home / "machine.json").write_text(json.dumps({"room": 1}))
    assert fleet_remote.tree_argv() is None
    (env_remote.home / "machine.json").unlink()
    assert fleet_remote.tree_argv() is None


def test_target_and_check(monkeypatch):
    rows = [{"label": "box", "enabled": True}, {"label": "off", "enabled": False}]
    monkeypatch.setattr(herdr_client, "machines", lambda: rows, raising=False)
    assert fleet_remote.target("box") == "box"
    for bad in ("off", "nope"):
        with pytest.raises(fleet_remote.RemoteError, match=f"no enabled Herdr machine {bad} "):
            fleet_remote.target(bad)
    st = {"v": "reachable"}
    monkeypatch.setattr(herdr_client, "machine_status", lambda label, timeout_ms=10000: st["v"], raising=False)
    assert fleet_remote.check("box") == ""
    st["v"] = "unreachable: ssh: connect to host box port 22: Connection refused"
    assert fleet_remote.check("box") == st["v"]

    def boom(label, timeout_ms=10000): raise herdr_client.HerdrError("exit", "timeout")
    monkeypatch.setattr(herdr_client, "machine_status", boom, raising=False)
    assert fleet_remote.check("box") == "herdr machine status failed: timeout"


def test_push_read_drop(env_remote):
    (env_remote.proj / ".superlite" / "briefs").mkdir()
    (env_remote.proj / ".superlite" / "briefs" / "r.md").write_text("hi")
    out = fleet_remote.push("box", str(env_remote.proj), "proj/W3", "abc123", [".superlite/briefs/r.md"])
    assert out == str(env_remote.trees / "proj/W3")
    c = calls(env_remote)[0]
    assert c["argv"] == ["push", "--host", "box", "--name", "proj/W3", "--base", "abc123", "--file", ".superlite/briefs/r.md", "--timeout", "120"]
    assert Path(c["cwd"]).resolve() == env_remote.proj.resolve()
    assert (env_remote.trees / "proj/W3/.superlite/briefs/r.md").read_text() == "hi"
    f = env_remote.trees / "proj/W3/x.txt"; f.write_bytes(b"0123456789abc")
    assert fleet_remote.read("box", str(f), 10) == b"abc"
    assert fleet_remote.read("box", str(f) + "z") == b""
    assert fleet_remote.drop("box", str(env_remote.proj), "proj/W3") is True
    assert fleet_remote.drop("box", str(env_remote.proj), "proj/W3") is False


def test_push_errors(env_remote, monkeypatch):
    with pytest.raises(fleet_remote.RemoteError, match="down unreachable: cannot reach down"):
        fleet_remote.push("down", str(env_remote.proj), "n", None, [])
    with pytest.raises(fleet_remote.RemoteError, match="down unreachable"):
        fleet_remote.read("down", "/x")
    with pytest.raises(fleet_remote.RemoteError, match=r"box: remote_tree push: usage"):
        monkeypatch.setenv("SUPERLITE_HOME", str(env_remote.home))
        (env_remote.home / "machine.json").write_text(json.dumps({"remote_tree": [sys.executable, "-c", "import sys;sys.stderr.write('a\\nusage\\n');sys.exit(2)"]}))
        fleet_remote.push("box", str(env_remote.proj), "n", None, [])
    (env_remote.home / "machine.json").write_text("{}")
    with pytest.raises(fleet_remote.RemoteError, match="no remote_tree command in .*machine.json"):
        fleet_remote.push("box", str(env_remote.proj), "n", None, [])
    (env_remote.home / "machine.json").write_text(json.dumps({"remote_tree": [TREE_REMOTE]}))
    monkeypatch.setenv("FAKE_TREE_SLEEP", "30")
    with pytest.raises(fleet_remote.RemoteError, match="box: remote_tree push timed out after 11 s"):
        fleet_remote.push("box", str(env_remote.proj), "n", None, [], timeout_s=1)


def test_tree_name(tmp_path):
    import hashlib

    def h(path):
        return hashlib.sha256(str(Path(path).resolve()).encode()).hexdigest()[:6]

    assert re.fullmatch(rf"superlite-fleet-remote-919-{h('/u/x/superlite-fleet-remote-919/.superlite')}/W3-[0-9a-f]{{6}}", fleet_remote.tree_name(Path("/u/x/superlite-fleet-remote-919/.superlite"), "W3"))
    assert re.fullmatch(rf"my-run-{h('/u/x/my run/.superlite')}/W3-[0-9a-f]{{6}}", fleet_remote.tree_name(Path("/u/x/my run/.superlite"), "W3"))
    a, b = fleet_remote.tree_name(Path("/u/a/app/.superlite"), "W1"), fleet_remote.tree_name(Path("/u/b/app/.superlite"), "W1")
    assert a != b and a.startswith("app-") and b.startswith("app-")


def test_plugin(env_remote, monkeypatch):
    sl = env_remote.proj.parent / "sl"; sl.mkdir()
    genv = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    for c in (["init", "-q"], ["-c", "user.name=a", "-c", "user.email=a@b", "commit", "-q", "--allow-empty", "-m", "x"]):
        subprocess.run(["git", "-C", str(sl), *c], check=True, env=genv)
    sha = subprocess.run(["git", "-C", str(sl), "rev-parse", "HEAD"], capture_output=True, text=True, env=genv).stdout.strip()
    monkeypatch.delenv("GIT_DIR", raising=False)
    assert fleet_remote.plugin("box", str(sl)) == str(env_remote.trees / "plugin" / sha[:12])
    assert calls(env_remote)[0]["argv"][:6] == ["push", "--host", "box", "--name", "plugin/" + sha[:12], "--base"]
    assert calls(env_remote)[0]["argv"][6] == sha


def test_mapper():
    m = fleet_remote.mapper([("/u/proj", "/h/W3"), ("/u/proj/.superlite", "/h/W3/.superlite"), ("/u/sl", "/h/plugin/abc")])
    assert m("cd /u/proj; cat /u/proj/.superlite/b.md; /u/sl/x") == "cd /h/W3; cat /h/W3/.superlite/b.md; /h/plugin/abc/x"
    assert m("/u/project") == "/u/project"
    assert m("/u/proj.bak") == "/u/proj.bak"
    assert m("see /u/proj. Then /u/sl, ok") == "see /h/W3. Then /h/plugin/abc, ok"


def line(wid, tr, t=1):
    return json.dumps({"ev": "stop", "t": t, "agent_id": wid, "transcript": tr, "last": "x"}) + "\n"


@pytest.fixture
def synced(env_remote):
    tree = env_remote.trees / "proj" / "W3"; (tree / ".superlite").mkdir(parents=True)
    tr = env_remote.trees / "s.jsonl"; tr.write_text("one\n")
    (env_remote.sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {"W3": {"remote": {"label": "box", "tree": str(tree), "sd": str(tree / ".superlite"), "name": "proj/W3", "plugin": "", "offset": 0, "tr": {}}}}}))
    env_remote.metrics = tree / ".superlite" / "metrics.jsonl"; env_remote.tr = tr
    return env_remote


def mirrored(e):
    p = e.sd / "remote" / "W3" / "metrics.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def test_sync_basic_and_other_worker(synced):
    e = synced
    e.metrics.write_text(line("W3", str(e.tr)) + line("W4", str(e.tr)))
    assert fleet_remote.sync(e.sd, "W3") == 1
    got = mirrored(e)
    assert [g["agent_id"] for g in got] == ["W3"]
    assert got[0]["transcript"] == str(e.sd / "remote" / "W3" / "s.jsonl")
    assert (e.sd / "remote" / "W3" / "s.jsonl").read_text() == "one\n"
    assert fleet_remote.sync(e.sd, "W3") == 0


def test_sync_other_worker(synced):
    e = synced
    e.metrics.write_text(line("W4", str(e.tr)) + line("W44", str(e.tr)))
    assert fleet_remote.sync(e.sd, "W3") == 0
    assert mirrored(e) == []
    assert not (e.sd / "remote" / "W3" / "s.jsonl").exists()


def test_sync_partial_line(synced):
    e = synced
    full = line("W3", str(e.tr))
    e.metrics.write_text(full[:-1])
    assert fleet_remote.sync(e.sd, "W3") == 0 and mirrored(e) == []
    e.metrics.write_text(full)
    assert fleet_remote.sync(e.sd, "W3") == 1 and len(mirrored(e)) == 1


def test_sync_transcript_by_offset(synced):
    e = synced
    e.metrics.write_text(line("W3", str(e.tr)))
    fleet_remote.sync(e.sd, "W3")
    e.tr.write_text("one\ntwo\n")
    e.metrics.write_text(line("W3", str(e.tr)) + line("W3", str(e.tr), 2) + line("W3", str(e.tr), 3))
    assert fleet_remote.sync(e.sd, "W3") == 2
    assert (e.sd / "remote" / "W3" / "s.jsonl").read_text() == "one\ntwo\n"
    assert json.loads((e.sd / "fleet.json").read_text())["workers"]["W3"]["remote"]["tr"] == {str(e.tr): 8}


def test_sync_down(synced):
    e = synced
    e.metrics.write_text(line("W3", str(e.tr)))
    rec = json.loads((e.sd / "fleet.json").read_text())
    rec["workers"]["W3"]["remote"]["label"] = "down"
    (e.sd / "fleet.json").write_text(json.dumps(rec))
    assert fleet_remote.sync(e.sd, "W3") == -1
    assert json.loads((e.sd / "fleet.json").read_text())["workers"]["W3"]["remote"]["offset"] == 0


def test_sync_reads_outside_the_lock(synced, monkeypatch):
    e = synced
    e.metrics.write_text(line("W3", str(e.tr)))
    monkeypatch.setenv("FAKE_TREE_SLEEP", "1.5")
    t = threading.Thread(target=fleet_remote.sync, args=(e.sd, "W3"))
    t.start()
    for _ in range(100):
        if calls(e):
            break
        time.sleep(0.02)
    t0 = time.monotonic()
    with fleet_state.locked(e.sd):
        waited = time.monotonic() - t0
    t.join()
    assert waited < 0.75
    assert len(mirrored(e)) == 1


def test_sync_concurrent_appends_once(synced, monkeypatch):
    e = synced
    e.metrics.write_text(line("W3", str(e.tr)))
    monkeypatch.setenv("FAKE_TREE_SLEEP", "0.3")
    res = []
    ts = [threading.Thread(target=lambda: res.append(fleet_remote.sync(e.sd, "W3"))) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(res) == [0, 1]
    assert len(mirrored(e)) == 1
    assert (e.sd / "remote" / "W3" / "s.jsonl").read_text() == "one\n"
    assert json.loads((e.sd / "fleet.json").read_text())["workers"]["W3"]["remote"]["tr"] == {str(e.tr): 4}


@pytest.mark.parametrize("exc", [subprocess.TimeoutExpired("git", 30), FileNotFoundError("git")])
def test_plugin_git_failure_is_remote_error(env_remote, monkeypatch, exc):
    def boom(*a, **k):
        raise exc
    monkeypatch.setattr(fleet_remote.subprocess, "run", boom)
    with pytest.raises(fleet_remote.RemoteError, match="git rev-parse"):
        fleet_remote.plugin("box", str(env_remote.proj))


# --- fleet_remote_account -------------------------------------------------------------------------------------------

ENV = {"HOME": "/Users/u"}


def fake(monkeypatch, result, seen=None):
    def choose(sd, model, env, avoid=None, lead=False):
        if seen is not None:
            seen.append((sd, model, env))
        return result
    monkeypatch.setattr(fleet_panes, "choose_account", choose)


def test_maps_folder_to_remote_home(monkeypatch, tmp_path):
    seen = []
    fake(monkeypatch, ("claude2", "/Users/u/.claude-account2", "claude2"), seen)
    assert fleet_remote_worker.pick(tmp_path, "box", "sonnet", ENV, "/home/u", "/Users/u") == ("claude2@box", "/home/u/.claude-account2")
    assert seen == [(tmp_path, "sonnet", ENV)]


def test_default_dir(monkeypatch, tmp_path):
    fake(monkeypatch, ("claude1", "/Users/u/.claude", "claude1"))
    assert fleet_remote_worker.pick(tmp_path, "box", "sonnet", ENV, "/home/u", "/Users/u") == ("claude1@box", None)


def test_outside_home(monkeypatch, tmp_path, capsys):
    fake(monkeypatch, ("claude2", "/opt/c", "claude2"))
    with pytest.raises(SystemExit) as e:
        fleet_remote_worker.pick(tmp_path, "box", "sonnet", ENV, "/home/u", "/Users/u")
    assert e.value.code == 3
    assert "BLOCKED: fleet spawn: machine box: account claude2 folder /opt/c is outside /Users/u" in capsys.readouterr().out


def test_local_home_default(monkeypatch, tmp_path):
    fake(monkeypatch, ("claude2", str(Path.home() / ".claude-account2"), "claude2"))
    assert fleet_remote_worker.pick(tmp_path, "box", "sonnet", {"HOME": str(Path.home())}, "/home/u") == ("claude2@box", "/home/u/.claude-account2")


def test_pick_counts_remote_live(monkeypatch, tmp_path):
    # the real choose_account counts a ready remote worker like a local one
    from superlite.core import accounts as ac
    from superlite.backends import herdr as hc
    monkeypatch.setattr(ac, "read_usage", lambda env: {"accounts": [
        {"name": "claude1", "weekly_all": {"percent": 10}, "session": {"percent": 10}},
        {"name": "claude2", "weekly_all": {"percent": 10}, "session": {"percent": 10}}]})
    monkeypatch.setattr(ac, "read_listing", lambda env: {"accounts": []})
    monkeypatch.setattr(hc, "agents", lambda: [])
    seen = {}

    def pick_account(usage, allowed, running, model, alias):
        seen.update(running)
        return "claude1"
    monkeypatch.setattr(ac, "pick_account", pick_account)
    monkeypatch.setattr(ac, "account_dir", lambda *a, **k: "/Users/u/.claude")
    data = {"workers": {"W1": {"state": "ready", "account": "claude2@box", "machine": "box"}}, "accounts": ["claude1", "claude2"]}
    monkeypatch.setattr(fleet_state, "load", lambda sd: data)
    monkeypatch.setattr(fleet_state, "name_of", lambda sd, k, v: k)
    assert fleet_remote_worker.pick(tmp_path, "box", "sonnet", ENV, "/home/u", "/Users/u")[0] == "claude1@box"
    assert seen.get("claude2") == 1


def test_login_screen():
    assert fleet_remote_account.login_screen("Select login method:\n1. Claude account")
    assert fleet_remote_account.login_screen("Please run /login")
    assert not fleet_remote_account.login_screen("> READY")


# --- fleet_remote_brief_taken_971 -----------------------------------------------------------------------------------

REAL_TOOK = fleet_remote_worker._took


def fake_clock(monkeypatch):
    t = [1000]
    monkeypatch.setattr(fleet_wire, "now_ms", lambda: t[0])
    monkeypatch.setattr(fleet_wire, "sleep", lambda s: t.__setitem__(0, t[0] + int(s * 1000)))
    return t


def syncs(monkeypatch):
    calls = []
    monkeypatch.setattr(fleet_remote, "sync", lambda sd, wid: calls.append(wid) or 0)
    return calls


def brief(world):
    b = world.sd / "briefs" / "q.md"
    b.write_text("question")
    return str(b)


def patch_record(world, wid="W1", **kw):
    p = world.sd / "fleet.json"
    d = json.loads(p.read_text())
    d["workers"][wid].update(kw)
    p.write_text(json.dumps(d))


def prompts(world):
    return [c for c in world.fh.calls if c[0] == "prompt"]


def test_took_late_stop_record_through_sync(fleet_remote_worker_world, monkeypatch):
    t = fake_clock(monkeypatch)
    calls = syncs(monkeypatch)
    monkeypatch.setattr(fleet_wire, "latest_stop", lambda sd, wid, after, stops=None: {"t": 9} if len(calls) >= 3 else None)
    assert REAL_TOOK(fleet_remote_worker_world.sd, "W1", "sl-proj-w1", 5) is True
    assert len(calls) == 3 and t[0] - 1000 == 4000


def test_took_settles_longer_for_a_write_worker(fleet_remote_worker_world, monkeypatch):
    t = fake_clock(monkeypatch)
    syncs(monkeypatch)
    monkeypatch.setattr(fleet_wire, "latest_stop", lambda sd, wid, after, stops=None: None)
    assert REAL_TOOK(fleet_remote_worker_world.sd, "W1", "sl-proj-w1", 5) is False
    assert t[0] - 1000 == fleet_io.SETTLE_MS
    t[0] = 1000
    assert REAL_TOOK(fleet_remote_worker_world.sd, "W1", "sl-proj-w1", 5, write=True) is False
    assert t[0] - 1000 == fleet_io.SETTLE_MS + 30000


def test_took_still_working_counts_as_taken(fleet_remote_worker_world, monkeypatch):
    calls = syncs(monkeypatch)
    waits = []

    def wait_state(name, until, ms):
        waits.append((name, until, ms))
        raise fleet_remote_worker_world.fh.HerdrError("timeout", "x")
    monkeypatch.setattr(fleet_remote_worker_world.fh, "wait_state", wait_state)
    assert REAL_TOOK(fleet_remote_worker_world.sd, "W1", "sl-proj-w1", 5) is True
    assert waits == [("sl-proj-w1", ["idle", "done"], fleet_io.TOOK_MS)] and calls == []


def test_took_runs_inside_on(fleet_remote_worker_world, monkeypatch):
    started(fleet_remote_worker_world)
    fleet_remote_worker_world.fh.calls.clear()
    monkeypatch.setattr(fleet_remote_worker, "_took", REAL_TOOK)
    syncs(monkeypatch)
    monkeypatch.setattr(fleet_wire, "latest_stop", lambda sd, wid, after, stops=None: {"t": 9})
    assert fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", brief(fleet_remote_worker_world), "Q1") == "Q1"
    inside, outside = fleet_remote_worker_world.fh.inside()
    assert any(c[0] == "wait_state" for c in inside) and all(c[0] != "wait_state" for c in outside)


def test_fresh_one_turn_resent_once_then_taken(fleet_remote_worker_world, monkeypatch, capsys):
    started(fleet_remote_worker_world)
    fleet_remote_worker_world.fh.calls.clear()
    answers, seen = [False, True], []
    monkeypatch.setattr(fleet_remote_worker, "_took", lambda sd, wid, name, sent, write=False: (seen.append((wid, write)), answers.pop(0))[1])
    assert fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", brief(fleet_remote_worker_world), "Q1") == "Q1"
    assert len(prompts(fleet_remote_worker_world)) == 2 and seen == [("W1", False), ("W1", False)]
    cap = capsys.readouterr()
    assert "W1: brief not taken (the pane went idle with no turn); resending once" in cap.err
    assert "W1 Q1 sent" in cap.out
    assert record(fleet_remote_worker_world)["state"] == "busy"


def test_fresh_one_turn_never_taken_raises(fleet_remote_worker_world, monkeypatch, capsys):
    started(fleet_remote_worker_world)
    fleet_remote_worker_world.fh.calls.clear()
    monkeypatch.setattr(fleet_remote_worker, "_took", lambda *a, **k: False)
    with pytest.raises(fleet_remote_worker_world.fh.HerdrError) as ei:
        fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", brief(fleet_remote_worker_world), "Q1")
    assert ei.value.code == "brief_not_taken" and ei.value.message == "brief not taken after one resend"
    assert len(prompts(fleet_remote_worker_world)) == 2 and record(fleet_remote_worker_world)["state"] != "busy"
    assert "Q1 sent" not in capsys.readouterr().out


def test_second_brief_or_multi_turn_not_checked(fleet_remote_worker_world, monkeypatch):
    started(fleet_remote_worker_world)

    def boom(*a, **k):
        raise AssertionError("_took called")
    patch_record(fleet_remote_worker_world, sent=123)
    monkeypatch.setattr(fleet_remote_worker, "_took", boom)
    assert fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", brief(fleet_remote_worker_world), "Q2") == "Q2"
    patch_record(fleet_remote_worker_world, sent=None, one_turn=False)
    assert fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", brief(fleet_remote_worker_world), "Q3") == "Q3"


def test_write_worker_gets_the_longer_settle(fleet_remote_worker_world, monkeypatch):
    started(fleet_remote_worker_world)
    patch_record(fleet_remote_worker_world, remote={**record(fleet_remote_worker_world)["remote"], "write": True})
    seen = []
    monkeypatch.setattr(fleet_remote_worker, "_took", lambda sd, wid, name, sent, write=False: seen.append(write) or True)
    fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", brief(fleet_remote_worker_world), "Q1")
    assert seen == [True]


def test_took_reads_the_mirror_the_sync_fills(fleet_remote_worker_world, monkeypatch):
    started(fleet_remote_worker_world)
    fake_clock(monkeypatch)
    mirror = record(fleet_remote_worker_world)["state_dir"]
    sent_ms = 5000

    def sync(sd, wid):
        os.makedirs(mirror, exist_ok=True)
        with open(f"{mirror}/metrics.jsonl", "a") as f:
            f.write(json.dumps({"ev": "stop", "agent_id": "W1", "t": sent_ms + 1}) + "\n")
        return 1
    monkeypatch.setattr(fleet_remote, "sync", sync)
    assert REAL_TOOK(fleet_remote_worker_world.sd, "W1", "sl-proj-w1", sent_ms) is True


# --- fleet_remote_briefs_1067 ---------------------------------------------------------------------------------------
# A remote worker gets the files under .superlite/briefs/ (the whole folder since #1090) at the same path in its tree (#1067).

def refs(world):
    ref = world.sd / "briefs" / "ref" / "github" / "other"; (ref / "docs").mkdir(parents=True)
    (ref / "docs" / "spec.md").write_text("spec"); (ref / "README.md").write_text("readme")
    (world.sd / "briefs" / "notes.md").write_text("n"); (world.sd / "briefs" / "unnamed.md").write_text("u")
    return ref


def test_spawn_ships_the_ref_files(fleet_remote_worker_world):
    ref = refs(fleet_remote_worker_world)
    b = fleet_remote_worker_world.sd / "briefs" / "r.md"; b.write_text(f"Answer from {ref}/docs/spec.md and {ref}/README.md.")
    fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "research", None, fleet_remote_worker_world.proj, "box", brief=str(b))
    names, start = start_files(fleet_remote_worker_world)
    assert {".superlite/briefs/ref/github/other/docs/spec.md", ".superlite/briefs/ref/github/other/README.md", ".superlite/briefs/r.md"} <= set(names)
    assert ".superlite/briefs/unnamed.md" in names and ".superlite/briefs/notes.md" in names
    assert show(fleet_remote_worker_world, start, ".superlite/briefs/ref/github/other/docs/spec.md") == "spec"


def test_implementer_ships_every_ref_file(fleet_remote_worker_world):
    ref = refs(fleet_remote_worker_world)
    plan = plan_for(fleet_remote_worker_world)
    prime = fleet_remote_worker_world.sd / "prime.md"; prime.write_text(prime.read_text() + f"## Standing note\n    Reference: {ref}/README.md\n")
    fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "implementer", "sonnet", fleet_remote_worker_world.proj, "box", task="T3", plan=str(plan))
    names, _ = start_files(fleet_remote_worker_world)
    assert ".superlite/briefs/ref/github/other/README.md" in names and ".superlite/briefs/ref/github/other/docs/spec.md" in names


def test_send_brief_ships_the_ref_files(fleet_remote_worker_world):
    ref = refs(fleet_remote_worker_world)
    fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "research", None, fleet_remote_worker_world.proj, "box")
    b = fleet_remote_worker_world.sd / "briefs" / "q.md"; b.write_text(f"Read the repo at {ref}.")
    fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", str(b), "Q1")
    tree = fleet_remote_worker_world.trees / fleet_remote.tree_name(fleet_remote_worker_world.sd, "W1")
    _, start = start_files(fleet_remote_worker_world)  # the spawn's start commit holds the folder
    assert show(fleet_remote_worker_world, start, ".superlite/briefs/ref/github/other/docs/spec.md") == "spec"
    assert (tree / ".superlite/remote/W1/briefs/q.md").read_text() == f"Read the repo at {tree}/.superlite/briefs/ref/github/other."
    assert show(fleet_remote_worker_world, start, ".superlite/briefs/unnamed.md") == "u"


def test_docs_name_the_rule():
    text = (SCRIPTS.parents[2] / "docs" / "fleet.md").read_text(encoding="utf-8")
    assert "(#1067)" in text and "`.superlite/briefs/ref/`" in text and "at the same path in its tree" in text


# --- fleet_remote_briefs_1090 ---------------------------------------------------------------------------------------
# A remote worker gets the run's whole briefs folder, also files written later, and the host's plugin path in every brief (#1090).

SL = "skills/subagent-driven-development/scripts/sl run_tests"


def spawn_folder(world):
    b = world.sd / "briefs"
    (b / "r.md").write_text("the brief"); (b / "unnamed.md").write_text("u")
    (b / "ref" / "x").mkdir(parents=True); (b / "ref" / "x" / "README.md").write_text("readme")
    out = world.tmp / "outside.md"; out.write_text("secret"); (b / "link.md").symlink_to(out)
    return b / "r.md"


def test_spawn_ships_the_whole_briefs_folder(fleet_remote_worker_world):
    brief = spawn_folder(fleet_remote_worker_world)
    fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "research", None, fleet_remote_worker_world.proj, "box", brief=str(brief))
    names, start = start_files(fleet_remote_worker_world)
    assert show(fleet_remote_worker_world, start, ".superlite/briefs/unnamed.md") == "u" and show(fleet_remote_worker_world, start, ".superlite/briefs/ref/x/README.md") == "readme"
    assert ".superlite/briefs/link.md" not in names
    sent = json.loads((fleet_remote_worker_world.sd / "remote" / "W1" / "briefs-sent.json").read_text())
    assert sorted(sent) == ["r.md", "ref/x/README.md", "unnamed.md"]


def test_briefs_listing_and_delta(fleet_remote_worker_world):
    spawn_folder(fleet_remote_worker_world)
    got = fleet_remote_worker.briefs_listing(fleet_remote_worker_world.sd)
    assert sorted(got) == ["r.md", "ref/x/README.md", "unnamed.md"] and got["unnamed.md"][0] == 1
    assert fleet_remote_worker.briefs_delta(fleet_remote_worker_world.sd, "W9")[0] == sorted(got)
    assert fleet_remote_worker.briefs_delta(fleet_remote_worker_world.sd, "W9", frozenset({"r.md"}))[0] == ["ref/x/README.md", "unnamed.md"]


def test_send_brief_ships_files_written_after_spawn(fleet_remote_worker_world):
    spawn_folder(fleet_remote_worker_world)
    fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "research", None, fleet_remote_worker_world.proj, "box")
    (fleet_remote_worker_world.sd / "briefs" / "later.md").write_text("later")
    q = fleet_remote_worker_world.sd / "briefs" / "q.md"; q.write_text("question")
    fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", str(q), "Q1")
    tree = fleet_remote_worker_world.trees / fleet_remote.tree_name(fleet_remote_worker_world.sd, "W1")
    assert (tree / ".superlite/briefs/later.md").read_text() == "later"
    files = files_of(pushes(fleet_remote_worker_world)[-1])
    assert ".superlite/briefs/later.md" in files and ".superlite/remote/W1/briefs/q.md" in files and ".superlite/briefs/unnamed.md" not in files


def test_send_task_ships_new_briefs_files(fleet_remote_worker_world):
    plan = plan_for(fleet_remote_worker_world)
    fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "implementer", "sonnet", fleet_remote_worker_world.proj, "box", task="T3", plan=str(plan))
    (fleet_remote_worker_world.sd / "briefs" / "addendum.md").write_text("more")
    fleet_remote_worker.send_task(fleet_remote_worker_world.sd, "W1", str(plan), ["T3"], "sl")
    tree = fleet_remote_worker_world.trees / fleet_remote.tree_name(fleet_remote_worker_world.sd, "W1")
    assert (tree / ".superlite/briefs/addendum.md").read_text() == "more"


def test_unchanged_briefs_are_not_pushed_twice(fleet_remote_worker_world):
    spawn_folder(fleet_remote_worker_world)
    fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "research", None, fleet_remote_worker_world.proj, "box")
    (fleet_remote_worker_world.sd / "briefs" / "later.md").write_text("later")
    for n in ("q1.md", "q2.md"):
        q = fleet_remote_worker_world.sd / "briefs" / n; q.write_text(n)
        fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", str(q), n)
    assert files_of(pushes(fleet_remote_worker_world)[-1]) == [".superlite/remote/W1/briefs/q2.md", ".superlite/briefs/q1.md"]  # q1 was pushed mapped only, so q2's send ships it raw (F-T1-1)
    fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", str(fleet_remote_worker_world.sd / "briefs" / "q2.md"), "q2")
    assert files_of(pushes(fleet_remote_worker_world)[-1]) == [".superlite/remote/W1/briefs/q2.md"]


def test_outside_sd_pushes_no_briefs_files(fleet_remote_worker_world, tmp_path):
    sd = tmp_path / "osd"; (sd / "briefs").mkdir(parents=True)
    (sd / "prime.md").write_text("prime")
    (sd / "briefs" / "other.md").write_text("o")
    fleet_remote_worker.spawn(sd, "research", None, fleet_remote_worker_world.proj, "box")
    (sd / "briefs" / "later.md").write_text("later")
    q = fleet_remote_worker_world.proj / "q.md"; q.write_text("question")
    fleet_remote_worker.send_brief(sd, "W1", str(q), "Q1")
    last = [e["argv"] for e in map(json.loads, (fleet_remote_worker_world.tmp / "log").read_text().splitlines()) if e["argv"][0] == "push"][-1]
    assert files_of(last) and not [f for f in files_of(last) if "other.md" in f or "later.md" in f]


def test_send_brief_maps_the_plugin_path(fleet_remote_worker_world):
    fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "research", None, fleet_remote_worker_world.proj, "box")
    q = fleet_remote_worker_world.sd / "briefs" / "q.md"; q.write_text(f"Run {fleet_remote_worker.SUPERLITE_ROOT}/{SL}")
    fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", str(q), "Q1")
    plugin = fleet_remote_worker.fs.load(fleet_remote_worker_world.sd)["workers"]["W1"]["remote"]["plugin"]
    tree = fleet_remote_worker_world.trees / fleet_remote.tree_name(fleet_remote_worker_world.sd, "W1")
    assert (tree / ".superlite/remote/W1/briefs/q.md").read_text() == f"Run {plugin}/{SL}"


def test_tilde_plugin_path_is_mapped(fleet_remote_worker_world, monkeypatch, tmp_path):
    home = tmp_path / "hm"; root = home / "github" / "superlite"; root.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home)); monkeypatch.setattr(fleet_remote_worker, "SUPERLITE_ROOT", str(root))
    plugin = fleet_remote_worker.fr.plugin("box", str(root))
    text = f"Run ~/github/superlite/{SL}"
    b = fleet_remote_worker_world.sd / "briefs" / "r.md"; b.write_text(text)
    fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "research", None, fleet_remote_worker_world.proj, "box", brief=str(b))
    _, start = start_files(fleet_remote_worker_world)
    assert show(fleet_remote_worker_world, start, ".superlite/briefs/r.md") == f"Run {plugin}/{SL}"
    q = fleet_remote_worker_world.sd / "briefs" / "q.md"; q.write_text(text)
    fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", str(q), "Q1")
    tree = fleet_remote_worker_world.trees / fleet_remote.tree_name(fleet_remote_worker_world.sd, "W1")
    assert (tree / ".superlite/remote/W1/briefs/q.md").read_text() == f"Run {plugin}/{SL}"


def test_pairs_tilde_forms(monkeypatch):
    monkeypatch.setenv("HOME", "/u"); monkeypatch.setattr(fleet_remote_worker, "SUPERLITE_ROOT", "/u/github/superlite")
    got = fleet_remote_worker._pairs(Path("/w/p/.superlite"), Path("/w/p"), "/h/t", "/h/plug", None)
    assert ("/w/p", "/h/t") in got and ("/u/github/superlite", "/h/plug") in got and ("~/github/superlite", "/h/plug") in got


def test_docs_name_1090():
    text = (SCRIPTS.parents[2] / "docs" / "fleet.md").read_text(encoding="utf-8")
    assert "(#1090)" in text and "briefs-sent.json" in text


# --- fleet_remote_config_1177 ---------------------------------------------------------------------------------------
# A remote worker gets the run's current test-cmd.json and stable.json on every send, mapped to its tree (#1177).

CFG = ".superlite/test-cmd.json"


def sent(world):
    return json.loads((world.sd / "remote" / "W1" / "config-sent.json").read_text())


def cfg_pushes(world):
    return [a for a in pushes(world) if CFG in files_of(a)]


def spawn_research(world, text='{"test": "pytest"}'):
    (world.sd / "test-cmd.json").write_text(text)
    fleet_remote_worker.spawn(world.sd, "research", None, world.proj, "box")


def new_cmd(world):
    (world.sd / "test-cmd.json").write_text(json.dumps({"test": f"pytest {world.proj}/tests", "files": "{files}"}))


def brief_remote_config(world, n="q.md"):
    b = world.sd / "briefs" / n; b.write_text("question")
    return str(b)


def test_spawn_records_config_sent(fleet_remote_worker_world):
    spawn_research(fleet_remote_worker_world)
    _, start = start_files(fleet_remote_worker_world)
    blob = fleet_remote_worker_world.git("show", f"{start}:{CFG}").encode()
    assert sent(fleet_remote_worker_world) == {"test-cmd.json": hashlib.sha256(blob).hexdigest()}


def test_send_brief_resyncs_changed_test_cmd(fleet_remote_worker_world, capsys):
    spawn_research(fleet_remote_worker_world)
    new_cmd(fleet_remote_worker_world)
    fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", brief_remote_config(fleet_remote_worker_world), "Q1")
    tree = fleet_remote_worker_world.trees / fleet_remote.tree_name(fleet_remote_worker_world.sd, "W1")
    host = (tree / CFG).read_text()
    assert "{files}" in host and str(tree) in host and str(fleet_remote_worker_world.proj) not in host
    assert str(fleet_remote_worker_world.proj) in (fleet_remote_worker_world.sd / "test-cmd.json").read_text()
    cfg = cfg_pushes(fleet_remote_worker_world)
    assert len(cfg) == 1
    es = [json.loads(x) for x in (fleet_remote_worker_world.tmp / "log").read_text().splitlines()]
    e = next(e for e in es if e["argv"] == cfg[0])
    assert Path(e["cwd"]).resolve() != fleet_remote_worker_world.proj.resolve()
    assert "W1: .superlite/test-cmd.json re-synced to box (#1177)" in capsys.readouterr().err


def test_unchanged_config_is_not_pushed(fleet_remote_worker_world):
    spawn_research(fleet_remote_worker_world)
    fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", brief_remote_config(fleet_remote_worker_world, "a.md"), "A")
    fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", brief_remote_config(fleet_remote_worker_world, "b.md"), "B")
    assert cfg_pushes(fleet_remote_worker_world) == []


def test_changed_config_is_pushed_once(fleet_remote_worker_world):
    spawn_research(fleet_remote_worker_world)
    new_cmd(fleet_remote_worker_world)
    fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", brief_remote_config(fleet_remote_worker_world, "a.md"), "A")
    fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", brief_remote_config(fleet_remote_worker_world, "b.md"), "B")
    assert len(cfg_pushes(fleet_remote_worker_world)) == 1


def test_send_task_resyncs_stable_json(fleet_remote_worker_world):
    plan = plan_for(fleet_remote_worker_world)
    fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "implementer", "sonnet", fleet_remote_worker_world.proj, "box", task="T3", plan=str(plan))
    (fleet_remote_worker_world.sd / "stable.json").write_text('{"stable": true}')
    sl = str(fleet_remote_worker.SUPERLITE_ROOT) + "/skills/subagent-driven-development/scripts/sl"
    fleet_remote_worker.send_task(fleet_remote_worker_world.sd, "W1", str(plan), ["T3"], sl)
    tree = fleet_remote_worker_world.trees / fleet_remote.tree_name(fleet_remote_worker_world.sd, "W1")
    assert (tree / ".superlite/stable.json").read_text() == '{"stable": true}'
    assert "stable.json" in sent(fleet_remote_worker_world)


def test_missing_record_pushes_once(fleet_remote_worker_world):
    spawn_research(fleet_remote_worker_world)
    (fleet_remote_worker_world.sd / "remote" / "W1" / "config-sent.json").unlink()
    fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", brief_remote_config(fleet_remote_worker_world, "a.md"), "A")
    assert len(cfg_pushes(fleet_remote_worker_world)) == 1
    fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", brief_remote_config(fleet_remote_worker_world, "b.md"), "B")
    assert len(cfg_pushes(fleet_remote_worker_world)) == 1


def test_staged_names_the_project_repo(fleet_remote_worker_world):
    genv = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    with fleet_remote_worker.staged(fleet_remote_worker_world.proj, {CFG: b"{}"}) as root:
        out = subprocess.run(["git", "-C", str(root), "rev-parse", "--show-toplevel", "--git-common-dir"], capture_output=True, text=True, env=genv, check=True).stdout.split("\n")
        assert Path(out[0]).resolve() == root.resolve()
        assert (root / out[1] if not os.path.isabs(out[1]) else Path(out[1])).resolve() == (fleet_remote_worker_world.proj / ".git").resolve()
        assert (root / CFG).read_bytes() == b"{}"
    assert not root.exists()


def test_staged_outside_git_raises(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    for k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(k, raising=False)
    d = tmp_path / "plain"; d.mkdir()
    with pytest.raises(OSError, match="cannot find the git dir"):
        with fleet_remote_worker.staged(d, {CFG: b"{}"}):
            pass


def test_push_failure_raises_and_keeps_record(fleet_remote_worker_world, monkeypatch):
    spawn_research(fleet_remote_worker_world)
    before = (fleet_remote_worker_world.sd / "remote" / "W1" / "config-sent.json").read_text()
    new_cmd(fleet_remote_worker_world)
    def boom(*a, **k):
        raise fleet_remote.RemoteError("down")
    monkeypatch.setattr(fleet_remote_worker.fr, "push", boom)
    rec = record(fleet_remote_worker_world)["remote"]
    listing = lambda: {p.name for p in Path(tempfile.gettempdir()).glob("sl-sync-*")}
    was = listing()
    with pytest.raises(OSError, match="down"):
        fleet_remote_worker.sync_config(fleet_remote_worker_world.sd, "W1", rec, fleet_remote_worker_world.proj, fleet_remote_worker._mapper(fleet_remote_worker_world.sd, fleet_remote_worker_world.proj, rec["tree"], rec["plugin"], None))
    assert (fleet_remote_worker_world.sd / "remote" / "W1" / "config-sent.json").read_text() == before
    assert listing() == was


def test_staged_in_a_submodule_names_the_staging_folder(tmp_path, monkeypatch):
    # a submodule's config sets core.worktree: the push would read the real, unmapped files
    for k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(k, raising=False)

    def git(p, *a):
        return subprocess.run(["git", "-C", str(p), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "protocol.file.allow=always", *a], capture_output=True, text=True, check=True).stdout.strip()
    lib, sup = tmp_path / "lib", tmp_path / "sup"
    for r in (lib, sup):
        r.mkdir()
        git(r, "init", "-q")
        git(r, "commit", "-q", "--allow-empty", "-m", r.name)
    git(sup, "submodule", "add", "-q", str(lib), "sub")
    sub = sup / "sub"
    with fleet_remote_worker.staged(sub, {CFG: b"{}"}) as root:
        assert Path(git(root, "rev-parse", "--show-toplevel")).resolve() == root.resolve()
        assert Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve() == (sup / ".git" / "modules" / "sub").resolve()
        assert git(root, "rev-parse", "HEAD") == git(sub, "rev-parse", "HEAD")
    assert not root.exists()
    assert not (sub / CFG).exists()


# --- fleet_remote_fetch ---------------------------------------------------------------------------------------------

REF_REMOTE_FETCH = "refs/superlite/remote/p-1a2b3c/W2/stop"


def git_remote_fetch(cwd, *a):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd, capture_output=True, text=True, env=env, check=True).stdout.strip()


@pytest.fixture
def env_remote_fetch(tmp_path, monkeypatch):
    home = tmp_path / "home"; home.mkdir()
    th = tmp_path / "trees"; th.mkdir()
    proj = tmp_path / "proj"; proj.mkdir()
    git_remote_fetch(proj, "init", "-q")
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    monkeypatch.setenv("FAKE_TREE_HOME", str(th))
    monkeypatch.setenv("FAKE_TREE_LOG", str(tmp_path / "log"))
    (home / "machine.json").write_text(json.dumps({"remote_tree": [TREE_REMOTE]}))
    return type("E", (), {"trees": th, "proj": proj, "log": tmp_path / "log"})


def test_fetch_brings_objects(env_remote_fetch):
    host = env_remote_fetch.trees / "p-1a2b3c" / "W2"; host.mkdir(parents=True)
    git_remote_fetch(host, "init", "-q")
    (host / "a.txt").write_text("hi")
    git_remote_fetch(host, "add", "a.txt"); git_remote_fetch(host, "commit", "-q", "-m", "x")
    sha = git_remote_fetch(host, "rev-parse", "HEAD")
    git_remote_fetch(host, "update-ref", REF_REMOTE_FETCH, sha)
    assert fleet_remote.fetch("box", str(env_remote_fetch.proj), "p-1a2b3c/W2", REF_REMOTE_FETCH) == sha
    assert git_remote_fetch(env_remote_fetch.proj, "rev-parse", "refs/maxapp/box/p-1a2b3c/W2/superlite/remote/p-1a2b3c/W2/stop") == sha
    assert git_remote_fetch(env_remote_fetch.proj, "show", f"{sha}:a.txt") == "hi"
    argv = json.loads(env_remote_fetch.log.read_text().splitlines()[0])
    assert argv["argv"] == ["fetch", "--host", "box", "--name", "p-1a2b3c/W2", "--ref", REF_REMOTE_FETCH, "--timeout", "120"]
    assert argv["cwd"] == str(env_remote_fetch.proj.resolve()) or argv["cwd"] == str(env_remote_fetch.proj)


def test_fetch_errors(env_remote_fetch):
    with pytest.raises(fleet_remote.RemoteError, match="down unreachable: "):
        fleet_remote.fetch("down", str(env_remote_fetch.proj), "p/W1", REF_REMOTE_FETCH)
    host = env_remote_fetch.trees / "p" / "W1"; host.mkdir(parents=True)
    git_remote_fetch(host, "init", "-q")
    with pytest.raises(fleet_remote.RemoteError, match="box: remote_tree fetch: no such ref"):
        fleet_remote.fetch("box", str(env_remote_fetch.proj), "p/W1", REF_REMOTE_FETCH)


# --- fleet_remote_gone_1341 -----------------------------------------------------------------------------------------
# #1341: a remote start registers its pane in fleet._INFLIGHT until it is ready or blocked.

@pytest.fixture
def _clean():
    fleet._INFLIGHT.clear()
    yield
    fleet._INFLIGHT.clear()


@pytest.mark.usefixtures("_clean")
def test_remote_start_with_vanished_record_leaves_its_pane_in_flight(fleet_remote_worker_world):
    def wait_state(name, until, ms):
        with fleet_state.locked(fleet_remote_worker_world.sd):
            d = fleet_state.load(fleet_remote_worker_world.sd); d["workers"].pop("W1"); fleet_state.save(fleet_remote_worker_world.sd, d)
        return "idle"
    fleet_remote_worker_world.fh.wait_state = wait_state
    with pytest.raises(fleet_state.Gone):
        started(fleet_remote_worker_world)
    e = fleet._INFLIGHT
    assert (e["wid"], e["pane"], e["machine"], e["project"]) == ("W1", "w6:p1", "box", str(fleet_remote_worker_world.proj))


@pytest.mark.usefixtures("_clean")
def test_remote_start_ready_clears_inflight(fleet_remote_worker_world):
    started(fleet_remote_worker_world)
    assert fleet._INFLIGHT == {}


@pytest.mark.usefixtures("_clean")
def test_remote_signed_out_clears_inflight(fleet_remote_worker_world):
    fleet_remote_worker_world.fh.screen = "Please run /login\n"
    with pytest.raises(SystemExit) as e:
        started(fleet_remote_worker_world)
    assert e.value.code == 3 and fleet._INFLIGHT == {}


# --- fleet_remote_hygiene -------------------------------------------------------------------------------------------

def listing(monkeypatch, trees_, fail=False):
    """Fake `list` of the remote_tree command; every other verb runs for real. The dropped tree names."""
    real, dropped, calls = fleet_remote._run, [], []
    def run(label, verb, args, cwd, timeout_s):
        if verb == "list":
            calls.append((label, args, cwd, timeout_s))
            if fail and len(calls) == 1: raise fleet_remote.RemoteError("box unreachable: x")  # the prune listing only; tree_path lists the host again
            return json.dumps({"trees": trees_}).encode()
        return real(label, verb, args, cwd, timeout_s)
    monkeypatch.setattr(fleet_remote, "_run", run)
    real_drop = fleet_remote.drop
    def drop(label, root, name, timeout_s=60):
        if name.startswith("plugin/"):
            dropped.append(name); return True
        return real_drop(label, root, name, timeout_s)
    monkeypatch.setattr(fleet_remote, "drop", drop)
    return dropped, calls


def test_trees_runs_list(monkeypatch):
    dropped, calls = listing(monkeypatch, [{"name": "plugin/abc", "base": "b", "path": "/u/p"}])
    assert fleet_remote.trees("box", "/u/sl") == [{"name": "plugin/abc", "base": "b", "path": "/u/p"}]
    assert calls == [("box", ["--json"], "/u/sl", 30)]


def test_prune_keeps_live_plugin(fleet_remote_worker_world, monkeypatch):
    monkeypatch.setattr(fleet_remote_worker, "_committed", lambda base: time.time() - 30 * 3600)
    started(fleet_remote_worker_world)
    live = json.loads((fleet_remote_worker_world.sd / "fleet.json").read_text())["workers"]["W1"]["remote"]["plugin"]
    dropped, _ = listing(monkeypatch, [{"name": "plugin/abc123", "path": live}, {"name": "plugin/old999", "base": "old", "path": "/h/old"}, {"name": "other/x", "path": "/h/x"}])
    monkeypatch.setattr(fleet_remote, "plugin", lambda label, r, timeout_s=120: fleet_remote.push(label, r, "plugin/def456", "def456", [], timeout_s))
    fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "research", None, fleet_remote_worker_world.proj, "box")
    assert dropped == ["plugin/old999"]


def test_prune_failure_not_fatal(fleet_remote_worker_world, monkeypatch, capsys):
    listing(monkeypatch, [], fail=True)
    assert started(fleet_remote_worker_world)["id"] == "W1"
    assert "plugin trees kept on box: box unreachable: x" in capsys.readouterr().err


def test_prune_drop_failure_not_fatal(fleet_remote_worker_world, monkeypatch, capsys):
    monkeypatch.setattr(fleet_remote_worker, "_committed", lambda base: time.time() - 30 * 3600)
    dropped, _ = listing(monkeypatch, [{"name": "plugin/old999", "base": "old", "path": "/h/old"}])
    real_drop = fleet_remote.drop
    def bad(label, root, name, timeout_s=60):
        if name.startswith("plugin/"): raise fleet_remote.RemoteError("drop failed")
        return real_drop(label, root, name, timeout_s)
    monkeypatch.setattr(fleet_remote, "drop", bad)
    assert started(fleet_remote_worker_world)["id"] == "W1"
    assert "plugin trees kept on box: drop failed" in capsys.readouterr().err


def test_spawn_waits_90s_for_agent(fleet_remote_worker_world, monkeypatch):
    seen = []
    monkeypatch.setattr(fleet_remote_worker_world.fh, "wait_state", lambda name, until, timeout_ms: seen.append((until, timeout_ms)) or "idle", raising=False)
    started(fleet_remote_worker_world)
    assert (["idle", "done"], 90000) in seen


def test_remote_prompt_wait_60s(fleet_remote_worker_world, monkeypatch):
    started(fleet_remote_worker_world)
    seen = []
    monkeypatch.setattr(fleet_remote_worker_world.fh, "prompt", lambda name, text, until, timeout_ms: seen.append(timeout_ms), raising=False)
    b = fleet_remote_worker_world.sd / "briefs" / "q.md"; b.write_text("question")
    fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", str(b), "Q1")
    assert seen == [60000]


def test_prune_keeps_young_unused_plugin(fleet_remote_worker_world, monkeypatch):
    ages = {"young": 2 * 3600, "old": 30 * 3600}
    monkeypatch.setattr(fleet_remote_worker, "_committed", lambda base: time.time() - ages[base] if base in ages else None)
    dropped, _ = listing(monkeypatch, [{"name": "plugin/y", "base": "young", "path": "/h/y"}, {"name": "plugin/o", "base": "old", "path": "/h/o"},
                                       {"name": "plugin/u", "base": "gone", "path": "/h/u"}])
    started(fleet_remote_worker_world)
    assert dropped == ["plugin/o"]


OLD = [{"name": "plugin/o", "base": "old", "path": "/h/o"}]


def old_plugins(monkeypatch):
    monkeypatch.setattr(fleet_remote_worker, "_committed", lambda base: time.time() - 30 * 3600)
    return listing(monkeypatch, OLD)[0]


def test_prune_skips_a_host_with_another_superlite_agent(fleet_remote_worker_world, monkeypatch, capsys):
    dropped = old_plugins(monkeypatch)
    fleet_remote_worker_world.fh.agent_map = {"sl-other-w9": "working", "my-own-agent": "idle"}
    assert started(fleet_remote_worker_world)["id"] == "W1"
    assert dropped == [] and "plugin trees kept" not in capsys.readouterr().err


def test_prune_runs_on_an_idle_host(fleet_remote_worker_world, monkeypatch):
    dropped = old_plugins(monkeypatch)
    fleet_remote_worker_world.fh.agent_map = {"my-own-agent": "idle"}
    started(fleet_remote_worker_world)
    assert dropped == ["plugin/o"] and ("on", "box") in fleet_remote_worker_world.fh.calls


def test_prune_ignores_this_runs_own_workers(fleet_remote_worker_world, monkeypatch):
    started(fleet_remote_worker_world)
    own = fleet_remote_worker.fs.name_of(fleet_remote_worker_world.sd, "W1", fleet_remote_worker.fs.workers(fleet_remote_worker_world.sd)["W1"])
    dropped = old_plugins(monkeypatch)
    fleet_remote_worker_world.fh.agent_map = {own: "working"}
    fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "research", None, fleet_remote_worker_world.proj, "box")
    assert dropped == ["plugin/o"]


def test_prune_failed_agent_list_drops_nothing(fleet_remote_worker_world, monkeypatch, capsys):
    dropped = old_plugins(monkeypatch)
    fleet_remote_worker_world.fh.list_error = True
    assert started(fleet_remote_worker_world)["id"] == "W1"
    assert dropped == [] and "plugin trees kept on box:" in capsys.readouterr().err


def _stalled_prompt(world, monkeypatch):
    sent = []

    def prompt(name, text, until, timeout_ms):
        sent.append(text)
        raise world.fh.HerdrError("agent_prompt_stalled", "agent prompt produced no observed working or blocked state within 5000 ms; current status is idle")
    monkeypatch.setattr(world.fh, "prompt", prompt, raising=False)
    b = world.sd / "briefs" / "q.md"; b.write_text("question")
    return sent, b


def test_remote_prompt_login_line_fails_without_resend(fleet_remote_worker_world, monkeypatch):
    started(fleet_remote_worker_world)
    sent, b = _stalled_prompt(fleet_remote_worker_world, monkeypatch)
    fleet_remote_worker_world.fh.screen = "❯ Read the brief\n⏺ Login reached its time limit · Please run /login\n✻ Cooked for 0s\n"
    with pytest.raises(fleet_remote_worker_world.fh.HerdrError) as ei:
        fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", str(b), "Q1")
    assert ei.value.code == fleet_remote_worker.SIGNED_OUT and ei.value.message == "account claude1 is not signed in on box; run /login for it there" and len(sent) == 1


def test_remote_prompt_stall_without_login_line_resends(fleet_remote_worker_world, monkeypatch):
    started(fleet_remote_worker_world)
    sent, b = _stalled_prompt(fleet_remote_worker_world, monkeypatch)
    fleet_remote_worker_world.fh.screen = "❯ Read the brief\n"
    with pytest.raises(fleet_remote_worker_world.fh.HerdrError) as ei:
        fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", str(b), "Q1")
    assert ei.value.code == "agent_prompt_stalled" and len(sent) == 2


# --- fleet_remote_login_1093 ----------------------------------------------------------------------------------------
# A remote account whose login expired is skipped after its first brief turn and reported BLOCKED-UI in fleet wait (#1093).

LOGIN = "Login reached its time limit · Please run /login"
LOGINS = [LOGIN, "Login expired · Please run /login", "Login expired · Run /login to sign in again, or re-authenticate your Anthropic profile"]


def patch_record_remote_login(world, **kw):
    p = world.sd / "fleet.json"; d = json.loads(p.read_text()); d["workers"]["W1"].update(kw); p.write_text(json.dumps(d))


def stop(world, last, t=None):
    mirror = str(world.sd / "remote" / "W1")
    import os
    os.makedirs(mirror, exist_ok=True)
    with open(f"{mirror}/metrics.jsonl", "a") as f:
        f.write(json.dumps({"ev": "stop", "agent_id": "W1", "t": t or int(time.time() * 1000) + 600000, "last": last}) + "\n")


def busy(world, sent=1000):
    started(world)
    patch_record_remote_login(world, state="busy", sent=sent, task="Q1")
    world.fh.agent_map = {record(world)["name"]: "idle"}


def test_signed_out_stop_examples():
    assert fleet_remote_account.signed_out_stop({"last": LOGIN}) is True
    assert fleet_remote_account.signed_out_stop({"last": "Not logged in · Please run /login"}) is True
    assert fleet_remote_account.signed_out_stop({"last": "Invalid API key · Please run /login"}) is True
    assert fleet_remote_account.signed_out_stop({"last": "Status: DONE; the pane said Not logged in · run /login"}) is False
    assert fleet_remote_account.signed_out_stop({"last": "Not logged in\nStatus: DONE /login"}) is False
    assert fleet_remote_account.signed_out_stop(None) is False


def test_login_screen_new_marks():
    assert fleet_remote_account.login_screen("Not logged in · run /login") and fleet_remote_account.login_screen("  ⎿  " + LOGIN)


def test_sign_in_screen_new_marks():
    assert accounts.sign_in_screen("> Read q.md\n  ⎿  " + LOGIN + "\n")
    assert accounts.sign_in_screen("Not logged in · Please run /login")
    assert not accounts.sign_in_screen("The pane said Not logged in · run /login")


@pytest.mark.parametrize("login", LOGINS)
def test_first_brief_on_logged_out_account_raises(fleet_remote_worker_world, login):
    started(fleet_remote_worker_world)
    stop(fleet_remote_worker_world, login)
    with pytest.raises(fleet_remote_worker_world.fh.HerdrError) as e:
        fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", brief(fleet_remote_worker_world), "Q1")
    assert e.value.code == "account_signed_out" and e.value.message == "account claude1 is not signed in on box; run /login for it there"
    assert len([c for c in fleet_remote_worker_world.fh.calls if c[0] == "prompt"]) == 1


def test_first_brief_report_is_not_signed_out(fleet_remote_worker_world):
    started(fleet_remote_worker_world)
    stop(fleet_remote_worker_world, "Status: DONE")
    assert fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", brief(fleet_remote_worker_world), "Q1") == "Q1"


@pytest.mark.parametrize("last", ["Not logged in · Please run /login", "Login expired · Run /login to sign in again, or re-authenticate your Anthropic profile"])
def test_states_blocks_logged_out_busy_worker(fleet_remote_worker_world, monkeypatch, capsys, last):
    busy(fleet_remote_worker_world)
    monkeypatch.setattr(fleet_remote_worker.fr, "sync", lambda sd, wid: 0)
    stop(fleet_remote_worker_world, last, t=2000)
    name = record(fleet_remote_worker_world)["name"]
    assert fleet_remote_worker.states(fleet_remote_worker_world.sd) == {name: "blocked"}
    assert "claude1" in (fleet_remote_worker_world.sd / "room-skip.json").read_text()
    assert "claude1 is signed out on box" in capsys.readouterr().err
    assert fleet_remote_worker.states(fleet_remote_worker_world.sd) == {name: "blocked"} and capsys.readouterr().err == ""


@pytest.mark.parametrize("last", ["Not logged in · Please run /login", "Login expired · Run /login to sign in again, or re-authenticate your Anthropic profile"])
def test_states_leaves_working_and_reported_alone(fleet_remote_worker_world, monkeypatch, last):
    busy(fleet_remote_worker_world)
    monkeypatch.setattr(fleet_remote_worker.fr, "sync", lambda sd, wid: 0)
    name = record(fleet_remote_worker_world)["name"]
    stop(fleet_remote_worker_world, last, t=2000)
    fleet_remote_worker_world.fh.agent_map = {name: "working"}
    assert fleet_remote_worker.states(fleet_remote_worker_world.sd) == {name: "working"}
    fleet_remote_worker_world.fh.agent_map = {name: "idle"}
    patch_record_remote_login(fleet_remote_worker_world, sent=5000)  # the stop is before the send
    assert fleet_remote_worker.states(fleet_remote_worker_world.sd) == {name: "idle"}
    patch_record_remote_login(fleet_remote_worker_world, sent=1000)
    stop(fleet_remote_worker_world, "Status: DONE", t=3000)
    assert fleet_remote_worker.states(fleet_remote_worker_world.sd) == {name: "idle"}


def test_wait_reports_blocked_ui_signed_out(fleet_remote_worker_world, monkeypatch, capsys):
    busy(fleet_remote_worker_world)
    monkeypatch.setattr(fleet_remote_worker.fr, "sync", lambda sd, wid: 0)
    stop(fleet_remote_worker_world, LOGIN, t=2000)
    fleet_remote_worker_world.fh.screen = "> Read q.md\n  ⎿  " + LOGIN + "\n"
    out = fleet_io.wait(fleet_remote_worker_world.sd, ["W1"], 60000)
    text = capsys.readouterr().out
    assert [r["status"] for r in out] == ["BLOCKED-UI"]
    assert "BLOCKED-UI" in text and "(signed out: account" in text and "ASKED" not in text


@pytest.mark.parametrize("login", LOGINS)
def test_placed_spawn_goes_local_on_logged_out_brief(fleet_remote_worker_world, capsys, monkeypatch, login):
    skips, local = [], []
    fleet.main(["on"]); capsys.readouterr()
    monkeypatch.setattr(fleet_placement, "enabled", lambda sd: True)
    monkeypatch.setattr(fleet_placement, "choose", lambda sd, role, project, now=None, brief=None: "box")
    monkeypatch.setattr(fleet_placement, "skip", lambda sd, label, why, minutes=10.0, now=None: skips.append((label, why)))
    real = fleet.spawn

    def spawn(sd, plan, tier, project, *a, **k):
        if k.get("machine"):
            return real(sd, plan, tier, project, *a, **k)
        local.append(k.get("role")); print("W2 local")
        return {"id": "W2"}
    monkeypatch.setattr(fleet, "spawn", spawn)
    sent, real_send = [], fleet_io.send_brief
    monkeypatch.setattr(fleet_io, "send_brief", lambda sd, wid, b, label="", **k: sent.append(wid) or (real_send(sd, wid, b, label, **k) if wid == "W1" else label))
    stop(fleet_remote_worker_world, login)  # W1's first brief turn ends on the sign-in stop
    assert fleet.main(["spawn", "--role", "research", "--brief", brief(fleet_remote_worker_world)]) == 0
    out = capsys.readouterr().out
    assert "placement: account claude1 skipped on box (not signed in there); local" in out and "W2 local" in out
    assert not [l for l in out.splitlines() if l.startswith("W1 account=")]
    assert local == ["research"] and sent == ["W1", "W2"] and skips and "claude1 is not signed in on box" in skips[0][1]


def test_docs_name_1093():
    text = (SCRIPTS.parents[2] / "docs" / "fleet.md").read_text(encoding="utf-8")
    assert "(#1093)" in text and "BLOCKED-UI" in text and "Login reached its time limit" in text


# --- fleet_remote_prompt_931 ----------------------------------------------------------------------------------------

MSG = "Read the brief at /x/y/brief.md and answer it"
STATUS = "timed out waiting for agent status"


def script(world, errors, state="idle", screen="READY\n"):
    fh, calls = world.fh, []
    def prompt(name, text, until, timeout_ms):
        calls.append((text, until, timeout_ms))
        if errors:
            raise fh.HerdrError("timeout", errors.pop(0))
    fh.prompt, fh.agent_state, fh.screen = prompt, (lambda name: state), screen
    return calls


def test_status_timeout_idle_empty_resends_once(fleet_remote_worker_world):
    calls = script(fleet_remote_worker_world, [STATUS])
    fleet_remote_worker._prompt("sl-w1", MSG)
    assert calls == [(MSG, ["working"], fleet_remote_worker.REMOTE_PROMPT_MS)] * 2


def test_status_timeout_working_counts_as_sent(fleet_remote_worker_world):
    calls = script(fleet_remote_worker_world, [STATUS], state="working")
    fleet_remote_worker._prompt("sl-w1", MSG)
    assert len(calls) == 1


def test_status_timeout_text_on_screen_raises(fleet_remote_worker_world):
    calls = script(fleet_remote_worker_world, [STATUS], screen="> " + MSG[:40] + "\n")
    with pytest.raises(fleet_remote_worker_world.fh.HerdrError):
        fleet_remote_worker._prompt("sl-w1", MSG)
    assert len(calls) == 1


def test_status_timeout_second_failure_raises(fleet_remote_worker_world):
    calls = script(fleet_remote_worker_world, [STATUS, STATUS])
    with pytest.raises(fleet_remote_worker_world.fh.HerdrError, match="agent status"):
        fleet_remote_worker._prompt("sl-w1", MSG)
    assert len(calls) == 2


def test_status_timeout_sign_in_raises_signed_out(fleet_remote_worker_world):
    calls = script(fleet_remote_worker_world, [STATUS], screen="Please run /login\n")
    with pytest.raises(fleet_remote_worker_world.fh.HerdrError) as e:
        fleet_remote_worker._prompt("sl-w1", MSG)
    assert e.value.code == fleet_remote_worker.SIGNED_OUT and len(calls) == 1


@pytest.mark.parametrize("account,msg", [("claude2@box", "account claude2 is not signed in on box; run /login for it there"),
                                         ("", "the account is signed out on this machine; run /login for it there")])
def test_signed_out_prompt_names_account(fleet_remote_worker_world, account, msg):
    started(fleet_remote_worker_world)
    p = fleet_remote_worker_world.sd / "fleet.json"
    d = json.loads(p.read_text()); d["workers"]["W1"]["account"] = account; p.write_text(json.dumps(d))
    b = fleet_remote_worker_world.sd / "briefs" / "q.md"; b.write_text("question")
    script(fleet_remote_worker_world, [STATUS], screen="Please run /login\n")
    with pytest.raises(fleet_remote_worker_world.fh.HerdrError) as e:
        fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", str(b), "Q1")
    assert e.value.code == fleet_remote_worker.SIGNED_OUT and e.value.message == msg


# --- fleet_remote_recheckpoint_1494 ---------------------------------------------------------------------------------

CLAIM = "Before committing docs/n.md (outside T1's Owns): `sl commit_task T1 --claim docs/n.md --ruling \"final-review fix outside every Owns\" --plan .superlite`\n"
NONE = "# Fix F-C-1 · tier 1 · coordinator commit\nTask: none · running: T2\n\nFindings:\n- F-C-1 src/a.py:1 - wrong - fix it (tier 1, from FR1)\n"


@pytest.mark.usefixtures("checkpoint_mode")
def test_constants():
    assert frc.RECHECKPOINT_S == 120


@pytest.mark.usefixtures("checkpoint_mode")
def test_remote_fixer_moves_its_task_checkpoint(env):
    old = built(env)
    start, snap = fixed(env, {"src/a.py": FIXED})
    fixer(env, start, snap)
    out = frc.collect(env.sd, "W2", done())
    new = entries(env)[-1]["sha"]
    assert new != old
    assert git(env.proj, "show", f"{new}:src/a.py") == FIXED.strip()
    assert out["status"] == "DONE" and out["concerns"] == []
    assert out["collected"]["checkpoint"] == {"task": "T1", "sha": new}
    assert re.search(rf"^- commit T1 {new[:7]}", (env.sd / "progress.md").read_text(), re.M)


@pytest.mark.usefixtures("checkpoint_mode")
def test_brief_claim_is_replayed_here(env):
    built(env)
    start, snap = fixed(env, {"src/a.py": FIXED, "docs/n.md": "fixed too\n"})
    fixer(env, start, snap, BRIEF + CLAIM)
    out = frc.collect(env.sd, "W2", done(("src/a.py", "docs/n.md")))
    new = entries(env)[-1]["sha"]
    assert git(env.proj, "show", f"{new}:docs/n.md") == "fixed too"
    assert out["concerns"] == []
    assert "final-review fix outside every Owns" in (env.sd / "progress.md").read_text()


@pytest.mark.usefixtures("checkpoint_mode")
@pytest.mark.parametrize("brief,role,status", [(NONE, "fixer", "DONE"), (BRIEF, "fixer", "BLOCKED"), (BRIEF, "implementer", "DONE")])
def test_left_to_the_coordinator(env, brief, role, status):
    old = built(env)
    start, snap = fixed(env, {"src/a.py": FIXED})
    fixer(env, start, snap, brief, role)
    out = frc.collect(env.sd, "W2", done(status=status))
    assert (env.proj / "src" / "a.py").read_text() == FIXED
    assert [e["sha"] for e in entries(env)] == [old]
    assert "checkpoint" not in out["collected"] and out["concerns"] == []


@pytest.mark.usefixtures("checkpoint_mode")
def test_failed_recheckpoint_is_a_concern(env):
    old = built(env)
    (env.sd / "plan.md").unlink()
    start, snap = fixed(env, {"src/a.py": FIXED})
    fixer(env, start, snap)
    out = frc.collect(env.sd, "W2", done())
    assert [e["sha"] for e in entries(env)] == [old]
    assert out["status"] == "DONE" and "checkpoint" not in out["collected"]
    [c] = out["concerns"]
    assert c.startswith("remote fixer W2's files are applied here, but T1's checkpoint did not move: ")
    assert "no plan file" in c
    assert c.endswith(f"; run sl commit_task T1 --plan {env.sd} before the next review packet")


@pytest.mark.usefixtures("checkpoint_mode")
def test_unclaimed_file_outside_owns_is_named(env):
    built(env)
    start, snap = fixed(env, {"src/a.py": FIXED, "docs/n.md": "claimed on the host\n"})
    fixer(env, start, snap)
    out = frc.collect(env.sd, "W2", done(("src/a.py", "docs/n.md")))
    new = entries(env)[-1]["sha"]
    assert (env.proj / "docs" / "n.md").read_text() == "claimed on the host\n"
    assert out["collected"]["checkpoint"] == {"task": "T1", "sha": new}
    assert out["concerns"] == [f"remote fixer W2's files are applied here but not in T1's checkpoint {new}: docs/n.md; claim each with sl commit_task T1 --claim F --ruling TEXT --plan {env.sd}, then run sl commit_task T1 --plan {env.sd}"]


@pytest.mark.usefixtures("checkpoint_mode")
def test_recollect_does_not_checkpoint_twice(env):
    built(env)
    start, snap = fixed(env, {"src/a.py": FIXED})
    fixer(env, start, snap)
    frc.collect(env.sd, "W2", done())
    n = len(entries(env))
    again = frc.collect(env.sd, "W2", done())
    assert len(entries(env)) == n and "collected" not in again


@pytest.fixture
def checkpoint_mode(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "0")  # the default mode: hidden checkpoints, the tree and HEAD left alone
    monkeypatch.setenv("SUPERLITE_PROBE_RUN", str(tmp_path / "no_probe.py"))


# --- fleet_remote_script_1040 ---------------------------------------------------------------------------------------

OUT = "/h/t/.superlite/golden/attempt.out"


class FakeHc:
    HerdrError = herdr_client.HerdrError

    def __init__(self):
        self.calls, self.run_error, self.close_error = [], None, None

    @contextlib.contextmanager
    def on(self, m):
        self.calls.append(("on", m))
        try:
            yield
        finally:
            self.calls.append(("off", m))

    def create_workspace(self, title, cwd, env):
        self.calls.append(("create_workspace", title, cwd, env))
        return "w1", "p1"

    def run_in_pane(self, pane, cmd):
        self.calls.append(("run_in_pane", pane, cmd))
        if self.run_error:
            raise self.run_error

    def close_workspace(self, ws):
        self.calls.append(("close_workspace", ws))
        if self.close_error:
            raise self.close_error


@pytest.fixture
def hc(monkeypatch):
    fake = FakeHc()
    monkeypatch.setattr(fleet_remote_worker, "hc", fake)
    monkeypatch.setattr(fleet_remote_shell, "hc", fake)
    return fake


def _fake_read(monkeypatch, data=None, error=None):
    def read(label, path, offset=0):
        assert (label, path) == ("mxn", OUT)
        if error:
            raise error
        return data[offset:] if offset == 0 else b""
    monkeypatch.setattr(fleet_remote_worker.fr, "read", read)


def test_run_script_opens_workspace_and_runs_sh(hc):
    assert fleet_remote_worker.run_script("mxn", "/h/t", "echo hi", OUT, "sl:golden small-1") == "w1"
    assert [c[0] for c in hc.calls] == ["on", "create_workspace", "run_in_pane", "off"]
    assert hc.calls[0] == ("on", "mxn") and hc.calls[-1] == ("off", "mxn")
    assert hc.calls[1] == ("create_workspace", "sl:golden small-1", "/h/t", {})
    assert hc.calls[2][1] == "p1"
    cmd = hc.calls[2][2]
    assert cmd.startswith("sh -c ")
    full = shlex.split(cmd)[2]
    assert "mkdir -p /h/t/.superlite/golden;" in full
    assert "cd /h/t && echo hi" in full
    assert f"{OUT}.tmp" in full and full.endswith(f"mv {OUT}.tmp {OUT}")


def test_run_script_wrapper_runs_under_sh(hc, tmp_path):
    cwd = tmp_path / "a dir"
    cwd.mkdir()
    out = tmp_path / "o d" / "attempt.out"
    fleet_remote_worker.run_script("mxn", str(cwd), "echo hi; exit 3", str(out), "t")
    cmd = hc.calls[2][2]
    subprocess.run(cmd, shell=True, check=True)
    assert out.read_text() == "hi\nexit 3\n"
    assert not (out.parent / "attempt.out.tmp").exists()


def test_run_script_closes_workspace_when_run_fails(hc):
    hc.run_error = herdr_client.HerdrError("exit", "x")
    with pytest.raises(herdr_client.HerdrError):
        fleet_remote_worker.run_script("mxn", "/h/t", "echo hi", OUT, "t")
    assert ("close_workspace", "w1") in hc.calls


def test_script_result_none_while_absent(monkeypatch):
    _fake_read(monkeypatch, b"")
    assert fleet_remote_worker.script_result("mxn", OUT) is None


def test_script_result_exit_line(monkeypatch):
    _fake_read(monkeypatch, b"row written\nexit 0\n")
    assert fleet_remote_worker.script_result("mxn", OUT) == (0, "row written")
    _fake_read(monkeypatch, b"golden: cannot read case x\nexit 2\n")
    assert fleet_remote_worker.script_result("mxn", OUT) == (2, "golden: cannot read case x")
    _fake_read(monkeypatch, b"partial\n")
    assert fleet_remote_worker.script_result("mxn", OUT) is None


def test_script_result_reads_every_chunk(monkeypatch):
    chunks = {0: b"line one\n", 9: b"exit 0\n"}

    def read(label, path, offset=0):
        return chunks.get(offset, b"")
    monkeypatch.setattr(fleet_remote_worker.fr, "read", read)
    assert fleet_remote_worker.script_result("mxn", OUT) == (0, "line one")


def test_script_result_remote_error_propagates(monkeypatch):
    _fake_read(monkeypatch, error=fleet_remote.RemoteError("mxn unreachable: ssh"))
    with pytest.raises(fleet_remote.RemoteError):
        fleet_remote_worker.script_result("mxn", OUT)


def test_close_script_swallows_herdr_error(hc):
    hc.close_error = herdr_client.HerdrError("x", "y")
    assert fleet_remote_worker.close_script("mxn", "w1") is None
    assert hc.calls == [("on", "mxn"), ("close_workspace", "w1"), ("off", "mxn")]


# --- fleet_remote_skills_read_905 -----------------------------------------------------------------------------------

def test_remote_worker_reads_its_machine_plugin_skills(fleet_remote_worker_world):
    started(fleet_remote_worker_world)
    argv = next(c for c in fleet_remote_worker_world.fh.calls if c[0] == "start_agent")[2]
    assert argv[0] == "--plugin-dir"
    i, j = argv.index("--allowedTools"), argv.index("--disallowedTools")
    assert "Read(/" + argv[1].rstrip("/") + "/skills/**)" in argv[i + 1:j]
    assert "Read(/" + fleet_roles.SKILLS.as_posix() + "/**)" not in argv
    assert argv.count("--allowedTools") == 1 and record(fleet_remote_worker_world)["launch"]["argv"] == argv


# --- fleet_remote_tree_path_1648 ------------------------------------------------------------------------------------

@pytest.fixture
def env_remote_tree_path(tmp_path, monkeypatch):
    home = tmp_path / "home"; home.mkdir()
    th = tmp_path / "t"; th.mkdir()
    proj = tmp_path / "proj"; proj.mkdir()
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    monkeypatch.setenv("FAKE_TREE_HOME", str(th))
    monkeypatch.setenv("FAKE_TREE_LOG", str(tmp_path / "log"))
    (home / "machine.json").write_text(json.dumps({"remote_tree": [TREE_REMOTE]}))
    return type("E", (), {"th": th, "proj": proj, "log": tmp_path / "log", "tmp": tmp_path})


def verbs(env):
    return [json.loads(x)["argv"][0] for x in env.log.read_text().splitlines()]


def test_tree_path_pushes_then_drops(env_remote_tree_path):
    assert fleet_remote.tree_path("mxn", env_remote_tree_path.proj, "r/w3", "abc") == str(env_remote_tree_path.th / "r/w3")
    assert verbs(env_remote_tree_path) == ["list", "push", "drop"]
    assert not (env_remote_tree_path.th / "r/w3").exists()


def test_drop_failure_blocks(env_remote_tree_path, monkeypatch):
    monkeypatch.setenv("FAKE_TREE_DROP_FAIL", "disk error")
    with pytest.raises(fleet_remote.RemoteError, match="mxn: remote_tree drop: disk error"):
        fleet_remote.tree_path("mxn", env_remote_tree_path.proj, "r/w3", "abc")


def ssh(env, body, monkeypatch):
    f = env.tmp / "ssh"; f.write_text("#!/bin/sh\n" + body + "\n"); f.chmod(f.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("SUPERLITE_SSH", str(f))
    monkeypatch.setattr(fleet_remote.hc, "machines", lambda: [{"label": "mxn", "target": "u@mxn", "enabled": True}])
    return f


def test_host_home(env_remote_tree_path, monkeypatch):
    ssh(env_remote_tree_path, 'echo "$@" > "$0.args"; printf %s /home/u', monkeypatch)
    assert fleet_remote.host_home("mxn") == "/home/u"
    assert (env_remote_tree_path.tmp / "ssh.args").read_text().strip() == '-o BatchMode=yes -o ConnectTimeout=10 u@mxn printf %s "$HOME"'


def test_host_home_failure(env_remote_tree_path, monkeypatch):
    ssh(env_remote_tree_path, "echo denied >&2; exit 255", monkeypatch)
    with pytest.raises(fleet_remote.RemoteError, match="mxn: cannot read the host home: denied"):
        fleet_remote.host_home("mxn")


def test_remote_home_and_repo_name_deleted():
    from superlite.fleet import remote_worker as rw
    assert not hasattr(fleet_remote, "remote_home") and not hasattr(rw, "_repo_name")


def test_existing_tree_is_kept(env_remote_tree_path):
    (env_remote_tree_path.th / "r/w3").mkdir(parents=True); (env_remote_tree_path.th / "r/w3/edit.txt").write_text("uncollected\n")
    with pytest.raises(fleet_remote.RemoteError, match="tree r/w3 exists on mxn; sl fleet collect or drop it first"):
        fleet_remote.tree_path("mxn", env_remote_tree_path.proj, "r/w3", "abc")
    assert (env_remote_tree_path.th / "r/w3/edit.txt").read_text() == "uncollected\n" and "drop" not in verbs(env_remote_tree_path)


def test_tree_name_differs_per_state_folder_and_per_call(tmp_path):
    a, b = tmp_path / "proj" / ".superlite", tmp_path / "proj" / "state2"
    assert fleet_remote.tree_name(a, "W1").split("/")[0] != fleet_remote.tree_name(b, "W1").split("/")[0]
    first, second = fleet_remote.tree_name(a, "W1"), fleet_remote.tree_name(a, "W1")
    assert first != second  # a reset W counter must not share a tree name with an earlier spawn
    assert first.startswith("proj-") and re.fullmatch(r"W1-[0-9a-f]{6}", first.split("/")[1])


# --- fleet_remote_worker --------------------------------------------------------------------------------------------

def test_spawn_calls_routed(fleet_remote_worker_world, capsys):
    r = started(fleet_remote_worker_world)
    assert r == {"id": "W1", "account": "claude1@box", "pane_id": "w6:p1", "agent": "superlite:researcher", "model": "sonnet", "role": "research", "machine": "box"}
    assert "W1 account=claude1@box pane=w6:p1 agent=superlite:researcher role=research machine=box" in capsys.readouterr().out
    inside, outside = fleet_remote_worker_world.fh.inside()
    assert outside == [] and any(c[0] == "start_agent" for c in inside)
    assert fleet_remote_worker_world.panes[0]["machine"] == "box"
    assert record(fleet_remote_worker_world)["state"] == "ready" and record(fleet_remote_worker_world)["machine"] == "box"


def test_spawn_argv_plugin_dir(fleet_remote_worker_world):
    started(fleet_remote_worker_world)
    argv = next(c for c in fleet_remote_worker_world.fh.calls if c[0] == "start_agent")[2]
    plugin = fleet_remote_worker_world.trees / "plugin"
    assert argv[0] == "--plugin-dir" and Path(argv[1]).parent == plugin and Path(argv[1]).is_dir()
    env = fleet_remote_worker_world.panes[0]["env"]; tree = str(fleet_remote_worker_world.trees / fleet_remote.tree_name(fleet_remote_worker_world.sd, "W1"))
    assert env["SUPERLITE_STATE_DIR"] == tree + "/.superlite" and "CLAUDE_CONFIG_DIR" not in env
    assert fleet_remote_worker_world.panes[0]["cwd"] == tree and Path(tree).is_dir()
    assert record(fleet_remote_worker_world)["remote"]["tree"] == tree and record(fleet_remote_worker_world)["remote"]["offset"] == 0


def test_spawn_maps_pushed_path(fleet_remote_worker_world):
    plan = plan_for(fleet_remote_worker_world)
    fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "implementer", "sonnet", fleet_remote_worker_world.proj, "box", task="T3", plan=str(plan))
    _, ref = start_files(fleet_remote_worker_world)
    tree = str(fleet_remote_worker_world.trees / fleet_remote.tree_name(fleet_remote_worker_world.sd, "W1"))
    assert tree in show(fleet_remote_worker_world, ref, ".superlite/prime.md") and record(fleet_remote_worker_world)["remote"]["tree"] == tree


def test_drop_failure_blocks_remote_worker(fleet_remote_worker_world, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_TREE_DROP_FAIL", "disk error")
    with pytest.raises(SystemExit) as e:
        started(fleet_remote_worker_world)
    assert e.value.code == 3 and "BLOCKED: fleet spawn: machine box: box: remote_tree drop: disk error" in capsys.readouterr().out


def test_spawn_keeps_an_existing_tree(fleet_remote_worker_world, capsys):
    tree = fleet_remote_worker_world.trees / fleet_remote.tree_name(fleet_remote_worker_world.sd, "W1"); tree.mkdir(parents=True); (tree / "edit.txt").write_text("uncollected\n")
    with pytest.raises(SystemExit) as e:
        started(fleet_remote_worker_world)
    out = capsys.readouterr().out
    assert e.value.code == 3 and f"tree {fleet_remote.tree_name(fleet_remote_worker_world.sd, 'W1')} exists on box; sl fleet collect or drop it first" in out
    assert (tree / "edit.txt").read_text() == "uncollected\n"
    assert all(json.loads(x)["argv"][0] != "drop" for x in (fleet_remote_worker_world.tmp / "log").read_text().splitlines())


def test_spawn_refusals(fleet_remote_worker_world, capsys):
    with pytest.raises(ValueError, match="role writer cannot run on a remote machine yet; remote roles: research, final-reviewer, implementer, fixer, package-reviewer"):
        fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "writer", None, fleet_remote_worker_world.proj, "box")
    with pytest.raises(SystemExit) as e:
        fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "research", None, fleet_remote_worker_world.proj, "down")
    assert e.value.code == 3 and "BLOCKED: fleet spawn: machine down: unreachable: ssh: refused" in capsys.readouterr().out
    assert fleet_remote_worker_world.panes == []


def test_send_brief(fleet_remote_worker_world, capsys):
    started(fleet_remote_worker_world)
    b = fleet_remote_worker_world.sd / "briefs" / "q.md"; b.write_text("question")
    assert fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", str(b), "Q1") == "Q1"
    prompt = next(c for c in fleet_remote_worker_world.fh.calls if c[0] == "prompt")
    tree = fleet_remote_worker_world.trees / fleet_remote.tree_name(fleet_remote_worker_world.sd, "W1")
    copy = tree / ".superlite/remote/W1/briefs/q.md"
    assert str(copy) in prompt[2] and str(fleet_remote_worker_world.proj) not in prompt[2]
    assert copy.read_text() == "question"
    assert record(fleet_remote_worker_world)["state"] == "busy" and record(fleet_remote_worker_world)["task"] == "Q1"
    assert any(c[0] == "prompt" for c in fleet_remote_worker_world.fh.inside()[0]) and all(c[0] != "prompt" for c in fleet_remote_worker_world.fh.inside()[1])
    out = fleet_remote_worker_world.tmp / "q.md"; out.write_text("x")
    with pytest.raises(OSError, match="must be inside .* for a remote worker"):
        fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", str(out), "Q2")


def test_final_reviewer_ships_packet_tests(fleet_remote_worker_world):
    fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "final-reviewer", None, fleet_remote_worker_world.proj, "box")
    b = fleet_remote_worker_world.sd / "briefs" / "review-packet.md"; b.write_text("p")
    (fleet_remote_worker_world.sd / "briefs" / "review-packet-tests.md").write_text("t")
    fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", str(b))
    tree = fleet_remote_worker_world.trees / fleet_remote.tree_name(fleet_remote_worker_world.sd, "W1") / ".superlite" / "briefs"
    copies = fleet_remote_worker_world.trees / fleet_remote.tree_name(fleet_remote_worker_world.sd, "W1") / ".superlite" / "remote" / "W1" / "briefs"
    assert (copies / "review-packet.md").is_file() and (copies / "review-packet-tests.md").read_text() == "t"
    (copies / "review-packet-tests.md").unlink(); (fleet_remote_worker_world.sd / "briefs" / "review-packet-tests.md").unlink()
    fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", str(b))
    assert not (copies / "review-packet-tests.md").exists()


def test_pushed_packet_is_mapped_to_the_remote_tree(fleet_remote_worker_world):
    fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "final-reviewer", None, fleet_remote_worker_world.proj, "box")
    shard = fleet_remote_worker_world.sd / "briefs" / "review-packet-tests.md"; shard.write_text(f"tests at {fleet_remote_worker_world.proj}/src/x.py")
    b = fleet_remote_worker_world.sd / "briefs" / "review-packet.md"; b.write_text(f"read {shard} in full; code in {fleet_remote_worker_world.proj}/src")
    fleet_remote_worker.send_brief(fleet_remote_worker_world.sd, "W1", str(b))
    tree = fleet_remote_worker_world.trees / fleet_remote.tree_name(fleet_remote_worker_world.sd, "W1"); copies = tree / ".superlite" / "remote" / "W1" / "briefs"
    packet, tests = (copies / "review-packet.md").read_text(), (copies / "review-packet-tests.md").read_text()
    assert f"read {copies / 'review-packet-tests.md'} in full; code in {tree}/src" == packet and tests == f"tests at {tree}/src/x.py"
    assert str(fleet_remote_worker_world.proj) not in packet + tests and (b.read_text() == f"read {shard} in full; code in {fleet_remote_worker_world.proj}/src")
    assert str(copies / "review-packet.md") in next(c for c in fleet_remote_worker_world.fh.calls if c[0] == "prompt")[2]


def test_states_and_synced_when_busy(fleet_remote_worker_world, monkeypatch):
    started(fleet_remote_worker_world)
    fleet_remote_worker_world.fh.agent_map = {"sl-proj-w1": "done", "sl-other": "idle"}
    name = record(fleet_remote_worker_world)["name"]; fleet_remote_worker_world.fh.agent_map = {name: "done"}
    assert fleet_remote_worker.states(fleet_remote_worker_world.sd) == {name: "done"}
    seen = []
    monkeypatch.setattr(fleet_remote, "sync", lambda sd, wid: seen.append(wid) or 0)
    assert seen == []
    d = json.loads((fleet_remote_worker_world.sd / "fleet.json").read_text()); d["workers"]["W1"]["state"] = "busy"; (fleet_remote_worker_world.sd / "fleet.json").write_text(json.dumps(d))
    fleet_remote_worker.states(fleet_remote_worker_world.sd); assert seen == ["W1"]


def test_states_down_machine_not_dead(fleet_remote_worker_world):
    started(fleet_remote_worker_world)
    fleet_remote_worker_world.fh.list_error = True
    name = record(fleet_remote_worker_world)["name"]
    assert fleet_remote_worker.states(fleet_remote_worker_world.sd) == {name: None}
    assert record(fleet_remote_worker_world)["state"] == "ready"


def test_states_skips_local_and_stopped(fleet_remote_worker_world):
    started(fleet_remote_worker_world)
    d = json.loads((fleet_remote_worker_world.sd / "fleet.json").read_text())
    d["workers"]["W2"] = {"name": "sl-local", "state": "busy", "pane_id": "p"}
    d["workers"]["W1"]["state"] = "stopped"; (fleet_remote_worker_world.sd / "fleet.json").write_text(json.dumps(d))
    assert fleet_remote_worker.states(fleet_remote_worker_world.sd) == {}


def test_stop(fleet_remote_worker_world, capsys):
    started(fleet_remote_worker_world)
    fleet_remote_worker.stop(fleet_remote_worker_world.sd, "W1")
    inside, outside = fleet_remote_worker_world.fh.inside()
    assert [c[0] for c in inside if c[0] in ("exit_agent", "close_pane")] == ["exit_agent", "close_pane"] and outside == []
    assert record(fleet_remote_worker_world)["state"] == "stopped" and not (fleet_remote_worker_world.trees / fleet_remote.tree_name(fleet_remote_worker_world.sd, "W1")).exists()


def test_drop_drops_the_recorded_name(fleet_remote_worker_world, monkeypatch):
    seen = []
    monkeypatch.setattr(fleet_remote, "drop", lambda label, project, name, *a, **k: seen.append((label, project, name)))
    fleet_remote_worker._drop("box", fleet_remote_worker_world.proj, "proj-abc123/W1-ffffff")
    assert seen == [("box", str(fleet_remote_worker_world.proj), "proj-abc123/W1-ffffff")]


def test_stop_failed_drop(fleet_remote_worker_world, capsys, monkeypatch):
    started(fleet_remote_worker_world)
    def boom(*a, **k): raise fleet_remote.RemoteError("box unreachable: x")
    monkeypatch.setattr(fleet_remote, "drop", boom)
    fleet_remote_worker.stop(fleet_remote_worker_world.sd, "W1")
    assert "W1 tree kept on box: box unreachable: x" in capsys.readouterr().err and record(fleet_remote_worker_world)["state"] == "stopped"


def test_spawn_accepts_trust_dialog_on_start(fleet_remote_worker_world):
    fleet_remote_worker_world.fh.start_error = "agent_not_ready"; fleet_remote_worker_world.fh.screen = "Yes, I trust this folder\n"
    r = started(fleet_remote_worker_world)
    assert r["id"] == "W1" and record(fleet_remote_worker_world)["state"] == "ready"
    assert any(c[0] == "send_keys" for c in fleet_remote_worker_world.fh.inside()[0]) and fleet_remote_worker_world.fh.inside()[1] == []


def test_spawn_drops_the_tree_when_open_pane_fails(fleet_remote_worker_world, capsys, monkeypatch):
    def boom(*a, **k): raise fleet_remote_worker_world.fh.HerdrError("create_failed", "no pane")
    monkeypatch.setattr(fleet_panes, "open_pane", boom)
    with pytest.raises(SystemExit) as e:
        started(fleet_remote_worker_world)
    assert e.value.code == 3 and not (fleet_remote_worker_world.trees / fleet_remote.tree_name(fleet_remote_worker_world.sd, "W1")).exists()


def test_spawn_drops_the_tree_when_startup_fails(fleet_remote_worker_world, monkeypatch):
    fleet_remote_worker_world.fh.start_error = "agent_start_failed"
    with pytest.raises(SystemExit) as e:
        started(fleet_remote_worker_world)
    assert e.value.code == 3 and not (fleet_remote_worker_world.trees / fleet_remote.tree_name(fleet_remote_worker_world.sd, "W1")).exists()


def test_spawn_blocked_survives_a_failed_drop(fleet_remote_worker_world, monkeypatch):
    def boom(*a, **k): raise fleet_remote.RemoteError("box unreachable: x")
    monkeypatch.setattr(fleet_remote, "drop", boom); fleet_remote_worker_world.fh.start_error = "agent_start_failed"
    with pytest.raises(SystemExit) as e:
        started(fleet_remote_worker_world)
    assert e.value.code == 3


def test_remote_send_brief_prints_one_line(fleet_remote_worker_world, capsys):
    started(fleet_remote_worker_world); capsys.readouterr()
    b = fleet_remote_worker_world.sd / "briefs" / "q.md"; b.write_text("question")
    assert fleet_io.send_brief(fleet_remote_worker_world.sd, "W1", str(b), "Q1") == "Q1"
    assert capsys.readouterr().out.splitlines() == ["W1 Q1 sent"]


def push_argv(world, wid="W1"):
    return [e["argv"] for e in map(json.loads, (world.tmp / "log").read_text().splitlines()) if e["argv"][0] == "push" and fleet_remote.tree_name(world.sd, wid) in e["argv"]][-1]  # the first push only reads the path (#1648)


def test_spawn_pushes_the_working_state(fleet_remote_worker_world):
    (fleet_remote_worker_world.proj / "kept.txt").write_text("new\n"); (fleet_remote_worker_world.proj / "fresh.txt").write_text("fresh\n")
    (fleet_remote_worker_world.proj / "gone.txt").unlink(); (fleet_remote_worker_world.sd / "notes.md").write_text("state\n")
    (fleet_remote_worker_world.proj / "sub").mkdir(); (fleet_remote_worker_world.proj / "sub" / "deep.txt").write_text("deep\n")
    started(fleet_remote_worker_world)
    names, ref = start_files(fleet_remote_worker_world)
    assert sorted(names) == ["fresh.txt", "kept.txt", "sub/deep.txt"]
    assert show(fleet_remote_worker_world, ref, "kept.txt") == "new"
    push = push_argv(fleet_remote_worker_world)
    assert push[push.index("--base") + 1] == fleet_remote_worker_world.git("rev-parse", ref) and "--file" not in push
    assert record(fleet_remote_worker_world)["remote"]["start"] == fleet_remote_worker_world.git("rev-parse", ref)


def test_spawn_git_failure_is_blocked(fleet_remote_worker_world, capsys, monkeypatch):
    monkeypatch.setattr(trees, "base_commit", lambda root: "deadbeef" * 5)
    with pytest.raises(SystemExit) as e:
        started(fleet_remote_worker_world)
    out = capsys.readouterr().out
    assert e.value.code == 3 and out.startswith("BLOCKED: fleet spawn: machine box: ") and "Traceback" not in out


def test_failed_final_push_drops_the_tree(fleet_remote_worker_world, capsys, monkeypatch):
    real, calls = fleet_remote.push, []
    def push(label, project, name, commit, files, *a, **k):
        calls.append(name)
        if name == fleet_remote.tree_name(fleet_remote_worker_world.sd, "W1") and calls.count(name) > 1:  # the first push is the path probe
            raise fleet_remote.RemoteError("final push failed")
        return real(label, project, name, commit, files, *a, **k)
    monkeypatch.setattr(fleet_remote, "push", push)
    with pytest.raises(SystemExit) as e:
        started(fleet_remote_worker_world)
    out = capsys.readouterr().out
    assert e.value.code == 3 and "BLOCKED: fleet spawn: machine box: final push failed" in out
    drops = [x for x in (fleet_remote_worker_world.tmp / "log").read_text().splitlines() if json.loads(x)["argv"][0] == "drop"]
    assert len(drops) == 2 and "kept on" not in out  # the probe drop and the error-path drop; the tree is gone


def test_start_commit_files_by_role(fleet_remote_worker_world):
    (fleet_remote_worker_world.proj / "src").mkdir(); (fleet_remote_worker_world.proj / "src" / "a.py").write_text("a\n"); (fleet_remote_worker_world.proj / "other.py").write_text("o\n")
    (fleet_remote_worker_world.proj / "kept.txt").write_text("edited\n")
    plan = plan_for(fleet_remote_worker_world)
    (fleet_remote_worker_world.sd / "test-cmd.json").write_text("{}"); (fleet_remote_worker_world.sd / "stable.json").write_text(f'{{"r": "{fleet_remote_worker_world.proj}"}}')
    r = fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "implementer", "sonnet", fleet_remote_worker_world.proj, "box", task="T3", plan=str(plan))
    names, ref = start_files(fleet_remote_worker_world)
    assert "src/a.py" in names and "other.py" not in names and show(fleet_remote_worker_world, ref, "kept.txt") == "old"
    assert {".superlite/prime.md", f".superlite/{plan.name}", ".superlite/test-cmd.json", ".superlite/stable.json"} <= set(names)
    rec = record(fleet_remote_worker_world)["remote"]
    assert rec["write"] is True and rec["owns"] == ["src/a.py", "tests/regression/**"] and rec["snapshot_ref"] == ref.replace("/start", "/stop")
    assert record(fleet_remote_worker_world)["account"] == "claude2@box" or record(fleet_remote_worker_world)["account"] == "claude1@box"
    # fixer: every changed and untracked file, no prime, mapped brief
    b = fleet_remote_worker_world.sd / "briefs" / "f.md"; b.write_text(f"fix {fleet_remote_worker_world.proj}/x")
    fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "fixer", "sonnet", fleet_remote_worker_world.proj, "box", brief=str(b))
    names2, ref2 = start_files(fleet_remote_worker_world, "W2")
    assert {"src/a.py", "other.py", "kept.txt", ".superlite/briefs/f.md"} <= set(names2) and ".superlite/prime.md" not in names2
    assert record(fleet_remote_worker_world, "W2")["remote"]["owns"] is None and record(fleet_remote_worker_world, "W2")["remote"]["write"] is True
    # research: working files, read-only
    fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "research", None, fleet_remote_worker_world.proj, "box")
    names3, _ = start_files(fleet_remote_worker_world, "W3")
    assert "other.py" in names3 and record(fleet_remote_worker_world, "W3")["remote"]["write"] is False


def test_prime_paths_mapped(fleet_remote_worker_world):
    plan = plan_for(fleet_remote_worker_world)
    plan.write_text(plan.read_text() + f"\nroot {fleet_remote_worker_world.proj}\n")
    fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "implementer", "sonnet", fleet_remote_worker_world.proj, "box", task="T3", plan=str(plan))
    names, ref = start_files(fleet_remote_worker_world)
    tree = str(fleet_remote_worker_world.trees / fleet_remote.tree_name(fleet_remote_worker_world.sd, "W1"))
    prime, pl = show(fleet_remote_worker_world, ref, ".superlite/prime.md"), show(fleet_remote_worker_world, ref, f".superlite/{plan.name}")
    assert str(fleet_remote_worker_world.proj) not in prime + pl and tree in prime and tree in pl
    assert f"{tree}/.superlite/plan.md" in prime or f"{tree}/.superlite/{plan.name}" in prime
    ask = next(c for c in fleet_remote_worker_world.fh.calls if c[0] == "prompt")[2]
    assert ask == f"Read {tree}/.superlite/prime.md, then reply READY"


def test_env_and_account(fleet_remote_worker_world):
    env = lambda: fleet_remote_worker_world.panes[-1]["env"]
    b = fleet_remote_worker_world.sd / "briefs" / "f.md"; b.write_text("fix")
    fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "fixer", "sonnet", fleet_remote_worker_world.proj, "box", brief=str(b))
    assert env()["SUPERLITE_REMOTE_SNAPSHOT"] == f"refs/superlite/remote/{fleet_remote.tree_name(fleet_remote_worker_world.sd, 'W1')}/stop" and "CLAUDE_CONFIG_DIR" not in env()
    assert fleet_remote_worker_world.picks[0]["remote_home"] == str(fleet_remote_worker_world.tmp / "rh")
    fleet_remote_worker_world.cfg["cdir"] = True
    fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "research", None, fleet_remote_worker_world.proj, "box")
    assert "SUPERLITE_REMOTE_SNAPSHOT" not in env()
    assert env()["CLAUDE_CONFIG_DIR"] == "/rh/.cfg2" and record(fleet_remote_worker_world, "W2")["account"] == "claude2@box"


def test_login_screen_blocked(fleet_remote_worker_world, capsys):
    fleet_remote_worker_world.fh.screen = "Select login method:\n1. Claude account"
    fleet_remote_worker_world.cfg["cdir"] = True
    with pytest.raises(SystemExit) as e:
        started(fleet_remote_worker_world)
    assert e.value.code == 3
    assert "BLOCKED: fleet spawn: machine box: account claude2 is not signed in on box" in capsys.readouterr().out
    assert any(c[0] == "close_pane" for c in fleet_remote_worker_world.fh.calls) and not (fleet_remote_worker_world.trees / fleet_remote.tree_name(fleet_remote_worker_world.sd, "W1")).exists()


def test_part1_research_still_works(fleet_remote_worker_world):
    r = started(fleet_remote_worker_world)
    assert r["role"] == "research" and r["machine"] == "box" and record(fleet_remote_worker_world)["state"] == "ready"
    assert record(fleet_remote_worker_world)["account"] == "claude1@box" and "default@" not in record(fleet_remote_worker_world)["account"]
    argv = next(c for c in fleet_remote_worker_world.fh.calls if c[0] == "start_agent")[2]
    assert argv[0] == "--plugin-dir"


def test_send_task_maps_paths(fleet_remote_worker_world):
    plan = plan_for(fleet_remote_worker_world)
    fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "implementer", "sonnet", fleet_remote_worker_world.proj, "box", task="T3", plan=str(plan))
    sl = str(fleet_remote_worker.SUPERLITE_ROOT) + "/skills/subagent-driven-development/scripts/sl"
    fleet_remote_worker.send_task(fleet_remote_worker_world.sd, "W1", str(plan), ["T3"], sl)
    msg = [c for c in fleet_remote_worker_world.fh.calls if c[0] == "prompt"][-1][2]
    tree = str(fleet_remote_worker_world.trees / fleet_remote.tree_name(fleet_remote_worker_world.sd, "W1"))
    assert str(fleet_remote_worker_world.proj) not in msg and tree in msg and str(fleet_remote_worker.SUPERLITE_ROOT) not in msg
    assert record(fleet_remote_worker_world)["state"] == "busy" and record(fleet_remote_worker_world)["task"] == "T3"
    assert any(c[0] == "prompt" for c in fleet_remote_worker_world.fh.inside()[0]) and all(c[0] != "prompt" for c in fleet_remote_worker_world.fh.inside()[1])


# (#1049)
def test_sealed_spawner_seals_the_remote_worker(fleet_remote_worker_world, monkeypatch):
    monkeypatch.setenv("GH_CONFIG_DIR", str(fleet_remote_worker_world.tmp / "gh"))
    started(fleet_remote_worker_world)
    tree = str(fleet_remote_worker_world.trees / fleet_remote.tree_name(fleet_remote_worker_world.sd, "W1"))
    s = f"{tree}/.superlite/{fleet.GH_SEAL_FILE}"
    argv = next(c for c in fleet_remote_worker_world.fh.calls if c[0] == "start_agent")[2]
    assert argv[0] == "--plugin-dir" and argv[2:4] == ["--settings", s] and argv.count("--settings") == 1
    names, ref = start_files(fleet_remote_worker_world)
    assert f".superlite/{fleet.GH_SEAL_FILE}" in names
    want = {"env": {**{k: "" for k in fleet.GH_TOKENS}, "GH_CONFIG_DIR": f"{tree}/.superlite/gh-config",
                  "SUPERLITE_FEEDBACK_FILING": "off"}}
    assert json.loads(show(fleet_remote_worker_world, ref, f".superlite/{fleet.GH_SEAL_FILE}")) == want
    assert "GH_CONFIG_DIR" not in fleet_remote_worker_world.panes[0]["env"] and record(fleet_remote_worker_world)["launch"]["argv"] == argv


def test_unsealed_spawner_starts_the_remote_worker_without_settings(fleet_remote_worker_world):
    started(fleet_remote_worker_world)
    argv = next(c for c in fleet_remote_worker_world.fh.calls if c[0] == "start_agent")[2]
    names, _ = start_files(fleet_remote_worker_world)
    assert "--settings" not in argv and f".superlite/{fleet.GH_SEAL_FILE}" not in names


def test_final_push_other_path_drops_the_tree(fleet_remote_worker_world, capsys, monkeypatch):
    real, calls = fleet_remote.push, []
    def push(label, project, name, commit, files, *a, **k):
        calls.append(name)
        out = real(label, project, name, commit, files, *a, **k)
        return out + "-other" if calls.count(name) > 1 else out  # the first push is the path probe
    monkeypatch.setattr(fleet_remote, "push", push)
    with pytest.raises(SystemExit) as e:
        started(fleet_remote_worker_world)
    assert e.value.code == 3 and "BLOCKED: fleet spawn: machine box: tree of " in capsys.readouterr().out
    drops = [x for x in (fleet_remote_worker_world.tmp / "log").read_text().splitlines() if json.loads(x)["argv"][0] == "drop"]
    assert len(drops) == 2  # the probe drop and the error-path drop


def test_unknown_task_drops_nothing_and_prints_no_kept_suffix(fleet_remote_worker_world, capsys):
    plan = plan_for(fleet_remote_worker_world)
    with pytest.raises(SystemExit) as e:
        fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "implementer", "sonnet", fleet_remote_worker_world.proj, "box", task="NOPE", plan=str(plan))
    out = capsys.readouterr().out
    drops = [x for x in (fleet_remote_worker_world.tmp / "log").read_text().splitlines() if json.loads(x)["argv"][0] == "drop"]
    assert e.value.code == 3 and "no task" in out and "kept on" not in out
    assert len(drops) == 1  # only tree_path's probe drop; the local error adds none


def test_host_home_failure_prints_no_kept_suffix(fleet_remote_worker_world, capsys, monkeypatch):
    def boom(label, timeout_s=20): raise fleet_remote.RemoteError("no home")
    monkeypatch.setattr(fleet_remote, "host_home", boom)
    with pytest.raises(SystemExit):
        started(fleet_remote_worker_world)
    out = capsys.readouterr().out
    assert "no home" in out and "kept on" not in out


# --- fleet_remote_worker_1109_1112 ----------------------------------------------------------------------------------

FALLBACK = {"GIT_AUTHOR_NAME": "superlite", "GIT_AUTHOR_EMAIL": "superlite@localhost", "GIT_COMMITTER_NAME": "superlite", "GIT_COMMITTER_EMAIL": "superlite@localhost"}


def also_plan(world):
    plan = plan_for(world)
    text = plan.read_text()
    assert "**Owns:** src/a.py" in text
    plan.write_text(text.replace("**Owns:** src/a.py", "**Owns:** src/a.py\n**Also-touches:** docs/n.md", 1))
    return plan


def test_record_owns_also_touches(fleet_remote_worker_world, monkeypatch):
    (fleet_remote_worker_world.proj / "docs").mkdir(); (fleet_remote_worker_world.proj / "docs" / "n.md").write_text("old\n")
    fleet_remote_worker_world.git("add", "docs/n.md"); fleet_remote_worker_world.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "docs")
    head = fleet_remote_worker_world.git("rev-parse", "HEAD")
    monkeypatch.setattr(fleet_remote_worker.trees, "base_commit", lambda root: head)
    (fleet_remote_worker_world.proj / "docs" / "n.md").write_text("new\n")
    plan = also_plan(fleet_remote_worker_world)
    fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "implementer", "sonnet", fleet_remote_worker_world.proj, "box", task="T3", plan=str(plan))
    assert record(fleet_remote_worker_world)["remote"]["owns"] == ["src/a.py", "docs/n.md", "tests/regression/**"]
    names, ref = start_files(fleet_remote_worker_world)
    assert show(fleet_remote_worker_world, ref, "docs/n.md") == "old"


def test_record_owns_without_also_touches_unchanged(fleet_remote_worker_world):
    plan = plan_for(fleet_remote_worker_world)
    fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "implementer", "sonnet", fleet_remote_worker_world.proj, "box", task="T3", plan=str(plan))
    assert record(fleet_remote_worker_world)["remote"]["owns"] == ["src/a.py", "tests/regression/**"]


def test_collect_applies_also_touches_edit(env):
    sha = host_snapshot(env, {"src/a.py": "two\n", "docs/n.md": "changed\n", "other.txt": "o\n"})
    worker(env, snap=sha, owns=("src/*.py", "docs/n.md", "tests/regression/**"))
    out = fleet_remote_collect.collect(env.sd, "W2", report())
    assert out["collected"]["applied"] == ["docs/n.md", "src/a.py"] or sorted(out["collected"]["applied"]) == ["docs/n.md", "src/a.py"]
    assert out["concerns"] == [f"remote changes outside the task not applied: other.txt (saved in {env.sd}/remote/W2/skipped/W2; commit_task W2 --claim F --ruling TEXT, then sl fleet collect W2 applies it)"]
    assert (env.proj / "src" / "a.py").read_text() == "two\n"
    assert (env.proj / "docs" / "n.md").read_text() == "changed\n"
    assert not (env.proj / "other.txt").exists()


def test_write_worker_env_has_local_identity(fleet_remote_worker_world):
    fleet_remote_worker_world.git("config", "user.name", "Ada Lead"); fleet_remote_worker_world.git("config", "user.email", "ada@example.com")
    b = fleet_remote_worker_world.sd / "briefs" / "f.md"; b.write_text("fix")
    fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "fixer", "sonnet", fleet_remote_worker_world.proj, "box", brief=str(b))
    want = {"GIT_AUTHOR_NAME": "Ada Lead", "GIT_AUTHOR_EMAIL": "ada@example.com", "GIT_COMMITTER_NAME": "Ada Lead", "GIT_COMMITTER_EMAIL": "ada@example.com"}
    assert {k: fleet_remote_worker_world.panes[0]["env"].get(k) for k in want} == want
    fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "research", None, fleet_remote_worker_world.proj, "box")
    env = fleet_remote_worker_world.panes[1]["env"]
    assert "GIT_AUTHOR_NAME" not in env and "GIT_COMMITTER_EMAIL" not in env


def test_git_ident_falls_back_without_config(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "missing")); monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for k in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(k, raising=False)
    d = tmp_path / "r"; d.mkdir()
    subprocess.run(["git", "init", "-q", str(d)], check=True)
    assert fleet_remote_worker.git_ident(d) == FALLBACK
    subprocess.run(["git", "-C", str(d), "config", "user.name", "Ada"], check=True)
    assert fleet_remote_worker.git_ident(d) == FALLBACK
    subprocess.run(["git", "-C", str(d), "config", "user.email", "a@e.com"], check=True)
    assert fleet_remote_worker.git_ident(d)["GIT_AUTHOR_EMAIL"] == "a@e.com"


@pytest.mark.parametrize("exc", [OSError("no git"), subprocess.TimeoutExpired(["git"], 1)])
def test_git_ident_falls_back_on_git_error(tmp_path, monkeypatch, exc):
    def boom(*a, **k): raise exc
    monkeypatch.setattr(fleet_remote_worker.subprocess, "run", boom)
    assert fleet_remote_worker.git_ident(tmp_path) == FALLBACK


# --- remote_claims_1156 ---------------------------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parents[2]
RULE = "- The files your task message's `Also edit` lines name are yours to edit too; commit_task commits them with your task."


def test_remote_owns_include_ledger_claims(fleet_remote_worker_world):
    plan = plan_for(fleet_remote_worker_world)
    (fleet_remote_worker_world.sd / "progress.md").write_text("- Ruling: T3 also commits c.py - why\n- Ruling: T3 also commits src/a.py - why\n")
    fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "implementer", "sonnet", fleet_remote_worker_world.proj, "box", task="T3", plan=str(plan))
    assert record(fleet_remote_worker_world)["remote"]["owns"] == ["src/a.py", "c.py", "tests/regression/**"]


def test_remote_send_task_passes_ledger(fleet_remote_worker_world, monkeypatch):
    plan = plan_for(fleet_remote_worker_world)
    fleet_remote_worker.spawn(fleet_remote_worker_world.sd, "implementer", "sonnet", fleet_remote_worker_world.proj, "box", task="T3", plan=str(plan))
    seen = {}
    def fake(*a, **k):
        seen.update(k); return "msg"
    monkeypatch.setattr(fleet_wire, "task_message", fake)
    monkeypatch.setattr(fleet_remote_worker, "_prompt", lambda *a, **k: None)
    fleet_remote_worker.send_task(fleet_remote_worker_world.sd, "W1", str(plan), ["T3"], "sl")
    assert seen["ledger"] == Path(fleet_remote_worker_world.sd) / "progress.md"


def test_implementer_rules_name_also_edit():
    for name in ("implementer.md", "implementer-haiku.md"):
        lines = (ROOT / "agents" / name).read_text().splitlines()
        i = next(n for n, l in enumerate(lines) if l.startswith("- Formatting: only when the project names a format command"))
        assert lines[i + 1] == RULE


def _collect_owns(env, monkeypatch, ledger):
    from helpers.fleet import worker, report
    from superlite.fleet import remote_collect as frc
    from superlite.fleet import state as fs
    worker(env, owns=("src/a.py", "tests/regression/**"), snap="abc")
    data = fs.load(env.sd); data["workers"]["W2"]["task"] = "T1,T3"; fs.save(env.sd, data)
    if ledger:
        (env.sd / "progress.md").write_text(ledger)
    seen = {}
    monkeypatch.setattr(frc.fr, "fetch", lambda *a, **k: "abc")
    def fake(project, start, sha, owns):
        seen["owns"] = owns
        return {"applied": [], "skipped": [], "conflicts": []}
    monkeypatch.setattr(frc.remote_apply, "apply", fake)
    frc.collect(env.sd, "W2", report())
    return seen["owns"]


def test_remote_collect_takes_claims_made_after_spawn(env, monkeypatch):
    owns = _collect_owns(env, monkeypatch, "- Ruling: T3 also commits c.py - why\n- Ruling: T3 also commits src/a.py - why\n- Ruling: T9 also commits d.py - why\n")
    assert owns.count("c.py") == 1 and "d.py" not in owns and owns.count("src/a.py") == 1


def test_remote_collect_without_ledger_owns_unchanged(env, monkeypatch):
    assert "c.py" not in _collect_owns(env, monkeypatch, None)
