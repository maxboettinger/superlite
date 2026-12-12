#!/usr/bin/env python3
"""Pool bookkeeping by script: the coordinator never edits .superlite/pool.json by hand.

    pool.py add ID --tier T [--current Tn] [--pool .superlite/pool.json]
    pool.py busy ID Tn | free ID | remove ID | list | sync | prune

Each subcommand writes atomically and prints one line; an unknown agent exits 2 with one stderr line.
`remove ID` drops the agent from the pool (`removed ID`); dispatch does this for every agent it evicts.
`sync` fills per agent `context_k` (the transcript's last assistant message: input + cache read +
cache write tokens, in thousands), `idle_min` (from its latest stop in metrics.jsonl) and clears `busy`
when that stop is newer than `busy_since`. A missing or unreadable transcript keeps the old context_k.
For an in-process agent (not Herdr) `sync` also sets `baseline_k` once: the context of its first assistant text when it starts with READY;
without a READY turn (the prime path and the first task in one message, #1962) its first assistant record's context plus the prime's size.
`add` records `session` (the session id), so a later session can tell an in-process agent that is gone.
`prune` drops agents that no longer exist and prints one `removed ID (reason)` line per agent, a `kept ID (reason)`
line for one it cannot judge, then a summary: a fleet worker is gone when fleet.json says stopped or Herdr no longer
lists it (kept while Herdr is unreachable); a remote fleet worker (`machine` on its pool or fleet.json record) runs on
another machine's Herdr, so only fleet.json saying stopped makes it gone (#1065); an in-process agent is gone when its
`session` is not this session (kept when it has none).
An agent matches a stop when agent_id equals its id, else when the transcript is `agent-<id>.jsonl`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from collections.abc import Callable
from typing import Any, ContextManager, Sequence

from superlite.core import config as core_config  # noqa: E402
from superlite.orchestrator import hooks  # noqa: E402
from superlite.metrics import usage as mx  # noqa: E402
from superlite.core import state  # noqa: E402


def currents(ag: dict[str, Any]) -> list[str]:
    """The tasks an agent is on: `current` is "Tn", a batch "Tn,Tm", or a list."""
    cur = ag.get("current") or []
    parts = cur if isinstance(cur, list) else str(cur).split(",")
    return [str(x).strip() for x in parts if str(x).strip()]


def load(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        return {"agents": []}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (ValueError, OSError) as e:  # a corrupt pool.json: one stderr line, no traceback
        raise SystemExit(f"pool.json unreadable ({p}): {e}")
    if not isinstance(data, dict):
        raise SystemExit(f"pool.json unreadable ({p}): top level is not an object")
    return data


def save(path: str | Path, data: dict[str, Any]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"{p.name}.{os.getpid()}.tmp")  # unique per process: dispatch and `sl pool` may save at once
    tmp.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    tmp.replace(p)


def find(data: dict[str, Any], aid: str) -> dict[str, Any] | None:
    return next((ag for ag in data.setdefault("agents", []) if ag.get("id") == aid), None)


def add(data: dict[str, Any], aid: str, tier: str | None, current: str | None = None) -> dict[str, Any]:
    ag = find(data, aid)
    if ag is None:
        ag = {"id": aid, "tier": tier, "tasks": [], "files": [], "context_k": core_config.DEFAULT_CONTEXT_K, "idle_min": 0, "busy": False}
        data["agents"].append(ag)
    ag["tier"] = tier
    if current:
        ag["busy"] = True
        ag["current"] = current
    return ag


def _busy_part(ag: dict[str, Any]) -> str:
    cur = currents(ag)
    return f"; was busy with {','.join(cur)}" if ag.get("busy") and cur else ""


def _remote(ag: dict[str, Any], w: dict[str, Any]) -> bool:
    """True when the pool record `ag` or its fleet.json record `w` names the machine the worker runs on, or a T3 backend (T12)."""
    return bool(ag.get("machine") or w.get("machine") or ag.get("backend") == "t3" or w.get("backend") == "t3")


def prune(data: dict[str, Any], workers: dict[str, dict[str, Any]], sid: str | None, live: set[str] | None) -> tuple[list[tuple[Any, str]], list[tuple[Any, str]]]:
    """Drop agents that no longer exist from data["agents"] in place. -> (removed, kept): lists of (id, reason);
    `kept` holds the agents it could not judge. workers: {wid: {"name", "state", "machine"}}; live: Herdr agent names or None."""
    removed: list[tuple[Any, str]] = []
    kept: list[tuple[Any, str]] = []
    keep: list[Any] = []
    for ag in data.get("agents") or []:
        aid, w, why = ag.get("id"), workers.get(ag.get("id")), None
        if w is not None:  # a fleet worker
            if w.get("state") == "stopped":
                why = "fleet worker stopped"
            elif _remote(ag, w):  # its agent lives on another machine's Herdr: fleet.json alone judges it (#1065)
                pass
            elif live is None:
                kept.append((aid, "Herdr unreachable"))
            elif w.get("name") not in live:
                why = "fleet worker gone from Herdr"
        elif not ag.get("session"):
            kept.append((aid, f"no session recorded; sl pool remove {aid} if it is gone"))
        elif sid is None:
            kept.append((aid, "no session id to check it against"))
        elif ag["session"] != sid:
            why = f"in-process agent of session {ag['session']}, not this session"
        if why is None:
            keep.append(ag)
        else:
            removed.append((aid, why + _busy_part(ag)))
    if "agents" in data:
        data["agents"][:] = keep
    return removed, kept


def herdr_names() -> set[str] | None:
    """Names of Herdr's agents, or None when Herdr is missing, not running or answers with an error."""
    try:
        from superlite.backends import herdr as herdr_client
        return set(herdr_client.agent_states())
    except Exception:  # noqa: BLE001
        return None


