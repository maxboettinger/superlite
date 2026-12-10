"""Session transcript collector: lookup by session id and nodes and calls of a root file with its subagent files."""
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_session  # noqa: E402
from tools.bench.bench_record import Call, Usage  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures" / "session_run"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    return tmp_path


def _place(base: Path, work: Path) -> Path:
    folder = base / "projects" / "".join(c if c.isalnum() else "-" for c in str(work))
    folder.mkdir(parents=True)
    shutil.copy(FIX / "s1.jsonl", folder / "s1.jsonl")
    shutil.copytree(FIX / "s1", folder / "s1")
    return folder / "s1.jsonl"


def _nodes(path: Path):
    nodes, calls = bench_session.collect_session(path)
    return {n.id: n for n in nodes}, calls


def test_find_default_folder(home, tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    t = _place(home / ".claude", work)
    assert bench_session.find_transcript("s1", work, None) == t


def test_find_account_folder(home, tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    d = tmp_path / "acct"
    t = _place(d, work)
    assert bench_session.find_transcript("s1", work, str(d)) == t
    assert bench_session.find_transcript("s1", work, None) is None


def test_find_missing_none(home, tmp_path):
    assert bench_session.find_transcript("nope", tmp_path / "work", None) is None


def test_lines_count_once():
    _, calls = _nodes(FIX / "s1.jsonl")
    assert calls["m1"].usage.output == 258
    assert calls["m1"] == Call("s1", 0, calls["m1"].usage) and calls["m2"].seq == 1


def test_reasoning_from_transcript():
    _, calls = _nodes(FIX / "s1.jsonl")
    assert calls["m1"].usage.reasoning == 157
    assert calls["m1"].usage == Usage(4, 10, 0, 20, 258, 157)
    assert calls["m12"].usage.reasoning is None


def test_node_fields():
    nodes, calls = _nodes(FIX / "s1.jsonl")
    root, child = nodes["s1"], nodes["tu1"]
    assert (root.launch, root.depth, root.parent, root.model) == ("headless", 0, None, "claude-test-1")
    assert (child.launch, child.role, child.model, child.depth, child.parent) == ("agent", "superlite:researcher", "claude-sub-1", 1, "s1")
    assert calls["m9"].node == "tu1"


def test_nested_parent():
    nodes, calls = _nodes(FIX / "s1.jsonl")
    n = nodes["tu2"]
    assert (n.parent, n.depth) == ("tu1", 2)
    assert calls["m10"] == Call("tu2", 0, calls["m10"].usage) and calls["m11"].seq == 1


def test_subagent_without_meta():
    nodes, _ = _nodes(FIX / "s1.jsonl")
    n = nodes["a3"]
    assert (n.parent, n.depth) == ("s1", 1)
    assert len(nodes) == 4


def test_no_subagents_folder(tmp_path):
    shutil.copy(FIX / "s1.jsonl", tmp_path / "s1.jsonl")
    nodes, calls = bench_session.collect_session(tmp_path / "s1.jsonl")
    assert [n.id for n in nodes] == ["s1"] and set(calls) == {"m1", "m2"}


def test_missing_root_file(tmp_path):
    shutil.copytree(FIX / "s1", tmp_path / "s1")
    nodes, calls = bench_session.collect_session(tmp_path / "s1.jsonl")
    assert nodes[0].id == "s1" and nodes[0].depth == 0 and len(nodes) == 4
    assert "m1" not in calls and "m9" in calls


def test_deeply_nested_line_is_skipped(tmp_path):
    deep = "[" * 100000 + "]" * 100000
    line = (FIX / "s1.jsonl").read_text().splitlines()[2]
    (tmp_path / "s1.jsonl").write_text(deep + "\n" + line + "\n")
    nodes, calls = bench_session.collect_session(tmp_path / "s1.jsonl")
    assert [n.id for n in nodes] == ["s1"] and set(calls) == {"m2"}


def test_many_message_ids_linear(tmp_path):
    import json
    import time

    rows = [json.dumps({"type": "assistant", "message": {"id": f"m{i}", "usage": {"output_tokens": 1}}}) for i in range(60000)]
    (tmp_path / "s1.jsonl").write_text("\n".join(rows) + "\n")
    t0 = time.monotonic()
    _, calls = bench_session.collect_session(tmp_path / "s1.jsonl")
    assert len(calls) == 60000 and calls["m59999"].seq == 59999
    assert time.monotonic() - t0 < 5
