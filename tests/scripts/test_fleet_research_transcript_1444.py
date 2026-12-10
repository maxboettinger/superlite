# tests/scripts/test_fleet_research_transcript_1444.py: a wait from a folder that shares the fleet reads a worker's transcript (#1444)
import json, shutil, sys
from datetime import datetime, timezone
from helpers import SCRIPTS
from test_fleet_io import rec, user, assistant  # noqa: F401
from helpers.fleet import fleet_io_world as world, FleetIoFakeHerdr as FakeHerdr  # noqa: F401
from test_fleet_io_state_dir_580 import put, stop
sys.path.insert(0, str(SCRIPTS))
import fleet_io as io  # noqa: E402

REPORT = ('Status: DONE_WITH_CONCERNS\n```json\n{"status": "DONE_WITH_CONCERNS", "files": [], "tests": "", '
          '"findings": [], "summary": "s", "concerns": ["c1"]}\n```\n')


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat().replace("+00:00", "Z")


def stops(d, *records):
    d.mkdir(parents=True, exist_ok=True)
    (d / "metrics.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")


def shared_fleet(tmp_path, record):
    """A = the run folder, B = the session folder; both link to one session fleet file."""
    a, b = tmp_path / "checkout" / ".superlite", tmp_path / "sessions" / "S.d" / ".superlite"
    fleet = tmp_path / "fleets" / "S" / "fleet.json"
    fleet.parent.mkdir(parents=True)
    record = {"name": "sl-proj-w1", "pane_id": "w6:p1", "account": "claude1", "role": "research", "one_turn": True, "state": "ready", "task": None, **record}
    fleet.write_text(json.dumps({"on": True, "workers": {"W1": record}}), encoding="utf-8")
    for d in (a, b):
        d.mkdir(parents=True)
        (d / "fleet.json").symlink_to(fleet)
    return a, b


def sent_brief(world, tmp_path, a):
    brief = a / "R1.md"
    brief.write_text("research\n", encoding="utf-8")
    io.send_brief(a, "W1", str(brief), "R1")
    return world.clock.t[0]


