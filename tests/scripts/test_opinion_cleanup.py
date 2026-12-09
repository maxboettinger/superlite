"""opinion_cleanup: open opinion records, the thread lookup and the cleanup of T3 checkouts."""
import os
import subprocess
import sys
from pathlib import Path

import _t3fake
import pytest
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import opinion_cleanup  # noqa: E402
import opinion_git  # noqa: E402
import opinion_records  # noqa: E402
import opinion_run  # noqa: E402
import t3_client  # noqa: E402

SETTLE = "t3-settle: call t3_thread_organize action=settle threadId=thr-1"
SETTLE2 = SETTLE.replace("thr-1", "thr-2")
GIT_VARS = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")


def git(cwd, *args):
    env = {k: v for k, v in os.environ.items() if k not in GIT_VARS}
    ident = ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    return subprocess.run(["git", *ident, *args], cwd=cwd, capture_output=True, text=True, check=True, env=env, timeout=30).stdout.strip()


def dead_pid():
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait(timeout=30)
    return child.pid


class Run:
    def __init__(self, tmp_path, monkeypatch):
        for name in GIT_VARS:
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
        monkeypatch.setenv("T3CODE_HOME", str(tmp_path / "t3home"))
        self.world = _t3fake.install(tmp_path, monkeypatch)
        self.monkeypatch = monkeypatch
        self.root = tmp_path / "repo"
        self.root.mkdir()
        git(self.root, "init", "-q")
        (self.root / "a.txt").write_text("one\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "init")
        self.sd = self.root / ".superlite"
        self.project = self.world.add_project(str(self.root))

    def record(self, member="sol", stage="review", **fields):
        rec = opinion_records.claim(self.sd, member, stage, {"root": str(self.root), "project": self.project, "run": "", "checkpoints": {}})
        snap = opinion_git.snapshot(self.root, self.sd, rec["nonce"])
        return opinion_records.update(self.sd, rec["nonce"], **snap, **fields)

    def start(self, rec, wait=True):
        title = f"sl opinion {rec['stage']} {rec['member']} {rec['nonce']}"
        argv = [str(_t3fake.FAKE), "thread", "start", self.project, "-", "--title", title, "--worktree", rec["sha"]]
        if not wait:
            self.monkeypatch.setenv("FAKE_T3_START_STATUS", "running")
        subprocess.run([*argv, *(["--wait"] if wait else [])], input="brief", capture_output=True, text=True, timeout=30)
        return list(self.world.state()["threads"].values())[-1]

    def pending(self, wait=True, member="sol", stage="review"):
        rec = self.record(member, stage)
        t = self.start(rec, wait)
        return opinion_records.update(self.sd, rec["nonce"], state="pending", thread=t["threadId"]), t

    def state(self, rec):
        return opinion_records.load(self.sd, rec["nonce"])["state"]

    def has_ref(self, rec):
        return git(self.root, "for-each-ref", rec["ref"]) != ""


@pytest.fixture
def run(tmp_path, monkeypatch):
    return Run(tmp_path, monkeypatch)


def test_terminal_statuses():
    assert opinion_cleanup.TERMINAL == {"completed", "failed", "cancelled", "interrupted", "rolled_back"}


def test_lines_and_find_thread(run):
    assert opinion_cleanup.stop_line("thr-2") == "t3-stop: call t3_thread_interrupt threadId=thr-2 stop=true"
    assert opinion_cleanup.pending_line("sol", "0123456789abcdef") == "t3-stop: pending sol nonce 0123456789abcdef"
    rec = run.record()
    t = run.start(rec, wait=False)
    row = opinion_cleanup.find_thread(run.project, rec["nonce"])
    assert (row["threadId"], row["status"], row["branch"]) == (t["threadId"], "running", "t3/fake-1")
    assert opinion_cleanup.find_thread(run.project, "0123456789abcdef") is None


def test_completed_thread_cleaned(run):
    rec, t = run.pending()
    assert Path(t["worktreePath"]).is_dir() and run.has_ref(rec)
    assert opinion_cleanup.cleanup(run.sd) == (0, [SETTLE])
    assert not Path(t["worktreePath"]).exists()
    assert git(run.root, "branch", "--list", "t3/fake-1") == ""
    assert not run.has_ref(rec)
    assert run.state(rec) == "done"


@pytest.mark.parametrize("status", ["failed", "cancelled", "rolled_back"])
def test_failed_cancelled_rolled_back_threads_cleaned(run, status):
    run.monkeypatch.setenv("FAKE_T3_WAIT" if status == "failed" else "FAKE_T3_END_STATUS", "fail" if status == "failed" else status)
    rec, t = run.pending()
    assert run.world.state()["threads"][t["threadId"]]["status"] == status
    assert opinion_cleanup.cleanup(run.sd) == (0, [SETTLE])
    assert run.state(rec) == "done"


def test_queued_thread_keeps_record(run):
    rec, t = run.pending()
    run.world.set_thread(t["threadId"], status="queued")
    assert opinion_cleanup.cleanup(run.sd) == (0, ["opinion: sol thread thr-1 is queued"])
    assert opinion_cleanup.clean_one(run.sd, rec) == (False, ["opinion: sol thread thr-1 is queued"])
    assert run.state(rec) == "pending" and run.has_ref(rec) and Path(t["worktreePath"]).is_dir()


def test_dead_starting_record_closed(run):
    rec = run.record(opinion_pid=dead_pid())
    assert opinion_cleanup.cleanup(run.sd) == (0, [])
    assert run.state(rec) == "failed" and not run.has_ref(rec)


def test_live_starting_record_kept(run):
    rec = run.record()
    assert opinion_cleanup.clean_one(run.sd, rec) == (False, [])
    assert run.state(rec) == "starting" and run.has_ref(rec)


def test_launcher_winning_the_race_is_not_overwritten(run):
    rec = run.record(opinion_pid=dead_pid())

    def launcher_runs_first(pid):
        opinion_records.update(run.sd, rec["nonce"], state="submitted", client_pid=os.getpid())
        return False

    run.monkeypatch.setattr(opinion_records, "pid_alive", launcher_runs_first)
    assert opinion_cleanup.clean_one(run.sd, rec) == (False, [])
    assert run.state(rec) == "submitted" and run.has_ref(rec)


def test_submitted_kept_while_client_lives(run):
    rec = run.record(state="submitted", client_pid=os.getpid())
    assert opinion_cleanup.cleanup(run.sd) == (0, [])
    assert opinion_records.load(run.sd, rec["nonce"]) == rec and run.has_ref(rec)


def test_submitted_closed_when_client_dead_and_no_thread(run):
    rec = run.record(state="submitted", client_pid=dead_pid())
    assert opinion_cleanup.cleanup(run.sd) == (0, [])
    assert run.state(rec) == "failed" and not run.has_ref(rec)


def test_submitted_listed_thread_turns_pending(run):
    rec = run.record(state="submitted", client_pid=dead_pid())
    t = run.start(rec, wait=False)
    code, lines = opinion_cleanup.cleanup(run.sd)
    assert code == 0 and opinion_cleanup.stop_line(t["threadId"]) in lines
    got = opinion_records.load(run.sd, rec["nonce"])
    assert (got["state"], got["thread"]) == ("pending", t["threadId"])


def test_wait_exits_3_while_running(run):
    rec, t = run.pending(wait=False)
    code, lines = opinion_cleanup.cleanup(run.sd, wait=True, limit_s=1)
    assert code == 3
    assert lines == ["opinion: sol thread thr-1 is running", "still running: sol thr-1"]
    assert run.state(rec) == "pending"


def test_wait_names_the_nonce_without_a_thread(run):
    rec = run.record(state="submitted", client_pid=os.getpid())
    assert opinion_cleanup.cleanup(run.sd, wait=True, limit_s=0) == (3, [f"still running: sol {rec['nonce']}"])


def test_thread_less_pending_record_closes_once_stale(run):
    """The client hung and was killed, `run` moved the record to pending, and T3 never lists a thread."""
    rec = run.record(state="pending", client_pid=dead_pid())
    assert opinion_cleanup.cleanup(run.sd) == (0, [opinion_cleanup.pending_line("sol", rec["nonce"])])
    assert run.state(rec) == "pending" and run.has_ref(rec)  # T3 may still list it
    opinion_records.update(run.sd, rec["nonce"], created=rec["created"] - 3600, client_pid=os.getpid())
    opinion_cleanup.cleanup(run.sd)
    assert run.state(rec) == "pending"  # the client still runs
    opinion_records.update(run.sd, rec["nonce"], client_pid=dead_pid())
    assert opinion_cleanup.cleanup(run.sd, wait=True, limit_s=0) == (0, [])
    assert run.state(rec) == "failed" and not run.has_ref(rec)


def test_only_limits_to_given_nonces(run):
    a = run.record("sol", state="submitted", client_pid=dead_pid())
    b = run.record("astra", state="submitted", client_pid=dead_pid())
    assert opinion_cleanup.cleanup(run.sd, only={a["nonce"]}) == (0, [])
    assert (run.state(a), run.state(b)) == ("failed", "submitted")
    assert run.has_ref(b)


def test_guard_only_for_review_stage(run):
    line = "opinion: sol changed the checkout: a.txt"
    calls = []
    run.monkeypatch.setattr(opinion_git, "guard", lambda root, sd, rec: calls.append(rec["stage"]) or [line])
    run.pending()
    assert opinion_cleanup.cleanup(run.sd) == (0, [line, SETTLE])
    run.pending(stage="plan", member="astra")
    assert opinion_cleanup.cleanup(run.sd) == (0, [SETTLE2])
    assert calls == ["review"]


def test_worktree_outside_t3_worktrees_kept(run, tmp_path):
    rec, t = run.pending()
    outside = tmp_path / "outside"
    outside.mkdir()
    run.world.set_thread(t["threadId"], worktreePath=str(outside), branch=None)
    code, lines = opinion_cleanup.cleanup(run.sd)
    assert code == 0 and outside.is_dir()
    assert len(lines) == 2 and lines[0].startswith(f"opinion: kept worktree {outside} ")
    assert run.state(rec) == "done"


@pytest.mark.parametrize("step", ["worktree", "ref"])
def test_failed_removal_keeps_record_for_a_second_cleanup(run, step):
    calls = []
    run.monkeypatch.setattr(opinion_git, "guard", lambda root, sd, rec: calls.append(rec["nonce"]) or [])
    rec, t = run.pending()
    real = opinion_git.delete_ref
    if step == "worktree":
        git(run.root, "worktree", "lock", t["worktreePath"])  # `worktree remove --force` refuses a locked one
    else:
        def boom(*_a):
            raise opinion_git.SnapshotError("ref is locked")
        run.monkeypatch.setattr(opinion_git, "delete_ref", boom)
    code, lines = opinion_cleanup.cleanup(run.sd)
    needle = "could not remove worktree" if step == "worktree" else "snapshot ref kept: ref is locked"
    assert code == 0 and any(needle in x for x in lines), lines
    assert run.state(rec) == "pending"
    if step == "worktree":
        git(run.root, "worktree", "unlock", t["worktreePath"])
    else:
        run.monkeypatch.setattr(opinion_git, "delete_ref", real)
    assert opinion_cleanup.cleanup(run.sd) == (0, [SETTLE])
    assert run.state(rec) == "done" and not run.has_ref(rec) and not Path(t["worktreePath"]).exists()
    assert git(run.root, "branch", "--list", "t3/*") == ""
    assert calls == [rec["nonce"]]  # the retry does not judge a checkout the lead may have edited since


def test_list_failure_keeps_record(run):
    rec = run.record(state="submitted", client_pid=dead_pid())
    run.monkeypatch.setenv("FAKE_T3_FAIL", "thread list")
    code, lines = opinion_cleanup.cleanup(run.sd)
    assert code == 0 and len(lines) == 1 and "fake t3 failure: thread list" in lines[0]
    assert opinion_records.load(run.sd, rec["nonce"]) == rec and run.has_ref(rec)


def test_records_move_is_compare_and_set(run):
    rec = run.record()
    assert opinion_records.move(run.sd, rec["nonce"], "submitted", state="failed") is False
    assert run.state(rec) == "starting"
    assert opinion_records.move(run.sd, rec["nonce"], "starting", state="pending", thread="thr-9") is True
    got = opinion_records.load(run.sd, rec["nonce"])
    assert (got["state"], got["thread"], got["sha"]) == ("pending", "thr-9", rec["sha"])
    assert opinion_records.move(run.sd, "0123456789abcdef", "starting", state="failed") is False


def run_record(run, end="completed", state="pending", member="sol", stage="review", **fields):
    """A run record: the stored key and input, the run started through the fake, then `state` with its run id (none for `submitted`)."""
    run.monkeypatch.setenv("FAKE_T3_WF_END", end)
    rec = run.record(member, stage)
    payload = opinion_run.payload(rec, "brief", "{}", "codex", "gpt-6.2-sol", 900)
    rec = opinion_records.update(run.sd, rec["nonce"], key=rec["nonce"], input=payload)
    run_id = opinion_run.start(rec)
    extra = {"run_id": run_id} if state != "submitted" else {}
    return opinion_records.update(run.sd, rec["nonce"], state=state, **extra, **fields)


def cancels(run):
    return [c for c in run.world.calls() if c[:2] == ["workflow", "cancel"]]


def shown(run, status, steps=()):
    show = {"run": {"runId": "wf-1", "status": status, "result": None, "detail": None}, "steps": list(steps)}
    run.monkeypatch.setattr(t3_client, "workflow_show", lambda _run: show)


def test_completed_run_record_cleaned(run):
    rec = run_record(run)
    thread = run.world.state()["threads"]["thr-1"]
    assert Path(thread["worktreePath"]).is_dir() and run.has_ref(rec)
    assert opinion_cleanup.clean_one(run.sd, rec) == (True, [SETTLE])
    assert not Path(thread["worktreePath"]).exists()
    assert git(run.root, "branch", "--list", "t3/*") == ""
    assert not run.has_ref(rec)
    assert run.state(rec) == "done"


def test_submitted_run_record_without_run_id_repeats_start(run):
    rec = run_record(run, "hang", state="submitted", opinion_pid=dead_pid())
    assert opinion_cleanup.clean_one(run.sd, rec) == (False, ["opinion: sol run wf-1 is cancelled"])
    got = opinion_records.load(run.sd, rec["nonce"])
    assert (got["state"], got["run_id"], got["thread"]) == ("pending", "wf-1", "thr-1")
    assert list(run.world.state()["threads"]) == ["thr-1"]  # the repeated start made no second run
    assert opinion_cleanup.cleanup(run.sd) == (0, [SETTLE])
    assert run.state(rec) == "done" and not run.has_ref(rec)


def test_submitted_run_record_kept_while_caller_starts_it(run):
    rec = run_record(run, "hang", state="submitted")
    assert opinion_cleanup.clean_one(run.sd, rec) == (False, [])
    assert opinion_records.load(run.sd, rec["nonce"]) == rec and not cancels(run)


def test_recovery_start_refused_closes_record(run):
    rec = run_record(run, "hang", state="submitted", opinion_pid=dead_pid())
    run.monkeypatch.setenv("FAKE_T3_WF_ERROR", "No workflow named member-call is registered.")
    assert opinion_cleanup.clean_one(run.sd, rec) == (True, [])
    assert run.state(rec) == "failed" and not run.has_ref(rec)


@pytest.mark.parametrize("err", ["timeout", "signal"])
def test_recovery_start_timeout_keeps_record(run, err):
    rec = run_record(run, "hang", state="submitted", opinion_pid=dead_pid())

    def timeout(_rec):
        raise t3_client.T3Error(err, "T3 did not answer")

    run.monkeypatch.setattr(opinion_run, "start", timeout)
    code, lines = opinion_cleanup.clean_one(run.sd, rec)
    assert not code and lines == [f"opinion: sol cleanup failed: {err}: T3 did not answer"]
    assert opinion_records.load(run.sd, rec["nonce"]) == rec and run.has_ref(rec)


def test_run_record_running_caller_alive_kept(run):
    rec = run_record(run, "hang")
    assert opinion_cleanup.clean_one(run.sd, rec) == (False, ["opinion: sol run wf-1 is running"])
    assert not cancels(run) and run.state(rec) == "pending" and run.has_ref(rec)


def test_run_record_running_caller_dead_cancelled(run):
    rec = run_record(run, "hang", opinion_pid=dead_pid())
    assert opinion_cleanup.clean_one(run.sd, rec) == (False, ["opinion: sol run wf-1 is cancelled"])
    assert len(cancels(run)) == 1 and run.state(rec) == "pending" and run.has_ref(rec)
    assert run.world.state()["threads"]["thr-1"]["status"] == "interrupted"
    assert opinion_cleanup.clean_one(run.sd, rec) == (True, [SETTLE])
    assert run.state(rec) == "done"


def test_paused_run_cancelled(run):
    rec = run_record(run, "paused")
    assert opinion_cleanup.clean_one(run.sd, rec) == (False, ["opinion: sol run wf-1 is cancelled"])
    assert len(cancels(run)) == 1 and run.state(rec) == "pending"


def test_terminal_run_with_running_thread_keeps_record(run):
    rec = run_record(run)
    thread = run.world.state()["threads"]["thr-1"]
    run.world.set_thread("thr-1", status="running")  # T3 marks the run cancelled before the agent stops
    assert opinion_cleanup.clean_one(run.sd, rec) == (False, ["opinion: sol thread thr-1 is running"])
    assert Path(thread["worktreePath"]).is_dir() and run.has_ref(rec) and run.state(rec) == "pending"
    run.world.set_thread("thr-1", status="interrupted")
    assert opinion_cleanup.clean_one(run.sd, rec) == (True, [SETTLE])
    assert not Path(thread["worktreePath"]).exists() and not run.has_ref(rec) and run.state(rec) == "done"


def test_terminal_view_without_thread_uses_the_stored_thread(run):
    rec = run_record(run, thread="thr-1")
    thread = run.world.state()["threads"]["thr-1"]
    shown(run, "completed")  # the terminal view omits the thread the record already stored
    run.world.set_thread("thr-1", status="running")
    assert opinion_cleanup.clean_one(run.sd, rec) == (False, ["opinion: sol thread thr-1 is running"])
    assert Path(thread["worktreePath"]).is_dir() and run.has_ref(rec) and run.state(rec) == "pending"
    run.world.set_thread("thr-1", status="interrupted")
    assert opinion_cleanup.clean_one(run.sd, rec) == (True, [SETTLE])
    assert not Path(thread["worktreePath"]).exists() and not run.has_ref(rec) and run.state(rec) == "done"


def test_malformed_show_keeps_record(run):
    rec = run_record(run)
    run.monkeypatch.setattr(t3_client, "workflow_show", lambda _run: {"run": "x"})
    ok, lines = opinion_cleanup.clean_one(run.sd, rec)
    assert not ok and len(lines) == 1 and lines[0].startswith("opinion: sol cleanup failed: parse: ")
    assert run.state(rec) == "pending" and run.has_ref(rec)


def test_failed_run_without_thread_drops_ref(run):
    rec = run_record(run, "failed")
    shown(run, "failed")
    assert opinion_cleanup.clean_one(run.sd, rec) == (True, [])
    assert run.state(rec) == "done" and not run.has_ref(rec)


def test_guard_runs_for_review_run_record(run):
    line = "opinion: sol changed the checkout: a.txt"
    calls = []
    run.monkeypatch.setattr(opinion_git, "guard", lambda root, sd, rec: calls.append(rec["stage"]) or [line])
    assert opinion_cleanup.clean_one(run.sd, run_record(run)) == (True, [line, SETTLE])
    assert opinion_cleanup.clean_one(run.sd, run_record(run, stage="plan", member="astra")) == (True, [SETTLE2])
    assert calls == ["review"]


def test_cancel_failure_prints_stop_line(run):
    rec = run_record(run, "hang", opinion_pid=dead_pid())
    run.monkeypatch.setenv("FAKE_T3_FAIL", "workflow cancel")
    assert opinion_cleanup.clean_one(run.sd, rec) == (False, [opinion_cleanup.stop_line("thr-1")])
    assert run.state(rec) == "pending" and run.has_ref(rec)


def test_cancel_failure_without_thread_prints_pending_line(run):
    rec = run_record(run, "hang", opinion_pid=dead_pid())
    shown(run, "running")
    run.monkeypatch.setenv("FAKE_T3_FAIL", "workflow cancel")
    assert opinion_cleanup.clean_one(run.sd, rec) == (False, [opinion_cleanup.pending_line("sol", rec["nonce"])])
    assert run.state(rec) == "pending"


def test_show_failure_keeps_record(run):
    rec = run_record(run)
    run.monkeypatch.setenv("FAKE_T3_FAIL", "workflow show")
    ok, lines = opinion_cleanup.clean_one(run.sd, rec)
    assert not ok and len(lines) == 1 and lines[0].startswith("opinion: sol cleanup failed: ") and "fake t3 failure: workflow show" in lines[0]
    assert run.state(rec) == "pending" and run.has_ref(rec)


def test_wait_exits_3_names_run(run):
    rec = run_record(run, "hang")
    code, lines = opinion_cleanup.cleanup(run.sd, wait=True, limit_s=1)
    assert code == 3
    assert lines == ["opinion: sol run wf-1 is running", "still running: sol thr-1"]
    assert run.state(rec) == "pending"


def test_wait_names_the_nonce_without_a_thread_on_a_run(run):
    rec = run_record(run, "hang")
    shown(run, "running")
    assert opinion_cleanup.cleanup(run.sd, wait=True, limit_s=0) == (3, ["opinion: sol run wf-1 is running", f"still running: sol {rec['nonce']}"])


def test_failed_removal_keeps_run_record_for_a_second_cleanup(run):
    calls = []
    run.monkeypatch.setattr(opinion_git, "guard", lambda root, sd, rec: calls.append(rec["nonce"]) or [])
    rec = run_record(run)
    real = opinion_git.delete_ref

    def boom(*_a):
        raise opinion_git.SnapshotError("ref is locked")

    run.monkeypatch.setattr(opinion_git, "delete_ref", boom)
    ok, lines = opinion_cleanup.clean_one(run.sd, rec)
    assert not ok and any("snapshot ref kept: ref is locked" in x for x in lines)
    assert run.state(rec) == "pending"
    run.monkeypatch.setattr(opinion_git, "delete_ref", real)
    assert opinion_cleanup.clean_one(run.sd, rec) == (True, [SETTLE])
    assert run.state(rec) == "done" and calls == [rec["nonce"]]
