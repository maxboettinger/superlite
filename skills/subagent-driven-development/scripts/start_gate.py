#!/usr/bin/env python3
"""Start gate for `plan_tools lint --stable`: no build starts in a shared checkout by accident.

Modes, checked in this order: resumed (the root's .superlite/stable.json exists), no-repo, linked
(a linked git worktree), in-place (plan header `**Worktree:** none`), shared (blocked).
An in-place run records the files already dirty at the first lint, so commit_task can tell them
from changes made during the run. Stdlib only.
"""
from __future__ import annotations

import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package
from superlite.core import git as core_git  # noqa: E402

RULING = "- Ruling: in-place run - plan header **Worktree:** none - cost if wrong: collisions with other sessions in this checkout"


class Gate(NamedTuple):
    ok: bool
    mode: str
    messages: list[str]
    baseline: list[str]


def opt_out(plan_text: str) -> bool:
    head = re.split(r"^## ", plan_text, maxsplit=1, flags=re.M)[0]
    return re.search(r"^\s*\*\*Worktree:\*\*\s*none\b", head, re.I | re.M) is not None


def topic(plan: str | Path) -> str:
    return re.sub(r"^\d{4}-\d{2}-\d{2}-", "", Path(plan).name.removesuffix(".md"))


def dirty(root: str | Path, plan: str | Path) -> list[str]:
    """-> sorted project-relative POSIX paths git reports dirty, without the plan's folder and .superlite/."""
    root = Path(root)
    pre = subprocess.run(["git", "-C", str(root), "rev-parse", "--show-prefix"], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout.strip()
    r = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "-z", "--untracked-files=all"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    parts = r.stdout.split("\0")
    paths: list[str] = []
    i = 0
    while i < len(parts):
        e = parts[i]
        i += 1
        if len(e) < 4:
            continue
        paths.append(e[3:])
        if e[0] in "RC" or e[1] in "RC":  # the next entry is the old name, dirty too
            if i < len(parts) and parts[i]:
                paths.append(parts[i])
            i += 1
    try:
        folder = Path(plan).resolve().parent.relative_to(root.resolve()).as_posix()
    except ValueError:
        folder = "."
    out: set[str] = set()
    for p in paths:
        if pre:
            if not p.startswith(pre):
                continue
            p = p[len(pre):]
        if p.startswith(".superlite/") or (folder != "." and p.startswith(folder + "/")):
            continue
        out.add(p)
    return sorted(out)


def check(root: str | Path, plan: str | Path, cwd: str | Path, sl: str | Path) -> Gate:
    import state  # noqa: E402
    refusal = state.run_entry_refusal()  # a T3 child or unknown thread starts no run, even a resumed one
    if refusal:
        return Gate(False, state.harness_profile(), [refusal], [])
    root = Path(root)
    if (root / ".superlite" / "stable.json").exists():
        return Gate(True, "resumed", [], [])
    if core_git.no_repo_reason(root):
        return Gate(True, "no-repo", [], [])
    msgs: list[str] = []
    try:
        inside = Path(cwd).resolve().is_relative_to(root.resolve())
    except (OSError, ValueError):
        inside = True
    if not inside:
        msgs.append(f"WARN: this session's directory {Path(cwd).resolve().as_posix()} is outside the run root {root.as_posix()}. "
                    f"Claude Code: EnterWorktree path={root.as_posix()}; other harnesses: cd {root.as_posix()}")
    if core_git.is_linked(root):
        return Gate(True, "linked", msgs, [])
    try:
        text = Path(plan).read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    if opt_out(text):
        base = dirty(root, plan)
        return Gate(True, "in-place", [f"IN-PLACE: dirty before start: {', '.join(base) or 'none'}"] + msgs, base)
    return Gate(False, "shared", [
        f"lint --stable: BLOCKED: {root.as_posix()} is the shared checkout, not a worktree",
        f"run: {shlex.quote(str(sl))} worktree ensure {shlex.quote(topic(plan))}",
        "or add **Worktree:** none to the plan header"] + msgs, [])


def report(gate: Gate, root: str | Path) -> None:  # file
    """Print the gate's messages (stdout for IN-PLACE, stderr otherwise); log an in-place run once."""
    for m in gate.messages:
        print(m, file=sys.stdout if gate.ok and m.startswith("IN-PLACE") else sys.stderr)
    if gate.ok and gate.mode == "in-place":
        f = Path(root) / ".superlite" / "progress.md"
        old = f.read_text(encoding="utf-8", errors="replace") if f.is_file() else ""
        if RULING not in old.splitlines():
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(old + ("" if not old or old.endswith("\n") else "\n") + RULING + "\n", encoding="utf-8")
