import subprocess
import sys
import pytest
import _t3fake
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import herdr_client  # noqa: E402
import t3_client  # noqa: E402

NONCE = "0123456789abcdef"
TITLE = f"sl-a-w1 writer {NONCE}"
HANDSHAKE = "Reply READY only. Your brief comes in the next message."


@pytest.fixture
def world(tmp_path, monkeypatch):
    w = _t3fake.install(tmp_path, monkeypatch)
    w.add_project("/r/wt")
    return w


def start(**kw):
    return t3_client.thread_start("proj-1", HANDSHAKE, TITLE, "claudeAgent_c1", "sonnet", **kw)


def test_binary_resolution(monkeypatch):
    monkeypatch.setenv("SUPERLITE_T3_BIN", "/a")
    monkeypatch.setenv("T3CODE_CLI_PATH", "/b")
    assert t3_client.binary() == "/a"
    monkeypatch.delenv("SUPERLITE_T3_BIN")
    assert t3_client.binary() == "/b"
    monkeypatch.delenv("T3CODE_CLI_PATH")
    assert t3_client.binary() == "t3"


def test_signal_kill_is_a_signal_error(monkeypatch):
    done = subprocess.CompletedProcess(["t3"], -9, "", "")
    monkeypatch.setattr(t3_client.subprocess, "run", lambda *a, **k: done)
    with pytest.raises(t3_client.T3Error) as e:
        t3_client.workflow_show("wf-1")
    assert e.value.code == "signal"


def test_nonzero_exit_stays_an_exit_error(monkeypatch):
    done = subprocess.CompletedProcess(["t3"], 1, "", "boom\n")
    monkeypatch.setattr(t3_client.subprocess, "run", lambda *a, **k: done)
    with pytest.raises(t3_client.T3Error) as e:
        t3_client.workflow_show("wf-1")
    assert (e.value.code, e.value.message) == ("exit", "boom")


@pytest.mark.parametrize(("rc", "code"), [(2, "exit"), (127, "exit"), (128, "signal"), (137, "signal")])
def test_exit_codes_split_at_128(monkeypatch, rc, code):
    done = subprocess.CompletedProcess(["t3"], rc, "", "boom\n")
    monkeypatch.setattr(t3_client.subprocess, "run", lambda *a, **k: done)
    with pytest.raises(t3_client.T3Error) as e:
        t3_client.workflow_show("wf-1")
    assert e.value.code == code


def test_thread_start(world):
    assert start(effort="high") == {"threadId": "thr-1", "runId": "run-1-1"}


def test_thread_send(world):
    start()
    got = t3_client.thread_send("thr-1", "Read /r/.superlite/briefs/b.md")
    assert got == {"threadId": "thr-1", "runId": "run-1-2", "delivery": "queued", "status": "running", "messageId": "msg-1-2"}


def test_thread_show(world):
    start()
    got = t3_client.thread_show("thr-1", 2)
    assert got == {
        "thread": {"threadId": "thr-1", "status": "completed", "link": "t3://thread/thr-1", "providerInstanceId": "claudeAgent_c1",
                   "latestRunId": "run-1-1", "pendingRequestCount": 0, "pendingBackgroundTasks": [],
                   "projectId": "proj-1", "title": TITLE, "worktreePath": None, "branch": None},
        "messages": [{"role": "user", "runId": "run-1-1", "text": HANDSHAKE}, {"role": "assistant", "runId": "run-1-1", "text": "READY"}],
        "error": None,
    }


def test_thread_list(world):
    start()
    assert t3_client.thread_list("proj-1") == [{
        "threadId": "thr-1", "projectId": "proj-1", "title": TITLE, "status": "completed", "providerInstanceId": "claudeAgent_c1",
        "pendingBackgroundTasks": [], "latestRunId": "run-1-1", "link": "t3://thread/thr-1", "worktreePath": None, "branch": None}]


def test_project_add(tmp_path, monkeypatch):
    world = _t3fake.install(tmp_path, monkeypatch)
    assert t3_client.project_add("/r/wt", "superlite r-wt") == ("proj-1", "added")
    assert t3_client.project_add("/r/wt", "superlite r-wt") == (None, "exists")
    st = world.state()
    st["projects"]["proj-1"]["archived"] = True
    world.state_file.write_text(__import__("json").dumps(st))
    assert t3_client.project_add("/r/wt", "superlite r-wt") == ("proj-1", "unarchived")


def test_project_remove_unknown_raises(world):
    with pytest.raises(t3_client.T3Error) as e:
        t3_client.project_remove("proj-9")
    assert e.value.code == "exit"


def test_effort_optional(world):
    start()
    start(effort="high")
    first, second = [c for c in world.calls() if c[:2] == ["thread", "start"]]
    assert "--option" not in first
    assert second[second.index("--option") + 1] == "effort=high"


def test_failure_is_t3error(world, monkeypatch):
    monkeypatch.setenv("FAKE_T3_FAIL", "thread list")
    with pytest.raises(t3_client.T3Error) as e:
        t3_client.thread_list("proj-1")
    assert e.value.code == "exit"
    assert e.value.message == "error: fake t3 failure: thread list"
    monkeypatch.setenv("SUPERLITE_T3_BIN", "/nonexistent/t3")
    with pytest.raises(t3_client.T3Error) as e:
        t3_client.thread_list("proj-1")
    assert e.value.code == "missing"


