#!/usr/bin/env python3
"""Reads a lead's usage-limit stop text and keeps the machine-wide `{account: reset}` file (#1692)."""

# Complexity notation:
# n = length of a stop text, a = accounts in the file

from __future__ import annotations  # O(1)

import json  # O(1)
import re  # O(1)
import sys  # O(1)
import time  # O(1)
from datetime import datetime, timedelta, tzinfo  # O(1)
from pathlib import Path  # O(1)
from zoneinfo import ZoneInfo  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import history  # noqa: E402 | O(1)
import jsonfile  # noqa: E402 | O(1)

FALLBACK_MS: int = 3600000  # a limit text without a usable reset pauses this long | O(1)
USAGE = "usage limit"  # the reason of a mark that names none | O(1)
TEXT_MAX = 240  # a longer text is a report quoting a limit, not a stop | O(1)
STOP = re.compile(  # the stop phrase at the start, after leading non-word characters | O(1)
    r"\W*(?:claude(?: ai)? usage limit reached"
    r"|you(?:'|’)ve (?:hit|reached) your\b.{0,40}?\blimit\b"
    r"|you have (?:hit|reached) your\b.{0,40}?\blimit\b"
    r"|(?!(?:[\w-]+ ){0,3}?(?:rate|api) )(?:[\w-]+ ){0,3}limit reached\b(?=.*(?:\bresets?\b|\|\d{10}\b)))",  # a generic form needs a reset clause or epoch, and no rate/api word
    re.I | re.S,
)
EPOCH = re.compile(r"\|(\d{10})\b")  # O(1)
MONTHS: tuple[str, ...] = tuple("jan feb mar apr may jun jul aug sep oct nov dec".split())  # O(1)
RESET = re.compile(  # O(1)
    r"resets?\s+(?:at\s+)?(?:(" + "|".join(MONTHS) + r")[a-z]*\.?\s+(\d{1,2}),?\s+(?:at\s+)?)?"
    r"(\d{1,2})(?::(\d\d))?\s*(am|pm)?\s*(?:\(([^)]+)\))?",
    re.I,
)


def _zone(name: str | None) -> tzinfo | None:  # O(1)
    try:  # O(1)
        return ZoneInfo(name) if name else None  # O(1)
    except (ValueError, OSError, KeyError):  # an unknown zone name | O(1)
        return None  # O(1)


def limit_until(text: str | None, ref_ms: int, tz: str | None = None) -> int | None:  # O(n)
    """The reset time in epoch ms when text is a limit stop, else None; no usable reset gives ref + FALLBACK_MS."""
    if not isinstance(text, str) or len(text) > TEXT_MAX or not STOP.match(text):  # O(n)
        return None  # O(1)
    fallback = ref_ms + FALLBACK_MS  # O(1)
    m = EPOCH.search(text)  # O(n)
    if m:  # O(1)
        return int(m.group(1)) * 1000  # O(1)
    m = RESET.search(text)  # O(n)
    if not m:  # O(1)
        return fallback  # O(1)
    mon, day, hour, minute, ap, zone = m.groups()  # O(1)
    h, mi = int(hour), int(minute or 0)  # O(1)
    if ap:  # O(1)
        if not 1 <= h <= 12:  # O(1)
            return fallback  # O(1)
        h = h % 12 + (12 if ap.lower() == "pm" else 0)  # 12am is 0, 12pm is 12 | O(1)
    if h > 23 or mi > 59:  # O(1)
        return fallback  # O(1)
    zi = _zone(zone) or _zone(tz) or datetime.now().astimezone().tzinfo  # O(1)
    ref = datetime.fromtimestamp(ref_ms / 1000, zi)  # O(1)
    floor = ref - timedelta(seconds=60)  # O(1)
    try:  # O(1)
        if mon:  # O(1)
            cand = ref.replace(month=MONTHS.index(mon.lower()) + 1, day=int(day), hour=h, minute=mi, second=0, microsecond=0)  # O(1)
            if cand < floor:  # O(1)
                cand = cand.replace(year=cand.year + 1)  # O(1)
        else:  # O(1)
            cand = ref.replace(hour=h, minute=mi, second=0, microsecond=0)  # O(1)
            if cand < floor:  # O(1)
                cand += timedelta(days=1)  # O(1)
    except (ValueError, OverflowError):  # a date that does not exist | O(1)
        return fallback  # O(1)
    return int(cand.timestamp() * 1000)  # O(1)


