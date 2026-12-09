"""#1608: next_tasks holds the sharers of a task under package review."""
import json
import os
import subprocess
import sys

from test_plan_tools import SCRIPTS, make_plan, run
from test_stable_split import DISPATCH

sys.path.insert(0, str(SCRIPTS))
import dispatch as dp  # noqa: E402
import next_tasks as nt  # noqa: E402

TASKS = [{"id": "T1", "owns": "src/a.py"}, {"id": "T2", "owns": "tools/maxapp"},
         {"id": "T4", "owns": "tools/maxapp, src/d.py"}, {"id": "T5", "owns": "src/e.py"}]
BUSY = "shares tools/maxapp with T2 under package review (W3); offered once W3 reports and its fixes are committed"


def reviewer(state="busy", **extra):
    return {"role": "package-reviewer", "state": state, "task": "review-T2", "review": ["T2"], "sent": 5, **extra}


def fleet(sd, workers, on=True):
    sd.mkdir(exist_ok=True)
    (sd / "fleet.json").write_text(json.dumps({"on": on, "workers": workers, "next": 4, "accounts": [],
                                               "workspace_id": None, "root_pane": None, "label": "sl:x"}), encoding="utf-8")


def setup(tmp_path, also=False, tasks=TASKS):
    plan = make_plan(tmp_path, tasks)
    if also:
        plan.write_text(plan.read_text(encoding="utf-8").replace("**Owns:** tools/maxapp\n", "**Owns:** tools/maxapp\n**Also-touches:** src/e.py\n", 1), encoding="utf-8")
    return plan, tmp_path / ".superlite"


def held(plan, sd, committed=("T1", "T2"), running=()):
    return nt.review_held(plan, sd, committed, running)


def git(cwd, *args, date=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    if date:
        env["GIT_COMMITTER_DATE"] = date
        env["GIT_AUTHOR_DATE"] = date
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True)
    return r.stdout.strip()


def commit(tmp_path, name, date):
    (tmp_path / name).write_text(name, encoding="utf-8")
    git(tmp_path, "add", name)
    git(tmp_path, "commit", "-m", name, date=date)
    return git(tmp_path, "rev-parse", "HEAD")


def test_task_paths_owns_and_also(tmp_path):
    plan, _ = setup(tmp_path, also=True)
    assert nt.task_paths(nt.parse_plan(plan), "T2") == ["tools/maxapp", "src/e.py"]
    (tmp_path / "x").mkdir()
    plan2, _ = setup(tmp_path / "x")
    assert nt.task_paths(nt.parse_plan(plan2), "T2") == ["tools/maxapp"]


def test_busy_reviewer_holds_sharer(tmp_path):
    plan, sd = setup(tmp_path)
    for st in ("busy", "blocked"):
        fleet(sd, {"W3": reviewer(st)})
        assert held(plan, sd) == {"T4": BUSY}


def test_committed_or_running_sharer_not_held(tmp_path):
    plan, sd = setup(tmp_path)
    fleet(sd, {"W3": reviewer()})
    assert held(plan, sd, ("T1", "T2", "T4")) == {}
    assert held(plan, sd, ("T1", "T2"), ("T4",)) == {}


def test_fleet_off_or_no_reviewer(tmp_path):
    plan, sd = setup(tmp_path)
    assert held(plan, sd) == {}
    fleet(sd, {"W3": reviewer()}, on=False)
    assert held(plan, sd) == {}
    fleet(sd, {"W3": {**reviewer(), "role": "implementer"}})
    assert held(plan, sd) == {}


def reported(sd, files, last="review-T2", sent=1000000500000, review=("T2",), **extra):
    fleet(sd, {"W3": {"role": "package-reviewer", "state": "stopped", "task": None, "last_task": last, "review": list(review), "sent": sent, **extra}})
    rep = sd / "fleet" / "reports"
    rep.mkdir(parents=True, exist_ok=True)
    (rep / f"{last}.json").write_text(json.dumps({"files": files}), encoding="utf-8")