def test_parse_error(world, monkeypatch, tmp_path):
    bad = tmp_path / "bad-t3"
    bad.write_text("#!/bin/sh\necho not json\n")
    bad.chmod(0o755)
    monkeypatch.setenv("SUPERLITE_T3_BIN", str(bad))
    with pytest.raises(t3_client.T3Error) as e:
        t3_client.thread_list("proj-1")
    assert e.value.code == "parse"


def test_t3error_is_herdrerror():
    assert isinstance(t3_client.T3Error("exit", "x"), herdr_client.HerdrError)


def test_message_on_stdin(world):
    msg = '-- "quoted" \'single\'\nsecond line $HOME `x`'
    t3_client.thread_start("proj-1", msg, TITLE, "claudeAgent_c1", "sonnet")
    t3_client.thread_send("thr-1", "-rf\n\"x\"")
    assert [m["text"] for m in t3_client.thread_show("thr-1", 4)["messages"] if m["role"] == "user"] == [msg, "-rf\n\"x\""]
    argv = [c for c in world.calls() if c[:2] == ["thread", "start"]][0]
    assert msg not in argv and argv[3] == "-"


def test_fake_bind(world, monkeypatch, tmp_path):
    monkeypatch.setenv("FAKE_T3_BIND", "1")
    start()
    base = tmp_path / "home" / "harness" / "workers"
    assert (base / NONCE / "thread").read_text() == "thr-1"
    assert (base / "by-thread" / "thr-1").read_text() == NONCE
    (base / NONCE / "thread").write_text("other")
    start()
    assert (base / NONCE / "thread").read_text() == "other"


def test_fake_project_remove_force(world):
    start()
    with pytest.raises(t3_client.T3Error):
        t3_client.project_remove("proj-1", force=False)
    assert "thr-1" in world.state()["threads"]
    t3_client.project_remove("proj-1")
    assert world.state()["threads"] == {} and world.state()["projects"] == {}


def test_utf8_message_and_non_executable_binary(world, monkeypatch, tmp_path):
    seen: dict = {}
    real = t3_client.subprocess.run

    def spy(*a, **k):
        seen.update(k)
        return real(*a, **k)

    monkeypatch.setattr(t3_client.subprocess, "run", spy)
    start()
    assert seen["encoding"] == "utf-8"
    plain = tmp_path / "t3-plain"
    plain.write_text("x")
    monkeypatch.setenv("SUPERLITE_T3_BIN", str(plain))
    with pytest.raises(t3_client.T3Error) as e:
        t3_client.thread_list("proj-1")
    assert e.value.code == "missing"


@pytest.fixture
def repo(world, tmp_path, monkeypatch):
    import subprocess
    root = tmp_path / "repo"
    root.mkdir()
    env = {k: v for k, v in __import__("os").environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    run = lambda *a: subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@e.invalid", *a], capture_output=True, text=True, check=True, env=env).stdout
    run("init", "-q")
    run("commit", "-q", "--allow-empty", "-m", "one")
    world.add_project(str(root))
    monkeypatch.setenv("T3CODE_HOME", str(tmp_path / "t3home"))
    return root, run("rev-parse", "HEAD").strip()


def wf_payload(repo):
    root, sha = repo
    return {"project": str(root), "baseRef": sha, "instance": "codex", "model": "m", "options": [{"id": "reasoningEffort", "value": "high"}],
            "title": TITLE, "brief": "b", "schema": "{}", "caller": "", "timeout": "15 minutes"}


def test_workflow_start_args(world, repo):
    payload = wf_payload(repo)
    got = t3_client.workflow_start("member-call", "n1", payload)
    assert got == {"run": {"runId": "wf-1", "status": "running", "result": None, "detail": None}, "steps": []}
    call = [c for c in world.calls() if c[0] == "workflow"][0]
    assert call[:6] == ["workflow", "start", "member-call", "--key", "n1", "--input"]
    assert (__import__("json").loads(call[6]), call[7:]) == (payload, ["--json"])


def test_workflow_show_and_cancel(world, repo):
    t3_client.workflow_start("member-call", "n1", wf_payload(repo))
    shown = t3_client.workflow_show("wf-1")
    assert shown["run"]["status"] == "completed"
    assert shown["run"]["result"] == {"value": {"verdict": "APPROVE", "findings": []}, "thread": {"threadId": "thr-1"}}
    assert shown["steps"] == [{"name": "member", "status": "completed", "threadId": "thr-1"}]
    assert t3_client.workflow_cancel("wf-1")["run"]["status"] == "completed"
    assert [c[:3] for c in world.calls() if c[0] == "workflow"][1:] == [["workflow", "show", "wf-1"], ["workflow", "cancel", "wf-1"]]


def test_workflow_unknown_run_is_t3error(world):
    for fn in (t3_client.workflow_show, t3_client.workflow_cancel):
        with pytest.raises(t3_client.T3Error) as e:
            fn("nope")
        assert (e.value.code, e.value.message) == ("exit", "Workflow run nope was not found.")


def test_workflow_not_registered_is_t3error(world, repo, monkeypatch):
    monkeypatch.setenv("FAKE_T3_WF_ERROR", "No workflow named member-call is registered.")
    with pytest.raises(t3_client.T3Error) as e:
        t3_client.workflow_start("member-call", "n1", wf_payload(repo))
    assert e.value.message == "No workflow named member-call is registered."
