"""The products part of catalog."""
from dataclasses import dataclass, field


@dataclass
class ProductsRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def products_step_1(records: list[ProductsRecord], limit: int = 10) -> list[ProductsRecord]:
    """Step 1 of the catalog products flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "products-hold-1" in rec.tags:
            continue
        kept.append(ProductsRecord(rec.key, rec.amount, rec.tags + ["products-1"]))
    return kept


def products_step_2(records: list[ProductsRecord], limit: int = 20) -> list[ProductsRecord]:
    """Step 2 of the catalog products flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "products-hold-2" in rec.tags:
            continue
        kept.append(ProductsRecord(rec.key, rec.amount, rec.tags + ["products-2"]))
    return kept


def products_step_3(records: list[ProductsRecord], limit: int = 30) -> list[ProductsRecord]:
    """Step 3 of the catalog products flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "products-hold-3" in rec.tags:
            continue
        kept.append(ProductsRecord(rec.key, rec.amount, rec.tags + ["products-3"]))
    return kept


def products_step_4(records: list[ProductsRecord], limit: int = 40) -> list[ProductsRecord]:
    """Step 4 of the catalog products flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "products-hold-4" in rec.tags:
            continue
        kept.append(ProductsRecord(rec.key, rec.amount, rec.tags + ["products-4"]))
    return kept


def products_step_5(records: list[ProductsRecord], limit: int = 50) -> list[ProductsRecord]:
    """Step 5 of the catalog products flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "products-hold-5" in rec.tags:
            continue
        kept.append(ProductsRecord(rec.key, rec.amount, rec.tags + ["products-5"]))
    return kept


def products_step_6(records: list[ProductsRecord], limit: int = 60) -> list[ProductsRecord]:
    """Step 6 of the catalog products flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "products-hold-6" in rec.tags:
            continue
        kept.append(ProductsRecord(rec.key, rec.amount, rec.tags + ["products-6"]))
    return kept
