#!/usr/bin/env python3
"""Lead cap of `sl backlog start` without `--cap` (#748).

The cap is the minimum of: the room the machine's room command reports (room // lead_units per lead), leads_per_repo,
leads_per_machine (live herdr leads) and an account gate (no usable account: no new lead). One `cap:` line names the
limit that decided it. The keys live in <home>/machine.json; no room command means the fixed cap 2."""

from __future__ import annotations
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

import accounts as ac
import fleet_state
import herdr_client
import history

DEFAULTS = {"lead_units": 2, "leads_per_repo": 6, "leads_per_machine": 12, "lead_weekly_max": None}
FIXED_CAP = 2  # cap without a room command
ROOM_TIMEOUT = 20  # seconds the room command may run
ACTIVE = ("running", "needs_decision")  # as backlog_state.ACTIVE


def _text(s: object, n: int) -> str:
    return re.sub(r"[\x00-\x1f\x7f]", " ", str(s))[:n]


def _pos_int(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v > 0


def _pct_ok(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v <= 100


def _read_json(home: str | Path) -> tuple[dict[str, Any] | None, str]:  # (object, why) of <home>/machine.json; why "" when read, "missing" when absent
    try:
        data = json.loads((Path(home) / "machine.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, "missing"
    except (OSError, ValueError, RecursionError):
        return None, "machine.json unreadable"
    return (data, "") if isinstance(data, dict) else (None, "machine.json unreadable")


def machine_cfg(home: str | Path) -> dict[str, Any]:
    """The limits of machine.json with defaults; keys present but invalid are listed in cfg["_invalid"] as notes."""
    cfg: dict[str, Any] = dict(DEFAULTS)
    bad: list[Any] = []
    data, _ = _read_json(home)
    for key, default in DEFAULTS.items():
        if not data or key not in data:
            continue
        v = data[key]
        if (_pct_ok(v) if key == "lead_weekly_max" else _pos_int(v)):
            cfg[key] = v
        else:
            bad.append("machine.json %s invalid, default %s" % (key, "none" if default is None else default))
    if bad:
        cfg["_invalid"] = bad
    return cfg


def read_room(home: str | Path, timeout: float | None = None) -> tuple[dict[str, Any] | None, str]:
    """(room, why): room is {"room": int, "unit": str[, "reason": str]} from the room command, else None and the why text."""
    timeout = ROOM_TIMEOUT if timeout is None else timeout
    data, why = _read_json(home)
    if data is None:
        return None, "machine.json names no room command" if why == "missing" else why
    if "room" not in data:
        return None, "machine.json names no room command"
    argv = data["room"]
    if not isinstance(argv, list) or not argv or not all(isinstance(x, str) for x in argv):
        return None, "machine.json room is not an argv list"
    try:
        r = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return None, "room command timed out after %g s" % timeout
    except (OSError, ValueError) as e:
        return None, "room command did not run: %s" % e
    if r.returncode != 0:
        return None, "room command exited %s" % r.returncode
    try:
        out = json.loads(r.stdout)
    except (ValueError, RecursionError):
        out = None
    if not isinstance(out, dict):
        return None, "room command printed no JSON object"
    n, unit = out.get("room"), out.get("unit")
    if not isinstance(n, int) or isinstance(n, bool) or n < 0:
        return None, "room output: room must be an integer >= 0"
    if not isinstance(unit, str) or not unit:
        return None, "room output: unit must be a text"
    room = {"room": n, "unit": _text(unit, 40)}
    if isinstance(out.get("reason"), str) and out["reason"]:
        room["reason"] = _text(out["reason"], 80)
    return room, ""


def account_state(root: str | Path, tier: str | None, weekly_max: float | None, env: dict[str, str] | None = None) -> tuple[str, list[str]]:
    """("ok", []), ("unknown", []) (no usage data) or ("none", reasons) when no account of the run is usable.

    Mirrors fleet.choose_account: the run's fleet.json accounts, else every usage account; `current` or a path entry the
    usage report does not know counts as usable. `weekly_max` adds the lead_weekly_max gate on weekly_all."""
    usage = ac.read_usage(env)
    if not usage.get("accounts"):
        return "unknown", []
    listing = ac.read_listing(env)
    entries: Any = fleet_state.load(Path(root) / ".superlite").get("accounts") or [a.get("name") for a in usage["accounts"]]
    allowed = [ac.entry_name(e) for e in entries]
    alias = ac.aliases(listing, entries, env)
    by = {a.get("name"): a for a in usage["accounts"]}
    bad: list[str] = []
    for e, name in zip(entries, allowed):
        a = by.get(alias.get(name, name))
        if a is None:
            if (ac.is_path(e) or e == "current") and name not in alias:  # no usage data for it, not a verdict
                return "ok", []
            bad.append("%s: not in usage" % name)
            continue
        why = ac._skip(a, tier)
        if not why and weekly_max is not None and ac._pct(a, "weekly_all") >= weekly_max:
            why = "weekly_all %g%% >= lead_weekly_max %g%%" % (ac._pct(a, "weekly_all"), weekly_max)
        if not why:
            return "ok", []
        bad.append("%s: %s" % (name, why))
    return "none", bad


def live_leads() -> int | None:
    """Count of live herdr agents named sl-*-lead, or None when herdr cannot be asked."""
    try:
        return sum(1 for x in herdr_client.agents() if re.fullmatch(r"sl-.*-lead", str(x.get("name"))))
    except herdr_client.HerdrError:
        return None


def decide(active: int, room: dict[str, Any] | None, room_why: str, cfg: dict[str, Any], live: int | None, accounts: tuple[str, list[str]], held: int, asking: int = 0) -> tuple[int, str]:
    """(cap, line) from the readings; pure. Each limit is a total lead count, as `--cap`."""
    limits: list[tuple[str, int, str]] = []  # (name, cap, part) in tie order: accounts, room, repo, machine
    state, why = accounts
    acc_part = "accounts ok"
    if state == "none":
        shown = ", ".join(why[:3]) + (" (+%d more)" % (len(why) - 3) if len(why) > 3 else "")
        limits.append(("accounts", active, "no account usable: " + shown))
    elif state == "unknown":
        acc_part = "accounts unknown (no usage data)"
    units = cfg["lead_units"]
    if room is not None:
        part = "room %d %s" % (room["room"], room["unit"])
        part += ": " + room["reason"] if room["room"] == 0 and room.get("reason") else ", %d per lead" % units
        limits.append(("room", active + room["room"] // units, part))
    else:
        limits.append(("room", FIXED_CAP, "fixed cap %d: %s" % (FIXED_CAP, room_why)))
    limits.append(("repo", cfg["leads_per_repo"], "%d per repository" % cfg["leads_per_repo"]))
    if live is not None:
        limits.append(("machine", active + max(0, cfg["leads_per_machine"] - live), "%d of %d leads on the machine" % (live, cfg["leads_per_machine"])))
    cap = max(0, min(c for _, c, _ in limits))
    name, _, first = next(x for x in limits if max(0, x[1]) == cap)
    parts = [first]
    if cap >= active > 0 and name in ("room", "machine", "accounts") and not (name == "room" and room is None):  # the running-lead term
        run = "%d running" % (active - asking) + (" + %d needs_decision" % asking if asking else "")
        parts.insert(0, "= %s + %d" % (run, cap - active))
    room_part = next(p for n, _, p in limits if n == "room")
    if name != "room":
        parts.append(room_part)
    if name != "accounts":
        parts.append(acc_part)
    if held > 0:
        parts.append("%d held by overlap" % held)
    parts += cfg.get("_invalid", [])
    return cap, "cap: %d (%s)" % (cap, "; ".join(parts))


def lead_cap(data: dict[str, Any], root: str | Path, held: int = 0, tier: str | None = None, env: dict[str, str] | None = None) -> tuple[int, str]:
    """Gather the readings (home = history.home()) and decide."""
    home = history.home()
    cfg = machine_cfg(home)
    room, room_why = read_room(home)
    active = sum(1 for b in data.get("batches", []) if b.get("state") in ACTIVE)
    live = os.environ.get("SUPERLITE_LEAD_CAP_LIVE") != "0"
    accounts = account_state(root, tier, cfg["lead_weekly_max"], env) if live else ("unknown", [])
    asking = sum(1 for b in data.get("batches", []) if b.get("state") == "needs_decision")
    return decide(active, room, room_why, cfg, live_leads() if live else None, accounts, held, asking)


def start_cap(root: Path, model: str | None = None, config: str | None = None) -> tuple[int, str]:
    """(cap, line) for a start: backlog.json, the overlap holds and the lead tier (model, else the run config's lead model)."""
    import backlog_state as bs
    data = bs.load(bs.path(root))
    tier = model
    if tier is None:
        try:
            import run_config
            tier = run_config.resolve(config, root)["lead"]["model"]
        except Exception:  # any failure: no tier
            tier = None
    return lead_cap(data, root, held=len(bs.holds(data)), tier=tier)
