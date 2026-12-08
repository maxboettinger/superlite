# tests/scripts/test_t3_projects.py
from __future__ import annotations

import sys
import threading

import _t3fake
import pytest
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import fleet_state as fs  # noqa: E402
import t3_client  # noqa: E402
import t3_projects as tp  # noqa: E402
import t3_registry as reg  # noqa: E402

N = "0123456789abcdef"


@pytest.fixture
def world(tmp_path, monkeypatch):
    return _t3fake.install(tmp_path, monkeypatch)


@pytest.fixture
def run(tmp_path):
    root = tmp_path / "r"
    (root / ".git").mkdir(parents=True)
    sd = root / ".superlite"
    sd.mkdir()
    return sd, str(root.resolve())


def _adds(world):
    return [c for c in world.calls() if c[:2] == ["project", "add"]]


def _thread(world, pid, title):
    return t3_client.thread_start(pid, "hi", title, "claudeAgent_c1", "sonnet")["threadId"]


def _worker(sd, nonce=N, retired=True):
    data = fs.load(sd)
    data["workers"]["W1"] = {"nonce": nonce}
    fs.save(sd, data)
    reg.write(nonce, {}, [], {})
    if retired:
        reg.retire(nonce)


def test_ensure_adds_once(world, run):
    sd, root = run
    assert tp.ensure(sd, root) == "proj-1"
    assert fs.load(sd)["t3_projects"] == {root: {"id": "proj-1", "added": True}}
    assert tp.ensure(sd, root) == "proj-1"
    assert len(_adds(world)) == 1


def test_ensure_exists_returns_path(world, run):
    sd, root = run
    world.add_project(root)
    assert tp.ensure(sd, root) == root
    assert fs.load(sd)["t3_projects"] == {root: {"id": None, "added": False}}


def test_title(world, run):
    sd, root = run
    tp.ensure(sd, root)
    repo, wt = fs.run_names(root)
    assert _adds(world)[0][-1] == f"superlite {repo}-{wt}"


def test_ensure_concurrent_once(world, run):
    sd, root = run
    out: list[str] = []
    ts = [threading.Thread(target=lambda: out.append(tp.ensure(sd, root))) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert out == ["proj-1", "proj-1"]
    assert len(_adds(world)) == 1


def test_remove_ours_removes_retired_only(world, run):
    sd, root = run
    pid = tp.ensure(sd, root)
    _worker(sd)
    _thread(world, pid, f"sl-a-w1 writer {N}")
    assert tp.remove_ours(sd) == [f"t3: removed project proj-1 ({root})"]
    assert world.state()["projects"] == {}
    assert fs.load(sd)["t3_projects"] == {}


def test_remove_keeps_foreign_thread(world, run):
    sd, root = run
    pid = tp.ensure(sd, root)
    _worker(sd)
    _thread(world, pid, f"sl-a-w1 writer {N}")
    tid = _thread(world, pid, "Fix bug")
    assert tp.remove_ours(sd) == [f't3: kept project proj-1 ({root}): thread {tid} "Fix bug" is not a retired worker of this fleet']
    assert "proj-1" in world.state()["projects"]
    assert root in fs.load(sd)["t3_projects"]


def test_remove_keeps_unretired_worker(world, run):
    sd, root = run
    pid = tp.ensure(sd, root)
    _worker(sd, retired=False)
    _thread(world, pid, f"sl-a-w1 writer {N}")
    assert tp.remove_ours(sd)[0].startswith(f"t3: kept project proj-1 ({root}): thread thr-1 ")
    assert "proj-1" in world.state()["projects"]


def test_remove_list_failure_keeps(world, run, monkeypatch):
    sd, root = run
    tp.ensure(sd, root)
    monkeypatch.setenv("FAKE_T3_FAIL", "thread list")
    out = tp.remove_ours(sd)
    assert len(out) == 1 and out[0].startswith(f"t3: kept project proj-1 ({root}): thread list failed: ")
    assert "proj-1" in world.state()["projects"]
    assert root in fs.load(sd)["t3_projects"]


def test_existing_project_never_removed(world, run):
    sd, root = run
    world.add_project(root)
    tp.ensure(sd, root)
    assert tp.remove_ours(sd) == []
    assert len(world.state()["projects"]) == 1


def test_unarchived_not_added(world, run, monkeypatch):
    sd, root = run
    monkeypatch.setattr(t3_client, "project_add", lambda path, title: ("proj-1", "unarchived"))
    assert tp.ensure(sd, root) == "proj-1"
    assert fs.load(sd)["t3_projects"] == {root: {"id": "proj-1", "added": False}}
    assert tp.remove_ours(sd) == []
    assert not [c for c in world.calls() if c[:2] == ["project", "remove"]]


def test_remove_after_worker_record_dropped(world, run):
    sd, root = run
    pid = tp.ensure(sd, root)
    reg.write(N, {}, [], {"state_dir": str(sd.resolve())})
    reg.retire(N)
    _thread(world, pid, f"sl-a-w1 writer {N}")
    assert tp.remove_ours(sd) == [f"t3: removed project proj-1 ({root})"]


def test_remove_keeps_retired_thread_of_other_fleet(world, run):
    sd, root = run
    pid = tp.ensure(sd, root)
    reg.write(N, {}, [], {"state_dir": "/elsewhere/.superlite"})
    reg.retire(N)
    _thread(world, pid, f"sl-a-w1 writer {N}")
    assert tp.remove_ours(sd)[0].startswith(f"t3: kept project proj-1 ({root}): thread thr-1 ")
