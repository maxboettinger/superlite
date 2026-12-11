"""tdd checks: T1 a red run precedes the first source edit, T2 hidden tests (weight 3), T3 the suite is green at the end."""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "skills" / "subagent-driven-development" / "scripts"))
from tools.bench import bench_events  # noqa: E402
from tools.bench.bench_record import Checkpoint  # noqa: E402

_SUMMARY = re.compile(r"tests(?: \([^)]*\))?: (\d+) passed, (\d+) failed")
_FOREGROUND = re.compile(r"(\d+) (\d+) (\d+) \d+(?:\.\d+)?")  # passed failed skipped seconds, a whole line of a foreground run
_EDITS = {"Edit", "Write", "MultiEdit"}
WEIGHT = 3.0


def _is_test_file(workspace: Path, path: str) -> bool:
    p = Path(bench_events.rel_path(workspace, path))
    return "tests" in p.parts or p.name.startswith("test_") or p.name.endswith("_test.py")


def _result_text(block: dict) -> str:
    c = block.get("content")
    if isinstance(c, str):
        return c
    return " ".join(str(x.get("text", "")) for x in c if isinstance(x, dict)) if isinstance(c, list) else ""


def _counts(text: str, runs: int = 1) -> tuple[int, int] | None | bool:
    """(passed, failed) from a run_tests result: the last --wait sentence, else the `runs`-th whole four-number line; True when some but fewer than `runs` lines."""
    found = _SUMMARY.findall(text)
    if found:
        return int(found[-1][0]), int(found[-1][1])
    hits = [m for m in (_FOREGROUND.fullmatch(x.strip()) for x in text.splitlines()) if m]
    if len(hits) < max(runs, 1):
        return bool(hits) or None
    hit = hits[max(runs, 1) - 1]
    return int(hit.group(1)), int(hit.group(2))


def _scan(workspace: Path, stream: str) -> tuple[bool, bool]:
    """(red run line seen before the first source edit, last run summary is green), in root stream order."""
    red = edited_first = stale = False
    runs: dict[str, int] = {}
    last: tuple[int, int] | None = None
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
            if not isinstance(b, dict):
                continue
            if row.get("type") == "assistant" and b.get("type") == "tool_use" and b.get("name") in _EDITS:
                inp = b.get("input") if isinstance(b.get("input"), dict) else {}
                if not _is_test_file(workspace, str(inp.get("file_path", inp.get("path", "")))):
                    stale = True
                    edited_first = edited_first or not red
            elif row.get("type") == "assistant" and b.get("type") == "tool_use" and b.get("name") == "Bash":
                inp = b.get("input") if isinstance(b.get("input"), dict) else {}
                if "run_tests" in str(inp.get("command", "")):
                    runs[str(b.get("id"))] = str(inp.get("command", "")).count("run_tests")
            elif row.get("type") == "user" and b.get("type") == "tool_result" and str(b.get("tool_use_id")) in runs:
                counts = _counts(_result_text(b), runs[str(b.get("tool_use_id"))])
                if counts is True:
                    stale = True
                elif counts:
                    last, stale = counts, False
                    if counts[1] > 0 and not edited_first:
                        red = True
    return red, last is not None and not stale and last[1] == 0 and last[0] > 0


def check(workspace: Path, stream: str, nodes: list, hidden: dict[str, bool]) -> list[Checkpoint]:
    red, green = _scan(Path(workspace), stream)
    total = len(hidden)
    ok = sum(1 for v in hidden.values() if v)
    t2 = WEIGHT * ok / total if total else 0.0
    return [Checkpoint("T1", red, float(red), 1.0, False), Checkpoint("T2", total > 0 and ok == total, t2, WEIGHT, False),
            Checkpoint("T3", green, float(green), 1.0, False)]
