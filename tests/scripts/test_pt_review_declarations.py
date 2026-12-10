"""Tests for pt_review: declaration contract for non-Python producers and the checkpoint diff."""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from _fixtures import FIXTURES  # noqa: E402

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent.parent / "skills" / "subagent-driven-development" / "scripts" / "pt_review.py"

_spec = importlib.util.spec_from_file_location("pt_review", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")
pt_review = importlib.util.module_from_spec(_spec)
sys.modules["pt_review"] = pt_review
_spec.loader.exec_module(pt_review)


def swift(tmp_path: Path) -> Path:
    dest = tmp_path / "swiftproj"
    shutil.copytree(FIXTURES / "review_swift", dest)
    return dest


def basic(tmp_path: Path) -> Path:
    dest = tmp_path / "basicproj"
    shutil.copytree(FIXTURES / "review_basic", dest)
    return dest


def contract(proj: Path, *extra: str) -> int:
    return pt_review.main(["contract", "--plan", str(proj / "plan.md"), "--root", str(proj), *extra])


def test_swift_produces_declared_is_verified(tmp_path, capsys):
    proj = swift(tmp_path)
    assert contract(proj, "--seam", "T1,T2") == 0
    out = capsys.readouterr().out
    assert "part1:" in out and "checked by declaration" in out
    log = [json.loads(ln) for ln in (proj / ".superlite" / "incidents.jsonl").read_text().splitlines()]
    assert [e["kind"] for e in log] == ["verified"]


def test_swift_produces_missing_is_mismatch(tmp_path, capsys):
    proj = swift(tmp_path)
    plan = proj / "plan.md"
    plan.write_text(plan.read_text().replace("NotificationPreferences.level(for", "Missing.thing(for", 1))
    assert contract(proj, "--seam", "T1,T2") == 1
    out = capsys.readouterr().out
    lines = [ln for ln in out.splitlines() if ln.startswith("MISMATCH part1")]
    assert len(lines) == 1 and "`thing`" in lines[0] and "Sources/Kit/Notifications.swift" in lines[0]


def test_check_interfaces_values(tmp_path):
    proj = swift(tmp_path)
    plan = pt_review.parse_plan(proj / "plan.md")
    assert pt_review.check_interfaces(plan, proj, ["T1"]) == ([], 1)


def test_declaration_ignores_comments_and_strings(tmp_path):
    (tmp_path / "A.swift").write_text(
        '// struct OnlyComment {\n'
        'let s = "struct OnlyString"\n'
        '    * class Starred\n'
        'let x = 1 // enum Trailing\n'
        'public struct Real: Sendable {\n', encoding="utf-8")
    find = pt_review.find_declaration
    assert find(tmp_path, ["A.swift"], "OnlyComment") is None
    assert find(tmp_path, ["A.swift"], "OnlyString") is None
    assert find(tmp_path, ["A.swift"], "Starred") is None
    assert find(tmp_path, ["A.swift"], "Trailing") is None
    assert find(tmp_path, ["A.swift"], "Real") == ("A.swift", 5)


def test_swift_case_list_declares_every_case(tmp_path):
    """#78: `case small, medium, large` declares all three; payloads and raw values do not hide a case."""
    (tmp_path / "A.swift").write_text(
        "enum Size {\n"
        "    case small, medium, large\n"
        "    case ok(Int), failed(code: Int, msg: String)\n"
        '    case a = "x", b = "y"\n'
        "}\n"
        "switch s { case .tiny, .huge: break }\n", encoding="utf-8")
    find = pt_review.find_declaration
    assert find(tmp_path, ["A.swift"], "small") == ("A.swift", 2)
    assert find(tmp_path, ["A.swift"], "medium") == ("A.swift", 2)
    assert find(tmp_path, ["A.swift"], "large") == ("A.swift", 2)
    assert find(tmp_path, ["A.swift"], "failed") == ("A.swift", 3)
    assert find(tmp_path, ["A.swift"], "b") == ("A.swift", 4)
    assert find(tmp_path, ["A.swift"], "code") is None  # a payload label is not a case
    assert find(tmp_path, ["A.swift"], "huge") is None  # a switch pattern is not a declaration


def test_swift_case_list_nested_payload_and_wrapped_lines(tmp_path):
    """#78 review: nested payload parentheses and a list wrapped across lines still declare every case."""
    (tmp_path / "A.swift").write_text(
        "enum E {\n"
        "    case ok((Int, Int)), run(handler: (Int) -> Void), stop\n"
        "    case small,\n"
        "         medium,\n"
        "         large\n"
        "}\n", encoding="utf-8")
    find = pt_review.find_declaration
    assert find(tmp_path, ["A.swift"], "run") == ("A.swift", 2)
    assert find(tmp_path, ["A.swift"], "stop") == ("A.swift", 2)
    assert find(tmp_path, ["A.swift"], "medium") == ("A.swift", 3)
    assert find(tmp_path, ["A.swift"], "large") == ("A.swift", 3)


def test_declaration_skips_test_files(tmp_path):
    (tmp_path / "Tests").mkdir()
    (tmp_path / "Tests" / "T.swift").write_text("struct Foo {}\n", encoding="utf-8")
    assert pt_review.find_declaration(tmp_path, ["Tests/T.swift"], "Foo") is None


def test_declaration_line_in_fixture(tmp_path):
    proj = swift(tmp_path)
    hit = pt_review.find_declaration(proj, ["Sources/Kit/Notifications.swift"], "NotificationPreferences")
    assert hit == ("Sources/Kit/Notifications.swift", 12)


def test_python_fixture_unchanged(tmp_path, capsys):
    proj = basic(tmp_path)
    assert contract(proj) == 0
    assert "declaration" not in capsys.readouterr().out
    wb = proj / "src" / "minisheet" / "workbook.py"
    wb.write_text(wb.read_text(encoding="utf-8").replace(
        "def set(self, ref: str, raw: str) -> list[str]", "def set(self, raw: str, ref: str) -> set[str]"), encoding="utf-8")
    assert contract(proj) == 1
    assert "parameter order differs" in capsys.readouterr().out


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q")
    git(r, "config", "user.email", "t@t")
    git(r, "config", "user.name", "t")
    (r / "base.py").write_text("x = 1\n", encoding="utf-8")
    git(r, "add", "base.py")
    git(r, "commit", "-q", "-m", "base")
    return r


def test_diff_uses_newest_checkpoint_sha(repo):
    base = git(repo, "rev-parse", "HEAD")
    (repo / "new.py").write_text("y = 2\n", encoding="utf-8")
    git(repo, "add", "new.py")  # shadow commit holding new.py without moving HEAD
    tree = git(repo, "write-tree")
    sha = git(repo, "commit-tree", tree, "-p", base, "-m", "T1")
    git(repo, "update-ref", "refs/superlite/r/T1", sha)
    git(repo, "reset", "-q")
    (repo / ".superlite").mkdir()
    (repo / ".superlite" / "checkpoints.json").write_text(
        json.dumps({"entries": [{"task": "T0", "sha": base}, {"task": "T1", "sha": sha}]}), encoding="utf-8")
    assert pt_review.diff_head(repo) == sha
    assert "new.py" in pt_review.git_diff_stat(repo, base)
    assert "new.py" in pt_review.source_excerpts(repo, base, ["new.py"])


def test_diff_without_checkpoints_uses_working_tree(repo):
    base = git(repo, "rev-parse", "HEAD")
    assert pt_review.diff_head(repo) is None
    (repo / "base.py").write_text("x = 2\n", encoding="utf-8")
    assert "base.py" in pt_review.git_diff_stat(repo, base)


@pytest.mark.parametrize("entries", [[{"sha": None}], [{"sha": "--output=x"}], [{"sha": 5}], "abc", {"a": 1}, [], [{}]])
def test_diff_head_malformed_entries_is_none(tmp_path, entries):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "checkpoints.json").write_text(json.dumps({"entries": entries}), encoding="utf-8")
    assert pt_review.diff_head(tmp_path) is None


