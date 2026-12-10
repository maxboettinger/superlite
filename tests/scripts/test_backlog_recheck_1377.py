import subprocess
from pathlib import Path
from types import SimpleNamespace
from test_backlog_cli import bk, cli, load, bs, bl  # noqa: F401
import backlog
import backlog_in_progress
import backlog_intake
import backlog_tracker as bt
from superlite.backlog import base as _backlog_base  # noqa: E402

HITS_OFF = "SUPERLITE_IN_PROGRESS_LIVE"


def gh(monkeypatch, reply):
    def run(cmd, **kw):
        if isinstance(reply, Exception):
            raise reply
        return reply
    monkeypatch.setattr(bt.subprocess, "run", run)


def shipped(bid, issues, open_, **kw):
    return {"id": bid, "topic": "t", "issues": issues, "files": [], "depends": [], "decisions": [],
            "state": "shipped", "version": "1.0", "open_issues": open_, **kw}


def gh_open(monkeypatch):
    import json
    body = {"data": {"repository": {"i812": {"state": "OPEN"}}}}
    gh(monkeypatch, SimpleNamespace(returncode=0, stdout=json.dumps(body), stderr=""))


def seed(bk, batches, outside=()):
    def fn(d):
        d["repo"] = "o/r"
        d["batches"] = batches
        d["outside"] = list(outside)
    bs.update(bs.path(bk.root), fn)


def test_open_now_names_gh_failure(monkeypatch):
    f = []
    gh(monkeypatch, SimpleNamespace(returncode=1, stdout="", stderr=""))
    assert bt.open_now("o/r", [5], Path("."), failed=f) == [5]
    assert f == ["GitHub issue states not read (gh exit 1)"]
    f = []
    gh(monkeypatch, subprocess.TimeoutExpired("gh", 60))
    assert bt.open_now("o/r", [5], Path("."), failed=f) == [5]
    assert f == ["GitHub issue states not read (gh timed out)"]


def test_open_now_names_jira_failure(monkeypatch):
    def boom(a):
        raise RuntimeError("not logged in")
    monkeypatch.setattr(_backlog_base, "_acli", boom)
    f = []
    assert bt.open_now("o/r", ["PIX-1"], Path("."), failed=f) == ["PIX-1"]
    assert f == ["Jira issue states not read (not logged in)"]
    monkeypatch.setattr(_backlog_base, "_acli", lambda a: {"x": 1})
    f = []
    bt.open_now("o/r", ["PIX-1"], Path("."), failed=f)
    assert f == ["Jira issue states not read (acli returned no list)"]


def test_open_now_no_repo():
    f = []
    assert bt.open_now("", [5], Path("."), failed=f) == [5]
    assert f == ["GitHub issue states not read (no owner/repo for this backlog)"]


def test_open_now_quiet_without_list(monkeypatch):
    gh(monkeypatch, SimpleNamespace(returncode=1, stdout="", stderr=""))
    assert bt.open_now("o/r", [5], Path(".")) == [5]


def test_status_names_failed_recheck_once(bk, capsys, monkeypatch):
    seed(bk, [shipped("B1", [1], ["PIX-1"]), shipped("B2", [2], ["PIX-2"])])
    def boom(a):
        raise RuntimeError("down")
    monkeypatch.setattr(_backlog_base, "_acli", boom)
    rc, out = cli(capsys, "status")
    lines = [ln for ln in out.splitlines() if ln.startswith("re-check failed: ")]
    assert lines == ["re-check failed: Jira issue states not read (down); their markers stay as last read"]
    assert "OPEN PIX-1" in out and "OPEN PIX-2" in out


def out_entry(n=812, reason="not planned (in progress: worktree 812-x)"):
    return {"number": n, "title": "t", "reason": reason}


