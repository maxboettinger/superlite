#!/usr/bin/env python3
"""Resolve the project's test command, language-neutrally.

    testcmd.py [--fast PATHS...] [--root .]      print the resolved command as JSON
    testcmd.py --propose [--root .] [--shared] [--plan P]   print the proposed project test command, its target file and whether it exists
    testcmd.py --write [--test CMD] [--test-file T] [--language L] [--root .] [--shared] [--plan P]   write the proposal to .superlite/test-cmd.json (a maxapp remote test gets a maxapp remote test_file)
The write target is the root's own .superlite/test-cmd.json; --shared writes the main checkout's instead, --plan P writes the run folder of plan P (and, without --root, takes its project as root).

Order: (a0) a `.maxapp` file (`package` and `package_scheme` keys, `maxapp` on PATH) resolves to `maxapp test` below (a) and (a2), above (a3); (a) `.superlite/test-cmd.json` {"language","test","test_file","junit","setup","related"} (JSON; `test_file` is a template
with {files}; `{junit}` in a command is replaced by the path run_tests wants the JUnit XML at; a literal `junit` path is read
after the run; `related` is a template with `{src}` for source->test mapping); (a2) the main checkout's file when root is a linked worktree; (a3) the user-level default `~/.config/superlite/test-cmd.json`
(override: SUPERLITE_USER_TEST_CMD), a JSON object keyed by language whose entry has the same fields as (a), read for the detected language
when the project has no file of its own; (b) detection from the project's own marker files: package.json scripts.test (npm test; the JUnit flag when
vitest is a dependency, jest-junit's reporter when jest-junit is), go.mod, Cargo.toml, Package.swift, *.sln / *.csproj, then Python
(pyproject.toml, pytest.ini, setup.cfg, tox.ini, conftest.py, or test_*.py files); (c) otherwise None.
`check` in (a) is a command for the project's non-test checks (lint, typecheck), returned as spec["check"], `""` when unset; anything but a string is ignored with a note.
`not_code` in (a) is a list of globs of paths that are not code (read by not_code_globs, returned as spec["not_code"]).
`cwd` in (a) is the folder, relative to the project root (`.` is the root), that run_tests runs `setup` and the test command in (run_tests.run_folder checks it; unset: the `.maxapp` package folder, else the root); resolve returns it as written as spec["cwd"], `""` when unset, so `sl testcmd` prints it.
`{only_testing}` expands (to `--only <Target>/<Suite>` pairs in a `maxapp test` command) to one shell-quoted -only-testing:<Target>/<Suite> per suite the test files declare (XCTest and Swift Testing); the target comes from Xcode target membership and Package.swift test targets, else the folder name; a path in no test target runs the unfiltered `test` command.
Library: remote_at, is_remote_command, remote_test_file (the maxapp remote form of test_file for a maxapp remote test, #1147), remote_fetch (a shell command with `--fetch <path>` after its `maxapp remote` words, #1169), pytest_test_file (the `<test> {files}` that --write derives for a plain pytest command, #1302), remote_note, resolve, unfiltered_paths (the --fast paths resolve would widen to the unfiltered `test` command, so run_tests can skip them, #1119), file_slot_note (a {file} or {test_file} typo for {files} in a config's test or test_file, said once per process), propose, config_target, write_config, resolve_related, swift_types, swift_suites (comments and string contents blanked first by strip_swift), swift_target_map, owning_test_target, only_testing, is_test_path, propose_check (the check command from package.json scripts: typecheck and lint, else ci), select_affected (the test files a change touches, by changed file, name, related template, Swift module, test-map and mention; a shared-setup change selects everything), pytest_testpaths, task_command, verify_paths, unrunnable, parse_output (best-effort counts and failing names without JUnit), xcsift_summary (the `summary` object's int `passed_tests`, `failed_tests` and `skipped_tests` and the `failed_tests` entries of xcsift's JSON, when no raw xcodebuild lines were printed; summed over every summary block in the output, a block that counted tests keeps only errors with a line, #1076). Stdlib only.
"""
from __future__ import annotations

import argparse
import bisect
import configparser
import fnmatch
import json
import os
import posixpath
import re
import shlex
import shutil
import subprocess
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from superlite.core import jsonfile, ship_tool
from superlite.core import proc as pyrun
from superlite.core.git import _main_checkout_root  # noqa: F401 | moved there (W2.0); flat callers keep these names

CONFIG = ".superlite/test-cmd.json"
SIDE_KEYS = ("pythonpath", "related", "check")  # keys read from the file itself, not the command config (#712)
SEEDED = ".superlite/test-cmd.seeded"  # the bytes the lead start copied into a lead worktree (#638)
SKIP_DIRS = {"node_modules", ".git", ".venv", "venv", "target", "bin", "obj", "dist", "build", "__pycache__", ".superlite"}
WALK_LIMIT = 400
ISOLATE_LANGS = {"swift", "go", "rust", "csharp"}  # compiled stacks: a sibling's half-edit breaks the build
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def read_config(root: Path) -> dict[str, Any] | None:
    p = root / CONFIG
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:  # the file exists but cannot be used
        print(f"test-cmd.json ignored: {e}", file=sys.stderr)
        return None
    if isinstance(d, dict) and d.get("test"):
        return d
    if isinstance(d, dict) and d and "test" not in d and set(d) <= set(SIDE_KEYS):  # a side-keys-only file is no command config, and no mistake
        return None
    print('test-cmd.json ignored: needs a JSON object with a "test" command', file=sys.stderr)
    return None


def main_checkout_config(root: Path) -> dict[str, Any] | None:  # config of the main checkout when root is a linked worktree
    main = _main_checkout_root(root)
    return read_config(main) if main else None


def user_config_path() -> Path:  # read at call time, never cached
    env = os.environ.get("SUPERLITE_USER_TEST_CMD")
    return Path(env) if env else Path.home() / ".config" / "superlite" / "test-cmd.json"


def shown(path: Path) -> str:  # the path with the home folder as ~
    s, home = str(path), str(Path.home())
    return "~" + s[len(home):] if s == home or s.startswith(home + os.sep) else s


def read_user_config(language: str) -> dict[str, Any] | None:  # the user-level entry for a language, or None
    p = user_config_path()
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        print(f"user test-cmd.json ignored ({shown(p)}): {e}", file=sys.stderr)
        return None
    if not isinstance(d, dict):
        print(f"user test-cmd.json ignored ({shown(p)}): needs a JSON object keyed by language", file=sys.stderr)
        return None
    entry = d.get(language)
    if entry is None:
        return None
    if not (isinstance(entry, dict) and isinstance(entry.get("test"), str) and entry["test"]):
        print(f'user test-cmd.json ignored for {language} ({shown(p)}): needs a JSON object with a "test" command', file=sys.stderr)
        return None
    return {**entry, "language": language}


def record_seed(wt: str | Path) -> bool:  # remember the seeded bytes so config_source can tell an unedited copy
    wt = Path(wt)
    src = wt / CONFIG
    if not src.is_file():
        return False
    try:
        jsonfile.write_atomic(wt / SEEDED, src.read_bytes(), mkdir=False)
    except OSError as e:
        print(f"test-cmd.json seed not recorded in {wt}: {e}", file=sys.stderr)
        return False
    return True


def _seed_state(root: Path) -> tuple[str, Path | None]:  # -> (none | same | follows | own, main test-cmd path or None)
    copy = Path(root) / CONFIG
    main = _main_checkout_root(Path(root)) if copy.is_file() else None
    if main is None or not (main / CONFIG).is_file():
        return "none", None
    try:
        mine, theirs = copy.read_bytes(), (main / CONFIG).read_bytes()
        rec = (Path(root) / SEEDED).read_bytes() if (Path(root) / SEEDED).is_file() else None
    except OSError:
        return "none", None
    if mine == theirs:
        return "same", main / CONFIG
    return ("follows" if rec is not None and rec == mine else "own"), main / CONFIG


def seed_note(root: str | Path) -> str:  # one line when the main checkout's test-cmd.json and this worktree's copy are in play together
    state, mp = _seed_state(Path(root))
    if state == "own" and read_config(Path(root)) is not None:
        return f"this worktree's .superlite/test-cmd.json differs from the main checkout's {mp} and is the one that runs; delete it to follow the main checkout's"
    if state == "follows" and mp is not None and read_config(mp.parent.parent) is not None:
        return f"the main checkout's {mp} changed since it was seeded here, so runs follow it; if this branch predates that change, merge the default branch first: the new command may need its fixes"
    return ""


_SAID_FILE: set[tuple[str, str, str, str, str]] = set()  # (root, origin, key, value, slot) already noted in this process
_SAID_CHECK: set[tuple[str, str, str, str]] = set()  # the same marks for a non-string "check"
FILE_TYPO = re.compile(r"(?<!\$)\{(?:file|test_file)\}")  # {file} or {test_file}, not shell's ${file}/${test_file}


def file_slot_note(cfg: dict[str, Any], origin: str, root: Path) -> None:  # one stderr note per config key and typo slot ({file} or {test_file})
    resolved = str(Path(root).resolve())
    for key in ("test", "test_file"):
        value = cfg.get(key)
        if not isinstance(value, str):
            continue
        for slot in dict.fromkeys(m.group(0) for m in FILE_TYPO.finditer(value)):
            mark = (resolved, origin, key, value, slot)
            if mark in _SAID_FILE:
                continue
            _SAID_FILE.add(mark)
            print(f'testcmd: {origin}: "{key}" holds {slot}; the placeholder for --fast paths is {{files}}', file=sys.stderr, flush=True)


def config_source(root: Path) -> tuple[dict[str, Any] | None, str, str]:  # -> (config | None, source, origin): project file, main checkout's, user entry, detection
    cfg, src, origin = _config_source(root)
    if cfg is not None and src in ("test-cmd.json", "user"):
        file_slot_note(cfg, origin, root)
    return cfg, src, origin


def _config_source(root: Path) -> tuple[dict[str, Any] | None, str, str]:
    root = Path(root)
    cfg = read_config(root)
    if cfg is not None:
        if (root / SEEDED).is_file():  # git is spawned only when a seed record exists
            state, mp = _seed_state(root)
            mcfg = read_config(mp.parent.parent) if state == "follows" and mp is not None else None
            if mcfg is not None:  # an unedited seeded copy follows the main checkout's file
                return mcfg, "test-cmd.json", str(mp)
        return cfg, "test-cmd.json", CONFIG
    main = _main_checkout_root(root)
    cfg = read_config(main) if main else None
    if cfg is not None and main is not None:
        return cfg, "test-cmd.json", str(main / CONFIG)
    mx = detect_maxapp(root)  # a .maxapp is the project's own declaration, ahead of the user entry
    if mx is not None:
        return mx, "markers", tool_file() or ""
    det = detect(root)
    lang = det.get("language") if det is not None else None
    if lang is None and root.is_dir() and any(q.name.endswith((".xcodeproj", ".xcworkspace")) for q in root.iterdir()):  # Xcode: no detected command, still swift
        lang = "swift"
    cfg = read_user_config(lang) if lang else None
    if cfg is not None:
        return cfg, "user", shown(user_config_path())
    return (det, "markers", "detection") if det is not None else (None, "markers", "none")


def names_filter(paths: Iterable[str]) -> str:  # basenames without suffix joined by |
    return "|".join(Path(p).stem for p in paths)


SUITE_DECL = re.compile(r"^(?:(?:public|internal|private|fileprivate|open|final|indirect)\s+)*(class|struct|enum|actor|extension)\s+(\w+)([^{]*)")


def strip_swift(text: str) -> str:  # blank comments and string contents, keep length and newlines
    out = list(text)
    n = len(text)
    i = 0

    def blank(a: int, b: int) -> None:
        for k in range(a, min(b, n)):
            if out[k] not in "\r\n":
                out[k] = " "

    def string_at(i: int) -> tuple[int, int, int] | None:  # (first content index, content end, index after the literal) or None for code
        h = i
        while h < n and text[h] == "#":
            h += 1
        if h >= n or text[h] != '"':
            return None
        hashes = h - i
        multi = text.startswith('"""', h)
        q = h + (3 if multi else 1)  # first content char
        close = ('"""' if multi else '"') + "#" * hashes
        esc = "\\" + "#" * hashes
        j, depth = q, 0  # depth: open parens of an interpolation
        while j < n:
            if depth == 0 and text.startswith(close, j):
                break
            if text.startswith(esc, j):
                j += len(esc)
                if depth == 0 and j < n and text[j] == "(":  # interpolation starts
                    depth, j = 1, j + 1
                elif j < n:  # escaped char
                    j += 1
                continue
            if depth and text[j] in '"#':  # a string nested in the interpolation
                inner = string_at(j)
                if inner is not None:
                    j = inner[2]
                    continue
            if depth and text[j] == "(":
                depth += 1
            elif depth and text[j] == ")":
                depth -= 1
            elif not multi and depth == 0 and text[j] in "\r\n":  # unterminated single-line string
                break
            j += 1
        return q, j, (min(j + len(close), n) if text.startswith(close, j) else j)

    while i < n:
        c = text[i]
        if text.startswith("//", i):  # line comment
            j = i
            while j < n and text[j] not in "\r\n":
                j += 1
            blank(i, j)
            i = j
        elif text.startswith("/*", i):  # block comment, nests
            depth, j = 1, i + 2
            while j < n and depth:
                if text.startswith("/*", j):
                    depth, j = depth + 1, j + 2
                elif text.startswith("*/", j):
                    depth, j = depth - 1, j + 2
                else:
                    j += 1
            blank(i, j)
            i = j
        elif c == "#" or c == '"':  # string start, maybe raw
            r = string_at(i)
            if r is None:  # a # directive, code
                i += 1
                continue
            blank(r[0], r[1])
            i = r[2]
        else:
            i += 1
    return "".join(out)


def _swift_scan(text: str) -> tuple[list[list[Any]], list[list[Any]], list[str]]:  # (type entries [name, first, last, marked, xctest, top level, rest of line, opened, depth], free @Test funcs [name, line], stripped lines), 1-based, by brace depth
    lines = strip_swift(text).splitlines()
    types: list[list[Any]] = []
    frees: list[list[Any]] = []
    stack: list[list[Any]] = []  # type entries still open, innermost last
    attrs: list[str] = []  # attribute lines seen right before a declaration
    depth = 0
    logical: list[tuple[int, str, str]] = []  # (index of the last physical line, its text, the joined stripped text)
    pend: list[str] = []  # an @ attribute still open: its stripped lines so far
    for i, raw in enumerate(lines):  # attributes spanning lines are joined by parenthesis depth
        if pend or raw.strip().startswith("@"):
            pend.append(raw.strip())
            joined = " ".join(pend)
            if joined.count("(") > joined.count(")") and i + 1 < len(lines):  # still open: take the next line
                continue
            logical.append((i, raw, joined))
            pend = []
        else:
            logical.append((i, raw, raw.strip()))
    for i, raw, ln in logical:
        if ln.startswith("@") and not re.match(r"@\w+(?:\(.*\))?\s+\S", ln):  # attribute on its own line
            attrs.append(ln)
            continue
        head = re.sub(r"^(?:@\w+(?:\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\))?\s+)+", "", ln)  # attributes inline before the keyword
        inline = ln[:len(ln) - len(head)]
        fn = re.match(r"^(?:\w+\s+)*func\s+(\w+)\s*\(", head)
        if fn and depth == 0 and not stack and any(a.startswith("@Test") for a in attrs + [inline]):
            frees.append([fn.group(1) + "()", i + 1])
        m = SUITE_DECL.match(head)
        if m:
            marked = any(a.startswith("@Suite") for a in attrs) or inline.startswith("@Suite")
            entry = [m.group(2), i + 1, len(lines), marked, "XCTestCase" in m.group(3), depth == 0 and not stack, head[m.end(2):], False, depth]
            types.append(entry)
            stack.append(entry)
        if ln:  # any other non-blank line ends the attribute run
            attrs = []
        for ch in ln:  # a joined attribute's earlier lines count too
            if ch == "{":
                depth += 1
                for e in stack:
                    e[7] = True
            elif ch == "}":
                depth -= 1
                while stack and stack[-1][7] and depth <= stack[-1][8]:
                    stack.pop()[2] = i + 1
    return types, frees, lines


