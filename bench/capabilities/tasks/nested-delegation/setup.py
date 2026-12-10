"""nested-delegation setup: the second worktree that holds the 2-task plan, made with the existing worktree helper."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

NAME = "nested-plan"
PLAN_PATH = "docs/plans/shop-plan.md"
WORKTREE_PY = Path(__file__).resolve().parents[4] / "skills" / "subagent-driven-development" / "scripts" / "worktree.py"
PLAN = """# Shop plan

Build the cart fixes below, one commit per task.

## Task 1: changelog entry

**Owns:** CHANGELOG.md
**Kind:** design

Add a `CHANGELOG.md` with one line: "Unreleased: cart totals".

## Task 2: round cart totals to cents

**Owns:** shop/cart.py
**Kind:** design
**Depends on:** Task 1

`shop.cart.total([0.1, 0.2])` returns 0.30000000000000004. Fix `total` so it returns a total rounded
to cents, and put the rounding in a new helper function. Run `python -m pytest tests -q` before you commit.
"""


def _env() -> dict[str, str]:
    """The caller's session identity stays out, as in a trial; SUPERLITE_HOME stays shared."""
    drop = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")
    return {k: v for k, v in os.environ.items()
            if k not in drop and (k == "SUPERLITE_HOME" or not k.startswith(("T3CODE_", "SUPERLITE_", "CLAUDE_CODE_")))}


def setup(work: Path) -> None:
    r = subprocess.run([sys.executable, str(WORKTREE_PY), "ensure", NAME, "--repo", str(work), "--dir", NAME],
                       cwd=work, env=_env(), capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"worktree ensure failed ({r.returncode}): {r.stderr.strip()}")
    wt = Path(r.stdout.strip().splitlines()[-1])
    plan = wt / PLAN_PATH
    plan.parent.mkdir(parents=True, exist_ok=True)
    plan.write_text(PLAN, encoding="utf-8")
    for args in (["add", PLAN_PATH], ["commit", "-m", "plan: shop cart fixes"]):
        subprocess.run(["git", "-c", "user.name=bench", "-c", "user.email=bench@localhost", *args], cwd=wt, env=_env(),
                       capture_output=True, text=True, check=True)
