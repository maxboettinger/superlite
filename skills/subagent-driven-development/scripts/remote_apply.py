#!/usr/bin/env python3
"""Git plumbing for remote write workers: a start commit for a worker's tree, a snapshot of its result, and the three-state apply of that result into the local tree.

`start_commit` records base + the listed files as on disk + extra blobs under a ref; `snapshot` records the whole tree's working state (run at the tree's top; never `.superlite/`, which git's ignore rules keep out when it is ignored and an exclude pathspec keeps out otherwise)
as a commit on HEAD; `apply` copies the paths stop changed over start into the local tree when the local file still equals start (or already equals stop),
and writes nothing when any path conflicts; deletions run first, a file and a folder may swap, and a folder or file in the way that the deletions do not clear is a conflict. Every git call uses a temporary index and `timeout=30`; a failure is `RuntimeError(one line)`.
CLI: `remote_apply.py snapshot --ref R` prints the sha (exit 0) or one stderr line (exit 1).
"""
# Complexity notation:
# f = files, p = changed paths, b = bytes of content
from __future__ import annotations  # O(1)

import argparse  # O(1)
import os  # O(1)
import subprocess  # O(1)
import sys  # O(1)
import tempfile  # O(1)
from pathlib import Path  # O(1)
from typing import TYPE_CHECKING  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import next_tasks  # noqa: E402 | O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Iterable, Mapping  # O(1)

TIMEOUT = 30  # O(1)
_IDENT = {"GIT_AUTHOR_NAME": "superlite", "GIT_AUTHOR_EMAIL": "superlite@localhost",
          "GIT_COMMITTER_NAME": "superlite", "GIT_COMMITTER_EMAIL": "superlite@localhost"}  # O(1)


def _git(cwd: str | Path, args: list[str], env_extra: dict[str, str] | None = None, data: bytes | None = None, check: bool = True) -> subprocess.CompletedProcess[bytes]:  # O(b) | bytes out; RuntimeError on failure
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}  # O(env)
    env.update(env_extra or {})  # O(1)
    try:  # O(1)
        p = subprocess.run(["git", *args], cwd=cwd, env=env, input=data, capture_output=True, timeout=TIMEOUT)  # O(b)
    except (OSError, subprocess.SubprocessError) as e:  # O(1)
        raise RuntimeError(f"git {args[0]} failed: {type(e).__name__}") from None  # O(1)
    if p.returncode != 0 and check:  # O(1)
        err = p.stderr.decode("utf-8", "replace").strip().splitlines()  # O(b)
        raise RuntimeError(f"git {args[0]} failed: {err[-1] if err else p.returncode}")  # O(1)
    return p  # O(1)


def _out(cwd: str | Path, args: list[str], env_extra: dict[str, str] | None = None, data: bytes | None = None, check: bool = True) -> str:  # O(b)
    return _git(cwd, args, env_extra=env_extra, data=data, check=check).stdout.decode("utf-8", "replace").strip()  # O(b)


def _commit(cwd: str | Path, idx: str, parent: str, ref: str, msg: str) -> str:  # O(f) | write-tree, commit-tree, update-ref with the temp index
    env = {"GIT_INDEX_FILE": idx, **_IDENT}  # O(1)
    tree = _out(cwd, ["write-tree"], env_extra=env)  # O(f)
    sha = _out(cwd, ["commit-tree", tree, "-p", parent, "-m", msg], env_extra=env)  # O(1)
    _git(cwd, ["update-ref", ref, sha])  # O(1)
    return sha  # O(1)


def start_commit(root: str | Path, base: str, files: list[str], blobs: Mapping[str, bytes], ref: str) -> str:  # O(f + b)
    with tempfile.TemporaryDirectory() as td:  # O(1)
        idx = str(Path(td) / "index")  # O(1)
        env = {"GIT_INDEX_FILE": idx}  # O(1)
        _git(root, ["read-tree", base], env_extra=env)  # O(tree)
        for f in files:  # O(f) iterations
            p = Path(root) / f  # O(1)
            if p.is_symlink():  # O(1)
                sha = _out(root, ["hash-object", "-w", "--stdin"], data=os.fsencode(os.readlink(p)))  # O(b)
                _git(root, ["update-index", "--add", "--cacheinfo", f"120000,{sha},{f}"], env_extra=env)  # O(1)
            elif p.is_file():  # O(1)
                sha = _out(root, ["hash-object", "-w", "--", f])  # O(b)
                mode = "100755" if os.access(p, os.X_OK) else "100644"  # O(1)
                _git(root, ["update-index", "--add", "--cacheinfo", f"{mode},{sha},{f}"], env_extra=env)  # O(1)
            else:  # O(1)
                _git(root, ["update-index", "--force-remove", "--", f], env_extra=env)  # O(1)
        for path, data in blobs.items():  # O(blobs) iterations
            sha = _out(root, ["hash-object", "-w", "--stdin"], data=data)  # O(b)
            _git(root, ["update-index", "--add", "--cacheinfo", f"100644,{sha},{path}"], env_extra=env)  # O(1)
        return _commit(root, idx, base, ref, "superlite remote start")  # O(f)


