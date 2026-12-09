#!/usr/bin/env python3
"""Per-task records from a run's `.superlite/metrics.jsonl` (written by the capture hooks).

    metrics.py [--dir <state folder>] [--plan P] [--json] [--task Tn]

Hook lines (one JSON object per line, `t` in epoch ms):
    {"ev":"launch","t":ms,"agent_id","type","model","desc"}
    {"ev":"stop","t":ms,"agent_id","type","transcript","last"}
Launch and stop are joined by agent_id. The agent's own transcript (JSONL, `agent_transcript_path`) gives
usage per assistant message (deduplicated by message id), tool calls and timestamps; prices come from
config/models.json. An agent is mapped to its task through `.superlite/pool.json` (agent id -> tasks) or the
`Tn` (or the plan's own task id: D1, P2, UI3a) in its launch description; an agent reused for several tasks is split at the user messages that hand over a
task (`Task Tn`, `Next: … Tn`, a batch's `Tasks`/`Batch` heading). A batch splits evenly over its tasks, in order;
the final build is the latest by time; reviewers count neither as builds nor as rework. Output fields reuse the
names of bench/taskmetrics.py: task, kind, model, tier_planned, agent, agent_model_used, dispatches, start_s, end_s, duration_s, tokens {in,out,cache_read,cache_write,...},
cost_usd, tool_calls, status, complete, rework_dispatches, rework_s, rework_cost, kind_miss_incidents,
fix_notes, first_time_pass, done_s, start_lag_s, slack_s, on_critical_path. Offline, stdlib only; one parse
of each file, well under a second for a normal run.
"""
# Complexity notation:
#   M = metrics lines, A = agents, B = bytes of agent transcripts, n = tasks, e = dependency edges
from __future__ import annotations  # O(1)
import argparse  # O(1)
import io  # O(1)
import json  # O(1)
import re  # O(1)
import sys  # O(1)
from datetime import datetime  # O(1)
from pathlib import Path  # O(1)
from typing import TYPE_CHECKING, Any  # O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Callable, Iterable, Mapping  # O(1)
    import plan_tools as pt  # O(1)

CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"  # O(1)
FAMILIES = ("fable", "mythos", "haiku", "sonnet", "opus")  # O(1)
T_ID = r"T\d+[a-z]?"  # O(1)


def id_re(known: Iterable[str] | None = None) -> re.Pattern[str]:  # O(k log k)
    """Pattern for task ids: `T<n>` always, plus each id in `known` (the plan's own: D1, P2, UI3a); group 1 is the whole id."""
    extra = sorted({k for k in known or () if not re.fullmatch(T_ID, k)}, key=lambda k: (-len(k), k))  # longest first | O(k log k)
    return re.compile(r"\b(" + "|".join([T_ID] + [re.escape(k) for k in extra]) + r")\b")  # O(k)


TID = id_re()  # O(1)
STATUS = re.compile(r"\bStatus:\s*\**\s*(DONE_WITH_CONCERNS|DONE|NEEDS_CONTEXT|NEEDS_DECISION|BLOCKED)\b", re.I)  # O(1)
RED = re.compile(r"\b(?:tests?|suite)\b[^\n]{0,40}\b(?:red|failing|failed)\b|\b\d+\s+failed\b", re.I)  # O(1)
LEAD = re.compile(r"\A\s*[^\n]{0,80}?\b(DONE_WITH_CONCERNS|DONE|NEEDS_CONTEXT|NEEDS_DECISION|BLOCKED)\b")  # unlabelled first line: `T4 gallery: DONE` | O(1)
HANDBACK = "SubagentHandback"  # Claude Code delivers a subagent's report as this tool call's input.message, not as text | O(1)
CHARS_PER_TOKEN = 3.5  # output_tokens in a transcript is an early snapshot of a streamed message; text length bounds it below
CUE = re.compile(r"(?:^[\s#>*_-]*|[.!?;]\s+)(?:(tasks|batch)|task|next)\b", re.I)  # at a line or sentence start; group 1: a batch | O(1)
POLL = re.compile(r"\bRelevance\s+0-10\s+for\b", re.I)  # dispatch's relevance poll: names a task it does not hand over | O(1)


def handover(text: str | None, tid: re.Pattern[str] = TID) -> list[str] | None:  # O(400)
    """Task ids (`tid` matches them: `T<n>` or the plan's own) a user message hands over, in order, read from its first line that names a Tn (first 400 characters).
    A cue counts at the start of the line or of a sentence: every id after `Tasks`/`Batch` (a batch; ids in a `(…)`
    aside or possessive `T4's` are dependencies, not members), else the first id after `Task`/`Next` (`T1 recorded.
    Next: Task T2` -> T2); no cue: the line's first id (`T6 retry: … task T9` -> T6). [] for a relevance poll; None
    when no Tn is named."""
    head = (text or "")[:400]  # O(1)
    if POLL.search(head):  # O(400)
        return []  # O(1)
    for line in head.splitlines():  # O(400)
        ids = tid.findall(line)  # O(len)
        if not ids:  # O(1)
            continue  # O(1)
        for c in CUE.finditer(line):  # O(len)
            rest = re.sub(r"\([^)]*\)", " ", line[c.end():]) if c.group(1) else line[c.end():]  # a batch: no (…) asides | O(len)
            after = [m.group(1) for m in tid.finditer(rest) if not c.group(1) or not rest.startswith(("'s", "’s"), m.end())]  # nor T4's | O(len)
            if after:  # O(1)
                return list(dict.fromkeys(x for x in (after if c.group(1) else after[:1])))  # O(ids)
        return [ids[0]]  # O(1)
    return None  # O(1)


def status_of(text: str | None) -> str | None:  # O(len)
    """`Status: X` anywhere, else an upper-case status token on the first line (about a quarter of real reports)."""
    m = STATUS.search(text or "") or LEAD.search(text or "")  # O(len)
    return str(m.group(1)).upper() if m else None  # O(1)


def msg_chars(msg: dict[str, Any]) -> int:  # O(content)
    """Characters the message produced: text, thinking and tool-call input (one message id spans several entries)."""
    n = 0  # O(1)
    for b in msg.get("content") or []:  # O(content)
        if not isinstance(b, dict):  # O(1)
            continue  # O(1)
        n += len(b.get("text") or "") + len(b.get("thinking") or "")  # O(1)
        if b.get("type") == "tool_use":  # O(1)
            n += len(json.dumps(b.get("input") or {}))  # O(1)
    return n  # O(1)


