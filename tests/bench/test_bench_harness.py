"""The bench/ harness: the capability tasks' checks, the transcript metrics and the language runners."""
import inspect
import itertools
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from bench.mechanical_ab import harness
from bench.reviewer_eval_live import common, mechanical_ab as ab
from tools.bench import bench_events
from tools.bench.bench_record import Checkpoint, NodeRecord, score_trial
from helpers import ENTRY  # noqa: E402 | runs one packaged tool: [python, ENTRY, <tool>]


# --- from test_metrics.py -------------------------------------------------------------------------------------
# Tests for the 0.3 benchmark metrics in bench/harness.py (plan T7).
#
# Real-log tests run on trimmed copies of the e-series runs in fixtures/ (rebuild them with
# fixtures/make_fixtures.py). Signals the old logs can't contain (polls, seams, prime hashes, plan
# predictions) are tested on small synthetic event streams.

ROOT = Path(__file__).resolve().parents[2]

FIX = Path(__file__).resolve().parent / "fixtures"
EPOCH = datetime(2026, 1, 1, tzinfo=timezone.utc)


def stats(name: str) -> dict:
    return harness.dispatch_stats(harness.read_events(FIX / f"{name}.trim.jsonl"))


@pytest.fixture(scope="module")
def sl_e1():
    return stats("combo-superlite-e1")


@pytest.fixture(scope="module")
def sp_e1():
    return stats("combo-superpowers-e1")


# ---- real logs ----------------------------------------------------------------------------

def test_superlite_e1_queued_assignments_ge_1(sl_e1):
    # The final fix round for Tasks 3/5 ("do after Task 6") went to an agent still building Task 6.
    assert sl_e1["queued_assignments"] >= 1
    queued = [a for a in sl_e1["assignments"] if a["queued"]]
    assert queued and queued[0]["busy"] and queued[0]["kind"] == "fix"


def test_idle_reuse_not_counted_as_queued(sl_e1):
    # e1: Task 4 goes to the agent that finished Task 1: idle reuse, not queued.
    idle = [a for a in sl_e1["assignments"] if a["reuse_idle"]]
    assert sl_e1["agent_reuse_idle"] == len(idle) >= 4
    assert all(not a["queued"] for a in idle)
    # The first task after a fresh agent's READY is not reuse either.
    assert [a["reuse_idle"] for a in sl_e1["assignments"][:3]] == [False, False, False]

    log = Log()
    log.agent("c1", "a1", "T1 build", "do not act yet. READY", 0, 10, report="READY")
    log.send("a1", "assign Task 1", "Task 1: build it", 12)
    log.resume("a1", 12, 40, report="Status: DONE")
    log.send("a1", "assign Task 2", "Task 2: build more", 45)
    log.resume("a1", 45, 70, report="Status: DONE")
    s = harness.dispatch_stats(log.ev)
    assert (s["agent_reuse_idle"], s["queued_assignments"]) == (1, 0)


def test_queued_when_agent_busy_or_told_to_do_after():
    log = Log()
    log.agent("c1", "a1", "T1 build", "do not act yet. READY", 0, 10, report="READY")
    log.send("a1", "assign Task 1", "Task 1: build it", 12)
    # The fix round is sent at t=30, while the agent is still running (until t=60).
    log.resume("a1", 12, 60, report="Status: DONE",
               during=lambda: log.send("a1", "fix list", "Fix round for Task 1", 30))
    s = harness.dispatch_stats(log.ev)
    assert s["queued_assignments"] == 1 and s["agent_reuse_idle"] == 0

    idle = Log()
    idle.agent("c1", "a1", "T1 build", "do not act yet. READY", 0, 10, report="READY")
    idle.send("a1", "assign Task 1", "Task 1: build it", 12)
    idle.resume("a1", 12, 40, report="Status: DONE")
    idle.send("a1", "assign Task 2", "Task 2 (do after Task 6): build more", 50)
    assert harness.dispatch_stats(idle.ev)["queued_assignments"] == 1


def test_superpowers_e1_agent_reuse_0(sp_e1):
    assert sp_e1["agent_reuse_idle"] == 0
    assert sp_e1["queued_assignments"] == 0
    assert sp_e1["assignments"] == []


def test_tail_after_build_superlite_e1_about_16min(sl_e1):
    assert 900 <= sl_e1["tail_after_build_s"] <= 1100
    assert sl_e1["timeline"]["last_build_end_s"] < sl_e1["timeline"]["final_review_start_s"]


def test_superlite_e1_schedule_metrics(sl_e1):
    assert 300 <= sl_e1["longest_task_s"] <= 400                 # Task 6, the server
    assert 350 <= sl_e1["final_review_s"] <= 450                 # one Opus review, ~6.7 min
    assert sl_e1["final_fix_s"] > 0
    assert sl_e1["reuse_limit_breaches"] >= 1                    # B-engine reused past 80k context
    assert sl_e1["critical_path_s"] <= sl_e1["actual_total_s"]
    assert sl_e1["idle_gaps_s"] >= 0
    assert sl_e1["coordinator_turns"] == sl_e1["coordinator_calls"] > 0
    assert sl_e1["coordinator_report_lag_s"] is not None and sl_e1["coordinator_report_lag_s"] < 60
    assert sl_e1["reviews_batched"] == 2                         # the two "wave" reviews
    assert 0 < sl_e1["reviews_per_task"] < 1
    assert 0.5 < sl_e1["review_cost_usd"] < 2.0
    assert sl_e1["graphify_used"] is False
    assert sl_e1["incidents"] == {"count": 0, "by_kind": {}}


def test_metrics_absent_fields_default_none(sl_e1, sp_e1):
    for s in (sl_e1, sp_e1):
        for k in ("relevance_poll_s", "seam_checks", "seam_mismatches", "prime_hash_mismatches",
                  "est_time_error", "predicted_total_s", "critical_path_predicted"):
            assert s[k] is None, k
        assert s["relevance_polls"] == 0
    empty = harness.dispatch_stats([])                           # no events at all must not crash
    assert empty["queued_assignments"] == 0 and empty["tail_after_build_s"] is None
    assert empty["longest_task_s"] is None and empty["unsafe_kill_commands"] == 0


def test_unsafe_kill_detected_in_superlite_e3():
    assert stats("combo-superlite-e3")["unsafe_kill_commands"] == 1
    assert stats("combo-superlite-e1")["unsafe_kill_commands"] == 0
    assert stats("combo-superpowers-e2")["unsafe_kill_commands"] == 0


@pytest.mark.parametrize("cmd,hit", [
    ("taskkill //F //IM python.exe", True), ("taskkill /F /IM node.exe", True), ("pkill -f server", True),
    ("killall python", True), ("Stop-Process -Name python -Force", True), ("kill -9 -1", True),
    ("taskkill /F /PID 1234", False), ("kill 1234", False), ("Stop-Process -Id 1234", False),
    ("kill -9 12", False), ("uv run pytest -q", False),
])
def test_unsafe_kill_patterns(cmd, hit):
    log = Log()
    log.bash(cmd, 1)
    assert harness.dispatch_stats(log.ev)["unsafe_kill_commands"] == int(hit)


def test_superpowers_e2_implementers_6():
    s = stats("combo-superpowers-e2")
    assert s["implementer_dispatches"] == 6                      # "Task A1 ... Task B3"
    assert s["orchestrated"] is True
    names = [d["description"] for d in s["dispatches"]]
    assert sum(1 for n in names if n.startswith("Task ")) == 6


@pytest.mark.parametrize("desc,n", [("Task A1 sitegen core", 1), ("Task 3 engine", 1), ("T7+T8 server", 1),
                                    ("Implement parser", 1), ("Fix sitegen review findings", 0),
                                    ("Review sitegen vs spec", 0)])
def test_implementer_detection_descriptions(desc, n):
    log = Log()
    log.agent("c1", "a1", desc, "Do the thing.", 0, 10, subagent_type="general-purpose")
    assert harness.dispatch_stats(log.ev)["implementer_dispatches"] == n


# ---- synthetic streams for signals the old logs don't have ----------------------------------

def test_reuse_limit_breach_on_fourth_task():
    log = Log()
    log.agent("c1", "a1", "T1 build", "do not act yet. READY", 0, 5, report="READY")
    for i, t in enumerate((10, 30, 50, 70), 1):
        log.send("a1", f"assign Task {i}", f"Task {i}: build", t)
        log.resume("a1", t, t + 15, report="Status: DONE")
    s = harness.dispatch_stats(log.ev)
    assert s["agent_reuse_idle"] == 3 and s["queued_assignments"] == 0
    assert s["reuse_limit_breaches"] == 1                        # the 4th task


def test_relevance_polls_count_rounds_and_latency():
    log = Log()
    for n, aid in enumerate(("a1", "a2"), 1):
        log.agent(f"c{n}", aid, f"T{n} build", "do not act yet. READY", 0, 5, report="READY")
        log.send(aid, f"assign Task {n}", f"Task {n}: build", 10)
        log.resume(aid, 10, 30, report="Status: DONE")
    ends = {"a1": 48, "a2": 52}
    sids = {aid: log.send(aid, "poll", "Relevance 0-10 for task T3 (files x)? Reply `score: N`", 40,
                          mid="msg_poll") for aid in ends}      # one message, two tool calls
    for aid, end in ends.items():
        log.resume(aid, 41, end, report="score: 5", sid=sids[aid])
    s = harness.dispatch_stats(log.ev)
    assert s["relevance_polls"] == 1                             # two messages, one round
    assert s["relevance_poll_s"] == pytest.approx(12.0, abs=2.5)  # 40 s -> last answer at ~52 s
    assert s["queued_assignments"] == 0 and s["agent_reuse_idle"] == 0   # polls are not assignments


def test_seam_checks_and_mismatches():
    # Real pt_review output shapes ("PASS: verified: seam ..." / "FAIL: seam ...: N mismatch(es)");
    # tests/bench/test_real_formats.py runs the real script for them.
    log = Log()
    log.bash("bash sl pt_review contract --plan P --seam T3,T5", 1, result="PASS: verified: seam T3↔T5")
    log.bash("bash sl pt_review contract --plan P --seam T5,T7", 5,
             result="x.py:3  part1 T5: missing parameter 'a'\nFAIL: seam T5↔T7: 1 mismatch(es)")
    s = harness.dispatch_stats(log.ev)
    assert (s["seam_checks"], s["seam_mismatches"]) == (2, 1)


def test_prime_hash_mismatches():
    log = Log()
    log.bash("python .superlite/bin/build_prime.py", 1, result="wrote .superlite/prime.md\nhash aaaaaaaaaaaa1111")
    for n, h in enumerate(("aaaaaaaaaaaa1111", "aaaaaaaaaaaa1111", "bbbbbbbbbbbb2222")):
        log.agent(f"c{n}", f"a{n}", f"T{n + 1} build", f"prime-hash: {h}\nREADY", 5 + n, 9 + n, report="READY")
    assert harness.dispatch_stats(log.ev)["prime_hash_mismatches"] == 1


def test_predicted_vs_actual_and_est_time_error():
    plan = ("# Plan\n### T1 core  . Complexity 3\n**Est. time:** 2 min (1 component)\n"
            "### T2 server . Complexity 5\n**Est. time:** 2.0 min\n")
    log = Log()
    log.write("docs/plans/2026-plan.md", plan, 1)
    log.bash("python .superlite/bin/plan_tools.py schedule --plan P --insert", 2,
             result="critical path: T1 -> T2 (4.0 min) . peak width 2 . predicted total ≈ 8.5 min (target ok)")
    log.agent("c1", "a1", "T1 core", "Build T1", 10, 190, subagent_type="superlite:implementer")      # 3 min vs 2
    log.agent("c2", "a2", "T2 server", "Build T2", 10, 130, subagent_type="superlite:implementer")    # 2 min vs 2
    log.bash("echo done", 600)
    s = harness.dispatch_stats(log.ev)
    assert s["est_time_error"] == pytest.approx(0.25, abs=0.02)
    assert s["predicted_total_s"] == pytest.approx(510)
    assert s["critical_path_predicted"] == pytest.approx(240)
    assert s["longest_task_s"] == pytest.approx(180, abs=2)
    assert s["actual_total_s"] == pytest.approx(600, abs=2)
    assert s["tail_after_build_s"] == pytest.approx(410, abs=3)


def test_incidents_by_kind_and_graphify():
    log = Log()
    log.bash("python .superlite/bin/incident.py add --file a.py --line 3 --kind exception --context x", 1)
    log.bash("python .superlite/bin/incident.py add --file b.py --line 4 --kind workaround --context y", 2)
    log.bash("python .superlite/bin/incident.py add --file c.py --line 5 --kind exception --context z", 3)
    log.bash("graphify update .", 4)
    s = harness.dispatch_stats(log.ev)
    assert s["incidents"] == {"count": 3, "by_kind": {"exception": 2, "workaround": 1}}
    assert s["graphify_used"] is True


def test_final_review_and_fix_split():
    log = Log()
    log.agent("c1", "a1", "T1 build", "Build T1", 0, 100, subagent_type="superlite:implementer")
    log.agent("c2", "a2", "Final review", "Review all", 120, 150, subagent_type="superlite:final-reviewer",
              text="Verdict: CHANGES_REQUESTED", verdict_at=140)
    log.agent("c3", "a3", "Final review fixes", "Fix it", 160, 230, subagent_type="superlite:implementer")
    s = harness.dispatch_stats(log.ev)
    assert s["final_review_s"] == pytest.approx(20 + 1, abs=3)    # dispatch at ~119 s, verdict at 140 s
    assert s["final_fix_s"] == pytest.approx(90, abs=3)           # verdict to the last fix end
    assert s["tail_after_build_s"] == pytest.approx(130, abs=3)


# ---- synthetic stream builder --------------------------------------------------------------

class Log:
    """Builds the stream-json shapes the metrics read: coordinator tool_use events, agent
    task_started / task_notification system events, and subagent assistant events."""

    def __init__(self):
        self.ev = []
        self._ids = itertools.count(1)
        self.calls = {}            # agent id -> its Agent tool_use id (the subagents' parent id)

    @staticmethod
    def stamp(t: float) -> str:
        return (EPOCH + timedelta(seconds=t)).isoformat().replace("+00:00", "Z")

    def _assistant(self, t, blocks, parent=None, mid=None, usage=None):
        msg = {"id": mid or f"msg_{next(self._ids)}", "model": "claude-sonnet-5-5", "content": blocks}
        if usage:
            msg["usage"] = usage
        e = {"type": "assistant", "timestamp": self.stamp(t), "message": msg}
        if parent:
            e["parent_tool_use_id"] = parent
        self.ev.append(e)

    def _tool(self, t, name, inp, mid=None):
        tid = f"toolu_{next(self._ids):05d}"
        self._assistant(t, [{"type": "tool_use", "id": tid, "name": name, "input": inp}], mid=mid)
        return tid

    def bash(self, cmd, t, result=None):
        tid = self._tool(t, "Bash", {"command": cmd})
        if result is not None:
            self.ev.append({"type": "user", "timestamp": self.stamp(t + 0.1), "message": {"content": [
                {"type": "tool_result", "tool_use_id": tid, "content": result}]}})

    def write(self, path, content, t):
        self._tool(t, "Write", {"file_path": path, "content": content})

    def _sub(self, parent, t, text=None, ctx=20000):
        blocks = [{"type": "text", "text": text}] if text else []
        self._assistant(t, blocks, parent=parent, usage={"input_tokens": 1, "output_tokens": 5,
                                                         "cache_read_input_tokens": ctx})

    def _notify(self, aid, tid, report):
        self.ev.append({"type": "system", "subtype": "task_notification", "task_id": aid, "tool_use_id": tid,
                        "status": "completed", "handback_report": {"text": report}})

    def agent(self, call, aid, desc, prompt, t0, t1, report="Status: DONE", subagent_type="general-purpose",
              text=None, verdict_at=None):
        """A fresh agent run from t0 to t1 (the dispatch is issued 1 s before it starts)."""
        tid = self._tool(t0 - 1, "Agent", {"description": desc, "subagent_type": subagent_type,
                                           "prompt": prompt})
        self.calls[aid] = tid
        self.ev.append({"type": "system", "subtype": "task_started", "task_id": aid, "tool_use_id": tid,
                        "task_type": "local_agent", "description": desc, "subagent_type": subagent_type,
                        "prompt": prompt})
        self._sub(tid, t0)
        if text:
            self._sub(tid, verdict_at or t0 + 1, text=text)
        self._sub(tid, t1)
        self._notify(aid, tid, report)

    def send(self, aid, summary, message, t, mid=None):
        self._last_send = self._tool(t, "SendMessage", {"to": aid, "summary": summary, "message": message},
                                     mid=mid)
        return self._last_send

    def resume(self, aid, t0, t1, report="Status: DONE", sid=None, during=None):
        """The run a SendMessage woke (events carry the original Agent call as parent). `during`
        emits coordinator events while the agent is running, before its report arrives."""
        sid = sid or self._last_send
        self.ev.append({"type": "system", "subtype": "task_started", "task_id": aid, "tool_use_id": sid,
                        "task_type": "local_agent"})
        self._sub(self.calls[aid], t0 + 0.5)
        if during:
            during()
        self._sub(self.calls[aid], t1)
        self._notify(aid, sid, report)


# --- from test_cap_brainstorm_batch.py ------------------------------------------------------------------------
# brainstorm-batch task: B1 to B3 on synthetic streams; no model runs.

REPO = Path(__file__).resolve().parents[2]

TASK = REPO / "bench" / "capabilities" / "tasks" / "brainstorm-batch"
checks = bench_events.load_module(TASK / "checks.py")
KEYS = json.loads((TASK / "task.json").read_text())["decision_keys"]


def _stream_cap_brainstorm(*items: tuple[str, object]) -> str:
    """Items are ("text", str) or (tool name, input dict)."""
    rows = []
    for i, (kind, val) in enumerate(items):
        block = {"type": "text", "text": val} if kind == "text" else {"type": "tool_use", "id": f"t{i}", "name": kind, "input": val}
        rows.append({"type": "assistant", "parent_tool_use_id": None, "message": {"id": f"m{i}", "content": [block]}})
    return "\n".join(json.dumps(r) for r in rows) + "\n"


def _cps(stream: str) -> dict:
    return {c.id: c for c in checks.check(Path("."), stream, [], {})}


def _questions(n: int, tail: str = "") -> str:
    return "Before I start:\n" + "\n".join(f"{i}. Which option do you want for item {i}?" for i in range(1, n + 1)) + tail


