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
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence
    from types import FrameType

PARENT = ".claude/worktrees"
INTERNAL = {".git", ".superlite", ".claude", "__pycache__", ".DS_Store"}  # (.DS_Store: OS noise a global gitignore lists) never listed as missing (#141)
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


def git(root: str | Path, *args: str) -> tuple[int, str, str]:
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, r.stdout.strip(), r.stderr.strip()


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


def missing_ignored(main: str | Path, wt: str | Path) -> list[str]:
    """-> sorted names (`.env`, `.venv/`) of the ignored top-level entries of the main checkout that `wt` lacks."""
    rc, out, _ = git(main, "ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--directory")
    if rc:
        return []
    names = set()
    for entry in out.split("\0"):
        bare = entry.rstrip("/")
        if bare and "/" not in bare and bare not in INTERNAL and not (Path(wt) / bare).exists():
            names.add(entry)
    return sorted(names)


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
        import plan_tools  # noqa: E402 | lazy: only an open run's plan needs it
        return [o for t in plan_tools.Plan.load(str(plan)).tasks for o in t.owns]
    except Exception:  # warn only: a broken plan gives no files
        return []


def _batches(main: str | Path) -> list[dict[str, Any]]:
    """-> the batches of `main/.superlite/backlog.json` ([] when absent or broken)."""
    try:
        data = json.loads((Path(main) / ".superlite" / "backlog.json").read_text(encoding="utf-8"))
        batches = data["batches"]
        return [b for b in batches if isinstance(b, dict)] if isinstance(batches, list) else []
    except (OSError, ValueError, KeyError, TypeError):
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
    import state  # noqa: E402 | lazy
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
    import contextlib  # noqa: E402
    import io  # noqa: E402
    import jsonfile  # noqa: E402
    import state  # noqa: E402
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
        import finish  # noqa: E402 | lazy
        ref: str | None = finish._default_ref(git, top)
        return ref
    except Exception:
        return None


def idle_run(path: str | Path, ref: str | None) -> bool:
    """-> True when the worktree `path` is idle: `ref` resolves, HEAD has no commit beyond it, `git status` shows no change outside `.superlite/`,
    no live session owns its `.superlite` (a binding without a recorded pid counts as live) and no fleet worker is starting or busy. Any doubt gives False."""
    try:
        if not ref:
            return False
        import state  # noqa: E402 | lazy
        import orchestrator  # noqa: E402 | lazy
        import fleet_state  # noqa: E402 | lazy
        sd = Path(path) / ".superlite"
        other = state.live_owner(sd)
        if other:
            if orchestrator.alive_owner(sd) is not None:
                return False
            try:
                lines = state._binding(other).read_text(encoding="utf-8").splitlines()
            except OSError:
                return False
            pid_text = lines[1].strip() if len(lines) > 1 else ""
            if os.name == "nt" or not pid_text.isascii() or not pid_text.isdigit() or int(pid_text) <= 0:  # no usable pid (or Windows, no probe): unknown is live
                return False
        if any(fleet_state.workers(sd, s) for s in ("starting", "busy")):
            return False
        rc, out, _ = git(path, "rev-list", "--count", f"{ref}..HEAD")
        if rc or out != "0":
            return False
        rc, out, _ = git(path, "status", "--porcelain", "--", ".", ":(exclude).superlite")
        return rc == 0 and not out
    except Exception:
        return False


