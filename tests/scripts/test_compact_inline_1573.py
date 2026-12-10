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


def _stop(path, t_s, typ="superlite:final-reviewer", last="Verdict: APPROVED"):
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
    assert compact_text.inline_lines(sd)[1:3] == [f"inline state: {w2 / '.superlite'}: design.md, review-packet.md",
                                                  f"inline state: {sd}: review-packet-tests.md"]


def test_no_state_files(tmp_path):
    w2 = _wt(tmp_path)
    assert compact_text.inline_lines(_sd(tmp_path, w2=w2))[1] == "inline state: no design.md or review packet yet"


def test_review_after_start_is_done(tmp_path):
    w2 = _wt(tmp_path)
    sd = _sd(tmp_path, w2=w2)
    _stop(sd / "metrics.jsonl", AT + 60)
    assert compact_text.inline_lines(sd)[2] == f"final review: approved at {_utc(AT + 60)}"


def test_review_in_worktree_metrics_counts(tmp_path):
    w2 = _wt(tmp_path)
    sd = _sd(tmp_path, w2=w2)
    (w2 / ".superlite").mkdir()
    _stop(w2 / ".superlite" / "metrics.jsonl", AT + 60)
    assert "approved at" in compact_text.inline_lines(sd)[2]


def test_review_before_start_is_owed(tmp_path):
    w2 = _wt(tmp_path)
    sd = _sd(tmp_path, w2=w2)
    _stop(sd / "metrics.jsonl", AT - 60)
    lines = compact_text.inline_lines(sd)
    assert lines[2] == "final review: owed, no superlite:final-reviewer approved since " + _utc(AT)
    assert lines[3].startswith("next: before a commit to the default branch, a push or a ship: save the design")
    assert "sl plan_tools packet --inline --spec .superlite/design.md --base <start-sha>" in lines[3]


def test_fleet_stop_without_verdict_does_not_count(tmp_path):
    w2 = _wt(tmp_path)
    sd = _sd(tmp_path, w2=w2)
    _stop(sd / "metrics.jsonl", AT + 60, "fleet:superlite:final-reviewer", "working")
    assert "final review: owed" in compact_text.inline_lines(sd)[2]
    _stop(sd / "metrics.jsonl", AT + 120, "fleet:superlite:final-reviewer", "Verdict: APPROVED")
    assert "approved at" in compact_text.inline_lines(sd)[2]


def test_small_flow_names_package_review(tmp_path):
    w2 = _wt(tmp_path)
    sd = _sd(tmp_path, flow="small", w2=w2)
    assert compact_text.inline_lines(sd)[2] == ("review: small flow: one superlite:package-reviewer on the diff closes it; a build that grew into a feature "
                                              "owes a fresh superlite:final-reviewer instead")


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


def _hook(tmp_path, sd, script, source="compact"):
    from hook_cmd import hook_argv
    import shutil
    env = {k: v for k, v in os.environ.items() if k not in ("SUPERLITE_STATE_DIR", "CLAUDE_ENV_FILE", "SUPERLITE_FLEET_WORKER")}
    env.update(CLAUDE_PLUGIN_ROOT=str(ROOT), SUPERLITE_HOME=str(tmp_path / "home"), CLAUDE_PROJECT_DIR=str(tmp_path),
               SUPERLITE_STATE_DIR=str(sd))
    r = subprocess.run([shutil.which("bash"), *hook_argv(script)],
                       input=json.dumps({"session_id": "s1", "source": source}), capture_output=True, text=True,
                       encoding="utf-8", cwd=tmp_path, env=env)
    assert r.returncode == 0, r.stderr
    return r.stdout


def _link_only(tmp_path, path):
    sd = tmp_path / "sd"
    sd.mkdir()
    (sd / "worktree.json").write_text(json.dumps({"path": str(path), "at": AT}), encoding="utf-8")
    return sd


def test_link_only_folder_passes_both_hooks(tmp_path):
    w2 = _wt(tmp_path)
    sd = _link_only(tmp_path, w2)
    ctx = json.loads(_hook(tmp_path, sd, "session-start"))["hookSpecificOutput"]["additionalContext"]
    assert "Inline build:" in ctx
    assert "6. For an inline build" in _hook(tmp_path, sd, "pre-compact", "manual")


