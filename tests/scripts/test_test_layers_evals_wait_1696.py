"""#1696: a second `run <layer>` waits on the live run of the same layer hash instead of starting a second command."""
import os
import signal
import subprocess
import sys
import threading
import time

import pytest

from test_test_layers import SCRIPT, cli, repo, store_file, tl  # noqa: F401

import layer_store


def clean_env():
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    env["SUPERLITE_TEST_LAYERS"] = ""
    return env


HANDSHAKE_S = 30


def hold(release, limit=600):
    """A shell loop that waits for the release file; it gives up (exit 1) after `limit` polls of 0.1 s, so a failed test leaves no loop behind."""
    return f"n=0; while [ ! -f {release} ]; do n=$((n+1)); [ $n -gt {limit} ] && exit 1; sleep 0.1; done"


def reap(p):
    """Kill the process group of a started run and reap it; safe to call twice."""
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    p.wait(timeout=10)
    for pipe in (p.stdout, p.stderr):
        if pipe:
            pipe.close()


def read_line(stream, limit=HANDSHAKE_S):
    """The next line of `stream`, or TimeoutError when none shows within `limit` seconds."""
    got = []
    t = threading.Thread(target=lambda: got.append(stream.readline()), daemon=True)
    t.start()
    t.join(limit)
    if t.is_alive():
        raise TimeoutError(f"no line within {limit} s")
    return got[0]


@pytest.fixture(autouse=True)
def procs():
    """Every run a helper starts: killed and reaped when the test ends, whatever happened."""
    started = []
    yield started
    for p in started:
        reap(p)


