"""The search part of catalog."""
from dataclasses import dataclass, field


@dataclass
class SearchRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def search_step_1(records: list[SearchRecord], limit: int = 10) -> list[SearchRecord]:
    """Step 1 of the catalog search flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "search-hold-1" in rec.tags:
            continue
        kept.append(SearchRecord(rec.key, rec.amount, rec.tags + ["search-1"]))
    return kept


def search_step_2(records: list[SearchRecord], limit: int = 20) -> list[SearchRecord]:
    """Step 2 of the catalog search flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "search-hold-2" in rec.tags:
            continue
        kept.append(SearchRecord(rec.key, rec.amount, rec.tags + ["search-2"]))
    return kept


def search_step_3(records: list[SearchRecord], limit: int = 30) -> list[SearchRecord]:
    """Step 3 of the catalog search flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "search-hold-3" in rec.tags:
            continue
        kept.append(SearchRecord(rec.key, rec.amount, rec.tags + ["search-3"]))
    return kept


def search_step_4(records: list[SearchRecord], limit: int = 40) -> list[SearchRecord]:
    """Step 4 of the catalog search flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "search-hold-4" in rec.tags:
            continue
        kept.append(SearchRecord(rec.key, rec.amount, rec.tags + ["search-4"]))
    return kept


def search_step_5(records: list[SearchRecord], limit: int = 50) -> list[SearchRecord]:
    """Step 5 of the catalog search flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "search-hold-5" in rec.tags:
            continue
        kept.append(SearchRecord(rec.key, rec.amount, rec.tags + ["search-5"]))
    return kept


def search_step_6(records: list[SearchRecord], limit: int = 60) -> list[SearchRecord]:
    """Step 6 of the catalog search flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "search-hold-6" in rec.tags:
            continue
        kept.append(SearchRecord(rec.key, rec.amount, rec.tags + ["search-6"]))
    return kept
