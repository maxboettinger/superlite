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
from __future__ import annotations

import argparse
import ast
import configparser
import difflib
import hashlib
import importlib.util
import io
import json
import os
import re
import shlex
import signal
import subprocess
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any, NamedTuple

if TYPE_CHECKING:
    from typing_extensions import Self

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
import jsonfile  # noqa: E402
CONFIG_DIR = SCRIPT_DIR.parent / "config"
REVIEW_COMMANDS = ("adapter", "packet", "contract")
IMPLEMENTER_PREFIX = 18000
CTX_CEILING = 80000
MERGE_MIN_VARIABLE = 18000  # taskgraph advisory only
MERGE_MIN_MINUTES = 1.0  # taskgraph advisory only
DEFAULT_CAP = 10
DEFAULT_SIZE_BAND = {"low_min": 1.5, "high_min": 6.0}  # used when predictor.json has no size_band
DEFAULT_MAX_CHARS = 15000

TASK_ID = r"[A-Z]{1,3}\d+[a-z]*"  # T1, S2, UI3a
TASK_ID_RE = re.compile(rf"^{TASK_ID}$")
HEADING_RE = re.compile(rf"^#{{3,4}}\s+({TASK_ID})\b(.*)$")
ANY_HEADING_RE = re.compile(r"^#{1,4}\s")
FIELD_RE = re.compile(r"^\*\*([^*:]+?)(?:\s*\([^)]*\))?:\*\*\s*(.*)$")
EG_RE = re.compile(r"^\s*(?:[-*]\s+)?(?:\*\*)?e\.g\.(?:\*\*)?:?\s*(.+?)\s*$", re.I)  # an example line under Produces
FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})(.*)$")


class PlanError(Exception):
    def __init__(self, message: str, code: int = 2) -> None:
        super().__init__(message)
        self.code = code


def run_plan(sd: Path) -> Path | None:
    """The plan of the run in sd: stable.json's, then pool.json's `plan` (an existing file; a relative one is also tried against sd's parent), else sd/plan.md; None when none."""
    for name in ("stable.json", "pool.json"):
        try:
            p = json.loads((sd / name).read_text(encoding="utf-8")).get("plan")
        except (OSError, ValueError, AttributeError):
            continue
        if not isinstance(p, str) or not p:
            continue
        for cand in (Path(p), sd.parent / p):
            if cand.is_file():
                return cand
    return sd / "plan.md" if (sd / "plan.md").is_file() else None


def resolve_plan(path: str) -> Path:
    """A plan file is itself; a run folder is its plan file; PlanError when neither exists."""
    p = Path(path)
    if p.is_file():
        return p
    if p.is_dir():
        import state  # lazy: no import cycle
        found = run_plan(state.plan_dir(path))
        if found is None:
            raise PlanError(f"--plan {path} is a run folder with no plan file (stable.json, pool.json and plan.md name none); pass the plan file")
        return found
    raise PlanError(f"plan not found: {path}")


def anchor_plan(value: str, cwd: str | None = None) -> str:
    """A relative --plan that names nothing at cwd, resolved at the enclosing checkout's top (a bare `.superlite`: the nearest run, #707); else unchanged. Creates nothing (#998)."""
    import state  # lazy: no import cycle
    if not value or os.path.isabs(value):
        return value
    base = Path(cwd) if cwd else state._abs(".")
    if (base / value).exists():
        return value
    top = state.git_root(base)
    if os.path.normpath(value) == ".superlite":
        for d in (base, *base.parents):
            if state.holds_run_state(d / ".superlite"):
                return str(d / ".superlite")
            if d == top or top is None:
                break
        return value
    if top is not None and (top / value).exists():
        return str(top / value)
    return value


def is_task(tid: str, has_owns: bool) -> bool:
    """`T1` is always a task; another prefix (`S1`, `UI3`) only with an **Owns:** field, so `### S3 storage` stays prose."""
    return bool(re.match(r"T\d", tid)) or has_owns


def nkey(tid: str) -> tuple[str, int, str]:
    m = re.match(r"([A-Z]{1,3})(\d+)([a-z]*)$", tid)
    return (str(m.group(1)), int(m.group(2)), str(m.group(3))) if m else ("\uffff", 10**9, tid)


# --------------------------------------------------------------------------
# Plan parsing
# --------------------------------------------------------------------------

@dataclass
class FenceBlock:
    start: int  # index of opening fence line
    end: int  # index of closing fence line (or last line if unterminated)
    info: str
    content: list[str]


TASK_FIELDS = frozenset({
    "owns", "components", "loc owned", "tests", "kind", "model", "est. time", "est. context", "consumes",
    "produces", "covers", "review focus", "test code", "steps", "notes", "status",
})
CAND_RE = re.compile(r"^#{2,3}\s+(.+?)\s*#*\s*$")


def heading_phrase(title: str, *, lower: bool = True) -> str:
    t = re.sub(r"[`*]", "", title).strip()
    t = re.sub(r"^\d+(?:\.\d+)*\.?\s+", "", t)
    out = " ".join(t.rstrip(":").split())
    return out.lower() if lower else out


def ref_headings(lines: list[str], fenced: list[bool]) -> set[int]:
    cands: dict[int, str] = {}
    for i, ln in enumerate(lines):
        if fenced[i] or HEADING_RE.match(ln):
            continue
        m = CAND_RE.match(ln)
        ph = heading_phrase(m.group(1)) if m else ""
        if ph:
            cands[i] = ph
    count: dict[str, int] = {}
    for ph in cands.values():
        count[ph] = count.get(ph, 0) + 1
    rep = {i for i, ph in cands.items() if count[ph] > 1}
    out: set[int] = set()
    for i in sorted(rep):
        for j in range(i + 1, len(lines)):
            if fenced[j] or not lines[j].strip() or j in rep:
                continue
            if ANY_HEADING_RE.match(lines[j]):
                break
            fm = FIELD_RE.match(lines[j].strip())
            if fm and fm.group(1).strip().lower() in TASK_FIELDS:
                out.add(i)
                break
    return out


def scan_fences(lines: list[str]) -> tuple[list[bool], list[FenceBlock]]:
    """Return (fenced flags per line, top-level fence blocks)."""
    flags: list[bool] = []
    blocks: list[FenceBlock] = []
    opened = None  # (char, length, info, start)
    for i, ln in enumerate(lines):
        m = FENCE_RE.match(ln)
        if opened is None:
            if m:
                opened = (m.group(1)[0], len(m.group(1)), m.group(2).strip(), i)
                flags.append(True)
            else:
                flags.append(False)
        else:
            flags.append(True)
            if m and m.group(1)[0] == opened[0] and len(m.group(1)) >= opened[1] and not m.group(2).strip():
                blocks.append(FenceBlock(opened[3], i, opened[2], lines[opened[3] + 1:i]))
                opened = None
    if opened is not None:
        blocks.append(FenceBlock(opened[3], len(lines) - 1, opened[2], lines[opened[3] + 1:]))  # slice copy
    return flags, blocks


def hidden_tasks(plan: "Plan") -> tuple[int, list[str]] | None:
    """(1-based line of an unclosed last fence, ids of task headings it swallows), None when there is none."""
    b = plan.blocks[-1] if plan.blocks else None
    if b is None or len(b.content) != b.end - b.start:  # terminated blocks hold end - start - 1 lines
        return None
    ids: list[str] = [m.group(1) for m in (HEADING_RE.match(ln) for ln in b.content) if m]
    return (b.start + 1, ids) if ids else None


def expand_braces(s: str) -> list[str]:
    m = re.search(r"\{([^{}]*)\}", s)
    if not m:
        return [s]
    out: list[str] = []
    for alt in m.group(1).split(","):
        out.extend(expand_braces(s[:m.start()] + alt.strip() + s[m.end():]))
    return out


def split_top_level(s: str, sep: str = ",") -> list[str]:
    parts, depth, cur = [], 0, ""
    for ch in s:
        if ch in "{([":
            depth += 1
        elif ch in "})]":
            depth -= 1
        if ch == sep and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return [p.strip() for p in parts if p.strip()]


def strip_ticks(s: str) -> str:
    return s.strip().strip("`").strip()


@dataclass
class Task:
    id: str
    title: str = ""
    heading: str = ""
    line: int = 0
    fields: dict[str, list[str]] = field(default_factory=dict)
    text: str = ""  # whole section text
    synthetic: bool = False

    @property
    def status(self) -> str:
        """`draft` when the block has `**Status:** draft` (any case); anything else is `approved`."""
        return "draft" if self.field_text("status").strip().lower() == "draft" else "approved"

    def field_text(self, name: str) -> str:
        return " ".join(x for x in self.fields.get(name, []) if x).strip()

    @property
    def repo(self) -> dict[str, Any] | None:  # the external repository this task changes, None for a local task
        if not self.fields.get("repo"):
            return None
        return {"root": strip_ticks(self.field_text("repo")), "test": strip_ticks(self.field_text("repo test")), "ship": strip_ticks(self.field_text("repo ship"))}

    @property
    def also_touches(self) -> list[str]:  # the Also-touches entries, braces expanded
        out: list[str] = []
        for raw in self.fields.get("also-touches", []):
            for part in split_top_level(raw):
                part = strip_ticks(part.lstrip("-* ").strip())
                out.extend(expand_braces(part) if part else [])
        return out

    @property
    def owns(self) -> list[str]:  # the local view: an external task owns nothing here
        return [] if self.repo else self.written_owns

    @property
    def written_owns(self) -> list[str]:
        out: list[str] = []
        for raw in self.fields.get("owns", []):
            for part in split_top_level(raw):
                part = strip_ticks(part.lstrip("-* ").strip())
                if part:
                    out.extend(expand_braces(part))
        return out

    @property
    def owned_sources(self) -> list[str]:
        res = []
        for p in self.owns:
            q = p.replace("\\", "/")
            name = q.rsplit("/", 1)[-1]
            if q.endswith(".py") and not q.startswith("tests/") and "/tests/" not in q and not name.startswith("test_"):
                res.append(q)
        return res

    def _items(self, name: str) -> list[str]:
        items: list[str] = []
        for raw in self.fields.get(name, []):
            raw = raw.strip()
            if not raw:
                continue
            for part in re.split(r"\s+·\s+", raw):
                part = strip_ticks(part.lstrip("-* ").strip())
                if part:
                    items.append(part)
        return items

    @property
    def produces(self) -> list[str]:
        return self._items("produces")

    @property
    def examples(self) -> list[str]:
        """`e.g.` lines: hand-built examples of what the Produces interfaces return (a call and its result)."""
        return [strip_ticks(x.strip()) for x in self.fields.get("e.g.", []) if x.strip()]

    @property
    def consumes(self) -> list[str]:
        # `none ...`, `(existing)`/`(exists)` and `existing ...` name no producing task
        return [i for i in self._items("consumes")
                if not re.search(r"^none\b|\((?:existing|exists)\)\s*$|^existing\s", strip_ticks(i), re.I)]

    @property
    def contract_text(self) -> str:
        return self.field_text("contract") or self.field_text("notes")

    @property
    def stated_time(self) -> float | None:
        m = re.search(r"Est\.\s*time[:\s]+~?\s*(\d+(?:\.\d+)?)\s*min", self.heading)
        if m:
            return float(m.group(1))
        m = re.match(r"~?\s*(\d+(?:\.\d+)?)\s*min", self.field_text("est. time"))
        return float(m.group(1)) if m else None

    @property
    def stated_context(self) -> int | None:
        m = re.search(r"Est\.\s*context[:\s]+~?\s*(\d+(?:\.\d+)?)\s*k", self.heading)
        if not m:
            m = re.match(r"~?\s*(\d+(?:\.\d+)?)\s*k", self.field_text("est. context"))
        return int(round(float(m.group(1)) * 1000)) if m else None

    @property
    def complexity(self) -> int | None:
        m = re.search(r"Complexity\s+(\d+)", self.heading)
        return int(m.group(1)) if m else None

    @property
    def features(self) -> dict[str, Any]:
        """Measurable features incl. the legacy Est. time parenthetical as a fallback."""
        return self._features(True)

    @property
    def explicit_features(self) -> dict[str, Any]:
        """Only what the plan states as fields: **Features:** or **Components/LOC owned/Tests/Model/Kind:**."""
        return self._features(False)

    @property
    def has_features(self) -> bool:
        """True when the coordinator wrote features; then the predictor's value wins over Est. time."""
        return bool(set(self.explicit_features) & {"components", "loc", "tests"})

    def _features(self, parenthetical: bool) -> dict[str, Any]:
        f: dict[str, Any] = {}

        def take(text: str) -> None:
            for key, pat in (
                ("components", r"components?\s*[=:]?\s*(\d+)|(\d+)\s+components?"),
                ("loc", r"\bloc(?:\s+owned)?\s*[=:]?\s*~?(\d+)|(?:about\s+|~)?(\d+)\s*loc\b"),
                ("docs_chars", r"docs?(?:\s+chars)?\s*[=:]\s*(\d+)"),
                ("reads_loc", r"reads?(?:\s+loc)?\s*[=:]\s*(\d+)"),
            ):
                if key in f:
                    continue
                m = re.search(pat, text, re.I)
                if m:
                    f[key] = int(next(g for g in m.groups() if g))
            if "tests" not in f:
                m = re.search(r"tests?\s*[=:]\s*(fast|slow|build)|\b(fast|slow)\s+tests?\b", text, re.I)
                if m:
                    f["tests"] = (m.group(1) or m.group(2)).lower()
            if "model" not in f:
                m = re.search(r"model\s*[=:]\s*([A-Za-z][\w.\-]*)", text, re.I)
                if m:
                    f["model"] = m.group(1).lower()

        take(self.field_text("features"))
        km = re.search(r"\b(mechanical|design)\b", self.field_text("kind"), re.I)
        if km:
            f["kind"] = km.group(1).lower()  # absent line means design
        for name, key in (("components", "components"), ("loc owned", "loc"), ("loc", "loc"),
                          ("model", "model"), ("tests", "tests"), ("test speed", "tests")):
            val = self.field_text(name)
            if val and key not in f:
                take(f"{key}={val}")
        if parenthetical and ("loc" not in f or "components" not in f or "tests" not in f):
            m = re.search(r"\(([^)]*)\)", self.field_text("est. time"))
            if m:
                take(m.group(1))
        return f


def pin_files(text: str) -> list[str]:  # the paths of the first header line `**Pin:** <path>, <path>` (#1514)
    head = re.split(r"^#{2,}\s", text, maxsplit=1, flags=re.M)[0]
    m = re.search(r"^\*\*Pin:\*\*(.*)$", head, re.M | re.I)
    names = (part.strip(" \t\r`") for part in m.group(1).split(",")) if m else ()
    return list(dict.fromkeys(n for n in names if n))  # keeps order, drops repeats


class Plan:
    def __init__(self, text: str, path: Path | None = None) -> None:
        self.path = path
        self.eol = "\r\n" if "\r\n" in text else "\n"
        self.text = text.replace("\r\n", "\n")
        self.lines = self.text.split("\n")
        self.fenced, self.blocks = scan_fences(self.lines)
        self.refs = ref_headings(self.lines, self.fenced)
        self.tasks: list[Task] = [t for t in self._parse_tasks() if is_task(t.id, "owns" in t.fields)]
        self.by_id = {t.id: t for t in self.tasks}

    @classmethod
    def load(cls, path: str) -> "Plan":
        p = resolve_plan(path)  # stat I/O; a run folder gives its plan file
        try:
            raw = p.read_bytes()
            return cls(raw.decode("utf-8-sig"), p)
        except (OSError, UnicodeDecodeError) as exc:
            raise PlanError(f"plan not readable: {path} ({exc.__class__.__name__})") from exc

    def _parse_tasks(self) -> list[Task]:
        tasks: list[Task] = []
        cur: Task | None = None
        cur_field: str | None = None
        eg_parent: str | None = None  # the field an `e.g.` line sits in; None for one outside a field
        body: list[str] = []

        def close() -> None:
            if cur is not None:
                cur.text = "\n".join(body)  # over all calls

        for i, ln in enumerate(self.lines):
            if not self.fenced[i]:
                m = HEADING_RE.match(ln)
                if m:
                    close()
                    title = m.group(2).strip().lstrip("·").strip()
                    title = re.split(r"\s+·\s+|\s{2,}", title)[0].strip()
                    cur = Task(id=m.group(1), title=title, heading=ln, line=i)
                    tasks.append(cur)
                    cur_field, body = None, [ln]
                    continue
                if ANY_HEADING_RE.match(ln) and i not in self.refs:
                    close()
                    cur, cur_field, body = None, None, []
                    continue
            if cur is None:
                continue
            body.append(ln)
            if self.fenced[i]:
                continue
            em = EG_RE.match(ln)
            if em:  # an example line stays with its task and keeps its own field
                cur.fields.setdefault("e.g.", []).append(em.group(1).strip())
                if cur_field != "e.g.":
                    eg_parent, cur_field = cur_field, "e.g."  # the field the example sits in (#1183)
                continue
            fm = FIELD_RE.match(ln.strip())
            if fm:
                cur_field = fm.group(1).strip().lower()
                cur.fields.setdefault(cur_field, []).append(fm.group(2).strip())
            elif cur_field and re.match(r"^\s*[-*]\s+", ln):
                if cur_field == "e.g." and eg_parent:  # a bullet after an example is the next item of its field (#1183)
                    cur_field = eg_parent
                cur.fields[cur_field].append(ln.strip())
            elif not ln.strip():
                cur_field = None
            elif cur_field and ln.startswith((" ", "\t")):
                cur.fields[cur_field].append(ln.strip())
            else:
                cur_field = None
        close()
        return tasks

    def mermaid_blocks(self) -> list[FenceBlock]:
        return [b for b in self.blocks if b.info.lower().startswith("mermaid")]

    def header_target(self) -> float | None:
        m = re.search(r"^\*\*Target(?:[-\s]*(?:min|minutes|time))?:\*\*\s*~?\s*(\d+(?:\.\d+)?)", self.text, re.M)
        return float(m.group(1)) if m else None

    def header_wave0_off(self) -> bool:
        return bool(re.search(r"^\*\*Wave0:\*\*\s*none\b", re.split(r"^#{2,}\s", self.text, maxsplit=1, flags=re.M)[0], re.M | re.I))

    def header_edges_hard(self) -> bool:  # the header line `**Edges:** hard (<why>)` keeps every Consumes edge
        head = re.split(r"^#{2,}\s", self.text, maxsplit=1, flags=re.M)[0]
        return bool(re.search(r"^\*\*Edges:\*\*[ \t]*hard\b", head, re.M | re.I))

    def header_pin(self) -> list[str]:
        return pin_files(self.text)

    def header_max_chars(self) -> int | None:
        m = re.search(r"^\*\*Max chars:\*\*\s*([\d_,]+)", self.text, re.M)
        return int(re.sub(r"[_,]", "", m.group(1))) if m else None

    def to_text(self) -> str:
        return "\n".join(self.lines).replace("\n", self.eol) if self.eol != "\n" else "\n".join(self.lines)


# --------------------------------------------------------------------------
# Task graph
# --------------------------------------------------------------------------

def find_taskgraph_blocks(plan: Plan) -> list[tuple[FenceBlock, int]]:
    found = []
    for b in plan.mermaid_blocks():
        for j, ln in enumerate(b.content):
            if re.match(r"^\s*%%\s*taskgraph\b", ln):
                found.append((b, j))
                break
    return found


def _node_token(part: str) -> str:
    cleaned = re.sub(r'\[[^\]]*\]|\([^)]*\)|\{[^}]*\}|"[^"]*"', "", part).strip()
    m = re.match(r"[A-Za-z_][\w\-]*", cleaned)
    return m.group(0) if m else cleaned


def parse_taskgraph(plan: Plan) -> dict[str, list[str]]:
    blocks = find_taskgraph_blocks(plan)  # scan
    if not blocks:
        raise PlanError("no '%% taskgraph' block found in plan")
    deps: dict[str, set[str]] = {}
    mentioned: list[str] = []
    skip = ("flowchart", "graph", "subgraph", "end", "direction", "classdef", "style", "class", "click", "linkstyle")
    for block, j in blocks:
        for raw in block.content[j + 1:]:
            ln = raw.strip()
            if not ln or ln.startswith("%%"):
                continue
            if ln.split()[0].lower() in skip:
                continue
            parts = re.split(r"\s*-->\s*(?:\|[^|]*\|\s*)?", ln)
            groups: list[list[str]] = []
            for part in parts:
                ids = [_node_token(p) for p in part.split("&") if p.strip()]
                groups.append(ids)
            for ids in groups:
                for tid in ids:
                    if not TASK_ID_RE.match(tid):
                        raise PlanError(f"unknown task id {tid!r} in taskgraph")
                    deps.setdefault(tid, set())
                    if tid not in mentioned:  # x in list scan; hotspot
                        mentioned.append(tid)
            for left, right in zip(groups, groups[1:]):
                for b_ in right:
                    for a_ in left:
                        deps[b_].add(a_)
    known = set(plan.by_id)
    if known:
        for tid in mentioned:
            if tid not in known:
                raise PlanError(f"unknown task id {tid!r} in taskgraph (no such task in plan)")
    order = [t.id for t in plan.tasks] + [t for t in mentioned if t not in known]
    graph: dict[str, list[str]] = {}
    for tid in order:
        graph[tid] = sorted(deps.get(tid, set()), key=nkey)
    cycle = find_cycle(graph)
    if cycle:
        raise PlanError("cycle in taskgraph: " + " → ".join(cycle))
    return graph


HARD_LABEL = re.compile(r"^\|\s*hard\s*\|$", re.I)


def hard_edges(plan: Plan) -> set[tuple[str, str]]:
    """Edges prune must keep: `A -->|hard| B` in the taskgraph, or a `%% hard: A->B, C->D` line in it; with the header line
    `**Edges:** hard (<why>)` every edge of the taskgraph."""
    out: set[tuple[str, str]] = set()
    if plan.header_edges_hard():
        try:
            out.update((d, tid) for tid, ds in parse_taskgraph(plan).items() for d in ds)
        except PlanError:
            pass
    for block, j in find_taskgraph_blocks(plan):
        for raw in block.content[j + 1:]:
            ln = raw.strip()
            m = re.match(r"%%\s*hard\s*:\s*(.*)$", ln, re.I)
            if m:
                out.update(re.findall(r"([A-Za-z_][\w\-]*)\s*-+>\s*([A-Za-z_][\w\-]*)", m.group(1)))
                continue
            if "-->" not in ln or ln.startswith("%%"):
                continue
            tokens = re.split(r"\s*-->\s*(\|[^|]*\|)?\s*", ln)  # [part, label, part, label, ...]
            groups = [[_node_token(p) for p in part.split("&") if p.strip()] for part in tokens[::2]]
            for i, label in enumerate(tokens[1::2]):
                if label and HARD_LABEL.match(label):
                    out.update((a, b) for a in groups[i] for b in groups[i + 1])
    return out


def find_cycle(graph: dict[str, list[str]]) -> list[str] | None:
    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(n: str) -> list[str] | None:
        state[n] = 1
        stack.append(n)
        for d in graph.get(n, []):
            if state.get(d, 0) == 1:
                return stack[stack.index(d):] + [d]  # once, only on cycle found
            if state.get(d, 0) == 0:
                r = visit(d)
                if r:
                    return r
        stack.pop()
        state[n] = 2
        return None

    for n in graph:
        if state.get(n, 0) == 0:
            r = visit(n)
            if r:
                return list(reversed(r))
    return None


def ancestors(graph: dict[str, list[str]]) -> dict[str, set[str]]:
    memo: dict[str, set[str]] = {}

    def anc(n: str) -> set[str]:
        if n in memo:
            return memo[n]
        memo[n] = set()
        s: set[str] = set()
        for d in graph.get(n, []):
            s.add(d)
            s |= anc(d)  # set union
        memo[n] = s
        return s

    for n in graph:
        anc(n)
    return memo


def seams_of(graph: dict[str, list[str]], plan: Plan | None = None) -> list[str]:  # with a plan, an edge whose task owns no file is no seam (#594)
    def files(tid: str) -> bool:  # an id outside the plan keeps the edge
        t = plan.by_id.get(tid) if plan is not None else None
        return t is None or any(o.lower() != "none" for o in t.written_owns)

    out = []
    for t in graph:
        for d in graph[t]:
            if plan is None or (files(d) and files(t)):
                out.append(f"{d}↔{t}")
    return out


# --------------------------------------------------------------------------
# Predictor glue and scheduling
# --------------------------------------------------------------------------

def _predict() -> ModuleType:
    if str(SCRIPT_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPT_DIR))
    import predict  # noqa: WPS433 (lazy: predict imports this module) | import (cached after first)
    return predict


EXTRA_PARTS = (("slow_min", "slow tests"), ("suite", "existing tests"), ("review", "review rounds"))  # #1121: extra_min's parts, in NOTE order


def extra_parts(p: dict[str, Any]) -> list[str]:
    """The names of the parts of a prediction's extra_min that are present (slow tests, existing tests, review rounds)."""
    return [name for key, name in EXTRA_PARTS if p.get(key)]


def effective_times(plan: Plan, graph: dict[str, list[str]], args: argparse.Namespace, extra: dict[str, Any] | None = None, parts: dict[str, Any] | None = None) -> tuple[dict[str, float], dict[str, str]]:
    """Per-task minutes. Features present: the predictor's value wins. A stated `Est. time` is used only
    for a task with no features, or for every task with --stated. Given `extra`, it gets each predicted task's
    suite, review and slow-test minutes (the `extra_min` key, #787, #1121), which SIZE leaves out. Given `parts`,
    it gets each task's names of those parts present (extra_parts)."""
    predict = _predict()
    models = predict.load_models(getattr(args, "models", None))
    coef = predict.load_coef(getattr(args, "coef", None))
    force_stated = bool(getattr(args, "stated", False))
    times: dict[str, float] = {}
    source: dict[str, str] = {}
    for tid in graph:
        task = plan.by_id.get(tid) or Task(id=tid, synthetic=True)
        stated = task.stated_time if (force_stated or not task.has_features) else None
        if stated is not None:
            times[tid], source[tid] = float(stated), "stated"
        else:
            p = predict.predict_task(task, models, coef, plan=plan)
            times[tid], source[tid] = p["est_time_min"], p["source"]
            if extra is not None:
                extra[tid] = p.get("extra_min", 0.0)
            if parts is not None:
                parts[tid] = extra_parts(p)
    return times, source


