"""The audits part of reporting."""
from dataclasses import dataclass, field


@dataclass
class AuditsRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def audits_step_1(records: list[AuditsRecord], limit: int = 10) -> list[AuditsRecord]:
    """Step 1 of the reporting audits flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "audits-hold-1" in rec.tags:
            continue
        kept.append(AuditsRecord(rec.key, rec.amount, rec.tags + ["audits-1"]))
    return kept


def audits_step_2(records: list[AuditsRecord], limit: int = 20) -> list[AuditsRecord]:
    """Step 2 of the reporting audits flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "audits-hold-2" in rec.tags:
            continue
        kept.append(AuditsRecord(rec.key, rec.amount, rec.tags + ["audits-2"]))
    return kept


def audits_step_3(records: list[AuditsRecord], limit: int = 30) -> list[AuditsRecord]:
    """Step 3 of the reporting audits flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "audits-hold-3" in rec.tags:
            continue
        kept.append(AuditsRecord(rec.key, rec.amount, rec.tags + ["audits-3"]))
    return kept


def audits_step_4(records: list[AuditsRecord], limit: int = 40) -> list[AuditsRecord]:
    """Step 4 of the reporting audits flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "audits-hold-4" in rec.tags:
            continue
        kept.append(AuditsRecord(rec.key, rec.amount, rec.tags + ["audits-4"]))
    return kept


def audits_step_5(records: list[AuditsRecord], limit: int = 50) -> list[AuditsRecord]:
    """Step 5 of the reporting audits flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "audits-hold-5" in rec.tags:
            continue
        kept.append(AuditsRecord(rec.key, rec.amount, rec.tags + ["audits-5"]))
    return kept


def audits_step_6(records: list[AuditsRecord], limit: int = 60) -> list[AuditsRecord]:
    """Step 6 of the reporting audits flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "audits-hold-6" in rec.tags:
            continue
        kept.append(AuditsRecord(rec.key, rec.amount, rec.tags + ["audits-6"]))
    return kept
