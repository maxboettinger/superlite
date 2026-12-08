#!/usr/bin/env python3
"""The worker backend seam: what a fleet does with a worker, behind one protocol (herdr panes today, T3 threads next).

    worker_backend.get("herdr" | "t3")        the backend object
    worker_backend.for_run(sd) / for_worker(w) the backend a run or a worker record names (`backend` key; none means herdr)
    worker_backend.states(sds)                one state map over every run in SDS
    worker_backend.lookup(states, listed, sd, wid, w)   one worker's state from that map

`HerdrBackend` adds no herdr logic: each method calls the existing function in `fleet` or `fleet_io`, so their monkeypatches keep working.
A worker's state key is its agent name (herdr) or `t3:<threadId>` (T3).
"""

# Complexity notation:
# w = workers in a run, r = runs, a = agents herdr lists

from __future__ import annotations  # O(1)

import importlib  # O(1)
import sys  # O(1)
from pathlib import Path  # O(1)
from typing import TYPE_CHECKING, Any, Protocol, cast  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import fleet_state as fs  # noqa: E402 | O(1)
import herdr_client  # noqa: E402 | O(1)
import state  # noqa: E402 | O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Container, Mapping, Sequence  # O(1)
    from types import ModuleType  # O(1)

NAMES = ("herdr", "t3")  # O(1)


class WorkerBackend(Protocol):  # O(1)
    name: str  # O(1)

    def spawn(self, sd: Path, plan: str | Path, tier: str | None, project: str | Path, cfg: dict[str, Any] | None, env: Mapping[str, str] | None, role: str, after: Exception | None, **kw: Any) -> dict[str, Any]: ...  # noqa: ANN401 | O(1)

    def send(self, sd: Path, wid: str, w: Mapping[str, Any], label: str, msg: str, sent: int, was_busy: bool = False, claimed: bool = True) -> None: ...  # O(1)

    def took(self, sd: Path, wid: str, w: Mapping[str, Any], sent: int) -> bool: ...  # O(1)

    def states(self, sds: Sequence[Path]) -> tuple[dict[str, str], bool]: ...  # O(1)

    def key(self, sd: Path, wid: str, w: Mapping[str, Any]) -> str: ...  # O(1)

    def gone(self, sd: Path, wid: str, w: Mapping[str, Any]) -> bool: ...  # O(1)

    def stop(self, sd: Path, wid: str, w: Mapping[str, Any]) -> str: ...  # "stopped" or "stopping" | O(1)

    def read(self, sd: Path, wid: str, w: Mapping[str, Any], lines: int = 40, source: str = "visible") -> str: ...  # O(1)

    def blocked_why(self, sd: Path, wid: str, w: Mapping[str, Any]) -> str: ...  # O(1)

    def label(self, sd: Path, wid: str, text: str, timeout_ms: int | None = None) -> bool: ...  # O(1)

    def live(self, own: Container[str]) -> dict[str, int]: ...  # O(1)


class HerdrBackend:  # O(1)
    name = "herdr"  # O(1)

    def __init__(self, client: ModuleType | None = None) -> None:  # CLIENT: the caller module's `hc`, so its test doubles keep working | O(1)
        self.hc = client or herdr_client  # O(1)

    def spawn(self, sd: Path, plan: str | Path, tier: str | None, project: str | Path, cfg: dict[str, Any] | None, env: Mapping[str, str] | None, role: str, after: Exception | None, **kw: Any) -> dict[str, Any]:  # noqa: ANN401 | O(fleet._spawn)
        import fleet  # noqa: PLC0415 | O(1)
        return fleet._spawn(sd, plan, tier, project, cfg, env, role, cast("Any", after), **kw)  # O(fleet._spawn)

    def send(self, sd: Path, wid: str, w: Mapping[str, Any], label: str, msg: str, sent: int, was_busy: bool = False, claimed: bool = True) -> None:  # O(fleet_io._deliver)
        import fleet_io  # noqa: PLC0415 | O(1)
        fleet_io._deliver(sd, wid, label, fs.name_of(sd, wid, w), msg, sent, was_busy, claimed)  # O(fleet_io._deliver)

    def took(self, sd: Path, wid: str, w: Mapping[str, Any], sent: int) -> bool:  # O(fleet_io.took_brief)
        import fleet_io  # noqa: PLC0415 | O(1)
        return fleet_io.took_brief(sd, wid, fs.name_of(sd, wid, w), sent)  # O(fleet_io.took_brief)

    def states(self, sds: Sequence[Path]) -> tuple[dict[str, str], bool]:  # one herdr call for every run; (map, listed) | O(a)
        try:  # O(1)
            return dict(self.hc.agent_states()), True  # O(a)
        except self.hc.HerdrError:  # O(1)
            return {}, False  # O(1)

    def key(self, sd: Path, wid: str, w: Mapping[str, Any]) -> str:  # O(1)
        return fs.name_of(sd, wid, w)  # O(1)

    def gone(self, sd: Path, wid: str, w: Mapping[str, Any]) -> bool:  # O(1)
        import fleet  # noqa: PLC0415 | O(1)
        return fleet.agent_gone(fs.name_of(sd, wid, w), self.hc)  # O(1)

    def stop(self, sd: Path, wid: str, w: Mapping[str, Any]) -> str:  # exit the agent, close the pane; a herdr failure never matters | O(1)
        import fleet  # noqa: PLC0415 | O(1)
        try:  # O(1)
            self.hc.exit_agent(fs.name_of(sd, wid, w), slash=fleet.slash_commands(dict(w)))  # O(1)
        except self.hc.HerdrError:  # O(1)
            pass  # O(1)
        try:  # O(1)
            self.hc.close_pane(w["pane_id"])  # O(1)
        except self.hc.HerdrError:  # O(1)
            pass  # O(1)
        return "stopped"  # O(1)

    def read(self, sd: Path, wid: str, w: Mapping[str, Any], lines: int = 40, source: str = "visible") -> str:  # O(lines)
        import fleet_io  # noqa: PLC0415 | O(1)
        with fleet_io._on(w.get("machine")):  # O(1)
            return str(self.hc.read_screen(fs.name_of(sd, wid, w), lines, source))  # O(lines)

    def blocked_why(self, sd: Path, wid: str, w: Mapping[str, Any]) -> str:  # O(40)
        return self.read(sd, wid, w, 40, "visible")  # O(40)

    def label(self, sd: Path, wid: str, text: str, timeout_ms: int | None = None) -> bool:  # O(fleet_io.pane_label)
        import fleet_io  # noqa: PLC0415 | O(1)
        return fleet_io.pane_label(sd, wid, text, timeout_ms)  # O(fleet_io.pane_label)

    def live(self, own: Container[str]) -> dict[str, int]:  # live fleet workers per account over every session; herdr down means none | O(a)
        try:  # O(1)
            rows = self.hc.agents()  # O(a)
        except self.hc.HerdrError:  # O(1)
            return {}  # O(1)
        return fs.live_by_account(rows, own)  # O(a)


