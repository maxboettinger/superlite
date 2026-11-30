# tests/scripts/test_fleet_wait_tests_record_1197.py - fleet wait --tests judges record runs and names snapshot images (#1197, #1203)
import json, os
import pytest
from test_fleet_io import io  # the fleet_io module, its scripts folder on sys.path
import run_tests  # noqa: E402

IMAGES = {"path": "/x/.build/snapshot-artifacts", "files": 2}


def finished(tmp_path, capsys, **data):  # (summary path, test_result of it, stdout lines)
    path = tmp_path / "S.json"
    path.write_text(json.dumps(data))
    result = io.test_result(path)
    return path, result, capsys.readouterr().out.splitlines()


def record(tmp_path, capsys, copied=(), removed=(), **extra):
    refs = {"copied": list(copied), "removed": list(removed), "not_copied": []}
    return finished(tmp_path, capsys, mode="record", passed=0, failed=3, skipped=0, references=refs, **extra)


def test_record_copied_is_green(tmp_path, capsys):
    path, result, out = record(tmp_path, capsys, copied=["Tests/__Snapshots__/A/a.png"])
    assert result["status"] == "GREEN" and result["id"] == "tests"
    assert out[0].startswith(f"tests {path} GREEN tests (record): 0 passed, 3 failed")
    assert out[1:] == ["run_tests: record: copied 1, removed 0, not copied 0",
                       "run_tests:   copied: Tests/__Snapshots__/A/a.png"]
    assert io.wave_failure(result) is False


def test_record_removed_is_green(tmp_path, capsys):
    _, result, out = record(tmp_path, capsys, removed=["Tests/__Snapshots__/A/b.png"])
    assert result["status"] == "GREEN"
    assert "run_tests:   removed: Tests/__Snapshots__/A/b.png" in out


def test_record_nothing_is_red(tmp_path, capsys):
    path, result, out = record(tmp_path, capsys, error="record: nothing recorded")
    assert result["status"] == "RED"
    assert out[0].startswith(f"tests {path} RED ")
    assert out[1:] == ["run_tests: record: copied 0, removed 0, not copied 0"]


def test_red_record_run_prints_no_image_line(tmp_path, capsys):
    path, result, out = record(tmp_path, capsys, error="record: nothing recorded", snapshot_artifacts=IMAGES)
    assert result["status"] == "RED"
    assert out[1:] == ["run_tests: record: copied 0, removed 0, not copied 0"]
    assert not any("snapshot images" in line for line in out)


def test_record_without_references_is_red(tmp_path, capsys):
    _, result, out = finished(tmp_path, capsys, mode="record", passed=2, failed=0, skipped=0)
    assert result["status"] == "RED"
    assert "run_tests: record: copied 0, removed 0, not copied 0" in out


@pytest.mark.skipif(os.name == "nt", reason="pid_alive has no probe on Windows")
def test_live_record_run_without_references_still_runs(tmp_path, capsys):
    (tmp_path / "S.pid").write_text(str(os.getpid()))
    _, result, out = finished(tmp_path, capsys, mode="record", passed=0, failed=3, skipped=0)
    assert result is None and out == []


def test_red_run_names_snapshot_images(tmp_path, capsys):
    path, result, out = finished(tmp_path, capsys, mode="fast", passed=2, failed=1, snapshot_artifacts=IMAGES)
    assert result["status"] == "RED"
    assert out[1:] == [f"tests {path} snapshot images: /x/.build/snapshot-artifacts (2 files)"]


def test_one_snapshot_image_is_singular(tmp_path, capsys):
    path, _, out = finished(tmp_path, capsys, mode="fast", passed=0, failed=1,
                            snapshot_artifacts={**IMAGES, "files": 1})
    assert out[1:] == [f"tests {path} snapshot images: /x/.build/snapshot-artifacts (1 file)"]


def test_green_run_names_no_images(tmp_path, capsys):
    _, result, out = finished(tmp_path, capsys, mode="fast", passed=1, failed=0, snapshot_artifacts=IMAGES)
    assert result["status"] == "GREEN"
    assert len(out) == 1 and "snapshot images" not in out[0]


def test_plain_run_unchanged(tmp_path, capsys):
    data = {"mode": "fast", "passed": 0, "failed": 1, "skipped": 0}
    path, result, out = finished(tmp_path, capsys, **data)
    assert result["status"] == "RED"
    assert out == [f"tests {path} RED {run_tests.summary_line(data)}"]
