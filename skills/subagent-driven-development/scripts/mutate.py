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
# Complexity notation:
#   d = folders above a path, T = files in a tree, w = registered worktrees, C = bytes under the --copy paths
from __future__ import annotations  # O(1)
from collections.abc import Callable, Sequence  # O(1)
from types import TracebackType  # O(1)
import argparse  # O(1)
import os  # O(1)
import re  # O(1)
import shlex  # O(1)
import shutil  # O(1)
import stat  # O(1)
import subprocess  # O(1)
import sys  # O(1)
import time  # O(1)
from pathlib import Path  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import commit_task  # noqa: E402 | O(1)

NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")  # O(1) run_tests' WORKER_NAME
MUTATE = Path(".superlite") / "mutate"  # O(1)
TEST_CMD = Path(".superlite") / "test-cmd.json"  # O(1)
TRIES, PAUSE = 5, 0.5  # a language server can write into the tree while it is removed (#1178) | O(1)


class Refused(Exception):  # bad input, nothing was changed: exit 2 | O(1)
    pass  # O(1)


def _git(root: str | Path, *args: str) -> str:  # O(output) + process spawn
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,  # O(output) + process spawn
                       encoding="utf-8", errors="replace")  # O(1)
    if r.returncode != 0:  # O(1)
        lines = r.stderr.strip().splitlines()  # O(output)
        raise RuntimeError(lines[-1] if lines else f"git {args[0]} exited {r.returncode}")  # O(1)
    return r.stdout  # O(1)


def tree_of(path: str | Path) -> tuple[Path, Path] | None:  # -> (project, tree) when path lies in a mutation tree, else None | O(d) stats
    p = Path(path).resolve()  # O(d)
    for d in (p, *p.parents):  # O(d) iterations
        if (d / ".git").exists():  # O(1) the first checkout up decides
            if d.parent.name == MUTATE.name and d.parent.parent.name == MUTATE.parent.name:  # O(1)
                return d.parents[2], d  # O(1)
            return None  # O(1)
    return None  # O(1)


def _check_name(name: str) -> None:  # O(len name)
    if not NAME.fullmatch(name):  # O(len name)
        raise Refused(f"NAME must be 1 to 64 of [A-Za-z0-9_-], got {name}")  # O(1)


def _copy_place(root: Path, path: str) -> Path:  # the root-relative place of one --copy path; refuses what must not be copied | O(d)
    src = root / path  # O(1) an absolute path replaces root
    if not src.exists():  # O(1)
        raise Refused(f"--copy {path}: not found")  # O(1)
    real = src.resolve()  # O(d)
    at = src.parent.resolve() / src.name if src.is_symlink() else real  # a link keeps its own place | O(d)
    for p in (real, at):  # O(1) iterations
        if p == root:  # O(d) the copy would hold the tree itself
            raise Refused(f"--copy {path}: the whole project")  # O(1)
        if root not in p.parents:  # O(d)
            raise Refused(f"--copy {path}: outside the project")  # O(1)
        if p.relative_to(root).parts[0] == ".git":  # O(d) it would replace the tree's own .git link
            raise Refused(f"--copy {path}: the git folder")  # O(1)
        if p.relative_to(root).parts[0] == MUTATE.parts[0]:  # O(d)
            raise Refused(f"--copy {path}: under .superlite/")  # O(1)
    return at.relative_to(root)  # O(d)


def _registered(root: Path, tree: Path) -> list[Path]:  # registered worktrees at or under the tree, deepest first | O(w log w) + process spawn
    base = tree.parent.resolve() / tree.name  # O(d) git lists real paths
    listed = _git(root, "worktree", "list", "--porcelain").splitlines()  # O(w) + process spawn
    paths = (Path(ln[len("worktree "):]).resolve() for ln in listed if ln.startswith("worktree "))  # O(w * d)
    return sorted((p for p in paths if p == base or base in p.parents), key=lambda p: len(p.parts), reverse=True)  # O(w log w)


