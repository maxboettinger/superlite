"""The review packet's plan reader: tasks with their seams, edges and Review Focus (moved from pt_review, W3-A).

A second reader next to superlite.core.plan.Plan on purpose: its task filter and fields differ. pt_review re-exports
every name, so flat callers keep `pt_review.<name>`.
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package
from superlite.core.plan import EG_RE, expand_braces, ref_headings, scan_fences  # noqa: E402
CATEGORIES = ("deep", "numeric", "encoding", "protocol", "file", "state")
TASK_RE = re.compile(r"^#{2,4}\s+([A-Z]{1,3}\d+[a-z]?)\b(.*)$")
LABEL_RE = re.compile(r"^\s*(?:[-*]\s+)?\*\*([A-Za-z][A-Za-z .-]*?):?\*\*:?\s*(.*)$")
EDGE_RE = re.compile(r"\b([A-Z]{1,3}\d+[a-z]?)(?:\[[^\]]*\])?\s*-->\s*(?:\|[^|]*\|\s*)?([A-Z]{1,3}\d+[a-z]?)\b")


class ToolError(Exception):
    """A usage or input error; main() prints it and returns 2."""


# --------------------------------------------------------------------------- plan parsing


@dataclass
class Task:
    id: str
    title: str
    start: int
    end: int
    fields: dict[str, list[str]] = field(default_factory=dict)  # label -> value lines

    def owns(self) -> list[str]:
        return self._paths("owns")

    def also_touches(self) -> list[str]:
        owned = set(self.owns())
        return [path for path in self._paths("also-touches") if path not in owned]

    def _paths(self, label: str) -> list[str]:
        out: list[str] = []
        for line in self.fields.get(label, []):
            for tok in split_top(line, ",·"):  # tokens per field line
                ticked = re.fullmatch(r"`([^`]+)`(?:\s*\(.*\))?", tok.strip())  # a wholly backticked path may hold spaces
                tok = ticked.group(1) if ticked else tok.strip().strip("`")
                tok = re.sub(r"\s*\(.*\)\s*$", "", tok.strip())
                if tok and (ticked or " " not in tok) and ("." in tok or "/" in tok):
                    out.extend(expand_braces(tok))  # brace expansion
        return out

    def produces(self) -> list[str]:
        items: list[str] = []
        for line in self.fields.get("produces", []):
            if EG_RE.match(line):  # an `e.g.` example line is not a Produces item
                continue
            line = re.sub(r"^\s*[-*]\s+", "", line)
            items.extend(p.strip() for p in line.split("·") if p.strip().strip("`").strip().lower() not in ("", "none", "-", "n/a"))  # none/-/n/a/empty = nothing to check
        return items

    def consumes_ids(self) -> set[str]:
        return set(re.findall(r"\(([A-Z]{1,3}\d+[a-z]?)\)", " ".join(self.fields.get("consumes", []))))


@dataclass
class Plan:
    path: Path
    lines: list[str]
    tasks: dict[str, Task]
    edges: list[tuple[str, str]]
    headings: list[tuple[int, int, str, int]]  # (line idx, level, title, end idx)
    probe_entries: list[str]

    def section_text(self, start: int, end: int) -> str:
        return "\n".join(self.lines[start:end])

    def review_focus_span(self) -> tuple[int, int] | None:
        """(heading line, end) of the first Review Focus section; the packet's spec section leaves it out (#130)."""
        return next(((idx, end) for idx, _lvl, title, end in self.headings if "review focus" in title.lower()), None)

    def review_focus(self) -> str:
        span = self.review_focus_span()
        return self.section_text(span[0] + 1, span[1]).strip() if span else ""


def split_top(s: str, seps: str) -> list[str]:
    out, depth, cur = [], 0, []
    for ch in s:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        if ch in seps and depth == 0:
            out.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    out.append("".join(cur))
    return [p for p in out if p.strip()]


