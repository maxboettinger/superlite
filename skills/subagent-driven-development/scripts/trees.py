#!/usr/bin/env python3
"""Isolated test tree per task, so parallel agents never compile each other's half-edited files.

    trees.py clean [--plan P] [--module-cache-hours H]
                                remove every tree under .superlite/trees, print `removed N`, then remove the
                                Xcode DerivedData folders of trees that no longer exist; with the option, also
                                the ModuleCache.noindex entries untouched for H hours
    trees.py path Tn [--plan P] print the tree path of task Tn (without creating it)
    trees.py refresh [--onto REV] [--plan P]
                                report how the trees follow a run moved off its base; with --onto, first move
                                the run onto REV (fast-forward or rebase) unless REV changes files of the run (#908)

`--plan P` (anywhere in the arguments) works in the git checkout holding P, else in the current folder.

A tree is a detached git worktree at `.superlite/trees/<task>` on the base commit (the newest
checkpoint, else HEAD; after the run moved onto a newer HEAD (fast-forward or rebase), HEAD plus the newest
checkpoint's changes since the run's base, `moved_base`, #908). `prepare` resets it to the base and overlays only the task's own files
(modified, new or deleted in the main tree). Untracked build output in the tree is never removed by `prepare`.
Cleanup (GitHub #574): `busy` marks a tree in use (`<key>.busy.<pid>`), `reap` drops the trees of committed tasks and
stopped workers that are not busy, `clean_idle` drops every tree nothing runs in, `sweep_scratch_builds` removes Xcode
build folders in a removed worktree's Claude Code session scratchpads (#614), `sweep_derived_data` removes orphaned DerivedData of removed trees and mutation trees (#1326), `evict_module_cache`
removes the least recently written module cache entries until a number of bytes is free, `relieve_module_cache` does that toward the warn level of the cache's own volume and pauses after an eviction that freed no space, `module_cache_turn` gives one process per 10 minutes and DerivedData home the automatic walk of the module cache, `disk_shortfall` is the gap to the warn level, `disk_gate`
refuses on a nearly full disk (`disk_levels` gives its two levels). Thresholds come from SUPERLITE_DISK_FLOOR_GB (20), SUPERLITE_DISK_WARN_GB (50) and
SUPERLITE_DERIVED_DATA_HOME, read at call time. Nothing is removed outside .superlite/trees and the DerivedData home.
Simulators (#672): `listed_simulators` reads a worktree's .superlite/simulators.txt, `remove_simulators` shuts down and
deletes each listed one (argv list, never a shell; `simctl_argv` is `xcrun simctl` or SUPERLITE_SIMCTL),
`simulator_devices` lists the devices, `present_simulators` keeps the entries a device still matches.
Reference re-record (#1176): `drop_references` removes the owned snapshot files of `--fast` test files in a tree (files below the test's `__Snapshots__` folder whose folder path holds the test stem, B396; for a `File::test` selector only those named `<test>.*`);
`sync_back` copies what a run changed in the tree, inside the task's Owns, back to the run root and refuses files the root changed meanwhile.
Stdlib only.
"""
# Complexity notation: f = changed files in the main tree, o = Owns globs, T = trees
from __future__ import annotations  # O(1)

import contextlib  # O(1)
import json  # O(1)
import math  # O(1)
import os  # O(1)
import plistlib  # O(1)
import re  # O(1)
import shlex  # O(1)
import time  # O(1)
import shutil  # O(1)
import subprocess  # O(1)
import sys  # O(1)
import threading  # O(1)
from collections.abc import Generator, Iterable, Iterator, Mapping, Sequence  # O(1)
from pathlib import Path  # O(1)
from typing import Any  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(path list)
import next_tasks as nt  # noqa: E402  # O(1) module load

TREES = ".superlite/trees"  # O(1)
STATE = ".superlite/checkpoints.json"  # O(1) same file as autocommit.STATE
GIB = 1024 ** 3  # O(1)
KEY = re.compile(r"[A-Za-z0-9_-]+")  # O(1) a tree key that may be removed
STAGE_TIMEOUT = 240  # O(1) seconds one stage git call may run; below the 300 s tree lock wait


def git(root: str | Path, *args: str) -> str:  # O(output) + process spawn
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")  # O(output)
    if r.returncode:  # O(1)
        raise RuntimeError(f"git {' '.join(args)} failed: {r.stderr.strip()}")  # O(1)
    return r.stdout  # O(1)


_MOVED = {}  # O(1) (resolved root, base, newest, head) -> moved_base result, per process
_MOVED_LOCK = threading.Lock()  # O(1) guards the check-and-fill of _MOVED
_WARNED = set()  # O(1) memo keys whose fallback line was printed


def _git_env(root: str | Path, args: list[str], env: dict[str, str] | None = None, stdin: str | None = None) -> str:  # git with extra environment and optional stdin; stdout | O(output) + spawn
    full = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}  # O(env)
    full.update(env or {})  # O(env)
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", errors="replace", env=full, input=stdin)  # O(output)
    if r.returncode:  # O(1)
        raise RuntimeError(f"git {' '.join(args)} failed: {r.stderr.strip()}")  # O(1)
    return r.stdout  # O(1)


def _tree_changes(root: str | Path, a: str, b: str) -> dict[str, tuple[str, str]]:  # {path: (mode, sha)} of a..b; mode "0" marks a deletion | O(changes) + spawn
    parts = git(root, "diff-tree", "-r", "-z", "--no-renames", a, b).split("\0")  # O(output)
    out: dict[str, tuple[str, str]] = {}  # O(1)
    i = 0  # O(1)
    while i < len(parts) and parts[i].startswith(":"):  # O(changes) iterations
        meta = parts[i][1:].split()  # O(1) oldmode newmode oldsha newsha status
        path = parts[i + 1] if i + 1 < len(parts) else ""  # O(1)
        out[path] = ("0", "0" * 40) if meta[4].startswith("D") else (meta[1], meta[3])  # O(1)
        i += 2  # O(1)
    return out  # O(1)


def _build_moved(root: Path, base: str, newest: str, head: str) -> dict[str, Any]:  # the moved-base dict for one memo key | O(changes) + spawns
    info = {"base": base, "head": head, "checkpoint": newest, "sha": "", "files": [], "overlap": [], "error": ""}  # O(1)
    idx = Path(root) / ".superlite" / "trees" / f"base-{os.getpid()}-{threading.get_ident()}.index"  # O(1)
    try:  # O(1)
        changes = _tree_changes(root, base, newest)  # O(changes)
        info["files"] = sorted(changes)  # O(c log c)
        clean_env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}  # O(env)
        if subprocess.run(["git", "-C", str(root), "merge-base", "--is-ancestor", newest, head], capture_output=True, env=clean_env).returncode == 0:  # O(1) + spawn: HEAD already holds the checkpoints
            info["sha"] = head  # O(1)
            return info  # O(1)
        moved =set(split_z(git(root, "diff", "--name-only", "--no-renames", "-z", base, head)))  # O(f)
        info["overlap"] = sorted(moved & set(changes))  # O(f)
        stamp = git(root, "show", "-s", "--format=%ct", newest).strip()  # O(1)
        idx.parent.mkdir(parents=True, exist_ok=True)  # O(1)
        idx.unlink(missing_ok=True)  # O(1)
        env = {"GIT_INDEX_FILE": str(idx)}  # O(1)
        _git_env(root, ["read-tree", head], env)  # O(files)
        lines = "".join(f"{m} {sha}\t{p}\0" for p, (m, sha) in changes.items())  # O(changes)
        if lines:  # O(1)
            _git_env(root, ["update-index", "-z", "--index-info"], env, lines)  # O(changes)
        tree = _git_env(root, ["write-tree"], env).strip()  # O(files)
        ident = {"GIT_AUTHOR_NAME": "superlite", "GIT_AUTHOR_EMAIL": "superlite@localhost", "GIT_COMMITTER_NAME": "superlite",  # O(1)
                 "GIT_COMMITTER_EMAIL": "superlite@localhost", "GIT_AUTHOR_DATE": f"{stamp} +0000", "GIT_COMMITTER_DATE": f"{stamp} +0000"}  # O(1)
        msg = f"superlite tree base: checkpoint {newest[:7]} on HEAD {head[:7]}"  # O(1)
        info["sha"] = _git_env(root, ["commit-tree", tree, "-p", head, "--no-gpg-sign", "-m", msg], ident).strip()  # O(1)
    except (RuntimeError, OSError) as e:  # O(1)
        info.update(sha="", error=(str(e).splitlines() or ["git failed"])[0])  # O(1)
    finally:  # O(1)
        idx.unlink(missing_ok=True)  # O(1)
    return info  # O(1)


