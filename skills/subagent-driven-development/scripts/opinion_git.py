#!/usr/bin/env python3
"""Git side of `sl opinion`: snapshot commits through a temporary index, the checkout guard and the guarded removal of T3 checkouts.

The real index is never touched: every tree is built in its own index file, removed in a `finally`.
"""

# Complexity notation:
# f = files in the checkout, r = refs below one run's checkpoint prefix, d = changed paths, p = protected paths
from __future__ import annotations  # O(1)

import os  # O(1)
import subprocess  # O(1)
from pathlib import Path  # O(1)
from typing import TYPE_CHECKING, Any  # O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Sequence  # O(1)

OPINION_REF = "refs/superlite/opinion/"  # O(1)
CHECKPOINT_ROOT = "refs/superlite/"  # O(1)
IDENT = {"GIT_AUTHOR_NAME": "superlite opinion", "GIT_AUTHOR_EMAIL": "superlite@localhost",  # O(1)
         "GIT_COMMITTER_NAME": "superlite opinion", "GIT_COMMITTER_EMAIL": "superlite@localhost"}  # O(1)


class SnapshotError(Exception):  # the checkout could not be snapshot, for example outside a repository | O(1)
    pass  # O(1)


def _env(extra: dict[str, str] | None = None) -> dict[str, str]:  # git hook variables dropped, so -C picks the repository | O(1)
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}  # O(1)
    env.update(extra or {})  # O(1)
    return env  # O(1)


def _git(cwd: Path, *args: str, env: dict[str, str] | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:  # O(git)
    try:  # O(1)
        p = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, encoding="utf-8", env=_env(env))  # O(git)
    except OSError as e:  # O(1)
        raise SnapshotError(f"git: {e}") from e  # O(1)
    if check and p.returncode != 0:  # O(1)
        msg = next((x.strip() for x in (p.stderr + p.stdout).splitlines() if x.strip()), f"exit {p.returncode}")  # O(output)
        raise SnapshotError(f"git {args[0]}: {msg}")  # O(1)
    return p  # O(1)


def _toplevel(root: Path) -> Path:  # the git root of `root`; `root` itself when git cannot tell | O(1)
    try:  # O(1)
        p = _git(root, "rev-parse", "--show-toplevel", check=False)  # O(1)
    except SnapshotError:  # O(1)
        return root  # O(1)
    return Path(p.stdout.strip()) if p.returncode == 0 and p.stdout.strip() else root  # O(1)


def _state_rel(root: Path, sd: Path) -> str | None:  # the state folder relative to the git root; None outside it or at the root | O(1)
    top = _toplevel(root).resolve()  # O(1)
    try:  # O(1)
        rel = sd.resolve().relative_to(top)  # O(1)
    except ValueError:  # state folder outside the repository | O(1)
        return None  # O(1)
    return rel.as_posix() if rel.parts else None  # the state folder is the git root: nothing sensible to exclude | O(1)


def state_excludes(root: Path, sd: Path) -> list[str]:  # exclude pathspec for the state folder, relative to the git root | O(1)
    rel = _state_rel(root, sd)  # O(1)
    if rel is None:  # O(1)
        return []  # O(1)
    try:  # --no-index: a committed state folder is dropped from the temporary index, so only the ignore rules count | O(1)
        ignored = _git(_toplevel(root), "check-ignore", "-q", "--no-index", "--", rel, check=False).returncode == 0  # O(1)
    except SnapshotError:  # git missing: keep the exclude | O(1)
        ignored = False  # O(1)
    if ignored:  # add -A never adds an ignored folder, and an exclude of one makes it exit 1 | O(1)
        return []  # O(1)
    return [f":(exclude){rel}"]  # O(1)


