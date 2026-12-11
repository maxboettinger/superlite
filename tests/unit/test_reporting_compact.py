"""Compaction text and compaction ownership."""
import json
import os
import pytest
import subprocess
import sys
import time
from pathlib import Path

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from helpers import SCRIPTS

from unit.reporting_support import AT, MODE_FILE, _git, _sd, _sl, _stop, _utc, _wt

from superlite.fleet import state as fleet_state
from superlite.reporting import compact_text
from helpers import ENTRY  # noqa: E402 | runs one packaged tool: [python, ENTRY, <tool>]


# --- compact_inline_1573 --------------------------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parents[2]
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


# --- compact_own_lead_1471 ------------------------------------------------------------------------------------------
# compact text: a folder owned by this session's own stopped lead names takeover and end (#1471).

@pytest.fixture
def _env(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s-main")
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)


def run(tmp_path, name):
    d = tmp_path / name / ".superlite"
    d.mkdir(parents=True)
    (d / "stable.json").write_text("{}")
    return d


def world(tmp_path, monkeypatch, state="stopped", lead_sd=None, fleet_owner="s-main"):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", fleet_owner)
    a = run(tmp_path, "A")
    L = run(tmp_path, "wt")
    (L / "session").write_text("s-lead")
    fleet_state.set_on(a, "a", [])
    with fleet_state.locked(a):
        d = fleet_state.load(a)
        d["workers"]["W2"] = {"role": "lead", "state": state, "lead_sd": str(lead_sd or L)}
        fleet_state.save(a, d)
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s-main")
    return L


@pytest.mark.usefixtures("_env")
def test_stopped_own_lead_names_takeover_and_end(tmp_path, monkeypatch):
    L = world(tmp_path, monkeypatch)
    t = compact_text.continuation(str(L), "s-main")
    assert "the run of lead W2, which this session spawned and stopped" in t and "(s-lead)" in t
    assert f"sl orchestrator takeover --plan {L}, then sl orchestrator end --plan {L}" in t
    assert "is owned by another session" not in t


@pytest.mark.usefixtures("_env")
def test_live_lead_keeps_the_owned_text(tmp_path, monkeypatch):
    L = world(tmp_path, monkeypatch, state="busy")
    assert "owned by another session (s-lead)" in compact_text.continuation(str(L), "s-main")


@pytest.mark.usefixtures("_env")
def test_other_lead_folder_keeps_the_owned_text(tmp_path, monkeypatch):
    L = world(tmp_path, monkeypatch, lead_sd=tmp_path / "elsewhere")
    assert "owned by another session (s-lead)" in compact_text.continuation(str(L), "s-main")


@pytest.mark.usefixtures("_env")
def test_another_sessions_fleet_is_not_read(tmp_path, monkeypatch):
    L = world(tmp_path, monkeypatch, fleet_owner="s-other")
    assert "owned by another session (s-lead)" in compact_text.continuation(str(L), "s-main")


@pytest.mark.usefixtures("_env")
def test_lookup_error_keeps_the_owned_text(tmp_path, monkeypatch):
    L = world(tmp_path, monkeypatch)

    def boom(sid):
        raise RuntimeError("x")
    monkeypatch.setattr(fleet_state, "session_fleets", boom)
    assert "owned by another session (s-lead)" in compact_text.continuation(str(L), "s-main")


@pytest.mark.usefixtures("_env")
def test_own_lead_without_sid_is_none(tmp_path, monkeypatch):
    L = world(tmp_path, monkeypatch)
    assert compact_text.own_lead(str(L), None) is None
    assert compact_text.own_lead(str(L), "s-main") == "W2"


@pytest.mark.usefixtures("_env")
@pytest.mark.parametrize("state", ["starting", "busy", "blocked"])
def test_respawned_lead_in_the_same_folder_keeps_the_owned_text(tmp_path, monkeypatch, state):
    L = world(tmp_path, monkeypatch)
    a = tmp_path / "A" / ".superlite"
    with fleet_state.locked(a):
        d = fleet_state.load(a)
        d["workers"]["W5"] = {"role": "lead", "state": state, "lead_sd": str(L)}
        fleet_state.save(a, d)
    assert compact_text.own_lead(str(L), "s-main") is None
    assert "owned by another session (s-lead)" in compact_text.continuation(str(L), "s-main")


