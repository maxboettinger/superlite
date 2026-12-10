"""Review and hold hints a fleet wait prints: risky seams, red-test gaps, tasks sharing files (W2.0, from fleet_io, which re-exports every name)."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package
from superlite.core.stores import fleet as fleet_store
import next_tasks as nt
from superlite.core import plan as core_plan
from _workflow_ledger import also_touches
import testcmd

if TYPE_CHECKING:
    from collections.abc import Iterable


RISK = ("deep", "numeric", "state", "protocol")  # the Review Focus categories that make a task worth a review


LEDGER_COMMIT = re.compile(r"^\s*[-*+]?\s*commit\s+([A-Z]{1,3}\d+[A-Za-z]?)\s+[0-9a-f]{7,40}")  # as commit_task.COMMIT_LINE


def ledger_commits(ledger: str | Path) -> dict[str, list[str]]:  # {task: its `commit Tn <sha> ...` lines, oldest first}
    out = {}
    try:
        text = Path(ledger).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out
    for ln in text.splitlines():
        m = LEDGER_COMMIT.match(ln)
        if m:
            out.setdefault(m.group(1), []).append(ln.strip().lstrip("-*+ ").strip())
    return out


def review_reasons(plan: str | Path, tid: str) -> list[str]:  # why TID is worth a package review; KeyError for a task the plan lacks
    pl = core_plan.Plan.load(str(plan))
    task = pl.by_id[tid]  # KeyError
    why = []
    if (task.complexity or 0) >= 5:
        why.append(f"Complexity {task.complexity}")
    try:  # a plan without a taskgraph block has no seams; its exit must not end a dispatch round
        seams = nt.taskgraph_full(str(plan))["seams"]
    except SystemExit:
        seams = []
    for seam in seams:
        if tid in seam.split("\u2194"):
            why.append(f"seam {seam}")
    parts = {seg.lower() for o in task.owns for seg in re.split(r"[/.]", o)}
    hard = sorted({c for pkg, cases in core_plan.review_focus_cases(pl).items() if pkg in parts for c in cases} & set(RISK))
    if hard:
        why.append(f"Review Focus {', '.join(hard)}")
    if not why and len(pl.tasks) == 1:  # fallback reason: a one-task plan has no package review of its own (#595)
        why.append("only task")
    return why


FAIL_COUNT = re.compile(r"\b(\d+)\s+(?:failed|failing)\b", re.I)  # a red-run line's failure count


FAIL_WORD = re.compile(r"fail", re.I)


def _red_names_failure(red: str) -> bool:  # a red-run line counts a failure (N failed with some N >= 1), else holds a fail word; errors alone are not red
    counts = FAIL_COUNT.findall(red)
    if counts:
        return any(int(n) >= 1 for n in counts)
    return bool(FAIL_WORD.search(red))


def _test_file(o: str) -> bool:  # a file a test runner runs: prose and fixture data under Tests/ need no red run (#1296)
    return testcmd.is_test_path(o) and not testcmd.is_non_test(o) and not any(d in testcmd.DATA_DIRS for d in o.replace("\\", "/").lower().split("/")[:-1])


def _own_red(rep: dict[str, Any], tid: str) -> str:  # TID's red run line of one report: its reds[tid], else red
    reds = rep.get("reds")  # a batch report's red run per task id; older reports have none
    return str(reds[tid] if isinstance(reds, dict) and isinstance(reds.get(tid), str) else rep.get("red") or "").strip()


def _proven(red: str) -> bool:  # a red-run line that names a failure and is no `none ...`
    return bool(red) and not red.lower().startswith("none") and _red_names_failure(red)


def red_gap(sd: str | Path, tid: str, owns: Iterable[str]) -> str | None:  # why TID's implementer reports prove no red run (any report with a proven red, or a reds_before one, counts), else None; the newest's gap (no report: None)
    best = None  # (mtime, file name, report)
    for p in (Path(sd) / "fleet" / "reports").glob("*.json"):
        try:
            rep = json.loads(p.read_text(encoding="utf-8"))
            when = p.stat().st_mtime
        except (OSError, ValueError):
            continue
        if not isinstance(rep, dict) or rep.get("role") != "implementer":
            continue
        before = rep.get("reds_before")  # reds an overwritten report proved (#1379), read before the label filter: a follow-up's label may omit TID
        if isinstance(before, dict) and isinstance(before.get(tid), str) and _proven(before[tid].strip()):
            return None
        if tid not in [x.strip() for x in str(rep.get("label") or "").split(",")]:
            continue
        if _proven(_own_red(rep, tid)):
            return None
        if best is None or (when, p.name) >= best[:2]:
            best = (when, p.name, rep)
    if best is None:
        return None
    red = _own_red(best[2], tid)
    if not red:
        return "its report names no red run"
    if red.lower().startswith("none"):
        tests = [o for o in owns if _test_file(str(o))]
        return f"its report says `{red}`, but it owns test files ({', '.join(tests[:3])})" if tests else None
    return f"its red run `{red[:120]}` names no failing test"


def _paths(task: core_plan.Task) -> list[str]:  # the files a task edits, Owns and Also-touches
    return list(dict.fromkeys([*task.owns, *also_touches(task)]))


def share_group(pl: core_plan.Plan, tid: str) -> list[str]:  # task ids sharing a file with TID, transitively, in plan order, TID included
    paths = {t.id: set(_paths(t)) for t in pl.tasks}
    group = {tid}
    grew = True
    while grew:
        grew = False
        held = set().union(*(paths.get(g, set()) for g in group))
        for t in pl.tasks:
            if t.id not in group and paths[t.id] & held:
                group.add(t.id)
                grew = True
    return [t.id for t in pl.tasks if t.id in group] if tid in paths else [tid]


def _shared_files(pl: core_plan.Plan, group: Iterable[str]) -> list[str]:  # files two or more members of GROUP edit, first seen first
    seen = {}
    for t in pl.tasks:
        if t.id in group:
            for f in _paths(t):
                seen[f] = seen.get(f, 0) + 1
    return [f for f, c in seen.items() if c > 1]


def _hint_state(sd: str | Path, plan: str | Path) -> tuple[list[tuple[str, list[str]]], list[tuple[str, list[str], list[str]]]]:  # (hints, held) as review_hints and held_hints return them
    sd = Path(sd)
    pl = core_plan.Plan.load(str(plan))
    covered = {t for w in (fleet_store.load(sd).get("workers") or {}).values() for t in (w.get("review") or [])}
    commits = ledger_commits(sd / "progress.md")
    held_ids = nt.held_tasks(sd / "progress.md")
    why = {}  # {task: reasons} for uncovered committed tasks, empty list when none
    for tid in commits:
        if tid not in pl.by_id or tid in covered:
            continue
        r = review_reasons(plan, tid)
        if red_gap(sd, tid, pl.by_id[tid].owns):
            r.append("no red run")
        why[tid] = r
    hints, held, done = [], [], set()
    for tid in sorted(why, key=core_plan.nkey):
        if tid in done:
            continue
        group = share_group(pl, tid)
        waiting = [g for g in group if g not in commits and g not in held_ids]  # a held sharer will not commit now (#1373)
        members = [g for g in group if g in why]
        if len(group) == 1:  # shares no file: today's hint
            if why[tid]:
                hints.append((tid, why[tid]))
            continue
        done.update(members)
        if not any(why[m] for m in members):
            continue
        files = _shared_files(pl, group)
        if waiting:
            held += [(m, waiting, files) for m in members if why[m]]
        else:
            hints.append((" ".join(members), [f"{m}: {'; '.join(why[m])}" for m in members if why[m]] + ["shared " + ", ".join(files)]))
    return sorted(hints, key=lambda x: core_plan.nkey(x[0].split()[0])), sorted(held, key=lambda x: core_plan.nkey(x[0]))


def review_hints(sd: str | Path, plan: str | Path) -> list[tuple[str, list[str]]]:  # [(label, reasons)] for committed tasks that match a review reason, no worker has reviewed and no sharer waits; a share group gives one hint
    return _hint_state(sd, plan)[0]


def held_hints(sd: str | Path, plan: str | Path) -> list[tuple[str, list[str], list[str]]]:  # [(task, waiting ids, shared files)] for hint-worthy committed tasks held back by an uncommitted sharer
    return _hint_state(sd, plan)[1]


def hint_lines(sd: str | Path, plan: str | Path, sl_path: str | Path, only: set[str] | None = None) -> list[str]:  # the `review:` lines for review_hints and held_hints; ONLY keeps those naming one of its tasks
    hints, held = review_hints(sd, plan), held_hints(sd, plan)
    out = [f"review: {label} ({'; '.join(reasons)}); run {sl_path} fleet spawn --for-review {label} --plan {plan}" for label, reasons in hints if only is None or only & set(label.split())]
    for tid, waiting, files in held:
        if only is None or tid in only:
            out.append(f"review: {tid} held until {', '.join(waiting)} {'commits' if len(waiting) == 1 else 'commit'} (shared {', '.join(files)})")
    return out