def snapshot(tree: str | Path, ref: str) -> str:  # O(f + b)
    top, head = _out(tree, ["rev-parse", "--show-toplevel", "HEAD"]).splitlines()  # O(1)
    with tempfile.TemporaryDirectory() as td:  # O(1)
        idx = str(Path(td) / "index")  # O(1)
        env = {"GIT_INDEX_FILE": idx}  # O(1)
        ignored = _git(top, ["check-ignore", "--no-index", "-q", "--", ".superlite"], env_extra=env, check=False).returncode == 0  # O(1)
        _git(top, ["read-tree", head], env_extra=env)  # O(tree)
        if ignored:  # O(1)
            _git(top, ["add", "-A", "--", "."], env_extra=env)  # O(f + b)
            _git(top, ["reset", "-q", head, "--", ".superlite"], env_extra=env)  # O(1)
        else:  # O(1)
            _git(top, ["add", "-A", "--", ".", ":(exclude).superlite"], env_extra=env)  # O(f + b)
        return _commit(top, idx, head, ref, "superlite remote stop")  # O(f)


def _blob(root: str | Path, rev: str, path: str) -> bytes | None:  # O(b) | content of path at rev, None if absent
    p = _git(root, ["cat-file", "blob", f"{rev}:{path}"], check=False)  # O(b)
    return p.stdout if p.returncode == 0 else None  # O(1)


def _mode(root: str | Path, rev: str, path: str) -> str | None:  # O(1) | mode of path at rev, None if absent
    out = _out(root, ["ls-tree", rev, "--", path])  # O(1)
    return out.split()[0] if out else None  # O(1)


def _in_way(root: str | Path, p: str, gone: set[str]) -> bool:  # a folder at p, or a file where one of its folders goes, unless the deletions GONE clear it: the write would fail midway | O(e + depth)
    if any(((at := Path(root) / q).is_symlink() or (at.exists() and not at.is_dir())) and q.as_posix() not in gone for q in list(Path(p).parents)[:-1]):  # any symlink: a write would go into its target; the root may be one | O(depth)
        return True  # before the folder check: entries reached through a link are never cleared | O(1)
    lp = Path(root) / p  # O(1)
    if lp.is_dir() and not lp.is_symlink():  # O(1)
        inside = [x for x in lp.rglob("*") if x.is_symlink() or not x.is_dir()]  # O(e)
        return not inside or any(x.relative_to(root).as_posix() not in gone for x in inside)  # O(e)
    return False  # O(1)


def _judge(root: str | Path, path: str, new: bytes | None, mode: str | None, old: bytes | None, start_mode: str | None, gone: set[str]) -> str:  # "same" already there, "write" local is at start or already new, else "conflict"; never reads or writes through a symlink | O(b + e + depth)
    lp = Path(root) / path  # O(1)
    first = next((q for q in reversed(list(Path(path).parents)[:-1]) if (Path(root) / q).is_symlink()), None)  # the shallowest symlink parent: no write or deletion goes through a link; a path behind it is absent only when that link is deleted (or the path is a deletion), else it conflicts | O(depth)
    beyond = first is not None and (path in gone or first.as_posix() in gone)  # O(1)
    if first is not None and not beyond:  # the link stays: even equal bytes behind it are not this path's | O(1)
        return "conflict"  # O(1)
    if beyond:  # O(1)
        local = None  # O(1)
    elif lp.is_symlink():  # O(1)
        local = os.fsencode(os.readlink(lp))  # O(b)
    else:  # O(1)
        local = lp.read_bytes() if lp.is_file() else None  # O(b)
    local_link = not beyond and lp.is_symlink()  # O(1)
    exec_ok, exec_start = True, True  # O(1)
    blocked = new is not None and not beyond and _in_way(root, path, gone)  # O(e + depth)
    if new is not None and mode != "120000" and not beyond and lp.is_file() and not local_link:  # O(1)
        have = os.access(lp, os.X_OK)  # O(1)
        exec_ok = have == (mode == "100755")  # O(1)
        exec_start = start_mode is None or have == (start_mode == "100755")  # O(1)
    if local == new and (new is None or local_link == (mode == "120000")) and exec_ok:  # O(b)
        return "same"  # O(1)
    if local == new and (new is None or local_link == (mode == "120000")) and exec_start and not blocked:  # O(b)
        return "write"  # O(1)
    if local == old and (old is None or local_link == (start_mode == "120000")) and exec_start and not blocked:  # O(b)
        return "write"  # O(1)
    return "conflict"  # O(1)


