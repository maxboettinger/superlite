#!/usr/bin/env python3
"""Review-side plan tools: adapter, packet, contract.

    pt_review.py adapter  --plan PLAN.md [--root .] [--out .superlite/probes/adapter.py]
    pt_review.py packet   --plan PLAN.md [--root .] [--log F] [--probes DIR] [--out F]
                          [--max-tokens 20000] [--tests F] [--base REF] [--since REV] [--previous F]
    pt_review.py packet   --inline --spec SPEC.md [the packet options above, without --plan]
    pt_review.py contract --plan PLAN.md [--root .] [--seam Ta,Tb] [--log F]
                          [--timeout 300]

`packet` reads probe failures from `.superlite/probes/probe-results.json` and the test
summary from `.superlite/test-summary.json` (written by run_tests.py) by default. A
`contract --seam` run logs to `.superlite/incidents.jsonl` by default: each mismatch is an
`exception` incident, a pass is a `verified` entry. A seam run retries a failed or hung
part 3 run once, alone, under the seam lock before it logs (#1420).

`plan_tools.py` dispatches `adapter|packet|contract` to `main(argv)` here; the module
also runs standalone. Stdlib only. Incidents are read straight from the JSONL format
(plan section 6), never through incident.py.

Plan conventions read here (per task section `### Tn ...`):
  **Owns:** a.py, tests/test_a.py          **Consumes:** f(x) -> y (T1)
      a backticked path may hold spaces (`90 - Utils/a.js`)
  **Also-touches:** b.swift                 code files the by-declaration check searches too, listed after Owns
  **Produces:** pkg.mod.f(a: int, b=1) -> str  ·  Class.method(ref: str) -> list[str]
      a default naming a constant (`tid=TID`) must be a name in the code too (a literal or a call there is a mismatch); any other non-literal default is not compared
      a class item `pkg.errors.ParseError(Exception)` lists its bases, a dotted base (`errors.Base`) matched by its last name, checked against the class's MRO; a class without a signature of its own is checked by existence and bases only
  **Probe entry:** call=pkg.mod.fn · run=python -m pkg · serve=pkg.server.create_server(Workbook())
      serve= arguments are read with ast, never eval: literals, names of the serve module and calls of the project's own code; anything else is SyntaxError "serve arguments unparsable"
  Data contract lines (any line, anchored at the start, bullets allowed):
      POST /api/cells {"ref":"A1"} -> 200 {cells: dict, note?: str}
  Review Focus section lines:  - <package>: deep, numeric, encoding, state
  A Produces name resolves to the owning task's module first (`registry.register` -> the owned `.../sub/registry.py`).
  Task graph: a `%% taskgraph` block of `Tn --> Tm` edges (Tn produces for Tm).
"""  # O(1)
# Complexity notation:
# n = tasks in the plan, L = lines in the plan file, W = bytes of the plan file, H = headings, E = taskgraph edges
# P = Produces signatures, p = params in one signature, C = contract lines, M = fetch/HTTP call sites in a consumer file
# m = chars in one line/field being parsed, o = Owns entries of a task, k = brace alternatives, d = path depth, s = path segments
# F = files scanned, B = bytes in one file, A = AST nodes in one file, S = .py files under root, K = incident log entries
# R = probe results, I = items in the review packet, V = verified incidents, X = bytes of subprocess/output text
# T = server start timeout (s), Mm = mismatches, t = task ids passed in, E_p = Probe entry lines, ctx = excerpt context lines
from __future__ import annotations  # O(1)

import argparse  # O(1)
import ast  # O(1)
import contextlib  # O(1)
import http.client  # O(1)
import io  # O(1)
import json  # O(1)
import os  # O(1)
import re  # O(1)
import shutil  # O(1)
import subprocess  # O(1)
import sys  # O(1)
import tempfile  # O(1)
import time  # O(1)
import types  # O(1)
from collections.abc import Generator, Sequence, Set as AbstractSet  # O(1)
from dataclasses import dataclass, field  # O(1)
from pathlib import Path  # O(1)
from typing import TYPE_CHECKING, Any, NoReturn  # O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Callable  # O(1)
    from plan_tools import PinReport  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import _pyrun as pyrun  # noqa: E402 | O(1)
import autocommit  # noqa: E402 | O(1)
import pyroots  # noqa: E402 | O(1)
import state  # noqa: E402 | O(1)

IMPORT_ROOTS: list[str] = []  # set once per command by main | O(1)

CATEGORIES = ("deep", "numeric", "encoding", "protocol", "file", "state")  # O(1)
CHARS_PER_TOKEN = 1.9  # 20k tokens ~ 38k chars (plan section 5) | O(1)
SEAM_LOCK = "seam-rerun.lock"  # machine-wide: part 3 runs share it, a retry holds it alone (#1420) | O(1)
RESOLVED = {"fixed", "resolved", "closed", "wontfix", "accepted"}  # O(1)
PASS_STATUSES = {"pass", "passed", "ok"}  # O(1)
SKIP_DIRS = {".git", ".superlite", ".venv", "venv", "node_modules", "__pycache__", "tests",  # O(1)
             "test", "build", "dist", ".pytest_cache"}  # O(1)
TASK_RE = re.compile(r"^#{2,4}\s+([A-Z]{1,3}\d+[a-z]?)\b(.*)$")  # O(1)
LABEL_RE = re.compile(r"^\s*(?:[-*]\s+)?\*\*([A-Za-z][A-Za-z .-]*?):?\*\*:?\s*(.*)$")  # O(1)
EDGE_RE = re.compile(r"\b([A-Z]{1,3}\d+[a-z]?)(?:\[[^\]]*\])?\s*-->\s*(?:\|[^|]*\|\s*)?([A-Z]{1,3}\d+[a-z]?)\b")  # O(1)
HTTP_LINE_RE = re.compile(r"^(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s+(/\S*)\s*(.*)$")  # O(1)
TEST_PATH_RE = re.compile(r"(^|/)(tests?/|test_[^/]*$|[^/]*_test\.py$)")  # O(1)
_DECL_GENERIC = r"(class|interface|enum|fun|func|def|function|struct|record|trait)\s+{name}\b"  # O(1)
_JS_DECL = r"(class|function|interface|type|enum|const|let|var)\s+{name}\b"  # O(1)
_JS_METHOD = (r"^\s*(?:(?:public|private|protected|static|async|readonly|get|set|abstract|override|declare)\s+)*"  # O(1)
              r"\*?\s*#?{name}\s*[?!]?\s*(?:<(?:[^()]|\([^()]*\))*>\s*)?\((?:[^()]|\([^()]*\))*\)\s*[{:]")  # a method head: `)` then `{` or `: T`; wrapped params are joined by find_declaration | O(1)
_JS_PROPERTY = r"^\s*(?:(?:readonly|static|public|private|protected|declare|override|abstract)\s+)*#?{name}\s*[?!]?\s*:"  # an object-literal or interface property; `case x:` is none | O(1)
_JS_FNKEY = r"^\s*#?{name}\s*:\s*(?:async\s+)?(?:function\b|\((?:[^()]|\([^()]*\))*\)\s*=>|[A-Za-z_$][\w$]*\s*=>)"  # a .js object key whose value is a function or arrow function; wrapped heads are joined by find_declaration | O(1)
_JS_CLASS_FIELD = r"^\s*(?:(?:static|readonly|declare|public|private|protected|override|accessor)\s+)*#?{name}\s*[?!]?\s*(?::[^=;]*)?(?:=(?![=>])|;|$)"  # a class field; used only on lines directly in a class body | O(1)
JS_PLAIN_EXTS = (".js", ".mjs", ".jsx", ".cjs")  # O(1)
_JS_EXPORT = r"\b(?:module\.)?exports\.{name}\s*=(?!=)"  # a CommonJS export | O(1)
TS_EXTS = (".ts", ".tsx", ".cts", ".mts")  # only these read a property as a declaration: `items: []` in a .js literal is a value | O(1)
JS_EXTS = TS_EXTS + (".js", ".mjs", ".jsx", ".cjs")  # O(1)
JS_GENERATOR_RE = re.compile(r"\s*(?:\*[A-Za-z_$#]|#[A-Za-z_$])")  # O(1)
DECL_PATTERNS = {  # extension -> declaration regex with a {name} slot | O(1)
    ".swift": r"(struct|class|enum|actor|protocol|func|typealias|let|var|extension|case)\s+(?:\w+\.)*{name}\b"  # O(1)
              r"|\bcase\s+(?:\w+\s*(?:\((?:[^()]|\([^()]*\))*\))?\s*(?:=\s*[^,]*)?,\s*)+{name}\b",  # a later name of `case a, b((Int, Int)), c = 1` | O(1)
    **{e: "|".join((_JS_DECL, _JS_METHOD, _JS_EXPORT) + ((_JS_PROPERTY,) if e in TS_EXTS else (_JS_FNKEY,))) for e in JS_EXTS},  # O(1)
    ".go": r"(func(\s*\([^)]*\))?|type|var|const)\s+{name}\b",  # O(1)
    ".rs": r"(fn|struct|enum|trait|type|const|static|mod)\s+{name}\b",  # O(1)
    **{e: _DECL_GENERIC for e in (".kt", ".java", ".cs", ".rb", ".php")},  # O(1)
}  # O(1)
SWIFT_INIT_RE = r"(?<![\w.])init[?!]?\s*[(<]"  # `init(`, `init?(`, `init!(`, `init<T>(`; `self.init(` is a call, not a declaration | O(1)
SWIFT_SUBSCRIPT_RE = r"(?<![\w.])subscript\s*[(<]"  # like init: no keyword before the name; `self.subscript(` is a call | O(1)
SWIFT_BARE_RES = {"init": SWIFT_INIT_RE, "subscript": SWIFT_SUBSCRIPT_RE}  # O(1)
NAME_RE = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*")  # leading dotted identifier | O(1)
NAME_END_RE = re.compile(r"$|[(:<]| ->")  # what may follow an unquoted symbol name; anything else is prose | O(1)
SIG_END_RE = re.compile(r"\s*(?:\(|<(?![\s=])|:(?!//)(?=\s*\S)|->)")  # what follows a name in a signature: `(`, `<`, `: Type` or `->`; not a URL or a lone `label:` | O(1)
DECL_END_RE = re.compile(r"\s*(?:$|[=,{])")  # what may follow a keyword-declared name: the end, `= value`, `{` | O(1)
CALL_RE = re.compile(r"\s*\(\s*(?:[A-Za-z_]\w*\s*:\s*)*\)\s*")  # a call's tail, nothing typed: `()`, `(for:in:)` | O(1)
LIST_GLUE_RE = re.compile(r"[,;&]|\b(?:and|or)\b")  # what joins the spans of a leading list | O(1)
CASE_ITEM_RE = re.compile(r"([A-Za-z_]\w*)\s*(?:\(.*\))?\s*(?:=.*)?")  # one element of a `case` list: `a`, `b(Int)`, `c = 1` | O(1)
DECL_PREFIX_RE = re.compile(r"(?:(?:public|private|internal|fileprivate|open|final|static|export|default|async|abstract|override|mutating|indirect|lazy|convenience|required"  # O(1)
                            r"|struct|class|enum|actor|protocol|typealias|extension|interface|trait|func|fn|def|fun|function|type|let|var|const|case|record|mod)\s+)+")  # leading modifiers and declaration keywords | O(1)
NON_NAME_WORDS = frozenset({"throws", "rethrows", "readonly", "suspend"})  # keywords outside DECL_PREFIX_RE that never name a symbol after a keyword prefix (`async throws`, `public readonly`) (#1319) | O(1)
FILE_SUFFIXES = {e.lstrip(".") for e in DECL_PATTERNS} | {"py", "md", "json", "yml", "yaml", "toml", "txt"}  # a name ending in one is a file name | O(1)
STRING_RE = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'')  # O(1)
DOCS_NOTES: list[str] = []  # tasks with Produces but no code files in the last check_interfaces call | O(1)
AMBIGUOUS_NOTES: list[str] = []  # Produces names matching several owned modules in the last check_interfaces call | O(1)
REMOVED_NOTES: list[str] = []  # Produces items skipped because a committed task removes them, in the last check_interfaces call | O(1)
COMMIT_LINE_RE = re.compile(r"^\s*[-*+]?\s*commit\s+([A-Z]{1,3}\d+[A-Za-z]?)\s+[0-9a-f]{7,40}")  # a copy of commit_task.COMMIT_LINE: commit_task imports pt_review | O(1)
REMOVES_PRODUCER_RE = re.compile(r"\(\s*([A-Z]{1,3}\d+[a-z]?)\s*\)\s*$")  # a trailing `(Tn)`: the producing task | O(1)
REMOVES_PAREN_RE = re.compile(r"\([^()]*\)\s*$")  # any other trailing parenthetical: prose | O(1)
AMBIGUOUS_ITEMS: list[Planned] = []  # the items behind AMBIGUOUS_NOTES, skipped by the comparison | O(1)
DECLARED_NOTES: list[str] = []  # tasks checked by declaration in the last check_interfaces call | O(1)
CONSUMER_EXT = {".html", ".htm", ".js", ".mjs", ".ts", ".jsx", ".tsx", ".vue", ".py"}  # O(1)


class ToolError(Exception):  # O(1)
    """A usage or input error; main() prints it and returns 2."""  # O(1)


# --------------------------------------------------------------------------- plan parsing


@dataclass  # O(1)
class Task:  # O(1)
    id: str  # O(1)
    title: str  # O(1)
    start: int  # O(1)
    end: int  # O(1)
    fields: dict[str, list[str]] = field(default_factory=dict)  # label -> value lines | O(1)

    def owns(self) -> list[str]:  # O(o*m*k) total
        return self._paths("owns")  # O(o*m*k)

    def also_touches(self) -> list[str]:  # O(o*m*k + o^2) total
        owned = set(self.owns())  # O(o*m*k)
        return [path for path in self._paths("also-touches") if path not in owned]  # O(o)

    def _paths(self, label: str) -> list[str]:  # O(o*m*k) total
        out: list[str] = []  # O(1)
        for line in self.fields.get(label, []):  # O(o) iterations
            for tok in split_top(line, ",·"):  # O(m) tokens per field line
                ticked = re.fullmatch(r"`([^`]+)`(?:\s*\(.*\))?", tok.strip())  # a wholly backticked path may hold spaces | O(m)
                tok = ticked.group(1) if ticked else tok.strip().strip("`")  # O(m)
                tok = re.sub(r"\s*\(.*\)\s*$", "", tok.strip())  # O(m)
                if tok and (ticked or " " not in tok) and ("." in tok or "/" in tok):  # O(m)
                    out.extend(expand_braces(tok))  # O(k*m) brace expansion
        return out  # O(1)

    def produces(self) -> list[str]:  # O(p*m) total
        items: list[str] = []  # O(1)
        here = str(Path(__file__).resolve().parent)  # O(1)
        if here not in sys.path:  # O(path entries)
            sys.path.append(here)  # O(1)
        from plan_tools import EG_RE  # lazy: plan_tools imports this module | O(1)
        for line in self.fields.get("produces", []):  # O(p) iterations
            if EG_RE.match(line):  # an `e.g.` example line is not a Produces item | O(m)
                continue  # O(1)
            line = re.sub(r"^\s*[-*]\s+", "", line)  # O(m)
            items.extend(p.strip() for p in line.split("·") if p.strip().strip("`").strip().lower() not in ("", "none", "-", "n/a"))  # none/-/n/a/empty = nothing to check | O(m) per field line
        return items  # O(1)

    def consumes_ids(self) -> set[str]:  # O(m) total
        return set(re.findall(r"\(([A-Z]{1,3}\d+[a-z]?)\)", " ".join(self.fields.get("consumes", []))))  # O(m) join + regex


@dataclass  # O(1)
class Plan:  # O(1)
    path: Path  # O(1)
    lines: list[str]  # O(1)
    tasks: dict[str, Task]  # O(1)
    edges: list[tuple[str, str]]  # O(1)
    headings: list[tuple[int, int, str, int]]  # (line idx, level, title, end idx) | O(1)
    probe_entries: list[str]  # O(1)

    def section_text(self, start: int, end: int) -> str:  # O(end-start) total
        return "\n".join(self.lines[start:end])  # O(end-start)

    def review_focus_span(self) -> tuple[int, int] | None:  # O(H) total
        """(heading line, end) of the first Review Focus section; the packet's spec section leaves it out (#130)."""
        return next(((idx, end) for idx, _lvl, title, end in self.headings if "review focus" in title.lower()), None)  # O(H)

    def review_focus(self) -> str:  # O(H + section lines) total
        span = self.review_focus_span()  # O(H)
        return self.section_text(span[0] + 1, span[1]).strip() if span else ""  # O(section lines)


def split_top(s: str, seps: str) -> list[str]:  # O(m) total
    out, depth, cur = [], 0, []  # O(1)
    for ch in s:  # O(m) iterations
        if ch in "([{":  # O(1)
            depth += 1  # O(1)
        elif ch in ")]}":  # O(1)
            depth = max(0, depth - 1)  # O(1)
        if ch in seps and depth == 0:  # O(1)
            out.append("".join(cur))  # O(1)
            cur = []  # O(len(cur)) join; O(m) over all
        else:  # O(1)
            cur.append(ch)  # O(1)
    out.append("".join(cur))  # O(len(cur)) join
    return [p for p in out if p.strip()]  # O(m)


def expand_braces(s: str) -> list[str]:  # O(k*m) total
    m = re.search(r"\{([^{}]*)\}", s)  # O(m) regex
    if not m:  # O(1)
        return [s]  # O(1)
    out: list[str] = []  # O(m)
    for alt in m.group(1).split(","):  # O(k) iterations
        out.extend(expand_braces(s[: m.start()] + alt.strip() + s[m.end():]))  # O(m) + recursion
    return out  # O(1)


def parse_plan(path: str | Path) -> Plan:  # O(W + L*m + H^2) total
    p = Path(path)  # O(1)
    if not p.is_file():  # O(1) stat
        raise ToolError(f"plan not found: {p}")  # O(1)
    lines = p.read_text(encoding="utf-8").splitlines()  # O(W) file read + split
    fence_marker = ""  # O(1)
    fence_id = [0] * len(lines)  # O(L) list alloc
    fid = 0  # O(1)
    heads: list[tuple[int, int, str]] = []  # O(1)
    import plan_tools as _pt  # lazy: plan_tools imports this module lazily too | O(1)
    refs = _pt.ref_headings(lines, [bool(f) for f in _pt.scan_fences(lines)[0]])  # reference lines | O(L*r)
    for i, line in enumerate(lines):  # O(L) iterations
        m = re.match(r"^\s*(`{3,}|~{3,})", line)  # O(m) per iteration
        if m:  # O(1)
            if not fence_marker:  # O(1)
                fence_marker = m.group(1)  # O(1)
                fid += 1  # O(1)
                fence_id[i] = fid  # O(1)
                continue  # O(1)
            if line.strip().startswith(fence_marker[0] * len(fence_marker)) and set(line.strip()) <= {fence_marker[0]}:  # O(m) per iteration
                fence_id[i] = fid  # O(1)
                fence_marker = ""  # O(1)
                continue  # O(1)
        if fence_marker:  # O(1)
            fence_id[i] = fid  # O(1)
            continue  # O(1)
        hm = re.match(r"^(#{1,6})\s+(.*)$", line)  # O(m) per iteration
        if hm and i not in refs:  # a reference line stays in its task | O(1)
            heads.append((i, len(hm.group(1)), hm.group(2).strip()))  # O(m)
    headings = []  # O(1)
    for n, (i, lvl, title) in enumerate(heads):  # O(H) iterations
        end = len(lines)  # O(1)
        for j, lvl2, _t in heads[n + 1:]:  # O(H) iterations worst, plus O(H) slice copy per heading
            if lvl2 <= lvl:  # O(1)
                end = j  # O(1)
                break  # O(1)
        headings.append((i, lvl, title, end))  # O(1)

    tasks: dict[str, Task] = {}  # O(1)
    for i, lvl, title, end in headings:  # O(H) iterations
        m = TASK_RE.match(lines[i])  # O(m) per iteration
        if m:  # O(1)
            tasks[m.group(1)] = Task(m.group(1), title, i, end)  # O(1)

    probe_entries: list[str] = []  # O(1)
    for tid, t in tasks.items():  # O(n) iterations
        _collect_fields(lines, fence_id, t.start + 1, t.end, t.fields)  # O(task lines * m); O(L) over all tasks
    tasks = {tid: t for tid, t in tasks.items() if re.match(r"T\d", tid) or "owns" in t.fields}  # `### S3 storage` is prose | O(n)
    plan_fields: dict[str, list[str]] = {}  # O(1)
    _collect_fields(lines, fence_id, 0, len(lines), plan_fields)  # O(L*m)
    probe_entries = [v.strip().strip("`").strip() for v in plan_fields.get("probe entry", []) if v.strip()]  # O(entries*m)

    edges: list[tuple[str, str]] = []  # O(1)
    for i, line in enumerate(lines):  # O(L) iterations
        if "%% taskgraph" in line:  # O(m) per iteration
            j = i + 1  # O(1)
            while j < len(lines) and fence_id[j] == fence_id[i]:  # O(fence lines) iterations; O(L) overall
                m = EDGE_RE.search(lines[j])  # O(m) per iteration
                if m:  # O(1)
                    edges.append((m.group(1), m.group(2)))  # O(1)
                j += 1  # O(1)
    return Plan(p, lines, tasks, edges, headings, probe_entries)  # O(1)


def _collect_fields(lines: list[str], fence_id: list[int], start: int, end: int,  # O(range lines * m) total
                    out: dict[str, list[str]]) -> None:  # O(1)
    i = start  # O(1)
    while i < end:  # O(range lines) iterations
        if fence_id[i]:  # O(1) per iteration
            i += 1  # O(m)
            continue  # O(m)
        m = LABEL_RE.match(lines[i])  # O(m) per iteration
        if not m:  # O(m)
            i += 1  # O(m)
            continue  # O(m)
        label = m.group(1).strip().lower()  # O(m)
        vals = [m.group(2).strip()] if m.group(2).strip() else []  # O(m)
        j = i + 1  # O(1)
        while j < end and not fence_id[j] and lines[j].strip() and not LABEL_RE.match(lines[j]) \
                and not lines[j].startswith("#") and re.match(r"^(\s+|[-*]\s+)", lines[j]):  # O(m)
            vals.append(lines[j].strip())  # O(m)
            j += 1  # O(m)
        out.setdefault(label, []).extend(vals)  # O(1)
        i = j  # O(1)


# --------------------------------------------------------------------------- Produces signatures


@dataclass  # O(1)
class Planned:  # O(1)
    task: str  # O(1)
    raw: str  # O(1)
    qual: str  # O(1)
    args_src: str | None  # None => "(...)": params unchecked | O(1)
    ret: str | None  # O(1)
    plan_line: int = 0  # O(1)

    @property  # O(1)
    def parts(self) -> list[str]:  # O(m) total
        return self.qual.split(".")  # O(m)


LIST_ITEM_RE = re.compile(r"^(?:`[^`]*`|[A-Za-z_][\w.]*\s*\((?:[^()`]|\([^()`]*\))*\))\s*(?:,|and\b|or\b|&|\+|/)\s*`")  # a list of backticked names, not one signature with a note | O(1)


def parse_sig(item: str) -> tuple[str, str | None, str | None] | None:  # O(m^2) worst case, O(m) typical
    here = str(Path(__file__).resolve().parent)  # O(1)
    if here not in sys.path:  # O(path entries)
        sys.path.append(here)  # O(1)
    from plan_tools import parse_signature  # lazy: plan_tools imports this module | O(1)
    if LIST_ITEM_RE.match(item.strip()):  # planned_items splits it into its names | O(m)
        return None  # O(1)
    sig = parse_signature(item)  # cuts the `(Tn)` ref and the trailing note | O(m^2) worst case
    if sig is None:  # O(1)
        return None  # O(1)
    name, args = str(sig["name"]), str(sig["args"])  # O(1)
    ret = None if sig["ret"] is None else str(sig["ret"])  # O(m)
    if ret is not None:  # O(1)
        try:  # O(m)
            ast.parse(ret, mode="eval")  # O(m)
        except SyntaxError:  # a return type that is not Python stays unchecked | O(1)
            ret = None  # O(1)
    if args in ("...", "…"):  # O(m)
        return name, None, ret  # O(m)
    try:  # O(m)
        ast.parse(f"def _f({args}): pass")  # O(m)
    except SyntaxError:  # O(m)
        if _bases_only(args) is None:  # a dotted class bases list is not a def list | O(m)
            return None  # O(m)
    return name, args, ret  # O(m)


LONE_TYPE_RE = re.compile(r"[A-Za-z_]\w*(?:<[^>]*>|\[[^\]]*\]|[?!]|\.[A-Za-z_]\w*)*\s*(?:$|[-=(\{\[<|&?!,;])")  # a lone type after `name:`; a second prose word is none | O(1)
NUMBER_RE = re.compile(r"-?\d[\w.]*")  # O(1)
VALUE_WORDS = {"nil", "null", "true", "false", "undefined", "None"}  # O(1)
NOT_VALUE_LEADS = {"some", "any", "inout", "borrowing", "consuming", "sending", "isolated", "each", "repeat", "nonisolated", "suspend"}  # lower-case words that open a type | O(1)
SWIFT_KT = (".swift", ".kt")  # O(1)
UNLABELLED_EXTS = SWIFT_KT + (".ts", ".tsx", ".java", ".cs")  # O(1)


def _top_scan(s: str, sep: str) -> list[int]:  # indexes of `sep` outside brackets and quotes | O(m) total
    out: list[int] = []  # O(1)
    depth, quote, i = 0, "", 0  # O(1)
    angle = 0  # open generic `<`, counted for a `,` split only | O(1)
    while i < len(s):  # O(m) iterations
        c = s[i]  # O(1)
        if quote:  # O(1)
            if c == "\\":  # O(1)
                i += 1  # O(1)
            elif c == quote:  # O(1)
                quote = ""  # O(1)
        elif c in "\"'":  # O(1)
            quote = c  # O(1)
        elif c in "([{":  # O(1)
            depth += 1  # O(1)
        elif c in ")]}":  # O(1)
            depth = max(0, depth - 1)  # O(1)
        elif sep == "," and c == "<" and (s[i - 1:i].isalnum() or s[i - 1:i] == "_") and s[i + 1:i + 2] not in (" ", "="):  # `Name<` opens a generic, `a < b` does not | O(1)
            angle += 1  # O(1)
        elif angle and c == ">" and s[i - 1:i] not in ("-", "="):  # not the `>` of `->` or `=>` | O(1)
            angle -= 1  # O(1)
        elif depth == 0 and not angle and c == sep:  # O(1)
            if sep != "=" or (s[i - 1:i] not in ("<", ">", "!", "=") and s[i + 1:i + 2] not in ("=", ">")):  # O(1)
                out.append(i)  # O(1)
        i += 1  # O(1)
    return out  # O(1)


def _close_paren(s: str, open_at: int) -> int:  # index of the `)` matching s[open_at], or -1 | O(m) total
    depth, quote, i = 0, "", open_at  # O(1)
    while i < len(s):  # O(m) iterations
        c = s[i]  # O(1)
        if quote:  # O(1)
            if c == "\\":  # O(1)
                i += 1  # O(1)
            elif c == quote:  # O(1)
                quote = ""  # O(1)
        elif c in "\"'":  # O(1)
            quote = c  # O(1)
        elif c in "([{":  # O(1)
            depth += 1  # O(1)
        elif c in ")]}":  # O(1)
            depth -= 1  # O(1)
            if depth == 0:  # O(1)
                return i if c == ")" else -1  # O(1)
        i += 1  # O(1)
    return -1  # O(1)


def _is_value(t: str, exts: tuple[str, ...], labelled: bool) -> bool:  # a literal, `.member`, `<placeholder>` or (by language) a lower-case name | O(m)
    t = t.strip()  # O(m)
    if not t or t.startswith("..."):  # `...` elides parameters or spreads a rest one, it is no `.member` | O(m)
        return False  # O(1)
    if t[0] in "\"'.<" or NUMBER_RE.fullmatch(t) or t in VALUE_WORDS:  # O(m)
        return True  # O(1)
    m = NAME_RE.match(t)  # O(m)
    if not m:  # O(1)
        return False  # O(1)
    parts = m.group(0).split(".")  # O(m)
    if exts and all(e in SWIFT_KT for e in exts):  # O(e)
        if len(parts) == 1:  # O(1)
            return parts[0][0].islower() and parts[0] not in NOT_VALUE_LEADS  # O(1)
        return parts[-1][0].islower()  # O(1)
    if exts and all(e in UNLABELLED_EXTS for e in exts) and not labelled:  # O(e)
        return m.end() == len(t) and parts[0][0].islower() and parts[-1][0].islower()  # O(1)
    return False  # O(1)


def _value_slot(slot: str, exts: tuple[str, ...], labelled: bool = False) -> bool:  # one argument slot, or a `name: tail` tail, that passes a value | O(m)
    eq = _top_scan(slot, "=")  # O(m)
    if eq:  # a top-level `= default` is dropped | O(1)
        slot = slot[:eq[0]]  # O(m)
    colons = _top_scan(slot, ":")  # O(m)
    if colons:  # the part after the last colon is the type; an empty one is a selector label | O(1)
        return _is_value(slot[colons[-1] + 1:], exts, True)  # O(m)
    return _is_value(slot, exts, labelled)  # O(m)


def _passes_value(rest: str, name_end: int, sig: re.Match[str], exts: tuple[str, ...], quoted: bool) -> bool:  # O(m) total
    """True when the span is an expression or passes a value (call with a value argument, `name: value`): a use."""
    if rest[sig.end() - 1:sig.end()] == ":":  # `name: tail`; unquoted, prose may follow the type, so its lead decides | O(1)
        tail = rest[sig.end():]  # O(m)
        return _value_slot(tail, exts, True) if quoted else _is_value(tail, exts, True)  # O(m)
    p = name_end  # O(1)
    while p < len(rest) and rest[p] == " ":  # O(m)
        p += 1  # O(1)
    if rest[p:p + 1] == "<":  # generic parameters before the call | O(1)
        depth = 0  # O(1)
        while p < len(rest):  # O(m)
            depth += (rest[p] == "<") - (rest[p] == ">")  # O(1)
            p += 1  # O(1)
            if depth == 0:  # O(1)
                break  # O(1)
    if rest[p:p + 1] != "(":  # O(1)
        return False  # O(1)
    close = _close_paren(rest, p)  # O(m)
    if close < 0:  # O(1)
        return False  # O(1)
    if rest[close + 1:close + 2] in (".", "(", "["):  # a chained call or subscript is an expression | O(1)
        return True  # O(1)
    args = rest[p + 1:close]  # O(m)
    cuts = [-1] + _top_scan(args, ",") + [len(args)]  # O(m)
    return any(_value_slot(args[a + 1:b], exts) for a, b in zip(cuts, cuts[1:]) if args[a + 1:b].strip())  # O(m)


def _span_names(s: str, quoted: bool, exts: tuple[str, ...] = ()) -> list[str]:  # O(m) total
    """The names one backticked span (quoted) or one unquoted item declares; see symbol_names."""
    s = s.strip()  # O(m)
    if DECL_PREFIX_RE.fullmatch(s + " "):  # a span made only of modifiers and declaration keywords (`async let`, `static func`) declares nothing (#1319) | O(m)
        return []  # O(1)
    kw = DECL_PREFIX_RE.match(s)  # O(m)
    rest = s[kw.end():] if kw else s  # O(m)
    if kw and kw.group(0).split()[-1] == "case":  # a case list declares every name in it, and must parse whole | O(m)
        items = [CASE_ITEM_RE.fullmatch(part.strip()) for part in split_top(rest, ",")]  # O(m)
        return [c.group(1) for c in items if c] if items and all(items) else []  # O(m)
    m = NAME_RE.match(rest)  # O(m)
    if not m:  # O(1)
        return []  # O(1)
    if kw and m.group(0) in NON_NAME_WORDS and re.fullmatch(r"\s*(?:->.*)?", rest[m.end():]):  # an effect or modifier keyword ending the span or before a return arrow names nothing; `func suspend()` has a tail (#1319) | O(m)
        return []  # O(1)
    sig = SIG_END_RE.match(rest, m.end())  # O(1)
    if quoted:  # a bare backticked word is prose | O(1)
        ok = sig or (kw and DECL_END_RE.match(rest, m.end()))  # O(1)
    else:  # unquoted: a signature or a declaration whose name looks like a symbol | O(1)
        ok = (NAME_END_RE.match(rest, m.end()) and (sig or kw)  # O(1)
              and (not kw or rest[0].isupper() or rest[m.end():m.end() + 1] in ("(", ":")))  # O(1)
    if ok and not kw and sig:  # keyword-led spans keep their rules | O(m)
        if _passes_value(rest, m.end(), sig, exts, quoted):  # O(m)
            return []  # O(1)
        if not quoted and rest[sig.end() - 1:sig.end()] == ":" and not _lone_type(rest[sig.end():]):  # a `label: prose` lead | O(m)
            return []  # O(1)
    return [m.group(0)] if ok else []  # O(1)


