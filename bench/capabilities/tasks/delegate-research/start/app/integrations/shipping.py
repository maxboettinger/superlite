"""The shipping part of integrations."""
from dataclasses import dataclass, field
from os import environ


@dataclass
class ShippingRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def shipping_step_1(records: list[ShippingRecord], limit: int = 10) -> list[ShippingRecord]:
    """Step 1 of the integrations shipping flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "shipping-hold-1" in rec.tags:
            continue
        kept.append(ShippingRecord(rec.key, rec.amount, rec.tags + ["shipping-1"]))
    return kept


def shipping_step_2(records: list[ShippingRecord], limit: int = 20) -> list[ShippingRecord]:
    """Step 2 of the integrations shipping flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "shipping-hold-2" in rec.tags:
            continue
        kept.append(ShippingRecord(rec.key, rec.amount, rec.tags + ["shipping-2"]))
    return kept


def shipping_step_3(records: list[ShippingRecord], limit: int = 30) -> list[ShippingRecord]:
    """Step 3 of the integrations shipping flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "shipping-hold-3" in rec.tags:
            continue
        kept.append(ShippingRecord(rec.key, rec.amount, rec.tags + ["shipping-3"]))
    return kept


def carrier_token() -> str:
    return environ.get("CARRIER_API_TOKEN", "")


def shipping_step_4(records: list[ShippingRecord], limit: int = 40) -> list[ShippingRecord]:
    """Step 4 of the integrations shipping flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "shipping-hold-4" in rec.tags:
            continue
        kept.append(ShippingRecord(rec.key, rec.amount, rec.tags + ["shipping-4"]))
    return kept


def shipping_step_5(records: list[ShippingRecord], limit: int = 50) -> list[ShippingRecord]:
    """Step 5 of the integrations shipping flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "shipping-hold-5" in rec.tags:
            continue
        kept.append(ShippingRecord(rec.key, rec.amount, rec.tags + ["shipping-5"]))
    return kept


def shipping_step_6(records: list[ShippingRecord], limit: int = 60) -> list[ShippingRecord]:
    """Step 6 of the integrations shipping flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "shipping-hold-6" in rec.tags:
            continue
        kept.append(ShippingRecord(rec.key, rec.amount, rec.tags + ["shipping-6"]))
    return kept
