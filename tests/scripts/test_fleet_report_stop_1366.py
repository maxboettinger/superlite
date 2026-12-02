"""`fleet report` finds a label in the worker's own run, `fleet stop` names a dropped report, spawn prints the report path (#1366)."""
import json
import sys

import pytest

from test_fleet import FakeHerdr, world  # noqa: F401
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import fleet  # noqa: E402
import fleet_io as fio  # noqa: E402
import fleet_state as fs  # noqa: E402


@pytest.fixture
def on(world, capsys):
    fleet.main(["on"]); capsys.readouterr()
    return world


def _worker(sd, wid="W4", **rec):
    with fs.locked(sd):
        d = fs.load(sd)
        d["workers"][wid] = {"id": wid, "role": "research", "state": "ready", "task": None, "pane_id": "w6:p9", **rec}
        fs.save(sd, d)


def _record(sd, t, tr, wid="W4"):
    with (sd / "metrics.jsonl").open("a") as f:
        f.write(json.dumps({"ev": "stop", "t": t, "agent_id": wid, "type": "fleet:superlite:implementer", "transcript": str(tr), "last": "Status: DONE"}) + "\n")


def _md(run, name, text):
    rd = run / "fleet" / "reports"; rd.mkdir(parents=True, exist_ok=True)
    (rd / name).write_text(text)


def _main(w, *args):
    return fleet.main([*args, "--plan", str(w.sd)])


def test_report_label_in_worker_run(on, tmp_path, capsys):
    other = tmp_path / "other" / ".superlite"; other.mkdir(parents=True)
    _worker(on.sd, state_dir=str(other), last_task="seed-check", sent=5)
    _md(other, "seed-check.md", "Status: DONE\nother run\n")
    assert _main(on, "report", "seed-check") == 0
    assert capsys.readouterr().out == "Status: DONE\nother run\n"


def test_report_label_picks_newest_sent(on, tmp_path, capsys):
    for wid, sent in (("W4", 5), ("W5", 9)):
        run = tmp_path / wid / ".superlite"; run.mkdir(parents=True)
        _worker(on.sd, wid, state_dir=str(run), last_task="R1,R2", sent=sent)
        _md(run, "R1.md", f"from {wid}\n")
    assert _main(on, "report", "R1") == 0
    assert capsys.readouterr().out == "from W5\n"


@pytest.mark.parametrize("own_file", [True, False])
def test_report_label_held_by_both_runs_prefers_own(on, tmp_path, capsys, own_file):
    other = tmp_path / "other" / ".superlite"; other.mkdir(parents=True)
    _worker(on.sd, "W4", last_task="T1", sent=5)
    _worker(on.sd, "W5", state_dir=str(other), state="busy", task="T1", sent=9)
    _md(other, "T1.md", "other run\n")
    if own_file:
        _md(on.sd, "T1.md", "own run\n")
    assert _main(on, "report", "T1") == (0 if own_file else 1)
    assert capsys.readouterr().out == ("own run\n" if own_file else "")


def test_report_label_own_file_beats_foreign_holder(on, tmp_path, capsys):
    other = tmp_path / "other" / ".superlite"; other.mkdir(parents=True)
    _worker(on.sd, state_dir=str(other), state="busy", task="T1", sent=9)
    _md(on.sd, "T1.json", "own run\n")
    assert _main(on, "report", "T1") == 0
    assert capsys.readouterr().out == "own run\n"


def test_report_label_own_run_unchanged(on, capsys):
    _md(on.sd, "FR1.md", "Verdict: APPROVED\n")
    assert _main(on, "report", "FR1") == 0
    assert capsys.readouterr().out == "Verdict: APPROVED\n"


def _busy_with_old_record(on, tmp_path, **rec):
    tr = tmp_path / "t.jsonl"
    _record(on.sd, 1000, tr)
    _worker(on.sd, state="busy", task="R1", sent=fio.now_ms(), **rec)
    return tr


def test_stop_busy_prints_dropped_line(on, tmp_path, capsys):
    tr = _busy_with_old_record(on, tmp_path)
    assert _main(on, "stop", "W4") == 0
    cap = capsys.readouterr()
    assert cap.out == "stopped W4\n"
    assert cap.err == f"W4 R1: stopped before its report was collected; transcript: {tr}\n"


def test_stop_ready_worker_no_dropped_line(on, capsys):
    _worker(on.sd, last_task="R0", dropped="old", dropped_sent=1, sent=1)
    assert _main(on, "stop", "W4") == 0
    cap = capsys.readouterr()
    assert (cap.out, cap.err) == ("stopped W4\n", "")
    assert "dropped" not in fs.workers(on.sd)["W4"]


def test_report_stopped_dropped_points_to_transcript(on, tmp_path, capsys):
    tr = _busy_with_old_record(on, tmp_path, last_task="R0")
    _md(on.sd, "R0.md", "old report\n")
    _main(on, "stop", "W4"); capsys.readouterr()
    assert _main(on, "report", "W4") == 1
    cap = capsys.readouterr()
    assert cap.out == ""
    assert cap.err == f"error: W4 R1 was stopped before its report was collected; transcript: {tr}\n"


