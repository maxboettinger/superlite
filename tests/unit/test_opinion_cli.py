"""sl opinion: command line, fake agents and member calls."""
import errno
import json
import os
import pytest
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

import _codexfake
import _t3fake

from superlite.backends import t3 as t3_client
from superlite.fleet import member_call, opinion, opinion_run, opinion_t3
from superlite.opinion import codex as opinion_codex, git as opinion_git, records as opinion_records
from superlite.workflow import findings
from helpers import ENTRY  # noqa: E402 | runs one packaged tool: [python, ENTRY, <tool>]


# --- member_call_1647 -----------------------------------------------------------------------------------------------
# `member_call`: the member-call lifecycle for callers outside `sl opinion` (#1647).

SCRIPTS = Path(__file__).parents[2] / "skills" / "subagent-driven-development" / "scripts"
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
    from superlite.opinion import git as opinion_git
    assert opinion_git.OPINION_REF == "refs/superlite/opinion/"


def test_cli_read_unknown_exits_1(world: World) -> None:
    p = subprocess.run([sys.executable, str(ENTRY), "member_call", "read", "--state-dir", str(world.tmp / "run"), "--ref-prefix",
                        "refs/council/", "--caller", "council", "--nonce", UNKNOWN, "--json"], capture_output=True, text=True, timeout=30)
    assert (p.returncode, p.stdout.strip()) == (1, "null")


def cli(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    import os
    return subprocess.run([sys.executable, str(ENTRY), "member_call", *args], capture_output=True, text=True, timeout=30,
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


# --- member_call_council_1647 ---------------------------------------------------------------------------------------
# A council stand-in drives `sl member_call` through its CLI only (#1647): no superlite import.

SCRIPT = "member_call"  # a packaged tool: [python, ENTRY, SCRIPT]


def call(tmp: Path, *args: str) -> tuple[int, Any]:
    space = ["--state-dir", str(tmp / "run"), "--ref-prefix", "refs/council/", "--caller", "council", "--json"]
    p = subprocess.run([sys.executable, str(ENTRY), SCRIPT, args[0], *space, *args[1:]], capture_output=True, text=True, timeout=60)
    return p.returncode, json.loads(p.stdout)


def git(root: Path, *args: str) -> str:
    base = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
    return subprocess.run([*base, *args], capture_output=True, text=True, timeout=30, check=True).stdout.strip()


def test_council_stand_in_cli(tmp_path: Path, monkeypatch: Any) -> None:
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "T3CODE_THREAD_ID"):
        monkeypatch.delenv(name, raising=False)
    t3 = _t3fake.install(tmp_path, monkeypatch)
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({"providerInstances": {"codex": {"driver": "codex", "enabled": True}}}))
    monkeypatch.setenv("SUPERLITE_T3_SETTINGS", str(settings))
    monkeypatch.setenv("T3CODE_HOME", str(tmp_path / "t3home"))
    monkeypatch.setenv("FAKE_T3_OUTPUT", json.dumps({"verdict": "APPROVE"}))
    root = tmp_path / "r"
    root.mkdir()
    t3.add_project(str(root))
    git(root, "init", "-q")
    git(root, "commit", "-q", "--allow-empty", "-m", "one")
    (tmp_path / "brief.md").write_text("brief", encoding="utf-8")
    (tmp_path / "schema.json").write_text('{"type": "object"}', encoding="utf-8")

    rc, started = call(tmp_path, "start", "--member", "astra", "--model", "gpt-6.2", "--root", str(root),
                       "--brief-file", str(tmp_path / "brief.md"), "--schema-file", str(tmp_path / "schema.json"), "--timeout", "30")
    assert (rc, started["status"], started["output"]) == (0, "ok", {"verdict": "APPROVE"})
    nonce = started["nonce"]
    assert git(root, "for-each-ref", f"refs/council/{nonce}") != ""

    rc, rec = call(tmp_path, "read", "--nonce", nonce)
    assert (rc, rec["state"]) == (0, "pending")

    rc, closed = call(tmp_path, "close", "--nonce", nonce)
    assert (rc, closed["rc"]) == (0, 0)
    assert closed["lines"] == [f"t3-settle: call t3_thread_organize action=settle threadId={started['thread']}"]
    assert git(root, "for-each-ref", f"refs/council/{nonce}") == ""

    rc, rec = call(tmp_path, "read", "--nonce", nonce)
    assert (rc, rec["state"]) == (0, "done")


# --- opinion_cli ----------------------------------------------------------------------------------------------------
# `sl opinion`: the CLI over the opinion modules, against the fake t3 and the fake codex.

GIT_VARS = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")
CLEARED = (*GIT_VARS, "T3CODE_THREAD_ID", "SUPERLITE_T3_SETTINGS", "SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_ROLE",
           "SUPERLITE_STATE_DIR", "CLAUDE_CODE_ENTRYPOINT")
PLAN = "# Plan\n\nThe plan body.\n"
APPROVED_CLI = '{"verdict": "APPROVED", "findings": []}'


def finding(file: str, line: int, quote: str, **extra: Any) -> dict[str, Any]:
    return {"file": file, "line": line, "quote": quote, "problem": "p", "fix": "f", **extra}


