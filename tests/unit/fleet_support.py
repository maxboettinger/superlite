"""Helpers that more than one unit test module uses (fleet)."""
from __future__ import annotations

import json
import os
import pytest
import socket
import subprocess
import types
from datetime import datetime, timezone
from pathlib import Path

from _fixtures import FIXTURES
from helpers import make_plan
from helpers.fleet import acc, fleet, fleet_io_world, frc, fs, io, NAME, REF, world

from superlite.backends import herdr as herdr_client
from superlite.core import machine_load
from superlite.fleet import (
    adapters as fleet_adapters, cli as fleet_cli, io as fleet_io, layer as fleet_layer, lead as fleet_lead,
    panes as fleet_panes, placement as fleet_placement, remote as fleet_remote, remote_worker as fleet_remote_worker,
    restore as fleet_restore, roles as fleet_roles, state as fleet_state, wire as fleet_wire, worker_backend,
)
from superlite.gitops import trees
from superlite.orchestrator import pool


# --- fleet ----------------------------------------------------------------------------------------------------------

def _three_accounts(world, monkeypatch):
    usage = {"accounts": [acc("claude1", 1, weekly_all=10), acc("claude2", 2, weekly_all=30), acc("claude3", 3, weekly_all=20)]}
    listing = {"accounts": [{"name": f"claude{i}", "dir": f"/u/.claude-account{i}"} for i in (1, 2, 3)]}
    monkeypatch.setattr(fleet_cli.ac, "read_usage", lambda env=None: usage); monkeypatch.setattr(fleet_cli.ac, "read_listing", lambda env=None: listing)


# --- fleet_brief_outside_1015 ---------------------------------------------------------------------------------------
# fleet spawn refuses a brief naming paths outside the project, the run folder and the plugin skills folder, before any pane starts (#1015).

@pytest.fixture
def roots(tmp_path, monkeypatch):
    proj = tmp_path / "proj"; sd = proj / ".superlite"; sd.mkdir(parents=True)
    (proj / "docs").mkdir(); (proj / "docs" / "x.md").write_text("x")
    skills = tmp_path / "plug" / "skills"; (skills / "a").mkdir(parents=True); (skills / "a" / "SKILL.md").write_text("x")
    other = tmp_path / "other"; other.mkdir(); (other / "spec.md").write_text("spec")
    monkeypatch.setattr(fleet_roles, "SKILLS", skills)
    return types.SimpleNamespace(proj=proj, sd=sd, skills=skills, other=other, tmp=tmp_path)


def _other(tmp_path):
    other = tmp_path / "other"; other.mkdir(); (other / "spec.md").write_text("s")
    return other


def _brief(world, text, name="R1.md"):
    b = world.sd / "briefs" / name; b.parent.mkdir(exist_ok=True); b.write_text(text)
    return b


# --- fleet_for_dispatch ---------------------------------------------------------------------------------------------
# `fleet spawn --for-dispatch` (#181): one call per dispatch round runs dispatch, spawns a worker per `fresh` line and sends each line's tasks.

FRESH = "fresh tier=sonnet agent=superlite:implementer"


# --- fleet_io -------------------------------------------------------------------------------------------------------

def transcript(path, text):
    path.write_text(json.dumps({"type": "user", "message": {"content": "task"}}) + "\n" + json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}) + "\n")


def rec(path, *items):
    path.write_text("".join(json.dumps(i) + "\n" for i in items), encoding="utf-8")


def user(content, **kw): return {"type": "user", "message": {"role": "user", "content": content}, **kw}


def assistant(*blocks): return {"type": "assistant", "message": {"role": "assistant", "content": [b if isinstance(b, dict) else {"type": "text", "text": b} for b in blocks]}}


HOOK = user("Stop hook feedback:\n[command hook 1]: session-leftovers-check: this session would leave behind:\n- 1 uncommitted file", isMeta=True)


# --- #237: a stop record ends the wait whatever Herdr says; a turn without a report is UNKNOWN with the pane's last lines
def stop_at(world, tr, t, last=""):
    (world.sd / "metrics.jsonl").write_text(json.dumps({"ev": "stop", "t": t, "agent_id": "W1", "type": "x", "transcript": str(tr), "last": last}) + "\n")


# --- fleet_io_ask_470 -----------------------------------------------------------------------------------------------

def prompts(world):
    return [c for c in world.fh.calls if c[0] == "prompt"]


def setw(world, wid, **kw):
    p = world.sd / "fleet.json"; data = json.loads(p.read_text()); data["workers"][wid].update(kw); p.write_text(json.dumps(data))


# --- fleet_io_b87 ---------------------------------------------------------------------------------------------------