def effective_context(task: Task, models: dict[str, Any], coef: dict[str, Any], force_stated: bool = False) -> tuple[int | None, str]:
    """Per-task context tokens. Features present: the predictor's value wins, as for Est. time. A stated
    `Est. context` is used only for a task with no features, or with --stated. (None, "none") if neither."""
    predict = _predict()
    stated = task.stated_context
    if stated is not None and (force_stated or not task.has_features):
        return stated, "stated"
    if task.has_features:
        est: int | None = predict.predict_task(task, models, coef)["est_context"]
        return est, "predicted"
    return None, "none"


def simulate(times: dict[str, float], graph: dict[str, list[str]], cap: int) -> dict[str, Any]:
    order = {t: i for i, t in enumerate(sorted(graph, key=nkey))}
    done: dict[str, float] = {}
    start: dict[str, float] = {}
    lane: dict[str, int] = {}
    running: list[tuple[float, int, str, int]] = []
    free = list(range(1, max(1, cap) + 1))
    remaining = set(graph)
    now = 0.0
    while remaining or running:
        ready = [t for t in remaining if all(d in done for d in graph[t])]
        ready.sort(key=lambda t: (-times[t], order[t]))
        while ready and free:
            t = ready.pop(0)  # list.pop(0)
            ln = min(free)  # min
            free.remove(ln)  # list.remove
            start[t], lane[t] = now, ln
            running.append((now + times[t], order[t], t, ln))
            remaining.discard(t)
        if not running:
            break
        running.sort()
        now = running[0][0]
        while running and running[0][0] <= now + 1e-12:
            end, _, t, ln = running.pop(0)  # list.pop(0)
            done[t] = end
            free.append(ln)
    events = []
    for t in start:
        if times[t] > 0:
            events.append((start[t], 1))
            events.append((done[t], -1))
    events.sort(key=lambda e: (e[0], e[1]))
    width = peak = 0
    for _, d in events:
        width += d
        peak = max(peak, width)
    # critical path on the dependency graph (unlimited lanes)
    ef: dict[str, float] = {}
    pred: dict[str, str | None] = {}
    anc_all = ancestors(graph)  # ancestors only to order by depth
    for t in sorted(graph, key=lambda x: (len(anc_all[x]), nkey(x))):
        best, bp = 0.0, None
        for d in sorted(graph[t], key=nkey):
            if ef[d] > best + 1e-12:
                best, bp = ef[d], d
        ef[t] = best + times[t]
        pred[t] = bp
    if ef:
        endt = max(sorted(ef, key=nkey), key=lambda x: ef[x])
        path = [endt]
        up = pred[endt]
        while up:
            path.append(up)
            up = pred[up]
        path.reverse()
        cp_len = ef[endt]
    else:
        path, cp_len = [], 0.0
    return {
        "start": start, "end": done, "lane": lane,
        "build_min": max(done.values()) if done else 0.0,
        "peak_width": peak,
        "critical_path": path,
        "critical_path_min": cp_len,
    }


def schedule_report(plan: Plan, args: argparse.Namespace) -> dict[str, Any]:
    graph = parse_taskgraph(plan)
    drafts = draft_ids(plan)  # draft tasks are not scheduled
    graph = {t: [d for d in deps if d not in drafts] for t, deps in graph.items() if t not in drafts}
    times, source = effective_times(plan, graph, args)
    cap = args.cap
    sim = simulate(times, graph, cap)
    predict = _predict()
    coef = predict.load_coef(getattr(args, "coef", None))
    tail = args.tail_min if getattr(args, "tail_min", None) is not None else float(coef.get("schedule", {}).get("tail_min", 3.5))
    target = args.target_min if getattr(args, "target_min", None) is not None else plan.header_target()
    fr = predict.final_review(coef)
    total = sim["build_min"] + tail + fr["min"]
    sim.update({  # dict update
        "graph": graph, "times": times, "source": source, "tail_min": tail,
        "final_review_min": fr["min"],
        "total_min": total, "target_min": target,
        "target_met": None if target is None else total <= target + 1e-9,
        "cap": cap,
    })
    return sim


def summary_line(rep: dict[str, Any]) -> str:
    path = " → ".join(rep["critical_path"]) or "-"
    line = (f"critical path: {path} ({rep['critical_path_min']:.1f} min) · peak width {rep['peak_width']} · "
            f"predicted build {rep['build_min']:.1f} min · predicted total ≈ {rep['total_min']:.1f} min")
    if rep["target_min"] is not None:
        line += " (target ✓)" if rep["target_met"] else f" (target ✗ {rep['target_min']:.1f})"
    return line


def gantt_block(plan: Plan, rep: dict[str, Any]) -> list[str]:
    lines = ["```mermaid", "%% schedule", "gantt", "  title Predicted schedule (mm:ss)",
             "  dateFormat X", "  axisFormat %M:%S"]
    by_lane: dict[int, list[str]] = {}
    for t in sorted(rep["start"], key=lambda x: (rep["lane"][x], rep["start"][x], nkey(x))):
        by_lane.setdefault(rep["lane"][t], []).append(t)
    for ln in sorted(by_lane):
        lines.append(f"  section lane {ln}")
        for t in by_lane[ln]:
            task = plan.by_id.get(t)
            title = re.sub(r"[:;#,\[\]{}]", " ", task.title if task else "")
            label = re.sub(r"\s+", " ", f"{t} {title}").strip()[:40].rstrip()
            s = int(round(rep["start"][t] * 60))
            d = max(1, int(round(rep["times"][t] * 60)))
            lines.append(f"  {label} :{t.lower()}, {s}, {d}s")
    lines.append("```")
    return lines


def insert_schedule(plan: Plan, rep: dict[str, Any]) -> None:
    new = gantt_block(plan, rep) + ["", summary_line(rep)]
    old = None
    for b in plan.mermaid_blocks():
        if any(re.match(r"^\s*%%\s*schedule\b", ln) for ln in b.content):
            old = b
            break
    if old is not None:
        s, e = old.start, old.end + 1
        k = e
        while k < len(plan.lines) and not plan.lines[k].strip():
            k += 1
        if k < len(plan.lines) and plan.lines[k].startswith("critical path:"):
            e = k + 1
        plan.lines[s:e] = new  # slice assign
    else:
        blocks = find_taskgraph_blocks(plan)
        if not blocks:
            raise PlanError("no '%% taskgraph' block found in plan")
        at = blocks[-1][0].end + 1
        plan.lines[at:at] = [""] + new  # list insert
    if plan.path is None:
        return
    plan.path.write_bytes(plan.to_text().encode("utf-8"))  # encode + file write I/O


# --------------------------------------------------------------------------
# Signatures and stubs
# --------------------------------------------------------------------------

# A trailing "(T4)" / "(T4, T5)" / "(T14, names only)" names the producer; the note after the ids is ignored.
REF_TAIL = rf"\s+\(({TASK_ID}(?:\s*[,/]\s*{TASK_ID})*)(?:\s*[,;:]\s*[^()]*)?\)\s*$"


NOTE_PREV_END = ("->", "=>", ",", "|", "&", ":", "=", "(", "[", "{", "<")  # a return type continues after these


def paren_ends_body(t: str, i: int) -> bool:  # does the "(" at t[i] close with the last non-space character of t?
    depth, quote, esc = 0, "", False
    for j in range(i, len(t)):
        if quote:  # inside "..." or '...'
            if esc:
                esc = False
            elif t[j] == "\\":
                esc = True
            elif t[j] == quote:
                quote = ""
        elif t[j] in "\"'":
            quote = t[j]
        elif t[j] in "([{":
            depth += 1
        elif t[j] in ")]}":
            depth -= 1
            if depth == 0:
                return t[j] == ")" and not t[j + 1:].strip()
    return False


def return_note_start(t: str) -> int:  # index of the first top-level note start in a return type, else len(t)
    depth, cond, quote, esc = 0, 0, "", False  # cond counts the open `?` of conditional types
    for i, ch in enumerate(t):
        if quote:  # inside "..." or '...'
            if esc:  # the character after a backslash never closes the quote
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == quote:
                quote = ""
            continue
        if ch in "\"'":
            quote = ch
        elif ch in "([{":
            if ch == "(" and depth == 0 and i > 0 and t[i - 1].isspace():
                before = t[:i].rstrip()
                if before and not before.endswith(NOTE_PREV_END) and paren_ends_body(t, i):
                    return i
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "?" and depth == 0 and 0 < i < len(t) - 1 and t[i - 1].isspace() and t[i + 1].isspace():  # a conditional type `A extends B ? C : D`
            cond += 1
        elif ch == ":" and depth == 0 and (i + 1 == len(t) or t[i + 1].isspace()):
            if cond:
                cond -= 1
            else:
                return i
    return len(t)


def parse_signature(item: str) -> dict[str, Any] | None:
    s = item.strip()
    tick = s.find("`", 1) if s.startswith("`") else -1
    if tick > 0 and not s[tick + 1:].lstrip().startswith("->"):  # a backticked signature: the rest is a note
        s = s[1:tick].strip()
    elif tick > 0:  # `name(args)` -> `Ret`
        s = s.replace("`", "").strip()
    else:
        s = strip_ticks(s)
    s = re.sub(REF_TAIL, "", s)
    m = re.match(r"^([A-Za-z_][\w.]*)\s*\(", s)
    if not m:
        return None
    depth, close = 0, None
    for i in range(m.end() - 1, len(s)):
        if s[i] in "([{":
            depth += 1
        elif s[i] in ")]}":
            depth -= 1
            if depth == 0:
                close = i
                break
    if close is None:
        return None
    args = s[m.end():close].strip()
    tail = s[close + 1:]
    if tail.lstrip().startswith("`"):  # the closing backtick of a span whose opening one was stripped
        tail = tail.lstrip()[1:]
    rest = tail.strip()
    ret = None
    kept = s[:close + 1]  # the signature text, without a note
    if rest.startswith("->"):
        off = len(tail) - len(tail.lstrip()) + 2
        body = tail[off:]
        skip = len(body) - len(body.lstrip()) + 1 if body.lstrip().startswith("`") else 0  # a backtick opening the return type
        inner = body[skip:]
        cut = min(return_note_start(inner), inner.find("`") if "`" in inner else len(inner))  # the next backtick or the note, whichever is first
        ret = strip_ticks(inner[:cut]).rstrip(".;,").strip() or None
        kept = (kept + tail[:off + skip + cut]).replace("`", "")
    segs = m.group(1).split(".")
    member = segs[-1]
    cls, mod = None, segs[:-1]
    if len(segs) >= 2 and segs[-2][:1].isupper():
        cls, mod = segs[-2], segs[:-2]
    elif member[:1].isupper():
        cls, member, mod = member, "__init__", segs[:-1]
    return {"name": m.group(1), "args": args, "ret": ret, "module": mod, "cls": cls, "member": member, "item": kept.rstrip()}


def param_names(args: str) -> list[str]:
    names: list[str] = []
    for p in split_top_level(args):
        p = p.strip()
        if p in ("/", "*"):
            continue
        p = p.lstrip("*")
        names.append(re.split(r"[:=\s]", p, maxsplit=1)[0])
    return names


def resolve_module(prefix: list[str], owned: list[str]) -> tuple[str | None, str | None]:
    """Return (relative path, warning)."""
    if not prefix:
        if len(owned) == 1:
            return owned[0], None
        non_init = [o for o in owned if not o.endswith("__init__.py")]
        if len(non_init) == 1:
            return non_init[0], None
        return None, "cannot tell which owned file holds it (name a module in the Produces line)"
    p = "/".join(prefix)
    cands = [o for o in owned if o[:-3] == p or o[:-3].endswith("/" + p)]
    if len(cands) == 1:
        return cands[0], None
    stem = prefix[-1]
    cands = [o for o in owned if o.rsplit("/", 1)[-1][:-3] == stem]
    if len(cands) == 1:
        return cands[0], None
    return p + ".py", f"module {'.'.join(prefix)!r} is not in the task's Owns; using {p}.py"


def _doc(text: str, indent: str) -> str:
    text = text.replace("\\", "\\\\").replace('"""', "'''")
    return f'{indent}"""{text}"""'


def _def_source(sig: dict[str, Any], indent: str, tid: str, contract: str, is_method: bool) -> str:
    args = sig["args"]
    if is_method:
        first = param_names(args)[:1]
        if not first or first[0] not in ("self", "cls"):
            args = "self" + (", " + args if args else "")
    ret = f" -> {sig['ret']}" if sig["ret"] else ""
    doc = f"Contract: {contract}" if contract else f"Contract: see plan task {tid}."
    body = f'{indent}def {sig["member"]}({args}){ret}:\n{_doc(doc, indent + "    ")}\n{indent}    raise NotImplementedError("{tid}")\n'
    return body


def build_stub_defs(task: Task, warnings: list[str]) -> list[tuple[str, dict[str, Any]]]:
    """Yield (relative path, sig, source-for-def, contract) for each Produces signature."""
    out = []
    for item in task.produces:
        sig = parse_signature(item)
        if sig is None:
            continue
        path, warn = resolve_module(sig["module"], task.owned_sources)  # owned_sources recomputed per item
        if warn:
            warnings.append(f"{task.id}: {sig['name']}: {warn}")
        if path is None:
            continue
        for attempt in (sig, dict(sig, ret=None)):
            try:
                compile("from __future__ import annotations\n" + _def_source(attempt, "", task.id, "", False), "<stub>", "exec")
                sig = attempt
                break
            except SyntaxError:
                sig = None
        if sig is None:
            warnings.append(f"{task.id}: cannot parse signature {item!r}; skipped")
            continue
        out.append((path, sig))
    return out


def render_module(path: str, entries: list[tuple[Task, dict[str, Any]]], warnings: list[str]) -> str:
    funcs: list[tuple[Task, dict[str, Any]]] = []
    classes: dict[str, list[tuple[Task, dict[str, Any]]]] = {}
    seen = set()
    for task, sig in entries:
        key = (sig["cls"], sig["member"])
        if key in seen:
            warnings.append(f"{path}: duplicate Produces for {sig['name']} ({task.id}); kept the first")
            continue
        seen.add(key)
        if sig["cls"]:
            classes.setdefault(sig["cls"], []).append((task, sig))
        else:
            funcs.append((task, sig))
    names = [s["member"] for _, s in funcs] + list(classes)
    out = ['"""Generated interface stubs (plan_tools.py stubs). The stub is the contract:',
           'do not change a signature without a coordinator ruling."""',
           "from __future__ import annotations", "",
           "__all__ = [" + ", ".join(json.dumps(n) for n in names) + "]", ""]  # json.dumps per name
    for task, sig in funcs:
        out.append("")
        out.append(_def_source(sig, "", task.id, task.contract_text, False).rstrip("\n"))
        out.append("")
    for cname, items in classes.items():
        first = items[0][0]
        doc = f"Contract: {first.contract_text}" if first.contract_text else f"Contract: see plan task {first.id}."
        out.append("")
        out.append(f"class {cname}:")
        out.append(_doc(doc, "    "))
        for task, sig in items:
            out.append("")
            out.append(_def_source(sig, "    ", task.id, task.contract_text, True).rstrip("\n"))
        out.append("")
    return "\n".join(out).rstrip("\n") + "\n"


def import_check(path: Path) -> str | None:
    name = f"_stubcheck_{abs(hash(str(path)))}"
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None and spec.loader is not None  # a .py path always has a loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    except Exception as exc:  # noqa: BLE001
        return f"{type(exc).__name__}: {exc}"
    finally:
        sys.modules.pop(name, None)
    return None


def draft_ids(plan: Plan) -> set[str]:
    return {t.id for t in plan.tasks if t.status == "draft"}


def cmd_stubs(args: argparse.Namespace) -> int:
    plan = Plan.load(args.plan)
    root = Path(args.root)
    warnings: list[str] = []
    per_file: dict[str, list[tuple[Task, dict[str, Any]]]] = {}
    drafts = draft_ids(plan)
    for task in plan.tasks:
        if task.id in drafts:  # draft tasks get no stubs
            continue
        for path, sig in build_stub_defs(task, warnings):
            per_file.setdefault(path, []).append((task, sig))
    rc = 0
    for rel in sorted(per_file):
        target = root / rel
        if target.exists():
            print(f"skipped {rel} (exists)")
            continue
        src = render_module(rel, per_file[rel], warnings)
        if args.dry_run:
            print(f"would write {rel}")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)  # mkdir I/O
        target.write_text(src, encoding="utf-8", newline="\n")
        print(f"wrote {rel}")
        err = import_check(target)
        if err:
            print(f"import check failed for {rel}: {err}", file=sys.stderr)
            rc = 1
    for w in warnings:
        print(f"warning: {w}", file=sys.stderr)
    if not per_file:
        print("no stubbable Produces lines found")
    return rc


# --------------------------------------------------------------------------
# taskgraph
# --------------------------------------------------------------------------

def mergeable_tasks(plan: Plan, graph: dict[str, list[str]], times: dict[str, float], args: argparse.Namespace) -> list[dict[str, Any]]:
    predict = _predict()
    models = predict.load_models(getattr(args, "models", None))
    coef = predict.load_coef(getattr(args, "coef", None))
    ctx: dict[str, int | None] = {}
    known_time: dict[str, float | None] = {}
    for tid in graph:
        task = plan.by_id.get(tid)
        if task is None:
            ctx[tid], known_time[tid] = None, None
            continue
        ctx[tid], _ = effective_context(task, models, coef, bool(getattr(args, "stated", False)))
        known_time[tid] = times.get(tid)
    anc = ancestors(graph)
    cp = set(simulate(times, graph, 1000)["critical_path"])  # full simulation just for critical path
    res = []
    for tid in graph:
        reasons = []
        c, tm = ctx[tid], known_time[tid]
        if c is not None and c - IMPLEMENTER_PREFIX < MERGE_MIN_VARIABLE:
            reasons.append(f"variable context {(c - IMPLEMENTER_PREFIX) / 1000:.0f}k < {MERGE_MIN_VARIABLE // 1000}k")
        if tm is not None and tm < MERGE_MIN_MINUTES:
            reasons.append(f"predicted {tm:.1f} min < {MERGE_MIN_MINUTES:.0f} min")
        if not reasons:
            continue
        task = plan.by_id[tid]
        my_dirs = {o.rsplit("/", 1)[0] for o in task.owns if "/" in o}
        cands = []
        for other in graph:  # iterations; n^2 pairs total
            if other == tid:
                continue
            adjacent = other in graph[tid] or tid in graph[other]  # two list scans
            ot = plan.by_id.get(other)
            same_pkg = bool(ot and my_dirs & {o.rsplit("/", 1)[0] for o in ot.owns if "/" in o})  # re-parses other.owns per pair; hotspot
            if not (adjacent or same_pkg):
                continue
            independent = other not in anc[tid] and tid not in anc[other]
            if independent and tid in cp and other in cp:
                continue
            merged = (c or IMPLEMENTER_PREFIX) + max(0, (ctx[other] or IMPLEMENTER_PREFIX) - IMPLEMENTER_PREFIX)
            if merged > CTX_CEILING:
                continue
            cands.append((0 if adjacent else 1, merged, nkey(other), other))
        cands.sort()
        res.append({"task": tid, "reasons": reasons, "merge_with": cands[0][3] if cands else None})
    return res


def cmd_taskgraph(args: argparse.Namespace) -> int:
    plan = Plan.load(args.plan)
    graph = parse_taskgraph(plan)
    seams = seams_of(graph, plan)
    times, _ = effective_times(plan, graph, args)
    merges = mergeable_tasks(plan, graph, times, args)
    status = {tid: (plan.by_id[tid].status if tid in plan.by_id else "approved") for tid in graph}
    kinds = {tid: (plan.by_id[tid].explicit_features.get("kind", "design") if tid in plan.by_id else "design")
             for tid in graph}
    if args.format == "full":
        print(json.dumps({"graph": graph, "seams": seams, "mergeable": merges, "status": status, "kind": kinds},
                         ensure_ascii=False, indent=2))
    else:
        print(json.dumps(graph, ensure_ascii=False, indent=2))
        for s in seams:
            print(f"seam {s}", file=sys.stderr)
        for tid, st in status.items():
            if st == "draft":
                print(f"status {tid} draft", file=sys.stderr)
        for m in merges:
            to = f"merge with {m['merge_with']}" if m["merge_with"] else "no safe merge partner"
            print(f"warning: mergeable {m['task']} ({'; '.join(m['reasons'])}); {to}", file=sys.stderr)
    return 0


# --------------------------------------------------------------------------
# schedule
# --------------------------------------------------------------------------

def cmd_schedule(args: argparse.Namespace) -> int:
    plan = Plan.load(args.plan)
    rep = schedule_report(plan, args)
    if args.insert:
        insert_schedule(plan, rep)
    if args.json:
        out = {k: rep[k] for k in ("critical_path", "critical_path_min", "peak_width", "build_min", "tail_min",
                                   "final_review_min", "total_min", "target_min", "target_met", "cap")}
        out["tasks"] = {t: {"min": round(rep["times"][t], 3), "start": round(rep["start"][t], 3),
                            "end": round(rep["end"][t], 3), "lane": rep["lane"][t], "source": rep["source"][t]}
                        for t in rep["times"]}
        import shape
        out["shape"] = shape.shape_line(plan, rep["graph"], rep)
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print(summary_line(rep))
        try:  # advisory: chain length, width, removable edges, build with and without them
            import shape
            print(shape.shape_line(plan, rep["graph"], rep))
        except Exception:  # noqa: BLE001
            pass
        for t in sorted(rep["start"], key=lambda x: (rep["start"][x], nkey(x))):
            print(f"  {t}: lane {rep['lane'][t]}, {rep['start'][t]:.1f} to {rep['end'][t]:.1f} min ({rep['source'][t]})")
        if args.insert:
            print(f"inserted schedule into {args.plan}")
    return 0


# --------------------------------------------------------------------------
# lint
# --------------------------------------------------------------------------

PLACEHOLDERS = [
    (r"(?-i:\bTBD\b)", "TBD"),  # whole uppercase word only
    (r"(?-i:\bTODO\b)", "TODO"),  # whole uppercase word only
    (r"handle edge cases", "'handle edge cases'"),
    (r"add (?:appropriate )?error handling", "'add error handling'"),
    (r"similar to task\s+\w+", "'similar to Task N'"),
    (r"tests? for the above", "'tests for the above'"),
    (r"\bfill in later\b|\bto be decided\b", "deferred detail"),
]
DIAGRAM_TYPES = ("flowchart", "graph", "sequencediagram", "statediagram", "statediagram-v2", "gantt", "classdiagram",
                 "erdiagram", "journey", "pie", "mindmap", "timeline", "gitgraph", "quadrantchart", "requirementdiagram")
SPEC_SKIP = {"overview", "introduction", "background", "goals", "non-goals", "glossary", "contents",
             "table of contents", "references", "open questions", "appendix", "summary", "status",
             "intent", "decisions", "validation", "out of scope", "out-of-scope", "acceptance", "open", "coverage"}  # sections no task builds (also as a prefix)


def check_diagram(block: FenceBlock) -> str | None:
    lines = [ln for ln in block.content if ln.strip() and not ln.strip().startswith("%%")]
    if not lines:
        return "empty mermaid block"
    first = lines[0].strip().split()[0].lower()
    if first not in DIAGRAM_TYPES:
        return f"unknown diagram type {lines[0].strip().split()[0]!r}"
    if first in ("flowchart", "graph"):
        subs = sum(1 for ln in lines if ln.strip().lower().startswith("subgraph"))
        ends = sum(1 for ln in lines if ln.strip().lower() == "end")
        if subs != ends:
            return "unbalanced subgraph/end"
    body = "\n".join(lines)
    body = re.sub(r'"[^"\n]*"', "", body)
    body = re.sub(r"<[^>\n]*>", "", body)
    for o, c in (("[", "]"), ("{", "}")):
        if body.count(o) != body.count(c):
            return f"unbalanced {o}{c}"
    if first in ("flowchart", "graph") and body.count("(") != body.count(")"):
        return "unbalanced ()"
    return None


def sig_key(sig: dict[str, Any]) -> str:
    return f"{sig['cls']}.{sig['member']}" if sig["cls"] else str(sig["member"])


def review_focus_cases(plan: Plan) -> dict[str, set[str]]:
    """{package: {cases}} from the plan's Review Focus section lines `- <package>: deep, numeric, ...`."""
    out: dict[str, set[str]] = {}
    inside = False
    for i, ln in enumerate(plan.lines):
        if plan.fenced[i]:
            continue
        if re.match(r"^#{1,6}\s", ln):
            inside = "review focus" in ln.lower()
            continue
        m = re.match(r"^\s*[-*]\s+`?([\w./-]+?)`?\s*:\s*(.+)$", ln) if inside else None
        if m:
            out.setdefault(m.group(1).lower(), set()).update(re.findall(r"[a-z]+", m.group(2).lower()))
    return out


def testcmd_doc_ext() -> tuple[str, ...]:  # testcmd imported lazily, as tests_issues does
    if str(SCRIPT_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPT_DIR))
    import testcmd  # lazy
    return tuple(testcmd.DOC_EXT)


def testcmd_task_command(tests_field: str) -> str | None:
    if str(SCRIPT_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPT_DIR))
    import testcmd  # lazy
    return testcmd.task_command(tests_field)


def not_mechanical_reasons(task: Task, focus: dict[str, set[str]]) -> list[str]:
    feats = task.explicit_features
    why: list[str] = []
    if feats.get("loc", 0) > 150:
        why.append(f"LOC owned {feats['loc']} > 150")
    if feats.get("components", 0) > 2:
        why.append(f"Components {feats['components']} > 2")
    if feats.get("tests") == "slow":
        why.append("Tests: slow")
    parts = {seg.lower() for o in task.owns for seg in re.split(r"[/.]", o)}
    hard = sorted({c for pkg, cases in focus.items() if pkg in parts for c in cases}
                  & {"deep", "numeric", "state", "protocol"})
    if hard:
        why.append(f"Review Focus has {', '.join(hard)}")
    txt = task.text
    named = (re.search(r"\btest_\w+", txt)
             and re.search(r"==|\bassert\b|\bexpect|->|\breturns?\b", txt, re.I))
    docs_cmd = False
    if task.owns and all(o.lower().endswith(testcmd_doc_ext()) for o in task.owns):
        docs_cmd = bool(testcmd_task_command(task.field_text("tests")))
    if not (re.search(r"test code", txt, re.I) or named or docs_cmd):
        why.append("no test code or contract with exact inputs and outputs")
    return why


