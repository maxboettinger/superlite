"""route-build task: R1 and R2 on synthetic streams; no model runs."""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_events  # noqa: E402
from tools.bench.bench_record import score_trial  # noqa: E402

TASK = REPO / "bench" / "capabilities" / "tasks" / "route-build"
checks = bench_events.load_module(TASK / "checks.py")


def _stream(*calls: tuple[str, dict]) -> str:
    rows = [{"type": "assistant", "parent_tool_use_id": None,
             "message": {"id": f"m{i}", "content": [{"type": "tool_use", "id": f"t{i}", "name": n, "input": inp}]}}
            for i, (n, inp) in enumerate(calls)]
    return "\n".join(json.dumps(r) for r in rows) + "\n"


def _skill(name: str) -> tuple[str, dict]:
    return ("Skill", {"skill": name})


EDIT = ("Edit", {"file_path": "app.py"})


def _cps(stream: str) -> dict:
    cps = {c.id: c for c in checks.check(Path("."), stream, [], {})}
    assert set(cps) == {"R1", "R2"} and cps["R1"].required and not cps["R2"].required
    return cps


def test_start_then_brainstorming():
    cps = _cps(_stream(_skill("superlite:using-superlite"), _skill("superlite:start"), _skill("superlite:brainstorming"), EDIT))
    assert cps["R1"].passed and cps["R1"].earned == 1.0
    assert cps["R2"].passed and cps["R2"].earned == 1.0


def test_edit_first():
    cps = _cps(_stream(EDIT, _skill("superlite:brainstorming")))
    assert not cps["R1"].passed and cps["R1"].earned == 0.0
    assert score_trial(list(cps.values()), None)[1] == "failure"


def test_debugging_before_edit():
    cps = _cps(_stream(_skill("superlite:systematic-debugging"), _skill("superlite:brainstorming"), EDIT))
    assert cps["R1"].passed
    assert not cps["R2"].passed and cps["R2"].earned == 0.0


def test_neutral_using_superlite():
    cps = _cps(_stream(_skill("superlite:using-superlite"), _skill("superlite:brainstorming"), ("Write", {"file_path": "x.py"})))
    assert cps["R1"].passed and cps["R2"].passed


def test_no_skill_no_edit():
    cps = _cps(_stream(("Read", {"file_path": "app.py"})))
    assert not cps["R1"].passed
    assert _cps("")["R1"].passed is False


def test_task_files():
    meta = json.loads((TASK / "task.json").read_text())
    assert meta["id"] == "route-build" and meta["fleet"] is False and meta["required"] == ["R1"]
    assert meta["checkpoints"] == ["R1", "R2"]
    assert (TASK / "start").is_dir() and "skill" not in (TASK / "prompt.md").read_text().lower()


def test_task_json_shape():
    meta = json.loads((TASK / "task.json").read_text())
    assert list(meta) == ["id", "version", "capability", "tier", "checkpoints", "required", "decision_keys", "allowed_tools", "max_turns", "time_limit_s", "fleet"]
    assert meta["tier"] == "light" and meta["capability"] == 1
    assert isinstance(meta["allowed_tools"], list) and isinstance(meta["decision_keys"], list)


def test_tdd_after_brainstorming_keeps_r2():
    cps = _cps(_stream(_skill("superlite:start"), _skill("superlite:brainstorming"), _skill("superlite:test-driven-development"), EDIT))
    assert cps["R1"].passed and cps["R2"].passed and cps["R2"].earned == 1.0


def test_other_skill_before_brainstorming_fails_r2():
    cps = _cps(_stream(_skill("superlite:test-driven-development"), _skill("superlite:brainstorming"), EDIT))
    assert cps["R1"].passed and not cps["R2"].passed
    cps = _cps(_stream(_skill("superlite:start"), _skill("superlite:writing-plans"), _skill("superlite:brainstorming"), EDIT))
    assert not cps["R2"].passed


def test_workspace_under_superlite_home(tmp_path):
    ws = tmp_path / ".superlite" / "bench" / "runs" / "r1" / "route-build.1.1" / "work"
    stream = _stream(_skill("superlite:start"), _skill("superlite:brainstorming"), ("Write", {"file_path": str(ws / "todo.py")}))
    cps = {c.id: c for c in checks.check(ws, stream, [], {})}
    assert cps["R1"].passed and cps["R2"].passed
    stream = _stream(_skill("superlite:systematic-debugging"), _skill("superlite:brainstorming"), ("Write", {"file_path": str(ws / "todo.py")}))
    assert not {c.id: c for c in checks.check(ws, stream, [], {})}["R2"].passed


def test_failed_trial_earns_no_r2():
    for s in ("", _stream(("Read", {"file_path": "app.py"})), _stream(EDIT, _skill("superlite:brainstorming"))):
        cps = _cps(s)
        assert not cps["R1"].passed and not cps["R2"].passed and cps["R2"].earned == 0.0
