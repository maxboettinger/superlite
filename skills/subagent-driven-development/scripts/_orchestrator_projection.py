"""The run's forecast, saved once at the first stable lint as `.superlite/projection.json` (W2.0, from report, which re-exports it)."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import _moved  # noqa: F401 | puts src/ on sys.path for the superlite package
import _orchestrator_schedule as osched
import predict
from superlite.core.plan import Plan


PROJECTION = "projection.json"


def _sha(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]


def build_projection(plan_path: str | Path | None) -> dict[str, Any]:
    """The forecast: per-task minutes and cost, run totals, wall-clock (CPM build minutes) and the critical path."""
    plan = Plan.load(str(plan_path))
    rep = osched.schedule_report(plan, osched.schedule_defaults("x"))
    pred = predict.predict_plan(plan, predict.load_models(), predict.load_coef())
    times = rep["times"]
    tasks = {t: {"pred_min": round(times[t], 3), "model": (pred["tasks"].get(t) or {}).get("model"),
                 "cost_usd": ((pred["tasks"].get(t) or {}).get("cost") or {}).get("total")} for t in times}
    return {"v": 1, "saved": datetime.now().isoformat(timespec="seconds"), "plan_sha": _sha(str(plan_path)),
            "wall_min": round(rep["build_min"], 3), "critical_path": list(rep["critical_path"]),
            "critical_path_min": round(rep["critical_path_min"], 3), "peak_width": rep["peak_width"],
            "sum_task_min": round(sum(times.values()), 3), "cost_usd": pred["totals"]["cost_usd"]["total"],
            "agents": len(times), "tasks": tasks}


def save_projection(plan_path: str | Path, sl_dir: str | Path, force: bool = False) -> Path | None:
    """Write `.superlite/projection.json` once (the first successful stable lint); later calls keep the forecast."""
    out = Path(sl_dir) / PROJECTION
    if out.is_file() and not force:
        return None
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(build_projection(plan_path), indent=1), encoding="utf-8")
    return out
