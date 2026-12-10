#!/usr/bin/env python3
"""Print one task's block from the CURRENT plan plus the Produces lines of every task it Consumes.

    task.py Tn [--plan P] [--pool .superlite/pool.json] [--constraints]      (as `sl task Tn --plan P`)

The lookup agents use to read their own task and their neighbours instead of asking the coordinator. It reads
the plan file on every call, so it is never stale. Output: the task block verbatim, then `## Consumed
interfaces`: for each producer of an item Tn consumes, its title, Produces lines and `e.g.` examples; then
`## Plan sections this task names`: the text of each `##`/`###` plan section whose heading phrase the task
block mentions (a one-word heading in an explicit form such as `Design section`, or, with an uppercase letter,
by its own case outside field labels and inline code; words inside a longer heading's name count for the longer
one only, #1481), when there is any; last
`## Global constraints`: the plan's constraint, Tech stack and Architecture lines (`wave0.constraint_lines`).
`render` appends that section by default (fleet briefs carry it this way, #635). The CLI prints it only with
`--constraints` and otherwise ends with `CONSTRAINTS_POINTER`: every agent already holds the constraints once
(slim and mini primes, fleet brief), and repeating them on each call cost about 4.5k characters a call.
`also_touches` reads a task's Also-touches files and `also_line` renders them as an `Also edit:` line in the task block.
Exit 2 for an unknown task or a missing plan. Language-neutral. Stdlib only.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Iterable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import next_tasks as nt  # noqa: E402
import plan_tools as pt  # noqa: E402
import state  # noqa: E402
import wave0  # noqa: E402


def producers_of(plan: pt.Plan, task: pt.Task) -> tuple[list[str], list[str]]:
    """(ids of the tasks that produce what `task` consumes in task order, consumed items nothing produces)."""
    produced: dict[str, list[str]] = {}  # signature key or item text -> [task id]
    for t in plan.tasks:
        for item in t.produces:
            sig = pt.parse_signature(item)
            produced.setdefault(pt.sig_key(sig) if sig else pt.strip_ticks(item), []).append(t.id)
    found: list[str] = []
    missing: list[str] = []
    for item in task.consumes:
        sig = pt.parse_signature(item)
        ref = re.search(pt.REF_TAIL, pt.strip_ticks(item))
        refs = re.findall(pt.TASK_ID, ref.group(1)) if ref else []
        cands = produced.get(pt.sig_key(sig) if sig else pt.strip_ticks(item), [])
        if refs:
            cands = [c for c in cands if c in refs] or [r for r in refs if r in plan.by_id]
        if not cands:
            missing.append(item)
        for c in cands:
            if c not in found and c != task.id:
                found.append(c)
    return sorted(found, key=pt.nkey), missing


SKELETON = {"coverage", "task graph", "predicted schedule", "review focus", "self-review", "self review"}
SEC_HEAD = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")


def _views(lines: Iterable[str]) -> tuple[str, str]:
    """(the unfenced task lines as one text without backticks and asterisks, the same text with field labels and code spans blanked); equal length, so their offsets agree."""
    chars: list[tuple[str, bool]] = []  # (character, outside labels and code spans), whitespace collapsed
    for ln in lines:
        ln = ln.strip()
        fm = pt.FIELD_RE.match(ln)
        start = fm.start(2) if fm else 0
        code = {k for m in re.finditer(r"`[^`]*`", ln[start:]) for k in range(start + m.start(), start + m.end())}
        for k, c in enumerate(ln + " "):
            if c in "`*" or (c.isspace() and (not chars or chars[-1][0] == " ")):
                continue
            chars.append((" ", True) if c.isspace() else (c, k >= start and k not in code))
    return "".join(c for c, _ in chars), "".join(c if bare else " " for c, bare in chars)


def _mentions(phrase: str, text: str, cased: str) -> set[tuple[int, int]]:
    """Spans in `text` that name the heading phrase (its own case): two or more words anywhere, one word only in explicit forms or, with an uppercase letter, by its own case in `cased`."""
    words = len(phrase.split())
    if not words:
        return set()
    tries: list[tuple[str, str]] = []  # (pattern with the name in a group, text)
    if words == 1:
        w = re.escape(phrase)
        tries.append((rf"(?i:({w})\s+sections?|sections?\s+({w})|§\s*({w})|##\s*({w}))", text))
        if phrase != phrase.lower():  # uppercase letter
            base = phrase[:-1] if phrase.endswith("s") else phrase
            tries.append((rf"({re.escape(base)}s?)", cased))
    else:
        base = phrase[:-1] if phrase.lower().endswith("s") else phrase
        tries.append((rf"(?i:({re.escape(base)}s?))", text))
    return {m.span(m.lastindex or 0) for pat, view in tries for m in re.finditer(rf"(?<![\w-])(?={pat}(?![\w-]))", view)}  # lookahead: overlapping forms each count


def _named(phrases: dict[int, str], lines: Iterable[str]) -> set[int]:  # m = mentions of a heading, S = all spans
    """Keys of the heading phrases (their own case) the task lines name; a mention inside a longer heading's mention counts for the longer one only, and of two headings with one span (`rule`, `rules`) the one with exactly that text wins (#1481)."""
    text, cased = _views(lines)
    spans = {k: _mentions(ph, text, cased) for k, ph in phrases.items()}
    exact = {k: {(s, e) for s, e in sp if text[s:e].lower() == phrases[k].lower()} for k, sp in spans.items()}
    every = set().union(*spans.values())
    taken = set().union(*exact.values())
    out: set[int] = set()
    for k, sp in spans.items():
        for s, e in sp:
            inside = any(a <= s and e <= b and (a, b) != (s, e) for a, b in every)
            if not inside and ((s, e) in exact[k] or (s, e) not in taken):
                out.add(k)
    return out


