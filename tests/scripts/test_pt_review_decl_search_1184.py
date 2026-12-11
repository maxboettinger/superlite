"""pt_review contract part 1 reads every task file: spaced Owns paths, Also-touches, JS properties and exports (#1184)."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts" / "pt_review.py"

_spec = importlib.util.spec_from_file_location("pt_review", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")
pt_review = importlib.util.module_from_spec(_spec)
sys.modules["pt_review"] = pt_review
_spec.loader.exec_module(pt_review)

SPACED_JS = "90 - Utils/_scripts/atlas-entity.js"
SPACED_TEST = "90 - Utils/_tests/atlas-entity.test.js"


def make_plan(tmp_path: Path, owns: str, produces: str, extra: str = "") -> "pt_review.Plan":
    (tmp_path / "plan.md").write_text(
        f"# kit plan\n\n### T1 kit · Complexity 3\n**Owns:** {owns}\n{extra}**Produces:** {produces}\n\n"
        "## Review Focus\n- kit: state\n", encoding="utf-8")
    return pt_review.parse_plan(tmp_path / "plan.md")


def write(root: Path, rel: str, text: str) -> None:
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_text(text, encoding="utf-8")


def messages(plan, root: Path) -> list[str]:
    return [m.msg for m in pt_review.check_interfaces(plan, root, None)[0]]


def test_owns_keeps_backticked_path_with_spaces(tmp_path):
    plan = make_plan(tmp_path, f"`{SPACED_JS}`, `{SPACED_TEST}`", "none")
    assert plan.tasks["T1"].owns() == [SPACED_JS, SPACED_TEST]
    plan = make_plan(tmp_path, f"foo bar.js, `{SPACED_JS}` (new), src/a.js", "none")
    assert plan.tasks["T1"].owns() == [SPACED_JS, "src/a.js"]


def test_also_touches_parsed(tmp_path):
    plan = make_plan(tmp_path, "Sources/A/Scope.swift", "none",
                     "**Also-touches:** Sources/A/AnyCard.swift, Sources/A/Scope.swift\n")
    assert plan.tasks["T1"].also_touches() == ["Sources/A/AnyCard.swift"]
    assert plan.tasks["T1"].owns() == ["Sources/A/Scope.swift"]
    assert make_plan(tmp_path, "Sources/A/Scope.swift", "none").tasks["T1"].also_touches() == []


def test_also_touches_searched(tmp_path):
    also = "**Also-touches:** Sources/A/AnyCard.swift\n"
    write(tmp_path, "Sources/A/Scope.swift", "struct Scope {\n}\n")
    write(tmp_path, "Sources/A/AnyCard.swift", "extension AnyCard {\n    var isChart: Bool { true }\n}\n")
    produces = "`var isChart: Bool`"
    assert messages(make_plan(tmp_path, "Sources/A/Scope.swift", produces, also), tmp_path) == []
    assert messages(make_plan(tmp_path, "Sources/A/Scope.swift", produces), tmp_path) == [
        "T1 Produces: `isChart` not declared in Sources/A/Scope.swift"]
    write(tmp_path, "Sources/A/AnyCard.swift", "extension AnyCard {\n}\n")
    assert messages(make_plan(tmp_path, "Sources/A/Scope.swift", produces, also), tmp_path) == [
        "T1 Produces: `isChart` not declared in Sources/A/Scope.swift, Sources/A/AnyCard.swift"]


def test_also_touches_test_files_searched_and_listed_last(tmp_path):
    write(tmp_path, "src/a.ts", "export const a = 1;\n")
    write(tmp_path, "tests/helper.ts", "export function fake() {}\n")
    also = "**Also-touches:** tests/helper.ts, src/b.ts\n"
    plan = make_plan(tmp_path, "src/a.ts, tests/a.test.ts", "`fake()`", also)
    assert messages(plan, tmp_path) == []
    plan = make_plan(tmp_path, "src/a.ts, tests/a.test.ts", "`gone()`", also)
    assert messages(plan, tmp_path) == [
        "T1 Produces: `gone` not declared in src/a.ts, src/b.ts, tests/a.test.ts, tests/helper.ts"]


def test_code_only_in_also_touches_is_searched_by_declaration(tmp_path):
    write(tmp_path, "src/b.ts", "export function make() {}\n")
    plan = make_plan(tmp_path, "docs/guide.md", "`make()`", "**Also-touches:** src/b.ts\n")
    assert messages(plan, tmp_path) == []
    assert pt_review.DOCS_NOTES == []
    plan = make_plan(tmp_path, "docs/guide.md", "`gone()`", "**Also-touches:** src/b.ts\n")
    assert messages(plan, tmp_path) == ["T1 Produces: `gone` not declared in src/b.ts"]
    plan = make_plan(tmp_path, "docs/guide.md", "`gone()`", "**Also-touches:** tools/gen.py\n")
    assert messages(plan, tmp_path) == []
    assert pt_review.DOCS_NOTES == ["T1"]


def test_ts_object_property_declared(tmp_path):
    write(tmp_path, "session/agent.ts",
          "runPasswordLogin({\n  postJson: (url, body, referer) =>\n    exchange(url, body),\n});\n")
    plan = make_plan(tmp_path, "session/agent.ts",
                     "`passwordLogin` passes `postJson: (url, body, referer) => exchange(…)` to `runPasswordLogin`")
    assert messages(plan, tmp_path) == []


def test_ts_interface_property_declared(tmp_path):
    write(tmp_path, "src/deps.ts",
          "interface Deps {\n  readonly postJson?: (url: string) => Promise<Response>;\n}\n")
    assert pt_review.find_declaration(tmp_path, ["src/deps.ts"], "postJson") == ("src/deps.ts", 2)


def test_ts_switch_case_is_not_a_property(tmp_path):
    write(tmp_path, "src/a.ts", "switch (x) {\n  case postJson:\n    break;\n}\n// postJson: nope\n")
    assert pt_review.find_declaration(tmp_path, ["src/a.ts"], "postJson") is None


def test_commonjs_export_declared(tmp_path):
    write(tmp_path, "src/atlas-entity.cjs",
          "module.exports.bridgeApi = function (app) {\n  return null;\n};\nexports.findNote = findNote;\n")
    plan = make_plan(tmp_path, "src/atlas-entity.cjs",
                     "atlasEntity.bridgeApi(app: object) -> object | null · atlasEntity.findNote(app: object) -> object")
    assert messages(plan, tmp_path) == []
    assert pt_review.DOCS_NOTES == []
    plan = make_plan(tmp_path, "src/atlas-entity.cjs", "atlasEntity.missing(x: object) -> object")
    assert messages(plan, tmp_path) == ["T1 Produces: `missing` not declared in src/atlas-entity.cjs"]


def test_commonjs_comparison_is_not_an_export(tmp_path):
    write(tmp_path, "src/a.cjs", "if (exports.findNote === undefined) {}\n")
    assert pt_review.find_declaration(tmp_path, ["src/a.cjs"], "findNote") is None


def test_commonjs_plan_with_spaces_no_module_noise(tmp_path):
    write(tmp_path, SPACED_JS, "function bridgeApi(app) {\n  return null;\n}\n")
    plan = make_plan(tmp_path, f"`{SPACED_JS}`, `{SPACED_TEST}`",
                     "atlasEntity.bridgeApi(app: object) -> object | null")
    found = messages(plan, tmp_path)
    assert found == []
    assert not any("no module found" in m for m in found)
    assert pt_review.DECLARED_NOTES == ["T1"]


def test_unreadable_stack_is_a_note(tmp_path, capsys):
    plan = make_plan(tmp_path, "the Lua scripts of the vault", "`mount(el: Element) -> App`")
    assert plan.tasks["T1"].owns() == []
    assert messages(plan, tmp_path) == []
    code = pt_review.main(["contract", "--plan", str(tmp_path / "plan.md"), "--root", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 0
    assert "note: part1: T1 has no code files; Produces not checked" in out
    assert "no module found" not in out


def test_swift_subscript_declared(tmp_path):
    write(tmp_path, "Sources/A/Scope.swift",
          "struct Scope {\n    public subscript(home: CardHome) -> ScopeSelection {\n        sel\n    }\n}\n")
    write(tmp_path, "Sources/A/Use.swift", "let a = self.subscript(x)\n")
    assert pt_review.find_declaration(tmp_path, ["Sources/A/Scope.swift"], "subscript") == ("Sources/A/Scope.swift", 2)
    assert pt_review.find_declaration(tmp_path, ["Sources/A/Use.swift"], "subscript") is None


def test_python_path_unchanged(tmp_path):
    write(tmp_path, "kit.py", "def make(a: str):\n    return a\n")
    write(tmp_path, "extra.ts", "export function other() {}\n")
    plan = make_plan(tmp_path, "kit.py", "kit.make(a: int)", "**Also-touches:** extra.ts\n")
    found = messages(plan, tmp_path)
    assert len(found) == 1 and found[0].startswith("T1 Produces: ") and "int" in found[0], found
    assert pt_review.DECLARED_NOTES == []


def test_quoted_property_with_lower_case_type_declares():
    assert pt_review.symbol_names("`count: number`", (".ts",)) == ["count"]
    assert pt_review.symbol_names("`stored: pinned`", (".swift",)) == []
