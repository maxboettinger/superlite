"""The export part of reporting."""
from dataclasses import dataclass, field
import os


@dataclass
class ExportRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def export_step_1(records: list[ExportRecord], limit: int = 10) -> list[ExportRecord]:
    """Step 1 of the reporting export flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "export-hold-1" in rec.tags:
            continue
        kept.append(ExportRecord(rec.key, rec.amount, rec.tags + ["export-1"]))
    return kept


def export_step_2(records: list[ExportRecord], limit: int = 20) -> list[ExportRecord]:
    """Step 2 of the reporting export flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "export-hold-2" in rec.tags:
            continue
        kept.append(ExportRecord(rec.key, rec.amount, rec.tags + ["export-2"]))
    return kept


def export_step_3(records: list[ExportRecord], limit: int = 30) -> list[ExportRecord]:
    """Step 3 of the reporting export flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "export-hold-3" in rec.tags:
            continue
        kept.append(ExportRecord(rec.key, rec.amount, rec.tags + ["export-3"]))
    return kept


def bucket() -> str | None:
    """Where nightly exports go; None keeps them local."""
    return os.getenv("EXPORT_BUCKET")


def export_step_4(records: list[ExportRecord], limit: int = 40) -> list[ExportRecord]:
    """Step 4 of the reporting export flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "export-hold-4" in rec.tags:
            continue
        kept.append(ExportRecord(rec.key, rec.amount, rec.tags + ["export-4"]))
    return kept


def export_step_5(records: list[ExportRecord], limit: int = 50) -> list[ExportRecord]:
    """Step 5 of the reporting export flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "export-hold-5" in rec.tags:
            continue
        kept.append(ExportRecord(rec.key, rec.amount, rec.tags + ["export-5"]))
    return kept


def export_step_6(records: list[ExportRecord], limit: int = 60) -> list[ExportRecord]:
    """Step 6 of the reporting export flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "export-hold-6" in rec.tags:
            continue
        kept.append(ExportRecord(rec.key, rec.amount, rec.tags + ["export-6"]))
    return kept
