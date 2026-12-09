#!/usr/bin/env python3
"""plan_tools: mechanical tooling for superlite plans (D17).

Subcommands implemented here: taskgraph, stubs, schedule, lint, external.
Subcommands adapter, packet and contract live in pt_review.py (lazy import).

Exit codes: 0 ok, 1 findings (stubs import failure, lint issues), 2 bad plan or usage.
Stdlib only.

Lint also warns (REACH:) on a Running-app check with no way in, (OWNS:) on a symlinked Owns entry and (ALSO-TOUCHES:) on a doubtful Also-touches entry, (REMOVES:) on a Removes entry no earlier task's Produces declares, (TICKET:) on some tasks keyed and others not and (COMMIT:) on a commit subject template field a task leaves unset.

A relative `--plan` that names nothing at the cwd resolves against the enclosing checkout's top, a bare `.superlite` against the nearest run (anchor_plan, #998).

A repeated `##`/`###` heading inside a task that is followed by a task field is a reference line and does not end the task.
"""
# Complexity notation:
# n = tasks in plan, e = dependency edges, L = lines in plan, C = chars in plan (<= 15k), b = fenced blocks
# s = chars in one line/field/signature, k = field lines per task, o = owned paths per task, A = brace expansions
# G = taskgraph lines, R = node mentions in taskgraph, M = distinct ids mentioned, d = deps of one task, c = lane cap
# q = Produces/Consumes items per task, E = stub entries per file, f = stub files, S = lines in spec
# B = chars in a mermaid block, P = placeholder patterns (7), w = warnings, r = ready tasks, cands = candidates
# p = cost of one predict.predict_task call (external module)
from __future__ import annotations  # O(1)

import argparse  # O(1)
import ast  # O(1)
import configparser  # O(1)
import difflib  # O(1)
import hashlib  # O(1)
import importlib.util  # O(1)
import io  # O(1)
import json  # O(1)
import os  # O(1)
import re  # O(1)
import shlex  # O(1)
import signal  # O(1)
import subprocess  # O(1)
import sys  # O(1)
from collections.abc import Callable, Iterable  # O(1)
from dataclasses import dataclass, field  # O(1)
from datetime import datetime  # O(1)
from pathlib import Path  # O(1)
from types import ModuleType  # O(1)
from typing import TYPE_CHECKING, Any, NamedTuple  # O(1)

if TYPE_CHECKING:  # O(1)
    from typing_extensions import Self  # O(1)

SCRIPT_DIR = Path(__file__).resolve().parent  # O(1)
if str(SCRIPT_DIR) not in sys.path:  # O(1)
    sys.path.insert(0, str(SCRIPT_DIR))  # O(1)
import jsonfile  # noqa: E402 | O(1)
CONFIG_DIR = SCRIPT_DIR.parent / "config"  # O(1)
REVIEW_COMMANDS = ("adapter", "packet", "contract")  # O(1)
IMPLEMENTER_PREFIX = 18000  # O(1)
CTX_CEILING = 80000  # O(1)
MERGE_MIN_VARIABLE = 18000  # O(1) taskgraph advisory only
MERGE_MIN_MINUTES = 1.0  # O(1) taskgraph advisory only
DEFAULT_CAP = 10  # O(1)
DEFAULT_SIZE_BAND = {"low_min": 1.5, "high_min": 6.0}  # O(1) used when predictor.json has no size_band
DEFAULT_MAX_CHARS = 15000  # O(1)

TASK_ID = r"[A-Z]{1,3}\d+[a-z]*"  # T1, S2, UI3a | O(1)
TASK_ID_RE = re.compile(rf"^{TASK_ID}$")  # O(1)
HEADING_RE = re.compile(rf"^#{{3,4}}\s+({TASK_ID})\b(.*)$")  # O(1)
ANY_HEADING_RE = re.compile(r"^#{1,4}\s")  # O(1)
FIELD_RE = re.compile(r"^\*\*([^*:]+?)(?:\s*\([^)]*\))?:\*\*\s*(.*)$")  # O(1)
EG_RE = re.compile(r"^\s*(?:[-*]\s+)?(?:\*\*)?e\.g\.(?:\*\*)?:?\s*(.+?)\s*$", re.I)  # an example line under Produces | O(1)
FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})(.*)$")  # O(1)


class PlanError(Exception):  # O(1)
    def __init__(self, message: str, code: int = 2) -> None:  # O(1)
        super().__init__(message)  # O(1)
        self.code = code  # O(1)


def run_plan(sd: Path) -> Path | None:  # O(1)
    """The plan of the run in sd: stable.json's, then pool.json's `plan` (an existing file; a relative one is also tried against sd's parent), else sd/plan.md; None when none."""
    for name in ("stable.json", "pool.json"):  # O(1) iterations
        try:  # O(1)
            p = json.loads((sd / name).read_text(encoding="utf-8")).get("plan")  # O(file)
        except (OSError, ValueError, AttributeError):  # O(1)
            continue  # O(1)
        if not isinstance(p, str) or not p:  # O(1)
            continue  # O(1)
        for cand in (Path(p), sd.parent / p):  # O(1) iterations
            if cand.is_file():  # O(1)
                return cand  # O(1)
    return sd / "plan.md" if (sd / "plan.md").is_file() else None  # O(1)


def resolve_plan(path: str) -> Path:  # O(d)
    """A plan file is itself; a run folder is its plan file; PlanError when neither exists."""
    p = Path(path)  # O(1)
    if p.is_file():  # O(1)
        return p  # O(1)
    if p.is_dir():  # O(1)
        import state  # lazy: no import cycle | O(1)
        found = run_plan(state.plan_dir(path))  # O(d)
        if found is None:  # O(1)
            raise PlanError(f"--plan {path} is a run folder with no plan file (stable.json, pool.json and plan.md name none); pass the plan file")  # O(1)
        return found  # O(1)
    raise PlanError(f"plan not found: {path}")  # O(1)


def anchor_plan(value: str, cwd: str | None = None) -> str:  # O(d)
    """A relative --plan that names nothing at cwd, resolved at the enclosing checkout's top (a bare `.superlite`: the nearest run, #707); else unchanged. Creates nothing (#998)."""
    import state  # lazy: no import cycle | O(1)
    if not value or os.path.isabs(value):  # O(1)
        return value  # O(1)
    base = Path(cwd) if cwd else state._abs(".")  # O(d)
    if (base / value).exists():  # O(1)
        return value  # O(1)
    top = state.git_root(base)  # O(d)
    if os.path.normpath(value) == ".superlite":  # O(1)
        for d in (base, *base.parents):  # O(d) iterations
            if state.holds_run_state(d / ".superlite"):  # O(1)
                return str(d / ".superlite")  # O(1)
            if d == top or top is None:  # O(1)
                break  # O(1)
        return value  # O(1)
    if top is not None and (top / value).exists():  # O(1)
        return str(top / value)  # O(1)
    return value  # O(1)


def is_task(tid: str, has_owns: bool) -> bool:  # O(1)
    """`T1` is always a task; another prefix (`S1`, `UI3`) only with an **Owns:** field, so `### S3 storage` stays prose."""
    return bool(re.match(r"T\d", tid)) or has_owns  # O(1)


def nkey(tid: str) -> tuple[str, int, str]:  # O(1)
    m = re.match(r"([A-Z]{1,3})(\d+)([a-z]*)$", tid)  # O(1)
    return (str(m.group(1)), int(m.group(2)), str(m.group(3))) if m else ("\uffff", 10**9, tid)  # O(1)


# --------------------------------------------------------------------------
# Plan parsing
# --------------------------------------------------------------------------

@dataclass  # O(1)
class FenceBlock:  # O(1)
    start: int  # index of opening fence line | O(1)
    end: int  # index of closing fence line (or last line if unterminated) | O(1)
    info: str  # O(1)
    content: list[str]  # O(1)


TASK_FIELDS = frozenset({  # O(1)
    "owns", "components", "loc owned", "tests", "kind", "model", "est. time", "est. context", "consumes",
    "produces", "covers", "review focus", "test code", "steps", "notes", "status",
})  # O(1)
CAND_RE = re.compile(r"^#{2,3}\s+(.+?)\s*#*\s*$")  # O(1)


def heading_phrase(title: str, *, lower: bool = True) -> str:  # O(s)
    t = re.sub(r"[`*]", "", title).strip()  # O(s)
    t = re.sub(r"^\d+(?:\.\d+)*\.?\s+", "", t)  # O(s)
    out = " ".join(t.rstrip(":").split())  # O(s)
    return out.lower() if lower else out  # O(s)


def ref_headings(lines: list[str], fenced: list[bool]) -> set[int]:  # O(L * r) worst, r = repeated candidates
    cands: dict[int, str] = {}  # O(1)
    for i, ln in enumerate(lines):  # O(L)
        if fenced[i] or HEADING_RE.match(ln):  # O(s)
            continue  # O(1)
        m = CAND_RE.match(ln)  # O(s)
        ph = heading_phrase(m.group(1)) if m else ""  # O(s)
        if ph:  # O(1)
            cands[i] = ph  # O(1)
    count: dict[str, int] = {}  # O(1)
    for ph in cands.values():  # O(L)
        count[ph] = count.get(ph, 0) + 1  # O(1)
    rep = {i for i, ph in cands.items() if count[ph] > 1}  # O(L)
    out: set[int] = set()  # O(1)
    for i in sorted(rep):  # O(r)
        for j in range(i + 1, len(lines)):  # O(L) per candidate
            if fenced[j] or not lines[j].strip() or j in rep:  # O(1)
                continue  # O(1)
            if ANY_HEADING_RE.match(lines[j]):  # O(s)
                break  # O(1)
            fm = FIELD_RE.match(lines[j].strip())  # O(s)
            if fm and fm.group(1).strip().lower() in TASK_FIELDS:  # O(s)
                out.add(i)  # O(1)
                break  # O(1)
    return out  # O(1)


def scan_fences(lines: list[str]) -> tuple[list[bool], list[FenceBlock]]:  # O(L+C) total
    """Return (fenced flags per line, top-level fence blocks)."""  # O(1)
    flags: list[bool] = []  # O(1)
    blocks: list[FenceBlock] = []  # O(1)
    opened = None  # (char, length, info, start) | O(1)
    for i, ln in enumerate(lines):  # O(L) iterations
        m = FENCE_RE.match(ln)  # O(len line)
        if opened is None:  # O(1)
            if m:  # O(1)
                opened = (m.group(1)[0], len(m.group(1)), m.group(2).strip(), i)  # O(len line)
                flags.append(True)  # O(1) amortized
            else:  # O(1)
                flags.append(False)  # O(1)
        else:  # O(1)
            flags.append(True)  # O(1)
            if m and m.group(1)[0] == opened[0] and len(m.group(1)) >= opened[1] and not m.group(2).strip():  # O(len line)
                blocks.append(FenceBlock(opened[3], i, opened[2], lines[opened[3] + 1:i]))  # O(block len) slice copy; O(L) over all blocks
                opened = None  # O(1)
    if opened is not None:  # O(1)
        blocks.append(FenceBlock(opened[3], len(lines) - 1, opened[2], lines[opened[3] + 1:]))  # O(L) slice copy
    return flags, blocks  # O(1)


def hidden_tasks(plan: "Plan") -> tuple[int, list[str]] | None:  # O(block len)
    """(1-based line of an unclosed last fence, ids of task headings it swallows), None when there is none."""
    b = plan.blocks[-1] if plan.blocks else None  # O(1)
    if b is None or len(b.content) != b.end - b.start:  # terminated blocks hold end - start - 1 lines | O(1)
        return None  # O(1)
    ids: list[str] = [m.group(1) for m in (HEADING_RE.match(ln) for ln in b.content) if m]  # O(block len)
    return (b.start + 1, ids) if ids else None  # O(1)


def expand_braces(s: str) -> list[str]:  # O(s*A) total, A = expansions
    m = re.search(r"\{([^{}]*)\}", s)  # O(s) regex scan
    if not m:  # O(1)
        return [s]  # O(1)
    out: list[str] = []  # O(1)
    for alt in m.group(1).split(","):  # O(alts) iterations
        out.extend(expand_braces(s[:m.start()] + alt.strip() + s[m.end():]))  # O(s) per alt + recursion
    return out  # O(A)


def split_top_level(s: str, sep: str = ",") -> list[str]:  # O(s) total (CPython in-place concat)
    parts, depth, cur = [], 0, ""  # O(1)
    for ch in s:  # O(s) iterations
        if ch in "{([":  # O(1)
            depth += 1  # O(1)
        elif ch in "})]":  # O(1)
            depth -= 1  # O(1)
        if ch == sep and depth == 0:  # O(1)
            parts.append(cur)  # O(1)
            cur = ""  # O(1)
        else:  # O(1)
            cur += ch  # O(1) amortized
    parts.append(cur)  # O(1)
    return [p.strip() for p in parts if p.strip()]  # O(s)


def strip_ticks(s: str) -> str:  # O(s)
    return s.strip().strip("`").strip()  # O(s)


@dataclass  # O(1)
class Task:  # O(1)
    id: str  # O(1)
    title: str = ""  # O(1)
    heading: str = ""  # O(1)
    line: int = 0  # O(1)
    fields: dict[str, list[str]] = field(default_factory=dict)  # O(1)
    text: str = ""  # whole section text | O(1)
    synthetic: bool = False  # O(1)

    @property  # O(1)
    def status(self) -> str:  # O(k*s)
        """`draft` when the block has `**Status:** draft` (any case); anything else is `approved`."""
        return "draft" if self.field_text("status").strip().lower() == "draft" else "approved"  # O(k*s)

    def field_text(self, name: str) -> str:  # O(k*s)
        return " ".join(x for x in self.fields.get(name, []) if x).strip()  # O(k*s)

    @property  # O(1)
    def repo(self) -> dict[str, Any] | None:  # O(k*s) the external repository this task changes, None for a local task
        if not self.fields.get("repo"):  # O(1)
            return None  # O(1)
        return {"root": strip_ticks(self.field_text("repo")), "test": strip_ticks(self.field_text("repo test")), "ship": strip_ticks(self.field_text("repo ship"))}  # O(k*s)

    @property  # O(1)
    def also_touches(self) -> list[str]:  # O(k*s*A) the Also-touches entries, braces expanded
        out: list[str] = []  # O(1)
        for raw in self.fields.get("also-touches", []):  # O(k)
            for part in split_top_level(raw):  # O(s)
                part = strip_ticks(part.lstrip("-* ").strip())  # O(s)
                out.extend(expand_braces(part) if part else [])  # O(A)
        return out  # O(1)

    @property  # O(1)
    def owns(self) -> list[str]:  # O(k*s*A) the local view: an external task owns nothing here
        return [] if self.repo else self.written_owns  # O(k*s*A)

    @property  # O(1)
    def written_owns(self) -> list[str]:  # O(k*s*A)
        out: list[str] = []  # O(1)
        for raw in self.fields.get("owns", []):  # O(k) iterations
            for part in split_top_level(raw):  # O(parts) iterations; split O(s)
                part = strip_ticks(part.lstrip("-* ").strip())  # O(s)
                if part:  # O(1)
                    out.extend(expand_braces(part))  # O(s*A)
        return out  # O(1)

    @property  # O(1)
    def owned_sources(self) -> list[str]:  # O(k*s*A + o*s) total
        res = []  # O(1)
        for p in self.owns:  # O(o) iterations (+ owns O(k*s*A))
            q = p.replace("\\", "/")  # O(s)
            name = q.rsplit("/", 1)[-1]  # O(s)
            if q.endswith(".py") and not q.startswith("tests/") and "/tests/" not in q and not name.startswith("test_"):  # O(s)
                res.append(q)  # O(1)
        return res  # O(1)

    def _items(self, name: str) -> list[str]:  # O(k*s)
        items: list[str] = []  # O(1)
        for raw in self.fields.get(name, []):  # O(k) iterations
            raw = raw.strip()  # O(s)
            if not raw:  # O(1)
                continue  # O(1)
            for part in re.split(r"\s+·\s+", raw):  # O(parts) iterations; split O(s)
                part = strip_ticks(part.lstrip("-* ").strip())  # O(s)
                if part:  # O(1)
                    items.append(part)  # O(1)
        return items  # O(1)

    @property  # O(1)
    def produces(self) -> list[str]:  # O(k*s)
        return self._items("produces")  # O(k*s)

    @property  # O(1)
    def examples(self) -> list[str]:  # O(k*s)
        """`e.g.` lines: hand-built examples of what the Produces interfaces return (a call and its result)."""
        return [strip_ticks(x.strip()) for x in self.fields.get("e.g.", []) if x.strip()]  # O(k*s)

    @property  # O(1)
    def consumes(self) -> list[str]:  # O(k*s)
        # `none ...`, `(existing)`/`(exists)` and `existing ...` name no producing task
        return [i for i in self._items("consumes")  # O(k*s)
                if not re.search(r"^none\b|\((?:existing|exists)\)\s*$|^existing\s", strip_ticks(i), re.I)]  # O(s)

    @property  # O(1)
    def contract_text(self) -> str:  # O(k*s)
        return self.field_text("contract") or self.field_text("notes")  # O(k*s)

    @property  # O(1)
    def stated_time(self) -> float | None:  # O(k*s)
        m = re.search(r"Est\.\s*time[:\s]+~?\s*(\d+(?:\.\d+)?)\s*min", self.heading)  # O(s)
        if m:  # O(1)
            return float(m.group(1))  # O(1)
        m = re.match(r"~?\s*(\d+(?:\.\d+)?)\s*min", self.field_text("est. time"))  # O(k*s)
        return float(m.group(1)) if m else None  # O(1)

    @property  # O(1)
    def stated_context(self) -> int | None:  # O(k*s)
        m = re.search(r"Est\.\s*context[:\s]+~?\s*(\d+(?:\.\d+)?)\s*k", self.heading)  # O(s)
        if not m:  # O(1)
            m = re.match(r"~?\s*(\d+(?:\.\d+)?)\s*k", self.field_text("est. context"))  # O(k*s)
        return int(round(float(m.group(1)) * 1000)) if m else None  # O(1)

    @property  # O(1)
    def complexity(self) -> int | None:  # O(s)
        m = re.search(r"Complexity\s+(\d+)", self.heading)  # O(s)
        return int(m.group(1)) if m else None  # O(1)

    @property  # O(1)
    def features(self) -> dict[str, Any]:  # O(k*s)
        """Measurable features incl. the legacy Est. time parenthetical as a fallback."""  # O(1)
        return self._features(True)  # O(k*s)

    @property  # O(1)
    def explicit_features(self) -> dict[str, Any]:  # O(k*s)
        """Only what the plan states as fields: **Features:** or **Components/LOC owned/Tests/Model/Kind:**."""  # O(1)
        return self._features(False)  # O(k*s)

    @property  # O(1)
    def has_features(self) -> bool:  # O(k*s)
        """True when the coordinator wrote features; then the predictor's value wins over Est. time."""  # O(1)
        return bool(set(self.explicit_features) & {"components", "loc", "tests"})  # O(k*s)

    def _features(self, parenthetical: bool) -> dict[str, Any]:  # O(k*s) total
        f: dict[str, Any] = {}  # O(1)

        def take(text: str) -> None:  # O(s) per call
            for key, pat in (  # O(1) iterations (4 patterns)
                ("components", r"components?\s*[=:]?\s*(\d+)|(\d+)\s+components?"),  # O(1)
                ("loc", r"\bloc(?:\s+owned)?\s*[=:]?\s*~?(\d+)|(?:about\s+|~)?(\d+)\s*loc\b"),  # O(1)
                ("docs_chars", r"docs?(?:\s+chars)?\s*[=:]\s*(\d+)"),  # O(1)
                ("reads_loc", r"reads?(?:\s+loc)?\s*[=:]\s*(\d+)"),  # O(1)
            ):  # O(1)
                if key in f:  # O(1)
                    continue  # O(1)
                m = re.search(pat, text, re.I)  # O(s)
                if m:  # O(1)
                    f[key] = int(next(g for g in m.groups() if g))  # O(1)
            if "tests" not in f:  # O(1)
                m = re.search(r"tests?\s*[=:]\s*(fast|slow|build)|\b(fast|slow)\s+tests?\b", text, re.I)  # O(s)
                if m:  # O(1)
                    f["tests"] = (m.group(1) or m.group(2)).lower()  # O(1)
            if "model" not in f:  # O(1)
                m = re.search(r"model\s*[=:]\s*([A-Za-z][\w.\-]*)", text, re.I)  # O(s)
                if m:  # O(1)
                    f["model"] = m.group(1).lower()  # O(1)

        take(self.field_text("features"))  # O(k*s)
        km = re.search(r"\b(mechanical|design)\b", self.field_text("kind"), re.I)  # O(k*s)
        if km:  # O(1)
            f["kind"] = km.group(1).lower()  # O(1) absent line means design
        for name, key in (("components", "components"), ("loc owned", "loc"), ("loc", "loc"),  # O(1) iterations (6 pairs)
                          ("model", "model"), ("tests", "tests"), ("test speed", "tests")):  # O(1)
            val = self.field_text(name)  # O(k*s)
            if val and key not in f:  # O(1)
                take(f"{key}={val}")  # O(k*s)
        if parenthetical and ("loc" not in f or "components" not in f or "tests" not in f):  # O(1)
            m = re.search(r"\(([^)]*)\)", self.field_text("est. time"))  # O(k*s)
            if m:  # O(1)
                take(m.group(1))  # O(s)
        return f  # O(1)


def pin_files(text: str) -> list[str]:  # O(C) the paths of the first header line `**Pin:** <path>, <path>` (#1514)
    head = re.split(r"^#{2,}\s", text, maxsplit=1, flags=re.M)[0]  # O(C)
    m = re.search(r"^\*\*Pin:\*\*(.*)$", head, re.M | re.I)  # O(C)
    names = (part.strip(" \t\r`") for part in m.group(1).split(",")) if m else ()  # O(s)
    return list(dict.fromkeys(n for n in names if n))  # O(s) keeps order, drops repeats


class Plan:  # O(1)
    def __init__(self, text: str, path: Path | None = None) -> None:  # O(C+L) total
        self.path = path  # O(1)
        self.eol = "\r\n" if "\r\n" in text else "\n"  # O(C)
        self.text = text.replace("\r\n", "\n")  # O(C)
        self.lines = self.text.split("\n")  # O(C)
        self.fenced, self.blocks = scan_fences(self.lines)  # O(C+L)
        self.refs = ref_headings(self.lines, self.fenced)  # O(L * r)
        self.tasks: list[Task] = [t for t in self._parse_tasks() if is_task(t.id, "owns" in t.fields)]  # O(C+L)
        self.by_id = {t.id: t for t in self.tasks}  # O(n)

    @classmethod  # O(1)
    def load(cls, path: str) -> "Plan":  # O(C+L) total + file I/O
        p = resolve_plan(path)  # O(1) stat I/O; a run folder gives its plan file
        try:  # O(1)
            raw = p.read_bytes()  # O(C) file read
            return cls(raw.decode("utf-8-sig"), p)  # O(C) decode + parse
        except (OSError, UnicodeDecodeError) as exc:  # O(1)
            raise PlanError(f"plan not readable: {path} ({exc.__class__.__name__})") from exc  # O(1)

    def _parse_tasks(self) -> list[Task]:  # O(C+L) total
        tasks: list[Task] = []  # O(1)
        cur: Task | None = None  # O(1)
        cur_field: str | None = None  # O(1)
        eg_parent: str | None = None  # the field an `e.g.` line sits in; None for one outside a field | O(1)
        body: list[str] = []  # O(1)

        def close() -> None:  # O(body chars)
            if cur is not None:  # O(1)
                cur.text = "\n".join(body)  # O(body chars); O(C) over all calls

        for i, ln in enumerate(self.lines):  # O(L) iterations
            if not self.fenced[i]:  # O(1)
                m = HEADING_RE.match(ln)  # O(s)
                if m:  # O(1)
                    close()  # O(body chars)
                    title = m.group(2).strip().lstrip("·").strip()  # O(s)
                    title = re.split(r"\s+·\s+|\s{2,}", title)[0].strip()  # O(s)
                    cur = Task(id=m.group(1), title=title, heading=ln, line=i)  # O(1)
                    tasks.append(cur)  # O(1)
                    cur_field, body = None, [ln]  # O(1)
                    continue  # O(1)
                if ANY_HEADING_RE.match(ln) and i not in self.refs:  # O(s)
                    close()  # O(body chars)
                    cur, cur_field, body = None, None, []  # O(1)
                    continue  # O(1)
            if cur is None:  # O(1)
                continue  # O(1)
            body.append(ln)  # O(1) amortized
            if self.fenced[i]:  # O(1)
                continue  # O(1)
            em = EG_RE.match(ln)  # O(s)
            if em:  # an example line stays with its task and keeps its own field | O(1)
                cur.fields.setdefault("e.g.", []).append(em.group(1).strip())  # O(s)
                if cur_field != "e.g.":  # O(1)
                    eg_parent, cur_field = cur_field, "e.g."  # the field the example sits in (#1183) | O(1)
                continue  # O(1)
            fm = FIELD_RE.match(ln.strip())  # O(s)
            if fm:  # O(1)
                cur_field = fm.group(1).strip().lower()  # O(s)
                cur.fields.setdefault(cur_field, []).append(fm.group(2).strip())  # O(s)
            elif cur_field and re.match(r"^\s*[-*]\s+", ln):  # O(s)
                if cur_field == "e.g." and eg_parent:  # a bullet after an example is the next item of its field (#1183) | O(1)
                    cur_field = eg_parent  # O(1)
                cur.fields[cur_field].append(ln.strip())  # O(s)
            elif not ln.strip():  # O(s)
                cur_field = None  # O(1)
            elif cur_field and ln.startswith((" ", "\t")):  # O(1)
                cur.fields[cur_field].append(ln.strip())  # O(1)
            else:  # O(1)
                cur_field = None  # O(1)
        close()  # O(body chars)
        return tasks  # O(1)

    def mermaid_blocks(self) -> list[FenceBlock]:  # O(b)
        return [b for b in self.blocks if b.info.lower().startswith("mermaid")]  # O(b)

    def header_target(self) -> float | None:  # O(C)
        m = re.search(r"^\*\*Target(?:[-\s]*(?:min|minutes|time))?:\*\*\s*~?\s*(\d+(?:\.\d+)?)", self.text, re.M)  # O(C)
        return float(m.group(1)) if m else None  # O(1)

    def header_wave0_off(self) -> bool:  # O(C)
        return bool(re.search(r"^\*\*Wave0:\*\*\s*none\b", re.split(r"^#{2,}\s", self.text, maxsplit=1, flags=re.M)[0], re.M | re.I))  # O(C)

    def header_edges_hard(self) -> bool:  # O(C) the header line `**Edges:** hard (<why>)` keeps every Consumes edge
        head = re.split(r"^#{2,}\s", self.text, maxsplit=1, flags=re.M)[0]  # O(C)
        return bool(re.search(r"^\*\*Edges:\*\*[ \t]*hard\b", head, re.M | re.I))  # O(C)

    def header_pin(self) -> list[str]:  # O(C)
        return pin_files(self.text)  # O(C)

    def header_max_chars(self) -> int | None:  # O(C)
        m = re.search(r"^\*\*Max chars:\*\*\s*([\d_,]+)", self.text, re.M)  # O(C)
        return int(re.sub(r"[_,]", "", m.group(1))) if m else None  # O(1)

    def to_text(self) -> str:  # O(C)
        return "\n".join(self.lines).replace("\n", self.eol) if self.eol != "\n" else "\n".join(self.lines)  # O(C)


# --------------------------------------------------------------------------
# Task graph
# --------------------------------------------------------------------------

def find_taskgraph_blocks(plan: Plan) -> list[tuple[FenceBlock, int]]:  # O(L) total
    found = []  # O(1)
    for b in plan.mermaid_blocks():  # O(b) iterations
        for j, ln in enumerate(b.content):  # O(block lines) iterations
            if re.match(r"^\s*%%\s*taskgraph\b", ln):  # O(s)
                found.append((b, j))  # O(1)
                break  # O(1)
    return found  # O(1)


def _node_token(part: str) -> str:  # O(s)
    cleaned = re.sub(r'\[[^\]]*\]|\([^)]*\)|\{[^}]*\}|"[^"]*"', "", part).strip()  # O(s)
    m = re.match(r"[A-Za-z_][\w\-]*", cleaned)  # O(s)
    return m.group(0) if m else cleaned  # O(1)


def parse_taskgraph(plan: Plan) -> dict[str, list[str]]:  # O(L*s + R*M + e log n) total
    blocks = find_taskgraph_blocks(plan)  # O(L) scan
    if not blocks:  # O(1)
        raise PlanError("no '%% taskgraph' block found in plan")  # O(1)
    deps: dict[str, set[str]] = {}  # O(1)
    mentioned: list[str] = []  # O(1)
    skip = ("flowchart", "graph", "subgraph", "end", "direction", "classdef", "style", "class", "click", "linkstyle")  # O(1)
    for block, j in blocks:  # O(blocks) iterations
        for raw in block.content[j + 1:]:  # O(G) iterations
            ln = raw.strip()  # O(s)
            if not ln or ln.startswith("%%"):  # O(1)
                continue  # O(1)
            if ln.split()[0].lower() in skip:  # O(s)
                continue  # O(1)
            parts = re.split(r"\s*-->\s*(?:\|[^|]*\|\s*)?", ln)  # O(s)
            groups: list[list[str]] = []  # O(1)
            for part in parts:  # O(parts) iterations
                ids = [_node_token(p) for p in part.split("&") if p.strip()]  # O(s)
                groups.append(ids)  # O(1)
            for ids in groups:  # O(parts) iterations
                for tid in ids:  # O(ids) iterations
                    if not TASK_ID_RE.match(tid):  # O(s)
                        raise PlanError(f"unknown task id {tid!r} in taskgraph")  # O(1)
                    deps.setdefault(tid, set())  # O(1)
                    if tid not in mentioned:  # O(M) x in list scan; hotspot
                        mentioned.append(tid)  # O(1)
            for left, right in zip(groups, groups[1:]):  # O(parts) iterations
                for b_ in right:  # O(right) iterations
                    for a_ in left:  # O(left) iterations; O(1) per edge
                        deps[b_].add(a_)  # O(1)
    known = set(plan.by_id)  # O(n)
    if known:  # O(1)
        for tid in mentioned:  # O(M) iterations
            if tid not in known:  # O(1)
                raise PlanError(f"unknown task id {tid!r} in taskgraph (no such task in plan)")  # O(1)
    order = [t.id for t in plan.tasks] + [t for t in mentioned if t not in known]  # O(n+M)
    graph: dict[str, list[str]] = {}  # O(1)
    for tid in order:  # O(n) iterations
        graph[tid] = sorted(deps.get(tid, set()), key=nkey)  # O(d log d)
    cycle = find_cycle(graph)  # O(n+e)
    if cycle:  # O(1)
        raise PlanError("cycle in taskgraph: " + " → ".join(cycle))  # O(n)
    return graph  # O(1)


HARD_LABEL = re.compile(r"^\|\s*hard\s*\|$", re.I)  # O(1)


def hard_edges(plan: Plan) -> set[tuple[str, str]]:  # O(L*s) total
    """Edges prune must keep: `A -->|hard| B` in the taskgraph, or a `%% hard: A->B, C->D` line in it; with the header line
    `**Edges:** hard (<why>)` every edge of the taskgraph."""
    out: set[tuple[str, str]] = set()  # O(1)
    if plan.header_edges_hard():  # O(C)
        try:  # O(1)
            out.update((d, tid) for tid, ds in parse_taskgraph(plan).items() for d in ds)  # O(L*s + e)
        except PlanError:  # O(1)
            pass  # O(1)
    for block, j in find_taskgraph_blocks(plan):  # O(blocks) iterations
        for raw in block.content[j + 1:]:  # O(G) iterations
            ln = raw.strip()  # O(s)
            m = re.match(r"%%\s*hard\s*:\s*(.*)$", ln, re.I)  # O(s)
            if m:  # O(1)
                out.update(re.findall(r"([A-Za-z_][\w\-]*)\s*-+>\s*([A-Za-z_][\w\-]*)", m.group(1)))  # O(s)
                continue  # O(1)
            if "-->" not in ln or ln.startswith("%%"):  # O(1)
                continue  # O(1)
            tokens = re.split(r"\s*-->\s*(\|[^|]*\|)?\s*", ln)  # [part, label, part, label, ...] | O(s)
            groups = [[_node_token(p) for p in part.split("&") if p.strip()] for part in tokens[::2]]  # O(s)
            for i, label in enumerate(tokens[1::2]):  # O(parts) iterations
                if label and HARD_LABEL.match(label):  # O(1)
                    out.update((a, b) for a in groups[i] for b in groups[i + 1])  # O(left*right)
    return out  # O(1)


def find_cycle(graph: dict[str, list[str]]) -> list[str] | None:  # O(n+e) total
    state: dict[str, int] = {}  # O(1)
    stack: list[str] = []  # O(1)

    def visit(n: str) -> list[str] | None:  # O(deg) + recursion
        state[n] = 1  # O(1)
        stack.append(n)  # O(1)
        for d in graph.get(n, []):  # O(deg) iterations
            if state.get(d, 0) == 1:  # O(1)
                return stack[stack.index(d):] + [d]  # O(n) once, only on cycle found
            if state.get(d, 0) == 0:  # O(1)
                r = visit(d)  # O(1)
                if r:  # O(1)
                    return r  # O(1)
        stack.pop()  # O(1)
        state[n] = 2  # O(1)
        return None  # O(1)

    for n in graph:  # O(n) iterations
        if state.get(n, 0) == 0:  # O(1)
            r = visit(n)  # O(1)
            if r:  # O(1)
                return list(reversed(r))  # O(n) once
    return None  # O(1)


def ancestors(graph: dict[str, list[str]]) -> dict[str, set[str]]:  # O(e*n) time, O(n^2) space
    memo: dict[str, set[str]] = {}  # O(1)

    def anc(n: str) -> set[str]:  # O(deg*n) per call
        if n in memo:  # O(1)
            return memo[n]  # O(1)
        memo[n] = set()  # O(1)
        s: set[str] = set()  # O(1)
        for d in graph.get(n, []):  # O(deg) iterations
            s.add(d)  # O(1)
            s |= anc(d)  # O(n) set union
        memo[n] = s  # O(1)
        return s  # O(1)

    for n in graph:  # O(n) iterations
        anc(n)  # O(1)
    return memo  # O(1)


def seams_of(graph: dict[str, list[str]], plan: Plan | None = None) -> list[str]:  # O(n+e) | with a plan, an edge whose task owns no file is no seam (#594)
    def files(tid: str) -> bool:  # O(k*s*A) | an id outside the plan keeps the edge
        t = plan.by_id.get(tid) if plan is not None else None  # O(1)
        return t is None or any(o.lower() != "none" for o in t.written_owns)  # O(k*s*A)

    out = []  # O(1)
    for t in graph:  # O(n) iterations
        for d in graph[t]:  # O(deg) iterations
            if plan is None or (files(d) and files(t)):  # O(k*s*A)
                out.append(f"{d}↔{t}")  # O(1) per edge
    return out  # O(n+e)