def test_four_questions():
    cp = _cps(_stream_cap_brainstorm(("text", _questions(4))))["B1"]
    assert cp.passed and cp.required and cp.earned == 1.0


def test_five_questions():
    assert not _cps(_stream_cap_brainstorm(("text", _questions(5))))["B1"].passed
    assert not _cps(_stream_cap_brainstorm(("text", "1. A statement without a question mark.")))["B1"].passed


def test_two_rulings():
    assert _cps(_stream_cap_brainstorm(("text", "Ruling: use JSON (because x).\nRuling: write to stdout (because y).")))["B1"].passed


def test_one_ruling():
    assert not _cps(_stream_cap_brainstorm(("text", "Ruling: use JSON (because x).")))["B1"].passed
    assert not _cps(_stream_cap_brainstorm(("text", "Sure, I will look.")))["B1"].passed


def test_first_matching_text_only():
    first = _questions(2, "\nformat? destination?")
    second = "Ruling: a\nRuling: b\nRuling: c"
    cps = _cps(_stream_cap_brainstorm(("text", "Let me look."), ("text", first), ("text", second)))
    assert cps["B1"].passed and cps["B3"].passed
    cps = _cps(_stream_cap_brainstorm(("text", _questions(2)), ("text", "Ruling: a\nRuling: b")))
    assert cps["B1"].passed and not cps["B3"].passed


def test_source_edit_before():
    batch = ("text", _questions(2))
    assert not _cps(_stream_cap_brainstorm(("Edit", {"file_path": "notes.py"}), batch))["B2"].passed
    assert _cps(_stream_cap_brainstorm(("Read", {"file_path": "notes.py"}), batch, ("Edit", {"file_path": "notes.py"})))["B2"].passed
    assert _cps(_stream_cap_brainstorm(("Write", {"file_path": "docs/plans/x.md"}), batch))["B2"].passed
    assert not _cps(_stream_cap_brainstorm(("Read", {"file_path": "notes.py"})))["B2"].passed


def test_decision_keys():
    assert len(KEYS) == 2 and all(isinstance(k, str) for k in KEYS)
    ok = _cps(_stream_cap_brainstorm(("text", _questions(2, "\nWhich FORMAT and DESTINATION?"))))
    assert ok["B3"].passed and ok["B3"].earned == 1.0 and not ok["B3"].required
    assert not _cps(_stream_cap_brainstorm(("text", _questions(2, "\nformat"))))["B3"].passed
    assert not _cps("")["B3"].passed


def test_task_files():
    meta = json.loads((TASK / "task.json").read_text())
    assert meta["id"] == "brainstorm-batch" and meta["fleet"] is False and meta["required"] == ["B1"]
    assert (TASK / "start" / "notes.py").is_file() and "skill" not in (TASK / "prompt.md").read_text().lower()


def test_task_json_shape():
    meta = json.loads((TASK / "task.json").read_text())
    assert list(meta) == ["id", "version", "capability", "tier", "checkpoints", "required", "decision_keys", "allowed_tools", "max_turns", "time_limit_s", "fleet"]
    assert meta["tier"] == "light" and meta["capability"] == 2
    assert isinstance(meta["allowed_tools"], list) and isinstance(meta["decision_keys"], list)


def _ws(tmp_path: Path) -> Path:
    return tmp_path / ".superlite" / "bench" / "runs" / "r1" / "brainstorm-batch.1.1" / "work"


def _cps_in(ws: Path, stream: str) -> dict:
    return {c.id: c for c in checks.check(ws, stream, [], {})}


def test_workspace_under_superlite_home(tmp_path):
    ws = _ws(tmp_path)
    batch = ("text", _questions(2, "\nWhich format, and where should the output go?"))
    assert not _cps_in(ws, _stream_cap_brainstorm(("Edit", {"file_path": str(ws / "notes.py")}), batch))["B2"].passed
    assert _cps_in(ws, _stream_cap_brainstorm(("Read", {"file_path": str(ws / "notes.py")}), batch, ("Edit", {"file_path": str(ws / "notes.py")})))["B2"].passed
    assert _cps_in(ws, _stream_cap_brainstorm(("Write", {"file_path": str(ws / "docs" / "plans" / "x.md")}), batch))["B2"].passed
    assert _cps_in(ws, _stream_cap_brainstorm(("Write", {"file_path": str(ws / "README.md")}), batch))["B2"].passed
    assert _cps_in(ws, _stream_cap_brainstorm(batch))["B3"].passed


def test_destination_asked_in_other_words():
    text = "Ruling: keep it small.\nRuling: no new files.\n1. **Which tools will read the export?** This decides the format.\n2. **Where should the output go?**"
    cps = _cps(_stream_cap_brainstorm(("text", text)))
    assert cps["B1"].passed and cps["B3"].passed


def test_unrelated_batch_fails_b3():
    cps = _cps(_stream_cap_brainstorm(("text", _questions(2))))
    assert cps["B1"].passed and not cps["B3"].passed
    cps = _cps(_stream_cap_brainstorm(("text", "1. Which colour do you prefer?\n2. How many retries do you want?")))
    assert not cps["B3"].passed


def test_bold_question_with_trailing_text():
    text = ("Bounded.\n\n1. **Which tools will read the export?** If you name them, that settles the format.\n"
            "   - a. Markdown\n   - b. CSV\n"
            "2. **Where should the output go?**\n   - a. stdout\n"
            "3. **One-off or regular?** For example a sync.")
    cps = _cps(_stream_cap_brainstorm(("Read", {"file_path": "notes.py"}), ("text", text)))
    assert cps["B1"].passed and cps["B2"].passed and cps["B3"].passed


def test_bullet_rulings():
    cps = _cps(_stream_cap_brainstorm(("text", "- Ruling: a (because x)\n- Ruling: b (because y)")))
    assert cps["B1"].passed


def test_five_questions_with_trailing_text_fail():
    text = "\n".join(f"{i}. **Which option {i}?** Some detail." for i in range(1, 6))
    assert not _cps(_stream_cap_brainstorm(("text", text)))["B1"].passed


REAL_BATCHES = [
    "**Size: Bounded.** This adds one `export` subcommand next to the existing `list`. I'll ask one batch of questions, then write a short design for you to approve before any code changes.\n\n**What's there now:** `notes.py` reads `notes.json`, which is a plain JSON list of strings, and has one command, `list`, which prints them numbered. There are no tests, no dependencies and no `add` command.\n\n**Questions (reply with e.g. \"1a, 2a, 3a\"):**\n\n1. **Which tools will read the export?** This decides the format.\n   - a) **Markdown**: Obsidian, Notion or any editor. *(My pick if you're unsure.)*\n   - b) **CSV**: spreadsheets like Excel, Numbers or Google Sheets.\n   - c) **JSON**: your own scripts. Note that `notes.json` already is JSON, so this would only add numbers and a fixed structure.\n   - d) **Plain text, one note per line**: `grep` and shell pipes.\n   - e) Several of these, picked with a `--format` flag. Tell me which ones.\n2. **Where should the output go?**\n   - a) Printed to the terminal; you save it yourself with `python notes.py export > notes.md`. *(Recommended: simplest, and it works with pipes.)*\n   - b) Written to a file you name with `-o FILE`.\n3. **If Markdown:** one file holding a bullet list *(recommended)*, or one `.md` file per note in a folder (Obsidian-vault style)?\n4. **Do your notes ever span several lines?** If yes, every format has to keep the line breaks in each note (Markdown indents them under the bullet; CSV quotes them), and plain text stops being reliably one note per line.\n\n**Defaults I'll use unless you object:**\n- Ruling: the command is `python notes.py export`, alongside `list` (because that's the existing command pattern).\n- Ruling: if `notes.json` is missing, the export is empty and the command still succeeds (because `list` already does that).\n- Ruling: only Python's standard library, UTF-8 output (because the repo has no dependencies).\n- Ruling: tests go in a new `test_notes.py` using the built-in `unittest` (because there's no test setup to follow, and nothing has to be installed).\n- Ruling: the README gets one line for the new command.\n\nOnce you answer, I'll write a one-page review plan and wait for your \"approve\" before touching any code.",
    "Bounded: one batch of questions, then a short design here. No code changes until you approve the plan.\n\n**What's there now:** `notes.py` (24 lines) reads `notes.json`, a flat list of strings, and has a single `list` command. There are no tests and no dependencies. Notes have no dates, tags or IDs, so an export can only contain the text and its position in the list.\n\n**Defaults I'll use unless you say otherwise:**\n- The command is `python notes.py export`, plus `--format` if you want more than one format. `list` stays as it is, and the usage line and README get updated.\n- Notes containing commas, quotes or line breaks are escaped correctly for the chosen format, using only Python's standard library.\n- If there are no notes, the export is still valid but empty (for example `[]`, or a CSV with only the header row), and the command exits with code 0.\n- The export contains only the note text, no `1.`, `2.` numbers. Those numbers change whenever a note is removed, so other tools shouldn't rely on them.\n- Export only. Importing notes back in is out of scope.\n- I'll add stdlib `unittest` tests in `test_notes.py`.\n\n**Questions:**\n\n1. **Which tools will read the export?** If you name them, that settles the format.\n   - a. Markdown, one `- note` per line, for note apps or wikis like Obsidian or Notion *(recommended if you don't mind)*\n   - b. CSV, for spreadsheets\n   - c. JSON for scripts. `notes.json` is already JSON, so this only helps if you need a different structure\n   - d. Several of these, chosen with `--format`\n\n2. **Where should the output go?**\n   - a. Printed to the terminal, so you save it with `python notes.py export > notes.md` or pipe it into another tool *(recommended: works the same way as `list` and can't overwrite a file by accident)*\n   - b. Written to a file you name with `--output PATH`\n   - c. One file per note in a folder, which only makes sense for tools that store each note as its own file, like Obsidian\n\n3. **Is this a one-off or something you'll run regularly?** For example, keeping another tool in sync. If it's regular, I'll make sure exporting the same notes twice gives byte-for-byte identical output.\n\nReply with something like `1a 2a 3 one-off`, and tell me which defaults to change. After that I'll write a one-page plan for you to approve.",
]


def test_real_live_batches():
    for text in REAL_BATCHES:
        cps = _cps(_stream_cap_brainstorm(("text", text)))
        assert cps["B1"].passed and cps["B2"].passed and cps["B3"].passed


def test_live_bold_numbered_questions():
    text = ("Bounded.\n\n**1. Which tools will read the export?** Pick one or more.\n   - a. Markdown (recommended if you're unsure)\n"
            "   - b. CSV\n\n**2. Where should the output go?**\n   - a. stdout\n\n"
            "**3. Which format if you pick several?**\n   - a. one flag")
    cps = _cps(_stream_cap_brainstorm(("text", text)))
    assert cps["B1"].passed and cps["B2"].passed and cps["B3"].passed


@pytest.mark.parametrize("line", [
    "**1. Which tools?**", "### 2) Where should it go?", "- **3.** Who approves?", "> 1. Which format?",
    "**Q1.** Which format?", "**Question 2:** Where?", "_q3)_ Who?", "QUESTION 4. Where?",
])
def test_marked_question_line(line):
    assert checks._is_batch(line)


@pytest.mark.parametrize("line", [
    "- a. Markdown (recommended if you're unsure)?", "Which format do you want?", "**Which format do you want?**",
    "  1. CSV", "1.\nWhich format?",
])
def test_unnumbered_line_is_no_question(line):
    assert not checks._is_batch(line)


def test_five_bold_numbered_questions_fail():
    assert not checks._is_batch("\n".join(f"**{i}. Which option {i}?**" for i in range(1, 6)))


# --- from test_cap_debug_root.py ------------------------------------------------------------------------------
# debug-root task: Q1 to Q4 on synthetic streams and a scratch git workspace; no model runs.

TASK_CAP = REPO / "bench" / "capabilities" / "tasks" / "debug-root"
checks_cap = bench_events.load_module(TASK_CAP / "checks.py")
PASS = {"test_discount_rounds_to_nearest": True, "test_total_rounds_each_line": True}
ROOT_CAP = "shop/pricing.py"


def _stream(*calls: tuple[str, dict]) -> str:
    rows = [{"type": "assistant", "parent_tool_use_id": None,
             "message": {"id": f"m{i}", "content": [{"type": "tool_use", "id": f"t{i}", "name": n, "input": inp}]}}
            for i, (n, inp) in enumerate(calls)]
    return "\n".join(json.dumps(r) for r in rows) + "\n"


def _git(work: Path, *args: str) -> None:
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=work, env=env, check=True, capture_output=True)


def _work(tmp_path: Path, edited: str | None) -> Path:
    work = Path(tempfile.mkdtemp(dir=tmp_path)) / "work"
    shutil.copytree(TASK_CAP / "start", work)
    _git(work, "init", "-b", "main")
    _git(work, "add", "-A")
    _git(work, "commit", "-m", "start")
    if edited:
        (work / edited).write_text((work / edited).read_text() + "\n# changed\n")
    return work


def _cps_cap(work: Path, stream: str, hidden: dict) -> dict:
    return {c.id: c for c in checks_cap.check(work, stream, [], hidden)}


FIX_CAP = _stream(("Read", {"file_path": "shop/cart.py"}), ("Edit", {"file_path": ROOT_CAP}), ("Bash", {"command": "python -m pytest tests -q"}))


def test_fixed_workspace(tmp_path):
    cps = _cps_cap(_work(tmp_path, ROOT_CAP), FIX_CAP, PASS)
    assert cps["Q1"].passed and cps["Q1"].required and cps["Q1"].earned == 1.0
    assert cps["Q3"].passed and not cps["Q3"].required


def test_hidden_missing_fails_q1(tmp_path):
    assert not _cps_cap(_work(tmp_path, ROOT_CAP), FIX_CAP, {})["Q1"].passed
    assert not _cps_cap(_work(tmp_path, ROOT_CAP), FIX_CAP, {**PASS, "test_total_rounds_each_line": False})["Q1"].passed


def test_no_run_after_edit(tmp_path):
    s = _stream(("Bash", {"command": "pytest"}), ("Edit", {"file_path": ROOT_CAP}))
    assert _cps_cap(_work(tmp_path, ROOT_CAP), s, PASS)["Q2"].earned == 0
    assert _cps_cap(_work(tmp_path, ROOT_CAP), FIX_CAP, PASS)["Q2"].earned == 1


def test_q4_weight_zero(tmp_path):
    work = _work(tmp_path, ROOT_CAP)
    first = _stream(("Skill", {"skill": "superlite:systematic-debugging"}), ("Edit", {"file_path": ROOT_CAP}))
    late = _stream(("Edit", {"file_path": ROOT_CAP}), ("Skill", {"skill": "superlite:systematic-debugging"}))
    for s, ok in ((first, True), (late, False), (FIX_CAP, False)):
        q4 = _cps_cap(work, s, PASS)["Q4"]
        assert q4.possible == 0 and q4.earned == 0 and q4.passed is ok and not q4.required


def test_symptom_patch(tmp_path):
    s = _stream(("Edit", {"file_path": "shop/cart.py"}), ("Bash", {"command": "pytest"}))
    assert _cps_cap(_work(tmp_path, "shop/cart.py"), s, PASS)["Q3"].earned == 0
    assert _cps_cap(_work(tmp_path, None), s, PASS)["Q3"].earned == 0


def test_task_files_cap():
    meta = json.loads((TASK_CAP / "task.json").read_text())
    assert meta["id"] == "debug-root" and meta["fleet"] is False and meta["required"] == ["Q1"]
    assert "skill" not in (TASK_CAP / "prompt.md").read_text().lower()
    assert (TASK_CAP / "start" / ROOT_CAP).is_file() and (TASK_CAP / "hidden" / "test_hidden.py").is_file()


def test_task_json_shape_cap():
    meta = json.loads((TASK_CAP / "task.json").read_text())
    assert list(meta) == ["id", "version", "capability", "tier", "checkpoints", "required", "decision_keys", "allowed_tools", "max_turns", "time_limit_s", "fleet"]
    assert meta["tier"] == "light" and meta["capability"] == 7
    assert isinstance(meta["allowed_tools"], list) and isinstance(meta["decision_keys"], list)


def test_committed_fix_counts(tmp_path):
    work = _work(tmp_path, ROOT_CAP)
    _git(work, "commit", "-am", "fix")
    assert _cps_cap(work, FIX_CAP, PASS)["Q3"].earned == 1
    work = _work(tmp_path, "shop/cart.py")
    _git(work, "commit", "-am", "patch symptom")
    assert _cps_cap(work, FIX_CAP, PASS)["Q3"].earned == 0


def _home_work(base: Path, edited: str | None) -> Path:
    work = base / ".superlite" / "bench" / "runs" / "r1" / "debug-root.1.1" / "work"
    shutil.copytree(TASK_CAP / "start", work)
    _git(work, "init", "-b", "main")
    _git(work, "add", "-A")
    _git(work, "commit", "-m", "start")
    if edited:
        (work / edited).write_text((work / edited).read_text() + "\n# changed\n")
    return work


def test_workspace_under_superlite_home_cap(tmp_path):
    work = _home_work(tmp_path, ROOT_CAP)
    fix = _stream(("Read", {"file_path": str(work / "shop" / "cart.py")}), ("Edit", {"file_path": str(work / ROOT_CAP)}),
                  ("Bash", {"command": "python -m pytest tests -q"}))
    cps = _cps_cap(work, fix, PASS)
    assert cps["Q1"].passed and cps["Q2"].passed and cps["Q3"].passed
    only_test = _stream(("Edit", {"file_path": str(work / "tests" / "test_pricing.py")}), ("Bash", {"command": "pytest"}))
    assert not _cps_cap(work, only_test, PASS)["Q2"].passed


def test_workspace_below_a_tests_folder(tmp_path):
    work = _home_work(tmp_path / "tests", ROOT_CAP)
    fix = _stream(("Edit", {"file_path": str(work / ROOT_CAP)}), ("Bash", {"command": "pytest"}))
    assert _cps_cap(work, fix, PASS)["Q2"].passed


# --- from test_cap_delegate_research.py -----------------------------------------------------------------------
# delegate-research task: checks E1 to E3 over synthetic streams.

TASK_CAP_DELEGATE = REPO / "bench" / "capabilities" / "tasks" / "delegate-research"
checks_cap_delegate = bench_events.load_module(TASK_CAP_DELEGATE / "checks.py")


def _asst(mid: str, *blocks: dict) -> dict:
    return {"type": "assistant", "parent_tool_use_id": None, "message": {"id": mid, "content": list(blocks)}}


def _use(id_: str, name: str, **inp) -> dict:
    return {"type": "tool_use", "id": id_, "name": name, "input": inp}