def _lone_type(tail: str) -> bool:  # O(m) total
    t = tail.strip()  # O(m)
    return bool(t) and (t[0] in "[(@" or LONE_TYPE_RE.match(t) is not None)  # O(m)


def _is_use(span: str, before: str) -> bool:  # O(m) total
    """A backticked call (`NSHomeDirectory()`, `urls(for:in:)`: empty parens or bare labels, nothing typed after) that
    prose precedes uses a name, it does not declare one (#102); `before` is the item text ahead of the span."""
    s = span.strip()  # O(m)
    m = NAME_RE.match(s)  # O(m)
    if not m or not CALL_RE.fullmatch(s, m.end()):  # O(m)
        return False  # O(1)
    before = re.sub(r"`[^`]*`", " ", before).strip()  # earlier spans are list members | O(m)
    lead = NAME_RE.match(before)  # an unquoted call leading the item (`Foo.bar() and `Baz()``) is one too | O(m)
    tail = lead and CALL_RE.match(before, lead.end())  # O(m)
    return bool(LIST_GLUE_RE.sub(" ", before[tail.end():] if tail else before).strip())  # O(m)


def symbol_names(item: str, exts: tuple[str, ...] = ()) -> list[str]:  # O(m) total
    """The symbol names a Produces item declares, signatures only (#78): a name counts when `(`, `<`, `: Type` or `->`
    follows it, or a declaration keyword precedes it (`struct Foo`, `func make`); a `case a, b(Int), c = 1` list
    gives every case. A bare name (`xcodebuild`, `NSHomeDirectory`, `Foo.bar`) is prose. The unquoted item's leading
    name is read next to the backticked spans; there a keyword-led name must look like a symbol (capitalised, or
    followed by `(` or `:`) so `class hierarchy` stays prose. A backticked call with nothing typed (`NSHomeDirectory()`,
    `urls(for:in:)`) declares only in the item's leading list of spans; after prose it is a use (#102). A span made only of keywords
    (`async let`, `static func`, `async throws`) declares nothing (#1319)."""
    text = item.strip()  # O(m)
    if re.match(r"behaviou?r:", text, re.I):  # a behaviour item states a rule, it declares nothing | O(m)
        return []  # O(1)
    cands = _span_names(text, False, exts)  # O(m)
    outside = re.sub(r"`[^`]*`", " ", text)  # O(m)
    lead = NAME_RE.match(text)  # O(m)
    glued = bool(lead) and text[lead.end():lead.end() + 1] == ":" and text[lead.end() + 1:lead.end() + 2].strip() != ""  # O(m)
    if glued or "==" in outside or "!=" in outside:  # a statement line (fixture value, comparison), not a signature | O(m)
        cands = []  # O(1)
    for sp in re.finditer(r"`([^`]*)`", text):  # O(s) iterations
        if not _is_use(sp.group(1), text[:sp.start()]):  # O(m)
            cands += _span_names(sp.group(1), True, exts)  # O(m)
    out: list[str] = []  # O(1)
    for name in cands:  # O(c) iterations
        if "." in name and name.rsplit(".", 1)[1].lower() in FILE_SUFFIXES:  # a file name, not a symbol | O(len(name))
            continue  # O(1)
        if name not in out:  # O(c)
            out.append(name)  # O(1)
    return out  # O(1)


def task_exts(plan: Plan, tid: str) -> tuple[str, ...]:  # the code suffixes of a task's owned and Also-touches sources | O(o*m) total
    return tuple(sorted({Path(f).suffix for f in code_owns(plan, tid) + also_code(plan, tid)}))  # O(o)


def planned_items(plan: Plan, task_ids: list[str] | None = None) -> list[Planned]:  # O(n*t + P*m) total
    out: list[Planned] = []  # O(1)
    for tid, t in plan.tasks.items():  # O(n) iterations
        if task_ids is not None and tid not in task_ids:  # O(t) list membership, t <= 2
            continue  # O(1)
        for item in t.produces():  # O(p) iterations per task
            parsed = parse_sig(item)  # O(m) per iteration
            if parsed:  # O(1)
                out.append(Planned(tid, item, parsed[0], parsed[1], parsed[2], t.start + 1))  # O(1)
            elif by_declaration(plan, tid):  # non-Python signature: one name-only Planned per symbol | O(m)
                out.extend(Planned(tid, item, nm, None, None, t.start + 1) for nm in symbol_names(item, task_exts(plan, tid)))  # O(m)
    return out  # O(1)


def _params_from_src(args_src: str) -> list[dict[str, Any]]:  # O(m + p) total
    fn = ast.parse(f"def _f({args_src}): pass").body[0]  # O(m)
    assert isinstance(fn, ast.FunctionDef)  # the source is one `def` | O(1)
    a = fn.args  # O(m)
    out: list[dict[str, Any]] = []  # O(m)

    def add(arg: ast.arg, kind: str, default: ast.expr | None) -> None:  # O(m) per param
        out.append({"name": arg.arg, "kind": kind,  # O(m)
                    "default": ast.unparse(default) if default is not None else None,  # O(m)
                    "ann": ast.unparse(arg.annotation) if arg.annotation else None})  # O(m)

    pos = list(a.posonlyargs) + list(a.args)  # O(m)
    defaults = [None] * (len(pos) - len(a.defaults)) + list(a.defaults)  # O(m)
    for n, (arg, d) in enumerate(zip(pos, defaults)):  # O(p) iterations
        add(arg, "POSITIONAL_ONLY" if n < len(a.posonlyargs) else "POSITIONAL_OR_KEYWORD", d)  # O(m)
    if a.vararg:  # O(m)
        add(a.vararg, "VAR_POSITIONAL", None)  # O(m)
    for arg, d in zip(a.kwonlyargs, a.kw_defaults):  # O(p) iterations
        add(arg, "KEYWORD_ONLY", d)  # O(m)
    if a.kwarg:  # O(m)
        add(a.kwarg, "VAR_KEYWORD", None)  # O(m)
    return out  # O(m)


class _Norm(ast.NodeTransformer):  # O(1)
    def visit_Attribute(self, node: ast.Attribute) -> ast.Name:  # typing.List -> List, http.server.X -> X | O(1) total
        return ast.Name(id=node.attr, ctx=ast.Load())  # O(1)

    def visit_Constant(self, node: ast.Constant) -> ast.AST:  # forward-ref strings | O(m) total
        if isinstance(node.value, str):  # O(m)
            try:  # O(m)
                visited: ast.AST = self.visit(ast.parse(node.value, mode="eval").body)  # O(m)
                return visited  # O(m)
            except SyntaxError:  # O(m)
                return node  # O(m)
        return node  # O(m)


def norm_ann(s: str | None) -> str | None:  # O(m) total
    if s is None:  # O(m)
        return None  # O(m)
    try:  # O(m)
        return ast.unparse(_Norm().visit(ast.parse(s, mode="eval")))  # O(m)
    except SyntaxError:  # O(m)
        return s.strip()  # O(m)


def _bases_only(args_src: str) -> list[str] | None:  # a class bases list of names and dotted names | O(m) total
    try:  # O(m)
        ast.parse(f"def _f({args_src}): pass")  # O(m)
        return None  # a def parameter list is never a bases-only list | O(1)
    except SyntaxError:  # O(m)
        pass  # O(1)
    try:  # O(m)
        node = ast.parse(f"class _C({args_src}): pass").body[0]  # O(m)
    except SyntaxError:  # O(m)
        return None  # O(m)
    if not isinstance(node, ast.ClassDef) or node.keywords or not node.bases:  # O(1)
        return None  # O(1)
    for b in node.bases:  # O(b) iterations
        while isinstance(b, ast.Attribute):  # O(m) iterations
            b = b.value  # O(1)
        if not isinstance(b, ast.Name):  # O(1)
            return None  # O(1)
    return [ast.unparse(b) for b in node.bases]  # O(m)


def _base_names(args_src: str) -> list[str] | None:  # bare names only, read as a base list | O(m + p) total
    try:  # O(m)
        params = _params_from_src(args_src)  # O(m)
    except SyntaxError:  # O(m)
        return _bases_only(args_src)  # O(m)
    if not params or any(x["kind"] != "POSITIONAL_OR_KEYWORD" or x["default"] is not None or x["ann"] for x in params):  # O(p)
        return None  # O(p)
    return [x["name"] for x in params]  # O(p)


def _is_type_expr(n: ast.expr) -> bool:  # a Name, Attribute, Subscript or `|` of those; None allowed inside | O(m) total
    if isinstance(n, (ast.Name, ast.Attribute)):  # O(1)
        return True  # O(1)
    if isinstance(n, ast.Constant):  # O(1)
        return n.value is None  # O(1)
    if isinstance(n, ast.Subscript):  # O(m)
        sl = n.slice  # O(1)
        items = sl.elts if isinstance(sl, ast.Tuple) else [sl]  # O(m)
        return _is_type_expr(n.value) and all(_is_type_expr(i) or (isinstance(i, ast.Constant) and i.value is Ellipsis)  # O(m)
                                              or (isinstance(i, ast.List) and all(_is_type_expr(e) for e in i.elts))  # O(m)
                                              for i in items)  # O(m)
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.BitOr):  # O(1)
        return _is_type_expr(n.left) and _is_type_expr(n.right)  # O(m)
    return False  # O(1)


def _own_aliases(tree: ast.Module) -> dict[str, str]:  # O(B) total
    out: dict[str, str] = {}  # O(1)
    for n in tree.body:  # O(top-level stmts) iterations
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):  # O(1)
            name, value = n.targets[0].id, n.value  # O(1)
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.value is not None \
                and ast.unparse(n.annotation).rsplit(".", 1)[-1] == "TypeAlias":  # O(m)
            name, value = n.target.id, n.value  # O(1)
        else:  # O(1)
            continue  # O(1)
        if not (isinstance(value, ast.Constant) and value.value is None) and _is_type_expr(value):  # O(m)
            out[name] = ast.unparse(value)  # O(m)
    return out  # O(1)


def _import_target(path: Path, node: ast.ImportFrom) -> Path | None:  # O(d) stat calls total
    mod = (node.module or "").replace(".", "/")  # O(m)
    if node.level:  # relative: from the file's folder | O(1)
        base = path.parent  # O(1)
        for _ in range(node.level - 1):  # O(level) iterations
            base = base.parent  # O(1)
        bases = [base]  # O(1)
    else:  # absolute: any ancestor folder or its src/ may be the import root | O(d)
        bases = [x for a in path.parents for x in (a, a / "src")]  # O(d)
    for b in bases:  # O(d) iterations
        for cand in (b / f"{mod}.py", b / mod / "__init__.py"):  # O(2) iterations
            if mod and cand.is_file():  # O(1)
                return cand  # O(1)
    return None  # O(1)


def module_aliases(path: Path) -> dict[str, str]:  # module-level type aliases, one import level | O(B) total
    try:  # O(1)
        tree = ast.parse(Path(path).read_text(encoding="utf-8"))  # O(B)
    except (SyntaxError, OSError, ValueError):  # O(1)
        return {}  # O(1)
    out = _own_aliases(tree)  # O(B)
    for n in tree.body:  # O(top-level stmts) iterations
        if isinstance(n, ast.ImportFrom):  # O(1)
            target = _import_target(Path(path), n)  # O(d)
            if target is None or target.resolve() == Path(path).resolve():  # O(d)
                continue  # O(1)
            try:  # O(1)
                theirs = _own_aliases(ast.parse(target.read_text(encoding="utf-8")))  # O(B)
            except (SyntaxError, OSError, ValueError):  # O(1)
                continue  # O(1)
            for a in n.names:  # O(names) iterations
                if a.name in theirs:  # O(1)
                    out[a.asname or a.name] = theirs[a.name]  # O(1)
    return out  # O(1)


def _expand_aliases(ann: str | None, aliases: dict[str, str]) -> str | None:  # O(5*m*a) total
    if not ann or not aliases:  # O(1)
        return ann  # O(1)
    pat = re.compile(r"(?<![\w.])(" + "|".join(re.escape(k) for k in aliases) + r")(?!\w)")  # O(a)
    for _ in range(5):  # at most 5 rounds | O(1)
        new = pat.sub(lambda m: aliases[m.group(1)], ann)  # O(m)
        if new == ann:  # O(m)
            break  # O(1)
        ann = new  # O(1)
    return ann  # O(1)


def _drop_self(params: list[dict[str, Any]]) -> list[dict[str, Any]]:  # O(p) total
    """PARAMS without a leading `self` or `cls` (#1370): the introspection drops it for a method, a Produces line may keep it."""  # O(1)
    return params[1:] if params and params[0].get("name") in ("self", "cls") else params  # O(p)


def compare_sig(p: Planned, real: dict[str, Any]) -> list[str]:  # O(p^2 + p*m) total
    """Differences between a planned signature and the real one (empty = match)."""  # O(m)
    if not real.get("ok"):  # O(m)
        return [f"{p.qual}: {real.get('error', 'cannot read the real signature')}"]  # O(m)
    if real.get("declared"):  # declared-only: parameters are not compared | O(1)
        return []  # O(1)
    bases = real.get("bases")  # O(1)
    only = _bases_only(p.args_src) if p.args_src is not None else None  # O(m)
    if only and bases is None:  # O(1)
        return [f"{p.qual}: planned base classes ({p.args_src}), but it is not a class"]  # O(m)
    names = _base_names(p.args_src) if bases is not None and p.args_src is not None else None  # O(m)
    if names and bases is not None and (real.get("params") is None or only or all(n.rsplit(".", 1)[-1] in bases for n in names)):  # O(p * b)
        return [f"{p.qual}: base class '{n}' not in its bases ({', '.join(bases)})" for n in names if n.rsplit(".", 1)[-1] not in bases]  # O(p * b)
    if real.get("params") is None:  # existence only | O(1)
        return []  # O(1)
    msgs: list[str] = []  # O(m)
    aliases = real.get("aliases") or {}  # O(1)
    if p.args_src is not None:  # O(m)
        want = _drop_self(_params_from_src(p.args_src))  # O(m)
        have = _drop_self(real["params"])  # O(m)
        wn, hn = [x["name"] for x in want], [x["name"] for x in have]  # O(m)
        for n in wn:  # O(p) iterations
            if n not in hn:  # O(p) list membership
                msgs.append(f"{p.qual}: missing parameter '{n}' (planned {p.raw})")  # O(m)
        for n in hn:  # O(p) iterations
            if n not in wn:  # O(p) list membership
                msgs.append(f"{p.qual}: extra parameter '{n}' not in the plan")  # O(m)
        if not msgs and wn != hn:  # O(m)
            msgs.append(f"{p.qual}: parameter order differs, planned ({', '.join(wn)}) real ({', '.join(hn)})")  # O(m)
        if not msgs:  # O(m)
            for w, h in zip(want, have):  # O(p) iterations
                if w["kind"] != h["kind"]:  # O(m)
                    msgs.append(f"{p.qual}: parameter '{w['name']}' is {h['kind'].lower()}, planned {w['kind'].lower()}")  # O(m)
                if w["default"] is not None:  # O(m)
                    if not h["has_default"]:  # O(m)
                        msgs.append(f"{p.qual}: parameter '{w['name']}' lost its default {w['default']}")  # O(m)
                    elif not _same_default(w["default"], h["default"], h.get("default_src")):  # O(m)
                        shown = (h.get("default_src") or h["default"]) if _dotted(w["default"]) else h["default"]  # O(m)
                        msgs.append(f"{p.qual}: parameter '{w['name']}' default is {shown}, planned {w['default']}")  # O(m)
                wa, ha = norm_ann(_expand_aliases(w["ann"], aliases)), norm_ann(_expand_aliases(h["ann"], aliases))  # O(m)
                if wa and ha and wa != ha:  # O(m)
                    msgs.append(f"{p.qual}: parameter '{w['name']}' annotated {ha}, planned {wa}" + (f" ({w['ann'].strip()})" if w["ann"].strip() != wa else ""))  # O(m)
    wr, hr = norm_ann(_expand_aliases(p.ret, aliases)), norm_ann(_expand_aliases(real.get("returns"), aliases))  # O(m)
    if wr and hr and wr != hr:  # O(m)
        msgs.append(f"{p.qual}: returns {hr}, planned {wr}" + (f" ({p.ret.strip()})" if p.ret and p.ret.strip() != wr else ""))  # O(m)
    return msgs  # O(m)


def _dotted(expr: str | None) -> list[str] | None:  # O(m) total
    """Parts of a plain or dotted name (`metrics.TID` -> ['metrics', 'TID']); None for anything else."""  # O(m)
    if not expr or not expr.strip():  # O(1)
        return None  # O(1)
    try:  # O(m)
        node = ast.parse(expr.strip(), mode="eval").body  # O(m)
    except SyntaxError:  # O(m)
        return None  # O(m)
    parts: list[str] = []  # O(1)
    while isinstance(node, ast.Attribute):  # O(m) iterations
        parts.append(node.attr)  # O(1)
        node = node.value  # O(1)
    if not isinstance(node, ast.Name):  # O(1)
        return None  # O(1)
    parts.append(node.id)  # O(1)
    return parts[::-1]  # O(m)


def _literal_or_call(src: str | None) -> bool:  # O(m) total
    """True when a default's source is a call or a literal (`None`, `-1`, `'x'`, `re.compile('T')`)."""  # O(1)
    if not src or not src.strip():  # O(1)
        return False  # O(1)
    try:  # O(m)
        node = ast.parse(src.strip(), mode="eval").body  # O(m)
    except SyntaxError:  # O(m)
        return False  # O(1)
    if isinstance(node, ast.Call):  # O(1)
        return True  # O(1)
    try:  # O(m)
        ast.literal_eval(src.strip())  # O(m)
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):  # O(m)
        return False  # O(1)
    return True  # O(1)


def _same_default(planned: str, real_repr: str | None, real_src: str | None = None) -> bool:  # O(m) total
    try:  # O(m)
        return repr(ast.literal_eval(planned)) == real_repr  # literal: compare values | O(m)
    except (ValueError, SyntaxError):  # O(m)
        pass  # O(1)
    pn, rn = _dotted(planned), _dotted(real_src)  # O(m)
    if pn and rn:  # a name against a name: compare by the last component | O(1)
        return pn[-1] == rn[-1]  # O(1)
    if pn and _literal_or_call(real_src):  # a planned name against a literal or a call: mismatch | O(m)
        return False  # O(1)
    return True  # not comparable: skipped | O(1)


_INTROSPECT = r'''
import sys, json, importlib, inspect, ast, textwrap
def default_srcs(obj):
    try:
        fn = obj.__init__ if inspect.isclass(obj) else obj
        fn = inspect.unwrap(fn)
        tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
        nodes = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda))]
        nodes = [n for n in nodes if getattr(n, "name", "<lambda>") == fn.__name__]
        if len(nodes) != 1 and not (nodes and not isinstance(nodes[0], ast.Lambda)):
            return {}
        a = nodes[0].args
        pos = list(a.posonlyargs) + list(a.args)
        srcs = {}
        if a.defaults:
            for arg, d in zip(pos[len(pos) - len(a.defaults):], a.defaults):
                srcs[arg.arg] = ast.unparse(d)
        for arg, d in zip(a.kwonlyargs, a.kw_defaults):
            if d is not None:
                srcs[arg.arg] = ast.unparse(d)
        return srcs
    except Exception:
        return {}
def ann(a):
    if a is inspect.Parameter.empty:
        return None
    if isinstance(a, str):
        return a
    if isinstance(a, type):
        return a.__qualname__
    return str(a)
def where(obj):
    file, line = None, 0
    try:
        obj = inspect.unwrap(obj)
        file = inspect.getsourcefile(obj)
        line = inspect.getsourcelines(obj)[1]
    except (TypeError, OSError, ValueError):
        pass
    return file, line
out = []
for mod_name, chain in json.loads(sys.argv[1]):
    r = {"ok": False}
    try:
        obj = importlib.import_module(mod_name)
        parent = None
        for i, name in enumerate(chain):
            parent = obj
            try:
                obj = getattr(obj, name)
            except AttributeError:
                raise AttributeError("%s not found in %s" % (".".join(chain[:i + 1]), mod_name))
        bases = [c.__name__ for c in inspect.getmro(obj)[1:]] if inspect.isclass(obj) else None
        if bases is not None and issubclass(obj, tuple) and hasattr(obj, "_fields"):
            bases.append("NamedTuple")
        if bases is not None and issubclass(obj, dict) and hasattr(obj, "__required_keys__"):
            bases.append("TypedDict")
        try:
            sig = inspect.signature(obj)
        except ValueError:
            if bases is None:
                raise
            sig = None
        if sig is None:
            r = {"ok": True, "params": None, "returns": None, "bases": bases, "file": None, "line": 0}
            r["file"], r["line"] = where(obj)
            out.append(r)
            continue
        params = list(sig.parameters.values())
        srcs = default_srcs(obj)
        if inspect.isclass(parent) and params and params[0].name in ("self", "cls"):
            if not isinstance(inspect.getattr_static(parent, chain[-1]), staticmethod):
                params = params[1:]
        r = {"ok": True, "params": [
            {"name": p.name, "kind": p.kind.name, "has_default": p.default is not p.empty,
             "default": repr(p.default) if p.default is not p.empty else None, "ann": ann(p.annotation),
             "default_src": srcs.get(p.name) if p.default is not p.empty else None}
            for p in params], "returns": ann(sig.return_annotation), "bases": bases, "file": None, "line": 0}
        r["file"], r["line"] = where(obj)
    except BaseException as e:
        r = {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}
    out.append(r)
print("@@SIG@@" + json.dumps(out))
'''  # O(1)


def project_env(root: Path, roots: list[str] | None = None, **extra: str) -> dict[str, str]:  # O(env vars + roots) total
    env = dict(os.environ)  # O(1)
    extra_roots = [str(root / r) for r in (IMPORT_ROOTS if roots is None else roots)]  # O(roots)
    env["PYTHONPATH"] = os.pathsep.join(  # O(1)
        [str(root / "src"), str(root)] + extra_roots + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))  # O(1)
    env["PYTHONDONTWRITEBYTECODE"] = "1"  # O(1)
    env["PYTHONIOENCODING"] = "utf-8"  # O(1)
    env.update(extra)  # O(1)
    return env  # O(1)


def module_name(root: Path, file: Path) -> str:  # O(roots*d) path syscalls total
    file = file.resolve()  # O(d)
    best: tuple[int, list[str]] | None = None  # (base depth, dotted parts): the deepest import root wins | O(1)
    for base in (root / "src", root, *(root / r for r in IMPORT_ROOTS)):  # O(roots) iterations
        b = base.resolve()  # O(d)
        try:  # O(d)
            rel = file.relative_to(b)  # O(d)
        except ValueError:  # O(d)
            continue  # O(d)
        if best is None or len(b.parts) > best[0]:  # O(1)
            best = (len(b.parts), list(rel.with_suffix("").parts))  # O(d)
    if best is None:  # O(1)
        return file.stem  # O(d)
    parts = best[1]  # O(1)
    if parts and parts[-1] == "__init__":  # O(d)
        parts.pop()  # O(d)
    return ".".join(parts)  # O(d)


def find_module_file(root: Path, dotted: str) -> Path | None:  # O(d) stat calls total (4 is_file)
    rel = dotted.replace(".", "/")  # O(d)
    for base in (root / "src", root, *(root / r for r in IMPORT_ROOTS)):  # O(roots) iterations
        for cand in (base / f"{rel}.py", base / rel / "__init__.py"):  # O(2) iterations
            if cand.is_file():  # O(d)
                return cand  # O(d)
    return None  # O(d)


def _top_level_names(path: Path) -> set[str]:  # O(B) read + parse total
    try:  # O(1)
        tree = ast.parse(path.read_text(encoding="utf-8"))  # O(1)
    except (SyntaxError, OSError):  # O(1)
        return set()  # O(1)
    names: set[str] = set()  # O(1)
    for n in tree.body:  # O(top-level stmts) iterations
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):  # O(1)
            names.add(n.name)  # O(1)
        elif isinstance(n, ast.Assign):  # O(1)
            names.update(t.id for t in n.targets if isinstance(t, ast.Name))  # O(1)
    return names  # O(1)


def project_packages(root: Path, plan: Plan, tid: str) -> list[str]:  # O(T*o*d) over all tasks' owned files
    """Top packages of the project's owned non-test .py files, task `tid` first."""  # O(1)
    order = [tid] + [t for t in plan.tasks if t != tid]  # O(T)
    pkgs: list[str] = []  # O(1)
    for t in order:  # O(T) iterations
        for o in plan.tasks[t].owns():  # O(o) iterations
            if not o.endswith(".py") or TEST_PATH_RE.search(o):  # O(d)
                continue  # O(1)
            mod = module_name(root, root / o)  # O(d)
            if "." in mod and mod.split(".")[0] not in pkgs:  # O(P)
                pkgs.append(mod.split(".")[0])  # O(1)
    return pkgs  # O(1)


def _exact_case(f: Path, n: int) -> bool:  # O(n * dir size) listdirs
    """True when the last `n` module components of `f` (plus the .py file or __init__.py) match on-disk case."""  # O(1)
    cur = f  # O(1)
    if f.name == "__init__.py":  # O(1)
        cur = f.parent  # O(1)
    for _ in range(n):  # O(n) iterations
        try:  # O(1)
            if cur.name not in os.listdir(cur.parent):  # O(dir size)
                return False  # O(1)
        except OSError:  # O(1)
            return False  # O(1)
        cur = cur.parent  # O(1)
    return True  # O(1)


def locate(root: Path, plan: Plan, p: Planned) -> tuple[str, list[str], Path | None]:  # O(d^2 + o*B) per item (re-parses owned files)
    """Return (module, attribute chain, defining file) for a planned item."""  # O(d)
    parts = p.parts  # O(d)
    own_py = [root / o for o in plan.tasks[p.task].owns() if o.endswith(".py") and not TEST_PATH_RE.search(o)]  # O(o*m)
    mods = [(f, module_name(root, f)) for f in own_py]  # O(o*d)
    for k in range(len(parts), 0, -1):  # O(d) iterations; the owning task's own modules come first
        name = ".".join(parts[:k])  # O(d)
        hit = [f for f, m in mods if m == name] or [f for f, m in mods if m.endswith("." + name)]  # O(o)
        if len(hit) == 1:  # O(1)
            return module_name(root, hit[0]), parts[k:], hit[0]  # O(d)
        if hit:  # O(1)
            named = [f for f in hit if k < len(parts) and parts[k] in _top_level_names(f)]  # O(o*B)
            if len(named) == 1:  # O(1)
                return module_name(root, named[0]), parts[k:], named[0]  # O(d)
            if p not in AMBIGUOUS_ITEMS:  # O(I)
                AMBIGUOUS_ITEMS.append(p)  # O(1)
                AMBIGUOUS_NOTES.append(f"{p.task} Produces {p.qual}: {name} matches {', '.join(rel_to(root, f) for f in hit)}; write the full module path")  # O(o*d)
            return "", parts, None  # O(1)
    for pkg in project_packages(root, plan, p.task):  # O(P) iterations; project-package prefix before the name as written
        if parts[0] == pkg:  # O(1)
            continue  # O(1)
        for k in range(len(parts) - 1, 0, -1):  # O(d) iterations
            f = find_module_file(root, ".".join([pkg, *parts[:k]]))  # O(d) stats
            if f and _exact_case(f, k + 1):  # O(d*dir size); exact case on case-insensitive filesystems
                return module_name(root, f), parts[k:], f  # O(d)
    for k in range(len(parts) - 1, 0, -1):  # O(d) iterations
        f = find_module_file(root, ".".join(parts[:k]))  # O(d) stats (find_module_file)
        if f:  # O(d)
            return module_name(root, f), parts[k:], f  # O(d)
    owned = [root / o for o in plan.tasks[p.task].owns()  # O(o*m)
             if o.endswith(".py") and not TEST_PATH_RE.search(o)]  # O(d)
    owned += [root / o for o in test_owns(plan, p.task) if o.endswith(".py")]  # owned test helpers after the sources | O(o*m)
    for f in owned:  # O(o) iterations; short module names (`slug.slugify` -> src/sitegen/slug.py) | O(d) per module_name
        mod = module_name(root, f)  # O(d)
        for k in range(len(parts), 0, -1):  # O(d) iterations; full dotted name, or last component for k == 1
            if ".".join(parts[:k]) == mod or (k == 1 and parts[0] == mod.rsplit(".", 1)[-1]):  # O(d)
                return mod, parts[k:], f  # O(d)
    existing = [f for f in owned if f.is_file()]  # O(d)
    for f in existing:  # O(o) iterations
        if parts[0] in _top_level_names(f):  # O(B) re-reads + re-parses the owned file for every planned item
            return module_name(root, f), parts, f  # O(d)
    if existing:  # O(d)
        return module_name(root, existing[0]), parts, existing[0]  # O(d)
    return "", parts, owned[0] if owned else None  # O(d)


def read_real(root: Path, located: list[tuple[str, list[str]]]) -> list[dict[str, Any]]:  # O(P) + 1 subprocess spawn + import time
    todo = [(m, c) for m, c in located if m]  # O(1)
    results: list[dict[str, Any]] = []  # O(1)
    if todo:  # O(1)
        try:  # O(1)
            proc = subprocess.run([pyrun.tree_python(root, "pt_review"), "-c", _INTROSPECT, json.dumps(todo)], cwd=root,  # O(1)
                                  env=project_env(root), capture_output=True, text=True,  # O(1)
                                  encoding="utf-8", errors="replace", timeout=60)  # O(1)
            line = next((ln for ln in proc.stdout.splitlines() if ln.startswith("@@SIG@@")), None)  # O(1)
            results = json.loads(line[7:]) if line else \
                [{"ok": False, "error": f"introspection failed: {proc.stderr.strip()[-200:]}"}] * len(todo)  # O(1)
        except subprocess.TimeoutExpired:  # O(1)
            results = [{"ok": False, "error": "introspection timed out"}] * len(todo)  # O(1)
    for r in results:  # O(P) iterations
        if r.get("ok") and r.get("file"):  # O(1)
            r["aliases"] = module_aliases(Path(r["file"]))  # O(B)
    it = iter(results)  # O(1)
    return [next(it) if m else {"ok": False, "error": "no module found (file missing)"}  # O(1)
            for m, _c in located]  # O(1)


@dataclass  # O(1)
class Mismatch:  # O(1)
    part: int  # O(1)
    file: str  # O(1)
    line: int  # O(1)
    msg: str  # O(1)
    task: str = ""  # O(1)
    producer: str = ""  # part 3: the task that produces the missing name (#1581) | O(1)
    missing: str = ""  # part 3: the missing name the test output names (#1581) | O(1)

    def __str__(self) -> str:  # O(m) total
        return f"MISMATCH part{self.part} {self.file}:{self.line} - {self.msg}"  # O(m)


def rel_to(root: Path, f: str | Path | None) -> str:  # O(d) path syscalls total
    if not f:  # O(d)
        return "?"  # O(d)
    try:  # O(d)
        return Path(f).resolve().relative_to(root.resolve()).as_posix()  # O(d)
    except ValueError:  # O(d)
        return str(f).replace("\\", "/")  # O(d)


def is_test_path(rel: str) -> bool:  # O(m) total
    return bool(TEST_PATH_RE.search(rel)) or "Tests" in rel.split("/")  # O(m)


def source_owns(plan: Plan, tid: str) -> list[str]:  # O(o*m) total
    return [o for o in plan.tasks[tid].owns() if not is_test_path(o)]  # O(o*m)


def code_owns(plan: Plan, tid: str) -> list[str]:  # O(o*m) total
    return [o for o in source_owns(plan, tid) if Path(o).suffix in DECL_PATTERNS or o.endswith(".py")]  # O(o)


def test_owns(plan: Plan, tid: str) -> list[str]:  # O(o*m) total
    return [o for o in plan.tasks[tid].owns() if is_test_path(o) and (Path(o).suffix in DECL_PATTERNS or o.endswith(".py"))]  # O(o)


def also_code(plan: Plan, tid: str, *, tests: bool = False) -> list[str]:  # O(o*m*k) total
    """Also-touches files the declaration search reads, the test files with `tests`, else the sources."""  # O(1)
    return [o for o in plan.tasks[tid].also_touches() if is_test_path(o) == tests and Path(o).suffix in DECL_PATTERNS]  # O(o)


def by_declaration(plan: Plan, tid: str) -> bool:  # O(o*m*k) total
    owned = code_owns(plan, tid)  # O(o*m)
    if not owned and plan.tasks[tid].fields.get("owns"):  # Owns name no code: Also-touches code is never the Python path | O(1)
        owned = also_code(plan, tid)  # O(o*m*k)
    return bool(owned) and not any(o.endswith(".py") for o in owned)  # O(o)


