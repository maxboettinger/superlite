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
# Complexity notation:
#   L = plan text size, n = tasks, q = Produces/Consumes items overall
from __future__ import annotations  # O(1)

import argparse  # O(1)
import json  # O(1)
import re  # O(1)
import sys  # O(1)
from pathlib import Path  # O(1)
from typing import Iterable  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import next_tasks as nt  # noqa: E402 | O(1)
import plan_tools as pt  # noqa: E402 | O(1)
import state  # noqa: E402 | O(1)
import wave0  # noqa: E402 | O(1)


def producers_of(plan: pt.Plan, task: pt.Task) -> tuple[list[str], list[str]]:  # O(n*q*s)
    """(ids of the tasks that produce what `task` consumes in task order, consumed items nothing produces)."""
    produced: dict[str, list[str]] = {}  # signature key or item text -> [task id] | O(1)
    for t in plan.tasks:  # O(n) iterations
        for item in t.produces:  # O(q) iterations
            sig = pt.parse_signature(item)  # O(s)
            produced.setdefault(pt.sig_key(sig) if sig else pt.strip_ticks(item), []).append(t.id)  # O(1)
    found: list[str] = []  # O(1)
    missing: list[str] = []  # O(1)
    for item in task.consumes:  # O(q) iterations
        sig = pt.parse_signature(item)  # O(s)
        ref = re.search(pt.REF_TAIL, pt.strip_ticks(item))  # O(s)
        refs = re.findall(pt.TASK_ID, ref.group(1)) if ref else []  # O(s)
        cands = produced.get(pt.sig_key(sig) if sig else pt.strip_ticks(item), [])  # O(1)
        if refs:  # O(1)
            cands = [c for c in cands if c in refs] or [r for r in refs if r in plan.by_id]  # O(cands*refs)
        if not cands:  # O(1)
            missing.append(item)  # O(1)
        for c in cands:  # O(cands) iterations
            if c not in found and c != task.id:  # O(found)
                found.append(c)  # O(1)
    return sorted(found, key=pt.nkey), missing  # O(k log k)


SKELETON = {"coverage", "task graph", "predicted schedule", "review focus", "self-review", "self review"}  # O(1)
SEC_HEAD = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")  # O(1)


def _views(lines: Iterable[str]) -> tuple[str, str]:  # O(block)
    """(the unfenced task lines as one text without backticks and asterisks, the same text with field labels and code spans blanked); equal length, so their offsets agree."""
    chars: list[tuple[str, bool]] = []  # (character, outside labels and code spans), whitespace collapsed | O(1)
    for ln in lines:  # O(block) iterations
        ln = ln.strip()  # O(s)
        fm = pt.FIELD_RE.match(ln)  # O(s)
        start = fm.start(2) if fm else 0  # O(1)
        code = {k for m in re.finditer(r"`[^`]*`", ln[start:]) for k in range(start + m.start(), start + m.end())}  # O(s)
        for k, c in enumerate(ln + " "):  # O(s) iterations
            if c in "`*" or (c.isspace() and (not chars or chars[-1][0] == " ")):  # O(1)
                continue  # O(1)
            chars.append((" ", True) if c.isspace() else (c, k >= start and k not in code))  # O(1) amortized
    return "".join(c for c, _ in chars), "".join(c if bare else " " for c, bare in chars)  # O(block)


def _mentions(phrase: str, text: str, cased: str) -> set[tuple[int, int]]:  # O(L)
    """Spans in `text` that name the heading phrase (its own case): two or more words anywhere, one word only in explicit forms or, with an uppercase letter, by its own case in `cased`."""
    words = len(phrase.split())  # O(s)
    if not words:  # O(1)
        return set()  # O(1)
    tries: list[tuple[str, str]] = []  # (pattern with the name in a group, text) | O(1)
    if words == 1:  # O(1)
        w = re.escape(phrase)  # O(s)
        tries.append((rf"(?i:({w})\s+sections?|sections?\s+({w})|§\s*({w})|##\s*({w}))", text))  # O(1)
        if phrase != phrase.lower():  # uppercase letter | O(s)
            base = phrase[:-1] if phrase.endswith("s") else phrase  # O(1)
            tries.append((rf"({re.escape(base)}s?)", cased))  # O(1)
    else:  # O(1)
        base = phrase[:-1] if phrase.lower().endswith("s") else phrase  # O(s)
        tries.append((rf"(?i:({re.escape(base)}s?))", text))  # O(1)
    return {m.span(m.lastindex or 0) for pat, view in tries for m in re.finditer(rf"(?<![\w-])(?={pat}(?![\w-]))", view)}  # lookahead: overlapping forms each count | O(L)


