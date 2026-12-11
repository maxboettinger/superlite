"""Shared helpers: fleet worlds, fake herdr clients and account rows."""

import contextlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import types
from typing import Any
import pytest

from helpers import SCRIPTS, make_plan
from helpers import ENTRY  # noqa: E402 | runs one packaged tool: [python, ENTRY, <tool>]


from _fixtures import FIXTURES
from superlite.fleet import panes as _fleet_panes
from superlite.fleet import wire as _fleet_wire
from superlite.fleet import cli as fleet
from superlite.fleet import io as fleet_io
from superlite.workflow import dispatch
from superlite.fleet import io as fio
from superlite.fleet import state as fs
from superlite.fleet import io
from superlite.fleet import remote_collect as frc
from superlite.fleet import remote_shell as _fleet_remote_shell
from superlite.fleet import remote as fr
from superlite.fleet import remote_worker as rw
from superlite.gitops import trees


# --- from test_accounts.py ------------------------------------------------------------------------------------

LIMIT_KEYS = {"kind", "label", "percent", "severity", "resets_at", "cap_percent"}

LABELS = {"session": "Current session", "weekly_all": "Current week (all models)"}


def lim(kind, percent, label=None, cap=None):
    """One limit in the shape of `claude-profile usage --json` schema 1."""
    return {"kind": kind, "label": label or LABELS.get(kind, kind), "percent": percent, "severity": "ok",
            "resets_at": "2026-11-10T20:59:59+00:00", "cap_percent": cap}


def acc(name, n, *extra, **limits) -> dict[str, Any]:
    return {"name": name, "n": n, "email": "", "plan": "Ultra", "error": None,
            "limits": [lim(k, v) for k, v in limits.items()] + list(extra)}


# --- from test_fleet.py ---------------------------------------------------------------------------------------

REAL = os.environ.get("SUPERLITE_REAL") == "1"


class FakeHerdr:
    """Swappable fake of herdr_client: records calls, scripted failures. The seam check (SUPERLITE_REAL=1) runs the real module against the fake binary of T3."""
    def __init__(self):
        self.calls, self.start_error, self.screen, self.prompt_state = [], None, "READY\n", "done"
        self.screen_after = None
        self.create_error = None
        self.split_error = None
        self.gone, self.state_error = set(), None  # agent names that no longer exist; a scripted agent_state failure code
        self.layout, self.agent_rows, self.tab_panes = None, [], []  # scripted pane_layout and agents replies; panes of the newest tab
        self.HerdrError = type("HerdrError", (Exception,), {"__init__": lambda s, code, message="": (setattr(s, "code", code), setattr(s, "message", message), None)[-1]})
    def create_workspace(self, label, cwd, env_vars):
        if self.create_error: raise self.HerdrError(self.create_error, "missing")
        self.calls.append(("create_workspace", label, env_vars)); self.tab_panes = ["w6:p1"]; return ("w6", "w6:p1")
    def split_pane(self, pane_id, direction, cwd, env_vars):
        self.calls.append(("split_pane", pane_id, direction))
        if self.split_error: e, self.split_error = self.split_error, None; raise self.HerdrError(e, "pane gone")
        pane = f"w6:p{len(self.calls) + 1}"; self.tab_panes.append(pane); return pane
    def create_tab(self, workspace_id, cwd, env_vars):
        self.calls.append(("create_tab", workspace_id)); pane = f"w6:p{len(self.calls) + 1}"; self.tab_panes = [pane]
        return (f"w6:t{len(self.calls)}", pane)
    def pane_layout(self, pane_id):
        self.calls.append(("pane_layout", pane_id))
        return self.layout if self.layout is not None else [{"pane_id": p, "rows": 64, "cols": 73} for p in self.tab_panes]
    def agent_state(self, name):  # a read, not logged
        if name in self.gone: raise self.HerdrError("agent_not_found", "agent target not found")
        if self.state_error: raise self.HerdrError(self.state_error, "x")
        return "idle"
    def agents(self): return list(self.agent_rows)  # a read, not logged: the call-order tests stay as they are
    def agent_states(self): return {x["name"]: x["agent_status"] for x in self.agent_rows}  # a read, not logged; the real client derives it from agents()
    def start_agent(self, name, pane_id, argv, timeout_ms=90000):
        self.calls.append(("start_agent", name, argv))
        if self.start_error: e, self.start_error = self.start_error, None; raise self.HerdrError(e, "blocked during startup")
        return "idle"
    def read_screen(self, name, lines=40, source="visible"):
        self.calls.append(("read_screen", name))
        if self.screen_after is not None and any(c[0] == "send_keys" for c in self.calls): return self.screen_after
        return "\n".join(self.screen.splitlines()[-lines:]) + "\n"  # like herdr: the bottom `lines` rows of the pane
    def prompt(self, name, text, until, timeout_ms): self.calls.append(("prompt", name, text)); return self.prompt_state
    def send_keys(self, name, keys): self.calls.append(("send_keys", name, keys))
    def wait_state(self, name, until, timeout_ms): self.calls.append(("wait_state", name, until)); return "idle"
    def exit_agent(self, name, slash=False): self.calls.append(("exit_agent", name))
    def close_pane(self, pane_id):
        self.calls.append(("close_pane", pane_id))
        if pane_id in self.tab_panes: self.tab_panes.remove(pane_id)
    def close_workspace(self, ws): self.calls.append(("close_workspace", ws))
    def on(self, machine):
        import contextlib
        @contextlib.contextmanager
        def cm():
            if machine: self.calls.append(("on", machine))
            try: yield
            finally:
                if machine: self.calls.append(("off", machine))
        return cm()
    def machines(self): return [{"label": "box"}]
    def machine_status(self, label, timeout_ms=10000): return "reachable"
    def call(self, args, timeout_ms=30000, env=None): self.calls.append(("call", args)); return {}  # pane rename