class Issue(str):  # a lint message that also records which tasks it is about
    """A str, so callers and tests that print or match messages are unaffected. `tasks` names the
    subject tasks structurally; `scope` is "task" (blocks those tasks) or "plan" (never blocks a
    stable task by itself); `chain` marks a flagged CHAIN, whose member tasks are unstable."""
    tasks: tuple[str, ...]
    scope: str
    chain: bool

    def __new__(cls, msg: str, tasks: Iterable[str] = (), scope: str = "task", chain: bool = False) -> Self:
        o = super().__new__(cls, msg)
        o.tasks, o.scope, o.chain = tuple(tasks), scope, chain
        return o


def pin_owners(plan: Plan, pins: list[str]) -> dict[str, list[str]]:  # pin path -> non-draft tasks whose Owns covers it, as dispatch matches
    if str(SCRIPT_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPT_DIR))
    import next_tasks  # lazy
    tasks = [t for t in plan.tasks if t.status != "draft"]
    return {f: [t.id for t in tasks if next_tasks.owns_match(f, t.owns)] for f in pins}


def wait_ancestors(plan: Plan, graph: dict[str, list[str]]) -> dict[str, set[str]]:  # ancestors over the edges dispatch waits for
    hard = hard_edges(plan)
    w0_off = plan.header_wave0_off()  # no Wave 0 skeleton stubs the interface, so the consumer waits

    def waits(d: str, tid: str) -> bool:  # dispatch may start tid beside d when d only hands it an interface
        if (d, tid) in hard or d not in plan.by_id or tid not in plan.by_id or w0_off or plan.by_id[d].repo:
            return True
        return not {sig_text(i) for i in plan.by_id[tid].consumes} & {sig_text(i) for i in plan.by_id[d].produces}

    return ancestors({tid: [d for d in deps if waits(d, tid)] for tid, deps in graph.items()})


LOCK_MANIFESTS = ("package.json", "pyproject.toml", "Cargo.toml", "Package.swift", "go.mod", "Gemfile")


def lockfile_warnings(plan: Plan, graph: dict[str, list[str]]) -> list[str]:  # #1619: a lockfile task that can run beside another task
    import wave0  # lazy (wave0 imports this module)
    locks = {name for name, _ in wave0.LOCKFILES} | {"Cargo.lock", "Package.resolved", "go.sum", "poetry.lock", "Gemfile.lock"}
    live = [t for t in plan.tasks if t.status != "draft" and t.id in graph]
    if len(live) < 2:
        return []
    sure = wait_ancestors(plan, graph)
    out: list[str] = []
    for t in live:
        held = [o for o in t.owns if o.rsplit("/", 1)[-1] in locks]
        if not held:
            continue
        folders = {o.rpartition("/")[0] for o in held}
        files = [o for o in t.owns if o in held or (o.rsplit("/", 1)[-1] in LOCK_MANIFESTS and o.rpartition("/")[0] in folders)]
        beside = [u.id for u in live if u.id != t.id and t.id not in sure.get(u.id, set()) and u.id not in sure.get(t.id, set())]
        if beside:
            out.append(f"WARNING: LOCKFILE: {t.id} owns {', '.join(files)} and can run in parallel with {', '.join(beside)}; "
                       "a frozen-lockfile install in a parallel task fails while the manifest and the lockfile disagree: "
                       f"order {t.id} before or after every other task with taskgraph edges, and change the manifest and the lockfile in one step")
    return out


def pin_lint(plan: Plan, root: Path | None) -> list[Issue]:  # #1514: source changes wait for the task that writes the pin
    pins = plan.header_pin()
    if not pins:
        return []
    owned = pin_owners(plan, pins)
    import next_tasks  # pin_owners put SCRIPT_DIR on the path
    import testcmd  # lazy

    def is_pin(entry: str) -> bool:  # either way: the entry lies under a pin, or holds one
        return next_tasks.owns_match(entry, pins) or any(next_tasks.owns_match(f, [entry]) for f in pins)

    sources: dict[str, str] = {}  # task id -> the first source path in its Owns
    for t in plan.tasks:
        if t.status != "draft":
            src = next((o for o in t.owns if not is_pin(o) and not testcmd.is_test_path(o)), None)
            if src:
                sources[t.id] = src
    out = [Issue(f"PIN: {f} is a pin file but no task owns it and it does not exist", sources, "task" if sources else "plan")
           for f, ids in owned.items() if not ids and root is not None and not (root / f).exists()]
    owners = list(dict.fromkeys(i for ids in owned.values() for i in ids))
    if len(owners) > 1:
        out.append(Issue(f"PIN: pin files are owned by {', '.join(owners)}; one pin task owns them all", owners))
    if len(owners) != 1:
        return out
    pin = owners[0]
    if pin in sources:
        out.append(Issue(f"PIN: {pin} is the pin task but also changes {sources[pin]}; move that change into a task that depends on {pin}", [pin]))
    try:
        graph = parse_taskgraph(plan)
    except PlanError:  # lint_plan reports the taskgraph itself
        return out
    reach = ancestors(graph)
    sure = wait_ancestors(plan, graph)
    for tid in sources:
        if tid == pin or pin in sure.get(tid, set()):
            continue
        why = (f"reaches the pin task {pin} only through edges dispatch may skip" if pin in reach.get(tid, set())
               else f"changes {sources[tid]} but does not depend on the pin task {pin}")
        out.append(Issue(f"PIN: {tid} {why}; add {pin} --> {tid} to the taskgraph", [tid]))
    return out


class PinReport(NamedTuple):  # the review packet's Pin section (#1514)
    lines: list[str]  # the section, heading first, a blank line last; [] without a `**Pin:**` line
    open: int  # pin files changed after the pin, missing, without a pin point, or a failed check
    ruled: int  # pin files with an open status cleared by a `Ruling: pin <file> - <why>` line
    files: int = 0  # pin files the plan names


PIN_HEAD = "## 0d. Pin (tests that hold the behaviour; a pin file changed after the pin without a ruling is a finding)"
PIN_COMMIT_RE = re.compile(r"^\s*(?:[-*+]\s*)?commit\s+(\S+)\s+([0-9a-f]{7,40})\b", re.M)  # ledger `- commit Tn <sha>`
PIN_START_RE = re.compile(r"^\s*(?:[-*+]\s*)?start\s+([0-9a-f]{7,40})\b", re.M)  # ledger `- start <sha>`
PIN_RULING_RE = re.compile(r"Ruling:\s*pin\s+`?([^\s`]+)`?\s+-\s+(.+?)\s*$", re.M)  # `Ruling: pin <file> - <why>`


class PinCheckError(Exception):  # a git call the pin check needs failed
    pass


def _pin_git(root: Path, *args: str) -> bytes:  # 1 git spawn; stdout, or PinCheckError
    try:
        r = subprocess.run(["git", *args], cwd=root, capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PinCheckError(f"git {args[0]}: {exc.__class__.__name__}") from exc
    if r.returncode != 0:
        err = r.stderr.decode("utf-8", "replace").strip().splitlines()
        raise PinCheckError(f"git {' '.join(args[:3])} exited {r.returncode}{': ' + err[-1] if err else ''}")
    return r.stdout


def _pin_blob(root: Path, sha: str, rel: str) -> bytes | None:  # 2 git spawns; the file at sha, None when absent there
    if not _pin_git(root, "ls-tree", sha, "--", rel).strip():
        return None
    return _pin_git(root, "show", f"{sha}:{rel}")


def _pin_counts(old: bytes, new: bytes) -> tuple[int, int]:
    a = old.decode("utf-8", "replace").splitlines(keepends=True)
    b = new.decode("utf-8", "replace").splitlines(keepends=True)
    ops = difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
    diff = [op for op in ops if op[0] != "equal"]
    return sum(j2 - j1 for _, _, _, j1, j2 in diff), sum(i2 - i1 for _, i1, i2, _, _ in diff)


def _pin_status(root: Path, rel: str, sha: str, task: bool, pins: list[str], rulings: dict[str, str]) -> tuple[str, int, int]:
    import next_tasks  # pin_owners put SCRIPT_DIR on the path
    import testcmd  # lazy
    path = root / rel
    if not path.is_file():
        return "missing", 1, 0
    note = ""
    blob = _pin_blob(root, sha, rel)
    if blob is None and task:
        return f"no pin point (not in {sha[:10]})", 1, 0
    if blob is None:  # a new pin file: pinned at the first commit after the point that adds it
        added = _pin_git(root, "log", "--reverse", "--diff-filter=A", "--format=%H", f"{sha}..HEAD", "--", rel).decode().split()
        if not added:
            return "no pin point (not committed)", 1, 0
        names = _pin_git(root, "diff", "--name-only", sha, added[0]).decode("utf-8", "replace").splitlines()
        if any(n and not testcmd.is_test_path(n) and not next_tasks.owns_match(n, pins) for n in names):
            return f"no pin point (source changed with or before the pin in {added[0][:10]})", 1, 0
        blob = _pin_blob(root, added[0], rel) or b""
        note = f" (pinned at {added[0][:10]}, the commit that added it)"
    disk = path.read_bytes()  # content, never the index: a shadow checkpoint leaves the file untracked
    if disk == blob:
        return "unchanged" + note, 0, 0
    if rel in rulings:
        return f"changed, ruled: {rulings[rel]}", 0, 1
    add, rem = _pin_counts(blob, disk)
    return f"changed after the pin (+{add} -{rem})" + note, 1, 0


def _pin_none(pins: list[str], why: str, rulings: dict[str, str]) -> PinReport:
    lines = [f"- {f}: no pin point ({why})" + (f", ruled: {rulings[f]}" if f in rulings else "") for f in pins]
    return PinReport([PIN_HEAD, "Pin point: none", *lines, ""], sum(f not in rulings for f in pins), sum(f in rulings for f in pins), len(pins))


def pin_section(plan_path: Path, root: Path, base: str | None, ledger: Path) -> PinReport:
    try:
        text = Path(plan_path).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):  # pt_review read it already; no plan text, no pin list
        return PinReport([], 0, 0)
    pins = pin_files(text)
    if not pins:
        return PinReport([], 0, 0)
    root = Path(root)
    try:
        led = ledger.read_text(encoding="utf-8", errors="replace") if ledger.is_file() else ""
        rulings: dict[str, str] = {}
        for m in PIN_RULING_RE.finditer(text + "\n" + led):
            rulings.setdefault(m.group(1), m.group(2))
        owned = pin_owners(Plan(text, Path(plan_path)), pins)
        owners = list(dict.fromkeys(i for ids in owned.values() for i in ids))
        if len(owners) > 1:
            return _pin_none(pins, f"owned by {', '.join(owners)}", rulings)
        if owners:  # the pin point is the pin task's first commit; a later fix commit under it is a change
            commits: dict[str, str] = {}
            for m in PIN_COMMIT_RE.finditer(led):
                commits.setdefault(m.group(1), m.group(2))
            if owners[0] not in commits:
                return _pin_none(pins, f"{owners[0]} has no commit in the ledger", rulings)
            ref, label = commits[owners[0]], owners[0]
        else:
            start = PIN_START_RE.search(led)
            ref, label = base or (start.group(1) if start else ""), "base"
            if not ref:
                return _pin_none(pins, "no --base and no start line in the ledger", rulings)
        sha = _pin_git(root, "rev-parse", "--verify", "-q", ref + "^{commit}").decode().strip()
        lines, n_open, n_ruled = [PIN_HEAD, f"Pin point: {label} {sha[:10]}"], 0, 0
        for f in pins:
            status, o, r = _pin_status(root, f, sha, bool(owners), pins, rulings)
            if o and f in rulings:  # a ruling clears every open status of its file
                status, o, r = f"{status}, ruled: {rulings[f]}", 0, 1
            lines.append(f"- {f}: {status}")
            n_open, n_ruled = n_open + o, n_ruled + r
        return PinReport([*lines, ""], n_open, n_ruled, len(pins))
    except (PinCheckError, OSError) as exc:
        return PinReport([PIN_HEAD, f"- pin check failed: {exc}", ""], 1, 0, len(pins))


def size_band(coef: dict[str, Any], args: argparse.Namespace | None = None) -> tuple[float, float]:
    b = coef.get("size_band") or {}
    low = float(b.get("low_min", DEFAULT_SIZE_BAND["low_min"]))
    high = float(b.get("high_min", DEFAULT_SIZE_BAND["high_min"]))
    override = getattr(args, "max_task_min", None)
    if override is not None:
        high = float(override)
    return low, high


def load_coverage() -> ModuleType:  # after the first call; the PyPI `coverage` package may already own sys.modules["coverage"]
    """Load this directory's coverage.py under the private name sl_coverage, so a same-named installed package never shadows it."""
    mod = sys.modules.get("sl_coverage")
    if mod is None:
        spec = importlib.util.spec_from_file_location("sl_coverage", Path(__file__).with_name("coverage.py"))
        assert spec is not None and spec.loader is not None  # a .py path always has a loader
        mod = importlib.util.module_from_spec(spec)
        sys.modules["sl_coverage"] = mod
        spec.loader.exec_module(mod)
    return mod


def required_params(args: str, method: bool = False) -> int:
    """Arguments a call must pass: no default, not `*args` or `**kw`; a method's `self`/`cls` is not passed by the caller."""
    n = 0
    for i, p in enumerate(split_top_level(args)):
        p = p.strip()
        if p in ("/", "*") or p.startswith("*") or "=" in p:
            continue
        if method and i == 0 and re.split(r"[:\s]", p, maxsplit=1)[0] in ("self", "cls"):
            continue
        n += 1
    return n


LANG_EXT = {".py": "Python", ".pyi": "Python", ".ts": "TypeScript", ".tsx": "TypeScript", ".mts": "TypeScript", ".cts": "TypeScript",
            ".js": "JavaScript", ".jsx": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript", ".swift": "Swift", ".go": "Go",
            ".rs": "Rust", ".kt": "Kotlin", ".kts": "Kotlin", ".java": "Java", ".cs": "C#", ".rb": "Ruby"}
STACK_WORDS = {"Python": ("python",), "TypeScript": ("typescript",), "JavaScript": ("javascript", "node", "node.js"), "Swift": ("swift",),
               "Go": ("go", "golang"), "Rust": ("rust",), "Kotlin": ("kotlin",), "Java": ("java",), "C#": ("c#", "csharp", ".net"), "Ruby": ("ruby",)}


def owned_languages(task: Task) -> set[str]:
    """Display names of the languages of the task's written Owns files (extension, any case; a trailing ` (note)` is dropped)."""
    out = set()
    for entry in task.written_owns:
        name = re.sub(r"\s+\([^)]*\)\s*$", "", entry).strip().lower()
        lang = LANG_EXT.get(os.path.splitext(name)[1])
        if lang:
            out.add(lang)
    return out


def stack_languages(plan: Plan) -> set[str]:
    """Languages named on the header's `Tech stack:` line (whole words, any case); empty without such a line."""
    head = re.split(r"^#{2,}\s", plan.text, maxsplit=1, flags=re.M)[0]
    m = re.search(r"^\**Tech stack:\**\s*(.*)$", head, re.M | re.I)
    if not m:
        return set()
    return {lang for lang, words in STACK_WORDS.items() if any(re.search(r"(?<![\w.#])" + re.escape(w) + r"(?![\w#])", m.group(1), re.I) for w in words)}


TEXT_TYPES = {"str", "optional[str]", "str|none", "none|str", "union[str,none]", "union[none,str]", "any", "object", "anystr", "text", "literalstring"}


def text_param_issue(args: str, method: bool = False) -> str | None:  # the one required parameter as written when its annotation is not a text type (#594)
    for i, p in enumerate(split_top_level(args)):
        p = p.strip()
        if p in ("/", "*") or p.startswith("*") or "=" in p:
            continue
        if method and i == 0 and re.split(r"[:\s]", p, maxsplit=1)[0] in ("self", "cls"):
            continue
        if ":" not in p:
            return None
        ann = re.sub(r"['\"\s]|\b(?:typing|t)\.", "", p.split(":", 1)[1])
        return None if ann.lower() in TEXT_TYPES else p
    return None


def forecast_inputs_note(coef: dict[str, Any]) -> str:  # which forecast inputs are missing or defaulted (B145)
    live = coef.get("live")
    if not live:
        return "inputs: live inputs off (test minutes and contention not read)"
    parts: list[str] = []
    tests, cont = live.get("tests") or {}, live.get("contention") or {}
    for mode in ("fast", "full"):
        if tests.get(f"{mode}_min") is None:
            parts.append(f"{mode} test minutes missing (no test-cmd.json run_min, under 3 ledger runs)")
    if tests.get("slots") is None:
        parts.append(f"contention x{cont.get('factor', 1.0)} (default {cont.get('slots')} build slots)")
    if not coef.get("prose"):
        d = _predict().PROSE_DEFAULTS
        parts.append(f"prose x{float(d['time_factor']):.1f} time, x{float(d['calls_factor']):.1f} calls (built-in default)")
    return "inputs: " + "; ".join(parts) if parts else ""


RUN_WRAPPERS = {"env", "sudo", "nohup", "time", "exec", "uv", "uvx", "npx", "poetry", "pipenv", "run"}
RUN_INTERPRETERS = {"python", "python3", "py", "node", "bash", "sh", "zsh", "ruby", "perl"}
RUN_OUTSIDE = {"gh", "git", "ssh", "scp", "sftp", "rsync", "curl", "wget", "docker", "podman", "kubectl", "helm", "systemctl", "launchctl", "service", "terraform", "ansible", "ansible-playbook", "aws", "gcloud", "az", "heroku", "fly", "flyctl", "vercel", "netlify"}
RUN_WORDS = {"deploy", "publish", "push", "release", "restart", "upload", "nightly", "cron"}
RUN_DRY = re.compile(r"^--?dry[-_]?run(=.*)?$", re.I)
RUN_TAIL = ("probes run every run= entry for real with fuzzed arguments appended, so a command that fetches, pushes, opens pull requests, "
            "deploys or restarts a service gets **Probe entry:** none (<why>)")


def _run_stem(tok: str) -> str:
    return Path(tok.replace("\\", "/")).stem.lower()


def run_effect(cmd: str) -> tuple[str, str] | None:  # #711: a `run=` entry runs for real, so name the commands with outside effects
    """("issue", why) for a dry-run flag or an outside tool as the program, ("warning", word) for an effect word, else None."""
    try:
        toks = shlex.split(cmd)
    except ValueError:
        toks = cmd.split()
    if any(RUN_DRY.match(t) for t in toks):
        return ("issue", "has a dry-run flag")
    i = 0
    while i < len(toks):
        if re.match(r"^[A-Za-z_]\w*=", toks[i]):
            i += 1
        elif _run_stem(toks[i]) in RUN_WRAPPERS:
            i += 1
            while i < len(toks) and toks[i].startswith("-"):
                i += 1
        else:
            break
    if i >= len(toks):
        return None
    j = i
    if _run_stem(toks[i]) in RUN_INTERPRETERS:
        j = i + 1
        while j < len(toks):
            if toks[j] == "-c":
                return None
            if toks[j] == "-m" and j + 1 < len(toks):
                j += 1
                break
            if toks[j].startswith("-"):
                j += 1
                continue
            break
        if j >= len(toks):
            return None
    prog = toks[j].rsplit(".", 1)[-1].lower() if toks[j - 1:j] == ["-m"] and j > i else _run_stem(toks[j])
    if prog in RUN_OUTSIDE:
        return ("issue", f"runs {prog}")
    for w in [*re.split(r"[-_.]", prog), *(t.lower() for t in toks[j + 1:] if not t.startswith("-") and "/" not in t and "\\" not in t)]:
        if w in RUN_WORDS:
            return ("warning", str(w))
    return None


def _run_entries(plan: Plan) -> list[tuple[str | None, str]]:  # (holder, command) of every unfenced `run=` Probe entry part
    spans = [(t.line, t.line + t.text.count("\n"), t.id) for t in plan.tasks]
    out = []
    for i, ln in enumerate(plan.lines):
        fm = None if plan.fenced[i] else FIELD_RE.match(ln.strip())
        if not fm or fm.group(1).strip().lower() != "probe entry":
            continue
        holder = next((tid for lo, hi, tid in spans if lo <= i <= hi), None)
        for part in re.split(r"\s*·\s*", fm.group(2)):
            key, eq, val = strip_ticks(part).partition("=")
            if eq and key.strip().lower() == "run" and strip_ticks(val):
                out.append((holder, strip_ticks(val)))
    return out


def _run_shown(cmd: str) -> str:
    return cmd if len(cmd) <= 60 else cmd[:57] + "..."


def run_entry_warnings(plan: Plan) -> list[str]:  # #711: a `run=` entry naming an effect word
    out = []
    for _, cmd in _run_entries(plan):
        eff = run_effect(cmd)
        msg = f'WARNING: PROBE: run={_run_shown(cmd)} names "{eff[1]}": {RUN_TAIL}' if eff and eff[0] == "warning" else ""
        if msg and msg not in out:
            out.append(msg)
    return out


def serve_args_issue(plan: Plan, holder: str | None, entry: str) -> str:
    """`PROBE: serve=<entry> arguments: <reason>; ...` when pt_review's runtime check is certain to refuse the arguments, else ''."""
    m = re.match(r"^\s*([\w.]+)\s*\((.*)\)\s*$", entry, re.S)
    if not m:  # no arguments, or not a serve shape: nothing to check
        return ""
    mod = m.group(1).rpartition(".")[0]
    file = None
    if plan.path and holder in plan.by_id:
        try:
            root = stable_root(str(plan.path))
        except (OSError, ValueError):
            root = None
        for o in plan.by_id[holder].owns:
            dotted = o.removeprefix("./")[:-3].replace("/", ".") if o.endswith(".py") else ""
            if root and dotted and (dotted == mod or dotted.endswith("." + mod)) and (root / o).is_file():
                file = root / o
                break
    import pt_review  # lazy
    why = pt_review.serve_args_problem(m.group(1), m.group(2), file)
    return f"PROBE: serve={entry} arguments: {why}; write literals, names of {mod} and calls of the project's own code" if why else ""


def probe_issues(plan: Plan) -> list[Issue]:
    """PROBE: a `call=` Probe entry must name a Produces of this plan that takes exactly one required parameter (probes pass
    one text argument). The entry's task is a fix task; an entry outside every task block (plan header, a section) is plan-scoped."""
    sigs = [(t.id, sig) for t in plan.tasks for sig in (parse_signature(i) for i in t.produces) if sig]
    spans = [(t.line, t.line + t.text.count("\n"), t.id) for t in plan.tasks]
    issues: list[Issue] = []
    seen: set[tuple[str | None, str]] = set()
    for i, ln in enumerate(plan.lines):
        fm = None if plan.fenced[i] else FIELD_RE.match(ln.strip())
        if not fm or fm.group(1).strip().lower() != "probe entry":
            continue
        holder = next((tid for lo, hi, tid in spans if lo <= i <= hi), None)
        for part in re.split(r"\s*·\s*", fm.group(2)):
            key, eq, val = strip_ticks(part).partition("=")
            target = strip_ticks(val)
            kind = key.strip().lower()
            if not eq or kind not in ("call", "serve") or not target:
                continue
            cands = [(tid, s) for tid, s in sigs if s["name"] == target or target.endswith("." + s["name"]) or s["name"].endswith("." + target)] if kind == "call" else []
            who = cands[0][0] if cands else holder if kind == "serve" else None
            langs = set().union(*(owned_languages(plan.by_id[tid]) for tid in {c[0] for c in cands})) if cands else owned_languages(plan.by_id[holder]) if kind == "serve" and holder else set()
            if not langs:
                who = None
                langs = set().union(*(owned_languages(t) for t in plan.tasks)) or stack_languages(plan)
            if langs and "Python" not in langs:
                names = ", ".join(sorted(langs))
                msg = (f"PROBE: {kind}={target} imports Python, but {who} owns no Python file ({names}); " if who
                       else f"PROBE: {kind}={target} imports Python, but the plan's stack is {names}; ") + "use run= with a built command or **Probe entry:** none (<why>)"
                if (holder, msg) not in seen:
                    seen.add((holder, msg))
                    issues.append(Issue(msg, [holder] if holder else (), scope="task" if holder else "plan"))
                continue
            if kind == "serve":  # #891 arguments the runtime serve check is certain to refuse
                msg = serve_args_issue(plan, holder, target)
                if msg and (holder, msg) not in seen:
                    seen.add((holder, msg))
                    issues.append(Issue(msg, [holder] if holder else (), scope="task" if holder else "plan"))
            if kind != "call":
                continue
            cands = [c for _, c in cands]
            counts = [required_params(c["args"], bool(c["cls"]) and c["member"] != "__init__") for c in cands]
            if cands and 1 in counts:
                bad = text_param_issue(cands[counts.index(1)]["args"], bool(cands[counts.index(1)]["cls"]) and cands[counts.index(1)]["member"] != "__init__")
                if not bad:
                    continue
                msg = f"PROBE: call={target} takes {bad}; probes pass one text argument (str)"
                if (holder, msg) not in seen:
                    seen.add((holder, msg))
                    issues.append(Issue(msg, [holder] if holder else (), scope="task" if holder else "plan"))
                continue
            msg = (f"PROBE: call={target} takes {counts[0]} required parameters; probes pass one text argument" if cands
                   else f"PROBE: call={target} is not a Produces of this plan")
            if (holder, msg) not in seen:
                seen.add((holder, msg))
                issues.append(Issue(msg, [holder] if holder else (), scope="task" if holder else "plan"))
    for holder, cmd in _run_entries(plan):
        eff = run_effect(cmd)
        msg = f"PROBE: run={_run_shown(cmd)} {eff[1]}: {RUN_TAIL}" if eff and eff[0] == "issue" else ""
        if msg and (holder, msg) not in seen:
            seen.add((holder, msg))
            issues.append(Issue(msg, [holder] if holder else (), scope="task" if holder else "plan"))
    return issues


SWIFT_SKIP = {".build", ".git", ".superlite", "node_modules"}
SWIFT_CALLS = (".target(", ".executableTarget(", ".testTarget(", ".macro(")
SWIFT_DECL = re.compile(r"^\s*(?:(?:public|open|internal|private|fileprivate|final|indirect)\s+)*(?:struct|class|enum|actor|protocol|typealias)\s+([A-Z]\w*)")
SWIFT_FILE_ONLY = re.compile(r"\b(?:private|fileprivate)\s")  # a SWIFT_DECL match's modifier that hides the type from every other file (#1166)


class _Deps(set[str]):  # a set that remembers the manifest order for messages
    order: list[str]