def tree_of(root: Path, sd: Path, index: Path) -> str:  # the checkout's tree, untracked included, state folder left out | O(f)
    top = _toplevel(root)  # O(1)
    env = {"GIT_INDEX_FILE": str(index.resolve())}  # O(1)
    rel = _state_rel(root, sd)  # O(1)
    try:  # O(1)
        _git(top, "read-tree", "HEAD", env=env)  # O(f)
        if rel is not None:  # a state folder committed in HEAD leaves the temporary index; the real one keeps it | O(f)
            _git(top, "rm", "-r", "--cached", "-q", "--ignore-unmatch", "--", rel, env=env)  # O(f)
        _git(top, "add", "-A", "--", ".", *state_excludes(root, sd), env=env)  # O(f)
        return _git(top, "write-tree", env=env).stdout.strip()  # O(f)
    finally:  # O(1)
        index.resolve().unlink(missing_ok=True)  # O(1)
        Path(str(index.resolve()) + ".lock").unlink(missing_ok=True)  # O(1)


def _head(root: Path) -> str:  # O(1)
    return _git(root, "rev-parse", "--verify", "HEAD^{commit}").stdout.strip()  # O(1)


def snapshot(root: Path, sd: Path, nonce: str, *, folder: Path | None = None, prefix: str = OPINION_REF,
             caller: str = "sl opinion") -> dict[str, str]:  # commit the checkout as it is to refs/superlite/opinion/<nonce> | O(f)
    head = _head(root)  # raises SnapshotError outside a repository, before any file is written | O(1)
    folder = folder if folder is not None else sd / "opinions"  # O(1)
    folder.mkdir(parents=True, exist_ok=True)  # O(1)
    tree = tree_of(root, sd, folder / f"index-{nonce}")  # O(f)
    sha = _git(root, "commit-tree", tree, "-p", head, "-m", f"{caller} snapshot {nonce}", env=IDENT).stdout.strip()  # O(1)
    ref = prefix + nonce  # O(1)
    _git(root, "update-ref", ref, sha)  # O(1)
    return {"sha": sha, "tree": tree, "head": head, "ref": ref}  # O(1)


def delete_ref(root: Path, ref: str, prefix: str = OPINION_REF) -> None:  # delete one ref below `prefix`; any other ref raises ValueError; a missing one is no error | O(1)
    if not ref.startswith(prefix) or len(ref) == len(prefix):  # O(1)
        raise ValueError(f"not an opinion ref: {ref}")  # O(1)
    if _git(root, "show-ref", "--verify", "--quiet", ref, check=False).returncode != 0:  # O(1)
        return  # O(1)
    _git(root, "update-ref", "-d", ref)  # O(1)


def checkpoint_refs(root: Path, run: str) -> dict[str, str]:  # {ref: object id} below refs/superlite/<run>/ | O(r)
    if not run or "/" in run or run == "opinion":  # O(1)
        return {}  # O(1)
    out = _git(root, "for-each-ref", "--format=%(refname) %(objectname)", f"{CHECKPOINT_ROOT}{run}/").stdout  # O(r)
    return dict(line.rsplit(" ", 1) for line in out.splitlines() if " " in line)  # O(r)


def guard(root: Path, sd: Path, rec: dict[str, Any], *, folder: Path | None = None) -> list[str]:  # [] when the checkout still matches the snapshot | O(f + r + d log d)
    member = str(rec.get("member", "?"))  # O(1)
    unverified = [f"checkout unverified: {member}"]  # O(1)
    try:  # O(1)
        if _head(root) != rec.get("head"):  # O(1)
            return unverified  # O(1)
        folder = folder if folder is not None else sd / "opinions"  # O(1)
        folder.mkdir(parents=True, exist_ok=True)  # O(1)
        left_out = Path(rec["exclude"]) if rec.get("exclude") else sd  # a member_call space names the folder its snapshot left out | O(1)
        tree = tree_of(root, left_out, folder / f"index-guard-{rec.get('nonce') or os.getpid()}")  # O(f)
        diff = _git(root, "diff-tree", "-r", "--name-only", "-z", "--no-renames", str(rec.get("tree")), tree).stdout  # O(f)
        refs_now = checkpoint_refs(root, str(rec.get("run") or ""))  # O(r)
    except SnapshotError:  # O(1)
        return unverified  # O(1)
    changed = {x for x in diff.split("\0") if x}  # O(d)
    before = rec.get("checkpoints") or {}  # O(1)
    changed |= {ref for ref in set(before) | set(refs_now) if before.get(ref) != refs_now.get(ref)}  # O(r)
    if not changed:  # O(1)
        return []  # O(1)
    return [f"opinion: {member} changed the checkout: {', '.join(sorted(changed))}"]  # O(d log d)