def swift_types(text: str) -> list[tuple[str, int, int]]:  # every class/struct/enum/actor/extension as (name, first line, last line), 1-based, nested ones too, in order
    return [(e[0], e[1], e[2]) for e in _swift_scan(text)[0]]


def swift_suites(text: str) -> list[str]:  # outermost test suites at any indent, free @Test funcs as name()
    types, frees, lines = _swift_scan(text)
    found: list[tuple[int, str]] = []  # (line, name)
    for e in types:
        if not e[5]:  # nested types are covered by their outermost type
            continue
        body = "\n".join([e[6]] + lines[e[1]:e[2]])  # the declaration line itself counts, for a one-line type
        if e[3] or e[4] or re.search(r"@Test\b|\bfunc test", body):
            found.append((e[1], e[0]))
    found += [(f[1], f[0]) for f in frees]
    out: list[str] = []
    for _, name in sorted(found, key=lambda x: x[0]):
        if name not in out:
            out.append(name)
    return out


PLIST_WORD = re.compile(r"[\w$+/:.\-@~]+")
PLIST_DATA = re.compile(r"<[0-9a-fA-F\s]*>")
PLIST_ESC = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "f": "\f", "v": "\v"}


def parse_plist(text: str) -> dict[str, Any] | list[Any] | str:  # OpenStep (old-style ASCII) plist -> dict | list | str; ValueError when malformed
    n = len(text)
    pos = [0]

    def skip() -> None:  # whitespace and comments
        while pos[0] < n:
            c = text[pos[0]]
            if c.isspace():
                pos[0] += 1
            elif text.startswith("//", pos[0]):
                e = text.find("\n", pos[0])
                pos[0] = n if e < 0 else e + 1
            elif text.startswith("/*", pos[0]):
                e = text.find("*/", pos[0] + 2)
                if e < 0:
                    raise ValueError("unterminated comment")
                pos[0] = e + 2
            else:
                return

    def string() -> str:  # quoted string at pos
        i = pos[0] + 1
        out: list[str] = []
        while i < n:
            c = text[i]
            if c == '"':
                pos[0] = i + 1
                return "".join(out)
            if c == "\\":
                i += 1
                if i >= n:
                    break
                c = text[i]
                if c in "uU" and re.fullmatch(r"[0-9a-fA-F]{4}", text[i + 1:i + 5]):
                    out.append(chr(int(text[i + 1:i + 5], 16)))
                    i += 4
                else:
                    out.append(PLIST_ESC.get(c, c))
            else:
                out.append(c)
            i += 1
        raise ValueError("unterminated string")

    def word() -> str:
        m = PLIST_WORD.match(text, pos[0])
        if not m:
            raise ValueError(f"unexpected character at {pos[0]}")
        pos[0] = m.end()
        return m.group()

    def expect(ch: str) -> None:
        skip()
        if pos[0] >= n or text[pos[0]] != ch:
            raise ValueError(f"expected {ch!r} at {pos[0]}")
        pos[0] += 1

    def value() -> dict[str, Any] | list[Any] | str:
        skip()
        if pos[0] >= n:
            raise ValueError("unexpected end")
        c = text[pos[0]]
        if c == "{":
            pos[0] += 1
            d: dict[str, Any] = {}
            while True:
                skip()
                if pos[0] >= n:
                    raise ValueError("unterminated dict")
                if text[pos[0]] == "}":
                    pos[0] += 1
                    return d
                key = string() if text[pos[0]] == '"' else word()
                expect("=")
                d[key] = value()
                expect(";")
        if c == "(":
            pos[0] += 1
            arr: list[Any] = []
            while True:
                skip()
                if pos[0] >= n:
                    raise ValueError("unterminated array")
                if text[pos[0]] == ")":
                    pos[0] += 1
                    return arr
                arr.append(value())
                skip()
                if pos[0] < n and text[pos[0]] == ",":
                    pos[0] += 1
                elif pos[0] >= n or text[pos[0]] != ")":
                    raise ValueError(f"expected ',' or ')' at {pos[0]}")
        if c == '"':
            return string()
        if c == "<":
            m = PLIST_DATA.match(text, pos[0])
            if not m:
                raise ValueError(f"bad data at {pos[0]}")
            pos[0] = m.end()
            return m.group()
        return word()

    result = value()
    skip()
    if pos[0] < n:
        raise ValueError(f"trailing text at {pos[0]}")
    return result


TEST_PRODUCTS = {"com.apple.product-type.bundle.unit-test", "com.apple.product-type.bundle.ui-testing"}
NO_SCAN = SKIP_DIRS | {"Pods", "Carthage", "DerivedData"}


def _ids(v: object) -> list[str]:  # the string members of a plist array, else none
    return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []


def pbx_members(pbxproj: Path, root: Path) -> tuple[set[str], dict[str, set[str]], dict[str, set[str]]]:  # (test target names, file -> targets, folder -> targets) of one project, root-relative
    data = parse_plist(pbxproj.read_text(encoding="utf-8", errors="replace"))
    objs = data.get("objects") if isinstance(data, dict) else None
    if not isinstance(data, dict) or not isinstance(objs, dict):
        return set(), {}, {}
    proj = objs.get(data.get("rootObject")) if isinstance(data.get("rootObject"), str) else None
    proj = proj if isinstance(proj, dict) else {}
    pdp = proj.get("projectDirPath")
    base = os.path.abspath(os.path.join(pbxproj.parent.parent, pdp if isinstance(pdp, str) else ""))  # project folder
    rootabs = os.path.abspath(root)
    main = proj.get("mainGroup")
    parent: dict[str, str] = {}
    for oid, o in objs.items():
        if isinstance(o, dict):
            for c in _ids(o.get("children")):
                parent.setdefault(c, oid)

    def abs_path(oid: str, seen: tuple[str, ...]) -> str | None:  # absolute path of an object through its group chain, else None
        o = objs.get(oid)
        if not isinstance(o, dict) or oid in seen:  # dangling id or parent cycle
            return None
        tree = o.get("sourceTree") if isinstance(o.get("sourceTree"), str) else "<group>"
        p = o.get("path") if isinstance(o.get("path"), str) else ""
        if tree == "<group>":
            par = parent.get(oid)
            b = base if oid == main or par is None else abs_path(par, seen + (oid,))
            return None if b is None else os.path.normpath(os.path.join(b, p))
        if tree == "SOURCE_ROOT":
            return os.path.normpath(os.path.join(base, p))
        if tree == "<absolute>" and os.path.isabs(p):
            return os.path.normpath(p)
        return None

    def rel(oid: object) -> str | None:  # root-relative posix path, None outside root
        a = abs_path(oid, ()) if isinstance(oid, str) else None
        if a is None:
            return None
        r = os.path.relpath(a, rootabs).replace(os.sep, "/")
        return None if r == ".." or r.startswith("../") else r

    tests: set[str] = set()
    files: dict[str, set[str]] = {}
    dirs: dict[str, set[str]] = {}
    for o in objs.values():
        if not isinstance(o, dict) or o.get("isa") != "PBXNativeTarget" or not isinstance(o.get("name"), str) or not o["name"]:
            continue
        name = o["name"]
        if o.get("productType") in TEST_PRODUCTS:
            tests.add(name)
        for ph in _ids(o.get("buildPhases")):
            pho = objs.get(ph)
            if not isinstance(pho, dict) or pho.get("isa") != "PBXSourcesBuildPhase":
                continue
            for bf in _ids(pho.get("files")):
                bfo = objs.get(bf)
                r = rel(bfo.get("fileRef")) if isinstance(bfo, dict) else None
                if r and r != ".":
                    files.setdefault(r, set()).add(name)
                    d = posixpath.dirname(r)
                    if d:
                        dirs.setdefault(d, set()).add(name)
        for g in _ids(o.get("fileSystemSynchronizedGroups")):
            r = rel(g)
            if r and r != ".":
                dirs.setdefault(r, set()).add(name)
    return tests, files, dirs


TEST_TARGET_CALL = re.compile(r"\.testTarget\s*\(")
ARG_NAME = re.compile(r'\bname\s*:\s*"')
ARG_PATH = re.compile(r'\bpath\s*:\s*"')


def package_test_targets(text: str) -> list[tuple[str, str]]:  # [(name, folder relative to the package)] of the .testTarget(...) calls
    code = strip_swift(text)  # comments and string contents blanked, same length
    out: list[tuple[str, str]] = []
    for m in TEST_TARGET_CALL.finditer(code):
        depth, i = 1, m.end()
        top = []  # chars of the call's own level: nested brackets blanked
        while i < len(code) and depth:
            c = code[i]
            if c in "([{":
                depth += 1
            elif c in ")]}":
                depth -= 1
            top.append(c if depth == 1 and c not in "([{)]}" else " ")
            i += 1
        start = m.end()
        flat = "".join(top)

        def arg(pat: re.Pattern[str]) -> str | None:  # the string literal after `label:` at the call's own level, from the original text
            a = pat.search(flat)
            if not a:
                return None
            q = start + a.end()
            return text[q:code.find('"', q)]

        name = arg(ARG_NAME)
        if name:
            out.append((name, arg(ARG_PATH) or f"Tests/{name}"))
    return out


def swift_target_map(root: Path) -> dict[str, Any]:  # {"tests": names, "files": file -> targets, "dirs": folder -> targets}, root-relative
    root = Path(root)
    tests: set[str] = set()
    files: dict[str, set[str]] = {}
    dirs: dict[str, set[str]] = {}

    def scan(d: Path, depth: int) -> None:  # the root and two folder levels below; never into an .xcodeproj
        try:
            entries = sorted(d.iterdir())
        except OSError:
            return
        for e in entries:
            if e.name == "Package.swift" and e.is_file():
                try:
                    found = package_test_targets(e.read_text(encoding="utf-8", errors="replace"))
                except OSError:
                    continue
                prefix = os.path.relpath(d, root).replace(os.sep, "/")
                for name, folder in found:
                    tests.add(name)
                    key = posixpath.normpath(posixpath.join("" if prefix == "." else prefix, folder))
                    dirs.setdefault(key, set()).add(name)
            elif e.is_dir() and e.name.endswith(".xcodeproj"):
                try:
                    t, f, dd = pbx_members(e / "project.pbxproj", root)
                except (OSError, ValueError):  # unreadable or unparsable project: skipped
                    continue
                tests.update(t)
                for src, dst in ((f, files), (dd, dirs)):
                    for k, v in src.items():
                        dst.setdefault(k, set()).update(v)
            elif e.is_dir() and depth < 2 and not e.name.startswith(".") and e.name not in NO_SCAN:
                scan(e, depth + 1)

    scan(root, 0)
    return {"tests": tests, "files": files, "dirs": dirs}


def swift_test_targets(root: Path) -> set[str]:  # test target names of Xcode projects and Swift packages
    tests: set[str] = swift_target_map(root)["tests"]
    return tests


def owning_test_target(path: str, targets: set[str], members: dict[str, Any] | None = None, is_dir: bool = False) -> str | None:  # test target a Swift path belongs to, else None; a folder path counts every part as a folder
    p = path.replace("\\", "/").rstrip("/")
    dirs = p.split("/") if is_dir else p.split("/")[:-1]
    if members is not None:  # target membership first
        hit = members["files"].get(p)
        if hit is not None:
            return min(hit & members["tests"], default=None)
        for i in range(len(dirs), 0, -1):  # deepest folder first
            s = members["dirs"].get("/".join(dirs[:i]))
            if s:
                return min(s) if s <= members["tests"] else None
    if targets:
        return next((d for d in reversed(dirs) if d in targets), None)
    if "Tests" in dirs:  # SwiftPM Tests/<Target>/
        i = dirs.index("Tests")
        if i + 1 < len(dirs):
            return dirs[i + 1]
    return next((d for d in reversed(dirs) if d.endswith("Tests") and d != "Tests"), None)


class UnknownTestName(ValueError):  # test names no Swift test target declares
    def __init__(self, names: Iterable[str]) -> None:
        self.names = list(names)
        super().__init__(f"test name not found: {', '.join(self.names)} (no Swift test target declares that suite)")


TEST_NAME = re.compile(r"[A-Za-z_]\w*(?:/[A-Za-z_]\w*(?:\(\))?){0,2}")


def is_test_name(arg: str, root: str | Path) -> bool:  # a Swift test name (Suite, Suite/test, Target/Suite), not an existing path
    return bool(TEST_NAME.fullmatch(arg)) and not (Path(root) / arg).exists()


def suite_index(root: str | Path, members: dict[str, Any] | None = None) -> dict[str, Any]:  # suite name -> sorted test targets, from the Swift files in test targets
    root = Path(root)
    members = members if members is not None else swift_target_map(root)
    found: dict[str, set[str]] = {}
    skip = NO_SCAN | {".build", "DerivedData"}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d not in skip)
        for fn in sorted(filenames):
            if not fn.endswith(".swift"):
                continue
            rel = os.path.relpath(os.path.join(dirpath, fn), root).replace(os.sep, "/")
            tgt = owning_test_target(rel, members["tests"], members)
            if tgt is None:
                continue
            try:
                text = (root / rel).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for name in swift_suites(text):
                if not name.endswith("()"):  # free @Test functions are no suites
                    found.setdefault(name, set()).add(tgt)
    return {k: sorted(v) for k, v in found.items()}


def name_ids(root: str | Path, names: list[str]) -> list[str]:  # Target/Suite[/test] ids of test names; UnknownTestName when none declares one
    members = swift_target_map(Path(root))
    index = suite_index(root, members)
    out: list[str] = []
    unknown: list[str] = []
    for name in names:
        parts = name.split("/")
        got: list[str] = []
        if parts[0] in members["tests"] and (len(parts) == 1 or parts[0] in index.get(parts[1], [])):  # a target-first name keeps its form
            got = [name]
        elif parts[0] in index:  # a suite-first name gets each declaring target
            got = [f"{t}/{name}" for t in index[parts[0]]]
        if not got:
            unknown.append(name)
        out += [g for g in got if g not in out]
    if unknown:
        raise UnknownTestName(unknown)
    return out


def swift_names(root: str | Path, paths: list[str]) -> list[str] | None:  # names for a swift test --filter; None when a path is in no test target
    root = Path(root)
    out: list[str] = []
    members = None
    for p in paths:
        got: list[str] = []
        if is_test_name(p, root):
            name_ids(root, [p])  # validates: UnknownTestName
            parts = p.split("/")
            tests = swift_target_map(root)["tests"]
            got = [".".join(parts[:2]) + "".join("/" + x for x in parts[2:])] if parts[0] in tests and len(parts) > 1 else [p]
        else:
            rel = p.replace("\\", "/")
            try:
                text = (root / rel).read_text(encoding="utf-8", errors="replace") if rel.endswith(".swift") else None
            except OSError:
                text = None
            if text is None:  # unreadable or not Swift: its stem
                got = [Path(rel).stem]
            else:
                got = [x[:-2] if x.endswith("()") else x for x in swift_suites(text)]
                if not got and re.search(r"Tests?$", Path(rel).stem):  # a suite-less file named like a test class keeps its stem
                    got = [Path(rel).stem]
                if not got:
                    members = members or swift_target_map(root)
                    tgt = owning_test_target(posixpath.normpath(rel), members["tests"], members, (root / rel).is_dir())
                    if tgt is None:
                        return None
                    got = [tgt]
        out += [g for g in got if g not in out]
    return out


