"""The scheduler part of jobs."""
from dataclasses import dataclass, field
import os


@dataclass
class SchedulerRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def scheduler_step_1(records: list[SchedulerRecord], limit: int = 10) -> list[SchedulerRecord]:
    """Step 1 of the jobs scheduler flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "scheduler-hold-1" in rec.tags:
            continue
        kept.append(SchedulerRecord(rec.key, rec.amount, rec.tags + ["scheduler-1"]))
    return kept


def scheduler_step_2(records: list[SchedulerRecord], limit: int = 20) -> list[SchedulerRecord]:
    """Step 2 of the jobs scheduler flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "scheduler-hold-2" in rec.tags:
            continue
        kept.append(SchedulerRecord(rec.key, rec.amount, rec.tags + ["scheduler-2"]))
    return kept


def scheduler_step_3(records: list[SchedulerRecord], limit: int = 30) -> list[SchedulerRecord]:
    """Step 3 of the jobs scheduler flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "scheduler-hold-3" in rec.tags:
            continue
        kept.append(SchedulerRecord(rec.key, rec.amount, rec.tags + ["scheduler-3"]))
    return kept


_KEYS = ("SHOP_CRON_TZ", "SHOP_CRON_PAUSED")


def schedule_options() -> dict:
    """Time zone of the cron table, and whether every job is paused."""
    return {key: os.environ.get(key) for key in _KEYS}


def scheduler_step_4(records: list[SchedulerRecord], limit: int = 40) -> list[SchedulerRecord]:
    """Step 4 of the jobs scheduler flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "scheduler-hold-4" in rec.tags:
            continue
        kept.append(SchedulerRecord(rec.key, rec.amount, rec.tags + ["scheduler-4"]))
    return kept


def scheduler_step_5(records: list[SchedulerRecord], limit: int = 50) -> list[SchedulerRecord]:
    """Step 5 of the jobs scheduler flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "scheduler-hold-5" in rec.tags:
            continue
        kept.append(SchedulerRecord(rec.key, rec.amount, rec.tags + ["scheduler-5"]))
    return kept


def scheduler_step_6(records: list[SchedulerRecord], limit: int = 60) -> list[SchedulerRecord]:
    """Step 6 of the jobs scheduler flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "scheduler-hold-6" in rec.tags:
            continue
        kept.append(SchedulerRecord(rec.key, rec.amount, rec.tags + ["scheduler-6"]))
    return kept