def _swift_uncomment(text: str) -> str:  # the manifest without // and /* */ comments (strings kept, newlines kept)
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            out.append(text[i:j + 1])
            i = j + 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append("\n" * text.count("\n", i, j))
            i = j
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _swift_call(text: str, start: int) -> tuple[str, int]:  # the text inside the balanced parentheses opened at text[start], comments dropped
    out: list[str] = []
    depth, i, n = 0, start, len(text)
    while i < n:
        c = text[i]
        if c == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            out.append(text[i:j + 1])
            i = j + 1
            continue
        if text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return "".join(out[1:]) if out else "", i
        out.append(c)
        i += 1
    return "".join(out[1:]), n


def _swift_args(inner: str) -> list[str]:  # the top-level arguments of a call body, strings and brackets respected
    args: list[str] = []
    depth, cur, i = 0, [], 0
    while i < len(inner):
        c = inner[i]
        if c == '"':
            j = i + 1
            while j < len(inner) and inner[j] != '"':
                j += 2 if inner[j] == "\\" else 1
            cur.append(inner[i:j + 1])
            i = j + 1
            continue
        depth += (c in "([{") - (c in ")]}")
        if c == "," and depth == 0:
            args.append("".join(cur).strip())
            cur = []
        else:
            cur.append(c)
        i += 1
    args.append("".join(cur).strip())
    return [a for a in args if a]