# --- compact_owner_1367 ---------------------------------------------------------------------------------------------

SCRIPTS_COMPACT_OWNER = ROOT / "skills" / "subagent-driven-development" / "scripts"
BATCH = {"id": "B1", "topic": "t", "issues": [1], "files": ["a.py"], "depends": [], "decisions": [], "state": "planned"}
PLAN = "# Plan\n\n### T1 one\n**Owns:** a.py\n"
BACKLOG_FILE = "backlog" + ".json"


@pytest.fixture
def _clean_env(monkeypatch):
    monkeypatch.delenv("SUPERLITE_SESSION_ID", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)


def _sd_compact_owner(tmp_path, owner=None, plan=True, batch_state="planned", backlog=True):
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


@pytest.mark.usefixtures("_clean_env")
def test_other_session_prints_no_rows(tmp_path):
    sd = _sd_compact_owner(tmp_path, owner="sess-a")
    text = compact_text.continuation(str(sd), sid="sess-b")
    assert "owned by another session (sess-a)" in text
    for gone in ("B1 | #1", "Run state:", "without asking for confirmation"):
        assert gone not in text


@pytest.mark.usefixtures("_clean_env")
def test_owner_sees_its_state(tmp_path, monkeypatch):
    sd = _sd_compact_owner(tmp_path, owner="sess-a")
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "sess-a")
    text = compact_text.continuation(str(sd), "sess-a")
    assert "owner: this session" in text
    assert "B1 | #1" in text


def _cli(sd, argv_sid, env_sid):
    env = {k: v for k, v in os.environ.items() if k not in ("SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID")}
    env["SUPERLITE_SESSION_ID"] = env_sid
    return subprocess.run([sys.executable, str(ENTRY), "compact_text", "continuation", str(sd), argv_sid],
                          capture_output=True, text=True, env=env).stdout


@pytest.mark.usefixtures("_clean_env")
def test_cli_uses_the_hook_session(tmp_path):
    sd = _sd_compact_owner(tmp_path, owner="sess-a")
    assert "owner: this session" in _cli(sd, "sess-a", "sess-b")
    assert "owned by another session" in _cli(sd, "sess-b", "sess-a")


@pytest.mark.usefixtures("_clean_env")
def test_unknown_session_with_owner(tmp_path):
    sd = _sd_compact_owner(tmp_path, owner="sess-a")
    assert "owned by another session (sess-a)" in compact_text.continuation(str(sd))


@pytest.mark.usefixtures("_clean_env")
def test_unowned_folder_keeps_state(tmp_path):
    sd = _sd_compact_owner(tmp_path)
    text = compact_text.continuation(str(sd), "sess-b")
    assert "Run state:" in text
    assert "B1 | #1" in text


@pytest.mark.usefixtures("_clean_env")
def test_no_run_on_record(tmp_path):
    sd = _sd_compact_owner(tmp_path, plan=False, backlog=False)
    text = compact_text.continuation(str(sd), "sess-b")
    assert "No run is on record" in text
    assert "Run state:" not in text
    assert "continue the run" not in text


@pytest.mark.usefixtures("_clean_env")
def test_shipped_backlog_only_is_no_run(tmp_path):
    sd = _sd_compact_owner(tmp_path, plan=False, batch_state="shipped")
    assert "No run is on record" in compact_text.continuation(str(sd), "sess-b")


@pytest.mark.usefixtures("_clean_env")
def test_fleet_on_is_a_run(tmp_path):
    sd = _sd_compact_owner(tmp_path, plan=False, backlog=False)
    (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {}}), encoding="utf-8")
    text = compact_text.continuation(str(sd), "sess-b")
    assert "No run is on record" not in text
    assert "Run state:" in text


@pytest.mark.usefixtures("_clean_env")
def test_hook_passes_the_session_id():
    assert 'continuation "$SL_SD" "$sid"' in (ROOT / "hooks" / "session-start").read_text(encoding="utf-8")


# --- compact_text ---------------------------------------------------------------------------------------------------

