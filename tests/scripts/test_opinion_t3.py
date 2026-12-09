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

APPROVED = {"verdict": "APPROVED", "findings": []}


class World:
    def __init__(self, t3: _t3fake.T3World, root: Path, project: str) -> None:
        self.t3, self.root, self.project, self.sd = t3, root, project, root / ".superlite"
        self.schema = self.sd / "opinions" / "schema-review.json"
        self.schema.parent.mkdir(parents=True)
        self.schema.write_text('{"type": "object"}', encoding="utf-8")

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
        return opinion_t3.ask(self.sd, rec, "brief", self.schema.read_text(encoding="utf-8"), "codex", f"gpt-6.2-{rec['member']}", timeout)

    def record(self, rec: dict[str, Any]) -> dict[str, Any]:
        got = opinion_records.load(self.sd, rec["nonce"])
        assert got is not None
        return got

    def has_ref(self, rec: dict[str, Any]) -> bool:
        return self.git("for-each-ref", rec["ref"]) != ""

    def starts(self) -> list[list[str]]:
        return [c for c in self.t3.calls() if c[:2] == ["workflow", "start"]]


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


def test_repo_folder(world: World, tmp_path: Path) -> None:
    assert opinion_t3.repo_folder(world.root) == str(world.root)
    (world.root / "sub").mkdir()
    assert opinion_t3.repo_folder(world.root / "sub") == str(world.root)
    linked = tmp_path / "linked"
    world.git("worktree", "add", "-q", "-b", "side", str(linked))
    assert opinion_t3.repo_folder(linked) == str(world.root)
    assert opinion_t3.repo_folder(tmp_path / "t3home") is None


def test_unregistered_folder_falls_back(world: World, tmp_path: Path) -> None:
    other = tmp_path / "other"
    other.mkdir()
    rec = world.claim()
    rec = opinion_records.update(world.sd, rec["nonce"], project=str(other))
    got = world.ask(rec)
    assert got == {"status": "fallback", "output": None, "why": f"No project is registered at {other}.", "thread": None,
                   "worktree": None, "lines": []}
    assert ["workflow", "cancel", "wf-1", "--json"] in world.t3.calls()
    assert world.record(rec)["state"] == "failed"
    assert not world.has_ref(rec)
    assert world.t3.state()["threads"] == {}


def test_unregistered_folder_with_failed_cancel_stays_open(world: World, tmp_path: Path, monkeypatch: Any) -> None:
    def boom(run: str) -> dict[str, Any]:
        raise t3_client.T3Error("exit", "cancel refused")

    monkeypatch.setattr(t3_client, "workflow_cancel", boom)
    rec = opinion_records.update(world.sd, world.claim()["nonce"], project=str(tmp_path / "other"))
    got = world.ask(rec)
    assert (got["status"], got["lines"]) == ("skipped", [opinion_cleanup.pending_line("sol", rec["nonce"])])
    assert world.record(rec)["state"] == "pending"
    assert world.has_ref(rec)


