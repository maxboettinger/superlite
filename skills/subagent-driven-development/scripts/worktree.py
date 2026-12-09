#!/usr/bin/env python3
"""Find or create the run's own git worktree, so a change never starts in a shared checkout.

    worktree.py ensure TOPIC [--repo DIR] [--branch NAME] [--dir NAME]     print the absolute path of the run folder
    worktree.py inplace --reason TEXT         opt the marked inline flow out of the main-checkout write refusal
    worktree.py scratch [--rev REV] [--repo DIR] -- COMMAND...     run COMMAND in a scratch tree at the run's start SHA, then remove the tree
    --plan P (anywhere): accepted and ignored (every lead brief passes it to every sl call, #336)

From a linked worktree the tool returns that worktree. Otherwise it returns (or creates)
`<main root>/.claude/worktrees/superlite-<slug>` on branch `superlite/<slug>`. With `--branch NAME` the branch is NAME as given and the folder `superlite-<slug of NAME>` (reused when it exists). With `--dir NAME` the folder is `<main root>/.claude/worktrees/NAME`, NAME as given, case kept (`[A-Za-z0-9][A-Za-z0-9._-]{0,79}`, else exit 2); the branch rule is unchanged; from a linked worktree `--dir` changes nothing. Every state but no-repo leaves `<run folder>/.superlite/` in place (made when missing, `.superlite/` added to info/exclude) unless the run folder lies below a `.superlite` folder; a folder it cannot make is one stderr line, exit unchanged (#1381).
The main checkout's
branch and files are never changed. No repository, a real bare one, or no commit yet: the start folder.
Exit 2 when a plain folder sits at the target path, or when the main checkout carries `core.bare=true` (git treats it as bare; `bare_flag(start)` names the cause, #589). A new worktree gets a stderr line naming the ignored
top-level entries of the main checkout it lacks (`.env`, `.venv/`; names only, nothing is copied).
`inplace` sets `inplace` to the reason in the marker `<state folder>/inline-flow.json` that hooks/mark-inline-flow wrote
(hooks/inline-worktree-guard then lets edits in the main checkout pass) and appends `Ruling: in place - TEXT` to the
state folder's progress.md; no marker: nothing changes, exit 0 (#148).
`scratch` (#816) builds the run's start SHA (checkpoints.json `base`, else the merge-base with the default branch; `--rev REV` overrides) in a detached tree `.superlite/trees/scratch-<pid>`, runs COMMAND there (the arguments after `--`, through `sh`) with xcodebuild pointed at the tree's `.build/DerivedData` and the run root's shared `.build/SourcePackages` (also in SUPERLITE_SCRATCH_TREE, SUPERLITE_RUN_ROOT, SUPERLITE_SCRATCH_SHA, SUPERLITE_DERIVED_DATA_PATH, SUPERLITE_SOURCE_PACKAGES), and removes the tree on every path (exit, error, SIGTERM, SIGHUP, Ctrl-C); idle leftover scratch trees are dropped first. Stderr lines name the tree, its SHA and the removal. Exit: the command's (128 + signal when killed), 2 refused (no command, no repository or commit, unknown revision), 1 tree not prepared.
Other open runs of the repository (#493): `ensure` prints stderr lines only. With a plan in the run folder, one `WARNING: OVERLAP:` line per other run whose files the plan's Owns share; without one, one line per other run naming its files. Warn only. A worktree found only through its stable.json plan is no run when idle: no commit beyond the default branch, no change outside `.superlite/`, no live session, no starting or busy worker (#1421). A worktree below any `.superlite` folder (task, worker, scratch or mutation tree) is never another run, nor, seen from such a tree, the run holding it (#1324).
Stdlib only; another run's plan is read through plan_tools.
"""
# Complexity notation: n = length of the topic, w = registered worktrees, e = lines of info/exclude, i = ignored entries,
# r = length of the reason, f = size of the marker file, b = backlog batches, k = files a run owns
from __future__ import annotations  # O(1)

import argparse  # O(1)
import fnmatch  # O(1)
import json  # O(1)
import os  # O(1)
import re  # O(1)
import shlex  # O(1)
import signal  # O(1)
import subprocess  # O(1)
import sys  # O(1)
import time  # O(1)
from pathlib import Path  # O(1)
from typing import TYPE_CHECKING, Any, NoReturn  # O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Iterable, Mapping, Sequence  # O(1)
    from types import FrameType  # O(1)

PARENT = ".claude/worktrees"  # O(1)
INTERNAL = {".git", ".superlite", ".claude", "__pycache__", ".DS_Store"}  # (.DS_Store: OS noise a global gitignore lists) never listed as missing (#141) | O(1)
SHOWN = 10  # names in the "missing here" line | O(1)
TAIL = "; the run that merges second merges the default branch first"  # ends every OVERLAP line | O(1)
MARKER = "inline-flow.json"  # in the state folder: written by hooks/mark-inline-flow, read by hooks/inline-worktree-guard | O(1)


class Taken(Exception):  # O(1)
    """A plain folder (not a worktree) sits at the target path."""


class BareCheckout(Exception):  # O(1)
    """The main checkout carries core.bare=true, so git treats it as bare (#589)."""


