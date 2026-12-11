#!/usr/bin/env python3
"""The one answer rule for backlog decide and answer: an option label, a label plus a note, or free text."""
from __future__ import annotations
from backlog_checks import REC, check_step, step_line
from typing import Any

RULE = ('an answer is an option label, a label plus a note ("<label>; note: <text>" or {"label": L, "note": N}), '
        'or your own text: 1 to 2000 characters, no control characters but newline and tab')
MAX = 2000


def labels_of(question: dict[str, Any]) -> list[str]:
    """Option labels of a question, without the recommended suffix."""
    out = []
    for o in question.get("options") or []:
        if isinstance(o, dict) and isinstance(o.get("label"), str):
            out.append(_bare(o["label"]))
    return out


def _bare(s: str) -> str:
    s = s.strip()
    return s[:len(s) - len(REC)].rstrip() if s.endswith(REC) and len(s) > len(REC) else s


def _bad(s: str) -> bool:
    return any((ord(c) < 32 and c not in "\n\t") or ord(c) == 127 for c in s)


def _one_of(labels: list[str]) -> str:
    return "answer must be one of: " + ", ".join(labels)


def answer_text(value: object, labels: list[str], fixed: bool = False) -> tuple[str | None, str]:
    """(text, "") for a valid answer, (None, reason) otherwise."""
    if isinstance(value, str):
        s = value.strip()
        if not 1 <= len(s) <= MAX or _bad(s):
            return None, RULE
        base = _bare(s)
        if base in labels:
            return base, ""
        return (None, _one_of(labels)) if fixed else (s, "")
    if not isinstance(value, dict) or "label" not in value or set(value) - {"label", "note"}:
        return None, RULE
    label, note = value["label"], value.get("note", "")
    if not isinstance(label, str) or not isinstance(note, str):
        return None, RULE
    label, note = _bare(label), note.strip()
    if not label or _bad(label) or _bad(note) or len(label) + len(note) > MAX:
        return None, RULE
    if fixed and label not in labels:
        return None, _one_of(labels)
    if fixed and note:
        return None, "this question takes only its label, no note"
    if labels and label not in labels:
        return None, f'label "{label}" is not one of: ' + ", ".join(labels)
    text = f"{label}; note: {note}" if note else label
    return (None, RULE) if len(text) > MAX else (text, "")


def answer_steps(obj: dict[str, Any], answers: dict[str, Any], questions: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """(steps by question, "") from an answers file: its explicit steps map, else the step of the picked option (#674); ({}, error) otherwise."""
    raw = obj.get("steps", {}) if isinstance(obj, dict) else {}
    if not isinstance(raw, dict) or not all(isinstance(k, str) for k in raw):
        return {}, "steps: an object {question: {runs, command, why}}"
    out: dict[Any, Any] = {}
    for k, v in raw.items():
        if k not in answers:
            return {}, f"steps: {k[:60]} is not answered in this file"
        c, errs = check_step(v, f"steps {k[:60]}")
        if errs:
            return {}, errs[0]
        out[k] = c
    for q, a in answers.items():
        if q in out or not isinstance(a, str):
            continue
        label = a.split("; note: ", 1)[0]
        for o in (questions.get(q) or {}).get("options") or []:
            if not isinstance(o, dict) or not ("runs" in o or "command" in o) or not isinstance(o.get("label"), str) or _bare(o["label"]) != label:
                continue
            c, errs = check_step({k: o[k] for k in ("runs", "command") if k in o}, f"steps {q[:60]}")
            if errs:
                return {}, errs[0]
            out[q] = c
            break
    return out, ""


def add_steps(batch: dict[str, Any], steps: dict[str, Any]) -> int:
    """Append each step not yet listed (same runs and command) to the batch's main_steps with its question; returns the count added."""
    have = batch.setdefault("main_steps", [])
    n = 0
    for text, st in steps.items():
        if any(h.get("runs") == st["runs"] and h.get("command") == st["command"] for h in have):
            continue
        have.append({**{k: v for k, v in st.items() if k != "issues"}, "question": text})
        n += 1
    if not have:
        del batch["main_steps"]
    return n


def steps_text(steps: dict[str, Any]) -> str:
    """The sentence appended to the lead message when an answer carries steps; "" without steps."""
    if not steps:
        return ""
    return ("Steps for main or Max (never run one yourself; write each you cannot see done as one `Left undone: main runs this: <command>` "
            "line into .superlite/notes.md now): " + "; ".join(step_line(s) for s in steps.values()) + ".")
