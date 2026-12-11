"""One hook event, every check in one process: `_entry.py hook <Event>` or `_entry.py hook --only <hook>`.

The table keeps the order and the tool matchers the separate hook scripts had in hooks.json. Every check whose matcher
fits runs (its side effects stay); the results then merge into one answer:
- a check that exits 2 blocks: exit 2, the blocking checks' stderr in order (PreToolUse: deny over rewrite over allow);
- Stop: one block passes as written, several become one block whose reasons join with "; ";
- UserPromptSubmit: one context passes as written, several join their additionalContext with a blank line;
- otherwise the stdout and stderr texts join in order.
A check that raises follows its own fail policy: researcher-bash fails closed, block-coordinator-edits fails open after a
guard-error incident, every other check fails open.

Called by hooks/dispatch with SL_HOOK_ACK set, the result goes to stdout as OUT, US, ERR, US, `superlite-hook ok <ack>`
(US is \\x1f) and the exit code is the hook's; hooks/dispatch prints OUT and ERR. Without SL_HOOK_ACK, OUT and ERR go to
stdout and stderr directly.
"""
from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Callable
from typing import Any, NamedTuple

import importlib

from superlite.hooks.base import CNTRL, Ctx, Exit, append

US = "\x1f"


class Check(NamedTuple):
    name: str
    matcher: str | None
    func: str  # "module.function" in superlite.hooks, imported only when the check runs: a call loads what it needs
    policy: str = "open"  # open | closed | guard

    @property
    def run(self) -> Callable[[Ctx], None]:
        module, name = self.func.split(".")
        func: Callable[[Ctx], None] = getattr(importlib.import_module(f"superlite.hooks.{module}"), name)
        return func


def _coordinator_failed(ctx: Ctx) -> None:
    if ctx.sd:
        m = re.search(r'"tool_name"[ \t\n\r\f\v]*:[ \t\n\r\f\v]*"([A-Za-z0-9_-]+)"', ctx.raw)
        append(f"{ctx.sd}/incidents.jsonl", '{"kind":"guard-error","agent":"coordinator","tool":"%s","target":"%s"}\n'
               % (m.group(1) if m else "", "guard check failed"))


CHECKS = {
    "block-unsafe-kill": Check("block-unsafe-kill", "Bash|PowerShell|Monitor", "kill.unsafe_kill"),
    "block-coordinator-edits": Check("block-coordinator-edits", "Edit|Write|NotebookEdit|Bash|PowerShell|Monitor|Agent|"
                                     "mcp__t3-code__delegate_task|mcp__t3-code__t3_thread_launch|mcp__t3-code__create_threads",
                                     "coordinator.coordinator_edits", "guard"),
    "rewrite-test-runs": Check("rewrite-test-runs", "Bash|Monitor", "rewrite.rewrite_test_runs"),
    "mark-inline-flow": Check("mark-inline-flow", "Skill", "prompt.mark_inline_flow"),
    "inline-worktree-guard": Check("inline-worktree-guard", "Edit|Write|NotebookEdit", "prompt.inline_worktree_guard"),
    "researcher-bash": Check("researcher-bash", "Bash|Edit|Write|NotebookEdit|WebSearch|WebFetch", "stop.researcher_bash", "closed"),
    "capture-agent-launch": Check("capture-agent-launch", "Agent", "capture.agent_launch"),
    "record-human-reply": Check("record-human-reply", "AskUserQuestion", "prompt.record_human_reply"),
    "deny-worker-permission": Check("deny-worker-permission", None, "stop.deny_worker_permission"),
    "pre-compact": Check("pre-compact", None, "stop.pre_compact"),
    "capture-agent-stop": Check("capture-agent-stop", None, "capture.agent_stop"),
    "final-review-check": Check("final-review-check", None, "stop.final_review_check"),
    "capture-worker-stop": Check("capture-worker-stop", None, "capture.worker_stop"),
    "feedback-reminder": Check("feedback-reminder", None, "stop.feedback_reminder"),
    "compact-nudge": Check("compact-nudge", None, "prompt.compact_nudge"),
    "session-end": Check("session-end", None, "stop.session_end"),
}
ALIASES = {"unsafe-kill": "block-unsafe-kill", "coordinator-edits": "block-coordinator-edits"}
# event: (check name, matcher override: None keeps the check's own, "" runs without a matcher)
EVENTS: dict[str, list[tuple[str, str | None]]] = {
    "PreToolUse": [(n, None) for n in ("block-unsafe-kill", "block-coordinator-edits", "rewrite-test-runs", "mark-inline-flow",
                                       "inline-worktree-guard", "researcher-bash")],
    "PostToolUse": [("capture-agent-launch", None), ("record-human-reply", None)],
    "PermissionRequest": [("deny-worker-permission", None)],
    "PreCompact": [("pre-compact", None)],
    "SubagentStop": [("capture-agent-stop", None)],
    "Stop": [("final-review-check", None), ("capture-worker-stop", None), ("feedback-reminder", None)],
    "StopFailure": [("capture-worker-stop", None)],
    "UserPromptSubmit": [("record-human-reply", ""), ("compact-nudge", ""), ("mark-inline-flow", "")],
    "SessionEnd": [("session-end", None)],
}


class Result(NamedTuple):
    code: int
    out: str
    err: str