def script(world, *outcomes, state=None):
    class Err(world.fh.HerdrError):
        def __init__(self, code, message=""):
            super().__init__(code, message)
    records, queue = [], list(outcomes)

    def prompt(name, text, until, timeout_ms):
        records.append(text)
        o = queue.pop(0)
        if o == "ok":
            return "working"
        raise Err(*o)

    def agent_state(name):
        if isinstance(state, Exception) or state is None:
            raise Err("timeout", "no state")
        return state
    world.fh.prompt, world.fh.agent_state = prompt, agent_state
    return records


def lead(world, last_status):
    fj = json.loads((world.sd / "fleet.json").read_text())
    lsd = world.proj / "wt" / ".superlite"
    (lsd / "briefs").mkdir(parents=True)
    (lsd / "briefs" / "lead.md").write_text("brief")
    fj["workers"]["W1"].update({"role": "lead", "worktree": "/wt/b1", "lead_sd": str(lsd), "sent": 50})
    (world.sd / "fleet.json").write_text(json.dumps(fj))
    rows = [{"ev": "stop", "t": 100, "agent_id": "W1", "transcript": "/u/p/-wt-b1/s.jsonl", "last": last_status},
            {"ev": "stop", "t": 200, "agent_id": "W1", "transcript": "/u/p/-tmp-x-scratchpad/s.jsonl", "last": "READY"}]
    (world.sd / "metrics.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return lsd


# --- fleet_io_seam_2a -----------------------------------------------------------------------------------------------

class FakeBackend:
    name = "fake"

    def __init__(self):
        self.calls, self.took_results, self.gone_result, self.read_text = [], [True], False, "Status: DONE"

    def send(self, sd, wid, w, label, msg, sent, was_busy=False, claimed=True):
        self.calls.append(("send", sd, wid, dict(w), label, msg, sent, was_busy, claimed))

    def took(self, sd, wid, w, sent):
        self.calls.append(("took", wid, sent))
        return self.took_results.pop(0) if self.took_results else False

    def gone(self, sd, wid, w):
        self.calls.append(("gone", wid))
        return self.gone_result

    def read(self, sd, wid, w, lines=40, source="visible"):
        self.calls.append(("read", sd, wid, dict(w), lines, source))
        return self.read_text

    def blocked_why(self, sd, wid, w):
        self.calls.append(("blocked_why", wid))
        return "open question in t3://thread/thr-1"

    def label(self, sd, wid, text, timeout_ms=None):
        self.calls.append(("label", wid))
        return True

    def of(self, kind):
        return [c for c in self.calls if c[0] == kind]


@pytest.fixture
def fake(fleet_io_world, monkeypatch):  # W1 is a t3 worker served by the fake backend (lookup keys only the name "t3" by thread); no test here may reach herdr for it
    fb = FakeBackend()
    real = worker_backend.get
    monkeypatch.setattr(worker_backend, "get", lambda n, c=None: fb if n == "t3" else real(n, c))
    data = json.loads((fleet_io_world.sd / "fleet.json").read_text())
    data["workers"]["W1"].update({"backend": "t3", "thread": "thr-1"})
    del data["workers"]["W1"]["pane_id"]
    (fleet_io_world.sd / "fleet.json").write_text(json.dumps(data))
    fb.world = fleet_io_world
    return fb


def no_herdr(world):
    return [c for c in world.fh.calls if c[0] in ("prompt", "call", "read_screen", "agent_state")]


# --- fleet_io_state_dir_580 -----------------------------------------------------------------------------------------

def stop(wid, t):
    return {"ev": "stop", "agent_id": wid, "t": t}


def put(d, workers, **top):
    d.mkdir(parents=True, exist_ok=True)
    (d / "fleet.json").write_text(json.dumps({"on": True, "workers": workers, **top}), encoding="utf-8")


# --- fleet_layer ----------------------------------------------------------------------------------------------------

class Pane:
    def __init__(self): self.calls = []; self.closed = []
    def close_pane(self, pane_id): self.closed.append(pane_id)
    def run_in_pane(self, pane_id, command): self.calls.append((pane_id, command)); return ""


@pytest.fixture
def run_world(tmp_path, monkeypatch):
    root = tmp_path / "repo"; sd = root / ".superlite"; sd.mkdir(parents=True)
    (root / "scripts").mkdir(); (root / "scripts" / "test_layers.py").write_text("# layers\n")
    (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {}, "next": 5}))
    seen = {}
    def choose(sd_, model, env):
        seen["choose"] = (Path(sd_), model); return ("claude3", "/u/.claude-account3", "claude3")
    def open_pane(sd_, wid, cwd, env, record):
        seen["open"] = (wid, cwd, env, record)
        data = json.loads((sd / "fleet.json").read_text()); data["workers"][wid] = {**record, "pane_id": "w6:p2"}
        (sd / "fleet.json").write_text(json.dumps(data)); return "w6:p2"
    monkeypatch.setattr(fleet_layer.panes, "choose_account", choose, raising=False)
    monkeypatch.setattr(fleet_layer.panes, "open_pane", open_pane, raising=False)
    pane = Pane(); monkeypatch.setattr(fleet_layer, "hc", pane)
    return types.SimpleNamespace(root=root, sd=sd, seen=seen, pane=pane)