class WorldCli:
    def __init__(self, tmp: Path, t3: _t3fake.T3World, codex: _codexfake.CodexWorld, root: Path, capsys: Any,
                 monkeypatch: Any) -> None:
        self.tmp, self.t3, self.codex, self.root, self.capsys, self.mp = tmp, t3, codex, root, capsys, monkeypatch
        self.sd = root / ".superlite"
        self.plan = root / "plan.md"
        self.packet = self.sd / "review-packet.md"
        self.t3home = tmp / "t3home"
        self.project = ""

    def git(self, *args: str) -> str:
        env = {k: v for k, v in os.environ.items() if k not in GIT_VARS}
        base = ["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
        return subprocess.run([*base, *args], capture_output=True, text=True, timeout=30, check=True, env=env).stdout

    def main(self, *args: str) -> tuple[int, str, str]:
        self.capsys.readouterr()
        code = opinion.main(list(args))
        got = self.capsys.readouterr()
        return code, got.out, got.err

    def review(self, rnd: int, member: str = "sol") -> tuple[int, str, str]:
        return self.main("run", "--stage", "review", "--plan", str(self.plan), "--round", str(rnd),
                         "--input", str(self.packet), "--member", member)

    def t3_mode(self, instance: bool = True, register: bool = True, lead_in: Path | None = None) -> None:
        self.mp.setenv("SUPERLITE_HARNESS", "t3")
        settings = self.tmp / "settings.json"
        rows = {"codex": {"driver": "codex"}} if instance else {"claude": {"driver": "claudeAgent"}}
        settings.write_text(json.dumps({"providerInstances": rows}), encoding="utf-8")
        self.mp.setenv("SUPERLITE_T3_SETTINGS", str(settings))
        self.project = self.t3.add_project(str(self.root)) if register else ""
        if lead_in is not None:  # the lead's thread lives in another project than the reviewed repository
            lead_in.mkdir(exist_ok=True)
            lead_project = self.t3.add_project(str(lead_in))
        else:
            lead_project = self.project or self.t3.add_project(str(self.tmp / "lead-project"))
        out = subprocess.run([str(_t3fake.FAKE), "thread", "start", lead_project, "-", "--title", "lead", "--json"],
                             input="hi", capture_output=True, text=True, check=True, timeout=30).stdout
        self.mp.setenv("T3CODE_THREAD_ID", json.loads(out)["threadId"])

    def opinion_starts(self) -> list[list[str]]:
        return [c for c in self.t3.calls() if c[:3] == ["workflow", "start", "member-call"]]

    def thread_starts(self) -> list[list[str]]:
        return [c for c in self.t3.calls() if c[:2] == ["thread", "start"] and "--worktree" in c]

    def records(self) -> list[dict[str, Any]]:
        return [json.loads(p.read_text()) for p in (self.sd / "opinions" / "threads").glob("*.json")]

    def opinion_refs(self) -> str:
        return self.git("for-each-ref", "refs/superlite/opinion/")


@pytest.fixture
def w(tmp_path: Path, monkeypatch: Any, capsys: Any) -> WorldCli:
    for name in CLEARED:
        monkeypatch.delenv(name, raising=False)
    t3 = _t3fake.install(tmp_path, monkeypatch)
    codex = _codexfake.install(tmp_path, monkeypatch)
    monkeypatch.setenv("T3CODE_HOME", str(tmp_path / "t3home"))
    monkeypatch.setenv("SUPERLITE_HARNESS", "claude-code")
    monkeypatch.setenv("FAKE_CODEX_OUTPUT", APPROVED_CLI)
    monkeypatch.setenv("FAKE_T3_OUTPUT", APPROVED_CLI)
    for name in ("FAKE_T3_WF_END", "FAKE_T3_WF_ERROR", "FAKE_T3_OUTPUT_SOL", "FAKE_T3_OUTPUT_ASTRA"):
        monkeypatch.delenv(name, raising=False)
    root = (tmp_path / "r").resolve()
    root.mkdir()
    world = WorldCli(tmp_path, t3, codex, root, capsys, monkeypatch)
    world.git("init", "-q")
    # no .gitignore for .superlite/: opinion_git.tree_of fails on an ignored state folder (incident logged by T11)
    (root / "a.txt").write_text("alpha\nbeta\n", encoding="utf-8")
    world.plan.write_text(PLAN, encoding="utf-8")
    world.git("add", "-A")
    world.git("commit", "-q", "-m", "base")
    world.sd.mkdir()
    world.packet.write_text("# Review packet\n", encoding="utf-8")
    monkeypatch.chdir(root)
    return world


@pytest.mark.parametrize(("var", "value", "profile"), [("SUPERLITE_HARNESS", "t3-child", "t3-child"),
                                                       ("SUPERLITE_HARNESS", "t3-unknown", "t3-unknown"),
                                                       ("SUPERLITE_FLEET_WORKER", "W1", "fleet-worker")])
def test_refused_profiles(w: WorldCli, var: str, value: str, profile: str) -> None:
    w.mp.setenv(var, value)
    for args in (["run", "--stage", "review", "--plan", str(w.plan), "--round", "1", "--input", str(w.packet), "--member", "sol"],
                 ["reject", "--plan", str(w.plan), "--id", "review-1-sol-1", "--why", "x"],
                 ["cleanup", "--plan", str(w.plan)]):
        code, _, err = w.main(*args)
        assert code == 2
        assert f"opinion: refused in {profile}: only a lead asks for opinions" in err
    assert w.codex.calls() == []


def test_claude_code_runs_codex_exec(w: WorldCli) -> None:
    code, out, _ = w.review(1, "astra,sol")
    assert code == 0
    calls = w.codex.calls()
    assert len(calls) == 2
    for c in calls:
        argv = c["argv"]
        assert argv[argv.index("-s") + 1] == "read-only"
        assert argv[argv.index("-C") + 1] == str(w.root)
    assert sorted(c["argv"][c["argv"].index("-m") + 1] for c in calls) == ["gpt-6.2-astra", "gpt-6.2-sol"]
    assert w.opinion_refs() == ""
    assert f"results: {w.sd / 'opinions' / 'review-1.json'}" in out.splitlines()


def test_review_results_name_the_head_sol_saw(w: WorldCli) -> None:  # #1970
    assert w.review(1)[0] == 0
    results = json.loads((w.sd / "opinions" / "review-1.json").read_text())
    assert results["head"] == w.git("rev-parse", "HEAD").strip()


def test_t3_run_end_to_end_workflow(w: WorldCli) -> None:
    w.t3_mode()
    (w.root / "a.txt").write_text("alpha\nbeta\ndirty\n", encoding="utf-8")
    before = w.git("status", "--porcelain")
    code, out, err = w.review(1)
    assert code == 0, out + err
    [argv] = w.opinion_starts()
    payload = json.loads(argv[argv.index("--input") + 1])
    assert (payload["instance"], payload["project"]) == ("codex", str(w.root))
    assert re.fullmatch(r"[0-9a-f]{40}", payload["baseRef"])
    assert w.thread_starts() == []
    assert w.codex.calls() == []
    assert w.opinion_refs() == ""
    assert w.git("branch", "--list", "t3/*") == ""
    assert not [p for p in (w.t3home / "worktrees").rglob("*") if p.is_dir() and p.name.startswith("t3-")]
    assert [r["state"] for r in w.records()] == ["done"]
    assert w.git("status", "--porcelain") == before
    assert "opinion: sol APPROVED findings=0" in out.splitlines()
    assert f"report: {w.sd / 'opinions' / 'FR1-sol.json'}" in out.splitlines()
    assert not any(x.startswith("t3-stop:") for x in out.splitlines())


@pytest.mark.parametrize("case", ["no-instance", "unregistered", "no-checkout", "no-workflow", "snapshot"])
def test_fallbacks_to_codex_exec(w: WorldCli, case: str) -> None:
    if case != "unregistered":
        w.t3_mode(instance=case != "no-instance")
    why = {"no-instance": "no codex instance", "unregistered": f"No project is registered at {w.root}.", "no-checkout": f"no git checkout for {w.root}",
           "no-workflow": "No workflow named member-call is registered.", "snapshot": "snapshot failed: boom"}[case]
    if case == "unregistered":
        w.t3_mode(register=False)
    if case == "no-checkout":
        w.mp.setattr(opinion_t3, "repo_folder", lambda _root: None)
    if case == "no-workflow":
        w.mp.setenv("FAKE_T3_WF_ERROR", "No workflow named member-call is registered.")
    if case == "snapshot":
        def boom(*_a: Any, **_kw: Any) -> dict[str, str]:
            raise opinion_git.SnapshotError("boom")
        w.mp.setattr(opinion_git, "snapshot", boom)
    code, out, err = w.review(1)
    assert code == 0
    assert len(w.codex.calls()) == 1
    assert [x for x in err.splitlines() if "via codex exec" in x] == [f"opinion: sol via codex exec ({why})"]
    assert "opinion: sol APPROVED findings=0" in out.splitlines()
    assert w.opinion_refs() == ""
    assert all(r["state"] not in opinion_records.OPEN for r in w.records()) if w.sd.joinpath("opinions", "threads").is_dir() else True


def test_reviewing_another_repository_than_the_threads_project(w: WorldCli) -> None:
    w.t3_mode(lead_in=w.tmp / "project-a")
    code, out, err = w.review(1)
    assert code == 0, out + err
    [argv] = w.opinion_starts()
    assert json.loads(argv[argv.index("--input") + 1])["project"] == str(w.root)
    assert "opinion: sol APPROVED findings=0" in out.splitlines()
    assert [r["state"] for r in w.records()] == ["done"]
    assert w.opinion_refs() == ""
    assert not [p for p in (w.t3home / "worktrees").rglob("*") if p.is_dir() and p.name.startswith("t3-")]
    assert not any("is not a working tree" in x for x in (out + err).splitlines())


def test_checkpoint_failure_after_snapshot_leaves_no_ref(w: WorldCli) -> None:
    w.t3_mode()

    def boom(*_a: Any) -> dict[str, str]:
        raise opinion_git.SnapshotError("for-each-ref failed")
    w.mp.setattr(opinion_git, "checkpoint_refs", boom)
    code, _, err = w.review(1)
    assert code == 0
    assert "opinion: sol via codex exec (snapshot failed: for-each-ref failed)" in err.splitlines()
    assert w.opinion_refs() == ""
    assert [r["state"] for r in w.records()] == ["failed"]


def test_plan_members_read_one_copy(w: WorldCli) -> None:
    w.mp.setenv("FAKE_CODEX_OUTPUT", '{"verdict": "APPROVE", "findings": []}')
    code, out, _ = w.main("run", "--stage", "plan", "--plan", str(w.plan), "--input", str(w.plan), "--member", "astra,sol")
    assert code == 0
    copy = w.sd / "opinions" / "plan-1.md"
    assert copy.read_text(encoding="utf-8") == PLAN
    calls = w.codex.calls()
    assert len(calls) == 2
    assert all(str(copy) in c["stdin"] for c in calls)
    assert all(str(w.plan) + "\n" not in c["stdin"] for c in calls)
    assert f"results: {w.sd / 'opinions' / 'plan-1.json'}" in out.splitlines()
    assert not any(x.startswith("report:") for x in out.splitlines())


def test_review_brief_names_full_diff(w: WorldCli) -> None:
    full = w.sd / "review-full.diff"
    _, _, err = w.review(1)
    assert f"opinion: no {full}; build the packet with --full-diff" in err.splitlines()
    assert str(full) not in w.codex.calls()[0]["stdin"]
    full.write_text("diff --git a/a.txt b/a.txt\n", encoding="utf-8")
    _, _, err = w.review(2)
    assert "--full-diff" not in err
    stdin = w.codex.calls()[1]["stdin"]
    assert str(full) in stdin and str(w.packet) in stdin


def test_skip_lines_and_report_none(w: WorldCli) -> None:
    w.mp.setattr(opinion, "TIMEOUT_S", 1)
    w.mp.setenv("FAKE_CODEX_HANG", "1")
    code, out, _ = w.review(1)
    assert code == 0
    assert "opinion: sol skipped: timed out after 1 s" in out.splitlines()
    assert "report: none (sol skipped: timed out after 1 s)" in out.splitlines()
    w.mp.delenv("FAKE_CODEX_HANG")
    w.mp.setenv("FAKE_CODEX_OUTPUT", '{"verdict": 1}')
    code, out, _ = w.review(2)
    assert code == 0
    assert any(x.startswith("opinion: sol skipped: malformed output: ") for x in out.splitlines())
    assert any(x.startswith("report: none (sol skipped: malformed output: ") for x in out.splitlines())


def test_t3_timeout_holds_report(w: WorldCli) -> None:
    w.t3_mode()
    w.mp.setenv("FAKE_T3_WF_END", "hang")
    w.mp.setattr(opinion, "TIMEOUT_S", 1)
    w.mp.setattr(opinion_t3, "POLL_S", 0.1)
    code, out, _ = w.review(1)
    assert code == 0
    assert ["workflow", "cancel", "wf-1", "--json"] in w.t3.calls()
    assert "opinion: sol skipped: timed out after 1 s" in out.splitlines()
    assert "report: none (sol skipped: timed out after 1 s)" in out.splitlines()
    assert not any(x.startswith(("t3-stop:", "report: held")) for x in out.splitlines())
    assert [r["state"] for r in w.records()] == ["done"]  # the run's own cleanup closed the cancelled run
    assert w.opinion_refs() == ""
    assert not [p for p in (w.t3home / "worktrees").rglob("*") if p.is_dir() and p.name.startswith("t3-")]


def test_t3_failed_cancel_keeps_record_and_prints_stop_line(w: WorldCli) -> None:
    w.t3_mode()
    w.mp.setenv("FAKE_T3_WF_END", "hang")
    w.mp.setattr(opinion, "TIMEOUT_S", 1)
    w.mp.setattr(opinion_t3, "POLL_S", 0.1)

    def boom(run: str) -> dict[str, Any]:
        raise t3_client.T3Error("exit", "cancel refused")

    w.mp.setattr(t3_client, "workflow_cancel", boom)
    code, out, _ = w.review(1)
    assert code == 0
    [rec] = w.records()
    assert rec["state"] == "pending" and rec["run_id"] == "wf-1"
    assert out.splitlines().count(f"t3-stop: call t3_thread_interrupt threadId={rec['thread']} stop=true") == 1
    assert w.opinion_refs() != ""


def test_two_ambiguous_starts_print_the_pending_line_once_and_hold_the_report(w: WorldCli) -> None:
    w.t3_mode()

    def silent(workflow: str, key: str, payload: dict[str, Any]) -> dict[str, Any]:
        raise t3_client.T3Error("timeout", "t3 workflow start timed out")

    w.mp.setattr(t3_client, "workflow_start", silent)
    code, out, _ = w.review(1)
    assert code == 0
    [rec] = w.records()
    assert rec["state"] == "submitted"
    lines = out.splitlines()
    assert lines.count(f"t3-stop: pending sol nonce {rec['nonce']}") == 1
    assert "opinion: sol skipped: t3 workflow start timed out" in lines
    assert "report: none (sol skipped: t3 workflow start timed out)" in lines  # no report exists to route; the open record keeps the guard pending
    assert [x["state"] for x in w.records()] == ["submitted"]


def test_report_held_until_the_guard_runs(w: WorldCli) -> None:
    w.t3_mode()
    lead = os.environ["T3CODE_THREAD_ID"]
    real = t3_client.thread_show

    def show(thread: str, messages: int = 3) -> dict[str, Any]:
        if thread != lead:
            raise t3_client.T3Error("failed", "boom")
        return real(thread, messages)

    w.mp.setattr(t3_client, "thread_show", show)
    code, out, _ = w.review(1)
    assert code == 0
    assert "opinion: sol APPROVED findings=0" in out.splitlines()
    [rec] = w.records()
    assert rec["state"] == "pending"
    fr = w.sd / "opinions" / "FR1-sol.json"
    assert [x for x in out.splitlines() if x.startswith("report:")] == [
        f"report: held until `sl opinion cleanup --plan {w.plan} --wait` exits 0: {fr}"]
    w.mp.setattr(t3_client, "thread_show", real)
    code, out, _ = w.main("cleanup", "--plan", str(w.plan), "--wait")
    assert code == 0, out
    assert [r["state"] for r in w.records()] == ["done"]


def test_guard_reports_changed_dirty_file(w: WorldCli) -> None:
    w.t3_mode()
    (w.root / "a.txt").write_text("alpha\nbeta\ndirty\n", encoding="utf-8")
    real = t3_client.thread_show
    lead = os.environ["T3CODE_THREAD_ID"]

    def show(thread: str, messages: int = 3) -> dict[str, Any]:  # the run's own cleanup cannot reach the thread: the record stays open
        if thread != lead:
            raise t3_client.T3Error("failed", "boom")
        return real(thread, messages)

    w.mp.setattr(t3_client, "thread_show", show)
    assert w.review(1)[0] == 0
    (w.root / "a.txt").write_text("alpha\nbeta\nchanged\n", encoding="utf-8")
    w.mp.setattr(t3_client, "thread_show", real)
    code, out, _ = w.main("cleanup", "--plan", str(w.plan))
    assert code == 0
    assert "opinion: sol changed the checkout: a.txt" in out.splitlines()


def test_second_run_skips_open_member(w: WorldCli) -> None:
    w.t3_mode()
    rec = opinion_records.claim(w.sd, "sol", "review", {"root": str(w.root), "project": w.project, "run": "r"})
    assert rec is not None
    opinion_records.update(w.sd, rec["nonce"], state="submitted", key=rec["nonce"], input={"title": "x"})  # a run record whose caller is alive
    code, out, _ = w.review(1)
    assert code == 0
    assert "opinion: sol skipped: previous thread not finished" in out.splitlines()
    assert "report: none (sol skipped: previous thread not finished)" in out.splitlines()
    assert w.opinion_starts() == []
    assert w.thread_starts() == []
    assert w.codex.calls() == []


def test_worktree_prefix_stripped(w: WorldCli) -> None:
    w.t3_mode()
    wt = w.t3home / "worktrees" / w.root.name / "t3-fake-2"
    answer = {"verdict": "CHANGES_REQUESTED", "findings": [finding(f"{wt}/a.txt", 1, "alpha", tier=1)]}
    w.mp.setenv("FAKE_T3_OUTPUT_SOL", json.dumps(answer))
    code, out, err = w.review(1)
    assert code == 0, out + err
    assert "opinion: sol CHANGES_REQUESTED findings=1" in out.splitlines()
    results = json.loads((w.sd / "opinions" / "review-1.json").read_text())
    assert [f["file"] for f in results["members"]["sol"]["findings"]] == ["a.txt"]
    report = json.loads((w.sd / "opinions" / "FR1-sol.json").read_text())
    assert [f["file"] for f in report["findings"]] == ["a.txt"]


def test_report_passes_quote_screen(w: WorldCli) -> None:
    real = "def parse(text): return text.split()"
    (w.root / "b.py").write_text(real + "\n\n", encoding="utf-8")
    answer = {"verdict": "CHANGES_REQUESTED",
              "findings": [finding("b.py", 1, real, tier=1), finding("b.py", 2, "text that is nowhere in it", tier=1)]}
    w.mp.setenv("FAKE_CODEX_OUTPUT_SOL", json.dumps(answer))
    code, out, _ = w.review(1)
    assert code == 0
    fr = w.sd / "opinions" / "FR1-sol.json"
    assert f"report: {fr}" in out.splitlines()
    kept, notes = findings.screen(findings.collect([str(fr)], w.root), w.root, w.sd)
    assert [f["quote"] for f in kept] == [real]
    assert any(n.startswith("UNVERIFIED b.py:2") for n in notes)
    code, out, _ = w.main("reject", "--plan", str(w.plan), "--id", "review-1-sol-1", "--why", "quote is not in the diff")
    assert code == 0
    assert out.splitlines() == ["rejected review-1-sol-1"]
    assert real not in [f["quote"] for f in json.loads(fr.read_text())["findings"]]
    kept, _ = findings.screen(findings.collect([str(fr)], w.root), w.root, w.sd)
    assert kept == []


def test_round_rules(w: WorldCli) -> None:
    code, _, err = w.main("run", "--stage", "review", "--plan", str(w.plan), "--input", str(w.packet), "--member", "sol")
    assert code == 2 and "--round" in err
    code, _, err = w.main("run", "--stage", "plan", "--plan", str(w.plan), "--round", "1", "--input", str(w.plan),
                          "--member", "sol")
    assert code == 2 and "--round" in err
    assert w.codex.calls() == []
    assert w.review(1)[0] == 0
    code, _, err = w.review(1)
    assert code == 2
    assert f"opinion: review round 1 already ran ({w.sd / 'opinions' / 'review-1.json'})" in err.splitlines()
    assert len(w.codex.calls()) == 1


def test_running_review_holds_its_round_until_it_dies(w: WorldCli) -> None:
    second: list[tuple[int, str, str]] = []
    asked: list[str] = []

    def ask(model: str, *_a: Any) -> tuple[Any, str]:
        asked.append(model)
        if len(asked) == 1:  # the second run of round 1 starts while the first one's member still works
            second.append(w.review(1))
        return json.loads(APPROVED_CLI), ""
    w.mp.setattr(opinion_codex, "ask", ask)
    assert w.review(1)[0] == 0
    [(code, _, err)] = second
    assert code == 2
    assert f"opinion: review round 1 already ran ({w.sd / 'opinions' / 'review-1.json'})" in err.splitlines()
    assert len(asked) == 1

    def die(*_a: Any) -> tuple[Any, str]:
        raise RuntimeError("killed")
    w.mp.setattr(opinion_codex, "ask", die)
    with pytest.raises(RuntimeError):
        w.review(2)
    w.mp.setattr(opinion_codex, "ask", ask)
    w.mp.setattr(opinion_records, "pid_alive", lambda _pid: False)  # the killed run's process is gone
    assert w.review(2)[0] == 0


def test_overlapping_review_runs_take_different_numbers(w: WorldCli) -> None:
    dests: list[str] = []

    def ask(_model: str, _brief: str, _schema: Path, dest: Path, *_a: Any) -> tuple[Any, str]:
        dests.append(dest.name)
        if len(dests) == 1:  # the second run starts and ends while the first one's member still works
            assert w.review(2)[0] == 0
        return json.loads(APPROVED_CLI), ""
    w.mp.setattr(opinion_codex, "ask", ask)
    assert w.review(1)[0] == 0
    assert dests == ["out-review-1-sol.json", "out-review-2-sol.json"]
    assert sorted(p.name for p in (w.sd / "opinions").glob("review-*.json")) == ["review-1.json", "review-2.json"]


def test_full_diff_is_the_one_beside_the_packet(w: WorldCli) -> None:
    stale = w.sd / "review-full.diff"
    stale.write_text("diff --git a/old b/old\n", encoding="utf-8")
    elsewhere = w.tmp / "elsewhere"
    elsewhere.mkdir()
    w.packet = elsewhere / "review-packet.md"
    w.packet.write_text("# Review packet\n", encoding="utf-8")
    _, _, err = w.review(1)
    assert f"opinion: no {elsewhere / 'review-full.diff'}; build the packet with --full-diff" in err.splitlines()
    assert str(stale) not in w.codex.calls()[0]["stdin"]
    full = elsewhere / "review-full.diff"
    full.write_text("diff --git a/a.txt b/a.txt\n", encoding="utf-8")
    assert w.review(2)[0] == 0
    stdin = w.codex.calls()[1]["stdin"]
    assert str(full) in stdin and str(stale) not in stdin


def test_private_run_folder_reviews_the_launch_repository(w: WorldCli) -> None:
    w.t3_mode()
    w.mp.setenv("FAKE_T3_WF_ERROR", "No workflow named member-call is registered.")  # the snapshot runs, then codex exec answers
    w.mp.setenv("CLAUDE_PROJECT_DIR", str(w.root))
    w.sd = Path(os.environ["SUPERLITE_HOME"]) / "sessions" / "s1.d" / ".superlite"
    w.sd.mkdir(parents=True)
    w.plan = w.sd / "plan.md"
    w.plan.write_text(PLAN, encoding="utf-8")
    sources: list[Path] = []
    real = opinion_git.snapshot

    def snapshot(root: Path, sd: Path, nonce: str, **kw: Any) -> dict[str, str]:
        sources.append(root)
        return real(root, sd, nonce, **kw)
    w.mp.setattr(opinion_git, "snapshot", snapshot)
    code, out, err = w.review(1)
    assert code == 0, out + err
    assert sources == [w.root]
    [call] = w.codex.calls()
    assert call["argv"][call["argv"].index("-C") + 1] == str(w.root)


def test_t3_brief_names_the_thread_directory_not_the_lead_checkout(w: WorldCli) -> None:
    w.t3_mode()
    assert w.review(1)[0] == 0
    [thread] = [t for t in w.t3.state()["threads"].values() if t["title"] != "lead"]
    sent = thread["messages"][0]["text"]
    assert "Repository root: your current working directory." in sent
    assert f"Repository root: {w.root}" not in sent
    assert str(w.packet) in sent
    w.mp.setenv("SUPERLITE_HARNESS", "claude-code")
    assert w.review(2)[0] == 0
    assert f"Repository root: {w.root}." in w.codex.calls()[0]["stdin"]


# --- opinion_fakes --------------------------------------------------------------------------------------------------
# The fake `t3` and fake `codex` CLIs the opinion tests run against.

TITLE = "sl opinion plan astra 0123456789abcdef"
CHANGES = {"verdict": "CHANGES", "findings": []}
APPROVED_FAKES = {"verdict": "APPROVED", "findings": []}


@pytest.fixture
def t3(tmp_path: Path, monkeypatch: Any) -> _t3fake.T3World:
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(name, raising=False)
    return _t3fake.install(tmp_path, monkeypatch)


@pytest.fixture
def root(tmp_path: Path, t3: _t3fake.T3World) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    t3.add_project(str(path))
    return path


def start(root: Path, *extra: str, title: str = TITLE) -> subprocess.CompletedProcess[str]:
    args = [str(_t3fake.FAKE), "thread", "start", str(root), "-", "--title", title, "--provider", "codex", "--model", "gpt-6.2-astra"]
    return subprocess.run([*args, *extra, "--json"], input="brief", capture_output=True, text=True, timeout=30)


def rows(root: Path) -> list[dict[str, Any]]:
    out = subprocess.run([str(_t3fake.FAKE), "thread", "list", "--project", str(root), "--json"], capture_output=True, text=True, timeout=30, check=True)
    return json.loads(out.stdout)


def git_fakes(root: Path, *args: str) -> str:
    base = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
    return subprocess.run([*base, *args], capture_output=True, text=True, timeout=30, check=True).stdout


def test_fake_t3_wait_prints_output(root: Path, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_OUTPUT", json.dumps(CHANGES))
    p = start(root, "--output-schema", "/t/schema.json", "--wait")
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout)
    assert out["output"] == CHANGES
    assert out["status"] == "completed"
    assert (out["threadId"], out["runId"], out["reply"]) == ("thr-1", "run-1-1", "READY")
    assert [r["status"] for r in rows(root)] == ["completed"]


def test_fake_t3_output_by_title_word(root: Path, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_OUTPUT", json.dumps(CHANGES))
    monkeypatch.setenv("FAKE_T3_OUTPUT_SOL", json.dumps(APPROVED_FAKES))
    p = start(root, "--wait", title="sl opinion review sol 0123456789abcdef")
    assert json.loads(p.stdout)["output"] == APPROVED_FAKES


def test_fake_t3_worktree_creates_branch(tmp_path: Path, root: Path, t3: _t3fake.T3World, monkeypatch: Any) -> None:
    git_fakes(root, "init", "-q")
    git_fakes(root, "commit", "-q", "--allow-empty", "-m", "one")
    sha = git_fakes(root, "rev-parse", "HEAD").strip()
    monkeypatch.setenv("T3CODE_HOME", str(tmp_path / "t3home"))
    p = start(root, "--worktree", sha, "--wait")
    assert p.returncode == 0, p.stderr
    show = subprocess.run([str(_t3fake.FAKE), "thread", "show", "thr-1", "--json"], capture_output=True, text=True, timeout=30, check=True)
    thread = json.loads(show.stdout)["thread"]
    want = tmp_path / "t3home" / "worktrees" / "repo" / "t3-fake-1"
    assert thread["worktreePath"] == str(want)
    assert want.is_dir()
    assert thread["branch"] == "t3/fake-1"
    assert "t3/fake-1" in git_fakes(root, "branch", "--list", "t3/fake-1")
    assert (rows(root)[0]["worktreePath"], rows(root)[0]["branch"]) == (str(want), "t3/fake-1")


def test_fake_t3_bad_worktree_ref_saves_no_thread(tmp_path: Path, root: Path, monkeypatch: Any) -> None:
    git_fakes(root, "init", "-q")
    monkeypatch.setenv("T3CODE_HOME", str(tmp_path / "t3home"))
    p = start(root, "--worktree", "0" * 40, "--wait")
    assert p.returncode == 1
    assert p.stderr.startswith("error: No thread was created: ")
    assert rows(root) == []


def test_fake_t3_no_worktree_is_null(root: Path) -> None:
    assert json.loads(start(root).stdout) == {"threadId": "thr-1", "runId": "run-1-1"}
    row = rows(root)[0]
    assert (row["worktreePath"], row["branch"], row["title"], row["projectId"]) == (None, None, TITLE, "proj-1")


def test_fake_t3_no_thread(root: Path, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_NO_THREAD", "1")
    p = start(root, "--wait")
    assert p.returncode == 1
    assert "No thread was created" in p.stderr
    assert rows(root) == []


def test_fake_t3_wait_fail_ends_failed(root: Path, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WAIT", "fail")
    assert start(root, "--wait").returncode == 1
    assert rows(root)[0]["status"] == "failed"


def test_fake_t3_wait_ask_exits_2(root: Path, t3: _t3fake.T3World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WAIT", "ask")
    assert start(root, "--wait").returncode == 2
    assert rows(root)[0]["status"] == "waiting"
    assert t3.state()["threads"]["thr-1"]["pendingRequestCount"] == 1


def test_fake_t3_wait_hang_leaves_thread_running(root: Path, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WAIT", "hang")
    args = [str(_t3fake.FAKE), "thread", "start", str(root), "-", "--title", TITLE, "--wait", "--json"]
    with pytest.raises(subprocess.TimeoutExpired):
        subprocess.run(args, input="brief", capture_output=True, text=True, timeout=2)
    assert rows(root)[0]["status"] == "running"


def test_fake_t3_end_status(root: Path, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_END_STATUS", "cancelled")
    assert start(root, "--wait").returncode == 0
    assert rows(root)[0]["status"] == "cancelled"


def test_fake_t3_parallel_starts_keep_both_threads(tmp_path: Path, root: Path, monkeypatch: Any) -> None:
    git_fakes(root, "init", "-q")
    git_fakes(root, "commit", "-q", "--allow-empty", "-m", "one")
    monkeypatch.setenv("T3CODE_HOME", str(tmp_path / "t3home"))
    args = [str(_t3fake.FAKE), "thread", "start", str(root), "-", "--worktree", "HEAD", "--wait", "--json", "--title"]
    procs = [subprocess.Popen([*args, member], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
             for member in ("astra", "sol")]
    time.sleep(1)  # both clients are up and wait for their brief, so the two starts overlap
    for p in procs:
        _, err = p.communicate("brief", timeout=30)
        assert p.returncode == 0, err
    assert sorted((r["threadId"], r["title"]) for r in rows(root)) == [("thr-1", "astra"), ("thr-2", "sol")]


def test_add_thread(t3: _t3fake.T3World, tmp_path: Path) -> None:
    assert t3.add_thread("/r", "lead") == "thr-1"
    assert t3.add_thread("/r", "other") == "thr-2"
    assert [(r["title"], r["projectId"]) for r in rows(Path("/r"))] == [("lead", "proj-1"), ("other", "proj-1")]


def codex(*extra: str, out: Path) -> subprocess.CompletedProcess[str]:
    args = [os.environ["SUPERLITE_CODEX_BIN"], "exec", "-m", "gpt-6.2-sol", *extra, "-o", str(out), "-"]
    return subprocess.run(args, input="brief", capture_output=True, text=True, timeout=30)


def test_fake_codex_writes_output_file(tmp_path: Path, monkeypatch: Any) -> None:
    world = _codexfake.install(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_CODEX_OUTPUT", json.dumps(CHANGES))
    monkeypatch.setenv("FAKE_CODEX_OUTPUT_SOL", json.dumps(APPROVED_FAKES))
    out = tmp_path / "out.json"
    p = codex(out=out)
    assert p.returncode == 0, p.stderr
    assert json.loads(out.read_text()) == APPROVED_FAKES
    assert world.calls() == [{"argv": ["exec", "-m", "gpt-6.2-sol", "-o", str(out), "-"], "stdin": "brief"}]


def test_fake_codex_exit(tmp_path: Path, monkeypatch: Any) -> None:
    _codexfake.install(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_CODEX_EXIT", "1")
    monkeypatch.setenv("FAKE_CODEX_STDERR", "error: not logged in")
    out = tmp_path / "out.json"
    p = codex(out=out)
    assert p.returncode == 1
    assert p.stderr.strip() == "error: not logged in"
    assert not out.exists()


def test_fake_codex_hang_logs_first(tmp_path: Path, monkeypatch: Any) -> None:
    world = _codexfake.install(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_CODEX_HANG", "1")
    with pytest.raises(subprocess.TimeoutExpired):
        subprocess.run([str(_codexfake.FAKE), "exec"], input="brief", capture_output=True, text=True, timeout=2)
    assert world.calls() == [{"argv": ["exec"], "stdin": "brief"}]


def wf_payload(sha: str, root: Path, title: str = TITLE) -> dict[str, Any]:
    return {"project": str(root), "baseRef": sha, "instance": "codex", "model": "gpt-6.2-astra",
            "options": [{"id": "reasoningEffort", "value": "high"}], "title": title, "brief": "brief", "schema": "{}",
            "caller": "", "timeout": "15 minutes"}


def wf(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(_t3fake.FAKE), "workflow", *args, "--json"], capture_output=True, text=True, timeout=30)


def wf_start(payload: dict[str, Any], key: str = "n1") -> subprocess.CompletedProcess[str]:
    return wf("start", "member-call", "--key", key, "--input", json.dumps(payload))


@pytest.fixture
def repo_sha(tmp_path: Path, root: Path, monkeypatch: Any) -> str:
    git_fakes(root, "init", "-q")
    git_fakes(root, "commit", "-q", "--allow-empty", "-m", "one")
    monkeypatch.setenv("T3CODE_HOME", str(tmp_path / "t3home"))
    return git_fakes(root, "rev-parse", "HEAD").strip()


def test_fake_same_key_same_run(root: Path, repo_sha: str) -> None:
    first, second = wf_start(wf_payload(repo_sha, root)), wf_start(wf_payload(repo_sha, root))
    want = {"run": {"runId": "wf-1", "status": "running", "result": None, "detail": None}, "steps": []}
    assert (json.loads(first.stdout), json.loads(second.stdout)) == (want, want)
    assert [r["threadId"] for r in rows(root)] == ["thr-1"]
    assert json.loads(wf_start(wf_payload(repo_sha, root), "n2").stdout)["run"]["runId"] == "wf-2"


def test_fake_run_creates_worktree(tmp_path: Path, root: Path, repo_sha: str) -> None:
    assert wf_start(wf_payload(repo_sha, root)).returncode == 0
    row = rows(root)[0]
    want = tmp_path / "t3home" / "worktrees" / "repo" / "t3-fake-1"
    assert (row["worktreePath"], row["branch"], row["title"]) == (str(want), "t3/fake-1", TITLE)
    assert git_fakes(want, "rev-parse", "HEAD").strip() == repo_sha


@pytest.mark.parametrize(("end", "run", "thread"), [("completed", "completed", "completed"), ("failed", "failed", "failed"),
                                                      ("paused", "paused", "failed"), ("hang", "running", "running")])
def test_fake_end_modes(root: Path, repo_sha: str, monkeypatch: Any, end: str, run: str, thread: str) -> None:
    monkeypatch.setenv("FAKE_T3_WF_END", end)
    wf_start(wf_payload(repo_sha, root))
    view = json.loads(wf("show", "wf-1").stdout)
    assert (view["run"]["status"], rows(root)[0]["status"], view["steps"]) == (run, thread, [{"name": "member", "status": thread, "threadId": "thr-1"}])
    assert (view["run"]["result"] is not None) == (end == "completed")


def test_fake_default_end_is_completed(root: Path, repo_sha: str) -> None:
    wf_start(wf_payload(repo_sha, root))
    assert json.loads(wf("show", "wf-1").stdout)["run"] == {
        "runId": "wf-1", "status": "completed", "detail": None,
        "result": {"value": {"verdict": "APPROVE", "findings": []}, "thread": {"threadId": "thr-1"}}}


def test_fake_wf_output_by_title_word(root: Path, repo_sha: str, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_OUTPUT", json.dumps(CHANGES))
    monkeypatch.setenv("FAKE_T3_OUTPUT_ASTRA", json.dumps(APPROVED_FAKES))
    wf_start(wf_payload(repo_sha, root))
    wf_start(wf_payload(repo_sha, root, "sl opinion plan sol 0123456789abcdef"), "n2")
    assert json.loads(wf("show", "wf-1").stdout)["run"]["result"]["value"] == APPROVED_FAKES
    assert json.loads(wf("show", "wf-2").stdout)["run"]["result"]["value"] == CHANGES


def test_fake_cancel(root: Path, repo_sha: str, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WF_END", "hang")
    wf_start(wf_payload(repo_sha, root))
    assert json.loads(wf("cancel", "wf-1").stdout)["run"]["status"] == "cancelled"
    assert rows(root)[0]["status"] == "interrupted"
    assert json.loads(wf("show", "wf-1").stdout)["run"]["status"] == "cancelled"


def test_fake_cancel_keeps_terminal_run(root: Path, repo_sha: str) -> None:
    wf_start(wf_payload(repo_sha, root))
    assert json.loads(wf("cancel", "wf-1").stdout)["run"]["status"] == "completed"
    assert rows(root)[0]["status"] == "completed"


def test_fake_no_workflow(root: Path, repo_sha: str, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WF_ERROR", "No workflow named member-call is registered.")
    p = wf_start(wf_payload(repo_sha, root))
    assert (p.returncode, p.stderr.strip()) == (1, "No workflow named member-call is registered.")
    assert rows(root) == []


def test_fake_unknown_run(root: Path) -> None:
    for sub in ("show", "cancel"):
        p = wf(sub, "nope")
        assert (p.returncode, p.stderr.strip()) == (1, "Workflow run nope was not found.")


def test_fake_unregistered_folder_pauses_without_thread(tmp_path: Path, root: Path, repo_sha: str) -> None:
    other = tmp_path / "other"
    p = wf_start({**wf_payload(repo_sha, root), "project": str(other)})
    assert p.returncode == 0
    assert json.loads(wf("show", "wf-1").stdout) == {
        "run": {"runId": "wf-1", "status": "paused", "result": None, "detail": f"No project is registered at {other}."}, "steps": []}
    assert rows(root) == []
    assert json.loads(wf("cancel", "wf-1").stdout)["run"]["status"] == "cancelled"
    assert json.loads(wf_start({**wf_payload(repo_sha, root), "project": str(other)}).stdout)["run"]["runId"] == "wf-1"


def test_fake_registered_folder_runs_there(root: Path, repo_sha: str) -> None:
    assert wf_start(wf_payload(repo_sha, root)).returncode == 0
    assert json.loads(wf("show", "wf-1").stdout)["run"]["status"] == "completed"
    assert [r["threadId"] for r in rows(root)] == ["thr-1"]


# --- opinion_member_call_1647 ---------------------------------------------------------------------------------------
# `sl opinion` runs its T3 members through `member_call` on the opinion space (#1647).

def test_via_t3_uses_member_call(tmp_path: Path, monkeypatch: Any) -> None:
    seen: dict[str, Any] = {}
    answer = {"status": "ok", "output": {"verdict": "APPROVE"}, "nonce": "ab12", "thread": "t-1", "worktree": "/x", "lines": []}

    def fake_start(space: member_call.Space, member: str, model: str, brief: str, schema: Path, root: Path, **kw: Any) -> dict[str, Any]:
        seen.update(space=space, member=member, model=model, brief=brief, stage=kw.get("stage"), run=kw.get("run"))
        return answer

    monkeypatch.setattr(member_call, "start", fake_start)
    got = opinion._via_t3("astra", "plan", tmp_path, tmp_path, "run-1", "the brief", tmp_path / "s.json")
    assert got == answer
    assert seen["space"] == member_call.Space(tmp_path / "opinions", opinion_git.OPINION_REF, "sl opinion", exclude=tmp_path)
    assert (seen["member"], seen["model"], seen["brief"], seen["stage"]) == ("astra", opinion.MEMBERS["astra"], "the brief", "plan")
    assert seen["run"] == "run-1"


def test_cleanup_uses_member_call(tmp_path: Path, monkeypatch: Any, capsys: Any) -> None:
    seen: dict[str, Any] = {}

    def fake_close(space: member_call.Space, nonce: str | None = None, **kw: Any) -> tuple[int, list[str]]:
        seen.update(space=space, nonce=nonce, wait=kw.get("wait"))
        return 3, ["opinion: astra run r-1 is running"]

    monkeypatch.setattr(member_call, "close", fake_close)
    monkeypatch.setattr(opinion.state, "resolve", lambda plan: tmp_path)
    assert opinion.main(["cleanup", "--plan", "p.md", "--wait"]) == 3
    assert capsys.readouterr().out == "opinion: astra run r-1 is running\n"
    assert seen["space"] == member_call.Space(tmp_path / "opinions", opinion_git.OPINION_REF, "sl opinion", exclude=tmp_path)
    assert (seen["nonce"], seen["wait"]) == (None, True)


# --- t3_e2big_1934 --------------------------------------------------------------------------------------------------
# An input over the OS argument limit: exec refuses `t3 workflow start --input`, so no run exists (#1934).

LINUX_ONLY = pytest.mark.skipif(sys.platform != "linux", reason="Linux caps one argv string at 128 KiB")
BIG = "x" * 150_000  # over Linux's 131,072-byte cap on one argument


def _e2big(*_a: Any, **_kw: Any) -> Any:  # noqa: ANN401 - stands in for subprocess.run
    raise OSError(errno.E2BIG, "Argument list too long", "t3")


def test_e2big_is_its_own_code_and_other_os_errors_stay_missing(monkeypatch: Any) -> None:
    monkeypatch.setattr(t3_client.subprocess, "run", _e2big)
    with pytest.raises(t3_client.T3Error) as got:
        t3_client.workflow_start("member-call", "k", {"brief": "b"})
    assert got.value.code == "e2big" and "over the OS limit" in got.value.message

    def gone(*_a: Any, **_kw: Any) -> Any:  # noqa: ANN401
        raise FileNotFoundError(errno.ENOENT, "No such file or directory", "t3")

    monkeypatch.setattr(t3_client.subprocess, "run", gone)
    with pytest.raises(t3_client.T3Error) as got:
        t3_client.workflow_start("member-call", "k", {"brief": "b"})
    assert got.value.code == "missing"


@LINUX_ONLY
def test_oversized_brief_falls_back_and_leaves_nothing_open(world: World) -> None:
    got = member_call.start(world.space, "astra", "gpt-6.2", BIG, world.schema, world.root, timeout=30.0)
    assert got["status"] == "fallback" and "over the OS limit" in got["why"], got
    assert member_call.read(world.space, got["nonce"])["state"] == "failed"
    assert world.git("for-each-ref", "refs/council/") == ""
    assert [c for c in world.t3.calls() if c[:2] == ["workflow", "start"]] == []  # exec refused: t3 never ran
    assert world.start()["status"] == "ok"  # the member is free for the next call


def test_e2big_start_falls_back_on_any_platform(world: World, monkeypatch: Any) -> None:
    real = subprocess.run

    def run(argv: list[str], **kw: Any) -> Any:  # noqa: ANN401 - only `t3 workflow start` hits the limit; git still runs
        return _e2big() if argv[1:3] == ["workflow", "start"] else real(argv, **kw)

    monkeypatch.setattr(t3_client.subprocess, "run", run)
    got = world.start()
    assert got["status"] == "fallback"
    assert member_call.read(world.space, got["nonce"])["state"] == "failed"
    assert world.git("for-each-ref", "refs/council/") == ""


def _stuck(world: World, brief: str) -> str:  # a v1 `submitted` record: the starter died before T3 answered, no run_id
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait(timeout=30)
    sd = world.space.state_dir
    rec = opinion_records.claim(sd, "astra", "", {"root": str(world.root), "project": str(world.root), "prefix": "refs/council/"}, folder=sd)
    assert rec is not None
    nonce = rec["nonce"]
    snap = opinion_git.snapshot(world.root, sd, nonce, folder=sd, prefix="refs/council/", caller="council")
    rec = opinion_records.update(sd, nonce, folder=sd, **snap)
    payload = opinion_run.payload(rec, brief, "{}", "codex", "gpt-6.2", 900, "council")
    opinion_records.update(sd, nonce, folder=sd, state="submitted", key=nonce, input=payload, opinion_pid=child.pid)
    return nonce


@LINUX_ONLY
def test_cleanup_closes_an_oversized_submitted_record(world: World) -> None:
    nonce = _stuck(world, BIG)
    rc, lines = member_call.close(world.space, nonce)
    assert (rc, lines) == (0, [])
    assert member_call.read(world.space, nonce)["state"] == "failed"
    assert world.git("for-each-ref", "refs/council/") == ""
    assert world.start()["status"] == "ok"


@pytest.mark.parametrize("code", ["missing", "timeout", "signal", "parse"])
def test_cleanup_keeps_a_submitted_record_after_an_ambiguous_start(world: World, monkeypatch: Any, code: str) -> None:
    nonce = _stuck(world, "brief")

    def unsure(workflow: str, key: str, payload: dict[str, Any]) -> dict[str, Any]:
        raise t3_client.T3Error(code, "unsure")

    monkeypatch.setattr(t3_client, "workflow_start", unsure)
    rc, lines = member_call.close(world.space, nonce)
    assert (rc, lines) == (0, [f"opinion: astra cleanup failed: {code}: unsure"])
    assert member_call.read(world.space, nonce)["state"] == "submitted"
    assert world.git("for-each-ref", "refs/council/") != ""


@LINUX_ONLY
def test_t3_opinion_with_an_oversized_brief_runs_codex_exec(w: WorldCli) -> None:
    w.t3_mode()
    real = opinion.opinion_results.brief
    w.mp.setattr(opinion.opinion_results, "brief", lambda stage, root, inputs: real(stage, root, inputs) + BIG)
    code, out, err = w.review(1)
    assert code == 0, out + err
    assert [x for x in err.splitlines() if "via codex exec" in x] == ["opinion: sol via codex exec (t3 workflow start: argument list over the OS limit (E2BIG))"]
    [call] = w.codex.calls()
    assert BIG in call["stdin"]
    assert "opinion: sol APPROVED findings=0" in out.splitlines()
    assert w.opinion_refs() == ""
    assert [r["state"] for r in w.records()] == ["failed"]
