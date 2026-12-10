"""Shared helpers: the golden runner fakes."""

import json
from pathlib import Path
import sys
import types
import pytest

from helpers import SCRIPTS

sys.path.insert(0, str(SCRIPTS))  # the flat script modules

from tools.golden import golden


# --- from test_golden.py --------------------------------------------------------------------------------------

ROW = {"lead": {"cost_usd": 3.0, "turns": 60, "wall_s": 1800}, "workers_total": {"cost_usd": 0.5},
       "tests": {"full": 1}, "grade": {"tasks": 1, "final_rounds": 1}}

CASE = {"id": "small", "baseline": {"lead_usd": 3.1, "lead_turns": 60}, "test_cmd": "pytest -q",
        "hidden_tests": [{"path": "tests/t.py", "text": "x"}]}


class Fake:
    def __init__(self, outcomes=None, start_ok=True, row_raises=False):
        self.outcomes = list(outcomes or [True])
        self.start_ok, self.row_raises = start_ok, row_raises
        self.clones, self.cleaned, self.works = [], [], []
        self.i = 0

    def seal(self, case, src, work):
        self.works.append(work)
        c = work / case["id"]
        c.mkdir(parents=True)
        self.clones.append(c)
        return c

    def start(self, clone, config=None):
        return {"ok": True, "lead": "W1", "out": ""} if self.start_ok else {"ok": False, "lead": None, "out": "BLOCKED: B1 lead did not start"}

    def wait(self, clone, timeout_s=5400):
        return {"state": "parked", "reason": "BLOCKED (ship not approved)"}

    def row(self, clone):
        if self.row_raises:
            raise RuntimeError("boom")
        return ROW

    def worktree(self, clone):
        return clone

    def suite(self, clone):
        return {"passed": 10, "failed": 0}

    def cleanup(self, clone):
        self.cleaned.append(clone)


@pytest.fixture
def env(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / ".claude-plugin").mkdir(parents=True)
    (repo / ".claude-plugin" / "plugin.json").write_text('{"version": "1.5.244"}')
    out = tmp_path / "out" / "results.jsonl"
    state = {"i": 0}

    def fake_run(cmd, cwd=None, timeout=None):
        if cmd[:2] == ["git", "rev-parse"]:
            return 0, "076a39a"
        return 0, ""
    monkeypatch.setattr(golden, "_run", fake_run)
    return types.SimpleNamespace(repo=repo, out=out, mp=monkeypatch, state=state)


def flaky(env, results):  # each attempt's full suite is green or red
    it = iter(results)
    env.mp.setattr(Fake, "suite", lambda self, clone: {"passed": 10, "failed": 0 if next(it) else 2})
    env.mp.setattr(golden, "hidden_run", lambda case, wt: {"ok": True, "exit": 0, "passed": 1, "failed": 0, "skipped": 0, "errors": 0, "out": "t"})


def _attempt_args(tmp_path, repo, case=None, extra=()):
    f = tmp_path / "case.json"
    f.write_text(json.dumps(case or {**CASE, "base": "abc"}))
    d, r = tmp_path / "d", tmp_path / "r" / "row.json"
    return f, d, r, ["attempt", "--case", str(f), "--n", "2", "--timeout", "60", "--out-dir", str(d), "--row", str(r),
                     "--src", str(repo), *extra]
