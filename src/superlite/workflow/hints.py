"""Review and hold hints a fleet wait prints: risky seams, red-test gaps, tasks sharing files (W2.0, from fleet_io, which re-exports every name)."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from superlite.core import run_config
from superlite.core.stores import fleet as fleet_store
from superlite.plan import next_tasks as nt
from superlite.core import plan as core_plan
from superlite.workflow.ledger import also_touches
from superlite.testing import testcmd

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


def selective_reviews(sd: str | Path) -> bool:  # the run's config (snapshot, else the layered default) sets package_reviews selective
    return run_config.package_reviews(run_config.active(sd)) == "selective"


def open_incidents(sd: str | Path) -> list[dict[str, Any]]:  # the run's open incidents as the packet counts them: resolved locations and stale test failures left out
    from superlite.orchestrator import ledger as incident_ledger  # lazy: only a hint round reads the log
    root = Path(sd).resolve().parent
    entries = incident_ledger.read_incidents(Path(sd) / "incidents.jsonl", root)
    if not entries:
        return []
    try:
        runs = [incident_ledger.norm_summary(r, root) for r in incident_ledger.run_summaries(Path(sd) / "test-summary.json")]
    except (OSError, TypeError, ValueError, AttributeError):  # an unreadable summary means no runs
        runs = []
    return incident_ledger.open_entries(entries, runs)


def _incident_reason(task: core_plan.Task, incidents: Iterable[dict[str, Any]]) -> str | None:  # `open incident F:L` for an open incident on one of TASK's files or naming TASK, else None
    files = {_norm_path(f) for f in _paths(task)}
    named = re.compile(rf"(?<![\w-]){re.escape(task.id)}(?!\w)")
    hits = [e for e in incidents if _norm_path(e.get("file", "")) in files or named.search(str(e.get("context") or ""))]
    if not hits:
        return None
    return f"open incident {hits[0].get('file')}:{hits[0].get('line')}" + (f" and {len(hits) - 1} more" if len(hits) > 1 else "")


def review_reasons(plan: str | Path, tid: str, incidents: Iterable[dict[str, Any]] = (), selective: bool = False) -> list[str]:  # why TID is worth a package review; KeyError for a task the plan lacks. SELECTIVE (run config package_reviews selective): an open incident of INCIDENTS (open_incidents(sd)) is a reason, no one-task fallback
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
    inc = _incident_reason(task, incidents) if selective else None  # all: the package review covers it, as before
    if inc:
        why.append(inc)
    if not why and len(pl.tasks) == 1 and not selective:  # fallback reason: a one-task plan has no package review of its own (#595); selective reviews no package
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


_FIXED = re.compile(r"^[ \t]*(?:[-*][ \t]+)?\**FIXED\**[ \t]+-[ \t]+(.+?)[ \t]*$", re.M)  # a fixer's FIXED line


def _norm_path(f: object) -> str:  # a posix path without a leading `./`
    s = str(f).replace("\\", "/")
    while s.startswith("./"):
        s = s[2:]
    return s


_SUMMARY4 = re.compile(r"\d+ \d+ \d+ \d+(\.\d+)?")  # run_tests' summary line `P F S SECONDS`
_FAIL_COUNT = re.compile(r"\b(\d+)\s+(?:failed|failing)\b|\bFAILED\s+\S+::\S+", re.I)  # a positive failed-test count or an explicit failed test result


def _inline_proven(red: str) -> bool:  # a fixer's red line of an inline run: a four-number summary with F > 0, else a proven red with no zero-failure form (#1793)
    red = red.replace("`", "").replace("**", "").strip()  # unwrap Markdown code spans and bold
    if _SUMMARY4.fullmatch(red):
        return int(red.split()[1]) > 0
    return not red.lower().startswith("none") and any(m.group(1) is None or int(m.group(1)) > 0 for m in _FAIL_COUNT.finditer(red))


def _inline_resolve(s: str, files: list[str]) -> str | None:  # the one changed test file of FILES an incident path S names, else None
    if s in files:
        return s
    if s.startswith("/"):  # an absolute incident path: the longest changed path it ends with
        hits = [f for f in files if s.endswith("/" + f)]
        return max(hits, key=len) if hits else None
    hits = [f for f in files if f.endswith("/" + s)]  # a relative suffix names one changed file only
    return hits[0] if len(hits) == 1 else None


def inline_red_gaps(sd: str | Path, since: float, tests: Iterable[str], log: str | Path | None = None) -> list[str]:  # the missing red runs of an inline run: fixer FIXED lines (reports newer than SINCE) without a proven `- red:`, and changed TESTS with no open run_tests test-failure incident since SINCE and no fixer report with a proven red naming them (#1793)
    gaps: list[str] = []
    files = [_norm_path(t) for t in tests if _test_file(str(t))]
    covered: set[str] = set()  # changed test files a fixer report with a proven red names
    for p in sorted((Path(sd) / "fleet" / "reports").glob("*.json")):
        try:
            rep = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(rep, dict) or rep.get("role") != "fixer" or p.stat().st_mtime < since:
                continue
            mp = Path(str(rep.get("report") or ""))
            text = (mp if str(rep.get("report") or "") and mp.is_file() else p.with_suffix(".md")).read_text(encoding="utf-8")
        except (OSError, ValueError):
            continue
        label = str(rep.get("label") or p.stem)
        proven = False  # a FIXED line with a proven red
        for m in _FIXED.finditer(text):
            rest = m.group(1)
            head, sep, red = rest.partition(" - red:")
            if " - no test:" in rest:
                continue
            if not sep:
                gaps.append(f"fixer {label}: `FIXED - {rest[:80]}` has no `- red:` line")
            elif not _inline_proven(red.strip()):
                gaps.append(f"fixer {label}: `FIXED - {head.strip()[:80]}` red `{red.strip()[:80]}` names no failing test")
            else:
                proven = True
        if proven:
            for f in files:
                name = f.rsplit("/", 1)[-1]
                if f in text or (name in text and sum(g.rsplit("/", 1)[-1] == name for g in files) == 1):
                    covered.add(f)
    all_files = files  # the complete changed-test set incident paths resolve against
    files = [f for f in files if f not in covered]
    if files:
        seen: set[str] = set()  # test files with an open failing run_tests run since SINCE
        try:
            lines = Path(log or Path(sd) / "incidents.jsonl").read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
        for ln in lines:
            try:
                e = json.loads(ln)
                ok = e["kind"] == "test-failure" and e.get("resolution") == "open" and e.get("agent") == "run_tests" and float(e["epoch"]) >= since
                f = _norm_path(e["file"])
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            if ok:
                seen.add(f)
        hit = {_inline_resolve(s, all_files) for s in seen}
        missing = [t for t in files if t not in hit]
        if missing:
            names = ", ".join(missing[:5]) + (f" and {len(missing) - 5} more" if len(missing) > 5 else "")
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(since))
            gaps.append(f"no failing run_tests run logged since {when} for {names}: take your fix out, run the test red, put it back (a fixer's fix shows it in its `- red:` line)")
    return gaps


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
    selective = selective_reviews(sd)
    incidents = open_incidents(sd) if selective else []
    why = {}  # {task: reasons} for uncovered committed tasks, empty list when none
    for tid in commits:
        if tid not in pl.by_id or tid in covered:
            continue
        r = review_reasons(plan, tid, incidents, selective)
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


def hint_lines(sd: str | Path, plan: str | Path, sl_path: str | Path, only: set[str] | None = None, fleet: bool = True) -> list[str]:  # the `review:` lines for review_hints and held_hints; ONLY keeps those naming one of its tasks; FLEET False: the in-process form
    hints, held = review_hints(sd, plan), held_hints(sd, plan)
    def act(label: str) -> str:
        return f"run {sl_path} fleet spawn --for-review {label} --plan {plan}" if fleet else f"start one superlite:package-reviewer on {label}"
    out = [f"review: {label} ({'; '.join(reasons)}); {act(label)}" for label, reasons in hints if only is None or only & set(label.split())]
    for tid, waiting, files in held:
        if only is None or tid in only:
            out.append(f"review: {tid} held until {', '.join(waiting)} {'commits' if len(waiting) == 1 else 'commit'} (shared {', '.join(files)})")
    return out
