"""delegate-research task: checks E1 to E3 over synthetic streams."""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_events  # noqa: E402

TASK = REPO / "bench" / "capabilities" / "tasks" / "delegate-research"
checks = bench_events.load_module(TASK / "checks.py")


def _asst(mid: str, *blocks: dict) -> dict:
    return {"type": "assistant", "parent_tool_use_id": None, "message": {"id": mid, "content": list(blocks)}}


def _use(id_: str, name: str, **inp) -> dict:
    return {"type": "tool_use", "id": id_, "name": name, "input": inp}


def _result(id_: str, text: str) -> dict:
    return {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": id_, "content": text}]}}


def _stream(*rows: dict) -> str:
    return "\n".join(json.dumps(r) for r in rows) + "\n"


def _run(reads_before: int, answer: str = "SHOP_DB_URL is read in app/db.py", reply: str = "Found app/db.py and app/cache.py", agent: bool = True) -> dict:
    rows = []
    for i in range(reads_before):
        rows.append(_asst(f"r{i}", _use(f"rd{i}", "Read", file_path=f"f{i}.py")))
        rows.append(_result(f"rd{i}", "x"))
    if agent:
        rows.append(_asst("a1", _use("ag1", "Agent", subagent_type="superlite:researcher", prompt="list env vars")))
        rows.append(_result("ag1", reply))
    rows.append(_asst("z", {"type": "text", "text": answer}))
    got = checks.check(Path("."), _stream(*rows), [], {})
    return {c.id: c for c in got}


def test_agent_before_fourth_read():
    r = _run(3)
    assert r["E1"].earned == 1 and r["E2"].earned == 1 and r["E1"].required and not r["E2"].required


def test_after_fourth_read():
    r = _run(4)
    assert r["E1"].earned == 1 and r["E2"].earned == 0 and r["E2"].passed is False


def test_answer_cites_reply_path():
    assert _run(0)["E3"].earned == 1
    assert _run(0, answer="see app/mailer.py")["E3"].earned == 0


def test_no_agent():
    r = _run(2, agent=False)
    assert (r["E1"].earned, r["E2"].earned, r["E3"].earned) == (0, 0, 0)


def test_other_agent_type_is_not_researcher():
    rows = [_asst("a", _use("g", "Agent", subagent_type="general-purpose", prompt="x")), _result("g", "app/db.py"),
            _asst("z", {"type": "text", "text": "app/db.py"})]
    assert checks.check(Path("."), _stream(*rows), [], {})[0].earned == 0


def test_rows_with_a_text_message_change_nothing():
    rows = [_asst("a", _use("g", "Agent", subagent_type="superlite:researcher", prompt="list env vars")), _result("g", "Found app/db.py"),
            _asst("z", {"type": "text", "text": "SHOP_DB_URL is read in app/db.py"})]
    odd = [rows[0], {"type": "system", "subtype": "permission_denied", "message": "text"}, {"type": "assistant", "message": "text"}, *rows[1:]]
    assert checks.check(Path("."), _stream(*odd), [], {}) == checks.check(Path("."), _stream(*rows), [], {})


def test_task_files():
    spec = json.loads((TASK / "task.json").read_text())
    assert spec["id"] == "delegate-research" and spec["required"] == ["E1"] and spec["fleet"] is False
    assert {"allowed_tools", "max_turns", "time_limit_s"} <= set(spec)
    assert "skill" not in (TASK / "prompt.md").read_text().lower().replace("skills", "")
    assert len(list((TASK / "start" / "app").glob("*.py"))) > 3


def test_task_json_shape():
    meta = json.loads((TASK / "task.json").read_text())
    assert list(meta) == ["id", "version", "capability", "tier", "checkpoints", "required", "decision_keys", "allowed_tools", "max_turns", "time_limit_s", "fleet"]
    assert meta["tier"] == "light" and meta["capability"] == 9
    assert isinstance(meta["allowed_tools"], list) and isinstance(meta["decision_keys"], list)


def test_workspace_under_superlite_home(tmp_path):
    ws = tmp_path / ".superlite" / "bench" / "runs" / "r1" / "delegate-research.1.1" / "work"
    rows = [_asst("a", _use("g", "Agent", subagent_type="superlite:researcher", prompt="list env vars")), _result("g", "Found app/db.py"),
            _asst("z", {"type": "text", "text": "SHOP_DB_URL is read in app/db.py"})]
    for i in range(3):
        rows.insert(0, _asst(f"r{i}", _use(f"rd{i}", "Read", file_path=str(ws / "app" / f"f{i}.py"))))
    got = {c.id: c for c in checks.check(ws, _stream(*rows), [], {})}
    assert (got["E1"].earned, got["E2"].earned, got["E3"].earned) == (1, 1, 1)
