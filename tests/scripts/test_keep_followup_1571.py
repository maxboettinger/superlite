import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(HERE))
import run_archive  # noqa: E402
import superlite.core.stores.archive as core_archive  # noqa: E402


@pytest.fixture
def env(tmp_path, monkeypatch):
    r = tmp_path / "r"
    sd = r / ".superlite"
    sd.mkdir(parents=True)
    (sd / "progress.md").write_bytes(b"prog")
    (r / "docs" / "plans").mkdir(parents=True)
    monkeypatch.setattr(run_archive, "archive_dir", lambda _sd: tmp_path / "runs")
    monkeypatch.setattr(core_archive, "archive_dir", lambda _sd: tmp_path / "runs")  # run_dirs moved there (W2.0)
    return r, sd


def archived(r, name, plan):
    d = r.parent / "runs" / name
    d.mkdir(parents=True)
    (d / "run.json").write_text(json.dumps({"worktree": str(r), "plan": str(plan)}))


def mkplan(r, name):
    p = r / "docs" / "plans" / name
    p.write_text("plan")
    return p


def test_followup_beside_earlier_plan(env):
    r, sd = env
    plan = mkplan(r, "2026-12-01-x.md")
    archived(r, "20261201-100000-x", plan)
    assert run_archive.keep_followup(str(sd)) == (str(plan), ["docs/plans/2026-12-01-x.followup.progress.md"])
    assert (r / "docs/plans/2026-12-01-x.followup.progress.md").read_bytes() == b"prog"


def test_followup_second_copy_gets_suffix(env):
    r, sd = env
    archived(r, "20261201-100000-x", mkplan(r, "2026-12-01-x.md"))
    run_archive.keep_followup(str(sd))
    (sd / "progress.md").write_bytes(b"other")
    assert run_archive.keep_followup(str(sd))[1] == ["docs/plans/2026-12-01-x.followup-2.progress.md"]
    (sd / "progress.md").write_bytes(b"prog")
    assert run_archive.keep_followup(str(sd))[1] == ["docs/plans/2026-12-01-x.followup.progress.md"]


def test_followup_newest_run_wins(env):
    r, sd = env
    archived(r, "20261201-100000-a", mkplan(r, "2026-12-01-a.md"))
    archived(r, "20261202-100000-b", mkplan(r, "2026-12-02-b.md"))
    assert run_archive.keep_followup(str(sd))[1] == ["docs/plans/2026-12-02-b.followup.progress.md"]


def test_followup_skips_superlite_and_missing_plans(env):
    r, sd = env
    inner = sd / "plan.md"
    inner.write_text("p")
    archived(r, "20261201-100000-a", inner)
    archived(r, "20261202-100000-b", r / "docs" / "plans" / "gone.md")
    assert run_archive.keep_followup(str(sd)) == ("", [])


def test_followup_newest_ineligible_run_does_not_fall_back(env):
    r, sd = env
    archived(r, "20261201-100000-a", mkplan(r, "2026-12-01-a.md"))
    inner = sd / "plan.md"
    inner.write_text("p")
    archived(r, "20261202-100000-b", inner)
    assert run_archive.keep_followup(str(sd)) == ("", [])
    assert [p.name for p in (r / "docs" / "plans").iterdir()] == ["2026-12-01-a.md"]


def test_followup_archive_none_and_outside_checkout(env, tmp_path):
    r, sd = env
    p = mkplan(r, "2026-12-01-a.md")
    p.write_text("# T\n\n**Archive:** none\n")
    archived(r, "20261201-100000-a", p)
    assert run_archive.keep_followup(str(sd)) == ("", [])
    out = tmp_path / "elsewhere.md"
    out.write_text("p")
    archived(r, "20261202-100000-b", out)
    assert run_archive.keep_followup(str(sd)) == ("", [])


def test_followup_inline_run_without_plan_is_skipped(env):
    r, sd = env
    archived(r, "20261201-100000-a", mkplan(r, "2026-12-01-a.md"))
    d = r.parent / "runs" / "20261202-100000-b"
    d.mkdir()
    (d / "run.json").write_text(json.dumps({"worktree": str(r), "plan": None}))
    assert run_archive.keep_followup(str(sd))[1] == ["docs/plans/2026-12-01-a.followup.progress.md"]


def test_followup_no_progress(env):
    r, sd = env
    archived(r, "20261201-100000-x", mkplan(r, "2026-12-01-x.md"))
    (sd / "progress.md").unlink()
    assert run_archive.keep_followup(str(sd)) == ("", [])


def test_followup_checkout_below_a_superlite_folder(tmp_path, monkeypatch):
    r = tmp_path / ".superlite" / "r"
    sd = r / ".superlite"
    sd.mkdir(parents=True)
    (sd / "progress.md").write_bytes(b"prog")
    (r / "docs" / "plans").mkdir(parents=True)
    monkeypatch.setattr(run_archive, "archive_dir", lambda _sd: r.parent / "runs")
    monkeypatch.setattr(core_archive, "archive_dir", lambda _sd: r.parent / "runs")  # run_dirs moved there (W2.0)
    plan = mkplan(r, "2026-12-01-x.md")
    archived(r, "20261201-100000-x", plan)
    assert run_archive.keep_followup(str(sd))[1] == ["docs/plans/2026-12-01-x.followup.progress.md"]
