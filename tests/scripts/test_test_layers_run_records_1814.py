"""#1814: each run keeps its own record in running.json; a run of another checkout never hides or removes the first run's record."""
import json
import subprocess

from test_test_layers import cli, repo, store_file, tl  # noqa: F401
from test_test_layers_evals_wait_1696 import first, hold, joined, lines, procs  # noqa: F401

import layer_store


def sleeper():
    return subprocess.Popen(["sleep", "60"])


def layer_hash(layer, repo):
    return tl.hash_digests(tl.layer_digests(layer, repo))


def test_join_finds_holder_after_another_checkouts_run(repo, procs):
    release = repo.parent / "release"
    p = first(repo, "evals", f"{hold(release)}; exit 0", procs)
    other = sleeper()
    try:
        layer_store.start_run(store_file(repo), "evals", "other", other.pid)
        code, out, err = joined(repo, "evals", release, procs, "--wait", "30")
        assert code == 0
        assert f"evals: green (stamped by the run of pid {p.pid}" in out
        assert lines(repo) == 1
    finally:
        other.kill()
        other.wait()


def test_other_runs_end_keeps_the_holder(repo, procs):
    p = first(repo, "evals", "sleep 30", procs)
    other = sleeper()
    try:
        store = store_file(repo)
        layer_store.start_run(store, "evals", "other", other.pid)
        layer_store.end_run(store, "evals", other.pid)
        r = cli(repo, "run", "evals", "--wait", "1", "--command-override", "evals=true")
        assert r.returncode == 4
        assert f"evals: running (pid {p.pid}" in r.stdout
    finally:
        other.kill()
        other.wait()


def test_resume_ends_the_resumed_record(repo, tmp_path):
    dead = subprocess.Popen(["true"])
    dead.wait()
    summary = tmp_path / "summary.json"
    summary.write_text("{}")
    store = store_file(repo)
    layer_store.start_run(store, "unit", layer_hash("unit", repo), dead.pid, wait=f"true {summary}")
    r = cli(repo, "run", "unit", "--command-override", "unit=exit 1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert layer_store.is_green(store, "unit", layer_hash("unit", repo))
    assert json.loads(layer_store.lock_path(store).read_text()) == {}


def test_run_record_sits_beside_another_runs_record(repo, tmp_path):
    other = sleeper()
    try:
        store = store_file(repo)
        layer_store.start_run(store, "unit", "other", other.pid)
        marker = tmp_path / "seen"
        lock = layer_store.lock_path(store)
        cmd = f"cp {lock} {marker}"
        r = cli(repo, "run", "unit", "--command-override", f"unit={cmd}")
        assert r.returncode == 0, r.stdout + r.stderr
        during = json.loads(marker.read_text())["unit"]
        assert {rec["digest"] for rec in during.values()} == {"other", layer_hash("unit", repo)}
        assert [r["digest"] for r in layer_store.runs(store, "unit")] == ["other"]
    finally:
        other.kill()
        other.wait()


def test_pid_handoff_always_leaves_a_resumable_record(repo, tmp_path, monkeypatch):
    old, new = sleeper(), sleeper()
    try:
        script = tmp_path / "wait.sh"
        script.write_text(f"echo 'tests: no result yet after 540 s (pid {new.pid} still running); run again: sh {script}' >&2\nexit 2\n")
        store = store_file(repo)
        layer_store.start_run(store, "unit", layer_hash("unit", repo), old.pid, wait=f"sh {script}")
        seen = []
        real = layer_store.write_json

        def spy(path, data, sort_keys=True):
            real(path, data, sort_keys)
            if path == layer_store.lock_path(store):
                seen.append([layer_store.resumable(r) for r in layer_store.runs(store, "unit")])

        monkeypatch.setattr(layer_store, "write_json", spy)
        assert tl.main(["run", "unit", "--command-override", "unit=exit 1", "--wait", "1", "--root", str(repo), "--state", str(store)]) == 4
        assert [r["pid"] for r in layer_store.runs(store, "unit")] == [new.pid]
        assert seen and all(any(flags) for flags in seen), seen
    finally:
        for p in (old, new):
            p.kill()
            p.wait()
