"""A `**Read first:**` entry may end in a `(note)` that stays with its path as a hint (#1300)."""
from __future__ import annotations

import sys
from pathlib import Path

from test_build_prime_read_first_604 import LEAD, cfg, touch
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import build_prime  # noqa: E402

WP = Path(__file__).resolve().parents[2] / "skills" / "writing-plans" / "SKILL.md"


def section(root, line):
    return build_prime.read_first_section(f"# T\n**Read first:** {line}\n**Spec:** s\n", root)


def listed(root, *entries):
    return LEAD + "\n".join(f"- {root.as_posix()}/{e}" for e in entries)


def test_comma_inside_parens_not_split(tmp_path, capsys):
    touch(tmp_path, "AGENTS.md", "spec.md")
    got = section(tmp_path, "AGENTS.md (rules 1 to 9), spec.md (sections 4 to 6, 9, 10)")
    assert got == listed(tmp_path, "AGENTS.md (rules 1 to 9)", "spec.md (sections 4 to 6, 9, 10)")
    assert capsys.readouterr().err == ""


def test_backticked_path_with_note(tmp_path, capsys):
    touch(tmp_path, "AGENTS.md")
    assert section(tmp_path, "`AGENTS.md` (rules 1 to 9)") == listed(tmp_path, "AGENTS.md (rules 1 to 9)")
    assert capsys.readouterr().err == ""


def test_file_name_with_parens_kept(tmp_path, capsys):
    touch(tmp_path, "notes (draft).md", "notes (old)")
    got = section(tmp_path, "notes (draft).md, notes (old)")
    assert got == listed(tmp_path, "notes (draft).md", "notes (old)")
    assert capsys.readouterr().err == ""


def test_missing_path_with_note_warns_path(tmp_path, capsys):
    assert section(tmp_path, "gone.md (x)") == listed(tmp_path, "gone.md (x)")
    assert capsys.readouterr().err == f"build_prime: read first: {tmp_path.as_posix()}/gone.md not found\n"


def test_plain_entries_unchanged(tmp_path, capsys):
    touch(tmp_path, "AGENTS.md", "spec.md")
    assert section(tmp_path, "AGENTS.md, spec.md") == listed(tmp_path, "AGENTS.md", "spec.md")
    assert capsys.readouterr().err == ""


def test_duplicate_path_first_note_wins(tmp_path):
    touch(tmp_path, "AGENTS.md")
    assert section(tmp_path, "AGENTS.md (one), AGENTS.md (two)") == listed(tmp_path, "AGENTS.md (one)")


def test_later_note_fills_a_plain_duplicate(tmp_path):
    touch(tmp_path, "AGENTS.md")
    assert section(tmp_path, "AGENTS.md, AGENTS.md (two)") == listed(tmp_path, "AGENTS.md (two)")


def test_nested_parens_note(tmp_path):
    touch(tmp_path, "AGENTS.md")
    assert section(tmp_path, "AGENTS.md (see (x), y)") == listed(tmp_path, "AGENTS.md (see (x), y)")


def test_long_note_does_not_break_the_stat(tmp_path, capsys):
    touch(tmp_path, "AGENTS.md")
    note = "n" * 400
    assert section(tmp_path, f"AGENTS.md ({note})") == listed(tmp_path, f"AGENTS.md ({note})")
    assert capsys.readouterr().err == ""


def test_testcmd_read_first_note(tmp_path, capsys):
    touch(tmp_path, "AGENTS.md")
    cfg(tmp_path, read_first=["AGENTS.md (rules 1 to 9)"])
    assert build_prime.read_first_section("# T\n", tmp_path) == listed(tmp_path, "AGENTS.md (rules 1 to 9)")
    assert capsys.readouterr().err == ""


def test_unbalanced_close_paren(tmp_path):
    assert build_prime.read_first_entries("a.md), spec.md") == ["a.md)", "spec.md"]
    assert section(tmp_path, "a.md), spec.md") == listed(tmp_path, "a.md)", "spec.md")


def test_read_first_entries_examples():
    got = build_prime.read_first_entries("AGENTS.md (rules 1 to 9), spec.md (sections 4 to 6, 9, 10)")
    assert got == ["AGENTS.md (rules 1 to 9)", "spec.md (sections 4 to 6, 9, 10)"]
    assert build_prime.read_first_entries(" a.md, `b.md` ,") == ["a.md", "`b.md`"]


def test_split_note_examples(tmp_path):
    touch(tmp_path, "notes (draft).md")
    assert build_prime.split_note("AGENTS.md (rules 1 to 9)", tmp_path) == ("AGENTS.md", "rules 1 to 9")
    assert build_prime.split_note("notes (draft).md", tmp_path) == ("notes (draft).md", "")
    assert build_prime.split_note("`spec.md` (sections 4 to 6)", tmp_path) == ("spec.md", "sections 4 to 6")


def test_writing_plans_names_note():
    s = WP.read_text(encoding="utf-8")
    assert "A Read first entry may end in a `(note)` after its path; the prime lists the path with that note as a hint." in s
    assert len(s.encode("utf-8")) < 11960
