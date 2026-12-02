import sys

from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog_cap as bc  # noqa: E402
from test_backlog_cap_748 import machine, room_script  # noqa: E402

D = bc.DEFAULTS
OK = ("ok", [])


def test_room_zero_names_running():
    r = {"room": 0, "unit": "cores", "reason": "27 of 18 cores granted"}
    assert bc.decide(2, r, "", D, None, OK, 0) == (
        2, "cap: 2 (= 2 running + 0; room 0 cores: 27 of 18 cores granted; accounts ok)")


def test_room_adds_to_running():
    assert bc.decide(2, {"room": 4, "unit": "cores"}, "", D, None, OK, 0) == (
        4, "cap: 4 (= 2 running + 2; room 4 cores, 2 per lead; accounts ok)")


def test_no_term_at_zero_active():
    assert bc.decide(0, {"room": 4, "unit": "cores"}, "", D, None, OK, 0) == (
        2, "cap: 2 (room 4 cores, 2 per lead; accounts ok)")


def test_needs_decision_named():
    r = {"room": 0, "unit": "cores", "reason": "r"}
    assert bc.decide(2, r, "", D, None, OK, 0, asking=1) == (
        2, "cap: 2 (= 1 running + 1 needs_decision + 0; room 0 cores: r; accounts ok)")
    assert bc.decide(2, {"room": 4, "unit": "cores"}, "", D, None, OK, 0, asking=1) == (
        4, "cap: 4 (= 1 running + 1 needs_decision + 2; room 4 cores, 2 per lead; accounts ok)")


def test_machine_bound_term():
    assert bc.decide(1, {"room": 40, "unit": "cores"}, "", D, 11, OK, 0) == (
        2, "cap: 2 (= 1 running + 1; 11 of 12 leads on the machine; room 40 cores, 2 per lead; accounts ok)")


def test_accounts_bound_term():
    cfg = {**D, "lead_weekly_max": 90}
    acc = ("none", ["a1: weekly_all 95% >= lead_weekly_max 90%"])
    assert bc.decide(1, {"room": 12, "unit": "cores"}, "", cfg, 2, acc, 0) == (
        1, "cap: 1 (= 1 running + 0; no account usable: a1: weekly_all 95% >= lead_weekly_max 90%; room 12 cores, 2 per lead)")


def test_repo_and_fixed_have_no_term():
    assert bc.decide(3, {"room": 30, "unit": "cores"}, "", D, 0, OK, 0) == (
        6, "cap: 6 (6 per repository; room 30 cores, 2 per lead; accounts ok)")
    assert bc.decide(1, None, "machine.json names no room command", D, None, OK, 0) == (
        2, "cap: 2 (fixed cap 2: machine.json names no room command; accounts ok)")


def test_lead_cap_counts_needs_decision(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_LEAD_CAP_LIVE", "0")
    s = room_script(tmp_path, 'print(\'{"room": 0, "unit": "cores"}\')')
    machine(tmp_path, monkeypatch, {"room": [str(s)]})
    data = {"batches": [{"id": "B1", "state": "running"}, {"id": "B2", "state": "needs_decision"}]}
    _, line = bc.lead_cap(data, tmp_path)
    assert line.startswith("cap: 2 (= 1 running + 1 needs_decision + 0; ")


def test_no_negative_running_term():
    r = {"room": -4, "unit": "cores", "reason": "over"}
    cap, line = bc.decide(2, r, "", D, 20, OK, 0)
    assert cap == 0
    assert "running" not in line and "+ -" not in line