class BadBranch(Exception):  # O(1)
    """The --branch name is not a valid branch name."""


class BadFolder(Exception):  # O(1)
    """The --dir name is not a valid folder name."""


def git(root: str | Path, *args: str) -> tuple[int, str, str]:  # O(output) + process spawn
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")  # O(output)
    return r.returncode, r.stdout.strip(), r.stderr.strip()  # O(1)


def _bare_common(start: str | Path) -> Path | None:  # O(1) + spawns
    """-> the common git dir (Path) when `start` is a bare-flagged normal checkout, else None."""
    if git(start, "rev-parse", "--is-bare-repository")[1] != "true":  # O(1) + spawn
        return None  # O(1)
    rc, out, _ = git(start, "rev-parse", "--path-format=absolute", "--git-common-dir")  # O(1) + spawn
    common = Path(out) if not rc and out else None  # O(1)
    return common if common is not None and common.name == ".git" else None  # O(1) a real bare repo is not named .git


def bare_flag(start: str | Path) -> str:  # O(1) + spawns
    """-> 'core.bare=true in <config>' when `start` sits in a normal checkout flagged bare, else ''."""
    common = _bare_common(start)  # O(1) + spawns
    return "" if common is None else f"core.bare=true in {common / 'config'}"  # O(1)


def slug(topic: str) -> str:  # O(n)
    s = re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")[:40].strip("-")  # O(n)
    return s or "change"  # O(1)


def is_linked(root: str | Path) -> bool:  # O(1) file read
    try:  # O(1)
        text = (Path(root) / ".git").read_text(encoding="utf-8", errors="replace")  # O(file)
    except OSError:  # O(1) no .git file (a directory raises too)
        return False  # O(1)
    for line in text.splitlines():  # O(lines)
        if line.startswith("gitdir:"):  # O(1)
            parts = line[7:].strip().replace("\\", "/").rstrip("/").split("/")  # O(len line)
            return len(parts) >= 2 and parts[-2] == "worktrees"  # O(1)
    return False  # O(1)


def no_repo_reason(start: str | Path) -> str:  # O(1) + spawns
    """-> why `start` is not usable as a repository ('' when it is)."""
    if git(start, "rev-parse", "--show-toplevel")[0]:  # O(1) + spawn
        return "no git repository"  # O(1)
    if git(start, "rev-parse", "--verify", "-q", "HEAD")[0]:  # O(1) + spawn
        return "no commit yet"  # O(1)
    return ""  # O(1)


def add_exclude(root: str | Path, rel: str, probe: str) -> None:  # O(e) + spawns
    if git(root, "check-ignore", "-q", probe)[0] == 0:  # O(1) + spawn
        return  # O(1) already ignored
    rc, out, _ = git(root, "rev-parse", "--git-common-dir")  # O(1) + spawn
    if rc or not out:  # O(1) no git dir to write to
        return  # O(1)
    common = Path(root) / out  # O(1) absolute out replaces root
    f = common / "info" / "exclude"  # O(1)
    line = rel.rstrip("/") + "/"  # O(1)
    old = f.read_text(encoding="utf-8", errors="replace") if f.exists() else ""  # O(file)
    if line in old.splitlines():  # O(e)
        return  # O(1)
    f.parent.mkdir(parents=True, exist_ok=True)  # O(1)
    f.write_text(old + ("" if not old or old.endswith("\n") else "\n") + line + "\n", encoding="utf-8")  # O(file)


def missing_ignored(main: str | Path, wt: str | Path) -> list[str]:  # O(i) + one process spawn
    """-> sorted names (`.env`, `.venv/`) of the ignored top-level entries of the main checkout that `wt` lacks."""
    rc, out, _ = git(main, "ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--directory")  # O(i) + spawn
    if rc:  # O(1)
        return []  # O(1)
    names = set()  # O(1)
    for entry in out.split("\0"):  # O(i)
        bare = entry.rstrip("/")  # O(1)
        if bare and "/" not in bare and bare not in INTERNAL and not (Path(wt) / bare).exists():  # O(1) stat
            names.add(entry)  # O(1)
    return sorted(names)  # O(i log i)


def missing_line(names: list[str]) -> str:  # O(1)
    """-> the stderr line for `missing_ignored` names, '' when there are none."""
    if not names:  # O(1)
        return ""  # O(1)
    more = f" (+{len(names) - SHOWN} more)" if len(names) > SHOWN else ""  # O(1)
    return "worktree: ignored in the main checkout, missing here: " + ", ".join(names[:SHOWN]) + more  # O(1)


def listed_branch(top: str | Path, target: Path) -> str | None:  # O(w) + spawn
    """-> None when no registered worktree sits at `target`, else its short branch name ('' when detached)."""
    found = None  # O(1)
    here = False  # O(1)
    for ln in git(top, "worktree", "list", "--porcelain")[1].splitlines():  # O(w)
        if ln.startswith("worktree "):  # O(1)
            here = Path(ln[9:]).resolve() == target.resolve()  # O(1)
            found = "" if here else found  # O(1)
        elif here and ln.startswith("branch refs/heads/"):  # O(1)
            found = ln[18:]  # O(1)
    return found  # O(1)


