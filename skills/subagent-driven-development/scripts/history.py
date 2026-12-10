#!/usr/bin/env python3
"""Persistent run history: one aggregate row per task per run, and stats derived by feature band.

    history.py write  --plan P [--dir <state folder>] [--run ID]   rows of this run -> history, then derive
    history.py read   [--n 20] [--band B]                      last rows (JSON lines)
    history.py derive [--project .superlite]                   rebuild stats.json (global and project)
    history.py import FILE...                                  bench/results/*.json score files -> rows

Files: `$SUPERLITE_HOME/history.jsonl` (default `~/.superlite/`), append-only, plus `stats.json` there and a
per-project copy of both under `.superlite/`. Aggregates only: no code, prompts or file contents.
Readers count rows with an equal content key once (`unique_rows`); `write` skips a run's rows the project history already holds.

ROW SCHEMA (v1), one JSON object per line:
  v 1, date (YYYY-MM-DD), run (id), source ("run" | "import"), language (python, typescript, javascript,
  go, rust, csharp, java, ruby, swift, unknown: from the repo's marker files), task (Tn),
  kind (mechanical|design), loc, components, tests (fast|slow), focus (sorted Review Focus categories
  of the task's package), band (see band_of), critical_path (bool; predicted for source=run, actual for
  imports), slack_min (predicted slack in minutes, or actual slack_s / 60 for imports),
  tier (haiku|sonnet|opus), agent_type, model, prime_bytes, duration_s, tokens {in,out,cache_read,cache_write},
  cost_usd, tool_calls, first_time_pass (true|false|null), rework_s, rework_cost, pred_min,
  experiment (the `sl experiment` id the run claimed, else null; source=run only), run_config (the run config id the
  run ran under, from its run-config.json, else null; source=run only).
STATS (stats.json): {v, updated, rows, bands: {band: S}, tiers: {tier: S}, bands_by_tier: {tier|band: S}} with
  S = {n, ftp_n, ftp_rate, mean_s, p90_s, mean_cost}. Same rows, same stats (sorted keys, no clock in S).
Stdlib only.
"""
from __future__ import annotations
from typing import TYPE_CHECKING, Any
import argparse
import json
import math
import os
import io
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package

if TYPE_CHECKING:
    from superlite.core import plan as core_plan

MARKERS = [("tsconfig.json", "typescript"), ("package.json", "javascript"), ("go.mod", "go"), ("Cargo.toml", "rust"),
           ("pyproject.toml", "python"), ("setup.py", "python"), ("requirements.txt", "python"), ("pom.xml", "java"),
           ("build.gradle", "java"), ("Gemfile", "ruby"), ("Package.swift", "swift")]
SUFFIX_MARKERS = [(".csproj", "csharp"), (".sln", "csharp"), (".xcodeproj", "swift"), (".xcworkspace", "swift")]


def home() -> Path:
    return Path(os.environ.get("SUPERLITE_HOME") or Path.home() / ".superlite")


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
    out = []
    if p.is_file():
        for ln in p.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                e = json.loads(ln)
            except ValueError:
                continue
            if isinstance(e, dict):
                out.append(e)
    return unique_rows(out)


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


def predicted_flags(plan: core_plan.Plan, args: argparse.Namespace | None = None) -> dict[str, dict[str, Any]]:
    """{task: {critical_path, slack_min, pred_min}} from the predicted schedule (unlimited lanes, CPM)."""
    import _orchestrator_schedule as osched
    args = args or osched.schedule_defaults("x")
    rep = osched.schedule_report(plan, args)
    graph, times = rep["graph"], rep["times"]
    es: dict[str, float] = {}
    order = list(graph)
    for _ in order:  # passes of a relaxation (graph is small)
        for t in order:
            es[t] = max([es.get(d, 0.0) + times.get(d, 0.0) for d in graph[t]] or [0.0])
    total = max((es[t] + times.get(t, 0.0) for t in order), default=0.0)
    succ: dict[str, list[str]] = {t: [] for t in order}
    for t in order:
        for d in graph[t]:
            succ.setdefault(d, []).append(t)
    lf: dict[str, float] = {}
    for _ in order:
        for t in order:
            lf[t] = min([lf.get(s, total) - times.get(s, 0.0) for s in succ.get(t, [])] or [total])
    out = {}
    for t in order:
        slack = round(lf[t] - (es[t] + times.get(t, 0.0)), 3)
        out[t] = {"critical_path": t in set(rep["critical_path"]), "slack_min": max(0.0, slack), "pred_min": round(times.get(t, 0.0), 3)}
    return out


def plan_document(plan_path: str | Path) -> str | Path:  # a plan file as given; a run folder resolves to the plan its run names (#668)
    """-> the plan path; a folder without a plan raises plan_tools.PlanError, a path that is no folder is returned unchanged."""
    if not Path(plan_path).is_dir():
        return plan_path
    import orchestrator
    from superlite.core import plan as core_plan
    import state
    found = orchestrator.plan_file(state.plan_dir(plan_path))
    if found is None:
        raise core_plan.PlanError(f"--plan {plan_path} is a run folder with no plan file (stable.json, pool.json and plan.md name none); pass the plan file")
    return found


