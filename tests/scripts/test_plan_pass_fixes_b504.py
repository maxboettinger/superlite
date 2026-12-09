"""B504 plan pass round 1: parse_signature on a tick-stripped item, return types that look like notes, FROZEN after a parser change, review lint and a spec's Coverage off."""
import json
import sys

import pytest
from test_lint_review_plan_851 import review, run_cli  # noqa: F401
from test_plan_tools import SCRIPTS, make_plan, pt

sys.path.insert(0, str(SCRIPTS))
import plan_tools as ptm  # noqa: E402

P = ptm.parse_signature


@pytest.mark.parametrize("x,ret", [
    ("`DayString.monthEnd(d: Date) -> String?` (public nonisolated enum `DayString` in `Core`)", "String?"),
    ("`slug(title: str) -> str`: lower case", "str"),
    ("`load(p: str)` -> `Config`", "Config"),
    ("`f(a: int)` (helper)", None),
    ("foo(a) -> `Bar`", "Bar"),
])
def test_stripped_tick_matches_raw(x, ret):
    raw, stripped = P(x), P(ptm.strip_ticks(x))
    assert (stripped["name"], stripped["args"], stripped["ret"]) == (raw["name"], raw["args"], raw["ret"])
    assert stripped["ret"] == ret
    assert "`" not in stripped["item"]


@pytest.mark.parametrize("ret", [
    "@Sendable (Int) -> String", "suspend (Int) -> String", "new () => Widget", '"a: b" | "c"', "A extends B ? C : D",
])
def test_return_type_kept_more(ret):
    assert P(f"f() -> {ret}")["ret"] == ret
    assert P(f"f() -> {ret} (note)")["ret"] == ret


def test_lint_backticked_return_outside(tmp_path):
    tasks = [
        {"id": "T1", "time": 2, "produces": "`load(p: str)` -> `Config`"},
        {"id": "T2", "time": 2, "consumes": "load(p: str) -> Other (T1)"},
    ]
    out = pt("lint", "--plan", make_plan(tmp_path, tasks, [("T1", "T2")])).out
    assert "T2 consumes load(p: str) -> Other but T1 produces load(p: str) -> Config" in out


def test_mismatch_return_only(tmp_path):
    tasks = [
        {"id": "T1", "time": 2, "produces": "f(a: int) -> int"},
        {"id": "T2", "time": 2, "consumes": "f(a: int) -> str (T1)"},
    ]
    out = pt("lint", "--plan", make_plan(tmp_path, tasks, [("T1", "T2")])).out
    assert "T2 consumes f(a: int) -> str but T1 produces f(a: int) -> int" in out


def test_backticked_consumes_ref_picks_producer(tmp_path):
    tasks = [
        {"id": "T1", "time": 2, "produces": "g(x: int) -> int"},
        {"id": "T2", "time": 2, "produces": "g(x: int) -> str"},
        {"id": "T3", "time": 2, "consumes": "`g(x: int) -> int` (T2)"},
    ]
    out = pt("lint", "--plan", make_plan(tmp_path, tasks, [("T1", "T3"), ("T2", "T3")])).out
    assert "T3 consumes g(x: int) -> int but T2 produces g(x: int) -> str" in out


def test_frozen_ignores_parser_change(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "time": 2, "produces": "f(x: int) -> int"}, {"id": "T2", "time": 2}])
    sl = tmp_path / ".superlite"
    pt("lint", "--stable", "--plan", p)
    ptm.record_sent(sl, str(p), ["T1"])
    (sl / "progress.md").write_text("# Progress ledger\n\n- unblocked: dispatched T1 \n", encoding="utf-8")
    sent = json.loads((sl / "sent.json").read_text(encoding="utf-8"))
    sent["T1"]["interface"]["produces"] = ["f(x: int) -> int`"]  # what an older parser wrote
    (sl / "sent.json").write_text(json.dumps(sent), encoding="utf-8")
    assert "FROZEN: T1" not in pt("lint", "--stable", "--plan", p).out
    p.write_text(p.read_text(encoding="utf-8").replace("f(x: int) -> int", "f(x: str) -> int"), encoding="utf-8")
    assert "FROZEN: T1 interface changed" in pt("lint", "--stable", "--plan", p).out


def test_review_spec_coverage_off(tmp_path):
    plan = tmp_path / "2026-11-15-tool.review.md"
    plan.write_text(review(extra="\n## Coverage\n\n| Topic | Answer |\n|---|---|\n| Storage | files on disk |\n"), encoding="utf-8")
    spec = tmp_path / "spec.md"
    spec.write_text("# Spec\n\n**Coverage:** off (small)\n", encoding="utf-8")
    cp = pt("lint", "--plan", plan, "--spec", spec)
    assert "COVERAGE:" not in cp.out
    assert cp.returncode == 0, cp.out


@pytest.mark.parametrize("ret", [r'"a\"b: c" | "d"', r'"a\\" | "b: c"', "T extends A ? U extends B ? X : Y : Z"])
def test_return_type_kept_escapes_and_nested_conditions(ret):
    assert P(f"f() -> {ret}")["ret"] == ret
    assert P(f"f() -> {ret}: the value")["ret"] == ret
    assert P(f"f() -> {ret} (note)")["ret"] == ret


def test_frozen_sees_contract_moved_out_of_produces(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "time": 2, "produces": "f() -> int"}, {"id": "T2", "time": 2}])
    sl = tmp_path / ".superlite"
    pt("lint", "--stable", "--plan", p)
    ptm.record_sent(sl, str(p), ["T1"])
    (sl / "progress.md").write_text("# Progress ledger\n\n- unblocked: dispatched T1 \n", encoding="utf-8")
    assert "FROZEN: T1" not in pt("lint", "--stable", "--plan", p).out
    p.write_text(p.read_text(encoding="utf-8").replace("**Produces:** f() -> int", "**Produces:**\nf() -> int"), encoding="utf-8")
    assert "FROZEN: T1 interface changed" in pt("lint", "--stable", "--plan", p).out


def test_review_spec_unreadable_is_an_issue(tmp_path):
    plan = tmp_path / "2026-11-15-tool.review.md"
    plan.write_text(review(), encoding="utf-8")
    spec = tmp_path / "spec.md"
    spec.write_bytes(b"# Spec\n\xff\xfe broken\n")
    cp = pt("lint", "--plan", plan, "--spec", spec)
    assert "Traceback" not in cp.both
    assert f"spec not readable: {spec} (UnicodeDecodeError)" in cp.out
    assert cp.returncode == 1, cp.both


@pytest.mark.parametrize("sig", ['f() -> str (prints ")" on failure)', "f() -> str (says ']' twice)"])
def test_note_brackets_inside_quotes_do_not_count(sig):
    assert ptm.parse_signature(sig)["ret"] == "str"
