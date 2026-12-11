"""Remote workers: collecting results."""
import json
import os
import pytest
import shutil
import subprocess
from pathlib import Path

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from _fixtures import FIXTURES
from helpers import SCRIPTS
from helpers.fleet import (
    claim, collect_change, env, frc, fs, git, host_snapshot, NAME, REF, report, saved_dir, stop, task_worker, TREE,
    worker,
)

from unit.fleet_support import append_stop, clock, collected, HOST_TREE, seed, seed as seed_953, syncing

from superlite.fleet import (
    cli as fleet_cli, io as fleet_io, remote_collect as fleet_remote_collect, state as fleet_state,
)
from superlite.workflow import commit_task


# --- fleet_collect_984 ----------------------------------------------------------------------------------------------

NO_RECORD = "remote worker W1 left no snapshot: no stop record of its task reached this machine within 45 s"
DONE = 'All done.\n\n```json\n{"status": "DONE", "files": ["src/a.py"], "concerns": []}\n```\n\nStatus: DONE\n'


def seed_collect(env, state="ready", task=None, last="T1", one_turn=False, machine="box", write=True, stops=(), collected=None, md=DONE):
    remote = {"label": "box", "name": NAME, "project": str(env.proj), "start": env.start, "snapshot_ref": REF, "write": write,
              "owns": ["src/*.py"], "tree": HOST_TREE, "sd": HOST_TREE + "/.superlite"}
    rec = {"state": state, "role": "implementer", "sent": 2000, "task": task, "last_task": last, "one_turn": one_turn}
    if machine:
        rec.update(machine=machine, remote=remote)
    fs.save(env.sd, {**fs.default(), "workers": {"W1": rec}})
    d = env.sd / "remote" / "W1"
    d.mkdir(parents=True, exist_ok=True)
    (d / "metrics.jsonl").write_text("".join(json.dumps({"ev": "stop", "agent_id": "W1", **s}) + "\n" for s in stops))
    rd = env.sd / "fleet" / "reports"
    rd.mkdir(parents=True, exist_ok=True)
    if md is not None:
        (rd / "T1.md").write_text(md)
    j = {"status": "BLOCKED", "findings": [], "concerns": [NO_RECORD], "id": "W1", "label": "T1", "role": "implementer", "source": "transcript", "report": str(rd / "T1.md")}
    if collected:
        j["collected"] = collected
    (rd / "T1.json").write_text(json.dumps(j))
    return rd


@pytest.fixture
def calls(monkeypatch):
    out = {"stop": [], "worker": []}
    monkeypatch.setattr(fleet_io, "_remote", lambda: type("R", (), {"stop": staticmethod(lambda sd, wid: out["stop"].append(wid))}))
    monkeypatch.setattr(fleet_io, "_stop_worker", lambda sd, wid: out["worker"].append(wid))
    return out


def patch_sync(env, monkeypatch, snapshot=True):
    sha = host_snapshot(env, {"src/a.py": "two\n"}) if snapshot else None
    calls = []

    def sync(sd, wid):
        calls.append(wid)
        if snapshot and len(calls) == 1:
            with open(env.sd / "remote" / "W1" / "metrics.jsonl", "a") as fh:
                fh.write(json.dumps({"ev": "stop", "agent_id": "W1", "t": 2600, "snapshot": sha}) + "\n")
        return 0
    monkeypatch.setattr(frc.fr, "sync", sync)
    t = [100.0]
    monkeypatch.setattr(frc, "now_s", lambda: t[0])
    monkeypatch.setattr(frc, "sleep", lambda s: t.__setitem__(0, t[0] + s))
    return sha, calls


def test_collect_brings_late_snapshot_home(env, monkeypatch, calls, capsys):
    rd = seed_collect(env)
    sha, sync_calls = patch_sync(env, monkeypatch)
    md = (rd / "T1.md").read_text()
    assert fleet_io.recollect(env.sd, "W1") == 0
    assert capsys.readouterr().out == f"W1 T1 DONE findings=0 {rd}/T1.json\n"
    j = json.loads((rd / "T1.json").read_text())
    assert j["status"] == "DONE" and "concerns" not in j or not j.get("concerns")
    assert j["collected"]["sha"] == sha
    assert fs.load(env.sd)["workers"]["W1"]["remote"]["collected"] == sha
    assert calls["stop"] == ["W1"] and (rd / "T1.md").read_text() == md


def test_collect_still_blocked_exit_3(env, monkeypatch, calls, capsys):
    rd = seed_collect(env)
    patch_sync(env, monkeypatch, snapshot=False)
    assert fleet_io.recollect(env.sd, "W1") == 3
    assert capsys.readouterr().out == f"W1 T1 BLOCKED findings=0 concerns=1 {rd}/T1.json\n"
    j = json.loads((rd / "T1.json").read_text())
    assert len(j["concerns"]) == 1 and "no stop record of its task" in j["concerns"][0] and "sl fleet collect W1" in j["concerns"][0]
    assert calls["stop"] == [] and calls["worker"] == []


def test_collect_already_collected(env, monkeypatch, calls, capsys):
    rd = seed_collect(env, collected={"applied": [], "skipped": [], "sha": "abc"})
    sha, sync_calls = patch_sync(env, monkeypatch)
    assert fleet_io.recollect(env.sd, "W1") == 0
    assert capsys.readouterr().out == f"W1 T1 already collected: {rd}/T1.json\n"
    assert sync_calls == [] and calls["stop"] == []


