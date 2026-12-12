"""The reminders part of jobs."""
from dataclasses import dataclass, field


@dataclass
class RemindersRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def reminders_step_1(records: list[RemindersRecord], limit: int = 10) -> list[RemindersRecord]:
    """Step 1 of the jobs reminders flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "reminders-hold-1" in rec.tags:
            continue
        kept.append(RemindersRecord(rec.key, rec.amount, rec.tags + ["reminders-1"]))
    return kept


def reminders_step_2(records: list[RemindersRecord], limit: int = 20) -> list[RemindersRecord]:
    """Step 2 of the jobs reminders flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "reminders-hold-2" in rec.tags:
            continue
        kept.append(RemindersRecord(rec.key, rec.amount, rec.tags + ["reminders-2"]))
    return kept


def reminders_step_3(records: list[RemindersRecord], limit: int = 30) -> list[RemindersRecord]:
    """Step 3 of the jobs reminders flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "reminders-hold-3" in rec.tags:
            continue
        kept.append(RemindersRecord(rec.key, rec.amount, rec.tags + ["reminders-3"]))
    return kept


def reminders_step_4(records: list[RemindersRecord], limit: int = 40) -> list[RemindersRecord]:
    """Step 4 of the jobs reminders flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "reminders-hold-4" in rec.tags:
            continue
        kept.append(RemindersRecord(rec.key, rec.amount, rec.tags + ["reminders-4"]))
    return kept


def reminders_step_5(records: list[RemindersRecord], limit: int = 50) -> list[RemindersRecord]:
    """Step 5 of the jobs reminders flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "reminders-hold-5" in rec.tags:
            continue
        kept.append(RemindersRecord(rec.key, rec.amount, rec.tags + ["reminders-5"]))
    return kept


def reminders_step_6(records: list[RemindersRecord], limit: int = 60) -> list[RemindersRecord]:
    """Step 6 of the jobs reminders flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "reminders-hold-6" in rec.tags:
            continue
        kept.append(RemindersRecord(rec.key, rec.amount, rec.tags + ["reminders-6"]))
    return kept