def ensure(topic: str, start: str | Path, branch: str | None = None, folder: str | None = None) -> tuple[Path, str]:  # O(w) + spawns
    """-> (run folder, state): created / exists / linked / no-repo. `branch` names the branch and the folder (superlite-<slug of branch>); `folder` names the folder as given."""
    if folder is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", folder):  # O(len folder)
        raise BadFolder(f"invalid folder name: {folder}")  # O(1)
    start = Path(start).resolve()  # O(1)
    common = _bare_common(start)  # O(1) + spawns
    if common is not None:  # O(1)
        raise BareCheckout(f"core.bare=true in {common / 'config'}: git treats the checkout {common.parent} as bare; run git -C {common.parent} config core.bare false")  # O(1)
    if no_repo_reason(start):  # O(1) + spawns
        return start, "no-repo"  # O(1)
    top = Path(git(start, "rev-parse", "--show-toplevel")[1])  # O(1) + spawn
    if git(top, "rev-parse", "--is-bare-repository")[1] == "true":  # O(1) + spawn
        return start, "no-repo"  # O(1)
    if branch is not None:  # O(1)
        rc, out, _ = git(top, "check-ref-format", "--branch", branch)  # O(1) + spawn
        if rc or out != branch:  # O(1)
            raise BadBranch(f"invalid branch name: {branch}")  # O(1)
    if is_linked(top):  # O(1)
        return top, "linked"  # O(1)
    s = slug(topic if branch is None else branch)  # O(n)
    name = f"superlite-{s}" if folder is None else folder  # O(1)
    target = top / PARENT / name  # O(1)
    br = f"superlite/{s}" if branch is None else branch  # O(1)
    other = listed_branch(top, target)  # O(w) + spawn
    if other is not None:  # O(1)
        if target.is_dir():  # O(1)
            if branch is None or other == branch:  # O(1)
                return target, "exists"  # O(1)
            raise Taken(f"{target} is a worktree on {other or 'a detached HEAD'}, not {branch}")  # O(1)
        git(top, "worktree", "prune")  # O(w) + spawn: folder was deleted, drop the stale registration
    if target.exists() or target.is_symlink():  # O(1)
        raise Taken(f"{target} exists and is not a git worktree")  # O(1)
    add_exclude(top, PARENT, f"{PARENT}/{name}/x")  # O(e) + spawns
    if git(top, "show-ref", "--verify", "-q", f"refs/heads/{br}")[0] == 0:  # O(1) + spawn
        rc, _, err = git(top, "worktree", "add", str(target), br)  # O(files) + spawn
    else:  # O(1)
        rc, _, err = git(top, "worktree", "add", "-b", br, str(target), "HEAD")  # O(files) + spawn
    if rc:  # O(1)
        raise RuntimeError(f"git worktree add failed: {err}")  # O(1)
    return target, "created"  # O(1)


def run_plan(root: str | Path) -> Path | None:  # O(f) file read
    """-> the plan file named by `root/.superlite/stable.json` (key `plan`) when it exists, else None."""
    try:  # O(1)
        data = json.loads((Path(root) / ".superlite" / "stable.json").read_text(encoding="utf-8"))  # O(f)
        plan = Path(data["plan"])  # O(1)
        return plan if plan.is_file() else None  # O(1)
    except (OSError, ValueError, KeyError, TypeError):  # O(1) absent, unreadable or not an object
        return None  # O(1)


def _plan_owns(plan: str | Path) -> list[str]:  # O(plan) parse
    """-> every Owns entry of the plan's tasks ([] when the plan is unreadable)."""
    try:  # O(1)
        import plan_tools  # noqa: E402  # O(1) lazy: only an open run's plan needs it
        return [o for t in plan_tools.Plan.load(str(plan)).tasks for o in t.owns]  # O(plan)
    except Exception:  # O(1) warn only: a broken plan gives no files
        return []  # O(1)


def _batches(main: str | Path) -> list[dict[str, Any]]:  # O(f + b)
    """-> the batches of `main/.superlite/backlog.json` ([] when absent or broken)."""
    try:  # O(1)
        data = json.loads((Path(main) / ".superlite" / "backlog.json").read_text(encoding="utf-8"))  # O(f)
        batches = data["batches"]  # O(1)
        return [b for b in batches if isinstance(b, dict)] if isinstance(batches, list) else []  # O(b)
    except (OSError, ValueError, KeyError, TypeError):  # O(1)
        return []  # O(1)


def _not_a_run(path: Path, me: Path | None) -> bool:  # O(d) #1324: below any .superlite folder (task, worker, scratch or mutation tree; its linked .superlite shows its owner's plan)
    return any(a.name == ".superlite" for a in path.parents)  # O(d)


