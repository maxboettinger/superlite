# tests/scripts/test_fleet_status_titles_1384.py: `sl fleet status --titles` prints a lead's task title lines (#1384)
import sys
from pathlib import Path

import pytest
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import fleet  # noqa: E402
import fleet_state as fs  # noqa: E402
import fleet_waits  # noqa: E402
import status  # noqa: E402
from superlite.fleet import lead_view  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
TITLE = "  1/3 parser (T1, checkpointed)"
LEAD = "lead W1 x: plan: none yet; workers busy 0; question: none"


@pytest.fixture
def env(tmp_path, monkeypatch):
    for v in ("SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(v, raising=False)
    a, b = tmp_path / "a", tmp_path / "b"
    (a / ".git").mkdir(parents=True)
    (a / ".superlite").mkdir()
    (b / ".superlite").mkdir(parents=True)
    fs.save(a / ".superlite", {**fs.default(), "on": True, "workers": {
        "W1": {"name": "sl-l", "role": "lead", "state": "busy", "lead_sd": str(b / ".superlite"), "pane_id": "p"}}})
    monkeypatch.chdir(a)
    monkeypatch.setattr(lead_view, "lead_progress", lambda wid, w, full=False: LEAD, raising=False)
    monkeypatch.setattr(fleet_waits, "suffixes", lambda sd, ws: {})


def test_titles_prints_task_lines_under_the_lead(env, monkeypatch, capsys):
    monkeypatch.setattr(lead_view, "task_title_lines", lambda wid, w: [TITLE], raising=False)
    assert fleet.main(["status", "--titles"]) == 0
    lines = capsys.readouterr().out.splitlines()
    i = lines.index(LEAD)
    assert lines[i + 1] == TITLE


def test_status_without_titles_is_unchanged(env, monkeypatch, capsys):
    def boom(wid, w):
        raise AssertionError("task_title_lines called")
    monkeypatch.setattr(lead_view, "task_title_lines", boom, raising=False)
    assert fleet.main(["status"]) == 0
    assert TITLE not in capsys.readouterr().out


def test_docs_row_names_titles():
    rows = [l for l in (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines() if l.startswith("| `fleet` |")]
    assert rows and "status --titles" in rows[0]


def test_docs_status_row_and_review_gap_row():
    rows = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines()
    st = [l for l in rows if l.startswith("| `status` |")][0]
    assert "backlog: <counts>; next: sl backlog status --plan <sd>" in st
    assert "commits after the last final review (<sha7>)" in st
    rg = [l for l in rows if l.startswith("| `review_gap` |")]
    assert rg and "final-review.json" in rg[0] and "send_brief" in rg[0]
