"""The task graph over a parsed plan (W2-A, from plan_tools): hard edges, ancestors, seams, the lane simulation and the
dispatched tasks of a run. L1: stdlib and superlite.core only; plan_tools re-exports every name."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from superlite.core.plan import TASK_ID, Plan, PlanError, _node_token, find_taskgraph_blocks, nkey, parse_taskgraph


HARD_LABEL = re.compile(r"^\|\s*hard\s*\|$", re.I)


def hard_edges(plan: Plan) -> set[tuple[str, str]]:
    """Edges prune must keep: `A -->|hard| B` in the taskgraph, or a `%% hard: A->B, C->D` line in it; with the header line
    `**Edges:** hard (<why>)` every edge of the taskgraph."""
    out: set[tuple[str, str]] = set()
    if plan.header_edges_hard():
        try:
            out.update((d, tid) for tid, ds in parse_taskgraph(plan).items() for d in ds)
        except PlanError:
            pass
    for block, j in find_taskgraph_blocks(plan):
        for raw in block.content[j + 1:]:
            ln = raw.strip()
            m = re.match(r"%%\s*hard\s*:\s*(.*)$", ln, re.I)
            if m:
                out.update(re.findall(r"([A-Za-z_][\w\-]*)\s*-+>\s*([A-Za-z_][\w\-]*)", m.group(1)))
                continue
            if "-->" not in ln or ln.startswith("%%"):
                continue
            tokens = re.split(r"\s*-->\s*(\|[^|]*\|)?\s*", ln)  # [part, label, part, label, ...]
            groups = [[_node_token(p) for p in part.split("&") if p.strip()] for part in tokens[::2]]
            for i, label in enumerate(tokens[1::2]):
                if label and HARD_LABEL.match(label):
                    out.update((a, b) for a in groups[i] for b in groups[i + 1])
    return out


def ancestors(graph: dict[str, list[str]]) -> dict[str, set[str]]:
    memo: dict[str, set[str]] = {}

    def anc(n: str) -> set[str]:
        if n in memo:
            return memo[n]
        memo[n] = set()
        s: set[str] = set()
        for d in graph.get(n, []):
            s.add(d)
            s |= anc(d)  # set union
        memo[n] = s
        return s

    for n in graph:
        anc(n)
    return memo


def seams_of(graph: dict[str, list[str]], plan: Plan | None = None) -> list[str]:  # with a plan, an edge whose task owns no file is no seam (#594)
    def files(tid: str) -> bool:  # an id outside the plan keeps the edge
        t = plan.by_id.get(tid) if plan is not None else None
        return t is None or any(o.lower() != "none" for o in t.written_owns)

    out = []
    for t in graph:
        for d in graph[t]:
            if plan is None or (files(d) and files(t)):
                out.append(f"{d}↔{t}")
    return out


def simulate(times: dict[str, float], graph: dict[str, list[str]], cap: int) -> dict[str, Any]:
    order = {t: i for i, t in enumerate(sorted(graph, key=nkey))}
    done: dict[str, float] = {}
    start: dict[str, float] = {}
    lane: dict[str, int] = {}
    running: list[tuple[float, int, str, int]] = []
    free = list(range(1, max(1, cap) + 1))
    remaining = set(graph)
    now = 0.0
    while remaining or running:
        ready = [t for t in remaining if all(d in done for d in graph[t])]
        ready.sort(key=lambda t: (-times[t], order[t]))
        while ready and free:
            t = ready.pop(0)  # list.pop(0)
            ln = min(free)  # min
            free.remove(ln)  # list.remove
            start[t], lane[t] = now, ln
            running.append((now + times[t], order[t], t, ln))
            remaining.discard(t)
        if not running:
            break
        running.sort()
        now = running[0][0]
        while running and running[0][0] <= now + 1e-12:
            end, _, t, ln = running.pop(0)  # list.pop(0)
            done[t] = end
            free.append(ln)
    events = []
    for t in start:
        if times[t] > 0:
            events.append((start[t], 1))
            events.append((done[t], -1))
    events.sort(key=lambda e: (e[0], e[1]))
    width = peak = 0
    for _, d in events:
        width += d
        peak = max(peak, width)
    # critical path on the dependency graph (unlimited lanes)
    ef: dict[str, float] = {}
    pred: dict[str, str | None] = {}
    anc_all = ancestors(graph)  # ancestors only to order by depth
    for t in sorted(graph, key=lambda x: (len(anc_all[x]), nkey(x))):
        best, bp = 0.0, None
        for d in sorted(graph[t], key=nkey):
            if ef[d] > best + 1e-12:
                best, bp = ef[d], d
        ef[t] = best + times[t]
        pred[t] = bp
    if ef:
        endt = max(sorted(ef, key=nkey), key=lambda x: ef[x])
        path = [endt]
        up = pred[endt]
        while up:
            path.append(up)
            up = pred[up]
        path.reverse()
        cp_len = ef[endt]
    else:
        path, cp_len = [], 0.0
    return {
        "start": start, "end": done, "lane": lane,
        "build_min": max(done.values()) if done else 0.0,
        "peak_width": peak,
        "critical_path": path,
        "critical_path_min": cp_len,
    }


RELEASED = re.compile(r"^[-*+ ]*resume:\s*released\s+((?:[A-Z]{1,3}\d+[A-Za-z]?\s*)+)")  # the ledger line `orchestrator resume` writes for a released dispatch (#1697)


def ledger_dispatched(sl_dir: Path) -> set[str]:  # tasks the ledger shows dispatched: commits, `unblocked: dispatched` lines, minus a later `resume: released` line
    committed: set[str] = set()
    out: set[str] = set()
    ledger = sl_dir / "progress.md"
    if not ledger.is_file():
        return out
    for line in ledger.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(rf"^- commit ({TASK_ID})\b", line)
        if m:
            committed.add(m.group(1))
            continue
        m = re.match(r"^[-*+ ]*unblocked:\s*dispatched\s+((?:[A-Z]{1,3}\d+[A-Za-z]?\s*)+)", line)
        if m:
            out.update(m.group(1).split())
            continue
        m = RELEASED.match(line)
        if m:
            out.difference_update(m.group(1).split())
    return out | committed


def pool_tasks(sl_dir: Path) -> set[str]:  # tasks a pool agent holds or runs
    out: set[str] = set()
    pool = sl_dir / "pool.json"
    if pool.is_file():
        try:
            for ag in json.loads(pool.read_text(encoding="utf-8")).get("agents", []):
                out.update(x for x in ag.get("tasks") or [] if isinstance(x, str))
                cur = ag.get("current") or []
                out.update(x.strip() for x in (cur if isinstance(cur, list) else str(cur).split(",")) if isinstance(x, str) and x.strip())
        except (ValueError, AttributeError):
            pass
    return out


def dispatched_tasks(sl_dir: Path) -> set[str]:
    return ledger_dispatched(sl_dir) | pool_tasks(sl_dir)

