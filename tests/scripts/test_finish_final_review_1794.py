"""finish names the final review an inline build still owes (#1794)."""
from __future__ import annotations

import json
import os
import sys
import time

from test_compact_inline_1573 import _git, _sd, _wt  # noqa: F401
from test_finish_open_incidents import entry, write_log
from test_finish_plan_folder_668 import commit, quiet, repo, run_finish  # noqa: F401
from test_fleet_io import io, world  # noqa: F401  (world is a fixture)
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import compact_text  # noqa: E402
import finish  # noqa: E402

AT = int(time.time()) - 60
T = time.time() - 100
OWED = "final review: owed, no superlite:final-reviewer approved since "
NEXT = "- before a commit to the default branch, a push or a ship: "


def utc(sec):
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(sec))


def inline(tmp_path, flow="tdd"):
    top, sd = repo(tmp_path, "feat")
    commit(top, "b.txt", "fix a")
    if flow:
        (sd / "inline-flow.json").write_text(json.dumps({"flow": flow, "at": AT}), encoding="utf-8")
    return top, sd


def stop(path, last, typ="superlite:final-reviewer", sec=30):
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {"ev": "stop", "t": (AT + sec) * 1000, "type": typ, "last": last}
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")


def lines(capsys, monkeypatch, top, sd):
    return run_finish(capsys, monkeypatch, top, "--plan", str(sd)).splitlines()


def test_owed_review_named(tmp_path, capsys, monkeypatch):
    top, sd = inline(tmp_path)
    out = lines(capsys, monkeypatch, top, sd)
    i = out.index(OWED + utc(AT))
    assert out[i + 1].startswith(NEXT)
    assert not any(ln.startswith("next: before") for ln in out)


def test_approved_prints_nothing(tmp_path, capsys, monkeypatch):
    top, sd = inline(tmp_path)
    stop(sd / "metrics.jsonl", "Verdict: APPROVED")
    assert not any(ln.startswith("final review:") for ln in lines(capsys, monkeypatch, top, sd))


def test_remote_approval_counts(tmp_path, capsys, monkeypatch):
    top, sd = inline(tmp_path)
    stop(sd / "remote" / "W3" / "metrics.jsonl", "Verdict: APPROVED", "fleet:superlite:final-reviewer")
    assert not any(ln.startswith("final review:") for ln in lines(capsys, monkeypatch, top, sd))


def test_changes_requested_named(tmp_path, capsys, monkeypatch):
    top, sd = inline(tmp_path)
    stop(sd / "metrics.jsonl", "Verdict: CHANGES_REQUESTED")
    out = lines(capsys, monkeypatch, top, sd)
    i = out.index(f"final review: owed, the superlite:final-reviewer at {utc(AT + 30)} requested changes")
    assert out[i + 1] == "- fix its findings, then run a fresh superlite:final-reviewer before a commit to the default branch, a push or a ship"


def test_small_flow_silent(tmp_path, capsys, monkeypatch):
    top, sd = inline(tmp_path, "small")
    out = lines(capsys, monkeypatch, top, sd)
    assert not any(ln.startswith(("final review:", "review: small flow")) for ln in out)


def test_no_marker_silent(tmp_path, capsys, monkeypatch):
    top, sd = inline(tmp_path, None)
    assert not any(ln.startswith("final review:") for ln in lines(capsys, monkeypatch, top, sd))


def test_plan_run_unchanged(tmp_path, capsys, monkeypatch):
    top, sd = inline(tmp_path)
    (sd / "progress.md").write_text("- commit T1 abcdef1234 x\n", encoding="utf-8")
    assert not any(ln.startswith("final review:") for ln in lines(capsys, monkeypatch, top, sd))


def test_inline_review_error_returns_empty(tmp_path, capsys, monkeypatch):
    top, sd = inline(tmp_path)

    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(compact_text, "review_lines", boom)
    assert finish.inline_review(sd) == []
    assert not any(ln.startswith("final review:") for ln in lines(capsys, monkeypatch, top, sd))


def private_log(tmp_path, monkeypatch, mtime):
    """A private session log under <home>/sessions, outside git, for a run_tests failure logged at epoch T."""
    top, _ = repo(tmp_path)
    test = top / "tests" / "test_a.py"
    test.parent.mkdir()
    test.write_text("def test_x():\n    pass\n", encoding="utf-8")
    os.utime(test, (mtime, mtime))
    home = tmp_path / "home"
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(top))
    e = entry(file="tests/test_a.py", line=5, kind="test-failure", context="test_x failed", agent="run_tests", epoch=T)
    return write_log(home / "sessions" / "s1" / "incidents.jsonl", [e])


def test_private_log_keeps_current_failure(tmp_path, monkeypatch):
    log = private_log(tmp_path, monkeypatch, T - 100)
    assert len(finish.open_incidents(log)) == 1


def test_private_log_drops_outdated_failure(tmp_path, monkeypatch):
    log = private_log(tmp_path, monkeypatch, T + 100)
    assert finish.open_incidents(log) == []


def test_plan_run_folder_from_subfolder(tmp_path, capsys, monkeypatch):
    top, sd = inline(tmp_path)
    (sd / "incidents.jsonl").write_text("", encoding="utf-8")
    sub = top / "sub"
    sub.mkdir()
    monkeypatch.chdir(sub)
    assert finish.main(["--plan", ".superlite"]) == 0
    assert OWED + utc(AT) in capsys.readouterr().out.splitlines()


def test_partial_approval_kept_as_partial(world):
    d = world.sd / "fleet" / "reports"
    d.mkdir(parents=True, exist_ok=True)
    w = {"role": "final-reviewer", "one_turn": True}
    rep, _, part = io._result(world.sd, "W7", w, "Verdict: APPROVED (partial)\n", "screen", "FR", d / "FR.json", d / "FR.md")
    assert part and rep["status"] == "APPROVED"
    rows = [json.loads(x) for x in (world.sd / "final-reviews.jsonl").read_text().splitlines()]
    assert "partial" in rows[-1]["last"]


def test_kept_partial_approval_is_not_approved(tmp_path):
    sd = _sd(tmp_path, w2=_wt(tmp_path))
    row = {"ev": "stop", "t": 1765170120000, "agent_id": "W5", "type": "fleet:superlite:final-reviewer",
           "last": "Verdict: APPROVED (partial) (collected by fleet wait)", "branch": "superlite/foo"}
    (sd / "final-reviews.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    assert compact_text.review_lines(sd)[0].startswith("final review: a superlite:final-reviewer stopped at")