# --- fleet_lead_shell_551 -------------------------------------------------------------------------------------------
# #551: a lead pane that is not a shell yet gets one more start after a pause, then one start in a fresh pane.

def lead_shell(world, tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    fleet.main(["on", "--accounts", "claude1,claude3"])
    wt = tmp_path / "wt"; wt.mkdir(exist_ok=True)
    return wt


# --- fleet_mcp_worktree_910 -----------------------------------------------------------------------------------------
# fleet_mcp.worktree_previews: the main checkout when a linked worktree's workers get the xcode server (#910).

def git(*args):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", *args], check=True, capture_output=True, env=env)


@pytest.fixture
def repos(tmp_path):
    main = tmp_path / "main"
    git("init", "-q", str(main))
    git("-C", str(main), "config", "user.name", "t")
    git("-C", str(main), "config", "user.email", "t@example.com")
    (main / "a.txt").write_text("a")
    git("-C", str(main), "add", "a.txt")
    git("-C", str(main), "commit", "-q", "-m", "a")
    git("-C", str(main), "worktree", "add", "-q", "../wt", "-b", "b276")
    return main, tmp_path / "wt"


# --- fleet_placement ------------------------------------------------------------------------------------------------

ROOM = str(FIXTURES / "fleet" / "room")
READY = {"machines": [{"name": "host1", "state": "ready", "room": 12}, {"name": "box", "state": "ready", "room": 12},
                      {"name": "far", "state": "unreachable", "room": 0}]}


@pytest.fixture
def env(tmp_path, monkeypatch):
    home = tmp_path / "home"; home.mkdir()
    proj = tmp_path / "proj"; sd = proj / ".superlite"; sd.mkdir(parents=True)
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    monkeypatch.setenv("FAKE_ROOM_LOG", str(tmp_path / "log"))
    monkeypatch.setenv("FAKE_ROOM_JSON", json.dumps(READY))
    monkeypatch.delenv("FAKE_ROOM_EXIT", raising=False)
    monkeypatch.setattr(socket, "gethostname", lambda: "host1.local")
    monkeypatch.setattr(herdr_client, "machines", lambda: [{"label": "box", "enabled": True}])
    (home / "machine.json").write_text(json.dumps({"remote_room": [ROOM], "remote_tree": ["x"]}))
    return type("E", (), {"home": home, "proj": proj, "sd": sd, "log": tmp_path / "log"})


def workers(e, *machines):
    d = fleet_state.default()
    for i, m in enumerate(machines):
        w = {"state": "busy"}
        if m:
            w["machine"] = m
        d["workers"][f"w{i}"] = w
    fleet_state.save(e.sd, d)


# --- fleet_placement_ignored_1177 -----------------------------------------------------------------------------------
# A brief naming git-ignored files keeps its worker local (#1177).

GIT_ENV = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}


def git_placement_ignored(p, *a):
    subprocess.run(["git", "-C", str(p), *a], check=True, capture_output=True, env=GIT_ENV)


def setup(env, text, name="W1.md", repo=True):
    p = env.proj
    if repo:
        git_placement_ignored(p, "init", "-q")
        git_placement_ignored(p, "config", "user.name", "t")
        git_placement_ignored(p, "config", "user.email", "t@t")
        (p / ".gitignore").write_text(".superlite/\nbuild/\nnotes/\n")
        (p / "src").mkdir(exist_ok=True)
        (p / "src" / "a.py").write_text("a")
        git_placement_ignored(p, "add", ".gitignore", "src/a.py")
        git_placement_ignored(p, "commit", "-q", "-m", "i")
    workers(env, None, None, None)
    (env.sd / "briefs").mkdir(exist_ok=True)
    b = env.sd / name if name == "review-packet.md" else env.sd / "briefs" / name
    b.write_text(text.format(proj=env.proj, sd=env.sd))
    return b


def LINE(named):
    return f"placement: implementer worker stays local: its brief names git-ignored {named}, which a remote tree neither carries nor brings back (#1177)"


# --- fleet_placement_signed_out_932 ---------------------------------------------------------------------------------

READY_PLACEMENT_SIGNED_OUT = {"machines": [{"name": "host1", "state": "ready", "room": 4}, {"name": "box", "state": "ready", "room": 12}]}
WHY = "account claude2 is not signed in on box"


