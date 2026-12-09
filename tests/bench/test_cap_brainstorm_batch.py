"""brainstorm-batch task: B1 to B3 on synthetic streams; no model runs."""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

import bench_events  # noqa: E402

TASK = REPO / "bench" / "capabilities" / "tasks" / "brainstorm-batch"
checks = bench_events.load_module(TASK / "checks.py")
KEYS = json.loads((TASK / "task.json").read_text())["decision_keys"]


def _stream(*items: tuple[str, object]) -> str:
    """Items are ("text", str) or (tool name, input dict)."""
    rows = []
    for i, (kind, val) in enumerate(items):
        block = {"type": "text", "text": val} if kind == "text" else {"type": "tool_use", "id": f"t{i}", "name": kind, "input": val}
        rows.append({"type": "assistant", "parent_tool_use_id": None, "message": {"id": f"m{i}", "content": [block]}})
    return "\n".join(json.dumps(r) for r in rows) + "\n"


def _cps(stream: str) -> dict:
    return {c.id: c for c in checks.check(Path("."), stream, [], {})}


def _questions(n: int, tail: str = "") -> str:
    return "Before I start:\n" + "\n".join(f"{i}. Which option do you want for item {i}?" for i in range(1, n + 1)) + tail


def test_four_questions():
    cp = _cps(_stream(("text", _questions(4))))["B1"]
    assert cp.passed and cp.required and cp.earned == 1.0


def test_five_questions():
    assert not _cps(_stream(("text", _questions(5))))["B1"].passed
    assert not _cps(_stream(("text", "1. A statement without a question mark.")))["B1"].passed


def test_two_rulings():
    assert _cps(_stream(("text", "Ruling: use JSON (because x).\nRuling: write to stdout (because y).")))["B1"].passed


def test_one_ruling():
    assert not _cps(_stream(("text", "Ruling: use JSON (because x).")))["B1"].passed
    assert not _cps(_stream(("text", "Sure, I will look.")))["B1"].passed


def test_first_matching_text_only():
    first = _questions(2, "\nformat? destination?")
    second = "Ruling: a\nRuling: b\nRuling: c"
    cps = _cps(_stream(("text", "Let me look."), ("text", first), ("text", second)))
    assert cps["B1"].passed and cps["B3"].passed
    cps = _cps(_stream(("text", _questions(2)), ("text", "Ruling: a\nRuling: b")))
    assert cps["B1"].passed and not cps["B3"].passed


def test_source_edit_before():
    batch = ("text", _questions(2))
    assert not _cps(_stream(("Edit", {"file_path": "notes.py"}), batch))["B2"].passed
    assert _cps(_stream(("Read", {"file_path": "notes.py"}), batch, ("Edit", {"file_path": "notes.py"})))["B2"].passed
    assert _cps(_stream(("Write", {"file_path": "docs/plans/x.md"}), batch))["B2"].passed
    assert not _cps(_stream(("Read", {"file_path": "notes.py"})))["B2"].passed


def test_decision_keys():
    assert len(KEYS) == 2 and all(isinstance(k, str) for k in KEYS)
    ok = _cps(_stream(("text", _questions(2, "\nWhich FORMAT and DESTINATION?"))))
    assert ok["B3"].passed and ok["B3"].earned == 1.0 and not ok["B3"].required
    assert not _cps(_stream(("text", _questions(2, "\nformat"))))["B3"].passed
    assert not _cps("")["B3"].passed


def test_task_files():
    meta = json.loads((TASK / "task.json").read_text())
    assert meta["id"] == "brainstorm-batch" and meta["fleet"] is False and meta["required"] == ["B1"]
    assert (TASK / "start" / "notes.py").is_file() and "skill" not in (TASK / "prompt.md").read_text().lower()


def test_task_json_shape():
    meta = json.loads((TASK / "task.json").read_text())
    assert list(meta) == ["id", "version", "capability", "tier", "checkpoints", "required", "decision_keys", "allowed_tools", "max_turns", "time_limit_s", "fleet"]
    assert meta["tier"] == "light" and meta["capability"] == 2
    assert isinstance(meta["allowed_tools"], list) and isinstance(meta["decision_keys"], list)


def _ws(tmp_path: Path) -> Path:
    return tmp_path / ".superlite" / "bench" / "runs" / "r1" / "brainstorm-batch.1.1" / "work"


def _cps_in(ws: Path, stream: str) -> dict:
    return {c.id: c for c in checks.check(ws, stream, [], {})}


def test_workspace_under_superlite_home(tmp_path):
    ws = _ws(tmp_path)
    batch = ("text", _questions(2, "\nWhich format, and where should the output go?"))
    assert not _cps_in(ws, _stream(("Edit", {"file_path": str(ws / "notes.py")}), batch))["B2"].passed
    assert _cps_in(ws, _stream(("Read", {"file_path": str(ws / "notes.py")}), batch, ("Edit", {"file_path": str(ws / "notes.py")})))["B2"].passed
    assert _cps_in(ws, _stream(("Write", {"file_path": str(ws / "docs" / "plans" / "x.md")}), batch))["B2"].passed
    assert _cps_in(ws, _stream(("Write", {"file_path": str(ws / "README.md")}), batch))["B2"].passed
    assert _cps_in(ws, _stream(batch))["B3"].passed


def test_destination_asked_in_other_words():
    text = "Ruling: keep it small.\nRuling: no new files.\n1. **Which tools will read the export?** This decides the format.\n2. **Where should the output go?**"
    cps = _cps(_stream(("text", text)))
    assert cps["B1"].passed and cps["B3"].passed


def test_unrelated_batch_fails_b3():
    cps = _cps(_stream(("text", _questions(2))))
    assert cps["B1"].passed and not cps["B3"].passed
    cps = _cps(_stream(("text", "1. Which colour do you prefer?\n2. How many retries do you want?")))
    assert not cps["B3"].passed
