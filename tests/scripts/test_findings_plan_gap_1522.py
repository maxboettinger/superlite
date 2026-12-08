"""#1522: findings route holds a fixer's missing-seam finding as a plan gap: no brief, no tier raise."""
import sys

from test_findings_route import f, run  # noqa: F401  (the route fixture)
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import findings  # noqa: E402
import finding_check as fc  # noqa: E402

QX, QY = "x = 1 # the start value", "y = 2 # the step size"  # finding_check refuses quotes under MIN_QUOTE
GAP = "missing seam: parse() has no public entry; evidence: probe p3 raised KeyError"


def _round_one(run, extra=()):
    root, sd, plan, report = run
    lines = findings.route(sd, plan, [report("FR1", [f("src/a.py", 3, 1, "p", "x", QX), *extra])], "/sl/sl")
    assert len(lines) == 1 and "fix-F-T1-1.md" in lines[0]
    return fc.fingerprint("src/a.py", QX)


def _gap_report(report, extra=()):
    return report("F-T1-1", [f("src/a.py", 3, 1, GAP, "", QX), *extra])


def test_missing_seam_finding_gets_no_brief(run, capsys):
    root, sd, plan, report = run
    fp = _round_one(run)
    capsys.readouterr()
    lines = findings.route(sd, plan, [_gap_report(report)], "/sl/sl")
    assert not any(ln.startswith("fixer") for ln in lines)
    err = [ln for ln in capsys.readouterr().err.splitlines() if ln.startswith("PLAN GAP")]
    assert len(err) == 1
    assert err[0].startswith(f"PLAN GAP {fp} F-T1-1 src/a.py:") and err[0].endswith("from F-T1-1")
    row = [r for r in fc.load(sd) if r.get("fp") == fp][-1]
    assert (row["state"], int(row["tier"]), row["id"]) == ("plan-gap", 1, "F-T1-1")


def test_mixed_report_routes_only_the_ordinary_finding(run):
    root, sd, plan, report = run
    _round_one(run, [f("src/a.py", 5, 1, "q", "y", QY)])
    lines = findings.route(sd, plan, [_gap_report(report, [f("src/a.py", 5, 1, "still wrong", "y", QY)])], "/sl/sl")
    fixers = [ln for ln in lines if ln.startswith("fixer")]
    assert len(fixers) == 1 and fixers[0].startswith("fixer tier=sonnet-high ")
    brief = fixers[0].split(" brief=")[1].split(" ")[0]
    text = open(brief, encoding="utf-8").read()
    assert QY in text and QX not in text and GAP not in text


def test_repeat_of_a_plan_gap_keeps_its_tier(run):
    root, sd, plan, report = run
    _round_one(run)
    findings.route(sd, plan, [_gap_report(report)], "/sl/sl")
    lines = findings.route(sd, plan, [report("FR2", [f("src/a.py", 3, 1, "still off", "fix it", QX)])], "/sl/sl")
    assert len(lines) == 1 and lines[0].startswith("fixer tier=sonnet ")
    brief = lines[0].split(" brief=")[1].split(" ")[0]
    line = next(ln for ln in open(brief, encoding="utf-8").read().splitlines() if "still off" in ln)
    assert "repeat of F-T1-1" in line


def test_dismissed_wins_over_a_plan_gap(run, capsys):
    root, sd, plan, report = run
    fp = _round_one(run)
    findings.dismiss(sd, fp, "no defect")
    capsys.readouterr()
    assert findings.route(sd, plan, [_gap_report(report)], "/sl/sl") == []
    err = capsys.readouterr().err
    assert f"DISMISSED {fp}" in err and "PLAN GAP" not in err


def test_none_routed_names_the_plan_gap(run, capsys):
    root, sd, plan, report = run
    _round_one(run)
    capsys.readouterr()
    assert findings.main(["route", "--plan", str(sd), _gap_report(report)]) == 0
    assert capsys.readouterr().out.strip() == "findings: none routed (0 unverified, 0 dismissed, 1 plan gap)"


def test_dismiss_closes_a_plan_gap(run):
    root, sd, plan, report = run
    fp = _round_one(run)
    findings.route(sd, plan, [_gap_report(report)], "/sl/sl")
    assert findings.dismiss(sd, fp, "deferred: missing seam parse()") == (0, f"dismissed {fp}")


def test_gap_report_cannot_raise_the_tier(run):
    root, sd, plan, report = run
    fp = _round_one(run)
    findings.route(sd, plan, [report("F-T1-1", [f("src/a.py", 3, 3, GAP, "", QX)])], "/sl/sl")
    assert int([r for r in fc.load(sd) if r.get("fp") == fp][-1]["tier"]) == 1
    lines = findings.route(sd, plan, [report("FR2", [f("src/a.py", 3, 1, "still off", "fix it", QX)])], "/sl/sl")
    assert len(lines) == 1 and lines[0].startswith("fixer tier=sonnet ")


def test_gap_merged_behind_an_ordinary_finding_is_still_held(run, capsys):
    root, sd, plan, report = run
    _round_one(run)
    capsys.readouterr()
    both = report("F-T1-1", [f("src/a.py", 3, 1, "also slow", "cache it", QX), f("src/a.py", 3, 1, GAP, "", QX)])
    assert findings.route(sd, plan, [both], "/sl/sl") == []
    err = capsys.readouterr().err
    assert "PLAN GAP" in err and "also slow" in err


def test_task_file_holding_only_a_gap_is_not_refused(run):
    root, sd, plan, report = run
    _round_one(run)
    mixed = _gap_report(report, [f("src/b.py", 5, 1, "other", "y", QY)])
    lines = findings.route(sd, plan, [mixed], "/sl/sl", task=["T1=src/a.py"])
    assert len(lines) == 1 and lines[0].endswith("task=T2")
