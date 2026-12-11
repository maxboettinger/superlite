"""Shared helpers: backlog fakes and fixtures."""

import importlib
import json
import os
from pathlib import Path
import sys
import types
import pytest

from helpers import SCRIPTS


from superlite.backlog import base as _backlog_base
from superlite.backlog import cli as bl
from superlite.backlog import state as bs
from backlog_fixtures import APPROVED
from superlite.backlog import shipped as _backlog_shipped
from backlog_fixtures import batch as b
from superlite.backlog import run as br
from superlite.fleet import io as real_fio
from backlog_fixtures import batch
from superlite.backlog import ship as bsh
from superlite.gitops import ship_lock


# --- from test_backlog_cli.py ---------------------------------------------------------------------------------

ISSUES = [{"number": n, "title": t, "author": {"login": a}, "authorAssociation": r, "body": f"body {n}"}
          for n, t, a, r in ((1, "One", "max", "OWNER"), (2, "Two", "co", "COLLABORATOR"), (3, "Three", "eve", "NONE"))]

BATCH = {"id": "B1", "topic": "first", "issues": [1, 2], "files": ["a.py"], "depends": [], "decisions": []}


@pytest.fixture
def bk(tmp_path, monkeypatch):
    root = tmp_path / "main"; (root / ".superlite").mkdir(parents=True)
    ns = types.SimpleNamespace(root=root, sd=root / ".superlite", calls=[], vis="PUBLIC", batches=[BATCH],
                               status="DONE", summary="x", gh=[])
    monkeypatch.setattr(_backlog_base, "_root", lambda: root)
    def gh(args):
        ns.gh.append(args)
        return {"nameWithOwner": "o/r", "visibility": ns.vis} if args[:2] == ["repo", "view"] else ISSUES
    monkeypatch.setattr(_backlog_base, "_gh", gh)
    def wait(sd, ids, timeout_ms):
        (sd / "fleet" / "reports").mkdir(parents=True, exist_ok=True)
        block = {"status": ns.status, "files": [], "tests": "", "findings": [], "summary": ns.summary, "batches": ns.batches}
        (sd / "fleet" / "reports" / "triage.md").write_text("Status: DONE\n```json\n" + json.dumps(block) + "\n```")
        return [{"id": ids[0], "status": "DONE"}]
    log = lambda *a: ns.calls.append(a)
    fakes = {"superlite.fleet.cli": types.SimpleNamespace(main=lambda argv: log("fleet", argv) or 0,
                                            spawn=lambda sd, plan, tier, project, role="implementer": log("spawn", tier, role) or {"id": "W1"}),
             "superlite.fleet.state": types.SimpleNamespace(is_on=lambda sd: False),
             "superlite.fleet.io": types.SimpleNamespace(send_brief=lambda sd, wid, brief, label="": log("send", wid, brief, label) or label, wait=wait)}
    for k, v in fakes.items():
        monkeypatch.setitem(sys.modules, k, v)
    return ns


def cli(capsys, *argv):
    rc = bl.main(list(argv)); return rc, capsys.readouterr().out


def load(bk):
    return bs.load(bs.path(bk.root))


# --- from test_backlog_run.py ---------------------------------------------------------------------------------


class Herdr(Exception):
    pass


def _bk(tmp_path, monkeypatch):
    root = tmp_path / "main"; (root / ".superlite").mkdir(parents=True)
    ns = types.SimpleNamespace(root=root, sd=root / ".superlite", calls=[], stops={}, states={}, down=False, n=[0], fleets={})
    log = lambda *a: ns.calls.append(a)
    def states():
        if ns.down:
            raise Herdr("unreachable")
        return dict(ns.states)
    def spawn_lead(main_sd, wt, model="opus", env=None, rc=None):
        ns.n[0] += 1; wid = f"W{ns.n[0]}"; ns.states[f"sl-m-{wid}"] = "working"; log("spawn", wt.name)
        return {"id": wid, "name": f"sl-m-{wid}", "account": "c3", "pane_id": "p", "agent": "lead", "model": model, "role": "lead", "lead_sd": str(wt / ".superlite"), "rc": rc}
    def ensure(topic, start):
        wt = root / ".claude" / "worktrees" / f"superlite-{topic}"; (wt / ".superlite").mkdir(parents=True, exist_ok=True); return wt, "created"
    fakes = {"superlite.fleet.cli": types.SimpleNamespace(hc=types.SimpleNamespace(agent_states=states, HerdrError=Herdr), main=lambda argv: log("fleet", argv) or 0,
                                            stop=lambda sd, ids=None, all_=False: log("stop", ids)),
             "superlite.fleet.state": types.SimpleNamespace(is_on=lambda sd: False, load=lambda sd: ns.fleets.get(str(sd), {"workers": {}}), name_of=lambda sd, wid, w: w.get("name") or wid),
             "superlite.fleet.io": types.SimpleNamespace(send_brief=lambda sd, wid, brief, label="": log("send", wid, Path(brief).name, label) or label,
                                               waiting_bg=lambda rec: bool(rec) and rec.get("bg") is True,
                                               bg_released=lambda rec, st, now: real_fio.bg_released(rec, st, now),
                                               latest_stop=lambda sd, wid, after: ns.stops.get(wid) if ns.stops.get(wid, {}).get("t", -1) >= after else None,
                                               main=lambda argv: log("text", argv) or 0),
             "superlite.workflow.worktree": types.SimpleNamespace(ensure=ensure, PARENT=".claude/worktrees", bare_flag=lambda start: "", BareCheckout=type("BareCheckout", (Exception,), {}), Taken=type("Taken", (Exception,), {}), BadBranch=type("BadBranch", (Exception,), {})), "superlite.fleet.lead": types.SimpleNamespace(spawn_lead=spawn_lead),
             "superlite.gitops.ship_lock": types.SimpleNamespace(lock_path=lambda repo, home=None: tmp_path / "x.lock", release=lambda p, batch: log("release", batch) or True)}
    if os.environ.get("SUPERLITE_REAL") != "1":
        fakes["superlite.backlog.brief"] = types.SimpleNamespace(lead_brief=lambda batch, ctx: f"brief {batch['id']} resume={ctx['resume']}",
                                                      pick_summaries=lambda batch, shipped: ([x["path"] for x in shipped], 0),
                                                      scope_rulings=__import__("superlite.backlog.brief", fromlist=["scope_rulings"]).scope_rulings)
    else:  # the real backlog_brief: backlog.py's start route rebinds its module global STANDING; each test starts without a standing note and teardown undoes the rebinding
        monkeypatch.setattr(importlib.import_module("superlite.backlog.brief"), "STANDING", {})
    before = set(sys.modules)
    for k, v in fakes.items():
        monkeypatch.setitem(sys.modules, k, v)
    monkeypatch.setattr(br, "_root", lambda: root); monkeypatch.setattr(br, "_now_ms", lambda: 5000)
    monkeypatch.setattr(_backlog_shipped, "_run", lambda cmd, cwd: log("run", cmd[:3], Path(cwd).name) or (0, "shipped #201"))
    yield ns
    for k in set(sys.modules) - before - set(fakes):  # a module first imported under the fakes bound them (run_archive's worktree): drop it
        sys.modules.pop(k, None)

