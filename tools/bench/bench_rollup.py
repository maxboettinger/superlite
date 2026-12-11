"""Capability benchmark roll-up: a pure function from a trial's node list to its totals (design sections 2 and 9). Stdlib only."""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, TypeVar

from tools.bench.bench_record import NodeRecord, Usage

FIVE = ("fresh_input", "cache_write_5m", "cache_write_1h", "cache_read", "output")
TOLERANCE = 0.02
_ALL = FIVE + ("reasoning",)
N = TypeVar("N", int, float)


@dataclass
class Totals:
    """Trial totals, computed and never stored. A usage bucket is a lower bound while `unknown_nodes` is above 0."""
    usage: Usage
    sent_once: int | None
    reprocessed: int | None
    agents: int
    depth: int
    unknown_nodes: int
    weighted_tokens: float | None
    work_s: float | None
    collect_wait_s: float | None
    retries: dict[str, int] = field(default_factory=dict)
    handoffs: int = 0
    crashes: int = 0
    accounting_gap: float | None = None
    peak_mem_bytes: int | None = None
    cpu_s: float | None = None


def _known_sum(values: list[N | None]) -> N | None:
    """Sum of the values that are not None; None when no value is known."""
    known = [v for v in values if v is not None]
    return sum(known) if known else None


def _strict_sum(values: list[N | None]) -> N | None:
    """Sum of the values; None when any value is None."""
    known = [v for v in values if v is not None]
    return None if len(known) < len(values) else sum(known)


def _bucket(u: Usage, k: str) -> int | None:
    v: int | None = getattr(u, k)
    return v


def _unknown(node: NodeRecord) -> bool:
    return any(getattr(node.usage, k) is None for k in FIVE)


def _in_process_tree(nodes: list[NodeRecord]) -> list[NodeRecord]:
    """The roots and the children reached from them through `agent` launches only: what a session's `modelUsage` holds."""
    by_id = {n.id: n for n in nodes}
    memo: dict[str, bool] = {}

    def inside(n: NodeRecord) -> bool:  # amortised over all calls
        if n.id in memo:
            return memo[n.id]
        memo[n.id] = False  # breaks parent cycles
        parent = by_id.get(n.parent) if n.parent is not None else None
        memo[n.id] = n.parent is None or (n.launch == "agent" and parent is not None and inside(parent))  # amortised
        return memo[n.id]

    return [n for n in nodes if inside(n)]


def _weighted(node: NodeRecord, models: dict[str, Any]) -> float | None:
    w = models.get(node.model) if node.model is not None else None
    if not isinstance(w, dict) or _unknown(node) or any(k not in w for k in FIVE):
        return None
    return float(sum(getattr(node.usage, k) * w[k] for k in FIVE))


def accounting_gap(tree: Usage, session: Usage | None) -> float | None:
    """Largest relative difference over the five buckets; a bucket that is None on either side or 0 in the session is left out."""
    if session is None:
        return None
    gaps: list[float] = []
    for k in FIVE:
        t, s = getattr(tree, k), getattr(session, k)
        if t is not None and s is not None and s > 0:
            gaps.append(abs(t - s) / s)
    return max(gaps) if gaps else None


def rollup(nodes: list[NodeRecord], weights: dict[str, Any], session: Usage | None = None,
           tolerance: float = TOLERANCE) -> Totals:
    """Totals of one trial. Each node's usage is its own; a gap above `tolerance` nulls every token metric."""
    usage = Usage(**{k: _known_sum([_bucket(n.usage, k) for n in nodes]) for k in _ALL})
    tree_nodes = _in_process_tree(nodes)
    tree = Usage(**{k: _strict_sum([_bucket(n.usage, k) for n in tree_nodes]) for k in _ALL})
    gap = accounting_gap(tree, session) if tree_nodes else None
    models = weights.get("models") or {}
    weighted = _strict_sum([_weighted(n, models) for n in nodes]) if nodes else None
    unknown = sum(1 for n in nodes if _unknown(n))
    if gap is not None and gap > tolerance:
        usage, weighted, unknown = Usage(None, None, None, None, None, None), None, len(nodes)
    sent = [n.sent for n in nodes if n.sent is not None]
    stopped = [n.stopped for n in nodes if n.stopped is not None]
    work_s = (max(stopped) - min(sent)) / 1000 if sent and stopped else None
    waits = [(n.collected - n.stopped) / 1000 for n in nodes if n.collected is not None and n.stopped is not None]
    retries: dict[str, int] = {}
    for n in nodes:
        if n.retry_of is not None:
            kind = n.retry_kind or "unknown"
            retries[kind] = retries.get(kind, 0) + 1
    mems = [n.peak_mem_bytes for n in nodes if n.peak_mem_bytes is not None]
    return Totals(usage=usage,
                  sent_once=_strict_sum([usage.fresh_input, usage.cache_write_5m, usage.cache_write_1h]),
                  reprocessed=usage.cache_read, agents=sum(1 for n in nodes if n.depth > 0),
                  depth=max((n.depth for n in nodes), default=0), unknown_nodes=unknown,
                  weighted_tokens=weighted, work_s=work_s, collect_wait_s=sum(waits) if waits else None,
                  retries=retries, handoffs=sum(1 for n in nodes if n.parent is not None and n.handoff_in_chars is not None),
                  crashes=sum(1 for n in nodes if n.status == "crashed"), accounting_gap=gap,
                  peak_mem_bytes=max(mems) if mems else None,
                  cpu_s=_known_sum([n.cpu_s for n in nodes]))


def cost_per_success(values: list[float | None], statuses: list[str]) -> float | None:
    """Sum over the task's valid trials, failed ones included, divided by its successes; None with no success or an unknown value."""
    valid = [v for v, s in zip(values, statuses) if s != "invalid"]
    wins = sum(1 for s in statuses if s == "success")
    if wins == 0 or any(v is None for v in valid):
        return None
    return float(sum(v for v in valid if v is not None)) / wins


def format_total(n: int, unknown: int) -> str:
    """A total over a tree with unknown nodes is a lower bound (G2)."""
    return f">= {n} (unknown_nodes {unknown})" if unknown > 0 else str(n)
