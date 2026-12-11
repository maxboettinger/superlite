#!/usr/bin/env python3
"""Decision coverage for brainstorming's pass: the category list, the `## Coverage` table check, the skeleton.

    coverage.py [--root DIR]                  print the skeleton table, every row open
    coverage.py check FILE [--root DIR]       print the COVERAGE: and NOTE: lines lint would; exit 1 on a COVERAGE: line

`**Coverage:** compact` (a plan without a stored-data migration): only the rows that apply, plus every COMPACT_KEEP row
as n/a; a missing row then reads as n/a. A COMPACT_KEEP row missing or not n/a runs the full check.
Library, used by `plan_tools lint` and the review packet: categories, coverage_off, coverage_compact, section_span, check, skeleton.
Stdlib only.
"""
import argparse
import re
import sys
from pathlib import Path

from superlite.core.harness import PLUGIN_ROOT
from superlite.core.plan import scan_fences

SOURCE = PLUGIN_ROOT / "skills" / "brainstorming" / "coverage.md"
STATES = ("settled", "ruled", "n/a", "spike", "open")
OFF_RE = re.compile(r"^\*\*Coverage:\*\*\s*off\b", re.IGNORECASE)
COMPACT_RE = re.compile(r"^\*\*Coverage:\*\*\s*compact\b", re.IGNORECASE)
COMPACT_KEEP = ("Persistence and migration",)  # n/a in a compact table: it says why no stored data migrates
COMPACT_FULL = ("COVERAGE: **Coverage:** compact needs '{name}' as n/a; a plan that migrates stored data "
                "writes the full table, so every row is checked")
HEADING_RE = re.compile(r"^(#{1,6})\s")
COVERAGE_RE = re.compile(r"^##\s+(?:\d+[.)]?\s+)?coverage", re.IGNORECASE)
SPLIT_RE = re.compile(r"(?<!\\)\|")
NOTE = ("NOTE: no ## Coverage section; brainstorming's coverage pass writes it "
        "(sl coverage prints the table), or set **Coverage:** off")


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("*", "").replace("`", "")).strip().lower()


def split_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    return [c.strip().replace("\\|", "|") for c in SPLIT_RE.split(s)]


def table_rows(lines: list[str], flags: list[bool]) -> list[list[str]]:
    rows = []
    for ln, fenced in zip(lines, flags):
        if fenced or not ln.lstrip().startswith("|"):
            continue
        if re.fullmatch(r"[\s|:-]*", ln):  # separator
            continue
        cells = split_row(ln)
        if norm(cells[0]) == "category":  # header
            continue
        rows.append(cells)
    return rows


def read_lines(text: str) -> list[str]:
    return text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").split("\n")


def categories(root: Path | None = None, source: Path | None = None) -> list[tuple[str, str]]:
    src = Path(source) if source else SOURCE
    out: list[tuple[str, str]] = []
    if src.is_file():
        lines = read_lines(src.read_text(encoding="utf-8"))
        flags, _ = scan_fences(lines)
        start = next((i for i, ln in enumerate(lines) if not flags[i] and ln.strip().lower() == "## categories"), None)
        if start is not None:
            end = next((i for i in range(start + 1, len(lines)) if not flags[i] and re.match(r"#{1,2}\s", lines[i])), len(lines))
            for cells in table_rows(lines[start + 1:end], flags[start + 1:end]):
                if len(cells) >= 2 and cells[0] and cells[1]:
                    out.append((cells[0], cells[1]))
    extra = Path(root if root is not None else Path.cwd()) / ".superlite" / "coverage.md"
    if out and extra.is_file():
        lines = read_lines(extra.read_text(encoding="utf-8"))
        flags, _ = scan_fences(lines)
        seen = {norm(n) for n, _ in out}
        for cells in table_rows(lines, flags):
            if len(cells) >= 2 and cells[0] and norm(cells[0]) not in seen:
                out.append((cells[0], cells[1]))
                seen.add(norm(cells[0]))
    return out


def _switch(text: str, pattern: re.Pattern[str]) -> bool:
    lines = read_lines(text)
    flags, _ = scan_fences(lines)
    return any(not f and pattern.match(ln) for ln, f in zip(lines, flags))


def coverage_off(text: str) -> bool:
    return _switch(text, OFF_RE)


def coverage_compact(text: str) -> bool:
    return _switch(text, COMPACT_RE)


