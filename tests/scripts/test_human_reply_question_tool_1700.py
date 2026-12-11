import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_human_gate import BASH, REPLY, lines, make, reply  # noqa: E402

import pytest  # noqa: E402

from superlite.hooks.dispatch import legacy_hooks  # noqa: E402  the old per-script registration, rebuilt from hooks.json

ROOT = Path(__file__).resolve().parents[2]
SL = ROOT / "skills" / "subagent-driven-development" / "scripts" / "sl"


@pytest.fixture
def human(tmp_path):
    return make(tmp_path, "human")


def ask(proj, answers, questions=None, event="PostToolUse", tool="AskUserQuestion", drop_answers=False):
    qs = questions or [{"question": "Approve the plan?", "options": [{"label": "Approve", "description": "ok"}]}]
    resp = {"questions": qs}
    if not drop_answers:
        resp["answers"] = answers
    return json.dumps({"hook_event_name": event, "cwd": str(proj), "tool_name": tool,
                       "tool_input": {"questions": qs}, "tool_response": resp, "tool_use_id": "toolu_1"})


def test_pick_approve_option_records_approval(human):
    r = reply(human, None, raw=ask(human, {"Approve the review plan?": "Approve (Recommended)"}))
    assert r.returncode == 0 and r.stderr == ""
    (rec,) = lines(human)
    assert rec["approves"] is True and rec["text"] == "[AskUserQuestion] Approve"
    assert list(rec) == ["t", "approves", "text"]


def test_pick_change_option_records_no_approval(human):
    reply(human, None, raw=ask(human, {"Q": "Change the plan"}))
    (rec,) = lines(human)
    assert rec["approves"] is False


def test_question_text_not_scored(human):
    qs = [{"question": "Approve the plan, or change it?",
           "options": [{"label": "Yes", "description": "not now but later"}]}]
    reply(human, None, raw=ask(human, {"Approve the plan, or change it?": "Yes"}, questions=qs))
    (rec,) = lines(human)
    assert rec["approves"] is True


def test_veto_in_any_answer_blocks(human):
    reply(human, None, raw=ask(human, {"Q1": "Approve", "Q2": "Postgres, not SQLite"}))
    (rec,) = lines(human)
    assert rec["approves"] is False
    assert rec["text"] == "[AskUserQuestion] Approve; Postgres, not SQLite"


def test_multiselect_array_answer(human):
    reply(human, None, raw=ask(human, {"Q": ["Approve", "Ship it"]}))
    (rec,) = lines(human)
    assert rec["approves"] is True
    assert rec["text"] == "[AskUserQuestion] Approve, Ship it"


def test_typed_other_answer(human):
    reply(human, None, raw=ask(human, {"Approve the plan?": "looks good, go ahead"}))
    (rec,) = lines(human)
    assert rec["approves"] is True


def test_short_yes_word_with_recommended_suffix(human):
    reply(human, None, raw=ask(human, {"Approve the plan?": "Go (Recommended)"}))
    (rec,) = lines(human)
    assert rec["approves"] is True


def test_escaped_quote_in_answer(human):
    reply(human, None, raw=ask(human, {"Q": 'Approve "as is"'}))
    (rec,) = lines(human)
    assert rec["approves"] is True
    assert rec["text"] == '[AskUserQuestion] Approve "as is"'


def test_other_tool_or_event_ignored(human):
    reply(human, None, raw=ask(human, {"Q": "Approve"}, tool="Bash"))
    reply(human, None, raw=ask(human, {"Q": "Approve"}, event="PreToolUse"))
    assert lines(human) == []


def test_no_answers_records_nothing(human):
    r = reply(human, None, raw=ask(human, {}, drop_answers=True))
    assert r.returncode == 0 and r.stderr == "" and lines(human) == []
    full = ask(human, {"Q": "Approve"})
    r = reply(human, None, raw=full[: full.index('"answers": {') + len('"answers": {')])
    assert r.returncode == 0 and r.stderr == "" and lines(human) == []


def test_inactive_states_record_nothing(tmp_path):
    for sub, state in (("a", "ai"), ("b", "approved")):
        d = tmp_path / sub
        d.mkdir()
        make(d, state)
        reply(d, None, raw=ask(d, {"Q": "Approve"}))
        assert lines(d) == []


def test_approve_accepts_question_tool_answer(human):
    subprocess.run([str(SL), "orchestrator", "set", "human", "--plan", str(human / ".superlite" / "p.md")],
                   capture_output=True, text=True, cwd=str(human))
    sd = human / ".superlite"
    (sd / "orchestrator.json").write_text('{"mode": "human", "approved": false}')
    review = human / "a.review.md"
    review.write_text("plan\n")
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    cmd = [str(SL), "orchestrator", "approve", "--review", str(review), "--plan", str(sd)]
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=str(human), env=env)
    assert r.returncode == 3, r.stderr
    time.sleep(0.05)
    reply(human, None, raw=ask(human, {"Q": "Approve"}))
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=str(human), env=env)
    assert r.returncode == 0, r.stderr


def test_hooks_json_registers_question_tool():
    h = legacy_hooks()["hooks"]
    ent = [e for e in h["PostToolUse"] if e.get("matcher") == "AskUserQuestion"]
    assert ent and "hooks/record-human-reply" in ent[0]["hooks"][0]["command"]
    assert "hooks/record-human-reply" in h["UserPromptSubmit"][0]["hooks"][0]["command"]


