"""Helpers that more than one unit test module uses (backlog)."""
from __future__ import annotations

import json
import pytest
import re
import stat
import subprocess
import sys
import types
from pathlib import Path

from backlog_fixtures import APPROVED, batch as b, batch
from helpers.backlog import BATCH, bk, bl, bs, put, sh, ship

from superlite.backlog import (
    base as backlog_base, brief as backlog_brief, followups as backlog_followups, run as backlog_run,
    ship as backlog_ship, shipped as backlog_shipped, state as backlog_state,
)
from superlite.feedback import privacy as feedback_privacy
from superlite.fleet import roles as fleet_roles


# --- backlog_brief_626 ----------------------------------------------------------------------------------------------
# #626: the lead brief says a lead never stamps a red eval case its batch does not touch.

RULE = ("Evals layer red on a case your batch's files do not touch: never stamp it yourself (no `test_layers.py stamp`); "
        "write .superlite/question.json naming the case and its failing graders (options: main stamps it by ruling, "
        "or the batch waits for the case's fix), then end your turn with Status: NEEDS_DECISION.")


# --- backlog_cap_748 ------------------------------------------------------------------------------------------------

def script(path, body):
    path.write_text("#!/usr/bin/env python3\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def machine(tmp_path, monkeypatch, obj):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    (tmp_path / "machine.json").write_text(obj if isinstance(obj, str) else json.dumps(obj))
    return tmp_path


def room_script(tmp_path, body):
    return script(tmp_path / "room.py", body)


# --- backlog_cli ----------------------------------------------------------------------------------------------------

HEADING = re.compile(r"^## (?:#(\d+)|(\S+)) ?(.*?)(?: \(reopened\))?$")


def briefed(ns):
    """The issues the written triage brief quotes, in brief order: [{"number", "title", "body"}] (#622: read the real brief)."""
    out, body = [], None
    for ln in (ns.sd / "briefs" / "triage.md").read_text().splitlines():
        m = HEADING.match(ln)
        if m:
            body = []
            out.append({"number": int(m.group(1)) if m.group(1) else m.group(2), "title": m.group(3), "body": body})
        elif body is not None and ln.startswith("    "):
            body.append(ln[4:])
        else:
            body = None
    return [{**c, "body": "\n".join(c["body"])} for c in out]


# --- backlog_followups_1411 -----------------------------------------------------------------------------------------
# sl backlog followups drafts each open follow-up as an issue, lints it, files it with --file and marks it (#1411).

@pytest.fixture
def created(monkeypatch, tmp_path):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.delenv("SUPERLITE_FLEET_ROLE", raising=False)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(feedback_privacy, "private_names", lambda repo: (["zebra-app"], ["devbox"]))
    calls = []

    def create(repo, title, body):
        calls.append((repo, title, body))
        return f"https://github.com/{repo}/issues/77"
    monkeypatch.setattr(backlog_followups, "create_issue", create)
    return calls


def seed(bk, *batches, **kw):
    d = {**backlog_state.default(), "repo": "o/r", "batches": list(batches), "approved_ship": APPROVED,
         "round": [b["id"] for b in batches], **kw}
    backlog_state.update(backlog_state.path(bk.root), lambda cur: cur.update(d))


def shipped(followups, **kw):
    return batch("B1", ["B1.py"], "shipped", pr=12, version="1.7.40", followups=followups, **kw)


# --- backlog_gone_996 -----------------------------------------------------------------------------------------------
# The fleet 'panes are gone' notice asks the worker's own machine and skips reported workers (#996).

REMOTE = {"name": "sl-r-w2", "state": "busy", "task": "T1", "sent": 3, "machine": "m1"}


def fake_listing(monkeypatch, result):
    seen = []
    def fake(sd, sync=True):
        seen.append((Path(sd), sync)); return result
    monkeypatch.setitem(sys.modules, "superlite.fleet.remote_worker", types.SimpleNamespace(states=fake))
    return seen


def later(monkeypatch):
    monkeypatch.setattr(backlog_run, "_now_ms", lambda: 5000 + backlog_run.GONE_MS)


# --- backlog_jira_208 -----------------------------------------------------------------------------------------------

ACLI = [{"key": "PIX-1", "fields": {"summary": "One", "description": {"type": "doc", "version": 1, "content": [
    {"type": "paragraph", "content": [{"type": "text", "text": "body one"}]}]}}},
    {"key": "PIX-2", "fields": {"summary": "Two", "description": None}}]
JB = {"id": "B1", "topic": "first", "issues": ["PIX-1", "PIX-2"], "files": ["a.py"], "depends": [], "decisions": []}


@pytest.fixture
def jk(bk, monkeypatch):
    bk.batches = [JB]
    bk.acli = []
    bk.ret = ACLI

    def acli(args):
        bk.acli.append(args)
        return bk.ret
    monkeypatch.setattr(backlog_base, "_acli", acli)
    return bk


# --- backlog_note_refs_1067 -----------------------------------------------------------------------------------------
# A standing note's outside paths are copied into the lead worktree's .superlite/briefs/ref/ and the note names the copies (#1067).

B = {"id": "B1", "topic": "t", "issues": [7], "files": ["a.py"], "answers": {}}
CTX = {"sl": "/x/sl", "backlog_md": "/x/backlog.md", "repo": "o/r", "approved": None, "titles": {"7": "Seven"}, "summaries": []}


@pytest.fixture
def w(tmp_path, monkeypatch):
    tmp = tmp_path.resolve(); home = tmp / "home"; home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(fleet_roles, "SKILLS", tmp / "plug" / "skills")
    wt = tmp / "wt"; (wt / ".superlite").mkdir(parents=True)
    other = home / "github" / "other"; (other / "docs").mkdir(parents=True)
    (other / "docs" / "spec.md").write_text("spec\n"); (other / "README.md").write_text("readme\n")
    return type("W", (), {"home": home, "wt": wt, "other": other, "ref": wt / ".superlite" / "briefs" / "ref", "tmp": tmp})


# --- backlog_owed_1389 ----------------------------------------------------------------------------------------------
# sl backlog owed: the round's unverified items, left-undone steps and follow-ups, with filed marks (#1389).

@pytest.fixture
def main_session(monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.delenv("SUPERLITE_FLEET_ROLE", raising=False)


def data(*batches, **kw):
    return {**backlog_state.default(), "repo": "o/r", "batches": list(batches), "approved_ship": APPROVED, **kw}


def shipped_owed(bid, **kw):
    return batch(bid, [f"{bid}.py"], "shipped", **kw)


def seed_owed(bk, d):
    backlog_state.update(backlog_state.path(bk.root), lambda cur: cur.update(d))


# --- backlog_plan_add_583 -------------------------------------------------------------------------------------------

APPROVED_PLAN_ADD = {"by": "AskUserQuestion", "time": "2026-01-01T00:00:00Z"}
NEW = {"id": "B1", "topic": "urgent", "issues": [2], "files": ["b.py"], "depends": [], "decisions": []}


def state(bk, st, extra=None):
    bk.batches = [{**BATCH, "issues": [1]}]
    cli_rc = bl.main(["plan"])
    assert cli_rc == 0

    def up(d):
        b = bs.batch(d, "B1")
        b["state"] = st
        d["approved_ship"] = APPROVED_PLAN_ADD
        d.update(extra or {})
    bs.update(bs.path(bk.root), up)
    bk.batches = [NEW]
    bk.gh.clear()


# --- backlog_plan_pin_433 -------------------------------------------------------------------------------------------
# sl backlog plan --issues takes GitHub numbers, and issues an earlier cap left out are ranked first (#433).

DIRECT = re.compile(r"repos/(?:\{owner\}/\{repo\}|o/r)/issues/(\d+)")


def rest(n, title, assoc="OWNER", state="open", pull=False, login="max"):
    """One issue as ISSUE_JQ shapes the REST answer of issues/N (#776)."""
    return {"number": n, "title": title, "body": f"body {n}", "author": {"login": login}, "authorAssociation": assoc,
            "state": state, "pull": pull}


def direct_reads(bk):
    return [int(DIRECT.fullmatch(a[1]).group(1)) for a in bk.gh if a[0] == "api" and len(a) > 1 and DIRECT.fullmatch(a[1])]


# --- backlog_plan_proposal_297 --------------------------------------------------------------------------------------

def write(bk, obj, name="fixed.json"):
    f = bk.root / name
    f.write_text(obj if isinstance(obj, str) else json.dumps(obj))
    return str(f)


# --- backlog_run ----------------------------------------------------------------------------------------------------

def git_run(replies):
    return lambda cmd, cwd: next((r for p, r in replies.items() if " ".join(cmd).startswith(p)), (0, ""))


GIT = {"git symbolic-ref": (0, "origin/main"), "git log": (0, "abc1234 T1 ship guard\ndef5678 T0 stubs"), "git status": (0, "M skills/x.py\n?? tests/y.py")}


def parked(bk, **kw):
    wt = bk.root / ".claude" / "worktrees" / "superlite-b1-t"; (wt / ".superlite").mkdir(parents=True, exist_ok=True)
    put(bk, b("B1", ["a.py"], "parked", reason="lead pane gone", lead="W7", agent="sl-m-W7", worktree=str(wt), **kw))
    return wt


def brief_of(wt):
    return (wt / ".superlite" / "briefs" / "lead.md").read_text()


def fleet_of(bk, wt, **workers):
    bk.fleets[str(wt / ".superlite")] = {"workers": workers}


# --- backlog_run_end_590 --------------------------------------------------------------------------------------------

HEAD = "run end: every batch shipped or parked; "


@pytest.fixture
def rk(tmp_path, monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    root = tmp_path / "main"
    (root / ".superlite").mkdir(parents=True)
    ns = types.SimpleNamespace(root=root, sd=root / ".superlite", calls=[], on=True, workers={}, result=0)

    def fmain(argv):
        ns.calls.append(argv)
        if isinstance(ns.result, BaseException):
            raise ns.result
        return ns.result
    monkeypatch.setitem(sys.modules, "superlite.fleet.cli", types.SimpleNamespace(main=fmain, hc=types.SimpleNamespace(agent_states=lambda: {}, HerdrError=Exception)))
    monkeypatch.setitem(sys.modules, "superlite.fleet.state", types.SimpleNamespace(is_on=lambda sd: ns.on, load=lambda sd: {"workers": ns.workers},
                                                                          name_of=lambda sd, wid, w: w.get("name") or wid))
    monkeypatch.setattr(backlog_run, "_root", lambda: root)
    monkeypatch.setattr(backlog_run, "_now_ms", lambda: 5000)
    monkeypatch.setattr(backlog_run, "sync_main", lambda root, repo="": [])
    return ns


def put_run_end(rk, *batches):
    backlog_state.update(backlog_state.path(rk.root), lambda d: d.update({"repo": "o/r", "approved_ship": APPROVED, "batches": list(batches)}))


def end(rk):
    return backlog_run.run_end(rk.root, rk.sd, backlog_state.path(rk.root))


# --- backlog_run_loop_673 -------------------------------------------------------------------------------------------

@pytest.fixture
def clock(monkeypatch):
    """A fake clock: sleep advances monotonic; sleeps are recorded."""
    t, slept = [0.0], []
    def sleep(s):
        slept.append(s); t[0] += s
    monkeypatch.setattr(backlog_run, "time", types.SimpleNamespace(monotonic=lambda: t[0], sleep=sleep, time=lambda: t[0]))
    return slept


# --- backlog_ship ---------------------------------------------------------------------------------------------------

B2 = {"batch": "B2", "lead": "W5", "agent": "sl-x-w5", "repo": "o/r"}


# --- backlog_ship_587_588 -------------------------------------------------------------------------------------------
# #587 (pushed branch merges, done only cleans up) and #588 (queue place, bare --wait, healthy waits) of sl backlog ship.

def pr(state="OPEN", merge="BEHIND", rollup=None, n=12):
    roll = [{"status": "IN_PROGRESS", "conclusion": ""}, {"status": "QUEUED", "conclusion": ""}] if rollup is None else rollup
    return (0, json.dumps({"number": n, "state": state, "mergeStateStatus": merge, "statusCheckRollup": roll}))


# --- backlog_ship_conflict_retry_1074_1075 --------------------------------------------------------------------------
# #1074: a lock rerun after a resolved CONFLICT compares the tree before the first sync; #1075: merge retries a transient GitHub error once.

def seq(sh, monkeypatch, trees=(), ships=()):
    """Wrap the sh fixture's _run: HEAD^{tree} answers pop from trees, maxapp ship answers pop from ships."""
    base, trees, ships = backlog_ship._run, list(trees), list(ships)
    sleeps = []

    def run(cmd, cwd, timeout=None):
        if cmd[:2] == ["git", "rev-parse"] and cmd[-1] == "HEAD^{tree}" and trees:
            sh.calls.append(cmd)
            return 0, trees.pop(0)
        if cmd[:2] == ["maxapp", "ship"] and ships:
            sh.calls.append(cmd)
            return ships.pop(0)
        return base(cmd, cwd, timeout)
    monkeypatch.setattr(backlog_ship, "_run", run)
    monkeypatch.setattr(backlog_ship, "_sleep", sleeps.append)
    return sleeps


# --- backlog_ship_done ----------------------------------------------------------------------------------------------

@pytest.fixture
def dn(sh, monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_ROLE", raising=False)
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    sh.stops = []
    monkeypatch.setitem(sys.modules, "superlite.fleet.cli", types.SimpleNamespace(stop=lambda sd, ids: sh.stops.append(("stop", ids))))
    def run(cmd, cwd, timeout=None):
        sh.calls.append(cmd); return (0, "")
    monkeypatch.setattr(backlog_shipped, "_run", run)
    return sh


def setb(sh, **kw):
    backlog_state.update(backlog_state.path(sh.root), lambda d: backlog_state.batch(d, "B1").update(kw))


# --- backlog_ship_from_main -----------------------------------------------------------------------------------------

SHIPPED = "pr https://github.com/o/r/pull/301\nmerged #301 as abc\n"


@pytest.fixture
def fm(sh, monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_ROLE", raising=False)
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    sh.stops = []
    monkeypatch.setitem(sys.modules, "superlite.fleet.cli", types.SimpleNamespace(stop=lambda sd, ids: sh.stops.append(("stop", ids))))
    def run(cmd, cwd, timeout=None):
        sh.calls.append(cmd); return (0, "")
    monkeypatch.setattr(backlog_shipped, "_run", run)
    setb(sh, state="parked", reason="merge denied", version="1.5.8")
    (sh.wt / "scripts" / "bump-version.sh").write_text("")
    (sh.wt / "package.json").write_text('{"version": "1.5.8"}')
    (sh.wt / ".version-bump.json").write_text(json.dumps({"files": [{"path": "package.json", "field": "version"}]}))
    sh.replies = {"git symbolic-ref": (0, "origin/main\n"), "git show origin/main:package.json": (0, '{"version": "1.5.7"}\n'),
                  "maxapp ship -C": (0, SHIPPED)}
    return sh


def go(capsys, *extra):
    return ship(capsys, "B1", "merge", "--from-main", *extra)


# --- backlog_ship_tree_639 ------------------------------------------------------------------------------------------
# #639: `sl backlog ship lock` says whether the sync changed the tree.

GIT_SHIP_TREE = ["git", "-c", "user.name=t", "-c", "user.email=t@e"]


def g(cwd, *args):
    return subprocess.run(GIT_SHIP_TREE + list(args), cwd=str(cwd), check=True, capture_output=True, text=True).stdout.strip()


def put_ship_tree(cwd, rel, text="x\n"):
    p = cwd / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    g(cwd, "add", rel)
    g(cwd, "commit", "-m", rel)


@pytest.fixture
def real(sh, tmp_path, monkeypatch):
    """The sh fixture with its worktree a real clone (branch feat, unpushed) of a bare origin."""
    origin, seed = tmp_path / "origin.git", tmp_path / "seed"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(origin)], check=True, capture_output=True)
    subprocess.run(["git", "clone", str(origin), str(seed)], check=True, capture_output=True)
    g(seed, "checkout", "-b", "main")
    put_ship_tree(seed, "a.txt")
    g(seed, "push", "origin", "main")
    subprocess.run(["rm", "-rf", str(sh.wt)], check=True)
    subprocess.run(["git", "clone", str(origin), str(sh.wt)], check=True, capture_output=True)
    with (sh.wt / ".git" / "info" / "exclude").open("a") as f:
        f.write(".superlite/\n")
    g(sh.wt, "checkout", "-b", "feat")
    put_ship_tree(sh.wt, "f.txt")
    sh.seed = seed

    def run(cmd, cwd, timeout=None):
        r = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr
    monkeypatch.setattr(backlog_ship, "_run", run)
    return sh


# --- backlog_start_note_504 -----------------------------------------------------------------------------------------

@pytest.fixture
def run(bk, monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(backlog_brief, "STANDING", {}, raising=False)
    ns = types.SimpleNamespace(routed=[], standing=[], exc=None, bk=bk)
    def main(argv):
        ns.routed.append(list(argv))
        ns.standing.append(dict(sys.modules["superlite.backlog.brief"].STANDING))
        if ns.exc:
            raise ns.exc
        return 0
    monkeypatch.setitem(sys.modules, "superlite.backlog.run", types.SimpleNamespace(main=main))
    monkeypatch.setitem(sys.modules, "superlite.backlog.brief", backlog_brief)
    p = bs.path(bk.root)
    def seed(d):
        d["batches"] = [{"id": "B1", "state": "planned", "issues": [1], "files": ["a.py"], "depends": [], "decisions": []}]
    bs.update(p, seed)
    return ns


def note(tmp_path, text, name="n.md"):
    f = tmp_path / name
    f.write_text(text)
    return f


# --- backlog_status_1377 --------------------------------------------------------------------------------------------
# backlog status shows only markers that hold now (#1377): header counts, answered questions, undone count.

WAIT = "sl backlog wait"
STOPPED = "lead W2 stopped: run sl backlog wait"


def doc(rows, **kw):
    return {**backlog_state.default(), "repo": "o/r", "batches": rows, "approved_ship": APPROVED, **kw}


def running(**kw):
    return b("B2", ["b.py"], "running", **{"lead": "W2", "since": 1000, **kw})


def row_next(lines):
    return next(x for x in lines if x.startswith("B2 | ")).split(" | ")[-1]


# --- backlog_sync_590 -----------------------------------------------------------------------------------------------

TAIL = "; triage reads the local files"


def git(cwd, *args):
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True)
    return r.stdout.strip()


def commit(cwd, name, text="x"):
    (Path(cwd) / name).write_text(text)
    git(cwd, "add", name)
    git(cwd, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", name)


@pytest.fixture
def repos(tmp_path, monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    o = tmp_path / "o.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(o)], check=True)
    seed = tmp_path / "seed"
    subprocess.run(["git", "clone", "-q", str(o), str(seed)], check=True, capture_output=True)
    git(seed, "checkout", "-q", "-b", "main")
    commit(seed, "a.txt", "a")
    git(seed, "push", "-q", "origin", "main")
    root, other = tmp_path / "root", tmp_path / "other"
    for d in (root, other):
        subprocess.run(["git", "clone", "-q", str(o), str(d)], check=True, capture_output=True)
    for d in (root, other):
        git(d, "config", "user.name", "t")
        git(d, "config", "user.email", "t@t")

    def push(n):
        for i in range(n):
            commit(other, f"n{i}.txt", str(i))
        git(other, "push", "-q", "origin", "main")
    return type("R", (), {"root": root, "other": other, "o": o, "tmp": tmp_path, "push": staticmethod(push)})


# --- backlog_sync_corrections_1479 ----------------------------------------------------------------------------------
# backlog's main checkout sync allows an uncommitted corrections file (#1479).

C = "docs/superlite/corrections.md"


def write_sync_corrections(root, *items):
    (root / C).write_text("".join(f"- {x}\n" for x in items))


@pytest.fixture
def tracked(repos):  # noqa: F811
    (repos.other / "docs/superlite").mkdir(parents=True)
    commit(repos.other, C, "- A\n")
    git(repos.other, "push", "-q", "origin", "main")
    git(repos.root, "pull", "-q", "--ff-only")
    return repos


def incoming(r, *items):
    write_sync_corrections(r.other, *items)
    git(r.other, "commit", "-q", "-am", "corrections")
    git(r.other, "push", "-q", "origin", "main")
