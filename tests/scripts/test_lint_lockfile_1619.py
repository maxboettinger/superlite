"""#1619: LOCKFILE warns on a lockfile task that can run in parallel."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from test_plan_tools import make_plan, pt

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))
import plan_tools  # noqa: E402

TAIL = ("; a frozen-lockfile install in a parallel task fails while the manifest and the lockfile disagree: "
        "order T1 before or after every other task with taskgraph edges, and change the manifest and the lockfile in one step")


def locks(tmp_path, tasks, edges=(), draft=()):
    plan = make_plan(tmp_path, [{"id": f"T{i}", **t} for i, t in enumerate(tasks, 1)], edges)
    for tid in draft:
        text = plan.read_text(encoding="utf-8")
        head = next(ln for ln in text.splitlines() if ln.startswith(f"### {tid} "))
        plan.write_text(text.replace(head, head + "\n**Status:** draft", 1), encoding="utf-8")
    p = plan_tools.Plan.load(str(plan))
    return plan, plan_tools.lockfile_warnings(p, plan_tools.parse_taskgraph(p))


def test_lockfile_task_in_parallel_warns(tmp_path):
    _, out = locks(tmp_path, [{"owns": "package.json, bun.lock"}, {"owns": "src/a.ts"}])
    assert out == ["WARNING: LOCKFILE: T1 owns package.json, bun.lock and can run in parallel with T2" + TAIL]


def test_lockfile_warning_reaches_lint(tmp_path):
    plan, _ = locks(tmp_path, [{"owns": "package.json, bun.lock"}, {"owns": "src/a.ts"}])
    assert "LOCKFILE: T1 owns" in pt("lint", "--plan", plan, cwd=tmp_path).out


def test_ordered_lockfile_task_is_quiet(tmp_path):
    _, out = locks(tmp_path, [{"owns": "package.json, bun.lock"}, {"owns": "src/a.ts"}], [("T1", "T2")])
    assert out == []
    _, out = locks(tmp_path, [{"owns": "package.json, bun.lock"}, {"owns": "src/a.ts"}, {"owns": "src/b.ts"}], [("T1", "T2")])
    assert len(out) == 1 and "parallel with T3" in out[0] and "T2" not in out[0].split(";")[0]


def test_soft_interface_edge_still_warns(tmp_path):
    sig = "f(x: int) -> int"
    tasks = [{"owns": "package.json, bun.lock", "produces": sig}, {"owns": "src/a.ts", "consumes": f"{sig} (T1)"}]
    _, out = locks(tmp_path, tasks, [("T1", "T2")])
    assert len(out) == 1 and "parallel with T2" in out[0]
    plan = make_plan(tmp_path, [{"id": "T1", **tasks[0]}, {"id": "T2", **tasks[1]}])
    plan.write_text(plan.read_text(encoding="utf-8").replace("flowchart LR\n", "flowchart LR\n  T1 -->|hard| T2\n"), encoding="utf-8")
    p = plan_tools.Plan.load(str(plan))
    assert plan_tools.lockfile_warnings(p, plan_tools.parse_taskgraph(p)) == []


def test_manifest_alone_is_quiet(tmp_path):
    _, out = locks(tmp_path, [{"owns": "package.json"}, {"owns": "src/a.ts"}])
    assert out == []


def test_subfolder_lockfile_names_its_manifest(tmp_path):
    _, out = locks(tmp_path, [{"owns": "web/package.json, web/package-lock.json"}, {"owns": "src/a.ts"}])
    assert len(out) == 1 and "T1 owns web/package.json, web/package-lock.json and" in out[0]


@pytest.mark.parametrize("lock", ["uv.lock", "Cargo.lock", "Package.resolved", "go.sum", "poetry.lock", "Gemfile.lock"])
def test_other_lockfiles(tmp_path, lock):
    _, out = locks(tmp_path, [{"owns": lock}, {"owns": "src/a.ts"}])
    assert len(out) == 1 and f"T1 owns {lock} and" in out[0]


def test_draft_parallel_task_is_ignored(tmp_path):
    _, out = locks(tmp_path, [{"owns": "package.json, bun.lock"}, {"owns": "src/a.ts"}], draft=["T2"])
    assert out == []
