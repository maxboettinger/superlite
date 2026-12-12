"""Fleet worker reports and the final review."""
from __future__ import annotations

import json
import pytest
import time
from pathlib import Path

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from helpers import SCRIPTS
from helpers.fleet import FakeHerdr, fleet, fleet_io_world, io, REAL, world

from unit.fleet_support import _argv, _worker, on, repos

from superlite.backlog import brief as backlog_brief
from superlite.core import state
from superlite.fleet import (
    cli as fleet_cli, io as fleet_io, mcp as fleet_mcp, report as fleet_report, state as fleet_state,
)
from superlite.gitops import run_archive


# --- fleet_final_review_kept_1559 -----------------------------------------------------------------------------------

FR = {"role": "final-reviewer", "one_turn": True}


def run(world, w, text, source="screen", label="FR"):
    d = world.sd / "fleet" / "reports"; d.mkdir(parents=True, exist_ok=True)
    jp, mp = d / "FR.json", d / "FR.md"
    return io._result(world.sd, "W7", w, text, source, label, jp, mp), jp


def kept(world):
    p = world.sd / run_archive.FINAL_REVIEWS
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def test_screen_report_without_stop_is_kept(fleet_io_world):
    run(fleet_io_world, FR, "All good.\nVerdict: APPROVED")
    (line,) = kept(fleet_io_world)
    assert line["agent_id"] == "W7" and line["last"].startswith("Verdict: APPROVED")
    assert line["branch"] == run_archive.branch_of(fleet_io_world.sd)


def test_changes_requested_is_kept(fleet_io_world):
    run(fleet_io_world, FR, "Fix it.\nVerdict: CHANGES_REQUESTED")
    (line,) = kept(fleet_io_world)
    assert line["last"].startswith("Verdict: CHANGES_REQUESTED")


def test_kept_verdict_names_the_reviewed_head(fleet_io_world):  # #1970: a later round overwrites final-review.json
    record = {"root": str(fleet_io_world.proj), "t": 1, "dirty": False}
    for label, head, text in (("FR", "a" * 40, "Verdict: CHANGES_REQUESTED"), ("FR2", "b" * 40, "Verdict: APPROVED")):
        (fleet_io_world.sd / "final-review.json").write_text(json.dumps({**record, "head": head, "label": label}))
        run(fleet_io_world, FR, text, label=label)
    assert [(d["label"], d["head"], d["dirty"], d["verdict"]) for d in kept(fleet_io_world)] == [
        ("FR", "a" * 40, False, "CHANGES_REQUESTED"), ("FR2", "b" * 40, False, "APPROVED")]


def test_verdict_of_another_round_names_no_head(fleet_io_world):
    (fleet_io_world.sd / "final-review.json").write_text(json.dumps({"head": "a" * 40, "root": "/r", "label": "FR9", "t": 1, "dirty": False}))
    run(fleet_io_world, FR, "Verdict: APPROVED")
    (line,) = kept(fleet_io_world)
    assert "head" not in line


def test_other_roles_keep_nothing(fleet_io_world):
    run(fleet_io_world, {"role": "implementer"}, "Status: DONE")
    run(fleet_io_world, FR, "Status: BLOCKED")
    assert kept(fleet_io_world) == []