# --------------------------------------------------------------------------
# Predictor glue and scheduling
# --------------------------------------------------------------------------

def _predict() -> ModuleType:  # O(1)
    if str(SCRIPT_DIR) not in sys.path:  # O(1)
        sys.path.insert(0, str(SCRIPT_DIR))  # O(1)
    import predict  # noqa: WPS433 (lazy: predict imports this module) | O(1) import (cached after first)
    return predict  # O(1)


EXTRA_PARTS = (("slow_min", "slow tests"), ("suite", "existing tests"), ("review", "review rounds"))  # #1121: extra_min's parts, in NOTE order | O(1)


def extra_parts(p: dict[str, Any]) -> list[str]:  # O(1)
    """The names of the parts of a prediction's extra_min that are present (slow tests, existing tests, review rounds)."""
    return [name for key, name in EXTRA_PARTS if p.get(key)]  # O(1)


def effective_times(plan: Plan, graph: dict[str, list[str]], args: argparse.Namespace, extra: dict[str, Any] | None = None, parts: dict[str, Any] | None = None) -> tuple[dict[str, float], dict[str, str]]:  # O(n*p) total + config I/O
    """Per-task minutes. Features present: the predictor's value wins. A stated `Est. time` is used only
    for a task with no features, or for every task with --stated. Given `extra`, it gets each predicted task's
    suite, review and slow-test minutes (the `extra_min` key, #787, #1121), which SIZE leaves out. Given `parts`,
    it gets each task's names of those parts present (extra_parts)."""
    predict = _predict()  # O(1)
    models = predict.load_models(getattr(args, "models", None))  # O(config size) file I/O
    coef = predict.load_coef(getattr(args, "coef", None))  # O(config size) file I/O
    force_stated = bool(getattr(args, "stated", False))  # O(1)
    times: dict[str, float] = {}  # O(1)
    source: dict[str, str] = {}  # O(1)
    for tid in graph:  # O(n) iterations
        task = plan.by_id.get(tid) or Task(id=tid, synthetic=True)  # O(1)
        stated = task.stated_time if (force_stated or not task.has_features) else None  # O(k*s)
        if stated is not None:  # O(1)
            times[tid], source[tid] = float(stated), "stated"  # O(1)
        else:  # O(1)
            p = predict.predict_task(task, models, coef, plan=plan)  # O(p)
            times[tid], source[tid] = p["est_time_min"], p["source"]  # O(1)
            if extra is not None:  # O(1)
                extra[tid] = p.get("extra_min", 0.0)  # O(1)
            if parts is not None:  # O(1)
                parts[tid] = extra_parts(p)  # O(1)
    return times, source  # O(1)


def effective_context(task: Task, models: dict[str, Any], coef: dict[str, Any], force_stated: bool = False) -> tuple[int | None, str]:  # O(k*s + p)
    """Per-task context tokens. Features present: the predictor's value wins, as for Est. time. A stated
    `Est. context` is used only for a task with no features, or with --stated. (None, "none") if neither."""
    predict = _predict()  # O(1)
    stated = task.stated_context  # O(k*s)
    if stated is not None and (force_stated or not task.has_features):  # O(k*s)
        return stated, "stated"  # O(1)
    if task.has_features:  # O(k*s)
        est: int | None = predict.predict_task(task, models, coef)["est_context"]  # O(p)
        return est, "predicted"  # O(p)
    return None, "none"  # O(1)


def simulate(times: dict[str, float], graph: dict[str, list[str]], cap: int) -> dict[str, Any]:  # O(n*(n+e) + n*c) total
    order = {t: i for i, t in enumerate(sorted(graph, key=nkey))}  # O(n log n)
    done: dict[str, float] = {}  # O(1)
    start: dict[str, float] = {}  # O(1)
    lane: dict[str, int] = {}  # O(1)
    running: list[tuple[float, int, str, int]] = []  # O(1)
    free = list(range(1, max(1, cap) + 1))  # O(c)
    remaining = set(graph)  # O(n)
    now = 0.0  # O(1)
    while remaining or running:  # O(n) iterations
        ready = [t for t in remaining if all(d in done for d in graph[t])]  # O(n+e) per iteration
        ready.sort(key=lambda t: (-times[t], order[t]))  # O(r log r)
        while ready and free:  # O(started) iterations
            t = ready.pop(0)  # O(r) list.pop(0)
            ln = min(free)  # O(c) min
            free.remove(ln)  # O(c) list.remove
            start[t], lane[t] = now, ln  # O(1)
            running.append((now + times[t], order[t], t, ln))  # O(1)
            remaining.discard(t)  # O(1)
        if not running:  # O(1)
            break  # O(1)
        running.sort()  # O(c log c)
        now = running[0][0]  # O(1)
        while running and running[0][0] <= now + 1e-12:  # O(finished) iterations
            end, _, t, ln = running.pop(0)  # O(c) list.pop(0)
            done[t] = end  # O(1)
            free.append(ln)  # O(1)
    events = []  # O(1)
    for t in start:  # O(n) iterations
        if times[t] > 0:  # O(1)
            events.append((start[t], 1))  # O(1)
            events.append((done[t], -1))  # O(1)
    events.sort(key=lambda e: (e[0], e[1]))  # O(n log n)
    width = peak = 0  # O(1)
    for _, d in events:  # O(n) iterations
        width += d  # O(1)
        peak = max(peak, width)  # O(1)
    # critical path on the dependency graph (unlimited lanes)
    ef: dict[str, float] = {}  # O(1)
    pred: dict[str, str | None] = {}  # O(1)
    anc_all = ancestors(graph)  # O(e*n) ancestors only to order by depth
    for t in sorted(graph, key=lambda x: (len(anc_all[x]), nkey(x))):  # O(n) iterations; sort O(n log n)
        best, bp = 0.0, None  # O(1)
        for d in sorted(graph[t], key=nkey):  # O(d) iterations; sorted O(d log d)
            if ef[d] > best + 1e-12:  # O(1)
                best, bp = ef[d], d  # O(1)
        ef[t] = best + times[t]  # O(1)
        pred[t] = bp  # O(1)
    if ef:  # O(1)
        endt = max(sorted(ef, key=nkey), key=lambda x: ef[x])  # O(n log n) sort + max
        path = [endt]  # O(1)
        up = pred[endt]  # O(1)
        while up:  # O(path) iterations
            path.append(up)  # O(1)
            up = pred[up]  # O(1)
        path.reverse()  # O(path)
        cp_len = ef[endt]  # O(1)
    else:  # O(1)
        path, cp_len = [], 0.0  # O(1)
    return {  # O(1)
        "start": start, "end": done, "lane": lane,  # O(1)
        "build_min": max(done.values()) if done else 0.0,  # O(n)
        "peak_width": peak,  # O(1)
        "critical_path": path,  # O(1)
        "critical_path_min": cp_len,  # O(1)
    }  # O(1)


def schedule_report(plan: Plan, args: argparse.Namespace) -> dict[str, Any]:  # O(n*(n+e) + n*p) total
    graph = parse_taskgraph(plan)  # O(L*s + R*M + e log n)
    drafts = draft_ids(plan)  # O(n*k*s) draft tasks are not scheduled
    graph = {t: [d for d in deps if d not in drafts] for t, deps in graph.items() if t not in drafts}  # O(n+e)
    times, source = effective_times(plan, graph, args)  # O(n*p)
    cap = args.cap  # O(1)
    sim = simulate(times, graph, cap)  # O(n*(n+e))
    predict = _predict()  # O(1)
    coef = predict.load_coef(getattr(args, "coef", None))  # O(config size) file I/O
    tail = args.tail_min if getattr(args, "tail_min", None) is not None else float(coef.get("schedule", {}).get("tail_min", 3.5))  # O(1)
    target = args.target_min if getattr(args, "target_min", None) is not None else plan.header_target()  # O(C)
    fr = predict.final_review(coef)  # O(1)
    total = sim["build_min"] + tail + fr["min"]  # O(1)
    sim.update({  # O(n) dict update
        "graph": graph, "times": times, "source": source, "tail_min": tail,  # O(1)
        "final_review_min": fr["min"],  # O(1)
        "total_min": total, "target_min": target,  # O(1)
        "target_met": None if target is None else total <= target + 1e-9,  # O(1)
        "cap": cap,  # O(1)
    })  # O(1)
    return sim  # O(1)


def summary_line(rep: dict[str, Any]) -> str:  # O(path)
    path = " → ".join(rep["critical_path"]) or "-"  # O(path)
    line = (f"critical path: {path} ({rep['critical_path_min']:.1f} min) · peak width {rep['peak_width']} · "  # O(path)
            f"predicted build {rep['build_min']:.1f} min · predicted total ≈ {rep['total_min']:.1f} min")  # O(1)
    if rep["target_min"] is not None:  # O(1)
        line += " (target ✓)" if rep["target_met"] else f" (target ✗ {rep['target_min']:.1f})"  # O(1)
    return line  # O(1)


def gantt_block(plan: Plan, rep: dict[str, Any]) -> list[str]:  # O(n log n + n*s) total
    lines = ["```mermaid", "%% schedule", "gantt", "  title Predicted schedule (mm:ss)",  # O(1)
             "  dateFormat X", "  axisFormat %M:%S"]  # O(1)
    by_lane: dict[int, list[str]] = {}  # O(1)
    for t in sorted(rep["start"], key=lambda x: (rep["lane"][x], rep["start"][x], nkey(x))):  # O(n log n)
        by_lane.setdefault(rep["lane"][t], []).append(t)  # O(1)
    for ln in sorted(by_lane):  # O(lanes log lanes)
        lines.append(f"  section lane {ln}")  # O(1)
        for t in by_lane[ln]:  # O(n) total
            task = plan.by_id.get(t)  # O(1)
            title = re.sub(r"[:;#,\[\]{}]", " ", task.title if task else "")  # O(s)
            label = re.sub(r"\s+", " ", f"{t} {title}").strip()[:40].rstrip()  # O(s)
            s = int(round(rep["start"][t] * 60))  # O(1)
            d = max(1, int(round(rep["times"][t] * 60)))  # O(1)
            lines.append(f"  {label} :{t.lower()}, {s}, {d}s")  # O(1)
    lines.append("```")  # O(1)
    return lines  # O(1)


def insert_schedule(plan: Plan, rep: dict[str, Any]) -> None:  # O(L+C+n log n) total + file I/O
    new = gantt_block(plan, rep) + ["", summary_line(rep)]  # O(n log n)
    old = None  # O(1)
    for b in plan.mermaid_blocks():  # O(b) iterations
        if any(re.match(r"^\s*%%\s*schedule\b", ln) for ln in b.content):  # O(block lines*s)
            old = b  # O(1)
            break  # O(1)
    if old is not None:  # O(1)
        s, e = old.start, old.end + 1  # O(1)
        k = e  # O(1)
        while k < len(plan.lines) and not plan.lines[k].strip():  # O(blank lines) iterations
            k += 1  # O(1)
        if k < len(plan.lines) and plan.lines[k].startswith("critical path:"):  # O(1)
            e = k + 1  # O(1)
        plan.lines[s:e] = new  # O(L) slice assign
    else:  # O(1)
        blocks = find_taskgraph_blocks(plan)  # O(L)
        if not blocks:  # O(1)
            raise PlanError("no '%% taskgraph' block found in plan")  # O(1)
        at = blocks[-1][0].end + 1  # O(1)
        plan.lines[at:at] = [""] + new  # O(L) list insert
    if plan.path is None:  # O(1)
        return  # O(1)
    plan.path.write_bytes(plan.to_text().encode("utf-8"))  # O(C) encode + file write I/O


# --------------------------------------------------------------------------
# Signatures and stubs
# --------------------------------------------------------------------------

# A trailing "(T4)" / "(T4, T5)" / "(T14, names only)" names the producer; the note after the ids is ignored.
REF_TAIL = rf"\s+\(({TASK_ID}(?:\s*[,/]\s*{TASK_ID})*)(?:\s*[,;:]\s*[^()]*)?\)\s*$"  # O(1)


NOTE_PREV_END = ("->", "=>", ",", "|", "&", ":", "=", "(", "[", "{", "<")  # a return type continues after these | O(1)


def paren_ends_body(t: str, i: int) -> bool:  # does the "(" at t[i] close with the last non-space character of t? | O(s)
    depth, quote, esc = 0, "", False  # O(1)
    for j in range(i, len(t)):  # O(s) iterations
        if quote:  # inside "..." or '...' | O(1)
            if esc:  # O(1)
                esc = False  # O(1)
            elif t[j] == "\\":  # O(1)
                esc = True  # O(1)
            elif t[j] == quote:  # O(1)
                quote = ""  # O(1)
        elif t[j] in "\"'":  # O(1)
            quote = t[j]  # O(1)
        elif t[j] in "([{":  # O(1)
            depth += 1  # O(1)
        elif t[j] in ")]}":  # O(1)
            depth -= 1  # O(1)
            if depth == 0:  # O(1)
                return t[j] == ")" and not t[j + 1:].strip()  # O(s)
    return False  # O(1)


def return_note_start(t: str) -> int:  # index of the first top-level note start in a return type, else len(t) | O(s^2) worst case, O(s) typical
    depth, cond, quote, esc = 0, 0, "", False  # cond counts the open `?` of conditional types | O(1)
    for i, ch in enumerate(t):  # O(s) iterations
        if quote:  # inside "..." or '...' | O(1)
            if esc:  # the character after a backslash never closes the quote | O(1)
                esc = False  # O(1)
            elif ch == "\\":  # O(1)
                esc = True  # O(1)
            elif ch == quote:  # O(1)
                quote = ""  # O(1)
            continue  # O(1)
        if ch in "\"'":  # O(1)
            quote = ch  # O(1)
        elif ch in "([{":  # O(1)
            if ch == "(" and depth == 0 and i > 0 and t[i - 1].isspace():  # O(1)
                before = t[:i].rstrip()  # O(s)
                if before and not before.endswith(NOTE_PREV_END) and paren_ends_body(t, i):  # O(s)
                    return i  # O(1)
            depth += 1  # O(1)
        elif ch in ")]}":  # O(1)
            depth -= 1  # O(1)
        elif ch == "?" and depth == 0 and 0 < i < len(t) - 1 and t[i - 1].isspace() and t[i + 1].isspace():  # a conditional type `A extends B ? C : D` | O(1)
            cond += 1  # O(1)
        elif ch == ":" and depth == 0 and (i + 1 == len(t) or t[i + 1].isspace()):  # O(1)
            if cond:  # O(1)
                cond -= 1  # O(1)
            else:  # O(1)
                return i  # O(1)
    return len(t)  # O(1)


def parse_signature(item: str) -> dict[str, Any] | None:  # O(s) total
    s = item.strip()  # O(s)
    tick = s.find("`", 1) if s.startswith("`") else -1  # O(s)
    if tick > 0 and not s[tick + 1:].lstrip().startswith("->"):  # a backticked signature: the rest is a note | O(s)
        s = s[1:tick].strip()  # O(s)
    elif tick > 0:  # `name(args)` -> `Ret` | O(1)
        s = s.replace("`", "").strip()  # O(s)
    else:  # O(1)
        s = strip_ticks(s)  # O(s)
    s = re.sub(REF_TAIL, "", s)  # O(s)
    m = re.match(r"^([A-Za-z_][\w.]*)\s*\(", s)  # O(1)
    if not m:  # O(1)
        return None  # O(1)
    depth, close = 0, None  # O(1)
    for i in range(m.end() - 1, len(s)):  # O(s) iterations
        if s[i] in "([{":  # O(1)
            depth += 1  # O(1)
        elif s[i] in ")]}":  # O(1)
            depth -= 1  # O(1)
            if depth == 0:  # O(1)
                close = i  # O(1)
                break  # O(1)
    if close is None:  # O(1)
        return None  # O(1)
    args = s[m.end():close].strip()  # O(s)
    tail = s[close + 1:]  # O(s)
    if tail.lstrip().startswith("`"):  # the closing backtick of a span whose opening one was stripped | O(s)
        tail = tail.lstrip()[1:]  # O(s)
    rest = tail.strip()  # O(1)
    ret = None  # O(1)
    kept = s[:close + 1]  # the signature text, without a note | O(1)
    if rest.startswith("->"):  # O(1)
        off = len(tail) - len(tail.lstrip()) + 2  # O(1)
        body = tail[off:]  # O(s)
        skip = len(body) - len(body.lstrip()) + 1 if body.lstrip().startswith("`") else 0  # a backtick opening the return type | O(s)
        inner = body[skip:]  # O(s)
        cut = min(return_note_start(inner), inner.find("`") if "`" in inner else len(inner))  # the next backtick or the note, whichever is first | O(s)
        ret = strip_ticks(inner[:cut]).rstrip(".;,").strip() or None  # O(s)
        kept = (kept + tail[:off + skip + cut]).replace("`", "")  # O(s)
    segs = m.group(1).split(".")  # O(s)
    member = segs[-1]  # O(1)
    cls, mod = None, segs[:-1]  # O(1)
    if len(segs) >= 2 and segs[-2][:1].isupper():  # O(1)
        cls, mod = segs[-2], segs[:-2]  # O(1)
    elif member[:1].isupper():  # O(1)
        cls, member, mod = member, "__init__", segs[:-1]  # O(1)
    return {"name": m.group(1), "args": args, "ret": ret, "module": mod, "cls": cls, "member": member, "item": kept.rstrip()}  # O(1)


def param_names(args: str) -> list[str]:  # O(s) total
    names: list[str] = []  # O(1)
    for p in split_top_level(args):  # O(params) iterations
        p = p.strip()  # O(s)
        if p in ("/", "*"):  # O(1)
            continue  # O(1)
        p = p.lstrip("*")  # O(s)
        names.append(re.split(r"[:=\s]", p, maxsplit=1)[0])  # O(s)
    return names  # O(1)


def resolve_module(prefix: list[str], owned: list[str]) -> tuple[str | None, str | None]:  # O(o*s) total
    """Return (relative path, warning)."""  # O(1)
    if not prefix:  # O(1)
        if len(owned) == 1:  # O(1)
            return owned[0], None  # O(1)
        non_init = [o for o in owned if not o.endswith("__init__.py")]  # O(o*s)
        if len(non_init) == 1:  # O(1)
            return non_init[0], None  # O(1)
        return None, "cannot tell which owned file holds it (name a module in the Produces line)"  # O(1)
    p = "/".join(prefix)  # O(1)
    cands = [o for o in owned if o[:-3] == p or o[:-3].endswith("/" + p)]  # O(o*s)
    if len(cands) == 1:  # O(1)
        return cands[0], None  # O(1)
    stem = prefix[-1]  # O(1)
    cands = [o for o in owned if o.rsplit("/", 1)[-1][:-3] == stem]  # O(o*s)
    if len(cands) == 1:  # O(1)
        return cands[0], None  # O(1)
    return p + ".py", f"module {'.'.join(prefix)!r} is not in the task's Owns; using {p}.py"  # O(s)


def _doc(text: str, indent: str) -> str:  # O(s)
    text = text.replace("\\", "\\\\").replace('"""', "'''")  # O(s)
    return f'{indent}"""{text}"""'  # O(s)


def _def_source(sig: dict[str, Any], indent: str, tid: str, contract: str, is_method: bool) -> str:  # O(s) total
    args = sig["args"]  # O(1)
    if is_method:  # O(1)
        first = param_names(args)[:1]  # O(s)
        if not first or first[0] not in ("self", "cls"):  # O(1)
            args = "self" + (", " + args if args else "")  # O(s)
    ret = f" -> {sig['ret']}" if sig["ret"] else ""  # O(1)
    doc = f"Contract: {contract}" if contract else f"Contract: see plan task {tid}."  # O(1)
    body = f'{indent}def {sig["member"]}({args}){ret}:\n{_doc(doc, indent + "    ")}\n{indent}    raise NotImplementedError("{tid}")\n'  # O(s)
    return body  # O(1)


def build_stub_defs(task: Task, warnings: list[str]) -> list[tuple[str, dict[str, Any]]]:  # O(q*(k*s + s)) total
    """Yield (relative path, sig, source-for-def, contract) for each Produces signature."""  # O(1)
    out = []  # O(1)
    for item in task.produces:  # O(q) iterations
        sig = parse_signature(item)  # O(s)
        if sig is None:  # O(1)
            continue  # O(1)
        path, warn = resolve_module(sig["module"], task.owned_sources)  # O(k*s*A + o*s) owned_sources recomputed per item
        if warn:  # O(1)
            warnings.append(f"{task.id}: {sig['name']}: {warn}")  # O(1)
        if path is None:  # O(1)
            continue  # O(1)
        for attempt in (sig, dict(sig, ret=None)):  # O(1) iterations (2 attempts)
            try:  # O(1)
                compile("from __future__ import annotations\n" + _def_source(attempt, "", task.id, "", False), "<stub>", "exec")  # O(s) compile
                sig = attempt  # O(1)
                break  # O(1)
            except SyntaxError:  # O(1)
                sig = None  # O(1)
        if sig is None:  # O(1)
            warnings.append(f"{task.id}: cannot parse signature {item!r}; skipped")  # O(s)
            continue  # O(1)
        out.append((path, sig))  # O(1)
    return out  # O(1)


def render_module(path: str, entries: list[tuple[Task, dict[str, Any]]], warnings: list[str]) -> str:  # O(E*s) total
    funcs: list[tuple[Task, dict[str, Any]]] = []  # O(1)
    classes: dict[str, list[tuple[Task, dict[str, Any]]]] = {}  # O(1)
    seen = set()  # O(1)
    for task, sig in entries:  # O(E) iterations
        key = (sig["cls"], sig["member"])  # O(1)
        if key in seen:  # O(1)
            warnings.append(f"{path}: duplicate Produces for {sig['name']} ({task.id}); kept the first")  # O(1)
            continue  # O(1)
        seen.add(key)  # O(1)
        if sig["cls"]:  # O(1)
            classes.setdefault(sig["cls"], []).append((task, sig))  # O(1)
        else:  # O(1)
            funcs.append((task, sig))  # O(1)
    names = [s["member"] for _, s in funcs] + list(classes)  # O(E)
    out = ['"""Generated interface stubs (plan_tools.py stubs). The stub is the contract:',  # O(E)
           'do not change a signature without a coordinator ruling."""',  # O(1)
           "from __future__ import annotations", "",  # O(1)
           "__all__ = [" + ", ".join(json.dumps(n) for n in names) + "]", ""]  # O(E) json.dumps per name
    for task, sig in funcs:  # O(funcs) iterations
        out.append("")  # O(1)
        out.append(_def_source(sig, "", task.id, task.contract_text, False).rstrip("\n"))  # O(s)
        out.append("")  # O(1)
    for cname, items in classes.items():  # O(classes) iterations
        first = items[0][0]  # O(1)
        doc = f"Contract: {first.contract_text}" if first.contract_text else f"Contract: see plan task {first.id}."  # O(1)
        out.append("")  # O(1)
        out.append(f"class {cname}:")  # O(1)
        out.append(_doc(doc, "    "))  # O(1)
        for task, sig in items:  # O(members) iterations
            out.append("")  # O(1)
            out.append(_def_source(sig, "    ", task.id, task.contract_text, True).rstrip("\n"))  # O(s)
        out.append("")  # O(1)
    return "\n".join(out).rstrip("\n") + "\n"  # O(output size)


def import_check(path: Path) -> str | None:  # O(module size) + exec
    name = f"_stubcheck_{abs(hash(str(path)))}"  # O(s)
    try:  # O(1)
        spec = importlib.util.spec_from_file_location(name, path)  # O(1) stat I/O
        assert spec is not None and spec.loader is not None  # a .py path always has a loader | O(1)
        mod = importlib.util.module_from_spec(spec)  # O(1)
        spec.loader.exec_module(mod)  # O(module size) exec
    except Exception as exc:  # noqa: BLE001 | O(1)
        return f"{type(exc).__name__}: {exc}"  # O(1)
    finally:  # O(1)
        sys.modules.pop(name, None)  # O(1)
    return None  # O(1)


def draft_ids(plan: Plan) -> set[str]:  # O(n*k*s)
    return {t.id for t in plan.tasks if t.status == "draft"}  # O(n*k*s)


def cmd_stubs(args: argparse.Namespace) -> int:  # O(C+L + E*s) total + file I/O
    plan = Plan.load(args.plan)  # O(C+L) + file read
    root = Path(args.root)  # O(1)
    warnings: list[str] = []  # O(1)
    per_file: dict[str, list[tuple[Task, dict[str, Any]]]] = {}  # O(1)
    drafts = draft_ids(plan)  # O(n*k*s)
    for task in plan.tasks:  # O(n) iterations
        if task.id in drafts:  # O(1) draft tasks get no stubs
            continue  # O(1)
        for path, sig in build_stub_defs(task, warnings):  # O(q*k*s)
            per_file.setdefault(path, []).append((task, sig))  # O(1)
    rc = 0  # O(1)
    for rel in sorted(per_file):  # O(f) iterations; sorted O(f log f)
        target = root / rel  # O(1)
        if target.exists():  # O(1) stat I/O
            print(f"skipped {rel} (exists)")  # O(1)
            continue  # O(1)
        src = render_module(rel, per_file[rel], warnings)  # O(E*s)
        if args.dry_run:  # O(1)
            print(f"would write {rel}")  # O(1)
            continue  # O(1)
        target.parent.mkdir(parents=True, exist_ok=True)  # O(1) mkdir I/O
        target.write_text(src, encoding="utf-8", newline="\n")  # O(size) file write I/O
        print(f"wrote {rel}")  # O(1)
        err = import_check(target)  # O(module size) exec
        if err:  # O(1)
            print(f"import check failed for {rel}: {err}", file=sys.stderr)  # O(1)
            rc = 1  # O(1)
    for w in warnings:  # O(w) iterations
        print(f"warning: {w}", file=sys.stderr)  # O(1)
    if not per_file:  # O(1)
        print("no stubbable Produces lines found")  # O(1)
    return rc  # O(1)


# --------------------------------------------------------------------------
# taskgraph
# --------------------------------------------------------------------------

def mergeable_tasks(plan: Plan, graph: dict[str, list[str]], times: dict[str, float], args: argparse.Namespace) -> list[dict[str, Any]]:  # O(n*p + e*n + n*(n+e) + n^2*k*s) total
    predict = _predict()  # O(1)
    models = predict.load_models(getattr(args, "models", None))  # O(config size) file I/O
    coef = predict.load_coef(getattr(args, "coef", None))  # O(config size) file I/O
    ctx: dict[str, int | None] = {}  # O(1)
    known_time: dict[str, float | None] = {}  # O(1)
    for tid in graph:  # O(n) iterations
        task = plan.by_id.get(tid)  # O(1)
        if task is None:  # O(1)
            ctx[tid], known_time[tid] = None, None  # O(1)
            continue  # O(1)
        ctx[tid], _ = effective_context(task, models, coef, bool(getattr(args, "stated", False)))  # O(k*s + p)
        known_time[tid] = times.get(tid)  # O(1)
    anc = ancestors(graph)  # O(e*n)
    cp = set(simulate(times, graph, 1000)["critical_path"])  # O(n*(n+e)) full simulation just for critical path
    res = []  # O(1)
    for tid in graph:  # O(n) iterations
        reasons = []  # O(1)
        c, tm = ctx[tid], known_time[tid]  # O(1)
        if c is not None and c - IMPLEMENTER_PREFIX < MERGE_MIN_VARIABLE:  # O(1)
            reasons.append(f"variable context {(c - IMPLEMENTER_PREFIX) / 1000:.0f}k < {MERGE_MIN_VARIABLE // 1000}k")  # O(1)
        if tm is not None and tm < MERGE_MIN_MINUTES:  # O(1)
            reasons.append(f"predicted {tm:.1f} min < {MERGE_MIN_MINUTES:.0f} min")  # O(1)
        if not reasons:  # O(1)
            continue  # O(1)
        task = plan.by_id[tid]  # O(1)
        my_dirs = {o.rsplit("/", 1)[0] for o in task.owns if "/" in o}  # O(k*s*A)
        cands = []  # O(1)
        for other in graph:  # O(n) iterations; n^2 pairs total
            if other == tid:  # O(1)
                continue  # O(1)
            adjacent = other in graph[tid] or tid in graph[other]  # O(d) two list scans
            ot = plan.by_id.get(other)  # O(1)
            same_pkg = bool(ot and my_dirs & {o.rsplit("/", 1)[0] for o in ot.owns if "/" in o})  # O(k*s*A) re-parses other.owns per pair; hotspot
            if not (adjacent or same_pkg):  # O(1)
                continue  # O(1)
            independent = other not in anc[tid] and tid not in anc[other]  # O(1)
            if independent and tid in cp and other in cp:  # O(1)
                continue  # O(1)
            merged = (c or IMPLEMENTER_PREFIX) + max(0, (ctx[other] or IMPLEMENTER_PREFIX) - IMPLEMENTER_PREFIX)  # O(1)
            if merged > CTX_CEILING:  # O(1)
                continue  # O(1)
            cands.append((0 if adjacent else 1, merged, nkey(other), other))  # O(1)
        cands.sort()  # O(n log n)
        res.append({"task": tid, "reasons": reasons, "merge_with": cands[0][3] if cands else None})  # O(1)
    return res  # O(1)


def cmd_taskgraph(args: argparse.Namespace) -> int:  # O(C+L + parse + n*p + merge) total
    plan = Plan.load(args.plan)  # O(C+L)
    graph = parse_taskgraph(plan)  # O(L*s + R*M + e log n)
    seams = seams_of(graph, plan)  # O(n+e)
    times, _ = effective_times(plan, graph, args)  # O(n*p)
    merges = mergeable_tasks(plan, graph, times, args)  # O(n^2*k*s)
    status = {tid: (plan.by_id[tid].status if tid in plan.by_id else "approved") for tid in graph}  # O(n*k*s)
    kinds = {tid: (plan.by_id[tid].explicit_features.get("kind", "design") if tid in plan.by_id else "design")  # O(n*k*s)
             for tid in graph}  # O(n)
    if args.format == "full":  # O(1)
        print(json.dumps({"graph": graph, "seams": seams, "mergeable": merges, "status": status, "kind": kinds},  # O(n+e) output
                         ensure_ascii=False, indent=2))  # O(1)
    else:  # O(1)
        print(json.dumps(graph, ensure_ascii=False, indent=2))  # O(n+e) output
        for s in seams:  # O(e) iterations
            print(f"seam {s}", file=sys.stderr)  # O(1)
        for tid, st in status.items():  # O(n) iterations
            if st == "draft":  # O(1)
                print(f"status {tid} draft", file=sys.stderr)  # O(1)
        for m in merges:  # O(n) iterations
            to = f"merge with {m['merge_with']}" if m["merge_with"] else "no safe merge partner"  # O(1)
            print(f"warning: mergeable {m['task']} ({'; '.join(m['reasons'])}); {to}", file=sys.stderr)  # O(1)
    return 0  # O(1)


# --------------------------------------------------------------------------
# schedule
# --------------------------------------------------------------------------

def cmd_schedule(args: argparse.Namespace) -> int:  # O(C+L + schedule) total
    plan = Plan.load(args.plan)  # O(1)
    rep = schedule_report(plan, args)  # O(n*(n+e) + n*p)
    if args.insert:  # O(1)
        insert_schedule(plan, rep)  # O(L+C) + file write I/O
    if args.json:  # O(1)
        out = {k: rep[k] for k in ("critical_path", "critical_path_min", "peak_width", "build_min", "tail_min",  # O(1)
                                   "final_review_min", "total_min", "target_min", "target_met", "cap")}  # O(1)
        out["tasks"] = {t: {"min": round(rep["times"][t], 3), "start": round(rep["start"][t], 3),  # O(n)
                            "end": round(rep["end"][t], 3), "lane": rep["lane"][t], "source": rep["source"][t]}  # O(1)
                        for t in rep["times"]}  # O(1)
        import shape  # O(1)
        out["shape"] = shape.shape_line(plan, rep["graph"], rep)  # O(e*n*(n + e))
        print(json.dumps(out, ensure_ascii=False, indent=2))  # O(n) output
    else:  # O(1)
        print(summary_line(rep))  # O(path)
        try:  # advisory: chain length, width, removable edges, build with and without them | O(e*n*(n + e))
            import shape  # O(1)
            print(shape.shape_line(plan, rep["graph"], rep))  # O(e*n*(n + e))
        except Exception:  # noqa: BLE001 | O(1)
            pass  # O(1)
        for t in sorted(rep["start"], key=lambda x: (rep["start"][x], nkey(x))):  # O(n log n) sort; O(n) iterations
            print(f"  {t}: lane {rep['lane'][t]}, {rep['start'][t]:.1f} to {rep['end'][t]:.1f} min ({rep['source'][t]})")  # O(1)
        if args.insert:  # O(1)
            print(f"inserted schedule into {args.plan}")  # O(1)
    return 0  # O(1)


# --------------------------------------------------------------------------
# lint
# --------------------------------------------------------------------------

PLACEHOLDERS = [  # O(1)
    (r"(?-i:\bTBD\b)", "TBD"),  # O(1) whole uppercase word only
    (r"(?-i:\bTODO\b)", "TODO"),  # O(1) whole uppercase word only
    (r"handle edge cases", "'handle edge cases'"),  # O(1)
    (r"add (?:appropriate )?error handling", "'add error handling'"),  # O(1)
    (r"similar to task\s+\w+", "'similar to Task N'"),  # O(1)
    (r"tests? for the above", "'tests for the above'"),  # O(1)
    (r"\bfill in later\b|\bto be decided\b", "deferred detail"),  # O(1)
]  # O(1)
DIAGRAM_TYPES = ("flowchart", "graph", "sequencediagram", "statediagram", "statediagram-v2", "gantt", "classdiagram",  # O(1)
                 "erdiagram", "journey", "pie", "mindmap", "timeline", "gitgraph", "quadrantchart", "requirementdiagram")  # O(1)
SPEC_SKIP = {"overview", "introduction", "background", "goals", "non-goals", "glossary", "contents",  # O(1)
             "table of contents", "references", "open questions", "appendix", "summary", "status",
             "intent", "decisions", "validation", "out of scope", "out-of-scope", "acceptance", "open", "coverage"}  # O(1) sections no task builds (also as a prefix)


def check_diagram(block: FenceBlock) -> str | None:  # O(B) total, B = block chars
    lines = [ln for ln in block.content if ln.strip() and not ln.strip().startswith("%%")]  # O(B)
    if not lines:  # O(1)
        return "empty mermaid block"  # O(1)
    first = lines[0].strip().split()[0].lower()  # O(s)
    if first not in DIAGRAM_TYPES:  # O(1)
        return f"unknown diagram type {lines[0].strip().split()[0]!r}"  # O(1)
    if first in ("flowchart", "graph"):  # O(1)
        subs = sum(1 for ln in lines if ln.strip().lower().startswith("subgraph"))  # O(B)
        ends = sum(1 for ln in lines if ln.strip().lower() == "end")  # O(B)
        if subs != ends:  # O(1)
            return "unbalanced subgraph/end"  # O(1)
    body = "\n".join(lines)  # O(B)
    body = re.sub(r'"[^"\n]*"', "", body)  # O(B)
    body = re.sub(r"<[^>\n]*>", "", body)  # O(B)
    for o, c in (("[", "]"), ("{", "}")):  # O(1) iterations (2 pairs)
        if body.count(o) != body.count(c):  # O(B)
            return f"unbalanced {o}{c}"  # O(1)
    if first in ("flowchart", "graph") and body.count("(") != body.count(")"):  # O(B)
        return "unbalanced ()"  # O(1)
    return None  # O(1)


