"""#1558: finish folds the open commit_task scope blocks of a run into one feedback entry."""
from __future__ import annotations

import json
import sys

import pytest

from test_run_scripts import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import feedback  # noqa: E402
import finish  # noqa: E402


def scope(file, **kw):
    return {"kind": "exception", "agent": "commit_task", "file": file, "line": 0,
            "context": "T2: change outside Owns; nothing committed", **kw}


def write_log(path, entries):
    path.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")


EXAMPLE = [scope("src/a.py"), scope("src/b.py"), scope("src/a.py"),
           {"kind": "exception", "agent": "commit_task", "file": "src/c.py", "line": 3,
            "context": "T2: ImportError: x; nothing committed"}]


def test_scope_blocks_fold_into_one_entry(tmp_path, monkeypatch):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "prime.md").write_text("p\n", encoding="utf-8")
    (sd / "progress.md").write_text("", encoding="utf-8")
    write_log(sd / "incidents.jsonl", EXAMPLE)
    calls = []
    monkeypatch.setattr(feedback, "add_auto", lambda tool, kind, target, version, **kw: calls.append((tool, kind, target)) or True)
    monkeypatch.setattr(finish, "drop_trees", lambda sd: None)
    monkeypatch.chdir(tmp_path)
    assert finish.main(["--plan", str(sd)]) == 0
    assert len(calls) == 2
    assert calls[0][2].startswith("scope blocks: 2 files outside Owns")


def test_auto_stops_example(tmp_path):
    log = tmp_path / "i.jsonl"
    write_log(log, EXAMPLE)
    assert finish.auto_stops(log) == [
        ("exception", "commit_task", "scope blocks: 2 files outside Owns (src/a.py, src/b.py)", ""),
        ("exception", "commit_task", "src/c.py:3 ImportError: x", "")]


def test_more_than_three_names_say_more(tmp_path):
    log = tmp_path / "i.jsonl"
    write_log(log, [scope(f"f{i}") for i in range(1, 6)])
    assert finish.auto_stops(log)[0][2] == "scope blocks: 5 files outside Owns (f1, f2, f3, +2 more)"
    write_log(log, [scope("f1")])
    assert finish.auto_stops(log)[0][2] == "scope blocks: 1 file outside Owns (f1)"


def test_resolved_block_is_no_stop(tmp_path):
    log = tmp_path / "i.jsonl"
    write_log(log, [scope("f1", resolution="fixed"), scope("f2")])
    assert finish.auto_stops(log)[0][2] == "scope blocks: 1 file outside Owns (f2)"


def test_stops_line_still_counts_each_block(tmp_path):
    log = tmp_path / "i.jsonl"
    write_log(log, [EXAMPLE[0], EXAMPLE[1], EXAMPLE[3]])
    assert finish.stops_line(finish.read_stops(log)) == "superlite stops this run: 3 exception (commit_task)"


def test_scope_block_with_space_in_name_folds(tmp_path):
    log = tmp_path / "i.jsonl"
    write_log(log, [scope("src/my file.py"), scope("src/b.py"),
                    {"kind": "exception", "agent": "commit_task", "file": "src/c.py", "line": 3,
                     "context": "T2: ; nothing committed"}])
    assert finish.auto_stops(log) == [
        ("exception", "commit_task", "scope blocks: 2 files outside Owns (src/my file.py, src/b.py)", ""),
        ("exception", "commit_task", "src/c.py:3", "")]


def finish_run(sd, monkeypatch, calls, ok=True):
    monkeypatch.setattr(feedback, "add_auto", lambda tool, kind, target, version, **kw: calls.append(target) or ok)
    monkeypatch.setattr(finish, "drop_trees", lambda sd: None)
    assert finish.main(["--plan", str(sd)]) == 0


def run_folder(tmp_path, entries):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "prime.md").write_text("p\n", encoding="utf-8")
    (sd / "progress.md").write_text("", encoding="utf-8")
    write_log(sd / "incidents.jsonl", entries)
    return sd


def test_second_finish_logs_no_second_scope_entry(tmp_path, monkeypatch):
    sd = run_folder(tmp_path, [scope("src/a.py")])
    monkeypatch.chdir(tmp_path)
    calls = []
    finish_run(sd, monkeypatch, calls)
    with (sd / "incidents.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(scope("src/b.py")) + "\n")
    finish_run(sd, monkeypatch, calls)
    assert [c for c in calls if c.startswith("scope blocks")] == ["scope blocks: 1 file outside Owns (src/a.py)"]
    assert "commit_task|exception|scope blocks" in json.loads((sd / "finish-auto.json").read_text())


def test_failed_scope_entry_is_written_by_the_next_finish(tmp_path, monkeypatch):
    sd = run_folder(tmp_path, [scope("src/a.py")])
    monkeypatch.chdir(tmp_path)
    calls = []
    finish_run(sd, monkeypatch, calls, ok=False)
    finish_run(sd, monkeypatch, calls, ok=True)
    assert len(calls) == 2


def test_block_resolved_later_is_no_stop(tmp_path):
    log = tmp_path / "i.jsonl"
    row = {"kind": "exception", "agent": "commit_task", "file": "src/a.py", "line": 3,
           "context": "T2: ImportError: x; nothing committed"}
    write_log(log, [row, {**row, "resolution": "resolved"}])
    assert finish.read_stops(log) == []
    assert finish.stops_line(finish.read_stops(log)) is None
    assert finish.auto_stops(log) == []
    write_log(log, [row, {**row, "resolution": "resolved"}, row])
    assert finish.auto_stops(log) == [("exception", "commit_task", "src/a.py:3 ImportError: x", "")]


def test_resolution_by_incident_resolve_closes_the_block(tmp_path):
    log = tmp_path / "i.jsonl"
    row = {"kind": "exception", "agent": "commit_task", "file": "src/a.py", "line": 3,
           "context": "T2: ImportError: x; nothing committed"}
    done = {"kind": "exception", "agent": "coordinator", "file": "src/a.py", "line": 3,
            "context": "accepted: fine", "resolution": "accepted"}
    write_log(log, [row, done])
    assert finish.read_stops(log) == []
    assert finish.auto_stops(log) == []