def test_ask_ok(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_OUTPUT", json.dumps(APPROVED))
    rec = world.claim()
    got = world.ask(rec)
    worktree = world.t3.state()["threads"]["thr-1"]["worktreePath"]
    assert worktree
    assert got == {"status": "ok", "output": APPROVED, "why": "", "thread": "thr-1", "worktree": worktree, "lines": []}
    saved = world.record(rec)
    assert (saved["state"], saved["thread"], saved["run_id"]) == ("pending", "thr-1", "wf-1")
    [call] = world.starts()
    assert call[:6] == ["workflow", "start", "member-call", "--key", rec["nonce"], "--input"]
    payload = json.loads(call[6])
    assert (payload["baseRef"], payload["title"], payload["brief"]) == (rec["sha"], f"sl opinion review sol {rec['nonce']}", "brief")
    assert world.t3.state()["threads"]["thr-1"]["messages"][0]["text"] == "brief"


def test_record_holds_key_and_input_before_start(world: World, monkeypatch: Any) -> None:
    seen: list[dict[str, Any]] = []
    real = t3_client.workflow_start

    def spy(workflow: str, key: str, payload: dict[str, Any]) -> dict[str, Any]:
        seen.append(world.record(rec))
        return real(workflow, key, payload)

    monkeypatch.setattr(t3_client, "workflow_start", spy)
    rec = world.claim()
    world.ask(rec)
    [before] = seen
    assert (before["state"], before["key"], "run_id" in before) == ("submitted", rec["nonce"], False)
    assert "client_pid" not in before
    assert before["input"] == json.loads(world.starts()[0][6])
    assert sorted(before["input"]) == sorted(["project", "baseRef", "instance", "model", "options", "title", "brief", "schema", "caller", "timeout"])


def test_ask_polls_until_terminal(world: World, monkeypatch: Any) -> None:
    monkeypatch.setattr(opinion_t3, "POLL_S", 0.05)
    shows = {"n": 0}
    real = t3_client.workflow_show

    def slow(run: str) -> dict[str, Any]:
        shows["n"] += 1
        got = real(run)
        if shows["n"] < 3:
            got["run"]["status"] = "running"
            got["run"]["result"] = None
        return got

    monkeypatch.setattr(t3_client, "workflow_show", slow)
    got = world.ask(world.claim())
    assert (got["status"], got["thread"], shows["n"]) == ("ok", "thr-1", 3)


def test_ask_never_reopens_a_record_closed_meanwhile(world: World, monkeypatch: Any) -> None:
    rec = world.claim()
    real = t3_client.workflow_start

    def close_then_start(workflow: str, key: str, payload: dict[str, Any]) -> dict[str, Any]:
        opinion_records.update(world.sd, rec["nonce"], state="done")
        return real(workflow, key, payload)

    monkeypatch.setattr(t3_client, "workflow_start", close_then_start)
    world.ask(rec)
    assert world.record(rec)["state"] == "done"


def test_fallback_on_refused_start(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WF_ERROR", "No workflow named member-call is registered.")
    rec = world.claim()
    assert world.has_ref(rec)
    got = world.ask(rec)
    assert got == {"status": "fallback", "output": None, "why": "No workflow named member-call is registered.", "thread": None,
                   "worktree": None, "lines": []}
    assert world.record(rec)["state"] == "failed"
    assert not world.has_ref(rec)


@pytest.mark.parametrize("code", ["missing", "timeout", "parse", "signal"])
def test_ambiguous_start_is_repeated_once(world: World, monkeypatch: Any, code: str) -> None:
    real = t3_client.workflow_start
    seen: list[tuple[str, dict[str, Any]]] = []

    def flaky(workflow: str, key: str, payload: dict[str, Any]) -> dict[str, Any]:
        seen.append((key, payload))
        answer = real(workflow, key, payload)  # the start reaches T3 every time
        if len(seen) == 1:
            raise t3_client.T3Error(code, "no answer")  # but its reply is lost the first time
        return answer

    monkeypatch.setattr(t3_client, "workflow_start", flaky)
    rec = world.claim()
    got = world.ask(rec)
    assert (got["status"], got["thread"]) == ("ok", "thr-1")
    assert len(seen) == 2 and seen[0] == seen[1] and seen[0][0] == rec["nonce"]
    assert world.record(rec)["run_id"] == "wf-1"
    assert len(world.t3.state()["threads"]) == 1  # the repeat returned the first run, no second one


@pytest.mark.parametrize("code", ["missing", "timeout", "signal", "parse"])
def test_second_ambiguous_start_keeps_submitted(world: World, monkeypatch: Any, code: str) -> None:
    calls = {"n": 0}

    def silent(workflow: str, key: str, payload: dict[str, Any]) -> dict[str, Any]:
        calls["n"] += 1
        raise t3_client.T3Error(code, "t3 workflow start timed out")

    monkeypatch.setattr(t3_client, "workflow_start", silent)
    rec = world.claim()
    got = world.ask(rec)
    pending = [] if code == "missing" else [f"t3-stop: pending {rec['member']} nonce {rec['nonce']}"]  # a run may exist: the lead runs cleanup --wait
    assert (got["status"], got["why"], got["lines"], calls["n"]) == ("skipped", "t3 workflow start timed out", pending, 2)
    assert world.record(rec)["state"] == "submitted"
    assert world.has_ref(rec)


def test_start_exit_137_is_ambiguous(world: World, monkeypatch: Any) -> None:
    real_run = t3_client.subprocess.run
    calls = {"n": 0}

    def run(cmd: Any, *a: Any, **k: Any) -> Any:
        if list(cmd[1:3]) == ["workflow", "start"]:
            calls["n"] += 1
            return subprocess.CompletedProcess(cmd, 137, "", "")
        return real_run(cmd, *a, **k)

    monkeypatch.setattr(t3_client.subprocess, "run", run)
    rec = world.claim()
    got = world.ask(rec)
    assert got["status"] == "skipped" and calls["n"] == 2
    assert got["lines"] == [f"t3-stop: pending {rec['member']} nonce {rec['nonce']}"]
    assert world.record(rec)["state"] == "submitted"
    assert world.has_ref(rec)


def test_refused_start_is_not_repeated(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WF_ERROR", "No workflow named member-call is registered.")
    world.ask(world.claim())
    assert len(world.starts()) == 1


def test_deadline_counts_from_before_the_start(world: World, monkeypatch: Any) -> None:
    real = t3_client.workflow_start
    shows: list[str] = []

    def slow(workflow: str, key: str, payload: dict[str, Any]) -> dict[str, Any]:
        time.sleep(1.2)
        return real(workflow, key, payload)

    monkeypatch.setattr(t3_client, "workflow_start", slow)
    monkeypatch.setattr(t3_client, "workflow_show", lambda run: shows.append(run) or {})
    rec = world.claim()
    got = world.ask(rec, timeout=1)
    assert (got["status"], got["why"]) == ("skipped", "timed out after 1 s")
    assert shows == []
    assert ["workflow", "cancel", "wf-1", "--json"] in world.t3.calls()


def test_show_started_before_the_deadline_still_counts(world: World, monkeypatch: Any) -> None:
    real = t3_client.workflow_show

    def late(run: str) -> dict[str, Any]:
        time.sleep(1.2)
        return real(run)

    monkeypatch.setattr(t3_client, "workflow_show", late)
    got = world.ask(world.claim(), timeout=1)
    assert (got["status"], got["thread"]) == ("ok", "thr-1")


def test_unreachable_start_keeps_submitted(world: World, monkeypatch: Any, tmp_path: Path) -> None:
    monkeypatch.setenv("SUPERLITE_T3_BIN", str(tmp_path / "missing-t3"))
    rec = world.claim()
    got = world.ask(rec)
    assert (got["status"], got["lines"], got["thread"]) == ("skipped", [], None)
    assert world.record(rec)["state"] == "submitted"
    assert world.has_ref(rec)


def test_timeout_cancels_run(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WF_END", "hang")
    monkeypatch.setattr(opinion_t3, "POLL_S", 0.1)
    rec = world.claim()
    got = world.ask(rec, timeout=1)
    assert (got["status"], got["why"], got["lines"]) == ("skipped", "timed out after 1 s", [])
    assert ["workflow", "cancel", "wf-1", "--json"] in world.t3.calls()
    assert world.record(rec)["state"] == "pending"
    assert world.has_ref(rec)


def test_cancel_failure_prints_stop_line(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WF_END", "hang")
    monkeypatch.setattr(opinion_t3, "POLL_S", 0.1)

    def boom(run: str) -> dict[str, Any]:
        raise t3_client.T3Error("exit", "cancel refused")

    monkeypatch.setattr(t3_client, "workflow_cancel", boom)
    rec = world.claim()
    got = world.ask(rec, timeout=1)
    assert (got["status"], got["thread"], got["lines"]) == ("skipped", "thr-1", [opinion_cleanup.stop_line("thr-1")])
    assert world.record(rec)["state"] in opinion_records.OPEN


def test_cancel_failure_without_thread_prints_pending_line(world: World, monkeypatch: Any) -> None:
    monkeypatch.setattr(opinion_t3, "POLL_S", 0.1)
    monkeypatch.setattr(t3_client, "workflow_show", lambda run: {"run": {"runId": run, "status": "running", "result": None, "detail": None}, "steps": []})

    def boom(run: str) -> dict[str, Any]:
        raise t3_client.T3Error("exit", "cancel refused")

    monkeypatch.setattr(t3_client, "workflow_cancel", boom)
    rec = world.claim()
    got = world.ask(rec, timeout=1)
    assert (got["status"], got["thread"], got["lines"]) == ("skipped", None, [opinion_cleanup.pending_line("sol", rec["nonce"])])


def test_paused_run_cancelled_and_skipped(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WF_END", "paused")
    rec = world.claim()
    got = world.ask(rec)
    assert (got["status"], got["why"], got["thread"], got["lines"]) == ("skipped", "run paused: member failed", "thr-1", [])
    assert ["workflow", "cancel", "wf-1", "--json"] in world.t3.calls()
    assert world.record(rec)["state"] == "pending"


def test_failed_run_skipped(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WF_END", "failed")
    rec = world.claim()
    got = world.ask(rec)
    assert (got["status"], got["why"], got["thread"], got["lines"]) == ("skipped", "run failed: member failed", "thr-1", [])
    saved = world.record(rec)
    assert (saved["state"], saved["thread"]) == ("pending", "thr-1")
    assert world.has_ref(rec)
    assert not any(c[:2] == ["workflow", "cancel"] for c in world.t3.calls())


def test_cancelled_run_skipped(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WF_END", "hang")
    monkeypatch.setattr(opinion_t3, "POLL_S", 0.05)
    real = t3_client.workflow_show

    def cancelled(run: str) -> dict[str, Any]:
        t3_client.workflow_cancel(run)
        return real(run)

    monkeypatch.setattr(t3_client, "workflow_show", cancelled)
    got = world.ask(world.claim())
    assert (got["status"], got["why"]) == ("skipped", "run cancelled")


def test_closed_record_not_started(world: World) -> None:
    rec = world.claim()
    opinion_records.update(world.sd, rec["nonce"], state="failed")
    got = world.ask(rec)
    assert (got["status"], got["why"]) == ("skipped", "record closed before launch")
    assert world.starts() == []


def test_two_members_in_parallel(world: World) -> None:
    recs = [world.claim("astra"), world.claim("sol")]
    got: dict[str, dict[str, Any]] = {}
    threads = [threading.Thread(target=lambda r=r: got.__setitem__(r["member"], world.ask(r))) for r in recs]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert {m: g["status"] for m, g in got.items()} == {"astra": "ok", "sol": "ok"}
    assert len({g["thread"] for g in got.values()}) == 2
    assert len({world.record(r)["run_id"] for r in recs}) == 2


def test_show_error_while_polling_is_retried(world: World, monkeypatch: Any) -> None:
    monkeypatch.setattr(opinion_t3, "POLL_S", 0.05)
    real = t3_client.workflow_show
    shows = {"n": 0}

    def flaky(run: str) -> dict[str, Any]:
        shows["n"] += 1
        if shows["n"] < 3:
            raise t3_client.T3Error("timeout", "t3 workflow show timed out")
        return real(run)

    monkeypatch.setattr(t3_client, "workflow_show", flaky)
    got = world.ask(world.claim())
    assert (got["status"], got["thread"], shows["n"]) == ("ok", "thr-1", 3)


def test_show_always_failing_times_out_and_cancels(world: World, monkeypatch: Any) -> None:
    monkeypatch.setattr(opinion_t3, "POLL_S", 0.1)

    def boom(run: str) -> dict[str, Any]:
        raise t3_client.T3Error("exit", "show refused")

    monkeypatch.setattr(t3_client, "workflow_show", boom)
    rec = world.claim()
    got = world.ask(rec, timeout=1)
    assert (got["status"], got["why"], got["lines"]) == ("skipped", "timed out after 1 s", [])
    assert ["workflow", "cancel", "wf-1", "--json"] in world.t3.calls()