def xcode_only_testing(root: Path, paths: list[str], notes: list[str] | None = None) -> tuple[str | None, str | None]:  # -> (shell-quoted -only-testing ids, None) or (None, first unmapped path)
    root = Path(root)
    members = swift_target_map(root)
    ids: list[str] = []
    for p in paths:
        if is_test_name(p, root):  # a test name maps to ids; UnknownTestName is never widened
            for want in name_ids(root, [p]):
                one = shlex.quote(f"-only-testing:{want}")
                if one not in ids:
                    ids.append(one)
            continue
        rel = p.replace("\\", "/")
        if Path(rel).is_absolute():
            try:
                rel = Path(rel).resolve().relative_to(root.resolve()).as_posix()
            except ValueError:  # outside root, kept as given
                pass
        rel = posixpath.normpath(rel)  # "./a" and "a/../a" match the root-relative keys
        tgt = owning_test_target(rel, members["tests"], members, (root / rel).is_dir())
        if tgt is None:
            return None, rel
        suites: list[str] = []
        if rel.endswith(".swift"):
            try:
                suites = swift_suites((root / rel).read_text(encoding="utf-8", errors="replace"))
            except OSError:
                suites = []
            if not suites and notes is not None:
                notes.append(f"{rel} declares no test suite; using -only-testing:{tgt}")
        for want in ([f"{tgt}/{s}" for s in suites] or [tgt]):
            one = shlex.quote(f"-only-testing:{want}")
            if one not in ids:
                ids.append(one)
    return " ".join(ids), None


def only_testing(paths: Sequence[str], root: str | Path = ".", notes: list[str] | None = None) -> str | None:  # shell-quoted Target/Suite ids; None when a path is in no test target
    if not paths:
        return ""
    said: list[str] = notes if notes is not None else []
    ids, unmapped = xcode_only_testing(Path(root), list(paths), said)
    if ids is None:
        said.append(f"{unmapped} is not in a test target; running the unfiltered test command")
    if notes is None:  # no list: say it on stderr
        for n in said:
            print(f"testcmd: {n}", file=sys.stderr)
    return ids


def missing_reason(root: str | Path) -> str:  # why no test command resolved, with a hint for Xcode projects and the setup proposal
    root = Path(root)
    names = [q.name for q in root.iterdir()] if root.is_dir() else []
    prop = propose(root)
    tail = (f"; /superlite:setup proposes `{prop['config']['test']}` ({prop['from']}) and writes it to {CONFIG}" if prop
            else f"; /superlite:setup writes {CONFIG} from the command you name")
    if any(n.endswith((".xcodeproj", ".xcworkspace")) for n in names):
        dest = "-destination 'platform=iOS Simulator,name=iPhone 16'"
        return (f'no test command found: add .superlite/test-cmd.json, e.g. {{"language": "swift", "test": "xcodebuild test -scheme <Scheme> {dest}", '
                f'"test_file": "xcodebuild test -scheme <Scheme> {dest} {{only_testing}}"}}; or a "swift" entry in {shown(user_config_path())} for every project without its own' + tail)
    return 'no test command found: add .superlite/test-cmd.json with {"test": ..., "test_file": ...} or a marker file' + tail


SCRIPT_NAMES = ("test.sh", "test", "tests.sh", "tests", "run-tests.sh", "run-tests", "run_tests.sh")
SCRIPT_DIRS = ("scripts", "script", "bin")
MAKE_TEST = re.compile(r"^test\s*:(?!=)", re.M)


def _find_script(root: Path) -> tuple[str, Path] | None:  # root-relative path of the project's own test script, else None
    try:
        folders = {q.name.lower(): q for q in root.iterdir() if q.is_dir()}
    except OSError:
        return None
    for name in SCRIPT_NAMES:
        for d in SCRIPT_DIRS:
            folder = folders.get(d)
            if folder is None:
                continue
            try:
                hit = next((q for q in sorted(folder.iterdir()) if q.is_file() and q.name.lower() == name), None)
            except OSError:
                hit = None
            if hit is not None:
                return f"{folder.name}/{hit.name}", hit
    return None


def _has_swift_markers(root: Path) -> bool:  # an Xcode project here or a Package.swift one or two folder levels down
    try:
        top = list(root.iterdir())
        if any(q.name.endswith((".xcodeproj", ".xcworkspace")) for q in top) or (root / "Package.swift").exists():
            return True
        for d in top:
            if not d.is_dir() or d.name in SKIP_DIRS or d.name.startswith("."):
                continue
            if (d / "Package.swift").exists():
                return True
            for e in d.iterdir():
                if e.is_dir() and e.name not in SKIP_DIRS and not e.name.startswith(".") and (e / "Package.swift").exists():
                    return True
    except OSError:
        return False
    return False


def _language_for(root: Path, det: dict[str, Any] | None) -> str | None:
    if det is not None and det.get("language"):
        lang: str = det["language"]
        return lang
    return "swift" if _has_swift_markers(root) else None


def propose_check(root: Path) -> str:  # npm run typecheck and lint, else npm run ci, from package.json scripts; "" when none
    scripts = jsonfile.read_object(Path(root) / "package.json").get("scripts")
    if not isinstance(scripts, dict):
        return ""
    names = [n for n in ("typecheck", "lint") if scripts.get(n)] or [n for n in ("ci",) if scripts.get(n)]
    return " && ".join(f"npm run {n}" for n in names)


def propose(root: Path) -> dict[str, Any] | None:  # {"config", "from"} for the project's own test command, or None
    prop = _propose_test(Path(root))
    check = propose_check(root) if prop else ""
    if prop and check:
        prop["config"]["check"] = check
    return prop


def _propose_test(root: Path) -> dict[str, Any] | None:  # the proposal without "check"
    cfg, source, _ = config_source(root)
    if source == "test-cmd.json":
        return None
    det = detect(root)
    lang = _language_for(root, det)
    mx = detect_maxapp(root)
    if mx is not None:
        return {"config": {k: v for k, v in mx.items() if v != ""}, "from": tool_file()}
    found = _find_script(root)
    if found is not None:
        rel, path = found
        cmd = rel if os.access(path, os.X_OK) else f"bash {rel}"
        out = {"language": lang} if lang else {}
        out["test"] = cmd
        if lang == "swift":
            try:
                with open(path, encoding="utf-8", errors="ignore") as fh:
                    text = fh.read(65536)
            except OSError:
                text = ""
            if "xcodebuild" in text and "$@" in text:
                out["test_file"] = f"{cmd} {{only_testing}}"
        return {"config": out, "from": f"project test script {rel}"}
    for mk in ("Makefile", "makefile", "GNUmakefile"):
        try:
            text = (root / mk).read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if MAKE_TEST.search(text):
            out = {"language": lang} if lang else {}
            out["test"] = "make test"
            return {"config": out, "from": "Makefile target test"}
    if det is not None and det.get("language") != "python":
        keep = {k: v for k, v in det.items() if v != "" and not (k == "env" and not v)}
        return {"config": keep, "from": "detection"}
    return None


def config_target(root: Path, shared: bool = False, plan: str | None = None) -> Path:  # where --write puts test-cmd.json: the plan's run folder, the main checkout's (shared) or root's own
    if plan:
        from superlite.core import state
        return state.plan_dir(plan).resolve() / "test-cmd.json"
    if shared:
        main = _main_checkout_root(Path(root))
        return (main if main else Path(root)).resolve() / CONFIG
    return Path(root).resolve() / CONFIG


def write_config(root: Path, config: dict[str, Any], target: Path | None = None) -> Path:
    target = target or config_target(root)
    if target.exists():
        raise FileExistsError(str(target))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return target


PYTEST_FILE = re.compile(r"^(test_.*|.*_test)\.py$")
PYTEST_ROOTS = ("tests", "test")  # conventional top-level test dirs checked ahead of the general walk (#2015)


def _walk_has_pytest(base: Path, *, skip_top: set[str] | frozenset[str] = frozenset()) -> bool:
    seen = 0
    first = True
    for _dp, dns, fns in os.walk(base):
        skip = SKIP_DIRS | skip_top if first else SKIP_DIRS
        first = False
        dns[:] = sorted(d for d in dns if d not in skip)
        for fn in fns:
            seen += 1
            if PYTEST_FILE.match(fn):
                return True
        if seen > WALK_LIMIT:
            break
    return False


def _has_pytest_files(root: Path) -> bool:
    root = Path(root)
    try:
        with os.scandir(root) as it:
            entries = {e.name: e for e in it}
    except OSError:
        return False
    scanned: set[str] = set()
    for name in PYTEST_ROOTS:
        entry = entries.get(name)
        if entry is None or not entry.is_dir(follow_symlinks=False):
            continue
        scanned.add(name)
        if _walk_has_pytest(Path(entry.path)):
            return True
    return _walk_has_pytest(root, skip_top=scanned)


def tool_file() -> str | None:  # the marker file name `.<tool>`: key=value lines declaring a Swift project the build pool serves (#627), None when no ship tool is set
    tool = ship_tool.name()
    return f".{tool}" if tool else None


def read_maxapp(root: Path) -> dict[str, Any]:  # the key=value pairs of .maxapp; # comments and blank lines skipped, never sourced
    out: dict[str, str] = {}
    try:
        marker = tool_file()
        if marker is None:
            return out
        text = (Path(root) / marker).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        out[k.strip()] = v.strip().strip("\"'")
    return out


def detect_maxapp(root: Path) -> dict[str, Any] | None:  # `maxapp test` when .maxapp holds package and package_scheme and maxapp is on PATH, else None
    kv = read_maxapp(root)
    tool = ship_tool.name()
    if tool is None or not (kv.get("package") and kv.get("package_scheme")) or shutil.which(tool) is None:
        return None
    return {"language": "swift", "test": f"{tool} test", "test_file": f"{tool} test {{only_testing}}", "junit": "", "setup": ""}


def is_maxapp_command(command: str) -> bool:  # a segment starting with the maxapp word followed by test
    tool = ship_tool.name()
    if tool is None:
        return False
    return bool(re.search(rf"(?:^|[\s/]){re.escape(tool)}\s+test(?=\s|$)", command or ""))


REMOTE_VALUE_OPTS = frozenset(("--host", "--timeout", "--kind", "--fetch"))  # maxapp remote options that take the next word
REMOTE_FLAGS = frozenset(("--no-cache",))


def remote_at(words: list[str]) -> int:  # index of `maxapp` in a `maxapp remote` command's words (after NAME=value words), else -1
    i = 0
    while i < len(words) and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[i]):
        i += 1
    if i + 1 < len(words) and posixpath.basename(words[i]) == ship_tool.name() and words[i + 1] == "remote":
        return i
    return -1


def is_remote_command(command: str) -> bool:  # True for a `maxapp remote ...` command: the full run went to another host
    try:
        return remote_at(shlex.split(command)) >= 0
    except ValueError:
        return False


def remote_test_file(test: object, test_file: object) -> str | None:  # the maxapp remote form of test_file for a maxapp remote test, else None (#1147)
    if not (isinstance(test, str) and isinstance(test_file, str) and test and test_file):
        return None
    if is_remote_command(test_file):
        return None
    try:
        words = shlex.split(test)
    except ValueError:
        return None
    i = remote_at(words)
    if i < 0:
        return None
    kept: list[str] = []
    j = i + 2
    while j < len(words):
        w = words[j]
        if w in REMOTE_VALUE_OPTS:
            if j + 1 >= len(words):
                return None
            if w in ("--host", "--timeout"):
                kept += [w, words[j + 1]]
            j += 2
        elif w in REMOTE_FLAGS:
            kept.append(w)
            j += 1
        else:
            j += 1 if w == "--" else 0
            break
    rest = words[j:]
    if not rest:  # no command after the options: maxapp remote runs the .maxapp `ci` key, so only the file form is added
        return shlex.join([*words[:i], words[i], "remote", *kept, "--kind", "file", test_file])
    snippet = rest[0] if len(rest) == 1 else shlex.join(rest)
    parts = _segments(snippet)
    ops = parts[1::2]
    steps = [p.strip() for p in parts[0::2][:-1]]
    setup = " && ".join(steps) + " && " if ops and all(o == "&&" for o in ops) else ""
    return shlex.join([*words[:i], words[i], "remote", *kept, "--kind", "file", setup + test_file])


PYTEST_VALUE_OPTS = frozenset("-k -m -n -p -o -c -W -r --maxfail --tb --durations --deselect --ignore --ignore-glob --rootdir --basetemp --confcutdir --junitxml --log-level --timeout --dist".split())
PATH_SLOTS = ("{files}", "{names}", "{only_testing}")


