"""The accounts part of customers."""
from dataclasses import dataclass, field


@dataclass
class AccountsRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def accounts_step_1(records: list[AccountsRecord], limit: int = 10) -> list[AccountsRecord]:
    """Step 1 of the customers accounts flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "accounts-hold-1" in rec.tags:
            continue
        kept.append(AccountsRecord(rec.key, rec.amount, rec.tags + ["accounts-1"]))
    return kept


def accounts_step_2(records: list[AccountsRecord], limit: int = 20) -> list[AccountsRecord]:
    """Step 2 of the customers accounts flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "accounts-hold-2" in rec.tags:
            continue
        kept.append(AccountsRecord(rec.key, rec.amount, rec.tags + ["accounts-2"]))
    return kept


def accounts_step_3(records: list[AccountsRecord], limit: int = 30) -> list[AccountsRecord]:
    """Step 3 of the customers accounts flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "accounts-hold-3" in rec.tags:
            continue
        kept.append(AccountsRecord(rec.key, rec.amount, rec.tags + ["accounts-3"]))
    return kept


def accounts_step_4(records: list[AccountsRecord], limit: int = 40) -> list[AccountsRecord]:
    """Step 4 of the customers accounts flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "accounts-hold-4" in rec.tags:
            continue
        kept.append(AccountsRecord(rec.key, rec.amount, rec.tags + ["accounts-4"]))
    return kept


def accounts_step_5(records: list[AccountsRecord], limit: int = 50) -> list[AccountsRecord]:
    """Step 5 of the customers accounts flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "accounts-hold-5" in rec.tags:
            continue
        kept.append(AccountsRecord(rec.key, rec.amount, rec.tags + ["accounts-5"]))
    return kept


def accounts_step_6(records: list[AccountsRecord], limit: int = 60) -> list[AccountsRecord]:
    """Step 6 of the customers accounts flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "accounts-hold-6" in rec.tags:
            continue
        kept.append(AccountsRecord(rec.key, rec.amount, rec.tags + ["accounts-6"]))
    return kept
