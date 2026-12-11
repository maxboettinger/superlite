"""The worker backends behind worker_backend's registry: herdr panes (HerdrBackend) and T3 Code threads (T3Backend) (W3-B, from worker_backend and fleet_t3, which re-export them).

Loading this module registers both under "herdr" and "t3"; fleet_io imports it, so every fleet command that reaches
`worker_backend.get` has them. HerdrBackend adds no herdr logic: each method calls the pane or wire function it wraps.
Its `spawn` runs the pane spawner fleet installs at import (`install_spawn`): fleet is the only module that starts a pane worker.
A T3 worker record has `backend: t3`, `thread`, `nonce`, `project`, `instance`, `account`, `run`; its state key is `t3:<threadId>`.
A failed `t3` call makes a worker `unknown`, never `gone`.
"""
from __future__ import annotations
import importlib

import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from superlite.fleet import panes  # noqa: E402
from superlite.fleet import wire  # noqa: E402
from superlite.fleet import state as fs  # noqa: E402
from superlite.backends import herdr as herdr_client  # noqa: E402
from superlite.orchestrator import pool  # noqa: E402
from superlite.backends import t3 as t3_client  # noqa: E402
from superlite.backends import t3_registry  # noqa: E402
from superlite.fleet import worker_backend  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Callable, Container, Mapping, Sequence
    from types import ModuleType

_SPAWN: list[Callable[..., dict[str, Any]]] = []  # fleet's pane spawner (fleet._spawn), installed by fleet at import


def install_spawn(spawn: Callable[..., dict[str, Any]]) -> None:  # fleet hands its pane spawner over at import; a later call replaces it
    _SPAWN[:] = [spawn]


class HerdrBackend:
    name = "herdr"

    def __init__(self, client: ModuleType | None = None) -> None:  # CLIENT: the caller module's `hc`, so its test doubles keep working
        self.hc = client or herdr_client

    def spawn(self, sd: Path, plan: str | Path, tier: str | None, project: str | Path, cfg: dict[str, Any] | None, env: Mapping[str, str] | None, role: str, after: Exception | None, **kw: Any) -> dict[str, Any]:  # noqa: ANN401
        if not _SPAWN:  # never a silent no-op: only fleet starts a herdr pane worker
            raise RuntimeError("a herdr spawn needs fleet loaded, which installs its pane spawner (fleet.adapters.install_spawn)")
        return _SPAWN[0](sd, plan, tier, project, cfg, env, role, after, **kw)

    def send(self, sd: Path, wid: str, w: Mapping[str, Any], label: str, msg: str, sent: int, was_busy: bool = False, claimed: bool = True) -> None:
        wire._deliver(sd, wid, label, fs.name_of(sd, wid, w), msg, sent, was_busy, claimed)

    def took(self, sd: Path, wid: str, w: Mapping[str, Any], sent: int) -> bool:
        return wire.took_brief(sd, wid, fs.name_of(sd, wid, w), sent)

    def states(self, sds: Sequence[Path]) -> tuple[dict[str, str], bool]:  # one herdr call for every run; (map, listed)
        try:
            return dict(self.hc.agent_states()), True
        except self.hc.HerdrError:
            return {}, False

    def key(self, sd: Path, wid: str, w: Mapping[str, Any]) -> str:
        return fs.name_of(sd, wid, w)

    def gone(self, sd: Path, wid: str, w: Mapping[str, Any]) -> bool:
        return panes.agent_gone(fs.name_of(sd, wid, w), self.hc)

    def stop(self, sd: Path, wid: str, w: Mapping[str, Any]) -> str:  # exit the agent, close the pane; a herdr failure never matters
        try:
            self.hc.exit_agent(fs.name_of(sd, wid, w), slash=panes.slash_commands(dict(w)))
        except self.hc.HerdrError:
            pass
        try:
            self.hc.close_pane(w["pane_id"])
        except self.hc.HerdrError:
            pass
        return "stopped"

    def read(self, sd: Path, wid: str, w: Mapping[str, Any], lines: int = 40, source: str = "visible") -> str:
        with wire._on(w.get("machine")):
            return str(self.hc.read_screen(fs.name_of(sd, wid, w), lines, source))

    def blocked_why(self, sd: Path, wid: str, w: Mapping[str, Any]) -> str:
        return self.read(sd, wid, w, 40, "visible")

    def label(self, sd: Path, wid: str, text: str, timeout_ms: int | None = None) -> bool:
        return wire.pane_label(sd, wid, text, timeout_ms)

    def live(self, own: Container[str]) -> dict[str, int]:  # live fleet workers per account over every session; herdr down means none
        try:
            rows = self.hc.agents()
        except self.hc.HerdrError:
            return {}
        return fs.live_by_account(rows, own)


def _t3_workers(sds: Sequence[Path]) -> list[tuple[Path, str, dict[str, Any]]]:  # (run, worker id, record) of every live T3 worker
    out: list[tuple[Path, str, dict[str, Any]]] = []
    for sd in sds:
        for wid, w in fs.load(sd)["workers"].items():
            if w.get("backend") == "t3" and w.get("state") != "stopped" and w.get("thread"):
                out.append((sd, wid, w))
    return out


def _switch(sd: Path, wid: str, row: Mapping[str, Any]) -> None:  # T3 moved the thread to another instance (P9): follow it in the record, the account and the pool entry
    from superlite.core import accounts  # noqa: PLC0415
    t3_accounts = importlib.import_module("superlite.fleet.t3_accounts")  # noqa: PLC0415
    new = str(row["providerInstanceId"])
    account = t3_accounts.account_of_instance(new, accounts.read_listing(), t3_accounts.instances())
    with fs.locked(sd):
        data = fs.load(sd)
        w = data["workers"].get(wid)
        if w is None:
            return
        w["instance"] = new
        if account:
            w["account"] = account
        fs.save(sd, data)
        pp = sd / "pool.json"
        if account and pp.exists():
            pdata = pool.load(pp)
            ag = pool.find(pdata, wid)
            if ag is not None:
                ag["account"] = account
                pool.save(pp, pdata)


