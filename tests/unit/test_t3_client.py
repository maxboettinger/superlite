"""T3 client, registry, accounts, projects, readiness and spawn."""
from __future__ import annotations

import json
import pytest
import re
import subprocess
import threading

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

import _t3fake
from helpers import SCRIPTS

from unit.t3_support import _go, _spec, env

from superlite.backends import herdr as herdr_client, t3 as t3_client, t3_registry
from superlite.fleet import (
    cli as fleet, panes as fleet_panes, roles as fleet_roles, state as fleet_state, t3_accounts, t3_projects,
    t3_ready, t3_spawn,
)
from superlite.orchestrator import routing


# --- t3_accounts ----------------------------------------------------------------------------------------------------

LAUNCHER = "/p/hooks/t3-claude-launch"


@pytest.fixture
def env_accounts(tmp_path, monkeypatch):
    world = _t3fake.install(tmp_path, monkeypatch)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("SUPERLITE_T3_SETTINGS", raising=False)
    monkeypatch.delenv("T3CODE_HOME", raising=False)
    return world


def _settings(tmp_path, rows):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"providerInstances": rows}))
    return p


def _rows(binary=None):
    c1 = {"homePath": "~/.claude-account9"} | ({"binaryPath": binary} if binary else {})
    return {"claudeAgent_c1": {"driver": "claudeAgent", "config": c1},
            "claudeAgent": {"driver": "claudeAgent", "config": {}}, "codex": {"driver": "codex"}}


def test_settings_path(tmp_path, monkeypatch, env_accounts):
    assert t3_accounts.settings_path() == tmp_path / ".t3" / "userdata" / "settings.json"
    monkeypatch.setenv("T3CODE_HOME", "/th")
    assert str(t3_accounts.settings_path()) == "/th/userdata/settings.json"
    monkeypatch.setenv("SUPERLITE_T3_SETTINGS", "/s.json")
    assert str(t3_accounts.settings_path()) == "/s.json"


def test_instances(tmp_path, env_accounts):
    p = _settings(tmp_path, _rows())
    assert t3_accounts.instances(p) == {"claudeAgent_c1": str(tmp_path / ".claude-account9"), "claudeAgent": str(tmp_path / ".claude")}


def test_disabled_instance_skipped(tmp_path, env_accounts):
    rows = _rows()
    rows["claudeAgent_c1"]["enabled"] = False
    assert list(t3_accounts.instances(_settings(tmp_path, rows))) == ["claudeAgent"]


def test_instance_for_dir(tmp_path, env_accounts):
    inst = t3_accounts.instances(_settings(tmp_path, _rows()))
    assert t3_accounts.instance_for_dir("~/.claude-account9", inst) == "claudeAgent_c1"
    assert t3_accounts.instance_for_dir("/x", inst) is None


def test_account_of_instance(tmp_path, env_accounts):
    inst = t3_accounts.instances(_settings(tmp_path, _rows()))
    listing = {"accounts": [{"name": "claude1", "dir": str(tmp_path / ".claude-account9")}]}
    assert t3_accounts.account_of_instance("claudeAgent_c1", listing, inst) == "claude1"
    assert t3_accounts.account_of_instance("claudeAgent", listing, inst) == str(tmp_path / ".claude")
    assert t3_accounts.account_of_instance("nope", listing, inst) is None


def test_launcher_problems(tmp_path, env_accounts):
    wrapper = tmp_path / "claude-t3"
    wrapper.write_text("#!/bin/sh\nexec claude \"$@\"\n")
    p = _settings(tmp_path, {"claudeAgent_c1": _rows(str(wrapper))["claudeAgent_c1"]})
    assert t3_accounts.launcher_problems(p, LAUNCHER) == [
        f'claudeAgent_c1: {wrapper} does not run {LAUNCHER}; add this line before its exec claude: '
        f'[ -x "{LAUNCHER}" ] && exec "{LAUNCHER}" "$@"']


