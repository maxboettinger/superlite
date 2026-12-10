# tests/scripts/test_backlog_park_bg_1704.py
import sys, types
from pathlib import Path
import pytest
from test_backlog_run import GIT, parked  # noqa: F401
from helpers.backlog import backlog_run_bk as bk, get, put, run, running  # noqa: F401
from test_backlog_run_resume_829 import git  # noqa: F401
from backlog_fixtures import batch as b
from helpers import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog_run as br  # noqa: E402
from superlite.backlog import shipped as _backlog_shipped  # noqa: E402

CMD = ["council run --stage plan"]


@pytest.fixture
def bg(bk, monkeypatch):
    box = types.SimpleNamespace(cmds=list(CMD), exc=None)

    def bg_commands(pane_id):
        bk.calls.append(("bg", pane_id))
        if box.exc:
            raise box.exc
        return list(box.cmds)
    monkeypatch.setitem(sys.modules, "superlite.fleet.waits", types.SimpleNamespace(bg_commands=bg_commands))
    return box


def workers(bk, rec):
    bk.fleets[str(bk.sd)] = {"workers": {"W1": rec}}


def test_bg_at_park_examples(bk, bg):
    workers(bk, {"pane_id": "p1"})
    assert br._bg_at_park(bk.sd, "W1") == CMD
    workers(bk, {"pane_id": "p1", "machine": "mxn"})
    assert br._bg_at_park(bk.sd, "W1") == []
    workers(bk, {"pane_id": "p1", "backend": "t3"})
    assert br._bg_at_park(bk.sd, "W1") == []
    workers(bk, {})
    assert br._bg_at_park(bk.sd, "W1") == []
    assert br._bg_at_park(bk.sd, "W9") == []


def test_bg_line_example():
    assert br.BG_LINE.format(cmds="`council run --stage plan`") == (
        "- Background commands seen running before the park stopped the lead (each cut to 80 characters; the stop killed them): "
        "`council run --stage plan`. Check each one's state and output before you rerun any.")


def test_capture_before_stop(bk, bg, capsys):
    running(bk); workers(bk, {"pane_id": "p1"}); bk.stops["W1"] = {"t": 2000, "last": "Status: BLOCKED stuck"}
    run(capsys, "wait", "--timeout", "0")
    kinds = [c[0] for c in bk.calls]
    assert kinds.index("bg") < kinds.index("stop")


def test_pane_gone_park_records_nothing(bk, bg, capsys):
    running(bk); workers(bk, {"pane_id": "p1"}); bk.stops.clear(); bk.states.clear()
    assert run(capsys, "wait", "--timeout", "0")[1] == "B1 parked: lead pane gone\n"
    assert not [c for c in bk.calls if c[0] == "bg"] and "bg_at_park" not in get(bk, "B1")


def test_capture_error_is_empty(bk, bg, capsys):
    bg.exc = OSError("boom")
    running(bk); workers(bk, {"pane_id": "p1"}); bk.stops["W1"] = {"t": 2000, "last": "Status: BLOCKED stuck"}
    assert br._bg_at_park(bk.sd, "W1") == []
    assert run(capsys, "wait", "--timeout", "0")[1] == "B1 parked: Status: BLOCKED stuck\n"
    assert get(bk, "B1")["state"] == "parked" and "bg_at_park" not in get(bk, "B1")


def test_park_records_bg_commands(bk, bg, capsys):
    running(bk); workers(bk, {"pane_id": "p1"}); bk.stops["W1"] = {"t": 2000, "last": "Status: BLOCKED stuck"}
    run(capsys, "wait", "--timeout", "0")
    assert get(bk, "B1")["bg_at_park"] == CMD


def test_park_without_bg_drops_key(bk, bg, capsys):
    running(bk, bg_at_park=["old"]); workers(bk, {"pane_id": "p1"}); bg.cmds = []
    bk.stops["W1"] = {"t": 2000, "last": "Status: BLOCKED stuck"}
    run(capsys, "wait", "--timeout", "0")
    assert get(bk, "B1")["state"] == "parked" and "bg_at_park" not in get(bk, "B1")


def test_self_parked_lead_recorded(bk, bg, capsys):
    wt = bk.root / ".claude" / "worktrees" / "superlite-b1-t"; (wt / ".superlite").mkdir(parents=True, exist_ok=True)
    put(bk, b("B1", ["a.py"], "parked", reason="stuck", lead="W1", agent="sl-m-W1", worktree=str(wt)))
    bk.states["sl-m-W1"] = "working"; workers(bk, {"pane_id": "p1"})
    run(capsys, "wait", "--timeout", "0")
    kinds = [c[0] for c in bk.calls]
    assert get(bk, "B1")["bg_at_park"] == CMD and kinds.index("bg") < kinds.index("stop")


def test_resume_brief_lists_bg(bk, tmp_path, monkeypatch):
    wt = tmp_path / "wt"; (wt / ".superlite").mkdir(parents=True)
    monkeypatch.setattr(_backlog_shipped, "_run", lambda cmd, cwd: (0, ""))
    batch = {"lead": "W1", "reason": "stuck", "bg_at_park": ["council run --stage plan", "sl run_tests --full"]}
    out = br._resume_state(batch, wt, "superlite/b1-t")
    assert br.BG_LINE.format(cmds="`council run --stage plan`; `sl run_tests --full`") in out
    assert not [x for x in br._resume_state({"lead": "W1", "reason": "stuck"}, wt, "br") if "Background commands" in x]


def test_resume_brief_cuts_each_command_to_80(tmp_path, monkeypatch):
    wt = tmp_path / "wt"; (wt / ".superlite").mkdir(parents=True)
    monkeypatch.setattr(_backlog_shipped, "_run", lambda cmd, cwd: (0, ""))
    out = br._resume_state({"lead": "W1", "reason": "stuck", "bg_at_park": ["a" * 100, "b" * 100]}, wt, "br")
    assert br.BG_LINE.format(cmds=f"`{'a' * 80}`; `{'b' * 80}`") in out
