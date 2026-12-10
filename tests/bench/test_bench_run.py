"""Run loop, lock and resume, with a fake trial, a fake account picker and a fake stamp."""
import contextlib
import io
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_run  # noqa: E402
from tools.bench.bench_record import TrialRecord  # noqa: E402

try:
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None

pytestmark = pytest.mark.skipif(fcntl is None, reason="flock tests need fcntl")


def make_plugin(tmp_path, tasks=(("a-task", "light"), ("b-task", "light"), ("c-task", "heavy"))):
    plugin = tmp_path / "plugin"
    for name, tier in tasks:
        d = plugin / "bench" / "capabilities" / "tasks" / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "task.json").write_text(json.dumps({"id": name, "version": 1, "capability": 1, "tier": tier}))
    return plugin


def rec(run_id, slot, status="success", reason=None):
    name, repeat, attempt = slot
    return TrialRecord(run_id, attempt, name, 1, 1, "light", repeat, {}, [], None if status == "invalid" else 1.0, status, reason, [])


class Fake:
    def __init__(self, statuses=None):
        self.statuses = statuses or {}
        self.calls = []
        self.picks = []

    def trial(self, task, slot, run_id, plugin, account):
        self.calls.append((slot, account))
        seq = self.statuses.get(slot[0], [])
        status = seq[slot[2] - 1] if slot[2] - 1 < len(seq) else "success"
        return rec(run_id, slot, status, "login" if status == "invalid" else None)

    def pick(self, sd, model, env, avoid=None, lead=False, instances=None):
        self.picks.append((Path(sd), avoid))
        print("BLOCKED noise")
        n = "a" if not avoid else "b"
        return (n, f"/cfg/{n}", n)


def stamp(plugin, task):
    return {"plugin": "1.0+abc", "dirty": False, "task": Path(task).name}


def go(tmp_path, fake, request=None, resume=False, plugin=None, **kw):
    plugin = plugin or make_plugin(tmp_path)
    home = tmp_path / "home"
    return bench_run.run(request or {"tier": "light", "reps": 1}, home, plugin, resume, fake.trial, fake.pick, stamp=stamp, **kw)


def lines(tmp_path):
    p = tmp_path / "home" / "bench" / "trials.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


@pytest.fixture(autouse=True)
def fast_poll(monkeypatch):
    monkeypatch.setattr(bench_run, "POLL", 0.02)


def test_manifest_stamp_per_task(tmp_path):
    code, rid = go(tmp_path, Fake())
    assert code == 0
    m = json.loads((tmp_path / "home" / "bench" / "runs" / f"{rid}.json").read_text())
    assert m["stamp"] == {"a-task": stamp(None, Path("a-task")), "b-task": stamp(None, Path("b-task"))}
    assert m["request"] == {"tier": "light", "reps": 1}


def test_tier_selects_tasks(tmp_path):
    plugin = make_plugin(tmp_path)
    tasks = plugin / "bench" / "capabilities" / "tasks"
    assert [t.name for t in bench_run.select_tasks(plugin, {"tier": "light"})] == ["a-task", "b-task"]
    assert [t.name for t in bench_run.select_tasks(plugin, {"tier": "release"})] == ["a-task", "b-task", "c-task"]
    assert [t.name for t in bench_run.select_tasks(plugin, {"task": "c-task"})] == ["c-task"]
    assert bench_run.select_tasks(plugin, {"task": "nope"}) == []
    assert tasks.is_dir()


def test_real_light_tasks():
    got = [t.name for t in bench_run.select_tasks(REPO, {"tier": "light"})]
    assert got == ["brainstorm-batch", "debug-root", "delegate-research", "plan-lint", "route-build", "route-trivial"]


def test_appends_one_line_per_attempt(tmp_path):
    fake = Fake({"a-task": ["invalid"]})
    code, rid = go(tmp_path, fake, {"task": "a-task", "reps": 1})
    assert code == 0
    assert [(x["task"], x["attempt"], x["outcome"]["status"]) for x in lines(tmp_path)] == [("a-task", 1, "invalid"), ("a-task", 2, "success")]


def test_two_attempts_max(tmp_path):
    fake = Fake({"a-task": ["invalid", "invalid", "invalid"]})
    code, rid = go(tmp_path, fake, {"task": "a-task", "reps": 1})
    assert code == 0 and len(lines(tmp_path)) == 2


def test_retry_avoids_failed_account(tmp_path):
    fake = Fake({"a-task": ["invalid"]})
    go(tmp_path, fake, {"task": "a-task", "reps": 1})
    assert fake.picks[0][1] is None and fake.picks[1][1] == ["a"]
    assert [c[1] for c in fake.calls] == [("a", "/cfg/a"), ("b", "/cfg/b")]
    assert fake.picks[0][0].name == fake.calls[0][0][0] or fake.picks[0][0].parent.name == "runs"


def test_pick_output_off_stdout(tmp_path, capsys):
    go(tmp_path, Fake(), {"task": "a-task", "reps": 1})
    out = capsys.readouterr()
    assert "BLOCKED noise" not in out.out and "BLOCKED noise" in out.err


def test_no_account_exit_3(tmp_path):
    fake = Fake()

    def pick(*a, **k):
        raise SystemExit(3)

    fake.pick = pick
    code, rid = go(tmp_path, fake)
    assert code == 3 and rid and lines(tmp_path) == []


