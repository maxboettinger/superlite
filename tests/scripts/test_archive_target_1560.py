import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(HERE))
import run_archive  # noqa: E402


def checkout(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "progress.md").write_bytes(b"prog")
    return sd


def sd_plan(sd, text):
    plan = sd / "plan.md"
    plan.write_text(text)
    return plan


def test_superlite_plans_folder_keeps_its_archive(tmp_path):
    sd = checkout(tmp_path)
    d = tmp_path / "docs" / "superlite" / "plans"
    d.mkdir(parents=True)
    plan = d / "2026-12-01-x.md"
    plan.write_bytes(b"plan")
    assert run_archive.keep_in_plans(str(plan), str(sd)) == ["docs/superlite/plans/2026-12-01-x.progress.md"]
    assert not (tmp_path / "docs" / "plans").exists()
    assert run_archive.archive_target(str(plan), str(sd)) == (d.resolve(), "2026-12-01-x", "")


def test_plans_dir_picks_existing_docs_star_plans(tmp_path):
    a = tmp_path / "docs" / "a" / "plans"
    b = tmp_path / "docs" / "b" / "plans"
    a.mkdir(parents=True)
    b.mkdir(parents=True)
    (a / "1.md").write_text("x")
    (b / "1.md").write_text("x")
    (b / "2.md").write_text("x")
    assert run_archive.plans_dir(tmp_path) == b
    (tmp_path / "docs" / "plans").mkdir()
    assert run_archive.plans_dir(tmp_path) == tmp_path / "docs" / "plans"
    (tmp_path / "docs" / "superpowers" / "plans").mkdir(parents=True)
    assert run_archive.plans_dir(tmp_path) == tmp_path / "docs" / "superpowers" / "plans"
    empty = tmp_path / "e"
    empty.mkdir()
    assert run_archive.plans_dir(empty) == empty / "docs" / "plans"
    assert not (empty / "docs").exists()


def test_superlite_plan_takes_heading_slug(tmp_path):
    sd = checkout(tmp_path)
    (tmp_path / "docs" / "plans").mkdir(parents=True)
    plan = sd_plan(sd, "# B502: finish archive & report\n")
    (sd / "plan.build-report.md").write_bytes(b"rmd")
    (sd / "plan.build-report.json").write_bytes(b"rjs")
    assert run_archive.archive_target(str(plan), str(sd), today="2026-12-09") == (
        tmp_path.resolve() / "docs" / "plans", "2026-12-09-b502-finish-archive-report", "")
    got = run_archive.keep_in_plans(str(plan), str(sd), today="2026-12-09")
    stem = "docs/plans/2026-12-09-b502-finish-archive-report"
    assert got == [f"{stem}.md", f"{stem}.build-report.md", f"{stem}.build-report.json", f"{stem}.progress.md"]


def test_slug_cut_at_60_on_a_dash(tmp_path):
    sd = checkout(tmp_path)
    (tmp_path / "docs" / "plans").mkdir(parents=True)
    plan = sd_plan(sd, "# " + " ".join(["word"] * 16) + "\n")
    _, stem, _ = run_archive.archive_target(str(plan), str(sd), today="2026-12-09")
    slug = stem[len("2026-12-09-"):]
    assert 0 < len(slug) <= 60 and not slug.endswith("-")


def test_no_heading_keeps_plan_stem(tmp_path):
    sd = checkout(tmp_path)
    (tmp_path / "docs" / "plans").mkdir(parents=True)
    plan = sd_plan(sd, "no heading here\n")
    assert run_archive.archive_target(str(plan), str(sd), today="2026-12-09")[1] == "2026-12-09-plan"


def test_no_plans_folder_creates_nothing(tmp_path):
    sd = checkout(tmp_path)
    plan = sd_plan(sd, "# T\n")
    assert run_archive.archive_target(str(plan), str(sd)) == (
        None, "", "no plans folder in the checkout (docs/plans, docs/superpowers/plans or docs/*/plans)")
    assert run_archive.keep_in_plans(str(plan), str(sd)) == []
    assert not (tmp_path / "docs").exists()


def test_archive_none_header(tmp_path):
    sd = checkout(tmp_path)
    d = tmp_path / "docs" / "plans"
    d.mkdir(parents=True)
    inside = d / "2026-12-01-x.md"
    inside.write_text("# T\n\n**Archive:** none\n\n## Task\n")
    outside = sd_plan(sd, "# T\n\n**Archive:** none\n")
    for plan in (inside, outside):
        assert run_archive.archive_target(str(plan), str(sd)) == (None, "", "plan header **Archive:** none")
        assert run_archive.keep_in_plans(str(plan), str(sd)) == []
    assert sorted(p.name for p in d.iterdir()) == ["2026-12-01-x.md"]


def test_plan_in_any_checkout_folder_keeps_archive_beside_it(tmp_path):
    sd = checkout(tmp_path)
    (tmp_path / "docs" / "plans").mkdir(parents=True)
    d = tmp_path / "docs" / "notes"
    d.mkdir()
    plan = d / "x.md"
    plan.write_text("# T\n")
    assert run_archive.archive_target(str(plan), str(sd)) == (d.resolve(), "x", "")
    assert run_archive.keep_in_plans(str(plan), str(sd)) == ["docs/notes/x.progress.md"]


def test_superlite_named_plan_keeps_its_stem(tmp_path):
    sd = checkout(tmp_path)
    (tmp_path / "docs" / "plans").mkdir(parents=True)
    (sd / "plans").mkdir()
    plan = sd / "plans" / "foo.md"
    plan.write_text("# A heading\n")
    assert run_archive.archive_target(str(plan), str(sd), today="2026-12-09")[1] == "2026-12-09-foo"


def test_plans_dir_docs_docs_plans_is_not_a_named_folder(tmp_path):
    a = tmp_path / "docs" / "a" / "plans"
    dd = tmp_path / "docs" / "docs" / "plans"
    a.mkdir(parents=True)
    dd.mkdir(parents=True)
    (a / "1.md").write_text("x")
    (a / "2.md").write_text("x")
    assert run_archive.plans_dir(tmp_path) == a