def t3_worktrees() -> Path:  # $T3CODE_HOME/worktrees, default ~/.t3/worktrees | O(1)
    return Path(os.environ.get("T3CODE_HOME") or Path.home() / ".t3") / "worktrees"  # O(1)


def _is_under(path: Path, base: Path) -> bool:  # strictly below base | O(depth)
    return path != base and base in path.parents  # O(depth)


def _worktree_refusal(worktree: str, protect: Sequence[Path]) -> str | None:  # the kept line when a guard refuses the worktree, else None | O(p * depth)
    w = Path(worktree).expanduser().resolve()  # O(1)
    base = t3_worktrees().expanduser().resolve()  # O(1)
    if not _is_under(w, base):  # O(depth)
        return f"opinion: kept worktree {worktree} (not under {base})"  # O(1)
    for p in protect:  # O(p)
        q = Path(p).expanduser().resolve()  # O(1)
        if q == w or w in q.parents:  # the worktree is, or holds, a protected path | O(depth)
            return f"opinion: kept worktree {worktree} (holds {p})"  # O(1)
    return None  # O(1)


def _branch_refusal(branch: str) -> str | None:  # the kept line when the guard refuses the branch, else None | O(1)
    if not branch.startswith("t3/") or len(branch) == 3:  # O(1)
        return f"opinion: kept branch {branch} (not a t3/ branch)"  # O(1)
    return None  # O(1)


def _worktree_lines(repo: Path, worktree: str) -> list[str]:  # remove a worktree that passed its guard | O(git)
    w = Path(worktree).expanduser().resolve()  # O(1)
    if not w.exists():  # already gone: only drop git's record of it | O(1)
        _git(repo, "worktree", "prune", check=False)  # O(1)
        return []  # O(1)
    p = _git(repo, "worktree", "remove", "--force", str(w), check=False)  # O(f)
    if p.returncode != 0:  # O(1)
        why = next((x.strip() for x in (p.stderr + p.stdout).splitlines() if x.strip()), f"exit {p.returncode}")  # O(output)
        return [f"opinion: could not remove worktree {worktree}: {why}"]  # O(1)
    return []  # O(1)


def _branch_lines(repo: Path, branch: str) -> list[str]:  # delete a branch that passed its guard | O(git)
    if _git(repo, "show-ref", "--verify", "--quiet", f"refs/heads/{branch}", check=False).returncode != 0:  # O(1)
        return []  # O(1)
    p = _git(repo, "branch", "-D", branch, check=False)  # O(1)
    if p.returncode != 0:  # O(1)
        why = next((x.strip() for x in (p.stderr + p.stdout).splitlines() if x.strip()), f"exit {p.returncode}")  # O(output)
        return [f"opinion: could not delete branch {branch}: {why}"]  # O(1)
    return []  # O(1)


def drop_thread_checkout(repo: Path, worktree: str | None, branch: str | None, protect: Sequence[Path] = ()) -> list[str]:  # one line per kept or failed item | O(p * depth + f)
    w_kept = _worktree_refusal(worktree, protect) if worktree else None  # O(p * depth)
    b_kept = _branch_refusal(branch) if branch else None  # O(1)
    if w_kept or b_kept:  # both guards pass before either deletion; one refusal keeps both | O(1)
        lines: list[str] = []  # O(1)
        if worktree:  # O(1)
            lines.append(w_kept or f"opinion: kept worktree {worktree} (its branch {branch} is kept)")  # O(1)
        if branch:  # O(1)
            lines.append(b_kept or f"opinion: kept branch {branch} (its worktree {worktree} is kept)")  # O(1)
        return lines  # O(1)
    lines = _worktree_lines(repo, worktree) if worktree else []  # O(f)
    if branch:  # O(1)
        lines += _branch_lines(repo, branch)  # O(1)
    return lines  # O(1)
