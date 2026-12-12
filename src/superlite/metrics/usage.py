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
fix_notes, first_time_pass, done_s, start_lag_s, slack_s, on_critical_path. `--json --all` returns {coordinator, tasks,
critical_chain_s, critical_chain}: the longest dependency path over the plan's tasks by summed duration_s (gaps between
tasks left out; a task without dependencies is a chain of its own; equal totals: the path met first in plan id order),
null with no plan, a taskgraph that does not parse or a planned task without a duration. Offline, stdlib only; one parse of each file, well under a second for a normal run.
"""
from __future__ import annotations
import argparse
import io
import json
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from superlite.core.harness import PLUGIN_ROOT
from superlite.core.jsonfile import read_jsonl
from superlite.metrics.kinds import _ts

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping
    from superlite.core import plan as core_plan

CONFIG_DIR = PLUGIN_ROOT / "skills" / "subagent-driven-development" / "config"
FAMILIES = ("fable", "mythos", "haiku", "sonnet", "opus")
T_ID = r"T\d+[a-z]?"


def id_re(known: Iterable[str] | None = None) -> re.Pattern[str]:
    """Pattern for task ids: `T<n>` always, plus each id in `known` (the plan's own: D1, P2, UI3a); group 1 is the whole id."""
    extra = sorted({k for k in known or () if not re.fullmatch(T_ID, k)}, key=lambda k: (-len(k), k))  # longest first
    return re.compile(r"\b(" + "|".join([T_ID] + [re.escape(k) for k in extra]) + r")\b")


TID = id_re()
STATUS = re.compile(r"\bStatus:\s*\**\s*(DONE_WITH_CONCERNS|DONE|NEEDS_CONTEXT|NEEDS_DECISION|BLOCKED)\b", re.I)
RED = re.compile(r"\b(?:tests?|suite)\b[^\n]{0,40}\b(?:red|failing|failed)\b|\b\d+\s+failed\b", re.I)
LEAD = re.compile(r"\A\s*[^\n]{0,80}?\b(DONE_WITH_CONCERNS|DONE|NEEDS_CONTEXT|NEEDS_DECISION|BLOCKED)\b")  # unlabelled first line: `T4 gallery: DONE`
HANDBACK = "SubagentHandback"  # Claude Code delivers a subagent's report as this tool call's input.message, not as text
CHARS_PER_TOKEN = 3.5  # output_tokens in a transcript is an early snapshot of a streamed message; text length bounds it below
CUE = re.compile(r"(?:^[\s#>*_-]*|[.!?;]\s+)(?:(tasks|batch)|task|next)\b", re.I)  # at a line or sentence start; group 1: a batch
POLL = re.compile(r"\bRelevance\s+0-10\s+for\b", re.I)  # dispatch's relevance poll: names a task it does not hand over


def handover(text: str | None, tid: re.Pattern[str] = TID) -> list[str] | None:
    """Task ids (`tid` matches them: `T<n>` or the plan's own) a user message hands over, in order, read from its first line that names a Tn (first 400 characters).
    A cue counts at the start of the line or of a sentence: every id after `Tasks`/`Batch` (a batch; ids in a `(…)`
    aside or possessive `T4's` are dependencies, not members), else the first id after `Task`/`Next` (`T1 recorded.
    Next: Task T2` -> T2); no cue: the line's first id (`T6 retry: … task T9` -> T6). [] for a relevance poll; None
    when no Tn is named."""
    head = (text or "")[:400]
    if POLL.search(head):
        return []
    for line in head.splitlines():
        ids = tid.findall(line)
        if not ids:
            continue
        for c in CUE.finditer(line):
            rest = re.sub(r"\([^)]*\)", " ", line[c.end():]) if c.group(1) else line[c.end():]  # a batch: no (…) asides
            after = [m.group(1) for m in tid.finditer(rest) if not c.group(1) or not rest.startswith(("'s", "’s"), m.end())]  # nor T4's
            if after:
                return list(dict.fromkeys(x for x in (after if c.group(1) else after[:1])))
        return [ids[0]]
    return None


def status_of(text: str | None) -> str | None:
    """`Status: X` anywhere, else an upper-case status token on the first line (about a quarter of real reports)."""
    m = STATUS.search(text or "") or LEAD.search(text or "")
    return str(m.group(1)).upper() if m else None


def msg_chars(msg: dict[str, Any]) -> int:
    """Characters the message produced: text, thinking and tool-call input (one message id spans several entries)."""
    n = 0
    for b in msg.get("content") or []:
        if not isinstance(b, dict):
            continue
        n += len(b.get("text") or "") + len(b.get("thinking") or "")
        if b.get("type") == "tool_use":
            n += len(json.dumps(b.get("input") or {}))
    return n


FIXER = re.compile(r"fixer|\bfix(?:es|ed)?\b|F-T\d+-\d+|re-?dispatch|rework", re.I)
REVIEWER_TYPE = re.compile(r"reviewer\Z", re.I)  # superlite:package-reviewer, superlite:final-reviewer
REVIEWER_DESC = re.compile(r"\A\s*(?:package|final) review\b", re.I)  # `Package review …`; not when it names a fix


def is_reviewer(agent_type: str | None, desc: str | None) -> bool:
    """A reviewer by type, or by a description that starts `Package review`/`Final review` and is no fixer's
    (`Final review fixes T1` is rework)."""
    return bool(REVIEWER_TYPE.search(agent_type or "")
                or (REVIEWER_DESC.search(desc or "") and not FIXER.search(f"{agent_type} {desc}")))
TASK_STATUS = r"\b{}\b(?:(?!\bT\d)[^\n]){{0,80}}?\b(DONE_WITH_CONCERNS|DONE|NEEDS_CONTEXT|NEEDS_DECISION|BLOCKED)\b"  # `T4: DONE. T5: …`


def own_status(tid: str, report: str) -> str:
    """A batch report as one task reads it: `Status: <its own status>` first when the report gives it one on the
    task's line (`T4: DONE. T5: DONE_WITH_CONCERNS.`), else the report unchanged (its overall status)."""
    m = re.search(TASK_STATUS.format(re.escape(tid)), report or "")  # upper-case tokens only, as LEAD: `could not be done` is none
    return f"Status: {m.group(1).upper()}\n{report}" if m else report


def split_batch(tids: list[str], tok: dict[str, int], calls: int, start: float, end: float, text: str, reports: list[str]) -> list[dict[str, Any]]:
    """One build per task of a segment, in order. A batch (k tasks) gives each 1/k of the tokens and tool calls (the
    remainder to the first ones, so sums stay exact), the i-th slice of its time window and its own status
    (`own_status`)."""
    k = len(tids)
    if k == 1:
        return [{"tid": tids[0], "tok": tok, "calls": calls, "start": start, "end": end, "text": text, "reports": reports}]
    return [{"tid": tid, "tok": {key: v // k + (1 if i < v % k else 0) for key, v in tok.items()},
             "calls": calls // k + (1 if i < calls % k else 0),
             "start": start + (end - start) * i / k, "end": start + (end - start) * (i + 1) / k,
             "text": own_status(tid, text), "reports": [own_status(tid, r) for r in reports]} for i, tid in enumerate(tids)]


def family(model: object) -> str | None:
    m = str(model or "").lower()
    return next((f for f in FAMILIES if f in m), None)


def fam_key(model: object) -> str:
    """Pricing key: a known family, else `unknown:<model id>` for a model the table does not know, else sonnet (no model)."""
    return family(model) or (f"unknown:{model}" if model else "sonnet")


def price_for(prices: dict[str, tuple[float, ...]], fam: str) -> tuple[float, ...]:
    """Price of a fam_key: an unknown model takes the known family with the highest input price (first one on a tie)."""
    if fam in prices:
        return prices[fam]
    if fam.startswith("unknown:"):
        return max((prices[f] for f in FAMILIES if f in prices), key=lambda p: p[0])
    return prices["sonnet"]


def load_prices(path: str | Path | None = None) -> dict[str, tuple[float, ...]]:
    cfg = json.loads(Path(path or CONFIG_DIR / "models.json").read_text(encoding="utf-8"))
    per = float(cfg.get("per_tokens") or 1_000_000)
    mult = cfg.get("cache_write_multipliers") or {}
    out: dict[str, tuple[float, ...]] = {}
    for name, m in (cfg.get("models") or {}).items():
        w5 = m.get("cache_write_5m", m["input"] * mult.get("5m", 1.25))
        w1 = m.get("cache_write_1h", m["input"] * mult.get("1h", 2.0))
        out[name] = tuple(float(x) / per for x in (m["input"], m["output"], w5, w1, m["cache_read"]))
    return out


def cost_of(tok: Mapping[str, float], price: tuple[float, ...]) -> float:
    pi, po, w5, w1, pr = price
    return (tok["input"] * pi + tok["output"] * po + tok["cache_write_5m"] * w5 + tok["cache_write_1h"] * w1
            + tok["cache_read"] * pr)


def usage_tokens(u: Mapping[str, Any]) -> tuple[Any, ...]:  # the counts as the transcript has them (JSON numbers)
    """(input, output, cache read, cache write 5m, cache write 1h) tokens of one assistant message's `usage`; a message
    without the `cache_creation` split counts its cache writes as 5m."""
    cc = u.get("cache_creation") or {}
    w1, w5 = cc.get("ephemeral_1h_input_tokens"), cc.get("ephemeral_5m_input_tokens")
    if w1 is None and w5 is None:
        w5, w1 = u.get("cache_creation_input_tokens") or 0, 0
    return u.get("input_tokens") or 0, u.get("output_tokens") or 0, u.get("cache_read_input_tokens") or 0, w5 or 0, w1 or 0


def _keep_largest(old: dict[str, Any], rec: Mapping[str, Any], keys: Iterable[str], t: float | None) -> None:
    """Fold a repeated snapshot `rec` of one message into `old`: the largest of each counter in keys, rec's model when
    it names one, first and last widened to t."""
    for k in keys:
        old[k] = max(old[k], rec[k])
    old["model"] = rec["model"] or old["model"]
    if t is not None:
        old["first"] = t if old["first"] is None else min(old["first"], t)
        old["last"] = t if old["last"] is None else max(old["last"], t)


def compaction(e: dict[str, Any]) -> dict[str, Any] | None:
    """One `compact_boundary` transcript entry (#844) as {t, pre_tokens, trigger}, else None. pre_tokens is
    `compactMetadata.preTokens` when an int >= 0 (not a bool), else 0; trigger is `compactMetadata.trigger` when a str."""
    if e.get("type") != "system" or e.get("subtype") != "compact_boundary":
        return None
    md = e.get("compactMetadata")
    md = md if isinstance(md, dict) else {}
    p, tr = md.get("preTokens"), md.get("trigger")
    return {"t": _ts(e), "pre_tokens": p if isinstance(p, int) and not isinstance(p, bool) and p >= 0 else 0,
            "trigger": tr if isinstance(tr, str) else None}


def _empty() -> dict[str, Any]:
    return {"input": 0, "output": 0, "cache_read": 0, "cache_write_5m": 0, "cache_write_1h": 0}


def _text_of(content: str | list[Any] | None) -> str:
    if isinstance(content, str):
        return content
    return " ".join(str(b.get("text") or "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text")


def _segment(tids: list[str], t: float | None, **flags: object) -> dict[str, Any]:
    return {"tids": tids, "tok": _empty(), "calls": set(), "first": t, "last": t, "model": "", "text": "", "reports": [], **flags}


def transcript_segments(path: str | Path, tasks_hint: list[str], tid: re.Pattern[str] = TID) -> list[dict[str, Any]]:
    """[{tids, tokens, tool_calls, first, last, model, text, reports}] split at user messages that hand over a task
    (`handover`): a message whose tasks are all in the current segment's continues it; a batch gives one segment with
    several tids. The prime (work before the first handover, on tasks_hint[0] until then) takes the first tasks handed
    over. A relevance poll opens a segment with none and pauses the one before it: a handover of that one's tasks
    resumes it. reports: the segment's SubagentHandback messages in order; text is the last of them, else the last
    assistant text. Output tokens are the message's own count (the maximum seen per message id)."""
    segs: list[dict[str, Any]] = []
    cur = None
    seen: dict[str, dict[str, Any]] = {}  # message id -> its segment record
    for e in read_jsonl(path):
        msg = e.get("message") or {}
        t = _ts(e)
        content = msg.get("content")
        if e.get("type") == "user" and not any(isinstance(b, dict) and b.get("type") == "tool_result"
                                                for b in (content if isinstance(content, list) else [])):
            ids = handover(_text_of(msg.get("content")), tid)
            base = cur.get("prev") if cur is not None and cur.get("poll") else cur  # a poll pauses the segment before it
            if ids == []:  # a relevance poll: its own segment, no task's
                if not (cur is not None and cur.get("poll")):
                    cur = _segment([], t, poll=True, prev=cur)
                    segs.append(cur)
            elif ids and base is not None and base.get("prime"):  # the prime takes the first tasks handed over
                base["tids"], base["prime"], cur = ids, False, base
            elif ids and base is not None and set(ids) <= set(base["tids"]):  # the same task(s): continue
                cur = base
            elif ids:
                cur = _segment(ids, t)
                segs.append(cur)
        if e.get("type") != "assistant":
            continue
        if cur is None:  # work before any task message (the prime): the first task handed over takes it
            cur = _segment(tasks_hint[:1], t, prime=True)
            segs.append(cur)
        mid = msg.get("id") or f"anon{len(seen)}"
        u = msg.get("usage") or {}
        inp, out, read, w5, w1 = usage_tokens(u)
        rec: dict[str, Any] = {"input": inp, "output": out, "cache_read": read, "cache_write_5m": w5, "cache_write_1h": w1}
        prev = seen.get(mid)
        if prev is not None:
            prev["chars"] += msg_chars(msg)  # # a repeated message id (streamed snapshots): keep the largest
            for k, v in rec.items():
                if v > prev["rec"][k]:
                    prev["seg"]["tok"][k] += v - prev["rec"][k]
                    prev["rec"][k] = v
        else:
            seen[mid] = {"rec": dict(rec), "seg": cur, "chars": msg_chars(msg)}
            for k, v in rec.items():
                cur["tok"][k] += v
        for b in msg.get("content") or []:
            if isinstance(b, dict) and b.get("type") == "tool_use":
                cid = b.get("id") or f"{mid}:{len(cur['calls'])}"
                report = (b.get("input") or {}).get("message") if b.get("name") == HANDBACK else None
                if isinstance(report, str) and cid not in cur["calls"]:  # a repeated snapshot delivers once
                    cur["reports"].append(report)
                cur["calls"].add(cid)
        tx = _text_of(msg.get("content"))
        if tx:
            cur["text"] = tx
        cur["model"] = msg.get("model") or cur["model"]
        if t is not None:
            cur["first"] = cur["first"] if cur["first"] is not None else t
            cur["last"] = t
    for v in seen.values():  # top up each message's output tokens from its text length
        est = int(v["chars"] / CHARS_PER_TOKEN)
        if est > v["rec"]["output"]:
            v["seg"]["tok"]["output"] += est - v["rec"]["output"]
    for sg in segs:  # the delivered report beats any text written after it
        if sg["reports"]:
            sg["text"] = sg["reports"][-1]
    return segs


def agent_records(sl_dir: Path, known: Iterable[str] | None = None) -> list[dict[str, Any]]:
    """One record per agent: launch/stop joined, its transcript segments."""
    tid = id_re(known)
    launches: dict[str, dict[str, Any]] = {}
    stops: dict[str, list[Any]] = {}
    mirrored = [e for f in sorted(Path(sl_dir).glob("remote/*/metrics.jsonl")) for e in read_jsonl(f)]  # stop records mirrored from remote machines
    for e in [*read_jsonl(sl_dir / "metrics.jsonl"), *mirrored]:
        aid = e.get("agent_id")
        if not aid:
            continue
        if e.get("ev") == "launch":
            launches.setdefault(aid, e)
        elif e.get("ev") == "stop":
            stops.setdefault(aid, []).append(e)
    pool: dict[str, list[Any]] = {}
    try:
        for ag in json.loads((sl_dir / "pool.json").read_text(encoding="utf-8")).get("agents", []):
            pool[str(ag.get("id"))] = [t for t in ag.get("tasks") or [] if isinstance(t, str)]
    except (OSError, ValueError, AttributeError):
        pass
    out = []
    for aid in sorted(set(launches) | set(stops)):
        if aid not in launches and not any(s.get("type") for s in stops.get(aid, [])):  # sidecar stop without a launch or type
            continue
        la, sts = launches.get(aid, {}), stops.get(aid, [])
        desc = la.get("desc") or ""
        hint = pool.get(aid) or ([found.group(1)] if (found := tid.search(desc)) else [])
        segs = []
        for s in sts:
            if s.get("transcript"):
                segs = transcript_segments(s["transcript"], hint, tid)
                break
        out.append({"agent": aid, "type": la.get("type") or (sts[0].get("type") if sts else ""), "model": la.get("model") or "",
                    "desc": desc, "start_ms": la.get("t"), "stop_ms": max((s.get("t") or 0 for s in sts), default=None) if sts else None,
                    "last": (sts[-1].get("last") or "") if sts else "", "segments": segs, "hint": hint, "complete": bool(sts),
                    "first_abs": min((x["first"] for x in segs if x["first"] is not None), default=None)})
    return out


def session_transcript(sl_dir: Path) -> str | None:
    """The coordinator's (main session) transcript: a `session_transcript`/`transcript_path` key on any metrics line, else
    derived from an agent transcript path `<dir>/<session>/subagents/agent-X.jsonl` -> `<dir>/<session>.jsonl`."""
    lines = read_jsonl(sl_dir / "metrics.jsonl")
    for e in lines:
        for k in ("session_transcript", "transcript_path"):
            if e.get(k) and Path(e[k]).is_file():
                return str(e[k])
    for e in lines:
        pp = Path(e.get("transcript") or "")
        if pp.parent.name == "subagents":
            main = pp.parent.parent.with_suffix(".jsonl")
            if main.is_file():
                return str(main)
    return None


DISPATCH_TOOLS = ("Agent", "Task")  # the tool calls that launch a subagent (capture-agent-launch's matcher)


def run_start(agents: Iterable[dict[str, Any]]) -> float | None:
    """Epoch seconds of the earliest evidence of a run agent: its launch hook or its transcript's first message (the
    hook can be logged late, never early); None before any agent ran. The capture hooks log only during a run."""
    ts: list[float] = [x for a in agents for x in (a.get("first_abs"), (a["start_ms"] / 1000.0) if a.get("start_ms") else None) if x]
    return min(ts) if ts else None


def _coordinator_line(msgs: list[dict[str, Any]], prices: dict[str, tuple[float, ...]]) -> dict[str, Any]:
    """Turns, tokens, cost by model, context median and peak (input + cache read + cache write per message) and the
    first-to-last message time of the given coordinator messages."""
    tok, by_model, ctx = _empty(), {}, []
    for rec in msgs:
        fam = fam_key(rec["model"])
        t5 = {k: rec[k] for k in tok}
        for k in tok:
            tok[k] += t5[k]
        by_model[fam] = by_model.get(fam, 0.0) + cost_of(t5, price_for(prices, fam))
        ctx.append(rec["input"] + rec["cache_read"] + rec["cache_write_5m"] + rec["cache_write_1h"])
    ctx.sort()
    times = [t for rec in msgs for t in (rec["first"], rec["last"]) if t is not None]
    return {"turns": len(msgs), "tokens": {"in": tok["input"], "out": tok["output"], "cache_read": tok["cache_read"],
                                           "cache_write": tok["cache_write_5m"] + tok["cache_write_1h"]},
            "cost_usd": round(sum(by_model.values()), 6), "cost_by_model": {k: round(v, 6) for k, v in sorted(by_model.items())},
            "context_peak": ctx[-1] if ctx else 0, "context_median": ctx[len(ctx) // 2] if ctx else 0,
            "duration_s": round(max(times) - min(times), 1) if times else None}


def coordinator_record(sl_dir: str | Path, prices: dict[str, tuple[float, ...]] | None = None, agents: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:  # given agents
    """The coordinator as one line: usage per assistant message (deduplicated by message id), turns, context peak and
    median, cost by model and duration of the run alone, from the first dispatch (the last Agent/Task call at or before
    `run_start`) to the transcript's end (`finish` writes the report); `session` holds turns, cost and duration of the
    whole transcript, design and planning included (plus compactions and pre_tokens of `compact_boundary` entries, #844;
    the run scope also has compaction_tokens). scope: "run", or "session" before any agent ran (then both agree).
    agents: agent_records(sl_dir), when the caller has them."""
    sl_dir = Path(sl_dir)
    path = session_transcript(sl_dir)
    if not path:
        return None
    prices = prices or load_prices()
    seen: dict[str, dict[str, Any]] = {}
    comps: list[dict[str, Any]] = []
    cuuids: set[object] = set()
    for e in read_jsonl(path):
        c = None if e.get("isSidechain") else compaction(e)
        if c is not None:
            if e.get("uuid") is None or e["uuid"] not in cuuids:  # a repeated uuid counts once
                comps.append(c)
                cuuids.add(e.get("uuid"))
            continue
        if e.get("isSidechain") or e.get("type") != "assistant":  # subagent entries are counted per agent
            continue
        msg = e.get("message") or {}
        u = msg.get("usage") or {}
        t = _ts(e)
        mid = msg.get("id") or f"anon{len(seen)}"
        inp, out, read, w5, w1 = usage_tokens(u)
        rec: dict[str, Any] = {"input": inp, "output": out, "cache_read": read, "cache_write_5m": w5, "cache_write_1h": w1,
               "model": msg.get("model") or "", "first": t, "last": t, "dispatch": None}
        if any(isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in DISPATCH_TOOLS
               for b in msg.get("content") or []):
            rec["dispatch"] = t
        old = seen.get(mid)
        if old is None:
            rec["chars"] = msg_chars(msg)
            seen[mid] = rec
        else:
            old["chars"] += msg_chars(msg)  # # a repeated snapshot: keep the largest of each counter
            _keep_largest(old, rec, ("input", "output", "cache_read", "cache_write_5m", "cache_write_1h"), t)
            old["dispatch"] = old["dispatch"] if old["dispatch"] is not None else rec["dispatch"]
    msgs = list(seen.values())
    for rec in msgs:
        rec["output"] = max(rec["output"], int(rec["chars"] / CHARS_PER_TOKEN))
    start = run_start(agents if agents is not None else agent_records(sl_dir))  # without agents
    if start is not None:
        start = max((r["dispatch"] for r in msgs if r["dispatch"] is not None and r["dispatch"] <= start), default=start)
    run = [r for r in msgs if start is not None and r["last"] is not None and r["last"] >= start]
    whole = _coordinator_line(msgs, prices)
    out = _coordinator_line(run, prices) if start is not None else dict(whole)
    mine = [c["pre_tokens"] for c in comps if start is None or (c["t"] is not None and c["t"] >= start)]
    out.update({"scope": "run" if start is not None else "session", "run_start": start,
                "compactions": len(mine), "pre_tokens": max(mine, default=0), "compaction_tokens": mine,
                "session": {**{k: whole[k] for k in ("turns", "cost_usd", "duration_s")}, "compactions": len(comps),
                            "pre_tokens": max((c["pre_tokens"] for c in comps), default=0)},
                "transcript": path})
    return out


def _thinking_chars(msg: dict[str, Any]) -> int:
    return sum(len(b.get("thinking") or "") for b in msg.get("content") or [] if isinstance(b, dict))


def session_usage(path: str | Path, since: float | None = None, until: float | None = None, kind: Callable[[list[Any]], str] | None = None, prices: dict[str, tuple[float, ...]] | None = None, sidechain: bool = False) -> dict[str, Any]:
    """One session transcript as tokens {input, cache_read, cache_write (5 m + 1 h), output, thinking}, cost, turns,
    model (the family with most turns), first/last timestamp and wall_s. A message id counts once (the largest of each
    counter over its streamed snapshots; output tops up from content length); thinking is
    `output_tokens_details.thinking_tokens` when the transcript has it, else thinking characters / 3.5 (part of output).
    since/until (epoch seconds, inclusive) keep a message whose first timestamp is inside. Entries with `isSidechain` are
    skipped unless sidechain. `compact_boundary` entries (#844, same window rule, a repeated uuid once) give
    compactions (count), pre_tokens (largest, 0 without) and compaction_tokens (each one's, transcript order).
    kind(blocks) -> label groups turns into kinds {label: {turns, cost_usd}} from the
    message's merged content blocks. A missing or unreadable file gives the empty result."""
    prices = prices or load_prices()
    seen: dict[str, dict[str, Any]] = {}
    comps: list[int] = []
    cuuids: set[object] = set()
    for e in read_jsonl(path):
        c = None if e.get("isSidechain") and not sidechain else compaction(e)
        if c is not None:
            ct, windowed = c["t"], since is not None or until is not None
            ok = (not windowed) if ct is None else not ((since is not None and ct < since) or (until is not None and ct > until))
            if ok and (e.get("uuid") is None or e["uuid"] not in cuuids):  # a repeated uuid counts once
                comps.append(c["pre_tokens"])
                cuuids.add(e.get("uuid"))
            continue
        if e.get("type") != "assistant" or (e.get("isSidechain") and not sidechain):
            continue
        msg = e.get("message") or {}
        u = msg.get("usage") or {}
        t = _ts(e)
        mid = msg.get("id") or f"anon{len(seen)}"
        inp, out, read, w5, w1 = usage_tokens(u)
        det = (u.get("output_tokens_details") or {}).get("thinking_tokens")
        rec: dict[str, Any] = {"input": inp, "output": out, "cache_read": read, "cache_write": w5 + w1,
               "w1h": w1, "thinking": det if isinstance(det, int) else 0, "has_det": isinstance(det, int),
               "model": msg.get("model") or "", "first": t, "last": t, "chars": msg_chars(msg),
               "tchars": _thinking_chars(msg), "blocks": list(msg.get("content") or [])}
        old = seen.get(mid)
        if old is None:
            seen[mid] = rec
            continue
        old["chars"] += rec["chars"]  # a repeated snapshot: keep the largest of each counter
        old["tchars"] += rec["tchars"]
        old["blocks"] += rec["blocks"]
        old["has_det"] = old["has_det"] or rec["has_det"]
        _keep_largest(old, rec, ("input", "output", "cache_read", "cache_write", "w1h", "thinking"), t)
    tok = {"input": 0, "cache_read": 0, "cache_write": 0, "output": 0, "thinking": 0}
    cost, turns, firsts, lasts = 0.0, 0, [], []
    fams: dict[str, int] = {}
    kinds: dict[str, dict[str, Any]] = {}
    for r in seen.values():
        f = r["first"]
        if f is None and (since is not None or until is not None):  # no timestamp: only an unwindowed read counts it, so windows never double count
            continue
        if f is not None and ((since is not None and f < since) or (until is not None and f > until)):
            continue
        out = max(r["output"], int(r["chars"] / CHARS_PER_TOKEN))
        think = r["thinking"] if r["has_det"] else int(r["tchars"] / CHARS_PER_TOKEN)
        fam = fam_key(r["model"])
        c = cost_of({"input": r["input"], "output": out, "cache_write_5m": r["cache_write"] - r["w1h"], "cache_write_1h": r["w1h"],
                     "cache_read": r["cache_read"]}, price_for(prices, fam))
        for k, v in (("input", r["input"]), ("cache_read", r["cache_read"]), ("cache_write", r["cache_write"]),
                     ("output", out), ("thinking", think)):
            tok[k] += v
        cost += c
        turns += 1
        fams[fam] = fams.get(fam, 0) + 1
        if r["first"] is not None:
            firsts.append(r["first"])
        if r["last"] is not None:
            lasts.append(r["last"])
        if kind is not None:
            k = kind(r["blocks"])
            slot = kinds.setdefault(k, {"turns": 0, "cost_usd": 0.0})
            slot["turns"] += 1
            slot["cost_usd"] += c
    first, last = (min(firsts) if firsts else None), (max(lasts) if lasts else None)
    return {"turns": turns, "tokens": tok, "cost_usd": round(cost, 6),
            "model": min(fams, key=lambda f: (-fams[f], f)) if fams else None, "first": first, "last": last,
            "wall_s": round(last - first, 1) if first is not None and last is not None else None,
            "compactions": len(comps), "pre_tokens": max(comps, default=0), "compaction_tokens": comps,
            "kinds": {k: {"turns": v["turns"], "cost_usd": round(v["cost_usd"], 6)} for k, v in sorted(kinds.items())}}


def agents_cost(sl_dir: str | Path, prices: dict[str, tuple[float, ...]] | None = None) -> float:
    """Cost of every agent segment in metrics.jsonl, including ones not mapped to a plan task."""
    prices = prices or load_prices()
    return sum(cost_of(s["tok"], price_for(prices, family(s["model"]) or family(a["type"]) or fam_key(s["model"])))
               for a in agent_records(Path(sl_dir)) for s in a["segments"])


def reconcile(sl_dir: str | Path, stream_log: str | Path, prices: dict[str, tuple[float, ...]] | None = None) -> dict[str, Any]:
    """The whole session (coordinator session + agents) from the transcripts against the stream-json log's cumulative
    total_cost_usd, which covers the whole session too; coordinator_usd is the run alone."""
    truth = None
    for e in read_jsonl(stream_log):
        if isinstance(e.get("total_cost_usd"), (int, float)):
            truth = float(e["total_cost_usd"])  # the last (cumulative) value wins
    co = coordinator_record(sl_dir, prices)
    ag = round(agents_cost(sl_dir, prices), 6)
    mine = round((co["session"]["cost_usd"] if co else 0.0) + ag, 6)
    diff = None if truth is None else round(mine - truth, 6)
    return {"metrics_usd": mine, "coordinator_usd": co["cost_usd"] if co else None,
            "coordinator_session_usd": co["session"]["cost_usd"] if co else None, "agents_usd": ag,
            "stream_usd": truth, "diff_usd": diff, "diff_pct": None if diff is None or not truth else round(100.0 * diff / truth, 2),
            "higher": None if diff is None else ("metrics" if diff > 0 else "stream" if diff < 0 else "equal")}


def task_records(sl_dir: str | Path, plan_path: str | Path | None = None, prices: dict[str, tuple[float, ...]] | None = None) -> list[dict[str, Any]]:
    sl_dir = Path(sl_dir)
    prices = prices or load_prices()
    plan = None
    if plan_path:
        from superlite.core import plan as core_plan
        plan = core_plan.Plan.load(str(plan_path))
    agents = agent_records(sl_dir, {t.id for t in plan.tasks} if plan else None)
    recs: dict[str, dict[str, Any]] = {}

    def rec(tid: str) -> dict[str, Any]:
        return recs.setdefault(tid, {"task": tid, "builds": [], "fixes": []})

    for a in agents:
        if is_reviewer(a["type"], a["desc"]):  # neither a build nor rework; its cost stays in agents_cost
            continue
        fixer = bool(FIXER.search(a["type"] + " " + a["desc"]))
        segs: list[dict[str, Any]] = a["segments"]
        if not segs:  # no transcript: one segment from launch and stop times
            tid = a["hint"][0] if a["hint"] else None
            if tid:
                st = (a["start_ms"] or 0) / 1000.0
                en = (a["stop_ms"] or a["start_ms"] or 0) / 1000.0
                segs = [{"tids": [tid], "tok": _empty(), "calls": set(), "first": st, "last": en, "model": a["model"], "text": a["last"], "reports": []}]
        for i, s in enumerate(segs):
            if not s["tids"]:
                continue
            fam = family(s["model"]) or family(a["model"]) or family(a["type"]) or fam_key(s["model"] or a["model"])
            # the transcript's own first and last message times; the hook times (launch can be logged after the
            # agent started, even after its stop) only when the transcript has none
            st = s["first"] if s["first"] is not None else (a["start_ms"] or 0) / 1000.0
            en = s["last"] if s["last"] is not None else (a["stop_ms"] or a["start_ms"] or 0) / 1000.0
            en = max(en, st)  # never a negative duration
            text = s["text"] or (a["last"] if i == len(segs) - 1 else "")
            for b in split_batch(s["tids"], s["tok"], len(s["calls"]), st, en, text, s.get("reports") or []):
                (rec(b.pop("tid"))["fixes" if fixer else "builds"]).append(
                    {"agent": a["agent"], "type": a["type"], "fam": fam, "complete": a["complete"], **b})
    starts = [b["start"] for x in recs.values() for b in x["builds"] + x["fixes"]]
    t0 = min(starts) if starts else 0.0  # run time zero = the earliest agent start
    incidents = read_jsonl(sl_dir / "incidents.jsonl")
    fix_notes = [p.read_text(encoding="utf-8", errors="replace") for p in sorted((sl_dir / "fixes").glob("*.md"))] if (sl_dir / "fixes").is_dir() else []
    from_plan = {t.id: t for t in plan.tasks} if plan else {}
    out = []
    for tid in sorted(recs, key=lambda x: [int(n) for n in re.findall(r"\d+", x)]):
        r = recs[tid]
        builds, fixes = r["builds"], r["fixes"]
        tok = _empty()
        cost = 0.0
        for b in builds:
            for k in tok:
                tok[k] += b["tok"][k]
            cost += cost_of(b["tok"], price_for(prices, b["fam"]))
        builds.sort(key=lambda b: (b["start"], b["end"]))  # the final build is the latest by time, not by agent id
        last = builds[-1] if builds else None
        status = status_of(last["text"]) if last else None
        earlier = [st for b in builds for x in b["reports"] for st in [status_of(x)] if st]
        earlier = earlier[:-1] if last and last["reports"] and status_of(last["reports"][-1]) else earlier
        retried = any(st not in ("DONE", "DONE_WITH_CONCERNS") for st in earlier)  # a BLOCKED or NEEDS_CONTEXT report before the last
        rw_s = sum(f["end"] - f["start"] for f in fixes)
        rw_c = sum(cost_of(f["tok"], price_for(prices, f["fam"])) for f in fixes)
        misses = [i for i in incidents if re.search(rf"kind-miss\s+{tid}\b", str(i.get("context", "")))]
        notes = [n for n in fix_notes if re.search(rf"\bF-{tid}-\d+|\b{tid}\b", n)]
        reworked = bool(fixes or misses or notes)
        task = from_plan.get(tid)
        feats = task.explicit_features if task else {}
        row: dict[str, Any] = {"task": tid, "kind": feats.get("kind", "design"), "components": feats.get("components"), "loc": feats.get("loc"),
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
        if last is None or status is None:
            row["first_time_pass"] = None
        else:
            row["first_time_pass"] = status in ("DONE", "DONE_WITH_CONCERNS") and not (RED.search(last["text"]) and status != "DONE") and not reworked and not retried
        row["done_s"] = round(max([row["end_s"] or 0.0] + [f["end"] - t0 for f in fixes]), 1) if builds else None
        out.append(row)
    timing(out, plan)
    return out


def timing(rows: list[dict[str, Any]], plan: core_plan.Plan | None) -> None:
    """slack_s, start_lag_s and on_critical_path from the actual start and finish times (as bench/taskmetrics.py)."""
    graph = {}
    if plan is not None:
        from superlite.core import plan as core_plan
        try:
            graph = core_plan.parse_taskgraph(plan)
        except Exception:  # noqa: BLE001
            graph = {}
    known = {r["task"]: r for r in rows if r["start_s"] is not None and r["done_s"] is not None}
    deps = {t: [d for d in graph.get(t, []) if d in known] for t in known}
    succ: dict[str, list[Any]] = {t: [] for t in known}
    for t, ds in deps.items():
        for d in ds:
            succ[d].append(t)
    end = max((r["done_s"] for r in known.values()), default=0.0)
    for t, r in known.items():
        r["start_lag_s"] = round(max(0.0, r["start_s"] - max(known[d]["done_s"] for d in deps[t])), 1) if deps[t] else None
    for t, r in known.items():
        gaps = [known[s]["start_s"] - r["done_s"] - (known[s]["start_lag_s"] or 0.0) for s in succ[t]]
        r["slack_s"] = round(max(0.0, min(gaps) if gaps else end - r["done_s"]), 1)
        r["on_critical_path"] = False
    todo = [t for t in known if known[t]["done_s"] >= end - 1.0]
    while todo:
        cur = todo.pop()
        if known[cur]["on_critical_path"]:
            continue
        known[cur]["on_critical_path"] = True
        if deps[cur]:
            top = max(known[d]["done_s"] for d in deps[cur])
            todo += [d for d in deps[cur] if known[d]["done_s"] >= top - 1.0]
    for r in rows:
        if r["task"] not in known:
            r.update({"start_lag_s": None, "slack_s": None, "on_critical_path": None})


def critical_chain(rows: list[dict[str, Any]], plan: core_plan.Plan | None) -> dict[str, Any]:
    """{critical_chain_s, critical_chain}: one longest dependency path over the plan's tasks by summed duration_s and its task
    ids in order; a task without dependencies (all of them in a plan without a taskgraph block) starts a chain of its own;
    on equal totals the path met first in plan id order. Both None without a plan, for a taskgraph that does not parse and
    when a planned task has no duration (a partial sum would understate the chain)."""
    none: dict[str, Any] = {"critical_chain_s": None, "critical_chain": None}
    if plan is None:
        return none
    from superlite.core import plan as core_plan
    graph: dict[str, list[str]] = {}
    if core_plan.find_taskgraph_blocks(plan):  # no block: no dependencies, every task its own chain
        try:
            graph = core_plan.parse_taskgraph(plan)
        except Exception:  # noqa: BLE001 | a cycle or an unknown id: no chain rather than a wrong one
            return none
    seen = {r["task"]: r.get("duration_s") for r in rows}
    dur = {t: float(v) for t, v in seen.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
    order = sorted(plan.by_id, key=core_plan.nkey)
    if any(t not in dur for t in order):
        return none
    deps = {t: sorted(graph.get(t, []), key=core_plan.nkey) for t in order}
    best: dict[str, tuple[float, list[str]]] = {}  # task -> (longest total ending at it, its path)
    while len(best) < len(order):  # parse_taskgraph refuses a cycle, so every round settles at least one task
        settled = len(best)
        for t in order:
            if t in best or any(d not in best for d in deps[t]):
                continue
            prev: tuple[float, list[str]] = (0.0, [])
            for d in deps[t]:
                if round(best[d][0], 6) > round(prev[0], 6):  # strictly longer: the first of equal totals stays
                    prev = best[d]
            best[t] = (prev[0] + dur[t], [*prev[1], t])
        if len(best) == settled:  # a dependency outside the plan: no chain rather than a wrong one
            return none
    top: tuple[float, list[str]] = (0.0, [])
    for t in order:
        if not top[1] or round(best[t][0], 6) > round(top[0], 6):
            top = best[t]
    return {"critical_chain_s": round(top[0], 1), "critical_chain": top[1]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dir", default=None, help="the .superlite folder itself (not the project root; default: the state folder)")
    ap.add_argument("--plan")
    ap.add_argument("--task")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--all", action="store_true", help="with --json: {coordinator, tasks} instead of the task list")
    ap.add_argument("--reconcile", metavar="STREAM_LOG", help="compare coordinator + agents against the stream log total_cost_usd")
    a = ap.parse_args(argv)
    from superlite.core import state
    a.dir = a.dir or str(state.default_dir())
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    if a.reconcile:
        print(json.dumps(reconcile(a.dir, a.reconcile), indent=1))
        return 0
    if not (Path(a.dir) / "metrics.jsonl").is_file():
        print(f"metrics: no metrics.jsonl in {a.dir} (--dir is the .superlite folder itself)", file=sys.stderr)
    rows = task_records(a.dir, a.plan)
    if a.task:
        rows = [r for r in rows if r["task"] == a.task]
    co = coordinator_record(a.dir)
    if a.json:
        if a.all:
            from superlite.core import plan as core_plan
            print(json.dumps({"coordinator": co, "tasks": rows, **critical_chain(rows, core_plan.Plan.load(a.plan) if a.plan else None)}, indent=1))
        else:
            print(json.dumps(rows, indent=1))
    else:
        if co:
            print(f"coordinator {co['turns']} turns ${co['cost_usd']:.3f} context median {co['context_median']} peak {co['context_peak']}"
                  + (f" (session ${co['session']['cost_usd']:.3f}, {co['session']['turns']} turns)" if co["scope"] == "run" else ""))
        for r in rows:
            print(f"{r['task']} {r['model'] or '?'} {r['duration_s']}s ${r['cost_usd']:.3f} tools={r['tool_calls']} "
                  f"status={r['status']} first_time_pass={r['first_time_pass']}")
        if not rows:
            print("metrics: no task records (no .superlite/metrics.jsonl or no agent mapped to a task)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
