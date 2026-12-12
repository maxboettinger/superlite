"""The routes part of api."""
from dataclasses import dataclass, field


@dataclass
class RoutesRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def routes_step_1(records: list[RoutesRecord], limit: int = 10) -> list[RoutesRecord]:
    """Step 1 of the api routes flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "routes-hold-1" in rec.tags:
            continue
        kept.append(RoutesRecord(rec.key, rec.amount, rec.tags + ["routes-1"]))
    return kept


def routes_step_2(records: list[RoutesRecord], limit: int = 20) -> list[RoutesRecord]:
    """Step 2 of the api routes flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "routes-hold-2" in rec.tags:
            continue
        kept.append(RoutesRecord(rec.key, rec.amount, rec.tags + ["routes-2"]))
    return kept


def routes_step_3(records: list[RoutesRecord], limit: int = 30) -> list[RoutesRecord]:
    """Step 3 of the api routes flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "routes-hold-3" in rec.tags:
            continue
        kept.append(RoutesRecord(rec.key, rec.amount, rec.tags + ["routes-3"]))
    return kept


def routes_step_4(records: list[RoutesRecord], limit: int = 40) -> list[RoutesRecord]:
    """Step 4 of the api routes flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "routes-hold-4" in rec.tags:
            continue
        kept.append(RoutesRecord(rec.key, rec.amount, rec.tags + ["routes-4"]))
    return kept


def routes_step_5(records: list[RoutesRecord], limit: int = 50) -> list[RoutesRecord]:
    """Step 5 of the api routes flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "routes-hold-5" in rec.tags:
            continue
        kept.append(RoutesRecord(rec.key, rec.amount, rec.tags + ["routes-5"]))
    return kept


def routes_step_6(records: list[RoutesRecord], limit: int = 60) -> list[RoutesRecord]:
    """Step 6 of the api routes flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "routes-hold-6" in rec.tags:
            continue
        kept.append(RoutesRecord(rec.key, rec.amount, rec.tags + ["routes-6"]))
    return kept