def patch_herdr(monkeypatch, fh) -> None:
    """Every module that holds the herdr client as `hc` gets the fake."""
    for module in (fleet, _fleet_panes, _fleet_wire, fleet_io):
        monkeypatch.setattr(module, "hc", fh)


@pytest.fixture
def world(tmp_path, monkeypatch):
    proj = tmp_path / "proj"; (proj / ".superlite").mkdir(parents=True); sd = proj / ".superlite"
    monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)
    monkeypatch.delenv("GH_CONFIG_DIR", raising=False)
    (sd / "prime.md").write_text("rules\nReply READY\n"); (sd / "prime-haiku.md").write_text("mini\nReply READY\n")
    plan = make_plan(proj, [{"id": "T1", "owns": "src/a.py"}])
    fh = FakeHerdr()
    if not REAL:
        patch_herdr(monkeypatch, fh)
    else:
        fake_bin = FIXTURES / "fleet" / "herdr"
        monkeypatch.setenv("SUPERLITE_HERDR_BIN", str(fake_bin)); monkeypatch.setenv("FAKE_HERDR_LOG", str(tmp_path / "h.log"))
    usage = {"accounts": [acc("claude1", 1, weekly_all=64), acc("claude3", 3, weekly_all=3)]}
    listing = {"accounts": [{"name": "claude1", "dir": "/u/.claude-account1"}, {"name": "claude3", "dir": "/u/.claude-account3"}]}
    monkeypatch.setattr(fleet.ac, "read_usage", lambda env=None: usage); monkeypatch.setattr(fleet.ac, "read_listing", lambda env=None: listing)
    monkeypatch.chdir(proj)
    return types.SimpleNamespace(proj=proj, sd=sd, plan=plan, fh=fh, usage=usage)


# --- from test_fleet_for_dispatch.py --------------------------------------------------------------------------


