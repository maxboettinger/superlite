#!/usr/bin/env python3
"""Git plumbing for remote write workers: a start commit for a worker's tree, a snapshot of its result, and the three-state apply of that result into the local tree.

`start_commit` records base + the listed files as on disk + extra blobs under a ref; `snapshot` records the whole tree's working state (run at the tree's top; never `.superlite/`, which git's ignore rules keep out when it is ignored and an exclude pathspec keeps out otherwise)
as a commit on HEAD; `apply` copies the paths stop changed over start into the local tree when the local file still equals start (or already equals stop),
and writes nothing when any path conflicts; deletions run first, a file and a folder may swap, and a folder or file in the way that the deletions do not clear is a conflict. Every git call uses a temporary index and `timeout=30`; a failure is `RuntimeError(one line)`.
CLI: `remote_apply.py snapshot --ref R` prints the sha (exit 0) or one stderr line (exit 1).
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package
from superlite.core import git as core_git  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

TIMEOUT = 30
_IDENT = {"GIT_AUTHOR_NAME": "superlite", "GIT_AUTHOR_EMAIL": "superlite@localhost",
          "GIT_COMMITTER_NAME": "superlite", "GIT_COMMITTER_EMAIL": "superlite@localhost"}


def _git(cwd: str | Path, args: list[str], env_extra: dict[str, str] | None = None, data: bytes | None = None, check: bool = True) -> subprocess.CompletedProcess[bytes]:  # bytes out; RuntimeError on failure
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    env.update(env_extra or {})
    try:
        p = subprocess.run(["git", *args], cwd=cwd, env=env, input=data, capture_output=True, timeout=TIMEOUT)
    except (OSError, subprocess.SubprocessError) as e:
        raise RuntimeError(f"git {args[0]} failed: {type(e).__name__}") from None
    if p.returncode != 0 and check:
        err = p.stderr.decode("utf-8", "replace").strip().splitlines()
        raise RuntimeError(f"git {args[0]} failed: {err[-1] if err else p.returncode}")
    return p


def _out(cwd: str | Path, args: list[str], env_extra: dict[str, str] | None = None, data: bytes | None = None, check: bool = True) -> str:
    return _git(cwd, args, env_extra=env_extra, data=data, check=check).stdout.decode("utf-8", "replace").strip()


def _commit(cwd: str | Path, idx: str, parent: str, ref: str, msg: str) -> str:  # write-tree, commit-tree, update-ref with the temp index
    env = {"GIT_INDEX_FILE": idx, **_IDENT}
    tree = _out(cwd, ["write-tree"], env_extra=env)
    sha = _out(cwd, ["commit-tree", tree, "-p", parent, "-m", msg], env_extra=env)
    _git(cwd, ["update-ref", ref, sha])
    return sha


def start_commit(root: str | Path, base: str, files: list[str], blobs: Mapping[str, bytes], ref: str) -> str:
    with tempfile.TemporaryDirectory() as td:
        idx = str(Path(td) / "index")
        env = {"GIT_INDEX_FILE": idx}
        _git(root, ["read-tree", base], env_extra=env)
        for f in files:
            p = Path(root) / f
            if p.is_symlink():
                sha = _out(root, ["hash-object", "-w", "--stdin"], data=os.fsencode(os.readlink(p)))
                _git(root, ["update-index", "--add", "--cacheinfo", f"120000,{sha},{f}"], env_extra=env)
            elif p.is_file():
                sha = _out(root, ["hash-object", "-w", "--", f])
                mode = "100755" if os.access(p, os.X_OK) else "100644"
                _git(root, ["update-index", "--add", "--cacheinfo", f"{mode},{sha},{f}"], env_extra=env)
            else:
                _git(root, ["update-index", "--force-remove", "--", f], env_extra=env)
        for path, data in blobs.items():
            sha = _out(root, ["hash-object", "-w", "--stdin"], data=data)
            _git(root, ["update-index", "--add", "--cacheinfo", f"100644,{sha},{path}"], env_extra=env)
        return _commit(root, idx, base, ref, "superlite remote start")


def snapshot(tree: str | Path, ref: str) -> str:
    top, head = _out(tree, ["rev-parse", "--show-toplevel", "HEAD"]).splitlines()
    with tempfile.TemporaryDirectory() as td:
        idx = str(Path(td) / "index")
        env = {"GIT_INDEX_FILE": idx}
        ignored = _git(top, ["check-ignore", "--no-index", "-q", "--", ".superlite"], env_extra=env, check=False).returncode == 0
        _git(top, ["read-tree", head], env_extra=env)
        if ignored:
            _git(top, ["add", "-A", "--", "."], env_extra=env)
            _git(top, ["reset", "-q", head, "--", ".superlite"], env_extra=env)
        else:
            _git(top, ["add", "-A", "--", ".", ":(exclude).superlite"], env_extra=env)
        return _commit(top, idx, head, ref, "superlite remote stop")


def _blob(root: str | Path, rev: str, path: str) -> bytes | None:  # content of path at rev, None if absent
    p = _git(root, ["cat-file", "blob", f"{rev}:{path}"], check=False)
    return p.stdout if p.returncode == 0 else None


def _mode(root: str | Path, rev: str, path: str) -> str | None:  # mode of path at rev, None if absent
    out = _out(root, ["ls-tree", rev, "--", path])
    return out.split()[0] if out else None


def _in_way(root: str | Path, p: str, gone: set[str]) -> bool:  # a folder at p, or a file where one of its folders goes, unless the deletions GONE clear it: the write would fail midway
    if any(((at := Path(root) / q).is_symlink() or (at.exists() and not at.is_dir())) and q.as_posix() not in gone for q in list(Path(p).parents)[:-1]):  # any symlink: a write would go into its target; the root may be one
        return True  # before the folder check: entries reached through a link are never cleared
    lp = Path(root) / p
    if lp.is_dir() and not lp.is_symlink():
        inside = [x for x in lp.rglob("*") if x.is_symlink() or not x.is_dir()]
        return not inside or any(x.relative_to(root).as_posix() not in gone for x in inside)
    return False


def _judge(root: str | Path, path: str, new: bytes | None, mode: str | None, old: bytes | None, start_mode: str | None, gone: set[str]) -> str:  # "same" already there, "write" local is at start or already new, else "conflict"; never reads or writes through a symlink
    lp = Path(root) / path
    first = next((q for q in reversed(list(Path(path).parents)[:-1]) if (Path(root) / q).is_symlink()), None)  # the shallowest symlink parent: no write or deletion goes through a link; a path behind it is absent only when that link is deleted (or the path is a deletion), else it conflicts
    beyond = first is not None and (path in gone or first.as_posix() in gone)
    if first is not None and not beyond:  # the link stays: even equal bytes behind it are not this path's
        return "conflict"
    if beyond:
        local = None
    elif lp.is_symlink():
        local = os.fsencode(os.readlink(lp))
    else:
        local = lp.read_bytes() if lp.is_file() else None
    local_link = not beyond and lp.is_symlink()
    exec_ok, exec_start = True, True
    blocked = new is not None and not beyond and _in_way(root, path, gone)
    if new is not None and mode != "120000" and not beyond and lp.is_file() and not local_link:
        have = os.access(lp, os.X_OK)
        exec_ok = have == (mode == "100755")
        exec_start = start_mode is None or have == (start_mode == "100755")
    if local == new and (new is None or local_link == (mode == "120000")) and exec_ok:
        return "same"
    if local == new and (new is None or local_link == (mode == "120000")) and exec_start and not blocked:
        return "write"
    if local == old and (old is None or local_link == (start_mode == "120000")) and exec_start and not blocked:
        return "write"
    return "conflict"


def _put(lp: Path, data: bytes | None, mode: str | None) -> None:  # write data (None deletes) with the manifest's mode, 120000 a symlink
    if data is None:
        if lp.is_symlink() or lp.exists():
            lp.unlink()
        return
    lp.parent.mkdir(parents=True, exist_ok=True)
    if lp.is_dir() and not lp.is_symlink():  # the empty folders the deletions left; rmdir refuses anything else
        for x in [*sorted(lp.rglob("*"), reverse=True), lp]:
            x.rmdir()
    if lp.is_symlink() or (mode == "120000" and lp.is_file()):  # symlink() refuses an existing file
        lp.unlink()
    if mode == "120000":
        os.symlink(os.fsdecode(data), lp)
        return
    lp.write_bytes(data)
    lp.chmod(0o755 if mode == "100755" else 0o644)


def _write(writes: Iterable[tuple[Path, bytes | None, str | None]]) -> None:  # writes: (local path, data or None, mode); deletions first: a file may become a folder
    for lp, data, mode in sorted(writes, key=lambda w: w[1] is not None):
        _put(lp, data, mode)


def apply(root: str | Path, start: str, stop: str, allowed: list[str] | None) -> dict[str, list[str]]:
    raw = _git(root, ["diff-tree", "-r", "--no-renames", "--raw", "-z", start, stop]).stdout.decode("utf-8", "surrogateescape")
    parts = raw.split("\0")
    changes = []
    for i in range(0, len(parts) - 1, 2):
        meta = parts[i].lstrip(":").split()
        changes.append((parts[i + 1], meta[1], meta[4][0]))  # path, new mode, status
    applied, skipped, conflicts, writes = [], [], [], []
    gone = {p for p, _, st in changes if st == "D" and not (p.startswith(".superlite/") or (allowed is not None and not core_git.owns_match(p, allowed)))}  # the deletions apply writes
    for path, mode, status in changes:
        if path.startswith(".superlite/") or (allowed is not None and not core_git.owns_match(path, allowed)):
            skipped.append(path)
            continue
        new = None if status == "D" else _blob(root, stop, path)
        v = _judge(root, path, new, mode, _blob(root, start, path), _mode(root, start, path), gone)
        if v == "conflict":
            conflicts.append(path)
            continue
        if v == "write":
            writes.append((Path(root) / path, new, mode))
        applied.append(path)
    if conflicts:
        return {"applied": [], "skipped": skipped, "conflicts": conflicts}
    _write(writes)
    return {"applied": applied, "skipped": skipped, "conflicts": conflicts}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="remote_apply.py",
                                 epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("snapshot")
    sp.add_argument("--ref", required=True)
    ap.add_argument("--plan", help="accepted and ignored (#336)")
    for sp in dict.fromkeys(sub.choices.values()):
        if "--plan" not in sp._option_string_actions:
            sp.add_argument("--plan", default=argparse.SUPPRESS, help="accepted and ignored (#336)")
    a = ap.parse_args(argv)
    try:
        print(snapshot(os.getcwd(), a.ref))
    except RuntimeError as e:
        print(str(e).splitlines()[0], file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
