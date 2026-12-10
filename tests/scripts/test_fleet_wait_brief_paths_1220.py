"""#1220: the lead spawn hint names a background unlimited wait; a TIMEOUT that still waits on a lead prints the lead's progress line."""
import json
from helpers.fleet import fleet_io_world as world  # noqa: F401  (fixture)
from test_fleet_plan_lead_906 import env  # noqa: F401  (fixture)
import fleet_io as io  # noqa: E402
import fleet_lead as fl  # noqa: E402
import status  # noqa: E402
from superlite.fleet import lead_view  # noqa: E402

PROG = "lead {} X: plan: none yet; workers busy 0; question: none"


def _setup(world, lead=True):
    wt = world.proj.parent / "wt"
    (wt / ".superlite").mkdir(parents=True)
    fj = world.sd / "fleet.json"
    data = json.loads(fj.read_text())
    for wid in ("W1", "W2"):
        data["workers"][wid].update(state="busy", task="T3" if wid == "W1" else "T4")
    if lead:
        data["workers"]["W1"].update(role="lead", lead_sd=str(wt / ".superlite"), worktree=str(wt), task=None)
    fj.write_text(json.dumps(data))
    return wt


def test_lead_hint_names_a_background_unlimited_wait(env, capsys):  # noqa: F811
    assert fl.start_plan_lead(env.sd, str(env.plan)) == (0, "W2")
    assert ("wait: sl fleet wait W2 --timeout 0 as a background command (no time limit; returns at DONE, NEEDS_DECISION or BLOCKED); "
            "answer: sl fleet send W2 --text T") in capsys.readouterr().out


def test_timeout_prints_each_pending_leads_progress(world, capsys, monkeypatch):  # noqa: F811
    _setup(world)
    monkeypatch.setattr(lead_view, "lead_progress", lambda wid, w, full=False: PROG.format(wid) if w.get("role") == "lead" else None)
    io.wait(world.sd, None, 5000)
    assert capsys.readouterr().out.splitlines()[-2:] == ["TIMEOUT W1 W2", PROG.format("W1")]


def test_timeout_uses_the_real_lead_progress(world, capsys):  # noqa: F811
    wt = _setup(world)
    io.wait(world.sd, ["W1"], 5000)
    assert capsys.readouterr().out.splitlines()[-1] == f"lead W1 {wt}: plan: none yet; workers busy 0; question: none"


def test_timeout_without_a_lead_is_unchanged(world, capsys):  # noqa: F811
    _setup(world, lead=False)
    io.wait(world.sd, ["W2"], 5000)
    assert capsys.readouterr().out.splitlines()[-1] == "TIMEOUT W2"


def test_progress_error_drops_only_that_line(world, capsys, monkeypatch):  # noqa: F811
    _setup(world)
    def boom(wid, w, full=False): raise OSError("gone")
    monkeypatch.setattr(lead_view, "lead_progress", boom)
    assert io.wait(world.sd, ["W1"], 5000) == []
    assert capsys.readouterr().out.splitlines()[-1] == "TIMEOUT W1"


def test_busy_line_has_no_progress(world, capsys, monkeypatch):  # noqa: F811
    _setup(world)
    monkeypatch.setattr(lead_view, "lead_progress", lambda wid, w, full=False: PROG.format(wid))
    world.fh.states = [{"sl-proj-w1": "working", "sl-proj-w2": "done"}]
    (world.sd / "metrics.jsonl").write_text(json.dumps({"ev": "stop", "t": 3_000_000, "agent_id": "W2", "type": "x", "transcript": "", "last": "Status: DONE"}) + "\n")
    io.wait(world.sd, ["W1", "W2"], 5000, any_=True)
    out = capsys.readouterr().out
    assert "BUSY W1" in out and "lead " not in out.replace("BUSY", "").split("BUSY")[0] and "lead W1 X" not in out