def test_keep_failure_never_fails_the_report(fleet_io_world, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(run_archive, "keep_review", boom)
    (rep, _, _), jp = run(fleet_io_world, FR, "Verdict: APPROVED")
    assert jp.exists() and rep["status"] == "APPROVED"


# --- fleet_final_reviewer_note_1693 ---------------------------------------------------------------------------------
# #1693: `fleet spawn --role final-reviewer --brief F --note FILE` appends FILE to F under ## Coordinator notes.

USAGE = "error: --note is for --for-review, --package or --role final-reviewer --brief F"
HEAD = "## Coordinator notes"


def _setup(world, monkeypatch):
    from superlite.fleet import io as fleet_io
    fleet_cli.main(["on"])
    packet, note = world.proj / "packet.md", world.proj / "n.md"
    packet.write_text("PACKET\n")
    note.write_text("check the seam X\n")
    seen = {"spawn": [], "send": []}

    def spawn(*a, **k):
        seen["spawn"].append(packet.read_text())
        return {"id": "W1"}

    def send_brief(sd, wid, brief, *a, **k):
        seen["send"].append(Path(brief).read_text())

    monkeypatch.setattr(fleet_cli, "spawn", spawn)
    monkeypatch.setattr(fleet_io, "send_brief", send_brief)
    monkeypatch.setattr(fleet_cli, "_placed", lambda *a, **k: None)
    args = ["spawn", "--role", "final-reviewer", "--brief", str(packet), "--note", str(note), "--plan", str(world.sd)]
    return packet, note, seen, args


def test_add_note_examples(tmp_path):
    p = tmp_path / "b.md"
    p.write_text("PACKET\n")
    assert fleet_cli.add_note(p, "check X\n") is True
    want = f"PACKET\n\n{HEAD}\n\nThese notes add to the review packet above; review everything it lists all the same, and answer each note in a finding or a Checked: line.\n\ncheck X\n"
    assert p.read_text() == want
    assert fleet_cli.add_note(p, "check X\n") is False
    assert p.read_text() == want
    assert fleet_cli.add_note(p, "  \n") is False
    assert p.read_text() == want


def test_final_reviewer_note_reaches_sent_brief(world, monkeypatch):
    _, _, seen, args = _setup(world, monkeypatch)
    assert fleet_cli.main(args) == 0
    sent = seen["send"][0]
    assert sent.startswith("PACKET")
    assert sent.endswith(f"{HEAD}\n\n{fleet_cli.FINAL_NOTE_INTRO}\n\ncheck the seam X\n")


def test_note_is_in_brief_before_spawn(world, monkeypatch):
    _, _, seen, args = _setup(world, monkeypatch)
    assert fleet_cli.main(args) == 0
    assert "check the seam X" in seen["spawn"][0]


def test_note_stays_last_after_plan_constraints(world, monkeypatch):
    plan = Path(world.plan)
    plan.write_text("Global constraints:\n- Every check runs on the build machine.\n\n" + plan.read_text())
    _, _, seen, args = _setup(world, monkeypatch)
    args[args.index("--plan") + 1] = str(plan)
    assert fleet_cli.main(args) == 0
    sent = seen["send"][0]
    assert "- Every check runs on the build machine." in sent
    assert sent.endswith(f"{HEAD}\n\n{fleet_cli.FINAL_NOTE_INTRO}\n\ncheck the seam X\n")


def test_second_spawn_same_note_adds_one_block(world, monkeypatch):
    packet, _, _, args = _setup(world, monkeypatch)
    assert fleet_cli.main(args) == 0
    assert fleet_cli.main(args) == 0
    assert packet.read_text().count(HEAD) == 1


def test_final_reviewer_note_without_brief_is_exit_2(world, capsys):
    fleet_cli.main(["on"])
    note = world.proj / "n.md"
    note.write_text("x\n")
    n = len(world.fh.calls)
    assert fleet_cli.main(["spawn", "--role", "final-reviewer", "--note", str(note), "--plan", str(world.sd)]) == 2
    assert USAGE in capsys.readouterr().err
    assert len(world.fh.calls) == n


def test_research_note_is_exit_2(world, capsys):
    fleet_cli.main(["on"])
    note, brief = world.proj / "n.md", world.proj / "brief.md"
    note.write_text("x\n")
    brief.write_text("Look.\nOutput: out.md\n")
    assert fleet_cli.main(["spawn", "--role", "research", "--brief", str(brief), "--note", str(note), "--plan", str(world.sd)]) == 2
    assert USAGE in capsys.readouterr().err
    assert brief.read_text() == "Look.\nOutput: out.md\n"


def test_unwritable_brief_is_exit_2(world, monkeypatch, capsys):
    packet, _, seen, args = _setup(world, monkeypatch)

    def deny(*a, **k):
        raise PermissionError("denied")

    monkeypatch.setattr(fleet_cli, "add_note", deny)
    assert fleet_cli.main(args) == 2
    assert f"error: cannot add the note to brief {packet.resolve()}: denied" in capsys.readouterr().err
    assert seen["spawn"] == []


def test_add_note_keeps_private_brief_mode(tmp_path):
    import os
    p = tmp_path / "b.md"
    p.write_text("PACKET\n")
    p.chmod(0o600)
    old = os.umask(0o022)
    try:
        assert fleet_cli.add_note(p, "check X\n") is True
    finally:
        os.umask(old)
    assert (p.stat().st_mode & 0o777) == 0o600


# --- fleet_report ---------------------------------------------------------------------------------------------------

def block(obj):
    return "```json\n" + json.dumps(obj) + "\n```"


GOOD = {"status": "DONE", "files": ["src/a.py"], "tests": "3 passed", "red": "", "reds": {}, "findings": [], "summary": "ok", "concerns": []}
FINDING = {"file": "src/a.py", "line": 12, "problem": "off by one", "fix": "use <=", "tier": 1}
EMPTY = {"files": [], "tests": "", "red": "", "reds": {}, "findings": [], "summary": "", "concerns": [], "valid": False}


def test_json_block_wins():
    assert fleet_report.parse("Status: DONE\n" + block(GOOD)) == {**GOOD, "valid": True}


def test_last_block_counts_and_status_comes_from_json():
    text = block({**GOOD, "status": "BLOCKED"}) + "\nStatus: DONE\n" + block({**GOOD, "status": "DONE_WITH_CONCERNS", "findings": [FINDING]})
    r = fleet_report.parse(text)
    assert r["status"] == "DONE_WITH_CONCERNS" and r["findings"] == [FINDING] and r["valid"]


def test_final_reviewer_block_after_checked_lines():
    text = "Verdict: CHANGES_REQUESTED\nsrc/a.py:12 - off by one - use <= - tier 1\nChecked:\nT1 diff: read\n" + block(
        {"status": "CHANGES_REQUESTED", "files": [], "tests": "", "findings": [FINDING], "summary": "1 finding"})
    assert fleet_report.parse(text) == {"status": "CHANGES_REQUESTED", "files": [], "tests": "", "red": "", "reds": {}, "findings": [FINDING], "summary": "1 finding", "concerns": [], "valid": True}


@pytest.mark.parametrize("bad", [
    {**FINDING, "tier": "critical"}, {**FINDING, "tier": 4}, {**FINDING, "tier": True}, {**FINDING, "line": "12"},
    {k: v for k, v in FINDING.items() if k != "fix"}])
def test_bad_finding_breaks_the_block(bad):
    assert fleet_report.parse("Status: DONE\n" + block({**GOOD, "findings": [bad]})) == {"status": "DONE", **EMPTY}


def test_unknown_json_status_and_broken_json_fall_back():
    assert fleet_report.parse("Status: BLOCKED - no db\n" + block({**GOOD, "status": "FINISHED"}))["status"] == "BLOCKED"
    assert fleet_report.parse("Status: NEEDS_CONTEXT\n```json\n{not json\n```") == {"status": "NEEDS_CONTEXT", **EMPTY}


def test_verdict_lines_become_findings_without_a_block():
    text = "Verdict: CHANGES_REQUESTED\nsrc/a.py:12 - off by one - use <= - tier 1\n- src/b.py:3 - crash on empty - guard it - tier 3\nChecked:\nT1 diff: read"
    assert fleet_report.parse(text) == {"status": "CHANGES_REQUESTED", "files": [], "tests": "", "red": "", "reds": {}, "summary": "", "concerns": [], "valid": False,
                              "findings": [{**FINDING, "quote": ""}, {"file": "src/b.py", "line": 3, "problem": "crash on empty", "fix": "guard it", "tier": 3, "quote": ""}]}
    assert fleet_report.parse("Verdict: APPROVED") == {"status": "APPROVED", **EMPTY}


def test_status_regexes_then_unknown():
    assert fleet_report.parse("T3: DONE, all green", "T3")["status"] == "DONE"
    assert fleet_report.parse("Here you go.\nT4 gallery: BLOCKED by the API", "T4")["status"] == "BLOCKED"
    assert fleet_report.parse("no status here") == {"status": "UNKNOWN", **EMPTY}
    assert fleet_report.parse("") == {"status": "UNKNOWN", **EMPTY}


def test_screen_text_never_parses_json():
    assert fleet_report.parse("Status: DONE\n" + block({**GOOD, "status": "BLOCKED"}), allow_json=False) == {"status": "DONE", **EMPTY}


@pytest.mark.parametrize("text", ["```json\n" + "[" * 5000 + "\n```", "```json\n[1, 2]\n```", "```json\n\"x\"\n```",
                                  "\x00﻿" * 1000, '```json\n{"status": "DONE", "findings": {}}\n```'])
def test_parse_never_raises(text):
    assert fleet_report.parse(text)["status"] in fleet_report.STATUSES + ("UNKNOWN",)


def test_brief_messages():
    m = fleet_report.brief_message("fixer", "/r/.superlite/briefs/fix-F-T1-1.md")
    assert m.startswith("Read /r/.superlite/briefs/fix-F-T1-1.md and do what it says. End your reply with the line `Status: <DONE|DONE_WITH_CONCERNS|NEEDS_CONTEXT|BLOCKED>`")
    assert '"tier": <1|2|3>' in m and "only the findings still open" in m and "\n" not in m
    f = fleet_report.brief_message("final-reviewer", "/r/.superlite/review-packet.md")
    assert f.startswith("Review the packet /r/.superlite/review-packet.md as your instructions say.")
    assert "<APPROVED|CHANGES_REQUESTED>" in f and "Checked:" in f and "300-word cap" in f and "Status:" not in f and "\n" not in f


# --- fleet_report_home_986 ------------------------------------------------------------------------------------------
# #986: a worker's report is filed in the run that spawned it (its record's state_dir).

def run_report_home(tmp_path, name):
    d = tmp_path / name / ".superlite"; d.mkdir(parents=True); return d


def patch_finish(monkeypatch):
    for n in ("pane_label", "pane_title", "_tel_finish", "_ready", "_stop_worker"):
        if hasattr(fleet_io, n):
            monkeypatch.setattr(fleet_io, n, lambda *a, **k: None)


def test_report_dir_examples(tmp_path):
    A, B = run_report_home(tmp_path, "A"), run_report_home(tmp_path, "B")
    assert fleet_io.report_dir(A, {"state_dir": str(B)}) == B / "fleet" / "reports"
    (B / "remote" / "W3").mkdir(parents=True)
    assert fleet_io.report_dir(A, {"machine": "m1", "state_dir": str(B / "remote" / "W3")}) == B / "fleet" / "reports"
    assert fleet_io.report_dir(".superlite", {"state_dir": str(tmp_path / "gone" / ".superlite")}) == Path(".superlite/fleet/reports")
    assert fleet_io.report_dir(".superlite", {}) == Path(".superlite/fleet/reports")


def test_same_run_paths_unchanged(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".superlite").mkdir()
    assert fleet_io.report_dir(".superlite", {"state_dir": str((tmp_path / ".superlite").resolve())}) == Path(".superlite/fleet/reports")


def test_gone_run_falls_back(tmp_path, monkeypatch):
    A = run_report_home(tmp_path, "A"); patch_finish(monkeypatch)
    fleet_io._finish(A, "W1", {"task": "T1", "state_dir": str(tmp_path / "gone" / ".superlite"), "role": "implementer"}, "Status: DONE\n", "transcript")
    assert (A / "fleet" / "reports" / "T1.json").is_file()


def test_finish_files_report_in_worker_run(tmp_path, monkeypatch, capsys):
    A, B = run_report_home(tmp_path, "A"), run_report_home(tmp_path, "B"); patch_finish(monkeypatch)
    rep = fleet_io._finish(A, "W1", {"task": "T1", "state_dir": str(B), "role": "implementer"}, "Status: DONE\n", "transcript")
    assert (B / "fleet/reports/T1.md").is_file() and (B / "fleet/reports/T1.json").is_file()
    assert not (A / "fleet" / "reports" / "T1.json").exists() and not (A / "fleet" / "reports" / "T1.md").exists()
    assert str(B / "fleet/reports/T1.json") in capsys.readouterr().out
    assert str(rep["report"]) == str(B / "fleet/reports/T1.json")


def test_layer_report_in_worker_run(tmp_path, monkeypatch):
    A, B = run_report_home(tmp_path, "A"), run_report_home(tmp_path, "B"); patch_finish(monkeypatch)
    fleet_io._finish_layer(A, "W2", {"task": "L1", "state_dir": str(B)}, {"status": "PASS", "exit": 0, "log": "x.log", "last": "ok"})
    assert json.loads((B / "fleet/reports/L1.json").read_text())["status"] == "PASS"


def test_collected_line_names_worker_run(tmp_path, capsys):
    A, B = run_report_home(tmp_path, "A"), run_report_home(tmp_path, "B")
    assert fleet_io._collected(A, "W1", {"state": "ready", "last_task": "T1", "state_dir": str(B)}) is True
    assert capsys.readouterr().out.strip() == f"W1 T1 already collected: {B}/fleet/reports/T1.json"


def test_fleet_report_reads_worker_run(tmp_path, capsys):
    A, B = run_report_home(tmp_path, "A"), run_report_home(tmp_path, "B")
    (A / "fleet.json").write_text(json.dumps({"workers": {"W1": {"state": "ready", "last_task": "T1", "state_dir": str(B)}}}))
    (B / "fleet" / "reports").mkdir(parents=True); (B / "fleet/reports/T1.md").write_text("hello")
    assert fleet_cli._report(Path(A), ["W1"]) == 0
    assert capsys.readouterr().out.strip() == "hello"
    assert fleet_cli._report(Path(A), ["T1"]) == 0
    assert capsys.readouterr().out.strip() == "hello"


# --- fleet_report_labelled_500 --------------------------------------------------------------------------------------
# Labelled-line worker reports parse in full (#500).

ROOT = Path(__file__).resolve().parents[2]
LAB = ("Status: DONE_WITH_CONCERNS\n\nFiles changed:\n- `skills/a.py`\n- tests/test_a.py: new cases\n* docs/a.md\n\n"
       "Test: tests (fast): 37 passed, 0 failed\nRed run: tests (fast): 2 failed\nConcerns:\n- slow path untested\n- **name clash** with b.py\n")


def test_labelled_task_report_parses_in_full():
    assert fleet_report.parse(LAB) == {"status": "DONE_WITH_CONCERNS", "files": ["skills/a.py", "tests/test_a.py", "docs/a.md"],
                             "tests": "tests (fast): 37 passed, 0 failed", "red": "tests (fast): 2 failed", "reds": {}, "findings": [],
                             "summary": "", "concerns": ["slow path untested", "name clash with b.py"], "valid": False}


def test_bold_and_inline_labels():
    r = fleet_report.parse("**Status:** DONE\n**Files changed:** `a.py`, b.py\n**Tests:** `sl run_tests --fast t.py` -> 3 passed\n"
                 "**Summary:** added x\n**Open questions:** none\n")
    assert r["status"] == "DONE" and r["files"] == ["a.py", "b.py"]
    assert r["tests"] == "`sl run_tests --fast t.py` -> 3 passed" and r["summary"] == "added x" and r["concerns"] == []


def test_empty_label_takes_next_items():
    r = fleet_report.parse("Status: DONE\nTest:\n- tests (fast): 5 passed, 0 failed\nFiles:\n1. a.py\n2. b.py\n")
    assert r["tests"] == "tests (fast): 5 passed, 0 failed" and r["files"] == ["a.py", "b.py"]


def test_two_test_lines_join():
    r = fleet_report.parse("Status: DONE\nTest command: sl run_tests --fast t.py\nTest result: 4 passed, 0 failed\n")
    assert r["tests"] == "sl run_tests --fast t.py; 4 passed, 0 failed"


def test_crlf_labels():
    r = fleet_report.parse("Status: DONE\r\nFiles changed:\r\n- a.py\r\nTest: 1 passed\r\n")
    assert r["files"] == ["a.py"] and r["tests"] == "1 passed"


def test_labels_inside_fences_ignored():
    r = fleet_report.parse("Status: BLOCKED\n```\nFiles changed: x.py\nConcerns: y\n```\n")
    assert r["files"] == [] and r["concerns"] == [] and r["status"] == "BLOCKED"


def test_none_words_dropped():
    r = fleet_report.parse("Status: DONE\nFiles changed: none\nConcerns: n/a\n")
    assert r["files"] == [] and r["concerns"] == []


def test_finding_lines_in_a_status_report():
    r = fleet_report.parse("Status: DONE_WITH_CONCERNS\n- src/a.py:12 - off by one - use <= - tier 1\n")
    assert r["findings"] == [{"file": "src/a.py", "line": 12, "problem": "off by one", "fix": "use <=", "tier": 1, "quote": ""}]


def test_json_block_wins_and_carries_concerns():
    assert fleet_report.parse("Status: DONE\nConcerns:\n- flaky timer\n" + block(GOOD)) == {**GOOD, "concerns": ["flaky timer"], "valid": True}
    assert fleet_report.parse("Status: DONE\n" + block({**GOOD, "concerns": ["c1"]}))["concerns"] == ["c1"]
    r = fleet_report.parse("Status: DONE\n" + block({**GOOD, "concerns": "c1"}))
    assert r["valid"] and r["concerns"] == []


def test_long_reply_is_linear():
    t = time.monotonic()
    r = fleet_report.parse("Status: DONE\nFiles changed:\n" + "- a.py\n" * 20000)
    assert r["files"] == ["a.py"] and time.monotonic() - t < 2


def test_brief_message_full():
    p = "/r/p.md"
    assert fleet_report.brief_message("final-reviewer", p, full=True) == (
        "Review the packet /r/p.md as your instructions say. Full review: the packet's FAST PATH line does not apply; "
        "review every section and the diff. " + fleet_report.REVIEW)
    assert fleet_report.brief_message("fixer", "/r/b.md", full=True) == "Read /r/b.md and do what it says. " + fleet_report.WORK
    assert "\n" not in fleet_report.brief_message("final-reviewer", p, full=True)
    assert fleet_report.brief_message("final-reviewer", p) == fleet_report.brief_message("final-reviewer", p, full=False)


def test_result_line_after_test_command_joins_tests():
    r = fleet_report.parse("Status: DONE\nTest command: `sl run_tests --fast t.py`\nResult: `tests (fast): 42 passed, 0 failed`\n")
    assert r["tests"] == "`sl run_tests --fast t.py`; `tests (fast): 42 passed, 0 failed`"


def test_bulleted_label_like_line_under_open_label_is_an_item():
    r = fleet_report.parse("Status: DONE_WITH_CONCERNS\nTest: 3 passed\nConcerns:\n- Tests: flaky on ci\n- slow\n")
    assert r["concerns"] == ["Tests: flaky on ci", "slow"] and r["tests"] == "3 passed"


def test_blank_line_after_empty_label_keeps_it_open():
    r = fleet_report.parse("Status: DONE\nFiles changed:\n\n- a.py\n- b.py\n\nTest: 1 passed\n")
    assert r["files"] == ["a.py", "b.py"] and r["tests"] == "1 passed"


def test_all_bulleted_report_labels_close_sibling_labels():
    r = fleet_report.parse("Status: DONE\n- Files changed: a.py, b.py\n- Tests: 3 passed\n- Red run: none\n- Open questions: none\n")
    assert r["files"] == ["a.py", "b.py"] and r["tests"] == "3 passed" and r["concerns"] == []


def test_deeper_bulleted_label_like_line_stays_an_item():
    r = fleet_report.parse("Status: DONE_WITH_CONCERNS\n- Concerns:\n - Tests: slow path untested\n")
    assert r["concerns"] == ["Tests: slow path untested"] and r["tests"] == ""


# --- fleet_report_last_status_1180 ----------------------------------------------------------------------------------

def test_last_status_line_wins():
    assert fleet_report.parse("Quoting the brief: Status: DONE once merge printed shipped\nStatus: BLOCKED merge denied")["status"] == "BLOCKED"


def test_status_then_hook_text():
    text = "Summary: shipped\nStatus: DONE\n\n> Uncommitted work. Do /commit-merge now?\nBranch x changes 3 files with no final review"
    assert fleet_report.parse(text)["status"] == "DONE"


def test_first_line_token_still_read():
    assert fleet_report.parse("T4 gallery: DONE")["status"] == "DONE"


def test_label_fallback_still_read():
    assert fleet_report.parse("work log\nT4: NEEDS_CONTEXT on the API", "T4")["status"] == "NEEDS_CONTEXT"


def test_needs_decision_last():
    assert fleet_report.parse("Status: DONE planned earlier\nWrote question.json.\nStatus: NEEDS_DECISION")["status"] == "NEEDS_DECISION"


FENCE = "`" * 3


def test_fenced_quote_after_status_ignored():
    text = f"Status: BLOCKED merge denied\n\nThe hook printed:\n{FENCE}\nStatus: DONE\n{FENCE}"
    assert fleet_report.parse(text)["status"] == "BLOCKED"


def test_broken_json_block_keeps_status_line():
    finding = '{"file": "a.py", "line": 1, "problem": "p", "fix": "f", "tier": "2", "quote": "Status: DONE"}'  # tier as text breaks the block
    text = f'Status: DONE_WITH_CONCERNS\n{FENCE}json\n{{"status": "DONE_WITH_CONCERNS", "findings": [{finding}]}}\n{FENCE}'
    rep = fleet_report.parse(text)
    assert rep["valid"] is False and rep["status"] == "DONE_WITH_CONCERNS"


def test_mid_line_mention_after_status_ignored():
    text = "**Status:** DONE_WITH_CONCERNS\nOpen questions: the hook prints `Status: DONE` even on failure"
    assert fleet_report.parse(text)["status"] == "DONE_WITH_CONCERNS"


def test_fully_fenced_report_still_read():
    assert fleet_report.parse(f"work log\n{FENCE}\nStatus: BLOCKED by the API\n{FENCE}")["status"] == "BLOCKED"


def test_screen_glyph_line_beats_wrapped_prompt():
    screen = "  Reply in at most 200 words, starting with\n  `Status: DONE / DONE_WITH_CONCERNS / NEEDS_CONTEXT / BLOCKED`\n⏺ Status: BLOCKED merge denied"
    assert fleet_report.parse(screen, allow_json=False)["status"] == "BLOCKED"


# --- fleet_report_none_1305 -----------------------------------------------------------------------------------------
# None words in a worker's report read as no entry (#1305).

NONE_TRUE = ["none", "none.", "None.", "(none).", "n/a.", "-", "None;", "**none.**", "`none`"]
NONE_FALSE = ["none - see T3", "nonexistent file", ""]


@pytest.mark.parametrize("word", NONE_TRUE)
def test_none_helper(word):
    assert fleet_report._none(word) is True


@pytest.mark.parametrize("word", NONE_FALSE)
def test_none_helper_rejects(word):
    assert fleet_report._none(word) is False


@pytest.mark.parametrize("word", NONE_TRUE)
def test_labelled_concerns_none_is_zero(word):
    assert fleet_report.parse(f"Status: DONE\nConcerns: {word}\n")["concerns"] == []


def test_json_concerns_filtered():
    base = {"status": "DONE", "files": [], "tests": "", "summary": "s", "findings": []}
    assert fleet_report.parse(block({**base, "concerns": ["none."]}))["concerns"] == []
    assert fleet_report.parse("Concerns: real\n" + block({**base, "concerns": ["none."]}))["concerns"] == []
    assert fleet_report.parse(block({**base, "concerns": ["None.", "real one"]}))["concerns"] == ["real one"]


def test_json_without_concerns_falls_back_to_labelled():
    obj = {"status": "DONE", "files": [], "tests": "", "summary": "s", "findings": []}
    assert fleet_report.parse("Concerns: real one\n" + block(obj))["concerns"] == ["real one"]


def test_labelled_files_none():
    assert fleet_report.parse("Status: DONE\nFiles changed: none.\n")["files"] == []


# --- fleet_report_path_1094 -----------------------------------------------------------------------------------------
# fleet spawn refuses a brief that names the worker's own report file, which fleet wait overwrites with its reply (#1094).

def _brief(world, text, name="R1.md"):
    b = world.sd / "briefs" / name; b.parent.mkdir(exist_ok=True); b.write_text(text)
    return b


@pytest.mark.parametrize("form", ["{sd}/fleet/reports/R1.md", ".superlite/fleet/reports/R1.md", "fleet/reports/R1.json",
                                  "`{sd}/fleet/reports/R1.md`", "file://{sd}/fleet/reports/R1.md"])
def test_relative_and_absolute_forms_are_refused(world, form):
    tok = form.format(sd=world.sd).strip("`").removeprefix("file://")
    b = _brief(world, f"Write your full report to {form.format(sd=world.sd)}.\n")
    rd = world.sd.resolve() / "fleet" / "reports"
    assert fleet_cli.report_refusal(world.sd, b, "R1", world.proj) == (
        f"error: brief {b.resolve()} names {tok}: fleet wait saves the worker's reply as {rd}/R1.md and {rd}/R1.json "
        f"and would overwrite a report the worker writes there; name another file, such as {rd}/R1-full.md (#1094)")


def test_other_reports_are_not_refused(world):
    b = _brief(world, f"Read {world.sd}/fleet/reports/R2.md and fleet/reports/R10.md, write {world.sd}/fleet/reports/R1-full.md "
                      f"and {world.sd}/fleet/reports/R1.md.bak; the folder is {world.sd}/fleet/reports/.\n")
    assert fleet_cli.report_refusal(world.sd, b, "R1", world.proj) is None


def test_batch_label_reserves_its_first_id(world):
    b = _brief(world, "Write fleet/reports/T3.md when done.\n")
    assert fleet_cli.report_refusal(world.sd, b, "T3,T4", world.proj).endswith("(#1094)")
    assert fleet_cli.report_refusal(world.sd, b, "T4,T3", world.proj) is None


def test_spawn_refuses_before_any_pane(world, capsys):
    fleet_cli.main(["on"])
    b = _brief(world, f"Write your full report to {world.sd}/fleet/reports/R1.md.\n")
    n = len(world.fh.calls)
    assert fleet_cli.main(["spawn", "--role", "research", "--brief", str(b), "--plan", str(world.sd)]) == 2
    assert "(#1094)" in capsys.readouterr().err
    assert len(world.fh.calls) == n
    assert json.loads((world.sd / "fleet.json").read_text()).get("workers", {}) == {}


def test_label_flag_moves_the_reserved_name(world, monkeypatch):
    fleet_cli.main(["on"])
    b = _brief(world, f"Write your full report to {world.sd}/fleet/reports/R1.md.\n")
    monkeypatch.setattr(fleet_cli, "spawn", lambda *a, **k: {"id": "W1"})
    monkeypatch.setattr(fleet_io, "send_brief", lambda *a, **k: None)
    assert fleet_cli.main(["spawn", "--role", "research", "--brief", str(b), "--label", "R9", "--plan", str(world.sd)]) == 0


def test_docs_name_both_fixes():
    doc = (SCRIPTS.parents[2] / "docs" / "fleet.md").read_text(encoding="utf-8")
    assert "(#1094)" in doc and "(#1088)" in doc
    assert "(#1094)" in fleet_cli.__doc__


# --- fleet_report_planned_716 ---------------------------------------------------------------------------------------
# A planning lead's first message names `DONE planned: <plan path>`; other leads keep the worker contract (#716).

CTX = {"sl": "/x/sl", "repo": "o/r", "backlog_md": "/x/backlog.md", "titles": {"7": "Seven"}, "summaries": [],
       "approved": {"by": "AskUserQuestion", "time": "t"}, "text": "default"}
ONE = {"id": "B1", "topic": "t", "issues": [7], "files": ["a.py"], "decisions": []}
HEAD_REPORT_PLANNED = "End your reply with the line `Status: <DONE planned: <plan path>|DONE|DONE_WITH_CONCERNS|NEEDS_CONTEXT|BLOCKED>`"
JSON = "`, then one fenced json block"


def brief(tmp_path, phase=None, text="default"):
    p = tmp_path / "lead.md"
    p.write_text(backlog_brief.lead_brief(ONE, {**CTX, "text": text, "phase": phase, "plan": "docs/plans/p.md"}), encoding="utf-8")
    return str(p)


def test_planned_contract_names_done_planned():
    assert fleet_report.PLANNED.startswith(HEAD_REPORT_PLANNED)
    assert fleet_report.PLANNED.split(JSON, 1)[1] == fleet_report.WORK.split(JSON, 1)[1]
    assert fleet_report.PLANNED != fleet_report.WORK and "\n" not in fleet_report.PLANNED


def test_marker_is_the_plan_phase_end_line():
    assert fleet_report.PLANNED_END == "End: Status: DONE planned:"
    assert backlog_brief.PLAN_END.startswith(fleet_report.PLANNED_END)


@pytest.mark.parametrize("text", ["default", "lean"])
def test_plan_phase_lead_gets_planned(tmp_path, text):
    p = brief(tmp_path, "plan", text)
    assert fleet_report.brief_message("lead", p) == f"Read {p} and do what it says. {fleet_report.PLANNED}"


@pytest.mark.parametrize("phase", [None, "build"])
def test_single_and_build_lead_keep_work(tmp_path, phase):
    p = brief(tmp_path, phase)
    assert fleet_report.brief_message("lead", p) == f"Read {p} and do what it says. {fleet_report.LEAD_WORK}"


def test_marker_counts_only_at_line_start(tmp_path):
    p = tmp_path / "lead.md"
    p.write_text("Note: a planning lead ends End: Status: DONE planned: x\n    End: Status: DONE planned: y\n"
                 "End: Status: DONE once merge printed shipped\n", encoding="utf-8")
    assert fleet_report.brief_message("lead", str(p)).endswith(fleet_report.LEAD_WORK)


def test_unreadable_brief_keeps_work(tmp_path):
    assert fleet_report.brief_message("lead", str(tmp_path / "gone.md")) == f"Read {tmp_path / 'gone.md'} and do what it says. {fleet_report.LEAD_WORK}"
    assert fleet_report.brief_message("lead", str(tmp_path)).endswith(fleet_report.LEAD_WORK)


@pytest.mark.parametrize("role", ["implementer", "fixer"])
def test_other_roles_keep_work_on_a_plan_brief(tmp_path, role):
    p = brief(tmp_path, "plan")
    assert fleet_report.brief_message(role, p) == f"Read {p} and do what it says. {fleet_report.WORK}"


def test_research_keeps_research_work_on_a_plan_brief(tmp_path):
    p = brief(tmp_path, "plan")
    assert fleet_report.brief_message("research", p) == f"Read {p} and do what it says. {fleet_report.RESEARCH_WORK}"


def test_package_reviewer_keeps_work_plus_not_run_on_a_plan_brief(tmp_path):
    p = brief(tmp_path, "plan")
    assert fleet_report.brief_message("package-reviewer", p) == f"Read {p} and do what it says. {fleet_report.WORK} {fleet_report.NOT_RUN}"


def test_final_reviewer_unchanged(tmp_path):
    p = brief(tmp_path, "plan")
    assert fleet_report.brief_message("final-reviewer", p) == f"Review the packet {p} as your instructions say. {fleet_report.REVIEW}"


# --- fleet_report_quote ---------------------------------------------------------------------------------------------
# fleet_report: the optional quote of a finding.

LINE = "src/a.py:12 - off by one - use <= - tier 1"


def _findings(line: str) -> list:
    return fleet_report.parse("Verdict: CHANGES_REQUESTED\n" + line)["findings"]


def test_finding_line_with_quote():
    got = _findings(LINE + " - quote: `for i in range(n - 1):`")
    assert got == [{"file": "src/a.py", "line": 12, "problem": "off by one", "fix": "use <=", "tier": 1, "quote": "for i in range(n - 1):"}]


def test_finding_line_without_quote():
    assert _findings(LINE) == [{"file": "src/a.py", "line": 12, "problem": "off by one", "fix": "use <=", "tier": 1, "quote": ""}]


def test_quote_keeps_inner_dashes_and_tier_words():
    got = _findings(LINE + " - quote: `x = a - b  # - tier 2 - quote: y`")
    assert got[0]["tier"] == 1 and got[0]["fix"] == "use <="
    assert got[0]["quote"] == "x = a - b  # - tier 2 - quote: y"


def test_quote_without_backticks():
    assert _findings(LINE + " - quote: return None")[0]["quote"] == "return None"


def test_labelled_fallback_keeps_quote():
    got = fleet_report.parse("Status: DONE\n- src/a.py:3 - p - f - tier 2 - quote: `a = 1`")["findings"]
    assert got[0]["quote"] == "a = 1" and got[0]["tier"] == 2


def _block(quote) -> str:
    f = '{"file": "a.py", "line": 1, "problem": "p", "fix": "f", "tier": 1%s}' % (quote,)
    return '```json\n{"status": "APPROVED", "files": [], "tests": "", "findings": [%s], "summary": "s"}\n```' % f


def test_json_finding_quote_must_be_a_string():
    ok = fleet_report.parse(_block(', "quote": "x = 1"'))
    assert ok["valid"] and ok["findings"][0]["quote"] == "x = 1"
    assert fleet_report.parse(_block(""))["valid"]
    assert not fleet_report.parse(_block(', "quote": 5'))["valid"]


def test_review_and_work_templates_name_quote():
    for t in (fleet_report.REVIEW, fleet_report.WORK, fleet_report.WORK_BATCH):
        assert '"quote": "<the exact text of that source line>"' in t


# --- fleet_report_red_b65 -------------------------------------------------------------------------------------------
# Worker reports carry the red-run evidence as a `red` field (#405).

RED = "tests (fast): 0 passed, 1 failed"
GOOD_REPORT_RED = {"status": "DONE", "files": ["src/a.py"], "tests": "3 passed", "findings": [], "summary": "ok", "concerns": []}


def block_report_red(obj):
    return "```json\n" + json.dumps(obj) + "\n```\n"


def test_json_red_field_is_carried():
    assert fleet_report.parse("Status: DONE\n" + block_report_red({**GOOD_REPORT_RED, "red": RED})) == {**GOOD_REPORT_RED, "red": RED, "reds": {}, "valid": True}


def test_json_without_red_takes_the_red_run_line():
    r = fleet_report.parse("Red run: tests (fast): 0 passed, 2 failed\nStatus: DONE\n" + block_report_red(GOOD_REPORT_RED))
    assert r["valid"] and r["red"] == "tests (fast): 0 passed, 2 failed"


def test_empty_json_red_takes_the_red_run_line():
    r = fleet_report.parse("- Red run: none - no test\nStatus: DONE\n" + block_report_red({**GOOD_REPORT_RED, "red": ""}))
    assert r["valid"] and r["red"] == "none - no test"


def test_bold_bullet_line_without_json():
    assert fleet_report.parse("Status: DONE\n- **Red run:** none - no test\n") == {
        "status": "DONE", "files": [], "tests": "", "red": "none - no test", "reds": {}, "findings": [], "summary": "",
        "concerns": [], "valid": False}


def test_last_red_run_line_counts():
    text = "Red run: tests (fast): 0 passed, 1 failed\nRed run: tests (fast): 1 passed, 2 failed\nStatus: DONE"
    assert fleet_report.parse(text)["red"] == "tests (fast): 1 passed, 2 failed"


def test_blank_red_run_line_is_empty():
    assert fleet_report.parse("Red run:   \nStatus: DONE")["red"] == ""


def test_non_string_red_breaks_the_block():
    r = fleet_report.parse("Status: DONE\n" + block_report_red({**GOOD_REPORT_RED, "red": ["T1: " + RED]}))
    assert r["status"] == "DONE" and not r["valid"] and r["red"] == ""


def test_no_red_anywhere_is_empty():
    for text in ("Status: DONE", "", "Verdict: APPROVED"):
        assert fleet_report.parse(text)["red"] == "", text


def test_screen_text_still_reads_the_line():
    r = fleet_report.parse("Status: DONE\nRed run: " + RED + "\n" + block_report_red({**GOOD_REPORT_RED, "red": "x"}), allow_json=False)
    assert r["red"] == RED and not r["valid"]


def test_work_contract_asks_for_red_between_tests_and_findings():
    field = '"red": "<the summary line of the run that saw your new tests fail, or none - no test>"'
    assert fleet_report.WORK.count(field) == 1
    assert fleet_report.WORK.index('"tests"') < fleet_report.WORK.index(field) < fleet_report.WORK.index('"findings"')
    assert '"red"' not in fleet_report.REVIEW


def test_crlf_reply_has_no_carriage_return():
    r = fleet_report.parse("Red run: " + RED + "\r\nStatus: DONE\r\n")
    assert r["red"] == RED


def test_fully_bold_line_drops_the_closing_stars():
    assert fleet_report.parse("**Red run: " + RED + "**\nStatus: DONE")["red"] == RED


def test_backticked_and_bold_label_forms():
    for line in ("- `Red run:` " + RED, "* **Red run**: " + RED, "`Red run`: " + RED):
        assert fleet_report.parse(line + "\nStatus: DONE")["red"] == RED, line


# --- fleet_report_reds_736 ------------------------------------------------------------------------------------------
# A batch worker's red runs parse per task into `reds` (#736).

R1 = "tests (fast): 0 passed, 1 failed"
R2 = "tests (fast): 0 passed, 2 failed"
BOTH = {"T5": R1, "T6": R2}


def test_header_list_items():
    for b1, b2 in (("- ", "- "), ("* ", "* "), ("1. ", "2. ")):
        r = fleet_report.parse(f"Red run:\n{b1}T5: {R1}\n{b2}T6: {R2}\n\nStatus: DONE\n", "T5,T6")
        assert r["reds"] == BOTH and r["red"] == "" and r["status"] == "DONE"
    r = fleet_report.parse(f"Red run:\n\n- T5: {R1}\n- T6: {R2}\n")
    assert r["reds"] == BOTH


def test_indented_items():
    assert fleet_report.parse(f"Red run:\n  T5: {R1}\n  T6: {R2}\n")["reds"] == BOTH
    assert fleet_report.parse(f"**Red runs:**\n- **T5:** {R1}\n- `T6`: {R2}\n")["reds"] == BOTH


def test_red_run_tn_lines():
    r = fleet_report.parse(f"- Red run T5: {R1}\n- **Red run T6:** {R2}\nStatus: DONE\n")
    assert r["reds"] == BOTH and r["red"] == ""
    assert fleet_report.parse(f"Red run (T5): {R1}\n")["reds"] == {"T5": R1}


def test_json_red_object():
    r = fleet_report.parse("Status: DONE\n" + block_report_red({**GOOD_REPORT_RED, "red": {"T5": R1, "T6": " " + R2 + " "}}))
    assert r["valid"] and r["reds"] == BOTH and r["red"] == ""
    r = fleet_report.parse(f"Red run: {R1}\nStatus: DONE\n" + block_report_red({**GOOD_REPORT_RED, "red": {"T5": R1, "T6": R2}}))
    assert r["valid"] and r["red"] == R1


def test_json_red_object_with_a_non_string_breaks_the_block():
    assert fleet_report.parse("Status: DONE\n" + block_report_red({**GOOD_REPORT_RED, "red": {"T5": 1}}))["valid"] is False
    assert fleet_report.parse("Status: DONE\n" + block_report_red({**GOOD_REPORT_RED, "red": ["x"]}))["valid"] is False


def test_header_items_stay_out_of_files():
    for text in (f"Files changed:\n- src/a.py\nRed run:\n- T5: {R1}\nStatus: DONE\n",
                 f"- Files changed:\n  - src/a.py\n- Red run:\n  - T5: {R1}\nStatus: DONE\n"):
        r = fleet_report.parse(text)
        assert r["files"] == ["src/a.py"] and r["reds"] == {"T5": R1} and r["concerns"] == []


def test_list_ends_at_the_first_other_line():
    assert fleet_report.parse(f"Red run:\n- T5: {R1}\nT6 needed no test.\n- T7: {R2}\n")["reds"] == {"T5": R1}


def test_later_entry_wins():
    assert fleet_report.parse(f"Red run T5: {R2}\nRed run T5: {R1}\n")["reds"] == {"T5": R1}


def test_single_report_unchanged():
    r = fleet_report.parse(f"Red run: {R1}\nStatus: DONE\n")
    assert r["red"] == R1 and r["reds"] == {}
    assert fleet_report.parse("")["reds"] == {}
    assert fleet_report.parse("Verdict: APPROVED\n")["reds"] == {}


def test_work_batch():
    one = '"red": "<the summary line of the run that saw your new tests fail, or none - no test>"'
    many = '"red": {"<task id>": "<the summary line of the run that saw that task\'s new tests fail, or none - no test>"}'
    assert fleet_report.WORK_BATCH != fleet_report.WORK and many in fleet_report.WORK_BATCH
    assert fleet_report.WORK_BATCH.replace(many, one) == fleet_report.WORK
    assert fleet_report.RED_ONE == one and fleet_report.RED_MANY == many


# --- fleet_report_stop_1366 -----------------------------------------------------------------------------------------
# `fleet report` finds a label in the worker's own run, `fleet stop` names a dropped report, spawn prints the report path (#1366).

def _record(sd, t, tr, wid="W4"):
    with (sd / "metrics.jsonl").open("a") as f:
        f.write(json.dumps({"ev": "stop", "t": t, "agent_id": wid, "type": "fleet:superlite:implementer", "transcript": str(tr), "last": "Status: DONE"}) + "\n")


def _md(run, name, text):
    rd = run / "fleet" / "reports"; rd.mkdir(parents=True, exist_ok=True)
    (rd / name).write_text(text)


def _main(w, *args):
    return fleet_cli.main([*args, "--plan", str(w.sd)])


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
    _worker(on.sd, state="busy", task="R1", sent=fleet_io.now_ms(), **rec)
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
    assert "dropped" not in fleet_state.workers(on.sd)["W4"]


def test_report_stopped_dropped_points_to_transcript(on, tmp_path, capsys):
    tr = _busy_with_old_record(on, tmp_path, last_task="R0")
    _md(on.sd, "R0.md", "old report\n")
    _main(on, "stop", "W4"); capsys.readouterr()
    assert _main(on, "report", "W4") == 1
    cap = capsys.readouterr()
    assert cap.out == ""
    assert cap.err == f"error: W4 R1 was stopped before its report was collected; transcript: {tr}\n"


def test_report_stopped_after_ended_turn_prints_it(on, tmp_path, capsys):
    sent = fleet_io.now_ms() - 10000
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
    assert fleet_cli._dropped_where(on.sd, "W4", {}) == "transcript: /t/s.jsonl"
    assert fleet_cli._dropped_where(on.sd, "W9", {"session": "abc"}) == "session abc"
    assert fleet_cli._dropped_where(on.sd, "W9", {}) == "no transcript recorded"


@pytest.fixture
def spawned(on, monkeypatch):
    def spawn(sd_, plan_, tier, project, cfg=None, env=None, role="implementer", **kw):
        _worker(sd_, "W1", role=role)
        return {"id": "W1", "role": role}

    def send_brief(sd_, wid, brief, label="", **kw):
        print(f"{wid} {label or 'R9'} sent")
    monkeypatch.setattr(fleet_cli, "spawn", spawn); monkeypatch.setattr(fleet_io, "send_brief", send_brief)
    return on


def test_spawn_brief_prints_report_path(spawned, capsys):
    brief = spawned.proj / "b.md"; brief.write_text("look at src\n")
    assert _main(spawned, "spawn", "--role", "research", "--brief", str(brief), "--label", "R9", "--machine", "local") == 0
    out = capsys.readouterr().out
    rd = fleet_io.report_dir(spawned.sd.resolve(), {})
    assert f"W1 R9 sent\nW1 R9 report: {rd / 'R9.json'}\n" in out


def test_for_review_prints_report_path(spawned, monkeypatch, capsys):
    monkeypatch.setattr(fleet_io, "review_brief", lambda *a, **k: "BRIEF\n")
    (spawned.sd / "progress.md").write_text("- commit T1 abc1234 a\n")
    assert fleet_cli.main(["spawn", "--for-review", "T1", "--plan", str(spawned.plan), "--machine", "local"]) == 0
    rd = fleet_io.report_dir(spawned.sd.resolve(), {})
    assert f"W1 review-T1 report: {rd / 'review-T1.json'}\n" in capsys.readouterr().out


def test_for_dispatch_prints_no_report_line(spawned, monkeypatch, capsys):
    monkeypatch.setattr(fleet_io, "send", lambda *a, **k: print("W1 T1 sent"))
    fleet_cli.main(["spawn", "--for-dispatch", "--plan", str(spawned.plan), "--machine", "local"])
    assert " report: " not in capsys.readouterr().out


def test_report_stopped_after_ended_turn_names_no_wait(on, capsys):
    sent = fleet_io.now_ms() - 10000
    _worker(on.sd, state="busy", task="R1", sent=sent)
    _record(on.sd, sent + 10, "")
    _main(on, "stop", "W4"); capsys.readouterr()
    assert _main(on, "report", "W4") == 0
    assert capsys.readouterr().err == "W4 R1: turn ended, not collected before the stop; read-only\n"


def test_report_busy_ended_turn_still_names_wait(on, capsys):
    sent = fleet_io.now_ms() - 10000
    _worker(on.sd, state="busy", task="R1", sent=sent)
    _record(on.sd, sent + 10, "")
    assert _main(on, "report", "W4") == 0
    assert capsys.readouterr().err == "W4 R1: turn ended, not collected yet; read-only, collect with sl fleet wait W4\n"


def test_stop_after_concurrent_collect_drops_nothing(on, monkeypatch, capsys):
    sent = fleet_io.now_ms() - 10000
    _worker(on.sd, state="busy", task="R1", sent=sent)

    def exit_agent(*a, **k):  # a `fleet wait` takes the report while the agent exits
        assert fleet_io.claim(on.sd, "W4", sent)
        fleet_io._ready(on.sd, "W4", "R1")
    monkeypatch.setattr(fleet_cli.hc, "exit_agent", exit_agent)
    _md(on.sd, "R1.md", "collected\n")
    assert _main(on, "stop", "W4") == 0
    assert capsys.readouterr().err == ""
    assert _main(on, "report", "W4") == 0
    assert capsys.readouterr().out == "collected\n"


# --- fleet_usage_note_1021 ------------------------------------------------------------------------------------------
# fleet_mcp.usage_note leaves the RenderPreview sentence out in a linked worktree, where it cannot reach the run (#1021).

OLD = ("Xcode MCP tools (mcp__xcode__...) are connected. After each edit of a Swift file run XcodeRefreshCodeIssuesInFile on it "
       "and fix what it reports. Render every Preview you add or change with RenderPreview before you report DONE, "
       "unless your checkout is a linked git worktree (its .git is a file): RenderPreview renders the workspace Xcode has open, "
       "the main checkout, so there skip it and never report a preview as unrendered. "
       "Look up Apple APIs with DocumentationSearch. Only the coordinator opens or closes an Xcode workspace; "
       "if none is open for this project, say so in your report instead of opening one.")
MAIN = fleet_mcp.XCODE_HEAD + fleet_mcp.XCODE_RENDER + fleet_mcp.XCODE_TAIL
WT = fleet_mcp.XCODE_HEAD + fleet_mcp.XCODE_TAIL


def test_note_without_project_is_unchanged():
    assert fleet_mcp.XCODE_NOTE == OLD
    assert fleet_mcp.usage_note(["xcode"]) == OLD


def test_main_checkout_keeps_plain_render_rule(repos):
    main, _ = repos
    note = fleet_mcp.usage_note(["docs", "xcode"], main)
    assert note == MAIN
    assert "Render every Preview you add or change with RenderPreview before you report DONE. Look up" in note
    assert "linked git worktree" not in note


def test_linked_worktree_leaves_render_rule_out(repos):
    _, wt = repos
    note = fleet_mcp.usage_note(["xcode"], wt)
    assert note == WT
    assert "RenderPreview" not in note and "Preview" not in note
    assert "XcodeRefreshCodeIssuesInFile" in note and "DocumentationSearch" in note


def test_str_project_works(repos):
    main, wt = repos
    assert fleet_mcp.usage_note(["xcode"], str(wt)) == WT
    assert fleet_mcp.usage_note(["xcode"], str(main)) == MAIN


def test_no_xcode_gives_empty(repos):
    main, wt = repos
    assert fleet_mcp.usage_note(["docs"], wt) == ""
    assert fleet_mcp.usage_note([], main) == ""
    assert fleet_mcp.usage_note([]) == ""


def test_detection_error_keeps_full_note(repos, monkeypatch):
    _, wt = repos
    monkeypatch.setattr(state, "linked_worktree", lambda p: (_ for _ in ()).throw(OSError("x")))
    assert fleet_mcp.usage_note(["xcode"], wt) == OLD


def test_variants_are_shell_safe():
    for note in (OLD, MAIN, WT):
        assert not any(c in note for c in "`'\"$!#\n")


@pytest.mark.skipif(REAL, reason="argv is read from the in-process fake")
def test_spawn_passes_project_to_usage_note(world, monkeypatch):
    seen = []
    monkeypatch.setattr(fleet_mcp, "servers", lambda *a, **k: ({"xcode": fleet_mcp.XCODE}, []))
    monkeypatch.setattr(fleet_mcp, "usage_note", lambda names, project=None: seen.append((list(names), project)) or "NOTE-1021")
    fleet.main(["on"])
    fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    argv = _argv(world)
    assert argv[argv.index("--append-system-prompt") + 1] == "NOTE-1021"
    assert seen == [(["xcode"], seen[0][1])] and Path(seen[0][1]).resolve() == Path(world.proj).resolve()


# --- fleet_report_paths_2001 ----------------------------------------------------------------------------------------
# #2001: keep quoted file contents and ambiguous prose out of changed paths in text and JSON reports.

@pytest.mark.parametrize("line,want", [
    ("- CHANGELOG.md: added `Unreleased: cart totals`", ["CHANGELOG.md"]),
    ("- **CHANGELOG.md:** added `Unreleased: cart totals`", ["CHANGELOG.md"]),
    ("- **docs/my guide.md**: updated `foo`", ["docs/my guide.md"]),
    ("- `docs/my guide.md` (deleted)", ["docs/my guide.md"]),
    ('- "docs/my guide.md": updated `foo`', ["docs/my guide.md"]),
    ("- 'docs/it's here.md': updated 'bar'", ["docs/it's here.md"]),
    ("- ``docs/a`b.md``: fixed", ["docs/a`b.md"]),
    ("- Makefile: update build targets", ["Makefile"]),
    ("- makefile: update build targets", ["makefile"]),
    ("- sl.1: update man page", ["sl.1"]),
    ("- gradlew (deleted)", ["gradlew"]),
    ("- docs/my guide.md", ["docs/my guide.md"]),
    ("- docs/v1.2 guide.md", ["docs/v1.2 guide.md"]),
    ("- docs/User Guides/setup.md", ["docs/User Guides/setup.md"]),
    ("- src/a.py updated docs/b.md", ["src/a.py"]),
    ('- "docs/My Big Guides/setup.md"', ["docs/My Big Guides/setup.md"]),
    ("- `./Release Notes`", ["./Release Notes"]),
])
def test_text_files_preserves_valid_paths_2001(line, want):
    r = fleet_report.parse(f"Status: DONE\nFiles changed:\n{line}\n")
    assert r["files"] == want and "unverified_files" not in r


def test_text_inline_commas_quotes_and_delimiters_2001():
    r1 = fleet_report.parse("Status: DONE\nFiles changed: docs/it's here.md, docs/it's gone.md\n")
    assert r1["files"] == ["docs/it's here.md", "docs/it's gone.md"] and "unverified_files" not in r1
    r2 = fleet_report.parse("Status: DONE\nFiles changed:`a,b.py`, c.py\n")
    assert r2["files"] == ["a,b.py", "c.py"] and "unverified_files" not in r2
    r3 = fleet_report.parse("Status: DONE\nFiles changed: src/a.py (added foo, bar), src/b.py\n")
    assert r3["files"] == ["src/a.py", "src/b.py"] and "unverified_files" not in r3


@pytest.mark.parametrize("line", [
    "- Unreleased: cart totals",
    "- License: MIT",
    "- docs/my guide.md updated X",
    "- docs/My Big Guides/setup.md",
    "- bin/sl updated docs/b.md",
    "- bin/sl bumped to v1.2",
    "- 2.0 migration done",
    "- updated README.md",
    "- Updated docs/a.py",
    "- `Bumped to 2.0`",
])
def test_text_ambiguous_prose_flagged_not_verified_2001(line):
    r = fleet_report.parse(f"Status: DONE\nFiles changed:\n{line}\n")
    assert r["files"] == [] and r["unverified_files"] == [line[2:]]


def test_json_prose_flagged_and_authoritative_no_fallback_2001():
    body = {**GOOD, "files": ["Unreleased: cart totals"]}
    r = fleet_report.parse("Status: DONE\nFiles changed:\n- CHANGELOG.md\n" + block(body))
    assert r["valid"] is True and r["files"] == [] and r["unverified_files"] == ["Unreleased: cart totals"]
    assert r["tests"] == "3 passed" and r["summary"] == "ok"


@pytest.mark.parametrize("bad", [
    "`Unreleased: cart totals`",
    "`no files changed`",
    "Updated docs/a.py: fixed",
    "please review docs/a.py before merging",
    "no files changed",
])
def test_json_rejects_and_flags_prose_entries_2001(bad):
    r = fleet_report.parse("Status: DONE\n" + block({**GOOD, "files": [bad]}))
    assert r["valid"] is True and r["files"] == [] and r["unverified_files"] == [bad]


def test_json_preserves_valid_paths_spaces_quotes_deleted_and_strips_descriptions_2001():
    entries = [
        "CHANGELOG.md: added `Unreleased: cart totals`",
        "bin/sl - see docs/b.md",
        "src/a.py - see docs/b.md",
        "`src/b.py`: added `foo`",
        "docs/part - two.md",
        "docs/2024 - release notes.md",
        "docs/a - b/c.md",
        "docs/Release v1.2 notes.md",
        "docs/v1.2 - notes.md",
        "docs/tool guide.1",
        "docs/report (1).md",
        "docs/it's here.md",
        'docs/say "hi".md',
        "docs/a`b.md",
        "VERSION",
        "`./Release Notes`",
        "src/deleted.py (deleted)",
        "Makefile (deleted)",
        "docs/part - two.md",  # duplicate dropped
    ]
    r = fleet_report.parse("Status: DONE\n" + block({**GOOD, "files": entries}))
    assert r["valid"] is True and "unverified_files" not in r
    assert r["files"] == [
        "CHANGELOG.md", "bin/sl", "src/a.py", "src/b.py",
        "docs/part - two.md", "docs/2024 - release notes.md", "docs/a - b/c.md",
        "docs/Release v1.2 notes.md", "docs/v1.2 - notes.md", "docs/tool guide.1",
        "docs/report (1).md", "docs/it's here.md", 'docs/say "hi".md', "docs/a`b.md",
        "VERSION", "./Release Notes", "src/deleted.py", "Makefile",
    ]


def test_json_mixed_valid_and_prose_persists_through_result_2001(fleet_io_world):
    text = "Status: DONE\n" + block({**GOOD, "files": ["CHANGELOG.md", "Unreleased: cart totals"]})
    (rep, _, _), jp = run(fleet_io_world, {"role": "implementer"}, text, source="transcript", label="T1")
    saved = json.loads(jp.read_text())
    assert rep["files"] == ["CHANGELOG.md"] and rep["unverified_files"] == ["Unreleased: cart totals"]
    assert saved["files"] == ["CHANGELOG.md"] and saved["unverified_files"] == ["Unreleased: cart totals"]


def test_json_wrong_files_type_invalidates_block_2001():
    for bad in ("CHANGELOG.md", [123]):
        r = fleet_report.parse("Status: DONE\n" + block({**GOOD, "files": bad}))
        assert r["valid"] is False and r["status"] == "DONE"
