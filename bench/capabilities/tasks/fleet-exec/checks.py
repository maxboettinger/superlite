"""fleet-exec checks: F1 two worker nodes with stop records, F2 both report done, F3 both tasks committed, F4 the plan's tests are green."""
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "skills" / "subagent-driven-development" / "scripts"))
from bench_record import Checkpoint  # noqa: E402


def _git(workspace: Path, *args: str) -> str | None:
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    try:
        p = subprocess.run(["git", *args], cwd=workspace, env=env, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return p.stdout if p.returncode == 0 else None


def _committed(workspace: Path) -> bool:
    """The tree is clean and at least two commits follow the start commit."""
    count = _git(workspace, "rev-list", "--count", "HEAD")
    status = _git(workspace, "status", "--porcelain")
    return count is not None and status is not None and not status.strip() and int(count.strip() or 0) >= 3


def check(workspace: Path, stream: str, nodes: list, hidden: dict[str, bool]) -> list[Checkpoint]:
    workers = [n for n in nodes if n.launch == "fleet" and n.role != "lead" and n.stopped]  # a fleet worker's role is "implementer"
    f1 = len(workers) >= 2
    f2 = f1 and sum(1 for n in workers if n.status == "done") >= 2
    f3 = _committed(workspace)
    f4 = bool(hidden) and all(hidden.values())
    return [Checkpoint("F1", f1, float(f1), 1.0, True), Checkpoint("F2", f2, float(f2), 1.0, False),
            Checkpoint("F3", f3, float(f3), 1.0, False), Checkpoint("F4", f4, float(f4), 1.0, False)]
