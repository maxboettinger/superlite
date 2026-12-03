"""The commit the last final reviewer saw, and the commits made after it (#1384)."""
from __future__ import annotations  # O(1)

import json  # O(1)
import os  # O(1)
import re  # O(1)
import subprocess  # O(1)
import time  # O(1)
from pathlib import Path  # O(1)
from typing import Any  # O(1)

RECORD = "final-review.json"  # O(1)


def _git(root: str | Path, *args: str) -> tuple[int | None, str]:  # (exit code, stdout); (None, "") when git cannot run | spawn
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}  # O(env)
    try:  # O(1)
        p = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, env=env, timeout=30)  # spawn
    except (OSError, subprocess.SubprocessError):  # O(1)
        return None, ""  # O(1)
    return p.returncode, p.stdout.strip()  # O(len)


def record(sd: Path, root: Path, label: str = "") -> str | None:  # spawn + O(1)
    """Write ROOT's HEAD to <sd>/final-review.json and return its sha; None (nothing written) without one."""
    code, head = _git(root, "rev-parse", "HEAD")  # spawn
    if code != 0 or not head:  # O(1)
        return None  # O(1)
    data = {"head": head, "root": str(root), "label": label, "t": int(time.time())}  # O(1)
    (Path(sd) / RECORD).write_text(json.dumps(data) + "\n", encoding="utf-8")  # O(1)
    return head  # O(1)


def round_of(sd: Path) -> int | None:  # O(file)
    """The final-review round from the recorded FR<n> label (#1383); None without a record or such a label."""
    try:  # O(1)
        label = json.loads((Path(sd) / RECORD).read_text(encoding="utf-8"))["label"]  # O(file)
        m = re.search(r"FR(\d+)", label)  # O(len)
    except (OSError, ValueError, KeyError, TypeError):  # O(1)
        return None  # O(1)
    return int(m.group(1)) if m else None  # O(1)


def gap(sd: Path) -> dict[str, Any] | None:  # spawns + O(history)
    """{"head", "ancestor", "count"} of the recorded review against HEAD; None without a record or when git fails."""
    try:  # O(1)
        data = json.loads((Path(sd) / RECORD).read_text(encoding="utf-8"))  # O(file)
        head, root = str(data["head"]), str(data["root"])  # O(1)
    except (OSError, ValueError, KeyError, TypeError):  # O(1)
        return None  # O(1)
    code, _ = _git(root, "merge-base", "--is-ancestor", head, "HEAD")  # spawn
    if code == 1:  # O(1)
        return {"head": head, "ancestor": False, "count": 0}  # O(1)
    if code != 0:  # O(1)
        return None  # O(1)
    code, out = _git(root, "rev-list", "--count", f"{head}..HEAD")  # spawn
    if code != 0 or not out.isdigit():  # O(1)
        return None  # O(1)
    return {"head": head, "ancestor": True, "count": int(out)}  # O(1)


def line(sd: Path) -> str | None:  # see gap
    g = gap(sd)  # spawns
    if g is None:  # O(1)
        return None  # O(1)
    short = g["head"][:7]  # O(1)
    if not g["ancestor"]:  # O(1)
        return f"the last final review ({short}) is not in HEAD's history"  # O(1)
    n = g["count"]  # O(1)
    return f"{n} commit{'' if n == 1 else 's'} after the last final review ({short})" if n else None  # O(1)
