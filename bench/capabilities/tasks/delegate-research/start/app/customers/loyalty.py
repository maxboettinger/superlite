"""The loyalty part of customers."""
from dataclasses import dataclass, field


@dataclass
class LoyaltyRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def loyalty_step_1(records: list[LoyaltyRecord], limit: int = 10) -> list[LoyaltyRecord]:
    """Step 1 of the customers loyalty flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "loyalty-hold-1" in rec.tags:
            continue
        kept.append(LoyaltyRecord(rec.key, rec.amount, rec.tags + ["loyalty-1"]))
    return kept


def loyalty_step_2(records: list[LoyaltyRecord], limit: int = 20) -> list[LoyaltyRecord]:
    """Step 2 of the customers loyalty flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "loyalty-hold-2" in rec.tags:
            continue
        kept.append(LoyaltyRecord(rec.key, rec.amount, rec.tags + ["loyalty-2"]))
    return kept


def loyalty_step_3(records: list[LoyaltyRecord], limit: int = 30) -> list[LoyaltyRecord]:
    """Step 3 of the customers loyalty flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "loyalty-hold-3" in rec.tags:
            continue
        kept.append(LoyaltyRecord(rec.key, rec.amount, rec.tags + ["loyalty-3"]))
    return kept


def loyalty_step_4(records: list[LoyaltyRecord], limit: int = 40) -> list[LoyaltyRecord]:
    """Step 4 of the customers loyalty flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "loyalty-hold-4" in rec.tags:
            continue
        kept.append(LoyaltyRecord(rec.key, rec.amount, rec.tags + ["loyalty-4"]))
    return kept


def loyalty_step_5(records: list[LoyaltyRecord], limit: int = 50) -> list[LoyaltyRecord]:
    """Step 5 of the customers loyalty flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "loyalty-hold-5" in rec.tags:
            continue
        kept.append(LoyaltyRecord(rec.key, rec.amount, rec.tags + ["loyalty-5"]))
    return kept


def loyalty_step_6(records: list[LoyaltyRecord], limit: int = 60) -> list[LoyaltyRecord]:
    """Step 6 of the customers loyalty flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "loyalty-hold-6" in rec.tags:
            continue
        kept.append(LoyaltyRecord(rec.key, rec.amount, rec.tags + ["loyalty-6"]))
    return kept
