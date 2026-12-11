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
"""
from __future__ import annotations

import argparse
import ast
import contextlib
import http.client
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import types
from collections.abc import Generator, Sequence, Set as AbstractSet
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn

if TYPE_CHECKING:
    from collections.abc import Callable
    from plan_tools import PinReport

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _pyrun as pyrun  # noqa: E402
import autocommit  # noqa: E402
import pyroots  # noqa: E402
import state  # noqa: E402

IMPORT_ROOTS: list[str] = []  # set once per command by main

CATEGORIES = ("deep", "numeric", "encoding", "protocol", "file", "state")
CHARS_PER_TOKEN = 1.9  # 20k tokens ~ 38k chars (plan section 5)
SEAM_LOCK = "seam-rerun.lock"  # machine-wide: part 3 runs share it, a retry holds it alone (#1420)
RESOLVED = {"fixed", "resolved", "closed", "wontfix", "accepted"}
PASS_STATUSES = {"pass", "passed", "ok"}
SKIP_DIRS = {".git", ".superlite", ".venv", "venv", "node_modules", "__pycache__", "tests",
             "test", "build", "dist", ".pytest_cache"}
TASK_RE = re.compile(r"^#{2,4}\s+([A-Z]{1,3}\d+[a-z]?)\b(.*)$")
LABEL_RE = re.compile(r"^\s*(?:[-*]\s+)?\*\*([A-Za-z][A-Za-z .-]*?):?\*\*:?\s*(.*)$")
EDGE_RE = re.compile(r"\b([A-Z]{1,3}\d+[a-z]?)(?:\[[^\]]*\])?\s*-->\s*(?:\|[^|]*\|\s*)?([A-Z]{1,3}\d+[a-z]?)\b")
HTTP_LINE_RE = re.compile(r"^(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s+(/\S*)\s*(.*)$")
TEST_PATH_RE = re.compile(r"(^|/)(tests?/|test_[^/]*$|[^/]*_test\.py$)")
_DECL_GENERIC = r"(class|interface|enum|fun|func|def|function|struct|record|trait)\s+{name}\b"
_JS_DECL = r"(class|function|interface|type|enum|const|let|var)\s+{name}\b"
_JS_METHOD = (r"^\s*(?:(?:public|private|protected|static|async|readonly|get|set|abstract|override|declare)\s+)*"
              r"\*?\s*#?{name}\s*[?!]?\s*(?:<(?:[^()]|\([^()]*\))*>\s*)?\((?:[^()]|\([^()]*\))*\)\s*[{:]")  # a method head: `)` then `{` or `: T`; wrapped params are joined by find_declaration
_JS_PROPERTY = r"^\s*(?:(?:readonly|static|public|private|protected|declare|override|abstract)\s+)*#?{name}\s*[?!]?\s*:"  # an object-literal or interface property; `case x:` is none
_JS_FNKEY = r"^\s*#?{name}\s*:\s*(?:async\s+)?(?:function\b|\((?:[^()]|\([^()]*\))*\)\s*=>|[A-Za-z_$][\w$]*\s*=>)"  # a .js object key whose value is a function or arrow function; wrapped heads are joined by find_declaration
_JS_CLASS_FIELD = r"^\s*(?:(?:static|readonly|declare|public|private|protected|override|accessor)\s+)*#?{name}\s*[?!]?\s*(?::[^=;]*)?(?:=(?![=>])|;|$)"  # a class field; used only on lines directly in a class body
JS_PLAIN_EXTS = (".js", ".mjs", ".jsx", ".cjs")
_JS_EXPORT = r"\b(?:module\.)?exports\.{name}\s*=(?!=)"  # a CommonJS export
TS_EXTS = (".ts", ".tsx", ".cts", ".mts")  # only these read a property as a declaration: `items: []` in a .js literal is a value
JS_EXTS = TS_EXTS + (".js", ".mjs", ".jsx", ".cjs")
JS_GENERATOR_RE = re.compile(r"\s*(?:\*[A-Za-z_$#]|#[A-Za-z_$])")
DECL_PATTERNS = {  # extension -> declaration regex with a {name} slot
    ".swift": r"(struct|class|enum|actor|protocol|func|typealias|let|var|extension|case)\s+(?:\w+\.)*{name}\b"
              r"|\bcase\s+(?:\w+\s*(?:\((?:[^()]|\([^()]*\))*\))?\s*(?:=\s*[^,]*)?,\s*)+{name}\b",  # a later name of `case a, b((Int, Int)), c = 1`
    **{e: "|".join((_JS_DECL, _JS_METHOD, _JS_EXPORT) + ((_JS_PROPERTY,) if e in TS_EXTS else (_JS_FNKEY,))) for e in JS_EXTS},
    ".go": r"(func(\s*\([^)]*\))?|type|var|const)\s+{name}\b",
    ".rs": r"(fn|struct|enum|trait|type|const|static|mod)\s+{name}\b",
    **{e: _DECL_GENERIC for e in (".kt", ".java", ".cs", ".rb", ".php")},
}
SWIFT_INIT_RE = r"(?<![\w.])init[?!]?\s*[(<]"  # `init(`, `init?(`, `init!(`, `init<T>(`; `self.init(` is a call, not a declaration
SWIFT_SUBSCRIPT_RE = r"(?<![\w.])subscript\s*[(<]"  # like init: no keyword before the name; `self.subscript(` is a call
SWIFT_BARE_RES = {"init": SWIFT_INIT_RE, "subscript": SWIFT_SUBSCRIPT_RE}
NAME_RE = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*")  # leading dotted identifier
NAME_END_RE = re.compile(r"$|[(:<]| ->")  # what may follow an unquoted symbol name; anything else is prose
SIG_END_RE = re.compile(r"\s*(?:\(|<(?![\s=])|:(?!//)(?=\s*\S)|->)")  # what follows a name in a signature: `(`, `<`, `: Type` or `->`; not a URL or a lone `label:`
DECL_END_RE = re.compile(r"\s*(?:$|[=,{])")  # what may follow a keyword-declared name: the end, `= value`, `{`
CALL_RE = re.compile(r"\s*\(\s*(?:[A-Za-z_]\w*\s*:\s*)*\)\s*")  # a call's tail, nothing typed: `()`, `(for:in:)`
LIST_GLUE_RE = re.compile(r"[,;&]|\b(?:and|or)\b")  # what joins the spans of a leading list
CASE_ITEM_RE = re.compile(r"([A-Za-z_]\w*)\s*(?:\(.*\))?\s*(?:=.*)?")  # one element of a `case` list: `a`, `b(Int)`, `c = 1`
DECL_PREFIX_RE = re.compile(r"(?:(?:public|private|internal|fileprivate|open|final|static|export|default|async|abstract|override|mutating|indirect|lazy|convenience|required"
                            r"|struct|class|enum|actor|protocol|typealias|extension|interface|trait|func|fn|def|fun|function|type|let|var|const|case|record|mod)\s+)+")  # leading modifiers and declaration keywords
NON_NAME_WORDS = frozenset({"throws", "rethrows", "readonly", "suspend"})  # keywords outside DECL_PREFIX_RE that never name a symbol after a keyword prefix (`async throws`, `public readonly`) (#1319)
FILE_SUFFIXES = {e.lstrip(".") for e in DECL_PATTERNS} | {"py", "md", "json", "yml", "yaml", "toml", "txt"}  # a name ending in one is a file name
STRING_RE = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'')
DOCS_NOTES: list[str] = []  # tasks with Produces but no code files in the last check_interfaces call
AMBIGUOUS_NOTES: list[str] = []  # Produces names matching several owned modules in the last check_interfaces call
REMOVED_NOTES: list[str] = []  # Produces items skipped because a committed task removes them, in the last check_interfaces call
COMMIT_LINE_RE = re.compile(r"^\s*[-*+]?\s*commit\s+([A-Z]{1,3}\d+[A-Za-z]?)\s+[0-9a-f]{7,40}")  # a copy of commit_task.COMMIT_LINE: commit_task imports pt_review
REMOVES_PRODUCER_RE = re.compile(r"\(\s*([A-Z]{1,3}\d+[a-z]?)\s*\)\s*$")  # a trailing `(Tn)`: the producing task
REMOVES_PAREN_RE = re.compile(r"\([^()]*\)\s*$")  # any other trailing parenthetical: prose
AMBIGUOUS_ITEMS: list[Planned] = []  # the items behind AMBIGUOUS_NOTES, skipped by the comparison
DECLARED_NOTES: list[str] = []  # tasks checked by declaration in the last check_interfaces call
CONSUMER_EXT = {".html", ".htm", ".js", ".mjs", ".ts", ".jsx", ".tsx", ".vue", ".py"}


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
        here = str(Path(__file__).resolve().parent)
        if here not in sys.path:
            sys.path.append(here)
        from plan_tools import EG_RE  # lazy: plan_tools imports this module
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


def expand_braces(s: str) -> list[str]:
    m = re.search(r"\{([^{}]*)\}", s)
    if not m:
        return [s]
    out: list[str] = []
    for alt in m.group(1).split(","):
        out.extend(expand_braces(s[: m.start()] + alt.strip() + s[m.end():]))
    return out


def parse_plan(path: str | Path) -> Plan:
    p = Path(path)
    if not p.is_file():
        raise ToolError(f"plan not found: {p}")
    lines = p.read_text(encoding="utf-8").splitlines()
    fence_marker = ""
    fence_id = [0] * len(lines)  # list alloc
    fid = 0
    heads: list[tuple[int, int, str]] = []
    import plan_tools as _pt  # lazy: plan_tools imports this module lazily too
    refs = _pt.ref_headings(lines, [bool(f) for f in _pt.scan_fences(lines)[0]])  # reference lines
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


@dataclass
class Planned:
    task: str
    raw: str
    qual: str
    args_src: str | None  # None => "(...)": params unchecked
    ret: str | None
    plan_line: int = 0

    @property
    def parts(self) -> list[str]:
        return self.qual.split(".")


LIST_ITEM_RE = re.compile(r"^(?:`[^`]*`|[A-Za-z_][\w.]*\s*\((?:[^()`]|\([^()`]*\))*\))\s*(?:,|and\b|or\b|&|\+|/)\s*`")  # a list of backticked names, not one signature with a note


def parse_sig(item: str) -> tuple[str, str | None, str | None] | None:
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.append(here)
    from plan_tools import parse_signature  # lazy: plan_tools imports this module
    if LIST_ITEM_RE.match(item.strip()):  # planned_items splits it into its names
        return None
    sig = parse_signature(item)  # cuts the `(Tn)` ref and the trailing note
    if sig is None:
        return None
    name, args = str(sig["name"]), str(sig["args"])
    ret = None if sig["ret"] is None else str(sig["ret"])
    if ret is not None:
        try:
            ast.parse(ret, mode="eval")
        except SyntaxError:  # a return type that is not Python stays unchecked
            ret = None
    if args in ("...", "…"):
        return name, None, ret
    try:
        ast.parse(f"def _f({args}): pass")
    except SyntaxError:
        if _bases_only(args) is None:  # a dotted class bases list is not a def list
            return None
    return name, args, ret


LONE_TYPE_RE = re.compile(r"[A-Za-z_]\w*(?:<[^>]*>|\[[^\]]*\]|[?!]|\.[A-Za-z_]\w*)*\s*(?:$|[-=(\{\[<|&?!,;])")  # a lone type after `name:`; a second prose word is none
NUMBER_RE = re.compile(r"-?\d[\w.]*")
VALUE_WORDS = {"nil", "null", "true", "false", "undefined", "None"}
NOT_VALUE_LEADS = {"some", "any", "inout", "borrowing", "consuming", "sending", "isolated", "each", "repeat", "nonisolated", "suspend"}  # lower-case words that open a type
SWIFT_KT = (".swift", ".kt")
UNLABELLED_EXTS = SWIFT_KT + (".ts", ".tsx", ".java", ".cs")


def _top_scan(s: str, sep: str) -> list[int]:  # indexes of `sep` outside brackets and quotes
    out: list[int] = []
    depth, quote, i = 0, "", 0
    angle = 0  # open generic `<`, counted for a `,` split only
    while i < len(s):
        c = s[i]
        if quote:
            if c == "\\":
                i += 1
            elif c == quote:
                quote = ""
        elif c in "\"'":
            quote = c
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth = max(0, depth - 1)
        elif sep == "," and c == "<" and (s[i - 1:i].isalnum() or s[i - 1:i] == "_") and s[i + 1:i + 2] not in (" ", "="):  # `Name<` opens a generic, `a < b` does not
            angle += 1
        elif angle and c == ">" and s[i - 1:i] not in ("-", "="):  # not the `>` of `->` or `=>`
            angle -= 1
        elif depth == 0 and not angle and c == sep:
            if sep != "=" or (s[i - 1:i] not in ("<", ">", "!", "=") and s[i + 1:i + 2] not in ("=", ">")):
                out.append(i)
        i += 1
    return out


def _close_paren(s: str, open_at: int) -> int:  # index of the `)` matching s[open_at], or -1
    depth, quote, i = 0, "", open_at
    while i < len(s):
        c = s[i]
        if quote:
            if c == "\\":
                i += 1
            elif c == quote:
                quote = ""
        elif c in "\"'":
            quote = c
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                return i if c == ")" else -1
        i += 1
    return -1


def _is_value(t: str, exts: tuple[str, ...], labelled: bool) -> bool:  # a literal, `.member`, `<placeholder>` or (by language) a lower-case name
    t = t.strip()
    if not t or t.startswith("..."):  # `...` elides parameters or spreads a rest one, it is no `.member`
        return False
    if t[0] in "\"'.<" or NUMBER_RE.fullmatch(t) or t in VALUE_WORDS:
        return True
    m = NAME_RE.match(t)
    if not m:
        return False
    parts = m.group(0).split(".")
    if exts and all(e in SWIFT_KT for e in exts):
        if len(parts) == 1:
            return parts[0][0].islower() and parts[0] not in NOT_VALUE_LEADS
        return parts[-1][0].islower()
    if exts and all(e in UNLABELLED_EXTS for e in exts) and not labelled:
        return m.end() == len(t) and parts[0][0].islower() and parts[-1][0].islower()
    return False


def _value_slot(slot: str, exts: tuple[str, ...], labelled: bool = False) -> bool:  # one argument slot, or a `name: tail` tail, that passes a value
    eq = _top_scan(slot, "=")
    if eq:  # a top-level `= default` is dropped
        slot = slot[:eq[0]]
    colons = _top_scan(slot, ":")
    if colons:  # the part after the last colon is the type; an empty one is a selector label
        return _is_value(slot[colons[-1] + 1:], exts, True)
    return _is_value(slot, exts, labelled)


def _passes_value(rest: str, name_end: int, sig: re.Match[str], exts: tuple[str, ...], quoted: bool) -> bool:
    """True when the span is an expression or passes a value (call with a value argument, `name: value`): a use."""
    if rest[sig.end() - 1:sig.end()] == ":":  # `name: tail`; unquoted, prose may follow the type, so its lead decides
        tail = rest[sig.end():]
        return _value_slot(tail, exts, True) if quoted else _is_value(tail, exts, True)
    p = name_end
    while p < len(rest) and rest[p] == " ":
        p += 1
    if rest[p:p + 1] == "<":  # generic parameters before the call
        depth = 0
        while p < len(rest):
            depth += (rest[p] == "<") - (rest[p] == ">")
            p += 1
            if depth == 0:
                break
    if rest[p:p + 1] != "(":
        return False
    close = _close_paren(rest, p)
    if close < 0:
        return False
    if rest[close + 1:close + 2] in (".", "(", "["):  # a chained call or subscript is an expression
        return True
    args = rest[p + 1:close]
    cuts = [-1] + _top_scan(args, ",") + [len(args)]
    return any(_value_slot(args[a + 1:b], exts) for a, b in zip(cuts, cuts[1:]) if args[a + 1:b].strip())


def _span_names(s: str, quoted: bool, exts: tuple[str, ...] = ()) -> list[str]:
    """The names one backticked span (quoted) or one unquoted item declares; see symbol_names."""
    s = s.strip()
    if DECL_PREFIX_RE.fullmatch(s + " "):  # a span made only of modifiers and declaration keywords (`async let`, `static func`) declares nothing (#1319)
        return []
    kw = DECL_PREFIX_RE.match(s)
    rest = s[kw.end():] if kw else s
    if kw and kw.group(0).split()[-1] == "case":  # a case list declares every name in it, and must parse whole
        items = [CASE_ITEM_RE.fullmatch(part.strip()) for part in split_top(rest, ",")]
        return [c.group(1) for c in items if c] if items and all(items) else []
    m = NAME_RE.match(rest)
    if not m:
        return []
    if kw and m.group(0) in NON_NAME_WORDS and re.fullmatch(r"\s*(?:->.*)?", rest[m.end():]):  # an effect or modifier keyword ending the span or before a return arrow names nothing; `func suspend()` has a tail (#1319)
        return []
    sig = SIG_END_RE.match(rest, m.end())
    if quoted:  # a bare backticked word is prose
        ok = sig or (kw and DECL_END_RE.match(rest, m.end()))
    else:  # unquoted: a signature or a declaration whose name looks like a symbol
        ok = (NAME_END_RE.match(rest, m.end()) and (sig or kw)
              and (not kw or rest[0].isupper() or rest[m.end():m.end() + 1] in ("(", ":")))
    if ok and not kw and sig:  # keyword-led spans keep their rules
        if _passes_value(rest, m.end(), sig, exts, quoted):
            return []
        if not quoted and rest[sig.end() - 1:sig.end()] == ":" and not _lone_type(rest[sig.end():]):  # a `label: prose` lead
            return []
    return [m.group(0)] if ok else []


def _lone_type(tail: str) -> bool:
    t = tail.strip()
    return bool(t) and (t[0] in "[(@" or LONE_TYPE_RE.match(t) is not None)


def _is_use(span: str, before: str) -> bool:
    """A backticked call (`NSHomeDirectory()`, `urls(for:in:)`: empty parens or bare labels, nothing typed after) that
    prose precedes uses a name, it does not declare one (#102); `before` is the item text ahead of the span."""
    s = span.strip()
    m = NAME_RE.match(s)
    if not m or not CALL_RE.fullmatch(s, m.end()):
        return False
    before = re.sub(r"`[^`]*`", " ", before).strip()  # earlier spans are list members
    lead = NAME_RE.match(before)  # an unquoted call leading the item (`Foo.bar() and `Baz()``) is one too
    tail = lead and CALL_RE.match(before, lead.end())
    return bool(LIST_GLUE_RE.sub(" ", before[tail.end():] if tail else before).strip())


def symbol_names(item: str, exts: tuple[str, ...] = ()) -> list[str]:
    """The symbol names a Produces item declares, signatures only (#78): a name counts when `(`, `<`, `: Type` or `->`
    follows it, or a declaration keyword precedes it (`struct Foo`, `func make`); a `case a, b(Int), c = 1` list
    gives every case. A bare name (`xcodebuild`, `NSHomeDirectory`, `Foo.bar`) is prose. The unquoted item's leading
    name is read next to the backticked spans; there a keyword-led name must look like a symbol (capitalised, or
    followed by `(` or `:`) so `class hierarchy` stays prose. A backticked call with nothing typed (`NSHomeDirectory()`,
    `urls(for:in:)`) declares only in the item's leading list of spans; after prose it is a use (#102). A span made only of keywords
    (`async let`, `static func`, `async throws`) declares nothing (#1319)."""
    text = item.strip()
    if re.match(r"behaviou?r:", text, re.I):  # a behaviour item states a rule, it declares nothing
        return []
    cands = _span_names(text, False, exts)
    outside = re.sub(r"`[^`]*`", " ", text)
    lead = NAME_RE.match(text)
    glued = bool(lead) and text[lead.end():lead.end() + 1] == ":" and text[lead.end() + 1:lead.end() + 2].strip() != ""
    if glued or "==" in outside or "!=" in outside:  # a statement line (fixture value, comparison), not a signature
        cands = []
    for sp in re.finditer(r"`([^`]*)`", text):
        if not _is_use(sp.group(1), text[:sp.start()]):
            cands += _span_names(sp.group(1), True, exts)
    out: list[str] = []
    for name in cands:
        if "." in name and name.rsplit(".", 1)[1].lower() in FILE_SUFFIXES:  # a file name, not a symbol
            continue
        if name not in out:
            out.append(name)
    return out


def task_exts(plan: Plan, tid: str) -> tuple[str, ...]:  # the code suffixes of a task's owned and Also-touches sources
    return tuple(sorted({Path(f).suffix for f in code_owns(plan, tid) + also_code(plan, tid)}))


def planned_items(plan: Plan, task_ids: list[str] | None = None) -> list[Planned]:
    out: list[Planned] = []
    for tid, t in plan.tasks.items():
        if task_ids is not None and tid not in task_ids:  # list membership, t <= 2
            continue
        for item in t.produces():
            parsed = parse_sig(item)
            if parsed:
                out.append(Planned(tid, item, parsed[0], parsed[1], parsed[2], t.start + 1))
            elif by_declaration(plan, tid):  # non-Python signature: one name-only Planned per symbol
                out.extend(Planned(tid, item, nm, None, None, t.start + 1) for nm in symbol_names(item, task_exts(plan, tid)))
    return out


def _params_from_src(args_src: str) -> list[dict[str, Any]]:
    fn = ast.parse(f"def _f({args_src}): pass").body[0]
    assert isinstance(fn, ast.FunctionDef)  # the source is one `def`
    a = fn.args
    out: list[dict[str, Any]] = []

    def add(arg: ast.arg, kind: str, default: ast.expr | None) -> None:
        out.append({"name": arg.arg, "kind": kind,
                    "default": ast.unparse(default) if default is not None else None,
                    "ann": ast.unparse(arg.annotation) if arg.annotation else None})

    pos = list(a.posonlyargs) + list(a.args)
    defaults = [None] * (len(pos) - len(a.defaults)) + list(a.defaults)
    for n, (arg, d) in enumerate(zip(pos, defaults)):
        add(arg, "POSITIONAL_ONLY" if n < len(a.posonlyargs) else "POSITIONAL_OR_KEYWORD", d)
    if a.vararg:
        add(a.vararg, "VAR_POSITIONAL", None)
    for arg, d in zip(a.kwonlyargs, a.kw_defaults):
        add(arg, "KEYWORD_ONLY", d)
    if a.kwarg:
        add(a.kwarg, "VAR_KEYWORD", None)
    return out


class _Norm(ast.NodeTransformer):
    def visit_Attribute(self, node: ast.Attribute) -> ast.Name:  # typing.List -> List, http.server.X -> X
        return ast.Name(id=node.attr, ctx=ast.Load())

    def visit_Constant(self, node: ast.Constant) -> ast.AST:  # forward-ref strings
        if isinstance(node.value, str):
            try:
                visited: ast.AST = self.visit(ast.parse(node.value, mode="eval").body)
                return visited
            except SyntaxError:
                return node
        return node


def norm_ann(s: str | None) -> str | None:
    if s is None:
        return None
    try:
        return ast.unparse(_Norm().visit(ast.parse(s, mode="eval")))
    except SyntaxError:
        return s.strip()


def _bases_only(args_src: str) -> list[str] | None:  # a class bases list of names and dotted names
    try:
        ast.parse(f"def _f({args_src}): pass")
        return None  # a def parameter list is never a bases-only list
    except SyntaxError:
        pass
    try:
        node = ast.parse(f"class _C({args_src}): pass").body[0]
    except SyntaxError:
        return None
    if not isinstance(node, ast.ClassDef) or node.keywords or not node.bases:
        return None
    for b in node.bases:
        while isinstance(b, ast.Attribute):
            b = b.value
        if not isinstance(b, ast.Name):
            return None
    return [ast.unparse(b) for b in node.bases]


def _base_names(args_src: str) -> list[str] | None:  # bare names only, read as a base list
    try:
        params = _params_from_src(args_src)
    except SyntaxError:
        return _bases_only(args_src)
    if not params or any(x["kind"] != "POSITIONAL_OR_KEYWORD" or x["default"] is not None or x["ann"] for x in params):
        return None
    return [x["name"] for x in params]


def _is_type_expr(n: ast.expr) -> bool:  # a Name, Attribute, Subscript or `|` of those; None allowed inside
    if isinstance(n, (ast.Name, ast.Attribute)):
        return True
    if isinstance(n, ast.Constant):
        return n.value is None
    if isinstance(n, ast.Subscript):
        sl = n.slice
        items = sl.elts if isinstance(sl, ast.Tuple) else [sl]
        return _is_type_expr(n.value) and all(_is_type_expr(i) or (isinstance(i, ast.Constant) and i.value is Ellipsis)
                                              or (isinstance(i, ast.List) and all(_is_type_expr(e) for e in i.elts))
                                              for i in items)
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.BitOr):
        return _is_type_expr(n.left) and _is_type_expr(n.right)
    return False


