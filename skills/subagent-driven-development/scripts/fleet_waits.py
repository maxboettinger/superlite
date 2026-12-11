#!/usr/bin/env python3
"""Finds the test or build command a busy worker waits on: its pane's shell, the process tree below it, `ps` (#909)."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import herdr_client as hc  # noqa: E402
import ship_tool  # noqa: E402

LABEL_MAX = 40  # a label is cut to this many characters
BG_MAX: int = 80  # a background command is cut to this many characters
SHELLS = ("sh", "bash", "zsh", "dash", "ksh")
QUOTE = re.compile(r"""'\\''|'"'"'""")  # a single quote inside '...': the POSIX form and Claude Code's
EVAL = re.compile(rf"\beval '((?:[^']|{QUOTE.pattern})*)'")  # the quoted text of a first eval '...'
INTERP = re.compile(r"^(python[\d.]*|bash|sh|node)$")  # programs that run a script named in their arguments
BUILD = ("xcodebuild", "gradle", "gradlew")  # a build tool that is a command by itself
SUBCMD = ("swift", "cargo", "go")  # a tool whose `test` or `build` is the command
NODEPM = ("npm", "pnpm", "yarn", "bun")  # a package manager whose `test` is the command


def _cut(text: str, limit: int = LABEL_MAX) -> str:  # at most `limit` characters, ended at a word when possible
    if len(text) <= limit:
        return text
    head = text[:limit]
    if text[limit] != " " and " " in head:
        head = head.rsplit(" ", 1)[0]
    return head.rstrip()


def _script(words: list[str]) -> tuple[str, list[str]] | None:  # (program, rest) of an interpreter line, or None when it runs inline code
    i = 0
    while i < len(words):
        w = words[i]
        if w == "-c":
            return None
        if w == "-m" and i + 1 < len(words):
            return words[i + 1], words[i + 2:]
        if not w.startswith("-"):
            return re.sub(r"\.(py|js|sh)$", "", w.rsplit("/", 1)[-1]), words[i + 1:]
        i += 1
    return None


def label(args: object) -> str | None:  # the short name of a test or build command line, or None
    words = str(args).split()
    if not words:
        return None
    b, rest = words[0].rsplit("/", 1)[-1], words[1:]
    if INTERP.match(b):
        got = _script(rest)
        if got is None:
            return None
        b, rest = got
    first = rest[0] if rest else ""
    if b == "run_tests":
        out = [b] + rest
    elif b == "sl" and first == "run_tests":
        out = rest
    elif b in ("pytest", "py.test"):
        out = ["pytest"] + rest
    elif b in BUILD:
        out = [b] + rest
    elif (b in SUBCMD or b == ship_tool.name()) and first in ("test", "build"):
        out = [b] + rest
    elif b in NODEPM and (first == "test" or rest[:2] == ["run", "test"]):
        out = [b] + rest
    else:
        return None
    return _cut(" ".join(out))


def etime_s(text: object) -> int | None:  # ps etime ([[dd-]hh:]mm:ss) as seconds, or None
    m = re.fullmatch(r"(?:(\d+)-)?(?:(\d+):)?(\d+):(\d+)", str(text).strip())
    if not m:
        return None
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return ((d * 24 + h) * 60 + mi) * 60 + s


def waits_on(roots: Mapping[str, int], procs: Iterable[tuple[int, int, int, str]]) -> dict[str, tuple[str, int]]:  # {worker: (label, seconds)} of the matching descendant nearest each root
    kids = {}
    for pid, ppid, secs, args in procs:
        kids.setdefault(ppid, []).append((pid, secs, args))
    out: dict[str, tuple[str, int]] = {}
    for wid, root in roots.items():
        level, seen = [root], {root}
        while level:
            nxt: list[int] = []
            hits: list[tuple[str, int]] = []
            for node in level:
                for pid, secs, args in kids.get(node, []):
                    if pid in seen:
                        continue
                    seen.add(pid)
                    nxt.append(pid)
                    lab = label(args)
                    if lab:
                        hits.append((lab, secs))
            if hits:
                out[wid] = max(hits, key=lambda h: h[1])
                break
            level = nxt
    return out


def _ps() -> list[tuple[int, int, int, str]]:  # one `ps` listing as (pid, ppid, seconds, args)
    r = subprocess.run(["ps", "-axo", "pid=,ppid=,etime=,args="], capture_output=True, text=True, timeout=10, check=True)
    rows: list[tuple[int, int, int, str]] = []
    for line in r.stdout.splitlines():
        parts = line.split(None, 3)
        if len(parts) < 4 or not parts[0].isdigit() or not parts[1].isdigit():
            continue
        secs = etime_s(parts[2])
        if secs is not None:
            rows.append((int(parts[0]), int(parts[1]), secs, parts[3]))
    return rows


def _base(args: str) -> str:  # basename of the first word, a login shell's leading `-` dropped
    words = args.split(None, 1)
    return words[0].rsplit("/", 1)[-1].lstrip("-") if words else ""


def _runs_command(args: str) -> bool:  # a shell started with -c (or a short-option word ending in c)
    if _base(args) not in SHELLS:
        return False
    return any(w.startswith("-") and not w.startswith("--") and w.endswith("c") for w in args.split()[1:])


