"""Capability benchmark stream collector: nodes, calls per message id, init fields, tool counts, redundant-call and stall
flags from one stream-json text. A stream never reports final `output` or thinking counts, so both stay None (spike S5). Stdlib only."""
from __future__ import annotations
from dataclasses import replace
from datetime import datetime
from typing import Any
import hashlib
import json

from tools.bench.bench_record import Call, NodeRecord
from tools.bench.bench_usage import parse_usage_lines

STALL_TOOL_S = 600  # seconds one tool call may take before it counts as a stall
STALL_API_S = 300  # seconds between a tool result and the next API call
_RESET = {"Edit", "Write", "NotebookEdit", "Bash"}  # a call that may change files empties the redundancy window
_AGENT = {"Agent", "Task"}


def _ts(e: dict[str, Any]) -> float | None:
    s = e.get("timestamp")
    if not isinstance(s, str):
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _text(c: object) -> str:
    """Text of a tool result `content`: a string or a list of text blocks."""
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "".join(str(x.get("text", "")) for x in c if isinstance(x, dict))
    return ""


def _rows(text: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for line in text.splitlines():
        try:
            e = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(e, dict):
            out.append(e)
    return out


def _blocks(e: dict[str, Any]) -> list[dict[str, Any]]:
    msg = e.get("message")
    c = msg.get("content") if isinstance(msg, dict) else None
    return [b for b in c if isinstance(b, dict)] if isinstance(c, list) else []


def collect_stream(text: str) -> tuple[list[NodeRecord], dict[str, Call], dict[str, Any]]:
    """Nodes without usage, usage per message id with its node, and the init fields (plugins, model, session_id, cwd)."""
    rows = _rows(text)
    init: dict[str, Any] = {"plugins": [], "model": None, "session_id": None, "cwd": None}
    for e in rows:
        if e.get("type") == "system" and e.get("subtype") == "init":
            init.update({k: e.get(k, init[k]) for k in init})
            break
    root = str(init["session_id"] or "root")
    cwd = str(init["cwd"] or "")
    nodes: dict[str, NodeRecord] = {root: NodeRecord(root, None, 0, "root", "headless", init["model"])}
    mids: dict[str, list[str]] = {root: []}  # message ids per node, in order
    call_node: dict[str, tuple[str, int]] = {}  # message id -> (node, seq)
    span: dict[str, list[float]] = {}  # node -> [first, last] timestamp
    prev: dict[str, tuple[float, str | None]] = {}  # node -> (timestamp, tool id of the result just seen)
    tools: dict[str, tuple[str, str, str, float | None]] = {}  # tool id -> (node, name, key, timestamp)
    window: dict[str, set[tuple[str, str]]] = {}  # node -> (call key, result hash) seen since the last reset
    result: dict[str, Any] | None = None

    def node_of(e: dict[str, Any]) -> str:
        p = e.get("parent_tool_use_id")
        if not p:
            return root
        p = str(p)
        if p not in nodes:  # an unknown parent becomes a child of the root
            nodes[p], mids[p] = NodeRecord(p, root, 1, "general-purpose", "agent", None), []
        return p

    for e in rows:
        kind = e.get("type")
        if kind == "result":
            result = e
            continue
        if kind not in ("assistant", "user"):
            continue
        n, t = node_of(e), _ts(e)
        if t is not None:
            span.setdefault(n, [t, t])[1] = t
        if kind == "assistant":
            raw = e.get("message")
            msg: dict[str, Any] = raw if isinstance(raw, dict) else {}
            mid = msg.get("id")
            if mid is not None and str(mid) not in call_node:
                mids[n].append(str(mid))
                call_node[str(mid)] = (n, len(mids[n]) - 1)
                p = prev.get(n)
                if t is not None and p and p[1] and t - p[0] > STALL_API_S:
                    nodes[n].stalls.append(p[1])
                nodes[n].model = nodes[n].model or msg.get("model")
            prev[n] = (t if t is not None else prev.get(n, (0.0, None))[0], None)
            for b in _blocks(e):
                if b.get("type") != "tool_use" or str(b.get("id")) in tools:
                    continue
                tid, name, inp = str(b.get("id")), str(b.get("name", "")), b.get("input")
                inp = inp if isinstance(inp, dict) else {}
                key = json.dumps(inp, sort_keys=True).replace(cwd + "/", "") if cwd else json.dumps(inp, sort_keys=True)
                tools[tid] = (n, name, name + "\0" + key, t)
                nodes[n].tool_calls += 1
                if name in _RESET:
                    window[n] = set()
                if name in _AGENT:
                    child = NodeRecord(tid, n, nodes[n].depth + 1, str(inp.get("subagent_type") or "general-purpose"), "agent",
                                       inp.get("model") if isinstance(inp.get("model"), str) else None)
                    child.handoff_in_chars = len(str(inp.get("prompt", "")))
                    child.sent = None if t is None else round(t * 1000)
                    nodes.setdefault(tid, child)  # a nested child may already exist from its events
                    mids.setdefault(tid, [])
        else:
            for b in _blocks(e):
                if b.get("type") != "tool_result" or str(b.get("tool_use_id")) not in tools:
                    continue
                tid, err, body = str(b["tool_use_id"]), bool(b.get("is_error")), _text(b.get("content"))
                owner, name, key, started = tools[tid]
                prev[n] = (t if t is not None else 0.0, tid)
                if err:
                    nodes[owner].tool_errors += 1
                if t is not None and started is not None and t - started > STALL_TOOL_S:
                    nodes[owner].stalls.append(tid)
                if name in _AGENT and tid in nodes:
                    nodes[tid].reply_chars = len(body)
                    nodes[tid].status = "failed" if err else "done"
                    nodes[tid].stopped = None if t is None else round(t * 1000)
                elif name not in _RESET:
                    sig = (key, hashlib.sha256(body.encode()).hexdigest())
                    seen = window.setdefault(owner, set())
                    if sig in seen:
                        nodes[owner].redundant_calls.append(tid)
                    seen.add(sig)
    for nid, node in nodes.items():
        node.api_calls = node.turns = len(mids.get(nid, []))
        if nid in span:
            node.sent = node.sent if node.sent is not None else round(span[nid][0] * 1000)
            node.stopped = node.stopped if node.stopped is not None else round(span[nid][1] * 1000)
    top = nodes[root]
    if result is None:
        top.status = "crashed"
    else:
        nt = result.get("num_turns")
        top.turns = nt if isinstance(nt, int) and not isinstance(nt, bool) else top.turns
        top.status = "failed" if result.get("is_error") else "done"
    calls = {mid: Call(call_node[mid][0], call_node[mid][1], replace(u, output=None, reasoning=None))
             for mid, u in parse_usage_lines(text).items() if mid in call_node}
    return list(nodes.values()), calls, init
