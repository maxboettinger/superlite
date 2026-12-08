"""The fake `t3` and fake `codex` CLIs the opinion tests run against."""
import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest

import _codexfake
import _t3fake

TITLE = "sl opinion plan astra 0123456789abcdef"
CHANGES = {"verdict": "CHANGES", "findings": []}
APPROVED = {"verdict": "APPROVED", "findings": []}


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


def git(root: Path, *args: str) -> str:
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
    monkeypatch.setenv("FAKE_T3_OUTPUT_SOL", json.dumps(APPROVED))
    p = start(root, "--wait", title="sl opinion review sol 0123456789abcdef")
    assert json.loads(p.stdout)["output"] == APPROVED


def test_fake_t3_worktree_creates_branch(tmp_path: Path, root: Path, t3: _t3fake.T3World, monkeypatch: Any) -> None:
    git(root, "init", "-q")
    git(root, "commit", "-q", "--allow-empty", "-m", "one")
    sha = git(root, "rev-parse", "HEAD").strip()
    monkeypatch.setenv("T3CODE_HOME", str(tmp_path / "t3home"))
    p = start(root, "--worktree", sha, "--wait")
    assert p.returncode == 0, p.stderr
    show = subprocess.run([str(_t3fake.FAKE), "thread", "show", "thr-1", "--json"], capture_output=True, text=True, timeout=30, check=True)
    thread = json.loads(show.stdout)["thread"]
    want = tmp_path / "t3home" / "worktrees" / "repo" / "t3-fake-1"
    assert thread["worktreePath"] == str(want)
    assert want.is_dir()
    assert thread["branch"] == "t3/fake-1"
    assert "t3/fake-1" in git(root, "branch", "--list", "t3/fake-1")
    assert (rows(root)[0]["worktreePath"], rows(root)[0]["branch"]) == (str(want), "t3/fake-1")


def test_fake_t3_bad_worktree_ref_saves_no_thread(tmp_path: Path, root: Path, monkeypatch: Any) -> None:
    git(root, "init", "-q")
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
    git(root, "init", "-q")
    git(root, "commit", "-q", "--allow-empty", "-m", "one")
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
    monkeypatch.setenv("FAKE_CODEX_OUTPUT_SOL", json.dumps(APPROVED))
    out = tmp_path / "out.json"
    p = codex(out=out)
    assert p.returncode == 0, p.stderr
    assert json.loads(out.read_text()) == APPROVED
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
    git(root, "init", "-q")
    git(root, "commit", "-q", "--allow-empty", "-m", "one")
    monkeypatch.setenv("T3CODE_HOME", str(tmp_path / "t3home"))
    return git(root, "rev-parse", "HEAD").strip()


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
    assert git(want, "rev-parse", "HEAD").strip() == repo_sha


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
    monkeypatch.setenv("FAKE_T3_OUTPUT_ASTRA", json.dumps(APPROVED))
    wf_start(wf_payload(repo_sha, root))
    wf_start(wf_payload(repo_sha, root, "sl opinion plan sol 0123456789abcdef"), "n2")
    assert json.loads(wf("show", "wf-1").stdout)["run"]["result"]["value"] == APPROVED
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
