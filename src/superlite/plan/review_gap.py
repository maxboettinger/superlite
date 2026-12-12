"""The commit the last final reviewer saw, and the commits made after it (#1384)."""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any

from superlite.core import jsonfile

RECORD = "final-review.json"


def _git(root: str | Path, *args: str) -> tuple[int | None, str]:  # (exit code, stdout); (None, "") when git cannot run | spawn
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    try:
        p = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, env=env, timeout=30)  # spawn
    except (OSError, subprocess.SubprocessError):
        return None, ""
    return p.returncode, p.stdout.strip()


def record(sd: Path, root: Path, label: str = "") -> str | None:
    """Write ROOT's HEAD, and whether the tree had uncommitted changes, to <sd>/final-review.json and return its sha; None (nothing written) without one."""
    code, head = _git(root, "rev-parse", "HEAD")  # spawn
    if code != 0 or not head:
        return None
    code, changes = _git(root, "status", "--porcelain", "--", ".", ":(exclude).superlite", ":(exclude,glob)docs/**/plans/**")  # `finish` commits the plan after the review | spawn
    data = {"head": head, "root": str(root), "label": label, "t": int(time.time()), "dirty": bool(changes) if code == 0 else None}
    (Path(sd) / RECORD).write_text(json.dumps(data) + "\n", encoding="utf-8")
    return head


def reviewed(sd: Path, label: str) -> dict[str, Any] | None:
    """{"label", "head", "dirty"} of the record when it is LABEL's, for that round's kept verdict (#1970); None otherwise. dirty is None when git status failed."""
    d = jsonfile.read_object(Path(sd) / RECORD)
    if not d.get("head") or d.get("label") != label:
        return None
    return {"label": label, "head": d["head"], "dirty": d.get("dirty")}


def round_of(sd: Path) -> int | None:
    """The final-review round from the recorded FR<n> label (#1383); None without a record or such a label."""
    try:
        label = json.loads((Path(sd) / RECORD).read_text(encoding="utf-8"))["label"]
        m = re.search(r"FR(\d+)", label)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return int(m.group(1)) if m else None


def gap(sd: Path) -> dict[str, Any] | None:
    """{"head", "ancestor", "count"} of the recorded review against HEAD; None without a record or when git fails."""
    try:
        data = json.loads((Path(sd) / RECORD).read_text(encoding="utf-8"))
        head, root = str(data["head"]), str(data["root"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    code, _ = _git(root, "merge-base", "--is-ancestor", head, "HEAD")  # spawn
    if code == 1:
        return {"head": head, "ancestor": False, "count": 0}
    if code != 0:
        return None
    code, out = _git(root, "rev-list", "--count", f"{head}..HEAD")  # spawn
    if code != 0 or not out.isdigit():
        return None
    return {"head": head, "ancestor": True, "count": int(out)}


def line(sd: Path) -> str | None:  # see gap
    g = gap(sd)  # spawns
    if g is None:
        return None
    short = g["head"][:7]
    if not g["ancestor"]:
        return f"the last final review ({short}) is not in HEAD's history"
    n = g["count"]
    return f"{n} commit{'' if n == 1 else 's'} after the last final review ({short})" if n else None
