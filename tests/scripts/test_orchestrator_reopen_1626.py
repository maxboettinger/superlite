"""orchestrator set after end: a lead's archived run comes back (#1626, #1607)."""
from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

import pytest
from test_orchestrator_end_archive_843 import dest_of
from helpers.workflow import make_run
from helpers import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import orchestrator  # noqa: E402
import run_archive  # noqa: E402

DOCS = Path(__file__).resolve().parents[2] / "docs"


@pytest.fixture(autouse=True)
def session(monkeypatch):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "sess-a")


def _set(sd, capsys):
    capsys.readouterr()
    rc = orchestrator.main(["set", "ai", "--plan", str(sd)])
    out, err = capsys.readouterr()
    return rc, out, err


def _ended(tmp_path, capsys, **kw):
    main, wt, sd, plan = make_run(tmp_path, **kw)
    assert _set(sd, capsys)[0] == 0
    start = orchestrator.run_start(sd)
    (sd / "progress.md").write_text("- a\n", encoding="utf-8")
    (sd / "incidents.jsonl").write_text("{}\n", encoding="utf-8")
    (sd / "dispatch-log.jsonl").write_text('{"d":1}\n', encoding="utf-8")
    (sd / "scratch").mkdir()
    (sd / "scratch" / "drive.py").write_text("print(1)\n", encoding="utf-8")
    line = orchestrator.end(sd)
    return sd, Path(dest_of(line)), start


def _manifest(run):
    return json.loads((run / "run.json").read_text(encoding="utf-8"))


def test_set_after_end_restores_the_ledger(tmp_path, capsys):
    sd, run, start = _ended(tmp_path, capsys)
    back = sorted(p.name for p in run.iterdir()
                  if p.name not in ("run.json", "plan.md", "build-report.md", "build-report.json", "scratch"))
    assert "orchestrator.json" in back

    rc, out, _ = _set(sd, capsys)

    assert rc == 0
    first = out.splitlines()[0]
    assert first == f"orchestrator: run reopened; {len(back)} files back from {run}; scratch folder restored"
    assert (sd / "progress.md").read_text(encoding="utf-8") == "- a\n"
    assert (sd / "incidents.jsonl").read_text(encoding="utf-8") == "{}\n"
    assert (sd / "dispatch-log.jsonl").read_text(encoding="utf-8") == '{"d":1}\n'
    assert (sd / "stable.json").is_file()
    assert (sd / "briefs" / "T1.md").read_text(encoding="utf-8") == "t1"
    assert (sd / "scratch" / "drive.py").read_text(encoding="utf-8") == "print(1)\n"
    assert not run.exists()
    assert orchestrator.run_start(sd) == start


def test_progress_after_end_follows_the_archived_lines(tmp_path, capsys):
    sd, run, _ = _ended(tmp_path, capsys)
    (sd / "progress.md").write_text("- b\n", encoding="utf-8")

    _set(sd, capsys)

    assert (sd / "progress.md").read_text(encoding="utf-8") == "- a\n- b\n"


def test_end_records_lead_brief_hash(tmp_path, capsys):
    sd, run, _ = _ended(tmp_path, capsys)
    h = orchestrator.lead_brief_hash(sd)
    assert h and _manifest(run)["lead_brief"] == h

    (tmp_path / "x").mkdir()
    sd2, run2, _ = _ended(tmp_path / "x", capsys, brief="")
    assert orchestrator.lead_brief_hash(sd2) is None
    assert _manifest(run2)["lead_brief"] is None


def test_set_outside_a_lead_worktree_starts_fresh(tmp_path, capsys):
    sd, run, _ = _ended(tmp_path, capsys)
    (sd / "briefs" / "lead.md").unlink()

    rc, out, _ = _set(sd, capsys)

    assert rc == 0 and "run reopened" not in out
    assert run.exists()


def test_set_keeps_the_archive_after_a_brief_rewrite(tmp_path, capsys):
    sd, run, _ = _ended(tmp_path, capsys)
    (sd / "briefs" / "lead.md").write_text("# Lead brief: B7 (other)\n", encoding="utf-8")

    assert "run reopened" not in _set(sd, capsys)[1]
    assert run.exists()


def test_build_brief_after_end_starts_fresh(tmp_path, capsys):
    sd, run, _ = _ended(tmp_path, capsys)
    (sd / "briefs" / "lead-build.md").write_text("# Lead brief: B7 (build)\n", encoding="utf-8")

    assert "run reopened" not in _set(sd, capsys)[1]
    assert run.exists()


def test_set_keeps_an_archive_of_another_batch(tmp_path, capsys):
    sd, run, _ = _ended(tmp_path, capsys)
    m = _manifest(run)
    m["batch"] = "B8"
    (run / "run.json").write_text(json.dumps(m), encoding="utf-8")

    assert "run reopened" not in _set(sd, capsys)[1]
    assert run.exists()


def test_archive_without_lead_brief_key_stays(tmp_path, capsys):
    sd, run, _ = _ended(tmp_path, capsys)
    m = _manifest(run)
    del m["lead_brief"]
    (run / "run.json").write_text(json.dumps(m), encoding="utf-8")

    assert "run reopened" not in _set(sd, capsys)[1]
    assert run.exists()


