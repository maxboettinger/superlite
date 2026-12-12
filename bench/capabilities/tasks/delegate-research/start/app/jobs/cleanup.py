"""The cleanup part of jobs."""
from dataclasses import dataclass, field


@dataclass
class CleanupRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def cleanup_step_1(records: list[CleanupRecord], limit: int = 10) -> list[CleanupRecord]:
    """Step 1 of the jobs cleanup flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "cleanup-hold-1" in rec.tags:
            continue
        kept.append(CleanupRecord(rec.key, rec.amount, rec.tags + ["cleanup-1"]))
    return kept


def cleanup_step_2(records: list[CleanupRecord], limit: int = 20) -> list[CleanupRecord]:
    """Step 2 of the jobs cleanup flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "cleanup-hold-2" in rec.tags:
            continue
        kept.append(CleanupRecord(rec.key, rec.amount, rec.tags + ["cleanup-2"]))
    return kept


def cleanup_step_3(records: list[CleanupRecord], limit: int = 30) -> list[CleanupRecord]:
    """Step 3 of the jobs cleanup flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "cleanup-hold-3" in rec.tags:
            continue
        kept.append(CleanupRecord(rec.key, rec.amount, rec.tags + ["cleanup-3"]))
    return kept


def cleanup_step_4(records: list[CleanupRecord], limit: int = 40) -> list[CleanupRecord]:
    """Step 4 of the jobs cleanup flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "cleanup-hold-4" in rec.tags:
            continue
        kept.append(CleanupRecord(rec.key, rec.amount, rec.tags + ["cleanup-4"]))
    return kept


def cleanup_step_5(records: list[CleanupRecord], limit: int = 50) -> list[CleanupRecord]:
    """Step 5 of the jobs cleanup flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "cleanup-hold-5" in rec.tags:
            continue
        kept.append(CleanupRecord(rec.key, rec.amount, rec.tags + ["cleanup-5"]))
    return kept


def cleanup_step_6(records: list[CleanupRecord], limit: int = 60) -> list[CleanupRecord]:
    """Step 6 of the jobs cleanup flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "cleanup-hold-6" in rec.tags:
            continue
        kept.append(CleanupRecord(rec.key, rec.amount, rec.tags + ["cleanup-6"]))
    return kept
