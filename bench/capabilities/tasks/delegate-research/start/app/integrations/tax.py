"""The tax part of integrations."""
from dataclasses import dataclass, field
import os

env = os.environ


@dataclass
class TaxRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def tax_step_1(records: list[TaxRecord], limit: int = 10) -> list[TaxRecord]:
    """Step 1 of the integrations tax flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "tax-hold-1" in rec.tags:
            continue
        kept.append(TaxRecord(rec.key, rec.amount, rec.tags + ["tax-1"]))
    return kept


def tax_step_2(records: list[TaxRecord], limit: int = 20) -> list[TaxRecord]:
    """Step 2 of the integrations tax flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "tax-hold-2" in rec.tags:
            continue
        kept.append(TaxRecord(rec.key, rec.amount, rec.tags + ["tax-2"]))
    return kept


def tax_step_3(records: list[TaxRecord], limit: int = 30) -> list[TaxRecord]:
    """Step 3 of the integrations tax flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "tax-hold-3" in rec.tags:
            continue
        kept.append(TaxRecord(rec.key, rec.amount, rec.tags + ["tax-3"]))
    return kept


def region() -> str:
    """Which tax table applies."""
    return env.get("TAX_REGION", "EU")


def tax_step_4(records: list[TaxRecord], limit: int = 40) -> list[TaxRecord]:
    """Step 4 of the integrations tax flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "tax-hold-4" in rec.tags:
            continue
        kept.append(TaxRecord(rec.key, rec.amount, rec.tags + ["tax-4"]))
    return kept


def tax_step_5(records: list[TaxRecord], limit: int = 50) -> list[TaxRecord]:
    """Step 5 of the integrations tax flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "tax-hold-5" in rec.tags:
            continue
        kept.append(TaxRecord(rec.key, rec.amount, rec.tags + ["tax-5"]))
    return kept


def tax_step_6(records: list[TaxRecord], limit: int = 60) -> list[TaxRecord]:
    """Step 6 of the integrations tax flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "tax-hold-6" in rec.tags:
            continue
        kept.append(TaxRecord(rec.key, rec.amount, rec.tags + ["tax-6"]))
    return kept
