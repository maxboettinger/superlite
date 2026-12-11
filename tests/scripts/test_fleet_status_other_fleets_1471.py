"""#1471: a plain `fleet status` names the session's other fleets that hold workers not stopped."""
import sys

import pytest

from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
from superlite.fleet import panes as _fleet_panes  # noqa: E402
import fleet  # noqa: E402
import fleet_lead  # noqa: E402
import fleet_state as fs  # noqa: E402
import state  # noqa: E402


@pytest.fixture(autouse=True)
def _sid(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s1")
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)


def run(tmp_path, name):
    d = tmp_path / name / ".superlite"; d.mkdir(parents=True); (d / "stable.json").write_text("{}"); return d


def home(name="s1"):
    return (state.home() / "fleets" / name).resolve()


def put(sd, workers):
    with fs.locked(sd):
        d = fs.load(sd); d["workers"].update(workers); fs.save(sd, d)


def worker(st, sd=None):
    return {"state": st, **({"state_dir": str(sd)} if sd else {})}


def two(tmp_path, states=("busy", "ready"), state_dir=True):
    A, B = run(tmp_path, "A"), run(tmp_path, "B")
    fs.set_on(A, "a", [])
    put(A, {"W1": worker("busy", A)})
    fs.set_on(B, "b", [])
    assert fs.path(B) == home("s1-2") / "fleet.json"
    put(B, {w: worker(s, B if state_dir else None) for w, s in zip(("W3", "W4"), states)})
    return A, B


def line(run_dir):
    return f"other fleet of this session: {run_dir} has 2 live workers (W3 busy, W4 ready); sl fleet status --plan {run_dir}"


@pytest.fixture
def stubbed(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(_fleet_panes, "agent_gone", lambda *a, **k: False)
    monkeypatch.setattr(fleet, "_follow", lambda *a, **k: None)
    monkeypatch.setattr(fleet_lead, "backlog_hint", lambda sd, cwd: None)

    def point(sd):
        monkeypatch.setattr(fleet, "_sd", lambda a: sd.resolve())
    return point


def others(out):
    return [l for l in out.splitlines() if l.startswith("other fleet")]


def test_session_fleets_numeric_and_owned(tmp_path):
    for name, on, owner in (("s1", True, "s1"), ("s1-2", False, "s1"), ("s1-10", True, "s1"), ("s1-3", True, "s1"), ("s1-4", True, "s2")):
        home(name).mkdir(parents=True)
        fs.save(home(name), {**fs.default(), "on": on, "owner_session": owner})
    assert [p.resolve() for p in fs.session_fleets("s1")] == [home("s1"), home("s1-3"), home("s1-10")]


def test_session_fleets_without_a_fleets_folder(tmp_path):
    assert fs.session_fleets("s1") == []


def test_other_fleet_lines_names_the_run(tmp_path):
    A, B = two(tmp_path)
    assert fleet.other_fleet_lines(A, "s1") == [line(B.resolve())]


def test_plain_status_names_the_other_fleet(tmp_path, stubbed, capsys):
    A, B = two(tmp_path)
    stubbed(A)
    assert fleet.main(["status"]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0] == "fleet: on" and others(out) == [line(B.resolve())]
    fs.set_off(A)
    assert fleet.main(["status"]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0].startswith("fleet: off") and others(out) == [line(B.resolve())]


def test_status_with_plan_has_no_other_fleet_line(tmp_path, stubbed, capsys):
    A, _ = two(tmp_path)
    stubbed(A)
    assert fleet.main(["status", "--plan", str(A)]) == 0
    out = capsys.readouterr().out
    assert "fleet: on" in out and "other fleet" not in out


def test_own_and_foreign_fleets_are_not_named(tmp_path):
    A = run(tmp_path, "A")
    fs.set_on(A, "a", [])
    put(A, {"W1": worker("busy", A)})
    home("s1-3").mkdir(parents=True)
    fs.save(home("s1-3"), {**fs.default(), "on": True, "owner_session": "s2", "workers": {"W2": worker("busy")}})
    assert fleet.other_fleet_lines(A, "s1") == []


def test_stopped_workers_only_is_not_named(tmp_path):
    A, _ = two(tmp_path, ("stopped", "stopped"))
    assert fleet.other_fleet_lines(A, "s1") == []


def test_no_session_id_gives_no_lines(tmp_path, monkeypatch):
    A, _ = two(tmp_path)
    monkeypatch.delenv("SUPERLITE_SESSION_ID")
    assert fleet.other_fleet_lines(A) == []


def test_run_folder_falls_back_to_the_home(tmp_path):
    A, _ = two(tmp_path, state_dir=False)
    assert fleet.other_fleet_lines(A, "s1") == [line(home("s1-2"))]