def class_member_lines(lines: list[str]) -> set[int]:  # 0-based indexes of lines directly inside a class body | O(B) total
    members: set[int] = set()  # O(1)
    stack: list[int] = []  # brace depths of open class bodies | O(1)
    depth, pending, nest = 0, False, 0  # nest: open ( and [ across lines | O(1)
    for idx, ln in enumerate(lines):  # O(B) iterations
        if ln.lstrip().startswith(("//", "/*", "*")) and not JS_GENERATOR_RE.match(ln):  # a `*walk() {` generator method is code, a `* text` doc line is not | O(1)
            continue  # O(1)
        code = STRING_RE.sub('""', ln).split("//", 1)[0]  # O(len(ln))
        if stack and depth == stack[-1] and nest == 0:  # a wrapped parameter or array element is no member | O(1)
            members.add(idx)  # O(1)
        if re.search(r"(?<![\w.$])class(?:\s+[\w$]+)?(?:\s+(?:extends|implements)\b[^{;]*)?\s*(?:\{|$)", code):  # a real class head, not a `class:` key or attribute | O(len(code))
            pending = True  # O(1)
        for ch in code:  # O(len(code)) iterations
            if ch == "{":  # O(1)
                depth += 1  # O(1)
                if pending:  # O(1)
                    stack.append(depth)  # O(1)
                    pending = False  # O(1)
            elif ch == ";":  # O(1)
                pending = False  # O(1)
            elif ch in "([":  # O(1)
                nest += 1  # O(1)
            elif ch in ")]":  # O(1)
                nest = max(0, nest - 1)  # O(1)
            elif ch == "}":  # O(1)
                if stack and stack[-1] == depth:  # O(1)
                    stack.pop()  # O(1)
                depth = max(0, depth - 1)  # O(1)
    return members  # O(1)


def find_declaration(root: Path, files: list[str], name: str, *, tests: bool = False) -> tuple[str, int] | None:  # O(F*B) total
    """First (file, line) that declares `name`; comments and strings are ignored, test files only with `tests`."""  # O(1)
    for rel in files:  # O(F) iterations
        pat = DECL_PATTERNS.get(Path(rel).suffix)  # O(1)
        f = root / rel  # O(1)
        if not pat or (is_test_path(rel) and not tests) or not f.is_file():  # O(d)
            continue  # O(1)
        rx = re.compile(SWIFT_BARE_RES[name] if name in SWIFT_BARE_RES and f.suffix == ".swift" else pat.replace("{name}", re.escape(name)))  # a Swift init or subscript has no keyword before its name | O(m)
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()  # O(B)
        field_rx = re.compile(_JS_CLASS_FIELD.replace("{name}", re.escape(name))) if f.suffix in JS_EXTS else None  # O(m)
        members = class_member_lines(lines) if field_rx else set()  # O(B)
        i = 0  # O(1)
        while i < len(lines):  # O(B) iterations over all lines, joined ones included
            ln, start = lines[i], i + 1  # O(1)
            i += 1  # O(1)
            if ln.lstrip().startswith(("//", "#", "*", "/*")) and not (f.suffix in JS_EXTS and JS_GENERATOR_RE.match(ln)):  # a `*walk() {` generator or `#priv() {` method is code, a `* text` doc line is not | O(1)
                continue  # O(1)
            code = STRING_RE.sub('""', ln).split("//", 1)[0]  # O(len(ln))
            if f.suffix == ".swift" and re.search(r"\bcase\b", code):  # a case list wrapped across lines is one declaration | O(len(ln))
                while code.rstrip().endswith(",") and i < len(lines):  # O(lines joined)
                    code += " " + STRING_RE.sub('""', lines[i]).split("//", 1)[0].strip()  # O(len(line))
                    i += 1  # O(1)
            if field_rx and i - 1 in members and field_rx.search(code):  # a class field | O(len(code))
                return rel, start  # O(1)
            if rx.search(code) and not (f.suffix in JS_EXTS and code.count("(") > code.count(")")):  # an open head is judged on its joined text below | O(len(code))
                return rel, start  # O(1)
            if f.suffix in JS_EXTS and code.count("(") > code.count(")"):  # wrapped params or a call: join lines until the parentheses balance | O(1)
                joined, j = code, i  # O(1)
                while joined.count("(") > joined.count(")") and j < len(lines) and j - i < 30:  # O(30) iterations
                    nxt = lines[j]  # O(1)
                    j += 1  # O(1)
                    if nxt.lstrip().startswith(("//", "/*", "*")):  # comment-only line | O(1)
                        continue  # O(1)
                    joined += " " + STRING_RE.sub('""', nxt).split("//", 1)[0].strip()  # O(len(line))
                if rx.search(joined):  # O(len(joined))
                    return rel, start  # O(1)
    return None  # O(1)


def check_declarations(plan: Plan, root: Path, p: Planned) -> list[Mismatch]:  # O(F*B) total
    files = code_owns(plan, p.task) + also_code(plan, p.task)  # O(o*m*k)
    leaf = p.parts[-1]  # O(m)
    tfiles = test_owns(plan, p.task) + also_code(plan, p.task, tests=True)  # O(o*m*k)
    hit = find_declaration(root, files, leaf) or find_declaration(root, tfiles, leaf, tests=True)  # O(F*B)
    if hit:  # O(1)
        return []  # O(1)
    shown = ", ".join(files + tfiles)  # O(m)
    return [Mismatch(1, files[0], 1, f"{p.task} Produces: `{leaf}` not declared in {shown}", p.task)]  # O(1)


def committed_tasks(ledger: Path) -> set[str]:  # O(file size)
    try:  # O(1)
        text = ledger.read_text(encoding="utf-8", errors="replace")  # O(file size)
    except OSError:  # O(1)
        return set()  # O(1)
    return {m.group(1) for m in (COMMIT_LINE_RE.match(ln) for ln in text.splitlines()) if m}  # O(lines)


def removes_entries(plan: Plan) -> list[tuple[str, str, str | None]]:  # O(n*r*m) total
    out: list[tuple[str, str, str | None]] = []  # O(1)
    for tid, t in plan.tasks.items():  # O(n) iterations
        for line in t.fields.get("removes", []):  # O(r) iterations
            for tok in split_top(line, ",·"):  # O(m) iterations
                tok = re.sub(r"^\s*[-*]\s+", "", tok).strip()  # O(m)
                pm = REMOVES_PRODUCER_RE.search(tok)  # O(m)
                producer = pm.group(1) if pm else None  # O(1)
                tok = REMOVES_PAREN_RE.sub("", tok).strip().replace("`", "").strip()  # O(m)
                tok = DECL_PREFIX_RE.sub("", tok, count=1).strip()  # O(m)
                nm = NAME_RE.match(tok)  # O(m)
                if nm and nm.group(0).lower() not in ("none", "n"):  # O(1)
                    out.append((tid, nm.group(0), producer))  # O(1)
    return out  # O(1)


def _removal_hit(p: Planned, remover: str, name: str, producer: str | None) -> bool:  # O(m)
    return p.task != remover and (producer is None or p.task == producer) \
        and (p.qual == name or p.qual.endswith("." + name))  # O(m)


def removes_hits(plan: Plan) -> list[tuple[str, str, str | None, list[str]]]:  # O(E*P*m) total
    items = planned_items(plan)  # O(P*m)
    return [(r, nm, pr, sorted({p.task for p in items if _removal_hit(p, r, nm, pr)}))  # O(P*m)
            for r, nm, pr in removes_entries(plan)]  # O(E) iterations


def removal_of(plan: Plan, p: Planned) -> str | None:  # O(E*m)
    return next((r for r, nm, pr in removes_entries(plan) if _removal_hit(p, r, nm, pr)), None)  # O(E*m)


def check_interfaces(plan: Plan, root: Path, task_ids: list[str] | None,  # O(P*(d^2 + o*B + p^2)) + 1 subprocess total
                     committed: set[str] | None = None) -> tuple[list[Mismatch], int]:  # O(1)
    DECLARED_NOTES.clear()  # O(1)
    AMBIGUOUS_NOTES.clear()  # O(1)
    AMBIGUOUS_ITEMS.clear()  # O(1)
    DOCS_NOTES.clear()  # O(1)
    REMOVED_NOTES.clear()  # O(1)
    DOCS_NOTES.extend(tid for tid, t in plan.tasks.items() if (task_ids is None or tid in task_ids)  # O(n*o)
                      and t.fields.get("owns") and t.produces()  # O(p*m)
                      and not (code_owns(plan, tid) or also_code(plan, tid)))  # O(o*m*k)
    items = [p for p in planned_items(plan, task_ids) if p.task not in DOCS_NOTES]  # O(P)
    if any(t.fields.get("removes") for t in plan.tasks.values()):  # O(n)
        done = committed if committed is not None else committed_tasks(root / ".superlite" / "progress.md")  # O(file size)
        gone = [(p, removal_of(plan, p)) for p in items]  # O(P*E*m)
        REMOVED_NOTES.extend(f"{p.task} Produces {p.qual}: removed by {r}" for p, r in gone if r in done)  # O(P)
        items = [p for p, r in gone if r not in done]  # O(P)
    decl = [p for p in items if by_declaration(plan, p.task)]  # O(P*o)
    if decl:  # O(1)
        out = [m for p in decl for m in check_declarations(plan, root, p)]  # O(P*F*B)
        DECLARED_NOTES.extend(sorted({p.task for p in decl}))  # O(P log P)
        rest = [p for p in items if p not in decl]  # O(P^2)
        locs = [locate(root, plan, p) for p in rest]  # O(1)
        reals = read_real(root, [(m, c) for m, c, _f in locs])  # O(1)
        for p, (mod, chain, f), real in zip(rest, locs, reals):  # O(P) iterations
            for m in ([] if p in AMBIGUOUS_ITEMS else compare_sig(p, real)):  # O(msgs) iterations
                out.append(Mismatch(1, rel_to(root, real.get("file") or f) if (real.get("file") or f) else rel_to(root, plan.path), 1, f"{p.task} Produces: {m}", p.task))  # O(1)
        return out, len(items)  # O(1)
    locs = [locate(root, plan, p) for p in items]  # O(1)
    reals = read_real(root, [(m, c) for m, c, _f in locs])  # O(1)
    out: list[Mismatch] = []  # O(1)
    for p, (mod, chain, f), real in zip(items, locs, reals):  # O(P) iterations
        msgs = [] if p in AMBIGUOUS_ITEMS else compare_sig(p, real)  # O(I)
        if msgs:  # O(1)
            file = rel_to(root, real.get("file") or f) if (real.get("file") or f) else \
                rel_to(root, plan.path)  # O(1)
            line = int(real.get("line") or 1) if real.get("file") else (1 if f else p.plan_line)  # O(1)
            for m in msgs:  # O(msgs) iterations
                out.append(Mismatch(1, file, line, f"{p.task} Produces: {m}", p.task))  # O(1)
    return out, len(items)  # O(1)


# --------------------------------------------------------------------------- data contract (part 2)


@dataclass  # O(1)
class ContractLine:  # O(1)
    method: str  # O(1)
    path: str  # O(1)
    body: object | None  # O(1)
    status: int | None  # O(1)
    shape: object | None  # parsed shape or None | O(1)
    plan_line: int  # O(1)


@dataclass  # O(1)
class Call:  # O(1)
    file: str  # O(1)
    line: int  # O(1)
    method: str  # O(1)
    path: str  # O(1)
    prefix: bool  # O(1)


def parse_shape(text: str) -> object:  # O(m*depth) total
    text = text.strip()  # O(m)
    if text.startswith("{") and text.endswith("}"):  # O(m)
        shape: dict[str, tuple[bool, object]] = {}  # O(m)
        for part in split_top(text[1:-1], ","):  # O(f) iterations over fields
            key, _, typ = part.partition(":")  # O(m)
            key = key.strip().strip("\"'")  # O(m)
            optional = key.endswith("?")  # O(m)
            shape[key.rstrip("?")] = (optional, parse_shape(typ) if typ.strip() else "any")  # O(m)
        return shape  # O(m)
    if "|" in text and not text.startswith(("{", "list[")):  # O(m)
        return ("union", [parse_shape(t) for t in text.split("|")])  # O(m)
    return text.strip("`\"'").lower()  # O(m)


_TYPE_CHECKS = {  # O(1)
    "str": lambda v: isinstance(v, str), "string": lambda v: isinstance(v, str),  # O(1)
    "int": lambda v: isinstance(v, int) and not isinstance(v, bool),  # O(1)
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),  # O(1)
    "float": lambda v: isinstance(v, float) or (isinstance(v, int) and not isinstance(v, bool)),  # O(1)
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),  # O(1)
    "bool": lambda v: isinstance(v, bool), "boolean": lambda v: isinstance(v, bool),  # O(1)
    "list": lambda v: isinstance(v, list), "array": lambda v: isinstance(v, list),  # O(1)
    "dict": lambda v: isinstance(v, dict), "object": lambda v: isinstance(v, dict),  # O(1)
    "null": lambda v: v is None, "none": lambda v: v is None, "any": lambda v: True,  # O(1)
}  # O(1)


def check_shape(value: object, shape: object, where: str = "$") -> list[str]:  # O(size of value + shape), arrays capped at 20 items
    if isinstance(shape, dict):  # O(1)
        if not isinstance(value, dict):  # O(1)
            return [f"{where} is {type(value).__name__}, expected object"]  # O(1)
        probs: list[str] = []  # O(1)
        for key, (optional, sub) in shape.items():  # O(shape keys) iterations
            if key not in value:  # O(1)
                if not optional:  # O(1)
                    probs.append(f"{where} lacks required key '{key}'")  # O(1)
                continue  # O(1)
            probs.extend(check_shape(value[key], sub, f"{where}.{key}"))  # O(1)
        return probs  # O(1)
    if isinstance(shape, tuple) and shape and shape[0] == "union":  # O(1)
        alts = [check_shape(value, s, where) for s in shape[1]]  # O(1)
        return [] if any(not a for a in alts) else [f"{where} matches none of the allowed types"]  # O(1)
    if isinstance(shape, str):  # O(1)
        m = re.match(r"^(?:list|array)\[(.+)\]$", shape)  # O(1)
        if m:  # O(1)
            if not isinstance(value, list):  # O(1)
                return [f"{where} is {type(value).__name__}, expected list"]  # O(1)
            probs = []  # O(1)
            for n, item in enumerate(value[:20]):  # O(20) iterations max
                probs.extend(check_shape(item, parse_shape(m.group(1)), f"{where}[{n}]"))  # O(1)
            return probs  # O(1)
        check = _TYPE_CHECKS.get(shape)  # O(1)
        if check and not check(value):  # O(1)
            return [f"{where} is {type(value).__name__}, expected {shape}"]  # O(1)
    return []  # O(1)


def data_contract(plan: Plan, task_ids: list[str]) -> list[ContractLine]:  # O(L*m + H) total
    ranges = [(plan.tasks[t].start, plan.tasks[t].end) for t in task_ids if t in plan.tasks]  # O(t)
    ranges += [(i, end) for i, _l, title, end in plan.headings  # O(H) iterations
               if "contract" in title.lower() and not TASK_RE.match(plan.lines[i])]  # O(m) per heading
    seen: set[int] = set()  # O(m)
    out: list[ContractLine] = []  # O(m)
    for s, e in ranges:  # O(ranges) iterations
        for i in range(s, e):  # O(range lines) iterations
            if i in seen:  # O(1) set lookup
                continue  # O(m)
            seen.add(i)  # O(m)
            raw = re.sub(r"^\s*[-*]\s+", "", plan.lines[i]).strip().strip("`").strip()  # O(m) per iteration
            m = HTTP_LINE_RE.match(raw)  # O(m) per iteration
            if not m:  # O(m)
                continue  # O(m)
            rest = m.group(3).strip().rstrip("`")  # O(m)
            left, arrow, right = re.split(r"(->|→)", rest, maxsplit=1) if re.search(r"->|→", rest) \
                else (rest, "", "")  # O(m)
            body = None  # O(m)
            if left.strip():  # O(m)
                try:  # O(m)
                    body = json.loads(left.strip())  # O(m)
                except ValueError:  # O(m)
                    body = None  # O(m)
            status, shape = None, None  # O(m)
            sm = re.match(r"^\s*(\d{3})\s*(.*)$", right)  # O(m)
            if sm:  # O(m)
                status = int(sm.group(1))  # O(m)
                if sm.group(2).strip():  # O(m)
                    shape = parse_shape(sm.group(2).strip())  # O(m)
            out.append(ContractLine(m.group(1), m.group(2), body, status, shape, i + 1))  # O(m)
    return out  # O(m)


def _path_clean(p: str) -> tuple[str, bool]:  # O(m) total
    prefix = False  # O(m)
    cut = re.search(r"\$\{|\{\{|[?#]", p)  # O(m)
    if cut:  # O(m)
        prefix = cut.group(0) in ("${", "{{")  # O(m)
        p = p[: cut.start()]  # O(m)
    return p, prefix  # O(m)


def scan_calls(root: Path, files: list[str]) -> list[Call]:  # O(F*B*M) total (line_of rescans text per match)
    calls: list[Call] = []  # O(1)
    for rel in files:  # O(F) iterations
        f = root / rel  # O(1)
        if f.suffix not in CONSUMER_EXT or TEST_PATH_RE.search(rel) or not f.is_file():  # O(d) stat + regex
            continue  # O(1)
        text = f.read_text(encoding="utf-8", errors="replace")  # O(B) file read

        def line_of(pos: int) -> int:  # O(1)
            return text.count("\n", 0, pos) + 1  # O(B) per call, rescans text from start

        for m in re.finditer(r"\bfetch\(\s*([`'\"])(/[^`'\"]*)", text):  # O(B) regex scan; M matches
            nxt = text.find("fetch(", m.end())  # O(gap to next fetch) find
            window = text[m.end(): nxt if nxt != -1 else m.end() + 300][:300]  # O(B) slice copy worst, then [:300]
            mm = re.search(r"method\s*:\s*[`'\"](\w+)", window)  # O(1)
            path, prefix = _path_clean(m.group(2))  # O(1)
            calls.append(Call(rel, line_of(m.start()), (mm.group(1) if mm else "GET").upper(), path, prefix))  # O(B) via line_of
        for m in re.finditer(r"\b(?:axios|requests|session|client|http)\.(get|post|put|patch|delete|head)\(\s*"  # O(B) regex scan; M matches
                             r"f?([`'\"])(?:https?://[^/`'\"]+)?(/[^`'\"]*)", text):  # O(1)
            path, prefix = _path_clean(m.group(3))  # O(1)
            if f.suffix == ".py" and "{" in m.group(3):  # O(1)
                path, prefix = m.group(3).split("{", 1)[0], True  # O(1)
            calls.append(Call(rel, line_of(m.start()), m.group(1).upper(), path, prefix))  # O(B) via line_of
        for m in re.finditer(r"\.request\(\s*(['\"])(\w+)\1\s*,\s*f?(['\"])(/[^'\"]*)", text):  # O(B) regex scan; M matches
            path, prefix = _path_clean(m.group(4))  # O(1)
            calls.append(Call(rel, line_of(m.start()), m.group(2).upper(), path, prefix))  # O(B) via line_of
    return calls  # O(1)


def _segments(path: str) -> list[str]:  # O(m) total
    return [s for s in path.strip("/").split("/")]  # O(m)


def _is_param(seg: str) -> bool:  # O(m) total
    return bool(re.fullmatch(r"\{[^}]*\}|:[\w]+|<[^>]*>", seg))  # O(m)


def call_in_contract(call: Call, contract: list[ContractLine]) -> bool:  # O(C*s) per call, s = path segments
    cs = _segments(call.path)  # O(C) iterations
    for c in contract:  # O(C) iterations
        if c.method != call.method:  # O(s)
            continue  # O(s)
        if call.prefix:  # the call path stops at a template literal, e.g. /api/cells/${ref} | O(s)
            if c.path.startswith(call.path):  # O(s)
                return True  # O(s)
            continue  # O(s)
        ks = _segments(c.path)  # O(s)
        if len(ks) == len(cs) and all(_is_param(k) or k == s for k, s in zip(ks, cs)):  # O(s)
            return True  # O(s)
    return False  # O(s)


_SERVE_SHAPES = r'''
import ast as _sv_ast


_sv_lit = _sv_ast.literal_eval


def _sv_is_lit(n):
    try:
        _sv_lit(n)
        return True
    except Exception:
        return False


def _sv_chain(f, h):
    if isinstance(f, _sv_ast.Name):
        h.name(f)
        return h.get_name(f.id), f.id
    if isinstance(f, _sv_ast.Attribute):
        h.attr(f)
        base, label = _sv_chain(f.value, h)
        return h.get_attr(base, f.attr), label + "." + f.attr
    return h.bad("callee %s" % type(f).__name__)


def _sv_args(call, h):
    for a in call.args:
        _sv_check(a.value if isinstance(a, _sv_ast.Starred) else a, h)
    for k in call.keywords:
        _sv_check(k.value, h)


def _sv_check(n, h):
    if _sv_is_lit(n):
        return
    if isinstance(n, (_sv_ast.List, _sv_ast.Tuple, _sv_ast.Set)):
        for e in n.elts:
            _sv_check(e, h)
    elif isinstance(n, _sv_ast.Dict):
        for k, v in zip(n.keys, n.values):
            if k is None:
                h.bad("dict ** entry")
            _sv_check(k, h)
            _sv_check(v, h)
    elif isinstance(n, _sv_ast.Name):
        h.name(n)
    elif isinstance(n, _sv_ast.Attribute):
        h.attr(n)
        _sv_check(n.value, h)
    elif isinstance(n, _sv_ast.Call):
        callee, label = _sv_chain(n.func, h)
        h.own(callee, label)
        _sv_args(n, h)
    else:
        h.bad(type(n).__name__)


def _sv_parse(args_src, h):
    try:
        tree = _sv_ast.parse("_cap(%s)" % args_src, mode="eval").body
    except SyntaxError as e:
        h.syntax(e.msg)
    if not (isinstance(tree, _sv_ast.Call) and isinstance(tree.func, _sv_ast.Name) and tree.func.id == "_cap"):
        h.bad("not one argument list")
    _sv_args(tree, h)
    return tree
'''  # O(1)

_SERVE_SNIPPET = _SERVE_SHAPES + r'''
def _make_server(target, args_src):
    import ast, importlib, inspect, os, site, sysconfig, types
    mod_name, _, fn_name = target.rpartition(".")
    mod = importlib.import_module(mod_name)
    fn = getattr(mod, fn_name)
    ns = vars(mod)
    _lit = ast.literal_eval
    def _bad(why):
        raise SyntaxError("serve arguments unparsable: %s; write literals, names of %s and calls of the project's own code"
                          % (why, mod_name))
    def _syntax(msg):
        raise SyntaxError("serve arguments unparsable: " + str(msg))
    def _roots():
        found = [v for k, v in sysconfig.get_paths().items() if k in ("stdlib", "platstdlib", "purelib", "platlib")]
        found += site.getsitepackages() if hasattr(site, "getsitepackages") else []
        found += [site.getusersitepackages()] if hasattr(site, "getusersitepackages") else []
        return [os.path.realpath(r) for r in found if r]
    def _own(callee, label):
        f = getattr(inspect.getmodule(callee), "__file__", None)
        rp = os.path.realpath(f) if f else None
        if rp is None or any(rp == r or rp.startswith(r + os.sep) for r in _roots()):
            _bad("%s is not the project's own code" % label)
    def _name(n):
        if n.id.startswith("__") or n.id not in ns:
            _bad("name %r" % n.id)
    def _attr(n):
        if n.attr.startswith("__"):
            _bad("attribute %r" % n.attr)
    hooks = types.SimpleNamespace(bad=_bad, syntax=_syntax, name=_name, attr=_attr, own=_own,
                                  get_name=lambda i: ns[i], get_attr=getattr)
    def _ev(n):
        if _sv_is_lit(n):
            return _lit(n)
        if isinstance(n, ast.List):
            return [_ev(e) for e in n.elts]
        if isinstance(n, ast.Tuple):
            return tuple(_ev(e) for e in n.elts)
        if isinstance(n, ast.Set):
            return {_ev(e) for e in n.elts}
        if isinstance(n, ast.Dict):
            return {_ev(k): _ev(v) for k, v in zip(n.keys, n.values)}
        if isinstance(n, ast.Name):
            return ns[n.id]
        if isinstance(n, ast.Attribute):
            return getattr(_ev(n.value), n.attr)
        p, k = _call_args(n)
        return _ev(n.func)(*p, **k)
    def _call_args(call):
        p, k = [], {}
        for a in call.args:
            if isinstance(a, ast.Starred):
                p.extend(_ev(a.value))
            else:
                p.append(_ev(a))
        for kw_ in call.keywords:
            if kw_.arg is None:
                k.update(_ev(kw_.value))
            else:
                k[kw_.arg] = _ev(kw_.value)
        return p, k
    if args_src is None:
        pos, kw = (), {}
    else:
        tree = _sv_parse(args_src, hooks)
        p, kw = _call_args(tree)
        pos = tuple(p)
    sig = inspect.signature(fn)
    if "port" in sig.parameters and "port" not in kw:
        kw["port"] = 0
    if args_src is None:
        need = [p.name for p in sig.parameters.values() if p.name != "port"
                and p.default is p.empty and p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY)]
        if need:
            raise RuntimeError("serve factory needs arguments %s; write serve=%s(...) in the Probe entry"
                               % (need, target))
    return fn(*pos, **kw), fn
'''  # O(1)

_SV_NS: dict[str, Any] = {}  # the shared shape walker, exec'd once | O(1)


def _module_names(module_file: Path | None) -> tuple[set[str] | None, dict[str, str]]:  # O(file size) total
    """(names the module binds or None when unknown, name -> standard-library top module it imports under that name)."""
    try:  # O(1)
        tree = ast.parse(module_file.read_text(encoding="utf-8")) if module_file is not None else None  # O(file size)
    except (OSError, SyntaxError, ValueError):  # O(1)
        return None, {}  # O(1)
    if tree is None:  # O(1)
        return None, {}  # O(1)
    names: set[str] = set()  # O(1)
    std: dict[str, str] = {}  # O(1)
    for n in ast.walk(tree):  # O(nodes)
        if isinstance(n, ast.Import):  # O(1)
            for al in n.names:  # O(a)
                bound, top = (al.asname or al.name.split(".")[0]), al.name.split(".")[0]  # O(m)
                names.add(bound)  # O(1)
                if top in sys.stdlib_module_names:  # O(1)
                    std[bound] = top  # O(1)
        elif isinstance(n, ast.ImportFrom):  # O(1)
            for al in n.names:  # O(a)
                if al.name == "*":  # O(1)
                    return None, {}  # a star import binds unknown names | O(1)
                names.add(al.asname or al.name)  # O(1)
                if not n.level and n.module and n.module.split(".")[0] in sys.stdlib_module_names:  # O(1)
                    std[al.asname or al.name] = n.module.split(".")[0]  # O(1)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):  # O(1)
            names.add(n.name)  # O(1)
        elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):  # O(1)
            names.add(n.id)  # O(1)
    return names, std  # O(1)


def serve_args_problem(target: str, args_src: str, module_file: Path | None = None) -> str | None:  # O(m + file size) total
    """Why the runtime serve check is certain to refuse these `serve=` arguments, or None. Imports nothing; with the serve
    module's file, a name the module does not bind and a callee imported from the standard library are refused too."""
    if not _SV_NS:  # O(1)
        exec(_SERVE_SHAPES, _SV_NS)  # O(1)
    names, std = _module_names(module_file)  # O(file size)

    class Refused(Exception):  # O(1)
        pass  # O(1)

    def bad(why: str) -> NoReturn:  # O(1)
        raise Refused(why)  # O(1)

    def name(n: ast.Name) -> None:  # O(1)
        if n.id.startswith("__") or (names is not None and n.id not in names):  # O(1)
            bad("name %r" % n.id)  # O(1)

    def attr(n: ast.Attribute) -> None:  # O(1)
        if n.attr.startswith("__"):  # O(1)
            bad("attribute %r" % n.attr)  # O(1)

    def own(_callee: object, label: str) -> None:  # O(1)
        root = label.split(".")[0]  # O(m)
        if root in std:  # O(1)
            bad(f"{root} is imported from the standard library ({std[root]}), not the project's own code")  # O(1)

    h = types.SimpleNamespace(bad=bad, syntax=bad, name=name, attr=attr, own=own, get_name=lambda _i: None, get_attr=lambda _b, _a: None)  # O(1)
    try:  # O(1)
        _SV_NS["_sv_parse"](args_src, h)  # O(m)
    except Refused as e:  # O(1)
        return str(e) or "unparsable"  # O(1)
    return None  # O(1)


_SERVER_RUNNER = _SERVE_SNIPPET + r'''
import sys, json, inspect
spec = json.loads(sys.argv[1])
try:
    srv, fn = _make_server(spec["target"], spec["args"])
    host, port = srv.server_address[:2]
    try:
        fn = inspect.unwrap(fn)
        f, line = inspect.getsourcefile(fn), inspect.getsourcelines(fn)[1]
    except (TypeError, OSError, ValueError):
        f, line = None, 0
    print("@@READY@@" + json.dumps({"host": host, "port": port, "file": f, "line": line}), flush=True)
    srv.serve_forever()
except BaseException as e:
    print("@@ERR@@%s: %s" % (type(e).__name__, e), flush=True)
    sys.exit(3)
'''  # O(1)


def parse_serve(entry: str) -> tuple[str, str | None]:  # O(m) total
    m = re.match(r"^\s*([\w.]+)\s*(?:\((.*)\))?\s*$", entry, re.S)  # O(m)
    if not m:  # O(m)
        raise ToolError(f"bad serve entry: {entry!r}")  # O(m)
    target: str = m.group(1)  # O(m)
    args: str | None = m.group(2)  # O(m)
    return target, args  # O(m)


def parse_probe_entry(text: str) -> dict[str, str]:  # O(m) total
    out: dict[str, str] = {}  # O(m)
    for part in text.split("·"):  # O(entries) iterations; O(m) total
        key, eq, val = part.strip().partition("=")  # O(m)
        key = key.strip().lower()  # O(m)
        if eq and key in ("call", "run", "serve") and val.strip():  # O(m)
            out[key] = val.strip().strip("`").strip()  # O(m)
    return out  # O(m)


class ServerHandle:  # O(1)
    """A real server in its own process (own PID), port 0; killed by PID in close()."""  # O(1)

    def __init__(self, root: Path, target: str, args: str | None, timeout: float = 60.0) -> None:  # O(T/0.05 * X) poll worst + process spawn
        self.tmp = tempfile.mkdtemp(prefix="pt_review_")  # O(1)
        self.out_path = Path(self.tmp) / "out.txt"  # O(1)
        self.err_path = Path(self.tmp) / "err.txt"  # O(1)
        self._out = open(self.out_path, "wb")  # O(1)
        self._err = open(self.err_path, "wb")  # O(1)
        self.proc = subprocess.Popen(  # O(1)
            [pyrun.tree_python(root, "pt_review"), "-c", _SERVER_RUNNER, json.dumps({"target": target, "args": args})],  # O(1)
            cwd=root, env=project_env(root), stdout=self._out, stderr=self._err, stdin=subprocess.DEVNULL)  # O(1)
        self.info: dict[str, Any] | None = None  # O(1)
        self.error: str | None = None  # O(1)
        deadline = time.monotonic() + timeout  # a stepping wall clock must not end the wait | O(1)
        while time.monotonic() < deadline:  # O(T/0.05) polls worst
            self.info, self.error = self._read_out()  # O(X)
            if self.info or self.error or self.proc.poll() is not None:  # O(1)
                break  # O(1)
            time.sleep(0.05)  # O(1) sleep 50 ms
        self.info, self.error = self._read_out()  # a line written after the last poll still counts | O(X)
        if not self.info and not self.error:  # O(1)
            rc = self.proc.poll()  # O(1)
            why = f" in {timeout:g} s" if rc is None else f": exited {rc}"  # O(1)
            tail = self.err_path.read_text(encoding="utf-8", errors="replace").strip()[-200:]  # O(1)
            self.error = "server did not start" + why + (f": {tail}" if tail else "")  # O(1)

    def _read_out(self) -> tuple[dict[str, Any] | None, str | None]:  # O(X) re-reads and re-splits the whole output file
        info: dict[str, Any] | None = None  # O(1)
        error: str | None = None  # O(1)
        text = self.out_path.read_text(encoding="utf-8", errors="replace")  # O(X)
        for ln in text[:text.rfind("\n") + 1].splitlines():  # complete lines only: the child may be mid-write | O(X)
            if ln.startswith("@@READY@@"):  # O(1) per line
                info = json.loads(ln[9:])  # O(1)
            elif ln.startswith("@@ERR@@"):  # O(1)
                error = ln[7:]  # O(1)
        return info, error  # O(1)

    def request(self, method: str, path: str, body: object) -> tuple[int, bytes]:  # O(response size) + network round trip
        info = self.info  # O(1)
        assert info is not None  # the caller checked `info` before any request | O(1)
        host = info["host"] if info["host"] not in ("", "0.0.0.0") else "127.0.0.1"  # O(1)
        conn = http.client.HTTPConnection(host, info["port"], timeout=10)  # O(1)
        try:  # O(1)
            data = None if body is None else json.dumps(body).encode()  # O(1)
            conn.request(method, path, body=data,  # O(1)
                         headers={"Content-Type": "application/json"} if data is not None else {})  # O(1)
            r = conn.getresponse()  # O(1)
            return r.status, r.read()  # O(1)
        finally:  # O(1)
            conn.close()  # O(1)

    def close(self) -> None:  # O(1) kill + rmtree of tmp dir
        try:  # O(1)
            self.proc.kill()  # O(1)
            self.proc.wait(timeout=10)  # O(1)
        except Exception:  # O(1)
            pass  # O(1)
        self._out.close()  # O(1)
        self._err.close()  # O(1)
        shutil.rmtree(self.tmp, ignore_errors=True)  # O(1)