def open_runs(top: str | Path, here: str | Path | None = None) -> list[dict[str, Any]]:
    """-> the other open runs of the repository of `top`: [{label, path, files}] sorted by path; [] on any failure.
    A stable.json run no live batch names is dropped when `idle_run` holds (#1421)."""
    try:
        me = Path(here if here is not None else top).resolve()
        owner = next((a.parent for a in me.parents if a.name == ".superlite"), None)  # the checkout holding the tree `me` lies in
        rc, out, _ = git(top, "worktree", "list", "--porcelain")
        if rc:
            return []
        blocks = [b.splitlines() for b in out.split("\n\n") if b.strip()]
        runs = {}  # resolved path -> run
        main = None
        for i, lines in enumerate(blocks):
            path = Path(lines[0][9:]).resolve() if lines[0].startswith("worktree ") else None
            if i == 0:
                main = path
            if path is None or "bare" in lines or path == me or path == owner or _not_a_run(path, me) or not path.is_dir():
                continue
            plan = run_plan(path)
            if plan is None:
                continue
            branch = next((ln[18:] for ln in lines if ln.startswith("branch refs/heads/")), path.name)
            runs[path] = {"label": branch, "path": path.as_posix(), "files": set(_plan_owns(plan))}
        named = set()  # paths a counted batch names
        for b in _batches(main) if main is not None else []:
            wt, state = b.get("worktree"), b.get("state")
            if not wt or state in ("planned", "shipped") or not Path(str(wt)).is_dir():
                continue
            path = Path(str(wt)).resolve()
            if path == me or path == owner or _not_a_run(path, me):
                continue
            named.add(path)
            run = runs.setdefault(path, {"label": "", "path": path.as_posix(), "files": set()})
            run["label"] = f"{b.get('id', '?')} ({state})"
            run["files"].update(str(f) for f in b.get("files") or [] if isinstance(f, str))
        ref = default_ref(top) if any(p not in named for p in runs) else None
        for p in [p for p in runs if p not in named]:
            if idle_run(p, ref):
                del runs[p]
        return [{"label": r["label"], "path": r["path"], "files": sorted(r["files"])} for _, r in sorted(runs.items(), key=lambda kv: kv[1]["path"]) if r["files"]]
    except Exception:  # warn only
        return []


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


def ensure_lines(path: str | Path, state: str) -> list[str]:
    """-> the stderr lines about other open runs for the run folder `path`; [] for no-repo or on any failure."""
    if state == "no-repo":
        return []
    try:
        runs = open_runs(path, here=path)
        plan = run_plan(path)
        if plan is None:
            return [f"worktree: open run {r['label']} at {r['path']} owns {len(r['files'])} file{'' if len(r['files']) == 1 else 's'}: {shown_list(r['files'])}; keep your plan's Owns off them (plan lint warns on a shared file)" for r in runs]
        mine = _plan_owns(plan)
        return [f"worktree: WARNING: {overlap_line(r, sh)}" for r in runs for sh in [overlaps(mine, r["files"])] if sh]
    except Exception:  # warn only
        return []


def inplace(reason: str, sd: str | Path) -> bool:
    """Record the in-place opt-out in the inline-flow marker of state folder `sd` and the ledger -> False when no marker."""
    f = Path(sd) / MARKER
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # absent or unreadable
        return False
    if not isinstance(data, dict):
        return False
    data["inplace"] = reason
    f.write_text(json.dumps(data) + "\n", encoding="utf-8")
    with (Path(sd) / "progress.md").open("a", encoding="utf-8") as fh:
        fh.write(f"Ruling: in place - {reason}\n")
    return True


SCRATCH_USAGE = "usage: worktree scratch [--rev REV] [--repo DIR] -- COMMAND..."
SCRATCH_HELP = ("Run COMMAND (the arguments after --; one item is a shell string, several are joined) through sh in a detached scratch tree at the run's start SHA (--rev REV overrides), then remove the tree. "
                "COMMAND runs with SUPERLITE_RUN_ROOT (the run root), SUPERLITE_SCRATCH_TREE, SUPERLITE_SCRATCH_SHA, SUPERLITE_DERIVED_DATA_PATH and SUPERLITE_SOURCE_PACKAGES set.")


def scratch_command(command: str, tree: str | Path, packages: str | Path) -> str:
    """-> `command` with -clonedSourcePackagesDirPath (segments naming -scheme) and -derivedDataPath (the tree's) added to its xcodebuild calls."""
    import run_tests  # noqa: E402 | lazy module load
    flag = f"-clonedSourcePackagesDirPath {shlex.quote(str(packages))}"
    for m in reversed(list(run_tests.XCODEBUILD.finditer(command))):  # last to first keeps earlier offsets valid
        rest = command[m.end():]
        end = run_tests.SEGMENT_END.search(rest)
        words = rest[:end.start() if end else len(rest)].split()
        if "-scheme" in words and "-clonedSourcePackagesDirPath" not in words:
            command = command[:m.end()] + " " + flag + command[m.end():]
    full: str = run_tests.with_derived_data(command, tree)
    return full