def test_report_stopped_after_ended_turn_prints_it(on, tmp_path, capsys):
    sent = fio.now_ms() - 10000
    _worker(on.sd, state="busy", task="R1", last_task="R0", sent=sent)
    _record(on.sd, sent + 10, "")
    _md(on.sd, "R0.md", "old report\n")
    _main(on, "stop", "W4"); capsys.readouterr()
    assert _main(on, "report", "W4") == 0
    assert capsys.readouterr().out == "Status: DONE\n"


def test_dropped_cleared_by_new_send(on, capsys):
    _worker(on.sd, state="stopped", last_task="R0", dropped="R1", dropped_sent=5, sent=9)
    _md(on.sd, "R0.md", "newer report\n")
    assert _main(on, "report", "W4") == 0
    assert capsys.readouterr().out == "newer report\n"


def test_dropped_where_fallbacks(on):
    _record(on.sd, 5, "/t/s.jsonl")
    assert fleet._dropped_where(on.sd, "W4", {}) == "transcript: /t/s.jsonl"
    assert fleet._dropped_where(on.sd, "W9", {"session": "abc"}) == "session abc"
    assert fleet._dropped_where(on.sd, "W9", {}) == "no transcript recorded"


@pytest.fixture
def spawned(on, monkeypatch):
    def spawn(sd_, plan_, tier, project, cfg=None, env=None, role="implementer", **kw):
        _worker(sd_, "W1", role=role)
        return {"id": "W1", "role": role}

    def send_brief(sd_, wid, brief, label="", **kw):
        print(f"{wid} {label or 'R9'} sent")
    monkeypatch.setattr(fleet, "spawn", spawn); monkeypatch.setattr(fio, "send_brief", send_brief)
    return on


def test_spawn_brief_prints_report_path(spawned, capsys):
    brief = spawned.proj / "b.md"; brief.write_text("look at src\n")
    assert _main(spawned, "spawn", "--role", "research", "--brief", str(brief), "--label", "R9", "--machine", "local") == 0
    out = capsys.readouterr().out
    rd = fio.report_dir(spawned.sd.resolve(), {})
    assert f"W1 R9 sent\nW1 R9 report: {rd / 'R9.json'}\n" in out


def test_for_review_prints_report_path(spawned, monkeypatch, capsys):
    monkeypatch.setattr(fio, "review_brief", lambda *a, **k: "BRIEF\n")
    (spawned.sd / "progress.md").write_text("- commit T1 abc1234 a\n")
    assert fleet.main(["spawn", "--for-review", "T1", "--plan", str(spawned.plan), "--machine", "local"]) == 0
    rd = fio.report_dir(spawned.sd.resolve(), {})
    assert f"W1 review-T1 report: {rd / 'review-T1.json'}\n" in capsys.readouterr().out


def test_for_dispatch_prints_no_report_line(spawned, monkeypatch, capsys):
    monkeypatch.setattr(fio, "send", lambda *a, **k: print("W1 T1 sent"))
    fleet.main(["spawn", "--for-dispatch", "--plan", str(spawned.plan), "--machine", "local"])
    assert " report: " not in capsys.readouterr().out


def test_report_stopped_after_ended_turn_names_no_wait(on, capsys):
    sent = fio.now_ms() - 10000
    _worker(on.sd, state="busy", task="R1", sent=sent)
    _record(on.sd, sent + 10, "")
    _main(on, "stop", "W4"); capsys.readouterr()
    assert _main(on, "report", "W4") == 0
    assert capsys.readouterr().err == "W4 R1: turn ended, not collected before the stop; read-only\n"


def test_report_busy_ended_turn_still_names_wait(on, capsys):
    sent = fio.now_ms() - 10000
    _worker(on.sd, state="busy", task="R1", sent=sent)
    _record(on.sd, sent + 10, "")
    assert _main(on, "report", "W4") == 0
    assert capsys.readouterr().err == "W4 R1: turn ended, not collected yet; read-only, collect with sl fleet wait W4\n"


def test_stop_after_concurrent_collect_drops_nothing(on, monkeypatch, capsys):
    sent = fio.now_ms() - 10000
    _worker(on.sd, state="busy", task="R1", sent=sent)

    def exit_agent(*a, **k):  # a `fleet wait` takes the report while the agent exits
        assert fio.claim(on.sd, "W4", sent)
        fio._ready(on.sd, "W4", "R1")
    monkeypatch.setattr(fleet.hc, "exit_agent", exit_agent)
    _md(on.sd, "R1.md", "collected\n")
    assert _main(on, "stop", "W4") == 0
    assert capsys.readouterr().err == ""
    assert _main(on, "report", "W4") == 0
    assert capsys.readouterr().out == "collected\n"
