"""Backlog start, caps, room and machine limits."""
import json
import pytest
import shlex
import stat
import sys
import types
from pathlib import Path

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from backlog_fixtures import batch as b, batch
from helpers import SCRIPTS
from helpers.backlog import (
    BATCH, bk, backlog_run_bk as bk_cap_round, bl, br, bs, cli, get, Herdr, load, put, run, running,
)
from helpers.fleet import fleet_remote_worker_world, REAL, record, world

from unit.backlog_support import (
    clock, fake_listing, fleet_of, later, machine, note, REMOTE, room_script, run as run_start_note, script,
)
from unit.fleet_support import started

from superlite.backends import herdr as herdr_client
from superlite.backlog import (
    cli as backlog, base as backlog_base, brief as backlog_brief, cap as backlog_cap, checks as backlog_checks,
    run as backlog_run, state as backlog_state,
)
from superlite.core import run_config, usage_limits
from superlite.fleet import (
    panes as fleet_panes, placement as fleet_placement, remote as fleet_remote, remote_worker as fleet_remote_worker,
)
from superlite.orchestrator import orchestrator
from superlite.reporting import experiment
from superlite.testing import testcmd


# --- backlog_cap_1377 -----------------------------------------------------------------------------------------------

D = backlog_cap.DEFAULTS
OK = ("ok", [])


def test_room_zero_names_running():
    r = {"room": 0, "unit": "cores", "reason": "27 of 18 cores granted"}
    assert backlog_cap.decide(2, r, "", D, None, OK, 0) == (
        2, "cap: 2 (= 2 running + 0; room 0 cores: 27 of 18 cores granted; accounts ok)")


def test_room_adds_to_running():
    assert backlog_cap.decide(2, {"room": 4, "unit": "cores"}, "", D, None, OK, 0) == (
        4, "cap: 4 (= 2 running + 2; room 4 cores, 2 per lead; accounts ok)")


def test_no_term_at_zero_active():
    assert backlog_cap.decide(0, {"room": 4, "unit": "cores"}, "", D, None, OK, 0) == (
        2, "cap: 2 (room 4 cores, 2 per lead; accounts ok)")


def test_needs_decision_named():
    r = {"room": 0, "unit": "cores", "reason": "r"}
    assert backlog_cap.decide(2, r, "", D, None, OK, 0, asking=1) == (
        2, "cap: 2 (= 1 running + 1 needs_decision + 0; room 0 cores: r; accounts ok)")
    assert backlog_cap.decide(2, {"room": 4, "unit": "cores"}, "", D, None, OK, 0, asking=1) == (
        4, "cap: 4 (= 1 running + 1 needs_decision + 2; room 4 cores, 2 per lead; accounts ok)")


def test_repo_and_fixed_have_no_term():
    assert backlog_cap.decide(3, {"room": 30, "unit": "cores"}, "", D, 0, OK, 0) == (
        6, "cap: 6 (6 per repository; room 30 cores, 2 per lead; accounts ok)")
    assert backlog_cap.decide(1, None, "machine.json names no room command", D, None, OK, 0) == (
        2, "cap: 2 (fixed cap 2: machine.json names no room command; accounts ok)")