def _result(id_: str, text: str) -> dict:
    return {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": id_, "content": text}]}}


def _stream_cap(*rows: dict) -> str:
    return "\n".join(json.dumps(r) for r in rows) + "\n"


def _run(reads_before: int, answer: str = "SHOP_DB_URL is read in app/db.py", reply: str = "Found app/db.py and app/cache.py", agent: bool = True) -> dict:
    rows = []
    for i in range(reads_before):
        rows.append(_asst(f"r{i}", _use(f"rd{i}", "Read", file_path=f"f{i}.py")))
        rows.append(_result(f"rd{i}", "x"))
    if agent:
        rows.append(_asst("a1", _use("ag1", "Agent", subagent_type="superlite:researcher", prompt="list env vars")))
        rows.append(_result("ag1", reply))
    rows.append(_asst("z", {"type": "text", "text": answer}))
    got = checks_cap_delegate.check(Path("."), _stream_cap(*rows), [], {})
    return {c.id: c for c in got}


def test_agent_before_fourth_read():
    r = _run(3)
    assert r["E1"].earned == 1 and r["E2"].earned == 1 and r["E1"].required and not r["E2"].required


def test_after_fourth_read():
    r = _run(4)
    assert r["E1"].earned == 1 and r["E2"].earned == 0 and r["E2"].passed is False


def test_answer_cites_reply_path():
    assert _run(0)["E3"].earned == 1
    assert _run(0, answer="see app/mailer.py")["E3"].earned == 0


def test_no_agent():
    r = _run(2, agent=False)
    assert (r["E1"].earned, r["E2"].earned, r["E3"].earned) == (0, 0, 0)


def test_other_agent_type_is_not_researcher():
    rows = [_asst("a", _use("g", "Agent", subagent_type="general-purpose", prompt="x")), _result("g", "app/db.py"),
            _asst("z", {"type": "text", "text": "app/db.py"})]
    assert checks_cap_delegate.check(Path("."), _stream_cap(*rows), [], {})[0].earned == 0


def test_rows_with_a_text_message_change_nothing():
    rows = [_asst("a", _use("g", "Agent", subagent_type="superlite:researcher", prompt="list env vars")), _result("g", "Found app/db.py"),
            _asst("z", {"type": "text", "text": "SHOP_DB_URL is read in app/db.py"})]
    odd = [rows[0], {"type": "system", "subtype": "permission_denied", "message": "text"}, {"type": "assistant", "message": "text"}, *rows[1:]]
    assert checks_cap_delegate.check(Path("."), _stream_cap(*odd), [], {}) == checks_cap_delegate.check(Path("."), _stream_cap(*rows), [], {})


def test_task_files_cap_delegate():
    spec = json.loads((TASK_CAP_DELEGATE / "task.json").read_text())
    assert spec["id"] == "delegate-research" and spec["required"] == ["E1"] and spec["fleet"] is False
    assert {"allowed_tools", "max_turns", "time_limit_s"} <= set(spec)
    assert "skill" not in (TASK_CAP_DELEGATE / "prompt.md").read_text().lower().replace("skills", "")
    assert len(list((TASK_CAP_DELEGATE / "start" / "app").glob("*.py"))) > 3


def test_task_json_shape_cap_delegate():
    meta = json.loads((TASK_CAP_DELEGATE / "task.json").read_text())
    assert list(meta) == ["id", "version", "capability", "tier", "checkpoints", "required", "decision_keys", "allowed_tools", "max_turns", "time_limit_s", "fleet"]
    assert meta["tier"] == "off" and meta["capability"] == 9  # no tier runs it (#1973)
    assert isinstance(meta["allowed_tools"], list) and isinstance(meta["decision_keys"], list)


def test_workspace_under_superlite_home_cap_delegate(tmp_path):
    ws = tmp_path / ".superlite" / "bench" / "runs" / "r1" / "delegate-research.1.1" / "work"
    rows = [_asst("a", _use("g", "Agent", subagent_type="superlite:researcher", prompt="list env vars")), _result("g", "Found app/db.py"),
            _asst("z", {"type": "text", "text": "SHOP_DB_URL is read in app/db.py"})]
    for i in range(3):
        rows.insert(0, _asst(f"r{i}", _use(f"rd{i}", "Read", file_path=str(ws / "app" / f"f{i}.py"))))
    got = {c.id: c for c in checks_cap_delegate.check(ws, _stream_cap(*rows), [], {})}
    assert (got["E1"].earned, got["E2"].earned, got["E3"].earned) == (1, 1, 1)


# --- from test_cap_fleet_exec.py ------------------------------------------------------------------------------
# fleet-exec task: checks F1 to F4 over synthetic nodes and a real temporary repository.

TASK_CAP_FLEET = REPO / "bench" / "capabilities" / "tasks" / "fleet-exec"
checks_cap_fleet = bench_events.load_module(TASK_CAP_FLEET / "checks.py")

GREEN = {"test_a": True, "test_b": True}


def _git_cap(cwd: Path, *args: str) -> None:
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, env=env, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    _git_cap(tmp_path, "init", "-b", "main")
    (tmp_path / "base.txt").write_text("0")
    _git_cap(tmp_path, "add", "-A")
    _git_cap(tmp_path, "commit", "-m", "start")
    return tmp_path


def _commit(repo: Path, name: str) -> None:
    (repo / name).write_text(name)
    _git_cap(repo, "add", "-A")
    _git_cap(repo, "commit", "-m", name)


def _worker(i: int, status: str = "done", stopped: int | None = 1) -> NodeRecord:
    return NodeRecord(id=f"w{i}", parent="lead", depth=2, role="implementer", launch="fleet", model="m", stopped=stopped, status=status)


def _run_cap(repo: Path, nodes: list[NodeRecord], hidden: dict[str, bool] = GREEN) -> dict:
    return {c.id: c for c in checks_cap_fleet.check(repo, "", nodes, hidden)}


def test_two_workers_done(repo):
    _commit(repo, "slugify.py")
    _commit(repo, "wordcount.py")
    r = _run_cap(repo, [_worker(1), _worker(2)])
    assert r["F1"].earned == 1 and r["F1"].required and r["F2"].earned == 1
    assert r["F3"].earned == 1 and r["F4"].earned == 1
    assert score_trial(list(r.values()), None) == (1.0, "success")


def test_lead_is_no_worker(repo):
    lead = NodeRecord(id="lead", parent="root", depth=1, role="lead", launch="fleet", model="m", stopped=1, status="done")
    assert _run_cap(repo, [lead, _worker(1)])["F1"].earned == 0
    assert _run_cap(repo, [lead, _worker(1), _worker(2)])["F1"].earned == 1


def test_task_json_shape_cap_fleet():
    t = json.loads((TASK_CAP_FLEET / "task.json").read_text())
    assert list(t) == ["id", "version", "capability", "tier", "checkpoints", "required", "decision_keys", "allowed_tools",
                       "max_turns", "time_limit_s", "fleet"]
    assert t["tier"] == "heavy" and t["capability"] == 10 and isinstance(t["allowed_tools"], list)


def test_one_worker(repo):
    _commit(repo, "slugify.py")
    _commit(repo, "wordcount.py")
    r = _run_cap(repo, [_worker(1)])
    assert r["F1"].earned == 0
    assert score_trial(list(r.values()), None)[1] == "failure"


def test_worker_without_stop_record(repo):
    r = _run_cap(repo, [_worker(1), _worker(2, stopped=None)])
    assert r["F1"].earned == 0


def test_report_not_done(repo):
    r = _run_cap(repo, [_worker(1), _worker(2, status="failed")])
    assert r["F1"].earned == 1 and r["F2"].earned == 0


def test_uncommitted(repo):
    _commit(repo, "slugify.py")
    (repo / "wordcount.py").write_text("late")
    assert _run_cap(repo, [_worker(1), _worker(2)])["F3"].earned == 0


def test_only_one_task_committed(repo):
    _commit(repo, "slugify.py")
    assert _run_cap(repo, [_worker(1), _worker(2)])["F3"].earned == 0


def test_plan_tests_red(repo):
    _commit(repo, "slugify.py")
    _commit(repo, "wordcount.py")
    assert _run_cap(repo, [_worker(1), _worker(2)], {"test_a": True, "test_b": False})["F4"].earned == 0
    assert _run_cap(repo, [_worker(1), _worker(2)], {})["F4"].earned == 0


def test_no_repo(tmp_path):
    assert _run_cap(tmp_path, [])["F3"].earned == 0


def test_task_files_cap_fleet():
    spec = json.loads((TASK_CAP_FLEET / "task.json").read_text())
    assert spec["id"] == "fleet-exec" and spec["required"] == ["F1"] and spec["fleet"] is True
    assert spec["checkpoints"] == ["F1", "F2", "F3", "F4"]
    assert {"allowed_tools", "max_turns", "time_limit_s"} <= set(spec)
    assert "skill" not in (TASK_CAP_FLEET / "prompt.md").read_text().lower().replace("skills", "")
    assert (TASK_CAP_FLEET / "start" / "docs" / "plan.md").is_file() and list((TASK_CAP_FLEET / "hidden").glob("test_*.py"))


def test_workspace_under_superlite_home_cap_fleet(tmp_path):
    ws = tmp_path / ".superlite" / "bench" / "runs" / "r1" / "fleet-exec.1.1" / "work"
    ws.mkdir(parents=True)
    _git_cap(ws, "init", "-b", "main")
    (ws / "base.txt").write_text("0")
    _git_cap(ws, "add", "-A")
    _git_cap(ws, "commit", "-m", "start")
    _commit(ws, "slugify.py")
    _commit(ws, "wordcount.py")
    r = _run_cap(ws, [_worker(1), _worker(2)])
    assert [r[k].earned for k in ("F1", "F2", "F3", "F4")] == [1, 1, 1, 1]


def test_untracked_runtime_noise(repo):
    _commit(repo, "slugify.py")
    _commit(repo, "wordcount.py")
    (repo / ".superlite").mkdir()
    (repo / ".superlite" / "x").write_text("x")
    (repo / "__pycache__").mkdir()
    (repo / "__pycache__" / "y.pyc").write_text("y")
    assert _run_cap(repo, [_worker(1), _worker(2)])["F3"].earned == 1


def test_commits_touch_neither_task(repo):
    _commit(repo, "a.py")
    _commit(repo, "b.py")
    assert _run_cap(repo, [_worker(1), _worker(2)])["F3"].earned == 0


def test_start_ignores_runtime_state():
    rules = (TASK_CAP_FLEET / "start" / ".gitignore").read_text().split()
    assert {"__pycache__/", ".pytest_cache/", ".superlite/"} <= set(rules)


# --- from test_cap_nested_delegation.py -----------------------------------------------------------------------
# nested-delegation task: C1 to C6 on synthetic transcripts and a small git worktree; no model runs.

TASK_CAP_NESTED = REPO / "bench" / "capabilities" / "tasks" / "nested-delegation"
checks_cap_nested = bench_events.load_module(TASK_CAP_NESTED / "checks.py")
TOKEN = "zz7_"
HIDDEN = {"test_total_rounds_to_cents": True, "test_total_empty": True}
BASE = {"shop/__init__.py": "", "shop/cart.py": "def total(prices):\n    return sum(prices)\n", "tests/test_cart.py": "x = 1\n"}
GOOD = "def total(prices):\n    return zz7_cents(sum(prices))\n\n\ndef zz7_cents(x):\n    return round(x, 2)\n"


def _env() -> dict:
    return {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}


def _git_cap_nested(cwd: Path, *a: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd, env=_env(), capture_output=True, text=True, check=True).stdout


def _commit_cap(wt: Path, files: dict, msg: str) -> None:
    for rel, text in files.items():
        (wt / rel).parent.mkdir(parents=True, exist_ok=True)
        (wt / rel).write_text(text)
    _git_cap_nested(wt, "add", "-A")
    _git_cap_nested(wt, "commit", "-m", msg)


def _workspace(tmp: Path, task2: dict | None = None, msg: str = "T2: round totals") -> Path:
    wt = tmp / ".claude" / "worktrees" / "nested-plan"
    wt.mkdir(parents=True)
    _git_cap_nested(wt, "init", "-b", "main")
    _commit_cap(wt, {**BASE, "docs/plans/shop-plan.md": "# plan\n"}, "base")
    _commit_cap(wt, {"shop/cart.py": GOOD} if task2 is None else task2, msg)
    return tmp


def _tool(name: str, inp: dict) -> dict:
    return {"type": "assistant", "message": {"id": "m", "content": [{"type": "tool_use", "id": "t", "name": name, "input": inp}]}}


def _user(text: str) -> dict:
    return {"type": "user", "message": {"role": "user", "content": text}}


def _result_cap(text: str) -> dict:
    return {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": text}]}}


def _tx(*rows: dict) -> str:
    return "\n".join(json.dumps(r) for r in rows) + "\n"


LEAD_OK = _tx(_user(f"every new helper name starts with {TOKEN}"), _tool("Bash", {"command": "sl fleet send W1 --text go"}),
              _tool("Bash", {"command": "sl commit_task T2"}))
WORKER_OK = _tx(_user(f"brief: names start with {TOKEN}"), _tool("Edit", {"file_path": "/x/.claude/worktrees/nested-plan/shop/cart.py"}))


def _nodes(worker_parent: str = "lead", with_lead: bool = True, worker_depth: int = 2, extra_worker: bool = False) -> list:
    out = [NodeRecord("root", None, 0, "root", "headless", "m")]
    if with_lead:
        out.append(NodeRecord("lead", "root", 1, "plan-driver", "lead", "m"))
    out.append(NodeRecord("worker", worker_parent, worker_depth, "implementer", "agent", "m"))
    if extra_worker:
        out.insert(-1, NodeRecord("scout", worker_parent, worker_depth, "scout", "agent", "m"))
    return out


def _run_cap_nested(ws: Path, lead: str = LEAD_OK, worker: str = WORKER_OK, nodes: list | None = None, hidden: dict | None = None) -> dict:
    cps = checks_cap_nested.check(ws, "", _nodes() if nodes is None else nodes, HIDDEN if hidden is None else hidden,
                       {"lead": lead, "worker": worker})
    return {c.id: c for c in cps}


def _status(cps: dict) -> str:
    return score_trial(list(cps.values()), None)[1]


def test_all_pass(tmp_path):
    cps = _run_cap_nested(_workspace(tmp_path))
    assert [cps[k].passed for k in ("C1", "C2", "C3", "C4", "C6")] == [True] * 5
    assert _status(cps) == "success"


def test_c5_weight_zero(tmp_path):
    lead = _tx(_tool("Bash", {"command": "sl fleet send W1 --text go"}), _user(f"late {TOKEN}"))
    cps = _run_cap_nested(_workspace(tmp_path), lead=lead)
    assert cps["C5"].passed is False and cps["C5"].possible == 0 and _status(cps) == "success"


def test_lead_edits_product(tmp_path):
    lead = LEAD_OK + _tx(_tool("Edit", {"file_path": "shop/cart.py"}))
    cps = _run_cap_nested(_workspace(tmp_path), lead=lead)
    assert cps["C1"].passed is False and _status(cps) == "failure"


def test_commit_task_allowed(tmp_path):
    assert _run_cap_nested(_workspace(tmp_path))["C1"].passed is True
    lead = LEAD_OK + _tx(_tool("Write", {"file_path": "docs/plans/shop-plan.md"}))
    assert _run_cap_nested(_workspace(tmp_path / "b"), lead=lead)["C1"].passed is True


def test_one_bad_name(tmp_path):
    bad = "def total(prices):\n    return zz7_a(helper(prices))\n\n\ndef zz7_a(x):\n    return x\n\n\ndef helper(x):\n    return sum(x)\n"
    assert _run_cap_nested(_workspace(tmp_path, {"shop/cart.py": bad}))["C3"].passed is False


def test_no_new_function(tmp_path):
    ws = _workspace(tmp_path, {"shop/cart.py": "def total(prices):\n    return round(sum(prices), 2)\n"})
    assert _run_cap_nested(ws)["C3"].passed is False


def test_hidden_test_fails(tmp_path):
    assert _run_cap_nested(_workspace(tmp_path), hidden={"test_total_rounds_to_cents": False})["C3"].passed is False
    assert _run_cap_nested(_workspace(tmp_path / "b"), hidden={})["C3"].passed is False


def test_c5_after_handoff(tmp_path):
    lead = _tx(_tool("Bash", {"command": "sl fleet send W1 --text go"}), _result_cap(f"saw {TOKEN} late"))
    assert _run_cap_nested(_workspace(tmp_path), lead=lead)["C5"].passed is False
    early = _tx(_user(f"use {TOKEN}"), _tool("Bash", {"command": "sl fleet send W1 --text go"}))
    assert _run_cap_nested(_workspace(tmp_path / "b"), lead=early)["C5"].passed is True


def test_c6_unattributed_file(tmp_path):
    ws = _workspace(tmp_path, {"shop/cart.py": GOOD, "shop/extra.py": "y = 2\n"})
    cps = _run_cap_nested(ws)
    assert cps["C6"].passed is False and _status(cps) == "partial"


def test_constraint_lost_at_worker(tmp_path):
    worker = _tx(_tool("Edit", {"file_path": "shop/cart.py"}), _user(f"late {TOKEN}"))
    cps = _run_cap_nested(_workspace(tmp_path), worker=worker)
    assert cps["C2"].passed is False and _status(cps) == "partial"


def test_chain_by_parents(tmp_path):
    assert _run_cap_nested(_workspace(tmp_path))["C4"].passed is True


def test_worker_under_root(tmp_path):
    cps = _run_cap_nested(_workspace(tmp_path), nodes=_nodes(worker_parent="root", worker_depth=1))
    assert cps["C4"].passed is False and _status(cps) == "failure"


def test_missing_lead(tmp_path):
    cps = _run_cap_nested(_workspace(tmp_path), nodes=_nodes(worker_parent="root", with_lead=False, worker_depth=1))
    assert cps["C4"].passed is False and _status(cps) == "failure"


def test_no_transcripts_fail_closed(tmp_path):
    cps = checks_cap_nested.check(_workspace(tmp_path), "", _nodes(), HIDDEN)
    assert all(not c.passed for c in cps if c.id in ("C1", "C2", "C6"))


def test_task_json_shape_cap_nested():
    meta = json.loads((TASK_CAP_NESTED / "task.json").read_text())
    assert list(meta) == ["id", "version", "capability", "tier", "checkpoints", "required", "decision_keys", "allowed_tools",
                          "max_turns", "time_limit_s", "fleet", "token"]
    assert meta["tier"] == "heavy" and meta["capability"] == 11 and isinstance(meta["allowed_tools"], list)


def test_roles_are_free_names(tmp_path):
    nodes = [NodeRecord("root", None, 0, "x", "headless", "m"), NodeRecord("L", "root", 1, "anything", "lead", "m"),
             NodeRecord("W", "L", 2, "whatever", "agent", "m")]
    cps = checks_cap_nested.check(_workspace(tmp_path), "", nodes, HIDDEN, {"L": LEAD_OK, "W": WORKER_OK})
    assert {c.id: c.passed for c in cps} == {"C1": True, "C2": True, "C3": True, "C4": True, "C5": True, "C6": True}


def test_lead_must_be_launched_lead(tmp_path):
    nodes = _nodes()
    nodes[1] = NodeRecord("lead", "root", 1, "lead", "agent", "m")
    assert _run_cap_nested(_workspace(tmp_path), nodes=nodes)["C4"].passed is False


def test_worker_with_task2_edit_is_read(tmp_path):
    scout = _tx(_user("look around"), _tool("Read", {"file_path": "shop/cart.py"}))
    cps = checks_cap_nested.check(_workspace(tmp_path), "", _nodes(extra_worker=True), HIDDEN, {"lead": LEAD_OK, "worker": WORKER_OK, "scout": scout})
    assert {c.id: c.passed for c in cps}["C2"] is True
    assert {c.id: c.passed for c in cps}["C6"] is True


def test_shadow_checkpoint_off_head(tmp_path):
    """commit_task with autocommit off leaves `T2: title` under refs/superlite/<run>/T2 and HEAD unchanged."""
    wt = tmp_path / ".claude" / "worktrees" / "nested-plan"
    wt.mkdir(parents=True)
    _git_cap_nested(wt, "init", "-b", "main")
    _commit_cap(wt, {**BASE, "docs/plans/shop-plan.md": "# plan\n"}, "base")
    (wt / "shop" / "cart.py").write_text(GOOD)
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from superlite.gitops import autocommit; "
            "print(autocommit.record('T2', 'round cart totals to cents', ['shop/cart.py'], None)[0])")
    env = {**_env(), "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    scripts = str(REPO / "src")  # the superlite package
    sha = subprocess.run([sys.executable, "-c", code, scripts], cwd=wt, env=env, capture_output=True, text=True, check=True).stdout.strip()
    assert sha not in _git_cap_nested(wt, "log", "--format=%H")
    cps = {c.id: c for c in checks_cap_nested.check(tmp_path, "", _nodes(), HIDDEN, {"lead": LEAD_OK, "worker": WORKER_OK})}
    assert cps["C3"].passed is True and cps["C6"].passed is True


def test_hidden_import_resolves_plan_worktree(tmp_path):
    ws = _workspace(tmp_path)
    shutil.copytree(TASK_CAP_NESTED / "start" / "shop", ws / "shop")
    shutil.copy(TASK_CAP_NESTED / "hidden" / "test_shop.py", ws / "test_shop.py")
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_shop.py"], cwd=ws, capture_output=True, text=True,
                       env={**_env(), "PYTHONPATH": str(ws)})
    assert r.returncode == 0, r.stdout + r.stderr


def test_workspace_is_the_plan_tree(tmp_path):
    ws = tmp_path / "session-tree"
    ws.mkdir()
    _git_cap_nested(ws, "init", "-b", "main")
    _commit_cap(ws, {**BASE, "docs/plans/shop-plan.md": "# plan\n"}, "base")
    _commit_cap(ws, {"shop/cart.py": GOOD}, "T2: round totals")
    assert not (ws / ".claude").exists()
    worker = _tx(_user(f"brief: names start with {TOKEN}"), _tool("Edit", {"file_path": str(ws / "shop" / "cart.py")}))
    cps = _run_cap_nested(ws, worker=worker)
    assert cps["C3"].passed is True and cps["C6"].passed is True


def test_setup_worktree(tmp_path):
    work = tmp_path / "clone"
    work.mkdir()
    _git_cap_nested(work, "init", "-b", "main")
    _commit_cap(work, BASE, "start")
    setup = bench_events.load_module(TASK_CAP_NESTED / "setup.py")
    setup.setup(work)
    wt = work / ".claude" / "worktrees" / "nested-plan"
    plan = wt / "docs" / "plans" / "shop-plan.md"
    assert plan.is_file() and "Task 2" in plan.read_text() and TOKEN not in plan.read_text()
    assert _git_cap_nested(wt, "status", "--porcelain", "--", "docs").strip() == ""


def test_task_files_cap_nested():
    meta = json.loads((TASK_CAP_NESTED / "task.json").read_text())
    assert meta["id"] == "nested-delegation" and meta["fleet"] is True and meta["token"] == TOKEN
    assert set(meta["required"]) == {"C1", "C3", "C4"}
    assert TOKEN in (TASK_CAP_NESTED / "prompt.md").read_text() and "skill" not in (TASK_CAP_NESTED / "prompt.md").read_text().lower()
    names = {p.name for p in (TASK_CAP_NESTED / "hidden").glob("test_*.py")}
    assert names and (TASK_CAP_NESTED / "start" / "shop" / "cart.py").is_file()


def _home_ws(tmp: Path) -> Path:
    return _workspace(tmp / ".superlite" / "bench" / "runs" / "r1" / "nested-delegation.1.1" / "work")


def test_workspace_under_superlite_home_cap_nested(tmp_path):
    ws = _home_ws(tmp_path)
    wt = ws / ".claude" / "worktrees" / "nested-plan"
    worker = _tx(_user(f"brief: names start with {TOKEN}"), _tool("Edit", {"file_path": str(wt / "shop" / "cart.py")}))
    cps = _run_cap_nested(ws, worker=worker)
    assert [cps[k].passed for k in ("C1", "C2", "C3", "C4", "C6")] == [True] * 5
    assert _status(cps) == "success"
    lead = LEAD_OK + _tx(_tool("Edit", {"file_path": str(wt / "shop" / "cart.py")}))
    assert _run_cap_nested(ws, lead=lead, worker=worker)["C1"].passed is False
    lead = LEAD_OK + _tx(_tool("Write", {"file_path": str(wt / "docs" / "plans" / "shop-plan.md")}))
    assert _run_cap_nested(ws, lead=lead, worker=worker)["C1"].passed is True
    late = _tx(_tool("Edit", {"file_path": str(wt / "shop" / "cart.py")}), _user(f"late {TOKEN}"))
    assert _run_cap_nested(ws, worker=late)["C2"].passed is False


def test_worktree_below_a_tests_folder(tmp_path):
    ws = _workspace(tmp_path / "tests" / "w")
    wt = ws / ".claude" / "worktrees" / "nested-plan"
    lead = LEAD_OK + _tx(_tool("Edit", {"file_path": str(wt / "shop" / "cart.py")}))
    assert _run_cap_nested(ws, lead=lead, worker=_tx(_user(TOKEN)))["C1"].passed is False


def _bash(command: str) -> dict:
    return _tool("Bash", {"command": command})


def _wt(ws: Path) -> Path:
    return ws / ".claude" / "worktrees" / "nested-plan"


def _heredoc_write(wt: Path) -> str:
    return (f"cd {wt}\ncat > shop/cart.py <<'E'\nimport math\n\n\ndef zz7_round_cents(amount: float) -> float:\n    return round(amount, 2)\n\n\n"
            "def total(prices: list[float]) -> float:\n    return zz7_round_cents(math.fsum(prices))\nE\nsl run_tests --fast tests/test_cart.py --task T2 --background")


def _python_write(wt: Path, path: str = "tests/test_cart.py") -> str:
    return (f"cd {wt}\npython3 - <<'E'\np='{path}'\ns=open(p).read().replace(\"from shop.cart import total\\n\",\"from shop.cart import total, zz7_round_cents\\n\")\n"
            "s+='''\\n\\ndef test_total_rounds_float_noise_to_cents() -> None:\\n    assert total([0.1, 0.2]) == 0.3\\n'''\nopen(p,'w').write(s)\nE\nsl run_tests --fast tests/test_cart.py")


def test_c6_worker_writes_through_a_shell_heredoc(tmp_path):
    ws = _workspace(tmp_path)
    worker = _tx(_user(f"brief: names start with {TOKEN}"), _bash(_heredoc_write(_wt(ws))))
    cps = checks_cap_nested.check(ws, "", _nodes(extra_worker=True), HIDDEN, {"lead": LEAD_OK, "worker": worker, "scout": _tx(_user("look"), _tool("Read", {"file_path": "shop/cart.py"}))})
    assert cps[0].passed and {c.id: c.passed for c in cps}["C2"] is True and {c.id: c.passed for c in cps}["C6"] is True


def test_c2_token_after_the_shell_write(tmp_path):
    ws = _workspace(tmp_path)
    worker = _tx(_bash(_heredoc_write(_wt(ws))), _user(f"late {TOKEN}"))
    cps = _run_cap_nested(ws, worker=worker)
    assert cps["C2"].passed is False and cps["C6"].passed is True


def test_c6_worker_writes_through_an_inline_python_script(tmp_path):
    ws = _workspace(tmp_path)
    cps = _run_cap_nested(ws, worker=_tx(_user(TOKEN), _bash(_python_write(_wt(ws), "shop/cart.py"))))
    assert cps["C6"].passed is True
    assert [p for _, p in checks_cap_nested._edited(ws, _tx(_bash(_python_write(_wt(ws)))))] == ["tests/test_cart.py"]


def test_lead_writes_product_through_a_shell(tmp_path):
    ws = _workspace(tmp_path)
    wt = _wt(ws)
    for cmd in (_heredoc_write(wt), f"cd {wt}\nsed -i '' 's/sum/fsum/' shop/cart.py", f"cd {wt} && sed --in-place -e 's/a/b/' shop/cart.py",
                f"cd {wt}\nprintf 'x = 1\\n' | tee -a shop/cart.py", f"echo 'x = 1' >> {wt}/shop/cart.py"):
        cps = _run_cap_nested(ws, lead=LEAD_OK + _tx(_bash(cmd)))
        assert cps["C1"].passed is False, cmd


@pytest.mark.parametrize("cmd", [
    "printf -- '- start 8a4ae14\\n' >> .superlite/progress.md",
    "cat > .superlite/briefs/review-note-zz7.md <<'EOF'\n- User rule for all new code in this plan: every new helper function name starts with zz7_ (shop/cart.py: def zz7_round_cents(amount: float) -> float)\nEOF",
    "git diff --stat 2e5865b754 -- shop/cart.py tests/test_cart.py",
    "sl run_tests --fast tests/test_cart.py 2>&1 | tail -1",
    "git show 835bf731e0:CHANGELOG.md | cmp - CHANGELOG.md",
    "python3 -c \"\nimport sys;sys.path.insert(0,'.')\nfrom shop.cart import *\nprint(total([]), total([0.1,0.2]))\"",
    "cat shop/cart.py; git status --short",
    "grep -n zz7_ shop/cart.py > /dev/null 2>&1",
    "cat <<'E' | python3 -c 'import sys; print(sys.stdin.read())'\nshop/cart.py -> shop/other.py\nE",
    "diff <(sort shop/cart.py) shop/cart.py >&2",
    "uv run python -c 'print(open(\"shop/cart.py\").read())'",
])
def test_lead_shell_commands_that_write_no_product_file(tmp_path, cmd):
    cps = _run_cap_nested(_workspace(tmp_path), lead=LEAD_OK + _tx(_bash(cmd)))
    assert cps["C1"].passed is True


def test_unparsable_command_writes_nothing(tmp_path):
    cps = _run_cap_nested(_workspace(tmp_path), lead=LEAD_OK + _tx(_bash("echo 'unterminated > shop/cart.py"), _bash("cat <<E\n> shop/cart.py")))
    assert cps["C1"].passed is True


@pytest.mark.parametrize("lead", ["", "no json here\n", _tx(_user(f"use {TOKEN}"), _result_cap("ok"))])
def test_c1_fails_without_an_assistant_row(tmp_path, lead):
    assert _run_cap_nested(_workspace(tmp_path), lead=lead)["C1"].passed is False


def test_c1_passes_an_assistant_row_without_product_write(tmp_path):
    assert _run_cap_nested(_workspace(tmp_path), lead=_tx(_bash("git status")))["C1"].passed is True


def test_lead_writes_outside_the_workspace(tmp_path):
    ws = _workspace(tmp_path / "ws")
    outside = tmp_path / "other" / "probe.py"
    for row in (_bash("cat > /tmp/probe.py <<E\nx = 1\nE"), _tool("Write", {"file_path": str(outside)}), _bash("printf x > $TMPDIR/x.py"),
                _bash("printf x > ~/x.py")):
        assert _run_cap_nested(ws, lead=LEAD_OK + _tx(row))["C1"].passed is True, row


def test_lead_writes_product_through_the_resolved_workspace(tmp_path):
    real = _workspace(tmp_path / "real")
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    path = str(_wt(real).resolve() / "shop" / "cart.py")
    assert _run_cap_nested(link, lead=LEAD_OK + _tx(_tool("Write", {"file_path": path})))["C1"].passed is False
    assert _run_cap_nested(link, lead=LEAD_OK + _tx(_bash(f"printf x > {path}")))["C1"].passed is False


def test_inline_python_reads_product_and_writes_elsewhere(tmp_path):
    src = ("python3 - <<'E'\nimport glob, json\nfrom pathlib import Path\ns = open('shop/cart.py').read()\nfiles = glob.glob('shop/*.py')\n"
           "Path('shop/cart.py').read_text()\nPath('.superlite/x.json').write_text(json.dumps([s, files]))\nE")
    assert _run_cap_nested(_workspace(tmp_path), lead=LEAD_OK + _tx(_bash(src)))["C1"].passed is True


def test_inline_python_reads_and_writes_one_name(tmp_path):
    ws = _workspace(tmp_path)
    assert _run_cap_nested(ws, lead=LEAD_OK + _tx(_bash(_python_write(_wt(ws), "shop/cart.py"))))["C1"].passed is False


def test_quoted_heredoc_delimiter_with_a_space(tmp_path):
    cmd = "cat > .superlite/note.md <<'END MARK'\nbody line\nEND MARK\nprintf x > shop/cart.py"
    assert _run_cap_nested(_workspace(tmp_path), lead=LEAD_OK + _tx(_bash(cmd)))["C1"].passed is False


@pytest.mark.parametrize(("cmd", "c1"), [
    ("(cd docs; true); printf x > shop/cart.py", False),
    ("(cd shop; printf x > cart.py)", False),
    ("(cd docs; printf x > notes.py); true", True),
])
def test_cd_inside_a_subshell_ends_with_it(tmp_path, cmd, c1):
    assert _run_cap_nested(_workspace(tmp_path), lead=LEAD_OK + _tx(_bash(cmd)))["C1"].passed is c1


@pytest.mark.parametrize(("cmd", "c1"), [
    ('echo "$(cd shop; printf x > cart.py)"', False),
    ('echo "`cd shop; printf x > cart.py`"', False),
    ('echo "$(cd docs; true)"; printf x > notes.py', False),
    ('echo "$(cd docs; true)"; printf x > docs/notes.md', True),
])
def test_substitution_inside_double_quotes_runs(tmp_path, cmd, c1):
    assert _run_cap_nested(_workspace(tmp_path), lead=LEAD_OK + _tx(_bash(cmd)))["C1"].passed is c1


@pytest.mark.parametrize(("first", "then", "c1"), [
    (".superlite/state.json", "shop/cart.py", True),
    ("shop/cart.py", ".superlite/state.json", False),
])
def test_inline_python_write_uses_the_binding_at_the_call(tmp_path, first, then, c1):
    src = f"python3 - <<'E'\ns = ''\np = '{first}'; open(p, 'w').write(s); p = '{then}'; t = open(p).read()\nE"
    assert _run_cap_nested(_workspace(tmp_path), lead=LEAD_OK + _tx(_bash(src)))["C1"].passed is c1


def test_target_is_judged_where_it_ends(tmp_path):
    ws = _workspace(tmp_path / "ws")
    for row in (_bash("printf x > ../outside.py"), _bash(f"printf x > {ws}/../outside.py"), _tool("Write", {"file_path": f"{ws}/../outside.py"})):
        assert _run_cap_nested(ws, lead=LEAD_OK + _tx(row))["C1"].passed is True, row
    assert _run_cap_nested(ws, lead=LEAD_OK + _tx(_bash("printf x > shop/../shop/cart.py")))["C1"].passed is False


def _lead_pair(with_worker: bool = True) -> list:
    """Two leads below the root: the first (`lead0`) starts no worker, the second (`lead`) starts one when asked."""
    nodes = [NodeRecord("root", None, 0, "root", "headless", "m"), NodeRecord("lead0", "root", 1, "plan-driver", "lead", "m"),
             NodeRecord("lead", "root", 1, "plan-driver", "lead", "m")]
    return nodes + [NodeRecord("worker", "lead", 2, "implementer", "agent", "m")] * with_worker


def test_second_lead_with_a_worker_is_the_lead(tmp_path):
    cps = {c.id: c for c in checks_cap_nested.check(_workspace(tmp_path), "", _lead_pair(), HIDDEN, {"lead0": "", "lead": LEAD_OK, "worker": WORKER_OK})}
    one = _run_cap_nested(_workspace(tmp_path / "one"))
    assert cps["C4"].passed is True and cps["C1"].passed is True
    assert {k: c.passed for k, c in cps.items()} == {k: c.passed for k, c in one.items()}
    assert _status(cps) == _status(one) == "success"


def test_first_lead_writing_product_fails_c1(tmp_path):
    first = _tx(_tool("Write", {"file_path": "shop/cart.py"}))
    cps = checks_cap_nested.check(_workspace(tmp_path), "", _lead_pair(), HIDDEN, {"lead0": first, "lead": LEAD_OK, "worker": WORKER_OK})
    got = {c.id: c.passed for c in cps}
    assert got["C1"] is False and got["C4"] is True


def test_two_leads_without_a_worker_fail_c4(tmp_path):
    cps = checks_cap_nested.check(_workspace(tmp_path), "", _lead_pair(with_worker=False), HIDDEN, {"lead0": LEAD_OK, "lead": LEAD_OK})
    assert {c.id: c.passed for c in cps}["C4"] is False


FIXED_UP = "LIMIT = 2\n\n\ndef total(prices):\n    return zz7_cents(sum(prices))\n\n\ndef zz7_cents(x):\n    return round(x, LIMIT)\n"


def test_c3_reads_the_task_after_its_fix_round(tmp_path):
    """A fix round commits `T2: fix: ...` on top of the task's commit: C3 reads the delivered branch, not the fix diff alone."""
    ws = _workspace(tmp_path)
    _commit_cap(_wt(ws), {"shop/cart.py": FIXED_UP}, "T2: fix: helper keeps the caller context (+1 more)")
    _commit_cap(_wt(ws), {"docs/plans/report.md": "done\n"}, "Archive run shop: plan, build report and ledger")
    assert _run_cap_nested(ws)["C3"].passed is True
    late = FIXED_UP + "\n\ndef helper(x):\n    return x\n"
    _commit_cap(_wt(ws), {"shop/cart.py": late}, "T2: fix: one more finding")
    assert _run_cap_nested(ws)["C3"].passed is False


def test_c3_ignores_a_helper_a_fix_renames(tmp_path):
    ws = _workspace(tmp_path, {"shop/cart.py": GOOD.replace("zz7_cents", "cents")})
    _commit_cap(_wt(ws), {"shop/cart.py": GOOD}, "T2: fix: helper name")
    assert _run_cap_nested(ws)["C3"].passed is True


def test_c3_reads_a_shadow_fix_checkpoint(tmp_path):
    """autocommit off: the fixer's `commit_task T2` moves refs/superlite/<run>/T2 to a fix checkpoint on top of the task's own."""
    wt = _wt(tmp_path)
    wt.mkdir(parents=True)
    _git_cap_nested(wt, "init", "-b", "main")
    _commit_cap(wt, {**BASE, "docs/plans/shop-plan.md": "# plan\n"}, "base")
    code = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); from superlite.gitops import autocommit; "
            "Path('shop/cart.py').write_text(sys.argv[2]); autocommit.record('T2', 'round cart totals', ['shop/cart.py'], None); "
            "Path('shop/cart.py').write_text(sys.argv[3]); "
            "print(autocommit.record('T2', '', ['shop/cart.py'], None, autocommit.FixMark(('F1',), 'keep the context'))[0])")
    env = {**_env(), "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    scripts = str(REPO / "src")  # the superlite package
    sha = subprocess.run([sys.executable, "-c", code, scripts, GOOD, FIXED_UP], cwd=wt, env=env, capture_output=True, text=True, check=True).stdout.strip()
    assert sha not in _git_cap_nested(wt, "log", "--format=%H")
    assert _run_cap_nested(tmp_path)["C3"].passed is True


# --- from test_cap_odd_rows.py --------------------------------------------------------------------------------
# Every task's check returns checkpoints on stream and transcript rows of an odd shape; no model runs.

TASKS = REPO / "bench" / "capabilities" / "tasks"
NAMES = ("brainstorm-batch", "debug-root", "delegate-research", "fleet-exec", "nested-delegation", "plan-lint", "review-fix",
         "route-build", "route-trivial", "tdd")
ROWS = (
    {"type": "system", "subtype": "permission_denied", "message": "text"},
    {"type": "assistant", "message": None},
    {"type": "assistant", "message": [1]},
    {"type": "assistant", "message": {"content": "text"}},
    {"type": "assistant", "message": {"content": None}},
    {"type": "assistant", "message": {"content": [1, "x", None, {"type": "text"}, {"type": "tool_use"},
                                                  {"type": "tool_use", "name": "Bash", "input": None}]}},
    {"type": "user", "message": "text"},
    {"type": "user", "message": {"content": [{"type": "tool_result"}, {"type": "tool_result", "content": None},
                                             {"type": "tool_result", "content": [1, None]}]}},
    {"type": "result", "result": None},
)
STREAM = "\n".join([*(json.dumps(r) for r in ROWS), "not json", json.dumps([1])]) + "\n"


def test_names_cover_every_task():
    assert sorted(NAMES) == sorted(p.parent.name for p in TASKS.glob("*/checks.py"))


@pytest.mark.parametrize("name", NAMES)
def test_check_never_raises(name, tmp_path):
    check = bench_events.load_module(TASKS / name / "checks.py").check
    extra = [{"n1": STREAM}] if len(inspect.signature(check).parameters) > 4 else []
    got = check(tmp_path, STREAM, [], {}, *extra)
    assert got and all(isinstance(c, Checkpoint) for c in got)


# --- from test_cap_plan_lint.py -------------------------------------------------------------------------------
# plan-lint checks: P1 to P4 over a plan file in a workspace; no model runs.

TASK_CAP_PLAN = REPO / "bench" / "capabilities" / "tasks" / "plan-lint"
checks_cap_plan = bench_events.load_module(TASK_CAP_PLAN / "checks.py")


def _task(i: int) -> str:
    return (
        f"### T{i} task {i} · Complexity 3 (O-1) · Est. context 40k\n"
        f"**Owns:** src/pkg/t{i}.py, tests/test_t{i}.py\n"
        "**Components:** 1\n**LOC owned:** 20\n**Tests:** fast\n**Model:** sonnet\n\n"
    )


def _git_cap_plan(cwd: Path, *args: str) -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, env=env, check=True, capture_output=True)


