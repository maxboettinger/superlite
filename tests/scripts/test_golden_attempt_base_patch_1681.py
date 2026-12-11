# tests/scripts/test_golden_attempt_base_patch_1681.py
import sys, types
from pathlib import Path
import pytest
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
from tools.golden import golden  # noqa: E402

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
    attempt(tmp_path, seal, CASE)
    assert seen == ["f" * 40]


def test_attempt_reads_sealed_base_before_start(tmp_path):
    seal, seen = fake_seal(tmp_path)
    order = []
    start, sb = seal.start, seal.sealed_base
    seal.start = lambda clone, config=None: order.append("start") or start(clone, config)
    seal.sealed_base = lambda clone, case: order.append("sealed_base") or sb(clone, case)
    attempt(tmp_path, seal, CASE)
    assert order == ["sealed_base", "start"] and seen == ["f" * 40]


def test_attempt_without_sealed_base_uses_case_base(tmp_path):
    seal, seen = fake_seal(tmp_path, sealed=False)
    attempt(tmp_path, seal, CASE)
    assert seen == ["abc"]


def case_rows(tmp_path, seal, case, machine=None):
    return golden._case(case, tmp_path, tmp_path / "w", False, 10, seal, "p", tmp_path / "out", None, machine)


def test_case_rows_name_base_patch_local_and_remote(tmp_path, monkeypatch):
    seal, _ = fake_seal(tmp_path)
    bp = golden.base_patch_id(CASE)
    assert case_rows(tmp_path, seal, CASE)[0]["base_patch"] == bp
    from tools.golden import golden_remote
    monkeypatch.setattr(golden_remote, "attempt", lambda *a, **k: golden_remote._not_run(CASE, 1, "m", "down", "p"))
    rows = case_rows(tmp_path, seal, CASE, machine="m")
    assert rows[0]["base_patch"] == bp and rows[0]["machine"] == "m"
    plain = {k: v for k, v in CASE.items() if k != "base_patch"}
    seal2, _ = fake_seal(tmp_path / "b")
    assert "base_patch" not in case_rows(tmp_path / "b", seal2, plain)[0]
    monkeypatch.setattr(golden_remote, "attempt", lambda *a, **k: golden_remote._not_run(plain, 1, "m", "down", "p"))
    assert "base_patch" not in case_rows(tmp_path, seal, plain, machine="m")[0]


def test_not_started_attempt_names_base_patch(tmp_path):
    seal, _ = fake_seal(tmp_path, start_ok=False)
    rows = case_rows(tmp_path, seal, CASE)
    assert rows[0]["started"] is False and rows[0]["base_patch"] == golden.base_patch_id(CASE)
