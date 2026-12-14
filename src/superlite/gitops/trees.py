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
Simulators (#672): `listed_simulators` reads a worktree's .superlite/simulators.txt, `remove_simulators` releases each listed
Simlock lease (`lse_...`) and run (`run:<id>`, which also ends a queued request; `simlock_argv` is `simlock` or SUPERLITE_SIMLOCK) deletes a checker's watchOS or visionOS device (`sl-check-watchOS-...`, `sl-check-visionOS-...`) through max-core's
simctl-watch (`simctl_watch_argv`, SUPERLITE_SIMCTL_WATCH), and shuts down and deletes each device an older ledger lists by UDID or name (argv list, never a shell; `simctl_argv` is `xcrun simctl` or SUPERLITE_SIMCTL),
`simulator_devices` lists the devices, `held_leases` the lease and run ids, and `present_simulators` also keeps owed runs while requests may still be waiting.
Reference re-record (#1176): `drop_references` removes the owned snapshot files of `--fast` test files in a tree (files below the test's `__Snapshots__` folder whose folder path holds the test stem, B396; for a `File::test` selector only those named `<test>.*`);
`sync_back` copies what a run changed in the tree, inside the task's Owns, back to the run root and refuses files the root changed meanwhile.
Stdlib only.
"""
from __future__ import annotations

import contextlib
import json
import math
import os
import plistlib
import re
import shlex
import time
import shutil
import subprocess
import sys
import threading
from collections.abc import Generator, Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from superlite.core import git as core_git
from superlite.core import jsonfile
from superlite.core.stores.fleet import project_dir as _slug  # a project path as Claude Code names its folder
from superlite.gitops.autocommit import names as _some  # the first 8 paths, comma-separated, " ..." when more

TREES = ".superlite/trees"
STATE = ".superlite/checkpoints.json"  # same file as autocommit.STATE
GIB = 1024 ** 3
KEY = re.compile(r"[A-Za-z0-9_-]+")  # a tree key that may be removed
STAGE_TIMEOUT = 240  # seconds one stage git call may run; below the 300 s tree lock wait


def git(root: str | Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise RuntimeError(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout


_MOVED = {}  # (resolved root, base, newest, head) -> moved_base result, per process
_MOVED_LOCK = threading.Lock()  # guards the check-and-fill of _MOVED
_WARNED = set()  # memo keys whose fallback line was printed


def _git_env(root: str | Path, args: list[str], env: dict[str, str] | None = None, stdin: str | None = None) -> str:  # git with extra environment and optional stdin; stdout
    full = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    full.update(env or {})
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", errors="replace", env=full, input=stdin)
    if r.returncode:
        raise RuntimeError(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout


def _tree_changes(root: str | Path, a: str, b: str) -> dict[str, tuple[str, str]]:  # {path: (mode, sha)} of a..b; mode "0" marks a deletion
    parts = git(root, "diff-tree", "-r", "-z", "--no-renames", a, b).split("\0")
    out: dict[str, tuple[str, str]] = {}
    i = 0
    while i < len(parts) and parts[i].startswith(":"):
        meta = parts[i][1:].split()  # oldmode newmode oldsha newsha status
        path = parts[i + 1] if i + 1 < len(parts) else ""
        out[path] = ("0", "0" * 40) if meta[4].startswith("D") else (meta[1], meta[3])
        i += 2
    return out


def _build_moved(root: Path, base: str, newest: str, head: str) -> dict[str, Any]:  # the moved-base dict for one memo key
    info = {"base": base, "head": head, "checkpoint": newest, "sha": "", "files": [], "overlap": [], "error": ""}
    idx = Path(root) / ".superlite" / "trees" / f"base-{os.getpid()}-{threading.get_ident()}.index"
    try:
        changes = _tree_changes(root, base, newest)
        info["files"] = sorted(changes)
        clean_env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
        if subprocess.run(["git", "-C", str(root), "merge-base", "--is-ancestor", newest, head], capture_output=True, env=clean_env).returncode == 0:  # spawn: HEAD already holds the checkpoints
            info["sha"] = head
            return info
        moved =set(split_z(git(root, "diff", "--name-only", "--no-renames", "-z", base, head)))
        info["overlap"] = sorted(moved & set(changes))
        stamp = git(root, "show", "-s", "--format=%ct", newest).strip()
        idx.parent.mkdir(parents=True, exist_ok=True)
        idx.unlink(missing_ok=True)
        env = {"GIT_INDEX_FILE": str(idx)}
        _git_env(root, ["read-tree", head], env)
        lines = "".join(f"{m} {sha}\t{p}\0" for p, (m, sha) in changes.items())
        if lines:
            _git_env(root, ["update-index", "-z", "--index-info"], env, lines)
        tree = _git_env(root, ["write-tree"], env).strip()
        ident = {"GIT_AUTHOR_NAME": "superlite", "GIT_AUTHOR_EMAIL": "superlite@localhost", "GIT_COMMITTER_NAME": "superlite",
                 "GIT_COMMITTER_EMAIL": "superlite@localhost", "GIT_AUTHOR_DATE": f"{stamp} +0000", "GIT_COMMITTER_DATE": f"{stamp} +0000"}
        msg = f"superlite tree base: checkpoint {newest[:7]} on HEAD {head[:7]}"
        info["sha"] = _git_env(root, ["commit-tree", tree, "-p", head, "--no-gpg-sign", "-m", msg], ident).strip()
    except (RuntimeError, OSError) as e:
        info.update(sha="", error=(str(e).splitlines() or ["git failed"])[0])
    finally:
        idx.unlink(missing_ok=True)
    return info


def moved_base(root: str | Path) -> dict[str, Any] | None:  # None, or the base rebuilt on a HEAD that moved off checkpoints.json's base; memoized
    root = Path(root).resolve()
    try:
        st = json.loads((root / STATE).read_text(encoding="utf-8"))
        base = st.get("base") or st.get("head") or ""
        newest = (st.get("entries") or [])[-1].get("sha") or ""
    except (OSError, ValueError, AttributeError, IndexError):
        return None
    if not base or not newest:
        return None
    try:
        head = git(root, "rev-parse", "--verify", "-q", "HEAD").strip()
    except RuntimeError:
        return None
    if not head or head == base:
        return None
    key = (str(root), base, newest, head)
    with _MOVED_LOCK:  # one thread builds a key, the others wait for it
        if key not in _MOVED:
            _MOVED[key] = _build_moved(root, base, newest, head)
        return dict(_MOVED[key])


def base_commit(root: str | Path) -> str:  # spawns when HEAD moved off the base, or no checkpoint
    root = Path(root)
    mb = moved_base(root)
    if mb and mb["sha"]:
        return str(mb["sha"])
    if mb:  # the rebuild failed: today's behaviour, said once
        key = (str(root.resolve()), mb["base"], mb["checkpoint"], mb["head"])
        if key not in _WARNED:
            _WARNED.add(key)
            print(f"trees: base not rebuilt on HEAD {mb['head'][:7]}: {mb['error']}; trees use the newest checkpoint {mb['checkpoint'][:7]}", file=sys.stderr)
        checkpoint: str = mb["checkpoint"]
        return checkpoint
    try:
        entries = json.loads((root / STATE).read_text(encoding="utf-8")).get("entries") or []
        if entries and entries[-1].get("sha"):
            last: str = entries[-1]["sha"]
            return last
    except (OSError, ValueError, AttributeError):
        pass
    return git(root, "rev-parse", "HEAD").strip()


def tree_path(root: str | Path, task: str) -> Path:
    return Path(root) / TREES / task


def overlay_file(root: str | Path, task: str) -> Path:
    return Path(root) / TREES / f"{task}.overlay.json"


def split_z(text: str) -> list[str]:
    return [p for p in text.split("\0") if p]


def own_changes(root: str | Path, base: str, owns: Sequence[str]) -> tuple[list[str], list[str]]:
    """-> (paths to copy, paths to delete): owned files that differ from base in the main tree."""
    changed = split_z(git(root, "diff", "--name-only", "--no-renames", "-z", base))  # tracked: modified or deleted
    changed += split_z(git(root, "ls-files", "-o", "--exclude-standard", "-z"))  # untracked
    copy: list[str] = []
    delete: list[str] = []
    for p in dict.fromkeys(changed):
        if p.startswith(".superlite/") or not core_git.owns_match(p, owns):
            continue
        (copy if (Path(root) / p).is_file() else delete).append(p)
    return copy, delete


def new_files(root: str | Path, base: str) -> set[str]:  # paths absent at base: added or untracked
    added = split_z(git(root, "diff", "--name-only", "--no-renames", "--diff-filter=A", "-z", base))
    untracked = split_z(git(root, "ls-files", "-o", "--exclude-standard", "-z"))
    if untracked:  # a checkpoint off the branch holds files the index calls untracked
        there = set(split_z(git(root, "ls-tree", "-r", "--name-only", "-z", base)))
        untracked = [p for p in untracked if p not in there]
    return set(added + untracked)


def drop_references(tree: str | Path, tests: Sequence[str], owns: Sequence[str]) -> list[str]:  # unlink owned files below <test dir>/__Snapshots__ with the test stem as a folder segment; sorted paths
    gone = []
    files = [x.partition("::")[0] for x in tests]  # a File::test selector records its file
    recorded = {Path(x).as_posix() for x in files}
    for sel, t in zip(tests, files):
        tp = Path(t)
        prefix = sel.split("::")[-1].removesuffix("()") + "." if "::" in sel else ""  # a selector drops only its test's references, <testName>.<n or name>.<ext>
        snaps = Path(tree) / tp.parent / "__Snapshots__"
        for f in sorted(snaps.rglob("*")) if snaps.is_dir() else []:
            segs = f.relative_to(snaps).parts[:-1]  # folders between __Snapshots__ and the file
            if tp.stem not in segs or not f.name.startswith(prefix) or not f.is_file():  # the stem must be a folder
                continue
            others = [(tp.parent / (s + tp.suffix)).as_posix() for s in segs if s != tp.stem]  # segments that may name another test file
            if any((Path(tree) / o).is_file() and o not in recorded for o in others):  # another test file's folder, not recorded
                continue
            rel = f.relative_to(tree).as_posix()
            if core_git.owns_match(rel, owns):
                f.unlink()
                gone.append(rel)
    return sorted(set(gone))


def _oid(tree: str | Path, *args: str) -> str | None:  # the object id git prints for args in the tree, None when git fails
    r = subprocess.run(["git", "-C", str(tree), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.stdout.strip() if r.returncode == 0 else None


def _root_moved(root: str | Path, tree: str | Path, p: str) -> bool:  # the root file differs from the tree index; clean filters (git-lfs) applied
    src = Path(root).resolve() / p  # absolute: git runs in the tree
    before = _oid(tree, "rev-parse", "--verify", "-q", f":{p}")
    return before is None or _oid(tree, "hash-object", f"--path={p}", "--", str(src)) != before


def _read(path: Path) -> bytes | None:  # bytes of a file, None when it is no file
    return path.read_bytes() if path.is_file() else None


def _sync_one(root: str | Path, tree: str | Path, p: str, deletions: bool) -> tuple[str | None, str]:  # -> (list name or None, message); raises OSError
    mine, theirs = _read(Path(tree) / p), _read(Path(root) / p)
    moved = f"{p}: changed in the run root while the run ran"
    if mine is not None:
        if theirs == mine:
            return None, ""
        if theirs is not None and _root_moved(root, tree, p):
            return "not_copied", moved
        (Path(root) / p).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(Path(tree) / p, Path(root) / p)
        return "copied", p
    if theirs is None:
        return None, ""
    if not deletions:
        return "not_copied", f"{p}: kept, the run counted no test"
    if _root_moved(root, tree, p):
        return "not_copied", moved
    (Path(root) / p).unlink()
    return "removed", p


def sync_back(root: str | Path, tree: str | Path, owns: Sequence[str], deletions: bool = True) -> dict[str, list[str]]:  # copy a run's tree changes inside owns to the root
    out: dict[str, list[str]] = {"copied": [], "removed": [], "not_copied": []}
    changed = split_z(git(tree, "diff", "--name-only", "--no-renames", "-z"))  # modified or deleted
    changed += split_z(git(tree, "ls-files", "-o", "--exclude-standard", "-z"))  # untracked
    for p in sorted(set(changed)):
        if p.split("/")[0] in (".superlite", ".build", "node_modules"):
            continue
        if not core_git.owns_match(p, owns):
            out["not_copied"].append(f"{p}: outside the task's Owns")
            continue
        try:
            key, msg = _sync_one(root, tree, p, deletions)
        except OSError as e:
            key, msg = "not_copied", f"{p}: {e}"
        if key:
            out[key].append(msg)
    return out


@contextlib.contextmanager
def lock(root: str | Path, task: str, wait: float = 300.0, stale: float = 600.0) -> Generator[None]:  # one prepare per task at a time
    path = Path(root) / TREES / f"{task}.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    while True:
        try:
            os.close(os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except FileExistsError:
            try:
                if time.time() - path.stat().st_mtime > stale:  # a crashed holder
                    path.unlink(missing_ok=True)
                    continue
            except OSError:
                continue
            if time.monotonic() - t0 > wait:
                raise RuntimeError(f"tree lock for {task} busy") from None
            time.sleep(0.05)
    try:
        yield
    finally:
        path.unlink(missing_ok=True)


def _stage_git(tree: str | Path, args: list[str], paths: Sequence[str]) -> str:  # one git call with NUL pathspecs on stdin; "" or one stderr line
    try:
        p = subprocess.Popen(["git", "-C", str(tree), "--literal-pathspecs", *args, "--pathspec-from-file=-", "--pathspec-file-nul"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", start_new_session=True)  # own process group
    except OSError as e:
        return str(e).strip()[:200]
    try:
        _, stderr = p.communicate(input="\0".join(paths) + "\0", timeout=STAGE_TIMEOUT)
    except subprocess.TimeoutExpired:  # a hanging clean filter
        try:
            os.killpg(p.pid, 9)  # the whole group: git and its filter
        except (OSError, AttributeError):  # no killpg on Windows
            p.kill()
        try:
            p.communicate(timeout=5)  # reap
        except subprocess.TimeoutExpired:  # a filter child still holds the pipes
            for f in (p.stdin, p.stdout, p.stderr):
                try:
                    if f:
                        f.close()
                except (OSError, ValueError):
                    pass
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
        msg = f"git {args[0]} timed out after {STAGE_TIMEOUT} s"
        try:
            lk = subprocess.run(["git", "-C", str(tree), "rev-parse", "--git-path", "index.lock"], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout.strip()
            lp = Path(lk) if lk else None
            if lp is not None and not lp.is_absolute():
                lp = Path(tree) / lp
            if lp is not None and lp.exists():
                lp.unlink()
                msg += f"; removed {lp}"
        except OSError:
            pass
        return msg
    if p.returncode:
        return " ".join((stderr.strip() or f"git exit {p.returncode}").split())[:200]
    return ""


def stage(tree: str | Path, copy: Sequence[str], delete: Sequence[str]) -> str:  # stage the overlay in the tree's index; "" or one error line; never raises
    for args, paths in ((["add", "-A", "-f"], copy), (["rm", "-q", "--cached", "--ignore-unmatch"], delete)):
        if paths:
            err = _stage_git(tree, args, paths)
            if err:
                return err
    return ""


def prepare(root: str | Path, task: str, owns: Sequence[str]) -> Path:
    root = Path(root).resolve()  # absolute: git -C and the tree path must agree
    with lock(root, task):
        return _prepare(root, task, owns)


def prepare_at(root: str | Path, key: str, rev: str) -> Path:  # a detached tree at rev with no overlay; its path
    root = Path(root).resolve()
    with lock(root, key):
        tree = tree_path(root, key)
        tree.parent.mkdir(parents=True, exist_ok=True)
        if (tree / ".git").exists():  # reuse: keeps untracked build output
            git(tree, "checkout", "--force", "--detach", rev)
        else:
            git(root, "worktree", "prune")
            git(root, "worktree", "add", "--force", "--detach", str(tree), rev)
        return tree


def _prepare(root: Path, task: str, owns: Sequence[str]) -> Path:
    tree = tree_path(root, task)
    base = base_commit(root)
    tree.parent.mkdir(parents=True, exist_ok=True)
    if (tree / ".git").exists():  # reuse: keeps untracked build output
        git(tree, "checkout", "--force", "--detach", base)
    else:
        git(root, "worktree", "prune")  # drop a registration whose directory vanished
        git(root, "worktree", "add", "--force", "--detach", str(tree), base)
    ov = overlay_file(root, task)
    old: Any = jsonfile.read_json(ov, [])  # the paths overlaid last time, as written
    tracked = set(split_z(git(tree, "ls-files", "-z")))
    for p in old:  # iterations: untracked-at-base files overlaid last time
        if p not in tracked:
            (tree / p).unlink(missing_ok=True)
    copy, delete = own_changes(root, base, owns)
    for p in delete:
        (tree / p).unlink(missing_ok=True)
    for p in copy:
        dst = tree / p
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / p, dst)
    mb = moved_base(root)
    if mb and mb["sha"]:
        note = f"trees: {task} tree on HEAD {mb['head'][:7]} plus the run's checkpoints (the run moved off its base {mb['base'][:7]})"
        if mb["overlap"]:
            shown = ", ".join(mb["overlap"][:8]) + (" ..." if len(mb["overlap"]) > 8 else "")
            note += f"; checkpointed files the move also changed keep the checkpoint's version: {shown} (re-checkpoint their tasks with sl commit_task)"
        print(note, file=sys.stderr)
    err = stage(tree, copy, delete)
    if err:
        print(f"trees: {task} tree index not updated: {err}; git-index checks in the tree see the base", file=sys.stderr)
    ov.write_text(json.dumps(copy + delete) + "\n", encoding="utf-8")
    return tree


def clean(root: str | Path) -> int:
    root = Path(root)
    base = root / TREES
    n = 0
    if base.is_dir():
        for d in sorted(base.iterdir()):
            if d.is_dir():
                try:
                    git(root, "worktree", "remove", "--force", str(d))
                except RuntimeError:
                    shutil.rmtree(d, ignore_errors=True)
                n += 1
            else:
                d.unlink(missing_ok=True)  # overlay lists
    try:
        git(root, "worktree", "prune")
    except RuntimeError:
        pass
    return n


def derived_data_path(tree: str | Path) -> Path:
    return Path(tree) / ".build" / "DerivedData"


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:  # PermissionError: the process exists
        return True
    return True


@contextlib.contextmanager
def busy(root: str | Path, key: str) -> Generator[None]:  # marks the tree in use by this process
    marker = Path(root) / TREES / f"{key}.busy.{os.getpid()}"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("", encoding="utf-8")
    try:
        yield
    finally:
        marker.unlink(missing_ok=True)


def is_busy(root: str | Path, key: str) -> bool:  # a marker of a dead pid is removed
    found = False
    for m in (Path(root) / TREES).glob(f"{key}.busy.*"):
        tail = m.name.rsplit(".", 1)[-1]
        if tail.isdigit() and _pid_alive(int(tail)):
            found = True
        else:
            m.unlink(missing_ok=True)
    return found


def drop(root: str | Path, key: str) -> bool:  # remove one tree and its overlay list; True when a tree was removed
    if not isinstance(key, str) or not KEY.fullmatch(key):
        return False
    root = Path(root)
    tree = tree_path(root, key)
    overlay_file(root, key).unlink(missing_ok=True)
    if not tree.is_dir():
        return False
    try:
        git(root, "worktree", "remove", "--force", str(tree))
    except RuntimeError:
        shutil.rmtree(tree, ignore_errors=True)
    try:
        git(root, "worktree", "prune")
    except RuntimeError:
        pass
    return not tree.exists()


def reap(root: str | Path, committed: Iterable[str], stopped: Iterable[str], keep: Iterable[str] = frozenset()) -> list[str]:  # drop unneeded, idle trees; never raises
    dropped = []
    try:
        keys = sorted(d.name for d in (Path(root) / TREES).iterdir() if d.is_dir())
    except OSError:
        return dropped
    for key in keys:
        needed = key in committed or (key.startswith("worker-") and key[len("worker-"):] in stopped)
        if not needed or key in keep:
            continue
        try:
            if not is_busy(root, key) and drop(root, key):
                dropped.append(key)
        except Exception:  # noqa: BLE001 | reaping is best effort
            continue
    return dropped


def clean_idle(root: str | Path) -> list[str]:  # drop every tree nothing runs in; the dropped keys; never raises
    dropped = []
    try:
        keys = sorted(d.name for d in (Path(root) / TREES).iterdir() if d.is_dir())
    except OSError:
        return dropped
    for key in keys:
        try:
            if not is_busy(root, key) and drop(root, key):
                dropped.append(key)
        except Exception:  # noqa: BLE001 | cleanup is best effort
            continue
    return dropped


def scratch_home(home: str | Path | None = None) -> Path:
    if home is not None:
        return Path(home)
    env = os.environ.get("SUPERLITE_SCRATCH_HOME")
    if env:
        return Path(env)
    return Path(os.environ.get("CLAUDE_CODE_TMPDIR") or "/tmp") / f"claude-{os.getuid()}"


def _is_build_folder(d: Path) -> bool:  # a real directory that holds Xcode build output
    if d.is_symlink() or not d.is_dir():
        return False
    if (d / "ModuleCache.noindex").is_dir():
        return True
    return (d / "Build").is_dir() and ((d / "Logs").is_dir() or (d / "info.plist").is_file())


def _sweep_below(folder: Path, depth: int) -> tuple[int, int]:  # remove build folders at most depth levels below folder -> (folders, bytes)
    n = freed = 0
    try:
        entries = sorted(folder.iterdir())
    except OSError:
        return 0, 0
    for e in entries:
        try:
            if e.is_symlink() or not e.is_dir():
                continue
            if _is_build_folder(e):
                size = _size(e)
                shutil.rmtree(e, ignore_errors=True)
                if not e.exists():
                    n += 1
                    freed += size
            elif depth > 1:
                a, b = _sweep_below(e, depth - 1)
                n += a
                freed += b
        except OSError:
            continue
    return n, freed


def sweep_scratch_builds(worktree: str | Path, home: str | Path | None = None) -> tuple[int, int]:  # Xcode build folders in the worktree's session scratchpads -> (folders, bytes)
    n = freed = 0
    try:
        base = scratch_home(home)
        paths = list(dict.fromkeys([Path(worktree).absolute(), Path(worktree).resolve()]))
        for p in paths:
            slug = base / _slug(p)
            for sess in sorted(slug.glob("*/scratchpad")):
                if sess.is_symlink():
                    continue
                a, b = _sweep_below(sess, 3)
                n += a
                freed += b
    except Exception:  # noqa: BLE001 | cleanup is best effort
        return n, freed
    return n, freed


def stopped_workers(sd: str | Path) -> set[str]:  # ids of workers whose state is stopped
    try:
        workers = json.loads((Path(sd) / "fleet.json").read_text(encoding="utf-8")).get("workers") or {}
        return {w for w, v in workers.items() if isinstance(v, dict) and v.get("state") == "stopped"}
    except (OSError, ValueError, AttributeError):
        return set()


def derived_data_home(home: str | Path | None = None) -> Path:
    if home is not None:
        return Path(home)
    return Path(os.environ.get("SUPERLITE_DERIVED_DATA_HOME") or "~/Library/Developer/Xcode/DerivedData").expanduser()


def _size(path: Path) -> int:  # bytes of every file below path
    total = 0
    for dp, _dn, fns in os.walk(path):
        for fn in fns:
            try:
                total += os.lstat(os.path.join(dp, fn)).st_size
            except OSError:
                pass
    return total


TRASH = ".superlite-trash"  # suffix of a DerivedData folder renamed for removal


def _orphan_tree(workspace: str) -> Path | None:  # the tree folder a path inside .superlite/trees/<key> or .superlite/mutate/<name> belongs to, else None
    parts = Path(workspace).parts
    for i in range(len(parts) - 2):
        if parts[i] == ".superlite" and parts[i + 1] in ("trees", "mutate"):  # a mutation tree builds there too (#1326)
            return Path(*parts[:i + 3])
    return None


def _orphaned_derived_data(base: Path) -> Iterator[tuple[Path, bool]]:  # yield (folder, is_trash) for each DerivedData folder a sweep removes: a leftover trash folder or one of a tree that is gone
    try:
        entries = sorted(base.iterdir())
    except OSError:
        return
    for d in entries:
        if d.name == "ModuleCache.noindex" or d.is_symlink() or not d.is_dir():
            continue
        if d.name.endswith(TRASH):  # a folder a sweep renamed and did not finish removing goes as it is
            yield d, True
            continue
        try:
            with open(d / "info.plist", "rb") as fh:
                ws = plistlib.load(fh).get("WorkspacePath")
        except (OSError, ValueError, plistlib.InvalidFileException):
            continue
        tree = _orphan_tree(ws) if isinstance(ws, str) else None
        if tree is not None and not tree.exists():
            yield d, False


def sweep_derived_data(home: str | Path | None = None) -> tuple[int, int]:  # remove DerivedData folders of trees that are gone -> (folders, bytes)
    base = derived_data_home(home)
    n = freed = 0
    for d, is_trash in _orphaned_derived_data(base):
        doomed = d
        if not is_trash:
            doomed = d.with_name(d.name + TRASH)
            try:  # the rename is atomic: a tree made again at this path builds in a new folder, and a removal cut short stays sweepable (#1326)
                if doomed.exists():
                    shutil.rmtree(doomed, ignore_errors=True)
                d.rename(doomed)
            except OSError:
                continue
        size = _size(doomed)
        shutil.rmtree(doomed, ignore_errors=True)
        if not doomed.exists():
            n += 1
            freed += size
    return n, freed


def _newest_mtime(path: Path) -> float:  # newest mtime of path and everything below it
    newest = os.lstat(path).st_mtime
    for dp, dn, fns in os.walk(path):
        for name in dn + fns:
            try:
                newest = max(newest, os.lstat(os.path.join(dp, name)).st_mtime)
            except OSError:
                pass
    return newest


def prune_module_cache(hours: float, home: str | Path | None = None) -> tuple[int, int]:  # remove ModuleCache.noindex entries untouched for hours -> (entries, bytes)
    mc = derived_data_home(home) / "ModuleCache.noindex"
    n = freed = 0
    try:
        entries = sorted(mc.iterdir())
    except OSError:
        return 0, 0
    cutoff = time.time() - hours * 3600
    for e in entries:
        try:
            if _newest_mtime(e) >= cutoff:
                continue
            size = _size(e) if e.is_dir() and not e.is_symlink() else e.lstat().st_size
            if e.is_dir() and not e.is_symlink():
                shutil.rmtree(e, ignore_errors=True)
            else:
                e.unlink(missing_ok=True)
        except OSError:
            continue
        if not e.exists():
            n += 1
            freed += size
    return n, freed


PRUNE_STAMP = ".superlite-module-cache-walk"  # in the DerivedData home; its mtime is the last automatic walk, its lock the running one
PRUNE_EVERY = 600  # seconds between two automatic walks of the module cache in one DerivedData home, across processes
JUST_WALKED = 60  # seconds after a walk in which even a forced turn does not walk again
NO_GAIN_STAMP = ".superlite-module-cache-no-gain"  # in the DerivedData home; an eviction that freed no disk space
NO_GAIN_PAUSE = 3600  # seconds without eviction after one that freed no disk space


def _fresh(path: Path, seconds: float) -> bool:  # the file was written within the last seconds; a time in the future does not count
    try:
        age = time.time() - path.stat().st_mtime
    except OSError:
        return False
    return 0 <= age < seconds


def _stamp(path: Path) -> None:  # set the file's mtime to now; best effort
    try:
        os.utime(path)
    except OSError:
        pass


@contextlib.contextmanager
def module_cache_turn(home: str | Path | None = None, every: float = PRUNE_EVERY, force: bool = False) -> Generator[bool]:  # yields True to the one process that may walk the module cache now; force waits for a running walk and ignores the interval
    base = derived_data_home(home)
    stamp = base / PRUNE_STAMP
    if not force and _fresh(stamp, every):
        yield False
        return
    if not base.is_dir():  # nothing to lock and never created here: the walk finds nothing
        yield True
        return
    fh = None
    existed = stamp.exists()  # opening it below creates it with the time of now
    try:
        import fcntl  # lazy
        fh = open(stamp, "a")
        fcntl.flock(fh, fcntl.LOCK_EX if force else fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (OSError, ImportError):
        busy = fh is not None  # the lock is held: another process walks now
        if fh is not None:
            fh.close()
        yield not busy  # an unwritable home or no flock: every run walks, as before
        return
    try:
        if existed and _fresh(stamp, JUST_WALKED if force else every):  # a walk ended between the first look and the lock, or while this run waited for it
            yield False
            return
        _stamp(stamp)
        yield True
        _stamp(stamp)  # the interval counts from the end of a long walk
    finally:
        fh.close()


def relieve_module_cache(keep_hours: float, home: str | Path | None = None) -> tuple[int, int]:  # evict toward the warn level of the volume the cache is on; pauses after an eviction that freed no space -> (entries, bytes)
    base = derived_data_home(home)
    need = disk_shortfall(base)  # another volume's shortfall is not this cache's to relieve
    if need <= 0 or _fresh(base / NO_GAIN_STAMP, NO_GAIN_PAUSE):
        return 0, 0
    try:
        before = shutil.disk_usage(base).free
    except OSError:
        return 0, 0
    n, freed = evict_module_cache(need, keep_hours, home)
    try:
        if freed >= GIB and shutil.disk_usage(base).free - before < freed / 2:  # snapshots or other writers hold the space
            (base / NO_GAIN_STAMP).touch()
    except OSError:
        pass
    return n, freed


def evict_module_cache(need: int, keep_hours: float, home: str | Path | None = None) -> tuple[int, int]:  # remove the least recently written entries until need bytes are freed, never one written in the last keep_hours -> (entries, bytes)
    mc = derived_data_home(home) / "ModuleCache.noindex"
    n = freed = 0
    if need <= 0:
        return 0, 0
    try:
        entries = sorted(mc.iterdir())
    except OSError:
        return 0, 0
    cutoff = time.time() - keep_hours * 3600
    aged = []
    for e in entries:
        try:
            newest = _newest_mtime(e)
        except OSError:
            continue
        if newest < cutoff:
            aged.append((newest, e.name, e))
    for _newest, _name, e in sorted(aged):  # oldest first
        if freed >= need:
            break
        try:
            size = _size(e) if e.is_dir() and not e.is_symlink() else e.lstat().st_size
            if e.is_dir() and not e.is_symlink():
                shutil.rmtree(e, ignore_errors=True)
            else:
                e.unlink(missing_ok=True)
        except OSError:
            continue
        if not e.exists():
            n += 1
            freed += size
    return n, freed


def free_gb(path: str | Path) -> float:
    return shutil.disk_usage(path).free / GIB


def _env_gb(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return float(default)


DEFAULT_FLOOR_GB = 20.0
_PIN_NOTED = False  # the ignored-floor line prints once per process


def floor_of(env: Mapping[str, str]) -> float:  # the disk floor an env holds, 20 when unset or unparsable
    try:
        v = float(env.get("SUPERLITE_DISK_FLOOR_GB", DEFAULT_FLOOR_GB))
    except ValueError:
        return DEFAULT_FLOOR_GB
    return DEFAULT_FLOOR_GB if math.isnan(v) else v  # nan compares false with everything: it would switch the gate and the pin off


def remeasure_s() -> float:  # seconds between the low reading and the second one
    try:
        v = float(os.environ.get("SUPERLITE_DISK_REMEASURE_S", 5.0))
    except ValueError:
        return 5.0
    return v if math.isfinite(v) and v >= 0 else 5.0  # sleep(inf) raises


def disk_levels() -> tuple[float, float]:  # -> (floor GB, warn GB); a floor below SUPERLITE_DISK_FLOOR_MIN_GB is lifted to it
    floor = floor_of(os.environ)
    global _PIN_NOTED
    try:
        pin = float(os.environ["SUPERLITE_DISK_FLOOR_MIN_GB"])
    except (KeyError, ValueError):
        pin = None
    if pin is not None and "SUPERLITE_DISK_FLOOR_GB" not in os.environ:  # nothing was set here: the pin is main's floor, higher or lower than the default
        floor = pin
    if pin is not None and floor < pin:
        if not _PIN_NOTED:
            _PIN_NOTED = True
            print(f"disk: SUPERLITE_DISK_FLOOR_GB={os.environ.get('SUPERLITE_DISK_FLOOR_GB')} ignored: this fleet session keeps the {pin:g} GB floor it started with; pass a gate by fixing its cause or asking main (#1374)", file=sys.stderr)
        floor = pin
    return floor, _env_gb("SUPERLITE_DISK_WARN_GB", 50)


def cleanable(root: str | Path) -> int:  # idle trees plus orphaned DerivedData folders sl trees clean would remove; removes nothing
    n = 0
    try:
        keys = [d.name for d in (Path(root) / TREES).iterdir() if d.is_dir()]
    except OSError:
        keys = []
    n += sum(1 for k in keys if not is_busy(root, k))
    return n + sum(1 for _ in _orphaned_derived_data(derived_data_home()))


def disk_shortfall(path: str | Path) -> int:  # bytes missing to the warn level, 0 at or above it
    _floor, warn = disk_levels()
    try:
        free = free_gb(Path(path).resolve())
    except OSError:
        return 0
    return max(0, int((warn - free) * GIB)) if warn > 0 else 0


def disk_gate(path: str | Path) -> tuple[str, str]:  # -> ("ok" | "warn" | "refuse", one line)
    floor, warn = disk_levels()
    shown = Path(path).resolve()
    try:
        free = free_gb(shown)
    except OSError:
        return "ok", ""
    if floor > 0 and free < floor:  # a transient dip passes: read once more after a pause
        time.sleep(remeasure_s())
        try:
            free = max(free, free_gb(shown))
        except OSError:
            pass
    if floor > 0 and free < floor:
        if cleanable(path) == 0:
            return "refuse", f"disk: {free:.1f} GB free on {shown}, below the {floor:g} GB floor; sl trees clean has nothing to remove here (no idle trees, no orphaned Xcode DerivedData): free space outside superlite, then rerun"
        return "refuse", f"disk: {free:.1f} GB free on {shown}, below the {floor:g} GB floor; run sl trees clean (trees, orphaned Xcode DerivedData) and free space, then rerun"
    if warn > 0 and free < warn:
        return "warn", f"disk: WARNING: {free:.1f} GB free on {shown}, below {warn:g} GB; run sl trees clean soon"
    return "ok", ""


SIMULATORS = Path(".superlite") / "simulators.txt"
UDID = re.compile(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}")
LEASE = re.compile(r"lse_[0-9A-Za-z_-]+")  # a Simlock lease id
PLATFORM_DEVICE = re.compile(r"sl-check-(watchOS|visionOS)-.+")  # a checker's device, handled by max-core's simctl-watch
RUN = re.compile(r"run:\S+")  # a Simlock run id a checker set before its lease request
SIMCTL_TIMEOUT = 60  # seconds per simctl or simlock call


def listed_simulators(worktree: str | Path) -> list[str]:  # -> entries in order, deduplicated
    try:
        text = (Path(worktree) / SIMULATORS).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    out = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", "-")) or any(ord(c) < 32 or ord(c) == 127 for c in line):
            continue
        first = line.split()[0]
        entry = first.upper() if UDID.fullmatch(first) else first if _simlock_entry(first) else line
        if entry not in out:
            out.append(entry)
    return out


def simctl_argv() -> list[str]:
    raw = os.environ.get("SUPERLITE_SIMCTL", "")
    return shlex.split(raw) if raw.strip() else ["xcrun", "simctl"]


def simlock_argv() -> list[str]:
    raw = os.environ.get("SUPERLITE_SIMLOCK", "")
    return shlex.split(raw) if raw.strip() else ["simlock"]


def _simlock(args: Sequence[str]) -> subprocess.CompletedProcess[str]:  # raises RuntimeError(one-line reason) when it cannot run
    try:
        return subprocess.run(simlock_argv() + list(args), capture_output=True, text=True, timeout=SIMCTL_TIMEOUT)
    except OSError as e:
        raise RuntimeError(f"simlock not runnable: {e}")
    except subprocess.SubprocessError:
        raise RuntimeError(f"simlock {args[0]} timed out after {SIMCTL_TIMEOUT} s")


def _simlock_error(r: subprocess.CompletedProcess[str]) -> str:  # the code of Simlock's JSON error line, else its last output line
    for line in reversed((r.stderr or "").splitlines()):
        try:
            return str(json.loads(line)["error"]["code"])
        except (ValueError, KeyError, TypeError):
            continue
    return _last_line(r.stderr + chr(10) + r.stdout) or f"exit {r.returncode}"


def _simlock_entry(entry: str) -> bool:  # a lease id or a `run:<id>` entry, released through Simlock
    return bool(LEASE.fullmatch(entry) or RUN.fullmatch(entry))


def held_leases() -> set[str]:  # -> every held lease id and `run:<id>` of a held lease; raises RuntimeError(one-line reason)
    r = _simlock(["list", "--leases"])
    if r.returncode != 0:
        raise RuntimeError(f"simlock list failed: {_simlock_error(r)}")
    try:
        leases = json.loads(r.stdout)
        if not isinstance(leases, list):
            raise ValueError
        held: set[str] = set()
        for lease in leases:
            if not isinstance(lease, dict):
                raise ValueError
            lease_id = lease.get("id")
            run_id = lease.get("runId")
            if not isinstance(lease_id, str) or not lease_id or (run_id is not None and not isinstance(run_id, str)):
                raise ValueError
            held.add(lease_id)
            if run_id:
                held.add(f"run:{run_id}")
        return held
    except ValueError:
        raise RuntimeError("simlock list gave no lease JSON")


def _requests_may_be_waiting() -> bool:
    r = _simlock(["list", "--requests"])
    if r.returncode != 0:
        raise RuntimeError(f"simlock list requests failed: {_simlock_error(r)}")
    # Simlock lists queued and starting requests as text without run IDs. Only its empty message rules them out.
    return r.stdout.strip() != "No requests are waiting."


def _release(entry: str, released_by_run: set[str]) -> tuple[str, str]:  # -> ("removed" | "gone" | "owed", why)
    if entry in released_by_run:
        return "gone", ""
    run = RUN.fullmatch(entry)
    try:
        r = _simlock(["release", "--run", entry[4:]] if run else ["release", entry])
    except RuntimeError as e:
        return "owed", str(e)
    if r.returncode != 0:
        code = _simlock_error(r)
        return ("gone", "") if not run and code == "UNKNOWN_LEASE" else ("owed", f"release failed: {code}")
    if not run:
        return "removed", ""
    try:  # a run's release exits 0 also when it held nothing: its lease and request ids tell
        d = json.loads(r.stdout)
        lease_ids = d.get("leaseIds")
        if isinstance(lease_ids, list):
            released_by_run.update(lease_id for lease_id in lease_ids if isinstance(lease_id, str) and LEASE.fullmatch(lease_id))
        return ("removed", "") if lease_ids or d.get("requestIds") else ("gone", "")
    except (ValueError, AttributeError):
        return "removed", ""


def simctl_watch_argv() -> list[str]:
    raw = os.environ.get("SUPERLITE_SIMCTL_WATCH", "")
    return shlex.split(raw) if raw.strip() else [str(Path.home() / "github" / "max-core" / "tools" / "simctl-watch")]


def _delete_platform_device(name: str) -> tuple[str, str]:  # -> ("removed" | "gone" | "owed", why)
    r = None
    for verb in ("shutdown", "delete"):  # the shutdown result is ignored
        try:
            r = subprocess.run(simctl_watch_argv() + [verb, name], capture_output=True, text=True, timeout=SIMCTL_TIMEOUT)
        except OSError as e:
            return "owed", f"simctl-watch not runnable: {e}"
        except subprocess.SubprocessError:
            return "owed", f"simctl-watch {verb} timed out after {SIMCTL_TIMEOUT} s"
    if r is None or r.returncode == 0:
        return "removed", ""
    error = ""
    for line in reversed((r.stderr or "").splitlines()):  # its last JSON line names the error kind
        try:
            error = str(json.loads(line)["error"])
            break
        except (ValueError, KeyError, TypeError):
            continue
    return ("gone", "") if error == "not_found" else ("owed", f"delete failed: {error or _last_line(r.stderr) or f'exit {r.returncode}'}")


def _last_line(text: str) -> str:
    lines = [x.strip() for x in (text or "").splitlines() if x.strip()]
    return (lines[-1] if lines else "")[:120]


def simulator_devices() -> dict[str, str]:  # -> {UDID: name}; raises RuntimeError(one-line reason)
    try:
        r = subprocess.run(simctl_argv() + ["list", "devices", "-j"], capture_output=True, text=True, timeout=SIMCTL_TIMEOUT)
    except OSError as e:
        raise RuntimeError(f"simctl not runnable: {e}")
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"simctl list timed out after {SIMCTL_TIMEOUT} s")
    if r.returncode != 0:
        raise RuntimeError(f"simctl list exit {r.returncode}: {_last_line(r.stdout + chr(10) + r.stderr)}")
    try:
        groups = json.loads(r.stdout)["devices"].values()
        return {str(d["udid"]).upper(): str(d.get("name", "")) for g in groups for d in g}
    except (ValueError, KeyError, TypeError, AttributeError):
        raise RuntimeError("simctl list gave no device JSON")


def _matches(entry: str, devices: Mapping[str, str]) -> list[str]:  # -> UDIDs of the devices an entry names
    if UDID.fullmatch(entry) and entry.upper() in devices:
        return [entry.upper()]
    if UDID.fullmatch(entry):
        return []
    return [u for u, n in devices.items() if n == entry]


def remove_simulators(worktree: str | Path) -> tuple[list[str], list[str], list[dict[str, str]]]:  # -> (removed, already gone, [{"sim", "why"}]); never raises
    entries = listed_simulators(worktree)
    if not entries:
        return [], [], []
    removed: list[str] = []
    gone: list[str] = []
    owed: list[dict[str, str]] = []
    devices: Mapping[str, str] = {}
    listing = ""
    if any(not _simlock_entry(x) and not PLATFORM_DEVICE.fullmatch(x) for x in entries):  # an older ledger's UDIDs and names
        try:
            devices = simulator_devices()
        except RuntimeError as e:
            listing = str(e)
    released_by_run: set[str] = set()
    run_results = {entry: _release(entry, released_by_run) for entry in entries if RUN.fullmatch(entry)}
    for entry in entries:
        if _simlock_entry(entry) or PLATFORM_DEVICE.fullmatch(entry):
            if entry in run_results:
                state, why = run_results[entry]
            elif LEASE.fullmatch(entry):
                state, why = _release(entry, released_by_run)
            else:
                state, why = _delete_platform_device(entry)
            if state == "owed":
                owed.append({"sim": entry, "why": why})
            else:
                (removed if state == "removed" else gone).append(entry)
            continue
        if listing:
            owed.append({"sim": entry, "why": listing})
            continue
        found = _matches(entry, devices)
        if not found:
            gone.append(entry)
            continue
        if len(found) > 1:
            owed.append({"sim": entry, "why": f"{len(found)} simulators share this name; list its UDID"})
            continue
        udid = found[0]
        try:
            subprocess.run(simctl_argv() + ["shutdown", udid], capture_output=True, text=True, timeout=SIMCTL_TIMEOUT)
        except (OSError, subprocess.SubprocessError):
            pass  # shutdown result is ignored
        try:
            r = subprocess.run(simctl_argv() + ["delete", udid], capture_output=True, text=True, timeout=SIMCTL_TIMEOUT)
        except OSError as e:
            owed.append({"sim": entry, "why": f"simctl not runnable: {e}"})
            continue
        except subprocess.SubprocessError:
            owed.append({"sim": entry, "why": f"delete timed out after {SIMCTL_TIMEOUT} s"})
            continue
        if r.returncode == 0:
            removed.append(entry)
        else:
            owed.append({"sim": entry, "why": f"delete failed: {_last_line(r.stderr + chr(10) + r.stdout)}"})
    return removed, gone, owed


def present_simulators(sims: Sequence[str]) -> list[str] | None:  # -> entries still present or possibly waiting, or None when a list fails
    leases = [s for s in sims if _simlock_entry(s)]
    runs = [s for s in leases if RUN.fullmatch(s)]
    try:
        # Read requests first so a request becoming a lease between the two reads can still be found.
        waiting = bool(runs) and _requests_may_be_waiting()
        held = held_leases() if leases else set()
        if waiting:
            held.update(runs)
        devices = simulator_devices() if len(leases) < len(sims) else {}
    except RuntimeError:
        return None
    return [s for s in sims if (s in held if _simlock_entry(s) else _matches(s, devices))]


def _tree_count(root: str | Path) -> int:  # task trees (folders holding .git) under .superlite/trees
    base = Path(root) / TREES
    return sum(1 for d in base.iterdir() if (d / ".git").exists()) if base.is_dir() else 0


def _report(root: Path) -> int:  # print what the moved base means for the trees; the exit code
    try:
        head = git(root, "rev-parse", "--verify", "-q", "HEAD").strip()
    except RuntimeError:
        print("trees refresh: no HEAD to move", file=sys.stderr)
        return 2
    entries = jsonfile.read_object(root / STATE).get("entries") or []
    if not entries:
        print(f"trees refresh: no checkpoints; trees follow HEAD {head[:7]}")
        return 0
    mb = moved_base(root)
    if mb is None:
        print(f"trees refresh: HEAD {head[:7]} is the run's base; trees are current")
        return 0
    if not mb["sha"]:
        print(f"trees refresh: base not rebuilt on HEAD {head[:7]}: {mb['error']}", file=sys.stderr)
        return 3
    print(f"trees refresh: base {mb['base'][:7]} -> HEAD {head[:7]}; {_tree_count(root)} task trees rebuild on {mb['sha'][:7]} "
          f"(HEAD plus {len(mb['files'])} checkpointed files) at their next run")
    if mb["overlap"]:
        print(f"trees refresh: checkpointed files the move also changed: {_some(mb['overlap'])}; "
              "the trees keep the checkpoint's version: re-checkpoint their tasks with sl commit_task")
        return 1
    return 0


def _run_files(root: Path, mb_rev: str, head: str, onto_has_head: bool) -> set[str]:  # paths the run touches: working changes, untracked, checkpoints, own commits
    files = split_z(git(root, "diff", "--name-only", "--no-renames", "-z", "HEAD"))
    files += split_z(git(root, "ls-files", "-o", "--exclude-standard", "-z"))
    try:
        st = json.loads((root / STATE).read_text(encoding="utf-8"))
        base, newest = st.get("base") or st.get("head") or "", (st.get("entries") or [])[-1].get("sha") or ""
        if base and newest:
            files += list(_tree_changes(root, base, newest))
    except (OSError, ValueError, AttributeError, IndexError, RuntimeError):
        pass
    if not onto_has_head:  # HEAD is not an ancestor of REV: the run has commits of its own
        files += split_z(git(root, "diff", "--name-only", "-z", "--no-renames", mb_rev, head))
    return {p for p in files if not p.startswith(".superlite/")}


def _try(root: str | Path, args: list[str]) -> tuple[int, str]:  # (returncode, last stderr line) of one git call
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, (r.stderr.strip().splitlines() or [""])[-1]


def _restore_left_autostash(root: Path) -> None:  # git 2.43 stashes before the pre-rebase hook; its refusal leaves rebase-merge/ with only `autostash`
    d = root / git(root, "rev-parse", "--git-path", "rebase-merge").strip()  # an absolute path wins the join
    if (d / "head-name").exists():  # a real rebase in progress: not ours to touch
        return
    try:
        sha = (d / "autostash").read_text(encoding="utf-8").strip()
    except OSError:
        return
    if sha and _try(root, ["stash", "apply", sha])[0] == 0:  # the work tree is HEAD again, so the apply is clean
        shutil.rmtree(d, ignore_errors=True)


def refresh(root: str | Path, onto: str | None) -> int:  # move the run onto REV when safe, then report the trees; the exit code
    root = Path(root).resolve()
    try:
        head = git(root, "rev-parse", "--verify", "-q", "HEAD").strip()
    except RuntimeError:
        print("trees refresh: no HEAD to move", file=sys.stderr)
        return 2
    if onto is None:
        return _report(root)
    try:
        rev = git(root, "rev-parse", "--verify", "-q", f"{onto}^{{commit}}").strip()
    except RuntimeError:
        print(f"trees refresh: unknown revision {onto}", file=sys.stderr)
        return 2
    if _try(root, ["merge-base", "--is-ancestor", rev, head])[0] == 0:
        print(f"trees refresh: HEAD already contains {onto}")
        return _report(root)
    try:
        mb = git(root, "merge-base", head, rev).strip()
        incoming = set(split_z(git(root, "diff", "--name-only", "-z", "--no-renames", mb, rev)))
        ff = _try(root, ["merge-base", "--is-ancestor", head, rev])[0] == 0
        common = sorted(incoming & _run_files(root, mb, head, ff))
    except RuntimeError as e:
        print(f"trees refresh: cannot compare with {onto}: {e}; nothing moved", file=sys.stderr)
        return 3
    if common:
        print(f"trees refresh: refused, {onto} changes files of the run: {_some(common)}; move the run by hand", file=sys.stderr)
        return 2
    branch = _try(root, ["symbolic-ref", "--short", "-q", "HEAD"])
    name = git(root, "symbolic-ref", "--short", "-q", "HEAD").strip() if branch[0] == 0 else "HEAD"
    if ff:
        rc, err = _try(root, ["merge", "--ff-only", rev])
        kind = "fast-forward"
        n = ""  # only the rebase path counts commits
    else:
        if _try(root, ["diff", "--cached", "--quiet"])[0]:  # staged changes would come back unstaged
            print("trees refresh: refused, staged changes would come back unstaged after the rebase: commit or unstage them, then rerun", file=sys.stderr)
            return 2
        n = git(root, "rev-list", "--count", f"{rev}..{head}").strip()
        rc, err = _try(root, ["rebase", "--autostash", rev])
        kind = "rebase"
        if rc and _try(root, ["rebase", "--abort"])[0]:  # abort fails when git left no rebase to abort
            _restore_left_autostash(root)
    if rc:
        print(f"trees refresh: {kind} onto {onto} failed: {err}; nothing moved", file=sys.stderr)
        return 3
    new = git(root, "rev-parse", "HEAD").strip()
    if ff:
        print(f"trees refresh: fast-forwarded {name} {head[:7]} -> {new[:7]}")
    else:
        print(f"trees refresh: rebased {name} ({n} commits) onto {rev[:7]}")
    return _report(root)


def main(argv: list[str] | None = None) -> int:
    from superlite.gitops import autocommit  # lazy: run_tests imports this module
    from superlite.core import state  # lazy
    argv = list(sys.argv[1:] if argv is None else argv)
    rest, plan = autocommit.split_plan(argv)
    usage = "usage: trees.py clean | path Tn | refresh [--onto REV] [--plan P]"
    if plan == "":  # --plan without a value
        print(usage, file=sys.stderr)
        return 2
    root = (state.git_root(plan) or ".") if plan else state.default_root()
    if rest[:1] == ["clean"] and (len(rest) == 1 or rest[1] == "--module-cache-hours"):
        hours = None
        if len(rest) > 1:
            try:
                hours = float(rest[2]) if len(rest) == 3 else -1.0
            except ValueError:
                hours = -1.0
            if not hours >= 0:  # also NaN
                print("trees: --module-cache-hours needs a number of hours", file=sys.stderr)
                return 2
        print(f"removed {clean(root)}")
        n, freed = sweep_derived_data()
        if n:
            print(f"derived data: removed {n} orphaned folder(s), {freed / GIB:.1f} GB")
        if hours is not None:
            n, freed = prune_module_cache(hours)
            print(f"module cache: removed {n} entries older than {hours:g} h, {freed / GIB:.1f} GB")
        return 0
    if len(rest) == 2 and rest[0] == "path":
        print(tree_path(root, rest[1]).resolve())
        return 0
    if rest[:1] == ["refresh"] and (len(rest) == 1 or (len(rest) == 3 and rest[1] == "--onto" and not rest[2].startswith("-"))):
        return refresh(root, rest[2] if len(rest) == 3 else None)
    print(usage, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