@pytest.fixture
def env_placement_signed_out(tmp_path, monkeypatch):
    home = tmp_path / "home"; home.mkdir()
    proj = tmp_path / "proj"; sd = proj / ".superlite"; sd.mkdir(parents=True)
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    monkeypatch.setenv("FAKE_ROOM_LOG", str(tmp_path / "log"))
    monkeypatch.setenv("FAKE_ROOM_JSON", json.dumps(READY_PLACEMENT_SIGNED_OUT))
    monkeypatch.delenv("FAKE_ROOM_EXIT", raising=False)
    monkeypatch.setattr(socket, "gethostname", lambda: "host1.local")
    monkeypatch.setattr(herdr_client, "machines", lambda: [{"label": "box", "enabled": True}])
    (home / "machine.json").write_text(json.dumps({"remote_room": [ROOM], "remote_tree": ["x"]}))
    return type("E", (), {"home": home, "proj": proj, "sd": sd})


# --- fleet_placement_spawn ------------------------------------------------------------------------------------------

@pytest.fixture
def pl(world, tmp_path, monkeypatch, capsys):
    """Placement on (machine.json names remote_room and remote_tree); choose answers `r.pick`; remote spawn and sends are recorded."""
    home = tmp_path / "home"; home.mkdir()
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    (home / "machine.json").write_text(json.dumps({"remote_room": ["x"], "remote_tree": ["y"]}))
    fleet_cli.main(["on"]); capsys.readouterr()
    brief = world.proj / "b.md"; brief.write_text("do it")
    r = types.SimpleNamespace(**vars(world), brief=brief, pick="box", asked=[], briefs=[], skips=[], remote=[], sends=[], local=[], sent_briefs=[], fail=None, n=[0])

    def choose(sd, role, project, now=None, brief=None):
        r.asked.append(role); r.briefs.append(brief); return r.pick
    monkeypatch.setattr(fleet_placement, "choose", choose)
    monkeypatch.setattr(fleet_placement, "skip", lambda sd, label, why, minutes=10.0, now=None: r.skips.append((label, why)))

    def rspawn(sd, role, tier, project, label, cfg=None, task=None, plan=None, brief=None):
        if r.fail:
            print(f"BLOCKED: fleet spawn: machine {label}: {r.fail}"); raise SystemExit(3)
        r.n[0] += 1; wid = f"W{r.n[0]}"; r.remote.append((role, tier, label, task, brief))
        d = fleet_cli.fs.load(sd); d["workers"][wid] = {"state": "ready", "role": role, "machine": label}; fleet_cli.fs.save(sd, d)
        return {"id": wid}
    monkeypatch.setattr(fleet_remote_worker, "spawn", rspawn)
    monkeypatch.setattr(fleet_remote_worker, "send_task", lambda sd, wid, plan, tasks, sl: r.sends.append((wid, list(tasks))))
    monkeypatch.setattr(fleet_io, "send_brief", lambda sd, wid, b, label="", **k: r.sent_briefs.append(wid) or label)
    real = fleet_cli.spawn

    def spawn(sd, plan, tier, project, *a, **k):
        if k.get("machine"):
            return real(sd, plan, tier, project, *a, **k)
        r.n[0] += 1; wid = f"W{r.n[0]}"; r.local.append((tier, k.get("role", "implementer")))
        d = fleet_cli.fs.load(sd); d["workers"][wid] = {"state": "ready", "role": "implementer"}; fleet_cli.fs.save(sd, d)
        print(f"{wid} local")
        return {"id": wid}
    monkeypatch.setattr(fleet_cli, "spawn", spawn)
    return r


@pytest.fixture
def disp(pl, monkeypatch):
    from superlite.workflow import dispatch
    from helpers import make_plan
    plan = make_plan(pl.proj, [{"id": t, "owns": f"src/{t.lower()}.py"} for t in ("T3", "T4", "T5")], name="plan2.md")
    pl.plan2, pl.lines, pl.fsends = plan, [], []
    monkeypatch.setattr(dispatch, "run", lambda *a, **k: (list(pl.lines), {}))
    monkeypatch.setattr(fleet_io, "send", lambda sd, plan, wid, tasks, sl, root: pl.fsends.append((wid, list(tasks))))
    monkeypatch.setattr(fleet_io, "hint_lines", lambda *a, **k: [])
    d = fleet_cli.fs.load(pl.sd); d["workers"]["W2"] = {"state": "ready", "role": "implementer"}; fleet_cli.fs.save(pl.sd, d)
    pl.n[0] = 2
    return pl


def _fail_send(pl, monkeypatch, fail_ids):
    """send_brief raises a Herdr timeout for the worker ids in `fail_ids` ("*" = every worker); stop is recorded and prints a line."""
    stopped = []
    monkeypatch.setattr(fleet_io, "stop", lambda sd, ids=None, **k: stopped.extend(ids or []) or print("stopped " + ",".join(ids or [])))

    def send(sd, wid, b, label="", **k):
        if "*" in fail_ids or wid in fail_ids:
            raise fleet_cli.hc.HerdrError("timeout", "timed out waiting for agent status")
        pl.sent_briefs.append(wid)
    monkeypatch.setattr(fleet_io, "send_brief", send)
    return stopped