def test_set_with_an_open_run_reopens_nothing(tmp_path, capsys):
    main, wt, sd, plan = make_run(tmp_path)
    _set(sd, capsys)

    assert orchestrator.reopen(sd) is None


def test_plan_lead_reopens(tmp_path, capsys):
    sd, run, _ = _ended(tmp_path, capsys, brief="# Lead brief: plan /x/p.md\n")

    assert "run reopened" in _set(sd, capsys)[1]
    assert not run.exists()


def test_reopen_from_another_session_keeps_start(tmp_path, capsys, monkeypatch):
    sd, run, start = _ended(tmp_path, capsys, stable=False)
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "sess-b")

    assert "run reopened" in _set(sd, capsys)[1]

    assert orchestrator.run_start(sd) == start
    run2 = Path(dest_of(orchestrator.end(sd)))
    assert not (run2 / "leftovers" / "progress.md").exists()
    assert (run2 / "progress.md").is_file()


def test_trimmed_archive_names_missing_files(tmp_path, capsys):
    sd, run, _ = _ended(tmp_path, capsys)
    (run / "stable.json").unlink()

    out = _set(sd, capsys)[1]

    assert "; trimmed from the archive: stable.json" in out.splitlines()[0]


def test_incomplete_restore_is_reported(tmp_path, capsys, monkeypatch):
    sd, run, _ = _ended(tmp_path, capsys)
    real = shutil.move

    def move(src, dst, *a, **k):
        if str(src).endswith("stable.json"):
            raise OSError("busy")
        return real(src, dst, *a, **k)

    monkeypatch.setattr(shutil, "move", move)

    rc, out, err = _set(sd, capsys)

    assert rc == 0
    assert "orchestrator: reopen left stable.json in " in err
    assert ", which no longer counts as a run; move them back by hand" in err
    assert run.exists()


def test_reopen_failure_keeps_set_going(tmp_path, capsys, monkeypatch):
    sd, run, _ = _ended(tmp_path, capsys)

    def boom(*a, **k):
        raise OSError("disk")

    monkeypatch.setattr(run_archive, "restore", boom)

    rc, out, err = _set(sd, capsys)

    assert rc == 0
    assert "orchestrator: reopen failed: " in err
    assert "run reopened" not in out


def test_reopened_run_ends_whole_again(tmp_path, capsys):
    sd, run, _ = _ended(tmp_path, capsys)
    _set(sd, capsys)

    run2 = Path(dest_of(orchestrator.end(sd)))

    assert "- a\n" in (run2 / "progress.md").read_text(encoding="utf-8")
    assert (run2 / "scratch" / "drive.py").is_file()


def test_end_counts_folders_toward_the_scratch_cap(tmp_path):
    main, wt, sd, plan = make_run(tmp_path)
    for i in range(65):
        (sd / "scratch" / f"d{i}").mkdir(parents=True)

    line = orchestrator.end(sd)

    assert "; scratch folder removed (65 entries, 0.0 MB: over the archive cap of 64 entries and 10 MB)" in line
    assert not (sd / "scratch").exists()


def test_end_scratch_move_failure_leaves_no_partial_copy(tmp_path, monkeypatch):
    main, wt, sd, plan = make_run(tmp_path)
    (sd / "scratch").mkdir()
    (sd / "scratch" / "a.py").write_text("1", encoding="utf-8")
    real = shutil.move

    def move(src, dst, *a, **k):
        if Path(src).name == "scratch" and Path(dst).name == "scratch":
            Path(dst).mkdir()
            (Path(dst) / "part").write_text("x", encoding="utf-8")
            raise OSError("full")
        return real(src, dst, *a, **k)

    monkeypatch.setattr(shutil, "move", move)

    line = orchestrator.end(sd)

    dest = Path(dest_of(line))
    assert not (dest / "scratch").exists()
    assert "scratch" not in _manifest(dest)["files"]
    assert not (sd / "scratch").exists()
    assert re.search(r"; scratch folder removed(?!\s*\()", line)


def test_docs_name_reopen():
    row = next(ln for ln in (DOCS / "tools.md").read_text(encoding="utf-8").splitlines() if ln.startswith("| `orchestrator` |"))
    assert "(#1626)" in row


def test_symlinked_archive_run_is_never_followed(tmp_path, capsys):
    sd, run, _ = _ended(tmp_path, capsys)
    target = tmp_path / "elsewhere" / run.name
    target.parent.mkdir()
    shutil.move(str(run), str(target))
    run.symlink_to(target, target_is_directory=True)

    assert "run reopened" not in _set(sd, capsys)[1]
    assert target.is_dir()
    assert (target / "run.json").is_file()
    assert not (sd / "progress.md").exists()


def test_symlinked_archive_run_with_another_target_name_is_never_followed(tmp_path, capsys):
    sd, run, _ = _ended(tmp_path, capsys)
    target = tmp_path / "elsewhere" / "Y"
    target.parent.mkdir()
    shutil.move(str(run), str(target))
    run.symlink_to(target, target_is_directory=True)

    assert "run reopened" not in _set(sd, capsys)[1]
    assert (target / "run.json").is_file()
    assert (target / "progress.md").is_file()
    assert not (sd / "progress.md").exists()
