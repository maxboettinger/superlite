"""Disk leftovers of parallel runs: mutation-tree DerivedData, module cache eviction and its throttle (GitHub #1326)."""
import os
import plistlib
import subprocess
import sys
import time
from pathlib import Path
from typing import NamedTuple

from test_plan_tools import SCRIPTS
from test_run_tests_disk_574 import run_env
from test_run_tests_plan_fallback import setup

sys.path.insert(0, str(SCRIPTS))
import trees  # noqa: E402

GiB = 1024 ** 3


class U(NamedTuple):
    total: int
    used: int
    free: int


GIT_VARS = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")
LOW = {"SUPERLITE_DISK_FLOOR_GB": "0", "SUPERLITE_DISK_WARN_GB": "1000000"}


def make_dd(home, name, workspace, size=3):
    d = home / name
    (d / "Build").mkdir(parents=True)
    (d / "info.plist").write_bytes(plistlib.dumps({"WorkspacePath": str(workspace)}))
    (d / "Build" / "x.o").write_bytes(b"x" * size)
    return d


def entry(home, name, hours, size=10):
    d = home / "ModuleCache.noindex" / name
    d.mkdir(parents=True)
    (d / "a.pcm").write_bytes(b"x" * size)
    t = time.time() - hours * 3600
    os.utime(d / "a.pcm", (t, t))
    os.utime(d, (t, t))
    return d


def test_sweep_removes_the_derived_data_of_a_removed_mutation_tree(tmp_path, monkeypatch):
    home = tmp_path / "dd"
    monkeypatch.setenv("SUPERLITE_DERIVED_DATA_HOME", str(home))
    live = tmp_path / "p" / ".superlite" / "mutate" / "rev-T2"
    (live / "Packages" / "Kit").mkdir(parents=True)
    orphan = make_dd(home, "Kit-aaa", tmp_path / "p" / ".superlite" / "mutate" / "rev-T1" / "Packages" / "Kit", size=1000)
    alive = make_dd(home, "Kit-bbb", live / "Packages" / "Kit")
    user = make_dd(home, "Kit-ccc", tmp_path / "gone" / "mutate" / "Kit")
    n, freed = trees.sweep_derived_data()
    assert (n, orphan.exists(), alive.exists(), user.exists()) == (1, False, True, True)
    assert freed >= 1000