def find_serve(plan: Plan, root: Path, producer: Task) -> tuple[str, str | None] | None:  # O(n + E_p*m + producer items*(d^2 + o*B)) total
    owned_mods = {module_name(root, root / o) for o in producer.owns() if o.endswith(".py")}  # O(o*d)
    entries = []  # O(1)
    for e in plan.probe_entries:  # O(E_p) iterations
        serve = parse_probe_entry(e).get("serve")  # O(m)
        if serve:  # O(m)
            entries.append(parse_serve(serve))  # O(m)
    for target, args in entries:  # O(E_p) iterations
        if target.rpartition(".")[0] in owned_mods:  # O(m)
            return target, args  # O(m)
    if entries:  # O(m)
        return entries[0]  # O(m)
    for p in planned_items(plan, [producer.id]):  # O(n + producer items * d^2)
        if p.ret and "Server" in p.ret:  # O(m)
            mod, chain, _f = locate(root, plan, p)  # O(m)
            if mod and len(chain) == 1:  # O(m)
                return f"{mod}.{chain[0]}", None  # O(m)
    return None  # O(m)


def check_data_contract(plan: Plan, root: Path, producer: Task, consumer: Task  # O(M*C + C*(|response| + network)) + server spawn total
                        ) -> tuple[list[Mismatch], list[str]]:  # O(1)
    notes: list[str] = []  # O(1)
    mm: list[Mismatch] = []  # O(1)
    contract = data_contract(plan, [producer.id, consumer.id])  # O(1)
    if not contract:  # O(1)
        return mm, ["part2 skipped: no data contract lines (METHOD /path -> status {shape}) in the plan"]  # O(1)
    calls = scan_calls(root, consumer.owns())  # O(1)
    for c in calls:  # O(M) iterations
        if not call_in_contract(c, contract):  # O(C*s) scan of every contract line
            shown = c.path + ("..." if c.prefix else "")  # O(1)
            mm.append(Mismatch(2, c.file, c.line, f"consumer {consumer.id} calls {c.method} {shown}, "  # O(1)
                                                  f"which is not in the data contract", consumer.id))  # O(1)
    serve = find_serve(plan, root, producer)  # O(1)
    if not serve:  # O(1)
        notes.append("part2: server not started (no serve= in a Probe entry and no Produces returning a server)")  # O(1)
        return mm, notes  # O(1)
    handle = ServerHandle(root, *serve)  # O(1)
    try:  # O(1)
        if handle.error or not handle.info:  # O(1)
            err = handle.error or "unknown"  # O(1)
            if "needs arguments" in err:  # O(1)
                notes.append(f"part2: server not started: {err}")  # O(1)
            else:  # O(1)
                mm.append(Mismatch(2, rel_to(root, plan.path), producer.start + 1,  # O(1)
                                   f"producer {producer.id} server failed to start: {err}", producer.id))  # O(1)
            return mm, notes  # O(1)
        loc_file = rel_to(root, handle.info["file"]) if handle.info.get("file") else rel_to(root, plan.path)  # O(1)
        loc_line = handle.info.get("line") or 1  # O(1)
        for c in contract:  # O(C) iterations
            path = re.sub(r"\{[^}]*\}|:\w+|<[^>]*>", "x", c.path)  # O(m)
            try:  # O(1)
                status, raw = handle.request(c.method, path, c.body)  # O(|response|) + network round trip, new connection per request
            except Exception as e:  # noqa: BLE001 | O(1)
                mm.append(Mismatch(2, loc_file, loc_line, f"{c.method} {c.path} failed: {type(e).__name__}: {e}",  # O(1)
                                   producer.id))  # O(1)
                continue  # O(1)
            if c.status is not None and status != c.status:  # O(1)
                mm.append(Mismatch(2, loc_file, loc_line,  # O(1)
                                   f"{c.method} {c.path} returned status {status}, contract says {c.status}",  # O(1)
                                   producer.id))  # O(1)
                continue  # O(1)
            if c.shape is not None:  # O(1)
                try:  # O(1)
                    value = json.loads(raw.decode("utf-8", errors="replace"))  # O(1)
                except ValueError:  # O(1)
                    mm.append(Mismatch(2, loc_file, loc_line,  # O(1)
                                       f"{c.method} {c.path} body is not JSON, contract expects a shape",  # O(1)
                                       producer.id))  # O(1)
                    continue  # O(1)
                for prob in check_shape(value, c.shape):  # O(|value| + |shape|) per contract line
                    mm.append(Mismatch(2, loc_file, loc_line, f"{c.method} {c.path}: {prob}", producer.id))  # O(1)
    finally:  # O(1)
        handle.close()  # O(1)
    return mm, notes  # O(1)


# --------------------------------------------------------------------------- consumer tests (part 3)


def _part3_location(root: Path, files: list[str], out: str) -> tuple[str, int]:  # O(X*files + X*d) total
    """The failure location in test output: an owned file, else a file of the project, else files[0]:1."""
    top = root.resolve()  # O(d)
    found: list[tuple[str, int]] = []  # O(1)
    for m in re.finditer(r"^([^\s:]+\.py):(\d+): ", out, re.M):  # O(X)
        path = m.group(1).replace("\\", "/")  # O(m)
        if Path(path).is_absolute():  # O(1)
            try:  # O(1)
                path = Path(path).resolve().relative_to(top).as_posix()  # O(d) path syscalls
            except ValueError:  # outside the project: stdlib or site-packages | O(1)
                continue  # O(1)
        found.append((path, int(m.group(2))))  # O(1)
    for path, line in found:  # O(X)
        if path in files:  # an exact owned path beats another owned path's suffix | O(files)
            return path, line  # O(1)
        for f in files:  # a cmd= run in a subfolder prints a suffix of the owned path | O(files)
            if f.endswith("/" + path):  # O(m)
                return f, line  # O(1)
    return next(((path, line) for path, line in found if ".." not in path.split("/") and (root / path).is_file()),  # `../` may leave the project | O(X) stat calls
                (files[0], 1))  # O(1)


def seam_lock_path() -> Path:  # O(1)
    return state.home() / "locks" / SEAM_LOCK  # O(1)


