"""`opinion_t3`: one member through a T3 Codex thread."""
import json
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

import _t3fake

SCRIPTS = Path(__file__).parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import opinion_cleanup
import opinion_records
import opinion_t3
import t3_client
import t3_registry

APPROVED = {"verdict": "APPROVED", "findings": []}


class World:
    def __init__(self, t3: _t3fake.T3World, root: Path, project: str) -> None:
        self.t3, self.root, self.project, self.sd = t3, root, project, root / ".superlite"
        self.schema = self.sd / "opinions" / "schema-review.json"

    def git(self, *args: str) -> str:
        base = ["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
        return subprocess.run([*base, *args], capture_output=True, text=True, timeout=30, check=True).stdout.strip()

    def claim(self, member: str = "sol") -> dict[str, Any]:
        rec = opinion_records.claim(self.sd, member, "review", {"root": str(self.root), "project": self.project,
                                                                "sha": self.git("rev-parse", "HEAD")})
        assert rec is not None
        ref = f"refs/superlite/opinion/{rec['nonce']}"
        self.git("update-ref", ref, rec["sha"])
        return opinion_records.update(self.sd, rec["nonce"], ref=ref)

    def ask(self, rec: dict[str, Any], timeout: float = 30.0) -> dict[str, Any]:
        return opinion_t3.ask(self.sd, rec, "brief", self.schema, "codex", f"gpt-6.2-{rec['member']}", timeout)

    def record(self, rec: dict[str, Any]) -> dict[str, Any]:
        got = opinion_records.load(self.sd, rec["nonce"])
        assert got is not None
        return got

    def has_ref(self, rec: dict[str, Any]) -> bool:
        return self.git("for-each-ref", rec["ref"]) != ""

    def starts(self) -> list[list[str]]:
        return [c for c in self.t3.calls() if c[:2] == ["thread", "start"]]


@pytest.fixture
def world(tmp_path: Path, monkeypatch: Any) -> World:
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "T3CODE_THREAD_ID", "SUPERLITE_T3_SETTINGS"):
        monkeypatch.delenv(name, raising=False)
    t3 = _t3fake.install(tmp_path, monkeypatch)
    monkeypatch.setenv("T3CODE_HOME", str(tmp_path / "t3home"))
    root = tmp_path / "r"
    root.mkdir()
    w = World(t3, root, t3.add_project(str(root)))
    w.git("init", "-q")
    w.git("commit", "-q", "--allow-empty", "-m", "one")
    return w


def until(check: Any) -> None:
    deadline = time.monotonic() + 20
    while not check():
        assert time.monotonic() < deadline, "condition never became true"
        time.sleep(0.05)


def test_start_argv_exact() -> None:
    got = opinion_t3.start_argv("p1", "sl opinion review sol 0123456789abcdef", "codex", "gpt-6.2-sol", "a" * 40,
                                Path("/r/.superlite/opinions/schema-review.json"))
    assert got == [t3_client.binary(), "thread", "start", "p1", "-", "--title", "sl opinion review sol 0123456789abcdef",
                   "--provider", "codex", "--model", "gpt-6.2-sol", "--option", "reasoningEffort=high", "--worktree", "a" * 40,
                   "--output-schema", "/r/.superlite/opinions/schema-review.json", "--wait", "--json"]


def test_codex_instance(tmp_path: Path, monkeypatch: Any) -> None:
    f = tmp_path / "settings.json"
    rows = {"claude": {"driver": "claudeAgent"}, "codex": {"driver": "codex", "enabled": True}}
    f.write_text(json.dumps({"providerInstances": rows}))
    assert opinion_t3.codex_instance(f) == "codex"
    monkeypatch.setenv("SUPERLITE_T3_SETTINGS", str(f))
    assert opinion_t3.codex_instance() == "codex"
    f.write_text(json.dumps({"providerInstances": {"codex": {"driver": "codex", "enabled": False}}}))
    assert opinion_t3.codex_instance(f) is None
    assert opinion_t3.codex_instance(tmp_path / "none.json") is None
    f.write_text("[]")
    assert opinion_t3.codex_instance(f) is None


def test_calling_project(world: World, monkeypatch: Any) -> None:
    assert opinion_t3.calling_project() is None
    monkeypatch.setenv("T3CODE_THREAD_ID", world.t3.add_thread(str(world.root), "lead"))
    assert opinion_t3.calling_project() == world.project
    monkeypatch.setenv("T3CODE_THREAD_ID", "thr-99")
    assert opinion_t3.calling_project() is None


