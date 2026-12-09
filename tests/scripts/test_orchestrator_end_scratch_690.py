"""orchestrator end: the scratch folder (sd/scratch) is archived with the run, removed when over the cap or without a run (#690, #1607)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import orchestrator  # noqa: E402


@pytest.fixture(autouse=True)
def private_home(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


def test_end_archives_scratch_with_run(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "stable.json").write_text("{}", encoding="utf-8")
    (sd / "scratch" / "sub").mkdir(parents=True)
    (sd / "scratch" / "m.py").write_text("print(1)\n", encoding="utf-8")
    (sd / "scratch" / "sub" / "x.txt").write_text("x", encoding="utf-8")

    line = orchestrator.end(sd)

    assert line.startswith("orchestrator: run ended; 1 files moved to ")
    assert line.endswith("; scratch folder archived")
    dest = Path(line.split(" files moved to ")[1].split(";")[0])
    assert (dest / "scratch" / "m.py").is_file()
    assert (dest / "scratch" / "sub" / "x.txt").is_file()
    assert "scratch" in json.loads((dest / "run.json").read_text(encoding="utf-8"))["files"]
    assert not (sd / "scratch").exists()


def _fill(sd, n, size=1):
    (sd / "stable.json").write_text("{}", encoding="utf-8")
    (sd / "scratch").mkdir()
    for i in range(n):
        (sd / "scratch" / f"f{i}.txt").write_text("x" * size, encoding="utf-8")


def test_end_scratch_at_the_cap_is_archived(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    _fill(sd, 64)

    line = orchestrator.end(sd)

    assert line.endswith("; scratch folder archived")
    assert not (sd / "scratch").exists()


def test_end_removes_scratch_over_the_file_cap(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    _fill(sd, 65)

    line = orchestrator.end(sd)

    assert line.endswith("; scratch folder removed (65 entries, 0.0 MB: over the archive cap of 64 entries and 10 MB)")
    assert not (sd / "scratch").exists()
    dest = Path(line.split(" files moved to ")[1].split(";")[0])
    assert not (dest / "scratch").exists()


def test_end_removes_scratch_over_the_byte_cap(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrator, "SCRATCH_MAX_BYTES", 10)
    sd = tmp_path / ".superlite"
    sd.mkdir()
    _fill(sd, 1, size=11)

    line = orchestrator.end(sd)

    assert "; scratch folder removed (" in line
    assert "over the archive cap" in line
    assert not (sd / "scratch").exists()


def test_end_removes_scratch_without_run(tmp_path):
    sd = tmp_path / ".superlite"
    (sd / "scratch").mkdir(parents=True)
    (sd / "scratch" / "m.py").write_text("print(1)\n", encoding="utf-8")

    line = orchestrator.end(sd)

    assert line == f"orchestrator: nothing to end in {sd}; scratch folder removed"
    assert not (sd / "scratch").exists()


def test_end_without_scratch_unchanged(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "stable.json").write_text("{}", encoding="utf-8")

    line = orchestrator.end(sd)

    assert line.startswith("orchestrator: run ended; 1 files moved to ")
    assert "scratch folder" not in line

    empty = tmp_path / "empty" / ".superlite"
    empty.mkdir(parents=True)

    assert orchestrator.end(empty) == f"orchestrator: nothing to end in {empty}"


def test_end_scratch_symlink_keeps_target(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep", encoding="utf-8")
    (sd / "scratch").symlink_to(outside, target_is_directory=True)

    line = orchestrator.end(sd)

    assert not (sd / "scratch").is_symlink()
    assert not (sd / "scratch").exists()
    assert (outside / "keep.txt").exists()
    assert line.endswith("; scratch folder removed")


def test_end_scratch_plain_file(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "scratch").write_text("not a folder", encoding="utf-8")

    line = orchestrator.end(sd)

    assert not (sd / "scratch").exists()
    assert line.endswith("; scratch folder removed")


def test_end_survives_unremovable_scratch(tmp_path):
    import os

    if os.name == "nt" or os.geteuid() == 0:
        pytest.skip("permissions not enforced")
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "stable.json").write_text("{}", encoding="utf-8")
    locked = sd / "scratch" / "locked"
    locked.mkdir(parents=True)
    (locked / "x.txt").write_text("x", encoding="utf-8")
    locked.chmod(0o500)
    try:
        line = orchestrator.end(sd)
        assert line.startswith("orchestrator: run ended; 1 files moved to ")
        assert not (sd / "stable.json").exists()
        assert not line.endswith("; scratch folder removed")
    finally:
        for p in (locked, *tmp_path.glob("**/scratch/locked")):  # the folder may now sit in the archive
            if p.exists():
                p.chmod(0o700)
