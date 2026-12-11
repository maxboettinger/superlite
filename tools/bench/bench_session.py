"""Session transcript collector: finds a headless root's transcript by session id and reads it and its in-process
subagent files into nodes and per-message-id calls. Stdlib only."""
from __future__ import annotations
from pathlib import Path
from typing import Any
import json

from tools.bench import bench_usage
from superlite.fleet import io as fleet_io
from tools.bench.bench_record import Call, NodeRecord


def find_transcript(session_id: str, work: Path, config_dir: str | None) -> Path | None:
    """The root's transcript under the config folder it ran on (default folder when config_dir is None), or None."""
    launch: dict[str, Any] = {"cwd": str(work)}
    if config_dir is not None:
        launch["env"] = {"CLAUDE_CONFIG_DIR": config_dir}
    return fleet_io.session_transcript({"session": session_id, "launch": launch})


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _scan(text: str) -> tuple[str | None, dict[str, None], set[str]]:
    """(model of the first line that names one, message ids in first-seen order, tool_use ids the file holds)."""
    model: str | None = None
    order: dict[str, None] = {}
    uses: set[str] = set()
    for raw in text.splitlines():
        try:
            row = json.loads(raw)
        except (ValueError, RecursionError):
            continue
        msg = row.get("message") if isinstance(row, dict) else None
        if not isinstance(msg, dict):
            continue
        m = msg.get("model")
        if model is None and isinstance(m, str):
            model = m
        mid = msg.get("id")
        if mid and isinstance(msg.get("usage"), dict):
            order.setdefault(str(mid))
        blocks = msg.get("content")
        for b in blocks if isinstance(blocks, list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("id"):
                uses.add(str(b["id"]))
    return model, order, uses


def _meta(path: Path) -> dict[str, Any]:
    try:
        m = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    return m if isinstance(m, dict) else {}


def collect_session(transcript: Path) -> tuple[list[NodeRecord], dict[str, Call]]:
    """The root node and one node per `subagents/agent-*.jsonl` file beside the transcript, with the usage per message
    id and its node. A node's id is the session id (root) or the file's `toolUseId` (else its agent id)."""
    sid = transcript.stem
    files: list[tuple[str, str, str, Path]] = [(sid, "", "", transcript)]  # (node id, agent id, role, file)
    parents: dict[str, str] = {}  # node id -> the node whose file holds its toolUseId
    sub = transcript.parent / sid / "subagents"
    metas: dict[str, dict[str, Any]] = {}
    for p in sorted(sub.glob("agent-*.jsonl")) if sub.is_dir() else []:
        aid = p.stem[len("agent-"):]
        meta = _meta(p.with_name(f"agent-{aid}.meta.json"))
        nid = str(meta.get("toolUseId") or aid)
        metas[nid] = meta
        files.append((nid, aid, str(meta.get("agentType") or "agent"), p))
    scanned = {nid: _scan(_read(p)) for nid, _, _, p in files}
    owner = {u: nid for nid, (_, _, uses) in scanned.items() for u in uses}  # tool_use id -> file node
    for nid, _, _, _ in files[1:]:
        par = owner.get(nid, sid)
        parents[nid] = par if par != nid else sid
    depth: dict[str, int] = {sid: 0}
    for nid, _, _, _ in files[1:]:
        d, cur, seen = 0, nid, set()
        while cur != sid and cur not in seen:
            seen.add(cur)
            cur = parents.get(cur, sid)
            d += 1
        depth[nid] = d if cur == sid else len(seen)  # a cycle ends at its length
    nodes: list[NodeRecord] = []
    calls: dict[str, Call] = {}
    for nid, _, role, p in files:
        model, order, _ = scanned[nid]
        if nid == sid:
            nodes.append(NodeRecord(nid, None, 0, "root", "headless", model))
        else:
            nodes.append(NodeRecord(nid, parents[nid], depth[nid], role, "agent", model or metas[nid].get("model")))
        usage = bench_usage.parse_usage_lines(_read(p))
        for seq, mid in enumerate(order):
            calls[mid] = Call(nid, seq, usage[mid])
    return nodes, calls
