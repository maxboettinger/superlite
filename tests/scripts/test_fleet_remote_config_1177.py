"""A remote worker gets the run's current test-cmd.json and stable.json on every send, mapped to its tree (#1177)."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
import pytest
from test_fleet_remote_worker import start_files, show  # noqa: F401
from helpers.fleet import fleet_remote_worker_world as world, plan_for, record  # noqa: F401
from test_fleet_remote_briefs_1090 import pushes, files_of
from helpers import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import fleet_remote as fr  # noqa: E402
import fleet_remote_worker as rw  # noqa: E402

CFG = ".superlite/test-cmd.json"


def sent(world):
    return json.loads((world.sd / "remote" / "W1" / "config-sent.json").read_text())


def cfg_pushes(world):
    return [a for a in pushes(world) if CFG in files_of(a)]


def spawn_research(world, text='{"test": "pytest"}'):
    (world.sd / "test-cmd.json").write_text(text)
    rw.spawn(world.sd, "research", None, world.proj, "box")


def new_cmd(world):
    (world.sd / "test-cmd.json").write_text(json.dumps({"test": f"pytest {world.proj}/tests", "files": "{files}"}))


def brief(world, n="q.md"):
    b = world.sd / "briefs" / n; b.write_text("question")
    return str(b)


def test_spawn_records_config_sent(world):
    spawn_research(world)
    _, start = start_files(world)
    blob = world.git("show", f"{start}:{CFG}").encode()
    assert sent(world) == {"test-cmd.json": hashlib.sha256(blob).hexdigest()}


def test_send_brief_resyncs_changed_test_cmd(world, capsys):
    spawn_research(world)
    new_cmd(world)
    rw.send_brief(world.sd, "W1", brief(world), "Q1")
    tree = world.trees / fr.tree_name(world.sd, "W1")
    host = (tree / CFG).read_text()
    assert "{files}" in host and str(tree) in host and str(world.proj) not in host
    assert str(world.proj) in (world.sd / "test-cmd.json").read_text()
    cfg = cfg_pushes(world)
    assert len(cfg) == 1
    es = [json.loads(x) for x in (world.tmp / "log").read_text().splitlines()]
    e = next(e for e in es if e["argv"] == cfg[0])
    assert Path(e["cwd"]).resolve() != world.proj.resolve()
    assert "W1: .superlite/test-cmd.json re-synced to box (#1177)" in capsys.readouterr().err


def test_unchanged_config_is_not_pushed(world):
    spawn_research(world)
    rw.send_brief(world.sd, "W1", brief(world, "a.md"), "A")
    rw.send_brief(world.sd, "W1", brief(world, "b.md"), "B")
    assert cfg_pushes(world) == []


def test_changed_config_is_pushed_once(world):
    spawn_research(world)
    new_cmd(world)
    rw.send_brief(world.sd, "W1", brief(world, "a.md"), "A")
    rw.send_brief(world.sd, "W1", brief(world, "b.md"), "B")
    assert len(cfg_pushes(world)) == 1


def test_send_task_resyncs_stable_json(world):
    plan = plan_for(world)
    rw.spawn(world.sd, "implementer", "sonnet", world.proj, "box", task="T3", plan=str(plan))
    (world.sd / "stable.json").write_text('{"stable": true}')
    sl = str(rw.SUPERLITE_ROOT) + "/skills/subagent-driven-development/scripts/sl"
    rw.send_task(world.sd, "W1", str(plan), ["T3"], sl)
    tree = world.trees / fr.tree_name(world.sd, "W1")
    assert (tree / ".superlite/stable.json").read_text() == '{"stable": true}'
    assert "stable.json" in sent(world)


def test_missing_record_pushes_once(world):
    spawn_research(world)
    (world.sd / "remote" / "W1" / "config-sent.json").unlink()
    rw.send_brief(world.sd, "W1", brief(world, "a.md"), "A")
    assert len(cfg_pushes(world)) == 1
    rw.send_brief(world.sd, "W1", brief(world, "b.md"), "B")
    assert len(cfg_pushes(world)) == 1


def test_staged_names_the_project_repo(world):
    genv = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    with rw.staged(world.proj, {CFG: b"{}"}) as root:
        out = subprocess.run(["git", "-C", str(root), "rev-parse", "--show-toplevel", "--git-common-dir"], capture_output=True, text=True, env=genv, check=True).stdout.split("\n")
        assert Path(out[0]).resolve() == root.resolve()
        assert (root / out[1] if not os.path.isabs(out[1]) else Path(out[1])).resolve() == (world.proj / ".git").resolve()
        assert (root / CFG).read_bytes() == b"{}"
    assert not root.exists()


def test_staged_outside_git_raises(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    for k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(k, raising=False)
    d = tmp_path / "plain"; d.mkdir()
    with pytest.raises(OSError, match="cannot find the git dir"):
        with rw.staged(d, {CFG: b"{}"}):
            pass


def test_push_failure_raises_and_keeps_record(world, monkeypatch):
    spawn_research(world)
    before = (world.sd / "remote" / "W1" / "config-sent.json").read_text()
    new_cmd(world)
    def boom(*a, **k):
        raise fr.RemoteError("down")
    monkeypatch.setattr(rw.fr, "push", boom)
    rec = record(world)["remote"]
    listing = lambda: {p.name for p in Path(tempfile.gettempdir()).glob("sl-sync-*")}
    was = listing()
    with pytest.raises(OSError, match="down"):
        rw.sync_config(world.sd, "W1", rec, world.proj, rw._mapper(world.sd, world.proj, rec["tree"], rec["plugin"], None))
    assert (world.sd / "remote" / "W1" / "config-sent.json").read_text() == before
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
    with rw.staged(sub, {CFG: b"{}"}) as root:
        assert Path(git(root, "rev-parse", "--show-toplevel")).resolve() == root.resolve()
        assert Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve() == (sup / ".git" / "modules" / "sub").resolve()
        assert git(root, "rev-parse", "HEAD") == git(sub, "rev-parse", "HEAD")
    assert not root.exists()
    assert not (sub / CFG).exists()
