"""backlog status passes the state dir; triage and proposal reads name a JSON error (#1308, #1316)."""
import os
import sys
import types

import pytest

from test_backlog_cli import bk, cli, load, bl, bs, BATCH  # noqa: F401  bk is the CLI fixture

BROKEN = '```json\n{"batches": [{"id": "B1", "files": ["\\.github/x.yml"]}]}\n```'
PATH_FIX = "Invalid \\escape: line"


def test_cmd_status_passes_state_dir(bk, capsys, monkeypatch):
    seen = {}

    def lines(d, all_=False, sd=None):
        seen["sd"] = sd
        return ["backlog: stub"]
    monkeypatch.setattr(bs, "status_lines", lines)
    cli(capsys, "status")
    assert seen["sd"] == bk.root / ".superlite"


def test_status_shows_question_hint(bk, capsys, tmp_path):
    wt = tmp_path / "wt"
    q = wt / ".superlite" / "question.json"
    q.parent.mkdir(parents=True)
    q.write_text("{}")
    os.utime(q, (2.0, 2.0))
    cli(capsys, "plan")
    bs.update(bs.path(bk.root), lambda d: bs.batch(d, "B1").update({"state": "running", "lead": "W2", "since": 1000, "worktree": str(wt)}))
    rc, out = cli(capsys, "status")
    assert "lead W2 stopped with question.json: run sl backlog wait" in out


def triage(bk, report):
    """_triage with the worker stubbed; the report file holds `report`."""
    rp = bk.sd / "fleet" / "reports" / "triage.md"
    rp.parent.mkdir(parents=True, exist_ok=True)
    rp.write_text(report)
    sys.modules["fleet_io"].wait = lambda sd, ids, ms: [{"id": ids[0], "status": "DONE"}]
    sys.modules["fleet_io"].send_brief = lambda *a, **k: None
    return bl._triage(bk.sd, bk.root, [{"number": 1, "title": "One", "body": "b"}], "o/r", "standard", 1), rp


def test_triage_blocked_names_error(bk):
    (prop, err), rp = triage(bk, "Status: DONE\n" + BROKEN)
    assert prop is None and len(err) == 1
    assert err[0].startswith("BLOCKED: proposal block is not valid JSON: ") and PATH_FIX in err[0]
    assert err[0].endswith(f"repair it in {rp} and run sl backlog plan --proposal {rp}")


def test_triage_without_block_keeps_message(bk):
    (prop, err), _ = triage(bk, "Status: DONE\nnothing")
    assert prop is None and err == ["BLOCKED: no proposal block in the triage report"]


def test_read_proposal_names_error(tmp_path):
    f = tmp_path / "p.md"
    f.write_text(BROKEN)
    o, err = bl._read_proposal(str(f))
    assert o is None and err.startswith(f"BLOCKED: proposal {f} is not valid JSON: ") and PATH_FIX in err


def test_read_proposal_no_object_keeps_message(tmp_path):
    f = tmp_path / "p.json"
    f.write_text("[]")
    assert bl._read_proposal(str(f)) == (None, f"BLOCKED: proposal {f} holds no JSON object")
