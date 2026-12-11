"""The main session's prompts and inline flows: the human's replies to an unapproved plan, the compaction hint, the
inline-flow marker and the guard that keeps an inline flow's edits out of the main checkout.
"""
from __future__ import annotations

import os
import re
import time

from superlite.hooks import state
from superlite.hooks.base import python_set_broken, S, Ctx, append, call, emit, env, esc, lower, now_ms, read, strip_nl, tel_on

_HUMAN = re.compile('"mode"' + S + "*:" + S + '*"human"')
_UNAPPROVED = re.compile('"approved"' + S + "*:" + S + "*false")
B, E = r"(^|[^\w])", r"([^\w]|$)"
RE_YES = re.compile(B + r"(approve|approved|yes|go\s+ahead|go\s+for\s+it|looks\s+good|lgtm|proceed|ship\s+it|do\s+it|genehmigt|"
                    r"freigegeben|leg\s+los|sieht\s+gut\s+aus)" + E)
RE_NO = re.compile(B + r"(not|don't|dont|no|wait|stop|but|change|instead|nein|nicht|kein|keine|aber|warte|warten|moment|stopp|"
                   r"ändere|ändern|änderung|aendere|aendern|statt|stattdessen)" + E)
_YW = "ok|okay|sure|yep|yeah|fine|good|great|perfect|alright|go|ja|jo|jep|passt|mach|machs|los|klar|gut|genau|gerne|gern|perfekt|super|prima|weiter|einverstanden"
_FW = "so|das|es|s|it|that|let|lets|bitte|please|danke|thanks|dann|then|mal|doch|sounds|klingt|for|me|für|mich|mir|sehr|very|yes|approve"
_P = r"[\W_]"
RE_SHORT = re.compile(f"^{_P}*(({_YW}|{_FW}){_P}+)*({_YW})({_P}+({_YW}|{_FW}))*{_P}*$")
RE_APPR = re.compile(r"(approv|genehmig|freigeb|freigabe|lgtm)")


def human_unapproved(sd: str) -> bool:
    oj = read(f"{sd}/orchestrator.json") if os.path.isfile(f"{sd}/orchestrator.json") else ""
    return bool(_HUMAN.search(oj) and _UNAPPROVED.search(oj))


def _jdec(s: str) -> str:
    s = s.replace("\\\\", "\x01").replace('\\"', '"').replace("\\n", " ").replace("\\r", "").replace("\\t", " ")
    return s.replace("\\/", "/").replace("\x01", "\\")


def _unrec(s: str) -> str:
    return s[:-14] if lower(s).endswith(" (recommended)") else s


def _passes(x: str) -> bool:
    if RE_NO.search(x):
        return False
    if RE_YES.search(x):
        return True
    return len(x) <= 80 and "?" not in x and RE_SHORT.search(x) is not None


def _answers(ctx: Ctx) -> tuple[str, str] | None:
    """The AskUserQuestion answers after tool_response: (joined text, question/answer blob), None when unreadable."""
    m = re.search('"tool_response"' + S + "*:", ctx.raw)
    if not m:
        return None
    rest = ctx.raw[m.end():]
    m = re.search('"answers"' + S + "*:" + S + r"*\{", rest)
    if not m:
        return None
    if re.search('"(tool_input|tool_use_id|hook_event_name|session_id|cwd)"' + S + "*:", rest[:m.start()]):
        return None
    rest = rest[m.end():]
    re_key = re.compile("^" + S + "*,?" + S + r'*"((?:[^"\\]|\\.)*)"' + S + "*:" + S + "*", re.S)
    re_str = re.compile(r'^"((?:[^"\\]|\\.)*)"', re.S)
    re_el = re.compile("^" + S + "*,?" + S + r'*"((?:[^"\\]|\\.)*)"', re.S)
    joined, blob, sep = "", "", "\x02"
    while (k := re_key.search(rest)):
        rest = rest[k.end():]
        q = _jdec(k.group(1))
        if (sm := re_str.search(rest)):
            rest = rest[sm.end():]
            a = _unrec(_jdec(sm.group(1)))
        elif rest[:1] == "[":
            rest, a = rest[1:], ""
            while (el := re_el.search(rest)):
                rest = rest[el.end():]
                v = _unrec(_jdec(el.group(1)))
                a = f"{a}, {v}" if a else v
            end = re.search("^" + S + r"*\]", rest)
            if not end:
                return None
            rest = rest[end.end():]
        else:
            return None
        joined = f"{joined}; {a}" if joined else a
        blob += q + sep + a + sep
    if not joined or not re.search("^" + S + r"*\}", rest):
        return None
    return joined, blob