def run_check(check: Check, raw: str) -> Result:
    ctx = Ctx(raw, check.name)
    code = 0
    try:
        check.run(ctx)
    except Exit as e:
        code = e.code
    except Exception:  # noqa: BLE001  each check's fail policy decides
        if check.policy == "closed":
            tool = re.search(r'"tool_name"[ \t\n\r\f\v]*:[ \t\n\r\f\v]*"([A-Za-z_]+)"', raw)
            from superlite.hooks.stop import FAILED
            return Result(2, "", FAILED.format(tool=tool.group(1) if tool else "Bash"))
        if check.policy == "guard":
            _coordinator_failed(ctx)
        return Result(0, "", "")
    return Result(code, "".join(ctx.out), "".join(ctx.err))


def tool_name(raw: str) -> str:
    try:
        d = json.loads(raw)
        if isinstance(d, dict) and isinstance(d.get("tool_name"), str):
            return str(d["tool_name"])
    except ValueError:
        pass
    m = re.search(r'"tool_name"[ \t\n\r\f\v]*:[ \t\n\r\f\v]*"((?:[^"\\]|\\.)*)"', raw)
    return str(m.group(1)) if m else ""


def _json(out: str) -> dict[str, object] | None:
    try:
        d = json.loads(out)
    except ValueError:
        return None
    return {str(k): v for k, v in d.items()} if isinstance(d, dict) else None


def merge(event: str, results: list[Result]) -> Result:
    blocks = [r for r in results if r.code == 2]
    if blocks:
        return Result(2, "", "".join(r.err for r in blocks))
    outs = [r for r in results if r.out.strip()]
    err = "".join(r.err for r in results)
    code = max((r.code for r in results), default=0)
    if len(outs) > 1 and event == "Stop":
        ds = [_json(r.out) for r in outs]
        reasons = [str(d.get("reason", "")) for d in ds if d and d.get("decision") == "block"]
        if len(reasons) == len(outs):
            return Result(code, json.dumps({"decision": "block", "reason": "; ".join(reasons)}, ensure_ascii=False,
                                           separators=(",", ":")) + "\n", err)
    if len(outs) > 1 and event == "UserPromptSubmit":
        ds = [_json(r.out) for r in outs]
        ctxs = [_context(d) for d in ds]
        if all(c is not None for c in ctxs) and ds[0] is not None:
            first = ds[0]
            joined = "\n\n".join(c for c in ctxs if c is not None)
            hso = first.get("hookSpecificOutput")
            if isinstance(hso, dict):
                shape: dict[str, object] = {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": joined}}
            else:
                shape = {"additionalContext": joined}
            return Result(code, json.dumps(shape, ensure_ascii=False, separators=(",", ":")) + "\n", err)
    return Result(code, "".join(r.out for r in results), err)


def _context(d: dict[str, object] | None) -> str | None:
    if d is None:
        return None
    hso = d.get("hookSpecificOutput")
    if isinstance(hso, dict) and isinstance(hso.get("additionalContext"), str):
        return str(hso["additionalContext"])
    c = d.get("additionalContext")
    return c if isinstance(c, str) else None


def run(argv: list[str], raw: str) -> Result:
    if len(argv) >= 2 and argv[0] == "--only":
        name = ALIASES.get(argv[1], argv[1])
        if name not in CHECKS:
            return Result(2, "", f"superlite hook: unknown check {CNTRL.sub(' ', argv[1])[:80]}\n")
        return run_check(CHECKS[name], raw)
    event = argv[0] if argv else ""
    plan = EVENTS.get(event)
    if plan is None:
        return Result(0, "", "")
    tool = tool_name(raw) if event in ("PreToolUse", "PostToolUse") else ""
    results = []
    for name, override in plan:
        check = CHECKS[name]
        matcher = check.matcher if override is None else override
        if matcher and not re.fullmatch(matcher, tool):
            continue
        results.append(run_check(check, raw))
    return merge(event, results)


def main(argv: list[str]) -> int:
    ack = os.environ.pop("SL_HOOK_ACK", "")
    raw = sys.stdin.read()
    res = run(argv, raw)
    if ack:
        sys.stdout.write(f"{res.out}{US}{res.err}{US}superlite-hook ok {ack}")
    else:
        sys.stdout.write(res.out)
        sys.stderr.write(res.err)
    sys.stdout.flush()
    sys.stderr.flush()
    return res.code


def legacy_hooks() -> dict[str, Any]:
    """The hooks.json the separate hook scripts had, rebuilt from hooks/hooks.json and the event table: each check is its
    own `bash "${CLAUDE_PLUGIN_ROOT}/hooks/<check>"` entry under its matcher; checks without a matcher of their own in a
    row share one entry. SessionStart and every non-dispatch entry stay as written."""
    from superlite.hooks.base import ROOT
    doc = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    out: dict[str, Any] = {}
    for event, groups in doc["hooks"].items():
        if not any("hooks/dispatch" in h.get("command", "") for g in groups for h in g["hooks"]):
            out[event] = groups
            continue
        rows: list[dict[str, Any]] = []
        for name, override in EVENTS[event]:
            hook = {"type": "command", "command": f'bash "${{CLAUDE_PLUGIN_ROOT}}/hooks/{name}"', "shell": "bash"}
            matcher = CHECKS[name].matcher if override is None else override
            if override == "" and rows and rows[-1].get("shared"):
                rows[-1]["hooks"].append(hook)
                continue
            row: dict[str, Any] = {"matcher": matcher} if matcher else {}
            row["hooks"] = [hook]
            if override == "":
                row["shared"] = True
            rows.append(row)
        out[event] = [{k: v for k, v in r.items() if k != "shared"} for r in rows]
    doc["hooks"] = out
    return doc
