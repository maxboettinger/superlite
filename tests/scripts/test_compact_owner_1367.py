import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import compact_text  # noqa: E402

BATCH = {"id": "B1", "topic": "t", "issues": [1], "files": ["a.py"], "depends": [], "decisions": [], "state": "planned"}
PLAN = "# Plan\n\n### T1 one\n**Owns:** a.py\n"
MODE_FILE = "orchestrator" + ".json"
BACKLOG_FILE = "backlog" + ".json"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("SUPERLITE_SESSION_ID", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)


def _sd(tmp_path, owner=None, plan=True, batch_state="planned", backlog=True):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / MODE_FILE).write_text(json.dumps({"mode": "ai", "time": "2026-11-10T10:00:00", "by": "user"}),
                                encoding="utf-8")
    if plan:
        (sd / "plan.md").write_text(PLAN, encoding="utf-8")
    if backlog:
        (sd / BACKLOG_FILE).write_text(json.dumps({"version": 1, "repo": "o/r",
                                                   "batches": [dict(BATCH, state=batch_state)]}), encoding="utf-8")
    if owner:
        (sd / "session").write_text(owner + "\n", encoding="utf-8")
    return sd


def test_other_session_prints_no_rows(tmp_path):
    sd = _sd(tmp_path, owner="sess-a")
    text = compact_text.continuation(str(sd), sid="sess-b")
    assert "owned by another session (sess-a)" in text
    for gone in ("B1 | #1", "Run state:", "without asking for confirmation"):
        assert gone not in text


def test_owner_sees_its_state(tmp_path, monkeypatch):
    sd = _sd(tmp_path, owner="sess-a")
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "sess-a")
    text = compact_text.continuation(str(sd), "sess-a")
    assert "owner: this session" in text
    assert "B1 | #1" in text


def _cli(sd, argv_sid, env_sid):
    env = {k: v for k, v in os.environ.items() if k not in ("SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID")}
    env["SUPERLITE_SESSION_ID"] = env_sid
    return subprocess.run([sys.executable, str(SCRIPTS / "compact_text.py"), "continuation", str(sd), argv_sid],
                          capture_output=True, text=True, env=env).stdout


def test_cli_uses_the_hook_session(tmp_path):
    sd = _sd(tmp_path, owner="sess-a")
    assert "owner: this session" in _cli(sd, "sess-a", "sess-b")
    assert "owned by another session" in _cli(sd, "sess-b", "sess-a")


def test_unknown_session_with_owner(tmp_path):
    sd = _sd(tmp_path, owner="sess-a")
    assert "owned by another session (sess-a)" in compact_text.continuation(str(sd))


def test_unowned_folder_keeps_state(tmp_path):
    sd = _sd(tmp_path)
    text = compact_text.continuation(str(sd), "sess-b")
    assert "Run state:" in text
    assert "B1 | #1" in text


def test_no_run_on_record(tmp_path):
    sd = _sd(tmp_path, plan=False, backlog=False)
    text = compact_text.continuation(str(sd), "sess-b")
    assert "No run is on record" in text
    assert "Run state:" not in text
    assert "continue the run" not in text


def test_shipped_backlog_only_is_no_run(tmp_path):
    sd = _sd(tmp_path, plan=False, batch_state="shipped")
    assert "No run is on record" in compact_text.continuation(str(sd), "sess-b")


def test_fleet_on_is_a_run(tmp_path):
    sd = _sd(tmp_path, plan=False, backlog=False)
    (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {}}), encoding="utf-8")
    text = compact_text.continuation(str(sd), "sess-b")
    assert "No run is on record" not in text
    assert "Run state:" in text


def test_hook_passes_the_session_id():
    assert 'continuation "$SL_SD" "$sid"' in (ROOT / "hooks" / "session-start").read_text(encoding="utf-8")
