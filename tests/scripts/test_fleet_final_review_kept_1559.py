# tests/scripts/test_fleet_final_review_kept_1559.py - fleet wait keeps a collected final-review verdict for the Stop hook (#1559)
import json
import sys
from pathlib import Path

from helpers.fleet import fleet_io_world as world, io  # noqa: F401  (world is a fixture)

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))
import run_archive  # noqa: E402

FR = {"role": "final-reviewer", "one_turn": True}


def run(world, w, text, source="screen"):
    d = world.sd / "fleet" / "reports"; d.mkdir(parents=True, exist_ok=True)
    jp, mp = d / "FR.json", d / "FR.md"
    return io._result(world.sd, "W7", w, text, source, "FR", jp, mp), jp


def kept(world):
    p = world.sd / run_archive.FINAL_REVIEWS
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def test_screen_report_without_stop_is_kept(world):
    run(world, FR, "All good.\nVerdict: APPROVED")
    (line,) = kept(world)
    assert line["agent_id"] == "W7" and line["last"].startswith("Verdict: APPROVED")
    assert line["branch"] == run_archive.branch_of(world.sd)


def test_changes_requested_is_kept(world):
    run(world, FR, "Fix it.\nVerdict: CHANGES_REQUESTED")
    (line,) = kept(world)
    assert line["last"].startswith("Verdict: CHANGES_REQUESTED")


def test_other_roles_keep_nothing(world):
    run(world, {"role": "implementer"}, "Status: DONE")
    run(world, FR, "Status: BLOCKED")
    assert kept(world) == []


def test_keep_failure_never_fails_the_report(world, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(run_archive, "keep_review", boom)
    (rep, _, _), jp = run(world, FR, "Verdict: APPROVED")
    assert jp.exists() and rep["status"] == "APPROVED"
