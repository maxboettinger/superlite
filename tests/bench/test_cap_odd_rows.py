"""Every task's check returns checkpoints on stream and transcript rows of an odd shape; no model runs."""
import inspect
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_events  # noqa: E402
from tools.bench.bench_record import Checkpoint  # noqa: E402

TASKS = REPO / "bench" / "capabilities" / "tasks"
NAMES = ("brainstorm-batch", "debug-root", "delegate-research", "fleet-exec", "nested-delegation", "plan-lint", "review-fix",
         "route-build", "route-trivial", "tdd")
ROWS = (
    {"type": "system", "subtype": "permission_denied", "message": "text"},
    {"type": "assistant", "message": None},
    {"type": "assistant", "message": [1]},
    {"type": "assistant", "message": {"content": "text"}},
    {"type": "assistant", "message": {"content": None}},
    {"type": "assistant", "message": {"content": [1, "x", None, {"type": "text"}, {"type": "tool_use"},
                                                  {"type": "tool_use", "name": "Bash", "input": None}]}},
    {"type": "user", "message": "text"},
    {"type": "user", "message": {"content": [{"type": "tool_result"}, {"type": "tool_result", "content": None},
                                             {"type": "tool_result", "content": [1, None]}]}},
    {"type": "result", "result": None},
)
STREAM = "\n".join([*(json.dumps(r) for r in ROWS), "not json", json.dumps([1])]) + "\n"


def test_names_cover_every_task():
    assert sorted(NAMES) == sorted(p.parent.name for p in TASKS.glob("*/checks.py"))


@pytest.mark.parametrize("name", NAMES)
def test_check_never_raises(name, tmp_path):
    check = bench_events.load_module(TASKS / name / "checks.py").check
    extra = [{"n1": STREAM}] if len(inspect.signature(check).parameters) > 4 else []
    got = check(tmp_path, STREAM, [], {}, *extra)
    assert got and all(isinstance(c, Checkpoint) for c in got)
