# tests/scripts/test_fleet_wait_nothing_1569.py - fleet wait says why it has nothing to wait for (#1569)
import json
from test_fleet_io import fs  # noqa: F401  (the Herdr fake and the world fixture are reused)
from helpers.fleet import FleetIoFakeHerdr as FakeHerdr, fleet_io_world as world, io  # noqa: F401  (the Herdr fake and the world fixture are reused)

NOTHING = "nothing to wait for in {}: no busy worker of this run"


def put(sd, workers):
    data = json.loads((sd / "fleet.json").read_text())
    data["workers"] = workers
    (sd / "fleet.json").write_text(json.dumps(data))


def run(args, capsys):
    rc = io.main(["wait", *args])
    return rc, capsys.readouterr().out.splitlines()


def test_empty_run_says_why(world, capsys):
    put(world.sd, {})
    assert run(["--wave", "--timeout", "5s", "--plan", str(world.sd)], capsys) == (0, [NOTHING.format(world.sd)])


def test_dead_lead_named(world, capsys):
    put(world.sd, {"W1": {"name": "sl-proj-w1", "role": "lead", "state": "stopped", "dead": True, "was": "busy", "last_task": "B12"}})
    rc, out = run(["--wave", "--timeout", "5s", "--plan", str(world.sd)], capsys)
    assert rc == 0 and out == [NOTHING.format(world.sd), f"W1 is dead (was busy with B12): sl fleet restore --plan {world.sd} relaunches it"]


def test_busy_elsewhere_named(world, tmp_path, capsys):
    other = tmp_path / "other" / ".superlite"
    put(world.sd, {"W2": {"name": "sl-proj-w2", "state": "busy", "launch": {"env": {"SUPERLITE_STATE_DIR": str(other)}}}})
    rc, out = run(["--wave", "--timeout", "5s", "--plan", str(world.sd)], capsys)
    assert rc == 0 and out == [NOTHING.format(world.sd), f"W2 is busy in run {other}: wait with --plan {other}"]


def test_pending_no_line(world, capsys):
    put(world.sd, {"W2": {"name": "sl-proj-w2", "pane_id": "w6:p2", "state": "busy", "task": "T3", "sent": 1, "started": 1000}})
    assert io.idle_lines(world.sd) == []
    world.fh.states = [{"sl-proj-w2": "working"}]
    rc, out = run(["--wave", "--timeout", "5s", "--plan", str(world.sd)], capsys)
    assert not any("nothing to wait for" in x for x in out)


def test_two_runs_prefixed(world, tmp_path, capsys):
    put(world.sd, {})
    sd2 = tmp_path / "p2" / ".superlite"; (sd2 / "fleet").mkdir(parents=True)
    (sd2 / "fleet.json").write_text(json.dumps({"on": True, "workers": {}}))
    rc, out = run(["--wave", "--timeout", "5s", "--plan", str(world.sd), "--plan", str(sd2)], capsys)
    assert rc == 0 and out == [f"{world.sd}: {NOTHING.format(world.sd)}", f"{sd2}: {NOTHING.format(sd2)}"]


def test_explicit_ids_unchanged(world, capsys):
    rc, out = run(["--timeout", "5s", "--plan", str(world.sd), "W1"], capsys)
    assert not any("nothing to wait for" in x for x in out)


def test_tests_flag_unchanged(world, tmp_path, capsys):
    put(world.sd, {})
    summary = tmp_path / "s.json"; summary.write_text(json.dumps({"passed": 1, "failed": 0}))
    rc, out = run(["--timeout", "5s", "--plan", str(world.sd), "--tests", str(summary)], capsys)
    assert not any("nothing to wait for" in x for x in out)


def test_wait_runs_itself_says_why(world, capsys):
    put(world.sd, {})
    assert io.wait_runs([world.sd], None, 5000, wave=True) == []
    assert capsys.readouterr().out.splitlines() == [NOTHING.format(world.sd)]


def test_dead_worker_of_other_run_not_named(world, tmp_path, capsys):
    other = tmp_path / "other" / ".superlite"
    dead = {"state": "stopped", "dead": True, "was": "busy", "last_task": "B12"}
    put(world.sd, {"W1": {"name": "sl-proj-w1", **dead}, "W2": {"name": "sl-proj-w2", **dead, "launch": {"env": {"SUPERLITE_STATE_DIR": str(other)}}}})
    rc, out = run(["--wave", "--timeout", "5s", "--plan", str(world.sd)], capsys)
    assert rc == 0 and out == [NOTHING.format(world.sd), f"W1 is dead (was busy with B12): sl fleet restore --plan {world.sd} relaunches it"]
