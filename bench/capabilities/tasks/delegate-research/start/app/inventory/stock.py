"""The stock part of inventory."""
from dataclasses import dataclass, field


@dataclass
class StockRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def stock_step_1(records: list[StockRecord], limit: int = 10) -> list[StockRecord]:
    """Step 1 of the inventory stock flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "stock-hold-1" in rec.tags:
            continue
        kept.append(StockRecord(rec.key, rec.amount, rec.tags + ["stock-1"]))
    return kept


def stock_step_2(records: list[StockRecord], limit: int = 20) -> list[StockRecord]:
    """Step 2 of the inventory stock flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "stock-hold-2" in rec.tags:
            continue
        kept.append(StockRecord(rec.key, rec.amount, rec.tags + ["stock-2"]))
    return kept


def stock_step_3(records: list[StockRecord], limit: int = 30) -> list[StockRecord]:
    """Step 3 of the inventory stock flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "stock-hold-3" in rec.tags:
            continue
        kept.append(StockRecord(rec.key, rec.amount, rec.tags + ["stock-3"]))
    return kept


def stock_step_4(records: list[StockRecord], limit: int = 40) -> list[StockRecord]:
    """Step 4 of the inventory stock flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "stock-hold-4" in rec.tags:
            continue
        kept.append(StockRecord(rec.key, rec.amount, rec.tags + ["stock-4"]))
    return kept


def stock_step_5(records: list[StockRecord], limit: int = 50) -> list[StockRecord]:
    """Step 5 of the inventory stock flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "stock-hold-5" in rec.tags:
            continue
        kept.append(StockRecord(rec.key, rec.amount, rec.tags + ["stock-5"]))
    return kept


def stock_step_6(records: list[StockRecord], limit: int = 60) -> list[StockRecord]:
    """Step 6 of the inventory stock flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "stock-hold-6" in rec.tags:
            continue
        kept.append(StockRecord(rec.key, rec.amount, rec.tags + ["stock-6"]))
    return kept