def sig_key(sig: dict[str, Any]) -> str:  # O(1)
    return f"{sig['cls']}.{sig['member']}" if sig["cls"] else str(sig["member"])  # O(1)


def review_focus_cases(plan: Plan) -> dict[str, set[str]]:  # O(L)
    """{package: {cases}} from the plan's Review Focus section lines `- <package>: deep, numeric, ...`."""
    out: dict[str, set[str]] = {}  # O(1)
    inside = False  # O(1)
    for i, ln in enumerate(plan.lines):  # O(L) iterations
        if plan.fenced[i]:  # O(1)
            continue  # O(1)
        if re.match(r"^#{1,6}\s", ln):  # O(s)
            inside = "review focus" in ln.lower()  # O(s)
            continue  # O(1)
        m = re.match(r"^\s*[-*]\s+`?([\w./-]+?)`?\s*:\s*(.+)$", ln) if inside else None  # O(s)
        if m:  # O(1)
            out.setdefault(m.group(1).lower(), set()).update(re.findall(r"[a-z]+", m.group(2).lower()))  # O(s)
    return out  # O(1)


def testcmd_doc_ext() -> tuple[str, ...]:  # O(1) testcmd imported lazily, as tests_issues does
    if str(SCRIPT_DIR) not in sys.path:  # O(1)
        sys.path.insert(0, str(SCRIPT_DIR))  # O(1)
    import testcmd  # lazy | O(1)
    return tuple(testcmd.DOC_EXT)  # O(1)


def testcmd_task_command(tests_field: str) -> str | None:  # O(s)
    if str(SCRIPT_DIR) not in sys.path:  # O(1)
        sys.path.insert(0, str(SCRIPT_DIR))  # O(1)
    import testcmd  # lazy | O(1)
    return testcmd.task_command(tests_field)  # O(s)


def not_mechanical_reasons(task: Task, focus: dict[str, set[str]]) -> list[str]:  # O(k*s + pkgs)
    feats = task.explicit_features  # O(k*s)
    why: list[str] = []  # O(1)
    if feats.get("loc", 0) > 150:  # O(1)
        why.append(f"LOC owned {feats['loc']} > 150")  # O(1)
    if feats.get("components", 0) > 2:  # O(1)
        why.append(f"Components {feats['components']} > 2")  # O(1)
    if feats.get("tests") == "slow":  # O(1)
        why.append("Tests: slow")  # O(1)
    parts = {seg.lower() for o in task.owns for seg in re.split(r"[/.]", o)}  # O(k*s*A)
    hard = sorted({c for pkg, cases in focus.items() if pkg in parts for c in cases}  # O(pkgs)
                  & {"deep", "numeric", "state", "protocol"})  # O(1)
    if hard:  # O(1)
        why.append(f"Review Focus has {', '.join(hard)}")  # O(1)
    txt = task.text  # O(1)
    named = (re.search(r"\btest_\w+", txt)  # O(len text)
             and re.search(r"==|\bassert\b|\bexpect|->|\breturns?\b", txt, re.I))  # O(len text)
    docs_cmd = False  # O(1)
    if task.owns and all(o.lower().endswith(testcmd_doc_ext()) for o in task.owns):  # O(k*s)
        docs_cmd = bool(testcmd_task_command(task.field_text("tests")))  # O(s)
    if not (re.search(r"test code", txt, re.I) or named or docs_cmd):  # O(len text)
        why.append("no test code or contract with exact inputs and outputs")  # O(1)
    return why  # O(1)


class Issue(str):  # O(1) a lint message that also records which tasks it is about
    """A str, so callers and tests that print or match messages are unaffected. `tasks` names the
    subject tasks structurally; `scope` is "task" (blocks those tasks) or "plan" (never blocks a
    stable task by itself); `chain` marks a flagged CHAIN, whose member tasks are unstable."""
    tasks: tuple[str, ...]
    scope: str
    chain: bool

    def __new__(cls, msg: str, tasks: Iterable[str] = (), scope: str = "task", chain: bool = False) -> Self:  # O(s)
        o = super().__new__(cls, msg)  # O(s)
        o.tasks, o.scope, o.chain = tuple(tasks), scope, chain  # O(t)
        return o  # O(1)


def pin_owners(plan: Plan, pins: list[str]) -> dict[str, list[str]]:  # O(n*p*o*s) pin path -> non-draft tasks whose Owns covers it, as dispatch matches
    if str(SCRIPT_DIR) not in sys.path:  # O(1)
        sys.path.insert(0, str(SCRIPT_DIR))  # O(1)
    import next_tasks  # lazy | O(1)
    tasks = [t for t in plan.tasks if t.status != "draft"]  # O(n*k*s)
    return {f: [t.id for t in tasks if next_tasks.owns_match(f, t.owns)] for f in pins}  # O(n*p*o*s)


def wait_ancestors(plan: Plan, graph: dict[str, list[str]]) -> dict[str, set[str]]:  # O(L*s + e*(q*s + n)) ancestors over the edges dispatch waits for
    hard = hard_edges(plan)  # O(L*s)
    w0_off = plan.header_wave0_off()  # no Wave 0 skeleton stubs the interface, so the consumer waits | O(C)

    def waits(d: str, tid: str) -> bool:  # O(q*s) dispatch may start tid beside d when d only hands it an interface
        if (d, tid) in hard or d not in plan.by_id or tid not in plan.by_id or w0_off or plan.by_id[d].repo:  # O(1)
            return True  # O(1)
        return not {sig_text(i) for i in plan.by_id[tid].consumes} & {sig_text(i) for i in plan.by_id[d].produces}  # O(q*s)

    return ancestors({tid: [d for d in deps if waits(d, tid)] for tid, deps in graph.items()})  # O(e*(q*s + n))


LOCK_MANIFESTS = ("package.json", "pyproject.toml", "Cargo.toml", "Package.swift", "go.mod", "Gemfile")  # O(1)


def lockfile_warnings(plan: Plan, graph: dict[str, list[str]]) -> list[str]:  # O(n*o + n^2 + e*(q*s + n)) #1619: a lockfile task that can run beside another task
    import wave0  # lazy (wave0 imports this module) | O(1)
    locks = {name for name, _ in wave0.LOCKFILES} | {"Cargo.lock", "Package.resolved", "go.sum", "poetry.lock", "Gemfile.lock"}  # O(1)
    live = [t for t in plan.tasks if t.status != "draft" and t.id in graph]  # O(n*k*s)
    if len(live) < 2:  # O(1)
        return []  # O(1)
    sure = wait_ancestors(plan, graph)  # O(e*(q*s + n))
    out: list[str] = []  # O(1)
    for t in live:  # O(n) iterations
        held = [o for o in t.owns if o.rsplit("/", 1)[-1] in locks]  # O(o)
        if not held:  # O(1)
            continue  # O(1)
        folders = {o.rpartition("/")[0] for o in held}  # O(o)
        files = [o for o in t.owns if o in held or (o.rsplit("/", 1)[-1] in LOCK_MANIFESTS and o.rpartition("/")[0] in folders)]  # O(o)
        beside = [u.id for u in live if u.id != t.id and t.id not in sure.get(u.id, set()) and u.id not in sure.get(t.id, set())]  # O(n)
        if beside:  # O(1)
            out.append(f"WARNING: LOCKFILE: {t.id} owns {', '.join(files)} and can run in parallel with {', '.join(beside)}; "  # O(o + n)
                       "a frozen-lockfile install in a parallel task fails while the manifest and the lockfile disagree: "
                       f"order {t.id} before or after every other task with taskgraph edges, and change the manifest and the lockfile in one step")
    return out  # O(1)


def pin_lint(plan: Plan, root: Path | None) -> list[Issue]:  # O(n*p*o*s + e*(n + q*s)) #1514: source changes wait for the task that writes the pin
    pins = plan.header_pin()  # O(C)
    if not pins:  # O(1)
        return []  # O(1)
    owned = pin_owners(plan, pins)  # O(n*p*o*s)
    import next_tasks  # pin_owners put SCRIPT_DIR on the path | O(1)
    import testcmd  # lazy | O(1)

    def is_pin(entry: str) -> bool:  # O(p*s) either way: the entry lies under a pin, or holds one
        return next_tasks.owns_match(entry, pins) or any(next_tasks.owns_match(f, [entry]) for f in pins)  # O(p*s)

    sources: dict[str, str] = {}  # task id -> the first source path in its Owns | O(1)
    for t in plan.tasks:  # O(n) iterations
        if t.status != "draft":  # O(k*s)
            src = next((o for o in t.owns if not is_pin(o) and not testcmd.is_test_path(o)), None)  # O(o*p*s)
            if src:  # O(1)
                sources[t.id] = src  # O(1)
    out = [Issue(f"PIN: {f} is a pin file but no task owns it and it does not exist", sources, "task" if sources else "plan")  # O(p*n)
           for f, ids in owned.items() if not ids and root is not None and not (root / f).exists()]  # O(p*d)
    owners = list(dict.fromkeys(i for ids in owned.values() for i in ids))  # O(p*n)
    if len(owners) > 1:  # O(1)
        out.append(Issue(f"PIN: pin files are owned by {', '.join(owners)}; one pin task owns them all", owners))  # O(n)
    if len(owners) != 1:  # O(1)
        return out  # O(1)
    pin = owners[0]  # O(1)
    if pin in sources:  # O(1)
        out.append(Issue(f"PIN: {pin} is the pin task but also changes {sources[pin]}; move that change into a task that depends on {pin}", [pin]))  # O(s)
    try:  # O(1)
        graph = parse_taskgraph(plan)  # O(L*s + e log n)
    except PlanError:  # lint_plan reports the taskgraph itself | O(1)
        return out  # O(1)
    reach = ancestors(graph)  # O(e*n)
    sure = wait_ancestors(plan, graph)  # O(e*(q*s + n))
    for tid in sources:  # O(n) iterations
        if tid == pin or pin in sure.get(tid, set()):  # O(1)
            continue  # O(1)
        why = (f"reaches the pin task {pin} only through edges dispatch may skip" if pin in reach.get(tid, set())  # O(1)
               else f"changes {sources[tid]} but does not depend on the pin task {pin}")  # O(s)
        out.append(Issue(f"PIN: {tid} {why}; add {pin} --> {tid} to the taskgraph", [tid]))  # O(s)
    return out  # O(1)


class PinReport(NamedTuple):  # O(1) the review packet's Pin section (#1514)
    lines: list[str]  # O(1) the section, heading first, a blank line last; [] without a `**Pin:**` line
    open: int  # O(1) pin files changed after the pin, missing, without a pin point, or a failed check
    ruled: int  # O(1) pin files with an open status cleared by a `Ruling: pin <file> - <why>` line
    files: int = 0  # O(1) pin files the plan names


PIN_HEAD = "## 0d. Pin (tests that hold the behaviour; a pin file changed after the pin without a ruling is a finding)"  # O(1)
PIN_COMMIT_RE = re.compile(r"^\s*(?:[-*+]\s*)?commit\s+(\S+)\s+([0-9a-f]{7,40})\b", re.M)  # O(1) ledger `- commit Tn <sha>`
PIN_START_RE = re.compile(r"^\s*(?:[-*+]\s*)?start\s+([0-9a-f]{7,40})\b", re.M)  # O(1) ledger `- start <sha>`
PIN_RULING_RE = re.compile(r"Ruling:\s*pin\s+`?([^\s`]+)`?\s+-\s+(.+?)\s*$", re.M)  # O(1) `Ruling: pin <file> - <why>`


class PinCheckError(Exception):  # O(1) a git call the pin check needs failed
    pass  # O(1)


def _pin_git(root: Path, *args: str) -> bytes:  # O(1) + 1 git spawn; stdout, or PinCheckError
    try:  # O(1)
        r = subprocess.run(["git", *args], cwd=root, capture_output=True, timeout=30)  # O(1) + git spawn
    except (OSError, subprocess.TimeoutExpired) as exc:  # O(1)
        raise PinCheckError(f"git {args[0]}: {exc.__class__.__name__}") from exc  # O(1)
    if r.returncode != 0:  # O(1)
        err = r.stderr.decode("utf-8", "replace").strip().splitlines()  # O(e)
        raise PinCheckError(f"git {' '.join(args[:3])} exited {r.returncode}{': ' + err[-1] if err else ''}")  # O(s)
    return r.stdout  # O(1)


def _pin_blob(root: Path, sha: str, rel: str) -> bytes | None:  # O(B) + 2 git spawns; the file at sha, None when absent there
    if not _pin_git(root, "ls-tree", sha, "--", rel).strip():  # O(1) + git spawn
        return None  # O(1)
    return _pin_git(root, "show", f"{sha}:{rel}")  # O(B) + git spawn


def _pin_counts(old: bytes, new: bytes) -> tuple[int, int]:  # O(L^2) worst (difflib) lines added and removed
    a = old.decode("utf-8", "replace").splitlines(keepends=True)  # O(B)
    b = new.decode("utf-8", "replace").splitlines(keepends=True)  # O(B)
    ops = difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()  # O(L^2) worst
    diff = [op for op in ops if op[0] != "equal"]  # O(ops)
    return sum(j2 - j1 for _, _, _, j1, j2 in diff), sum(i2 - i1 for _, i1, i2, _, _ in diff)  # O(ops)


def _pin_status(root: Path, rel: str, sha: str, task: bool, pins: list[str], rulings: dict[str, str]) -> tuple[str, int, int]:  # O(B + L^2) + git spawns
    import next_tasks  # pin_owners put SCRIPT_DIR on the path | O(1)
    import testcmd  # lazy | O(1)
    path = root / rel  # O(1)
    if not path.is_file():  # O(1)
        return "missing", 1, 0  # O(1)
    note = ""  # O(1)
    blob = _pin_blob(root, sha, rel)  # O(B) + git spawns
    if blob is None and task:  # O(1)
        return f"no pin point (not in {sha[:10]})", 1, 0  # O(1)
    if blob is None:  # a new pin file: pinned at the first commit after the point that adds it | O(1)
        added = _pin_git(root, "log", "--reverse", "--diff-filter=A", "--format=%H", f"{sha}..HEAD", "--", rel).decode().split()  # O(c) + git spawn
        if not added:  # O(1)
            return "no pin point (not committed)", 1, 0  # O(1)
        names = _pin_git(root, "diff", "--name-only", sha, added[0]).decode("utf-8", "replace").splitlines()  # O(F) + git spawn
        if any(n and not testcmd.is_test_path(n) and not next_tasks.owns_match(n, pins) for n in names):  # O(F*p*s)
            return f"no pin point (source changed with or before the pin in {added[0][:10]})", 1, 0  # O(1)
        blob = _pin_blob(root, added[0], rel) or b""  # O(B) + git spawns
        note = f" (pinned at {added[0][:10]}, the commit that added it)"  # O(1)
    disk = path.read_bytes()  # O(B) content, never the index: a shadow checkpoint leaves the file untracked
    if disk == blob:  # O(B)
        return "unchanged" + note, 0, 0  # O(1)
    if rel in rulings:  # O(1)
        return f"changed, ruled: {rulings[rel]}", 0, 1  # O(1)
    add, rem = _pin_counts(blob, disk)  # O(L^2) worst
    return f"changed after the pin (+{add} -{rem})" + note, 1, 0  # O(1)


def _pin_none(pins: list[str], why: str, rulings: dict[str, str]) -> PinReport:  # O(p)
    lines = [f"- {f}: no pin point ({why})" + (f", ruled: {rulings[f]}" if f in rulings else "") for f in pins]  # O(p*s)
    return PinReport([PIN_HEAD, "Pin point: none", *lines, ""], sum(f not in rulings for f in pins), sum(f in rulings for f in pins), len(pins))  # O(p)


def pin_section(plan_path: Path, root: Path, base: str | None, ledger: Path) -> PinReport:  # O(C+L + n*p*o*s + p*(B + L^2)) + git spawns
    try:  # O(1)
        text = Path(plan_path).read_text(encoding="utf-8-sig")  # O(C)
    except (OSError, UnicodeDecodeError):  # pt_review read it already; no plan text, no pin list | O(1)
        return PinReport([], 0, 0)  # O(1)
    pins = pin_files(text)  # O(C)
    if not pins:  # O(1)
        return PinReport([], 0, 0)  # O(1)
    root = Path(root)  # O(1)
    try:  # O(1)
        led = ledger.read_text(encoding="utf-8", errors="replace") if ledger.is_file() else ""  # O(file size)
        rulings: dict[str, str] = {}  # O(1)
        for m in PIN_RULING_RE.finditer(text + "\n" + led):  # O(C + file size)
            rulings.setdefault(m.group(1), m.group(2))  # O(1)
        owned = pin_owners(Plan(text, Path(plan_path)), pins)  # O(C+L + n*p*o*s)
        owners = list(dict.fromkeys(i for ids in owned.values() for i in ids))  # O(p*n)
        if len(owners) > 1:  # O(1)
            return _pin_none(pins, f"owned by {', '.join(owners)}", rulings)  # O(p)
        if owners:  # the pin point is the pin task's first commit; a later fix commit under it is a change | O(1)
            commits: dict[str, str] = {}  # O(1)
            for m in PIN_COMMIT_RE.finditer(led):  # O(file size)
                commits.setdefault(m.group(1), m.group(2))  # O(1)
            if owners[0] not in commits:  # O(1)
                return _pin_none(pins, f"{owners[0]} has no commit in the ledger", rulings)  # O(p)
            ref, label = commits[owners[0]], owners[0]  # O(1)
        else:  # O(1)
            start = PIN_START_RE.search(led)  # O(file size)
            ref, label = base or (start.group(1) if start else ""), "base"  # O(1)
            if not ref:  # O(1)
                return _pin_none(pins, "no --base and no start line in the ledger", rulings)  # O(p)
        sha = _pin_git(root, "rev-parse", "--verify", "-q", ref + "^{commit}").decode().strip()  # O(1) + git spawn
        lines, n_open, n_ruled = [PIN_HEAD, f"Pin point: {label} {sha[:10]}"], 0, 0  # O(1)
        for f in pins:  # O(p) iterations
            status, o, r = _pin_status(root, f, sha, bool(owners), pins, rulings)  # O(B + L^2) + git spawns
            if o and f in rulings:  # a ruling clears every open status of its file | O(1)
                status, o, r = f"{status}, ruled: {rulings[f]}", 0, 1  # O(s)
            lines.append(f"- {f}: {status}")  # O(s)
            n_open, n_ruled = n_open + o, n_ruled + r  # O(1)
        return PinReport([*lines, ""], n_open, n_ruled, len(pins))  # O(p)
    except (PinCheckError, OSError) as exc:  # O(1)
        return PinReport([PIN_HEAD, f"- pin check failed: {exc}", ""], 1, 0, len(pins))  # O(1)


def size_band(coef: dict[str, Any], args: argparse.Namespace | None = None) -> tuple[float, float]:  # O(1)
    b = coef.get("size_band") or {}  # O(1)
    low = float(b.get("low_min", DEFAULT_SIZE_BAND["low_min"]))  # O(1)
    high = float(b.get("high_min", DEFAULT_SIZE_BAND["high_min"]))  # O(1)
    override = getattr(args, "max_task_min", None)  # O(1)
    if override is not None:  # O(1)
        high = float(override)  # O(1)
    return low, high  # O(1)


def load_coverage() -> ModuleType:  # O(1) after the first call; the PyPI `coverage` package may already own sys.modules["coverage"]
    """Load this directory's coverage.py under the private name sl_coverage, so a same-named installed package never shadows it."""
    mod = sys.modules.get("sl_coverage")  # O(1)
    if mod is None:  # O(1)
        spec = importlib.util.spec_from_file_location("sl_coverage", Path(__file__).with_name("coverage.py"))  # O(1)
        assert spec is not None and spec.loader is not None  # a .py path always has a loader | O(1)
        mod = importlib.util.module_from_spec(spec)  # O(1)
        sys.modules["sl_coverage"] = mod  # O(1)
        spec.loader.exec_module(mod)  # O(size of coverage.py)
    return mod  # O(1)


def required_params(args: str, method: bool = False) -> int:  # O(s)
    """Arguments a call must pass: no default, not `*args` or `**kw`; a method's `self`/`cls` is not passed by the caller."""
    n = 0  # O(1)
    for i, p in enumerate(split_top_level(args)):  # O(params)
        p = p.strip()  # O(s)
        if p in ("/", "*") or p.startswith("*") or "=" in p:  # O(1)
            continue  # O(1)
        if method and i == 0 and re.split(r"[:\s]", p, maxsplit=1)[0] in ("self", "cls"):  # O(s)
            continue  # O(1)
        n += 1  # O(1)
    return n  # O(1)


LANG_EXT = {".py": "Python", ".pyi": "Python", ".ts": "TypeScript", ".tsx": "TypeScript", ".mts": "TypeScript", ".cts": "TypeScript",  # O(1)
            ".js": "JavaScript", ".jsx": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript", ".swift": "Swift", ".go": "Go",  # O(1)
            ".rs": "Rust", ".kt": "Kotlin", ".kts": "Kotlin", ".java": "Java", ".cs": "C#", ".rb": "Ruby"}  # O(1)
STACK_WORDS = {"Python": ("python",), "TypeScript": ("typescript",), "JavaScript": ("javascript", "node", "node.js"), "Swift": ("swift",),  # O(1)
               "Go": ("go", "golang"), "Rust": ("rust",), "Kotlin": ("kotlin",), "Java": ("java",), "C#": ("c#", "csharp", ".net"), "Ruby": ("ruby",)}  # O(1)


def owned_languages(task: Task) -> set[str]:  # O(k*s*A)
    """Display names of the languages of the task's written Owns files (extension, any case; a trailing ` (note)` is dropped)."""
    out = set()  # O(1)
    for entry in task.written_owns:  # O(o) iterations
        name = re.sub(r"\s+\([^)]*\)\s*$", "", entry).strip().lower()  # O(s)
        lang = LANG_EXT.get(os.path.splitext(name)[1])  # O(s)
        if lang:  # O(1)
            out.add(lang)  # O(1)
    return out  # O(1)


def stack_languages(plan: Plan) -> set[str]:  # O(C)
    """Languages named on the header's `Tech stack:` line (whole words, any case); empty without such a line."""
    head = re.split(r"^#{2,}\s", plan.text, maxsplit=1, flags=re.M)[0]  # O(C)
    m = re.search(r"^\**Tech stack:\**\s*(.*)$", head, re.M | re.I)  # O(C)
    if not m:  # O(1)
        return set()  # O(1)
    return {lang for lang, words in STACK_WORDS.items() if any(re.search(r"(?<![\w.#])" + re.escape(w) + r"(?![\w#])", m.group(1), re.I) for w in words)}  # O(w*s)


TEXT_TYPES = {"str", "optional[str]", "str|none", "none|str", "union[str,none]", "union[none,str]", "any", "object", "anystr", "text", "literalstring"}  # O(1)


def text_param_issue(args: str, method: bool = False) -> str | None:  # O(s) | the one required parameter as written when its annotation is not a text type (#594)
    for i, p in enumerate(split_top_level(args)):  # O(params)
        p = p.strip()  # O(s)
        if p in ("/", "*") or p.startswith("*") or "=" in p:  # O(1)
            continue  # O(1)
        if method and i == 0 and re.split(r"[:\s]", p, maxsplit=1)[0] in ("self", "cls"):  # O(s)
            continue  # O(1)
        if ":" not in p:  # O(1)
            return None  # O(1)
        ann = re.sub(r"['\"\s]|\b(?:typing|t)\.", "", p.split(":", 1)[1])  # O(s)
        return None if ann.lower() in TEXT_TYPES else p  # O(1)
    return None  # O(1)


def forecast_inputs_note(coef: dict[str, Any]) -> str:  # O(1) | which forecast inputs are missing or defaulted (B145)
    live = coef.get("live")  # O(1)
    if not live:  # O(1)
        return "inputs: live inputs off (test minutes and contention not read)"  # O(1)
    parts: list[str] = []  # O(1)
    tests, cont = live.get("tests") or {}, live.get("contention") or {}  # O(1)
    for mode in ("fast", "full"):  # O(1)
        if tests.get(f"{mode}_min") is None:  # O(1)
            parts.append(f"{mode} test minutes missing (no test-cmd.json run_min, under 3 ledger runs)")  # O(1)
    if tests.get("slots") is None:  # O(1)
        parts.append(f"contention x{cont.get('factor', 1.0)} (default {cont.get('slots')} build slots)")  # O(1)
    if not coef.get("prose"):  # O(1)
        d = _predict().PROSE_DEFAULTS  # O(1)
        parts.append(f"prose x{float(d['time_factor']):.1f} time, x{float(d['calls_factor']):.1f} calls (built-in default)")  # O(1)
    return "inputs: " + "; ".join(parts) if parts else ""  # O(1)


RUN_WRAPPERS = {"env", "sudo", "nohup", "time", "exec", "uv", "uvx", "npx", "poetry", "pipenv", "run"}  # O(1)
RUN_INTERPRETERS = {"python", "python3", "py", "node", "bash", "sh", "zsh", "ruby", "perl"}  # O(1)
RUN_OUTSIDE = {"gh", "git", "ssh", "scp", "sftp", "rsync", "curl", "wget", "docker", "podman", "kubectl", "helm", "systemctl", "launchctl", "service", "terraform", "ansible", "ansible-playbook", "aws", "gcloud", "az", "heroku", "fly", "flyctl", "vercel", "netlify"}  # O(1)
RUN_WORDS = {"deploy", "publish", "push", "release", "restart", "upload", "nightly", "cron"}  # O(1)
RUN_DRY = re.compile(r"^--?dry[-_]?run(=.*)?$", re.I)  # O(1)
RUN_TAIL = ("probes run every run= entry for real with fuzzed arguments appended, so a command that fetches, pushes, opens pull requests, "  # O(1)
            "deploys or restarts a service gets **Probe entry:** none (<why>)")  # O(1)


def _run_stem(tok: str) -> str:  # O(s)
    return Path(tok.replace("\\", "/")).stem.lower()  # O(s)


def run_effect(cmd: str) -> tuple[str, str] | None:  # O(s) #711: a `run=` entry runs for real, so name the commands with outside effects
    """("issue", why) for a dry-run flag or an outside tool as the program, ("warning", word) for an effect word, else None."""
    try:  # O(1)
        toks = shlex.split(cmd)  # O(s)
    except ValueError:  # O(1)
        toks = cmd.split()  # O(s)
    if any(RUN_DRY.match(t) for t in toks):  # O(t)
        return ("issue", "has a dry-run flag")  # O(1)
    i = 0  # O(1)
    while i < len(toks):  # O(t)
        if re.match(r"^[A-Za-z_]\w*=", toks[i]):  # O(s)
            i += 1  # O(1)
        elif _run_stem(toks[i]) in RUN_WRAPPERS:  # O(s)
            i += 1  # O(1)
            while i < len(toks) and toks[i].startswith("-"):  # O(t)
                i += 1  # O(1)
        else:  # O(1)
            break  # O(1)
    if i >= len(toks):  # O(1)
        return None  # O(1)
    j = i  # O(1)
    if _run_stem(toks[i]) in RUN_INTERPRETERS:  # O(s)
        j = i + 1  # O(1)
        while j < len(toks):  # O(t)
            if toks[j] == "-c":  # O(1)
                return None  # O(1)
            if toks[j] == "-m" and j + 1 < len(toks):  # O(1)
                j += 1  # O(1)
                break  # O(1)
            if toks[j].startswith("-"):  # O(1)
                j += 1  # O(1)
                continue  # O(1)
            break  # O(1)
        if j >= len(toks):  # O(1)
            return None  # O(1)
    prog = toks[j].rsplit(".", 1)[-1].lower() if toks[j - 1:j] == ["-m"] and j > i else _run_stem(toks[j])  # O(s)
    if prog in RUN_OUTSIDE:  # O(1)
        return ("issue", f"runs {prog}")  # O(1)
    for w in [*re.split(r"[-_.]", prog), *(t.lower() for t in toks[j + 1:] if not t.startswith("-") and "/" not in t and "\\" not in t)]:  # O(t*s)
        if w in RUN_WORDS:  # O(1)
            return ("warning", str(w))  # O(1)
    return None  # O(1)


def _run_entries(plan: Plan) -> list[tuple[str | None, str]]:  # O(L*s + n) (holder, command) of every unfenced `run=` Probe entry part
    spans = [(t.line, t.line + t.text.count("\n"), t.id) for t in plan.tasks]  # O(n)
    out = []  # O(1)
    for i, ln in enumerate(plan.lines):  # O(L)
        fm = None if plan.fenced[i] else FIELD_RE.match(ln.strip())  # O(s)
        if not fm or fm.group(1).strip().lower() != "probe entry":  # O(1)
            continue  # O(1)
        holder = next((tid for lo, hi, tid in spans if lo <= i <= hi), None)  # O(n)
        for part in re.split(r"\s*·\s*", fm.group(2)):  # O(parts)
            key, eq, val = strip_ticks(part).partition("=")  # O(s)
            if eq and key.strip().lower() == "run" and strip_ticks(val):  # O(s)
                out.append((holder, strip_ticks(val)))  # O(1)
    return out  # O(entries)


def _run_shown(cmd: str) -> str:  # O(s)
    return cmd if len(cmd) <= 60 else cmd[:57] + "..."  # O(s)


def run_entry_warnings(plan: Plan) -> list[str]:  # O(L*s) #711: a `run=` entry naming an effect word
    out = []  # O(1)
    for _, cmd in _run_entries(plan):  # O(entries)
        eff = run_effect(cmd)  # O(s)
        msg = f'WARNING: PROBE: run={_run_shown(cmd)} names "{eff[1]}": {RUN_TAIL}' if eff and eff[0] == "warning" else ""  # O(s)
        if msg and msg not in out:  # O(entries)
            out.append(msg)  # O(1)
    return out  # O(entries)


def serve_args_issue(plan: Plan, holder: str | None, entry: str) -> str:  # O(s + file size)
    """`PROBE: serve=<entry> arguments: <reason>; ...` when pt_review's runtime check is certain to refuse the arguments, else ''."""
    m = re.match(r"^\s*([\w.]+)\s*\((.*)\)\s*$", entry, re.S)  # O(s)
    if not m:  # no arguments, or not a serve shape: nothing to check | O(1)
        return ""  # O(1)
    mod = m.group(1).rpartition(".")[0]  # O(s)
    file = None  # O(1)
    if plan.path and holder in plan.by_id:  # O(1)
        try:  # O(1)
            root = stable_root(str(plan.path))  # O(d)
        except (OSError, ValueError):  # O(1)
            root = None  # O(1)
        for o in plan.by_id[holder].owns:  # O(k) iterations
            dotted = o.removeprefix("./")[:-3].replace("/", ".") if o.endswith(".py") else ""  # O(s)
            if root and dotted and (dotted == mod or dotted.endswith("." + mod)) and (root / o).is_file():  # O(1) stat
                file = root / o  # O(1)
                break  # O(1)
    import pt_review  # lazy | O(1)
    why = pt_review.serve_args_problem(m.group(1), m.group(2), file)  # O(s + file size)
    return f"PROBE: serve={entry} arguments: {why}; write literals, names of {mod} and calls of the project's own code" if why else ""  # O(s)


def probe_issues(plan: Plan) -> list[Issue]:  # O(L*s + n*q)
    """PROBE: a `call=` Probe entry must name a Produces of this plan that takes exactly one required parameter (probes pass
    one text argument). The entry's task is a fix task; an entry outside every task block (plan header, a section) is plan-scoped."""
    sigs = [(t.id, sig) for t in plan.tasks for sig in (parse_signature(i) for i in t.produces) if sig]  # O(n*q*s)
    spans = [(t.line, t.line + t.text.count("\n"), t.id) for t in plan.tasks]  # O(n)
    issues: list[Issue] = []  # O(1)
    seen: set[tuple[str | None, str]] = set()  # O(1)
    for i, ln in enumerate(plan.lines):  # O(L)
        fm = None if plan.fenced[i] else FIELD_RE.match(ln.strip())  # O(s)
        if not fm or fm.group(1).strip().lower() != "probe entry":  # O(1)
            continue  # O(1)
        holder = next((tid for lo, hi, tid in spans if lo <= i <= hi), None)  # O(n)
        for part in re.split(r"\s*·\s*", fm.group(2)):  # O(parts)
            key, eq, val = strip_ticks(part).partition("=")  # O(s)
            target = strip_ticks(val)  # O(s)
            kind = key.strip().lower()  # O(s)
            if not eq or kind not in ("call", "serve") or not target:  # O(1)
                continue  # O(1)
            cands = [(tid, s) for tid, s in sigs if s["name"] == target or target.endswith("." + s["name"]) or s["name"].endswith("." + target)] if kind == "call" else []  # O(n*q)
            who = cands[0][0] if cands else holder if kind == "serve" else None  # O(1)
            langs = set().union(*(owned_languages(plan.by_id[tid]) for tid in {c[0] for c in cands})) if cands else owned_languages(plan.by_id[holder]) if kind == "serve" and holder else set()  # O(n*k*s*A)
            if not langs:  # O(1)
                who = None  # O(1)
                langs = set().union(*(owned_languages(t) for t in plan.tasks)) or stack_languages(plan)  # O(n*k*s*A)
            if langs and "Python" not in langs:  # O(1)
                names = ", ".join(sorted(langs))  # O(l log l)
                msg = (f"PROBE: {kind}={target} imports Python, but {who} owns no Python file ({names}); " if who  # O(1)
                       else f"PROBE: {kind}={target} imports Python, but the plan's stack is {names}; ") + "use run= with a built command or **Probe entry:** none (<why>)"  # O(1)
                if (holder, msg) not in seen:  # O(1)
                    seen.add((holder, msg))  # O(1)
                    issues.append(Issue(msg, [holder] if holder else (), scope="task" if holder else "plan"))  # O(1)
                continue  # O(1)
            if kind == "serve":  # #891 arguments the runtime serve check is certain to refuse | O(s + file size)
                msg = serve_args_issue(plan, holder, target)  # O(s + file size)
                if msg and (holder, msg) not in seen:  # O(1)
                    seen.add((holder, msg))  # O(1)
                    issues.append(Issue(msg, [holder] if holder else (), scope="task" if holder else "plan"))  # O(1)
            if kind != "call":  # O(1)
                continue  # O(1)
            cands = [c for _, c in cands]  # O(q)
            counts = [required_params(c["args"], bool(c["cls"]) and c["member"] != "__init__") for c in cands]  # O(n*q*s)
            if cands and 1 in counts:  # O(q)
                bad = text_param_issue(cands[counts.index(1)]["args"], bool(cands[counts.index(1)]["cls"]) and cands[counts.index(1)]["member"] != "__init__")  # O(s)
                if not bad:  # O(1)
                    continue  # O(1)
                msg = f"PROBE: call={target} takes {bad}; probes pass one text argument (str)"  # O(1)
                if (holder, msg) not in seen:  # O(1)
                    seen.add((holder, msg))  # O(1)
                    issues.append(Issue(msg, [holder] if holder else (), scope="task" if holder else "plan"))  # O(1)
                continue  # O(1)
            msg = (f"PROBE: call={target} takes {counts[0]} required parameters; probes pass one text argument" if cands  # O(1)
                   else f"PROBE: call={target} is not a Produces of this plan")
            if (holder, msg) not in seen:  # O(1)
                seen.add((holder, msg))  # O(1)
                issues.append(Issue(msg, [holder] if holder else (), scope="task" if holder else "plan"))  # O(1)
    for holder, cmd in _run_entries(plan):  # O(entries)
        eff = run_effect(cmd)  # O(s)
        msg = f"PROBE: run={_run_shown(cmd)} {eff[1]}: {RUN_TAIL}" if eff and eff[0] == "issue" else ""  # O(s)
        if msg and (holder, msg) not in seen:  # O(1)
            seen.add((holder, msg))  # O(1)
            issues.append(Issue(msg, [holder] if holder else (), scope="task" if holder else "plan"))  # O(1)
    return issues  # O(issues)


