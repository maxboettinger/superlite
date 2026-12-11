#!/usr/bin/env python3
"""Brief check at send: flag a brief whose ROOT names a missing folder or whose mutation recipe cannot apply.

    brief_check.problems(path) -> up to 5 texts, one per missing absolute ROOT and per `git apply -R` recipe that cannot apply (never raises; reads the brief, runs read-only git)
    brief_check.note(problems) -> "" for none, else "Brief check (sl, before sending): a; b."

A recipe is a backtick span holding `git apply` and `-R`/`--reverse`, else such a whole line. A `|` splits a `git show`/`git diff`
producer from `git apply`; the pair runs as `git apply --check -R` and never writes. Any other `;`, `&`, `>`, `<`, `$`,
backtick or a second `|` skips the recipe, as does a producer option beyond -p, --patch, --binary, --format=, --pretty=.
"""
from __future__ import annotations

import os
import re
import shlex
import subprocess
from pathlib import Path

CAP = 200_000
MAX = 5
ROOT = re.compile(r"^[ \t]*(?:[-*][ \t]+)?((?:ROOT[ \t]*=|Root:)[ \t]*)(/[^\s`]*)", re.M)
SHA = re.compile(r"^[0-9a-f]{7,40}$")
UNSAFE = re.compile(r"[;&><$`]")


def _git(args: list[str], cwd: str, data: bytes | None = None) -> subprocess.CompletedProcess[bytes]:  # git call, 10 s cap
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    return subprocess.run(["git", *args], cwd=cwd, input=data, capture_output=True, timeout=10, env=env)


def _recipes(text: str) -> list[str]:
    """The recipe strings in the brief, in order."""
    out: list[str] = []
    for line in text.split("\n"):
        spans = re.findall(r"`([^`]+)`", line)
        picked = [x.strip() for x in spans if "git apply" in x and re.search(r"(?:^|\s)(?:-R|--reverse)(?:\s|$)", x)]
        if not picked and "git apply" in line and re.search(r"(?:^|\s)(?:-R|--reverse)(?:\s|$)", line) and "`" not in line:
            picked = [line.strip()]
        out.extend(picked)
    return out


def _first_line(data: bytes) -> str:
    lines = data.decode("utf-8", "replace").strip().split("\n")
    return lines[0].strip() if lines and lines[0].strip() else "git apply failed"


def _recipe(rec: str, root: str) -> str:
    """The problem text for one recipe, or "" when it applies or is skipped."""
    parts = rec.split("|")
    if len(parts) > 2 or any(UNSAFE.search(p) for p in parts):
        return ""
    try:
        argvs = [shlex.split(p) for p in parts]
    except ValueError:
        return ""
    apply_argv = argvs[-1]
    if apply_argv[:2] != ["git", "apply"]:
        return ""
    keep = [a for a in apply_argv[2:] if re.match(r"^-p\d+$", a)]
    where = [a for a in apply_argv[2:] if not a.startswith("-")]
    try:
        if len(argvs) == 2:
            prod = argvs[0]
            if len(prod) < 2 or prod[0] != "git" or prod[1] not in ("show", "diff") or where:
                return ""
            if any(a.startswith("-") and a not in ("--", "-p", "--patch", "--binary") and not a.startswith(("--format=", "--pretty=")) for a in prod[2:]):  # only allow-listed options
                return ""
            made = _git([prod[1], "--no-ext-diff", "--no-textconv", "--no-color", *prod[2:]], root)
            if made.returncode != 0:
                return ""
            data = made.stdout
        else:
            if len(where) != 1:
                return ""
            target = Path(root) / where[0]
            if not target.is_file():
                if SHA.match(where[0]) and _git(["cat-file", "-t", where[0] + "^{commit}"], root).returncode == 0:
                    return f"recipe `{rec}` names a commit, not a patch file (`git show {where[0]} | git apply -R` applies it)"
                return ""
            data = target.read_bytes()
        done = _git(["apply", "--check", "-R", *keep], root, data)
    except (OSError, subprocess.SubprocessError):
        return ""
    if done.returncode == 0:
        return ""
    return f"recipe `{rec}` does not apply in {root}: {_first_line(done.stderr)} (a later commit rewrote those lines: build the mutation by hand)"


def problems(path: str) -> list[str]:
    """Up to 5 problem texts for the brief at PATH; [] when it cannot be read."""
    try:
        with open(path, "rb") as f:
            text = f.read(CAP).decode("utf-8", "replace")
    except (OSError, ValueError):
        return []
    try:
        out: list[str] = []
        roots: list[str] = []
        for m in ROOT.finditer(text):
            folder = m.group(2).rstrip(".,;:)'\"")
            if os.path.isdir(folder):
                roots.append(folder)
            else:
                label = m.group(1).strip()
                out.append(f"{label}{'' if label.endswith('=') else ' '}{folder} names a folder that does not exist")
        recipes = _recipes(text)
        root = roots[0] if roots else ""
        if recipes and not root:
            top = _git(["rev-parse", "--show-toplevel"], str(Path(path).resolve().parent))
            root = top.stdout.decode("utf-8", "replace").strip() if top.returncode == 0 else ""
        for rec in recipes if root else []:
            msg = _recipe(rec, root)
            if msg:
                out.append(msg)
        return out[:MAX]
    except Exception:  # never raises
        return []


def note(problems: list[str]) -> str:
    """The sentence a brief message appends; "" when there is no problem."""
    return f"Brief check (sl, before sending): {'; '.join(problems)}." if problems else ""