def test_launcher_ok(tmp_path, env_accounts):
    wrapper = tmp_path / "claude-t3"
    wrapper.write_text("#!/bin/sh\n[ -x /p/hooks/t3-claude-launch ] && exec /p/hooks/t3-claude-launch \"$@\"\nexec claude\n")
    launcher = tmp_path / "t3-claude-launch"
    launcher.write_text("#!/bin/sh\n")
    rows = {"claudeAgent_c1": _rows(str(wrapper))["claudeAgent_c1"], "claudeAgent": {"driver": "claudeAgent", "config": {"binaryPath": str(launcher)}}}
    assert t3_accounts.launcher_problems(_settings(tmp_path, rows), launcher) == []


def test_settings_unreadable(tmp_path, env_accounts):
    missing = tmp_path / "none.json"
    assert t3_accounts.instances(missing) == {}
    out = t3_accounts.launcher_problems(missing, LAUNCHER)
    assert len(out) == 1 and str(missing) in out[0]
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert t3_accounts.instances(bad) == {}
    out = t3_accounts.launcher_problems(bad, LAUNCHER)
    assert len(out) == 1 and str(bad) in out[0]


def _worker(n, project, thread, instance="claudeAgent_c3", retired=False):
    t3_registry.write(f"{n:016x}", {}, [], {"instance": instance, "project": project})
    t3_registry.bind(f"{n:016x}", thread)
    if retired:
        t3_registry.retire(f"{n:016x}")


def _threads(world, project, rows):
    pid = world.add_project(project)
    st = world.state()
    for tid, status, inst in rows:
        st["threads"][tid] = {"threadId": tid, "projectId": pid, "title": "t", "status": status, "providerInstanceId": inst,
                              "latestRunId": "r", "link": "", "pendingRequestCount": 0, "pendingBackgroundTasks": [],
                              "runs": 1, "messages": []}
    world.state_file.write_text(json.dumps(st))
    return pid


def test_live_counts(tmp_path, env_accounts):
    inst = {"claudeAgent_c3": "/d3"}
    listing = {"accounts": [{"name": "claude3", "dir": "/d3"}]}
    pid = _threads(env_accounts, "/proj", [("thr-1", "running", "claudeAgent_c3"), ("thr-2", "completed", "claudeAgent_c3"),
                                  ("thr-9", "running", "claudeAgent_c3")])
    _worker(1, pid, "thr-1")
    _worker(2, pid, "thr-2")
    _worker(9, pid, "thr-9")
    assert t3_accounts.live_counts({"thr-9"}, listing, inst) == {"claude3": 1}


def test_live_counts_lists_project_once(tmp_path, env_accounts, monkeypatch):
    inst = {"claudeAgent_c3": "/d3"}
    pid = _threads(env_accounts, "/proj", [(f"thr-{i}", "running", "claudeAgent_c3") for i in (1, 2, 3)])
    for i in (1, 2, 3):
        _worker(i, pid, f"thr-{i}")
    assert t3_accounts.live_counts(set(), None, inst) == {"/d3": 3}
    assert [c[:2] for c in env_accounts.calls() if c[0] == "thread"] == [["thread", "list"]]
    monkeypatch.setenv("FAKE_T3_FAIL", "thread list")
    assert t3_accounts.live_counts(set(), None, inst) == {}


def test_live_counts_retired_skipped(tmp_path, env_accounts):
    pid = _threads(env_accounts, "/proj", [("thr-1", "running", "claudeAgent_c3")])
    _worker(1, pid, "thr-1", retired=True)
    assert t3_accounts.live_counts(set(), None, {"claudeAgent_c3": "/d3"}) == {}


def test_launcher_problems_no_claude_instance(tmp_path, env_accounts):
    out = t3_accounts.launcher_problems(_settings(tmp_path, {"codex": {"driver": "codex"}}), LAUNCHER)
    assert len(out) == 1 and "no enabled Claude instance" in out[0]
    off = {"claudeAgent": {"driver": "claudeAgent", "enabled": False, "config": {}}}
    assert len(t3_accounts.launcher_problems(_settings(tmp_path, off), LAUNCHER)) == 1


