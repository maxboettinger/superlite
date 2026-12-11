"""The metrics records of a run: an Agent launch (PostToolUse), a subagent stop (SubagentStop) and a fleet worker's stop
(Stop, StopFailure). Each appends one line to <state folder>/metrics.jsonl and never blocks.
"""
from __future__ import annotations

import os
import re
import shutil

from superlite.hooks import state
from superlite.hooks.base import S, Ctx, append, emit, env, esc, now_ms, pwd


def agent_launch(ctx: Ctx) -> None:
    """capture-agent-launch: {"ev":"launch",...} during an active run, then one `dispatch` telemetry line."""
    if ctx.jstr("tool_name") not in ("", "Agent", "Task"):
        ctx.exit(0)
    st = state.resolve(ctx.raw)
    if st is None or not state.active(st.sd):
        ctx.exit(0)
    typ, model, desc = ctx.jstr("subagent_type"), ctx.jstr("resolvedModel"), ctx.jstr("description")
    append(f"{st.sd}/metrics.jsonl", '{"ev":"launch","t":%d,"agent_id":"%s","type":"%s","model":"%s","desc":"%s"}\n' % (
        now_ms(), esc(ctx.jstr("agentId")), esc(typ), esc(model), esc(desc[:120])))
    m = re.match(S + r"*([A-Z]{1,3}[0-9]+[A-Za-z]?)(?:[^A-Za-z0-9]|$)", desc)
    emit("dispatch", ctx.raw, st.sd, cwd=pwd(), session=ctx.jstr("session_id"), task=m.group(1) if m else None,
         role=typ.rsplit(":", 1)[-1] or None, agent_type=typ or None, model=model or None, effort=None, tier=None, account=None,
         machine=None, label=None)


def agent_stop(ctx: Ctx) -> None:
    """capture-agent-stop: {"ev":"stop",...} during an active run, or for a final reviewer always; then agent-stop telemetry."""
    st = state.resolve(ctx.raw)
    if st is None:
        ctx.exit(0)
    sd, typ = st.sd, ctx.jstr("agent_type")
    if not state.active(sd):
        if typ != "superlite:final-reviewer":
            ctx.exit(0)
        if not os.path.isdir(sd):
            try:
                os.makedirs(sd, exist_ok=True)
            except OSError:
                ctx.exit(0)
            if st.proj and sd == st.proj + "/.superlite":
                state.exclude(st.proj)
    aid, tr = ctx.jstr("agent_id"), ctx.jstr("agent_transcript_path").replace("\\", "/")
    append(f"{sd}/metrics.jsonl", '{"ev":"stop","t":%d,"agent_id":"%s","type":"%s","transcript":"%s","last":"%s"}\n' % (
        now_ms(), esc(aid), esc(typ), esc(tr), esc(ctx.jstr("last_assistant_message")[:160])))
    if tr and os.path.isfile(tr):
        from superlite.hooks.base import sl
        sl("telemetry", "agent-stop", "--transcript", tr, "--agent-type", typ, "--agent-id", aid, "--sd", sd,
           extra={"SUPERLITE_STATE_DIR": sd, "SUPERLITE_SESSION_ID": env("CLAUDE_CODE_SESSION_ID") or ctx.jstr("session_id")})


def worker_stop(ctx: Ctx) -> None:
    """capture-worker-stop: a fleet worker's stop record (with bg and a remote snapshot), then the pane's `stopped` label."""
    if not env("SUPERLITE_FLEET_WORKER") or ctx.has('"stop_hook_active"' + S + "*:" + S + "*true"):
        ctx.exit(0)
    parent = env("SUPERLITE_FLEET_PARENT_DIR")
    if parent and os.path.isdir(parent):
        sd = parent
    else:
        st = state.resolve(ctx.raw)
        if st is None:
            ctx.exit(0)
        sd = st.sd
    if not os.path.isdir(sd):
        ctx.exit(0)
    wid = env("SUPERLITE_FLEET_WORKER")
    typ = "fleet:" + (env("SUPERLITE_FLEET_AGENT") or "unknown")
    tr = ctx.jstr("transcript_path").replace("\\", "/")
    bg = ""
    if ctx.has('"background_tasks"' + S + r"*:" + S + r"*\[" + S + r"*\]"):
        bg = "false"
    elif ctx.has('"background_tasks"' + S + r"*:" + S + r"*\["):
        bg = "true"
    now = now_ms()
    snap = ""
    if env("SUPERLITE_REMOTE_SNAPSHOT"):
        wd = ctx.jstr("cwd") or pwd()
        if not os.path.isdir(wd):
            wd = pwd()
        from superlite.hooks.base import sl
        r = sl("remote_apply", "snapshot", "--ref", env("SUPERLITE_REMOTE_SNAPSHOT"), cwd=wd,
               timeout=30 if shutil.which("timeout") else None)
        sha = r.stdout.strip() if r else ""
        if re.fullmatch(r"[0-9a-f]{40}", sha):
            snap = ',"snapshot":"%s"' % sha
    append(f"{sd}/metrics.jsonl", '{"ev":"stop","t":%d,"agent_id":"%s","type":"%s","transcript":"%s","last":"%s"%s%s}\n' % (
        now, esc(wid), esc(typ), esc(tr), esc(ctx.jstr("last_assistant_message")[:160]), ',"bg":' + bg if bg else "", snap))
    if os.path.isfile(f"{sd}/fleet.json"):
        from superlite.hooks.base import sl
        sl("fleet_io", "stopped", wid, "--sd", sd, "--t", str(now), *(["--bg"] if bg == "true" else []))