def _workers(sd: str | Path) -> tuple[dict[str, dict[str, Any]], ContextManager[Any]]:
    """{wid: {"name", "state", "machine"}} of fleet.json; {} without fleet_state (it needs fcntl) and the no-op lock."""
    import contextlib
    try:
        from superlite.core.stores import fleet as fleet_store
    except ImportError:
        return {}, contextlib.nullcontext()
    ws = fleet_store.load(sd).get("workers")
    ws = ws if isinstance(ws, dict) else {}
    return {wid: {"name": fleet_store.name_of(sd, wid, w), "state": w.get("state"), "machine": w.get("machine"), "backend": w.get("backend")}
            for wid, w in ws.items() if isinstance(w, dict)}, fleet_store.locked(sd)


def _count(n: int) -> str:
    return f"{n} agent" + ("" if n == 1 else "s")


def prune_file(path: str | Path) -> list[str]:
    """Prune the pool at `path` under the fleet lock, save when something went, return the lines to print."""
    p = Path(path)
    if not p.exists():
        return [f"pool: no pool.json in {p.parent}"]
    sd, sid = p.parent, state.session_id()
    other = state.live_owner(sd)
    if other:
        from superlite.core import owners as core_owners  # lazy
        return [core_owners.not_pruned_line(sd, other)]
    workers, lock = _workers(sd)
    live = None
    if any(workers.get(ag.get("id")) not in (None, {}) and workers[ag["id"]].get("state") != "stopped"
           and not _remote(ag, workers[ag["id"]]) for ag in load(p).get("agents") or []):  # only a live local worker needs Herdr
        live = herdr_names()
    with lock:
        workers = _workers(sd)[0]  # reread under the lock: fleet.py may have changed it meanwhile
        data = load(p)
        total = len(data.get("agents") or [])
        removed, kept = prune(data, workers, sid, live)
        if removed:
            save(p, data)
    out = [f"removed {i} ({r})" for i, r in removed] + [f"kept {i} ({r})" for i, r in kept]
    out.append(f"pool: removed {len(removed)} of {_count(total)}" if removed else f"pool: nothing to prune ({_count(total)})")
    return out


def busy(data: dict[str, Any], aid: str, task: str, now_ms: float) -> dict[str, Any]:
    ag = find(data, aid)
    if ag is None:
        raise KeyError(aid)
    ag.update({"busy": True, "current": task, "busy_since": int(now_ms)})
    return ag


def free(data: dict[str, Any], aid: str) -> dict[str, Any]:
    ag = find(data, aid)
    if ag is None:
        raise KeyError(aid)
    ag["busy"] = False
    ag.pop("current", None)
    ag.pop("busy_since", None)
    return ag


