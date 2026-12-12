"""The warehouses part of inventory."""
from dataclasses import dataclass, field


@dataclass
class WarehousesRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def warehouses_step_1(records: list[WarehousesRecord], limit: int = 10) -> list[WarehousesRecord]:
    """Step 1 of the inventory warehouses flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "warehouses-hold-1" in rec.tags:
            continue
        kept.append(WarehousesRecord(rec.key, rec.amount, rec.tags + ["warehouses-1"]))
    return kept


def warehouses_step_2(records: list[WarehousesRecord], limit: int = 20) -> list[WarehousesRecord]:
    """Step 2 of the inventory warehouses flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "warehouses-hold-2" in rec.tags:
            continue
        kept.append(WarehousesRecord(rec.key, rec.amount, rec.tags + ["warehouses-2"]))
    return kept


def warehouses_step_3(records: list[WarehousesRecord], limit: int = 30) -> list[WarehousesRecord]:
    """Step 3 of the inventory warehouses flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "warehouses-hold-3" in rec.tags:
            continue
        kept.append(WarehousesRecord(rec.key, rec.amount, rec.tags + ["warehouses-3"]))
    return kept


def warehouses_step_4(records: list[WarehousesRecord], limit: int = 40) -> list[WarehousesRecord]:
    """Step 4 of the inventory warehouses flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "warehouses-hold-4" in rec.tags:
            continue
        kept.append(WarehousesRecord(rec.key, rec.amount, rec.tags + ["warehouses-4"]))
    return kept


def warehouses_step_5(records: list[WarehousesRecord], limit: int = 50) -> list[WarehousesRecord]:
    """Step 5 of the inventory warehouses flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "warehouses-hold-5" in rec.tags:
            continue
        kept.append(WarehousesRecord(rec.key, rec.amount, rec.tags + ["warehouses-5"]))
    return kept


def warehouses_step_6(records: list[WarehousesRecord], limit: int = 60) -> list[WarehousesRecord]:
    """Step 6 of the inventory warehouses flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "warehouses-hold-6" in rec.tags:
            continue
        kept.append(WarehousesRecord(rec.key, rec.amount, rec.tags + ["warehouses-6"]))
    return kept