class T3Backend:
    name = "t3"

    def spawn(self, sd: Path, plan: str | Path, tier: str | None, project: str | Path, cfg: dict[str, Any] | None, env: Mapping[str, str] | None, role: str, after: Exception | None, **kw: Any) -> dict[str, Any]:  # noqa: ANN401
        t3_spawn = importlib.import_module("superlite.fleet.t3_spawn")  # noqa: PLC0415 | on demand: a herdr-only run never loads the T3 spawn path
        return t3_spawn.spawn(sd, plan, tier, project, cfg, env, role, after, **kw)

    def send(self, sd: Path, wid: str, w: Mapping[str, Any], label: str, msg: str, sent: int, was_busy: bool = False, claimed: bool = True) -> None:  # T3Error when the send fails
        got = t3_client.thread_send(str(w["thread"]), msg)
        run = got.get("runId")
        if not run:
            return
        with fs.locked(sd):
            data = fs.load(sd)
            if wid in data["workers"]:
                data["workers"][wid]["run"] = run  # delivered once latestRunId moves past it
                fs.save(sd, data)

    def took(self, sd: Path, wid: str, w: Mapping[str, Any], sent: int) -> bool:  # a queued turn is taken
        return True

    def states(self, sds: Sequence[Path]) -> tuple[dict[str, str], bool]:  # one `thread list` per distinct project
        workers = _t3_workers(list(sds))
        out: dict[str, str] = {}
        rows_of: dict[str, dict[str, dict[str, Any]] | None] = {}  # project -> rows by thread id, None when the list failed
        for _, _, w in workers:
            proj = str(w.get("project") or "")
            if proj not in rows_of:
                try:
                    rows_of[proj] = {str(r.get("threadId")): r for r in t3_client.thread_list(proj)}
                except t3_client.T3Error:
                    rows_of[proj] = None
        for sd, wid, w in workers:
            rows = rows_of[str(w.get("project") or "")]
            key = f"t3:{w['thread']}"
            if rows is None:
                out[key] = "unknown"
                continue
            row = rows.get(str(w["thread"]))
            if row is None:
                out[key] = "gone"
                continue
            out[key] = wire.map_status(row)
            if row.get("providerInstanceId") and w.get("instance") and row["providerInstanceId"] != w["instance"]:
                _switch(sd, wid, row)
        return out, True

    def key(self, sd: Path, wid: str, w: Mapping[str, Any]) -> str:
        return f"t3:{w['thread']}"

    def gone(self, sd: Path, wid: str, w: Mapping[str, Any]) -> bool:  # absent from a successful list; a failed list is not gone
        try:
            rows = t3_client.thread_list(str(w.get("project") or ""))
        except t3_client.T3Error:
            return False
        return all(r.get("threadId") != w["thread"] for r in rows)

    def stop(self, sd: Path, wid: str, w: Mapping[str, Any]) -> str:  # "stopped" or "stopping" (an interrupt is pending); never writes fleet.json
        nonce = str(w.get("nonce") or "")

        def retire() -> str:
            if nonce:
                t3_registry.retire(nonce)
            return "stopped"

        if w.get("one_turn") and w.get("sent"):  # the final record of its last send has landed: done, whatever T3 shows yet
            rec = wire.latest_stop(sd, wid, float(w["sent"]))
            if rec is not None and not wire.waiting_bg(rec):
                return retire()
        try:
            row = next((r for r in t3_client.thread_list(str(w.get("project") or "")) if r.get("threadId") == w["thread"]), None)
        except t3_client.T3Error:
            row, failed = None, True
        else:
            failed = False
        if not failed and (row is None or wire.map_status(row) == "idle"):
            return retire()
        print(wire.STOP_LINE.format(thread=w["thread"]))
        return "stopping"

    def read(self, sd: Path, wid: str, w: Mapping[str, Any], lines: int = 40, source: str = "visible") -> str:  # the newest assistant message
        msgs = t3_client.thread_show(str(w["thread"]), 5).get("messages") or []
        for m in reversed(msgs):
            if m.get("role") == "assistant" and m.get("text"):
                return str(m["text"])
        return "(no messages)"

    def blocked_why(self, sd: Path, wid: str, w: Mapping[str, Any]) -> str:
        link = w.get("link")
        if not link:
            try:
                link = t3_client.thread_show(str(w["thread"]), 1).get("thread", {}).get("link")
            except t3_client.T3Error:
                link = None
        return f"open question in {link}" if link else f"open question in thread {w['thread']}"

    def label(self, sd: Path, wid: str, text: str, timeout_ms: int | None = None) -> bool:  # T3 threads keep their title
        return False

    def live(self, own: Container[str]) -> dict[str, int]:  # live T3 workers per account, from the registry and each thread's current instance
        from superlite.core import accounts  # noqa: PLC0415
        t3_accounts = importlib.import_module("superlite.fleet.t3_accounts")  # noqa: PLC0415
        return t3_accounts.live_counts(own, accounts.read_listing(), t3_accounts.instances())


def _t3(client: ModuleType | None) -> T3Backend:  # T3 takes no herdr client
    return T3Backend()


worker_backend.register("herdr", HerdrBackend)
worker_backend.register("t3", _t3)