def _below(pid: int, kids: Mapping[int, list[tuple[int, int, str]]]) -> list[tuple[int, int, str]]:  # every strict descendant as (pid, seconds, args)
    out: list[tuple[int, int, str]] = []
    todo, seen = [pid], {pid}
    while todo:
        for row in kids.get(todo.pop(), []):
            if row[0] not in seen:
                seen.add(row[0])
                todo.append(row[0])
                out.append(row)
    return out


def bg_leaves(root: int, procs: list[tuple[int, int, int, str]]) -> list[str]:  # the command of each background shell below root, longest-running first
    kids = {}
    for pid, ppid, secs, args in procs:
        kids.setdefault(ppid, []).append((pid, secs, args))
    shells = []
    for pid, secs, args in _below(root, kids):
        if not _runs_command(args):
            continue
        under = _below(pid, kids)
        if not any(_base(a) == "claude" for _, _, a in under):
            shells.append((-secs, pid, args, under))
    nested = {r[0] for _, _, _, under in shells for r in under}  # a shell below another shell is listed with that one
    out = []
    for _, pid, args, under in sorted(s for s in shells if s[1] not in nested):
        quoted = EVAL.search(args)
        if quoted:
            text = QUOTE.sub("'", quoted.group(1))
        else:
            leaves = [r for r in under if not kids.get(r[0])]
            text = min(leaves, key=lambda r: (-r[1], r[0]))[2] if leaves else args
        out.append(_cut(text, BG_MAX))
    return out


def bg_leaf(root: int, procs: list[tuple[int, int, int, str]]) -> str | None:  # the command of the longest-running shell below root, or None
    return (bg_leaves(root, procs) or [None])[0]


def bg_commands(pane_id: str) -> list[str]:  # bg_leaves of the pane's shell; any failure gives []
    try:
        info: Any = hc._pick(hc.call(["pane", "process-info", "--pane", pane_id]), "process_info")  # parsed JSON
        return bg_leaves(int(info["shell_pid"]), _ps())
    except (hc.HerdrError, OSError, subprocess.SubprocessError, KeyError, TypeError, ValueError):
        return []


def bg_command(pane_id: str) -> str | None:  # bg_leaf of the pane's shell; any failure gives None
    try:
        info: Any = hc._pick(hc.call(["pane", "process-info", "--pane", pane_id]), "process_info")  # parsed JSON
        return bg_leaf(int(info["shell_pid"]), _ps())
    except (hc.HerdrError, OSError, subprocess.SubprocessError, KeyError, TypeError, ValueError):
        return None


def suffixes(sd: str | Path | None, workers: Mapping[str, Mapping[str, Any]]) -> dict[str, str]:  # {worker: " waits on <label> <time>"} for busy local workers; any failure gives {}
    roots = {}
    try:
        for wid, w in workers.items():
            if w.get("state") != "busy" or w.get("machine") or not w.get("pane_id"):
                continue
            info: Any = hc._pick(hc.call(["pane", "process-info", "--pane", w["pane_id"]]), "process_info")  # parsed JSON
            roots[wid] = int(info["shell_pid"])
        if not roots:
            return {}
        found = waits_on(roots, _ps())
    except (hc.HerdrError, OSError, subprocess.SubprocessError, KeyError, TypeError, ValueError):
        return {}
    return {wid: f" waits on {lab} " + (f"{secs // 60} min" if secs >= 60 else f"{secs} s") for wid, (lab, secs) in found.items()}


def missing_flags(argv: Sequence[str], live: str) -> list[str]:  # the recorded --flag names (each once, in order, --resume and -- left out) the live command line lacks
    have = {w.split("=", 1)[0] for w in live.split() if w.startswith("--")}
    out: list[str] = []
    for w in argv:
        name = w.split("=", 1)[0]
        if w.startswith("--") and len(name) > 2 and name != "--resume" and name not in have and name not in out:
            out.append(name)
    return out


def claude_args(root: int, procs: list[tuple[int, int, int, str]]) -> str | None:  # the command line of the claude process nearest below root (lowest pid on a tie), or None
    kids: dict[int, list[tuple[int, str]]] = {}
    for pid, ppid, _secs, args in procs:
        kids.setdefault(ppid, []).append((pid, args))
    level, seen = [root], {root}
    while level:
        rows = sorted(r for pid in level for r in kids.get(pid, []) if r[0] not in seen)
        hit = next((args for _pid, args in rows if _base(args) == "claude"), None)
        if hit is not None:
            return hit
        seen.update(pid for pid, _ in rows)
        level = [pid for pid, _ in rows]
    return None


def launch_drift(pane_id: str, argv: Sequence[str], procs: list[tuple[int, int, int, str]] | None = None) -> list[str] | None:  # recorded flags the pane's live claude lacks; None when it cannot be told
    if not any(w.startswith("--") for w in argv):
        return None
    try:
        info: Any = hc._pick(hc.call(["pane", "process-info", "--pane", pane_id]), "process_info")  # parsed JSON
        live = claude_args(int(info["shell_pid"]), _ps() if procs is None else procs)
    except (hc.HerdrError, OSError, subprocess.SubprocessError, KeyError, TypeError, ValueError):
        return None
    if live is None:
        return None
    miss = missing_flags(argv, live)
    if not miss or any(w.split("=", 1)[0] == "--resume" for w in live.split()):  # every flag is there, or Herdr resumed it bare
        return miss
    return None  # a claude not started by a resume may be a partial listing: unknown