def run_rows(plan_path: str | Path, sl_dir: str | Path | None = None, run_id: str | None = None) -> list[dict[str, Any]]:
    """Rows for this run from metrics.jsonl, the plan, routing and the prime files."""
    import state
    sl_dir = state.default_dir() if sl_dir is None else sl_dir
    import metrics
    from superlite.core import plan as core_plan
    plan_path = plan_document(plan_path)
    import routing
    sl = Path(sl_dir)
    plan = core_plan.Plan.load(str(plan_path))
    recs = metrics.task_records(sl, plan_path)
    flags = predicted_flags(plan)
    tiers = routing.read_tiers(str(plan_path))
    focus = core_plan.review_focus_cases(plan)
    lang = detect_language(Path(sl).resolve().parent)
    prime = {t: (sl / name).stat().st_size if (sl / name).is_file() else None for t, name in (("sonnet", "prime.md"), ("haiku", "prime-haiku.md"), ("opus", "prime.md"))}
    rid = run_id or datetime.now().strftime("%Y%m%d-%H%M%S")
    import experiment
    exp = (experiment.for_plan(plan_path, sl) or {}).get("id")  # the experiment this run claimed (#53)
    try:  # the run config this run ran under (#682)
        rc_id = json.loads((sl / "run-config.json").read_text(encoding="utf-8"))["id"]
    except (OSError, ValueError, KeyError, TypeError):
        rc_id = None
    rows = []
    for r in recs:
        task = plan.by_id.get(r["task"])
        parts = {s.lower() for o in (task.owns if task else []) for s in __import__("re").split("[/.]", o)}
        cats = sorted({c for pkg, cs in focus.items() if pkg in parts for c in cs})
        f = flags.get(r["task"], {})
        tier = tiers.get(r["task"]) or (r["model"] if r["model"] in ("haiku", "opus") else "sonnet")
        tk = r["tokens"]
        rows.append({"v": 1, "date": date.today().isoformat(), "run": rid, "source": "run", "language": lang, "task": r["task"],
                     "kind": r["kind"], "loc": r["loc"], "components": r["components"], "tests": r["tests"], "focus": cats,
                     "band": band_of(r["kind"], r["loc"], r["tests"]), "critical_path": f.get("critical_path"),
                     "slack_min": f.get("slack_min"), "tier": tier, "agent_type": r["agent_type"], "model": r["model"],
                     "prime_bytes": prime.get(tier), "duration_s": r["duration_s"],
                     "tokens": {"in": tk["in"], "out": tk["out"], "cache_read": tk["cache_read"], "cache_write": tk["cache_write"]},
                     "cost_usd": r["cost_usd"], "tool_calls": r["tool_calls"], "first_time_pass": r["first_time_pass"],
                     "rework_s": r["rework_s"], "rework_cost": r["rework_cost"], "pred_min": f.get("pred_min"),
                     "experiment": exp, "run_config": rc_id})
    return rows


def record_run(plan_path: str | Path, sl_dir: str | Path | None = None, run_id: str | None = None) -> list[dict[str, Any]]:
    """Append this run's rows (global and project) and refresh both stats files."""
    import state
    sl_dir = state.default_dir() if sl_dir is None else sl_dir
    proj = Path(sl_dir) / "history.jsonl"
    have = read_rows(proj)
    seen = {(r.get("run"), r.get("task")) for r in have}
    keys = {row_key(r) for r in have}
    rows = [r for r in unique_rows(run_rows(plan_path, sl_dir, run_id)) if (r.get("run"), r.get("task")) not in seen and row_key(r) not in keys]
    held = {row_key(g) for g in read_rows()}
    fresh = [r for r in rows if row_key(r) not in held]
    if fresh:
        append_rows(fresh)
    if rows:
        append_rows(rows, proj)
    write_stats(read_rows(), home() / "stats.json")
    write_stats(read_rows(Path(sl_dir) / "history.jsonl"), Path(sl_dir) / "stats.json")
    return rows


def import_file(path: str | Path) -> list[dict[str, Any]]:
    """Rows from a bench score file (`tasks` records as bench/taskmetrics.py writes them)."""
    p = Path(path)
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split(chr(10))[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("write")
    w.add_argument("--plan", required=True)
    w.add_argument("--dir", default=None, help="the .superlite folder (default: the state folder)")
    w.add_argument("--run")
    r_ = sub.add_parser("read")
    r_.add_argument("--n", type=int, default=20)
    r_.add_argument("--band")
    r_.add_argument("--plan", help="accepted and ignored (#336)")
    d = sub.add_parser("derive")
    d.add_argument("--project", default=None)
    d.add_argument("--plan", help="accepted and ignored (#336)")
    i = sub.add_parser("import")
    i.add_argument("files", nargs="+")
    i.add_argument("--plan", help="accepted and ignored (#336)")
    a = ap.parse_args(argv)
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    if a.cmd == "write":
        from superlite.core import plan as core_plan
        try:
            rows = record_run(a.plan, a.dir, a.run)
        except core_plan.PlanError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        print(f"history: {len(rows)} rows appended to {home() / 'history.jsonl'}")
    elif a.cmd == "read":
        rows = [r for r in read_rows() if not a.band or r.get("band") == a.band][-a.n:]
        for r in rows:
            print(json.dumps(r, sort_keys=True))
    elif a.cmd == "derive":
        st = write_stats(read_rows(), home() / "stats.json")
        if a.project:
            write_stats(read_rows(Path(a.project) / "history.jsonl"), Path(a.project) / "stats.json")
        print(f"stats: rows={st['rows']} bands={len(st['bands'])}")
    else:  # import
        have = {(r.get("run"), r.get("task")) for r in read_rows() if r.get("source") == "import"}
        new = [r for f in a.files for r in import_file(f) if (r["run"], r["task"]) not in have]
        if new:
            append_rows(new)
        write_stats(read_rows(), home() / "stats.json")
        print(f"history: imported {len(new)} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
