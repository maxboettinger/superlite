"""#1291: sl backlog ship B merge stops on a check run that has a conclusion but is not COMPLETED (stuck) and names its rerun command."""
import sys
import types
import pytest
from test_backlog_ship import sh, ship, b1, locked  # noqa: F401
from test_backlog_ship_from_main import fm, go  # noqa: F401
from test_backlog_ship_587_588 import pr
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog_ship as bsh  # noqa: E402
import backlog_state as bs  # noqa: E402
import ship_lock  # noqa: E402

STUCK = {"__typename": "CheckRun", "name": "test", "workflowName": "CI", "status": "IN_PROGRESS", "conclusion": "SUCCESS",
         "completedAt": "2026-11-20T10:00:00Z", "detailsUrl": "https://github.com/o/r/actions/runs/123456/job/789"}
DONE = {"__typename": "CheckRun", "name": "lint", "status": "COMPLETED", "conclusion": "SUCCESS", "detailsUrl": "https://github.com/o/r/actions/runs/123456/job/790"}
TEXT = "BLOCKED: PR #12 stuck check: test (status IN_PROGRESS, conclusion SUCCESS); rerun: gh run rerun 123456 -R o/r"
LEAD_TAIL = "; lock released, B1 parked: main runs the rerun, then sl backlog ship B1 merge --from-main\n"


@pytest.mark.parametrize("waits", [0, 30])
def test_stuck_check_stops_the_lead_merge(sh, capsys, waits):
    locked(sh, capsys)
    bs.update(bs.path(sh.root), lambda d: bs.batch(d, "B1").update({"ship_waits": waits}))
    sh.replies = {"maxapp ship": (4, "timed out"), "gh pr view": pr(rollup=[STUCK, DONE])}
    assert ship(capsys, "B1", "merge") == (3, TEXT + LEAD_TAIL)
    r = b1(sh)
    assert (r["state"], r["reason"], r["parked_at"], r["ship_waits"]) == ("parked", TEXT, 10_000, waits)
    assert not r.get("ship_runs") and ship_lock.holder(sh.lock) is None


def test_stuck_checks_named_and_reruns_deduped(sh, capsys):
    locked(sh, capsys)
    build = {**STUCK, "name": "build", "status": "QUEUED", "detailsUrl": "https://github.com/o/r/actions/runs/123456/job/791"}
    ext = {"__typename": "CheckRun", "name": "ext", "status": "IN_PROGRESS", "conclusion": "NEUTRAL", "detailsUrl": "https://ci.example.com/b/7"}
    sh.replies = {"maxapp ship": (4, "timed out"), "gh pr view": pr(merge="DIRTY", rollup=[STUCK, build, ext])}
    assert ship(capsys, "B1", "merge") == (3, "BLOCKED: PR #12 stuck checks: test (status IN_PROGRESS, conclusion SUCCESS), "
                                              "build (status QUEUED, conclusion SUCCESS), ext (status IN_PROGRESS, conclusion NEUTRAL); "
                                              "rerun: gh run rerun 123456 -R o/r, ext at https://ci.example.com/b/7" + LEAD_TAIL)


def test_stuck_unit_cases():
    assert bsh._stuck([STUCK], "o/r") == "stuck check: test (status IN_PROGRESS, conclusion SUCCESS); rerun: gh run rerun 123456 -R o/r"
    assert bsh._stuck([{"context": "ci/x", "status": "in_progress", "conclusion": "success"}], "o/r") == \
        "stuck check: ci/x (status IN_PROGRESS, conclusion SUCCESS); rerun: ci/x on GitHub"
    pending = {"__typename": "CheckRun", "name": "p", "status": "IN_PROGRESS", "conclusion": ""}
    status_context = {"__typename": "StatusContext", "context": "ci/y", "state": "SUCCESS", "targetUrl": "https://ci.example.com/1"}
    assert bsh._stuck([DONE, pending, status_context], "o/r") == ""


