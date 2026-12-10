# tests/scripts/test_lead_brief_commit_wait_1576_1606_1624.py
import sys
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog_brief as bb  # noqa: E402
import fleet_lead as fl  # noqa: E402

CHECKPOINT = ("with autocommit off, commit_task's SHA is a checkpoint, not on the branch: `/s/sl autocommit apply --plan .superlite` "
              "puts every task on the branch before `/s/sl finish`; a run with no plan task ids (a debug run with scope from "
              "main) commits with plain `git commit` instead of commit_task, with autocommit on or off")
AD_HOC = ("An ad-hoc check (a repetition loop under load, a one-off `maxapp remote '<command>'` run) that fits one Bash call "
          "runs in the foreground, with a timeout of at most 600000 ms; a longer one runs as `/s/sl run_tests --run '<command>' "
          "--background` (`--limit S` past an hour), and you wait on it with `/s/sl fleet wait --wave --tests <summary path> "
          "--timeout 540000 --plan .superlite`, never with a background command or a polling loop.")


def test_finish_order_names_checkpoint_and_plain_commit():
    text = bb.FINISH_ORDER.format(sl="/s/sl")
    assert ("commit_task, autocommit apply and finish end every commit with them; " + CHECKPOINT
            + "), then `/s/sl finish --plan .superlite`") in text
    assert "autocommit off: `/s/sl autocommit apply --plan .superlite` first" not in text


def test_plan_brief_names_checkpoint_and_plain_commit():
    text = fl.plan_brief("p.md", "/r/b", "/s/sl")
    assert ("Commit every task with commit_task on this worktree's branch (" + CHECKPOINT + "). Never push, merge, open a pull "
            "request, bump a version (unless a plan task says to) or ship: main decides the integration after your DONE.") in text


def test_wave_wait_names_ad_hoc_check():
    assert bb.WAVE_WAIT.format(sl="/s/sl").endswith("wait with `fleet wait` or `run_tests --wait`. " + AD_HOC)
    assert AD_HOC in fl.plan_brief("p.md", "/r/b", "/s/sl")