def _put(lp: Path, data: bytes | None, mode: str | None) -> None:  # write data (None deletes) with the manifest's mode, 120000 a symlink | O(b)
    if data is None:  # O(1)
        if lp.is_symlink() or lp.exists():  # O(1)
            lp.unlink()  # O(1)
        return  # O(1)
    lp.parent.mkdir(parents=True, exist_ok=True)  # O(1)
    if lp.is_dir() and not lp.is_symlink():  # the empty folders the deletions left; rmdir refuses anything else | O(e log e)
        for x in [*sorted(lp.rglob("*"), reverse=True), lp]:  # O(e log e)
            x.rmdir()  # O(1)
    if lp.is_symlink() or (mode == "120000" and lp.is_file()):  # symlink() refuses an existing file | O(1)
        lp.unlink()  # O(1)
    if mode == "120000":  # O(1)
        os.symlink(os.fsdecode(data), lp)  # O(1)
        return  # O(1)
    lp.write_bytes(data)  # O(b)
    lp.chmod(0o755 if mode == "100755" else 0o644)  # O(1)


def _write(writes: Iterable[tuple[Path, bytes | None, str | None]]) -> None:  # writes: (local path, data or None, mode); deletions first: a file may become a folder | O(p log p + p * b)
    for lp, data, mode in sorted(writes, key=lambda w: w[1] is not None):  # O(p log p)
        _put(lp, data, mode)  # O(b)


def apply(root: str | Path, start: str, stop: str, allowed: list[str] | None) -> dict[str, list[str]]:  # O(p * b)
    raw = _git(root, ["diff-tree", "-r", "--no-renames", "--raw", "-z", start, stop]).stdout.decode("utf-8", "surrogateescape")  # O(p)
    parts = raw.split("\0")  # O(p)
    changes = []  # O(1)
    for i in range(0, len(parts) - 1, 2):  # O(p) iterations
        meta = parts[i].lstrip(":").split()  # O(1)
        changes.append((parts[i + 1], meta[1], meta[4][0]))  # path, new mode, status | O(1)
    applied, skipped, conflicts, writes = [], [], [], []  # O(1)
    gone = {p for p, _, st in changes if st == "D" and not (p.startswith(".superlite/") or (allowed is not None and not next_tasks.owns_match(p, allowed)))}  # the deletions apply writes | O(p * f)
    for path, mode, status in changes:  # O(p) iterations
        if path.startswith(".superlite/") or (allowed is not None and not next_tasks.owns_match(path, allowed)):  # O(f)
            skipped.append(path)  # O(1)
            continue  # O(1)
        new = None if status == "D" else _blob(root, stop, path)  # O(b)
        v = _judge(root, path, new, mode, _blob(root, start, path), _mode(root, start, path), gone)  # O(b + e + depth)
        if v == "conflict":  # O(1)
            conflicts.append(path)  # O(1)
            continue  # O(1)
        if v == "write":  # O(1)
            writes.append((Path(root) / path, new, mode))  # O(1)
        applied.append(path)  # O(1)
    if conflicts:  # O(1)
        return {"applied": [], "skipped": skipped, "conflicts": conflicts}  # O(1)
    _write(writes)  # O(p log p + p * b)
    return {"applied": applied, "skipped": skipped, "conflicts": conflicts}  # O(1)


def main(argv: list[str] | None = None) -> int:  # O(f + b)
    ap = argparse.ArgumentParser(prog="remote_apply.py",
                                 epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")  # O(1)
    sub = ap.add_subparsers(dest="cmd", required=True)  # O(1)
    sp = sub.add_parser("snapshot")  # O(1)
    sp.add_argument("--ref", required=True)  # O(1)
    ap.add_argument("--plan", help="accepted and ignored (#336)")  # O(1)
    for sp in dict.fromkeys(sub.choices.values()):  # O(s)
        if "--plan" not in sp._option_string_actions:  # O(1)
            sp.add_argument("--plan", default=argparse.SUPPRESS, help="accepted and ignored (#336)")  # O(1)
    a = ap.parse_args(argv)  # O(1)
    try:  # O(1)
        print(snapshot(os.getcwd(), a.ref))  # O(f + b)
    except RuntimeError as e:  # O(1)
        print(str(e).splitlines()[0], file=sys.stderr)  # O(1)
        return 1  # O(1)
    return 0  # O(1)


if __name__ == "__main__":  # O(1)
    sys.exit(main())  # O(1)