def test_reported_with_files_holds_until_commit(tmp_path):
    plan, sd = setup(tmp_path)
    git(tmp_path, "init")
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "maxapp").write_text("v1", encoding="utf-8")
    git(tmp_path, "add", "tools/maxapp")
    git(tmp_path, "commit", "-m", "v1", date="@1000000000 +0000")
    sha = git(tmp_path, "rev-parse", "HEAD")
    sd.mkdir(exist_ok=True)
    ledger = sd / "progress.md"
    ledger.write_text(f"- commit T2 {sha} t2\n", encoding="utf-8")
    fleet(sd, {"W3": {"role": "package-reviewer", "state": "stopped", "task": None, "last_task": "review-T2", "review": ["T2"], "sent": 1000000500000}})
    assert held(plan, sd) == {}  # no report
    rep = sd / "fleet" / "reports"
    rep.mkdir(parents=True)
    (rep / "review-T2.json").write_text(json.dumps({"files": []}), encoding="utf-8")
    assert held(plan, sd) == {}
    (rep / "review-T2.json").write_text(json.dumps({"files": ["tools/maxapp"]}), encoding="utf-8")
    assert held(plan, sd) == {}  # work tree equals the checkpoint: nothing to commit
    (tmp_path / "tools" / "maxapp").write_text("v2", encoding="utf-8")
    assert held(plan, sd) == {"T4": "shares tools/maxapp with T2 under package review (W3 reported; run commit_task T2 for its fixes)"}
    (rep / "review-T2.json").write_text(json.dumps({"files": [str(tmp_path / "tools" / "maxapp")]}), encoding="utf-8")
    assert set(held(plan, sd)) == {"T4"}  # an absolute path under the repo root counts
    git(tmp_path, "add", "tools/maxapp")
    git(tmp_path, "commit", "-m", "v2", date="@1000000900 +0000")
    ledger.write_text(f"- commit T2 {sha} t2\n- commit T2 {git(tmp_path, 'rev-parse', 'HEAD')} t2\n", encoding="utf-8")
    assert held(plan, sd) == {}


