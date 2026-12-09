"""The reader sites call jsonfile.read_object (#1523)."""
import sys
from pathlib import Path

import pytest

SCRIPTS = (Path(__file__).resolve().parents[2] / "skills"
           / "subagent-driven-development" / "scripts")
sys.path.insert(0, str(SCRIPTS))
import autocommit  # noqa: E402
import jsonfile  # noqa: E402
import plan_tools  # noqa: E402
import run_archive  # noqa: E402
import telemetry_export  # noqa: E402
import testcmd  # noqa: E402


@pytest.fixture
def seen(monkeypatch):
    calls = []
    real = jsonfile.read_object

    def rec(path, **kw):
        calls.append((Path(path), kw))
        return real(path, **kw)
    monkeypatch.setattr(jsonfile, "read_object", rec)
    return calls


def test_autocommit_read_config_uses_read_object(tmp_path, seen):
    p = tmp_path / autocommit.CONFIG
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text('{"x": 1}')
    assert autocommit.read_config(tmp_path) == {"x": 1}
    p.write_text("[" * 100000)
    assert autocommit.read_config(tmp_path) == {}
    assert [c[0] for c in seen] == [p, p]


def test_telemetry_export_reads_with_errors_replace(tmp_path, seen):
    d = tmp_path / "a" / "b" / "c" / "20260101-000000"
    d.mkdir(parents=True)
    (d / "run.json").write_bytes(b'{"run_id": "r\xff1"}')
    (d / "test-summary-1.json").write_text('{"passed": 1}')
    rows = list(telemetry_export._archive(d))
    assert seen and all(kw == {"errors": "replace"} for _, kw in seen)
    assert {p.name for p, _ in seen} == {"run.json", "build-report.json", "test-summary-1.json"}
    assert any("�" in str(r.get("run")) for r in rows)
    assert any(r["kind"] == "tests" for r in rows)


def test_testcmd_read_map_uses_read_object(tmp_path, seen):
    m = tmp_path / testcmd.TEST_MAP
    m.parent.mkdir(parents=True)
    m.write_text("{}")
    testcmd.select_affected(str(tmp_path), [])
    assert m in [p for p, _ in seen]


def test_run_archive_read_manifest_uses_read_object(tmp_path, seen):
    m = tmp_path / run_archive.MANIFEST
    assert run_archive.read_manifest(tmp_path) == {}
    for text, want in (("{nope", {}), ("[1]", {}), ('{"a": 1}', {"a": 1})):
        m.write_text(text)
        assert run_archive.read_manifest(tmp_path) == want
    assert [p for p, _ in seen] == [m] * 4


def test_plan_tools_sent_records_use_read_object(tmp_path, seen):
    s = tmp_path / "sent.json"
    s.write_text('{"T1": {}}')
    assert plan_tools._sent_records(s) == {"T1": {}}
    assert [p for p, _ in seen] == [s]
