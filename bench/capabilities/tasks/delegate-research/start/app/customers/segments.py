"""The segments part of customers."""
from dataclasses import dataclass, field


@dataclass
class SegmentsRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def segments_step_1(records: list[SegmentsRecord], limit: int = 10) -> list[SegmentsRecord]:
    """Step 1 of the customers segments flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "segments-hold-1" in rec.tags:
            continue
        kept.append(SegmentsRecord(rec.key, rec.amount, rec.tags + ["segments-1"]))
    return kept


def segments_step_2(records: list[SegmentsRecord], limit: int = 20) -> list[SegmentsRecord]:
    """Step 2 of the customers segments flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "segments-hold-2" in rec.tags:
            continue
        kept.append(SegmentsRecord(rec.key, rec.amount, rec.tags + ["segments-2"]))
    return kept


def segments_step_3(records: list[SegmentsRecord], limit: int = 30) -> list[SegmentsRecord]:
    """Step 3 of the customers segments flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "segments-hold-3" in rec.tags:
            continue
        kept.append(SegmentsRecord(rec.key, rec.amount, rec.tags + ["segments-3"]))
    return kept


def segments_step_4(records: list[SegmentsRecord], limit: int = 40) -> list[SegmentsRecord]:
    """Step 4 of the customers segments flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "segments-hold-4" in rec.tags:
            continue
        kept.append(SegmentsRecord(rec.key, rec.amount, rec.tags + ["segments-4"]))
    return kept


def segments_step_5(records: list[SegmentsRecord], limit: int = 50) -> list[SegmentsRecord]:
    """Step 5 of the customers segments flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "segments-hold-5" in rec.tags:
            continue
        kept.append(SegmentsRecord(rec.key, rec.amount, rec.tags + ["segments-5"]))
    return kept


def segments_step_6(records: list[SegmentsRecord], limit: int = 60) -> list[SegmentsRecord]:
    """Step 6 of the customers segments flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "segments-hold-6" in rec.tags:
            continue
        kept.append(SegmentsRecord(rec.key, rec.amount, rec.tags + ["segments-6"]))
    return kept
