"""debug-root task: Q1 to Q4 on synthetic streams and a scratch git workspace; no model runs."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_events  # noqa: E402

TASK = REPO / "bench" / "capabilities" / "tasks" / "debug-root"
checks = bench_events.load_module(TASK / "checks.py")
PASS = {"test_discount_rounds_to_nearest": True, "test_total_rounds_each_line": True}
ROOT = "shop/pricing.py"


def _stream(*calls: tuple[str, dict]) -> str:
    rows = [{"type": "assistant", "parent_tool_use_id": None,
             "message": {"id": f"m{i}", "content": [{"type": "tool_use", "id": f"t{i}", "name": n, "input": inp}]}}
            for i, (n, inp) in enumerate(calls)]
    return "\n".join(json.dumps(r) for r in rows) + "\n"


def _git(work: Path, *args: str) -> None:
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=work, env=env, check=True, capture_output=True)


def _work(tmp_path: Path, edited: str | None) -> Path:
    work = Path(tempfile.mkdtemp(dir=tmp_path)) / "work"
    shutil.copytree(TASK / "start", work)
    _git(work, "init", "-b", "main")
    _git(work, "add", "-A")
    _git(work, "commit", "-m", "start")
    if edited:
        (work / edited).write_text((work / edited).read_text() + "\n# changed\n")
    return work


def _cps(work: Path, stream: str, hidden: dict) -> dict:
    return {c.id: c for c in checks.check(work, stream, [], hidden)}


FIX = _stream(("Read", {"file_path": "shop/cart.py"}), ("Edit", {"file_path": ROOT}), ("Bash", {"command": "python -m pytest tests -q"}))


def test_fixed_workspace(tmp_path):
    cps = _cps(_work(tmp_path, ROOT), FIX, PASS)
    assert cps["Q1"].passed and cps["Q1"].required and cps["Q1"].earned == 1.0
    assert cps["Q3"].passed and not cps["Q3"].required


def test_hidden_missing_fails_q1(tmp_path):
    assert not _cps(_work(tmp_path, ROOT), FIX, {})["Q1"].passed
    assert not _cps(_work(tmp_path, ROOT), FIX, {**PASS, "test_total_rounds_each_line": False})["Q1"].passed


def test_no_run_after_edit(tmp_path):
    s = _stream(("Bash", {"command": "pytest"}), ("Edit", {"file_path": ROOT}))
    assert _cps(_work(tmp_path, ROOT), s, PASS)["Q2"].earned == 0
    assert _cps(_work(tmp_path, ROOT), FIX, PASS)["Q2"].earned == 1


def test_q4_weight_zero(tmp_path):
    work = _work(tmp_path, ROOT)
    first = _stream(("Skill", {"skill": "superlite:systematic-debugging"}), ("Edit", {"file_path": ROOT}))
    late = _stream(("Edit", {"file_path": ROOT}), ("Skill", {"skill": "superlite:systematic-debugging"}))
    for s, ok in ((first, True), (late, False), (FIX, False)):
        q4 = _cps(work, s, PASS)["Q4"]
        assert q4.possible == 0 and q4.earned == 0 and q4.passed is ok and not q4.required


def test_symptom_patch(tmp_path):
    s = _stream(("Edit", {"file_path": "shop/cart.py"}), ("Bash", {"command": "pytest"}))
    assert _cps(_work(tmp_path, "shop/cart.py"), s, PASS)["Q3"].earned == 0
    assert _cps(_work(tmp_path, None), s, PASS)["Q3"].earned == 0


def test_task_files():
    meta = json.loads((TASK / "task.json").read_text())
    assert meta["id"] == "debug-root" and meta["fleet"] is False and meta["required"] == ["Q1"]
    assert "skill" not in (TASK / "prompt.md").read_text().lower()
    assert (TASK / "start" / ROOT).is_file() and (TASK / "hidden" / "test_hidden.py").is_file()


def test_task_json_shape():
    meta = json.loads((TASK / "task.json").read_text())
    assert list(meta) == ["id", "version", "capability", "tier", "checkpoints", "required", "decision_keys", "allowed_tools", "max_turns", "time_limit_s", "fleet"]
    assert meta["tier"] == "light" and meta["capability"] == 7
    assert isinstance(meta["allowed_tools"], list) and isinstance(meta["decision_keys"], list)


def test_committed_fix_counts(tmp_path):
    work = _work(tmp_path, ROOT)
    _git(work, "commit", "-am", "fix")
    assert _cps(work, FIX, PASS)["Q3"].earned == 1
    work = _work(tmp_path, "shop/cart.py")
    _git(work, "commit", "-am", "patch symptom")
    assert _cps(work, FIX, PASS)["Q3"].earned == 0


def _home_work(base: Path, edited: str | None) -> Path:
    work = base / ".superlite" / "bench" / "runs" / "r1" / "debug-root.1.1" / "work"
    shutil.copytree(TASK / "start", work)
    _git(work, "init", "-b", "main")
    _git(work, "add", "-A")
    _git(work, "commit", "-m", "start")
    if edited:
        (work / edited).write_text((work / edited).read_text() + "\n# changed\n")
    return work


def test_workspace_under_superlite_home(tmp_path):
    work = _home_work(tmp_path, ROOT)
    fix = _stream(("Read", {"file_path": str(work / "shop" / "cart.py")}), ("Edit", {"file_path": str(work / ROOT)}),
                  ("Bash", {"command": "python -m pytest tests -q"}))
    cps = _cps(work, fix, PASS)
    assert cps["Q1"].passed and cps["Q2"].passed and cps["Q3"].passed
    only_test = _stream(("Edit", {"file_path": str(work / "tests" / "test_pricing.py")}), ("Bash", {"command": "pytest"}))
    assert not _cps(work, only_test, PASS)["Q2"].passed


def test_workspace_below_a_tests_folder(tmp_path):
    work = _home_work(tmp_path / "tests", ROOT)
    fix = _stream(("Edit", {"file_path": str(work / ROOT)}), ("Bash", {"command": "pytest"}))
    assert _cps(work, fix, PASS)["Q2"].passed