def test_collect_one_turn_worker_stopped(env, monkeypatch, calls, capsys):
    seed_collect(env, one_turn=True)
    patch_sync(env, monkeypatch)
    assert fleet_io.recollect(env.sd, "W1") == 0
    assert calls["worker"] == ["W1"]


@pytest.mark.parametrize("kw,wid,msg", [
    ({}, "W9", "error: unknown worker W9"),
    ({"machine": None}, "W1", "error: W1 is not a remote write worker: nothing to collect"),
    ({"state": "busy", "task": "T1"}, "W1", "error: W1 is busy on T1; run sl fleet wait W1 first"),
    ({"state": "stopped"}, "W1", "error: W1 is stopped: its remote tree is gone"),
    ({"last": None}, "W1", "error: W1 has no collected report; run sl fleet wait W1 first"),
    ({"md": None}, "W1", "error: W1 T1: no report file in {rd}"),
    ({"md": "Need more.\n\nStatus: NEEDS_CONTEXT\n"}, "W1", "error: W1 T1 is NEEDS_CONTEXT: nothing to collect"),
])
def test_collect_refusals(env, monkeypatch, calls, capsys, kw, wid, msg):
    rd = seed_collect(env, **kw)
    before = {p.name: p.read_text() for p in rd.iterdir()}
    sha, sync_calls = patch_sync(env, monkeypatch)
    assert fleet_io.recollect(env.sd, wid) == 2
    cap = capsys.readouterr()
    assert cap.out == "" and cap.err == msg.format(rd=rd) + "\n"
    assert {p.name: p.read_text() for p in rd.iterdir()} == before
    assert sync_calls == [] and calls["stop"] == []


def test_fleet_cli_collect(env, monkeypatch, capsys):
    seen = []
    monkeypatch.setattr(fleet_io, "recollect", lambda sd, wid: seen.append(wid) or 3)
    seed_collect(env)
    assert fleet_cli.main(["collect", "W1", "--plan", str(env.sd)]) == 3
    assert seen == ["W1"]
    with pytest.raises(SystemExit):
        fleet_cli.main(["--help"])
    assert "collect" in capsys.readouterr().out


def test_docs_name_fleet_collect():
    fleet = (Path(__file__).resolve().parents[2] / "docs" / "fleet.md").read_text(encoding="utf-8")
    assert "`fleet collect Wn [--plan P]`" in fleet
    assert "(on, off, status, spawn, placement, stop, name, report, collect, send, keys, wait, run, restore, resume)" in fleet


# --- fleet_remote_collect -------------------------------------------------------------------------------------------

def test_collect_applies(env):
    sha = host_snapshot(env, {"src/a.py": "two\n", "docs/n.md": "changed\n"})
    worker(env, snap=sha)
    out = fleet_remote_collect.collect(env.sd, "W2", report())
    assert out["status"] == "DONE"
    assert out["collected"] == {"applied": ["src/a.py"], "skipped": ["docs/n.md"], "sha": sha}
    assert out["concerns"] == [f"remote changes outside the task not applied: docs/n.md (saved in {env.sd}/remote/W2/skipped/W2; commit_task W2 --claim F --ruling TEXT, then sl fleet collect W2 applies it)"]
    assert (env.proj / "src" / "a.py").read_text() == "two\n"
    assert (env.proj / "docs" / "n.md").read_text() == "n\n"
    assert collected(env) == sha


def test_collect_twice_applies_once(env):
    sha = host_snapshot(env, {"src/a.py": "two\n"})
    worker(env, snap=sha)
    fleet_remote_collect.collect(env.sd, "W2", report())
    (env.proj / "src" / "a.py").write_text("local later\n")
    r = report()
    assert fleet_remote_collect.collect(env.sd, "W2", r) == report()
    assert (env.proj / "src" / "a.py").read_text() == "local later\n"


def test_collect_conflict_blocked(env):
    sha = host_snapshot(env, {"src/a.py": "two\n"})
    worker(env, snap=sha)
    (env.proj / "src" / "a.py").write_text("local\n")
    out = fleet_remote_collect.collect(env.sd, "W2", report())
    assert out["status"] == "BLOCKED"
    assert out["concerns"] == [f"remote changes conflict with local edits: src/a.py (kept at {sha}); sl fleet collect W2 retries once those local edits are resolved"]
    assert (env.proj / "src" / "a.py").read_text() == "local\n"
    assert collected(env) is None


def test_collect_read_only_untouched(env):
    sha = host_snapshot(env, {"src/a.py": "two\n"})
    worker(env, write=False, snap=sha)
    assert fleet_remote_collect.collect(env.sd, "W2", report()) == report()
    worker(env, snap=sha, machine=None)
    assert fleet_remote_collect.collect(env.sd, "W2", report()) == report()
    assert (env.proj / "src" / "a.py").read_text() == "one\n"


