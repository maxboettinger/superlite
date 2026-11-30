import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(HERE))
import run_archive  # noqa: E402


def test_plan_in_docs_plans_keeps_archives_beside_it(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "progress.md").write_bytes(b"prog")
    sp = tmp_path / "docs" / "superpowers" / "plans"
    sp.mkdir(parents=True)
    d = tmp_path / "docs" / "plans"
    d.mkdir(parents=True)
    plan = d / "2026-11-30-x.md"
    plan.write_bytes(b"plan")
    assert run_archive.keep_in_plans(str(plan), str(sd)) == ["docs/plans/2026-11-30-x.progress.md"]
    assert (d / "2026-11-30-x.progress.md").read_bytes() == b"prog"
    assert sorted(p.name for p in sp.iterdir()) == []


def test_plan_in_superpowers_plans_keeps_them_there(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "progress.md").write_bytes(b"prog")
    d = tmp_path / "docs" / "superpowers" / "plans"
    d.mkdir(parents=True)
    plan = d / "2026-11-30-x.md"
    plan.write_bytes(b"plan")
    assert run_archive.keep_in_plans(str(plan), str(sd)) == ["docs/superpowers/plans/2026-11-30-x.progress.md"]
    assert sorted(p.name for p in d.iterdir()) == ["2026-11-30-x.md", "2026-11-30-x.progress.md"]
    assert not (tmp_path / "docs" / "plans").exists()


def test_plan_elsewhere_uses_plans_dir(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "progress.md").write_bytes(b"prog")
    (sd / "x.md").write_bytes(b"plan")
    (tmp_path / "docs" / "superpowers" / "plans").mkdir(parents=True)
    assert run_archive.keep_in_plans(str(sd / "x.md"), str(sd), today="2026-11-30") == [
        "docs/superpowers/plans/2026-11-30-x.md", "docs/superpowers/plans/2026-11-30-x.progress.md"]
