"""Shared types, ids and files of the guard replay corpus (#1533, D1)."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, TextIO

SCORED: dict[str, str] = {
    "research-bash": "researcher-bash",
    "kill-pattern": "block-unsafe-kill",
    "worker-git": "block-unsafe-kill",
    "worker-ps": "block-unsafe-kill",
}
ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DIR = Path.home() / ".superlite" / "hillclimb" / "guard"


@dataclass(frozen=True)
class Fixture:
    tool: str
    command: str
    role: str | None = None
    worker: str | None = None
    agent_type: str | None = None
    agent_id: str | None = None


@dataclass(frozen=True)
class Entry:
    id: str
    rule: str
    hook: str
    target: str
    segment_only: bool
    fixture: Fixture


@dataclass(frozen=True)
class Refusal:
    hook: str
    rule: str | None
    target: str | None


@dataclass(frozen=True)
class HookRun:
    hook: str
    exit: int
    ms: float
    refused: bool
    crash: str | None


@dataclass(frozen=True)
class Outcome:
    runs: tuple[HookRun, ...]
    refusals: tuple[Refusal, ...]

    @property
    def refused(self) -> bool:
        return any(run.refused for run in self.runs)

    @property
    def crash(self) -> str | None:
        return next((run.crash for run in self.runs if run.crash is not None), None)


def entry_id(rule: str, role: str | None, tool: str, command: str) -> str:
    blob = json.dumps([rule, role, tool, command]).encode()
    return hashlib.sha256(blob).hexdigest()[:16]


def fixture_for(rule: str, role: str | None, worker: str | None, tool: str, command: str) -> Fixture:
    agent_type = agent_id = None
    if rule == "research-bash" or role == "research":
        agent_type = "superlite:researcher"
        # A research fleet worker is its own session, so it carries no subagent id.
        if role != "research":
            agent_id = "guard-replay-agent"
    return Fixture(tool, command, role, worker, agent_type, agent_id)


def entry_to_row(e: Entry) -> dict[str, Any]:
    return asdict(e)


def entry_from_row(row: dict[str, Any]) -> Entry:
    fields: dict[str, Any] = {**row, "fixture": Fixture(**row["fixture"])}
    return Entry(**fields)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


@contextmanager
def _private_temp(path: Path) -> Generator[TextIO, None, None]:
    """Yield a fresh private temp file next to `path`; replace `path` with it on success, remove it on failure."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # A unique name per write, so overlapping writers never share one temp file.
    fd, name = tempfile.mkstemp(dir=path.parent, prefix="." + path.name + ".", suffix=".tmp")
    try:
        # Private before the first byte lands, also in a folder that already existed with wider modes.
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            yield f
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def write_private(path: Path, text: str) -> None:
    with _private_temp(path) as f:
        f.write(text)


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    # Streams rows into the private temp file; write_private takes the same path for a whole text.
    with _private_temp(path) as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
