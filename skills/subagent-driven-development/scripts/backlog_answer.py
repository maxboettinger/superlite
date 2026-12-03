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
    out = []  # O(1)
    for o in question.get("options") or []:  # O(options)
        if isinstance(o, dict) and isinstance(o.get("label"), str):  # O(1)
            out.append(_bare(o["label"]))  # O(len)
    return out  # O(1)


def _bare(s: str) -> str:
    s = s.strip()  # O(len)
    return s[:len(s) - len(REC)].rstrip() if s.endswith(REC) and len(s) > len(REC) else s  # O(len)


def _bad(s: str) -> bool:
    return any((ord(c) < 32 and c not in "\n\t") or ord(c) == 127 for c in s)  # O(len)


def _one_of(labels: list[str]) -> str:
    return "answer must be one of: " + ", ".join(labels)  # O(labels)


def answer_text(value: object, labels: list[str], fixed: bool = False) -> tuple[str | None, str]:
    """(text, "") for a valid answer, (None, reason) otherwise."""
    if isinstance(value, str):  # O(1)
        s = value.strip()  # O(len)
        if not 1 <= len(s) <= MAX or _bad(s):  # O(len)
            return None, RULE  # O(1)
        base = _bare(s)  # O(len)
        if base in labels:  # O(labels)
            return base, ""  # O(1)
        return (None, _one_of(labels)) if fixed else (s, "")  # O(1)
    if not isinstance(value, dict) or "label" not in value or set(value) - {"label", "note"}:  # O(1)
        return None, RULE  # O(1)
    label, note = value["label"], value.get("note", "")  # O(1)
    if not isinstance(label, str) or not isinstance(note, str):  # O(1)
        return None, RULE  # O(1)
    label, note = _bare(label), note.strip()  # O(len)
    if not label or _bad(label) or _bad(note) or len(label) + len(note) > MAX:  # O(len)
        return None, RULE  # O(1)
    if fixed and label not in labels:  # O(labels)
        return None, _one_of(labels)  # O(1)
    if fixed and note:  # O(1)
        return None, "this question takes only its label, no note"  # O(1)
    if labels and label not in labels:  # O(labels)
        return None, f'label "{label}" is not one of: ' + ", ".join(labels)  # O(labels)
    text = f"{label}; note: {note}" if note else label  # O(len)
    return (None, RULE) if len(text) > MAX else (text, "")  # O(1)


def answer_steps(obj: dict[str, Any], answers: dict[str, Any], questions: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """(steps by question, "") from an answers file: its explicit steps map, else the step of the picked option (#674); ({}, error) otherwise."""
    raw = obj.get("steps", {}) if isinstance(obj, dict) else {}  # O(1)
    if not isinstance(raw, dict) or not all(isinstance(k, str) for k in raw):  # O(steps)
        return {}, "steps: an object {question: {runs, command, why}}"  # O(1)
    out: dict[Any, Any] = {}  # O(1)
    for k, v in raw.items():  # O(steps)
        if k not in answers:  # O(1)
            return {}, f"steps: {k[:60]} is not answered in this file"  # O(1)
        c, errs = check_step(v, f"steps {k[:60]}")  # O(len)
        if errs:  # O(1)
            return {}, errs[0]  # O(1)
        out[k] = c  # O(1)
    for q, a in answers.items():  # O(answers * options)
        if q in out or not isinstance(a, str):  # O(1)
            continue  # O(1)
        label = a.split("; note: ", 1)[0]  # O(len)
        for o in (questions.get(q) or {}).get("options") or []:  # O(options)
            if not isinstance(o, dict) or not ("runs" in o or "command" in o) or not isinstance(o.get("label"), str) or _bare(o["label"]) != label:  # O(len)
                continue  # O(1)
            c, errs = check_step({k: o[k] for k in ("runs", "command") if k in o}, f"steps {q[:60]}")  # O(len)
            if errs:  # O(1)
                return {}, errs[0]  # O(1)
            out[q] = c  # O(1)
            break  # O(1)
    return out, ""  # O(1)


def add_steps(batch: dict[str, Any], steps: dict[str, Any]) -> int:
    """Append each step not yet listed (same runs and command) to the batch's main_steps with its question; returns the count added."""
    have = batch.setdefault("main_steps", [])  # O(1)
    n = 0  # O(1)
    for text, st in steps.items():  # O(steps * have)
        if any(h.get("runs") == st["runs"] and h.get("command") == st["command"] for h in have):  # O(have)
            continue  # O(1)
        have.append({**{k: v for k, v in st.items() if k != "issues"}, "question": text})  # O(1)
        n += 1  # O(1)
    if not have:  # O(1)
        del batch["main_steps"]  # O(1)
    return n  # O(1)


def steps_text(steps: dict[str, Any]) -> str:
    """The sentence appended to the lead message when an answer carries steps; "" without steps."""
    if not steps:  # O(1)
        return ""  # O(1)
    return ("Steps for main or Max (never run one yourself; write each you cannot see done as one `Left undone: main runs this: <command>` "
            "line into .superlite/notes.md now): " + "; ".join(step_line(s) for s in steps.values()) + ".")  # O(steps)
