#!/usr/bin/env python3
"""Backfill of the local event log: rebuild contract lines from the existing ledgers (`sl telemetry export`).

    telemetry_export.py is reached through `sl telemetry export --since YYYY-MM-DD [--root DIR]... [--out FILE]`

`rebuild(since, roots, home) -> list[dict]`: `agent_stop` per `<home>/history.jsonl` row, `run_start` and `run_end` per run
archive `<root>/.superlite/runs/*/` (both carry mode, orchestrator and fleet from run.json), `dispatch` per archived `metrics.jsonl` launch row, `tests` per archived
`test-summary-*.json`, `batch` per `<root>/.superlite/batch-costs.jsonl` row, `feedback` per `<home>/feedback.jsonl` entry; every
line carries `backfill: true`, sorted by `t`. Free text of the sources (`desc`, `last`, `text`, failure names) is never copied.
`main(a)` prints the lines, or writes `--out` whole; a bad date exits 2. Never writes `events.jsonl`. Stdlib only.
"""
from __future__ import annotations
from collections.abc import Iterable, Iterator, Sequence
from typing import Any
import argparse
import json
import re
import subprocess
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from superlite.core import jsonfile  # noqa: E402
from superlite.core import telemetry  # noqa: E402

TASK_RE = re.compile(r"^\s*([A-Z]{1,3}\d+[A-Za-z]?)\b")  # a task id at the start of a launch description, as the live writer reads it; the rest is never read


def _rows(path: str | Path) -> list[dict[str, Any]]:  # the JSON objects of a JSONL file; bad lines skipped
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out = []
    for raw in text.splitlines():
        try:
            row = json.loads(raw)
        except ValueError:
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


def _utc(dt: datetime) -> datetime:  # a datetime as UTC; a naive one is local time
    return (dt.astimezone() if dt.tzinfo is None else dt).astimezone(timezone.utc)


def _stamp(dt: datetime) -> str:
    return _utc(dt).strftime("%Y-%m-%dT%H:%M:%S.") + f"{_utc(dt).microsecond // 1000:03d}Z"