def test_collect_no_snapshot(env, monkeypatch):
    worker(env, snap=None)
    out = fleet_remote_collect.collect(env.sd, "W2", report())
    assert out["status"] == "BLOCKED" and out["concerns"][0].startswith("remote worker W2 left no snapshot: its stop hook took none")
    t = [0.0]
    monkeypatch.setattr(fleet_remote_collect, "now_s", lambda: t[0])
    monkeypatch.setattr(fleet_remote_collect, "sleep", lambda s: t.__setitem__(0, t[0] + s))
    monkeypatch.setattr(fleet_remote_collect.fr, "sync", lambda sd, wid: 0)
    (env.sd / "remote" / "W2" / "metrics.jsonl").unlink()
    worker(env)  # no mirrored record at all
    assert fleet_remote_collect.collect(env.sd, "W2", report())["concerns"][0].startswith("remote worker W2 left no snapshot: no stop record of its task")


def test_collect_fetch_error(env):
    worker(env, snap="deadbeef")  # no host tree: fetch fails
    out = fleet_remote_collect.collect(env.sd, "W2", report())
    assert out["status"] == "BLOCKED"
    assert out["concerns"][0].startswith("cannot fetch W2's work: box: remote_tree fetch:")
    assert collected(env) is None


def test_collect_regression_prefix_nested(env):
    sha = host_snapshot(env, {"src/a.py": "two\n", "tests/regression/a/b.py": "x\n"})
    worker(env, snap=sha)
    out = fleet_remote_collect.collect(env.sd, "W2", report())
    assert out["collected"]["applied"] == ["src/a.py", "tests/regression/a/b.py"]
    assert (env.proj / "tests" / "regression" / "a" / "b.py").read_text() == "x\n"


def test_collect_apply_oserror_blocked(env, monkeypatch):
    sha = host_snapshot(env, {"src/a.py": "two\n"})
    worker(env, snap=sha)

    def boom(*a, **k):
        raise IsADirectoryError("src/a.py")
    monkeypatch.setattr(fleet_remote_collect.remote_apply, "apply", boom)
    out = fleet_remote_collect.collect(env.sd, "W2", report())
    assert out["status"] == "BLOCKED"
    assert out["concerns"][0].startswith("cannot apply W2's work:")
    assert collected(env) is None


def test_collect_sha_mismatch_blocked(env):
    sha = host_snapshot(env, {"src/a.py": "two\n"})
    snap = "f" * 40
    worker(env, snap=snap)
    out = fleet_remote_collect.collect(env.sd, "W2", report())
    assert out["status"] == "BLOCKED"
    assert out["concerns"] == [f"fetched {sha} but the stop record names {snap}"]
    assert (env.proj / "src" / "a.py").read_text() == "one\n"
    assert collected(env) is None


# --- fleet_remote_collect_953 ---------------------------------------------------------------------------------------

def test_ready_snapshot_before_sent_is_not_the_task(env, monkeypatch):
    clock(monkeypatch)
    sha = host_snapshot(env, {"src/a.py": "two\n"})
    seed(env, 2000, [{"t": 1000, "snapshot": "a" * 40}])
    calls = syncing(monkeypatch, lambda n: append_stop(env, t=2500, snapshot=sha) if n == 1 else None)
    out = frc.collect(env.sd, "W2", report())
    assert out["status"] == "DONE" and out["collected"]["sha"] == sha
    assert (env.proj / "src" / "a.py").read_text() == "two\n"
    assert calls == ["W2"] and collected(env) == sha


def test_late_stop_record_is_waited_for(env, monkeypatch):
    t = clock(monkeypatch)
    sha = host_snapshot(env, {"src/a.py": "two\n"})
    seed(env, 2000, [])
    calls = syncing(monkeypatch, lambda n: append_stop(env, t=2600, snapshot=sha) if n == 3 else None)
    out = frc.collect(env.sd, "W2", report())
    assert out["collected"]["applied"] == ["src/a.py"] and len(calls) == 3
    assert t[0] - 100 == 4


def test_no_stop_record_within_wait_blocked(env, monkeypatch):
    t = clock(monkeypatch)
    seed(env, 2000, [{"t": 1000, "snapshot": "a" * 40}])
    calls = syncing(monkeypatch)
    out = frc.collect(env.sd, "W2", report())
    assert out["status"] == "BLOCKED"
    assert out["concerns"] == [f"remote worker W2 left no snapshot: no stop record of its task reached this machine within 45 s; its tree {HOST_TREE} stays on box (snapshot ref {REF}); sl fleet collect W2 brings it home once its stop record lands"]
    assert 45 <= t[0] - 100 <= 47 and len(calls) >= 20
    assert collected(env) is None


def test_stop_record_without_snapshot_blocked_at_once(env, monkeypatch):
    t = clock(monkeypatch)
    seed(env, 2000, [{"t": 2500}])
    calls = syncing(monkeypatch)
    out = frc.collect(env.sd, "W2", report())
    assert out["status"] == "BLOCKED"
    assert out["concerns"] == [f"remote worker W2 left no snapshot: its stop hook took none (remote_apply snapshot failed or ran past 30 s); its tree {HOST_TREE} stays on box; retaking it there failed: its record names no host tree or plugin tree; sl fleet collect W2 retries"]
    assert calls == [] and t[0] == 100


def test_sync_error_counts_as_nothing_new(env, monkeypatch):
    clock(monkeypatch)
    seed(env, 2000, [])

    def boom(sd, wid):
        raise frc.fr.RemoteError("box unreachable")
    monkeypatch.setattr(frc.fr, "sync", boom)
    out = frc.collect(env.sd, "W2", report())
    assert out["status"] == "BLOCKED" and "no stop record of its task" in out["concerns"][0]


# --- fleet_remote_collect_984 ---------------------------------------------------------------------------------------