def test_fleet_owned(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    t3_registry.write(t3_registry.new_nonce(), {}, [], {"project": "p1"})
    assert opinion_t3.fleet_owned("p1") is True
    assert opinion_t3.fleet_owned("p2") is False


def test_ask_ok(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_OUTPUT", json.dumps(APPROVED))
    rec = world.claim()
    got = world.ask(rec)
    worktree = world.t3.state()["threads"]["thr-1"]["worktreePath"]
    assert worktree
    assert got == {"status": "ok", "output": APPROVED, "why": "", "thread": "thr-1", "worktree": worktree, "lines": []}
    saved = world.record(rec)
    assert (saved["state"], saved["thread"]) == ("pending", "thr-1")
    assert isinstance(saved["client_pid"], int)
    [call] = world.starts()
    sha = call[call.index("--worktree") + 1]
    assert re.fullmatch(r"[0-9a-f]{40}", sha) and sha == rec["sha"]
    assert call[call.index("--title") + 1] == f"sl opinion review sol {rec['nonce']}"
    assert world.t3.state()["threads"]["thr-1"]["messages"][0]["text"] == "brief"


def test_ask_records_the_thread_while_the_client_waits(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WAIT_DELAY", "3")
    monkeypatch.setattr(opinion_t3, "POLL_S", 0.1)
    rec = world.claim()
    got: list[dict[str, Any]] = []
    t = threading.Thread(target=lambda: got.append(world.ask(rec)))
    t.start()
    try:
        until(lambda: world.record(rec)["state"] == "pending")
        assert world.record(rec)["thread"] == "thr-1"
        assert t.is_alive()
    finally:
        t.join(30)
    assert got[0]["status"] == "ok"


def test_ask_never_reopens_a_record_closed_meanwhile(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WAIT_DELAY", "2")
    monkeypatch.setattr(opinion_t3, "POLL_S", 60.0)
    rec = world.claim()
    t = threading.Thread(target=lambda: world.ask(rec))
    t.start()
    try:
        until(lambda: world.record(rec)["state"] == "submitted")
        opinion_records.update(world.sd, rec["nonce"], state="done")
    finally:
        t.join(30)
    assert world.record(rec)["state"] == "done"


def test_ask_id_found_by_title_after_client_died(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WAIT", "hang")
    kept: list[object] = []  # a dropped Popen reaps its dead child by itself and would hide a missing wait()

    class Kept(subprocess.Popen):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            kept.append(self)

    rec = world.claim()
    monkeypatch.setattr(subprocess, "Popen", Kept)
    got = world.ask(rec, timeout=1)
    assert got == {"status": "skipped", "output": None, "why": "timed out after 1 s", "thread": "thr-1", "worktree": None,
                   "lines": [opinion_cleanup.stop_line("thr-1")]}
    saved = world.record(rec)
    assert (saved["state"], saved["thread"]) == ("pending", "thr-1")
    assert not opinion_records.pid_alive(saved["client_pid"])  # reaped: a zombie would keep the record open


def test_ask_unknown_id_prints_nonce_line(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WAIT", "hang")
    monkeypatch.setattr(opinion_cleanup, "find_thread", lambda project, nonce: None)
    rec = world.claim()
    got = world.ask(rec, timeout=1)
    assert (got["status"], got["thread"], got["lines"]) == ("skipped", None, [opinion_cleanup.pending_line("sol", rec["nonce"])])
    assert world.record(rec)["state"] in opinion_records.OPEN


def test_ask_client_done_during_a_slow_last_poll_is_no_timeout(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WAIT_DELAY", "1")
    monkeypatch.setattr(opinion_t3, "POLL_S", 0.1)

    def slow(project: str, nonce: str) -> None:  # one thread list that outlasts the deadline
        time.sleep(6)

    monkeypatch.setattr(opinion_cleanup, "find_thread", slow)
    got = world.ask(world.claim(), timeout=4)
    assert (got["status"], got["thread"], got["lines"]) == ("ok", "thr-1", [])


def test_ask_no_thread_created_falls_back(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_NO_THREAD", "1")
    rec = world.claim()
    assert world.has_ref(rec)
    got = world.ask(rec)
    assert got == {"status": "fallback", "output": None, "why": "No thread was created", "thread": None, "worktree": None, "lines": []}
    assert world.record(rec)["state"] == "failed"
    assert not world.has_ref(rec)


def test_ask_other_start_error_without_thread_skips(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_FAIL", "thread start")
    rec = world.claim()
    got = world.ask(rec)
    assert (got["status"], got["why"]) == ("skipped", "error: fake t3 failure: thread start")
    assert world.record(rec)["state"] == "failed"
    assert not world.has_ref(rec)


def test_ask_keeps_the_record_open_when_the_list_fails(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_NO_THREAD", "1")
    monkeypatch.setenv("FAKE_T3_FAIL", "thread list")
    rec = world.claim()
    got = world.ask(rec)
    assert (got["status"], got["lines"]) == ("skipped", [opinion_cleanup.pending_line("sol", rec["nonce"])])
    assert world.record(rec)["state"] == "submitted"
    assert world.has_ref(rec)


def test_ask_failed_run_keeps_record_pending(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WAIT", "fail")
    rec = world.claim()
    got = world.ask(rec)
    assert (got["status"], got["thread"], got["lines"]) == ("skipped", "thr-1", [])
    assert got["why"].startswith("run failed")
    saved = world.record(rec)
    assert (saved["state"], saved["thread"]) == ("pending", "thr-1")
    assert world.has_ref(rec)


def test_ask_waiting_prints_interrupt_line(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WAIT", "ask")
    rec = world.claim()
    got = world.ask(rec)
    assert (got["status"], got["why"], got["lines"]) == ("skipped", "thread waits for an answer", [opinion_cleanup.stop_line("thr-1")])
    assert world.record(rec)["state"] == "pending"


def test_ask_closed_record_never_calls_t3(world: World) -> None:
    rec = world.claim()
    opinion_records.update(world.sd, rec["nonce"], state="failed")
    got = world.ask(rec)
    assert (got["status"], got["why"]) == ("skipped", "record closed before launch")
    assert world.starts() == []


def test_two_members_in_parallel(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WAIT_DELAY", "3")
    recs = [world.claim("astra"), world.claim("sol")]
    got: dict[str, dict[str, Any]] = {}
    threads = [threading.Thread(target=lambda r=r: got.__setitem__(r["member"], world.ask(r))) for r in recs]
    for t in threads:
        t.start()
    until(lambda: len(world.t3.state()["threads"]) == 2)
    assert all(t.is_alive() for t in threads)
    for t in threads:
        t.join(30)
    assert {m: g["status"] for m, g in got.items()} == {"astra": "ok", "sol": "ok"}
    assert len({g["thread"] for g in got.values()}) == 2
