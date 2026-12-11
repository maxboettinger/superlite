"""The run's own git worktree: find or create it, its `.superlite` folder and link, other runs' Owns overlaps, idle runs.

L1 part of scripts/worktree.py, which keeps the CLI, the scratch tree and the open-run scan (they read backlog and test
runner state) and re-exports these names. Stdlib and superlite.core only.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from superlite.core import jsonfile
from superlite.core.git import git, is_linked, no_repo_reason

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

PARENT = ".claude/worktrees"


SHOWN = 10  # names in the "missing here" line


TAIL = "; the run that merges second merges the default branch first"  # ends every OVERLAP line


MARKER = "inline-flow.json"  # in the state folder: written by hooks/mark-inline-flow, read by hooks/inline-worktree-guard


class Taken(Exception):
    """A plain folder (not a worktree) sits at the target path."""


class BareCheckout(Exception):
    """The main checkout carries core.bare=true, so git treats it as bare (#589)."""


class BadBranch(Exception):
    """The --branch name is not a valid branch name."""


class BadFolder(Exception):
    """The --dir name is not a valid folder name."""


def _bare_common(start: str | Path) -> Path | None:
    """-> the common git dir (Path) when `start` is a bare-flagged normal checkout, else None."""
    if git(start, "rev-parse", "--is-bare-repository")[1] != "true":
        return None
    rc, out, _ = git(start, "rev-parse", "--path-format=absolute", "--git-common-dir")
    common = Path(out) if not rc and out else None
    return common if common is not None and common.name == ".git" else None  # a real bare repo is not named .git


def bare_flag(start: str | Path) -> str:
    """-> 'core.bare=true in <config>' when `start` sits in a normal checkout flagged bare, else ''."""
    common = _bare_common(start)
    return "" if common is None else f"core.bare=true in {common / 'config'}"


def slug(topic: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")[:40].strip("-")
    return s or "change"


def add_exclude(root: str | Path, rel: str, probe: str) -> None:
    if git(root, "check-ignore", "-q", probe)[0] == 0:
        return  # already ignored
    rc, out, _ = git(root, "rev-parse", "--git-common-dir")
    if rc or not out:  # no git dir to write to
        return
    common = Path(root) / out  # absolute out replaces root
    f = common / "info" / "exclude"
    line = rel.rstrip("/") + "/"
    old = f.read_text(encoding="utf-8", errors="replace") if f.exists() else ""
    if line in old.splitlines():
        return
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(old + ("" if not old or old.endswith("\n") else "\n") + line + "\n", encoding="utf-8")


def missing_line(names: list[str]) -> str:
    """-> the stderr line for `missing_ignored` names, '' when there are none."""
    if not names:
        return ""
    more = f" (+{len(names) - SHOWN} more)" if len(names) > SHOWN else ""
    return "worktree: ignored in the main checkout, missing here: " + ", ".join(names[:SHOWN]) + more


def listed_branch(top: str | Path, target: Path) -> str | None:
    """-> None when no registered worktree sits at `target`, else its short branch name ('' when detached)."""
    found = None
    here = False
    for ln in git(top, "worktree", "list", "--porcelain")[1].splitlines():
        if ln.startswith("worktree "):
            here = Path(ln[9:]).resolve() == target.resolve()
            found = "" if here else found
        elif here and ln.startswith("branch refs/heads/"):
            found = ln[18:]
    return found


def ensure(topic: str, start: str | Path, branch: str | None = None, folder: str | None = None) -> tuple[Path, str]:
    """-> (run folder, state): created / exists / linked / no-repo. `branch` names the branch and the folder (superlite-<slug of branch>); `folder` names the folder as given."""
    if folder is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", folder):
        raise BadFolder(f"invalid folder name: {folder}")
    start = Path(start).resolve()
    common = _bare_common(start)
    if common is not None:
        raise BareCheckout(f"core.bare=true in {common / 'config'}: git treats the checkout {common.parent} as bare; run git -C {common.parent} config core.bare false")
    if no_repo_reason(start):
        return start, "no-repo"
    top = Path(git(start, "rev-parse", "--show-toplevel")[1])
    if git(top, "rev-parse", "--is-bare-repository")[1] == "true":
        return start, "no-repo"
    if branch is not None:
        rc, out, _ = git(top, "check-ref-format", "--branch", branch)
        if rc or out != branch:
            raise BadBranch(f"invalid branch name: {branch}")
    if is_linked(top):
        return top, "linked"
    s = slug(topic if branch is None else branch)
    name = f"superlite-{s}" if folder is None else folder
    target = top / PARENT / name
    br = f"superlite/{s}" if branch is None else branch
    other = listed_branch(top, target)
    if other is not None:
        if target.is_dir():
            if branch is None or other == branch:
                return target, "exists"
            raise Taken(f"{target} is a worktree on {other or 'a detached HEAD'}, not {branch}")
        git(top, "worktree", "prune")  # spawn: folder was deleted, drop the stale registration
    if target.exists() or target.is_symlink():
        raise Taken(f"{target} exists and is not a git worktree")
    add_exclude(top, PARENT, f"{PARENT}/{name}/x")
    if git(top, "show-ref", "--verify", "-q", f"refs/heads/{br}")[0] == 0:
        rc, _, err = git(top, "worktree", "add", str(target), br)
    else:
        rc, _, err = git(top, "worktree", "add", "-b", br, str(target), "HEAD")
    if rc:
        raise RuntimeError(f"git worktree add failed: {err}")
    return target, "created"


def run_plan(root: str | Path) -> Path | None:
    """-> the plan file named by `root/.superlite/stable.json` (key `plan`) when it exists, else None."""
    try:
        data = json.loads((Path(root) / ".superlite" / "stable.json").read_text(encoding="utf-8"))
        plan = Path(data["plan"])
        return plan if plan.is_file() else None
    except (OSError, ValueError, KeyError, TypeError):  # absent, unreadable or not an object
        return None


def _plan_owns(plan: str | Path) -> list[str]:
    """-> every Owns entry of the plan's tasks ([] when the plan is unreadable)."""
    try:
        from superlite.core import plan as core_plan  # lazy: only an open run's plan needs it
        return [o for t in core_plan.Plan.load(str(plan)).tasks for o in t.owns]
    except Exception:  # warn only: a broken plan gives no files
        return []


def _not_a_run(path: Path, me: Path | None) -> bool:  # #1324: below any .superlite folder (task, worker, scratch or mutation tree; its linked .superlite shows its owner's plan)
    return any(a.name == ".superlite" for a in path.parents)


def other_checkout(root: str | Path, plan: str | None, env: Mapping[str, str]) -> Path | None:
    """-> the resolved top of the checkout holding the run's state folder when it is another checkout of the same
    repository than root's, else None. It checks `plan` (relative: against root; a file: its folder), then env
    SUPERLITE_STATE_DIR, and returns the first that is another checkout. A checkout below a `.superlite` folder (task,
    worker, scratch, mutation tree) is never compared.
    e.g.: other_checkout(main, None, {"SUPERLITE_STATE_DIR": "<main>/.claude/worktrees/b1/.superlite"}) -> Path("<main>/.claude/worktrees/b1")
    e.g.: other_checkout(main, "<main>/.superlite", {"SUPERLITE_STATE_DIR": "<wt>/.superlite"}) -> Path("<wt>")
    e.g.: other_checkout(wt, None, {"SUPERLITE_STATE_DIR": "<wt>/.superlite"}) -> None"""
    from superlite.core import state  # lazy
    mine = state.git_root(root)
    if mine is None:
        return None
    mine = mine.resolve()
    if _not_a_run(mine, None):
        return None
    for named in (plan, env.get("SUPERLITE_STATE_DIR")):  # the explicit --plan first, then the variable
        if not named:
            continue
        folder = Path(root) / named  # an absolute path replaces root
        if folder.is_file():  # a plan file names its folder
            folder = folder.parent
        theirs = state.git_root(folder)
        if theirs is None:
            continue
        theirs = theirs.resolve()
        if theirs == mine or _not_a_run(theirs, None):
            continue
        same = state.common_dir(theirs)
        if same is not None and same == state.common_dir(mine):
            return theirs
    return None


def make_run_folder(path: str | Path) -> Path:
    """-> `<path>/.superlite`, made when missing and added to info/exclude; OSError propagates."""
    sd = Path(path) / ".superlite"
    sd.mkdir(exist_ok=True)
    add_exclude(path, ".superlite", ".superlite/x")
    return sd


def record_link(path: Path, fresh: bool = False) -> Path | None:
    """Write `{"path", "at"}` to `<state folder>/worktree.json` when the session's state folder exists; a link already
    naming path keeps its `at` unless `fresh` (ensure created the worktree); -> the file, else None. Never raises and never prints."""
    import contextlib
    import io

    from superlite.core import state
    try:
        with contextlib.redirect_stderr(io.StringIO()):  # a refused folder prints nothing
            sd = Path(os.path.abspath(state.resolve(strict=False)))
        if not sd.is_dir():
            return None
        link = sd / "worktree.json"
        at = int(time.time())
        try:
            old = json.loads(link.read_text(encoding="utf-8"))
            if not fresh and old["path"] == path.as_posix() and isinstance(old["at"], int) and not isinstance(old["at"], bool):
                at = old["at"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
        jsonfile.write_atomic(link, json.dumps({"path": path.as_posix(), "at": at}) + "\n", mkdir=False)
    except (Exception, SystemExit):  # a link that cannot be written never fails ensure
        return None
    return link


def default_ref(top: str | Path) -> str | None:
    """-> the default branch ref of the repository of `top` (origin/HEAD, origin/main, main, master), None when none resolves or on any failure."""
    try:
        from superlite.core import git as core_git  # lazy
        ref: str | None = core_git._default_ref(git, top)
        return ref
    except Exception:
        return None


def idle_run(path: str | Path, ref: str | None) -> bool:
    """-> True when the worktree `path` is idle: `ref` resolves, HEAD has no commit beyond it, `git status` shows no change outside `.superlite/`,
    no live session owns its `.superlite` (a binding without a recorded pid counts as live) and no fleet worker is starting or busy. Any doubt gives False."""
    try:
        if not ref:
            return False
        from superlite.core import state  # lazy
        from superlite.core import owners as core_owners  # lazy
        from superlite.core.stores import fleet as fleet_store  # lazy
        sd = Path(path) / ".superlite"
        other = state.live_owner(sd)
        if other:
            if core_owners.alive_owner(sd) is not None:
                return False
            try:
                lines = state._binding(other).read_text(encoding="utf-8").splitlines()
            except OSError:
                return False
            pid_text = lines[1].strip() if len(lines) > 1 else ""
            if os.name == "nt" or not pid_text.isascii() or not pid_text.isdigit() or int(pid_text) <= 0:  # no usable pid (or Windows, no probe): unknown is live
                return False
        if any(fleet_store.workers(sd, s) for s in ("starting", "busy")):
            return False
        rc, out, _ = git(path, "rev-list", "--count", f"{ref}..HEAD")
        if rc or out != "0":
            return False
        rc, out, _ = git(path, "status", "--porcelain", "--", ".", ":(exclude).superlite")
        return rc == 0 and not out
    except Exception:
        return False


def _norm(entry: str) -> str:
    e = entry.replace("\\", "/")
    while e.startswith("./"):
        e = e[2:]
    return e


def _same(a: str, b: str) -> bool:
    if a == b:
        return True
    if (a.endswith("/") and b.startswith(a)) or (b.endswith("/") and a.startswith(b)):
        return True  # one is a folder holding the other
    return fnmatch.fnmatchcase(a, b) or fnmatch.fnmatchcase(b, a)


def overlaps(mine: Iterable[str], theirs: Iterable[str]) -> list[str]:
    """-> the entries of `mine` (as written, sorted, unique) that equal, sit under, or glob-match an entry of `theirs`."""
    other = [_norm(t) for t in theirs]
    return sorted({m for m in mine if any(_same(_norm(m), t) for t in other)})


def shown_list(items: Sequence[str], limit: int = 5) -> str:
    more = f" (+{len(items) - limit} more)" if len(items) > limit else ""
    return ", ".join(items[:limit]) + more


def overlap_line(run: Mapping[str, Any], shared: Sequence[str]) -> str:
    return f"OVERLAP: {shown_list(shared)} also owned by open run {run['label']} at {run['path']}" + TAIL


def inplace(reason: str, sd: str | Path) -> bool:
    """Record the in-place opt-out in the inline-flow marker of state folder `sd` and the ledger -> False when no marker."""
    f = Path(sd) / MARKER
    data = jsonfile.read_json(f)
    if not isinstance(data, dict):  # absent, unreadable or not an object
        return False
    data["inplace"] = reason
    f.write_text(json.dumps(data) + "\n", encoding="utf-8")
    with (Path(sd) / "progress.md").open("a", encoding="utf-8") as fh:
        fh.write(f"Ruling: in place - {reason}\n")
    return True