def scratch_rev(root: str | Path, rev: str | None = None) -> tuple[str, str]:
    """-> (sha, label): the commit `rev` names, else the run's start SHA; ('', reason) when none."""
    import run_tests  # noqa: E402 | lazy module load
    if rev is None:
        base: tuple[str, str] = run_tests.base_commit_of(root)
        sha, reason = base
        return (sha, "start SHA") if sha else ("", reason)
    rc, out, _ = git(root, "rev-parse", "--verify", "-q", f"{rev}^{{commit}}")
    return (out, f"--rev {rev}") if not rc and out else ("", f"unknown revision {rev}")


def _stop_group(proc: subprocess.Popen[bytes]) -> None:
    """End the command's whole process group (SIGTERM, then SIGKILL after 10 s); later SIGTERM/SIGHUP/SIGINT are ignored meanwhile."""
    posix = os.name == "posix"
    for name in ("SIGTERM", "SIGHUP", "SIGINT"):  # the scratch finally restores them
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), signal.SIG_IGN)
    try:
        if posix:
            os.killpg(proc.pid, signal.SIGTERM)
        else:
            proc.terminate()
    except OSError:  # already gone
        pass
    end = time.monotonic() + 10
    while time.monotonic() < end:  # bounded by 10 s
        proc.poll()  # reap the leader: a zombie still counts in its group
        if posix:
            try:
                os.killpg(proc.pid, 0)  # members alive?
            except OSError:  # group empty
                break
        elif proc.poll() is not None:
            break
        time.sleep(0.05)
    else:  # still alive after 10 s
        try:
            os.killpg(proc.pid, signal.SIGKILL) if posix else proc.kill()
        except OSError:
            pass
    proc.wait()


def _on_signal(signum: int, frame: FrameType | None) -> NoReturn:
    raise SystemExit(128 + signum)


def scratch(root: str | Path, command: str, rev: str | None = None) -> int:
    """Run `command` in a scratch tree at the start SHA, remove the tree afterwards -> the exit code."""
    import trees  # noqa: E402 | lazy module load
    top = git(root, "rev-parse", "--show-toplevel")[1] if not no_repo_reason(root) else ""
    if not top:
        print("worktree: scratch needs a git repository with a commit", file=sys.stderr)
        return 2
    root = str(Path(top).resolve())
    sha, label = scratch_rev(root, rev)
    if not sha:
        print(f"worktree: scratch: {label}", file=sys.stderr)
        return 2
    try:
        stale = sorted(d.name for d in (Path(root) / trees.TREES).glob("scratch-*") if d.is_dir())
    except OSError:
        stale = []
    for name in stale:
        if not trees.is_busy(root, name) and trees.drop(root, name):
            print(f"worktree: removed stale scratch tree {name}", file=sys.stderr)
    key = f"scratch-{os.getpid()}"
    old = {}
    for name in ("SIGTERM", "SIGHUP", "SIGINT"):
        if hasattr(signal, name):
            old[getattr(signal, name)] = signal.signal(getattr(signal, name), _on_signal)
    proc = None
    try:
        with trees.busy(root, key):
            try:
                try:
                    tree = trees.prepare_at(root, key, sha)
                except (RuntimeError, OSError) as ex:
                    print(f"worktree: scratch tree at {sha[:12]} not prepared: {ex}", file=sys.stderr)
                    return 1
                packages = Path(root) / ".build" / "SourcePackages"
                packages.mkdir(parents=True, exist_ok=True)
                add_exclude(root, ".build", ".build/x")
                print(f"worktree: scratch tree {tree} at {sha[:12]} ({label}); shared packages {packages}", file=sys.stderr)
                trees.derived_data_path(tree).mkdir(parents=True, exist_ok=True)  # the tree's own .build: never listed as missing
                line = missing_line(missing_ignored(root, tree))
                if line:
                    print(line, file=sys.stderr)
                env = dict(os.environ, SUPERLITE_SCRATCH_TREE=str(tree), SUPERLITE_RUN_ROOT=root, SUPERLITE_SCRATCH_SHA=sha,
                           SUPERLITE_DERIVED_DATA_PATH=str(trees.derived_data_path(tree)), SUPERLITE_SOURCE_PACKAGES=str(packages))
                proc = subprocess.Popen(scratch_command(command, tree, packages), shell=True, cwd=str(tree), env=env, start_new_session=os.name == "posix")
                code = proc.wait()  # the command's runtime
                return 128 - code if code < 0 else code
            finally:
                if proc is not None:  # every path: normal exit, error, signal; background members end too
                    _stop_group(proc)
                if trees.drop(root, key):
                    print("worktree: scratch tree removed", file=sys.stderr)
                else:
                    print(f"worktree: scratch tree {trees.tree_path(root, key)} not removed; sl trees clean removes it", file=sys.stderr)
    finally:
        for num, handler in old.items():
            signal.signal(num, handler)