def pytest_test_file(test: str) -> str | None:  # `<test> {files}` for a plain pytest command that names no tests, else None (#1302)
    if "\n" in test.strip() or any(slot in test for slot in PATH_SLOTS):
        return None
    try:
        lex = shlex.shlex(test, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        lex.commenters = ""  # a `#` stays a word: paths appended after a comment would be lost
        words = list(lex)
    except ValueError:
        return None
    if any(w and not set(w) - set("();<>|&") for w in words):  # a shell operator word
        return None
    if any(posixpath.basename(a) == ship_tool.name() and b == "remote" for a, b in zip(words, words[1:])):
        return None
    start = next((i for i, w in enumerate(words) if posixpath.basename(w.replace("\\", "/")) in ("pytest", "py.test") and words[i - 1:i] != ["--with"]
                  and not re.fullmatch(r"-[a-z]*c", "".join(words[max(i - 1, 0):i]))), None)  # a shell's -c script: appended words become $0, $1, never test paths
    if start is None:
        return None
    rest = iter(words[start + 1:])
    for w in rest:
        if not w.startswith("-") or (w in PYTEST_VALUE_OPTS and next(rest, None) is None):  # a test path, or an option that would take {files} as its value
            return None
    if words[-1] in ("--cov", "--debug", "--cache-show"):  # an optional value: a trailing one would take the first path
        return None
    return f"{test.rstrip()} {{files}}"


def remote_fetch(command: str, path: str) -> str | None:  # the shell command with `--fetch path` right after its `maxapp remote` words, as written; None when it has none or they cannot be located (#1169)
    try:
        words = shlex.split(command)
    except ValueError:
        return None
    i = remote_at(words)
    if i < 0:
        return None
    j = i + 2
    while j < len(words) and (words[j] in REMOTE_VALUE_OPTS or words[j] in REMOTE_FLAGS):
        if words[j] == "--fetch" and j + 1 < len(words) and words[j + 1] == path:
            return command
        j += 2 if words[j] in REMOTE_VALUE_OPTS else 1
    for m in re.finditer(r"(?<!\S)remote(?!\S)", command):
        try:
            head = shlex.split(command[:m.end()])
        except ValueError:
            continue
        if head == words[:i + 2]:
            return command[:m.end()] + " --fetch " + shlex.quote(path) + command[m.end():]
    return None


def remote_note(root: str | Path) -> str:  # words an existing config's remote test with a local test_file (#1147)
    cfg, src, origin = config_source(Path(root))
    if not isinstance(cfg, dict) or src not in ("test-cmd.json", "user"):
        return ""
    form = remote_test_file(cfg.get("test"), cfg.get("test_file"))
    if form is None:
        return ""
    tool = ship_tool.name() or "ship tool"
    return f'{origin}: "test" runs through {tool} remote but "test_file" runs on this machine, so run_tests --fast runs here; to run it there too, set "test_file" to: {form}'


def not_code_globs(cfg: dict[str, Any] | None) -> list[str]:  # the config's "not_code" globs; anything but a list of strings is ignored with a note
    v = cfg.get("not_code") if isinstance(cfg, dict) else None
    if v is None:
        return []
    if isinstance(v, list) and all(isinstance(g, str) for g in v):
        return list(v)
    print('test-cmd.json "not_code" must be a list of glob strings; ignored', file=sys.stderr)
    return []


def detect(root: Path) -> dict[str, Any] | None:
    """{"language","test","test_file","junit","setup"} from marker files, or None. `python` returns the pytest marker."""
    pkg = jsonfile.read_object(root / "package.json")
    if pkg and (pkg.get("scripts") or {}).get("test"):
        deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
        lang = "typescript" if (root / "tsconfig.json").exists() or "typescript" in deps else "javascript"
        test, test_file, env = "npm test", "npm test -- {files}", {}
        if "vitest" in deps:
            test = "npm test -- --reporter=default --reporter=junit --outputFile.junit={junit}"
            test_file = "npm test -- {files} --reporter=default --reporter=junit --outputFile.junit={junit}"
        elif "jest-junit" in deps and "jest" in deps:
            test = "npm test -- --reporters=default --reporters=jest-junit"
            test_file = "npm test -- {files} --reporters=default --reporters=jest-junit"
            env = {"JEST_JUNIT_OUTPUT_FILE": "{junit}"}
        return {"language": lang, "test": test, "test_file": test_file, "junit": "{junit}" if "{junit}" in test else "", "env": env, "setup": ""}
    if (root / "go.mod").exists():
        return {"language": "go", "test": "go test ./...", "test_file": "go test {files}", "junit": "", "setup": ""}
    if (root / "Cargo.toml").exists():
        return {"language": "rust", "test": "cargo test", "test_file": "cargo test {files}", "junit": "", "setup": ""}
    mx = detect_maxapp(root)
    if mx is not None:
        return mx
    if (root / "Package.swift").exists():
        return {"language": "swift", "test": "swift test --xunit-output {junit}", "test_file": "swift test --xunit-output {junit} --filter {names}", "junit": "{junit}", "setup": ""}
    names = [p.name for p in root.iterdir()] if root.is_dir() else []
    if any(n.endswith((".sln", ".csproj")) for n in names):
        return {"language": "csharp", "test": "dotnet test", "test_file": "dotnet test {files}", "junit": "", "setup": ""}
    if (any((root / m).exists() for m in ("pyproject.toml", "pytest.ini", "setup.cfg", "tox.ini", "conftest.py", "setup.py"))
            or _has_pytest_files(root)):
        return {"language": "python", "test": None, "test_file": None, "junit": "", "setup": ""}  # pytest path of run_tests
    return None


def _ini_testpaths(path: Path, section: str) -> bool:
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        cp.read_string(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, configparser.Error):  # ValueError: undecodable bytes
        return False
    return cp.has_option(section, "testpaths")


def _toml_testpaths(path: Path) -> bool:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, ValueError):  # unreadable or undecodable
        return False
    if sys.version_info >= (3, 11):
        import tomllib  # Python 3.11+: handles multi-line arrays, comments, CRLF
    else:
        tomllib = None
    if tomllib is not None:
        try:
            tbl = tomllib.loads(text).get("tool", {}).get("pytest", {}).get("ini_options", {})
        except (ValueError, AttributeError):  # malformed TOML
            return False
        return isinstance(tbl, dict) and "testpaths" in tbl
    m = re.search(r"^\[tool\.pytest\.ini_options\][ \t]*(?:#.*)?\r?$(.*?)(?=^\[|\Z)", text, re.M | re.S)  # the block
    return bool(m and re.search(r"^\s*testpaths\s*=", m.group(1), re.M))


def python_full_args(root: Path) -> list[str]:
    """Extra pytest args for a Python full run: none when testpaths is configured, `tests` when it exists, else ignore bench."""
    root = Path(root)
    if ((root / "pytest.ini").exists() and _ini_testpaths(root / "pytest.ini", "pytest")
            or (root / "pyproject.toml").exists() and _toml_testpaths(root / "pyproject.toml")
            or (root / "setup.cfg").exists() and _ini_testpaths(root / "setup.cfg", "tool:pytest")
            or (root / "tox.ini").exists() and _ini_testpaths(root / "tox.ini", "pytest")):
        return []
    if (root / "tests").is_dir():
        return ["tests"]
    if (root / "bench").is_dir():
        return ["--ignore=bench"]
    return []


def python_command(root: Path, paths: list[str], marker: str | None = None, junit: str = "{junit}") -> list[str]:  # the default pytest argv run_tests runs; PytestUnavailable when no runner
    """pytest prefix, the paths (else the full-run args), `-m marker`, the report flags and `--junitxml=junit`."""
    return [*pyrun.pytest_cmd(), *(paths or python_full_args(root)), *(["-m", marker] if marker else []), "-q", "-rP", "-p", "no:cacheprovider",
            "-o", "junit_family=xunit1", f"--junitxml={junit}"]


def _raw_config(root: Path) -> dict[str, Any] | None:
    d = jsonfile.read_json(root / CONFIG)
    return d if isinstance(d, dict) else None


def _related_candidates(root: Path, src: str) -> list[str]:
    """Paths to try for a source file: config `related` template first, else name convention."""
    src = src.replace("\\", "/")
    stem = Path(src).stem
    related = (_raw_config(root) or {}).get("related")
    if isinstance(related, str) and "{src}" in related:
        return [related.replace("{src}", stem).replace("\\", "/")]
    return [f"tests/test_{stem}{Path(src).suffix}"]  # src/foo.py -> tests/test_foo.py


def has_related(root: str) -> bool:
    """True when test-cmd.json sets a `related` template."""
    r = (_raw_config(Path(root)) or {}).get("related")
    return isinstance(r, str) and "{src}" in r


def resolve_related(root: str, src: str) -> list[str]:
    """Map one source path to existing related test paths. Raises FileNotFoundError if none."""
    root_p = Path(root)
    src = src.replace("\\", "/")
    found = [c.replace("\\", "/") for c in _related_candidates(root_p, src) if (root_p / c).is_file()]
    if not found:
        raise FileNotFoundError(f"no tests found for {src}")
    return found


def is_test_path(path: str) -> bool:
    """True when path looks like a test file (kept as a --fast arg, not resolved)."""
    p = path.replace("\\", "/")
    name = Path(p).name
    if re.match(r"^(test_.*|.*_test|.*\.test|.*\.spec|.*_spec|.*Tests?)\.[^.]+$", name):
        return True
    dirs = p.lower().split("/")[:-1]
    return any(d in ("tests", "test", "__tests__", "spec") for d in dirs)


DOC_EXT = (".md", ".markdown", ".mdx", ".rst", ".txt", ".adoc")
NON_TEST_EXT = {".md", ".markdown", ".mdx", ".rst", ".txt", ".adoc", ".yml", ".yaml", ".json", ".toml", ".ini", ".cfg", ".conf", ".plist", ".xcconfig", ".entitlements", ".lock", ".csv", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".pdf", ".strings", ".xcstrings", ".storyboard", ".xib", ".resolved", ".pbxproj", ".xcscheme", ".html", ".css"}
DATA_DIRS = ("fixtures", "fixture", "testdata")
JS_EXT = {".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts", ".tsx"}
TEST_CODE_EXT = {".sh", ".bash", ".zsh", ".bats", ".py", ".go", ".rs", ".swift", ".cs", ".rb", ".pl", ".php", ".lua", ".java", ".kt"} | JS_EXT
RUNNER_EXT = {"python": {".py"}, "javascript": JS_EXT, "typescript": JS_EXT, "go": {".go"}, "rust": {".rs"}, "swift": {".swift"}, "csharp": {".cs"}}
CMD_RE = re.compile(r"(?:^|\s)cmd=(.*)", re.S)


def is_non_test(path: str) -> bool:  # docs, config and assets: no test runner runs them
    return posixpath.splitext(path.replace("\\", "/").split("/")[-1])[1].lower() in NON_TEST_EXT


def task_command(tests_field: str) -> str | None:
    """The command a task's Tests field names with `cmd=`, or None."""
    m = CMD_RE.search(tests_field or "")
    if not m:
        return None
    c: str = m.group(1).strip()
    if len(c) >= 2 and c[0] == "`" and c[-1] == "`":
        c = c[1:-1].strip()
    return c or None


def verify_paths(owns: list[str]) -> list[str]:
    """The owned files a task's tests live in: tests/ folder entries, else test-named files, else all code."""
    dirs = lambda o: o.replace("\\", "/").lower().split("/")[:-1]
    data = lambda o: any(d in DATA_DIRS for d in dirs(o))  # fixture data is no test file
    code = [o for o in owns if not data(o) and not is_non_test(o)]
    in_tests = [o for o in code if any(d in ("tests", "test") for d in dirs(o))]
    return in_tests or [o for o in code if is_test_path(o)] or code


def unrunnable(spec: dict[str, Any] | None, paths: list[str]) -> list[str]:
    """The test-code paths the resolved command's runner cannot run, in order."""
    if not spec:
        return []
    ok = RUNNER_EXT.get("python" if spec.get("python") else spec.get("language"))
    if ok is None:
        return []
    return [p for p in paths if posixpath.splitext(p.replace("\\", "/").split("/")[-1])[1].lower() in TEST_CODE_EXT - ok]


NAMES_SLOT = re.compile(r"\{names\}")


def _in_quotes(prefix: str) -> bool:  # True when prefix ends inside an open ' or "
    q = ""
    for ch in prefix:
        if q:
            q = "" if ch == q else q
        elif ch in "'\"":
            q = ch
    return bool(q)


def lock_enabled(cfg: dict[str, Any] | None) -> bool:  # False only for an explicit "lock": false; a non-boolean is ignored with a note
    if not isinstance(cfg, dict) or "lock" not in cfg:
        return True
    if isinstance(cfg["lock"], bool):
        return cfg["lock"]
    print('test-cmd.json "lock" must be true or false; ignored', file=sys.stderr)
    return True


def destinations(cfg: dict[str, Any] | None) -> list[str]:  # the config's xcodebuild destinations; anything but a list of strings is ignored with a note
    if not isinstance(cfg, dict) or "destinations" not in cfg:
        return []
    value = cfg["destinations"]
    if not isinstance(value, list):
        print('test-cmd.json "destinations" must be a list of xcodebuild destination strings; ignored', file=sys.stderr)
        return []
    return [d for d in value if isinstance(d, str) and d.strip()]


SEGMENT_SPLIT = re.compile(r"(\|\||&&|;|\||&)")
DEST_FLAG = re.compile(r"\s+-destination\s+(?:'[^']*'|\"[^\"]*\"|[^\s'\"])+")
XCODEBUILD_WORD = re.compile(r"(?:^|[\s/])xcodebuild(?=\s|$)")
SWIFT_TEST_WORD = re.compile(r"(?:^|\s)swift\s+test(?=\s|$)")
PLATFORM_NAMES = ("iOS", "macOS", "tvOS", "watchOS", "visionOS", "macCatalyst")


def _segments(command: str) -> list[str]:  # the command split at unquoted | || && ; &, operators kept as their own items
    out: list[str] = []
    buf: list[str] = []
    quote = ""
    i = 0
    while i < len(command):
        ch = command[i]
        if quote:
            buf.append(ch)
            quote = "" if ch == quote else quote
        elif ch in "'\"":
            quote = ch
            buf.append(ch)
        else:
            m = SEGMENT_SPLIT.match(command, i)
            if m and m.group(1) == "&" and (command[i - 1:i] in (">", "<") or command[i + 1:i + 2] == ">"):  # 2>&1, <&3 and &> are redirects
                m = None
            if m:
                out.append("".join(buf))
                out.append(m.group(1))
                buf = []
                i += len(m.group(1))
                continue
            buf.append(ch)
        i += 1
    out.append("".join(buf))
    return out


def with_destination(command: str, dest: str) -> str | None:  # every xcodebuild segment run against dest only; None when no segment is xcodebuild
    parts = _segments(command)
    hit = False
    for i in range(0, len(parts), 2):  # operators sit at the odd indexes
        if not XCODEBUILD_WORD.search(parts[i]):
            continue
        hit = True
        core = DEST_FLAG.sub("", parts[i].rstrip())
        parts[i] = core + " -destination " + shlex.quote(dest) + parts[i][len(parts[i].rstrip()):]  # trailing blanks stay before the operator
    return "".join(parts) if hit else None


def destination_platform(dest: str) -> str | None:  # iOS, macOS, tvOS, watchOS, visionOS or macCatalyst of an xcodebuild destination, else None
    m = re.search(r"platform=([^,]+)", dest)
    if not m:
        return None
    name: str = m.group(1).strip()
    if name == "macOS" and re.search(r"variant=Mac Catalyst", dest):
        return "macCatalyst"
    if name == "macOS" or name == "macCatalyst":
        return name
    first: str = name.split()[0] if name.split() else ""  # "iOS Simulator" -> iOS
    first = "visionOS" if first == "xrOS" else first
    return first if first in PLATFORM_NAMES else None


def command_platforms(command: str) -> list[str]:  # platforms a test command builds for: swift test is macOS, xcodebuild by its -destination values
    found: list[str] = []
    for seg in _segments(command)[::2]:
        plats: list[str] = []
        if XCODEBUILD_WORD.search(seg):
            for m in re.finditer(r"-destination\s+('[^']*'|\"[^\"]*\"|(?:[^\s'\"])+)", seg):
                plat = destination_platform(m.group(1).strip("'\""))
                plats += [plat] if plat else []
        elif SWIFT_TEST_WORD.search(seg):
            plats = ["macOS"]
        found += [p for p in plats if p not in found]
    return found


