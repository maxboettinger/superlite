"""Capability benchmark roll-up: a pure function from a trial's node list to its totals (design sections 2 and 9). Stdlib only."""
# Complexity notation:
#   n = nodes of one trial, t = trials of one task
from __future__ import annotations  # O(1)
from dataclasses import dataclass, field  # O(1)
from typing import Any, TypeVar  # O(1)

from bench_record import NodeRecord, Usage  # O(1)

FIVE = ("fresh_input", "cache_write_5m", "cache_write_1h", "cache_read", "output")  # O(1)
TOLERANCE = 0.02  # O(1)
_ALL = FIVE + ("reasoning",)  # O(1)
N = TypeVar("N", int, float)  # O(1)


@dataclass  # O(1)
class Totals:  # O(1)
    """Trial totals, computed and never stored. A usage bucket is a lower bound while `unknown_nodes` is above 0."""
    usage: Usage  # O(1)
    sent_once: int | None  # O(1)
    reprocessed: int | None  # O(1)
    agents: int  # O(1)
    depth: int  # O(1)
    unknown_nodes: int  # O(1)
    weighted_tokens: float | None  # O(1)
    work_s: float | None  # O(1)
    collect_wait_s: float | None  # O(1)
    retries: dict[str, int] = field(default_factory=dict)  # O(1)
    handoffs: int = 0  # O(1)
    crashes: int = 0  # O(1)
    accounting_gap: float | None = None  # O(1)
    peak_mem_bytes: int | None = None  # O(1)
    cpu_s: float | None = None  # O(1)


def _known_sum(values: list[N | None]) -> N | None:  # O(n)
    """Sum of the values that are not None; None when no value is known."""
    known = [v for v in values if v is not None]  # O(n)
    return sum(known) if known else None  # O(n)


def _strict_sum(values: list[N | None]) -> N | None:  # O(n)
    """Sum of the values; None when any value is None."""
    known = [v for v in values if v is not None]  # O(n)
    return None if len(known) < len(values) else sum(known)  # O(n)


def _bucket(u: Usage, k: str) -> int | None:  # O(1)
    v: int | None = getattr(u, k)  # O(1)
    return v  # O(1)


def _unknown(node: NodeRecord) -> bool:  # O(1)
    return any(getattr(node.usage, k) is None for k in FIVE)  # O(1)


def _in_process_tree(nodes: list[NodeRecord]) -> list[NodeRecord]:  # O(n)
    """The roots and the children reached from them through `agent` launches only: what a session's `modelUsage` holds."""
    by_id = {n.id: n for n in nodes}  # O(n)
    memo: dict[str, bool] = {}  # O(1)

    def inside(n: NodeRecord) -> bool:  # O(n) amortised over all calls
        if n.id in memo:  # O(1)
            return memo[n.id]  # O(1)
        memo[n.id] = False  # O(1) breaks parent cycles
        parent = by_id.get(n.parent) if n.parent is not None else None  # O(1)
        memo[n.id] = n.parent is None or (n.launch == "agent" and parent is not None and inside(parent))  # O(1) amortised
        return memo[n.id]  # O(1)

    return [n for n in nodes if inside(n)]  # O(n)


def _weighted(node: NodeRecord, models: dict[str, Any]) -> float | None:  # O(1)
    w = models.get(node.model) if node.model is not None else None  # O(1)
    if not isinstance(w, dict) or _unknown(node) or any(k not in w for k in FIVE):  # O(1)
        return None  # O(1)
    return float(sum(getattr(node.usage, k) * w[k] for k in FIVE))  # O(1)


def accounting_gap(tree: Usage, session: Usage | None) -> float | None:  # O(1)
    """Largest relative difference over the five buckets; a bucket that is None on either side or 0 in the session is left out."""
    if session is None:  # O(1)
        return None  # O(1)
    gaps: list[float] = []  # O(1)
    for k in FIVE:  # O(1)
        t, s = getattr(tree, k), getattr(session, k)  # O(1)
        if t is not None and s is not None and s > 0:  # O(1)
            gaps.append(abs(t - s) / s)  # O(1)
    return max(gaps) if gaps else None  # O(1)


