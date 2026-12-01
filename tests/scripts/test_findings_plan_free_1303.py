"""#1303: `findings route` works in a run without a plan: one coordinator brief whose fixer does not commit."""
import json
import subprocess
import sys

import pytest
from test_plan_tools import SCRIPTS, make_plan
from test_findings_route import f, put

sys.path.insert(0, str(SCRIPTS))
import findings  # noqa: E402

NO_TASK = "No `--task` here: this run has no plan, so the project's test command runs these files."
COMMIT = ("Commit: none by you: this run has no plan, so no task commits these files. Do not run commit_task; end your report with "
          "`commit: held for the coordinator` instead of the commit id. The coordinator commits these files.")
BUILD = "Builds: the verdict is `sl run_tests`; copy this sentence into every worker brief."
SIMS = "Simulators: append each UDID to /w/.superlite/simulators.txt; copy this sentence into every worker brief."


@pytest.fixture
def bare(tmp_path, monkeypatch):
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(name, raising=False)
    root = tmp_path / "repo"
    sd = root / ".superlite"
    (sd / "fleet" / "reports").mkdir(parents=True)
    (sd / "fleet.json").write_text("{}", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / "a.py").write_text("x\n", encoding="utf-8")
    (root / "b.py").write_text("x\n", encoding="utf-8")

    def report(label, items):
        for it in items:
            put(root, it["file"], it["line"], it["quote"])
        p = sd / "fleet" / "reports" / f"{label}.json"
        p.write_text(json.dumps({"label": label, "findings": items}), encoding="utf-8")
        return str(p)
    return root, sd, report


def two(report):
    return report("FR1", [f("a.py", 1, 1), f("b.py", 2, 2)])


def brief(sd):
    return (sd / "briefs" / "fix-F-C-1.md").read_text(encoding="utf-8")


def test_plan_free_cases(bare, tmp_path):
    root, sd, report = bare
    assert findings.plan_free(sd) is True
    assert findings.plan_free(tmp_path / "nope.md") is False
    plan = make_plan(root, [{"id": "T1", "owns": "a.py"}])
    assert findings.plan_free(plan) is False
    (sd / "plan.md").write_text(plan.read_text(encoding="utf-8"), encoding="utf-8")
    assert findings.plan_free(sd) is False


def test_route_without_plan_one_coordinator_brief(bare):
    root, sd, report = bare
    lines = findings.route(sd, sd, [two(report)], "/sl/sl")
    b = sd.resolve() / "briefs" / "fix-F-C-1.md"
    assert lines == [f"fixer tier=sonnet-high brief={b} files=a.py,b.py task=coordinator"]
    text = brief(sd)
    assert "\nTask: none · run without a plan\n" in text
    assert NO_TASK in text and COMMIT in text
    assert "/sl/sl commit_task" not in text and "--task" not in text.replace(NO_TASK, "")
    assert "in progress" not in text and findings.CHECKPOINT_RULE not in text


def test_main_route_without_plan_exits_0(bare, capsys):
    root, sd, report = bare
    assert findings.main(["route", "--plan", str(sd), two(report)]) == 0
    assert "files=a.py,b.py task=coordinator" in capsys.readouterr().out


def test_plan_free_also_file(bare):
    root, sd, report = bare
    lines = findings.route(sd, sd, [two(report)], "/sl/sl", also=["./c.py", "c.py"])
    assert lines[0].endswith("files=a.py,b.py,c.py task=coordinator")
    assert "\nExtra files (findings route --also; the fix may edit them too): c.py\n" in brief(sd)


def test_plan_free_also_task_form_exits_2(bare, capsys):
    root, sd, report = bare
    assert findings.main(["route", "--plan", str(sd), "--also", "T1=c.py", two(report)]) == 2
    assert "error: --also T1=c.py: this run has no plan, so no task brief; pass --also FILE" in capsys.readouterr().err
    assert sorted(sd.glob("briefs/fix-*.md")) == []


def test_plan_free_ledger_rows(bare):
    root, sd, report = bare
    findings.route(sd, sd, [two(report)], "/sl/sl")
    rows = [json.loads(ln) for ln in (sd / "findings.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(r["id"], r["state"]) for r in rows] == [("F-C-1", "routed"), ("F-C-2", "routed")]


def test_plan_without_tasks_still_refused(bare, capsys):
    root, sd, report = bare
    (sd / "plan.md").write_text("# Plan\n", encoding="utf-8")
    assert findings.main(["route", "--plan", str(sd / "plan.md"), two(report)]) == 2
    assert "plan has no tasks" in capsys.readouterr().err


def test_missing_plan_path_still_refused(bare, capsys):
    root, sd, report = bare
    assert findings.main(["route", "--plan", str(root / "nope.md"), two(report)]) == 2
    assert "plan not found" in capsys.readouterr().err


def test_plan_free_brief_keeps_note_and_rules(bare):
    root, sd, report = bare
    (sd / "briefs").mkdir()
    (sd / "briefs" / "lead.md").write_text(f"{BUILD}\n{SIMS}\n", encoding="utf-8")
    note = root / "notes.md"
    note.write_text("Rule A\n", encoding="utf-8")
    assert findings.main(["route", "--plan", str(sd), "--note", str(note), two(report)]) == 0
    text = brief(sd)
    assert f"\n{BUILD}\n{SIMS}\n\nFindings:" in text
    assert text.endswith("\n\nRule A\n") and "## Coordinator notes" in text
