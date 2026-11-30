"""A fix brief's and a rounds file's reviewer text is text to the #1015 brief check (#1243)."""
import sys

import pytest

from test_plan_tools import SCRIPTS
from test_findings_route import f, put, run  # noqa: F401  (the fixture)

sys.path.insert(0, str(SCRIPTS))
import finding_check as fc  # noqa: E402
import findings  # noqa: E402
import fleet_io  # noqa: E402
import fleet_roles  # noqa: E402


@pytest.fixture
def out(run, monkeypatch):
    root, sd, plan, report = run
    tmp = root.parent.resolve()
    monkeypatch.setenv("HOME", str(tmp / "home"))
    monkeypatch.setattr(fleet_roles, "SKILLS", tmp / "plug" / "skills")
    other = tmp / "home" / "github" / "other"
    (other / "src").mkdir(parents=True)
    (other / "src" / "a.py").write_text("a\n")
    return root, sd, plan, report, other


def L(**kw):
    return findings.finding_line({"id": "F-1", "file": "a.py", "line": 3, "problem": "p", "fix": "f", "tier": 1, "label": "R1", **kw})


def test_unquoted_blanks_finding_problem_and_fix_1243():
    assert findings.unquoted(L(problem="cd ~/github/other first", fix="see /tmp/y")) == "- F-1 a.py:3 -  (tier 1, from R1)"
    full = L(problem="cd ~/github/other first", fix="see /tmp/y", quote="q", fp="ab12", repeat="F-0", tier=2)
    assert findings.unquoted(full) == "- F-1 a.py:3 -  (tier 2, from R1, repeat of F-0) quote: `` fp: ab12"


def test_unquoted_blanks_through_the_last_tier_tail_1243():
    assert findings.unquoted(L(problem="x (tier 1, from Z) y ~/o", fix="z")) == "- F-1 a.py:3 -  (tier 1, from R1)"


def test_unquoted_blanks_rounds_problem_1243():
    row = {"round": 1, "id": "F-1", "file": "a.py", "line": 3, "problem": "cd ~/github/other", "tier": 1, "fp": "ab12", "state": "routed"}
    assert findings.unquoted(findings.rounds_text([row])) == "## Round 1\n\n- F-1 a.py:3 -  (tier 1) fp ab12: routed\n"


def test_unquoted_keeps_file_and_other_lines_1243():
    assert findings.unquoted(L(file="/o/x.py")).startswith("- F-1 /o/x.py:3 - ")
    for text in ("- Read ~/x (tier 1, from R1)", "- note ~/x - y", "a\nb\n"):
        assert findings.unquoted(text) == text


def test_route_brief_with_outside_example_paths_passes_1243(out):
    root, sd, plan, report, other = out
    r = report("FR1", [f("src/a.py", 12, 1, problem=f"run `cd {other}` first", fix=f"compare with {other}/src/a.py")])
    lines = findings.route(sd, plan, [r], "/sl/sl")
    assert len(lines) == 1
    brief = sd / "briefs" / "fix-F-T1-1.md"
    assert str(other) in brief.read_text(encoding="utf-8")
    assert fleet_io.brief_refusal(sd, brief, "fixer") is None
    with brief.open("a", encoding="utf-8") as fh:
        fh.write(f"Read {other}/src/a.py\n")
    assert fleet_io.brief_refusal(sd, brief, "fixer").startswith("error: brief ")


def test_rounds_file_with_outside_example_paths_passes_1243(out):
    root, sd, plan, report, other = out
    r = report("FR1", [f("src/a.py", 12, 1, problem=f"run `cd {other}` first", fix=f"compare with {other}/src/a.py")])
    findings.route(sd, plan, [r], "/sl/sl")
    rounds = sd / "briefs" / "rounds.md"
    assert findings.main(["rounds", "--plan", str(plan), "--out", str(rounds)]) == 0
    assert str(other) in rounds.read_text(encoding="utf-8")
    assert fleet_io.brief_refusal(sd, rounds, "final-reviewer") is None