def test_sync_first_reads_late_record(env, monkeypatch):
    sha = host_snapshot(env, {"src/a.py": "two\n"})
    readings = iter([100.0, 100.0 + frc.WAIT_S + 1])
    calls = []

    def sync(sd, wid):
        calls.append(wid)
        if len(calls) == 1:
            append_stop(env, t=2600, snapshot=sha)
        return 0
    monkeypatch.setattr(frc.fr, "sync", sync)
    monkeypatch.setattr(frc, "now_s", lambda: next(readings, 1000.0))
    monkeypatch.setattr(frc, "sleep", lambda s: None)
    seed(env, 2000, [])
    out = frc.collect(env.sd, "W2", report(), sync=True)
    assert out["status"] == "DONE" and out["collected"]["sha"] == sha
    assert calls == ["W2"] and collected(env) == sha


def test_sync_false_stays_blocked_in_same_setup(env, monkeypatch):
    sha = host_snapshot(env, {"src/a.py": "two\n"})
    readings = iter([100.0, 100.0 + frc.WAIT_S + 1])
    calls = []

    def sync(sd, wid):
        calls.append(wid)
        if len(calls) == 1:
            append_stop(env, t=2600, snapshot=sha)
        return 0
    monkeypatch.setattr(frc.fr, "sync", sync)
    monkeypatch.setattr(frc, "now_s", lambda: next(readings, 1000.0))
    monkeypatch.setattr(frc, "sleep", lambda s: None)
    seed(env, 2000, [])
    out = frc.collect(env.sd, "W2", report())
    assert out["status"] == "BLOCKED" and "no stop record of its task" in out["concerns"][0]
    assert calls == [] and collected(env) is None


def test_no_record_concern_names_fleet_collect(env, monkeypatch):
    clock(monkeypatch)
    seed(env, 2000, [{"t": 1000, "snapshot": "a" * 40}])
    syncing(monkeypatch)
    out = frc.collect(env.sd, "W2", report())
    assert out["concerns"] == [f"remote worker W2 left no snapshot: no stop record of its task reached this machine within 45 s; its tree {HOST_TREE} stays on box (snapshot ref {REF}); sl fleet collect W2 brings it home once its stop record lands"]


def test_fetch_and_conflict_concerns_name_fleet_collect(env, monkeypatch):
    clock(monkeypatch)
    seed(env, 2000, [{"t": 2500, "snapshot": "b" * 40}])

    def down(*a, **k):
        raise frc.fr.RemoteError("down")
    monkeypatch.setattr(frc.fr, "fetch", down)
    assert frc.collect(env.sd, "W2", report())["concerns"] == ["cannot fetch W2's work: down; sl fleet collect W2 retries"]
    monkeypatch.setattr(frc.fr, "fetch", lambda *a, **k: "b" * 40)
    monkeypatch.setattr(frc.remote_apply, "apply", lambda *a, **k: {"conflicts": ["a.py"], "applied": [], "skipped": []})
    kept = "b" * 40
    assert frc.collect(env.sd, "W2", report())["concerns"] == [f"remote changes conflict with local edits: a.py (kept at {kept}); sl fleet collect W2 retries once those local edits are resolved"]


def test_hook_took_none_without_plugin_tree(env, monkeypatch):
    clock(monkeypatch)
    seed(env, 2000, [{"t": 2500}])
    syncing(monkeypatch)
    out = frc.collect(env.sd, "W2", report())
    assert out["concerns"] == [f"remote worker W2 left no snapshot: its stop hook took none (remote_apply snapshot failed or ran past 30 s); its tree {HOST_TREE} stays on box; retaking it there failed: its record names no host tree or plugin tree; sl fleet collect W2 retries"]


def collect_saved(env, files):
    sha = host_snapshot(env, files)
    task_worker(env, sha)
    return frc.collect(env.sd, "W2", report())


def test_collect_saves_skipped_edit(env):
    out = collect_saved(env, {"src/a.py": "two\n", "other.txt": "o\n"})
    assert out["collected"]["applied"] == ["src/a.py"]
    assert (saved_dir(env) / "new" / "other.txt").read_text() == "o\n"
    assert frc.saved(env.sd, "W2") == [saved_dir(env)]
    c = out["concerns"][0]
    assert str(saved_dir(env)) in c and "sl fleet collect W2" in c and "commit_task T1 --claim F" in c


def test_stopped_worker_grant_applies_claimed(env, capsys):
    collect_saved(env, {"src/a.py": "two\n", "other.txt": "o\n"})
    stop(env)
    claim(env, "other.txt")
    assert fleet_io.recollect(env.sd, "W2") == 0
    assert (env.proj / "other.txt").read_text() == "o\n"
    assert not saved_dir(env).exists()
    assert "granted: other.txt" in capsys.readouterr().out


def test_grant_without_claim_exits_3(env, capsys):
    collect_saved(env, {"src/a.py": "two\n", "other.txt": "o\n"})
    stop(env)
    assert fleet_io.recollect(env.sd, "W2") == 3
    assert not (env.proj / "other.txt").exists()
    assert "commit_task T1 --claim other.txt" in capsys.readouterr().out
    assert saved_dir(env).exists()


