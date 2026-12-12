"""The cache part of the shop."""
from dataclasses import dataclass, field
from app.config import setting


@dataclass
class CacheRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def cache_step_1(records: list[CacheRecord], limit: int = 10) -> list[CacheRecord]:
    """Step 1 of the shop cache flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "cache-hold-1" in rec.tags:
            continue
        kept.append(CacheRecord(rec.key, rec.amount, rec.tags + ["cache-1"]))
    return kept


def cache_step_2(records: list[CacheRecord], limit: int = 20) -> list[CacheRecord]:
    """Step 2 of the shop cache flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "cache-hold-2" in rec.tags:
            continue
        kept.append(CacheRecord(rec.key, rec.amount, rec.tags + ["cache-2"]))
    return kept


def cache_step_3(records: list[CacheRecord], limit: int = 30) -> list[CacheRecord]:
    """Step 3 of the shop cache flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "cache-hold-3" in rec.tags:
            continue
        kept.append(CacheRecord(rec.key, rec.amount, rec.tags + ["cache-3"]))
    return kept


def ttl_seconds() -> int:
    return int(setting("CACHE_TTL", "60"))


def cache_step_4(records: list[CacheRecord], limit: int = 40) -> list[CacheRecord]:
    """Step 4 of the shop cache flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "cache-hold-4" in rec.tags:
            continue
        kept.append(CacheRecord(rec.key, rec.amount, rec.tags + ["cache-4"]))
    return kept


def cache_step_5(records: list[CacheRecord], limit: int = 50) -> list[CacheRecord]:
    """Step 5 of the shop cache flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "cache-hold-5" in rec.tags:
            continue
        kept.append(CacheRecord(rec.key, rec.amount, rec.tags + ["cache-5"]))
    return kept


def cache_step_6(records: list[CacheRecord], limit: int = 60) -> list[CacheRecord]:
    """Step 6 of the shop cache flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "cache-hold-6" in rec.tags:
            continue
        kept.append(CacheRecord(rec.key, rec.amount, rec.tags + ["cache-6"]))
    return kept
