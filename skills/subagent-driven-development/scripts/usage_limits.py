#!/usr/bin/env python3
"""Reads a lead's usage-limit stop text and keeps the machine-wide `{account: reset}` file (#1692)."""

from __future__ import annotations

import json
import re
import sys
import time
from datetime import datetime, timedelta, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import history  # noqa: E402
import jsonfile  # noqa: E402

FALLBACK_MS: int = 3600000  # a limit text without a usable reset pauses this long
USAGE = "usage limit"  # the reason of a mark that names none
TEXT_MAX = 240  # a longer text is a report quoting a limit, not a stop
STOP = re.compile(  # the stop phrase at the start, after leading non-word characters
    r"\W*(?:claude(?: ai)? usage limit reached"
    r"|you(?:'|’)ve (?:hit|reached) your\b.{0,40}?\blimit\b"
    r"|you have (?:hit|reached) your\b.{0,40}?\blimit\b"
    r"|(?!(?:[\w-]+ ){0,3}?(?:rate|api) )(?:[\w-]+ ){0,3}limit reached\b(?=.*(?:\bresets?\b|\|\d{10}\b)))",  # a generic form needs a reset clause or epoch, and no rate/api word
    re.I | re.S,
)
EPOCH = re.compile(r"\|(\d{10})\b")
MONTHS: tuple[str, ...] = tuple("jan feb mar apr may jun jul aug sep oct nov dec".split())
RESET = re.compile(
    r"resets?\s+(?:at\s+)?(?:(" + "|".join(MONTHS) + r")[a-z]*\.?\s+(\d{1,2}),?\s+(?:at\s+)?)?"
    r"(\d{1,2})(?::(\d\d))?\s*(am|pm)?\s*(?:\(([^)]+)\))?",
    re.I,
)


def _zone(name: str | None) -> tzinfo | None:
    try:
        return ZoneInfo(name) if name else None
    except (ValueError, OSError, KeyError):  # an unknown zone name
        return None


def limit_until(text: str | None, ref_ms: int, tz: str | None = None) -> int | None:
    """The reset time in epoch ms when text is a limit stop, else None; no usable reset gives ref + FALLBACK_MS."""
    if not isinstance(text, str) or len(text) > TEXT_MAX or not STOP.match(text):
        return None
    fallback = ref_ms + FALLBACK_MS
    m = EPOCH.search(text)
    if m:
        return int(m.group(1)) * 1000
    m = RESET.search(text)
    if not m:
        return fallback
    mon, day, hour, minute, ap, zone = m.groups()
    h, mi = int(hour), int(minute or 0)
    if ap:
        if not 1 <= h <= 12:
            return fallback
        h = h % 12 + (12 if ap.lower() == "pm" else 0)  # 12am is 0, 12pm is 12
    if h > 23 or mi > 59:
        return fallback
    zi = _zone(zone) or _zone(tz) or datetime.now().astimezone().tzinfo
    ref = datetime.fromtimestamp(ref_ms / 1000, zi)
    floor = ref - timedelta(seconds=60)
    try:
        if mon:
            cand = ref.replace(month=MONTHS.index(mon.lower()) + 1, day=int(day), hour=h, minute=mi, second=0, microsecond=0)
            if cand < floor:
                cand = cand.replace(year=cand.year + 1)
        else:
            cand = ref.replace(hour=h, minute=mi, second=0, microsecond=0)
            if cand < floor:
                cand += timedelta(days=1)
    except (ValueError, OverflowError):  # a date that does not exist
        return fallback
    return int(cand.timestamp() * 1000)


def _path() -> Path:
    return history.home() / "usage-limits.json"


def _read() -> dict[str, int]:
    acc = jsonfile.read_object(_path()).get("accounts")
    if not isinstance(acc, dict):
        return {}
    return {str(k): v for k, v in acc.items() if isinstance(v, int) and not isinstance(v, bool)}


def _why() -> dict[str, str]:
    why = jsonfile.read_object(_path()).get("why")
    if not isinstance(why, dict):
        return {}
    return {str(k): v for k, v in why.items() if isinstance(v, str)}


def _now() -> int:
    return int(time.time() * 1000)


def mark(account: str, until_ms: int, why: str | None = None) -> None:
    """Records the account as limited until until_ms; drops every entry already past. why follows the later time."""
    p = _path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        with jsonfile.locked(p.with_name(p.name + ".lock")):  # every session shares the file: read, merge, replace
            now = _now()
            acc = {k: v for k, v in _read().items() if v > now}
            old = _why()
            reason = {k: old[k] for k in acc if k in old}
            if until_ms >= acc.get(account, 0):
                if why is None:
                    reason.pop(account, None)
                else:
                    reason[account] = why
            acc[account] = max(acc.get(account, 0), until_ms)  # an active later reset stays; an expired one is already dropped
            data: dict[str, object] = {"accounts": acc}
            if reason:
                data["why"] = reason
            jsonfile.write_atomic(p, json.dumps(data), mode=0o600)
    except OSError:  # a file that cannot be written only loses the pause hint
        pass


def active(now_ms: int | None = None) -> dict[str, int]:
    """The accounts whose reset is still ahead."""
    now = _now() if now_ms is None else now_ms
    return {k: v for k, v in _read().items() if v > now}


def reasons(now_ms: int | None = None) -> dict[str, str]:
    """Each active account's reason."""
    why = _why()
    return {k: why.get(k, USAGE) for k in active(now_ms)}


def clock(ms: int, tz: str | None = None) -> str:
    return datetime.fromtimestamp(ms / 1000, _zone(tz) or datetime.now().astimezone().tzinfo).strftime("%b %d %H:%M")


def status_line(now_ms: int | None = None, tz: str | None = None) -> str | None:
    acc = active(now_ms)
    if not acc:
        return None
    why = _why()
    groups: dict[str, list[str]] = {}
    for k, v in sorted(acc.items()):
        groups.setdefault(why.get(k, USAGE), []).append(f"{k} until {clock(v, tz)}")
    order = sorted(groups, key=lambda r: (r != USAGE, r))  # usage limit first
    return "accounts limited: " + "; ".join(f"{', '.join(groups[r])} ({r})" for r in order)