def declared_platforms(root: str | Path) -> list[str]:  # platforms in `platforms: [...]` of Package.swift files at the root and one or two folder levels below
    root = Path(root)
    files: list[Path] = [root / "Package.swift"]
    level = [root]
    for _ in range(2):
        nxt: list[Path] = []
        for d in level:
            try:
                kids = sorted(e for e in d.iterdir() if e.is_dir() and e.name not in SKIP_DIRS and not e.name.startswith("."))
            except OSError:
                continue
            files += [k / "Package.swift" for k in kids]
            nxt += kids
        level = nxt
    found: set[str] = set()
    for f in files:
        try:
            code = strip_swift(f.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        for m in re.finditer(r"\bplatforms\s*:\s*\[", code):
            depth, j = 1, m.end()
            while j < len(code) and depth:
                depth += (code[j] == "[") - (code[j] == "]")
                j += 1
            found.update(re.findall(r"\.(" + "|".join(PLATFORM_NAMES) + r")\b", code[m.end():j]))
    return sorted(found)


def merge_parsed(parts: list[tuple[str, dict[str, Any]]]) -> dict[str, Any]:  # one parse_output-shaped result from the per-destination ones
    names: list[str] = []
    for _, p in parts:
        names += [n for n in p.get("names", []) if n not in names]
    skipped_names: list[str] = []
    for _, p in parts:
        skipped_names += [n for n in p.get("skipped_names", []) if n not in skipped_names]
    counted = bool(parts) and all(p.get("counted") for _, p in parts)
    bad = [p for _, p in parts if p.get("failed", 0) > 0] or [p for _, p in parts]
    tail = [ln for p in bad for ln in p.get("tail", [])][-40:]
    error = next((f"[{d}] {p['error']}" for d, p in parts if p.get("error")), "")
    marker = next((p["marker"] for _, p in reversed(parts) if p.get("marker")), "")
    errors = next((p["errors"] for _, p in parts if p.get("errors")), [])
    empty = "" if any(p.get("counted") for _, p in parts) else next((p["empty"] for _, p in parts if p.get("empty")), "")
    reasons: dict[str, tuple[str, int]] = {}  # the first part's value wins on a shared id
    for _, p in parts:
        for k, v in p.get("reasons", {}).items():
            reasons.setdefault(k, v)
    extra: dict[str, Any] = {"reasons": reasons} if reasons else {}  # the key only when a part had ids: an exact-shape caller stays valid
    n_log = sum(p.get("log_lines", 0) for _, p in parts)
    if n_log:  # likewise only when a part dropped console log lines (#1091)
        extra["log_lines"] = n_log
        extra["log_line"] = next(p["log_line"] for _, p in parts if p.get("log_lines"))
    if errors:  # likewise only when a part listed build errors
        extra["errors"] = errors
    if skipped_names:  # likewise only when a part named a skipped test
        extra["skipped_names"] = skipped_names[:50]
    if any(p.get("synthesized") for _, p in parts):  # one destination that went red with no failed test marks the merged result (#1491)
        extra["synthesized"] = True
    return {"passed": sum(p.get("passed", 0) for _, p in parts), "failed": sum(p.get("failed", 0) for _, p in parts), "skipped": sum(p.get("skipped", 0) for _, p in parts),
            "names": names[:50], "tail": tail, "empty": empty, "counted": counted, "error": error, "marker": marker, **extra}


AFFECTED_FULL_NAMES = {"conftest.py", "pyproject.toml", "setup.py", "setup.cfg", "pytest.ini", "tox.ini", "requirements.txt", "uv.lock", "poetry.lock", "Pipfile.lock", "package.json", "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lockb", "go.mod", "go.sum", "Cargo.toml", "Cargo.lock", "Package.swift", "Package.resolved", "project.pbxproj"}
TEST_MAP = ".superlite/test-map.json"
NAME_SUFFIXES = ("_test", "Tests", "Test", ".test", ".spec", "_spec")


def _ini_value(path: Path, section: str) -> list[str]:
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        cp.read_string(path.read_text(encoding="utf-8"))
        return cp.get(section, "testpaths").split()
    except (OSError, ValueError, configparser.Error):
        return []


def pytest_testpaths(root: str) -> list[str]:  # the pytest config's testpaths, else []
    root_p = Path(root)
    for name, section in (("pytest.ini", "pytest"), ("tox.ini", "pytest"), ("setup.cfg", "tool:pytest")):
        if (root_p / name).is_file():
            found = _ini_value(root_p / name, section)
            if found:
                return found
    pp = root_p / "pyproject.toml"
    if pp.is_file():
        try:
            if sys.version_info < (3, 11):  # no tomllib before 3.11
                raise ImportError("tomllib")
            import tomllib
            val = tomllib.loads(pp.read_text(encoding="utf-8")).get("tool", {}).get("pytest", {}).get("ini_options", {}).get("testpaths")
        except (ImportError, OSError, ValueError, AttributeError):
            return []
        if isinstance(val, str):
            return val.split()
        if isinstance(val, list):
            return [v for v in val if isinstance(v, str)]
    return []


def _tree_files(root: str) -> list[str]:  # root-relative files of the tree, once: git's list, else a walk
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    names: list[str] | None = None
    try:
        r = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=root, capture_output=True, env=env, timeout=60)
        if r.returncode == 0:
            names = [n for n in r.stdout.decode("utf-8", "replace").split("\0") if n]
    except (OSError, subprocess.SubprocessError):
        names = None
    if names is None:
        names = []
        for d, dirs, fs in os.walk(root):
            dirs[:] = [x for x in dirs if x not in SKIP_DIRS and not x.startswith(".")]
            names.extend(os.path.relpath(os.path.join(d, f), root).replace(os.sep, "/") for f in fs)
    out = []
    for n in dict.fromkeys(names):
        if n.startswith(".superlite/") or not os.path.isfile(os.path.join(root, n)):
            continue
        out.append(n)
    return out


def _under(path: str, folder: str) -> bool:  # path is folder or below it; folder may hold glob characters
    f = posixpath.normpath(folder.replace("\\", "/")).rstrip("/")
    return path == f or path.startswith(f + "/") or fnmatch.fnmatch(path, f) or fnmatch.fnmatch(path, f + "/*")


def _candidates(root: str, lang: str | None) -> list[str]:  # the tree's test files
    files = [f for f in _tree_files(root) if not any(x in DATA_DIRS for x in f.split("/")[:-1])]  # fixture data is no test file
    if lang == "python":
        paths = pytest_testpaths(root)
        scope = [] if paths else python_full_args(Path(root))  # the full run's scope without testpaths
        out = []
        for p in files:
            n = posixpath.basename(p)
            if not (n.startswith("test_") and n.endswith(".py") or n.endswith("_test.py")):
                continue
            if paths and not any(_under(p, t) for t in paths):
                continue
            if scope == ["tests"] and not p.startswith("tests/"):
                continue
            if scope == ["--ignore=bench"] and _under(p, "bench"):
                continue
            out.append(p)
        return out
    exts = RUNNER_EXT.get(lang, TEST_CODE_EXT)
    named = _js_name_rule(root)
    return [p for p in files if posixpath.splitext(p)[1] in exts and (is_js_test(p) if named and posixpath.splitext(p)[1] in JS_EXT else is_test_path(p))]


JS_NAME_RUNNER = re.compile(r"\b(?:vitest|jest)\b|\bbun\s+test\b")  # the runners that collect only named test files


def _js_name_rule(root: str) -> bool:  # the name rule holds only when the project's test command is vitest, jest or bun test; Mocha and node --test collect plain test/*.js
    cfg = _config_source(Path(root))[0] or {}
    cmd = cfg.get("test_file") or cfg.get("test")
    if not isinstance(cmd, str):
        return False
    if JS_NAME_RUNNER.search(cmd):
        return True
    pkg = jsonfile.read_object(Path(root) / "package.json") if re.match(r"\s*(?:npm|pnpm|yarn)\b", cmd) else None  # a package script hides the runner
    script = ((pkg or {}).get("scripts") or {}).get("test")
    if isinstance(script, str):  # the script names the runner: it decides before the dependencies do
        if JS_NAME_RUNNER.search(script):
            return True
        if re.search(r"\bmocha\b|\bnode\s+--test\b|\bava\b|\btap\b", script):
            return False
    deps = {**((pkg or {}).get("dependencies") or {}), **((pkg or {}).get("devDependencies") or {})}
    return "vitest" in deps or "jest" in deps


JS_TEST_NAME = re.compile(r"(?:\.test|\.spec|_test|_spec)\.[^.]+$")


def is_js_test(path: str) -> bool:  # a collected JS/TS test: a .test./.spec./_test/_spec name or a file under __tests__/; a plain helper under test/ is a source
    p = path.replace("\\", "/")
    return bool(JS_TEST_NAME.search(posixpath.basename(p))) or "__tests__" in p.split("/")[:-1]


JS_TOKEN = re.compile(r"""//[^\n]*|/\*.*?\*/|'[^'\\\n]*(?:\\.[^'\\\n]*)*'|"[^"\\\n]*(?:\\.[^"\\\n]*)*"|`[^`\\]*(?:\\.[^`\\]*)*`""", re.S)  # a JS/TS comment or string literal
JS_SPEC_LEAD = re.compile(r"(?:\bfrom|\bimport\s*\(?|\b(?:require|mock)\s*\()\s*$")  # the token before a module specifier
PY_TOKEN = re.compile(r"""#[^\n]*|'''[^\\']*(?:(?:\\.|'(?!''))[^\\']*)*'''|\"\"\"[^\\"]*(?:(?:\\.|"(?!""))[^\\"]*)*\"\"\"|'[^'\\\n]*(?:\\.[^'\\\n]*)*'|"[^"\\\n]*(?:\\.[^"\\\n]*)*\"""", re.S)  # a Python comment or string literal


def strip_js(text: str) -> str:  # blank JS/TS comments and string contents, keeping a string after from, import, import(, require( or mock(
    def sub(m: re.Match[str]) -> str:
        t = m.group(0)
        if t[0] == "/":  # a comment
            return " "
        return t if t[0] != "`" and JS_SPEC_LEAD.search(text, max(0, m.start() - 40), m.start()) else t[0] * 2
    return JS_TOKEN.sub(sub, text)


def strip_python(text: str) -> str:  # blank Python comments and string literals
    return PY_TOKEN.sub(lambda m: "" if m.group(0)[0] == "#" else m.group(0)[0] * 2, text)


JS_SPEC = re.compile(r"""(?:\bfrom\s*|\bimport\s*\(?\s*|\b(?:require|mock)\s*\(\s*)(['"])([^'"\n]+)\1""")  # a module specifier after from, import, import(, require( or mock(
PY_IMPORT = re.compile(r"^[ \t]*import[ \t]+([^\n;]+)", re.M)
PY_FROM = re.compile(r"^[ \t]*from[ \t]+(\.*[\w.]*)[ \t]+import[ \t]*(\([^)]*\)|[^\n;]*)", re.M)
JS_REEXPORT = re.compile(r"""\bexport\s*(?:type\b\s*)?(?:\*(?:\s*as\s+[\w$]+)?|\{[^}]*\})\s*from\s*(['"])([^'"\n]+)\1""")  # export [type] * | * as ns | { ... } from "spec", spaces optional around * and { }
JS_ABS_KEY = re.compile(r"[/\\]|[A-Za-z]:[/\\]")  # a key that starts at a filesystem root or a drive
JS_TS_TO_JS = {".ts": ".js", ".mts": ".mjs", ".cts": ".cjs", ".tsx": ".jsx"}


def _leaves(v: object) -> list[str]:  # every string leaf of a package.json value
    if isinstance(v, str):
        return [v]
    if isinstance(v, list):
        return [x for i in v for x in _leaves(i)]
    if isinstance(v, dict):
        return [x for i in v.values() for x in _leaves(i)]
    return []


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


