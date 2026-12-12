"""The ids part of core."""
from dataclasses import dataclass, field


@dataclass
class IdsRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def ids_step_1(records: list[IdsRecord], limit: int = 10) -> list[IdsRecord]:
    """Step 1 of the core ids flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "ids-hold-1" in rec.tags:
            continue
        kept.append(IdsRecord(rec.key, rec.amount, rec.tags + ["ids-1"]))
    return kept


def ids_step_2(records: list[IdsRecord], limit: int = 20) -> list[IdsRecord]:
    """Step 2 of the core ids flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "ids-hold-2" in rec.tags:
            continue
        kept.append(IdsRecord(rec.key, rec.amount, rec.tags + ["ids-2"]))
    return kept


def ids_step_3(records: list[IdsRecord], limit: int = 30) -> list[IdsRecord]:
    """Step 3 of the core ids flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "ids-hold-3" in rec.tags:
            continue
        kept.append(IdsRecord(rec.key, rec.amount, rec.tags + ["ids-3"]))
    return kept


def ids_step_4(records: list[IdsRecord], limit: int = 40) -> list[IdsRecord]:
    """Step 4 of the core ids flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "ids-hold-4" in rec.tags:
            continue
        kept.append(IdsRecord(rec.key, rec.amount, rec.tags + ["ids-4"]))
    return kept


def ids_step_5(records: list[IdsRecord], limit: int = 50) -> list[IdsRecord]:
    """Step 5 of the core ids flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "ids-hold-5" in rec.tags:
            continue
        kept.append(IdsRecord(rec.key, rec.amount, rec.tags + ["ids-5"]))
    return kept


def ids_step_6(records: list[IdsRecord], limit: int = 60) -> list[IdsRecord]:
    """Step 6 of the core ids flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "ids-hold-6" in rec.tags:
            continue
        kept.append(IdsRecord(rec.key, rec.amount, rec.tags + ["ids-6"]))
    return kept