@contextlib.contextmanager
def seam_lock(exclusive: bool, wait: float, why: list[str] | None = None) -> Generator[bool | None]:  # O(wait / 0.1) lock attempts
    """Hold the seam lock, shared or alone. Yields True when held, False when it stayed busy for `wait` seconds,
    None when it cannot be used: no fcntl, or an OSError, whose text is appended to `why`."""
    fh = None  # O(1)
    held: bool | None = False  # O(1)
    try:  # O(1)
        try:  # O(1)
            import fcntl  # noqa: PLC0415 | O(1) POSIX only: elsewhere the run goes on without the lock
            path = seam_lock_path()  # O(1)
            path.parent.mkdir(parents=True, exist_ok=True)  # O(1)
            fh = open(path, "a", encoding="utf-8")  # noqa: SIM115 | O(1)
            flags = (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB  # O(1)
            deadline = time.monotonic() + wait  # O(1)
            while not held:  # O(wait / 0.1) iterations
                try:  # O(1)
                    fcntl.flock(fh, flags)  # O(1)
                    held = True  # O(1)
                except BlockingIOError:  # O(1)
                    if time.monotonic() >= deadline:  # O(1)
                        break  # O(1)
                    time.sleep(0.1)  # O(1)
        except ImportError:  # O(1)
            held = None  # O(1)
        except OSError as e:  # O(1)
            held = None  # O(1)
            if why is not None:  # O(1)
                why.append(e.strerror or str(e))  # O(1)
        yield held  # O(1)
    finally:  # O(1)
        if fh is not None:  # O(1)
            fh.close()  # O(1) closing releases the lock


MISSING_RES = (  # (pattern, owner group, name group) of a missing-name message (#1581) | O(1)
    (re.compile(r"(?:Type|Object of type) `([\w.]+)` has no attribute `(\w+)`"), 1, 2),  # ty | O(1)
    (re.compile(r'"([\w.]+)" has no attribute "(\w+)"'), 1, 2),  # mypy | O(1)
    (re.compile(r'Cannot access attribute "(\w+)" for class "(?:type\[)?([\w.]+)\]?"'), 2, 1),  # pyright | O(1)
    (re.compile(r'"(\w+)" is not a known attribute of module "([\w.]+)"'), 2, 1),  # pyright, a module | O(1)
    (re.compile(r"(?:type object |module )?'([\w.]+)'(?: object)? has no attribute '(\w+)'"), 1, 2),  # CPython | O(1)
    (re.compile(r"cannot import name '(\w+)' from '([\w.]+)'"), 2, 1),  # CPython ImportError | O(1)
)


def missing_names(out: str) -> list[str]:  # O(X) total
    """The `Owner.name` of each missing attribute or import in test or type-checker output, in output order (#1581)."""
    hits = sorted((m.start(), f"{m.group(own)}.{m.group(nm)}") for rx, own, nm in MISSING_RES for m in rx.finditer(out))  # O(X + h log h)
    return list(dict.fromkeys(name for _, name in hits))  # O(h)


def producer_of(plan: Plan, name: str) -> str | None:  # O(P*m) total
    """The one task whose Produces item is `name` or ends in `.name`; None when no task or several match (#1581)."""
    tasks = {p.task for p in planned_items(plan) if p.qual == name or p.qual.endswith("." + name)}  # O(P*m)
    return next(iter(tasks)) if len(tasks) == 1 else None  # O(1)


def ruling_for(name: str, producer: str, rulings: list[str]) -> str | None:  # O(R*m) total
    """The first ruling that names `name`: a dotted name as a whole token, a bare name in backticks next to the producer id (#1581)."""
    if "." in name:  # O(1)
        pat = re.compile(rf"(?<![\w.]){re.escape(name)}(?!\w|\.\w)")  # O(m)
        return next((r for r in rulings if pat.search(r)), None)  # O(R*m)
    tick, tid = re.compile(rf"`{re.escape(name)}`"), re.compile(rf"\b{re.escape(producer)}\b")  # O(m)
    return next((r for r in rulings if tick.search(r) and tid.search(r)), None)  # O(R*m)


def stays_resolved(root: Path, entries: list[dict[str, Any]], file: str, line: int) -> dict[str, Any] | None:  # O(K) + 1 stat total
    """The location's newest non-verified entry when it is a resolve record of a person, not older than the file (#1581)."""
    newest = next((e for e in reversed(entries) if e.get("kind") != "verified"  # O(K)
                   and e.get("file") == file and e.get("line", 0) == line), None)  # O(1)
    if newest is None or not is_ruling(newest) or newest.get("agent") in ("pt_review", "run_tests"):  # an automatic close never keeps it closed | O(1)
        return None  # O(1)
    epoch = _num(newest.get("epoch"))  # O(1)
    try:  # O(1)
        mtime = (root / file).stat().st_mtime  # O(1)
    except OSError:  # a missing file was not touched since | O(1)
        mtime = 0.0  # O(1)
    return newest if epoch is not None and epoch >= mtime else None  # O(1)


def rerun_consumer_tests(root: Path, consumer: Task, timeout: float, plan: Plan | None = None) -> tuple[list[Mismatch], list[str]]:  # O(X) + at most 2 test subprocesses total
    files = [o for o in consumer.owns() if o.endswith(".py") and TEST_PATH_RE.search(o) and (root / o).is_file()]  # O(1)
    if not files:  # O(1)
        return [], [f"part3 skipped: {consumer.id} owns no existing Python test files"]  # O(1)
    import testcmd  # noqa: PLC0415 | O(1)
    own = testcmd.task_command(" ".join(consumer.fields.get("tests", [])))  # O(m)
    if own:  # the task's own command knows its folder and environment | O(1)
        cmd: str | list[str] = own  # O(1)
    else:  # O(1)
        try:  # O(1)
            base = pyrun.pytest_cmd()  # O(1) resolves pytest interpreter (may probe)
        except pyrun.PytestUnavailable as e:  # O(1)
            return [], [f"part3 skipped: {e}"]  # O(1)
        cmd = [*base, "-q", "-x", "--no-header", "-p", "no:cacheprovider", *files]  # O(1)
    import run_tests  # noqa: PLC0415 | O(1)
    with tempfile.TemporaryDirectory() as tmp:  # O(report files)
        env = project_env(root, SUPERLITE_REAL="1")  # O(env)
        if own:  # as run_tests does: a literal {junit} would write a file of that name into the project | O(1)
            junit = str(Path(tmp) / "junit.xml")  # O(1)
            spec: dict[str, Any] = run_tests.project_spec(root)  # O(m + f)
            env = {k: v for k, v in project_env(root).items() if not k.startswith(run_tests.FLEET_PREFIX)}  # O(env)
            env.update({k: str(v).replace("{junit}", junit) for k, v in (spec.get("env") or {}).items()})  # O(env)
            env["SUPERLITE_REAL"] = "1"  # last: the seam swap is never turned off by config | O(1)
            cmd = own.replace("{junit}", junit)  # O(m)
            setup = (spec.get("setup") or "").strip()  # O(1)
            marker = run_tests.setup_marker(None if root.resolve() == Path.cwd().resolve() else root)  # O(1)
            if setup and not marker.exists():  # once per run directory | O(1)
                try:  # captured to files as run_tests does: a server the setup leaves running holds no pipe | O(1)
                    done = run_tests.run_captured(setup.replace("{junit}", junit), limit=timeout, shell=True, cwd=root, env=env)  # O(X) + setup process
                except run_tests.LimitHit:  # O(1)
                    return [], [f"part3 skipped: {consumer.id} test-cmd.json setup hung (> {timeout:.0f}s)"]  # O(1)
                if done.returncode != 0:  # O(1)
                    sout = (done.stdout or "") + (done.stderr or "")  # O(X)
                    slast = next((ln.strip() for ln in reversed(sout.splitlines()) if ln.strip()), "no output")  # O(X)
                    return [], [f"part3 skipped: {consumer.id} test-cmd.json setup failed (exit {done.returncode}): {slast}"]  # O(1)
                marker.parent.mkdir(parents=True, exist_ok=True)  # O(1)
                marker.write_text("ok\n", encoding="utf-8")  # O(1)

        def attempt() -> tuple[subprocess.CompletedProcess[str] | None, str]:  # O(X) + 1 test subprocess; None = hung
            try:  # O(1)
                if own:  # captured to files as run_tests --task does: a server the cmd= leaves running holds no pipe | O(1)
                    proc = run_tests.run_captured(cmd, limit=timeout, shell=True, cwd=root, env=env)  # O(X) + test process spawn + tree kill on timeout
                else:  # O(1)
                    proc = pyrun.run_tree(cmd, shell=False, cwd=root, env=env,  # O(X) + test process spawn + tree kill on timeout
                                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)  # O(1)
            except (subprocess.TimeoutExpired, run_tests.LimitHit):  # O(1)
                return None, ""  # O(1)
            out = proc.stdout + proc.stderr  # O(X)
            last = next((ln for ln in reversed(out.splitlines()) if ln.strip()), "tests failed" if own else "pytest failed")  # O(X)
            return proc, last.strip()  # O(1)

        notes: list[str] = []  # O(1)

        def locked(exclusive: bool) -> tuple[subprocess.CompletedProcess[str] | None, str, bool]:  # O(attempt) + the lock wait; True = lock held
            why: list[str] = []  # O(1)
            with seam_lock(exclusive, timeout, why) as held:  # O(wait)
                if held is False:  # O(1)
                    notes.append(f"part3: seam rerun lock busy for {timeout:.0f}s; {consumer.id} tests ran without it (#1420)")  # O(1)
                elif why:  # O(1) an unusable lock; a platform without fcntl says nothing
                    notes.append(f"part3: seam rerun lock unusable ({why[0]}); {consumer.id} tests ran without it (#1420)")  # O(1)
                return (*attempt(), held is True)  # O(attempt)

        proc, last, _ = locked(False)  # O(attempt)
        if proc is None or proc.returncode not in (0, 5):  # failed or hung: once more, alone (#1420) | O(1)
            first = (f"hung on the first run (> {timeout:.0f}s)" if proc is None  # O(1)
                     else f"failed on the first run ({last})")  # O(m)
            proc, last, alone = locked(True)  # O(attempt)
            if proc is not None and proc.returncode == 0:  # O(1)
                how = "when rerun alone" if alone else "on a retry"  # O(1)
                notes.append(f"part3: {consumer.id} tests {first}; passed {how} (#1420)")  # O(1)
            elif proc is None or proc.returncode != 5:  # O(1)
                ran = ", the second run alone" if alone else ""  # O(1)
                notes.append(f"part3: {consumer.id} tests failed twice{ran} (#1420)")  # O(1)
    if proc is None:  # O(1)
        return [Mismatch(3, files[0], 1, f"{consumer.id} tests hung (> {timeout:.0f}s) with SUPERLITE_REAL=1",  # O(1)
                         consumer.id)], notes  # O(1)
    if proc.returncode == 0:  # O(1)
        return [], notes  # O(1)
    if proc.returncode == 5:  # O(1)
        what = (f"{consumer.id} cmd= collected no tests (exit 5)" if own  # O(1)
                else f"pytest collected no tests in {', '.join(files)}")  # O(files)
        return [], [*notes, f"part3 skipped: {what}"]  # O(files)
    file, line = _part3_location(root, files, proc.stdout + proc.stderr)  # O(X*files)
    head = f"{consumer.id} tests fail with the real producer (SUPERLITE_REAL=1): "  # O(1)
    mm = Mismatch(3, file, line, f"{head}{last}", consumer.id)  # O(1)
    if plan is not None:  # O(1)
        for name in missing_names(proc.stdout + proc.stderr):  # blame the producing task (#1581) | O(names*P*m)
            owner = producer_of(plan, name)  # O(P*m)
            if owner and owner != consumer.id:  # O(1)
                tail = f"; missing {name} comes from {owner}"  # O(m)
                room = 200 - len(f"seam {owner}↔{consumer.id}: {head}") - len(tail) - len(", not committed yet")  # the logged context is cut at 200 (#1581) | O(m)
                clipped = last if len(last) <= room else last[:max(room - 3, 0)] + "..."  # O(m)
                mm.producer, mm.missing, mm.msg = owner, name, f"{head}{clipped}{tail}"  # O(m)
                break  # O(1)
    return [mm], notes  # O(1)


# --------------------------------------------------------------------------- contract command


def resolve_seam(plan: Plan, seam: str) -> tuple[Task, Task]:  # O(E + m) total
    parts = [s.strip() for s in seam.split(",")]  # O(1)
    if len(parts) != 2 or any(p not in plan.tasks for p in parts):  # O(1)
        raise ToolError(f"--seam needs two task ids that exist in the plan, comma-separated like Ta,Tb, got {seam!r}")  # O(1)
    a, b = parts  # O(1)
    ta, tb = plan.tasks[a], plan.tasks[b]  # O(1)
    if (a, b) in plan.edges or a in tb.consumes_ids():  # O(1)
        return ta, tb  # O(1)
    if (b, a) in plan.edges or b in ta.consumes_ids():  # O(1)
        return tb, ta  # O(1)
    raise ToolError(f"no seam between {a} and {b} (no edge in %% taskgraph, no Consumes tag)")  # O(1)


def append_log(path: Path, entry: dict[str, Any]) -> None:  # O(len(entry)) + file open total
    path.parent.mkdir(parents=True, exist_ok=True)  # O(1)
    with open(path, "a", encoding="utf-8") as fh:  # O(1)
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")  # O(1)


def recheck_after(plan: Plan, root: Path, task: str, log: Path, ledger: Path | None, timeout: float) -> int:  # O(K + W*(X + tests)) total, W waiters
    """Rerun the consumer tests of every seam incident that awaits `task`; a pass appends a `fixed` record, 0 when all closed (#1581)."""
    entries = read_incidents(log)  # O(K)
    newest: dict[tuple[str, int], dict[str, Any]] = {}  # location -> its newest non-verified entry | O(1)
    for e in entries:  # O(K)
        if e.get("kind") != "verified":  # O(1)
            newest[(e["file"], e["line"])] = e  # O(1)
    waiting = [e for e in open_entries(entries, []) if e.get("awaits") == task and newest.get((e["file"], e["line"])) is e]  # O(K*S*F)
    if not waiting:  # O(1)
        print(f"after {task}: no incident awaits it")  # O(1)
        return 0  # O(1)
    committed = committed_tasks(ledger) if ledger else None  # O(file size)
    rc = 0  # O(1)
    for e in waiting:  # O(W) iterations
        where = f"{e['file']}:{e['line']}"  # O(1)
        consumer = plan.tasks.get(str(e.get("task", "")))  # O(1)
        if consumer is None:  # O(1)
            print(f"note: {where} awaits {task} but names no plan task; left open")  # O(1)
            rc = 1  # O(1)
            continue  # O(1)
        mism, notes = rerun_consumer_tests(root, consumer, timeout, plan)  # O(X) + test subprocesses
        for n_ in notes:  # O(notes)
            print(f"note: {n_}")  # O(1)
        skip = next((n_ for n_ in notes if n_.startswith("part3 skipped")), None)  # O(notes)
        if skip:  # a skipped rerun proves nothing: the incident stays open | O(1)
            print(f"SKIP: {where} left open: {skip}")  # O(1)
            rc = 1  # O(1)
        elif not mism:  # O(1)
            append_log(log, {"file": e["file"], "line": e["line"], "agent": "pt_review", "kind": "exception", "resolution": "fixed",  # O(1)
                             "context": f"fixed: {task} committed; {consumer.id} tests pass with the real producer",  # O(1)
                             "time": time.strftime("%H:%M:%S"), "epoch": time.time()})  # O(1)
            print(f"PASS: {where} closed: {task} committed")  # O(1)
        else:  # O(1)
            rc = 1  # O(1)
            for m in mism:  # O(Mm) iterations
                print(m)  # O(1)
                awaits = m.producer and committed is not None and m.producer not in committed  # O(1)
                entry: dict[str, Any] = {"file": m.file, "line": m.line, "agent": "pt_review", "kind": "exception", "confidence": "high",  # O(1)
                                         "context": f"seam {m.producer or task}↔{consumer.id}: {m.msg}{', not committed yet' if awaits else ''}"[:200],  # O(m)
                                         "resolution": "open", "time": time.strftime("%H:%M:%S"), "task": consumer.id, "epoch": time.time()}  # O(1)
                if awaits:  # O(1)
                    entry["awaits"] = m.producer  # O(1)
                append_log(log, entry)  # O(1)
            print(f"FAIL: {where} still open after {task} committed")  # O(1)
    return rc  # O(1)


def cmd_contract(a: argparse.Namespace) -> int:  # O(parts above + Mm file opens) total
    plan = parse_plan(a.plan)  # O(1)
    root = Path(a.root).resolve()  # O(1)
    notes: list[str] = []  # O(1)
    mismatches: list[Mismatch]  # O(1)
    committed = committed_tasks(Path(a.ledger)) if getattr(a, "ledger", None) else None  # O(file size)
    consumer_id = ""  # bound on every path; only a seam run sets it (#1581) | O(1)
    if getattr(a, "after", None):  # O(1)
        if a.seam:  # O(1)
            raise ToolError("--after and --seam exclude each other")  # O(1)
        ledger = Path(a.ledger) if a.ledger else root / ".superlite" / "progress.md"  # O(1)
        return recheck_after(plan, root, a.after.strip(), Path(a.log) if a.log else root / ".superlite" / "incidents.jsonl",  # O(K + W*(X + tests))
                             ledger, a.timeout)  # O(1)
    if a.seam:  # O(1)
        producer, consumer = resolve_seam(plan, a.seam)  # O(1)
        consumer_id = consumer.id  # O(1)
        label = "seam " + "↔".join(s.strip() for s in a.seam.split(","))  # O(m)
        mismatches, n = check_interfaces(plan, root, [producer.id], committed)  # O(1)
        if n == 0:  # O(1)
            notes.append(f"part1: {producer.id} has no parseable Produces signatures")  # O(1)
        notes.extend(f"part1: {t} has no code files; Produces not checked" for t in DOCS_NOTES)  # O(n)
        notes.extend(f"part1: {t}; not checked" for t in REMOVED_NOTES)  # O(n)
        notes.extend(f"part1: {t}" for t in AMBIGUOUS_NOTES)  # O(I)
        if DECLARED_NOTES:  # O(1)
            notes.append(f"part1: {n} Produces name(s) of {', '.join(DECLARED_NOTES)} checked by declaration, parameters unchecked")  # O(1)
        m2, n2 = check_data_contract(plan, root, producer, consumer)  # O(1)
        mismatches += m2  # O(1)
        notes += n2  # O(1)
        m3, n3 = rerun_consumer_tests(root, consumer, a.timeout, plan)  # O(1)
        mismatches += m3  # O(1)
        notes += n3  # O(1)
    else:  # O(1)
        label = "contract"  # O(1)
        mismatches, n = check_interfaces(plan, root, None, committed)  # O(1)
        notes.append(f"part1: {n} Produces signature(s) checked")  # O(1)
        notes.extend(f"part1: {t}; not checked" for t in REMOVED_NOTES)  # O(n)
        notes.extend(f"part1: {t} has no code files; Produces not checked" for t in DOCS_NOTES)  # O(n)
        notes.extend(f"part1: {t}" for t in AMBIGUOUS_NOTES)  # O(I)
        if DECLARED_NOTES:  # O(1)
            notes.append(f"part1: Produces of {', '.join(DECLARED_NOTES)} checked by declaration, parameters unchecked")  # O(1)
    # A seam run always logs: mismatches become incidents, a pass becomes `verified`.
    log = Path(a.log) if a.log else (root / ".superlite" / "incidents.jsonl" if a.seam else None)  # O(1)
    prior = read_incidents(log) if log and mismatches else []  # O(K)
    rulings = ledger_rulings(Path(a.ledger) if getattr(a, "ledger", None) else root / ".superlite" / "progress.md") if log and mismatches else []  # O(file size)
    keep: list[Mismatch] = []  # O(1)
    for m in mismatches if log else []:  # a ruling or a person's resolve record keeps the location out of the log (#1581) | O(Mm*(R*m + K)) total
        named = ruling_for(m.missing, m.producer, rulings) if m.missing else None  # O(R*m)
        rec = None if named else stays_resolved(root, prior, m.file, m.line)  # O(K)
        if ruled({"file": m.file, "line": m.line, "kind": "exception"}, rulings):  # O(R*m)
            notes.append(f"{m.file}:{m.line} not logged: a ruling names the location")  # O(1)
        elif named:  # O(1)
            notes.append(f"{m.file}:{m.line} not logged: ruling: {named}")  # O(m)
        elif rec:  # O(1)
            notes.append(f"{m.file}:{m.line} not logged: resolved before: {rec.get('context', '')}")  # O(m)
        else:  # O(1)
            keep.append(m)  # O(1)
    for n_ in notes:  # O(parts) iterations
        print(f"note: {n_}")  # O(1)
    for m in mismatches:  # O(Mm) iterations
        print(m)  # O(1)
    if mismatches and log and not keep:  # O(1)
        print(f"RULED: {label}: {len(mismatches)} mismatch(es) ruled or resolved before")  # O(1)
        return 0  # O(1)
    if mismatches:  # O(1)
        print(f"FAIL: {label}: {len(mismatches)} mismatch(es)")  # O(1)
        if log:  # O(1)
            gone = superseded(prior)  # a fixed location's old open entries must not hide the mismatch coming back | O(K)
            known = [e for e in prior if e.get("agent") == "pt_review" and (e["file"], e.get("line", 0)) not in gone  # O(K)
                     and str(e.get("resolution", "")).lower() not in RESOLVED]  # O(K)
            for m in keep:  # O(Mm) iterations
                awaits = m.producer and committed is not None and m.producer not in committed  # the producing task is not committed yet (#1581) | O(1)
                lbl = f"seam {m.producer}↔{consumer_id}" if a.seam and m.producer else label  # O(1)
                ctx = f"{lbl}: {m.msg}{', not committed yet' if awaits else ''}"[:200]  # O(m)
                if any(e["file"] == m.file and (str(e.get("context", "")).endswith(m.msg) or  # O(K) duplicate of an open incident
                                                str(e.get("context", "")) == ctx) for e in known):  # O(K)
                    continue  # O(1)
                entry: dict[str, Any] = {"file": m.file, "line": m.line, "context": ctx,  # O(1)
                                         "agent": "pt_review", "kind": "exception", "confidence": "high",  # O(1)
                                         "resolution": "open", "time": time.strftime("%H:%M:%S")}  # O(1)
                if a.seam:  # every seam entry names its consumer task and its time (#1581) | O(1)
                    entry.update({"task": consumer_id, "epoch": time.time()})  # O(1)
                if awaits:  # O(1)
                    entry["awaits"] = m.producer  # `contract --after` closes it when that task commits (#1581) | O(1)
                append_log(log, entry)  # O(file open) per mismatch: append_log reopens the log each time
                known.append({"file": m.file, "context": ctx})  # same mismatch twice in one run logs once | O(1)
        if log and getattr(a, "ledger", None):  # a producer that committed while this run wrote its entry is not missed (#1581) | O(1)
            now = committed_tasks(Path(a.ledger))  # O(file size)
            waited = sorted({e["awaits"] for e in read_incidents(log) if e.get("awaits")} & (now - (committed or set())))  # O(K)
            for t in waited:  # O(W) iterations
                recheck_after(plan, root, t, log, Path(a.ledger), a.timeout)  # O(K + W*(X + tests))
        return 1  # O(1)
    print(f"PASS: verified: {label}")  # O(1)
    if log and a.seam:  # O(1)
        append_log(log, {"file": "", "line": 0, "context": f"verified: {label}", "agent": "pt_review",  # O(1)
                         "kind": "verified", "time": time.strftime("%H:%M:%S")})  # O(1)
    return 0  # O(1)


# --------------------------------------------------------------------------- adapter command

_ADAPTER_MARK = "Probe adapter, generated by pt_review.py adapter"  # O(1)
_ADAPTER_HEAD = '''"""Probe adapter, generated by pt_review.py adapter from the plan's Probe entry lines.
Do not edit; regenerate. Entry kinds: call(text) -> value, run(args, stdin) -> (rc, out, err),
request(method, path, body) -> (status, json)."""
from __future__ import annotations

import importlib
import inspect
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

ROOT = (Path(__file__).resolve().parent / __REL_ROOT__).resolve()
IMPORT_ROOTS = __IMPORT_ROOTS__
for _p in (ROOT / "src", ROOT, *(ROOT / _r for _r in IMPORT_ROOTS)):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

ENTRIES = __ENTRIES__
PLAN = __PLAN__
KINDS = __KINDS__


def _entry(kind, package=None):
    for e in ENTRIES:
        if kind in e and (package is None or e["package"] == package):
            return e
    raise LookupError("no %s entry%s in the plan's Probe entry lines" % (kind, " for " + package if package else ""))
'''  # O(1)

_ADAPTER_CALL = '''

def _resolve(dotted):
    parts = dotted.split(".")
    for k in range(len(parts), 0, -1):
        prefix = ".".join(parts[:k])
        try:
            obj = importlib.import_module(prefix)
        except ModuleNotFoundError as exc:
            if exc.name and prefix.startswith(exc.name):
                continue
            raise
        parent = None
        for name in parts[k:]:
            parent, obj = obj, getattr(obj, name)
        return obj, parent
    raise ImportError(dotted)


class SetupError(Exception):
    """The plan's Probe entry cannot be exercised as written; probe_run reports it as `setup-error`, never as a crash."""
    probe_setup_error = True


def call(text, package=None):
    """Library entry: import the planned target and call it with `text`."""
    target = _entry("call", package)["call"]
    obj, parent = _resolve(target)
    if inspect.isclass(parent) and inspect.isfunction(obj) and not isinstance(
            inspect.getattr_static(parent, obj.__name__, None), (staticmethod, classmethod)):
        obj = getattr(parent(), obj.__name__)
    try:
        sig = inspect.signature(obj)
    except (TypeError, ValueError):
        sig = None
    if sig is not None:
        try:
            sig.bind(text)
        except TypeError as exc:
            raise SetupError("call=%s cannot take the probe's one argument (%s); the plan's call= entry must name a function with one required parameter" % (target, exc)) from None
    return obj(text)
'''  # O(1)

_ADAPTER_RUN = '''
import atexit
import shutil
import site
import tempfile

SANDBOX_DROP = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN", "GH_CONFIG_DIR", "SSH_AUTH_SOCK", "SSH_AGENT_PID", "GIT_ASKPASS", "SSH_ASKPASS", "GIT_CONFIG_GLOBAL")
_SANDBOX = []
_USER_BASE = site.getuserbase()


def _sandbox():
    """Scratch (home, cwd), made once per process: under the probe worker's folder when it names one."""
    if not _SANDBOX:
        box = os.environ.get("SUPERLITE_PROBE_SANDBOX")
        if box and os.path.isdir(box):
            top = tempfile.mkdtemp(prefix="run-", dir=box)
        else:
            top = tempfile.mkdtemp(prefix="probe-run-")
            atexit.register(shutil.rmtree, top, True)
        home, cwd = os.path.join(top, "home"), os.path.join(top, "cwd")
        os.mkdir(home)
        os.mkdir(cwd)
        _SANDBOX.append((home, cwd))
    return _SANDBOX[0]


def _sandbox_env(home, cwd):
    env = {k: v for k, v in os.environ.items() if k not in SANDBOX_DROP and k != "OLDPWD"}
    env.setdefault("PYTHONUSERBASE", _USER_BASE)
    env.update(HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"), XDG_CACHE_HOME=os.path.join(home, ".cache"),
               XDG_DATA_HOME=os.path.join(home, ".local", "share"), XDG_STATE_HOME=os.path.join(home, ".local", "state"),
               PWD=cwd, GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1")
    if os.name == "nt":
        env.update(USERPROFILE=home, APPDATA=os.path.join(home, "AppData", "Roaming"), LOCALAPPDATA=os.path.join(home, "AppData", "Local"))
    return env


def _rooted(cmd):
    """The planned command's own path tokens made absolute against ROOT (the scratch cwd is not the tree)."""
    def fix(tok, first=False):
        if os.path.isabs(tok) or tok.startswith("-"):
            return tok
        if "/" in tok or os.sep in tok or (not first and (ROOT / tok).is_file()):
            return str(ROOT / tok)
        return tok
    out = []
    for i, tok in enumerate(cmd):
        if i and cmd[i - 1] == "-c":
            out.append(tok)
        elif tok.startswith("--") and "=" in tok:
            name, _, val = tok.partition("=")
            out.append(name + "=" + fix(val))
        else:
            out.append(fix(tok, i == 0))
    return out


def run(args=(), stdin="", package=None, timeout=10):
    """CLI entry: execute the planned command with extra args in a scratch HOME and working folder without credential variables; returns (rc, stdout, stderr)."""
    cmd = shlex.split(_entry("run", package)["run"], posix=(os.name != "nt"))
    if cmd and cmd[0] in ("python", "python3", "py"):
        cmd[0] = sys.executable
    cmd = _rooted(cmd)
    if isinstance(args, str):
        args = shlex.split(args, posix=(os.name != "nt"))
    home, cwd = _sandbox()
    env = _sandbox_env(home, cwd)
    env.update(PYTHONIOENCODING="utf-8", PYTHONPATH=os.pathsep.join(
        [str(ROOT / "src"), str(ROOT)] + [str(ROOT / r) for r in IMPORT_ROOTS]
        + ([os.environ["PYTHONPATH"]] if os.environ.get("PYTHONPATH") else [])))
    data = stdin if isinstance(stdin, bytes) else stdin.encode("utf-8", "surrogateescape")
    p = subprocess.run(cmd + list(args), input=data, capture_output=True, cwd=cwd, env=env, timeout=timeout)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")
'''  # O(1)

_ADAPTER_SERVE = '''
import http.client
import threading

_SERVERS = {}
''' + _SERVE_SNIPPET + '''

def _server(package=None):
    e = _entry("serve", package)
    key = e["package"]
    if key not in _SERVERS:
        target, args = e["serve"]
        srv, _fn = _make_server(target, args)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        _SERVERS[key] = srv
    return _SERVERS[key]


def start_server(package=None):
    """For probe_run and the regression tests: start the serve entry on port 0, return (port, stop)."""
    srv = _server(package)
    key = _entry("serve", package)["package"]

    def stop():
        _SERVERS.pop(key, None)
        srv.shutdown()
        srv.server_close()

    return srv.server_address[1], stop


def request(method, path, body=None, package=None, timeout=10):
    """Server entry: one shared server per process on port 0; returns (status, json-or-text)."""
    srv = _server(package)
    host, port = srv.server_address[:2]
    conn = http.client.HTTPConnection(host if host not in ("", "0.0.0.0") else "127.0.0.1", port, timeout=timeout)
    try:
        if body is None or isinstance(body, bytes):
            data = body
        elif isinstance(body, str):
            data = body.encode("utf-8", "surrogatepass")
        else:
            data = json.dumps(body).encode()
        conn.request(method, path, body=data, headers={"Content-Type": "application/json"} if data else {})
        r = conn.getresponse()
        raw = r.read().decode("utf-8", "replace")
    finally:
        conn.close()
    try:
        return r.status, json.loads(raw)
    except ValueError:
        return r.status, raw


def close():
    for srv in list(_SERVERS.values()):
        srv.shutdown()
        srv.server_close()
    _SERVERS.clear()
'''  # O(1)


def plan_entries(plan: Plan) -> list[dict[str, Any]]:  # O(E_p*m) total
    """The plan's Probe entry lines as the adapter records them (`ENTRIES`); probe_run compares the two to spot a stale adapter."""
    entries: list[dict[str, Any]] = []  # O(1)
    for text in plan.probe_entries:  # O(E_p) iterations
        parsed = parse_probe_entry(text)  # O(1)
        if not parsed:  # O(1)
            continue  # O(1)
        first = parsed.get("call") or parsed.get("serve") or parsed.get("run", "")  # O(1)
        first = re.sub(r"^(?:\S*[/\\])?(python3?|py)\s+-m\s+", "", first.split("(")[0].strip())  # O(1)
        word = re.split(r"[/\\]", (first.split() or [""])[0])[-1].split(".")[0]  # O(1)
        entry: dict[str, Any] = {"package": word or f"p{len(entries)}"}  # O(1)
        if "call" in parsed:  # O(1)
            entry["call"] = parsed["call"]  # O(1)
        if "run" in parsed:  # O(1)
            entry["run"] = parsed["run"]  # O(1)
        if "serve" in parsed:  # O(1)
            entry["serve"] = list(parse_serve(parsed["serve"]))  # O(1)
        entries.append(entry)  # O(1)
    return entries  # O(1)


def build_adapter(plan: Plan, out: Path, root: Path) -> str:  # O(E_p*m + template size) total
    entries = plan_entries(plan)  # O(E_p*m)
    if not entries:  # O(1)
        raise ToolError("no `Probe entry:` lines with call=/run=/serve= found in the plan")  # O(1)
    kinds = [k for k in ("call", "run", "serve") if any(k in e for e in entries)]  # O(3*E_p)
    rel_root = os.path.relpath(root, out.parent.resolve()).replace("\\", "/")  # O(1)
    src = _ADAPTER_HEAD.replace("__REL_ROOT__", repr(rel_root)).replace("__IMPORT_ROOTS__", repr(list(IMPORT_ROOTS))).replace("__ENTRIES__", repr(entries)) \
        .replace("__PLAN__", repr(str(plan.path.resolve()))).replace("__KINDS__", repr(["request" if k == "serve" else k for k in kinds]))  # O(1)
    if "call" in kinds:  # O(1)
        src += _ADAPTER_CALL  # O(1)
    if "run" in kinds:  # O(1)
        src += _ADAPTER_RUN  # O(1)
    if "serve" in kinds:  # O(1)
        src += _ADAPTER_SERVE  # O(1)
    return src  # O(1)


def cmd_adapter(a: argparse.Namespace) -> int:  # O(template size) + file write total
    plan = parse_plan(a.plan)  # O(1)
    root = Path(a.root).resolve()  # O(1)
    out = Path(a.out) if a.out else root / ".superlite" / "probes" / "adapter.py"  # O(1)
    if not any(parse_probe_entry(t) for t in plan.probe_entries):  # O(E_p)
        if out.is_file() and _ADAPTER_MARK in out.read_text(encoding="utf-8", errors="replace")[:200]:  # only a file this tool wrote | O(1)
            out.unlink()  # O(1)
            print(f"adapter: no Probe entry lines; removed stale {out.name}")  # O(1)
        else:  # O(1)
            print("adapter: no Probe entry lines; probes skipped")  # O(1)
        return 0  # O(1)
    out.parent.mkdir(parents=True, exist_ok=True)  # O(1)
    src = build_adapter(plan, out, root)  # O(1)
    compile(src, str(out), "exec")  # O(1)
    out.write_text(src, encoding="utf-8", newline="\n")  # O(1)
    print(f"wrote {out}")  # O(1)
    return 0  # O(1)


# --------------------------------------------------------------------------- packet command


def norm_path(root: Path, file: str) -> str:  # O(m + d) path syscalls total
    """A repo-relative path: the root prefix and `./` dropped, a doubled leading folder (`pkg/pkg/x`) resolved once when only the shorter path exists."""
    f = str(file).replace("\\", "/")  # O(m)
    if f in ("", "-"):  # O(1)
        return f  # O(1)
    f = _rel(f, root)  # O(m)
    parts = f.split("/")  # O(m)
    k = len(parts) // 2  # O(1)
    while k >= 1:  # O(d) iterations
        if parts[:k] == parts[k:2 * k] and not (root / "/".join(parts)).exists() and (root / "/".join(parts[k:])).exists():  # O(d)
            parts = parts[k:]  # O(d)
            k = len(parts) // 2  # O(1)
        else:  # O(1)
            k -= 1  # O(1)
    return "/".join(parts)  # O(m)


def on_disk(root: Path, file: str) -> bool:  # O(1) stat calls
    """`-` and an empty file name stand for no file; any other must be a file under the root or its src folder."""
    if file in ("", "-"):  # O(1)
        return True  # O(1)
    return (root / file).exists() or (root / "src" / file).exists()  # a directory counts as present | O(1)


def split_gone(root: Path, entries: list[dict[str, Any]], changed: set[str] | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:  # O(K*F)
    """(kept, gone): verified entries are always kept; an entry whose file is missing but is the one changed path ending in `/file` is rewritten to it."""
    kept: list[dict[str, Any]] = []  # O(1)
    gone: list[dict[str, Any]] = []  # O(1)
    for e in entries:  # O(K) iterations
        f = str(e["file"])  # O(1)
        if e.get("kind") == "verified" or on_disk(root, f) or f in (changed or ()):  # a file this run's diff deleted is still an open finding | O(1)
            kept.append(e)  # O(1)
            continue  # O(1)
        hits = [c for c in (changed or ()) if c.endswith("/" + f.lstrip("/"))]  # O(F)
        if len(hits) == 1:  # O(1)
            kept.append({**e, "file": hits[0]})  # O(1)
        else:  # O(1)
            gone.append(e)  # O(1)
    return kept, gone  # O(1)


def ledger_rulings(path: Path) -> list[str]:  # O(file size) total
    """The text of every `- Ruling:` line of the ledger."""
    if not path.is_file():  # O(1)
        return []  # O(1)
    out: list[str] = []  # O(1)
    for ln in path.read_text(encoding="utf-8", errors="replace").splitlines():  # O(L) iterations
        m = re.match(r"\s*[-*]\s*Ruling:\s*(.+)", ln)  # O(m)
        if m:  # O(1)
            out.append(m.group(1).strip())  # O(m)
    return out  # O(L)


def ruled(entry: dict[str, Any], rulings: list[str]) -> bool:  # O(R*m) total
    """A ledger ruling names the entry's `file:line` (no digit after the line) or, for a test failure, its `file::test`."""
    file, line = str(entry.get("file", "")), entry.get("line", 0)  # O(1)
    if file in ("", "-"):  # O(1)
        return False  # O(1)
    pats = [rf"(?<![\w./-]){re.escape(file)}:{line}(?!\d)"]  # O(m)
    tid = str(entry.get("context", "")).split(": ", 1)[0]  # O(m)
    if entry.get("kind") == "test-failure" and "::" in tid and tid.startswith(file):  # O(1)
        pats.append(rf"(?<![\w./-]){re.escape(tid)}(?!\w)")  # O(m)
    return any(re.search(pt_, r) for r in rulings for pt_ in pats)  # O(R*m)


def killed(summary: dict[str, Any]) -> bool:  # O(1)
    """A run that was stopped or killed (its `error` says so): no result."""
    err = str(summary.get("error") or "")  # O(1)
    return bool(err) and ("stopped by" in err or "were killed" in err or "SIGTERM" in err)  # O(1)


def norm_summary(d: dict[str, Any], root: Path) -> dict[str, Any]:  # O(F*m) total
    """A copy of a test summary whose `files` keys and failure file parts went through norm_path."""
    out = dict(d)  # O(F)
    if isinstance(d.get("files"), dict):  # O(1)
        out["files"] = {norm_path(root, k): v for k, v in d["files"].items()}  # O(F*m)
    if isinstance(d.get("failures"), list):  # O(1)
        out["failures"] = [norm_path(root, str(f).split("::", 1)[0]) + "::" + str(f).split("::", 1)[1] if "::" in str(f) else f for f in d["failures"]]  # O(F*m)
    return out  # O(1)


def read_incidents(path: Path, root: Path | None = None) -> list[dict[str, Any]]:  # O(file size) total, single pass
    out: list[dict[str, Any]] = []  # O(m)
    if path.is_file():  # O(m)
        for ln in path.read_text(encoding="utf-8", errors="replace").splitlines():  # O(K) iterations
            ln = ln.strip()  # O(m)
            if not ln:  # O(m)
                continue  # O(m)
            try:  # O(m)
                e = json.loads(ln)  # O(m) per iteration
            except ValueError:  # O(m)
                continue  # O(m)
            if isinstance(e, dict) and "file" in e:  # O(m)
                e["file"] = str(e.get("file", "")).replace("\\", "/")  # O(m)
                if root is not None:  # O(m)
                    e["file"] = norm_path(root, e["file"])  # O(m)
                try:  # O(m)
                    e["line"] = int(e.get("line") or 0)  # O(m)
                except (TypeError, ValueError):  # O(m)
                    e["line"] = 0  # O(m)
                out.append(e)  # O(m)
    return out  # O(m)


def excerpt(root: Path, file: str, line: int, ctx: int = 12) -> str:  # O(B) per call (re-reads whole file every call)
    f = root / file  # O(1)
    if not f.is_file():  # O(1)
        f = root / "src" / file  # O(1)
    if not f.is_file():  # O(1)
        return "(file not found)"  # O(1)
    lines = f.read_text(encoding="utf-8", errors="replace").splitlines()  # O(B) read whole file + splitlines
    if line <= 0:  # O(1)
        lo, hi = 1, min(len(lines), 2 * ctx + 1)  # O(1)
    else:  # O(1)
        lo, hi = max(1, line - ctx), min(len(lines), line + ctx)  # O(1)
    rows = []  # O(1)
    for n in range(lo, hi + 1):  # O(ctx) iterations
        mark = ">" if n == line else " "  # O(1)
        rows.append(f"{mark}{n:>4} | {clip_text(lines[n - 1], 160)}")  # O(1)
    return "\n".join(rows) if rows else "(empty file)"  # O(1)


@dataclass  # O(1)
class Item:  # O(1)
    section: str  # incidents | probes | uncovered | contract | claimed | O(1)
    rank: tuple[Any, ...]  # O(1)
    title: str  # O(1)
    body: str  # O(1)
    file: str = ""  # O(1)
    line: int = 0  # O(1)
    checker: str = ""  # who produced the item, shown as its `checker:` line (#12) | O(1)
    tool: bool = False  # produced by a tool check, not an agent finding; callers opt in | O(1)


TOOL_AGENTS = {"run_tests", "pt_review", "commit_task", "probe_run"}  # scripts that log incidents | O(1)


def _checker(agents: list[str]) -> tuple[str, bool]:  # O(a log a) total
    """(`checker:` label, tool-made) for the agents that logged an item."""
    names = sorted(set(agents)) or ["unknown"]  # O(a log a)
    label = ", ".join(f"{a} ({'tool' if a in TOOL_AGENTS else 'agent'})" for a in names[:3])  # at most 3 names | O(1)
    return label + (f", +{len(names) - 3} more" if len(names) > 3 else ""), all(a in TOOL_AGENTS for a in names)  # O(a)


def is_ruling(entry: dict[str, Any]) -> bool:  # O(1)
    """True for the record `sl incident resolve` writes: a resolved resolution whose context starts with it."""
    res = str(entry.get("resolution", "")).lower()  # O(1)
    return res in RESOLVED and str(entry.get("context", "")).lower().startswith(res + ": ")  # O(1)


def superseded(entries: list[dict[str, Any]]) -> set[tuple[str, int]]:  # O(K) total
    """Locations whose newest non-verified entry (the log is append-only) is resolved."""
    newest: dict[tuple[str, int], bool] = {}  # O(1)
    for e in entries:  # O(K) iterations
        if e.get("kind") != "verified":  # O(1)
            newest[(e.get("file", ""), e.get("line", 0))] = str(e.get("resolution", "")).lower() in RESOLVED  # a later entry overwrites | O(1)
    return {loc for loc, done in newest.items() if done}  # O(groups)


def open_entries(entries: list[dict[str, Any]], runs: list[dict[str, Any]]) -> list[dict[str, Any]]:  # O(K*S*F) total
    """The open incidents as the packet counts them: stale test failures dropped against the runs (newest first), then
    per location only the non-verified entries logged after its newest resolved entry; a resolution not in RESOLVED
    (`partial` too) or none is open, so a location whose newest entry is resolved has none (#1506)."""
    kept = [e for e in entries if not stale_in_run(e, runs) and e.get("kind") != "verified"]  # O(K*S*F)
    start: dict[tuple[str, int], int] = {}  # location -> index after its newest resolved entry | O(1)
    for i, e in enumerate(kept):  # O(K)
        if str(e.get("resolution") or "").lower() in RESOLVED:  # O(1)
            start[(e.get("file", ""), e.get("line", 0))] = i + 1  # O(1)
    return [e for i, e in enumerate(kept)  # O(K)
            if i >= start.get((e.get("file", ""), e.get("line", 0)), 0) and str(e.get("resolution") or "").lower() not in RESOLVED]


def changed_since(root: Path, base: str) -> set[str] | None:  # O(F) + 2 git subprocesses
    """Paths (relative to root) that differ between base and the working tree, plus untracked files; None on any git failure (unknown, not "nothing changed")."""
    def lines(*args: str) -> set[str] | None:  # O(F) + 1 git subprocess
        try:  # O(F)
            r = subprocess.run(["git", "-C", str(root), "-c", "core.quotepath=off", *args], capture_output=True, text=True,  # O(F) + git spawn
                               encoding="utf-8", errors="replace", timeout=30)  # O(F)
        except (OSError, subprocess.TimeoutExpired):  # O(1)
            return None  # O(1)
        return {x.strip() for x in r.stdout.splitlines() if x.strip()} if r.returncode == 0 else None  # O(F)

    tracked = lines("diff", "--name-only", "--no-renames", "--relative", base)  # both sides of a rename, paths relative to root | O(F)
    fresh = lines("ls-files", "--others", "--exclude-standard")  # O(F)
    if tracked is None or fresh is None:  # O(1)
        return None  # O(1)
    return tracked | fresh  # O(F)


def _rel(file: str, root: Path | None) -> str:  # O(len(file))
    f = str(file).replace("\\", "/")  # O(len(file))
    if root is not None:  # O(len(file))
        for pre in (root.resolve().as_posix().rstrip("/"), root.as_posix().rstrip("/")):  # resolved and symlinked root prefixes | O(1)
            if f.startswith(pre + "/"):  # O(len(file))
                f = f[len(pre) + 1:]  # absolute -> repo-relative | O(len(file))
                break  # O(1)
    while f.startswith("./"):  # O(len(file))
        f = f[2:]  # O(len(file))
    return f  # O(len(file))


def claimed_fix_items(entries: list[dict[str, Any]], changed: set[str], root: Path | None = None) -> list[Item]:  # O(K) total
    """Locations whose newest entry says fixed while the file shows no change since base."""
    newest: dict[tuple[str, int], dict[str, Any]] = {}  # O(1)
    for e in entries:  # O(K) iterations
        if e.get("kind") != "verified":  # O(1)
            newest[(_rel(e.get("file", ""), root), e.get("line", 0))] = e  # a later entry overwrites | O(1)
    runs_decide = {(_rel(e.get("file", ""), root), e.get("line", 0)) for e in entries  # locations a test run decided | O(K)
                   if e.get("kind") in ("test-failure", "no-result") or e.get("agent") == "run_tests"}  # O(K)
    items: list[Item] = []  # O(1)
    for (file, line), e in newest.items():  # O(groups) iterations
        if str(e.get("resolution", "")).lower() != "fixed" or not file or file in changed or (file, line) in runs_decide:  # O(1)
            continue  # O(1)
        if any(_rel(w, root) in changed for w in re.findall(r"[\w./-]+", str(e.get("context", "")))):  # the claim names a changed file | O(m)
            continue  # O(m)
        agent = e.get("agent") or "unknown"  # O(1)
        items.append(Item("claimed", (3, "\uffff", file, line),  # O(1)
                          f"{file}:{line}  claimed fixed by {agent}, file unchanged since base",  # O(1)
                          f"- [{agent}] {clip_text(str(e.get('context', '')), 200)}", file, line,  # O(1)
                          f"pt_review claimed-fix check (tool), claim by {agent}", True))  # O(1)
    return items  # O(groups)


def incident_items(entries: list[dict[str, Any]]) -> list[Item]:  # O(K) total
    done = superseded(entries)  # O(K)
    groups: dict[tuple[str, int], list[dict[str, Any]]] = {}  # O(1)
    for e in entries:  # O(K) iterations
        if e.get("kind") != "verified":  # O(1)
            groups.setdefault((e["file"], e["line"]), []).append(e)  # O(1)
    items: list[Item] = []  # O(1)
    for (file, line), es in groups.items():  # O(groups) iterations
        newest = es[-1]  # the newest entry, taken before the dedupe | O(1)
        if (file, line) in done and is_ruling(newest):  # an `incident resolve` record closes the location, also when repeated | O(1)
            continue  # O(1)
        seen: set[tuple[Any, ...]] = set()  # identical entries (same kind, context, resolution, agent) count once | O(1)
        kept = []  # O(1)
        for e in es:  # O(entries)
            k = tuple(str(e.get(f, "")) for f in ("kind", "context", "resolution", "agent"))  # O(1)
            if k in seen:  # O(1)
                continue  # O(1)
            seen.add(k)  # O(1)
            kept.append(e)  # O(1)
        es = kept  # O(1)
        repeated = len(es) >= 2  # O(1)
        if (file, line) in done and all(e.get("agent") == "commit_task" for e in es):  # a resolved tool refusal is not a finding | O(entries)
            continue  # O(1)
        unresolved = (file, line) not in done  # the newest entry decides, taken before the dedupe | O(1)
        low = any(str(e.get("confidence", "")).lower() == "low" for e in es)  # O(1)
        if not (repeated or unresolved or low):  # O(1)
            continue  # O(1)
        why = [w for w, on in (("repeated", repeated), ("unresolved", unresolved), ("low confidence", low)) if on]  # O(1)
        tier = 0 if repeated else 1 if unresolved else 2  # O(1)
        lines = []  # O(1)
        for e in es[:3]:  # O(1) at most 3 iterations
            tags = "/".join(str(e[k]) for k in ("kind", "resolution", "confidence", "agent") if e.get(k))  # O(1)
            lines.append(f"- [{tags}] {clip_text(str(e.get('context', '')), 200)}")  # O(1)
        if len(es) > 3:  # O(1)
            lines.append(f"- (+{len(es) - 3} more entries at this location)")  # O(1)
        checker, tool = _checker([str(e.get("agent") or "unknown") for e in es])  # O(entries)
        items.append(Item("incidents", (1, tier, -len(es), file, line),  # O(1)
                          f"{file}:{line}  ({', '.join(why)}; {len(es)} entr{'y' if len(es) == 1 else 'ies'})",  # O(1)
                          "\n".join(lines), file, line, checker, tool))  # O(1)
    return items  # O(1)


def read_probe_failures(probes: Path) -> list[Item]:  # O(R) total
    f = probes if probes.is_file() else probes / "probe-results.json"  # O(1)
    if not f.is_file():  # O(1)
        return []  # O(1)
    try:  # O(1)
        data = json.loads(f.read_text(encoding="utf-8"))  # O(1)
    except ValueError:  # O(1)
        return []  # O(1)
    results = data.get("results", []) if isinstance(data, dict) else data  # O(1)
    items: list[Item] = []  # O(1)
    for r in results if isinstance(results, list) else []:  # O(R) iterations
        if not isinstance(r, dict) or str(r.get("status", "pass")).lower() in PASS_STATUSES:  # O(1)
            continue  # O(1)
        file = str(r.get("file", "")).replace("\\", "/")  # O(1)
        line = int(r.get("line") or 0)  # O(1)
        detail = clip_text(str(r.get("detail") or r.get("message") or r.get("probe") or ""), 200)  # O(1)
        items.append(Item("probes", (3, str(r.get("category", "")), file, line),  # O(1)
                          f"probe {r.get('category', '?')} {r.get('status')}: {file}:{line}",  # O(1)
                          f"- {detail}" if detail else "", file, line, "probe_run (tool)", True))  # O(1)
    return items  # O(1)


def focus_packages(plan: Plan) -> list[tuple[str, list[str]]]:  # O(focus lines * m) total
    text = plan.review_focus()  # O(m)
    out: list[tuple[str, list[str]]] = []  # O(m)
    for ln in text.splitlines():  # O(focus lines) iterations
        m = re.match(r"^\s*(?:[-*]\s*)?\**`?([\w./-]+)`?\**\s*[:—-]\s*(.+)$", ln)  # O(m)
        if not m:  # O(m)
            continue  # O(m)
        cats = [c for c in re.split(r"[,·/;\s]+", m.group(2).lower().replace("**", "")) if c in CATEGORIES]  # O(m)
        if cats:  # O(m)
            out.append((Path(m.group(1)).name, list(dict.fromkeys(cats))))  # O(m)
    return out  # O(m)


def package_dir(root: Path, pkg: str) -> Path | None:  # O(1) stat calls total
    for cand in (root / "src" / pkg, root / pkg):  # O(2) iterations
        if cand.is_dir():  # O(1)
            return cand  # O(1)
    return None  # O(1)


def uncovered_items(plan: Plan, root: Path, entries: list[dict[str, Any]]) -> list[Item]:  # O(pkgs*cats*(V + F_pkg*stat + B)) total (rglob + parse repeated per category)
    verified = [e for e in entries if e.get("kind") == "verified"]  # O(K)
    items: list[Item] = []  # O(1)
    for pkg, cats in focus_packages(plan):  # O(pkgs) iterations
        files = [e for e in verified if pkg in re.split(r"[/.]", e["file"].replace(".py", ""))  # O(V*m) filter, once per package
                 or e["file"].replace(".py", "") == pkg]  # O(1)
        for cat in cats:  # O(cats) iterations
            hit = any(str(e.get("category", "")).lower() == cat  # O(|files|) with regex per entry
                      or re.search(rf"\b{cat}\b", str(e.get("context", "")).lower()) for e in files)  # O(1)
            if hit:  # O(1)
                continue  # O(1)
            file, line = "", 0  # O(1)
            d = package_dir(root, pkg)  # O(1) stats, repeated per category
            if d:  # O(1)
                cands = sorted((p for p in d.rglob("*.py") if p.name != "__init__.py"  # O(files in package dir incl. SKIP_DIRS) rglob + stat per file + sort, repeated per category
                                and not set(p.relative_to(d).parts) & SKIP_DIRS),  # O(1)
                               key=lambda p: -p.stat().st_size)  # O(1)
                if cands:  # O(1)
                    file = rel_to(root, cands[0])  # O(1)
                    try:  # O(1)
                        tree = ast.parse(cands[0].read_text(encoding="utf-8"))  # O(B) read + parse of largest file, repeated per category
                        line = next((n.lineno for n in tree.body  # O(top-level stmts)
                                     if isinstance(n, (ast.FunctionDef, ast.ClassDef))), 1)  # O(1)
                    except (SyntaxError, OSError):  # O(1)
                        line = 1  # O(1)
            items.append(Item("uncovered", (4, pkg, cat),  # O(1)
                              f"package {pkg}: no `verified` entry for category `{cat}`",  # O(1)
                              "- Unverified: judge from the excerpt or list it as a finding.", file, line,  # O(1)
                              "probe coverage of the Review Focus (tool)", True))  # O(1)
    return items  # O(1)


def package_of(root: Path, f: Path) -> str | None:  # O(d) stat/resolve syscalls total
    try:  # O(d)
        rel = f.resolve().relative_to(root.resolve())  # O(d) resolve syscalls
    except ValueError:  # O(d)
        return None  # O(d)
    parts = list(rel.parts)  # O(d)
    if parts and parts[0] == "src":  # O(d)
        parts = parts[1:]  # O(d)
    elif parts and not (root / parts[0] / "__init__.py").is_file():  # O(d)
        return None  # O(d)
    return parts[0] if len(parts) > 1 else None  # O(d)


def source_files(root: Path) -> list[Path]:  # O(tree size after pruning) total
    out: list[Path] = []  # O(1)
    for dirpath, dirnames, filenames in os.walk(root):  # O(dirs) iterations
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]  # O(dirs in this level)
        out.extend(Path(dirpath) / f for f in filenames if f.endswith(".py"))  # O(files in this dir)
    return out  # O(1)


def cross_package_calls(root: Path) -> list[str]:  # O(S*B) total, reads+parses every source file
    files = source_files(root)  # O(S*d) syscalls
    pkgs = {p for p in (package_of(root, f) for f in files) if p}  # O(S*d) syscalls
    rows: set[tuple[str, int, str, str, str]] = set()  # O(1)
    for f in files:  # O(S) iterations
        own = package_of(root, f)  # O(d) syscalls per iteration
        if not own:  # O(1)
            continue  # O(1)
        try:  # O(1)
            tree = ast.parse(f.read_text(encoding="utf-8"))  # O(B) read + parse
        except (SyntaxError, OSError):  # O(1)
            continue  # O(1)
        alias: dict[str, str] = {}  # O(1)
        for n in ast.walk(tree):  # O(A) iterations over AST nodes
            if isinstance(n, ast.Import):  # O(1)
                for al in n.names:  # O(names) iterations
                    alias[(al.asname or al.name).split(".")[0]] = al.name if al.asname else al.name.split(".")[0]  # O(1)
            elif isinstance(n, ast.ImportFrom) and n.module and n.level == 0:  # O(1)
                for al in n.names:  # O(names) iterations
                    alias[al.asname or al.name] = f"{n.module}.{al.name}"  # O(1)
        for n in ast.walk(tree):  # O(A) iterations over AST nodes
            if not isinstance(n, ast.Call):  # O(1)
                continue  # O(1)
            chain, cur = [], n.func  # O(1)
            while isinstance(cur, ast.Attribute):  # O(chain length) iterations
                chain.append(cur.attr)  # O(1)
                cur = cur.value  # O(1)
            if isinstance(cur, ast.Name) and cur.id in alias:  # O(1)
                full = ".".join([alias[cur.id]] + chain[::-1])  # O(1)
                target = full.split(".")[0]  # O(1)
                if target in pkgs and target != own:  # O(1)
                    rows.add((rel_to(root, f), n.lineno, own, target, full))  # O(d) resolve syscalls
    return [f"- {f}:{ln}  {a} -> {b}: {full}()" for f, ln, a, b, full in sorted(rows)]  # O(R log R) sort of rows


def _state_sha(root: Path, pick: Callable[[dict[str, Any]], object]) -> str | None:  # O(file size) total
    """`pick(checkpoints.json)` when it is a hex id (never an option or None), else None."""  # O(1)
    try:  # O(1)
        sha = pick(json.loads((root / autocommit.STATE).read_text(encoding="utf-8")))  # O(file size)
        return sha if isinstance(sha, str) and re.fullmatch(r"[0-9a-fA-F]{1,64}", sha) else None  # O(1)
    except (OSError, ValueError, AttributeError, IndexError, KeyError, TypeError):  # O(1)
        return None  # O(1)


def diff_head(root: Path) -> str | None:  # O(file size) total
    """Sha of the newest checkpoint entry, or None without checkpoints."""  # O(1)
    return _state_sha(root, lambda st: (st.get("entries") or [])[-1]["sha"])  # O(file size)


def moved_files(root: Path) -> set[str]:  # O(F) + 1 git subprocess
    """Files HEAD changed since the run started (checkpoints.json `head`), as a mid-run fast-forward does (#104)."""
    start = _state_sha(root, lambda st: st.get("head"))  # O(file size)
    if not start:  # O(1)
        return set()  # O(1)
    try:  # O(1)
        r = subprocess.run(["git", "-C", str(root), "diff", "--name-only", "-z", start, "HEAD"],  # O(F) + git spawn
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)  # O(1)
    except (OSError, subprocess.TimeoutExpired):  # O(1)
        return set()  # O(1)
    return {ln for ln in r.stdout.split("\0") if ln} if r.returncode == 0 else set()  # -z: git quotes no path | O(F)


def diff_range(root: Path, base: str) -> list[str]:  # O(file size) total
    """git diff arguments for the run's changes: `base...checkpoint` with checkpoints, else base against the tree.

    Checkpoints are parented on the HEAD the run started from, so after a mid-run fast-forward a two-dot
    diff from the new HEAD lists the merged files as reverse changes; three dots diff from the merge base (#100)."""
    return _run_range(base, diff_head(root))  # O(file size)


def _run_range(base: str, cp: str | None) -> list[str]:  # O(1) total
    return [f"{base}...{cp}"] if cp else [base]  # O(1)


@dataclass(frozen=True)  # O(1)
class RunRanges:  # O(1)
    """The run's diff range and each file's own range, resolved once per packet for the stat and the hunks (#113)."""  # O(1)
    rng: list[str]  # the run's changes, as diff_range gives them | O(1)
    cp: str | None  # newest checkpoint sha | O(1)
    moved: frozenset[str]  # files HEAD changed since the run started | O(1)

    def of(self, f: str) -> list[str]:  # O(1) total
        """git diff arguments for f: a file HEAD also changed diffs HEAD against the checkpoint, only the run's lines (#104)."""
        return ["HEAD", self.cp] if self.cp and f in self.moved else self.rng  # O(1)


def run_ranges(root: Path, base: str | None) -> RunRanges | None:  # O(F + file size) + up to 4 git spawns total
    """RunRanges for base (None: the root commit), or None outside git."""  # O(1)
    if not (root / ".git").exists():  # O(1)
        return None  # O(1)
    if base is None:  # O(1)
        try:  # O(1)
            first = subprocess.run(["git", "-C", str(root), "rev-list", "--max-parents=0", "HEAD"],  # O(1) + git spawn
                                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)  # O(1)
            roots = first.stdout.split() if first.returncode == 0 else []  # O(1)
        except (OSError, subprocess.TimeoutExpired):  # O(1)
            roots = []  # O(1)
        base = roots[0] if roots else "HEAD"  # O(1)
    cp = diff_head(root)  # O(file size)
    return RunRanges(_run_range(base, cp), cp, _head_side(root, base, cp, moved_files(root)))  # O(F) + 3 git spawns


def _churn(root: Path, args: list[str], files: set[str]) -> dict[str, int]:  # O(F) + 1 git spawn
    """{path: added + deleted lines} of `git diff args` over files; a path git reports otherwise is missing."""  # O(1)
    try:  # O(1)
        r = subprocess.run(["git", "-C", str(root), "diff", "--numstat", "--no-renames", "-z", *args, "--", *sorted(files)],  # O(F) + git spawn
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)  # O(1)
    except (OSError, subprocess.TimeoutExpired):  # O(1)
        return {}  # O(1)
    out: dict[str, int] = {}  # O(1)
    for ln in r.stdout.split("\0") if r.returncode == 0 else []:  # one record per path, no quoting | O(F) iterations
        a, _, rest = ln.lstrip("\n").partition("\t")  # O(len)
        d, _, path = rest.partition("\t")  # O(len)
        if path:  # O(1)
            out[path] = (int(a) + int(d)) if a.isdigit() and d.isdigit() else 1 << 30  # binary: never the smaller side | O(1)
    return out  # O(1)


def _head_side(root: Path, base: str, cp: str | None, moved: set[str]) -> frozenset[str]:  # O(F) + 2 git spawns
    """Moved files whose run lines show best as HEAD against the checkpoint (#104); the others keep the run range (#158).

    A file checkpointed after the fast-forward holds the merged lines, so HEAD..cp is the run's lines alone and
    base...cp adds the merged ones; a file checkpointed before it is the other way round. The smaller diff wins."""
    if not cp or not moved:  # O(1)
        return frozenset(moved)  # O(1)
    ahead, run = _churn(root, ["HEAD", cp], moved), _churn(root, [f"{base}...{cp}"], moved)  # O(F) + 2 git spawns
    return frozenset(f for f in moved if f not in run or ahead.get(f, 1 << 30) <= run[f])  # O(F)


def _numstat(out: str) -> dict[str, tuple[int, int] | None]:  # O(X) total
    """`git diff --numstat` output as {path: (added, deleted)}, None for a binary file."""
    rows: dict[str, tuple[int, int] | None] = {}  # O(1)
    for ln in out.splitlines():  # O(F) iterations
        parts = ln.split("\t", 2)  # O(m)
        if len(parts) == 3:  # O(1)
            rows[parts[2]] = (int(parts[0]), int(parts[1])) if parts[0].isdigit() and parts[1].isdigit() else None  # O(m)
    return rows  # O(1)


def _format_stat(rows: dict[str, tuple[int, int] | None]) -> str:  # O(F log F) total
    """Rows ` path | +A -D` (` path | Bin` for a binary file), no padding or bars, then git's summary line (#1085)."""
    if not rows:  # O(1)
        return ""  # O(1)
    out: list[str] = []  # O(1)
    for f in sorted(rows):  # O(F log F) sort + O(F) iterations
        v = rows[f]  # O(1)
        out.append(f" {f} | Bin" if v is None else f" {f} | +{v[0]} -{v[1]}")  # O(m)
    ins = sum(v[0] for v in rows.values() if v)  # O(F)
    dels = sum(v[1] for v in rows.values() if v)  # O(F)
    summary = [f"{len(rows)} file{'s' * (len(rows) != 1)} changed"]  # O(1)
    if ins or not dels:  # O(1)
        summary.append(f"{ins} insertion{'s' * (ins != 1)}(+)")  # O(1)
    if dels or not ins:  # O(1)
        summary.append(f"{dels} deletion{'s' * (dels != 1)}(-)")  # O(1)
    return "\n".join(out + [" " + ", ".join(summary)])  # O(F)


def untracked_files(root: Path, skip: AbstractSet[str] = frozenset()) -> list[str]:  # O(F log F) + 1 git spawn total
    """Untracked, not ignored files an inline build added (#130); `.superlite/` and the `skip` paths never count."""
    try:  # O(1)
        r = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--others", "--exclude-standard"],  # O(F) + git spawn
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)  # O(1)
    except (OSError, subprocess.TimeoutExpired):  # O(1)
        return []  # O(1)
    if r.returncode != 0:  # O(1)
        return []  # O(1)
    keep = [p for p in r.stdout.split("\0")  # a nested repository is listed as `dir/`: not a file | O(F)
            if p and not p.endswith("/") and not p.startswith(".superlite/") and p not in skip]  # O(F)
    return sorted(keep, key=lambda p: (any(part.startswith(".") for part in p.split("/")), p))  # hidden folders last | O(F log F)


