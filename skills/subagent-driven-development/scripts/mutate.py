#!/usr/bin/env python3
"""Make and remove the throwaway tree of a package-reviewer's or fixer's mutation check.

    mutate.py start <sha> --name NAME [--copy PATH ...] | end NAME

`start` adds a detached worktree of <sha> at `<project>/.superlite/mutate/NAME` (an old tree of that NAME is
replaced), copies each --copy file or folder (relative to the project) to the same place in it, and the project's
`.superlite/test-cmd.json`. It copies no build output: a cloned .build or DerivedData rebuilds everything in a new
path (#1205), so the tree's first run builds from scratch and run_tests prices its wait for that. `end` removes the
tree, the worktrees nested in it and its build output, then prunes, and removes the folders Xcode kept for removed trees in the
shared DerivedData home (`trees.sweep_derived_data`, #1326).
The project is the git toplevel of the cwd; from inside a mutation tree, the project that tree belongs to.
Exit 0 done (also `end` of a missing tree), 1 git failed or a tree was not removed, 2 refused (bad NAME, unknown
commit, a copy that is missing, outside the project, the whole project or under `.superlite/`, no git checkout).
Messages of 1 and 2: `mutate: <reason>` on stderr. Stdlib only.
"""
from __future__ import annotations
from collections.abc import Callable, Sequence
from types import TracebackType
import argparse
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _workflow_ledger as workflow_ledger  # noqa: E402

NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")  # run_tests' WORKER_NAME
MUTATE = Path(".superlite") / "mutate"
TEST_CMD = Path(".superlite") / "test-cmd.json"
TRIES, PAUSE = 5, 0.5  # a language server can write into the tree while it is removed (#1178)


class Refused(Exception):  # bad input, nothing was changed: exit 2
    pass


def _git(root: str | Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode != 0:
        lines = r.stderr.strip().splitlines()
        raise RuntimeError(lines[-1] if lines else f"git {args[0]} exited {r.returncode}")
    return r.stdout


def tree_of(path: str | Path) -> tuple[Path, Path] | None:  # -> (project, tree) when path lies in a mutation tree, else None
    p = Path(path).resolve()
    for d in (p, *p.parents):
        if (d / ".git").exists():  # the first checkout up decides
            if d.parent.name == MUTATE.name and d.parent.parent.name == MUTATE.parent.name:
                return d.parents[2], d
            return None
    return None


def _check_name(name: str) -> None:
    if not NAME.fullmatch(name):
        raise Refused(f"NAME must be 1 to 64 of [A-Za-z0-9_-], got {name}")


def _copy_place(root: Path, path: str) -> Path:  # the root-relative place of one --copy path; refuses what must not be copied
    src = root / path  # an absolute path replaces root
    if not src.exists():
        raise Refused(f"--copy {path}: not found")
    real = src.resolve()
    at = src.parent.resolve() / src.name if src.is_symlink() else real  # a link keeps its own place
    for p in (real, at):
        if p == root:  # the copy would hold the tree itself
            raise Refused(f"--copy {path}: the whole project")
        if root not in p.parents:
            raise Refused(f"--copy {path}: outside the project")
        if p.relative_to(root).parts[0] == ".git":  # it would replace the tree's own .git link
            raise Refused(f"--copy {path}: the git folder")
        if p.relative_to(root).parts[0] == MUTATE.parts[0]:
            raise Refused(f"--copy {path}: under .superlite/")
    return at.relative_to(root)


def _registered(root: Path, tree: Path) -> list[Path]:  # registered worktrees at or under the tree, deepest first
    base = tree.parent.resolve() / tree.name  # git lists real paths
    listed = _git(root, "worktree", "list", "--porcelain").splitlines()
    paths = (Path(ln[len("worktree "):]).resolve() for ln in listed if ln.startswith("worktree "))
    return sorted((p for p in paths if p == base or base in p.parents), key=lambda p: len(p.parts), reverse=True)


def _writable(func: Callable[..., object], path: str, excinfo: tuple[type[BaseException], BaseException, TracebackType]) -> None:  # rmtree onerror: make the entry and its folder writable, retry once
    for p in (os.path.dirname(path), path):
        if not os.path.islink(p):  # chmod would follow the link out of the tree
            try:
                os.chmod(p, os.lstat(p).st_mode | stat.S_IRWXU)
            except OSError:  # the retry below reports it
                pass
    if func not in (os.unlink, os.rmdir):  # a failed listing waits for the next try
        raise excinfo[1]
    func(path)


def _remove(root: Path, tree: Path) -> str:  # remove the tree and every worktree in it; "" when gone, else why not
    for p in _registered(root, tree):
        try:
            _git(root, "worktree", "remove", "--force", str(p))
        except RuntimeError:  # rmtree and prune finish it
            pass
    why = ""
    for attempt in range(TRIES):
        if not os.path.lexists(tree):
            break
        if attempt:
            time.sleep(PAUSE)
        try:
            shutil.rmtree(tree, onerror=_writable)
        except OSError as e:
            why = str(e)
    try:
        _git(root, "worktree", "prune")
    except RuntimeError:  # the listing below tells what stayed
        pass
    try:
        tree.parent.rmdir()  # only when empty
    except OSError:  # other trees, or no such folder
        pass
    if os.path.lexists(tree):
        return why or "the folder is back"
    left = _registered(root, tree)
    return f"still a registered worktree: {left[0]}" if left else ""


def start(root: str | Path, sha: str, name: str, copies: Sequence[str]) -> Path:  # -> the new tree; cwd must be inside root
    root = Path(root).resolve()
    _check_name(name)
    try:
        commit = _git(root, "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}").strip()
    except RuntimeError:
        raise Refused(f"unknown commit {sha}") from None
    places = [_copy_place(root, p) for p in copies]  # all checked before any change
    tree = root / MUTATE / name
    why = _remove(root, tree)  # spawns: an earlier check's tree goes first
    if why:
        raise RuntimeError(f"{(MUTATE / name).as_posix()} not removed: {why}")
    workflow_ledger.setup_exclude()
    _git(root, "worktree", "add", "--detach", "--force", str(tree), commit)
    for given, place in zip(copies, places):
        src, dst = root / given, tree / place
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dst, dirs_exist_ok=True)
        else:
            shutil.copy2(src, dst)
    if (root / TEST_CMD).is_file():
        (tree / TEST_CMD).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / TEST_CMD, tree / TEST_CMD)
    return tree


