#!/usr/bin/env python3
"""Workers, test runs and a quality grade read from one lead worktree's `.superlite` (#680).

    workers(sd, prices)  -> {role: {"n", "tokens", "cost_usd", "unmeasured"}}   (the lead is not a worker)
        A worker with no stop transcript, a transcript that does not open, or a session_usage error counts in n and unmeasured, never at 0 cost (#1216).
    test_runs(sd)        -> {"full", "full_min", "fast", "fast_min"}
    quality(sd)          -> tasks, first_time_pass, package_findings, final_rounds, final_verdicts, fixer_rounds
    grade(quality, batch)-> quality plus ci_red, ship_reruns, ship_waits, questions, points, letter
    snapshot(sd, prices) -> {"workers", "tests", "quality"}; every reader returns its empty value for a missing folder.
Finished runs come from run_archive.run_dirs(sd): the main checkout's archive entries of this worktree plus legacy sd/runs.
"""
from __future__ import annotations
import json
import re
from pathlib import Path
from typing import Any

import metrics
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package
from superlite.core.stores import archive as archive_store

TOKENS = ("input", "cache_read", "cache_write", "output", "thinking")
SUFFIXES = ("-sonnet-high", "-sonnet", "-opus", "-haiku")
FIXER_LABEL = re.compile(r"^F-(.+)-\d+$")
FR_LABEL = re.compile(r"^FR(\d+)$")
DONE = ("DONE", "DONE_WITH_CONCERNS")


def _json(p: str | Path) -> dict[str, Any] | None:  # a dict from a JSON file, else None
    try:
        d = json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def _role(typ: object) -> str:  # the role named by an agent type
    t = str(typ or "")
    for pre in ("fleet:", "superlite:"):
        t = t.removeprefix(pre)
    for suf in SUFFIXES:
        if t.endswith(suf):
            t = t[: -len(suf)]
            break
    return t or "other"


def _readable(path: str | Path) -> bool:
    try:
        open(path, "rb").close()  # a folder raises IsADirectoryError
    except OSError:
        return False
    return True


def workers(sd: str | Path, prices: dict[str, Any] | None = None) -> dict[str, Any]:
    sd = Path(sd)
    roles: dict[Any, Any] = {}  # agent id -> role
    trs: dict[Any, Any] = {}  # agent id -> (t, transcript)
    d = _json(sd / "fleet.json")
    ws = d.get("workers") if d else None
    for wid, w in (ws.items() if isinstance(ws, dict) else []):
        if isinstance(w, dict) and w.get("role"):
            roles[str(wid)] = str(w["role"])
        else:
            roles.setdefault(str(wid), "")
    lines: list[Any] = []
    seen: set[Any] = set()  # identical records in the live file and the archives count once
    for f in [sd / "metrics.jsonl", *(r / "metrics.jsonl" for r in archive_store.run_dirs(sd))]:
        try:
            fl = f.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for ln in fl:
            if ln not in seen:
                seen.add(ln)
                lines.append(ln)
    for ln in lines:
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        aid = e.get("agent_id") if isinstance(e, dict) else None
        if not aid or e.get("ev") not in ("launch", "stop"):
            continue
        aid = str(aid)
        if not roles.get(aid):
            roles[aid] = _role(e.get("type")) if e.get("type") else roles.get(aid, "")
        if e.get("ev") == "stop" and e.get("transcript") and isinstance(e.get("t"), (int, float)):
            if aid not in trs or e["t"] >= trs[aid][0]:
                trs[aid] = (e["t"], str(e["transcript"]))
    out: dict[Any, Any] = {}
    for aid in sorted(roles):
        role = roles[aid] or "other"
        if role == "lead":
            continue
        slot = out.setdefault(role, {"n": 0, "tokens": dict.fromkeys(TOKENS, 0), "cost_usd": 0.0, "unmeasured": 0})
        slot["n"] += 1
        if aid not in trs or not _readable(trs[aid][1]):  # no stop transcript or one that does not open: not priced
            slot["unmeasured"] += 1
            continue
        try:
            u = metrics.session_usage(trs[aid][1], prices=prices, sidechain=True)
        except Exception:  # a transcript that cannot be priced counts the worker as unmeasured
            slot["unmeasured"] += 1
            continue
        for k in TOKENS:
            slot["tokens"][k] += int((u.get("tokens") or {}).get(k) or 0)
        slot["cost_usd"] += float(u.get("cost_usd") or 0.0)
    for slot in out.values():
        slot["cost_usd"] = round(slot["cost_usd"], 6)
    return out