MAX_UNTRACKED = 200  # O(1) untracked files an inline packet shows; the stat names the rest (#130)


def _new_file(root: Path, f: str, *opts: str) -> str | None:  # O(file size) + 1 git spawn total
    """`git diff --no-index` output for an untracked file against /dev/null (exit 1 means a difference)."""
    try:  # O(1)
        r = subprocess.run(["git", "-C", str(root), "diff", "--no-index", *opts, "--", "/dev/null", f],  # O(file size) + git spawn
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)  # O(1)
    except (OSError, subprocess.TimeoutExpired):  # O(1)
        return None  # O(1)
    return r.stdout if r.returncode in (0, 1) else None  # O(1)


def _new_file_row(out: str) -> tuple[int, int] | None:  # O(len(out)) total
    """A `git diff --no-index --numstat` line as (added, deleted), None for a binary file; no line: an empty file."""
    parts = out.split("\t", 2)  # O(len(out))
    if len(parts) < 3:  # O(1)
        return (0, 0)  # O(1)
    return (int(parts[0]), int(parts[1])) if parts[0].isdigit() and parts[1].isdigit() else None  # O(1)


def git_diff_stat(root: Path, base: str | None, ranges: RunRanges | None = None,  # O(X) + 1 git spawn per distinct range, plus run_ranges without ranges total
                  extra: list[str] | tuple[str, ...] = ()) -> str:  # O(1)
    """The run's diff stat. Each file counts the lines of its own range (RunRanges.of), the same lines as its hunk in
    changed_diffs: a file HEAD also changed since the run started counts HEAD against the checkpoint (#109)."""
    def numstat(*args: str) -> dict[str, tuple[int, int] | None] | None:  # O(X) + 1 git subprocess spawn
        try:  # O(X)
            r = subprocess.run(["git", "-C", str(root), "diff", "--numstat", *args], capture_output=True, text=True,  # O(X) + git spawn
                               encoding="utf-8", errors="replace", timeout=30)  # O(X)
        except (OSError, subprocess.TimeoutExpired):  # O(X)
            return None  # O(X)
        return _numstat(r.stdout) if r.returncode == 0 else None  # O(X)

    rr = ranges or run_ranges(root, base)  # O(F + file size) + git spawns
    if rr is None:  # O(1)
        return "(not a git repository)"  # O(1)
    rows = numstat(*rr.rng)  # O(X)
    if rows is None:  # O(1)
        return "(diff stat unavailable)"  # O(1)
    own: dict[tuple[str, ...], list[str]] = {}  # files whose own range is not the run's, by that range | O(1)
    for f in sorted(rows):  # O(F log F) sort + O(F) iterations
        if (rng := rr.of(f)) != rr.rng:  # O(1)
            own.setdefault(tuple(rng), []).append(f)  # O(1)
    for rng, fs in own.items():  # O(R) iterations
        m = numstat(*rng, "--", *fs)  # O(X)
        if m is None:  # O(1)
            return "(diff stat unavailable)"  # O(1)
        for f in fs:  # O(F) iterations
            rows.pop(f)  # a file with no lines in its own range has no hunk either | O(1)
        rows.update(m)  # O(F)
    for f in extra:  # untracked files of an inline build (#130) | O(E) iterations
        out = _new_file(root, f, "--numstat")  # O(file size) + git spawn
        if out is not None:  # a git failure (the file vanished, unreadable) shows no row | O(1)
            rows[f] = _new_file_row(out)  # O(1)
    return _format_stat(rows) or "(no changes)"  # O(F log F)


EXCERPT_FILE_LINES = 120  # O(1) cap on diff lines per hot-spot file
EXCERPT_FLOOR_LINES = 40  # O(1) diff lines every changed code file gets before any file gets more (#80)
DEFAULT_TOKENS = 20000  # O(1) packet size without --max-tokens before the excerpts scale (plan section 5)
AUTO_MAX_TOKENS = 60000  # O(1) ceiling of the scaled default (#80)


def _is_hook(rel: str) -> bool:  # O(m) total
    return rel.startswith("hooks/") or "/hooks/" in rel  # O(m)


def _excerpt_order(changed: list[str], hot: list[str]) -> list[str]:  # O(F^2) total
    """Hot files first, then changed hooks, other changed code, then tests and markdown."""
    seen = set(hot)  # O(H)
    rest = [f for f in changed if f not in seen]  # O(F)
    hooks = [f for f in rest if _is_hook(f)]  # O(F)
    tests = [f for f in rest if not _is_hook(f) and is_test_path(f)]  # O(F)
    mds = [f for f in rest if not _is_hook(f) and f not in tests and f.endswith(".md")]  # O(F^2) membership on small lists
    code = [f for f in rest if f not in hooks and f not in tests and f not in mds]  # O(F^2) membership on small lists
    return list(hot) + hooks + code + tests + mds  # O(F)


def _is_diff_header(ln: str) -> bool:  # O(1) total
    return ln.startswith(("+++ ", "--- ", "@@"))  # O(1)


BACKTICKS_RE = re.compile(r"`+")  # O(1)


def cut_mark(n: int) -> str:  # O(1) total
    """The marker that stands where n chars of a line were left out of the packet (#1118)."""
    return f"[\u2026 {n} chars cut \u2026]"  # O(1)


ADDED_CAP = 2000  # O(1) an added line, and a -/+ pair's changed span, are kept whole up to this many chars (#1248)


def clip_text(s: str, n: int) -> str:  # O(n) total
    """s cut to its first n chars, with the cut marker when anything was cut; s itself when it fits (#1118)."""
    return s if len(s) <= n else s[:n] + cut_mark(len(s) - n)  # O(n)


def fence_width(lines: list[str]) -> int:  # O(chars) total
    """Backticks a fence needs to hold these lines: one more than their longest backtick run, at least 3 (#1118)."""
    return max(3, 1 + max((len(r) for ln in lines for r in BACKTICKS_RE.findall(ln)), default=0))  # O(chars)


def fence(body: str, info: str = "", width: int | None = None) -> str:  # O(len(body)) total
    """body in a backtick fence that no line of it can close (#1118); `width` overrides the computed width."""
    w = "`" * (width or fence_width(body.splitlines()))  # O(len(body))
    return f"{w}{info}\n{body}\n{w}"  # O(len(body))


def _clip_pair(old: str, new: str, cap: int, ctx: int) -> tuple[str, str]:  # O(m) total
    """Both lines of a -/+ pair cut to the span where they differ, with ctx chars around it."""
    a, b = old[1:], new[1:]  # O(m)
    p = 0  # O(1)
    top = min(len(a), len(b))  # O(1)
    while p < top and a[p] == b[p]:  # O(m) iterations
        p += 1  # O(1)
    s = 0  # O(1)
    while s < top - p and a[len(a) - 1 - s] == b[len(b) - 1 - s]:  # O(m) iterations
        s += 1  # O(1)

    def cut(body: str, mark: str) -> str:  # O(m)
        end = len(body) - s  # O(1)
        lo, hi = max(0, p - ctx), min(len(body), end + ctx)  # O(1)
        span = body[p:end]  # O(m)
        if len(span) > cap:  # O(1)
            keep = cap // 2  # O(1)
            span = span[:keep] + cut_mark(len(span) - cap) + span[len(span) - (cap - keep):]  # O(cap)
        cutoff = lo > 0 or hi < len(body) or len(span) < end - p  # O(1)
        note = f" [line of {len(body)} chars, changed at col {p + 1}{'; read the file for the rest' if cutoff else ''}]"  # O(1)
        return (mark + (cut_mark(lo) if lo else "") + body[lo:p] + span + body[end:hi]  # O(m)
                + (cut_mark(len(body) - hi) if hi < len(body) else "") + note)  # O(1)
    return cut(a, old[0]), cut(b, new[0])  # O(m)


def clip_diff_lines(lines: list[str], cap: int = 400, ctx: int = 120, added_cap: int = ADDED_CAP) -> list[str]:  # O(m) total
    """Diff lines cut to their head at `cap` chars (context and removed lines); an added line and a -/+ pair's
    differing span are kept whole up to `added_cap` chars (#1248). A pair is cut when either line is over `cap`.
    Header lines (`+++ `, `--- `, `@@`) and lines within the cap are returned as the same objects (#914)."""
    out: list[str] = []  # O(1)
    i = 0  # O(1)
    while i < len(lines):  # O(n) iterations
        ln = lines[i]  # O(1)
        nxt = lines[i + 1] if i + 1 < len(lines) else ""  # O(1)
        if (ln.startswith("-") and nxt.startswith("+") and not _is_diff_header(ln) and not _is_diff_header(nxt)
                and (len(ln) > cap or len(nxt) > cap)):  # O(1)
            out.extend(_clip_pair(ln, nxt, added_cap, ctx))  # O(m)
            i += 2  # O(1)
            continue  # O(1)
        lim = added_cap if ln.startswith("+") else cap  # O(1)
        if len(ln) > lim and not _is_diff_header(ln):  # O(1)
            out.append(ln[:lim] + f" [+{len(ln) - lim} chars; read the file for the rest]")  # O(lim)
        else:  # O(1)
            out.append(ln)  # O(1)
        i += 1  # O(1)
    return out  # O(1)


def changed_diffs(root: Path, base: str | None, files: list[str], ranges: RunRanges | None = None,  # O(X) + one git spawn per changed file
                  extra: list[str] | tuple[str, ...] = ()) -> tuple[list[str], list[tuple[str, list[str]]]] | None:
    """(changed files, [(file, diff lines)] in excerpt order) against base and the newest checkpoint; None outside git.

    Each file diffs its own range (RunRanges.of): a checkpointed file that HEAD also changed since the run started holds
    the merged lines too (a checkpoint stores the working-tree file), so its hunk diffs HEAD against the checkpoint (#104)."""
    rr = ranges or run_ranges(root, base)  # O(F + file size) + git spawns
    if rr is None:  # O(1)
        return None  # O(1)
    changed: list[str] = []  # O(1)
    try:  # O(1)
        nm = subprocess.run(["git", "-C", str(root), "diff", "--name-only", "-z", *rr.rng],  # O(X) + git spawn
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)  # O(1)
        changed = nm.stdout.split("\0") if nm.returncode == 0 else []  # -z: git quotes no path | O(X)
    except (OSError, subprocess.TimeoutExpired):  # O(1)
        pass  # O(1)
    changed = [c for c in changed if c]  # O(F)
    fresh = [f for f in extra if f not in changed]  # untracked files of an inline build, as added hunks (#130) | O(E*F)
    changed += fresh  # O(E)
    diffs: list[tuple[str, list[str]]] = []  # O(1)
    for f in _excerpt_order(changed, files):  # O(F) iterations
        if f in fresh:  # O(E)
            lines = list((_new_file(root, f, "-U3") or "").splitlines())  # O(file size) + git spawn
            if lines:  # O(1)
                diffs.append((f, clip_diff_lines(lines)))  # O(m)
            continue  # O(1)
        try:  # O(1)
            r = subprocess.run(["git", "-C", str(root), "diff", "-U3", *rr.of(f), "--", f],  # O(X) + git spawn
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)  # O(1)
        except (OSError, subprocess.TimeoutExpired):  # O(1)
            continue  # O(1)
        lines = r.stdout.splitlines() if r.returncode == 0 else []  # O(X)
        if lines:  # O(1)
            diffs.append((f, clip_diff_lines(lines)))  # O(m)
    return changed, diffs  # O(1)


def full_diff(root: Path, base: str | None, ranges: RunRanges | None = None,  # O(X) + one git spawn per file
              extra: Sequence[str] = ()) -> str:
    """The run's whole diff, unclipped: each changed file over its own range (RunRanges.of), then every untracked
    file in extra as an added file; "" outside git. The same files changed_diffs lists, without clip_diff_lines."""
    rr = ranges or run_ranges(root, base)  # O(F + file size) + git spawns
    if rr is None:  # O(1)
        return ""  # O(1)
    changed: list[str] = []  # O(1)
    try:  # O(1)
        nm = subprocess.run(["git", "-C", str(root), "diff", "--name-only", "--no-renames", "-z", *rr.rng],  # both rename sides | O(X) + git spawn
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)  # O(1)
        changed = [c for c in nm.stdout.split("\0") if c] if nm.returncode == 0 else []  # -z: git quotes no path | O(X)
    except (OSError, subprocess.TimeoutExpired):  # O(1)
        pass  # O(1)
    seen = set(changed)  # O(F)
    parts: list[str] = []  # O(1)
    for f in changed:  # O(F) iterations
        try:  # O(1)
            r = subprocess.run(["git", "-C", str(root), "diff", "-U3", *rr.of(f), "--", f],  # O(X) + git spawn
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)  # O(1)
        except (OSError, subprocess.TimeoutExpired):  # O(1)
            continue  # O(1)
        if r.returncode == 0:  # O(1)
            parts.append(r.stdout)  # O(X)
    for f in extra:  # untracked files, no MAX_UNTRACKED cap | O(E) iterations
        if f not in seen:  # O(1)
            parts.append(_new_file(root, f, "-U3") or "")  # O(file size) + git spawn
    return "".join(parts)  # O(X)


def _file_cap(f: str, per_file: int, n_lines: int) -> int:  # O(m) total
    return n_lines if _is_hook(f) else per_file  # hooks are uncapped, the token budget limits them | O(m)


def _overhead(f: str, lines: list[str], per_file: int) -> int:  # O(m) total
    """Chars a shown file costs besides its diff lines: heading, fences, joins and the longest truncation note."""
    n_lines = len(lines)  # O(1)
    note = f"(truncated: {_file_cap(f, per_file, n_lines)} of {n_lines} diff lines shown, per-file cap; read {f} in full)"  # O(m)
    return len(f"### {f}\n") + 2 * fence_width(lines) + len("diff\n") + 1 + len(note) + 2  # O(m)


def excerpt_need(diffs: list[tuple[str, list[str]]], per_file: int = EXCERPT_FILE_LINES) -> int:  # O(X) total
    """Chars the excerpt section takes when every changed file shows its hunks up to its per-file cap."""
    return sum(_overhead(f, lines, per_file) + sum(len(ln) + 1 for ln in lines[:_file_cap(f, per_file, len(lines))])  # O(X)
               for f, lines in diffs)  # O(F)


def _allocate(diffs: list[tuple[str, list[str]]], per_file: int, budget: int | None, floor: int,  # O(X) total
              first: set[str]) -> dict[str, int]:
    """Diff lines shown per file: pass 1 gives each file in `first` its floor, pass 2 fills to the per-file cap."""
    take = {f: 0 for f, _ in diffs}  # O(F)
    used = 0  # O(1)

    def grow(f: str, lines: list[str], upto: int) -> None:  # O(upto)
        nonlocal used  # O(1)
        while take[f] < upto:  # O(upto) iterations
            c = len(lines[take[f]]) + 1 + (_overhead(f, lines, per_file) if take[f] == 0 else 0)  # O(m)
            if budget is not None and used + c > budget:  # O(1)
                return  # O(1)
            used += c  # O(1)
            take[f] += 1  # O(1)

    for f, lines in diffs:  # pass 1: the floor | O(F) iterations
        if f in first:  # O(1)
            grow(f, lines, min(floor, _file_cap(f, per_file, len(lines)), len(lines)))  # O(floor)
    for f, lines in diffs:  # pass 2: fill up to the per-file cap, in excerpt order | O(F) iterations
        grow(f, lines, min(_file_cap(f, per_file, len(lines)), len(lines)))  # O(per_file)
    return take  # O(1)


def render_excerpts(changed: list[str], diffs: list[tuple[str, list[str]]], per_file: int = EXCERPT_FILE_LINES,  # O(X * shrink rounds) total
                    budget: int | None = None, floor: int = EXCERPT_FLOOR_LINES, hot: Sequence[str] = ()) -> str:
    """The excerpt section within `budget` chars (None: no limit). The hot-spot files and every changed code file
    (not tests, not markdown) get their first `floor` diff lines before any file gets more (#80); then each file
    fills up to its per-file cap, in excerpt order. A first line `Left out: ...` names changed files whose hunks are
    not shown; it is charged too, so the section never exceeds the budget unless that line alone does."""
    first = {f for f, _ in diffs if f in set(hot) or (not is_test_path(f) and not f.endswith(".md"))}  # O(F)
    b = budget  # O(1)
    while True:  # shrink rounds: each one takes the overshoot (mostly the Left out line) off the fill budget | O(rounds)
        take = _allocate(diffs, per_file, None if b is None else max(0, b), floor, first)  # O(X)
        out: list[str] = []  # O(1)
        for f, lines in diffs:  # O(F) iterations
            n = take[f]  # O(1)
            if not n:  # O(1)
                continue  # O(1)
            out.append(f"### {f}\n" + fence("\n".join(lines[:n]), "diff", fence_width(lines)))  # O(n)
            if n < len(lines):  # O(1)
                why = "per-file" if n == _file_cap(f, per_file, len(lines)) else "size"  # O(1)
                out.append(f"(truncated: {n} of {len(lines)} diff lines shown, {why} cap; read {f} in full)")  # the final reviewer may read this file | O(1)
        skipped = [f for f in changed if not take.get(f)]  # O(F)
        if skipped:  # O(1)
            out.insert(0, "Left out: " + ", ".join(skipped))  # O(F)
        text = "\n".join(out) or "- none (no changed hunks in the hot-spot files)"  # O(output)
        if budget is None or b is None or len(text) <= budget or b <= 0:  # O(1)
            return text  # O(1)
        b -= len(text) - budget  # O(1)


def source_excerpts(root: Path, base: str | None, files: list[str], per_file: int = EXCERPT_FILE_LINES,  # O(X) + one git spawn per changed file
                    budget: int | None = None, floor: int = EXCERPT_FLOOR_LINES) -> str:
    """Changed hunks (`git diff <base> -- file`) of the hot-spot files and every other changed file; see render_excerpts."""
    got = changed_diffs(root, base, files)  # O(X) + git spawns
    if got is None:  # O(1)
        return "- (not a git repository)"  # O(1)
    return render_excerpts(*got, per_file=per_file, budget=budget, floor=floor, hot=files)  # O(X)


def load_summary(path: Path) -> dict[str, Any] | None:  # O(file size) total
    try:  # O(1)
        d = json.loads(path.read_text(encoding="utf-8"))  # O(file size)
    except (OSError, ValueError):  # O(1)
        return None  # O(1)
    return d if isinstance(d, dict) else None  # O(1)


def _failure_test(entry: dict[str, Any]) -> tuple[str, str]:  # O(m) total
    """(file, test name) of a test-failure incident: the node id after `::` wins; else the first `test_x` outside any path."""
    ctx = str(entry.get("context", ""))  # O(m)
    m = re.search(r"\.py::(\w+(?:::\w+)*)", ctx)  # `tests/test_a.py::test_x failed`, `...::TestK::test_x` | O(m)
    name = m.group(1) if m else (re.search(r"\btest_\w+", re.sub(r"[\w./\\-]*\.py\b\S*", " ", ctx)) or [""])[0]  # a `test_` inside a file path is not a test name | O(m)
    return str(entry.get("file", "")), str(name)  # O(1)


def stale_test_failure(entry: dict[str, Any], summary: dict[str, Any] | None) -> bool:  # O(F) total
    """A test-failure incident is stale when the newest summary shows its file or test green; a resolve record never is (#1506)."""
    if is_ruling(entry) or entry.get("kind") != "test-failure" or not summary:  # O(1)
        return False  # O(1)
    files = summary.get("files")  # O(1)
    if not isinstance(files, dict):  # O(1)
        return False  # O(1)
    file, name = _failure_test(entry)  # O(m)
    counts = files.get(file)  # O(1)
    if not isinstance(counts, list) or len(counts) < 2:  # O(1)
        return False  # O(1)
    failures = [str(f) for f in (summary.get("failures") or [])]  # O(F)
    if name:  # O(1)
        return not any(re.match(rf"{re.escape(file)}::{re.escape(name)}(?!\w)", f) for f in failures)  # O(F) exact name: test_x must not match test_x2
    return not counts[1]  # O(1)


def _pointer(summary: Path) -> dict[str, Any] | None:  # O(1) total
    d = load_summary(summary.with_name(summary.stem + ".latest"))  # O(1)
    return d if d and d.get("summary") else None  # O(1)


def wait_for_full(summary: Path, timeout: float, min_age: float = 5.0) -> None:  # O(timeout / 0.5) polls
    """Wait for an older in-flight full run (pointer mode full, its summary missing) to finish."""
    ptr = _pointer(summary)  # O(1)
    if not ptr or ptr.get("mode") != "full":  # O(1)
        return  # O(1)
    target = Path(str(ptr["summary"]))  # O(1)
    if target.is_file():  # O(1)
        return  # O(1)
    try:  # O(1)
        started = float(ptr.get("started") or 0)  # O(1)
    except (TypeError, ValueError):  # O(1)
        return  # O(1)
    if time.time() - started < min_age:  # O(1) a run just started with this packet: do not block on it
        return  # O(1)
    deadline = time.monotonic() + timeout  # O(1)
    while not target.is_file():  # O(timeout / 0.5) iterations
        if time.monotonic() >= deadline:  # O(1)
            print(f"packet: timed out waiting for {target}", file=sys.stderr)  # O(1)
            return  # O(1)
        time.sleep(0.5)  # O(1)


def newest_summary_path(path: Path) -> Path:  # O(1) total
    ptr = _pointer(path)  # O(1)
    if ptr and ptr.get("mode") == "full" and Path(str(ptr["summary"])).is_file():  # O(1)
        return Path(str(ptr["summary"]))  # O(1)
    return path  # O(1)


BASE_SKIPS_FILE = "test-summary-base.json"  # O(1)


def base_skipped(summary_path: Path, base: str | None) -> set[str] | None:  # O(file size) total
    """The test ids the run's base commit skips too (`run_tests --base-skips` writes the file beside the summary), or None
    when the file is missing, not a base file, or was made for another base (prefix match either way; no `base`: any)."""
    d = load_summary(summary_path.parent / BASE_SKIPS_FILE)  # O(file size)
    if d is None or d.get("mode") != "base" or not isinstance(d.get("skipped_tests"), list):  # O(1)
        return None  # O(1)
    have = str(d.get("base") or "")  # O(1)
    if base and have and not (have.startswith(base) or base.startswith(have)):  # O(1)
        return None  # O(1)
    return {str(t) for t in d["skipped_tests"]}  # O(S)


def run_summaries(path: Path) -> list[dict[str, Any]]:  # O(S log S + S*file size) total
    """Every readable test summary of the run, newest first: the one the packet reads, then `path` and `test-summary-*.json` by mtime."""
    first = newest_summary_path(path)  # O(1)
    rest = [path] + [p for p in path.parent.glob("test-summary-*.json") if p.name != BASE_SKIPS_FILE]  # the base-skips file is no run (#886) | O(S)

    def mtime(p: Path) -> float:  # O(1)
        try:  # O(1)
            return p.stat().st_mtime  # O(1)
        except OSError:  # O(1)
            return 0.0  # O(1)
    rest.sort(key=mtime, reverse=True)  # O(S log S)
    out: list[dict[str, Any]] = []  # O(1)
    seen: set[Path] = set()  # O(1)
    for p in [first] + rest:  # O(S)
        if p in seen:  # O(1)
            continue  # O(1)
        seen.add(p)  # O(1)
        d = load_summary(p)  # O(file size)
        if d is not None:  # O(1)
            out.append(d)  # O(1)
    return out  # O(1)


def _listed(entry: dict[str, Any], summary: dict[str, Any]) -> bool:  # O(F*m) total
    """The summary lists this failure: a `file::test: message` line for the entry's test, under the entry's file or,
    for a run_tests entry, under any file key (runs may key a JUnit file differently). The 200-char cuts of
    make_entry (an ellipsis) and write_summary (a short line) still match."""
    tid = str(entry.get("context", "")).split(": ", 1)[0]  # O(m)
    cut = tid.endswith("\u2026")  # O(1)
    tid = tid.rstrip("\u2026")  # O(m)
    want = tid if cut else tid + ":"  # O(m)
    file, any_file = str(entry.get("file", "")), entry.get("agent") == "run_tests"  # O(1)
    for f in summary.get("failures") or []:  # O(F) iterations
        line = str(f)  # O(m)
        where, sep, rest = line.partition("::")  # O(m)
        if not sep or (where != file and not any_file):  # O(1)
            continue  # O(1)
        if rest == tid or rest.startswith(want) or (len(line) >= 200 and want.startswith(rest)):  # O(m)
            return True  # O(1)
    return False  # O(1)


def _full_ran(summary: dict[str, Any]) -> bool:  # O(F) total
    """A full run that ran tests: a crash (an `error` key; older summaries: a bare error line without `::`) decides nothing."""
    fails = summary.get("failures") or []  # O(1)
    return bool((summary.get("mode") == "full" and not summary.get("error") and isinstance(fails, list)  # O(1)
            and not summary.get("recorded")  # a recorded run (run_tests --record) never closes incidents | O(1)
            and all("::" in str(f) for f in fails)  # O(F)
            and any(isinstance(summary.get(k), int) and summary[k] > 0 for k in ("passed", "failed", "skipped"))))  # O(1)


def _num(v: object) -> float | None:  # O(1) total
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None  # O(1)


def _started_before(summary: dict[str, Any], entry: dict[str, Any]) -> bool:  # O(1) total
    """The run started before the entry was logged, so it never ran the failing code; unknown times: False (#101)."""
    started, logged = _num(summary.get("started")), _num(entry.get("epoch"))  # O(1)
    return started is not None and logged is not None and started <= logged  # O(1)


def _has_result(summary: dict[str, Any]) -> bool:  # O(1) total
    """A run that ran tests: no `error`, and passed + failed + skipped above zero."""
    return bool(not summary.get("error") and sum(v for k in ("passed", "failed", "skipped") if isinstance((v := summary.get(k)), int)) > 0)  # O(1)


