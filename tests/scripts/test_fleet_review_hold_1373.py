"""#1373: a held task does not block its sharers' review; a released hold waits again."""
from helpers.fleet import fleet_for_review_rw as rw  # noqa: F401
from helpers.fleet import world  # noqa: F401
from helpers.workflow import REVIEW_HOLD_PLAN as PLAN
import fleet  # noqa: E402


def _go(rw):
    return fleet.main(["spawn", "--for-review", "T1", "--plan", str(rw.plan)])


def test_for_review_skips_held_sharer(rw, capsys):
    rw.plan.write_text(PLAN)
    (rw.sd / "progress.md").write_text("- commit T1 abc1234 x\n- commit T3 abc1235 y\n- Hold T2: human\n")
    assert _go(rw) == 0
    assert rw.spawns == ["package-reviewer"]


def test_for_review_released_hold_blocks_again(rw, capsys):
    rw.plan.write_text(PLAN)
    (rw.sd / "progress.md").write_text("- commit T1 abc1234 x\n- commit T3 abc1235 y\n- Hold T2: x\n- Release T2\n")
    capsys.readouterr()
    assert _go(rw) == 3
    assert "not committed yet" in capsys.readouterr().out
    assert rw.spawns == []
