"""#1443: a packet warns when its --previous rounds file predates the findings ledger; findings rounds never shows an
earlier row of a dismissed finding as open; fixing.md says to write the rounds file right before the packet."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from helpers.workflow import packet_inline_git as git, packet_inline_repo as repo, packet_inline_run as run  # noqa: F401  (repo is a fixture)
from helpers import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import findings  # noqa: E402

FIXING = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "fixing.md"


def row(**kw):
    base = {"round": 1, "id": "F-T1-1", "file": "src/a.py", "line": 3, "problem": "p", "tier": 1, "fp": "abc",
            "state": "routed", "quote": ""}
    return base | kw


def packet(repo, prev):
    (repo / "plan.md").write_text("# p\n\n## Review Focus\n- none\n", encoding="utf-8")
    return run(repo, "--plan", str(repo / "plan.md"), "--base", git(repo, "rev-parse", "HEAD"), "--previous", str(prev))


def rounds_file(repo, ledger_age=None):
    prev = repo / "prev.md"
    prev.write_text("## Round 1\n\n- F-1 a.py:3 - p (tier 1) fp abc: routed\n", encoding="utf-8")
    if ledger_age is None:
        (repo / ".superlite" / "findings.jsonl").unlink(missing_ok=True)
    else:
        sd = repo / ".superlite"
        sd.mkdir(exist_ok=True)
        led = sd / "findings.jsonl"
        led.write_text('{"fp": "abc", "state": "dismissed"}\n', encoding="utf-8")
        t = prev.stat().st_mtime + ledger_age
        os.utime(led, (t, t))
    return prev


def test_packet_warns_on_a_rounds_file_older_than_the_ledger(repo):
    prev = rounds_file(repo, ledger_age=60)
    r = packet(repo, prev)
    assert r.returncode == 0, r.stderr
    assert f"warning: --previous {prev} is older than the findings ledger " in r.stderr
    assert "findings.jsonl (a findings route or dismiss ran after it was written)" in r.stderr
    assert f"sl findings rounds --plan PLAN --out {prev}, then rebuild the packet (#1443)" in r.stderr
    assert (repo / "packet.md").is_file()


def test_packet_quiet_when_the_rounds_file_is_newer_or_no_ledger(repo):
    for age in (-60, 0, None):
        r = packet(repo, rounds_file(repo, ledger_age=age))
        assert r.returncode == 0 and "is older than the findings ledger" not in r.stderr, (age, r.stderr)


def test_rounds_file_without_ledger_age_leaves_no_ledger(repo):
    rounds_file(repo, ledger_age=0)
    rounds_file(repo, ledger_age=None)
    assert not (repo / ".superlite" / "findings.jsonl").exists()


def test_rounds_one_line_per_fingerprint_and_round():
    rows = [row(), row(state="dismissed", ruling="no defect")]
    assert findings.rounds_text(rows) == "## Round 1\n\n- F-T1-1 src/a.py:3 - p (tier 1) fp abc: dismissed\n"


def test_rounds_marks_an_earlier_round_of_a_dismissed_finding():
    rows = [row(), row(round=2, id="F-T1-2", repeat="F-T1-1"), row(round=2, id="F-T1-2", state="dismissed")]
    assert findings.rounds_text(rows).splitlines() == [
        "## Round 1", "", "- F-T1-1 src/a.py:3 - p (tier 1) fp abc: routed (dismissed in round 2)",
        "", "## Round 2", "", "- F-T1-2 src/a.py:3 - p (tier 1) fp abc: dismissed"]


def test_rounds_rerouted_after_dismissal_is_not_marked():
    rows = [row(state="dismissed"), row(round=2, id="F-T1-2")]
    lines = findings.rounds_text(rows).splitlines()
    assert lines[2].endswith("fp abc: dismissed") and lines[-1].endswith("fp abc: routed")


def test_rounds_keeps_other_fingerprints_and_rows_without_one():
    rows = [row(), row(fp="def", id="F-T1-2"), row(fp="", id="F-T1-3"), row(fp="", id="F-T1-4"), row(state="dismissed")]
    lines = [ln for ln in findings.rounds_text(rows).splitlines() if ln.startswith("- ")]
    assert [ln.split()[1] for ln in lines] == ["F-T1-1", "F-T1-2", "F-T1-3", "F-T1-4"]
    assert lines[0].endswith("fp abc: dismissed")


def test_fixing_says_write_the_rounds_file_right_before_the_packet():
    line = next(ln for ln in FIXING.read_text(encoding="utf-8").splitlines() if ln.startswith("- **Later rounds:**"))
    assert "right before each later packet" in line and "findings rounds --plan PLAN --out FILE" in line
    assert "a packet built from an older file warns" in line
