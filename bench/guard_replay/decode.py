"""Logged guard refusals to corpus entries: decode, drop causes, dedup and sample (#1533, D1, D3, D7)."""

from __future__ import annotations

import random
import sys
from collections import Counter
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from guard_replay import corpus

sys.path.insert(0, str(corpus.ROOT / "src"))

from superlite.feedback import cli as feedback  # noqa: E402
from superlite.feedback import privacy as feedback_privacy  # noqa: E402
from superlite.core import telemetry  # noqa: E402

ALLOWLIST_PREFIX = "not on the allowlist: "
CUT = 200  # the bash writer cuts a target here, in bytes


def secret_hit(text: str) -> bool:
    return feedback.has_secret(text) or any(
        rx.search(text) for kind, rx in feedback_privacy.PATTERNS if kind == "secret"
    )


def decode(ev: dict[str, Any]) -> corpus.Entry | str:
    """The entry of one refusal event, or the cause that drops it."""
    rule, hook, target = ev.get("rule"), ev.get("hook"), ev.get("target")
    if hook == "deny-worker-permission":
        return "permission"
    if not isinstance(rule, str) or rule not in corpus.SCORED or corpus.SCORED[rule] != hook:
        return "out-of-scope"
    if not isinstance(target, str) or not target:
        return "no-target"
    if len(target) >= CUT or len(target.encode(errors="replace")) >= CUT:
        return "cut-200"
    if target != target.rstrip():
        return "cut-heredoc"
    research = rule == "research-bash"
    if research and not target.startswith(ALLOWLIST_PREFIX):
        return "other-reason"
    if secret_hit(target):
        return "credential"
    tool, role, worker = ev.get("tool"), ev.get("role"), ev.get("worker")
    if not tool or (rule in ("worker-git", "worker-ps") and not worker):
        return "missing-field"
    command = target.removeprefix(ALLOWLIST_PREFIX) if research else target
    return corpus.Entry(
        id=corpus.entry_id(rule, role, tool, command),
        rule=rule,
        hook=corpus.SCORED[rule],
        target=target,
        segment_only=research,
        fixture=corpus.fixture_for(rule, role, worker, tool, command),
    )


def extract(
    events: Iterable[dict[str, Any]], since: str = "2026-11-16", until: str = "2026-12-08"
) -> tuple[list[corpus.Entry], Counter[tuple[str, str]]]:
    """The distinct entries of the refusals from `since` to `until` (both days included) and the count per (rule, cause)."""
    report: Counter[tuple[str, str]] = Counter()
    found: list[tuple[str, corpus.Entry]] = []
    for ev in events:
        if ev.get("kind") != "gate" or ev.get("decision") not in ("block", "deny"):
            continue
        rule, t = str(ev.get("rule")), str(ev.get("t") or "")
        if not since <= t[:10] <= until:
            report[rule, "outside-window"] += 1
            continue
        got = decode(ev)
        if isinstance(got, str):
            report[rule, got] += 1
        else:
            found.append((t, got))
    first: dict[str, corpus.Entry] = {}
    for _, entry in sorted(found, key=lambda pair: pair[0]):
        if entry.id in first:
            report[entry.rule, "duplicate"] += 1
        else:
            first[entry.id] = entry
            report[entry.rule, "extracted"] += 1
    return list(first.values()), report


def sample(entries: list[corpus.Entry], seed: int = 1533, per_rule: int = 60, total: int = 300) -> list[corpus.Entry]:
    """At most `per_rule` entries per rule and `total` in all, the same for one seed; sorted by id."""
    strata: dict[str, list[corpus.Entry]] = {}
    for entry in sorted(entries, key=lambda e: e.id):
        strata.setdefault(entry.rule, []).append(entry)
    for rule, stratum in strata.items():
        random.Random(f"{seed}:{rule}").shuffle(stratum)
        del stratum[per_rule:]
    while sum(map(len, strata.values())) > total:
        strata[min(strata, key=lambda r: (-len(strata[r]), r))].pop()
    return sorted((e for stratum in strata.values() for e in stratum), key=lambda e: e.id)


def report_lines(report: Counter[tuple[str, str]]) -> list[str]:
    return [f"{rule} {cause}: {n}" for (rule, cause), n in sorted(report.items())]


def event_files(home: Path) -> list[Path]:
    """The event log of the superlite home and its rotations that exist."""
    names = ["events.jsonl", *(f"events.jsonl.{i}" for i in range(1, 10))]
    return [home / name for name in names if (home / name).is_file()]


def read_events(paths: list[Path]) -> Iterator[dict[str, Any]]:
    """The JSON objects of the files, one per line; every other line is skipped."""
    for path in paths:
        yield from telemetry.read_events(path)