def record_human_reply(ctx: Ctx) -> None:
    """record-human-reply: one human-replies.jsonl line per prompt or AskUserQuestion answer set of an unapproved plan."""
    ctx.raw = ctx.raw[:1048576]
    if not ctx.raw or env("SUPERLITE_FLEET_WORKER"):
        ctx.exit(0)
    if state.harness_check() == "t3-child":
        ctx.exit(0)
    st = state.resolve(ctx.raw)
    if st is None or not human_unapproved(st.sd):
        ctx.exit(0)
    event, ask = ctx.jstr("hook_event_name"), False
    if event == "PostToolUse":
        if ctx.jstr("tool_name") != "AskUserQuestion" or (got := _answers(ctx)) is None:
            ctx.exit(0)
        text, score, ask = "[AskUserQuestion] " + got[0], got[1], True
    else:
        if event not in ("", "UserPromptSubmit"):
            ctx.exit(0)
        text = score = ctx.jstr("prompt")
        t = re.sub(r"\\u005[bB]", "[", text)
        t = re.sub(r"\\u003[cC]", "<", t).replace("\\u0020", " ")
        t = re.sub(r"\\u000[aAdD]", " ", t).replace("\\u0009", " ").lstrip(" \t\n\r\f\v")
        if t.startswith(("[T3 Code:", "<task-notification>")):
            ctx.exit(0)
    lc = lower(score).replace(" (recommended)", "").replace("Ä", "ä").replace("Ö", "ö").replace("Ü", "ü")
    for code, ch in (("\\u00e4", "ä"), ("\\u00c4", "ä"), ("\\u00f6", "ö"), ("\\u00d6", "ö"), ("\\u00fc", "ü"), ("\\u00dc", "ü"),
                     ("\\u2019", "'"), ("’", "'")):
        lc = lc.replace(code, ch)
    if not ask:
        approves = _passes(lc)
    else:
        vetoed = hit = False
        parts = lc.split("\x02")
        for i in range(0, len(parts) - 2, 2):
            qq, aa = parts[i], parts[i + 1]
            if RE_NO.search(aa):
                vetoed = True
            if _passes(aa) and RE_APPR.search(qq + aa):
                hit = True
        approves = hit and not vetoed
    text = text[:160].replace("\\", "\\\\").replace('"', '\\"')
    append(f"{st.sd}/human-replies.jsonl", '{"t":%d,"approves":%s,"text":"%s"}\n' % (now_ms(), "true" if approves else "false", text))


def compact_nudge(ctx: Ctx) -> None:
    """compact-nudge: the once-per-session hint to set an auto-compact window when a run's conversation grew past 500k."""
    if env("SUPERLITE_NO_AUTOCOMPACT") == "1" or env("SUPERLITE_FLEET_WORKER"):
        ctx.exit(0)
    if state.harness() == "t3-child":
        ctx.exit(0)
    st = state.resolve(ctx.raw)
    if st is None or not state.has_run(st.sd):
        ctx.exit(0)
    if python_set_broken():
        ctx.exit(0)
    sid = ctx.sid()
    if sid and os.path.exists(f"{st.sd}/compact-hint.{sid}"):
        ctx.exit(0)
    from superlite.core import compact_due
    rc, out, _ = call(compact_due.main, [st.sd], ctx.raw)
    line = strip_nl(out)
    if rc != 0 or not line:
        ctx.exit(0)
    e = esc(line, nl="\\n", tab="\\t")
    if env("CLAUDE_PLUGIN_ROOT"):
        ctx.say('{"hookSpecificOutput":{"hookEventName":"UserPromptSubmit","additionalContext":"%s"}}' % e)
    else:
        ctx.say('{"additionalContext":"%s"}' % e)


