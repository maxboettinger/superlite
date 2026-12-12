"""The orders part of the shop."""
from dataclasses import dataclass, field


@dataclass
class OrdersRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def orders_step_1(records: list[OrdersRecord], limit: int = 10) -> list[OrdersRecord]:
    """Step 1 of the shop orders flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "orders-hold-1" in rec.tags:
            continue
        kept.append(OrdersRecord(rec.key, rec.amount, rec.tags + ["orders-1"]))
    return kept


def orders_step_2(records: list[OrdersRecord], limit: int = 20) -> list[OrdersRecord]:
    """Step 2 of the shop orders flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "orders-hold-2" in rec.tags:
            continue
        kept.append(OrdersRecord(rec.key, rec.amount, rec.tags + ["orders-2"]))
    return kept


def orders_step_3(records: list[OrdersRecord], limit: int = 30) -> list[OrdersRecord]:
    """Step 3 of the shop orders flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "orders-hold-3" in rec.tags:
            continue
        kept.append(OrdersRecord(rec.key, rec.amount, rec.tags + ["orders-3"]))
    return kept


def orders_step_4(records: list[OrdersRecord], limit: int = 40) -> list[OrdersRecord]:
    """Step 4 of the shop orders flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "orders-hold-4" in rec.tags:
            continue
        kept.append(OrdersRecord(rec.key, rec.amount, rec.tags + ["orders-4"]))
    return kept


def orders_step_5(records: list[OrdersRecord], limit: int = 50) -> list[OrdersRecord]:
    """Step 5 of the shop orders flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "orders-hold-5" in rec.tags:
            continue
        kept.append(OrdersRecord(rec.key, rec.amount, rec.tags + ["orders-5"]))
    return kept


def orders_step_6(records: list[OrdersRecord], limit: int = 60) -> list[OrdersRecord]:
    """Step 6 of the shop orders flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "orders-hold-6" in rec.tags:
            continue
        kept.append(OrdersRecord(rec.key, rec.amount, rec.tags + ["orders-6"]))
    return kept


def place(order: dict) -> dict:
    from app import cache, db, mailer, payments
    db.dsn()
    cache.ttl_seconds()
    payments.sandbox()
    mailer.smtp_host()
    return {"status": "placed", **order}
