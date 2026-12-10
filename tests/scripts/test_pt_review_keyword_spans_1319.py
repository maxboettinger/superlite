"""pt_review contract part 1: a span made only of keywords declares no name (#1319)."""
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


@pytest.mark.parametrize("exts", [(".swift",), (".ts",), (".kt",)])
@pytest.mark.parametrize("span", [
    "async let", "static func", "class func", "case let", "export default",
    "public static func", "static let", "final class", "export const", "async  let",
])
def test_keyword_only_spans_declare_nothing(span, exts):
    assert pt_review.symbol_names(f"`{span}`", exts) == []
    assert pt_review.symbol_names(f"runs both fetches with `{span}`", exts) == []
    assert pt_review.symbol_names(span, exts) == []


@pytest.mark.parametrize("item, want", [
    ("`func open()`", ["open"]),
    ("`var type: String`", ["type"]),
    ("`case open, closed`", ["open", "closed"]),
    ("`async let x = f()`", ["x"]),
    ("`public static func make() -> Foo`", ["make"]),
    ("`static let shared = Store()`", ["shared"]),
    ("`case let`, `struct Loader`", ["Loader"]),
])
def test_keyword_names_with_a_tail_still_declare(item, want):
    assert pt_review.symbol_names(item, (".swift",)) == want


def test_async_let_prose_gives_no_mismatch(tmp_path):
    (tmp_path / "Loader.swift").write_text(
        "struct Loader {\n    func load() async {\n        async let a = fetch()\n        _ = await a\n    }\n}\n",
        encoding="utf-8")
    (tmp_path / "plan.md").write_text(
        "# p\n\n### T1 loader · Complexity 2\n**Owns:** Loader.swift\n"
        "**Produces:** `Loader.load()` runs both fetches with `async let` · `static func` helpers stay private\n\n"
        "## Review Focus\n- loader: state\n", encoding="utf-8")
    plan = pt_review.parse_plan(tmp_path / "plan.md")
    assert [m.msg for m in pt_review.check_interfaces(plan, tmp_path, None)[0]] == []


@pytest.mark.parametrize("span, ext", [
    ("`async throws`", ".swift"),
    ("`async throws -> Data`", ".swift"),
    ("`async rethrows`", ".swift"),
    ("`public readonly`", ".ts"),
    ("`static readonly`", ".ts"),
    ("`public suspend`", ".kt"),
])
def test_effect_keywords_after_a_prefix_declare_nothing(span, ext):
    assert pt_review.symbol_names(span, (ext,)) == []


@pytest.mark.parametrize("span, ext, want", [
    ("`func suspend()`", ".swift", ["suspend"]),
    ("`public func suspend() async`", ".swift", ["suspend"]),
    ("`var readonly: Bool`", ".swift", ["readonly"]),
    ("`def readonly(self) -> bool`", ".swift", ["readonly"]),
    ("`public readonly()`", ".ts", ["readonly"]),
    ("`var readonly = true`", ".swift", ["readonly"]),
    ("`readonly: boolean`", ".ts", ["readonly"]),
    ("`func load() async throws -> Data`", ".swift", ["load"]),
])
def test_effect_keyword_names_with_a_tail_still_declare(span, ext, want):
    assert pt_review.symbol_names(span, (ext,)) == want
