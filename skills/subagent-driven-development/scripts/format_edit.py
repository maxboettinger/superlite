#!/usr/bin/env python3
"""Undo the format step's edits to files the run does not own (#1247).

    format_edit.py start [--plan P] | restore [--plan P]

`start` records the dirty files, each with a content hash, in `.superlite/format-edits.json` (an earlier record is replaced).
`restore` compares: a file a plan task owns, claims or the run changed is kept; a file already dirty at `start` with another
content is left; any other changed file goes back to HEAD (a new untracked file is deleted). `.superlite/` is never touched.
Errors: `format_edit: <reason>` on stderr, exit 2; exit 1 when a file was left. Stdlib only.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from collections.abc import Sequence
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import commit_task  # noqa: E402
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package
from superlite.core import git as core_git  # noqa: E402
from superlite.core import plan as core_plan  # noqa: E402
import run_tests  # noqa: E402
import state  # noqa: E402

USAGE = "usage: sl format_edit start [--plan P] | restore [--plan P]"
FILE = "format-edits.json"


def _fail(msg: str) -> int:
    print(f"format_edit: {msg}", file=sys.stderr)
    return 2


def _git(root: str | Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)


def _out(root: str | Path, *args: str) -> str:  # spawn: stdout of a git read; a failure raises, since an empty answer would restore or forget files
    r = _git(root, *args)
    if r.returncode:
        raise RuntimeError(f"git {args[0]} failed: {r.stderr.strip()}")
    return r.stdout


def _hash(path: str | Path) -> str | None:  # sha256 of the bytes, of `link:` + target for a symlink, None when missing
    p = Path(path)
    try:
        if p.is_symlink():
            return hashlib.sha256(("link:" + os.readlink(p)).encode("utf-8", "surrogateescape")).hexdigest()
        return hashlib.sha256(p.read_bytes()).hexdigest()
    except OSError:
        return None


def _dirty(root: str | Path) -> dict[str, str]:  # {path: porcelain code}, `.superlite` left out
    text = _out(root, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames")
    out = {}
    for ent in text.split("\0"):
        if len(ent) < 4:
            continue
        path = ent[3:]
        if path == ".superlite" or path.startswith(".superlite/"):
            continue
        out[path] = ent[:2]
    return out


def _read(sd: str | Path) -> dict[str, Any] | None:  # the record, None when absent or unreadable
    try:
        data = json.loads((Path(sd) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("dirty"), dict) else None


def _plan_file(sd: str | Path, plan: str | None) -> str | None:  # the plan path: P when a file, else stable.json's plan, else None
    if plan and Path(plan).is_file():
        return str(plan)
    try:
        got = json.loads((Path(sd) / "stable.json").read_text(encoding="utf-8")).get("plan")
    except (OSError, ValueError, AttributeError):
        return None
    return got if isinstance(got, str) and got and Path(got).is_file() else None


def _owners(sd: str | Path, planfile: str | None) -> dict[str, list[str]]:  # {task id: owns entries}
    if not planfile:
        return {}
    try:
        info = core_plan.parse_plan(planfile)
    except (OSError, ValueError):
        return {}
    commit_task.add_also_owns(info, Path(sd) / "progress.md")
    return {tid: t["owns"] for tid, t in info.items()}  # parse_owns already dropped notes; a claimed name may hold ` (`


def _start(root: Path, sd: Path) -> int:
    dirty = {p: _hash(Path(root) / p) for p in _dirty(root)}
    Path(sd).mkdir(parents=True, exist_ok=True)
    (Path(sd) / FILE).write_text(json.dumps({"started": time.time(), "dirty": dirty}, indent=1, sort_keys=True), encoding="utf-8")
    print(f"format_edit: recorded {len(dirty)} dirty files")
    return 0


def _restore(root: Path, sd: Path, plan: str | None) -> int:
    rec = _read(sd)
    if rec is None:
        return _fail("no baseline recorded; run sl format_edit start before the format command")
    before = rec["dirty"]
    planfile = _plan_file(sd, plan)
    owners = _owners(sd, planfile)
    base, _ = run_tests.base_commit_of(root)
    diff = set()
    if base:
        diff = {p for p in _out(root, "diff", "--name-only", "-z", base, "HEAD").split("\0") if p}
    lines, ids = [], set()
    n = {"restored": 0, "removed": 0, "kept": 0, "left": 0}
    now = _dirty(root)
    for path in sorted(set(now) | set(before)):  # a recorded file the format run made clean or deleted is seen too
        code = now.get(path)  # None: no longer dirty
        who = sorted(t for t, owns in owners.items() if core_git.owns_match(path, owns))
        if code is None and (who or path in diff):  # a run file with nothing to commit
            continue
        if who:
            lines.append(f"kept {path} ({','.join(who)})")
            ids.update(who)
            n["kept"] += 1
        elif path in diff:
            lines.append(f"kept {path} (run file)")
            n["kept"] += 1
        elif path in before:
            if before[path] != _hash(Path(root) / path):
                lines.append(f"left {path}: dirty before the format step")
                n["left"] += 1
        elif code == "??":
            try:
                (Path(root) / path).unlink()
            except OSError as e:  # a new nested repository shows as one folder entry
                return _fail(f"cannot remove {path}: {e.strerror}")
            lines.append(f"removed {path}")
            n["removed"] += 1
        else:
            r = _git(root, "checkout", "HEAD", "--", f":(literal){path}")  # `[id]` in a name is no glob
            if r.returncode:
                return _fail(f"cannot restore {path}: {r.stderr.strip()}")
            lines.append(f"restored {path}")
            n["restored"] += 1
    if ids:
        lines.append(f"next: commit_task {' '.join(sorted(ids))} --plan {planfile}")
    lines.append(f"format_edit: restored {n['restored']}, removed {n['removed']}, kept {n['kept']}, left {n['left']}")
    print("\n".join(lines))
    (Path(sd) / FILE).unlink()
    return 1 if n["left"] else 0


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in ("--help", "-h"):
        print(USAGE)
        return 0
    if not args or args[0] not in ("start", "restore"):
        print(USAGE, file=sys.stderr)
        return 2
    cmd, rest, plan = args[0], args[1:], None
    if "--plan" in rest:
        i = rest.index("--plan")
        plan = rest[i + 1] if i + 1 < len(rest) else None
        rest = rest[:i] + rest[i + 2:]
    if rest or ("--plan" in args and not plan):
        print(USAGE, file=sys.stderr)
        return 2
    root = state.git_root(".")
    if root is None:
        return _fail("not inside a git repository")
    sd = state.for_plan(plan) if plan else state.resolve(strict=False)
    if not sd.is_absolute():
        sd = root / sd
    try:
        return _start(root, sd) if cmd == "start" else _restore(root, sd, plan)
    except RuntimeError as e:  # a failed git read: nothing recorded or changed
        return _fail(str(e))


if __name__ == "__main__":
    sys.exit(main())
