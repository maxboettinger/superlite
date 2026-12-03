"""#1459: a run end turns the fleet off only for the run folder that ended."""
import sys
from pathlib import Path

import pytest

from backlog_fixtures import APPROVED, batch as b
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import backlog_run as br  # noqa: E402
import backlog_state as bs  # noqa: E402
import fleet  # noqa: E402
import fleet_state as fs  # noqa: E402
import herdr_client  # noqa: E402
import state  # noqa: E402

HEAD = "run end: every batch shipped or parked; "
DOCS = Path(__file__).resolve().parents[2] / "docs" / "tools.md"


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s1")
    for var in ("SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.delenv(var, raising=False)
    for name in ("exit_agent", "close_pane", "close_workspace"):
        monkeypatch.setattr(herdr_client, name, lambda *a, **k: None)
    monkeypatch.setattr(fleet, "_tel_fleet", lambda *a, **k: None)
    monkeypatch.setattr(br, "_now_ms", lambda: 5000)
    monkeypatch.setattr(br, "sync_main", lambda root, repo="": [])


def run(tmp_path, name):
    sd = tmp_path / name / ".superlite"
    sd.mkdir(parents=True)
    (sd / "inline-flow.json").write_text("{}")
    bs.update(bs.path(sd.parent), lambda d: d.update({"repo": "o/r", "approved_ship": APPROVED, "batches": [b("B1", ["a"], "shipped")]}))
    return sd


def on(sd):
    assert fleet.main(["on", "--plan", str(sd)]) in (0, None)


def put(sd, wid, rec):
    with fs.locked(sd):
        data = fs.load(sd)
        data["workers"][wid] = rec
        fs.save(sd, data)


def lead(a, lead_sd, st="busy"):
    return {"role": "lead", "state": st, "launch": {"env": {"SUPERLITE_STATE_DIR": str(lead_sd), "SUPERLITE_FLEET_PARENT_DIR": str(a)}}}


def plain(sd, st="stopped"):
    return {"state": st, "state_dir": str(sd)}


def end(sd):
    return br.run_end(sd.parent, sd, bs.path(sd.parent))


def home(name="s1"):
    return (state.home() / "fleets" / name).resolve()


def shared(tmp_path, b_state="stopped"):
    A, B = run(tmp_path, "A"), run(tmp_path, "B")
    on(A)
    on(B)
    assert fs.path(B).parent.resolve() == home()
    put(A, "W1", lead(A, tmp_path / "L" / ".superlite"))
    put(B, "W2", plain(B, b_state))
    return A, B


def test_run_end_leaves_a_shared_fleet_on_for_another_runs_lead(tmp_path):
    A, B = shared(tmp_path)
    assert end(B) == [HEAD + "fleet stays on for other runs (live workers W1); this run's link removed (stopped workers cleared: 1)"]
    assert fs.is_on(A) is True
    assert (B / "fleet.json").exists() is False
    assert set(fs.load(A)["workers"]) == {"W1"}


def test_last_run_end_turns_the_shared_fleet_off(tmp_path):
    A, B = shared(tmp_path)
    end(B)
    put(A, "W1", lead(A, tmp_path / "L" / ".superlite", "stopped"))
    assert end(A) == [HEAD + "fleet off (stopped workers cleared: 1)"]
    assert fs.is_on(A) is False
    assert not (home() / "fleet.json").exists()


def test_run_end_with_own_and_other_live_workers_changes_nothing(tmp_path):
    A, B = shared(tmp_path, "busy")
    before = (home() / "fleet.json").read_bytes()
    assert end(B) == [HEAD + f"live workers W2 still run: sl fleet stop --all --plan {B} stops them; the fleet stays on for other runs (live workers W1)"]
    assert (home() / "fleet.json").read_bytes() == before
    assert (B / "fleet.json").is_symlink()


def test_run_end_leaves_a_plain_fleet_file_for_other_runs(tmp_path):
    A, B = run(tmp_path, "A"), run(tmp_path, "B")
    fs.save(B, {**fs.default(), "on": True, "workers": {"W1": lead(A, tmp_path / "L")}})
    assert br._leave_fleet(B) is None
    assert end(B) == [HEAD + "fleet stays on for other runs (live workers W1)"]
    assert set(fs.load(B)["workers"]) == {"W1"} and fs.is_on(B)


def test_run_end_of_the_second_run_keeps_the_session_on_the_first(tmp_path):
    A, B = run(tmp_path, "A"), run(tmp_path, "B")
    on(A)
    put(A, "W1", lead(A, tmp_path / "L" / ".superlite"))
    on(B)
    assert fs.path(B).parent.resolve() == home("s1-2")
    assert end(B) == [HEAD + "fleet off (stopped workers cleared: 0)"]
    assert fs.session_fleet("s1").resolve() == home()
    assert fs.is_on(A) is True


def test_run_end_of_the_first_run_names_the_fleet_it_hands_over_to(tmp_path):
    A, B = run(tmp_path, "A"), run(tmp_path, "B")
    on(A)
    put(A, "W1", lead(A, tmp_path / "L" / ".superlite"))
    on(B)
    put(A, "W1", lead(A, tmp_path / "L" / ".superlite", "stopped"))
    assert end(A) == [HEAD + f"fleet off (stopped workers cleared: 1); this session's fleet is {home('s1-2')} now"]


def test_run_end_repairs_a_pointer_an_older_version_moved(tmp_path):
    A, B = run(tmp_path, "A"), run(tmp_path, "B")
    on(A)
    put(A, "W1", lead(A, tmp_path / "L" / ".superlite"))
    on(B)
    fs.remember(B, "s1")
    assert end(B) == [HEAD + f"fleet off (stopped workers cleared: 0); this session's fleet is {home()} now"]


def test_docs_1459_row():
    row = next(x for x in DOCS.read_text(encoding="utf-8").splitlines() if x.startswith("| `backlog_run` |"))
    assert "#1459" in row and "this run's link removed" in row
