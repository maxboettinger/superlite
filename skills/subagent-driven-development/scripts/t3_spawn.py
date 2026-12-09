#!/usr/bin/env python3
"""Start a fleet worker as a T3 Code thread: registry entry, `t3 thread start` with the handshake, readiness wait, pool entry.

`spawn` has the signature of `fleet._spawn`; the T3 backend calls it. A failed start retires the registry entry and raises
`fleet._Slow` (`fleet._SignedOut` when signed out) on the first try, else prints a BLOCKED line and exits 3.
"""
# Complexity notation:
# w = workers in the fleet, a = accounts, e = env entries, n = argv items, output = bytes the t3 CLI prints
from __future__ import annotations  # O(1)

import sys  # O(1)
from pathlib import Path  # O(1)
from typing import TYPE_CHECKING, Any, NoReturn, cast  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import fleet  # noqa: E402 | O(1)
import fleet_state as fs  # noqa: E402 | O(1)
import t3_accounts  # noqa: E402 | O(1)
import t3_client  # noqa: E402 | O(1)
import t3_projects  # noqa: E402 | O(1)
import t3_ready  # noqa: E402 | O(1)
import t3_registry  # noqa: E402 | O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Mapping  # O(1)

ONE_TURN_HANDSHAKE = "Reply READY only. Your brief comes in the next message."  # O(1)
_STOPPING = frozenset({"timeout", "blocked"})  # O(1) verdicts of a thread that may still run: it needs an interrupt


def _update(sd: Path, wid: str, **fields: object) -> None:  # O(w)
    with fs.locked(sd):  # O(1) plus wait
        data = fs.load(sd)  # O(w)
        if wid in data["workers"]:  # O(1)
            data["workers"][wid].update(fields)  # O(1)
            fs.save(sd, data)  # O(w)


def _drop(sd: Path, wid: str) -> None:  # O(w)
    with fs.locked(sd):  # O(1) plus wait
        data = fs.load(sd)  # O(w)
        if data["workers"].pop(wid, None) is not None:  # O(1)
            fs.save(sd, data)  # O(w)


def _fail(sd: Path, spec: Mapping[str, Any], nonce: str, why: str, after: Exception | None, signed_out: bool = False) -> NoReturn:  # O(w)
    wid, account = spec["wid"], spec["account"]  # O(1)
    t3_registry.retire(nonce)  # O(1)
    if signed_out:  # O(1)
        fleet.mark_signed_out(sd, account)  # O(w)
        why = fleet.SIGNED_OUT_WHY  # O(1)
    if after is None:  # the caller starts it once more on another account | O(1)
        raise (fleet._SignedOut if signed_out else fleet._Slow)(wid, account, why)  # O(1)
    fleet._blocked(sd, wid, account, why + spec["tail"])  # O(s)


def spawn(sd: str | Path, plan: str | Path, tier: str | None, project: str | Path, cfg: dict[str, Any] | None, env: Mapping[str, str] | None, role: str, after: Exception | None, output: str | None = None, brief: bool = False, plain: bool = True, web: bool = False) -> dict[str, Any]:  # O(a * e + w) plus t3 calls
    sd = Path(sd)  # O(1)
    spec = fleet.worker_spec(sd, plan, tier, project, cfg, env, role, cast("Any", after), output=output, brief=brief, plain=plain, web=web, instances=t3_accounts.instances())  # O(a * e + w)
    wid, name, account, agent, model, launch, record = (spec[k] for k in ("wid", "name", "account", "agent", "model", "launch", "record"))  # O(1)
    instance = t3_accounts.instance_for_dir(spec["cdir"]) or ""  # O(1)
    nonce = t3_registry.new_nonce()  # O(1)
    renv = dict(spec["wenv"])  # O(e)
    renv.pop("CLAUDE_CONFIG_DIR", None)  # the instance's config folder is the account; the launcher exports nothing for it | O(1)
    if spec["note"]:  # O(1)
        renv["SUPERLITE_FLEET_MCP_NOTE"] = spec["note"]  # O(1)
    meta = {"instance": instance, "account": spec["shared"], "state_dir": str(sd.resolve()), "role": role, "wid": wid}  # O(1)
    t3_registry.write(nonce, renv, t3_registry.strip_argv(spec["argv"]), meta)  # O(e + n)
    try:  # O(1)
        address = t3_projects.ensure(sd, spec["cwd"])  # O(w)
    except t3_client.T3Error as e:  # O(1)
        _fail(sd, spec, nonce, f"startup: {e.message or e.code}", after)  # O(w)
    t3_registry.write(nonce, renv, t3_registry.strip_argv(spec["argv"]), {**meta, "project": address})  # the project address joins the meta once known | O(e + n)
    with fs.locked(sd):  # O(1) plus wait
        data = fs.load(sd)  # O(w)
        data["workers"][wid] = {**record, "pane_id": None, "state_dir": str(sd.resolve()), "backend": "t3", "nonce": nonce, "project": address, "instance": instance, "thread": None}  # O(1)
        fs.save(sd, data)  # O(w)
    handshake = f"Read {sd.resolve() / spec['prime']}, then reply READY" if launch["prime"] else ONE_TURN_HANDSHAKE  # O(1)
    try:  # O(1)
        started = t3_client.thread_start(address, handshake, t3_registry.title(name, role, nonce), instance, model, spec["effort"])  # O(output)
        thread, run = str(started["threadId"]), started.get("runId")  # O(1)
    except (t3_client.T3Error, KeyError) as e:  # O(1)
        _drop(sd, wid)  # O(w)
        _fail(sd, spec, nonce, f"startup: {getattr(e, 'message', None) or e}", after)  # O(w)
    _update(sd, wid, thread=thread, run=run)  # O(w)
    verdict, detail = t3_ready.wait_ready(address, thread, run, nonce)  # O(k * (r + output))
    if verdict != "ready":  # O(1)
        stopping = verdict in _STOPPING  # O(1)
        _update(sd, wid, state="stopping" if stopping else "stopped", task=None)  # O(w)
        if stopping:  # O(1)
            import fleet_t3  # noqa: PLC0415 | O(1)
            print(fleet_t3.STOP_LINE.format(thread=thread))  # O(1)
        why = {"unbound": "no binding: the thread did not start through the launcher", "no_ready": "no READY"}.get(verdict, f"no READY ({verdict}: {detail})")  # O(1)
        try:  # O(1)
            _fail(sd, spec, nonce, why, after, signed_out=verdict == "signed_out")  # O(w)
        finally:  # an idle thread gets no further message: the lead settles it, after any BLOCKED line (#1565) | O(1)
            if not stopping:  # O(1)
                print(t3_client.settle_line(thread))  # O(1)
    if launch["pool"]:  # the pool entry first: a concurrent round must not see a ready worker outside the pool | O(1)
        fleet._register_pool(sd, wid, spec["pool_tier"], account, backend="t3")  # O(w)
    _update(sd, wid, state="ready", task=None)  # O(w)
    fleet._launch_line(sd, wid, agent, model, account, f"t3:{thread}")  # O(1)
    names, solo = spec["names"], spec["solo"]  # O(1)
    print(f"{wid} account={account} thread={thread} agent={agent}" + ("" if role == "implementer" else f" role={role}") + (f" mcp={','.join(names)}" if names else ""))  # O(1)
    return {"id": wid, "account": account, "thread": thread, "agent": agent, "model": model, "role": role, **({"brief_only": True} if solo else {})}  # O(1)