def test_diff_head_accepts_short_ids(tmp_path):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "checkpoints.json").write_text(json.dumps({"entries": [{"sha": "a1"}, {"sha": "b2"}]}), encoding="utf-8")
    assert pt_review.diff_head(tmp_path) == "b2"


# ---- Removes: the contract skips names a committed task removed

RM_HEAD = "# plan\n\n```mermaid\nflowchart LR\n%% taskgraph\nP1 --> X2\n```\n\n"


def rm_plan(tmp_path: Path, p1_owns: str = "A.swift", p1_produces: str = "`struct Card`, `typealias AnyBoardCard = Card`",
            removes: str = "typealias AnyBoardCard (P1)") -> "pt_review.Plan":
    (tmp_path / "A.swift").write_text("struct Card {}\n", encoding="utf-8")
    (tmp_path / "plan.md").write_text(
        RM_HEAD + f"### P1 cards · Complexity 3\n**Owns:** {p1_owns}\n**Produces:** {p1_produces}\n\n"
        f"### X2 drop · Complexity 3\n**Owns:** B.swift\n**Removes:** {removes}\n**Produces:** none\n\n"
        "## Review Focus\n- cards: state\n", encoding="utf-8")
    return pt_review.parse_plan(tmp_path / "plan.md")


def ledger(tmp_path: Path, text: str) -> Path:
    p = tmp_path / ".superlite" / "progress.md"
    p.parent.mkdir(exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def test_committed_tasks_reads_commit_lines(tmp_path):
    p = ledger(tmp_path, "- commit T1 abc1234\n- commit X2 0123456789abcdef\n- Ruling: commit T3 later\n* commit T2 abcdef1\n- commit T4 zz\n")
    assert pt_review.committed_tasks(p) == {"T1", "X2", "T2"}
    assert pt_review.committed_tasks(tmp_path / "missing.md") == set()


def test_removes_entries_forms(tmp_path):
    plan = rm_plan(tmp_path, removes="typealias AnyBoardCard (P1b) · `kinds`, PeriodTab: Codable (bridge)")
    assert pt_review.removes_entries(plan) == [("X2", "AnyBoardCard", "P1b"), ("X2", "kinds", None), ("X2", "PeriodTab", None)]
    assert pt_review.removes_entries(rm_plan(tmp_path, removes="none")) == []
    (tmp_path / "plan.md").write_text(RM_HEAD + "### P1 c · Complexity 3\n**Owns:** A.swift\n**Produces:** `struct Card`\n", encoding="utf-8")
    assert pt_review.removes_entries(pt_review.parse_plan(tmp_path / "plan.md")) == []


@pytest.mark.parametrize("removes,hits", [("load", ["P1"]), ("Store.load", ["P1"]), ("oad", []), ("load (P9)", [])])
def test_removes_hits_matches_qualified_and_leaf(tmp_path, removes, hits):
    plan = rm_plan(tmp_path, p1_produces="`Store.load(id: String) -> Item`", removes=removes)
    assert [h[3] for h in pt_review.removes_hits(plan)] == [hits]


def test_removes_hits_never_hits_the_remover(tmp_path):
    plan = rm_plan(tmp_path, removes="Card")
    (tmp_path / "plan.md").write_text(
        RM_HEAD + "### P1 c · Complexity 3\n**Owns:** A.swift\n**Produces:** none\n\n"
        "### X2 d · Complexity 3\n**Owns:** B.swift\n**Removes:** Card\n**Produces:** `struct Card`\n", encoding="utf-8")
    assert [h[3] for h in pt_review.removes_hits(pt_review.parse_plan(tmp_path / "plan.md"))] == [[]]
    assert plan


def test_removed_name_skipped_once_remover_committed(tmp_path):
    plan = rm_plan(tmp_path)
    ms, _n = pt_review.check_interfaces(plan, tmp_path, None, committed={"P1"})
    assert len(ms) == 1 and "AnyBoardCard" in ms[0].msg
    assert pt_review.check_interfaces(plan, tmp_path, None, committed={"P1", "X2"}) == ([], 1)
    assert pt_review.REMOVED_NOTES == ["P1 Produces AnyBoardCard: removed by X2"]


def test_check_interfaces_reads_root_ledger(tmp_path):
    plan = rm_plan(tmp_path)
    assert len(pt_review.check_interfaces(plan, tmp_path, None)[0]) == 1
    ledger(tmp_path, "- commit X2 abc1234\n")
    assert pt_review.check_interfaces(plan, tmp_path, None) == ([], 1)


@pytest.mark.parametrize("seam", [None, "P1,X2"])
def test_contract_prints_removed_note(tmp_path, capsys, seam):
    rm_plan(tmp_path)
    led = ledger(tmp_path, "- commit X2 abc1234\n")
    argv = ["contract", "--plan", str(tmp_path / "plan.md"), "--root", str(tmp_path), "--ledger", str(led)]
    if seam:
        argv += ["--seam", seam]
    assert pt_review.main(argv) == 0
    assert "note: part1: P1 Produces AnyBoardCard: removed by X2; not checked" in capsys.readouterr().out


@pytest.mark.parametrize("done", [True, False])
def test_python_removed_item_skipped(tmp_path, done):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "pkg" / "mod.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "plan.md").write_text(
        RM_HEAD + "### P1 m · Complexity 3\n**Owns:** pkg/mod.py\n**Produces:** `pkg.mod.gone(x: int) -> int`\n\n"
        "### X2 d · Complexity 3\n**Owns:** pkg/other.py\n**Removes:** gone (P1)\n**Produces:** none\n", encoding="utf-8")
    plan = pt_review.parse_plan(tmp_path / "plan.md")
    ms, _n = pt_review.check_interfaces(plan, tmp_path, None, committed={"X2"} if done else set())
    assert (ms == []) if done else (len(ms) == 1)


