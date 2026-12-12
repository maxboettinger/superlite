"""The server part of api."""
from dataclasses import dataclass, field
from app.config import setting


@dataclass
class ServerRecord:
    key: str
    amount: int = 0
    tags: list[str] = field(default_factory=list)


def server_step_1(records: list[ServerRecord], limit: int = 10) -> list[ServerRecord]:
    """Step 1 of the api server flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "server-hold-1" in rec.tags:
            continue
        kept.append(ServerRecord(rec.key, rec.amount, rec.tags + ["server-1"]))
    return kept


def server_step_2(records: list[ServerRecord], limit: int = 20) -> list[ServerRecord]:
    """Step 2 of the api server flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "server-hold-2" in rec.tags:
            continue
        kept.append(ServerRecord(rec.key, rec.amount, rec.tags + ["server-2"]))
    return kept


def server_step_3(records: list[ServerRecord], limit: int = 30) -> list[ServerRecord]:
    """Step 3 of the api server flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "server-hold-3" in rec.tags:
            continue
        kept.append(ServerRecord(rec.key, rec.amount, rec.tags + ["server-3"]))
    return kept


def bind() -> tuple[str, int]:
    """Where the HTTP server listens."""
    return setting("BIND_HOST", "127.0.0.1"), int(setting("PORT", "8080"))


def server_step_4(records: list[ServerRecord], limit: int = 40) -> list[ServerRecord]:
    """Step 4 of the api server flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "server-hold-4" in rec.tags:
            continue
        kept.append(ServerRecord(rec.key, rec.amount, rec.tags + ["server-4"]))
    return kept


def server_step_5(records: list[ServerRecord], limit: int = 50) -> list[ServerRecord]:
    """Step 5 of the api server flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "server-hold-5" in rec.tags:
            continue
        kept.append(ServerRecord(rec.key, rec.amount, rec.tags + ["server-5"]))
    return kept


def server_step_6(records: list[ServerRecord], limit: int = 60) -> list[ServerRecord]:
    """Step 6 of the api server flow: keep records under the limit and tag them."""
    kept = []
    for rec in records:
        if rec.amount > limit:
            continue
        if "server-hold-6" in rec.tags:
            continue
        kept.append(ServerRecord(rec.key, rec.amount, rec.tags + ["server-6"]))
    return kept