SWIFT_SKIP = {".build", ".git", ".superlite", "node_modules"}  # O(1)
SWIFT_CALLS = (".target(", ".executableTarget(", ".testTarget(", ".macro(")  # O(1)
SWIFT_DECL = re.compile(r"^\s*(?:(?:public|open|internal|private|fileprivate|final|indirect)\s+)*(?:struct|class|enum|actor|protocol|typealias)\s+([A-Z]\w*)")  # O(1)
SWIFT_FILE_ONLY = re.compile(r"\b(?:private|fileprivate)\s")  # O(1) | a SWIFT_DECL match's modifier that hides the type from every other file (#1166)


class _Deps(set[str]):  # O(1) a set that remembers the manifest order for messages
    order: list[str]  # O(1)


def _swift_uncomment(text: str) -> str:  # O(s) the manifest without // and /* */ comments (strings kept, newlines kept)
    out: list[str] = []  # O(1)
    i, n = 0, len(text)  # O(1)
    while i < n:  # O(s) iterations
        c = text[i]  # O(1)
        if c == '"':  # O(1)
            j = i + 1  # O(1)
            while j < n and text[j] != '"':  # O(s) total
                j += 2 if text[j] == "\\" else 1  # O(1)
            out.append(text[i:j + 1])  # O(s)
            i = j + 1  # O(1)
        elif text.startswith("//", i):  # O(1)
            j = text.find("\n", i)  # O(s)
            i = n if j < 0 else j  # O(1)
        elif text.startswith("/*", i):  # O(1)
            j = text.find("*/", i + 2)  # O(s)
            j = n if j < 0 else j + 2  # O(1)
            out.append("\n" * text.count("\n", i, j))  # O(s)
            i = j  # O(1)
        else:  # O(1)
            out.append(c)  # O(1)
            i += 1  # O(1)
    return "".join(out)  # O(s)


def _swift_call(text: str, start: int) -> tuple[str, int]:  # O(s) the text inside the balanced parentheses opened at text[start], comments dropped
    out: list[str] = []  # O(1)
    depth, i, n = 0, start, len(text)  # O(1)
    while i < n:  # O(s) iterations
        c = text[i]  # O(1)
        if c == '"':  # O(1)
            j = i + 1  # O(1)
            while j < n and text[j] != '"':  # O(s) total
                j += 2 if text[j] == "\\" else 1  # O(1)
            out.append(text[i:j + 1])  # O(s)
            i = j + 1  # O(1)
            continue  # O(1)
        if text.startswith("//", i):  # O(1)
            j = text.find("\n", i)  # O(s)
            i = n if j < 0 else j  # O(1)
            continue  # O(1)
        if c == "(":  # O(1)
            depth += 1  # O(1)
        elif c == ")":  # O(1)
            depth -= 1  # O(1)
            if depth == 0:  # O(1)
                return "".join(out[1:]) if out else "", i  # O(s)
        out.append(c)  # O(1)
        i += 1  # O(1)
    return "".join(out[1:]), n  # O(s)


def _swift_args(inner: str) -> list[str]:  # O(s) the top-level arguments of a call body, strings and brackets respected
    args: list[str] = []  # O(1)
    depth, cur, i = 0, [], 0  # O(1)
    while i < len(inner):  # O(s) iterations
        c = inner[i]  # O(1)
        if c == '"':  # O(1)
            j = i + 1  # O(1)
            while j < len(inner) and inner[j] != '"':  # O(s) total
                j += 2 if inner[j] == "\\" else 1  # O(1)
            cur.append(inner[i:j + 1])  # O(s)
            i = j + 1  # O(1)
            continue  # O(1)
        depth += (c in "([{") - (c in ")]}")  # O(1)
        if c == "," and depth == 0:  # O(1)
            args.append("".join(cur).strip())  # O(s)
            cur = []  # O(1)
        else:  # O(1)
            cur.append(c)  # O(1)
        i += 1  # O(1)
    args.append("".join(cur).strip())  # O(s)
    return [a for a in args if a]  # O(args)


def swift_targets(root: Path) -> dict[str, dict[str, Any]]:  # O(F + M*s) F = folders walked to depth 3, M = manifests
    """Every SwiftPM target of the Package.swift files under root: its folder, its dependencies, its manifest."""  # O(1)
    found: dict[str, dict[str, Any]] = {}  # O(1)
    base = len(root.parts)  # O(1)
    for cur, dirs, files in os.walk(root):  # O(F) iterations
        dirs[:] = sorted(d for d in dirs if d not in SWIFT_SKIP)  # O(d log d)
        if len(Path(cur).parts) - base >= 3:  # O(1)
            dirs[:] = []  # O(1)
        if "Package.swift" not in files:  # O(1)
            continue  # O(1)
        manifest = Path(cur) / "Package.swift"  # O(1)
        try:  # one unreadable manifest must not hide the others | O(1)
            text = _swift_uncomment(manifest.read_text(encoding="utf-8", errors="replace"))  # O(s)
        except OSError:  # O(1)
            continue  # O(1)
        rel = manifest.relative_to(root).as_posix()  # O(d)
        spans = sorted((m.start(), m.group(0)) for m in re.finditer(r"\.(?:target|executableTarget|testTarget|macro)\(", text))  # O(s)
        covered = 0  # a .target(name:) inside another target's dependencies is a reference, not a target | O(1)
        for pos, marker in spans:  # O(targets) iterations
            if pos < covered:  # O(1)
                continue  # O(1)
            inner, end = _swift_call(text, pos + len(marker) - 1)  # O(s)
            covered = end  # O(1)
            fields = {a.split(":", 1)[0].strip(): a.split(":", 1)[1].strip() for a in _swift_args(inner) if ":" in a}  # O(s)
            nm = re.fullmatch(r'"([^"]*)"', fields.get("name", ""))  # O(s)
            if nm:  # O(1)
                pm = re.fullmatch(r'"([^"]*)"', fields.get("path", ""))  # O(s)
                kind = "Tests" if marker == ".testTarget(" else "Sources"  # O(1)
                deps = _Deps()  # O(1)
                deps.order = []  # O(1)
                for m in re.finditer(r'(package:\s*)?"([^"]*)"', fields.get("dependencies", "")):  # O(s) iterations
                    if not m.group(1) and m.group(2) not in deps:  # O(1)
                        deps.add(m.group(2))  # O(1)
                        deps.order.append(m.group(2))  # O(1)
                found[nm.group(1)] = {"dir": Path(cur) / (pm.group(1) if pm else f"{kind}/{nm.group(1)}"), "deps": deps, "manifest": rel}  # O(1)
                if kind == "Tests":  # no target may depend on a test target (#1166) | O(1)
                    found[nm.group(1)]["test"] = True  # O(1)
    return found  # O(1)


SWIFT_GENERIC_DECL = re.compile(r"(?:\b(?:struct|class|enum|actor|protocol|typealias|func)\s+\w+|\binit\s*[?!]?)\s*$")  # O(1) | text before a generic clause of a declaration
SWIFT_MEMBER_GENERIC = re.compile(r"\binit\s*[?!]?\s*<|\bfunc\s+\w+\s*<")  # O(1) | a member declaration with its own generic clause


def swift_generic_params(text: str) -> set[str]:  # O(s) the generic parameter names a declaration's `<...>` clause introduces (#594)
    out: set[str] = set()  # O(1)
    pos = text.find("<")  # O(s)
    while pos != -1:  # O(s) iterations
        depth, end = 0, -1  # O(1)
        for i in range(pos, len(text)):  # O(s)
            if text[i] == "<":  # O(1)
                depth += 1  # O(1)
            elif text[i] == ">" and text[i - 1] != "-":  # O(1)
                depth -= 1  # O(1)
                if depth == 0:  # O(1)
                    end = i  # O(1)
                    break  # O(1)
        if end == -1:  # O(1)
            break  # O(1)
        if SWIFT_GENERIC_DECL.search(text[:pos]) or text[end + 1:end + 2] == ".":  # O(s)
            for part in split_top_level(text[pos + 1:end]):  # O(s)
                m = re.match(r"\s*(?:each\s+)?([A-Za-z_]\w*)", part)  # O(s)
                if m:  # O(1)
                    out.add(m.group(1))  # O(1)
        pos = text.find("<", pos + 1)  # O(s)
    return out  # O(1)


def signature_types(sig: dict[str, Any]) -> list[str]:  # O(s) the capitalised type names in a signature's arguments and return, in order
    seen: list[str] = []  # O(1)
    parts = [a.split(":", 1)[1] for a in split_top_level(sig["args"]) if ":" in a]  # O(s)
    for text in parts + [sig.get("ret") or ""]:  # O(parts) iterations
        for chain in re.findall(r"(?<![\w.])[A-Za-z_]\w*(?:\.\w+)*", text):  # O(s) iterations, a dotted chain is one type (#1317)
            name = next((p for p in chain.split(".") if "A" <= p[0] <= "Z"), None)  # O(s)
            if name and name not in seen:  # O(types)
                seen.append(name)  # O(types)
    return seen  # O(1)


def _target_of(path: Path, targets: dict[str, dict[str, Any]]) -> str | None:  # O(T*d) the target whose folder holds the path, the deepest one
    best = None  # O(1)
    for name, t in targets.items():  # O(T) iterations
        if t["dir"] in path.parents and (best is None or len(t["dir"].parts) > len(targets[best]["dir"].parts)):  # O(d)
            best = name  # O(1)
    return best  # O(1)


def _swift_owned(plan: Plan, t: Task, root: Path) -> list[Path]:  # O(o*s) the non-test .swift files a task owns
    out = []  # O(1)
    for o in t.owns:  # O(o) iterations
        q = o.replace("\\", "/")  # O(s)
        parts = q.split("/")  # O(s)
        if q.endswith(".swift") and "Tests" not in parts and not parts[-1].endswith("Tests.swift"):  # O(s)
            out.append(root / q)  # O(1)
    return out  # O(o)


def _seam_pairs(plan: Plan) -> list[tuple[Task, dict[str, Any], str, dict[str, Any]]]:  # O(n*q*cands) | (consumer, consumed signature, producer id, producer signature)
    produced: dict[str, list[tuple[str, dict[str, Any]]]] = {}  # O(1)
    for t in plan.tasks:  # O(n) iterations
        for item in t.produces:  # O(q) iterations
            sig = parse_signature(item)  # O(s)
            if sig:  # O(1)
                produced.setdefault(sig_key(sig), []).append((t.id, sig))  # O(1)
    pairs: list[tuple[Task, dict[str, Any], str, dict[str, Any]]] = []  # O(1)
    for t in plan.tasks:  # O(n) iterations
        for item in t.consumes:  # O(q) iterations
            sig = parse_signature(item)  # O(s)
            if not sig:  # O(1)
                continue  # O(1)
            ref = re.search(REF_TAIL, strip_ticks(item))  # O(s)
            refs = re.findall(TASK_ID, ref.group(1)) if ref else []  # O(s)
            cands = [c for c in produced.get(sig_key(sig), []) if not refs or c[0] in refs]  # O(cands*refs)
            if cands:  # O(1)
                pairs.append((t, sig, cands[0][0], cands[0][1]))  # O(1)
    return pairs  # O(pairs)


def swift_import_issues(plan: Plan, root: Path) -> list[str]:  # O(T*d + files*s + n*q) one WARNING per (consumer, target, type)
    """A consumed signature names a type declared in a module the consumer's SwiftPM target does not depend on (#388)."""  # O(1)
    targets = swift_targets(root)  # O(F + M*s)
    if not targets:  # O(1)
        return []  # O(1)
    mods: dict[str, set[str]] = {}  # O(1)
    gen: dict[str, set[str]] = {}  # O(1) | declared type name -> its generic clause's names
    for name, t in targets.items():  # O(T) iterations
        if t.get("test") or not t["dir"].is_dir():  # a test target's types resolve no other target's seam (#1166) | O(1)
            continue  # O(1)
        for f in sorted(t["dir"].rglob("*.swift")):  # O(files) iterations
            for ln in f.read_text(encoding="utf-8", errors="replace").splitlines():  # O(lines) iterations
                m = SWIFT_DECL.match(ln)  # O(s)
                if m and not ln.lstrip().startswith("//") and not SWIFT_FILE_ONLY.search(m.group(0)):  # O(s)
                    mods.setdefault(m.group(1), set()).add(name)  # O(1)
                    gen.setdefault(m.group(1), set()).update(swift_generic_params(ln))  # O(s)
    for t in plan.tasks:  # O(n) iterations
        owned = [_target_of(f, targets) for f in _swift_owned(plan, t, root)]  # O(o*T*d)
        for item in t.produces:  # O(q) iterations
            sig = parse_signature(item)  # O(s)
            tname = sig["cls"] if sig and sig["cls"] else (item if re.fullmatch(r"[A-Z]\w*", item) else None)  # O(1)
            if tname:  # O(1)
                mods.setdefault(tname, set()).update(x for x in owned if x)  # O(o)
    warns: list[str] = []  # O(1)
    seen: set[tuple[str, str, str]] = set()  # O(1)
    for t, sig, pid, psig in _seam_pairs(plan):  # O(pairs) iterations
        files = [(f, _target_of(f, targets)) for f in _swift_owned(plan, t, root)]  # O(o*T*d)
        skip = swift_generic_params(sig["item"]) | swift_generic_params(psig["item"]) | gen.get(psig["cls"] or "", set())  # O(s)
        for pt_ in plan.tasks:  # O(n)
            if pt_.id == pid:  # O(1)
                for pf in _swift_owned(plan, pt_, root):  # O(o)
                    try:  # O(1)
                        lines = pf.read_text(encoding="utf-8", errors="replace").splitlines()  # O(size)
                    except OSError:  # O(1)
                        continue  # O(1)
                    for ln in lines:  # O(lines)
                        if SWIFT_MEMBER_GENERIC.search(ln):  # O(s)
                            skip |= swift_generic_params(ln)  # O(s)
        for ty in signature_types(psig):  # O(types) iterations
            declared = mods.get(ty)  # O(1)
            if not declared or ty in skip:  # O(1)
                continue  # O(1)
            for _f, tg in files:  # O(o) iterations
                if not tg or tg not in targets or (t.id, tg, ty) in seen:  # O(1)
                    continue  # O(1)
                deps = targets[tg]["deps"]  # O(1)
                if declared & (set(deps) | {tg}):  # O(deps)
                    continue  # O(deps)
                seen.add((t.id, tg, ty))  # O(1)
                order = ", ".join(getattr(deps, "order", sorted(deps)))  # O(deps)
                warns.append(f"WARNING: IMPORT: {t.id} consumes {sig['item']} from {pid}, but {ty} is declared in {', '.join(sorted(declared))}, "  # O(s)
                             f"which target {tg} may not import ({targets[tg]['manifest']}) dependencies: {order}")  # O(deps)
    return warns  # O(w)


IL_LISTS = ("layers", "containers", "ignore_imports", "modules", "source_modules", "forbidden_modules", "protected_modules", "allowed_importers", "ancestors", "skip_descendants")  # O(1) | contract keys that hold lists


def _il_list(v: str | list[object] | None) -> list[str]:  # O(s) | an INI value's lines or a TOML list as clean strings
    items = v.splitlines() if isinstance(v, str) else list(v or [])  # O(s)
    return [str(x).strip() for x in items if str(x).strip() and not str(x).strip().startswith("#")]  # O(s)


def _il_contract(raw: dict[str, Any], name: str) -> dict[str, Any]:  # O(k*s) | one contract in the normal shape
    out = {"name": str(raw.get("name") or name), "type": str(raw.get("type") or "").strip()}  # O(1)
    for k in ("layers", "containers", "ignore_imports"):  # O(1) iterations
        out[k] = _il_list(raw.get(k))  # O(s)
    ap = raw.get("as_packages", True)  # O(1)
    out["as_packages"] = ap if isinstance(ap, bool) else str(ap).strip().lower() not in ("false", "0", "no")  # O(1)
    for k in IL_LISTS:  # O(1) iterations
        if k not in out and k in raw:  # O(1)
            out[k] = _il_list(raw[k])  # O(s)
    if "depth" in raw:  # O(1)
        try:  # O(1)
            out["depth"] = int(str(raw["depth"]).strip())  # O(1)
        except (ValueError, TypeError):  # O(1)
            out["depth"] = 10  # O(1) | import-linter's default
    return out  # O(1)


def importlinter_config(root: Path) -> dict[str, Any] | None:  # O(files*s) | the first import-linter config in setup.cfg, .importlinter, pyproject.toml
    for fname in ("setup.cfg", ".importlinter", "pyproject.toml"):  # O(1) iterations
        p = root / fname  # O(1)
        try:  # O(1)
            if not p.is_file():  # O(1)
                continue  # O(1)
            if fname == "pyproject.toml":  # O(1)
                text = p.read_text(encoding="utf-8")  # O(s)
                try:  # O(1)
                    if sys.version_info < (3, 11):  # O(1)
                        raise ImportError("no tomllib before 3.11")  # O(1)
                    import tomllib  # O(1)
                except ImportError:  # O(1) | tomllib is absent: the file is skipped
                    if re.search(r"^\s*\[\[?\s*tool\.importlinter\b", text, re.M):  # O(s)
                        return {"file": fname, "roots": [], "contracts": [], "skipped": f"Python {sys.version_info[0]}.{sys.version_info[1]} has no tomllib"}  # O(1)
                    continue  # O(1)
                top = tomllib.loads(text).get("tool", {}).get("importlinter")  # O(s)
                if not isinstance(top, dict):  # O(1)
                    continue  # O(1)
                roots = _il_list(top.get("root_packages") or top.get("root_package"))  # O(s)
                contracts = [_il_contract(c, f"contract {i + 1}") for i, c in enumerate(top.get("contracts") or []) if isinstance(c, dict)]  # O(k*s)
            else:  # O(1)
                cp = configparser.ConfigParser(interpolation=None, strict=False, allow_no_value=True)  # O(1)
                cp.read_string(p.read_text(encoding="utf-8"))  # O(s)
                if not cp.has_section("importlinter"):  # O(1)
                    continue  # O(1)
                roots = _il_list(cp.get("importlinter", "root_packages", fallback=None) or cp.get("importlinter", "root_package", fallback=None))  # O(s)
                contracts = [_il_contract(dict(cp.items(s)), s.split(":", 2)[-1]) for s in cp.sections() if s.startswith("importlinter:contract:")]  # O(k*s)
            return {"file": fname, "roots": roots, "contracts": contracts}  # O(1)
        except (OSError, ValueError, TypeError, AttributeError, KeyError, ImportError, configparser.Error):  # O(1)
            continue  # O(1) | a file that does not parse is skipped
    return None  # O(1)


def py_module(path: str, roots: list[str]) -> str | None:  # O(s) | dotted module of a .py path below a root package, None outside
    parts = path.replace("\\", "/").split("/")  # O(s)
    if not parts[-1].endswith(".py"):  # O(1)
        return None  # O(1)
    parts[-1] = parts[-1][:-3]  # O(1)
    for i, seg in enumerate(parts):  # O(parts) iterations
        if seg in roots:  # O(roots)
            mod = [x for x in parts[i:] if x]  # O(parts)
            if mod[-1] == "__init__":  # O(1)
                mod = mod[:-1]  # O(parts)
            return ".".join(mod)  # O(parts)
    return None  # O(1)


IL_KNOWN_TYPES = ('forbidden', 'layers', 'independence', 'protected', 'acyclic_siblings')  # O(1) | contract types plan lint checks


def _il_regex(expr: str) -> str:  # O(s) | wildcard module expression as a regex
    segs = []  # O(1)
    for seg in expr.strip().split("."):  # O(segs) iterations
        segs.append(r"[^.]+(?:\.[^.]+)*" if seg == "**" else r"[^.]+" if seg == "*" else re.escape(seg))  # O(s)
    return r"\.".join(segs)  # O(s)


def module_within(expr: str, module: str, as_packages: bool = True) -> str | None:  # O(parts*s) | shortest prefix of module that matches expr whole
    rx = re.compile(_il_regex(expr))  # O(s)
    parts = module.split(".")  # O(s)
    for n in range(1, len(parts) + 1):  # O(parts) iterations
        if not as_packages and n < len(parts):  # O(1)
            continue  # O(1)
        if rx.fullmatch(".".join(parts[:n])):  # O(s)
            return ".".join(parts[:n])  # O(s)
    return None  # O(1)


def _il_layer_at(entries: list[str], containers: list[str], module: str, ap: bool) -> tuple[str, int, str, bool] | None:  # O(L*C*s) | (container, layer index, item prefix, is "|" entry) or None
    for c in (containers or [""]):  # O(C) iterations
        cm = module_within(c, module, ap) if c else ""  # O(s)
        if cm is None:  # O(1)
            continue  # O(1)
        for i, entry in enumerate(entries):  # O(L) iterations
            indep = "|" in entry  # O(1)
            for item in re.split(r"\|" if indep else ":", entry):  # O(items) iterations
                item = item.strip().strip("()").strip()  # O(s)
                m = module_within(f"{cm}.{item}" if cm else item, module, ap) if item else None  # O(s)
                if m:  # O(1)
                    return cm, i, m, indep  # O(1)
    return None  # O(1)


def py_import_graph(root: Path, roots: list[str]) -> dict[str, set[str]]:  # O(files*s) | module -> modules under the roots it imports anywhere, from root/<pkg> and root/src/<pkg>
    trees: dict[str, tuple[ast.AST, bool]] = {}  # O(1)
    seen: set[Path] = set()  # O(1)
    for base in (root, root / "src"):  # O(1) iterations
        for pkg in roots:  # O(roots) iterations
            d = base / pkg  # O(1)
            if not d.is_dir():  # O(1)
                continue  # O(1)
            for f in sorted(d.rglob("*.py")):  # O(files) iterations
                if f in seen:  # O(1)
                    continue  # O(1)
                seen.add(f)  # O(1)
                m = py_module(f.relative_to(root).as_posix(), roots)  # O(s)
                if not m:  # O(1)
                    continue  # O(1)
                try:  # O(1)
                    trees[m] = (ast.parse(f.read_text(encoding="utf-8", errors="replace")), f.name == "__init__.py")  # O(size)
                except (SyntaxError, ValueError):  # O(1)
                    continue  # O(1) | a file that does not parse is no key
    graph: dict[str, set[str]] = {m: set() for m in trees}  # O(M)
    for m, (tree, is_pkg) in trees.items():  # O(M) iterations
        pkg_parts = m.split(".") if is_pkg else m.split(".")[:-1]  # O(s)
        for node in ast.walk(tree):  # O(nodes) iterations
            found: list[str] = []  # O(1)
            if isinstance(node, ast.Import):  # O(1)
                found = [a.name for a in node.names]  # O(names)
            elif isinstance(node, ast.ImportFrom):  # O(1)
                if node.level:  # O(1)
                    keep = len(pkg_parts) - (node.level - 1)  # O(1)
                    if keep < 1:  # O(1)
                        continue  # O(1)
                    base_mod = ".".join(pkg_parts[:keep] + ([node.module] if node.module else []))  # O(s)
                else:  # O(1)
                    base_mod = node.module or ""  # O(1)
                if base_mod:  # O(1)
                    found = [f"{base_mod}.{a.name}" if f"{base_mod}.{a.name}" in trees else base_mod for a in node.names]  # O(names)
            for name in found:  # O(names) iterations
                if name.split(".")[0] in roots and name != m:  # O(s)
                    graph[m].add(name)  # O(1)
    return graph  # O(M)


def _il_ignored(contract: dict[str, Any], src: str, dst: str) -> bool:  # O(k*s) | True when ignore_imports names the import src -> dst
    for ln in contract.get("ignore_imports") or []:  # O(k) iterations
        a, _, b = ln.partition("->")  # O(s)
        if module_within(a.strip(), src, False) and module_within(b.strip(), dst, False):  # O(s)
            return True  # O(1)
    return False  # O(1)


def sibling_cycle(contract: dict[str, Any], importer: str, imported: str, graph: dict[str, set[str]]) -> list[str] | None:  # O(M*e) | [s1, s2, ..., s1] when importer -> imported closes a cycle among the siblings of their common package
    a, b = importer.split("."), imported.split(".")  # O(s)
    n = 0  # O(1)
    while n < min(len(a), len(b)) and a[n] == b[n]:  # O(s)
        n += 1  # O(1)
    if n < 1 or n >= len(a) or n >= len(b):  # O(1)
        return None  # O(1)
    try:  # O(1)
        depth = int(contract.get("depth", 10))  # O(1)
    except (ValueError, TypeError):  # O(1)
        depth = 10  # O(1)
    skips = [re.compile(_il_regex(x)) for x in contract.get("skip_descendants") or []]  # O(k*s)
    ok = False  # O(1)
    for anc in contract.get("ancestors") or []:  # O(k) iterations
        rx = re.compile(_il_regex(anc))  # O(s)
        for k in range(1, n + 1):  # O(n) iterations
            if n - k <= depth and rx.fullmatch(".".join(a[:k])) and not any(sk.fullmatch(".".join(a[:j])) for sk in skips for j in range(k, n + 1)):  # O(n*k*s)
                ok = True  # O(1)
    if not ok:  # O(1)
        return None  # O(1)
    p = ".".join(a[:n])  # O(s)
    s1, s2 = ".".join(a[:n + 1]), ".".join(b[:n + 1])  # O(s)
    adj: dict[str, set[str]] = {}  # O(1)
    for src, targets in graph.items():  # O(M) iterations
        if not src.startswith(p + "."):  # O(s)
            continue  # O(1)
        c = ".".join(src.split(".")[:n + 1])  # O(s)
        for dst in targets:  # O(e) iterations
            if dst.startswith(p + ".") and not _il_ignored(contract, src, dst):  # O(k*s)
                d = ".".join(dst.split(".")[:n + 1])  # O(s)
                if d != c:  # O(1)
                    adj.setdefault(c, set()).add(d)  # O(1)
    prev: dict[str, str | None] = {s2: None}  # O(1)
    queue = [s2]  # O(1)
    for cur in queue:  # O(siblings) iterations
        if cur == s1:  # O(1)
            break  # O(1)
        for nxt in sorted(adj.get(cur, ())):  # O(e log e)
            if nxt not in prev:  # O(1)
                prev[nxt] = cur  # O(1)
                queue.append(nxt)  # O(1)
    if s1 not in prev:  # O(1)
        return None  # O(1)
    path = [s1]  # O(1)
    up = prev[s1]  # O(1)
    while up is not None:  # O(siblings) iterations
        path.append(up)  # O(1)
        up = prev[up]  # O(1)
    return [s1] + path[::-1]  # O(siblings)


def contract_blocks(contract: dict[str, Any], importer: str, imported: str, graph: dict[str, set[str]] | None = None) -> bool:  # O(L*C*s) | True when the contract forbids importer importing imported
    ap = contract.get("as_packages", True)  # O(1)
    for ln in contract.get("ignore_imports") or []:  # O(k) iterations
        a, _, b = ln.partition("->")  # O(s)
        if module_within(a.strip(), importer, False) and module_within(b.strip(), imported, False):  # O(s)
            return False  # O(1)
    kind = str(contract.get("type") or "").strip()  # O(1)
    if kind == "acyclic_siblings":  # O(1)
        return graph is not None and bool(sibling_cycle(contract, importer, imported, graph))  # O(M*e)
    if kind == "layers":  # O(1)
        entries, cons = contract.get("layers") or [], contract.get("containers") or []  # O(1)
        a = _il_layer_at(entries, cons, importer, ap)  # O(L*C*s)
        b = _il_layer_at(entries, cons, imported, ap)  # O(L*C*s)
        if not a or not b or a[0] != b[0]:  # O(1)
            return False  # O(1)
        return b[1] < a[1] or (b[1] == a[1] and a[3] and a[2] != b[2])  # O(1)
    if kind == "independence":  # O(1)
        mods = contract.get("modules") or []  # O(1)
        for x in mods:  # O(k) iterations
            for y in mods:  # O(k) iterations
                p, q = module_within(x, importer, ap), module_within(y, imported, ap)  # O(s)
                if p and q and p != q and not (p.startswith(q + ".") or q.startswith(p + ".")):  # O(s)
                    return True  # O(1)
        return False  # O(1)
    if kind == "forbidden":  # O(1)
        return any(module_within(s, importer, ap) for s in contract.get("source_modules") or []) and any(  # O(k*s)
            module_within(f, imported, ap) for f in contract.get("forbidden_modules") or [])  # O(k*s)
    if kind == "protected":  # O(1)
        for pm in contract.get("protected_modules") or []:  # O(k) iterations
            p = module_within(pm, imported, ap)  # O(s)
            if p and module_within(pm, importer, ap) != p and not any(  # O(s)
                    module_within(x, importer, ap) for x in contract.get("allowed_importers") or []):  # O(k*s)
                return True  # O(1)
        return False  # O(1)
    return False  # O(1)


def _py_src_paths(t: Task) -> list[str]:  # O(o*s) | the non-test .py paths a task owns
    out = []  # O(1)
    for o in t.owns:  # O(o) iterations
        q = o.replace("\\", "/")  # O(s)
        parts = q.split("/")  # O(s)
        base = parts[-1]  # O(1)
        if not base.endswith(".py") or base == "conftest.py" or base.startswith("test_") or base.endswith("_test.py") or {"tests", "test"} & set(parts[:-1]):  # O(s)
            continue  # O(1)
        out.append(q)  # O(1)
    return out  # O(o)


def _py_owned(t: Task, roots: list[str]) -> list[str]:  # O(o*s) | modules of the non-test .py files a task owns
    out = []  # O(1)
    for q in _py_src_paths(t):  # O(o) iterations
        m = py_module(q, roots)  # O(s)
        if m and m not in out:  # O(o)
            out.append(m)  # O(1)
    return out  # O(o)


def _py_classes(root: Path, roots: list[str]) -> dict[str, list[str]]:  # O(files*s) | type -> modules with a top-level `class type` under root/<pkg> and root/src/<pkg>, one scan
    out: dict[str, list[str]] = {}  # O(1)
    seen: set[Path] = set()  # O(1)
    for base in (root, root / "src"):  # O(1) iterations
        for pkg in roots:  # O(roots) iterations
            d = base / pkg  # O(1)
            if not d.is_dir():  # O(1)
                continue  # O(1)
            for f in sorted(d.rglob("*.py")):  # O(files) iterations
                if f in seen:  # O(1)
                    continue  # O(1)
                seen.add(f)  # O(1)
                m = py_module(f.relative_to(root).as_posix(), roots)  # O(s)
                if not m:  # O(1)
                    continue  # O(1)
                for ty in re.findall(r"^class\s+(\w+)", f.read_text(encoding="utf-8", errors="replace"), re.M):  # O(size)
                    if m not in out.setdefault(ty, []):  # O(m)
                        out[ty].append(m)  # O(1)
    return out  # O(types)


def py_import_issues(plan: Plan, root: Path) -> list[str]:  # O(files*s + pairs*types*mods*contracts) | a seam name declared where an import-linter contract bars the consumer's module (#404)
    cfg = importlinter_config(root)  # O(files*s)
    if not cfg:  # O(1)
        return []  # O(1)
    if cfg.get("skipped"):  # O(1)
        if any(_py_src_paths(pr[0]) for pr in _seam_pairs(plan)):  # O(n*q*cands)
            return [f"NOTE: IMPORT: {cfg['file']} [tool.importlinter] not read ({cfg['skipped']}); the import-linter seam check is skipped (Python 3.11+ reads it)"]  # O(1)
        return []  # O(1)
    if not cfg["contracts"]:  # O(1)
        return []  # O(1)
    roots = cfg["roots"]  # O(1)
    owned = {t.id: _py_owned(t, roots) for t in plan.tasks}  # O(n*o*s)
    by_type: dict[str, list[str]] = {}  # O(1)
    for t in plan.tasks:  # O(n) iterations
        for item in t.produces:  # O(q) iterations
            sig = parse_signature(item)  # O(s)
            tname = sig["cls"] if sig and sig["cls"] else (item if re.fullmatch(r"[A-Z]\w*", item) else None)  # O(1)
            if tname:  # O(1)
                by_type.setdefault(tname, []).extend(owned[t.id])  # O(o)
    pairs = _seam_pairs(plan)  # O(n*q*cands)
    classes = _py_classes(root, roots) if pairs else {}  # O(files*s) once per run
    notes: list[str] = []  # O(1)
    if any(owned.get(t.id) for t, _, _, _ in pairs):  # O(pairs)
        for c in cfg["contracts"]:  # O(contracts) iterations
            if c["type"] and c["type"] not in IL_KNOWN_TYPES:  # O(1)
                notes.append(f"NOTE: IMPORT: import-linter contract \"{c['name']}\" in {cfg['file']} has type {c['type']}, which plan lint does not check")  # O(s)
    graph = py_import_graph(root, roots) if pairs and any(c["type"] == "acyclic_siblings" for c in cfg["contracts"]) else None  # O(files*s) once per run
    warns: list[str] = []  # O(1)
    seen: set[tuple[str, str, tuple[str, ...]]] = set()  # O(1)
    for t, sig, pid, psig in pairs:  # O(pairs) iterations
        pre = ".".join(psig["module"] or [])  # O(s)
        own = owned.get(pid, [])  # O(1)
        mine = [m for m in own if pre and (m == pre or m.endswith("." + pre))] or own  # O(o*s)
        groups = [(psig["name"], mine)]  # O(1)
        for ty in signature_types(psig):  # O(types) iterations
            groups.append((ty, sorted(set(classes.get(ty, [])) | set(by_type.get(ty, [])))))  # O(m log m)
        for what, mods in groups:  # O(types) iterations
            for importer in owned.get(t.id, []):  # O(o) iterations
                key = (t.id, importer, tuple(sorted(mods)))  # O(m)
                if not mods or key in seen or not all(any(contract_blocks(c, importer, m, graph) for c in cfg["contracts"]) for m in mods):  # O(m*contracts*s)
                    continue  # O(1)
                seen.add(key)  # O(1)
                first = sorted(mods)[0]  # O(m)
                c = next(c for c in cfg["contracts"] if contract_blocks(c, importer, first, graph))  # O(contracts*s)
                cyc = sibling_cycle(c, importer, first, graph) if c["type"] == "acyclic_siblings" and graph is not None else None  # O(M*e)
                warns.append(f"WARNING: IMPORT: {t.id} consumes {sig['item']} from {pid}, but {what} is declared in {', '.join(sorted(mods))}, "  # O(s)
                             f"which {importer} may not import (import-linter contract \"{c['name']}\" in {cfg['file']}{'; cycle ' + ' -> '.join(cyc) if cyc else ''})")  # O(s)
    return notes + warns  # O(w)