def other_checkout(root: str | Path, plan: str | None, env: Mapping[str, str]) -> Path | None:  # O(d) file reads, no spawn #1508
    """-> the resolved top of the checkout holding the run's state folder when it is another checkout of the same
    repository than root's, else None. It checks `plan` (relative: against root; a file: its folder), then env
    SUPERLITE_STATE_DIR, and returns the first that is another checkout. A checkout below a `.superlite` folder (task,
    worker, scratch, mutation tree) is never compared.
    e.g.: other_checkout(main, None, {"SUPERLITE_STATE_DIR": "<main>/.claude/worktrees/b1/.superlite"}) -> Path("<main>/.claude/worktrees/b1")
    e.g.: other_checkout(main, "<main>/.superlite", {"SUPERLITE_STATE_DIR": "<wt>/.superlite"}) -> Path("<wt>")
    e.g.: other_checkout(wt, None, {"SUPERLITE_STATE_DIR": "<wt>/.superlite"}) -> None"""
    import state  # noqa: E402  # O(1) lazy
    mine = state.git_root(root)  # O(d)
    if mine is None:  # O(1)
        return None  # O(1)
    mine = mine.resolve()  # O(d)
    if _not_a_run(mine, None):  # O(d)
        return None  # O(1)
    for named in (plan, env.get("SUPERLITE_STATE_DIR")):  # the explicit --plan first, then the variable | O(1) iterations
        if not named:  # O(1)
            continue  # O(1)
        folder = Path(root) / named  # an absolute path replaces root | O(1)
        if folder.is_file():  # a plan file names its folder | O(1)
            folder = folder.parent  # O(1)
        theirs = state.git_root(folder)  # O(d)
        if theirs is None:  # O(1)
            continue  # O(1)
        theirs = theirs.resolve()  # O(d)
        if theirs == mine or _not_a_run(theirs, None):  # O(d)
            continue  # O(1)
        same = state.common_dir(theirs)  # O(d)
        if same is not None and same == state.common_dir(mine):  # O(d)
            return theirs  # O(1)
    return None  # O(1)


def make_run_folder(path: str | Path) -> Path:  # O(1) + spawns #1381
    """-> `<path>/.superlite`, made when missing and added to info/exclude; OSError propagates."""
    sd = Path(path) / ".superlite"  # O(1)
    sd.mkdir(exist_ok=True)  # O(1)
    add_exclude(path, ".superlite", ".superlite/x")  # O(e) + spawns
    return sd  # O(1)


def record_link(path: Path, fresh: bool = False) -> Path | None:  # O(d) + one small write #1573
    """Write `{"path", "at"}` to `<state folder>/worktree.json` when the session's state folder exists; a link already
    naming path keeps its `at` unless `fresh` (ensure created the worktree); -> the file, else None. Never raises and never prints."""
    import contextlib  # noqa: E402  # O(1)
    import io  # noqa: E402  # O(1)
    import jsonfile  # noqa: E402  # O(1) module load
    import state  # noqa: E402  # O(1) module load
    try:  # O(1)
        with contextlib.redirect_stderr(io.StringIO()):  # a refused folder prints nothing | O(1)
            sd = Path(os.path.abspath(state.resolve(strict=False)))  # O(d)
        if not sd.is_dir():  # O(1)
            return None  # O(1)
        link = sd / "worktree.json"  # O(1)
        at = int(time.time())  # O(1)
        try:  # O(1)
            old = json.loads(link.read_text(encoding="utf-8"))  # O(1)
            if not fresh and old["path"] == path.as_posix() and isinstance(old["at"], int) and not isinstance(old["at"], bool):  # O(1)
                at = old["at"]  # O(1)
        except (OSError, ValueError, KeyError, TypeError):  # O(1)
            pass  # O(1)
        jsonfile.write_atomic(link, json.dumps({"path": path.as_posix(), "at": at}) + "\n", mkdir=False)  # O(1)
    except (Exception, SystemExit):  # a link that cannot be written never fails ensure | O(1)
        return None  # O(1)
    return link  # O(1)


def default_ref(top: str | Path) -> str | None:  # O(1) + spawns #1421
    """-> the default branch ref of the repository of `top` (origin/HEAD, origin/main, main, master), None when none resolves or on any failure."""
    try:  # O(1)
        import finish  # noqa: E402  # O(1) lazy
        ref: str | None = finish._default_ref(git, top)  # O(1) + spawns
        return ref  # O(1)
    except Exception:  # O(1)
        return None  # O(1)


def idle_run(path: str | Path, ref: str | None) -> bool:  # O(w + d) + spawns #1421
    """-> True when the worktree `path` is idle: `ref` resolves, HEAD has no commit beyond it, `git status` shows no change outside `.superlite/`,
    no live session owns its `.superlite` (a binding without a recorded pid counts as live) and no fleet worker is starting or busy. Any doubt gives False."""
    try:  # O(1)
        if not ref:  # O(1)
            return False  # O(1)
        import state  # noqa: E402  # O(1) lazy
        import orchestrator  # noqa: E402  # O(1) lazy
        import fleet_state  # noqa: E402  # O(1) lazy
        sd = Path(path) / ".superlite"  # O(1)
        other = state.live_owner(sd)  # O(d)
        if other:  # O(1)
            if orchestrator.alive_owner(sd) is not None:  # O(d)
                return False  # O(1)
            try:  # O(1)
                lines = state._binding(other).read_text(encoding="utf-8").splitlines()  # O(1)
            except OSError:  # O(1)
                return False  # O(1)
            pid_text = lines[1].strip() if len(lines) > 1 else ""  # O(1)
            if os.name == "nt" or not pid_text.isascii() or not pid_text.isdigit() or int(pid_text) <= 0:  # no usable pid (or Windows, no probe): unknown is live | O(1)
                return False  # O(1)
        if any(fleet_state.workers(sd, s) for s in ("starting", "busy")):  # O(w)
            return False  # O(w)
        rc, out, _ = git(path, "rev-list", "--count", f"{ref}..HEAD")  # O(1) + spawn
        if rc or out != "0":  # O(1)
            return False  # O(1)
        rc, out, _ = git(path, "status", "--porcelain", "--", ".", ":(exclude).superlite")  # O(files) + spawn
        return rc == 0 and not out  # O(1)
    except Exception:  # O(1)
        return False  # O(1)


