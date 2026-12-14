"""Backlog status, sync, cleanup and cost hooks."""
from __future__ import annotations

import argparse
import json
import os
import pytest
import re
import shlex
import subprocess
import sys
import types
from pathlib import Path
from typing import Any, NamedTuple

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from backlog_fixtures import APPROVED, batch as b, batch, Q
from helpers import SCRIPTS
from helpers.backlog import BATCH, bk, backlog_run_bk as bk_cleanup, bl, bs, cli, get, load, put, run

from unit.backlog_support import (
    C, commit, doc, git, incoming, repos, row_next, running, STOPPED, TAIL, tracked, WAIT,
    write_sync_corrections as write, write as write_sync,
)

from superlite.backlog import (
    cli as backlog, base as backlog_base, brief as backlog_brief, run as backlog_run, ship as backlog_ship,
    shipped as backlog_shipped, state as backlog_state, tracker as backlog_tracker,
)
from superlite.fleet import cli as fleet, io as fleet_io
from superlite.gitops import ship_lock, trees
from superlite.metrics import main_cost as metrics_main_cost


# --- backlog_cleanup_488 --------------------------------------------------------------------------------------------

def cfg(root, obj):
    d = Path(root) / ".superlite"; d.mkdir(exist_ok=True)
    (d / "cleanup-cmd.json").write_text(obj if isinstance(obj, str) else json.dumps(obj))