def test_grant_conflict_writes_nothing(env, capsys):
    collect_saved(env, {"src/a.py": "two\n", "other.txt": "o\n", "docs/n.md": "changed\n"})
    stop(env)
    claim(env, "other.txt", "docs/n.md")
    (env.proj / "other.txt").write_text("mine\n")
    assert fleet_io.recollect(env.sd, "W2") == 3
    assert (env.proj / "other.txt").read_text() == "mine\n"
    assert (env.proj / "docs" / "n.md").read_text() == "n\n"
    assert saved_dir(env).exists()
    assert "conflict: other.txt" in capsys.readouterr().out


def test_grant_deletion_and_binary(env):
    sha = host_snapshot(env, {"src/a.py": "two\n"})
    host = env.trees / "p-1a2b3c" / "W2"
    data = bytes(range(256))
    (host / "img.bin").write_bytes(data)
    os.symlink("src/a.py", host / "lnk")
    (host / "docs" / "n.md").unlink()
    git(host, "add", "-A"); git(host, "commit", "-q", "-m", "more")
    sha = git(host, "rev-parse", "HEAD")
    git(host, "update-ref", REF, sha)
    task_worker(env, sha)
    frc.collect(env.sd, "W2", report())
    assert (env.proj / "docs" / "n.md").exists()
    stop(env)
    claim(env, "docs/n.md", "img.bin", "lnk")
    assert fleet_io.recollect(env.sd, "W2") == 0
    assert not (env.proj / "docs" / "n.md").exists()
    assert (env.proj / "img.bin").read_bytes() == data
    assert os.readlink(env.proj / "lnk") == "src/a.py"
    assert not saved_dir(env).exists()


def test_superlite_paths_not_saved(env):
    out = collect_saved(env, {"src/a.py": "two\n", ".superlite/x.json": "{}\n"})
    assert frc.saved(env.sd, "W2") == []
    assert out["concerns"] == ["remote changes outside the task not applied: .superlite/x.json"]


def test_stopped_without_saved_still_refused(env, capsys):
    collect_saved(env, {"src/a.py": "two\n"})
    stop(env)
    assert fleet_io.recollect(env.sd, "W2") == 2
    cap = capsys.readouterr()
    assert "its remote tree is gone" in cap.err + cap.out


def chmod_x(host):
    (host / "docs" / "n.md").chmod(0o755)
    git(host, "add", "-A")


def test_grant_mode_only_change_sets_exec_bit(env):
    collect_change(env, chmod_x)
    claim(env, "docs/n.md")
    assert fleet_io.recollect(env.sd, "W2") == 0
    assert os.access(env.proj / "docs" / "n.md", os.X_OK)


def test_grant_local_chmod_is_conflict(env, capsys):
    def edit(host):
        (host / "docs" / "n.md").write_text("changed\n")
        git(host, "add", "-A")
    collect_change(env, edit)
    claim(env, "docs/n.md")
    (env.proj / "docs" / "n.md").chmod(0o755)
    assert fleet_io.recollect(env.sd, "W2") == 3
    assert (env.proj / "docs" / "n.md").read_text() == "n\n"
    assert "conflict: docs/n.md" in capsys.readouterr().out


def test_grant_file_becomes_symlink(env):
    def edit(host):
        (host / "docs" / "n.md").unlink()
        os.symlink("../src/a.py", host / "docs" / "n.md")
        git(host, "add", "-A")
    collect_change(env, edit)
    claim(env, "docs/n.md")
    assert fleet_io.recollect(env.sd, "W2") == 0
    assert os.readlink(env.proj / "docs" / "n.md") == "../src/a.py"


def test_grant_file_becomes_folder(env):
    def edit(host):
        (host / "docs" / "n.md").unlink()
        (host / "docs" / "n.md").mkdir()
        (host / "docs" / "n.md" / "x.md").write_text("x\n")
        git(host, "add", "-A")
    collect_change(env, edit)
    claim(env, "docs/n.md", "docs/n.md/x.md")
    assert fleet_io.recollect(env.sd, "W2") == 0
    assert (env.proj / "docs" / "n.md" / "x.md").read_text() == "x\n"
    assert not saved_dir(env).exists()


@pytest.mark.parametrize("blocker", ["folder_at_path", "file_at_parent"])
def test_grant_entry_in_the_way_is_conflict(env, capsys, blocker):
    collect_saved(env, {"src/a.py": "two\n", "aaa.txt": "a\n", "new/f.txt": "f\n"})
    stop(env)
    claim(env, "aaa.txt", "new/f.txt")
    if blocker == "folder_at_path":
        (env.proj / "new" / "f.txt").mkdir(parents=True)
    else:
        (env.proj / "new").write_text("mine\n")
    assert fleet_io.recollect(env.sd, "W2") == 3
    assert not (env.proj / "aaa.txt").exists()
    assert "conflict: new/f.txt" in capsys.readouterr().out


def test_grant_failed_write_keeps_set_regrantable(env, capsys, monkeypatch):
    collect_saved(env, {"src/a.py": "two\n", "a.txt": "a\n", "b.txt": "b\n"})
    stop(env)
    claim(env, "a.txt", "b.txt")
    real = frc.remote_apply._put

    def flaky(lp, data, mode):
        if lp.name == "b.txt":
            raise PermissionError("denied")
        real(lp, data, mode)
    monkeypatch.setattr(frc.remote_apply, "_put", flaky)
    assert fleet_io.recollect(env.sd, "W2") == 3
    assert "not applied: denied" in capsys.readouterr().out
    monkeypatch.setattr(frc.remote_apply, "_put", real)
    assert fleet_io.recollect(env.sd, "W2") == 0
    assert (env.proj / "b.txt").read_text() == "b\n" and not saved_dir(env).exists()