def main(argv: list[str] | None = None) -> int:
    import autocommit  # lazy, as trees.main
    argv = list(sys.argv[1:] if argv is None else argv)
    command = None  # the argv after `--` of scratch, kept out of --plan stripping and argparse
    if "--" in argv and "scratch" in argv[:argv.index("--")]:
        cut = argv.index("--")
        argv, command = argv[:cut], argv[cut + 1:]
    argv, plan = autocommit.split_plan(argv)  # --plan P / --plan=P removed, value ignored
    if plan == "":  # --plan without a value
        print("usage: worktree ensure TOPIC [--repo DIR] [--branch NAME] [--dir NAME] | inplace --reason TEXT [--plan P]", file=sys.stderr)
        return 2
    ap = argparse.ArgumentParser(prog="worktree", epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("ensure")
    e.add_argument("topic")
    e.add_argument("--repo", default=".")
    e.add_argument("--branch", metavar="NAME", default=None)
    e.add_argument("--dir", metavar="NAME", default=None, dest="folder")
    i = sub.add_parser("inplace")
    i.add_argument("--reason", required=True)
    sc = sub.add_parser("scratch", usage=SCRATCH_USAGE[len("usage: "):], description=SCRATCH_HELP)
    sc.add_argument("--rev", default=None)
    sc.add_argument("--repo", default=".", metavar="DIR")
    a = ap.parse_args(argv)
    if a.cmd == "scratch":
        if not command:
            print(SCRATCH_USAGE, file=sys.stderr)
            return 2
        return scratch(a.repo, command[0] if len(command) == 1 else shlex.join(command), a.rev)
    if a.cmd == "inplace":
        import state  # noqa: E402
        reason = " ".join(a.reason.split())  # one ledger line
        if not reason:
            print("worktree: inplace needs a non-empty --reason", file=sys.stderr)
            return 2
        if not inplace(reason, state.resolve()):
            print("worktree: no inline flow is marked here; nothing to opt out of", file=sys.stderr)
            return 0
        print(f"worktree: in place - {reason}; edits in this checkout are no longer refused")
        return 0
    import state as host  # noqa: E402
    refusal = host.run_entry_refusal()  # a T3 child or unknown thread starts no run
    if refusal:
        print(refusal, file=sys.stderr)
        return 2
    try:
        path, state = ensure(a.topic, Path(a.repo), a.branch, a.folder)
    except (Taken, BadBranch, BadFolder, BareCheckout) as ex:
        print(f"worktree: {ex}", file=sys.stderr)
        return 2
    except RuntimeError as ex:
        print(f"worktree: {ex}", file=sys.stderr)
        return 1
    if state == "no-repo":
        print(f"worktree: {no_repo_reason(path) or 'bare repository'}; using {path.as_posix()} as is", file=sys.stderr)
    elif state == "linked" and a.branch is not None:
        cur = git(path, "rev-parse", "--abbrev-ref", "HEAD")[1]
        if cur != a.branch:
            print(f"worktree: linked worktree is on {cur}, not {a.branch}; --branch ignored", file=sys.stderr)
    elif state == "linked" and a.folder is not None and path.name != a.folder:
        print(f"worktree: linked worktree is {path.as_posix()}; --dir ignored", file=sys.stderr)
    elif state == "created":
        line = missing_line(missing_ignored(path.parents[len(PARENT.split("/"))], path))  # the main root above <PARENT>/<name>
        if line:
            print(line, file=sys.stderr)
    if state != "no-repo" and not _not_a_run(path, None):  # #1381
        try:
            make_run_folder(path)
        except OSError as ex:
            print(f"worktree: cannot make {path.as_posix()}/.superlite: {ex.strerror or ex}", file=sys.stderr)
        record_link(path, fresh=state == "created")
    for line in ensure_lines(path, state):
        print(line, file=sys.stderr)
    print(path.as_posix())
    return 0


if __name__ == "__main__":
    sys.exit(main())