FIXER = re.compile(r"fixer|\bfix(?:es|ed)?\b|F-T\d+-\d+|re-?dispatch|rework", re.I)  # O(1)
REVIEWER_TYPE = re.compile(r"reviewer\Z", re.I)  # superlite:package-reviewer, superlite:final-reviewer | O(1)
REVIEWER_DESC = re.compile(r"\A\s*(?:package|final) review\b", re.I)  # `Package review …`; not when it names a fix | O(1)


def is_reviewer(agent_type: str | None, desc: str | None) -> bool:  # O(len)
    """A reviewer by type, or by a description that starts `Package review`/`Final review` and is no fixer's
    (`Final review fixes T1` is rework)."""
    return bool(REVIEWER_TYPE.search(agent_type or "")  # O(len)
                or (REVIEWER_DESC.search(desc or "") and not FIXER.search(f"{agent_type} {desc}")))
TASK_STATUS = r"\b{}\b(?:(?!\bT\d)[^\n]){{0,80}}?\b(DONE_WITH_CONCERNS|DONE|NEEDS_CONTEXT|NEEDS_DECISION|BLOCKED)\b"  # `T4: DONE. T5: …` | O(1)


def own_status(tid: str, report: str) -> str:  # O(len)
    """A batch report as one task reads it: `Status: <its own status>` first when the report gives it one on the
    task's line (`T4: DONE. T5: DONE_WITH_CONCERNS.`), else the report unchanged (its overall status)."""
    m = re.search(TASK_STATUS.format(re.escape(tid)), report or "")  # upper-case tokens only, as LEAD: `could not be done` is none | O(len)
    return f"Status: {m.group(1).upper()}\n{report}" if m else report  # O(len)