def test_lead_cap_counts_needs_decision(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_LEAD_CAP_LIVE", "0")
    s = room_script(tmp_path, 'print(\'{"room": 0, "unit": "cores"}\')')
    machine(tmp_path, monkeypatch, {"room": [str(s)]})
    data = {"batches": [{"id": "B1", "state": "running"}, {"id": "B2", "state": "needs_decision"}]}
    _, line = backlog_cap.lead_cap(data, tmp_path)
    assert line.startswith("cap: 2 (= 1 running + 1 needs_decision + 0; ")


def test_no_negative_running_term():
    r = {"room": -4, "unit": "cores", "reason": "over"}
    cap, line = backlog_cap.decide(2, r, "", D, 20, OK, 0)
    assert cap == 0
    assert "running" not in line and "+ -" not in line


# --- backlog_cap_748 ------------------------------------------------------------------------------------------------

# ---- decide

def test_repo_bound_decides():
    assert backlog_cap.decide(0, {"room": 30, "unit": "cores"}, "", D, 0, OK, 0) == (
        6, "cap: 6 (6 per repository; room 30 cores, 2 per lead; accounts ok)")


def test_example_room_and_held():
    assert backlog_cap.decide(0, {"room": 12, "unit": "cores"}, "", D, 3, OK, 1) == (
        6, "cap: 6 (room 12 cores, 2 per lead; accounts ok; 1 held by overlap)")


def test_fixed_cap():
    assert backlog_cap.decide(0, None, "machine.json names no room command", D, None, OK, 0) == (
        2, "cap: 2 (fixed cap 2: machine.json names no room command; accounts ok)")


def test_machine_bound():
    assert backlog_cap.decide(1, {"room": 40, "unit": "cores"}, "", D, 11, OK, 0) == (
        2, "cap: 2 (= 1 running + 1; 11 of 12 leads on the machine; room 40 cores, 2 per lead; accounts ok)")


def test_no_account_usable():
    cfg = {**D, "lead_weekly_max": 90}
    acc = ("none", ["a1: weekly_all 95% >= lead_weekly_max 90%"])
    assert backlog_cap.decide(1, {"room": 12, "unit": "cores"}, "", cfg, 2, acc, 0) == (
        1, "cap: 1 (= 1 running + 0; no account usable: a1: weekly_all 95% >= lead_weekly_max 90%; room 12 cores, 2 per lead)")


def test_room_zero_reason():
    r = {"room": 0, "unit": "cores", "reason": "two full suites run"}
    assert backlog_cap.decide(2, r, "", D, 4, OK, 0) == (2, "cap: 2 (= 2 running + 0; room 0 cores: two full suites run; accounts ok)")


def test_accounts_unknown():
    cap, line = backlog_cap.decide(0, {"room": 12, "unit": "cores"}, "", D, None, ("unknown", []), 0)
    assert cap == 6 and "accounts unknown (no usage data)" in line


def test_reasons_capped_at_three():
    _, line = backlog_cap.decide(0, {"room": 12, "unit": "cores"}, "", D, None, ("none", ["r1", "r2", "r3", "r4", "r5"]), 0)
    assert "no account usable: r1, r2, r3 (+2 more)" in line and "r4" not in line


def test_cap_never_below_zero():
    assert backlog_cap.decide(3, {"room": 0, "unit": "c"}, "", {**D, "leads_per_repo": 1}, None, OK, 0)[0] == 1


# ---- machine_cfg

def test_invalid_cfg_note(tmp_path, monkeypatch):
    machine(tmp_path, monkeypatch, {"lead_units": 0})
    cfg = backlog_cap.machine_cfg(tmp_path)
    assert cfg["lead_units"] == 2 and cfg["_invalid"] == ["machine.json lead_units invalid, default 2"]


def test_lead_units_true_invalid(tmp_path, monkeypatch):
    machine(tmp_path, monkeypatch, {"lead_units": True})
    cfg = backlog_cap.machine_cfg(tmp_path)
    assert cfg["lead_units"] == 2 and len(cfg["_invalid"]) == 1


def test_cfg_valid_and_weekly_invalid(tmp_path, monkeypatch):
    machine(tmp_path, monkeypatch, {"leads_per_repo": 8, "lead_weekly_max": 101})
    cfg = backlog_cap.machine_cfg(tmp_path)
    assert cfg["leads_per_repo"] == 8 and cfg["lead_weekly_max"] is None
    assert cfg["_invalid"] == ["machine.json lead_weekly_max invalid, default none"]


def test_cfg_missing_file(tmp_path):
    assert backlog_cap.machine_cfg(tmp_path) == D


# ---- read_room why texts

def why_of(tmp_path, monkeypatch, obj, **kw):
    machine(tmp_path, monkeypatch, obj)
    return backlog_cap.read_room(tmp_path, **kw)


def test_room_ok(tmp_path, monkeypatch):
    s = room_script(tmp_path, 'print(\'{"room": 6, "unit": "cores"}\')')
    room, why = why_of(tmp_path, monkeypatch, {"room": [str(s)]})
    assert room == {"room": 6, "unit": "cores"} and why == ""


def test_room_missing_file(tmp_path):
    assert backlog_cap.read_room(tmp_path) == (None, "machine.json names no room command")


def test_room_missing_key(tmp_path, monkeypatch):
    assert why_of(tmp_path, monkeypatch, {})[1] == "machine.json names no room command"


def test_room_bad_json(tmp_path, monkeypatch):
    assert why_of(tmp_path, monkeypatch, "{")[1] == "machine.json unreadable"


def test_room_not_object(tmp_path, monkeypatch):
    assert why_of(tmp_path, monkeypatch, "[1]")[1] == "machine.json unreadable"


def test_room_not_argv(tmp_path, monkeypatch):
    assert why_of(tmp_path, monkeypatch, {"room": "x"})[1] == "machine.json room is not an argv list"


def test_room_missing_binary(tmp_path, monkeypatch):
    why = why_of(tmp_path, monkeypatch, {"room": [str(tmp_path / "nope")]})[1]
    assert why.startswith("room command did not run: ")


def test_room_exit_3(tmp_path, monkeypatch):
    s = room_script(tmp_path, "import sys\nsys.exit(3)")
    assert why_of(tmp_path, monkeypatch, {"room": [str(s)]})[1] == "room command exited 3"


def test_room_timeout(tmp_path, monkeypatch):
    s = room_script(tmp_path, "import time\ntime.sleep(5)")
    monkeypatch.setattr(backlog_cap, "ROOM_TIMEOUT", 0.3)
    assert why_of(tmp_path, monkeypatch, {"room": [str(s)]})[1] == "room command timed out after 0.3 s"


def test_room_timeout_text_default(tmp_path, monkeypatch):
    s = room_script(tmp_path, "import time\ntime.sleep(5)")
    assert why_of(tmp_path, monkeypatch, {"room": [str(s)]}, timeout=0.2)[1] == "room command timed out after 0.2 s"
    assert backlog_cap.ROOM_TIMEOUT == 20


@pytest.mark.parametrize("out,why", [
    ("[1]", "room command printed no JSON object"),
    ("nonsense", "room command printed no JSON object"),
    ('{"room": -1, "unit": "c"}', "room output: room must be an integer >= 0"),
    ('{"room": true, "unit": "c"}', "room output: room must be an integer >= 0"),
    ('{"room": 1}', "room output: unit must be a text"),
])
def test_room_output_why(tmp_path, monkeypatch, out, why):
    s = room_script(tmp_path, "print(%r)" % out)
    assert why_of(tmp_path, monkeypatch, {"room": [str(s)]}) == (None, why)


def test_room_reason_sanitised(tmp_path, monkeypatch):
    obj = {"room": 0, "unit": "c" * 100, "reason": "a\n" + "b" * 200}
    s = room_script(tmp_path, "import json\nprint(json.dumps(%r))" % obj)
    room, _ = why_of(tmp_path, monkeypatch, {"room": [str(s)]})
    assert "\n" not in room["reason"] and len(room["reason"]) == 80 and room["reason"].startswith("a b")
    assert len(room["unit"]) == 40


# ---- account_state

def profile(tmp_path, a2):
    usage = {"accounts": [
        {"name": "a1", "n": 1, "error": None, "limits": [{"kind": "weekly_all", "percent": 95}]},
        {"name": "a2", "n": 2, "error": None, "limits": [{"kind": "weekly_all", "percent": a2}]}]}
    return script(tmp_path / "cp.py", "import json, sys\nif sys.argv[1] == 'usage':\n    print(json.dumps(%r))\nelse:\n    print('{}')" % usage)


def test_account_state_weekly_max(tmp_path):
    env = {"SUPERLITE_CLAUDE_PROFILE_BIN": str(profile(tmp_path, 40))}
    assert backlog_cap.account_state(tmp_path, None, 90, env) == ("ok", [])
    env = {"SUPERLITE_CLAUDE_PROFILE_BIN": str(profile(tmp_path, 91))}
    state, why = backlog_cap.account_state(tmp_path, None, 90, env)
    assert state == "none" and len(why) == 2 and why[0] == "a1: weekly_all 95% >= lead_weekly_max 90%"


def test_account_state_no_weekly_max(tmp_path):
    env = {"SUPERLITE_CLAUDE_PROFILE_BIN": str(profile(tmp_path, 40))}
    assert backlog_cap.account_state(tmp_path, None, None, env) == ("ok", [])


def test_account_state_no_usage(tmp_path):
    s = script(tmp_path / "cp.py", "import sys\nsys.exit(1)")
    assert backlog_cap.account_state(tmp_path, None, None, {"SUPERLITE_CLAUDE_PROFILE_BIN": str(s)}) == ("unknown", [])


# ---- live_leads

def test_live_leads_counts_lead_names(monkeypatch):
    monkeypatch.setattr(herdr_client, "agents", lambda: [{"name": "sl-x-b1-lead"}, {"name": "sl-x-b1-w1"}, {"name": "other"}])
    assert backlog_cap.live_leads() == 1


def test_live_leads_herdr_error(monkeypatch):
    def boom():
        raise herdr_client.HerdrError("down", "no herdr")
    monkeypatch.setattr(herdr_client, "agents", boom)
    assert backlog_cap.live_leads() is None


# ---- lead_cap

def test_lead_cap_fixed(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_LEAD_CAP_LIVE", "1")
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(backlog_cap, "live_leads", lambda: None)
    env = {"SUPERLITE_CLAUDE_PROFILE_BIN": str(profile(tmp_path, 40))}
    assert backlog_cap.lead_cap({"batches": []}, tmp_path, env=env) == (
        2, "cap: 2 (fixed cap 2: machine.json names no room command; accounts ok)")


def test_lead_cap_room_held(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_LEAD_CAP_LIVE", "1")
    s = room_script(tmp_path, 'print(\'{"room": 12, "unit": "cores"}\')')
    machine(tmp_path, monkeypatch, {"room": [str(s)], "leads_per_repo": 8})
    monkeypatch.setattr(backlog_cap, "live_leads", lambda: None)
    env = {"SUPERLITE_CLAUDE_PROFILE_BIN": str(profile(tmp_path, 40))}
    data = {"batches": [{"id": "B1", "state": "running"}]}
    assert backlog_cap.lead_cap(data, tmp_path, held=1, env=env) == (
        7, "cap: 7 (= 1 running + 6; room 12 cores, 2 per lead; accounts ok; 1 held by overlap)")


def test_lead_cap_invalid_note_in_line(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_LEAD_CAP_LIVE", "1")
    machine(tmp_path, monkeypatch, {"lead_units": 0})
    monkeypatch.setattr(backlog_cap, "live_leads", lambda: None)
    env = {"SUPERLITE_CLAUDE_PROFILE_BIN": str(profile(tmp_path, 40))}
    _, line = backlog_cap.lead_cap({"batches": []}, tmp_path, env=env)
    assert line.endswith("; machine.json lead_units invalid, default 2)")


def test_lead_cap_live_off_reads_nothing(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("a live read ran")
    monkeypatch.setenv("SUPERLITE_LEAD_CAP_LIVE", "0")
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(backlog_cap, "account_state", boom)
    monkeypatch.setattr(backlog_cap, "live_leads", boom)
    assert backlog_cap.lead_cap({"batches": []}, tmp_path) == (
        2, "cap: 2 (fixed cap 2: machine.json names no room command; accounts unknown (no usage data))")


def test_decide_shows_invalid_notes():
    _, line = backlog_cap.decide(0, None, "x", {**D, "_invalid": ["machine.json a invalid, default 1", "machine.json b invalid, default 2"]}, None, OK, 0)
    assert line.endswith("; machine.json a invalid, default 1; machine.json b invalid, default 2)")


# --- backlog_cap_round_761 ------------------------------------------------------------------------------------------

@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("SUPERLITE_LEAD_CAP_LIVE", "0")
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)


def loop(bk, monkeypatch, caps, rounds=2):
    """cmd_run with cmd_start recording a.cap; _round is non-urgent until the last round."""
    got, calls = [], []
    monkeypatch.setattr(backlog_run, "cmd_start", lambda a: got.append(a.cap) or 0)
    seq = iter([["B9 shipped x"]] * (rounds - 1) + [["B9 parked: x"]])
    monkeypatch.setattr(backlog_run, "_round", lambda *a: next(seq))
    if caps is not None:
        it = iter(caps)
        monkeypatch.setattr(backlog_cap, "start_cap", lambda *a, **k: calls.append(a) or next(it))
    return got, calls


@pytest.mark.usefixtures("env")
def test_start_cap_fixed(bk_cap_round):
    assert backlog_cap.start_cap(bk_cap_round.root) == (2, "cap: 2 (fixed cap 2: machine.json names no room command; accounts unknown (no usage data))")


@pytest.mark.usefixtures("env")
def test_start_cap_tier(bk_cap_round, monkeypatch):
    from superlite.core import run_config
    seen = []
    monkeypatch.setattr(backlog_cap, "lead_cap", lambda data, root, **k: seen.append(k) or (1, "x"))
    backlog_cap.start_cap(bk_cap_round.root, model="sonnet")
    assert seen[-1]["tier"] == "sonnet"
    def boom(*a, **k):
        raise RuntimeError("no config")
    monkeypatch.setattr(run_config, "resolve", boom)
    backlog_cap.start_cap(bk_cap_round.root)
    assert seen[-1]["tier"] is None


@pytest.mark.usefixtures("env")
def test_run_rereads_cap_each_round(bk_cap_round, capsys, clock, monkeypatch):
    put(bk_cap_round, b("B1", ["a.py"]))
    got, _ = loop(bk_cap_round, monkeypatch, [(1, "cap: 1 (a)"), (2, "cap: 2 (b)")])
    rc, out = run(capsys, "run", "--timeout", "60", "--poll", "0")
    assert got == [1, 2] and out.count("cap: 1 (a)") == 1 and out.count("cap: 2 (b)") == 1


@pytest.mark.usefixtures("env")
def test_run_same_cap_prints_once(bk_cap_round, capsys, clock, monkeypatch):
    put(bk_cap_round, b("B1", ["a.py"]))
    got, _ = loop(bk_cap_round, monkeypatch, [(2, "cap: 2 (a)"), (2, "cap: 2 (b)")])
    rc, out = run(capsys, "run", "--timeout", "60", "--poll", "0")
    assert got == [2, 2] and len([x for x in out.splitlines() if x.startswith("cap: 2")]) == 1


@pytest.mark.usefixtures("env")
def test_run_explicit_cap_skips_reading(bk_cap_round, capsys, clock, monkeypatch):
    put(bk_cap_round, b("B1", ["a.py"]))
    got, calls = loop(bk_cap_round, monkeypatch, [])
    run(capsys, "run", "--cap", "3", "--timeout", "60", "--poll", "0")
    assert got == [3, 3] and calls == []


@pytest.mark.usefixtures("env")
def test_run_no_planned_skips_reading(bk_cap_round, capsys, clock, monkeypatch):
    put(bk_cap_round, b("B1", ["a.py"], "shipped"))
    got, calls = loop(bk_cap_round, monkeypatch, [])
    run(capsys, "run", "--timeout", "60", "--poll", "0")
    assert calls == [] and got[0] == backlog_cap.FIXED_CAP


@pytest.mark.usefixtures("env")
def test_run_route_passes_no_cap(bk_cap_round, capsys, monkeypatch):
    from superlite.backlog import cli as backlog
    seen = []
    monkeypatch.setattr(backlog_base, "_root", lambda: bk_cap_round.root)
    monkeypatch.setattr(backlog_run, "main", lambda argv=None: seen.append(list(argv)) or 0)
    assert backlog.main(["run"]) == 0 and seen == [["run"]]
    assert "cap:" not in capsys.readouterr().out
    backlog.main(["start"])
    assert "--cap" in seen[-1]


@pytest.mark.usefixtures("env")
def test_cap_default_none(monkeypatch):
    seen = []
    monkeypatch.setattr(backlog_run, "cmd_start", lambda a: seen.append(a) or 0)
    monkeypatch.setattr(backlog_run, "cmd_run", lambda a: seen.append(a) or 0)
    backlog_run.main(["start"]); backlog_run.main(["run"])
    assert [a.cap for a in seen] == [None, None]
    assert "[--cap N]" in backlog_run.__doc__ and "--cap 2" not in backlog_run.__doc__


@pytest.mark.usefixtures("env")
def test_cmd_start_reads_cap_when_none(bk_cap_round, capsys, monkeypatch):
    put(bk_cap_round, b("B1", ["a.py"]))
    monkeypatch.setattr(backlog_cap, "start_cap", lambda *a, **k: (1, "cap: 1 (z)"))
    picked = []
    monkeypatch.setattr(backlog_run, "_pick", lambda data, bids, cap, live: picked.append(cap) or ([], []))
    run(capsys, "start")
    assert picked == [1]
    backlog_run.main(["start"])
    assert "cap: 1 (z)" in capsys.readouterr().out


# --- backlog_fit ----------------------------------------------------------------------------------------------------

REC = " (Recommended)"


def q(header="API", labels=("Keep (Recommended)", "Drop"), desc="d", question="Which store?"):
    return {"questions": [{"question": question, "header": header,
                           "options": [{"label": lb, "description": desc} for lb in labels]}]}


def prop(*decisions):
    return {"batches": [{"id": "B1", "topic": "t", "issues": [1], "files": ["a.py"], "depends": [], "decisions": list(decisions)}]}


def first(p):
    return p["batches"][0]["decisions"][0]["questions"][0]


def test_long_header_and_label_are_cut_and_the_proposal_passes():
    p = prop(q(header="Dependencies!", labels=("x" * 72 + REC, "Drop")))
    assert backlog_checks.fit_proposal(p) == ['"Which store?" header: 13 -> 12 characters', '"Which store?" option 1 label: 86 -> 60 characters']
    assert first(p)["header"] == "Dependencies" and first(p)["options"][0]["label"] == "x" * 46 + REC
    batches, errs = backlog_checks.check_proposal(p, {1})
    assert errs == [] and batches[0]["decisions"][0]["questions"][0]["header"] == "Dependencies"


def test_cut_drops_trailing_spaces_and_a_plain_label_keeps_its_start():
    p = prop(q(header="Ship it now please", labels=("a" * 59 + " tail", "Drop")))
    assert len(backlog_checks.fit_proposal(p)) == 2
    assert first(p)["header"] == "Ship it now" and first(p)["options"][0]["label"] == "a" * 59


def test_the_note_reports_the_real_length_after_trailing_spaces_are_dropped():
    p = prop(q(header="Ship it now please", labels=("a" * 59 + " tail", "Drop")))
    assert backlog_checks.fit_proposal(p) == ['"Which store?" header: 18 -> 11 characters', '"Which store?" option 1 label: 64 -> 59 characters']


def test_long_descriptions_are_cut_to_200():
    p = prop(q(desc="y" * 250))
    assert backlog_checks.fit_proposal(p) == ['"Which store?" option 1 description: 250 -> 200 characters',
                                  '"Which store?" option 2 description: 250 -> 200 characters']
    assert [len(o["description"]) for o in first(p)["options"]] == [200, 200]


def test_texts_within_limits_are_untouched():
    args = dict(header="x" * 12, labels=("y" * 60, "Drop"), desc="z" * 200)
    p = prop(q(**args))
    assert backlog_checks.fit_proposal(p) == [] and p == prop(q(**args))


def test_a_bare_question_decision_is_fitted_in_place():
    bare = q(header="Dependencies!")["questions"][0]
    p = prop(bare)
    assert backlog_checks.fit_proposal(p) == ['"Which store?" header: 13 -> 12 characters'] and bare["header"] == "Dependencies"
    assert p["batches"][0]["decisions"][0] is bare


def test_every_other_error_is_left_for_check_proposal():
    bad = {"question": "", "header": "", "options": [{"label": "", "description": "d"}, {"label": "a\x1b", "description": "d"}]}
    p = prop({"questions": [bad]})
    assert backlog_checks.fit_proposal(p) == []
    assert {"B1 decision 1: q1 question: 1 to 300 characters", "B1 decision 1: q1 header: 1 to 12 characters",
            "B1 decision 1: q1 options label: label 1 to 60 characters",
            "B1 decision 1: q1 options label: control character"} <= set(backlog_checks.check_proposal(p, {1})[1])


def test_a_cut_that_makes_two_labels_equal_still_rejects():
    p = prop(q(labels=("z" * 70, "z" * 65)))
    assert len(backlog_checks.fit_proposal(p)) == 2
    assert "B1 decision 1: q1 options: duplicate label " + "z" * 60 in backlog_checks.check_proposal(p, {1})[1]


def test_a_cut_that_would_leave_nothing_is_not_made():
    p = prop(q(header=" " * 13))
    assert backlog_checks.fit_proposal(p) == [] and first(p)["header"] == " " * 13


def test_the_note_names_the_question_without_control_characters():
    p = prop(q(header="Dependencies!", question="Pick\x1b[2J\n one?" + "!" * 100))
    assert backlog_checks.fit_proposal(p) == ['"Pick [2J one?' + "!" * 47 + '" header: 13 -> 12 characters']


def test_a_question_that_is_not_text_is_named_by_a_question_mark():
    p = prop(q(header="Dependencies!", question=5))
    assert backlog_checks.fit_proposal(p) == ['"?" header: 13 -> 12 characters']


@pytest.mark.parametrize("obj", [None, [], {"batches": "x"},
                                 {"batches": [None, {"id": 3, "decisions": "x"},
                                              {"decisions": [None, 5, {"questions": "x"},
                                                             {"questions": [None, {"options": "x"},
                                                                            {"header": 5, "options": [None, {"label": 7, "description": None}]}]}]}]}])
def test_malformed_shapes_are_skipped(obj):
    assert backlog_checks.fit_proposal(obj) == []


def test_deeply_nested_unknown_keys_are_never_walked():
    deep = cur = {}
    for _ in range(5000):
        cur["x"] = {}
        cur = cur["x"]
    p = prop({**q(header="Dependencies!"), "extra": deep})
    p["batches"][0]["extra"] = deep
    first(p)["options"][0]["evil"] = deep
    assert backlog_checks.fit_proposal(p) == ['"Which store?" header: 13 -> 12 characters']


# --- backlog_fit_cli ------------------------------------------------------------------------------------------------

LONG = {"questions": [{"question": "Which store?", "header": "Dependencies!",
                       "options": [{"label": "x" * 72 + REC, "description": "a"}, {"label": "Drop", "description": "b"}]}]}
NOTES = ['"Which store?" header: 13 -> 12 characters', '"Which store?" option 1 label: 86 -> 60 characters']


def test_plan_shortens_a_long_header_and_label_and_says_so(bk, capsys):
    bk.batches = [{**BATCH, "decisions": [LONG]}]
    rc, out = cli(capsys, "plan")
    e = load(bk)["batches"][0]["decisions"][0]["questions"][0]
    assert rc == 0 and "B1 | #1 #2 | planned" in out
    assert e["header"] == "Dependencies" and e["options"][0]["label"] == "x" * 46 + REC
    assert out.endswith("".join(f"shortened: {n}\n" for n in NOTES))


def test_a_rejected_proposal_is_kept_shortened_and_names_the_cuts(bk, capsys):
    bk.batches = [{**BATCH, "issues": [9], "decisions": [LONG]}]
    rc, out = cli(capsys, "plan")
    kept = json.loads((bk.sd / "backlog-proposal.json").read_text())
    assert rc == 3 and "BLOCKED: proposal rejected" in out and "B1: unknown issue #9" in out
    assert out.endswith("".join(f"shortened: {n}\n" for n in NOTES))
    assert kept["batches"][0]["decisions"][0]["questions"][0]["header"] == "Dependencies"


def test_more_than_five_cuts_print_five_and_a_count(bk, monkeypatch, capsys):
    notes = [f'"Q" option {n} description: 201 -> 200 characters' for n in range(1, 8)]
    monkeypatch.setattr(backlog_checks, "fit_proposal", lambda obj: list(notes))
    rc, out = cli(capsys, "plan")
    assert rc == 0 and out.count('shortened: "Q"') == 5 and out.endswith("shortened: 2 more\n")


def test_nothing_to_cut_prints_no_shortened_line(bk, capsys):
    rc, out = cli(capsys, "plan")
    assert rc == 0 and "shortened" not in out


# --- backlog_gone_996 -----------------------------------------------------------------------------------------------
# The fleet 'panes are gone' notice asks the worker's own machine and skips reported workers (#996).

def text_calls(bk):
    return [c for c in bk.calls if c[0] == "text"]


def test_holds_task_examples():
    assert backlog_run._holds_task({"state": "busy", "task": "T3", "sent": 7, "collected": 0}) is True
    assert backlog_run._holds_task({"state": "busy", "task": "T3", "sent": 7, "collected": 7}) is False
    assert backlog_run._holds_task({"state": "blocked", "task": None}) is False
    assert backlog_run._holds_task({"state": "ready", "task": None, "last_task": "T2"}) is False
    assert backlog_run._holds_task({"state": "busy", "task": "T3"}) is True
    assert backlog_run._holds_task({"state": "blocked", "task": "T4", "sent": 9, "collected": 3}) is True
    assert backlog_run._holds_task({"state": "stopped", "task": "T5", "sent": 1}) is False


def test_live_remote_worker_is_not_named(bk_cap_round, capsys, monkeypatch):
    wt = running(bk_cap_round); bk_cap_round.states["sl-m-W1"] = "working"
    fleet_of(bk_cap_round, wt, W2=dict(REMOTE))
    seen = fake_listing(monkeypatch, {"sl-r-w2": "working"})
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    later(monkeypatch)
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    assert get(bk_cap_round, "B1").get("gone_seen", {}) == {} and not text_calls(bk_cap_round)
    assert seen and all(s == (wt / ".superlite", False) for s in seen)


def test_remote_worker_missing_on_its_machine_is_named(bk_cap_round, capsys, monkeypatch):
    wt = running(bk_cap_round); bk_cap_round.states.update({"sl-m-W1": "working", "sl-r-w2": "working"})
    fleet_of(bk_cap_round, wt, W2=dict(REMOTE))
    fake_listing(monkeypatch, {})
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    assert get(bk_cap_round, "B1")["gone_seen"] == {"W2": 5000}
    later(monkeypatch)
    assert run(capsys, "wait", "--timeout", "0") == (0, "B1 worker panes gone: W2; lead W1 told\n"
                                                        "placement: m1 skipped for 10 min: panes of W2 vanished before their reports\n")


def test_unreachable_machine_never_names_its_worker(bk_cap_round, capsys, monkeypatch):
    wt = running(bk_cap_round, gone_seen={"W2": 0}); bk_cap_round.states["sl-m-W1"] = "working"
    fleet_of(bk_cap_round, wt, W2=dict(REMOTE))
    fake_listing(monkeypatch, {"sl-r-w2": None})
    later(monkeypatch)
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    assert get(bk_cap_round, "B1").get("gone_seen", {}) == {}


def test_reported_worker_is_never_named(bk_cap_round, capsys, monkeypatch):
    wt = running(bk_cap_round, gone_seen={"W2": 0, "W6": 0}); bk_cap_round.states["sl-m-W1"] = "working"
    fleet_of(bk_cap_round, wt, W2={"name": "sl-l-w2", "state": "busy", "task": "T1", "sent": 4, "collected": 4},
             W6={"name": "sl-r-w6", "state": "busy", "task": "T6", "sent": 5, "collected": 5, "machine": "m1"})
    seen = fake_listing(monkeypatch, {})
    later(monkeypatch)
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    assert get(bk_cap_round, "B1").get("gone_seen", {}) == {} and seen == []


def test_ready_and_spawn_blocked_workers_are_never_named(bk_cap_round, capsys, monkeypatch):
    wt = running(bk_cap_round); bk_cap_round.states["sl-m-W1"] = "working"
    fleet_of(bk_cap_round, wt, W7={"name": "sl-l-w7", "state": "ready", "last_task": "T2"}, W8={"name": "sl-l-w8", "state": "blocked"})
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    later(monkeypatch)
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    assert get(bk_cap_round, "B1").get("gone_seen", {}) == {}


def test_blocked_worker_with_a_task_is_named(bk_cap_round, capsys, monkeypatch):
    wt = running(bk_cap_round); bk_cap_round.states["sl-m-W1"] = "working"
    fleet_of(bk_cap_round, wt, W3={"name": "sl-l-w3", "state": "blocked", "task": "T3", "sent": 2})
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    assert get(bk_cap_round, "B1")["gone_seen"] == {"W3": 5000}
    later(monkeypatch)
    assert run(capsys, "wait", "--timeout", "0") == (0, "B1 worker panes gone: W3; lead W1 told\n")


def test_no_remote_listing_without_a_remote_candidate(bk_cap_round, capsys, monkeypatch):
    wt = running(bk_cap_round); bk_cap_round.states["sl-m-W1"] = "working"
    fleet_of(bk_cap_round, wt, W2={"name": "sl-l-w2", "state": "busy", "task": "T2", "sent": 1},
             W6={"name": "sl-r-w6", "state": "stopped", "task": "T6", "sent": 1, "machine": "m1"})
    def boom(sd, sync=True):
        raise AssertionError("remote listing without a remote candidate")
    monkeypatch.setitem(sys.modules, "superlite.fleet.remote_worker", types.SimpleNamespace(states=boom))
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    assert get(bk_cap_round, "B1")["gone_seen"] == {"W2": 5000}


def test_states_without_sync_lists_and_never_syncs(fleet_remote_worker_world, monkeypatch):
    started(fleet_remote_worker_world)
    name = record(fleet_remote_worker_world)["name"]; fleet_remote_worker_world.fh.agent_map = {name: "done"}
    d = json.loads((fleet_remote_worker_world.sd / "fleet.json").read_text()); d["workers"]["W1"]["state"] = "busy"
    (fleet_remote_worker_world.sd / "fleet.json").write_text(json.dumps(d))
    seen = []
    monkeypatch.setattr(fleet_remote, "sync", lambda sd, wid: seen.append(wid) or 0)
    assert fleet_remote_worker.states(fleet_remote_worker_world.sd, sync=False) == {name: "done"} and seen == []
    fleet_remote_worker.states(fleet_remote_worker_world.sd); assert seen == ["W1"]


# --- backlog_gone_skip_1292 -----------------------------------------------------------------------------------------
# A machine whose worker panes vanished is skipped by placement (#1292).

def test_skip_gone_writes_and_returns(tmp_path):
    line = fleet_placement.skip_gone(tmp_path, "m1", ["W3", "W4"], now=1.0)
    assert line == "placement: m1 skipped for 10 min: panes of W3 W4 vanished before their reports"
    assert json.loads((tmp_path / "room-skip.json").read_text()) == {"m1": {"until": 601.0, "why": "panes of W3 W4 vanished"}}


def test_remote_gone_skips_machine_once(bk_cap_round, capsys, monkeypatch):
    wt = running(bk_cap_round); bk_cap_round.states.update({"sl-m-W1": "working", "sl-r-w2": "working"})
    fleet_of(bk_cap_round, wt, W2=dict(REMOTE))
    fake_listing(monkeypatch, {})
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    later(monkeypatch)
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert rc == 0 and "B1 worker panes gone: W2; lead W1 told" in out
    assert "placement: m1 skipped for 10 min: panes of W2 vanished before their reports" in out
    sk = json.loads((wt / ".superlite" / "room-skip.json").read_text())
    assert sk["m1"]["why"] == "panes of W2 vanished"
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert "placement:" not in out


def test_local_gone_and_unreachable_write_no_skip(bk_cap_round, capsys, monkeypatch):
    wt = running(bk_cap_round); bk_cap_round.states["sl-m-W1"] = "working"
    fleet_of(bk_cap_round, wt, W2={"name": "sl-l-w2", "state": "busy", "task": "T1", "sent": 3})
    run(capsys, "wait", "--timeout", "0"); later(monkeypatch)
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert "worker panes gone: W2" in out and "placement:" not in out
    assert not (wt / ".superlite" / "room-skip.json").exists()
    wt2 = running(bk_cap_round, gone_seen={"W2": 0}); fleet_of(bk_cap_round, wt2, W2=dict(REMOTE))
    fake_listing(monkeypatch, {"sl-r-w2": None})
    run(capsys, "wait", "--timeout", "0")
    assert not (wt2 / ".superlite" / "room-skip.json").exists()


# --- backlog_limit_pause_1692 ---------------------------------------------------------------------------------------
# #1692: a lead that stopped on a usage limit pauses its batch until the reset, then gets a resume message.

LIMIT = "You've hit your 5-hour limit, resets 2:20pm"


@pytest.fixture
def _env(monkeypatch, tmp_path):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))


def limited(bk, account="c3@mxn", text=LIMIT):
    running(bk)
    if account:
        bk.fleets[str(bk.sd)] = {"workers": {"W1": {"account": account}}}
    bk.stops["W1"] = {"t": 2000, "last": text}


def sends(bk):
    return [c for c in bk.calls if c[0] in ("text", "stop")]


@pytest.mark.usefixtures("_env")
def test_limit_stop_pauses_not_parks(bk_cap_round, capsys):
    limited(bk_cap_round)
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert "B1 paused:" in out
    x = get(bk_cap_round, "B1")
    assert x["state"] == "running" and not x.get("reprompted")
    assert x["limited_until"] == usage_limits.limit_until(LIMIT, 2000) and x["limited_account"] == "c3"
    assert "c3" in usage_limits.active(5000)
    assert sends(bk_cap_round) == []


@pytest.mark.usefixtures("_env")
def test_paused_batch_waits_before_reset(bk_cap_round, capsys):
    limited(bk_cap_round)
    run(capsys, "wait", "--timeout", "0")
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert "B1" not in out and sends(bk_cap_round) == []


@pytest.mark.usefixtures("_env")
def test_resume_after_reset(bk_cap_round, capsys, monkeypatch):
    limited(bk_cap_round)
    run(capsys, "wait", "--timeout", "0")
    until = get(bk_cap_round, "B1")["limited_until"]
    monkeypatch.setattr(br, "_now_ms", lambda: until + br.RESUME_MS)
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert f"B1 resumed: usage limit of c3 reset at {usage_limits.clock(until)}" in out
    x = get(bk_cap_round, "B1")
    assert "limited_until" not in x and "limited_account" not in x and x["since"] == until + br.RESUME_MS
    t = [c for c in bk_cap_round.calls if c[0] == "text"]
    assert len(t) == 1 and t[0][1][:2] == ["send", "W1"] and t[0][1][3].startswith(br.LIMIT_RESUME[:40])


@pytest.mark.usefixtures("_env")
def test_resume_send_fails_parks(bk_cap_round, capsys, monkeypatch):
    limited(bk_cap_round)
    run(capsys, "wait", "--timeout", "0")
    until = get(bk_cap_round, "B1")["limited_until"]
    monkeypatch.setattr(br, "_now_ms", lambda: until + br.RESUME_MS)
    monkeypatch.setattr(__import__("sys").modules["superlite.fleet.io"], "main", lambda argv: 1)
    run(capsys, "wait", "--timeout", "0")
    x = get(bk_cap_round, "B1")
    assert x["state"] == "parked" and x["reason"].startswith("usage limit reset: resume not delivered")
    assert "limited_until" not in x


@pytest.mark.usefixtures("_env")
def test_unknown_account_still_pauses(bk_cap_round, capsys):
    limited(bk_cap_round, account=None)
    rc, out = run(capsys, "wait", "--timeout", "0")
    x = get(bk_cap_round, "B1")
    assert "B1 paused:" in out and "account unknown" in out
    assert x["state"] == "running" and "limited_account" not in x and x["limited_until"]
    assert usage_limits.active(5000) == {}


@pytest.mark.usefixtures("_env")
def test_quoted_limit_parks_by_status(bk_cap_round, capsys):
    limited(bk_cap_round, text="Status: BLOCKED x\nYou've hit your limit, resets 2pm")
    rc, out = run(capsys, "wait", "--timeout", "0")
    x = get(bk_cap_round, "B1")
    assert x["state"] == "parked" and "limited_until" not in x and "paused" not in out


@pytest.mark.usefixtures("_env")
def test_new_limit_after_resume_pauses_again(bk_cap_round, capsys, monkeypatch):
    limited(bk_cap_round)
    run(capsys, "wait", "--timeout", "0")
    until = get(bk_cap_round, "B1")["limited_until"]
    now = until + br.RESUME_MS
    monkeypatch.setattr(br, "_now_ms", lambda: now)
    run(capsys, "wait", "--timeout", "0")
    bk_cap_round.stops["W1"] = {"t": now + 10, "last": "You've hit your 5-hour limit, resets 9pm"}
    monkeypatch.setattr(br, "_now_ms", lambda: now + 20)
    rc, out = run(capsys, "wait", "--timeout", "0")
    x = get(bk_cap_round, "B1")
    assert "B1 paused:" in out and x["limited_until"] == usage_limits.limit_until(bk_cap_round.stops["W1"]["last"], now + 10)


@pytest.mark.usefixtures("_env")
def test_park_clears_limit_keys(bk_cap_round, capsys):
    running(bk_cap_round, limited_until=123, limited_account="c3")
    out = []
    br._park(bs.path(bk_cap_round.root), bk_cap_round.sd, "o/r", get(bk_cap_round, "B1"), "r", out)
    x = get(bk_cap_round, "B1")
    assert x["state"] == "parked" and "limited_until" not in x and "limited_account" not in x


@pytest.mark.usefixtures("_env")
def test_background_limit_stop_passes_the_gate(bk_cap_round, capsys):
    limited(bk_cap_round)
    bk_cap_round.stops["W1"] = {"t": 2000, "last": LIMIT, "bg": True}
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert "B1 paused:" in out and get(bk_cap_round, "B1")["limited_until"]


@pytest.mark.usefixtures("_env")
def test_report_with_status_after_limit_quote_parks(bk_cap_round, capsys, monkeypatch):
    limited(bk_cap_round, text="You have hit your limit, resets 2pm ...")
    bk_cap_round.stops["W1"]["transcript"] = "t.jsonl"
    monkeypatch.setattr(__import__("sys").modules["superlite.fleet.io"], "report_text", lambda t: "You have hit your limit, resets 2pm\nmore\nStatus: BLOCKED x", raising=False)
    rc, out = run(capsys, "wait", "--timeout", "0")
    x = get(bk_cap_round, "B1")
    assert x["state"] == "parked" and "limited_until" not in x and "paused" not in out


@pytest.mark.usefixtures("_env")
def test_no_headroom_refusal_retries_only_under_a_limit():
    other = "BLOCKED: B1 lead did not start; B1 keeps its state, rerun it"
    headroom = f"BLOCKED: B1 lead did not start{br.NO_HEADROOM}B1 keeps its state, rerun it"
    for line in ("BLOCKED: no account with headroom", other, headroom):
        assert not br.retry_refusal(line)
    usage_limits.mark("c3", 10 ** 15)
    for line in ("BLOCKED: no account with headroom", headroom):
        assert br.retry_refusal(line)
    assert not br.retry_refusal(other)
    assert not br.retry_refusal("BLOCKED: B1 not started: run config: x")


def spawn_fails(monkeypatch, lines):
    import sys

    def boom(*a, **k):
        for x in lines:
            print(x)
        raise SystemExit(3)
    monkeypatch.setattr(sys.modules["superlite.fleet.lead"], "spawn_lead", boom)


@pytest.mark.usefixtures("_env")
def test_start_names_a_headroom_failure(bk_cap_round, capsys, monkeypatch):
    from backlog_fixtures import batch as b
    from helpers.backlog import put
    put(bk_cap_round, b("B2", ["b.py"]))
    spawn_fails(monkeypatch, ["BLOCKED: no account with headroom"])
    out = run(capsys, "start", "B2", "--cap", "2")[1]
    assert f"BLOCKED: B2 lead did not start{br.NO_HEADROOM}B2 keeps its state" in out


@pytest.mark.usefixtures("_env")
def test_other_start_failure_is_fatal_under_a_limit(bk_cap_round, capsys, monkeypatch, clock):
    from backlog_fixtures import batch as b
    from helpers.backlog import put
    put(bk_cap_round, b("B2", ["b.py"]))
    usage_limits.mark("c3", 10 ** 15)
    spawn_fails(monkeypatch, [])
    rc, out = run(capsys, "run", "--cap", "2", "--timeout", "60", "--poll", "0")
    assert rc == 2 and "B2 lead did not start; B2 keeps its state" in out


@pytest.mark.usefixtures("_env")
def test_start_clears_stale_limit_and_bg_keys(bk_cap_round, capsys):
    from backlog_fixtures import batch as b
    from helpers.backlog import put
    put(bk_cap_round, b("B2", ["b.py"], limited_until=123, limited_account="c3", bg_at_park=["npm run dev"]))
    rc, out = run(capsys, "start", "B2", "--cap", "2")
    x = get(bk_cap_round, "B2")
    assert x["state"] == "running" and not {"limited_until", "limited_account", "bg_at_park"} & set(x)


@pytest.mark.usefixtures("_env")
def test_lead_profile_marks_both_names(bk_cap_round, capsys, monkeypatch):
    monkeypatch.setattr(usage_limits, "_now", lambda: 5000)
    running(bk_cap_round)
    bk_cap_round.fleets[str(bk_cap_round.sd)] = {"workers": {"W1": {"account": "current", "profile": "claude3"}}}
    bk_cap_round.stops["W1"] = {"t": 2000, "last": LIMIT}
    run(capsys, "wait", "--timeout", "0")
    assert {"current", "claude3"} <= set(usage_limits.active(5000))
    assert get(bk_cap_round, "B1")["limited_account"] == "current"


@pytest.mark.usefixtures("_env")
def test_lead_record_without_profile_marks_only_the_account(bk_cap_round, capsys):
    limited(bk_cap_round, account="current")
    run(capsys, "wait", "--timeout", "0")
    assert set(usage_limits.active(5000)) == {"current"}


@pytest.mark.usefixtures("_env")
@pytest.mark.skipif(REAL, reason="the in-process fake herdr")
def test_spawn_lead_stores_the_profile(world, tmp_path, monkeypatch):
    import json
    from superlite.fleet import cli as fleet
    from superlite.fleet import lead as fleet_lead
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(fleet_panes, "choose_account", lambda *a, **kw: ("current", "/u/.claude", "claude3"))
    wt = tmp_path / "wt"
    wt.mkdir()
    fleet.main(["on"])
    fleet_lead.spawn_lead(world.sd, wt, "opus", env={"HOME": "/u"}, rc=fleet_lead.run_config.resolve())
    w = json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]
    assert (w["account"], w["profile"]) == ("current", "claude3")


@pytest.mark.usefixtures("_env")
def test_self_park_with_empty_capture_drops_old_bg_key(bk_cap_round, capsys, monkeypatch):
    from backlog_fixtures import batch as b
    from helpers.backlog import put
    wt = bk_cap_round.root / ".claude" / "worktrees" / "superlite-b1-t"
    (wt / ".superlite").mkdir(parents=True, exist_ok=True)
    put(bk_cap_round, b("B1", ["a.py"], "parked", reason="stuck", lead="W1", agent="sl-m-W1", worktree=str(wt), bg_at_park=["old cmd"]))
    bk_cap_round.states["sl-m-W1"] = "working"
    monkeypatch.setattr(br, "_bg_at_park", lambda sd, lead: [])
    run(capsys, "wait", "--timeout", "0")
    assert "bg_at_park" not in get(bk_cap_round, "B1")


@pytest.mark.usefixtures("_env")
@pytest.mark.parametrize("cmd, layer", [
    ("python3  scripts/test_layers.py  stamp   evals --ruling 'x'", "evals"),
    ("python3 scripts/test_layers.py stamp evals", "evals"),
    ("python scripts/test_layers.py stamp tui --red a --ruling x", "tui"),
    ("python3 scripts/test_layers.py stamp headless --red 'a b' --ruling 'x y'", "headless"),
    ("bash -c 'python3 scripts/test_layers.py stamp unit'", None),
    ("python3 scripts/test_layers.py stamp evals; rm -rf x", None),
    ("python3 scripts/test_layers.py run unit", None),
    ("python3 scripts/test_layers.py stamp 'unterminated", None),
])
def test_stamp_layer_parses_the_command_as_argv(cmd, layer):
    assert br.stamp_layer({}, "Wait", {"runs": "main", "command": cmd}) == layer


@pytest.mark.usefixtures("_env")
def test_recommended_stamp_option_stamps():
    q = {"question": "Evals red", "options": [{"label": "Main stamps evals by ruling (Recommended)"}, {"label": "Wait"}]}
    assert br.stamp_layer(q, "Main stamps evals by ruling", None) == "evals"


# --- backlog_machine_560 --------------------------------------------------------------------------------------------
# #560: backlog start gates each lead on the machine limit and registers it; wait names machine-caused parks.

@pytest.fixture
def ml(monkeypatch):
    ns = types.SimpleNamespace(gates=[], busy=set())

    def gate(what, wait_s, over=False, poll_s=10.0):
        ns.gates.append((what, wait_s, over))
        return "machine busy after 0 s: memory 10% free, floor 15% (23 agents, about 0.7 GB each)" if what.split()[-1] in ns.busy else None
    ns.gate = gate
    monkeypatch.setitem(sys.modules, "superlite.core.machine_load", ns)
    return ns


def test_start_gates_each_lead(bk_cap_round, ml, capsys):
    put(bk_cap_round, b("B7", ["a.py"]), b("B8", ["b.py"]))
    ml.busy = {"B8"}
    rc, out = run(capsys, "start", "B7", "B8", "--cap", "8")
    assert rc == 2
    assert "BLOCKED: B8 not started: machine busy after 0 s: memory 10% free, floor 15% (23 agents, about 0.7 GB each); rerun sl backlog start B8, or --over-limit" in out
    assert (get(bk_cap_round, "B7")["state"], get(bk_cap_round, "B8")["state"]) == ("running", "planned")
    assert [g[0] for g in ml.gates] == ["backlog start B7", "backlog start B8"]
    assert not any(c[0] == "spawn" and "b8" in c[1] for c in bk_cap_round.calls)


def test_over_limit_and_wait_budget(bk_cap_round, ml, capsys):
    put(bk_cap_round, b("B1", ["a.py"]))
    run(capsys, "start", "B1", "--over-limit", "--machine-wait", "40")
    what, wait_s, over = ml.gates[0]
    assert over is True and 0 < wait_s <= 40
    put(bk_cap_round, b("B2", ["a.py"]))
    ml.gates.clear()
    run(capsys, "start", "B2")
    assert ml.gates[0][1] <= 100 and ml.gates[0][1] > 90 and ml.gates[0][2] is False


@pytest.mark.parametrize("reason", ["runner offline", "offline runner", "no GUI session", "Login Session gone", "WindowServer died", "RUNNER OFFLINE"])
def test_machine_park_line(reason):
    assert backlog_run.machine_park_line([f"B3 parked: {reason}"]).startswith("machine: ")


def test_machine_park_line_text():
    got = backlog_run.machine_park_line(["B3 parked: PR not merged: runner offline", "B5 parked: runner offline", "B6 shipped pr=12"])
    assert got == "machine: runner offline parks B3, B5; fix the machine first, then sl backlog start B3 B5"
    assert backlog_run.machine_park_line(["B3 parked: tests red"]) is None


def test_round_prepends_machine_line(bk_cap_round, ml, capsys, monkeypatch):
    put(bk_cap_round, b("B3", ["a.py"], "running"))
    monkeypatch.setattr(backlog_run, "_round", lambda *a: ["B3 parked: runner offline"])
    rc, out = run(capsys, "wait")
    assert out.splitlines() == ["machine: runner offline parks B3; fix the machine first, then sl backlog start B3",
                                "B3 parked: runner offline"]


# --- backlog_no_second_lead_1047 ------------------------------------------------------------------------------------

SID = "aaaaaaaa-0000-4000-8000-000000000001"


def wt_of(bk, n):
    return bk.root / ".claude" / "worktrees" / f"superlite-b{n}-t"


def fake_alive(monkeypatch, alive):
    monkeypatch.setattr(orchestrator, "alive_owner", lambda sd: alive.get(Path(sd).parent.name), raising=False)


def test_start_refuses_a_batch_whose_lead_still_runs_1047(bk_cap_round, capsys, monkeypatch):
    wt = wt_of(bk_cap_round, 1)
    put(bk_cap_round, b("B1", ["a.py"], "parked", reason="x", worktree=str(wt)))
    fake_alive(monkeypatch, {wt.name: (SID, 4242)})
    rc, out = run(capsys, "start", "B1")
    assert rc == 2
    assert out.splitlines()[-1] + "\n" == (f"BLOCKED: B1 not started: lead session {SID} is still running (pid 4242) in {wt}; no second lead: sl backlog wait; "
                   f"to restart it, stop that session first, then sl backlog start B1 (if pid 4242 is not that session, delete {wt}/.superlite/session first)\n")
    assert not [c for c in bk_cap_round.calls if c[0] == "spawn"] and not (wt / ".superlite" / "briefs" / "lead.md").exists()
    assert get(bk_cap_round, "B1")["state"] == "parked"


def test_start_spawns_when_the_old_lead_is_gone_1047(bk_cap_round, capsys, monkeypatch):
    wt = wt_of(bk_cap_round, 1)
    put(bk_cap_round, b("B1", ["a.py"], "parked", reason="x", worktree=str(wt)))
    fake_alive(monkeypatch, {})
    assert run(capsys, "start", "B1")[0] == 0
    assert len([c for c in bk_cap_round.calls if c[0] == "spawn"]) == 1 and get(bk_cap_round, "B1")["state"] == "running"


def test_start_refusal_leaves_other_batches_starting_1047(bk_cap_round, capsys, monkeypatch):
    wt = wt_of(bk_cap_round, 1)
    put(bk_cap_round, b("B1", ["a.py"], "parked", reason="x", worktree=str(wt)), b("B2", ["b.py"]))
    fake_alive(monkeypatch, {wt.name: (SID, 4242)})
    rc, out = run(capsys, "start", "B1", "B2")
    assert rc == 2 and "BLOCKED: B1 not started: lead session" in out
    assert get(bk_cap_round, "B1")["state"] == "parked" and get(bk_cap_round, "B2")["state"] == "running"


# --- backlog_start_551 ----------------------------------------------------------------------------------------------
# #551: a lead that does not start blocks only its own batch; the batches named after it still start.

LINE = "BLOCKED: W9 account c3 startup: agent target pane w:p{n} is not an available shell; retried once; retried in a fresh pane after W8"


def flaky(monkeypatch, fail_on):
    mod = sys.modules["superlite.fleet.lead"]; orig, n = mod.spawn_lead, [0]
    def spawn(main_sd, wt, model="opus", env=None, rc=None):
        n[0] += 1
        if n[0] in fail_on:
            print(LINE.format(n=n[0])); raise SystemExit(3)
        return orig(main_sd, wt, model, env, rc)
    monkeypatch.setattr(mod, "spawn_lead", spawn)


def test_a_failed_lead_does_not_stop_the_batches_after_it(bk_cap_round, capsys, monkeypatch):
    put(bk_cap_round, b("B92", ["a.py"]), b("B93", ["b.py"]), b("B94", ["c.py"]))
    flaky(monkeypatch, {2})
    rc, out = run(capsys, "start", "B92", "B93", "B94", "--cap", "8")
    w92, w94 = bk_cap_round.root / ".claude" / "worktrees" / "superlite-b92-t", bk_cap_round.root / ".claude" / "worktrees" / "superlite-b94-t"
    assert rc == 2
    assert out.splitlines() == [f"B92 running lead=W1 worktree={w92}", LINE.format(n=2),
                                "BLOCKED: B93 lead did not start; B93 keeps its state, rerun sl backlog start B93",
                                f"B94 running lead=W2 worktree={w94}"]
    assert [get(bk_cap_round, x)["state"] for x in ("B92", "B93", "B94")] == ["running", "planned", "running"]
    assert get(bk_cap_round, "B93")["lead"] is None
    assert ("send", "W2", "lead.md", "B94") in bk_cap_round.calls and not any(c[0] == "send" and c[-1] == "B93" for c in bk_cap_round.calls)


def test_every_lead_failing_keeps_each_batch_and_exits_2(bk_cap_round, capsys, monkeypatch):
    put(bk_cap_round, b("B1", ["a.py"], "parked", reason="tui red", worktree=str(bk_cap_round.root / ".claude" / "worktrees" / "superlite-b1-t")), b("B2", ["b.py"]))
    flaky(monkeypatch, {1, 2})
    rc, out = run(capsys, "start", "B1", "B2", "--cap", "2")
    assert rc == 2
    assert [x for x in out.splitlines() if not x.startswith("BLOCKED: W9 ")] == [
        "BLOCKED: B1 lead did not start; B1 keeps its state, rerun sl backlog start B1",
        "BLOCKED: B2 lead did not start; B2 keeps its state, rerun sl backlog start B2"]
    assert (get(bk_cap_round, "B1")["state"], get(bk_cap_round, "B1")["reason"], get(bk_cap_round, "B2")["state"]) == ("parked", "tui red", "planned")


# --- backlog_start_arms_673 -----------------------------------------------------------------------------------------

@pytest.fixture
def cfg(bk_cap_round, tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    spawned = []
    real = sys.modules["superlite.fleet.lead"].spawn_lead
    def spy(sd, wt, model="opus", env=None, rc=None):
        spawned.append((wt.name, rc))
        return real(sd, wt, model, env, rc)
    monkeypatch.setattr(sys.modules["superlite.fleet.lead"], "spawn_lead", spy)
    bk_cap_round.spawned = spawned
    def write(configs):
        (bk_cap_round.sd / "run-configs.json").write_text(json.dumps({"configs": configs}))
    bk_cap_round.write = write
    return bk_cap_round


def test_start_lean_config_yields_lean_brief(cfg, capsys, monkeypatch):
    monkeypatch.setitem(sys.modules, "superlite.backlog.brief", backlog_brief)
    cfg.write({"lean1": {"lead": {"text": "lean"}}})
    put(cfg, b("B1", ["a.py"], issues=[7]))
    assert run(capsys, "start", "B1", "--config", "lean1")[0] == 0
    wt = cfg.root / ".claude" / "worktrees" / "superlite-b1-t"
    seen = (wt / ".superlite" / "briefs" / "lead.md").read_text()
    batch = get(cfg, "B1")
    ctx = {"sl": str(backlog_run.HERE / "sl"), "backlog_md": str(backlog_run.HERE.parent / "backlog.md"), "repo": "o/r", "approved": batch and get(cfg, "B1") and backlog_run.bs.load(backlog_run.bs.path(cfg.root))["approved_ship"],
           "titles": {}, "summaries": [], "resume": False, "worktree": str(wt), "text": "lean"}
    assert seen.startswith(backlog_brief.lead_brief({**batch, "state": "planned"}, ctx).split("\n")[0])
    assert backlog_brief.LEAN_BUILD.format(sl=str(backlog_run.HERE / "sl")) in seen


def test_start_text_from_default_config(cfg, capsys, monkeypatch):
    got = []
    monkeypatch.setitem(sys.modules, "superlite.backlog.brief", type(sys)("bb"))
    sys.modules["superlite.backlog.brief"].lead_brief = lambda batch, ctx: got.append(ctx.get("text")) or "brief"
    sys.modules["superlite.backlog.brief"].pick_summaries = lambda batch, shipped, last=5: ([e["path"] for e in shipped], 0)
    put(cfg, b("B1", ["a.py"]))
    assert run(capsys, "start", "B1")[0] == 0
    assert got == [run_config.resolve(None, cfg.root)["lead"].get("text")]


def test_start_assigns_alternating_arms(cfg, capsys):
    cfg.write({"armA": {"lead": {"effort": "high"}}, "armB": {"lead": {"effort": "medium"}}})
    experiment.set_arms(cfg.root, "E1", ["armA", "armB"], batches=2, min_per_arm=1, seed=1)
    put(cfg, b("B1", ["a.py"]), b("B2", ["b.py"]))
    assert run(capsys, "start", "--cap", "2")[0] == 0
    arms = {}
    for bid in ("B1", "B2"):
        x = get(cfg, bid)
        assert x["experiment"] == "E1" and x["arm"] in ("armA", "armB") and x["run_config"].startswith(x["arm"])
        arms[bid] = x["arm"]
    assert set(arms.values()) == {"armA", "armB"}
    eff = {"armA": "high", "armB": "medium"}
    for name, rc in cfg.spawned:
        bid = "B1" if "b1" in name else "B2"
        assert rc["lead"]["effort"] == eff[arms[bid]]


def test_start_config_flag_skips_experiment(cfg, capsys):
    cfg.write({"armA": {"lead": {"effort": "high"}}, "armB": {"lead": {"effort": "medium"}}})
    experiment.set_arms(cfg.root, "E1", ["armA", "armB"], batches=2, min_per_arm=1, seed=1)
    put(cfg, b("B1", ["a.py"]))
    assert run(capsys, "start", "B1", "--config", "armA")[0] == 0
    assert "arm" not in get(cfg, "B1") and "experiment" not in get(cfg, "B1")
    store = json.loads((cfg.sd / "experiments.json").read_text())
    assert store["experiments"]["E1"]["assigned"] == {}


def test_start_corrupt_experiment_store_blocks_batch(cfg, capsys):
    (cfg.sd / "experiments.json").write_text("not json")
    put(cfg, b("B1", ["a.py"]))
    rc, out = run(capsys, "start", "B1", "--cap", "2")
    assert rc == 2 and out.startswith("BLOCKED: B1 not started: experiment: ")
    assert get(cfg, "B1")["state"] == "planned" and not cfg.spawned


def test_start_arm_config_unknown_blocks_batch(cfg, capsys, monkeypatch):
    put(cfg, b("B1", ["a.py"]))
    monkeypatch.setattr(backlog_run.experiment, "assign", lambda root, bid: {"experiment": "E1", "arm": "nope", "config": "nope"})
    rc, out = run(capsys, "start", "B1", "--cap", "2")
    assert rc == 2 and out.startswith("BLOCKED: B1 not started: run config: ")
    assert get(cfg, "B1")["state"] == "planned" and not cfg.spawned


# --- backlog_start_cap_748 ------------------------------------------------------------------------------------------

LINE_START_CAP = "cap: 5 (room 10 cores, 2 per lead; accounts ok)"


@pytest.fixture
def fake(bk, monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    calls = {"run": [], "cap": []}
    monkeypatch.setattr(backlog_run, "main", lambda argv: calls["run"].append(list(argv)) or 0)

    def lead_cap(data, root, held=0, tier=None, env=None):
        calls["cap"].append({"held": held, "tier": tier})
        return 5, LINE_START_CAP
    monkeypatch.setattr(backlog_cap, "lead_cap", lead_cap)
    backlog_state.update(backlog_state.path(bk.root), lambda d: d.update({"batches": [batch("B1", ["a.py"])]}))
    return calls


def test_start_appends_cap(fake, capsys):
    rc, out = cli(capsys, "start", "--timeout", "9")
    assert rc == 0 and fake["run"] == [["start", "--timeout", "9", "--cap", "5"]]
    assert out.startswith(LINE_START_CAP + "\n")


@pytest.mark.parametrize("args", [["--cap", "3"], ["--cap=3"]])
def test_start_explicit_cap_no_line(fake, capsys, args):
    rc, out = cli(capsys, "start", *args)
    assert fake["run"] == [["start", *args]] and fake["cap"] == [] and "cap:" not in out


def test_start_help_no_cap(fake, capsys):
    cli(capsys, "start", "--help")
    assert fake["run"] == [["start", "--help"]] and fake["cap"] == []


def test_start_in_fleet_worker_no_cap(fake, monkeypatch, capsys):
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "1")
    rc, out = cli(capsys, "start")
    assert fake["run"] == [["start"]] and fake["cap"] == [] and "cap:" not in out


def test_run_appends_cap(fake, capsys):
    rc, out = cli(capsys, "run", "--timeout", "9")
    assert fake["run"] == [["run", "--timeout", "9"]] and "cap:" not in out  # #761: cmd_run reads the cap per round


def test_tier_from_model_flag(fake, capsys):
    cli(capsys, "start", "--model", "sonnet")
    assert fake["cap"][0]["tier"] == "sonnet"


def test_held_passed(fake, bk, capsys):
    backlog_state.update(backlog_state.path(bk.root), lambda d: d.update({"batches": [batch("B1", ["a.py"]), batch("B2", ["a.py"])]}))
    cli(capsys, "start")
    assert fake["cap"][0]["held"] == 1


def test_status_ends_with_cap_line(fake, capsys):
    rc, out = cli(capsys, "status")
    assert out.rstrip("\n").splitlines()[-1] == LINE_START_CAP


def test_status_no_planned_no_cap(fake, bk, capsys):
    backlog_state.update(backlog_state.path(bk.root), lambda d: d.update({"batches": [batch("B1", ["a.py"], "shipped")]}))
    rc, out = cli(capsys, "status")
    assert "cap:" not in out and out.rstrip("\n").splitlines()[-1] == "next: sl backlog plan"


def test_status_fleet_worker_no_cap(fake, monkeypatch, capsys):
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "1")
    rc, out = cli(capsys, "status")
    assert "cap:" not in out and fake["cap"] == []


def test_start_real_cap_integration(bk, tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setenv("SUPERLITE_LEAD_CAP_LIVE", "1")
    home = tmp_path / "home"
    home.mkdir()
    room = home / "room.py"
    room.write_text("#!/usr/bin/env python3\nprint('{\"room\": 6, \"unit\": \"cores\"}')\n")
    room.chmod(room.stat().st_mode | stat.S_IEXEC)
    (home / "machine.json").write_text('{"room": ["%s"]}' % room)
    cp = home / "cp.py"
    cp.write_text("#!/usr/bin/env python3\nimport json, sys\nif sys.argv[1] == 'usage':\n    print(json.dumps({'accounts': [{'name': 'a1', 'n': 1, 'error': None, 'limits': []}]}))\nelse:\n    print('{}')\n")
    cp.chmod(cp.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    monkeypatch.setenv("SUPERLITE_CLAUDE_PROFILE_BIN", str(cp))
    monkeypatch.setattr(backlog_cap, "live_leads", lambda: 0)
    runs = []
    monkeypatch.setattr(backlog_run, "main", lambda argv: runs.append(list(argv)) or 0)
    backlog_state.update(backlog_state.path(bk.root), lambda d: d.update({"batches": [batch("B1", ["a.py"])]}))
    rc, out = cli(capsys, "start")
    assert runs == [["start", "--cap", "3"]]
    assert out.startswith("cap: 3 (room 6 cores, 2 per lead; accounts ok)\n")


def test_status_passes_run_config_lead_model_as_tier(fake, monkeypatch, capsys):
    from superlite.core import run_config
    monkeypatch.setattr(run_config, "resolve", lambda cfg, root: {"lead": {"model": "opus"}})
    cli(capsys, "status")
    assert fake["cap"][0]["tier"] == "opus"


# --- backlog_start_note_504 -----------------------------------------------------------------------------------------

HELP = "  --note FILE  standing note: FILE's text (at most 2000 characters) goes into every lead brief from now on; an empty file clears it; sl backlog note FILE stores it without starting a batch (backlog.py)"


def test_note_stored_and_stripped(run_start_note, capsys, tmp_path):
    f = note(tmp_path, "Use uv.\r\nNo emojis.\n\n")
    rc, out = cli(capsys, "start", "B1", "--note", str(f), "--cap", "1")
    want = {"note": "Use uv.\nNo emojis.", "owned": [{"id": "B1", "state": "planned", "files": ["a.py"]}]}
    assert rc == 0 and run_start_note.routed == [["start", "B1", "--cap", "1"]]
    assert out.splitlines()[0] == f"note: stored from {f.resolve()} (2 lines, 18 of 2000 characters); every lead brief from now on carries it"
    assert run_start_note.standing == [want]
    rc, out = cli(capsys, "start", "B1", f"--note={f}", "--cap", "1")
    assert run_start_note.routed[1] == ["start", "B1", "--cap", "1"] and run_start_note.standing[1] == want


def test_stored_note_reused_and_cleared(run_start_note, capsys, tmp_path):
    f = note(tmp_path, "Use uv.")
    cli(capsys, "start", "B1", "--note", str(f))
    cli(capsys, "start", "B1")
    assert run_start_note.standing[1]["note"] == "Use uv."
    e = note(tmp_path, "", "e.md")
    rc, out = cli(capsys, "start", "B1", "--note", str(e))
    assert "note: cleared; lead briefs carry no note" in out and run_start_note.standing[2]["note"] == ""
    assert "note" not in load(run_start_note.bk)


def test_bad_note_refused(run_start_note, capsys, tmp_path):
    p = str(tmp_path / "missing.md")
    rc, out = cli(capsys, "start", "B1", "--note", p)
    assert rc == 2 and out.startswith(f"BLOCKED: --note {p} unreadable: ")
    big = note(tmp_path, "x" * 2001, "big.md")
    assert cli(capsys, "start", "B1", "--note", str(big)) == (2, f"BLOCKED: --note {big}: 2001 characters, at most 2000\n")
    assert cli(capsys, "start", "--note") == (2, "BLOCKED: --note needs a FILE\n")
    assert run_start_note.routed == [] and "note" not in load(run_start_note.bk)


def test_running_leads_named(run_start_note, capsys, tmp_path):
    def up(d):
        d["batches"].append({"id": "B2", "state": "running", "issues": [2], "files": [], "depends": [], "decisions": [], "lead": "W5"})
    bs.update(bs.path(run_start_note.bk.root), up)
    f = note(tmp_path, "Use uv.")
    out = cli(capsys, "start", "B1", "--note", str(f))[1]
    assert f'note: B2 lead W5 started before this note; sl backlog tell B2 --text "$(cat {shlex.quote(str(f.resolve()))})" tells it' in out
    d = tmp_path / "a b"
    d.mkdir()
    g = note(d, "Use uv.", "n'x.md")
    out = cli(capsys, "start", "B1", "--note", str(g))[1]
    assert f'"$(cat {shlex.quote(str(g.resolve()))})"' in out and "'" in shlex.quote(str(g.resolve()))
    out = cli(capsys, "start", "B1", "--note", str(note(tmp_path, "", "e.md")))[1]
    assert "started before this note" not in out


def test_worker_env_strips_without_storing(run_start_note, capsys, tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W3")
    f = note(tmp_path, "Use uv.")
    assert cli(capsys, "start", "--note", str(f))[0] == 0
    assert run_start_note.routed == [["start"]] and "note" not in load(run_start_note.bk)


def test_start_help_names_note(run_start_note, capsys):
    run_start_note.exc = SystemExit(0)
    with pytest.raises(SystemExit) as e:
        bl.main(["start", "--help"])
    assert e.value.code == 0 and capsys.readouterr().out.endswith(HELP + "\n")


# --- backlog_start_seed_638 -----------------------------------------------------------------------------------------

CFG = '{"language": "python", "test": "python3 -m pytest -q"}\n'


def test_start_records_seed_and_brief_note(bk_cap_round, capsys, monkeypatch):
    monkeypatch.setattr(testcmd, "_main_checkout_root", lambda root: bk_cap_round.root if testcmd.Path(root) != bk_cap_round.root else None)
    (bk_cap_round.sd / "test-cmd.json").write_text(CFG)
    put(bk_cap_round, b("B1", ["a.py"]))
    assert run(capsys, "start")[0] == 0
    wt = bk_cap_round.root / ".claude" / "worktrees" / "superlite-b1-t"
    assert (wt / ".superlite" / "test-cmd.seeded").read_text() == CFG == (wt / ".superlite" / "test-cmd.json").read_text()
    assert "Test command:" not in (wt / ".superlite" / "briefs" / "lead.md").read_text()


def test_parked_batch_with_differing_copy_gets_a_note(bk_cap_round, capsys, monkeypatch):
    monkeypatch.setattr(testcmd, "_main_checkout_root", lambda root: bk_cap_round.root if testcmd.Path(root) != bk_cap_round.root else None)
    (bk_cap_round.sd / "test-cmd.json").write_text(CFG)
    wt = bk_cap_round.root / ".claude" / "worktrees" / "superlite-b1-t"; (wt / ".superlite").mkdir(parents=True)
    (wt / ".superlite" / "test-cmd.json").write_text('{"test": "lead own"}')
    put(bk_cap_round, b("B1", ["a.py"], "parked", reason="tui red", worktree=str(wt)))
    assert run(capsys, "start", "B1")[0] == 0
    lines = [ln for ln in (wt / ".superlite" / "briefs" / "lead.md").read_text().splitlines() if ln.startswith("Test command: ")]
    assert len(lines) == 1 and "differs from the main checkout's" in lines[0]


# --- backlog_start_stall --------------------------------------------------------------------------------------------

STALL = "agent_prompt_stalled: no working state"


def fail_for(bk, monkeypatch, *wids):
    def send(sd, wid, brief, label=""):
        if wid in wids:
            raise Herdr(STALL)
        bk.calls.append(("send", wid, Path(brief).name, label))
        return label
    monkeypatch.setattr(sys.modules["superlite.fleet.io"], "send_brief", send, raising=False)


def test_start_stops_a_lead_whose_brief_stalls_and_starts_the_rest(bk_cap_round, capsys, monkeypatch):
    put(bk_cap_round, b("B1", ["a.py"]), b("B3", ["c.py"]))
    fail_for(bk_cap_round, monkeypatch, "W1")
    w3 = bk_cap_round.root / ".claude" / "worktrees" / "superlite-b3-t"
    assert run(capsys, "start", "--cap", "2") == (2, f"BLOCKED: B1 lead W1 got no brief ({STALL}); lead stopped, rerun sl backlog start B1\nB3 running lead=W2 worktree={w3}\n")
    assert ("stop", ["W1"]) in bk_cap_round.calls
    x = get(bk_cap_round, "B1")
    assert x["state"] == "planned" and x.get("lead") != "W1" and x.get("agent") != "sl-m-W1"
    y = get(bk_cap_round, "B3")
    assert y["state"] == "running" and y["lead"] == "W2"


def test_start_keeps_a_parked_batch_parked_when_its_brief_fails(bk_cap_round, capsys, monkeypatch):
    put(bk_cap_round, b("B1", ["a.py"], "parked", reason="tui red", worktree=str(bk_cap_round.root / ".claude" / "worktrees" / "superlite-b1-t")))
    fail_for(bk_cap_round, monkeypatch, "W1")
    assert run(capsys, "start", "B1")[0] == 2
    x = get(bk_cap_round, "B1")
    assert x["state"] == "parked" and x["reason"] == "tui red"
    assert ("stop", ["W1"]) in bk_cap_round.calls


# --- backlog_start_test_cmd_334 -------------------------------------------------------------------------------------

def test_start_seeds_the_main_test_cmd_before_the_brief_is_sent(bk_cap_round, capsys, monkeypatch):
    (bk_cap_round.sd / "test-cmd.json").write_text(CFG)
    put(bk_cap_round, b("B1", ["a.py"]))
    seen = []
    f = bk_cap_round.root / ".claude" / "worktrees" / "superlite-b1-t" / ".superlite" / "test-cmd.json"
    def send(sd, wid, brief, label=""):
        seen.append(f.read_text() if f.is_file() else None)
        return label
    monkeypatch.setattr(sys.modules["superlite.fleet.io"], "send_brief", send, raising=False)
    assert run(capsys, "start")[0] == 0
    assert seen == [CFG]


def test_start_keeps_a_test_cmd_the_worktree_already_has(bk_cap_round, capsys):
    (bk_cap_round.sd / "test-cmd.json").write_text(CFG)
    wt = bk_cap_round.root / ".claude" / "worktrees" / "superlite-b1-t"; (wt / ".superlite").mkdir(parents=True)
    own = wt / ".superlite" / "test-cmd.json"; own.write_text('{"test": "lead own"}')
    put(bk_cap_round, b("B1", ["a.py"], "parked", reason="tui red", worktree=str(wt)))
    assert run(capsys, "start", "B1")[0] == 0
    assert own.read_text() == '{"test": "lead own"}'


def test_start_seeds_nothing_when_the_main_checkout_has_no_test_cmd(bk_cap_round, capsys):
    put(bk_cap_round, b("B1", ["a.py"]))
    w1 = bk_cap_round.root / ".claude" / "worktrees" / "superlite-b1-t"
    assert run(capsys, "start", "--cap", "2") == (0, f"B1 running lead=W1 worktree={w1}\n")
    assert not (w1 / ".superlite" / "test-cmd.json").exists()


def test_start_goes_on_with_one_stderr_line_when_the_copy_fails(bk_cap_round, capsys, monkeypatch):
    (bk_cap_round.sd / "test-cmd.json").write_text(CFG)
    put(bk_cap_round, b("B1", ["a.py"]))
    def boom(src, dst):
        raise OSError("disk full")
    monkeypatch.setattr(backlog.shutil, "copyfile", boom)
    w1 = bk_cap_round.root / ".claude" / "worktrees" / "superlite-b1-t"
    rc = br.main(["start", "--cap", "2"]); cap = capsys.readouterr()
    assert (rc, cap.out) == (0, f"B1 running lead=W1 worktree={w1}\n")
    from superlite.core import run_config
    rc0 = run_config.resolve(None, bk_cap_round.root)
    line = f"run config: {rc0['id']} (lead {rc0['lead']['model']}, effort {rc0['lead']['effort']})\n"
    assert cap.err == line + f"test-cmd.json not seeded into {w1}: disk full\n"
    assert get(bk_cap_round, "B1")["state"] == "running" and not (w1 / ".superlite" / "test-cmd.json").exists()
