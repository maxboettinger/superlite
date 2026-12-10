# tests/scripts/test_fleet_wait_runs_1251.py - one fleet wait over several runs (#1251)
import json
from pathlib import Path
import pytest
from test_fleet_io import transcript  # noqa: F401  (the Herdr fake and the world fixture are reused)
from helpers.fleet import fleet_io_world as world, io  # noqa: F401  (the Herdr fake and the world fixture are reused)

NAMES = {"A": "sl-proj-w1", "B": "sl-projb-w1"}


def busy_run(sd, name, sent):  # SD's fleet.json holds one busy W1 on task T1
    (sd / "fleet").mkdir(parents=True, exist_ok=True)
    (sd / "fleet.json").write_text(json.dumps({"on": True, "label": "sl:x", "workspace_id": "w6", "root_pane": "w6:p1", "accounts": ["claude1"], "next": 2,
        "workers": {"W1": {"name": name, "pane_id": "w6:p1", "account": "claude1", "agent": "superlite:implementer", "tier": "sonnet",
                           "state": "busy", "task": "T1", "sent": sent, "started": 1000}}}))
    return sd.resolve()


@pytest.fixture
def runs(world, tmp_path):  # A is the world's run, B a second run folder; both W1 busy and working
    world.a = busy_run(world.sd, NAMES["A"], world.clock.t[0])
    world.b = busy_run(tmp_path / "projb" / ".superlite", NAMES["B"], world.clock.t[0])
    world.fh.states = [{n: "working" for n in NAMES.values()}]
    return world


def done(runs, tmp_path, sd, tag, text="Status: DONE"):  # a stop record for SD's W1
    tr = tmp_path / f"{tag}.jsonl"; transcript(tr, text)
    (sd / "metrics.jsonl").write_text(json.dumps({"ev": "stop", "t": runs.clock.t[0] + 10, "agent_id": "W1", "type": "x", "transcript": str(tr), "last": text.splitlines()[0]}) + "\n")


def line(sd, status="DONE"):
    return f"W1 T1 {status} findings=0 {sd}/fleet/reports/T1.json"


def state_of(sd):
    return json.loads((sd / "fleet.json").read_text())["workers"]["W1"]["state"]


def test_single_run_unchanged(runs, tmp_path, capsys):
    before = (runs.a / "fleet.json").read_text()
    done(runs, tmp_path, runs.a, "a")
    old = io.wait(runs.a, None, 540000)
    first = capsys.readouterr().out
    (runs.a / "fleet.json").write_text(before)
    new = io.wait_runs([runs.a], None, 540000)
    assert capsys.readouterr().out == first == line(runs.a) + "\n"
    assert new == old and "run" not in new[0]


def test_two_runs_any_returns_first(runs, tmp_path, capsys):
    done(runs, tmp_path, runs.b, "b")
    out = io.wait_runs([runs.a, runs.b], None, 540000, any_=True)
    assert capsys.readouterr().out.splitlines() == [f"{runs.b}: {line(runs.b)}", f"BUSY {runs.a}:W1 (reported: {runs.b}:W1 {runs.b}/fleet/reports/T1.json)"]
    assert len(out) == 1 and out[0]["run"] == str(runs.b)
    assert state_of(runs.a) == "busy"


def test_two_runs_same_wid_kept_apart(runs, tmp_path, capsys):
    done(runs, tmp_path, runs.a, "a"); done(runs, tmp_path, runs.b, "b")
    out = io.wait_runs([runs.a, runs.b], None, 540000)
    text = capsys.readouterr().out
    assert text.splitlines() == [f"{runs.a}: {line(runs.a)}", f"{runs.b}: {line(runs.b)}"]
    assert [(r["run"], r["report"]) for r in out] == [(str(sd), f"{sd}/fleet/reports/T1.json") for sd in (runs.a, runs.b)]
    for sd in (runs.a, runs.b):
        assert (sd / "fleet" / "reports" / "T1.json").is_file() and state_of(sd) != "busy"
    assert "already collected" not in text


def test_two_runs_one_states_call_per_poll(runs):
    io.wait_runs([runs.a, runs.b], None, 4000)
    assert len([c for c in runs.fh.calls if c[0] == "agent_states"]) == 3  # polls at 0, 2 and 4 s