# --- t3_client ------------------------------------------------------------------------------------------------------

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


# --- t3_projects ----------------------------------------------------------------------------------------------------

N = "0123456789abcdef"


@pytest.fixture
def world_projects(tmp_path, monkeypatch):
    return _t3fake.install(tmp_path, monkeypatch)


@pytest.fixture
def run(tmp_path):
    root = tmp_path / "r"
    (root / ".git").mkdir(parents=True)
    sd = root / ".superlite"
    sd.mkdir()
    return sd, str(root.resolve())


def _adds(world):
    return [c for c in world.calls() if c[:2] == ["project", "add"]]


def _thread(world, pid, title):
    return t3_client.thread_start(pid, "hi", title, "claudeAgent_c1", "sonnet")["threadId"]


def _worker_projects(sd, nonce=N, retired=True):
    data = fleet_state.load(sd)
    data["workers"]["W1"] = {"nonce": nonce}
    fleet_state.save(sd, data)
    t3_registry.write(nonce, {}, [], {})
    if retired:
        t3_registry.retire(nonce)


def test_ensure_adds_once(world_projects, run):
    sd, root = run
    assert t3_projects.ensure(sd, root) == "proj-1"
    assert fleet_state.load(sd)["t3_projects"] == {root: {"id": "proj-1", "added": True}}
    assert t3_projects.ensure(sd, root) == "proj-1"
    assert len(_adds(world_projects)) == 1


def test_ensure_exists_returns_path(world_projects, run):
    sd, root = run
    world_projects.add_project(root)
    assert t3_projects.ensure(sd, root) == root
    assert fleet_state.load(sd)["t3_projects"] == {root: {"id": None, "added": False}}


def test_title(world_projects, run):
    sd, root = run
    t3_projects.ensure(sd, root)
    repo, wt = fleet_state.run_names(root)
    assert _adds(world_projects)[0][-1] == f"superlite {repo}-{wt}"