def parse_plan(path: str | Path) -> Plan:
    p = Path(path)
    if not p.is_file():
        raise ToolError(f"plan not found: {p}")
    lines = p.read_text(encoding="utf-8").splitlines()
    fence_marker = ""
    fence_id = [0] * len(lines)  # list alloc
    fid = 0
    heads: list[tuple[int, int, str]] = []
    refs = ref_headings(lines, [bool(f) for f in scan_fences(lines)[0]])  # reference lines
    for i, line in enumerate(lines):
        m = re.match(r"^\s*(`{3,}|~{3,})", line)
        if m:
            if not fence_marker:
                fence_marker = m.group(1)
                fid += 1
                fence_id[i] = fid
                continue
            if line.strip().startswith(fence_marker[0] * len(fence_marker)) and set(line.strip()) <= {fence_marker[0]}:
                fence_id[i] = fid
                fence_marker = ""
                continue
        if fence_marker:
            fence_id[i] = fid
            continue
        hm = re.match(r"^(#{1,6})\s+(.*)$", line)
        if hm and i not in refs:  # a reference line stays in its task
            heads.append((i, len(hm.group(1)), hm.group(2).strip()))
    headings = []
    for n, (i, lvl, title) in enumerate(heads):
        end = len(lines)
        for j, lvl2, _t in heads[n + 1:]:
            if lvl2 <= lvl:
                end = j
                break
        headings.append((i, lvl, title, end))

    tasks: dict[str, Task] = {}
    for i, lvl, title, end in headings:
        m = TASK_RE.match(lines[i])
        if m:
            tasks[m.group(1)] = Task(m.group(1), title, i, end)

    probe_entries: list[str] = []
    for tid, t in tasks.items():
        _collect_fields(lines, fence_id, t.start + 1, t.end, t.fields)  # over all tasks
    tasks = {tid: t for tid, t in tasks.items() if re.match(r"T\d", tid) or "owns" in t.fields}  # `### S3 storage` is prose
    plan_fields: dict[str, list[str]] = {}
    _collect_fields(lines, fence_id, 0, len(lines), plan_fields)
    probe_entries = [v.strip().strip("`").strip() for v in plan_fields.get("probe entry", []) if v.strip()]

    edges: list[tuple[str, str]] = []
    for i, line in enumerate(lines):
        if "%% taskgraph" in line:
            j = i + 1
            while j < len(lines) and fence_id[j] == fence_id[i]:
                m = EDGE_RE.search(lines[j])
                if m:
                    edges.append((m.group(1), m.group(2)))
                j += 1
    return Plan(p, lines, tasks, edges, headings, probe_entries)


def _collect_fields(lines: list[str], fence_id: list[int], start: int, end: int,
                    out: dict[str, list[str]]) -> None:
    i = start
    while i < end:
        if fence_id[i]:
            i += 1
            continue
        m = LABEL_RE.match(lines[i])
        if not m:
            i += 1
            continue
        label = m.group(1).strip().lower()
        vals = [m.group(2).strip()] if m.group(2).strip() else []
        j = i + 1
        while j < end and not fence_id[j] and lines[j].strip() and not LABEL_RE.match(lines[j]) \
                and not lines[j].startswith("#") and re.match(r"^(\s+|[-*]\s+)", lines[j]):
            vals.append(lines[j].strip())
            j += 1
        out.setdefault(label, []).extend(vals)
        i = j


# --------------------------------------------------------------------------- Produces signatures


def focus_packages(plan: Plan) -> list[tuple[str, list[str]]]:
    text = plan.review_focus()
    out: list[tuple[str, list[str]]] = []
    for ln in text.splitlines():
        m = re.match(r"^\s*(?:[-*]\s*)?\**`?([\w./-]+)`?\**\s*[:—-]\s*(.+)$", ln)
        if not m:
            continue
        cats = [c for c in re.split(r"[,·/;\s]+", m.group(2).lower().replace("**", "")) if c in CATEGORIES]
        if cats:
            out.append((Path(m.group(1)).name, list(dict.fromkeys(cats))))
    return out