def git_cleanup(cwd, *a):
    subprocess.run(["git", "-C", str(cwd), "-c", "user.email=a@b", "-c", "user.name=n", *a], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    r = tmp_path / "root"; r.mkdir()
    git_cleanup(r, "init", "-q", "-b", "main")
    (r / "f").write_text("x"); git_cleanup(r, "add", "f"); git_cleanup(r, "commit", "-q", "-m", "i")
    wt = tmp_path / "wts" / "b2"
    git_cleanup(r, "worktree", "add", "-q", str(wt), "-b", "superlite/b2-x")
    stops = []
    monkeypatch.setattr(backlog_shipped, "_stop", lambda sd, lead: stops.append(lead))
    return types.SimpleNamespace(root=r, wt=wt, stops=stops, tmp=tmp_path)


def test_cleanup_cmd_missing_bad_json_and_empty(tmp_path, capsys):
    assert backlog_run.cleanup_cmd(tmp_path) is None
    assert capsys.readouterr().err == ""
    cfg(tmp_path, "{nope")
    assert backlog_run.cleanup_cmd(tmp_path) is None
    assert "cleanup-cmd.json ignored: " in capsys.readouterr().err
    for bad in ({"cleanup": ""}, {"cleanup": 3}, [1], {}):
        cfg(tmp_path, bad)
        assert backlog_run.cleanup_cmd(tmp_path) is None
        assert capsys.readouterr().err == 'cleanup-cmd.json ignored: needs a JSON object with a "cleanup" command\n'
    cfg(tmp_path, {"cleanup": "echo hi"})
    assert backlog_run.cleanup_cmd(tmp_path) == "echo hi"


def test_cleanup_without_config_is_none(repo):
    assert backlog_run.project_cleanup(repo.root, repo.wt, "superlite/b1-x", "B1") is None


def test_cleanup_quotes_a_worktree_path_with_spaces(tmp_path, monkeypatch):
    wt = tmp_path / "my wt"; wt.mkdir()
    cfg(tmp_path, {"cleanup": "printf %s {worktree} > out.txt; printf %s \"$SUPERLITE_WORKTREE|$SUPERLITE_BRANCH|$SUPERLITE_BATCH\" > env.txt"})
    assert backlog_run.project_cleanup(tmp_path, wt, "br", "B1") is None
    assert (wt / "out.txt").read_text() == str(wt)
    assert (wt / "env.txt").read_text() == f"{wt}|br|B1"


def test_cleanup_expands_branch_shell_quoted(tmp_path):
    wt = tmp_path / "wt"; wt.mkdir()
    cfg(tmp_path, {"cleanup": "printf %s {branch} > out.txt"})
    assert backlog_run.project_cleanup(tmp_path, wt, "feat x;y", "B1") is None
    assert (wt / "out.txt").read_text() == "feat x;y"


def test_cleanup_runs_nothing_for_an_empty_worktree(tmp_path, monkeypatch):
    cfg(tmp_path, {"cleanup": "printf x > out.txt"})
    monkeypatch.chdir(tmp_path)
    assert backlog_run.project_cleanup(tmp_path, Path(""), "br", "B1") is None
    assert not (tmp_path / "out.txt").exists()


def test_cleanup_failure_and_timeout_lines(tmp_path, monkeypatch):
    wt = tmp_path / "w"; wt.mkdir()
    cfg(tmp_path, {"cleanup": "echo oops; exit 3"})
    assert backlog_run.project_cleanup(tmp_path, wt, "br", "B1") == "B1 project cleanup: exit 3: oops"
    cfg(tmp_path, {"cleanup": "exit 4"})
    assert backlog_run.project_cleanup(tmp_path, wt, "br", "B1") == "B1 project cleanup: exit 4"
    monkeypatch.setattr(backlog_shipped, "CLEANUP_TIMEOUT", 1)
    cfg(tmp_path, {"cleanup": "sleep 5"})
    assert backlog_run.project_cleanup(tmp_path, wt, "br", "B1") == "B1 project cleanup: timed out after 1 s"


def B2(repo, **kw):
    return {"id": "B2", "worktree": str(repo.wt), "branch": "superlite/b2-x", **kw}


def test_drop_worktree_removes_a_clean_one_and_its_merged_branch(repo):
    assert backlog_run.drop_worktree(repo.root, B2(repo)) == [f"B2 worktree {repo.wt} removed, branch superlite/b2-x deleted"]
    assert not repo.wt.exists()


def test_drop_worktree_keeps_uncommitted_work(repo):
    (repo.wt / "new.txt").write_text("u")
    out = backlog_run.drop_worktree(repo.root, B2(repo))
    assert len(out) == 1 and out[0].startswith(f"B2 worktree {repo.wt} kept: ")
    assert repo.wt.is_dir()


def test_drop_worktree_keeps_an_unmerged_branch(repo):
    (repo.wt / "c.txt").write_text("c"); git_cleanup(repo.wt, "add", "c.txt"); git_cleanup(repo.wt, "commit", "-q", "-m", "c")
    assert backlog_run.drop_worktree(repo.root, B2(repo)) == [f"B2 worktree {repo.wt} removed, branch superlite/b2-x kept (not merged)"]


def test_drop_worktree_refuses_the_main_root(repo):
    b = {"id": "B2", "worktree": str(repo.root), "branch": "main"}
    assert backlog_run.drop_worktree(repo.root, b) == [f"B2 worktree {repo.root} kept: it is the main checkout"]
    assert repo.root.is_dir()


def test_drop_worktree_nothing_to_do(repo):
    assert backlog_run.drop_worktree(repo.root, {"id": "B2"}) == []
    assert backlog_run.drop_worktree(repo.root, {"id": "B2", "worktree": str(repo.tmp / "gone")}) == []


def test_drop_worktree_stops_the_lead_and_runs_the_cleanup_first(repo):
    cfg(repo.root, {"cleanup": "printf x > {worktree}/../ran.txt"})
    out = backlog_run.drop_worktree(repo.root, B2(repo, lead="W9"))
    assert repo.stops == ["W9"]
    assert (repo.wt.parent / "ran.txt").read_text() == "x"
    assert out[-1].startswith(f"B2 worktree {repo.wt} removed")


def test_shipped_runs_the_cleanup_unless_cleaned(repo, monkeypatch):
    calls = []
    monkeypatch.setattr(backlog_shipped, "_run", lambda cmd, cwd, timeout=None: calls.append(cmd) or (0, ""))
    sd = repo.root / ".superlite"
    cfg(repo.root, {"cleanup": "printf x > ran.txt; echo bad; exit 2"})
    from superlite.backlog import state as bs
    p = bs.path(repo.root)
    bs.update(p, lambda d: d["batches"].append({"id": "B2", "state": "running", "issues": [2], "files": []}))
    b = {"id": "B2", "lead": "W1", "worktree": str(repo.wt), "branch": "superlite/b2-x", "open_issues": [5]}
    out = backlog_run._shipped(p, sd, repo.root, b, repo.wt)
    assert (repo.wt / "ran.txt").exists()
    assert out[-1] == "B2 project cleanup: exit 2: bad"
    assert out.index("B2 OPEN #5") < len(out) - 1
    (repo.wt / "ran.txt").unlink()
    out = backlog_run._shipped(p, sd, repo.root, {**b, "cleaned": True}, repo.wt)
    assert not (repo.wt / "ran.txt").exists()
    assert not any("project cleanup" in x for x in out)


# --- backlog_cleanup_589 --------------------------------------------------------------------------------------------
# #589: git-only cleanup, owed cleanups, start check.

def git_cleanup_589(cwd, *a):
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.email=a@b", "-c", "user.name=n", *a], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo_cleanup(tmp_path):
    r = tmp_path / "root"; r.mkdir()
    git_cleanup_589(r, "init", "-q", "-b", "main")
    (r / "f").write_text("x"); git_cleanup_589(r, "add", "f"); git_cleanup_589(r, "commit", "-q", "-m", "i")
    wt = tmp_path / "wts" / "b1"
    git_cleanup_589(r, "worktree", "add", "-q", str(wt), "-b", "superlite/b1")
    return types.SimpleNamespace(root=r, wt=wt)


def unmerged(repo):
    (repo.wt / "g").write_text("y"); git_cleanup_589(repo.wt, "add", "g"); git_cleanup_589(repo.wt, "commit", "-q", "-m", "g")


def test_clean_removal_deletes_the_branch(repo_cleanup):
    assert backlog_run.remove_worktree(repo_cleanup.root, repo_cleanup.wt, "superlite/b1", "B1") == [f"B1 worktree {repo_cleanup.wt} removed, branch superlite/b1 deleted"]


def test_pr_head_branch_is_force_deleted(repo_cleanup):
    unmerged(repo_cleanup); head = git_cleanup_589(repo_cleanup.wt, "rev-parse", "superlite/b1")
    assert backlog_run.remove_worktree(repo_cleanup.root, repo_cleanup.wt, "superlite/b1", "B1", head) == [f"B1 worktree {repo_cleanup.wt} removed, branch superlite/b1 deleted (PR head)"]
    assert git_cleanup_589(repo_cleanup.root, "branch", "--list", "superlite/b1") == ""


def test_unmerged_branch_kept_without_head(repo_cleanup, monkeypatch):
    unmerged(repo_cleanup)
    calls = []
    real = backlog_run._run
    monkeypatch.setattr(backlog_shipped, "_run", lambda cmd, cwd: calls.append(cmd) or real(cmd, cwd))
    assert backlog_run.remove_worktree(repo_cleanup.root, repo_cleanup.wt, "superlite/b1", "B1") == [f"B1 worktree {repo_cleanup.wt} removed, branch superlite/b1 kept (not merged)"]
    assert not any("-D" in c for c in calls)
    assert git_cleanup_589(repo_cleanup.root, "branch", "--list", "superlite/b1") != ""


def test_other_head_keeps_the_branch(repo_cleanup):
    unmerged(repo_cleanup)
    assert backlog_run.remove_worktree(repo_cleanup.root, repo_cleanup.wt, "superlite/b1", "B1", "0" * 40)[0].endswith("kept (not merged)")


def test_remove_failure_keeps_gits_error_line(tmp_path, monkeypatch):
    wt = tmp_path / "w"; wt.mkdir()
    monkeypatch.setattr(backlog_shipped, "_run", lambda cmd, cwd: (128, "hint: x\nfatal: x\nmore"))
    assert backlog_run.remove_worktree(tmp_path, wt, "superlite/b1", "B1") == [f"B1 worktree {wt} kept: fatal: x"]


def shipped_setup(bk, tmp_path):
    wt = tmp_path / "wt1"; wt.mkdir()
    put(bk, b("B1", ["a.py"], "running", lead=None, worktree=str(wt), branch="superlite/b1", cleaned=True))
    return wt


def test_done_path_never_runs_maxapp(bk_cleanup, tmp_path, monkeypatch):
    wt = shipped_setup(bk_cleanup, tmp_path)
    calls = []
    monkeypatch.setattr(backlog_shipped, "_run", lambda cmd, cwd: calls.append(cmd) or (0, ""))
    out = backlog_run._shipped(backlog_state.path(bk_cleanup.root), bk_cleanup.sd, bk_cleanup.root, get(bk_cleanup, "B1"), wt, push=False)
    assert not any(c[0] == "maxapp" for c in calls)
    assert calls[0][:3] == ["git", "worktree", "remove"]
    assert out[-1] == f"B1 worktree {wt} removed, branch superlite/b1 deleted"
    assert "cleanup_owed" not in get(bk_cleanup, "B1")


def test_done_path_passes_head(bk_cleanup, tmp_path, monkeypatch):
    wt = shipped_setup(bk_cleanup, tmp_path)
    def fake(cmd, cwd):
        if cmd[:3] == ["git", "branch", "-d"]:
            return 1, "not fully merged"
        if cmd[:2] == ["git", "rev-parse"]:
            return 0, "abc"
        return 0, ""
    monkeypatch.setattr(backlog_shipped, "_run", fake)
    out = backlog_run._shipped(backlog_state.path(bk_cleanup.root), bk_cleanup.sd, bk_cleanup.root, get(bk_cleanup, "B1"), wt, push=False, head="abc")
    assert out[-1].endswith("deleted (PR head)")


def test_cleanup_line_carries_git_error(bk_cleanup, tmp_path, monkeypatch):
    wt = shipped_setup(bk_cleanup, tmp_path)
    monkeypatch.setattr(backlog_shipped, "_run", lambda cmd, cwd: (1, "fatal: this operation must be run in a work tree\nmaxapp: worktree remove failed"))
    out = backlog_run._shipped(backlog_state.path(bk_cleanup.root), bk_cleanup.sd, bk_cleanup.root, get(bk_cleanup, "B1"), wt)
    line = "B1 cleanup: maxapp: worktree remove failed: fatal: this operation must be run in a work tree"
    assert out[-1] == line
    assert get(bk_cleanup, "B1")["cleanup_owed"] == line


def test_cleanup_line_names_the_bare_cause(bk_cleanup, tmp_path, monkeypatch):
    wt = shipped_setup(bk_cleanup, tmp_path)
    monkeypatch.setattr(backlog_shipped, "_run", lambda cmd, cwd: (1, "maxapp: failed"))
    monkeypatch.setitem(sys.modules, "superlite.workflow.worktree", types.SimpleNamespace(bare_flag=lambda s: "core.bare=true in /r/.git/config"))
    out = backlog_run._shipped(backlog_state.path(bk_cleanup.root), bk_cleanup.sd, bk_cleanup.root, get(bk_cleanup, "B1"), wt)
    assert out[-1] == "B1 cleanup: maxapp: failed; cause: core.bare=true in /r/.git/config"


def test_clean_cleanup_pops_the_owed_record(bk_cleanup, tmp_path, monkeypatch):
    wt = shipped_setup(bk_cleanup, tmp_path)
    backlog_state.update(backlog_state.path(bk_cleanup.root), lambda d: backlog_state.batch(d, "B1").__setitem__("cleanup_owed", "old"))
    monkeypatch.setattr(backlog_shipped, "_run", lambda cmd, cwd: (0, "ok"))
    backlog_run._shipped(backlog_state.path(bk_cleanup.root), bk_cleanup.sd, bk_cleanup.root, get(bk_cleanup, "B1"), wt)
    assert "cleanup_owed" not in get(bk_cleanup, "B1")


def test_status_shows_owed_cleanup(tmp_path):
    wt = tmp_path / "wt"; wt.mkdir()
    gone = tmp_path / "gone"
    d = {"repo": "o/r", "approved_ship": APPROVED, "round": ["B2"], "batches": [
        b("B1", ["a"], "shipped", worktree=str(wt), cleanup_owed="B1 cleanup: boom"),
        b("B3", ["c"], "shipped", worktree=str(gone), cleanup_owed="B3 cleanup: boom"),
        b("B2", ["b"], "planned")]}
    lines = backlog_state.status_lines(d)
    row = [x for x in lines if x.startswith("B1 |")]
    assert len(row) == 1 and row[0].endswith("cleanup owed")
    i = lines.index(row[0])
    assert f"cleanup owed: B1 {wt}: B1 cleanup: boom; fix it, then maxapp ship -C {wt}" in lines
    assert not any(x.startswith("B3 |") or x.startswith("cleanup owed: B3") for x in lines)
    assert any(x.startswith("B2 |") for x in lines) and i


class BareCheckout(Exception):
    pass


def fake_wt(monkeypatch, ensure, bare=""):
    ns = types.SimpleNamespace(ensure=ensure, BareCheckout=BareCheckout, Taken=type("Taken", (Exception,), {}),
                               BadBranch=type("BadBranch", (Exception,), {}), PARENT=".claude/worktrees", bare_flag=lambda s: bare)
    monkeypatch.setitem(sys.modules, "superlite.workflow.worktree", ns)


def test_start_blocks_on_bare_flag(bk_cleanup, capsys, monkeypatch):
    put(bk_cleanup, b("B1", ["a.py"]), b("B2", ["b.py"]))
    def ensure(topic, start):
        if topic.startswith("b1"):
            raise BareCheckout("core.bare=true in /r/.git/config: fix it")
        wt = Path(start) / ".claude" / "worktrees" / f"superlite-{topic}"; (wt / ".superlite").mkdir(parents=True, exist_ok=True); return wt, "created"
    fake_wt(monkeypatch, ensure)
    rc, out = run(capsys, "start", "B1", "B2")
    assert rc == 2
    assert "BLOCKED: B1 not started: core.bare=true in /r/.git/config: fix it" in out.splitlines()
    assert get(bk_cleanup, "B1")["state"] == "planned" and get(bk_cleanup, "B2")["state"] == "running"


def test_start_blocks_on_root_path(bk_cleanup, capsys, monkeypatch):
    put(bk_cleanup, b("B1", ["a.py"]))
    fake_wt(monkeypatch, lambda topic, start: (Path(start), "no-repo"), bare="core.bare=true in x")
    rc, out = run(capsys, "start", "B1", "--cap", "2")
    assert rc == 2
    assert out.splitlines() == [f"BLOCKED: B1 not started: worktree ensure gave {bk_cleanup.root} (no-repo), not a linked worktree under {bk_cleanup.root}/.claude/worktrees; cause: core.bare=true in x"]
    assert get(bk_cleanup, "B1")["state"] == "planned"


# --- backlog_cost_hooks_680 -----------------------------------------------------------------------------------------

@pytest.fixture
def calls(monkeypatch):
    c = types.SimpleNamespace(rec=[], snap=[], note=[], main=[])
    bc = types.ModuleType("batch_cost")
    bc.record = lambda root, b, end: c.rec.append((Path(root), dict(b), end))
    bc.save_snapshot = lambda root, bid, wt: c.snap.append((Path(root), bid, str(wt)))
    monkeypatch.setitem(sys.modules, "superlite.metrics.cost", bc)
    monkeypatch.setattr(backlog_base, "note_session", lambda root, env=None: c.note.append(Path(root)))
    monkeypatch.setattr(metrics_main_cost, "record_main", lambda root, env=None: c.main.append(Path(root)))
    monkeypatch.setattr(backlog_shipped, "_stop", lambda sd, lead: None)
    return c


def mkroot(tmp_path, *batches):
    root = tmp_path / "root"; (root / ".superlite").mkdir(parents=True)
    p = backlog_state.path(root)
    p.write_text(json.dumps({"repo": "", "batches": list(batches)}))
    return root, p


def merge_ctx(root, wt, bid="B1", main=False):
    return {"batch": {"id": bid, "issues": []}, "wt": wt, "root": root, "sd": root / ".superlite", "repo": "", "lock": root / "lock", "pre": [], "main": main}


def merge_env(monkeypatch, tmp_path, rc, seen=None):
    wt = tmp_path / "wt"; wt.mkdir()
    monkeypatch.setattr(backlog_shipped, "project_cleanup", lambda *a, **k: None)
    monkeypatch.setattr(ship_lock, "release", lambda *a, **k: None)
    monkeypatch.setattr(backlog_ship, "close_jira", lambda *a, **k: [])
    monkeypatch.setattr(backlog_ship, "open_issues", lambda *a, **k: [])

    def fake(cmd, cwd, timeout=None):
        if seen is not None:
            seen.append(seen_path.exists())
        return rc, "merged #5" if rc == 0 else "red"
    seen_path = None
    monkeypatch.setattr(backlog_ship, "_run", fake)
    return wt


def args():
    return types.SimpleNamespace(title="t", body_file=None)


def test_merge_saves_snapshot_before_ship(tmp_path, monkeypatch, calls):
    root, _ = mkroot(tmp_path, {"id": "B1", "state": "running", "issues": []})
    snap = root / ".superlite" / "backlog" / "B1.snapshot.json"
    seen = []
    wt = tmp_path / "wt"; wt.mkdir()
    monkeypatch.setattr(backlog_shipped, "project_cleanup", lambda *a, **k: None)
    sys.modules["superlite.metrics.cost"].save_snapshot = lambda r, bid, w: (snap.parent.mkdir(parents=True, exist_ok=True), snap.write_text("{}"))
    monkeypatch.setattr(backlog_ship, "_run", lambda cmd, cwd, timeout=None: (seen.append(snap.exists()) or (3, "red")))
    backlog_ship._merge(args(), merge_ctx(root, wt))
    assert seen == [True]


def test_red_counts_ship_reds(tmp_path, monkeypatch, calls):
    root, p = mkroot(tmp_path, {"id": "B1", "state": "running", "issues": []})
    wt = merge_env(monkeypatch, tmp_path, 3)
    for _ in range(2):
        ctx = merge_ctx(root, wt)
        ctx["batch"] = backlog_state.batch(backlog_state.load(p), "B1")
        backlog_ship._merge(args(), ctx)
    assert backlog_state.batch(backlog_state.load(p), "B1")["ship_reds"] == 2
    assert calls.snap == [(root, "B1", str(wt))] * 2


def test_red_counts_on_main_path(tmp_path, monkeypatch, calls):
    root, p = mkroot(tmp_path, {"id": "B1", "state": "running", "issues": []})
    wt = merge_env(monkeypatch, tmp_path, 3)
    backlog_ship._merge(args(), merge_ctx(root, wt, main=True))
    assert backlog_state.batch(backlog_state.load(p), "B1")["ship_reds"] == 1


def test_snapshot_failure_keeps_merge(tmp_path, monkeypatch, calls):
    root, _ = mkroot(tmp_path, {"id": "B1", "state": "running", "issues": []})
    wt = merge_env(monkeypatch, tmp_path, 3)
    def boom(*a):
        raise RuntimeError("x")
    sys.modules["superlite.metrics.cost"].save_snapshot = boom
    assert backlog_ship._merge(args(), merge_ctx(root, wt)) == 6


def shipped(tmp_path, monkeypatch, calls, **extra):
    wt = tmp_path / "wt"
    root, p = mkroot(tmp_path, {"id": "B1", "state": "running", "lead": "W1", "issues": [], **extra})
    order = []
    sys.modules["superlite.metrics.cost"].record = lambda r, b, end: (order.append(("record", end, wt.exists())), calls.rec.append((r, b, end)))
    b = backlog_state.batch(backlog_state.load(p), "B1")
    wt.mkdir()
    monkeypatch.setattr(backlog_shipped, "project_cleanup", lambda *a, **k: None)
    monkeypatch.setattr(backlog_shipped, "_run", lambda cmd, cwd, **k: (order.append(("ship", wt.exists())) or (0, "")), raising=False)
    out = backlog_run._shipped(p, root / ".superlite", root, b, wt)
    return calls, order, out


def test_shipped_records_before_cleanup(tmp_path, monkeypatch, calls):
    c, order, _ = shipped(tmp_path, monkeypatch, calls)
    assert [r[2] for r in c.rec] == ["shipped"]
    assert order[0] == ("record", "shipped", True)
    assert [o for o in order if o[0] == "ship"] == [] or order.index(("record", "shipped", True)) == 0


def test_no_change_records_no_change(tmp_path, monkeypatch, calls):
    c, _, _ = shipped(tmp_path, monkeypatch, calls, no_change="nothing to do")
    assert [r[2] for r in c.rec] == ["no-change"]


def test_park_records_parked(tmp_path, monkeypatch, calls):
    root, p = mkroot(tmp_path, {"id": "B1", "state": "running", "lead": "W1", "issues": []})
    out = []
    b = backlog_state.batch(backlog_state.load(p), "B1")
    backlog_run._park(p, root / ".superlite", "", b, "stuck", out)
    assert [(r[0], r[2], r[1]["state"], r[1]["reason"]) for r in calls.rec] == [(root, "parked", "parked", "stuck")]
    assert out == ["B1 parked: stuck"]


def test_round_lead_parked_records_parked(tmp_path, monkeypatch, calls):
    root, p = mkroot(tmp_path, {"id": "B1", "state": "parked", "lead": "W1", "agent": "a1", "reason": "why", "issues": []})
    monkeypatch.setattr(backlog_run.fleet.hc if hasattr(backlog_run, "fleet") else fleet.hc, "agent_states", lambda: {"a1": 1})
    out = backlog_run._round(root, root / ".superlite", p, {})
    assert [(r[2], r[1]["id"]) for r in calls.rec] == [("parked", "B1")]
    assert out == ["B1 parked: why"]


def test_record_failure_keeps_output(tmp_path, monkeypatch, calls):
    def boom(*a):
        raise RuntimeError("x")
    c, _, good = shipped(tmp_path / "a", monkeypatch, calls) if False else (None, None, None)
    (tmp_path / "a").mkdir(); (tmp_path / "b").mkdir()
    _, _, base = shipped(tmp_path / "a", monkeypatch, calls)
    sys.modules["superlite.metrics.cost"].record = boom
    _, _, out = shipped(tmp_path / "b", monkeypatch, calls)
    norm = lambda o, d: [x.replace(str(d), "D") for x in o]
    assert norm(out, tmp_path / "b") == norm(base, tmp_path / "a")
    root, p = mkroot(tmp_path / "b" / "c" if False else tmp_path / "pk", {"id": "B1", "state": "running", "lead": "W1", "issues": []}) if (tmp_path / "pk").mkdir() is None else (None, None)
    o = []
    backlog_run._park(p, root / ".superlite", "", backlog_state.batch(backlog_state.load(p), "B1"), "stuck", o)
    assert o == ["B1 parked: stuck"]


def test_run_end_records_main(tmp_path, monkeypatch, calls):
    root, p = mkroot(tmp_path, {"id": "B1", "state": "shipped", "issues": []})
    from superlite.fleet import state as fleet_state
    monkeypatch.setattr(fleet_state, "is_on", lambda sd: False)
    assert backlog_run.run_end(root, root / ".superlite", p) == []
    assert calls.main == []
    monkeypatch.setattr(fleet_state, "is_on", lambda sd: True)
    monkeypatch.setattr(fleet_state, "load", lambda sd: {"workers": {}})
    backlog_run.run_end(root, root / ".superlite", p)
    assert calls.main == [root]


# --- backlog_status_1377 --------------------------------------------------------------------------------------------
# backlog status shows only markers that hold now (#1377): header counts, answered questions, undone count.

QUESTION = "lead W2 stopped with question.json: run sl backlog wait"
STILL = "lead W2 wrote question.json, still running: sl backlog wait"
UNDONE = "marks a step done"


def question(wt, body, mtime_s=2.0):
    q = wt / ".superlite" / "question.json"
    q.parent.mkdir(parents=True, exist_ok=True)
    q.write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf-8")
    os.utime(q, (mtime_s, mtime_s))


@pytest.fixture
def stops(monkeypatch):
    state = {"rec": None, "bg": False}
    monkeypatch.setattr(fleet_io, "latest_stop", lambda sd, wid, after_ms, stops=None: state["rec"])
    monkeypatch.setattr(fleet_io, "waiting_bg", lambda rec: state["bg"])
    return state


def lines_for(tmp_path, **kw):
    return backlog_state.status_lines(doc([running(worktree=str(tmp_path), **kw)]), sd=tmp_path)


def test_header_needs_decision_apart():
    head = backlog_state.status_lines(doc([b("B1", ["a.py"], "needs_decision")]))[0]
    assert head.startswith("backlog o/r: 1 batches, 0 running, 1 needs_decision, 0 shipped, ship approved (")


def test_header_parked_apart():
    rows = [b("B1", ["a.py"], "running"), b("B2", ["b.py"], "parked"), b("B3", ["c.py"], "parked"), b("B4", ["d.py"], "shipped")]
    head = backlog_state.status_lines(doc(rows))[0]
    assert "4 batches, 1 running, 2 parked, 1 shipped," in head and "needs_decision" not in head


Q_BACKLOG_STATUS = {"questions": [{"question": "Ship?"}]}


def test_answered_question_not_shown(tmp_path, stops):
    question(tmp_path, Q_BACKLOG_STATUS)
    assert row_next(lines_for(tmp_path, answers={"Ship?": "Yes"})) == WAIT
    stops["rec"] = {"t": 3000}
    assert row_next(lines_for(tmp_path, answers={"Ship?": "Yes"})) == STOPPED


def test_question_without_stop_still_running(tmp_path, stops):
    question(tmp_path, Q_BACKLOG_STATUS)
    assert row_next(lines_for(tmp_path)) == STILL
    stops["rec"], stops["bg"] = {"t": 3000}, True
    assert row_next(lines_for(tmp_path)) == STILL


def test_question_with_stop_record(tmp_path, stops):
    question(tmp_path, Q_BACKLOG_STATUS)
    stops["rec"] = {"t": 3000}
    assert row_next(lines_for(tmp_path)) == QUESTION


def test_partly_answered_is_unanswered(tmp_path, stops):
    question(tmp_path, {"questions": [{"question": "A?"}, {"question": "B?"}]})
    stops["rec"] = {"t": 3000}
    assert row_next(lines_for(tmp_path, answers={"A?": "x"})) == QUESTION


@pytest.mark.parametrize("body", ["not json", "{}"])
def test_unreadable_question_is_unanswered(tmp_path, stops, body):
    question(tmp_path, body)
    stops["rec"] = {"t": 3000}
    assert row_next(lines_for(tmp_path)) == QUESTION


def shipped_backlog_status(bid, undone, **kw):
    return b(bid, ["s.py"], "shipped", version="1.5.9", undone=undone, **kw)


def test_undone_count_skips_done_and_filed():
    lines = backlog_state.status_lines(doc([shipped_backlog_status("B3", ["a", "b", "c"], undone_done=["a"], filed={"d2": "#12"})]))
    assert next(x for x in lines if x.startswith("B3 | ")).endswith("| 1.5.9 undone=1")
    assert f"undone: B3.d3: sl backlog owed --done <id> {UNDONE}" in lines


def test_undone_all_done_no_marker():
    lines = backlog_state.status_lines(doc([shipped_backlog_status("B3", ["a"], undone_done=["a"])]))
    assert "undone=" not in next(x for x in lines if x.startswith("B3 | "))
    assert not [x for x in lines if x.startswith("undone:")]


def test_undone_line_caps_ids():
    lines = backlog_state.status_lines(doc([shipped_backlog_status("B3", list("wxyz")), shipped_backlog_status("B4", list("abc"))]))
    assert "undone: B3.d1 B3.d2 B3.d3 B3.d4 B4.d1 (+2 more): sl backlog owed --done <id> marks a step done" in lines


def test_undone_line_all_skips_earlier_round_ids():
    lines = backlog_state.status_lines(doc([shipped_backlog_status("B3", ["a"]), shipped_backlog_status("B4", ["b"])], round=["B4"]), all_=True)
    assert next(x for x in lines if x.startswith("B3 | ")).endswith("| 1.5.9 undone=1")
    assert f"undone: B4.d1: sl backlog owed --done <id> {UNDONE}" in lines
    assert not [x for x in lines if x.startswith("undone:") and "B3.d1" in x]


# --- backlog_status_b86 ---------------------------------------------------------------------------------------------

CAP = "not planned (cap)"


def test_left_out_skips_issues_in_batches():
    d = {"outside": [{"number": 5, "title": "t", "reason": CAP}], "batches": [batch("B5", ["a.py"], state="shipped")]}
    assert backlog_state.left_out_lines(d) == []


def test_rounds_and_keys_and_cap_hint():
    d = {"max_batches": 4, "batches": [], "outside": [{"number": 2, "reason": CAP, "rounds": 3}, {"number": 3, "reason": CAP},
                                                   {"number": "PIX-4", "reason": "not planned (triage: needs design)"}]}
    assert backlog_state.left_out_lines(d) == [f"{CAP}: #2 (3 rounds) #3", "not planned (triage: needs design): PIX-4",
                                    "cap: a plan round holds at most 4 batches (sl backlog plan --max-batches N raises it, up to 20); capped issues rank first in the next round"]


def test_cap_hint_defaults_to_7():
    for extra in ({}, {"max_batches": True}):
        d = {**extra, "batches": [], "outside": [{"number": 2, "reason": CAP}]}
        assert "at most 7 batches" in backlog_state.left_out_lines(d)[-1]


def test_rounds_bool_or_one_not_shown():
    for r in (True, 1):
        assert backlog_state.left_out_lines({"outside": [{"number": 2, "reason": CAP, "rounds": r}]})[0] == f"{CAP}: #2"


def test_triage_cap_hint():
    d = {"outside": [{"number": 2, "reason": "not triaged (200 cap)"}, {"number": 3, "reason": "not triaged (200 cap)"}]}
    assert backlog_state.left_out_lines(d) == ["not triaged (200 cap): #2 #3",
                                    "cap: a plan round triages only the first 200 open issues; the rest rank first in the next round"]


def test_status_row_jira_keys():
    d = {"batches": [batch("B1", ["a.py"], state="shipped", issues=["PIX-1"], version="1.0", open_issues=["PIX-1"])], "outside": []}
    out = "\n".join(backlog_state.status_lines(d))
    assert "| PIX-1 |" in out and "1.0 OPEN PIX-1" in out


def test_worker_reason_text_does_not_trigger_cap_hints():
    d = {"outside": [{"number": 2, "reason": "not planned (triage: see planned (cap) and not triaged (x cap))"}]}
    assert backlog_state.left_out_lines(d) == ["not planned (triage: see planned (cap) and not triaged (x cap)): #2"]


def test_skip_issue_refusal_drops_hash_for_jira_key():
    import pytest
    d = {"batches": [batch("B1", ["a.py"], state="running", issues=["PIX-2"])], "outside": [], "skipped": []}
    with pytest.raises(ValueError) as e:
        backlog_state.skip_issue(d, "PIX-2")
    assert str(e.value).startswith("PIX-2 is in B1") and "#" not in str(e.value)


def test_triage_cap_hint_uses_k_once_per_k():
    d = {"outside": [{"number": 2, "reason": "not triaged (2 cap)"}, {"number": 3, "reason": "not triaged (2 cap)"}]}
    assert [x for x in backlog_state.left_out_lines(d) if x.startswith("cap:")] == [
        "cap: a plan round triages only the first 2 open issues; the rest rank first in the next round"]


# --- backlog_status_brief_672 ---------------------------------------------------------------------------------------
# #672: status names a low disk and the simulators a shipped batch still owes; the lead brief names simulators.txt.

GB = 1024 ** 3


class Usage(NamedTuple):
    total: int
    used: int
    free: int


U1 = "4F1A2B3C-0000-4000-8000-00000000000A"
U2 = "5B2C3D4E-0000-4000-8000-00000000000B"


def _levels(monkeypatch, free_gb, floor="20", warn="50"):
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_GB", floor)
    monkeypatch.setenv("SUPERLITE_DISK_WARN_GB", warn)
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(backlog.shutil, "disk_usage", lambda p: Usage(0, 0, int(free_gb * GB)))
    if not hasattr(trees, "disk_levels"):
        def fake_levels():
            import os
            return float(os.environ["SUPERLITE_DISK_FLOOR_GB"]), float(os.environ["SUPERLITE_DISK_WARN_GB"])
        monkeypatch.setattr(trees, "disk_levels", fake_levels, raising=False)
    if not hasattr(backlog_run, "simulators_owed_line"):
        def fake_line(bid, owed):
            return f"{bid} simulators owed: " + ", ".join(f"{o['sim']} ({o['why']})" for o in owed) + \
                "; release each with simlock release <lease id> (run:<id>: simlock release --run <id>; sl-check-watchOS- or sl-check-visionOS-: ~/github/max-core/tools/simctl-watch delete <name>; another device: xcrun simctl delete <udid>), then sl backlog status"
        monkeypatch.setattr(backlog_shipped, "simulators_owed_line", fake_line, raising=False)


def test_machine_line_below_warn(monkeypatch, tmp_path):
    _levels(monkeypatch, 41.2)
    assert backlog.machine_line(tmp_path) == "machine: 41.2 GB free disk, below the 50 GB warn level"


def test_machine_line_below_floor(monkeypatch, tmp_path):
    _levels(monkeypatch, 12.0)
    assert backlog.machine_line(tmp_path) == \
        "machine: 12.0 GB free disk, below the 20 GB floor (sl backlog start starts no lead)"


def test_machine_line_levels_off(monkeypatch, tmp_path):
    _levels(monkeypatch, 12.0, floor="0", warn="0")
    assert backlog.machine_line(tmp_path) == "machine: 12.0 GB free disk"


def _status(monkeypatch, tmp_path, capsys, batches):
    monkeypatch.setattr(backlog_base, "_root", lambda: tmp_path)
    monkeypatch.setattr(backlog, "refresh_open", lambda r, failed=None: {})
    backlog_state.update(backlog_state.path(tmp_path), lambda d: d["batches"].extend(batches))
    assert backlog.cmd_status(argparse.Namespace(all=False)) == 0
    return capsys.readouterr().out.splitlines()


def _shipped(bid, owed=None):
    b = {"id": bid, "state": "shipped", "issues": [1], "topic": "t", "files": []}
    if owed is not None:
        b["simulators_owed"] = owed
    return b


def test_status_low_disk_without_open_batch(monkeypatch, tmp_path, capsys):
    _levels(monkeypatch, 41.2)
    lines = _status(monkeypatch, tmp_path, capsys, [_shipped("B1")])
    assert lines[-1] == "next: sl backlog plan"
    assert lines[-2] == "machine: 41.2 GB free disk, below the 50 GB warn level"


def test_status_no_machine_line_with_enough_disk(monkeypatch, tmp_path, capsys):
    _levels(monkeypatch, 90.0)
    lines = _status(monkeypatch, tmp_path, capsys, [_shipped("B1")])
    assert not any(x.startswith("machine: ") for x in lines)


def _owed(*sims):
    return [{"sim": s, "why": "delete failed"} for s in sims]


def test_status_owed_line_and_reread(monkeypatch, tmp_path, capsys):
    _levels(monkeypatch, 90.0)
    calls = []
    monkeypatch.setattr(trees, "present_simulators", lambda s: calls.append(list(s)) or [U2], raising=False)
    lines = _status(monkeypatch, tmp_path, capsys, [_shipped("B7", _owed(U1, U2))])
    assert calls == [[U1, U2]]
    owed = [x for x in lines if "simulators owed" in x]
    assert len(owed) == 1 and owed[0].startswith(f"B7 simulators owed: {U2} (") and U1 not in owed[0]
    assert lines.index(owed[0]) < lines.index("next: sl backlog plan")
    kept = backlog_state.load(backlog_state.path(tmp_path))["batches"][0]
    assert kept["simulators_owed"] == _owed(U2)[0:1]


def test_status_owed_emptied_drops_key(monkeypatch, tmp_path, capsys):
    _levels(monkeypatch, 90.0)
    monkeypatch.setattr(trees, "present_simulators", lambda s: [], raising=False)
    lines = _status(monkeypatch, tmp_path, capsys, [_shipped("B7", _owed(U1))])
    assert not any("simulators owed" in x for x in lines)
    assert "simulators_owed" not in backlog_state.load(backlog_state.path(tmp_path))["batches"][0]


def test_status_owed_kept_when_list_fails(monkeypatch, tmp_path, capsys):
    _levels(monkeypatch, 90.0)
    monkeypatch.setattr(trees, "present_simulators", lambda s: None, raising=False)
    lines = _status(monkeypatch, tmp_path, capsys, [_shipped("B7", _owed(U1, U2))])
    owed = [x for x in lines if "simulators owed" in x]
    assert len(owed) == 1 and U1 in owed[0] and U2 in owed[0]
    assert len(backlog_state.load(backlog_state.path(tmp_path))["batches"][0]["simulators_owed"]) == 2


def test_status_preserves_a_failed_run_release_until_its_request_and_lease_are_gone(monkeypatch, tmp_path, capsys):
    run_id = "slrun-ef9f251c-d683-4fcc-96a1-62133d0afc41"
    owed = [{"sim": f"run:{run_id}", "why": "release failed: FORBIDDEN"}]
    responses = {"--requests": "Request req_1: checker, ios class medium, queued at 1, waiting 2s", "--leases": "[]"}

    def fake_simlock(args):
        assert args[0] == "list"
        return subprocess.CompletedProcess(args, 0, responses[args[1]], "")

    monkeypatch.setattr(trees, "_simlock", fake_simlock)
    _levels(monkeypatch, 90.0)
    lines = _status(monkeypatch, tmp_path, capsys, [_shipped("B7", owed)])
    assert any(f"simulators owed: run:{run_id}" in line for line in lines)
    state = backlog_state.path(tmp_path)
    assert backlog_state.load(state)["batches"][0]["simulators_owed"] == owed

    responses["--requests"] = "No requests are waiting."
    responses["--leases"] = json.dumps([{"id": "lse_active", "runId": run_id}])
    assert backlog.cmd_status(argparse.Namespace(all=False)) == 0
    assert f"simulators owed: run:{run_id}" in capsys.readouterr().out
    assert backlog_state.load(state)["batches"][0]["simulators_owed"] == owed

    responses["--leases"] = "[]"
    assert backlog.cmd_status(argparse.Namespace(all=False)) == 0
    assert "simulators owed" not in capsys.readouterr().out
    assert "simulators_owed" not in backlog_state.load(state)["batches"][0]


def test_status_owed_all_present_does_not_write(monkeypatch, tmp_path, capsys):
    _levels(monkeypatch, 90.0)
    monkeypatch.setattr(trees, "present_simulators", lambda s: [U1, U2], raising=False)
    monkeypatch.setattr(backlog_base, "_root", lambda: tmp_path)
    monkeypatch.setattr(backlog, "refresh_open", lambda r, failed=None: {})
    backlog_state.update(backlog_state.path(tmp_path), lambda d: d["batches"].append(_shipped("B7", _owed(U1, U2))))
    calls = []
    monkeypatch.setattr(backlog_state, "update", lambda *a, **k: calls.append(a))
    assert backlog.cmd_status(argparse.Namespace(all=False)) == 0
    assert "simulators owed" in capsys.readouterr().out
    assert calls == []


def test_status_no_simctl_call_without_owed(monkeypatch, tmp_path, capsys):
    _levels(monkeypatch, 90.0)

    def boom(s):
        raise AssertionError("simctl called")
    monkeypatch.setattr(trees, "present_simulators", boom, raising=False)
    _status(monkeypatch, tmp_path, capsys, [_shipped("B1")])


def test_brief_names_simulators_file():
    b = {"id": "B1", "topic": "t", "issues": [7], "files": ["a.py"], "answers": {}}
    ctx = {"sl": "/x/sl", "backlog_md": "/x/backlog.md", "repo": "o/r", "worktree": "/w/b1",
           "approved": {"by": "AskUserQuestion", "time": "t"}}
    t = backlog_brief.lead_brief(b, ctx)
    assert "/w/b1/.superlite/simulators.txt" in t
    assert "copy this sentence into every worker brief" in t.split("\nSimulators:")[1].split("\n")[0]
    t2 = backlog_brief.lead_brief(b, {k: v for k, v in ctx.items() if k != "worktree"})
    assert ".superlite/simulators.txt of your worktree" in t2


# --- backlog_status_hint_1308 ---------------------------------------------------------------------------------------
# backlog status names a running lead that stopped or wrote question.json (#1308).

def data(**kw):
    row = b("B2", ["b.py"], "running", **{"lead": "W2", "since": 1000, **kw})
    return {**backlog_state.default(), "repo": "o/r", "batches": [row], "approved_ship": APPROVED}


def question_hint(wt, mtime_s):
    q = wt / ".superlite" / "question.json"
    q.parent.mkdir(parents=True, exist_ok=True)
    q.write_text("{}", encoding="utf-8")
    os.utime(q, (mtime_s, mtime_s))
    return q


@pytest.fixture
def stops_hint(monkeypatch):
    """Fake fleet_io stop reads: `rec` is what latest_stop returns (or raises), `calls` lists its arguments."""
    state = {"rec": None, "bg": False, "calls": []}

    def latest(sd, wid, after_ms, stops=None):
        state["calls"].append((sd, wid, after_ms))
        if isinstance(state["rec"], Exception):
            raise state["rec"]
        return state["rec"]

    monkeypatch.setattr(fleet_io, "latest_stop", latest)
    monkeypatch.setattr(fleet_io, "waiting_bg", lambda rec: state["bg"])
    return state


def test_fresh_question_names_lead(tmp_path, stops_hint):
    question_hint(tmp_path, 2.0)
    assert row_next(backlog_state.status_lines(data(worktree=str(tmp_path)))) == "lead W2 wrote question.json, still running: sl backlog wait"


def test_fresh_question_with_stop_record(tmp_path, stops_hint):
    question_hint(tmp_path, 2.0)
    stops_hint["rec"] = {"t": 3000, "agent_id": "W2"}
    assert row_next(backlog_state.status_lines(data(worktree=str(tmp_path)), sd=tmp_path)) == QUESTION


def test_stale_question_ignored(tmp_path, stops_hint):
    question_hint(tmp_path, 0.5)
    assert row_next(backlog_state.status_lines(data(worktree=str(tmp_path)))) == WAIT


def test_stop_record_names_lead(tmp_path, stops_hint):
    stops_hint["rec"] = {"t": 3000, "agent_id": "W2"}
    assert row_next(backlog_state.status_lines(data(worktree=str(tmp_path)), sd=tmp_path)) == STOPPED
    assert stops_hint["calls"] == [(tmp_path, "W2", 1000)]


def test_stop_record_in_metrics_names_lead(tmp_path):
    (tmp_path / "metrics.jsonl").write_text(json.dumps({"ev": "stop", "t": 3000, "agent_id": "W2"}) + "\n", encoding="utf-8")
    assert row_next(backlog_state.status_lines(data(), sd=tmp_path)) == STOPPED
    assert row_next(backlog_state.status_lines(data(since=4000), sd=tmp_path)) == WAIT


def test_background_stop_not_a_stop(tmp_path, stops_hint):
    stops_hint["rec"], stops_hint["bg"] = {"t": 3000, "agent_id": "W2", "bg": True}, True
    assert row_next(backlog_state.status_lines(data(), sd=tmp_path)) == WAIT
    assert len(stops_hint["calls"]) == 1


def test_no_sd_skips_stop_check(stops_hint):
    stops_hint["rec"] = {"t": 3000, "agent_id": "W2"}
    assert row_next(backlog_state.status_lines(data())) == WAIT
    assert stops_hint["calls"] == []


@pytest.mark.parametrize("err", [OSError("gone"), ValueError("bad"), KeyError("workers"), TypeError("t")])
def test_stop_read_error_keeps_wait(tmp_path, stops_hint, err):
    stops_hint["rec"] = err
    assert row_next(backlog_state.status_lines(data(), sd=tmp_path)) == WAIT
    assert len(stops_hint["calls"]) == 1


def test_no_worktree_key(tmp_path, stops_hint, monkeypatch):
    question_hint(tmp_path, 2.0)  # the current folder's question.json is not this batch's
    monkeypatch.chdir(tmp_path)
    d = data()
    assert d["batches"][0].pop("worktree") is None
    assert row_next(backlog_state.status_lines(d, sd=tmp_path)) == WAIT
    assert row_next(backlog_state.status_lines(data(worktree=None), sd=tmp_path)) == WAIT


def test_no_lead_id(tmp_path, stops_hint):
    question_hint(tmp_path, 2.0)
    lines = backlog_state.status_lines(data(worktree=str(tmp_path), lead=""), sd=tmp_path)
    assert row_next(lines) == "lead wrote question.json, still running: sl backlog wait"
    assert stops_hint["calls"] == []


def test_no_lead_id_without_question_skips_stop_check(tmp_path, stops_hint):
    stops_hint["rec"] = {"t": 3000, "agent_id": ""}
    assert row_next(backlog_state.status_lines(data(lead=""), sd=tmp_path)) == WAIT
    assert stops_hint["calls"] == []


def test_only_running_rows_get_the_hint(tmp_path, stops_hint):
    question_hint(tmp_path, 2.0)
    d = data(worktree=str(tmp_path))
    d["batches"][0]["state"] = "needs_decision"
    assert row_next(backlog_state.status_lines(d, sd=tmp_path)) == "sl backlog decide --print --batch B2"
    assert stops_hint["calls"] == []


def repinned(state, **kw):
    """#5 shipped in B7 and, planned again as a pin (#1298), held by B8 too."""
    return {**backlog_state.default(), "repo": "o/r",
            "batches": [b("B7", ["a.py"], "shipped", issues=[5]), b("B8", ["b.py"], state, **{"issues": [5, 6], **kw})]}


def test_skip_takes_a_repinned_issue_out_of_the_unshipped_batch_1298():
    d = repinned("planned")
    shipped = dict(d["batches"][0])
    assert backlog_state.skip_issue(d, 5) == "skipped #5 (B8 keeps #6)"
    assert d["batches"][0] == shipped
    assert d["batches"][1]["issues"] == [6] and d["skipped"] == [5]


def test_cmd_skip_stops_the_lead_of_an_emptied_parked_batch_behind_a_shipped_one_1298(tmp_path, monkeypatch, capsys):
    stopped, released = [], []
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setattr(backlog_base, "_root", lambda: tmp_path)
    monkeypatch.setitem(sys.modules, "superlite.fleet.cli", types.SimpleNamespace(stop=lambda sd, ids: stopped.extend(ids)))
    monkeypatch.setitem(sys.modules, "superlite.gitops.ship_lock", types.SimpleNamespace(lock_path=lambda repo: repo,
                                                                        release=lambda p, bid: released.append((p, bid))))
    (tmp_path / ".superlite").mkdir()
    backlog_state.update(backlog_state.path(tmp_path), lambda d: d.update(repinned("parked", issues=[5], lead="W8")))
    assert backlog.main(["skip", "5"]) == 0
    assert "B8 lead W8 stopped" in capsys.readouterr().out.splitlines()
    assert stopped == ["W8"] and released == [("o/r", "B8")]
    assert [x["id"] for x in backlog_state.load(backlog_state.path(tmp_path))["batches"]] == ["B7"]


def test_cmd_skip_drops_a_left_out_repinned_issue_only_a_shipped_batch_holds_1298(tmp_path, monkeypatch, capsys):
    stopped = []
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setattr(backlog_base, "_root", lambda: tmp_path)
    monkeypatch.setitem(sys.modules, "superlite.fleet.cli", types.SimpleNamespace(stop=lambda sd, ids: stopped.extend(ids)))
    (tmp_path / ".superlite").mkdir()
    shipped = b("B7", ["a.py"], "shipped", issues=[5], lead="W7")
    left = {"number": 5, "title": "Five", "reason": "not planned (triage)", "pinned": True}
    backlog_state.update(backlog_state.path(tmp_path), lambda d: d.update(batches=[shipped], outside=[left]))
    assert backlog.main(["skip", "5"]) == 0
    assert capsys.readouterr().out.splitlines() == ["skipped #5 (left out; shipped in B7)"]
    d = backlog_state.load(backlog_state.path(tmp_path))
    assert d["batches"] == [shipped] and d["outside"] == [] and d["skipped"] == [5]
    assert stopped == []


# --- backlog_status_machine_627 -------------------------------------------------------------------------------------

def _fake_slot(tmp_path, body):
    d = tmp_path / "bin"
    d.mkdir()
    if body is not None:
        f = d / "maxapp-slot"
        f.write_text("#!/bin/sh\n" + body + "\n")
        f.chmod(0o755)
    return d


def _setup(monkeypatch, tmp_path, body):
    d = _fake_slot(tmp_path, body)
    monkeypatch.setenv("PATH", str(d))
    monkeypatch.setattr(backlog.shutil, "disk_usage", lambda p: Usage(0, 0, int(123.4 * GB)))


def test_machine_line_with_slots(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, "echo 1 2")
    assert backlog.machine_line(tmp_path) == "machine: 123.4 GB free disk; build slots 1/2 busy (maxapp-slot)"


def test_machine_line_without_slots(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, None)
    assert backlog.machine_line(tmp_path) == "machine: 123.4 GB free disk"


def test_machine_line_bad_slot_output(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, "echo x")
    assert backlog.machine_line(tmp_path) == "machine: 123.4 GB free disk"
    (tmp_path / "bin" / "maxapp-slot").write_text("#!/bin/sh\nexit 2\n")
    assert backlog.machine_line(tmp_path) == "machine: 123.4 GB free disk"


def _status_machine(monkeypatch, tmp_path, capsys, states):
    _setup(monkeypatch, tmp_path, "echo 0 3")
    monkeypatch.setattr(backlog_base, "_root", lambda: tmp_path)
    monkeypatch.setattr(backlog, "refresh_open", lambda r, failed=None: {})
    monkeypatch.setattr(backlog_state, "load", lambda p: {"batches": [{"id": f"B{i}", "state": s} for i, s in enumerate(states)]})
    monkeypatch.setattr(backlog_state, "status_lines", lambda d, all_=False, sd=None: ["B0 row"])
    assert backlog.cmd_status(argparse.Namespace(all=False)) == 0
    return capsys.readouterr().out.splitlines()


def test_status_machine_line_with_running_batch(monkeypatch, tmp_path, capsys):
    lines = _status_machine(monkeypatch, tmp_path, capsys, ["running"])
    assert [x for x in lines if x.startswith("machine: ")] == [lines[-1]]
    assert not any(x.startswith("next:") for x in lines)


def test_no_machine_line_without_open_batch(monkeypatch, tmp_path, capsys):
    lines = _status_machine(monkeypatch, tmp_path, capsys, [])
    assert not any(x.startswith("machine: ") for x in lines)
    assert lines[-1].startswith("next:")


def test_no_machine_line_when_every_batch_shipped(monkeypatch, tmp_path, capsys):
    lines = _status_machine(monkeypatch, tmp_path, capsys, ["shipped"])
    assert not any(x.startswith("machine: ") for x in lines)
    assert lines[-1].startswith("next:")


def test_machine_line_before_next_line(monkeypatch, tmp_path, capsys):
    lines = _status_machine(monkeypatch, tmp_path, capsys, ["planned", "parked"])
    m = [i for i, x in enumerate(lines) if x.startswith("machine: ")]
    n = [i for i, x in enumerate(lines) if x.startswith("next:")]
    assert len(m) == 1 and all(m[0] < j for j in n)


# --- backlog_status_overlap_743 -------------------------------------------------------------------------------------

def data_overlap(*batches, **kw):
    return {**backlog_state.default(), "repo": "o/r", "batches": list(batches), **kw}


def nxt(d):
    return {l.split(" | ")[0]: l.split(" | ")[-1] for l in backlog_state.status_lines(d) if l.startswith("B")}


def test_two_planned_share_a_file():
    d = data_overlap(b("B61", ["docs.md"]), b("B62", ["docs.md"]))
    assert nxt(d) == {"B61": "start", "B62": "start, or after B61"} and backlog_state.holds(d) == {"B62": "B61"}


def test_running_holder_keeps_clash():
    d = data_overlap(b("B61", ["docs.md"], "running"), b("B62", ["docs.md"]))
    assert nxt(d)["B62"] == "clash B61" and backlog_state.holds(d) == {"B62": "B61"}


def test_waiting_batch_holds_nothing():
    d = data_overlap(b("B61", ["docs.md"], depends=["B60"]), b("B62", ["docs.md"]), b("B60", ["z.md"], "running"))
    n = nxt(d)
    assert n["B61"] == "waits B60" and n["B62"] == "start" and backlog_state.holds(d) == {}


def test_open_decision_holds_nothing():
    d = data_overlap(b("B61", ["docs.md"], decisions=[Q]), b("B62", ["docs.md"]))
    assert nxt(d)["B62"] == "start" and backlog_state.holds(d) == {}


def test_append_only_no_hold():
    d = data_overlap(b("B61", ["docs.md"], append_only=["docs.md"]), b("B62", ["docs.md"], append_only=["docs.md"]))
    assert nxt(d) == {"B61": "start", "B62": "start"} and backlog_state.holds(d) == {}


def test_disjoint_no_hold():
    assert backlog_state.holds(data_overlap(b("B61", ["a.py"]), b("B62", ["b.py"]))) == {}


def test_status_matches_startable():
    d = data_overlap(b("B1", ["a"]), b("B2", ["a"]), b("B3", ["b"]))
    n = nxt(d)
    assert backlog_state.startable(d, cap=9) == [k for k, v in n.items() if v == "start"] == ["B1", "B3"]


def test_first_holder_named():
    d = data_overlap(b("B1", ["a"]), b("B2", ["a"]), b("B3", ["a", "b"]))
    assert backlog_state.holds(d) == {"B2": "B1", "B3": "B1"}


# --- backlog_status_reset_469_488 -----------------------------------------------------------------------------------

REAL = os.environ.get("SUPERLITE_REAL") == "1"


def seed(bk, batches):
    p = bs.path(bk.root)
    def fn(d):
        d["repo"] = "o/r"
        d["batches"] = batches
    bs.update(p, fn)


def shipped_reset(bid, issues, open_):
    return {"id": bid, "topic": "t", "issues": issues, "files": [], "depends": [], "decisions": [],
            "state": "shipped", "version": "1.0", "open_issues": open_}


def fake_open(monkeypatch, fn):
    if not REAL:
        monkeypatch.setattr(backlog_tracker, "open_now", fn, raising=False)
    else:  # the real open_now runs; only its two outside reads are faked
        monkeypatch.setattr(backlog_tracker, "_gh_closed", lambda repo, nums, root, failed=None: set(nums) - set(fn(repo, nums, root)))
        monkeypatch.setattr(backlog_tracker, "_jira_done", lambda keys, failed=None: set(keys) - set(fn("", keys, None)))


def test_status_drops_closed_markers_and_keeps_failed_reads(bk, capsys, monkeypatch):
    seed(bk, [shipped_reset("B1", [5, 6], [5, 6])])
    calls = []
    def f(repo, issues, root, failed=None):
        calls.append((repo, list(issues)))
        return [5]
    fake_open(monkeypatch, f)
    rc, out = cli(capsys, "status")
    assert rc == 0 and "OPEN #5" in out and "#6" not in out.split("OPEN")[1]
    assert load(bk)["batches"][0]["open_issues"] == [5]
    assert calls == [("o/r", [5, 6])]


def test_status_all_refreshes_earlier_rounds(bk, capsys, monkeypatch):
    seed(bk, [shipped_reset("B1", [1], [1]), shipped_reset("B2", [2], [2])])
    data = load(bk); data["round"] = ["B2"]
    bs.update(bs.path(bk.root), lambda d: d.update(round=["B2"]))
    fake_open(monkeypatch, lambda repo, issues, root, failed=None: [])
    cli(capsys, "status", "--all")
    assert [b["open_issues"] for b in load(bk)["batches"]] == [[], []]


def test_refresh_skips_a_list_changed_meanwhile(bk, monkeypatch):
    seed(bk, [shipped_reset("B1", [5, 6], [5, 6])])
    def f(repo, issues, root, failed=None):
        bs.update(bs.path(bk.root), lambda d: d["batches"][0].update(open_issues=[7]))
        return []
    fake_open(monkeypatch, f)
    assert bl.refresh_open(bk.root) == {}
    assert load(bk)["batches"][0]["open_issues"] == [7]


def test_refresh_without_markers_imports_nothing(bk, monkeypatch):
    seed(bk, [shipped_reset("B1", [5], [])])
    monkeypatch.delitem(sys.modules, "superlite.backlog.tracker", raising=False)
    assert bl.refresh_open(bk.root) == {}
    assert "superlite.backlog.tracker" not in sys.modules


def test_refresh_returns_changed_batches(bk, monkeypatch):
    seed(bk, [shipped_reset("B1", [5, "PIX-9"], [5, "PIX-9"])])
    fake_open(monkeypatch, lambda repo, issues, root, failed=None: [])
    assert bl.refresh_open(bk.root) == {"B1": []}


def parked(bid, wt=None):
    b = {"id": bid, "topic": "t", "issues": [9], "files": ["z.py"], "depends": [], "decisions": [], "state": "parked"}
    if wt:
        b["worktree"] = wt
    return b


def test_reset_removes_dropped_worktrees(bk, capsys, monkeypatch, tmp_path):
    wt = tmp_path / "b2"
    wt.mkdir()
    seed(bk, [parked("B2", str(wt))])
    seen = []
    real: Any = getattr(backlog_run, "drop_worktree", None)
    def drop(root, b):  # REAL: wraps the real drop_worktree, only its git and cleanup calls are faked
        seen.append(b["id"])
        return real(root, b) if REAL else [f"B2 worktree {wt} removed"]
    if REAL:
        monkeypatch.setattr(backlog_shipped, "_run", lambda cmd, cwd: (0, ""))
        monkeypatch.setattr(backlog_shipped, "project_cleanup", lambda root, wt, br, bid: None)
    monkeypatch.setattr(backlog_run, "drop_worktree", drop, raising=False)
    rc, out = cli(capsys, "plan", "--reset")
    assert rc == 0 and seen == ["B2"] and out.rstrip().splitlines()[-1] == f"B2 worktree {wt} removed"


def test_reset_skips_batches_without_worktree(bk, capsys, monkeypatch):
    seed(bk, [parked("B2")])
    seen = []
    if not REAL:
        monkeypatch.setattr(backlog_run, "drop_worktree", lambda root, b: seen.append(b["id"]) or [], raising=False)
    assert cli(capsys, "plan", "--reset")[0] == 0 and seen == []


def test_plain_plan_drops_nothing(bk, capsys, monkeypatch):
    seed(bk, [])
    seen = []
    if not REAL:
        monkeypatch.setattr(backlog_run, "drop_worktree", lambda root, b: seen.append(b["id"]) or [], raising=False)
    assert cli(capsys, "plan")[0] == 0 and seen == []


# --- backlog_status_rounds_406 --------------------------------------------------------------------------------------
# backlog status: shipped batches of earlier plan rounds collapse to one count line; --all lists them (#406).

COUNT = "earlier rounds: {} shipped (sl backlog status --all lists them)"
HEADER = "batch | issues | state | lead | PR | next"
HEAD = "backlog o/r: {} batches, {} running, {} shipped, ship approved (AskUserQuestion 2026-11-05T10:00:00Z)"


def data_rounds(*batches, **kw):
    return {**backlog_state.default(), "repo": "o/r", "batches": list(batches), "approved_ship": APPROVED, **kw}


def shipped_rounds(bid, **kw):
    n = bid[1:]
    return b(bid, [f"{bid}.py"], "shipped", pr=100 + int(n), version=f"1.5.{n}", lead=f"W{n}", **kw)


def test_round_record_keeps_its_batches_and_counts_the_rest():
    d = data_rounds(shipped_rounds("B1"), shipped_rounds("B2"), shipped_rounds("B3"), b("B4", ["d.py"], "running", lead="W9"), b("B5", ["e.py"]),
             round=["B3", "B4", "B5"])
    assert backlog_state.status_lines(d) == [HEAD.format(5, 1, 3), COUNT.format(2), HEADER,
                                  "B3 | #3 | shipped | W3 | #103 | 1.5.3",
                                  "B4 | #4 | running | W9 | - | sl backlog wait",
                                  "B5 | #5 | planned | - | - | start"]


def test_all_lists_every_batch_without_the_count_line():
    d = data_rounds(shipped_rounds("B1"), shipped_rounds("B2"), b("B3", ["c.py"]), round=["B3"])
    assert backlog_state.status_lines(d, all_=True) == [HEAD.format(3, 0, 2), HEADER, "B1 | #1 | shipped | W1 | #101 | 1.5.1",
                                             "B2 | #2 | shipped | W2 | #102 | 1.5.2", "B3 | #3 | planned | - | - | start"]
    assert backlog_state.status_lines(d)[1:] == [COUNT.format(2), HEADER, "B3 | #3 | planned | - | - | start"]


def test_a_batch_not_shipped_is_listed_outside_the_round():
    d = data_rounds(shipped_rounds("B1"), b("B2", ["b.py"], "parked", reason="hold"), round=[])
    assert backlog_state.status_lines(d)[1:] == [COUNT.format(1), HEADER, "B2 | #2 | parked | - | - | hold"]


def test_no_row_left_prints_no_table_and_keeps_left_out_lines():
    d = data_rounds(shipped_rounds("B1"), shipped_rounds("B2"), round=["B9"], outside=[{"number": 7, "title": "x", "reason": "not planned (cap)"}])
    assert backlog_state.status_lines(d) == [HEAD.format(2, 0, 2), COUNT.format(2), "not planned (cap): #7",
                                  "cap: a plan round holds at most 7 batches (sl backlog plan --max-batches N raises it, up to 20); "
                                  "capped issues rank first in the next round"]


def test_without_a_round_record_titles_pick_the_current_round():
    d = data_rounds(shipped_rounds("B1"), shipped_rounds("B2"), shipped_rounds("B3"), b("B4", ["d.py"], "running", lead="W9"),
             titles={"3": "Three", "4": "Four", "8": "Eight"})
    assert backlog_state.status_lines(d)[1:] == [COUNT.format(2), HEADER, "B3 | #3 | shipped | W3 | #103 | 1.5.3",
                                      "B4 | #4 | running | W9 | - | sl backlog wait"]


def test_without_a_round_record_or_titles_every_batch_is_listed():
    d = data_rounds(shipped_rounds("B1"), b("B2", ["b.py"]))
    assert backlog_state.status_lines(d)[1:] == [HEADER, "B1 | #1 | shipped | W1 | #101 | 1.5.1", "B2 | #2 | planned | - | - | start"]


def test_in_round_reads_jira_keys_and_round_ids():
    d = data_rounds(titles={"PIX-1": "x"})
    assert backlog_state.in_round(d, shipped_rounds("B1", issues=["PIX-1"])) and not backlog_state.in_round(d, shipped_rounds("B2", issues=["PIX-2"]))
    r = {**d, "round": ["B2"]}
    assert backlog_state.in_round(r, shipped_rounds("B2", issues=["PIX-2"])) and not backlog_state.in_round(r, shipped_rounds("B1", issues=["PIX-1"]))
    assert backlog_state.in_round(d, b("B3", ["c.py"], "needs_decision"))


def ship_b1(bk):
    backlog_state.update(backlog_state.path(bk.root), lambda d: backlog_state.batch(d, "B1").update({"state": "shipped", "pr": 201, "version": "1.5.8", "issues": [91, 92]}))


def test_plan_records_its_round_and_counts_earlier_shipped(bk, capsys):
    assert cli(capsys, "plan")[0] == 0 and load(bk)["round"] == ["B1"]
    ship_b1(bk)
    rc, out = cli(capsys, "plan")
    assert rc == 0 and load(bk)["round"] == ["B2"]
    assert out.splitlines()[1:4] == [COUNT.format(1), HEADER, "B2 | #1 #2 | planned | - | - | start"]
    assert cli(capsys, "status")[1].splitlines()[1:4] == [COUNT.format(1), HEADER, "B2 | #1 #2 | planned | - | - | start"]
    rc, out = cli(capsys, "status", "--all")
    assert rc == 0 and "earlier rounds" not in out
    assert out.splitlines()[1:4] == [HEADER, "B1 | #91 #92 | shipped | - | #201 | 1.5.8", "B2 | #1 #2 | planned | - | - | start"]


def test_reset_starts_a_new_round(bk, capsys):
    assert cli(capsys, "plan")[0] == 0
    ship_b1(bk)
    assert cli(capsys, "plan")[0] == 0
    rc, out = cli(capsys, "plan", "--reset")
    assert rc == 0 and load(bk)["round"] == ["B2"] and [x["id"] for x in load(bk)["batches"]] == ["B1", "B2"]
    assert out.splitlines()[1] == COUNT.format(1)


def test_a_finished_round_stays_listed_until_the_next_plan(bk, capsys):
    assert cli(capsys, "plan")[0] == 0
    ship_b1(bk)
    rc, out = cli(capsys, "status")
    assert rc == 0 and "earlier rounds" not in out and out.endswith("next: sl backlog plan\n")
    assert out.splitlines()[1:3] == [HEADER, "B1 | #91 #92 | shipped | - | #201 | 1.5.8"]


def test_status_help_names_all(capsys):
    with pytest.raises(SystemExit):
        backlog.main(["status", "--help"])
    out = " ".join(capsys.readouterr().out.split())
    assert "--all" in out and "earlier plan rounds" in out


# --- backlog_status_version_1688 ------------------------------------------------------------------------------------
# backlog status names the gap between the main checkout's version and the newest shipped one (#1688).

def vroot(tmp_path, v):
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / ".version-bump.json").write_text(json.dumps({"files": [{"path": "p.json", "field": "version"}]}))
    (tmp_path / "p.json").write_text(json.dumps({"version": v}))
    return tmp_path


