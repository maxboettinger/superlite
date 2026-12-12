"""The crm part of integrations."""
from dataclasses import dataclass, field


@dataclass
class CrmRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def crm_step_1(records: list[CrmRecord], limit: int = 10) -> list[CrmRecord]:
    """Step 1 of the integrations crm flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "crm-hold-1" in rec.tags:
            continue
        kept.append(CrmRecord(rec.key, rec.amount, rec.tags + ["crm-1"]))
    return kept


def crm_step_2(records: list[CrmRecord], limit: int = 20) -> list[CrmRecord]:
    """Step 2 of the integrations crm flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "crm-hold-2" in rec.tags:
            continue
        kept.append(CrmRecord(rec.key, rec.amount, rec.tags + ["crm-2"]))
    return kept


def crm_step_3(records: list[CrmRecord], limit: int = 30) -> list[CrmRecord]:
    """Step 3 of the integrations crm flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "crm-hold-3" in rec.tags:
            continue
        kept.append(CrmRecord(rec.key, rec.amount, rec.tags + ["crm-3"]))
    return kept


def crm_step_4(records: list[CrmRecord], limit: int = 40) -> list[CrmRecord]:
    """Step 4 of the integrations crm flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "crm-hold-4" in rec.tags:
            continue
        kept.append(CrmRecord(rec.key, rec.amount, rec.tags + ["crm-4"]))
    return kept


def crm_step_5(records: list[CrmRecord], limit: int = 50) -> list[CrmRecord]:
    """Step 5 of the integrations crm flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "crm-hold-5" in rec.tags:
            continue
        kept.append(CrmRecord(rec.key, rec.amount, rec.tags + ["crm-5"]))
    return kept


def crm_step_6(records: list[CrmRecord], limit: int = 60) -> list[CrmRecord]:
    """Step 6 of the integrations crm flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "crm-hold-6" in rec.tags:
            continue
        kept.append(CrmRecord(rec.key, rec.amount, rec.tags + ["crm-6"]))
    return kept