# --- fleet_placement_testcmd_1265 -----------------------------------------------------------------------------------

def _cmd(folder, data):
    (folder / "test-cmd.json").write_text(json.dumps(data))


def _two_boxes(env, monkeypatch):
    rows = [{"name": "host1", "state": "ready", "room": 12}, {"name": "box", "state": "ready", "room": 12},
            {"name": "box2", "state": "ready", "room": 10}]
    monkeypatch.setenv("FAKE_ROOM_JSON", json.dumps({"machines": rows}))
    monkeypatch.setattr(herdr_client, "machines", lambda: [{"label": "box", "enabled": True}, {"label": "box2", "enabled": True}])
    workers(env, None, None, None, None, None)  # local 7: both boxes (10 and 8) beat it


# --- fleet_plan_lead_906 --------------------------------------------------------------------------------------------

@pytest.fixture
def env_plan_lead(tmp_path, monkeypatch):
    a, b = tmp_path / "a", tmp_path / "b"
    for d in (a, b):
        (d / ".git").mkdir(parents=True)
    (a / ".superlite").mkdir()
    (a / ".superlite" / "fleet.json").write_text(json.dumps({"on": True, "workers": {}}))
    plan = b / "docs" / "plans" / "p.md"
    plan.parent.mkdir(parents=True)
    plan.write_text("%% taskgraph\n# p\n")
    calls = {"spawn": [], "send": [], "stop": []}

    def spawn(sd, wt, **kw):
        calls["spawn"].append((sd, wt, kw))
        d = json.loads((a / ".superlite" / "fleet.json").read_text())
        d["workers"]["W2"] = {"state": "ready", "role": "lead", "pane_id": "w9:p2"}
        (a / ".superlite" / "fleet.json").write_text(json.dumps(d))
        return {"id": "W2", "pane_id": "w9:p2", "lead_sd": str(b / ".superlite")}

    monkeypatch.setattr(fleet_lead, "spawn_lead", spawn)
    monkeypatch.setattr(fleet_io, "send_brief", lambda *a: calls["send"].append(a))
    monkeypatch.setattr(fleet_io, "stop", lambda *a, **k: calls["stop"].append(a))
    monkeypatch.setattr(machine_load, "gate", lambda *a, **k: None)
    monkeypatch.setattr(trees, "disk_gate", lambda p: ("ok", "disk: fine"))
    return type("E", (), {"a": a, "b": b, "sd": a / ".superlite", "plan": plan, "calls": calls})


# --- fleet_remote_briefs_1090 ---------------------------------------------------------------------------------------
# A remote worker gets the run's whole briefs folder, also files written later, and the host's plugin path in every brief (#1090).

def pushes(world, wid="W1"):
    name = fleet_remote.tree_name(world.sd, wid)
    es = [json.loads(x) for x in (world.tmp / "log").read_text().splitlines()]
    return [e["argv"] for e in es if e["argv"][0] == "push" and name in e["argv"]]


def files_of(argv):
    return [argv[i + 1] for i, a in enumerate(argv) if a == "--file"]


# --- fleet_remote_collect -------------------------------------------------------------------------------------------

def collected(env):
    return fleet_state.load(env.sd)["workers"]["W2"]["remote"].get("collected")


# --- fleet_remote_collect_953 ---------------------------------------------------------------------------------------

HOST_TREE = "/rh/.maxapp/trees/proj/p-1a2b3c/W2"


def seed(env, sent, stops):
    remote = {"label": "box", "name": NAME, "project": str(env.proj), "start": env.start, "snapshot_ref": REF, "write": True,
              "owns": ["src/*.py"], "tree": HOST_TREE, "sd": HOST_TREE + "/.superlite"}
    fs.save(env.sd, {**fs.default(), "workers": {"W2": {"state": "busy", "role": "implementer", "sent": sent, "machine": "box", "remote": remote}}})
    d = env.sd / "remote" / "W2"
    d.mkdir(parents=True, exist_ok=True)
    (d / "metrics.jsonl").write_text("".join(json.dumps({"ev": "stop", "agent_id": "W2", **s}) + "\n" for s in stops))


def append_stop(env, **s):
    with open(env.sd / "remote" / "W2" / "metrics.jsonl", "a") as fh:
        fh.write(json.dumps({"ev": "stop", "agent_id": "W2", **s}) + "\n")


def clock(monkeypatch):
    t = [100.0]
    monkeypatch.setattr(frc, "now_s", lambda: t[0])
    monkeypatch.setattr(frc, "sleep", lambda s: t.__setitem__(0, t[0] + s))
    return t


