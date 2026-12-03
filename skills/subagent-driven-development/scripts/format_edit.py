#!/usr/bin/env python3
"""Undo the format step's edits to files the run does not own (#1247).

    format_edit.py start [--plan P] | restore [--plan P]

`start` records the dirty files, each with a content hash, in `.superlite/format-edits.json` (an earlier record is replaced).
`restore` compares: a file a plan task owns, claims or the run changed is kept; a file already dirty at `start` with another
content is left; any other changed file goes back to HEAD (a new untracked file is deleted). `.superlite/` is never touched.
Errors: `format_edit: <reason>` on stderr, exit 2; exit 1 when a file was left. Stdlib only.
"""
# Complexity notation:
#   d = dirty files, n = tasks in the plan, f = files in the run's diff
from __future__ import annotations  # O(1)

import hashlib  # O(1)
import json  # O(1)
import os  # O(1)
import subprocess  # O(1)
import sys  # O(1)
import time  # O(1)
from pathlib import Path  # O(1)
from collections.abc import Sequence  # O(1)
from typing import Any  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import commit_task  # noqa: E402 | O(1)
import next_tasks as nt  # noqa: E402 | O(1)
import run_tests  # noqa: E402 | O(1)
import state  # noqa: E402 | O(1)

USAGE = "usage: sl format_edit start [--plan P] | restore [--plan P]"  # O(1)
FILE = "format-edits.json"  # O(1)


def _fail(msg: str) -> int:  # O(1)
    print(f"format_edit: {msg}", file=sys.stderr)  # O(1)
    return 2  # O(1)


def _git(root: str | Path, *args: str) -> subprocess.CompletedProcess[str]:  # O(1) + spawn
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)  # O(1) + spawn


def _out(root: str | Path, *args: str) -> str:  # O(output) + spawn: stdout of a git read; a failure raises, since an empty answer would restore or forget files
    r = _git(root, *args)  # O(1) + spawn
    if r.returncode:  # O(1)
        raise RuntimeError(f"git {args[0]} failed: {r.stderr.strip()}")  # O(1)
    return r.stdout  # O(1)


def _hash(path: str | Path) -> str | None:  # O(size) sha256 of the bytes, of `link:` + target for a symlink, None when missing
    p = Path(path)  # O(1)
    try:  # O(1)
        if p.is_symlink():  # O(1)
            return hashlib.sha256(("link:" + os.readlink(p)).encode("utf-8", "surrogateescape")).hexdigest()  # O(1)
        return hashlib.sha256(p.read_bytes()).hexdigest()  # O(size)
    except OSError:  # O(1)
        return None  # O(1)


