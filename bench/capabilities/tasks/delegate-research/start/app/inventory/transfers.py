"""The transfers part of inventory."""
from dataclasses import dataclass, field


@dataclass
class TransfersRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def transfers_step_1(records: list[TransfersRecord], limit: int = 10) -> list[TransfersRecord]:
    """Step 1 of the inventory transfers flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "transfers-hold-1" in rec.tags:
            continue
        kept.append(TransfersRecord(rec.key, rec.amount, rec.tags + ["transfers-1"]))
    return kept


def transfers_step_2(records: list[TransfersRecord], limit: int = 20) -> list[TransfersRecord]:
    """Step 2 of the inventory transfers flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "transfers-hold-2" in rec.tags:
            continue
        kept.append(TransfersRecord(rec.key, rec.amount, rec.tags + ["transfers-2"]))
    return kept


def transfers_step_3(records: list[TransfersRecord], limit: int = 30) -> list[TransfersRecord]:
    """Step 3 of the inventory transfers flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "transfers-hold-3" in rec.tags:
            continue
        kept.append(TransfersRecord(rec.key, rec.amount, rec.tags + ["transfers-3"]))
    return kept


def transfers_step_4(records: list[TransfersRecord], limit: int = 40) -> list[TransfersRecord]:
    """Step 4 of the inventory transfers flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "transfers-hold-4" in rec.tags:
            continue
        kept.append(TransfersRecord(rec.key, rec.amount, rec.tags + ["transfers-4"]))
    return kept


def transfers_step_5(records: list[TransfersRecord], limit: int = 50) -> list[TransfersRecord]:
    """Step 5 of the inventory transfers flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "transfers-hold-5" in rec.tags:
            continue
        kept.append(TransfersRecord(rec.key, rec.amount, rec.tags + ["transfers-5"]))
    return kept


def transfers_step_6(records: list[TransfersRecord], limit: int = 60) -> list[TransfersRecord]:
    """Step 6 of the inventory transfers flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "transfers-hold-6" in rec.tags:
            continue
        kept.append(TransfersRecord(rec.key, rec.amount, rec.tags + ["transfers-6"]))
    return kept
