"""`member_call`: the member-call lifecycle for callers outside `sl opinion` (#1647)."""
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

import _t3fake

SCRIPTS = Path(__file__).parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import member_call
import opinion_git
import opinion_records
import opinion_run

APPROVED = {"verdict": "APPROVE"}
UNKNOWN = "0123456789abcdef"
KEYS = {"status", "why", "output", "nonce", "thread", "worktree", "lines"}


class World:
    def __init__(self, t3: _t3fake.T3World, root: Path, tmp: Path) -> None:
        self.t3, self.root, self.tmp = t3, root, tmp
        self.space = member_call.Space(tmp / "run", "refs/council/", "council")
        self.schema = tmp / "schema.json"
        self.schema.write_text('{"type": "object"}', encoding="utf-8")

    def git(self, *args: str) -> str:
        base = ["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
        return subprocess.run([*base, *args], capture_output=True, text=True, timeout=30, check=True).stdout.strip()

    def start(self, member: str = "astra", space: Any = None) -> dict[str, Any]:
        return member_call.start(space or self.space, member, "gpt-6.2", "brief", self.schema, self.root, timeout=30.0)


@pytest.fixture
def world(tmp_path: Path, monkeypatch: Any) -> World:
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "T3CODE_THREAD_ID"):
        monkeypatch.delenv(name, raising=False)
    t3 = _t3fake.install(tmp_path, monkeypatch)
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({"providerInstances": {"codex": {"driver": "codex", "enabled": True}}}))
    monkeypatch.setenv("SUPERLITE_T3_SETTINGS", str(settings))
    monkeypatch.setenv("T3CODE_HOME", str(tmp_path / "t3home"))
    monkeypatch.setenv("FAKE_T3_OUTPUT", json.dumps(APPROVED))
    root = tmp_path / "r"
    root.mkdir()
    t3.add_project(str(root))
    w = World(t3, root, tmp_path)
    w.git("init", "-q")
    w.git("commit", "-q", "--allow-empty", "-m", "one")
    return w


def test_council_space_round_trip(world: World) -> None:
    got = world.start()
    assert (got["status"], got["output"]) == ("ok", APPROVED)
    nonce = got["nonce"]
    assert (world.tmp / "run" / "threads" / f"{nonce}.json").is_file()
    assert world.git("for-each-ref", f"refs/council/{nonce}") != ""
    [call] = [c for c in world.t3.calls() if c[:2] == ["workflow", "start"]]
    assert json.loads(call[6])["title"].startswith("council ")
    rc, lines = member_call.close(world.space, nonce)
    assert (rc, lines) == (0, [f"t3-settle: call t3_thread_organize action=settle threadId={got['thread']}"])
    assert world.git("for-each-ref", f"refs/council/{nonce}") == ""
    assert member_call.read(world.space, nonce)["state"] == "done"


def test_open_record_skips(world: World) -> None:
    rec = opinion_records.claim(world.tmp / "x", "astra", "", {}, folder=world.space.state_dir)
    assert rec is not None
    assert world.start() == {"status": "skipped", "why": "previous thread not finished", "output": None, "worktree": None,
                             "lines": [], "thread": None, "nonce": None}


def test_read_unknown_none(world: World) -> None:
    assert member_call.read(world.space, UNKNOWN) is None


def test_settle_only_done(world: World) -> None:
    got = world.start()
    assert member_call.settle(world.space, got["nonce"]) == []
    member_call.close(world.space, got["nonce"])
    assert member_call.settle(world.space, got["nonce"]) == [f"t3-settle: call t3_thread_organize action=settle threadId={got['thread']}"]
    assert member_call.settle(world.space, UNKNOWN) == []


def test_bad_prefix_raises(tmp_path: Path) -> None:
    assert member_call.check_prefix("refs/council/") == "refs/council/"
    for bad in ("council", "refs/council", "refs/../x/", "refs/"[:0]):
        with pytest.raises(ValueError):
            member_call.check_prefix(bad)
    with pytest.raises(ValueError):
        member_call.Space(tmp_path, "council/", "c")


