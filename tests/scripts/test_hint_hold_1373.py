"""A held task no longer blocks its sharers' review (#1373)."""
from test_review_hold_741 import io, mk


def ledger(sd, *extra):
    (sd / "progress.md").write_text("".join(f"- commit {t} abc1234 x\n" for t in ("T1", "T3")) + "".join(f"{x}\n" for x in extra), encoding="utf-8")


def test_hint_skips_held_sharer(tmp_path):
    sd, plan = mk(tmp_path)
    ledger(sd, "- Hold T2: blocked on a decision")
    assert io.held_hints(sd, plan) == []
    assert [h[0] for h in io.review_hints(sd, plan)] == ["T1 T3"]


def test_released_hold_waits_again(tmp_path):
    sd, plan = mk(tmp_path)
    ledger(sd, "- Hold T2: blocked on a decision", "- Release T2")
    assert io.review_hints(sd, plan) == []
    assert [(h[0], h[1]) for h in io.held_hints(sd, plan)] == [("T1", ["T2"])]