def test_status_drops_done_marker_and_gone_worktree(bk, capsys, monkeypatch):
    gh_open(monkeypatch)
    seed(bk, [shipped("B1", [1], ["PIX-1"])], [out_entry()])
    monkeypatch.setattr(_backlog_base, "_acli", lambda a: [{"key": "PIX-1"}])
    monkeypatch.setenv(HITS_OFF, "1")
    monkeypatch.setattr(backlog_in_progress, "hits", lambda items, jira, root: ({}, []))
    rc, out = cli(capsys, "status")
    assert "OPEN PIX-1" not in out and "in progress" not in out and "re-check failed" not in out


def test_in_progress_label_updated(bk, monkeypatch):
    gh_open(monkeypatch)
    seed(bk, [], [out_entry()])
    monkeypatch.setenv(HITS_OFF, "1")
    monkeypatch.setattr(backlog_in_progress, "hits",
                        lambda items, jira, root: ({812: [{"kind": "branch", "name": "812-y"}]}, []))
    bl.refresh_open(bk.root)
    assert load(bk)["outside"][0]["reason"] == "not planned (in progress: branch 812-y)"


def test_in_progress_own_branch_ignored(bk, monkeypatch):
    gh_open(monkeypatch)
    seed(bk, [{"id": "B3", "topic": "t", "issues": [3], "files": [], "depends": [], "decisions": [],
               "state": "running", "branch": "superlite/b3-x"}], [out_entry()])
    monkeypatch.setenv(HITS_OFF, "1")
    monkeypatch.setattr(backlog_in_progress, "hits",
                        lambda items, jira, root: ({812: [{"kind": "branch", "name": "superlite/b3-x"}]}, []))
    bl.refresh_open(bk.root)
    assert load(bk)["outside"] == []


def test_in_progress_read_failure_keeps_entry(bk, monkeypatch):
    gh_open(monkeypatch)
    seed(bk, [], [out_entry()])
    monkeypatch.setenv(HITS_OFF, "1")
    msg = "in progress: worktrees and branches not read (git exit 128)"
    monkeypatch.setattr(backlog_in_progress, "hits", lambda items, jira, root: ({}, [msg]))
    f = []
    bl.refresh_open(bk.root, f)
    assert f == ["worktrees and branches not read (git exit 128)"]
    assert load(bk)["outside"] == [out_entry()]


def test_in_progress_gate_off(bk, monkeypatch):
    seed(bk, [], [out_entry()])
    monkeypatch.setenv(HITS_OFF, "0")
    def never(*a):
        raise AssertionError("hits called")
    monkeypatch.setattr(backlog_in_progress, "hits", never)
    bl.refresh_open(bk.root)
    assert load(bk)["outside"] == [out_entry()]


def test_not_own():
    hits = [{"kind": "branch", "name": "superlite/b3-x"}, {"kind": "worktree", "name": "/w/o", "branch": "fix/812"}]
    assert backlog_intake.not_own(hits, [{"branch": "superlite/b3-x", "worktree": "/w/b3"}]) == [hits[1]]


def test_split_shipped_unchanged():
    t = [{"number": 7, "title": "x", "busy": [{"kind": "branch", "name": "superlite/b3-x"}]}]
    kept, dropped, lines = backlog_intake.split_shipped(t, [{"branch": "superlite/b3-x"}], {}, [])
    assert [i["number"] for i in kept] == [7] and dropped == []


def test_in_progress_jira_failure_keeps_entry(bk, monkeypatch):
    entry = out_entry("PIX-9", "not planned (in progress: Jira status In Progress)")
    seed(bk, [], [entry])
    monkeypatch.setenv(HITS_OFF, "1")
    monkeypatch.setattr(_backlog_base, "_acli", lambda a: [])
    msg = "in progress: Jira status not read (down); worktrees and branches still checked"
    monkeypatch.setattr(backlog_in_progress, "hits", lambda items, jira, root: ({}, [msg]))
    f = []
    bl.refresh_open(bk.root, f)
    assert f == ["Jira status not read (down)"]
    assert load(bk)["outside"] == [entry]