def _when(v: object) -> datetime | None:  # epoch seconds or ms, ISO text or YYYY-MM-DD, as a UTC datetime; None when unreadable
    try:
        if isinstance(v, bool):
            return None
        if isinstance(v, (int, float)):
            return datetime.fromtimestamp(v / 1000 if v > 1e11 else v, timezone.utc)
        if isinstance(v, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", v):
            return datetime.fromisoformat(v).replace(tzinfo=timezone.utc)
        if isinstance(v, str):
            return _utc(datetime.fromisoformat(v.replace("Z", "+00:00")))
    except (ValueError, OverflowError, OSError):
        return None
    return None


def _line(kind: str, when: datetime, **fields: object) -> dict[str, Any]:  # one validated-shape line, or a dict the caller drops
    line = {"v": 1, "t": _stamp(when), "kind": kind}
    for k in telemetry.COMMON[3:]:
        line[k] = fields.pop(k, None)
    for k in telemetry.KINDS[kind]:
        line[k] = fields.get(k)
    line["backfill"] = True
    return line


def _num(v: object) -> int | float | None:  # a number or None
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _str(v: object) -> str | None:  # a short string or None
    return v if isinstance(v, str) and v else None


def _history(home: str | Path) -> Iterator[dict[str, Any]]:
    for row in _rows(Path(home) / "history.jsonl"):
        when = _when(row.get("date"))
        if when is None:
            continue
        tok = row.get("tokens")
        tok = {k: tok.get(k) for k in ("in", "out", "cache_read", "cache_write")} if isinstance(tok, dict) else None
        yield _line("agent_stop", when, run=_str(row.get("run")), task=_str(row.get("task")), role=None,
                    model=_str(row.get("model")), duration_s=_num(row.get("duration_s")), tokens=tok,
                    cost_usd=_num(row.get("cost_usd")), tool_calls=_num(row.get("tool_calls")))


def _feedback(home: str | Path) -> Iterator[dict[str, Any]]:
    for e in _rows(Path(home) / "feedback.jsonl"):
        when = _when(e.get("date"))
        if when is not None:
            yield _line("feedback", when, fkind=_str(e.get("kind")))  # reason and text are free text


def _batches(root: str | Path) -> Iterator[dict[str, Any]]:
    for row in _rows(Path(root) / ".superlite" / "batch-costs.jsonl"):
        when = _when(row.get("t"))
        if when is None:
            continue
        raw_lead = row.get("lead")
        lead: dict[str, Any] = raw_lead if isinstance(raw_lead, dict) else {}
        yield _line("batch", when, repo_root=str(root), batch=_str(row.get("batch")), state=_str(row.get("end")),
                    lead_model=_str(lead.get("model")), pr=row.get("pr") if isinstance(row.get("pr"), (int, str)) else None)


def _archive(d: Path) -> Iterator[dict[str, Any]]:  # the lines of one run archive
    man, rep = jsonfile.read_object(d / "run.json", errors="replace"), jsonfile.read_object(d / "build-report.json", errors="replace")
    run = _str(man.get("run_id")) or d.name
    root = str(d.parent.parent.parent)  # <root>/.superlite/runs/<archive>
    log = [r for r in _rows(d / "lint-log.jsonl") if _when(r.get("time"))]
    first = _when(log[0]["time"]) if log else None
    ended = _when(man.get("ended"))
    m = re.match(r"(\d{8})-(\d{6})", d.name)
    named = _when(f"{m[1][:4]}-{m[1][4:6]}-{m[1][6:]}T{m[2][:2]}:{m[2][2:4]}:{m[2][4:]}") if m else None  # local time
    start = first or named or ended
    stable = max((r["stable"] for r in log if isinstance(r.get("stable"), int)), default=None)
    tasks = len(rep["tasks"]) if isinstance(rep.get("tasks"), list) else stable
    plan = man.get("plan")
    mode = _str(man.get("mode")) or ("backlog" if man.get("batch") else None)
    orch = man.get("orchestrator") if man.get("orchestrator") in ("ai", "human") else None
    fleet = man.get("fleet") if isinstance(man.get("fleet"), bool) else None
    if start is not None:
        yield _line("run_start", start, run=run, repo_root=root, plan=Path(plan).name if isinstance(plan, str) and plan else None,
                    tasks=tasks, branch=_str(man.get("branch")), mode=mode, orchestrator=orch, fleet=fleet)
    end = ended or (_when(log[-1]["time"]) if log else None) or start
    raw_head = rep.get("headline")
    head: dict[str, Any] = raw_head if isinstance(raw_head, dict) else {}
    raw_qual = rep.get("quality")
    qual: dict[str, Any] = raw_qual if isinstance(raw_qual, dict) else {}
    raw_tests = qual.get("tests")
    tests = raw_tests if isinstance(raw_tests, dict) else {}

    def pick(group: str, key: str) -> int | float | None:
        g = head.get(group)
        return _num(g.get(key)) if isinstance(g, dict) else None
    raw_cp = rep.get("critical_path")
    cp: dict[str, Any] = raw_cp if isinstance(raw_cp, dict) else {}
    wall = pick("wall_min", "actual")
    if end is not None:
        yield _line("run_end", end, run=run, repo_root=root, outcome="done", wall_s=round(wall * 60, 3) if wall is not None else None,
                    cost_usd=pick("cost_usd_agents", "actual"), tasks=tasks, first_time_pass=_num(qual.get("first_time_pass")),
                    fix_rounds=_num(qual.get("rework_dispatches")), agents=pick("agents", "actual"),
                    tests_passed=_num(tests.get("passed")), tests_failed=_num(tests.get("failed")),
                    projected_min=pick("wall_min", "projected"), critical_path_min=_num(cp.get("projected_min")), mode=mode, orchestrator=orch, fleet=fleet)
    for row in _rows(d / "metrics.jsonl"):
        when = _when(row.get("t"))
        if row.get("ev") != "launch" or when is None:
            continue
        found = TASK_RE.match(row["desc"]) if isinstance(row.get("desc"), str) else None  # only the id leaves the text
        yield _line("dispatch", when, run=run, repo_root=root, task=found[1] if found else None, agent_type=_str(row.get("type")),
                    model=_str(row.get("model")))
    for p in sorted(d.glob("test-summary-*.json")):
        s = jsonfile.read_object(p, errors="replace")
        if not s:
            continue
        try:
            when = _when(s.get("started")) or datetime.fromtimestamp(p.stat().st_mtime, timezone.utc)
        except OSError:
            continue
        yield _line("tests", when, run=run, repo_root=root, mode=_str(s.get("mode")), passed=_num(s.get("passed")), failed=_num(s.get("failed")),
                    skipped=_num(s.get("skipped")), seconds=_num(s.get("seconds")), task=_str(s.get("task")))


def rebuild(since: date, roots: Iterable[str | Path], home: str | Path) -> list[dict[str, Any]]:  # every line of the ledgers from `since` on, sorted by t
    floor = _stamp(datetime(since.year, since.month, since.day, tzinfo=timezone.utc))
    lines = list(_history(home)) + list(_feedback(home))
    for root in roots:
        lines += list(_batches(root))
        runs = Path(root) / ".superlite" / "runs"
        try:
            dirs = sorted(p for p in runs.iterdir() if p.is_dir())
        except OSError:
            dirs = []
        for d in dirs:
            lines += list(_archive(d))
    lines = [x for x in lines if x["t"] >= floor]
    lines.sort(key=lambda x: x["t"])  # stable
    return lines


def _default_root() -> Path:  # the current git top level's main checkout, else the working folder
    try:
        r = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], capture_output=True, text=True)
    except OSError:
        return Path.cwd()
    common = Path(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else None
    return common.parent if common is not None and common.name == ".git" else Path.cwd()


def main(a: argparse.Namespace) -> int:
    try:
        since = datetime.strptime(str(a.since), "%Y-%m-%d").date()
    except ValueError:
        print(f"telemetry export: bad date {a.since!r}, want YYYY-MM-DD", file=sys.stderr)
        return 2
    roots = [Path(r) for r in (a.root or [])] or [_default_root()]
    lines = rebuild(since, roots, telemetry._home())
    text = "".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")) + "\n" for x in lines)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")  # replaces the file whole
    else:
        sys.stdout.write(text)
    return 0


def cli(argv: Sequence[str] | None = None) -> int:  # `telemetry_export.py --since T [--root R]... [--out F]`; `telemetry export` reaches main directly
    ap = argparse.ArgumentParser(prog="telemetry_export", epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")
    ap.add_argument("--plan", help="accepted and ignored (#336)")  # accepted and ignored (#1346)
    ap.add_argument("--since", required=True)
    ap.add_argument("--root", action="append", default=[])
    ap.add_argument("--out")
    return main(ap.parse_args(argv))


if __name__ == "__main__":
    sys.exit(cli())