@pytest.fixture
def dwld(world, monkeypatch):
    """Fake dispatch by default (the lines are scripted through `dwld.lines`); real dispatch.run when SUPERLITE_REAL=1."""
    if not REAL:
        monkeypatch.setattr(fleet_io, "hc", world.fh)  # send talks to the same fake herdr as spawn
        monkeypatch.setattr(_fleet_wire, "hc", world.fh)
    w = types.SimpleNamespace(**vars(world), lines=[], evict={}, tasks_plan=make_plan(world.proj, [{"id": t, "owns": f"src/{t.lower()}.py"} for t in ("T1", "T2", "T3", "T4", "T5")], name="plan2.md"))
    if not REAL:
        monkeypatch.setattr(dispatch, "run", lambda *a, **k: (list(w.lines), dict(w.evict)))
    return w


def _go(w):
    return fleet.main(["spawn", "--for-dispatch", "--plan", str(w.tasks_plan)])


@pytest.fixture
def brief_calls(monkeypatch):
    """T5's `fleet_io.send_brief`, faked (it may not exist yet): records its calls, prints the line T5 prints, returns the label."""
    calls = []
    def send_brief(sd, wid, brief, label=""):
        calls.append((sd, wid, brief, label)); print(f"{wid} {label} sent"); return label
    monkeypatch.setattr(fleet_io, "send_brief", send_brief, raising=False)
    return calls


# --- from test_fleet_for_review_422.py ------------------------------------------------------------------------

PLAN = """# Plan
**Goal:** test.

```mermaid
%% taskgraph
flowchart LR
  T3 --> T4
```

## cli

### T3 first · Complexity 3 (O-1) · Est. context 40k
**Owns:** src/a.py

## Core lib

### T4 second · Complexity 3 (O-1) · Est. context 40k
**Owns:** src/b.py
"""


@pytest.fixture
def fleet_for_review_rw(world, monkeypatch, capsys):
    """Plan with sections, T3 committed; spawn and send_brief faked."""
    plan = world.proj / "rplan.md"; plan.write_text(PLAN)
    fleet.main(["on"]); capsys.readouterr()
    sd = world.sd
    (sd / "progress.md").write_text("- commit T3 abc1234 first\n")
    r = type("R", (), {})(); r.sd, r.plan, r.spawns, r.sends, r.err, r.briefs = sd, plan, [], [], None, []; r.gates = []
    def spawn(sd_, plan_, tier, project, cfg=None, env=None, role="implementer", over=False, machine_wait=100.0):
        r.spawns.append(role); r.gates.append((over, machine_wait))
        with fs.locked(sd_):
            d = fs.load(sd_); d["workers"]["W4"] = {"id": "W4", "role": role, "state": "ready"}; fs.save(sd_, d)
        return {"id": "W4"}
    def send_brief(sd_, wid, brief, label=""):
        if r.err: raise r.err
        r.sends.append((sd_, wid, brief, label)); return label
    monkeypatch.setattr(fleet, "spawn", spawn); monkeypatch.setattr(fio, "send_brief", send_brief)
    def fake_brief(sd_, plan_, tasks, sl, root, package=None):
        r.briefs.append((list(tasks), package)); return f"BRIEF {tasks} {package}\n"
    monkeypatch.setattr(fio, "review_brief", fake_brief)
    r.world = world
    return r


# --- from test_fleet_io.py ------------------------------------------------------------------------------------


class FleetIoFakeHerdr:
    def __init__(self): self.calls, self.states, self.screen, self.gone = [], [{"sl-proj-w1": "working", "sl-proj-w2": "working"}], "prompt text\n> Allow once?\n", set()
    def agent_state(self, name):
        self.calls.append(("agent_state", name))
        if name in self.gone: raise self.HerdrError("agent_not_found", "agent target not found")
        return "idle"
    def prompt(self, name, text, until, timeout_ms): self.calls.append(("prompt", name, text, until)); return "working"
    def wait_state(self, name, until, timeout_ms):
        if list(until) == ["idle", "done"]: raise self.HerdrError("timeout", "still working")
        return "idle"
    def agent_states(self): self.calls.append(("agent_states",)); return self.states.pop(0) if len(self.states) > 1 else self.states[0]
    def read_screen(self, name, lines=40, source="visible"): self.calls.append(("read_screen", name)); return self.screen
    def send_keys(self, name, keys): self.calls.append(("send_keys", name, keys))
    def call(self, args, timeout_ms=30000, env=None): self.calls.append(("call", args)); return {}  # pane rename
    def on(self, machine):
        import contextlib
        @contextlib.contextmanager
        def cm():
            self.calls.append(("on", machine)); yield
        return cm()
    HerdrError = io.hc.HerdrError  # the real class, so a fake raise takes what the real one takes: (code, message) (#1355)