def first(repo, layer, body, procs, **others):
    """Start `run <layer> <others>...` with each command held by its own body; return once the first command ran."""
    count = repo.parent / "count"
    overrides = [f"{name}=echo run >> {count}; {text}" for name, text in {layer: body, **others}.items()]
    p = subprocess.Popen([sys.executable, str(SCRIPT), "run", layer, *others, "--command-override", *overrides,
                          "--root", str(repo), "--state", str(store_file(repo))], env=clean_env(),
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    procs.append(p)
    threading.Thread(target=p.wait, daemon=True).start()
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and not count.exists():
        time.sleep(0.05)
    assert count.exists()
    return p


def lines(repo):
    count = repo.parent / "count"
    return len(count.read_text().splitlines()) if count.exists() else 0


def waiter(repo, layer, procs, *extra):
    """Start the second `run <layer>`; return it with its first stderr line (the join notice), read within HANDSHAKE_S."""
    count = repo.parent / "count"
    p = subprocess.Popen([sys.executable, str(SCRIPT), "run", layer, "--command-override", f"{layer}=echo run >> {count}", *extra,
                          "--root", str(repo), "--state", str(store_file(repo))], env=clean_env(),
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    procs.append(p)
    return p, read_line(p.stderr)


def finish(p, err, timeout=30):
    out, rest = p.communicate(timeout=timeout)
    return out, err + rest


def joined(repo, layer, release, procs, *extra):
    """The second run joins the held first run; the release file ends the first run once the join notice shows."""
    p, err = waiter(repo, layer, procs, *extra)
    release.touch()
    out, err = finish(p, err)
    return p.returncode, out, err


def second(repo, layer, *extra):
    count = repo.parent / "count"
    return cli(repo, "run", layer, "--command-override", f"{layer}=echo run >> {count}", *extra)


def layer_hash(layer, repo):
    return tl.hash_digests(tl.layer_digests(layer, repo))


@pytest.mark.parametrize("layer", ["evals", "headless", "tui"])
def test_second_run_waits_and_starts_no_command(repo, layer, procs):
    release = repo.parent / "release"
    p = first(repo, layer, f"{hold(release)}; exit 0", procs)
    code, out, err = joined(repo, layer, release, procs, "--wait", "30")
    assert code == 0
    assert f"{layer}: green (stamped by the run of pid {p.pid}" in out
    assert f"waiting on the run started earlier (pid {p.pid})" in err
    assert lines(repo) == 1
    assert p.wait(timeout=10) == 0


def test_second_run_reports_red_of_first(repo, procs):
    release = repo.parent / "release"
    p = first(repo, "evals", f"{hold(release)}; exit 1", procs)
    code, out, err = joined(repo, "evals", release, procs, "--wait", "30")
    assert code == 1
    assert "evals: red (the run of pid" in out
    assert lines(repo) == 1
    p.wait(timeout=10)


def test_second_run_times_out_running_and_keeps_lock(repo, procs):
    p = first(repo, "evals", "sleep 30", procs)
    try:
        r = second(repo, "evals", "--wait", "1")
        assert r.returncode == 4
        assert "evals: running (pid" in r.stdout
        assert "run `python3 scripts/test_layers.py run evals` again" in r.stdout
        assert lines(repo) == 1
        assert layer_store.pending(store_file(repo), "evals")["pid"] == p.pid
    finally:
        os.killpg(p.pid, signal.SIGKILL)


def test_timed_out_join_then_failing_later_layer(repo, procs):
    count = repo.parent / "count"
    p = first(repo, "evals", "sleep 30", procs)
    try:
        r = cli(repo, "run", "evals", "headless", "--wait", "1", "--command-override", f"evals=echo run >> {count}",
                f"headless=echo run >> {count}; exit 1")
        assert r.returncode == 1
        assert "evals: running (pid" in r.stdout
        assert "headless: red" in r.stdout
        assert lines(repo) == 2
        assert layer_store.pending(store_file(repo), "evals")["pid"] == p.pid
    finally:
        os.killpg(p.pid, signal.SIGKILL)


def test_green_before_stays_green_after_red_rerun(repo, procs):
    assert cli(repo, "stamp", "evals", "--ruling", "r").returncode == 0
    release = repo.parent / "release"
    p = first(repo, "evals", f"{hold(release)}; exit 1", procs)
    code, out, err = joined(repo, "evals", release, procs, "--wait", "30")
    assert code == 0
    assert f"evals: green (green before the run of pid {p.pid} started earlier)" in out
    assert "stamped by" not in out
    assert lines(repo) == 1
    p.wait(timeout=10)


def test_waiter_returns_when_its_layer_ends_not_the_whole_call(repo, procs):
    evals_release, tui_release = repo.parent / "evals-release", repo.parent / "tui-release"
    p = first(repo, "evals", f"{hold(evals_release)}; exit 0", procs, tui=f"{hold(tui_release)}; exit 0")
    try:
        w, err = waiter(repo, "evals", procs, "--wait", "60")
        assert f"waiting on the run started earlier (pid {p.pid})" in err
        evals_release.touch()
        out, err = finish(w, err, timeout=20)
        assert w.returncode == 0
        assert "evals: green" in out
        assert p.poll() is None
    finally:
        tui_release.touch()
        p.wait(timeout=20)


def test_cap_over_joins_live_run_of_same_hash(repo, tmp_path, monkeypatch, capsys):
    sleeper = subprocess.Popen(["sleep", "30"])
    state = tmp_path / "s.json"
    try:
        layer_store.start_run(state, "evals", layer_hash("evals", repo), sleeper.pid)
        monkeypatch.setattr(tl, "EVAL_ENTRY_CAP", 0)
        code = tl.main(["run", "evals", "--wait", "0.2", "--root", str(repo), "--state", str(state)])
        cap = capsys.readouterr()
        assert code == 4
        assert "not run" not in cap.out
        assert f"waiting on the run started earlier (pid {sleeper.pid})" in cap.err
    finally:
        sleeper.kill()
        sleeper.wait()


def test_cap_over_without_holder_still_refuses(repo, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(tl, "EVAL_ENTRY_CAP", 0)
    code = tl.main(["run", "evals", "--root", str(repo), "--state", str(tmp_path / "s.json"), "--command-override", "evals=exit 0"])
    assert code == 1
    assert "evals: not run" in capsys.readouterr().out


def test_changed_files_start_own_run(repo, procs):
    p = first(repo, "evals", "sleep 30", procs)
    try:
        with (repo / "evals" / "c" / "prompt.md").open("a") as f:
            f.write("more\n")
        r = second(repo, "evals", "--wait", "5")
        assert r.returncode == 0
        assert "waiting on" not in r.stderr
        assert lines(repo) == 2
    finally:
        os.killpg(p.pid, signal.SIGKILL)


def test_dead_holder_starts_new_run(repo):
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    layer_store.start_run(store_file(repo), "evals", layer_hash("evals", repo), dead.pid)
    r = second(repo, "evals", "--wait", "5")
    assert r.returncode == 0
    assert lines(repo) == 1
    assert "waiting on" not in r.stderr


def test_unit_never_waits_on_live_holder(repo):
    h = layer_hash("unit", repo)
    sleeper = subprocess.Popen(["sleep", "30"])
    try:
        layer_store.start_run(store_file(repo), "unit", h, sleeper.pid)
        assert tl.live_holder(store_file(repo), "unit", h) is None
        r = second(repo, "unit", "--wait", "5")
        assert r.returncode == 0
        assert lines(repo) == 1
    finally:
        sleeper.kill()
        sleeper.wait()


def test_join_notice_after_stamp_between_lookup_and_read_says_stamped_by(repo, tmp_path, monkeypatch, capsys):
    """The holder stamps green after the waiter's lookup: the stamp is the holder's, not 'green before'."""
    sleeper = subprocess.Popen(["sleep", "30"])
    state = tmp_path / "s.json"
    digests = tl.layer_digests("evals", repo)
    real_lookup = tl.live_holder

    def lookup_then_stamp(*args):
        found = real_lookup(*args)
        tl.write_stamp(repo, state, "evals", digests)
        return found

    try:
        layer_store.start_run(state, "evals", layer_hash("evals", repo), sleeper.pid)
        monkeypatch.setattr(tl, "live_holder", lookup_then_stamp)
        monkeypatch.setattr(tl, "wait_for_exit", lambda *args: True)
        assert tl.main(["run", "evals", "--wait", "5", "--root", str(repo), "--state", str(state)]) == 0
        out = capsys.readouterr().out
        assert f"evals: green (stamped by the run of pid {sleeper.pid}" in out
        assert "green before" not in out
    finally:
        sleeper.kill()
        sleeper.wait()


def test_hold_gives_up_when_never_released(tmp_path):
    started = time.monotonic()
    r = subprocess.run(["sh", "-c", hold(tmp_path / "never", limit=3)], timeout=10)
    assert r.returncode == 1
    assert time.monotonic() - started < 8


def test_read_line_times_out_on_a_silent_stream():
    p = subprocess.Popen(["sleep", "30"], stderr=subprocess.PIPE, text=True, start_new_session=True)
    try:
        with pytest.raises(TimeoutError):
            read_line(p.stderr, limit=0.3)
    finally:
        reap(p)
    assert p.poll() is not None


def test_stalled_first_run_is_killed_and_reaped(repo, procs):
    p = first(repo, "evals", hold(repo.parent / "never"), procs)
    assert p.poll() is None
    reap(p)
    assert p.poll() is not None