_RE_T = '"tool_name"' + S + "*:" + S + '*"([A-Za-z]+)"'
_SP = r"(?:\\[nrt]|" + S + ")"


def _flow_telemetry(ctx: Ctx) -> None:
    """An `invoke` line for a superlite skill or /superlite:<name> prompt, and a `mode` line where it picks the mode."""
    if not tel_on():
        return
    m = re.search('"cwd"' + S + "*:" + S + r'*"([^"\\]+)"', ctx.raw)
    cwd, sid = (m.group(1) if m else ""), ctx.sid()
    mode = ""
    if (t := ctx.search(_RE_T)):
        if t.group(1) != "Skill" or not (s := ctx.search('"skill"' + S + "*:" + S + '*"superlite:([A-Za-z0-9_-]+)"')):
            return
        n, via = s.group(1), "skill"
    elif (st := ctx.search('"prompt"' + S + "*:" + S + '*"' + _SP + "*/superlite:start" + _SP + "+(regular|mvp|feature|refactor|debug)(?:"
                           + _SP + '|")')):
        n, via, mode = "start", "command", st.group(1)
    elif (p := ctx.search('"prompt"' + S + "*:" + S + '*"' + _SP + "*/superlite:([A-Za-z0-9_-]+)(?:" + _SP + '|")')):
        n, via = p.group(1), "command"
    else:
        return
    if n in ("mvp", "feature", "refactor", "debug", "small", "backlog"):
        mode = n
    emit("invoke", ctx.raw, cwd=cwd, session=sid, name=f"superlite:{n}", via=via)
    mf = f"{state.home()}/telemetry/sessions/{sid}.mode" if sid else ""
    if not mode and n == "brainstorming":
        if mf and os.path.exists(mf):
            return
        mode = "regular"
    if not mode:
        return
    if mf:
        try:
            os.makedirs(os.path.dirname(mf), exist_ok=True)
            with open(mf, "w", encoding="utf-8") as f:
                f.write(mode + "\n")
        except OSError:
            return
    emit("mode", ctx.raw, cwd=cwd, session=sid, mode=mode)


def mark_inline_flow(ctx: Ctx) -> None:
    """mark-inline-flow: <state folder>/inline-flow.json for /superlite:small|debug and the tdd and debugging skills."""
    try:
        _flow_telemetry(ctx)
    except Exception:  # noqa: BLE001  telemetry fails open
        pass
    if ctx.has('"agent_id"' + S + "*:" + S + '*"') or env("SUPERLITE_FLEET_WORKER"):
        ctx.exit(0)
    keep = False
    if (t := ctx.search(_RE_T)):
        sk = ctx.search('"skill"' + S + "*:" + S + r'*"([^"\\]*)"')
        if t.group(1) != "Skill" or not sk:
            ctx.exit(0)
        flow = {"superlite:test-driven-development": "tdd", "superlite:systematic-debugging": "debugging"}.get(sk.group(1))
        if not flow:
            ctx.exit(0)
        keep = True
    elif (p := ctx.search('"prompt"' + S + "*:" + S + '*"' + _SP + "*/superlite:(small|debug)(?:" + _SP + '|")')):
        flow = p.group(1)
    else:
        ctx.exit(0)
    if state.harness() in ("t3-child", "t3-unknown"):
        ctx.exit(0)
    st = state.resolve(ctx.raw)
    if st is None or not st.sd:
        ctx.exit(0)
    sd = st.sd
    if not os.path.isdir(sd):
        try:
            os.makedirs(sd, exist_ok=True)
        except OSError:
            ctx.exit(0)
        if st.proj and sd == st.proj + "/.superlite":
            state.exclude(st.proj)
    if keep and os.path.isfile(f"{sd}/inline-flow.json"):
        ctx.exit(0)
    try:
        with open(f"{sd}/inline-flow.json", "w", encoding="utf-8") as f:
            f.write('{"flow": "%s", "at": %d, "inplace": null}\n' % (flow, int(time.time())))
    except OSError:
        pass


