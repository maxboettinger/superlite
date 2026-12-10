"""#1580: finish counts Ruling lines of notes.md and accepted or wontfix incident resolutions."""
from __future__ import annotations

import json
import sys

from helpers import SCRIPTS
from helpers.run_scripts import run

sys.path.insert(0, str(SCRIPTS))
import finish  # noqa: E402


def res(resolution, context, agent="coordinator"):
    return {"file": "a.py", "line": 3, "context": context, "resolution": resolution, "agent": agent}


def out_for(tmp_path, ledger="", notes=None, entries=()):
    (tmp_path / "progress.md").write_text(ledger, encoding="utf-8")
    if notes is not None:
        (tmp_path / "notes.md").write_text(notes, encoding="utf-8")
    log = tmp_path / "incidents.jsonl"
    log.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
    return run("finish", "--ledger", tmp_path / "progress.md", "--log", log).stdout


def test_resolution_rulings_example(tmp_path):
    log = tmp_path / "i.jsonl"
    log.write_text(json.dumps(res("accepted", "accepted: flaky on CI, kept")) + "\n", encoding="utf-8")
    assert finish.resolution_rulings(log) == ["flaky on CI, kept (incident a.py:3, accepted)"]


def test_notes_and_accepted_resolutions_count(tmp_path):
    out = out_for(tmp_path, "Ruling: from progress\n",
                  "```\nRuling: fenced\n```\nRuling: [scope] x\n",
                  [res("accepted", "accepted: flaky on CI, kept"),
                   res("fixed", "fixed: done"),
                   res("accepted", "T1: change outside Owns", agent="commit_task")])
    assert "rulings: 3\n" in out
    assert "scope rulings: 1\n" in out
    assert "- flaky on CI, kept (incident a.py:3, accepted)" in out
    assert "fenced" not in out and "done" not in out


def test_duplicate_ruling_counts_once(tmp_path):
    out = out_for(tmp_path, "Ruling: same\n", "Ruling: same\n")
    assert "rulings: 1\n" in out


def test_zero_rulings_hint_names_the_command(tmp_path):
    out = out_for(tmp_path)
    assert ("rulings: 0\n- none recorded: finish reads Ruling: lines in progress.md, notes.md, the plan and spec.md, "
            'and incidents closed with sl incident resolve --file F --line N --resolution accepted --ruling "TEXT" '
            "(or wontfix)\n") in out
