"""#1179: a task tree keeps at base a file a running sibling is shown to edit: its fleet report files and files its plan text names."""
from __future__ import annotations

import json
import sys

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2] / "skills/subagent-driven-development/scripts"))

import next_tasks as nt  # noqa: E402
import run_tests as rt  # noqa: E402
from test_plan_tools import make_plan, run  # noqa: E402
from test_run_tests_fast_tree_siblings import swift  # noqa: E402
from test_run_tests_plan_fallback import RUN_TESTS, git  # noqa: E402

REPORT = {"label": "T3", "files": ["tests/test_api.py"]}


def setup(tmp_path, t2_text="", t3_text="", report=True, t3_owns="src/api.py", t2_owns="src/b.py"):
    for f in ("src/api.py", "src/b.py"):
        p = tmp_path / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("base", encoding="utf-8")
    (tmp_path / ".gitignore").write_text(".superlite/\n", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    plan = make_plan(tmp_path / "docs", [{"id": "T2", "owns": t2_owns}, {"id": "T3", "owns": t3_owns}], name="p.md")
    text = plan.read_text(encoding="utf-8")
    text = text.replace(f"**Owns:** {t2_owns}\n", f"**Owns:** {t2_owns}\n{t2_text}\n").replace(f"**Owns:** {t3_owns}\n", f"**Owns:** {t3_owns}\n{t3_text}\n")
    plan.write_text(text, encoding="utf-8")
    reports = tmp_path / ".superlite/fleet/reports"
    reports.mkdir(parents=True)
    if report:
        (reports / "r1.json").write_text(json.dumps(REPORT), encoding="utf-8")
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "init")
    return plan


def change(tmp_path, *files):
    for f in files:
        p = tmp_path / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("new", encoding="utf-8")


def overlay(tmp_path, plan, monkeypatch, reports=True):
    monkeypatch.chdir(tmp_path)
    info = nt.parse_plan(str(plan))
    ledger = tmp_path / ".superlite" / "l.md"
    if reports:
        rt.add_report_owns(info, rt.ct.committed_tasks(str(ledger)), rt.Path(".superlite"))
    return rt.fast_overlay(".", "T2", info, str(ledger))


def test_report_files_count_as_owns(tmp_path, monkeypatch):
    plan = setup(tmp_path)
    monkeypatch.chdir(tmp_path)
    info = nt.parse_plan(str(plan))
    rt.add_report_owns(info, set(), rt.Path(".superlite"))
    assert info["T3"]["owns"][-1] == "tests/test_api.py"
    assert "tests/test_api.py" not in info["T2"]["owns"]


def test_committed_task_report_adds_nothing(tmp_path, monkeypatch):
    plan = setup(tmp_path)
    monkeypatch.chdir(tmp_path)
    info = nt.parse_plan(str(plan))
    before = list(info["T3"]["owns"])
    rt.add_report_owns(info, {"T3"}, rt.Path(".superlite"))
    assert info["T3"]["owns"] == before


def test_fast_overlay_holds_reported_file_of_unfinished_sibling(tmp_path, monkeypatch):
    plan = setup(tmp_path)
    change(tmp_path, "src/api.py", "tests/test_api.py", "src/b.py")
    assert overlay(tmp_path, plan, monkeypatch) == (["src/b.py"], {"src/api.py": ["T3"], "tests/test_api.py": ["T3"]})


def test_fast_overlay_holds_file_named_by_started_sibling(tmp_path, monkeypatch):
    plan = setup(tmp_path, t3_text="Edit tests/test_api.py too.", report=False)
    change(tmp_path, "src/api.py", "tests/test_api.py")
    got = overlay(tmp_path, plan, monkeypatch)
    assert got == ([], {"src/api.py": ["T3"], "tests/test_api.py": ["T3"]}), got


def test_named_file_of_unstarted_sibling_is_overlaid(tmp_path, monkeypatch):
    plan = setup(tmp_path, t3_text="Edit tests/test_api.py too.", report=False)
    change(tmp_path, "tests/test_api.py")
    assert overlay(tmp_path, plan, monkeypatch) == (["tests/test_api.py"], {})


def test_named_file_the_task_names_too_is_overlaid(tmp_path, monkeypatch):
    plan = setup(tmp_path, t2_text="Touch tests/test_api.py.", t3_text="Edit tests/test_api.py too.", report=False)
    change(tmp_path, "src/api.py", "tests/test_api.py")
    got = overlay(tmp_path, plan, monkeypatch)
    assert got == (["tests/test_api.py"], {"src/api.py": ["T3"]}), got


def test_shared_reported_file_pulls_sibling_whole(tmp_path, monkeypatch, capsys):
    plan = setup(tmp_path, t2_owns="src/b.py, tests/test_api.py")
    change(tmp_path, "src/api.py", "tests/test_api.py")
    got = overlay(tmp_path, plan, monkeypatch)
    assert got == (["src/api.py", "tests/test_api.py"], {}), got
    assert "T2's tree takes T3 whole: it shares tests/test_api.py" in capsys.readouterr().err


def test_fast_run_names_reported_and_named_files(tmp_path):
    plan = setup(tmp_path)
    swift(tmp_path)
    change(tmp_path, "src/api.py", "tests/test_api.py")
    cp = run(RUN_TESTS, "--fast", "src/b.py", "--task", "T2", "--plan", plan, cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert "; kept at base: 2 files of unfinished T3" in cp.err
    assert not (tmp_path / ".superlite/trees/T2/tests/test_api.py").exists()
    assert (tmp_path / ".superlite/trees/T2/src/api.py").read_text(encoding="utf-8") == "base"