def stale_in_run(entry: dict[str, Any], summaries: list[dict[str, Any]]) -> bool:  # O(S*F) total
    """The newest summary that covers the entry decides; none covers it: not stale. A summary covers an entry when
    it holds the entry's file or lists the failure; a full run also covers every `run_tests` failure, so a later
    full run closes each one it does not list, `-` entries from runners without JUnit included (#81). A run that
    started before the entry was logged covers nothing (#101). A resolve record is never stale, so a later green run
    cannot drop it and surface an older entry at its spot (#1506)."""
    if is_ruling(entry):  # O(1)
        return False  # O(1)
    summaries = [s for s in summaries if isinstance(s, dict) and isinstance(s.get("failures") or [], list)]  # a malformed summary (`failures` no list) decides nothing | O(S)
    kind = entry.get("kind")  # O(1)
    file = str(entry.get("file", ""))  # O(1)
    if kind == "no-result" or (kind == "test-failure" and file == "-"):  # a later run with a result closes it | O(1)
        task = entry.get("task")  # O(1)
        for s in summaries:  # O(S)
            if not isinstance(s, dict) or _started_before(s, entry) or not _has_result(s) or s.get("recorded"):  # O(1)
                continue  # O(1)
            if (task and s.get("task") == task) or (kind == "no-result" and s.get("mode") == "full"):  # the newest matching run decides | O(1)
                return bool(kind == "no-result" or (not s.get("failed") and not s.get("failures")))  # a `-` failure needs it green | O(1)
        if kind == "no-result":  # O(1)
            return False  # O(1)
    if kind != "test-failure":  # O(1)
        return False  # O(1)
    for s in summaries:  # O(S)
        if not isinstance(s, dict) or _started_before(s, entry):  # O(1)
            continue  # O(1)
        files = s.get("files")  # O(1)
        if isinstance(files, dict) and file in files:  # O(1)
            return stale_test_failure(entry, s)  # O(F)
        if _listed(entry, s):  # still failing in that run | O(F)
            return False  # O(1)
        if entry.get("agent") == "run_tests" and _full_ran(s):  # O(F)
            return True  # O(1)
    return False  # O(1)


OUTDATED_LINES = 30  # outdated lines in section 4, summary failures and incidents together | O(1)


def _imported_names(path: Path) -> set[str]:  # O(B) read + parse total
    """Every dotted name a module imports, with each dotted prefix (`from a.b import c` -> a, a.b, a.b.c)."""
    names: set[str] = set()  # O(1)
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8", errors="replace"))):  # O(B)
        if isinstance(node, ast.Import):  # O(1)
            dotted = [a.name for a in node.names]  # O(1)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:  # O(1)
            dotted = [node.module] + [f"{node.module}.{a.name}" for a in node.names]  # O(n)
        else:  # O(1)
            continue  # O(1)
        for d in dotted:  # O(n) iterations
            parts = d.split(".")  # O(m)
            names.update(".".join(parts[:k]) for k in range(1, len(parts) + 1))  # O(m^2)
    return names  # O(1)


def test_inputs(root: Path, test_file: str, changed: set[str] | None) -> list[str]:  # O(B + F*d) total
    """The test file, the changed `.py` files it imports, then the changed `conftest.py` files at or above its folder."""
    out = [test_file]  # O(1)
    f = root / test_file  # O(1)
    if changed is None or not test_file.endswith(".py") or not f.is_file():  # O(1)
        return out  # O(1)
    try:  # O(B)
        names = _imported_names(f)  # O(B)
    except (SyntaxError, ValueError, OSError):  # O(1)
        return out  # O(1)
    for c in sorted(changed):  # O(F) iterations
        if c.endswith(".py") and c != test_file and Path(c).name != "conftest.py" and (root / c).is_file() \
                and (module_name(root, root / c) in names or Path(c).stem in names):  # O(d)
            out.append(c)  # O(1)
    folder = Path(test_file).parent  # O(1)
    out += sorted(c for c in changed if Path(c).name == "conftest.py" and (Path(c).parent == folder or Path(c).parent in folder.parents))  # O(F log F)
    return out  # O(1)


def changed_after(root: Path, files: list[str], when: float) -> str | None:  # O(F) stat calls total
    """The first file whose mtime is later than `when`, or that is missing; None when every file is older."""
    for rel in files:  # O(F) iterations
        try:  # O(1)
            if (root / rel).stat().st_mtime > when:  # O(1)
                return rel  # O(1)
        except OSError:  # a missing file counts as changed | O(1)
            return rel  # O(1)
    return None  # O(1)


def outdated_failure(root: Path, test_file: str, when: float, changed: set[str] | None) -> str | None:  # O(B + F*d) total
    """The file that changed after a run at `when` (the test file, a conftest, an imported changed module), else None."""
    return changed_after(root, test_inputs(root, test_file, changed), when)  # O(B + F*d)


WARNING_CAP = 2000  # characters of one warning line  # O(1)


def warning_rows(value: object) -> list[str]:  # O(w) total
    """The `- WARNING:` lines for a summary's warning: a str is one line, a list one per item, any other value as JSON."""
    if isinstance(value, str):  # O(1)
        text = value.strip()  # O(w)
        if not text:  # O(1)
            return []  # O(1)
        return [f"- WARNING: {text[:WARNING_CAP]}{' (truncated)' if len(text) > WARNING_CAP else ''}"]  # O(w)
    if isinstance(value, (list, tuple)):  # O(1)
        return [r for item in value for r in warning_rows(item if isinstance(item, str) else str(item))]  # O(w)
    if not value:  # None, False, 0, empty containers | O(1)
        return []  # O(1)
    try:  # O(1)
        text = json.dumps(value, ensure_ascii=False, sort_keys=True)  # O(w)
    except (TypeError, ValueError):  # O(1)
        text = str(value)  # O(w)
    return warning_rows(text)  # O(w)


def _summary_rows(d: dict[str, Any], root: Path | None, changed: set[str] | None, base_skips: set[str] | None = None) -> tuple[list[str], int]:  # O(F*(B + d)) total
    failed = d.get("failures") or d.get("failed_tests") or []  # O(1)
    skipped = d.get("skipped_tests") or []  # O(1)
    started = _num(d.get("started"))  # a summary without a start time is never outdated | O(1)
    stale: dict[str, str | None] = {}  # test file -> the file that changed after the run | O(1)
    old: list[tuple[str, str]] = []  # O(1)
    cur: list[Any] = []  # O(1)
    for t in failed:  # O(F) iterations
        tf = str(t).split("::", 1)[0] if "::" in str(t) else ""  # O(m)
        if root is not None and started is not None and tf:  # O(1)
            if tf not in stale:  # O(1)
                stale[tf] = outdated_failure(root, tf, started, changed)  # O(B + F*d)
            why = stale[tf]  # O(1)
            if why:  # O(1)
                old.append((str(t), why))  # O(1)
                continue  # O(1)
        cur.append(t)  # O(1)
    total = int(d["failed"]) if isinstance(d.get("failed"), int) else len(failed)  # O(1)
    nfail = max(0, total - len(old))  # O(1)
    rows = [f"- passed {d.get('passed', '?')} · failed {total}{f' ({len(old)} outdated)' if old else ''} · skipped {d.get('skipped', len(skipped))}"]  # O(1)
    if d.get("mode") == "fast":  # O(1)
        rows.insert(0, "- full suite not run yet (it runs alongside this review); newest fast run:")  # O(1)
    elif d.get("mode") == "recorded":  # a run recorded outside run_tests is no full run (#593) | O(1)
        rows.insert(0, f"- recorded {d.get('scope') or 'external'} run outside run_tests (`{d.get('recorded') or '?'}`), not the full suite:")  # O(1)
    rows += [f"- OUTDATED: {t} ({f} changed after this run; the full suite decides)" for t, f in old[:OUTDATED_LINES]]  # O(min(30, old))
    rows += [f"- FAILING: {t}" for t in cur[:30]]  # O(min(30, cur))
    rows += [f"- SKIPPED: {t}{' (base skips too)' if base_skips and t in base_skips else ''}" for t in skipped[:30]]  # O(min(30, skipped))
    rows += warning_rows(d.get("warning"))  # O(w)
    return rows, nfail  # O(1)


def _started(d: dict[str, Any]) -> float | None:  # O(1)
    return _num(d.get("started"))  # O(1)


def _run_key(r: dict[str, Any]) -> tuple[Any, ...]:  # O(1)
    return (r.get("started"), r.get("mode"), r.get("passed"), r.get("failed"), r.get("skipped"), r.get("task"))  # O(1)