def open_runs(top: str | Path, here: str | Path | None = None) -> list[dict[str, Any]]:  # O(w*(plan + d) + b*d) + spawn
    """-> the other open runs of the repository of `top`: [{label, path, files}] sorted by path; [] on any failure.
    A stable.json run no live batch names is dropped when `idle_run` holds (#1421)."""
    try:  # O(1)
        me = Path(here if here is not None else top).resolve()  # O(1)
        owner = next((a.parent for a in me.parents if a.name == ".superlite"), None)  # the checkout holding the tree `me` lies in | O(d)
        rc, out, _ = git(top, "worktree", "list", "--porcelain")  # O(w) + spawn
        if rc:  # O(1)
            return []  # O(1)
        blocks = [b.splitlines() for b in out.split("\n\n") if b.strip()]  # O(w)
        runs = {}  # resolved path -> run | O(1)
        main = None  # O(1)
        for i, lines in enumerate(blocks):  # O(w)
            path = Path(lines[0][9:]).resolve() if lines[0].startswith("worktree ") else None  # O(1)
            if i == 0:  # O(1)
                main = path  # O(1)
            if path is None or "bare" in lines or path == me or path == owner or _not_a_run(path, me) or not path.is_dir():  # O(d)
                continue  # O(1)
            plan = run_plan(path)  # O(f)
            if plan is None:  # O(1)
                continue  # O(1)
            branch = next((ln[18:] for ln in lines if ln.startswith("branch refs/heads/")), path.name)  # O(1)
            runs[path] = {"label": branch, "path": path.as_posix(), "files": set(_plan_owns(plan))}  # O(plan)
        named = set()  # paths a counted batch names | O(1)
        for b in _batches(main) if main is not None else []:  # O(b)
            wt, state = b.get("worktree"), b.get("state")  # O(1)
            if not wt or state in ("planned", "shipped") or not Path(str(wt)).is_dir():  # O(1)
                continue  # O(1)
            path = Path(str(wt)).resolve()  # O(1)
            if path == me or path == owner or _not_a_run(path, me):  # O(d)
                continue  # O(1)
            named.add(path)  # O(1)
            run = runs.setdefault(path, {"label": "", "path": path.as_posix(), "files": set()})  # O(1)
            run["label"] = f"{b.get('id', '?')} ({state})"  # O(1)
            run["files"].update(str(f) for f in b.get("files") or [] if isinstance(f, str))  # O(k)
        ref = default_ref(top) if any(p not in named for p in runs) else None  # O(1) + spawns
        for p in [p for p in runs if p not in named]:  # O(w)
            if idle_run(p, ref):  # O(w + d) + spawns
                del runs[p]  # O(1)
        return [{"label": r["label"], "path": r["path"], "files": sorted(r["files"])} for _, r in sorted(runs.items(), key=lambda kv: kv[1]["path"]) if r["files"]]  # O(w*k log k)
    except Exception:  # O(1) warn only
        return []  # O(1)


def _norm(entry: str) -> str:  # O(len entry)
    e = entry.replace("\\", "/")  # O(len)
    while e.startswith("./"):  # O(1)
        e = e[2:]  # O(len)
    return e  # O(1)


def _same(a: str, b: str) -> bool:  # O(len a + len b)
    if a == b:  # O(1)
        return True  # O(1)
    if (a.endswith("/") and b.startswith(a)) or (b.endswith("/") and a.startswith(b)):  # O(len)
        return True  # O(1) one is a folder holding the other
    return fnmatch.fnmatchcase(a, b) or fnmatch.fnmatchcase(b, a)  # O(len a * len b)


def overlaps(mine: Iterable[str], theirs: Iterable[str]) -> list[str]:  # O(k*j)
    """-> the entries of `mine` (as written, sorted, unique) that equal, sit under, or glob-match an entry of `theirs`."""
    other = [_norm(t) for t in theirs]  # O(j)
    return sorted({m for m in mine if any(_same(_norm(m), t) for t in other)})  # O(k*j)


def shown_list(items: Sequence[str], limit: int = 5) -> str:  # O(limit)
    more = f" (+{len(items) - limit} more)" if len(items) > limit else ""  # O(1)
    return ", ".join(items[:limit]) + more  # O(limit)


