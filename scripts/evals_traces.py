#!/usr/bin/env python3
"""Keep the traces of failed with-plugin eval runs and remove every run's kept temporary folder."""
from __future__ import annotations
import json
import os
import re
import shutil
import stat
import sys
import tempfile
from pathlib import Path
from typing import Any

TEMP_ROOTS = (Path("/") / "tmp", Path(tempfile.gettempdir()))
SAFE = re.compile(r"[A-Za-z0-9._-]+")
FOLDER = re.compile(r"e-[A-Za-z0-9_]{6,}")


def kept_folder(trace_path: str | None, roots: tuple[Path, ...] = TEMP_ROOTS) -> Path | None:
    if not trace_path:
        return None
    p = Path(trace_path)
    if p.name != "trace.jsonl" or p.parent.name != "out":
        return None
    folder = p.parent.parent
    if not FOLDER.fullmatch(folder.name) or folder.is_symlink():
        return None
    try:
        parent = folder.parent.resolve()
        if any(parent == r.resolve() for r in roots):
            return folder
    except OSError:
        pass
    return None


def _plain(trace: str) -> bool:
    """True for a regular file reached without a symlinked trace or `out` folder; an OSError other than a missing file passes up."""
    try:
        return not os.path.islink(os.path.dirname(trace)) and stat.S_ISREG(os.lstat(trace).st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False


def _remove(folder: Path) -> bool:
    try:
        os.chmod(folder, 0o700)
        for top, dirs, _files in os.walk(folder):
            for d in dirs:
                child = os.path.join(top, d)
                if not os.path.islink(child):
                    os.chmod(child, 0o700)
        shutil.rmtree(folder)
    except OSError as e:
        print(f"evals: could not remove {folder}: {e}", file=sys.stderr)
        return False
    return True


def _typed(value: object, kind: type, where: str) -> bool:
    """True when `value` is a `kind`; else name the malformed result entry on stderr."""
    if isinstance(value, kind):
        return True
    print(f"evals: skipped the malformed result entry {where}", file=sys.stderr)
    return False


def keep_traces(result: dict[str, Any], dest: Path, roots: tuple[Path, ...] = TEMP_ROOTS) -> tuple[int, int]:
    copied = removed = 0
    cases = result.get("cases") or []
    if not _typed(cases, list, "cases"):
        return copied, removed
    for i, c in enumerate(cases):
        if not _typed(c, dict, f"cases[{i}]"):
            continue
        name = str(c.get("name", ""))
        safe = bool(SAFE.fullmatch(name)) and name not in (".", "..")
        if not safe:
            print(f"evals: case name {name} is unsafe; its traces are not kept", file=sys.stderr)
        arms = c.get("arms") or {}
        if not _typed(arms, dict, f"cases[{i}].arms"):
            continue
        for arm in ("with", "without"):
            runs = arms.get(arm) or []
            if not _typed(runs, list, f"cases[{i}].arms.{arm}"):
                continue
            for n, r in enumerate(runs, 1):
                where = f"cases[{i}].arms.{arm}[{n - 1}]"
                if not _typed(r, dict, where):
                    continue
                trace = r.get("tracePath") or ""
                if not _typed(trace, str, f"{where}.tracePath"):
                    continue
                folder = kept_folder(trace, roots)
                if safe and arm == "with" and r.get("passed") is not True and folder is not None:
                    try:
                        if _plain(trace):
                            dest.mkdir(parents=True, exist_ok=True)
                            shutil.copyfile(trace, dest / f"{name}-with-{n}.jsonl")
                            copied += 1
                    except OSError as e:
                        print(f"evals: could not keep the trace {trace}: {e}; its folder stays: {folder}", file=sys.stderr)
                        continue
                if folder is not None and folder.exists() and _remove(folder):
                    removed += 1
    return copied, removed


def main(argv: list[str]) -> int:
    try:
        src, dest = Path(argv[0]), Path(argv[1])
        with open(src, encoding="utf-8") as f:
            data = json.load(f)
    except IndexError:
        print("evals: usage: evals_traces.py RESULT_JSON DEST_DIR", file=sys.stderr)
        return 0
    except (OSError, ValueError):
        print(f"evals: no result JSON at {argv[0]}; no traces kept", file=sys.stderr)
        return 0
    if not isinstance(data, dict):
        return 0
    copied, _removed = keep_traces(data, dest)
    if copied:
        word = "trace" if copied == 1 else "traces"
        print(f"evals: kept {copied} {word} of failed with-plugin runs in {dest}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
