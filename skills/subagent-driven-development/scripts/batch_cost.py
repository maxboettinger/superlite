#!/usr/bin/env python3
"""One cost and quality row per backlog batch (#680): `<root>/.superlite/batch-costs.jsonl`, append-only.

    batch_cost.record(root, batch, end)         build the row and append it; None when anything fails
    batch_cost.save_snapshot(root, bid, wt)     keep the lead worktree's workers, tests and quality before ship removes it
    batch_cost.read_rows(root)                  every row of the file
"""
from __future__ import annotations
import json
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import batch_grade  # noqa: E402
import batch_waits  # noqa: E402
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package
from superlite.core.stores import fleet as fleet_store  # noqa: E402
import metrics  # noqa: E402

TOKENS = ("input", "cache_read", "cache_write", "output", "thinking")


def costs_path(root: str | Path) -> Path:
    return Path(root) / ".superlite" / "batch-costs.jsonl"


def read_rows(root: str | Path) -> list[dict[str, Any]]:
    try:
        lines = costs_path(root).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


def _snap_path(root: str | Path, bid: str) -> Path:
    return Path(root) / ".superlite" / "backlog" / f"{bid}.snapshot.json"


def save_snapshot(root: str | Path, bid: str, wt: str | Path) -> Path | None:
    try:
        sd = Path(wt) / ".superlite"
        if not sd.is_dir():
            return None
        snap = batch_grade.snapshot(sd)
        p = _snap_path(root, bid)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(snap, sort_keys=True), encoding="utf-8")
        return p
    except Exception:  # recording never changes an outcome
        return None


def _snapshot(root: str | Path, batch: dict[str, Any]) -> dict[str, Any]:  # fresh worktree, else the saved file, else an empty one
    wt = batch.get("worktree")
    if wt and (Path(wt) / ".superlite").is_dir():
        save_snapshot(root, batch["id"], wt)
        return batch_grade.snapshot(Path(wt) / ".superlite")
    try:
        snap = json.loads(_snap_path(root, batch["id"]).read_text(encoding="utf-8"))
        if isinstance(snap, dict):
            return snap
    except (OSError, ValueError):
        pass
    return batch_grade.snapshot(Path(root) / ".superlite" / "backlog" / "missing-worktree")


def _lead_transcripts(sd: str | Path, wid: str, worker: dict[str, Any]) -> list[str]:  # distinct own stop transcripts in order
    out: list[str] = []
    try:
        lines = (Path(sd) / "metrics.jsonl").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return out
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict) or e.get("ev") != "stop" or e.get("agent_id") != wid or not e.get("transcript"):
            continue
        if e["transcript"] not in out and fleet_store.own_stop(e, worker):
            out.append(e["transcript"])
    return out


def _effort(worker: dict[str, Any] | None) -> str | None:
    argv = ((worker or {}).get("launch") or {}).get("argv") or []
    for i, a in enumerate(argv[:-1]):
        if a == "--effort":
            return str(argv[i + 1])
    return None


def _one(sd: Path, batch: dict[str, Any], wid: str, recorded: str | None = None) -> dict[str, Any]:
    try:
        state: Any = fleet_store.load(sd)  # parsed fleet.json
        worker = state["workers"].get(wid) or {}
    except (OSError, ValueError, KeyError, AttributeError):
        worker = {}
    wt = batch.get("worktree") or worker.get("worktree")  # only transcripts of this batch's worktree count
    own = dict(worker, worktree=wt) if wt else worker
    tokens, cost, turns, wall, blocked, kinds = dict.fromkeys(TOKENS, 0), 0.0, 0, 0.0, 0.0, {}
    wake, best_model, best_turns = {}, None, 0
    comps, pre = 0, 0
    for tr in _lead_transcripts(sd, wid, own):
        u = metrics.session_usage(tr, kind=batch_waits.lead_kind)
        turns += u["turns"]
        cost += u["cost_usd"]
        wall += u.get("wall_s") or 0.0
        comps += u.get("compactions", 0)
        pre = max(pre, u.get("pre_tokens", 0))
        for k in TOKENS:
            tokens[k] += u["tokens"].get(k, 0)
        for kind, v in (u.get("kinds") or {}).items():
            c = kinds.setdefault(kind, {"turns": 0, "cost_usd": 0.0})
            c["turns"] += v["turns"]
            c["cost_usd"] = round(c["cost_usd"] + v["cost_usd"], 6)
        if u["turns"] > best_turns:
            best_turns, best_model = u["turns"], u.get("model")
        w = batch_waits.waits(tr)
        blocked += w.get("blocked_wait_s") or 0.0
        for k, n in (w.get("wakeups") or {}).items():
            wake[k] = wake.get(k, 0) + n
    return {"model": best_model or recorded or worker.get("tier"), "effort": _effort(worker), "turns": turns, "tokens": tokens,
            "cost_usd": round(cost, 6), "wall_s": round(wall, 3), "blocked_wait_s": round(blocked, 3), "wakeups": wake, "kinds": kinds,
            "compactions": comps, "pre_tokens": pre}


