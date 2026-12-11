#!/usr/bin/env python3
"""The T3 worker backend: a fleet worker is a T3 Code thread, driven through the `t3` CLI (see worker_backend.WorkerBackend).

A T3 worker record has `backend: t3`, `thread`, `nonce`, `project`, `instance`, `account`, `run`; its state key is `t3:<threadId>`.
`map_status` turns a thread's T3 status into a fleet state. A failed `t3` call makes a worker `unknown`, never `gone`.
A stopped worker's thread gets a `t3-settle:` line (t3_client.settle_line) from fleet.py, so the coordinator model settles it (#1565).
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fleet_state as fs  # noqa: E402
import pool  # noqa: E402
import t3_client  # noqa: E402
import t3_registry  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Container, Mapping, Sequence

STOP_LINE = "t3-stop: call t3_thread_interrupt threadId={thread} stop=true"
_WORKING = frozenset({"preparing", "queued", "starting", "running"})
_IDLE = frozenset({"idle", "completed", "interrupted"})


def map_status(row: Mapping[str, Any]) -> str:  # the fleet state of one thread row: working, idle or blocked
    status = row.get("status")
    if status in _WORKING:
        return "working"
    if status == "waiting":
        return "working" if row.get("pendingBackgroundTasks") else "blocked"
    return "idle" if status in _IDLE else "blocked"


def _t3_workers(sds: Sequence[Path]) -> list[tuple[Path, str, dict[str, Any]]]:  # (run, worker id, record) of every live T3 worker
    out: list[tuple[Path, str, dict[str, Any]]] = []
    for sd in sds:
        for wid, w in fs.load(sd)["workers"].items():
            if w.get("backend") == "t3" and w.get("state") != "stopped" and w.get("thread"):
                out.append((sd, wid, w))
    return out


def _switch(sd: Path, wid: str, row: Mapping[str, Any]) -> None:  # T3 moved the thread to another instance (P9): follow it in the record, the account and the pool entry
    import accounts  # noqa: PLC0415
    import t3_accounts  # noqa: PLC0415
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
        t3_spawn = importlib.import_module("t3_spawn")  # not committed yet, and loaded on demand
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
            out[key] = map_status(row)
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
        import fleet_io  # noqa: PLC0415
        nonce = str(w.get("nonce") or "")

        def retire() -> str:
            if nonce:
                t3_registry.retire(nonce)
            return "stopped"

        if w.get("one_turn") and w.get("sent"):  # the final record of its last send has landed: done, whatever T3 shows yet
            rec = fleet_io.latest_stop(sd, wid, float(w["sent"]))
            if rec is not None and not fleet_io.waiting_bg(rec):
                return retire()
        try:
            row = next((r for r in t3_client.thread_list(str(w.get("project") or "")) if r.get("threadId") == w["thread"]), None)
        except t3_client.T3Error:
            row, failed = None, True
        else:
            failed = False
        if not failed and (row is None or map_status(row) == "idle"):
            return retire()
        print(STOP_LINE.format(thread=w["thread"]))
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
        import accounts  # noqa: PLC0415
        import t3_accounts  # noqa: PLC0415
        return t3_accounts.live_counts(own, accounts.read_listing(), t3_accounts.instances())
