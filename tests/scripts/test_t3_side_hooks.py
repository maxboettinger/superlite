"""T5: the T3 profile in record-human-reply, mark-inline-flow, pre-compact, compact-nudge and final-review-check."""
import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest
from hook_cmd import hook_argv

ROOT = Path(__file__).resolve().parents[2]
HOOKS = ROOT / "hooks"
BASH = shutil.which("bash")
SCRUB = ("SUPERLITE_HARNESS", "SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_ROLE", "CLAUDE_CODE_ENTRYPOINT",
         "T3CODE_THREAD_ID", "T3CODE_CLI_PATH", "SUPERLITE_HOME", "SUPERLITE_STATE_DIR", "CLAUDE_PLUGIN_ROOT",
         "SUPERLITE_NO_AUTOCOMPACT", "SUPERLITE_FINAL_REVIEW", "GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")
TOP = '{"thread":{"threadId":"x","relationshipToParent":null}}'
SUB = '{"thread":{"threadId":"x","relationshipToParent":"subagent"}}'
T3 = {"CLAUDE_CODE_ENTRYPOINT": "t3-code", "T3CODE_THREAD_ID": "mcp:abc"}
BANNER = "[T3 Code: the agent in T3 thread \"x\" sent this message, not the user.]"


@pytest.fixture
def proj(tmp_path):
    p = tmp_path / "proj"
    (p / ".superlite").mkdir(parents=True)
    return p


def fake_t3(tmp_path, out):
    log = tmp_path / "t3.log"
    script = tmp_path / "fake-t3"
    script.write_text(f"#!/bin/bash\nprintf '%s\\n' \"$*\" >> '{log}'\nprintf '%s' '{out}'\n")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script, log


def hook(name, tmp_path, proj, payload, **env):
    e = {k: v for k, v in os.environ.items() if k not in SCRUB}
    e.update(CLAUDE_PROJECT_DIR=str(proj), SUPERLITE_HOME=str(tmp_path / "home"), **env)
    return subprocess.run([BASH, *hook_argv(name)], input=json.dumps(payload), capture_output=True, text=True,
                          env=e, cwd=str(proj), timeout=30)


def human_run(proj):
    (proj / ".superlite" / "orchestrator.json").write_text(json.dumps({"mode": "human", "approved": False}))


def replies(proj):
    f = proj / ".superlite" / "human-replies.jsonl"
    return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []


def prompt(tmp_path, proj, text, **env):
    r = hook("record-human-reply", tmp_path, proj, {"session_id": "s1", "prompt": text}, **env)
    assert (r.returncode, r.stdout) == (0, "")
    return replies(proj)


def test_delegate_brief_never_approves(tmp_path, proj):
    human_run(proj)
    assert prompt(tmp_path, proj, BANNER + "\n\nLooks good, approve") == []


def test_tool_banner_never_approves(tmp_path, proj):
    human_run(proj)
    t = "[T3 Code: this message came through T3 Code's tools, not from the user typing in this chat.] yes"
    assert prompt(tmp_path, proj, t) == []


def test_task_notification_never_approves(tmp_path, proj):
    human_run(proj)
    assert prompt(tmp_path, proj, "<task-notification>\n<status>completed</status> approve") == []


def test_leading_blank_banner(tmp_path, proj):
    human_run(proj)
    assert prompt(tmp_path, proj, "  \n[T3 Code: x] approve") == []


@pytest.mark.parametrize("lead", [r"\u005bT3 Code: x] approve", r"\u000a[T3 Code: x] approve", r"\u003ctask-notification> approve"])
def test_escaped_banner_never_approves(tmp_path, proj, lead):
    human_run(proj)
    raw = '{"session_id":"s1","prompt":"' + lead + '"}'
    e = {k: v for k, v in os.environ.items() if k not in SCRUB}
    e.update(CLAUDE_PROJECT_DIR=str(proj), SUPERLITE_HOME=str(tmp_path / "home"))
    subprocess.run([BASH, *hook_argv("record-human-reply")], input=raw, capture_output=True, text=True, env=e,
                   cwd=str(proj), timeout=30)
    assert replies(proj) == []


