"""The auth part of api."""
from dataclasses import dataclass, field
import os


@dataclass
class AuthRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def auth_step_1(records: list[AuthRecord], limit: int = 10) -> list[AuthRecord]:
    """Step 1 of the api auth flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "auth-hold-1" in rec.tags:
            continue
        kept.append(AuthRecord(rec.key, rec.amount, rec.tags + ["auth-1"]))
    return kept


def auth_step_2(records: list[AuthRecord], limit: int = 20) -> list[AuthRecord]:
    """Step 2 of the api auth flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "auth-hold-2" in rec.tags:
            continue
        kept.append(AuthRecord(rec.key, rec.amount, rec.tags + ["auth-2"]))
    return kept


def auth_step_3(records: list[AuthRecord], limit: int = 30) -> list[AuthRecord]:
    """Step 3 of the api auth flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "auth-hold-3" in rec.tags:
            continue
        kept.append(AuthRecord(rec.key, rec.amount, rec.tags + ["auth-3"]))
    return kept


def token_ttl() -> int:
    os.environ.setdefault("SHOP_JWT_TTL", "3600")
    return int(os.environ["SHOP_JWT_TTL"])


def signing_secret() -> str:
    return os.getenv("SHOP_JWT_SECRET") or "dev-secret"


def auth_step_4(records: list[AuthRecord], limit: int = 40) -> list[AuthRecord]:
    """Step 4 of the api auth flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "auth-hold-4" in rec.tags:
            continue
        kept.append(AuthRecord(rec.key, rec.amount, rec.tags + ["auth-4"]))
    return kept


def auth_step_5(records: list[AuthRecord], limit: int = 50) -> list[AuthRecord]:
    """Step 5 of the api auth flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "auth-hold-5" in rec.tags:
            continue
        kept.append(AuthRecord(rec.key, rec.amount, rec.tags + ["auth-5"]))
    return kept


def auth_step_6(records: list[AuthRecord], limit: int = 60) -> list[AuthRecord]:
    """Step 6 of the api auth flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "auth-hold-6" in rec.tags:
            continue
        kept.append(AuthRecord(rec.key, rec.amount, rec.tags + ["auth-6"]))
    return kept
