#!/usr/bin/env python3
"""The T3 project a run's workers live in: add it once per checkout, remove it at `fleet off` only when it is ours and empty.

`fleet.json` keeps `t3_projects[<resolved checkout>] = {"id", "added"}`. A project T3 already had, or unarchived, is never removed.
Library: ensure(), remove_ours(). Stdlib only.
"""
# Complexity notation:
# w = workers in the fleet, t = threads in a project, p = projects of the run
from __future__ import annotations  # O(1)

import sys  # O(1)
from pathlib import Path  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import fleet_state  # noqa: E402 | O(1)
import t3_client  # noqa: E402 | O(1)
import t3_registry  # noqa: E402 | O(1)


def ensure(sd: str | Path, checkout: str | Path) -> str:  # project id, or the checkout path when T3 already had it | O(w)
    key = str(Path(checkout).resolve())  # O(1)
    with fleet_state.locked(sd):  # O(1)
        data = fleet_state.load(sd)  # O(w)
        known = data.setdefault("t3_projects", {})  # O(1)
        if key in known:  # O(1)
            return str(known[key]["id"] or key)  # O(1)
        repo, wt = fleet_state.run_names(key)  # O(depth)
        pid, how = t3_client.project_add(key, f"superlite {repo}-{wt}")  # O(output)
        known[key] = {"id": pid, "added": how == "added"}  # O(1)
        fleet_state.save(sd, data)  # O(w)
        return pid or key  # O(1)


def _foreign(project: str, nonces: set[str]) -> str | None:  # the reason to keep the project, else None | O(t)
    try:  # O(1)
        rows = t3_client.thread_list(project)  # O(t)
    except t3_client.T3Error as e:  # O(1)
        return f"thread list failed: {e.message}"  # O(1)
    for row in rows:  # O(t)
        title = str(row.get("title") or "")  # O(1)
        nonce = t3_registry.nonce_from_title(title)  # O(1)
        if nonce is None or nonce not in nonces or not t3_registry.retired(nonce):  # O(1)
            return f'thread {row.get("threadId")} "{title}" is not a retired worker of this fleet'  # O(1)
    return None  # O(1)


def remove_ours(sd: str | Path) -> list[str]:  # report lines | O(p * t + w)
    lines: list[str] = []  # O(1)
    nonces = {str(w["nonce"]) for w in fleet_state.load(sd)["workers"].values() if w.get("nonce")}  # O(w)
    here = str(Path(sd).resolve())  # O(1)
    nonces |= {e["nonce"] for e in t3_registry.entries() if (e["meta"] or {}).get("state_dir") == here}  # O(e) records of stopped workers left fleet.json
    for key, rec in list(fleet_state.load(sd).get("t3_projects", {}).items()):  # O(p)
        if not rec.get("added") or not rec.get("id"):  # O(1)
            continue  # O(1)
        pid = str(rec["id"])  # O(1)
        why = _foreign(pid, nonces)  # O(t)
        if why is None:  # O(1)
            try:  # O(1)
                t3_client.project_remove(pid, force=True)  # O(output)
            except t3_client.T3Error as e:  # O(1)
                why = f"remove failed: {e.message}"  # O(1)
        if why is not None:  # O(1)
            lines.append(f"t3: kept project {pid} ({key}): {why}")  # O(1)
            continue  # O(1)
        with fleet_state.locked(sd):  # O(1)
            data = fleet_state.load(sd)  # O(w)
            data.get("t3_projects", {}).pop(key, None)  # O(1)
            fleet_state.save(sd, data)  # O(w)
        lines.append(f"t3: removed project {pid} ({key})")  # O(1)
    return lines  # O(1)