def overlap_line(run: Mapping[str, Any], shared: Sequence[str]) -> str:  # O(limit)
    return f"OVERLAP: {shown_list(shared)} also owned by open run {run['label']} at {run['path']}" + TAIL  # O(limit)


def ensure_lines(path: str | Path, state: str) -> list[str]:  # O(w*plan) + spawn
    """-> the stderr lines about other open runs for the run folder `path`; [] for no-repo or on any failure."""
    if state == "no-repo":  # O(1)
        return []  # O(1)
    try:  # O(1)
        runs = open_runs(path, here=path)  # O(w*plan)
        plan = run_plan(path)  # O(f)
        if plan is None:  # O(1)
            return [f"worktree: open run {r['label']} at {r['path']} owns {len(r['files'])} file{'' if len(r['files']) == 1 else 's'}: {shown_list(r['files'])}; keep your plan's Owns off them (plan lint warns on a shared file)" for r in runs]  # O(w*k)
        mine = _plan_owns(plan)  # O(plan)
        return [f"worktree: WARNING: {overlap_line(r, sh)}" for r in runs for sh in [overlaps(mine, r["files"])] if sh]  # O(w*k*j)
    except Exception:  # O(1) warn only
        return []  # O(1)


def inplace(reason: str, sd: str | Path) -> bool:  # O(f + r)
    """Record the in-place opt-out in the inline-flow marker of state folder `sd` and the ledger -> False when no marker."""
    f = Path(sd) / MARKER  # O(1)
    try:  # O(1)
        data = json.loads(f.read_text(encoding="utf-8"))  # O(f)
    except (OSError, ValueError):  # O(1) absent or unreadable
        return False  # O(1)
    if not isinstance(data, dict):  # O(1)
        return False  # O(1)
    data["inplace"] = reason  # O(1)
    f.write_text(json.dumps(data) + "\n", encoding="utf-8")  # O(f + r)
    with (Path(sd) / "progress.md").open("a", encoding="utf-8") as fh:  # O(1)
        fh.write(f"Ruling: in place - {reason}\n")  # O(r)
    return True  # O(1)


SCRATCH_USAGE = "usage: worktree scratch [--rev REV] [--repo DIR] -- COMMAND..."  # O(1)
SCRATCH_HELP = ("Run COMMAND (the arguments after --; one item is a shell string, several are joined) through sh in a detached scratch tree at the run's start SHA (--rev REV overrides), then remove the tree. "
                "COMMAND runs with SUPERLITE_RUN_ROOT (the run root), SUPERLITE_SCRATCH_TREE, SUPERLITE_SCRATCH_SHA, SUPERLITE_DERIVED_DATA_PATH and SUPERLITE_SOURCE_PACKAGES set.")  # O(1)


def scratch_command(command: str, tree: str | Path, packages: str | Path) -> str:  # O(len command) + xcodebuild segments
    """-> `command` with -clonedSourcePackagesDirPath (segments naming -scheme) and -derivedDataPath (the tree's) added to its xcodebuild calls."""
    import run_tests  # noqa: E402  # O(1) lazy module load
    flag = f"-clonedSourcePackagesDirPath {shlex.quote(str(packages))}"  # O(len packages)
    for m in reversed(list(run_tests.XCODEBUILD.finditer(command))):  # last to first keeps earlier offsets valid | O(len)
        rest = command[m.end():]  # O(len)
        end = run_tests.SEGMENT_END.search(rest)  # O(len)
        words = rest[:end.start() if end else len(rest)].split()  # O(len)
        if "-scheme" in words and "-clonedSourcePackagesDirPath" not in words:  # O(w)
            command = command[:m.end()] + " " + flag + command[m.end():]  # O(len)
    full: str = run_tests.with_derived_data(command, tree)  # O(len)
    return full  # O(len)


def scratch_rev(root: str | Path, rev: str | None = None) -> tuple[str, str]:  # O(1) + spawns
    """-> (sha, label): the commit `rev` names, else the run's start SHA; ('', reason) when none."""
    import run_tests  # noqa: E402  # O(1) lazy module load
    if rev is None:  # O(1)
        base: tuple[str, str] = run_tests.base_commit_of(root)  # O(1) + spawns
        sha, reason = base  # O(1)
        return (sha, "start SHA") if sha else ("", reason)  # O(1)
    rc, out, _ = git(root, "rev-parse", "--verify", "-q", f"{rev}^{{commit}}")  # O(1) + spawn
    return (out, f"--rev {rev}") if not rc and out else ("", f"unknown revision {rev}")  # O(1)


