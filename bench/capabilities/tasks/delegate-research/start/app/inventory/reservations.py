"""The reservations part of inventory."""
from dataclasses import dataclass, field


@dataclass
class ReservationsRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def reservations_step_1(records: list[ReservationsRecord], limit: int = 10) -> list[ReservationsRecord]:
    """Step 1 of the inventory reservations flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "reservations-hold-1" in rec.tags:
            continue
        kept.append(ReservationsRecord(rec.key, rec.amount, rec.tags + ["reservations-1"]))
    return kept


def reservations_step_2(records: list[ReservationsRecord], limit: int = 20) -> list[ReservationsRecord]:
    """Step 2 of the inventory reservations flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "reservations-hold-2" in rec.tags:
            continue
        kept.append(ReservationsRecord(rec.key, rec.amount, rec.tags + ["reservations-2"]))
    return kept


def reservations_step_3(records: list[ReservationsRecord], limit: int = 30) -> list[ReservationsRecord]:
    """Step 3 of the inventory reservations flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "reservations-hold-3" in rec.tags:
            continue
        kept.append(ReservationsRecord(rec.key, rec.amount, rec.tags + ["reservations-3"]))
    return kept


def reservations_step_4(records: list[ReservationsRecord], limit: int = 40) -> list[ReservationsRecord]:
    """Step 4 of the inventory reservations flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "reservations-hold-4" in rec.tags:
            continue
        kept.append(ReservationsRecord(rec.key, rec.amount, rec.tags + ["reservations-4"]))
    return kept


def reservations_step_5(records: list[ReservationsRecord], limit: int = 50) -> list[ReservationsRecord]:
    """Step 5 of the inventory reservations flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "reservations-hold-5" in rec.tags:
            continue
        kept.append(ReservationsRecord(rec.key, rec.amount, rec.tags + ["reservations-5"]))
    return kept


def reservations_step_6(records: list[ReservationsRecord], limit: int = 60) -> list[ReservationsRecord]:
    """Step 6 of the inventory reservations flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "reservations-hold-6" in rec.tags:
            continue
        kept.append(ReservationsRecord(rec.key, rec.amount, rec.tags + ["reservations-6"]))
    return kept