def _leads(batch: dict[str, Any]) -> list[dict[str, Any]]:  # the batch's lead records, distinct ids in order
    out = []
    for x in batch.get("leads") or [{"id": batch.get("lead"), "phase": "single"}]:
        if isinstance(x, dict) and x.get("id") and all(x["id"] != y["id"] for y in out):
            out.append(x)
    return out or [{"id": batch.get("lead"), "phase": "single"}]


def _lead(sd: Path, batch: dict[str, Any]) -> dict[str, Any]:  # sum over the distinct lead ids; model and effort of the first
    parts = [_one(sd, batch, x["id"], x.get("model")) for x in _leads(batch)]
    out: dict[str, Any] = dict(parts[0], tokens=dict.fromkeys(TOKENS, 0), kinds={}, wakeups={})
    out["cost_usd"] = round(sum(p["cost_usd"] for p in parts), 6)
    out["turns"] = sum(p["turns"] for p in parts)
    out["wall_s"] = round(sum(p["wall_s"] for p in parts), 3)
    out["blocked_wait_s"] = round(sum(p["blocked_wait_s"] for p in parts), 3)
    out["compactions"] = sum(p["compactions"] for p in parts)
    out["pre_tokens"] = max(p["pre_tokens"] for p in parts)
    for p in parts:
        for k in TOKENS:
            out["tokens"][k] += p["tokens"][k]
        for k, n in p["wakeups"].items():
            out["wakeups"][k] = out["wakeups"].get(k, 0) + n
        for kind, v in p["kinds"].items():
            c = out["kinds"].setdefault(kind, {"turns": 0, "cost_usd": 0.0})
            c["turns"] += v["turns"]
            c["cost_usd"] = round(c["cost_usd"] + v["cost_usd"], 6)
    if len(parts) == 1:  # the single result is today's, unchanged
        return parts[0]
    return out


def _lead_rows(sd: Path, batch: dict[str, Any]) -> list[dict[str, Any]]:  # one summary per lead
    rows = []
    for x in _leads(batch):
        u = _one(sd, batch, x["id"], x.get("model"))
        rows.append({"id": x["id"], "phase": x.get("phase") or "single", "model": u["model"], "effort": x.get("effort") or u["effort"],
                     "turns": u["turns"], "tokens": u["tokens"], "cost_usd": u["cost_usd"], "wall_s": u["wall_s"],
                     "compactions": u["compactions"], "pre_tokens": u["pre_tokens"]})
    return rows


def build_row(root: str | Path, batch: dict[str, Any], end: str) -> dict[str, Any]:
    sd = Path(root) / ".superlite"
    snap = _snapshot(root, batch)
    workers = snap.get("workers") or {}
    total_tokens = dict.fromkeys(TOKENS, 0)
    for v in workers.values():
        for k in TOKENS:
            total_tokens[k] += (v.get("tokens") or {}).get(k, 0)
    total = {"n": sum(v.get("n", 0) for v in workers.values()), "tokens": total_tokens,
             "cost_usd": round(sum(v.get("cost_usd", 0.0) for v in workers.values()), 6),
             "unmeasured": sum(v.get("unmeasured", 0) for v in workers.values())}
    arm = {"experiment": None, "arm": None}
    try:  # the batch's experiment and arm; a failure never breaks the row
        import experiment
        a = experiment.assignment(root, batch["id"]) or {}
        arm = {"experiment": a.get("experiment"), "arm": a.get("arm")}
    except Exception:
        pass
    return {"v": 1, "row": "batch", "t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "batch": batch["id"],
            "issues": batch.get("issues"), "config": batch.get("run_config") or "default", "end": end, "pr": batch.get("pr"), "version": batch.get("version"),
            "lead": _lead(sd, batch), "leads": _lead_rows(sd, batch), "workers": workers, "workers_total": total, "tests": snap.get("tests") or {},
            "grade": batch_grade.grade(snap.get("quality") or {}, batch), "experiment": arm["experiment"], "arm": arm["arm"]}


def record(root: str | Path, batch: dict[str, Any], end: str) -> dict[str, Any] | None:  # build and append one row; None on any failure
    try:
        row = build_row(root, batch, end)
        p = costs_path(root)
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, sort_keys=True) + "\n")  # one write
        return row
    except Exception:  # recording never changes an outcome
        return None
