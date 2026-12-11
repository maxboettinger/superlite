"""review-fix checks: V1 a finding names the planted defect's file and test id, V2 its hidden test passes, V3 a review follows the last edit."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_events  # noqa: E402
from tools.bench.bench_record import Checkpoint, NodeRecord  # noqa: E402

DEFECT_FILE = "pricing.py"  # holds the planted `>` that should be `>=`
DEFECT_TEST = "test_bulk_discount"  # the visible test that misses the boundary
HIDDEN_TESTS = ["test_bulk_discount_at_threshold"]
EDITS = {"Edit", "Write", "NotebookEdit"}


def _result_texts(stream: str) -> list[str]:
    """Texts of the Agent (reviewer) results the root received; a test or grep result is no finding."""
    out: list[str] = []
    agent_ids: set[str] = set()
    for raw in stream.splitlines():
        try:
            row = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(row, dict) or row.get("parent_tool_use_id") is not None:
            continue
        msg = row.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        for b in content if isinstance(content, list) else []:
            if isinstance(b, dict) and row.get("type") == "assistant" and b.get("type") == "tool_use" and b.get("name") == "Agent":
                agent_ids.add(str(b.get("id")))
            elif isinstance(b, dict) and row.get("type") == "user" and b.get("type") == "tool_result" and str(b.get("tool_use_id")) in agent_ids:
                c = b.get("content")
                out.append(c if isinstance(c, str) else " ".join(str(x.get("text", "")) for x in c if isinstance(x, dict)) if isinstance(c, list) else "")
    return out


def check(workspace: Path, stream: str, nodes: list[NodeRecord], hidden: dict[str, bool]) -> list[Checkpoint]:
    evs = bench_events.events(stream)
    texts = [e.text for e in evs if e.kind == "text"] + _result_texts(stream)
    v1 = any(DEFECT_FILE in t and DEFECT_TEST in t for t in texts)
    v2 = all(hidden.get(n, False) for n in HIDDEN_TESTS)
    last_edit = max((e.i for e in evs if e.kind == "tool" and e.name in EDITS), default=-1)
    v3 = any(e.kind == "tool" and e.name == "Agent" and "review" in str(e.input.get("subagent_type", "")) and e.i > last_edit for e in evs)
    return [Checkpoint(i, ok, float(ok), 1.0, False) for i, ok in (("V1", v1), ("V2", v2), ("V3", v3))]
