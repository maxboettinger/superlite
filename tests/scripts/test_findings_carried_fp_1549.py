"""#1549: findings route takes a report finding's carried `fp` when the ledger holds it for the same file."""
import re
import sys
from pathlib import Path

import pytest

from test_findings_route import f, run  # noqa: F401  (the route fixture)
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import findings  # noqa: E402
import finding_check as fc  # noqa: E402

GAP = "missing seam: parse() has no public entry; evidence: probe p3 raised KeyError"
FP0 = fc.fingerprint("src/a.py", "", "p wrong")
S1 = ("A finding you report open keeps its brief line's file and copies that line's `fp:` value into its JSON finding as "
      "`\"fp\"`, so `findings route` matches it to the finding it reports on (#1549).")
S2 = ("A report finding's `fp` (a fixer copies its brief line's `fp:`) is its fingerprint when a routed, plan-gap or "
      "dismissed ledger row of the same file holds it; otherwise the file and quote (the problem text when unquoted) make it.")
S3 = ("; a finding whose problem starts `missing seam:` (a fixer's plan gap) prints `PLAN GAP <fp> <id> ...` on stderr, gets no "
      "brief and keeps its tier, and `findings dismiss <fp> --ruling \"deferred: ...\"` records a deferred fix as well as a ruled "
      "no-defect (#1522); a report finding's `fp` (a fixer copies its brief line's `fp:`) is its fingerprint when a routed, "
      "plan-gap or dismissed row of the same file holds it, so a rewritten unquoted finding keeps its id and `findings dismiss` "
      "closes the original (#1549)")
S3B = ("; a finding whose problem starts `missing seam:` (a fixer's plan gap) prints `PLAN GAP <fp> <id> ...` on stderr, gets no "
       "brief and keeps its tier, and `findings dismiss <fp> --ruling \"deferred: ...\" --plan PLAN` with that line's fp records a "
       "deferred fix as well as a ruled no-defect (#1522); a verified report finding's `fp` (a fixer copies its brief line's `fp:`) "
       "is its fingerprint when a routed, plan-gap or dismissed row of the same file holds it, so a rewritten unquoted plan gap "
       "keeps the original's id and tier and its dismissal closes the original, and an ordinary repeat follows the repeat rules "
       "above (#1549)")
LEN_BEFORE = 6  # len(shared_lines) before the #1549 edit


def _round_one(run, tier=1, extra=()):
    root, sd, plan, report = run
    lines = findings.route(sd, plan, [report("R1", [f("src/a.py", 3, tier, "p wrong", "x", ""), *extra])], "/sl/sl")
    assert any("fix-F-T1-1.md" in ln for ln in lines)
    return lines


def _gap(report, carried, label="F-T1-1"):
    return report(label, [f("src/a.py", 3, 1, GAP, "", "") | {"fp": carried}])


def _gap_lines(capsys):
    return [ln for ln in capsys.readouterr().err.splitlines() if ln.startswith("PLAN GAP")]


def test_unquoted_gap_with_carried_fp_keeps_id_and_tier(run, capsys):
    root, sd, plan, report = run
    _round_one(run, tier=2)
    capsys.readouterr()
    lines = findings.route(sd, plan, [_gap(report, FP0)], "/sl/sl")
    assert not any(ln.startswith("fixer") for ln in lines)
    err = _gap_lines(capsys)
    assert len(err) == 1 and err[0].startswith(f"PLAN GAP {FP0} F-T1-1 src/a.py:3")
    row = [r for r in fc.load(sd) if r.get("fp") == FP0][-1]
    assert (row["state"], row["id"], int(row["tier"])) == ("plan-gap", "F-T1-1", 2)


def test_dismissing_the_carried_gap_drops_a_later_repeat(run, capsys):
    root, sd, plan, report = run
    _round_one(run)
    capsys.readouterr()
    findings.route(sd, plan, [_gap(report, FP0)], "/sl/sl")
    printed = _gap_lines(capsys)[0].split()[2]
    assert findings.dismiss(sd, printed, "deferred: missing seam parse()") == (0, f"dismissed {FP0}")
    for rep in (report("R2", [f("src/a.py", 3, 1, "p wrong", "x", "")]), _gap(report, FP0, "F-T1-1b")):
        assert findings.route(sd, plan, [rep], "/sl/sl") == []
        assert f"DISMISSED {FP0}" in capsys.readouterr().err


