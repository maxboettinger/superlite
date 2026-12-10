#!/usr/bin/env python3
"""Start a fleet worker as a T3 Code thread: registry entry, `t3 thread start` with the handshake, readiness wait, pool entry.

`spawn` has the signature of `fleet._spawn`; the T3 backend calls it. A failed start retires the registry entry and raises
`fleet.panes._Slow` (`_SignedOut` when signed out) on the first try, else prints a BLOCKED line and exits 3.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn, cast

from superlite.fleet import panes  # noqa: E402
from superlite.fleet import state as fs  # noqa: E402
from superlite.fleet import t3_accounts  # noqa: E402
from superlite.backends import t3 as t3_client  # noqa: E402
from superlite.fleet import t3_projects  # noqa: E402
from superlite.fleet import t3_ready  # noqa: E402
from superlite.backends import t3_registry  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Mapping

ONE_TURN_HANDSHAKE = "Reply READY only. Your brief comes in the next message."
_STOPPING = frozenset({"timeout", "blocked"})  # verdicts of a thread that may still run: it needs an interrupt


def _update(sd: Path, wid: str, **fields: object) -> None:
    with fs.locked(sd):
        data = fs.load(sd)
        if wid in data["workers"]:
            data["workers"][wid].update(fields)
            fs.save(sd, data)


def _drop(sd: Path, wid: str) -> None:
    with fs.locked(sd):
        data = fs.load(sd)
        if data["workers"].pop(wid, None) is not None:
            fs.save(sd, data)


def _fail(sd: Path, spec: Mapping[str, Any], nonce: str, why: str, after: Exception | None, signed_out: bool = False) -> NoReturn:
    wid, account = spec["wid"], spec["account"]
    t3_registry.retire(nonce)
    if signed_out:
        panes.mark_signed_out(sd, account)
        why = panes.SIGNED_OUT_WHY
    if after is None:  # the caller starts it once more on another account
        raise (panes._SignedOut if signed_out else panes._Slow)(wid, account, why)
    panes._blocked(sd, wid, account, why + spec["tail"])


def spawn(sd: str | Path, plan: str | Path, tier: str | None, project: str | Path, cfg: dict[str, Any] | None, env: Mapping[str, str] | None, role: str, after: Exception | None, output: str | None = None, brief: bool = False, plain: bool = True, web: bool = False) -> dict[str, Any]:
    sd = Path(sd)
    spec = panes.worker_spec(sd, plan, tier, project, cfg, env, role, cast("Any", after), output=output, brief=brief, plain=plain, web=web, instances=t3_accounts.instances())
    wid, name, account, agent, model, launch, record = (spec[k] for k in ("wid", "name", "account", "agent", "model", "launch", "record"))
    instance = t3_accounts.instance_for_dir(spec["cdir"]) or ""
    nonce = t3_registry.new_nonce()
    renv = dict(spec["wenv"])
    renv.pop("CLAUDE_CONFIG_DIR", None)  # the instance's config folder is the account; the launcher exports nothing for it
    if spec["note"]:
        renv["SUPERLITE_FLEET_MCP_NOTE"] = spec["note"]
    meta = {"instance": instance, "account": spec["shared"], "state_dir": str(sd.resolve()), "role": role, "wid": wid}
    t3_registry.write(nonce, renv, t3_registry.strip_argv(spec["argv"]), meta)
    try:
        address = t3_projects.ensure(sd, spec["cwd"])
    except t3_client.T3Error as e:
        _fail(sd, spec, nonce, f"startup: {e.message or e.code}", after)
    t3_registry.write(nonce, renv, t3_registry.strip_argv(spec["argv"]), {**meta, "project": address})  # the project address joins the meta once known
    with fs.locked(sd):
        data = fs.load(sd)
        data["workers"][wid] = {**record, "pane_id": None, "state_dir": str(sd.resolve()), "backend": "t3", "nonce": nonce, "project": address, "instance": instance, "thread": None}
        fs.save(sd, data)
    handshake = f"Read {sd.resolve() / spec['prime']}, then reply READY" if launch["prime"] else ONE_TURN_HANDSHAKE
    try:
        started = t3_client.thread_start(address, handshake, t3_registry.title(name, role, nonce), instance, model, spec["effort"])
        thread, run = str(started["threadId"]), started.get("runId")
    except (t3_client.T3Error, KeyError) as e:
        _drop(sd, wid)
        _fail(sd, spec, nonce, f"startup: {getattr(e, 'message', None) or e}", after)
    _update(sd, wid, thread=thread, run=run)
    verdict, detail = t3_ready.wait_ready(address, thread, run, nonce)
    if verdict != "ready":
        stopping = verdict in _STOPPING
        _update(sd, wid, state="stopping" if stopping else "stopped", task=None)
        if stopping:
            from superlite.fleet import wire  # noqa: PLC0415
            print(wire.STOP_LINE.format(thread=thread))
        why = {"unbound": "no binding: the thread did not start through the launcher", "no_ready": "no READY"}.get(verdict, f"no READY ({verdict}: {detail})")
        try:
            _fail(sd, spec, nonce, why, after, signed_out=verdict == "signed_out")
        finally:  # an idle thread gets no further message: the lead settles it, after any BLOCKED line (#1565)
            if not stopping:
                print(t3_client.settle_line(thread))
    if launch["pool"]:  # the pool entry first: a concurrent round must not see a ready worker outside the pool
        panes._register_pool(sd, wid, spec["pool_tier"], account, backend="t3")
    _update(sd, wid, state="ready", task=None)
    panes._launch_line(sd, wid, agent, model, account, f"t3:{thread}")
    names, solo = spec["names"], spec["solo"]
    print(f"{wid} account={account} thread={thread} agent={agent}" + ("" if role == "implementer" else f" role={role}") + (f" mcp={','.join(names)}" if names else ""))
    return {"id": wid, "account": account, "thread": thread, "agent": agent, "model": model, "role": role, **({"brief_only": True} if solo else {})}