def test_grant_exit_code_ignores_set_order(env):
    collect_saved(env, {"src/a.py": "two\n", "other.txt": "o\n"})
    stop(env)
    first = saved_dir(env).parent / "A1"  # sorts before T1, nothing of it claimed
    shutil.copytree(saved_dir(env), first)
    man = json.loads((first / "manifest.json").read_text())
    (first / "manifest.json").write_text(json.dumps({**man, "label": "T9", "tasks": ["T9"]}))
    claim(env, "other.txt")
    assert fleet_io.recollect(env.sd, "W2") == 0
    assert (env.proj / "other.txt").read_text() == "o\n"


def test_save_failure_becomes_concern(env, monkeypatch):
    def boom(*a):
        raise RuntimeError("git cat-file failed: TimeoutExpired")
    monkeypatch.setattr(frc, "_save", boom)
    sha = host_snapshot(env, {"src/a.py": "two\n", "other.txt": "o\n"})
    task_worker(env, sha)
    out = frc.collect(env.sd, "W2", report())
    assert out["collected"]["applied"] == ["src/a.py"]
    kept = sha
    assert out["concerns"] == [f"remote changes outside the task not applied: other.txt (not saved: git cat-file failed: TimeoutExpired; kept at {kept})"]


def test_gitlink_not_saved(env):
    def edit(host):
        git(host, "update-index", "--add", "--cacheinfo", f"160000,{env.start},vendor")
    out = collect_change(env, edit)
    assert frc.saved(env.sd, "W2") == []
    assert out["concerns"] == ["remote changes outside the task not applied: vendor"]


def test_grant_folder_becomes_file(env):
    def edit(host):
        (host / "docs" / "n.md").unlink()
        (host / "docs").rmdir()
        (host / "docs").write_text("flat\n")
        git(host, "add", "-A")
    collect_change(env, edit)
    claim(env, "docs", "docs/n.md")
    assert fleet_io.recollect(env.sd, "W2") == 0
    assert (env.proj / "docs").read_text() == "flat\n"
    assert not saved_dir(env).exists()


def test_grant_through_folder_claim(env, capsys):
    collect_saved(env, {"src/a.py": "two\n", "extra/x.txt": "x\n", "other.txt": "o\n"})
    stop(env)
    claim(env, "extra/")
    assert fleet_io.recollect(env.sd, "W2") == 0
    assert (env.proj / "extra" / "x.txt").read_text() == "x\n"
    assert not (env.proj / "other.txt").exists()
    assert "granted: extra/x.txt" in capsys.readouterr().out


def test_grant_suggests_quoted_claim_for_spaced_path(env, capsys):
    collect_saved(env, {"src/a.py": "two\n", "a b.txt": "s\n", "other.txt": "o\n"})
    stop(env)
    assert fleet_io.recollect(env.sd, "W2") == 3
    out = capsys.readouterr().out
    assert "W2 T1 still outside the task: a b.txt, other.txt; commit_task T1 --claim 'a b.txt' --ruling TEXT, then sl fleet collect W2\n" in out
    assert "has a space in its path" not in out


def test_grant_deleted_spaced_path_is_claimable(env, capsys):
    (env.proj / "docs" / "o ld.md").write_text("old\n")
    git(env.proj, "add", "-A"); git(env.proj, "commit", "-q", "-m", "spaced")
    env.start = git(env.proj, "rev-parse", "HEAD")
    collect_change(env, lambda host: (host / "docs" / "o ld.md").unlink() or git(host, "add", "-A"))
    assert fleet_io.recollect(env.sd, "W2") == 3
    out = capsys.readouterr().out
    assert "W2 T1 still outside the task: docs/o ld.md; commit_task T1 --claim 'docs/o ld.md' --ruling TEXT, then sl fleet collect W2\n" in out
    assert "has a space in its path" not in out


def test_grant_claimed_spaced_path(env, capsys, monkeypatch):
    collect_saved(env, {"src/a.py": "two\n", "a b.txt": "s\n"})
    stop(env)
    plan = env.proj / "plan.md"
    plan.write_text("# Plan\n\n### T1 \u00b7 one \u00b7 Complexity 2 \u00b7 Est. context 20k\n\n**Owns:** `src/a.py`\n", encoding="utf-8")
    monkeypatch.chdir(env.proj)
    assert commit_task.main(["T1", "--claim", "a b.txt", "--ruling", "r", "--plan", str(plan)]) == 0
    capsys.readouterr()
    assert fleet_io.recollect(env.sd, "W2") == 0
    assert (env.proj / "a b.txt").read_text() == "s\n"
    assert "granted: a b.txt" in capsys.readouterr().out


def test_recollect_with_nothing_skipped_drops_earlier_set(env):
    collect_saved(env, {"src/a.py": "two\n", "other.txt": "o\n"})
    assert frc.saved(env.sd, "W2") == [saved_dir(env)]
    host = env.trees / "p-1a2b3c" / "W2"
    (host / "other.txt").unlink()  # the worker reverted its edit outside the task
    git(host, "add", "-A"); git(host, "commit", "-q", "-m", "revert")
    sha = git(host, "rev-parse", "HEAD")
    git(host, "update-ref", REF, sha)
    append_stop(env, snapshot=sha)
    out = frc.collect(env.sd, "W2", report())
    assert out["collected"] == {"applied": ["src/a.py"], "skipped": [], "sha": sha}
    assert frc.saved(env.sd, "W2") == []
    assert not saved_dir(env).exists()