def rows(*pairs):
    return {"batches": [{"id": i, "state": s, "version": v} for i, s, v in pairs]}


def test_gap_names_both_versions(tmp_path):
    d = rows(("B4", "shipped", "1.9.36"), ("B5", "shipped", "1.9.38"), ("B6", "running", "1.9.40"))
    assert backlog.version_line(vroot(tmp_path, "1.9.33"), d) == "main checkout: version 1.9.33, newest shipped 1.9.38 (B5)"


def test_equal_versions_print_nothing(tmp_path):
    d = rows(("B4", "shipped", "1.9.36"), ("B5", "shipped", "1.9.38"), ("B6", "running", "1.9.40"))
    assert backlog.version_line(vroot(tmp_path, "1.9.38"), d) is None


def test_newer_checkout_still_prints(tmp_path):
    d = rows(("B4", "shipped", "1.9.36"), ("B5", "shipped", "1.9.38"))
    assert backlog.version_line(vroot(tmp_path, "1.9.39"), d) == "main checkout: version 1.9.39, newest shipped 1.9.38 (B5)"


def test_numeric_order_not_text_order(tmp_path):
    d = rows(("B1", "shipped", "1.9.10"), ("B2", "shipped", "1.9.9"))
    assert backlog.version_line(vroot(tmp_path, "1.9.9"), d) == "main checkout: version 1.9.9, newest shipped 1.9.10 (B1)"