def test_carried_fp_is_normalized(run, capsys):
    root, sd, plan, report = run
    _round_one(run)
    capsys.readouterr()
    findings.route(sd, plan, [_gap(report, " " + FP0.upper() + " ")], "/sl/sl")
    err = _gap_lines(capsys)
    assert len(err) == 1 and err[0].startswith(f"PLAN GAP {FP0} F-T1-1")


def test_unknown_carried_fp_falls_back(run, capsys):
    root, sd, plan, report = run
    _round_one(run)
    capsys.readouterr()
    findings.route(sd, plan, [_gap(report, "0123456789")], "/sl/sl")
    err = _gap_lines(capsys)
    assert len(err) == 1 and err[0].startswith(f"PLAN GAP {fc.fingerprint('src/a.py', '', GAP)} - src/a.py:3")


@pytest.mark.parametrize("bad", ["abc", 12345, None, FP0 + "0", "zzzzzzzzzz"])
def test_malformed_carried_fp_is_ignored(run, capsys, bad):
    root, sd, plan, report = run
    _round_one(run)
    capsys.readouterr()
    findings.route(sd, plan, [_gap(report, bad)], "/sl/sl")
    err = _gap_lines(capsys)
    assert len(err) == 1 and f"PLAN GAP {fc.fingerprint('src/a.py', '', GAP)} " in err[0] and FP0 not in err[0]


def test_carried_fp_of_another_file_is_ignored(run, capsys):
    root, sd, plan, report = run
    _round_one(run, extra=[f("src/b.py", 4, 1, "q wrong", "y", "")])
    fpb = fc.fingerprint("src/b.py", "", "q wrong")
    findings.dismiss(sd, fpb, "no defect")
    capsys.readouterr()
    lines = findings.route(sd, plan, [report("R2", [f("src/a.py", 7, 1, "new bug", "z", "") | {"fp": fpb}])], "/sl/sl")
    fixers = [ln for ln in lines if ln.startswith("fixer")]
    assert len(fixers) == 1 and fixers[0].startswith("fixer tier=sonnet ") and fixers[0].endswith("task=T1")
    assert f"DISMISSED {fpb}" not in capsys.readouterr().err


def test_ordinary_carried_finding_is_a_repeat(run):
    root, sd, plan, report = run
    _round_one(run)
    lines = findings.route(sd, plan, [report("F-T1-1", [f("src/a.py", 3, 1, "still wrong after the fix", "x", "") | {"fp": FP0}])], "/sl/sl")
    fixers = [ln for ln in lines if ln.startswith("fixer")]
    assert len(fixers) == 1 and fixers[0].startswith("fixer tier=sonnet-high ")
    brief = fixers[0].split(" brief=")[1].split(" ")[0]
    line = next(ln for ln in open(brief, encoding="utf-8").read().splitlines() if "still wrong after the fix" in ln)
    assert "repeat of F-T1-1" in line and line.endswith(f"fp: {FP0}")


def test_fix_brief_carries_the_fp_sentence():
    parts = findings.shared_lines("/abs/sl")
    text = "\n".join(parts)
    assert text.count(S1) == 1
    line = next(ln for ln in parts if ln.startswith("Per finding:"))
    assert line.count(" " + S1 + " Seams (") == 1
    assert line.endswith("(a plan gap the coordinator rules on).")
    assert len(parts) == LEN_BEFORE


def test_docstring_and_tools_row_name_the_carried_fp():
    assert findings.__doc__.count(S2) == 1
    tools = Path(__file__).resolve().parents[2] / "docs" / "tools.md"
    row = next(ln for ln in tools.read_text(encoding="utf-8").splitlines() if ln.startswith("| `findings` | "))
    assert row.count(S3B) == 1 and row.endswith(S3B + " |")
    assert "so a rewritten unquoted finding keeps its id" not in row