def one(human, answers):
    reply(human, None, raw=ask(human, answers))
    return lines(human)[-1]


def test_unrelated_yes_does_not_approve(human):
    r = reply(human, None, raw=ask(human, {"Should I add a cache?": "Yes"}))
    assert r.returncode == 0
    (rec,) = lines(human)
    assert rec["approves"] is False


def test_yes_to_approval_question_approves(human):
    assert one(human, {"Approve the review plan?": "Yes"})["approves"] is True
    assert one(human, {"Genehmigst du den Plan?": "Ja"})["approves"] is True


def test_approve_label_to_neutral_question_approves(human):
    assert one(human, {"How do we go on?": "Approve (Recommended)"})["approves"] is True


def test_mixed_pairs(human):
    assert one(human, {"Add a cache?": "Yes", "Approve the review plan?": "Approve"})["approves"] is True
    assert one(human, {"Add a cache?": "No", "Approve the review plan?": "Approve"})["approves"] is False


def test_tool_input_answers_ignored(human):
    qs = [{"question": "Approve?", "options": []}]
    raw = json.dumps({"hook_event_name": "PostToolUse", "cwd": str(human), "tool_name": "AskUserQuestion",
                      "tool_input": {"questions": qs, "answers": {"Approve?": "Approve"}},
                      "tool_response": {"questions": qs, "answers": {"Approve?": "Change the plan"}}})
    reply(human, None, raw=raw)
    (rec,) = lines(human)
    assert rec["approves"] is False and rec["text"] == "[AskUserQuestion] Change the plan"
    raw = json.dumps({"hook_event_name": "PostToolUse", "cwd": str(human), "tool_name": "AskUserQuestion",
                      "tool_input": {"questions": qs, "answers": {"Approve?": "Approve"}},
                      "tool_response": {"questions": qs}})
    reply(human, None, raw=raw)
    assert len(lines(human)) == 1


def test_cut_answers_record_nothing(human):
    full = ask(human, {"Approve?": "Approve", "Q2": "no"})
    cut = full[: full.index('"Q2": "no') + len('"Q2": "no')]
    r = reply(human, None, raw=cut)
    assert r.returncode == 0 and lines(human) == []


def test_cli_flow_unrelated_yes_blocks_approve(human):
    sd = human / ".superlite"
    (sd / "orchestrator.json").write_text('{"mode": "human", "approved": false}')
    review = human / "a.review.md"
    review.write_text("plan\n")
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    cmd = [str(SL), "orchestrator", "approve", "--review", str(review), "--plan", str(sd)]
    time.sleep(0.05)
    h = reply(human, None, raw=ask(human, {"Add a cache?": "Yes"}))
    assert [x["approves"] for x in lines(human)] == [False], (h.returncode, h.stderr, lines(human))
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=str(human), env=env)
    assert r.returncode == 3, r.stderr
    assert [x["approves"] for x in lines(human)] == [False], lines(human)
    time.sleep(0.05)
    h = reply(human, None, raw=ask(human, {"Approve the review plan?": "Yes"}))
    recs = lines(human)
    assert [x["approves"] for x in recs] == [False, True], (h.returncode, h.stderr, recs)
    assert recs[1]["t"] > review.stat().st_mtime * 1000, (recs, review.stat().st_mtime)
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=str(human), env=env)
    assert r.returncode == 0, (r.stderr, (sd / "orchestrator.json").read_text(), lines(human))


def _raw(human, resp, tin):
    return json.dumps({"hook_event_name": "PostToolUse", "cwd": str(human), "tool_name": "AskUserQuestion",
                       "tool_response": resp, "tool_input": tin})


def test_tool_input_after_response_without_answers_records_nothing(human):
    qs = [{"question": "Approve?", "options": []}]
    reply(human, None, raw=_raw(human, {"questions": qs}, {"questions": qs, "answers": {"Approve?": "Approve"}}))
    assert lines(human) == []


def test_tool_input_after_response_with_answers_uses_response(human):
    qs = [{"question": "Approve?", "options": []}]
    reply(human, None, raw=_raw(human, {"questions": qs, "answers": {"Approve?": "Change it"}},
                                {"questions": qs, "answers": {"Approve?": "Approve"}}))
    (rec,) = lines(human)
    assert rec["approves"] is False and rec["text"] == "[AskUserQuestion] Change it"


def test_multiselect_labels_with_brackets_and_escaped_quote(human):
    reply(human, None, raw=ask(human, {"Approve?": ["Include [notes]", 'Say "hi" ]', "Approve"]}))
    (rec,) = lines(human)
    assert rec["approves"] is True
    assert rec["text"] == '[AskUserQuestion] Include [notes], Say "hi" ], Approve'


def test_malformed_array_records_nothing(human):
    full = ask(human, {"Approve?": ["Approve", "Ship it"]})
    cut = full.replace('"Ship it"]', '"Ship it"')
    reply(human, None, raw=cut)
    assert lines(human) == []


def test_recommended_suffix_any_case_stripped_from_text(human):
    reply(human, None, raw=ask(human, {"Q": "Approve (recommended)", "Q2": ["Ship it (RECOMMENDED)"]}))
    (rec,) = lines(human)
    assert rec["text"] == "[AskUserQuestion] Approve; Ship it"
