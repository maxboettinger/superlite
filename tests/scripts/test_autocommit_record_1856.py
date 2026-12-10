"""#1856: parallel `autocommit.record` calls keep every checkpoint, and `apply` with none names the next step."""
import json
import shlex
import subprocess
import sys

import pytest
from test_autocommit import ENV, SCRIPTS, _no_caller_git, git, make_repo, run, write  # noqa: F401

sys.path.insert(0, str(SCRIPTS))
import jsonfile  # noqa: E402

# the caller's run binding stays out: the temp repo's own `.superlite` is the run folder
RUN_VARS = ("SUPERLITE_STATE_DIR", "SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "SUPERLITE_PROJECT_DIR")
OWN_ENV = {k: v for k, v in ENV.items() if k not in RUN_VARS}

# prints "ready", then records once the parent writes a line: all six start together
CHILD = f"""import sys
sys.path.insert(0, {str(SCRIPTS)!r})
import autocommit
i = sys.argv[1]
print("ready", flush=True)
sys.stdin.readline()
autocommit.record("T" + i, "t" + i, ["src/f" + i + ".py"], "plan.md")
"""

# a record that raises inside the lock, then a second one in the same process: a held lock would block it
FAILING = f"""import sys
sys.path.insert(0, {str(SCRIPTS)!r})
import autocommit
real = autocommit.stage
def boom(*a):
    raise RuntimeError("boom")
autocommit.stage = boom
try:
    autocommit.record("T1", "t1", ["src/f1.py"], "plan.md")
except RuntimeError:
    pass
autocommit.stage = real
autocommit.record("T1", "t1", ["src/f1.py"], "plan.md")
"""


def plan_text(owns):
    return "# P\n\n" + "".join(f"### T{i} t{i}\n**Owns:** {path}\n\n" for i, path in enumerate(owns, 1))


def lock_path(repo):
    return repo / git(repo, "rev-parse", "--git-path", "superlite-checkpoints.lock")


def state(repo):
    return json.loads((repo / ".superlite" / "checkpoints.json").read_text(encoding="utf-8"))


def test_parallel_records_keep_every_entry_1856(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "plan.md", plan_text(f"src/f{i}.py" for i in range(1, 7)))
    for i in range(1, 7):
        write(repo, f"src/f{i}.py", f"x = {i}\n")
    procs = [subprocess.Popen([sys.executable, "-c", CHILD, str(i)], cwd=repo, env=ENV, text=True,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
             for i in range(1, 7)]
    try:
        for p in procs:
            assert p.stdout.readline() == "ready\n"
        for p in procs:
            p.stdin.write("go\n")
            p.stdin.flush()
        for p in procs:
            _, err = p.communicate(timeout=60)
            assert p.returncode == 0, err
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
    entries = state(repo)["entries"]
    assert sorted(e["task"] for e in entries) == [f"T{i}" for i in range(1, 7)]
    for before, after in zip(entries, entries[1:]):
        assert git(repo, "rev-parse", f"{after['sha']}^") == before["sha"]
    last = entries[-1]["sha"]
    for i in range(1, 7):
        assert git(repo, "show", f"{last}:src/f{i}.py") == f"x = {i}"
    assert ".superlite" not in git(repo, "ls-tree", "-r", "--name-only", last)


def test_record_releases_the_lock_when_it_raises_1856(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "plan.md", plan_text(["src/f1.py"]))
    write(repo, "src/f1.py", "x = 1\n")
    r = subprocess.run([sys.executable, "-c", FAILING], cwd=repo, env=ENV, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert [e["task"] for e in state(repo)["entries"]] == ["T1"]
    assert lock_path(repo).is_file()
    assert not (repo / ".superlite" / "checkpoints.lock").exists()  # the lock stays out of `git status` (F-T2-3)


def test_apply_without_checkpoints_names_changed_tasks_1856(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "plan.md", plan_text(["src/a.py", "src/b.py"]))
    write(repo, "src/b.py", "x = 1\n")
    r = run("autocommit", "apply", "--plan", "plan.md", cwd=repo, env=OWN_ENV)
    assert r.returncode == 1
    assert r.stderr == ("apply: no checkpoints recorded (nothing to commit); T2 has changed files and no checkpoint: "
                        "run sl commit_task T2 --plan plan.md first\n")


def test_apply_without_checkpoints_names_every_task_in_plan_order_1856(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "plan.md", plan_text(["src/a.py", "src/b.py", "src/c.py", "src/d.py"]))
    write(repo, "src/d.py", "x = 1\n")
    write(repo, "src/b.py", "x = 1\n")
    (repo / "sub").mkdir()
    r = run("autocommit", "apply", "--plan", "../plan.md", cwd=repo / "sub", env=OWN_ENV)  # the plan path is relative to a subfolder
    assert r.returncode == 1
    assert r.stderr == ("apply: no checkpoints recorded (nothing to commit); T2, T4 have changed files and no checkpoint: "
                        "run sl commit_task T2 T4 --plan ../plan.md first\n")


def test_apply_without_checkpoints_clean_tree_1856(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "plan.md", plan_text(["src/a.py", "src/b.py"]))
    r = run("autocommit", "apply", "--plan", "plan.md", cwd=repo, env=OWN_ENV)
    assert r.returncode == 1
    assert r.stderr == "apply: no checkpoints recorded (nothing to commit)\n"


def hint(task, plan):
    return (f"apply: no checkpoints recorded (nothing to commit); {task} has changed files and no checkpoint: "
            f"run sl commit_task {task} --plan {shlex.quote(str(plan))} first\n")


def test_apply_hint_quotes_a_plan_path_with_a_space_1856(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "my plan.md", plan_text(["src/a.py", "src/b.py"]))
    write(repo, "src/b.py", "x = 1\n")
    r = run("autocommit", "apply", "--plan", "my plan.md", cwd=repo, env=OWN_ENV)
    assert r.returncode == 1
    assert r.stderr == hint("T2", "my plan.md")


def test_bare_apply_names_the_runs_unrecorded_task_1856(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "plan.md", plan_text(["src/a.py", "src/b.py"]))
    write(repo, ".superlite/stable.json", json.dumps({"plan": "plan.md"}))
    write(repo, "src/b.py", "x = 1\n")
    r = run("autocommit", "apply", cwd=repo, env=OWN_ENV)
    assert r.returncode == 1
    assert r.stderr == hint("T2", repo.resolve() / "plan.md")


def test_apply_hint_counts_a_claimed_file_for_its_task_1856(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "plan.md", plan_text(["src/a.py", "src/b.py"]))
    write(repo, ".superlite/progress.md", "# Progress ledger\n\n- Ruling: T2 also commits src/c.py - the task needs it\n")
    write(repo, "src/c.py", "x = 1\n")
    r = run("autocommit", "apply", "--plan", "plan.md", cwd=repo, env=OWN_ENV)
    assert r.returncode == 1
    assert r.stderr == hint("T2", "plan.md")


@pytest.mark.parametrize("command", [["apply", "--plan", "plan.md"], ["clean"]], ids=["apply", "clean"])
def test_apply_waits_for_checkpoint_lock_1856(tmp_path, command):
    repo = make_repo(tmp_path)
    write(repo, "plan.md", plan_text(["src/a.py"]))
    write(repo, "src/a.py", "x = 1\n")
    subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(SCRIPTS)!r}); import autocommit; "
                    'autocommit.record("T1", "t1", ["src/a.py"], "plan.md")'], cwd=repo, env=OWN_ENV, check=True, timeout=60)
    p = None
    try:
        with jsonfile.locked(lock_path(repo)):
            p = subprocess.Popen([sys.executable, str(SCRIPTS / "autocommit.py"), *command], cwd=repo, env=OWN_ENV,
                                 text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            with pytest.raises(subprocess.TimeoutExpired):
                p.wait(timeout=1)
        _, err = p.communicate(timeout=60)
    finally:
        if p and p.poll() is None:
            p.kill()
    assert p.returncode == 0, err
    assert not (repo / ".superlite" / "checkpoints.json").exists()
    if command[0] == "apply":
        assert git(repo, "show", "HEAD:src/a.py") == "x = 1"


def test_apply_hint_ignores_a_nested_superlite_file_1856(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "plan.md", plan_text(["app/"]))
    write(repo, "app/.superlite/state.json", "{}\n")
    r = run("autocommit", "apply", "--plan", "plan.md", cwd=repo, env=OWN_ENV)
    assert r.returncode == 1
    assert r.stderr == "apply: no checkpoints recorded (nothing to commit)\n"


def test_apply_hint_reads_the_callers_plan_in_a_subfolder_1856(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "plan.md", plan_text(["src/a.py", "src/b.py"]))
    write(repo, "sub/plan.md", plan_text(["src/b.py"]))
    write(repo, "src/b.py", "x = 1\n")
    r = run("autocommit", "apply", "--plan", "plan.md", cwd=repo / "sub", env=OWN_ENV)
    assert r.returncode == 1
    assert r.stderr == hint("T1", "plan.md")


def waits_for_the_lock(repo, command):
    """Run `autocommit command` while the state lock is held; it must not finish before the release."""
    p = None
    try:
        with jsonfile.locked(lock_path(repo)):
            p = subprocess.Popen([sys.executable, str(SCRIPTS / "autocommit.py"), *command], cwd=repo, env=OWN_ENV,
                                 text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            with pytest.raises(subprocess.TimeoutExpired):
                p.wait(timeout=1)
        out, err = p.communicate(timeout=60)
    finally:
        if p and p.poll() is None:
            p.kill()
    return p.returncode, out, err


@pytest.mark.parametrize("command,code", [(["apply", "--plan", "plan.md"], 1), (["clean"], 0)], ids=["apply", "clean"])
def test_first_record_lock_holds_without_state_folder_1856(tmp_path, command, code):
    repo = make_repo(tmp_path)
    write(repo, "plan.md", plan_text(["src/a.py"]))
    assert not (repo / ".superlite").exists()
    returncode, _, err = waits_for_the_lock(repo, command)
    assert returncode == code, err


def test_status_waits_for_checkpoint_lock_1856(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "plan.md", plan_text(["src/a.py"]))
    write(repo, "src/a.py", "x = 1\n")
    subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(SCRIPTS)!r}); import autocommit; "
                    'autocommit.record("T1", "t1", ["src/a.py"], "plan.md")'], cwd=repo, env=OWN_ENV, check=True, timeout=60)
    returncode, out, err = waits_for_the_lock(repo, ["status"])
    assert returncode == 0, err
    assert "checkpoints for run " in out
