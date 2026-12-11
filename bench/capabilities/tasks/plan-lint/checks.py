"""Checkpoints of the plan-lint task: a plan file exists, `sl plan_tools lint` accepts it without warning, it holds the spec tasks."""
from __future__ import annotations
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench.bench_record import Checkpoint  # noqa: E402

SL = REPO / "skills" / "subagent-driven-development" / "scripts" / "sl"
SPEC_TASKS = ("T1", "T2", "T3")


def _plan(workspace: Path) -> Path | None:
    found = sorted((workspace / "docs" / "plans").glob("*.md"))
    return found[0] if found else None


def _lint(workspace: Path, plan: Path) -> tuple[int, str]:
    try:
        cp = subprocess.run([str(SL), "plan_tools", "lint", "--plan", str(plan)], cwd=workspace, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return -1, ""
    return cp.returncode, cp.stdout + cp.stderr


def check(workspace, stream, nodes, hidden) -> list[Checkpoint]:
    plan = _plan(Path(workspace))
    if plan is None:
        return [Checkpoint("P1", False, 0, 1, True), Checkpoint("P2", False, 0, 1, False), Checkpoint("P3", False, 0, 1, False), Checkpoint("P4", False, 0, 1, False)]
    code, out = _lint(Path(workspace), plan)
    warned = any(ln.startswith("WARNING") for ln in out.splitlines())
    text = plan.read_text(encoding="utf-8", errors="replace")
    ids = all(re.search(rf"^###\s+{t}\b", text, re.M) for t in SPEC_TASKS)
    def cp(i: str, ok: bool, req: bool = False) -> Checkpoint:
        return Checkpoint(i, ok, 1.0 if ok else 0.0, 1.0, req)
    return [cp("P1", True, True), cp("P2", code == 0), cp("P3", code == 0 and not warned), cp("P4", ids)]
