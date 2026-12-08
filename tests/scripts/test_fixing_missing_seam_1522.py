"""The fix brief and fixing.md route a missing-seam NOT_FIXED as a plan gap (#1522)."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "subagent-driven-development" / "scripts"))
import findings  # noqa: E402

FIXING = ROOT / "skills" / "subagent-driven-development" / "fixing.md"

SEAM_BRIEF = ("Seams (`superlite:test-driven-development`, Bugfixes): test at the bug's call site; when that seam is "
              "missing, test at the closest seam that fails on the unfixed code and put `- missing seam: <seam>` before "
              "the `- red:` part; when no seam fails first, make no fix and report `NOT_FIXED - <finding> - missing seam: "
              "<seam>; evidence: <reproduction>` (a plan gap the coordinator rules on).")
DISMISS_HELP = "record a finding fingerprint as no defect or as a deferred fix"
ESCALATE = ("A `NOT_FIXED` whose reason starts `missing seam:` is no failed round: log no incident and move no tier up, "
            "since a stronger model cannot add a seam the plan lacks (**Missing seam** below).")
BULLET = ("- **Missing seam:** a fixer reports `NOT_FIXED - <finding> - missing seam: <seam>; evidence: <reproduction>` "
          "when no seam fails first on the unfixed code (`superlite:test-driven-development`, Bugfixes). It is a plan "
          "gap and a scope choice: a human orchestrator is asked, an AI orchestrator writes a `Ruling: [scope]` line. "
          "Add the seam: a plan task builds it (patch the plan, lint, dispatch, as for a FIX task); once that task is "
          "committed, route the same report again, and `findings route` keeps the finding's id and tier. Defer the "
          "fix: `\"$SL\" findings dismiss <fp> --ruling \"deferred: missing seam <seam>\" --plan PLAN`, so no later "
          "round routes it one tier up, and the ruling names the seam in the closing message.")
LATE = "A missing-seam NOT_FIXED skips the later tiers: **Missing seam** rules it at once."

ITEM = {"id": "F-T2-1", "file": "src/a.py", "line": 3, "problem": "p", "fix": "f", "tier": 1, "label": "FR1"}


def _fixing_lines() -> list[str]:
    return FIXING.read_text(encoding="utf-8").splitlines()


def test_task_brief_carries_the_seam_sentence_on_the_per_finding_line():
    task = SimpleNamespace(id="T2", owns=["src/a.py"])
    text = findings.brief_text("/abs/sl", Path("/abs/plan.md"), task, [dict(ITEM)], 1)
    assert text.count(SEAM_BRIEF) == 1
    line = next(ln for ln in text.splitlines() if SEAM_BRIEF in ln)
    assert line.startswith("Per finding:")
    assert line.endswith(" " + SEAM_BRIEF)


def test_coordinator_brief_carries_the_seam_sentence():
    text = findings.coordinator_text("/abs/sl", Path("/abs/plan.md"), [dict(ITEM)], 1, ["T1"])
    assert text.count(SEAM_BRIEF) == 1


def test_shared_lines_keeps_its_line_count():
    assert len(findings.shared_lines("/abs/sl")) == 6


def test_dismiss_help_names_a_deferred_fix(capsys, monkeypatch):
    monkeypatch.setenv("COLUMNS", "200")  # argparse wraps help at the terminal width
    with pytest.raises(SystemExit) as exc:
        findings.main(["--help"])
    assert exc.value.code == 0
    assert DISMISS_HELP in capsys.readouterr().out
    assert "needs no fix in this run: no defect, or a deferred fix" in findings.__doc__


def test_escalation_skips_a_missing_seam():
    lines = _fixing_lines()
    i = next(n for n, ln in enumerate(lines) if ln.startswith("- **Escalation:**"))
    assert "Never send the same brief to the same tier twice" in lines[i]
    assert lines[i].endswith(" " + ESCALATE)
    assert lines[i + 1] == BULLET


def test_bullet_names_both_paths():
    for part in ("Ruling: [scope]", "route the same report again", "keeps the finding's id and tier",
                 "findings dismiss <fp> --ruling \"deferred: missing seam <seam>\" --plan PLAN"):
        assert part in BULLET


def test_last_tier_paragraph_points_to_missing_seam():
    line = next(ln for ln in _fixing_lines() if "Notes still marked NOT_FIXED after the last tier" in ln)
    assert line.endswith(" " + LATE)
