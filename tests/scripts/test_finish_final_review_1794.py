"""finish names the final review an inline build still owes (#1794)."""
from __future__ import annotations

import json
import sys
import time

from test_finish_plan_folder_668 import commit, quiet, repo, run_finish  # noqa: F401
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import compact_text  # noqa: E402
import finish  # noqa: E402

AT = int(time.time()) - 60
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