def test_completed_and_pending_checks_stay_a_healthy_wait(sh, capsys):
    locked(sh, capsys)
    roll = [DONE, {"__typename": "CheckRun", "name": "p", "status": "IN_PROGRESS", "conclusion": ""},
            {"__typename": "StatusContext", "context": "ci/x", "state": "SUCCESS"}]
    sh.replies = {"maxapp ship": (4, "x"), "gh pr view": pr(rollup=roll)}
    assert ship(capsys, "B1", "merge") == (0, "RERUN: sl backlog ship B1 merge (PR #12 BEHIND, 1 checks pending; healthy wait 1 of 30, not counted)\n")
    assert b1(sh)["state"] == "running" and ship_lock.holder(sh.lock)["batch"] == "B1"


def test_stuck_check_on_a_closed_pr_counts_as_a_run(sh, capsys):
    locked(sh, capsys)
    sh.replies = {"maxapp ship": (4, "x"), "gh pr view": pr(state="CLOSED", rollup=[STUCK])}
    assert ship(capsys, "B1", "merge") == (0, "RERUN: sl backlog ship B1 merge (run 1 of 5)\n")
    assert b1(sh)["ship_runs"] == 1


def test_stuck_check_from_main_parks_and_names_the_rerun(fm, capsys):
    sh = fm
    sh.replies.update({"maxapp ship -C": (4, "timed out"), "gh pr view": pr(rollup=[STUCK])})
    rc, out = go(capsys)
    assert rc == 3 and out.endswith(TEXT + "; lock released, B1 parked: run sl backlog ship B1 merge --from-main again\n")
    r = b1(sh)
    assert (r["state"], r["reason"]) == ("parked", TEXT) and ship_lock.holder(sh.lock) is None


SHA = "0123456789abcdef0123456789abcdef01234567"


def _tagged(monkeypatch):
    monkeypatch.setitem(sys.modules, "superlite.gitops.release_tag", types.SimpleNamespace(tag=lambda root, version, sha: f"tag v{version} at {sha}"))


def _every_gh_call_names_the_repo(calls):
    gh = [c for c in calls if c[:1] == ["gh"]]
    assert gh and all("-R" in c and c[c.index("-R") + 1] == "o/r" for c in gh), gh


def test_merge_commit_read_names_the_repo_1342(sh, capsys, monkeypatch):
    """#1342: the patch tag's merge-commit read names the repository, as every other gh call in backlog ship does."""
    locked(sh, capsys)
    _tagged(monkeypatch)
    bs.update(bs.path(sh.root), lambda d: bs.batch(d, "B1").update({"version": "1.5.8"}))
    body = sh.wt / "b.md"
    body.write_text("Batch B1.\n")
    sh.replies = {"maxapp ship": (0, "merged #201 as abc\n"), "gh pr view 201 -R o/r": (0, SHA + "\n")}
    rc, out = ship(capsys, "B1", "merge", "--title", "B1: leads", "--body-file", str(body))
    assert rc == 0 and out.startswith(f"tag v1.5.8 at {SHA}\nB1 shipped PR #201 1.5.8")
    assert ["gh", "pr", "view", "201", "-R", "o/r", "--json", "mergeCommit", "-q", ".mergeCommit.oid"] in sh.calls
    _every_gh_call_names_the_repo(sh.calls)


def test_from_main_merge_commit_read_names_the_repo_1342(fm, capsys, monkeypatch):
    """#1342: merge --from-main reads the merge commit from the batch's repository too."""
    sh = fm
    _tagged(monkeypatch)
    sh.replies["gh pr view 301 -R o/r"] = (0, SHA + "\n")
    rc, out = go(capsys)
    assert rc == 0 and f"tag v1.5.8 at {SHA}\n" in out
    assert ["gh", "pr", "view", "301", "-R", "o/r", "--json", "mergeCommit", "-q", ".mergeCommit.oid"] in sh.calls
    _every_gh_call_names_the_repo(sh.calls)
