"""Persistent run history: aggregate rows per task per run, their content key, and stats by feature band.

L1 part of scripts/history.py, which keeps the CLI and the rows of a finished run (they read the plan, routing and
the predicted schedule) and re-exports these names. The row schema and the stats format are in that file's docstring.
Stdlib only.
"""
from __future__ import annotations

import json
import math
from datetime import datetime
from pathlib import Path
from typing import Any

from superlite.core import jsonfile
from superlite.core.state import home  # $SUPERLITE_HOME, default ~/.superlite

MARKERS = [("tsconfig.json", "typescript"), ("package.json", "javascript"), ("go.mod", "go"), ("Cargo.toml", "rust"),
           ("pyproject.toml", "python"), ("setup.py", "python"), ("requirements.txt", "python"), ("pom.xml", "java"),
           ("build.gradle", "java"), ("Gemfile", "ruby"), ("Package.swift", "swift")]


SUFFIX_MARKERS = [(".csproj", "csharp"), (".sln", "csharp"), (".xcodeproj", "swift"), (".xcworkspace", "swift")]


def detect_language(root: str | Path = ".") -> str:
    root = Path(root)
    for name, lang in MARKERS:
        if (root / name).exists():
            return lang
    try:
        names = [p.name for p in root.iterdir()]
    except OSError:
        return "unknown"
    for suf, lang in SUFFIX_MARKERS:
        if any(n.endswith(suf) for n in names):
            return lang
    return "unknown"


def band_of(kind: str | None, loc: int | None, tests: str | None) -> str:
    """kind/loc band/tests: `mechanical/le150/fast`. loc bands: le60, le150, le300, gt300, unk."""
    lb = "unk" if loc is None else ("le60" if loc <= 60 else "le150" if loc <= 150 else "le300" if loc <= 300 else "gt300")
    return f"{kind or 'design'}/{lb}/{tests or 'fast'}"


def row_key(row: dict[str, Any]) -> str:  # the content key: date, language, task, duration, tokens in and out, model
    tk = row.get("tokens") if isinstance(row, dict) else None
    tk = tk if isinstance(tk, dict) else {}
    parts = [row.get(k) for k in ("date", "language", "task", "duration_s")] + [tk.get("in"), tk.get("out"), row.get("model")]
    return json.dumps(parts, sort_keys=True, default=str)


def unique_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:  # the first row of each content key, in order
    seen: set[str] = set()
    out = []
    for r in rows:
        k = row_key(r)
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out


def read_rows(path: str | Path | None = None) -> list[dict[str, Any]]:
    p = Path(path) if path else home() / "history.jsonl"
    return unique_rows(jsonfile.read_jsonl(p) if p.is_file() else [])


def append_rows(rows: list[dict[str, Any]], path: str | Path | None = None) -> Path:
    p = Path(path) if path else home() / "history.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, sort_keys=True) + chr(10))
    return p


def _stat(rows: list[dict[str, Any]]) -> dict[str, Any]:
    durs = sorted(r["duration_s"] for r in rows if isinstance(r.get("duration_s"), (int, float)))
    costs = [r["cost_usd"] for r in rows if isinstance(r.get("cost_usd"), (int, float))]
    ftp = [r["first_time_pass"] for r in rows if r.get("first_time_pass") is not None]
    return {"n": len(rows), "ftp_n": len(ftp), "ftp_rate": round(sum(1 for x in ftp if x) / len(ftp), 4) if ftp else None,
            "mean_s": round(sum(durs) / len(durs), 1) if durs else None,
            "p90_s": durs[min(len(durs) - 1, math.ceil(0.9 * len(durs)) - 1)] if durs else None,
            "mean_cost": round(sum(costs) / len(costs), 6) if costs else None}


def derive(rows: list[dict[str, Any]]) -> dict[str, Any]:
    bands: dict[str, list[dict[str, Any]]] = {}
    tiers: dict[str, list[dict[str, Any]]] = {}
    both: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        b = r.get("band") or band_of(r.get("kind"), r.get("loc"), r.get("tests"))
        t = r.get("tier") or "unknown"
        bands.setdefault(b, []).append(r)
        tiers.setdefault(t, []).append(r)
        both.setdefault(f"{t}|{b}", []).append(r)
    return {"v": 1, "rows": len(rows), "bands": {k: _stat(v) for k, v in sorted(bands.items())},
            "tiers": {k: _stat(v) for k, v in sorted(tiers.items())},
            "bands_by_tier": {k: _stat(v) for k, v in sorted(both.items())}}


def write_stats(rows: list[dict[str, Any]], path: str | Path) -> dict[str, Any]:
    st = derive(rows)
    full = dict(st, updated=datetime.now().isoformat(timespec="seconds"))
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(full, indent=1, sort_keys=True), encoding="utf-8")
    return st


def load_stats(path: str | Path | None = None) -> dict[str, Any]:
    for p in ([Path(path)] if path else [home() / "stats.json"]):
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    return {}


def project_stats(sl_dir: str | Path) -> dict[str, Any]:
    """The run's own stats first, else the global ones: what lint and dispatch cite."""
    return load_stats(Path(sl_dir) / "stats.json") or load_stats()


def import_file(path: str | Path) -> list[dict[str, Any]]:
    """Rows from a bench score file (`tasks` records as bench/taskmetrics.py writes them)."""
    p = Path(path)
    d = jsonfile.read_json(p)
    tasks = d.get("tasks") if isinstance(d, dict) else d
    if not isinstance(tasks, list):
        return []
    run = p.stem
    day = datetime.fromtimestamp(p.stat().st_mtime).date().isoformat()
    rows = []
    for r in tasks:
        if not isinstance(r, dict) or not r.get("task"):
            continue
        tk = r.get("tokens") or {}
        slack = r.get("slack_s")
        rows.append({"v": 1, "date": day, "run": run, "source": "import", "language": "python", "task": r["task"],
                     "kind": r.get("kind"), "loc": r.get("loc"), "components": r.get("components"), "tests": r.get("tests"),
                     "focus": [], "band": band_of(r.get("kind"), r.get("loc"), r.get("tests")),
                     "critical_path": r.get("on_critical_path"), "slack_min": round(slack / 60, 3) if isinstance(slack, (int, float)) else None,
                     "tier": r.get("tier_planned") or (r.get("model") if r.get("model") in ("haiku", "opus") else "sonnet"), "agent_type": None,
                     "model": r.get("model"), "prime_bytes": None, "duration_s": r.get("duration_s"),
                     "tokens": {"in": tk.get("in"), "out": tk.get("out"), "cache_read": tk.get("cache_read"), "cache_write": tk.get("cache_write")},
                     "cost_usd": r.get("cost_usd"), "tool_calls": r.get("tool_calls"), "first_time_pass": r.get("first_time_pass"),
                     "rework_s": r.get("rework_s"), "rework_cost": r.get("rework_cost"), "pred_min": None})
    return rows
