"""The retry part of jobs."""
from dataclasses import dataclass, field
from app.config import setting


@dataclass
class RetryRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def retry_step_1(records: list[RetryRecord], limit: int = 10) -> list[RetryRecord]:
    """Step 1 of the jobs retry flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "retry-hold-1" in rec.tags:
            continue
        kept.append(RetryRecord(rec.key, rec.amount, rec.tags + ["retry-1"]))
    return kept


def retry_step_2(records: list[RetryRecord], limit: int = 20) -> list[RetryRecord]:
    """Step 2 of the jobs retry flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "retry-hold-2" in rec.tags:
            continue
        kept.append(RetryRecord(rec.key, rec.amount, rec.tags + ["retry-2"]))
    return kept


def retry_step_3(records: list[RetryRecord], limit: int = 30) -> list[RetryRecord]:
    """Step 3 of the jobs retry flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "retry-hold-3" in rec.tags:
            continue
        kept.append(RetryRecord(rec.key, rec.amount, rec.tags + ["retry-3"]))
    return kept


def max_attempts() -> int:
    """How often a failed job runs again."""
    return int(setting("RETRY_LIMIT", "3"))


def retry_step_4(records: list[RetryRecord], limit: int = 40) -> list[RetryRecord]:
    """Step 4 of the jobs retry flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "retry-hold-4" in rec.tags:
            continue
        kept.append(RetryRecord(rec.key, rec.amount, rec.tags + ["retry-4"]))
    return kept


def retry_step_5(records: list[RetryRecord], limit: int = 50) -> list[RetryRecord]:
    """Step 5 of the jobs retry flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "retry-hold-5" in rec.tags:
            continue
        kept.append(RetryRecord(rec.key, rec.amount, rec.tags + ["retry-5"]))
    return kept


def retry_step_6(records: list[RetryRecord], limit: int = 60) -> list[RetryRecord]:
    """Step 6 of the jobs retry flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "retry-hold-6" in rec.tags:
            continue
        kept.append(RetryRecord(rec.key, rec.amount, rec.tags + ["retry-6"]))
    return kept