def swift_targets(root: Path) -> dict[str, dict[str, Any]]:  # F = folders walked to depth 3, M = manifests
    """Every SwiftPM target of the Package.swift files under root: its folder, its dependencies, its manifest."""
    found: dict[str, dict[str, Any]] = {}
    base = len(root.parts)
    for cur, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SWIFT_SKIP)
        if len(Path(cur).parts) - base >= 3:
            dirs[:] = []
        if "Package.swift" not in files:
            continue
        manifest = Path(cur) / "Package.swift"
        try:  # one unreadable manifest must not hide the others
            text = _swift_uncomment(manifest.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        rel = manifest.relative_to(root).as_posix()
        spans = sorted((m.start(), m.group(0)) for m in re.finditer(r"\.(?:target|executableTarget|testTarget|macro)\(", text))
        covered = 0  # a .target(name:) inside another target's dependencies is a reference, not a target
        for pos, marker in spans:
            if pos < covered:
                continue
            inner, end = _swift_call(text, pos + len(marker) - 1)
            covered = end
            fields = {a.split(":", 1)[0].strip(): a.split(":", 1)[1].strip() for a in _swift_args(inner) if ":" in a}
            nm = re.fullmatch(r'"([^"]*)"', fields.get("name", ""))
            if nm:
                pm = re.fullmatch(r'"([^"]*)"', fields.get("path", ""))
                kind = "Tests" if marker == ".testTarget(" else "Sources"
                deps = _Deps()
                deps.order = []
                for m in re.finditer(r'(package:\s*)?"([^"]*)"', fields.get("dependencies", "")):
                    if not m.group(1) and m.group(2) not in deps:
                        deps.add(m.group(2))
                        deps.order.append(m.group(2))
                found[nm.group(1)] = {"dir": Path(cur) / (pm.group(1) if pm else f"{kind}/{nm.group(1)}"), "deps": deps, "manifest": rel}
                if kind == "Tests":  # no target may depend on a test target (#1166)
                    found[nm.group(1)]["test"] = True
    return found


SWIFT_GENERIC_DECL = re.compile(r"(?:\b(?:struct|class|enum|actor|protocol|typealias|func)\s+\w+|\binit\s*[?!]?)\s*$")  # text before a generic clause of a declaration
SWIFT_MEMBER_GENERIC = re.compile(r"\binit\s*[?!]?\s*<|\bfunc\s+\w+\s*<")  # a member declaration with its own generic clause


def swift_generic_params(text: str) -> set[str]:  # the generic parameter names a declaration's `<...>` clause introduces (#594)
    out: set[str] = set()
    pos = text.find("<")
    while pos != -1:
        depth, end = 0, -1
        for i in range(pos, len(text)):
            if text[i] == "<":
                depth += 1
            elif text[i] == ">" and text[i - 1] != "-":
                depth -= 1
                if depth == 0:
                    end = i
                    break
        if end == -1:
            break
        if SWIFT_GENERIC_DECL.search(text[:pos]) or text[end + 1:end + 2] == ".":
            for part in split_top_level(text[pos + 1:end]):
                m = re.match(r"\s*(?:each\s+)?([A-Za-z_]\w*)", part)
                if m:
                    out.add(m.group(1))
        pos = text.find("<", pos + 1)
    return out


def signature_types(sig: dict[str, Any]) -> list[str]:  # the capitalised type names in a signature's arguments and return, in order
    seen: list[str] = []
    parts = [a.split(":", 1)[1] for a in split_top_level(sig["args"]) if ":" in a]
    for text in parts + [sig.get("ret") or ""]:
        for chain in re.findall(r"(?<![\w.])[A-Za-z_]\w*(?:\.\w+)*", text):
            name = next((p for p in chain.split(".") if "A" <= p[0] <= "Z"), None)
            if name and name not in seen:
                seen.append(name)
    return seen


def _target_of(path: Path, targets: dict[str, dict[str, Any]]) -> str | None:  # the target whose folder holds the path, the deepest one
    best = None
    for name, t in targets.items():
        if t["dir"] in path.parents and (best is None or len(t["dir"].parts) > len(targets[best]["dir"].parts)):
            best = name
    return best


def _swift_owned(plan: Plan, t: Task, root: Path) -> list[Path]:  # the non-test .swift files a task owns
    out = []
    for o in t.owns:
        q = o.replace("\\", "/")
        parts = q.split("/")
        if q.endswith(".swift") and "Tests" not in parts and not parts[-1].endswith("Tests.swift"):
            out.append(root / q)
    return out


def _seam_pairs(plan: Plan) -> list[tuple[Task, dict[str, Any], str, dict[str, Any]]]:  # (consumer, consumed signature, producer id, producer signature)
    produced: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for t in plan.tasks:
        for item in t.produces:
            sig = parse_signature(item)
            if sig:
                produced.setdefault(sig_key(sig), []).append((t.id, sig))
    pairs: list[tuple[Task, dict[str, Any], str, dict[str, Any]]] = []
    for t in plan.tasks:
        for item in t.consumes:
            sig = parse_signature(item)
            if not sig:
                continue
            ref = re.search(REF_TAIL, strip_ticks(item))
            refs = re.findall(TASK_ID, ref.group(1)) if ref else []
            cands = [c for c in produced.get(sig_key(sig), []) if not refs or c[0] in refs]
            if cands:
                pairs.append((t, sig, cands[0][0], cands[0][1]))
    return pairs


def swift_import_issues(plan: Plan, root: Path) -> list[str]:  # one WARNING per (consumer, target, type)
    """A consumed signature names a type declared in a module the consumer's SwiftPM target does not depend on (#388)."""
    targets = swift_targets(root)
    if not targets:
        return []
    mods: dict[str, set[str]] = {}
    gen: dict[str, set[str]] = {}  # declared type name -> its generic clause's names
    for name, t in targets.items():
        if t.get("test") or not t["dir"].is_dir():  # a test target's types resolve no other target's seam (#1166)
            continue
        for f in sorted(t["dir"].rglob("*.swift")):
            for ln in f.read_text(encoding="utf-8", errors="replace").splitlines():
                m = SWIFT_DECL.match(ln)
                if m and not ln.lstrip().startswith("//") and not SWIFT_FILE_ONLY.search(m.group(0)):
                    mods.setdefault(m.group(1), set()).add(name)
                    gen.setdefault(m.group(1), set()).update(swift_generic_params(ln))
    for t in plan.tasks:
        owned = [_target_of(f, targets) for f in _swift_owned(plan, t, root)]
        for item in t.produces:
            sig = parse_signature(item)
            tname = sig["cls"] if sig and sig["cls"] else (item if re.fullmatch(r"[A-Z]\w*", item) else None)
            if tname:
                mods.setdefault(tname, set()).update(x for x in owned if x)
    warns: list[str] = []
    seen: set[tuple[str, str, str]] = set()
    for t, sig, pid, psig in _seam_pairs(plan):
        files = [(f, _target_of(f, targets)) for f in _swift_owned(plan, t, root)]
        skip = swift_generic_params(sig["item"]) | swift_generic_params(psig["item"]) | gen.get(psig["cls"] or "", set())
        for pt_ in plan.tasks:
            if pt_.id == pid:
                for pf in _swift_owned(plan, pt_, root):
                    try:
                        lines = pf.read_text(encoding="utf-8", errors="replace").splitlines()
                    except OSError:
                        continue
                    for ln in lines:
                        if SWIFT_MEMBER_GENERIC.search(ln):
                            skip |= swift_generic_params(ln)
        for ty in signature_types(psig):
            declared = mods.get(ty)
            if not declared or ty in skip:
                continue
            for _f, tg in files:
                if not tg or tg not in targets or (t.id, tg, ty) in seen:
                    continue
                deps = targets[tg]["deps"]
                if declared & (set(deps) | {tg}):
                    continue
                seen.add((t.id, tg, ty))
                order = ", ".join(getattr(deps, "order", sorted(deps)))
                warns.append(f"WARNING: IMPORT: {t.id} consumes {sig['item']} from {pid}, but {ty} is declared in {', '.join(sorted(declared))}, "
                             f"which target {tg} may not import ({targets[tg]['manifest']}) dependencies: {order}")
    return warns


IL_LISTS = ("layers", "containers", "ignore_imports", "modules", "source_modules", "forbidden_modules", "protected_modules", "allowed_importers", "ancestors", "skip_descendants")  # contract keys that hold lists


def _il_list(v: str | list[object] | None) -> list[str]:  # an INI value's lines or a TOML list as clean strings
    items = v.splitlines() if isinstance(v, str) else list(v or [])
    return [str(x).strip() for x in items if str(x).strip() and not str(x).strip().startswith("#")]


def _il_contract(raw: dict[str, Any], name: str) -> dict[str, Any]:  # one contract in the normal shape
    out = {"name": str(raw.get("name") or name), "type": str(raw.get("type") or "").strip()}
    for k in ("layers", "containers", "ignore_imports"):
        out[k] = _il_list(raw.get(k))
    ap = raw.get("as_packages", True)
    out["as_packages"] = ap if isinstance(ap, bool) else str(ap).strip().lower() not in ("false", "0", "no")
    for k in IL_LISTS:
        if k not in out and k in raw:
            out[k] = _il_list(raw[k])
    if "depth" in raw:
        try:
            out["depth"] = int(str(raw["depth"]).strip())
        except (ValueError, TypeError):
            out["depth"] = 10  # import-linter's default
    return out


def importlinter_config(root: Path) -> dict[str, Any] | None:  # the first import-linter config in setup.cfg, .importlinter, pyproject.toml
    for fname in ("setup.cfg", ".importlinter", "pyproject.toml"):
        p = root / fname
        try:
            if not p.is_file():
                continue
            if fname == "pyproject.toml":
                text = p.read_text(encoding="utf-8")
                try:
                    if sys.version_info < (3, 11):
                        raise ImportError("no tomllib before 3.11")
                    import tomllib
                except ImportError:  # tomllib is absent: the file is skipped
                    if re.search(r"^\s*\[\[?\s*tool\.importlinter\b", text, re.M):
                        return {"file": fname, "roots": [], "contracts": [], "skipped": f"Python {sys.version_info[0]}.{sys.version_info[1]} has no tomllib"}
                    continue
                top = tomllib.loads(text).get("tool", {}).get("importlinter")
                if not isinstance(top, dict):
                    continue
                roots = _il_list(top.get("root_packages") or top.get("root_package"))
                contracts = [_il_contract(c, f"contract {i + 1}") for i, c in enumerate(top.get("contracts") or []) if isinstance(c, dict)]
            else:
                cp = configparser.ConfigParser(interpolation=None, strict=False, allow_no_value=True)
                cp.read_string(p.read_text(encoding="utf-8"))
                if not cp.has_section("importlinter"):
                    continue
                roots = _il_list(cp.get("importlinter", "root_packages", fallback=None) or cp.get("importlinter", "root_package", fallback=None))
                contracts = [_il_contract(dict(cp.items(s)), s.split(":", 2)[-1]) for s in cp.sections() if s.startswith("importlinter:contract:")]
            return {"file": fname, "roots": roots, "contracts": contracts}
        except (OSError, ValueError, TypeError, AttributeError, KeyError, ImportError, configparser.Error):
            continue  # a file that does not parse is skipped
    return None


def py_module(path: str, roots: list[str]) -> str | None:  # dotted module of a .py path below a root package, None outside
    parts = path.replace("\\", "/").split("/")
    if not parts[-1].endswith(".py"):
        return None
    parts[-1] = parts[-1][:-3]
    for i, seg in enumerate(parts):
        if seg in roots:
            mod = [x for x in parts[i:] if x]
            if mod[-1] == "__init__":
                mod = mod[:-1]
            return ".".join(mod)
    return None


IL_KNOWN_TYPES = ('forbidden', 'layers', 'independence', 'protected', 'acyclic_siblings')  # contract types plan lint checks


def _il_regex(expr: str) -> str:  # wildcard module expression as a regex
    segs = []
    for seg in expr.strip().split("."):
        segs.append(r"[^.]+(?:\.[^.]+)*" if seg == "**" else r"[^.]+" if seg == "*" else re.escape(seg))
    return r"\.".join(segs)


def module_within(expr: str, module: str, as_packages: bool = True) -> str | None:  # shortest prefix of module that matches expr whole
    rx = re.compile(_il_regex(expr))
    parts = module.split(".")
    for n in range(1, len(parts) + 1):
        if not as_packages and n < len(parts):
            continue
        if rx.fullmatch(".".join(parts[:n])):
            return ".".join(parts[:n])
    return None


def _il_layer_at(entries: list[str], containers: list[str], module: str, ap: bool) -> tuple[str, int, str, bool] | None:  # (container, layer index, item prefix, is "|" entry) or None
    for c in (containers or [""]):
        cm = module_within(c, module, ap) if c else ""
        if cm is None:
            continue
        for i, entry in enumerate(entries):
            indep = "|" in entry
            for item in re.split(r"\|" if indep else ":", entry):
                item = item.strip().strip("()").strip()
                m = module_within(f"{cm}.{item}" if cm else item, module, ap) if item else None
                if m:
                    return cm, i, m, indep
    return None


def py_import_graph(root: Path, roots: list[str]) -> dict[str, set[str]]:  # module -> modules under the roots it imports anywhere, from root/<pkg> and root/src/<pkg>
    trees: dict[str, tuple[ast.AST, bool]] = {}
    seen: set[Path] = set()
    for base in (root, root / "src"):
        for pkg in roots:
            d = base / pkg
            if not d.is_dir():
                continue
            for f in sorted(d.rglob("*.py")):
                if f in seen:
                    continue
                seen.add(f)
                m = py_module(f.relative_to(root).as_posix(), roots)
                if not m:
                    continue
                try:
                    trees[m] = (ast.parse(f.read_text(encoding="utf-8", errors="replace")), f.name == "__init__.py")
                except (SyntaxError, ValueError):
                    continue  # a file that does not parse is no key
    graph: dict[str, set[str]] = {m: set() for m in trees}
    for m, (tree, is_pkg) in trees.items():
        pkg_parts = m.split(".") if is_pkg else m.split(".")[:-1]
        for node in ast.walk(tree):
            found: list[str] = []
            if isinstance(node, ast.Import):
                found = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    keep = len(pkg_parts) - (node.level - 1)
                    if keep < 1:
                        continue
                    base_mod = ".".join(pkg_parts[:keep] + ([node.module] if node.module else []))
                else:
                    base_mod = node.module or ""
                if base_mod:
                    found = [f"{base_mod}.{a.name}" if f"{base_mod}.{a.name}" in trees else base_mod for a in node.names]
            for name in found:
                if name.split(".")[0] in roots and name != m:
                    graph[m].add(name)
    return graph


def _il_ignored(contract: dict[str, Any], src: str, dst: str) -> bool:  # True when ignore_imports names the import src -> dst
    for ln in contract.get("ignore_imports") or []:
        a, _, b = ln.partition("->")
        if module_within(a.strip(), src, False) and module_within(b.strip(), dst, False):
            return True
    return False


def sibling_cycle(contract: dict[str, Any], importer: str, imported: str, graph: dict[str, set[str]]) -> list[str] | None:  # [s1, s2, ..., s1] when importer -> imported closes a cycle among the siblings of their common package
    a, b = importer.split("."), imported.split(".")
    n = 0
    while n < min(len(a), len(b)) and a[n] == b[n]:
        n += 1
    if n < 1 or n >= len(a) or n >= len(b):
        return None
    try:
        depth = int(contract.get("depth", 10))
    except (ValueError, TypeError):
        depth = 10
    skips = [re.compile(_il_regex(x)) for x in contract.get("skip_descendants") or []]
    ok = False
    for anc in contract.get("ancestors") or []:
        rx = re.compile(_il_regex(anc))
        for k in range(1, n + 1):
            if n - k <= depth and rx.fullmatch(".".join(a[:k])) and not any(sk.fullmatch(".".join(a[:j])) for sk in skips for j in range(k, n + 1)):
                ok = True
    if not ok:
        return None
    p = ".".join(a[:n])
    s1, s2 = ".".join(a[:n + 1]), ".".join(b[:n + 1])
    adj: dict[str, set[str]] = {}
    for src, targets in graph.items():
        if not src.startswith(p + "."):
            continue
        c = ".".join(src.split(".")[:n + 1])
        for dst in targets:
            if dst.startswith(p + ".") and not _il_ignored(contract, src, dst):
                d = ".".join(dst.split(".")[:n + 1])
                if d != c:
                    adj.setdefault(c, set()).add(d)
    prev: dict[str, str | None] = {s2: None}
    queue = [s2]
    for cur in queue:
        if cur == s1:
            break
        for nxt in sorted(adj.get(cur, ())):
            if nxt not in prev:
                prev[nxt] = cur
                queue.append(nxt)
    if s1 not in prev:
        return None
    path = [s1]
    up = prev[s1]
    while up is not None:
        path.append(up)
        up = prev[up]
    return [s1] + path[::-1]


def contract_blocks(contract: dict[str, Any], importer: str, imported: str, graph: dict[str, set[str]] | None = None) -> bool:  # True when the contract forbids importer importing imported
    ap = contract.get("as_packages", True)
    for ln in contract.get("ignore_imports") or []:
        a, _, b = ln.partition("->")
        if module_within(a.strip(), importer, False) and module_within(b.strip(), imported, False):
            return False
    kind = str(contract.get("type") or "").strip()
    if kind == "acyclic_siblings":
        return graph is not None and bool(sibling_cycle(contract, importer, imported, graph))
    if kind == "layers":
        entries, cons = contract.get("layers") or [], contract.get("containers") or []
        a = _il_layer_at(entries, cons, importer, ap)
        b = _il_layer_at(entries, cons, imported, ap)
        if not a or not b or a[0] != b[0]:
            return False
        return b[1] < a[1] or (b[1] == a[1] and a[3] and a[2] != b[2])
    if kind == "independence":
        mods = contract.get("modules") or []
        for x in mods:
            for y in mods:
                p, q = module_within(x, importer, ap), module_within(y, imported, ap)
                if p and q and p != q and not (p.startswith(q + ".") or q.startswith(p + ".")):
                    return True
        return False
    if kind == "forbidden":
        return any(module_within(s, importer, ap) for s in contract.get("source_modules") or []) and any(
            module_within(f, imported, ap) for f in contract.get("forbidden_modules") or [])
    if kind == "protected":
        for pm in contract.get("protected_modules") or []:
            p = module_within(pm, imported, ap)
            if p and module_within(pm, importer, ap) != p and not any(
                    module_within(x, importer, ap) for x in contract.get("allowed_importers") or []):
                return True
        return False
    return False


def _py_src_paths(t: Task) -> list[str]:  # the non-test .py paths a task owns
    out = []
    for o in t.owns:
        q = o.replace("\\", "/")
        parts = q.split("/")
        base = parts[-1]
        if not base.endswith(".py") or base == "conftest.py" or base.startswith("test_") or base.endswith("_test.py") or {"tests", "test"} & set(parts[:-1]):
            continue
        out.append(q)
    return out


def _py_owned(t: Task, roots: list[str]) -> list[str]:  # modules of the non-test .py files a task owns
    out = []
    for q in _py_src_paths(t):
        m = py_module(q, roots)
        if m and m not in out:
            out.append(m)
    return out


def _py_classes(root: Path, roots: list[str]) -> dict[str, list[str]]:  # type -> modules with a top-level `class type` under root/<pkg> and root/src/<pkg>, one scan
    out: dict[str, list[str]] = {}
    seen: set[Path] = set()
    for base in (root, root / "src"):
        for pkg in roots:
            d = base / pkg
            if not d.is_dir():
                continue
            for f in sorted(d.rglob("*.py")):
                if f in seen:
                    continue
                seen.add(f)
                m = py_module(f.relative_to(root).as_posix(), roots)
                if not m:
                    continue
                for ty in re.findall(r"^class\s+(\w+)", f.read_text(encoding="utf-8", errors="replace"), re.M):
                    if m not in out.setdefault(ty, []):
                        out[ty].append(m)
    return out


def py_import_issues(plan: Plan, root: Path) -> list[str]:  # a seam name declared where an import-linter contract bars the consumer's module (#404)
    cfg = importlinter_config(root)
    if not cfg:
        return []
    if cfg.get("skipped"):
        if any(_py_src_paths(pr[0]) for pr in _seam_pairs(plan)):
            return [f"NOTE: IMPORT: {cfg['file']} [tool.importlinter] not read ({cfg['skipped']}); the import-linter seam check is skipped (Python 3.11+ reads it)"]
        return []
    if not cfg["contracts"]:
        return []
    roots = cfg["roots"]
    owned = {t.id: _py_owned(t, roots) for t in plan.tasks}
    by_type: dict[str, list[str]] = {}
    for t in plan.tasks:
        for item in t.produces:
            sig = parse_signature(item)
            tname = sig["cls"] if sig and sig["cls"] else (item if re.fullmatch(r"[A-Z]\w*", item) else None)
            if tname:
                by_type.setdefault(tname, []).extend(owned[t.id])
    pairs = _seam_pairs(plan)
    classes = _py_classes(root, roots) if pairs else {}
    notes: list[str] = []
    if any(owned.get(t.id) for t, _, _, _ in pairs):
        for c in cfg["contracts"]:
            if c["type"] and c["type"] not in IL_KNOWN_TYPES:
                notes.append(f"NOTE: IMPORT: import-linter contract \"{c['name']}\" in {cfg['file']} has type {c['type']}, which plan lint does not check")
    graph = py_import_graph(root, roots) if pairs and any(c["type"] == "acyclic_siblings" for c in cfg["contracts"]) else None
    warns: list[str] = []
    seen: set[tuple[str, str, tuple[str, ...]]] = set()
    for t, sig, pid, psig in pairs:
        pre = ".".join(psig["module"] or [])
        own = owned.get(pid, [])
        mine = [m for m in own if pre and (m == pre or m.endswith("." + pre))] or own
        groups = [(psig["name"], mine)]
        for ty in signature_types(psig):
            groups.append((ty, sorted(set(classes.get(ty, [])) | set(by_type.get(ty, [])))))
        for what, mods in groups:
            for importer in owned.get(t.id, []):
                key = (t.id, importer, tuple(sorted(mods)))
                if not mods or key in seen or not all(any(contract_blocks(c, importer, m, graph) for c in cfg["contracts"]) for m in mods):
                    continue
                seen.add(key)
                first = sorted(mods)[0]
                c = next(c for c in cfg["contracts"] if contract_blocks(c, importer, first, graph))
                cyc = sibling_cycle(c, importer, first, graph) if c["type"] == "acyclic_siblings" and graph is not None else None
                warns.append(f"WARNING: IMPORT: {t.id} consumes {sig['item']} from {pid}, but {what} is declared in {', '.join(sorted(mods))}, "
                             f"which {importer} may not import (import-linter contract \"{c['name']}\" in {cfg['file']}{'; cycle ' + ' -> '.join(cyc) if cyc else ''})")
    return notes + warns


TS_SKIP = {"node_modules", ".git", ".superlite", "dist", "build", "out", "coverage", ".next", ".turbo"}
TS_EXT = (".ts", ".tsx", ".mts", ".cts")
TS_DEP_KEYS = ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies")


def ts_packages(root: Path) -> dict[str, dict[str, Any]]:  # every named package.json under root to depth 3; {} under two packages (#404)
    found: dict[str, dict[str, Any]] = {}
    base = len(root.parts)
    for cur, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in TS_SKIP)
        if len(Path(cur).parts) - base >= 3:
            dirs[:] = []
        if "package.json" not in files:
            continue
        manifest = Path(cur) / "package.json"
        try:  # one broken manifest must not hide the others
            data = json.loads(manifest.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or not isinstance(data.get("name"), str) or not data["name"]:
            continue
        deps = _Deps()
        deps.order = []
        for key in TS_DEP_KEYS:
            block = data.get(key)
            for dep in (block if isinstance(block, dict) else {}):
                if dep not in deps:
                    deps.add(dep)
                    deps.order.append(dep)
        found[data["name"]] = {"dir": Path(cur), "deps": deps, "manifest": manifest.relative_to(root).as_posix()}
    return found if len(found) >= 2 else {}


def _ts_file(rel: str) -> bool:  # a non-test TypeScript source path
    parts = rel.replace("\\", "/").split("/")
    name = parts[-1]
    return name.endswith(TS_EXT) and ".test." not in name and ".spec." not in name and not {"__tests__", "tests", "test"} & set(parts[:-1])


def _ts_owned(t: Task, root: Path) -> list[Path]:  # the non-test TypeScript files a task owns
    return [root / o.replace("\\", "/") for o in t.owns if _ts_file(o)]


def jsonc_loads(text: str) -> object:  # json with // and /* */ comments and trailing commas; ValueError on bad JSON
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            out.append(text[i:j + 1])
            i = j + 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
        else:
            if c in "}]":
                k = len(out)
                while k and out[k - 1].isspace():
                    k -= 1
                if k and out[k - 1] == ",":
                    del out[k - 1]
            out.append(c)
            i += 1
    return json.loads("".join(out))


def _ts_config(path: Path, depth: int = 0, seen: tuple[Path, ...] = ()) -> dict[str, Any]:  # {"data": own json, "base": baseUrl dir or None, "paths": (dict, anchor dir) or None} through relative extends
    if depth > 5 or path in seen:
        return {}
    try:
        data = jsonc_loads(path.read_text(encoding="utf-8-sig", errors="replace"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    res: dict[str, Any] = {"data": data, "base": None, "paths": None}
    ext = data.get("extends")
    for v in (ext if isinstance(ext, list) else [ext]):
        if not isinstance(v, str) or not v.startswith(("./", "../", "/")):
            continue
        b = Path(os.path.normpath(path.parent / v))
        if not v.endswith(".json") and not b.is_file():
            b = b.with_name(b.name + ".json")
        sub = _ts_config(b, depth + 1, seen + (path,))
        for key in ("base", "paths"):
            if sub.get(key) is not None:
                res[key] = sub[key]
    opts = data.get("compilerOptions")
    if isinstance(opts, dict):
        if isinstance(opts.get("baseUrl"), str):
            res["base"] = Path(os.path.normpath(path.parent / opts["baseUrl"]))
        if isinstance(opts.get("paths"), dict):
            res["paths"] = (opts["paths"], path.parent)
    return res


def tsconfig_allows(root: Path, pkgs: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:  # package -> {"names": packages its tsconfig references and path aliases reach, "config": nearest tsconfig.json}; only packages with a link
    def at(p: Path, me: str) -> str | None:
        hit = _target_of(Path(os.path.normpath(p)) / "_", pkgs)
        return hit if hit and hit != me else None
    found: dict[str, dict[str, Any]] = {}
    for name, info in pkgs.items():
        names: set[str] = set()
        own = _ts_config(info["dir"] / "tsconfig.json")
        refs = own.get("data", {}).get("references") if own else None
        for ref in (refs if isinstance(refs, list) else []):
            rp = ref.get("path") if isinstance(ref, dict) else None
            if isinstance(rp, str):
                tgt = info["dir"] / rp
                hit = at(tgt.parent if rp.endswith(".json") else tgt, name)
                if hit:
                    names.add(hit)
        cur, cfg_path = info["dir"], None
        while cfg_path is None:
            if (cur / "tsconfig.json").is_file():
                cfg_path = cur / "tsconfig.json"
            elif cur == root or cur == cur.parent:
                break
            else:
                cur = cur.parent
        if cfg_path is not None:
            cfg = own if cfg_path.parent == info["dir"] else _ts_config(cfg_path)
            if cfg.get("paths"):
                table, anchor = cfg["paths"]
                base = cfg["base"] or anchor
                for targets in table.values():
                    for tg in (targets if isinstance(targets, list) else []):
                        hit = at(base / tg.split("*", 1)[0], name) if isinstance(tg, str) else None
                        if hit:
                            names.add(hit)
            if names:
                found[name] = {"names": sorted(names), "config": cfg_path.relative_to(root).as_posix()}
    return found


TS_NAMED_IMPORT = re.compile(r"""^\s*import\s+(?:type\s+)?(?:[A-Za-z_$][\w$]*\s*,\s*)?\{([^{}]*)\}\s*from\s*['"]([^'"]+)['"]""", re.M)
TS_EXPORT_LIST = re.compile(r"^\s*export\s+(?:type\s+)?\{([^{}]*)\}", re.M)
TS_EXPORT_STAR = re.compile(r"""^\s*export\s+(?:type\s+)?\*\s*from\s*['"]([^'"]+)['"]""", re.M)


def _ts_spec_package(spec: str) -> str:  # the package a module specifier names
    return "/".join(spec.split("/")[:2 if spec.startswith("@") else 1])


def _ts_bound(names: str) -> set[str]:  # the names an import or export list binds (`A as X` binds X)
    return {words[-1] for part in names.split(",") if (words := part.split())}


def ts_import_issues(plan: Plan, root: Path) -> list[str]:  # a seam name declared in a workspace package the consumer's package does not depend on (#404)
    pkgs = ts_packages(root)
    if not pkgs:
        return []
    pairs = _seam_pairs(plan)
    if not any(_ts_owned(t, root) for t, _s, _p, _q in pairs):
        return []
    links = tsconfig_allows(root, pkgs)
    owned = {t.id: sorted({n for n in (_target_of(f, pkgs) for f in _ts_owned(t, root)) if n}) for t in plan.tasks}
    by_type: dict[str, set[str]] = {}
    for t in plan.tasks:
        for item in t.produces:
            sig = parse_signature(item)
            tname = sig["cls"] if sig and sig["cls"] else (item if re.fullmatch(r"[A-Z]\w*", item) else None)
            if tname:
                by_type.setdefault(tname, set()).update(owned[t.id])
    chunks: dict[str, list[str]] = {}
    for cur, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in TS_SKIP)
        for fn in sorted(files):
            f = Path(cur) / fn
            if f.suffix in TS_EXT and _ts_file(f.relative_to(root).as_posix()):
                name = _target_of(f, pkgs)
                if name:
                    chunks.setdefault(name, []).append(f.read_text(encoding="utf-8", errors="replace"))
    texts = {name: "\n".join(c) for name, c in chunks.items()}
    warns: list[str] = []
    seen: set[tuple[str, str, tuple[str, ...]]] = set()
    def may_import(importer: str, m: str) -> bool:
        return m == importer or m in pkgs[importer]["deps"] or m in links.get(importer, {}).get("names", ())

    def origin_unclear(importer: str, ty: str, mods: set[str]) -> bool:  # a signature type whose origin is not clear and unreachable (#1318)
        if len(mods) >= 2:
            return True
        for names, spec in TS_NAMED_IMPORT.findall(texts.get(importer, "")):
            src = _ts_spec_package(spec)
            if ty in _ts_bound(names) and (spec.startswith(".") or src not in mods or may_import(importer, src)):
                return True
        return any(any(ty in _ts_bound(names) for names in TS_EXPORT_LIST.findall(x))
                   or any(_ts_spec_package(spec) in mods for spec in TS_EXPORT_STAR.findall(x))
                   for name, x in texts.items() if may_import(importer, name))

    for t, sig, pid, psig in pairs:
        groups = [(psig["name"], set(owned.get(pid, [])))]
        for ty in signature_types(psig):
            rx = re.compile(r"^\s*export\s+(default\s+)?(declare\s+)?(abstract\s+)?(class|interface|type|enum|const\s+enum|function)\s+" + re.escape(ty) + r"\b", re.M)
            groups.append((ty, {n for n, x in texts.items() if rx.search(x)} | by_type.get(ty, set())))
        for i, (what, mods) in enumerate(groups):
            for importer in owned.get(t.id, []):
                deps = pkgs[importer]["deps"]
                key = (t.id, importer, tuple(sorted(mods)))
                if not mods or key in seen or any(may_import(importer, m) for m in mods):
                    continue
                if i and origin_unclear(importer, what, mods):  # group 0 is the producer's own name
                    continue
                seen.add(key)
                order = ", ".join(getattr(deps, "order", sorted(deps))) or "none"
                warns.append(f"WARNING: IMPORT: {t.id} consumes {sig['item']} from {pid}, but {what} is declared in {', '.join(sorted(mods))}, "
                             f"which package {importer} may not import ({pkgs[importer]['manifest']}) dependencies: {order}"
                             + (f"; tsconfig ({links[importer]['config']}) allows: {', '.join(links[importer]['names'])}" if importer in links else ""))
    return warns


def import_issues(plan: Plan, root: Path) -> list[str]:  # every stack's seam import warnings, each check isolated
    out: list[str] = []
    for check in (swift_import_issues, py_import_issues, ts_import_issues):
        try:
            out.extend(check(plan, root))
        except (OSError, ValueError, TypeError, AttributeError, KeyError, configparser.Error):
            continue  # one stack failing never hides another's warnings
    return out


def covers_entries(text: str) -> list[str]:  # one pass
    """Split a Covers value at , · ; outside double quotes; entries are lowercased without spaces, backticks and §."""
    out: list[str] = []
    cur: list[str] = []
    quoted = False
    if text.count('"') % 2:  # an unmatched quote is dropped, its text still splits
        i = text.rindex('"')
        text = text[:i] + text[i + 1:]
    for ch in text + ",":
        if ch == '"':
            quoted = not quoted
        elif ch in ",·;" and not quoted:
            e = "".join(cur).strip().strip("`§").strip().strip("`").lower()
            if e:
                out.append(e)
            cur = []
        else:
            cur.append(ch)
    return out


def spec_gaps(spec_text: str, plan: "Plan") -> list[str]:
    """Raw spec headings (levels 2-3) no task covers; a Covers entry naming a heading also covers every heading below it."""
    lines = spec_text.replace("\r\n", "\n").split("\n")
    flags, _ = scan_fences(lines)
    plan_l = plan.text.lower()  # a plain mention, a Covers line included, covers the heading itself, never its children
    covers = [c for t in plan.tasks for c in covers_entries(t.field_text("covers"))]

    def named(num: str | None, title: str) -> bool:  # a Covers entry equals the title or holds the number
        return any((title and c == title) or (num and (num == c or num.startswith(c + "."))) for c in covers)

    gaps: list[str] = []
    stack: list[tuple[int, bool]] = []  # stack: (level, covered-by-name)
    for ln, fenced in zip(lines, flags):
        m = None if fenced else re.match(r"^(#{1,6})\s+(.*?)\s*#*$", ln)
        if not m:
            continue
        level, raw = len(m.group(1)), m.group(2)
        while stack and stack[-1][0] >= level:  # a heading closes its level and deeper
            stack.pop()
        nm = re.match(r"^(?:§\s*)?(\d+(?:\.\d+)*)\.?(?:\s+(.*))?$", raw)
        num, title = (nm.group(1), nm.group(2) or "") if nm else (None, raw)
        title = title.strip().strip("`").lower()
        by_name = named(num, title)
        exempt = title in SPEC_SKIP or re.match(r"(?:intent|decisions|validation|acceptance|open|out of scope|out-of-scope)[ (:]", title)
        if level in (2, 3) and not exempt:
            covered = by_name or any(s[1] for s in stack) or bool(title and title in plan_l)
            if not covered and num:
                covered = bool(re.search(rf"(?:§|section\s+|sec\.\s*)\s*{re.escape(num)}\b", plan_l))
            if not covered:
                gaps.append(raw)
        stack.append((level, by_name))
    return gaps


PLATFORM_IF_RE = re.compile(r"^\s*#(?:if|elseif)\b")
PLATFORM_COND_RE = re.compile(r"\b(os|canImport|targetEnvironment)\(([^()]*)\)")
PLATFORM_BUILD_RE = re.compile(r"-destination\b|\s-sdk\s|--swift-sdk\b|--triple\b")


def _platform_conds(lines: list[str]) -> list[str]:  # os/canImport/targetEnvironment conditions on #if/#elseif lines, first-seen order
    out: list[str] = []
    for ln in lines:
        if PLATFORM_IF_RE.match(ln):
            for kind, arg in PLATFORM_COND_RE.findall(ln):
                c = f"{kind}({arg.replace(' ', '')})"
                if c not in out:
                    out.append(c)
    return out


DEST_PLATFORM_RE = re.compile(r"platform=(macOS|iOS|tvOS|watchOS|visionOS)( Simulator)?")
DEST_FLAG_RE = re.compile(r"-destination\s+(?:'([^']*)'|\"([^\"]*)\"|(\S+))")
DEST_OS = {"macOS": ("os(macOS)", "canImport(AppKit)"), "iOS": ("os(iOS)", "canImport(UIKit)"),
           "tvOS": ("os(tvOS)", "canImport(UIKit)"), "watchOS": ("os(watchOS)", "canImport(WatchKit)"),
           "visionOS": ("os(visionOS)", "os(xrOS)", "canImport(UIKit)")}


def destination_conds(destination: str) -> set[str]:  # the #if conditions an xcodebuild destination compiles (#594)
    m = DEST_PLATFORM_RE.search(destination)
    if not m:
        return set()
    if m.group(1) == "macOS" and "Mac Catalyst" in destination:
        return {"os(iOS)", "targetEnvironment(macCatalyst)", "canImport(UIKit)"}
    out = set(DEST_OS[m.group(1)])
    if m.group(2):
        out.add("targetEnvironment(simulator)")
    return out


def host_conds() -> set[str]:  # the #if conditions a plain `swift build` compiles on this host (#1563)
    if sys.platform == "darwin":
        return destination_conds("platform=macOS")
    if sys.platform.startswith("linux"):
        return {"os(Linux)", "canImport(Glibc)"}
    return set()


def _test_full_ios(root: Path | None) -> bool:  # the root's `.maxapp` `test_full` names iOS, so plain `maxapp test` builds it too (#1563)
    if root is None:
        return False
    import suite_stamp  # lazy
    try:
        return suite_stamp.test_full_ios(root) is not None
    except Exception:  # noqa: BLE001 | a missing git, an invalid .maxapp
        return False


def _command_conds(cmd: str, root: Path | None = None) -> set[str]:  # the conditions the `swift test`/`swift build`/`maxapp test` segments of CMD compile (#1563)
    out: set[str] = set()
    import testcmd  # lazy
    import ship_tool  # lazy
    tool = ship_tool.name()
    for seg in testcmd._segments(cmd)[::2]:  # unquoted separators only; the operators sit between the segments
        try:
            words = shlex.split(seg)
        except ValueError:
            words = seg.split()
        while words and re.fullmatch(r"[A-Za-z_]\w*=.*", words[0]):
            words.pop(0)
        head = [os.path.basename(w) for w in words[:2]]
        if head in (["swift", "test"], ["swift", "build"]) and not any(w.split("=", 1)[0] in ("--swift-sdk", "--triple") for w in words):
            out |= host_conds()
        elif tool is not None and head == [tool, "test"]:  # the configured ship tool's test command
            if "--ios-only" not in words:
                out |= destination_conds("platform=macOS")
            if "--ios" in words or "--ios-only" in words or _test_full_ios(root):
                out |= destination_conds("platform=iOS Simulator")
    return out


def _covered_conds(root: Path | None) -> set[str]:  # the conditions the project's test command builds
    if root is None:
        return set()
    try:
        if str(SCRIPT_DIR) not in sys.path:
            sys.path.insert(0, str(SCRIPT_DIR))
        import testcmd  # lazy
        spec = testcmd.resolve(root, ())
        dests = list(spec.get("destinations") or []) if spec else []
        for m in DEST_FLAG_RE.finditer((spec.get("command") or "") if spec else ""):
            dests.append(m.group(1) or m.group(2) or m.group(3))
        out: set[str] = set()
        out |= _command_conds((spec.get("command") or "") if spec else "", root)
        for d in dests:
            out |= destination_conds(str(d))
        return out
    except Exception:  # noqa: BLE001
        return set()


NEGATED_COND_RE = re.compile(r"!\s*(os|canImport|targetEnvironment)\(([^()]*)\)")


def platform_notes(plan: Plan, root: Path | None) -> list[str]:  # #516: code behind #if os(...) needs the other platform's build
    out: list[str] = []
    covered = _covered_conds(root)

    def open_conds(lines: list[str]) -> list[str]:  # conditions the test command does not build; a negated one is never covered
        neg = {f"{k}({a.replace(' ', '')})" for ln in lines if PLATFORM_IF_RE.match(ln) for k, a in NEGATED_COND_RE.findall(ln)}
        return [c for c in _platform_conds(lines) if c not in covered or c in neg]

    for t in plan.tasks:
        if t.status == "draft":
            continue
        conds = open_conds(t.text.splitlines())
        srcs: list[str] = []
        if root is not None and not t.repo:
            for ent in t.written_owns:
                if not ent.lower().endswith(".swift"):
                    continue
                try:
                    body = (root / ent).read_text(encoding="utf-8", errors="replace")
                except (OSError, ValueError):  # missing file, folder, bad path
                    continue
                found = open_conds(body.splitlines())
                if found:
                    srcs.append(ent)
                    conds.extend(c for c in found if c not in conds)
        if not conds:
            continue
        if t.features.get("tests") == "slow" and PLATFORM_BUILD_RE.search(t.text):
            continue
        if open_conds(t.text.splitlines()):
            srcs.append("task text")
        shown = ", ".join(conds[:3]) + (f" +{len(conds) - 3} more" if len(conds) > 3 else "")
        out.append(f"WARNING: PLATFORM: {t.id} has code behind #if {shown} ({', '.join(srcs)}); the project's test command does not build it: "
                   "put that platform's build in the task's steps or in its cmd=, joined with && (e.g. **Tests:** slow cmd=<tests> && xcodebuild build -destination 'generic/platform=iOS'), and set **Tests:** slow")
    return out


def tests_issues(plan: Plan, root: Path | None) -> list[Issue]:  # #475: a task whose verify paths the project's test command cannot run must name its own `cmd=`
    if root is None:
        return []
    out: list[Issue] = []
    for t in plan.tasks:
        cmd = None if t.status == "draft" else testcmd_task_command(t.field_text("tests"))
        if cmd and subprocess.run(["sh", "-n", "-c", cmd], capture_output=True, text=True).returncode != 0:
            out.append(Issue(f"TESTS: {t.id} cmd= is not valid shell: the whole rest of the Tests field runs in `sh`; "
                             "join steps with && and put prose in Notes", [t.id]))
    try:
        if str(SCRIPT_DIR) not in sys.path:
            sys.path.insert(0, str(SCRIPT_DIR))
        import testcmd  # lazy
        spec = testcmd.resolve(root, ())
    except Exception:  # noqa: BLE001
        return out
    if not spec:
        return out
    for t in plan.tasks:
        if t.status == "draft" or t.repo or t.features.get("tests") == "build" or testcmd.task_command(t.field_text("tests")):
            continue
        bad = testcmd.unrunnable(spec, testcmd.verify_paths(t.owns))
        if not bad:
            continue
        runner = "pytest" if spec.get("python") else (spec.get("command") or "")[:60]
        ext = Path(bad[0]).suffix.lower()
        sug = {".sh": "bash", ".bash": "bash", ".zsh": "zsh", ".bats": "bats"}.get(ext)
        suggestion = f"{sug} {bad[0]}" if sug else (spec.get("command") or "<command>")
        more = f" (+{len(bad) - 3} more)" if len(bad) > 3 else ""
        out.append(Issue(f"TESTS: {t.id} verifies with {', '.join(bad[:3])}{more}, which the project's test command ({runner}) cannot run; "
                         f"name its command on the Tests line: **Tests:** {t.features.get('tests') or 'fast'} cmd={suggestion}", [t.id]))
    return out


def declared_types(plan: Plan) -> dict[str, set[str]]:  # type name -> ids of the tasks that declare it (#805)
    out: dict[str, set[str]] = {}
    for t in plan.tasks:
        for item in t.produces:
            sig = parse_signature(item)
            if sig and sig["cls"] and sig["member"] == "__init__":
                out.setdefault(sig["cls"], set()).add(t.id)
        for item in t.consumes:  # a by-name consume names a type its producer declares
            m = re.match(rf"^([A-Z]\w*)\s+\(({TASK_ID}(?:\s*[,/]\s*{TASK_ID})*)\s*,\s*by name\b", strip_ticks(item))
            if m:
                out.setdefault(m.group(1), set()).update(re.findall(TASK_ID, m.group(2)))
    return out


def types_issues(plan: Plan, graph: dict[str, list[str]], root: Path | None) -> list[Issue]:  # #805 a Produces type declared by a task the producer does not depend on
    try:
        if str(SCRIPT_DIR) not in sys.path:
            sys.path.insert(0, str(SCRIPT_DIR))
        import wave0  # lazy (wave0 imports this module)
        stubbed = wave0.stubbed_ids(plan, root)
    except Exception:  # noqa: BLE001
        stubbed = set()
    decl, anc = declared_types(plan), ancestors(graph)
    out: list[Issue] = []
    for t in plan.tasks:
        if t.status == "draft" or t.id not in graph:
            continue
        for item in t.produces:
            sig = parse_signature(item)
            for name in (signature_types(sig) if sig else []):
                ds = sorted(decl.get(name, set()) - {t.id})
                if not ds or t.id in decl[name] or any(d in anc.get(t.id, ()) for d in ds) or any(d in stubbed and t.id not in anc.get(d, ()) for d in ds):
                    continue
                d = ds[0]
                if t.id in anc.get(d, ()):
                    msg = (f"TYPES: {t.id} Produces names {name}, which {d} declares, and {d} depends on {t.id}: "
                           f"declare {name} in {t.id} or in a task both depend on")
                else:
                    msg = (f"TYPES: {t.id} Produces names {name}, which {d} declares; {t.id} does not depend on {d} and no Wave 0 stub "
                           f"of {d} provides it: declare {name} in {t.id}, or add {d} --> {t.id}")
                if not any(str(i) == msg for i in out):
                    out.append(Issue(msg, [t.id]))
    return out


def no_command_warnings(plan: Plan, root: Path | None) -> list[str]:  # #566: no test command resolves and local tasks name no `cmd=`
    if root is None:
        return []
    try:
        if str(SCRIPT_DIR) not in sys.path:
            sys.path.insert(0, str(SCRIPT_DIR))
        import testcmd  # lazy
        if testcmd.resolve(root, ()):
            return []
    except Exception:  # noqa: BLE001
        return []
    ids = [t.id for t in plan.tasks if not (t.status == "draft" or t.repo or t.features.get("tests") == "build"
                                            or testcmd.task_command(t.field_text("tests"))) and testcmd.verify_paths(t.owns)]
    if not ids:
        return []
    shown = ", ".join(ids[:5]) + (f" +{len(ids) - 5} more" if len(ids) > 5 else "")
    return [f"WARNING: TESTS: no test command resolves for this project; {shown} name no **Tests:** cmd=, "
            'so their sl run_tests --task stops with "no test command found": run /superlite:setup (it proposes the '
            "project's test command and writes .superlite/test-cmd.json) or name each task's command: **Tests:** fast cmd=<command>"]


UI_EXT = {".tsx", ".jsx", ".vue", ".svelte", ".html", ".css", ".scss", ".storyboard", ".xib", ".xaml"}
UI_CODE_EXT = {".swift", ".kt", ".dart", ".java"}
UI_STEMS = ("View", "Views", "Screen", "Scene", "Widget", "Cell", "Sheet", "Page", "Controller")
UI_DIRS = {"views", "ui", "screens", "widgets", "components", "pages"}
REACH_HEAD_RE = re.compile(r"^##\s+running-app checks\s*$", re.I)
REACH_LINE_RE = re.compile(r"^\s*[-*]\s+(C\d+)\s*:\s*(.*)$")
REACH_ARG_RE = re.compile(r"(?:^|[\s`(])--?[A-Za-z]")
REACH_FIXTURE_RE = re.compile(r"\bfixtures?\b", re.I)
REACH_URL_RE = re.compile(r"\b[a-z][\w+.-]*://|\blocalhost\b|(?:^|[\s`(])/[\w-]")
REACH_PATH_RE = re.compile(r"\s(?:>|->|\u2192|\u00bb)\s")
REACH_PREVIEW_RE = re.compile(r"\b(?:previews?|snapshots?)\b|#Preview", re.I)


def ui_file(path: str) -> bool:  # a non-test file that draws a screen (#601)
    if str(SCRIPT_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPT_DIR))
    import testcmd  # lazy
    p = path.replace("\\", "/")
    if testcmd.is_test_path(p):
        return False
    pp = Path(p)
    suf = pp.suffix.lower()
    if suf in UI_EXT:
        return True
    if suf in UI_CODE_EXT:
        return pp.stem.endswith(UI_STEMS) or any(d.lower() in UI_DIRS for d in p.split("/")[:-1])
    return False


PREVIEW_STEP_RE = re.compile(r"\bRenderPreview\b", re.I)
PREVIEW_RENDER_RE = re.compile(r"\brender(?:s|ed|ing)?\b", re.I)
PREVIEW_WORD_RE = re.compile(r"\bpreviews?\b|#Preview\b", re.I)
PREVIEW_POINTER_RE = re.compile(r"\bchecker\b|running-app checks?", re.I)
PREVIEW_SKIP_RE = re.compile(r"^\s*\*\*(?:Owns|Also-touches):\*\*", re.I)


def preview_warnings(plan: Plan, root: Path | None) -> list[str]:  # #910: a task step renders a preview in a linked worktree run
    if root is None:
        return []
    try:
        if str(SCRIPT_DIR) not in sys.path:
            sys.path.insert(0, str(SCRIPT_DIR))
        import fleet_mcp  # lazy
        main = fleet_mcp.worktree_previews(root)
    except Exception:  # noqa: BLE001
        return []
    if main is None:
        return []
    out: list[str] = []
    for t in plan.tasks:
        if t.status == "draft":
            continue
        for i in range(t.line + 1, t.line + len(t.text.split("\n"))):
            if i >= len(plan.lines) or plan.fenced[i] or PREVIEW_SKIP_RE.match(plan.lines[i]):
                continue
            ln = plan.lines[i]
            hit = PREVIEW_STEP_RE.search(ln) or (PREVIEW_RENDER_RE.search(ln) and PREVIEW_WORD_RE.search(ln))
            if not hit or PREVIEW_POINTER_RE.search(ln):
                continue
            snip = " ".join(ln.split())
            snip = snip if len(snip) <= 60 else snip[:57] + "..."
            out.append(f'WARNING: PREVIEW: {t.id} names a preview render as a step ("{snip}"), but this run is a linked worktree: '
                       f"RenderPreview renders the workspace Xcode has open, the main checkout {main}; drop the step and list the view "
                       "under ## Running-app checks as - C<n>: <view>; reach: preview <name>; see: <what must show>, which the checker "
                       "renders into .superlite/render/")
            break
    return out


def reach_warnings(plan: Plan, root: Path | None) -> list[str]:  # #601: a Running-app check names no way in
    if not any(t.status != "draft" and any(ui_file(e) for e in t.owns) for t in plan.tasks):
        return []
    launch: dict[str, Any] = {}
    if root is not None:
        try:
            import testcmd  # lazy
            cfg, source, _ = testcmd.config_source(root)
            if cfg and source == "test-cmd.json" and isinstance(cfg.get("launch"), dict):
                launch = cfg["launch"]
        except Exception:  # noqa: BLE001
            launch = {}
    ids = re.compile(r"\b(?:" + "|".join(re.escape(t.id) for t in plan.tasks) + r")\b") if plan.tasks else None
    out: list[str] = []
    inside = False
    for i, ln in enumerate(plan.lines):
        if plan.fenced[i]:
            continue
        if re.match(r"^#{1,2}\s", ln):
            inside = bool(REACH_HEAD_RE.match(ln))
            continue
        m = REACH_LINE_RE.match(ln) if inside else None
        if not m:
            continue
        cid, parts = m.group(1), [x.strip() for x in m.group(2).split(";")]
        target = parts[0]
        reach = next((x[6:].strip() for x in parts[1:] if x.lower().startswith("reach:")), None)
        if reach is None:
            out.append(f"WARNING: REACH: {cid} has no reach: part; name how the checker reaches the state (writing-plans: Reach)")
            continue
        task = bool(ids and ids.search(reach))
        preview = bool(REACH_PREVIEW_RE.search(reach))
        way = task or any(r.search(reach) for r in (REACH_ARG_RE, REACH_FIXTURE_RE, REACH_URL_RE, REACH_PATH_RE, REACH_PREVIEW_RE))
        if not way:
            out.append(f'WARNING: REACH: {cid} reach "{reach}" names no launch argument, fixture, URL, UI path, preview or task; '
                       "name the way in, or add a task that makes the state reachable and name it (reach: -fixture empty-inbox (T4))")
        if preview or task:
            continue
        for key, val in launch.items():
            if isinstance(val, dict) and val.get("worker") is False and re.search(rf"\b{re.escape(str(key))}\b", f"{target} {reach}", re.I):
                out.append(f'WARNING: REACH: {cid} runs on {key}, which test-cmd.json "launch" marks "worker": false, and its reach names no '
                           "preview or task; reach it through a preview, or add a task that makes it reachable another way and name it")
    return out


def owns_link_warnings(plan: Plan, root: Path | None) -> list[str]:  # #596: an Owns entry that is a symlink names its target
    if root is None:
        return []
    out: list[str] = []
    real_root = os.path.realpath(root)
    for t in plan.tasks:
        if t.status == "draft":
            continue
        for ent in t.owns:
            if any(c in ent for c in "*?["):
                continue
            link = Path(root) / ent.rstrip("/")
            if not os.path.islink(link):
                continue
            real = os.path.realpath(link)
            rel = Path(os.path.relpath(real, real_root)).as_posix()
            if rel.split("/")[0] == ".." or os.path.isabs(rel):
                out.append(f"WARNING: OWNS: {t.id} owns {ent}, a symlink to {real} outside the repository; "
                           "edits through it are never committed, so own a file inside the repository")
            else:
                out.append(f"WARNING: OWNS: {t.id} owns {ent}, a symlink to {rel}; commit_task counts the target as owned, "
                           f"but name {rel} in Owns so review and lint see the file the task edits")
    return out


def subject_warnings(plan: Plan, root: Path | None) -> list[str]:  # #911: mixed per-task tracker keys, unset commit subject template fields
    try:
        import autocommit  # lazy
        tasks = [t.id for t in plan.tasks if t.status != "draft" and t.id != "T0"]
        tpl = autocommit.subject_template(str(plan.path) if plan.path else None, str(root) if root else str(plan.path.parent if plan.path else Path.cwd()))
        infos = autocommit.plan_tasks(str(plan.path)) if plan.path else None
        rt = str(root) if root else str(plan.path.parent if plan.path else Path.cwd())
        wants = {i: [n for n in autocommit.template_fields(autocommit.subject_template(str(plan.path) if plan.path else None, rt, (infos or {}).get(i))) if n not in ("tid", "title", "ticket")] for i in tasks}  # each task's own template fields
        names = ["ticket"] + list(dict.fromkeys([n for n in autocommit.template_fields(tpl) if n not in ("tid", "title", "ticket")] + [n for w in wants.values() for n in w]))
        head, tv = autocommit.field_values(str(plan.path) if plan.path else None, names)
    except Exception:
        return []

    def ids(lst: list[str]) -> str:
        return ", ".join(lst[:5]) + (f" +{len(lst) - 5} more" if len(lst) > 5 else "")

    out: list[str] = []
    if "ticket" not in head:
        has = [i for i in tasks if tv.get(i, {}).get("ticket")]
        bare = [i for i in tasks if i not in has]
        if has and bare:
            one = len(bare) == 1
            out.append(f"WARNING: TICKET: {ids(bare)} {'has' if one else 'have'} no **Ticket:** while {ids(has)} "
                       f"{'has' if len(has) == 1 else 'have'} one and the plan header has none; "
                       "give each task its key, or put one **Ticket:** in the plan header")
    for n in names[1:]:
        if n in head:
            continue
        miss = [i for i in tasks if n in wants.get(i, []) and not tv.get(i, {}).get(n)]
        if miss:
            one = len(miss) == 1
            out.append(f"WARNING: COMMIT: {ids(miss)} {'has' if one else 'have'} no **{n[0].upper() + n[1:]}:** for {{{n}}} "
                       f"in the commit subject template; {'its subject leaves' if one else 'their subjects leave'} it out "
                       "(set it on the task or in the plan header)")
    return out


def prime_warnings(plan: Plan) -> list[str]:  # #1380: Global constraints edited after build_prime wrote the prime
    try:
        import build_prime  # lazy
        stale = bool(plan.path) and build_prime.prime_stale(str(plan.path))
    except Exception:
        return []
    if not stale:
        return []
    return [f"WARNING: PRIME: Global constraints changed since build_prime wrote prime.md; run build_prime --plan {plan.path} again and tell each primed worker to re-read it (sl task Tn prints the current constraints meanwhile)"]


def pythonpath_warnings(plan: Plan, root: Path | None) -> list[str]:  # #712: owned package files commit_task cannot import by their package name
    if root is None:
        return []
    live = [t for t in plan.tasks if t.status != "draft"]
    if not any(e.endswith(".py") for t in live for e in t.owns):
        return []
    import pyroots  # lazy: keeps lint's import cost off plans without Python
    import commit_task as ct  # lazy: commit_task imports this module
    roots = pyroots.import_roots(root, str(plan.path) if plan.path else None)
    packages = {e for t in plan.tasks for e in t.owns if e.endswith("__init__.py")}
    out: list[str] = []
    for t in live:
        hits: list[tuple[str, str]] = []
        for ent in t.owns:
            if any(c in ent for c in "*?[") or not ent.endswith(".py") or not ct.is_module(ent):
                continue
            d = pyroots.owned_hint(root, ent, roots, packages)
            if d is not None:
                hits.append((ent, d))
        if not hits:
            continue
        more = f" and {len(hits) - 1} more" if len(hits) > 1 else ""
        out.append(f"WARNING: PYTHONPATH: {t.id} owns {hits[0][0]}{more}, not importable by their own package name from the repo root, "
                   f"src/ or a pythonpath root; commit_task's import check fails on them unless you {pyroots.advice(root, [d for _, d in hits])}")
    return out


INDEX_LINK_RE = re.compile(r"\]\((?:\./)?([^()#\s/]+\.md)(?:#[^()\s]*)?\)")  # a markdown link to a note in the same folder


def index_warnings(plan: Plan, root: Path | None) -> list[str]:  # #1592: a new note whose folder index the task does not own
    if root is None:
        return []
    if str(SCRIPT_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPT_DIR))
    import next_tasks  # lazy
    out: list[str] = []
    for t in plan.tasks:
        if t.status == "draft" or t.repo:
            continue
        held = list(t.owns)
        for raw in t.fields.get("also-touches", []):
            for part in split_top_level(raw):
                part = strip_ticks(part.lstrip("-* ").strip())
                held.extend(expand_braces(part) if part else [])
        by_dir: dict[str, list[str]] = {}
        for ent in t.owns:
            d, _, name = ent.rpartition("/")
            if not d or any(c in ent for c in "*?[{") or not name.lower().endswith(".md") or name in ("index.md", "README.md"):
                continue  # a root note, a glob or an index is no new note
            if (Path(root) / ent).exists():
                continue
            by_dir.setdefault(d, []).append(ent)
        for d, new in by_dir.items():
            idx = next((f"{d}/{n}" for n in ("index.md", "README.md") if (Path(root) / d / n).is_file()), None)  # index.md wins
            if idx is None or next_tasks.owns_match(idx, held):
                continue
            try:
                body = (Path(root) / idx).read_text(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                continue
            if not any((Path(root) / d / n).is_file() and f"{d}/{n}" not in new for n in INDEX_LINK_RE.findall(body)):
                continue  # the index links no sibling note, so it is no note index
            out.append(f"WARNING: INDEX: {t.id} creates {', '.join(new)} but does not own {idx}, which links the other notes in {d}/; "
                       f"a notes check reports a new note as unlinked until the index links it: add {idx} to {t.id}'s Owns")
    return out


def also_touches_warnings(plan: Plan) -> list[str]:  # #596: Also-touches entries the task owns, nobody owns, or whose owner does not depend on the task
    try:
        anc = ancestors(parse_taskgraph(plan))
    except PlanError:
        anc = {}
    live = [t for t in plan.tasks if t.status != "draft"]
    out: list[str] = []
    for t in live:
        mine = set(t.owns)
        for raw in t.fields.get("also-touches", []):
            for part in split_top_level(raw):
                part = strip_ticks(part.lstrip("-* ").strip())
                for ent in (expand_braces(part) if part else []):
                    if ent in mine:
                        out.append(f"WARNING: ALSO-TOUCHES: {t.id} lists {ent}, which it owns already; drop it from Also-touches")
                        continue
                    owners = [u.id for u in live if u is not t and ent in u.owns]
                    if not owners:
                        out.append(f"WARNING: ALSO-TOUCHES: {t.id} lists {ent}, which no task owns; put it in {t.id}'s Owns "
                                   "(Also-touches is for a file a later task owns)")
                    for u in owners:
                        if t.id not in anc.get(u, set()):
                            out.append(f"WARNING: ALSO-TOUCHES: {t.id} lists {ent}, owned by {u}, which does not depend on {t.id}; "
                                       f"Also-touches is for a file a later task owns (an edge {t.id} --> {u}), so add that edge or move the edit to {u}")
    return out


def removes_warnings(plan: Plan) -> list[str]:  # #1204: Removes entries without a producer, or whose producer the remover does not depend on
    removers = {t.id for t in plan.tasks if t.status != "draft" and t.fields.get("removes")}
    if not removers or plan.path is None:
        return []
    import pt_review  # lazy: only a plan with a Removes field needs it
    try:
        hits = pt_review.removes_hits(pt_review.parse_plan(plan.path))
    except (pt_review.ToolError, OSError, ValueError):
        return []
    try:
        anc = ancestors(parse_taskgraph(plan))
    except PlanError:
        anc = {}
    out: list[str] = []
    for remover, name, producer, found in hits:
        if remover not in removers:  # a draft task's entry
            continue
        if not found:
            where = f"{producer}'s Produces does not declare" if producer else "no other task's Produces declares"
            out.append(f"WARNING: REMOVES: {remover} lists {name}, which {where}; "
                       "name a Produces item of the task that adds it")
        for tp in found:
            if tp not in anc.get(remover, set()):
                out.append(f"WARNING: REMOVES: {remover} lists {name} from {tp}, but {remover} does not depend on {tp}; "
                           f"add the edge {tp} --> {remover} so the removal lands after it")
    return out


REVIEW_SNIPPETS_MAX = 4
REVIEW_SNIPPET_LINES = 15
REVIEW_SECTION = "key code changes"
REVIEW_HEAD_RE = re.compile(r"^##\s+(.*?)\s*#*\s*$")
REVIEW_END_RE = re.compile(r"^#{1,2}\s")


def is_review_plan(path: str | Path | None) -> bool:
    return bool(path) and Path(path).name.lower().endswith(".review.md")


def lint_review_plan(plan: Plan, spec: str | None = None) -> tuple[list[str], list[str]]:
    issues: list[str] = []
    secs: list[list[int]] = []  # [start, end) 0-based line indexes
    for i, ln in enumerate(plan.lines):
        if plan.fenced[i]:
            continue
        if secs and secs[-1][1] < 0 and REVIEW_END_RE.match(ln):
            secs[-1][1] = i
        m = REVIEW_HEAD_RE.match(ln)
        if m and heading_phrase(m.group(1)) == REVIEW_SECTION:
            secs.append([i, -1])
    for s in secs:
        if s[1] < 0:
            s[1] = len(plan.lines)
    if len(secs) > 1:
        at = ", ".join(str(s[0] + 1) for s in secs)
        issues.append(f"REVIEW: ## Key code changes appears {len(secs)} times (lines {at}); keep one section")
    per_sec = [0] * len(secs)
    snippets: list[Any] = []
    outside: list[Any] = []
    for b in plan.blocks:
        if len(b.content) == b.end - b.start:  # unterminated
            issues.append(f"REVIEW: code fence at line {b.start + 1} is never closed")
            continue
        if (b.info.split() or [""])[0].lower() == "mermaid":
            continue
        k = next((j for j, s in enumerate(secs) if s[0] < b.start < s[1]), -1)
        if k < 0:
            outside.append(b)
        else:
            per_sec[k] += 1
            snippets.append(b)
    for s, n in zip(secs, per_sec):
        if n == 0:
            issues.append(f"REVIEW: ## Key code changes (line {s[0] + 1}) holds no snippet; add 1 to 4 fenced snippets or drop the section")
    if len(snippets) > REVIEW_SNIPPETS_MAX:
        at = ", ".join(str(b.start + 1) for b in snippets)
        issues.append(f"REVIEW: ## Key code changes holds {len(snippets)} snippets; the cap is {REVIEW_SNIPPETS_MAX} (snippets at lines {at})")
    for b in snippets:
        if len(b.content) > REVIEW_SNIPPET_LINES:
            issues.append(f"REVIEW: snippet at line {b.start + 1} in ## Key code changes has {len(b.content)} lines; the cap is {REVIEW_SNIPPET_LINES}")
    for b in outside:
        issues.append(f"REVIEW: code block at line {b.start + 1} is outside ## Key code changes; a review plan holds code only there")
    coverage = load_coverage()
    sp = Path(spec) if spec else None
    off = False
    try:
        off = bool(sp and sp.is_file() and coverage.coverage_off(sp.read_text(encoding="utf-8-sig")))  # a spec's **Coverage:** off switches the check off
    except (OSError, ValueError) as e:  # an unreadable or non-UTF-8 spec is a diagnostic, not a traceback; UnicodeDecodeError is a ValueError
        issues.append(f"REVIEW: spec not readable: {sp} ({type(e).__name__})")
        off = True  # the coverage check needs the spec's switch, so it is skipped
    if not off:
        try:
            croot = stable_root(str(plan.path)) if plan.path else None
        except (OSError, ValueError):
            croot = None
        issues.extend(coverage.check(plan.text, None, croot)[0])  # check reads the plan's own off switch; the one-page form has no Coverage section, so its note is dropped
    return issues, []


def lint_plan(plan: Plan, args: argparse.Namespace) -> tuple[list[str], list[str]]:
    issues: list[str] = []
    warnings: list[str] = []
    ids = [t.id for t in plan.tasks]
    for tid in sorted({i for i in ids if ids.count(i) > 1}, key=nkey):  # ids.count per distinct id; hotspot
        issues.append(Issue(f"duplicate task heading {tid}", [tid]))
    if not plan.tasks:
        issues.append(Issue("no task headings (### T1 ..., ### S1 ...: 1-3 capital letters and a number) found", scope="plan"))

    # placeholders (outside code fences and draft task blocks)
    draft_lines: set[int] = set()
    for t in plan.tasks:
        if t.status == "draft":
            draft_lines.update(range(t.line, t.line + t.text.count("\n") + 1))
    for i, ln in enumerate(plan.lines):
        if plan.fenced[i] or i in draft_lines:
            continue
        bare = re.sub(r"`[^`\n]*`", "", ln)  # text inside backticks is quoted, not a placeholder
        for pat, label in PLACEHOLDERS:
            if re.search(pat, bare, re.I):
                owner = [t.id for t in plan.tasks if t.line <= i + 1 <= t.line + t.text.count("\n") + 1]
                issues.append(Issue(f"placeholder {label} at line {i + 1}", owner, "task" if owner else "plan"))

    if plan.path:  # a plan built from text has no project to measure against (#1086)
        import fleet_io  # noqa: E402 | lazy
        oroot = stable_root(str(plan.path))
        import backlog_brief  # noqa: E402 | lazy: it imports this module
        import fleet  # noqa: E402 | lazy
        import wave0  # noqa: E402 | lazy: it imports this module
        try:
            sent = dispatched_tasks(oroot / ".superlite")  # a dispatched task's text cannot change, so its paths are not the plan's to fix (#1562)
        except (OSError, ValueError):
            sent = set()
        frozen_lines = {i for t in plan.tasks if t.id in sent for i in range(t.line, t.line + t.text.count("\n") + 1)}  # Task.line is the 0-based heading index
        in_block = {i for t in plan.tasks for i in range(t.line, t.line + t.text.count("\n") + 1)}
        fenced_text = {ln.rstrip() for i, ln in enumerate(plan.lines) if plan.fenced[i]}
        gc = "\n".join(ln for ln in wave0.constraint_lines(plan) if ln in fenced_text)  # only a fenced constraint line carries a shared path
        gc_locks = backlog_brief.lock_args(gc)
        gc_toks = {m.rstrip("./") for m in fleet.OUT_TOKEN.findall(gc)}  # the paths the Global constraints name
        seen: set[str] = set()
        for i, ln in enumerate(plan.lines):
            if plan.fenced[i] or i in frozen_lines:
                continue
            for tok in fleet_io.brief_outside(ln, oroot, oroot / ".superlite"):
                if i in in_block and tok.rstrip("./") in gc_toks and backlog_brief.is_shared_path(tok.rstrip("./"), os.path.normpath(os.path.expanduser(tok.rstrip("./"))), gc_locks):
                    continue  # a shared lock path the Global constraints carry stays as written (#1279, #1562)
                if tok not in seen:
                    seen.add(tok)
                    warnings.append(f"WARNING: OUTSIDE: line {i + 1} names a path outside the project: {tok}; plan text reaches worker briefs (Global constraints, the review packet) and the #1015 check refuses it there: copy the file into {oroot / '.superlite'}/briefs/ and name the copy, or drop the path (#1086)")

    for t in plan.tasks:
        if not t.has_features and t.stated_time is None:
            warnings.append(f"WARNING: {t.id} has no features (Components, LOC owned, Tests) and no Est. time; "
                            "the predictor will use defaults")

    # Owns present, parallel tasks do not share files
    graph = None
    try:
        graph = parse_taskgraph(plan)
    except PlanError as exc:
        issues.append(Issue(f"taskgraph: {exc}", scope="plan"))
    reserved: set[str] = set()  # the build report pair `sl finish` writes next to the plan
    if plan.path:
        try:
            import report  # lazy
            root = stable_root(str(plan.path))
            reserved = {p.relative_to(root).as_posix() for p in report.stored_paths(str(plan.path))}
        except Exception:  # plan outside the root or no state dir: nothing reserved
            reserved = set()
    for t in plan.tasks:
        if not t.written_owns:
            issues.append(Issue(f"{t.id}: no **Owns:** line", [t.id]))
            continue
        folder = ""  # folder of the last path entry before a bare name
        prev = ""  # last path entry as written
        for raw in t.fields.get("owns", []):
            for part in split_top_level(raw):
                ent = strip_ticks(re.sub(r"\s+\([^)]*\)\s*$", "", strip_ticks(re.sub(r"^[-*]\s+", "", part.strip()))).strip())  # drop a trailing (note), then the ticks around the path
                if not t.repo and ent.removeprefix("./") in reserved:
                    issues.append(Issue(f"{t.id}: Owns `{ent}` is the build report `sl finish` writes; give the task's own report another name (e.g. `<stem>.report.md`)", [t.id]))
                if not ent or re.search(r"[*?\[{]", ent):  # globs and braces are not bare names
                    continue
                if "/" in ent:
                    prev = ent
                    folder = ent.rsplit("/", 1)[0] if not ent.endswith("/") else ""
                elif folder and not (plan.path and ((repo_root(str(plan.path), t.repo["root"]) if t.repo else stable_root(str(plan.path))) / ent).exists()):  # existing root file is fine
                    issues.append(Issue(f"{t.id}: Owns entry `{ent}` has no folder (after `{prev}`); write the full path (`{folder}/{ent}`) or list root-level files before paths", [t.id]))
    if graph:
        anc = ancestors(graph)
        for a_i, a in enumerate(plan.tasks):
            for b in plan.tasks[a_i + 1:]:  # iterations; n^2 pairs total
                if a.id in graph and b.id in graph and a.id not in anc[b.id] and b.id not in anc[a.id]:
                    shared = sorted({o for r, o in {(_repo_key(plan, a), o) for o in a.written_owns} & {(_repo_key(plan, b), o) for o in b.written_owns}})  # re-parses owns per pair; hotspot
                    if shared:
                        issues.append(Issue(f"{a.id} and {b.id} can run in parallel but both own {', '.join(shared)}", [a.id, b.id]))

    issues.extend(repo_issues(plan))

    # Consumes / Produces consistency
    produced: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for t in plan.tasks:
        for item in t.produces:
            sig = parse_signature(item)
            if sig:
                produced.setdefault(sig_key(sig), []).append((t.id, sig))
    for t in plan.tasks:
        for item in t.consumes:
            sig = parse_signature(item)
            if not sig:
                continue
            ref = re.search(REF_TAIL, strip_ticks(item))
            refs = re.findall(TASK_ID, ref.group(1)) if ref else []
            cands = produced.get(sig_key(sig), [])
            if refs:
                cands = [c for c in cands if c[0] in refs]
            if not cands:
                where = f" from {'/'.join(refs)}" if refs else ""
                issues.append(Issue(f"{t.id} consumes {sig['name']}{where}, but no Produces line defines it; name it on a task's "
                                    "Produces line, mark code that exists before the run (existing), or drop the entry", [t.id]))
                continue
            ok = False
            for pid, psig in cands:
                same_params = param_names(psig["args"]) == param_names(sig["args"])
                same_ret = not (psig["ret"] and sig["ret"]) or re.sub(r"\s+", "", psig["ret"]) == re.sub(r"\s+", "", sig["ret"])
                if same_params and same_ret:
                    ok = True
                    break
            if not ok:
                pid, psig = cands[0]
                issues.append(Issue(f"{t.id} consumes {sig_line(sig)} but {pid} produces {sig_line(psig)}", [t.id]))

    try:  # a SwiftPM import gap is a warning, never an issue; a parser miss must not block a task (#388)
        if plan.path:
            warnings.extend(import_issues(plan, stable_root(str(plan.path))))
    except (OSError, ValueError):
        pass
    try:  # #516 Swift code behind #if os(...) needs a second platform build
        warnings.extend(platform_notes(plan, stable_root(str(plan.path)) if plan.path else None))
    except (OSError, ValueError):
        pass
    try:  # #493 another open run owns the same files
        if plan.path:
            warnings.extend(cross_run_warnings(plan))
    except Exception:  # warn only
        pass
    try:  # #475 a task whose tests the project's runner cannot run names its command
        issues.extend(tests_issues(plan, stable_root(str(plan.path)) if plan.path else None))
    except (OSError, ValueError):
        pass
    try:  # #805 a Produces type declared by a task the producer does not depend on
        if graph:
            issues.extend(types_issues(plan, graph, stable_root(str(plan.path)) if plan.path else None))
    except (OSError, ValueError):
        pass
    try:  # #566 no test command at all: one warning naming setup
        warnings.extend(no_command_warnings(plan, stable_root(str(plan.path)) if plan.path else None))
    except (OSError, ValueError):
        pass
    try:  # #601/#596 Running-app checks without a way in, symlinked Owns, Also-touches entries
        root_ = stable_root(str(plan.path)) if plan.path else None
        warnings.extend(reach_warnings(plan, root_))
        warnings.extend(preview_warnings(plan, root_))
        warnings.extend(owns_link_warnings(plan, root_))
        warnings.extend(pythonpath_warnings(plan, root_))
        warnings.extend(also_touches_warnings(plan))
        warnings.extend(index_warnings(plan, root_))
        if graph is not None:
            warnings.extend(lockfile_warnings(plan, graph))
        warnings.extend(removes_warnings(plan))
        warnings.extend(subject_warnings(plan, root_))
        warnings.extend(prime_warnings(plan))
    except (OSError, ValueError):
        pass
    import shape  # lazy: shape imports this module
    try:
        frozen = dispatched_tasks(stable_root(str(plan.path)) / ".superlite") if plan.path else set()
    except (OSError, ValueError):
        frozen = set()
    issues.extend(shape.example_issues(plan, frozen))  # a consumer of structured data without examples is a fix task
    issues.extend(probe_issues(plan))  # a `call=` entry the probes cannot call is a fix task (#177)
    warnings.extend(run_entry_warnings(plan))  # a `run=` entry with an effect word (#711)
    warnings.extend(shape.split_notes(plan))

    # diagrams
    for b in plan.mermaid_blocks():
        err = check_diagram(b)
        if err:
            issues.append(Issue(f"mermaid block at line {b.start + 1}: {err}", scope="plan"))

    # size caps
    max_chars = getattr(args, "max_chars", None) or plan.header_max_chars() or DEFAULT_MAX_CHARS  # flag, then header
    if len(plan.text) > max_chars:  # advice only: real plans run past it
        warnings.append(f"NOTE: plan is {len(plan.text)} chars, over the {max_chars} cap; move spec excerpts out "
                        "or set **Max chars:** N in the header")
    predict = _predict()
    models = predict.load_models(getattr(args, "models", None))
    coef = predict.load_coef(getattr(args, "coef", None))
    for t in plan.tasks:
        c, src = effective_context(t, models, coef, bool(getattr(args, "stated", False)))
        if c is not None and c > CTX_CEILING:
            what = "Est. context" if src == "stated" else "predicted context"
            issues.append(Issue(f"{t.id}: {what} {c // 1000}k is over the {CTX_CEILING // 1000}k ceiling; split it", [t.id]))
        if src == "predicted" and t.stated_context and c is not None:
            if abs(t.stated_context - c) / c > 0.25:
                warnings.append(f"NOTE: {t.id} states Est. context {t.stated_context // 1000}k but the predictor "
                                f"says {c // 1000}k (over 25% apart); the predicted value is used")

    # size band (predicted minutes), CHAIN and the time-target warning
    low_min, high_min = size_band(coef, args)
    miss: str | None = None
    rep: dict[str, Any] = {}  # the schedule report, set once the plan has times
    if graph is not None and not find_cycle(graph):  # redundant, parse_taskgraph already checked
        ex: dict[str, float] = {}
        why: dict[str, list[str]] = {}
        try:
            times, _ = effective_times(plan, graph, args, extra=ex, parts=why)  # recomputed in schedule_report
        except PlanError as exc:
            issues.append(Issue(str(exc), scope="plan"))
            times = None
        if times is not None:
            for t in sorted(times, key=nkey):
                band = times[t] - ex.get(t, 0.0)  # suite, review and slow-test minutes do not shrink by splitting (#787, #1121)
                if band > high_min + 1e-9:
                    issues.append(Issue(f"SIZE: {t} predicted {band:.1f} min > {high_min:g} max; split it along its components", [t]))
                elif band < low_min - 1e-9 and t in plan.by_id:
                    warnings.append(f"NOTE: {t} predicted {band:.1f} min < {low_min:g}; consider merging with a related task")
                if ex.get(t, 0.0) >= 1.0 - 1e-9:
                    warnings.append(f"NOTE: {t} predicted {times[t]:.1f} min, {ex[t]:.1f} of it outside the size band ({', '.join(why.get(t, []))}); splitting does not shrink it")
            rep = schedule_report(plan, args)  # re-parses graph and times
            cp, ctimes = rep["critical_path"], [rep["times"][t] for t in rep["critical_path"]]  # draft tasks are not in rep
            work = sum(rep["times"].values())  # total predicted work
            base = max(max(rep["times"].values(), default=0.0), work / max(1, rep["peak_width"]))  # longest task or work / width
            rulings_all = active_rulings(plan)  # the plan's and the run folder's progress.md standalone ruling lines
            if len(cp) >= 3 and ctimes and sum(ctimes) > 2.5 * base + 1e-9:
                cid = shape.chain_id(cp, ctimes)  # short hash of the chain's tasks and minutes
                rulings = [m.groups() for m in (re.match(r"sequential\s*\[(chain-[0-9a-f]+)\]\s*-\s*(.*)$", r, re.I) for r in rulings_all) if m]
                hit = [r for r in rulings if r[0].lower() == cid]  # a ruling counts only if it carries the id lint printed
                if hit:
                    warnings.append(f"NOTE: accepted Ruling: sequential [{cid}] chain {' -> '.join(cp)} {sum(ctimes):.1f} min "
                                    f"vs baseline {base:.1f} min (costs {sum(ctimes) - base:.1f} min): {hit[0][1].strip()}")
                else:
                    ignored = " (a Ruling: sequential without this id was ignored)" if any(re.match(r"sequential\b", r, re.I) for r in rulings_all) else ""
                    issues.append(Issue(f"CHAIN [{cid}]: critical path {' -> '.join(cp)} is {sum(ctimes):.1f} min, over 2.5x "
                                        f"max(longest task, work / peak width) = {base:.1f} min{ignored}; give producers e.g. examples and "
                                        f"run prune, or add Ruling: sequential [{cid}] - <why> to the plan or .superlite/progress.md", cp, "plan", chain=True))
            warnings.extend(shape.edge_notes(plan, rep["graph"], rep))  # EDGE: removable edges, with the path after each; rep["graph"] has no draft tasks
            if rep["target_min"] is not None and not rep["target_met"]:
                miss = (f"MISSED TARGET: predicted {rep['total_min']:.1f} min vs target {rep['target_min']:.1f} min "
                        f"— critical path {' → '.join(rep['critical_path'])} "
                        f"(build {rep['build_min']:.1f} + tail {rep['tail_min']:.1f} "
                        f"+ final review {rep['final_review_min']:.1f} min; the gantt draws the build only)")
    if miss:
        acc = [(float(m[1]), m[2]) for m in (ACCEPT_TARGET_RE.match(r) for r in active_rulings(plan)) if m]
        total_min = round(rep["total_min"], 1)
        ok = sorted(a for a in acc if total_min <= a[0] + 1e-9)
        if ok:
            miss = (f"NOTE: accepted Ruling: accept predicted {ok[0][0]:g} min: predicted {rep['total_min']:.1f} min "
                    f"vs target {rep['target_min']:.1f} min: {ok[0][1]}")
        elif acc:
            miss += f" (a Ruling: accept predicted {max(a[0] for a in acc):g} min was ignored: the prediction is above it)"
        warnings.append(miss)

    # Model: opus only on design tasks, never fable (D9)
    for t in plan.tasks:
        if t.status == "draft":
            continue
        model = t.explicit_features.get("model") or ""
        if model == "fable":
            issues.append(Issue(f"OPUS-TASK: {t.id} uses Model: fable; Fable cost 4.2x Sonnet on replayed tasks and passed no more "
                                "hidden tests, implementer-models 2026-12-08", [t.id]))
        elif model == "opus" and t.explicit_features.get("kind") == "mechanical":
            issues.append(Issue(f"OPUS-TASK: {t.id} uses Model: opus but is Kind: mechanical; a mechanical task runs on haiku or sonnet",
                                [t.id]))

    # Kind / Model: haiku is for mechanical tasks only (approved tasks only)
    focus = review_focus_cases(plan)
    for t in plan.tasks:
        if t.status == "draft":
            continue
        feats = t.explicit_features
        kind = feats.get("kind", "design")
        if re.search(r"\bhaiku\b", feats.get("model") or "", re.I) and kind != "mechanical":
            issues.append(Issue(f"KIND: {t.id} uses Model: haiku but is not Kind: mechanical", [t.id]))
        if kind == "mechanical":
            mech_why = not_mechanical_reasons(t, focus)
            if mech_why:
                issues.append(Issue(f"KIND: {t.id} is not mechanical: {'; '.join(mech_why)}", [t.id]))

    try:
        proot = stable_root(str(plan.path)) if plan.path else None
    except (OSError, ValueError):
        proot = None
    issues.extend(pin_lint(plan, proot))

    # SPEC coverage
    spec_off = False
    if getattr(args, "spec", None):
        sp = Path(args.spec)
        if not sp.is_file():
            issues.append(Issue(f"spec not found: {args.spec}", scope="plan"))
        else:
            stext = sp.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
            coverage = load_coverage()
            spec_off = coverage.coverage_off(plan.text) or coverage.coverage_off(stext)  # plan or spec may switch it off
            if not spec_off:
                for raw in spec_gaps(stext, plan):  # heading stack and Covers entries live in spec_gaps
                    issues.append(Issue(f"SPEC section {raw!r} has no task", scope="plan"))
    if not spec_off:
        coverage = load_coverage()
        try:
            croot = stable_root(str(plan.path)) if plan.path else None
        except (OSError, ValueError):
            croot = None
        cissues, cnotes = coverage.check(plan.text, set(ids), croot)
        issues.extend(Issue(m, scope="plan") for m in cissues)
        warnings.extend(cnotes)
    return issues, warnings


def sig_line(sig: dict[str, Any]) -> str:
    return f"{sig['name']}({sig['args']})" + (f" -> {sig['ret']}" if sig["ret"] else "")


def sig_text(item: str) -> str:
    sig = parse_signature(item)
    if not sig:
        return re.sub(r"\s+", " ", strip_ticks(item)).strip()
    return sig_line(sig)


def task_interface(task: Task) -> dict[str, Any]:
    return {"consumes": [sig_text(i) for i in task.consumes], "produces": [sig_text(i) for i in task.produces]}


def stable_partition(plan: Plan, issues: list[str], warnings: list[str]) -> tuple[list[str], list[dict[str, Any]], list[str]]:
    """STABLE: no task-scoped issue of its own, no edge to an unstable task, not on a flagged CHAIN.
    Issues carry their subject tasks (Issue.tasks); plan-scoped ones never block a stable task."""
    ids = [t.id for t in plan.tasks]
    reasons: dict[str, list[str]] = {i: [] for i in ids}
    plan_issues: list[str] = []
    for iss in list(issues) + [w for w in warnings if w.startswith("MISSED TARGET")]:
        scope = getattr(iss, "scope", "plan")
        subj = [x for x in getattr(iss, "tasks", ()) if x in reasons]
        if scope == "plan" or not subj:
            plan_issues.append(str(iss))
        if getattr(iss, "chain", False):
            for x in subj:
                reasons[x].append("on flagged CHAIN")
        elif scope == "task":
            for x in subj:
                reasons[x].append(str(iss))
    try:
        graph = parse_taskgraph(plan)
    except PlanError:
        graph = {}
    unstable = {t for t in ids if reasons[t]}
    changed = True
    while changed:
        changed = False
        for t in ids:
            if t not in unstable and any(d in unstable for d in graph.get(t, [])):
                unstable.add(t)
                changed = True
    for t in ids:
        bad = [d for d in graph.get(t, []) if d in unstable]
        if bad:
            reasons[t].append("depends on unstable " + ", ".join(bad))
    stable = [t for t in ids if not reasons[t]]
    fix = [{"task": t, "reasons": reasons[t]} for t in ids if reasons[t]]
    return stable, fix, plan_issues


def wave0_off(plan_path: str | Path) -> bool:  # the plan header says `**Wave0:** none`
    try:
        return Plan.load(str(plan_path)).header_wave0_off()
    except (OSError, ValueError):
        return False


def cross_run_warnings(plan: Plan) -> list[str]:  # #493: tasks whose Owns share a file with another open superlite run of the repository
    import worktree
    root = stable_root(str(plan.path))
    out: list[str] = []
    for run in worktree.open_runs(root, here=root):
        hits: dict[str, list[str]] = {}  # shared entry -> task ids in plan order
        for t in plan.tasks:
            for f in worktree.overlaps(t.owns, run["files"]):
                hits.setdefault(f, []).append(t.id)
        if hits:
            shared = [f"{f} ({', '.join(ids)})" for f, ids in sorted(hits.items())]
            out.append("WARNING: " + worktree.overlap_line(run, shared))
    return out


ACCEPT_TARGET_RE = re.compile(r"^accept\s+predicted\s+~?(\d+(?:\.\d+)?)\s*min\b\s*-\s*(\S.*?)\s*$", re.I)  # a ruling's text: `accept predicted [~]N min - <why>`
RULING_LINE_RE = re.compile(r"^\s*(?:[-*]\s+)?(?:\*\*)?Ruling:(?:\*\*)?\s*(.*?)\s*$", re.I)  # a standalone ruling line


def active_rulings(plan: Plan) -> list[str]:  # the text after `Ruling:` of each standalone, not superseded ruling line: plan lines outside fences, then the run folder's progress.md (#1567)
    lines = [ln for i, ln in enumerate(plan.lines) if not plan.fenced[i]]
    if plan.path is not None:
        try:
            lines += (stable_root(str(plan.path)) / ".superlite" / "progress.md").read_text(encoding="utf-8").splitlines()
        except (OSError, ValueError, UnicodeDecodeError):
            pass
    found = [RULING_LINE_RE.match(ln) for ln in lines if "(superseded)" not in ln]
    return [m.group(1) for m in found if m]


def stable_root(plan_path: str) -> Path:  # directory that holds .superlite/: the plan's git toplevel (state.plan_dir)
    import state
    return state.plan_dir(plan_path).parent


def repo_root(plan_path: str, written: str) -> Path:  # the external repository root a task names, resolved
    p = Path(os.path.expanduser(written))
    return (p if p.is_absolute() else stable_root(plan_path) / p).resolve()


def _repo_key(plan: Plan, t: Task) -> str:  # the resolved external root of a task, "" for a local one
    if not t.repo:
        return ""
    try:
        return str(repo_root(str(plan.path), t.repo["root"])) if plan.path else str(t.repo["root"])
    except (OSError, ValueError):
        return str(t.repo["root"])


def repo_issues(plan: Plan) -> list[Issue]:  # lint the **Repo:** fields of every task
    out: list[Issue] = []
    if str(SCRIPT_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPT_DIR))
    import ship_tool  # lazy
    for t in plan.tasks:
        repo = t.repo
        if repo is None:
            if t.fields.get("repo test") or t.fields.get("repo ship"):
                out.append(Issue(f"{t.id}: **Repo test:** or **Repo ship:** without a **Repo:** line (the other repository's root)", [t.id]))
            continue
        if not repo["root"]:
            out.append(Issue(f"{t.id}: **Repo:** line is empty; name the other repository's root", [t.id]))
            continue
        if not repo["test"]:
            out.append(Issue(f"{t.id}: external repo task has no **Repo test:** line (the test command run in its tree)", [t.id]))
        if not repo["ship"]:
            out.append(Issue(f"{t.id}: external repo task has no **Repo ship:** line (the commit/ship step, e.g. {ship_tool.name() or 'the ship tool'} ship -C {{tree}})", [t.id]))
        elif "{tree}" not in repo["ship"] and "{root}" not in repo["ship"]:
            out.append(Issue(f"{t.id}: **Repo ship:** names neither {{tree}} nor {{root}}; it would run in the coordinator's checkout", [t.id]))
        if not plan.path:
            continue
        try:
            root = repo_root(str(plan.path), repo["root"])
            here = stable_root(str(plan.path)).resolve()
        except (OSError, ValueError):
            continue
        if not root.is_dir():
            out.append(Issue(f"{t.id}: **Repo:** {repo['root']} is not a folder ({root})", [t.id]))
        elif not (root / ".git").exists():
            out.append(Issue(f"{t.id}: **Repo:** {repo['root']} is not a git checkout ({root})", [t.id]))
        elif root == here:
            out.append(Issue(f"{t.id}: **Repo:** {repo['root']} is this repository; drop the Repo lines", [t.id]))
    return out


def external_brief(plan_path: str | None, task: Task, sl: str = "sl") -> list[str]:  # the worker text of an external task, [] for a local one
    repo = task.repo
    if not repo:
        return []
    root = str(repo_root(plan_path, repo["root"])) if plan_path else repo["root"]
    plan = shlex.quote(plan_path) if plan_path else "$PLAN"
    return [
        "## External repository",
        f"This task changes another repository: {root} (**Repo:** {repo['root']}). Owns paths are relative to its tree.",
        f"1. Tree: `{sl} plan_tools external {task.id} --plan {plan}` makes or reuses the task's worktree of that repository and prints `tree: <path>`; edit only there.",
        f"2. Verify: `{sl} plan_tools external {task.id} --plan {plan} --test` runs `{repo['test']}` in the tree; not run_tests.",
        "3. Do not commit or ship: the coordinator runs `--commit`, the **Repo ship:** step and `--done`.",
    ]


def _git(root: str | Path, *args: object) -> subprocess.CompletedProcess[str]:  # run git in a folder, never raising on a failed exit
    return subprocess.run(["git", "-C", str(root), *map(str, args)], capture_output=True, text=True, encoding="utf-8", errors="replace")


def _ext_task(plan_path: str, tid: str) -> tuple[Plan, Task]:  # the plan and its external task, or PlanError
    plan = Plan.load(plan_path)
    task = plan.by_id.get(tid)
    if task is None:
        raise PlanError(f"unknown task {tid}")
    if not task.repo:
        raise PlanError(f"{tid} is not an external repo task (no **Repo:** line); use commit_task")
    return plan, task


def _ext_paths(plan_path: str, task: Task) -> tuple[Path, Path, Path, str]:  # root, tree, record file, branch
    import state
    assert task.repo is not None  # _ext_task only returns tasks with a **Repo:** line
    root = repo_root(plan_path, task.repo["root"])
    repos = state.plan_dir(plan_path) / "repos"
    stem = re.sub(r"^\d{4}-\d{2}-\d{2}-", "", Path(plan_path).stem)
    return root, repos / task.id, repos / f"{task.id}.json", f"superlite/{stem}-{task.id.lower()}"


def _ext_expand(text: str, root: Path, tree: Path) -> str:
    def sub(m: re.Match[str]) -> str:  # a path is shell-quoted unless the command already wraps the placeholder in quotes
        before, after = text[:m.start()][-1:], text[m.end():][:1]
        val = str(tree if m.group(0) == "{tree}" else root)
        return val if before in "'\"" and before and before == after else shlex.quote(val)
    return re.sub(r"\{tree\}|\{root\}", sub, text)


def _ext_record(rec_path: Path) -> dict[str, Any]:  # the saved tree record, {} when absent
    try:
        return json.loads(rec_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def ensure_tree(plan_path: str, task: Task) -> dict[str, Any]:  # make or reuse the task's worktree of the external repository
    root, tree, rec_path, branch = _ext_paths(plan_path, task)
    assert task.repo is not None  # _ext_paths just read it
    if not (root / ".git").exists():
        raise PlanError(f"{task.id}: **Repo:** {task.repo['root']} is not a git checkout ({root})")
    rec = _ext_record(rec_path)
    if (tree / ".git").exists():
        return {"root": str(root), "tree": str(tree), "branch": branch, "base": rec.get("base") or _git(root, "rev-parse", "HEAD").stdout.strip(), **{k: v for k, v in rec.items() if k == "sha"}}
    if tree.exists() and any(tree.iterdir()):
        raise PlanError(f"{task.id}: {tree} exists but is no worktree; remove it")
    tree.parent.mkdir(parents=True, exist_ok=True)
    _git(root, "worktree", "prune")  # a deleted tree stays registered and blocks worktree add
    head = _git(root, "rev-parse", "HEAD").stdout.strip()
    if _git(root, "show-ref", "--verify", "--quiet", f"refs/heads/{branch}").returncode == 0:
        cp = _git(root, "worktree", "add", tree, branch)
    else:
        cp = _git(root, "worktree", "add", "-b", branch, tree, head)
    if cp.returncode != 0:
        raise PlanError(f"{task.id}: git worktree add failed: {(cp.stderr.strip().splitlines() or [''])[0]}")
    info = {"root": str(root), "tree": str(tree), "branch": branch, "base": rec.get("base") or head}
    rec_path.write_text(json.dumps({**rec, **info}, indent=1) + "\n", encoding="utf-8")
    return info


def _ext_test(task: Task, info: dict[str, Any], timeout: float) -> int:  # run the task's test command in its tree
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_FLEET_")}
    assert task.repo is not None  # callers pass an external-repo task
    cmd = _ext_expand(task.repo["test"], Path(info["root"]), Path(info["tree"]))
    posix = os.name == "posix"
    proc = subprocess.Popen(cmd, shell=True, cwd=info["tree"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", start_new_session=posix)  # own process group so a timeout reaches children
    try:
        out, _ = proc.communicate(timeout=timeout)
        code, verdict = proc.returncode, "PASS" if proc.returncode == 0 else f"FAIL (exit {proc.returncode})"
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL) if posix else proc.kill()
        except OSError:
            pass
        try:
            out, _ = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:  # a child escaped the group and holds the pipe
            out = ""
        code, verdict = 1, f"FAIL (timeout after {timeout:g}s)"
    out = out or ""
    for ln in out.splitlines()[-40:]:
        print(ln)
    print(f"external {task.id} test: {verdict}")
    return 0 if code == 0 else 1


def _ext_commit(plan_path: str, task: Task, info: dict[str, Any], rec_path: Path) -> int:  # commit the Owns files of the tree
    import next_tasks
    tree = Path(info["tree"])
    if not (tree / ".git").exists():
        raise PlanError(f"{task.id}: no tree at {tree}; run plan_tools external {task.id} --plan {shlex.quote(plan_path)} first")
    _git(tree, "add", "-A")
    staged = [f for f in _git(tree, "diff", "--cached", "--name-only", "-z").stdout.split("\0") if f]  # -z: no quoting of non-ASCII paths
    owns = task.written_owns
    outside = [f for f in staged if not next_tasks.owns_match(f, owns)]
    for f in outside:
        _git(tree, "reset", "-q", "--", f":(literal){f}")
    if outside:
        print(f"left uncommitted (outside Owns): {', '.join(outside)}", file=sys.stderr)
    if len(outside) < len(staged):
        import autocommit  # lazy
        import state  # lazy
        run_root = state.git_root(plan_path)  # the run's own checkout, not the external tree
        trailers = autocommit.stored_trailers(run_root) if run_root is not None else []  # the run's stored attribution lines (#1218)
        cp = _git(tree, "commit", "-q", "-m", f"{task.title} ({task.id})", *(["-m", "\n".join(trailers)] if trailers else []))
        if cp.returncode != 0:
            raise PlanError(f"{task.id}: git commit failed: {(cp.stderr.strip() or cp.stdout.strip()).splitlines()[0] if (cp.stderr.strip() or cp.stdout.strip()) else ''}")
    elif _git(tree, "rev-parse", "HEAD").stdout.strip() == info["base"]:
        print(f"nothing to commit for {task.id}", file=sys.stderr)
        return 1
    sha = _git(tree, "rev-parse", "HEAD").stdout.strip()
    rec_path.write_text(json.dumps({**_ext_record(rec_path), **info, "sha": sha}, indent=1) + "\n", encoding="utf-8")
    print(f"{task.id} {sha[:10]}")
    assert task.repo is not None  # callers pass an external-repo task
    print(f"ship: {_ext_expand(task.repo['ship'], Path(info['root']), tree)}")
    print(f"then: plan_tools external {task.id} --plan {shlex.quote(plan_path)} --done")
    return 0


def _ext_done(args: argparse.Namespace, plan_path: str, task: Task, rec: dict[str, Any], root: Path) -> int:  # record the task in the ledger once
    import commit_task
    import state
    sha = args.sha or rec.get("sha")
    if not sha:
        raise PlanError(f"{task.id}: no commit recorded; run --commit first or pass --sha")
    if _git(root, "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}").returncode != 0:
        raise PlanError(f"{task.id}: commit {sha} not found in {root}")
    sha = _git(root, "rev-parse", f"{sha}^{{commit}}").stdout.strip()
    sl_dir = state.for_plan(plan_path)
    ledger, pool = args.ledger or sl_dir / "progress.md", args.pool or sl_dir / "pool.json"
    if task.id in commit_task.committed_tasks(ledger):
        print(f"{task.id}: already recorded")
        return 0
    commit_task.append_ledger(ledger, f"- commit {task.id} {sha[:10]} {task.title} (repo {root})")
    commit_task.release_agents(pool, [task.id])
    print(f"{task.id} {sha[:10]} recorded")
    return 0


def cmd_external(args: argparse.Namespace) -> int:  # the tree, test, commit and done steps of an external repository task
    plan, task = _ext_task(args.plan, args.task)
    root, tree, rec_path, branch = _ext_paths(args.plan, task)
    if args.done:
        return _ext_done(args, args.plan, task, _ext_record(rec_path), root)
    if args.commit:
        if not (tree / ".git").exists():
            raise PlanError(f"{task.id}: no tree at {tree}; run plan_tools external {task.id} --plan {shlex.quote(args.plan)} first")
        return _ext_commit(args.plan, task, ensure_tree(args.plan, task), rec_path)
    info = ensure_tree(args.plan, task)
    if args.test:
        return _ext_test(task, info, args.timeout)
    print(f"root: {info['root']}")
    print(f"tree: {info['tree']}")
    print(f"branch: {info['branch']}")
    assert task.repo is not None  # _ext_task only returns tasks with a **Repo:** line
    print(f"test: {_ext_expand(task.repo['test'], Path(info['root']), Path(info['tree']))}")
    print(f"ship: {_ext_expand(task.repo['ship'], Path(info['root']), Path(info['tree']))}")
    return 0


RELEASED = re.compile(r"^[-*+ ]*resume:\s*released\s+((?:[A-Z]{1,3}\d+[A-Za-z]?\s*)+)")  # the ledger line `orchestrator resume` writes for a released dispatch (#1697)


def ledger_dispatched(sl_dir: Path) -> set[str]:  # tasks the ledger shows dispatched: commits, `unblocked: dispatched` lines, minus a later `resume: released` line
    committed: set[str] = set()
    out: set[str] = set()
    ledger = sl_dir / "progress.md"
    if not ledger.is_file():
        return out
    for line in ledger.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(rf"^- commit ({TASK_ID})\b", line)
        if m:
            committed.add(m.group(1))
            continue
        m = re.match(r"^[-*+ ]*unblocked:\s*dispatched\s+((?:[A-Z]{1,3}\d+[A-Za-z]?\s*)+)", line)
        if m:
            out.update(m.group(1).split())
            continue
        m = RELEASED.match(line)
        if m:
            out.difference_update(m.group(1).split())
    return out | committed


def pool_tasks(sl_dir: Path) -> set[str]:  # tasks a pool agent holds or runs
    out: set[str] = set()
    pool = sl_dir / "pool.json"
    if pool.is_file():
        try:
            for ag in json.loads(pool.read_text(encoding="utf-8")).get("agents", []):
                out.update(x for x in ag.get("tasks") or [] if isinstance(x, str))
                cur = ag.get("current") or []
                out.update(x.strip() for x in (cur if isinstance(cur, list) else str(cur).split(",")) if isinstance(x, str) and x.strip())
        except (ValueError, AttributeError):
            pass
    return out


def dispatched_tasks(sl_dir: Path) -> set[str]:
    return ledger_dispatched(sl_dir) | pool_tasks(sl_dir)


def drop_sent(sl_dir: Path, task_ids: list[str]) -> bool:  # remove the sent records of these tasks (#1697); creates nothing, never raises; False when the records could not be read or rewritten
    return _rewrite_sent(sl_dir, "drop_sent", lambda cur: {k: v for k, v in cur.items() if k not in task_ids})


def restore_sent(sl_dir: Path, before: dict[str, Any]) -> bool:  # put back the records a drop_sent removed, in their old order; a record written since wins
    return _rewrite_sent(sl_dir, "restore_sent", lambda cur: {**before, **cur})


def _rewrite_sent(sl_dir: Path, who: str, change: Callable[[dict[str, Any]], dict[str, Any]]) -> bool:  # read, change and replace sent.json under its lock; a file that is not a JSON object stays as it is
    try:
        sl_dir = Path(sl_dir)
        if not (sl_dir / "sent.json").exists():
            return True
        with open(sl_dir / "sent.json.lock", "a", encoding="utf-8") as lock:
            try:
                import fcntl  # lazy: plan_tools also loads where fcntl is missing
                fcntl.flock(lock, fcntl.LOCK_EX)  # released on close
            except ImportError:
                pass
            out = sl_dir / "sent.json"
            tmp = sl_dir / f"sent.json.{os.getpid()}.tmp"
            try:
                records = json.loads(out.read_bytes())
            except FileNotFoundError:
                return True
            if not isinstance(records, dict):
                print(f"{who}: {out} is not a JSON object", file=sys.stderr)
                return False
            tmp.write_text(json.dumps(change(records), indent=1) + "\n", encoding="utf-8")
            os.replace(tmp, out)
        return True
    except (OSError, ValueError) as e:
        print(f"{who}: {e}", file=sys.stderr)
        return False


def startable(plan: Plan, sl_dir: Path) -> set[str]:
    """Non-draft tasks whose taskgraph dependencies are all in the ledger's `- commit Tn` lines (as `dispatch` reads them)."""
    ledger = sl_dir / "progress.md"
    done = set(re.findall(rf"^\s*[-*+]?\s*commit\s+({TASK_ID})\s+[0-9a-f]{{7,40}}", ledger.read_text(encoding="utf-8", errors="replace"), re.M)) if ledger.is_file() else set()
    drafts = draft_ids(plan)
    try:
        graph = parse_taskgraph(plan)
    except PlanError:  # no graph: nothing waits on anything
        graph = {}
    hard = hard_edges(plan)  # a hard edge needs the producer built, so it waits for the commit
    w0 = not plan.header_wave0_off()  # the Wave 0 skeleton stubs each produced interface, so a consumer need not wait for its producer

    def covered(t: Task, d: str) -> bool:
        return w0 and (d, t.id) not in hard and d in plan.by_id and not plan.by_id[d].repo and bool({sig_text(i) for i in t.consumes} & {sig_text(i) for i in plan.by_id[d].produces})
    return {t.id for t in plan.tasks if t.id not in drafts and all(d in done or covered(t, d) for d in graph.get(t.id, []))}


def _iface_str(i: dict[str, Any]) -> str:
    return f"Produces: {', '.join(i.get('produces') or []) or '-'}; Consumes: {', '.join(i.get('consumes') or []) or '-'}"


def _renormalised(i: object) -> dict[str, Any]:  # a stored interface with each item read again by the current sig_text
    if not isinstance(i, dict):
        return {}
    return {k: [sig_text(x) if isinstance(x, str) else x for x in v] if isinstance(v, list) else v for k, v in i.items()}


def block_hash(task: Task) -> str:  # whitespace-insensitive digest of one task block
    return hashlib.sha1(" ".join(task.text.split()).encode("utf-8")).hexdigest()[:12]


def _sent_records(path: Path) -> dict[str, Any]:  # sent.json as a dict; a missing, corrupt or non-dict file is {}
    return jsonfile.read_object(path)


def record_sent(sl_dir: Path, plan_path: str, task_ids: list[str]) -> None:  # the block and interface of each task as sent (#1315); never raises
    try:
        plan = Plan.load(plan_path)
        new = {t: {"block": block_hash(plan.by_id[t]), "interface": task_interface(plan.by_id[t])} for t in task_ids if t in plan.by_id}
        sl_dir = Path(sl_dir)
        sl_dir.mkdir(parents=True, exist_ok=True)
        with jsonfile.locked(sl_dir / "sent.json.lock"):  # read, merge and replace as one step
            out = sl_dir / "sent.json"
            jsonfile.write_atomic(out, json.dumps({**_sent_records(out), **new}, indent=1) + "\n", mkdir=False)
    except (OSError, ValueError, PlanError) as e:  # a failed record never fails a send
        print(f"record_sent: {e}", file=sys.stderr)


def log_refusal(sl_dir: Path, tool: str, target: str) -> None:  # append the `rule-block` row the guards write; never raises
    try:
        sl_dir.mkdir(parents=True, exist_ok=True)
        row = {"kind": "rule-block", "agent": "coordinator", "tool": tool, "target": " ".join(target.split())[:200]}
        with open(sl_dir / "incidents.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
    except (OSError, TypeError, ValueError):
        pass


def _adapter_literals(src: str) -> dict[str, Any]:  # the top-level literal ENTRIES, PLAN and IMPORT_ROOTS of a generated adapter
    import ast
    found: dict[str, Any] = {}
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and node.targets[0].id in ("ENTRIES", "PLAN", "IMPORT_ROOTS"):
            found[node.targets[0].id] = ast.literal_eval(node.value)
    return found


def refresh_adapter(plan_path: str, write: bool = True) -> str:  # "" when quiet, else the ADAPTER:/RUN: line to print (#423)
    """Compare the run's generated probe adapter with the plan's Probe entries: rebuild it (write) or say how (RUN:)."""
    import ast
    import state
    import pt_review
    sl_dir = state.plan_dir(plan_path)
    adapter = sl_dir / "probes" / "adapter.py"
    try:  # a missing, hand-written or unreadable adapter is none of ours
        src = adapter.read_text(encoding="utf-8")
        if pt_review._ADAPTER_MARK not in src[:200]:
            return ""
        lits = _adapter_literals(src)
        if "ENTRIES" not in lits or "PLAN" not in lits or Path(lits["PLAN"]).resolve() != Path(plan_path).resolve():  # another plan's adapter
            return ""
        plan = pt_review.parse_plan(plan_path)
        entries = pt_review.plan_entries(plan)
    except Exception:  # noqa: BLE001
        return ""
    old_run = any("run" in e for e in entries) and "SANDBOX_DROP" not in src  # a run= adapter built before the sandbox (#711)
    if entries == lits["ENTRIES"] and not old_run:
        return ""
    rel = adapter.relative_to(sl_dir.parent).as_posix()
    sl = (Path(__file__).resolve().parent / "sl").as_posix()
    why = ("the plan has no Probe entry lines" if not entries else "the plan's Probe entries changed" if entries != lits["ENTRIES"]
           else "the adapter's run= predates the sandbox")
    run = f"RUN: {sl} plan_tools adapter --plan {Path(plan_path).resolve()} (the probe adapter is stale: {why})"
    if not write:
        return run
    saved = list(pt_review.IMPORT_ROOTS)
    try:
        if not entries:
            adapter.unlink()
            return f"ADAPTER: removed {rel} (the plan has no Probe entry lines)"
        m = re.search(r"^ROOT = \(Path\(__file__\)\.resolve\(\)\.parent / (.+)\)\.resolve\(\)$", src, re.M)
        root = (adapter.parent / ast.literal_eval(m.group(1))).resolve() if m else sl_dir.parent
        pt_review.IMPORT_ROOTS[:] = pt_review.pyroots.import_roots(root, str(Path(plan_path).resolve()))  # the roots `pt_review adapter` computes
        new = pt_review.build_adapter(plan, adapter, root)
        compile(new, str(adapter), "exec")
        adapter.write_text(new, encoding="utf-8", newline="\n")
        return f"ADAPTER: rebuilt {rel} ({why})"
    except Exception:  # noqa: BLE001
        return run
    finally:
        pt_review.IMPORT_ROOTS[:] = saved


def _telemetry_run(old: dict[str, Any], sl_dir: Path) -> tuple[dict[str, Any], bool]:  # (run_id/run_session keys for stable.json, whether a run starts)
    """Keep the run id of `old`; mint one when it has none or another session wrote it (that run is then written as abandoned).
    A /clear or compact handoff (the folder owner is this session and the old session's binding is gone) keeps the run and moves run_session."""
    try:  # telemetry never changes a lint
        import state
        import telemetry
        sid = state.session_id()
        rid, owner = old.get("run_id"), old.get("run_session")
        if isinstance(rid, str) and rid:
            handed = bool(owner and sid and owner != sid and state.owner(sl_dir) == sid and not state._binding(owner).exists())  # /clear: the hook moved the folder and the binding to the new id
            if handed or not (owner and sid and owner != sid):  # a handoff, same session, or one of them unknown
                return {"run_id": rid, "run_session": sid if handed else owner or sid}, False
            try:
                import orchestrator
                tags = orchestrator.run_tags(sl_dir, owner)
            except Exception:  # noqa: BLE001
                tags = {}
            telemetry.emit("run_end", sd=sl_dir, run=rid, outcome="abandoned", reason="resumed by another session", **tags)
        return {"run_id": telemetry.new_run_id(), "run_session": sid}, True
    except Exception:  # noqa: BLE001
        return {k: old[k] for k in ("run_id", "run_session") if k in old}, False


def _head_branch(root: Path) -> str | None:  # the checked-out branch name (also before the first commit), None when detached
    r = subprocess.run(["git", "-C", str(root), "symbolic-ref", "--short", "-q", "HEAD"], capture_output=True, text=True)
    return r.stdout.strip() or None if r.returncode == 0 else None


def _telemetry_run_start(run_keys: dict[str, Any], sl_dir: Path, plan_path: str, plan: Plan) -> None:
    try:  # never raises
        import orchestrator
        import telemetry
        root = stable_root(plan_path)
        try:
            rel = Path(plan_path).resolve().relative_to(root.resolve()).as_posix()
        except ValueError:  # a plan outside the repository
            rel = Path(plan_path).name
        m = re.search(r"^\*\*Detail:\*\*[ \t]*(\S[^\n]*?)[ \t]*$", Path(plan_path).read_text(encoding="utf-8"), re.M)
        sid = run_keys.get("run_session")
        tags = orchestrator.run_tags(sl_dir, sid)
        telemetry.emit("run_start", sd=sl_dir, cwd=str(root), session=sid, plan=rel, tasks=len(plan.tasks),
                       detail=m.group(1) if m else None, branch=_head_branch(root), **tags)
    except Exception:  # noqa: BLE001
        pass


def cmd_lint_stable(args: argparse.Namespace) -> int:
    import fleet_state  # noqa: F401 | registers the fleet's bind hook: the fleet follows the session
    import orchestrator  # human mode: no lint --stable (and so no dispatch) before approval
    import state
    resolve_plan(args.plan)  # a plan that exists nowhere never binds, mkdirs or moves (#998)
    try:  # bind before the gate check: a gate pending in the session's previous folder moves here first
        state.bind(stable_root(args.plan) / ".superlite")
    except state.Owned as e:
        print(f"lint --stable: {e}", file=sys.stderr)
        return 2
    blocked = orchestrator.require(args.plan, "lint --stable")
    if blocked:
        log_refusal(stable_root(args.plan) / ".superlite", "lint --stable", orchestrator.BLOCK)  # a refusal is a superlite-side stop (#140)
        return blocked
    import start_gate
    gate = start_gate.check(stable_root(args.plan), Path(args.plan), Path.cwd(), (Path(__file__).resolve().parent / "sl").as_posix())
    start_gate.report(gate, stable_root(args.plan))
    if not gate.ok:  # no stable.json is written when blocked
        log_refusal(stable_root(args.plan) / ".superlite", "lint --stable", gate.messages[0] if gate.messages else gate.mode)
        return 2
    plan = Plan.load(args.plan)
    issues, warnings = lint_plan(plan, args)
    stable, fix, plan_issues = stable_partition(plan, issues, warnings)
    sl_dir = stable_root(args.plan) / ".superlite"
    out = sl_dir / "stable.json"
    interfaces = {t: task_interface(plan.by_id[t]) for t in stable if t in plan.by_id}
    old: dict[str, Any] = {}
    if out.is_file():
        try:
            old = json.loads(out.read_text(encoding="utf-8"))
        except ValueError:
            old = {}
    old_if = old.get("interfaces") or {}
    old_blocks = old.get("blocks") or {}
    sent = dispatched_tasks(sl_dir)
    records = _sent_records(sl_dir / "sent.json")
    old_if, old_blocks = dict(old_if), dict(old_blocks)  # copies: `old` stays as read
    for t in sent:  # a dispatched task is compared with the block as sent, not as last linted (#1315)
        rec = records.get(t)
        if isinstance(rec, dict) and "block" in rec and "interface" in rec:
            old_blocks[t], old_if[t] = rec["block"], rec["interface"]
    frozen_ids = set(sent)  # the freeze keys on dispatch; a task only listed stable was never sent
    frozen: list[str] = []
    for t in sorted(frozen_ids, key=nkey):
        if t in sent and t in old_if and t not in plan.by_id:  # a rewrite dropped a dispatched block
            frozen.append(f"FROZEN: {t} dispatched block was removed or renumbered; restore it unchanged")
            continue
        if t not in old_if or t not in plan.by_id:
            continue
        new_i = task_interface(plan.by_id[t])
        if t in sent and t in old_blocks and block_hash(plan.by_id[t]) != old_blocks[t] and new_i == old_if[t]:
            frozen.append(f"FROZEN: {t} block changed after dispatch; restore it unchanged (a rewrite must keep dispatched blocks identical)")
            if t not in stable:
                stable.append(t)
                fix = [f for f in fix if f["task"] != t]
            continue
        if new_i != old_if[t] and new_i != _renormalised(old_if[t]):  # a stored interface the current parser reads as the new one moved only through a parser change
            frozen.append(f"FROZEN: {t} interface changed after dispatch: {_iface_str(old_if[t])} -> {_iface_str(new_i)}; add a follow-up fix task")
            interfaces[t] = old_if[t]  # keep the old entry
            if t not in stable:
                stable.append(t)
                fix = [f for f in fix if f["task"] != t]
    stable.sort(key=nkey)
    blocks = {t: (old_blocks[t] if t in sent and t in old_blocks else block_hash(plan.by_id[t]))
              for t in stable if t in plan.by_id}
    ready = startable(plan, sl_dir)  # drafts and tasks with an uncommitted dependency wait
    pending = [t for t in stable if t not in sent and t in ready]
    notes: dict[str, str] = {}  # " (planned haiku: reason)" per task off its planned tier
    stats_line, pred = "", ""
    tiers: dict[str, str] = {}  # per-task tier from config/routing.json, computed here once
    try:
        import routing  # lazy
        rep = schedule_report(plan, args)
        import history
        stats = history.project_stats(sl_dir)
        gated: list[str] = []
        tiers = {t: v for t, v in routing.compute_tiers(plan, rep["critical_path"], rep["times"], None, stats, gated).items() if t in stable}
        focus = review_focus_cases(plan)
        for t in plan.tasks:  # why a task left its planned **Model:** tier
            if t.id not in tiers:
                continue
            planned = (t.features.get("model") or "").lower() or None
            note = routing.tier_note(routing.task_features(t, focus, set(rep["critical_path"]), rep["times"]), tiers[t.id], planned, t.id in gated)
            if note:
                notes[t.id] = f" (planned {planned}: {note})"
        stats_line = f"stats: n={stats.get('rows', 0)}" + (f" (history gate kept {' '.join(sorted(set(gated)))} off haiku)" if gated else "")
        pred = f"predicted: {rep['total_min']:.1f} min"
        inputs_note = ""
        try:  # cost from the predictor (history-refit coefficients when enough rows)
            import predict
            coef = predict.load_coef()
            cost = predict.predict_plan(plan, predict.load_models(), coef)["totals"]["cost_usd"]["total"]
            pred += f", ${cost:.2f}"
            fr = predict.final_review(coef)
            pred += f", final review {fr['rounds']:g} rounds {fr['min']:.1f} min ({fr['source']})"
            inputs_note = forecast_inputs_note(coef)
        except Exception:  # noqa: BLE001
            pass
        pred += " (history-backed)" if stats.get("rows", 0) >= 30 else " (shipped coefficients)"
        pred += " · " + inputs_note if inputs_note else ""
    except Exception as e:  # tiers never block a lint
        print(f"routing: tiers not computed ({e})", file=sys.stderr)
    plan_issues = list(plan_issues) + frozen
    print("STABLE: " + " ".join(stable))
    print("FIX:")
    for f in fix:
        print(f"  {f['task']}: " + " | ".join(f["reasons"]))
    for pi in plan_issues:
        print(f"  PLAN: {pi}")
    for w in warnings:
        if w.startswith(("NOTE: ", "WARNING", "EDGE: ")):
            print(w)
    line = refresh_adapter(args.plan)  # a stale probe adapter is rebuilt here (#423)
    if line:
        print(line)
    brief = sl_dir / "briefs" / "wave0.md"
    first = []  # T0 agent line, printed once
    unsent = [t for t in stable if t not in sent]  # T0 is next while any stable task is unsent, startable or waiting
    if unsent and not brief.is_file() and "T0" not in sent and not wave0_off(args.plan):
        try:  # the skeleton brief comes with the first lint: one command, nothing to author
            import wave0  # lazy (wave0 imports this module)
            line, tid, _, _ = wave0.write_brief(args.plan)
            if tid not in pending and tid not in sent:
                first = [line]
        except Exception as e:  # never blocks the lint
            print(f"wave0: brief not written ({e})", file=sys.stderr)
    for line in first:
        print("START FIRST (Wave 0 skeleton, T0): " + line)
    waiting: set[str] = set()  # stub owners held until T0 commits; read after the brief (it writes wave0.json)
    wid = "T0"
    try:
        import next_tasks as nt  # lazy
        waiting = nt.wave0_waiting(sl_dir)
        meta = json.loads((sl_dir / "briefs" / "wave0.json").read_text(encoding="utf-8"))
        wid = meta["id"] if isinstance(meta.get("id"), str) else "T0"
    except Exception:  # noqa: BLE001
        pass
    hold_why: dict[str, str] = {}  # tasks held by `sl hold`, with the reason
    try:
        import next_tasks as nt  # lazy
        import commit_task as ct  # lazy
        done = ct.committed_tasks(sl_dir / "progress.md")  # a committed task is no longer held, as in dispatch, finish and hold
        hold_why = {t: r for t, r in nt.held_tasks(sl_dir / "progress.md").items() if t not in done}
    except Exception:  # noqa: BLE001
        pass
    held = sorted((t for t in stable if t in waiting and t not in sent), key=nkey)
    hold_ids = sorted((t for t in stable if t in hold_why and t not in sent), key=nkey)
    blocked_by_hold = set(hold_why)  # a held task and everything that depends on it stays out of DISPATCH NOW
    if hold_why:
        try:
            g = parse_taskgraph(plan)
            grew = True
            while grew:
                more = {t for t, deps in g.items() if t not in blocked_by_hold and blocked_by_hold & set(deps)}
                grew = bool(more)
                blocked_by_hold |= more
        except PlanError:  # no graph: only the held ids
            pass
    pending = [t for t in pending if t not in waiting and t not in blocked_by_hold]
    if (pending or first) and fix:
        print("SEND BEFORE ANY PLAN EDIT: " + " ".join((["T0"] if first else []) + pending)
              + f" (send them in this turn; only then patch {' '.join(f['task'] for f in fix)})")
    if pending or first:  # the progress line, ready to run in the same message as the Agent calls
        print('THEN LOG (same message): echo "- unblocked: dispatched ' + " ".join((["T0"] if first else []) + pending)
              + ' at $(date +%H:%M:%S); waiting on fixes: ' + (" ".join(f["task"] for f in fix) or "none") + '" >> .superlite/progress.md')
    try:  # run-time control line, only when something changed and metrics exist
        import budget
        budget.maybe_print(args.plan, str(sl_dir))
    except Exception:  # noqa: BLE001
        pass
    if tiers:
        if stats_line:  # empty when routing failed after the tiers were computed (#1360)
            print(stats_line + "; " + pred)
        print("TIERS: " + " ".join(f"{t}={tiers[t]}" + notes.get(t, "") for t in stable if t in tiers))
    if held:
        print(f"WAIT FOR {wid}: " + " ".join(held) + f" (they hold {wid}'s stub files; dispatch offers them once commit_task {wid} succeeds or the ledger has - Ruling: skip {wid})")
    for hid in hold_ids:
        print(f"HELD: {hid} ({hold_why[hid]}; `sl hold --release {hid}` puts it back)")
    print("DISPATCH NOW: " + (" ".join(pending) if pending else "none"))
    accepted = [w[len("NOTE: "):] for w in warnings if w.startswith("NOTE: accepted Ruling: sequential")]  # for finish
    (sl_dir / "chain-rulings.json").parent.mkdir(parents=True, exist_ok=True)
    (sl_dir / "chain-rulings.json").write_text(json.dumps(accepted, indent=1), encoding="utf-8")
    out.parent.mkdir(parents=True, exist_ok=True)
    gate_keys = {k: old[k] for k in ("worktree", "baseline_dirty") if k in old} if gate.mode == "resumed" else {"worktree": gate.mode, "baseline_dirty": gate.baseline}  # kept after the first run
    run_keys, tel_start = _telemetry_run(old, sl_dir)
    out.write_text(json.dumps({"stable": stable, "fix": fix, "plan_issues": plan_issues, "interfaces": interfaces, "blocks": blocks, "tiers": tiers, "plan": str(Path(args.plan).resolve()), **gate_keys, **run_keys}, indent=1), encoding="utf-8")
    if tel_start:
        _telemetry_run_start(run_keys, sl_dir, args.plan, plan)
    entry = {"time": datetime.now().isoformat(timespec="seconds"), "stable": len(stable), "fix": len(fix),
             "stable_ids": stable, "newly_stable": [t for t in stable if t not in set(old.get("stable") or [])],
             "dispatched": sorted(sent & set(stable), key=nkey), "pending": pending, "frozen": len(frozen)}
    with (sl_dir / "lint-log.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")
    if stable and not frozen:  # the fixed forecast `report` compares against, written once | after the first
        try:
            import report  # lazy (report imports this module)
            report.save_projection(args.plan, sl_dir)  # first time
        except Exception as e:  # never blocks a lint
            print(f"report: projection not saved ({e})", file=sys.stderr)
    return 0 if stable and not frozen else 1


def cmd_prune(args: argparse.Namespace) -> int:
    import shape
    edges = shape.prune(args.plan, None, getattr(args, "dir", None))
    print("pruned: " + (", ".join(f"{a}->{b}" for a, b in edges) if edges else "no removable edges"))
    return 0


def cmd_lint(args: argparse.Namespace) -> int:
    if getattr(args, "stable", False):
        return cmd_lint_stable(args)
    plan = Plan.load(args.plan)
    review = is_review_plan(plan.path)
    issues, warnings = lint_review_plan(plan, getattr(args, "spec", None)) if review else lint_plan(plan, args)
    for w in warnings:
        print(w)
    line = None if review else refresh_adapter(args.plan, write=False)  # plain lint only says how to rebuild (#423)
    if line:
        print(line)
    for i in issues:
        print(f"ISSUE: {i}")
    if issues:
        print(f"lint: {len(issues)} issue(s)")
        return 1
    print("lint: ok")
    return 0


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def add_predictor_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--models", help="models.json (default: config/models.json)")
    p.add_argument("--coef", help="predictor.json (default: config/predictor.json)")
    p.add_argument("--stated", action="store_true",
                   help="use stated Est. time lines even where features exist (default: features win)")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="plan_tools.py", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("taskgraph", help="print task -> dependencies JSON; seams and mergeable warnings on stderr")
    p.add_argument("--plan", required=True)
    p.add_argument("--format", choices=("graph", "full"), default="graph",
                   help="full: {graph, seams, mergeable, status, kind} on stdout")
    add_predictor_args(p)
    p.set_defaults(func=cmd_taskgraph)

    p = sub.add_parser("stubs", help="write interface stubs from Produces lines")
    p.add_argument("--plan", required=True)
    p.add_argument("--root", default=".")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_stubs)

    p = sub.add_parser("schedule", help="simulate the ready queue; optionally insert a Gantt into the plan")
    p.add_argument("--plan", required=True)
    p.add_argument("--cap", type=int, default=DEFAULT_CAP)
    p.add_argument("--target-min", type=float, default=None)
    p.add_argument("--tail-min", type=float, default=None, help="minutes after the build (default from predictor.json)")
    p.add_argument("--insert", action="store_true")
    p.add_argument("--json", action="store_true")
    add_predictor_args(p)
    p.set_defaults(func=cmd_schedule)

    p = sub.add_parser("prune", help="drop taskgraph edges whose interfaces all have e.g. examples (consumer not dispatched), then schedule --insert")
    p.add_argument("--plan", required=True)
    p.add_argument("--dir", help=".superlite folder (default: next to the plan's root)")
    p.set_defaults(func=cmd_prune)

    p = sub.add_parser("lint", help="check the plan; MISSED TARGET is a warning (exit 0)")
    p.add_argument("--plan", required=True)
    p.add_argument("--spec")
    p.add_argument("--cap", type=int, default=DEFAULT_CAP)
    p.add_argument("--target-min", type=float, default=None)
    p.add_argument("--tail-min", type=float, default=None)
    p.add_argument("--max-task-min", type=float, default=None, help="override size_band.high_min for this run")
    p.add_argument("--max-chars", type=int, default=None, help=f"plan size NOTE threshold (default: header **Max chars:** or {DEFAULT_MAX_CHARS})")
    p.add_argument("--stable", action="store_true", help="partition tasks into STABLE and FIX; writes .superlite/stable.json")
    add_predictor_args(p)
    p.set_defaults(func=cmd_lint)

    p = sub.add_parser("external", help="tree, test, commit and done steps of a task that changes another repository (**Repo:**)")
    p.add_argument("task")
    p.add_argument("--plan", required=True)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--test", action="store_true", help="run the **Repo test:** command in the tree")
    mode.add_argument("--commit", action="store_true", help="commit the Owns files of the tree, print the ship step")
    mode.add_argument("--done", action="store_true", help="record the task in the ledger and free its pool agent")
    p.add_argument("--sha", help="--done: the shipped commit (default: the one --commit saved)")
    p.add_argument("--timeout", type=float, default=600, help="--test: seconds (default 600)")
    p.add_argument("--ledger", help="--done: ledger file (default: the run's progress.md)")
    p.add_argument("--pool", help="--done: pool file (default: the run's pool.json)")
    p.set_defaults(func=cmd_external)

    for name in REVIEW_COMMANDS:
        sub.add_parser(name, help="implemented in pt_review.py")
    return ap


def _utf8_streams() -> None:
    for s in (sys.stdout, sys.stderr):
        if isinstance(s, io.TextIOWrapper):
            try:
                s.reconfigure(encoding="utf-8")
            except Exception:  # noqa: BLE001
                pass


def main(argv: list[str] | None = None) -> int:
    """Dispatch. adapter/packet/contract go to pt_review.main(argv) with the subcommand name kept in argv."""
    argv = list(sys.argv[1:] if argv is None else argv)
    _utf8_streams()
    if argv and argv[0] in REVIEW_COMMANDS:
        # pt_review.main receives the FULL argv, including the subcommand name as argv[0].
        if str(SCRIPT_DIR) not in sys.path:
            sys.path.insert(0, str(SCRIPT_DIR))
        import pt_review
        try:
            keep = argv[0] == "packet" and "--inline" in argv
            for i, tok in enumerate(argv):  # a run folder after --plan becomes its plan file; `packet --inline` keeps it as its state folder (#1575)
                if tok == "--plan" and i + 1 < len(argv):
                    argv[i + 1] = anchor_plan(argv[i + 1])
                    if not keep and Path(argv[i + 1]).is_dir():
                        argv[i + 1] = str(resolve_plan(argv[i + 1]))
                elif tok.startswith("--plan="):
                    val = anchor_plan(tok[7:])
                    if not keep and Path(val).is_dir():
                        val = str(resolve_plan(val))
                    argv[i:i + 1] = ["--plan", val]
                    break
        except PlanError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return exc.code
        rc = pt_review.main(argv)
        return rc  # the exit code stays pt_review's
    args = build_parser().parse_args(argv)
    try:
        if isinstance(getattr(args, "plan", None), str):
            args.plan = anchor_plan(args.plan)
            if Path(args.plan).is_dir():
                args.plan = str(resolve_plan(args.plan))
        rc: int = args.func(args)
        return rc
    except PlanError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return exc.code


if __name__ == "__main__":
    sys.exit(main())
