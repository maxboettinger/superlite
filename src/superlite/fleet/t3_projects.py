#!/usr/bin/env python3
"""The T3 project a run's workers live in: add it once per checkout, remove it at `fleet off` only when it is ours and empty.

`fleet.json` keeps `t3_projects[<resolved checkout>] = {"id", "added"}`. A project T3 already had, or unarchived, is never removed.
Library: ensure(), remove_ours(). Stdlib only.
"""
from __future__ import annotations

import sys
from pathlib import Path

from superlite.fleet import state as fleet_state  # noqa: E402
from superlite.backends import t3 as t3_client  # noqa: E402
from superlite.backends import t3_registry  # noqa: E402


def ensure(sd: str | Path, checkout: str | Path) -> str:  # project id, or the checkout path when T3 already had it
    key = str(Path(checkout).resolve())
    with fleet_state.locked(sd):
        data = fleet_state.load(sd)
        known = data.setdefault("t3_projects", {})
        if key in known:
            return str(known[key]["id"] or key)
        repo, wt = fleet_state.run_names(key)
        pid, how = t3_client.project_add(key, f"superlite {repo}-{wt}")
        known[key] = {"id": pid, "added": how == "added"}
        fleet_state.save(sd, data)
        return pid or key


def _foreign(project: str, nonces: set[str]) -> str | None:  # the reason to keep the project, else None
    try:
        rows = t3_client.thread_list(project)
    except t3_client.T3Error as e:
        return f"thread list failed: {e.message}"
    for row in rows:
        title = str(row.get("title") or "")
        nonce = t3_registry.nonce_from_title(title)
        if nonce is None or nonce not in nonces or not t3_registry.retired(nonce):
            return f'thread {row.get("threadId")} "{title}" is not a retired worker of this fleet'
    return None


def remove_ours(sd: str | Path) -> list[str]:  # report lines
    lines: list[str] = []
    nonces = {str(w["nonce"]) for w in fleet_state.load(sd)["workers"].values() if w.get("nonce")}
    here = str(Path(sd).resolve())
    nonces |= {e["nonce"] for e in t3_registry.entries() if (e["meta"] or {}).get("state_dir") == here}  # records of stopped workers left fleet.json
    for key, rec in list(fleet_state.load(sd).get("t3_projects", {}).items()):
        if not rec.get("added") or not rec.get("id"):
            continue
        pid = str(rec["id"])
        why = _foreign(pid, nonces)
        if why is None:
            try:
                t3_client.project_remove(pid, force=True)
            except t3_client.T3Error as e:
                why = f"remove failed: {e.message}"
        if why is not None:
            lines.append(f"t3: kept project {pid} ({key}): {why}")
            continue
        with fleet_state.locked(sd):
            data = fleet_state.load(sd)
            data.get("t3_projects", {}).pop(key, None)
            fleet_state.save(sd, data)
        lines.append(f"t3: removed project {pid} ({key})")
    return lines