def remove(data: dict[str, Any], aid: str) -> bool:
    """Drop agent `aid` from data["agents"] in place. True when it was there, False (data untouched) when not."""
    agents = data.get("agents") or []
    keep = [ag for ag in agents if ag.get("id") != aid]
    if len(keep) == len(agents):
        return False
    agents[:] = keep  # same list object
    return True


def context_k(transcript: str | Path) -> float | None:
    """Last assistant message's input + cache read + cache write (5m + 1h) tokens in thousands, or None."""
    try:
        lines = Path(transcript).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    usage = None
    for ln in lines:
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        msg = e.get("message") if isinstance(e, dict) and e.get("type") == "assistant" else None
        if isinstance(msg, dict) and isinstance(msg.get("usage"), dict):
            usage = msg["usage"]
    return None if usage is None else _usage_k(usage)


def _usage_k(usage: dict[str, Any]) -> float:
    """input + cache read + cache write (5m + 1h) tokens of one usage dict, in thousands, rounded to 0.1."""
    cc = usage.get("cache_creation")
    write = (cc.get("ephemeral_5m_input_tokens", 0) + cc.get("ephemeral_1h_input_tokens", 0)) if isinstance(cc, dict) \
        else usage.get("cache_creation_input_tokens", 0)
    return round((usage.get("input_tokens", 0) + usage.get("cache_read_input_tokens", 0) + write) / 1000, 1)


def _text_of(content: object) -> str | None:
    """The text of an assistant message's content (a string, or its text blocks joined with newlines); None without text."""
    if isinstance(content, str):
        return content
    parts: list[str] = [b.get("text") for b in content if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str)] if isinstance(content, list) else []
    return "\n".join(parts) if parts else None


def ready_k(transcript: str | Path) -> float | None:
    """Context in thousands of the agent's first assistant text when it starts with READY, else None (also for a missing file)."""
    try:
        lines = Path(transcript).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    seen = None  # last usage seen
    for ln in lines:
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        msg = e.get("message") if isinstance(e, dict) and e.get("type") == "assistant" else None
        if not isinstance(msg, dict):
            continue
        usage = msg.get("usage") if isinstance(msg.get("usage"), dict) else seen
        text = _text_of(msg.get("content"))
        if text is None or not text.strip():  # tool_use only or blank text: skipped
            seen = usage
            continue
        if not text.strip().startswith("READY") or usage is None:
            return None
        return _usage_k(usage)
    return None


def first_k(transcript: str | Path) -> float | None:
    """Context in thousands of the agent's first assistant record that carries usage, else None (also for a missing file)."""
    try:
        lines = Path(transcript).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    for ln in lines:
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        msg = e.get("message") if isinstance(e, dict) and e.get("type") == "assistant" else None
        if isinstance(msg, dict) and isinstance(msg.get("usage"), dict):
            return _usage_k(msg["usage"])
    return None


def latest_stops(sl_dir: str | Path) -> dict[str, tuple[float, str]]:
    """{agent_id: (t, transcript)} of the newest stop per agent_id."""
    out: dict[str, tuple[float, str]] = {}
    for e in mx.read_jsonl(Path(sl_dir) / "metrics.jsonl"):
        if e.get("ev") == "stop" and e.get("agent_id") and isinstance(e.get("t"), (int, float)):
            if e["agent_id"] not in out or e["t"] >= out[e["agent_id"]][0]:
                out[e["agent_id"]] = (e["t"], e.get("transcript") or "")
    return out


def stop_for(aid: str, stops: dict[str, tuple[float, str]]) -> tuple[float, str] | None:
    cands = [v for k, v in stops.items() if k == aid or Path(v[1]).name == f"agent-{aid}.jsonl"]
    return max(cands, key=lambda v: v[0]) if cands else None