@pytest.fixture
def fleet_io_world(tmp_path, monkeypatch):
    proj = tmp_path / "proj"; sd = proj / ".superlite"; (sd / "fleet").mkdir(parents=True)
    plan = make_plan(proj, [{"id": "T3", "title": "c", "owns": "src/c.py, tests/test_c.py"}, {"id": "T4", "title": "d", "owns": "src/d.py"}])
    (sd / "fleet.json").write_text(json.dumps({"on": True, "label": "sl:x", "workspace_id": "w6", "root_pane": "w6:p1", "accounts": ["claude1"], "next": 3,
        "workers": {"W1": {"name": "sl-proj-w1", "pane_id": "w6:p1", "account": "claude1", "agent": "superlite:implementer", "tier": "sonnet", "state": "ready", "task": None, "started": 1000},
                    "W2": {"name": "sl-proj-w2", "pane_id": "w6:p2", "account": "claude1", "agent": "superlite:implementer", "tier": "sonnet", "state": "ready", "task": None, "started": 1000}}}))
    (sd / "pool.json").write_text(json.dumps({"agents": [{"id": "W1", "tier": "sonnet", "tasks": [], "files": [], "context_k": 20, "idle_min": 0, "busy": False, "backend": "herdr"},
                                                        {"id": "W2", "tier": "sonnet", "tasks": [], "files": [], "context_k": 20, "idle_min": 0, "busy": False, "backend": "herdr"}]}))
    fh = FleetIoFakeHerdr(); monkeypatch.setattr(io, "hc", fh); monkeypatch.setattr(_fleet_wire, "hc", fh); monkeypatch.chdir(proj)
    clock = types.SimpleNamespace(t=[2_000_000])
    monkeypatch.setattr(_fleet_wire, "now_ms", lambda: clock.t[0]); monkeypatch.setattr(_fleet_wire, "sleep", lambda s: clock.t.__setitem__(0, clock.t[0] + int(s * 1000)))
    return types.SimpleNamespace(proj=proj, sd=sd, plan=plan, fh=fh, clock=clock)


# --- from test_fleet_remote_collect.py ------------------------------------------------------------------------

TREE = str(FIXTURES / "fleet" / "remote-tree")

NAME = "p-1a2b3c/W2"

REF = "refs/superlite/remote/p-1a2b3c/W2/stop"


def git(cwd, *a):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd, capture_output=True, text=True, env=env, check=True).stdout.strip()


@pytest.fixture
def env(tmp_path, monkeypatch):
    home = tmp_path / "home"; home.mkdir()
    th = tmp_path / "trees"; th.mkdir()
    proj = tmp_path / "proj"; (proj / "src").mkdir(parents=True)
    git(proj, "init", "-q")
    (proj / "src" / "a.py").write_text("one\n")
    (proj / "docs").mkdir(); (proj / "docs" / "n.md").write_text("n\n")
    git(proj, "add", "-A"); git(proj, "commit", "-q", "-m", "base")
    start = git(proj, "rev-parse", "HEAD")
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    monkeypatch.setenv("FAKE_TREE_HOME", str(th))
    (home / "machine.json").write_text(json.dumps({"remote_tree": [TREE]}))
    sd = proj / ".superlite"; sd.mkdir()
    return type("E", (), {"trees": th, "proj": proj, "sd": sd, "start": start})