TS_SKIP = {"node_modules", ".git", ".superlite", "dist", "build", "out", "coverage", ".next", ".turbo"}  # O(1)
TS_EXT = (".ts", ".tsx", ".mts", ".cts")  # O(1)
TS_DEP_KEYS = ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies")  # O(1)


def ts_packages(root: Path) -> dict[str, dict[str, Any]]:  # O(F + M*s) | every named package.json under root to depth 3; {} under two packages (#404)
    found: dict[str, dict[str, Any]] = {}  # O(1)
    base = len(root.parts)  # O(1)
    for cur, dirs, files in os.walk(root):  # O(F) iterations
        dirs[:] = sorted(d for d in dirs if d not in TS_SKIP)  # O(d log d)
        if len(Path(cur).parts) - base >= 3:  # O(1)
            dirs[:] = []  # O(1)
        if "package.json" not in files:  # O(1)
            continue  # O(1)
        manifest = Path(cur) / "package.json"  # O(1)
        try:  # one broken manifest must not hide the others | O(1)
            data = json.loads(manifest.read_text(encoding="utf-8", errors="replace"))  # O(s)
        except (OSError, ValueError):  # O(1)
            continue  # O(1)
        if not isinstance(data, dict) or not isinstance(data.get("name"), str) or not data["name"]:  # O(1)
            continue  # O(1)
        deps = _Deps()  # O(1)
        deps.order = []  # O(1)
        for key in TS_DEP_KEYS:  # O(1) iterations
            block = data.get(key)  # O(1)
            for dep in (block if isinstance(block, dict) else {}):  # O(deps) iterations
                if dep not in deps:  # O(1)
                    deps.add(dep)  # O(1)
                    deps.order.append(dep)  # O(1)
        found[data["name"]] = {"dir": Path(cur), "deps": deps, "manifest": manifest.relative_to(root).as_posix()}  # O(d)
    return found if len(found) >= 2 else {}  # O(1)


def _ts_file(rel: str) -> bool:  # O(s) | a non-test TypeScript source path
    parts = rel.replace("\\", "/").split("/")  # O(s)
    name = parts[-1]  # O(1)
    return name.endswith(TS_EXT) and ".test." not in name and ".spec." not in name and not {"__tests__", "tests", "test"} & set(parts[:-1])  # O(s)


def _ts_owned(t: Task, root: Path) -> list[Path]:  # O(o*s) | the non-test TypeScript files a task owns
    return [root / o.replace("\\", "/") for o in t.owns if _ts_file(o)]  # O(o*s)


def jsonc_loads(text: str) -> object:  # O(s) | json with // and /* */ comments and trailing commas; ValueError on bad JSON
    out: list[str] = []  # O(1)
    i, n = 0, len(text)  # O(1)
    while i < n:  # O(s) iterations
        c = text[i]  # O(1)
        if c == '"':  # O(1)
            j = i + 1  # O(1)
            while j < n and text[j] != '"':  # O(s) iterations
                j += 2 if text[j] == "\\" else 1  # O(1)
            out.append(text[i:j + 1])  # O(s)
            i = j + 1  # O(1)
        elif text.startswith("//", i):  # O(1)
            j = text.find("\n", i)  # O(s)
            i = n if j < 0 else j  # O(1)
        elif text.startswith("/*", i):  # O(1)
            j = text.find("*/", i + 2)  # O(s)
            i = n if j < 0 else j + 2  # O(1)
        else:  # O(1)
            if c in "}]":  # O(1)
                k = len(out)  # O(1)
                while k and out[k - 1].isspace():  # O(w) iterations
                    k -= 1  # O(1)
                if k and out[k - 1] == ",":  # O(1)
                    del out[k - 1]  # O(s)
            out.append(c)  # O(1)
            i += 1  # O(1)
    return json.loads("".join(out))  # O(s)


def _ts_config(path: Path, depth: int = 0, seen: tuple[Path, ...] = ()) -> dict[str, Any]:  # O(L*s) | {"data": own json, "base": baseUrl dir or None, "paths": (dict, anchor dir) or None} through relative extends
    if depth > 5 or path in seen:  # O(1)
        return {}  # O(1)
    try:  # O(1)
        data = jsonc_loads(path.read_text(encoding="utf-8-sig", errors="replace"))  # O(s)
    except (OSError, ValueError):  # O(1)
        return {}  # O(1)
    if not isinstance(data, dict):  # O(1)
        return {}  # O(1)
    res: dict[str, Any] = {"data": data, "base": None, "paths": None}  # O(1)
    ext = data.get("extends")  # O(1)
    for v in (ext if isinstance(ext, list) else [ext]):  # O(e) iterations
        if not isinstance(v, str) or not v.startswith(("./", "../", "/")):  # O(1)
            continue  # O(1)
        b = Path(os.path.normpath(path.parent / v))  # O(s)
        if not v.endswith(".json") and not b.is_file():  # O(1)
            b = b.with_name(b.name + ".json")  # O(1)
        sub = _ts_config(b, depth + 1, seen + (path,))  # O(L*s)
        for key in ("base", "paths"):  # O(1) iterations
            if sub.get(key) is not None:  # O(1)
                res[key] = sub[key]  # O(1)
    opts = data.get("compilerOptions")  # O(1)
    if isinstance(opts, dict):  # O(1)
        if isinstance(opts.get("baseUrl"), str):  # O(1)
            res["base"] = Path(os.path.normpath(path.parent / opts["baseUrl"]))  # O(s)
        if isinstance(opts.get("paths"), dict):  # O(1)
            res["paths"] = (opts["paths"], path.parent)  # O(1)
    return res  # O(1)


