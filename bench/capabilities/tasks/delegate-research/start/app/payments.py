"""The payments part of the shop."""
from dataclasses import dataclass, field
import os


@dataclass
class PaymentsRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def payments_step_1(records: list[PaymentsRecord], limit: int = 10) -> list[PaymentsRecord]:
    """Step 1 of the shop payments flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "payments-hold-1" in rec.tags:
            continue
        kept.append(PaymentsRecord(rec.key, rec.amount, rec.tags + ["payments-1"]))
    return kept


def payments_step_2(records: list[PaymentsRecord], limit: int = 20) -> list[PaymentsRecord]:
    """Step 2 of the shop payments flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "payments-hold-2" in rec.tags:
            continue
        kept.append(PaymentsRecord(rec.key, rec.amount, rec.tags + ["payments-2"]))
    return kept


def payments_step_3(records: list[PaymentsRecord], limit: int = 30) -> list[PaymentsRecord]:
    """Step 3 of the shop payments flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "payments-hold-3" in rec.tags:
            continue
        kept.append(PaymentsRecord(rec.key, rec.amount, rec.tags + ["payments-3"]))
    return kept


def api_key() -> str:
    return os.environ.get("SHOP_PAY_KEY", "")


def sandbox() -> bool:
    return os.getenv("SHOP_PAY_SANDBOX", "1") == "1"


def payments_step_4(records: list[PaymentsRecord], limit: int = 40) -> list[PaymentsRecord]:
    """Step 4 of the shop payments flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "payments-hold-4" in rec.tags:
            continue
        kept.append(PaymentsRecord(rec.key, rec.amount, rec.tags + ["payments-4"]))
    return kept


def payments_step_5(records: list[PaymentsRecord], limit: int = 50) -> list[PaymentsRecord]:
    """Step 5 of the shop payments flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "payments-hold-5" in rec.tags:
            continue
        kept.append(PaymentsRecord(rec.key, rec.amount, rec.tags + ["payments-5"]))
    return kept


def payments_step_6(records: list[PaymentsRecord], limit: int = 60) -> list[PaymentsRecord]:
    """Step 6 of the shop payments flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "payments-hold-6" in rec.tags:
            continue
        kept.append(PaymentsRecord(rec.key, rec.amount, rec.tags + ["payments-6"]))
    return kept