def rollup(nodes: list[NodeRecord], weights: dict[str, Any], session: Usage | None = None,  # O(n)
           tolerance: float = TOLERANCE) -> Totals:  # O(1)
    """Totals of one trial. Each node's usage is its own; a gap above `tolerance` nulls every token metric."""
    usage = Usage(**{k: _known_sum([_bucket(n.usage, k) for n in nodes]) for k in _ALL})  # O(n)
    tree_nodes = _in_process_tree(nodes)  # O(n)
    tree = Usage(**{k: _strict_sum([_bucket(n.usage, k) for n in tree_nodes]) for k in _ALL})  # O(n)
    gap = accounting_gap(tree, session) if tree_nodes else None  # O(n)
    models = weights.get("models") or {}  # O(1)
    weighted = _strict_sum([_weighted(n, models) for n in nodes]) if nodes else None  # O(n)
    unknown = sum(1 for n in nodes if _unknown(n))  # O(n)
    if gap is not None and gap > tolerance:  # O(1)
        usage, weighted, unknown = Usage(None, None, None, None, None, None), None, len(nodes)  # O(1)
    sent = [n.sent for n in nodes if n.sent is not None]  # O(n)
    stopped = [n.stopped for n in nodes if n.stopped is not None]  # O(n)
    work_s = (max(stopped) - min(sent)) / 1000 if sent and stopped else None  # O(n)
    waits = [(n.collected - n.stopped) / 1000 for n in nodes if n.collected is not None and n.stopped is not None]  # O(n)
    retries: dict[str, int] = {}  # O(1)
    for n in nodes:  # O(n)
        if n.retry_of is not None:  # O(1)
            kind = n.retry_kind or "unknown"  # O(1)
            retries[kind] = retries.get(kind, 0) + 1  # O(1)
    mems = [n.peak_mem_bytes for n in nodes if n.peak_mem_bytes is not None]  # O(n)
    return Totals(usage=usage,  # O(1)
                  sent_once=_strict_sum([usage.fresh_input, usage.cache_write_5m, usage.cache_write_1h]),  # O(1)
                  reprocessed=usage.cache_read, agents=sum(1 for n in nodes if n.depth > 0),  # O(n)
                  depth=max((n.depth for n in nodes), default=0), unknown_nodes=unknown,  # O(n)
                  weighted_tokens=weighted, work_s=work_s, collect_wait_s=sum(waits) if waits else None,  # O(n)
                  retries=retries, handoffs=sum(1 for n in nodes if n.parent is not None and n.handoff_in_chars is not None),  # O(n)
                  crashes=sum(1 for n in nodes if n.status == "crashed"), accounting_gap=gap,  # O(n)
                  peak_mem_bytes=max(mems) if mems else None,  # O(n)
                  cpu_s=_known_sum([n.cpu_s for n in nodes]))  # O(n)


def cost_per_success(values: list[float | None], statuses: list[str]) -> float | None:  # O(t)
    """Sum over the task's valid trials, failed ones included, divided by its successes; None with no success or an unknown value."""
    valid = [v for v, s in zip(values, statuses) if s != "invalid"]  # O(t)
    wins = sum(1 for s in statuses if s == "success")  # O(t)
    if wins == 0 or any(v is None for v in valid):  # O(t)
        return None  # O(1)
    return float(sum(v for v in valid if v is not None)) / wins  # O(t)


def format_total(n: int, unknown: int) -> str:  # O(1)
    """A total over a tree with unknown nodes is a lower bound (G2)."""
    return f">= {n} (unknown_nodes {unknown})" if unknown > 0 else str(n)  # O(1)