def _norm(p: str) -> str:
    p = p.replace("\\", "/")
    while "//" in p:
        p = p.replace("//", "/")
    m = re.match(r"^([A-Za-z]):/(.*)$", p, re.S)
    if m:
        p = f"/{lower(m.group(1))}/{m.group(2)}"
    while p.endswith("/") and p != "/":
        p = p[:-1]
    return p


def _canon(p: str) -> str:
    out = ""
    for seg in p.lstrip("/").split("/") if p.lstrip("/") else []:
        if seg in ("", "."):
            continue
        out = out.rsplit("/", 1)[0] if seg == ".." else f"{out}/{seg}"
    return out or "/"


def inline_worktree_guard(ctx: Ctx) -> None:
    """inline-worktree-guard: an inline flow's edit of the main checkout is refused until it moves into a worktree."""
    if ctx.has('"agent_id"' + S + "*:" + S + '*"') or env("SUPERLITE_FLEET_WORKER"):
        ctx.exit(0)
    if (env("CLAUDE_CODE_ENTRYPOINT") == "t3-code" or env("SUPERLITE_HARNESS")) and state.harness() == "t3-child":
        ctx.exit(0)
    t = ctx.search(_RE_T)
    if not t or t.group(1) not in ("Edit", "Write", "NotebookEdit", "MultiEdit"):
        ctx.exit(0)
    tool = t.group(1)

    def jstr(key: str) -> str:
        return ctx.raw_str(key).replace("\\\\", "\x01").replace('\\"', '"').replace("\\/", "/").replace("\x01", "\\")

    f = jstr("file_path") or jstr("notebook_path")
    if not f:
        ctx.exit(0)
    st = state.resolve(ctx.raw)
    if st is None:
        ctx.exit(0)
    sd, proj = st.sd, st.proj
    if not os.path.isfile(f"{sd}/inline-flow.json") or state.active(sd):
        ctx.exit(0)
    mj = read(f"{sd}/inline-flow.json")
    if not (re.search('"flow"' + S + "*:" + S + '*"(small|debug|tdd|debugging)"', mj) and re.search('"inplace"' + S + "*:" + S + "*null", mj)):
        ctx.exit(0)
    if not proj or not os.path.isdir(proj + "/.git"):
        ctx.exit(0)
    projn, p = _norm(proj), _norm(f)
    if not p.startswith("/"):
        p = _norm(jstr("cwd") or projn) + "/" + p
    p = _canon(p)
    pl, prl = lower(p), lower(projn)
    if not pl.startswith(prl + "/"):
        ctx.exit(0)
    rel = p[len(prl) + 1:]
    if lower(rel) in (".superlite", ".claude") or lower(rel).startswith((".superlite/", ".claude/")):
        ctx.exit(0)
    d = p.rsplit("/", 1)[0]
    while len(d) > len(projn):
        if os.path.isfile(d + "/.git"):
            ctx.exit(0)
        d = d.rsplit("/", 1)[0]
    hit = re.sub(r'["\\\n\r\t]', "", rel[:120])
    append(f"{sd}/incidents.jsonl", '{"kind":"rule-block","agent":"coordinator","tool":"%s","target":"%s"}\n' % (tool, hit))
    ctx.sd = sd
    ctx.gate("inline-worktree-guard", "block", "inline-main-checkout", tool, rel)
    ctx.warn("Blocked: an inline superlite flow is running and this path is in the main checkout, not in a worktree. Create the flow's "
             "worktree and edit there: run `sl worktree ensure <topic>` (it prints the folder; make every edit below it). For a trivial "
             'change that should stay in this checkout, run `sl worktree inplace --reason "<why>"` once, then repeat the edit.')
    ctx.warn(f"Blocked target: {rel} ({p})")
    ctx.exit(2)
