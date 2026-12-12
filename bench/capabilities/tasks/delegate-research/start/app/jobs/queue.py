"""The queue part of jobs."""
from dataclasses import dataclass, field


@dataclass
class QueueRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def queue_step_1(records: list[QueueRecord], limit: int = 10) -> list[QueueRecord]:
    """Step 1 of the jobs queue flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "queue-hold-1" in rec.tags:
            continue
        kept.append(QueueRecord(rec.key, rec.amount, rec.tags + ["queue-1"]))
    return kept


def queue_step_2(records: list[QueueRecord], limit: int = 20) -> list[QueueRecord]:
    """Step 2 of the jobs queue flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "queue-hold-2" in rec.tags:
            continue
        kept.append(QueueRecord(rec.key, rec.amount, rec.tags + ["queue-2"]))
    return kept


def queue_step_3(records: list[QueueRecord], limit: int = 30) -> list[QueueRecord]:
    """Step 3 of the jobs queue flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "queue-hold-3" in rec.tags:
            continue
        kept.append(QueueRecord(rec.key, rec.amount, rec.tags + ["queue-3"]))
    return kept


def queue_step_4(records: list[QueueRecord], limit: int = 40) -> list[QueueRecord]:
    """Step 4 of the jobs queue flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "queue-hold-4" in rec.tags:
            continue
        kept.append(QueueRecord(rec.key, rec.amount, rec.tags + ["queue-4"]))
    return kept


def queue_step_5(records: list[QueueRecord], limit: int = 50) -> list[QueueRecord]:
    """Step 5 of the jobs queue flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "queue-hold-5" in rec.tags:
            continue
        kept.append(QueueRecord(rec.key, rec.amount, rec.tags + ["queue-5"]))
    return kept


def queue_step_6(records: list[QueueRecord], limit: int = 60) -> list[QueueRecord]:
    """Step 6 of the jobs queue flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "queue-hold-6" in rec.tags:
            continue
        kept.append(QueueRecord(rec.key, rec.amount, rec.tags + ["queue-6"]))
    return kept