def test_continuation_tells_how_to_go_on_and_shows_state(tmp_path):
    text = compact_text.continuation(str(_sl(tmp_path)))
    assert "compacted automatically" in text
    assert "Trust the run state below over the summary" in text
    assert "without asking for confirmation" in text
    assert "do not start it again" in text
    assert "orchestrator: AI" in text          # a line of `sl status`


def test_continuation_adds_an_open_backlog(tmp_path):
    sl = _sl(tmp_path)
    (sl / BACKLOG_FILE).write_text(json.dumps({"version": 1, "repo": "o/r", "batches": [BATCH]}), encoding="utf-8")
    text = compact_text.continuation(str(sl))
    assert "backlog o/r: 1 batches" in text
    assert "B1 | #1 | planned" in text


def test_continuation_leaves_out_a_shipped_backlog(tmp_path):
    sl = _sl(tmp_path)
    (sl / BACKLOG_FILE).write_text(json.dumps({"version": 1, "batches": [dict(BATCH, state="shipped")]}),
                                   encoding="utf-8")
    assert "backlog" not in compact_text.continuation(str(sl))


def test_state_block_is_capped(tmp_path, monkeypatch):
    monkeypatch.setattr(compact_text, "_state_lines", lambda sd: ["x" * 1000] * 50)
    text = compact_text.continuation(str(_sl(tmp_path)))
    state = text.split("Run state:\n", 1)[1]
    assert len(state) <= 3000
    assert all(len(ln) <= 300 for ln in state.splitlines())
    assert state.splitlines()[0].endswith("...")


def test_state_lines_lose_control_characters(tmp_path, monkeypatch):
    monkeypatch.setattr(compact_text, "_state_lines", lambda sd: ["a\x1b[31mb\x00c\td  e"])
    text = compact_text.continuation(str(_sl(tmp_path)))
    assert text.split("Run state:\n", 1)[1] == "a[31mbc d e"   # the hook puts this text into a JSON string


def test_failing_state_falls_back_to_the_command(tmp_path, monkeypatch):
    def boom(sd):
        raise RuntimeError("corrupt")
    monkeypatch.setattr(compact_text, "_state_lines", boom)
    text = compact_text.continuation(str(_sl(tmp_path)))
    assert "compacted automatically" in text
    assert "sl status" in text and "Run state:" not in text


def test_slow_state_falls_back_to_the_command(tmp_path, monkeypatch):
    monkeypatch.setattr(compact_text, "_STATE_LIMIT_S", 0.05)
    monkeypatch.setattr(compact_text, "_state_lines", lambda sd: time.sleep(2) or ["late"])
    started = time.monotonic()
    text = compact_text.continuation(str(_sl(tmp_path)))
    assert time.monotonic() - started < 1.5
    assert "sl status" in text and "late" not in text


# --- from test_compact_remote_review_1865.py ------------------------------------------------------------------
# The inline block reads a final reviewer's verdict from remote mirrors and final-reviews.jsonl (#1865).
ROOT_rr1865 = Path(__file__).resolve().parents[2]


APPROVED = f"final review: approved at {_utc(AT + 60)}"
OWED = f"final review: owed, no superlite:final-reviewer approved since {_utc(AT)}"


def _remote(folder, t_s, last="Verdict: APPROVED"):
    d = folder / "remote" / "W3"
    d.mkdir(parents=True, exist_ok=True)
    _stop(d / "metrics.jsonl", t_s, "fleet:superlite:final-reviewer", last)


def _kept(sd, branch):
    e = {"ev": "stop", "t": (AT + 60) * 1000, "type": "superlite:final-reviewer", "last": "Verdict: APPROVED"}
    if branch is not None:
        e["branch"] = branch
    (sd / "final-reviews.jsonl").write_text(json.dumps(e) + "\n", encoding="utf-8")


def test_remote_mirror_approves(tmp_path):
    sd = _sd(tmp_path, link=False)
    _remote(sd, AT + 60)
    assert compact_text.review_lines(sd) == ["final review: approved at 2025-12-08 05:01 UTC"]
    assert compact_text.inline_lines(sd)[-1] == "final review: approved at 2025-12-08 05:01 UTC"


