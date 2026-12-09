#!/usr/bin/env python3
"""The T3 worker backend: a fleet worker is a T3 Code thread, driven through the `t3` CLI (see worker_backend.WorkerBackend).

A T3 worker record has `backend: t3`, `thread`, `nonce`, `project`, `instance`, `account`, `run`; its state key is `t3:<threadId>`.
`map_status` turns a thread's T3 status into a fleet state. A failed `t3` call makes a worker `unknown`, never `gone`.
A stopped worker's thread gets a `t3-settle:` line (SETTLE_LINE) from fleet.py, so the coordinator model settles it (#1565).
"""

# Complexity notation:
# r = runs, w = workers in a run, t = threads of a project, p = distinct projects, m = stop records

from __future__ import annotations  # O(1)

import importlib  # O(1)
import sys  # O(1)
from pathlib import Path  # O(1)
from typing import TYPE_CHECKING, Any  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import fleet_state as fs  # noqa: E402 | O(1)
import pool  # noqa: E402 | O(1)
import t3_client  # noqa: E402 | O(1)
import t3_registry  # noqa: E402 | O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Container, Mapping, Sequence  # O(1)

STOP_LINE = "t3-stop: call t3_thread_interrupt threadId={thread} stop=true"  # O(1)
SETTLE_LINE = "t3-settle: call t3_thread_organize action=settle threadId={thread}"  # O(1) printed once a thread is done with; the coordinator model settles it (#1565)
_WORKING = frozenset({"preparing", "queued", "starting", "running"})  # O(1)
_IDLE = frozenset({"idle", "completed", "interrupted"})  # O(1)


def map_status(row: Mapping[str, Any]) -> str:  # the fleet state of one thread row: working, idle or blocked | O(1)
    status = row.get("status")  # O(1)
    if status in _WORKING:  # O(1)
        return "working"  # O(1)
    if status == "waiting":  # O(1)
        return "working" if row.get("pendingBackgroundTasks") else "blocked"  # O(1)
    return "idle" if status in _IDLE else "blocked"  # O(1)


def _t3_workers(sds: Sequence[Path]) -> list[tuple[Path, str, dict[str, Any]]]:  # (run, worker id, record) of every live T3 worker | O(r * w)
    out: list[tuple[Path, str, dict[str, Any]]] = []  # O(1)
    for sd in sds:  # O(r)
        for wid, w in fs.load(sd)["workers"].items():  # O(w)
            if w.get("backend") == "t3" and w.get("state") != "stopped" and w.get("thread"):  # O(1)
                out.append((sd, wid, w))  # O(1)
    return out  # O(1)


def _switch(sd: Path, wid: str, row: Mapping[str, Any]) -> None:  # T3 moved the thread to another instance (P9): follow it in the record, the account and the pool entry | O(w + pool bytes)
    import accounts  # noqa: PLC0415 | O(1)
    import t3_accounts  # noqa: PLC0415 | O(1)
    new = str(row["providerInstanceId"])  # O(1)
    account = t3_accounts.account_of_instance(new, accounts.read_listing(), t3_accounts.instances())  # O(accounts)
    with fs.locked(sd):  # O(1) plus wait
        data = fs.load(sd)  # O(w)
        w = data["workers"].get(wid)  # O(1)
        if w is None:  # O(1)
            return  # O(1)
        w["instance"] = new  # O(1)
        if account:  # O(1)
            w["account"] = account  # O(1)
        fs.save(sd, data)  # O(w)
        pp = sd / "pool.json"  # O(1)
        if account and pp.exists():  # O(1)
            pdata = pool.load(pp)  # O(pool bytes)
            ag = pool.find(pdata, wid)  # O(a)
            if ag is not None:  # O(1)
                ag["account"] = account  # O(1)
                pool.save(pp, pdata)  # O(pool bytes)