def of_run(sd: str | Path) -> str:  # the backend a run's fleet.json names; none means herdr | O(w)
    return str(fs.load(sd).get("backend") or "herdr")  # O(w)


def of_worker(w: Mapping[str, Any]) -> str:  # O(1)
    return str(w.get("backend") or "herdr")  # O(1)


def get(name: str, client: ModuleType | None = None) -> WorkerBackend:  # ValueError for a name that is no backend | O(1)
    if name == "herdr":  # O(1)
        return HerdrBackend(client)  # O(1)
    if name == "t3":  # O(1)
        return cast("WorkerBackend", importlib.import_module("fleet_t3").T3Backend())  # fleet_t3 loads on demand | O(1)
    raise ValueError(f"unknown worker backend {name!r}: use one of {', '.join(NAMES)}")  # O(1)


def for_worker(w: Mapping[str, Any], client: ModuleType | None = None) -> WorkerBackend:  # O(1)
    return get(of_worker(w), client)  # O(1)


def for_run(sd: str | Path, client: ModuleType | None = None) -> WorkerBackend:  # O(w)
    return get(of_run(sd), client)  # O(w)


def _wants_t3(sds: Sequence[str | Path]) -> bool:  # whether a run holds a worker that is not stopped and lives on T3 | O(r * w)
    return any(of_worker(w) == "t3" and w.get("state") != "stopped" for sd in sds for w in fs.load(sd)["workers"].values())  # O(r * w)


def states(sds: Sequence[str | Path], client: ModuleType | None = None) -> tuple[dict[str, str], bool]:  # (key -> state, herdr listed): herdr is asked once, T3 only for a run with a live T3 worker | O(a + r * w)
    paths = [Path(s) for s in sds]  # O(r)
    out, listed = get("herdr", client).states(paths)  # O(a)
    if _wants_t3(paths):  # O(r * w)
        t3, _ = get("t3", client).states(paths)  # O(r * w)
        out = {**out, **t3}  # O(a + w)
    return out, listed  # O(1)


def lookup(states: Mapping[str, str], listed: bool, sd: str | Path, wid: str, w: Mapping[str, Any]) -> tuple[str | None, bool]:  # (state, known): a T3 `gone` is known with no state, a missing or `unknown` one is not known | O(1)
    if of_worker(w) == "t3":  # O(1)
        s = states.get(f"t3:{w.get('thread')}")  # O(1)
        if s is None or s == "unknown":  # O(1)
            return None, False  # O(1)
        return (None, True) if s == "gone" else (s, True)  # O(1)
    if not listed:  # O(1)
        return None, False  # O(1)
    return states.get(fs.name_of(sd, wid, w)), True  # O(1)


def live_by_account(own: Container[str], client: ModuleType | None = None) -> dict[str, int]:  # herdr's live workers per account, plus T3's when the registry holds a worker | O(a)
    out = dict(get("herdr", client).live(own))  # O(a)
    reg = state.home() / "harness" / "workers"  # O(1)
    try:  # O(1)
        has = any(d.name != "by-thread" and d.is_dir() for d in reg.iterdir())  # O(entries)
    except OSError:  # O(1)
        has = False  # O(1)
    if has:  # O(1)
        for account, n in get("t3").live(own).items():  # O(accounts)
            out[account] = out.get(account, 0) + n  # O(1)
    return out  # O(1)