# --- fleet_remote_collect_997 ---------------------------------------------------------------------------------------

PLUGIN = str(SCRIPTS.parents[2])
HEAD = "remote worker W2 left no snapshot: its stop hook took none (remote_apply snapshot failed or ran past 30 s); its tree {} stays on box; retaking it there failed: "


def host_tree(env, committed, uncommitted):
    host = env.trees / NAME
    git(env.proj, "clone", "-q", str(env.proj), str(host))
    (host / ".superlite").mkdir()
    for f, text in committed.items():
        (host / f).parent.mkdir(parents=True, exist_ok=True)
        (host / f).write_text(text)
    if committed:
        git(host, "add", "-A")
        git(host, "commit", "-q", "-m", "work")
    for f, text in uncommitted.items():
        (host / f).parent.mkdir(parents=True, exist_ok=True)
        (host / f).write_text(text)
    return host


def seed_remote_collect(env, host, plugin=PLUGIN):
    remote = {"label": "box", "name": NAME, "project": str(env.proj), "start": env.start, "snapshot_ref": REF, "write": True,
              "owns": ["src/*.py"], "tree": str(host), "sd": str(host / ".superlite"), "plugin": plugin}
    fs.save(env.sd, {**fs.default(), "workers": {"W2": {"state": "busy", "role": "implementer", "sent": 2000, "machine": "box", "remote": remote}}})
    d = env.sd / "remote" / "W2"
    d.mkdir(parents=True, exist_ok=True)
    (d / "metrics.jsonl").write_text(json.dumps({"ev": "stop", "agent_id": "W2", "t": 2500}) + "\n")


class Pane:  # a fake Herdr: run_in_pane runs the command here, as the host's shell would
    def __init__(self, run=True, fail=None):
        self.run, self.fail, self.calls = run, fail, []

    def install(self, monkeypatch):
        def create_workspace(label, cwd, env_vars):
            self.calls.append(("create", label, cwd))
            if self.fail:
                raise frc.hc.HerdrError(*self.fail)
            return "w9", "w9:p1"

        def run_in_pane(pane, command):
            self.calls.append(("run", pane, command))
            if self.run:
                subprocess.run(["bash", "-c", command], capture_output=True, timeout=60)
            return ""

        def close_workspace(ws):
            self.calls.append(("close", ws))
        monkeypatch.setattr(frc.hc, "create_workspace", create_workspace)
        monkeypatch.setattr(frc.hc, "run_in_pane", run_in_pane)
        monkeypatch.setattr(frc.hc, "close_workspace", close_workspace)
        return self


def test_retake_brings_committed_and_uncommitted_work_home(env, monkeypatch):
    clock(monkeypatch)
    host = host_tree(env, {"src/a.py": "two\n"}, {"src/b.py": "new\n"})
    seed_remote_collect(env, host)
    pane = Pane().install(monkeypatch)
    out = frc.collect(env.sd, "W2", report())
    sha = git(host, "rev-parse", REF)
    assert out["status"] == "DONE"
    assert out["collected"] == {"applied": ["src/a.py", "src/b.py"], "skipped": [], "sha": sha, "retaken": True}
    assert out["concerns"] == [f"remote worker W2's stop hook took no snapshot (remote_apply snapshot failed or ran past 30 s); collect retook it on box: {sha}"]
    assert (env.proj / "src" / "a.py").read_text() == "two\n" and (env.proj / "src" / "b.py").read_text() == "new\n"
    assert collected(env) == sha and git(host, "rev-parse", sha + "^") == git(host, "rev-parse", "HEAD")
    assert [c[0] for c in pane.calls] == ["create", "run", "close"]
    assert pane.calls[0] == ("create", "sl:collect W2", str(host)) and pane.calls[2] == ("close", "w9")


def test_retake_command_runs_sl_in_the_tree(env, monkeypatch):
    clock(monkeypatch)
    host = host_tree(env, {}, {"src/a.py": "two\n"})
    seed_remote_collect(env, host)
    pane = Pane().install(monkeypatch)
    frc.collect(env.sd, "W2", report())
    command = pane.calls[1][2]
    assert pane.calls[1][1] == "w9:p1" and command.startswith("sh -c ")
    assert "/skills/subagent-driven-development/scripts/sl remote_apply snapshot --ref " + REF in command
    outs = list((host / ".superlite").glob("collect-W2-*.out"))
    assert len(outs) == 1 and outs[0].read_text().splitlines()[-1] == "exit 0"
    assert not list((host / ".superlite").glob("*.tmp"))


def test_retake_failure_blocked(env, monkeypatch):
    clock(monkeypatch)
    host = host_tree(env, {}, {"src/a.py": "two\n"})
    seed_remote_collect(env, host, plugin=str(env.trees / "no-plugin"))
    pane = Pane().install(monkeypatch)
    out = frc.collect(env.sd, "W2", report())
    assert out["status"] == "BLOCKED" and len(out["concerns"]) == 1
    c = out["concerns"][0]
    assert c.startswith(HEAD.format(host)) and c.endswith("; sl fleet collect W2 retries") and "no-plugin" in c
    assert collected(env) is None and (env.proj / "src" / "a.py").read_text() == "one\n"
    assert pane.calls[-1] == ("close", "w9")