class T3Backend:  # O(1)
    name = "t3"  # O(1)

    def spawn(self, sd: Path, plan: str | Path, tier: str | None, project: str | Path, cfg: dict[str, Any] | None, env: Mapping[str, str] | None, role: str, after: Exception | None, **kw: Any) -> dict[str, Any]:  # noqa: ANN401 | O(t3_spawn.spawn)
        t3_spawn = importlib.import_module("t3_spawn")  # not committed yet, and loaded on demand | O(1)
        return t3_spawn.spawn(sd, plan, tier, project, cfg, env, role, after, **kw)  # O(t3_spawn.spawn)

    def send(self, sd: Path, wid: str, w: Mapping[str, Any], label: str, msg: str, sent: int, was_busy: bool = False, claimed: bool = True) -> None:  # T3Error when the send fails | O(w)
        got = t3_client.thread_send(str(w["thread"]), msg)  # O(len msg)
        run = got.get("runId")  # O(1)
        if not run:  # O(1)
            return  # O(1)
        with fs.locked(sd):  # O(1) plus wait
            data = fs.load(sd)  # O(w)
            if wid in data["workers"]:  # O(1)
                data["workers"][wid]["run"] = run  # delivered once latestRunId moves past it | O(1)
                fs.save(sd, data)  # O(w)

    def took(self, sd: Path, wid: str, w: Mapping[str, Any], sent: int) -> bool:  # a queued turn is taken | O(1)
        return True  # O(1)

    def states(self, sds: Sequence[Path]) -> tuple[dict[str, str], bool]:  # one `thread list` per distinct project | O(r * w + p * t)
        workers = _t3_workers(list(sds))  # O(r * w)
        out: dict[str, str] = {}  # O(1)
        rows_of: dict[str, dict[str, dict[str, Any]] | None] = {}  # project -> rows by thread id, None when the list failed | O(1)
        for _, _, w in workers:  # O(r * w)
            proj = str(w.get("project") or "")  # O(1)
            if proj not in rows_of:  # O(1)
                try:  # O(1)
                    rows_of[proj] = {str(r.get("threadId")): r for r in t3_client.thread_list(proj)}  # O(t)
                except t3_client.T3Error:  # O(1)
                    rows_of[proj] = None  # O(1)
        for sd, wid, w in workers:  # O(r * w)
            rows = rows_of[str(w.get("project") or "")]  # O(1)
            key = f"t3:{w['thread']}"  # O(1)
            if rows is None:  # O(1)
                out[key] = "unknown"  # O(1)
                continue  # O(1)
            row = rows.get(str(w["thread"]))  # O(1)
            if row is None:  # O(1)
                out[key] = "gone"  # O(1)
                continue  # O(1)
            out[key] = map_status(row)  # O(1)
            if row.get("providerInstanceId") and w.get("instance") and row["providerInstanceId"] != w["instance"]:  # O(1)
                _switch(sd, wid, row)  # O(w + pool bytes)
        return out, True  # O(1)

    def key(self, sd: Path, wid: str, w: Mapping[str, Any]) -> str:  # O(1)
        return f"t3:{w['thread']}"  # O(1)

    def gone(self, sd: Path, wid: str, w: Mapping[str, Any]) -> bool:  # absent from a successful list; a failed list is not gone | O(t)
        try:  # O(1)
            rows = t3_client.thread_list(str(w.get("project") or ""))  # O(t)
        except t3_client.T3Error:  # O(1)
            return False  # O(1)
        return all(r.get("threadId") != w["thread"] for r in rows)  # O(t)

    def stop(self, sd: Path, wid: str, w: Mapping[str, Any]) -> str:  # "stopped" or "stopping" (an interrupt is pending); never writes fleet.json | O(m + w + t)
        import fleet_io  # noqa: PLC0415 | O(1)
        nonce = str(w.get("nonce") or "")  # O(1)

        def retire() -> str:  # O(1)
            if nonce:  # O(1)
                t3_registry.retire(nonce)  # O(1)
            return "stopped"  # O(1)

        if w.get("one_turn") and w.get("sent"):  # the final record of its last send has landed: done, whatever T3 shows yet | O(m + w)
            rec = fleet_io.latest_stop(sd, wid, float(w["sent"]))  # O(m + w)
            if rec is not None and not fleet_io.waiting_bg(rec):  # O(1)
                return retire()  # O(1)
        try:  # O(1)
            row = next((r for r in t3_client.thread_list(str(w.get("project") or "")) if r.get("threadId") == w["thread"]), None)  # O(t)
        except t3_client.T3Error:  # O(1)
            row, failed = None, True  # O(1)
        else:  # O(1)
            failed = False  # O(1)
        if not failed and (row is None or map_status(row) == "idle"):  # O(1)
            return retire()  # O(1)
        print(STOP_LINE.format(thread=w["thread"]))  # O(1)
        return "stopping"  # O(1)

    def read(self, sd: Path, wid: str, w: Mapping[str, Any], lines: int = 40, source: str = "visible") -> str:  # the newest assistant message | O(output)
        msgs = t3_client.thread_show(str(w["thread"]), 5).get("messages") or []  # O(output)
        for m in reversed(msgs):  # O(5)
            if m.get("role") == "assistant" and m.get("text"):  # O(1)
                return str(m["text"])  # O(1)
        return "(no messages)"  # O(1)

    def blocked_why(self, sd: Path, wid: str, w: Mapping[str, Any]) -> str:  # O(output)
        link = w.get("link")  # O(1)
        if not link:  # O(1)
            try:  # O(1)
                link = t3_client.thread_show(str(w["thread"]), 1).get("thread", {}).get("link")  # O(output)
            except t3_client.T3Error:  # O(1)
                link = None  # O(1)
        return f"open question in {link}" if link else f"open question in thread {w['thread']}"  # O(1)

    def label(self, sd: Path, wid: str, text: str, timeout_ms: int | None = None) -> bool:  # T3 threads keep their title | O(1)
        return False  # O(1)

    def live(self, own: Container[str]) -> dict[str, int]:  # live T3 workers per account, from the registry and each thread's current instance | O(accounts)
        import accounts  # noqa: PLC0415 | O(1)
        import t3_accounts  # noqa: PLC0415 | O(1)
        return t3_accounts.live_counts(own, accounts.read_listing(), t3_accounts.instances())  # O(accounts)