class JsModules:  # root-relative module keys of a JS/TS specifier: relative, tsconfig paths and baseUrl, workspace packages once
    def __init__(self, root: str, texts: dict[str, str] | None = None) -> None:
        self.root = root
        self.texts = texts if texts is not None else {}
        self._files: set[str] | None = None  # the tree's files, read on first use
        self._pkgs: list[tuple[str, str, dict[str, Any]]] | None = None
        self._pats: dict[str, tuple[list[tuple[str, list[str]]], list[str]]] = {}  # folder -> (pattern, targets) list and baseUrl folders
        self._memo: dict[tuple[str, str], list[str]] = {}
        self._memo_f: dict[str, bool] = {}
        self._memo_re: dict[str, list[str]] = {}  # file -> keys of its re-exports

    def files(self) -> set[str]:
        if self._files is None:
            self._files = set(_tree_files(self.root))
        return self._files

    def packages(self) -> list[tuple[str, str, dict[str, Any]]]:  # named package.json files outside data folders once
        if self._pkgs is None:
            self._pkgs = []
            for f in sorted(self.files()):
                if posixpath.basename(f) != "package.json" or any(x in DATA_DIRS for x in f.split("/")[:-1]):
                    continue
                try:
                    data = json.loads((Path(self.root) / f).read_text(encoding="utf-8-sig", errors="replace"))
                except (OSError, ValueError):
                    continue
                if isinstance(data, dict) and isinstance(data.get("name"), str) and data["name"]:
                    self._pkgs.append((data["name"], posixpath.dirname(f), data))
        return self._pkgs

    def _rel(self, p: Path | str) -> str:  # root-relative posix path
        return posixpath.normpath(os.path.relpath(str(p), self.root).replace(os.sep, "/"))

    def _read_config(self, cfg: Path, pats: dict[str, list[str]], bases: list[str]) -> dict[str, Any]:  # add the paths patterns and baseUrl of one config; its own json
        try:  # an odd extends such as "./" must not abort selection
            res = _ts_config(Path(os.path.abspath(cfg)))
        except ValueError:
            return {}
        if res.get("base") is not None:
            bases.append(self._rel(res["base"]))
        if res.get("paths") is not None:
            table, anchor = res["paths"]
            where = self._rel(res["base"] if res.get("base") is not None else anchor)
            for pat, targets in table.items():
                if isinstance(targets, list):
                    pats.setdefault(pat, []).extend(posixpath.join(where, t) for t in targets if isinstance(t, str) and not JS_ABS_KEY.match(t))  # the template stays unnormalized until its wildcard is filled
        return res.get("data") or {}

    def config(self, folder: str) -> tuple[list[tuple[str, list[str]]], list[str]]:  # paths patterns and baseUrl folders that apply to files in folder once per folder
        if folder in self._pats:
            return self._pats[folder]
        files = self.files()
        found: str | None = None
        for name in ("tsconfig.json", "jsconfig.json"):
            d = folder
            while found is None:
                cand = posixpath.join(d, name) if d != "." else name
                if cand in files:
                    found = cand
                    break
                if d in ("", "."):
                    break
                d = posixpath.dirname(d) or "."
        pats: dict[str, list[str]] = {}
        bases: list[str] = []
        if found is not None:
            cfg = Path(self.root) / found
            refs = self._read_config(cfg, pats, bases).get("references")
            for r in refs if isinstance(refs, list) else []:
                p = r.get("path") if isinstance(r, dict) else None
                if isinstance(p, str):
                    t = Path(os.path.normpath(cfg.parent / p))
                    self._read_config(t if p.endswith(".json") else t / "tsconfig.json", pats, bases)
        self._pats[folder] = (list(pats.items()), bases)
        return self._pats[folder]

    def _alias(self, spec: str, folder: str) -> set[str]:  # keys from the longest matching paths pattern and the baseUrl folders
        pats, bases = self.config(folder)
        out = {posixpath.join(b, spec) for b in bases}
        best = -1
        hit: list[str] = []
        for pat, targets in pats:
            pre, star, suf = pat.partition("*")
            if star:
                ok = len(spec) >= len(pre) + len(suf) and spec.startswith(pre) and spec.endswith(suf)
                mid = spec[len(pre):len(spec) - len(suf)] if ok else ""
            else:
                ok, mid = spec == pat, ""
            rank = len(pre) if star else 1 << 30  # an exact alias outranks every wildcard
            if ok and rank > best:
                best, hit = rank, [t.replace("*", mid, 1) for t in targets]
        out.update(hit)
        return out

    def _package(self, spec: str) -> set[str]:  # keys of a workspace package entry or subpath
        out: set[str] = set()
        for name, folder, data in self.packages():
            if spec != name and not spec.startswith(name + "/"):
                continue
            sub = spec[len(name) + 1:]
            exp = data.get("exports")
            keyed = isinstance(exp, dict) and any(k.startswith(".") for k in exp)
            rels: list[str] = []
            if not sub:
                rels += _leaves(exp.get(".") if keyed else exp)  # type: ignore[union-attr]
                for k in ("source", "types", "typings", "module", "main"):
                    rels += _leaves(data.get(k)) if isinstance(data.get(k), str) else []
                rels += ["index", "src/index"]
            else:
                if keyed:
                    assert isinstance(exp, dict)
                    if "./" + sub in exp:
                        rels += _leaves(exp["./" + sub])
                    else:
                        best = -1
                        for k, v in exp.items():
                            pre, star, suf = k.partition("*")
                            s2 = "./" + sub
                            if star and "*" not in suf and len(s2) >= len(pre) + len(suf) and s2.startswith(pre) and s2.endswith(suf) and len(pre) > best:
                                best = len(pre)
                                rels = [t.replace("*", s2[len(pre):len(s2) - len(suf)]) for t in _leaves(v)]
                if not rels:
                    rels = [sub, "src/" + sub]
            out.update(posixpath.normpath(posixpath.join(folder, r)) for r in rels if not JS_ABS_KEY.match(r))  # an absolute target is never a project key
        return out

    def keys(self, spec: str, importer: str) -> list[str]:  # sorted root-relative module keys a specifier of the importing file can name
        folder = posixpath.dirname(importer) or "."
        memo = self._memo.get((spec, folder))
        if memo is not None:
            return memo
        if spec.startswith("/"):
            out: set[str] = set()
        elif spec.startswith(("./", "../")):
            out = {posixpath.join(folder, spec)}
        else:
            out = self._alias(spec, folder) | self._package(spec)
        res = sorted(k for k in {posixpath.normpath(k) for k in out if k} if k != ".." and not k.startswith("../") and not JS_ABS_KEY.match(k))
        self._memo[(spec, folder)] = res
        return res

    def _isfile(self, rel: str) -> bool:  # a root-relative file exists, asked once
        got = self._memo_f.get(rel)
        if got is None:
            got = self._memo_f[rel] = os.path.isfile(os.path.join(self.root, rel))
        return got

    def file_of(self, key: str) -> str | None:  # the tree file a module key resolves to
        files = self._isfile  # a disk check, so a call with given candidates and no alias never walks the tree
        ext = posixpath.splitext(key)[1]
        if ext in JS_EXT and files(key):
            return key
        back = {v: k for k, v in JS_TS_TO_JS.items()}
        if ext in back and files(key[:-len(ext)] + back[ext]):
            return key[:-len(ext)] + back[ext]
        for base in (key, posixpath.join(key, "index")):
            for e in (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs"):
                if files(base + e):
                    return base + e
        return None

    def _reexports(self, f: str) -> list[str]:  # keys of the `export ... from` specifiers of one tree file, read once
        got = self._memo_re.get(f)
        if got is None:
            text = self.texts.get(f)
            if text is None:
                try:
                    text = (Path(self.root) / f).read_text(encoding="utf-8", errors="replace")
                except OSError:
                    text = ""
                self.texts[f] = text
            got = sorted({k for m in JS_REEXPORT.finditer(strip_js(text)) for k in self.keys(re.split(r"(?<=.)[?#]", m.group(2), maxsplit=1)[0], f)})
            self._memo_re[f] = got
        return got

    def closure(self, keys: set[str]) -> set[str]:  # keys plus the keys reached through re-export chains, each file visited once
        out = set(keys)
        todo = list(keys)
        seen: set[str] = set()
        while todo:
            f = self.file_of(todo.pop())
            if f is None or f in seen:
                continue
            seen.add(f)
            for k in self._reexports(f):
                if k not in out:
                    out.add(k)
                    todo.append(k)
        return out


def _py_names(text: str, package: list[str]) -> set[str]:  # dotted module names a Python file imports, parents included
    text = strip_python(text)
    names: set[str] = set()
    for m in PY_IMPORT.finditer(text):
        for part in m.group(1).split(","):
            w = part.split(" as ")[0].strip()
            if re.fullmatch(r"\w+(?:\.\w+)*", w):
                names.add(w)
    for m in PY_FROM.finditer(text):
        mod = m.group(1)
        level = len(mod) - len(mod.lstrip("."))
        base = mod.lstrip(".")
        if level:
            keep = package[:len(package) - (level - 1)] if level - 1 <= len(package) else []
            base = ".".join(keep + ([base] if base else []))
        if base:
            names.add(base)
        for part in m.group(2).strip("()").replace("\n", " ").split(","):
            w = part.split(" as ")[0].strip()
            if re.fullmatch(r"\w+", w):
                names.add(f"{base}.{w}" if base else w)
    for n in list(names):
        bits = n.split(".")
        names.update(".".join(bits[:i]) for i in range(1, len(bits)))
    return names


def _py_source_names(src: str) -> set[str]:  # the dotted names a source file answers to: x.y.z, y.z, z
    stem = posixpath.splitext(src)[0]
    bits = [b for b in stem.split("/") if b and b != "."]
    if bits and bits[-1] == "__init__":
        bits = bits[:-1]
    return {".".join(bits[i:]) for i in range(len(bits))}


def importers(root: str, sources: list[str], cands: list[str] | None = None, texts: dict[str, str] | None = None) -> dict[str, list[str]]:  # source -> sorted test files that import it by a relative JS/TS specifier, a tsconfig/jsconfig paths or baseUrl alias, a workspace package name, a re-export chain (barrel), or a Python module name
    if cands is None:
        cands = _candidates(root, (resolve(root) or {}).get("language"))
    js_hits: dict[str, set[str]] = {}  # resolved specifier -> tests
    py_hits: dict[str, set[str]] = {}  # dotted name -> tests
    mods: JsModules | None = None  # built at the first JS/TS candidate
    for c in cands:
        ext = posixpath.splitext(c)[1]
        if ext not in JS_EXT and ext != ".py":
            continue
        if texts is not None and c in texts:
            text = texts[c]
        else:
            try:
                text = (Path(root) / c).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if texts is not None:
                texts[c] = text
        if ext == ".py":
            pkg = [b for b in posixpath.dirname(c).split("/") if b]
            for n in _py_names(text, pkg):
                py_hits.setdefault(n, set()).add(c)
        else:
            mods = mods or JsModules(root, texts)
            held: set[str] = set()
            for m in JS_SPEC.finditer(strip_js(text)):
                held.update(mods.keys(re.split(r"(?<=.)[?#]", m.group(2), maxsplit=1)[0], c))  # a leading  # is a package imports alias, not a fragment
            for k in mods.closure(held):
                js_hits.setdefault(k, set()).add(c)
    out: dict[str, list[str]] = {}
    for src in sources:
        stem, ext = posixpath.splitext(src)
        found: set[str] = set()
        if ext == ".py":
            for n in _py_source_names(src):
                found |= py_hits.get(n, set())
        elif ext in JS_EXT:
            keys = [src, stem]
            if ext in JS_TS_TO_JS:
                keys.append(stem + JS_TS_TO_JS[ext])
            if posixpath.basename(stem) == "index":
                keys.append(posixpath.dirname(stem) or ".")
            for k in keys:
                found |= js_hits.get(k, set())
        found.discard(src)
        out[src] = sorted(found)
    return out


NC_FILTER = re.compile(r"\bran 0 tests?\b|\bExecuted 0 tests?\b|\bno tests? ran\b|\bNo test files found\b|\bno tests? (?:found|matched)\b|\bdid not match any tests?\b|\bcollected 0 items\b", re.I)
NC_ERROR = re.compile(r"\berror:")
NC_BUILD_END = re.compile(r"\*\* BUILD FAILED \*\*|\bxcodebuild failed\b")
NC_JSON_ERRORS = re.compile(r'^"(?:linker_)?errors" : ([1-9]\d*),?$')
NC_JSON_LINE = re.compile(r'^[{}\[\],\s]*$|^"[^"]*"\s*:')
NC_RESULT = re.compile(r"^\s*(?:Test (?:Case|Suite) '.*' (?:passed|failed)|[✔✓✗✘]\s|(?:PASS|FAIL)\s+\S|(?:not )?ok \d+\b|--- (?:PASS|FAIL):|test \S+ \.\.\. (?:ok|FAILED))")


def no_count_cause(rc: int, parsed: dict[str, Any], text: str) -> tuple[str, str, list[str]]:  # (incident kind, cause, up to 3 log lines) of a run that ended with no test count
    lines = [ln.strip() for ln in ANSI.sub("", text).split("\n")]

    def cut(ln: str) -> str:
        return ln[:120]

    named = [ln for ln in lines if ln and not ln.startswith("run_tests:") and not NC_JSON_LINE.match(ln)]
    errs = [ln for ln in named if NC_ERROR.search(ln)]
    end = next((ln for ln in named if NC_BUILD_END.search(ln)), None)
    counts = next((m.group(0).rstrip(",") for ln in lines if (m := NC_JSON_ERRORS.match(ln))), None)

    def build() -> tuple[str, str, list[str]]:
        out = [cut(ln) for ln in errs[:2]]
        if end or counts:
            out.append(cut(end or counts or ""))
        return "build failed before the tests", "the build failed before the tests ran", out

    if rc != 0 and (end or NC_BUILD_END.search(str(parsed.get("marker") or "")) or parsed.get("error")):  # only a failed-build marker, a parsed error or an xcodebuild failure beats a zero-test line
        return build()
    hit = next((ln for ln in named if NC_FILTER.search(ln)), None)
    if hit:
        return "filter matched no test", "the filter matched no test", [cut(hit)]
    if rc != 0 and (errs or counts):
        return build()
    seen = [cut(ln) for ln in named if NC_RESULT.match(ln)]
    if seen:
        return "summary not read", "the output holds test results run_tests cannot read", seen[:3]
    return "no test count", "its filter may select nothing", [cut(ln) for ln in named[-2:]]


def test_files(root: str) -> list[str]:  # the tree's collected test files, sorted
    return sorted(_candidates(root, (resolve(root) or {}).get("language")))


def _full_trigger(root: str, p: str, cmd_words: set[str], full_globs: list[str]) -> bool:
    parts = p.split("/")
    if parts[-1] in AFFECTED_FULL_NAMES or any(x in DATA_DIRS for x in parts[:-1]):
        return True
    if p in (CONFIG, TEST_MAP) or p in cmd_words:
        return True
    return any(fnmatch.fnmatch(p, g) for g in full_globs if isinstance(g, str))


def select_affected(root: str, changed: list[str]) -> dict[str, Any]:  # tests a change touches; never runs a test, never writes a file
    changed = list(dict.fromkeys(posixpath.normpath(c.replace("\\", "/")) for c in changed))
    tmap = jsonfile.read_object(Path(root) / TEST_MAP)
    spec = resolve(root) or {}
    cmd_words: set[str] = set()
    try:
        for w in shlex.split(spec.get("command") or ""):
            n = posixpath.normpath(w)
            if (Path(root) / n).is_file():
                cmd_words.add(n)
    except ValueError:
        pass
    full = tmap.get("_full")
    full_globs = full if isinstance(full, list) else []
    for p in changed:
        if _full_trigger(root, p, cmd_words, full_globs):
            return {"full": True, "trigger": p, "selected": [], "reasons": {}, "untested": []}
    cands = _candidates(root, spec.get("language"))
    cset = set(cands)
    reasons: dict[str, str] = {}
    texts: dict[str, str] = {}  # each test file read at most once
    imported = importers(root, [p for p in changed if p not in cset], cands, texts)
    swift_dirs = None
    untested = []

    def add(hits: list[str], why: str) -> bool:
        for h in hits:
            reasons.setdefault(h, why)  # first reason wins
        return bool(hits)

    def text(c: str) -> str:
        if c not in texts:
            try:
                texts[c] = (Path(root) / c).read_text(encoding="utf-8", errors="replace")
            except OSError:
                texts[c] = ""
        return texts[c]

    for p in changed:
        hit = False
        stem = posixpath.splitext(posixpath.basename(p))[0]
        if p in cset:
            hit = add([p], "changed") or hit
        if has_related(root):
            try:
                hit = add([h for h in resolve_related(root, p) if h in cset], "related") or hit
            except FileNotFoundError:
                pass
        if not is_test_path(p):
            def base(c: str) -> str:  # candidate stem with one test prefix or suffix removed
                s = posixpath.splitext(posixpath.basename(c))[0]
                if s.startswith("test_"):
                    return s[5:]
                return next((s[:-len(x)] for x in NAME_SUFFIXES if s.endswith(x)), s)
            hit = add([c for c in cands if base(c) == stem], "name") or hit
        parts = p.split("/")
        if "Sources" in parts[:-2]:
            m = parts[parts.index("Sources") + 1]
            if swift_dirs is None:
                swift_dirs = swift_target_map(Path(root))["dirs"]
            for folder, names in sorted(swift_dirs.items()):
                if f"{m}Tests" in names:
                    hit = add([c for c in cands if _under(c, folder)], "module") or hit
        for key, val in tmap.items():
            if key == "_full" or not fnmatch.fnmatch(p, key):
                continue
            for v in (val if isinstance(val, list) else [val]):
                if not isinstance(v, str):
                    continue
                if any(ch in v for ch in "*?["):
                    hit = add([c for c in cands if fnmatch.fnmatch(c, v)], "map") or hit
                elif v in cset:
                    hit = add([v], "map") or hit
        if stem:
            word = re.compile(rf"\b{re.escape(stem)}\b")
            hit = add([c for c in cands if c != p and word.search(text(c))], "mention") or hit
        hit = add(imported.get(p, []), "import") or hit
        if not hit and not is_test_path(p) and p not in untested and (Path(root) / p).exists():  # a deleted path is never untested
            untested.append(p)
    return {"full": False, "selected": sorted(reasons), "reasons": dict(sorted(reasons.items())), "untested": untested}


def check_command(cfg: dict[str, Any], origin: str, root: Path, notes: list[str] | None = None) -> str:  # the config's "check" command; a non-string is ignored with a note
    value = cfg.get("check")
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    note = f'{origin}: "check" must be a command string; ignored'
    if notes is not None:
        notes.append(note)
        return ""
    mark = (str(Path(root).resolve()), origin, "check", repr(value))
    if mark not in _SAID_CHECK:
        _SAID_CHECK.add(mark)
        print(f"testcmd: {note}", file=sys.stderr)
    return ""


def side_check(root: Path) -> dict[str, Any]:  # {"check": value} from the project's own test-cmd.json when it holds one, else {}; read as pythonpath/related are (F-T1-1)
    d = jsonfile.read_object(Path(root) / CONFIG)
    return {"check": d["check"]} if "check" in d else {}


def resolve(root: str | Path = ".", paths: Sequence[str] = (), notes: list[str] | None = None) -> dict[str, Any] | None:
    """-> {"language", "python": bool, "command": str|None, "junit": str, "env": {}, "setup": str, "check": str, "source"} or None."""
    root = Path(root)
    cfg, src, origin = config_source(root)
    if cfg is None:
        return None
    lang = cfg.get("language") or "unknown"
    iso = cfg["isolate"] if isinstance(cfg.get("isolate"), bool) else lang in ISOLATE_LANGS  # explicit config wins
    side = {} if "check" in cfg else side_check(root)  # no command config carries check: the file's own side key (F-T1-1)
    check = check_command(side or cfg, CONFIG if side else origin, root, notes)
    if cfg.get("test") is None and cfg.get("language") == "python":
        return {"language": "python", "python": True, "command": None, "junit": "", "env": {}, "setup": "", "source": src, "origin": origin, "isolate": iso, "lock": lock_enabled(cfg), "destinations": destinations(cfg), "not_code": not_code_globs(cfg), "cwd": cfg.get("cwd", ""), "check": check, "paths_dropped": False}
    files = " ".join(f'"{p}"' if " " in p else p for p in paths)
    template = cfg.get("test_file") or cfg["test"]
    dropped = bool(paths) and not any(sl in template for sl in ("{files}", "{names}", "{only_testing}"))  # the command cannot take the paths
    command = template.replace("{files}", files) if paths else cfg["test"]
    if paths and "{files}" not in template:  # a test_file without {files} runs everything
        command = template
    unfiltered = False
    if "{names}" in command:
        swiftish = bool(paths) and (lang == "swift" or any(str(p).endswith(".swift") for p in paths))
        names = swift_names(root, list(paths)) if swiftish else None
        if swiftish and names is None:  # a path outside every test target
            unfiltered = True
            note = f"{next((p for p in paths if str(p).endswith('.swift')), paths[0])} is not in a test target; running the unfiltered test command"
            if notes is not None:
                notes.append(note)
            else:
                print(f"testcmd: {note}", file=sys.stderr)
        else:
            text = "|".join(names) if names is not None else names_filter(paths)
            command = NAMES_SLOT.sub(lambda m: text if not text or _in_quotes(m.string[:m.start()]) else shlex.quote(text), command)  # quoted unless the template quotes it
    if unfiltered:
        command = cfg["test"].replace("{names}", "").replace("{only_testing}", "")
    elif "{only_testing}" in command:  # only an Xcode template pays for suite detection and its warning
        ids = only_testing(paths, root, notes)
        if ids is None:  # a path outside every test target: the unfiltered test command
            command = cfg["test"].replace("{names}", "").replace("{only_testing}", "")
        else:
            if is_maxapp_command(command):  # maxapp takes --only Target/Suite pairs
                ids = " ".join("--only " + shlex.quote(t.split(":", 1)[1]) for t in shlex.split(ids))
            command = command.replace("{only_testing}", ids)
    return {"language": lang, "isolate": iso, "python": False, "command": command, "junit": cfg.get("junit") or "",
            "env": cfg.get("env") or {}, "setup": cfg.get("setup") or "", "source": src, "origin": origin, "lock": lock_enabled(cfg), "destinations": destinations(cfg), "not_code": not_code_globs(cfg), "cwd": cfg.get("cwd", ""), "check": check, "paths_dropped": dropped}


def unfiltered_paths(root: str | Path, paths: list[str]) -> list[str]:  # the paths resolve would widen to the unfiltered `test` command; prints nothing (#1119)
    root = Path(root)
    cfg = config_source(root)[0]
    if cfg is None or (cfg.get("test") is None and cfg.get("language") == "python"):
        return []
    template = cfg.get("test_file") or cfg["test"]
    if "{only_testing}" in template:  # wins over {names}, as in resolve
        return [p for p in paths if xcode_only_testing(root, [p], [])[0] is None]
    if "{names}" in template and (cfg.get("language") == "swift" or any(str(p).endswith(".swift") for p in paths)):
        return [p for p in paths if swift_names(root, [p]) is None]
    return []


NAME_PATTERNS = [r"^--- FAIL: (\S+)", r"^test (\S+) \.\.\. FAILED", r"^\s*(?:FAIL|✗|×|✕)\s+(.+?)\s*$", r"^\s*Failed\s+((?:[\w`]+(?:\.|::|/))+[\w`]\S*)",  # a dotted, `::` or path name: "Failed to connect" is no test
                 r"^\s*\d+\)\s+(.+?)\s*$"]
COUNT_PASSED = [r"(\d+)\s+passed", r"Passed!?.*?Passed:\s*(\d+)", r"test result: \w+\. (\d+) passed", r"^ok\s+\S+", ]


def _parse_xcode(lines: list[str], rc: int) -> dict[str, Any] | None:  # Swift Testing + XCTest counts, summed; None when nothing printed
    st_total = xc_total = xc_failed = xc_skipped = 0
    names: list[str] = []
    st_names: list[str] = []
    st_passed: dict[str, int] = {}  # distinct Swift Testing names that passed
    st_skipped: dict[str, int] = {}
    xc_skip_names: list[str] = []  # XCTest `C.t` of each skipped case
    ended: set[str] = set()  # every test that passed, failed or was skipped, in any launch
    open_now: set[str] = set()  # started and not ended in this launch
    crashed: dict[str, int] = {}  # started, then the process died
    restarts = 0
    par_pass: dict[str, int] = {}  # parallel testing: `Test case 'X' passed on`
    par_fail: dict[str, int] = {}
    seen = False
    after_top, top_seen, last_xc = False, False, (0, 0, 0)  # after_top: the next Executed line follows a top-level suite end
    for ln in lines:
        m = re.search(r"Test run with (\d+) tests?", ln)  # one per bundle, summed
        if m:
            st_total, seen = st_total + int(m.group(1)), True
            open_now.clear()  # the launch ended normally
        if re.search(r"Test Suite '(?:All|Selected) tests' (?:passed|failed)", ln):
            after_top, top_seen = True, True
        m = re.match(r"\s*[✘✗] Test (?!run with)(.+?) failed after", ln)
        if m:
            n = re.sub(r" with \d+ test cases$", "", m.group(1))  # a parameterized test is one test
            ended.add(n)
            open_now.discard(n)
            if n not in st_names:
                st_names.append(n)
        m = re.match(r"\s*✔ Test (?!run with)(.+?) passed after", ln)
        if m:
            n = re.sub(r" with \d+ test cases$", "", m.group(1))
            ended.add(n)
            open_now.discard(n)
            st_passed[n] = 1
        m = re.match(r"\s*━ Test (?!run with)(.+?) with \d+ test cases passed after", ln) or re.match(r"\s*━ Test (?!run with)(.+?) passed after", ln)  # known issues still pass
        if m:
            ended.add(m.group(1))
            open_now.discard(m.group(1))
            st_passed[m.group(1)] = 1
        m = re.match(r"\s*[➜➠] Test (.+?) skipped", ln)
        if m:
            ended.add(m.group(1))
            open_now.discard(m.group(1))
            st_skipped[m.group(1)] = 1
        m = re.match(r"\s*◇ Test (?!run |case )(.+?) started", ln)
        if m:
            open_now.add(m.group(1))
        if ln.startswith("Restarting after unexpected exit"):  # the process died: what was still running is the culprit
            restarts += 1
            for n in sorted(open_now):
                crashed[n] = 1
            open_now.clear()
        m = re.search(r"Executed (\d+) tests?, with (?:(\d+) tests? skipped and )?(\d+) failures?", ln)  # per-bundle top-level lines are summed
        if m:
            last_xc, seen = (int(m.group(1)), int(m.group(3)), int(m.group(2) or 0)), True  # no top-level line at all: the last one wins
            if after_top:
                xc_total, xc_failed, xc_skipped, after_top = xc_total + last_xc[0], xc_failed + last_xc[1], xc_skipped + last_xc[2], False
        m = re.match(r"\s*Test Case '-\[(?:\w+\.)?(\w+) (\w+)\]' failed", ln)
        if m and f"{m.group(1)}.{m.group(2)}" not in names:
            names.append(f"{m.group(1)}.{m.group(2)}")
        m = re.match(r"\s*Test Case '-\[(?:\w+\.)?(\w+) (\w+)\]' skipped", ln)
        if m and f"{m.group(1)}.{m.group(2)}" not in xc_skip_names:
            xc_skip_names.append(f"{m.group(1)}.{m.group(2)}")
        m = re.match(r"\s*Test case '(.+)' (passed|failed) on ", ln)  # parallel testing prints one line per test
        if m:
            (par_fail if m.group(2) == "failed" else par_pass)[m.group(1)] = 1
    if not seen and (par_pass or par_fail):  # parallel run: distinct tests, a failure beats a pass
        fails = list(dict.fromkeys(n for n in par_fail))
        passed = len([n for n in par_pass if n not in par_fail])
        return {"passed": passed, "failed": len(fails) or (1 if rc else 0), "skipped": 0, "names": fails[:50], "tail": lines[-40:], "empty": "", "counted": True, "reasons": {}, "skipped_names": [], **_error_marker(lines), **_synthesized(len(fails), rc)}
    if not seen and not st_passed and not st_names:
        return None
    if not top_seen:
        xc_total, xc_failed, xc_skipped = last_xc
    gone = [n for n in crashed if n not in ended]  # a bystander that later ran is not the culprit
    skipped = len(st_skipped) + xc_skipped
    if restarts or (not st_total and (st_passed or st_names)):  # partial totals after a crash, or no run total at all: count the tests themselves
        st_ok = len([n for n in st_passed if n not in st_names])
        fail = len(st_names) + len(gone) + xc_failed
        passed = st_ok + max(xc_total - xc_failed - xc_skipped, 0)
    else:
        fail = len(st_names) + xc_failed
        passed = max(st_total + xc_total - fail - skipped, 0)
    return {"passed": passed, "failed": fail or (1 if rc else 0), "skipped": skipped,
            "names": (st_names + [f"{n} (crashed)" for n in gone] + names)[:50], "tail": lines[-40:], "empty": "", "counted": True, "reasons": {}, "skipped_names": (list(st_skipped) + xc_skip_names)[:50], **_error_marker(lines), **_synthesized(fail, rc)}


def _synthesized(failed: int, rc: int) -> dict[str, bool]:  # the key only when a red exit's one failure counts no failed test (#1491): an exact-shape caller stays valid
    return {"synthesized": True} if rc and not failed else {}


def _error_marker(lines: list[str]) -> dict[str, Any]:  # first compiler error line and the last ** ... ** marker
    err = next((ln.strip() for ln in lines if re.search(r":\d+(?::\d+)?: error:", ln) and ": error: -[" not in ln), "")  # an XCTest assertion line is no compiler error
    mark = next((ln.strip() for ln in reversed(lines) if re.fullmatch(r"\s*\*\* [A-Z ]+ \*\*\s*", ln)), "")
    return {"error": err, "marker": mark}


PYTEST_SUMMARY = re.compile(r"^(?:=+ )?(\d+ [a-z]+(?:, \d+ [a-z]+)*) in \d+(?:\.\d+)?(?:s| seconds)(?: \(\d+:\d\d:\d\d\))?(?: =+)?$")  # pytest's final line, anchored so quoted summaries in failure output never match
NOISE = re.compile(r"^job\.sh: waiting for a free job slot")  # the remote server's placement line is never test output


def _reason_line(lines: list[str], tid: str) -> int:  # the last `<path>:<n>:` line in the id's failure section above the short summary, else 0
    path, _, rest = tid.partition("::")
    want = rest.replace("::", ".") if rest else f"ERROR collecting {path}"
    inside, line = False, 0
    for ln in lines:
        s = ln.strip()
        h = re.match(r"^_{3,} (.+?) _{3,}$", s)
        if h or re.match(r"^=+ .* =+$", s):
            inside = bool(h) and h.group(1) == want
        elif inside:
            m = re.match(rf"^{re.escape(path)}:(\d+):", s)
            line = int(m.group(1)) if m else line
    return line


def _parse_pytest(lines: list[str], rc: int) -> tuple[int, int, int, list[str], dict[str, Any]] | None:
    """Counts and short-summary ids from pytest's last summary line, or None when there is none."""
    idx = [i for i, ln in enumerate(lines) if PYTEST_SUMMARY.match(ln.strip())]
    if not idx:
        return None
    end = idx[-1]  # the last summary line wins
    word = {}
    last = PYTEST_SUMMARY.match(lines[end].strip())
    assert last is not None  # idx held only matching lines
    for n, w in re.findall(r"(\d+) ([a-z]+)", last.group(1)):
        word[w] = word.get(w, 0) + int(n)
    passed = word.get("passed", 0) + word.get("xpassed", 0)
    failed = word.get("failed", 0) + word.get("error", 0) + word.get("errors", 0)
    skipped = word.get("skipped", 0) + word.get("xfailed", 0)
    heads = [i for i in range(end) if re.match(r"^=+ short test summary info =+$", lines[i].strip())]
    names: list[str] = []
    start = heads[-1] + 1 if heads else end
    while not heads and start > 0 and re.match(r"^(?:FAILED|ERROR) ", lines[start - 1].strip()):  # no header: the FAILED/ERROR run right above the summary line
        start -= 1
    reasons: dict[str, tuple[str, int]] = {}  # id -> (message, traceback line)
    for ln in lines[start:end] if rc else []:
        m = re.match(r"^(?:FAILED|ERROR) (.+?)(?: - (.*))?$", ln.strip())
        if m and m.group(1) not in names and len(names) < 50:
            names.append(m.group(1)[:120])
            reasons[names[-1]] = ((m.group(2) or "").strip()[:160], _reason_line(lines[:start], m.group(1)))
    return passed, failed, skipped, names, reasons


def _pytest_skipped(lines: list[str]) -> list[str]:
    """JUnit-form ids of the unfolded `SKIPPED <node id>` lines in pytest's last short test summary."""
    ends = [i for i, ln in enumerate(lines) if PYTEST_SUMMARY.match(ln.strip())]
    heads = [i for i, ln in enumerate(lines) if re.match(r"^=+ short test summary info =+$", ln.strip())]
    if not ends or not heads or heads[-1] >= ends[-1]:  # no summary block above the summary line
        return []
    found: list[str] = []
    for ln in lines[heads[-1] + 1:ends[-1]]:
        m = re.match(r"^SKIPPED (?!\[\d+\] )(.+?)(?: - .*)?$", ln.strip())
        if not m:
            continue
        head, bracket, params = m.group(1).partition("[")
        parts = head.split("::")
        name = parts[-1] + bracket + params if len(parts) > 1 else re.sub(r"\.py$", "", parts[0]).replace("/", ".")  # a module-level skip is named by its dotted module
        jid = f"{parts[0]}::{name}"
        if jid not in found and len(found) < 50:
            found.append(jid)
    return found


LOG_STAMP = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}")  # an xctest console log line's timestamp prefix (#1091)