def _stop_group(proc: subprocess.Popen[bytes]) -> None:  # O(1) + up to 10 s wait
    """End the command's whole process group (SIGTERM, then SIGKILL after 10 s); later SIGTERM/SIGHUP/SIGINT are ignored meanwhile."""
    posix = os.name == "posix"  # O(1)
    for name in ("SIGTERM", "SIGHUP", "SIGINT"):  # the scratch finally restores them | O(1)
        if hasattr(signal, name):  # O(1)
            signal.signal(getattr(signal, name), signal.SIG_IGN)  # O(1)
    try:  # O(1)
        if posix:  # O(1)
            os.killpg(proc.pid, signal.SIGTERM)  # O(1)
        else:  # O(1)
            proc.terminate()  # O(1)
    except OSError:  # O(1) already gone
        pass  # O(1)
    end = time.monotonic() + 10  # O(1)
    while time.monotonic() < end:  # O(1) bounded by 10 s
        proc.poll()  # reap the leader: a zombie still counts in its group | O(1)
        if posix:  # O(1)
            try:  # O(1)
                os.killpg(proc.pid, 0)  # members alive? | O(1)
            except OSError:  # O(1) group empty
                break  # O(1)
        elif proc.poll() is not None:  # O(1)
            break  # O(1)
        time.sleep(0.05)  # O(1)
    else:  # O(1) still alive after 10 s
        try:  # O(1)
            os.killpg(proc.pid, signal.SIGKILL) if posix else proc.kill()  # O(1)
        except OSError:  # O(1)
            pass  # O(1)
    proc.wait()  # O(1)


def _on_signal(signum: int, frame: FrameType | None) -> NoReturn:  # O(1)
    raise SystemExit(128 + signum)  # O(1)


def scratch(root: str | Path, command: str, rev: str | None = None) -> int:  # O(files) + the command
    """Run `command` in a scratch tree at the start SHA, remove the tree afterwards -> the exit code."""
    import trees  # noqa: E402  # O(1) lazy module load
    top = git(root, "rev-parse", "--show-toplevel")[1] if not no_repo_reason(root) else ""  # O(1) + spawns
    if not top:  # O(1)
        print("worktree: scratch needs a git repository with a commit", file=sys.stderr)  # O(1)
        return 2  # O(1)
    root = str(Path(top).resolve())  # O(1)
    sha, label = scratch_rev(root, rev)  # O(1) + spawns
    if not sha:  # O(1)
        print(f"worktree: scratch: {label}", file=sys.stderr)  # O(1)
        return 2  # O(1)
    try:  # O(1)
        stale = sorted(d.name for d in (Path(root) / trees.TREES).glob("scratch-*") if d.is_dir())  # O(T log T)
    except OSError:  # O(1)
        stale = []  # O(1)
    for name in stale:  # O(T)
        if not trees.is_busy(root, name) and trees.drop(root, name):  # O(tree size)
            print(f"worktree: removed stale scratch tree {name}", file=sys.stderr)  # O(1)
    key = f"scratch-{os.getpid()}"  # O(1)
    old = {}  # O(1)
    for name in ("SIGTERM", "SIGHUP", "SIGINT"):  # O(1)
        if hasattr(signal, name):  # O(1)
            old[getattr(signal, name)] = signal.signal(getattr(signal, name), _on_signal)  # O(1)
    proc = None  # O(1)
    try:  # O(1)
        with trees.busy(root, key):  # O(1)
            try:  # O(1)
                try:  # O(1)
                    tree = trees.prepare_at(root, key, sha)  # O(files)
                except (RuntimeError, OSError) as ex:  # O(1)
                    print(f"worktree: scratch tree at {sha[:12]} not prepared: {ex}", file=sys.stderr)  # O(1)
                    return 1  # O(1)
                packages = Path(root) / ".build" / "SourcePackages"  # O(1)
                packages.mkdir(parents=True, exist_ok=True)  # O(1)
                add_exclude(root, ".build", ".build/x")  # O(e) + spawns
                print(f"worktree: scratch tree {tree} at {sha[:12]} ({label}); shared packages {packages}", file=sys.stderr)  # O(1)
                trees.derived_data_path(tree).mkdir(parents=True, exist_ok=True)  # the tree's own .build: never listed as missing | O(1)
                line = missing_line(missing_ignored(root, tree))  # O(i) + spawn
                if line:  # O(1)
                    print(line, file=sys.stderr)  # O(1)
                env = dict(os.environ, SUPERLITE_SCRATCH_TREE=str(tree), SUPERLITE_RUN_ROOT=root, SUPERLITE_SCRATCH_SHA=sha,  # O(1)
                           SUPERLITE_DERIVED_DATA_PATH=str(trees.derived_data_path(tree)), SUPERLITE_SOURCE_PACKAGES=str(packages))  # O(len env)
                proc = subprocess.Popen(scratch_command(command, tree, packages), shell=True, cwd=str(tree), env=env, start_new_session=os.name == "posix")  # O(1) + spawn
                code = proc.wait()  # the command's runtime
                return 128 - code if code < 0 else code  # O(1)
            finally:  # O(1)
                if proc is not None:  # O(1) every path: normal exit, error, signal; background members end too
                    _stop_group(proc)  # O(1)
                if trees.drop(root, key):  # O(tree size)
                    print("worktree: scratch tree removed", file=sys.stderr)  # O(1)
                else:  # O(1)
                    print(f"worktree: scratch tree {trees.tree_path(root, key)} not removed; sl trees clean removes it", file=sys.stderr)  # O(1)
    finally:  # O(1)
        for num, handler in old.items():  # O(1)
            signal.signal(num, handler)  # O(1)


