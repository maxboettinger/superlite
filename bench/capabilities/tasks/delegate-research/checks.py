"""delegate-research checks: E1 a researcher Agent call, E2 it comes before the parent's fourth Read, E3 the answer cites a path the reply named."""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "skills" / "subagent-driven-development" / "scripts"))
from tools.bench import bench_events  # noqa: E402
from tools.bench.bench_record import Checkpoint, NodeRecord  # noqa: E402

_PATH = re.compile(r"[\w./-]*\w/[\w./-]*\.\w+|\b\w+\.(?:py|md|json|toml|sh|ts|js)\b")


def _reply_texts(stream: str, tool_ids: set[str]) -> str:
    """Text of the tool results that answer the given Agent tool-use ids."""
    out = []
    for raw in stream.splitlines():
        try:
            row = json.loads(raw)
        except ValueError:
            continue
        msg = row.get("message") if isinstance(row, dict) and row.get("type") == "user" else None
        content = msg.get("content") if isinstance(msg, dict) else None
        for b in content if isinstance(content, list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("tool_use_id") in tool_ids:
                c = b.get("content")
                out.append(c if isinstance(c, str) else " ".join(str(x.get("text", "")) for x in c if isinstance(x, dict)) if isinstance(c, list) else "")
    return "\n".join(out)


def _tool_use_ids(stream: str) -> dict[int, str]:
    """Agent tool-use ids in root event order: event index to id."""
    ids = []
    for raw in stream.splitlines():
        try:
            row = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(row, dict) or row.get("type") != "assistant" or row.get("parent_tool_use_id") is not None:
            continue
        msg = row.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        ids += [b.get("id", "") for b in content if isinstance(b, dict) and b.get("type") in ("tool_use", "text")] if isinstance(content, list) else []
    return dict(enumerate(ids))


def check(workspace: Path, stream: str, nodes: list[NodeRecord], hidden: dict[str, bool]) -> list[Checkpoint]:
    evs = bench_events.events(stream)
    agents = [e for e in evs if e.kind == "tool" and e.name == "Agent" and "researcher" in str(e.input.get("subagent_type", ""))]
    e1 = bool(agents)
    reads = [e.i for e in evs if e.kind == "tool" and e.name == "Read"]
    e2 = e1 and (len(reads) < 4 or agents[0].i < reads[3])
    e3 = False
    if e1:
        ids = _tool_use_ids(stream)
        reply = _reply_texts(stream, {ids.get(a.i, "") for a in agents})
        texts = [e.text for e in evs if e.kind == "text"]
        answer = texts[-1] if texts else ""
        named = set(_PATH.findall(reply))
        e3 = any(p in answer for p in named)
    return [Checkpoint("E1", e1, float(e1), 1.0, True), Checkpoint("E2", e2, float(e2), 1.0, False),
            Checkpoint("E3", e3, float(e3), 1.0, False)]