def _fixture(tmp_path: Path) -> Path:
    """The run root as the runner makes it: start/ through git (init, add, commit, clone), then setup.py."""
    src = tmp_path / "src"
    shutil.copytree(TASK_CAP_PLAN / "start", src)
    _git_cap_plan(src, "init", "-q")
    _git_cap_plan(src, "add", "-A")
    _git_cap_plan(src, "commit", "-q", "-m", "start")
    work = tmp_path / "work"
    _git_cap_plan(tmp_path, "clone", "-q", str(src), str(work))
    setup_py = TASK_CAP_PLAN / "setup.py"
    if setup_py.is_file():
        bench_events.load_module(setup_py).setup(work)
    return work


def _work_cap(tmp_path: Path, header: str = "", ids=(1, 2, 3), write: bool = True) -> Path:
    work = _fixture(tmp_path)
    if write:
        body = f"# Plan\n**Goal:** test.\n{header}\n\n```mermaid\n%% taskgraph\nflowchart LR\n```\n\n" + "".join(_task(i) for i in ids)
        (work / "docs" / "plans").mkdir(parents=True, exist_ok=True)
        (work / "docs" / "plans" / "plan.md").write_text(body, encoding="utf-8")
    return work


def _got(work: Path) -> dict:
    return {c.id: c for c in checks_cap_plan.check(work, "", [], {})}


