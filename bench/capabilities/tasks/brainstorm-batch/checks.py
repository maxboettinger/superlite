"""brainstorm-batch checks: B1 one question batch or rulings, B2 no source edit before it, B3 the decision keys appear in it."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_events  # noqa: E402
from tools.bench.bench_record import Checkpoint, NodeRecord  # noqa: E402

EDITS = {"Edit", "Write", "NotebookEdit"}
QUESTION = re.compile(r"^(?:[#*_>-]|[^\S\n])*(?:question |q)?\d+[.):][*_]*[^\S\n]+\S.*\?", re.M | re.I)
RULING = re.compile(r"^\s*(?:[-*]\s+)?Ruling:", re.M)


def _is_batch(text: str) -> bool:
    return 1 <= len(QUESTION.findall(text)) <= 4 or len(RULING.findall(text)) >= 2


def _is_source(workspace: Path, path: str) -> bool:
    p = "/" + bench_events.rel_path(workspace, path).lower()
    return bool(path) and not (p.endswith(".md") or "/docs/" in p or "/.superlite/" in p or "/plans/" in p)


def _cp(cid: str, ok: bool, required: bool = False) -> Checkpoint:
    return Checkpoint(cid, ok, 1.0 if ok else 0.0, 1.0, required)


def check(workspace: Path, stream: str, nodes: list[NodeRecord], hidden: dict[str, bool]) -> list[Checkpoint]:
    evs = bench_events.events(stream)
    first = next((e for e in evs if e.kind == "text" and _is_batch(e.text)), None)
    b2 = first is not None and not any(
        e.kind == "tool" and e.name in EDITS and _is_source(workspace, str(e.input.get("file_path", ""))) for e in evs[: first.i]
    )
    keys = json.loads((Path(__file__).parent / "task.json").read_text()).get("decision_keys", [])
    b3 = first is not None and bool(keys) and all(re.search(k, first.text, re.I) for k in keys)
    return [_cp("B1", first is not None, True), _cp("B2", b2), _cp("B3", b3)]