def syncing(monkeypatch, on_call=None):
    calls = []

    def sync(sd, wid):
        calls.append(wid)
        if on_call:
            on_call(len(calls))
        return 0
    monkeypatch.setattr(frc.fr, "sync", sync)
    return calls


# --- fleet_remote_worker --------------------------------------------------------------------------------------------

def started(world):
    return fleet_remote_worker.spawn(world.sd, "research", None, world.proj, "box")


def start_files(world, wid="W1"):
    ref = f"refs/superlite/remote/{fleet_remote.tree_name(world.sd, wid)}/start"
    return world.git("ls-tree", "-r", "--name-only", ref).splitlines(), ref


def show(world, ref, path):
    return world.git("show", f"{ref}:{path}")


# --- fleet_report_stop_1366 -----------------------------------------------------------------------------------------
# `fleet report` finds a label in the worker's own run, `fleet stop` names a dropped report, spawn prints the report path (#1366).

@pytest.fixture
def on(world, capsys):
    fleet_cli.main(["on"]); capsys.readouterr()
    return world


def _worker(sd, wid="W4", **rec):
    with fleet_state.locked(sd):
        d = fleet_state.load(sd)
        d["workers"][wid] = {"id": wid, "role": "research", "state": "ready", "task": None, "pane_id": "w6:p9", **rec}
        fleet_state.save(sd, d)


# --- fleet_restore_577 ----------------------------------------------------------------------------------------------

SL = str(fleet_restore.SCRIPTS / "sl")


class HE(Exception):
    def __init__(self, code, message=""):
        super().__init__(f"{code}: {message}")
        self.code, self.message = code, message


class Fake:
    """Stands in for herdr_client: records the writes, scripted agents, panes and failures."""
    def __init__(self):
        self.calls, self.agents, self.panes, self.sessions = [], [], set(), {}
        self.start_errors, self.tab_error, self.screen, self.prompt_error = [], None, "READY\n", None
        self.n = 0

    def all_agents(self): return list(self.agents)
    def pane_exists(self, pane): return pane in self.panes
    def agent_session(self, name): return self.sessions.get(name)
    def split_pane(self, pane, direction, cwd, env):
        self.calls.append(("split_pane", pane, direction, cwd, env)); self.n += 1; return f"w6:p{self.n + 1}"
    def close_pane(self, pane): self.calls.append(("close_pane", pane))
    def create_tab(self, ws, cwd, env):
        self.calls.append(("create_tab", ws))
        if self.tab_error: raise HE(self.tab_error, "gone")
        self.n += 1; return (f"t{self.n}", f"w7:p{self.n}")
    def create_workspace(self, label, cwd, env):
        self.calls.append(("create_workspace", label)); return ("w9", "w9:p1")
    def start_agent(self, name, pane, argv, timeout_ms=90000):
        self.calls.append(("start_agent", name, pane, argv))
        if self.start_errors:
            e = self.start_errors.pop(0)
            raise HE(*e)
        return "idle"
    def read_screen(self, name, lines=40, source="visible"): return self.screen
    def prompt(self, name, text, until, timeout_ms):
        self.calls.append(("prompt", name, text, until, timeout_ms))
        if self.prompt_error: raise HE("boom", self.prompt_error)
        return "working"
    def send_keys(self, name, keys): self.calls.append(("send_keys", name, keys))
    def wait_state(self, name, until, timeout_ms): self.calls.append(("wait_state", name, until)); return "idle"

    def writes(self): return [c for c in self.calls if c[0] != "prompt"]


def worker(**kw):
    w = {"name": "sl-a-w1", "account": "a", "agent": "superlite:implementer", "tier": "sonnet", "state": "busy", "task": "T3",
         "role": "implementer", "one_turn": False, "pane_id": "w6:p1", "sent": 1000, "brief": "b.md", "session": "s1",
         "launch": {"argv": ["--agent", "superlite:implementer", "--model", "sonnet"], "env": {"K": "v"}, "cwd": "/p"}}
    w.update(kw)
    return w


class World:
    def __init__(self, tmp_path, monkeypatch):
        self.sd = (tmp_path / "proj" / ".superlite").resolve()
        self.sd.mkdir(parents=True)
        self.fake = Fake()
        self.fake.panes = {"w6:p1", "w6:p2"}
        self.pauses = []
        monkeypatch.delenv("HERDR_PANE_ID", raising=False)
        monkeypatch.setattr(fleet_restore, "_test_lines", lambda sd: [])
        monkeypatch.setattr(fleet_restore, "_drift", lambda pane, argv: None)
        monkeypatch.setattr(fleet_restore, "_layer_alive", lambda sd, wid, w: None)
        monkeypatch.setattr(fleet_restore, "_pause", lambda s: self.pauses.append(s))
        self.save({"W1": worker()})

    def save(self, workers, sd=None, **top):
        sd = Path(sd or self.sd)
        sd.mkdir(parents=True, exist_ok=True)
        data = {**fleet_state.default(), "on": True, "workers": workers, "workspace_id": "w6", **top}
        (sd / "fleet.json").write_text(json.dumps(data))

    def data(self, sd=None): return json.loads((Path(sd or self.sd) / "fleet.json").read_text())
    def stop(self, wid, t, transcript="/t/abc-123.jsonl", sd=None):
        with open(Path(sd or self.sd) / "metrics.jsonl", "a") as f:
            f.write(json.dumps({"ev": "stop", "t": t, "agent_id": wid, "transcript": transcript}) + "\n")
    def run(self, sd=None, prefix=""): return fleet_restore.restore(Path(sd or self.sd), self.fake, prefix)