def test_banner_inside_text_still_counts(tmp_path, proj):
    human_run(proj)
    assert len(prompt(tmp_path, proj, "approve [T3 Code: x]")) == 1


def test_typed_approve_counts(tmp_path, proj):
    human_run(proj)
    (line,) = prompt(tmp_path, proj, "approve")
    assert line["approves"] is True


def test_child_records_nothing(tmp_path, proj):
    human_run(proj)
    assert prompt(tmp_path, proj, "approve", SUPERLITE_HARNESS="t3-child") == []


def test_failed_probe_then_prompt_then_approval(tmp_path, proj):
    human_run(proj)
    fake, log = fake_t3(tmp_path, TOP)
    cache = tmp_path / "home" / "harness" / "mcp_abc"
    cache.parent.mkdir(parents=True)
    cache.write_text("t3-unknown\n")
    (line,) = prompt(tmp_path, proj, "approve", **T3, T3CODE_CLI_PATH=str(fake))
    assert line["approves"] is True and cache.read_text() == "t3\n"


def test_repair_to_child_records_nothing(tmp_path, proj):
    human_run(proj)
    fake, log = fake_t3(tmp_path, SUB)
    cache = tmp_path / "home" / "harness" / "mcp_abc"
    cache.parent.mkdir(parents=True)
    cache.write_text("t3-unknown\n")
    assert prompt(tmp_path, proj, "approve", **T3, T3CODE_CLI_PATH=str(fake)) == []
    assert cache.read_text() == "t3-child\n"


def test_inline_marker_not_in_child_or_unknown(tmp_path, proj):
    payload = {"session_id": "s1", "prompt": "/superlite:small fix x"}
    marker = proj / ".superlite" / "inline-flow.json"
    for word in ("t3-child", "t3-unknown"):
        r = hook("mark-inline-flow", tmp_path, proj, payload, SUPERLITE_HARNESS=word)
        assert r.returncode == 0 and not marker.exists()
    r = hook("mark-inline-flow", tmp_path, proj, payload, SUPERLITE_HARNESS="t3")
    assert r.returncode == 0 and json.loads(marker.read_text())["flow"] == "small"


def test_pre_compact_child_silent(tmp_path, proj):
    (proj / ".superlite" / "orchestrator.json").write_text("{}")
    payload = {"session_id": "s1", "hook_event_name": "PreCompact", "trigger": "auto"}
    assert hook("pre-compact", tmp_path, proj, payload).stdout != ""
    r = hook("pre-compact", tmp_path, proj, payload, SUPERLITE_HARNESS="t3-child")
    assert (r.returncode, r.stdout) == (0, "")


def test_compact_nudge_child_silent(tmp_path, proj):
    (proj / ".superlite" / "orchestrator.json").write_text("{}")
    tr = tmp_path / "t.jsonl"
    tr.write_text(json.dumps({"type": "assistant", "message": {"usage": {"input_tokens": 900000}}}) + "\n")
    payload = {"session_id": "s1", "transcript_path": str(tr), "prompt": "hi"}
    loud = hook("compact-nudge", tmp_path, proj, payload)
    r = hook("compact-nudge", tmp_path, proj, payload, SUPERLITE_HARNESS="t3-child")
    assert (r.returncode, r.stdout) == (0, "")
    assert loud.returncode == 0


def test_final_review_child_silent(tmp_path, proj):
    def git(*a):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=proj, check=True,
                       capture_output=True)
    git("init", "-b", "main")
    (proj / "base.txt").write_text("x\n")
    git("add", "-A"); git("commit", "-m", "c")
    git("switch", "-c", "feat")
    for i in range(6):
        (proj / f"f{i}.py").write_text("x\n" * 40)
    git("add", "-A"); git("commit", "-m", "big")
    child = hook("final-review-check", tmp_path, proj, {}, SUPERLITE_HARNESS="t3-child")
    assert (child.returncode, child.stdout) == (0, "")
    assert not (proj / ".superlite" / "final-review-warned").exists()
    loud = hook("final-review-check", tmp_path, proj, {})
    assert json.loads(loud.stdout)["decision"] == "block"