def _path() -> Path:  # O(1)
    return history.home() / "usage-limits.json"  # O(1)


def _read() -> dict[str, int]:  # O(a)
    acc = jsonfile.read_object(_path()).get("accounts")  # O(file)
    if not isinstance(acc, dict):  # O(1)
        return {}  # O(1)
    return {str(k): v for k, v in acc.items() if isinstance(v, int) and not isinstance(v, bool)}  # O(a)


def _why() -> dict[str, str]:  # O(a)
    why = jsonfile.read_object(_path()).get("why")  # O(file)
    if not isinstance(why, dict):  # O(1)
        return {}  # O(1)
    return {str(k): v for k, v in why.items() if isinstance(v, str)}  # O(a)


def _now() -> int:  # O(1)
    return int(time.time() * 1000)  # O(1)


def mark(account: str, until_ms: int, why: str | None = None) -> None:  # O(a)
    """Records the account as limited until until_ms; drops every entry already past. why follows the later time."""
    p = _path()  # O(1)
    try:  # O(1)
        p.parent.mkdir(parents=True, exist_ok=True)  # O(1)
        with jsonfile.locked(p.with_name(p.name + ".lock")):  # every session shares the file: read, merge, replace | O(1) + wait
            now = _now()  # O(1)
            acc = {k: v for k, v in _read().items() if v > now}  # O(a)
            old = _why()  # O(file)
            reason = {k: old[k] for k in acc if k in old}  # O(a)
            if until_ms >= acc.get(account, 0):  # O(1)
                if why is None:  # O(1)
                    reason.pop(account, None)  # O(1)
                else:  # O(1)
                    reason[account] = why  # O(1)
            acc[account] = max(acc.get(account, 0), until_ms)  # an active later reset stays; an expired one is already dropped | O(1)
            data: dict[str, object] = {"accounts": acc}  # O(1)
            if reason:  # O(1)
                data["why"] = reason  # O(1)
            jsonfile.write_atomic(p, json.dumps(data), mode=0o600)  # O(a)
    except OSError:  # a file that cannot be written only loses the pause hint | O(1)
        pass  # O(1)


def active(now_ms: int | None = None) -> dict[str, int]:  # O(a)
    """The accounts whose reset is still ahead."""
    now = _now() if now_ms is None else now_ms  # O(1)
    return {k: v for k, v in _read().items() if v > now}  # O(a)


def reasons(now_ms: int | None = None) -> dict[str, str]:  # O(a)
    """Each active account's reason."""
    why = _why()  # O(file)
    return {k: why.get(k, USAGE) for k in active(now_ms)}  # O(a)


def clock(ms: int, tz: str | None = None) -> str:  # O(1)
    return datetime.fromtimestamp(ms / 1000, _zone(tz) or datetime.now().astimezone().tzinfo).strftime("%b %d %H:%M")  # O(1)


def status_line(now_ms: int | None = None, tz: str | None = None) -> str | None:  # O(a log a)
    acc = active(now_ms)  # O(a)
    if not acc:  # O(1)
        return None  # O(1)
    why = _why()  # O(file)
    groups: dict[str, list[str]] = {}  # O(1)
    for k, v in sorted(acc.items()):  # O(a log a)
        groups.setdefault(why.get(k, USAGE), []).append(f"{k} until {clock(v, tz)}")  # O(1)
    order = sorted(groups, key=lambda r: (r != USAGE, r))  # usage limit first | O(a log a)
    return "accounts limited: " + "; ".join(f"{', '.join(groups[r])} ({r})" for r in order)  # O(a)