def test_unverified_finding_keeps_its_own_fp(run, capsys):
    root, sd, plan, report = run
    _round_one(run, extra=[f("src/b.py", 4, 1, "q wrong", "y", "")])
    fpb = fc.fingerprint("src/b.py", "", "q wrong")
    capsys.readouterr()
    findings.route(sd, plan, [report("FR2", [f("src/a.py", 7, 1, "new bug", "z", "") | {"fp": fpb}])], "/sl/sl")
    assert "UNVERIFIED src/a.py:7" in capsys.readouterr().err
    rows = fc.load(sd)
    assert not [r for r in rows if r.get("fp") == fpb and r.get("file") == "src/a.py"]
    assert [r for r in rows if r.get("state") == "unverified"][-1]["fp"] == fc.fingerprint("src/a.py", "", "new bug")


def test_carried_fp_of_an_unverified_row_of_the_same_file_falls_back(run, capsys):
    root, sd, plan, report = run
    findings.route(sd, plan, [report("FR1", [f("src/a.py", 3, 1, "p wrong", "x", "")])], "/sl/sl")
    assert "UNVERIFIED src/a.py:3" in capsys.readouterr().err
    assert [r["state"] for r in fc.load(sd) if r.get("fp") == FP0] == ["unverified"]
    findings.route(sd, plan, [_gap(report, FP0)], "/sl/sl")
    err = _gap_lines(capsys)
    assert len(err) == 1 and err[0].startswith(f"PLAN GAP {fc.fingerprint('src/a.py', '', GAP)} - src/a.py:3")
    assert FP0 not in err[0]


@pytest.mark.parametrize("flip", [False, True])
def test_two_carried_gaps_with_one_text_keep_both_fps(run, capsys, flip):
    root, sd, plan, report = run
    _round_one(run, extra=[f("src/a.py", 3, 1, "q wrong", "x", "")])
    fp1 = fc.fingerprint("src/a.py", "", "q wrong")
    capsys.readouterr()
    items = [f("src/a.py", 3, 1, GAP, "", "") | {"fp": FP0}, f("src/a.py", 3, 1, GAP, "", "") | {"fp": fp1}]
    findings.route(sd, plan, [report("F-T1-1", items[::-1] if flip else items)], "/sl/sl")
    err = _gap_lines(capsys)
    assert any(ln.startswith(f"PLAN GAP {FP0} F-T1-1 ") for ln in err)
    assert any(ln.startswith(f"PLAN GAP {fp1} F-T1-2 ") for ln in err)


@pytest.mark.parametrize("flip", [False, True])
def test_carried_fp_survives_an_uncarried_duplicate(run, capsys, flip):
    root, sd, plan, report = run
    _round_one(run)
    capsys.readouterr()
    items = [f("src/a.py", 3, 1, GAP, "", ""), f("src/a.py", 3, 1, GAP, "", "") | {"fp": FP0}]
    findings.route(sd, plan, [report("F-T1-1", items[::-1] if flip else items)], "/sl/sl")
    assert any(ln.startswith(f"PLAN GAP {FP0} F-T1-1 ") for ln in _gap_lines(capsys))


def test_ordinary_carried_repeat_after_a_gap_keeps_the_gap_tier(run):
    root, sd, plan, report = run
    _round_one(run, tier=2)
    findings.route(sd, plan, [_gap(report, FP0)], "/sl/sl")
    lines = findings.route(sd, plan, [report("R2", [f("src/a.py", 3, 1, "still wrong", "x", "") | {"fp": FP0}])], "/sl/sl")
    fixers = [ln for ln in lines if ln.startswith("fixer")]
    assert len(fixers) == 1 and fixers[0].startswith("fixer tier=sonnet-high ")
    brief = fixers[0].split(" brief=")[1].split(" ")[0]
    line = next(ln for ln in open(brief, encoding="utf-8").read().splitlines() if "still wrong" in ln)
    assert "repeat of F-T1-1" in line
