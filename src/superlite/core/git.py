"""Small git helpers several layers share (W2.0, from backlog_state, finish, next_tasks, orchestrator, testcmd and worktree).

L0: stdlib only. `_main_checkout_root` runs `git rev-parse` and answers only for a linked worktree; it is not
`superlite.core.proc.main_checkout`, which reads `.git` files and answers for any checkout. The donors re-export.
"""
from __future__ import annotations

import re
import subprocess
from collections.abc import Callable, Iterable
from pathlib import Path


def main_root(start: Path) -> Path:
    try:
        r = subprocess.run(["git", "-C", str(start), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                           capture_output=True, text=True, check=True)
    except (subprocess.CalledProcessError, OSError):
        raise RuntimeError("not in a git repository") from None
    return Path(r.stdout.strip()).parent.resolve()


def _default_ref(g: Callable[..., tuple[int, str, str]], top: str | Path) -> str | None:  # spawns: the default branch ref a run branched from, None when none exists
    rc, out, _ = g(top, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD")
    names = ([out] if not rc and out else []) + ["origin/main", "main", "master"]
    for n in names:
        if g(top, "rev-parse", "--verify", "-q", f"{n}^{{commit}}")[0] == 0:
            return n
    return None


def _glob_rx(g: str) -> str:
    out, i = "", 0
    while i < len(g):
        if g.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif g[i] == "*":
            out, i = out + "[^/]*", i + 1
        else:
            out, i = out + re.escape(g[i]), i + 1
    return out


def owns_match(path: str, owns: Iterable[str]) -> bool:
    path = path.replace("\\", "/")
    for o in owns:
        if "*" in o:  # glob (Wave 0 owns): `**/` also matches the root
            if re.fullmatch(_glob_rx(o), path):
                return True
        elif o.endswith("/"):
            if path.startswith(o):
                return True
        elif path == o or path.startswith(o + "/"):
            return True
    return False


def changed_since(root: Path, ref: str, files: list[str]) -> list[str]:
    """The files (regular files, or deleted ones) whose working-tree blob differs from ref's, sorted."""
    if not files:
        return []
    want = set(files)
    run = subprocess.run(["git", "-C", str(root), "ls-tree", "-r", "-z", ref, "--", *files], capture_output=True, text=True)
    if run.returncode:  # ref no longer exists (rebased, pruned): compare with HEAD
        run = subprocess.run(["git", "-C", str(root), "ls-tree", "-r", "-z", "HEAD", "--", *files], capture_output=True, text=True)
    out = run.stdout
    old = {}
    for ent in out.split("\0"):
        head, _, path = ent.partition("\t")
        if path in want:
            old[path] = head.split()[2]
    live = sorted(f for f in want if (root / f).is_file())
    now_ = {}
    if live:
        hashed = subprocess.run(["git", "-C", str(root), "hash-object", "--", *live],
                                capture_output=True, text=True).stdout.split()
        now_ = dict(zip(live, hashed))
    return sorted(f for f in want if now_.get(f) != old.get(f) and (f in now_ or f in old))


def _main_checkout_root(root: Path) -> Path | None:  # the main checkout's folder when root is a linked worktree, else None
    try:
        out = subprocess.run(["git", "-C", str(root), "rev-parse", "--git-common-dir"], capture_output=True, text=True, timeout=10)
        if out.returncode != 0 or not out.stdout.strip():
            return None
        common = (Path(root) / out.stdout.strip()).resolve()
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if common == (Path(root) / ".git").resolve():  # the main checkout itself
        return None
    return common.parent


def git(root: str | Path, *args: str) -> tuple[int, str, str]:
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def is_linked(root: str | Path) -> bool:
    try:
        text = (Path(root) / ".git").read_text(encoding="utf-8", errors="replace")
    except OSError:  # no .git file (a directory raises too)
        return False
    for line in text.splitlines():
        if line.startswith("gitdir:"):
            parts = line[7:].strip().replace("\\", "/").rstrip("/").split("/")
            return len(parts) >= 2 and parts[-2] == "worktrees"
    return False


def no_repo_reason(start: str | Path) -> str:
    """-> why `start` is not usable as a repository ('' when it is)."""
    if git(start, "rev-parse", "--show-toplevel")[0]:
        return "no git repository"
    if git(start, "rev-parse", "--verify", "-q", "HEAD")[0]:
        return "no commit yet"
    return ""