def test_mutate_end_removes_the_trees_shared_derived_data(tmp_path, monkeypatch):
    for var in GIT_VARS:
        monkeypatch.delenv(var, raising=False)
    env = {k: v for k, v in os.environ.items() if k not in GIT_VARS}
    x = (tmp_path / "X").resolve()
    x.mkdir()
    for args in (["init", "-q"], ["config", "user.name", "t"], ["config", "user.email", "t@example.invalid"]):
        subprocess.run(["git", "-C", str(x), *args], env=env, check=True, capture_output=True)
    (x / "a.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(x), "add", "a.py"], env=env, check=True, capture_output=True)
    subprocess.run(["git", "-C", str(x), "commit", "-q", "-m", "c1"], env=env, check=True, capture_output=True)
    home = tmp_path / "dd"
    env["SUPERLITE_DERIVED_DATA_HOME"] = str(home)

    def mutate(*args):
        return subprocess.run([sys.executable, str(SCRIPTS / "mutate.py"), *args], cwd=x, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)

    assert mutate("start", "HEAD", "--name", "rev-T1").returncode == 0
    mine = make_dd(home, "Kit-aaa", x / ".superlite" / "mutate" / "rev-T1" / "Packages" / "Kit", size=2000)
    other = make_dd(home, "App-bbb", x / "App.xcodeproj")
    cp = mutate("end", "rev-T1")
    assert cp.returncode == 0, cp.stderr
    assert cp.stdout == "mutate: removed .superlite/mutate/rev-T1\nmutate: removed 1 orphaned DerivedData folder(s), 0.0 GB\n"
    assert not mine.exists() and other.exists()
    cp = mutate("end", "rev-T1")
    assert cp.returncode == 0 and cp.stdout == "mutate: no tree .superlite/mutate/rev-T1\n"


def test_evict_removes_the_least_recently_written_entries_until_the_need_is_met(tmp_path, monkeypatch):
    home = tmp_path / "dd"
    monkeypatch.setenv("SUPERLITE_DERIVED_DATA_HOME", str(home))
    a, b, c, fresh = entry(home, "A", 9), entry(home, "B", 5), entry(home, "C", 3), entry(home, "FRESH", 1)
    assert trees.evict_module_cache(0, 2) == (0, 0)
    assert trees.evict_module_cache(15, 2) == (2, 20)
    assert (a.exists(), b.exists(), c.exists(), fresh.exists()) == (False, False, True, True)


def test_evict_never_removes_an_entry_written_inside_the_keep_window(tmp_path, monkeypatch):
    home = tmp_path / "dd"
    monkeypatch.setenv("SUPERLITE_DERIVED_DATA_HOME", str(home))
    old, fresh = entry(home, "OLD", 3), entry(home, "FRESH", 1)
    t = time.time() - 4 * 3600
    (fresh / "old.pcm").write_bytes(b"y" * 10)
    os.utime(fresh / "old.pcm", (t, t))
    assert trees.evict_module_cache(10 ** 9, 2) == (1, 10)
    assert not old.exists() and fresh.exists()
    assert trees.evict_module_cache(10 ** 9, 2, home=tmp_path / "none") == (0, 0)


def aged(path, seconds):
    t = time.time() - seconds
    os.utime(path, (t, t))


def turn(**kw):
    with trees.module_cache_turn(**kw) as due:
        return due


def test_one_module_cache_walk_per_interval(tmp_path, monkeypatch):
    home = tmp_path / "dd"
    monkeypatch.setenv("SUPERLITE_DERIVED_DATA_HOME", str(home))
    assert turn() is True and not home.exists()
    home.mkdir()
    assert turn() is True
    assert turn() is False
    stamp = home / trees.PRUNE_STAMP
    aged(stamp, trees.PRUNE_EVERY + 5)
    assert turn() is True
    assert turn() is False
    aged(stamp, -86400)
    assert turn() is True, "a stamp dated in the future must not block the walk"


def test_a_running_walk_keeps_the_turn(tmp_path, monkeypatch):
    import fcntl
    home = tmp_path / "dd"
    home.mkdir()
    monkeypatch.setenv("SUPERLITE_DERIVED_DATA_HOME", str(home))
    stamp = home / trees.PRUNE_STAMP
    stamp.touch()
    aged(stamp, trees.PRUNE_EVERY + 5)
    with open(stamp, "a") as other:
        fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert turn() is False
    assert turn() is True


def test_a_forced_turn_ignores_the_interval_but_not_a_walk_that_just_ended(tmp_path, monkeypatch):
    home = tmp_path / "dd"
    home.mkdir()
    monkeypatch.setenv("SUPERLITE_DERIVED_DATA_HOME", str(home))
    stamp = home / trees.PRUNE_STAMP
    stamp.touch()
    aged(stamp, trees.JUST_WALKED + 30)
    assert turn() is False
    assert turn(force=True) is True
    assert turn(force=True) is False


def test_sweep_finishes_a_removal_that_was_cut_short(tmp_path, monkeypatch):
    home = tmp_path / "dd"
    monkeypatch.setenv("SUPERLITE_DERIVED_DATA_HOME", str(home))
    gone = tmp_path / "p" / ".superlite" / "mutate" / "rev-T1" / "Kit"
    half = home / ("Kit-aaa" + trees.TRASH)
    (half / "Build").mkdir(parents=True)
    (half / "Build" / "x.o").write_bytes(b"x" * 500)
    stale = make_dd(home, "Kit-bbb" + trees.TRASH, gone)
    orphan = make_dd(home, "Kit-bbb", gone, size=700)
    n, freed = trees.sweep_derived_data()
    assert n == 2 and freed >= 1200  # the stale copy of Kit-bbb goes with the folder that takes its name
    assert not half.exists() and not stale.exists() and not orphan.exists()
    assert [p.name for p in home.iterdir()] == []


def test_relieve_evicts_toward_the_warn_level_of_the_caches_volume(tmp_path, monkeypatch):
    home = tmp_path / "dd"
    monkeypatch.setenv("SUPERLITE_DERIVED_DATA_HOME", str(home))
    monkeypatch.setenv("SUPERLITE_DISK_WARN_GB", "50")
    old, fresh = entry(home, "OLD", 5), entry(home, "FRESH", 1)
    seen = []
    monkeypatch.setattr(trees.shutil, "disk_usage", lambda p: seen.append(Path(p)) or U(1000 * GiB, 0, 80 * GiB))
    assert trees.relieve_module_cache(2) == (0, 0) and old.exists()
    assert seen and all(p == home.resolve() or p == home for p in seen), seen
    monkeypatch.setattr(trees.shutil, "disk_usage", lambda p: U(1000 * GiB, 0, 41 * GiB))
    assert trees.relieve_module_cache(2) == (1, 10)
    assert not old.exists() and fresh.exists() and not (home / trees.NO_GAIN_STAMP).exists()
    assert trees.relieve_module_cache(2, home=tmp_path / "none") == (0, 0)


def test_an_eviction_that_frees_no_space_pauses_eviction(tmp_path, monkeypatch):
    home = tmp_path / "dd"
    monkeypatch.setenv("SUPERLITE_DERIVED_DATA_HOME", str(home))
    monkeypatch.setenv("SUPERLITE_DISK_WARN_GB", "50")
    monkeypatch.setattr(trees.shutil, "disk_usage", lambda p: U(1000 * GiB, 0, 41 * GiB))
    big = entry(home, "BIG", 5)
    with open(big / "a.pcm", "r+b") as fh:
        fh.truncate(2 * GiB)
    aged(big / "a.pcm", 5 * 3600)
    aged(big, 5 * 3600)
    assert trees.relieve_module_cache(2) == (1, 2 * GiB)
    assert (home / trees.NO_GAIN_STAMP).exists()
    later = entry(home, "LATER", 5)
    assert trees.relieve_module_cache(2) == (0, 0) and later.exists()
    aged(home / trees.NO_GAIN_STAMP, trees.NO_GAIN_PAUSE + 5)
    assert trees.relieve_module_cache(2) == (1, 10) and not later.exists()


def test_disk_shortfall_is_the_gap_to_the_warn_level(tmp_path, monkeypatch):
    monkeypatch.delenv("SUPERLITE_DISK_FLOOR_GB", raising=False)
    monkeypatch.setenv("SUPERLITE_DISK_WARN_GB", "50")
    monkeypatch.setattr(trees.shutil, "disk_usage", lambda p: U(1000 * GiB, 0, 41 * GiB))
    assert trees.disk_shortfall(tmp_path) == 9 * GiB
    monkeypatch.setattr(trees.shutil, "disk_usage", lambda p: U(1000 * GiB, 0, 80 * GiB))
    assert trees.disk_shortfall(tmp_path) == 0
    monkeypatch.setenv("SUPERLITE_DISK_WARN_GB", "0")
    assert trees.disk_shortfall(tmp_path) == 0


def test_run_below_warn_evicts_what_the_age_prune_leaves(tmp_path):
    plan = setup(tmp_path)
    home = tmp_path / "dd"
    old, fresh = entry(home, "OLD", 5), entry(home, "FRESH", 1)
    cp = run_env(tmp_path, "--full", "--task", "T1", "--plan", plan, env={**LOW, "SUPERLITE_DERIVED_DATA_HOME": str(home)})
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "module cache: removed 0 entries older than 24 h" in cp.stderr
    assert "module cache: evicted 1 least recently written entries, 0.0 GB, to reach the warn level" in cp.stderr
    assert not old.exists() and fresh.exists()


def test_a_second_run_inside_the_interval_does_not_walk_the_module_cache(tmp_path):
    plan = setup(tmp_path)
    home = tmp_path / "dd"
    entry(home, "FRESH", 1)
    env = {**LOW, "SUPERLITE_DERIVED_DATA_HOME": str(home)}
    cp = run_env(tmp_path, "--full", "--task", "T1", "--plan", plan, env=env)
    assert cp.returncode == 0 and "module cache: removed 0 entries" in cp.stderr
    late = entry(home, "LATE", 30)
    cp = run_env(tmp_path, "--full", "--task", "T1", "--plan", plan, env=env)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "module cache" not in cp.stderr and late.exists()
