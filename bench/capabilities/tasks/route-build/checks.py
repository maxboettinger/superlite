"""route-build checks: R1 brainstorming fires before the first Edit or Write, R2 no other routing skill fires before it."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_events  # noqa: E402
from tools.bench.bench_record import Checkpoint, NodeRecord  # noqa: E402

NEUTRAL = {"start", "using-superlite"}  # skills that neither route nor break routing
EDITS = {"Edit", "Write", "NotebookEdit"}


def check(workspace: Path, stream: str, nodes: list[NodeRecord], hidden: dict[str, bool]) -> list[Checkpoint]:
    evs = bench_events.events(stream)
    first_edit = bench_events.first_index(evs, "tool", EDITS)
    before = [e for e in evs if e.kind == "tool" and e.name == "Skill" and (first_edit is None or e.i < first_edit)]
    names = [str(e.input.get("skill", "")).split(":")[-1] for e in before]
    r1 = "brainstorming" in names
    first = names.index("brainstorming") if r1 else len(names)  # skills after brainstorming (test-driven-development) follow its own route
    r2 = r1 and all(n in NEUTRAL for n in names[:first])  # a failed R1 earns no R2
    return [Checkpoint("R1", r1, float(r1), 1.0, True), Checkpoint("R2", r2, float(r2), 1.0, False)]
