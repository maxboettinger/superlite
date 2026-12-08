"""#1522: fixers carry the closest-seam rule and report a missing seam as a plan gap."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIXERS = ["agents/fixer-sonnet.md", "agents/fixer-sonnet-high.md", "agents/fixer-opus.md"]
SEAMS = ("Seams (the Bugfixes rule of `superlite:test-driven-development`): put each regression test at the seam "
         "where the bug happens, its call site. When that seam is missing, test at the closest seam that fails on "
         "the unfixed code for the same defect, and name the missing seam before the red part: "
         "`FIXED - <finding> - missing seam: <seam> - red: <summary line>`. When no seam fails first, make no fix: "
         "report `NOT_FIXED - <finding> - missing seam: <seam>; evidence: <your reproduction>`. The coordinator takes "
         "that line as a plan gap: it adds the seam or defers the fix, and no higher tier retries it.")
REPORT_END = "Never leave a finding off the list. A missing seam uses the two forms of the Seams paragraph."


def lines(rel):
    return (ROOT / rel).read_text(encoding="utf-8").splitlines()


def test_every_fixer_holds_the_seams_paragraph_before_rules():
    for rel in FIXERS:
        ls = lines(rel)
        assert ls.count(SEAMS) == 1, rel
        i = ls.index(SEAMS)
        assert ls[i + 1] == "", rel
        assert ls[i + 2] == "Rules:", rel
        assert ls[i - 1] == "", rel
        assert ls[i - 2].strip() and "NOT_FIXED" in ls[i - 2], rel


def test_seams_paragraph_names_both_forms_and_the_skill():
    for needle in ["superlite:test-driven-development",
                   "`FIXED - <finding> - missing seam: <seam> - red: <summary line>`",
                   "`NOT_FIXED - <finding> - missing seam: <seam>; evidence: <your reproduction>`",
                   "make no fix",
                   "no higher tier retries it"]:
        assert needle in SEAMS, needle


def test_report_paragraph_ends_with_the_missing_seam_sentence():
    for rel in FIXERS:
        last = [ln for ln in lines(rel) if ln.strip()][-1]
        assert last.startswith("Report, at most 150 words"), rel
        assert last.endswith(REPORT_END), rel