backlog_run_bk = pytest.fixture(_bk)  # no name=: an importer's alias (`import bk as run_bk`) names the fixture


def put(bk, *batches, approved=APPROVED):
    bs.update(bs.path(bk.root), lambda d: d.update({"repo": "o/r", "approved_ship": approved, "batches": list(batches)}))


def get(bk, bid):
    return bs.batch(bs.load(bs.path(bk.root)), bid)


def run(capsys, *argv):
    rc = br.main(list(argv)); return rc, capsys.readouterr().out


def running(bk, **kw):
    wt = bk.root / ".claude" / "worktrees" / "superlite-b1-t"; (wt / ".superlite").mkdir(parents=True, exist_ok=True)
    put(bk, b("B1", ["a.py"], "running", lead="W1", agent="sl-m-W1", worktree=str(wt), since=1000, **kw)); bk.states["sl-m-W1"] = "done"
    return wt


# --- from test_backlog_ship.py --------------------------------------------------------------------------------

AG = "sl-m-w1"


@pytest.fixture
def sh(tmp_path, monkeypatch):
    root, wt = tmp_path / "main", tmp_path / "wt"; (root / ".superlite").mkdir(parents=True); (wt / "scripts").mkdir(parents=True)
    (wt / "scripts" / "test_layers.py").write_text("")
    for k, v in (("SUPERLITE_HOME", str(tmp_path / "h")), ("SUPERLITE_FLEET_ROLE", "lead"), ("SUPERLITE_FLEET_WORKER", "W1")):
        monkeypatch.setenv(k, v)
    ns = types.SimpleNamespace(root=root, sd=root / ".superlite", wt=wt, lock=ship_lock.lock_path("o/r", tmp_path / "h"), calls=[], live={AG}, replies={})
    bs.update(bs.path(root), lambda d: d.update({"repo": "o/r", "approved_ship": APPROVED,
                                                 "batches": [batch("B1", ["a.py"], "running", issues=[5], lead="W1", agent=AG, worktree=str(wt))]}))
    def run(cmd, cwd, timeout=None):
        ns.calls.append(cmd); return next((r for p, r in ns.replies.items() if " ".join(cmd).startswith(p)), (0, ""))
    for name, value in (("_root", lambda: root), ("_run", run), ("_live", lambda: ns.live), ("_now_ms", lambda: 10_000), ("_sleep", lambda s: None)):
        monkeypatch.setattr(bsh, name, value)
    if os.environ.get("SUPERLITE_REAL") != "1":
        from superlite.backlog import brief as real_brief
        monkeypatch.setitem(sys.modules, "superlite.backlog.brief", types.SimpleNamespace(summary=lambda b, notes: f"{b['id']} shipped: #5\nPR: #{b['pr']}\n", scope_rulings=real_brief.scope_rulings))
    return ns


def ship(capsys, *argv):
    rc = bsh.main(list(argv)); return rc, capsys.readouterr().out


def b1(sh):
    return bs.batch(bs.load(bs.path(sh.root)), "B1")


def locked(sh, capsys):
    assert ship(capsys, "B1", "lock")[0] == 0; sh.calls.clear()


# --- from test_backlog_ship_jira_469.py -----------------------------------------------------------------------

VIEW = ["acli", "jira", "workitem", "view"]


def view(cat):
    return (0, json.dumps({"fields": {"status": {"statusCategory": {"key": cat}}}}))


def issues(sh, *ids, **kw):
    bs.update(bs.path(sh.root), lambda d: bs.batch(d, "B1").update({"issues": list(ids), **kw}))


@pytest.fixture
def quiet(monkeypatch):
    monkeypatch.setattr(_backlog_shipped, "project_cleanup", lambda *a: None)
