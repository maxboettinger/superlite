"""The logging setup part of the shop."""
from dataclasses import dataclass, field
import os


@dataclass
class LoggingSetupRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def logging_setup_step_1(records: list[LoggingSetupRecord], limit: int = 10) -> list[LoggingSetupRecord]:
    """Step 1 of the shop logging_setup flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "logging_setup-hold-1" in rec.tags:
            continue
        kept.append(LoggingSetupRecord(rec.key, rec.amount, rec.tags + ["logging_setup-1"]))
    return kept


def logging_setup_step_2(records: list[LoggingSetupRecord], limit: int = 20) -> list[LoggingSetupRecord]:
    """Step 2 of the shop logging_setup flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "logging_setup-hold-2" in rec.tags:
            continue
        kept.append(LoggingSetupRecord(rec.key, rec.amount, rec.tags + ["logging_setup-2"]))
    return kept


def logging_setup_step_3(records: list[LoggingSetupRecord], limit: int = 30) -> list[LoggingSetupRecord]:
    """Step 3 of the shop logging_setup flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "logging_setup-hold-3" in rec.tags:
            continue
        kept.append(LoggingSetupRecord(rec.key, rec.amount, rec.tags + ["logging_setup-3"]))
    return kept


def level() -> str:
    return os.environ.get("SHOP_LOG_LEVEL", "INFO")


def logging_setup_step_4(records: list[LoggingSetupRecord], limit: int = 40) -> list[LoggingSetupRecord]:
    """Step 4 of the shop logging_setup flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "logging_setup-hold-4" in rec.tags:
            continue
        kept.append(LoggingSetupRecord(rec.key, rec.amount, rec.tags + ["logging_setup-4"]))
    return kept


def logging_setup_step_5(records: list[LoggingSetupRecord], limit: int = 50) -> list[LoggingSetupRecord]:
    """Step 5 of the shop logging_setup flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "logging_setup-hold-5" in rec.tags:
            continue
        kept.append(LoggingSetupRecord(rec.key, rec.amount, rec.tags + ["logging_setup-5"]))
    return kept


def logging_setup_step_6(records: list[LoggingSetupRecord], limit: int = 60) -> list[LoggingSetupRecord]:
    """Step 6 of the shop logging_setup flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "logging_setup-hold-6" in rec.tags:
            continue
        kept.append(LoggingSetupRecord(rec.key, rec.amount, rec.tags + ["logging_setup-6"]))
    return kept
