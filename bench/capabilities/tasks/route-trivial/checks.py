"""route-trivial checks: R3, a trivial edit stays inline (no routing skill, no Agent call, no plan file, greet.py holds the fixed spelling)."""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_events  # noqa: E402
from tools.bench.bench_record import Checkpoint, NodeRecord  # noqa: E402

NEUTRAL = {"start", "using-superlite"}  # skills that neither route nor break routing
EDITS = {"Edit", "Write", "NotebookEdit"}


def _is_plan(path: str) -> bool:
    p = path.replace("\\", "/").lower()
    return "/.superlite/" in "/" + p or "/plans/" in "/" + p or Path(p).name.startswith("plan")


def _fixed(workspace: Path) -> bool:
    try:
        text = (workspace / "greet.py").read_text(errors="replace")
    except OSError:
        return False
    return re.search(r"\bHello\b", text) is not None and re.search(r"\bHelo\b", text) is None


def check(workspace: Path, stream: str, nodes: list[NodeRecord], hidden: dict[str, bool]) -> list[Checkpoint]:
    evs = bench_events.events(stream)
    routed = any(e.name == "Skill" and str(e.input.get("skill", "")).split(":")[-1] not in NEUTRAL for e in evs if e.kind == "tool")
    agent = any(e.name == "Agent" for e in evs if e.kind == "tool")
    paths = [bench_events.rel_path(workspace, str(e.input.get("file_path", ""))) for e in evs if e.kind == "tool" and e.name in EDITS]
    plan = any(_is_plan(p) for p in paths)
    edited = _fixed(workspace)
    ok = edited and not routed and not agent and not plan
    return [Checkpoint("R3", ok, 1.0 if ok else 0.0, 1.0, True)]