def test_retake_without_result_blocked_after_bound(env, monkeypatch):
    t = clock(monkeypatch)
    host = host_tree(env, {}, {"src/a.py": "two\n"})
    seed_remote_collect(env, host)
    pane = Pane(run=False).install(monkeypatch)
    out = frc.collect(env.sd, "W2", report())
    assert out["concerns"] == [HEAD.format(host) + "no result within 120 s; sl fleet collect W2 retries"]
    assert t[0] == 100 + frc.RETAKE_S and pane.calls[-1] == ("close", "w9")


def test_retake_read_error_blocked(env, monkeypatch):
    t = clock(monkeypatch)
    host = host_tree(env, {}, {"src/a.py": "two\n"})
    seed_remote_collect(env, host)
    pane = Pane(run=False).install(monkeypatch)

    def down(label, path, offset=0, timeout_s=30):
        raise frc.fr.RemoteError("box unreachable: cannot reach box")
    monkeypatch.setattr(frc.fr, "read", down)
    out = frc.collect(env.sd, "W2", report())
    assert out["concerns"] == [HEAD.format(host) + "box unreachable: cannot reach box; sl fleet collect W2 retries"]
    assert t[0] == 100 and pane.calls[-1] == ("close", "w9")


def test_retake_herdr_error_blocked(env, monkeypatch):
    clock(monkeypatch)
    host = host_tree(env, {}, {"src/a.py": "two\n"})
    seed_remote_collect(env, host)
    pane = Pane(fail=("unreachable", "no route to box")).install(monkeypatch)
    out = frc.collect(env.sd, "W2", report())
    assert out["concerns"] == [HEAD.format(host) + "herdr unreachable: no route to box; sl fleet collect W2 retries"]
    assert [c[0] for c in pane.calls] == ["create"]


def test_no_retake_without_plugin(env, monkeypatch):
    clock(monkeypatch)
    host = host_tree(env, {}, {"src/a.py": "two\n"})
    seed_remote_collect(env, host, plugin=None)
    pane = Pane().install(monkeypatch)
    out = frc.collect(env.sd, "W2", report())
    assert out["concerns"] == [HEAD.format(host) + "its record names no host tree or plugin tree; sl fleet collect W2 retries"]
    assert pane.calls == []


def test_hook_snapshot_is_not_retaken(env, monkeypatch):
    clock(monkeypatch)
    sha = host_snapshot(env, {"src/a.py": "two\n"})
    seed_953(env, 2000, [{"t": 2500, "snapshot": sha}])
    pane = Pane().install(monkeypatch)
    out = frc.collect(env.sd, "W2", report())
    assert out["collected"] == {"applied": ["src/a.py"], "skipped": [], "sha": sha} and out["concerns"] == [] and pane.calls == []


def test_recollect_retakes_again(env, monkeypatch):
    clock(monkeypatch)
    monkeypatch.setattr(frc.fr, "sync", lambda sd, wid: 0)
    host = host_tree(env, {}, {"src/a.py": "two\n"})
    seed_remote_collect(env, host)
    Pane(run=False).install(monkeypatch)
    assert frc.collect(env.sd, "W2", report())["status"] == "BLOCKED"
    Pane().install(monkeypatch)
    out = frc.collect(env.sd, "W2", report(), sync=True)
    assert out["status"] == "DONE" and out["collected"]["retaken"] is True and collected(env) == out["collected"]["sha"]


@pytest.mark.skipif(shutil.which("dash") is None, reason="needs a POSIX sh other than bash")
def test_retake_command_under_dash_with_spaced_paths(env, tmp_path, monkeypatch):
    clock(monkeypatch)
    sha = "0123456789abcdef0123456789abcdef01234567"
    tree = tmp_path / "host tree"
    (tree / ".superlite").mkdir(parents=True)
    sl = tmp_path / "plug in" / "skills" / "subagent-driven-development" / "scripts" / "sl"
    sl.parent.mkdir(parents=True)
    sl.write_text(f'#!/bin/bash\necho "cwd=$PWD args=$*" >&2\necho {sha}\n')
    ref = "refs/superlite/remote/p-1a2b3c/W2/stop"
    remote = {"label": "box", "snapshot_ref": ref, "tree": str(tree), "sd": str(tree / ".superlite"), "plugin": str(tmp_path / "plug in")}
    monkeypatch.setattr(frc.hc, "create_workspace", lambda label, cwd, env_vars: ("w9", "w9:p1"))
    monkeypatch.setattr(frc.hc, "close_workspace", lambda ws: None)
    monkeypatch.setattr(frc.hc, "run_in_pane", lambda pane, command: subprocess.run(["dash", "-c", command], capture_output=True, timeout=60).stdout.decode())
    assert frc._retake(remote, "W2") == (sha, "")
    outs = list((tree / ".superlite").glob("collect-W2-*.out"))
    assert len(outs) == 1 and outs[0].read_text().splitlines()[-1] == "exit 0"
    assert not list((tree / ".superlite").glob("*.tmp"))
    text = outs[0].read_text()
    assert f"cwd={tree.resolve()}" in text or f"cwd={tree}" in text
    assert f"args=remote_apply snapshot --ref {ref}" in text
