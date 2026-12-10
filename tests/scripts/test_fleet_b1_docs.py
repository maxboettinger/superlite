"""Docs checks for the B1 fleet dispatch round changes."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills" / "subagent-driven-development" / "fleet.md"
DOC = ROOT / "docs" / "fleet.md"


def test_fleet_md_wait_any_background():
    text = SKILL.read_text(encoding="utf-8")
    for needle in ("fleet wait --any", "background", "BUSY Wn"):
        assert needle in text, needle


def test_fleet_md_names_stopped_line():
    text = SKILL.read_text(encoding="utf-8")
    for needle in ("stopped Wn", "build_prime"):
        assert needle in text, needle


def test_docs_fleet_lists_new_output():
    text = DOC.read_text(encoding="utf-8")
    needles = ("--any", "BUSY", "stopped W", "baseline_k=",
               "reported, waiting for coordinator",
               "run build_prime --plan PLAN first")
    for needle in needles:
        assert needle in text, needle
