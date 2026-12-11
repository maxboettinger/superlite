"""Capability benchmark usage parser: per-message-id usage with nullable buckets, and session totals from the last
`result` event of each session. Stdlib only; `metrics.py` stays untouched (design section 5)."""
from __future__ import annotations
from typing import Any, Callable
import json

from tools.bench.bench_record import Usage

_BUCKETS = ("fresh_input", "cache_write_5m", "cache_write_1h", "cache_read", "output", "reasoning")


def _int(v: object) -> int | None:
    """An integer count, or None for a missing or non-integer value (bool excluded)."""
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _events(text: str) -> list[dict[str, Any]]:
    """The JSON objects of a JSONL text; blank, broken and non-object lines are skipped."""
    out: list[dict[str, Any]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            e = json.loads(line)
        except (ValueError, RecursionError):  # a deeply nested line is a broken line
            continue
        if isinstance(e, dict):
            out.append(e)
    return out


def _writes(split: object, k5: str, k1: str, unsplit: object) -> tuple[int | None, int | None]:
    """(cache_write_5m, cache_write_1h): the split counts when present, else the unsplit count as 5m with 1h 0."""
    w5, w1 = (_int(split.get(k5)), _int(split.get(k1))) if isinstance(split, dict) else (None, None)
    if w5 is None and w1 is None and _int(unsplit) is not None:
        return _int(unsplit), 0  # the mapping of metrics.py:484-485
    return w5, w1


def _from_api(u: dict[str, Any]) -> dict[str, int | None]:
    """One API `usage` object (stream event or transcript line) as the six buckets."""
    w5, w1 = _writes(u.get("cache_creation"), "ephemeral_5m_input_tokens", "ephemeral_1h_input_tokens",
                     u.get("cache_creation_input_tokens"))
    det = u.get("output_tokens_details")
    thinking = _int(det.get("thinking_tokens")) if isinstance(det, dict) else None
    return {"fresh_input": _int(u.get("input_tokens")), "cache_write_5m": w5, "cache_write_1h": w1,
            "cache_read": _int(u.get("cache_read_input_tokens")), "output": _int(u.get("output_tokens")),
            "reasoning": thinking}


def _from_model(u: dict[str, Any]) -> dict[str, int | None]:
    """One model entry of `result.modelUsage` as the six buckets."""
    w5, w1 = _writes(u, "cacheCreationEphemeral5mInputTokens", "cacheCreationEphemeral1hInputTokens",
                     u.get("cacheCreationInputTokens"))
    return {"fresh_input": _int(u.get("inputTokens")), "cache_write_5m": w5, "cache_write_1h": w1,
            "cache_read": _int(u.get("cacheReadInputTokens")), "output": _int(u.get("outputTokens")),
            "reasoning": _int(u.get("thinkingTokens"))}


def _merge(old: dict[str, int | None], new: dict[str, int | None],
           combine: Callable[[int, int], int]) -> dict[str, int | None]:
    """Bucket-wise combine of two known values; a None side yields the other side."""
    out: dict[str, int | None] = {}
    for k in _BUCKETS:
        a, b = old[k], new[k]
        out[k] = b if a is None else a if b is None else combine(a, b)
    return out


def _add(a: int, b: int) -> int:
    return a + b


def parse_usage_lines(text: str) -> dict[str, Usage]:
    """Per message id, the largest value of each bucket over its snapshots. Lines without a message id and a usage
    object give no entry (no character estimate); a count never reported stays None."""
    seen: dict[str, dict[str, int | None]] = {}
    for e in _events(text):
        msg = e.get("message")
        if not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict) or not msg.get("id"):
            continue
        mid, rec = str(msg["id"]), _from_api(msg["usage"])
        seen[mid] = rec if mid not in seen else _merge(seen[mid], rec, max)
    return {mid: Usage(**b) for mid, b in seen.items()}


def session_totals(text: str) -> Usage | None:
    """The `modelUsage` of the last `result` event per `session_id`, summed over its models and over sessions
    (cumulative per session id, spike S5); never `result.usage`. None when no result carries a `modelUsage` model."""
    last: dict[str, dict[str, Any]] = {}
    for e in _events(text):
        if e.get("type") == "result":
            last[str(e.get("session_id") or "")] = e
    total: dict[str, int | None] = dict.fromkeys(_BUCKETS)
    found = False
    for r in last.values():
        mu = r.get("modelUsage")
        for u in (mu.values() if isinstance(mu, dict) else ()):
            if isinstance(u, dict):
                total, found = _merge(total, _from_model(u), _add), True
    return Usage(**total) if found else None
