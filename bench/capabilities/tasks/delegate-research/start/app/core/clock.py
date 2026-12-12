"""The clock part of core."""
from dataclasses import dataclass, field


@dataclass
class ClockRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def clock_step_1(records: list[ClockRecord], limit: int = 10) -> list[ClockRecord]:
    """Step 1 of the core clock flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "clock-hold-1" in rec.tags:
            continue
        kept.append(ClockRecord(rec.key, rec.amount, rec.tags + ["clock-1"]))
    return kept


def clock_step_2(records: list[ClockRecord], limit: int = 20) -> list[ClockRecord]:
    """Step 2 of the core clock flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "clock-hold-2" in rec.tags:
            continue
        kept.append(ClockRecord(rec.key, rec.amount, rec.tags + ["clock-2"]))
    return kept


def clock_step_3(records: list[ClockRecord], limit: int = 30) -> list[ClockRecord]:
    """Step 3 of the core clock flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "clock-hold-3" in rec.tags:
            continue
        kept.append(ClockRecord(rec.key, rec.amount, rec.tags + ["clock-3"]))
    return kept


def clock_step_4(records: list[ClockRecord], limit: int = 40) -> list[ClockRecord]:
    """Step 4 of the core clock flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "clock-hold-4" in rec.tags:
            continue
        kept.append(ClockRecord(rec.key, rec.amount, rec.tags + ["clock-4"]))
    return kept


def clock_step_5(records: list[ClockRecord], limit: int = 50) -> list[ClockRecord]:
    """Step 5 of the core clock flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "clock-hold-5" in rec.tags:
            continue
        kept.append(ClockRecord(rec.key, rec.amount, rec.tags + ["clock-5"]))
    return kept


def clock_step_6(records: list[ClockRecord], limit: int = 60) -> list[ClockRecord]:
    """Step 6 of the core clock flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "clock-hold-6" in rec.tags:
            continue
        kept.append(ClockRecord(rec.key, rec.amount, rec.tags + ["clock-6"]))
    return kept
