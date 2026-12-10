"""commit_task: run-folder --plan (#456), review lines with --dispatch (#455)."""
import json
import sys
from pathlib import Path

import pytest

from helpers import SCRIPTS
from helpers.run_scripts import git, make_repo, write

sys.path.insert(0, str(SCRIPTS))
import commit_task  # noqa: E402
from superlite.workflow import hints as workflow_hints  # noqa: E402 | the hint functions moved there (W2.0); callers read them there

PLAN = """# P

## 9. Implementation plan

### T1 · one · Complexity 2 · Est. context 10k · Est. time 1 min

**Owns:** `src/a.py`

### T4 · four · Complexity 2 · Est. context 10k · Est. time 1 min

**Owns:** `src/a.py`
"""
SHARED = "tests/registry/test_x.py"


@pytest.fixture
def run(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    write(repo, "docs/plans/p.md", PLAN)
    write(repo, SHARED, "def test_x():\n    assert 1\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "plan")
    monkeypatch.chdir(repo)
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "0")
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setattr(commit_task, "spawn_background", lambda cmd: None)
    sd = repo / ".superlite"
    sd.mkdir(exist_ok=True)
    return repo, sd, str(repo / "docs/plans/p.md")


def checkpoint_files(sd):
    return json.loads((sd / "checkpoints.json").read_text(encoding="utf-8"))["entries"][-1]["files"]


def test_folder_plan_resolves_and_passes_plan_to_probe_run(run, monkeypatch, tmp_path):
    repo, sd, plan = run
    (sd / "stable.json").write_text(json.dumps({"plan": plan}), encoding="utf-8")
    probe = tmp_path / "probe_run.py"
    probe.write_text("")
    monkeypatch.setenv("SUPERLITE_PROBE_RUN", str(probe))
    seen = []
    monkeypatch.setattr(commit_task, "spawn_background", lambda cmd: seen.append(cmd))
    write(repo, "src/a.py", "X = 1\n")
    assert commit_task.main(["T1", "--plan", str(sd)]) == 0
    cmd = next(c for c in seen if "--commit" in c)
    assert cmd[-2:] == ["--plan", plan]


def test_folder_plan_without_plan_file_exits_2(run, capsys):
    repo, sd, plan = run
    write(repo, "src/a.py", "X = 1\n")
    assert commit_task.main(["T1", "--plan", str(sd)]) == 2
    assert "is a run folder with no plan file (stable.json, pool.json or plan.md name none); pass the plan file" in capsys.readouterr().err
    assert not (sd / "checkpoints.json").exists()


def hints(monkeypatch, value):
    from superlite.workflow import hints as fleet_io
    monkeypatch.setattr(fleet_io, "review_hints", value if callable(value) else lambda sd, plan: value)
    monkeypatch.setattr(workflow_hints, "review_hints", value if callable(value) else lambda sd, plan: value)


def test_dispatch_prints_review_line_for_committed_task(run, monkeypatch, capsys):
    import dispatch
    repo, sd, plan = run
    (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {}}), encoding="utf-8")
    hints(monkeypatch, [("T1", ["seam T1-T2"]), ("T3", ["Complexity 6"])])
    monkeypatch.setattr(dispatch, "run", lambda *a, **k: ())
    monkeypatch.setattr(dispatch, "render", lambda *a, **k: None)
    write(repo, "src/a.py", "X = 1\n")
    assert commit_task.main(["T1", "--plan", plan, "--dispatch"]) == 0
    out = capsys.readouterr().out
    lines = [ln for ln in out.splitlines() if ln.startswith("review:")]
    assert lines == [f"review: T1 (seam T1-T2); run {commit_task.nt.SCRIPTS / 'sl'} fleet spawn --for-review T1 --plan {plan}"]


def test_no_review_line_without_dispatch_or_fleet_off(run, monkeypatch, capsys):
    import dispatch
    repo, sd, plan = run
    monkeypatch.setattr(dispatch, "run", lambda *a, **k: ())
    monkeypatch.setattr(dispatch, "render", lambda *a, **k: None)
    hints(monkeypatch, [("T1", ["seam T1-T2"])])
    (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {}}), encoding="utf-8")
    write(repo, "src/a.py", "X = 1\n")
    assert commit_task.main(["T1", "--plan", plan]) == 0
    assert "review:" not in capsys.readouterr().out
    (sd / "fleet.json").write_text(json.dumps({"on": False, "workers": {}}), encoding="utf-8")
    write(repo, "src/a.py", "X = 2\n")
    assert commit_task.main(["T1", "--plan", plan, "--dispatch"]) == 0
    assert "review:" not in capsys.readouterr().out
    (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {}}), encoding="utf-8")

    def boom(sd, plan):
        raise OSError("x")
    hints(monkeypatch, boom)
    write(repo, "src/a.py", "X = 3\n")
    assert commit_task.main(["T1", "--plan", plan, "--dispatch"]) == 0
    cap = capsys.readouterr()
    assert "review:" not in cap.out and "warning: no review hints (x)" in cap.err


def test_commit_without_plan_uses_stable_plan(run, monkeypatch):
    repo, sd, plan = run
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(sd))
    (sd / "stable.json").write_text(json.dumps({"plan": "docs/plans/p.md"}), encoding="utf-8")
    assert not (sd / "plan.md").exists()
    write(repo, "src/a.py", "X = 1\n")
    assert commit_task.main(["T1"]) == 0
    assert checkpoint_files(sd) == ["src/a.py"]
