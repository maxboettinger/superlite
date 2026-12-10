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
import json
import os
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn
from superlite.core.git import git, is_linked, no_repo_reason  # noqa: E402,F401 | moved there (W2.0); flat callers keep these names
from superlite.gitops.worktree import *  # noqa: E402,F403 | the L1 part moved there (W2-B); flat callers keep these names
from superlite.gitops.worktree import _not_a_run, _plan_owns  # noqa: E402,F401 | private names this file and other flat scripts read

if TYPE_CHECKING:
    from types import FrameType

INTERNAL = {".git", ".superlite", ".claude", "__pycache__", ".DS_Store"}  # (.DS_Store: OS noise a global gitignore lists) never listed as missing (#141)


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


def _batches(main: str | Path) -> list[dict[str, Any]]:
    """-> the batches of `main/.superlite/backlog.json` ([] when absent or broken)."""
    try:
        data = json.loads((Path(main) / ".superlite" / "backlog.json").read_text(encoding="utf-8"))
        batches = data["batches"]
        return [b for b in batches if isinstance(b, dict)] if isinstance(batches, list) else []
    except (OSError, ValueError, KeyError, TypeError):
        return []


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


SCRATCH_USAGE = "usage: worktree scratch [--rev REV] [--repo DIR] -- COMMAND..."


SCRATCH_HELP = ("Run COMMAND (the arguments after --; one item is a shell string, several are joined) through sh in a detached scratch tree at the run's start SHA (--rev REV overrides), then remove the tree. "
                "COMMAND runs with SUPERLITE_RUN_ROOT (the run root), SUPERLITE_SCRATCH_TREE, SUPERLITE_SCRATCH_SHA, SUPERLITE_DERIVED_DATA_PATH and SUPERLITE_SOURCE_PACKAGES set.")


def scratch_command(command: str, tree: str | Path, packages: str | Path) -> str:
    """-> `command` with -clonedSourcePackagesDirPath (segments naming -scheme) and -derivedDataPath (the tree's) added to its xcodebuild calls."""
    from superlite.workflow import run_tests  # noqa: E402 | lazy module load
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
    from superlite.workflow import run_tests  # noqa: E402 | lazy module load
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
    from superlite.gitops import trees  # noqa: E402 | lazy module load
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
    from superlite.gitops import autocommit  # lazy, as trees.main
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
        from superlite.core import state  # noqa: E402
        reason = " ".join(a.reason.split())  # one ledger line
        if not reason:
            print("worktree: inplace needs a non-empty --reason", file=sys.stderr)
            return 2
        if not inplace(reason, state.resolve()):
            print("worktree: no inline flow is marked here; nothing to opt out of", file=sys.stderr)
            return 0
        print(f"worktree: in place - {reason}; edits in this checkout are no longer refused")
        return 0
    from superlite.core import state as host  # noqa: E402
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
