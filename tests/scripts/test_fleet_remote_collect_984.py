# tests/scripts/test_fleet_remote_collect_984.py: collect can sync first and its recoverable concerns name `sl fleet collect Wn` (#984)
from test_fleet_remote_collect import env, host_snapshot, report, collected, frc, NAME, REF  # noqa: F401
from test_fleet_remote_collect_953 import seed, append_stop, clock, syncing, HOST_TREE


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
    kept = f"refs/maxapp/box/{NAME}/superlite/remote/p-1a2b3c/W2/stop"
    assert frc.collect(env.sd, "W2", report())["concerns"] == [f"remote changes conflict with local edits: a.py (kept at {kept}); sl fleet collect W2 retries once those local edits are resolved"]


def test_hook_took_none_without_plugin_tree(env, monkeypatch):
    clock(monkeypatch)
    seed(env, 2000, [{"t": 2500}])
    syncing(monkeypatch)
    out = frc.collect(env.sd, "W2", report())
    assert out["concerns"] == [f"remote worker W2 left no snapshot: its stop hook took none (remote_apply snapshot failed or ran past 30 s); its tree {HOST_TREE} stays on box; retaking it there failed: its record names no host tree or plugin tree; sl fleet collect W2 retries"]


# --- #1198: edits outside the task are saved at collect and granted later ---
import json
import os
import shutil
import subprocess
import pytest
import commit_task
import fleet_io
import fleet_state as fs
from test_fleet_remote_collect import worker, git


def task_worker(env, sha):
    worker(env, snap=sha)
    d = fs.load(env.sd)
    d["workers"]["W2"]["task"] = "T1"
    fs.save(env.sd, d)


def stop(env):
    d = fs.load(env.sd)
    d["workers"]["W2"]["state"] = "stopped"
    fs.save(env.sd, d)


def claim(env, *files):
    with open(env.sd / "progress.md", "a") as f:
        for x in files:
            f.write(f"Ruling: T1 also commits {x} - granted\n")


def saved_dir(env):
    return env.sd / "remote" / "W2" / "skipped" / "T1"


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


def collect_change(env, change):
    """Collect a snapshot whose host tree `change(host)` edits beyond src/a.py."""
    host_snapshot(env, {"src/a.py": "two\n"})
    host = env.trees / "p-1a2b3c" / "W2"
    change(host)
    git(host, "commit", "-q", "-m", "more")
    sha = git(host, "rev-parse", "HEAD")
    git(host, "update-ref", REF, sha)
    task_worker(env, sha)
    out = frc.collect(env.sd, "W2", report())
    stop(env)
    return out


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
    out = collect_saved(env, {"src/a.py": "two\n", "other.txt": "o\n"})
    assert out["collected"]["applied"] == ["src/a.py"]
    kept = f"refs/maxapp/box/{NAME}/superlite/remote/p-1a2b3c/W2/stop"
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
