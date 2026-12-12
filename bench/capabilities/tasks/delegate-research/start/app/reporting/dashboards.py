"""The dashboards part of reporting."""
from dataclasses import dataclass, field


@dataclass
class DashboardsRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def dashboards_step_1(records: list[DashboardsRecord], limit: int = 10) -> list[DashboardsRecord]:
    """Step 1 of the reporting dashboards flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "dashboards-hold-1" in rec.tags:
            continue
        kept.append(DashboardsRecord(rec.key, rec.amount, rec.tags + ["dashboards-1"]))
    return kept


def dashboards_step_2(records: list[DashboardsRecord], limit: int = 20) -> list[DashboardsRecord]:
    """Step 2 of the reporting dashboards flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "dashboards-hold-2" in rec.tags:
            continue
        kept.append(DashboardsRecord(rec.key, rec.amount, rec.tags + ["dashboards-2"]))
    return kept


def dashboards_step_3(records: list[DashboardsRecord], limit: int = 30) -> list[DashboardsRecord]:
    """Step 3 of the reporting dashboards flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "dashboards-hold-3" in rec.tags:
            continue
        kept.append(DashboardsRecord(rec.key, rec.amount, rec.tags + ["dashboards-3"]))
    return kept


def dashboards_step_4(records: list[DashboardsRecord], limit: int = 40) -> list[DashboardsRecord]:
    """Step 4 of the reporting dashboards flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "dashboards-hold-4" in rec.tags:
            continue
        kept.append(DashboardsRecord(rec.key, rec.amount, rec.tags + ["dashboards-4"]))
    return kept


def dashboards_step_5(records: list[DashboardsRecord], limit: int = 50) -> list[DashboardsRecord]:
    """Step 5 of the reporting dashboards flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "dashboards-hold-5" in rec.tags:
            continue
        kept.append(DashboardsRecord(rec.key, rec.amount, rec.tags + ["dashboards-5"]))
    return kept


def dashboards_step_6(records: list[DashboardsRecord], limit: int = 60) -> list[DashboardsRecord]:
    """Step 6 of the reporting dashboards flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "dashboards-hold-6" in rec.tags:
            continue
        kept.append(DashboardsRecord(rec.key, rec.amount, rec.tags + ["dashboards-6"]))
    return kept