def sync(data: dict[str, Any], sl_dir: str | Path, now_ms: float | None = None, baseline_k: Callable[[str | Path, str], float | None] | None = None) -> dict[str, Any]:
    """Refresh each agent's context_k, idle_min and busy from the stop records. BASELINE_K(sl_dir, worker id) gives a Herdr
    or T3 worker's READY context (default: the fleet_baseline_k hook)."""
    now_ms = time.time() * 1000 if now_ms is None else now_ms
    stops = latest_stops(sl_dir)
    has_fleet = (Path(sl_dir) / "fleet.json").is_file()
    for ag in data.setdefault("agents", []):
        if has_fleet and ag.get("backend") in ("herdr", "t3") and ag.get("baseline_k") is None:
            try:  # a Herdr agent's READY baseline, so eligibility counts only what it added
                base = (baseline_k or hooks.get("fleet_baseline_k"))(sl_dir, ag.get("id"))
            except Exception:  # noqa: BLE001
                base = None
            if base is not None:
                ag["baseline_k"] = base
        st = stop_for(ag.get("id"), stops)
        if st is None:
            continue
        t, tr = st
        if ag.get("backend") not in ("herdr", "t3") and ag.get("baseline_k") is None and tr:  # an in-process agent's READY baseline, kept once set
            base = ready_k(tr)
            if base is None:  # #1962: no READY turn; the first record holds the task message, not yet the prime it reads
                first = first_k(tr)
                pf = Path(sl_dir) / ("prime-haiku.md" if ag.get("tier") == "haiku" else "prime.md")  # assign.prime_k's rule; workflow sits above
                base = None if first is None else round(first + (pf.stat().st_size / 4000 if pf.is_file() else 0.0), 1)
            if base is not None:
                ag["baseline_k"] = base
        k = context_k(tr) if tr else None
        if k is not None:  # an unreadable transcript keeps the old value
            ag["context_k"] = k
        ag["idle_min"] = max(0.0, round((now_ms - t) / 60000, 1))
        if ag.get("busy") and ag.get("busy_since") is not None and t > ag["busy_since"]:
            ag["busy"] = False
    return data


def synced_count(data: dict[str, Any], sl_dir: str | Path) -> int:
    stops = latest_stops(sl_dir)
    return sum(1 for ag in data.get("agents", []) if stop_for(ag.get("id"), stops))


def line(ag: dict[str, Any]) -> str:
    cur = f" current={ag['current']}" if ag.get("current") else ""
    return (f"{ag['id']} tier={ag.get('tier')} busy={bool(ag.get('busy'))}{cur} tasks={len(ag.get('tasks', []))} "
            f"context_k={ag.get('context_k')} idle_min={ag.get('idle_min')}")


def main(argv: Sequence[str] | None = None) -> int:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--pool", default=state.pool_path())  # the session's run, else ./.superlite
    common.add_argument("--plan", default=argparse.SUPPRESS, help="accepted and ignored (#336)")
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0],
                                 epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")
    ap.add_argument("--plan", help="accepted and ignored (#336)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("add", parents=[common])
    s.add_argument("id")
    s.add_argument("--tier", required=True)
    s.add_argument("--current")
    s = sub.add_parser("busy", parents=[common])
    s.add_argument("id")
    s.add_argument("task")
    s = sub.add_parser("free", parents=[common])
    s.add_argument("id")
    s = sub.add_parser("remove", parents=[common])
    s.add_argument("id")
    sub.add_parser("list", parents=[common])
    sub.add_parser("sync", parents=[common])
    sub.add_parser("prune", parents=[common])
    a = ap.parse_args(argv)
    if a.cmd == "prune":
        print("\n".join(prune_file(a.pool)))
        return 0
    data, now = load(a.pool), int(time.time() * 1000)
    try:
        if a.cmd == "add":
            ag = add(data, a.id, a.tier, a.current)
            if state.session_id():
                ag["session"] = state.session_id()
            if a.current:
                ag["busy_since"] = now
        elif a.cmd == "busy":
            ag = busy(data, a.id, a.task, now)
        elif a.cmd == "free":
            ag = free(data, a.id)
        elif a.cmd == "remove":
            if not remove(data, a.id):
                raise KeyError(a.id)
            save(a.pool, data)
            print(f"removed {a.id}")
            return 0
        elif a.cmd == "list":
            for ag in data.get("agents", []):
                print(line(ag))
            return 0
        else:  # sync
            sl = Path(a.pool).parent
            n = synced_count(data, sl)
            sync(data, sl, now)
            save(a.pool, data)
            print(f"synced {n} agent(s)")
            return 0
    except KeyError as e:
        print(f"unknown agent: {e.args[0]}", file=sys.stderr)
        return 2
    save(a.pool, data)
    print(line(ag))
    return 0


if __name__ == "__main__":
    sys.exit(main())
