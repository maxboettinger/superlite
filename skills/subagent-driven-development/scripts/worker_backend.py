#!/usr/bin/env python3
"""The worker backend seam: what a fleet does with a worker, behind one protocol (herdr panes today, T3 threads next).

    worker_backend.get("herdr" | "t3")        the backend object, built by the factory registered under that name
    worker_backend.register(name, factory)    add or replace a backend: factory(client) -> WorkerBackend
    worker_backend.for_run(sd) / for_worker(w) the backend a run or a worker record names (`backend` key; none means herdr)
    worker_backend.states(sds)                one state map over every run in SDS
    worker_backend.lookup(states, listed, sd, wid, w)   one worker's state from that map

A worker's state key is its agent name (herdr) or `t3:<threadId>` (T3).
This module imports no backend: `_fleet_adapters` holds HerdrBackend and T3Backend and registers both when it loads
(fleet_io imports it), so a process that never loaded it gets the ValueError of an unknown backend (W3-B).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fleet_state as fs  # noqa: E402
import state  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Callable, Container, Mapping, Sequence
    from types import ModuleType

NAMES = ("herdr", "t3")


class WorkerBackend(Protocol):
    name: str

    def spawn(self, sd: Path, plan: str | Path, tier: str | None, project: str | Path, cfg: dict[str, Any] | None, env: Mapping[str, str] | None, role: str, after: Exception | None, **kw: Any) -> dict[str, Any]: ...  # noqa: ANN401

    def send(self, sd: Path, wid: str, w: Mapping[str, Any], label: str, msg: str, sent: int, was_busy: bool = False, claimed: bool = True) -> None: ...

    def took(self, sd: Path, wid: str, w: Mapping[str, Any], sent: int) -> bool: ...

    def states(self, sds: Sequence[Path]) -> tuple[dict[str, str], bool]: ...

    def key(self, sd: Path, wid: str, w: Mapping[str, Any]) -> str: ...

    def gone(self, sd: Path, wid: str, w: Mapping[str, Any]) -> bool: ...

    def stop(self, sd: Path, wid: str, w: Mapping[str, Any]) -> str: ...  # "stopped" or "stopping"

    def read(self, sd: Path, wid: str, w: Mapping[str, Any], lines: int = 40, source: str = "visible") -> str: ...

    def blocked_why(self, sd: Path, wid: str, w: Mapping[str, Any]) -> str: ...

    def label(self, sd: Path, wid: str, text: str, timeout_ms: int | None = None) -> bool: ...

    def live(self, own: Container[str]) -> dict[str, int]: ...


def of_run(sd: str | Path) -> str:  # the backend a run's fleet.json names; none means herdr
    return str(fs.load(sd).get("backend") or "herdr")


def of_worker(w: Mapping[str, Any]) -> str:
    return str(w.get("backend") or "herdr")


_BACKENDS: dict[str, Callable[[ModuleType | None], WorkerBackend]] = {}  # name -> factory(client); the client is herdr's test double


def register(name: str, factory: Callable[[ModuleType | None], WorkerBackend]) -> None:  # a later call for the same name replaces it
    _BACKENDS[name] = factory


def get(name: str, client: ModuleType | None = None) -> WorkerBackend:  # ValueError for a name that is no backend
    factory = _BACKENDS.get(name)
    if factory is None:
        raise ValueError(f"unknown worker backend {name!r}: use one of {', '.join(NAMES)}")
    return factory(client)


def for_worker(w: Mapping[str, Any], client: ModuleType | None = None) -> WorkerBackend:
    return get(of_worker(w), client)


def for_run(sd: str | Path, client: ModuleType | None = None) -> WorkerBackend:
    return get(of_run(sd), client)


def _wants_t3(sds: Sequence[str | Path]) -> bool:  # whether a run holds a worker that is not stopped and lives on T3
    return any(of_worker(w) == "t3" and w.get("state") != "stopped" for sd in sds for w in fs.load(sd)["workers"].values())


def states(sds: Sequence[str | Path], client: ModuleType | None = None) -> tuple[dict[str, str], bool]:  # (key -> state, herdr listed): herdr is asked once, T3 only for a run with a live T3 worker
    paths = [Path(s) for s in sds]
    out, listed = get("herdr", client).states(paths)
    if _wants_t3(paths):
        t3, _ = get("t3", client).states(paths)
        out = {**out, **t3}
    return out, listed


def lookup(states: Mapping[str, str], listed: bool, sd: str | Path, wid: str, w: Mapping[str, Any]) -> tuple[str | None, bool]:  # (state, known): a T3 `gone` is known with no state, a missing or `unknown` one is not known
    if of_worker(w) == "t3":
        s = states.get(f"t3:{w.get('thread')}")
        if s is None or s == "unknown":
            return None, False
        return (None, True) if s == "gone" else (s, True)
    if not listed:
        return None, False
    return states.get(fs.name_of(sd, wid, w)), True


def live_by_account(own: Container[str], client: ModuleType | None = None) -> dict[str, int]:  # herdr's live workers per account, plus T3's when the registry holds a worker
    out = dict(get("herdr", client).live(own))
    reg = state.home() / "harness" / "workers"
    try:
        has = any(d.name != "by-thread" and d.is_dir() for d in reg.iterdir())
    except OSError:
        has = False
    if has:
        for account, n in get("t3").live(own).items():
            out[account] = out.get(account, 0) + n
    return out