def test_unreadable_or_missing_versions_print_nothing(tmp_path):
    assert backlog.version_line(tmp_path / "none", rows(("B1", "shipped", "1.9.2"))) is None
    root = vroot(tmp_path / "r", "1.9.1")
    for v in ("-", None):
        assert backlog.version_line(root, rows(("B1", "shipped", v))) is None
    assert backlog.version_line(root, {"batches": [{"id": "B1", "state": "shipped"}]}) is None


def test_status_prints_the_line(bk, capsys):  # noqa: F811
    vroot(bk.root, "1.9.1")
    backlog_state.update(backlog_state.path(bk.root), lambda d: d["batches"].append(b("B1", ["a.py"], "shipped", version="1.9.2")))
    out = cli(capsys, "status")[1]
    assert "main checkout: version 1.9.1, newest shipped 1.9.2 (B1)" in out.splitlines()


# --- backlog_sync_590 -----------------------------------------------------------------------------------------------

BATCH_SYNC = {"id": "B1", "topic": "t", "issues": [1, 2], "files": ["a.py"], "depends": [], "decisions": []}


def test_behind_and_clean_fast_forwards(repos):
    repos.push(2)
    out = backlog_run.sync_main(repos.root)
    assert len(out) == 1 and re.match(r"^sync: main checkout fast-forwarded [0-9a-f]{7}\.\.[0-9a-f]{7} to origin/main \(2 new\)$", out[0])
    assert git(repos.root, "rev-parse", "HEAD") == git(repos.root, "rev-parse", "origin/main")


