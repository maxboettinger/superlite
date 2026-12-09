import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "subagent-driven-development" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import compact_text  # noqa: E402
from test_compact_text import _sl  # noqa: E402

AT = 1765170000


def _utc(s):
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(s))


def _git(cwd, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True)


def _wt(tmp_path):
    main = tmp_path / "main"
    main.mkdir()
    _git(main, "init", "-q")
    _git(main, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x")
    w2 = tmp_path / "w2"
    _git(main, "worktree", "add", "-q", "-b", "superlite/foo", str(w2))
    return w2


def _sd(tmp_path, flow="tdd", at=AT, link=True, w2=None):
    sd = tmp_path / "sd"
    sd.mkdir()
    (sd / "orchestrator.json").write_text("{}", encoding="utf-8")
    if flow:
        (sd / "inline-flow.json").write_text(json.dumps({"flow": flow, "at": at, "inplace": None}), encoding="utf-8")
    if link:
        (sd / "worktree.json").write_text(json.dumps({"path": str(w2), "at": at}) + "\n", encoding="utf-8")
    return sd


def _stop(path, t_s, typ="superlite:final-reviewer", last="x"):
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps({"ev": "stop", "t": int(t_s * 1000), "type": typ, "last": last}) + "\n")


def test_inline_folder_gets_inline_block_not_no_run(tmp_path):
    w2 = _wt(tmp_path)
    sd = _sd(tmp_path, w2=w2)
    text = compact_text.continuation(str(sd))
    assert "This session runs an inline build (no plan, fleet off)" in text
    assert "Inline build:" in text
    assert "flow tdd" in text
    assert str(w2) in text
    assert "(branch superlite/foo)" in text
    assert "final review: owed" in text
    assert "No run is on record" not in text


def test_link_alone_is_an_inline_build(tmp_path):
    w2 = _wt(tmp_path)
    sd = _sd(tmp_path, flow=None, w2=w2)
    assert compact_text.inline_lines(sd)[0].startswith("inline build: flow not marked since")


def test_link_to_missing_folder_is_no_build(tmp_path):
    sd = _sd(tmp_path, flow=None, w2=tmp_path / "gone")
    assert compact_text.inline_lines(sd) == []
    assert "No run is on record" in compact_text.continuation(str(sd))


def test_state_files_listed_from_worktree_then_folder(tmp_path):
    w2 = _wt(tmp_path)
    sd = _sd(tmp_path, w2=w2)
    (w2 / ".superlite").mkdir()
    (w2 / ".superlite" / "design.md").write_text("d", encoding="utf-8")
    (w2 / ".superlite" / "review-packet.md").write_text("p", encoding="utf-8")
    (sd / "review-packet-tests.md").write_text("t", encoding="utf-8")
    want = ", ".join([str(w2 / ".superlite" / "design.md"), str(w2 / ".superlite" / "review-packet.md"),
                      str(sd / "review-packet-tests.md")])
    assert compact_text.inline_lines(sd)[1] == "inline state: " + want


def test_no_state_files(tmp_path):
    w2 = _wt(tmp_path)
    assert compact_text.inline_lines(_sd(tmp_path, w2=w2))[1] == "inline state: no design.md or review packet yet"


def test_review_after_start_is_done(tmp_path):
    w2 = _wt(tmp_path)
    sd = _sd(tmp_path, w2=w2)
    _stop(sd / "metrics.jsonl", AT + 60)
    assert compact_text.inline_lines(sd)[2] == f"final review: superlite:final-reviewer finished at {_utc(AT + 60)}"


def test_review_in_worktree_metrics_counts(tmp_path):
    w2 = _wt(tmp_path)
    sd = _sd(tmp_path, w2=w2)
    (w2 / ".superlite").mkdir()
    _stop(w2 / ".superlite" / "metrics.jsonl", AT + 60)
    assert "finished at" in compact_text.inline_lines(sd)[2]


def test_review_before_start_is_owed(tmp_path):
    w2 = _wt(tmp_path)
    sd = _sd(tmp_path, w2=w2)
    _stop(sd / "metrics.jsonl", AT - 60)
    line = compact_text.inline_lines(sd)[2]
    assert line.startswith("final review: owed, no superlite:final-reviewer finished since " + _utc(AT))
    assert "sl plan_tools packet --inline --spec .superlite/design.md --base <start-sha>" in line


def test_fleet_stop_without_verdict_does_not_count(tmp_path):
    w2 = _wt(tmp_path)
    sd = _sd(tmp_path, w2=w2)
    _stop(sd / "metrics.jsonl", AT + 60, "fleet:superlite:final-reviewer", "working")
    assert "final review: owed" in compact_text.inline_lines(sd)[2]
    _stop(sd / "metrics.jsonl", AT + 120, "fleet:superlite:final-reviewer", "Verdict: APPROVED")
    assert "finished at" in compact_text.inline_lines(sd)[2]


def test_small_flow_names_package_review(tmp_path):
    w2 = _wt(tmp_path)
    sd = _sd(tmp_path, flow="small", w2=w2)
    assert compact_text.inline_lines(sd)[2] == "review: the small flow closes with its package review, no final review"


def test_since_is_the_earlier_at(tmp_path):
    w2 = _wt(tmp_path)
    sd = _sd(tmp_path, at=2000, w2=w2)
    (sd / "worktree.json").write_text(json.dumps({"path": str(w2), "at": 1000}), encoding="utf-8")
    assert f"since {_utc(1000)}" in compact_text.inline_lines(sd)[0]


def test_corrupt_marker_and_metrics_never_raise(tmp_path):
    w2 = _wt(tmp_path)
    sd = _sd(tmp_path, flow=None, w2=w2)
    (sd / "inline-flow.json").write_text("{", encoding="utf-8")
    (sd / "metrics.jsonl").write_text("final-reviewer not json\n", encoding="utf-8")
    assert isinstance(compact_text.continuation(str(sd)), str)


def test_run_folder_gets_no_inline_block(tmp_path):
    sl = _sl(tmp_path)
    (sl / "inline-flow.json").write_text(json.dumps({"flow": "tdd", "at": AT}), encoding="utf-8")
    text = compact_text.continuation(str(sl))
    assert "Run state:" in text
    assert "Inline build:" not in text


def test_only_orchestrator_json_gives_no_lines(tmp_path):
    sd = tmp_path / "sd"
    sd.mkdir()
    (sd / "orchestrator.json").write_text("{}", encoding="utf-8")
    assert compact_text.inline_lines(sd) == []


def test_instructions_name_inline_build():
    text = compact_text.instructions()
    assert "6. For an inline build" in text
    assert len(text) < 1500
