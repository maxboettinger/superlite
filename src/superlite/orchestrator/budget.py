#!/usr/bin/env python3
"""One line of run-time control: elapsed, cost so far, projected finish and cost against target and cap.

    budget.py --plan P [--dir .superlite] [--changed] [--json]
    budget.py extend --plan P --ruling TEXT [--dir D]       the AI orchestrator's one +25% extension
    budget.py raise --to USD --ruling TEXT --plan P [--dir D]   the user's raise

Reads `.superlite/metrics.jsonl` (via metrics.py), the ledger's commits and the plan header
(`**Target-min:** 11`, optional `**Budget-usd:** 3.00`). Projection: elapsed + the longest remaining path
through unfinished tasks (predicted minutes from `schedule`, history-backed when stats exist, minus time
already spent on in-flight tasks); cost: spent + mean cost of finished tasks (else the history band mean)
per unfinished task. At 70% of the cap it warns; over the cap the run is paused (`gate` is the line dispatch and
fleet spawn refuse with); the cap is the newest `- Budget cap:` ledger line, else the header. When the projected time
overruns the target it names the late critical-path task. `--changed` prints only when the line differs
from the last printed one (`.superlite/budget.state`), for dispatch and lint. Exit 0; extend/raise refusals exit 2. Stdlib only.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import io
import sys
import time
from pathlib import Path
from collections.abc import Mapping, Sequence
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from superlite.core import plan as core_plan


WARN_AT = 0.70
COORDINATOR_TARGET_USD = 1.00  # the coordinator's own cost per committed task; the report shows it, the hint warns above it (#112)
HINT_MIN_TASKS = 3  # fewer committed tasks say nothing yet about a per-task cost
SUMMARIES_OFF = ("0", "false")  # the values Claude Code reads as `false` for CLAUDE_CODE_FORK_SUBAGENT
SUMMARIES_NOTE = ("SUMMARIES ON: Claude Code asks every background agent's model for a 3-5 word status line every 30 s, "
                  "sending the agent's transcript, or a few hundred characters of notes when the server serves the short mode; "
                  "superlite never reads it and the requests appear in no transcript, so the budget cannot count them; "
                  "set env CLAUDE_CODE_FORK_SUBAGENT=0 in settings, see /superlite:setup")


def summaries_note(env: Mapping[str, str] | None = None) -> str | None:
    """The interactive Claude Code CLI (CLAUDE_CODE_ENTRYPOINT=cli) summarizes every background agent every 30 s with a
    `query_source=agent_summary` request that sends the agent's transcript, or notes in the server-served short mode (anthropics/claude-code#86879). Those
    requests are not written to any transcript, so metrics.py cannot count them. CLAUDE_CODE_FORK_SUBAGENT=0 closes the
    gate (superlite uses no fork agents); headless runs (`-p`, entrypoint sdk-cli) never arm the timer."""
    env = os.environ if env is None else env
    if env.get("CLAUDE_CODE_ENTRYPOINT") != "cli":
        return None
    if env.get("CLAUDE_CODE_FORK_SUBAGENT", "").strip().lower() in SUMMARIES_OFF:
        return None
    return SUMMARIES_NOTE


def header_budget(plan: core_plan.Plan) -> float | None:
    m = re.search(r"^\*\*Budget-usd:\*\*\s*\$?\s*(\d+(?:\.\d+)?)", plan.text, re.M)
    return float(m.group(1)) if m else None


CAP_LINE = re.compile(r"^- Budget cap: (\d+(?:\.\d+)?) \((extend|raise)\) - ", re.M)
EXTEND_FACTOR = 1.25  # the AI orchestrator's one extension (+25%)


def need_usd(spent: float, projected: float | None) -> float:
    """The least cap that lets the run finish: the larger of spend and projected cost, up to a cent."""
    return math.ceil(round(max(spent, projected or 0.0) * 100, 6)) / 100


def ledger_caps(sl_dir: str | Path) -> list[tuple[float, str]]:
    """The (usd, kind) of every `- Budget cap:` line of the run ledger, oldest first."""
    f = Path(sl_dir) / "progress.md"
    if not f.is_file():
        return []
    return [(float(m.group(1)), m.group(2)) for m in CAP_LINE.finditer(f.read_text(encoding="utf-8", errors="replace"))]


def effective_cap(plan: core_plan.Plan | str | Path, sl_dir: str | Path) -> float | None:
    """The newest ledger cap line, else the plan header cap, else None."""
    loaded: Any = plan  # a Plan, or what Plan.load returns for a path
    if not hasattr(plan, "text"):  # a path
        from superlite.core import plan as core_plan
        loaded = core_plan.Plan.load(str(plan))
    caps = ledger_caps(sl_dir)
    return caps[-1][0] if caps else header_budget(loaded)


def committed(sl: Path) -> set[str]:
    f = sl / "progress.md"
    if not f.is_file():
        return set()
    return set(re.findall(r"^- commit ([A-Z]{1,3}\d+[A-Za-z]?)\b", f.read_text(encoding="utf-8", errors="replace"), re.M))


def compute(plan_path: str | Path, sl_dir: str | Path = ".superlite", now: float | None = None) -> dict[str, Any]:
    from superlite.orchestrator import history
    from superlite.metrics import usage as metrics
    from superlite.core.plan import Plan
    sl = Path(sl_dir)
    plan = Plan.load(str(plan_path))
    rows = metrics.task_records(sl, plan_path)
    agents = metrics.agent_records(sl)
    starts = [a["first_abs"] if a.get("first_abs") else a["start_ms"] / 1000.0 for a in agents if a.get("first_abs") or a["start_ms"]]
    now = now if now is not None else time.time()
    elapsed = max(0.0, now - min(starts)) if starts else 0.0
    co = metrics.coordinator_record(sl, agents=agents)  # the main session's own spend, the run alone (#112)
    agents_usd = metrics.agents_cost(sl)  # every agent segment, mapped to a task or not
    co_usd = co["cost_usd"] if co else 0.0
    spent = agents_usd + co_usd  # coordinator + agents
    from superlite.orchestrator import schedule as osched
    rep = osched.schedule_report(plan, osched.schedule_defaults(plan_path))
    graph, pred = rep["graph"], dict(rep["times"])
    stats = history.project_stats(sl)
    done = committed(sl) | {r["task"] for r in rows if r["status"] in ("DONE", "DONE_WITH_CONCERNS") and r["complete"]}
    inflight = {r["task"]: r for r in rows if r["task"] not in done and r["start_s"] is not None}
    flags = history.predicted_flags(plan)
    for t, f in flags.items():  # history-backed minutes where a band has enough samples
        task = plan.by_id.get(t)
        if not task:
            continue
        ft = task.explicit_features
        b = (stats.get("bands") or {}).get(history.band_of(ft.get("kind", "design"), ft.get("loc"), ft.get("tests")))
        if b and b.get("n", 0) >= 5 and b.get("mean_s"):
            pred[t] = b["mean_s"] / 60.0
    first0 = min((r["start_s"] for r in rows if r["start_s"] is not None), default=0.0)
    rem: dict[str, float] = {}  # remaining minutes of each unfinished task
    for t in graph:
        if t in done:
            continue
        spent_min = ((elapsed - (inflight[t]["start_s"] - first0)) / 60.0) if t in inflight else 0.0
        rem[t] = max(0.1, pred.get(t, 0.0) - max(0.0, spent_min))
    best: dict[str, tuple[float, list[str]]] = {}  # longest remaining path ending at t: (minutes, path)

    def path(t: str) -> tuple[float, list[str]]:
        if t not in best:
            ds = [path(d) for d in graph.get(t, []) if d in rem]
            top = max(ds, default=(0.0, []))
            best[t] = (top[0] + rem[t], top[1] + [t])
        return best[t]

    crit = max((path(t) for t in rem), default=(0.0, []))
    projected = elapsed / 60.0 + crit[0]
    finished_cost = [r["cost_usd"] for r in rows if r["task"] in done and r["cost_usd"]]
    per_task = (sum(finished_cost) / len(finished_cost)) if finished_cost else (
        (stats.get("tiers") or {}).get("sonnet", {}).get("mean_cost"))
    left = [t for t in rem if t not in inflight]
    proj_cost = spent + (per_task or 0.0) * len(left) if per_task is not None or not left else None
    target, hcap = plan.header_target(), header_budget(plan)
    cap = effective_cap(plan, sl)
    need = need_usd(spent, proj_cost)
    out = {"coordinator_usd": round(co_usd, 3), "agents_usd": round(agents_usd, 3), "coordinator": co,
           "elapsed_min": round(elapsed / 60.0, 1), "cost_usd": round(spent, 3), "projected_min": round(projected, 1),
           "projected_usd": None if proj_cost is None else round(proj_cost, 3), "target_min": target, "cap_usd": cap,
           "header_cap_usd": hcap, "extended": any(k == "extend" for _, k in ledger_caps(sl)), "need_usd": need,
           "plan": str(plan_path), "dir": str(sl),
           "late_path": crit[1], "done": len(done), "remaining": len(rem), "stats": f"n={stats.get('rows', 0)}"}
    out["pct_cap"] = round(max(spent, proj_cost or 0.0) / cap, 3) if cap else None
    out["state"] = ("over" if cap and spent > cap else "warn" if cap and (proj_cost or spent) >= WARN_AT * cap else "ok")
    out["hint"] = None
    if co and co["turns"] >= 30 and co["context_median"] >= 60_000 and spent and co_usd / spent >= 0.4:
        out["hint"] = (f"HINT: the coordinator is {100 * co_usd / spent:.0f}% of the cost ({co['turns']} turns, median context "
                       f"{co['context_median'] // 1000}k): fewer, larger turns (batch dispatches, no polling) cut it")
    if co_usd and len(done) >= HINT_MIN_TASKS and co_usd / len(done) > COORDINATOR_TARGET_USD:
        per = (f"HINT: the coordinator costs ${co_usd / len(done):.2f} per committed task ({len(done)} tasks), above the "
               f"${COORDINATOR_TARGET_USD:.2f} target: batch dispatches, do not poll, keep reads out of the main context")
        out["hint"] = f"{out['hint']} {per}" if out["hint"] else per
    out["late"] = bool(target and projected > target + 1e-9)
    out["summaries"] = summaries_note()
    return out


def pause_text(b: dict[str, Any], plan_path: str | Path | None = None, sl_dir: str | Path | None = None) -> str:
    """The gate line after `budget: paused: `."""
    from superlite.orchestrator import orchestrator
    plan_path = plan_path or b.get("plan") or "<plan>"
    st = orchestrator.read_state(sl_dir or b.get("dir") or ".superlite")
    ai = bool(st and st.get("mode") == "ai")
    head = f"spent ${b['cost_usd']:.2f} of ${b['cap_usd']:.2f} cap; least cap to finish ${b['need_usd']:.2f}; "
    if ai and not b.get("extended"):
        return head + f'once: sl budget extend --plan {plan_path} --ruling "<why>" (+25%)'
    return head + f'stop the run; the user raises it: sl budget raise --to {b["need_usd"]:.2f} --ruling "<their words>" --plan {plan_path}'


def gate(plan_path: str | Path, sl_dir: str | Path = ".superlite") -> str | None:
    """None while the run may spend; else the one `budget: paused: ...` line. Never raises."""
    try:  # fail open
        b = compute(plan_path, sl_dir)
        if b.get("state") != "over" or not b.get("cap_usd"):
            return None
        return "budget: paused: " + pause_text(b, plan_path, sl_dir)
    except Exception:  # noqa: BLE001
        return None


def line(b: dict[str, Any]) -> str:
    cap_txt = " of $%g cap" % b["cap_usd"] if b["cap_usd"] else ""
    s: str = (f"budget: coordinator ${b['coordinator_usd']:.2f} | agents ${b['agents_usd']:.2f} | total ${b['cost_usd']:.2f}{cap_txt}, "
         f"elapsed {b['elapsed_min']} min, projected finish {b['projected_min']} min")
    if b["target_min"] is not None:
        s += f" (target {b['target_min']:g}, {b['projected_min'] - b['target_min']:+.1f})"
    if b["projected_usd"] is not None:
        s += f", projected cost ${b['projected_usd']:.2f}"
    if b["cap_usd"]:
        s += f" ({100 * (b['pct_cap'] or 0):.0f}% of cap)"
    s += f" [stats {b['stats']}]"
    if b.get("hint"):
        s += " " + b["hint"]
    if b["state"] == "warn":
        proj = b["projected_usd"] if b["projected_usd"] is not None else b["cost_usd"]
        s += f" WARN: 70% of the cap reached; projected ${proj:.2f} against the ${b['cap_usd']:.2f} cap"
    if b["state"] == "over":
        try:
            s += " OVER CAP: paused: " + pause_text(b)
        except Exception:  # noqa: BLE001
            s += " OVER CAP: paused"
    if b["late"] and b["late_path"]:
        s += f" LATE: critical path {' -> '.join(b['late_path'])}"
    if b.get("summaries"):
        s += " " + b["summaries"]
    return str(s)


def maybe_print(plan_path: str | Path, sl_dir: str | Path = ".superlite") -> None:
    """For dispatch and lint: print the line only when it changed since the last time."""
    if not (Path(sl_dir) / "metrics.jsonl").is_file():  # nothing measured yet: nothing to say
        return
    try:  # a missing metrics file or plan never breaks the caller
        text = line(compute(plan_path, sl_dir))
    except Exception:  # noqa: BLE001
        return
    st = Path(sl_dir) / "budget.state"
    key = re.sub(r"elapsed [\d.]+ min|projected finish [\d.]+ min|, [+-][\d.]+\)", "", text)  # clock drift alone is not a change
    try:
        if st.is_file() and st.read_text(encoding="utf-8") == key:
            return
        st.parent.mkdir(parents=True, exist_ok=True)
        st.write_text(key, encoding="utf-8")
    except OSError:
        pass
    print(text)


def append_cap(sl_dir: str | Path, usd: float, kind: str, ruling: str) -> None:
    f = Path(sl_dir) / "progress.md"
    f.parent.mkdir(parents=True, exist_ok=True)
    num = f"{usd:.2f}".rstrip("0").rstrip(".")
    from superlite.orchestrator import incident

    data = f"- Budget cap: {num} ({kind}) - {' '.join(ruling.split())}\n".encode("utf-8")
    with open(f, "ab+") as fh:  # incident.py's lock and fsync; incident.append itself writes JSON lines
        incident._lock(fh)
        try:
            fh.seek(0, os.SEEK_END)
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        finally:
            incident._unlock(fh)


def change_cap(a: argparse.Namespace) -> int:
    """`extend` and `raise`: refusals exit 2 with one stderr line."""
    from superlite.orchestrator import orchestrator
    from superlite.core import plan as core_plan

    def refuse(msg: str) -> int:
        print(f"budget: {a.cmd}: {msg}", file=sys.stderr)
        return 2

    cap = effective_cap(core_plan.Plan.load(a.plan), a.dir)
    if cap is None:
        return refuse("no cap (set **Budget-usd:** in the plan header)")
    if not (a.ruling or "").strip():
        return refuse("--ruling TEXT is required")
    if a.cmd == "extend":
        st = orchestrator.read_state(a.dir)
        if not (st and st.get("mode") == "ai"):
            return refuse("only the AI orchestrator may extend; the user raises the cap with `sl budget raise`")
        if any(k == "extend" for _, k in ledger_caps(a.dir)):
            return refuse("already extended once; the user raises it: sl budget raise --to USD --ruling TEXT")
        new = round(cap * EXTEND_FACTOR, 2)
        spent = compute(a.plan, a.dir)["cost_usd"]
        if new <= spent:
            return refuse(f"the extended cap ${new:.2f} is not above the ${spent:.2f} spent so far; the user raises it: sl budget raise --to USD --ruling TEXT")
        append_cap(a.dir, new, "extend", a.ruling)
        print(f"budget: cap ${cap:.2f} -> ${new:.2f} (extended once, +25%)")
        return 0
    if a.to is None:
        return refuse("--to USD is required")
    if not math.isfinite(a.to):
        return refuse(f"--to {a.to:g} is not a number of dollars")
    spent = compute(a.plan, a.dir)["cost_usd"]
    to = math.ceil(round(a.to * 100, 6)) / 100  # the cap the ledger records: --to rounded up to the cent
    if to <= spent:
        return refuse(f"--to {a.to:g} is not above the ${spent:.2f} spent so far")
    append_cap(a.dir, to, "raise", a.ruling)
    print(f"budget: cap ${cap:.2f} -> ${to:.2f} (raised)")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv.pop(0) if argv and argv[0] in ("extend", "raise") else None
    ap = argparse.ArgumentParser(description=__doc__.split(chr(10))[0])
    ap.add_argument("--plan", required=True)
    ap.add_argument("--dir", default=None)
    ap.add_argument("--changed", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--ruling", default="")
    ap.add_argument("--to", type=float, default=None)
    a = ap.parse_args(argv)
    a.cmd = cmd
    if a.dir is None:  # extend/raise write the run folder the gate reads, from any current folder
        from superlite.core import state
        a.dir = str(state.resolve(a.plan)) if cmd else ".superlite"
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    if cmd:
        return change_cap(a)
    if a.changed:
        maybe_print(a.plan, a.dir)
        return 0
    b = compute(a.plan, a.dir)
    print(json.dumps(b) if a.json else line(b))
    return 0


if __name__ == "__main__":
    sys.exit(main())
