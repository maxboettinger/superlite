"""bench_events: the flat event view of a stream, first_index and the task module loader."""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_events  # noqa: E402


def _line(blocks: list, mid: str = "m1", parent: str | None = None) -> dict:
    return {"type": "assistant", "parent_tool_use_id": parent, "message": {"id": mid, "content": blocks}}


def _stream(*rows: dict) -> str:
    return "\n".join(json.dumps(r) for r in rows) + "\n"


def _tool(name: str, inp: dict, i: str = "t") -> dict:
    return {"type": "tool_use", "id": i, "name": name, "input": inp}


def test_events_and_first_index():
    text = _stream(
        _line([_tool("Skill", {"skill": "superlite:brainstorming"}, "a")], "m1"),
        _line([_tool("Edit", {"file_path": "x"}, "b")], "m1"),
    )
    evs = bench_events.events(text)
    assert evs[0] == bench_events.Event(0, "tool", "Skill", {"skill": "superlite:brainstorming"}, "", 1)
    assert evs[1].name == "Edit" and evs[1].i == 1
    assert bench_events.first_index(evs, "tool", {"Edit", "Write"}) == 1
    assert bench_events.first_index(evs, "tool", {"Bash"}) is None


def test_turn_numbers():
    text = _stream(_line([_tool("Read", {}, "a")], "m1"), _line([_tool("Read", {}, "b")], "m2"))
    assert [e.turn for e in bench_events.events(text)] == [1, 2]


def test_assistant_text():
    evs = bench_events.events(_stream(_line([{"type": "text", "text": "hello"}])))
    assert [(e.kind, e.text, e.name) for e in evs] == [("text", "hello", "")]


def test_bad_lines_skipped():
    assert bench_events.events("not json\n\n[1]\n") == []


def test_two_checks_no_collision(tmp_path):
    mods = []
    for tid in ("alpha", "beta"):
        d = tmp_path / tid
        d.mkdir()
        (d / "checks.py").write_text(f"NAME = {tid!r}\n")
        mods.append(bench_events.load_module(d / "checks.py"))
    assert [m.NAME for m in mods] == ["alpha", "beta"]
    assert mods[0].__name__ == "bench_task_alpha_checks"
    assert "checks" not in sys.modules


def test_pyproject_excludes_tasks():
    text = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    ty_part = text.split("[tool.ty.src]")[1].split("[[tool.ty.overrides]]")[0]
    ruff_part = text.split("[tool.ruff]")[1].split("[tool.ruff.lint]")[0]
    assert '    "bench/capabilities/tasks/**",\n' in ty_part
    assert '    "bench/capabilities/tasks",\n' in ruff_part


def test_rel_path_under_workspace(tmp_path):
    ws = tmp_path / ".superlite" / "bench" / "runs" / "r1" / "x.1.1" / "work"
    assert bench_events.rel_path(ws, str(ws / "src" / "greet.py")) == "src/greet.py"
    assert bench_events.rel_path(ws, str(ws / "greet.py")) == "greet.py"
    assert bench_events.rel_path(ws, "docs/plans/x.md") == "docs/plans/x.md"
    assert bench_events.rel_path(ws, "docs\\plans\\x.md") == "docs/plans/x.md"


def test_rel_path_symlinked_tmp(tmp_path):
    real = tmp_path / "real"
    (real / "work").mkdir(parents=True)
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    assert bench_events.rel_path(link / "work", str(real / "work" / "a" / "b.py")) == "a/b.py"
    assert bench_events.rel_path(real / "work", str(link / "work" / "a" / "b.py")) == "a/b.py"


def test_rel_path_outside_unchanged(tmp_path):
    ws = tmp_path / "work"
    ws.mkdir()
    outside = str(tmp_path / "other" / "x.py")
    assert bench_events.rel_path(ws, outside) == outside.replace("\\", "/")
    assert bench_events.rel_path(ws, "") == ""
    assert bench_events.rel_path(ws, str(tmp_path / "work2" / "x.py")) == str(tmp_path / "work2" / "x.py").replace("\\", "/")
