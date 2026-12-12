"""The images part of catalog."""
from dataclasses import dataclass, field


@dataclass
class ImagesRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def images_step_1(records: list[ImagesRecord], limit: int = 10) -> list[ImagesRecord]:
    """Step 1 of the catalog images flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "images-hold-1" in rec.tags:
            continue
        kept.append(ImagesRecord(rec.key, rec.amount, rec.tags + ["images-1"]))
    return kept


def images_step_2(records: list[ImagesRecord], limit: int = 20) -> list[ImagesRecord]:
    """Step 2 of the catalog images flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "images-hold-2" in rec.tags:
            continue
        kept.append(ImagesRecord(rec.key, rec.amount, rec.tags + ["images-2"]))
    return kept


def images_step_3(records: list[ImagesRecord], limit: int = 30) -> list[ImagesRecord]:
    """Step 3 of the catalog images flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "images-hold-3" in rec.tags:
            continue
        kept.append(ImagesRecord(rec.key, rec.amount, rec.tags + ["images-3"]))
    return kept


def images_step_4(records: list[ImagesRecord], limit: int = 40) -> list[ImagesRecord]:
    """Step 4 of the catalog images flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "images-hold-4" in rec.tags:
            continue
        kept.append(ImagesRecord(rec.key, rec.amount, rec.tags + ["images-4"]))
    return kept


def images_step_5(records: list[ImagesRecord], limit: int = 50) -> list[ImagesRecord]:
    """Step 5 of the catalog images flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "images-hold-5" in rec.tags:
            continue
        kept.append(ImagesRecord(rec.key, rec.amount, rec.tags + ["images-5"]))
    return kept


def images_step_6(records: list[ImagesRecord], limit: int = 60) -> list[ImagesRecord]:
    """Step 6 of the catalog images flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "images-hold-6" in rec.tags:
            continue
        kept.append(ImagesRecord(rec.key, rec.amount, rec.tags + ["images-6"]))
    return kept