def _int_key(d: dict[str, Any], key: str) -> int | None:  # an int that is not a bool, else None
    v = d.get(key)
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _xcsift_blocks(lines: list[str]) -> list[dict[str, Any]]:  # every top-level xcsift summary object of the output, in order
    text = "\n".join(lines)
    starts: list[int] = []
    pos = 0
    for ln in lines:
        starts.append(pos)
        pos += len(ln) + 1
    dec = json.JSONDecoder()
    blocks: list[dict[str, Any]] = []
    i = 0
    while i < len(lines):
        stripped = lines[i].lstrip()
        if not stripped.startswith("{"):
            i += 1
            continue
        try:
            got, end = dec.raw_decode(text, starts[i] + len(lines[i]) - len(stripped))
        except ValueError:
            i += 1
            continue
        sm = got.get("summary") if isinstance(got, dict) else None
        if isinstance(sm, dict) and (_int_key(sm, "passed_tests") is not None or _int_key(sm, "failed_tests") is not None):
            blocks.append(got)
            i = max(i + 1, bisect.bisect_right(starts, end - 1))  # resume after the block: its failed_tests[] braces are never candidates
        else:
            i += 1
    return blocks


def xcsift_summary(lines: list[str], rc: int) -> dict[str, Any] | None:  # counts summed over every xcsift summary block, failing tests and sites, else None
    if not any('"passed_tests"' in ln or '"failed_tests"' in ln for ln in lines):
        return None
    blocks = _xcsift_blocks(lines)
    if not blocks:
        return None
    passed = failed = skipped = n_err = n_link = n_log = 0
    log_first = ""  # the first dropped console log line (#1091)
    def _failed_list(o: dict[str, Any]) -> list[Any]:
        v = o.get("failed_tests")
        return v if isinstance(v, list) else []

    quiet = not rc and not any(max(_int_key(o["summary"], "failed_tests") or 0, sum(1 for e in _failed_list(o) if isinstance(e, dict) and str(e.get("test") or "").strip())) for o in blocks)  # exit 0 and no block counted a failed test
    names: list[str] = []
    reasons: dict[str, tuple[str, int]] = {}
    sites: list[tuple[str, int, str]] = []
    errors: list[str] = []
    bare_failed = False  # a block that says status failed and counted nothing or kept an error
    for obj in blocks:
        sm = obj["summary"]
        bp, bf, bs = (_int_key(sm, k) or 0 for k in ("passed_tests", "failed_tests", "skipped_tests"))
        entries = obj.get("failed_tests")
        named = 0
        for e in entries if isinstance(entries, list) else []:
            if not isinstance(e, dict):
                continue
            name = str(e.get("test") or "").strip()[:120]
            if not name:
                continue
            named += 1
            if name in names or len(names) >= 50:
                continue
            msg = str(e.get("message") or "").strip()[:160]
            line = _int_key(e, "line") or 0
            path = e["file"] if isinstance(e.get("file"), str) else ""
            names.append(name)
            reasons[name] = (msg, line)
            sites.append((path, line, f"{name}: {msg or 'failed'}"))
        bf = max(bf, named)
        passed, failed, skipped = passed + bp, failed + bf, skipped + bs
        built = bool(bp or bf or bs)  # a block that counted tests built: only its errors with a line (compiler, test site) stay
        kept = dropped = 0
        errs = obj.get("errors")
        for e in (errs if isinstance(errs, list) else []):
            if not isinstance(e, dict):
                continue
            msg = str(e.get("message") or "").strip()
            path = (e.get("file") if isinstance(e.get("file"), str) else "").replace("\u200b", "").strip()
            if LOG_STAMP.match(path) or (not _int_key(e, "line") and (built or quiet)):  # a console log line, not a failure (#1091)
                dropped += 1
                n_log += 1
                log_first = log_first or (f"{path}: {msg}" if path else msg)[:160]
                continue
            kept += 1
            if len(errors) >= 5:
                continue
            errors.append(f"{path}:{_int_key(e, 'line') or 0}: {msg}" if path else msg)
        bare_failed = bare_failed or (obj.get("status") == "failed" and (kept > 0 or (not built and not dropped)))
        if not built:
            n_err += max((_int_key(sm, "errors") or 0) - dropped, 0)
            n_link += _int_key(sm, "linker_errors") or 0
    counted = bool(passed or failed or skipped)
    synth = _synthesized(failed, rc)
    if not failed and (rc or bare_failed):
        failed = 1
    mk = _error_marker(lines)
    if errors:
        error = errors[0]
    elif n_err > 0 or n_link > 0:
        error = f"xcsift summary: {n_err} errors, {n_link} linker errors"
    else:
        error = mk["error"]
    empty = "" if counted or errors or n_err > 0 or n_link > 0 else "xcsift summary: 0 passed, 0 failed tests"
    return {"passed": passed, "failed": failed, "skipped": skipped, "names": names, "reasons": reasons, "sites": sites, "counted": counted, "empty": empty, "format": "xcsift", "error": error, "errors": errors, "marker": mk["marker"], "skipped_names": [], "tail": lines[-40:], **({"log_lines": n_log, "log_line": log_first} if n_log else {}), **synth}