def end(root: str | Path, name: str) -> bool:  # True when no folder and no registered worktree of this NAME is left
    root = Path(root).resolve()
    _check_name(name)
    return not _remove(root, root / MUTATE / name)


def _project(cwd: str | Path) -> Path:
    found = tree_of(cwd)
    if found:
        return found[0]
    try:
        return Path(_git(cwd, "rev-parse", "--show-toplevel").strip()).resolve()
    except RuntimeError:
        raise Refused("not in a git checkout") from None


def _run_start(root: Path, a: argparse.Namespace) -> int:
    rel = (MUTATE / a.name).as_posix()
    old = os.path.lexists(root / MUTATE / a.name)
    tree = start(root, a.sha, a.name, a.copy)
    if old:
        print(f"mutate: replaced the old tree {rel}")
    head = _git(tree, "rev-parse", "HEAD").strip()
    sl = Path(__file__).resolve().parent / "sl"
    print(f"mutate: tree {rel} at {head[:12]}, copied {len(a.copy)} path(s)")
    print(f"tree: {tree}")
    print(f"run: cd {shlex.quote(str(tree))} && {shlex.quote(str(sl))} run_tests --fast PATHS --background")
    print(f"end: {shlex.quote(str(sl))} mutate end {a.name}")
    return 0


def _run_end(root: Path, name: str) -> int:
    _check_name(name)
    rel = (MUTATE / name).as_posix()
    tree = root / MUTATE / name
    old = os.path.lexists(tree)
    why = _remove(root, tree)
    if why:
        print(f"mutate: {rel} not removed: {why}", file=sys.stderr)
        return 1
    print(f"mutate: removed {rel}" if old else f"mutate: no tree {rel}")
    if old:  # the folder Xcode keeps for the tree in the shared DerivedData home goes too (#1326)
        try:  # best effort
            import trees  # lazy
            n, freed = trees.sweep_derived_data()
            if n:
                print(f"mutate: removed {n} orphaned DerivedData folder(s), {freed / 1024 ** 3:.1f} GB")
        except Exception:  # noqa: BLE001
            pass
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="mutate.py", description=__doc__, epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")
    ap.add_argument("--plan", help="accepted and ignored (#336)")  # accepted and ignored (#1346)
    sub = ap.add_subparsers(dest="command", required=True)
    sp = sub.add_parser("start")
    sp.add_argument("sha")
    sp.add_argument("--name", required=True)
    sp.add_argument("--copy", action="append", default=[], metavar="PATH")
    sub.add_parser("end").add_argument("name")
    for sp in dict.fromkeys(sub.choices.values()):  # --plan after the verb is accepted and ignored (#1346)
        if "--plan" not in sp._option_string_actions:
            sp.add_argument("--plan", default=argparse.SUPPRESS, help="accepted and ignored (#336)")
    a = ap.parse_args(argv)
    try:
        root = _project(os.getcwd())
        os.chdir(root)  # never stand in the folder that goes
        return _run_start(root, a) if a.command == "start" else _run_end(root, a.name)
    except Refused as e:
        print(f"mutate: {e}", file=sys.stderr)
        return 2
    except (RuntimeError, OSError) as e:
        print(f"mutate: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
