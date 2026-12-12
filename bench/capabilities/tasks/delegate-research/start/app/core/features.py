"""The features part of core."""
from dataclasses import dataclass, field
import os


@dataclass
class FeaturesRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def features_step_1(records: list[FeaturesRecord], limit: int = 10) -> list[FeaturesRecord]:
    """Step 1 of the core features flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "features-hold-1" in rec.tags:
            continue
        kept.append(FeaturesRecord(rec.key, rec.amount, rec.tags + ["features-1"]))
    return kept


def features_step_2(records: list[FeaturesRecord], limit: int = 20) -> list[FeaturesRecord]:
    """Step 2 of the core features flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "features-hold-2" in rec.tags:
            continue
        kept.append(FeaturesRecord(rec.key, rec.amount, rec.tags + ["features-2"]))
    return kept


def features_step_3(records: list[FeaturesRecord], limit: int = 30) -> list[FeaturesRecord]:
    """Step 3 of the core features flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "features-hold-3" in rec.tags:
            continue
        kept.append(FeaturesRecord(rec.key, rec.amount, rec.tags + ["features-3"]))
    return kept


def flags() -> dict[str, bool]:
    """Feature switches: SHOP_FEATURE_<NAME>=1 turns NAME on."""
    return {k[len("SHOP_FEATURE_"):].lower(): v == "1" for k, v in os.environ.items() if k.startswith("SHOP_FEATURE_")}


def features_step_4(records: list[FeaturesRecord], limit: int = 40) -> list[FeaturesRecord]:
    """Step 4 of the core features flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "features-hold-4" in rec.tags:
            continue
        kept.append(FeaturesRecord(rec.key, rec.amount, rec.tags + ["features-4"]))
    return kept


def features_step_5(records: list[FeaturesRecord], limit: int = 50) -> list[FeaturesRecord]:
    """Step 5 of the core features flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "features-hold-5" in rec.tags:
            continue
        kept.append(FeaturesRecord(rec.key, rec.amount, rec.tags + ["features-5"]))
    return kept


def features_step_6(records: list[FeaturesRecord], limit: int = 60) -> list[FeaturesRecord]:
    """Step 6 of the core features flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "features-hold-6" in rec.tags:
            continue
        kept.append(FeaturesRecord(rec.key, rec.amount, rec.tags + ["features-6"]))
    return kept