def _named(phrases: dict[int, str], lines: Iterable[str]) -> set[int]:  # O(H*L + H*m*S), m = mentions of a heading, S = all spans
    """Keys of the heading phrases (their own case) the task lines name; a mention inside a longer heading's mention counts for the longer one only, and of two headings with one span (`rule`, `rules`) the one with exactly that text wins (#1481)."""
    text, cased = _views(lines)  # O(block)
    spans = {k: _mentions(ph, text, cased) for k, ph in phrases.items()}  # O(H*L)
    exact = {k: {(s, e) for s, e in sp if text[s:e].lower() == phrases[k].lower()} for k, sp in spans.items()}  # O(H*m)
    every = set().union(*spans.values())  # O(S)
    taken = set().union(*exact.values())  # O(S)
    out: set[int] = set()  # O(1)
    for k, sp in spans.items():  # O(H) iterations
        for s, e in sp:  # O(m) iterations
            inside = any(a <= s and e <= b and (a, b) != (s, e) for a, b in every)  # O(S)
            if not inside and ((s, e) in exact[k] or (s, e) not in taken):  # O(1)
                out.add(k)  # O(1)
    return out  # O(1)


def referenced_sections(plan: pt.Plan, task: pt.Task) -> list[str]:  # O(L + sections*L)
    """Text of each plan section (`##`/`###`, not a task heading) whose heading phrase the task block names outside every longer heading's name."""
    lines, task_lines = plan.lines, {t.line for t in plan.tasks}  # O(n)
    in_task = {i for t in plan.tasks for i in range(t.line, t.line + len(t.text.split("\n")))}  # O(L)
    n = len(task.text.split("\n"))  # O(block)
    mine = [ln for i, ln in enumerate(lines[task.line:task.line + n], task.line) if not plan.fenced[i]]  # O(block)
    heads: list[tuple[int, int, str]] = []  # (index, level) of unfenced headings | O(1)
    for i, ln in enumerate(lines):  # O(L) iterations
        m = None if plan.fenced[i] else SEC_HEAD.match(ln)  # O(s)
        if m:  # O(1)
            heads.append((i, len(m.group(1)), m.group(2)))  # O(1)
    named = _named({i: pt.heading_phrase(title, lower=False) for i, level, title in heads if level in (2, 3) and i not in in_task}, mine)  # every such heading claims its words, printed or not | O(H*L)
    out: list[str] = []  # O(1)
    last_end = -1  # O(1)
    for k, (i, level, title) in enumerate(heads):  # O(H) iterations
        if i not in named or i < last_end:  # O(1)
            continue  # O(1)
        end = len(lines)  # O(1)
        for j, lv, _ in heads[k + 1:]:  # O(H) iterations
            if lv <= level or j in task_lines:  # O(1)
                end = j  # O(1)
                break  # O(1)
        body = lines[i + 1:end]  # O(section)
        phrase = pt.heading_phrase(title)  # O(s)
        if not any(b.strip() for b in body) or phrase in SKELETON or phrase == "global constraints":  # O(section)
            continue  # O(1)
        while body and not body[-1].strip():  # O(blank)
            body = body[:-1]  # O(section)
        out.append("\n".join([lines[i]] + body))  # O(section)
        last_end = i + 1 + len(body)  # O(1)
    return out  # O(1)


def also_touches(task: pt.Task) -> list[str]:  # O(len body)
    """The task's `**Also-touches:**` files as `commit_task.add_also_owns` reads them, minus repeats and files it owns."""
    out: list[str] = []  # O(1)
    for f in nt.parse_owns(nt._field(task.text, "Also-touches")):  # O(len body) iterations
        if f not in out and f not in task.owns:  # O(o)
            out.append(f)  # O(1)
    return out  # O(1)


def also_line(files: Iterable[str]) -> str:  # O(f)
    """The `Also edit:` line that names files another task owns but this task edits too."""
    return "Also edit: " + ", ".join(files) + " (Also-touches: files another task owns that this task edits too; commit_task commits them with this task)"  # O(f)


