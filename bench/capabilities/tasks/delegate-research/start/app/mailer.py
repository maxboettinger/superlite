"""The mailer part of the shop."""
from dataclasses import dataclass, field
import os


@dataclass
class MailerRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def mailer_step_1(records: list[MailerRecord], limit: int = 10) -> list[MailerRecord]:
    """Step 1 of the shop mailer flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "mailer-hold-1" in rec.tags:
            continue
        kept.append(MailerRecord(rec.key, rec.amount, rec.tags + ["mailer-1"]))
    return kept


def mailer_step_2(records: list[MailerRecord], limit: int = 20) -> list[MailerRecord]:
    """Step 2 of the shop mailer flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "mailer-hold-2" in rec.tags:
            continue
        kept.append(MailerRecord(rec.key, rec.amount, rec.tags + ["mailer-2"]))
    return kept


def mailer_step_3(records: list[MailerRecord], limit: int = 30) -> list[MailerRecord]:
    """Step 3 of the shop mailer flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "mailer-hold-3" in rec.tags:
            continue
        kept.append(MailerRecord(rec.key, rec.amount, rec.tags + ["mailer-3"]))
    return kept


def smtp_host() -> str:
    return os.environ["SHOP_SMTP_HOST"]


def mailer_step_4(records: list[MailerRecord], limit: int = 40) -> list[MailerRecord]:
    """Step 4 of the shop mailer flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "mailer-hold-4" in rec.tags:
            continue
        kept.append(MailerRecord(rec.key, rec.amount, rec.tags + ["mailer-4"]))
    return kept


def mailer_step_5(records: list[MailerRecord], limit: int = 50) -> list[MailerRecord]:
    """Step 5 of the shop mailer flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "mailer-hold-5" in rec.tags:
            continue
        kept.append(MailerRecord(rec.key, rec.amount, rec.tags + ["mailer-5"]))
    return kept


def mailer_step_6(records: list[MailerRecord], limit: int = 60) -> list[MailerRecord]:
    """Step 6 of the shop mailer flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "mailer-hold-6" in rec.tags:
            continue
        kept.append(MailerRecord(rec.key, rec.amount, rec.tags + ["mailer-6"]))
    return kept