def test_up_to_date_prints_nothing(repos):
    head = git(repos.root, "rev-parse", "HEAD")
    assert backlog_run.sync_main(repos.root) == [] and git(repos.root, "rev-parse", "HEAD") == head


def test_dirty_tracked_file_is_left_alone(repos):
    repos.push(1)
    head = git(repos.root, "rev-parse", "HEAD")
    (repos.root / "a.txt").write_text("edited")
    assert backlog_run.sync_main(repos.root) == ["sync: main checkout is 1 behind origin/main and has uncommitted changes; not fast-forwarded" + TAIL]
    assert git(repos.root, "rev-parse", "HEAD") == head and (repos.root / "a.txt").read_text() == "edited"


def test_untracked_file_does_not_block(repos):
    repos.push(1)
    (repos.root / "new.txt").write_text("u")
    out = backlog_run.sync_main(repos.root)
    assert len(out) == 1 and out[0].endswith("to origin/main (1 new)") and (repos.root / "new.txt").exists()


def test_other_branch_and_detached_head(repos):
    repos.push(1)
    head = git(repos.root, "rev-parse", "HEAD")
    git(repos.root, "switch", "-q", "-c", "feature")
    assert backlog_run.sync_main(repos.root) == ["sync: main checkout is on feature, not main; not fast-forwarded" + TAIL]
    assert git(repos.root, "rev-parse", "HEAD") == head
    git(repos.root, "checkout", "-q", "--detach")
    out = backlog_run.sync_main(repos.root)
    assert len(out) == 1 and out[0].endswith("to origin/main (detached, 1 new)")
    assert git(repos.root, "rev-parse", "HEAD") == git(repos.root, "rev-parse", "origin/main")


