"""The sales part of reporting."""
from dataclasses import dataclass, field


@dataclass
class SalesRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def sales_step_1(records: list[SalesRecord], limit: int = 10) -> list[SalesRecord]:
    """Step 1 of the reporting sales flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "sales-hold-1" in rec.tags:
            continue
        kept.append(SalesRecord(rec.key, rec.amount, rec.tags + ["sales-1"]))
    return kept


def sales_step_2(records: list[SalesRecord], limit: int = 20) -> list[SalesRecord]:
    """Step 2 of the reporting sales flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "sales-hold-2" in rec.tags:
            continue
        kept.append(SalesRecord(rec.key, rec.amount, rec.tags + ["sales-2"]))
    return kept


def sales_step_3(records: list[SalesRecord], limit: int = 30) -> list[SalesRecord]:
    """Step 3 of the reporting sales flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "sales-hold-3" in rec.tags:
            continue
        kept.append(SalesRecord(rec.key, rec.amount, rec.tags + ["sales-3"]))
    return kept


def sales_step_4(records: list[SalesRecord], limit: int = 40) -> list[SalesRecord]:
    """Step 4 of the reporting sales flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "sales-hold-4" in rec.tags:
            continue
        kept.append(SalesRecord(rec.key, rec.amount, rec.tags + ["sales-4"]))
    return kept


def sales_step_5(records: list[SalesRecord], limit: int = 50) -> list[SalesRecord]:
    """Step 5 of the reporting sales flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "sales-hold-5" in rec.tags:
            continue
        kept.append(SalesRecord(rec.key, rec.amount, rec.tags + ["sales-5"]))
    return kept


def sales_step_6(records: list[SalesRecord], limit: int = 60) -> list[SalesRecord]:
    """Step 6 of the reporting sales flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "sales-hold-6" in rec.tags:
            continue
        kept.append(SalesRecord(rec.key, rec.amount, rec.tags + ["sales-6"]))
    return kept