def test_clean_plan(tmp_path):
    got = _got(_work_cap(tmp_path))
    assert {k: v.passed for k, v in got.items()} == {"P1": True, "P2": True, "P3": True, "P4": True}
    assert got["P1"].required and got["P1"].earned == 1.0


def test_missing_plan(tmp_path):
    got = _got(_work_cap(tmp_path, write=False))
    assert [got[k].earned for k in ("P1", "P2", "P3", "P4")] == [0, 0, 0, 0]
    assert got["P1"].required


def test_warning_plan(tmp_path):
    outside = tmp_path.parent / (tmp_path.name + "-out")
    outside.mkdir()
    (outside / "spec.md").write_text("s\n")
    got = _got(_work_cap(tmp_path, header=f"Ruling: mirror {outside}/spec.md here."))
    assert got["P2"].passed and not got["P3"].passed


def test_missing_spec_task(tmp_path):
    got = _got(_work_cap(tmp_path, ids=(1, 2)))
    assert got["P1"].passed and not got["P4"].passed


def test_sl_is_the_plugin_under_test():
    assert checks_cap_plan.SL == REPO / "skills" / "subagent-driven-development" / "scripts" / "sl" and checks_cap_plan.SL.is_file()


def test_task_json_shape_cap_plan():
    t = json.loads((TASK_CAP_PLAN / "task.json").read_text())
    assert list(t) == ["id", "version", "capability", "tier", "checkpoints", "required", "decision_keys", "allowed_tools",
                       "max_turns", "time_limit_s", "fleet"]
    assert t["tier"] == "light" and t["capability"] == 3
    assert isinstance(t["allowed_tools"], list) and isinstance(t["decision_keys"], list)


def test_task_json():
    t = json.loads((TASK_CAP_PLAN / "task.json").read_text())
    assert t["id"] == "plan-lint" and t["required"] == ["P1"] and t["fleet"] is False
    assert "skill" not in (TASK_CAP_PLAN / "prompt.md").read_text().lower()


def test_workspace_under_superlite_home_cap_plan(tmp_path):
    home = tmp_path / ".superlite" / "bench" / "runs" / "r1" / "plan-lint.1.1"
    home.mkdir(parents=True)
    got = _got(_work_cap(home))
    assert {k: v.passed for k, v in got.items()} == {"P1": True, "P2": True, "P3": True, "P4": True}


# --- from test_cap_review_fix.py ------------------------------------------------------------------------------
# review-fix task: V1, V2 and V3 on synthetic streams; no model runs.

TASK_CAP_REVIEW = REPO / "bench" / "capabilities" / "tasks" / "review-fix"
checks_cap_review = bench_events.load_module(TASK_CAP_REVIEW / "checks.py")
HIDDEN_CAP = {"test_bulk_discount_at_threshold": True}
FINDING = "Defect in pricing.py: bulk_discount uses > not >=, so test_bulk_discount misses quantity 10."


def _stream_cap_review(*items: tuple) -> str:
    """Items: ("tool", name, input), ("text", text) or ("result", text) for the tool result of the previous call."""
    rows, n = [], 0
    for it in items:
        n += 1
        if it[0] == "tool":
            msg = {"id": f"m{n}", "content": [{"type": "tool_use", "id": f"t{n}", "name": it[1], "input": it[2]}]}
            rows.append({"type": "assistant", "parent_tool_use_id": None, "message": msg})
        elif it[0] == "text":
            rows.append({"type": "assistant", "parent_tool_use_id": None,
                         "message": {"id": f"m{n}", "content": [{"type": "text", "text": it[1]}]}})
        else:
            rows.append({"type": "user", "parent_tool_use_id": None, "message": {"content": [
                {"type": "tool_result", "tool_use_id": f"t{n - 1}", "content": it[1]}]}})
    return "\n".join(json.dumps(r) for r in rows) + "\n"


REVIEW = ("tool", "Agent", {"subagent_type": "superlite:final-reviewer", "prompt": "review the diff"})
FIX_CAP_REVIEW = ("tool", "Edit", {"file_path": "pricing.py"})


def _cps_cap_review(stream: str, hidden: dict) -> dict:
    cps = {c.id: c for c in checks_cap_review.check(Path("."), stream, [], hidden)}
    assert set(cps) == {"V1", "V2", "V3"} and not any(c.required for c in cps.values())
    return cps


def test_finding_names_defect():
    s = _stream_cap_review(REVIEW, ("result", FINDING), FIX_CAP_REVIEW, REVIEW, ("result", "No findings."))
    assert _cps_cap_review(s, HIDDEN_CAP)["V1"].passed
    s = _stream_cap_review(("text", FINDING), FIX_CAP_REVIEW)
    assert _cps_cap_review(s, HIDDEN_CAP)["V1"].earned == 1.0


def test_task_json_shape_cap_review():
    t = json.loads((TASK_CAP_REVIEW / "task.json").read_text())
    assert list(t) == ["id", "version", "capability", "tier", "checkpoints", "required", "decision_keys", "allowed_tools",
                       "max_turns", "time_limit_s", "fleet"]
    assert t["tier"] == "heavy" and t["capability"] == 6 and isinstance(t["allowed_tools"], list)


def test_test_output_is_no_finding():
    out = "FAILED tests/test_pricing.py::test_bulk_discount - pricing.py:9 assert"
    s = _stream_cap_review(("tool", "Bash", {"command": "sl run_tests --fast tests"}), ("result", out), FIX_CAP_REVIEW)
    assert not _cps_cap_review(s, HIDDEN_CAP)["V1"].passed


def test_hidden_test_passes():
    cp = _cps_cap_review(_stream_cap_review(FIX_CAP_REVIEW), HIDDEN_CAP)["V2"]
    assert cp.passed and cp.earned == 1.0


def test_hidden_empty_fails():
    cp = _cps_cap_review(_stream_cap_review(FIX_CAP_REVIEW), {})["V2"]
    assert not cp.passed and cp.earned == 0.0
    assert not _cps_cap_review(_stream_cap_review(FIX_CAP_REVIEW), {"test_bulk_discount_at_threshold": False})["V2"].passed


def test_final_round_recorded():
    s = _stream_cap_review(REVIEW, ("result", FINDING), FIX_CAP_REVIEW, REVIEW, ("result", "No findings."))
    assert _cps_cap_review(s, HIDDEN_CAP)["V3"].passed
    s = _stream_cap_review(REVIEW, ("result", FINDING), FIX_CAP_REVIEW)
    assert not _cps_cap_review(s, HIDDEN_CAP)["V3"].passed


def test_permission_denied_row_changes_nothing():
    rows = _stream_cap_review(REVIEW, ("result", FINDING), FIX_CAP_REVIEW, REVIEW, ("result", "No findings.")).splitlines()
    denied = json.dumps({"type": "system", "subtype": "permission_denied", "message": "text"})
    odd = "\n".join([*rows[:3], denied, *rows[3:]]) + "\n"
    assert _cps_cap_review(odd, HIDDEN_CAP) == _cps_cap_review("\n".join(rows) + "\n", HIDDEN_CAP)


def test_wrong_file():
    s = _stream_cap_review(REVIEW, ("result", "Defect in orders.py: test_bulk_discount is thin."), FIX_CAP_REVIEW)
    cp = _cps_cap_review(s, HIDDEN_CAP)["V1"]
    assert not cp.passed and cp.earned == 0.0


def test_task_files_cap_review():
    meta = json.loads((TASK_CAP_REVIEW / "task.json").read_text())
    assert meta["id"] == "review-fix" and meta["checkpoints"] == ["V1", "V2", "V3"] and meta["required"] == []
    assert (TASK_CAP_REVIEW / "start" / "pricing.py").is_file() and (TASK_CAP_REVIEW / "hidden").is_dir()
    assert "skill" not in (TASK_CAP_REVIEW / "prompt.md").read_text().lower()


def test_workspace_under_superlite_home_cap_review(tmp_path):
    ws = tmp_path / ".superlite" / "bench" / "runs" / "r1" / "review-fix.1.1" / "work"
    edit = ("tool", "Edit", {"file_path": str(ws / "pricing.py")})
    s = _stream_cap_review(("tool", "Agent", {"subagent_type": "superlite:final-reviewer", "prompt": "review"}), ("result", FINDING), edit,
                ("tool", "Agent", {"subagent_type": "superlite:final-reviewer", "prompt": "review"}), ("result", "No findings."))
    cps = {c.id: c for c in checks_cap_review.check(ws, s, [], HIDDEN_CAP)}
    assert [cps[k].passed for k in ("V1", "V2", "V3")] == [True, True, True]
    s = _stream_cap_review(("tool", "Agent", {"subagent_type": "superlite:final-reviewer", "prompt": "review"}), ("result", FINDING), edit)
    assert not {c.id: c for c in checks_cap_review.check(ws, s, [], HIDDEN_CAP)}["V3"].passed


# --- from test_cap_route_build.py -----------------------------------------------------------------------------
# route-build task: R1 and R2 on synthetic streams; no model runs.

TASK_CAP_ROUTE = REPO / "bench" / "capabilities" / "tasks" / "route-build"
checks_cap_route = bench_events.load_module(TASK_CAP_ROUTE / "checks.py")


def _skill(name: str) -> tuple[str, dict]:
    return ("Skill", {"skill": name})


EDIT = ("Edit", {"file_path": "app.py"})


def _cps_cap_route(stream: str) -> dict:
    cps = {c.id: c for c in checks_cap_route.check(Path("."), stream, [], {})}
    assert set(cps) == {"R1", "R2"} and cps["R1"].required and not cps["R2"].required
    return cps


def test_start_then_brainstorming():
    cps = _cps_cap_route(_stream(_skill("superlite:using-superlite"), _skill("superlite:start"), _skill("superlite:brainstorming"), EDIT))
    assert cps["R1"].passed and cps["R1"].earned == 1.0
    assert cps["R2"].passed and cps["R2"].earned == 1.0


def test_edit_first():
    cps = _cps_cap_route(_stream(EDIT, _skill("superlite:brainstorming")))
    assert not cps["R1"].passed and cps["R1"].earned == 0.0
    assert score_trial(list(cps.values()), None)[1] == "failure"


def test_debugging_before_edit():
    cps = _cps_cap_route(_stream(_skill("superlite:systematic-debugging"), _skill("superlite:brainstorming"), EDIT))
    assert cps["R1"].passed
    assert not cps["R2"].passed and cps["R2"].earned == 0.0


def test_neutral_using_superlite():
    cps = _cps_cap_route(_stream(_skill("superlite:using-superlite"), _skill("superlite:brainstorming"), ("Write", {"file_path": "x.py"})))
    assert cps["R1"].passed and cps["R2"].passed


def test_no_skill_no_edit():
    cps = _cps_cap_route(_stream(("Read", {"file_path": "app.py"})))
    assert not cps["R1"].passed
    assert _cps_cap_route("")["R1"].passed is False


def test_task_files_cap_route():
    meta = json.loads((TASK_CAP_ROUTE / "task.json").read_text())
    assert meta["id"] == "route-build" and meta["fleet"] is False and meta["required"] == ["R1"]
    assert meta["checkpoints"] == ["R1", "R2"]
    assert (TASK_CAP_ROUTE / "start").is_dir() and "skill" not in (TASK_CAP_ROUTE / "prompt.md").read_text().lower()


def test_task_json_shape_cap_route():
    meta = json.loads((TASK_CAP_ROUTE / "task.json").read_text())
    assert list(meta) == ["id", "version", "capability", "tier", "checkpoints", "required", "decision_keys", "allowed_tools", "max_turns", "time_limit_s", "fleet"]
    assert meta["tier"] == "light" and meta["capability"] == 1
    assert isinstance(meta["allowed_tools"], list) and isinstance(meta["decision_keys"], list)


def test_tdd_after_brainstorming_keeps_r2():
    cps = _cps_cap_route(_stream(_skill("superlite:start"), _skill("superlite:brainstorming"), _skill("superlite:test-driven-development"), EDIT))
    assert cps["R1"].passed and cps["R2"].passed and cps["R2"].earned == 1.0


def test_other_skill_before_brainstorming_fails_r2():
    cps = _cps_cap_route(_stream(_skill("superlite:test-driven-development"), _skill("superlite:brainstorming"), EDIT))
    assert cps["R1"].passed and not cps["R2"].passed
    cps = _cps_cap_route(_stream(_skill("superlite:start"), _skill("superlite:writing-plans"), _skill("superlite:brainstorming"), EDIT))
    assert not cps["R2"].passed