def moved_base(root: str | Path) -> dict[str, Any] | None:  # None, or the base rebuilt on a HEAD that moved off checkpoints.json's base; memoized | O(changes) + spawns
    root = Path(root).resolve()  # O(1)
    try:  # O(1)
        st = json.loads((root / STATE).read_text(encoding="utf-8"))  # O(file)
        base = st.get("base") or st.get("head") or ""  # O(1)
        newest = (st.get("entries") or [])[-1].get("sha") or ""  # O(1)
    except (OSError, ValueError, AttributeError, IndexError):  # O(1)
        return None  # O(1)
    if not base or not newest:  # O(1)
        return None  # O(1)
    try:  # O(1)
        head = git(root, "rev-parse", "--verify", "-q", "HEAD").strip()  # O(1) + spawn
    except RuntimeError:  # O(1)
        return None  # O(1)
    if not head or head == base:  # O(1)
        return None  # O(1)
    key = (str(root), base, newest, head)  # O(1)
    with _MOVED_LOCK:  # O(1) one thread builds a key, the others wait for it
        if key not in _MOVED:  # O(1)
            _MOVED[key] = _build_moved(root, base, newest, head)  # O(changes)
        return dict(_MOVED[key])  # O(1)


def base_commit(root: str | Path) -> str:  # O(checkpoints) + spawns when HEAD moved off the base, or no checkpoint
    root = Path(root)  # O(1)
    mb = moved_base(root)  # O(1) memoized
    if mb and mb["sha"]:  # O(1)
        return str(mb["sha"])  # O(1)
    if mb:  # O(1) the rebuild failed: today's behaviour, said once
        key = (str(root.resolve()), mb["base"], mb["checkpoint"], mb["head"])  # O(1)
        if key not in _WARNED:  # O(1)
            _WARNED.add(key)  # O(1)
            print(f"trees: base not rebuilt on HEAD {mb['head'][:7]}: {mb['error']}; trees use the newest checkpoint {mb['checkpoint'][:7]}", file=sys.stderr)  # O(1)
        checkpoint: str = mb["checkpoint"]  # O(1)
        return checkpoint  # O(1)
    try:  # O(1)
        entries = json.loads((root / STATE).read_text(encoding="utf-8")).get("entries") or []  # O(file)
        if entries and entries[-1].get("sha"):  # O(1)
            last: str = entries[-1]["sha"]  # O(1)
            return last  # O(1)
    except (OSError, ValueError, AttributeError):  # O(1)
        pass  # O(1)
    return git(root, "rev-parse", "HEAD").strip()  # O(1) + spawn


def tree_path(root: str | Path, task: str) -> Path:  # O(1)
    return Path(root) / TREES / task  # O(1)


def overlay_file(root: str | Path, task: str) -> Path:  # O(1)
    return Path(root) / TREES / f"{task}.overlay.json"  # O(1)


def split_z(text: str) -> list[str]:  # O(len text)
    return [p for p in text.split("\0") if p]  # O(len text)


def own_changes(root: str | Path, base: str, owns: Sequence[str]) -> tuple[list[str], list[str]]:  # O(f * o) + two spawns
    """-> (paths to copy, paths to delete): owned files that differ from base in the main tree."""
    changed = split_z(git(root, "diff", "--name-only", "--no-renames", "-z", base))  # tracked: modified or deleted | O(f)
    changed += split_z(git(root, "ls-files", "-o", "--exclude-standard", "-z"))  # untracked | O(f)
    copy: list[str] = []  # O(1)
    delete: list[str] = []  # O(1)
    for p in dict.fromkeys(changed):  # O(f) iterations
        if p.startswith(".superlite/") or not nt.owns_match(p, owns):  # O(o)
            continue  # O(1)
        (copy if (Path(root) / p).is_file() else delete).append(p)  # O(1)
    return copy, delete  # O(1)


def new_files(root: str | Path, base: str) -> set[str]:  # paths absent at base: added or untracked | O(f + r) + three spawns
    added = split_z(git(root, "diff", "--name-only", "--no-renames", "--diff-filter=A", "-z", base))  # O(f)
    untracked = split_z(git(root, "ls-files", "-o", "--exclude-standard", "-z"))  # O(f)
    if untracked:  # a checkpoint off the branch holds files the index calls untracked | O(1)
        there = set(split_z(git(root, "ls-tree", "-r", "--name-only", "-z", base)))  # O(r) + spawn
        untracked = [p for p in untracked if p not in there]  # O(f)
    return set(added + untracked)  # O(f)


def drop_references(tree: str | Path, tests: Sequence[str], owns: Sequence[str]) -> list[str]:  # unlink owned files below <test dir>/__Snapshots__ with the test stem as a folder segment; sorted paths | O(tests * files * o)
    gone = []  # O(1)
    files = [x.partition("::")[0] for x in tests]  # a File::test selector records its file | O(tests)
    recorded = {Path(x).as_posix() for x in files}  # O(tests)
    for sel, t in zip(tests, files):  # O(tests) iterations
        tp = Path(t)  # O(1)
        prefix = sel.split("::")[-1].removesuffix("()") + "." if "::" in sel else ""  # a selector drops only its test's references, <testName>.<n or name>.<ext> | O(len)
        snaps = Path(tree) / tp.parent / "__Snapshots__"  # O(1)
        for f in sorted(snaps.rglob("*")) if snaps.is_dir() else []:  # O(files) iterations
            segs = f.relative_to(snaps).parts[:-1]  # folders between __Snapshots__ and the file | O(depth)
            if tp.stem not in segs or not f.name.startswith(prefix) or not f.is_file():  # the stem must be a folder | O(depth)
                continue  # O(1)
            others = [(tp.parent / (s + tp.suffix)).as_posix() for s in segs if s != tp.stem]  # segments that may name another test file | O(depth)
            if any((Path(tree) / o).is_file() and o not in recorded for o in others):  # another test file's folder, not recorded | O(depth)
                continue  # O(1)
            rel = f.relative_to(tree).as_posix()  # O(1)
            if nt.owns_match(rel, owns):  # O(o)
                f.unlink()  # O(1)
                gone.append(rel)  # O(1)
    return sorted(set(gone))  # O(n log n)


