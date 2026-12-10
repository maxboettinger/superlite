"""fleet stop archives a done lead's run by the plan it built; kept-open lines name takeover and end (#1471)."""
import json
import os
import time

from test_fleet import fleet, world  # noqa: F401  (world is a fixture)
from test_plan_lead_stop_archive_1418 import lead  # noqa: F401  (lead is a fixture)
import orchestrator  # noqa: E402
import state  # noqa: E402

TASKS = "# Build B\n\n%% taskgraph\n"


def write_b(lead, report=True):
    b = lead.wt / "docs" / "plans" / "b.md"
    b.write_text(TASKS + "b text\n")
    if report:
        rep = b.with_name("b.build-report.md")
        rep.write_text("report")
        t = time.time() + 5
        os.utime(rep, (t, t))
    return b


def test_archives_the_plan_the_lead_built(world, lead, capsys):
    design = lead.wt / "docs" / "design.md"
    design.write_text("# design\n")
    lead.report.unlink()
    lead.record(plan=str(design))
    b = write_b(lead)
    (lead.sd / "stable.json").write_text(json.dumps({"plan": str(b)}))
    fleet.stop(world.sd, ["W1"])
    assert "W1 lead run archived:" in capsys.readouterr().err
    assert not (lead.sd / "orchestrator.json").exists()
    runs = list(lead.runs.iterdir())
    assert len(runs) == 1
    assert "b text" in (runs[0] / "plan.md").read_text()


def test_archives_a_plan_written_since_the_spawn(world, lead, capsys):
    lead.report.unlink()
    (lead.sd / "stable.json").unlink()
    lead.record(plan=None, spawned=int((time.time() - 3600) * 1000))
    # a plan lead has the spawn plan: a design file with no tasks
    design = lead.wt / "docs" / "design.md"
    design.write_text("# design\n")
    lead.record(plan=str(design), spawned=int((time.time() - 3600) * 1000))
    write_b(lead)
    fleet.stop(world.sd, ["W1"])
    assert "W1 lead run archived:" in capsys.readouterr().err
    assert len(list(lead.runs.iterdir())) == 1


def test_spawn_plan_report_still_archives(world, lead, capsys):
    fleet.stop(world.sd, ["W1"])
    assert "W1 lead run archived:" in capsys.readouterr().err


def test_archive_releases_the_dead_leads_session(world, lead, monkeypatch):
    (lead.sd / "session").write_text("lead-sess")
    monkeypatch.setattr(orchestrator, "alive_owner", lambda sd: None)
    assert state.owner(lead.sd) == "lead-sess"
    fleet.stop(world.sd, ["W1"])
    assert len(list(lead.runs.iterdir())) == 1
    assert state.owner(lead.sd) is None


def test_kept_open_lines_name_takeover_and_end(world, lead, monkeypatch, capsys):
    lead.report.unlink()
    fleet.stop(world.sd, ["W1"])
    lsd = lead.sd
    assert (f"lead run {lsd} kept open: no build report of this run yet; to archive it anyway: "
            f"sl orchestrator takeover --plan {lsd}, then sl orchestrator end --plan {lsd}") in capsys.readouterr().err


def test_live_owner_kept_open_line(world, lead, monkeypatch, capsys):
    import fleet_lead as fl
    monkeypatch.setattr(orchestrator, "alive_owner", lambda sd: ("s1", 4242))
    monkeypatch.setattr(fl, "_sleep", lambda s: None, raising=False)
    fleet.stop(world.sd, ["W1"])
    lsd = lead.sd
    assert (f"lead run {lsd} kept open: its session s1 still runs (pid 4242); once that session ended: "
            f"sl orchestrator takeover --plan {lsd}, then sl orchestrator end --plan {lsd}") in capsys.readouterr().err


def test_lead_plan_error_falls_back_to_the_spawn_plan(world, lead, monkeypatch, capsys):
    from superlite.fleet import lead_view

    def boom(w):
        raise RuntimeError("x")
    monkeypatch.setattr(lead_view, "lead_plan", boom)
    fleet.stop(world.sd, ["W1"])
    assert "W1 lead run archived:" in capsys.readouterr().err
