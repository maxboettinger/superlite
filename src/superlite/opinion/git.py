"""Git side of `sl opinion`: snapshot commits through a temporary index, the checkout guard and the guarded removal of T3 checkouts.

The real index is never touched: every tree is built in its own index file, removed in a `finally`.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Sequence

OPINION_REF = "refs/superlite/opinion/"
CHECKPOINT_ROOT = "refs/superlite/"
IDENT = {"GIT_AUTHOR_NAME": "superlite opinion", "GIT_AUTHOR_EMAIL": "superlite@localhost",
         "GIT_COMMITTER_NAME": "superlite opinion", "GIT_COMMITTER_EMAIL": "superlite@localhost"}


class SnapshotError(Exception):  # the checkout could not be snapshot, for example outside a repository
    pass


def _env(extra: dict[str, str] | None = None) -> dict[str, str]:  # git hook variables dropped, so -C picks the repository
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    env.update(extra or {})
    return env


def _why(p: subprocess.CompletedProcess[str]) -> str:  # git's first output line, else its exit code
    return next((x.strip() for x in (p.stderr + p.stdout).splitlines() if x.strip()), f"exit {p.returncode}")


def _git(cwd: Path, *args: str, env: dict[str, str] | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
    try:
        p = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, encoding="utf-8", env=_env(env))
    except OSError as e:
        raise SnapshotError(f"git: {e}") from e
    if check and p.returncode != 0:
        raise SnapshotError(f"git {args[0]}: {_why(p)}")
    return p


def _toplevel(root: Path) -> Path:  # the git root of `root`; `root` itself when git cannot tell
    try:
        p = _git(root, "rev-parse", "--show-toplevel", check=False)
    except SnapshotError:
        return root
    return Path(p.stdout.strip()) if p.returncode == 0 and p.stdout.strip() else root


def _state_rel(root: Path, sd: Path) -> str | None:  # the state folder relative to the git root; None outside it or at the root
    top = _toplevel(root).resolve()
    try:
        rel = sd.resolve().relative_to(top)
    except ValueError:  # state folder outside the repository
        return None
    return rel.as_posix() if rel.parts else None  # the state folder is the git root: nothing sensible to exclude


def state_excludes(root: Path, sd: Path) -> list[str]:  # exclude pathspec for the state folder, relative to the git root
    rel = _state_rel(root, sd)
    if rel is None:
        return []
    try:  # --no-index: a committed state folder is dropped from the temporary index, so only the ignore rules count
        ignored = _git(_toplevel(root), "check-ignore", "-q", "--no-index", "--", rel, check=False).returncode == 0
    except SnapshotError:  # git missing: keep the exclude
        ignored = False
    if ignored:  # add -A never adds an ignored folder, and an exclude of one makes it exit 1
        return []
    return [f":(exclude){rel}"]


def tree_of(root: Path, sd: Path, index: Path) -> str:  # the checkout's tree, untracked included, state folder left out
    top = _toplevel(root)
    env = {"GIT_INDEX_FILE": str(index.resolve())}
    rel = _state_rel(root, sd)
    try:
        _git(top, "read-tree", "HEAD", env=env)
        if rel is not None:  # a state folder committed in HEAD leaves the temporary index; the real one keeps it
            _git(top, "rm", "-r", "--cached", "-q", "--ignore-unmatch", "--", rel, env=env)
        _git(top, "add", "-A", "--", ".", *state_excludes(root, sd), env=env)
        return _git(top, "write-tree", env=env).stdout.strip()
    finally:
        index.resolve().unlink(missing_ok=True)
        Path(str(index.resolve()) + ".lock").unlink(missing_ok=True)


def _head(root: Path) -> str:
    return _git(root, "rev-parse", "--verify", "HEAD^{commit}").stdout.strip()


def head(root: Path) -> str:  # HEAD's sha; "" without a commit or outside a repository
    try:
        return _head(root)
    except SnapshotError:
        return ""


def snapshot(root: Path, sd: Path, nonce: str, *, folder: Path | None = None, prefix: str = OPINION_REF,
             caller: str = "sl opinion") -> dict[str, str]:  # commit the checkout as it is to refs/superlite/opinion/<nonce>
    head = _head(root)  # raises SnapshotError outside a repository, before any file is written
    folder = folder if folder is not None else sd / "opinions"
    folder.mkdir(parents=True, exist_ok=True)
    tree = tree_of(root, sd, folder / f"index-{nonce}")
    sha = _git(root, "commit-tree", tree, "-p", head, "-m", f"{caller} snapshot {nonce}", env=IDENT).stdout.strip()
    ref = prefix + nonce
    _git(root, "update-ref", ref, sha)
    return {"sha": sha, "tree": tree, "head": head, "ref": ref}


def delete_ref(root: Path, ref: str, prefix: str = OPINION_REF) -> None:  # delete one ref below `prefix`; any other ref raises ValueError; a missing one is no error
    if not ref.startswith(prefix) or len(ref) == len(prefix):
        raise ValueError(f"not an opinion ref: {ref}")
    if _git(root, "show-ref", "--verify", "--quiet", ref, check=False).returncode != 0:
        return
    _git(root, "update-ref", "-d", ref)


def checkpoint_refs(root: Path, run: str) -> dict[str, str]:  # {ref: object id} below refs/superlite/<run>/
    if not run or "/" in run or run == "opinion":
        return {}
    out = _git(root, "for-each-ref", "--format=%(refname) %(objectname)", f"{CHECKPOINT_ROOT}{run}/").stdout
    return dict(line.rsplit(" ", 1) for line in out.splitlines() if " " in line)


def guard(root: Path, sd: Path, rec: dict[str, Any], *, folder: Path | None = None) -> list[str]:  # [] when the checkout still matches the snapshot
    member = str(rec.get("member", "?"))
    unverified = [f"checkout unverified: {member}"]
    try:
        if _head(root) != rec.get("head"):
            return unverified
        folder = folder if folder is not None else sd / "opinions"
        folder.mkdir(parents=True, exist_ok=True)
        left_out = Path(rec["exclude"]) if rec.get("exclude") else sd  # a member_call space names the folder its snapshot left out
        tree = tree_of(root, left_out, folder / f"index-guard-{rec.get('nonce') or os.getpid()}")
        diff = _git(root, "diff-tree", "-r", "--name-only", "-z", "--no-renames", str(rec.get("tree")), tree).stdout
        refs_now = checkpoint_refs(root, str(rec.get("run") or ""))
    except SnapshotError:
        return unverified
    changed = {x for x in diff.split("\0") if x}
    before = rec.get("checkpoints") or {}
    changed |= {ref for ref in set(before) | set(refs_now) if before.get(ref) != refs_now.get(ref)}
    if not changed:
        return []
    return [f"opinion: {member} changed the checkout: {', '.join(sorted(changed))}"]


def t3_worktrees() -> Path:  # $T3CODE_HOME/worktrees, default ~/.t3/worktrees
    return Path(os.environ.get("T3CODE_HOME") or Path.home() / ".t3") / "worktrees"


def _is_under(path: Path, base: Path) -> bool:  # strictly below base
    return path != base and base in path.parents


def _worktree_refusal(worktree: str, protect: Sequence[Path]) -> str | None:  # the kept line when a guard refuses the worktree, else None
    w = Path(worktree).expanduser().resolve()
    base = t3_worktrees().expanduser().resolve()
    if not _is_under(w, base):
        return f"opinion: kept worktree {worktree} (not under {base})"
    for p in protect:
        q = Path(p).expanduser().resolve()
        if q == w or w in q.parents:  # the worktree is, or holds, a protected path
            return f"opinion: kept worktree {worktree} (holds {p})"
    return None


def _branch_refusal(branch: str) -> str | None:  # the kept line when the guard refuses the branch, else None
    if not branch.startswith("t3/") or len(branch) == 3:
        return f"opinion: kept branch {branch} (not a t3/ branch)"
    return None


def _worktree_lines(repo: Path, worktree: str) -> list[str]:  # remove a worktree that passed its guard
    w = Path(worktree).expanduser().resolve()
    if not w.exists():  # already gone: only drop git's record of it
        _git(repo, "worktree", "prune", check=False)
        return []
    p = _git(repo, "worktree", "remove", "--force", str(w), check=False)
    if p.returncode != 0:
        return [f"opinion: could not remove worktree {worktree}: {_why(p)}"]
    return []


def _branch_lines(repo: Path, branch: str) -> list[str]:  # delete a branch that passed its guard
    if _git(repo, "show-ref", "--verify", "--quiet", f"refs/heads/{branch}", check=False).returncode != 0:
        return []
    p = _git(repo, "branch", "-D", branch, check=False)
    if p.returncode != 0:
        return [f"opinion: could not delete branch {branch}: {_why(p)}"]
    return []


def drop_thread_checkout(repo: Path, worktree: str | None, branch: str | None, protect: Sequence[Path] = ()) -> list[str]:  # one line per kept or failed item
    w_kept = _worktree_refusal(worktree, protect) if worktree else None
    b_kept = _branch_refusal(branch) if branch else None
    if w_kept or b_kept:  # both guards pass before either deletion; one refusal keeps both
        lines: list[str] = []
        if worktree:
            lines.append(w_kept or f"opinion: kept worktree {worktree} (its branch {branch} is kept)")
        if branch:
            lines.append(b_kept or f"opinion: kept branch {branch} (its worktree {worktree} is kept)")
        return lines
    lines = _worktree_lines(repo, worktree) if worktree else []
    if branch:
        lines += _branch_lines(repo, branch)
    return lines
