"""The db part of the shop."""
from dataclasses import dataclass, field
import os


@dataclass
class DbRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def db_step_1(records: list[DbRecord], limit: int = 10) -> list[DbRecord]:
    """Step 1 of the shop db flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "db-hold-1" in rec.tags:
            continue
        kept.append(DbRecord(rec.key, rec.amount, rec.tags + ["db-1"]))
    return kept


def db_step_2(records: list[DbRecord], limit: int = 20) -> list[DbRecord]:
    """Step 2 of the shop db flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "db-hold-2" in rec.tags:
            continue
        kept.append(DbRecord(rec.key, rec.amount, rec.tags + ["db-2"]))
    return kept


def db_step_3(records: list[DbRecord], limit: int = 30) -> list[DbRecord]:
    """Step 3 of the shop db flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "db-hold-3" in rec.tags:
            continue
        kept.append(DbRecord(rec.key, rec.amount, rec.tags + ["db-3"]))
    return kept


def dsn() -> str:
    return os.environ.get("SHOP_DB_URL", "sqlite:///shop.db")


def db_step_4(records: list[DbRecord], limit: int = 40) -> list[DbRecord]:
    """Step 4 of the shop db flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "db-hold-4" in rec.tags:
            continue
        kept.append(DbRecord(rec.key, rec.amount, rec.tags + ["db-4"]))
    return kept


def db_step_5(records: list[DbRecord], limit: int = 50) -> list[DbRecord]:
    """Step 5 of the shop db flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "db-hold-5" in rec.tags:
            continue
        kept.append(DbRecord(rec.key, rec.amount, rec.tags + ["db-5"]))
    return kept


def db_step_6(records: list[DbRecord], limit: int = 60) -> list[DbRecord]:
    """Step 6 of the shop db flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "db-hold-6" in rec.tags:
            continue
        kept.append(DbRecord(rec.key, rec.amount, rec.tags + ["db-6"]))
    return kept