def worker(env, write=True, owns=("src/*.py",), snap="UNSET", machine="box"):
    remote = {"label": "box", "name": NAME, "project": str(env.proj), "start": env.start, "snapshot_ref": REF, "write": write, "owns": list(owns) if owns is not None else None}
    rec = {"state": "idle", "role": "implementer"}
    if machine:
        rec.update(machine=machine, remote=remote)
    fs.save(env.sd, {**fs.default(), "workers": {"W2": rec}})
    if snap != "UNSET":
        d = env.sd / "remote" / "W2"; d.mkdir(parents=True, exist_ok=True)
        lines = [{"ev": "stop", "agent_id": "W2"}] if snap is None else [{"ev": "stop", "agent_id": "W2", "snapshot": "old"}, {"ev": "stop", "agent_id": "W2", "snapshot": snap}]
        (d / "metrics.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))


def host_snapshot(env, files):
    host = env.trees / "p-1a2b3c" / "W2"
    git(env.proj, "clone", "-q", str(env.proj), str(host))
    for f, text in files.items():
        (host / f).parent.mkdir(parents=True, exist_ok=True)
        (host / f).write_text(text)
    git(host, "add", "-A"); git(host, "commit", "-q", "-m", "snap")
    sha = git(host, "rev-parse", "HEAD")
    git(host, "update-ref", REF, sha)
    return sha


def report():
    return {"status": "DONE", "files": ["src/a.py"], "concerns": []}


# --- from test_fleet_remote_collect_984.py --------------------------------------------------------------------


def task_worker(env, sha):
    worker(env, snap=sha)
    d = fs.load(env.sd)
    d["workers"]["W2"]["task"] = "T1"
    fs.save(env.sd, d)


def stop(env):
    d = fs.load(env.sd)
    d["workers"]["W2"]["state"] = "stopped"
    fs.save(env.sd, d)


def claim(env, *files):
    with open(env.sd / "progress.md", "a") as f:
        for x in files:
            f.write(f"Ruling: T1 also commits {x} - granted\n")


def saved_dir(env):
    return env.sd / "remote" / "W2" / "skipped" / "T1"


def collect_change(env, change):
    """Collect a snapshot whose host tree `change(host)` edits beyond src/a.py."""
    host_snapshot(env, {"src/a.py": "two\n"})
    host = env.trees / "p-1a2b3c" / "W2"
    change(host)
    git(host, "commit", "-q", "-m", "more")
    sha = git(host, "rev-parse", "HEAD")
    git(host, "update-ref", REF, sha)
    task_worker(env, sha)
    out = frc.collect(env.sd, "W2", report())
    stop(env)
    return out


# --- from test_fleet_remote_recheckpoint_1494.py --------------------------------------------------------------

FLEET_REMOTE_RECHECKPOINT_PLAN = "# Plan\n\n### T1 · one · Complexity 2 · Est. context 20k\n\n**Owns:** `src/a.py`\n"

BRIEF = "# Fix F-T1-1 · tier 1 · task T1\nTask: T1 · Owns: src/a.py\n\nFindings:\n- F-T1-1 src/a.py:1 - wrong - fix it (tier 1, from FR1)\n"

BUILT, FIXED = "A = 1\n", "A = 2\n"  # commit_task imports a changed .py file


@pytest.fixture(autouse=True)
def checkpoint_mode(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "0")  # the default mode: hidden checkpoints, the tree and HEAD left alone
    monkeypatch.setenv("SUPERLITE_PROBE_RUN", str(tmp_path / "no_probe.py"))


def commit(env, *args):  # the lead's own commit_task call
    return subprocess.run([sys.executable, str(ENTRY), "commit_task", *args, "--plan", str(env.sd)], cwd=env.proj, capture_output=True, text=True)


def entries(env, task="T1"):
    return [e for e in json.loads((env.sd / "checkpoints.json").read_text())["entries"] if e["task"] == task]


def built(env):  # T1 built src/a.py and is checkpointed, as before a final review
    git(env.proj, "config", "user.name", "t"); git(env.proj, "config", "user.email", "t@t")
    (env.sd / "plan.md").write_text(FLEET_REMOTE_RECHECKPOINT_PLAN, encoding="utf-8")
    (env.proj / "src" / "a.py").write_text(BUILT)
    r = commit(env, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    return entries(env)[-1]["sha"]


def fixed(env, files):  # the host tree: the start commit holds the files as on disk, the fixer's commit on top
    host = env.trees / NAME
    git(env.proj, "clone", "-q", str(env.proj), str(host))
    (host / "src" / "a.py").write_text(BUILT)
    git(host, "add", "-A"); git(host, "commit", "-q", "-m", "start")
    start = git(host, "rev-parse", "HEAD")
    for f, text in files.items():
        (host / f).parent.mkdir(parents=True, exist_ok=True)
        (host / f).write_text(text)
    git(host, "add", "-A"); git(host, "commit", "-q", "-m", "fix")
    sha = git(host, "rev-parse", "HEAD")
    git(host, "update-ref", REF, sha)
    return start, sha


def fixer(env, start, snap, brief=BRIEF, role="fixer"):
    p = env.sd / "briefs" / "F-T1-1.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(brief, encoding="utf-8")
    remote = {"label": "box", "name": NAME, "project": str(env.proj), "start": start, "snapshot_ref": REF, "write": True, "owns": None}
    fs.save(env.sd, {**fs.default(), "workers": {"W2": {"state": "busy", "role": role, "task": "F-T1-1", "brief": str(p), "machine": "box", "remote": remote}}})
    d = env.sd / "remote" / "W2"; d.mkdir(parents=True, exist_ok=True)
    (d / "metrics.jsonl").write_text(json.dumps({"ev": "stop", "agent_id": "W2", "snapshot": snap}) + "\n")


def done(files=("src/a.py",), status="DONE"):
    return {"status": status, "files": list(files), "concerns": []}


# --- from test_fleet_remote_worker.py -------------------------------------------------------------------------


class Routed(FakeHerdr):
    """Records ("on", m) / ("off", m) around the calls made inside `on(m)`."""
    def __init__(self):
        super().__init__(); self.agent_map, self.list_error = {}, False
    @contextlib.contextmanager
    def on(self, m):
        self.calls.append(("on", m))
        try: yield
        finally: self.calls.append(("off", m))
    def agent_states(self):
        self.calls.append(("agent_states",))
        if self.list_error: raise self.HerdrError("timeout", "x")
        return dict(self.agent_map)
    def inside(self):
        """The calls made inside an on-block, and whether any call stood outside one."""
        depth, inside, outside = 0, [], []
        for c in self.calls:
            if c[0] == "on": depth += 1
            elif c[0] == "off": depth -= 1
            else: (inside if depth else outside).append(c)
        return inside, outside


@pytest.fixture
def fleet_remote_worker_world(tmp_path, monkeypatch):
    home = tmp_path / "home"; home.mkdir(); th = tmp_path / "rh" / ".maxapp" / "trees"; th.mkdir(parents=True)
    proj = tmp_path / "proj"; sd = proj / ".superlite"; (sd / "briefs").mkdir(parents=True)
    monkeypatch.setenv("SUPERLITE_HOME", str(home)); monkeypatch.setenv("FAKE_TREE_HOME", str(th / "proj")); monkeypatch.setenv("FAKE_TREE_LOG", str(tmp_path / "log"))
    monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)
    for k in ("GH_CONFIG_DIR", "GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN"): monkeypatch.delenv(k, raising=False)
    (home / "machine.json").write_text(json.dumps({"remote_tree": [TREE]}))
    monkeypatch.setattr(fr, "secrets", types.SimpleNamespace(token_hex=lambda n: "abc123"))  # one tree name per (sd, wid) for the lookups below
    fh = Routed()
    for m in (fleet, rw, fio, _fleet_panes, _fleet_wire, _fleet_remote_shell): monkeypatch.setattr(m, "hc", fh)
    panes = []
    def open_pane(sd_, wid, cwd, env, record, machine=None):
        panes.append({"wid": wid, "cwd": cwd, "env": env, "machine": machine, "outside": [c for c in fh.calls]})
        with fs.locked(sd_):
            d = fs.load(sd_); d["workers"][wid] = {**record, "pane_id": "w6:p1"}; fs.save(sd_, d)
        return "w6:p1"
    monkeypatch.setattr(_fleet_panes, "open_pane", open_pane)
    ssh = tmp_path / "ssh"; ssh.write_text(f"#!/bin/sh\nprintf %s {tmp_path / 'rh'}\n"); ssh.chmod(0o755)
    monkeypatch.setenv("SUPERLITE_SSH", str(ssh)); monkeypatch.setattr(fr.hc, "machines", lambda: [{"label": "box", "target": "box", "enabled": True}])
    monkeypatch.setattr(fr, "check", lambda label: "unreachable: ssh: refused" if label == "down" else "")
    genv = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    def git(*a): return subprocess.run(["git", "-C", str(proj), *a], capture_output=True, text=True, check=True, env=genv).stdout.strip()
    git("init", "-q"); (proj / "kept.txt").write_text("old\n"); (proj / "gone.txt").write_text("x\n")
    git("add", "kept.txt", "gone.txt"); git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")
    base = git("rev-parse", "HEAD")
    monkeypatch.setattr(trees, "base_commit", lambda root: base)
    root = tmp_path / "superlite-root"; root.mkdir()  # no .git: the lookup must not depend on the real checkout
    monkeypatch.setattr(rw, "SUPERLITE_ROOT", str(root))
    monkeypatch.setattr(fr, "plugin", lambda label, r, timeout_s=120: fr.push(label, r, "plugin/abc123", "abc123", [], timeout_s))
    monkeypatch.setattr(rw.routing, "load_cfg", lambda *a, **k: dict(rw.routing.FALLBACK))
    picks = []
    def pick(sd_, label, model, env, remote_home, local_home=None):
        picks.append({"label": label, "model": model, "remote_home": remote_home})
        return ("claude2@box", "/rh/.cfg2") if world_cfg.get("cdir") else ("claude1@box", None)
    world_cfg = {}
    monkeypatch.setattr(rw, "pick", pick)
    monkeypatch.setattr(rw, "_took", lambda *a, **k: True)
    monkeypatch.chdir(proj)
    return type("W", (), {"git": staticmethod(git), "proj": proj, "sd": sd, "fh": fh, "panes": panes, "trees": th / "proj", "tmp": tmp_path, "picks": picks, "cfg": world_cfg, "base": base})


def record(world, wid="W1"):
    return json.loads((world.sd / "fleet.json").read_text())["workers"][wid]


def plan_for(world, owns="src/a.py"):
    (world.sd / "prime.md").write_text(f"Root: {world.proj}\nplan {world.sd}/plan.md\n")
    p = make_plan(world.proj, [{"id": "T3", "owns": owns}])
    return Path(p)


# --- from test_fleet_usage_unknown_917.py ---------------------------------------------------------------------

REAL_READ_USAGE = fleet.ac.read_usage  # the world fixture replaces it; these tests run the real fallback

ERR = "not signed in with a Claude subscription (run {} auth login)"

DIRS = {"claude1": "/u/.claude-account1", "claude3": "/u/.claude-account3"}


def unreadable(name, n):
    a = acc(name, n)
    a["error"], a["limits"] = ERR.format(name), []
    return a


@pytest.fixture
def usage(world, monkeypatch):
    """Serve `report` through the real read_usage; the coordinator runs on claude3 unless a test says otherwise."""
    box = {"report": {"accounts": []}}
    monkeypatch.setattr(fleet.ac, "_run", lambda sub, env: box["report"])
    monkeypatch.setattr(fleet.ac, "read_usage", REAL_READ_USAGE)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", DIRS["claude3"])
    fleet.main(["on", "--accounts", "claude1,claude3"])
    return box


def remember(name, minutes_ago, **limits):
    f = fleet.ac._store()
    f.parent.mkdir(parents=True, exist_ok=True)
    last = json.loads(f.read_text()) if f.exists() else {}
    stored = acc(name, int(name[-1]), **limits)
    for x in stored["limits"]:
        x["resets_at"] = "2999-01-01T00:00:00+00:00"  # a limit whose window has not reset yet
    last[name] = {"at": time.time() - minutes_ago * 60, "account": stored}
    f.write_text(json.dumps(last))
