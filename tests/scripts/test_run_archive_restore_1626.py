"""run_archive.restore: an archived run merges back into the state folder (#1626)."""
from __future__ import annotations

import pathlib
import shutil
import sys

import pytest
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import run_archive  # noqa: E402


@pytest.fixture(autouse=True)
def private_home(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


def _put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _archive(tmp_path):
    run = tmp_path / "runs" / "r1"
    _put(run / "run.json", "{}")
    _put(run / "plan.md", "plan")
    _put(run / "progress.md", "- a\n")
    _put(run / "stable.json", "{}")
    _put(run / "briefs" / "T1.md", "brief")
    _put(run / "scratch" / "drive.py", "print(1)\n")
    _put(run / "leftovers" / "lint-log.jsonl", "{}\n")
    sd = tmp_path / ".superlite"
    sd.mkdir()
    return run, sd


def test_restore_moves_entries_back_and_removes_the_archive(tmp_path):
    run, sd = _archive(tmp_path)

    got = run_archive.restore(run, sd)

    assert got == ["briefs", "lint-log.jsonl", "progress.md", "scratch", "stable.json"]
    assert not run.exists()
    assert (sd / "briefs" / "T1.md").read_text(encoding="utf-8") == "brief"
    assert (sd / "scratch" / "drive.py").read_text(encoding="utf-8") == "print(1)\n"
    assert not (sd / "run.json").exists()
    assert not (sd / "plan.md").exists()


@pytest.mark.parametrize("name", ["progress.md", "incidents.jsonl", "dispatch-log.jsonl", "test-summary-x.log"])
def test_restore_joins_logs_archived_first(tmp_path, name):
    run, sd = _archive(tmp_path)
    _put(run / name, "- a")
    _put(sd / name, "- b\n")

    run_archive.restore(run, sd)

    assert (sd / name).read_text(encoding="utf-8") == "- a\n- b\n"
    assert not run.exists()


def test_restore_keeps_newer_state_file(tmp_path):
    run, sd = _archive(tmp_path)
    _put(run / "test-summary.json", "old")
    _put(sd / "test-summary.json", "new")

    got = run_archive.restore(run, sd)

    assert (sd / "test-summary.json").read_text(encoding="utf-8") == "new"
    assert "test-summary.json" in got
    assert not run.exists()


def test_restore_merges_folders(tmp_path):
    run, sd = _archive(tmp_path)
    _put(run / "briefs" / "F1.md", "f1")
    _put(sd / "scratch" / "new.py", "n")
    _put(sd / "briefs" / "lead.md", "lead")

    run_archive.restore(run, sd)

    assert (sd / "scratch" / "new.py").is_file()
    assert (sd / "scratch" / "drive.py").is_file()
    assert (sd / "briefs" / "lead.md").read_text(encoding="utf-8") == "lead"
    assert (sd / "briefs" / "F1.md").read_text(encoding="utf-8") == "f1"


def test_restore_never_follows_links(tmp_path):
    run, sd = _archive(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (sd / "scratch").symlink_to(outside, target_is_directory=True)

    got = run_archive.restore(run, sd)

    assert list(outside.iterdir()) == []
    assert (sd / "scratch").is_symlink()
    assert (run / "scratch" / "drive.py").is_file()
    assert "scratch" not in got
    assert (run / "run.json").is_file()


def test_restore_partial_marks_manifest_reopened(tmp_path):
    run, sd = _archive(tmp_path)
    run = pathlib.Path(shutil.move(str(run), str(sd / "runs" / "r1")))
    (sd / "scratch").symlink_to(tmp_path, target_is_directory=True)
    assert run in run_archive.run_dirs(sd)

    run_archive.restore(run, sd)

    m = run_archive.read_manifest(run)
    assert "reopened" in m
    assert m["files"] == ["plan.md", "scratch"]
    assert run_archive.run_dirs(sd) == []


def test_restore_keeps_archive_when_an_entry_stays(tmp_path, monkeypatch):
    run, sd = _archive(tmp_path)
    real = shutil.move

    def move(src, dst, *a, **k):
        if str(src).endswith("stable.json"):
            raise OSError("busy")
        return real(src, dst, *a, **k)

    monkeypatch.setattr(shutil, "move", move)

    got = run_archive.restore(run, sd)

    assert "stable.json" not in got
    assert "progress.md" in got
    assert (run / "stable.json").is_file()
    assert not (sd / "stable.json").exists()


def test_restore_missing_run(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()

    assert run_archive.restore(tmp_path / "missing", sd) == []
    assert list(sd.iterdir()) == []


def test_restore_failed_log_write_keeps_the_live_log(tmp_path, monkeypatch):
    run, sd = _archive(tmp_path)
    _put(sd / "progress.md", "- live\n")
    real = pathlib.Path.write_bytes

    def write(self, data):
        real(self, data[:2])
        raise OSError("disk full")

    monkeypatch.setattr(pathlib.Path, "write_bytes", write)

    run_archive.restore(run, sd)

    assert (sd / "progress.md").read_text(encoding="utf-8") == "- live\n"
    assert (run / "progress.md").read_text(encoding="utf-8") == "- a\n"
    assert sorted(p.name for p in sd.iterdir() if "progress" in p.name or p.name.endswith(".tmp")) == ["progress.md"]
