"""F-T1-1: corpus writers use a unique private temp file, so overlapping writers never share one."""

from __future__ import annotations

import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bench"))
from guard_replay import corpus  # noqa: E402


def _expected(rows: list[dict]) -> str:
    return "".join(corpus.json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows)


def test_overlapping_writers_leave_one_whole_file(tmp_path, monkeypatch):
    path = tmp_path / "data" / "corpus.jsonl"
    rows = {
        "a": [{"w": "a", "i": i, "pad": "x" * 40} for i in range(50)],
        "b": [{"w": "b", "i": i} for i in range(3)],
    }
    # Both writers hold their temp file open before either writes a row.
    barrier = threading.Barrier(2, timeout=10)
    waited: set[int] = set()
    real_dumps = corpus.json.dumps

    def dumps(*args, **kwargs):
        me = threading.get_ident()
        if me not in waited:
            waited.add(me)
            barrier.wait()
        return real_dumps(*args, **kwargs)

    monkeypatch.setattr(corpus.json, "dumps", dumps)
    errors: list[BaseException] = []

    def write(key: str) -> None:
        try:
            corpus.write_jsonl(path, rows[key])
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=write, args=(k,)) for k in rows]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)
    monkeypatch.undo()

    assert errors == []
    assert path.read_text(encoding="utf-8") in {_expected(rows["a"]), _expected(rows["b"])}
    assert sorted(p.name for p in path.parent.iterdir()) == ["corpus.jsonl"]


def test_failed_write_removes_its_temp_file(tmp_path, monkeypatch):
    path = tmp_path / "corpus.jsonl"

    def boom(*args, **kwargs):
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(corpus.json, "dumps", boom)
    with pytest.raises(RuntimeError):
        corpus.write_jsonl(path, [{"x": 1}])
    assert list(tmp_path.iterdir()) == []


def test_write_private_text_is_private(tmp_path):
    path = tmp_path / "x" / "report.json"
    corpus.write_private(path, "{}\n")
    assert path.read_text(encoding="utf-8") == "{}\n"
    assert corpus.os.stat(path).st_mode & 0o777 == 0o600
    assert corpus.os.stat(path.parent).st_mode & 0o777 == 0o700
    assert sorted(p.name for p in path.parent.iterdir()) == ["report.json"]
