"""#1183: an indented `e.g.` line under a Produces bullet keeps the field; later bullets stay Produces items."""
from __future__ import annotations

from test_lint_probe_examples import lint, plan
from test_plan_tools import SCRIPTS  # noqa: F401  (puts the scripts folder on sys.path)

import plan_tools

HEAD = "### T1 task t1 · Complexity 3 · Est. context 30k\n**Owns:** src/pkg/t1.py, tests/test_t1.py\n"
FEATURES = "**Components:** 1\n**LOC owned:** 100\n**Tests:** fast\n"


def fields(tmp_path, body):
    p = tmp_path / "plan.md"
    p.write_text("# Plan\n\n" + HEAD + body, encoding="utf-8")
    return plan_tools.Plan.load(str(p)).by_id["T1"].fields


def test_bullet_after_indented_eg_stays_a_produces_item(tmp_path):
    f = fields(tmp_path, "**Produces:**\n"
                         "- `pkg.t1.blake2b(data): bytes`\n"
                         "  e.g. blake2b(b'') -> b'x'\n"
                         "- `pkg.t1.login_hash(pw): str`\n"
                         "  e.g. login_hash('p') -> 'h'\n")
    assert f["produces"] == ["", "- `pkg.t1.blake2b(data): bytes`", "- `pkg.t1.login_hash(pw): str`"]
    assert f["e.g."] == ["blake2b(b'') -> b'x'", "login_hash('p') -> 'h'"]


def test_consecutive_eg_lines_then_bullet_returns_to_the_field(tmp_path):
    f = fields(tmp_path, "**Produces:**\n"
                         "- `pkg.t1.a(x): int`\n"
                         "  e.g. a(1) -> 2\n"
                         "  e.g. a(2) -> 3\n"
                         "* `pkg.t1.b(y): int`\n")
    assert f["produces"] == ["", "- `pkg.t1.a(x): int`", "* `pkg.t1.b(y): int`"]
    assert f["e.g."] == ["a(1) -> 2", "a(2) -> 3"]


def test_continuation_after_eg_stays_with_the_example(tmp_path):
    f = fields(tmp_path, "**Produces:**\n"
                         "- `pkg.t1.a(x): int`\n"
                         "  e.g. a(1) -> 2\n"
                         "    (one more word)\n"
                         "- `pkg.t1.b(y): int`\n"
                         "  continues b\n")
    assert f["e.g."] == ["a(1) -> 2", "(one more word)"]
    assert f["produces"] == ["", "- `pkg.t1.a(x): int`", "- `pkg.t1.b(y): int`", "continues b"]


def test_eg_after_inline_produces_then_bullet(tmp_path):
    f = fields(tmp_path, "**Produces:** `pkg.t1.a(x): int`\n"
                         "  e.g. a(1) -> 2\n"
                         "- `pkg.t1.b(y): int`\n")
    assert f["produces"] == ["`pkg.t1.a(x): int`", "- `pkg.t1.b(y): int`"]
    assert f["e.g."] == ["a(1) -> 2"]


def test_eg_without_an_enclosing_field_keeps_its_bullets(tmp_path):
    f = fields(tmp_path, "**Produces:** `pkg.t1.a(x): int`\n"
                         "\n"
                         "e.g. a(1) -> 2\n"
                         "- a(2) -> 3\n")
    assert f["produces"] == ["`pkg.t1.a(x): int`"]
    assert f["e.g."] == ["a(1) -> 2", "- a(2) -> 3"]


def test_lint_finds_the_consumed_second_bullet(tmp_path):
    t1 = (HEAD + FEATURES + "**Produces:**\n"
          "- `pkg.t1.blake2b(data: bytes) -> bytes`\n"
          "  e.g. blake2b(b'') -> b'x'\n"
          "- `pkg.t1.login_hash(pw: str) -> str`\n"
          "  e.g. login_hash('p') -> 'h'\n\n")
    t2 = ("### T2 task t2 · Complexity 3 · Est. context 30k\n**Owns:** src/pkg/t2.py, tests/test_t2.py\n" + FEATURES
          + "**Consumes:** `pkg.t1.login_hash(pw: str) -> str` (T1)\n\n")
    out = lint(plan(tmp_path, [t1, t2], edges=["T1 --> T2"]))
    assert "no Produces line defines it" not in out, out
