"""Helpers that more than one unit test module uses (reporting)."""
import json
import os
import pytest
import subprocess
import time

import _t3fake
from _fixtures import FIXTURES

from unit.fleet_support import assistant, at, rec, user

from superlite.opinion import git as opinion_git, records as opinion_records


# --- bg_release_1409 ------------------------------------------------------------------------------------------------

LEAD = "Status: BLOCKED - tui red\n```json\n" + json.dumps({"status": "BLOCKED", "files": [], "tests": "none", "red": "none", "findings": [], "summary": "tui red"}) + "\n```"


def transcript(tmp_path, text):  # one sender turn answered by TEXT
    tr = tmp_path / "w.jsonl"
    rec(tr, at(user("# Task T3"), 1.0), at(assistant(text), 1.5))
    return str(tr)


# --- compact_text ---------------------------------------------------------------------------------------------------

MODE_FILE = "orchestrator" + ".json"


def _sl(tmp_path):
    sl = tmp_path / ".superlite"
    sl.mkdir()
    (sl / MODE_FILE).write_text(json.dumps({"mode": "ai", "time": "2026-11-10T10:00:00", "by": "user"}),
                                encoding="utf-8")
    (sl / "plan.md").write_text("# Plan\n\n### T1 one\n**Owns:** a.py\n", encoding="utf-8")
    return sl


# --- herdr_client ---------------------------------------------------------------------------------------------------

FAKE = FIXTURES / "fleet" / "herdr"


@pytest.fixture
def fake(tmp_path, monkeypatch):
    log = tmp_path / "herdr.log"
    monkeypatch.setenv("SUPERLITE_HERDR_BIN", str(FAKE)); monkeypatch.setenv("FAKE_HERDR_LOG", str(log))
    monkeypatch.delenv("FAKE_HERDR_REPLY", raising=False)
    def calls():
        return [json.loads(l) for l in log.read_text().splitlines()] if log.exists() else []
    return calls


# --- opinion_cleanup ------------------------------------------------------------------------------------------------
# opinion_cleanup: open opinion records, the thread lookup and the cleanup of T3 checkouts.

GIT_VARS = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")


def git(cwd, *args):
    env = {k: v for k, v in os.environ.items() if k not in GIT_VARS}
    ident = ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    return subprocess.run(["git", *ident, *args], cwd=cwd, capture_output=True, text=True, check=True, env=env, timeout=30).stdout.strip()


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


# --- status_lead_progress_906 ---------------------------------------------------------------------------------------
# `status.lead_progress` (#906): one progress line per live lead, read from the lead's own run folder.

def lead(tmp_path, **extra):
    b = tmp_path / "b"
    sd = b / ".superlite"
    sd.mkdir(parents=True)
    w = {"role": "lead", "state": "busy", "lead_sd": str(sd), "worktree": str(b)}
    w.update(extra)
    return b, sd, w


# --- status_lead_titles_1384 ----------------------------------------------------------------------------------------
# `status.lead_plan`, `task_states`, `task_title_lines` and the review line (#1384).

def plan_text(*titles):
    out = "# Plan\n\n**Goal:** g\n\n```mermaid\n%% taskgraph\nflowchart TD\n```\n"
    for i, title in enumerate(titles, 1):
        out += f"\n### T{i} {title}\n**Owns:** src/{i}.py\n**Tests:** fast\n"
    return out


def write(path, text, age=0):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    if age:
        os.utime(path, (time.time() - age, time.time() - age))
    return path


def lead_titles(tmp_path, spawn=None, spawned=True, **extra):
    wt = tmp_path / "wt"
    sd = wt / ".superlite"
    sd.mkdir(parents=True)
    w = {"role": "lead", "state": "busy", "lead_sd": str(sd), "worktree": str(wt)}
    if spawn is not None:
        w["plan"] = str(write(tmp_path / "spawn.md", spawn))
    if spawned:
        w["spawned"] = int((time.time() - 100) * 1000)
    w.update(extra)
    return wt, sd, w


def three(tmp_path):
    wt, sd, w = lead_titles(tmp_path)
    write(sd / "plan.md", plan_text("parser", "evaluator", "cli"))
    write(sd / "progress.md", "- commit T1 abc1234 first\n")
    write(sd / "fleet.json", json.dumps({"workers": {"W1": {"state": "busy", "task": "T2"}}}))
    return wt, sd, w


# --- compact_inline_1573: an inline run folder linked to a worktree, and its final-review stop lines ----------------

AT = 1765170000


def _utc(s):
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(s))


def _git(cwd, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True)


def _wt(tmp_path):
    main = tmp_path / "main"
    main.mkdir()
    _git(main, "init", "-q")
    _git(main, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x")
    w2 = tmp_path / "w2"
    _git(main, "worktree", "add", "-q", "-b", "superlite/foo", str(w2))
    return w2


def _sd(tmp_path, flow="tdd", at=AT, link=True, w2=None):
    sd = tmp_path / "sd"
    sd.mkdir()
    (sd / "orchestrator.json").write_text("{}", encoding="utf-8")
    if flow:
        (sd / "inline-flow.json").write_text(json.dumps({"flow": flow, "at": at, "inplace": None}), encoding="utf-8")
    if link:
        (sd / "worktree.json").write_text(json.dumps({"path": str(w2), "at": at}) + "\n", encoding="utf-8")
    return sd


def _stop(path, t_s, typ="superlite:final-reviewer", last="Verdict: APPROVED"):
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps({"ev": "stop", "t": int(t_s * 1000), "type": typ, "last": last}) + "\n")