def test_diverged_checkout(repos):
    repos.push(1)
    commit(repos.root, "l1.txt")
    commit(repos.root, "l2.txt")
    head = git(repos.root, "rev-parse", "HEAD")
    assert backlog_run.sync_main(repos.root) == ["sync: main checkout is 1 behind and 2 ahead of origin/main; not fast-forwarded" + TAIL]
    assert git(repos.root, "rev-parse", "HEAD") == head


def test_fetch_failure(repos):
    git(repos.root, "remote", "set-url", "origin", str(repos.tmp / "gone.git"))
    out = backlog_run.sync_main(repos.root)
    assert len(out) == 1 and out[0].startswith("sync: git fetch origin main failed (") and out[0].endswith(")" + TAIL)


def test_no_origin_is_silent(tmp_path, monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    subprocess.run(["git", "init", "-q", str(tmp_path / "r")], check=True)
    commit(tmp_path / "r", "a.txt")
    assert backlog_run.sync_main(tmp_path / "r") == []


def test_origin_head_unset(repos):
    git(repos.root, "remote", "set-head", "origin", "-d")
    assert backlog_run.sync_main(repos.root) == ["sync: origin/HEAD is not set; not fast-forwarded (git remote set-head origin --auto sets it)"]


def test_fleet_worker_is_silent(repos, monkeypatch):
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W3")
    repos.push(1)
    head = git(repos.root, "rev-parse", "HEAD")
    assert backlog_run.sync_main(repos.root) == [] and git(repos.root, "rev-parse", "HEAD") == head


def test_ship_lock_holder_blocks(repos, monkeypatch):
    from superlite.gitops import ship_lock
    monkeypatch.setattr(ship_lock, "holder", lambda p: {"batch": "B7"})
    monkeypatch.setattr(ship_lock, "lock_path", lambda repo, home=None: repos.tmp / "x.lock")
    repos.push(1)
    head = git(repos.root, "rev-parse", "HEAD")
    assert backlog_run.sync_main(repos.root, "o/r") == ["sync: B7 holds the ship lock; not fast-forwarded (its merge fast-forwards the checkout)"]
    assert git(repos.root, "rev-parse", "HEAD") == head
    out = backlog_run.sync_main(repos.root, "")
    assert len(out) == 1 and "fast-forwarded" in out[0]


def test_plan_prints_sync_lines_before_its_output(bk, capsys, monkeypatch):
    monkeypatch.setattr(backlog_run, "sync_main", lambda root, repo="": ["sync: X"])
    f = write_sync(bk, {"batches": [BATCH_SYNC]})
    rc, out = cli(capsys, "plan", "--proposal", f)
    assert rc == 0 and out.splitlines()[0] == "sync: X"
    rc, out = cli(capsys, "plan", "--proposal", f)
    assert rc == 2 and "sync:" not in out


def test_ship_lock_error_never_raises(repos, monkeypatch):
    from superlite.gitops import ship_lock

    def boom(p):
        raise OSError("lock dir unwritable")
    monkeypatch.setattr(ship_lock, "holder", boom)
    repos.push(1)
    out = backlog_run.sync_main(repos.root, "o/r")
    assert len(out) == 1 and out[0].startswith("sync: ")


def test_undecodable_git_output_never_raises(repos, monkeypatch):
    def boom(*a, **k):
        raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")
    monkeypatch.setattr(backlog_run.subprocess, "run", boom)
    assert backlog_run.sync_main(repos.root, "o/r") == []


# --- backlog_sync_after_ship_1688 -----------------------------------------------------------------------------------

def head(r):
    return git(r.root, "rev-parse", "HEAD")


def test_detached_ancestor_moves_after_ship(repos):
    git(repos.root, "checkout", "-q", "--detach")
    repos.push(2)
    out = backlog_run.sync_after_ship(repos.root, "", "B1")
    assert len(out) == 1 and re.match(r"^sync: main checkout moved [0-9a-f]{7}\.\.[0-9a-f]{7} to origin/main \(detached, 2 new\)$", out[0])
    assert head(repos) == git(repos.root, "rev-parse", "origin/main")
    r = __import__("subprocess").run(["git", "-C", str(repos.root), "symbolic-ref", "-q", "HEAD"], capture_output=True)
    assert r.returncode != 0


def test_plan_sync_moves_a_detached_ancestor(repos):
    git(repos.root, "checkout", "-q", "--detach")
    repos.push(1)
    out = backlog_run.sync_main(repos.root)
    assert len(out) == 1 and out[0].endswith("to origin/main (detached, 1 new)") and "triage reads" not in out[0]


def test_dirty_tree_skips(repos):
    git(repos.root, "checkout", "-q", "--detach")
    repos.push(1)
    h = head(repos)
    (repos.root / "a.txt").write_text("edited")
    assert backlog_run.sync_after_ship(repos.root, "", "B1") == ["sync: main checkout is 1 behind origin/main and has uncommitted changes; not moved"]
    assert head(repos) == h and (repos.root / "a.txt").read_text() == "edited"


def test_foreign_branch_skips(repos):
    git(repos.root, "switch", "-q", "-c", "feature")
    repos.push(1)
    h = head(repos)
    assert backlog_run.sync_after_ship(repos.root, "", "B1") == ["sync: main checkout is on feature, not main; not fast-forwarded"]
    assert head(repos) == h


def test_detached_ahead_skips(repos):
    git(repos.root, "checkout", "-q", "--detach")
    commit(repos.root, "l1.txt")
    repos.push(1)
    h = head(repos)
    assert backlog_run.sync_after_ship(repos.root, "", "B1") == ["sync: main checkout is 1 behind and 1 ahead of origin/main; not moved"]
    assert head(repos) == h


def test_branch_ahead_skips(repos):
    commit(repos.root, "l1.txt")
    repos.push(1)
    assert backlog_run.sync_after_ship(repos.root, "", "B1") == ["sync: main checkout is 1 behind and 1 ahead of origin/main; not fast-forwarded"]


def test_bisect_in_progress_skips(repos):
    git(repos.root, "checkout", "-q", "--detach")
    repos.push(1)
    h = head(repos)
    p = repos.root / git(repos.root, "rev-parse", "--git-path", "BISECT_LOG")
    p.write_text("x")
    assert backlog_run.sync_after_ship(repos.root, "", "B1") == ["sync: main checkout has a git bisect, rebase or merge in progress; not moved"]
    assert head(repos) == h
    p.unlink()
    (repos.root / git(repos.root, "rev-parse", "--git-path", "rebase-merge")).mkdir()
    assert backlog_run.sync_after_ship(repos.root, "", "B1") == ["sync: main checkout has a git bisect, rebase or merge in progress; not moved"]
    assert head(repos) == h


def test_bisect_in_progress_skips_on_branch(repos):
    repos.push(1)
    h = head(repos)
    (repos.root / git(repos.root, "rev-parse", "--git-path", "BISECT_LOG")).write_text("x")
    assert backlog_run.sync_after_ship(repos.root, "", "B1") == ["sync: main checkout has a git bisect, rebase or merge in progress; not fast-forwarded"]
    assert head(repos) == h


def test_own_lock_does_not_block_another_does(repos, monkeypatch):
    from superlite.gitops import ship_lock
    monkeypatch.setattr(ship_lock, "holder", lambda p: {"batch": "B1"})
    monkeypatch.setattr(ship_lock, "lock_path", lambda repo, home=None: repos.tmp / "x.lock")
    git(repos.root, "checkout", "-q", "--detach")
    repos.push(1)
    out = backlog_run.sync_after_ship(repos.root, "o/r", "B1")
    assert len(out) == 1 and "moved" in out[0]
    monkeypatch.setattr(ship_lock, "holder", lambda p: {"batch": "B7"})
    commit(repos.other, "again.txt")
    git(repos.other, "push", "-q", "origin", "main")
    h = head(repos)
    assert backlog_run.sync_after_ship(repos.root, "o/r", "B1") == ["sync: B7 holds the ship lock; not moved (its merge moves the checkout)"]
    assert head(repos) == h


def test_fleet_worker_never_moves_after_ship(repos, monkeypatch):
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W3")
    git(repos.root, "checkout", "-q", "--detach")
    repos.push(1)
    h = head(repos)
    assert backlog_run.sync_after_ship(repos.root, "", "B1") == [] and head(repos) == h


def test_shipped_appends_the_sync_lines(bk, monkeypatch):  # noqa: F811
    root, sd = bk.root, bk.sd
    p = backlog_state.path(root)
    b = {"id": "B1", "topic": "t", "issues": [1], "files": [], "depends": [], "decisions": [], "state": "planned"}
    p.write_text(json.dumps({**backlog_state.default(), "repo": "o/r", "batches": [b]}))
    calls = []
    monkeypatch.setattr(backlog_shipped, "sync_after_ship", lambda r, repo, bid: calls.append((r, repo, bid)) or ["sync: X"])
    out = backlog_run._shipped(p, sd, root, b, None)
    assert "sync: X" in out and calls == [(root, "o/r", "B1")]
    calls.clear()
    out = backlog_run._shipped(p, sd, root, {**b, "no_change": "duplicate of #2"}, None)
    assert calls == [] and "sync: X" not in out


def fail_once(monkeypatch, match):
    real = backlog_run._git

    def fake(root, args, *a, **k):
        if args[:len(match)] == match:
            return 1, "", "boom"
        return real(root, args, *a, **k)
    monkeypatch.setattr(backlog_shipped, "_git", fake)


def test_failed_branch_lookup_moves_nothing(repos, monkeypatch):
    git(repos.root, "switch", "-q", "-c", "feature")
    repos.push(1)
    h = head(repos)
    fail_once(monkeypatch, ["branch", "--show-current"])
    assert backlog_run.sync_after_ship(repos.root, "", "B1") == ["sync: git branch --show-current failed (boom)"]
    assert head(repos) == h and git(repos.root, "branch", "--show-current") == "feature"


@pytest.mark.parametrize("detach", [False, True])
def test_strictly_ahead_moves_nothing(repos, detach):
    if detach:
        git(repos.root, "checkout", "-q", "--detach")
    commit(repos.root, "l1.txt")
    h = head(repos)
    assert backlog_run.sync_after_ship(repos.root, "", "B1") == [] and head(repos) == h


def test_failed_operation_probe_moves_nothing(repos, monkeypatch):
    git(repos.root, "checkout", "-q", "--detach")
    repos.push(1)
    h = head(repos)
    fail_once(monkeypatch, ["rev-parse", "--git-path"])
    assert backlog_run.sync_after_ship(repos.root, "", "B1") == ["sync: git rev-parse --git-path failed (boom); not moved"]
    assert head(repos) == h


def test_detached_move_keeps_an_ignored_file(repos):
    git(repos.root, "checkout", "-q", "--detach")
    (repos.root / ".git/info/exclude").write_text("ign.txt\n")
    (repos.root / "ign.txt").write_text("mine")
    commit(repos.other, "ign.txt", "theirs")
    git(repos.other, "push", "-q", "origin", "main")
    h = head(repos)
    out = backlog_run.sync_after_ship(repos.root, "", "B1")
    assert len(out) == 1 and out[0].startswith("sync: git checkout --detach origin/main failed (")
    assert head(repos) == h and (repos.root / "ign.txt").read_text() == "mine"


def test_detached_move_keeps_a_corrections_edit(tracked):
    root = tracked.root
    git(root, "checkout", "-q", "--detach")
    write(root, "A", "B")
    tracked.push(1)
    out = backlog_run.sync_after_ship(root, "", "B1")
    assert len(out) == 1 and out[0].endswith(f"(detached, 1 new); {C} keeps its uncommitted lines")
    assert "- B" in (root / C).read_text()


def test_detached_corrections_conflict_names_the_command(tracked):
    root = tracked.root
    git(root, "checkout", "-q", "--detach")
    write(root, "A", "B")
    incoming(tracked, "A", "B")
    before, text = head(tracked), (root / C).read_text()
    out = backlog_run.sync_after_ship(root, "", "B1")
    assert len(out) == 1 and f"not moved: origin/main changes {C}" in out[0]
    assert f"; next: git -C {shlex.quote(str(root))} " in out[0] and "triage reads the local files" not in out[0]
    assert "not fast-forwarded" not in out[0]
    assert head(tracked) == before and (root / C).read_text() == text


def test_no_git_root_spawns_nothing(tmp_path, monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)

    def boom(*a, **k):
        raise AssertionError("git spawned for a root that is no checkout")

    monkeypatch.setattr(backlog_run.subprocess, "run", boom)
    assert backlog_run.sync_after_ship(tmp_path, "o/r", "B1") == []
    assert backlog_run.sync_main(tmp_path) == []


# --- backlog_sync_corrections_1479 ----------------------------------------------------------------------------------
# backlog's main checkout sync allows an uncommitted corrections file (#1479).

FF = rf"^sync: main checkout fast-forwarded [0-9a-f]{{7}}\.\.[0-9a-f]{{7}} to origin/main \(1 new\); {C} keeps its uncommitted lines$"


def head_sync_corrections(root):
    return git(root, "rev-parse", "HEAD")


def test_only_corrections_dirty_fast_forwards(tracked):
    fast_forwards_keeping_the_edit(tracked, staged=False)


def test_staged_corrections_edit_fast_forwards(tracked):
    fast_forwards_keeping_the_edit(tracked, staged=True)


def fast_forwards_keeping_the_edit(tracked, staged):
    root = tracked.root
    write(root, "A", "B")
    if staged:
        git(root, "add", C)
    tracked.push(1)
    out = backlog_run.sync_main(root)
    assert len(out) == 1 and re.match(FF, out[0])
    assert head_sync_corrections(root) == git(root, "rev-parse", "origin/main")
    assert "- B" in (root / C).read_text()
    assert git(root, "diff", "--cached", "--name-only") == (C if staged else "")


def test_other_dirty_file_still_blocks(tracked):
    root = tracked.root
    write(root, "A", "B")
    (root / "a.txt").write_text("edited")
    tracked.push(1)
    before = head_sync_corrections(root)
    assert backlog_run.sync_main(root) == ["sync: main checkout is 1 behind origin/main and has uncommitted changes; not fast-forwarded" + TAIL]
    assert head_sync_corrections(root) == before


def held_line(root):
    return (f"sync: main checkout is 1 behind origin/main; not fast-forwarded: origin/main changes {C}, whose uncommitted edit "
            f"origin/main already holds; next: git -C {shlex.quote(str(root))} checkout HEAD -- {C}; triage reads the local files")


def missing_line(root):
    return (f"sync: main checkout is 1 behind origin/main; not fast-forwarded: origin/main changes {C}, whose uncommitted edit "
            f"origin/main lacks; next: git -C {shlex.quote(str(root))} merge --ff-only --autostash origin/main "
            "(keeps the edit; a conflict leaves both sides in the file); triage reads the local files")


def test_incoming_change_with_edit_on_origin_names_checkout(tracked):
    root = tracked.root
    write(root, "A", "B")
    incoming(tracked, "A", "B")
    before, text = head_sync_corrections(root), (root / C).read_text()
    assert backlog_run.sync_main(root) == [held_line(root)]
    assert head_sync_corrections(root) == before and (root / C).read_text() == text


def assert_autostash(root):
    before, text = head_sync_corrections(root), (root / C).read_text()
    assert backlog_run.sync_main(root) == [missing_line(root)]
    assert head_sync_corrections(root) == before and (root / C).read_text() == text and git(root, "stash", "list") == ""


@pytest.mark.parametrize("mine", [["B"], ["B", "D"]])
def test_incoming_change_with_missing_lines_names_autostash(tracked, mine):
    write(tracked.root, "A", *mine)
    incoming(tracked, "A", "C")
    assert_autostash(tracked.root)


def test_uncommitted_removal_never_names_checkout(tracked):
    write(tracked.root)  # `- A` removed, not committed; origin still holds it
    incoming(tracked, "A", "C")
    assert_autostash(tracked.root)


def test_committed_line_origin_removed_names_autostash(tracked):  # F-T3-1: HEAD A, worktree A,B, origin B
    write(tracked.root, "A", "B")
    incoming(tracked, "B")
    assert_autostash(tracked.root)


def test_staged_new_file_origin_also_adds_names_autostash(repos):  # F-T3-2: the file is not in HEAD
    root = repos.root
    (root / "docs/superlite").mkdir(parents=True)
    write(root, "A")
    git(root, "add", C)
    with (root / C).open("a") as f:
        f.write("a note\n")  # git refuses the merge: the index differs from origin's file, which is not in HEAD
    (repos.other / "docs/superlite").mkdir(parents=True)
    commit(repos.other, C, "- A\n- B\n")
    git(repos.other, "push", "-q", "origin", "main")
    assert_autostash(root)


def test_different_prose_line_names_autostash(tracked):  # F-T3-3
    root = tracked.root
    write(root, "A", "B")
    with (root / C).open("a") as f:
        f.write("a note\n")
    incoming(tracked, "A", "B")
    assert_autostash(root)


def test_staged_line_the_worktree_lost_names_autostash(tracked):  # F-T3-3
    root = tracked.root
    write(root, "A", "B")
    git(root, "add", C)
    write(root, "A", "C")
    incoming(tracked, "A", "C")
    assert_autostash(root)


def test_unmerged_corrections_file_keeps_the_dirty_line(tracked):  # F-T3-4
    root = tracked.root
    write(root, "A", "B")
    incoming(tracked, "A", "C")
    out = backlog_run.sync_main(root)
    subprocess.run(shlex.split(out[0].split("next: ")[1].split(" (keeps")[0]), check=True, capture_output=True)
    assert git(root, "diff", "--name-only", "--diff-filter=U") == C  # the autostash conflict
    incoming(tracked, "A", "C", "E")
    assert backlog_run.sync_main(root) == ["sync: main checkout is 1 behind origin/main and has uncommitted changes; not fast-forwarded" + TAIL]


def test_merge_autostash_config_never_stashes(tracked):  # F-T3-5
    root = tracked.root
    git(root, "config", "merge.autoStash", "true")
    write(root, "A", "B")
    incoming(tracked, "A", "C")
    assert_autostash(root)


@pytest.mark.parametrize("theirs", [["A", "B"], ["A", "C"]], ids=["held", "missing"])
def test_the_named_command_settles_it(tracked, theirs):
    root = tracked.root
    write(root, "A", "B")
    incoming(tracked, *theirs)
    out = backlog_run.sync_main(root)
    command = out[0].split("next: ")[1].removesuffix(TAIL).split(" (keeps the edit")[0]
    subprocess.run(shlex.split(command), check=True, capture_output=True)
    after = backlog_run.sync_main(root)
    assert after == [] or (len(after) == 1 and "fast-forwarded " in after[0])
    assert head_sync_corrections(root) == git(root, "rev-parse", "origin/main")
    text = (root / C).read_text()
    assert "- A" in text and "- B" in text


def test_unrelated_merge_failure_keeps_todays_line(tracked):
    root = tracked.root
    write(root, "A", "B")
    (root / "n0.txt").write_text("untracked")
    tracked.push(1)
    before = head_sync_corrections(root)
    out = backlog_run.sync_main(root)
    assert len(out) == 1 and out[0].startswith("sync: git merge --ff-only origin/main failed (")
    assert head_sync_corrections(root) == before and "- B" in (root / C).read_text()
