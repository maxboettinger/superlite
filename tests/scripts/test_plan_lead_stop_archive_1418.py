"""fleet stop archives a finished plan lead's run; the plan brief names the end step (#1418)."""
import json
import os
import time
from datetime import datetime
from pathlib import Path

import pytest
from test_fleet import fleet, world  # noqa: F401  (world is a fixture)
from test_orchestrator_end_archive_843 import make_run
import fleet_lead as fl  # noqa: E402
import orchestrator  # noqa: E402


@pytest.fixture
def lead(world, tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    main, wt, sd, plan = make_run(tmp_path, brief="# Lead brief: plan p.md\n")
    (sd / "stable.json").write_text(json.dumps({"plan": str(plan)}))
    (sd / "orchestrator.json").write_text(json.dumps({"mode": "ai", "time": datetime.now().isoformat(timespec="seconds")}))

    def record(**kw):
        w = {"state": "ready", "role": "lead", "pane_id": "w9:p1", "name": "lead-1", "lead_sd": str(sd),
             "worktree": str(wt), "plan": str(plan), **kw}
        w = {k: v for k, v in w.items() if v is not None}
        (world.sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {"W1": w}}))

    record()
    return type("L", (), {"main": main, "wt": wt, "sd": sd, "plan": plan, "record": staticmethod(record),
                          "runs": main / ".superlite" / "runs",
                          "report": plan.with_name("p.build-report.md")})


def stopped(world):
    return json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]["state"] == "stopped"


def test_stop_archives_finished_plan_lead_run(world, lead, capsys):
    assert fleet.stop(world.sd, ["W1"]) == ["W1"]
    runs = list(lead.runs.iterdir())
    assert len(runs) == 1 and (runs[0] / "run.json").is_file() and (runs[0] / "plan.md").is_file()
    assert not (lead.sd / "stable.json").exists() and not (lead.sd / "progress.md").exists()
    assert "W1 lead run archived: orchestrator: run ended;" in capsys.readouterr().err


def test_stop_keeps_open_run_and_says_so(world, lead, capsys):
    lead.report.unlink()
    fleet.stop(world.sd, ["W1"])
    assert not lead.runs.exists() and (lead.sd / "stable.json").is_file()
    assert "kept open: no build report of this run yet; to archive it anyway: sl orchestrator takeover --plan" in capsys.readouterr().err


def test_stop_ignores_backlog_lead(world, lead, capsys):
    lead.record(plan=None)
    fleet.stop(world.sd, ["W1"])
    assert not lead.runs.exists() and (lead.sd / "stable.json").is_file()
    assert "lead run" not in capsys.readouterr().err


def test_stop_ignores_batch_lead_with_plan(world, lead, capsys):
    (lead.sd / "briefs").mkdir(exist_ok=True)
    (lead.sd / "briefs" / "lead.md").write_text("# Lead brief: B441 (lead-run-archive)\n")
    fleet.stop(world.sd, ["W1"])
    assert not lead.runs.exists() and (lead.sd / "stable.json").is_file()
    assert "lead run" not in capsys.readouterr().err


def test_stop_after_lead_ended_prints_nothing(world, lead, capsys):
    for p in list(lead.sd.iterdir()):
        if p.name != "briefs":
            p.unlink()
    for p in (lead.sd / "briefs").iterdir():
        if p.name != "lead.md":
            p.unlink()
    fleet.stop(world.sd, ["W1"])
    assert not lead.runs.exists()
    assert "lead run" not in capsys.readouterr().err


def test_archive_error_never_fails_stop(world, lead, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(orchestrator, "end", boom)
    assert fleet.stop(world.sd, ["W1"]) == ["W1"]
    assert stopped(world)


def test_old_build_report_is_not_finished(world, lead, capsys):
    t = time.time() - 86400
    os.utime(lead.report, (t, t))
    fleet.stop(world.sd, ["W1"])
    assert not lead.runs.exists()
    assert "kept open" in capsys.readouterr().err


def test_plan_brief_names_orchestrator_end_step():
    t = fl.plan_brief(Path("/x/docs/plans/p.md"), Path("/x"), "/x/sl")
    for s in ("`/x/sl orchestrator end --plan .superlite`", "before Status: DONE", ".superlite/runs/",
              "`sl fleet stop` archives", "`/x/sl orchestrator set ai --plan .superlite`"):
        assert s in t
    assert t.index("`/x/sl orchestrator set ai --plan .superlite`", t.index("orchestrator end")) > t.index("orchestrator end")


def test_live_owner_keeps_run_open(world, lead, monkeypatch, capsys):
    monkeypatch.setattr(orchestrator, "alive_owner", lambda sd: ("s1", 4242))
    monkeypatch.setattr(fl, "_sleep", lambda s: None, raising=False)
    assert fleet.stop(world.sd, ["W1"]) == ["W1"]
    assert not lead.runs.exists() and (lead.sd / "stable.json").is_file()
    assert "kept open: its session s1 still runs (pid 4242)" in capsys.readouterr().err


def test_owner_gone_after_wait_archives(world, lead, monkeypatch, capsys):
    owners, waits = [("s1", 4242)], []
    monkeypatch.setattr(orchestrator, "alive_owner", lambda sd: owners.pop() if owners else None)
    monkeypatch.setattr(fl, "_sleep", waits.append, raising=False)
    fleet.stop(world.sd, ["W1"])
    assert waits == [0.25]  # it waited for the owner, then archived
    assert len(list(lead.runs.iterdir())) == 1
    assert "W1 lead run archived:" in capsys.readouterr().err