def test_report_files_of_other_task_hold_no_sharer(tmp_path):  # F-T2-1
    plan, sd = setup(tmp_path)
    git(tmp_path, "init")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("v1", encoding="utf-8")
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "maxapp").write_text("v1", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-m", "v1", date="@1000000000 +0000")
    sha = git(tmp_path, "rev-parse", "HEAD")
    (sd).mkdir(exist_ok=True)
    (sd / "progress.md").write_text(f"- commit T1 {sha} t1\n- commit T2 {sha} t2\n", encoding="utf-8")
    (tmp_path / "src" / "a.py").write_text("fixed", encoding="utf-8")  # a T1 file only
    reported(sd, ["src/a.py"], review=("T1", "T2"))
    assert held(plan, sd, ("T1",)) == {}  # T2's sharer T4 is not held by a fix of T1's files


def test_same_second_checkpoint_lifts_hold(tmp_path):  # F-T2-1
    plan, sd = setup(tmp_path)
    git(tmp_path, "init")
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "maxapp").write_text("v1", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-m", "v1", date="@1000000500 +0000")
    sha = git(tmp_path, "rev-parse", "HEAD")
    sd.mkdir(exist_ok=True)
    (sd / "progress.md").write_text(f"- commit T2 {sha} t2\n", encoding="utf-8")
    reported(sd, ["tools/maxapp"], sent=1000000500500)  # checkpoint older than sent, files equal it
    assert held(plan, sd) == {}


def test_git_error_counts_as_committed(tmp_path):
    plan, sd = setup(tmp_path)
    sd.mkdir(exist_ok=True)
    (sd / "progress.md").write_text("- commit T2 deadbeef1 t2\n", encoding="utf-8")
    fleet(sd, {"W3": {"role": "package-reviewer", "state": "stopped", "task": "review-T2", "review": ["T2"], "sent": 5}})
    (sd / "fleet" / "reports").mkdir(parents=True)
    (sd / "fleet" / "reports" / "review-T2.json").write_text(json.dumps({"files": ["tools/maxapp"]}), encoding="utf-8")
    assert held(plan, sd) == {}


def test_other_run_worker_ignored(tmp_path):
    plan, sd = setup(tmp_path)
    fleet(sd, {"W3": reviewer(state_dir=str(tmp_path / "other"))})
    assert held(plan, sd) == {}
    fleet(sd, {"W3": reviewer(state_dir=str(sd))})
    assert held(plan, sd) == {"T4": BUSY}


def test_also_touches_shares(tmp_path):
    plan, sd = setup(tmp_path, also=True)
    fleet(sd, {"W3": reviewer()})
    h = held(plan, sd)
    assert h["T5"].startswith("shares src/e.py with T2 ")


def test_ledger_hold_wins(tmp_path, capsys):
    plan, sd = setup(tmp_path)
    fleet(sd, {"W3": reviewer()})
    sd.mkdir(exist_ok=True)
    ledger = sd / "progress.md"
    ledger.write_text("- Hold T4: waits for ssh\n", encoding="utf-8")
    assert nt.main(["--plan", str(plan), "--committed", "T1,T2"]) == 0
    cap = capsys.readouterr()
    assert "held=T4 waits for ssh" in cap.err and "under package review" not in cap.err
    assert "T4" not in cap.out
    ledger.write_text("", encoding="utf-8")
    assert nt.main(["--plan", str(plan), "--committed", "T1,T2"]) == 0
    cap = capsys.readouterr()
    assert "held=T4 shares tools/maxapp with T2 under package review (W3)" in cap.err


def test_ledger_outside_run_folder(tmp_path):  # F-T2-2
    plan, sd = setup(tmp_path)
    git(tmp_path, "init")
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "maxapp").write_text("v1", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-m", "v1", date="@1000000000 +0000")
    v1 = git(tmp_path, "rev-parse", "HEAD")
    (tmp_path / "tools" / "maxapp").write_text("v2", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-m", "v2", date="@1000000100 +0000")
    v2 = git(tmp_path, "rev-parse", "HEAD")
    sd.mkdir(exist_ok=True)
    (sd / "progress.md").write_text(f"- commit T2 {v1} t2\n", encoding="utf-8")
    other = tmp_path / "other-ledger.md"
    other.write_text(f"- commit T2 {v2} t2\n", encoding="utf-8")
    (tmp_path / "tools" / "maxapp").write_text("v2", encoding="utf-8")
    reported(sd, ["tools/maxapp"])
    assert set(nt.review_held(plan, sd, ("T1", "T2"))) == {"T4"}  # run-folder ledger: v1 differs from the tree
    assert nt.review_held(plan, sd, ("T1", "T2"), ledger=other) == {}


def test_remote_reviewer_holds_sharer(tmp_path):  # F-T2-3
    plan, sd = setup(tmp_path)
    fleet(sd, {"W3": reviewer(machine="mxn", state_dir=str(sd / "remote" / "W3"))})
    assert held(plan, sd) == {"T4": BUSY}
    fleet(sd, {"W3": reviewer(machine="mxn", state_dir=str(tmp_path / "other" / "remote" / "W3"))})
    assert held(plan, sd) == {}


def test_stopping_reviewer_holds_sharer(tmp_path):  # F-T2-4
    plan, sd = setup(tmp_path)
    fleet(sd, {"W3": reviewer("stopping")})
    assert held(plan, sd) == {"T4": BUSY}


def test_directory_and_glob_owns_share(tmp_path):  # F-T2-5
    for owns_t2, owns_t4, shared in (("src/", "src/a.py", "src/a.py"), ("src/*.py", "src/a.py", "src/a.py"), ("src/a.py", "src/", "src/")):
        d = tmp_path / owns_t2.replace("/", "_").replace("*", "S")
        d.mkdir()
        plan, sd = setup(d, tasks=[{"id": "T1", "owns": "x.py"}, {"id": "T2", "owns": owns_t2}, {"id": "T4", "owns": owns_t4}])
        fleet(sd, {"W3": reviewer()})
        assert held(plan, sd) == {"T4": BUSY.replace("tools/maxapp", shared)}, (owns_t2, owns_t4)


def test_share_lines_directory_owns(tmp_path):  # F-T2-5
    plan = make_plan(tmp_path, [{"id": "T1", "owns": "src/"}, {"id": "T2", "owns": "src/a.py"}])
    out = dp.share_lines([("T2", "agent=a tier=sonnet")], nt.parse_plan(plan), ["T1"])
    assert len(out) == 1 and out[0].startswith("shares=T2 T1 src/a.py: review T1 together with T2 once T2 commits")


def test_share_lines_transitive_group(tmp_path):  # F-T1-1
    tasks = [{"id": "T2", "owns": "a.py"}, {"id": "T4", "owns": "a.py, b.py"}, {"id": "T5", "owns": "b.py"}]
    plan = make_plan(tmp_path, tasks)
    out = dp.share_lines([("T4", "agent=a tier=sonnet")], nt.parse_plan(plan), ["T2"])
    assert len(out) == 1
    assert out[0].startswith("shares=T4 T2 a.py: review T2 together with T4, T5 once T4, T5 commit, not while they run; ")


def repo_with(tmp_path, files, date="@1000000000 +0000"):  # a git repo whose first commit holds `files` {path: text}
    git(tmp_path, "init")
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-m", "base", date=date)
    return git(tmp_path, "rev-parse", "HEAD")


def stamp(path, seconds):
    os.utime(path, (seconds, seconds))


def test_reported_file_absent_from_checkpoint_holds(tmp_path):  # F-T2-8: a file the reviewer created is untracked
    plan, sd = setup(tmp_path)
    sha = repo_with(tmp_path, {"README": "x"})
    (sd).mkdir(exist_ok=True)
    (sd / "progress.md").write_text(f"- commit T2 {sha} t2\n", encoding="utf-8")
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "maxapp").write_text("new", encoding="utf-8")  # untracked in the real index
    reported(sd, ["tools/maxapp"])
    assert set(held(plan, sd)) == {"T4"}


def test_reported_untracked_file_equal_to_checkpoint_lifts(tmp_path):  # F-T2-8
    plan, sd = setup(tmp_path)
    sha = repo_with(tmp_path, {"tools/maxapp": "v1"})
    git(tmp_path, "rm", "--cached", "-q", "tools/maxapp")  # in the checkpoint, not in the real index
    sd.mkdir(exist_ok=True)
    (sd / "progress.md").write_text(f"- commit T2 {sha} t2\n", encoding="utf-8")
    reported(sd, ["tools/maxapp"])
    assert held(plan, sd) == {}
    (tmp_path / "tools" / "maxapp").write_text("v2", encoding="utf-8")
    assert set(held(plan, sd)) == {"T4"}


def test_checkpoint_after_send_before_report_keeps_hold(tmp_path):  # F-T2-8: the time shortcut reads the report's mtime
    plan, sd = setup(tmp_path)
    sha = repo_with(tmp_path, {"tools/maxapp": "v1"}, date="@1000000300 +0000")
    sd.mkdir(exist_ok=True)
    (sd / "progress.md").write_text(f"- commit T2 {sha} t2\n", encoding="utf-8")
    (tmp_path / "tools" / "maxapp").write_text("v2", encoding="utf-8")  # the reviewer's fix, uncommitted
    reported(sd, ["tools/maxapp"], sent=1000000200000)  # checkpoint is newer than sent, older than the report
    stamp(sd / "fleet" / "reports" / "review-T2.json", 1000000500)
    assert set(held(plan, sd)) == {"T4"}
    stamp(sd / "fleet" / "reports" / "review-T2.json", 1000000300)  # checkpoint made at or after the report
    assert held(plan, sd) == {}


def test_relative_pool_path_keeps_absolute_report_path_held(tmp_path):  # F-T2-9
    plan, sd = setup(tmp_path)
    sha = repo_with(tmp_path, {"tools/maxapp": "v1", "src/d.py": "d"})
    sd.mkdir(exist_ok=True)
    (sd / "pool.json").write_text(json.dumps({"agents": []}), encoding="utf-8")
    (sd / "progress.md").write_text(f"- commit T1 {sha} t1\n- commit T2 {sha} t2\n", encoding="utf-8")
    (tmp_path / "tools" / "maxapp").write_text("v2", encoding="utf-8")
    reported(sd, [str((tmp_path / "tools" / "maxapp").resolve())])
    r = run(DISPATCH, "--plan", plan, "--pool", ".superlite/pool.json", cwd=tmp_path)
    assert r.returncode == 0, r.both
    assert "held=T4 shares tools/maxapp with T2 under package review (W3 reported" in r.err
    assert "T4" not in [t for ln in r.out.splitlines() if ln.strip() for t in ln.split()[0].split(",")]


def test_file_committed_by_one_owner_lifts_the_other(tmp_path):  # F-T2-10
    tasks = [{"id": "T1", "owns": "src/f.py"}, {"id": "T2", "owns": "src/f.py, tools/maxapp"}, {"id": "T4", "owns": "tools/maxapp"}]
    plan, sd = setup(tmp_path, tasks=tasks)
    sha1 = repo_with(tmp_path, {"src/f.py": "v1", "tools/maxapp": "m"})
    (tmp_path / "src" / "f.py").write_text("v2", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-m", "fix", date="@1000000900 +0000")
    sha2 = git(tmp_path, "rev-parse", "HEAD")
    sd.mkdir(exist_ok=True)
    (sd / "progress.md").write_text(f"- commit T2 {sha1} t2\n- commit T1 {sha2} t1\n", encoding="utf-8")
    reported(sd, ["src/f.py"], review=("T1", "T2"))
    stamp(sd / "fleet" / "reports" / "review-T2.json", 1000000500)  # T1's checkpoint is after it, T2's before
    assert held(plan, sd) == {}  # T2's sharer T4 stays free: the tree holds T1's committed fix
    ledger = sd / "progress.md"
    ledger.write_text(f"- commit T2 {sha1} t2\n- commit T1 {sha1} t1\n", encoding="utf-8")  # no owner has a checkpoint after the report
    assert set(held(plan, sd)) == {"T4"}


def dispatch_cli(tmp_path, tasks, edges, ledger, wave0=None):
    plan = make_plan(tmp_path, tasks, edges=edges)
    sd = tmp_path / ".superlite"
    sd.mkdir(exist_ok=True)
    (sd / "pool.json").write_text(json.dumps({"agents": []}), encoding="utf-8")
    (sd / "progress.md").write_text(ledger, encoding="utf-8")
    if wave0 is not None:
        (sd / "briefs").mkdir()
        (sd / "briefs" / "wave0.json").write_text(json.dumps(wave0), encoding="utf-8")
    r = run(DISPATCH, "--plan", plan, "--pool", sd / "pool.json", "--ledger", sd / "progress.md", cwd=tmp_path)
    assert r.returncode == 0, r.both
    return r


def test_shares_line_leaves_ledger_held_member_out(tmp_path):  # F-T2-6
    tasks = [{"id": "T2", "owns": "a.py"}, {"id": "T4", "owns": "a.py, b.py"}, {"id": "T5", "owns": "b.py"}]
    r = dispatch_cli(tmp_path, tasks, [("T2", "T4")], "- commit T2 bbbbbbb t2\n- Hold T5: x\n")
    lines = [ln for ln in r.err.splitlines() if ln.startswith("shares=")]
    assert len(lines) == 1 and lines[0].startswith("shares=T4 T2 a.py: review T2 together with T4 once T4 commits, not while T4 runs; "), r.err
    out = dp.share_lines([("T4", "agent=a tier=sonnet")], nt.parse_plan(tmp_path / "plan.md"), ["T2"], held={"T5": "x"})
    assert out == lines


def test_shares_line_for_plan_wave0_task_not_synthesized_t0(tmp_path):  # F-T2-7
    tasks = [{"id": "T1", "owns": "src/a.py"}, {"id": "T3", "owns": "src/a.py, pyproject.toml"}]
    w0 = {"id": "T3", "synthetic": False, "owns": ["src/a.py", "pyproject.toml"], "stubs": [], "wait": []}
    r = dispatch_cli(tmp_path, tasks, [], "- commit T1 aaaaaaa t1\n", wave0=w0)
    assert r.out.startswith("T3 wave0 "), r.both
    assert "shares=T3 T1 src/a.py" in r.err
    (tmp_path / "x").mkdir()
    r = dispatch_cli(tmp_path / "x", tasks[:1], [], "- commit T1 aaaaaaa t1\n", wave0={"id": "T0", "synthetic": True, "owns": ["src/a.py"], "stubs": [], "wait": []})
    assert r.out.startswith("T0 wave0 ") and "shares=" not in r.err, r.both