def split_batch(tids: list[str], tok: dict[str, int], calls: int, start: float, end: float, text: str, reports: list[str]) -> list[dict[str, Any]]:  # O(k * (len(text) + reports))
    """One build per task of a segment, in order. A batch (k tasks) gives each 1/k of the tokens and tool calls (the
    remainder to the first ones, so sums stay exact), the i-th slice of its time window and its own status
    (`own_status`)."""
    k = len(tids)  # O(1)
    if k == 1:  # O(1)
        return [{"tid": tids[0], "tok": tok, "calls": calls, "start": start, "end": end, "text": text, "reports": reports}]  # O(1)
    return [{"tid": tid, "tok": {key: v // k + (1 if i < v % k else 0) for key, v in tok.items()},  # O(k * (len + reports))
             "calls": calls // k + (1 if i < calls % k else 0),
             "start": start + (end - start) * i / k, "end": start + (end - start) * (i + 1) / k,
             "text": own_status(tid, text), "reports": [own_status(tid, r) for r in reports]} for i, tid in enumerate(tids)]


def family(model: object) -> str | None:  # O(1)
    m = str(model or "").lower()  # O(1)
    return next((f for f in FAMILIES if f in m), None)  # O(1)


def fam_key(model: object) -> str:  # O(1)
    """Pricing key: a known family, else `unknown:<model id>` for a model the table does not know, else sonnet (no model)."""
    return family(model) or (f"unknown:{model}" if model else "sonnet")  # O(1)


def price_for(prices: dict[str, tuple[float, ...]], fam: str) -> tuple[float, ...]:  # O(F)
    """Price of a fam_key: an unknown model takes the known family with the highest input price (first one on a tie)."""
    if fam in prices:  # O(1)
        return prices[fam]  # O(1)
    if fam.startswith("unknown:"):  # O(1)
        return max((prices[f] for f in FAMILIES if f in prices), key=lambda p: p[0])  # O(F)
    return prices["sonnet"]  # O(1)


def load_prices(path: str | Path | None = None) -> dict[str, tuple[float, ...]]:  # O(file)
    cfg = json.loads(Path(path or CONFIG_DIR / "models.json").read_text(encoding="utf-8"))  # O(file)
    per = float(cfg.get("per_tokens") or 1_000_000)  # O(1)
    mult = cfg.get("cache_write_multipliers") or {}  # O(1)
    out: dict[str, tuple[float, ...]] = {}  # O(1)
    for name, m in (cfg.get("models") or {}).items():  # O(models)
        w5 = m.get("cache_write_5m", m["input"] * mult.get("5m", 1.25))  # O(1)
        w1 = m.get("cache_write_1h", m["input"] * mult.get("1h", 2.0))  # O(1)
        out[name] = tuple(float(x) / per for x in (m["input"], m["output"], w5, w1, m["cache_read"]))  # O(1)
    return out  # O(1)


def cost_of(tok: Mapping[str, float], price: tuple[float, ...]) -> float:  # O(1)
    pi, po, w5, w1, pr = price  # O(1)
    return (tok["input"] * pi + tok["output"] * po + tok["cache_write_5m"] * w5 + tok["cache_write_1h"] * w1  # O(1)
            + tok["cache_read"] * pr)


def _ts(e: dict[str, Any]) -> float | None:  # O(1)
    s = e.get("timestamp")  # O(1)
    try:  # O(1)
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() if isinstance(s, str) else None  # O(1)
    except ValueError:  # O(1)
        return None  # O(1)


def compaction(e: dict[str, Any]) -> dict[str, Any] | None:  # O(1)
    """One `compact_boundary` transcript entry (#844) as {t, pre_tokens, trigger}, else None. pre_tokens is
    `compactMetadata.preTokens` when an int >= 0 (not a bool), else 0; trigger is `compactMetadata.trigger` when a str."""
    if e.get("type") != "system" or e.get("subtype") != "compact_boundary":  # O(1)
        return None  # O(1)
    md = e.get("compactMetadata")  # O(1)
    md = md if isinstance(md, dict) else {}  # O(1)
    p, tr = md.get("preTokens"), md.get("trigger")  # O(1)
    return {"t": _ts(e), "pre_tokens": p if isinstance(p, int) and not isinstance(p, bool) and p >= 0 else 0,  # O(1)
            "trigger": tr if isinstance(tr, str) else None}


def _empty() -> dict[str, Any]:  # O(1)
    return {"input": 0, "output": 0, "cache_read": 0, "cache_write_5m": 0, "cache_write_1h": 0}  # O(1)


def _text_of(content: str | list[Any] | None) -> str:  # O(content)
    if isinstance(content, str):  # O(1)
        return content  # O(1)
    return " ".join(str(b.get("text") or "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text")  # O(content)


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:  # O(bytes)
    out = []  # O(1)
    try:  # O(1)
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()  # O(bytes)
    except OSError:  # O(1)
        return out  # O(1)
    for ln in lines:  # O(lines)
        try:  # O(1)
            e = json.loads(ln)  # O(w)
        except ValueError:  # O(1)
            continue  # O(1)
        if isinstance(e, dict):  # O(1)
            out.append(e)  # O(1)
    return out  # O(1)


def _segment(tids: list[str], t: float | None, **flags: object) -> dict[str, Any]:  # O(1)
    return {"tids": tids, "tok": _empty(), "calls": set(), "first": t, "last": t, "model": "", "text": "", "reports": [], **flags}  # O(1)


def transcript_segments(path: str | Path, tasks_hint: list[str], tid: re.Pattern[str] = TID) -> list[dict[str, Any]]:  # O(bytes of one transcript)
    """[{tids, tokens, tool_calls, first, last, model, text, reports}] split at user messages that hand over a task
    (`handover`): a message whose tasks are all in the current segment's continues it; a batch gives one segment with
    several tids. The prime (work before the first handover, on tasks_hint[0] until then) takes the first tasks handed
    over. A relevance poll opens a segment with none and pauses the one before it: a handover of that one's tasks
    resumes it. reports: the segment's SubagentHandback messages in order; text is the last of them, else the last
    assistant text. Output tokens are the message's own count (the maximum seen per message id)."""
    segs: list[dict[str, Any]] = []  # O(1)
    cur = None  # O(1)
    seen: dict[str, dict[str, Any]] = {}  # message id -> its segment record | O(1)
    for e in read_jsonl(path):  # O(entries)
        msg = e.get("message") or {}  # O(1)
        t = _ts(e)  # O(1)
        content = msg.get("content")  # O(1)
        if e.get("type") == "user" and not any(isinstance(b, dict) and b.get("type") == "tool_result"  # O(content)
                                                for b in (content if isinstance(content, list) else [])):
            ids = handover(_text_of(msg.get("content")), tid)  # O(400)
            base = cur.get("prev") if cur is not None and cur.get("poll") else cur  # a poll pauses the segment before it | O(1)
            if ids == []:  # a relevance poll: its own segment, no task's | O(1)
                if not (cur is not None and cur.get("poll")):  # O(1)
                    cur = _segment([], t, poll=True, prev=cur)  # O(1)
                    segs.append(cur)  # O(1)
            elif ids and base is not None and base.get("prime"):  # the prime takes the first tasks handed over | O(1)
                base["tids"], base["prime"], cur = ids, False, base  # O(1)
            elif ids and base is not None and set(ids) <= set(base["tids"]):  # the same task(s): continue | O(ids)
                cur = base  # O(1)
            elif ids:  # O(1)
                cur = _segment(ids, t)  # O(1)
                segs.append(cur)  # O(1)
        if e.get("type") != "assistant":  # O(1)
            continue  # O(1)
        if cur is None:  # work before any task message (the prime): the first task handed over takes it | O(1)
            cur = _segment(tasks_hint[:1], t, prime=True)  # O(1)
            segs.append(cur)  # O(1)
        mid = msg.get("id") or f"anon{len(seen)}"  # O(1)
        u = msg.get("usage") or {}  # O(1)
        cc = u.get("cache_creation") or {}  # O(1)
        w1, w5 = cc.get("ephemeral_1h_input_tokens"), cc.get("ephemeral_5m_input_tokens")  # O(1)
        if w1 is None and w5 is None:  # O(1)
            w5, w1 = u.get("cache_creation_input_tokens") or 0, 0  # O(1)
        rec: dict[str, Any] = {"input": u.get("input_tokens") or 0, "output": u.get("output_tokens") or 0,  # O(1)
               "cache_read": u.get("cache_read_input_tokens") or 0, "cache_write_5m": w5 or 0, "cache_write_1h": w1 or 0}
        prev = seen.get(mid)  # O(1)
        if prev is not None:
            prev["chars"] += msg_chars(msg)  # O(content)  # a repeated message id (streamed snapshots): keep the largest | O(1)
            for k, v in rec.items():  # O(5)
                if v > prev["rec"][k]:  # O(1)
                    prev["seg"]["tok"][k] += v - prev["rec"][k]  # O(1)
                    prev["rec"][k] = v  # O(1)
        else:  # O(1)
            seen[mid] = {"rec": dict(rec), "seg": cur, "chars": msg_chars(msg)}  # O(content)
            for k, v in rec.items():  # O(5)
                cur["tok"][k] += v  # O(1)
        for b in msg.get("content") or []:  # O(content)
            if isinstance(b, dict) and b.get("type") == "tool_use":  # O(1)
                cid = b.get("id") or f"{mid}:{len(cur['calls'])}"  # O(1)
                report = (b.get("input") or {}).get("message") if b.get("name") == HANDBACK else None  # O(1)
                if isinstance(report, str) and cid not in cur["calls"]:  # a repeated snapshot delivers once | O(1)
                    cur["reports"].append(report)  # O(1)
                cur["calls"].add(cid)  # O(1)
        tx = _text_of(msg.get("content"))  # O(content)
        if tx:  # O(1)
            cur["text"] = tx  # O(1)
        cur["model"] = msg.get("model") or cur["model"]  # O(1)
        if t is not None:  # O(1)
            cur["first"] = cur["first"] if cur["first"] is not None else t  # O(1)
            cur["last"] = t  # O(1)
    for v in seen.values():  # top up each message's output tokens from its text length | O(messages)
        est = int(v["chars"] / CHARS_PER_TOKEN)  # O(1)
        if est > v["rec"]["output"]:  # O(1)
            v["seg"]["tok"]["output"] += est - v["rec"]["output"]  # O(1)
    for sg in segs:  # the delivered report beats any text written after it | O(segments)
        if sg["reports"]:  # O(1)
            sg["text"] = sg["reports"][-1]  # O(1)
    return segs  # O(1)


def agent_records(sl_dir: Path, known: Iterable[str] | None = None) -> list[dict[str, Any]]:  # O(M + B)
    """One record per agent: launch/stop joined, its transcript segments."""
    tid = id_re(known)  # O(k)
    launches: dict[str, dict[str, Any]] = {}  # O(1)
    stops: dict[str, list[Any]] = {}  # O(1)
    mirrored = [e for f in sorted(Path(sl_dir).glob("remote/*/metrics.jsonl")) for e in read_jsonl(f)]  # stop records mirrored from remote machines | O(M)
    for e in [*read_jsonl(sl_dir / "metrics.jsonl"), *mirrored]:  # O(M)
        aid = e.get("agent_id")  # O(1)
        if not aid:  # O(1)
            continue  # O(1)
        if e.get("ev") == "launch":  # O(1)
            launches.setdefault(aid, e)  # O(1)
        elif e.get("ev") == "stop":  # O(1)
            stops.setdefault(aid, []).append(e)  # O(1)
    pool: dict[str, list[Any]] = {}  # O(1)
    try:  # O(1)
        for ag in json.loads((sl_dir / "pool.json").read_text(encoding="utf-8")).get("agents", []):  # O(a)
            pool[str(ag.get("id"))] = [t for t in ag.get("tasks") or [] if isinstance(t, str)]  # O(tasks)
    except (OSError, ValueError, AttributeError):  # O(1)
        pass  # O(1)
    out = []  # O(1)
    for aid in sorted(set(launches) | set(stops)):  # O(A)
        if aid not in launches and not any(s.get("type") for s in stops.get(aid, [])):  # O(stops) sidecar stop without a launch or type
            continue  # O(1)
        la, sts = launches.get(aid, {}), stops.get(aid, [])  # O(1)
        desc = la.get("desc") or ""  # O(1)
        hint = pool.get(aid) or ([found.group(1)] if (found := tid.search(desc)) else [])  # O(1)
        segs = []  # O(1)
        for s in sts:  # O(stops)
            if s.get("transcript"):  # O(1)
                segs = transcript_segments(s["transcript"], hint, tid)  # O(B)
                break  # O(1)
        out.append({"agent": aid, "type": la.get("type") or (sts[0].get("type") if sts else ""), "model": la.get("model") or "",
                    "desc": desc, "start_ms": la.get("t"), "stop_ms": max((s.get("t") or 0 for s in sts), default=None) if sts else None,
                    "last": (sts[-1].get("last") or "") if sts else "", "segments": segs, "hint": hint, "complete": bool(sts),
                    "first_abs": min((x["first"] for x in segs if x["first"] is not None), default=None)})  # O(1)
    return out  # O(A)


def session_transcript(sl_dir: Path) -> str | None:  # O(M)
    """The coordinator's (main session) transcript: a `session_transcript`/`transcript_path` key on any metrics line, else
    derived from an agent transcript path `<dir>/<session>/subagents/agent-X.jsonl` -> `<dir>/<session>.jsonl`."""
    lines = read_jsonl(sl_dir / "metrics.jsonl")  # O(M)
    for e in lines:  # O(M)
        for k in ("session_transcript", "transcript_path"):  # O(1)
            if e.get(k) and Path(e[k]).is_file():  # O(1)
                return str(e[k])  # O(1)
    for e in lines:  # O(M)
        pp = Path(e.get("transcript") or "")  # O(1)
        if pp.parent.name == "subagents":  # O(1)
            main = pp.parent.parent.with_suffix(".jsonl")  # O(1)
            if main.is_file():  # O(1)
                return str(main)  # O(1)
    return None  # O(1)


DISPATCH_TOOLS = ("Agent", "Task")  # the tool calls that launch a subagent (capture-agent-launch's matcher) | O(1)


def run_start(agents: Iterable[dict[str, Any]]) -> float | None:  # O(A)
    """Epoch seconds of the earliest evidence of a run agent: its launch hook or its transcript's first message (the
    hook can be logged late, never early); None before any agent ran. The capture hooks log only during a run."""
    ts: list[float] = [x for a in agents for x in (a.get("first_abs"), (a["start_ms"] / 1000.0) if a.get("start_ms") else None) if x]  # O(A)
    return min(ts) if ts else None  # O(A)


def _coordinator_line(msgs: list[dict[str, Any]], prices: dict[str, tuple[float, ...]]) -> dict[str, Any]:  # O(turns log turns)
    """Turns, tokens, cost by model, context median and peak (input + cache read + cache write per message) and the
    first-to-last message time of the given coordinator messages."""
    tok, by_model, ctx = _empty(), {}, []  # O(1)
    for rec in msgs:  # O(turns)
        fam = fam_key(rec["model"])  # O(1)
        t5 = {k: rec[k] for k in tok}  # O(5)
        for k in tok:  # O(5)
            tok[k] += t5[k]  # O(1)
        by_model[fam] = by_model.get(fam, 0.0) + cost_of(t5, price_for(prices, fam))  # O(1)
        ctx.append(rec["input"] + rec["cache_read"] + rec["cache_write_5m"] + rec["cache_write_1h"])  # O(1)
    ctx.sort()  # O(turns log turns)
    times = [t for rec in msgs for t in (rec["first"], rec["last"]) if t is not None]  # O(turns)
    return {"turns": len(msgs), "tokens": {"in": tok["input"], "out": tok["output"], "cache_read": tok["cache_read"],  # O(1)
                                           "cache_write": tok["cache_write_5m"] + tok["cache_write_1h"]},
            "cost_usd": round(sum(by_model.values()), 6), "cost_by_model": {k: round(v, 6) for k, v in sorted(by_model.items())},
            "context_peak": ctx[-1] if ctx else 0, "context_median": ctx[len(ctx) // 2] if ctx else 0,
            "duration_s": round(max(times) - min(times), 1) if times else None}


def coordinator_record(sl_dir: str | Path, prices: dict[str, tuple[float, ...]] | None = None, agents: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:  # O(main transcript + M + B), O(main + A) given agents
    """The coordinator as one line: usage per assistant message (deduplicated by message id), turns, context peak and
    median, cost by model and duration of the run alone, from the first dispatch (the last Agent/Task call at or before
    `run_start`) to the transcript's end (`finish` writes the report); `session` holds turns, cost and duration of the
    whole transcript, design and planning included (plus compactions and pre_tokens of `compact_boundary` entries, #844;
    the run scope also has compaction_tokens). scope: "run", or "session" before any agent ran (then both agree).
    agents: agent_records(sl_dir), when the caller has them."""
    sl_dir = Path(sl_dir)  # O(1)
    path = session_transcript(sl_dir)  # O(M)
    if not path:  # O(1)
        return None  # O(1)
    prices = prices or load_prices()  # O(file)
    seen: dict[str, dict[str, Any]] = {}  # O(1)
    comps: list[dict[str, Any]] = []  # O(1)
    cuuids: set[object] = set()  # O(1)
    for e in read_jsonl(path):  # O(entries)
        c = None if e.get("isSidechain") else compaction(e)  # O(1)
        if c is not None:  # O(1)
            if e.get("uuid") is None or e["uuid"] not in cuuids:  # a repeated uuid counts once | O(1)
                comps.append(c)  # O(1)
                cuuids.add(e.get("uuid"))  # O(1)
            continue  # O(1)
        if e.get("isSidechain") or e.get("type") != "assistant":  # subagent entries are counted per agent | O(1)
            continue  # O(1)
        msg = e.get("message") or {}  # O(1)
        u = msg.get("usage") or {}  # O(1)
        t = _ts(e)  # O(1)
        mid = msg.get("id") or f"anon{len(seen)}"  # O(1)
        cc = u.get("cache_creation") or {}  # O(1)
        w1, w5 = cc.get("ephemeral_1h_input_tokens"), cc.get("ephemeral_5m_input_tokens")  # O(1)
        if w1 is None and w5 is None:  # O(1)
            w5, w1 = u.get("cache_creation_input_tokens") or 0, 0  # O(1)
        rec: dict[str, Any] = {"input": u.get("input_tokens") or 0, "output": u.get("output_tokens") or 0,  # O(1)
               "cache_read": u.get("cache_read_input_tokens") or 0, "cache_write_5m": w5 or 0, "cache_write_1h": w1 or 0,
               "model": msg.get("model") or "", "first": t, "last": t, "dispatch": None}
        if any(isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in DISPATCH_TOOLS  # O(content)
               for b in msg.get("content") or []):
            rec["dispatch"] = t  # O(1)
        old = seen.get(mid)  # O(1)
        if old is None:  # O(1)
            rec["chars"] = msg_chars(msg)  # O(content)
            seen[mid] = rec  # O(1)
        else:
            old["chars"] += msg_chars(msg)  # O(content)  # a repeated snapshot: keep the largest of each counter | O(1)
            for k in ("input", "output", "cache_read", "cache_write_5m", "cache_write_1h"):  # O(5)
                old[k] = max(old[k], rec[k])  # O(1)
            old["model"] = rec["model"] or old["model"]  # O(1)
            if t is not None:  # O(1)
                old["first"] = t if old["first"] is None else min(old["first"], t)  # O(1)
                old["last"] = t if old["last"] is None else max(old["last"], t)  # O(1)
            old["dispatch"] = old["dispatch"] if old["dispatch"] is not None else rec["dispatch"]  # O(1)
    msgs = list(seen.values())  # O(turns)
    for rec in msgs:  # O(turns)
        rec["output"] = max(rec["output"], int(rec["chars"] / CHARS_PER_TOKEN))  # O(1)
    start = run_start(agents if agents is not None else agent_records(sl_dir))  # O(A), O(M + B) without agents
    if start is not None:  # O(1)
        start = max((r["dispatch"] for r in msgs if r["dispatch"] is not None and r["dispatch"] <= start), default=start)  # O(turns)
    run = [r for r in msgs if start is not None and r["last"] is not None and r["last"] >= start]  # O(turns)
    whole = _coordinator_line(msgs, prices)  # O(turns log turns)
    out = _coordinator_line(run, prices) if start is not None else dict(whole)  # O(turns log turns)
    mine = [c["pre_tokens"] for c in comps if start is None or (c["t"] is not None and c["t"] >= start)]  # O(comps)
    out.update({"scope": "run" if start is not None else "session", "run_start": start,  # O(1)
                "compactions": len(mine), "pre_tokens": max(mine, default=0), "compaction_tokens": mine,
                "session": {**{k: whole[k] for k in ("turns", "cost_usd", "duration_s")}, "compactions": len(comps),
                            "pre_tokens": max((c["pre_tokens"] for c in comps), default=0)},
                "transcript": path})
    return out  # O(1)


def _thinking_chars(msg: dict[str, Any]) -> int:  # O(content)
    return sum(len(b.get("thinking") or "") for b in msg.get("content") or [] if isinstance(b, dict))  # O(content)


def session_usage(path: str | Path, since: float | None = None, until: float | None = None, kind: Callable[[list[Any]], str] | None = None, prices: dict[str, tuple[float, ...]] | None = None, sidechain: bool = False) -> dict[str, Any]:  # O(entries + turns)
    """One session transcript as tokens {input, cache_read, cache_write (5 m + 1 h), output, thinking}, cost, turns,
    model (the family with most turns), first/last timestamp and wall_s. A message id counts once (the largest of each
    counter over its streamed snapshots; output tops up from content length); thinking is
    `output_tokens_details.thinking_tokens` when the transcript has it, else thinking characters / 3.5 (part of output).
    since/until (epoch seconds, inclusive) keep a message whose first timestamp is inside. Entries with `isSidechain` are
    skipped unless sidechain. `compact_boundary` entries (#844, same window rule, a repeated uuid once) give
    compactions (count), pre_tokens (largest, 0 without) and compaction_tokens (each one's, transcript order).
    kind(blocks) -> label groups turns into kinds {label: {turns, cost_usd}} from the
    message's merged content blocks. A missing or unreadable file gives the empty result."""
    prices = prices or load_prices()  # O(file)
    seen: dict[str, dict[str, Any]] = {}  # O(1)
    comps: list[int] = []  # O(1)
    cuuids: set[object] = set()  # O(1)
    for e in read_jsonl(path):  # O(entries)
        c = None if e.get("isSidechain") and not sidechain else compaction(e)  # O(1)
        if c is not None:  # O(1)
            ct, windowed = c["t"], since is not None or until is not None  # O(1)
            ok = (not windowed) if ct is None else not ((since is not None and ct < since) or (until is not None and ct > until))  # O(1)
            if ok and (e.get("uuid") is None or e["uuid"] not in cuuids):  # a repeated uuid counts once | O(1)
                comps.append(c["pre_tokens"])  # O(1)
                cuuids.add(e.get("uuid"))  # O(1)
            continue  # O(1)
        if e.get("type") != "assistant" or (e.get("isSidechain") and not sidechain):  # O(1)
            continue  # O(1)
        msg = e.get("message") or {}  # O(1)
        u = msg.get("usage") or {}  # O(1)
        t = _ts(e)  # O(1)
        mid = msg.get("id") or f"anon{len(seen)}"  # O(1)
        cc = u.get("cache_creation") or {}  # O(1)
        w1, w5 = cc.get("ephemeral_1h_input_tokens"), cc.get("ephemeral_5m_input_tokens")  # O(1)
        if w1 is None and w5 is None:  # O(1)
            w5, w1 = u.get("cache_creation_input_tokens") or 0, 0  # O(1)
        det = (u.get("output_tokens_details") or {}).get("thinking_tokens")  # O(1)
        rec: dict[str, Any] = {"input": u.get("input_tokens") or 0, "output": u.get("output_tokens") or 0,  # O(1)
               "cache_read": u.get("cache_read_input_tokens") or 0, "cache_write": (w5 or 0) + (w1 or 0),
               "w1h": w1 or 0, "thinking": det if isinstance(det, int) else 0, "has_det": isinstance(det, int),
               "model": msg.get("model") or "", "first": t, "last": t, "chars": msg_chars(msg),
               "tchars": _thinking_chars(msg), "blocks": list(msg.get("content") or [])}
        old = seen.get(mid)  # O(1)
        if old is None:  # O(1)
            seen[mid] = rec  # O(1)
            continue  # O(1)
        old["chars"] += rec["chars"]  # a repeated snapshot: keep the largest of each counter | O(1)
        old["tchars"] += rec["tchars"]  # O(1)
        old["blocks"] += rec["blocks"]  # O(content)
        for k in ("input", "output", "cache_read", "cache_write", "w1h", "thinking"):  # O(6)
            old[k] = max(old[k], rec[k])  # O(1)
        old["has_det"] = old["has_det"] or rec["has_det"]  # O(1)
        old["model"] = rec["model"] or old["model"]  # O(1)
        if t is not None:  # O(1)
            old["first"] = t if old["first"] is None else min(old["first"], t)  # O(1)
            old["last"] = t if old["last"] is None else max(old["last"], t)  # O(1)
    tok = {"input": 0, "cache_read": 0, "cache_write": 0, "output": 0, "thinking": 0}  # O(1)
    cost, turns, firsts, lasts = 0.0, 0, [], []  # O(1)
    fams: dict[str, int] = {}  # O(1)
    kinds: dict[str, dict[str, Any]] = {}  # O(1)
    for r in seen.values():  # O(turns)
        f = r["first"]  # O(1)
        if f is None and (since is not None or until is not None):  # no timestamp: only an unwindowed read counts it, so windows never double count | O(1)
            continue  # O(1)
        if f is not None and ((since is not None and f < since) or (until is not None and f > until)):  # O(1)
            continue  # O(1)
        out = max(r["output"], int(r["chars"] / CHARS_PER_TOKEN))  # O(1)
        think = r["thinking"] if r["has_det"] else int(r["tchars"] / CHARS_PER_TOKEN)  # O(1)
        fam = fam_key(r["model"])  # O(1)
        c = cost_of({"input": r["input"], "output": out, "cache_write_5m": r["cache_write"] - r["w1h"], "cache_write_1h": r["w1h"],  # O(1)
                     "cache_read": r["cache_read"]}, price_for(prices, fam))
        for k, v in (("input", r["input"]), ("cache_read", r["cache_read"]), ("cache_write", r["cache_write"]),  # O(5)
                     ("output", out), ("thinking", think)):
            tok[k] += v  # O(1)
        cost += c  # O(1)
        turns += 1  # O(1)
        fams[fam] = fams.get(fam, 0) + 1  # O(1)
        if r["first"] is not None:  # O(1)
            firsts.append(r["first"])  # O(1)
        if r["last"] is not None:  # O(1)
            lasts.append(r["last"])  # O(1)
        if kind is not None:  # O(1)
            k = kind(r["blocks"])  # O(content)
            slot = kinds.setdefault(k, {"turns": 0, "cost_usd": 0.0})  # O(1)
            slot["turns"] += 1  # O(1)
            slot["cost_usd"] += c  # O(1)
    first, last = (min(firsts) if firsts else None), (max(lasts) if lasts else None)  # O(turns)
    return {"turns": turns, "tokens": tok, "cost_usd": round(cost, 6),  # O(kinds log kinds)
            "model": min(fams, key=lambda f: (-fams[f], f)) if fams else None, "first": first, "last": last,
            "wall_s": round(last - first, 1) if first is not None and last is not None else None,
            "compactions": len(comps), "pre_tokens": max(comps, default=0), "compaction_tokens": comps,
            "kinds": {k: {"turns": v["turns"], "cost_usd": round(v["cost_usd"], 6)} for k, v in sorted(kinds.items())}}


def agents_cost(sl_dir: str | Path, prices: dict[str, tuple[float, ...]] | None = None) -> float:  # O(M + B)
    """Cost of every agent segment in metrics.jsonl, including ones not mapped to a plan task."""
    prices = prices or load_prices()  # O(file)
    return sum(cost_of(s["tok"], price_for(prices, family(s["model"]) or family(a["type"]) or fam_key(s["model"])))  # O(segments)
               for a in agent_records(Path(sl_dir)) for s in a["segments"])  # O(M + B)


def reconcile(sl_dir: str | Path, stream_log: str | Path, prices: dict[str, tuple[float, ...]] | None = None) -> dict[str, Any]:  # O(M + B + log)
    """The whole session (coordinator session + agents) from the transcripts against the stream-json log's cumulative
    total_cost_usd, which covers the whole session too; coordinator_usd is the run alone."""
    truth = None  # O(1)
    for e in read_jsonl(stream_log):  # O(log)
        if isinstance(e.get("total_cost_usd"), (int, float)):  # O(1)
            truth = float(e["total_cost_usd"])  # the last (cumulative) value wins | O(1)
    co = coordinator_record(sl_dir, prices)  # O(M + B)
    ag = round(agents_cost(sl_dir, prices), 6)  # O(M + B)
    mine = round((co["session"]["cost_usd"] if co else 0.0) + ag, 6)  # O(1)
    diff = None if truth is None else round(mine - truth, 6)  # O(1)
    return {"metrics_usd": mine, "coordinator_usd": co["cost_usd"] if co else None,  # O(1)
            "coordinator_session_usd": co["session"]["cost_usd"] if co else None, "agents_usd": ag,
            "stream_usd": truth, "diff_usd": diff, "diff_pct": None if diff is None or not truth else round(100.0 * diff / truth, 2),
            "higher": None if diff is None else ("metrics" if diff > 0 else "stream" if diff < 0 else "equal")}


def task_records(sl_dir: str | Path, plan_path: str | Path | None = None, prices: dict[str, tuple[float, ...]] | None = None) -> list[dict[str, Any]]:  # O(M + B + n*(n + e))
    sl_dir = Path(sl_dir)  # O(1)
    prices = prices or load_prices()  # O(file)
    plan = None  # O(1)
    if plan_path:  # O(1)
        sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
        import plan_tools as pt  # O(1)
        plan = pt.Plan.load(str(plan_path))  # O(L)
    agents = agent_records(sl_dir, {t.id for t in plan.tasks} if plan else None)  # O(M + B)
    recs: dict[str, dict[str, Any]] = {}  # O(1)

    def rec(tid: str) -> dict[str, Any]:  # O(1)
        return recs.setdefault(tid, {"task": tid, "builds": [], "fixes": []})  # O(1)

    for a in agents:  # O(A)
        if is_reviewer(a["type"], a["desc"]):  # neither a build nor rework; its cost stays in agents_cost | O(1)
            continue  # O(1)
        fixer = bool(FIXER.search(a["type"] + " " + a["desc"]))  # O(1)
        segs: list[dict[str, Any]] = a["segments"]  # O(1)
        if not segs:  # no transcript: one segment from launch and stop times | O(1)
            tid = a["hint"][0] if a["hint"] else None  # O(1)
            if tid:  # O(1)
                st = (a["start_ms"] or 0) / 1000.0  # O(1)
                en = (a["stop_ms"] or a["start_ms"] or 0) / 1000.0  # O(1)
                segs = [{"tids": [tid], "tok": _empty(), "calls": set(), "first": st, "last": en, "model": a["model"], "text": a["last"], "reports": []}]  # O(1)
        for i, s in enumerate(segs):  # O(segments)
            if not s["tids"]:  # O(1)
                continue  # O(1)
            fam = family(s["model"]) or family(a["model"]) or family(a["type"]) or fam_key(s["model"] or a["model"])  # O(1)
            # the transcript's own first and last message times; the hook times (launch can be logged after the
            # agent started, even after its stop) only when the transcript has none | O(1)
            st = s["first"] if s["first"] is not None else (a["start_ms"] or 0) / 1000.0  # O(1)
            en = s["last"] if s["last"] is not None else (a["stop_ms"] or a["start_ms"] or 0) / 1000.0  # O(1)
            en = max(en, st)  # never a negative duration | O(1)
            text = s["text"] or (a["last"] if i == len(segs) - 1 else "")  # O(1)
            for b in split_batch(s["tids"], s["tok"], len(s["calls"]), st, en, text, s.get("reports") or []):  # O(k)
                (rec(b.pop("tid"))["fixes" if fixer else "builds"]).append(
                    {"agent": a["agent"], "type": a["type"], "fam": fam, "complete": a["complete"], **b})  # O(1)
    starts = [b["start"] for x in recs.values() for b in x["builds"] + x["fixes"]]  # O(n)
    t0 = min(starts) if starts else 0.0  # run time zero = the earliest agent start | O(n)
    incidents = read_jsonl(sl_dir / "incidents.jsonl")  # O(I)
    fix_notes = [p.read_text(encoding="utf-8", errors="replace") for p in sorted((sl_dir / "fixes").glob("*.md"))] if (sl_dir / "fixes").is_dir() else []  # O(notes)
    from_plan = {t.id: t for t in plan.tasks} if plan else {}  # O(n)
    out = []  # O(1)
    for tid in sorted(recs, key=lambda x: [int(n) for n in re.findall(r"\d+", x)]):  # O(n log n)
        r = recs[tid]  # O(1)
        builds, fixes = r["builds"], r["fixes"]  # O(1)
        tok = _empty()  # O(1)
        cost = 0.0  # O(1)
        for b in builds:  # O(builds)
            for k in tok:  # O(5)
                tok[k] += b["tok"][k]  # O(1)
            cost += cost_of(b["tok"], price_for(prices, b["fam"]))  # O(1)
        builds.sort(key=lambda b: (b["start"], b["end"]))  # the final build is the latest by time, not by agent id | O(b log b)
        last = builds[-1] if builds else None  # O(1)
        status = status_of(last["text"]) if last else None  # O(1)
        earlier = [st for b in builds for x in b["reports"] for st in [status_of(x)] if st]  # O(reports)
        earlier = earlier[:-1] if last and last["reports"] and status_of(last["reports"][-1]) else earlier  # O(1)
        retried = any(st not in ("DONE", "DONE_WITH_CONCERNS") for st in earlier)  # a BLOCKED or NEEDS_CONTEXT report before the last | O(reports)
        rw_s = sum(f["end"] - f["start"] for f in fixes)  # O(fixes)
        rw_c = sum(cost_of(f["tok"], price_for(prices, f["fam"])) for f in fixes)  # O(fixes)
        misses = [i for i in incidents if re.search(rf"kind-miss\s+{tid}\b", str(i.get("context", "")))]  # O(I)
        notes = [n for n in fix_notes if re.search(rf"\bF-{tid}-\d+|\b{tid}\b", n)]  # O(notes)
        reworked = bool(fixes or misses or notes)  # O(1)
        task = from_plan.get(tid)  # O(1)
        feats = task.explicit_features if task else {}  # O(k*s)
        row: dict[str, Any] = {"task": tid, "kind": feats.get("kind", "design"), "components": feats.get("components"), "loc": feats.get("loc"),  # O(1)
               "tests": feats.get("tests"), "model": (last["fam"] if last else None), "agent": last["agent"] if last else None,
               "agent_type": last["type"] if last else None, "agent_model_used": last["fam"] if last else None,
               "dispatches": len(builds), "start_s": round(min(b["start"] for b in builds) - t0, 1) if builds else None,
               "end_s": round(max(b["end"] for b in builds) - t0, 1) if builds else None,
               "duration_s": round(sum(b["end"] - b["start"] for b in builds), 1) if builds else None,
               "tokens": {"in": tok["input"], "out": tok["output"], "cache_read": tok["cache_read"],
                          "cache_write": tok["cache_write_5m"] + tok["cache_write_1h"], "cache_write_5m": tok["cache_write_5m"],
                          "cache_write_1h": tok["cache_write_1h"]},
               "cost_usd": round(cost, 6), "tool_calls": sum(b["calls"] for b in builds), "status": status,
               "complete": bool(last and last["complete"]), "rework_dispatches": len(fixes), "kind_miss_incidents": len(misses),
               "fix_notes": len(notes), "rework_s": round(rw_s, 1), "rework_cost": round(rw_c, 6)}
        if last is None or status is None:  # O(1)
            row["first_time_pass"] = None  # O(1)
        else:  # O(1)
            row["first_time_pass"] = status in ("DONE", "DONE_WITH_CONCERNS") and not (RED.search(last["text"]) and status != "DONE") and not reworked and not retried  # O(1)
        row["done_s"] = round(max([row["end_s"] or 0.0] + [f["end"] - t0 for f in fixes]), 1) if builds else None  # O(fixes)
        out.append(row)  # O(1)
    timing(out, plan)  # O(n*(n + e))
    return out  # O(1)


def timing(rows: list[dict[str, Any]], plan: pt.Plan | None) -> None:  # O(n*(n + e))
    """slack_s, start_lag_s and on_critical_path from the actual start and finish times (as bench/taskmetrics.py)."""
    graph = {}  # O(1)
    if plan is not None:  # O(1)
        import plan_tools as pt  # O(1)
        try:  # O(1)
            graph = pt.parse_taskgraph(plan)  # O(L)
        except Exception:  # noqa: BLE001 | O(1)
            graph = {}  # O(1)
    known = {r["task"]: r for r in rows if r["start_s"] is not None and r["done_s"] is not None}  # O(n)
    deps = {t: [d for d in graph.get(t, []) if d in known] for t in known}  # O(n + e)
    succ: dict[str, list[Any]] = {t: [] for t in known}  # O(n)
    for t, ds in deps.items():  # O(n)
        for d in ds:  # O(deg)
            succ[d].append(t)  # O(1)
    end = max((r["done_s"] for r in known.values()), default=0.0)  # O(n)
    for t, r in known.items():  # O(n)
        r["start_lag_s"] = round(max(0.0, r["start_s"] - max(known[d]["done_s"] for d in deps[t])), 1) if deps[t] else None  # O(deg)
    for t, r in known.items():  # O(n)
        gaps = [known[s]["start_s"] - r["done_s"] - (known[s]["start_lag_s"] or 0.0) for s in succ[t]]  # O(deg)
        r["slack_s"] = round(max(0.0, min(gaps) if gaps else end - r["done_s"]), 1)  # O(deg)
        r["on_critical_path"] = False  # O(1)
    todo = [t for t in known if known[t]["done_s"] >= end - 1.0]  # O(n)
    while todo:  # O(n)
        cur = todo.pop()  # O(1)
        if known[cur]["on_critical_path"]:  # O(1)
            continue  # O(1)
        known[cur]["on_critical_path"] = True  # O(1)
        if deps[cur]:  # O(1)
            top = max(known[d]["done_s"] for d in deps[cur])  # O(deg)
            todo += [d for d in deps[cur] if known[d]["done_s"] >= top - 1.0]  # O(deg)
    for r in rows:  # O(n)
        if r["task"] not in known:  # O(1)
            r.update({"start_lag_s": None, "slack_s": None, "on_critical_path": None})  # O(1)


def main(argv: list[str] | None = None) -> int:  # O(M + B)
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])  # O(1)
    ap.add_argument("--dir", default=None, help="the .superlite folder itself (not the project root; default: the state folder)")  # O(1)
    ap.add_argument("--plan")  # O(1)
    ap.add_argument("--task")  # O(1)
    ap.add_argument("--json", action="store_true")  # O(1)
    ap.add_argument("--all", action="store_true", help="with --json: {coordinator, tasks} instead of the task list")  # O(1)
    ap.add_argument("--reconcile", metavar="STREAM_LOG", help="compare coordinator + agents against the stream log total_cost_usd")  # O(1)
    a = ap.parse_args(argv)  # O(1)
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
    import state  # O(1)
    a.dir = a.dir or str(state.default_dir())  # O(d)
    if isinstance(sys.stdout, io.TextIOWrapper):  # O(1)
        sys.stdout.reconfigure(encoding="utf-8")  # O(1)
    if a.reconcile:  # O(1)
        print(json.dumps(reconcile(a.dir, a.reconcile), indent=1))  # O(1)
        return 0  # O(1)
    if not (Path(a.dir) / "metrics.jsonl").is_file():  # O(1)
        print(f"metrics: no metrics.jsonl in {a.dir} (--dir is the .superlite folder itself)", file=sys.stderr)  # O(1)
    rows = task_records(a.dir, a.plan)  # O(M + B)
    if a.task:  # O(1)
        rows = [r for r in rows if r["task"] == a.task]  # O(n)
    co = coordinator_record(a.dir)  # O(B)
    if a.json:  # O(1)
        print(json.dumps({"coordinator": co, "tasks": rows} if a.all else rows, indent=1))  # O(n)
    else:  # O(1)
        if co:  # O(1)
            print(f"coordinator {co['turns']} turns ${co['cost_usd']:.3f} context median {co['context_median']} peak {co['context_peak']}"  # O(1)
                  + (f" (session ${co['session']['cost_usd']:.3f}, {co['session']['turns']} turns)" if co["scope"] == "run" else ""))
        for r in rows:  # O(n)
            print(f"{r['task']} {r['model'] or '?'} {r['duration_s']}s ${r['cost_usd']:.3f} tools={r['tool_calls']} "
                  f"status={r['status']} first_time_pass={r['first_time_pass']}")  # O(1)
        if not rows:  # O(1)
            print("metrics: no task records (no .superlite/metrics.jsonl or no agent mapped to a task)")  # O(1)
    return 0  # O(1)


if __name__ == "__main__":  # O(1)
    sys.exit(main())  # O(1)
