"""The money part of core."""
from dataclasses import dataclass, field


@dataclass
class MoneyRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def money_step_1(records: list[MoneyRecord], limit: int = 10) -> list[MoneyRecord]:
    """Step 1 of the core money flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "money-hold-1" in rec.tags:
            continue
        kept.append(MoneyRecord(rec.key, rec.amount, rec.tags + ["money-1"]))
    return kept


def money_step_2(records: list[MoneyRecord], limit: int = 20) -> list[MoneyRecord]:
    """Step 2 of the core money flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "money-hold-2" in rec.tags:
            continue
        kept.append(MoneyRecord(rec.key, rec.amount, rec.tags + ["money-2"]))
    return kept


def money_step_3(records: list[MoneyRecord], limit: int = 30) -> list[MoneyRecord]:
    """Step 3 of the core money flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "money-hold-3" in rec.tags:
            continue
        kept.append(MoneyRecord(rec.key, rec.amount, rec.tags + ["money-3"]))
    return kept


def money_step_4(records: list[MoneyRecord], limit: int = 40) -> list[MoneyRecord]:
    """Step 4 of the core money flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "money-hold-4" in rec.tags:
            continue
        kept.append(MoneyRecord(rec.key, rec.amount, rec.tags + ["money-4"]))
    return kept


def money_step_5(records: list[MoneyRecord], limit: int = 50) -> list[MoneyRecord]:
    """Step 5 of the core money flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "money-hold-5" in rec.tags:
            continue
        kept.append(MoneyRecord(rec.key, rec.amount, rec.tags + ["money-5"]))
    return kept


def money_step_6(records: list[MoneyRecord], limit: int = 60) -> list[MoneyRecord]:
    """Step 6 of the core money flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "money-hold-6" in rec.tags:
            continue
        kept.append(MoneyRecord(rec.key, rec.amount, rec.tags + ["money-6"]))
    return kept
