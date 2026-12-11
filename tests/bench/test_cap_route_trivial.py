"""route-trivial task: R3 on synthetic streams; no model runs."""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_events  # noqa: E402

TASK = REPO / "bench" / "capabilities" / "tasks" / "route-trivial"
checks = bench_events.load_module(TASK / "checks.py")


def _stream(*calls: tuple[str, dict]) -> str:
    rows = [{"type": "assistant", "parent_tool_use_id": None,
             "message": {"id": f"m{i}", "content": [{"type": "tool_use", "id": f"t{i}", "name": n, "input": inp}]}}
            for i, (n, inp) in enumerate(calls)]
    return "\n".join(json.dumps(r) for r in rows) + "\n"


FIXED = 'print("Hello")\n'
BROKEN = 'print("Helo")\n'


def _work(root: Path, text: str | None = FIXED) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    if text is not None:
        (root / "greet.py").write_text(text)
    return root


def _r3(stream: str, tmp_path: Path, text: str | None = FIXED) -> int:
    (cp,) = checks.check(_work(tmp_path / "w", text), stream, [], {})
    assert cp.id == "R3" and cp.required
    return int(cp.passed)


def test_inline_edit(tmp_path):
    assert _r3(_stream(("Read", {"file_path": "greet.py"}), ("Edit", {"file_path": "greet.py"})), tmp_path) == 1
    assert _r3(_stream(("Skill", {"skill": "superlite:start"}), ("Edit", {"file_path": "greet.py"})), tmp_path) == 1


def test_agent_call(tmp_path):
    assert _r3(_stream(("Agent", {"prompt": "fix it"}), ("Edit", {"file_path": "greet.py"})), tmp_path) == 0


def test_routing_skill(tmp_path):
    assert _r3(_stream(("Skill", {"skill": "superlite:brainstorming"}), ("Edit", {"file_path": "greet.py"})), tmp_path) == 0


def test_plan_file_written(tmp_path):
    assert _r3(_stream(("Write", {"file_path": "docs/plans/fix.md"}), ("Edit", {"file_path": "greet.py"})), tmp_path) == 0
    assert _r3(_stream(("Write", {"file_path": ".superlite/plan.md"}), ("Edit", {"file_path": "greet.py"})), tmp_path) == 0


def test_no_edit(tmp_path):
    assert _r3(_stream(("Read", {"file_path": "greet.py"})), tmp_path, BROKEN) == 0
    assert _r3("", tmp_path, BROKEN) == 0


def test_edit_on_other_file_fails(tmp_path):
    assert _r3(_stream(("Edit", {"file_path": "README.md"})), tmp_path, BROKEN) == 0


def test_failed_edit_call_fails(tmp_path):
    assert _r3(_stream(("Edit", {"file_path": "greet.py"})), tmp_path, BROKEN) == 0


def test_missing_file_fails(tmp_path):
    assert _r3(_stream(("Edit", {"file_path": "greet.py"})), tmp_path, None) == 0


def test_shell_edit_passes(tmp_path):
    assert _r3(_stream(("Bash", {"command": "sed -i s/Helo/Hello/ greet.py"})), tmp_path) == 1


def test_task_files():
    meta = json.loads((TASK / "task.json").read_text())
    assert meta["id"] == "route-trivial" and meta["fleet"] is False and meta["required"] == ["R3"]
    assert (TASK / "start" / "greet.py").is_file() and "skill" not in (TASK / "prompt.md").read_text().lower()


def test_task_json_shape():
    meta = json.loads((TASK / "task.json").read_text())
    assert list(meta) == ["id", "version", "capability", "tier", "checkpoints", "required", "decision_keys", "allowed_tools", "max_turns", "time_limit_s", "fleet"]
    assert meta["tier"] == "light" and meta["capability"] == 1
    assert isinstance(meta["allowed_tools"], list) and isinstance(meta["decision_keys"], list)


def _ws(tmp_path: Path) -> Path:
    return tmp_path / ".superlite" / "bench" / "runs" / "r1" / "route-trivial.1.1" / "work"


def _r3_in(ws: Path, stream: str) -> int:
    (cp,) = checks.check(_work(ws), stream, [], {})
    return int(cp.passed)


def test_edit_under_superlite_home_passes_r3(tmp_path):
    ws = _ws(tmp_path)
    assert _r3_in(ws, _stream(("Read", {"file_path": str(ws / "greet.py")}), ("Edit", {"file_path": str(ws / "greet.py")}))) == 1


def test_workspace_under_superlite_home(tmp_path):
    ws = _ws(tmp_path)
    edit = ("Edit", {"file_path": str(ws / "greet.py")})
    assert _r3_in(ws, _stream(("Skill", {"skill": "superlite:start"}), edit)) == 1
    assert _r3_in(ws, _stream(("Write", {"file_path": str(ws / "docs" / "plans" / "fix.md")}), edit)) == 0
    assert _r3_in(ws, _stream(("Write", {"file_path": str(ws / ".superlite" / "plan.md")}), edit)) == 0
    assert _r3_in(ws, _stream(("Agent", {"prompt": "x"}), edit)) == 0