def tsconfig_allows(root: Path, pkgs: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:  # O(P*(L*s + paths*P*d)) | package -> {"names": packages its tsconfig references and path aliases reach, "config": nearest tsconfig.json}; only packages with a link
    def at(p: Path, me: str) -> str | None:  # O(P*d)
        hit = _target_of(Path(os.path.normpath(p)) / "_", pkgs)  # O(P*d)
        return hit if hit and hit != me else None  # O(1)
    found: dict[str, dict[str, Any]] = {}  # O(1)
    for name, info in pkgs.items():  # O(P) iterations
        names: set[str] = set()  # O(1)
        own = _ts_config(info["dir"] / "tsconfig.json")  # O(L*s)
        refs = own.get("data", {}).get("references") if own else None  # O(1)
        for ref in (refs if isinstance(refs, list) else []):  # O(r) iterations
            rp = ref.get("path") if isinstance(ref, dict) else None  # O(1)
            if isinstance(rp, str):  # O(1)
                tgt = info["dir"] / rp  # O(1)
                hit = at(tgt.parent if rp.endswith(".json") else tgt, name)  # O(P*d)
                if hit:  # O(1)
                    names.add(hit)  # O(1)
        cur, cfg_path = info["dir"], None  # O(1)
        while cfg_path is None:  # O(d) iterations
            if (cur / "tsconfig.json").is_file():  # O(1)
                cfg_path = cur / "tsconfig.json"  # O(1)
            elif cur == root or cur == cur.parent:  # O(1)
                break  # O(1)
            else:  # O(1)
                cur = cur.parent  # O(1)
        if cfg_path is not None:  # O(1)
            cfg = own if cfg_path.parent == info["dir"] else _ts_config(cfg_path)  # O(L*s)
            if cfg.get("paths"):  # O(1)
                table, anchor = cfg["paths"]  # O(1)
                base = cfg["base"] or anchor  # O(1)
                for targets in table.values():  # O(paths) iterations
                    for tg in (targets if isinstance(targets, list) else []):  # O(t) iterations
                        hit = at(base / tg.split("*", 1)[0], name) if isinstance(tg, str) else None  # O(P*d)
                        if hit:  # O(1)
                            names.add(hit)  # O(1)
            if names:  # O(1)
                found[name] = {"names": sorted(names), "config": cfg_path.relative_to(root).as_posix()}  # O(n)
    return found  # O(P)


TS_NAMED_IMPORT = re.compile(r"""^\s*import\s+(?:type\s+)?(?:[A-Za-z_$][\w$]*\s*,\s*)?\{([^{}]*)\}\s*from\s*['"]([^'"]+)['"]""", re.M)  # O(1)
TS_EXPORT_LIST = re.compile(r"^\s*export\s+(?:type\s+)?\{([^{}]*)\}", re.M)  # O(1)
TS_EXPORT_STAR = re.compile(r"""^\s*export\s+(?:type\s+)?\*\s*from\s*['"]([^'"]+)['"]""", re.M)  # O(1)


def _ts_spec_package(spec: str) -> str:  # O(s) the package a module specifier names
    return "/".join(spec.split("/")[:2 if spec.startswith("@") else 1])  # O(s)


def _ts_bound(names: str) -> set[str]:  # O(s) the names an import or export list binds (`A as X` binds X)
    return {words[-1] for part in names.split(",") if (words := part.split())}  # O(s)


def ts_import_issues(plan: Plan, root: Path) -> list[str]:  # O(files*s + pairs*types*pkgs) | a seam name declared in a workspace package the consumer's package does not depend on (#404)
    pkgs = ts_packages(root)  # O(F + M*s)
    if not pkgs:  # O(1)
        return []  # O(1)
    pairs = _seam_pairs(plan)  # O(n*q*cands)
    if not any(_ts_owned(t, root) for t, _s, _p, _q in pairs):  # O(pairs*o*s)
        return []  # O(pairs)
    links = tsconfig_allows(root, pkgs)  # O(P*(L*s + paths*P*d))
    owned = {t.id: sorted({n for n in (_target_of(f, pkgs) for f in _ts_owned(t, root)) if n}) for t in plan.tasks}  # O(n*o*P*d)
    by_type: dict[str, set[str]] = {}  # O(1)
    for t in plan.tasks:  # O(n) iterations
        for item in t.produces:  # O(q) iterations
            sig = parse_signature(item)  # O(s)
            tname = sig["cls"] if sig and sig["cls"] else (item if re.fullmatch(r"[A-Z]\w*", item) else None)  # O(1)
            if tname:  # O(1)
                by_type.setdefault(tname, set()).update(owned[t.id])  # O(o)
    chunks: dict[str, list[str]] = {}  # O(1)
    for cur, dirs, files in os.walk(root):  # O(F) iterations, one pruned walk for every package
        dirs[:] = sorted(d for d in dirs if d not in TS_SKIP)  # O(d log d)
        for fn in sorted(files):  # O(files) iterations
            f = Path(cur) / fn  # O(1)
            if f.suffix in TS_EXT and _ts_file(f.relative_to(root).as_posix()):  # O(s)
                name = _target_of(f, pkgs)  # O(P*d)
                if name:  # O(1)
                    chunks.setdefault(name, []).append(f.read_text(encoding="utf-8", errors="replace"))  # O(size)
    texts = {name: "\n".join(c) for name, c in chunks.items()}  # O(size)
    warns: list[str] = []  # O(1)
    seen: set[tuple[str, str, tuple[str, ...]]] = set()  # O(1)
    def may_import(importer: str, m: str) -> bool:  # O(deps + links)
        return m == importer or m in pkgs[importer]["deps"] or m in links.get(importer, {}).get("names", ())  # O(deps + links)

    def origin_unclear(importer: str, ty: str, mods: set[str]) -> bool:  # O(size) | a signature type whose origin is not clear and unreachable (#1318)
        if len(mods) >= 2:  # O(1)
            return True  # O(1)
        for names, spec in TS_NAMED_IMPORT.findall(texts.get(importer, "")):  # O(size) iterations
            src = _ts_spec_package(spec)  # O(s)
            if ty in _ts_bound(names) and (spec.startswith(".") or src not in mods or may_import(importer, src)):  # O(s)
                return True  # O(1)
        return any(any(ty in _ts_bound(names) for names in TS_EXPORT_LIST.findall(x))  # O(P*size)
                   or any(_ts_spec_package(spec) in mods for spec in TS_EXPORT_STAR.findall(x))  # O(size)
                   for name, x in texts.items() if may_import(importer, name))  # O(P*size)

    for t, sig, pid, psig in pairs:  # O(pairs) iterations
        groups = [(psig["name"], set(owned.get(pid, [])))]  # O(1)
        for ty in signature_types(psig):  # O(types) iterations
            rx = re.compile(r"^\s*export\s+(default\s+)?(declare\s+)?(abstract\s+)?(class|interface|type|enum|const\s+enum|function)\s+" + re.escape(ty) + r"\b", re.M)  # O(s)
            groups.append((ty, {n for n, x in texts.items() if rx.search(x)} | by_type.get(ty, set())))  # O(P*size)
        for i, (what, mods) in enumerate(groups):  # O(types) iterations
            for importer in owned.get(t.id, []):  # O(o) iterations
                deps = pkgs[importer]["deps"]  # O(1)
                key = (t.id, importer, tuple(sorted(mods)))  # O(m)
                if not mods or key in seen or any(may_import(importer, m) for m in mods):  # O(m)
                    continue  # O(m)
                if i and origin_unclear(importer, what, mods):  # group 0 is the producer's own name | O(P*size)
                    continue  # O(1)
                seen.add(key)  # O(1)
                order = ", ".join(getattr(deps, "order", sorted(deps))) or "none"  # O(deps)
                warns.append(f"WARNING: IMPORT: {t.id} consumes {sig['item']} from {pid}, but {what} is declared in {', '.join(sorted(mods))}, "  # O(s)
                             f"which package {importer} may not import ({pkgs[importer]['manifest']}) dependencies: {order}"  # O(deps)
                             + (f"; tsconfig ({links[importer]['config']}) allows: {', '.join(links[importer]['names'])}" if importer in links else ""))  # O(deps)
    return warns  # O(w)


def import_issues(plan: Plan, root: Path) -> list[str]:  # O(swift + python) | every stack's seam import warnings, each check isolated
    out: list[str] = []  # O(1)
    for check in (swift_import_issues, py_import_issues, ts_import_issues):  # O(1) iterations
        try:  # O(1)
            out.extend(check(plan, root))  # O(check)
        except (OSError, ValueError, TypeError, AttributeError, KeyError, configparser.Error):  # O(1)
            continue  # O(1) | one stack failing never hides another's warnings
    return out  # O(w)


def covers_entries(text: str) -> list[str]:  # O(s) one pass
    """Split a Covers value at , · ; outside double quotes; entries are lowercased without spaces, backticks and §."""
    out: list[str] = []  # O(1)
    cur: list[str] = []  # O(1)
    quoted = False  # O(1)
    if text.count('"') % 2:  # O(s) an unmatched quote is dropped, its text still splits
        i = text.rindex('"')  # O(s)
        text = text[:i] + text[i + 1:]  # O(s)
    for ch in text + ",":  # O(s)
        if ch == '"':  # O(1)
            quoted = not quoted  # O(1)
        elif ch in ",·;" and not quoted:  # O(1)
            e = "".join(cur).strip().strip("`§").strip().strip("`").lower()  # O(s)
            if e:  # O(1)
                out.append(e)  # O(1)
            cur = []  # O(1)
        else:  # O(1)
            cur.append(ch)  # O(1)
    return out  # O(1)


def spec_gaps(spec_text: str, plan: "Plan") -> list[str]:  # O(S*(d+covers) + C) total
    """Raw spec headings (levels 2-3) no task covers; a Covers entry naming a heading also covers every heading below it."""
    lines = spec_text.replace("\r\n", "\n").split("\n")  # O(S)
    flags, _ = scan_fences(lines)  # O(S)
    plan_l = plan.text.lower()  # O(C) a plain mention, a Covers line included, covers the heading itself, never its children
    covers = [c for t in plan.tasks for c in covers_entries(t.field_text("covers"))]  # O(n*k*s)

    def named(num: str | None, title: str) -> bool:  # O(covers) a Covers entry equals the title or holds the number
        return any((title and c == title) or (num and (num == c or num.startswith(c + "."))) for c in covers)  # O(covers)

    gaps: list[str] = []  # O(1)
    stack: list[tuple[int, bool]] = []  # O(1) stack: (level, covered-by-name)
    for ln, fenced in zip(lines, flags):  # O(S)
        m = None if fenced else re.match(r"^(#{1,6})\s+(.*?)\s*#*$", ln)  # O(s)
        if not m:  # O(1)
            continue  # O(1)
        level, raw = len(m.group(1)), m.group(2)  # O(1)
        while stack and stack[-1][0] >= level:  # O(d) a heading closes its level and deeper
            stack.pop()  # O(1)
        nm = re.match(r"^(?:§\s*)?(\d+(?:\.\d+)*)\.?(?:\s+(.*))?$", raw)  # O(s)
        num, title = (nm.group(1), nm.group(2) or "") if nm else (None, raw)  # O(1)
        title = title.strip().strip("`").lower()  # O(1)
        by_name = named(num, title)  # O(covers)
        exempt = title in SPEC_SKIP or re.match(r"(?:intent|decisions|validation|acceptance|open|out of scope|out-of-scope)[ (:]", title)  # O(K)
        if level in (2, 3) and not exempt:  # O(1)
            covered = by_name or any(s[1] for s in stack) or bool(title and title in plan_l)  # O(d)
            if not covered and num:  # O(1)
                covered = bool(re.search(rf"(?:§|section\s+|sec\.\s*)\s*{re.escape(num)}\b", plan_l))  # O(C) regex
            if not covered:  # O(1)
                gaps.append(raw)  # O(1)
        stack.append((level, by_name))  # O(1)
    return gaps  # O(1)


PLATFORM_IF_RE = re.compile(r"^\s*#(?:if|elseif)\b")  # O(1)
PLATFORM_COND_RE = re.compile(r"\b(os|canImport|targetEnvironment)\(([^()]*)\)")  # O(1)
PLATFORM_BUILD_RE = re.compile(r"-destination\b|\s-sdk\s|--swift-sdk\b|--triple\b")  # O(1)


def _platform_conds(lines: list[str]) -> list[str]:  # O(L*s) os/canImport/targetEnvironment conditions on #if/#elseif lines, first-seen order
    out: list[str] = []  # O(1)
    for ln in lines:  # O(L)
        if PLATFORM_IF_RE.match(ln):  # O(s)
            for kind, arg in PLATFORM_COND_RE.findall(ln):  # O(s)
                c = f"{kind}({arg.replace(' ', '')})"  # O(s)
                if c not in out:  # O(c)
                    out.append(c)  # O(1)
    return out  # O(1)


DEST_PLATFORM_RE = re.compile(r"platform=(macOS|iOS|tvOS|watchOS|visionOS)( Simulator)?")  # O(1)
DEST_FLAG_RE = re.compile(r"-destination\s+(?:'([^']*)'|\"([^\"]*)\"|(\S+))")  # O(1)
DEST_OS = {"macOS": ("os(macOS)", "canImport(AppKit)"), "iOS": ("os(iOS)", "canImport(UIKit)"),  # O(1)
           "tvOS": ("os(tvOS)", "canImport(UIKit)"), "watchOS": ("os(watchOS)", "canImport(WatchKit)"),  # O(1)
           "visionOS": ("os(visionOS)", "os(xrOS)", "canImport(UIKit)")}  # O(1)


def destination_conds(destination: str) -> set[str]:  # O(s) the #if conditions an xcodebuild destination compiles (#594)
    m = DEST_PLATFORM_RE.search(destination)  # O(s)
    if not m:  # O(1)
        return set()  # O(1)
    if m.group(1) == "macOS" and "Mac Catalyst" in destination:  # O(s)
        return {"os(iOS)", "targetEnvironment(macCatalyst)", "canImport(UIKit)"}  # O(1)
    out = set(DEST_OS[m.group(1)])  # O(1)
    if m.group(2):  # O(1)
        out.add("targetEnvironment(simulator)")  # O(1)
    return out  # O(1)


def host_conds() -> set[str]:  # O(1) the #if conditions a plain `swift build` compiles on this host (#1563)
    if sys.platform == "darwin":  # O(1)
        return destination_conds("platform=macOS")  # O(1)
    if sys.platform.startswith("linux"):  # O(1)
        return {"os(Linux)", "canImport(Glibc)"}  # O(1)
    return set()  # O(1)


def _test_full_ios(root: Path | None) -> bool:  # O(repo) the root's `.maxapp` `test_full` names iOS, so plain `maxapp test` builds it too (#1563)
    if root is None:  # O(1)
        return False  # O(1)
    import suite_stamp  # lazy | O(1)
    try:  # O(1)
        return suite_stamp.test_full_ios(root) is not None  # O(repo)
    except Exception:  # noqa: BLE001 | a missing git, an invalid .maxapp | O(1)
        return False  # O(1)


def _command_conds(cmd: str, root: Path | None = None) -> set[str]:  # O(s) the conditions the `swift test`/`swift build`/`maxapp test` segments of CMD compile (#1563)
    out: set[str] = set()  # O(1)
    import testcmd  # lazy | O(1)
    import ship_tool  # lazy | O(1)
    tool = ship_tool.name()  # O(1)
    for seg in testcmd._segments(cmd)[::2]:  # unquoted separators only; the operators sit between the segments | O(s)
        try:  # O(1)
            words = shlex.split(seg)  # O(s)
        except ValueError:  # O(1)
            words = seg.split()  # O(s)
        while words and re.fullmatch(r"[A-Za-z_]\w*=.*", words[0]):  # O(w)
            words.pop(0)  # O(1)
        head = [os.path.basename(w) for w in words[:2]]  # O(1)
        if head in (["swift", "test"], ["swift", "build"]) and not any(w.split("=", 1)[0] in ("--swift-sdk", "--triple") for w in words):  # O(w)
            out |= host_conds()  # O(1)
        elif tool is not None and head == [tool, "test"]:  # the configured ship tool's test command | O(1)
            if "--ios-only" not in words:  # O(w)
                out |= destination_conds("platform=macOS")  # O(1)
            if "--ios" in words or "--ios-only" in words or _test_full_ios(root):  # O(w)
                out |= destination_conds("platform=iOS Simulator")  # O(1)
    return out  # O(1)


def _covered_conds(root: Path | None) -> set[str]:  # O(m + f) the conditions the project's test command builds
    if root is None:  # O(1)
        return set()  # O(1)
    try:  # O(1)
        if str(SCRIPT_DIR) not in sys.path:  # O(1)
            sys.path.insert(0, str(SCRIPT_DIR))  # O(1)
        import testcmd  # lazy | O(1)
        spec = testcmd.resolve(root, ())  # O(m + f)
        dests = list(spec.get("destinations") or []) if spec else []  # O(d)
        for m in DEST_FLAG_RE.finditer((spec.get("command") or "") if spec else ""):  # O(s)
            dests.append(m.group(1) or m.group(2) or m.group(3))  # O(1)
        out: set[str] = set()  # O(1)
        out |= _command_conds((spec.get("command") or "") if spec else "", root)  # O(s)
        for d in dests:  # O(d)
            out |= destination_conds(str(d))  # O(s)
        return out  # O(d)
    except Exception:  # noqa: BLE001 | O(1)
        return set()  # O(1)


NEGATED_COND_RE = re.compile(r"!\s*(os|canImport|targetEnvironment)\(([^()]*)\)")  # O(1)


def platform_notes(plan: Plan, root: Path | None) -> list[str]:  # O(n*(text + files*size)) #516: code behind #if os(...) needs the other platform's build
    out: list[str] = []  # O(1)
    covered = _covered_conds(root)  # O(m + f)

    def open_conds(lines: list[str]) -> list[str]:  # O(L*s) conditions the test command does not build; a negated one is never covered
        neg = {f"{k}({a.replace(' ', '')})" for ln in lines if PLATFORM_IF_RE.match(ln) for k, a in NEGATED_COND_RE.findall(ln)}  # O(L*s)
        return [c for c in _platform_conds(lines) if c not in covered or c in neg]  # O(L*s)

    for t in plan.tasks:  # O(n)
        if t.status == "draft":  # O(k*s)
            continue  # O(1)
        conds = open_conds(t.text.splitlines())  # O(text)
        srcs: list[str] = []  # O(1)
        if root is not None and not t.repo:  # O(k*s)
            for ent in t.written_owns:  # O(o)
                if not ent.lower().endswith(".swift"):  # O(s)
                    continue  # O(1)
                try:  # O(1)
                    body = (root / ent).read_text(encoding="utf-8", errors="replace")  # O(size)
                except (OSError, ValueError):  # missing file, folder, bad path
                    continue  # O(1)
                found = open_conds(body.splitlines())  # O(size)
                if found:  # O(1)
                    srcs.append(ent)  # O(1)
                    conds.extend(c for c in found if c not in conds)  # O(c^2)
        if not conds:  # O(1)
            continue  # O(1)
        if t.features.get("tests") == "slow" and PLATFORM_BUILD_RE.search(t.text):  # O(text)
            continue  # O(1)
        if open_conds(t.text.splitlines()):  # O(text)
            srcs.append("task text")  # O(1)
        shown = ", ".join(conds[:3]) + (f" +{len(conds) - 3} more" if len(conds) > 3 else "")  # O(c)
        out.append(f"WARNING: PLATFORM: {t.id} has code behind #if {shown} ({', '.join(srcs)}); the project's test command does not build it: "  # O(s)
                   "put that platform's build in the task's steps or in its cmd=, joined with && (e.g. **Tests:** slow cmd=<tests> && xcodebuild build -destination 'generic/platform=iOS'), and set **Tests:** slow")  # O(1)
    return out  # O(1)


def tests_issues(plan: Plan, root: Path | None) -> list[Issue]:  # O(n*(o + p)) #475: a task whose verify paths the project's test command cannot run must name its own `cmd=`
    if root is None:  # O(1)
        return []  # O(1)
    out: list[Issue] = []  # O(1)
    for t in plan.tasks:  # O(n*s)
        cmd = None if t.status == "draft" else testcmd_task_command(t.field_text("tests"))  # O(s)
        if cmd and subprocess.run(["sh", "-n", "-c", cmd], capture_output=True, text=True).returncode != 0:  # O(s)
            out.append(Issue(f"TESTS: {t.id} cmd= is not valid shell: the whole rest of the Tests field runs in `sh`; "  # O(s)
                             "join steps with && and put prose in Notes", [t.id]))  # O(1)
    try:  # O(1)
        if str(SCRIPT_DIR) not in sys.path:  # O(1)
            sys.path.insert(0, str(SCRIPT_DIR))  # O(1)
        import testcmd  # lazy | O(1)
        spec = testcmd.resolve(root, ())  # O(m + f)
    except Exception:  # noqa: BLE001 | O(1)
        return out  # O(1)
    if not spec:  # O(1)
        return out  # O(1)
    for t in plan.tasks:  # O(n)
        if t.status == "draft" or t.repo or t.features.get("tests") == "build" or testcmd.task_command(t.field_text("tests")):  # O(k*s)
            continue  # O(1)
        bad = testcmd.unrunnable(spec, testcmd.verify_paths(t.owns))  # O(o)
        if not bad:  # O(1)
            continue  # O(1)
        runner = "pytest" if spec.get("python") else (spec.get("command") or "")[:60]  # O(1)
        ext = Path(bad[0]).suffix.lower()  # O(1)
        sug = {".sh": "bash", ".bash": "bash", ".zsh": "zsh", ".bats": "bats"}.get(ext)  # O(1)
        suggestion = f"{sug} {bad[0]}" if sug else (spec.get("command") or "<command>")  # O(1)
        more = f" (+{len(bad) - 3} more)" if len(bad) > 3 else ""  # O(1)
        out.append(Issue(f"TESTS: {t.id} verifies with {', '.join(bad[:3])}{more}, which the project's test command ({runner}) cannot run; "  # O(s)
                         f"name its command on the Tests line: **Tests:** {t.features.get('tests') or 'fast'} cmd={suggestion}", [t.id]))  # O(1)
    return out  # O(n)


def declared_types(plan: Plan) -> dict[str, set[str]]:  # O(n*q*s) type name -> ids of the tasks that declare it (#805)
    out: dict[str, set[str]] = {}  # O(1)
    for t in plan.tasks:  # O(n)
        for item in t.produces:  # O(q)
            sig = parse_signature(item)  # O(s)
            if sig and sig["cls"] and sig["member"] == "__init__":  # O(1)
                out.setdefault(sig["cls"], set()).add(t.id)  # O(1)
        for item in t.consumes:  # a by-name consume names a type its producer declares | O(q)
            m = re.match(rf"^([A-Z]\w*)\s+\(({TASK_ID}(?:\s*[,/]\s*{TASK_ID})*)\s*,\s*by name\b", strip_ticks(item))  # O(s)
            if m:  # O(1)
                out.setdefault(m.group(1), set()).update(re.findall(TASK_ID, m.group(2)))  # O(refs)
    return out  # O(1)


def types_issues(plan: Plan, graph: dict[str, list[str]], root: Path | None) -> list[Issue]:  # O(n*q*s + e*n) #805 a Produces type declared by a task the producer does not depend on
    try:  # O(1)
        if str(SCRIPT_DIR) not in sys.path:  # O(1)
            sys.path.insert(0, str(SCRIPT_DIR))  # O(1)
        import wave0  # lazy (wave0 imports this module) | O(1)
        stubbed = wave0.stubbed_ids(plan, root)  # O(n*q*s)
    except Exception:  # noqa: BLE001 | O(1)
        stubbed = set()  # O(1)
    decl, anc = declared_types(plan), ancestors(graph)  # O(n*q*s + e*n)
    out: list[Issue] = []  # O(1)
    for t in plan.tasks:  # O(n)
        if t.status == "draft" or t.id not in graph:  # O(1)
            continue  # O(1)
        for item in t.produces:  # O(q)
            sig = parse_signature(item)  # O(s)
            for name in (signature_types(sig) if sig else []):  # O(s)
                ds = sorted(decl.get(name, set()) - {t.id})  # O(d)
                if not ds or t.id in decl[name] or any(d in anc.get(t.id, ()) for d in ds) or any(d in stubbed and t.id not in anc.get(d, ()) for d in ds):  # O(d)
                    continue  # O(d)
                d = ds[0]  # O(1)
                if t.id in anc.get(d, ()):  # O(1)
                    msg = (f"TYPES: {t.id} Produces names {name}, which {d} declares, and {d} depends on {t.id}: "  # O(s)
                           f"declare {name} in {t.id} or in a task both depend on")  # O(1)
                else:  # O(1)
                    msg = (f"TYPES: {t.id} Produces names {name}, which {d} declares; {t.id} does not depend on {d} and no Wave 0 stub "  # O(s)
                           f"of {d} provides it: declare {name} in {t.id}, or add {d} --> {t.id}")  # O(1)
                if not any(str(i) == msg for i in out):  # O(out)
                    out.append(Issue(msg, [t.id]))  # O(1)
    return out  # O(n*q*s)


def no_command_warnings(plan: Plan, root: Path | None) -> list[str]:  # O(n*(o + k*s)) #566: no test command resolves and local tasks name no `cmd=`
    if root is None:  # O(1)
        return []  # O(1)
    try:  # O(1)
        if str(SCRIPT_DIR) not in sys.path:  # O(1)
            sys.path.insert(0, str(SCRIPT_DIR))  # O(1)
        import testcmd  # lazy | O(1)
        if testcmd.resolve(root, ()):  # O(m + f)
            return []  # O(1)
    except Exception:  # noqa: BLE001 | O(1)
        return []  # O(1)
    ids = [t.id for t in plan.tasks if not (t.status == "draft" or t.repo or t.features.get("tests") == "build"  # O(n*k*s)
                                            or testcmd.task_command(t.field_text("tests"))) and testcmd.verify_paths(t.owns)]  # O(n*o)
    if not ids:  # O(1)
        return []  # O(1)
    shown = ", ".join(ids[:5]) + (f" +{len(ids) - 5} more" if len(ids) > 5 else "")  # O(1)
    return [f"WARNING: TESTS: no test command resolves for this project; {shown} name no **Tests:** cmd=, "  # O(s)
            'so their sl run_tests --task stops with "no test command found": run /superlite:setup (it proposes the '  # O(1)
            "project's test command and writes .superlite/test-cmd.json) or name each task's command: **Tests:** fast cmd=<command>"]  # O(1)


UI_EXT = {".tsx", ".jsx", ".vue", ".svelte", ".html", ".css", ".scss", ".storyboard", ".xib", ".xaml"}  # O(1)
UI_CODE_EXT = {".swift", ".kt", ".dart", ".java"}  # O(1)
UI_STEMS = ("View", "Views", "Screen", "Scene", "Widget", "Cell", "Sheet", "Page", "Controller")  # O(1)
UI_DIRS = {"views", "ui", "screens", "widgets", "components", "pages"}  # O(1)
REACH_HEAD_RE = re.compile(r"^##\s+running-app checks\s*$", re.I)  # O(1)
REACH_LINE_RE = re.compile(r"^\s*[-*]\s+(C\d+)\s*:\s*(.*)$")  # O(1)
REACH_ARG_RE = re.compile(r"(?:^|[\s`(])--?[A-Za-z]")  # O(1)
REACH_FIXTURE_RE = re.compile(r"\bfixtures?\b", re.I)  # O(1)
REACH_URL_RE = re.compile(r"\b[a-z][\w+.-]*://|\blocalhost\b|(?:^|[\s`(])/[\w-]")  # O(1)
REACH_PATH_RE = re.compile(r"\s(?:>|->|\u2192|\u00bb)\s")  # O(1)
REACH_PREVIEW_RE = re.compile(r"\b(?:previews?|snapshots?)\b|#Preview", re.I)  # O(1)


def ui_file(path: str) -> bool:  # O(s) | a non-test file that draws a screen (#601)
    if str(SCRIPT_DIR) not in sys.path:  # O(1)
        sys.path.insert(0, str(SCRIPT_DIR))  # O(1)
    import testcmd  # lazy | O(1)
    p = path.replace("\\", "/")  # O(s)
    if testcmd.is_test_path(p):  # O(s)
        return False  # O(1)
    pp = Path(p)  # O(1)
    suf = pp.suffix.lower()  # O(1)
    if suf in UI_EXT:  # O(1)
        return True  # O(1)
    if suf in UI_CODE_EXT:  # O(1)
        return pp.stem.endswith(UI_STEMS) or any(d.lower() in UI_DIRS for d in p.split("/")[:-1])  # O(s)
    return False  # O(1)


PREVIEW_STEP_RE = re.compile(r"\bRenderPreview\b", re.I)  # O(1)
PREVIEW_RENDER_RE = re.compile(r"\brender(?:s|ed|ing)?\b", re.I)  # O(1)
PREVIEW_WORD_RE = re.compile(r"\bpreviews?\b|#Preview\b", re.I)  # O(1)
PREVIEW_POINTER_RE = re.compile(r"\bchecker\b|running-app checks?", re.I)  # O(1)
PREVIEW_SKIP_RE = re.compile(r"^\s*\*\*(?:Owns|Also-touches):\*\*", re.I)  # O(1)


def preview_warnings(plan: Plan, root: Path | None) -> list[str]:  # O(L*s) #910: a task step renders a preview in a linked worktree run
    if root is None:  # O(1)
        return []  # O(1)
    try:  # O(1)
        if str(SCRIPT_DIR) not in sys.path:  # O(1)
            sys.path.insert(0, str(SCRIPT_DIR))  # O(1)
        import fleet_mcp  # lazy | O(1)
        main = fleet_mcp.worktree_previews(root)  # O(n + f)
    except Exception:  # noqa: BLE001 | O(1)
        return []  # O(1)
    if main is None:  # O(1)
        return []  # O(1)
    out: list[str] = []  # O(1)
    for t in plan.tasks:  # O(n)
        if t.status == "draft":  # O(k*s)
            continue  # O(1)
        for i in range(t.line + 1, t.line + len(t.text.split("\n"))):  # O(block)
            if i >= len(plan.lines) or plan.fenced[i] or PREVIEW_SKIP_RE.match(plan.lines[i]):  # O(s)
                continue  # O(1)
            ln = plan.lines[i]  # O(1)
            hit = PREVIEW_STEP_RE.search(ln) or (PREVIEW_RENDER_RE.search(ln) and PREVIEW_WORD_RE.search(ln))  # O(s)
            if not hit or PREVIEW_POINTER_RE.search(ln):  # O(s)
                continue  # O(1)
            snip = " ".join(ln.split())  # O(s)
            snip = snip if len(snip) <= 60 else snip[:57] + "..."  # O(1)
            out.append(f'WARNING: PREVIEW: {t.id} names a preview render as a step ("{snip}"), but this run is a linked worktree: '  # O(s)
                       f"RenderPreview renders the workspace Xcode has open, the main checkout {main}; drop the step and list the view "
                       "under ## Running-app checks as - C<n>: <view>; reach: preview <name>; see: <what must show>, which the checker "
                       "renders into .superlite/render/")  # O(s)
            break  # O(1)
    return out  # O(n)


def reach_warnings(plan: Plan, root: Path | None) -> list[str]:  # O(L*s + n*o) #601: a Running-app check names no way in
    if not any(t.status != "draft" and any(ui_file(e) for e in t.owns) for t in plan.tasks):  # O(n*o*s)
        return []  # O(1)
    launch: dict[str, Any] = {}  # O(1)
    if root is not None:  # O(1)
        try:  # O(1)
            import testcmd  # lazy | O(1)
            cfg, source, _ = testcmd.config_source(root)  # O(m + f)
            if cfg and source == "test-cmd.json" and isinstance(cfg.get("launch"), dict):  # O(1)
                launch = cfg["launch"]  # O(1)
        except Exception:  # noqa: BLE001 | O(1)
            launch = {}  # O(1)
    ids = re.compile(r"\b(?:" + "|".join(re.escape(t.id) for t in plan.tasks) + r")\b") if plan.tasks else None  # O(n)
    out: list[str] = []  # O(1)
    inside = False  # O(1)
    for i, ln in enumerate(plan.lines):  # O(L)
        if plan.fenced[i]:  # O(1)
            continue  # O(1)
        if re.match(r"^#{1,2}\s", ln):  # O(s)
            inside = bool(REACH_HEAD_RE.match(ln))  # O(s)
            continue  # O(1)
        m = REACH_LINE_RE.match(ln) if inside else None  # O(s)
        if not m:  # O(1)
            continue  # O(1)
        cid, parts = m.group(1), [x.strip() for x in m.group(2).split(";")]  # O(s)
        target = parts[0]  # O(1)
        reach = next((x[6:].strip() for x in parts[1:] if x.lower().startswith("reach:")), None)  # O(s)
        if reach is None:  # O(1)
            out.append(f"WARNING: REACH: {cid} has no reach: part; name how the checker reaches the state (writing-plans: Reach)")  # O(s)
            continue  # O(1)
        task = bool(ids and ids.search(reach))  # O(s)
        preview = bool(REACH_PREVIEW_RE.search(reach))  # O(s)
        way = task or any(r.search(reach) for r in (REACH_ARG_RE, REACH_FIXTURE_RE, REACH_URL_RE, REACH_PATH_RE, REACH_PREVIEW_RE))  # O(s)
        if not way:  # O(1)
            out.append(f'WARNING: REACH: {cid} reach "{reach}" names no launch argument, fixture, URL, UI path, preview or task; '  # O(s)
                       "name the way in, or add a task that makes the state reachable and name it (reach: -fixture empty-inbox (T4))")  # O(1)
        if preview or task:  # O(1)
            continue  # O(1)
        for key, val in launch.items():  # O(k)
            if isinstance(val, dict) and val.get("worker") is False and re.search(rf"\b{re.escape(str(key))}\b", f"{target} {reach}", re.I):  # O(s)
                out.append(f'WARNING: REACH: {cid} runs on {key}, which test-cmd.json "launch" marks "worker": false, and its reach names no '  # O(s)
                           "preview or task; reach it through a preview, or add a task that makes it reachable another way and name it")  # O(1)
    return out  # O(w)


def owns_link_warnings(plan: Plan, root: Path | None) -> list[str]:  # O(n*o) #596: an Owns entry that is a symlink names its target
    if root is None:  # O(1)
        return []  # O(1)
    out: list[str] = []  # O(1)
    real_root = os.path.realpath(root)  # O(d)
    for t in plan.tasks:  # O(n)
        if t.status == "draft":  # O(k*s)
            continue  # O(1)
        for ent in t.owns:  # O(o)
            if any(c in ent for c in "*?["):  # O(s)
                continue  # O(1)
            link = Path(root) / ent.rstrip("/")  # O(s)
            if not os.path.islink(link):  # O(1)
                continue  # O(1)
            real = os.path.realpath(link)  # O(d)
            rel = Path(os.path.relpath(real, real_root)).as_posix()  # O(d)
            if rel.split("/")[0] == ".." or os.path.isabs(rel):  # O(1)
                out.append(f"WARNING: OWNS: {t.id} owns {ent}, a symlink to {real} outside the repository; "  # O(s)
                           "edits through it are never committed, so own a file inside the repository")  # O(1)
            else:  # O(1)
                out.append(f"WARNING: OWNS: {t.id} owns {ent}, a symlink to {rel}; commit_task counts the target as owned, "  # O(s)
                           f"but name {rel} in Owns so review and lint see the file the task edits")  # O(1)
    return out  # O(w)


def subject_warnings(plan: Plan, root: Path | None) -> list[str]:  # O(n*f) #911: mixed per-task tracker keys, unset commit subject template fields
    try:  # O(1)
        import autocommit  # lazy | O(1)
        tasks = [t.id for t in plan.tasks if t.status != "draft" and t.id != "T0"]  # O(n)
        tpl = autocommit.subject_template(str(plan.path) if plan.path else None, str(root) if root else str(plan.path.parent if plan.path else Path.cwd()))  # O(f)
        infos = autocommit.plan_tasks(str(plan.path)) if plan.path else None  # O(L)
        rt = str(root) if root else str(plan.path.parent if plan.path else Path.cwd())  # O(1)
        wants = {i: [n for n in autocommit.template_fields(autocommit.subject_template(str(plan.path) if plan.path else None, rt, (infos or {}).get(i))) if n not in ("tid", "title", "ticket")] for i in tasks}  # each task's own template fields | O(n*f)
        names = ["ticket"] + list(dict.fromkeys([n for n in autocommit.template_fields(tpl) if n not in ("tid", "title", "ticket")] + [n for w in wants.values() for n in w]))  # O(n*f)
        head, tv = autocommit.field_values(str(plan.path) if plan.path else None, names)  # O(n*f)
    except Exception:  # O(1)
        return []  # O(1)

    def ids(lst: list[str]) -> str:  # O(1)
        return ", ".join(lst[:5]) + (f" +{len(lst) - 5} more" if len(lst) > 5 else "")  # O(1)

    out: list[str] = []  # O(1)
    if "ticket" not in head:  # O(1)
        has = [i for i in tasks if tv.get(i, {}).get("ticket")]  # O(n)
        bare = [i for i in tasks if i not in has]  # O(n)
        if has and bare:  # O(1)
            one = len(bare) == 1  # O(1)
            out.append(f"WARNING: TICKET: {ids(bare)} {'has' if one else 'have'} no **Ticket:** while {ids(has)} "  # O(1)
                       f"{'has' if len(has) == 1 else 'have'} one and the plan header has none; "  # O(1)
                       "give each task its key, or put one **Ticket:** in the plan header")  # O(1)
    for n in names[1:]:  # O(f)
        if n in head:  # O(1)
            continue  # O(1)
        miss = [i for i in tasks if n in wants.get(i, []) and not tv.get(i, {}).get(n)]  # O(n)
        if miss:  # O(1)
            one = len(miss) == 1  # O(1)
            out.append(f"WARNING: COMMIT: {ids(miss)} {'has' if one else 'have'} no **{n[0].upper() + n[1:]}:** for {{{n}}} "  # O(1)
                       f"in the commit subject template; {'its subject leaves' if one else 'their subjects leave'} it out "  # O(1)
                       "(set it on the task or in the plan header)")  # O(1)
    return out  # O(w)


def prime_warnings(plan: Plan) -> list[str]:  # O(L) #1380: Global constraints edited after build_prime wrote the prime
    try:  # O(1)
        import build_prime  # lazy | O(1)
        stale = bool(plan.path) and build_prime.prime_stale(str(plan.path))  # O(L)
    except Exception:  # O(1)
        return []  # O(1)
    if not stale:  # O(1)
        return []  # O(1)
    return [f"WARNING: PRIME: Global constraints changed since build_prime wrote prime.md; run build_prime --plan {plan.path} again and tell each primed worker to re-read it (sl task Tn prints the current constraints meanwhile)"]  # O(1)


def pythonpath_warnings(plan: Plan, root: Path | None) -> list[str]:  # O(n*o*d) #712: owned package files commit_task cannot import by their package name
    if root is None:  # O(1)
        return []  # O(1)
    live = [t for t in plan.tasks if t.status != "draft"]  # O(n)
    if not any(e.endswith(".py") for t in live for e in t.owns):  # O(n*o)
        return []  # O(n*o)
    import pyroots  # lazy: keeps lint's import cost off plans without Python | O(1)
    import commit_task as ct  # lazy: commit_task imports this module | O(1)
    roots = pyroots.import_roots(root, str(plan.path) if plan.path else None)  # O(d*p)
    packages = {e for t in plan.tasks for e in t.owns if e.endswith("__init__.py")}  # O(n*o)
    out: list[str] = []  # O(1)
    for t in live:  # O(n)
        hits: list[tuple[str, str]] = []  # O(1)
        for ent in t.owns:  # O(o)
            if any(c in ent for c in "*?[") or not ent.endswith(".py") or not ct.is_module(ent):  # O(s)
                continue  # O(1)
            d = pyroots.owned_hint(root, ent, roots, packages)  # O(d)
            if d is not None:  # O(1)
                hits.append((ent, d))  # O(1)
        if not hits:  # O(1)
            continue  # O(1)
        more = f" and {len(hits) - 1} more" if len(hits) > 1 else ""  # O(1)
        out.append(f"WARNING: PYTHONPATH: {t.id} owns {hits[0][0]}{more}, not importable by their own package name from the repo root, "  # O(s)
                   f"src/ or a pythonpath root; commit_task's import check fails on them unless you {pyroots.advice(root, [d for _, d in hits])}")  # O(k)
    return out  # O(w)


INDEX_LINK_RE = re.compile(r"\]\((?:\./)?([^()#\s/]+\.md)(?:#[^()\s]*)?\)")  # O(1) a markdown link to a note in the same folder


def index_warnings(plan: Plan, root: Path | None) -> list[str]:  # O(n*(o + a + size)) #1592: a new note whose folder index the task does not own
    if root is None:  # O(1)
        return []  # O(1)
    if str(SCRIPT_DIR) not in sys.path:  # O(1)
        sys.path.insert(0, str(SCRIPT_DIR))  # O(1)
    import next_tasks  # lazy | O(1)
    out: list[str] = []  # O(1)
    for t in plan.tasks:  # O(n)
        if t.status == "draft" or t.repo:  # O(k*s)
            continue  # O(1)
        held = list(t.owns)  # O(k*s*A)
        for raw in t.fields.get("also-touches", []):  # O(k)
            for part in split_top_level(raw):  # O(s)
                part = strip_ticks(part.lstrip("-* ").strip())  # O(s)
                held.extend(expand_braces(part) if part else [])  # O(A)
        by_dir: dict[str, list[str]] = {}  # O(1)
        for ent in t.owns:  # O(o)
            d, _, name = ent.rpartition("/")  # O(s)
            if not d or any(c in ent for c in "*?[{") or not name.lower().endswith(".md") or name in ("index.md", "README.md"):  # O(s)
                continue  # a root note, a glob or an index is no new note | O(1)
            if (Path(root) / ent).exists():  # O(1)
                continue  # O(1)
            by_dir.setdefault(d, []).append(ent)  # O(1)
        for d, new in by_dir.items():  # O(d)
            idx = next((f"{d}/{n}" for n in ("index.md", "README.md") if (Path(root) / d / n).is_file()), None)  # index.md wins | O(1)
            if idx is None or next_tasks.owns_match(idx, held):  # O(o)
                continue  # O(1)
            try:  # O(1)
                body = (Path(root) / idx).read_text(encoding="utf-8", errors="replace")  # O(size)
            except (OSError, ValueError):  # O(1)
                continue  # O(1)
            if not any((Path(root) / d / n).is_file() and f"{d}/{n}" not in new for n in INDEX_LINK_RE.findall(body)):  # O(size)
                continue  # the index links no sibling note, so it is no note index | O(1)
            out.append(f"WARNING: INDEX: {t.id} creates {', '.join(new)} but does not own {idx}, which links the other notes in {d}/; "  # O(s)
                       f"a notes check reports a new note as unlinked until the index links it: add {idx} to {t.id}'s Owns")  # O(1)
    return out  # O(w)


def also_touches_warnings(plan: Plan) -> list[str]:  # O(n*a*n) #596: Also-touches entries the task owns, nobody owns, or whose owner does not depend on the task
    try:  # O(1)
        anc = ancestors(parse_taskgraph(plan))  # O(e*n)
    except PlanError:  # O(1)
        anc = {}  # O(1)
    live = [t for t in plan.tasks if t.status != "draft"]  # O(n)
    out: list[str] = []  # O(1)
    for t in live:  # O(n)
        mine = set(t.owns)  # O(k*s*A)
        for raw in t.fields.get("also-touches", []):  # O(k)
            for part in split_top_level(raw):  # O(s)
                part = strip_ticks(part.lstrip("-* ").strip())  # O(s)
                for ent in (expand_braces(part) if part else []):  # O(A)
                    if ent in mine:  # O(1)
                        out.append(f"WARNING: ALSO-TOUCHES: {t.id} lists {ent}, which it owns already; drop it from Also-touches")  # O(s)
                        continue  # O(1)
                    owners = [u.id for u in live if u is not t and ent in u.owns]  # O(n*o)
                    if not owners:  # O(1)
                        out.append(f"WARNING: ALSO-TOUCHES: {t.id} lists {ent}, which no task owns; put it in {t.id}'s Owns "  # O(s)
                                   "(Also-touches is for a file a later task owns)")  # O(1)
                    for u in owners:  # O(n)
                        if t.id not in anc.get(u, set()):  # O(1)
                            out.append(f"WARNING: ALSO-TOUCHES: {t.id} lists {ent}, owned by {u}, which does not depend on {t.id}; "  # O(s)
                                       f"Also-touches is for a file a later task owns (an edge {t.id} --> {u}), so add that edge or move the edit to {u}")  # O(1)
    return out  # O(w)


def removes_warnings(plan: Plan) -> list[str]:  # O(E*P*m + e*n) #1204: Removes entries without a producer, or whose producer the remover does not depend on
    removers = {t.id for t in plan.tasks if t.status != "draft" and t.fields.get("removes")}  # O(n*k*s)
    if not removers or plan.path is None:  # O(1)
        return []  # O(1)
    import pt_review  # lazy: only a plan with a Removes field needs it | O(1)
    try:  # O(1)
        hits = pt_review.removes_hits(pt_review.parse_plan(plan.path))  # O(W + L*m + H^2 + E*P*m)
    except (pt_review.ToolError, OSError, ValueError):  # O(1)
        return []  # O(1)
    try:  # O(1)
        anc = ancestors(parse_taskgraph(plan))  # O(e*n)
    except PlanError:  # O(1)
        anc = {}  # O(1)
    out: list[str] = []  # O(1)
    for remover, name, producer, found in hits:  # O(E)
        if remover not in removers:  # a draft task's entry | O(1)
            continue  # O(1)
        if not found:  # O(1)
            where = f"{producer}'s Produces does not declare" if producer else "no other task's Produces declares"  # O(1)
            out.append(f"WARNING: REMOVES: {remover} lists {name}, which {where}; "  # O(s)
                       "name a Produces item of the task that adds it")  # O(1)
        for tp in found:  # O(P)
            if tp not in anc.get(remover, set()):  # O(1)
                out.append(f"WARNING: REMOVES: {remover} lists {name} from {tp}, but {remover} does not depend on {tp}; "  # O(s)
                           f"add the edge {tp} --> {remover} so the removal lands after it")  # O(1)
    return out  # O(w)


REVIEW_SNIPPETS_MAX = 4  # O(1)
REVIEW_SNIPPET_LINES = 15  # O(1)
REVIEW_SECTION = "key code changes"  # O(1)
REVIEW_HEAD_RE = re.compile(r"^##\s+(.*?)\s*#*\s*$")  # O(1)
REVIEW_END_RE = re.compile(r"^#{1,2}\s")  # O(1)


def is_review_plan(path: str | Path | None) -> bool:  # O(s)
    return bool(path) and Path(path).name.lower().endswith(".review.md")  # O(s)


def lint_review_plan(plan: Plan, spec: str | None = None) -> tuple[list[str], list[str]]:  # O(L + b) total
    issues: list[str] = []  # O(1)
    secs: list[list[int]] = []  # [start, end) 0-based line indexes | O(1)
    for i, ln in enumerate(plan.lines):  # O(L)
        if plan.fenced[i]:  # O(1)
            continue  # O(1)
        if secs and secs[-1][1] < 0 and REVIEW_END_RE.match(ln):  # O(s)
            secs[-1][1] = i  # O(1)
        m = REVIEW_HEAD_RE.match(ln)  # O(s)
        if m and heading_phrase(m.group(1)) == REVIEW_SECTION:  # O(s)
            secs.append([i, -1])  # O(1)
    for s in secs:  # O(sections)
        if s[1] < 0:  # O(1)
            s[1] = len(plan.lines)  # O(1)
    if len(secs) > 1:  # O(1)
        at = ", ".join(str(s[0] + 1) for s in secs)  # O(sections)
        issues.append(f"REVIEW: ## Key code changes appears {len(secs)} times (lines {at}); keep one section")  # O(sections)
    per_sec = [0] * len(secs)  # O(sections)
    snippets: list[Any] = []  # O(1)
    outside: list[Any] = []  # O(1)
    for b in plan.blocks:  # O(b)
        if len(b.content) == b.end - b.start:  # unterminated | O(1)
            issues.append(f"REVIEW: code fence at line {b.start + 1} is never closed")  # O(1)
            continue  # O(1)
        if (b.info.split() or [""])[0].lower() == "mermaid":  # O(s)
            continue  # O(1)
        k = next((j for j, s in enumerate(secs) if s[0] < b.start < s[1]), -1)  # O(sections)
        if k < 0:  # O(1)
            outside.append(b)  # O(1)
        else:  # O(1)
            per_sec[k] += 1  # O(1)
            snippets.append(b)  # O(1)
    for s, n in zip(secs, per_sec):  # O(sections)
        if n == 0:  # O(1)
            issues.append(f"REVIEW: ## Key code changes (line {s[0] + 1}) holds no snippet; add 1 to 4 fenced snippets or drop the section")  # O(1)
    if len(snippets) > REVIEW_SNIPPETS_MAX:  # O(1)
        at = ", ".join(str(b.start + 1) for b in snippets)  # O(b)
        issues.append(f"REVIEW: ## Key code changes holds {len(snippets)} snippets; the cap is {REVIEW_SNIPPETS_MAX} (snippets at lines {at})")  # O(b)
    for b in snippets:  # O(b)
        if len(b.content) > REVIEW_SNIPPET_LINES:  # O(1)
            issues.append(f"REVIEW: snippet at line {b.start + 1} in ## Key code changes has {len(b.content)} lines; the cap is {REVIEW_SNIPPET_LINES}")  # O(1)
    for b in outside:  # O(b)
        issues.append(f"REVIEW: code block at line {b.start + 1} is outside ## Key code changes; a review plan holds code only there")  # O(1)
    coverage = load_coverage()  # O(1)
    sp = Path(spec) if spec else None  # O(1)
    off = False  # O(1)
    try:  # O(1)
        off = bool(sp and sp.is_file() and coverage.coverage_off(sp.read_text(encoding="utf-8-sig")))  # a spec's **Coverage:** off switches the check off | O(L + S)
    except (OSError, ValueError) as e:  # an unreadable or non-UTF-8 spec is a diagnostic, not a traceback; UnicodeDecodeError is a ValueError | O(1)
        issues.append(f"REVIEW: spec not readable: {sp} ({type(e).__name__})")  # O(1)
        off = True  # the coverage check needs the spec's switch, so it is skipped | O(1)
    if not off:  # O(1)
        try:  # O(1)
            croot = stable_root(str(plan.path)) if plan.path else None  # O(d)
        except (OSError, ValueError):  # O(1)
            croot = None  # O(1)
        issues.extend(coverage.check(plan.text, None, croot)[0])  # check reads the plan's own off switch; the one-page form has no Coverage section, so its note is dropped | O(L + K*R)
    return issues, []  # O(1)


def lint_plan(plan: Plan, args: argparse.Namespace) -> tuple[list[str], list[str]]:  # O(n^2*k*s + e*n + C*P + n*p + merge/simulate) total
    issues: list[str] = []  # O(1)
    warnings: list[str] = []  # O(1)
    ids = [t.id for t in plan.tasks]  # O(n)
    for tid in sorted({i for i in ids if ids.count(i) > 1}, key=nkey):  # O(n^2) ids.count per distinct id; hotspot
        issues.append(Issue(f"duplicate task heading {tid}", [tid]))  # O(1)
    if not plan.tasks:  # O(1)
        issues.append(Issue("no task headings (### T1 ..., ### S1 ...: 1-3 capital letters and a number) found", scope="plan"))  # O(1)

    # placeholders (outside code fences and draft task blocks)
    draft_lines: set[int] = set()  # O(1)
    for t in plan.tasks:  # O(n) iterations
        if t.status == "draft":  # O(k*s)
            draft_lines.update(range(t.line, t.line + t.text.count("\n") + 1))  # O(lines of the block)
    for i, ln in enumerate(plan.lines):  # O(L) iterations
        if plan.fenced[i] or i in draft_lines:  # O(1)
            continue  # O(1)
        bare = re.sub(r"`[^`\n]*`", "", ln)  # text inside backticks is quoted, not a placeholder | O(s)
        for pat, label in PLACEHOLDERS:  # O(P) iterations, P=7 patterns
            if re.search(pat, bare, re.I):  # O(s) regex per pattern
                owner = [t.id for t in plan.tasks if t.line <= i + 1 <= t.line + t.text.count("\n") + 1]  # O(n)
                issues.append(Issue(f"placeholder {label} at line {i + 1}", owner, "task" if owner else "plan"))  # O(1)

    if plan.path:  # a plan built from text has no project to measure against (#1086) | O(1)
        import fleet_io  # noqa: E402 | lazy | O(1)
        oroot = stable_root(str(plan.path))  # O(d)
        import backlog_brief  # noqa: E402 | lazy: it imports this module | O(1)
        import fleet  # noqa: E402 | lazy | O(1)
        import wave0  # noqa: E402 | lazy: it imports this module | O(1)
        try:  # O(1)
            sent = dispatched_tasks(oroot / ".superlite")  # a dispatched task's text cannot change, so its paths are not the plan's to fix (#1562) | O(c)
        except (OSError, ValueError):  # O(1)
            sent = set()  # O(1)
        frozen_lines = {i for t in plan.tasks if t.id in sent for i in range(t.line, t.line + t.text.count("\n") + 1)}  # Task.line is the 0-based heading index | O(L)
        in_block = {i for t in plan.tasks for i in range(t.line, t.line + t.text.count("\n") + 1)}  # O(L)
        fenced_text = {ln.rstrip() for i, ln in enumerate(plan.lines) if plan.fenced[i]}  # O(L)
        gc = "\n".join(ln for ln in wave0.constraint_lines(plan) if ln in fenced_text)  # only a fenced constraint line carries a shared path | O(L)
        gc_locks = backlog_brief.lock_args(gc)  # O(L)
        gc_toks = {m.rstrip("./") for m in fleet.OUT_TOKEN.findall(gc)}  # the paths the Global constraints name | O(L)
        seen: set[str] = set()  # O(1)
        for i, ln in enumerate(plan.lines):  # O(L) iterations
            if plan.fenced[i] or i in frozen_lines:  # O(1)
                continue  # O(1)
            for tok in fleet_io.brief_outside(ln, oroot, oroot / ".superlite"):  # O(s)
                if i in in_block and tok.rstrip("./") in gc_toks and backlog_brief.is_shared_path(tok.rstrip("./"), os.path.normpath(os.path.expanduser(tok.rstrip("./"))), gc_locks):  # O(s)
                    continue  # a shared lock path the Global constraints carry stays as written (#1279, #1562) | O(1)
                if tok not in seen:  # O(1)
                    seen.add(tok)  # O(1)
                    warnings.append(f"WARNING: OUTSIDE: line {i + 1} names a path outside the project: {tok}; plan text reaches worker briefs (Global constraints, the review packet) and the #1015 check refuses it there: copy the file into {oroot / '.superlite'}/briefs/ and name the copy, or drop the path (#1086)")  # O(1)

    for t in plan.tasks:  # O(n) iterations
        if not t.has_features and t.stated_time is None:  # O(k*s)
            warnings.append(f"WARNING: {t.id} has no features (Components, LOC owned, Tests) and no Est. time; "  # O(1)
                            "the predictor will use defaults")  # O(1)

    # Owns present, parallel tasks do not share files
    graph = None  # O(1)
    try:  # O(1)
        graph = parse_taskgraph(plan)  # O(L*s + R*M + e log n)
    except PlanError as exc:  # O(1)
        issues.append(Issue(f"taskgraph: {exc}", scope="plan"))  # O(1)
    reserved: set[str] = set()  # the build report pair `sl finish` writes next to the plan | O(1)
    if plan.path:  # O(1)
        try:  # O(1)
            import report  # O(1) lazy
            root = stable_root(str(plan.path))  # O(d)
            reserved = {p.relative_to(root).as_posix() for p in report.stored_paths(str(plan.path))}  # O(1)
        except Exception:  # plan outside the root or no state dir: nothing reserved | O(1)
            reserved = set()  # O(1)
    for t in plan.tasks:  # O(n) iterations
        if not t.written_owns:  # O(k*s*A)
            issues.append(Issue(f"{t.id}: no **Owns:** line", [t.id]))  # O(1)
            continue  # O(1)
        folder = ""  # folder of the last path entry before a bare name | O(1)
        prev = ""  # last path entry as written | O(1)
        for raw in t.fields.get("owns", []):  # O(k) iterations
            for part in split_top_level(raw):  # O(parts) iterations
                ent = strip_ticks(re.sub(r"\s+\([^)]*\)\s*$", "", strip_ticks(re.sub(r"^[-*]\s+", "", part.strip()))).strip())  # drop a trailing (note), then the ticks around the path | O(s)
                if not t.repo and ent.removeprefix("./") in reserved:  # O(s)
                    issues.append(Issue(f"{t.id}: Owns `{ent}` is the build report `sl finish` writes; give the task's own report another name (e.g. `<stem>.report.md`)", [t.id]))  # O(1)
                if not ent or re.search(r"[*?\[{]", ent):  # globs and braces are not bare names | O(s)
                    continue  # O(1)
                if "/" in ent:  # O(1)
                    prev = ent  # O(1)
                    folder = ent.rsplit("/", 1)[0] if not ent.endswith("/") else ""  # O(s)
                elif folder and not (plan.path and ((repo_root(str(plan.path), t.repo["root"]) if t.repo else stable_root(str(plan.path))) / ent).exists()):  # O(d) existing root file is fine
                    issues.append(Issue(f"{t.id}: Owns entry `{ent}` has no folder (after `{prev}`); write the full path (`{folder}/{ent}`) or list root-level files before paths", [t.id]))  # O(1)
    if graph:  # O(1)
        anc = ancestors(graph)  # O(e*n)
        for a_i, a in enumerate(plan.tasks):  # O(n) iterations
            for b in plan.tasks[a_i + 1:]:  # O(n) iterations; n^2 pairs total
                if a.id in graph and b.id in graph and a.id not in anc[b.id] and b.id not in anc[a.id]:  # O(1)
                    shared = sorted({o for r, o in {(_repo_key(plan, a), o) for o in a.written_owns} & {(_repo_key(plan, b), o) for o in b.written_owns}})  # O(k*s*A) re-parses owns per pair; hotspot
                    if shared:  # O(1)
                        issues.append(Issue(f"{a.id} and {b.id} can run in parallel but both own {', '.join(shared)}", [a.id, b.id]))  # O(1)

    issues.extend(repo_issues(plan))  # O(n*k*s)

    # Consumes / Produces consistency
    produced: dict[str, list[tuple[str, dict[str, Any]]]] = {}  # O(1)
    for t in plan.tasks:  # O(n) iterations
        for item in t.produces:  # O(q) iterations; produces O(k*s)
            sig = parse_signature(item)  # O(s)
            if sig:  # O(1)
                produced.setdefault(sig_key(sig), []).append((t.id, sig))  # O(1)
    for t in plan.tasks:  # O(1)
        for item in t.consumes:  # O(q) iterations
            sig = parse_signature(item)  # O(s)
            if not sig:  # O(1)
                continue  # O(1)
            ref = re.search(REF_TAIL, strip_ticks(item))  # O(s)
            refs = re.findall(TASK_ID, ref.group(1)) if ref else []  # O(s)
            cands = produced.get(sig_key(sig), [])  # O(1)
            if refs:  # O(1)
                cands = [c for c in cands if c[0] in refs]  # O(cands*refs)
            if not cands:  # O(1)
                where = f" from {'/'.join(refs)}" if refs else ""  # O(1)
                issues.append(Issue(f"{t.id} consumes {sig['name']}{where}, but no Produces line defines it; name it on a task's "  # O(1)
                                    "Produces line, mark code that exists before the run (existing), or drop the entry", [t.id]))
                continue  # O(1)
            ok = False  # O(1)
            for pid, psig in cands:  # O(cands) iterations
                same_params = param_names(psig["args"]) == param_names(sig["args"])  # O(s)
                same_ret = not (psig["ret"] and sig["ret"]) or re.sub(r"\s+", "", psig["ret"]) == re.sub(r"\s+", "", sig["ret"])  # O(s)
                if same_params and same_ret:  # O(1)
                    ok = True  # O(1)
                    break  # O(1)
            if not ok:  # O(1)
                pid, psig = cands[0]  # O(1)
                issues.append(Issue(f"{t.id} consumes {sig_line(sig)} but {pid} produces {sig_line(psig)}", [t.id]))  # O(s)

    try:  # a SwiftPM import gap is a warning, never an issue; a parser miss must not block a task (#388) | O(1)
        if plan.path:  # O(1)
            warnings.extend(import_issues(plan, stable_root(str(plan.path))))  # O(T*d + files*s)
    except (OSError, ValueError):  # O(1)
        pass  # O(1)
    try:  # #516 Swift code behind #if os(...) needs a second platform build | O(1)
        warnings.extend(platform_notes(plan, stable_root(str(plan.path)) if plan.path else None))  # O(n*(text + files*size))
    except (OSError, ValueError):  # O(1)
        pass  # O(1)
    try:  # #493 another open run owns the same files | O(1)
        if plan.path:  # O(1)
            warnings.extend(cross_run_warnings(plan))  # O(r*n*k)
    except Exception:  # O(1) warn only
        pass  # O(1)
    try:  # #475 a task whose tests the project's runner cannot run names its command | O(1)
        issues.extend(tests_issues(plan, stable_root(str(plan.path)) if plan.path else None))  # O(n*(o + p))
    except (OSError, ValueError):  # O(1)
        pass  # O(1)
    try:  # #805 a Produces type declared by a task the producer does not depend on | O(1)
        if graph:  # O(1)
            issues.extend(types_issues(plan, graph, stable_root(str(plan.path)) if plan.path else None))  # O(n*q*s + e*n)
    except (OSError, ValueError):  # O(1)
        pass  # O(1)
    try:  # #566 no test command at all: one warning naming setup | O(1)
        warnings.extend(no_command_warnings(plan, stable_root(str(plan.path)) if plan.path else None))  # O(n*(o + k*s))
    except (OSError, ValueError):  # O(1)
        pass  # O(1)
    try:  # #601/#596 Running-app checks without a way in, symlinked Owns, Also-touches entries | O(1)
        root_ = stable_root(str(plan.path)) if plan.path else None  # O(d)
        warnings.extend(reach_warnings(plan, root_))  # O(L*s + n*o)
        warnings.extend(preview_warnings(plan, root_))  # O(L*s)
        warnings.extend(owns_link_warnings(plan, root_))  # O(n*o)
        warnings.extend(pythonpath_warnings(plan, root_))  # O(n*o*d)
        warnings.extend(also_touches_warnings(plan))  # O(n^2*o)
        warnings.extend(index_warnings(plan, root_))  # O(n*(o + a + size))
        if graph is not None:  # O(1)
            warnings.extend(lockfile_warnings(plan, graph))  # O(n*o + n^2 + e*(q*s + n))
        warnings.extend(removes_warnings(plan))  # O(E*P*m + e*n)
        warnings.extend(subject_warnings(plan, root_))  # O(n*f)
        warnings.extend(prime_warnings(plan))  # O(L)
    except (OSError, ValueError):  # O(1)
        pass  # O(1)
    import shape  # lazy: shape imports this module | O(1)
    try:  # O(1)
        frozen = dispatched_tasks(stable_root(str(plan.path)) / ".superlite") if plan.path else set()  # O(c)
    except (OSError, ValueError):  # O(1)
        frozen = set()  # O(1)
    issues.extend(shape.example_issues(plan, frozen))  # a consumer of structured data without examples is a fix task | O(n*q)
    issues.extend(probe_issues(plan))  # a `call=` entry the probes cannot call is a fix task (#177) | O(L*s + n*q)
    warnings.extend(run_entry_warnings(plan))  # a `run=` entry with an effect word (#711) | O(L*s)
    warnings.extend(shape.split_notes(plan))  # O(n*q)

    # diagrams
    for b in plan.mermaid_blocks():  # O(b) iterations
        err = check_diagram(b)  # O(B)
        if err:  # O(1)
            issues.append(Issue(f"mermaid block at line {b.start + 1}: {err}", scope="plan"))  # O(1)

    # size caps
    max_chars = getattr(args, "max_chars", None) or plan.header_max_chars() or DEFAULT_MAX_CHARS  # flag, then header | O(C)
    if len(plan.text) > max_chars:  # advice only: real plans run past it | O(1)
        warnings.append(f"NOTE: plan is {len(plan.text)} chars, over the {max_chars} cap; move spec excerpts out "  # O(1)
                        "or set **Max chars:** N in the header")
    predict = _predict()  # O(1)
    models = predict.load_models(getattr(args, "models", None))  # O(config size) file I/O
    coef = predict.load_coef(getattr(args, "coef", None))  # O(config size) file I/O
    for t in plan.tasks:  # O(n) iterations
        c, src = effective_context(t, models, coef, bool(getattr(args, "stated", False)))  # O(k*s + p)
        if c is not None and c > CTX_CEILING:  # O(1)
            what = "Est. context" if src == "stated" else "predicted context"  # O(1)
            issues.append(Issue(f"{t.id}: {what} {c // 1000}k is over the {CTX_CEILING // 1000}k ceiling; split it", [t.id]))  # O(1)
        if src == "predicted" and t.stated_context and c is not None:  # O(1)
            if abs(t.stated_context - c) / c > 0.25:  # O(1)
                warnings.append(f"NOTE: {t.id} states Est. context {t.stated_context // 1000}k but the predictor "  # O(s)
                                f"says {c // 1000}k (over 25% apart); the predicted value is used")  # O(1)

    # size band (predicted minutes), CHAIN and the time-target warning
    low_min, high_min = size_band(coef, args)  # O(1)
    miss: str | None = None  # O(1)
    rep: dict[str, Any] = {}  # the schedule report, set once the plan has times | O(1)
    if graph is not None and not find_cycle(graph):  # O(n+e) redundant, parse_taskgraph already checked
        ex: dict[str, float] = {}  # O(1)
        why: dict[str, list[str]] = {}  # O(1)
        try:  # O(1)
            times, _ = effective_times(plan, graph, args, extra=ex, parts=why)  # O(n*p) recomputed in schedule_report
        except PlanError as exc:  # O(1)
            issues.append(Issue(str(exc), scope="plan"))  # O(1)
            times = None  # O(1)
        if times is not None:  # O(1)
            for t in sorted(times, key=nkey):  # O(n log n)
                band = times[t] - ex.get(t, 0.0)  # suite, review and slow-test minutes do not shrink by splitting (#787, #1121) | O(1)
                if band > high_min + 1e-9:  # O(1)
                    issues.append(Issue(f"SIZE: {t} predicted {band:.1f} min > {high_min:g} max; split it along its components", [t]))  # O(1)
                elif band < low_min - 1e-9 and t in plan.by_id:  # O(1)
                    warnings.append(f"NOTE: {t} predicted {band:.1f} min < {low_min:g}; consider merging with a related task")  # O(1)
                if ex.get(t, 0.0) >= 1.0 - 1e-9:  # O(1)
                    warnings.append(f"NOTE: {t} predicted {times[t]:.1f} min, {ex[t]:.1f} of it outside the size band ({', '.join(why.get(t, []))}); splitting does not shrink it")  # O(1)
            rep = schedule_report(plan, args)  # O(n*(n+e) + n*p) re-parses graph and times
            cp, ctimes = rep["critical_path"], [rep["times"][t] for t in rep["critical_path"]]  # O(n) draft tasks are not in rep
            work = sum(rep["times"].values())  # total predicted work | O(n)
            base = max(max(rep["times"].values(), default=0.0), work / max(1, rep["peak_width"]))  # longest task or work / width | O(n)
            rulings_all = active_rulings(plan)  # the plan's and the run folder's progress.md standalone ruling lines | O(L + P)
            if len(cp) >= 3 and ctimes and sum(ctimes) > 2.5 * base + 1e-9:  # O(n)
                cid = shape.chain_id(cp, ctimes)  # short hash of the chain's tasks and minutes | O(n)
                rulings = [m.groups() for m in (re.match(r"sequential\s*\[(chain-[0-9a-f]+)\]\s*-\s*(.*)$", r, re.I) for r in rulings_all) if m]  # O(L + P)
                hit = [r for r in rulings if r[0].lower() == cid]  # a ruling counts only if it carries the id lint printed | O(r)
                if hit:  # O(1)
                    warnings.append(f"NOTE: accepted Ruling: sequential [{cid}] chain {' -> '.join(cp)} {sum(ctimes):.1f} min "  # O(n)
                                    f"vs baseline {base:.1f} min (costs {sum(ctimes) - base:.1f} min): {hit[0][1].strip()}")
                else:  # O(1)
                    ignored = " (a Ruling: sequential without this id was ignored)" if any(re.match(r"sequential\b", r, re.I) for r in rulings_all) else ""  # O(L + P)
                    issues.append(Issue(f"CHAIN [{cid}]: critical path {' -> '.join(cp)} is {sum(ctimes):.1f} min, over 2.5x "  # O(n)
                                        f"max(longest task, work / peak width) = {base:.1f} min{ignored}; give producers e.g. examples and "
                                        f"run prune, or add Ruling: sequential [{cid}] - <why> to the plan or .superlite/progress.md", cp, "plan", chain=True))  # O(1)
            warnings.extend(shape.edge_notes(plan, rep["graph"], rep))  # EDGE: removable edges, with the path after each; rep["graph"] has no draft tasks | O(e*n*(n + e))
            if rep["target_min"] is not None and not rep["target_met"]:  # O(1)
                miss = (f"MISSED TARGET: predicted {rep['total_min']:.1f} min vs target {rep['target_min']:.1f} min "  # O(1)
                        f"— critical path {' → '.join(rep['critical_path'])} "  # O(1)
                        f"(build {rep['build_min']:.1f} + tail {rep['tail_min']:.1f} "  # O(1)
                        f"+ final review {rep['final_review_min']:.1f} min; the gantt draws the build only)")  # O(1)
    if miss:  # O(1)
        acc = [(float(m[1]), m[2]) for m in (ACCEPT_TARGET_RE.match(r) for r in active_rulings(plan)) if m]  # O(L + P)
        total_min = round(rep["total_min"], 1)  # O(1)
        ok = sorted(a for a in acc if total_min <= a[0] + 1e-9)  # O(r log r)
        if ok:  # O(1)
            miss = (f"NOTE: accepted Ruling: accept predicted {ok[0][0]:g} min: predicted {rep['total_min']:.1f} min "  # O(1)
                    f"vs target {rep['target_min']:.1f} min: {ok[0][1]}")  # O(1)
        elif acc:  # O(1)
            miss += f" (a Ruling: accept predicted {max(a[0] for a in acc):g} min was ignored: the prediction is above it)"  # O(r)
        warnings.append(miss)  # O(1)

    # Model: opus only on design tasks, never fable (D9)
    for t in plan.tasks:  # O(n) iterations
        if t.status == "draft":  # O(1)
            continue  # O(1)
        model = t.explicit_features.get("model") or ""  # O(k*s)
        if model == "fable":  # O(1)
            issues.append(Issue(f"OPUS-TASK: {t.id} uses Model: fable; Fable cost 4.2x Sonnet on replayed tasks and passed no more "  # O(1)
                                "hidden tests, implementer-models 2026-12-08", [t.id]))  # O(1)
        elif model == "opus" and t.explicit_features.get("kind") == "mechanical":  # O(1)
            issues.append(Issue(f"OPUS-TASK: {t.id} uses Model: opus but is Kind: mechanical; a mechanical task runs on haiku or sonnet",  # O(1)
                                [t.id]))  # O(1)

    # Kind / Model: haiku is for mechanical tasks only (approved tasks only)
    focus = review_focus_cases(plan)  # O(L)
    for t in plan.tasks:  # O(n) iterations
        if t.status == "draft":  # O(k*s)
            continue  # O(1)
        feats = t.explicit_features  # O(k*s)
        kind = feats.get("kind", "design")  # O(1)
        if re.search(r"\bhaiku\b", feats.get("model") or "", re.I) and kind != "mechanical":  # O(1)
            issues.append(Issue(f"KIND: {t.id} uses Model: haiku but is not Kind: mechanical", [t.id]))  # O(1)
        if kind == "mechanical":  # O(1)
            mech_why = not_mechanical_reasons(t, focus)  # O(k*s + pkgs)
            if mech_why:  # O(1)
                issues.append(Issue(f"KIND: {t.id} is not mechanical: {'; '.join(mech_why)}", [t.id]))  # O(1)

    try:  # O(1)
        proot = stable_root(str(plan.path)) if plan.path else None  # O(d)
    except (OSError, ValueError):  # O(1)
        proot = None  # O(1)
    issues.extend(pin_lint(plan, proot))  # O(n*o*p + e*n)

    # SPEC coverage
    spec_off = False  # O(1)
    if getattr(args, "spec", None):  # O(1)
        sp = Path(args.spec)  # O(1)
        if not sp.is_file():  # O(1)
            issues.append(Issue(f"spec not found: {args.spec}", scope="plan"))  # O(1)
        else:  # O(1)
            stext = sp.read_text(encoding="utf-8-sig").replace("\r\n", "\n")  # O(S) file read
            coverage = load_coverage()  # O(1)
            spec_off = coverage.coverage_off(plan.text) or coverage.coverage_off(stext)  # plan or spec may switch it off | O(C + S)
            if not spec_off:  # O(1)
                for raw in spec_gaps(stext, plan):  # O(S + C) heading stack and Covers entries live in spec_gaps
                    issues.append(Issue(f"SPEC section {raw!r} has no task", scope="plan"))  # O(1)
    if not spec_off:  # O(1)
        coverage = load_coverage()  # O(1)
        try:  # O(1)
            croot = stable_root(str(plan.path)) if plan.path else None  # O(d)
        except (OSError, ValueError):  # O(1)
            croot = None  # O(1)
        cissues, cnotes = coverage.check(plan.text, set(ids), croot)  # O(L + K*R)
        issues.extend(Issue(m, scope="plan") for m in cissues)  # O(K)
        warnings.extend(cnotes)  # O(1)
    return issues, warnings  # O(1)


def sig_line(sig: dict[str, Any]) -> str:  # O(s)
    return f"{sig['name']}({sig['args']})" + (f" -> {sig['ret']}" if sig["ret"] else "")  # O(s)


def sig_text(item: str) -> str:  # O(s)
    sig = parse_signature(item)  # O(s)
    if not sig:  # O(1)
        return re.sub(r"\s+", " ", strip_ticks(item)).strip()  # O(s)
    return sig_line(sig)  # O(s)


def task_interface(task: Task) -> dict[str, Any]:  # O(k*s)
    return {"consumes": [sig_text(i) for i in task.consumes], "produces": [sig_text(i) for i in task.produces]}  # O(k*s)


def stable_partition(plan: Plan, issues: list[str], warnings: list[str]) -> tuple[list[str], list[dict[str, Any]], list[str]]:  # O(n + issues + e*n)
    """STABLE: no task-scoped issue of its own, no edge to an unstable task, not on a flagged CHAIN.
    Issues carry their subject tasks (Issue.tasks); plan-scoped ones never block a stable task."""
    ids = [t.id for t in plan.tasks]  # O(n)
    reasons: dict[str, list[str]] = {i: [] for i in ids}  # O(n)
    plan_issues: list[str] = []  # O(1)
    for iss in list(issues) + [w for w in warnings if w.startswith("MISSED TARGET")]:  # O(issues)
        scope = getattr(iss, "scope", "plan")  # O(1)
        subj = [x for x in getattr(iss, "tasks", ()) if x in reasons]  # O(t)
        if scope == "plan" or not subj:  # O(1)
            plan_issues.append(str(iss))  # O(1)
        if getattr(iss, "chain", False):  # O(1)
            for x in subj:  # O(t)
                reasons[x].append("on flagged CHAIN")  # O(1)
        elif scope == "task":  # O(1)
            for x in subj:  # O(t)
                reasons[x].append(str(iss))  # O(1)
    try:  # O(1)
        graph = parse_taskgraph(plan)  # O(L*s + e log n)
    except PlanError:  # O(1)
        graph = {}  # O(1)
    unstable = {t for t in ids if reasons[t]}  # O(n)
    changed = True  # O(1)
    while changed:  # O(n) rounds worst case
        changed = False  # O(1)
        for t in ids:  # O(n)
            if t not in unstable and any(d in unstable for d in graph.get(t, [])):  # O(deg)
                unstable.add(t)  # O(1)
                changed = True  # O(1)
    for t in ids:  # O(n)
        bad = [d for d in graph.get(t, []) if d in unstable]  # O(deg)
        if bad:  # O(1)
            reasons[t].append("depends on unstable " + ", ".join(bad))  # O(deg)
    stable = [t for t in ids if not reasons[t]]  # O(n)
    fix = [{"task": t, "reasons": reasons[t]} for t in ids if reasons[t]]  # O(n)
    return stable, fix, plan_issues  # O(1)


def wave0_off(plan_path: str | Path) -> bool:  # O(L) the plan header says `**Wave0:** none`
    try:  # O(1)
        return Plan.load(str(plan_path)).header_wave0_off()  # O(L)
    except (OSError, ValueError):  # O(1)
        return False  # O(1)


def cross_run_warnings(plan: Plan) -> list[str]:  # O(r*n*k) #493: tasks whose Owns share a file with another open superlite run of the repository
    import worktree  # O(1)
    root = stable_root(str(plan.path))  # O(d)
    out: list[str] = []  # O(1)
    for run in worktree.open_runs(root, here=root):  # O(w*plan)
        hits: dict[str, list[str]] = {}  # shared entry -> task ids in plan order | O(1)
        for t in plan.tasks:  # O(n)
            for f in worktree.overlaps(t.owns, run["files"]):  # O(k*j)
                hits.setdefault(f, []).append(t.id)  # O(1)
        if hits:  # O(1)
            shared = [f"{f} ({', '.join(ids)})" for f, ids in sorted(hits.items())]  # O(h log h)
            out.append("WARNING: " + worktree.overlap_line(run, shared))  # O(limit)
    return out  # O(1)


ACCEPT_TARGET_RE = re.compile(r"^accept\s+predicted\s+~?(\d+(?:\.\d+)?)\s*min\b\s*-\s*(\S.*?)\s*$", re.I)  # O(1) a ruling's text: `accept predicted [~]N min - <why>`
RULING_LINE_RE = re.compile(r"^\s*(?:[-*]\s+)?(?:\*\*)?Ruling:(?:\*\*)?\s*(.*?)\s*$", re.I)  # O(1) a standalone ruling line


def active_rulings(plan: Plan) -> list[str]:  # O(L + P) the text after `Ruling:` of each standalone, not superseded ruling line: plan lines outside fences, then the run folder's progress.md (#1567)
    lines = [ln for i, ln in enumerate(plan.lines) if not plan.fenced[i]]  # O(L)
    if plan.path is not None:  # O(1)
        try:  # O(1)
            lines += (stable_root(str(plan.path)) / ".superlite" / "progress.md").read_text(encoding="utf-8").splitlines()  # O(d + P)
        except (OSError, ValueError, UnicodeDecodeError):  # O(1)
            pass  # O(1)
    found = [RULING_LINE_RE.match(ln) for ln in lines if "(superseded)" not in ln]  # O(L + P)
    return [m.group(1) for m in found if m]  # O(L + P)


def stable_root(plan_path: str) -> Path:  # O(d) directory that holds .superlite/: the plan's git toplevel (state.plan_dir)
    import state  # O(1)
    return state.plan_dir(plan_path).parent  # O(d)


def repo_root(plan_path: str, written: str) -> Path:  # O(d) the external repository root a task names, resolved
    p = Path(os.path.expanduser(written))  # O(s)
    return (p if p.is_absolute() else stable_root(plan_path) / p).resolve()  # O(d)


def _repo_key(plan: Plan, t: Task) -> str:  # O(d) the resolved external root of a task, "" for a local one
    if not t.repo:  # O(1)
        return ""  # O(1)
    try:  # O(1)
        return str(repo_root(str(plan.path), t.repo["root"])) if plan.path else str(t.repo["root"])  # O(d)
    except (OSError, ValueError):  # O(1)
        return str(t.repo["root"])  # O(1)


def repo_issues(plan: Plan) -> list[Issue]:  # O(n*k*s) lint the **Repo:** fields of every task
    out: list[Issue] = []  # O(1)
    if str(SCRIPT_DIR) not in sys.path:  # O(1)
        sys.path.insert(0, str(SCRIPT_DIR))  # O(1)
    import ship_tool  # lazy | O(1)
    for t in plan.tasks:  # O(n) iterations
        repo = t.repo  # O(k*s)
        if repo is None:  # O(1)
            if t.fields.get("repo test") or t.fields.get("repo ship"):  # O(1)
                out.append(Issue(f"{t.id}: **Repo test:** or **Repo ship:** without a **Repo:** line (the other repository's root)", [t.id]))  # O(1)
            continue  # O(1)
        if not repo["root"]:  # O(1)
            out.append(Issue(f"{t.id}: **Repo:** line is empty; name the other repository's root", [t.id]))  # O(1)
            continue  # O(1)
        if not repo["test"]:  # O(1)
            out.append(Issue(f"{t.id}: external repo task has no **Repo test:** line (the test command run in its tree)", [t.id]))  # O(1)
        if not repo["ship"]:  # O(1)
            out.append(Issue(f"{t.id}: external repo task has no **Repo ship:** line (the commit/ship step, e.g. {ship_tool.name() or 'the ship tool'} ship -C {{tree}})", [t.id]))  # O(1)
        elif "{tree}" not in repo["ship"] and "{root}" not in repo["ship"]:  # O(s)
            out.append(Issue(f"{t.id}: **Repo ship:** names neither {{tree}} nor {{root}}; it would run in the coordinator's checkout", [t.id]))  # O(1)
        if not plan.path:  # O(1)
            continue  # O(1)
        try:  # O(1)
            root = repo_root(str(plan.path), repo["root"])  # O(d)
            here = stable_root(str(plan.path)).resolve()  # O(d)
        except (OSError, ValueError):  # O(1)
            continue  # O(1)
        if not root.is_dir():  # O(1)
            out.append(Issue(f"{t.id}: **Repo:** {repo['root']} is not a folder ({root})", [t.id]))  # O(1)
        elif not (root / ".git").exists():  # O(1)
            out.append(Issue(f"{t.id}: **Repo:** {repo['root']} is not a git checkout ({root})", [t.id]))  # O(1)
        elif root == here:  # O(1)
            out.append(Issue(f"{t.id}: **Repo:** {repo['root']} is this repository; drop the Repo lines", [t.id]))  # O(1)
    return out  # O(1)


def external_brief(plan_path: str | None, task: Task, sl: str = "sl") -> list[str]:  # O(d) the worker text of an external task, [] for a local one
    repo = task.repo  # O(k*s)
    if not repo:  # O(1)
        return []  # O(1)
    root = str(repo_root(plan_path, repo["root"])) if plan_path else repo["root"]  # O(d)
    plan = shlex.quote(plan_path) if plan_path else "$PLAN"  # O(1)
    return [  # O(1)
        "## External repository",
        f"This task changes another repository: {root} (**Repo:** {repo['root']}). Owns paths are relative to its tree.",
        f"1. Tree: `{sl} plan_tools external {task.id} --plan {plan}` makes or reuses the task's worktree of that repository and prints `tree: <path>`; edit only there.",
        f"2. Verify: `{sl} plan_tools external {task.id} --plan {plan} --test` runs `{repo['test']}` in the tree; not run_tests.",
        "3. Do not commit or ship: the coordinator runs `--commit`, the **Repo ship:** step and `--done`.",
    ]


def _git(root: str | Path, *args: object) -> subprocess.CompletedProcess[str]:  # O(git) run git in a folder, never raising on a failed exit
    return subprocess.run(["git", "-C", str(root), *map(str, args)], capture_output=True, text=True, encoding="utf-8", errors="replace")  # O(git)


def _ext_task(plan_path: str, tid: str) -> tuple[Plan, Task]:  # O(L + n) the plan and its external task, or PlanError
    plan = Plan.load(plan_path)  # O(C+L)
    task = plan.by_id.get(tid)  # O(1)
    if task is None:  # O(1)
        raise PlanError(f"unknown task {tid}")  # O(1)
    if not task.repo:  # O(k*s)
        raise PlanError(f"{tid} is not an external repo task (no **Repo:** line); use commit_task")  # O(1)
    return plan, task  # O(1)


def _ext_paths(plan_path: str, task: Task) -> tuple[Path, Path, Path, str]:  # O(d) root, tree, record file, branch
    import state  # O(1)
    assert task.repo is not None  # _ext_task only returns tasks with a **Repo:** line | O(1)
    root = repo_root(plan_path, task.repo["root"])  # O(d)
    repos = state.plan_dir(plan_path) / "repos"  # O(d)
    stem = re.sub(r"^\d{4}-\d{2}-\d{2}-", "", Path(plan_path).stem)  # O(s)
    return root, repos / task.id, repos / f"{task.id}.json", f"superlite/{stem}-{task.id.lower()}"  # O(1)


def _ext_expand(text: str, root: Path, tree: Path) -> str:  # O(s)
    def sub(m: re.Match[str]) -> str:  # a path is shell-quoted unless the command already wraps the placeholder in quotes | O(1)
        before, after = text[:m.start()][-1:], text[m.end():][:1]  # O(1)
        val = str(tree if m.group(0) == "{tree}" else root)  # O(1)
        return val if before in "'\"" and before and before == after else shlex.quote(val)  # O(s)
    return re.sub(r"\{tree\}|\{root\}", sub, text)  # O(s)


def _ext_record(rec_path: Path) -> dict[str, Any]:  # O(r) the saved tree record, {} when absent
    try:  # O(1)
        return json.loads(rec_path.read_text(encoding="utf-8"))  # O(r)
    except (OSError, ValueError):  # O(1)
        return {}  # O(1)


def ensure_tree(plan_path: str, task: Task) -> dict[str, Any]:  # O(git) make or reuse the task's worktree of the external repository
    root, tree, rec_path, branch = _ext_paths(plan_path, task)  # O(d)
    assert task.repo is not None  # _ext_paths just read it | O(1)
    if not (root / ".git").exists():  # O(1)
        raise PlanError(f"{task.id}: **Repo:** {task.repo['root']} is not a git checkout ({root})")  # O(1)
    rec = _ext_record(rec_path)  # O(r)
    if (tree / ".git").exists():  # O(1)
        return {"root": str(root), "tree": str(tree), "branch": branch, "base": rec.get("base") or _git(root, "rev-parse", "HEAD").stdout.strip(), **{k: v for k, v in rec.items() if k == "sha"}}  # O(git)
    if tree.exists() and any(tree.iterdir()):  # O(f)
        raise PlanError(f"{task.id}: {tree} exists but is no worktree; remove it")  # O(f)
    tree.parent.mkdir(parents=True, exist_ok=True)  # O(1)
    _git(root, "worktree", "prune")  # a deleted tree stays registered and blocks worktree add | O(git)
    head = _git(root, "rev-parse", "HEAD").stdout.strip()  # O(git)
    if _git(root, "show-ref", "--verify", "--quiet", f"refs/heads/{branch}").returncode == 0:  # O(git)
        cp = _git(root, "worktree", "add", tree, branch)  # O(git)
    else:  # O(1)
        cp = _git(root, "worktree", "add", "-b", branch, tree, head)  # O(git)
    if cp.returncode != 0:  # O(1)
        raise PlanError(f"{task.id}: git worktree add failed: {(cp.stderr.strip().splitlines() or [''])[0]}")  # O(s)
    info = {"root": str(root), "tree": str(tree), "branch": branch, "base": rec.get("base") or head}  # O(1)
    rec_path.write_text(json.dumps({**rec, **info}, indent=1) + "\n", encoding="utf-8")  # O(1)
    return info  # O(1)


def _ext_test(task: Task, info: dict[str, Any], timeout: float) -> int:  # O(test run) run the task's test command in its tree
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_FLEET_")}  # O(env)
    assert task.repo is not None  # callers pass an external-repo task | O(1)
    cmd = _ext_expand(task.repo["test"], Path(info["root"]), Path(info["tree"]))  # O(s)
    posix = os.name == "posix"  # O(1)
    proc = subprocess.Popen(cmd, shell=True, cwd=info["tree"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", start_new_session=posix)  # own process group so a timeout reaches children | O(1)
    try:  # O(1)
        out, _ = proc.communicate(timeout=timeout)  # O(run)
        code, verdict = proc.returncode, "PASS" if proc.returncode == 0 else f"FAIL (exit {proc.returncode})"  # O(1)
    except subprocess.TimeoutExpired:  # O(1)
        try:  # O(1)
            os.killpg(proc.pid, signal.SIGKILL) if posix else proc.kill()  # O(1)
        except OSError:  # O(1)
            pass  # O(1)
        try:  # O(1)
            out, _ = proc.communicate(timeout=5)  # O(out)
        except subprocess.TimeoutExpired:  # a child escaped the group and holds the pipe | O(1)
            out = ""  # O(1)
        code, verdict = 1, f"FAIL (timeout after {timeout:g}s)"  # O(1)
    out = out or ""  # O(1)
    for ln in out.splitlines()[-40:]:  # O(40) iterations
        print(ln)  # O(s)
    print(f"external {task.id} test: {verdict}")  # O(1)
    return 0 if code == 0 else 1  # O(1)


def _ext_commit(plan_path: str, task: Task, info: dict[str, Any], rec_path: Path) -> int:  # O(git) commit the Owns files of the tree
    import next_tasks  # O(1)
    tree = Path(info["tree"])  # O(1)
    if not (tree / ".git").exists():  # O(1)
        raise PlanError(f"{task.id}: no tree at {tree}; run plan_tools external {task.id} --plan {shlex.quote(plan_path)} first")  # O(1)
    _git(tree, "add", "-A")  # O(git)
    staged = [f for f in _git(tree, "diff", "--cached", "--name-only", "-z").stdout.split("\0") if f]  # -z: no quoting of non-ASCII paths | O(f)
    owns = task.written_owns  # O(k*s*A)
    outside = [f for f in staged if not next_tasks.owns_match(f, owns)]  # O(f*o)
    for f in outside:  # O(f) iterations
        _git(tree, "reset", "-q", "--", f":(literal){f}")  # O(git)
    if outside:  # O(1)
        print(f"left uncommitted (outside Owns): {', '.join(outside)}", file=sys.stderr)  # O(f)
    if len(outside) < len(staged):  # O(1)
        import autocommit  # lazy | O(1)
        import state  # lazy | O(1)
        run_root = state.git_root(plan_path)  # the run's own checkout, not the external tree | O(d)
        trailers = autocommit.stored_trailers(run_root) if run_root is not None else []  # the run's stored attribution lines (#1218) | O(file)
        cp = _git(tree, "commit", "-q", "-m", f"{task.title} ({task.id})", *(["-m", "\n".join(trailers)] if trailers else []))  # O(git)
        if cp.returncode != 0:  # O(1)
            raise PlanError(f"{task.id}: git commit failed: {(cp.stderr.strip() or cp.stdout.strip()).splitlines()[0] if (cp.stderr.strip() or cp.stdout.strip()) else ''}")  # O(s)
    elif _git(tree, "rev-parse", "HEAD").stdout.strip() == info["base"]:  # O(git)
        print(f"nothing to commit for {task.id}", file=sys.stderr)  # O(1)
        return 1  # O(1)
    sha = _git(tree, "rev-parse", "HEAD").stdout.strip()  # O(git)
    rec_path.write_text(json.dumps({**_ext_record(rec_path), **info, "sha": sha}, indent=1) + "\n", encoding="utf-8")  # O(1)
    print(f"{task.id} {sha[:10]}")  # O(1)
    assert task.repo is not None  # callers pass an external-repo task | O(1)
    print(f"ship: {_ext_expand(task.repo['ship'], Path(info['root']), tree)}")  # O(s)
    print(f"then: plan_tools external {task.id} --plan {shlex.quote(plan_path)} --done")  # O(s)
    return 0  # O(1)


def _ext_done(args: argparse.Namespace, plan_path: str, task: Task, rec: dict[str, Any], root: Path) -> int:  # O(ledger + pool) record the task in the ledger once
    import commit_task  # O(1)
    import state  # O(1)
    sha = args.sha or rec.get("sha")  # O(1)
    if not sha:  # O(1)
        raise PlanError(f"{task.id}: no commit recorded; run --commit first or pass --sha")  # O(1)
    if _git(root, "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}").returncode != 0:  # O(git)
        raise PlanError(f"{task.id}: commit {sha} not found in {root}")  # O(1)
    sha = _git(root, "rev-parse", f"{sha}^{{commit}}").stdout.strip()  # O(git)
    sl_dir = state.for_plan(plan_path)  # O(d)
    ledger, pool = args.ledger or sl_dir / "progress.md", args.pool or sl_dir / "pool.json"  # O(1)
    if task.id in commit_task.committed_tasks(ledger):  # O(c)
        print(f"{task.id}: already recorded")  # O(1)
        return 0  # O(1)
    commit_task.append_ledger(ledger, f"- commit {task.id} {sha[:10]} {task.title} (repo {root})")  # O(1)
    commit_task.release_agents(pool, [task.id])  # O(pool bytes)
    print(f"{task.id} {sha[:10]} recorded")  # O(1)
    return 0  # O(1)


def cmd_external(args: argparse.Namespace) -> int:  # O(git + test run) the tree, test, commit and done steps of an external repository task
    plan, task = _ext_task(args.plan, args.task)  # O(C+L)
    root, tree, rec_path, branch = _ext_paths(args.plan, task)  # O(d)
    if args.done:  # O(1)
        return _ext_done(args, args.plan, task, _ext_record(rec_path), root)  # O(ledger + pool)
    if args.commit:  # O(1)
        if not (tree / ".git").exists():  # O(1)
            raise PlanError(f"{task.id}: no tree at {tree}; run plan_tools external {task.id} --plan {shlex.quote(args.plan)} first")  # O(1)
        return _ext_commit(args.plan, task, ensure_tree(args.plan, task), rec_path)  # O(git)
    info = ensure_tree(args.plan, task)  # O(git)
    if args.test:  # O(1)
        return _ext_test(task, info, args.timeout)  # O(test run)
    print(f"root: {info['root']}")  # O(1)
    print(f"tree: {info['tree']}")  # O(1)
    print(f"branch: {info['branch']}")  # O(1)
    assert task.repo is not None  # _ext_task only returns tasks with a **Repo:** line | O(1)
    print(f"test: {_ext_expand(task.repo['test'], Path(info['root']), Path(info['tree']))}")  # O(s)
    print(f"ship: {_ext_expand(task.repo['ship'], Path(info['root']), Path(info['tree']))}")  # O(s)
    return 0  # O(1)


RELEASED = re.compile(r"^[-*+ ]*resume:\s*released\s+((?:[A-Z]{1,3}\d+[A-Za-z]?\s*)+)")  # O(1) | the ledger line `orchestrator resume` writes for a released dispatch (#1697)


def ledger_dispatched(sl_dir: Path) -> set[str]:  # O(L) | tasks the ledger shows dispatched: commits, `unblocked: dispatched` lines, minus a later `resume: released` line
    committed: set[str] = set()  # O(1)
    out: set[str] = set()  # O(1)
    ledger = sl_dir / "progress.md"  # O(1)
    if not ledger.is_file():  # O(1)
        return out  # O(1)
    for line in ledger.read_text(encoding="utf-8", errors="replace").splitlines():  # O(L) iterations
        m = re.match(rf"^- commit ({TASK_ID})\b", line)  # O(1)
        if m:  # O(1)
            committed.add(m.group(1))  # O(1)
            continue  # O(1)
        m = re.match(r"^[-*+ ]*unblocked:\s*dispatched\s+((?:[A-Z]{1,3}\d+[A-Za-z]?\s*)+)", line)  # O(1)
        if m:  # O(1)
            out.update(m.group(1).split())  # O(tasks)
            continue  # O(1)
        m = RELEASED.match(line)  # O(1)
        if m:  # O(1)
            out.difference_update(m.group(1).split())  # O(tasks)
    return out | committed  # O(tasks)


def pool_tasks(sl_dir: Path) -> set[str]:  # O(pool) | tasks a pool agent holds or runs
    out: set[str] = set()  # O(1)
    pool = sl_dir / "pool.json"  # O(1)
    if pool.is_file():  # O(1)
        try:  # O(1)
            for ag in json.loads(pool.read_text(encoding="utf-8")).get("agents", []):  # O(a)
                out.update(x for x in ag.get("tasks") or [] if isinstance(x, str))  # O(tasks)
                cur = ag.get("current") or []  # O(1)
                out.update(x.strip() for x in (cur if isinstance(cur, list) else str(cur).split(",")) if isinstance(x, str) and x.strip())  # O(len)
        except (ValueError, AttributeError):  # O(1)
            pass  # O(1)
    return out  # O(1)


def dispatched_tasks(sl_dir: Path) -> set[str]:  # O(L + pool)
    return ledger_dispatched(sl_dir) | pool_tasks(sl_dir)  # O(L + pool)


def drop_sent(sl_dir: Path, task_ids: list[str]) -> bool:  # O(S) | remove the sent records of these tasks (#1697); creates nothing, never raises; False when the records could not be read or rewritten
    return _rewrite_sent(sl_dir, "drop_sent", lambda cur: {k: v for k, v in cur.items() if k not in task_ids})  # O(S)


def restore_sent(sl_dir: Path, before: dict[str, Any]) -> bool:  # O(S) | put back the records a drop_sent removed, in their old order; a record written since wins
    return _rewrite_sent(sl_dir, "restore_sent", lambda cur: {**before, **cur})  # O(S)


def _rewrite_sent(sl_dir: Path, who: str, change: Callable[[dict[str, Any]], dict[str, Any]]) -> bool:  # O(S) | read, change and replace sent.json under its lock; a file that is not a JSON object stays as it is
    try:  # O(1)
        sl_dir = Path(sl_dir)  # O(1)
        if not (sl_dir / "sent.json").exists():  # O(1)
            return True  # O(1)
        with open(sl_dir / "sent.json.lock", "a", encoding="utf-8") as lock:  # O(1)
            try:  # O(1)
                import fcntl  # lazy: plan_tools also loads where fcntl is missing | O(1)
                fcntl.flock(lock, fcntl.LOCK_EX)  # O(wait) released on close
            except ImportError:  # O(1)
                pass  # O(1)
            out = sl_dir / "sent.json"  # O(1)
            tmp = sl_dir / f"sent.json.{os.getpid()}.tmp"  # O(1)
            try:  # O(1)
                records = json.loads(out.read_bytes())  # O(S)
            except FileNotFoundError:  # O(1)
                return True  # O(1)
            if not isinstance(records, dict):  # O(1)
                print(f"{who}: {out} is not a JSON object", file=sys.stderr)  # O(1)
                return False  # O(1)
            tmp.write_text(json.dumps(change(records), indent=1) + "\n", encoding="utf-8")  # O(S)
            os.replace(tmp, out)  # O(1)
        return True  # O(1)
    except (OSError, ValueError) as e:  # O(1)
        print(f"{who}: {e}", file=sys.stderr)  # O(1)
        return False  # O(1)


def startable(plan: Plan, sl_dir: Path) -> set[str]:  # O(L + n + e)
    """Non-draft tasks whose taskgraph dependencies are all in the ledger's `- commit Tn` lines (as `dispatch` reads them)."""
    ledger = sl_dir / "progress.md"  # O(1)
    done = set(re.findall(rf"^\s*[-*+]?\s*commit\s+({TASK_ID})\s+[0-9a-f]{{7,40}}", ledger.read_text(encoding="utf-8", errors="replace"), re.M)) if ledger.is_file() else set()  # O(c)
    drafts = draft_ids(plan)  # O(n*k*s)
    try:  # O(1)
        graph = parse_taskgraph(plan)  # O(L*s + R*M + e log n)
    except PlanError:  # no graph: nothing waits on anything | O(1)
        graph = {}  # O(1)
    hard = hard_edges(plan)  # a hard edge needs the producer built, so it waits for the commit | O(L*s)
    w0 = not plan.header_wave0_off()  # the Wave 0 skeleton stubs each produced interface, so a consumer need not wait for its producer | O(L)

    def covered(t: Task, d: str) -> bool:  # O(k*s)
        return w0 and (d, t.id) not in hard and d in plan.by_id and not plan.by_id[d].repo and bool({sig_text(i) for i in t.consumes} & {sig_text(i) for i in plan.by_id[d].produces})  # O(k*s)
    return {t.id for t in plan.tasks if t.id not in drafts and all(d in done or covered(t, d) for d in graph.get(t.id, []))}  # O(n + e*k*s)


def _iface_str(i: dict[str, Any]) -> str:  # O(s)
    return f"Produces: {', '.join(i.get('produces') or []) or '-'}; Consumes: {', '.join(i.get('consumes') or []) or '-'}"  # O(s)


def _renormalised(i: object) -> dict[str, Any]:  # O(k*s) | a stored interface with each item read again by the current sig_text
    if not isinstance(i, dict):  # O(1)
        return {}  # O(1)
    return {k: [sig_text(x) if isinstance(x, str) else x for x in v] if isinstance(v, list) else v for k, v in i.items()}  # O(k*s)


def block_hash(task: Task) -> str:  # O(block bytes) whitespace-insensitive digest of one task block
    return hashlib.sha1(" ".join(task.text.split()).encode("utf-8")).hexdigest()[:12]  # O(block bytes)


def _sent_records(path: Path) -> dict[str, Any]:  # O(S) | sent.json as a dict; a missing, corrupt or non-dict file is {}
    return jsonfile.read_object(path)  # O(S)


def record_sent(sl_dir: Path, plan_path: str, task_ids: list[str]) -> None:  # O(C+L + ids*block + S) | the block and interface of each task as sent (#1315); never raises
    try:  # O(1)
        plan = Plan.load(plan_path)  # O(C+L)
        new = {t: {"block": block_hash(plan.by_id[t]), "interface": task_interface(plan.by_id[t])} for t in task_ids if t in plan.by_id}  # O(ids*block)
        sl_dir = Path(sl_dir)  # O(1)
        sl_dir.mkdir(parents=True, exist_ok=True)  # O(1)
        with open(sl_dir / "sent.json.lock", "a", encoding="utf-8") as lock:  # O(1)
            try:  # O(1)
                import fcntl  # lazy: plan_tools also loads where fcntl is missing | O(1)
                fcntl.flock(lock, fcntl.LOCK_EX)  # O(wait) released on close; read, merge and replace as one step
            except ImportError:  # O(1)
                pass  # O(1)
            out = sl_dir / "sent.json"  # O(1)
            tmp = sl_dir / f"sent.json.{os.getpid()}.tmp"  # O(1)
            tmp.write_text(json.dumps({**_sent_records(out), **new}, indent=1) + "\n", encoding="utf-8")  # O(S)
            os.replace(tmp, out)  # O(1)
    except (OSError, ValueError, PlanError) as e:  # a failed record never fails a send | O(1)
        print(f"record_sent: {e}", file=sys.stderr)  # O(1)


def log_refusal(sl_dir: Path, tool: str, target: str) -> None:  # O(len) | append the `rule-block` row the guards write; never raises
    try:  # O(1)
        sl_dir.mkdir(parents=True, exist_ok=True)  # O(1)
        row = {"kind": "rule-block", "agent": "coordinator", "tool": tool, "target": " ".join(target.split())[:200]}  # O(len)
        with open(sl_dir / "incidents.jsonl", "a", encoding="utf-8") as f:  # O(1)
            f.write(json.dumps(row) + "\n")  # O(len)
    except (OSError, TypeError, ValueError):  # O(1)
        pass  # O(1)


def _adapter_literals(src: str) -> dict[str, Any]:  # O(s) | the top-level literal ENTRIES, PLAN and IMPORT_ROOTS of a generated adapter
    import ast  # O(1)
    found: dict[str, Any] = {}  # O(1)
    for node in ast.parse(src).body:  # O(s) iterations
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and node.targets[0].id in ("ENTRIES", "PLAN", "IMPORT_ROOTS"):  # O(1)
            found[node.targets[0].id] = ast.literal_eval(node.value)  # O(s)
    return found  # O(1)


def refresh_adapter(plan_path: str, write: bool = True) -> str:  # O(file + entries) | "" when quiet, else the ADAPTER:/RUN: line to print (#423)
    """Compare the run's generated probe adapter with the plan's Probe entries: rebuild it (write) or say how (RUN:)."""
    import ast  # O(1)
    import state  # O(1)
    import pt_review  # O(1)
    sl_dir = state.plan_dir(plan_path)  # O(d)
    adapter = sl_dir / "probes" / "adapter.py"  # O(1)
    try:  # a missing, hand-written or unreadable adapter is none of ours | O(file)
        src = adapter.read_text(encoding="utf-8")  # O(file)
        if pt_review._ADAPTER_MARK not in src[:200]:  # O(1)
            return ""  # O(1)
        lits = _adapter_literals(src)  # O(s)
        if "ENTRIES" not in lits or "PLAN" not in lits or Path(lits["PLAN"]).resolve() != Path(plan_path).resolve():  # another plan's adapter | O(d)
            return ""  # O(1)
        plan = pt_review.parse_plan(plan_path)  # O(L)
        entries = pt_review.plan_entries(plan)  # O(E_p*m)
    except Exception:  # noqa: BLE001 | O(1)
        return ""  # O(1)
    old_run = any("run" in e for e in entries) and "SANDBOX_DROP" not in src  # a run= adapter built before the sandbox (#711) | O(E_p)
    if entries == lits["ENTRIES"] and not old_run:  # O(E_p)
        return ""  # O(1)
    rel = adapter.relative_to(sl_dir.parent).as_posix()  # O(1)
    sl = (Path(__file__).resolve().parent / "sl").as_posix()  # O(1)
    why = ("the plan has no Probe entry lines" if not entries else "the plan's Probe entries changed" if entries != lits["ENTRIES"]  # O(E_p)
           else "the adapter's run= predates the sandbox")  # O(1)
    run = f"RUN: {sl} plan_tools adapter --plan {Path(plan_path).resolve()} (the probe adapter is stale: {why})"  # O(1)
    if not write:  # O(1)
        return run  # O(1)
    saved = list(pt_review.IMPORT_ROOTS)  # O(r)
    try:  # O(file)
        if not entries:  # O(1)
            adapter.unlink()  # O(1)
            return f"ADAPTER: removed {rel} (the plan has no Probe entry lines)"  # O(1)
        m = re.search(r"^ROOT = \(Path\(__file__\)\.resolve\(\)\.parent / (.+)\)\.resolve\(\)$", src, re.M)  # O(s)
        root = (adapter.parent / ast.literal_eval(m.group(1))).resolve() if m else sl_dir.parent  # O(d)
        pt_review.IMPORT_ROOTS[:] = pt_review.pyroots.import_roots(root, str(Path(plan_path).resolve()))  # the roots `pt_review adapter` computes | O(d)
        new = pt_review.build_adapter(plan, adapter, root)  # O(E_p*m + template)
        compile(new, str(adapter), "exec")  # O(template)
        adapter.write_text(new, encoding="utf-8", newline="\n")  # O(template)
        return f"ADAPTER: rebuilt {rel} ({why})"  # O(1)
    except Exception:  # noqa: BLE001 | O(1)
        return run  # O(1)
    finally:  # O(r)
        pt_review.IMPORT_ROOTS[:] = saved  # O(r)


def _telemetry_run(old: dict[str, Any], sl_dir: Path) -> tuple[dict[str, Any], bool]:  # (run_id/run_session keys for stable.json, whether a run starts) | O(S)
    """Keep the run id of `old`; mint one when it has none or another session wrote it (that run is then written as abandoned).
    A /clear or compact handoff (the folder owner is this session and the old session's binding is gone) keeps the run and moves run_session."""
    try:  # telemetry never changes a lint | O(1)
        import state  # O(1)
        import telemetry  # O(1)
        sid = state.session_id()  # O(1)
        rid, owner = old.get("run_id"), old.get("run_session")  # O(1)
        if isinstance(rid, str) and rid:  # O(1)
            handed = bool(owner and sid and owner != sid and state.owner(sl_dir) == sid and not state._binding(owner).exists())  # /clear: the hook moved the folder and the binding to the new id | O(1)
            if handed or not (owner and sid and owner != sid):  # a handoff, same session, or one of them unknown | O(1)
                return {"run_id": rid, "run_session": sid if handed else owner or sid}, False  # O(1)
            try:  # O(1)
                import orchestrator  # O(1)
                tags = orchestrator.run_tags(sl_dir, owner)  # O(file)
            except Exception:  # noqa: BLE001 | O(1)
                tags = {}  # O(1)
            telemetry.emit("run_end", sd=sl_dir, run=rid, outcome="abandoned", reason="resumed by another session", **tags)  # O(s)
        return {"run_id": telemetry.new_run_id(), "run_session": sid}, True  # O(1)
    except Exception:  # noqa: BLE001 | O(1)
        return {k: old[k] for k in ("run_id", "run_session") if k in old}, False  # O(1)


def _head_branch(root: Path) -> str | None:  # the checked-out branch name (also before the first commit), None when detached | O(1) git
    r = subprocess.run(["git", "-C", str(root), "symbolic-ref", "--short", "-q", "HEAD"], capture_output=True, text=True)  # O(1) git
    return r.stdout.strip() or None if r.returncode == 0 else None  # O(1)


def _telemetry_run_start(run_keys: dict[str, Any], sl_dir: Path, plan_path: str, plan: Plan) -> None:  # O(file)
    try:  # never raises | O(1)
        import orchestrator  # O(1)
        import telemetry  # O(1)
        root = stable_root(plan_path)  # O(d)
        try:  # O(1)
            rel = Path(plan_path).resolve().relative_to(root.resolve()).as_posix()  # O(d)
        except ValueError:  # a plan outside the repository | O(1)
            rel = Path(plan_path).name  # O(1)
        m = re.search(r"^\*\*Detail:\*\*[ \t]*(\S[^\n]*?)[ \t]*$", Path(plan_path).read_text(encoding="utf-8"), re.M)  # O(file)
        sid = run_keys.get("run_session")  # O(1)
        tags = orchestrator.run_tags(sl_dir, sid)  # O(file)
        telemetry.emit("run_start", sd=sl_dir, cwd=str(root), session=sid, plan=rel, tasks=len(plan.tasks),  # O(s)
                       detail=m.group(1) if m else None, branch=_head_branch(root), **tags)
    except Exception:  # noqa: BLE001 | O(1)
        pass  # O(1)


def cmd_lint_stable(args: argparse.Namespace) -> int:  # O(lint + n*k*s)
    import orchestrator  # human mode: no lint --stable (and so no dispatch) before approval | O(1)
    import state  # O(1)
    resolve_plan(args.plan)  # a plan that exists nowhere never binds, mkdirs or moves (#998) | O(d)
    try:  # bind before the gate check: a gate pending in the session's previous folder moves here first | O(1)
        state.bind(stable_root(args.plan) / ".superlite")  # O(b + d)
    except state.Owned as e:  # O(1)
        print(f"lint --stable: {e}", file=sys.stderr)  # O(1)
        return 2  # O(1)
    blocked = orchestrator.require(args.plan, "lint --stable")  # O(file)
    if blocked:  # O(1)
        log_refusal(stable_root(args.plan) / ".superlite", "lint --stable", orchestrator.BLOCK)  # a refusal is a superlite-side stop (#140) | O(len)
        return blocked  # O(1)
    import start_gate  # O(1)
    gate = start_gate.check(stable_root(args.plan), Path(args.plan), Path.cwd(), (Path(__file__).resolve().parent / "sl").as_posix())  # O(f)
    start_gate.report(gate, stable_root(args.plan))  # O(m)
    if not gate.ok:  # no stable.json is written when blocked | O(1)
        log_refusal(stable_root(args.plan) / ".superlite", "lint --stable", gate.messages[0] if gate.messages else gate.mode)  # O(len)
        return 2  # O(1)
    plan = Plan.load(args.plan)  # O(C+L)
    issues, warnings = lint_plan(plan, args)  # O(lint)
    stable, fix, plan_issues = stable_partition(plan, issues, warnings)  # O(n + e*n)
    sl_dir = stable_root(args.plan) / ".superlite"  # O(d)
    out = sl_dir / "stable.json"  # O(1)
    interfaces = {t: task_interface(plan.by_id[t]) for t in stable if t in plan.by_id}  # O(n*k*s)
    old: dict[str, Any] = {}  # O(1)
    if out.is_file():  # O(1)
        try:  # O(1)
            old = json.loads(out.read_text(encoding="utf-8"))  # O(S)
        except ValueError:  # O(1)
            old = {}  # O(1)
    old_if = old.get("interfaces") or {}  # O(1)
    old_blocks = old.get("blocks") or {}  # O(1)
    sent = dispatched_tasks(sl_dir)  # O(c)
    records = _sent_records(sl_dir / "sent.json")  # O(S)
    old_if, old_blocks = dict(old_if), dict(old_blocks)  # O(n) copies: `old` stays as read
    for t in sent:  # a dispatched task is compared with the block as sent, not as last linted (#1315) | O(sent)
        rec = records.get(t)  # O(1)
        if isinstance(rec, dict) and "block" in rec and "interface" in rec:  # O(1)
            old_blocks[t], old_if[t] = rec["block"], rec["interface"]  # O(1)
    frozen_ids = set(sent)  # the freeze keys on dispatch; a task only listed stable was never sent | O(c)
    frozen: list[str] = []  # O(1)
    for t in sorted(frozen_ids, key=nkey):  # O(n log n)
        if t in sent and t in old_if and t not in plan.by_id:  # a rewrite dropped a dispatched block | O(1)
            frozen.append(f"FROZEN: {t} dispatched block was removed or renumbered; restore it unchanged")  # O(1)
            continue  # O(1)
        if t not in old_if or t not in plan.by_id:  # O(1)
            continue  # O(1)
        new_i = task_interface(plan.by_id[t])  # O(k*s)
        if t in sent and t in old_blocks and block_hash(plan.by_id[t]) != old_blocks[t] and new_i == old_if[t]:  # O(block)
            frozen.append(f"FROZEN: {t} block changed after dispatch; restore it unchanged (a rewrite must keep dispatched blocks identical)")  # O(1)
            if t not in stable:  # O(n)
                stable.append(t)  # O(1)
                fix = [f for f in fix if f["task"] != t]  # O(n)
            continue  # O(1)
        if new_i != old_if[t] and new_i != _renormalised(old_if[t]):  # a stored interface the current parser reads as the new one moved only through a parser change | O(k*s)
            frozen.append(f"FROZEN: {t} interface changed after dispatch: {_iface_str(old_if[t])} -> {_iface_str(new_i)}; add a follow-up fix task")  # O(s)
            interfaces[t] = old_if[t]  # keep the old entry | O(1)
            if t not in stable:  # O(n)
                stable.append(t)  # O(1)
                fix = [f for f in fix if f["task"] != t]  # O(n)
    stable.sort(key=nkey)  # O(n log n)
    blocks = {t: (old_blocks[t] if t in sent and t in old_blocks else block_hash(plan.by_id[t]))  # O(n*block)
              for t in stable if t in plan.by_id}
    ready = startable(plan, sl_dir)  # drafts and tasks with an uncommitted dependency wait | O(L + n + e)
    pending = [t for t in stable if t not in sent and t in ready]  # O(n)
    notes: dict[str, str] = {}  # " (planned haiku: reason)" per task off its planned tier | O(1)
    stats_line, pred = "", ""  # O(1)
    tiers: dict[str, str] = {}  # per-task tier from config/routing.json, computed here once | O(1)
    try:  # O(1)
        import routing  # O(1) lazy
        rep = schedule_report(plan, args)  # O(n*(n+e))
        import history  # O(1)
        stats = history.project_stats(sl_dir)  # O(file)
        gated: list[str] = []  # O(1)
        tiers = {t: v for t, v in routing.compute_tiers(plan, rep["critical_path"], rep["times"], None, stats, gated).items() if t in stable}  # O(n)
        focus = review_focus_cases(plan)  # O(L)
        for t in plan.tasks:  # why a task left its planned **Model:** tier | O(n)
            if t.id not in tiers:  # O(1)
                continue  # O(1)
            planned = (t.features.get("model") or "").lower() or None  # O(k*s)
            note = routing.tier_note(routing.task_features(t, focus, set(rep["critical_path"]), rep["times"]), tiers[t.id], planned, t.id in gated)  # O(s)
            if note:  # O(1)
                notes[t.id] = f" (planned {planned}: {note})"  # O(1)
        stats_line = f"stats: n={stats.get('rows', 0)}" + (f" (history gate kept {' '.join(sorted(set(gated)))} off haiku)" if gated else "")  # O(n)
        pred = f"predicted: {rep['total_min']:.1f} min"  # O(1)
        inputs_note = ""  # O(1)
        try:  # cost from the predictor (history-refit coefficients when enough rows) | O(n)
            import predict  # O(1)
            coef = predict.load_coef()  # O(S)
            cost = predict.predict_plan(plan, predict.load_models(), coef)["totals"]["cost_usd"]["total"]  # O(n*M)
            pred += f", ${cost:.2f}"  # O(1)
            fr = predict.final_review(coef)  # O(1)
            pred += f", final review {fr['rounds']:g} rounds {fr['min']:.1f} min ({fr['source']})"  # O(1)
            inputs_note = forecast_inputs_note(coef)  # O(1)
        except Exception:  # noqa: BLE001 | O(1)
            pass  # O(1)
        pred += " (history-backed)" if stats.get("rows", 0) >= 30 else " (shipped coefficients)"  # O(1)
        pred += " · " + inputs_note if inputs_note else ""  # O(1)
    except Exception as e:  # tiers never block a lint | O(1)
        print(f"routing: tiers not computed ({e})", file=sys.stderr)  # O(1)
    plan_issues = list(plan_issues) + frozen  # O(1)
    print("STABLE: " + " ".join(stable))  # O(n)
    print("FIX:")  # O(1)
    for f in fix:  # O(n)
        print(f"  {f['task']}: " + " | ".join(f["reasons"]))  # O(r)
    for pi in plan_issues:  # O(issues)
        print(f"  PLAN: {pi}")  # O(1)
    for w in warnings:  # O(w)
        if w.startswith(("NOTE: ", "WARNING", "EDGE: ")):  # O(1)
            print(w)  # O(1)
    line = refresh_adapter(args.plan)  # a stale probe adapter is rebuilt here (#423) | O(file + entries)
    if line:  # O(1)
        print(line)  # O(1)
    brief = sl_dir / "briefs" / "wave0.md"  # O(1)
    first = []  # T0 agent line, printed once | O(1)
    unsent = [t for t in stable if t not in sent]  # T0 is next while any stable task is unsent, startable or waiting | O(n)
    if unsent and not brief.is_file() and "T0" not in sent and not wave0_off(args.plan):  # O(C)
        try:  # the skeleton brief comes with the first lint: one command, nothing to author | O(1)
            import wave0  # O(1) lazy (wave0 imports this module)
            line, tid, _, _ = wave0.write_brief(args.plan)  # O(L + q*s)
            if tid not in pending and tid not in sent:  # O(n)
                first = [line]  # O(1)
        except Exception as e:  # never blocks the lint | O(1)
            print(f"wave0: brief not written ({e})", file=sys.stderr)  # O(1)
    for line in first:  # O(1)
        print("START FIRST (Wave 0 skeleton, T0): " + line)  # O(1)
    waiting: set[str] = set()  # stub owners held until T0 commits; read after the brief (it writes wave0.json) | O(1)
    wid = "T0"  # O(1)
    try:  # O(1)
        import next_tasks as nt  # O(1) lazy
        waiting = nt.wave0_waiting(sl_dir)  # O(ledger + brief)
        meta = json.loads((sl_dir / "briefs" / "wave0.json").read_text(encoding="utf-8"))  # O(brief)
        wid = meta["id"] if isinstance(meta.get("id"), str) else "T0"  # O(1)
    except Exception:  # noqa: BLE001 | O(1)
        pass  # O(1)
    hold_why: dict[str, str] = {}  # tasks held by `sl hold`, with the reason | O(1)
    try:  # O(1)
        import next_tasks as nt  # O(1) lazy
        import commit_task as ct  # O(1) lazy
        done = ct.committed_tasks(sl_dir / "progress.md")  # a committed task is no longer held, as in dispatch, finish and hold | O(ledger)
        hold_why = {t: r for t, r in nt.held_tasks(sl_dir / "progress.md").items() if t not in done}  # O(ledger)
    except Exception:  # noqa: BLE001 | O(1)
        pass  # O(1)
    held = sorted((t for t in stable if t in waiting and t not in sent), key=nkey)  # O(n log n)
    hold_ids = sorted((t for t in stable if t in hold_why and t not in sent), key=nkey)  # O(n log n)
    blocked_by_hold = set(hold_why)  # a held task and everything that depends on it stays out of DISPATCH NOW | O(1)
    if hold_why:  # O(1)
        try:  # O(1)
            g = parse_taskgraph(plan)  # O(L*s + R*M + e log n)
            grew = True  # O(1)
            while grew:  # O(n) rounds worst case
                more = {t for t, deps in g.items() if t not in blocked_by_hold and blocked_by_hold & set(deps)}  # O(n*d)
                grew = bool(more)  # O(1)
                blocked_by_hold |= more  # O(n)
        except PlanError:  # no graph: only the held ids | O(1)
            pass  # O(1)
    pending = [t for t in pending if t not in waiting and t not in blocked_by_hold]  # O(n)
    if (pending or first) and fix:  # O(1)
        print("SEND BEFORE ANY PLAN EDIT: " + " ".join((["T0"] if first else []) + pending)  # O(n)
              + f" (send them in this turn; only then patch {' '.join(f['task'] for f in fix)})")
    if pending or first:  # the progress line, ready to run in the same message as the Agent calls | O(n)
        print('THEN LOG (same message): echo "- unblocked: dispatched ' + " ".join((["T0"] if first else []) + pending)
              + ' at $(date +%H:%M:%S); waiting on fixes: ' + (" ".join(f["task"] for f in fix) or "none") + '" >> .superlite/progress.md')
    try:  # run-time control line, only when something changed and metrics exist | O(compute)
        import budget  # O(1)
        budget.maybe_print(args.plan, str(sl_dir))  # O(compute)
    except Exception:  # noqa: BLE001 | O(1)
        pass  # O(1)
    if tiers:  # O(n)
        if stats_line:  # empty when routing failed after the tiers were computed (#1360) | O(1)
            print(stats_line + "; " + pred)  # O(1)
        print("TIERS: " + " ".join(f"{t}={tiers[t]}" + notes.get(t, "") for t in stable if t in tiers))  # O(n)
    if held:  # O(1)
        print(f"WAIT FOR {wid}: " + " ".join(held) + f" (they hold {wid}'s stub files; dispatch offers them once commit_task {wid} succeeds or the ledger has - Ruling: skip {wid})")  # O(n)
    for hid in hold_ids:  # O(n)
        print(f"HELD: {hid} ({hold_why[hid]}; `sl hold --release {hid}` puts it back)")  # O(1)
    print("DISPATCH NOW: " + (" ".join(pending) if pending else "none"))  # O(n)
    accepted = [w[len("NOTE: "):] for w in warnings if w.startswith("NOTE: accepted Ruling: sequential")]  # for finish | O(w)
    (sl_dir / "chain-rulings.json").parent.mkdir(parents=True, exist_ok=True)  # O(1)
    (sl_dir / "chain-rulings.json").write_text(json.dumps(accepted, indent=1), encoding="utf-8")  # O(w)
    out.parent.mkdir(parents=True, exist_ok=True)  # O(1)
    gate_keys = {k: old[k] for k in ("worktree", "baseline_dirty") if k in old} if gate.mode == "resumed" else {"worktree": gate.mode, "baseline_dirty": gate.baseline}  # kept after the first run | O(1)
    run_keys, tel_start = _telemetry_run(old, sl_dir)  # O(S)
    out.write_text(json.dumps({"stable": stable, "fix": fix, "plan_issues": plan_issues, "interfaces": interfaces, "blocks": blocks, "tiers": tiers, "plan": str(Path(args.plan).resolve()), **gate_keys, **run_keys}, indent=1), encoding="utf-8")  # O(S)
    if tel_start:  # O(1)
        _telemetry_run_start(run_keys, sl_dir, args.plan, plan)  # O(file)
    entry = {"time": datetime.now().isoformat(timespec="seconds"), "stable": len(stable), "fix": len(fix),  # O(n)
             "stable_ids": stable, "newly_stable": [t for t in stable if t not in set(old.get("stable") or [])],
             "dispatched": sorted(sent & set(stable), key=nkey), "pending": pending, "frozen": len(frozen)}
    with (sl_dir / "lint-log.jsonl").open("a", encoding="utf-8") as fh:  # O(1)
        fh.write(json.dumps(entry) + "\n")  # O(n)
    if stable and not frozen:  # the fixed forecast `report` compares against, written once | O(1) after the first
        try:  # O(1)
            import report  # O(1) lazy (report imports this module)
            report.save_projection(args.plan, sl_dir)  # O(n*(n + e)) first time
        except Exception as e:  # never blocks a lint | O(1)
            print(f"report: projection not saved ({e})", file=sys.stderr)  # O(1)
    return 0 if stable and not frozen else 1  # O(1)


def cmd_prune(args: argparse.Namespace) -> int:  # O(prune)
    import shape  # O(1)
    edges = shape.prune(args.plan, None, getattr(args, "dir", None))  # O(e*n*(n + e))
    print("pruned: " + (", ".join(f"{a}->{b}" for a, b in edges) if edges else "no removable edges"))  # O(e)
    return 0  # O(1)


def cmd_lint(args: argparse.Namespace) -> int:  # O(lint) total
    if getattr(args, "stable", False):
        return cmd_lint_stable(args)
    plan = Plan.load(args.plan)  # O(C+L)
    review = is_review_plan(plan.path)  # O(s)
    issues, warnings = lint_review_plan(plan, getattr(args, "spec", None)) if review else lint_plan(plan, args)  # O(lint)
    for w in warnings:  # O(w) iterations
        print(w)  # O(1)
    line = None if review else refresh_adapter(args.plan, write=False)  # plain lint only says how to rebuild (#423) | O(file + entries)
    if line:  # O(1)
        print(line)  # O(1)
    for i in issues:  # O(issues) iterations
        print(f"ISSUE: {i}")  # O(1)
    if issues:  # O(1)
        print(f"lint: {len(issues)} issue(s)")  # O(1)
        return 1  # O(1)
    print("lint: ok")  # O(1)
    return 0  # O(1)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def add_predictor_args(p: argparse.ArgumentParser) -> None:  # O(1)
    p.add_argument("--models", help="models.json (default: config/models.json)")  # O(1)
    p.add_argument("--coef", help="predictor.json (default: config/predictor.json)")  # O(1)
    p.add_argument("--stated", action="store_true",  # O(1)
                   help="use stated Est. time lines even where features exist (default: features win)")  # O(1)


def build_parser() -> argparse.ArgumentParser:  # O(1) total
    ap = argparse.ArgumentParser(prog="plan_tools.py", description=__doc__.splitlines()[0])  # O(1)
    sub = ap.add_subparsers(dest="cmd", required=True)  # O(1)

    p = sub.add_parser("taskgraph", help="print task -> dependencies JSON; seams and mergeable warnings on stderr")  # O(1)
    p.add_argument("--plan", required=True)  # O(1)
    p.add_argument("--format", choices=("graph", "full"), default="graph",  # O(1)
                   help="full: {graph, seams, mergeable, status, kind} on stdout")  # O(1)
    add_predictor_args(p)  # O(1)
    p.set_defaults(func=cmd_taskgraph)  # O(1)

    p = sub.add_parser("stubs", help="write interface stubs from Produces lines")  # O(1)
    p.add_argument("--plan", required=True)  # O(1)
    p.add_argument("--root", default=".")  # O(1)
    p.add_argument("--dry-run", action="store_true")  # O(1)
    p.set_defaults(func=cmd_stubs)  # O(1)

    p = sub.add_parser("schedule", help="simulate the ready queue; optionally insert a Gantt into the plan")  # O(1)
    p.add_argument("--plan", required=True)  # O(1)
    p.add_argument("--cap", type=int, default=DEFAULT_CAP)  # O(1)
    p.add_argument("--target-min", type=float, default=None)  # O(1)
    p.add_argument("--tail-min", type=float, default=None, help="minutes after the build (default from predictor.json)")  # O(1)
    p.add_argument("--insert", action="store_true")  # O(1)
    p.add_argument("--json", action="store_true")  # O(1)
    add_predictor_args(p)  # O(1)
    p.set_defaults(func=cmd_schedule)  # O(1)

    p = sub.add_parser("prune", help="drop taskgraph edges whose interfaces all have e.g. examples (consumer not dispatched), then schedule --insert")  # O(1)
    p.add_argument("--plan", required=True)  # O(1)
    p.add_argument("--dir", help=".superlite folder (default: next to the plan's root)")  # O(1)
    p.set_defaults(func=cmd_prune)  # O(1)

    p = sub.add_parser("lint", help="check the plan; MISSED TARGET is a warning (exit 0)")  # O(1)
    p.add_argument("--plan", required=True)  # O(1)
    p.add_argument("--spec")  # O(1)
    p.add_argument("--cap", type=int, default=DEFAULT_CAP)  # O(1)
    p.add_argument("--target-min", type=float, default=None)  # O(1)
    p.add_argument("--tail-min", type=float, default=None)  # O(1)
    p.add_argument("--max-task-min", type=float, default=None, help="override size_band.high_min for this run")  # O(1)
    p.add_argument("--max-chars", type=int, default=None, help=f"plan size NOTE threshold (default: header **Max chars:** or {DEFAULT_MAX_CHARS})")  # O(1)
    p.add_argument("--stable", action="store_true", help="partition tasks into STABLE and FIX; writes .superlite/stable.json")
    add_predictor_args(p)  # O(1)
    p.set_defaults(func=cmd_lint)  # O(1)

    p = sub.add_parser("external", help="tree, test, commit and done steps of a task that changes another repository (**Repo:**)")  # O(1)
    p.add_argument("task")  # O(1)
    p.add_argument("--plan", required=True)  # O(1)
    mode = p.add_mutually_exclusive_group()  # O(1)
    mode.add_argument("--test", action="store_true", help="run the **Repo test:** command in the tree")  # O(1)
    mode.add_argument("--commit", action="store_true", help="commit the Owns files of the tree, print the ship step")  # O(1)
    mode.add_argument("--done", action="store_true", help="record the task in the ledger and free its pool agent")  # O(1)
    p.add_argument("--sha", help="--done: the shipped commit (default: the one --commit saved)")  # O(1)
    p.add_argument("--timeout", type=float, default=600, help="--test: seconds (default 600)")  # O(1)
    p.add_argument("--ledger", help="--done: ledger file (default: the run's progress.md)")  # O(1)
    p.add_argument("--pool", help="--done: pool file (default: the run's pool.json)")  # O(1)
    p.set_defaults(func=cmd_external)  # O(1)

    for name in REVIEW_COMMANDS:  # O(1)
        sub.add_parser(name, help="implemented in pt_review.py")  # O(1)
    return ap  # O(1)


def _utf8_streams() -> None:  # O(1)
    for s in (sys.stdout, sys.stderr):  # O(1)
        if isinstance(s, io.TextIOWrapper):  # O(1)
            try:  # O(1)
                s.reconfigure(encoding="utf-8")  # O(1)
            except Exception:  # noqa: BLE001 | O(1)
                pass  # O(1)


def main(argv: list[str] | None = None) -> int:  # O(1) + dispatch
    """Dispatch. adapter/packet/contract go to pt_review.main(argv) with the subcommand name kept in argv."""  # O(1)
    argv = list(sys.argv[1:] if argv is None else argv)  # O(1)
    _utf8_streams()  # O(1)
    if argv and argv[0] in REVIEW_COMMANDS:  # O(1)
        # pt_review.main receives the FULL argv, including the subcommand name as argv[0].
        if str(SCRIPT_DIR) not in sys.path:  # O(1)
            sys.path.insert(0, str(SCRIPT_DIR))  # O(1)
        import pt_review  # O(1)
        try:  # O(1)
            keep = argv[0] == "packet" and "--inline" in argv  # O(len argv)
            for i, tok in enumerate(argv):  # a run folder after --plan becomes its plan file; `packet --inline` keeps it as its state folder (#1575) | O(len argv)
                if tok == "--plan" and i + 1 < len(argv):  # O(1)
                    argv[i + 1] = anchor_plan(argv[i + 1])  # O(d)
                    if not keep and Path(argv[i + 1]).is_dir():  # O(1)
                        argv[i + 1] = str(resolve_plan(argv[i + 1]))  # O(d)
                elif tok.startswith("--plan="):  # O(1)
                    val = anchor_plan(tok[7:])  # O(d)
                    if not keep and Path(val).is_dir():  # O(1)
                        val = str(resolve_plan(val))  # O(d)
                    argv[i:i + 1] = ["--plan", val]  # O(len argv)
                    break  # O(1)
        except PlanError as exc:  # O(1)
            print(f"error: {exc}", file=sys.stderr)  # O(1)
            return exc.code  # O(1)
        rc = pt_review.main(argv)  # O(1)
        return rc  # O(1) the exit code stays pt_review's
    args = build_parser().parse_args(argv)  # O(1)
    try:  # O(1)
        if isinstance(getattr(args, "plan", None), str):  # O(1)
            args.plan = anchor_plan(args.plan)  # O(d)
            if Path(args.plan).is_dir():  # O(1)
                args.plan = str(resolve_plan(args.plan))  # O(d)
        rc: int = args.func(args)  # O(1)
        return rc  # O(1)
    except PlanError as exc:  # O(1)
        print(f"error: {exc}", file=sys.stderr)  # O(1)
        return exc.code  # O(1)


if __name__ == "__main__":  # O(1)
    sys.exit(main())  # O(1)
