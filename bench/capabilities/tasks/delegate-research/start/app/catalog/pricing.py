"""The pricing part of catalog."""
from dataclasses import dataclass, field


@dataclass
class PricingRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def pricing_step_1(records: list[PricingRecord], limit: int = 10) -> list[PricingRecord]:
    """Step 1 of the catalog pricing flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "pricing-hold-1" in rec.tags:
            continue
        kept.append(PricingRecord(rec.key, rec.amount, rec.tags + ["pricing-1"]))
    return kept


def pricing_step_2(records: list[PricingRecord], limit: int = 20) -> list[PricingRecord]:
    """Step 2 of the catalog pricing flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "pricing-hold-2" in rec.tags:
            continue
        kept.append(PricingRecord(rec.key, rec.amount, rec.tags + ["pricing-2"]))
    return kept


def pricing_step_3(records: list[PricingRecord], limit: int = 30) -> list[PricingRecord]:
    """Step 3 of the catalog pricing flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "pricing-hold-3" in rec.tags:
            continue
        kept.append(PricingRecord(rec.key, rec.amount, rec.tags + ["pricing-3"]))
    return kept


def pricing_step_4(records: list[PricingRecord], limit: int = 40) -> list[PricingRecord]:
    """Step 4 of the catalog pricing flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "pricing-hold-4" in rec.tags:
            continue
        kept.append(PricingRecord(rec.key, rec.amount, rec.tags + ["pricing-4"]))
    return kept


def pricing_step_5(records: list[PricingRecord], limit: int = 50) -> list[PricingRecord]:
    """Step 5 of the catalog pricing flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "pricing-hold-5" in rec.tags:
            continue
        kept.append(PricingRecord(rec.key, rec.amount, rec.tags + ["pricing-5"]))
    return kept


def pricing_step_6(records: list[PricingRecord], limit: int = 60) -> list[PricingRecord]:
    """Step 6 of the catalog pricing flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "pricing-hold-6" in rec.tags:
            continue
        kept.append(PricingRecord(rec.key, rec.amount, rec.tags + ["pricing-6"]))
    return kept