def test_ensure_concurrent_once(world_projects, run):
    sd, root = run
    out: list[str] = []
    ts = [threading.Thread(target=lambda: out.append(t3_projects.ensure(sd, root))) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert out == ["proj-1", "proj-1"]
    assert len(_adds(world_projects)) == 1


def test_remove_ours_removes_retired_only(world_projects, run):
    sd, root = run
    pid = t3_projects.ensure(sd, root)
    _worker_projects(sd)
    _thread(world_projects, pid, f"sl-a-w1 writer {N}")
    assert t3_projects.remove_ours(sd) == [f"t3: removed project proj-1 ({root})"]
    assert world_projects.state()["projects"] == {}
    assert fleet_state.load(sd)["t3_projects"] == {}


def test_remove_keeps_foreign_thread(world_projects, run):
    sd, root = run
    pid = t3_projects.ensure(sd, root)
    _worker_projects(sd)
    _thread(world_projects, pid, f"sl-a-w1 writer {N}")
    tid = _thread(world_projects, pid, "Fix bug")
    assert t3_projects.remove_ours(sd) == [f't3: kept project proj-1 ({root}): thread {tid} "Fix bug" is not a retired worker of this fleet']
    assert "proj-1" in world_projects.state()["projects"]
    assert root in fleet_state.load(sd)["t3_projects"]


def test_remove_keeps_unretired_worker(world_projects, run):
    sd, root = run
    pid = t3_projects.ensure(sd, root)
    _worker_projects(sd, retired=False)
    _thread(world_projects, pid, f"sl-a-w1 writer {N}")
    assert t3_projects.remove_ours(sd)[0].startswith(f"t3: kept project proj-1 ({root}): thread thr-1 ")
    assert "proj-1" in world_projects.state()["projects"]


def test_remove_list_failure_keeps(world_projects, run, monkeypatch):
    sd, root = run
    t3_projects.ensure(sd, root)
    monkeypatch.setenv("FAKE_T3_FAIL", "thread list")
    out = t3_projects.remove_ours(sd)
    assert len(out) == 1 and out[0].startswith(f"t3: kept project proj-1 ({root}): thread list failed: ")
    assert "proj-1" in world_projects.state()["projects"]
    assert root in fleet_state.load(sd)["t3_projects"]


def test_existing_project_never_removed(world_projects, run):
    sd, root = run
    world_projects.add_project(root)
    t3_projects.ensure(sd, root)
    assert t3_projects.remove_ours(sd) == []
    assert len(world_projects.state()["projects"]) == 1


def test_unarchived_not_added(world_projects, run, monkeypatch):
    sd, root = run
    monkeypatch.setattr(t3_client, "project_add", lambda path, title: ("proj-1", "unarchived"))
    assert t3_projects.ensure(sd, root) == "proj-1"
    assert fleet_state.load(sd)["t3_projects"] == {root: {"id": "proj-1", "added": False}}
    assert t3_projects.remove_ours(sd) == []
    assert not [c for c in world_projects.calls() if c[:2] == ["project", "remove"]]


def test_remove_after_worker_record_dropped(world_projects, run):
    sd, root = run
    pid = t3_projects.ensure(sd, root)
    t3_registry.write(N, {}, [], {"state_dir": str(sd.resolve())})
    t3_registry.retire(N)
    _thread(world_projects, pid, f"sl-a-w1 writer {N}")
    assert t3_projects.remove_ours(sd) == [f"t3: removed project proj-1 ({root})"]


def test_remove_keeps_retired_thread_of_other_fleet(world_projects, run):
    sd, root = run
    pid = t3_projects.ensure(sd, root)
    t3_registry.write(N, {}, [], {"state_dir": "/elsewhere/.superlite"})
    t3_registry.retire(N)
    _thread(world_projects, pid, f"sl-a-w1 writer {N}")
    assert t3_projects.remove_ours(sd)[0].startswith(f"t3: kept project proj-1 ({root}): thread thr-1 ")


# --- t3_ready -------------------------------------------------------------------------------------------------------

class Clock:
    def __init__(self) -> None:
        self.t = 0.0
        self.sleeps = 0

    def now(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s
        self.sleeps += 1


@pytest.fixture
def world_ready(tmp_path, monkeypatch):
    w = _t3fake.install(tmp_path, monkeypatch)
    w.add_project("/r/wt")
    clock = Clock()
    monkeypatch.setattr(t3_ready, "_now", clock.now)
    monkeypatch.setattr(t3_ready, "_sleep", clock.sleep)
    w.clock = clock
    return w


def _start(world, reply="READY", status="completed", bind=True, monkeypatch=None):
    t3_client.thread_start("proj-1", "hi", f"sl-a-w1 writer {N}", "claudeAgent_c1", "sonnet")
    world.set_thread("thr-1", status=status)
    if reply != "READY":
        st = world.state()
        st["threads"]["thr-1"]["messages"][-1]["text"] = reply
        world._save(st)
    if bind:
        t3_registry.root().mkdir(parents=True, exist_ok=True)
        (t3_registry.root() / N).mkdir(exist_ok=True)
        t3_registry.bind(N, "thr-1")


def test_ready(world_ready):
    _start(world_ready)
    assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-1", N) == ("ready", "completed")


def test_unbound(world_ready):
    _start(world_ready, bind=False)
    assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-1", N) == ("unbound", "completed")


def test_no_ready(world_ready):
    _start(world_ready, reply="hello")
    assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-1", N) == ("no_ready", "completed")


def test_signed_out(world_ready, monkeypatch):
    _start(world_ready, status="failed")
    real = t3_client.thread_show
    monkeypatch.setattr(t3_client, "thread_show", lambda t, m=3: {**real(t, m), "error": "Please run /login"})
    assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-1", N) == ("signed_out", "Please run /login")


def test_signed_out_from_last_message(world_ready):
    _start(world_ready, reply="Please run /login", status="failed")
    assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-1", N)[0] == "signed_out"


def test_failed_not_signed_out(world_ready, monkeypatch):
    _start(world_ready, status="failed")
    real = t3_client.thread_show
    monkeypatch.setattr(t3_client, "thread_show", lambda t, m=3: {**real(t, m), "error": "boom"})
    assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-1", N) == ("blocked", "failed: boom")


def test_failed_text_with_sign_in_lookalikes_not_signed_out(world_ready):
    _start(world_ready, reply="Logging stopped: the design interface assigning step broke", status="failed")
    assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-1", N)[0] == "blocked"


def test_blocked_waiting(world_ready):
    _start(world_ready, status="waiting")
    assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-1", N) == ("blocked", "waiting")


def test_timeout_running(world_ready):
    _start(world_ready, status="running")
    assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-1", N) == ("timeout", "running")


def test_ready_from_other_run_ignored(world_ready):
    _start(world_ready)
    assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-0", N) == ("no_ready", "completed")


def test_run_none_accepts_any_run(world_ready):
    _start(world_ready)
    assert t3_ready.wait_ready("proj-1", "thr-1", None, N) == ("ready", "completed")


def test_wait_is_bounded(world_ready):
    assert t3_ready.SPAWN_WAIT_S == 90
    _start(world_ready, status="running")
    assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-1", N)[0] == "timeout"
    assert world_ready.clock.t == 90
    assert world_ready.clock.sleeps == 45
    assert sum(1 for c in world_ready.calls() if c[:2] == ["thread", "list"]) == 46


def test_ready_line_exact(world_ready):
    for reply, want in (("READY.", "no_ready"), ("not READY", "no_ready"), ("Loaded.\nREADY\nBye", "ready")):
        _start(world_ready, reply=reply)
        assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-1", N)[0] == want
        world_ready.state_file.unlink()
        world_ready.add_project("/r/wt")
        (t3_registry.root() / N / "thread").unlink()


def test_missing_thread_keeps_polling(world_ready, monkeypatch):
    _start(world_ready)
    real = t3_client.thread_list
    calls = []

    def lst(p):
        calls.append(p)
        return [] if len(calls) <= 2 else real(p)

    monkeypatch.setattr(t3_client, "thread_list", lst)
    assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-1", N) == ("ready", "completed")
    assert len(calls) == 3


def test_missing_until_deadline(world_ready):
    assert t3_ready.wait_ready("proj-1", "thr-9", "run-1-1", N) == ("timeout", "missing")


def test_list_failure_keeps_polling(world_ready, monkeypatch):
    _start(world_ready)
    monkeypatch.setenv("FAKE_T3_FAIL", "thread list")
    assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-1", N) == ("timeout", "unknown")


# --- t3_registry ----------------------------------------------------------------------------------------------------

@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    return tmp_path


def _write(n=N, role="implementer"):
    return t3_registry.write(n, {"SUPERLITE_FLEET_WORKER": "W1"}, ["--agent", "superlite:implementer"],
                     {"instance": "claudeAgent_c1", "account": "claude1", "project": "proj-1",
                      "state_dir": "/r/.superlite", "role": role, "wid": "W1"})


@pytest.mark.usefixtures("home")
def test_root(home):
    assert t3_registry.root() == home / "harness" / "workers"


@pytest.mark.usefixtures("home")
def test_new_nonce_shape():
    a, b = t3_registry.new_nonce(), t3_registry.new_nonce()
    assert re.fullmatch(r"[0-9a-f]{16}", a) and a != b


@pytest.mark.usefixtures("home")
def test_title_and_nonce():
    t = t3_registry.title("sl-superlite-wt-w1", "implementer", N)
    assert t == "sl-superlite-wt-w1 implementer " + N
    assert t3_registry.TITLE_RE.match(t)
    assert not t3_registry.TITLE_RE.match("sl-a-w1 Writer " + N)
    assert not t3_registry.TITLE_RE.match("sl-a-w1 writer " + N[:15])
    assert t3_registry.nonce_from_title("sl-a-w1 writer " + N) == N
    assert t3_registry.nonce_from_title("Fix the login bug") is None


@pytest.mark.usefixtures("home")
def test_write_files():
    d = t3_registry.write(N, {"SUPERLITE_FLEET_WORKER": "W1", "CLAUDE_CONFIG_DIR": "/c"}, ["--agent", "superlite:writer"], {"wid": "W1"})
    assert d == t3_registry.root() / N
    assert (d / "env").read_bytes() == b"SUPERLITE_FLEET_WORKER=W1\0"
    assert (d / "argv").read_bytes() == b"--agent\0superlite:writer\0"
    assert json.loads((d / "meta").read_text()) == {"wid": "W1"}


@pytest.mark.usefixtures("home")
def test_write_refuses_unknown():
    with pytest.raises(ValueError, match="EVIL"):
        t3_registry.write(N, {"EVIL": "1"}, [], {})
    with pytest.raises(ValueError, match="--dangerously-skip-permissions"):
        t3_registry.write(N, {}, ["--agent", "x", "--dangerously-skip-permissions"], {})
    assert not (t3_registry.root() / N).exists()


@pytest.mark.usefixtures("home")
def test_write_value_is_not_a_flag():
    d = t3_registry.write(N, {}, ["--agent", "--weird", "--add-dir", "--x"], {})
    assert (d / "argv").read_bytes().startswith(b"--agent\0--weird\0")


@pytest.mark.usefixtures("home")
def test_bind_noclobber():
    _write()
    assert t3_registry.thread_of(N) is None
    assert t3_registry.bind(N, "thr-1") is True
    assert t3_registry.bind(N, "thr-2") is False
    assert t3_registry.thread_of(N) == "thr-1"
    assert t3_registry.bind(N, "thr-1") is True


@pytest.mark.usefixtures("home")
def test_bind_writes_by_thread():
    _write()
    f = t3_registry.root() / "by-thread" / "mcp_thr-1"
    assert not f.exists()
    t3_registry.bind(N, "mcp:thr-1")
    assert f.read_text().strip() == N


@pytest.mark.usefixtures("home")
def test_retire():
    _write()
    assert t3_registry.retired(N) is False
    t3_registry.retire(N)
    assert t3_registry.retired(N) is True
    t3_registry.bind(N, "thr-1")
    assert t3_registry.entries() == [{"nonce": N, "thread": "thr-1", "retired": True,
                              "meta": {"instance": "claudeAgent_c1", "account": "claude1", "project": "proj-1",
                                       "state_dir": "/r/.superlite", "role": "implementer", "wid": "W1"}}]


@pytest.mark.usefixtures("home")
def test_entries_empty():
    assert t3_registry.entries() == []


@pytest.mark.usefixtures("home")
def test_strip_argv():
    argv = ["--agent", "superlite:implementer", "--model", "sonnet", "--effort", "high", "--strict-mcp-config",
            "--append-system-prompt", "note"]
    assert t3_registry.strip_argv(argv) == ["--agent", "superlite:implementer", "--strict-mcp-config"]


def _flags(argv):
    return {a for a in argv if a.startswith("--")}


@pytest.mark.usefixtures("home")
def test_allowlists_equal_spawn_constants(tmp_path, monkeypatch):
    cfg = routing.load_cfg()
    argvs = [fleet_roles.launch(r, None, cfg, output="/o/out.md")["argv"] for r in fleet_roles.ROLES]
    argvs.append(fleet_roles.launch("research", None, cfg, web=True)["argv"])
    argvs.append(fleet_roles.launch("research", None, cfg, output="/o/out.md", web=True)["argv"])
    argvs.append(fleet_roles.launch("implementer", "haiku", cfg)["argv"])
    flags = set().union(*map(_flags, argvs)) | set(fleet.LEAN_FLAGS) | {"--mcp-config", "--add-dir", "--allowedTools"}
    assert t3_registry.ARGV_FLAGS == frozenset(flags - set(t3_registry.STRIPPED_FLAGS))
    assert set(t3_registry.STRIPPED_FLAGS) == {"--model", "--effort", "--settings", "--plugin-dir", "--append-system-prompt"}

    monkeypatch.setattr(fleet_panes, "root_session", lambda base: "sess-1")
    base = {k: "x" for k in fleet.PASS_THROUGH}
    keys = set(fleet.worker_env(tmp_path, "W1", "superlite:implementer", "/c", base))
    assert "CLAUDE_CONFIG_DIR" in keys
    for role in fleet_roles.ROLES:
        keys |= set(fleet_roles.env(role))
    keys |= {"CLAUDE_CODE_PROMPT_CACHE_TTL", "SUPERLITE_FLEET_MCP_NOTE"}
    assert t3_registry.ENV_KEYS == frozenset(keys - {"CLAUDE_CONFIG_DIR"})


@pytest.mark.usefixtures("home")
def test_bind_never_exposes_empty_thread_file(monkeypatch):
    _write()
    seen: list[str] = []
    real = t3_registry.os.link

    def spy(src, dst, *a, **k):
        seen.append(open(src).read())
        return real(src, dst, *a, **k)

    monkeypatch.setattr(t3_registry.os, "link", spy)
    assert t3_registry.bind(N, "thr-1") is True
    assert seen == ["thr-1"]
    assert sorted(p.name for p in (t3_registry.root() / N).iterdir()) == ["argv", "env", "meta", "thread"]


@pytest.mark.usefixtures("home")
def test_bind_after_empty_leftover_file():
    _write()
    (t3_registry.root() / N / "thread").write_text("")
    assert t3_registry.thread_of(N) is None
    assert t3_registry.bind(N, "thr-1") is True
    assert t3_registry.thread_of(N) == "thr-1"


# --- t3_spawn -------------------------------------------------------------------------------------------------------

STOP = "t3-stop: call t3_thread_interrupt threadId=thr-1 stop=true"


def _starts(w):
    return [c for c in w.calls() if c[:2] == ["thread", "start"]]


def _stdin(w):
    return w.state()["threads"]["thr-1"]["messages"][0]["text"]


def _entry():
    return t3_registry.entries()[0]


def test_spawn_ok(env, capsys):
    out = _go(env)
    assert out == {"id": "W1", "account": "claude1", "thread": "thr-1", "agent": "superlite:implementer", "model": "sonnet", "role": "implementer"}
    assert capsys.readouterr().out.strip() == "W1 account=claude1 thread=thr-1 agent=superlite:implementer"
    nonce = env.ready["calls"][0][3]
    call = _starts(env)[0]
    assert call[:4] == ["thread", "start", "proj-1", "-"]
    assert call[call.index("--title") + 1] == f"sl-r-main-w1 implementer {nonce}"
    assert call[call.index("--provider") + 1] == "claudeAgent_c1" and call[call.index("--model") + 1] == "sonnet"
    assert "--option" not in call and call[-1] == "--json"
    assert _stdin(env) == f"Read {env.sd.resolve() / 'prime.md'}, then reply READY"
    assert env.ready["calls"] == [("proj-1", "thr-1", "run-1-1", nonce)]
    d = t3_registry.root() / nonce
    assert (d / "argv").read_bytes().split(b"\0")[:3] == [b"--agent", b"superlite:implementer", b"--strict-mcp-config"]
    assert b"CLAUDE_CONFIG_DIR" not in (d / "env").read_bytes()
    assert json.loads((d / "meta").read_text())["instance"] == "claudeAgent_c1"
    w = fleet_state.load(env.sd)["workers"]["W1"]
    assert (w["backend"], w["thread"], w["nonce"], w["project"], w["instance"], w["state"]) == ("t3", "thr-1", nonce, "proj-1", "claudeAgent_c1", "ready")
    pool = json.loads((env.sd / "pool.json").read_text())
    assert [a["backend"] for a in pool["agents"] if a["id"] == "W1"] == ["t3"]


def test_one_turn_handshake(env, capsys):
    env.spec["v"] = _spec(launch={"prime": False, "pool": False, "one_turn": True})
    _go(env, role="writer")
    assert _stdin(env) == t3_spawn.ONE_TURN_HANDSHAKE
    assert not (env.sd / "pool.json").exists()
    assert fleet_state.load(env.sd)["workers"]["W1"]["state"] == "ready"
    assert "role=writer" in capsys.readouterr().out


def test_effort_passed(env):
    env.spec["v"] = _spec(effort="high")
    _go(env)
    call = _starts(env)[0]
    assert call[call.index("--option") + 1] == "effort=high"


def test_mcp_note_env(env):
    env.spec["v"] = _spec(note="use xcode")
    _go(env)
    assert b"SUPERLITE_FLEET_MCP_NOTE=use xcode" in (t3_registry.root() / env.ready["calls"][0][3] / "env").read_bytes()


def test_unbound_is_slow(env, capsys):
    env.ready["v"] = ("unbound", "completed")
    with pytest.raises(fleet._Slow) as e:
        _go(env)
    assert not isinstance(e.value, fleet._SignedOut)
    nonce = env.ready["calls"][0][3]
    assert fleet_state.load(env.sd)["workers"]["W1"]["state"] == "stopped"
    assert t3_registry.retired(nonce)
    assert [c for c in env.calls() if c[:2] == ["thread", "send"]] == []
    assert "t3-stop" not in capsys.readouterr().out


@pytest.mark.parametrize("verdict", [("timeout", "running"), ("blocked", "waiting")])
def test_timeout_marked_stopping(env, capsys, verdict):
    env.ready["v"] = verdict
    with pytest.raises(fleet._Slow):
        _go(env)
    assert fleet_state.load(env.sd)["workers"]["W1"]["state"] == "stopping"
    assert STOP in capsys.readouterr().out.splitlines()
    assert t3_registry.retired(env.ready["calls"][0][3])


def test_no_ready_stopped(env, capsys):
    env.ready["v"] = ("no_ready", "completed")
    with pytest.raises(fleet._Slow):
        _go(env)
    assert fleet_state.load(env.sd)["workers"]["W1"]["state"] == "stopped"
    assert "t3-stop" not in capsys.readouterr().out


def test_signed_out_spawn(env):
    env.ready["v"] = ("signed_out", "Please run /login")
    with pytest.raises(fleet._SignedOut):
        _go(env)
    assert "claude1" in fleet_state.load(env.sd)["signed_out"]
    assert fleet_state.load(env.sd)["workers"]["W1"]["state"] == "stopped"


def test_second_failure_blocked(env, capsys):
    env.ready["v"] = ("no_ready", "completed")
    with pytest.raises(SystemExit) as e:
        _go(env, after=fleet._Slow("W0", "claude2", "slow"))
    assert e.value.code == 3
    assert capsys.readouterr().out.startswith("BLOCKED: W1 ")


def test_start_failure_retires(env, monkeypatch):
    monkeypatch.setenv("FAKE_T3_FAIL", "thread start")
    with pytest.raises(fleet._Slow):
        _go(env)
    assert "W1" not in fleet_state.load(env.sd)["workers"]
    assert t3_registry.entries()[0]["retired"] is True
    assert env.ready["calls"] == []


def test_spawn_records_project_in_meta(env):
    _go(env)
    assert _entry()["meta"]["project"] == "proj-1"


def test_spawn_worker_counted_by_live_counts(env):
    _go(env)
    env.set_thread("thr-1", status="running", providerInstanceId="claudeAgent_c1")
    inst = {"claudeAgent_c1": "/u/.claude-account1"}
    listing = {"accounts": [{"name": "claude1", "dir": "/u/.claude-account1"}]}
    assert t3_accounts.live_counts(set(), listing, inst) == {"claude1": 1}
