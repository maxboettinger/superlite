#!/usr/bin/env python3
"""Where did an xcodebuild test fail: (file, line, context) sites from the run's output.

    failure_sites.failures(text, root, paths, names) -> [(file, line, context)]

Reads Swift Testing issue lines (`✘ Test NAME recorded an issue at FILE:L:C: MSG`), XCTest error lines
(`FILE:L: error: -[Module.Class method] : MSG`), parallel-testing lines (`Test case 'Suite/name()' failed on ...`)
and the runner's own failed `names` (a crash has none of the others). `file` is relative to `root`, found by
basename (the `paths` the run was limited to win a tie); a site that no file explains is `("-", 0, context)`.
Known issues (`━`) are not failures. Stdlib only; the Swift type scan is testcmd's.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import testcmd  # noqa: E402

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
ISSUE = re.compile(r"^✘ Test (.+?) recorded an issue(?: with .+?)? at (.+?):(\d+):\d+: (.*)$")
XCT = re.compile(r"^(.+?):(\d+): error: -\[(\S+) (\S+)\] : (.*)$")
PARALLEL = re.compile(r"^Test case '(.+)' failed on ")
XCODE_LINE = re.compile(r"^(Test Suite '|Test Case '|Test case '|◇ Test|✔ Test|✘ Test|Failing tests:|\*\* TEST)")
CLASS_METHOD = re.compile(r"^[A-Za-z_]\w*\.[A-Za-z_]\w*(\(\))?$")
MAX_FILES = 20000


def _clean(text: str) -> list[str]:  # lines without ANSI colours and zero-width spaces
    return [ANSI.sub("", ln).replace("​", "").strip() for ln in text.splitlines()]


def _swift_files(root: str, paths: list[str]) -> list[str]:  # root-relative .swift files, the run's own paths first
    out: list[str] = [p.replace("\\", "/") for p in paths if p.endswith(".swift")]
    seen = set(out)
    base = Path(root)
    if not base.is_dir():
        return out
    for dirpath, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in testcmd.NO_SCAN)
        for f in sorted(files):
            if f.endswith(".swift"):
                rel = (Path(dirpath) / f).relative_to(base).as_posix()
                if rel not in seen and len(seen) < MAX_FILES:
                    seen.add(rel)
                    out.append(rel)
    return out


class _Tree:  # the Swift files under root, each read and scanned once
    def __init__(self, root: str, paths: list[str]) -> None:
        self.root = Path(root)
        self.paths = {p.replace("\\", "/") for p in paths}
        self._files: list[str] | None = None  # walked on the first lookup
        self._cache: dict[str, tuple[list[str], list[tuple[str, int, int]]]] = {}

    @property
    def files(self) -> list[str]:  # the walk happens only when a site needs a file
        if self._files is None:
            self._files = _swift_files(str(self.root), sorted(self.paths))
        return self._files

    def read(self, rel: str) -> tuple[list[str], list[tuple[str, int, int]]]:  # (lines, swift_types) of one file, ([], []) when unreadable
        if rel not in self._cache:
            try:
                text = (self.root / rel).read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            self._cache[rel] = (text.splitlines(), testcmd.swift_types(text))
        return self._cache[rel]

    def enclosing(self, rel: str, line: int) -> list[str]:  # names of the types around a line, outermost first
        return [n for n, a, b in self.read(rel)[1] if a <= line <= b]

    def pick(self, written: str, line: int, base: str, suite: str) -> str | None:  # the file a path as printed means
        want = written.replace("\\", "/").split("/")
        best, best_key = None, None
        for rel in self.files:
            got = rel.split("/")
            if got[-1] != want[-1]:
                continue
            tail = 0
            while tail < min(len(got), len(want)) and got[-1 - tail] == want[-1 - tail]:
                tail += 1
            lines, types = self.read(rel)
            has = any(re.search(rf"\bfunc\s+{re.escape(base)}\s*\(", ln) for ln in lines) if base else False
            has_suite = any(n == suite for n, _, _ in types) if suite else False
            key = (rel in self.paths, has_suite, has, tail)
            if best_key is None or key > best_key:
                best, best_key = rel, key
        return best

    def find_func(self, base: str, suite: str) -> tuple[str, int, list[str]] | None:  # (file, line, suite path) of `func base(` inside suite, None when absent
        pat = re.compile(rf"\bfunc\s+{re.escape(base)}\s*\(")
        for rel in sorted(self.files, key=lambda r: r not in self.paths):  # the run's own files first
            lines, _ = self.read(rel)
            for i, ln in enumerate(lines):
                if pat.search(ln):
                    around = self.enclosing(rel, i + 1)
                    if not suite or (around and around[-1] == suite):
                        return rel, i + 1, around
        return None


def _base(name: str) -> str:  # the comparable form of a test name: no (), no ' with N test cases', no ' (crashed)', no Class.
    n = re.sub(r" \(crashed\)$", "", name.strip())
    n = re.sub(r" with \d+ test cases?$", "", n)
    if not n.startswith('"') and "." in n.split("(")[0]:  # XCTest Class.method
        n = n.split("(")[0].rsplit(".", 1)[-1] + n[len(n.split("(")[0]):]
    return n[:-2] if n.endswith("()") else n


def _failing_block(lines: list[str]) -> dict[str, str]:  # name() -> suite from the `Failing tests:` block
    out: dict[str, str] = {}
    on = False
    for ln in lines:
        if ln == "Failing tests:":
            on = True
        elif on and ln and re.match(r"^[\w$.]+\(.*\)$|^[\w$.]+$", ln):
            suite, _, fn = ln.rpartition(".")
            out.setdefault(_base(fn), suite.rsplit(".", 1)[-1])
        elif on:
            on = False
    return out


def failures(text: str, root: str, paths: list[str], names: list[str]) -> list[tuple[str, int, str]]:  # (file, line, context) per failed test
    lines = _clean(text)
    tree = _Tree(root, list(paths))
    out: list[tuple[str, int, str]] = []
    seen: list[tuple[str, str]] = []  # (suite, name) of tests that already have a site; suite "" = unknown

    def dup(suite: str, base: str) -> bool:  # an unknown suite matches any suite
        return any(b == base and (not s or not suite or s == suite) for s, b in seen)

    def add(site: tuple[str, int, str]) -> None:  # keeps first-seen order, no duplicates
        if site not in out:
            out.append(site)

    for ln in lines:
        m = ISSUE.match(ln)
        if m:  # Swift Testing issue line
            name, written, num, msg = m.group(1), m.group(2), int(m.group(3)), m.group(4)
            rel = tree.pick(written, num, _base(name), "")
            path = tree.enclosing(rel, num) if rel else []
            if dup(path[-1] if path else "", _base(name)):  # first issue per test
                continue
            add((rel or "-", num if rel else 0, "/".join(path + [name]) + ": " + msg))
            seen.append((path[-1] if path else "", _base(name)))
            continue
        m = XCT.match(ln)
        if m:  # XCTest error line
            written, num, cls, meth, msg = m.group(1), int(m.group(2)), m.group(3).rsplit(".", 1)[-1], m.group(4), m.group(5)
            if dup(cls, meth):  # first issue per test
                continue
            rel = tree.pick(written, num, meth, cls)
            add((rel or "-", num if rel else 0, f"{cls}/{meth}: {msg}"))
            seen.append((cls, meth))
    for ln in lines:  # parallel testing prints no issue lines, only the verdict per test
        m = PARALLEL.match(ln)
        if m:
            ident = m.group(1)
            parts = ident.split("/") if "/" in ident else ident.split(".")  # Swift Testing joins with /, XCTest with .
            fn, suite = parts[-1], parts[:-1]
            if dup(suite[-1] if suite else "", _base(fn)):
                continue
            seen.append((suite[-1] if suite else "", _base(fn)))
            hit = tree.find_func(_base(fn), suite[-1] if suite else "")
            add((hit[0], hit[1], "/".join(hit[2] + [fn]) + ": failed") if hit else ("-", 0, "/".join(suite + [fn]) + ": failed"))
    if not any(XCODE_LINE.match(ln) for ln in lines):  # not xcodebuild output: names stay as the runner printed them
        for name in names:
            add(("-", 0, f"{name}: failed"))
        return out
    hints = _failing_block(lines)
    for name in names:  # names the runner counted that no line explained: crashes, lost output
        base = _base(name)
        why = "crashed" if name.endswith(" (crashed)") else "failed"
        shown = re.sub(r" \(crashed\)$", "", name)
        shown = re.sub(r" with \d+ test cases?$", "", shown)
        suite = hints.get(base, "")
        if CLASS_METHOD.match(shown):  # Class.method
            suite, shown = shown.split("(")[0].rsplit(".", 1)[0].rsplit(".", 1)[-1], base
        if dup(suite, base):
            continue
        seen.append((suite, base))
        hit = None if shown.startswith('"') else tree.find_func(base, suite)
        if hit is None and suite:  # the hint may name a type the source nests elsewhere
            hit = tree.find_func(base, "")
        add((hit[0], hit[1], "/".join(hit[2] + [shown]) + f": {why}") if hit else ("-", 0, "/".join(([suite] if suite else []) + [shown]) + f": {why}"))
    return out