def test_exit_zero_all_fail(tmp_path):
    fake = Fake({"a-task": ["failure"], "b-task": ["failure"]})
    assert go(tmp_path, fake)[0] == 0


def test_on_start_gets_run_id(tmp_path):
    seen = []
    fake = Fake()

    def start(rid):
        seen.append((rid, len(fake.calls)))

    code, rid = go(tmp_path, fake, on_start=start)
    assert seen == [(rid, 0)]


def test_progress_line_per_attempt(tmp_path, capsys):
    go(tmp_path, Fake({"a-task": ["invalid"]}), {"task": "a-task", "reps": 1})
    err = [x for x in capsys.readouterr().err.splitlines() if "a-task" in x]
    assert len(err) == 2 and "attempt 1" in err[0] and "attempt 2" in err[1]


def test_missing_claude_exit_3(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    code, rid = bench_run.run({"tier": "light", "reps": 1}, tmp_path / "home", make_plugin(tmp_path), False, stamp=stamp)
    assert (code, rid) == (3, None)


def test_fake_trial_needs_no_claude(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    assert go(tmp_path, Fake())[0] == 0


def test_second_run_waits_then_runs(tmp_path):
    lock = tmp_path / "home" / "bench" / "lock"
    lock.parent.mkdir(parents=True)
    f = open(lock, "a")
    fcntl.flock(f, fcntl.LOCK_EX)
    t0 = time.monotonic()
    threading.Timer(0.3, lambda: (fcntl.flock(f, fcntl.LOCK_UN), f.close())).start()
    code, rid = go(tmp_path, Fake())
    assert code == 0 and time.monotonic() - t0 >= 0.28


def test_dead_holder_lock_free(tmp_path):
    lock = tmp_path / "home" / "bench" / "lock"
    lock.parent.mkdir(parents=True)
    p = subprocess.Popen([sys.executable, "-c", "import fcntl,sys,time\nf=open(sys.argv[1],'a');fcntl.flock(f,fcntl.LOCK_EX);print('x',flush=True);time.sleep(60)", str(lock)], stdout=subprocess.PIPE)
    assert p.stdout is not None
    p.stdout.readline()
    p.kill()
    p.wait()
    t0 = time.monotonic()
    assert go(tmp_path, Fake())[0] == 0 and time.monotonic() - t0 < 5


def release_req():
    return {"tier": "release", "reps": 2}


def test_resume_continues(tmp_path):
    fake = Fake()
    n = {"k": 0}
    orig = fake.trial

    def stop_after_three(task, slot, run_id, plugin, account):
        n["k"] += 1
        if n["k"] == 4:
            raise KeyboardInterrupt
        return orig(task, slot, run_id, plugin, account)

    fake.trial = stop_after_three
    code, rid = go(tmp_path, fake, release_req())
    assert code == 130 and len(lines(tmp_path)) == 3
    fake2 = Fake()
    code2, rid2 = go(tmp_path, fake2, release_req(), resume=True)
    assert code2 == 0 and rid2 == rid and len(fake2.calls) == 3
    assert len(lines(tmp_path)) == 6


def test_resume_complete_new_run(tmp_path):
    _, rid = go(tmp_path, Fake(), release_req())
    code, rid2 = go(tmp_path, Fake(), release_req(), resume=True)
    assert code == 0 and rid2 != rid


def test_resume_dirty_new_run(tmp_path, monkeypatch):
    fake = Fake()
    n = {"k": 0}
    orig = fake.trial

    def stop(task, slot, run_id, plugin, account):
        n["k"] += 1
        if n["k"] == 2:
            raise KeyboardInterrupt
        return orig(task, slot, run_id, plugin, account)

    fake.trial = stop
    _, rid = go(tmp_path, fake, release_req())
    dirty = lambda plugin, task: dict(stamp(plugin, task), dirty=True)  # noqa: E731
    code, rid2 = bench_run.run(release_req(), tmp_path / "home", make_plugin(tmp_path), True, Fake().trial, Fake().pick, stamp=dirty)
    assert rid2 != rid


def test_resume_ignores_light(tmp_path):
    fake = Fake()
    n = {"k": 0}
    orig = fake.trial

    def stop(task, slot, run_id, plugin, account):
        n["k"] += 1
        if n["k"] == 2:
            raise KeyboardInterrupt
        return orig(task, slot, run_id, plugin, account)

    fake.trial = stop
    _, rid = go(tmp_path, fake)
    _, rid2 = go(tmp_path, Fake(), resume=True)
    assert rid2 != rid


def test_resume_skips_locked_manifest(tmp_path):
    fake = Fake()
    n = {"k": 0}
    orig = fake.trial

    def stop(task, slot, run_id, plugin, account):
        n["k"] += 1
        if n["k"] == 2:
            raise KeyboardInterrupt
        return orig(task, slot, run_id, plugin, account)

    fake.trial = stop
    _, rid = go(tmp_path, fake, release_req())
    f = open(tmp_path / "home" / "bench" / "runs" / f"{rid}.lock", "a")
    fcntl.flock(f, fcntl.LOCK_EX)
    try:
        _, rid2 = go(tmp_path, Fake(), release_req(), resume=True)
    finally:
        f.close()
    assert rid2 != rid