def test_kept_verdict_on_branch_approves(tmp_path):
    sd = _sd(tmp_path, w2=_wt(tmp_path))
    _kept(sd, "superlite/foo")
    assert compact_text.review_lines(sd) == [APPROVED]


def test_kept_verdict_other_branch_owed(tmp_path):
    sd = _sd(tmp_path, w2=_wt(tmp_path))
    _kept(sd, "other")
    assert compact_text.review_lines(sd)[0] == OWED


def test_kept_verdict_without_branch_owed(tmp_path):
    sd = _sd(tmp_path, w2=_wt(tmp_path))
    _kept(sd, None)
    assert compact_text.review_lines(sd)[0] == OWED


def test_kept_verdict_without_worktree_uses_parent_branch(tmp_path):
    sd = _wt(tmp_path) / ".superlite-state"
    sd.mkdir()
    (sd / "inline-flow.json").write_text(json.dumps({"flow": "tdd", "at": AT}), encoding="utf-8")
    _kept(sd, "superlite/foo")
    assert compact_text.review_lines(sd) == [APPROVED]


def test_remote_stop_before_start_owed(tmp_path):
    sd = _sd(tmp_path, link=False)
    _remote(sd, AT - 60)
    assert compact_text.review_lines(sd)[0] == OWED


def test_worktree_remote_mirror_approves(tmp_path):
    w2 = _wt(tmp_path)
    sd = _sd(tmp_path, w2=w2)
    _remote(w2 / ".superlite", AT + 60)
    assert compact_text.review_lines(sd) == [APPROVED]


def test_changes_requested_from_remote(tmp_path):
    sd = _sd(tmp_path, link=False)
    _remote(sd, AT + 60, "Verdict: CHANGES_REQUESTED")
    assert compact_text.review_lines(sd)[0] == (f"final review: owed, the superlite:final-reviewer at {_utc(AT + 60)} "
                                              "requested changes")


def test_review_lines_examples(tmp_path):
    none = tmp_path / "none"
    none.mkdir()
    assert compact_text.review_lines(_sd(none, flow=None, link=False)) == []
    owed = tmp_path / "owed"
    owed.mkdir()
    assert compact_text.review_lines(_sd(owed, link=False)) == [
        "final review: owed, no superlite:final-reviewer approved since 2025-12-08 05:00 UTC",
        "next: before a commit to the default branch, a push or a ship: save the design as .superlite/design.md, run sl "
        "plan_tools packet --inline --spec .superlite/design.md --base <start-sha>, then a fresh superlite:final-reviewer "
        "(a trivial change: say so and skip it)"]
    small = tmp_path / "small"
    small.mkdir()
    assert compact_text.review_lines(_sd(small, flow="small", link=False)) == [
        "review: small flow: one superlite:package-reviewer on the diff closes it; a build that grew into a feature owes a "
        "fresh superlite:final-reviewer instead"]


def test_inline_lines_ends_with_review_lines(tmp_path):
    sd = _sd(tmp_path, w2=_wt(tmp_path))
    lines = compact_text.review_lines(sd)
    assert lines
    assert compact_text.inline_lines(sd)[-len(lines):] == lines


@pytest.mark.parametrize("where", ["private", "nested"])
def test_kept_verdict_without_worktree_uses_project_branch(tmp_path, monkeypatch, where):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "feat")
    if where == "private":
        monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo))
        sd = tmp_path / "home" / "sessions" / "s1.d" / ".superlite"
    else:
        sd = repo / "pkg" / ".superlite"
    sd.mkdir(parents=True)
    (sd / "inline-flow.json").write_text(json.dumps({"flow": "tdd", "at": 1000}), encoding="utf-8")
    (sd / "final-reviews.jsonl").write_text(json.dumps(
        {"ev": "stop", "t": 2000000, "agent_id": "W5", "type": "fleet:superlite:final-reviewer",
         "last": "Verdict: APPROVED", "branch": "feat"}) + "\n", encoding="utf-8")
    assert compact_text.review_lines(sd) == ["final review: approved at 1970-01-01 00:33 UTC"]