def _oid(tree: str | Path, *args: str) -> str | None:  # the object id git prints for args in the tree, None when git fails | O(size) + spawn
    r = subprocess.run(["git", "-C", str(tree), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")  # O(size)
    return r.stdout.strip() if r.returncode == 0 else None  # O(1)


def _root_moved(root: str | Path, tree: str | Path, p: str) -> bool:  # the root file differs from the tree index; clean filters (git-lfs) applied | O(size) + spawns
    src = Path(root).resolve() / p  # absolute: git runs in the tree | O(1)
    before = _oid(tree, "rev-parse", "--verify", "-q", f":{p}")  # O(1) + spawn
    return before is None or _oid(tree, "hash-object", f"--path={p}", "--", str(src)) != before  # O(size) + spawn


def _read(path: Path) -> bytes | None:  # bytes of a file, None when it is no file | O(size)
    return path.read_bytes() if path.is_file() else None  # O(size)


def _sync_one(root: str | Path, tree: str | Path, p: str, deletions: bool) -> tuple[str | None, str]:  # -> (list name or None, message); raises OSError | O(size) + spawn
    mine, theirs = _read(Path(tree) / p), _read(Path(root) / p)  # O(size)
    moved = f"{p}: changed in the run root while the run ran"  # O(1)
    if mine is not None:  # O(1)
        if theirs == mine:  # O(size)
            return None, ""  # O(1)
        if theirs is not None and _root_moved(root, tree, p):  # O(size) + spawns
            return "not_copied", moved  # O(1)
        (Path(root) / p).parent.mkdir(parents=True, exist_ok=True)  # O(depth)
        shutil.copy2(Path(tree) / p, Path(root) / p)  # O(size)
        return "copied", p  # O(1)
    if theirs is None:  # O(1)
        return None, ""  # O(1)
    if not deletions:  # O(1)
        return "not_copied", f"{p}: kept, the run counted no test"  # O(1)
    if _root_moved(root, tree, p):  # O(size) + spawns
        return "not_copied", moved  # O(1)
    (Path(root) / p).unlink()  # O(1)
    return "removed", p  # O(1)


def sync_back(root: str | Path, tree: str | Path, owns: Sequence[str], deletions: bool = True) -> dict[str, list[str]]:  # copy a run's tree changes inside owns to the root | O(f * (o + size)) + spawns
    out: dict[str, list[str]] = {"copied": [], "removed": [], "not_copied": []}  # O(1)
    changed = split_z(git(tree, "diff", "--name-only", "--no-renames", "-z"))  # modified or deleted | O(f)
    changed += split_z(git(tree, "ls-files", "-o", "--exclude-standard", "-z"))  # untracked | O(f)
    for p in sorted(set(changed)):  # O(f log f)
        if p.split("/")[0] in (".superlite", ".build", "node_modules"):  # O(1)
            continue  # O(1)
        if not nt.owns_match(p, owns):  # O(o)
            out["not_copied"].append(f"{p}: outside the task's Owns")  # O(1)
            continue  # O(1)
        try:  # O(1)
            key, msg = _sync_one(root, tree, p, deletions)  # O(size) + spawn
        except OSError as e:  # O(1)
            key, msg = "not_copied", f"{p}: {e}"  # O(1)
        if key:  # O(1)
            out[key].append(msg)  # O(1)
    return out  # O(1)


@contextlib.contextmanager
def lock(root: str | Path, task: str, wait: float = 300.0, stale: float = 600.0) -> Generator[None]:  # one prepare per task at a time | O(wait / 0.05)
    path = Path(root) / TREES / f"{task}.lock"  # O(1)
    path.parent.mkdir(parents=True, exist_ok=True)  # O(1)
    t0 = time.monotonic()  # O(1)
    while True:  # O(wait / 0.05) iterations
        try:  # O(1)
            os.close(os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY))  # O(1)
            break  # O(1)
        except FileExistsError:  # O(1)
            try:  # O(1)
                if time.time() - path.stat().st_mtime > stale:  # a crashed holder | O(1)
                    path.unlink(missing_ok=True)  # O(1)
                    continue  # O(1)
            except OSError:  # O(1)
                continue  # O(1)
            if time.monotonic() - t0 > wait:  # O(1)
                raise RuntimeError(f"tree lock for {task} busy") from None  # O(1)
            time.sleep(0.05)  # O(1)
    try:  # O(1)
        yield  # O(1)
    finally:  # O(1)
        path.unlink(missing_ok=True)  # O(1)


def _stage_git(tree: str | Path, args: list[str], paths: Sequence[str]) -> str:  # one git call with NUL pathspecs on stdin; "" or one stderr line | O(paths) + spawn
    try:  # O(1)
        p = subprocess.Popen(["git", "-C", str(tree), "--literal-pathspecs", *args, "--pathspec-from-file=-", "--pathspec-file-nul"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", start_new_session=True)  # own process group | O(1)
    except OSError as e:  # O(1)
        return str(e).strip()[:200]  # O(1)
    try:  # O(1)
        _, stderr = p.communicate(input="\0".join(paths) + "\0", timeout=STAGE_TIMEOUT)  # O(paths)
    except subprocess.TimeoutExpired:  # O(1) a hanging clean filter
        try:  # O(1)
            os.killpg(p.pid, 9)  # the whole group: git and its filter | O(1)
        except (OSError, AttributeError):  # no killpg on Windows | O(1)
            p.kill()  # O(1)
        try:  # O(1)
            p.communicate(timeout=5)  # reap | O(1)
        except subprocess.TimeoutExpired:  # a filter child still holds the pipes | O(1)
            for f in (p.stdin, p.stdout, p.stderr):  # O(1)
                try:  # O(1)
                    if f:  # O(1)
                        f.close()  # O(1)
                except (OSError, ValueError):  # O(1)
                    pass  # O(1)
            try:  # O(1)
                p.wait(timeout=5)  # O(1)
            except subprocess.TimeoutExpired:  # O(1)
                pass  # O(1)
        msg = f"git {args[0]} timed out after {STAGE_TIMEOUT} s"  # O(1)
        try:  # O(1)
            lk = subprocess.run(["git", "-C", str(tree), "rev-parse", "--git-path", "index.lock"], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout.strip()  # O(1) + spawn
            lp = Path(lk) if lk else None  # O(1)
            if lp is not None and not lp.is_absolute():  # O(1)
                lp = Path(tree) / lp  # O(1)
            if lp is not None and lp.exists():  # O(1)
                lp.unlink()  # O(1)
                msg += f"; removed {lp}"  # O(1)
        except OSError:  # O(1)
            pass  # O(1)
        return msg  # O(1)
    if p.returncode:  # O(1)
        return " ".join((stderr.strip() or f"git exit {p.returncode}").split())[:200]  # O(len stderr)
    return ""  # O(1)


def stage(tree: str | Path, copy: Sequence[str], delete: Sequence[str]) -> str:  # stage the overlay in the tree's index; "" or one error line; never raises | O(paths) + two spawns
    for args, paths in ((["add", "-A", "-f"], copy), (["rm", "-q", "--cached", "--ignore-unmatch"], delete)):  # O(2)
        if paths:  # O(1)
            err = _stage_git(tree, args, paths)  # O(paths)
            if err:  # O(1)
                return err  # O(1)
    return ""  # O(1)


def prepare(root: str | Path, task: str, owns: Sequence[str]) -> Path:  # O(f * o) + git checkout of the tree
    root = Path(root).resolve()  # absolute: git -C and the tree path must agree | O(1)
    with lock(root, task):  # O(1)
        return _prepare(root, task, owns)  # O(f * o)


def prepare_at(root: str | Path, key: str, rev: str) -> Path:  # a detached tree at rev with no overlay; its path | O(files) + git checkout
    root = Path(root).resolve()  # O(1)
    with lock(root, key):  # O(1)
        tree = tree_path(root, key)  # O(1)
        tree.parent.mkdir(parents=True, exist_ok=True)  # O(1)
        if (tree / ".git").exists():  # O(1) reuse: keeps untracked build output
            git(tree, "checkout", "--force", "--detach", rev)  # O(changed files)
        else:  # O(1)
            git(root, "worktree", "prune")  # O(T)
            git(root, "worktree", "add", "--force", "--detach", str(tree), rev)  # O(files)
        return tree  # O(1)


def _prepare(root: Path, task: str, owns: Sequence[str]) -> Path:  # O(f * o) + git checkout of the tree
    tree = tree_path(root, task)  # O(1)
    base = base_commit(root)  # O(1) + spawn
    tree.parent.mkdir(parents=True, exist_ok=True)  # O(1)
    if (tree / ".git").exists():  # O(1) reuse: keeps untracked build output
        git(tree, "checkout", "--force", "--detach", base)  # O(changed files)
    else:  # O(1)
        git(root, "worktree", "prune")  # drop a registration whose directory vanished | O(T)
        git(root, "worktree", "add", "--force", "--detach", str(tree), base)  # O(files)
    ov = overlay_file(root, task)  # O(1)
    try:  # O(1)
        old = json.loads(ov.read_text(encoding="utf-8"))  # O(overlay)
    except (OSError, ValueError):  # O(1)
        old = []  # O(1)
    tracked = set(split_z(git(tree, "ls-files", "-z")))  # O(files)
    for p in old:  # O(overlay) iterations: untracked-at-base files overlaid last time
        if p not in tracked:  # O(1)
            (tree / p).unlink(missing_ok=True)  # O(1)
    copy, delete = own_changes(root, base, owns)  # O(f * o)
    for p in delete:  # O(f)
        (tree / p).unlink(missing_ok=True)  # O(1)
    for p in copy:  # O(f)
        dst = tree / p  # O(1)
        dst.parent.mkdir(parents=True, exist_ok=True)  # O(1)
        shutil.copy2(root / p, dst)  # O(file size)
    mb = moved_base(root)  # O(1) memoized
    if mb and mb["sha"]:  # O(1)
        note = f"trees: {task} tree on HEAD {mb['head'][:7]} plus the run's checkpoints (the run moved off its base {mb['base'][:7]})"  # O(1)
        if mb["overlap"]:  # O(1)
            shown = ", ".join(mb["overlap"][:8]) + (" ..." if len(mb["overlap"]) > 8 else "")  # O(1)
            note += f"; checkpointed files the move also changed keep the checkpoint's version: {shown} (re-checkpoint their tasks with sl commit_task)"  # O(1)
        print(note, file=sys.stderr)  # O(1)
    err = stage(tree, copy, delete)  # O(f) + spawns
    if err:  # O(1)
        print(f"trees: {task} tree index not updated: {err}; git-index checks in the tree see the base", file=sys.stderr)  # O(1)
    ov.write_text(json.dumps(copy + delete) + "\n", encoding="utf-8")  # O(f)
    return tree  # O(1)


def clean(root: str | Path) -> int:  # O(T) + spawns
    root = Path(root)  # O(1)
    base = root / TREES  # O(1)
    n = 0  # O(1)
    if base.is_dir():  # O(1)
        for d in sorted(base.iterdir()):  # O(T) iterations
            if d.is_dir():  # O(1)
                try:  # O(1)
                    git(root, "worktree", "remove", "--force", str(d))  # O(tree size)
                except RuntimeError:  # O(1)
                    shutil.rmtree(d, ignore_errors=True)  # O(tree size)
                n += 1  # O(1)
            else:  # O(1)
                d.unlink(missing_ok=True)  # O(1) overlay lists
    try:  # O(1)
        git(root, "worktree", "prune")  # O(T)
    except RuntimeError:  # O(1)
        pass  # O(1)
    return n  # O(1)


def derived_data_path(tree: str | Path) -> Path:  # O(1)
    return Path(tree) / ".build" / "DerivedData"  # O(1)


def _pid_alive(pid: int) -> bool:  # O(1)
    try:  # O(1)
        os.kill(pid, 0)  # O(1)
    except ProcessLookupError:  # O(1)
        return False  # O(1)
    except OSError:  # O(1) PermissionError: the process exists
        return True  # O(1)
    return True  # O(1)


@contextlib.contextmanager
def busy(root: str | Path, key: str) -> Generator[None]:  # marks the tree in use by this process | O(1)
    marker = Path(root) / TREES / f"{key}.busy.{os.getpid()}"  # O(1)
    marker.parent.mkdir(parents=True, exist_ok=True)  # O(1)
    marker.write_text("", encoding="utf-8")  # O(1)
    try:  # O(1)
        yield  # O(1)
    finally:  # O(1)
        marker.unlink(missing_ok=True)  # O(1)


def is_busy(root: str | Path, key: str) -> bool:  # a marker of a dead pid is removed | O(markers of key)
    found = False  # O(1)
    for m in (Path(root) / TREES).glob(f"{key}.busy.*"):  # O(markers) iterations
        tail = m.name.rsplit(".", 1)[-1]  # O(1)
        if tail.isdigit() and _pid_alive(int(tail)):  # O(1)
            found = True  # O(1)
        else:  # O(1)
            m.unlink(missing_ok=True)  # O(1)
    return found  # O(1)


def drop(root: str | Path, key: str) -> bool:  # remove one tree and its overlay list; True when a tree was removed | O(tree size)
    if not isinstance(key, str) or not KEY.fullmatch(key):  # O(len key)
        return False  # O(1)
    root = Path(root)  # O(1)
    tree = tree_path(root, key)  # O(1)
    overlay_file(root, key).unlink(missing_ok=True)  # O(1)
    if not tree.is_dir():  # O(1)
        return False  # O(1)
    try:  # O(1)
        git(root, "worktree", "remove", "--force", str(tree))  # O(tree size)
    except RuntimeError:  # O(1)
        shutil.rmtree(tree, ignore_errors=True)  # O(tree size)
    try:  # O(1)
        git(root, "worktree", "prune")  # O(T)
    except RuntimeError:  # O(1)
        pass  # O(1)
    return not tree.exists()  # O(1)


def reap(root: str | Path, committed: Iterable[str], stopped: Iterable[str], keep: Iterable[str] = frozenset()) -> list[str]:  # drop unneeded, idle trees; never raises | O(T) + drops
    dropped = []  # O(1)
    try:  # O(1)
        keys = sorted(d.name for d in (Path(root) / TREES).iterdir() if d.is_dir())  # O(T log T)
    except OSError:  # O(1)
        return dropped  # O(1)
    for key in keys:  # O(T) iterations
        needed = key in committed or (key.startswith("worker-") and key[len("worker-"):] in stopped)  # O(1)
        if not needed or key in keep:  # O(1)
            continue  # O(1)
        try:  # O(1)
            if not is_busy(root, key) and drop(root, key):  # O(tree size)
                dropped.append(key)  # O(1)
        except Exception:  # noqa: BLE001  # O(1) reaping is best effort
            continue  # O(1)
    return dropped  # O(1)


def clean_idle(root: str | Path) -> list[str]:  # drop every tree nothing runs in; the dropped keys; never raises | O(T) + drops
    dropped = []  # O(1)
    try:  # O(1)
        keys = sorted(d.name for d in (Path(root) / TREES).iterdir() if d.is_dir())  # O(T log T)
    except OSError:  # O(1)
        return dropped  # O(1)
    for key in keys:  # O(T) iterations
        try:  # O(1)
            if not is_busy(root, key) and drop(root, key):  # O(tree size)
                dropped.append(key)  # O(1)
        except Exception:  # noqa: BLE001  # O(1) cleanup is best effort
            continue  # O(1)
    return dropped  # O(1)


def scratch_home(home: str | Path | None = None) -> Path:  # O(1)
    if home is not None:  # O(1)
        return Path(home)  # O(1)
    env = os.environ.get("SUPERLITE_SCRATCH_HOME")  # O(1)
    if env:  # O(1)
        return Path(env)  # O(1)
    return Path(os.environ.get("CLAUDE_CODE_TMPDIR") or "/tmp") / f"claude-{os.getuid()}"  # O(1)


def _slug(path: str | Path) -> str:  # O(len path)
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))  # O(len path)


def _is_build_folder(d: Path) -> bool:  # a real directory that holds Xcode build output | O(1)
    if d.is_symlink() or not d.is_dir():  # O(1)
        return False  # O(1)
    if (d / "ModuleCache.noindex").is_dir():  # O(1)
        return True  # O(1)
    return (d / "Build").is_dir() and ((d / "Logs").is_dir() or (d / "info.plist").is_file())  # O(1)


def _sweep_below(folder: Path, depth: int) -> tuple[int, int]:  # remove build folders at most depth levels below folder -> (folders, bytes) | O(entries + files)
    n = freed = 0  # O(1)
    try:  # O(1)
        entries = sorted(folder.iterdir())  # O(entries)
    except OSError:  # O(1)
        return 0, 0  # O(1)
    for e in entries:  # O(entries) iterations
        try:  # O(1)
            if e.is_symlink() or not e.is_dir():  # O(1)
                continue  # O(1)
            if _is_build_folder(e):  # O(1)
                size = _size(e)  # O(files)
                shutil.rmtree(e, ignore_errors=True)  # O(files)
                if not e.exists():  # O(1)
                    n += 1  # O(1)
                    freed += size  # O(1)
            elif depth > 1:  # O(1)
                a, b = _sweep_below(e, depth - 1)  # O(entries + files)
                n += a  # O(1)
                freed += b  # O(1)
        except OSError:  # O(1)
            continue  # O(1)
    return n, freed  # O(1)


def sweep_scratch_builds(worktree: str | Path, home: str | Path | None = None) -> tuple[int, int]:  # Xcode build folders in the worktree's session scratchpads -> (folders, bytes) | O(entries + files)
    n = freed = 0  # O(1)
    try:  # O(1)
        base = scratch_home(home)  # O(1)
        paths = list(dict.fromkeys([Path(worktree).absolute(), Path(worktree).resolve()]))  # O(len path)
        for p in paths:  # O(1) iterations
            slug = base / _slug(p)  # O(len path)
            for sess in sorted(slug.glob("*/scratchpad")):  # O(sessions)
                if sess.is_symlink():  # O(1)
                    continue  # O(1)
                a, b = _sweep_below(sess, 3)  # O(entries + files)
                n += a  # O(1)
                freed += b  # O(1)
    except Exception:  # noqa: BLE001  # O(1) cleanup is best effort
        return n, freed  # O(1)
    return n, freed  # O(1)


def stopped_workers(sd: str | Path) -> set[str]:  # ids of workers whose state is stopped | O(workers)
    try:  # O(1)
        workers = json.loads((Path(sd) / "fleet.json").read_text(encoding="utf-8")).get("workers") or {}  # O(file)
        return {w for w, v in workers.items() if isinstance(v, dict) and v.get("state") == "stopped"}  # O(workers)
    except (OSError, ValueError, AttributeError):  # O(1)
        return set()  # O(1)


def derived_data_home(home: str | Path | None = None) -> Path:  # O(1)
    if home is not None:  # O(1)
        return Path(home)  # O(1)
    return Path(os.environ.get("SUPERLITE_DERIVED_DATA_HOME") or "~/Library/Developer/Xcode/DerivedData").expanduser()  # O(1)


def _size(path: Path) -> int:  # bytes of every file below path | O(files)
    total = 0  # O(1)
    for dp, _dn, fns in os.walk(path):  # O(dirs) iterations
        for fn in fns:  # O(files) iterations
            try:  # O(1)
                total += os.lstat(os.path.join(dp, fn)).st_size  # O(1)
            except OSError:  # O(1)
                pass  # O(1)
    return total  # O(1)


TRASH = ".superlite-trash"  # O(1) suffix of a DerivedData folder renamed for removal


def _orphan_tree(workspace: str) -> Path | None:  # the tree folder a path inside .superlite/trees/<key> or .superlite/mutate/<name> belongs to, else None | O(len path)
    parts = Path(workspace).parts  # O(len path)
    for i in range(len(parts) - 2):  # O(len path) iterations
        if parts[i] == ".superlite" and parts[i + 1] in ("trees", "mutate"):  # O(1) a mutation tree builds there too (#1326)
            return Path(*parts[:i + 3])  # O(1)
    return None  # O(1)


def _orphaned_derived_data(base: Path) -> Iterator[tuple[Path, bool]]:  # yield (folder, is_trash) for each DerivedData folder a sweep removes: a leftover trash folder or one of a tree that is gone | O(folders)
    try:  # O(1)
        entries = sorted(base.iterdir())  # O(folders)
    except OSError:  # O(1)
        return  # O(1)
    for d in entries:  # O(folders) iterations
        if d.name == "ModuleCache.noindex" or d.is_symlink() or not d.is_dir():  # O(1)
            continue  # O(1)
        if d.name.endswith(TRASH):  # O(1) a folder a sweep renamed and did not finish removing goes as it is
            yield d, True  # O(1)
            continue  # O(1)
        try:  # O(1)
            with open(d / "info.plist", "rb") as fh:  # O(1)
                ws = plistlib.load(fh).get("WorkspacePath")  # O(file)
        except (OSError, ValueError, plistlib.InvalidFileException):  # O(1)
            continue  # O(1)
        tree = _orphan_tree(ws) if isinstance(ws, str) else None  # O(len path)
        if tree is not None and not tree.exists():  # O(1)
            yield d, False  # O(1)


def sweep_derived_data(home: str | Path | None = None) -> tuple[int, int]:  # remove DerivedData folders of trees that are gone -> (folders, bytes) | O(folders + files)
    base = derived_data_home(home)  # O(1)
    n = freed = 0  # O(1)
    for d, is_trash in _orphaned_derived_data(base):  # O(folders) iterations
        doomed = d  # O(1)
        if not is_trash:  # O(1)
            doomed = d.with_name(d.name + TRASH)  # O(1)
            try:  # the rename is atomic: a tree made again at this path builds in a new folder, and a removal cut short stays sweepable (#1326) | O(1)
                if doomed.exists():  # O(1)
                    shutil.rmtree(doomed, ignore_errors=True)  # O(files)
                d.rename(doomed)  # O(1)
            except OSError:  # O(1)
                continue  # O(1)
        size = _size(doomed)  # O(files)
        shutil.rmtree(doomed, ignore_errors=True)  # O(files)
        if not doomed.exists():  # O(1)
            n += 1  # O(1)
            freed += size  # O(1)
    return n, freed  # O(1)


def _newest_mtime(path: Path) -> float:  # newest mtime of path and everything below it | O(files)
    newest = os.lstat(path).st_mtime  # O(1)
    for dp, dn, fns in os.walk(path):  # O(dirs) iterations
        for name in dn + fns:  # O(entries) iterations
            try:  # O(1)
                newest = max(newest, os.lstat(os.path.join(dp, name)).st_mtime)  # O(1)
            except OSError:  # O(1)
                pass  # O(1)
    return newest  # O(1)


def prune_module_cache(hours: float, home: str | Path | None = None) -> tuple[int, int]:  # remove ModuleCache.noindex entries untouched for hours -> (entries, bytes) | O(files)
    mc = derived_data_home(home) / "ModuleCache.noindex"  # O(1)
    n = freed = 0  # O(1)
    try:  # O(1)
        entries = sorted(mc.iterdir())  # O(entries)
    except OSError:  # O(1)
        return 0, 0  # O(1)
    cutoff = time.time() - hours * 3600  # O(1)
    for e in entries:  # O(entries) iterations
        try:  # O(1)
            if _newest_mtime(e) >= cutoff:  # O(files)
                continue  # O(1)
            size = _size(e) if e.is_dir() and not e.is_symlink() else e.lstat().st_size  # O(files)
            if e.is_dir() and not e.is_symlink():  # O(1)
                shutil.rmtree(e, ignore_errors=True)  # O(files)
            else:  # O(1)
                e.unlink(missing_ok=True)  # O(1)
        except OSError:  # O(1)
            continue  # O(1)
        if not e.exists():  # O(1)
            n += 1  # O(1)
            freed += size  # O(1)
    return n, freed  # O(1)


PRUNE_STAMP = ".superlite-module-cache-walk"  # O(1) in the DerivedData home; its mtime is the last automatic walk, its lock the running one
PRUNE_EVERY = 600  # O(1) seconds between two automatic walks of the module cache in one DerivedData home, across processes
JUST_WALKED = 60  # O(1) seconds after a walk in which even a forced turn does not walk again
NO_GAIN_STAMP = ".superlite-module-cache-no-gain"  # O(1) in the DerivedData home; an eviction that freed no disk space
NO_GAIN_PAUSE = 3600  # O(1) seconds without eviction after one that freed no disk space


def _fresh(path: Path, seconds: float) -> bool:  # the file was written within the last seconds; a time in the future does not count | O(1)
    try:  # O(1)
        age = time.time() - path.stat().st_mtime  # O(1)
    except OSError:  # O(1)
        return False  # O(1)
    return 0 <= age < seconds  # O(1)


def _stamp(path: Path) -> None:  # set the file's mtime to now; best effort | O(1)
    try:  # O(1)
        os.utime(path)  # O(1)
    except OSError:  # O(1)
        pass  # O(1)


@contextlib.contextmanager  # O(1)
def module_cache_turn(home: str | Path | None = None, every: float = PRUNE_EVERY, force: bool = False) -> Generator[bool]:  # yields True to the one process that may walk the module cache now; force waits for a running walk and ignores the interval | O(1)
    base = derived_data_home(home)  # O(1)
    stamp = base / PRUNE_STAMP  # O(1)
    if not force and _fresh(stamp, every):  # O(1)
        yield False  # O(1)
        return  # O(1)
    if not base.is_dir():  # O(1) nothing to lock and never created here: the walk finds nothing
        yield True  # O(1)
        return  # O(1)
    fh = None  # O(1)
    existed = stamp.exists()  # O(1) opening it below creates it with the time of now
    try:  # O(1)
        import fcntl  # O(1) lazy
        fh = open(stamp, "a")  # O(1)
        fcntl.flock(fh, fcntl.LOCK_EX if force else fcntl.LOCK_EX | fcntl.LOCK_NB)  # O(1); force: O(the running walk)
    except (OSError, ImportError):  # O(1)
        busy = fh is not None  # O(1) the lock is held: another process walks now
        if fh is not None:  # O(1)
            fh.close()  # O(1)
        yield not busy  # O(1) an unwritable home or no flock: every run walks, as before
        return  # O(1)
    try:  # O(1)
        if existed and _fresh(stamp, JUST_WALKED if force else every):  # O(1) a walk ended between the first look and the lock, or while this run waited for it
            yield False  # O(1)
            return  # O(1)
        _stamp(stamp)  # O(1)
        yield True  # O(the walk)
        _stamp(stamp)  # O(1) the interval counts from the end of a long walk
    finally:  # O(1)
        fh.close()  # O(1)


def relieve_module_cache(keep_hours: float, home: str | Path | None = None) -> tuple[int, int]:  # evict toward the warn level of the volume the cache is on; pauses after an eviction that freed no space -> (entries, bytes) | O(files)
    base = derived_data_home(home)  # O(1)
    need = disk_shortfall(base)  # O(1) another volume's shortfall is not this cache's to relieve
    if need <= 0 or _fresh(base / NO_GAIN_STAMP, NO_GAIN_PAUSE):  # O(1)
        return 0, 0  # O(1)
    try:  # O(1)
        before = shutil.disk_usage(base).free  # O(1)
    except OSError:  # O(1)
        return 0, 0  # O(1)
    n, freed = evict_module_cache(need, keep_hours, home)  # O(files)
    try:  # O(1)
        if freed >= GIB and shutil.disk_usage(base).free - before < freed / 2:  # O(1) snapshots or other writers hold the space
            (base / NO_GAIN_STAMP).touch()  # O(1)
    except OSError:  # O(1)
        pass  # O(1)
    return n, freed  # O(1)


def evict_module_cache(need: int, keep_hours: float, home: str | Path | None = None) -> tuple[int, int]:  # remove the least recently written entries until need bytes are freed, never one written in the last keep_hours -> (entries, bytes) | O(files + entries log entries)
    mc = derived_data_home(home) / "ModuleCache.noindex"  # O(1)
    n = freed = 0  # O(1)
    if need <= 0:  # O(1)
        return 0, 0  # O(1)
    try:  # O(1)
        entries = sorted(mc.iterdir())  # O(entries)
    except OSError:  # O(1)
        return 0, 0  # O(1)
    cutoff = time.time() - keep_hours * 3600  # O(1)
    aged = []  # O(1)
    for e in entries:  # O(entries) iterations
        try:  # O(1)
            newest = _newest_mtime(e)  # O(files)
        except OSError:  # O(1)
            continue  # O(1)
        if newest < cutoff:  # O(1)
            aged.append((newest, e.name, e))  # O(1)
    for _newest, _name, e in sorted(aged):  # O(entries log entries), oldest first
        if freed >= need:  # O(1)
            break  # O(1)
        try:  # O(1)
            size = _size(e) if e.is_dir() and not e.is_symlink() else e.lstat().st_size  # O(files)
            if e.is_dir() and not e.is_symlink():  # O(1)
                shutil.rmtree(e, ignore_errors=True)  # O(files)
            else:  # O(1)
                e.unlink(missing_ok=True)  # O(1)
        except OSError:  # O(1)
            continue  # O(1)
        if not e.exists():  # O(1)
            n += 1  # O(1)
            freed += size  # O(1)
    return n, freed  # O(1)


def free_gb(path: str | Path) -> float:  # O(1)
    return shutil.disk_usage(path).free / GIB  # O(1)


def _env_gb(name: str, default: float) -> float:  # O(1)
    try:  # O(1)
        return float(os.environ.get(name, default))  # O(1)
    except ValueError:  # O(1)
        return float(default)  # O(1)


DEFAULT_FLOOR_GB = 20.0  # O(1)
_PIN_NOTED = False  # O(1) the ignored-floor line prints once per process


def floor_of(env: Mapping[str, str]) -> float:  # the disk floor an env holds, 20 when unset or unparsable | O(1)
    try:  # O(1)
        v = float(env.get("SUPERLITE_DISK_FLOOR_GB", DEFAULT_FLOOR_GB))  # O(1)
    except ValueError:  # O(1)
        return DEFAULT_FLOOR_GB  # O(1)
    return DEFAULT_FLOOR_GB if math.isnan(v) else v  # O(1) nan compares false with everything: it would switch the gate and the pin off


def remeasure_s() -> float:  # seconds between the low reading and the second one | O(1)
    try:  # O(1)
        v = float(os.environ.get("SUPERLITE_DISK_REMEASURE_S", 5.0))  # O(1)
    except ValueError:  # O(1)
        return 5.0  # O(1)
    return v if math.isfinite(v) and v >= 0 else 5.0  # O(1) sleep(inf) raises


def disk_levels() -> tuple[float, float]:  # -> (floor GB, warn GB); a floor below SUPERLITE_DISK_FLOOR_MIN_GB is lifted to it | O(1)
    floor = floor_of(os.environ)  # O(1)
    global _PIN_NOTED  # O(1)
    try:  # O(1)
        pin = float(os.environ["SUPERLITE_DISK_FLOOR_MIN_GB"])  # O(1)
    except (KeyError, ValueError):  # O(1)
        pin = None  # O(1)
    if pin is not None and "SUPERLITE_DISK_FLOOR_GB" not in os.environ:  # O(1) nothing was set here: the pin is main's floor, higher or lower than the default
        floor = pin  # O(1)
    if pin is not None and floor < pin:  # O(1)
        if not _PIN_NOTED:  # O(1)
            _PIN_NOTED = True  # O(1)
            print(f"disk: SUPERLITE_DISK_FLOOR_GB={os.environ.get('SUPERLITE_DISK_FLOOR_GB')} ignored: this fleet session keeps the {pin:g} GB floor it started with; pass a gate by fixing its cause or asking main (#1374)", file=sys.stderr)  # O(1)
        floor = pin  # O(1)
    return floor, _env_gb("SUPERLITE_DISK_WARN_GB", 50)  # O(1)


def cleanable(root: str | Path) -> int:  # idle trees plus orphaned DerivedData folders sl trees clean would remove; removes nothing | O(trees + folders)
    n = 0  # O(1)
    try:  # O(1)
        keys = [d.name for d in (Path(root) / TREES).iterdir() if d.is_dir()]  # O(T)
    except OSError:  # O(1)
        keys = []  # O(1)
    n += sum(1 for k in keys if not is_busy(root, k))  # O(T)
    return n + sum(1 for _ in _orphaned_derived_data(derived_data_home()))  # O(folders)


def disk_shortfall(path: str | Path) -> int:  # bytes missing to the warn level, 0 at or above it | O(1)
    _floor, warn = disk_levels()  # O(1)
    try:  # O(1)
        free = free_gb(Path(path).resolve())  # O(len path)
    except OSError:  # O(1)
        return 0  # O(1)
    return max(0, int((warn - free) * GIB)) if warn > 0 else 0  # O(1)


def disk_gate(path: str | Path) -> tuple[str, str]:  # -> ("ok" | "warn" | "refuse", one line) | O(1)
    floor, warn = disk_levels()  # O(1)
    shown = Path(path).resolve()  # O(len path)
    try:  # O(1)
        free = free_gb(shown)  # O(1)
    except OSError:  # O(1)
        return "ok", ""  # O(1)
    if floor > 0 and free < floor:  # O(1) a transient dip passes: read once more after a pause
        time.sleep(remeasure_s())  # O(1)
        try:  # O(1)
            free = max(free, free_gb(shown))  # O(1)
        except OSError:  # O(1)
            pass  # O(1)
    if floor > 0 and free < floor:  # O(1)
        if cleanable(path) == 0:  # O(T + folders)
            return "refuse", f"disk: {free:.1f} GB free on {shown}, below the {floor:g} GB floor; sl trees clean has nothing to remove here (no idle trees, no orphaned Xcode DerivedData): free space outside superlite, then rerun"  # O(1)
        return "refuse", f"disk: {free:.1f} GB free on {shown}, below the {floor:g} GB floor; run sl trees clean (trees, orphaned Xcode DerivedData) and free space, then rerun"  # O(1)
    if warn > 0 and free < warn:  # O(1)
        return "warn", f"disk: WARNING: {free:.1f} GB free on {shown}, below {warn:g} GB; run sl trees clean soon"  # O(1)
    return "ok", ""  # O(1)


SIMULATORS = Path(".superlite") / "simulators.txt"  # O(1)
UDID = re.compile(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}")  # O(1)
SIMCTL_TIMEOUT = 60  # O(1) seconds per simctl call


def listed_simulators(worktree: str | Path) -> list[str]:  # -> entries in order, deduplicated | O(lines)
    try:  # O(1)
        text = (Path(worktree) / SIMULATORS).read_text(encoding="utf-8")  # O(size)
    except (OSError, UnicodeDecodeError):  # O(1)
        return []  # O(1)
    out = []  # O(1)
    for raw in text.splitlines():  # O(lines)
        line = raw.strip()  # O(len line)
        if not line or line.startswith(("#", "-")) or any(ord(c) < 32 or ord(c) == 127 for c in line):  # O(len line)
            continue  # O(1)
        first = line.split()[0]  # O(len line)
        entry = first.upper() if UDID.fullmatch(first) else line  # O(1)
        if entry not in out:  # O(entries)
            out.append(entry)  # O(1)
    return out  # O(1)


def simctl_argv() -> list[str]:  # O(len env)
    raw = os.environ.get("SUPERLITE_SIMCTL", "")  # O(1)
    return shlex.split(raw) if raw.strip() else ["xcrun", "simctl"]  # O(len raw)


def _last_line(text: str) -> str:  # O(len text)
    lines = [x.strip() for x in (text or "").splitlines() if x.strip()]  # O(len text)
    return (lines[-1] if lines else "")[:120]  # O(1)


def simulator_devices() -> dict[str, str]:  # -> {UDID: name}; raises RuntimeError(one-line reason) | O(devices)
    try:  # O(1)
        r = subprocess.run(simctl_argv() + ["list", "devices", "-j"], capture_output=True, text=True, timeout=SIMCTL_TIMEOUT)  # O(simctl)
    except OSError as e:  # O(1)
        raise RuntimeError(f"simctl not runnable: {e}")  # O(1)
    except subprocess.TimeoutExpired:  # O(1)
        raise RuntimeError(f"simctl list timed out after {SIMCTL_TIMEOUT} s")  # O(1)
    if r.returncode != 0:  # O(1)
        raise RuntimeError(f"simctl list exit {r.returncode}: {_last_line(r.stdout + chr(10) + r.stderr)}")  # O(len output)
    try:  # O(1)
        groups = json.loads(r.stdout)["devices"].values()  # O(len output)
        return {str(d["udid"]).upper(): str(d.get("name", "")) for g in groups for d in g}  # O(devices)
    except (ValueError, KeyError, TypeError, AttributeError):  # O(1)
        raise RuntimeError("simctl list gave no device JSON")  # O(1)


def _matches(entry: str, devices: Mapping[str, str]) -> list[str]:  # -> UDIDs of the devices an entry names | O(devices)
    if UDID.fullmatch(entry) and entry.upper() in devices:  # O(1)
        return [entry.upper()]  # O(1)
    if UDID.fullmatch(entry):  # O(1)
        return []  # O(1)
    return [u for u, n in devices.items() if n == entry]  # O(devices)


def remove_simulators(worktree: str | Path) -> tuple[list[str], list[str], list[dict[str, str]]]:  # -> (removed, already gone, [{"sim", "why"}]); never raises | O(entries x devices)
    entries = listed_simulators(worktree)  # O(file)
    if not entries:  # O(1)
        return [], [], []  # O(1)
    try:  # O(1)
        devices = simulator_devices()  # O(simctl)
    except RuntimeError as e:  # O(1)
        return [], [], [{"sim": x, "why": str(e)} for x in entries]  # O(entries)
    removed: list[str] = []  # O(1)
    gone: list[str] = []  # O(1)
    owed: list[dict[str, str]] = []  # O(1)
    for entry in entries:  # O(entries)
        found = _matches(entry, devices)  # O(devices)
        if not found:  # O(1)
            gone.append(entry)  # O(1)
            continue  # O(1)
        if len(found) > 1:  # O(1)
            owed.append({"sim": entry, "why": f"{len(found)} simulators share this name; list its UDID"})  # O(1)
            continue  # O(1)
        udid = found[0]  # O(1)
        try:  # O(1)
            subprocess.run(simctl_argv() + ["shutdown", udid], capture_output=True, text=True, timeout=SIMCTL_TIMEOUT)  # O(simctl)
        except (OSError, subprocess.SubprocessError):  # O(1)
            pass  # O(1) shutdown result is ignored
        try:  # O(1)
            r = subprocess.run(simctl_argv() + ["delete", udid], capture_output=True, text=True, timeout=SIMCTL_TIMEOUT)  # O(simctl)
        except OSError as e:  # O(1)
            owed.append({"sim": entry, "why": f"simctl not runnable: {e}"})  # O(1)
            continue  # O(1)
        except subprocess.SubprocessError:  # O(1)
            owed.append({"sim": entry, "why": f"delete timed out after {SIMCTL_TIMEOUT} s"})  # O(1)
            continue  # O(1)
        if r.returncode == 0:  # O(1)
            removed.append(entry)  # O(1)
        else:  # O(1)
            owed.append({"sim": entry, "why": f"delete failed: {_last_line(r.stderr + chr(10) + r.stdout)}"})  # O(len output)
    return removed, gone, owed  # O(1)


def present_simulators(sims: Sequence[str]) -> list[str] | None:  # -> the entries a device still matches, or None when the list fails | O(entries x devices)
    try:  # O(1)
        devices = simulator_devices()  # O(simctl)
    except RuntimeError:  # O(1)
        return None  # O(1)
    return [s for s in sims if _matches(s, devices)]  # O(entries x devices)


def _tree_count(root: str | Path) -> int:  # task trees (folders holding .git) under .superlite/trees | O(T)
    base = Path(root) / TREES  # O(1)
    return sum(1 for d in base.iterdir() if (d / ".git").exists()) if base.is_dir() else 0  # O(T)


def _some(paths: Sequence[str]) -> str:  # the first 8 paths, comma-separated, " ..." when more | O(1)
    return ", ".join(paths[:8]) + (" ..." if len(paths) > 8 else "")  # O(1)


def _report(root: Path) -> int:  # print what the moved base means for the trees; the exit code | O(changes) + spawns
    try:  # O(1)
        head = git(root, "rev-parse", "--verify", "-q", "HEAD").strip()  # O(1) + spawn
    except RuntimeError:  # O(1)
        print("trees refresh: no HEAD to move", file=sys.stderr)  # O(1)
        return 2  # O(1)
    try:  # O(1)
        entries = json.loads((root / STATE).read_text(encoding="utf-8")).get("entries") or []  # O(file)
    except (OSError, ValueError, AttributeError):  # O(1)
        entries = []  # O(1)
    if not entries:  # O(1)
        print(f"trees refresh: no checkpoints; trees follow HEAD {head[:7]}")  # O(1)
        return 0  # O(1)
    mb = moved_base(root)  # O(changes)
    if mb is None:  # O(1)
        print(f"trees refresh: HEAD {head[:7]} is the run's base; trees are current")  # O(1)
        return 0  # O(1)
    if not mb["sha"]:  # O(1)
        print(f"trees refresh: base not rebuilt on HEAD {head[:7]}: {mb['error']}", file=sys.stderr)  # O(1)
        return 3  # O(1)
    print(f"trees refresh: base {mb['base'][:7]} -> HEAD {head[:7]}; {_tree_count(root)} task trees rebuild on {mb['sha'][:7]} "  # O(1)
          f"(HEAD plus {len(mb['files'])} checkpointed files) at their next run")  # O(1)
    if mb["overlap"]:  # O(1)
        print(f"trees refresh: checkpointed files the move also changed: {_some(mb['overlap'])}; "  # O(1)
              "the trees keep the checkpoint's version: re-checkpoint their tasks with sl commit_task")  # O(1)
        return 1  # O(1)
    return 0  # O(1)


def _run_files(root: Path, mb_rev: str, head: str, onto_has_head: bool) -> set[str]:  # paths the run touches: working changes, untracked, checkpoints, own commits | O(f) + spawns
    files = split_z(git(root, "diff", "--name-only", "--no-renames", "-z", "HEAD"))  # O(f)
    files += split_z(git(root, "ls-files", "-o", "--exclude-standard", "-z"))  # O(f)
    try:  # O(1)
        st = json.loads((root / STATE).read_text(encoding="utf-8"))  # O(file)
        base, newest = st.get("base") or st.get("head") or "", (st.get("entries") or [])[-1].get("sha") or ""  # O(1)
        if base and newest:  # O(1)
            files += list(_tree_changes(root, base, newest))  # O(changes)
    except (OSError, ValueError, AttributeError, IndexError, RuntimeError):  # O(1)
        pass  # O(1)
    if not onto_has_head:  # O(1) HEAD is not an ancestor of REV: the run has commits of its own
        files += split_z(git(root, "diff", "--name-only", "-z", "--no-renames", mb_rev, head))  # O(f)
    return {p for p in files if not p.startswith(".superlite/")}  # O(f)


def _try(root: str | Path, args: list[str]) -> tuple[int, str]:  # (returncode, last stderr line) of one git call | O(output) + spawn
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")  # O(output)
    return r.returncode, (r.stderr.strip().splitlines() or [""])[-1]  # O(1)


def _restore_left_autostash(root: Path) -> None:  # git 2.43 stashes before the pre-rebase hook; its refusal leaves rebase-merge/ with only `autostash` | O(changed files) + spawns
    d = root / git(root, "rev-parse", "--git-path", "rebase-merge").strip()  # O(1) + spawn; an absolute path wins the join
    if (d / "head-name").exists():  # O(1) a real rebase in progress: not ours to touch
        return  # O(1)
    try:  # O(1)
        sha = (d / "autostash").read_text(encoding="utf-8").strip()  # O(1)
    except OSError:  # O(1)
        return  # O(1)
    if sha and _try(root, ["stash", "apply", sha])[0] == 0:  # O(changed files) the work tree is HEAD again, so the apply is clean
        shutil.rmtree(d, ignore_errors=True)  # O(1)


def refresh(root: str | Path, onto: str | None) -> int:  # move the run onto REV when safe, then report the trees; the exit code | O(f) + spawns
    root = Path(root).resolve()  # O(1)
    try:  # O(1)
        head = git(root, "rev-parse", "--verify", "-q", "HEAD").strip()  # O(1) + spawn
    except RuntimeError:  # O(1)
        print("trees refresh: no HEAD to move", file=sys.stderr)  # O(1)
        return 2  # O(1)
    if onto is None:  # O(1)
        return _report(root)  # O(changes)
    try:  # O(1)
        rev = git(root, "rev-parse", "--verify", "-q", f"{onto}^{{commit}}").strip()  # O(1) + spawn
    except RuntimeError:  # O(1)
        print(f"trees refresh: unknown revision {onto}", file=sys.stderr)  # O(1)
        return 2  # O(1)
    if _try(root, ["merge-base", "--is-ancestor", rev, head])[0] == 0:  # O(1)
        print(f"trees refresh: HEAD already contains {onto}")  # O(1)
        return _report(root)  # O(changes)
    try:  # O(1)
        mb = git(root, "merge-base", head, rev).strip()  # O(history)
        incoming = set(split_z(git(root, "diff", "--name-only", "-z", "--no-renames", mb, rev)))  # O(f)
        ff = _try(root, ["merge-base", "--is-ancestor", head, rev])[0] == 0  # O(1)
        common = sorted(incoming & _run_files(root, mb, head, ff))  # O(f)
    except RuntimeError as e:  # O(1)
        print(f"trees refresh: cannot compare with {onto}: {e}; nothing moved", file=sys.stderr)  # O(1)
        return 3  # O(1)
    if common:  # O(1)
        print(f"trees refresh: refused, {onto} changes files of the run: {_some(common)}; move the run by hand", file=sys.stderr)  # O(1)
        return 2  # O(1)
    branch = _try(root, ["symbolic-ref", "--short", "-q", "HEAD"])  # O(1)
    name = git(root, "symbolic-ref", "--short", "-q", "HEAD").strip() if branch[0] == 0 else "HEAD"  # O(1)
    if ff:  # O(1)
        rc, err = _try(root, ["merge", "--ff-only", rev])  # O(changed files)
        kind = "fast-forward"  # O(1)
        n = ""  # O(1) only the rebase path counts commits
    else:  # O(1)
        if _try(root, ["diff", "--cached", "--quiet"])[0]:  # O(files) staged changes would come back unstaged
            print("trees refresh: refused, staged changes would come back unstaged after the rebase: commit or unstage them, then rerun", file=sys.stderr)  # O(1)
            return 2  # O(1)
        n = git(root, "rev-list", "--count", f"{rev}..{head}").strip()  # O(history)
        rc, err = _try(root, ["rebase", "--autostash", rev])  # O(commits)
        kind = "rebase"  # O(1)
        if rc and _try(root, ["rebase", "--abort"])[0]:  # O(1) abort fails when git left no rebase to abort
            _restore_left_autostash(root)  # O(changed files)
    if rc:  # O(1)
        print(f"trees refresh: {kind} onto {onto} failed: {err}; nothing moved", file=sys.stderr)  # O(1)
        return 3  # O(1)
    new = git(root, "rev-parse", "HEAD").strip()  # O(1)
    if ff:  # O(1)
        print(f"trees refresh: fast-forwarded {name} {head[:7]} -> {new[:7]}")  # O(1)
    else:  # O(1)
        print(f"trees refresh: rebased {name} ({n} commits) onto {rev[:7]}")  # O(1)
    return _report(root)  # O(changes)


def main(argv: list[str] | None = None) -> int:  # O(T) + spawns
    import autocommit  # O(1) lazy: run_tests imports this module
    import state  # O(1) lazy
    argv = list(sys.argv[1:] if argv is None else argv)  # O(len argv)
    rest, plan = autocommit.split_plan(argv)  # O(len argv)
    usage = "usage: trees.py clean | path Tn | refresh [--onto REV] [--plan P]"  # O(1)
    if plan == "":  # O(1) --plan without a value
        print(usage, file=sys.stderr)  # O(1)
        return 2  # O(1)
    root = (state.git_root(plan) or ".") if plan else state.default_root()  # O(d)
    if rest[:1] == ["clean"] and (len(rest) == 1 or rest[1] == "--module-cache-hours"):  # O(1)
        hours = None  # O(1)
        if len(rest) > 1:  # O(1)
            try:  # O(1)
                hours = float(rest[2]) if len(rest) == 3 else -1.0  # O(1)
            except ValueError:  # O(1)
                hours = -1.0  # O(1)
            if not hours >= 0:  # O(1) also NaN
                print("trees: --module-cache-hours needs a number of hours", file=sys.stderr)  # O(1)
                return 2  # O(1)
        print(f"removed {clean(root)}")  # O(T)
        n, freed = sweep_derived_data()  # O(folders + files)
        if n:  # O(1)
            print(f"derived data: removed {n} orphaned folder(s), {freed / GIB:.1f} GB")  # O(1)
        if hours is not None:  # O(1)
            n, freed = prune_module_cache(hours)  # O(files)
            print(f"module cache: removed {n} entries older than {hours:g} h, {freed / GIB:.1f} GB")  # O(1)
        return 0  # O(1)
    if len(rest) == 2 and rest[0] == "path":  # O(1)
        print(tree_path(root, rest[1]).resolve())  # O(1)
        return 0  # O(1)
    if rest[:1] == ["refresh"] and (len(rest) == 1 or (len(rest) == 3 and rest[1] == "--onto" and not rest[2].startswith("-"))):  # O(1)
        return refresh(root, rest[2] if len(rest) == 3 else None)  # O(f)
    print(usage, file=sys.stderr)  # O(1)
    return 2  # O(1)


if __name__ == "__main__":  # O(1)
    sys.exit(main())  # O(1)