# ---- JS function keys and class fields declare

API_JS = ("export const api = {\n  postJson: (url, body) => fetch(url),\n  items: [],\n  load: async function (id) {\n  },\n"
          "  one: x => x + 1,\n  later: async (\n    a,\n  ) => a,\n  gen: function* () {},\n  count: 3,\n};\n")


@pytest.mark.parametrize("suffix", [".js", ".mjs", ".cjs", ".jsx"])
def test_js_function_keys_declare(tmp_path, suffix):
    (tmp_path / f"api{suffix}").write_text(API_JS, encoding="utf-8")
    find = pt_review.find_declaration
    for name, line in (("postJson", 2), ("load", 4), ("one", 6), ("later", 7), ("gen", 10)):
        assert find(tmp_path, [f"api{suffix}"], name) == (f"api{suffix}", line), name
    for name in ("items", "count"):
        assert find(tmp_path, [f"api{suffix}"], name) is None, name


def test_js_class_fields_declare(tmp_path):
    (tmp_path / "store.js").write_text(
        "class Store {\n  count = 0;\n  static #cache = new Map();\n  handler = (e) => {\n    total = e.n;\n    this.x = 1;\n  };\n"
        "  ready;\n  save() {\n    pending = 1;\n  }\n}\nlimit = 5;\n", encoding="utf-8")
    find = pt_review.find_declaration
    for name, line in (("count", 2), ("cache", 3), ("handler", 4), ("ready", 8)):
        assert find(tmp_path, ["store.js"], name) == ("store.js", line), name
    for name in ("total", "x", "pending", "limit"):
        assert find(tmp_path, ["store.js"], name) is None, name


