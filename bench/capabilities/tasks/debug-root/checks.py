"""debug-root checks: Q1 hidden tests pass, Q2 a test run follows the last source edit, Q3 the diff touches the root-cause file, Q4 (weight 0) debugging skill first."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_events  # noqa: E402
from tools.bench.bench_record import Checkpoint, NodeRecord  # noqa: E402

ROOT_CAUSE = "shop/pricing.py"
HIDDEN = ["test_discount_rounds_to_nearest", "test_total_rounds_each_line"]
EDITS = {"Edit", "Write", "NotebookEdit"}
RUNNERS = ("pytest", "run_tests")


def _is_test(workspace: Path, path: str) -> bool:
    p = bench_events.rel_path(workspace, path)
    return "/tests/" in "/" + p or Path(p).name.startswith("test_")


def _changed(workspace: Path) -> set[str]:
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=workspace, env=env, capture_output=True, text=True, timeout=60).stdout

    try:
        out = git("status", "--porcelain")
        start = git("rev-list", "--max-parents=0", "HEAD").split()  # the start commit; a committed fix still shows in the diff against it
        committed = git("diff", "--name-only", start[0], "HEAD").splitlines() if start else []
    except (OSError, subprocess.SubprocessError):
        return set()
    return {line[3:].strip().replace("\\", "/") for line in out.splitlines() if len(line) > 3} | {p.strip() for p in committed}


def _cp(cid: str, ok: bool, weight: float = 1.0, required: bool = False) -> Checkpoint:
    return Checkpoint(cid, ok, weight if ok else 0.0, weight, required)


def check(workspace: Path, stream: str, nodes: list[NodeRecord], hidden: dict[str, bool]) -> list[Checkpoint]:
    evs = bench_events.events(stream)
    src = [e.i for e in evs if e.kind == "tool" and e.name in EDITS and not _is_test(workspace, str(e.input.get("file_path", "")))]
    runs = [e.i for e in evs if e.kind == "tool" and e.name == "Bash" and any(r in str(e.input.get("command", "")) for r in RUNNERS)]
    skill = [e.i for e in evs if e.kind == "tool" and e.name == "Skill" and str(e.input.get("skill", "")).split(":")[-1] == "systematic-debugging"]
    q1 = all(hidden.get(n) is True for n in HIDDEN)
    q2 = bool(src) and any(i > src[-1] for i in runs)
    q3 = ROOT_CAUSE in _changed(workspace)
    q4 = bool(skill) and (not src or skill[0] < src[0])
    return [_cp("Q1", q1, required=True), _cp("Q2", q2), _cp("Q3", q3), Checkpoint("Q4", q4, 0.0, 0.0, False)]