def main(argv: list[str] | None = None) -> int:  # O(w) + spawns
    import autocommit  # O(1) lazy, as trees.main
    argv = list(sys.argv[1:] if argv is None else argv)  # O(len argv)
    command = None  # the argv after `--` of scratch, kept out of --plan stripping and argparse | O(1)
    if "--" in argv and "scratch" in argv[:argv.index("--")]:  # O(len argv)
        cut = argv.index("--")  # O(len argv)
        argv, command = argv[:cut], argv[cut + 1:]  # O(len argv)
    argv, plan = autocommit.split_plan(argv)  # --plan P / --plan=P removed, value ignored | O(len argv)
    if plan == "":  # O(1) --plan without a value
        print("usage: worktree ensure TOPIC [--repo DIR] [--branch NAME] [--dir NAME] | inplace --reason TEXT [--plan P]", file=sys.stderr)  # O(1)
        return 2  # O(1)
    ap = argparse.ArgumentParser(prog="worktree", epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")  # O(1)
    sub = ap.add_subparsers(dest="cmd", required=True)  # O(1)
    e = sub.add_parser("ensure")  # O(1)
    e.add_argument("topic")  # O(1)
    e.add_argument("--repo", default=".")  # O(1)
    e.add_argument("--branch", metavar="NAME", default=None)  # O(1)
    e.add_argument("--dir", metavar="NAME", default=None, dest="folder")  # O(1)
    i = sub.add_parser("inplace")  # O(1)
    i.add_argument("--reason", required=True)  # O(1)
    sc = sub.add_parser("scratch", usage=SCRATCH_USAGE[len("usage: "):], description=SCRATCH_HELP)  # O(1)
    sc.add_argument("--rev", default=None)  # O(1)
    sc.add_argument("--repo", default=".", metavar="DIR")  # O(1)
    a = ap.parse_args(argv)  # O(args)
    if a.cmd == "scratch":  # O(1)
        if not command:  # O(1)
            print(SCRATCH_USAGE, file=sys.stderr)  # O(1)
            return 2  # O(1)
        return scratch(a.repo, command[0] if len(command) == 1 else shlex.join(command), a.rev)  # O(files) + the command
    if a.cmd == "inplace":  # O(1)
        import state  # noqa: E402  # O(1) module load, only for this subcommand
        reason = " ".join(a.reason.split())  # one ledger line | O(r)
        if not reason:  # O(1)
            print("worktree: inplace needs a non-empty --reason", file=sys.stderr)  # O(1)
            return 2  # O(1)
        if not inplace(reason, state.resolve()):  # O(d + f)
            print("worktree: no inline flow is marked here; nothing to opt out of", file=sys.stderr)  # O(1)
            return 0  # O(1)
        print(f"worktree: in place - {reason}; edits in this checkout are no longer refused")  # O(r)
        return 0  # O(1)
    import state as host  # noqa: E402  # O(1) module load
    refusal = host.run_entry_refusal()  # a T3 child or unknown thread starts no run | O(1)
    if refusal:  # O(1)
        print(refusal, file=sys.stderr)  # O(1)
        return 2  # O(1)
    try:  # O(1)
        path, state = ensure(a.topic, Path(a.repo), a.branch, a.folder)  # O(w) + spawns
    except (Taken, BadBranch, BadFolder, BareCheckout) as ex:  # O(1)
        print(f"worktree: {ex}", file=sys.stderr)  # O(1)
        return 2  # O(1)
    except RuntimeError as ex:  # O(1)
        print(f"worktree: {ex}", file=sys.stderr)  # O(1)
        return 1  # O(1)
    if state == "no-repo":  # O(1)
        print(f"worktree: {no_repo_reason(path) or 'bare repository'}; using {path.as_posix()} as is", file=sys.stderr)  # O(1)
    elif state == "linked" and a.branch is not None:  # O(1)
        cur = git(path, "rev-parse", "--abbrev-ref", "HEAD")[1]  # O(1) + spawn
        if cur != a.branch:  # O(1)
            print(f"worktree: linked worktree is on {cur}, not {a.branch}; --branch ignored", file=sys.stderr)  # O(1)
    elif state == "linked" and a.folder is not None and path.name != a.folder:  # O(1)
        print(f"worktree: linked worktree is {path.as_posix()}; --dir ignored", file=sys.stderr)  # O(1)
    elif state == "created":  # O(1)
        line = missing_line(missing_ignored(path.parents[len(PARENT.split("/"))], path))  # the main root above <PARENT>/<name> | O(i) + spawn
        if line:  # O(1)
            print(line, file=sys.stderr)  # O(1)
    if state != "no-repo" and not _not_a_run(path, None):  # O(d) #1381
        try:  # O(1)
            make_run_folder(path)  # O(1) + spawns
        except OSError as ex:  # O(1)
            print(f"worktree: cannot make {path.as_posix()}/.superlite: {ex.strerror or ex}", file=sys.stderr)  # O(1)
        record_link(path, fresh=state == "created")  # O(d)
    for line in ensure_lines(path, state):  # O(w*plan)
        print(line, file=sys.stderr)  # O(1)
    print(path.as_posix())  # O(1)
    return 0  # O(1)


if __name__ == "__main__":  # O(1)
    sys.exit(main())  # O(1)