CONSTRAINTS_POINTER = "Global constraints: in your prime or brief; `sl task {tid} --constraints` prints them."  # not a heading: fleet.with_constraints keys on `## Global constraints` | O(1)


STALE_NOTE = "Global constraints changed after your prime was built; this section is current and wins over your prime's."  # O(1)


def render(plan: pt.Plan, tid: str, constraints: bool = True, stale: bool = False) -> str:  # O(n*q*s)
    task = plan.by_id.get(tid)  # O(1)
    if task is None:  # O(1)
        raise KeyError(tid)  # O(1)
    out = [task.text.rstrip("\n").rstrip()]  # O(block)
    also = also_touches(task)  # O(block)
    if also:  # O(1)
        out += ["", also_line(also)]  # O(f)
    if task.repo:  # an external task names its tree before the consumed interfaces | O(1)
        out += [""] + pt.external_brief(str(plan.path) if plan.path else None, task)  # O(d)
    prods, missing = producers_of(plan, task)  # O(n*q*s)
    if prods or missing:  # O(1)
        out += ["", "## Consumed interfaces"]  # O(1)
    for pid in prods:  # O(k) iterations
        p = plan.by_id[pid]  # O(1)
        out += ["", f"### {p.id} {p.title}"]  # O(1)
        out += [f"Produces: {x}" for x in p.produces] + [f"e.g.: {x}" for x in p.examples]  # O(q)
    for item in missing:  # O(q) iterations
        out += ["", f"Consumes: {item} (no task in the plan produces it)"]  # O(1)
    secs = referenced_sections(plan, task)  # O(L)
    if secs:  # O(1)
        out += ["", "## Plan sections this task names"]  # O(1)
        for sec in secs:  # O(k) iterations
            out += ["", sec]  # O(1)
    cons = wave0.constraint_lines(plan)  # O(L)
    if cons and constraints:  # O(1)
        out += ["", "## Global constraints", ""] + ([STALE_NOTE, ""] if stale else []) + ["\n".join(cons)]  # O(L)
    elif cons:  # O(1)
        out += ["", CONSTRAINTS_POINTER.format(tid=tid)]  # O(1)
    return "\n".join(out) + "\n"  # O(out)


def main(argv: list[str] | None = None) -> int:  # O(L + n*q*s)
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])  # O(1)
    ap.add_argument("task", help="task id, e.g. T5")  # O(1)
    ap.add_argument("--plan")  # O(1)
    ap.add_argument("--pool", default=state.pool_path())  # the session's run, else ./.superlite | O(d)
    ap.add_argument("--constraints", action="store_true", help="append the plan's Global constraints (agents already hold them from their prime or brief)")  # O(1)
    a = ap.parse_args(argv)  # O(1)
    plan_path = a.plan  # O(1)
    if not plan_path:  # O(1)
        try:  # O(1)
            plan_path = json.loads(Path(a.pool).read_text(encoding="utf-8")).get("plan")  # O(pool bytes)
        except (OSError, ValueError, AttributeError):  # O(1)
            plan_path = None  # O(1)
    plan_path = plan_path or nt.DEFAULT_PLAN  # O(1)
    try:  # O(1)
        plan = pt.Plan.load(plan_path)  # O(L)
    except pt.PlanError as e:  # O(1)
        print(f"error: {e}", file=sys.stderr)  # O(1)
        return 2  # O(1)
    hidden = pt.hidden_tasks(plan)  # O(block len)
    if hidden is not None:  # O(1)
        print(f"error: code fence opened at line {hidden[0]} of {plan_path} is never closed; it hides {', '.join(hidden[1])}. Close it, then rerun.", file=sys.stderr)  # O(n)
        return 2  # O(1)
    tid = a.task if a.task in plan.by_id else a.task.upper()  # O(1)
    try:  # O(1)
        import build_prime  # O(1)
        stale = not a.constraints and build_prime.prime_stale(plan_path)  # O(L)
        text = render(plan, tid, constraints=a.constraints or stale, stale=stale)  # O(n*q*s)
    except KeyError:  # O(1)
        print(f"error: no task {a.task} in {plan_path} (tasks: {', '.join(t.id for t in plan.tasks)})", file=sys.stderr)  # O(n)
        return 2  # O(1)
    sys.stdout.write(text)  # O(out)
    return 0  # O(1)


if __name__ == "__main__":  # O(1)
    sys.exit(main())  # O(1)
