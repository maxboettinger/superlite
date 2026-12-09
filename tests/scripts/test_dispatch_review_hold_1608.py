"""#1608: dispatch holds the sharers of a task under package review; with the fleet off it names the review order."""
import json
import sys

from test_plan_tools import SCRIPTS, make_plan, run
from test_stable_split import DISPATCH
import test_spawn_free as sf

sys.path.insert(0, str(SCRIPTS))
import dispatch as dp  # noqa: E402
import next_tasks as nt  # noqa: E402

TASKS = [{"id": "T1", "owns": "src/a.py"}, {"id": "T2", "owns": "tools/maxapp"},
         {"id": "T4", "owns": "tools/maxapp, src/d.py"}]
SHARES = "shares=T4 T2 tools/maxapp: review T2 together with T4 once T4 commits, not while T4 runs; a review of T2 already running: sl hold T4 --reason \"T2 under review\" first"


def world(tmp_path, fleet=None):
    plan = make_plan(tmp_path, TASKS, edges=[("T2", "T4")])
    sd = tmp_path / ".superlite"
    sd.mkdir(exist_ok=True)
    (sd / "pool.json").write_text(json.dumps({"agents": []}), encoding="utf-8")
    led = sd / "progress.md"
    led.write_text("- commit T1 aaaaaaa t1\n- commit T2 bbbbbbb t2\n", encoding="utf-8")
    if fleet is not None:
        w = {"W3": {"role": "package-reviewer", "state": fleet, "task": "review-T2", "review": ["T2"], "sent": 5}}
        (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": w, "next": 4, "accounts": [],
                                                   "workspace_id": None, "root_pane": None, "label": "sl:x"}), encoding="utf-8")
    return plan, sd, led


def dispatch(tmp_path, fleet=None):
    plan, sd, led = world(tmp_path, fleet)
    r = run(DISPATCH, "--plan", plan, "--pool", sd / "pool.json", "--ledger", led, cwd=tmp_path)
    assert r.returncode == 0, r.both
    return r


def offered(r, t):
    return any(ln.split()[0].split(",").count(t) for ln in r.out.splitlines() if ln.strip())


def test_dispatch_holds_sharer_of_busy_review(tmp_path):
    r = dispatch(tmp_path, "busy")
    assert not offered(r, "T4")
    assert "held=T4 shares tools/maxapp with T2 under package review (W3)" in r.err
    (tmp_path / "x").mkdir()
    r = dispatch(tmp_path / "x", "stopped")
    assert offered(r, "T4")


def test_fleet_off_prints_shares_line(tmp_path):
    r = dispatch(tmp_path)
    assert offered(r, "T4")
    assert SHARES in r.err
    assert r.err.count("shares=") == 1


def test_fleet_on_prints_no_shares_line(tmp_path):
    r = dispatch(tmp_path, "stopped")
    assert offered(r, "T4") and "shares=" not in r.err


def test_share_lines_batch_and_unknown(tmp_path):
    plan = make_plan(tmp_path, [*TASKS, {"id": "T5", "owns": "src/e.py"}], edges=[("T2", "T4")])
    info = nt.parse_plan(plan)
    out = dp.share_lines([("T4,T5", "agent=a tier=sonnet"), ("T0", "wave0 tier=haiku")], info, ["T2"])
    assert out == [SHARES]


def test_commit_task_dispatch_prints_shares_line(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    sf.git(repo, "init", "-q")
    sf.git(repo, "config", "user.name", "Test")
    sf.git(repo, "config", "user.email", "test@example.com")
    sf.git(repo, "config", "commit.gpgsign", "false")
    plan = make_plan(repo, TASKS, edges=[("T2", "T4")])
    (repo / "README.md").write_text("base\n")
    sf.git(repo, "add", "-A")
    sf.git(repo, "commit", "-q", "-m", "base")
    sf.write(repo, "tools/maxapp", "echo hi\n")
    r = sf.run("commit_task", "T2", "--plan", plan.name, "--dispatch", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "shares=T4 T2 tools/maxapp" in r.stderr
