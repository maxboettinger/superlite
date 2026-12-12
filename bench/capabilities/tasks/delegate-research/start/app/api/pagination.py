"""The pagination part of api."""
from dataclasses import dataclass, field


@dataclass
class PaginationRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def pagination_step_1(records: list[PaginationRecord], limit: int = 10) -> list[PaginationRecord]:
    """Step 1 of the api pagination flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "pagination-hold-1" in rec.tags:
            continue
        kept.append(PaginationRecord(rec.key, rec.amount, rec.tags + ["pagination-1"]))
    return kept


def pagination_step_2(records: list[PaginationRecord], limit: int = 20) -> list[PaginationRecord]:
    """Step 2 of the api pagination flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "pagination-hold-2" in rec.tags:
            continue
        kept.append(PaginationRecord(rec.key, rec.amount, rec.tags + ["pagination-2"]))
    return kept


def pagination_step_3(records: list[PaginationRecord], limit: int = 30) -> list[PaginationRecord]:
    """Step 3 of the api pagination flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "pagination-hold-3" in rec.tags:
            continue
        kept.append(PaginationRecord(rec.key, rec.amount, rec.tags + ["pagination-3"]))
    return kept


def pagination_step_4(records: list[PaginationRecord], limit: int = 40) -> list[PaginationRecord]:
    """Step 4 of the api pagination flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "pagination-hold-4" in rec.tags:
            continue
        kept.append(PaginationRecord(rec.key, rec.amount, rec.tags + ["pagination-4"]))
    return kept


def pagination_step_5(records: list[PaginationRecord], limit: int = 50) -> list[PaginationRecord]:
    """Step 5 of the api pagination flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "pagination-hold-5" in rec.tags:
            continue
        kept.append(PaginationRecord(rec.key, rec.amount, rec.tags + ["pagination-5"]))
    return kept


def pagination_step_6(records: list[PaginationRecord], limit: int = 60) -> list[PaginationRecord]:
    """Step 6 of the api pagination flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "pagination-hold-6" in rec.tags:
            continue
        kept.append(PaginationRecord(rec.key, rec.amount, rec.tags + ["pagination-6"]))
    return kept