def section_span(lines: list[str]) -> tuple[int, int] | None:
    flags, _ = scan_fences(lines)
    start = next((i for i, ln in enumerate(lines) if not flags[i] and COVERAGE_RE.match(ln)), None)
    if start is None:
        return None
    for i in range(start + 1, len(lines)):
        m = HEADING_RE.match(lines[i])
        if not flags[i] and m and len(m.group(1)) <= 2:
            return (start, i)
    return (start, len(lines))


TABLE = "`| Category | State | Basis |`"


def _state(cells: list[str]) -> tuple[str, str, str]:
    """(state, basis, raw State cell) of a table row; `state: basis` in the State cell counts too."""
    raw = cells[1] if len(cells) > 1 else ""
    basis = cells[2].strip() if len(cells) > 2 else ""
    state = norm(raw)
    head, sep, tail = raw.partition(":")
    if sep and norm(head) in STATES:
        state = norm(head)
        basis = basis or (tail.strip() if norm(tail) else "")  # markup-only tail is no basis
    return state, basis, raw


def check(text: str, task_ids: set[str] | None = None, root: Path | None = None,
          source: Path | None = None, compact: bool = False) -> tuple[list[str], list[str]]:
    """`compact`: a spec's `**Coverage:** compact` (the text's own switch counts too)."""
    if coverage_off(text):
        return [], []
    lines = read_lines(text)
    span = section_span(lines)
    if span is None:
        return [], [NOTE]
    cats = categories(root, source)
    if not cats:
        return [f"COVERAGE: category list not found: {Path(source) if source else SOURCE}"], []
    flags, _ = scan_fences(lines)
    rows = table_rows(lines[span[0] + 1:span[1]], flags[span[0] + 1:span[1]])
    first: dict[str, list[str]] = {}
    for cells in rows:
        first.setdefault(norm(cells[0]), cells)
    issues = []
    if compact or coverage_compact(text):  # the short table holds only when every kept row is n/a
        bad = [n for n, _ in cats if n in COMPACT_KEEP and (first.get(norm(n)) is None or _state(first[norm(n)])[0] != "n/a")]
        issues.extend(COMPACT_FULL.format(name=n) for n in bad)
        compact = not bad
    for name, _ in cats:
        cells = first.get(norm(name))
        if cells is None and compact:
            continue  # compact: a missing row reads as n/a
        if cells is None:
            issues.append(f"COVERAGE: no row for '{name}'; add it as settled, ruled, n/a, spike or open (`sl coverage` prints the {TABLE} table with every row)")
            continue
        state, basis, raw = _state(cells)
        if state not in STATES:
            issues.append(f"COVERAGE: '{name}' has state '{raw}'; use settled, ruled, n/a, spike or open in the State column of a {TABLE} table")
        elif state == "open":
            issues.append(f"COVERAGE: '{name}' is open; ask it or rule it ({basis})")
        elif not basis:
            issues.append(f"COVERAGE: '{name}' is {state} but gives no basis; write it in the Basis column of a {TABLE} table")
        elif state == "spike" and task_ids is not None and not set(re.findall(r"[\w.-]+", basis)) & set(task_ids):
            issues.append(f"COVERAGE: '{name}' is spike but names no task of this plan")
    return issues, []


def skeleton(root: Path | None = None, source: Path | None = None) -> str:
    out = ["| Category | State | Basis |", "|---|---|---|"]
    for name, asks in categories(root, source):
        out.append(f"| {name} | open | {asks.replace('|', chr(92) + '|')} |")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="coverage", description="Decision coverage table and check.",
                                 epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")
    ap.add_argument("--plan", help="accepted and ignored (#336)")  # accepted and ignored (#1346)
    ap.add_argument("--root", default=None)
    ap.add_argument("rest", nargs="*")
    a = ap.parse_args(argv)
    root = Path(a.root) if a.root else None
    if not a.rest:
        sys.stdout.write(skeleton(root))
        return 0
    if a.rest[0] != "check" or len(a.rest) != 2:
        print("usage: coverage [--root DIR] | coverage check FILE [--root DIR]", file=sys.stderr)
        return 2
    f = Path(a.rest[1])
    if not f.is_file():
        print(f"coverage: not found: {a.rest[1]}", file=sys.stderr)
        return 2
    issues, notes = check(f.read_text(encoding="utf-8"), None, root)
    for m in issues + notes:
        print(m)
    return 1 if issues else 0


if __name__ == "__main__":
    sys.exit(main())
