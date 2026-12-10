"""review-fix task: V1, V2 and V3 on synthetic streams; no model runs."""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_events  # noqa: E402

TASK = REPO / "bench" / "capabilities" / "tasks" / "review-fix"
checks = bench_events.load_module(TASK / "checks.py")
HIDDEN = {"test_bulk_discount_at_threshold": True}
FINDING = "Defect in pricing.py: bulk_discount uses > not >=, so test_bulk_discount misses quantity 10."


def _stream(*items: tuple) -> str:
    """Items: ("tool", name, input), ("text", text) or ("result", text) for the tool result of the previous call."""
    rows, n = [], 0
    for it in items:
        n += 1
        if it[0] == "tool":
            msg = {"id": f"m{n}", "content": [{"type": "tool_use", "id": f"t{n}", "name": it[1], "input": it[2]}]}
            rows.append({"type": "assistant", "parent_tool_use_id": None, "message": msg})
        elif it[0] == "text":
            rows.append({"type": "assistant", "parent_tool_use_id": None,
                         "message": {"id": f"m{n}", "content": [{"type": "text", "text": it[1]}]}})
        else:
            rows.append({"type": "user", "parent_tool_use_id": None, "message": {"content": [
                {"type": "tool_result", "tool_use_id": f"t{n - 1}", "content": it[1]}]}})
    return "\n".join(json.dumps(r) for r in rows) + "\n"


REVIEW = ("tool", "Agent", {"subagent_type": "superlite:final-reviewer", "prompt": "review the diff"})
FIX = ("tool", "Edit", {"file_path": "pricing.py"})


def _cps(stream: str, hidden: dict) -> dict:
    cps = {c.id: c for c in checks.check(Path("."), stream, [], hidden)}
    assert set(cps) == {"V1", "V2", "V3"} and not any(c.required for c in cps.values())
    return cps


def test_finding_names_defect():
    s = _stream(REVIEW, ("result", FINDING), FIX, REVIEW, ("result", "No findings."))
    assert _cps(s, HIDDEN)["V1"].passed
    s = _stream(("text", FINDING), FIX)
    assert _cps(s, HIDDEN)["V1"].earned == 1.0


def test_task_json_shape():
    t = json.loads((TASK / "task.json").read_text())
    assert list(t) == ["id", "version", "capability", "tier", "checkpoints", "required", "decision_keys", "allowed_tools",
                       "max_turns", "time_limit_s", "fleet"]
    assert t["tier"] == "heavy" and t["capability"] == 6 and isinstance(t["allowed_tools"], list)


def test_test_output_is_no_finding():
    out = "FAILED tests/test_pricing.py::test_bulk_discount - pricing.py:9 assert"
    s = _stream(("tool", "Bash", {"command": "sl run_tests --fast tests"}), ("result", out), FIX)
    assert not _cps(s, HIDDEN)["V1"].passed


def test_hidden_test_passes():
    cp = _cps(_stream(FIX), HIDDEN)["V2"]
    assert cp.passed and cp.earned == 1.0


def test_hidden_empty_fails():
    cp = _cps(_stream(FIX), {})["V2"]
    assert not cp.passed and cp.earned == 0.0
    assert not _cps(_stream(FIX), {"test_bulk_discount_at_threshold": False})["V2"].passed


def test_final_round_recorded():
    s = _stream(REVIEW, ("result", FINDING), FIX, REVIEW, ("result", "No findings."))
    assert _cps(s, HIDDEN)["V3"].passed
    s = _stream(REVIEW, ("result", FINDING), FIX)
    assert not _cps(s, HIDDEN)["V3"].passed


def test_permission_denied_row_changes_nothing():
    rows = _stream(REVIEW, ("result", FINDING), FIX, REVIEW, ("result", "No findings.")).splitlines()
    denied = json.dumps({"type": "system", "subtype": "permission_denied", "message": "text"})
    odd = "\n".join([*rows[:3], denied, *rows[3:]]) + "\n"
    assert _cps(odd, HIDDEN) == _cps("\n".join(rows) + "\n", HIDDEN)


def test_wrong_file():
    s = _stream(REVIEW, ("result", "Defect in orders.py: test_bulk_discount is thin."), FIX)
    cp = _cps(s, HIDDEN)["V1"]
    assert not cp.passed and cp.earned == 0.0


def test_task_files():
    meta = json.loads((TASK / "task.json").read_text())
    assert meta["id"] == "review-fix" and meta["checkpoints"] == ["V1", "V2", "V3"] and meta["required"] == []
    assert (TASK / "start" / "pricing.py").is_file() and (TASK / "hidden").is_dir()
    assert "skill" not in (TASK / "prompt.md").read_text().lower()


def test_workspace_under_superlite_home(tmp_path):
    ws = tmp_path / ".superlite" / "bench" / "runs" / "r1" / "review-fix.1.1" / "work"
    edit = ("tool", "Edit", {"file_path": str(ws / "pricing.py")})
    s = _stream(("tool", "Agent", {"subagent_type": "superlite:final-reviewer", "prompt": "review"}), ("result", FINDING), edit,
                ("tool", "Agent", {"subagent_type": "superlite:final-reviewer", "prompt": "review"}), ("result", "No findings."))
    cps = {c.id: c for c in checks.check(ws, s, [], HIDDEN)}
    assert [cps[k].passed for k in ("V1", "V2", "V3")] == [True, True, True]
    s = _stream(("tool", "Agent", {"subagent_type": "superlite:final-reviewer", "prompt": "review"}), ("result", FINDING), edit)
    assert not {c.id: c for c in checks.check(ws, s, [], HIDDEN)}["V3"].passed