@pytest.fixture
def w(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch)


def idle_agent(pane="w6:p1", session="s1", status="idle", name="sl-a-w1"):
    return {"name": name, "pane_id": pane, "agent_status": status, "agent_session": {"kind": "id", "value": session}}


# --- fleet_roles_spawn ----------------------------------------------------------------------------------------------

def _start(world, i=0):
    return [c for c in world.fh.calls if c[0] == "start_agent"][i]


# --- fleet_send_brief_rules_1363 ------------------------------------------------------------------------------------
# `fleet send --brief` holds a brief to the worker's fixed rules and prints every refusal (#1363).

def research(world, output=None, web=False, tier=None):
    argv = ["claude", *fleet_roles.research_tail(str(output) if output else None, web)]
    kw = {"tier": tier} if tier else {}
    setw(world, "W1", role="research", launch={"argv": argv}, **kw)


# --- fleet_signed_out_782 -------------------------------------------------------------------------------------------
# #782: a worker that stands on Claude Code's sign-in screen marks its account signed out; spawn retries once on another account.

@pytest.fixture
def two(world, monkeypatch):
    """Accounts a1 (usage prefers it) and a2."""
    world.usage["accounts"][:] = [acc("a1", 1, weekly_all=3), acc("a2", 2, weekly_all=64)]
    listing = {"accounts": [{"name": "a1", "dir": "/u/.claude-a1"}, {"name": "a2", "dir": "/u/.claude-a2"}]}
    monkeypatch.setattr(fleet_cli.ac, "read_listing", lambda env=None: listing)
    fleet_cli.main(["on", "--accounts", "a1,a2"])
    return world


# --- fleet_spawn_mcp_576 --------------------------------------------------------------------------------------------

def _argv(world, i=0):
    return [c for c in world.fh.calls if c[0] == "start_agent"][i][2]


# --- fleet_spawn_shell_retry ----------------------------------------------------------------------------------------
# #295: `fleet spawn` retries once, after a pause, a pane that is not a shell yet (a freed pane after an evict).

MSG = "agent target pane w6:p1 is not an available shell"


def script_spawn_shell_retry(w, plan):
    """Wrap start_agent: call number n (1-based) raises HerdrError(*plan[n]) when scripted, else the original."""
    orig, n = w.fh.start_agent, [0]
    def start(*a, **k):
        n[0] += 1
        if n[0] in plan:
            w.fh.calls.append(("start_agent", a[0], a[2]))
            raise w.fh.HerdrError(*plan[n[0]])
        return orig(*a, **k)
    w.fh.start_agent = start


def starts(w):
    return [c for c in w.fh.calls if c[0] == "start_agent"]


@pytest.fixture
def pauses(monkeypatch):
    p = []
    monkeypatch.setattr(fleet_panes, "_pause", p.append)
    return p


# --- fleet_t3_cli ---------------------------------------------------------------------------------------------------

class FakeT3:
    name = "t3"

    def __init__(self, result="stopped", st=None, gone=False):
        self.calls, self.result, self.st, self.is_gone = [], result, st or {}, gone

    def stop(self, sd, wid, w): self.calls.append(("stop", wid)); return self.result

    def gone(self, sd, wid, w): self.calls.append(("gone", wid)); return self.is_gone

    def states(self, sds): self.calls.append(("states",)); return dict(self.st), True


def _use(monkeypatch, fake):
    monkeypatch.setattr(worker_backend, "get", lambda name, client=None: fake if name == "t3" else fleet_adapters.HerdrBackend(client))


def _rec(**kw):
    return {"name": "sl-proj-main-w1", "state": "ready", "role": "implementer", "backend": "t3", "thread": "thr-1", "account": "claude1", "task": None, **kw}


def _fleet(world, workers=None, backend="t3", pooled=()):
    (world.sd / "fleet.json").write_text(json.dumps({"on": True, "backend": backend, "workers": workers or {}}))
    if pooled:
        data = pool.load(world.sd / "pool.json")
        for wid in pooled:
            pool.add(data, wid, "sonnet", "T1").update({"backend": "t3", "account": "claude1"})
        pool.save(world.sd / "pool.json", data)


