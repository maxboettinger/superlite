"""The config part of the shop."""
from dataclasses import dataclass, field
import os


@dataclass
class ConfigRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def config_step_1(records: list[ConfigRecord], limit: int = 10) -> list[ConfigRecord]:
    """Step 1 of the shop config flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "config-hold-1" in rec.tags:
            continue
        kept.append(ConfigRecord(rec.key, rec.amount, rec.tags + ["config-1"]))
    return kept


def config_step_2(records: list[ConfigRecord], limit: int = 20) -> list[ConfigRecord]:
    """Step 2 of the shop config flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "config-hold-2" in rec.tags:
            continue
        kept.append(ConfigRecord(rec.key, rec.amount, rec.tags + ["config-2"]))
    return kept


def config_step_3(records: list[ConfigRecord], limit: int = 30) -> list[ConfigRecord]:
    """Step 3 of the shop config flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "config-hold-3" in rec.tags:
            continue
        kept.append(ConfigRecord(rec.key, rec.amount, rec.tags + ["config-3"]))
    return kept


def setting(name: str, default: str | None = None) -> str | None:
    """Every SHOP_ setting goes through here: setting("PORT") reads SHOP_PORT."""
    return os.environ.get(f"SHOP_{name}", default)


def config_step_4(records: list[ConfigRecord], limit: int = 40) -> list[ConfigRecord]:
    """Step 4 of the shop config flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "config-hold-4" in rec.tags:
            continue
        kept.append(ConfigRecord(rec.key, rec.amount, rec.tags + ["config-4"]))
    return kept


def config_step_5(records: list[ConfigRecord], limit: int = 50) -> list[ConfigRecord]:
    """Step 5 of the shop config flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "config-hold-5" in rec.tags:
            continue
        kept.append(ConfigRecord(rec.key, rec.amount, rec.tags + ["config-5"]))
    return kept


def config_step_6(records: list[ConfigRecord], limit: int = 60) -> list[ConfigRecord]:
    """Step 6 of the shop config flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "config-hold-6" in rec.tags:
            continue
        kept.append(ConfigRecord(rec.key, rec.amount, rec.tags + ["config-6"]))
    return kept