def test_link_to_gone_folder_hook_says_no_run(tmp_path):
    sd = _link_only(tmp_path, tmp_path / "gone")
    ctx = json.loads(_hook(tmp_path, sd, "session-start"))["hookSpecificOutput"]["additionalContext"]
    assert "No run is on record" in ctx
    assert "Inline build:" not in ctx


def test_inline_read_inside_deadline(tmp_path, monkeypatch):
    sd = tmp_path / "sd"
    sd.mkdir()
    (sd / "orchestrator.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(compact_text, "_STATE_LIMIT_S", 0.2)
    monkeypatch.setattr(compact_text, "inline_lines", lambda d: time.sleep(3) or [])
    t0 = time.monotonic()
    text = compact_text.continuation(str(sd))
    assert time.monotonic() - t0 < 2
    assert "Run `sl status` first" in text


def test_owed_lines_fit_the_cap(tmp_path):
    w2 = _wt(tmp_path)
    text = compact_text.continuation(str(_sd(tmp_path, w2=w2)))
    block = text.split("Inline build:\n", 1)[1]
    assert all(len(ln) <= 300 for ln in block.splitlines())
    assert "sl plan_tools packet --inline --spec .superlite/design.md --base <start-sha>" in text


def test_review_between_two_ats_is_owed(tmp_path):
    w2 = _wt(tmp_path)
    sd = _sd(tmp_path, at=2000, w2=w2)
    (sd / "worktree.json").write_text(json.dumps({"path": str(w2), "at": 1000}), encoding="utf-8")
    _stop(sd / "metrics.jsonl", 1500)
    lines = compact_text.inline_lines(sd)
    assert f"since {_utc(1000)}" in lines[0]
    assert lines[2].startswith("final review: owed")
    (sd / "inline-flow.json").write_text(json.dumps({"flow": "tdd", "at": 1000}), encoding="utf-8")
    (sd / "worktree.json").write_text(json.dumps({"path": str(w2), "at": 2000}), encoding="utf-8")
    lines = compact_text.inline_lines(sd)
    assert f"since {_utc(1000)}" in lines[0]
    assert lines[2].startswith("final review: owed")


def test_changes_requested_is_owed(tmp_path):
    w2 = _wt(tmp_path)
    sd = _sd(tmp_path, w2=w2)
    _stop(sd / "metrics.jsonl", AT + 60, last="Verdict: CHANGES_REQUESTED two findings")
    lines = compact_text.inline_lines(sd)
    assert lines[2].startswith(f"final review: owed, the superlite:final-reviewer at {_utc(AT + 60)}")
    assert "requested changes" in lines[2]
    assert lines[3].startswith("next: fix its findings, then run a fresh superlite:final-reviewer")


def test_stop_without_verdict_names_no_approval(tmp_path):
    w2 = _wt(tmp_path)
    sd = _sd(tmp_path, w2=w2)
    _stop(sd / "metrics.jsonl", AT + 60, last="Reviewing the packet")
    assert "names no approval" in compact_text.inline_lines(sd)[2]


def test_partial_approval_is_not_approved(tmp_path):
    w2 = _wt(tmp_path)
    sd = _sd(tmp_path, w2=w2)
    _stop(sd / "metrics.jsonl", AT + 60, last="Verdict: APPROVED (partial: lines 3-9 not read)")
    assert "approved at" not in compact_text.inline_lines(sd)[2]


def test_later_approval_wins(tmp_path):
    w2 = _wt(tmp_path)
    sd = _sd(tmp_path, w2=w2)
    _stop(sd / "metrics.jsonl", AT + 60, last="Verdict: CHANGES_REQUESTED x")
    _stop(sd / "metrics.jsonl", AT + 120, last="Verdict: APPROVED")
    assert compact_text.inline_lines(sd)[2] == f"final review: approved at {_utc(AT + 120)}"


def test_planned_worktree_link_is_ignored(tmp_path):
    w2 = _wt(tmp_path)
    (w2 / ".superlite").mkdir()
    (w2 / ".superlite" / "stable.json").write_text("{}", encoding="utf-8")
    sd = _sd(tmp_path, flow=None, w2=w2)
    assert compact_text.inline_lines(sd) == []


def test_inline_text_keeps_go_on(tmp_path):
    w2 = _wt(tmp_path)
    text = compact_text.continuation(str(_sd(tmp_path, w2=w2)))
    assert "without asking for confirmation" in text
    assert "do not start it again" in text


def _stop_raw(path, t):
    with open(path, "a", encoding="utf-8") as f:
        f.write('{"ev": "stop", "t": %s, "type": "superlite:final-reviewer", "last": "Verdict: CHANGES_REQUESTED"}\n' % t)


def test_malformed_stop_time_is_skipped(tmp_path):
    w2 = _wt(tmp_path)
    sd = _sd(tmp_path, w2=w2)
    for bad in ("1e999", "NaN", "-1e999", "1e20"):
        _stop_raw(sd / "metrics.jsonl", bad)
    _stop(sd / "metrics.jsonl", AT + 60)
    assert compact_text.inline_lines(sd)[2] == f"final review: approved at {_utc(AT + 60)}"


def test_same_second_stops_rank_by_millisecond(tmp_path):
    w2 = _wt(tmp_path)
    sd = _sd(tmp_path, w2=w2)
    with open(sd / "metrics.jsonl", "a", encoding="utf-8") as f:
        for ms, last in ((AT * 1000 + 900, "Verdict: CHANGES_REQUESTED"), (AT * 1000 + 100 + 60000, "Verdict: APPROVED"),
                         (AT * 1000 + 60900, "Verdict: CHANGES_REQUESTED")):
            f.write(json.dumps({"ev": "stop", "t": ms, "type": "superlite:final-reviewer", "last": last}) + "\n")
    assert "owed" in compact_text.inline_lines(sd)[2]


def test_sub_second_stop_before_bound_is_dropped(tmp_path):
    w2 = _wt(tmp_path)
    sd = _sd(tmp_path, w2=w2)
    with open(sd / "metrics.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"ev": "stop", "t": AT * 1000 - 1, "type": "superlite:final-reviewer", "last": "Verdict: APPROVED"}) + "\n")
    assert "owed, no superlite:final-reviewer approved" in compact_text.inline_lines(sd)[2]


def test_marker_only_folder_inside_linked_worktree(tmp_path):
    w2 = _wt(tmp_path)
    sd = w2 / ".superlite"
    sd.mkdir()
    (sd / "inline-flow.json").write_text(json.dumps({"flow": "tdd", "at": AT, "inplace": None}), encoding="utf-8")
    line = compact_text.inline_lines(sd)[0]
    assert f"worktree {w2}" in line and "(branch superlite/foo)" in line
    assert "no worktree recorded" not in line


def test_symlinked_session_folder_lists_files_once(tmp_path):
    w2 = _wt(tmp_path)
    (w2 / ".superlite").mkdir()
    (w2 / ".superlite" / "design.md").write_text("d", encoding="utf-8")
    sd = tmp_path / "sd"
    sd.symlink_to(w2 / ".superlite")
    (sd / "inline-flow.json").write_text(json.dumps({"flow": "tdd", "at": AT, "inplace": None}), encoding="utf-8")
    (sd / "worktree.json").write_text(json.dumps({"path": str(w2), "at": AT}), encoding="utf-8")
    state_line = compact_text.inline_lines(sd)[1]
    assert state_line.count("design.md") == 1


def test_long_worktree_path_keeps_every_file_name(tmp_path):
    w2 = _wt(tmp_path)
    deep = tmp_path / ("d" * 30) / ("e" * 30) / "w"
    deep.parent.mkdir(parents=True)
    w2.rename(deep)
    (deep / ".superlite").mkdir()
    for n in ("design.md", "review-packet.md", "review-packet-tests.md"):
        (deep / ".superlite" / n).write_text("x", encoding="utf-8")
    sd = _sd(tmp_path, w2=deep)
    text = compact_text.continuation(str(sd))
    for n in ("design.md", "review-packet.md", "review-packet-tests.md"):
        assert n in text