def test_runs(sd: str | Path) -> dict[str, Any]:
    out = {"full": 0, "full_min": 0.0, "fast": 0, "fast_min": 0.0}
    files: dict[Any, Any] = {}  # file name -> path, deduped by name
    for p in [*Path(sd).glob("test-summary-*.json"), *(p for r in archive_store.run_dirs(Path(sd)) for p in r.glob("test-summary-*.json"))]:  # `test-summary.json` is the newest run's copy
        files.setdefault(p.name, p)
    for _, p in sorted(files.items()):
        d = _json(p)
        if not d or d.get("mode") not in ("full", "fast"):
            continue
        m = d["mode"]
        out[m] += 1
        s = d.get("seconds")
        out[m + "_min"] += (s if isinstance(s, (int, float)) and not isinstance(s, bool) else 0) / 60
    out["full_min"], out["fast_min"] = round(out["full_min"], 2), round(out["fast_min"], 2)
    return out


def _count(v: object) -> int:  # findings as an int or a list
    if isinstance(v, list):
        return len(v)
    return v if isinstance(v, int) and not isinstance(v, bool) else 0


def quality(sd: str | Path) -> dict[str, Any]:
    tasks: dict[Any, Any] = {}  # task id -> DONE report
    fixed: set[Any] = set()  # tasks with a fixer label
    pkg = fixer = 0
    finals: dict[Any, Any] = {}  # round -> verdict
    for p in sorted((Path(sd) / "fleet" / "reports").glob("*.json")):
        r = _json(p)
        if not r:
            continue
        label, role = str(r.get("label") or ""), str(r.get("role") or "")
        fm = FIXER_LABEL.match(label)
        if fm:
            fixed.add(fm.group(1))
            fixer += 1
        elif role == "implementer":
            for t in (x.strip() for x in label.split(",")):
                if t:
                    tasks[t] = r.get("status") in DONE
        if role == "package-reviewer" or label.startswith("review-"):
            pkg += _count(r.get("findings"))
        m = FR_LABEL.match(label)
        if m:
            finals[int(m.group(1))] = str(r.get("status") or "UNKNOWN")
    return {"tasks": len(tasks), "first_time_pass": sum(1 for t, ok in tasks.items() if ok and t not in fixed),
            "package_findings": pkg, "final_rounds": len(finals),
            "final_verdicts": [finals[k] for k in sorted(finals)], "fixer_rounds": fixer}


def _int(v: object) -> int:
    return v if isinstance(v, int) and not isinstance(v, bool) else 0


def grade(quality: dict[str, Any], batch: dict[str, Any]) -> dict[str, Any]:
    q, b = quality or {}, batch or {}
    out = {"tasks": _int(q.get("tasks")), "first_time_pass": _int(q.get("first_time_pass")),
           "package_findings": _int(q.get("package_findings")), "final_rounds": _int(q.get("final_rounds")),
           "final_verdicts": list(q.get("final_verdicts") or []), "fixer_rounds": _int(q.get("fixer_rounds")),
           "ci_red": _int(b.get("ship_reds")), "ship_reruns": _int(b.get("ship_runs")),
           "ship_waits": _int(b.get("ship_waits")), "questions": _int(b.get("questions"))}
    pts = (max(out["tasks"] - out["first_time_pass"], 0) + out["package_findings"] + max(out["final_rounds"] - 1, 0)
           + out["fixer_rounds"] + 2 * out["ci_red"] + out["ship_reruns"] + out["questions"])
    out["points"] = pts
    out["letter"] = "A" if pts == 0 else "B" if pts <= 3 else "C" if pts <= 7 else "D"
    return out


def snapshot(sd: str | Path, prices: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"workers": workers(sd, prices), "tests": test_runs(sd), "quality": quality(sd)}
