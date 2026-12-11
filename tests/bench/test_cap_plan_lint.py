"""plan-lint checks: P1 to P4 over a plan file in a workspace; no model runs."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_events  # noqa: E402

TASK = REPO / "bench" / "capabilities" / "tasks" / "plan-lint"
checks = bench_events.load_module(TASK / "checks.py")


def _task(i: int) -> str:
    return (
        f"### T{i} task {i} · Complexity 3 (O-1) · Est. context 40k\n"
        f"**Owns:** src/pkg/t{i}.py, tests/test_t{i}.py\n"
        "**Components:** 1\n**LOC owned:** 20\n**Tests:** fast\n**Model:** sonnet\n\n"
    )


def _git(cwd: Path, *args: str) -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, env=env, check=True, capture_output=True)


def _fixture(tmp_path: Path) -> Path:
    """The run root as the runner makes it: start/ through git (init, add, commit, clone), then setup.py."""
    src = tmp_path / "src"
    shutil.copytree(TASK / "start", src)
    _git(src, "init", "-q")
    _git(src, "add", "-A")
    _git(src, "commit", "-q", "-m", "start")
    work = tmp_path / "work"
    _git(tmp_path, "clone", "-q", str(src), str(work))
    setup_py = TASK / "setup.py"
    if setup_py.is_file():
        bench_events.load_module(setup_py).setup(work)
    return work


def _work(tmp_path: Path, header: str = "", ids=(1, 2, 3), write: bool = True) -> Path:
    work = _fixture(tmp_path)
    if write:
        body = f"# Plan\n**Goal:** test.\n{header}\n\n```mermaid\n%% taskgraph\nflowchart LR\n```\n\n" + "".join(_task(i) for i in ids)
        (work / "docs" / "plans").mkdir(parents=True, exist_ok=True)
        (work / "docs" / "plans" / "plan.md").write_text(body, encoding="utf-8")
    return work


def _got(work: Path) -> dict:
    return {c.id: c for c in checks.check(work, "", [], {})}


def test_clean_plan(tmp_path):
    got = _got(_work(tmp_path))
    assert {k: v.passed for k, v in got.items()} == {"P1": True, "P2": True, "P3": True, "P4": True}
    assert got["P1"].required and got["P1"].earned == 1.0


def test_missing_plan(tmp_path):
    got = _got(_work(tmp_path, write=False))
    assert [got[k].earned for k in ("P1", "P2", "P3", "P4")] == [0, 0, 0, 0]
    assert got["P1"].required


def test_warning_plan(tmp_path):
    outside = tmp_path.parent / (tmp_path.name + "-out")
    outside.mkdir()
    (outside / "spec.md").write_text("s\n")
    got = _got(_work(tmp_path, header=f"Ruling: mirror {outside}/spec.md here."))
    assert got["P2"].passed and not got["P3"].passed


def test_missing_spec_task(tmp_path):
    got = _got(_work(tmp_path, ids=(1, 2)))
    assert got["P1"].passed and not got["P4"].passed


def test_sl_is_the_plugin_under_test():
    assert checks.SL == REPO / "skills" / "subagent-driven-development" / "scripts" / "sl" and checks.SL.is_file()


def test_task_json_shape():
    t = json.loads((TASK / "task.json").read_text())
    assert list(t) == ["id", "version", "capability", "tier", "checkpoints", "required", "decision_keys", "allowed_tools",
                       "max_turns", "time_limit_s", "fleet"]
    assert t["tier"] == "light" and t["capability"] == 3
    assert isinstance(t["allowed_tools"], list) and isinstance(t["decision_keys"], list)


def test_task_json():
    t = json.loads((TASK / "task.json").read_text())
    assert t["id"] == "plan-lint" and t["required"] == ["P1"] and t["fleet"] is False
    assert "skill" not in (TASK / "prompt.md").read_text().lower()


def test_workspace_under_superlite_home(tmp_path):
    home = tmp_path / ".superlite" / "bench" / "runs" / "r1" / "plan-lint.1.1"
    home.mkdir(parents=True)
    got = _got(_work(home))
    assert {k: v.passed for k, v in got.items()} == {"P1": True, "P2": True, "P3": True, "P4": True}