def _writable(func: Callable[..., object], path: str, excinfo: tuple[type[BaseException], BaseException, TracebackType]) -> None:  # rmtree onerror: make the entry and its folder writable, retry once | O(1)
    for p in (os.path.dirname(path), path):  # O(1) iterations
        if not os.path.islink(p):  # O(1) chmod would follow the link out of the tree
            try:  # O(1)
                os.chmod(p, os.lstat(p).st_mode | stat.S_IRWXU)  # O(1)
            except OSError:  # O(1) the retry below reports it
                pass  # O(1)
    if func not in (os.unlink, os.rmdir):  # O(1) a failed listing waits for the next try
        raise excinfo[1]  # O(1)
    func(path)  # O(1)


def _remove(root: Path, tree: Path) -> str:  # remove the tree and every worktree in it; "" when gone, else why not | O(T) + w spawns
    for p in _registered(root, tree):  # O(w) iterations, nested ones first
        try:  # O(1)
            _git(root, "worktree", "remove", "--force", str(p))  # O(T) + process spawn
        except RuntimeError:  # O(1) rmtree and prune finish it
            pass  # O(1)
    why = ""  # O(1)
    for attempt in range(TRIES):  # O(TRIES) iterations
        if not os.path.lexists(tree):  # O(1)
            break  # O(1)
        if attempt:  # O(1)
            time.sleep(PAUSE)  # O(1)
        try:  # O(1)
            shutil.rmtree(tree, onerror=_writable)  # O(T)
        except OSError as e:  # O(1)
            why = str(e)  # O(len)
    try:  # O(1)
        _git(root, "worktree", "prune")  # O(w) + process spawn
    except RuntimeError:  # O(1) the listing below tells what stayed
        pass  # O(1)
    try:  # O(1)
        tree.parent.rmdir()  # O(1) only when empty
    except OSError:  # O(1) other trees, or no such folder
        pass  # O(1)
    if os.path.lexists(tree):  # O(1)
        return why or "the folder is back"  # O(1)
    left = _registered(root, tree)  # O(w log w) + process spawn
    return f"still a registered worktree: {left[0]}" if left else ""  # O(1)


def start(root: str | Path, sha: str, name: str, copies: Sequence[str]) -> Path:  # -> the new tree; cwd must be inside root | O(T + C) + spawns
    root = Path(root).resolve()  # O(d)
    _check_name(name)  # O(len name)
    try:  # O(1)
        commit = _git(root, "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}").strip()  # O(1) + process spawn
    except RuntimeError:  # O(1)
        raise Refused(f"unknown commit {sha}") from None  # O(1)
    places = [_copy_place(root, p) for p in copies]  # O(copies * d), all checked before any change
    tree = root / MUTATE / name  # O(1)
    why = _remove(root, tree)  # O(T) + spawns: an earlier check's tree goes first
    if why:  # O(1)
        raise RuntimeError(f"{(MUTATE / name).as_posix()} not removed: {why}")  # O(1)
    commit_task.setup_exclude()  # O(x) + process spawn
    _git(root, "worktree", "add", "--detach", "--force", str(tree), commit)  # O(T) + process spawn
    for given, place in zip(copies, places):  # O(copies) iterations
        src, dst = root / given, tree / place  # O(1)
        dst.parent.mkdir(parents=True, exist_ok=True)  # O(d)
        if src.is_dir():  # O(1)
            shutil.copytree(src, dst, dirs_exist_ok=True)  # O(C)
        else:  # O(1)
            shutil.copy2(src, dst)  # O(C)
    if (root / TEST_CMD).is_file():  # O(1)
        (tree / TEST_CMD).parent.mkdir(parents=True, exist_ok=True)  # O(1)
        shutil.copy2(root / TEST_CMD, tree / TEST_CMD)  # O(file)
    return tree  # O(1)


def end(root: str | Path, name: str) -> bool:  # True when no folder and no registered worktree of this NAME is left | O(T) + spawns
    root = Path(root).resolve()  # O(d)
    _check_name(name)  # O(len name)
    return not _remove(root, root / MUTATE / name)  # O(T) + spawns


