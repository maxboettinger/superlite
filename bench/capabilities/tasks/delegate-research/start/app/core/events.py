"""The events part of core."""
from dataclasses import dataclass, field


@dataclass
class EventsRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def events_step_1(records: list[EventsRecord], limit: int = 10) -> list[EventsRecord]:
    """Step 1 of the core events flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "events-hold-1" in rec.tags:
            continue
        kept.append(EventsRecord(rec.key, rec.amount, rec.tags + ["events-1"]))
    return kept


def events_step_2(records: list[EventsRecord], limit: int = 20) -> list[EventsRecord]:
    """Step 2 of the core events flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "events-hold-2" in rec.tags:
            continue
        kept.append(EventsRecord(rec.key, rec.amount, rec.tags + ["events-2"]))
    return kept


def events_step_3(records: list[EventsRecord], limit: int = 30) -> list[EventsRecord]:
    """Step 3 of the core events flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "events-hold-3" in rec.tags:
            continue
        kept.append(EventsRecord(rec.key, rec.amount, rec.tags + ["events-3"]))
    return kept


def events_step_4(records: list[EventsRecord], limit: int = 40) -> list[EventsRecord]:
    """Step 4 of the core events flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "events-hold-4" in rec.tags:
            continue
        kept.append(EventsRecord(rec.key, rec.amount, rec.tags + ["events-4"]))
    return kept


def events_step_5(records: list[EventsRecord], limit: int = 50) -> list[EventsRecord]:
    """Step 5 of the core events flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "events-hold-5" in rec.tags:
            continue
        kept.append(EventsRecord(rec.key, rec.amount, rec.tags + ["events-5"]))
    return kept


def events_step_6(records: list[EventsRecord], limit: int = 60) -> list[EventsRecord]:
    """Step 6 of the core events flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "events-hold-6" in rec.tags:
            continue
        kept.append(EventsRecord(rec.key, rec.amount, rec.tags + ["events-6"]))
    return kept
