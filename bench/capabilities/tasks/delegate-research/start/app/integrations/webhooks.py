"""The webhooks part of integrations."""
from dataclasses import dataclass, field


@dataclass
class WebhooksRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def webhooks_step_1(records: list[WebhooksRecord], limit: int = 10) -> list[WebhooksRecord]:
    """Step 1 of the integrations webhooks flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "webhooks-hold-1" in rec.tags:
            continue
        kept.append(WebhooksRecord(rec.key, rec.amount, rec.tags + ["webhooks-1"]))
    return kept


def webhooks_step_2(records: list[WebhooksRecord], limit: int = 20) -> list[WebhooksRecord]:
    """Step 2 of the integrations webhooks flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "webhooks-hold-2" in rec.tags:
            continue
        kept.append(WebhooksRecord(rec.key, rec.amount, rec.tags + ["webhooks-2"]))
    return kept


def webhooks_step_3(records: list[WebhooksRecord], limit: int = 30) -> list[WebhooksRecord]:
    """Step 3 of the integrations webhooks flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "webhooks-hold-3" in rec.tags:
            continue
        kept.append(WebhooksRecord(rec.key, rec.amount, rec.tags + ["webhooks-3"]))
    return kept


def webhooks_step_4(records: list[WebhooksRecord], limit: int = 40) -> list[WebhooksRecord]:
    """Step 4 of the integrations webhooks flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "webhooks-hold-4" in rec.tags:
            continue
        kept.append(WebhooksRecord(rec.key, rec.amount, rec.tags + ["webhooks-4"]))
    return kept


def webhooks_step_5(records: list[WebhooksRecord], limit: int = 50) -> list[WebhooksRecord]:
    """Step 5 of the integrations webhooks flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "webhooks-hold-5" in rec.tags:
            continue
        kept.append(WebhooksRecord(rec.key, rec.amount, rec.tags + ["webhooks-5"]))
    return kept


def webhooks_step_6(records: list[WebhooksRecord], limit: int = 60) -> list[WebhooksRecord]:
    """Step 6 of the integrations webhooks flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "webhooks-hold-6" in rec.tags:
            continue
        kept.append(WebhooksRecord(rec.key, rec.amount, rec.tags + ["webhooks-6"]))
    return kept
