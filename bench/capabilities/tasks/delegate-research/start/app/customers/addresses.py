"""The addresses part of customers."""
from dataclasses import dataclass, field


@dataclass
class AddressesRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def addresses_step_1(records: list[AddressesRecord], limit: int = 10) -> list[AddressesRecord]:
    """Step 1 of the customers addresses flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "addresses-hold-1" in rec.tags:
            continue
        kept.append(AddressesRecord(rec.key, rec.amount, rec.tags + ["addresses-1"]))
    return kept


def addresses_step_2(records: list[AddressesRecord], limit: int = 20) -> list[AddressesRecord]:
    """Step 2 of the customers addresses flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "addresses-hold-2" in rec.tags:
            continue
        kept.append(AddressesRecord(rec.key, rec.amount, rec.tags + ["addresses-2"]))
    return kept


def addresses_step_3(records: list[AddressesRecord], limit: int = 30) -> list[AddressesRecord]:
    """Step 3 of the customers addresses flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "addresses-hold-3" in rec.tags:
            continue
        kept.append(AddressesRecord(rec.key, rec.amount, rec.tags + ["addresses-3"]))
    return kept


def addresses_step_4(records: list[AddressesRecord], limit: int = 40) -> list[AddressesRecord]:
    """Step 4 of the customers addresses flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "addresses-hold-4" in rec.tags:
            continue
        kept.append(AddressesRecord(rec.key, rec.amount, rec.tags + ["addresses-4"]))
    return kept


def addresses_step_5(records: list[AddressesRecord], limit: int = 50) -> list[AddressesRecord]:
    """Step 5 of the customers addresses flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "addresses-hold-5" in rec.tags:
            continue
        kept.append(AddressesRecord(rec.key, rec.amount, rec.tags + ["addresses-5"]))
    return kept


def addresses_step_6(records: list[AddressesRecord], limit: int = 60) -> list[AddressesRecord]:
    """Step 6 of the customers addresses flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "addresses-hold-6" in rec.tags:
            continue
        kept.append(AddressesRecord(rec.key, rec.amount, rec.tags + ["addresses-6"]))
    return kept
