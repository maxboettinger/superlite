"""fleet-exec task: checks F1 to F4 over synthetic nodes and a real temporary repository."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_events  # noqa: E402
from tools.bench.bench_record import NodeRecord, score_trial  # noqa: E402

TASK = REPO / "bench" / "capabilities" / "tasks" / "fleet-exec"
checks = bench_events.load_module(TASK / "checks.py")

GREEN = {"test_a": True, "test_b": True}


def _git(cwd: Path, *args: str) -> None:
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, env=env, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-b", "main")
    (tmp_path / "base.txt").write_text("0")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-m", "start")
    return tmp_path


def _commit(repo: Path, name: str) -> None:
    (repo / name).write_text(name)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", name)


def _worker(i: int, status: str = "done", stopped: int | None = 1) -> NodeRecord:
    return NodeRecord(id=f"w{i}", parent="lead", depth=2, role="implementer", launch="fleet", model="m", stopped=stopped, status=status)


def _run(repo: Path, nodes: list[NodeRecord], hidden: dict[str, bool] = GREEN) -> dict:
    return {c.id: c for c in checks.check(repo, "", nodes, hidden)}


def test_two_workers_done(repo):
    _commit(repo, "slugify.py")
    _commit(repo, "wordcount.py")
    r = _run(repo, [_worker(1), _worker(2)])
    assert r["F1"].earned == 1 and r["F1"].required and r["F2"].earned == 1
    assert r["F3"].earned == 1 and r["F4"].earned == 1
    assert score_trial(list(r.values()), None) == (1.0, "success")


def test_lead_is_no_worker(repo):
    lead = NodeRecord(id="lead", parent="root", depth=1, role="lead", launch="fleet", model="m", stopped=1, status="done")
    assert _run(repo, [lead, _worker(1)])["F1"].earned == 0
    assert _run(repo, [lead, _worker(1), _worker(2)])["F1"].earned == 1


def test_task_json_shape():
    t = json.loads((TASK / "task.json").read_text())
    assert list(t) == ["id", "version", "capability", "tier", "checkpoints", "required", "decision_keys", "allowed_tools",
                       "max_turns", "time_limit_s", "fleet"]
    assert t["tier"] == "heavy" and t["capability"] == 10 and isinstance(t["allowed_tools"], list)


def test_one_worker(repo):
    _commit(repo, "slugify.py")
    _commit(repo, "wordcount.py")
    r = _run(repo, [_worker(1)])
    assert r["F1"].earned == 0
    assert score_trial(list(r.values()), None)[1] == "failure"


def test_worker_without_stop_record(repo):
    r = _run(repo, [_worker(1), _worker(2, stopped=None)])
    assert r["F1"].earned == 0


def test_report_not_done(repo):
    r = _run(repo, [_worker(1), _worker(2, status="failed")])
    assert r["F1"].earned == 1 and r["F2"].earned == 0


def test_uncommitted(repo):
    _commit(repo, "slugify.py")
    (repo / "wordcount.py").write_text("late")
    assert _run(repo, [_worker(1), _worker(2)])["F3"].earned == 0


def test_only_one_task_committed(repo):
    _commit(repo, "slugify.py")
    assert _run(repo, [_worker(1), _worker(2)])["F3"].earned == 0


def test_plan_tests_red(repo):
    _commit(repo, "slugify.py")
    _commit(repo, "wordcount.py")
    assert _run(repo, [_worker(1), _worker(2)], {"test_a": True, "test_b": False})["F4"].earned == 0
    assert _run(repo, [_worker(1), _worker(2)], {})["F4"].earned == 0


def test_no_repo(tmp_path):
    assert _run(tmp_path, [])["F3"].earned == 0


def test_task_files():
    spec = json.loads((TASK / "task.json").read_text())
    assert spec["id"] == "fleet-exec" and spec["required"] == ["F1"] and spec["fleet"] is True
    assert spec["checkpoints"] == ["F1", "F2", "F3", "F4"]
    assert {"allowed_tools", "max_turns", "time_limit_s"} <= set(spec)
    assert "skill" not in (TASK / "prompt.md").read_text().lower().replace("skills", "")
    assert (TASK / "start" / "docs" / "plan.md").is_file() and list((TASK / "hidden").glob("test_*.py"))


def test_workspace_under_superlite_home(tmp_path):
    ws = tmp_path / ".superlite" / "bench" / "runs" / "r1" / "fleet-exec.1.1" / "work"
    ws.mkdir(parents=True)
    _git(ws, "init", "-b", "main")
    (ws / "base.txt").write_text("0")
    _git(ws, "add", "-A")
    _git(ws, "commit", "-m", "start")
    _commit(ws, "slugify.py")
    _commit(ws, "wordcount.py")
    r = _run(ws, [_worker(1), _worker(2)])
    assert [r[k].earned for k in ("F1", "F2", "F3", "F4")] == [1, 1, 1, 1]


def test_untracked_runtime_noise(repo):
    _commit(repo, "slugify.py")
    _commit(repo, "wordcount.py")
    (repo / ".superlite").mkdir()
    (repo / ".superlite" / "x").write_text("x")
    (repo / "__pycache__").mkdir()
    (repo / "__pycache__" / "y.pyc").write_text("y")
    assert _run(repo, [_worker(1), _worker(2)])["F3"].earned == 1


def test_commits_touch_neither_task(repo):
    _commit(repo, "a.py")
    _commit(repo, "b.py")
    assert _run(repo, [_worker(1), _worker(2)])["F3"].earned == 0


def test_start_ignores_runtime_state():
    rules = (TASK / "start" / ".gitignore").read_text().split()
    assert {"__pycache__/", ".pytest_cache/", ".superlite/"} <= set(rules)