def _parse_unittest(lines: list[str], rc: int) -> tuple[int, int, int, list[str], dict[str, Any]] | None:
    """Counts summed over every `Ran N tests in Xs` line with an OK / FAILED verdict below it (#1092), or None when none counts or all ran 0 tests."""
    passed = failed = skipped = total = 0
    for i, ln in enumerate(lines):
        m = re.match(r"^Ran (\d+) tests? in \d+(?:\.\d+)?s$", ln)
        if not m:
            continue
        nxt = next((x.strip() for x in lines[i + 1:] if x.strip()), "")  # the verdict is the first non-blank line below
        v = re.match(r"^(?:OK|FAILED)(?: \((.*)\))?$", nxt)
        if not v:
            continue
        k = {w: 0 for w in ("failures", "errors", "skipped", "expected failures", "unexpected successes")}
        for key, val in re.findall(r"([a-z ]+?)=(\d+)", v.group(1) or ""):
            k[key.strip()] = k.get(key.strip(), 0) + int(val)
        n = int(m.group(1))
        bad = k["failures"] + k["errors"] + k["unexpected successes"]
        skip = k["skipped"] + k["expected failures"]  # expected failures count as skipped, like pytest's xfailed
        total += n
        failed += bad
        skipped += skip
        passed += max(0, n - bad - skip)
    if not total:
        return None
    names: list[str] = []
    reasons: dict[str, tuple[str, int]] = {}
    for i, ln in enumerate(lines if rc else []):  # names and reasons are failures: only a red exit collects them
        h = re.match(r"^(FAIL|ERROR|UNEXPECTED SUCCESS): (\S+) \(([^)]+)\)$", ln)
        if not h:
            continue
        tid = h.group(3) if h.group(3).endswith("." + h.group(2)) else f"{h.group(3)}.{h.group(2)}"  # python 3.10 and older name the class only
        tid = tid[:120]
        if tid in names or len(names) >= 50:
            continue
        names.append(tid)
        if h.group(1) == "UNEXPECTED SUCCESS":
            reasons[tid] = ("unexpected success", 0)
            continue
        last, seen_own = "", False
        for x in lines[i + 1:]:
            sep = bool(re.match(r"^(?:=+|-+)$", x.strip())) and len(x.strip()) >= 70
            if sep and not seen_own and x.strip()[0] == "-":  # the header's own dash line
                seen_own = True
                continue
            if sep or re.match(r"^Ran \d+ tests? in ", x):
                break
            if seen_own and x.strip():
                last = x.strip()
        if last:
            reasons[tid] = (last[:160], 0)
    return passed, failed, skipped, names, reasons


NODE_LINE = re.compile(r"^(ℹ|#) (tests|suites|pass|fail|cancelled|skipped|todo|duration_ms) (\d+(?:\.\d+)?)$")  # a node --test summary line: column 0, one space
NODE_TAP_FAIL = re.compile(r"^\s*not ok \d+ - (.+)$")
NODE_SPEC_FAIL = re.compile(r"^\s*✖ (.+) \(\d+(?:\.\d+)?ms\)$")


def _parse_node(lines: list[str], rc: int) -> tuple[int, int, int, list[str], dict[str, Any]] | None:
    """Counts summed over every node --test summary block (spec or TAP) holding tests, pass and fail, or None (#1301)."""
    blocks: list[dict[str, Any]] = []
    block: dict[str, Any] = {}
    prefix = ""
    for ln in [*lines, ""]:  # the empty line closes the last block
        m = NODE_LINE.match(ln)
        if block and (not m or m.group(1) != prefix or m.group(2) in block):
            if {"tests", "pass", "fail"} <= set(block):
                blocks.append(block)
            block = {}
        if m:
            prefix = m.group(1)
            block[m.group(2)] = int(float(m.group(3)))
    if not blocks:
        return None
    total = lambda *keys: sum(b.get(k, 0) for b in blocks for k in keys)
    names: list[str] = []
    for ln in lines if rc else []:  # names are failures: only a red exit collects them
        tap = NODE_TAP_FAIL.match(ln)
        if tap and re.search(r" # (?:SKIP|TODO)\b", tap.group(1), re.I):
            continue
        m = tap or NODE_SPEC_FAIL.match(ln)
        if m and m.group(1)[:120] not in names and len(names) < 50:
            names.append(m.group(1)[:120])
    return total("pass"), total("fail", "cancelled"), total("skipped", "todo"), names, {}


def parse_output(text: str, rc: int) -> dict[str, Any]:
    """Best-effort counts and failing test names from a runner's plain output (no JUnit).

    A pytest branch reads the last summary line and the short summary's FAILED/ERROR ids; the remote
    server's `job.sh: waiting for a free job slot` line is dropped before parsing."""
    lines = [ANSI.sub("", ln).replace("\u200b", "").rstrip() for ln in text.splitlines()]  # zero-width spaces prefix some Swift Testing lines
    lines = [ln for ln in lines if not NOISE.match(ln)]
    xc = _parse_xcode(lines, rc)
    if xc is not None:
        return xc
    xs = xcsift_summary(lines, rc)
    if xs is not None:
        return xs
    names: list[str] = []
    reasons: dict[str, tuple[str, int]] = {}
    py = _parse_pytest(lines, rc)
    py = _parse_unittest(lines, rc) if py is None else py  # python -m unittest, summed over chained runs (#1092)
    skipped_names = _pytest_skipped(lines) if py is not None else []
    node = _parse_node(lines, rc) if py is None else None
    summary = [ln for ln in lines if re.match(r"\s*Tests:?\s+\d", ln)]  # vitest `Tests  3 failed | 15 passed (18)`, jest `Tests: 3 failed, 15 passed, 18 total`
    py = node if py is None and not summary else py  # node --test summary blocks replace the generic count (#1301)
    for ln in lines if rc and py is None else []:  # names are failures: only a red exit collects them
        for pat in NAME_PATTERNS:
            m = re.match(pat, ln)
            if m and re.search(r"\s[\d.]+s$", m.group(1)):  # go's `FAIL<TAB>package<TAB>0.003s` summary line is not a test
                break
            if m and m.group(1) not in names and len(names) < 50:
                names.append(m.group(1)[:120])
                break
    blob = "\n".join(lines)
    if py is not None:  # pytest, unittest or node: the runner's own summary
        passed, failed, skipped, names, reasons = py
    elif summary:  # the runner's own total wins over per-file and per-test lines
        part = lambda word: sum(int(x) for x in re.findall(rf"(\d+)\s+{word}\b", summary[-1]))
        passed, failed, skipped = part("passed"), part("failed"), part("skipped") + part("todo") + part("pending")
        if node is not None:  # vitest or jest chained with node --test: neither total hides the other (#1301)
            passed, failed, skipped = passed + node[0], failed + node[1], skipped + node[2]
            names = (names + [n for n in node[3] if n not in names])[:50]
    else:
        count = lambda word: sum(int(x) for x in re.findall(rf"(?<![=:])\b(\d+)\s+{word}\b", blob)) + sum(int(x) for x in re.findall(rf"\b{word}\s*[=:]\s*(\d+)", blob, re.I))  # "7 passed", "passed=7", "Passed: 7"
        passed = count("passed") + count("passing")  # vitest, jest, cargo, dotnet, mocha, key=value
        passed += len(re.findall(r"^ok\s+\S+", blob, re.M))  # go: one line per package
        failed = max(count("failed") + count("failing"), len(names) if rc else 0)
        skipped = sum(int(x) for x in re.findall(r"(\d+)\s+(?:skipped|pending)", blob))
    counted = bool(passed or failed or skipped)
    synth = _synthesized(failed, rc)
    if rc and not failed:  # a red exit with nothing parsed is one failure, not counted
        failed = 1
    empty = "" if counted else next((ln.strip() for ln in lines if re.search(r"\bno tests? (?:files? )?(?:found|ran|to run)|\b0 tests? (?:ran|run|found)|^Ran 0 tests? in |\bno matching tests?(?: cases?)?\b", ln, re.I)), "")  # the runner's own "no tests" line
    return {"passed": passed, "failed": failed, "skipped": skipped, "names": names, "tail": lines[-40:], "empty": empty, "counted": counted, "reasons": reasons, "skipped_names": skipped_names, **_error_marker(lines), **synth}


def pythonpath_derived(root: str | Path) -> list[str]:  # every folder below the root holding a pytest.ini, sorted (#1387)
    root = Path(root)
    found: list[str] = []
    for dirpath, dirs, files in os.walk(root):
        rel = Path(dirpath).relative_to(root)
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__") and len(rel.parts) < 8]
        if rel.parts and "pytest.ini" in files:
            found.append(rel.as_posix())
    return sorted(found)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split(chr(10))[0])
    ap.add_argument("--fast", nargs="*", default=[])
    ap.add_argument("--root", default=None)
    ap.add_argument("--shared", action="store_true")
    ap.add_argument("--plan")
    ap.add_argument("--propose", action="store_true")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--test")
    ap.add_argument("--test-file")
    ap.add_argument("--language")
    a = ap.parse_args(argv)
    if a.root is not None:
        root = Path(a.root)
    elif a.plan:
        from superlite.core import state
        root = state.plan_dir(a.plan).parent
    else:
        from superlite.core import state
        root = state.default_root()
    if a.propose:
        prop, target = propose(root), config_target(root, a.shared, a.plan)
        print(json.dumps({"proposal": prop["config"] if prop else None, "from": prop["from"] if prop else None,
                          "target": target.as_posix(), "exists": target.exists()}))
        rnote = remote_note(root)
        if rnote:
            print(f"testcmd: {rnote}", file=sys.stderr)
        return 0
    if a.write:
        _, source, origin = config_source(root)
        target = config_target(root, a.shared, a.plan)
        if source == "test-cmd.json":
            print(f"testcmd: {origin} already sets the test command; nothing written", file=sys.stderr)
            rnote = remote_note(root)
            if rnote:
                print(f"testcmd: {rnote}", file=sys.stderr)
            return 2
        if target.exists():
            print(f"testcmd: {target.as_posix()} exists; nothing written", file=sys.stderr)
            return 2
        prop = propose(root)
        if prop:
            cfg = dict(prop["config"])
        else:
            lang = _language_for(root, detect(root))
            cfg = {"language": lang} if lang else {}
        if a.test:
            cfg["test"] = a.test
            cfg.pop("test_file", None)
        if a.test_file:
            cfg["test_file"] = a.test_file
        if a.language:
            cfg["language"] = a.language
        form = remote_test_file(cfg.get("test"), cfg.get("test_file"))
        if form:
            cfg["test_file"] = form
            tool = ship_tool.name() or "ship tool"
            print(f'testcmd: "test" runs through {tool} remote, so "test_file" does too: {form}', file=sys.stderr)
        derived = pytest_test_file(a.test) if a.test and not cfg.get("test_file") else None
        if derived:
            cfg["test_file"] = derived
            print(f'testcmd: "test_file" derived from the pytest "test", so --fast PATHS runs only them: {derived}', file=sys.stderr)
        if not cfg.get("test"):
            print("testcmd: nothing to write: no project test script, Makefile test target or marker file found; pass --test CMD", file=sys.stderr)
            return 1
        order = {k: cfg[k] for k in ("language", "test", "test_file") if k in cfg}
        order.update({k: v for k, v in cfg.items() if k not in order})
        path = write_config(root, order, target)
        print(f"wrote {path.as_posix()}: {order['test']}")
        if not order.get("test_file") and not any(slot in order["test"] for slot in PATH_SLOTS):
            print("""testcmd: WARNING: "test" has no {files} and no "test_file", so run_tests --fast PATHS runs the whole command; pass --test-file '<command> {files}'""", file=sys.stderr)
        _, src, origin = config_source(root)
        if src == "test-cmd.json":
            reads = origin if os.path.isabs(origin) else (Path(root) / origin).resolve().as_posix()
        else:
            reads = f"no test-cmd.json ({origin})"
        print(f"testcmd: run_tests in {Path(root).resolve().as_posix()} reads {reads}")
        return 0
    try:
        spec = resolve(root, a.fast)
        if spec and spec.get("python") and spec.get("command") is None:  # the default pytest run has no configured command (#806)
            try:
                spec = {**spec, "command": shlex.join(python_command(root, a.fast)), "default_command": True}
            except pyrun.PytestUnavailable as e:
                print(f"testcmd: {e}", file=sys.stderr)
        derived = pythonpath_derived(root) if spec else []
        if derived and spec:
            spec = {**spec, "pythonpath_derived": derived}
        print(json.dumps(spec))
        note = seed_note(root)
        if note:
            print(f"testcmd: {note}", file=sys.stderr)
        rnote = remote_note(root)
        if rnote:
            print(f"testcmd: {rnote}", file=sys.stderr)
    except UnknownTestName as e:
        print(f"testcmd: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