def _own_aliases(tree: ast.Module) -> dict[str, str]:
    out: dict[str, str] = {}
    for n in tree.body:
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            name, value = n.targets[0].id, n.value
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.value is not None \
                and ast.unparse(n.annotation).rsplit(".", 1)[-1] == "TypeAlias":
            name, value = n.target.id, n.value
        else:
            continue
        if not (isinstance(value, ast.Constant) and value.value is None) and _is_type_expr(value):
            out[name] = ast.unparse(value)
    return out


def _import_target(path: Path, node: ast.ImportFrom) -> Path | None:
    mod = (node.module or "").replace(".", "/")
    if node.level:  # relative: from the file's folder
        base = path.parent
        for _ in range(node.level - 1):
            base = base.parent
        bases = [base]
    else:  # absolute: any ancestor folder or its src/ may be the import root
        bases = [x for a in path.parents for x in (a, a / "src")]
    for b in bases:
        for cand in (b / f"{mod}.py", b / mod / "__init__.py"):
            if mod and cand.is_file():
                return cand
    return None


def module_aliases(path: Path) -> dict[str, str]:  # module-level type aliases, one import level
    try:
        tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    except (SyntaxError, OSError, ValueError):
        return {}
    out = _own_aliases(tree)
    for n in tree.body:
        if isinstance(n, ast.ImportFrom):
            target = _import_target(Path(path), n)
            if target is None or target.resolve() == Path(path).resolve():
                continue
            try:
                theirs = _own_aliases(ast.parse(target.read_text(encoding="utf-8")))
            except (SyntaxError, OSError, ValueError):
                continue
            for a in n.names:
                if a.name in theirs:
                    out[a.asname or a.name] = theirs[a.name]
    return out


def _expand_aliases(ann: str | None, aliases: dict[str, str]) -> str | None:
    if not ann or not aliases:
        return ann
    pat = re.compile(r"(?<![\w.])(" + "|".join(re.escape(k) for k in aliases) + r")(?!\w)")
    for _ in range(5):  # at most 5 rounds
        new = pat.sub(lambda m: aliases[m.group(1)], ann)
        if new == ann:
            break
        ann = new
    return ann