def test_opinion_defaults_unchanged(tmp_path: Path) -> None:
    sd = tmp_path / "sd"
    assert opinion_records.path(sd, "ab") == sd / "opinions" / "threads" / "ab.json"
    import opinion_git
    assert opinion_git.OPINION_REF == "refs/superlite/opinion/"


def test_cli_read_unknown_exits_1(world: World) -> None:
    p = subprocess.run([sys.executable, str(SCRIPTS / "member_call.py"), "read", "--state-dir", str(world.tmp / "run"), "--ref-prefix",
                        "refs/council/", "--caller", "council", "--nonce", UNKNOWN, "--json"], capture_output=True, text=True, timeout=30)
    assert (p.returncode, p.stdout.strip()) == (1, "null")


def cli(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    import os
    return subprocess.run([sys.executable, str(SCRIPTS / "member_call.py"), *args], capture_output=True, text=True, timeout=30,
                          env={**os.environ, **(env or {})})


def test_every_start_result_has_the_same_keys(world: World, monkeypatch: Any) -> None:
    ok = world.start()
    skipped = world.start()
    monkeypatch.setattr(member_call.opinion_t3, "codex_instance", lambda: None)
    fallback = world.start("sol")
    assert [set(r) for r in (ok, skipped, fallback)] == [KEYS] * 3
    assert (skipped["lines"], fallback["lines"]) == ([], [])


def test_run_is_stored_and_checkpoints_read(world: World) -> None:
    world.git("update-ref", "refs/superlite/run-9/cp", "HEAD")
    got = member_call.start(world.space, "astra", "gpt-6.2", "brief", world.schema, world.root, run="run-9", timeout=30.0)
    rec = member_call.read(world.space, got["nonce"])
    assert rec["run"] == "run-9"
    assert list(rec["checkpoints"]) == ["refs/superlite/run-9/cp"]


def test_extra_never_overwrites_record_fields(world: World) -> None:
    extra = {"nonce": "x", "member": "m", "stage": "s", "state": "done", "ref": "r", "run": "r9", "mine": 1}
    got = member_call.start(world.space, "astra", "gpt-6.2", "brief", world.schema, world.root, run="r1", extra=extra, timeout=30.0)
    rec = member_call.read(world.space, got["nonce"])
    assert (rec["member"], rec["stage"], rec["run"]) == ("astra", "", "r1")
    assert rec["nonce"] == got["nonce"] and rec["ref"] == f"refs/council/{got['nonce']}" and rec["state"] != "done"


def test_extra_lives_under_its_own_key(world: World) -> None:
    extra = {"guarded": True, "opinion_pid": 1, "mine": 1}
    got = member_call.start(world.space, "astra", "gpt-6.2", "brief", world.schema, world.root, extra=extra, timeout=30.0)
    rec = member_call.read(world.space, got["nonce"])
    assert rec["extra"] == extra
    assert "mine" not in rec and "guarded" not in rec and rec["opinion_pid"] != 1


def test_timeout_with_failed_cancel_keeps_its_stop_line(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WF_END", "hang")
    monkeypatch.setattr(member_call.opinion_t3, "POLL_S", 0.1)

    def boom(run: str) -> dict[str, Any]:
        raise member_call.t3_client.T3Error("exit", "cancel refused")

    monkeypatch.setattr(member_call.t3_client, "workflow_cancel", boom)
    got = member_call.start(world.space, "astra", "gpt-6.2", "brief", world.schema, world.root, timeout=1.0)
    assert got["status"] == "skipped" and got["lines"] == [f"t3-stop: call t3_thread_interrupt threadId={got['thread']} stop=true"]


def test_close_guards_with_the_exclude_folder_for_old_records(world: World) -> None:
    (world.root / "state").mkdir()
    (world.root / "state" / "a.txt").write_text("x")
    run = world.tmp / "run"
    space = member_call.Space(run, "refs/council/", "council", exclude=world.root / "state")
    rec = opinion_records.claim(world.root / "state", "astra", "review", {"root": str(world.root), "project": str(world.root),
                                                                         "prefix": "refs/council/"}, folder=run)
    assert rec is not None
    nonce = rec["nonce"]
    snap = opinion_git.snapshot(world.root, world.root / "state", nonce, folder=run, prefix="refs/council/", caller="council")
    rec = opinion_records.update(world.root / "state", nonce, folder=run, **snap)
    payload = opinion_run.payload(rec, "brief", "{}", "codex", "gpt-6.2", 900, "council")
    rec = opinion_records.update(world.root / "state", nonce, folder=run, key=nonce, input=payload, opinion_pid=0)
    opinion_records.update(world.root / "state", nonce, folder=run, state="pending", run_id=opinion_run.start(rec))
    (world.root / "state" / "a.txt").write_text("changed after")
    rc, lines = member_call.close(space, nonce)
    assert rc == 0 and not any("changed the checkout" in x or "unverified" in x for x in lines), lines


def test_exclude_folder_is_left_out_of_snapshot(world: World) -> None:
    (world.root / "state").mkdir()
    (world.root / "state" / "a.txt").write_text("x")
    (world.root / "run").mkdir()
    (world.root / "run" / "b.txt").write_text("y")
    space = member_call.Space(world.root / "run", "refs/council/", "council", exclude=world.root / "state")
    got = world.start(space=space)
    files = world.git("ls-tree", "-r", "--name-only", f"refs/council/{got['nonce']}").split()
    assert "run/b.txt" in files and "state/a.txt" not in files
    assert member_call.read(space, got["nonce"])["exclude"] == str(world.root / "state")


@pytest.mark.parametrize("bad", ["abc", "../x", "0123456789ABCDEF", "0123456789abcde", UNKNOWN + "0"])
def test_read_and_settle_refuse_bad_nonce(world: World, bad: str) -> None:
    for fn in (member_call.read, member_call.settle):
        with pytest.raises(ValueError):
            fn(world.space, bad)
    for cmd in ("read", "settle"):
        p = cli(cmd, "--state-dir", str(world.tmp / "run"), "--ref-prefix", "refs/council/", "--caller", "c", "--nonce", bad)
        assert p.returncode == 2


@pytest.mark.parametrize("bad", ["refs/", "refs/heads/", "refs/heads/x/", "refs/tags/", "refs/remotes/o/"])
def test_protected_prefixes_refused(bad: str) -> None:
    with pytest.raises(ValueError):
        member_call.check_prefix(bad)


@pytest.mark.parametrize("env", [{"SUPERLITE_FLEET_WORKER": "1"}, {"SUPERLITE_HARNESS": "t3-child"}])
def test_cli_refused_for_workers(world: World, env: dict[str, str]) -> None:
    p = cli("read", "--state-dir", str(world.tmp / "run"), "--ref-prefix", "refs/council/", "--caller", "c", "--nonce", UNKNOWN, env=env)
    assert p.returncode == 2 and "refused" in p.stderr


def test_close_cancels_a_run_whose_starter_died(world: World, monkeypatch: Any) -> None:
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait(timeout=30)
    monkeypatch.setenv("FAKE_T3_WF_END", "hang")
    sd = world.space.state_dir
    rec = opinion_records.claim(sd, "astra", "", {"root": str(world.root), "project": str(world.root), "prefix": "refs/council/"}, folder=sd)
    assert rec is not None
    nonce = rec["nonce"]
    snap = opinion_git.snapshot(world.root, sd, nonce, folder=sd, prefix="refs/council/", caller="council")
    rec = opinion_records.update(sd, nonce, folder=sd, **snap)
    payload = opinion_run.payload(rec, "brief", "{}", "codex", "gpt-6.2", 900, "council")
    rec = opinion_records.update(sd, nonce, folder=sd, key=nonce, input=payload, opinion_pid=child.pid)
    opinion_records.update(sd, nonce, folder=sd, state="pending", run_id=opinion_run.start(rec))
    rc, lines = member_call.close(world.space, nonce)
    assert [c for c in world.t3.calls() if c[:2] == ["workflow", "cancel"]] != []
    assert (rc, lines) == (0, ["opinion: astra run wf-1 is cancelled"])
    assert member_call.read(world.space, nonce)["state"] == "pending"


def _open(world: World, space: member_call.Space, member: str, **extra: Any) -> str:
    sd = space.state_dir
    rec = opinion_records.claim(sd, member, "", {"root": str(world.root), "project": str(world.root), "prefix": space.ref_prefix}, folder=sd)
    assert rec is not None
    fields = {"ref": space.ref_prefix + rec["nonce"], **extra}
    opinion_records.update(sd, rec["nonce"], folder=sd, **fields)
    return rec["nonce"]


def test_close_of_one_space_leaves_another_on_the_same_folder(world: World) -> None:
    other = member_call.Space(world.space.state_dir, "refs/other/", "other")
    mine, theirs = _open(world, world.space, "astra"), _open(world, other, "bolt")
    assert member_call.read(world.space, theirs) is None and member_call.read(other, theirs) is not None
    assert member_call.settle(world.space, theirs) == []
    member_call.close(world.space)
    member_call.close(world.space, theirs)
    assert opinion_records.load(world.space.state_dir, theirs, folder=world.space.state_dir)["state"] == "starting"
    assert {x["nonce"] for x in opinion_records.open_records(world.space.state_dir, folder=world.space.state_dir)} >= {theirs}
    assert mine


def test_legacy_record_without_ref_belongs_to_the_opinion_space(world: World) -> None:
    sd = world.space.state_dir
    rec = opinion_records.claim(sd, "astra", "", {"root": str(world.root), "project": str(world.root)}, folder=sd)
    assert rec is not None
    opinion = member_call.Space(sd, opinion_git.OPINION_REF, "sl opinion")
    assert member_call.read(world.space, rec["nonce"]) is None
    assert member_call.read(opinion, rec["nonce"]) is not None


@pytest.mark.parametrize("which", ["schema", "brief"])
def test_cli_start_unreadable_input_is_an_input_error_before_any_claim(world: World, which: str) -> None:
    brief = world.tmp / "brief.md"
    brief.write_text("brief", encoding="utf-8")
    files = {"schema": str(world.schema), "brief": str(brief)}
    files[which] = str(world.tmp / "missing.txt")
    p = cli("start", "--state-dir", str(world.tmp / "run"), "--ref-prefix", "refs/council/", "--caller", "council", "--member", "astra",
            "--model", "gpt-6.2", "--root", str(world.root), "--brief-file", files["brief"], "--schema-file", files["schema"], "--timeout", "30")
    assert (p.returncode, p.stdout, len(p.stderr.strip().splitlines()), "Traceback" in p.stderr) == (2, "", 1, False)
    assert not (world.tmp / "run").exists() or not list((world.tmp / "run").glob("*"))
    assert world.git("for-each-ref", "refs/council/") == ""
    assert world.start()["status"] == "ok"


def test_cli_start_lifecycle_io_error_is_not_an_input_error(world: World, monkeypatch: Any) -> None:
    brief = world.tmp / "brief.md"
    brief.write_text("brief", encoding="utf-8")

    def broken(*_a: Any, **_k: Any) -> Any:
        raise OSError("disk full")

    monkeypatch.setattr(member_call.opinion_records, "update", broken)
    with pytest.raises(OSError, match="disk full"):
        member_call.main(["start", "--state-dir", str(world.tmp / "run"), "--ref-prefix", "refs/council/", "--caller", "council", "--member", "astra",
                          "--model", "gpt-6.2", "--root", str(world.root), "--brief-file", str(brief), "--schema-file", str(world.schema), "--timeout", "30"])