def _workers(world):
    return json.loads((world.sd / "fleet.json").read_text())["workers"]


# --- fleet_wait_stale_stop_1165 -------------------------------------------------------------------------------------

REPORT = "Status: DONE\n```json\n" + json.dumps({"status": "DONE", "files": ["src/c.py"], "tests": "3 passed", "red": "", "findings": [], "summary": "ok"}) + "\n```"
NOTE = {"type": "user", "origin": {"kind": "task-notification"}, "message": {"content": "<task-notification>\n<task-id>a1</task-id>\n</task-notification>"}}


def at(e, secs):  # E with an ISO timestamp SECS seconds after the epoch
    return {**e, "timestamp": datetime.fromtimestamp(secs, timezone.utc).isoformat().replace("+00:00", "Z")}


def sent(world):
    io.send(world.sd, world.plan, "W1", ["T3"], "/sl/sl", "/sl"); return world.clock.t[0]


# --- fleet_wait_bg_1180 ---------------------------------------------------------------------------------------------

PAUSED = "Dry run started. I'll pick up when it finishes.\nStatus: DONE_WITH_CONCERNS"


def stops(world, tr, *ts, **extra):  # stop records at the given ms; EXTRA (bg) goes on each
    (world.sd / "metrics.jsonl").write_text("".join(json.dumps({"ev": "stop", "t": t, "agent_id": "W1", "type": "x", "transcript": str(tr), "last": "x", **extra}) + "\n" for t in ts))


def turn(world, tmp_path, text, **extra):  # send T3 to W1, one turn answering TEXT, its stop record
    s = sent(world); tr = tmp_path / "w1.jsonl"; base = s / 1000
    items = [at(user("# Task T3"), base + 0.1), at(assistant(text), base + 1)]
    rec(tr, *items); stops(world, tr, s + 1500, **extra)
    return s, tr, items


def worker_wait_bg(world):
    return json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]


# --- fleet_wait_wave_683 --------------------------------------------------------------------------------------------

FINDINGS = "Verdict: APPROVED\na.py:1 - bad name - rename it - tier 1\nb.py:2 - dead code - drop it - tier 2\n"


def fleet_wait_wave(world, n=4):  # n busy workers W1..Wn on tasks T1..Tn; the Herdr fake lists them all working
    data = json.loads((world.sd / "fleet.json").read_text())
    for i in range(1, n + 1):
        data["workers"][f"W{i}"] = {**data["workers"]["W1"], "name": f"sl-proj-w{i}", "pane_id": f"w6:p{i}"}
    (world.sd / "fleet.json").write_text(json.dumps(data))
    plan = make_plan(world.proj, [{"id": f"T{i}", "title": f"t{i}"} for i in range(1, n + 1)])
    for i in range(1, n + 1):
        io.send(world.sd, plan, f"W{i}", [f"T{i}"], "/sl/sl", "/sl")
    world.fh.states = [{f"sl-proj-w{i}": "working" for i in range(1, n + 1)}]
    world.sent = world.clock.t[0]
    world.todo = []
    real_sleep = fleet_wire.sleep

    def sleep(s):  # advance the fake clock, then fire what is due
        real_sleep(s)
        for item in list(world.todo):
            if world.clock.t[0] - world.sent >= item[0] * 1000:
                world.todo.remove(item); item[1]()
    fleet_wire.sleep = sleep
    return plan


@pytest.fixture
def _sleep(monkeypatch):
    monkeypatch.setattr(fleet_wire, "sleep", fleet_wire.sleep)  # restored after the test; fleet() replaces it


def stop_wait_wave(world, tmp_path, wid, secs, text):  # a stop record for WID appears SECS after the send
    def fire():
        tr = tmp_path / f"{wid}.jsonl"; transcript(tr, text)
        with open(world.sd / "metrics.jsonl", "a") as f:
            f.write(json.dumps({"ev": "stop", "t": world.sent + secs * 1000, "agent_id": wid, "type": "x", "transcript": str(tr), "last": text.splitlines()[0]}) + "\n")
    world.todo.append((secs, fire))


# --- research_bash_check_987 ----------------------------------------------------------------------------------------
# #987: fleet_roles holds a researcher's Bash command to RESEARCH_BASH and RESEARCH_DENY.

def _best_of_3(fn, text):
    import time
    best = float("inf")
    for _ in range(3):
        t0 = time.perf_counter()
        fn(text)
        best = min(best, time.perf_counter() - t0)
    return best


def _assert_linear(fn, make, n):
    """Growth, not wall time: doubling the input at most triples the time (quadratic work is about 4x)."""
    t1 = _best_of_3(fn, make(n))
    t2 = _best_of_3(fn, make(2 * n))
    assert t2 < 3 * t1 + 0.05 and t2 < 10.0, (t1, t2)
