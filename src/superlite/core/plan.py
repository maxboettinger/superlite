"""The plan file parser: task blocks, fields, fences, the task graph and signatures (W2.0, from next_tasks and plan_tools).

L0: stdlib and superlite.core only. next_tasks and plan_tools re-export every name, so flat callers keep working; a
patch on a moved name lands here (`superlite.core.plan.<name>`), not on the flat module.
"""
from __future__ import annotations

import json
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn

from superlite.core import state

if TYPE_CHECKING:
    from typing_extensions import Self

_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
_TASK_HEADING = re.compile(r"^###\s+([A-Z]{1,3}\d+[A-Za-z]?)\b(.*)$")


def die(msg: object, code: int = 2) -> NoReturn:
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(code)


def read_text(path: str | Path) -> str:
    p = Path(path)
    if not p.exists():
        die(f"file not found: {path}")
    return p.read_text(encoding="utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")


def parse_plan(plan: str | Path) -> dict[str, dict[str, Any]]:
    """{task id: info}, in plan order.

    info: title, est_time (min), est_context (k tokens), owns (list), repo, body.
    repo: {"root", "test", "ship"} for a task in another repository (owns is then []), else None.
    """
    lines = read_text(plan).split("\n")
    fenced, _ = scan_fences(lines)
    refs = ref_headings(lines, fenced)  # reference lines stay in their task
    tasks: dict[str, dict[str, Any]] = {}
    cur: dict[str, Any] | None = None
    for idx, (line, fen) in enumerate(zip(lines, fenced)):
        m = None if fen else _TASK_HEADING.match(line)
        if m:
            cur = {"id": m.group(1), "head": m.group(2), "body": []}
            tasks[cur["id"]] = cur
            continue
        hm = None if fen or idx in refs else _HEADING.match(line)
        if hm and len(hm.group(1)) <= 3:
            cur = None
            continue
        if cur is not None:
            cur["body"].append(line)
    out = {}
    for tid, t in tasks.items():
        body = "\n".join(t["body"])
        flags, _ = scan_fences(t["body"])
        plain = "\n".join(b for b, f in zip(t["body"], flags) if not f)  # unfenced lines only
        if not (re.match(r"T\d", tid) or "**Owns:**" in plain):  # `### S3 storage` is prose, not a task
            continue
        head = t["head"]
        parts = [p.strip() for p in head.split("·")]
        if parts and parts[0] == "":
            parts = parts[1:]
        title = re.sub(r"\s+", " ", parts[0]) if parts else ""
        title = re.sub(r"^(?::\s*|[-–—]\s+)", "", title)  # `### T1: Title` and `### T1 — Title` give `Title`
        root = _field(body, "Repo").strip().strip("`").strip()
        repo = {"root": root, "test": _field(body, "Repo test").strip().strip("`").strip(),
                "ship": _field(body, "Repo ship").strip().strip("`").strip()} if root else None
        out[tid] = {
            "id": tid,
            "title": title or tid,
            "est_time": _num(r"Est\.?\s*time:?\*{0,2}\s*([\d.]+)\s*min", head, plain),
            "est_context": _num(r"Est\.?\s*context:?\*{0,2}\s*([\d.]+)\s*k", head, plain),
            "owns": [] if repo else parse_owns(_field(body, "Owns")),
            "repo": repo,
            "body": body,
        }
    return out


def _num(pattern: str, head: str, body: str) -> float | None:
    for text in (head, body):
        m = re.search(pattern, text, re.I)
        if m:
            return float(m.group(1))
    return None


def _field(body: str, name: str) -> str:
    lines = body.split("\n")
    fenced, _ = scan_fences(lines)
    plain = "\n".join(ln for ln, f in zip(lines, fenced) if not f)
    m = re.search(rf"^\*\*{name}:\*\*[ \t]*(.*)$", plain, re.M)
    value: str = m.group(1) if m else ""
    return value


def split_top(text: str, sep: str = ",") -> list[str]:
    """Split on `sep` outside braces, parentheses and backtick spans."""
    parts: list[str] = []
    cur: list[str] = []
    depth, tick = 0, False
    for ch in text:
        if ch == "`":
            tick = not tick
        elif not tick and ch in "{(":
            depth += 1
        elif not tick and ch in "})":
            depth -= 1
        if ch == sep and depth == 0 and not tick:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur))
    return parts


def brace_expand(s: str) -> list[str]:  # P = number of expansions
    m = re.search(r"\{([^{}]*)\}", s)
    if not m:
        return [s]
    out = []
    for alt in m.group(1).split(","):
        out.extend(brace_expand(s[:m.start()] + alt.strip() + s[m.end():]))
    return out


def parse_owns(text: str) -> list[str]:
    """Owned paths from an `**Owns:**` line. A trailing `/` means a directory."""
    text = re.sub(r"\([^()]*\)", "", text)  # parenthetical notes and children
    paths = []
    for part in split_top(text):
        part = part.replace("`", "").strip().rstrip(".;").strip()
        if not part:
            continue
        for p in brace_expand(part):
            p = p.strip().replace("\\", "/")
            if p:
                paths.append(p)
    return paths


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
        found = run_plan(state.plan_dir(path))
        if found is None:
            raise PlanError(f"--plan {path} is a run folder with no plan file (stable.json, pool.json and plan.md name none); pass the plan file")
        return found
    raise PlanError(f"plan not found: {path}")


def is_task(tid: str, has_owns: bool) -> bool:
    """`T1` is always a task; another prefix (`S1`, `UI3`) only with an **Owns:** field, so `### S3 storage` stays prose."""
    return bool(re.match(r"T\d", tid)) or has_owns


def nkey(tid: str) -> tuple[str, int, str]:
    m = re.match(r"([A-Z]{1,3})(\d+)([a-z]*)$", tid)
    return (str(m.group(1)), int(m.group(2)), str(m.group(3))) if m else ("\uffff", 10**9, tid)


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


def stable_root(plan_path: str) -> Path:  # directory that holds .superlite/: the plan's git toplevel (state.plan_dir)
    return state.plan_dir(plan_path).parent