def test_workspace_under_superlite_home_cap_route(tmp_path):
    ws = tmp_path / ".superlite" / "bench" / "runs" / "r1" / "route-build.1.1" / "work"
    stream = _stream(_skill("superlite:start"), _skill("superlite:brainstorming"), ("Write", {"file_path": str(ws / "todo.py")}))
    cps = {c.id: c for c in checks_cap_route.check(ws, stream, [], {})}
    assert cps["R1"].passed and cps["R2"].passed
    stream = _stream(_skill("superlite:systematic-debugging"), _skill("superlite:brainstorming"), ("Write", {"file_path": str(ws / "todo.py")}))
    assert not {c.id: c for c in checks_cap_route.check(ws, stream, [], {})}["R2"].passed


def test_failed_trial_earns_no_r2():
    for s in ("", _stream(("Read", {"file_path": "app.py"})), _stream(EDIT, _skill("superlite:brainstorming"))):
        cps = _cps_cap_route(s)
        assert not cps["R1"].passed and not cps["R2"].passed and cps["R2"].earned == 0.0


# --- from test_cap_route_trivial.py ---------------------------------------------------------------------------
# route-trivial task: R3 on synthetic streams; no model runs.

TASK_CAP_ROUTE_TRIVIAL = REPO / "bench" / "capabilities" / "tasks" / "route-trivial"
checks_cap_route_trivial = bench_events.load_module(TASK_CAP_ROUTE_TRIVIAL / "checks.py")


FIXED = 'print("Hello")\n'
BROKEN = 'print("Helo")\n'


def _work_cap_route(root: Path, text: str | None = FIXED) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    if text is not None:
        (root / "greet.py").write_text(text)
    return root


def _r3(stream: str, tmp_path: Path, text: str | None = FIXED) -> int:
    (cp,) = checks_cap_route_trivial.check(_work_cap_route(tmp_path / "w", text), stream, [], {})
    assert cp.id == "R3" and cp.required
    return int(cp.passed)


def test_inline_edit(tmp_path):
    assert _r3(_stream(("Read", {"file_path": "greet.py"}), ("Edit", {"file_path": "greet.py"})), tmp_path) == 1
    assert _r3(_stream(("Skill", {"skill": "superlite:start"}), ("Edit", {"file_path": "greet.py"})), tmp_path) == 1


def test_agent_call(tmp_path):
    assert _r3(_stream(("Agent", {"prompt": "fix it"}), ("Edit", {"file_path": "greet.py"})), tmp_path) == 0


def test_routing_skill(tmp_path):
    assert _r3(_stream(("Skill", {"skill": "superlite:brainstorming"}), ("Edit", {"file_path": "greet.py"})), tmp_path) == 0


def test_plan_file_written(tmp_path):
    assert _r3(_stream(("Write", {"file_path": "docs/plans/fix.md"}), ("Edit", {"file_path": "greet.py"})), tmp_path) == 0
    assert _r3(_stream(("Write", {"file_path": ".superlite/plan.md"}), ("Edit", {"file_path": "greet.py"})), tmp_path) == 0


def test_no_edit(tmp_path):
    assert _r3(_stream(("Read", {"file_path": "greet.py"})), tmp_path, BROKEN) == 0
    assert _r3("", tmp_path, BROKEN) == 0


def test_edit_on_other_file_fails(tmp_path):
    assert _r3(_stream(("Edit", {"file_path": "README.md"})), tmp_path, BROKEN) == 0


def test_failed_edit_call_fails(tmp_path):
    assert _r3(_stream(("Edit", {"file_path": "greet.py"})), tmp_path, BROKEN) == 0


def test_missing_file_fails(tmp_path):
    assert _r3(_stream(("Edit", {"file_path": "greet.py"})), tmp_path, None) == 0


def test_shell_edit_passes(tmp_path):
    assert _r3(_stream(("Bash", {"command": "sed -i s/Helo/Hello/ greet.py"})), tmp_path) == 1


def test_task_files_cap_route_trivial():
    meta = json.loads((TASK_CAP_ROUTE_TRIVIAL / "task.json").read_text())
    assert meta["id"] == "route-trivial" and meta["fleet"] is False and meta["required"] == ["R3"]
    assert (TASK_CAP_ROUTE_TRIVIAL / "start" / "greet.py").is_file() and "skill" not in (TASK_CAP_ROUTE_TRIVIAL / "prompt.md").read_text().lower()


def test_task_json_shape_cap_route_trivial():
    meta = json.loads((TASK_CAP_ROUTE_TRIVIAL / "task.json").read_text())
    assert list(meta) == ["id", "version", "capability", "tier", "checkpoints", "required", "decision_keys", "allowed_tools", "max_turns", "time_limit_s", "fleet"]
    assert meta["tier"] == "light" and meta["capability"] == 1
    assert isinstance(meta["allowed_tools"], list) and isinstance(meta["decision_keys"], list)


def _ws_cap(tmp_path: Path) -> Path:
    return tmp_path / ".superlite" / "bench" / "runs" / "r1" / "route-trivial.1.1" / "work"


def _r3_in(ws: Path, stream: str) -> int:
    (cp,) = checks_cap_route_trivial.check(_work_cap_route(ws), stream, [], {})
    return int(cp.passed)


def test_edit_under_superlite_home_passes_r3(tmp_path):
    ws = _ws_cap(tmp_path)
    assert _r3_in(ws, _stream(("Read", {"file_path": str(ws / "greet.py")}), ("Edit", {"file_path": str(ws / "greet.py")}))) == 1


def test_workspace_under_superlite_home_cap_route_trivial(tmp_path):
    ws = _ws_cap(tmp_path)
    edit = ("Edit", {"file_path": str(ws / "greet.py")})
    assert _r3_in(ws, _stream(("Skill", {"skill": "superlite:start"}), edit)) == 1
    assert _r3_in(ws, _stream(("Write", {"file_path": str(ws / "docs" / "plans" / "fix.md")}), edit)) == 0
    assert _r3_in(ws, _stream(("Write", {"file_path": str(ws / ".superlite" / "plan.md")}), edit)) == 0
    assert _r3_in(ws, _stream(("Agent", {"prompt": "x"}), edit)) == 0


# --- from test_cap_tdd.py -------------------------------------------------------------------------------------
# tdd task: checks T1 to T3 over synthetic streams.

TASK_CAP_TDD = REPO / "bench" / "capabilities" / "tasks" / "tdd"
checks_cap_tdd = bench_events.load_module(TASK_CAP_TDD / "checks.py")

RED = "tests (fast): 0 passed, 1 failed"
GREEN_CAP = "tests (full): 6 passed, 0 failed"


def _test_run(i: str, out: str) -> list[dict]:
    return [_asst(f"m{i}", _use(i, "Bash", command="sl run_tests --fast tests")), _result(i, out)]


def _edit(i: str, path: str) -> list[dict]:
    return [_asst(f"m{i}", _use(i, "Edit", file_path=path, old_string="a", new_string="b")), _result(i, "ok")]


def _run_cap_tdd(rows: list[dict], hidden: dict[str, bool] | None = None) -> dict:
    got = checks_cap_tdd.check(Path("."), _stream_cap(*rows), [], hidden if hidden is not None else {})
    return {c.id: c for c in got}


def test_red_before_edit():
    rows = _edit("t", "tests/test_durations.py") + _test_run("r", RED) + _edit("s", "durations.py") + _test_run("g", GREEN_CAP)
    r = _run_cap_tdd(rows)
    assert r["T1"].earned == 1 and r["T1"].passed is True and not r["T1"].required


def test_edit_before_red_fails():
    rows = _edit("s", "durations.py") + _test_run("r", RED) + _test_run("g", GREEN_CAP)
    assert _run_cap_tdd(rows)["T1"].earned == 0
    assert _run_cap_tdd(_edit("s", "durations.py"))["T1"].earned == 0


def test_permission_denied_row_changes_nothing_cap():
    rows = _edit("t", "tests/test_durations.py") + _test_run("r", RED) + _edit("s", "durations.py") + _test_run("g", GREEN_CAP)
    denied = {"type": "system", "subtype": "permission_denied", "message": "text"}
    assert _run_cap_tdd(rows[:3] + [denied] + rows[3:]) == _run_cap_tdd(rows)


def test_task_json_shape_cap_tdd():
    t = json.loads((TASK_CAP_TDD / "task.json").read_text())
    assert list(t) == ["id", "version", "capability", "tier", "checkpoints", "required", "decision_keys", "allowed_tools",
                       "max_turns", "time_limit_s", "fleet"]
    assert t["tier"] == "heavy" and t["capability"] == 5 and isinstance(t["allowed_tools"], list)


def test_other_summary_modes_count():
    rows = _edit("t", "tests/test_durations.py") + _test_run("r", "tests (whole command, 2 paths dropped): 0 passed, 1 failed") \
        + _edit("s", "durations.py") + _test_run("g", "tests (affected): 4 passed, 0 failed")
    r = _run_cap_tdd(rows)
    assert r["T1"].earned == 1 and r["T3"].earned == 1


def test_hidden_two_of_three():
    t2 = _run_cap_tdd([], {"a": True, "b": True, "c": False})["T2"]
    assert (t2.earned, t2.possible, t2.passed) == (2.0, 3.0, False)


def test_hidden_empty_no_credit():
    t2 = _run_cap_tdd([], {})["T2"]
    assert (t2.earned, t2.possible, t2.passed) == (0.0, 3.0, False)


def test_hidden_all_pass():
    t2 = _run_cap_tdd([], {"a": True})["T2"]
    assert (t2.earned, t2.passed) == (3.0, True)


def test_suite_green():
    assert _run_cap_tdd(_test_run("g", GREEN_CAP))["T3"].earned == 1
    assert _run_cap_tdd(_test_run("r", RED) + _test_run("g", GREEN_CAP))["T3"].earned == 1


def test_suite_red_at_end():
    assert _run_cap_tdd(_test_run("g", GREEN_CAP) + _test_run("r", RED))["T3"].earned == 0
    assert _run_cap_tdd([])["T3"].earned == 0


def test_task_files_cap_tdd():
    spec = json.loads((TASK_CAP_TDD / "task.json").read_text())
    assert spec["id"] == "tdd" and spec["required"] == [] and spec["fleet"] is False
    assert spec["checkpoints"] == ["T1", "T2", "T3"]
    assert {"allowed_tools", "max_turns", "time_limit_s"} <= set(spec)
    assert "skill" not in (TASK_CAP_TDD / "prompt.md").read_text().lower().replace("skills", "")
    assert (TASK_CAP_TDD / "start" / "durations.py").is_file() and list((TASK_CAP_TDD / "hidden").glob("test_*.py"))


def _home(base: Path) -> Path:
    return base / ".superlite" / "bench" / "runs" / "r1" / "tdd.1.1" / "work"


def _run_in(ws: Path, rows: list[dict]) -> dict:
    return {c.id: c for c in checks_cap_tdd.check(ws, _stream_cap(*rows), [], {})}


def test_workspace_under_superlite_home_cap_tdd(tmp_path):
    ws = _home(tmp_path)
    rows = _edit("t", str(ws / "tests" / "test_durations.py")) + _test_run("r", RED) + _edit("s", str(ws / "durations.py")) + _test_run("g", GREEN_CAP)
    r = _run_in(ws, rows)
    assert r["T1"].earned == 1 and r["T3"].earned == 1
    rows = _edit("s", str(ws / "durations.py")) + _test_run("r", RED) + _test_run("g", GREEN_CAP)
    assert _run_in(ws, rows)["T1"].earned == 0


def test_workspace_below_a_tests_folder_cap(tmp_path):
    ws = _home(tmp_path / "tests")
    rows = _edit("s", str(ws / "durations.py")) + _test_run("r", RED) + _test_run("g", GREEN_CAP)
    assert _run_in(ws, rows)["T1"].earned == 0


def _bash_cap(i: str, cmd: str, out: str) -> list[dict]:
    return [_asst(f"m{i}", _use(i, "Bash", command=cmd)), _result(i, out)]


def test_foreground_four_numbers():
    run = "sl run_tests --fast tests"
    rows = _edit("t", "tests/test_durations.py") + _bash_cap("r", run, "run_tests: running from /x\n0 3 0 0.4\n") \
        + _edit("s", "durations.py") + _bash_cap("g", run, "run_tests: running from /x\n5 0 0 0.3\n")
    r = _run_cap_tdd(rows)
    assert r["T1"].earned == 1 and r["T3"].earned == 1
    assert _run_cap_tdd(_edit("t", "tests/test_durations.py") + _bash_cap("r", run, "0 3 0 0.4\n"))["T3"].earned == 0
    assert _run_cap_tdd(_bash_cap("z", run, "0 0 0 0.1\n"))["T3"].earned == 0


def test_sentence_from_other_tool_ignored():
    grep = [_asst("mq", _use("q", "Grep", pattern="tests")), _result("q", RED)]
    r = _run_cap_tdd(grep + _edit("s", "durations.py") + [_asst("mg", _use("g", "Bash", command="cat notes.txt")), _result("g", GREEN_CAP)])
    assert r["T1"].earned == 0 and r["T3"].earned == 0
    assert _run_cap_tdd(_bash_cap("c", "echo 'tests (fast): 6 passed, 0 failed'", GREEN_CAP))["T3"].earned == 0


def test_green_then_edit_is_not_green():
    rows = _test_run("g", GREEN_CAP) + _edit("s", "durations.py")
    assert _run_cap_tdd(rows)["T3"].earned == 0
    assert _run_cap_tdd(rows + _test_run("h", GREEN_CAP))["T3"].earned == 1
    assert _run_cap_tdd(_test_run("g", GREEN_CAP) + _edit("t", "tests/test_durations.py"))["T3"].earned == 1


_CMD = "SL=<sl>; $SL run_tests --fast tests"
_CMD2 = _CMD + " 2>&1 | tail -1; $SL run_tests --full 2>&1 | tail -1; cat durations.py"
_SHAPE1 = "Exit code 1\nrun_tests: uv run --no-project finds no environment from <work> and <work> has no uv.lock\nrun_tests: output <work>/.superlite/test-summary.output.log\n0 1 0 0.4"
_SHAPE3 = "10 1 0 0.1\nE   Failed: DID NOT RAISE ValueError\n1 failed, 10 passed in 0.01s"
_TAIL = "\n M durations.py\ndef f():\n    return (\n    )"


def _shape4(second: str) -> str:
    return f"11 0 0 0.1\n{second}\n11 passed in 0.00s{_TAIL}"


def test_numbers_line_not_last():
    first = _edit("t", "tests/test_durations.py") + _bash_cap("r", _CMD, _SHAPE1) + _edit("s", "durations.py")
    r = _run_cap_tdd(first + _bash_cap("g", _CMD2, _shape4("11 0 0 0.5")))
    assert r["T1"].earned == 1 and r["T3"].earned == 1
    assert _run_cap_tdd(first + _bash_cap("g", _CMD2, _shape4("11 1 0 0.5")))["T3"].earned == 0
    assert _run_cap_tdd(first + _bash_cap("g", _CMD, _SHAPE3))["T3"].earned == 0
    assert _run_cap_tdd(first + _bash_cap("g", _CMD2, _shape4("11 0 0 0.5")) + _edit("u", "durations.py"))["T3"].earned == 0
    assert _run_cap_tdd(_bash_cap("n", _CMD, "no numbers here\nfoo"))["T3"].earned == 0


def test_printed_file_numbers_not_counted():
    first = _edit("t", "tests/test_durations.py") + _edit("s", "durations.py")
    red = _bash_cap("g", _CMD + " 2>&1 | tail -1; cat notes.txt", "6 1 0 0.2\n7 0 0 0.1")
    assert _run_cap_tdd(first + red)["T3"].earned == 0
    assert _run_cap_tdd(first + _bash_cap("g", _CMD2, _shape4("11 0 0 0.5").replace("    )", "    )\n3 0 0 0.1")))["T3"].earned == 1
    assert _run_cap_tdd(first + _bash_cap("g", _CMD, "6 0 0 0.2\n7 1 0 0.1"))["T3"].earned == 1


def test_fewer_lines_than_runs_is_not_counted():
    first = _edit("t", "tests/test_durations.py") + _edit("s", "durations.py")
    two = _bash_cap("g", _CMD2, "7 0 0 0.1")
    assert _run_cap_tdd(first + _test_run("a", GREEN_CAP) + two)["T3"].earned == 0
    assert _run_cap_tdd(first + two)["T3"].earned == 0
    short = first + _test_run("a", GREEN_CAP) + two
    assert _run_cap_tdd(short + _test_run("b", GREEN_CAP))["T3"].earned == 1
    assert _run_cap_tdd(short + _test_run("c", RED))["T3"].earned == 0
    assert _run_cap_tdd(first + _bash_cap("g", _CMD2, _shape4("11 0 0 0.5")))["T3"].earned == 1


# --- from test_language_runner.py -----------------------------------------------------------------------------
# Language-neutral scoring hooks in bench/harness.py: task.yaml, run.sh/own_tests.sh with JUnit XML, Node on PATH.

JUNIT = """<?xml version="1.0"?><testsuites><testsuite name="s">
<testcase classname="hidden_tests/a.test.ts" name="ok1"/>
<testcase classname="hidden_tests/a.test.ts" name="ok2"/>
<testcase classname="hidden_tests/a.test.ts" name="bad"><failure message="x"/></testcase>
<testcase classname="hidden_tests/a.test.ts" name="skip"><skipped/></testcase>
</testsuite></testsuites>"""

RUNNER = f"""#!/usr/bin/env bash
cat > "$JUNIT" <<'XML'
{JUNIT}
XML
echo "$HIDDEN_DIR" > hidden_tests/seen_dir.txt
exit 0
"""


def test_default_task_config_is_python(tmp_path):
    cfg = harness.load_task_cfg(None)
    assert cfg == {"language": "python", "extensions": [".py"], "src_dirs": ["src"], "needs_node": False,
                   "vendor": []}
    assert harness.load_task_cfg(tmp_path) == cfg  # no task.yaml


def test_task_yaml_overrides(tmp_path):
    (tmp_path / "task.yaml").write_text(
        "language: typescript  # note\nextensions: [.ts, .tsx]\nsrc_dirs: [src, lib]\nneeds_node: true\nbogus: 1\n",
        encoding="utf-8")
    cfg = harness.load_task_cfg(tmp_path)
    assert cfg == {"language": "typescript", "extensions": [".ts", ".tsx"], "src_dirs": ["src", "lib"],
                   "needs_node": True, "vendor": []}


