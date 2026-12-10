"""#1567: plan lint honours rulings in .superlite/progress.md and `Ruling: accept predicted N min` for MISSED TARGET."""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_0_3_1_scripts import make_plan  # noqa: E402
from helpers import SCRIPTS  # noqa: E402
from helpers.chain_scripts import run  # noqa: E402

sys.path.insert(0, str(SCRIPTS))
import plan_tools  # noqa: E402

LINT = ("--stated", "--max-task-min", "10")


def _git_init(tmp_path):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, env=env, capture_output=True)


def _chain_plan(tmp_path):
    _git_init(tmp_path)
    return make_plan(tmp_path, {f"T{i}": None for i in range(1, 11)}, [("T1", "T2"), ("T2", "T3"), ("T3", "T4")])


def _progress(tmp_path, text):
    p = tmp_path / ".superlite" / "progress.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text + "\n", encoding="utf-8")


def _lint(plan, *extra):
    return run("plan_tools", "lint", "--plan", plan, *LINT, *extra)


def _cid(out):
    return re.search(r"CHAIN \[(chain-[0-9a-f]{4})\]", out).group(1)


def _target_plan(tmp_path):
    _git_init(tmp_path)
    plan = make_plan(tmp_path, {"T1": None, "T2": None}, [("T1", "T2")])
    plan.write_text(plan.read_text(encoding="utf-8").replace("**Goal:** test.", "**Goal:** test.\n**Target-min:** 1", 1), encoding="utf-8")
    return plan


def _total(plan):
    return float(re.search(r"MISSED TARGET: predicted (\d+\.\d) min", _lint(plan).stdout).group(1))


def test_chain_ruling_in_progress_md_is_accepted(tmp_path):
    plan = _chain_plan(tmp_path)
    cid = _cid(_lint(plan).stdout)
    _progress(tmp_path, f"- Ruling: sequential [{cid}] - one shared parser")
    r = _lint(plan)
    assert "CHAIN" not in r.stdout
    assert f"NOTE: accepted Ruling: sequential [{cid}] chain T1 -> T2 -> T3 -> T4 20.0 min vs baseline 7.1 min (costs 12.9 min): one shared parser" in r.stdout


def test_chain_ruling_in_progress_md_with_wrong_id_is_ignored(tmp_path):
    plan = _chain_plan(tmp_path)
    cid = _cid(_lint(plan).stdout)
    _progress(tmp_path, "- Ruling: sequential [chain-0000] - x")
    r = _lint(plan)
    assert f"CHAIN [{cid}]" in r.stdout and "without this id was ignored" in r.stdout


def test_chain_issue_names_progress_md(tmp_path):
    plan = _chain_plan(tmp_path)
    line = next(ln for ln in _lint(plan).stdout.splitlines() if "CHAIN [" in ln)
    cid = _cid(line)
    assert line.rstrip().endswith(f"add Ruling: sequential [{cid}] - <why> to the plan or .superlite/progress.md")


def test_target_ruling_in_plan_is_accepted(tmp_path):
    plan = _target_plan(tmp_path)
    t = _total(plan)
    x = math.ceil(t)
    plan.write_text(plan.read_text(encoding="utf-8") + f"\nRuling: accept predicted {x} min - forced order - a few minutes\n", encoding="utf-8")
    r = _lint(plan)
    assert not any(ln.startswith("MISSED TARGET") for ln in r.stdout.splitlines())
    assert f"NOTE: accepted Ruling: accept predicted {x:g} min: predicted {t:.1f} min vs target 1.0 min: forced order - a few minutes" in r.stdout.splitlines()


def test_target_ruling_in_progress_md_with_tilde_is_accepted(tmp_path):
    plan = _target_plan(tmp_path)
    t = _total(plan)
    x = math.ceil(t)
    _progress(tmp_path, f"- Ruling: accept predicted ~{x} min - forced order")
    r = _lint(plan)
    assert not any(ln.startswith("MISSED TARGET") for ln in r.stdout.splitlines())
    assert f"NOTE: accepted Ruling: accept predicted {x:g} min: predicted {t:.1f} min vs target 1.0 min: forced order" in r.stdout.splitlines()