def _drop_self(params: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """PARAMS without a leading `self` or `cls` (#1370): the introspection drops it for a method, a Produces line may keep it."""
    return params[1:] if params and params[0].get("name") in ("self", "cls") else params


def compare_sig(p: Planned, real: dict[str, Any]) -> list[str]:
    """Differences between a planned signature and the real one (empty = match)."""
    if not real.get("ok"):
        return [f"{p.qual}: {real.get('error', 'cannot read the real signature')}"]
    if real.get("declared"):  # declared-only: parameters are not compared
        return []
    bases = real.get("bases")
    only = _bases_only(p.args_src) if p.args_src is not None else None
    if only and bases is None:
        return [f"{p.qual}: planned base classes ({p.args_src}), but it is not a class"]
    names = _base_names(p.args_src) if bases is not None and p.args_src is not None else None
    if names and bases is not None and (real.get("params") is None or only or all(n.rsplit(".", 1)[-1] in bases for n in names)):
        return [f"{p.qual}: base class '{n}' not in its bases ({', '.join(bases)})" for n in names if n.rsplit(".", 1)[-1] not in bases]
    if real.get("params") is None:  # existence only
        return []
    msgs: list[str] = []
    aliases = real.get("aliases") or {}
    if p.args_src is not None:
        want = _drop_self(_params_from_src(p.args_src))
        have = _drop_self(real["params"])
        wn, hn = [x["name"] for x in want], [x["name"] for x in have]
        for n in wn:
            if n not in hn:  # list membership
                msgs.append(f"{p.qual}: missing parameter '{n}' (planned {p.raw})")
        for n in hn:
            if n not in wn:  # list membership
                msgs.append(f"{p.qual}: extra parameter '{n}' not in the plan")
        if not msgs and wn != hn:
            msgs.append(f"{p.qual}: parameter order differs, planned ({', '.join(wn)}) real ({', '.join(hn)})")
        if not msgs:
            for w, h in zip(want, have):
                if w["kind"] != h["kind"]:
                    msgs.append(f"{p.qual}: parameter '{w['name']}' is {h['kind'].lower()}, planned {w['kind'].lower()}")
                if w["default"] is not None:
                    if not h["has_default"]:
                        msgs.append(f"{p.qual}: parameter '{w['name']}' lost its default {w['default']}")
                    elif not _same_default(w["default"], h["default"], h.get("default_src")):
                        shown = (h.get("default_src") or h["default"]) if _dotted(w["default"]) else h["default"]
                        msgs.append(f"{p.qual}: parameter '{w['name']}' default is {shown}, planned {w['default']}")
                wa, ha = norm_ann(_expand_aliases(w["ann"], aliases)), norm_ann(_expand_aliases(h["ann"], aliases))
                if wa and ha and wa != ha:
                    msgs.append(f"{p.qual}: parameter '{w['name']}' annotated {ha}, planned {wa}" + (f" ({w['ann'].strip()})" if w["ann"].strip() != wa else ""))
    wr, hr = norm_ann(_expand_aliases(p.ret, aliases)), norm_ann(_expand_aliases(real.get("returns"), aliases))
    if wr and hr and wr != hr:
        msgs.append(f"{p.qual}: returns {hr}, planned {wr}" + (f" ({p.ret.strip()})" if p.ret and p.ret.strip() != wr else ""))
    return msgs


def _dotted(expr: str | None) -> list[str] | None:
    """Parts of a plain or dotted name (`metrics.TID` -> ['metrics', 'TID']); None for anything else."""
    if not expr or not expr.strip():
        return None
    try:
        node = ast.parse(expr.strip(), mode="eval").body
    except SyntaxError:
        return None
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    parts.append(node.id)
    return parts[::-1]


def _literal_or_call(src: str | None) -> bool:
    """True when a default's source is a call or a literal (`None`, `-1`, `'x'`, `re.compile('T')`)."""
    if not src or not src.strip():
        return False
    try:
        node = ast.parse(src.strip(), mode="eval").body
    except SyntaxError:
        return False
    if isinstance(node, ast.Call):
        return True
    try:
        ast.literal_eval(src.strip())
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
        return False
    return True


def _same_default(planned: str, real_repr: str | None, real_src: str | None = None) -> bool:
    try:
        return repr(ast.literal_eval(planned)) == real_repr  # literal: compare values
    except (ValueError, SyntaxError):
        pass
    pn, rn = _dotted(planned), _dotted(real_src)
    if pn and rn:  # a name against a name: compare by the last component
        return pn[-1] == rn[-1]
    if pn and _literal_or_call(real_src):  # a planned name against a literal or a call: mismatch
        return False
    return True  # not comparable: skipped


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
'''


def project_env(root: Path, roots: list[str] | None = None, **extra: str) -> dict[str, str]:
    env = dict(os.environ)
    extra_roots = [str(root / r) for r in (IMPORT_ROOTS if roots is None else roots)]
    env["PYTHONPATH"] = os.pathsep.join(
        [str(root / "src"), str(root)] + extra_roots + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env.update(extra)
    return env


def module_name(root: Path, file: Path) -> str:  # path syscalls total
    file = file.resolve()
    best: tuple[int, list[str]] | None = None  # (base depth, dotted parts): the deepest import root wins
    for base in (root / "src", root, *(root / r for r in IMPORT_ROOTS)):
        b = base.resolve()
        try:
            rel = file.relative_to(b)
        except ValueError:
            continue
        if best is None or len(b.parts) > best[0]:
            best = (len(b.parts), list(rel.with_suffix("").parts))
    if best is None:
        return file.stem
    parts = best[1]
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def find_module_file(root: Path, dotted: str) -> Path | None:
    rel = dotted.replace(".", "/")
    for base in (root / "src", root, *(root / r for r in IMPORT_ROOTS)):
        for cand in (base / f"{rel}.py", base / rel / "__init__.py"):
            if cand.is_file():
                return cand
    return None


def _top_level_names(path: Path) -> set[str]:  # read + parse total
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, OSError):
        return set()
    names: set[str] = set()
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(n.name)
        elif isinstance(n, ast.Assign):
            names.update(t.id for t in n.targets if isinstance(t, ast.Name))
    return names


def project_packages(root: Path, plan: Plan, tid: str) -> list[str]:  # over all tasks' owned files
    """Top packages of the project's owned non-test .py files, task `tid` first."""
    order = [tid] + [t for t in plan.tasks if t != tid]
    pkgs: list[str] = []
    for t in order:
        for o in plan.tasks[t].owns():
            if not o.endswith(".py") or TEST_PATH_RE.search(o):
                continue
            mod = module_name(root, root / o)
            if "." in mod and mod.split(".")[0] not in pkgs:
                pkgs.append(mod.split(".")[0])
    return pkgs


def _exact_case(f: Path, n: int) -> bool:  # listdirs
    """True when the last `n` module components of `f` (plus the .py file or __init__.py) match on-disk case."""
    cur = f
    if f.name == "__init__.py":
        cur = f.parent
    for _ in range(n):
        try:
            if cur.name not in os.listdir(cur.parent):
                return False
        except OSError:
            return False
        cur = cur.parent
    return True


def locate(root: Path, plan: Plan, p: Planned) -> tuple[str, list[str], Path | None]:
    """Return (module, attribute chain, defining file) for a planned item."""
    parts = p.parts
    own_py = [root / o for o in plan.tasks[p.task].owns() if o.endswith(".py") and not TEST_PATH_RE.search(o)]
    mods = [(f, module_name(root, f)) for f in own_py]
    for k in range(len(parts), 0, -1):  # iterations; the owning task's own modules come first
        name = ".".join(parts[:k])
        hit = [f for f, m in mods if m == name] or [f for f, m in mods if m.endswith("." + name)]
        if len(hit) == 1:
            return module_name(root, hit[0]), parts[k:], hit[0]
        if hit:
            named = [f for f in hit if k < len(parts) and parts[k] in _top_level_names(f)]
            if len(named) == 1:
                return module_name(root, named[0]), parts[k:], named[0]
            if p not in AMBIGUOUS_ITEMS:
                AMBIGUOUS_ITEMS.append(p)
                AMBIGUOUS_NOTES.append(f"{p.task} Produces {p.qual}: {name} matches {', '.join(rel_to(root, f) for f in hit)}; write the full module path")
            return "", parts, None
    for pkg in project_packages(root, plan, p.task):  # iterations; project-package prefix before the name as written
        if parts[0] == pkg:
            continue
        for k in range(len(parts) - 1, 0, -1):
            f = find_module_file(root, ".".join([pkg, *parts[:k]]))
            if f and _exact_case(f, k + 1):  # exact case on case-insensitive filesystems
                return module_name(root, f), parts[k:], f
    for k in range(len(parts) - 1, 0, -1):
        f = find_module_file(root, ".".join(parts[:k]))
        if f:
            return module_name(root, f), parts[k:], f
    owned = [root / o for o in plan.tasks[p.task].owns()
             if o.endswith(".py") and not TEST_PATH_RE.search(o)]
    owned += [root / o for o in test_owns(plan, p.task) if o.endswith(".py")]  # owned test helpers after the sources
    for f in owned:  # iterations; short module names (`slug.slugify` -> src/sitegen/slug.py)
        mod = module_name(root, f)
        for k in range(len(parts), 0, -1):  # iterations; full dotted name, or last component for k == 1
            if ".".join(parts[:k]) == mod or (k == 1 and parts[0] == mod.rsplit(".", 1)[-1]):
                return mod, parts[k:], f
    existing = [f for f in owned if f.is_file()]
    for f in existing:
        if parts[0] in _top_level_names(f):  # re-reads + re-parses the owned file for every planned item
            return module_name(root, f), parts, f
    if existing:
        return module_name(root, existing[0]), parts, existing[0]
    return "", parts, owned[0] if owned else None


def read_real(root: Path, located: list[tuple[str, list[str]]]) -> list[dict[str, Any]]:
    todo = [(m, c) for m, c in located if m]
    results: list[dict[str, Any]] = []
    if todo:
        try:
            proc = subprocess.run([pyrun.tree_python(root, "pt_review"), "-c", _INTROSPECT, json.dumps(todo)], cwd=root,
                                  env=project_env(root), capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=60)
            line = next((ln for ln in proc.stdout.splitlines() if ln.startswith("@@SIG@@")), None)
            results = json.loads(line[7:]) if line else \
                [{"ok": False, "error": f"introspection failed: {proc.stderr.strip()[-200:]}"}] * len(todo)
        except subprocess.TimeoutExpired:
            results = [{"ok": False, "error": "introspection timed out"}] * len(todo)
    for r in results:
        if r.get("ok") and r.get("file"):
            r["aliases"] = module_aliases(Path(r["file"]))
    it = iter(results)
    return [next(it) if m else {"ok": False, "error": "no module found (file missing)"}
            for m, _c in located]


@dataclass
class Mismatch:
    part: int
    file: str
    line: int
    msg: str
    task: str = ""
    producer: str = ""  # part 3: the task that produces the missing name (#1581)
    missing: str = ""  # part 3: the missing name the test output names (#1581)

    def __str__(self) -> str:
        return f"MISMATCH part{self.part} {self.file}:{self.line} - {self.msg}"


def rel_to(root: Path, f: str | Path | None) -> str:  # path syscalls total
    if not f:
        return "?"
    try:
        return Path(f).resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(f).replace("\\", "/")


def is_test_path(rel: str) -> bool:
    return bool(TEST_PATH_RE.search(rel)) or "Tests" in rel.split("/")


def source_owns(plan: Plan, tid: str) -> list[str]:
    return [o for o in plan.tasks[tid].owns() if not is_test_path(o)]


def code_owns(plan: Plan, tid: str) -> list[str]:
    return [o for o in source_owns(plan, tid) if Path(o).suffix in DECL_PATTERNS or o.endswith(".py")]


def test_owns(plan: Plan, tid: str) -> list[str]:
    return [o for o in plan.tasks[tid].owns() if is_test_path(o) and (Path(o).suffix in DECL_PATTERNS or o.endswith(".py"))]


def also_code(plan: Plan, tid: str, *, tests: bool = False) -> list[str]:
    """Also-touches files the declaration search reads, the test files with `tests`, else the sources."""
    return [o for o in plan.tasks[tid].also_touches() if is_test_path(o) == tests and Path(o).suffix in DECL_PATTERNS]


def by_declaration(plan: Plan, tid: str) -> bool:
    owned = code_owns(plan, tid)
    if not owned and plan.tasks[tid].fields.get("owns"):  # Owns name no code: Also-touches code is never the Python path
        owned = also_code(plan, tid)
    return bool(owned) and not any(o.endswith(".py") for o in owned)


def class_member_lines(lines: list[str]) -> set[int]:  # 0-based indexes of lines directly inside a class body
    members: set[int] = set()
    stack: list[int] = []  # brace depths of open class bodies
    depth, pending, nest = 0, False, 0  # nest: open ( and [ across lines
    for idx, ln in enumerate(lines):
        if ln.lstrip().startswith(("//", "/*", "*")) and not JS_GENERATOR_RE.match(ln):  # a `*walk() {` generator method is code, a `* text` doc line is not
            continue
        code = STRING_RE.sub('""', ln).split("//", 1)[0]
        if stack and depth == stack[-1] and nest == 0:  # a wrapped parameter or array element is no member
            members.add(idx)
        if re.search(r"(?<![\w.$])class(?:\s+[\w$]+)?(?:\s+(?:extends|implements)\b[^{;]*)?\s*(?:\{|$)", code):  # a real class head, not a `class:` key or attribute
            pending = True
        for ch in code:
            if ch == "{":
                depth += 1
                if pending:
                    stack.append(depth)
                    pending = False
            elif ch == ";":
                pending = False
            elif ch in "([":
                nest += 1
            elif ch in ")]":
                nest = max(0, nest - 1)
            elif ch == "}":
                if stack and stack[-1] == depth:
                    stack.pop()
                depth = max(0, depth - 1)
    return members


def find_declaration(root: Path, files: list[str], name: str, *, tests: bool = False) -> tuple[str, int] | None:
    """First (file, line) that declares `name`; comments and strings are ignored, test files only with `tests`."""
    for rel in files:
        pat = DECL_PATTERNS.get(Path(rel).suffix)
        f = root / rel
        if not pat or (is_test_path(rel) and not tests) or not f.is_file():
            continue
        rx = re.compile(SWIFT_BARE_RES[name] if name in SWIFT_BARE_RES and f.suffix == ".swift" else pat.replace("{name}", re.escape(name)))  # a Swift init or subscript has no keyword before its name
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        field_rx = re.compile(_JS_CLASS_FIELD.replace("{name}", re.escape(name))) if f.suffix in JS_EXTS else None
        members = class_member_lines(lines) if field_rx else set()
        i = 0
        while i < len(lines):
            ln, start = lines[i], i + 1
            i += 1
            if ln.lstrip().startswith(("//", "#", "*", "/*")) and not (f.suffix in JS_EXTS and JS_GENERATOR_RE.match(ln)):  # a `*walk() {` generator or `#priv() {` method is code, a `* text` doc line is not
                continue
            code = STRING_RE.sub('""', ln).split("//", 1)[0]
            if f.suffix == ".swift" and re.search(r"\bcase\b", code):  # a case list wrapped across lines is one declaration
                while code.rstrip().endswith(",") and i < len(lines):
                    code += " " + STRING_RE.sub('""', lines[i]).split("//", 1)[0].strip()
                    i += 1
            if field_rx and i - 1 in members and field_rx.search(code):  # a class field
                return rel, start
            if rx.search(code) and not (f.suffix in JS_EXTS and code.count("(") > code.count(")")):  # an open head is judged on its joined text below
                return rel, start
            if f.suffix in JS_EXTS and code.count("(") > code.count(")"):  # wrapped params or a call: join lines until the parentheses balance
                joined, j = code, i
                while joined.count("(") > joined.count(")") and j < len(lines) and j - i < 30:
                    nxt = lines[j]
                    j += 1
                    if nxt.lstrip().startswith(("//", "/*", "*")):  # comment-only line
                        continue
                    joined += " " + STRING_RE.sub('""', nxt).split("//", 1)[0].strip()
                if rx.search(joined):
                    return rel, start
    return None


def check_declarations(plan: Plan, root: Path, p: Planned) -> list[Mismatch]:
    files = code_owns(plan, p.task) + also_code(plan, p.task)
    leaf = p.parts[-1]
    tfiles = test_owns(plan, p.task) + also_code(plan, p.task, tests=True)
    hit = find_declaration(root, files, leaf) or find_declaration(root, tfiles, leaf, tests=True)
    if hit:
        return []
    shown = ", ".join(files + tfiles)
    return [Mismatch(1, files[0], 1, f"{p.task} Produces: `{leaf}` not declared in {shown}", p.task)]


def committed_tasks(ledger: Path) -> set[str]:
    try:
        text = ledger.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return set()
    return {m.group(1) for m in (COMMIT_LINE_RE.match(ln) for ln in text.splitlines()) if m}


def removes_entries(plan: Plan) -> list[tuple[str, str, str | None]]:
    out: list[tuple[str, str, str | None]] = []
    for tid, t in plan.tasks.items():
        for line in t.fields.get("removes", []):
            for tok in split_top(line, ",·"):
                tok = re.sub(r"^\s*[-*]\s+", "", tok).strip()
                pm = REMOVES_PRODUCER_RE.search(tok)
                producer = pm.group(1) if pm else None
                tok = REMOVES_PAREN_RE.sub("", tok).strip().replace("`", "").strip()
                tok = DECL_PREFIX_RE.sub("", tok, count=1).strip()
                nm = NAME_RE.match(tok)
                if nm and nm.group(0).lower() not in ("none", "n"):
                    out.append((tid, nm.group(0), producer))
    return out


def _removal_hit(p: Planned, remover: str, name: str, producer: str | None) -> bool:
    return p.task != remover and (producer is None or p.task == producer) \
        and (p.qual == name or p.qual.endswith("." + name))


def removes_hits(plan: Plan) -> list[tuple[str, str, str | None, list[str]]]:
    items = planned_items(plan)
    return [(r, nm, pr, sorted({p.task for p in items if _removal_hit(p, r, nm, pr)}))
            for r, nm, pr in removes_entries(plan)]


def removal_of(plan: Plan, p: Planned) -> str | None:
    return next((r for r, nm, pr in removes_entries(plan) if _removal_hit(p, r, nm, pr)), None)


def check_interfaces(plan: Plan, root: Path, task_ids: list[str] | None,
                     committed: set[str] | None = None) -> tuple[list[Mismatch], int]:
    DECLARED_NOTES.clear()
    AMBIGUOUS_NOTES.clear()
    AMBIGUOUS_ITEMS.clear()
    DOCS_NOTES.clear()
    REMOVED_NOTES.clear()
    DOCS_NOTES.extend(tid for tid, t in plan.tasks.items() if (task_ids is None or tid in task_ids)
                      and t.fields.get("owns") and t.produces()
                      and not (code_owns(plan, tid) or also_code(plan, tid)))
    items = [p for p in planned_items(plan, task_ids) if p.task not in DOCS_NOTES]
    if any(t.fields.get("removes") for t in plan.tasks.values()):
        done = committed if committed is not None else committed_tasks(root / ".superlite" / "progress.md")
        gone = [(p, removal_of(plan, p)) for p in items]
        REMOVED_NOTES.extend(f"{p.task} Produces {p.qual}: removed by {r}" for p, r in gone if r in done)
        items = [p for p, r in gone if r not in done]
    decl = [p for p in items if by_declaration(plan, p.task)]
    if decl:
        out = [m for p in decl for m in check_declarations(plan, root, p)]
        DECLARED_NOTES.extend(sorted({p.task for p in decl}))
        rest = [p for p in items if p not in decl]
        locs = [locate(root, plan, p) for p in rest]
        reals = read_real(root, [(m, c) for m, c, _f in locs])
        for p, (mod, chain, f), real in zip(rest, locs, reals):
            for m in ([] if p in AMBIGUOUS_ITEMS else compare_sig(p, real)):
                out.append(Mismatch(1, rel_to(root, real.get("file") or f) if (real.get("file") or f) else rel_to(root, plan.path), 1, f"{p.task} Produces: {m}", p.task))
        return out, len(items)
    locs = [locate(root, plan, p) for p in items]
    reals = read_real(root, [(m, c) for m, c, _f in locs])
    out: list[Mismatch] = []
    for p, (mod, chain, f), real in zip(items, locs, reals):
        msgs = [] if p in AMBIGUOUS_ITEMS else compare_sig(p, real)
        if msgs:
            file = rel_to(root, real.get("file") or f) if (real.get("file") or f) else \
                rel_to(root, plan.path)
            line = int(real.get("line") or 1) if real.get("file") else (1 if f else p.plan_line)
            for m in msgs:
                out.append(Mismatch(1, file, line, f"{p.task} Produces: {m}", p.task))
    return out, len(items)


# --------------------------------------------------------------------------- data contract (part 2)


@dataclass
class ContractLine:
    method: str
    path: str
    body: object | None
    status: int | None
    shape: object | None  # parsed shape or None
    plan_line: int


@dataclass
class Call:
    file: str
    line: int
    method: str
    path: str
    prefix: bool


def parse_shape(text: str) -> object:
    text = text.strip()
    if text.startswith("{") and text.endswith("}"):
        shape: dict[str, tuple[bool, object]] = {}
        for part in split_top(text[1:-1], ","):
            key, _, typ = part.partition(":")
            key = key.strip().strip("\"'")
            optional = key.endswith("?")
            shape[key.rstrip("?")] = (optional, parse_shape(typ) if typ.strip() else "any")
        return shape
    if "|" in text and not text.startswith(("{", "list[")):
        return ("union", [parse_shape(t) for t in text.split("|")])
    return text.strip("`\"'").lower()


_TYPE_CHECKS = {
    "str": lambda v: isinstance(v, str), "string": lambda v: isinstance(v, str),
    "int": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "float": lambda v: isinstance(v, float) or (isinstance(v, int) and not isinstance(v, bool)),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "bool": lambda v: isinstance(v, bool), "boolean": lambda v: isinstance(v, bool),
    "list": lambda v: isinstance(v, list), "array": lambda v: isinstance(v, list),
    "dict": lambda v: isinstance(v, dict), "object": lambda v: isinstance(v, dict),
    "null": lambda v: v is None, "none": lambda v: v is None, "any": lambda v: True,
}


def check_shape(value: object, shape: object, where: str = "$") -> list[str]:  # arrays capped at 20 items
    if isinstance(shape, dict):
        if not isinstance(value, dict):
            return [f"{where} is {type(value).__name__}, expected object"]
        probs: list[str] = []
        for key, (optional, sub) in shape.items():
            if key not in value:
                if not optional:
                    probs.append(f"{where} lacks required key '{key}'")
                continue
            probs.extend(check_shape(value[key], sub, f"{where}.{key}"))
        return probs
    if isinstance(shape, tuple) and shape and shape[0] == "union":
        alts = [check_shape(value, s, where) for s in shape[1]]
        return [] if any(not a for a in alts) else [f"{where} matches none of the allowed types"]
    if isinstance(shape, str):
        m = re.match(r"^(?:list|array)\[(.+)\]$", shape)
        if m:
            if not isinstance(value, list):
                return [f"{where} is {type(value).__name__}, expected list"]
            probs = []
            for n, item in enumerate(value[:20]):
                probs.extend(check_shape(item, parse_shape(m.group(1)), f"{where}[{n}]"))
            return probs
        check = _TYPE_CHECKS.get(shape)
        if check and not check(value):
            return [f"{where} is {type(value).__name__}, expected {shape}"]
    return []


def data_contract(plan: Plan, task_ids: list[str]) -> list[ContractLine]:
    ranges = [(plan.tasks[t].start, plan.tasks[t].end) for t in task_ids if t in plan.tasks]
    ranges += [(i, end) for i, _l, title, end in plan.headings
               if "contract" in title.lower() and not TASK_RE.match(plan.lines[i])]
    seen: set[int] = set()
    out: list[ContractLine] = []
    for s, e in ranges:
        for i in range(s, e):
            if i in seen:  # set lookup
                continue
            seen.add(i)
            raw = re.sub(r"^\s*[-*]\s+", "", plan.lines[i]).strip().strip("`").strip()
            m = HTTP_LINE_RE.match(raw)
            if not m:
                continue
            rest = m.group(3).strip().rstrip("`")
            left, arrow, right = re.split(r"(->|→)", rest, maxsplit=1) if re.search(r"->|→", rest) \
                else (rest, "", "")
            body = None
            if left.strip():
                try:
                    body = json.loads(left.strip())
                except ValueError:
                    body = None
            status, shape = None, None
            sm = re.match(r"^\s*(\d{3})\s*(.*)$", right)
            if sm:
                status = int(sm.group(1))
                if sm.group(2).strip():
                    shape = parse_shape(sm.group(2).strip())
            out.append(ContractLine(m.group(1), m.group(2), body, status, shape, i + 1))
    return out


def _path_clean(p: str) -> tuple[str, bool]:
    prefix = False
    cut = re.search(r"\$\{|\{\{|[?#]", p)
    if cut:
        prefix = cut.group(0) in ("${", "{{")
        p = p[: cut.start()]
    return p, prefix


def scan_calls(root: Path, files: list[str]) -> list[Call]:
    calls: list[Call] = []
    for rel in files:
        f = root / rel
        if f.suffix not in CONSUMER_EXT or TEST_PATH_RE.search(rel) or not f.is_file():
            continue
        text = f.read_text(encoding="utf-8", errors="replace")

        def line_of(pos: int) -> int:
            return text.count("\n", 0, pos) + 1

        for m in re.finditer(r"\bfetch\(\s*([`'\"])(/[^`'\"]*)", text):  # regex scan; M matches
            nxt = text.find("fetch(", m.end())  # find
            window = text[m.end(): nxt if nxt != -1 else m.end() + 300][:300]  # slice copy worst, then [:300]
            mm = re.search(r"method\s*:\s*[`'\"](\w+)", window)
            path, prefix = _path_clean(m.group(2))
            calls.append(Call(rel, line_of(m.start()), (mm.group(1) if mm else "GET").upper(), path, prefix))
        for m in re.finditer(r"\b(?:axios|requests|session|client|http)\.(get|post|put|patch|delete|head)\(\s*"  # regex scan; M matches
                             r"f?([`'\"])(?:https?://[^/`'\"]+)?(/[^`'\"]*)", text):
            path, prefix = _path_clean(m.group(3))
            if f.suffix == ".py" and "{" in m.group(3):
                path, prefix = m.group(3).split("{", 1)[0], True
            calls.append(Call(rel, line_of(m.start()), m.group(1).upper(), path, prefix))
        for m in re.finditer(r"\.request\(\s*(['\"])(\w+)\1\s*,\s*f?(['\"])(/[^'\"]*)", text):  # regex scan; M matches
            path, prefix = _path_clean(m.group(4))
            calls.append(Call(rel, line_of(m.start()), m.group(2).upper(), path, prefix))
    return calls


def _segments(path: str) -> list[str]:
    return [s for s in path.strip("/").split("/")]


def _is_param(seg: str) -> bool:
    return bool(re.fullmatch(r"\{[^}]*\}|:[\w]+|<[^>]*>", seg))


def call_in_contract(call: Call, contract: list[ContractLine]) -> bool:
    cs = _segments(call.path)
    for c in contract:
        if c.method != call.method:
            continue
        if call.prefix:  # the call path stops at a template literal, e.g. /api/cells/${ref}
            if c.path.startswith(call.path):
                return True
            continue
        ks = _segments(c.path)
        if len(ks) == len(cs) and all(_is_param(k) or k == s for k, s in zip(ks, cs)):
            return True
    return False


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
'''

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
'''

_SV_NS: dict[str, Any] = {}  # the shared shape walker, exec'd once


def _module_names(module_file: Path | None) -> tuple[set[str] | None, dict[str, str]]:
    """(names the module binds or None when unknown, name -> standard-library top module it imports under that name)."""
    try:
        tree = ast.parse(module_file.read_text(encoding="utf-8")) if module_file is not None else None
    except (OSError, SyntaxError, ValueError):
        return None, {}
    if tree is None:
        return None, {}
    names: set[str] = set()
    std: dict[str, str] = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for al in n.names:
                bound, top = (al.asname or al.name.split(".")[0]), al.name.split(".")[0]
                names.add(bound)
                if top in sys.stdlib_module_names:
                    std[bound] = top
        elif isinstance(n, ast.ImportFrom):
            for al in n.names:
                if al.name == "*":
                    return None, {}  # a star import binds unknown names
                names.add(al.asname or al.name)
                if not n.level and n.module and n.module.split(".")[0] in sys.stdlib_module_names:
                    std[al.asname or al.name] = n.module.split(".")[0]
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(n.name)
        elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
            names.add(n.id)
    return names, std


def serve_args_problem(target: str, args_src: str, module_file: Path | None = None) -> str | None:
    """Why the runtime serve check is certain to refuse these `serve=` arguments, or None. Imports nothing; with the serve
    module's file, a name the module does not bind and a callee imported from the standard library are refused too."""
    if not _SV_NS:
        exec(_SERVE_SHAPES, _SV_NS)
    names, std = _module_names(module_file)

    class Refused(Exception):
        pass

    def bad(why: str) -> NoReturn:
        raise Refused(why)

    def name(n: ast.Name) -> None:
        if n.id.startswith("__") or (names is not None and n.id not in names):
            bad("name %r" % n.id)

    def attr(n: ast.Attribute) -> None:
        if n.attr.startswith("__"):
            bad("attribute %r" % n.attr)

    def own(_callee: object, label: str) -> None:
        root = label.split(".")[0]
        if root in std:
            bad(f"{root} is imported from the standard library ({std[root]}), not the project's own code")

    h = types.SimpleNamespace(bad=bad, syntax=bad, name=name, attr=attr, own=own, get_name=lambda _i: None, get_attr=lambda _b, _a: None)
    try:
        _SV_NS["_sv_parse"](args_src, h)
    except Refused as e:
        return str(e) or "unparsable"
    return None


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
'''


def parse_serve(entry: str) -> tuple[str, str | None]:
    m = re.match(r"^\s*([\w.]+)\s*(?:\((.*)\))?\s*$", entry, re.S)
    if not m:
        raise ToolError(f"bad serve entry: {entry!r}")
    target: str = m.group(1)
    args: str | None = m.group(2)
    return target, args


def parse_probe_entry(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in text.split("·"):
        key, eq, val = part.strip().partition("=")
        key = key.strip().lower()
        if eq and key in ("call", "run", "serve") and val.strip():
            out[key] = val.strip().strip("`").strip()
    return out


class ServerHandle:
    """A real server in its own process (own PID), port 0; killed by PID in close()."""

    def __init__(self, root: Path, target: str, args: str | None, timeout: float = 60.0) -> None:  # poll worst + process spawn
        self.tmp = tempfile.mkdtemp(prefix="pt_review_")
        self.out_path = Path(self.tmp) / "out.txt"
        self.err_path = Path(self.tmp) / "err.txt"
        self._out = open(self.out_path, "wb")
        self._err = open(self.err_path, "wb")
        self.proc = subprocess.Popen(
            [pyrun.tree_python(root, "pt_review"), "-c", _SERVER_RUNNER, json.dumps({"target": target, "args": args})],
            cwd=root, env=project_env(root), stdout=self._out, stderr=self._err, stdin=subprocess.DEVNULL)
        self.info: dict[str, Any] | None = None
        self.error: str | None = None
        deadline = time.monotonic() + timeout  # a stepping wall clock must not end the wait
        while time.monotonic() < deadline:  # polls worst
            self.info, self.error = self._read_out()
            if self.info or self.error or self.proc.poll() is not None:
                break
            time.sleep(0.05)  # sleep 50 ms
        self.info, self.error = self._read_out()  # a line written after the last poll still counts
        if not self.info and not self.error:
            rc = self.proc.poll()
            why = f" in {timeout:g} s" if rc is None else f": exited {rc}"
            tail = self.err_path.read_text(encoding="utf-8", errors="replace").strip()[-200:]
            self.error = "server did not start" + why + (f": {tail}" if tail else "")

    def _read_out(self) -> tuple[dict[str, Any] | None, str | None]:  # re-reads and re-splits the whole output file
        info: dict[str, Any] | None = None
        error: str | None = None
        text = self.out_path.read_text(encoding="utf-8", errors="replace")
        for ln in text[:text.rfind("\n") + 1].splitlines():  # complete lines only: the child may be mid-write
            if ln.startswith("@@READY@@"):
                info = json.loads(ln[9:])
            elif ln.startswith("@@ERR@@"):
                error = ln[7:]
        return info, error

    def request(self, method: str, path: str, body: object) -> tuple[int, bytes]:
        info = self.info
        assert info is not None  # the caller checked `info` before any request
        host = info["host"] if info["host"] not in ("", "0.0.0.0") else "127.0.0.1"
        conn = http.client.HTTPConnection(host, info["port"], timeout=10)
        try:
            data = None if body is None else json.dumps(body).encode()
            conn.request(method, path, body=data,
                         headers={"Content-Type": "application/json"} if data is not None else {})
            r = conn.getresponse()
            return r.status, r.read()
        finally:
            conn.close()

    def close(self) -> None:  # kill + rmtree of tmp dir
        try:
            self.proc.kill()
            self.proc.wait(timeout=10)
        except Exception:
            pass
        self._out.close()
        self._err.close()
        shutil.rmtree(self.tmp, ignore_errors=True)


def find_serve(plan: Plan, root: Path, producer: Task) -> tuple[str, str | None] | None:
    owned_mods = {module_name(root, root / o) for o in producer.owns() if o.endswith(".py")}
    entries = []
    for e in plan.probe_entries:
        serve = parse_probe_entry(e).get("serve")
        if serve:
            entries.append(parse_serve(serve))
    for target, args in entries:
        if target.rpartition(".")[0] in owned_mods:
            return target, args
    if entries:
        return entries[0]
    for p in planned_items(plan, [producer.id]):
        if p.ret and "Server" in p.ret:
            mod, chain, _f = locate(root, plan, p)
            if mod and len(chain) == 1:
                return f"{mod}.{chain[0]}", None
    return None


def check_data_contract(plan: Plan, root: Path, producer: Task, consumer: Task
                        ) -> tuple[list[Mismatch], list[str]]:
    notes: list[str] = []
    mm: list[Mismatch] = []
    contract = data_contract(plan, [producer.id, consumer.id])
    if not contract:
        return mm, ["part2 skipped: no data contract lines (METHOD /path -> status {shape}) in the plan"]
    calls = scan_calls(root, consumer.owns())
    for c in calls:
        if not call_in_contract(c, contract):  # scan of every contract line
            shown = c.path + ("..." if c.prefix else "")
            mm.append(Mismatch(2, c.file, c.line, f"consumer {consumer.id} calls {c.method} {shown}, "
                                                  f"which is not in the data contract", consumer.id))
    serve = find_serve(plan, root, producer)
    if not serve:
        notes.append("part2: server not started (no serve= in a Probe entry and no Produces returning a server)")
        return mm, notes
    handle = ServerHandle(root, *serve)
    try:
        if handle.error or not handle.info:
            err = handle.error or "unknown"
            if "needs arguments" in err:
                notes.append(f"part2: server not started: {err}")
            else:
                mm.append(Mismatch(2, rel_to(root, plan.path), producer.start + 1,
                                   f"producer {producer.id} server failed to start: {err}", producer.id))
            return mm, notes
        loc_file = rel_to(root, handle.info["file"]) if handle.info.get("file") else rel_to(root, plan.path)
        loc_line = handle.info.get("line") or 1
        for c in contract:
            path = re.sub(r"\{[^}]*\}|:\w+|<[^>]*>", "x", c.path)
            try:
                status, raw = handle.request(c.method, path, c.body)
            except Exception as e:  # noqa: BLE001
                mm.append(Mismatch(2, loc_file, loc_line, f"{c.method} {c.path} failed: {type(e).__name__}: {e}",
                                   producer.id))
                continue
            if c.status is not None and status != c.status:
                mm.append(Mismatch(2, loc_file, loc_line,
                                   f"{c.method} {c.path} returned status {status}, contract says {c.status}",
                                   producer.id))
                continue
            if c.shape is not None:
                try:
                    value = json.loads(raw.decode("utf-8", errors="replace"))
                except ValueError:
                    mm.append(Mismatch(2, loc_file, loc_line,
                                       f"{c.method} {c.path} body is not JSON, contract expects a shape",
                                       producer.id))
                    continue
                for prob in check_shape(value, c.shape):
                    mm.append(Mismatch(2, loc_file, loc_line, f"{c.method} {c.path}: {prob}", producer.id))
    finally:
        handle.close()
    return mm, notes


# --------------------------------------------------------------------------- consumer tests (part 3)


def _part3_location(root: Path, files: list[str], out: str) -> tuple[str, int]:
    """The failure location in test output: an owned file, else a file of the project, else files[0]:1."""
    top = root.resolve()
    found: list[tuple[str, int]] = []
    for m in re.finditer(r"^([^\s:]+\.py):(\d+): ", out, re.M):
        path = m.group(1).replace("\\", "/")
        if Path(path).is_absolute():
            try:
                path = Path(path).resolve().relative_to(top).as_posix()  # path syscalls
            except ValueError:  # outside the project: stdlib or site-packages
                continue
        found.append((path, int(m.group(2))))
    for path, line in found:
        if path in files:  # an exact owned path beats another owned path's suffix
            return path, line
        for f in files:  # a cmd= run in a subfolder prints a suffix of the owned path
            if f.endswith("/" + path):
                return f, line
    return next(((path, line) for path, line in found if ".." not in path.split("/") and (root / path).is_file()),  # `../` may leave the project
                (files[0], 1))


def seam_lock_path() -> Path:
    return state.home() / "locks" / SEAM_LOCK


@contextlib.contextmanager
def seam_lock(exclusive: bool, wait: float, why: list[str] | None = None) -> Generator[bool | None]:  # lock attempts
    """Hold the seam lock, shared or alone. Yields True when held, False when it stayed busy for `wait` seconds,
    None when it cannot be used: no fcntl, or an OSError, whose text is appended to `why`."""
    fh = None
    held: bool | None = False
    try:
        try:
            import fcntl  # noqa: PLC0415 | POSIX only: elsewhere the run goes on without the lock
            path = seam_lock_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            fh = open(path, "a", encoding="utf-8")  # noqa: SIM115
            flags = (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB
            deadline = time.monotonic() + wait
            while not held:
                try:
                    fcntl.flock(fh, flags)
                    held = True
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        break
                    time.sleep(0.1)
        except ImportError:
            held = None
        except OSError as e:
            held = None
            if why is not None:
                why.append(e.strerror or str(e))
        yield held
    finally:
        if fh is not None:
            fh.close()  # closing releases the lock


MISSING_RES = (  # (pattern, owner group, name group) of a missing-name message (#1581)
    (re.compile(r"(?:Type|Object of type) `([\w.]+)` has no attribute `(\w+)`"), 1, 2),  # ty
    (re.compile(r'"([\w.]+)" has no attribute "(\w+)"'), 1, 2),  # mypy
    (re.compile(r'Cannot access attribute "(\w+)" for class "(?:type\[)?([\w.]+)\]?"'), 2, 1),  # pyright
    (re.compile(r'"(\w+)" is not a known attribute of module "([\w.]+)"'), 2, 1),  # pyright, a module
    (re.compile(r"(?:type object |module )?'([\w.]+)'(?: object)? has no attribute '(\w+)'"), 1, 2),  # CPython
    (re.compile(r"cannot import name '(\w+)' from '([\w.]+)'"), 2, 1),  # CPython ImportError
)


def missing_names(out: str) -> list[str]:
    """The `Owner.name` of each missing attribute or import in test or type-checker output, in output order (#1581)."""
    hits = sorted((m.start(), f"{m.group(own)}.{m.group(nm)}") for rx, own, nm in MISSING_RES for m in rx.finditer(out))
    return list(dict.fromkeys(name for _, name in hits))


def producer_of(plan: Plan, name: str) -> str | None:
    """The one task whose Produces item is `name` or ends in `.name`; None when no task or several match (#1581)."""
    tasks = {p.task for p in planned_items(plan) if p.qual == name or p.qual.endswith("." + name)}
    return next(iter(tasks)) if len(tasks) == 1 else None


def ruling_for(name: str, producer: str, rulings: list[str]) -> str | None:
    """The first ruling that names `name`: a dotted name as a whole token, a bare name in backticks next to the producer id (#1581)."""
    if "." in name:
        pat = re.compile(rf"(?<![\w.]){re.escape(name)}(?!\w|\.\w)")
        return next((r for r in rulings if pat.search(r)), None)
    tick, tid = re.compile(rf"`{re.escape(name)}`"), re.compile(rf"\b{re.escape(producer)}\b")
    return next((r for r in rulings if tick.search(r) and tid.search(r)), None)


def stays_resolved(root: Path, entries: list[dict[str, Any]], file: str, line: int) -> dict[str, Any] | None:
    """The location's newest non-verified entry when it is a resolve record of a person, not older than the file (#1581)."""
    newest = next((e for e in reversed(entries) if e.get("kind") != "verified"
                   and e.get("file") == file and e.get("line", 0) == line), None)
    if newest is None or not is_ruling(newest) or newest.get("agent") in ("pt_review", "run_tests"):  # an automatic close never keeps it closed
        return None
    epoch = _num(newest.get("epoch"))
    try:
        mtime = (root / file).stat().st_mtime
    except OSError:  # a missing file was not touched since
        mtime = 0.0
    return newest if epoch is not None and epoch >= mtime else None


def rerun_consumer_tests(root: Path, consumer: Task, timeout: float, plan: Plan | None = None) -> tuple[list[Mismatch], list[str]]:
    files = [o for o in consumer.owns() if o.endswith(".py") and TEST_PATH_RE.search(o) and (root / o).is_file()]
    if not files:
        return [], [f"part3 skipped: {consumer.id} owns no existing Python test files"]
    import testcmd  # noqa: PLC0415
    own = testcmd.task_command(" ".join(consumer.fields.get("tests", [])))
    if own:  # the task's own command knows its folder and environment
        cmd: str | list[str] = own
    else:
        try:
            base = pyrun.pytest_cmd()  # resolves pytest interpreter (may probe)
        except pyrun.PytestUnavailable as e:
            return [], [f"part3 skipped: {e}"]
        cmd = [*base, "-q", "-x", "--no-header", "-p", "no:cacheprovider", *files]
    import run_tests  # noqa: PLC0415
    with tempfile.TemporaryDirectory() as tmp:
        env = project_env(root, SUPERLITE_REAL="1")
        if own:  # as run_tests does: a literal {junit} would write a file of that name into the project
            junit = str(Path(tmp) / "junit.xml")
            spec: dict[str, Any] = run_tests.project_spec(root)
            env = {k: v for k, v in project_env(root).items() if not k.startswith(run_tests.FLEET_PREFIX)}
            env.update({k: str(v).replace("{junit}", junit) for k, v in (spec.get("env") or {}).items()})
            env["SUPERLITE_REAL"] = "1"  # last: the seam swap is never turned off by config
            cmd = own.replace("{junit}", junit)
            setup = (spec.get("setup") or "").strip()
            marker = run_tests.setup_marker(None if root.resolve() == Path.cwd().resolve() else root)
            if setup and not marker.exists():  # once per run directory
                try:  # captured to files as run_tests does: a server the setup leaves running holds no pipe
                    done = run_tests.run_captured(setup.replace("{junit}", junit), limit=timeout, shell=True, cwd=root, env=env)
                except run_tests.LimitHit:
                    return [], [f"part3 skipped: {consumer.id} test-cmd.json setup hung (> {timeout:.0f}s)"]
                if done.returncode != 0:
                    sout = (done.stdout or "") + (done.stderr or "")
                    slast = next((ln.strip() for ln in reversed(sout.splitlines()) if ln.strip()), "no output")
                    return [], [f"part3 skipped: {consumer.id} test-cmd.json setup failed (exit {done.returncode}): {slast}"]
                marker.parent.mkdir(parents=True, exist_ok=True)
                marker.write_text("ok\n", encoding="utf-8")

        def attempt() -> tuple[subprocess.CompletedProcess[str] | None, str]:  # 1 test subprocess; None = hung
            try:
                if own:  # captured to files as run_tests --task does: a server the cmd= leaves running holds no pipe
                    proc = run_tests.run_captured(cmd, limit=timeout, shell=True, cwd=root, env=env)  # test process spawn + tree kill on timeout
                else:
                    proc = pyrun.run_tree(cmd, shell=False, cwd=root, env=env,  # test process spawn + tree kill on timeout
                                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
            except (subprocess.TimeoutExpired, run_tests.LimitHit):
                return None, ""
            out = proc.stdout + proc.stderr
            last = next((ln for ln in reversed(out.splitlines()) if ln.strip()), "tests failed" if own else "pytest failed")
            return proc, last.strip()

        notes: list[str] = []

        def locked(exclusive: bool) -> tuple[subprocess.CompletedProcess[str] | None, str, bool]:  # the lock wait; True = lock held
            why: list[str] = []
            with seam_lock(exclusive, timeout, why) as held:
                if held is False:
                    notes.append(f"part3: seam rerun lock busy for {timeout:.0f}s; {consumer.id} tests ran without it (#1420)")
                elif why:  # an unusable lock; a platform without fcntl says nothing
                    notes.append(f"part3: seam rerun lock unusable ({why[0]}); {consumer.id} tests ran without it (#1420)")
                return (*attempt(), held is True)

        proc, last, _ = locked(False)
        if proc is None or proc.returncode not in (0, 5):  # failed or hung: once more, alone (#1420)
            first = (f"hung on the first run (> {timeout:.0f}s)" if proc is None
                     else f"failed on the first run ({last})")
            proc, last, alone = locked(True)
            if proc is not None and proc.returncode == 0:
                how = "when rerun alone" if alone else "on a retry"
                notes.append(f"part3: {consumer.id} tests {first}; passed {how} (#1420)")
            elif proc is None or proc.returncode != 5:
                ran = ", the second run alone" if alone else ""
                notes.append(f"part3: {consumer.id} tests failed twice{ran} (#1420)")
    if proc is None:
        return [Mismatch(3, files[0], 1, f"{consumer.id} tests hung (> {timeout:.0f}s) with SUPERLITE_REAL=1",
                         consumer.id)], notes
    if proc.returncode == 0:
        return [], notes
    if proc.returncode == 5:
        what = (f"{consumer.id} cmd= collected no tests (exit 5)" if own
                else f"pytest collected no tests in {', '.join(files)}")
        return [], [*notes, f"part3 skipped: {what}"]
    file, line = _part3_location(root, files, proc.stdout + proc.stderr)
    head = f"{consumer.id} tests fail with the real producer (SUPERLITE_REAL=1): "
    mm = Mismatch(3, file, line, f"{head}{last}", consumer.id)
    if plan is not None:
        for name in missing_names(proc.stdout + proc.stderr):  # blame the producing task (#1581)
            owner = producer_of(plan, name)
            if owner and owner != consumer.id:
                tail = f"; missing {name} comes from {owner}"
                room = 200 - len(f"seam {owner}↔{consumer.id}: {head}") - len(tail) - len(", not committed yet")  # the logged context is cut at 200 (#1581)
                clipped = last if len(last) <= room else last[:max(room - 3, 0)] + "..."
                mm.producer, mm.missing, mm.msg = owner, name, f"{head}{clipped}{tail}"
                break
    return [mm], notes


# --------------------------------------------------------------------------- contract command


def resolve_seam(plan: Plan, seam: str) -> tuple[Task, Task]:
    parts = [s.strip() for s in seam.split(",")]
    if len(parts) != 2 or any(p not in plan.tasks for p in parts):
        raise ToolError(f"--seam needs two task ids that exist in the plan, comma-separated like Ta,Tb, got {seam!r}")
    a, b = parts
    ta, tb = plan.tasks[a], plan.tasks[b]
    if (a, b) in plan.edges or a in tb.consumes_ids():
        return ta, tb
    if (b, a) in plan.edges or b in ta.consumes_ids():
        return tb, ta
    raise ToolError(f"no seam between {a} and {b} (no edge in %% taskgraph, no Consumes tag)")


def append_log(path: Path, entry: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def recheck_after(plan: Plan, root: Path, task: str, log: Path, ledger: Path | None, timeout: float) -> int:
    """Rerun the consumer tests of every seam incident that awaits `task`; a pass appends a `fixed` record, 0 when all closed (#1581)."""
    entries = read_incidents(log)
    newest: dict[tuple[str, int], dict[str, Any]] = {}  # location -> its newest non-verified entry
    for e in entries:
        if e.get("kind") != "verified":
            newest[(e["file"], e["line"])] = e
    waiting = [e for e in open_entries(entries, []) if e.get("awaits") == task and newest.get((e["file"], e["line"])) is e]
    if not waiting:
        print(f"after {task}: no incident awaits it")
        return 0
    committed = committed_tasks(ledger) if ledger else None
    rc = 0
    for e in waiting:
        where = f"{e['file']}:{e['line']}"
        consumer = plan.tasks.get(str(e.get("task", "")))
        if consumer is None:
            print(f"note: {where} awaits {task} but names no plan task; left open")
            rc = 1
            continue
        mism, notes = rerun_consumer_tests(root, consumer, timeout, plan)
        for n_ in notes:
            print(f"note: {n_}")
        skip = next((n_ for n_ in notes if n_.startswith("part3 skipped")), None)
        if skip:  # a skipped rerun proves nothing: the incident stays open
            print(f"SKIP: {where} left open: {skip}")
            rc = 1
        elif not mism:
            append_log(log, {"file": e["file"], "line": e["line"], "agent": "pt_review", "kind": "exception", "resolution": "fixed",
                             "context": f"fixed: {task} committed; {consumer.id} tests pass with the real producer",
                             "time": time.strftime("%H:%M:%S"), "epoch": time.time()})
            print(f"PASS: {where} closed: {task} committed")
        else:
            rc = 1
            for m in mism:
                print(m)
                awaits = m.producer and committed is not None and m.producer not in committed
                entry: dict[str, Any] = {"file": m.file, "line": m.line, "agent": "pt_review", "kind": "exception", "confidence": "high",
                                         "context": f"seam {m.producer or task}↔{consumer.id}: {m.msg}{', not committed yet' if awaits else ''}"[:200],
                                         "resolution": "open", "time": time.strftime("%H:%M:%S"), "task": consumer.id, "epoch": time.time()}
                if awaits:
                    entry["awaits"] = m.producer
                append_log(log, entry)
            print(f"FAIL: {where} still open after {task} committed")
    return rc


def cmd_contract(a: argparse.Namespace) -> int:
    plan = parse_plan(a.plan)
    root = Path(a.root).resolve()
    notes: list[str] = []
    mismatches: list[Mismatch]
    committed = committed_tasks(Path(a.ledger)) if getattr(a, "ledger", None) else None
    consumer_id = ""  # bound on every path; only a seam run sets it (#1581)
    if getattr(a, "after", None):
        if a.seam:
            raise ToolError("--after and --seam exclude each other")
        ledger = Path(a.ledger) if a.ledger else root / ".superlite" / "progress.md"
        return recheck_after(plan, root, a.after.strip(), Path(a.log) if a.log else root / ".superlite" / "incidents.jsonl",
                             ledger, a.timeout)
    if a.seam:
        producer, consumer = resolve_seam(plan, a.seam)
        consumer_id = consumer.id
        label = "seam " + "↔".join(s.strip() for s in a.seam.split(","))
        mismatches, n = check_interfaces(plan, root, [producer.id], committed)
        if n == 0:
            notes.append(f"part1: {producer.id} has no parseable Produces signatures")
        notes.extend(f"part1: {t} has no code files; Produces not checked" for t in DOCS_NOTES)
        notes.extend(f"part1: {t}; not checked" for t in REMOVED_NOTES)
        notes.extend(f"part1: {t}" for t in AMBIGUOUS_NOTES)
        if DECLARED_NOTES:
            notes.append(f"part1: {n} Produces name(s) of {', '.join(DECLARED_NOTES)} checked by declaration, parameters unchecked")
        m2, n2 = check_data_contract(plan, root, producer, consumer)
        mismatches += m2
        notes += n2
        m3, n3 = rerun_consumer_tests(root, consumer, a.timeout, plan)
        mismatches += m3
        notes += n3
    else:
        label = "contract"
        mismatches, n = check_interfaces(plan, root, None, committed)
        notes.append(f"part1: {n} Produces signature(s) checked")
        notes.extend(f"part1: {t}; not checked" for t in REMOVED_NOTES)
        notes.extend(f"part1: {t} has no code files; Produces not checked" for t in DOCS_NOTES)
        notes.extend(f"part1: {t}" for t in AMBIGUOUS_NOTES)
        if DECLARED_NOTES:
            notes.append(f"part1: Produces of {', '.join(DECLARED_NOTES)} checked by declaration, parameters unchecked")
    # A seam run always logs: mismatches become incidents, a pass becomes `verified`.
    log = Path(a.log) if a.log else (root / ".superlite" / "incidents.jsonl" if a.seam else None)
    prior = read_incidents(log) if log and mismatches else []
    rulings = ledger_rulings(Path(a.ledger) if getattr(a, "ledger", None) else root / ".superlite" / "progress.md") if log and mismatches else []
    keep: list[Mismatch] = []
    for m in mismatches if log else []:  # a ruling or a person's resolve record keeps the location out of the log (#1581)
        named = ruling_for(m.missing, m.producer, rulings) if m.missing else None
        rec = None if named else stays_resolved(root, prior, m.file, m.line)
        if ruled({"file": m.file, "line": m.line, "kind": "exception"}, rulings):
            notes.append(f"{m.file}:{m.line} not logged: a ruling names the location")
        elif named:
            notes.append(f"{m.file}:{m.line} not logged: ruling: {named}")
        elif rec:
            notes.append(f"{m.file}:{m.line} not logged: resolved before: {rec.get('context', '')}")
        else:
            keep.append(m)
    for n_ in notes:
        print(f"note: {n_}")
    for m in mismatches:
        print(m)
    if mismatches and log and not keep:
        print(f"RULED: {label}: {len(mismatches)} mismatch(es) ruled or resolved before")
        return 0
    if mismatches:
        print(f"FAIL: {label}: {len(mismatches)} mismatch(es)")
        if log:
            gone = superseded(prior)  # a fixed location's old open entries must not hide the mismatch coming back
            known = [e for e in prior if e.get("agent") == "pt_review" and (e["file"], e.get("line", 0)) not in gone
                     and str(e.get("resolution", "")).lower() not in RESOLVED]
            for m in keep:
                awaits = m.producer and committed is not None and m.producer not in committed  # the producing task is not committed yet (#1581)
                lbl = f"seam {m.producer}↔{consumer_id}" if a.seam and m.producer else label
                ctx = f"{lbl}: {m.msg}{', not committed yet' if awaits else ''}"[:200]
                if any(e["file"] == m.file and (str(e.get("context", "")).endswith(m.msg) or  # duplicate of an open incident
                                                str(e.get("context", "")) == ctx) for e in known):
                    continue
                entry: dict[str, Any] = {"file": m.file, "line": m.line, "context": ctx,
                                         "agent": "pt_review", "kind": "exception", "confidence": "high",
                                         "resolution": "open", "time": time.strftime("%H:%M:%S")}
                if a.seam:  # every seam entry names its consumer task and its time (#1581)
                    entry.update({"task": consumer_id, "epoch": time.time()})
                if awaits:
                    entry["awaits"] = m.producer  # `contract --after` closes it when that task commits (#1581)
                append_log(log, entry)  # per mismatch: append_log reopens the log each time
                known.append({"file": m.file, "context": ctx})  # same mismatch twice in one run logs once
        if log and getattr(a, "ledger", None):  # a producer that committed while this run wrote its entry is not missed (#1581)
            now = committed_tasks(Path(a.ledger))
            waited = sorted({e["awaits"] for e in read_incidents(log) if e.get("awaits")} & (now - (committed or set())))
            for t in waited:
                recheck_after(plan, root, t, log, Path(a.ledger), a.timeout)
        return 1
    print(f"PASS: verified: {label}")
    if log and a.seam:
        append_log(log, {"file": "", "line": 0, "context": f"verified: {label}", "agent": "pt_review",
                         "kind": "verified", "time": time.strftime("%H:%M:%S")})
    return 0


# --------------------------------------------------------------------------- adapter command

_ADAPTER_MARK = "Probe adapter, generated by pt_review.py adapter"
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
'''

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
'''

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
'''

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
'''


def plan_entries(plan: Plan) -> list[dict[str, Any]]:
    """The plan's Probe entry lines as the adapter records them (`ENTRIES`); probe_run compares the two to spot a stale adapter."""
    entries: list[dict[str, Any]] = []
    for text in plan.probe_entries:
        parsed = parse_probe_entry(text)
        if not parsed:
            continue
        first = parsed.get("call") or parsed.get("serve") or parsed.get("run", "")
        first = re.sub(r"^(?:\S*[/\\])?(python3?|py)\s+-m\s+", "", first.split("(")[0].strip())
        word = re.split(r"[/\\]", (first.split() or [""])[0])[-1].split(".")[0]
        entry: dict[str, Any] = {"package": word or f"p{len(entries)}"}
        if "call" in parsed:
            entry["call"] = parsed["call"]
        if "run" in parsed:
            entry["run"] = parsed["run"]
        if "serve" in parsed:
            entry["serve"] = list(parse_serve(parsed["serve"]))
        entries.append(entry)
    return entries


def build_adapter(plan: Plan, out: Path, root: Path) -> str:
    entries = plan_entries(plan)
    if not entries:
        raise ToolError("no `Probe entry:` lines with call=/run=/serve= found in the plan")
    kinds = [k for k in ("call", "run", "serve") if any(k in e for e in entries)]
    rel_root = os.path.relpath(root, out.parent.resolve()).replace("\\", "/")
    src = _ADAPTER_HEAD.replace("__REL_ROOT__", repr(rel_root)).replace("__IMPORT_ROOTS__", repr(list(IMPORT_ROOTS))).replace("__ENTRIES__", repr(entries)) \
        .replace("__PLAN__", repr(str(plan.path.resolve()))).replace("__KINDS__", repr(["request" if k == "serve" else k for k in kinds]))
    if "call" in kinds:
        src += _ADAPTER_CALL
    if "run" in kinds:
        src += _ADAPTER_RUN
    if "serve" in kinds:
        src += _ADAPTER_SERVE
    return src


def cmd_adapter(a: argparse.Namespace) -> int:
    plan = parse_plan(a.plan)
    root = Path(a.root).resolve()
    out = Path(a.out) if a.out else root / ".superlite" / "probes" / "adapter.py"
    if not any(parse_probe_entry(t) for t in plan.probe_entries):
        if out.is_file() and _ADAPTER_MARK in out.read_text(encoding="utf-8", errors="replace")[:200]:  # only a file this tool wrote
            out.unlink()
            print(f"adapter: no Probe entry lines; removed stale {out.name}")
        else:
            print("adapter: no Probe entry lines; probes skipped")
        return 0
    out.parent.mkdir(parents=True, exist_ok=True)
    src = build_adapter(plan, out, root)
    compile(src, str(out), "exec")
    out.write_text(src, encoding="utf-8", newline="\n")
    print(f"wrote {out}")
    return 0


# --------------------------------------------------------------------------- packet command


def norm_path(root: Path, file: str) -> str:  # path syscalls total
    """A repo-relative path: the root prefix and `./` dropped, a doubled leading folder (`pkg/pkg/x`) resolved once when only the shorter path exists."""
    f = str(file).replace("\\", "/")
    if f in ("", "-"):
        return f
    f = _rel(f, root)
    parts = f.split("/")
    k = len(parts) // 2
    while k >= 1:
        if parts[:k] == parts[k:2 * k] and not (root / "/".join(parts)).exists() and (root / "/".join(parts[k:])).exists():
            parts = parts[k:]
            k = len(parts) // 2
        else:
            k -= 1
    return "/".join(parts)


def on_disk(root: Path, file: str) -> bool:
    """`-` and an empty file name stand for no file; any other must be a file under the root or its src folder."""
    if file in ("", "-"):
        return True
    return (root / file).exists() or (root / "src" / file).exists()  # a directory counts as present


def split_gone(root: Path, entries: list[dict[str, Any]], changed: set[str] | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(kept, gone): verified entries are always kept; an entry whose file is missing but is the one changed path ending in `/file` is rewritten to it."""
    kept: list[dict[str, Any]] = []
    gone: list[dict[str, Any]] = []
    for e in entries:
        f = str(e["file"])
        if e.get("kind") == "verified" or on_disk(root, f) or f in (changed or ()):  # a file this run's diff deleted is still an open finding
            kept.append(e)
            continue
        hits = [c for c in (changed or ()) if c.endswith("/" + f.lstrip("/"))]
        if len(hits) == 1:
            kept.append({**e, "file": hits[0]})
        else:
            gone.append(e)
    return kept, gone


def ledger_rulings(path: Path) -> list[str]:
    """The text of every `- Ruling:` line of the ledger."""
    if not path.is_file():
        return []
    out: list[str] = []
    for ln in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"\s*[-*]\s*Ruling:\s*(.+)", ln)
        if m:
            out.append(m.group(1).strip())
    return out


def ruled(entry: dict[str, Any], rulings: list[str]) -> bool:
    """A ledger ruling names the entry's `file:line` (no digit after the line) or, for a test failure, its `file::test`."""
    file, line = str(entry.get("file", "")), entry.get("line", 0)
    if file in ("", "-"):
        return False
    pats = [rf"(?<![\w./-]){re.escape(file)}:{line}(?!\d)"]
    tid = str(entry.get("context", "")).split(": ", 1)[0]
    if entry.get("kind") == "test-failure" and "::" in tid and tid.startswith(file):
        pats.append(rf"(?<![\w./-]){re.escape(tid)}(?!\w)")
    return any(re.search(pt_, r) for r in rulings for pt_ in pats)


def killed(summary: dict[str, Any]) -> bool:
    """A run that was stopped or killed (its `error` says so): no result."""
    err = str(summary.get("error") or "")
    return bool(err) and ("stopped by" in err or "were killed" in err or "SIGTERM" in err)


def norm_summary(d: dict[str, Any], root: Path) -> dict[str, Any]:
    """A copy of a test summary whose `files` keys and failure file parts went through norm_path."""
    out = dict(d)
    if isinstance(d.get("files"), dict):
        out["files"] = {norm_path(root, k): v for k, v in d["files"].items()}
    if isinstance(d.get("failures"), list):
        out["failures"] = [norm_path(root, str(f).split("::", 1)[0]) + "::" + str(f).split("::", 1)[1] if "::" in str(f) else f for f in d["failures"]]
    return out


def read_incidents(path: Path, root: Path | None = None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if path.is_file():
        for ln in path.read_text(encoding="utf-8", errors="replace").splitlines():
            ln = ln.strip()
            if not ln:
                continue
            try:
                e = json.loads(ln)
            except ValueError:
                continue
            if isinstance(e, dict) and "file" in e:
                e["file"] = str(e.get("file", "")).replace("\\", "/")
                if root is not None:
                    e["file"] = norm_path(root, e["file"])
                try:
                    e["line"] = int(e.get("line") or 0)
                except (TypeError, ValueError):
                    e["line"] = 0
                out.append(e)
    return out


def excerpt(root: Path, file: str, line: int, ctx: int = 12) -> str:
    f = root / file
    if not f.is_file():
        f = root / "src" / file
    if not f.is_file():
        return "(file not found)"
    lines = f.read_text(encoding="utf-8", errors="replace").splitlines()  # read whole file + splitlines
    if line <= 0:
        lo, hi = 1, min(len(lines), 2 * ctx + 1)
    else:
        lo, hi = max(1, line - ctx), min(len(lines), line + ctx)
    rows = []
    for n in range(lo, hi + 1):
        mark = ">" if n == line else " "
        rows.append(f"{mark}{n:>4} | {clip_text(lines[n - 1], 160)}")
    return "\n".join(rows) if rows else "(empty file)"


@dataclass
class Item:
    section: str  # incidents | probes | uncovered | contract | claimed
    rank: tuple[Any, ...]
    title: str
    body: str
    file: str = ""
    line: int = 0
    checker: str = ""  # who produced the item, shown as its `checker:` line (#12)
    tool: bool = False  # produced by a tool check, not an agent finding; callers opt in


TOOL_AGENTS = {"run_tests", "pt_review", "commit_task", "probe_run"}  # scripts that log incidents


def _checker(agents: list[str]) -> tuple[str, bool]:
    """(`checker:` label, tool-made) for the agents that logged an item."""
    names = sorted(set(agents)) or ["unknown"]
    label = ", ".join(f"{a} ({'tool' if a in TOOL_AGENTS else 'agent'})" for a in names[:3])  # at most 3 names
    return label + (f", +{len(names) - 3} more" if len(names) > 3 else ""), all(a in TOOL_AGENTS for a in names)


def is_ruling(entry: dict[str, Any]) -> bool:
    """True for the record `sl incident resolve` writes: a resolved resolution whose context starts with it."""
    res = str(entry.get("resolution", "")).lower()
    return res in RESOLVED and str(entry.get("context", "")).lower().startswith(res + ": ")


def superseded(entries: list[dict[str, Any]]) -> set[tuple[str, int]]:
    """Locations whose newest non-verified entry (the log is append-only) is resolved."""
    newest: dict[tuple[str, int], bool] = {}
    for e in entries:
        if e.get("kind") != "verified":
            newest[(e.get("file", ""), e.get("line", 0))] = str(e.get("resolution", "")).lower() in RESOLVED  # a later entry overwrites
    return {loc for loc, done in newest.items() if done}


def open_entries(entries: list[dict[str, Any]], runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The open incidents as the packet counts them: stale test failures dropped against the runs (newest first), then
    per location only the non-verified entries logged after its newest resolved entry; a resolution not in RESOLVED
    (`partial` too) or none is open, so a location whose newest entry is resolved has none (#1506)."""
    kept = [e for e in entries if not stale_in_run(e, runs) and e.get("kind") != "verified"]
    start: dict[tuple[str, int], int] = {}  # location -> index after its newest resolved entry
    for i, e in enumerate(kept):
        if str(e.get("resolution") or "").lower() in RESOLVED:
            start[(e.get("file", ""), e.get("line", 0))] = i + 1
    return [e for i, e in enumerate(kept)
            if i >= start.get((e.get("file", ""), e.get("line", 0)), 0) and str(e.get("resolution") or "").lower() not in RESOLVED]


def changed_since(root: Path, base: str) -> set[str] | None:
    """Paths (relative to root) that differ between base and the working tree, plus untracked files; None on any git failure (unknown, not "nothing changed")."""
    def lines(*args: str) -> set[str] | None:
        try:
            r = subprocess.run(["git", "-C", str(root), "-c", "core.quotepath=off", *args], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return {x.strip() for x in r.stdout.splitlines() if x.strip()} if r.returncode == 0 else None

    tracked = lines("diff", "--name-only", "--no-renames", "--relative", base)  # both sides of a rename, paths relative to root
    fresh = lines("ls-files", "--others", "--exclude-standard")
    if tracked is None or fresh is None:
        return None
    return tracked | fresh


def _rel(file: str, root: Path | None) -> str:
    f = str(file).replace("\\", "/")
    if root is not None:
        for pre in (root.resolve().as_posix().rstrip("/"), root.as_posix().rstrip("/")):  # resolved and symlinked root prefixes
            if f.startswith(pre + "/"):
                f = f[len(pre) + 1:]  # absolute -> repo-relative
                break
    while f.startswith("./"):
        f = f[2:]
    return f


def claimed_fix_items(entries: list[dict[str, Any]], changed: set[str], root: Path | None = None) -> list[Item]:
    """Locations whose newest entry says fixed while the file shows no change since base."""
    newest: dict[tuple[str, int], dict[str, Any]] = {}
    for e in entries:
        if e.get("kind") != "verified":
            newest[(_rel(e.get("file", ""), root), e.get("line", 0))] = e  # a later entry overwrites
    runs_decide = {(_rel(e.get("file", ""), root), e.get("line", 0)) for e in entries  # locations a test run decided
                   if e.get("kind") in ("test-failure", "no-result") or e.get("agent") == "run_tests"}
    items: list[Item] = []
    for (file, line), e in newest.items():
        if str(e.get("resolution", "")).lower() != "fixed" or not file or file in changed or (file, line) in runs_decide:
            continue
        if any(_rel(w, root) in changed for w in re.findall(r"[\w./-]+", str(e.get("context", "")))):  # the claim names a changed file
            continue
        agent = e.get("agent") or "unknown"
        items.append(Item("claimed", (3, "\uffff", file, line),
                          f"{file}:{line}  claimed fixed by {agent}, file unchanged since base",
                          f"- [{agent}] {clip_text(str(e.get('context', '')), 200)}", file, line,
                          f"pt_review claimed-fix check (tool), claim by {agent}", True))
    return items


def incident_items(entries: list[dict[str, Any]]) -> list[Item]:
    done = superseded(entries)
    groups: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for e in entries:
        if e.get("kind") != "verified":
            groups.setdefault((e["file"], e["line"]), []).append(e)
    items: list[Item] = []
    for (file, line), es in groups.items():
        newest = es[-1]  # the newest entry, taken before the dedupe
        if (file, line) in done and is_ruling(newest):  # an `incident resolve` record closes the location, also when repeated
            continue
        seen: set[tuple[Any, ...]] = set()  # identical entries (same kind, context, resolution, agent) count once
        kept = []
        for e in es:
            k = tuple(str(e.get(f, "")) for f in ("kind", "context", "resolution", "agent"))
            if k in seen:
                continue
            seen.add(k)
            kept.append(e)
        es = kept
        repeated = len(es) >= 2
        if (file, line) in done and all(e.get("agent") == "commit_task" for e in es):  # a resolved tool refusal is not a finding
            continue
        unresolved = (file, line) not in done  # the newest entry decides, taken before the dedupe
        low = any(str(e.get("confidence", "")).lower() == "low" for e in es)
        if not (repeated or unresolved or low):
            continue
        why = [w for w, on in (("repeated", repeated), ("unresolved", unresolved), ("low confidence", low)) if on]
        tier = 0 if repeated else 1 if unresolved else 2
        lines = []
        for e in es[:3]:  # at most 3 iterations
            tags = "/".join(str(e[k]) for k in ("kind", "resolution", "confidence", "agent") if e.get(k))
            lines.append(f"- [{tags}] {clip_text(str(e.get('context', '')), 200)}")
        if len(es) > 3:
            lines.append(f"- (+{len(es) - 3} more entries at this location)")
        checker, tool = _checker([str(e.get("agent") or "unknown") for e in es])
        items.append(Item("incidents", (1, tier, -len(es), file, line),
                          f"{file}:{line}  ({', '.join(why)}; {len(es)} entr{'y' if len(es) == 1 else 'ies'})",
                          "\n".join(lines), file, line, checker, tool))
    return items


def read_probe_failures(probes: Path) -> list[Item]:
    f = probes if probes.is_file() else probes / "probe-results.json"
    if not f.is_file():
        return []
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except ValueError:
        return []
    results = data.get("results", []) if isinstance(data, dict) else data
    items: list[Item] = []
    for r in results if isinstance(results, list) else []:
        if not isinstance(r, dict) or str(r.get("status", "pass")).lower() in PASS_STATUSES:
            continue
        file = str(r.get("file", "")).replace("\\", "/")
        line = int(r.get("line") or 0)
        detail = clip_text(str(r.get("detail") or r.get("message") or r.get("probe") or ""), 200)
        items.append(Item("probes", (3, str(r.get("category", "")), file, line),
                          f"probe {r.get('category', '?')} {r.get('status')}: {file}:{line}",
                          f"- {detail}" if detail else "", file, line, "probe_run (tool)", True))
    return items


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


def package_dir(root: Path, pkg: str) -> Path | None:
    for cand in (root / "src" / pkg, root / pkg):
        if cand.is_dir():
            return cand
    return None


def uncovered_items(plan: Plan, root: Path, entries: list[dict[str, Any]]) -> list[Item]:
    verified = [e for e in entries if e.get("kind") == "verified"]
    items: list[Item] = []
    for pkg, cats in focus_packages(plan):
        files = [e for e in verified if pkg in re.split(r"[/.]", e["file"].replace(".py", ""))  # filter, once per package
                 or e["file"].replace(".py", "") == pkg]
        for cat in cats:
            hit = any(str(e.get("category", "")).lower() == cat  # with regex per entry
                      or re.search(rf"\b{cat}\b", str(e.get("context", "")).lower()) for e in files)
            if hit:
                continue
            file, line = "", 0
            d = package_dir(root, pkg)
            if d:
                cands = sorted((p for p in d.rglob("*.py") if p.name != "__init__.py"  # rglob + stat per file + sort, repeated per category
                                and not set(p.relative_to(d).parts) & SKIP_DIRS),
                               key=lambda p: -p.stat().st_size)
                if cands:
                    file = rel_to(root, cands[0])
                    try:
                        tree = ast.parse(cands[0].read_text(encoding="utf-8"))  # read + parse of largest file, repeated per category
                        line = next((n.lineno for n in tree.body
                                     if isinstance(n, (ast.FunctionDef, ast.ClassDef))), 1)
                    except (SyntaxError, OSError):
                        line = 1
            items.append(Item("uncovered", (4, pkg, cat),
                              f"package {pkg}: no `verified` entry for category `{cat}`",
                              "- Unverified: judge from the excerpt or list it as a finding.", file, line,
                              "probe coverage of the Review Focus (tool)", True))
    return items


def package_of(root: Path, f: Path) -> str | None:
    try:
        rel = f.resolve().relative_to(root.resolve())  # resolve syscalls
    except ValueError:
        return None
    parts = list(rel.parts)
    if parts and parts[0] == "src":
        parts = parts[1:]
    elif parts and not (root / parts[0] / "__init__.py").is_file():
        return None
    return parts[0] if len(parts) > 1 else None


def source_files(root: Path) -> list[Path]:
    out: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        out.extend(Path(dirpath) / f for f in filenames if f.endswith(".py"))
    return out


def cross_package_calls(root: Path) -> list[str]:
    files = source_files(root)
    pkgs = {p for p in (package_of(root, f) for f in files) if p}
    rows: set[tuple[str, int, str, str, str]] = set()
    for f in files:
        own = package_of(root, f)
        if not own:
            continue
        try:
            tree = ast.parse(f.read_text(encoding="utf-8"))
        except (SyntaxError, OSError):
            continue
        alias: dict[str, str] = {}
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                for al in n.names:
                    alias[(al.asname or al.name).split(".")[0]] = al.name if al.asname else al.name.split(".")[0]
            elif isinstance(n, ast.ImportFrom) and n.module and n.level == 0:
                for al in n.names:
                    alias[al.asname or al.name] = f"{n.module}.{al.name}"
        for n in ast.walk(tree):
            if not isinstance(n, ast.Call):
                continue
            chain, cur = [], n.func
            while isinstance(cur, ast.Attribute):
                chain.append(cur.attr)
                cur = cur.value
            if isinstance(cur, ast.Name) and cur.id in alias:
                full = ".".join([alias[cur.id]] + chain[::-1])
                target = full.split(".")[0]
                if target in pkgs and target != own:
                    rows.add((rel_to(root, f), n.lineno, own, target, full))  # resolve syscalls
    return [f"- {f}:{ln}  {a} -> {b}: {full}()" for f, ln, a, b, full in sorted(rows)]


def _state_sha(root: Path, pick: Callable[[dict[str, Any]], object]) -> str | None:
    """`pick(checkpoints.json)` when it is a hex id (never an option or None), else None."""
    try:
        sha = pick(json.loads((root / autocommit.STATE).read_text(encoding="utf-8")))
        return sha if isinstance(sha, str) and re.fullmatch(r"[0-9a-fA-F]{1,64}", sha) else None
    except (OSError, ValueError, AttributeError, IndexError, KeyError, TypeError):
        return None


def diff_head(root: Path) -> str | None:
    """Sha of the newest checkpoint entry, or None without checkpoints."""
    return _state_sha(root, lambda st: (st.get("entries") or [])[-1]["sha"])


def moved_files(root: Path) -> set[str]:
    """Files HEAD changed since the run started (checkpoints.json `head`), as a mid-run fast-forward does (#104)."""
    start = _state_sha(root, lambda st: st.get("head"))
    if not start:
        return set()
    try:
        r = subprocess.run(["git", "-C", str(root), "diff", "--name-only", "-z", start, "HEAD"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return set()
    return {ln for ln in r.stdout.split("\0") if ln} if r.returncode == 0 else set()  # -z: git quotes no path


def diff_range(root: Path, base: str) -> list[str]:
    """git diff arguments for the run's changes: `base...checkpoint` with checkpoints, else base against the tree.

    Checkpoints are parented on the HEAD the run started from, so after a mid-run fast-forward a two-dot
    diff from the new HEAD lists the merged files as reverse changes; three dots diff from the merge base (#100)."""
    return _run_range(base, diff_head(root))


def _run_range(base: str, cp: str | None) -> list[str]:
    return [f"{base}...{cp}"] if cp else [base]


@dataclass(frozen=True)
class RunRanges:
    """The run's diff range and each file's own range, resolved once per packet for the stat and the hunks (#113)."""
    rng: list[str]  # the run's changes, as diff_range gives them
    cp: str | None  # newest checkpoint sha
    moved: frozenset[str]  # files HEAD changed since the run started

    def of(self, f: str) -> list[str]:
        """git diff arguments for f: a file HEAD also changed diffs HEAD against the checkpoint, only the run's lines (#104)."""
        return ["HEAD", self.cp] if self.cp and f in self.moved else self.rng


def run_ranges(root: Path, base: str | None) -> RunRanges | None:
    """RunRanges for base (None: the root commit), or None outside git."""
    if not (root / ".git").exists():
        return None
    if base is None:
        try:
            first = subprocess.run(["git", "-C", str(root), "rev-list", "--max-parents=0", "HEAD"],
                                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
            roots = first.stdout.split() if first.returncode == 0 else []
        except (OSError, subprocess.TimeoutExpired):
            roots = []
        base = roots[0] if roots else "HEAD"
    cp = diff_head(root)
    return RunRanges(_run_range(base, cp), cp, _head_side(root, base, cp, moved_files(root)))


def _churn(root: Path, args: list[str], files: set[str]) -> dict[str, int]:
    """{path: added + deleted lines} of `git diff args` over files; a path git reports otherwise is missing."""
    try:
        r = subprocess.run(["git", "-C", str(root), "diff", "--numstat", "--no-renames", "-z", *args, "--", *sorted(files)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    out: dict[str, int] = {}
    for ln in r.stdout.split("\0") if r.returncode == 0 else []:  # one record per path, no quoting
        a, _, rest = ln.lstrip("\n").partition("\t")
        d, _, path = rest.partition("\t")
        if path:
            out[path] = (int(a) + int(d)) if a.isdigit() and d.isdigit() else 1 << 30  # binary: never the smaller side
    return out


def _head_side(root: Path, base: str, cp: str | None, moved: set[str]) -> frozenset[str]:
    """Moved files whose run lines show best as HEAD against the checkpoint (#104); the others keep the run range (#158).

    A file checkpointed after the fast-forward holds the merged lines, so HEAD..cp is the run's lines alone and
    base...cp adds the merged ones; a file checkpointed before it is the other way round. The smaller diff wins."""
    if not cp or not moved:
        return frozenset(moved)
    ahead, run = _churn(root, ["HEAD", cp], moved), _churn(root, [f"{base}...{cp}"], moved)
    return frozenset(f for f in moved if f not in run or ahead.get(f, 1 << 30) <= run[f])


def _numstat(out: str) -> dict[str, tuple[int, int] | None]:
    """`git diff --numstat` output as {path: (added, deleted)}, None for a binary file."""
    rows: dict[str, tuple[int, int] | None] = {}
    for ln in out.splitlines():
        parts = ln.split("\t", 2)
        if len(parts) == 3:
            rows[parts[2]] = (int(parts[0]), int(parts[1])) if parts[0].isdigit() and parts[1].isdigit() else None
    return rows


def _format_stat(rows: dict[str, tuple[int, int] | None]) -> str:
    """Rows ` path | +A -D` (` path | Bin` for a binary file), no padding or bars, then git's summary line (#1085)."""
    if not rows:
        return ""
    out: list[str] = []
    for f in sorted(rows):
        v = rows[f]
        out.append(f" {f} | Bin" if v is None else f" {f} | +{v[0]} -{v[1]}")
    ins = sum(v[0] for v in rows.values() if v)
    dels = sum(v[1] for v in rows.values() if v)
    summary = [f"{len(rows)} file{'s' * (len(rows) != 1)} changed"]
    if ins or not dels:
        summary.append(f"{ins} insertion{'s' * (ins != 1)}(+)")
    if dels or not ins:
        summary.append(f"{dels} deletion{'s' * (dels != 1)}(-)")
    return "\n".join(out + [" " + ", ".join(summary)])


def untracked_files(root: Path, skip: AbstractSet[str] = frozenset()) -> list[str]:
    """Untracked, not ignored files an inline build added (#130); `.superlite/` and the `skip` paths never count."""
    try:
        r = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--others", "--exclude-standard"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return []
    if r.returncode != 0:
        return []
    keep = [p for p in r.stdout.split("\0")  # a nested repository is listed as `dir/`: not a file
            if p and not p.endswith("/") and not p.startswith(".superlite/") and p not in skip]
    return sorted(keep, key=lambda p: (any(part.startswith(".") for part in p.split("/")), p))  # hidden folders last


MAX_UNTRACKED = 200  # untracked files an inline packet shows; the stat names the rest (#130)


def _new_file(root: Path, f: str, *opts: str) -> str | None:
    """`git diff --no-index` output for an untracked file against /dev/null (exit 1 means a difference)."""
    try:
        r = subprocess.run(["git", "-C", str(root), "diff", "--no-index", *opts, "--", "/dev/null", f],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode in (0, 1) else None


def _new_file_row(out: str) -> tuple[int, int] | None:
    """A `git diff --no-index --numstat` line as (added, deleted), None for a binary file; no line: an empty file."""
    parts = out.split("\t", 2)
    if len(parts) < 3:
        return (0, 0)
    return (int(parts[0]), int(parts[1])) if parts[0].isdigit() and parts[1].isdigit() else None


def git_diff_stat(root: Path, base: str | None, ranges: RunRanges | None = None,  # 1 git spawn per distinct range, plus run_ranges without ranges total
                  extra: list[str] | tuple[str, ...] = ()) -> str:
    """The run's diff stat. Each file counts the lines of its own range (RunRanges.of), the same lines as its hunk in
    changed_diffs: a file HEAD also changed since the run started counts HEAD against the checkpoint (#109)."""
    def numstat(*args: str) -> dict[str, tuple[int, int] | None] | None:
        try:
            r = subprocess.run(["git", "-C", str(root), "diff", "--numstat", *args], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return _numstat(r.stdout) if r.returncode == 0 else None

    rr = ranges or run_ranges(root, base)
    if rr is None:
        return "(not a git repository)"
    rows = numstat(*rr.rng)
    if rows is None:
        return "(diff stat unavailable)"
    own: dict[tuple[str, ...], list[str]] = {}  # files whose own range is not the run's, by that range
    for f in sorted(rows):
        if (rng := rr.of(f)) != rr.rng:
            own.setdefault(tuple(rng), []).append(f)
    for rng, fs in own.items():
        m = numstat(*rng, "--", *fs)
        if m is None:
            return "(diff stat unavailable)"
        for f in fs:
            rows.pop(f)  # a file with no lines in its own range has no hunk either
        rows.update(m)
    for f in extra:  # untracked files of an inline build (#130)
        out = _new_file(root, f, "--numstat")
        if out is not None:  # a git failure (the file vanished, unreadable) shows no row
            rows[f] = _new_file_row(out)
    return _format_stat(rows) or "(no changes)"


EXCERPT_FILE_LINES = 120  # cap on diff lines per hot-spot file
EXCERPT_FLOOR_LINES = 40  # diff lines every changed code file gets before any file gets more (#80)
DEFAULT_TOKENS = 20000  # packet size without --max-tokens before the excerpts scale (plan section 5)
AUTO_MAX_TOKENS = 60000  # ceiling of the scaled default (#80)


def _is_hook(rel: str) -> bool:
    return rel.startswith("hooks/") or "/hooks/" in rel


def _excerpt_order(changed: list[str], hot: list[str]) -> list[str]:
    """Hot files first, then changed hooks, other changed code, then tests and markdown."""
    seen = set(hot)
    rest = [f for f in changed if f not in seen]
    hooks = [f for f in rest if _is_hook(f)]
    tests = [f for f in rest if not _is_hook(f) and is_test_path(f)]
    mds = [f for f in rest if not _is_hook(f) and f not in tests and f.endswith(".md")]  # membership on small lists
    code = [f for f in rest if f not in hooks and f not in tests and f not in mds]  # membership on small lists
    return list(hot) + hooks + code + tests + mds


def _is_diff_header(ln: str) -> bool:
    return ln.startswith(("+++ ", "--- ", "@@"))


BACKTICKS_RE = re.compile(r"`+")


def cut_mark(n: int) -> str:
    """The marker that stands where n chars of a line were left out of the packet (#1118)."""
    return f"[\u2026 {n} chars cut \u2026]"


ADDED_CAP = 2000  # an added line, and a -/+ pair's changed span, are kept whole up to this many chars (#1248)


def clip_text(s: str, n: int) -> str:
    """s cut to its first n chars, with the cut marker when anything was cut; s itself when it fits (#1118)."""
    return s if len(s) <= n else s[:n] + cut_mark(len(s) - n)


def fence_width(lines: list[str]) -> int:
    """Backticks a fence needs to hold these lines: one more than their longest backtick run, at least 3 (#1118)."""
    return max(3, 1 + max((len(r) for ln in lines for r in BACKTICKS_RE.findall(ln)), default=0))


def fence(body: str, info: str = "", width: int | None = None) -> str:
    """body in a backtick fence that no line of it can close (#1118); `width` overrides the computed width."""
    w = "`" * (width or fence_width(body.splitlines()))
    return f"{w}{info}\n{body}\n{w}"


def _clip_pair(old: str, new: str, cap: int, ctx: int) -> tuple[str, str]:
    """Both lines of a -/+ pair cut to the span where they differ, with ctx chars around it."""
    a, b = old[1:], new[1:]
    p = 0
    top = min(len(a), len(b))
    while p < top and a[p] == b[p]:
        p += 1
    s = 0
    while s < top - p and a[len(a) - 1 - s] == b[len(b) - 1 - s]:
        s += 1

    def cut(body: str, mark: str) -> str:
        end = len(body) - s
        lo, hi = max(0, p - ctx), min(len(body), end + ctx)
        span = body[p:end]
        if len(span) > cap:
            keep = cap // 2
            span = span[:keep] + cut_mark(len(span) - cap) + span[len(span) - (cap - keep):]
        cutoff = lo > 0 or hi < len(body) or len(span) < end - p
        note = f" [line of {len(body)} chars, changed at col {p + 1}{'; read the file for the rest' if cutoff else ''}]"
        return (mark + (cut_mark(lo) if lo else "") + body[lo:p] + span + body[end:hi]
                + (cut_mark(len(body) - hi) if hi < len(body) else "") + note)
    return cut(a, old[0]), cut(b, new[0])


def clip_diff_lines(lines: list[str], cap: int = 400, ctx: int = 120, added_cap: int = ADDED_CAP) -> list[str]:
    """Diff lines cut to their head at `cap` chars (context and removed lines); an added line and a -/+ pair's
    differing span are kept whole up to `added_cap` chars (#1248). A pair is cut when either line is over `cap`.
    Header lines (`+++ `, `--- `, `@@`) and lines within the cap are returned as the same objects (#914)."""
    out: list[str] = []
    i = 0
    while i < len(lines):
        ln = lines[i]
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        if (ln.startswith("-") and nxt.startswith("+") and not _is_diff_header(ln) and not _is_diff_header(nxt)
                and (len(ln) > cap or len(nxt) > cap)):
            out.extend(_clip_pair(ln, nxt, added_cap, ctx))
            i += 2
            continue
        lim = added_cap if ln.startswith("+") else cap
        if len(ln) > lim and not _is_diff_header(ln):
            out.append(ln[:lim] + f" [+{len(ln) - lim} chars; read the file for the rest]")
        else:
            out.append(ln)
        i += 1
    return out


def changed_diffs(root: Path, base: str | None, files: list[str], ranges: RunRanges | None = None,
                  extra: list[str] | tuple[str, ...] = ()) -> tuple[list[str], list[tuple[str, list[str]]]] | None:
    """(changed files, [(file, diff lines)] in excerpt order) against base and the newest checkpoint; None outside git.

    Each file diffs its own range (RunRanges.of): a checkpointed file that HEAD also changed since the run started holds
    the merged lines too (a checkpoint stores the working-tree file), so its hunk diffs HEAD against the checkpoint (#104)."""
    rr = ranges or run_ranges(root, base)
    if rr is None:
        return None
    changed: list[str] = []
    try:
        nm = subprocess.run(["git", "-C", str(root), "diff", "--name-only", "-z", *rr.rng],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        changed = nm.stdout.split("\0") if nm.returncode == 0 else []  # -z: git quotes no path
    except (OSError, subprocess.TimeoutExpired):
        pass
    changed = [c for c in changed if c]
    fresh = [f for f in extra if f not in changed]  # untracked files of an inline build, as added hunks (#130)
    changed += fresh
    diffs: list[tuple[str, list[str]]] = []
    for f in _excerpt_order(changed, files):
        if f in fresh:
            lines = list((_new_file(root, f, "-U3") or "").splitlines())
            if lines:
                diffs.append((f, clip_diff_lines(lines)))
            continue
        try:
            r = subprocess.run(["git", "-C", str(root), "diff", "-U3", *rr.of(f), "--", f],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            continue
        lines = r.stdout.splitlines() if r.returncode == 0 else []
        if lines:
            diffs.append((f, clip_diff_lines(lines)))
    return changed, diffs


def full_diff(root: Path, base: str | None, ranges: RunRanges | None = None,
              extra: Sequence[str] = ()) -> str:
    """The run's whole diff, unclipped: each changed file over its own range (RunRanges.of), then every untracked
    file in extra as an added file; "" outside git. The same files changed_diffs lists, without clip_diff_lines."""
    rr = ranges or run_ranges(root, base)
    if rr is None:
        return ""
    changed: list[str] = []
    try:
        nm = subprocess.run(["git", "-C", str(root), "diff", "--name-only", "--no-renames", "-z", *rr.rng],  # both rename sides
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        changed = [c for c in nm.stdout.split("\0") if c] if nm.returncode == 0 else []  # -z: git quotes no path
    except (OSError, subprocess.TimeoutExpired):
        pass
    seen = set(changed)
    parts: list[str] = []
    for f in changed:
        try:
            r = subprocess.run(["git", "-C", str(root), "diff", "-U3", *rr.of(f), "--", f],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if r.returncode == 0:
            parts.append(r.stdout)
    for f in extra:  # untracked files, no MAX_UNTRACKED cap
        if f not in seen:
            parts.append(_new_file(root, f, "-U3") or "")
    return "".join(parts)


def _file_cap(f: str, per_file: int, n_lines: int) -> int:
    return n_lines if _is_hook(f) else per_file  # hooks are uncapped, the token budget limits them


def _overhead(f: str, lines: list[str], per_file: int) -> int:
    """Chars a shown file costs besides its diff lines: heading, fences, joins and the longest truncation note."""
    n_lines = len(lines)
    note = f"(truncated: {_file_cap(f, per_file, n_lines)} of {n_lines} diff lines shown, per-file cap; read {f} in full)"
    return len(f"### {f}\n") + 2 * fence_width(lines) + len("diff\n") + 1 + len(note) + 2


def excerpt_need(diffs: list[tuple[str, list[str]]], per_file: int = EXCERPT_FILE_LINES) -> int:
    """Chars the excerpt section takes when every changed file shows its hunks up to its per-file cap."""
    return sum(_overhead(f, lines, per_file) + sum(len(ln) + 1 for ln in lines[:_file_cap(f, per_file, len(lines))])
               for f, lines in diffs)


def _allocate(diffs: list[tuple[str, list[str]]], per_file: int, budget: int | None, floor: int,
              first: set[str]) -> dict[str, int]:
    """Diff lines shown per file: pass 1 gives each file in `first` its floor, pass 2 fills to the per-file cap."""
    take = {f: 0 for f, _ in diffs}
    used = 0

    def grow(f: str, lines: list[str], upto: int) -> None:
        nonlocal used
        while take[f] < upto:
            c = len(lines[take[f]]) + 1 + (_overhead(f, lines, per_file) if take[f] == 0 else 0)
            if budget is not None and used + c > budget:
                return
            used += c
            take[f] += 1

    for f, lines in diffs:  # pass 1: the floor
        if f in first:
            grow(f, lines, min(floor, _file_cap(f, per_file, len(lines)), len(lines)))
    for f, lines in diffs:  # pass 2: fill up to the per-file cap, in excerpt order
        grow(f, lines, min(_file_cap(f, per_file, len(lines)), len(lines)))
    return take


def render_excerpts(changed: list[str], diffs: list[tuple[str, list[str]]], per_file: int = EXCERPT_FILE_LINES,
                    budget: int | None = None, floor: int = EXCERPT_FLOOR_LINES, hot: Sequence[str] = ()) -> str:
    """The excerpt section within `budget` chars (None: no limit). The hot-spot files and every changed code file
    (not tests, not markdown) get their first `floor` diff lines before any file gets more (#80); then each file
    fills up to its per-file cap, in excerpt order. A first line `Left out: ...` names changed files whose hunks are
    not shown; it is charged too, so the section never exceeds the budget unless that line alone does."""
    first = {f for f, _ in diffs if f in set(hot) or (not is_test_path(f) and not f.endswith(".md"))}
    b = budget
    while True:  # shrink rounds: each one takes the overshoot (mostly the Left out line) off the fill budget
        take = _allocate(diffs, per_file, None if b is None else max(0, b), floor, first)
        out: list[str] = []
        for f, lines in diffs:
            n = take[f]
            if not n:
                continue
            out.append(f"### {f}\n" + fence("\n".join(lines[:n]), "diff", fence_width(lines)))
            if n < len(lines):
                why = "per-file" if n == _file_cap(f, per_file, len(lines)) else "size"
                out.append(f"(truncated: {n} of {len(lines)} diff lines shown, {why} cap; read {f} in full)")  # the final reviewer may read this file
        skipped = [f for f in changed if not take.get(f)]
        if skipped:
            out.insert(0, "Left out: " + ", ".join(skipped))
        text = "\n".join(out) or "- none (no changed hunks in the hot-spot files)"
        if budget is None or b is None or len(text) <= budget or b <= 0:
            return text
        b -= len(text) - budget


def source_excerpts(root: Path, base: str | None, files: list[str], per_file: int = EXCERPT_FILE_LINES,
                    budget: int | None = None, floor: int = EXCERPT_FLOOR_LINES) -> str:
    """Changed hunks (`git diff <base> -- file`) of the hot-spot files and every other changed file; see render_excerpts."""
    got = changed_diffs(root, base, files)
    if got is None:
        return "- (not a git repository)"
    return render_excerpts(*got, per_file=per_file, budget=budget, floor=floor, hot=files)


def load_summary(path: Path) -> dict[str, Any] | None:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def _failure_test(entry: dict[str, Any]) -> tuple[str, str]:
    """(file, test name) of a test-failure incident: the node id after `::` wins; else the first `test_x` outside any path."""
    ctx = str(entry.get("context", ""))
    m = re.search(r"\.py::(\w+(?:::\w+)*)", ctx)  # `tests/test_a.py::test_x failed`, `...::TestK::test_x`
    name = m.group(1) if m else (re.search(r"\btest_\w+", re.sub(r"[\w./\\-]*\.py\b\S*", " ", ctx)) or [""])[0]  # a `test_` inside a file path is not a test name
    return str(entry.get("file", "")), str(name)


def stale_test_failure(entry: dict[str, Any], summary: dict[str, Any] | None) -> bool:
    """A test-failure incident is stale when the newest summary shows its file or test green; a resolve record never is (#1506)."""
    if is_ruling(entry) or entry.get("kind") != "test-failure" or not summary:
        return False
    files = summary.get("files")
    if not isinstance(files, dict):
        return False
    file, name = _failure_test(entry)
    counts = files.get(file)
    if not isinstance(counts, list) or len(counts) < 2:
        return False
    failures = [str(f) for f in (summary.get("failures") or [])]
    if name:
        return not any(re.match(rf"{re.escape(file)}::{re.escape(name)}(?!\w)", f) for f in failures)  # exact name: test_x must not match test_x2
    return not counts[1]


def _pointer(summary: Path) -> dict[str, Any] | None:
    d = load_summary(summary.with_name(summary.stem + ".latest"))
    return d if d and d.get("summary") else None


def wait_for_full(summary: Path, timeout: float, min_age: float = 5.0) -> None:  # polls
    """Wait for an older in-flight full run (pointer mode full, its summary missing) to finish."""
    ptr = _pointer(summary)
    if not ptr or ptr.get("mode") != "full":
        return
    target = Path(str(ptr["summary"]))
    if target.is_file():
        return
    try:
        started = float(ptr.get("started") or 0)
    except (TypeError, ValueError):
        return
    if time.time() - started < min_age:  # a run just started with this packet: do not block on it
        return
    deadline = time.monotonic() + timeout
    while not target.is_file():
        if time.monotonic() >= deadline:
            print(f"packet: timed out waiting for {target}", file=sys.stderr)
            return
        time.sleep(0.5)


def newest_summary_path(path: Path) -> Path:
    ptr = _pointer(path)
    if ptr and ptr.get("mode") == "full" and Path(str(ptr["summary"])).is_file():
        return Path(str(ptr["summary"]))
    return path


BASE_SKIPS_FILE = "test-summary-base.json"


def base_skipped(summary_path: Path, base: str | None) -> set[str] | None:
    """The test ids the run's base commit skips too (`run_tests --base-skips` writes the file beside the summary), or None
    when the file is missing, not a base file, or was made for another base (prefix match either way; no `base`: any)."""
    d = load_summary(summary_path.parent / BASE_SKIPS_FILE)
    if d is None or d.get("mode") != "base" or not isinstance(d.get("skipped_tests"), list):
        return None
    have = str(d.get("base") or "")
    if base and have and not (have.startswith(base) or base.startswith(have)):
        return None
    return {str(t) for t in d["skipped_tests"]}


def run_summaries(path: Path) -> list[dict[str, Any]]:
    """Every readable test summary of the run, newest first: the one the packet reads, then `path` and `test-summary-*.json` by mtime."""
    first = newest_summary_path(path)
    rest = [path] + [p for p in path.parent.glob("test-summary-*.json") if p.name != BASE_SKIPS_FILE]  # the base-skips file is no run (#886)

    def mtime(p: Path) -> float:
        try:
            return p.stat().st_mtime
        except OSError:
            return 0.0
    rest.sort(key=mtime, reverse=True)
    out: list[dict[str, Any]] = []
    seen: set[Path] = set()
    for p in [first] + rest:
        if p in seen:
            continue
        seen.add(p)
        d = load_summary(p)
        if d is not None:
            out.append(d)
    return out


def _listed(entry: dict[str, Any], summary: dict[str, Any]) -> bool:
    """The summary lists this failure: a `file::test: message` line for the entry's test, under the entry's file or,
    for a run_tests entry, under any file key (runs may key a JUnit file differently). The 200-char cuts of
    make_entry (an ellipsis) and write_summary (a short line) still match."""
    tid = str(entry.get("context", "")).split(": ", 1)[0]
    cut = tid.endswith("\u2026")
    tid = tid.rstrip("\u2026")
    want = tid if cut else tid + ":"
    file, any_file = str(entry.get("file", "")), entry.get("agent") == "run_tests"
    for f in summary.get("failures") or []:
        line = str(f)
        where, sep, rest = line.partition("::")
        if not sep or (where != file and not any_file):
            continue
        if rest == tid or rest.startswith(want) or (len(line) >= 200 and want.startswith(rest)):
            return True
    return False


def _full_ran(summary: dict[str, Any]) -> bool:
    """A full run that ran tests: a crash (an `error` key; older summaries: a bare error line without `::`) decides nothing."""
    fails = summary.get("failures") or []
    return bool((summary.get("mode") == "full" and not summary.get("error") and isinstance(fails, list)
            and not summary.get("recorded")  # a recorded run (run_tests --record) never closes incidents
            and all("::" in str(f) for f in fails)
            and any(isinstance(summary.get(k), int) and summary[k] > 0 for k in ("passed", "failed", "skipped"))))


def _num(v: object) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _started_before(summary: dict[str, Any], entry: dict[str, Any]) -> bool:
    """The run started before the entry was logged, so it never ran the failing code; unknown times: False (#101)."""
    started, logged = _num(summary.get("started")), _num(entry.get("epoch"))
    return started is not None and logged is not None and started <= logged


def _has_result(summary: dict[str, Any]) -> bool:
    """A run that ran tests: no `error`, and passed + failed + skipped above zero."""
    return bool(not summary.get("error") and sum(v for k in ("passed", "failed", "skipped") if isinstance((v := summary.get(k)), int)) > 0)


def stale_in_run(entry: dict[str, Any], summaries: list[dict[str, Any]]) -> bool:
    """The newest summary that covers the entry decides; none covers it: not stale. A summary covers an entry when
    it holds the entry's file or lists the failure; a full run also covers every `run_tests` failure, so a later
    full run closes each one it does not list, `-` entries from runners without JUnit included (#81). A run that
    started before the entry was logged covers nothing (#101). A resolve record is never stale, so a later green run
    cannot drop it and surface an older entry at its spot (#1506)."""
    if is_ruling(entry):
        return False
    summaries = [s for s in summaries if isinstance(s, dict) and isinstance(s.get("failures") or [], list)]  # a malformed summary (`failures` no list) decides nothing
    kind = entry.get("kind")
    file = str(entry.get("file", ""))
    if kind == "no-result" or (kind == "test-failure" and file == "-"):  # a later run with a result closes it
        task = entry.get("task")
        for s in summaries:
            if not isinstance(s, dict) or _started_before(s, entry) or not _has_result(s) or s.get("recorded"):
                continue
            if (task and s.get("task") == task) or (kind == "no-result" and s.get("mode") == "full"):  # the newest matching run decides
                return bool(kind == "no-result" or (not s.get("failed") and not s.get("failures")))  # a `-` failure needs it green
        if kind == "no-result":
            return False
    if kind != "test-failure":
        return False
    for s in summaries:
        if not isinstance(s, dict) or _started_before(s, entry):
            continue
        files = s.get("files")
        if isinstance(files, dict) and file in files:
            return stale_test_failure(entry, s)
        if _listed(entry, s):  # still failing in that run
            return False
        if entry.get("agent") == "run_tests" and _full_ran(s):
            return True
    return False


OUTDATED_LINES = 30  # outdated lines in section 4, summary failures and incidents together


def _imported_names(path: Path) -> set[str]:  # read + parse total
    """Every dotted name a module imports, with each dotted prefix (`from a.b import c` -> a, a.b, a.b.c)."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8", errors="replace"))):
        if isinstance(node, ast.Import):
            dotted = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            dotted = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
        else:
            continue
        for d in dotted:
            parts = d.split(".")
            names.update(".".join(parts[:k]) for k in range(1, len(parts) + 1))
    return names


def test_inputs(root: Path, test_file: str, changed: set[str] | None) -> list[str]:
    """The test file, the changed `.py` files it imports, then the changed `conftest.py` files at or above its folder."""
    out = [test_file]
    f = root / test_file
    if changed is None or not test_file.endswith(".py") or not f.is_file():
        return out
    try:
        names = _imported_names(f)
    except (SyntaxError, ValueError, OSError):
        return out
    for c in sorted(changed):
        if c.endswith(".py") and c != test_file and Path(c).name != "conftest.py" and (root / c).is_file() \
                and (module_name(root, root / c) in names or Path(c).stem in names):
            out.append(c)
    folder = Path(test_file).parent
    out += sorted(c for c in changed if Path(c).name == "conftest.py" and (Path(c).parent == folder or Path(c).parent in folder.parents))
    return out


def changed_after(root: Path, files: list[str], when: float) -> str | None:
    """The first file whose mtime is later than `when`, or that is missing; None when every file is older."""
    for rel in files:
        try:
            if (root / rel).stat().st_mtime > when:
                return rel
        except OSError:  # a missing file counts as changed
            return rel
    return None


def outdated_failure(root: Path, test_file: str, when: float, changed: set[str] | None) -> str | None:
    """The file that changed after a run at `when` (the test file, a conftest, an imported changed module), else None."""
    return changed_after(root, test_inputs(root, test_file, changed), when)


WARNING_CAP = 2000  # characters of one warning line


def warning_rows(value: object) -> list[str]:
    """The `- WARNING:` lines for a summary's warning: a str is one line, a list one per item, any other value as JSON."""
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        return [f"- WARNING: {text[:WARNING_CAP]}{' (truncated)' if len(text) > WARNING_CAP else ''}"]
    if isinstance(value, (list, tuple)):
        return [r for item in value for r in warning_rows(item if isinstance(item, str) else str(item))]
    if not value:  # None, False, 0, empty containers
        return []
    try:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        text = str(value)
    return warning_rows(text)


def _summary_rows(d: dict[str, Any], root: Path | None, changed: set[str] | None, base_skips: set[str] | None = None) -> tuple[list[str], int]:
    failed = d.get("failures") or d.get("failed_tests") or []
    skipped = d.get("skipped_tests") or []
    started = _num(d.get("started"))  # a summary without a start time is never outdated
    stale: dict[str, str | None] = {}  # test file -> the file that changed after the run
    old: list[tuple[str, str]] = []
    cur: list[Any] = []
    for t in failed:
        tf = str(t).split("::", 1)[0] if "::" in str(t) else ""
        if root is not None and started is not None and tf:
            if tf not in stale:
                stale[tf] = outdated_failure(root, tf, started, changed)
            why = stale[tf]
            if why:
                old.append((str(t), why))
                continue
        cur.append(t)
    total = int(d["failed"]) if isinstance(d.get("failed"), int) else len(failed)
    nfail = max(0, total - len(old))
    rows = [f"- passed {d.get('passed', '?')} · failed {total}{f' ({len(old)} outdated)' if old else ''} · skipped {d.get('skipped', len(skipped))}"]
    if d.get("mode") == "fast":
        rows.insert(0, "- full suite not run yet (it runs alongside this review); newest fast run:")
    elif d.get("mode") == "recorded":  # a run recorded outside run_tests is no full run (#593)
        rows.insert(0, f"- recorded {d.get('scope') or 'external'} run outside run_tests (`{d.get('recorded') or '?'}`), not the full suite:")
    rows += [f"- OUTDATED: {t} ({f} changed after this run; the full suite decides)" for t, f in old[:OUTDATED_LINES]]
    rows += [f"- FAILING: {t}" for t in cur[:30]]
    rows += [f"- SKIPPED: {t}{' (base skips too)' if base_skips and t in base_skips else ''}" for t in skipped[:30]]
    rows += warning_rows(d.get("warning"))
    return rows, nfail


def _started(d: dict[str, Any]) -> float | None:
    return _num(d.get("started"))


def _run_key(r: dict[str, Any]) -> tuple[Any, ...]:
    return (r.get("started"), r.get("mode"), r.get("passed"), r.get("failed"), r.get("skipped"), r.get("task"))


def full_and_newer(runs: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """The newest full run with a result (a recorded run is none, #593) and the distinct runs newer than it: timed ones started
    after it, newest first, then untimed ones (or any run when the full run is untimed) listed before it, in list order."""
    fulls = [r for r in runs if isinstance(r, dict) and r.get("mode") == "full" and not r.get("recorded") and _has_result(r)]
    if not fulls:
        return None, []
    full = max(fulls, key=lambda r: s if (s := _started(r)) is not None else float("-inf"))  # first of equals
    t0 = _started(full)
    pos = next(i for i, r in enumerate(runs) if r is full)
    timed: list[dict[str, Any]] = []
    untimed: list[dict[str, Any]] = []
    for i, r in enumerate(runs):
        if not isinstance(r, dict) or r is full:
            continue
        if t0 is not None and (sr := _started(r)) is not None:
            if sr > t0:
                timed.append(r)
        elif i < pos and _run_key(r) != _run_key(full):
            (timed if _started(r) is not None else untimed).append(r)
    timed.sort(key=lambda r: -(_started(r) or 0.0))
    newer: list[dict[str, Any]] = []
    keys: set[tuple[Any, ...]] = set()
    for r in timed + untimed:
        k = _run_key(r)
        if k not in keys:
            keys.add(k)
            newer.append(r)
    return full, newer


def _run_label(r: dict[str, Any]) -> str:
    if r.get("mode") == "recorded":
        return f"recorded {r.get('scope') or 'external'}"
    return f"recorded {r.get('mode')}" if r.get("recorded") else str(r.get("mode"))


def _run_counts(r: dict[str, Any]) -> str:
    err = f"; error: {clip_text(str(r['error']), 120)}" if r.get("error") else ""
    return f"{r.get('passed', 0)} passed, {r.get('failed', 0)} failed, {r.get('skipped', 0)} skipped{err}"


def read_test_summary(path: Path, root: Path | None = None, changed: set[str] | None = None,
                      runs: list[dict[str, Any]] | None = None, ledger: Path | None = None, base_skips: set[str] | None = None) -> tuple[str, int]:
    full, newer = full_and_newer(runs or [])  # the full run is the result, whatever ran later (#593)
    if full is None and not path.is_file():
        return "- no test summary recorded (`run_tests.py --full` runs alongside this review)", 0
    d = load_summary(path) if path.is_file() else None
    if d is not None and root is not None:
        d = norm_summary(d, root)
    if full is not None and not (d is not None and d.get("error")):
        return _full_run_text(full, newer, root, changed, ledger, base_skips)
    if d is None:
        return "- test summary unreadable", 0
    if not d.get("error"):  # a summary without `error` reads as before
        rows, nfail = _summary_rows(d, root, changed, base_skips)
        return "\n".join(rows), nfail
    err = clip_text(str(d["error"]), 200)
    if killed(d):
        rows, nfail = [f"- killed run, no result: {err}"], 0
    else:
        rows, nfail = [f"- run without a result: {err}", f"- FAILING: {err}"], 1
    rows += warning_rows(d.get("warning"))  # the behind-main hint rides on the errored run too
    best = full if full is not None else next((r for r in (runs or []) if isinstance(r, dict) and _has_result(r)), None)
    if best is not None:
        more, n2 = _summary_rows(norm_summary(best, root) if root is not None and best is full else best, root, changed, base_skips)
        rows += ["- newest run with a result:"] + more
        nfail += n2
        if full is not None:
            rows += _newer_and_after(full, [r for r in newer if _run_key(r) != _run_key(d)], ledger)
    return "\n".join(rows), nfail


def _newer_and_after(full: dict[str, Any], newer: list[dict[str, Any]], ledger: Path | None) -> list[str]:
    rows: list[str] = []
    if len(newer) == 1:
        rows.append(f"- newer {_run_label(newer[0])} run (not the full run's result): {_run_counts(newer[0])}")
    elif newer:
        rows.append(f"- {len(newer)} newer runs (not the full run's result), newest {_run_label(newer[0])}: {_run_counts(newer[0])}")
    try:
        import finish  # lazy
        after = finish.commits_after_full(ledger) if ledger is not None else []
    except Exception:  # noqa: BLE001
        after = []
    if after:
        rows.append(f"- committed after this full run: {', '.join(after)} (it does not cover them; rerun run_tests --full)")
    return rows


def _full_run_text(full: dict[str, Any], newer: list[dict[str, Any]], root: Path | None, changed: set[str] | None, ledger: Path | None,
                   base_skips: set[str] | None = None) -> tuple[str, int]:
    rows, nfail = _summary_rows(norm_summary(full, root) if root is not None else full, root, changed, base_skips)
    rows += _newer_and_after(full, newer, ledger)
    return "\n".join(rows), nfail


def outdated_incidents(root: Path, entries: list[dict[str, Any]], changed: set[str] | None) -> list[tuple[dict[str, Any], str]]:
    """run_tests test-failure incidents whose test inputs changed after they were logged; agent-logged ones never."""
    out: list[tuple[dict[str, Any], str]] = []
    for e in entries:
        epoch = e.get("epoch")
        if is_ruling(e) or e.get("kind") != "test-failure" or e.get("agent") != "run_tests" or _num(epoch) is None or e.get("file") in ("", "-"):  # a resolve record is never outdated
            continue
        why = outdated_failure(root, str(e["file"]), float(_num(epoch) or 0.0), changed)
        if why:
            out.append((e, why))
    return out


def render_item(root: Path, it: Item, shown: set[tuple[str, int]], idx: str) -> str:
    out = [f"### {idx} {it.title}"] + ([f"checker: {it.checker}"] if it.checker else [])
    if it.body:
        out.append(it.body)
    if it.file and it.file != "-":  # "-" means no file
        key = (it.file, it.line)
        if key in shown:
            out.append("(excerpt shown with the item for the same location)")
        else:
            shown.add(key)
            out.append(fence(excerpt(root, it.file, it.line)))
    return "\n".join(out) + "\n"


def cap_text(s: str, limit: int, note: str = "(truncated)") -> str:
    if len(s) <= limit:
        return s
    return s[: max(0, limit - len(note) - 1)].rstrip() + "\n" + note


N_TOKEN, CUT_TOKEN = "@@N@@", "@@CUT@@"  # placeholders of the packet head, filled once the packet is assembled
SPEC_CHARS = 6000  # cap on an inline packet's spec section (#130)
SINCE_CHARS = 8000  # cap on section 0e, the delta since the reviewed head (#1570)
PREVIOUS_CHARS = 4000  # cap on the earlier review rounds section (#130)
COVERAGE_CHARS = 3000  # cap on a plan packet's coverage section (#144)


def spec_text(plan: Plan) -> str:
    """The spec without its Review Focus section (section 7 shows that), headings two levels down under section 0."""
    lines = list(plan.lines)
    for idx, lvl, _title, _end in plan.headings:  # unfenced headings only
        lines[idx] = "#" * min(6, lvl + 2) + lines[idx].lstrip()[lvl:]
    drop = plan.review_focus_span()  # the section review_focus() shows
    if drop:
        lines = lines[:drop[0]] + lines[drop[1]:]
    return "\n".join(lines).strip()


RULING_LINE = re.compile(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)?(?:\*\*)?Ruling\b[^:\n]{0,40}:")


def marked_cap(s: str, limit: int, what: str, path: Path | str) -> tuple[str, list[str]]:
    """S cut to LIMIT chars ending `(truncated: WHAT cut at LIMIT of N characters; read PATH in full)`, plus its note."""
    if len(s) <= limit:
        return s, []
    return (cap_text(s, limit, f"(truncated: {what} cut at {limit} of {len(s)} characters; read {path} in full)"),
            [f"{what} cut at {limit} of {len(s)} characters (read {path} in full)"])


def spec_section(plan: Plan, spec: Path, limit: int = SPEC_CHARS) -> tuple[str, list[str]]:
    """Section 0's text and its cut notes: the spec's `Ruling:` lines go first (from the last one back, one marker where
    the first cut one stood), then the text from its end; both markers name `spec` to read in full."""
    text = spec_text(plan) or "(empty spec)"
    if len(text) <= limit:
        return text, []
    lines = text.split("\n")
    idx = [i for i, ln in enumerate(lines) if RULING_LINE.match(ln)]
    notes: list[str] = []
    if idx:
        total = len(idx)
        keep = total
        size = len(text)
        marker = ""  # set in the loop before any use
        while keep >= 0:  # drop rulings from the last one back until text and marker fit
            if keep == total:
                keep -= 1
                size -= len(lines[idx[keep]]) + 1
                continue
            marker = f"(truncated: {total - keep} of {total} ruling lines cut at the spec cap; read {spec} in full)"
            if size + len(marker) + 1 <= limit or keep == 0:
                break
            keep -= 1
            size -= len(lines[idx[keep]]) + 1
        cut = set(idx[keep:])
        out = []
        for i, ln in enumerate(lines):
            if i == idx[keep]:
                out.append(marker)
            if i not in cut:
                out.append(ln)
        text = "\n".join(out)
        notes.append(f"section 0: {total - keep} of {total} ruling lines cut (read {spec} in full)")
    text, more = marked_cap(text, limit, "spec", spec)
    return text, notes + [f"section 0: {n}" for n in more]


def packet_inputs(a: argparse.Namespace) -> tuple[bool, Plan, str]:
    """(inline, plan or spec, earlier rounds text); a ToolError names a missing or contradictory flag."""
    inline = bool(getattr(a, "inline", False))
    spec, previous = getattr(a, "spec", None), getattr(a, "previous", None)
    if inline and not spec:
        raise ToolError("--inline needs --spec FILE (the spec, its rulings and a Review Focus section)")
    if inline and a.plan and not Path(a.plan).is_dir():  # a run folder is the state folder; a file is no plan here (#1575)
        raise ToolError(f"--inline takes --spec in place of --plan; --plan may name only the run folder, got the file {a.plan} (#1575)")
    if spec and not inline:
        raise ToolError("--spec needs --inline")
    if not inline and not a.plan:
        raise ToolError("packet needs --plan, or --inline with --spec")
    if inline and spec and not Path(spec).is_file():
        raise ToolError(f"spec not found: {spec}")
    if previous and not Path(previous).is_file():
        raise ToolError(f"previous rounds not found: {previous}")
    prev = Path(previous).read_text(encoding="utf-8", errors="replace").strip() if previous else ""
    return inline, parse_plan(spec if inline and spec else a.plan), prev


def packet_state(a: argparse.Namespace, root: Path) -> Path:
    """The packet's state folder: the run folder given as `--plan` with `--inline`, else root/.superlite (#1575)."""
    plan = getattr(a, "plan", None)
    if getattr(a, "inline", False) and plan and Path(plan).is_dir():
        return Path(plan)
    return root / ".superlite"


def test_log_text(path: Path) -> str | None:
    """Section 4 text for a `--tests` file that is no summary JSON: its last 40 lines; None for a missing file or a JSON object (#1621)."""
    if not path.is_file():
        return None
    raw = path.read_text(encoding="utf-8", errors="replace")
    try:
        if isinstance(json.loads(raw), dict):
            return None
    except ValueError:
        pass
    body = "\n".join(raw.splitlines()[-40:])[-3000:]  # cut from the front
    return f"- test result from {path} (given with --tests; not a sl run_tests summary, so the packet cannot check it):\n{fence(body)}"


def seen_failing(entries: list[dict[str, Any]]) -> list[str]:
    """Names of run_tests test failures whose location is resolved now, in log order without duplicates (#1621)."""
    done = superseded(entries)
    names: list[str] = []
    for e in entries:
        if (e.get("agent") != "run_tests" or e.get("kind") != "test-failure" or (e.get("file", ""), e.get("line", 0)) not in done
                or str(e.get("resolution", "")).lower() in RESOLVED):  # a resolved row only closes its location, it names no test (#1621)
            continue
        name = str(e.get("context", "")).split(": ", 1)[0]
        if name and "::" not in name:  # run_tests writes `<test name>: <message>` without the file, so prefix it (#1621)
            name = f"{e.get('file', '')}::{name}"
        if name and name not in names:
            names.append(name)
    return names


def stale_previous(previous: str, sl: Path) -> str:
    """The warning when the findings ledger changed after the `--previous` rounds file was written, else "" (#1443)."""
    if not previous:
        return ""
    import finding_check  # lazy
    ledger = sl / finding_check.LEDGER
    try:
        newer = ledger.stat().st_mtime > Path(previous).stat().st_mtime
    except OSError:  # no ledger: nothing to compare
        return ""
    if not newer:
        return ""
    return (f"warning: --previous {previous} is older than the findings ledger {ledger} (a findings route or dismiss ran after it was written): "
            f"write it again with sl findings rounds --plan PLAN --out {previous}, then rebuild the packet (#1443)")


def cut_files(text: str) -> set[str]:
    """Files a rendered excerpt section leaves out (`Left out: ...` line) or truncates (`(truncated: ...; read <file> in full)`)."""
    out: set[str] = set()
    for ln in text.splitlines():
        if ln.startswith("Left out: "):
            out.update(x.strip() for x in ln[len("Left out: "):].split(",") if x.strip())
        elif ln.startswith("(truncated: "):
            m = re.search(r"; read (.+) in full\)$", ln)
            if m:
                out.add(m.group(1))
    return out


def head_cut_entries(cuts: list[str], must_read: list[str]) -> list[str]:
    """The head's Cut entries: other entries in order, the `section 8 truncated: ` files merged into one entry at the
    first one's place, without the files the `Read in full` line already names (#1085)."""
    pre = "section 8 truncated: "
    files = [c[len(pre):] for c in cuts if c.startswith(pre) and c[len(pre):] not in must_read]
    out: list[str] = []
    placed = False
    for c in cuts:
        if not c.startswith(pre):
            out.append(c)
        elif not placed:
            placed = True
            if files:
                out.append(pre + ", ".join(files))
    return out


def cut_code_files(text: str) -> list[str]:
    """Changed code files a rendered excerpt section cuts: `cut_files` without test files and `.md` files, sorted (#819)."""
    return sorted(f for f in cut_files(text) if not is_test_path(f) and not f.endswith(".md"))


def shard_path(out: Path) -> Path:
    """The tests shard next to a packet: `<stem>-tests.md` (#381)."""
    return out.with_name(out.stem + "-tests.md")


RENDER_EXTS = {".png", ".jpg", ".jpeg"}
RENDER_MAX = 20  # images listed in the packet


RENDER_INDEX_LINE = re.compile(r"^\s*(?:[-*+]|\d+[.)])?\s*`?(?P<name>[^`/\\:]+?\.(?:png|jpe?g))`?\s*(?:[:–—-]\s*(?P<cap>.*?))?\s*$", re.IGNORECASE)
RENDER_CAPTION_MAX = 200


def read_render_index(d: Path) -> list[tuple[str, str]]:  # over the lines of index.md
    """Ordered, deduplicated `(image name, caption)` pairs of `<d>/index.md`; `[]` when it is no readable file (#558)."""
    f = d / "index.md"
    try:
        text = f.read_text(encoding="utf-8", errors="replace") if f.is_file() else ""
    except OSError:
        return []
    out: dict[str, str] = {}
    for line in text.splitlines():
        if line.strip().startswith("#"):
            continue
        m = RENDER_INDEX_LINE.match(line)
        if not m or m.group("name").strip() in out:
            continue
        cap = (m.group("cap") or "").strip()
        if len(cap) > RENDER_CAPTION_MAX:
            cap = cap[:RENDER_CAPTION_MAX - 3] + "..."
        out[m.group("name").strip()] = cap
    return list(out.items())


def render_section(root: Path) -> str:  # over the files in .superlite/render
    """The packet's `## Render evidence` section: the screenshots under .superlite/render (only those index.md names, when it does), or "" (#490, #558)."""
    d = root / ".superlite" / "render"
    if not d.is_dir():
        return ""
    imgs = sorted((f for f in d.iterdir() if f.is_file() and f.suffix.lower() in RENDER_EXTS), key=lambda f: f.name)
    if not imgs:
        return ""
    entries = read_render_index(d)
    names = {f.name: f for f in imgs}
    shown = [(names[n], c) for n, c in entries if n in names]
    missing = [n for n, _ in entries if n not in names]
    lines = ["## Render evidence",
             "Open each image with Read and judge the rendered UI against the spec and the Review Focus:"]
    if shown:
        lines += [f"- {f.resolve().as_posix()}" + (f": {c}" if c else "") for f, c in shown[:RENDER_MAX]]
        if len(shown) > RENDER_MAX:
            lines.append(f"- (+{len(shown) - RENDER_MAX} more not listed)")
        other = len(imgs) - len(shown)
        if other:
            lines.append(f"- ({other} other image{'s' if other != 1 else ''} not named in index.md, not listed)")
    else:
        lines += [f"- {f.resolve().as_posix()}" for f in imgs[:RENDER_MAX]]
        if len(imgs) > RENDER_MAX:
            lines.append(f"- (+{len(imgs) - RENDER_MAX} more not listed)")
    if missing:
        lines.append(f"- (index.md names files not found: {', '.join(missing)})")
    return "\n".join(lines) + "\n"


def pin_head(parts: list[str], report: PinReport) -> list[str]:  # the title and status line of a packet whose pin section is open or ruled (#1550)
    if not report.open + report.ruled:
        return parts
    out = list(parts)
    if out[0] == "# Review packet: FAST PATH":
        out[0] = "# Review packet: REVIEW REQUIRED (pin changed)"
    first_h = next((i for i, x in enumerate(out) if x.startswith("## ")), len(out))
    st = next((i for i in range(first_h) if out[i].startswith(("Nothing is open", "Open items: "))), None)  # the cut-diff variant `Nothing is open, but ...` too
    if st is not None and out[st].startswith("Nothing is open:"):
        out[st] = (f"Open items: {report.open} pin file(s) changed after the pin, missing or without a pin point; "
                   f"{report.ruled} ruled (section 0d).")
    elif st is not None:
        out[st] += f" Pin: {report.open} open, {report.ruled} ruled (section 0d)."
    return out


def cmd_packet(a: argparse.Namespace) -> int:
    inline, plan, previous = packet_inputs(a)
    root = Path(a.root).resolve()
    sl = packet_state(a, root)
    since = getattr(a, "since", None)
    if since:
        try:
            ok = subprocess.run(["git", "-C", str(root), "rev-parse", "--verify", "-q", since + "^{commit}"],
                                capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            ok = None
        if ok is None or ok.returncode != 0:
            raise ToolError(f"--since {since} is not a commit (#1570)")
        since = ok.stdout.strip()
    warning = stale_previous(getattr(a, "previous", None) or "", sl)
    if warning:
        print(warning, file=sys.stderr)
    try:
        import render_edit  # lazy
        left = render_edit.applied(sl)
    except Exception:  # noqa: BLE001 | any failure reads as none applied
        left = []
    if left:
        print(f"BLOCKED: render edits still applied: {', '.join(left)}; run sl render_edit restore first")
        return 2
    log = Path(a.log) if a.log else sl / "incidents.jsonl"
    probes = Path(a.probes) if a.probes else sl / "probes"
    out = Path(a.out) if a.out else sl / "review-packet.md"
    tests = Path(a.tests) if a.tests else sl / "test-summary.json"
    cap = int((DEFAULT_TOKENS if a.max_tokens is None else a.max_tokens) * CHARS_PER_TOKEN)  # without --max-tokens it grows with the excerpts below
    inputs = {rel_to(root, p) for p in (getattr(a, "spec", None), getattr(a, "previous", None), out, out.parent / "review-since.diff", shard_path(out)) if p}  # never new files; the packet's own delta and shard files too (#1570)
    fresh = untracked_files(root, inputs) if inline else []
    extra, n_more = fresh[:MAX_UNTRACKED], max(0, len(fresh) - MAX_UNTRACKED)  # two git spawns per file shown

    wait_for_full(tests, a.wait_timeout)
    tests = newest_summary_path(tests)
    summary = load_summary(tests)
    entries = read_incidents(log, root)
    every_entry = entries  # the seen-failing read uses the whole log, before any filter (#1621)
    runs = run_summaries(Path(a.tests) if a.tests else sl / "test-summary.json") or ([summary] if summary else [])
    runs = [norm_summary(r, root) for r in runs]
    base_ok = False
    if a.base:
        try:
            base_ok = subprocess.run(["git", "-C", str(root), "rev-parse", "--verify", "-q", a.base + "^{commit}"],
                                     capture_output=True, timeout=30).returncode == 0
        except (OSError, subprocess.TimeoutExpired):  # git missing or hanging: treat as no base
            base_ok = False
    changed = changed_since(root, a.base) if base_ok else None
    entries, gone_files = split_gone(root, entries, changed)  # incidents on files no longer on disk are left out
    rulings = ledger_rulings(Path(a.ledger) if getattr(a, "ledger", None) else sl / "progress.md")
    ruled_out = [e for e in entries if ruled(e, rulings)]
    entries = [e for e in entries if not ruled(e, rulings)]
    n_all = len(entries)
    entries = [e for e in entries if not stale_in_run(e, runs)]
    gone = outdated_incidents(root, entries, changed)  # run_tests failures whose code changed after the run
    gone_ids = {id(e) for e, _ in gone}
    entries = [e for e in entries if id(e) not in gone_ids]
    n_gone = len(gone)
    n_stale = n_all - len(entries) - n_gone  # outdated ones are counted on their own line, not as stale
    items = incident_items(entries) + read_probe_failures(probes)
    if not inline:  # probe coverage needs plan tasks; an inline build ran no probes (#130)
        items += uncovered_items(plan, root, entries)
    if changed is not None:
        items += claimed_fix_items(entries, changed, root)
    mismatches, n_checked = ([], 0) if inline else check_interfaces(plan, root, None, committed_tasks(Path(a.ledger) if getattr(a, "ledger", None) else sl / "progress.md"))
    for m in mismatches:
        items.append(Item("contract", (2, m.file, m.line, m.msg), f"{m.file}:{m.line}  part1 {m.task}",
                          f"- {m.msg}", m.file, m.line, "pt_review contract check (tool)", True))
    items.sort(key=lambda i: i.rank)
    counts = {s: sum(1 for i in items if i.section == s) for s in ("incidents", "probes", "uncovered", "contract", "claimed")}
    skips_at_base = base_skipped(Path(a.tests) if a.tests else sl / "test-summary.json", a.base)
    tests_text, nfail = read_test_summary(tests, root, changed, runs, Path(a.ledger) if getattr(a, "ledger", None) else sl / "progress.md", skips_at_base)
    log_text = test_log_text(Path(a.tests)) if a.tests else None
    if log_text is not None:  # a log file is shown, never read as a summary (#1621)
        tests_text, nfail = log_text, 0
    seen = seen_failing(every_entry)
    if seen:
        tests_text += f"\n- seen failing, then fixed: {len(seen)} test(s): {', '.join(seen[:10])}{f' (+{len(seen) - 10} more)' if len(seen) > 10 else ''}"
    if skips_at_base is None and "- SKIPPED: " in tests_text:
        print(f"note: skipped tests not compared with the base; run {Path(__file__).resolve().parent / 'sl'} run_tests --base-skips, then rebuild the packet")
    shown_old = tests_text.count("\n- OUTDATED: ") + tests_text.startswith("- OUTDATED: ")
    seen_loc: set[tuple[Any, ...]] = set()
    for e, why in gone:
        loc = (e.get("file"), e.get("line"))
        if loc in seen_loc or shown_old >= OUTDATED_LINES:
            continue
        seen_loc.add(loc)
        shown_old += 1
        tests_text += f"\n- OUTDATED incident: {e.get('file')}:{e.get('line')} {clip_text(str(e.get('context', '')), 120)} ({why} changed after it)"
    n_open = sum(counts.values()) + (1 if nfail else 0)
    fast = n_open == 0 and not inline  # an inline build had no reviewer, so nothing is verified yet (#130)
    withdrawn = ("a --tests log the packet cannot check" if log_text is not None else "a second pass (--since)" if since else "")
    if fast and withdrawn:  # a text log or a second pass has no checked result, so nothing is verified (#1621, #1570)
        fast = False
    tool_only = not fast and not inline and not nfail and not withdrawn and all(i.tool for i in items)  # every open item is a tool check, none an agent finding or a red test (#12)

    seams = cross_package_calls(root)
    seam_text = "\n".join(seams) if seams else "- none"
    cuts: list[str] = []  # every cut of the packet, named in its head and on stdout (#591)
    if len(seam_text) > 5000:
        seam_text = cap_text(seam_text, 5000, f"- (+ more calls omitted; {len(seams)} total)")
        cuts.append(f"section 5: {len(seams)} seam calls, some omitted")
    focus = plan.review_focus() or "(plan has no Review Focus section)"  # never cut
    ranges = run_ranges(root, a.base)  # one range resolution for the stat and the hunks (#113)
    diff = git_diff_stat(root, a.base, ranges, extra)  # never cut
    if n_more:  # the note survives the stat cap
        diff += f"\n(+{n_more} more untracked files not shown)"
    hot: list[str] = []  # hot-spot files: those the ranked items point at, in rank order
    for it in items:
        rel = rel_to(root, root / it.file) if it.file else None
        if rel and rel not in hot:
            hot.append(rel)
    ex_budget = ex_init = max(2000, cap // 3)
    got = changed_diffs(root, a.base, hot, ranges, extra)
    if got is not None and a.max_tokens is None:  # the default scales with the changed code, up to AUTO_MAX_TOKENS (#80)
        rest = cap - ex_budget
        ex_budget = min(max(ex_budget, excerpt_need(got[1])), int(AUTO_MAX_TOKENS * CHARS_PER_TOKEN) - rest)
        cap = rest + ex_budget
    raw_ex = render_excerpts(*got, budget=ex_budget, hot=hot) if got is not None else "- (not a git repository)"
    shown_diffs = got  # what section 8 renders from, to shrink it again when the packet is over the cap
    shard = shard_path(out)
    shard_text, shard_line = "", ""
    if got is not None and any(is_test_path(f) for f in cut_files(raw_ex)):  # a changed test file would not show in full: all go to the shard (#381)
        t_changed = [f for f in got[0] if is_test_path(f)]
        t_diffs = [(f, ln) for f, ln in got[1] if is_test_path(f)]
        n_diffs = [(f, ln) for f, ln in got[1] if not is_test_path(f) or f in hot]  # hot test files stay in section 8 too (#80)
        if a.max_tokens is None:  # recompute the auto budget from the non-test files
            rest = cap - ex_budget
            ex_budget = min(max(ex_init, excerpt_need(n_diffs)), int(AUTO_MAX_TOKENS * CHARS_PER_TOKEN) - rest)
            cap = rest + ex_budget
        raw_ex = render_excerpts([f for f in got[0] if not is_test_path(f) or f in hot], n_diffs, budget=ex_budget, hot=hot)
        shown_diffs = ([f for f in got[0] if not is_test_path(f) or f in hot], n_diffs)
        shard_cap = int((AUTO_MAX_TOKENS if a.max_tokens is None else a.max_tokens) * CHARS_PER_TOKEN)
        shard_head = ("# Review packet shard: test files\n"
                      f"packet: {out.absolute()}\n"
                      "This file is part of the review packet: the full diffs of the changed test files.\n"
                      f"This shard has {N_TOKEN} lines and ends with `End of shard ({N_TOKEN} lines)`; when one Read stops early, Read on with an offset.\n\n"
                      "## 9. Test files (full diffs)\n")
        shard_cap -= 120  # room for the End line (#1582)
        shard_text = cap_text(shard_head + render_excerpts(t_changed, t_diffs, per_file=10**9,
                                                           budget=max(0, shard_cap - len(shard_head)), hot=t_changed), shard_cap).rstrip("\n")
        shard_n = shard_text.count("\n") + 1 + 2  # the blank line and the End line
        shard_text = shard_text.replace(N_TOKEN, str(shard_n), 2) + f"\n\nEnd of shard ({shard_n} lines)\n"  # only the head's two tokens
        shard_line = (f"Tests shard: {len(t_changed)} changed test file(s) are not in section 8 "
                      f"(truncated: test diffs over the size limit; read {shard.absolute()} in full); "
                      f"it has {shard_n} lines: read it to its End line")

    import findings  # lazy
    front: list[str] = []  # an inline build's spec, then earlier review rounds (#130)
    if inline:
        spec_body, spec_notes = spec_section(plan, Path(a.spec).absolute(), SPEC_CHARS)
        front += ["## 0. Spec", spec_body, ""]
        cuts += spec_notes
    prev_path = Path(a.previous).absolute() if previous else sl / "findings.jsonl"
    if since and not previous:  # a second pass reads the rounds from the findings ledger (#1570)
        try:
            import finding_check  # lazy
            rows = finding_check.load(sl)
            previous = findings.rounds_text(rows, root) if rows else ""
        except Exception:  # noqa: BLE001 | an import or read error counts as no rows
            previous = ""
    if previous:
        prev_body, prev_notes = marked_cap(previous, PREVIOUS_CHARS, "earlier rounds", prev_path)
        front += ["## 0b. Earlier review rounds (findings and their fixes)", prev_body, ""]
        cuts += [f"section 0b: {n}" for n in prev_notes]
    if not inline:  # a plan's decision-category table; an inline packet's section 0 already shows the spec's (#144)
        from plan_tools import load_coverage  # lazy: plan_tools imports this module
        coverage = load_coverage()
        span = coverage.section_span(plan.lines)
        if span:
            body = "\n".join(plan.lines[span[0] + 1:span[1]]).strip()
            cov_body, cov_notes = marked_cap(body, COVERAGE_CHARS, "coverage", plan.path.absolute())
            front += ["## 0c. Coverage (decision categories from the plan)", cov_body, ""]
            cuts += [f"section 0c: {n}" for n in cov_notes]
    import plan_tools  # lazy: plan_tools imports this module
    pin_src = a.spec if inline else a.plan
    pin_report = plan_tools.pin_section(Path(pin_src), root, a.base, Path(a.ledger) if getattr(a, "ledger", None) else sl / "progress.md") if pin_src else plan_tools.PinReport([], 0, 0)
    front += pin_report.lines  # section 0d after 0c; it counts toward the cap
    since_diff = out.parent / "review-since.diff"
    since_text = ""
    if since:  # section 0e: the delta since the reviewed head, whole in review-since.diff (#1570)
        s_ranges = RunRanges([since], None, frozenset()) if (root / ".git").exists() else None  # a plain range to the working tree: no checkpoint, no moved files (#1570)
        since_text = full_diff(root, since, s_ranges, fresh)
        s_cut, s_notes = marked_cap(git_diff_stat(root, since, s_ranges, extra) + "\n" + since_text, SINCE_CHARS, "since delta", since_diff.absolute())  # the cap covers the stat and the hunks (#1570)
        s_mark = s_cut.rsplit("\n", 1)  # the truncation note is the last line; it stays outside the fence (#1570)
        s_body = fence(s_mark[0]) + "\n" + s_mark[1] if s_notes else fence(s_cut)  # one fence sized for the delta's own backticks
        front += [f"## 0e. Changes since the reviewed head {since[:12]}",
                  "Recheck each earlier finding (section 0b) against this delta; section 8 still shows the whole change.",
                  s_body, ""]
        cuts += [f"section 0e: {n}" for n in s_notes]
    if a.max_tokens is None:  # the default cap grows by these sections, as it does for the excerpts
        cap += len("\n".join(front))
    note = findings.standing_note(sl)  # the lead's standing note, as the worker briefs carry it
    try:  # fail open: a corrections error leaves the packet as it was
        import corrections  # lazy
        corr = corrections.section(root)
    except Exception:
        corr = None
    title = ("FAST PATH" if fast else "REVIEW REQUIRED (inline build)" if inline
             else "REVIEW REQUIRED (tool checks only)" if tool_only else "REVIEW REQUIRED")
    head = [
        f"# Review packet: {title}",
        f"{'spec' if inline else 'plan'}: {plan.path.name}",
        "Answer in one turn: a verdict, then findings as `file:line - problem - fix`. Read the whole packet first; "
        "beyond it, Read only a file a `read <path> in full` marker or the Cut line names, the Render evidence images "
        "and what your brief names. Anything marked unverified is judged from its excerpt or listed as a finding.",
        f"This packet has {N_TOKEN} lines and ends with `End of packet ({N_TOKEN} lines)`; when one Read stops early, Read on with an offset. "
        "An APPROVED that leaves lines unread is `Verdict: APPROVED (partial: lines A-B not read)`.",
        CUT_TOKEN,  # the Cut line, or nothing
        ("Nothing is open: no open incidents, probe failures, unverified categories, contract mismatches or "
         "failing tests. Reply with a short APPROVED once you read it all." if fast else
         f"Open items: {n_open} (incidents {counts['incidents']}, probe failures {counts['probes']}, "
         f"unverified categories {counts['uncovered']}, contract mismatches {counts['contract']}, claimed fixes {counts['claimed']}, "
         f"failing tests {nfail}). Excerpts are +-12 lines."),
        *([shard_line] if shard_line else []),
        *([f"Nothing is open, but {withdrawn} is the only result: the fast path does not apply; review it."] if withdrawn and n_open == 0 and not inline else []),
        *([f"Second pass: section 0e holds the changes since the reviewed head {since[:12]}; recheck every earlier finding against them."] if since else []),
        *(["No earlier findings given: pass --previous F (sl findings rounds --plan P --out F writes it)."] if since and not previous else []),
        *(["Every open item comes from a tool check (its `checker:` line), none from an agent finding: "
           "confirm or dismiss each from its excerpt, one line why per dismissal; nothing is approved unread."] if tool_only else []),
        *(["Inline build: no package reviewer, probe or contract check ran, so nothing below is verified. Review the "
           "diff and the new files against the spec (section 0) and the Review Focus; list every defect as a finding."]
          if inline else []),
        "",
        *(["## Standing note", "", *note, ""] if note else []),  # never cut: part of the head
        *([corr, ""] if corr else []),  # never cut: part of the head
        *front,
    ]
    render = [render_section(root)] if render_section(root) else []  # after the Review Focus section

    def tail_of(excerpts: str) -> list[str]:
        return ["## 4. Test summary", tests_text, "",
                "## 5. Cross-package seams (calls from one package into another)", seam_text, "",
                "## 6. Diff stat", fence(diff), "",
                "## 7. Review Focus", focus, "",
                *render,
                "## 8. Source excerpts (changed hunks of the hot-spot files)", excerpts, ""]
    excerpts = raw_ex
    tail = tail_of(excerpts)
    names = list(dict.fromkeys(e["file"] for e in gone_files))
    ruled_locs = list(dict.fromkeys(f"{e['file']}:{e.get('line')}" for e in ruled_out))
    ruled_names = ", ".join(ruled_locs[:5]) + (f", +{len(ruled_locs) - 5} more" if len(ruled_locs) > 5 else "")
    gone_names = ", ".join(names[:5]) + (f", +{len(names) - 5} more" if len(names) > 5 else "")
    sec_titles = {
        "incidents": "## 1. Open incidents (repeated file:line first, then unresolved, then low confidence)"
                     + (f"\ndropped {n_stale} stale test-failure incident(s)" if n_stale else "")
                     + (f"\nmoved {n_gone} outdated test-failure incident(s) to section 4" if n_gone else "")
                     + (f"\nleft out {len(gone_files)} incident(s) on files no longer on disk: {gone_names}" if gone_files else "")
                     + (f"\nleft out {len(ruled_out)} incident(s) a ledger Ruling: names: {ruled_names}" if ruled_out else ""),
        "probes": "## 2. Probe results: failures still open and unverified categories",
        "claimed": "## 3b. Claimed fixes not on disk (a reviewer logged these fixed, the file is unchanged since base)",
        "contract": ("## 3. Contract check: not run (inline build)" if inline else
                     f"## 3. Contract check: real signatures vs the plan's Produces ({n_checked} checked, "
                     f"{len(mismatches)} mismatch(es))"),
    }
    fixed_len = len("\n".join(head + tail)) + 400 + sum(len(t) + 40 for t in sec_titles.values())
    if fixed_len > cap and shown_diffs is not None:  # over the cap only section 8 shrinks; the stat and the Review Focus stay whole (#591)
        excerpts = render_excerpts(*shown_diffs, budget=max(0, len(raw_ex) - (fixed_len - cap)), hot=hot)
        tail = tail_of(excerpts)
        fixed_len = len("\n".join(head + tail)) + 400 + sum(len(t) + 40 for t in sec_titles.values())
    budget = max(cap - fixed_len, 3000)  # floor: a cut-proof stat and focus must not push every open item out of sections 1-3
    chosen: list[tuple[Item, str]] = []
    used, shown = 0, set()
    omitted = {s: 0 for s in counts}
    stopped = False
    for n, it in enumerate(items, 1):
        text = render_item(root, it, shown, f"[{n}]")
        if stopped or (used + len(text) > budget and chosen):  # the first item always fits
            stopped = True
            omitted[it.section] += 1
            continue
        chosen.append((it, text))
        used += len(text)
    parts = list(head)
    for sec in ("incidents", "probes", "contract", "claimed"):
        parts.append(sec_titles[sec])
        sec_items = [t for it, t in chosen if it.section == sec or (sec == "probes" and it.section == "uncovered")]
        parts.extend(sec_items or ["- none\n"])
        om = omitted[sec] + (omitted["uncovered"] if sec == "probes" else 0)
        if om:
            parts.append(f"- ({om} lower-ranked item(s) omitted to stay within the size cap)\n")
    parts.extend(tail)
    if sum(omitted.values()):
        cuts.append(f"sections 1-3: {sum(omitted.values())} lower-ranked item(s) omitted")
    if excerpts.startswith("Left out: "):
        cuts.append("section 8 " + "left out: " + excerpts.split("\n", 1)[0][len("Left out: "):])
    for ln in excerpts.splitlines():
        mt = re.match(r"\(truncated: .*; read (.+) in full\)$", ln)
        if mt:
            cuts.append(f"section 8 truncated: {mt.group(1)}")
    cut_code = cut_code_files(excerpts)  # code files whose diff section 8 cut: never the fast path (#819)
    if fast and cut_code:
        fast = False  # tool_only stays as computed above
        parts = [("# Review packet: REVIEW REQUIRED (code diffs cut)" if i == 0 else
                  "Nothing is open, but section 8 cut the diff of changed code files: read each file the `Read in full` line above names, "
                  "then review it; the fast path does not apply." if x.startswith("Nothing is open:") else x)
                 for i, x in enumerate(parts)]
    pin_title = parts[0]
    parts = pin_head(parts, pin_report)
    if parts[0] != pin_title:  # the pin withdrew the fast path
        fast = False
    head_cuts = head_cut_entries(cuts, cut_code)
    cut_line = (f"Cut to fit the size cap: {'; '.join(head_cuts)}" if head_cuts else None)
    if cut_code:
        cut_line = (cut_line + "\n" if cut_line else "") + ("Read in full before your verdict (section 8 cut their diff; read each to its end, with offsets when one Read stops early): "
                                                            + ", ".join(cut_code))
    parts = [cut_line if x == CUT_TOKEN else x for x in parts]
    body = "\n".join(x for x in parts if x is not None).rstrip("\n")
    n_lines = body.count("\n") + 1 + 2  # the blank line and the End line; the N digits add no line
    n_at = next(i for i, x in enumerate(head) if N_TOKEN in x)  # the packet-size line, ahead of the spec, rounds and coverage in `front`
    parts = [x.replace(N_TOKEN, str(n_lines)) if i == n_at and x is not None else x for i, x in enumerate(parts)]  # that line only: a spec, round or excerpt holding the token stays as is
    body = "\n".join(x for x in parts if x is not None).rstrip("\n")
    text = body + f"\n\nEnd of packet ({n_lines} lines)\n"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8", newline="\n")
    if getattr(a, "full_diff", False):  # the whole diff, unclipped, next to the packet; no stdout line
        (out.parent / "review-full.diff").write_text(full_diff(root, a.base, ranges, fresh), encoding="utf-8", newline="\n")
    print(f"wrote {out} ({len(text)} chars, ~{int(len(text) / CHARS_PER_TOKEN)} tokens) - "
          f"{'FAST PATH' if fast else f'{n_open + pin_report.open} open item(s)'}{', inline build' if inline else ''}"
          f"{f', {len(cut_code)} cut code diff(s)' if cut_code else ''}")
    for note in cuts:
        print(f"cut: {note}")
    if len(text) > cap:  # the packet stays whole: only section 8 shrank
        print(f"packet over the size cap by {len(text) - cap} chars (the diff stat and the Review Focus are never cut)")
    if shard_text:
        shard.write_text(shard_text, encoding="utf-8", newline="\n")
        print(f"wrote {shard.absolute()} ({len(shard_text)} chars) - test files, full diffs")
    else:  # no shard now: an earlier round's shard must not survive
        shard.unlink(missing_ok=True)
    if since:
        since_diff.write_text(since_text, encoding="utf-8", newline="\n")
        print(f"wrote {since_diff.absolute()} ({len(since_text)} chars) - changes since {since[:12]}")
    else:  # an earlier round's delta must not survive
        since_diff.unlink(missing_ok=True)
    try:  # git missing or hanging: no reviewed-head line
        head_sha = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=30) if (root / ".git").exists() else None
    except (OSError, subprocess.TimeoutExpired):
        head_sha = None
    if head_sha is not None and head_sha.returncode == 0:
        try:
            dirty = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "-z"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            dirty = None
        outside = [r for r in dirty.stdout.split("\0") if r and not r[3:].startswith(".superlite/")] if dirty is not None and dirty.returncode == 0 else []
        print(f"reviewed head: {head_sha.stdout.strip()}"
              f"{' (the tree has uncommitted changes, which a later --since <sha> shows again)' if outside else ''}")
    if pin_report.lines:  # the last stdout line
        print(f"pin: {pin_report.files} file(s), {pin_report.open} open, {pin_report.ruled} ruled"
              f"{'; FAST PATH withdrawn: REVIEW REQUIRED (pin changed)' if parts[0] != pin_title else ''}")
    return 0


# --------------------------------------------------------------------------- CLI


def _positive_int(v: str) -> int:
    n = int(v)
    if n <= 0:
        raise argparse.ArgumentTypeError("must be a positive number of tokens")
    return n


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="pt_review.py", description="Review-side plan tools.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("adapter", "packet", "contract"):
        sp = sub.add_parser(name)
        sp.add_argument("--plan", required=name != "packet")  # packet checks it itself: --inline takes --spec instead
        sp.add_argument("--root", default=".")
        if name == "adapter":
            sp.add_argument("--out")
        elif name == "packet":
            sp.add_argument("--log")
            sp.add_argument("--probes")
            sp.add_argument("--ledger", help="plan ledger whose `- Ruling:` lines leave incidents out (default .superlite/progress.md)")
            sp.add_argument("--out")
            sp.add_argument("--max-tokens", type=_positive_int, default=None,
                            help="packet size cap; default 20000, grown to fit every changed file's hunks up to 60000")
            sp.add_argument("--tests", help="test summary JSON (default .superlite/test-summary.json)")
            sp.add_argument("--wait-timeout", type=float, default=600.0,
                            help="seconds to wait for an older in-flight full run (default 600)")
            sp.add_argument("--base", help="git ref for the diff stat and source excerpts (default: the root commit)")
            sp.add_argument("--inline", action="store_true",
                            help="inline build: never the fast path, the spec as section 0, untracked files in the diff")
            sp.add_argument("--spec", help="with --inline: spec, rulings and Review Focus (markdown), in place of --plan")
            sp.add_argument("--since", help="reviewed head of an earlier round: section 0e shows the diff from it; review-since.diff holds it whole")
            sp.add_argument("--previous", help="earlier review rounds' findings and fixes (markdown), as section 0b")
            sp.add_argument("--full-diff", action="store_true",
                            help="also write the run's whole diff, unclipped, to review-full.diff next to --out")
        else:
            sp.add_argument("--seam", help="Ta,Tb: run parts 1-3 for that seam")
            sp.add_argument("--after", help="Tn: close the seam incidents that await Tn when their consumer tests now pass (exclusive with --seam)")
            sp.add_argument("--ledger", help="run ledger whose `- commit Tn <sha>` lines mark removing tasks committed (default <root>/.superlite/progress.md)")
            sp.add_argument("--log", help="append a verified/incident entry to this JSONL log "
                                          "(--seam default: <root>/.superlite/incidents.jsonl)")
            sp.add_argument("--timeout", type=float, default=300.0, help="consumer test timeout, seconds")
    return ap


def main(argv: list[str]) -> int:
    try:
        a = build_parser().parse_args(argv)
    except SystemExit as e:
        return int(e.code) if isinstance(e.code, int) else 2
    if getattr(a, "plan", None) and Path(a.plan).is_dir() and not (a.cmd == "packet" and getattr(a, "inline", False)):  # a run folder becomes its plan file (#1575)
        import plan_tools  # lazy: plan_tools imports this module
        try:
            a.plan = str(plan_tools.resolve_plan(a.plan))
        except plan_tools.PlanError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
    plan_arg = getattr(a, "plan", None) or getattr(a, "spec", None)
    IMPORT_ROOTS[:] = pyroots.import_roots(Path(getattr(a, "root", None) or ".").resolve(), str(Path(plan_arg).resolve()) if plan_arg else None)
    try:
        return {"adapter": cmd_adapter, "packet": cmd_packet, "contract": cmd_contract}[a.cmd](a)
    except ToolError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            if isinstance(stream, io.TextIOWrapper):
                stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    sys.exit(main(sys.argv[1:]))