def _dirty(root: str | Path) -> dict[str, str]:  # O(d + spawn) {path: porcelain code}, `.superlite` left out
    text = _out(root, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames")  # O(1) + spawn
    out = {}  # O(1)
    for ent in text.split("\0"):  # O(d) iterations
        if len(ent) < 4:  # O(1)
            continue  # O(1)
        path = ent[3:]  # O(1)
        if path == ".superlite" or path.startswith(".superlite/"):  # O(1)
            continue  # O(1)
        out[path] = ent[:2]  # O(1)
    return out  # O(1)


def _read(sd: str | Path) -> dict[str, Any] | None:  # O(file) the record, None when absent or unreadable
    try:  # O(1)
        data = json.loads((Path(sd) / FILE).read_text(encoding="utf-8"))  # O(file)
    except (OSError, ValueError):  # O(1)
        return None  # O(1)
    return data if isinstance(data, dict) and isinstance(data.get("dirty"), dict) else None  # O(1)


def _plan_file(sd: str | Path, plan: str | None) -> str | None:  # O(file) the plan path: P when a file, else stable.json's plan, else None
    if plan and Path(plan).is_file():  # O(1)
        return str(plan)  # O(1)
    try:  # O(1)
        got = json.loads((Path(sd) / "stable.json").read_text(encoding="utf-8")).get("plan")  # O(file)
    except (OSError, ValueError, AttributeError):  # O(1)
        return None  # O(1)
    return got if isinstance(got, str) and got and Path(got).is_file() else None  # O(1)


def _owners(sd: str | Path, planfile: str | None) -> dict[str, list[str]]:  # O(n + c) {task id: owns entries}
    if not planfile:  # O(1)
        return {}  # O(1)
    try:  # O(1)
        info = nt.parse_plan(planfile)  # O(L)
    except (OSError, ValueError):  # O(1)
        return {}  # O(1)
    commit_task.add_also_owns(info, Path(sd) / "progress.md")  # O(c + o)
    return {tid: t["owns"] for tid, t in info.items()}  # parse_owns already dropped notes; a claimed name may hold ` (` | O(n)


def _start(root: Path, sd: Path) -> int:  # O(d)
    dirty = {p: _hash(Path(root) / p) for p in _dirty(root)}  # O(d*size)
    Path(sd).mkdir(parents=True, exist_ok=True)  # O(1)
    (Path(sd) / FILE).write_text(json.dumps({"started": time.time(), "dirty": dirty}, indent=1, sort_keys=True), encoding="utf-8")  # O(d)
    print(f"format_edit: recorded {len(dirty)} dirty files")  # O(1)
    return 0  # O(1)


def _restore(root: Path, sd: Path, plan: str | None) -> int:  # O(d*(n + spawn) + f)
    rec = _read(sd)  # O(file)
    if rec is None:  # O(1)
        return _fail("no baseline recorded; run sl format_edit start before the format command")  # O(1)
    before = rec["dirty"]  # O(1)
    planfile = _plan_file(sd, plan)  # O(file)
    owners = _owners(sd, planfile)  # O(n + c)
    base, _ = run_tests.base_commit_of(root)  # O(1) + spawns
    diff = set()  # O(1)
    if base:  # O(1)
        diff = {p for p in _out(root, "diff", "--name-only", "-z", base, "HEAD").split("\0") if p}  # O(f) + spawn
    lines, ids = [], set()  # O(1)
    n = {"restored": 0, "removed": 0, "kept": 0, "left": 0}  # O(1)
    now = _dirty(root)  # O(d + spawn)
    for path in sorted(set(now) | set(before)):  # a recorded file the format run made clean or deleted is seen too | O(d log d) iterations
        code = now.get(path)  # None: no longer dirty | O(1)
        who = sorted(t for t, owns in owners.items() if nt.owns_match(path, owns))  # O(n*o)
        if code is None and (who or path in diff):  # a run file with nothing to commit | O(1)
            continue  # O(1)
        if who:  # O(1)
            lines.append(f"kept {path} ({','.join(who)})")  # O(1)
            ids.update(who)  # O(1)
            n["kept"] += 1  # O(1)
        elif path in diff:  # O(1)
            lines.append(f"kept {path} (run file)")  # O(1)
            n["kept"] += 1  # O(1)
        elif path in before:  # O(1)
            if before[path] != _hash(Path(root) / path):  # O(size)
                lines.append(f"left {path}: dirty before the format step")  # O(1)
                n["left"] += 1  # O(1)
        elif code == "??":  # O(1)
            try:  # O(1)
                (Path(root) / path).unlink()  # O(1)
            except OSError as e:  # a new nested repository shows as one folder entry | O(1)
                return _fail(f"cannot remove {path}: {e.strerror}")  # O(1)
            lines.append(f"removed {path}")  # O(1)
            n["removed"] += 1  # O(1)
        else:  # O(1)
            r = _git(root, "checkout", "HEAD", "--", f":(literal){path}")  # `[id]` in a name is no glob | O(1) + spawn
            if r.returncode:  # O(1)
                return _fail(f"cannot restore {path}: {r.stderr.strip()}")  # O(1)
            lines.append(f"restored {path}")  # O(1)
            n["restored"] += 1  # O(1)
    if ids:  # O(1)
        lines.append(f"next: commit_task {' '.join(sorted(ids))} --plan {planfile}")  # O(t)
    lines.append(f"format_edit: restored {n['restored']}, removed {n['removed']}, kept {n['kept']}, left {n['left']}")  # O(1)
    print("\n".join(lines))  # O(d)
    (Path(sd) / FILE).unlink()  # O(1)
    return 1 if n["left"] else 0  # O(1)


def main(argv: Sequence[str] | None = None) -> int:  # O(d*(n + spawn))
    args = list(sys.argv[1:] if argv is None else argv)  # O(k)
    if args and args[0] in ("--help", "-h"):  # O(1)
        print(USAGE)  # O(1)
        return 0  # O(1)
    if not args or args[0] not in ("start", "restore"):  # O(1)
        print(USAGE, file=sys.stderr)  # O(1)
        return 2  # O(1)
    cmd, rest, plan = args[0], args[1:], None  # O(1)
    if "--plan" in rest:  # O(k)
        i = rest.index("--plan")  # O(k)
        plan = rest[i + 1] if i + 1 < len(rest) else None  # O(1)
        rest = rest[:i] + rest[i + 2:]  # O(k)
    if rest or ("--plan" in args and not plan):  # O(1)
        print(USAGE, file=sys.stderr)  # O(1)
        return 2  # O(1)
    root = state.git_root(".")  # O(d)
    if root is None:  # O(1)
        return _fail("not inside a git repository")  # O(1)
    sd = state.for_plan(plan) if plan else state.resolve(strict=False)  # O(d)
    if not sd.is_absolute():  # O(1)
        sd = root / sd  # O(1)
    try:  # O(1)
        return _start(root, sd) if cmd == "start" else _restore(root, sd, plan)  # O(d*(n + spawn))
    except RuntimeError as e:  # a failed git read: nothing recorded or changed | O(1)
        return _fail(str(e))  # O(1)


if __name__ == "__main__":  # O(1)
    sys.exit(main())  # O(1)
