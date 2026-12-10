"""Capability benchmark usage parser: per-message-id usage with nullable buckets, and session totals from the last
`result` event of each session. Stdlib only; `metrics.py` stays untouched (design section 5)."""
# Complexity notation:
#   L = lines of the text, m = models in one `modelUsage` object
from __future__ import annotations  # O(1)
from typing import Any, Callable  # O(1)
import json  # O(1)

from bench_record import Usage  # O(1)

_BUCKETS = ("fresh_input", "cache_write_5m", "cache_write_1h", "cache_read", "output", "reasoning")  # O(1)


def _int(v: object) -> int | None:  # O(1)
    """An integer count, or None for a missing or non-integer value (bool excluded)."""
    return v if isinstance(v, int) and not isinstance(v, bool) else None  # O(1)


def _events(text: str) -> list[dict[str, Any]]:  # O(L)
    """The JSON objects of a JSONL text; blank, broken and non-object lines are skipped."""
    out: list[dict[str, Any]] = []  # O(1)
    for line in text.splitlines():  # O(L)
        line = line.strip()  # O(1)
        if not line:  # O(1)
            continue  # O(1)
        try:  # O(1)
            e = json.loads(line)  # O(line)
        except (ValueError, RecursionError):  # a deeply nested line is a broken line | O(1)
            continue  # O(1)
        if isinstance(e, dict):  # O(1)
            out.append(e)  # O(1)
    return out  # O(1)


def _writes(split: object, k5: str, k1: str, unsplit: object) -> tuple[int | None, int | None]:  # O(1)
    """(cache_write_5m, cache_write_1h): the split counts when present, else the unsplit count as 5m with 1h 0."""
    w5, w1 = (_int(split.get(k5)), _int(split.get(k1))) if isinstance(split, dict) else (None, None)  # O(1)
    if w5 is None and w1 is None and _int(unsplit) is not None:  # O(1)
        return _int(unsplit), 0  # the mapping of metrics.py:484-485 | O(1)
    return w5, w1  # O(1)


def _from_api(u: dict[str, Any]) -> dict[str, int | None]:  # O(1)
    """One API `usage` object (stream event or transcript line) as the six buckets."""
    w5, w1 = _writes(u.get("cache_creation"), "ephemeral_5m_input_tokens", "ephemeral_1h_input_tokens",  # O(1)
                     u.get("cache_creation_input_tokens"))  # O(1)
    det = u.get("output_tokens_details")  # O(1)
    thinking = _int(det.get("thinking_tokens")) if isinstance(det, dict) else None  # O(1)
    return {"fresh_input": _int(u.get("input_tokens")), "cache_write_5m": w5, "cache_write_1h": w1,  # O(1)
            "cache_read": _int(u.get("cache_read_input_tokens")), "output": _int(u.get("output_tokens")),  # O(1)
            "reasoning": thinking}  # O(1)


def _from_model(u: dict[str, Any]) -> dict[str, int | None]:  # O(1)
    """One model entry of `result.modelUsage` as the six buckets."""
    w5, w1 = _writes(u, "cacheCreationEphemeral5mInputTokens", "cacheCreationEphemeral1hInputTokens",  # O(1)
                     u.get("cacheCreationInputTokens"))  # O(1)
    return {"fresh_input": _int(u.get("inputTokens")), "cache_write_5m": w5, "cache_write_1h": w1,  # O(1)
            "cache_read": _int(u.get("cacheReadInputTokens")), "output": _int(u.get("outputTokens")),  # O(1)
            "reasoning": _int(u.get("thinkingTokens"))}  # O(1)


def _merge(old: dict[str, int | None], new: dict[str, int | None],  # O(1)
           combine: Callable[[int, int], int]) -> dict[str, int | None]:  # O(1)
    """Bucket-wise combine of two known values; a None side yields the other side."""
    out: dict[str, int | None] = {}  # O(1)
    for k in _BUCKETS:  # O(6)
        a, b = old[k], new[k]  # O(1)
        out[k] = b if a is None else a if b is None else combine(a, b)  # O(1)
    return out  # O(1)


def _add(a: int, b: int) -> int:  # O(1)
    return a + b  # O(1)


def parse_usage_lines(text: str) -> dict[str, Usage]:  # O(L)
    """Per message id, the largest value of each bucket over its snapshots. Lines without a message id and a usage
    object give no entry (no character estimate); a count never reported stays None."""
    seen: dict[str, dict[str, int | None]] = {}  # O(1)
    for e in _events(text):  # O(L)
        msg = e.get("message")  # O(1)
        if not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict) or not msg.get("id"):  # O(1)
            continue  # O(1)
        mid, rec = str(msg["id"]), _from_api(msg["usage"])  # O(1)
        seen[mid] = rec if mid not in seen else _merge(seen[mid], rec, max)  # O(1)
    return {mid: Usage(**b) for mid, b in seen.items()}  # O(ids)


def session_totals(text: str) -> Usage | None:  # O(L + sessions * m)
    """The `modelUsage` of the last `result` event per `session_id`, summed over its models and over sessions
    (cumulative per session id, spike S5); never `result.usage`. None when no result carries a `modelUsage` model."""
    last: dict[str, dict[str, Any]] = {}  # O(1)
    for e in _events(text):  # O(L)
        if e.get("type") == "result":  # O(1)
            last[str(e.get("session_id") or "")] = e  # O(1)
    total: dict[str, int | None] = dict.fromkeys(_BUCKETS)  # O(1)
    found = False  # O(1)
    for r in last.values():  # O(sessions)
        mu = r.get("modelUsage")  # O(1)
        for u in (mu.values() if isinstance(mu, dict) else ()):  # O(m)
            if isinstance(u, dict):  # O(1)
                total, found = _merge(total, _from_model(u), _add), True  # O(1)
    return Usage(**total) if found else None  # O(1)
