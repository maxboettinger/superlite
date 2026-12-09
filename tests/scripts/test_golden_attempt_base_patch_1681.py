# tests/scripts/test_golden_attempt_base_patch_1681.py
import sys, types
from pathlib import Path
import pytest
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import golden  # noqa: E402

CASE = {"id": "small", "base": "abc", "base_patch": "diff --git a/x b/x\n", "baseline": {"lead_usd": 3.1, "lead_turns": 60}}
ROW = {"lead": {"cost_usd": 3.0, "turns": 60, "wall_s": 1800}, "workers_total": {"cost_usd": 0.5},
       "tests": {"full": 1}, "grade": {"tasks": 1, "final_rounds": 1}}


def fake_seal(tmp_path, sealed=True, start_ok=True):
    seen = []
    m = types.ModuleType("fake_seal")

    def seal(case, src, work):
        work.mkdir(parents=True)
        return work

    m.seal = seal
    m.start = lambda clone, config=None: {"ok": start_ok, "out": "x"}
    m.wait = lambda clone, timeout_s=5400: {"state": "parked", "reason": "BLOCKED (ship)"}
    m.row = lambda clone: ROW
    m.worktree = lambda clone: clone
    m.suite = lambda clone: {"passed": 1, "failed": 0}
    m.cleanup = lambda clone: None
    m.patch = lambda wt, base: seen.append(base) or ""
    if sealed:
        m.sealed_base = lambda clone, case: "f" * 40
    return m, seen


def attempt(tmp_path, seal, case):
    return golden._attempt(case, tmp_path, tmp_path / "w", 10, seal, 1, "", tmp_path / "out")


@pytest.fixture(autouse=True)
def _no_hidden(monkeypatch):
    monkeypatch.setattr(golden, "hidden_run", lambda case, wt: None)


def test_base_patch_id():
    assert golden.base_patch_id({"base_patch": "abc"}) == "ba7816bf8f01"
    assert golden.base_patch_id({}) is None
    assert golden.base_patch_id({"base_patch": ""}) is None


def test_attempt_saves_patch_against_sealed_base(tmp_path):
    seal, seen = fake_seal(tmp_path)
    res = attempt(tmp_path, seal, CASE)
    assert seen == ["f" * 40] and res["base_patch"] == golden.base_patch_id(CASE)


def test_attempt_without_sealed_base_uses_case_base(tmp_path):
    seal, seen = fake_seal(tmp_path, sealed=False)
    res = attempt(tmp_path, seal, CASE)
    assert seen == ["abc"] and res["base_patch"] == golden.base_patch_id(CASE)
    seal2, seen2 = fake_seal(tmp_path, sealed=False)
    plain = {k: v for k, v in CASE.items() if k != "base_patch"}
    assert "base_patch" not in attempt(tmp_path / "b", seal2, plain) and seen2 == ["abc"]


def test_not_started_attempt_names_base_patch(tmp_path):
    seal, _ = fake_seal(tmp_path, start_ok=False)
    res = attempt(tmp_path, seal, CASE)
    assert res["started"] is False and res["base_patch"] == golden.base_patch_id(CASE)