def referenced_sections(plan: pt.Plan, task: pt.Task) -> list[str]:
    """Text of each plan section (`##`/`###`, not a task heading) whose heading phrase the task block names outside every longer heading's name."""
    lines, task_lines = plan.lines, {t.line for t in plan.tasks}
    in_task = {i for t in plan.tasks for i in range(t.line, t.line + len(t.text.split("\n")))}
    n = len(task.text.split("\n"))
    mine = [ln for i, ln in enumerate(lines[task.line:task.line + n], task.line) if not plan.fenced[i]]
    heads: list[tuple[int, int, str]] = []  # (index, level) of unfenced headings
    for i, ln in enumerate(lines):
        m = None if plan.fenced[i] else SEC_HEAD.match(ln)
        if m:
            heads.append((i, len(m.group(1)), m.group(2)))
    named = _named({i: pt.heading_phrase(title, lower=False) for i, level, title in heads if level in (2, 3) and i not in in_task}, mine)  # every such heading claims its words, printed or not
    out: list[str] = []
    last_end = -1
    for k, (i, level, title) in enumerate(heads):
        if i not in named or i < last_end:
            continue
        end = len(lines)
        for j, lv, _ in heads[k + 1:]:
            if lv <= level or j in task_lines:
                end = j
                break
        body = lines[i + 1:end]
        phrase = pt.heading_phrase(title)
        if not any(b.strip() for b in body) or phrase in SKELETON or phrase == "global constraints":
            continue
        while body and not body[-1].strip():
            body = body[:-1]
        out.append("\n".join([lines[i]] + body))
        last_end = i + 1 + len(body)
    return out


def also_touches(task: pt.Task) -> list[str]:
    """The task's `**Also-touches:**` files as `commit_task.add_also_owns` reads them, minus repeats and files it owns."""
    out: list[str] = []
    for f in nt.parse_owns(nt._field(task.text, "Also-touches")):
        if f not in out and f not in task.owns:
            out.append(f)
    return out


def also_line(files: Iterable[str]) -> str:
    """The `Also edit:` line that names files another task owns but this task edits too."""
    return "Also edit: " + ", ".join(files) + " (Also-touches: files another task owns that this task edits too; commit_task commits them with this task)"


CONSTRAINTS_POINTER = "Global constraints: in your prime or brief; `sl task {tid} --constraints` prints them."  # not a heading: fleet.with_constraints keys on `## Global constraints`


STALE_NOTE = "Global constraints changed after your prime was built; this section is current and wins over your prime's."


def render(plan: pt.Plan, tid: str, constraints: bool = True, stale: bool = False) -> str:
    task = plan.by_id.get(tid)
    if task is None:
        raise KeyError(tid)
    out = [task.text.rstrip("\n").rstrip()]
    also = also_touches(task)
    if also:
        out += ["", also_line(also)]
    if task.repo:  # an external task names its tree before the consumed interfaces
        out += [""] + pt.external_brief(str(plan.path) if plan.path else None, task)
    prods, missing = producers_of(plan, task)
    if prods or missing:
        out += ["", "## Consumed interfaces"]
    for pid in prods:
        p = plan.by_id[pid]
        out += ["", f"### {p.id} {p.title}"]
        out += [f"Produces: {x}" for x in p.produces] + [f"e.g.: {x}" for x in p.examples]
    for item in missing:
        out += ["", f"Consumes: {item} (no task in the plan produces it)"]
    secs = referenced_sections(plan, task)
    if secs:
        out += ["", "## Plan sections this task names"]
        for sec in secs:
            out += ["", sec]
    cons = wave0.constraint_lines(plan)
    if cons and constraints:
        out += ["", "## Global constraints", ""] + ([STALE_NOTE, ""] if stale else []) + ["\n".join(cons)]
    elif cons:
        out += ["", CONSTRAINTS_POINTER.format(tid=tid)]
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("task", help="task id, e.g. T5")
    ap.add_argument("--plan")
    ap.add_argument("--pool", default=state.pool_path())  # the session's run, else ./.superlite
    ap.add_argument("--constraints", action="store_true", help="append the plan's Global constraints (agents already hold them from their prime or brief)")
    a = ap.parse_args(argv)
    plan_path = a.plan
    if not plan_path:
        try:
            plan_path = json.loads(Path(a.pool).read_text(encoding="utf-8")).get("plan")
        except (OSError, ValueError, AttributeError):
            plan_path = None
    plan_path = plan_path or nt.DEFAULT_PLAN
    try:
        plan = pt.Plan.load(plan_path)
    except pt.PlanError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    hidden = pt.hidden_tasks(plan)
    if hidden is not None:
        print(f"error: code fence opened at line {hidden[0]} of {plan_path} is never closed; it hides {', '.join(hidden[1])}. Close it, then rerun.", file=sys.stderr)
        return 2
    tid = a.task if a.task in plan.by_id else a.task.upper()
    try:
        import build_prime
        stale = not a.constraints and build_prime.prime_stale(plan_path)
        text = render(plan, tid, constraints=a.constraints or stale, stale=stale)
    except KeyError:
        print(f"error: no task {a.task} in {plan_path} (tasks: {', '.join(t.id for t in plan.tasks)})", file=sys.stderr)
        return 2
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