def test_two_runs_timeout_lists_both(runs, tmp_path, capsys):
    s = tmp_path / "S.json"
    assert io.wait_runs([runs.a, runs.b], None, 4000, tests=[str(s)]) == []
    assert capsys.readouterr().out.splitlines()[-1] == f"TIMEOUT {runs.a}:W1 {runs.b}:W1 tests:{s}"


def test_two_runs_timeout_without_tests(runs, capsys):
    io.wait_runs([runs.a, runs.b], None, 4000)
    assert capsys.readouterr().out.splitlines()[-1] == f"TIMEOUT {runs.a}:W1 {runs.b}:W1"


def test_two_runs_timeout_lead_lines_prefixed(runs, capsys, monkeypatch):
    from superlite.fleet import lead_view
    monkeypatch.setattr(lead_view, "lead_progress", lambda wid, w, full=False: f"lead {wid} {w['name']}")
    for sd in (runs.a, runs.b):
        data = json.loads((sd / "fleet.json").read_text()); data["workers"]["W1"]["role"] = "lead"
        (sd / "fleet.json").write_text(json.dumps(data))
    io.wait_runs([runs.a, runs.b], None, 4000)
    assert capsys.readouterr().out.splitlines()[-2:] == [f"{runs.a}: lead W1 {NAMES['A']}", f"{runs.b}: lead W1 {NAMES['B']}"]


def test_two_runs_wave_failure_ends(runs, tmp_path, capsys):
    done(runs, tmp_path, runs.b, "b", "Status: BLOCKED - stuck")
    io.wait_runs([runs.a, runs.b], None, 540000, wave=True)
    assert capsys.readouterr().out.splitlines()[-1] == f"BUSY {runs.a}:W1 (reported: {runs.b}:W1 {runs.b}/fleet/reports/T1.json)"


@pytest.mark.parametrize("error", [RuntimeError("boom"), KeyboardInterrupt()])
def test_failing_step_keeps_its_prefixed_lines(runs, tmp_path, capsys, monkeypatch, error):
    done(runs, tmp_path, runs.b, "b")

    def boom(*a):
        raise error
    monkeypatch.setattr(io, "_tel_finish", boom)  # runs right after the result line is printed
    with pytest.raises(type(error)):
        io.wait_runs([runs.a, runs.b], None, 540000)
    assert capsys.readouterr().out.splitlines() == [f"{runs.b}: {line(runs.b)}"]


def test_duplicate_run_is_one_run(runs, tmp_path, capsys):
    done(runs, tmp_path, runs.a, "a")
    out = io.wait_runs([runs.a, runs.a], None, 540000)
    assert capsys.readouterr().out == line(runs.a) + "\n"
    assert len(out) == 1 and "run" not in out[0]


def test_ids_with_two_runs_raise(runs):
    with pytest.raises(ValueError):
        io.wait_runs([runs.a, runs.b], ["W1"], 4000)


@pytest.fixture
def calls(monkeypatch):
    got = []
    monkeypatch.setattr(io, "wait_runs", lambda sds, ids, tmo, *a, **k: got.append(([Path(s).resolve() for s in sds], ids, tmo, k)) or [])
    return got


def test_main_repeat_plan(runs, calls):
    assert io.main(["wait", "--any", "--timeout", "1000ms", "--plan", str(runs.a), "--plan", str(runs.b)]) == 0
    assert len(calls) == 1
    sds, ids, tmo, kw = calls[0]
    assert sds == [runs.a, runs.b] and ids is None and tmo == 1000 and kw["any_"] is True


def test_main_ids_need_one_plan(runs, calls, capsys):
    assert io.main(["wait", "--plan", str(runs.a), "--plan", str(runs.b), "W1"]) == 2
    assert capsys.readouterr().err == "error: worker ids need one --plan: ids repeat across runs (#1251)\n"
    assert calls == []


@pytest.mark.parametrize("plans", [1, 2])
def test_main_one_plan_unchanged(runs, calls, plans):  # the same run twice is still one run, ids allowed
    assert io.main(["wait"] + ["--plan", str(runs.a)] * plans + ["W1"]) == 0
    assert len(calls) == 1 and calls[0][0] == [runs.a] and calls[0][1] == ["W1"]
