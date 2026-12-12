"""The errors part of api."""
from dataclasses import dataclass, field


@dataclass
class ErrorsRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def errors_step_1(records: list[ErrorsRecord], limit: int = 10) -> list[ErrorsRecord]:
    """Step 1 of the api errors flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "errors-hold-1" in rec.tags:
            continue
        kept.append(ErrorsRecord(rec.key, rec.amount, rec.tags + ["errors-1"]))
    return kept


def errors_step_2(records: list[ErrorsRecord], limit: int = 20) -> list[ErrorsRecord]:
    """Step 2 of the api errors flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "errors-hold-2" in rec.tags:
            continue
        kept.append(ErrorsRecord(rec.key, rec.amount, rec.tags + ["errors-2"]))
    return kept


def errors_step_3(records: list[ErrorsRecord], limit: int = 30) -> list[ErrorsRecord]:
    """Step 3 of the api errors flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "errors-hold-3" in rec.tags:
            continue
        kept.append(ErrorsRecord(rec.key, rec.amount, rec.tags + ["errors-3"]))
    return kept


def errors_step_4(records: list[ErrorsRecord], limit: int = 40) -> list[ErrorsRecord]:
    """Step 4 of the api errors flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "errors-hold-4" in rec.tags:
            continue
        kept.append(ErrorsRecord(rec.key, rec.amount, rec.tags + ["errors-4"]))
    return kept


def errors_step_5(records: list[ErrorsRecord], limit: int = 50) -> list[ErrorsRecord]:
    """Step 5 of the api errors flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "errors-hold-5" in rec.tags:
            continue
        kept.append(ErrorsRecord(rec.key, rec.amount, rec.tags + ["errors-5"]))
    return kept


def errors_step_6(records: list[ErrorsRecord], limit: int = 60) -> list[ErrorsRecord]:
    """Step 6 of the api errors flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "errors-hold-6" in rec.tags:
            continue
        kept.append(ErrorsRecord(rec.key, rec.amount, rec.tags + ["errors-6"]))
    return kept
