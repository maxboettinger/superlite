# tests/scripts/test_findings_route_claims_1590.py
import json, sys
import pytest
from test_plan_tools import SCRIPTS, make_plan
from test_findings_route import f, put
sys.path.insert(0, str(SCRIPTS))
import findings  # noqa: E402
import plan_tools as pt  # noqa: E402

CLAIM = "- Ruling: T3 also commits lib/router.py - final-review fix outside every Owns\n"


@pytest.fixture
def run(tmp_path):
    root = tmp_path / "repo"; sd = root / ".superlite"; (sd / "fleet" / "reports").mkdir(parents=True)
    plan = make_plan(root, [{"id": "T3", "owns": "src/a.py"}, {"id": "T7", "owns": "lib/route_model.py"}])
    (sd / "progress.md").write_text("- commit T3 1111111111 a\n- commit T7 2222222222 b\n")
    def go(label, items=None, ruling="", busy=(), extra=(), more=()):
        """Route one report (label, items), plus `more` = [(label, items)] as further reports of the same call."""
        if ruling:
            with (sd / "progress.md").open("a") as fh:
                fh.write(ruling)
        if busy:
            (sd / "pool.json").write_text(json.dumps({"agents": [{"id": f"W{n}", "busy": True, "current": t} for n, t in enumerate(busy, 1)]}))
        paths = []
        for lb, its in [(label, items or [f("lib/router.py", 3, 1)]), *more]:
            for it in its:
                put(root, it["file"], it["line"], it["quote"])
            p = sd / "fleet" / "reports" / f"{lb}.json"
            p.write_text(json.dumps({"id": "W4", "label": lb, "status": "CHANGES_REQUESTED", "findings": its, "valid": True}))
            paths.append(str(p))
        return findings.route(sd, plan, paths, "/sl/sl", *extra), sd, plan
    return go


def brief(sd, n=1, tid="T3"):
    return (sd / "briefs" / f"fix-F-{tid}-{n}.md").read_text()


def test_claimed_file_routes_to_claimer(run):
    lines, sd, _ = run("final-review", ruling=CLAIM)
    assert len(lines) == 1 and lines[0].endswith("task=T3")
    b = brief(sd)
    assert "--claim lib/router.py" not in b
    assert any(ln.startswith("Task: T3") and ln.endswith(" · Claimed: lib/router.py") for ln in b.split("\n"))


def test_claimed_dir_entry_covers_file(run):
    lines, _, _ = run("final-review", ruling="- Ruling: T3 also commits lib/ - dir\n")
    assert lines[0].endswith("task=T3")


def test_running_claimer_goes_to_coordinator(run):
    lines, _, _ = run("final-review", ruling=CLAIM, busy=["T3"])
    assert lines[0].endswith("task=coordinator")


def test_review_label_routes_to_source_task(run):
    lines, sd, _ = run("review-T3")
    assert lines[0].endswith("task=T3")
    assert 'commit_task T3 --claim lib/router.py --ruling "final-review fix outside every Owns"' in brief(sd)


def test_running_source_falls_back_to_closest(run):
    lines, _, _ = run("review-T3", busy=["T3"])
    assert lines[0].endswith("task=T7")


def test_several_sources_pick_the_closest(run):
    lines, _, _ = run("review-T3,T7")
    assert lines[0].endswith("task=T7")


def test_owner_wins_over_source(run):
    lines, _, _ = run("review-T3", items=[f("lib/route_model.py", 3, 1)])
    assert lines[0].endswith("task=T7")


def test_package_label_keeps_closest_task(run):
    lines, _, _ = run("review-history")
    assert lines[0].endswith("task=T7")


def test_commit_line_names_fix_ids(run):
    lines, sd, plan = run("review-T3", items=[f("lib/router.py", 3, 1), f("lib/other.py", 4, 1)])
    assert len(lines) == 1
    assert f"Commit: `/sl/sl commit_task T3 --fix F-T3-1,F-T3-2 --plan {plan.resolve()}`" in brief(sd)


def test_source_tasks_examples():
    tasks = pt.Plan.load(str(make_plan_tmp())).tasks
    ids = lambda label: [t.id for t in findings.source_tasks(label, tasks)]
    assert ids("review-T3") == ["T3"] and ids("review-T3,T7") == ["T3", "T7"]
    assert ids("review-history-pkg") == [] and ids("F-T3-1") == [] and ids("review-T9") == []


def test_two_reports_one_file_one_brief(run):
    lines, sd, _ = run("review-T3", items=[f("lib/router.py", 3, 1, "one")], more=[("final-review", [f("lib/router.py", 9, 1, "two")])])
    assert len(lines) == 1 and lines[0].endswith("task=T3")
    b = brief(sd)
    assert "lib/router.py:3" in b and "lib/router.py:9" in b


@pytest.mark.parametrize("order", [0, 1])
def test_duplicate_finding_keeps_review_source(run, order):
    a, b = ("final-review", [f("lib/router.py", 3, 1)]), ("review-T3", [f("lib/router.py", 3, 1)])
    first, second = (a, b) if order == 0 else (b, a)
    lines, _, _ = run(first[0], items=first[1], more=[second])
    assert len(lines) == 1 and lines[0].endswith("task=T3")


def test_plan_owner_beats_earlier_claimer(run):
    lines, _, _ = run("final-review", items=[f("lib/route_model.py", 3, 1)], ruling="- Ruling: T3 also commits lib/route_model.py - x\n")
    assert lines[0].endswith("task=T7")


def test_claimer_takes_file_while_owner_runs(run):
    lines, _, _ = run("final-review", items=[f("lib/route_model.py", 3, 1)], ruling="- Ruling: T3 also commits lib/route_model.py - x\n", busy=["T7"])
    assert lines[0].endswith("task=T3")


def make_plan_tmp():
    import tempfile
    from pathlib import Path
    return make_plan(Path(tempfile.mkdtemp()), [{"id": "T3", "owns": "src/a.py"}, {"id": "T7", "owns": "lib/route_model.py"}])