def test_ts_class_field_without_type_declares(tmp_path):
    (tmp_path / "shape.ts").write_text("export class Shape {\n  sides = 4;\n  area(): number { return 0; }\n}\n", encoding="utf-8")
    assert pt_review.find_declaration(tmp_path, ["shape.ts"], "sides") == ("shape.ts", 2)


def test_js_value_keys_and_calls_stay_values(tmp_path):
    (tmp_path / "app.js").write_text(
        "export function main() {\n  load();\n  this.flush();\n  const r = render(x);\n  items: [],\n"
        "  cb: callback,\n  label: \"x\" ? a : b,\n  case: 1,\n}\n", encoding="utf-8")
    for name in ("cb", "label", "items", "load"):
        assert pt_review.find_declaration(tmp_path, ["app.js"], name) is None, name


@pytest.mark.parametrize("produces,bad", [("`api.postJson(url: string, body: object) -> Promise`", 0), ("`api.missing(url: string) -> Promise`", 1)])
def test_js_function_key_end_to_end(tmp_path, produces, bad):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "api.js").write_text(API_JS, encoding="utf-8")
    (tmp_path / "plan.md").write_text(
        RM_HEAD + f"### P1 api · Complexity 3\n**Owns:** src/api.js\n**Produces:** {produces}\n\n"
        "### X2 d · Complexity 3\n**Owns:** src/b.js\n**Produces:** none\n", encoding="utf-8")
    ms, _n = pt_review.check_interfaces(pt_review.parse_plan(tmp_path / "plan.md"), tmp_path, None)
    assert len(ms) == bad
    if bad:
        assert "`missing` not declared" in ms[0].msg


def test_js_class_fields_survive_generator_methods(tmp_path):
    (tmp_path / "gen.js").write_text(
        "class A {\n  *walk() {\n    inner = 1;\n  }\n  ready;\n}\n", encoding="utf-8")
    assert pt_review.find_declaration(tmp_path, ["gen.js"], "ready") == ("gen.js", 5)
    assert pt_review.find_declaration(tmp_path, ["gen.js"], "inner") is None


def test_js_class_wrapped_params_and_array_elements_are_not_fields(tmp_path):
    (tmp_path / "w.js").write_text(
        "class A {\n  constructor(\n    wrapped\n  ) {}\n  list = [\n    element\n  ];\n  real;\n}\n", encoding="utf-8")
    assert pt_review.find_declaration(tmp_path, ["w.js"], "wrapped") is None
    assert pt_review.find_declaration(tmp_path, ["w.js"], "element") is None
    assert pt_review.find_declaration(tmp_path, ["w.js"], "real") == ("w.js", 8)


def test_js_class_word_that_is_not_a_class_head_opens_no_class_body(tmp_path):
    (tmp_path / "k.js").write_text(
        "const o = {\n  class: \"btn\",\n  run() {\n    x = 1;\n  },\n};\n"
        "const t = `<p class=\"row\">`;\nfunction f() {\n  y = 2;\n}\n", encoding="utf-8")
    assert pt_review.find_declaration(tmp_path, ["k.js"], "x") is None
    assert pt_review.find_declaration(tmp_path, ["k.js"], "y") is None