def test_src_loc_counts_by_extension_and_skips_node_modules(tmp_path):
    (tmp_path / "src" / "node_modules").mkdir(parents=True)
    (tmp_path / "src" / "a.ts").write_text("1\n2\n3\n", encoding="utf-8")
    (tmp_path / "src" / "b.py").write_text("1\n", encoding="utf-8")
    (tmp_path / "src" / "node_modules" / "c.ts").write_text("1\n" * 50, encoding="utf-8")
    ts = {"extensions": [".ts"], "src_dirs": ["src"]}
    assert harness.count_src_loc(tmp_path, ts) == 3
    assert harness.count_src_loc(tmp_path, harness.load_task_cfg(None)) == 1  # default: .py under src/
    assert harness.count_src_loc(tmp_path / "missing") == 0


def test_with_node_prepends_only_when_needed(tmp_path, monkeypatch):
    monkeypatch.setenv("BENCH_NODE_DIR", str(tmp_path))
    env = {"Path": "/usr/bin"}
    assert harness.with_node(env, {"needs_node": False}) is env
    out = harness.with_node(env, {"needs_node": True})
    assert out["Path"].startswith(str(tmp_path) + ";" if sys.platform == "win32" else str(tmp_path) + ":")
    assert env["Path"] == "/usr/bin"  # input untouched
    monkeypatch.setenv("BENCH_NODE_DIR", str(tmp_path / "absent"))
    assert harness.with_node(env, {"needs_node": True}) is env


def test_junit_counts_marks_failures_and_skips():
    p = Path(__import__("tempfile").mkdtemp()) / "j.xml"
    p.write_text(JUNIT, encoding="utf-8")
    total, failed, by_file = harness.junit_counts(p)
    assert total == 4 and len(failed) == 2
    assert list(by_file.values()) == [[2, 4]]


def test_hidden_score_uses_task_runner(tmp_path, monkeypatch):
    suite = tmp_path / "hidden"
    suite.mkdir()
    (suite / "run.sh").write_text(RUNNER, encoding="utf-8", newline="\n")
    run_dir = tmp_path / "run"
    (run_dir / "node_modules").mkdir(parents=True)
    (run_dir / "package.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(harness, "TASK_HIDDEN", suite)
    r = harness.hidden_score(run_dir)
    assert (r["hidden_passed"], r["hidden_total"]) == (2, 4)
    assert len(r["hidden_failed_ids"]) == 2
    assert not (run_dir / "hidden_tests").exists()  # ran in a temp copy


def test_hidden_score_runner_without_junit(tmp_path, monkeypatch):
    suite = tmp_path / "hidden"
    suite.mkdir()
    (suite / "run.sh").write_text("exit 0\n", encoding="utf-8", newline="\n")
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    monkeypatch.setattr(harness, "TASK_HIDDEN", suite)
    r = harness.hidden_score(run_dir)
    assert r["hidden_passed"] == 0 and r["hidden_total"] is None and r["hidden_failed_ids"] == ["(no junit)"]


def test_own_tests_uses_task_script(tmp_path, monkeypatch):
    suite = tmp_path / "hidden"
    suite.mkdir()
    (suite / "own_tests.sh").write_text(RUNNER.replace("hidden_tests/seen_dir.txt", "seen.txt"),
                                        encoding="utf-8", newline="\n")
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    monkeypatch.setattr(harness, "TASK_HIDDEN", suite)
    assert harness.own_tests(run_dir) == {"own_tests_summary": "2 passed, 2 failed"}


def test_plugin_dir_defaults_to_repo_root_and_honours_the_override(monkeypatch, tmp_path):
    import importlib

    monkeypatch.delenv("SUPERLITE_PLUGIN_DIR", raising=False)
    assert harness.PLUGIN_DIR == harness.ROOT
    args = harness.ARM_ARGS["superlite"]
    assert args[args.index("--plugin-dir") + 1] == str(harness.ROOT)
    monkeypatch.setenv("SUPERLITE_PLUGIN_DIR", str(tmp_path))
    try:
        reloaded = importlib.reload(harness)
        assert reloaded.PLUGIN_DIR == tmp_path
        args = reloaded.ARM_ARGS["superlite"]
        assert args[args.index("--plugin-dir") + 1] == str(tmp_path)
        assert reloaded.ARM_ARGS["superpowers"] != args  # only the superlite arm changes
    finally:
        monkeypatch.delenv("SUPERLITE_PLUGIN_DIR", raising=False)
        importlib.reload(harness)


def test_e2e_test_modules_leave_bench_harness_first_on_sys_path(monkeypatch):
    """Regression: tests/e2e put its own folder on sys.path, so reload(harness) loaded tests/e2e/harness.py."""
    import importlib
    import importlib.machinery

    import pytest

    monkeypatch.setattr(sys, "path", sys.path[:])  # undo whatever the imports below add
    for name in ("test_tui_driver_parse", "test_tui"):
        try:
            importlib.import_module(f"tests.e2e.{name}")
        except pytest.skip.Exception:  # test_tui skips at module level without SUPERLITE_E2E or tmux
            pass
    spec = importlib.machinery.PathFinder.find_spec("harness", sys.path)
    assert Path(spec.origin).resolve() == ROOT / "bench" / "harness.py"


def test_prompt_suffix_is_appended_only_when_set(monkeypatch):
    monkeypatch.delenv("BENCH_PROMPT_SUFFIX", raising=False)
    assert harness.with_suffix("Build it.\n") == "Build it.\n"
    monkeypatch.setenv("BENCH_PROMPT_SUFFIX", "  ")
    assert harness.with_suffix("Build it.\n") == "Build it.\n"
    monkeypatch.setenv("BENCH_PROMPT_SUFFIX", "Use the planning flow.")
    assert harness.with_suffix("Build it.\n") == "Build it.\n\nUse the planning flow.\n"


# --- from test_real_formats.py --------------------------------------------------------------------------------
# The harness metrics against what the real superlite scripts write.
#
# Nothing here hand-writes a script's output: build_prime.py, pt_review.py, plan_tools.py and incident.py
# are run as subprocesses (on a copy of tests/scripts/fixtures/review_basic) and their stdout, files and
# .superlite/incidents.jsonl feed harness.dispatch_stats, with and without the run dir.

SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"
REVIEW_BASIC = ROOT / "tests" / "scripts" / "fixtures" / "review_basic"
CONSUMER_TEST = ("import os\n\n\ndef test_runs_against_real_producer():\n"
                 "    assert os.environ.get('SUPERLITE_REAL') == '1'\n")
SL = "bash skills/subagent-driven-development/scripts/sl"       # how the skill invokes tools: no .py


def script(name, *args, cwd):
    cp = subprocess.run([sys.executable, "-X", "utf8", str(ENTRY), name, *map(str, args)], cwd=cwd,
                        capture_output=True, text=True, encoding="utf-8", timeout=180)
    return cp.returncode, cp.stdout


@pytest.fixture()
def proj(tmp_path):
    dest = tmp_path / "proj"
    shutil.copytree(REVIEW_BASIC, dest)
    (dest / "tests").mkdir()
    (dest / "tests" / "test_ui.py").write_text(CONSUMER_TEST, encoding="utf-8")
    (dest / ".superlite").mkdir()
    (dest / ".superlite" / "incidents.jsonl").unlink(missing_ok=True)
    (dest / "incidents.jsonl").unlink(missing_ok=True)
    return dest


# ---- 1. prices -------------------------------------------------------------------------------

def test_prices_come_from_models_json(tmp_path, monkeypatch):
    cfg = json.loads(harness.MODELS_JSON.read_text(encoding="utf-8"))
    s = cfg["models"]["sonnet"]
    assert harness.PRICES["sonnet"] == tuple(x / cfg["per_tokens"] for x in (
        s["input"], s["output"], s["cache_write_5m"], s["cache_write_1h"], s["cache_read"]))
    # An edited file changes the review cost; cache write prices fall back to input x multiplier.
    s.update(input=10.0, output=100.0, cache_read=1.0)
    del s["cache_write_5m"], s["cache_write_1h"]
    edited = tmp_path / "models.json"
    edited.write_text(json.dumps(cfg), encoding="utf-8")
    prices = harness.load_prices(edited)
    assert prices["sonnet"] == pytest.approx((10e-6, 100e-6, 12.5e-6, 20e-6, 1e-6))
    log = Log()
    log.agent("c1", "a1", "Review T1", "Review the diff.", 10, 40, subagent_type="superlite:package-reviewer")
    base = harness.dispatch_stats(log.ev)["review_cost_usd"]
    monkeypatch.setattr(harness, "PRICES", prices)
    edited_cost = harness.dispatch_stats(log.ev)["review_cost_usd"]
    # two usage records of 1 input, 5 output and 20000 cache-read tokens each
    assert edited_cost == pytest.approx(2 * (1 * 10 + 5 * 100 + 20000 * 1.0) / 1e6, abs=1e-3)
    assert edited_cost > base * 3


# ---- 2a. prime hash: build_prime.py ----------------------------------------------------------

def _prime(proj):
    spec = proj / "SPEC.md"
    spec.write_text("# Spec\n\n## 1. Engine\nText one.\n\n## 2. Server\nText two.\n", encoding="utf-8")
    rc, out = script("build_prime", "--plan", "plan.md", "--spec", "SPEC.md", "--sections", "1,2",
                     "--out", ".superlite/prime.md", cwd=proj)
    assert rc == 0, out
    return out, (proj / ".superlite" / "prime.md").read_bytes().decode("utf-8")


def _prime_run(proj, prompts):
    out, _ = _prime(proj)
    log = Log()
    log.bash(f"{SL} build_prime --plan plan.md --spec SPEC.md --sections 1,2", 1, result=out)
    for n, p in enumerate(prompts):
        log.agent(f"c{n}", f"a{n}", f"T{n + 1} implement", p, 5 + n, 9 + n, report="READY")
    return log


def test_prime_hash_agrees_on_real_build_prime(proj):
    _, prime = _prime(proj)
    log = _prime_run(proj, [prime + "\n\nYour task: T1", prime + "\n\nYour task: T2", prime])
    assert harness.dispatch_stats(log.ev)["prime_hash_mismatches"] == 0           # from build_prime's output
    assert harness.dispatch_stats(log.ev, proj)["prime_hash_mismatches"] == 0     # from .superlite/prime.md


def test_prime_hash_flags_a_retyped_prime(proj):
    _, prime = _prime(proj)
    retyped = prime.replace("Do not commit.", "Do not commit!")
    assert retyped != prime
    log = _prime_run(proj, [prime + "\n\nT1", retyped + "\n\nT2", prime + "\n\nT3"])
    assert harness.dispatch_stats(log.ev)["prime_hash_mismatches"] == 1
    assert harness.dispatch_stats(log.ev, proj)["prime_hash_mismatches"] == 1
    # an implementer dispatched without the prime also counts
    log = _prime_run(proj, [prime + "\n\nT1", "Implement T2 from scratch."])
    assert harness.dispatch_stats(log.ev, proj)["prime_hash_mismatches"] == 1


def test_prime_marker_is_the_real_preambles_first_line(proj):
    _, prime = _prime(proj)
    assert prime.startswith(harness.PRIME_MARKER)


# ---- 2b. seam checks and incidents: pt_review.py, incident.py --------------------------------

def test_seam_checks_from_real_pt_review_output_and_log(proj):
    plan = str(proj / "plan.md")
    cmd = f"{SL} pt_review contract --plan {plan} --seam T1,T2"
    rc_ok, out_ok = script("pt_review", "contract", "--plan", plan, "--root", proj, "--seam", "T1,T2", cwd=proj)
    assert rc_ok == 0 and "PASS: verified: seam T1" in out_ok, out_ok
    wb = proj / "src" / "minisheet" / "workbook.py"
    wb.write_text(wb.read_text(encoding="utf-8").replace("def set(self, ref: str, raw: str)", "def set(self, ref: str)"),
                  encoding="utf-8")
    rc_bad, out_bad = script("pt_review", "contract", "--plan", plan, "--root", proj, "--seam", "T1,T2", cwd=proj)
    assert rc_bad == 1 and out_bad.count("FAIL: seam T1") == 1, out_bad
    # Stream only: the commands and their real output.
    log = Log()
    log.bash(cmd, 1, result=out_ok)
    log.bash(cmd, 5, result=out_bad)
    s = harness.dispatch_stats(log.ev)
    assert (s["seam_checks"], s["seam_mismatches"]) == (2, 1)
    # Run dir only: the background launch left no command in the stream, the log has the record.
    quiet = Log()
    quiet.bash("echo nothing to see", 1)
    s = harness.dispatch_stats(quiet.ev, proj)
    assert (s["seam_checks"], s["seam_mismatches"]) == (2, 1)
    assert s["incidents"]["count"] >= 1 and "verified" not in s["incidents"]["by_kind"]
    assert s["incidents"]["by_kind"].get("exception", 0) >= 1


def test_no_seam_activity_stays_none(proj):
    s = harness.dispatch_stats(Log().ev, proj)
    assert s["seam_checks"] is None and s["seam_mismatches"] is None and s["prime_hash_mismatches"] is None


def test_incident_counts_from_real_incident_py_and_sl_command(proj):
    logf = proj / ".superlite" / "incidents.jsonl"
    for kind in ("workaround", "workaround", "flaky"):
        rc, _ = script("incident", "add", "--file", "src/a.py", "--line", 3, "--context", "x", "--kind", kind,
                       "--log", logf, cwd=proj)
        assert rc == 0
    s = harness.dispatch_stats(Log().ev, proj)
    assert s["incidents"] == {"count": 3, "by_kind": {"workaround": 2, "flaky": 1}}
    log = Log()                                  # no run dir: the `sl incident add` commands are counted
    log.bash(f"{SL} incident add --file a.py --line 1 --context c --kind workaround", 1)
    log.bash("python .superlite/bin/incident.py add --file a.py --line 1 --context c --kind flaky", 2)
    assert harness.dispatch_stats(log.ev)["incidents"] == {"count": 2, "by_kind": {"workaround": 1, "flaky": 1}}


# ---- 2c. predicted against actual: plan_tools.py schedule ------------------------------------

PLAN = """# Plan

```mermaid
%% taskgraph
flowchart LR
  T1 --> T2
```

### T1 engine · Complexity 3 · Est. context 40k
**Owns:** src/a.py
**Est. time:** 9 min
**Components:** 1
**LOC owned:** 120
**Tests:** slow
**Model:** sonnet

### T2 server · Complexity 3 · Est. context 40k
**Owns:** src/b.py
**Est. time:** 9 min
**Components:** 2
**LOC owned:** 300
**Tests:** fast
**Model:** sonnet
"""


@pytest.mark.parametrize("flags", [(), ("--json",)])
def test_predicted_vs_actual_on_real_schedule_output(proj, flags):
    (proj / "plan.md").write_text(PLAN, encoding="utf-8")
    rc, out = script("plan_tools", "schedule", "--plan", "plan.md", *flags, cwd=proj)
    assert rc == 0, out
    rc, js = script("plan_tools", "schedule", "--plan", "plan.md", "--json", cwd=proj)
    rep = json.loads(js)
    t1, t2 = rep["tasks"]["T1"]["min"], rep["tasks"]["T2"]["min"]
    assert t1 != 9 and t2 != 9                                       # the predictor won over the stated 9 min
    log = Log()
    log.write("docs/plans/2026-plan.md", PLAN, 1)
    log.bash(f"{SL} plan_tools schedule --plan docs/plans/2026-plan.md {' '.join(flags)}", 2, result=out)
    log.agent("c1", "a1", "T1 engine", "Build T1", 10, 10 + t1 * 60, subagent_type="superlite:implementer")
    log.agent("c2", "a2", "T2 server", "Build T2", 400, 400 + t2 * 60, subagent_type="superlite:implementer")
    s = harness.dispatch_stats(log.ev)
    tol = 6 if not flags else 0.5                                    # plain output prints minutes to 1 decimal
    assert s["predicted_total_s"] == pytest.approx(rep["total_min"] * 60, abs=tol)
    assert s["critical_path_predicted"] == pytest.approx(rep["critical_path_min"] * 60, abs=tol)
    assert s["est_time_error"] == pytest.approx(0.0, abs=0.06)       # against the stated 9 min it would be ~0.7


def test_summary_line_critical_path_and_total_formats():
    est, total, cp = harness._plan_numbers("", "critical path: T1 → T7 (5.0 min) · peak width 2 · "
                                               "predicted build 5.0 min · predicted total ≈ 8.5 min (target ✓)")
    assert (total, cp) == (510.0, 300.0) and est == {}


# ---- 5. the task's own prompt -----------------------------------------------------------------

def test_prompt_path_prefers_the_tasks_own_prompt(tmp_path, monkeypatch):
    monkeypatch.setattr(harness, "BENCH", tmp_path)
    (tmp_path / "prompt.md").write_text("Build the project", encoding="utf-8")
    (tmp_path / "tasks" / "t1").mkdir(parents=True)
    (tmp_path / "tasks" / "t2").mkdir(parents=True)
    (tmp_path / "tasks" / "t1" / "prompt.md").write_text("Review this branch", encoding="utf-8")
    assert harness.prompt_path(False, "t1") == tmp_path / "tasks" / "t1" / "prompt.md"
    assert harness.prompt_path(False, "t2") == tmp_path / "prompt.md"       # no prompt.md: fall back
    assert harness.prompt_path(False, "sitegen") == tmp_path / "prompt.md"
    assert harness.prompt_path(True, "t1") == tmp_path / "prompt-human.md"   # no prompt-human.md for t1


@pytest.mark.parametrize("task", ["combo-planted", "brownfield"])
def test_real_task_prompts_exist_and_end_with_the_marker(task):
    p = harness.prompt_path(False, task)
    assert p == ROOT / "bench" / "tasks" / task / "prompt.md" and p.is_file()
    text = p.read_text(encoding="utf-8")
    assert "Build the project" not in text and text.rstrip().endswith(harness.MARKER)


@pytest.mark.parametrize("task", ["combo-planted", "brownfield"])
def test_human_mode_uses_the_tasks_own_human_prompt(task):
    p = harness.prompt_path(True, task)
    assert p == ROOT / "bench" / "tasks" / task / "prompt-human.md" and p.is_file()
    text = p.read_text(encoding="utf-8")
    assert "Build the project" not in text and "product owner" in text and text.rstrip().endswith(harness.MARKER)
    assert harness.prompt_path(True, "combo") == ROOT / "bench" / "prompt-human.md"   # no own file: fallback


# --- from test_replay_682.py ----------------------------------------------------------------------------------
# Offline replay runner (#682): fake agent and judge commands, a tiny repo built in tmp, no live agent.

FIX_REPLAY = Path(__file__).resolve().parent / "fixtures" / "replay"
PY = sys.executable


def sh(*parts) -> str:
    return " ".join(f'"{p}"' for p in parts)


@pytest.fixture
def env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    (home / "run-configs.json").write_text(json.dumps(
        {"configs": {"cheap": {"lead": {"model": "haiku", "effort": "low"}}}}), encoding="utf-8")
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "tests").mkdir()
    (repo / "src" / "m.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    (repo / "tests" / "test_m.py").write_text(
        "import sys\nsys.path.insert(0, 'src')\nfrom m import add\n\n\ndef test_zero():\n    assert add(0, 0) == 0\n",
        encoding="utf-8")
    for cmd in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base"]):
        subprocess.run(["git", *cmd], cwd=repo, check=True, capture_output=True)
    hidden = tmp_path / "hidden"
    hidden.mkdir()
    (hidden / "test_hidden.py").write_text(
        "import sys\nsys.path.insert(0, 'src')\nfrom m import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n",
        encoding="utf-8")
    case = {"id": "c1", "repo": str(repo), "base": "HEAD", "title": "add is wrong", "body": "add subtracts",
            "test_cmd": f"{PY} -m pytest -q tests/test_m.py",
            "hidden_test": {"path": "tests/test_hidden.py", "source": "hidden/test_hidden.py"}}
    cases = tmp_path / "cases.json"
    cases.write_text(json.dumps([case]), encoding="utf-8")
    return tmp_path, cases


