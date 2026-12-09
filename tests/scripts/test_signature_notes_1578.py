"""#1578, #1596: a Produces or Consumes item keeps only its signature; a trailing note is cut."""
import sys

import pytest
from test_plan_tools import SCRIPTS, make_plan, pt

sys.path.insert(0, str(SCRIPTS))
import plan_tools as ptm  # noqa: E402

P = ptm.parse_signature


def test_backtick_span_with_parenthetical_note():
    s = P("`DayString.monthEnd(d: Date) -> String?` (public nonisolated enum `DayString` in `Core`)")
    assert s["name"] == "DayString.monthEnd"
    assert s["args"] == "d: Date"
    assert s["ret"] == "String?"
    assert s["cls"] == "DayString"
    assert s["member"] == "monthEnd"
    assert s["item"] == "DayString.monthEnd(d: Date) -> String?"


def test_backtick_span_with_description():
    s = P("`slug(title: str) -> str`: lower case, dashes")
    assert s["ret"] == "str"
    assert s["item"] == "slug(title: str) -> str"


def test_backtick_name_with_return_outside():
    s = P("`load(path: str)` -> `Config`")
    assert s["args"] == "path: str"
    assert s["ret"] == "Config"


@pytest.mark.parametrize("item,ret", [
    ("SeedBudget.count(full: Int, pr: Int) -> Int (the printed line only)", "Int"),
    ("f(x) -> int: the count", "int"),
    ("f() -> dict[str, int] (cached)", "dict[str, int]"),
    ("f() -> String? (nil when empty)", "String?"),
    ("f(x) -> int (T4, T5)", "int"),
])
def test_return_note_is_cut(item, ret):
    assert P(item)["ret"] == ret


@pytest.mark.parametrize("ret", [
    "(Int, String)", "(Int) -> (String)", "[String: Int]", "string | (() => void)",
    "Result<(Int, Int), Error>", "Callable[[int], str]",
])
def test_return_type_kept(ret):
    assert P(f"f() -> {ret}")["ret"] == ret


def test_item_without_note_unchanged():
    item = "minisheet.server.create_server(wb, port: int = 0) -> HTTPServer"
    assert P(item)["item"] == item


def test_lint_noted_producer_matches_consumer(tmp_path):
    tasks = [
        {"id": "T1", "time": 2, "produces": "`DayString.monthEnd(d: Date) -> String?` (public nonisolated enum `DayString` in `Core`)"},
        {"id": "T2", "time": 2, "consumes": "DayString.monthEnd(d: Date) -> String? (T1)"},
    ]
    out = pt("lint", "--plan", make_plan(tmp_path, tasks, [("T1", "T2")])).out
    # `String?` is a structured return, so shape.py's EXAMPLE line ("EXAMPLE: T2 consumes ...") stays; only the signature issues must go
    assert not [ln for ln in out.splitlines() if ln.startswith("ISSUE: T2 consumes")]


def test_lint_1596_shape(tmp_path):
    sig = "SeedBudget.count(full: Int, pr: Int, environment: [String: String] = ProcessInfo.processInfo.environment) -> Int"
    tasks = [
        {"id": "T1", "time": 2, "produces": f"{sig} (the printed line only)"},
        {"id": "T2", "time": 2, "consumes": f"{sig} (T1, the printed line only)"},
    ]
    assert "T2 consumes" not in pt("lint", "--plan", make_plan(tmp_path, tasks, [("T1", "T2")])).out


def test_lint_description_shape_needs_no_example(tmp_path):
    tasks = [
        {"id": "T1", "time": 2, "produces": "`slug(title: str) -> str`: lower case"},
        {"id": "T2", "time": 2, "consumes": "slug(title: str) -> str (T1)"},
    ]
    out = pt("lint", "--plan", make_plan(tmp_path, tasks, [("T1", "T2")])).out
    assert "T2 consumes" not in out
    assert not [ln for ln in out.splitlines() if ln.startswith("EXAMPLE:") and "T2" in ln]


def test_mismatch_prints_both_returns(tmp_path):
    tasks = [
        {"id": "T1", "time": 2, "produces": "f(a: int, b: int) -> int"},
        {"id": "T2", "time": 2, "consumes": "f(a: int) -> int (T1)"},
    ]
    out = pt("lint", "--plan", make_plan(tmp_path, tasks, [("T1", "T2")])).out
    assert "T2 consumes f(a: int) -> int but T1 produces f(a: int, b: int) -> int" in out
