"""#1382: findings rounds marks a routed finding whose quote left its file; findings route --task names the owning task."""
import json
import sys

import pytest
from test_plan_tools import SCRIPTS
from test_findings_route import f, run  # noqa: F401  (the fixture)
from test_findings_plan_free_1303 import bare  # noqa: F401  (the fixture)

sys.path.insert(0, str(SCRIPTS))
import findings  # noqa: E402


def row(**kw):
    base = {"round": 1, "id": "F-T1-1", "file": "src/a.py", "line": 3, "problem": "p", "tier": 1, "fp": "abc",
            "state": "routed", "quote": "x = compute(1)"}
    return base | kw


def first(text):
    return text.splitlines()[2]


def test_rounds_marks_gone_quote_fixed(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = compute(2)\n", encoding="utf-8")
    assert first(findings.rounds_text([row()], tmp_path)) == "- F-T1-1 src/a.py:3 - p (tier 1) fp abc: fixed (quote gone)"


def test_rounds_keeps_routed_when_quote_present(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("a\nb\n    x  =  compute(1)\n", encoding="utf-8")
    assert first(findings.rounds_text([row()], tmp_path)).endswith(": routed")


def test_rounds_file_gone(tmp_path):
    assert first(findings.rounds_text([row()], tmp_path)).endswith(": fixed (file gone)")


def test_rounds_without_root_or_quote_unchanged(tmp_path):
    assert first(findings.rounds_text([row()])).endswith(": routed")
    assert first(findings.rounds_text([row(quote="")], tmp_path)).endswith(": routed")
    assert first(findings.rounds_text([row(state="dismissed")], tmp_path)).endswith(": dismissed")


def test_rounds_cli_reads_project_files(run, capsys):
    root, sd, plan, report = run
    findings.route(sd, plan, [report("FR1", [f("src/a.py", 1, 1, quote="old_value = 1")])], "/sl/sl")
    (root / "src" / "a.py").write_text("new_value = 2\n", encoding="utf-8")
    assert findings.main(["rounds", "--plan", str(plan)]) == 0
    assert "fixed (quote gone)" in capsys.readouterr().out


def test_task_override_routes_unowned_file(run):
    root, sd, plan, report = run
    lines = findings.route(sd, plan, [report("FR1", [f("scripts/x.py", 2, 1)])], "/sl/sl", task=["T1"])
    b = sd.resolve() / "briefs"
    assert lines == [f"fixer tier=sonnet brief={b / 'fix-F-T1-1.md'} files=scripts/x.py task=T1"]
    text = (b / "fix-F-T1-1.md").read_text(encoding="utf-8")
    assert f"/sl/sl commit_task T1 --claim scripts/x.py --ruling \"{findings.TASK_RULING}\"" in text


def test_task_override_beats_owner(run):
    root, sd, plan, report = run
    lines = findings.route(sd, plan, [report("FR1", [f("src/d.py", 1, 1)])], "/sl/sl", task=["T2"])
    assert lines[0].endswith("files=src/d.py task=T2")
    assert "/sl/sl commit_task T2 --claim src/d.py" in (sd / "briefs" / "fix-F-T2-1.md").read_text(encoding="utf-8")


def test_task_file_override_wins_and_others_route_as_before(run):
    root, sd, plan, report = run
    r = report("FR1", [f("scripts/x.py", 2, 1), f("src/b.py", 3, 1)])
    lines = findings.route(sd, plan, [r], "/sl/sl", task=["T3", "T1=scripts/x.py"])
    assert [ln.split()[-1] for ln in lines] == ["task=T1", "task=T3"]
    lines = findings.route(sd, plan, [report("FR2", [f("scripts/y.py", 2, 1), f("src/b.py", 4, 1)])], "/sl/sl", task=["T1=scripts/y.py"])
    assert [ln.split()[-1] for ln in lines] == ["task=T1", "task=T2"]


@pytest.mark.parametrize("vals,msg", [
    (["T9"], "--task T9: no such task in the plan (T1, T2, T3)"),
    (["x.py"], "--task x.py: write Tn or Tn=FILE"),
    (["T1=src/zz.py"], "--task T1=src/zz.py: no finding of this call is in src/zz.py"),
    (["T1", "T2"], "--task T2: every finding already goes to T1"),
    (["T1=src/a.py", "T2=src/a.py"], "--task T2=src/a.py: src/a.py already goes to T1"),
])
def test_task_errors_exit_2_before_any_brief(run, capsys, vals, msg):
    root, sd, plan, report = run
    r = report("FR1", [f("src/a.py", 1, 1)])
    argv = ["route", "--plan", str(plan)]
    for v in vals:
        argv += ["--task", v]
    assert findings.main([*argv, r]) == 2
    assert capsys.readouterr().err.strip() == f"error: {msg}"
    assert not list(sd.glob("briefs/fix-*.md"))


def test_task_in_progress_exit_2(run, capsys):
    root, sd, plan, report = run
    (sd / "fleet.json").write_text(json.dumps({"workers": {"W1": {"state": "busy", "role": "implementer", "task": "T1"}}}))
    r = report("FR1", [f("src/a.py", 1, 1)])
    assert findings.main(["route", "--plan", str(plan), "--task", "T1", r]) == 2
    assert capsys.readouterr().err.strip() == "error: --task T1: T1 is in progress; route after its commit"
    assert not list(sd.glob("briefs/fix-*.md"))


def test_task_without_plan_exit_2(bare, capsys):
    root, sd, report = bare
    r = report("FR1", [f("a.py", 1, 1)])
    assert findings.main(["route", "--plan", str(sd), "--task", "T1", r]) == 2
    assert capsys.readouterr().err.strip() == "error: --task T1: this run has no plan, so no task brief"