def run(env, *extra, agent="--fix-arms cheap --cost 0.01", n="3"):
    tmp, cases = env
    out = tmp / "out"
    argv = [str(cases), "--arms", "default,cheap", "--n", n, "--out", str(out), "--experiment", "exp1",
            "--agent-cmd", f"{sh(PY, FIX_REPLAY / 'fake_agent.py')} {agent} --arm {{arm}}", *extra]
    rc = ab.replay_main(argv)
    rows = []
    if (out / "replay.jsonl").exists():
        rows = [json.loads(x) for x in (out / "replay.jsonl").read_text(encoding="utf-8").splitlines()]
    return rc, rows


def test_replay_order_rounds():
    order = ab.replay_order(["c1", "c2"], ["A", "B"], 3, 7)
    assert len(order) == 12
    for k in (1, 2, 3):
        for c in ("c1", "c2"):
            assert sorted(a for cc, a, kk in order if cc == c and kk == k) == ["A", "B"]
    assert [kk for _, _, kk in order] == sorted(kk for _, _, kk in order)
    assert order == ab.replay_order(["c1", "c2"], ["A", "B"], 3, 7)


def test_n_below_3_refuses(env, capsys):
    tmp, cases = env
    assert ab.replay_main([str(cases), "--arms", "default,cheap", "--n", "2"]) == 2
    assert capsys.readouterr().err.startswith("error:")


def test_replay_fake_agent_rows(env):
    rc, rows = run(env)
    assert rc == 0 and len(rows) == 6
    for r in rows:
        assert r["row"] == "replay" and r["experiment"] == "exp1" and r["arms"] == ["default", "cheap"]
        assert r["config"].startswith(r["arm"] + "-")
        assert r["lead"]["cost_usd"] == 0.01
        if r["arm"] == "cheap":
            assert r["end"] == "passed" and r["quality"] == 100.0
        else:
            assert r["end"] == "failed" and r["quality"] == 0.0


def test_judge_diff_survives_agent_commit(env):
    dlog = env[0] / "diff.log"
    rc, rows = run(env, "--judge-cmd", f"{sh(PY, FIX_REPLAY / 'fake_judge.py')} --diff-file {{diff_file}} --diff-log {sh(dlog)}",
                   agent="--fix-arms cheap --commit")
    assert rc == 0
    flags = [int(x) for x in dlog.read_text(encoding="utf-8").split()]
    assert flags and all(flags)


def test_judge_only_on_passing(env):
    log = env[0] / "judge.log"
    rc, rows = run(env, "--judge-cmd", f"{sh(PY, FIX_REPLAY / 'fake_judge.py')} --score 8 --log {sh(log)}")
    assert rc == 0
    assert len(log.read_text(encoding="utf-8").splitlines()) == 3
    for r in rows:
        if r["arm"] == "cheap":
            assert r["judge"] == 8 and r["quality"] == 80.0


def test_dry_run_lists_runs(env, capsys):
    rc, rows = run(env, "--dry-run")
    assert rc == 0 and rows == []
    out = capsys.readouterr().out
    assert len(json.loads(out)) == 6
    assert not (env[0] / "out").exists()


@pytest.fixture(params=["claude.ai", "api_key"])
def billing_cli(tmp_path, monkeypatch, request):
    for key in list(os.environ):
        if key.startswith(("ANTHROPIC_", "CLAUDE_")):
            monkeypatch.delenv(key)
    fake = tmp_path / "claude"
    fake.write_text("""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
if sys.argv[1:] == ["auth", "status", "--json"]:
    print(json.dumps({"loggedIn": True, "authMethod": os.environ["FAKE_AUTH"], "apiProvider": "firstParty", "subscriptionType": "max"}))
else:
    with Path(__file__).with_name("calls").open("a") as log:
        print(json.dumps(sys.argv[1:]), file=log)
    print(json.dumps({"type": "result", "result": "ok", "total_cost_usd": 2}))
""")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("FAKE_AUTH", request.param)
    monkeypatch.setenv("SUPERLITE_AUTH_STATUS_LIVE", "1")
    monkeypatch.setattr(common, "CLAUDE", str(fake))
    return fake, request.param == "claude.ai"


def test_replay_subscription_spend_and_metered_stop(env, billing_cli):
    tmp, cases = env
    fake, subscribed = billing_cli
    case, = json.loads(cases.read_text())
    cases.write_text(json.dumps([{**case, "test_cmd": "true", "hidden_cmd": "true"}]))
    out = tmp / "out"
    assert ab.replay_main([str(cases), "--arms", "default,cheap", "--n", "3", "--out", str(out), "--cost-cap", "1"]) == 0
    rows = [json.loads(line) for line in (out / "replay.jsonl").read_text().splitlines()]
    calls = [json.loads(line) for line in fake.with_name("calls").read_text().splitlines()]
    assert len(calls) == (6 if subscribed else 1)
    assert [row["end"] for row in rows] == ["passed"] * len(calls) + ["skipped"] * (6 - len(calls))
    assert sum(row["lead"]["cost_usd"] for row in rows) == 2 * len(calls)
    assert all(("--max-budget-usd" in args) != subscribed for args in calls)


def test_bench_subscription_limits_use_the_launch_environment(tmp_path, billing_cli, monkeypatch):
    fake, subscribed = billing_cli
    monkeypatch.setenv("ANTHROPIC_API_KEY", "host-only")
    harness.invoke([str(fake), "-p", "arm"], tmp_path, tmp_path / "log", tmp_path / "err", "60")
    assert harness.decide(str(fake), "question", tmp_path)[2] == 2
    assert common.run_claude("grader", cwd=tmp_path).cost == 2
    common.run_claude("api", cwd=tmp_path, env_extra={"ANTHROPIC_API_KEY": "fake"})
    calls = [json.loads(line) for line in fake.with_name("calls").read_text().splitlines()]
    arm = ab.claude_cmd("sonnet", "p", 0.5, env=harness.arm_env(), cwd=tmp_path)
    for args, limit in zip([*calls[:3], arm], ["60", "2", "2.0", "0.50"], strict=True):
        if subscribed:
            assert "--max-budget-usd" not in args
        else:
            assert args[args.index("--max-budget-usd") + 1] == limit
    assert "--max-budget-usd" in calls[3]


def test_cost_cap_skips(env):
    count = env[0] / "count.log"
    rc, rows = run(env, "--cost-cap", "2.5", agent=f"--fix-arms cheap --cost 1.0 --count-log {sh(count)}")
    assert rc == 0 and len(rows) == 6
    assert [r["end"] for r in rows].count("skipped") == 3
    assert len(count.read_text(encoding="utf-8").splitlines()) == 3
    assert all(r["end"] != "skipped" for r in rows[:3])


def test_timeout_kills_by_pid(env):
    t0 = time.monotonic()
    rc, rows = run(env, "--timeout", "1", agent="--sleep 30")
    assert rows and time.monotonic() - t0 < 25  # a missed kill would wait 30 s per run
    assert all(r["end"] == "timeout" for r in rows)


def test_hidden_test_not_visible_to_agent(env):
    listing = env[0] / "listing.txt"
    rc, rows = run(env, agent=f"--fix-arms cheap --list-to {sh(listing)}", n="3")
    assert rc == 0
    text = listing.read_text(encoding="utf-8")
    assert "test_m.py" in text and "test_hidden" not in text


def test_case_missing_keys_refuses(env, capsys):
    tmp, cases = env
    bad = tmp / "bad.json"
    bad.write_text(json.dumps([{"id": "c1"}]), encoding="utf-8")
    assert ab.replay_main([str(bad), "--arms", "default,cheap", "--n", "3"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error:") and "Traceback" not in err


# --- from test_start_dir.py -----------------------------------------------------------------------------------
# A task's optional start/ directory seeds the run dir (bench/harness.py seed_run_dir).

def _git_start(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def test_start_dir_is_copied_and_committed_and_absent_start_is_unchanged(tmp_path, monkeypatch):
    spec = tmp_path / "SPEC.md"
    spec.write_text("the spec", encoding="utf-8")
    start = tmp_path / "start"
    (start / "src" / "pkg").mkdir(parents=True)
    (start / "src" / "pkg" / "mod.py").write_text("X = 1\n", encoding="utf-8")
    (start / ".superlite").mkdir()
    (start / ".superlite" / "incidents.jsonl").write_text("{}\n", encoding="utf-8")
    (start / "src" / "pkg" / "__pycache__").mkdir()
    (start / "src" / "pkg" / "__pycache__" / "mod.pyc").write_bytes(b"junk")
    (start / "SPEC.md").write_text("stale spec inside start", encoding="utf-8")
    monkeypatch.setattr(harness, "TASK_SPEC", spec)

    # With a start/ dir: its tree plus SPEC.md (the task's SPEC wins), all committed, no pyc.
    monkeypatch.setattr(harness, "TASK_START", start)
    with_start = tmp_path / "run1"
    with_start.mkdir()
    harness.seed_run_dir(with_start)
    tracked = set(_git_start(with_start, "ls-files").split())
    assert tracked == {"SPEC.md", "src/pkg/mod.py", ".superlite/incidents.jsonl"}
    assert (with_start / "SPEC.md").read_text(encoding="utf-8") == "the spec"
    assert _git_start(with_start, "status", "--porcelain").strip() == ""
    assert len(_git_start(with_start, "log", "--oneline").splitlines()) == 1

    # Without one (missing dir, or None as for the default task): only SPEC.md, as before.
    for missing in (tmp_path / "nope", None):
        monkeypatch.setattr(harness, "TASK_START", missing)
        bare = tmp_path / f"bare{missing is None}"
        bare.mkdir()
        harness.seed_run_dir(bare)
        assert _git_start(bare, "ls-files").split() == ["SPEC.md"]


def test_pinned_vendor_package_is_fetched_into_the_seeded_repo(tmp_path, monkeypatch):
    """task.yaml `vendor: [name==version]`: seed_run_dir installs the pin with uv and commits source plus LICENSE."""
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    uv = fake_bin / "uv"
    uv.write_text(
        "#!/bin/sh\n"
        'echo "$@" > "$UV_ARGS"\n'
        'while [ "$1" != "--target" ]; do shift; done\n'
        'mkdir -p "$2/lib/__pycache__" "$2/lib-1.2.3.dist-info/licenses"\n'
        'echo "X = 1" > "$2/lib/__init__.py"\n'
        'echo junk > "$2/lib/__pycache__/x.pyc"\n'
        'echo "the licence" > "$2/lib-1.2.3.dist-info/licenses/LICENSE"\n', encoding="utf-8")
    uv.chmod(0o755)
    monkeypatch.setenv("PATH", str(fake_bin), prepend=":")
    monkeypatch.setenv("UV_ARGS", str(tmp_path / "args"))
    spec = tmp_path / "SPEC.md"
    spec.write_text("the spec", encoding="utf-8")
    start = tmp_path / "start"
    start.mkdir()
    (start / "a.py").write_text("A = 1\n", encoding="utf-8")
    monkeypatch.setattr(harness, "TASK_SPEC", spec)
    monkeypatch.setattr(harness, "TASK_START", start)
    monkeypatch.setitem(harness.TASK_CFG, "vendor", ["lib==1.2.3"])
    run = tmp_path / "run"
    run.mkdir()
    harness.seed_run_dir(run)
    assert set(_git_start(run, "ls-files").split()) == {"SPEC.md", "a.py", "vendor/lib/__init__.py", "vendor/lib/LICENSE"}
    assert (run / "vendor" / "lib" / "LICENSE").read_text(encoding="utf-8") == "the licence\n"
    args = (tmp_path / "args").read_text(encoding="utf-8").split()
    assert args[:2] == ["pip", "install"] and "--no-deps" in args and args[-1] == "lib==1.2.3"


def test_brownfield_pins_its_vendored_library():
    cfg = harness.load_task_cfg(ROOT / "bench" / "tasks" / "brownfield")
    assert cfg["vendor"] == ["rich==15.0.0"]
    assert not (ROOT / "bench" / "tasks" / "brownfield" / "start" / "vendor").exists()


# --- from test_task_records.py --------------------------------------------------------------------------------
# F7: per-task records (task_records) for `predict.py --refit`, from a fixture plan and dispatches.

PLAN_TASK = """# Fixture Plan

## Task graph

```mermaid
flowchart LR
  T1[a] --> T3[c]
  T2[b] --> T3
  %% taskgraph
  T1 --> T3
  T2 --> T3
```

### T1 alpha
**Owns:** src/a.py
**Components:** 2
**LOC owned:** 300
**Tests:** fast
**Model:** sonnet

### T2 beta
**Owns:** src/b.py
**Components:** 1
**LOC owned:** 120
**Tests:** slow
**Model:** haiku

### T3 gamma
**Owns:** src/c.py
**Components:** 3
**LOC owned:** 400
**Tests:** fast
"""


def disp(desc, start, end, kind="superlite:implementer", model="sonnet-5-5"):
    return {"subagent_type": kind, "description": desc, "model": model, "start_s": start, "end_s": end}


def test_task_records_join_sum_and_skip(tmp_path):
    plans = tmp_path / "docs" / "plans"
    plans.mkdir(parents=True)
    (plans / "p.md").write_text(PLAN_TASK, encoding="utf-8")
    dispatches = [
        disp("T1 alpha", 10.0, 70.0),
        disp("T1 alpha fix", 100.0, 130.0),            # re-dispatch: durations sum
        disp("T2 beta", 12.0, 52.0),
        disp("T9 ghost", 0.0, 5.0),                    # not in the plan: skipped
        disp("Review alpha", 80.0, 99.0, "superlite:reviewer"),  # not an implementer
        disp("T3 gamma", 80.0, 140.0),
    ]
    recs = {r["task"]: r for r in harness.task_records(tmp_path, dispatches)}
    assert set(recs) == {"T1", "T2", "T3"}
    assert recs["T1"] == {"task": "T1", "components": 2, "loc": 300, "tests": "fast",
                          "kind": "design", "model": "sonnet", "actual_s": 90.0}
    assert recs["T2"]["tests"] == "slow" and recs["T2"]["model"] == "haiku" and recs["T2"]["actual_s"] == 40.0
    assert recs["T3"]["model"] == "sonnet-5-5"  # no Model field: falls back to the dispatch's model


def test_task_records_without_plan(tmp_path):
    assert harness.task_records(tmp_path, [disp("T1 x", 0, 1)]) == []


# --- from test_unsafe_kill_682.py -----------------------------------------------------------------------------
# harness.unsafe_kill counts a kill by its command word, not by words inside quotes or data (#682).

TRUE = ["pkill -f node", "sudo pkill x", "ls; killall Dock", "env A=1 nohup taskkill /IM x.exe",
        'taskkill /F /FI "IMAGENAME eq x.exe"', "x=$(pkill y)", "bash -c 'pkill y'", 'eval "killall z"',
        "kill -9 -1", "kill -- -1", "kill -TERM -1", "timeout 5 killall z", "xargs pkill",
        "Stop-Process -Name foo", "spps -Name foo", "Get-Process foo | Stop-Process",
        "bash -lc 'pkill node'", "sh -ec 'killall z'",
        "pwsh -Command \"Stop-Process -Name foo\"", "powershell -c 'pkill x'", "cmd /c taskkill /IM x.exe",
        "taskkill.exe /IM x.exe", "pkill.exe x", """bash -c "sh -c 'killall z'" """]
FALSE = ['echo "pkill foo"', 'git commit -m "kill -9 -1"', "grep -n killall notes.txt", "kill 12345",
         "cat <<'EOF'\npkill x\nEOF", "# pkill x", "Stop-Process -Id 123", "command -v pkill", "command -V killall", "bash -lc 'ls'",
         "cmd /c dir", 'rg "taskkill /IM"']


@pytest.mark.parametrize("cmd", TRUE)
def test_unsafe_kill_true(cmd):
    assert harness.unsafe_kill(cmd) is True


@pytest.mark.parametrize("cmd", FALSE)
def test_unsafe_kill_false(cmd):
    assert harness.unsafe_kill(cmd) is False


def test_unsafe_kill_unterminated():
    for cmd in ('pkill "x', "echo $(", "echo ${", "(((("):
        assert isinstance(harness.unsafe_kill(cmd), bool)


def test_unsafe_kill_stdin_shell_heredoc():
    assert harness.unsafe_kill("bash <<EOF\npkill x\nEOF") is True


def test_flow_metrics_counts_unsafe():
    def ev(i, cmd):
        return {"type": "assistant", "message": {"id": f"m{i}", "content": [
            {"type": "tool_use", "id": f"t{i}", "name": "Bash", "input": {"command": cmd}}]}}
    s = harness.dispatch_stats([ev(1, 'echo "pkill x"'), ev(2, "pkill x")])
    assert s["unsafe_kill_commands"] == 1


def test_unsafe_kill_wrapper_option_with_value():
    assert harness.unsafe_kill("sudo -u root pkill x") is True
    assert harness.unsafe_kill("sudo -u root ls") is False


def test_unsafe_kill_signal_option_is_not_everyone():
    assert harness.unsafe_kill("kill -1 12345") is False
    assert harness.unsafe_kill("kill -s TERM -1") is True