def test_target_ruling_below_prediction_is_ignored(tmp_path):
    plan = _target_plan(tmp_path)
    t = _total(plan)
    x = math.floor(t) - 1
    _progress(tmp_path, f"- Ruling: accept predicted {x} min - too low")
    line = next(ln for ln in _lint(plan).stdout.splitlines() if ln.startswith("MISSED TARGET"))
    assert line.endswith(f" (a Ruling: accept predicted {x:g} min was ignored: the prediction is above it)")


def test_accepted_target_leaves_plan_issues(tmp_path):
    plan = _target_plan(tmp_path)
    x = math.ceil(_total(plan))
    _progress(tmp_path, f"- Ruling: accept predicted {x} min - forced order")
    cp = run("plan_tools", "lint", "--stable", "--plan", plan, *LINT)
    data = json.loads((tmp_path / ".superlite" / "stable.json").read_text(encoding="utf-8"))
    assert not any(i.startswith("MISSED TARGET") for i in data["plan_issues"]), cp.stdout + cp.stderr
    accepted = json.loads((tmp_path / ".superlite" / "chain-rulings.json").read_text(encoding="utf-8"))
    assert not any("accept predicted" in a for a in accepted)


def _missed(plan):
    return any(ln.startswith("MISSED TARGET") for ln in _lint(plan).stdout.splitlines())


def test_ruling_in_prose_or_fence_does_not_count(tmp_path):
    plan = _target_plan(tmp_path)
    plan.write_text(plan.read_text(encoding="utf-8") + "\nExample: Ruling: accept predicted 999 min - x\n\n```\nRuling: accept predicted 999 min - x\n```\n", encoding="utf-8")
    assert _missed(plan)
    cplan = _chain_plan(tmp_path / "c")
    cid = _cid(_lint(cplan).stdout)
    cplan.write_text(cplan.read_text(encoding="utf-8") + f"\n```\nRuling: sequential [{cid}] - x\n```\n", encoding="utf-8")
    assert f"CHAIN [{cid}]" in _lint(cplan).stdout


def test_superseded_target_ruling_does_not_count(tmp_path):
    plan = _target_plan(tmp_path)
    _progress(tmp_path, "- Ruling: accept predicted 999 min - x (superseded)")
    assert _missed(plan)


def test_target_ruling_needs_a_reason(tmp_path):
    plan = _target_plan(tmp_path)
    _progress(tmp_path, "- Ruling: accept predicted 999 min")
    assert _missed(plan)


def test_bold_ruling_counts(tmp_path):
    plan = _target_plan(tmp_path)
    x = math.ceil(_total(plan))
    _progress(tmp_path, f"**Ruling:** accept predicted {x} min - forced")
    assert not _missed(plan)


def test_active_rulings_order():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        _git_init(root)
        (root / ".superlite").mkdir()
        (root / ".superlite" / "progress.md").write_text("- Ruling: accept predicted 30 min - forced\n", encoding="utf-8")
        plan = root / "plan.md"
        plan.write_text("Ruling: sequential [chain-ab12] - one parser\n", encoding="utf-8")
        assert plan_tools.active_rulings(plan_tools.Plan.load(str(plan))) == ["sequential [chain-ab12] - one parser", "accept predicted 30 min - forced"]


def test_lockfile_quiet_when_wave0_off_soft_edge(tmp_path):
    from helpers import make_plan as mk
    sig = "f(x: int) -> int"
    tasks = [{"id": "T1", "owns": "package.json, bun.lock", "produces": sig}, {"id": "T2", "owns": "src/a.ts", "consumes": f"{sig} (T1)"}]
    plan = mk(tmp_path, tasks, [("T1", "T2")], header="**Wave0:** none")
    p = plan_tools.Plan.load(str(plan))
    assert plan_tools.lockfile_warnings(p, plan_tools.parse_taskgraph(p)) == []