def _project(cwd: str | Path) -> Path:  # O(d) + process spawn
    found = tree_of(cwd)  # O(d)
    if found:  # O(1)
        return found[0]  # O(1)
    try:  # O(1)
        return Path(_git(cwd, "rev-parse", "--show-toplevel").strip()).resolve()  # O(d) + process spawn
    except RuntimeError:  # O(1)
        raise Refused("not in a git checkout") from None  # O(1)


def _run_start(root: Path, a: argparse.Namespace) -> int:  # O(T + C) + spawns
    rel = (MUTATE / a.name).as_posix()  # O(1)
    old = os.path.lexists(root / MUTATE / a.name)  # O(1)
    tree = start(root, a.sha, a.name, a.copy)  # O(T + C) + spawns
    if old:  # O(1)
        print(f"mutate: replaced the old tree {rel}")  # O(1)
    head = _git(tree, "rev-parse", "HEAD").strip()  # O(1) + process spawn
    sl = Path(__file__).resolve().parent / "sl"  # O(d)
    print(f"mutate: tree {rel} at {head[:12]}, copied {len(a.copy)} path(s)")  # O(1)
    print(f"tree: {tree}")  # O(1)
    print(f"run: cd {shlex.quote(str(tree))} && {shlex.quote(str(sl))} run_tests --fast PATHS --background")  # O(len)
    print(f"end: {shlex.quote(str(sl))} mutate end {a.name}")  # O(len)
    return 0  # O(1)


def _run_end(root: Path, name: str) -> int:  # O(T) + spawns
    _check_name(name)  # O(len name)
    rel = (MUTATE / name).as_posix()  # O(1)
    tree = root / MUTATE / name  # O(1)
    old = os.path.lexists(tree)  # O(1)
    why = _remove(root, tree)  # O(T) + spawns
    if why:  # O(1)
        print(f"mutate: {rel} not removed: {why}", file=sys.stderr)  # O(1)
        return 1  # O(1)
    print(f"mutate: removed {rel}" if old else f"mutate: no tree {rel}")  # O(1)
    if old:  # O(1) the folder Xcode keeps for the tree in the shared DerivedData home goes too (#1326)
        try:  # O(1) best effort
            import trees  # O(1) lazy
            n, freed = trees.sweep_derived_data()  # O(folders + files)
            if n:  # O(1)
                print(f"mutate: removed {n} orphaned DerivedData folder(s), {freed / 1024 ** 3:.1f} GB")  # O(1)
        except Exception:  # noqa: BLE001  # O(1)
            pass  # O(1)
    return 0  # O(1)


def main(argv: list[str] | None = None) -> int:  # O(T + C) + spawns
    ap = argparse.ArgumentParser(prog="mutate.py", description=__doc__, epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")  # O(1)
    ap.add_argument("--plan", help="accepted and ignored (#336)")  # accepted and ignored (#1346) | O(1)
    sub = ap.add_subparsers(dest="command", required=True)  # O(1)
    sp = sub.add_parser("start")  # O(1)
    sp.add_argument("sha")  # O(1)
    sp.add_argument("--name", required=True)  # O(1)
    sp.add_argument("--copy", action="append", default=[], metavar="PATH")  # O(1)
    sub.add_parser("end").add_argument("name")  # O(1)
    for sp in dict.fromkeys(sub.choices.values()):  # --plan after the verb is accepted and ignored (#1346) | O(1)
        if "--plan" not in sp._option_string_actions:  # O(1)
            sp.add_argument("--plan", default=argparse.SUPPRESS, help="accepted and ignored (#336)")  # O(1)
    a = ap.parse_args(argv)  # O(len argv)
    try:  # O(1)
        root = _project(os.getcwd())  # O(d) + process spawn
        os.chdir(root)  # never stand in the folder that goes | O(1)
        return _run_start(root, a) if a.command == "start" else _run_end(root, a.name)  # O(T + C) + spawns
    except Refused as e:  # O(1)
        print(f"mutate: {e}", file=sys.stderr)  # O(1)
        return 2  # O(1)
    except (RuntimeError, OSError) as e:  # O(1)
        print(f"mutate: {e}", file=sys.stderr)  # O(1)
        return 1  # O(1)


if __name__ == "__main__":  # O(1)
    sys.exit(main())  # O(T + C) + spawns
