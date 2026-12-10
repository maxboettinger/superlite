#!/usr/bin/env python3
"""Exact implementer split for dispatch.

A* = argmin max(B + A, F(A)/T); ties go to smaller F(A), then smaller A.
F(A) is the exact minimum makespan over splits onto A new implementers, within
the context budget. Critical-path tasks run alone. Minutes are whole tenths.
"""
from __future__ import annotations

import itertools
from collections.abc import Container, Iterable, Sequence


def tenths(minutes: float) -> int:
    """Nearest tenth of a minute as an int (6 seconds)."""
    return int(round(float(minutes) * 10))


def lpt(ms: Sequence[int], ctx: Sequence[float], A: int, cap: float) -> tuple[int, list[list[int]]] | None:
    loads: list[int] = [0] * A
    cl: list[float] = [0] * A
    bins: list[list[int]] = [[] for _ in range(A)]
    for i in sorted(range(len(ms)), key=lambda i: -ms[i]):
        ok = [j for j in range(A) if cl[j] + ctx[i] <= cap]
        if not ok:
            return None
        j = min(ok, key=lambda j: loads[j])
        loads[j] += ms[i]
        cl[j] += ctx[i]
        bins[j].append(i)
    return max(loads, default=0), bins


def fits(items: Sequence[tuple[int, float, int]], A: int, cap: int, ccap: float, memo: set[tuple[int, tuple[tuple[int, float], ...]]]) -> list[list[int]] | None:
    """Pack items into A bins of at most cap minutes and ccap context, or None.

    items: (minutes, context, id) longest first. The longest opens a bin; every
    fullest-first completion is tried. Identical twins are excluded together.
    """
    if not items:
        return []
    if A == 0:
        return None
    total = sum(m for m, _, _ in items)
    if total > A * cap:
        return None
    if any(m > cap or c > ccap for m, c, _ in items):
        return None
    if A >= len(items):
        return [[i] for _, _, i in items]
    if A == 1:
        return [[i for _, _, i in items]] if sum(c for _, c, _ in items) <= ccap else None
    key = (A, tuple((m, c) for m, c, _ in items))
    if key in memo:
        return None
    (m0, c0, i0), rest = items[0], items[1:]
    need = total - (A - 1) * cap
    suffix = [0] * (len(rest) + 1)
    for k in range(len(rest) - 1, -1, -1):
        suffix[k] = suffix[k + 1] + rest[k][0]
    chosen: list[int] = []
    chosen_set: set[int] = set()

    def complete(pos: int, load: int, cload: float) -> list[list[int]] | None:
        if load + suffix[pos] < need:
            return None
        if pos == len(rest):
            left = [it for k, it in enumerate(rest) if k not in chosen_set]
            sub = fits(left, A - 1, cap, ccap, memo)  # recurse
            return None if sub is None else [[i0] + [rest[k][2] for k in chosen]] + sub
        m, c, _ = rest[pos]
        if load + m <= cap and cload + c <= ccap:
            chosen.append(pos)
            chosen_set.add(pos)
            r = complete(pos + 1, load + m, cload + c)
            chosen.pop()
            chosen_set.discard(pos)
            if r is not None:
                return r
        nxt = pos + 1
        while nxt < len(rest) and rest[nxt][:2] == rest[pos][:2]:
            nxt += 1
        return complete(nxt, load, cload)

    r = complete(0, m0, c0) if c0 <= ccap and m0 <= cap else None
    if r is None:
        memo.add(key)
    return r