def turn(path, began_ms, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    rec(path, user("go", timestamp=iso(began_ms)), assistant(text))
    return path


def set_env(tmp_path, a, **record):
    fleet = tmp_path / "fleets" / "S" / "fleet.json"
    data = json.loads(fleet.read_text())
    data["workers"]["W1"].pop("state_dir", None)
    data["workers"]["W1"].update(record)
    fleet.write_text(json.dumps(data), encoding="utf-8")


def check_report(a, b, out):
    jp = a / "fleet" / "reports" / "R1.json"
    data = json.loads(jp.read_text())
    assert (data["source"], data["valid"], data["concerns"]) == ("transcript", True, ["c1"])
    assert not (b / "fleet" / "reports" / "R1.json").exists()
    assert f"W1 R1 DONE_WITH_CONCERNS findings=0 concerns=1 {jp}" in out and "(screen)" not in out


def test_wait_from_a_session_folder_reads_the_run_stop_and_transcript(world, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(io, "_stop_worker", lambda sd, wid: None)
    a, b = shared_fleet(tmp_path, {})
    set_env(tmp_path, a, launch={"env": {"SUPERLITE_STATE_DIR": str(a)}})
    sent = sent_brief(world, tmp_path, a)
    tr = turn(tmp_path / "w1.jsonl", sent + 10, REPORT)
    stops(a, {"ev": "stop", "agent_id": "W1", "t": sent + 20, "transcript": str(tr), "last": ""})
    world.fh.states = [{"sl-proj-w1": "done"}]
    capsys.readouterr()
    io.wait(b, ["W1"], 60000)
    check_report(a, b, capsys.readouterr().out)


def test_wait_without_any_stop_reads_the_session_transcript(world, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(io, "_stop_worker", lambda sd, wid: None)
    a, b = shared_fleet(tmp_path, {})
    cfg = tmp_path / "cfg"
    set_env(tmp_path, a, session="S1", launch={"cwd": "/x/proj", "env": {"SUPERLITE_STATE_DIR": str(a), "CLAUDE_CONFIG_DIR": str(cfg)}})
    sent = sent_brief(world, tmp_path, a)
    turn(cfg / "projects" / io.project_dir("/x/proj") / "S1.jsonl", sent + 10, REPORT)
    world.fh.states = [{"sl-proj-w1": "idle"}]
    capsys.readouterr()
    io.wait(b, ["W1"], 60000)
    check_report(a, b, capsys.readouterr().out)


def test_latest_stop_reads_the_launch_env_run(tmp_path):
    a, b = tmp_path / "A", tmp_path / "B"
    put(b, {"W1": {"launch": {"env": {"SUPERLITE_STATE_DIR": str(a)}}}})
    stops(a, stop("W1", 7))
    stops(b, stop("W1", 3))
    assert io.latest_stop(b, "W1", 0)["t"] == 7
    assert io.latest_stop(b, "W1", 0, stops=[])["t"] == 7


def test_latest_stop_falls_back_to_the_waiting_run(tmp_path):
    a, b = tmp_path / "A", tmp_path / "B"
    put(b, {"W1": {"launch": {"env": {"SUPERLITE_STATE_DIR": str(a)}}}})
    stops(a, stop("W2", 7))
    stops(b, stop("W1", 3))
    assert io.latest_stop(b, "W1", 0)["t"] == 3
    assert io.latest_stop(b, "W1", 4) is None


def test_latest_stop_state_dir_wins_over_env(tmp_path):
    a, b, s = tmp_path / "A", tmp_path / "B", tmp_path / "S"
    put(b, {"W1": {"state_dir": str(s), "launch": {"env": {"SUPERLITE_STATE_DIR": str(a)}}}})
    stops(a, stop("W1", 7))
    stops(s, stop("W1", 9))
    assert io.latest_stop(b, "W1", 0)["t"] == 9


def test_lead_stop_reads_the_parent_dir(tmp_path):
    a, b, p = tmp_path / "A", tmp_path / "B", tmp_path / "P"
    put(b, {"W1": {"launch": {"env": {"SUPERLITE_FLEET_PARENT_DIR": str(p), "SUPERLITE_STATE_DIR": str(a)}}}})
    stops(a, stop("W1", 7))
    stops(p, stop("W1", 5))
    assert io.latest_stop(b, "W1", 0)["t"] == 5


def test_report_dir_uses_the_launch_env_run(tmp_path):
    a, b = tmp_path / "A", tmp_path / "B"
    a.mkdir()
    b.mkdir()
    w = {"launch": {"env": {"SUPERLITE_STATE_DIR": str(a)}}}
    assert io.report_dir(b, w) == a / "fleet" / "reports"
    shutil.rmtree(a)
    assert io.report_dir(b, w) == b / "fleet" / "reports"
    assert io.report_dir(b, {"launch": {"env": {"SUPERLITE_STATE_DIR": str(b)}}}) == b / "fleet" / "reports"


def test_session_transcript_from_the_record(tmp_path):
    cfg = tmp_path / "cfg"
    w = {"session": "S1", "launch": {"cwd": "/x/proj", "env": {"CLAUDE_CONFIG_DIR": str(cfg)}}}
    assert io.session_transcript(w) is None
    path = cfg / "projects" / io.project_dir("/x/proj") / "S1.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text("")
    assert io.session_transcript(w) == path
    assert io.session_transcript({**w, "machine": "mxn"}) is None
    assert io.session_transcript({"launch": w["launch"]}) is None
    cwd = "/" + "a" * 229
    long = cfg / "projects" / (io.project_dir(cwd)[:200] + "-x") / "S1.jsonl"
    long.parent.mkdir(parents=True)
    long.write_text("")
    assert io.session_transcript({"session": "S1", "launch": {"cwd": cwd, "env": {"CLAUDE_CONFIG_DIR": str(cfg)}}}) == long


def test_screen_fallback_line_names_why(world, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(io, "_stop_worker", lambda sd, wid: None)
    fp = world.sd / "fleet.json"
    data = json.loads(fp.read_text())
    data["workers"]["W1"].update(role="research", one_turn=True)
    fp.write_text(json.dumps(data))
    brief = world.proj / "r1.md"
    brief.write_text("research\n")
    io.send_brief(world.sd, "W1", str(brief))
    world.fh.screen = "Status: DONE\n"
    world.fh.states = [{"sl-proj-w1": "idle"}]
    capsys.readouterr()
    io.wait(world.sd, ["W1"], 60000)
    assert capsys.readouterr().out.rstrip().endswith("(screen) (no transcript found)")
    assert json.loads((world.sd / "fleet" / "reports" / "r1.json").read_text())["screen_why"] == "no transcript found"


def test_turn_report_reasons(tmp_path):
    sd, cfg, sent = tmp_path / "sd", tmp_path / "cfg", 2_000_000
    sd.mkdir()
    w = {"session": "S1", "sent": sent, "task": "R1", "launch": {"cwd": "/x/proj", "env": {"CLAUDE_CONFIG_DIR": str(cfg)}}}
    path = cfg / "projects" / io.project_dir("/x/proj") / "S1.jsonl"
    assert io.turn_report(sd, "W1", {**w, "machine": "mxn"}) == ("", "transcript on mxn")
    turn(path, sent - 60000, REPORT)
    assert io.turn_report(sd, "W1", w) == ("", "transcript turn predates the send")
    turn(path, sent + 10, "all done")
    assert io.turn_report(sd, "W1", w) == ("", "transcript turn holds no status")
    turn(path, sent + 10, REPORT)
    assert io.turn_report(sd, "W1", w) == (REPORT, "")


def test_session_transcript_default_account_ignores_the_waiting_config_dir(tmp_path, monkeypatch):
    # the launch env leaves CLAUDE_CONFIG_DIR unset for the default account; the waiting process may run on another one
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "other"))
    path = home / ".claude" / "projects" / io.project_dir("/x/proj") / "S1.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text("")
    assert io.session_transcript({"session": "S1", "launch": {"cwd": "/x/proj", "env": {}}}) == path


def test_session_transcript_without_launch_cwd_uses_the_worktree(tmp_path):
    cfg = tmp_path / "cfg"
    path = cfg / "projects" / io.project_dir("/x/wt") / "S1.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text("")
    assert io.session_transcript({"session": "S1", "worktree": "/x/wt", "launch": {"env": {"CLAUDE_CONFIG_DIR": str(cfg)}}}) == path