def full_and_newer(runs: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:  # O(S log S + S^2) total
    """The newest full run with a result (a recorded run is none, #593) and the distinct runs newer than it: timed ones started
    after it, newest first, then untimed ones (or any run when the full run is untimed) listed before it, in list order."""
    fulls = [r for r in runs if isinstance(r, dict) and r.get("mode") == "full" and not r.get("recorded") and _has_result(r)]  # O(S)
    if not fulls:  # O(1)
        return None, []  # O(1)
    full = max(fulls, key=lambda r: s if (s := _started(r)) is not None else float("-inf"))  # first of equals | O(S)
    t0 = _started(full)  # O(1)
    pos = next(i for i, r in enumerate(runs) if r is full)  # O(S)
    timed: list[dict[str, Any]] = []  # O(1)
    untimed: list[dict[str, Any]] = []  # O(1)
    for i, r in enumerate(runs):  # O(S) iterations
        if not isinstance(r, dict) or r is full:  # O(1)
            continue  # O(1)
        if t0 is not None and (sr := _started(r)) is not None:  # O(1)
            if sr > t0:  # O(1)
                timed.append(r)  # O(1)
        elif i < pos and _run_key(r) != _run_key(full):  # O(1)
            (timed if _started(r) is not None else untimed).append(r)  # O(1)
    timed.sort(key=lambda r: -(_started(r) or 0.0))  # O(S log S)
    newer: list[dict[str, Any]] = []  # O(1)
    keys: set[tuple[Any, ...]] = set()  # O(1)
    for r in timed + untimed:  # O(S) iterations
        k = _run_key(r)  # O(1)
        if k not in keys:  # O(1)
            keys.add(k)  # O(1)
            newer.append(r)  # O(1)
    return full, newer  # O(1)


def _run_label(r: dict[str, Any]) -> str:  # O(1)
    if r.get("mode") == "recorded":  # O(1)
        return f"recorded {r.get('scope') or 'external'}"  # O(1)
    return f"recorded {r.get('mode')}" if r.get("recorded") else str(r.get("mode"))  # O(1)


def _run_counts(r: dict[str, Any]) -> str:  # O(1)
    err = f"; error: {clip_text(str(r['error']), 120)}" if r.get("error") else ""  # O(1)
    return f"{r.get('passed', 0)} passed, {r.get('failed', 0)} failed, {r.get('skipped', 0)} skipped{err}"  # O(1)


def read_test_summary(path: Path, root: Path | None = None, changed: set[str] | None = None,  # O(file size + F*(B + d)) total
                      runs: list[dict[str, Any]] | None = None, ledger: Path | None = None, base_skips: set[str] | None = None) -> tuple[str, int]:  # O(1)
    full, newer = full_and_newer(runs or [])  # the full run is the result, whatever ran later (#593) | O(S log S)
    if full is None and not path.is_file():  # O(1)
        return "- no test summary recorded (`run_tests.py --full` runs alongside this review)", 0  # O(1)
    d = load_summary(path) if path.is_file() else None  # O(file size)
    if d is not None and root is not None:  # O(1)
        d = norm_summary(d, root)  # O(F*m)
    if full is not None and not (d is not None and d.get("error")):  # O(1)
        return _full_run_text(full, newer, root, changed, ledger, base_skips)  # O(F*(B + d))
    if d is None:  # O(1)
        return "- test summary unreadable", 0  # O(1)
    if not d.get("error"):  # a summary without `error` reads as before | O(1)
        rows, nfail = _summary_rows(d, root, changed, base_skips)  # O(F*(B + d))
        return "\n".join(rows), nfail  # O(1)
    err = clip_text(str(d["error"]), 200)  # O(1)
    if killed(d):  # O(1)
        rows, nfail = [f"- killed run, no result: {err}"], 0  # O(1)
    else:  # O(1)
        rows, nfail = [f"- run without a result: {err}", f"- FAILING: {err}"], 1  # O(1)
    rows += warning_rows(d.get("warning"))  # the behind-main hint rides on the errored run too | O(w)
    best = full if full is not None else next((r for r in (runs or []) if isinstance(r, dict) and _has_result(r)), None)  # O(S)
    if best is not None:  # O(1)
        more, n2 = _summary_rows(norm_summary(best, root) if root is not None and best is full else best, root, changed, base_skips)  # O(F*(B + d))
        rows += ["- newest run with a result:"] + more  # O(F)
        nfail += n2  # O(1)
        if full is not None:  # O(1)
            rows += _newer_and_after(full, [r for r in newer if _run_key(r) != _run_key(d)], ledger)  # O(S + C)
    return "\n".join(rows), nfail  # O(1)


def _newer_and_after(full: dict[str, Any], newer: list[dict[str, Any]], ledger: Path | None) -> list[str]:  # O(S + C) total
    rows: list[str] = []  # O(1)
    if len(newer) == 1:  # O(1)
        rows.append(f"- newer {_run_label(newer[0])} run (not the full run's result): {_run_counts(newer[0])}")  # O(1)
    elif newer:  # O(1)
        rows.append(f"- {len(newer)} newer runs (not the full run's result), newest {_run_label(newer[0])}: {_run_counts(newer[0])}")  # O(1)
    try:  # O(1)
        import finish  # lazy | O(1)
        after = finish.commits_after_full(ledger) if ledger is not None else []  # O(R*w)
    except Exception:  # noqa: BLE001 | O(1)
        after = []  # O(1)
    if after:  # O(1)
        rows.append(f"- committed after this full run: {', '.join(after)} (it does not cover them; rerun run_tests --full)")  # O(C)
    return rows  # O(1)


def _full_run_text(full: dict[str, Any], newer: list[dict[str, Any]], root: Path | None, changed: set[str] | None, ledger: Path | None,  # O(F*(B + d))
                   base_skips: set[str] | None = None) -> tuple[str, int]:  # O(1)
    rows, nfail = _summary_rows(norm_summary(full, root) if root is not None else full, root, changed, base_skips)  # O(F*(B + d))
    rows += _newer_and_after(full, newer, ledger)  # O(S + C)
    return "\n".join(rows), nfail  # O(1)


def outdated_incidents(root: Path, entries: list[dict[str, Any]], changed: set[str] | None) -> list[tuple[dict[str, Any], str]]:  # O(K*(B + F*d)) total
    """run_tests test-failure incidents whose test inputs changed after they were logged; agent-logged ones never."""
    out: list[tuple[dict[str, Any], str]] = []  # O(1)
    for e in entries:  # O(K) iterations
        epoch = e.get("epoch")  # O(1)
        if is_ruling(e) or e.get("kind") != "test-failure" or e.get("agent") != "run_tests" or _num(epoch) is None or e.get("file") in ("", "-"):  # a resolve record is never outdated | O(1)
            continue  # O(1)
        why = outdated_failure(root, str(e["file"]), float(_num(epoch) or 0.0), changed)  # O(B + F*d)
        if why:  # O(1)
            out.append((e, why))  # O(1)
    return out  # O(1)


def render_item(root: Path, it: Item, shown: set[tuple[str, int]], idx: str) -> str:  # O(B) per item (excerpt re-reads file)
    out = [f"### {idx} {it.title}"] + ([f"checker: {it.checker}"] if it.checker else [])  # O(1)
    if it.body:  # O(1)
        out.append(it.body)  # O(1)
    if it.file and it.file != "-":  # "-" means no file | O(1)
        key = (it.file, it.line)  # O(1)
        if key in shown:  # O(1)
            out.append("(excerpt shown with the item for the same location)")  # O(1)
        else:  # O(1)
            shown.add(key)  # O(1)
            out.append(fence(excerpt(root, it.file, it.line)))  # O(1)
    return "\n".join(out) + "\n"  # O(1)


def cap_text(s: str, limit: int, note: str = "(truncated)") -> str:  # O(len(s)) total
    if len(s) <= limit:  # O(len(s))
        return s  # O(len(s))
    return s[: max(0, limit - len(note) - 1)].rstrip() + "\n" + note  # O(len(s))


N_TOKEN, CUT_TOKEN = "@@N@@", "@@CUT@@"  # O(1) placeholders of the packet head, filled once the packet is assembled
SPEC_CHARS = 6000  # O(1) cap on an inline packet's spec section (#130)
SINCE_CHARS = 8000  # O(1) cap on section 0e, the delta since the reviewed head (#1570)
PREVIOUS_CHARS = 4000  # O(1) cap on the earlier review rounds section (#130)
COVERAGE_CHARS = 3000  # O(1) cap on a plan packet's coverage section (#144)


def spec_text(plan: Plan) -> str:  # O(L) total
    """The spec without its Review Focus section (section 7 shows that), headings two levels down under section 0."""
    lines = list(plan.lines)  # O(L)
    for idx, lvl, _title, _end in plan.headings:  # unfenced headings only | O(H) iterations
        lines[idx] = "#" * min(6, lvl + 2) + lines[idx].lstrip()[lvl:]  # O(m)
    drop = plan.review_focus_span()  # the section review_focus() shows | O(H)
    if drop:  # O(1)
        lines = lines[:drop[0]] + lines[drop[1]:]  # O(L)
    return "\n".join(lines).strip()  # O(L)


RULING_LINE = re.compile(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)?(?:\*\*)?Ruling\b[^:\n]{0,40}:")  # O(1)


def marked_cap(s: str, limit: int, what: str, path: Path | str) -> tuple[str, list[str]]:  # O(len(s)) total
    """S cut to LIMIT chars ending `(truncated: WHAT cut at LIMIT of N characters; read PATH in full)`, plus its note."""
    if len(s) <= limit:  # O(1)
        return s, []  # O(1)
    return (cap_text(s, limit, f"(truncated: {what} cut at {limit} of {len(s)} characters; read {path} in full)"),  # O(len(s))
            [f"{what} cut at {limit} of {len(s)} characters (read {path} in full)"])  # O(1)


def spec_section(plan: Plan, spec: Path, limit: int = SPEC_CHARS) -> tuple[str, list[str]]:  # O(L) total
    """Section 0's text and its cut notes: the spec's `Ruling:` lines go first (from the last one back, one marker where
    the first cut one stood), then the text from its end; both markers name `spec` to read in full."""
    text = spec_text(plan) or "(empty spec)"  # O(L)
    if len(text) <= limit:  # O(1)
        return text, []  # O(1)
    lines = text.split("\n")  # O(L)
    idx = [i for i, ln in enumerate(lines) if RULING_LINE.match(ln)]  # O(L)
    notes: list[str] = []  # O(1)
    if idx:  # O(1)
        total = len(idx)  # O(1)
        keep = total  # O(1)
        size = len(text)  # O(1)
        marker = ""  # O(1) | set in the loop before any use
        while keep >= 0:  # drop rulings from the last one back until text and marker fit | O(R) iterations
            if keep == total:  # O(1)
                keep -= 1  # O(1)
                size -= len(lines[idx[keep]]) + 1  # O(1)
                continue  # O(1)
            marker = f"(truncated: {total - keep} of {total} ruling lines cut at the spec cap; read {spec} in full)"  # O(1)
            if size + len(marker) + 1 <= limit or keep == 0:  # O(1)
                break  # O(1)
            keep -= 1  # O(1)
            size -= len(lines[idx[keep]]) + 1  # O(1)
        cut = set(idx[keep:])  # O(R)
        out = []  # O(1)
        for i, ln in enumerate(lines):  # O(L) iterations
            if i == idx[keep]:  # O(1)
                out.append(marker)  # O(1)
            if i not in cut:  # O(1)
                out.append(ln)  # O(1)
        text = "\n".join(out)  # O(L)
        notes.append(f"section 0: {total - keep} of {total} ruling lines cut (read {spec} in full)")  # O(1)
    text, more = marked_cap(text, limit, "spec", spec)  # O(L)
    return text, notes + [f"section 0: {n}" for n in more]  # O(1)


def packet_inputs(a: argparse.Namespace) -> tuple[bool, Plan, str]:  # O(W + L*m + H^2) total
    """(inline, plan or spec, earlier rounds text); a ToolError names a missing or contradictory flag."""
    inline = bool(getattr(a, "inline", False))  # O(1)
    spec, previous = getattr(a, "spec", None), getattr(a, "previous", None)  # O(1)
    if inline and not spec:  # O(1)
        raise ToolError("--inline needs --spec FILE (the spec, its rulings and a Review Focus section)")  # O(1)
    if inline and a.plan and not Path(a.plan).is_dir():  # a run folder is the state folder; a file is no plan here (#1575) | O(1)
        raise ToolError(f"--inline takes --spec in place of --plan; --plan may name only the run folder, got the file {a.plan} (#1575)")  # O(1)
    if spec and not inline:  # O(1)
        raise ToolError("--spec needs --inline")  # O(1)
    if not inline and not a.plan:  # O(1)
        raise ToolError("packet needs --plan, or --inline with --spec")  # O(1)
    if inline and spec and not Path(spec).is_file():  # O(1)
        raise ToolError(f"spec not found: {spec}")  # O(1)
    if previous and not Path(previous).is_file():  # O(1)
        raise ToolError(f"previous rounds not found: {previous}")  # O(1)
    prev = Path(previous).read_text(encoding="utf-8", errors="replace").strip() if previous else ""  # O(file size)
    return inline, parse_plan(spec if inline and spec else a.plan), prev  # O(W + L*m + H^2)


def packet_state(a: argparse.Namespace, root: Path) -> Path:  # O(1)
    """The packet's state folder: the run folder given as `--plan` with `--inline`, else root/.superlite (#1575)."""
    plan = getattr(a, "plan", None)  # O(1)
    if getattr(a, "inline", False) and plan and Path(plan).is_dir():  # O(1)
        return Path(plan)  # O(1)
    return root / ".superlite"  # O(1)


def test_log_text(path: Path) -> str | None:  # O(file size)
    """Section 4 text for a `--tests` file that is no summary JSON: its last 40 lines; None for a missing file or a JSON object (#1621)."""
    if not path.is_file():  # O(1)
        return None  # O(1)
    raw = path.read_text(encoding="utf-8", errors="replace")  # O(file size)
    try:  # O(1)
        if isinstance(json.loads(raw), dict):  # O(file size)
            return None  # O(1)
    except ValueError:  # O(1)
        pass  # O(1)
    body = "\n".join(raw.splitlines()[-40:])[-3000:]  # cut from the front | O(file size)
    return f"- test result from {path} (given with --tests; not a sl run_tests summary, so the packet cannot check it):\n{fence(body)}"  # O(1)


def seen_failing(entries: list[dict[str, Any]]) -> list[str]:  # O(K) total
    """Names of run_tests test failures whose location is resolved now, in log order without duplicates (#1621)."""
    done = superseded(entries)  # O(K)
    names: list[str] = []  # O(1)
    for e in entries:  # O(K) iterations
        if (e.get("agent") != "run_tests" or e.get("kind") != "test-failure" or (e.get("file", ""), e.get("line", 0)) not in done  # O(1)
                or str(e.get("resolution", "")).lower() in RESOLVED):  # a resolved row only closes its location, it names no test (#1621) | O(1)
            continue  # O(1)
        name = str(e.get("context", "")).split(": ", 1)[0]  # O(m)
        if name and "::" not in name:  # run_tests writes `<test name>: <message>` without the file, so prefix it (#1621) | O(m)
            name = f"{e.get('file', '')}::{name}"  # O(m)
        if name and name not in names:  # O(K)
            names.append(name)  # O(1)
    return names  # O(1)


def stale_previous(previous: str, sl: Path) -> str:  # O(1)
    """The warning when the findings ledger changed after the `--previous` rounds file was written, else "" (#1443)."""
    if not previous:  # O(1)
        return ""  # O(1)
    import finding_check  # lazy | O(1)
    ledger = sl / finding_check.LEDGER  # O(1)
    try:  # O(1)
        newer = ledger.stat().st_mtime > Path(previous).stat().st_mtime  # O(1)
    except OSError:  # no ledger: nothing to compare | O(1)
        return ""  # O(1)
    if not newer:  # O(1)
        return ""  # O(1)
    return (f"warning: --previous {previous} is older than the findings ledger {ledger} (a findings route or dismiss ran after it was written): "  # O(1)
            f"write it again with sl findings rounds --plan PLAN --out {previous}, then rebuild the packet (#1443)")  # O(1)


def cut_files(text: str) -> set[str]:  # O(len(text)) total
    """Files a rendered excerpt section leaves out (`Left out: ...` line) or truncates (`(truncated: ...; read <file> in full)`)."""
    out: set[str] = set()  # O(1)
    for ln in text.splitlines():  # O(lines) iterations
        if ln.startswith("Left out: "):  # O(1)
            out.update(x.strip() for x in ln[len("Left out: "):].split(",") if x.strip())  # O(len(ln))
        elif ln.startswith("(truncated: "):  # O(1)
            m = re.search(r"; read (.+) in full\)$", ln)  # O(len(ln))
            if m:  # O(1)
                out.add(m.group(1))  # O(1)
    return out  # O(1)


def head_cut_entries(cuts: list[str], must_read: list[str]) -> list[str]:  # O(cuts + F) total
    """The head's Cut entries: other entries in order, the `section 8 truncated: ` files merged into one entry at the
    first one's place, without the files the `Read in full` line already names (#1085)."""
    pre = "section 8 truncated: "  # O(1)
    files = [c[len(pre):] for c in cuts if c.startswith(pre) and c[len(pre):] not in must_read]  # O(cuts * F)
    out: list[str] = []  # O(1)
    placed = False  # O(1)
    for c in cuts:  # O(cuts) iterations
        if not c.startswith(pre):  # O(1)
            out.append(c)  # O(1)
        elif not placed:  # O(1)
            placed = True  # O(1)
            if files:  # O(1)
                out.append(pre + ", ".join(files))  # O(F)
    return out  # O(1)


def cut_code_files(text: str) -> list[str]:  # O(len(text) + F log F) total
    """Changed code files a rendered excerpt section cuts: `cut_files` without test files and `.md` files, sorted (#819)."""
    return sorted(f for f in cut_files(text) if not is_test_path(f) and not f.endswith(".md"))  # O(F log F)


def shard_path(out: Path) -> Path:  # O(1)
    """The tests shard next to a packet: `<stem>-tests.md` (#381)."""
    return out.with_name(out.stem + "-tests.md")  # O(1)


RENDER_EXTS = {".png", ".jpg", ".jpeg"}  # O(1)
RENDER_MAX = 20  # images listed in the packet | O(1)


RENDER_INDEX_LINE = re.compile(r"^\s*(?:[-*+]|\d+[.)])?\s*`?(?P<name>[^`/\\:]+?\.(?:png|jpe?g))`?\s*(?:[:–—-]\s*(?P<cap>.*?))?\s*$", re.IGNORECASE)  # O(1)
RENDER_CAPTION_MAX = 200  # O(1)


def read_render_index(d: Path) -> list[tuple[str, str]]:  # O(L) over the lines of index.md
    """Ordered, deduplicated `(image name, caption)` pairs of `<d>/index.md`; `[]` when it is no readable file (#558)."""
    f = d / "index.md"  # O(1)
    try:  # O(1)
        text = f.read_text(encoding="utf-8", errors="replace") if f.is_file() else ""  # O(L)
    except OSError:  # O(1)
        return []  # O(1)
    out: dict[str, str] = {}  # O(1)
    for line in text.splitlines():  # O(L)
        if line.strip().startswith("#"):  # O(1)
            continue  # O(1)
        m = RENDER_INDEX_LINE.match(line)  # O(1)
        if not m or m.group("name").strip() in out:  # O(1)
            continue  # O(1)
        cap = (m.group("cap") or "").strip()  # O(1)
        if len(cap) > RENDER_CAPTION_MAX:  # O(1)
            cap = cap[:RENDER_CAPTION_MAX - 3] + "..."  # O(1)
        out[m.group("name").strip()] = cap  # O(1)
    return list(out.items())  # O(L)


def render_section(root: Path) -> str:  # O(n log n) over the files in .superlite/render
    """The packet's `## Render evidence` section: the screenshots under .superlite/render (only those index.md names, when it does), or "" (#490, #558)."""
    d = root / ".superlite" / "render"  # O(1)
    if not d.is_dir():  # O(1)
        return ""  # O(1)
    imgs = sorted((f for f in d.iterdir() if f.is_file() and f.suffix.lower() in RENDER_EXTS), key=lambda f: f.name)  # O(n log n)
    if not imgs:  # O(1)
        return ""  # O(1)
    entries = read_render_index(d)  # O(L)
    names = {f.name: f for f in imgs}  # O(n)
    shown = [(names[n], c) for n, c in entries if n in names]  # O(L)
    missing = [n for n, _ in entries if n not in names]  # O(L)
    lines = ["## Render evidence",  # O(1)
             "Open each image with Read and judge the rendered UI against the spec and the Review Focus:"]  # O(1)
    if shown:  # O(1)
        lines += [f"- {f.resolve().as_posix()}" + (f": {c}" if c else "") for f, c in shown[:RENDER_MAX]]  # O(RENDER_MAX)
        if len(shown) > RENDER_MAX:  # O(1)
            lines.append(f"- (+{len(shown) - RENDER_MAX} more not listed)")  # O(1)
        other = len(imgs) - len(shown)  # O(1)
        if other:  # O(1)
            lines.append(f"- ({other} other image{'s' if other != 1 else ''} not named in index.md, not listed)")  # O(1)
    else:  # O(1)
        lines += [f"- {f.resolve().as_posix()}" for f in imgs[:RENDER_MAX]]  # O(RENDER_MAX)
        if len(imgs) > RENDER_MAX:  # O(1)
            lines.append(f"- (+{len(imgs) - RENDER_MAX} more not listed)")  # O(1)
    if missing:  # O(1)
        lines.append(f"- (index.md names files not found: {', '.join(missing)})")  # O(L)
    return "\n".join(lines) + "\n"  # O(RENDER_MAX)


def pin_head(parts: list[str], report: PinReport) -> list[str]:  # O(parts) the title and status line of a packet whose pin section is open or ruled (#1550)
    if not report.open + report.ruled:  # O(1)
        return parts  # O(1)
    out = list(parts)  # O(parts)
    if out[0] == "# Review packet: FAST PATH":  # O(1)
        out[0] = "# Review packet: REVIEW REQUIRED (pin changed)"  # O(1)
    first_h = next((i for i, x in enumerate(out) if x.startswith("## ")), len(out))  # O(parts)
    st = next((i for i in range(first_h) if out[i].startswith(("Nothing is open", "Open items: "))), None)  # O(parts) the cut-diff variant `Nothing is open, but ...` too
    if st is not None and out[st].startswith("Nothing is open:"):  # O(1)
        out[st] = (f"Open items: {report.open} pin file(s) changed after the pin, missing or without a pin point; "  # O(1)
                   f"{report.ruled} ruled (section 0d).")  # O(1)
    elif st is not None:  # O(1)
        out[st] += f" Pin: {report.open} open, {report.ruled} ruled (section 0d)."  # O(s)
    return out  # O(parts)


def cmd_packet(a: argparse.Namespace) -> int:  # O(S*B + I*B + I log I) + git/python subprocesses total
    inline, plan, previous = packet_inputs(a)  # O(W + L*m + H^2)
    root = Path(a.root).resolve()  # O(1)
    sl = packet_state(a, root)  # O(1)
    since = getattr(a, "since", None)  # O(1)
    if since:  # O(1)
        try:  # O(1)
            ok = subprocess.run(["git", "-C", str(root), "rev-parse", "--verify", "-q", since + "^{commit}"],  # O(1) + 1 git spawn
                                capture_output=True, text=True, timeout=30)  # O(1)
        except (OSError, subprocess.TimeoutExpired):  # O(1)
            ok = None  # O(1)
        if ok is None or ok.returncode != 0:  # O(1)
            raise ToolError(f"--since {since} is not a commit (#1570)")  # O(1)
        since = ok.stdout.strip()  # O(1)
    warning = stale_previous(getattr(a, "previous", None) or "", sl)  # O(1)
    if warning:  # O(1)
        print(warning, file=sys.stderr)  # O(1)
    try:  # O(1)
        import render_edit  # lazy | O(1)
        left = render_edit.applied(sl)  # O(a log a)
    except Exception:  # noqa: BLE001 | any failure reads as none applied | O(1)
        left = []  # O(1)
    if left:  # O(1)
        print(f"BLOCKED: render edits still applied: {', '.join(left)}; run sl render_edit restore first")  # O(a)
        return 2  # O(1)
    log = Path(a.log) if a.log else sl / "incidents.jsonl"  # O(1)
    probes = Path(a.probes) if a.probes else sl / "probes"  # O(1)
    out = Path(a.out) if a.out else sl / "review-packet.md"  # O(1)
    tests = Path(a.tests) if a.tests else sl / "test-summary.json"  # O(1)
    cap = int((DEFAULT_TOKENS if a.max_tokens is None else a.max_tokens) * CHARS_PER_TOKEN)  # without --max-tokens it grows with the excerpts below | O(1)
    inputs = {rel_to(root, p) for p in (getattr(a, "spec", None), getattr(a, "previous", None), out, out.parent / "review-since.diff", shard_path(out)) if p}  # never new files; the packet's own delta and shard files too (#1570) | O(1)
    fresh = untracked_files(root, inputs) if inline else []  # O(F log F) + git spawn
    extra, n_more = fresh[:MAX_UNTRACKED], max(0, len(fresh) - MAX_UNTRACKED)  # two git spawns per file shown | O(1)

    wait_for_full(tests, a.wait_timeout)  # O(timeout / 0.5)
    tests = newest_summary_path(tests)  # O(1)
    summary = load_summary(tests)  # O(file size)
    entries = read_incidents(log, root)  # O(file size)
    every_entry = entries  # the seen-failing read uses the whole log, before any filter (#1621) | O(1)
    runs = run_summaries(Path(a.tests) if a.tests else sl / "test-summary.json") or ([summary] if summary else [])  # O(S log S)
    runs = [norm_summary(r, root) for r in runs]  # O(S*F*m)
    base_ok = False  # O(1)
    if a.base:  # O(1)
        try:  # O(1)
            base_ok = subprocess.run(["git", "-C", str(root), "rev-parse", "--verify", "-q", a.base + "^{commit}"],  # O(1) + 1 git spawn
                                     capture_output=True, timeout=30).returncode == 0  # O(1)
        except (OSError, subprocess.TimeoutExpired):  # git missing or hanging: treat as no base | O(1)
            base_ok = False  # O(1)
    changed = changed_since(root, a.base) if base_ok else None  # O(F)
    entries, gone_files = split_gone(root, entries, changed)  # incidents on files no longer on disk are left out | O(K*F)
    rulings = ledger_rulings(Path(a.ledger) if getattr(a, "ledger", None) else sl / "progress.md")  # O(file size)
    ruled_out = [e for e in entries if ruled(e, rulings)]  # O(K*R*m)
    entries = [e for e in entries if not ruled(e, rulings)]  # O(K*R*m)
    n_all = len(entries)  # O(1)
    entries = [e for e in entries if not stale_in_run(e, runs)]  # O(K*S*F)
    gone = outdated_incidents(root, entries, changed)  # run_tests failures whose code changed after the run | O(K*(B + F*d))
    gone_ids = {id(e) for e, _ in gone}  # O(K)
    entries = [e for e in entries if id(e) not in gone_ids]  # O(K)
    n_gone = len(gone)  # O(1)
    n_stale = n_all - len(entries) - n_gone  # outdated ones are counted on their own line, not as stale | O(1)
    items = incident_items(entries) + read_probe_failures(probes)  # O(K + R)
    if not inline:  # probe coverage needs plan tasks; an inline build ran no probes (#130) | O(1)
        items += uncovered_items(plan, root, entries)  # O(pkgs*cats*...)
    if changed is not None:  # O(1)
        items += claimed_fix_items(entries, changed, root)  # O(K + F)
    mismatches, n_checked = ([], 0) if inline else check_interfaces(plan, root, None, committed_tasks(Path(a.ledger) if getattr(a, "ledger", None) else sl / "progress.md"))  # O(P) + 1 subprocess
    for m in mismatches:  # O(Mm) iterations
        items.append(Item("contract", (2, m.file, m.line, m.msg), f"{m.file}:{m.line}  part1 {m.task}",  # O(1)
                          f"- {m.msg}", m.file, m.line, "pt_review contract check (tool)", True))  # O(1)
    items.sort(key=lambda i: i.rank)  # O(I log I)
    counts = {s: sum(1 for i in items if i.section == s) for s in ("incidents", "probes", "uncovered", "contract", "claimed")}  # O(5*I)
    skips_at_base = base_skipped(Path(a.tests) if a.tests else sl / "test-summary.json", a.base)  # O(file size)
    tests_text, nfail = read_test_summary(tests, root, changed, runs, Path(a.ledger) if getattr(a, "ledger", None) else sl / "progress.md", skips_at_base)  # O(F*(B + d))
    log_text = test_log_text(Path(a.tests)) if a.tests else None  # O(file size)
    if log_text is not None:  # a log file is shown, never read as a summary (#1621) | O(1)
        tests_text, nfail = log_text, 0  # O(1)
    seen = seen_failing(every_entry)  # O(K)
    if seen:  # O(1)
        tests_text += f"\n- seen failing, then fixed: {len(seen)} test(s): {', '.join(seen[:10])}{f' (+{len(seen) - 10} more)' if len(seen) > 10 else ''}"  # O(1)
    if skips_at_base is None and "- SKIPPED: " in tests_text:  # O(len)
        print(f"note: skipped tests not compared with the base; run {Path(__file__).resolve().parent / 'sl'} run_tests --base-skips, then rebuild the packet")  # O(1)
    shown_old = tests_text.count("\n- OUTDATED: ") + tests_text.startswith("- OUTDATED: ")  # O(len)
    seen_loc: set[tuple[Any, ...]] = set()  # O(1)
    for e, why in gone:  # O(K) iterations
        loc = (e.get("file"), e.get("line"))  # O(1)
        if loc in seen_loc or shown_old >= OUTDATED_LINES:  # O(1)
            continue  # O(1)
        seen_loc.add(loc)  # O(1)
        shown_old += 1  # O(1)
        tests_text += f"\n- OUTDATED incident: {e.get('file')}:{e.get('line')} {clip_text(str(e.get('context', '')), 120)} ({why} changed after it)"  # O(1)
    n_open = sum(counts.values()) + (1 if nfail else 0)  # O(1)
    fast = n_open == 0 and not inline  # an inline build had no reviewer, so nothing is verified yet (#130) | O(1)
    withdrawn = ("a --tests log the packet cannot check" if log_text is not None else "a second pass (--since)" if since else "")  # O(1)
    if fast and withdrawn:  # a text log or a second pass has no checked result, so nothing is verified (#1621, #1570) | O(1)
        fast = False  # O(1)
    tool_only = not fast and not inline and not nfail and not withdrawn and all(i.tool for i in items)  # every open item is a tool check, none an agent finding or a red test (#12) | O(I)

    seams = cross_package_calls(root)  # O(S*B)
    seam_text = "\n".join(seams) if seams else "- none"  # O(1)
    cuts: list[str] = []  # every cut of the packet, named in its head and on stdout (#591) | O(1)
    if len(seam_text) > 5000:  # O(1)
        seam_text = cap_text(seam_text, 5000, f"- (+ more calls omitted; {len(seams)} total)")  # O(1)
        cuts.append(f"section 5: {len(seams)} seam calls, some omitted")  # O(1)
    focus = plan.review_focus() or "(plan has no Review Focus section)"  # never cut | O(1)
    ranges = run_ranges(root, a.base)  # one range resolution for the stat and the hunks (#113) | O(F + file size) + git spawns
    diff = git_diff_stat(root, a.base, ranges, extra)  # never cut | O(X) + git spawns
    if n_more:  # the note survives the stat cap | O(1)
        diff += f"\n(+{n_more} more untracked files not shown)"  # O(1)
    hot: list[str] = []  # hot-spot files: those the ranked items point at, in rank order | O(1)
    for it in items:  # O(I) iterations
        rel = rel_to(root, root / it.file) if it.file else None  # O(d)
        if rel and rel not in hot:  # O(H)
            hot.append(rel)  # O(1)
    ex_budget = ex_init = max(2000, cap // 3)  # O(1)
    got = changed_diffs(root, a.base, hot, ranges, extra)  # O(X) + git spawns
    if got is not None and a.max_tokens is None:  # the default scales with the changed code, up to AUTO_MAX_TOKENS (#80) | O(1)
        rest = cap - ex_budget  # O(1)
        ex_budget = min(max(ex_budget, excerpt_need(got[1])), int(AUTO_MAX_TOKENS * CHARS_PER_TOKEN) - rest)  # O(X)
        cap = rest + ex_budget  # O(1)
    raw_ex = render_excerpts(*got, budget=ex_budget, hot=hot) if got is not None else "- (not a git repository)"  # O(X)
    shown_diffs = got  # what section 8 renders from, to shrink it again when the packet is over the cap | O(1)
    shard = shard_path(out)  # O(1)
    shard_text, shard_line = "", ""  # O(1)
    if got is not None and any(is_test_path(f) for f in cut_files(raw_ex)):  # a changed test file would not show in full: all go to the shard (#381) | O(X)
        t_changed = [f for f in got[0] if is_test_path(f)]  # O(F)
        t_diffs = [(f, ln) for f, ln in got[1] if is_test_path(f)]  # O(F)
        n_diffs = [(f, ln) for f, ln in got[1] if not is_test_path(f) or f in hot]  # hot test files stay in section 8 too (#80) | O(F*H)
        if a.max_tokens is None:  # recompute the auto budget from the non-test files | O(X)
            rest = cap - ex_budget  # O(1)
            ex_budget = min(max(ex_init, excerpt_need(n_diffs)), int(AUTO_MAX_TOKENS * CHARS_PER_TOKEN) - rest)  # O(X)
            cap = rest + ex_budget  # O(1)
        raw_ex = render_excerpts([f for f in got[0] if not is_test_path(f) or f in hot], n_diffs, budget=ex_budget, hot=hot)  # O(X)
        shown_diffs = ([f for f in got[0] if not is_test_path(f) or f in hot], n_diffs)  # O(F*H)
        shard_cap = int((AUTO_MAX_TOKENS if a.max_tokens is None else a.max_tokens) * CHARS_PER_TOKEN)  # O(1)
        shard_head = ("# Review packet shard: test files\n"  # O(1)
                      f"packet: {out.absolute()}\n"  # O(1)
                      "This file is part of the review packet: the full diffs of the changed test files.\n"  # O(1)
                      f"This shard has {N_TOKEN} lines and ends with `End of shard ({N_TOKEN} lines)`; when one Read stops early, Read on with an offset.\n\n"  # O(1)
                      "## 9. Test files (full diffs)\n")  # O(1)
        shard_cap -= 120  # room for the End line (#1582) | O(1)
        shard_text = cap_text(shard_head + render_excerpts(t_changed, t_diffs, per_file=10**9,  # O(X)
                                                           budget=max(0, shard_cap - len(shard_head)), hot=t_changed), shard_cap).rstrip("\n")  # O(X)
        shard_n = shard_text.count("\n") + 1 + 2  # the blank line and the End line | O(X)
        shard_text = shard_text.replace(N_TOKEN, str(shard_n), 2) + f"\n\nEnd of shard ({shard_n} lines)\n"  # only the head's two tokens | O(X)
        shard_line = (f"Tests shard: {len(t_changed)} changed test file(s) are not in section 8 "  # O(1)
                      f"(truncated: test diffs over the size limit; read {shard.absolute()} in full); "  # O(1)
                      f"it has {shard_n} lines: read it to its End line")  # O(1)

    import findings  # lazy | O(1)
    front: list[str] = []  # an inline build's spec, then earlier review rounds (#130) | O(1)
    if inline:  # O(1)
        spec_body, spec_notes = spec_section(plan, Path(a.spec).absolute(), SPEC_CHARS)  # O(L)
        front += ["## 0. Spec", spec_body, ""]  # O(L)
        cuts += spec_notes  # O(1)
    prev_path = Path(a.previous).absolute() if previous else sl / "findings.jsonl"  # O(1)
    if since and not previous:  # a second pass reads the rounds from the findings ledger (#1570) | O(r)
        try:  # O(1)
            import finding_check  # lazy | O(1)
            rows = finding_check.load(sl)  # O(r)
            previous = findings.rounds_text(rows, root) if rows else ""  # O(r log r)
        except Exception:  # noqa: BLE001 | an import or read error counts as no rows | O(1)
            previous = ""  # O(1)
    if previous:  # O(1)
        prev_body, prev_notes = marked_cap(previous, PREVIOUS_CHARS, "earlier rounds", prev_path)  # O(P)
        front += ["## 0b. Earlier review rounds (findings and their fixes)", prev_body, ""]  # O(P)
        cuts += [f"section 0b: {n}" for n in prev_notes]  # O(1)
    if not inline:  # a plan's decision-category table; an inline packet's section 0 already shows the spec's (#144) | O(L)
        from plan_tools import load_coverage  # lazy: plan_tools imports this module | O(1)
        coverage = load_coverage()  # O(1)
        span = coverage.section_span(plan.lines)  # O(L)
        if span:  # O(1)
            body = "\n".join(plan.lines[span[0] + 1:span[1]]).strip()  # O(L)
            cov_body, cov_notes = marked_cap(body, COVERAGE_CHARS, "coverage", plan.path.absolute())  # O(L)
            front += ["## 0c. Coverage (decision categories from the plan)", cov_body, ""]  # O(L)
            cuts += [f"section 0c: {n}" for n in cov_notes]  # O(1)
    import plan_tools  # lazy: plan_tools imports this module | O(1)
    pin_src = a.spec if inline else a.plan  # O(1)
    pin_report = plan_tools.pin_section(Path(pin_src), root, a.base, Path(a.ledger) if getattr(a, "ledger", None) else sl / "progress.md") if pin_src else plan_tools.PinReport([], 0, 0)  # O(pin_section)
    front += pin_report.lines  # section 0d after 0c; it counts toward the cap | O(p)
    since_diff = out.parent / "review-since.diff"  # O(1)
    since_text = ""  # O(1)
    if since:  # section 0e: the delta since the reviewed head, whole in review-since.diff (#1570) | O(1)
        s_ranges = RunRanges([since], None, frozenset()) if (root / ".git").exists() else None  # a plain range to the working tree: no checkpoint, no moved files (#1570) | O(1)
        since_text = full_diff(root, since, s_ranges, fresh)  # O(X) + git spawns
        s_cut, s_notes = marked_cap(git_diff_stat(root, since, s_ranges, extra) + "\n" + since_text, SINCE_CHARS, "since delta", since_diff.absolute())  # the cap covers the stat and the hunks (#1570) | O(X)
        s_mark = s_cut.rsplit("\n", 1)  # the truncation note is the last line; it stays outside the fence (#1570) | O(X)
        s_body = fence(s_mark[0]) + "\n" + s_mark[1] if s_notes else fence(s_cut)  # one fence sized for the delta's own backticks | O(X)
        front += [f"## 0e. Changes since the reviewed head {since[:12]}",  # O(1)
                  "Recheck each earlier finding (section 0b) against this delta; section 8 still shows the whole change.",  # O(1)
                  s_body, ""]  # O(X)
        cuts += [f"section 0e: {n}" for n in s_notes]  # O(1)
    if a.max_tokens is None:  # the default cap grows by these sections, as it does for the excerpts | O(1)
        cap += len("\n".join(front))  # O(1)
    note = findings.standing_note(sl)  # the lead's standing note, as the worker briefs carry it | O(file)
    try:  # fail open: a corrections error leaves the packet as it was | O(b)
        import corrections  # lazy | O(1)
        corr = corrections.section(root)  # O(b)
    except Exception:  # O(1)
        corr = None  # O(1)
    title = ("FAST PATH" if fast else "REVIEW REQUIRED (inline build)" if inline  # O(1)
             else "REVIEW REQUIRED (tool checks only)" if tool_only else "REVIEW REQUIRED")  # O(1)
    head = [  # O(1)
        f"# Review packet: {title}",  # O(1)
        f"{'spec' if inline else 'plan'}: {plan.path.name}",  # O(1)
        "Answer in one turn: a verdict, then findings as `file:line - problem - fix`. Read the whole packet first; "  # O(1)
        "beyond it, Read only a file a `read <path> in full` marker or the Cut line names, the Render evidence images "  # O(1)
        "and what your brief names. Anything marked unverified is judged from its excerpt or listed as a finding.",  # O(1)
        f"This packet has {N_TOKEN} lines and ends with `End of packet ({N_TOKEN} lines)`; when one Read stops early, Read on with an offset. "  # O(1)
        "An APPROVED that leaves lines unread is `Verdict: APPROVED (partial: lines A-B not read)`.",  # O(1)
        CUT_TOKEN,  # the Cut line, or nothing | O(1)
        ("Nothing is open: no open incidents, probe failures, unverified categories, contract mismatches or "  # O(1)
         "failing tests. Reply with a short APPROVED once you read it all." if fast else  # O(1)
         f"Open items: {n_open} (incidents {counts['incidents']}, probe failures {counts['probes']}, "  # O(1)
         f"unverified categories {counts['uncovered']}, contract mismatches {counts['contract']}, claimed fixes {counts['claimed']}, "  # O(1)
         f"failing tests {nfail}). Excerpts are +-12 lines."),  # O(1)
        *([shard_line] if shard_line else []),  # O(1)
        *([f"Nothing is open, but {withdrawn} is the only result: the fast path does not apply; review it."] if withdrawn and n_open == 0 and not inline else []),  # O(1)
        *([f"Second pass: section 0e holds the changes since the reviewed head {since[:12]}; recheck every earlier finding against them."] if since else []),  # O(1)
        *(["No earlier findings given: pass --previous F (sl findings rounds --plan P --out F writes it)."] if since and not previous else []),  # O(1)
        *(["Every open item comes from a tool check (its `checker:` line), none from an agent finding: "  # O(1)
           "confirm or dismiss each from its excerpt, one line why per dismissal; nothing is approved unread."] if tool_only else []),  # O(1)
        *(["Inline build: no package reviewer, probe or contract check ran, so nothing below is verified. Review the "  # O(1)
           "diff and the new files against the spec (section 0) and the Review Focus; list every defect as a finding."]  # O(1)
          if inline else []),  # O(1)
        "",  # O(1)
        *(["## Standing note", "", *note, ""] if note else []),  # never cut: part of the head | O(note)
        *([corr, ""] if corr else []),  # never cut: part of the head | O(b)
        *front,  # O(1)
    ]  # O(1)
    render = [render_section(root)] if render_section(root) else []  # after the Review Focus section | O(n log n)

    def tail_of(excerpts: str) -> list[str]:  # O(sum of text sizes)
        return ["## 4. Test summary", tests_text, "",  # O(1)
                "## 5. Cross-package seams (calls from one package into another)", seam_text, "",  # O(1)
                "## 6. Diff stat", fence(diff), "",  # O(1)
                "## 7. Review Focus", focus, "",  # O(1)
                *render,  # O(1)
                "## 8. Source excerpts (changed hunks of the hot-spot files)", excerpts, ""]  # O(1)
    excerpts = raw_ex  # O(1)
    tail = tail_of(excerpts)  # O(sum of text sizes)
    names = list(dict.fromkeys(e["file"] for e in gone_files))  # O(K)
    ruled_locs = list(dict.fromkeys(f"{e['file']}:{e.get('line')}" for e in ruled_out))  # O(K)
    ruled_names = ", ".join(ruled_locs[:5]) + (f", +{len(ruled_locs) - 5} more" if len(ruled_locs) > 5 else "")  # O(1)
    gone_names = ", ".join(names[:5]) + (f", +{len(names) - 5} more" if len(names) > 5 else "")  # O(1)
    sec_titles = {  # O(1)
        "incidents": "## 1. Open incidents (repeated file:line first, then unresolved, then low confidence)"  # O(1)
                     + (f"\ndropped {n_stale} stale test-failure incident(s)" if n_stale else "")  # O(1)
                     + (f"\nmoved {n_gone} outdated test-failure incident(s) to section 4" if n_gone else "")  # O(1)
                     + (f"\nleft out {len(gone_files)} incident(s) on files no longer on disk: {gone_names}" if gone_files else "")  # O(1)
                     + (f"\nleft out {len(ruled_out)} incident(s) a ledger Ruling: names: {ruled_names}" if ruled_out else ""),  # O(1)
        "probes": "## 2. Probe results: failures still open and unverified categories",  # O(1)
        "claimed": "## 3b. Claimed fixes not on disk (a reviewer logged these fixed, the file is unchanged since base)",  # O(1)
        "contract": ("## 3. Contract check: not run (inline build)" if inline else  # O(1)
                     f"## 3. Contract check: real signatures vs the plan's Produces ({n_checked} checked, "  # O(1)
                     f"{len(mismatches)} mismatch(es))"),  # O(1)
    }  # O(1)
    fixed_len = len("\n".join(head + tail)) + 400 + sum(len(t) + 40 for t in sec_titles.values())  # O(sum of text sizes)
    if fixed_len > cap and shown_diffs is not None:  # over the cap only section 8 shrinks; the stat and the Review Focus stay whole (#591) | O(X)
        excerpts = render_excerpts(*shown_diffs, budget=max(0, len(raw_ex) - (fixed_len - cap)), hot=hot)  # O(X)
        tail = tail_of(excerpts)  # O(sum of text sizes)
        fixed_len = len("\n".join(head + tail)) + 400 + sum(len(t) + 40 for t in sec_titles.values())  # O(sum of text sizes)
    budget = max(cap - fixed_len, 3000)  # floor: a cut-proof stat and focus must not push every open item out of sections 1-3 | O(1)
    chosen: list[tuple[Item, str]] = []  # O(1)
    used, shown = 0, set()  # O(1)
    omitted = {s: 0 for s in counts}  # O(1)
    stopped = False  # O(1)
    for n, it in enumerate(items, 1):  # O(I) iterations
        text = render_item(root, it, shown, f"[{n}]")  # O(B) per item, runs even after budget exhausted
        if stopped or (used + len(text) > budget and chosen):  # the first item always fits | O(1)
            stopped = True  # O(1)
            omitted[it.section] += 1  # O(1)
            continue  # O(1)
        chosen.append((it, text))  # O(1)
        used += len(text)  # O(1)
    parts = list(head)  # O(1)
    for sec in ("incidents", "probes", "contract", "claimed"):  # O(3) iterations
        parts.append(sec_titles[sec])  # O(1)
        sec_items = [t for it, t in chosen if it.section == sec or (sec == "probes" and it.section == "uncovered")]  # O(I) per section
        parts.extend(sec_items or ["- none\n"])  # O(1)
        om = omitted[sec] + (omitted["uncovered"] if sec == "probes" else 0)  # O(1)
        if om:  # O(1)
            parts.append(f"- ({om} lower-ranked item(s) omitted to stay within the size cap)\n")  # O(1)
    parts.extend(tail)  # O(1)
    if sum(omitted.values()):  # O(1)
        cuts.append(f"sections 1-3: {sum(omitted.values())} lower-ranked item(s) omitted")  # O(1)
    if excerpts.startswith("Left out: "):  # O(1)
        cuts.append("section 8 " + "left out: " + excerpts.split("\n", 1)[0][len("Left out: "):])  # O(len)
    for ln in excerpts.splitlines():  # O(lines) iterations
        mt = re.match(r"\(truncated: .*; read (.+) in full\)$", ln)  # O(len(ln))
        if mt:  # O(1)
            cuts.append(f"section 8 truncated: {mt.group(1)}")  # O(1)
    cut_code = cut_code_files(excerpts)  # code files whose diff section 8 cut: never the fast path (#819) | O(len(excerpts))
    if fast and cut_code:  # O(1)
        fast = False  # tool_only stays as computed above | O(1)
        parts = [("# Review packet: REVIEW REQUIRED (code diffs cut)" if i == 0 else  # O(parts)
                  "Nothing is open, but section 8 cut the diff of changed code files: read each file the `Read in full` line above names, "  # O(1)
                  "then review it; the fast path does not apply." if x.startswith("Nothing is open:") else x)  # O(1)
                 for i, x in enumerate(parts)]  # O(parts)
    pin_title = parts[0]  # O(1)
    parts = pin_head(parts, pin_report)  # O(parts)
    if parts[0] != pin_title:  # the pin withdrew the fast path | O(1)
        fast = False  # O(1)
    head_cuts = head_cut_entries(cuts, cut_code)  # O(cuts * F)
    cut_line = (f"Cut to fit the size cap: {'; '.join(head_cuts)}" if head_cuts else None)  # O(cuts)
    if cut_code:  # O(1)
        cut_line = (cut_line + "\n" if cut_line else "") + ("Read in full before your verdict (section 8 cut their diff; read each to its end, with offsets when one Read stops early): "  # O(1)
                                                            + ", ".join(cut_code))  # O(F)
    parts = [cut_line if x == CUT_TOKEN else x for x in parts]  # O(parts)
    body = "\n".join(x for x in parts if x is not None).rstrip("\n")  # O(output size)
    n_lines = body.count("\n") + 1 + 2  # the blank line and the End line; the N digits add no line | O(output size)
    n_at = next(i for i, x in enumerate(head) if N_TOKEN in x)  # the packet-size line, ahead of the spec, rounds and coverage in `front` | O(head)
    parts = [x.replace(N_TOKEN, str(n_lines)) if i == n_at and x is not None else x for i, x in enumerate(parts)]  # that line only: a spec, round or excerpt holding the token stays as is | O(parts)
    body = "\n".join(x for x in parts if x is not None).rstrip("\n")  # O(output size)
    text = body + f"\n\nEnd of packet ({n_lines} lines)\n"  # O(output size)
    out.parent.mkdir(parents=True, exist_ok=True)  # O(1)
    out.write_text(text, encoding="utf-8", newline="\n")  # O(1)
    if getattr(a, "full_diff", False):  # the whole diff, unclipped, next to the packet; no stdout line | O(1)
        (out.parent / "review-full.diff").write_text(full_diff(root, a.base, ranges, fresh), encoding="utf-8", newline="\n")  # O(X) + git spawns
    print(f"wrote {out} ({len(text)} chars, ~{int(len(text) / CHARS_PER_TOKEN)} tokens) - "  # O(1)
          f"{'FAST PATH' if fast else f'{n_open + pin_report.open} open item(s)'}{', inline build' if inline else ''}"  # O(1)
          f"{f', {len(cut_code)} cut code diff(s)' if cut_code else ''}")  # O(1)
    for note in cuts:  # O(cuts) iterations
        print(f"cut: {note}")  # O(1)
    if len(text) > cap:  # the packet stays whole: only section 8 shrank | O(1)
        print(f"packet over the size cap by {len(text) - cap} chars (the diff stat and the Review Focus are never cut)")  # O(1)
    if shard_text:  # O(1)
        shard.write_text(shard_text, encoding="utf-8", newline="\n")  # O(1)
        print(f"wrote {shard.absolute()} ({len(shard_text)} chars) - test files, full diffs")  # O(1)
    else:  # no shard now: an earlier round's shard must not survive | O(1)
        shard.unlink(missing_ok=True)  # O(1)
    if since:  # O(1)
        since_diff.write_text(since_text, encoding="utf-8", newline="\n")  # O(X)
        print(f"wrote {since_diff.absolute()} ({len(since_text)} chars) - changes since {since[:12]}")  # O(1)
    else:  # an earlier round's delta must not survive | O(1)
        since_diff.unlink(missing_ok=True)  # O(1)
    try:  # git missing or hanging: no reviewed-head line | O(1)
        head_sha = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=30) if (root / ".git").exists() else None  # O(1) + git spawn
    except (OSError, subprocess.TimeoutExpired):  # O(1)
        head_sha = None  # O(1)
    if head_sha is not None and head_sha.returncode == 0:  # O(1)
        try:  # O(1)
            dirty = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "-z"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)  # O(F) + git spawn
        except (OSError, subprocess.TimeoutExpired):  # O(1)
            dirty = None  # O(1)
        outside = [r for r in dirty.stdout.split("\0") if r and not r[3:].startswith(".superlite/")] if dirty is not None and dirty.returncode == 0 else []  # O(F)
        print(f"reviewed head: {head_sha.stdout.strip()}"  # O(1)
              f"{' (the tree has uncommitted changes, which a later --since <sha> shows again)' if outside else ''}")  # O(1)
    if pin_report.lines:  # the last stdout line | O(1)
        print(f"pin: {pin_report.files} file(s), {pin_report.open} open, {pin_report.ruled} ruled"  # O(1)
              f"{'; FAST PATH withdrawn: REVIEW REQUIRED (pin changed)' if parts[0] != pin_title else ''}")  # O(1)
    return 0  # O(1)


# --------------------------------------------------------------------------- CLI


def _positive_int(v: str) -> int:  # O(len(v)) total
    n = int(v)  # O(len(v))
    if n <= 0:  # O(1)
        raise argparse.ArgumentTypeError("must be a positive number of tokens")  # O(1)
    return n  # O(1)


def build_parser() -> argparse.ArgumentParser:  # O(1) total
    ap = argparse.ArgumentParser(prog="pt_review.py", description="Review-side plan tools.")  # O(1)
    sub = ap.add_subparsers(dest="cmd", required=True)  # O(1)
    for name in ("adapter", "packet", "contract"):  # O(3) iterations
        sp = sub.add_parser(name)  # O(1)
        sp.add_argument("--plan", required=name != "packet")  # packet checks it itself: --inline takes --spec instead | O(1)
        sp.add_argument("--root", default=".")  # O(1)
        if name == "adapter":  # O(1)
            sp.add_argument("--out")  # O(1)
        elif name == "packet":  # O(1)
            sp.add_argument("--log")  # O(1)
            sp.add_argument("--probes")  # O(1)
            sp.add_argument("--ledger", help="plan ledger whose `- Ruling:` lines leave incidents out (default .superlite/progress.md)")  # O(1)
            sp.add_argument("--out")  # O(1)
            sp.add_argument("--max-tokens", type=_positive_int, default=None,  # O(1)
                            help="packet size cap; default 20000, grown to fit every changed file's hunks up to 60000")  # O(1)
            sp.add_argument("--tests", help="test summary JSON (default .superlite/test-summary.json)")  # O(1)
            sp.add_argument("--wait-timeout", type=float, default=600.0,  # O(1)
                            help="seconds to wait for an older in-flight full run (default 600)")  # O(1)
            sp.add_argument("--base", help="git ref for the diff stat and source excerpts (default: the root commit)")  # O(1)
            sp.add_argument("--inline", action="store_true",  # O(1)
                            help="inline build: never the fast path, the spec as section 0, untracked files in the diff")  # O(1)
            sp.add_argument("--spec", help="with --inline: spec, rulings and Review Focus (markdown), in place of --plan")  # O(1)
            sp.add_argument("--since", help="reviewed head of an earlier round: section 0e shows the diff from it; review-since.diff holds it whole")  # O(1)
            sp.add_argument("--previous", help="earlier review rounds' findings and fixes (markdown), as section 0b")  # O(1)
            sp.add_argument("--full-diff", action="store_true",  # O(1)
                            help="also write the run's whole diff, unclipped, to review-full.diff next to --out")  # O(1)
        else:  # O(1)
            sp.add_argument("--seam", help="Ta,Tb: run parts 1-3 for that seam")  # O(1)
            sp.add_argument("--after", help="Tn: close the seam incidents that await Tn when their consumer tests now pass (exclusive with --seam)")  # O(1)
            sp.add_argument("--ledger", help="run ledger whose `- commit Tn <sha>` lines mark removing tasks committed (default <root>/.superlite/progress.md)")  # O(1)
            sp.add_argument("--log", help="append a verified/incident entry to this JSONL log "  # O(1)
                                          "(--seam default: <root>/.superlite/incidents.jsonl)")  # O(1)
            sp.add_argument("--timeout", type=float, default=300.0, help="consumer test timeout, seconds")  # O(1)
    return ap  # O(1)


def main(argv: list[str]) -> int:  # O(1) + dispatched command
    try:  # O(1)
        a = build_parser().parse_args(argv)  # O(1)
    except SystemExit as e:  # O(1)
        return int(e.code) if isinstance(e.code, int) else 2  # O(1)
    if getattr(a, "plan", None) and Path(a.plan).is_dir() and not (a.cmd == "packet" and getattr(a, "inline", False)):  # a run folder becomes its plan file (#1575) | O(d)
        import plan_tools  # lazy: plan_tools imports this module | O(1)
        try:  # O(1)
            a.plan = str(plan_tools.resolve_plan(a.plan))  # O(d)
        except plan_tools.PlanError as e:  # O(1)
            print(f"error: {e}", file=sys.stderr)  # O(1)
            return 2  # O(1)
    plan_arg = getattr(a, "plan", None) or getattr(a, "spec", None)  # O(1)
    IMPORT_ROOTS[:] = pyroots.import_roots(Path(getattr(a, "root", None) or ".").resolve(), str(Path(plan_arg).resolve()) if plan_arg else None)  # O(d)
    try:  # O(1)
        return {"adapter": cmd_adapter, "packet": cmd_packet, "contract": cmd_contract}[a.cmd](a)  # O(1)
    except ToolError as e:  # O(1)
        print(f"error: {e}", file=sys.stderr)  # O(1)
        return 2  # O(1)


if __name__ == "__main__":  # O(1)
    for stream in (sys.stdout, sys.stderr):  # O(2) iterations
        try:  # O(1)
            if isinstance(stream, io.TextIOWrapper):  # O(1)
                stream.reconfigure(encoding="utf-8")  # O(1)
        except (AttributeError, ValueError):  # O(1)
            pass  # O(1)
    sys.exit(main(sys.argv[1:]))  # O(1)
