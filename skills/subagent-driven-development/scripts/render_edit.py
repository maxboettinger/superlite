#!/usr/bin/env python3
"""Record a lead's throwaway render-check edits so the guard allows them until they are restored.

    render_edit.py start F [F ...] [--plan P] | restore [F ...] | status | verify [--plan P]

`start` records each file in `.superlite/render-edits.json` (the guard then allows edits to it); it refuses a file
with uncommitted changes, one a plan task owns, one outside the run root and a protected `.superlite` file.
`restore` puts the files back to HEAD (a file that did not exist is deleted) and drops them from the record.
`status` lists the applied files, exit 1 when any.
`verify` asks git with the file list `maxapp remote` ships (`ls-files --cached --others --exclude-standard`) and prints one line
per applied file: `sent F`, `absent F` or `not sent F: ignored by <source>:<line>:<pattern>`; exit 1 when any is not sent. Errors: `render_edit: <reason>` on stderr, exit 2. Stdlib only.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from collections.abc import Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package
from superlite.core import git as core_git  # noqa: E402
from superlite.core import plan as core_plan  # noqa: E402
import state  # noqa: E402

USAGE = "usage: sl render_edit start F [F ...] [--plan P] | restore [F ...] | status | verify [--plan P]"
FILE = "render-edits.json"


def _fail(msg: str) -> int:
    print(f"render_edit: {msg}", file=sys.stderr)
    return 2


def _read(sd: str | Path) -> dict[str, Any]:  # the record, {} when absent or unreadable
    try:
        data = json.loads((Path(sd) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) and isinstance(data.get("files"), dict) else {}


def applied(sd: str | Path) -> list[str]:  # the root-relative files whose render edit is recorded and not yet restored
    return sorted(_read(sd).get("files", {}))


def _write(sd: str | Path, data: dict[str, Any]) -> None:
    (Path(sd) / FILE).write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")


def _git(root: str | Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)


def _rel(root: Path, raw: str) -> str | None:  # the root-relative posix path, None when it leaves the root
    p = Path(os.path.normpath(Path(root) / raw))
    try:
        return p.relative_to(root).as_posix()
    except ValueError:
        return None


def _owner(sd: str | Path, plan: str | Path | None, rel: str) -> str | None:  # the id of a task whose Owns names rel, else None
    if not plan:
        try:
            plan = json.loads((Path(sd) / "stable.json").read_text(encoding="utf-8")).get("plan")
        except (OSError, ValueError, AttributeError):
            plan = None
    if not plan:
        return None
    try:
        loaded = core_plan.Plan.load(str(plan))
    except core_plan.PlanError:
        return None
    for t in loaded.tasks:
        if core_git.owns_match(rel, [o.split(" (")[0].strip() for o in t.owns]):  # folder and glob entries too
            return t.id
    return None


def _start(root: Path, sd: Path, files: list[str], plan: str | None) -> int:
    data: dict[str, Any] = _read(sd) or {"files": {}}
    new = {}
    if not data["files"]:
        data.pop("started", None)  # a fresh run, not the stale one
    for raw in files:
        rel = _rel(root, raw)
        if rel is None:
            return _fail(f"{raw} is outside the run root")
        if rel == ".superlite" or rel.startswith(".superlite/"):
            return _fail(f"{rel} is a protected file")
        if rel in data["files"]:
            continue
        who = _owner(sd, plan, rel)
        if who:
            return _fail(f"{rel} is owned by {who}; edit it through its task")
        lp = Path(root) / rel
        if lp.is_symlink() or (lp.exists() and lp.stat().st_nlink > 1):
            return _fail(f"{rel} is a link; edit the real file")
        if _git(root, "status", "--porcelain", "--", rel).stdout.strip():
            return _fail(f"{rel} has uncommitted changes; commit or revert them first")
        new[rel] = {"existed": (Path(root) / rel).exists()}
    if not new:
        return 0
    data["files"].update(new)
    data.setdefault("started", time.time())
    Path(sd).mkdir(parents=True, exist_ok=True)
    _write(sd, data)
    for rel in sorted(new):
        print(f"recorded {rel}")
    return 0


def _restore(root: Path, sd: Path, files: list[str]) -> int:
    data = _read(sd)
    have = data.get("files", {})
    names = [rel for rel in (_rel(root, f) for f in files) if rel is not None and rel in have] if files else sorted(have)
    for rel in names:
        path = Path(root) / rel
        if have[rel].get("existed"):
            r = _git(root, "checkout", "HEAD", "--", rel)
            if r.returncode:
                _write(sd, data)  # keep what was already restored
                return _fail(f"cannot restore {rel}: {r.stderr.strip()}")
        elif path.exists():
            path.unlink()
        del have[rel]
        print(f"restored {rel}")
    if names:
        _write(sd, data)
    return 0


def _gitb(root: Path, *args: str | bytes, stdin: bytes | None = None) -> subprocess.CompletedProcess[bytes]:  # spawn, bytes mode: git's NUL output stays untranslated
    return subprocess.run(["git", "-C", str(root), *args], input=stdin, capture_output=True)


def _fields(out: bytes) -> list[str]:  # the NUL-separated fields of git's output as str
    return [os.fsdecode(x) for x in out.split(b"\0")]


def verify(root: Path, sd: Path) -> int:  # print whether each recorded file reaches a `maxapp remote` run, 1 when any does not
    files = applied(sd)
    if not files:
        if (Path(sd) / FILE).exists() and not _read(sd):
            return _fail(f"cannot read {Path(sd) / FILE}; fix or remove it")
        print("nothing recorded")
        return 0
    here = [rel for rel in files if (Path(root) / rel).exists()]
    sent: set[str] = set()
    if here:
        r = _gitb(root, "--literal-pathspecs", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--",
                  *(os.fsencode(x) for x in here))
        if r.returncode:
            return _fail(f"git ls-files failed: {os.fsdecode(r.stderr).strip()}")
        sent = {x for x in _fields(r.stdout) if x}
    rules: dict[str, str] = {}
    left = [rel for rel in here if rel not in sent]
    if left:  # a nested repository: ls-files lists it as `sub/` and the tar recurses into it, whatever a parent ignore line says
        dirs = sorted({d for rel in left for d in (p.as_posix() for p in Path(rel).parents) if d != "."})
        if dirs:
            n = _gitb(root, "--literal-pathspecs", "ls-files", "-z", "--others", "--exclude-standard", "--",
                      *(os.fsencode(d) for d in dirs))
            if n.returncode:
                return _fail(f"git ls-files failed: {os.fsdecode(n.stderr).strip()}")
            nested = [x for x in _fields(n.stdout) if x.endswith("/")]
            sent |= {rel for rel in left if any(rel.startswith(d) for d in nested)}
    left = [rel for rel in left if rel not in sent]
    if left:
        c = _gitb(root, "check-ignore", "-v", "-z", "--stdin", stdin=os.fsencode("\0".join(left) + "\0"))
        if c.returncode not in (0, 1):
            return _fail(f"git check-ignore failed: {os.fsdecode(c.stderr).strip()}")
        parts = _fields(c.stdout)
        for i in range(0, len(parts) - 3, 4):
            rules[parts[i + 3]] = f"{parts[i]}:{parts[i + 1]}:{parts[i + 2]}"
    bad = False
    for rel in files:
        if rel in sent:
            print(f"sent {rel}")
        elif rel not in here:
            print(f"absent {rel}")
        else:
            bad = True
            print(f"not sent {rel}: ignored by {rules[rel]}" if rel in rules else f"not sent {rel}: git does not list it")
    return 1 if bad else 0


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] not in ("start", "restore", "status", "verify"):
        print(USAGE, file=sys.stderr)
        return 2
    cmd, rest, plan = args[0], args[1:], None
    if cmd == "verify" and (rest and (len(rest) != 2 or rest[0] != "--plan")):  # verify takes no argument or exactly `--plan P`
        print(USAGE, file=sys.stderr)
        return 2
    if "--plan" in rest:
        i = rest.index("--plan")
        plan = rest[i + 1] if i + 1 < len(rest) else None
        rest = rest[:i] + rest[i + 2:]
    root = state.git_root(".")
    if root is None:
        return _fail("not inside a git repository")
    sd = state.for_plan(plan) if plan else state.resolve(strict=False)  # the bound run folder the guard reads
    if not sd.is_absolute():
        sd = root / sd
    if cmd == "start":
        if not rest:
            print(USAGE, file=sys.stderr)
            return 2
        return _start(root, sd, rest, plan)
    if cmd == "restore":
        return _restore(root, sd, rest)
    if cmd == "verify":
        return verify(root, sd)
    files = applied(sd)
    for rel in files:
        print(rel)
    return 1 if files else 0


if __name__ == "__main__":
    sys.exit(main())