def exact_split(ms: Sequence[int], ctx: Sequence[float], A: int, cap: float) -> tuple[int, list[list[int]]] | None:
    """Exact minimum makespan (tenths) and batches for A implementers."""
    n = len(ms)
    if n == 0:
        return 0, [[] for _ in range(A)]
    if A <= 0:
        return None
    items = sorted(((ms[i], ctx[i], i) for i in range(n)), key=lambda t: (-t[0], -t[1]))
    srt = [t[0] for t in items]
    lo = max(srt[0], -(-sum(srt) // A), srt[A - 1] + srt[A] if A < n else 0)
    start = lpt(ms, ctx, A, cap)
    hi, best = (int(start[0]), start[1]) if start else (sum(srt), None)
    if best is not None and hi <= lo:
        return hi, best
    if best is None:
        got = fits(items, A, hi, cap, set())
        if got is None:
            return None
        best = got
    while lo < hi:
        mid = (lo + hi) // 2
        got = fits(items, A, mid, cap, set())
        if got is None:
            lo = mid + 1
        else:
            hi, best = mid, got
    return hi, best


def choose(ms: Sequence[int], busy: Iterable[float] = (), ctx: Iterable[float] | None = None, cap: float = float("inf"), cp: Container[int] = ()) -> tuple[float, int, int, list[list[int]]] | None:
    """Pick A* and batches. ms/busy/ctx in whole tenths; cap is context budget.

    Score is max(B + A, F/T). Returns (score, F, A, batches) where batches are
    task indices into ms, or None when nothing fits. No batch is empty.
    """
    n = len(ms)
    if n == 0:
        return None
    ctx = list(ctx) if ctx is not None else [0] * n
    busy = tuple(int(b) for b in busy if b)
    B = len(busy)
    T = max(list(ms) + list(busy))
    if T <= 0:
        T = 1
    solo = [i for i in range(n) if i in cp]
    rest = [i for i in range(n) if i not in cp]
    rm, rc = [ms[i] for i in rest], [ctx[i] for i in rest]
    fixed = max([ms[i] for i in solo] + list(busy), default=0)
    counts = [A for A in range(max(1, len(solo)), n + 1) if not (rest and A - len(solo) == 0)]
    upper = {}
    for A in counts:
        k = A - len(solo)
        r = lpt(rm, rc, k, cap) if k else (0, [])
        if r is not None:
            upper[A] = max(B + A, max(r[0], fixed) / T)
    if not upper:
        return None
    U = min(upper.values())

    def lower_score(A: int) -> float:
        k = A - len(solo)
        lb = 0
        if rm:
            srt = sorted(rm, reverse=True)
            lb = max(srt[0], -(-sum(rm) // k), srt[k - 1] + srt[k] if k < len(rm) else 0)
        return max(B + A, max(lb, fixed) / T)

    best: tuple[float, int, int, list[list[int]]] | None = None
    for A in counts:
        if lower_score(A) > U + 1e-12:
            continue
        k = A - len(solo)
        if k == 0:
            r = (0, [])
        else:
            r = exact_split(rm, rc, k, cap)
        if r is None:
            continue
        F = max(r[0], fixed)
        score = max(B + A, F / T)
        groups: list[list[int]] = [[rest[i] for i in b] for b in r[1] if b] + [[i] for i in solo]
        groups = [g for g in groups if g]
        cand = (score, F, A, groups)
        if best is None or (score, F, A) < (best[0], best[1], best[2]):
            best = cand
    return best


def brute(ms: Sequence[int], busy: Iterable[float] = (), ctx: Iterable[float] | None = None, cap: float = float("inf"), cp: Container[int] = ()) -> tuple[float, int, int] | None:
    """Reference: try every non-empty assignment of n tasks onto A labels."""
    n = len(ms)
    ctx = list(ctx) if ctx is not None else [0] * n
    busy = tuple(int(b) for b in busy if b)
    B, T = len(busy), max(list(ms) + list(busy) or [1])
    if T <= 0:
        T = 1
    best = None
    for A in range(1, n + 1):
        Fbest = None
        for assign in itertools.product(range(A), repeat=n):
            if len(set(assign)) != A:
                continue
            bins = [[i for i in range(n) if assign[i] == j] for j in range(A)]
            if any(sum(ctx[i] for i in b) > cap for b in bins):
                continue
            if any(i in cp and len(b) > 1 for b in bins for i in b):
                continue
            F = max([sum(ms[i] for i in b) for b in bins] + list(busy))
            Fbest = F if Fbest is None else min(Fbest, F)
        if Fbest is None:
            continue
        score = max(B + A, Fbest / T)
        if best is None or (score, Fbest, A) < (best[0], best[1], best[2]):
            best = (score, Fbest, A)
    return best
