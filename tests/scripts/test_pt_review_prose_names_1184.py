"""pt_review contract part 1: prose, values and expressions declare no name (#1184)."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "skills" / "subagent-driven-development" / "scripts" / "pt_review.py"

_spec = importlib.util.spec_from_file_location("pt_review", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")
pt_review = importlib.util.module_from_spec(_spec)
sys.modules["pt_review"] = pt_review
_spec.loader.exec_module(pt_review)

SW = (".swift",)
NV1 = ("`SectionTable.compactTabs(areas:pinned: [String]) -> [AppSection]`: Now when registered, "
       "`PinnedTabs.resolve(stored: pinned, choosable: choosablePins(areas:), defaults: defaultPins)`, `.more`")


def names(item: str, exts: tuple[str, ...] = SW) -> list[str]:
    return pt_review.symbol_names(item, exts)


def test_behaviour_item_declares_nothing():
    assert names("behaviour: `BarChart(_ model: BarChartModel)` keeps its API") == []
    assert names("Behavior: the cards") == []
    assert names("behaviour: these tests and `StubCard` use only `CardSpec`") == []


def test_label_lead_is_prose():
    assert names("behaviour: these tests and use only") == []
    assert names("words: `static func frameTitle(_ kind: PeriodKind) -> String` (Today)") == ["frameTitle"]
    assert names("total: Int") == ["total"]
    assert names("total: [String: Int] = [:]") == ["total"]
    assert names("status: C2 §5 row 20") == []
    assert names("count: 3") == []


@pytest.mark.parametrize("item", [
    '`ScopedBoard(title: "📊 Review", book:)`',
    '`Image(systemName: "chevron.right")`',
    "`open(.scope(home, p))`",
    "`Shell.screen(for: .destination(.scope(home, _)))` -> `.section`",
    "`BoardModel(title:, window: <.current(frame) when current>)`",
    "`PinnedTabs.choosing(section, at: slot, in: slots)`",
    "`NoticeScreen(text: Shell.unavailable)`",
    "`restore(stored, timeZone:)`",
    "`apply(router.scopeRequest, now:)`",
    "`.bars` draws `BarChart(model)`",
    "`PinnedTabs.resolve(stored: pinned, defaults: defaultPins)`",
])
def test_value_arguments_are_uses(item):
    assert names(item) == []


@pytest.mark.parametrize("item, want", [
    ("`cards(_:from:on:in home: CardHome, derivedEnabled:)`", ["cards"]),
    ("`Destination.scope(CardHome, Period)`", ["Destination.scope"]),
    ("`init<W: CardSpec>(_ card: W)`", ["init"]),
    ("`init(id: CardID, bind: @escaping @Sendable (Scope) -> AnyCard)`", ["init"]),
    ('`func f(_ x: Int = 0, label y: String = "a")`', ["f"]),
    ("`init(emoji:title:home:)`", ["init"]),
    ("`func at(_ frame: PeriodKind) -> AnyCard`, `var isChart: Bool`", ["at", "isChart"]),
])
def test_typed_signatures_still_declare(item, want):
    assert names(item) == want


@pytest.mark.parametrize("item, want", [
    ("`PeriodCards.hideable` scopes with `in: nil`", []),
    ("`drawsChart: Bool? = nil`", ["drawsChart"]),
    ("`AppSettings.pinnedTabs: [String]`", ["AppSettings.pinnedTabs"]),
    ("`weekly: [Card]` fixture == 3 cards", ["weekly"]),
])
def test_value_spans_after_colon(item, want):
    assert names(item) == want


@pytest.mark.parametrize("item, want", [
    ("`period.start <= now < period.end`", []),
    ("`LakeError.query(what).loadFailure`", []),
    ("`chrome.at(frame)`", []),
    ("`Foo<T>` (struct)", ["Foo"]),
])
def test_expressions_declare_nothing(item, want):
    assert names(item) == want


def test_language_gates():
    assert names("`createRequest(kind: string, answers: object) -> object`", (".js",)) == ["createRequest"]
    assert names("`f(model)`", (".js",)) == ["f"]
    assert names("`f(model)`", (".ts",)) == []
    assert names("`f(count: number)`", (".ts",)) == ["f"]
    assert names('`f("x")`', ()) == []
    assert names("`f(stored: pinned)`", ()) == ["f"]


def test_baseline_plan_items():
    assert names(NV1) == ["SectionTable.compactTabs"]


def test_end_to_end_swift_task(tmp_path):
    (tmp_path / "Board.swift").write_text("struct SectionTable {\n    func compactTabs(areas: [Area]) {}\n}\n", encoding="utf-8")
    (tmp_path / "plan.md").write_text(
        "# p\n\n### T1 board · Complexity 3\n**Owns:** Board.swift\n"
        f"**Produces:** {NV1}\n  behaviour: these tests and `StubCard` use only `CardSpec`\n\n"
        "## Review Focus\n- board: state\n", encoding="utf-8")
    plan = pt_review.parse_plan(tmp_path / "plan.md")
    assert [m.msg for m in pt_review.check_interfaces(plan, tmp_path, None)[0]] == []


def test_docs_tools_names_rules():
    row = next(l for l in (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines() if l.startswith("| `pt_review` |"))
    assert "then its Also-touches files" in row
    assert "a `behaviour:` item" in row


@pytest.mark.parametrize("item, exts, want", [
    ("`Board.make(...)` -> [Card]", SW, ["Board.make"]),
    ("`init(... kinds: ...)`", SW, ["init"]),
    ("`start(...args)`", (".ts",), ["start"]),
])
def test_elided_or_rest_arguments_are_no_values(item, exts, want):
    assert names(item, exts) == want


@pytest.mark.parametrize("item, exts, want", [
    ("`init<each T: CardSpec>(_ cards: repeat each T)`", SW, ["init"]),
    ("`run(_ body: nonisolated(nonsending) () async -> Void)`", SW, ["run"]),
    ("`launch(block: suspend () -> Unit)`", (".kt",), ["launch"]),
])
def test_type_position_keywords_are_no_values(item, exts, want):
    assert names(item, exts) == want


def test_commas_inside_generics_split_no_argument():
    assert names("`use(handler: Handler<Req, any, Res>)`", (".ts",)) == ["use"]
    assert names("`pick(a < b, other)`", (".ts",)) == []


def test_unquoted_label_type_is_judged_before_its_prose():
    assert names("total: Int - running sum, see: below") == ["total"]
    assert names("stored: pinned") == []
