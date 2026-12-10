# tests/scripts/test_fleet_wait_report_1366.py - wait reads the transcript before the screen, marks a cut screen, collects held complete reports (#1366)

from test_fleet_io import rec, user, assistant  # noqa: F401  (world is a fixture)
from helpers.fleet import fleet_io_world as world, io  # noqa: F401  (world is a fixture)
from test_fleet_wait_stale_stop_1165 import REPORT, at, sent
from test_fleet_wait_bg_1180 import stops


def test_idle_status_screen_reads_transcript_first(world, tmp_path, capsys):
    s = sent(world); tr = tmp_path / "w1.jsonl"; base = s / 1000
    compact = {"type": "user", "isCompactSummary": True, "message": {"role": "user", "content": "This session is being continued ..."}}
    rec(tr, at(user("# Task T3"), base + 0.1), at(compact, base + 0.5), at(assistant(REPORT), base + 1))
    stops(world, tr, s - 5000); world.fh.states = [{"sl-proj-w1": "idle"}]; world.fh.screen = "Status: DONE\n"
    out = io.wait(world.sd, ["W1"], 30000)
    assert [(r["status"], r["source"]) for r in out] == [("DONE", "transcript")]
    assert (world.sd / "fleet" / "reports" / "T3.md").read_text() == io.report_text(tr)
    assert "(screen)" not in capsys.readouterr().out


def test_idle_screen_used_without_transcript_status(world, tmp_path):
    s = sent(world); tr = tmp_path / "w1.jsonl"; base = s / 1000
    rec(tr, at(user("# Task T3"), base + 0.1), at(assistant("Working on it."), base + 1))
    stops(world, tr, s - 5000); world.fh.states = [{"sl-proj-w1": "idle"}]; world.fh.screen = "Status: DONE\n"
    out = io.wait(world.sd, ["W1"], 30000)
    assert [(r["status"], r["source"]) for r in out] == [("DONE", "screen")]


def test_idle_earlier_turn_not_taken(world, tmp_path):
    s = sent(world); tr = tmp_path / "w1.jsonl"; base = s / 1000
    rec(tr, at(user("# Task T3"), base - 10), at(assistant(REPORT), base - 9))
    stops(world, tr, s - 5000); world.fh.states = [{"sl-proj-w1": "idle"}]; world.fh.screen = "Status: DONE\n"
    out = io.wait(world.sd, ["W1"], 30000)
    assert [(r["status"], r["source"]) for r in out] == [("DONE", "screen")]


def screen_report(world, n):
    s = sent(world); world.fh.states = [{"sl-proj-w1": "idle"}]
    world.fh.screen = "".join(f"line {i}\n" for i in range(n - 1)) + "Status: DONE\n"
    out = io.wait(world.sd, ["W1"], 30000)
    assert [r["source"] for r in out] == ["screen"]
    return (world.sd / "fleet" / "reports" / "T3.md").read_text()


def test_full_screen_report_has_cut_note(world):
    assert screen_report(world, io.SCREEN_LINES).startswith(io.CUT_NOTE + "\n\n")


def test_short_screen_report_no_note(world):
    assert screen_report(world, 10) == "".join(f"line {i}\n" for i in range(9)) + "Status: DONE\n"


def test_cut_note_text():
    assert io.CUT_NOTE == "cut: screen capture, start may be missing (last 80 pane lines; the transcript held no report)" and io.SCREEN_LINES == 80


def test_timeout_note_wording(world, monkeypatch, capsys):
    monkeypatch.setattr(io, "wait", lambda *a, **k: [])
    assert io.main(["wait", "--timeout", "590", "W1"]) == 0
    assert "note: --timeout 590 read as 590 s; bare values of 60000 and more are ms" in capsys.readouterr().err
