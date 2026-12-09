"""#1562: OUTSIDE skips dispatched task blocks and shared paths the Global constraints name."""
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from test_plan_tools import PLAN_TOOLS, make_plan, pt  # noqa: F401

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))
import backlog_brief  # noqa: E402

TASKS = [{"id": "T1", "components": 1, "loc": 20, "tests": "fast", "model": "sonnet"}]


@pytest.fixture
def outside(tmp_path):
    d = tmp_path.parent / f"out-{uuid.uuid4().hex[:8]}"
    d.mkdir()
    (d / "spec.md").write_text("s\n")
    return d


def lint(tmp_path, header="", names=None, tasks=TASKS, dispatched=()):
    """names: {task id: extra text in that task's block}."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, env=env, check=True)
    plan = make_plan(tmp_path, tasks, header=header)
    text = plan.read_text(encoding="utf-8")
    for tid, extra in (names or {}).items():
        marker = f"**Owns:** src/pkg/{tid.lower()}.py, tests/test_{tid.lower()}.py"
        text = text.replace(marker, marker + "\nSteps: " + extra, 1)
    plan.write_text(text, encoding="utf-8")
    if dispatched:
        sd = tmp_path / ".superlite"
        sd.mkdir(exist_ok=True)
        (sd / "progress.md").write_text("".join(f"- commit {t} abc1234\n" for t in dispatched), encoding="utf-8")
    cp = pt("lint", "--plan", plan, cwd=tmp_path)
    return [ln for ln in cp.out.splitlines() if "OUTSIDE:" in ln]


def test_dispatched_block_line_does_not_warn(tmp_path, outside):
    names = {"T1": f"read {outside}/spec.md"}
    assert len(lint(tmp_path, names=names)) == 1
    assert lint(tmp_path, names=names, dispatched=["T1"]) == []


def test_undispatched_block_still_warns(tmp_path, outside):
    (outside / "a.md").write_text("a\n")
    (outside / "b.md").write_text("b\n")
    tasks = TASKS + [{"id": "T2", "components": 1, "loc": 20, "tests": "fast", "model": "sonnet"}]
    hits = lint(tmp_path, names={"T1": f"read {outside}/a.md", "T2": f"read {outside}/b.md"}, tasks=tasks, dispatched=["T1"])
    assert len(hits) == 1 and f"{outside}/b.md" in hits[0]


def test_plan_line_outside_blocks_still_warns_after_dispatch(tmp_path, outside):
    assert len(lint(tmp_path, header=f"Ruling: mirror {outside}/spec.md here.", dispatched=["T1"])) == 1


def test_lock_path_in_global_constraints_passes_in_task_text(tmp_path, outside):
    (outside / "x.lock").write_text("")
    header = f"## Global constraints\n\n```\nlockf {outside}/x.lock make test\n```\n"
    assert lint(tmp_path, header=header, names={"T1": f"under {outside}/x.lock"}) == []


def test_lockf_argument_in_constraints_passes(tmp_path, outside):
    (outside / "gate").write_text("")
    header = f"## Global constraints\n\n```\nrun tests under lockf -k {outside}/gate make test\n```\n"
    assert lint(tmp_path, header=header, names={"T1": f"under {outside}/gate"}) == []


def test_lock_path_named_only_in_a_task_still_warns(tmp_path, outside):
    (outside / "x.lock").write_text("")
    assert len(lint(tmp_path, names={"T1": f"under {outside}/x.lock"})) == 1


def test_plain_file_in_constraints_still_warns_in_task(tmp_path, outside):
    header = f"## Global constraints\n\n```\nread {outside}/spec.md\n```\n"
    assert len(lint(tmp_path, header=header, names={"T1": f"read {outside}/spec.md"})) == 1


def two_tasks(tmp_path, outside, extra_before=None, extra_last=None):
    """Plan with T1 and T2 (no blank line between them); `extra_before` sits right before T1's heading, `extra_last` ends T1's block."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, env=env, check=True)
    t = {"components": 1, "loc": 20, "tests": "fast", "model": "sonnet"}
    plan = make_plan(tmp_path, [{"id": "T1", **t}, {"id": "T2", **t}])
    text = plan.read_text(encoding="utf-8")
    if extra_before:
        text = text.replace("### T1 ", extra_before + "\n### T1 ", 1)
    if extra_last:
        text = text.replace("\n\n### T2 ", "\n" + extra_last + "\n### T2 ", 1)
    plan.write_text(text, encoding="utf-8")
    sd = tmp_path / ".superlite"
    sd.mkdir(exist_ok=True)
    (sd / "progress.md").write_text("- commit T1 abc1234\n", encoding="utf-8")
    cp = pt("lint", "--plan", plan, cwd=tmp_path)
    return [ln for ln in cp.out.splitlines() if "OUTSIDE:" in ln]


def test_line_before_dispatched_heading_warns(tmp_path, outside):
    (outside / "a.md").write_text("a\n")
    hits = two_tasks(tmp_path, outside, extra_before=f"see {outside}/a.md")
    assert len(hits) == 1 and f"{outside}/a.md" in hits[0]


def test_last_line_of_dispatched_block_is_quiet(tmp_path, outside):
    (outside / "b.md").write_text("b\n")
    assert two_tasks(tmp_path, outside, extra_last=f"see {outside}/b.md") == []


def test_unfenced_lock_constraint_still_warns(tmp_path, outside):
    (outside / "x.lock").write_text("")
    header = f"## Global constraints\n\n- run under lockf {outside}/x.lock make test\n"
    hits = lint(tmp_path, header=header, names={"T1": f"under {outside}/x.lock"})
    assert len(hits) == 1 and "line " in hits[0]


def test_fenced_lock_constraint_does_not_pass_plan_lines(tmp_path, outside):
    (outside / "x.lock").write_text("")
    header = f"## Global constraints\n\n```\nlockf {outside}/x.lock make test\n```\n\nRuling: mirror {outside}/x.lock here.\n"
    assert len(lint(tmp_path, header=header)) == 1


def test_is_shared_path(tmp_path):
    assert backlog_brief.is_shared_path("/x/y.LOCK", "/x/y.LOCK", set())
    assert backlog_brief.is_shared_path("/x/g", "/x/g", {"/x/g"})
    f = tmp_path / "plain.txt"
    f.write_text("x")
    assert not backlog_brief.is_shared_path(str(f), str(f), set())
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)
    assert backlog_brief.is_shared_path(str(fifo), str(fifo), set())
