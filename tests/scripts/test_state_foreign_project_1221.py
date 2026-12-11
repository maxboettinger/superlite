"""#1221: an inherited SUPERLITE_STATE_DIR is ignored, with one stderr line, when the cwd's checkout belongs to another
project: not at or below the state folder's git project and not a linked worktree of it (same git common dir). A cwd or
a state folder outside git keeps it, and a binding into the ignored folder's project is skipped too."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from test_session_state import A, repo, state  # noqa: F401  (repo is a fixture)

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"


def checkout(path):
    """A main checkout: a `.git` folder, as `git init` makes it."""
    (path / ".git").mkdir(parents=True)
    return path


def linked(path, common):
    """A linked worktree of the checkout whose git folder is `common`, as `git worktree add` writes its `.git` file."""
    path.mkdir(parents=True, exist_ok=True)
    (path / ".git").write_text(f"gitdir: {common}/worktrees/{path.name}\n")
    return path


def run_of(project):
    sd = project / ".superlite"
    sd.mkdir(parents=True, exist_ok=True)
    (sd / "stable.json").write_text("{}\n")
    return sd


def said(sd, proj, top):
    return (f"superlite: SUPERLITE_STATE_DIR {sd} belongs to {proj}; the cwd is in another project ({top}), "
            f"so it is ignored. Pass --plan {sd} to use it (#1221)")


def outside_git(tmp_path):
    if state.git_root(tmp_path) is not None:
        pytest.skip("tmp_path lies inside a git checkout")


def env_for(sd, cwd, launch=None):
    """The subprocess environment; `launch` is the session's launch folder ($SUPERLITE_PROJECT_DIR), unset when None."""
    drop = ("SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PROJECT_DIR", "SUPERLITE_PROJECT_DIR")
    env = {k: v for k, v in os.environ.items() if k not in drop}
    env.update(SUPERLITE_STATE_DIR=str(sd), PWD=str(cwd), PYTHONIOENCODING="utf-8")
    if launch is not None:
        env["SUPERLITE_PROJECT_DIR"] = str(launch)
    return env


def git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True, timeout=60)


@pytest.fixture
def at(monkeypatch):
    monkeypatch.setattr(state, "_ENV_SAID", set())

    def go(cwd, env_sd=None, sid=None, launch=None, claude=None):
        """`launch` is $SUPERLITE_PROJECT_DIR and `claude` is $CLAUDE_PROJECT_DIR; both unset when None."""
        monkeypatch.chdir(cwd)
        monkeypatch.setenv("PWD", str(cwd))
        for var in ("SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PROJECT_DIR", "SUPERLITE_PROJECT_DIR"):
            monkeypatch.delenv(var, raising=False)
        if launch is not None:
            monkeypatch.setenv("SUPERLITE_PROJECT_DIR", str(launch))
        if claude is not None:
            monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(claude))
        if sid:
            monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", sid)
        if env_sd is None:
            monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)
        else:
            monkeypatch.setenv("SUPERLITE_STATE_DIR", str(env_sd))
    return go


def test_foreign_project_ignores_the_env_once(tmp_path, at, capsys):
    run = checkout(tmp_path / "run")
    sd = run_of(run)
    other = checkout(tmp_path / "other")
    (other / "src").mkdir()
    at(other / "src", env_sd=sd)
    assert state.state_env() == ""
    assert state.foreign_project(sd) == other
    here = other / "src" / ".superlite"
    assert state._abs(state.resolve()) == here
    assert state._abs(state.default_dir()) == here
    assert state._abs(state.ledger_path()) == here / "progress.md"
    assert state._abs(state.incident_log()) == here / "incidents.jsonl"
    assert capsys.readouterr().err.splitlines() == [said(sd, run, other)]


def _same(tmp_path):
    run = checkout(tmp_path / "run")
    (run / "src").mkdir()
    return run / "src", run_of(run)


def _linked_outside(tmp_path):
    run = checkout(tmp_path / "run")
    return linked(tmp_path / "wt", run / ".git"), run_of(run)


def _external_repo_tree(tmp_path):
    run = checkout(tmp_path / "run")
    sd = run_of(run)
    ext = checkout(tmp_path / "ext")
    return linked(sd / "repos" / "T1", ext / ".git"), sd


def _submodule(tmp_path):
    run = checkout(tmp_path / "run")
    sub = run / "sub"
    sub.mkdir()
    (sub / ".git").write_text("gitdir: ../.git/modules/sub\n")
    return sub, run_of(run)


def _remote_tree(tmp_path):
    tree = checkout(tmp_path / "tree")
    return tree, tree / ".superlite"


def _symlinked_run(tmp_path):
    run = checkout(tmp_path / "run")
    (run / "src").mkdir()
    link = tmp_path / "link"
    try:
        os.symlink(run, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("os.symlink unavailable")
    sd = run_of(run)
    return run / "src", link / ".superlite"


def _cwd_outside_git(tmp_path):
    outside_git(tmp_path)
    run = checkout(tmp_path / "run")
    (tmp_path / "plain").mkdir()
    return tmp_path / "plain", run_of(run)


def _state_outside_git(tmp_path):
    outside_git(tmp_path)
    return checkout(tmp_path / "other"), tmp_path / "plain" / ".superlite"


def _probe(tmp_path):
    """A probe folder outside git with its own `.superlite`, and a run's state folder in a checkout."""
    outside_git(tmp_path)
    run = checkout(tmp_path / "run")
    probe = tmp_path / "probe"
    (probe / ".superlite").mkdir(parents=True)
    return probe, run_of(run), run


def _probe_and_state_outside(tmp_path):
    outside_git(tmp_path)
    sd = tmp_path / "a" / ".superlite"
    sd.mkdir(parents=True)
    (tmp_path / "b" / ".superlite").mkdir(parents=True)
    return tmp_path / "b", sd, tmp_path / "a"


def _cwd_holds_sd(tmp_path):
    outside_git(tmp_path)
    sd = tmp_path / "a" / ".superlite"
    sd.mkdir(parents=True)
    return tmp_path / "a", sd


def _own_symlinks_to_sd(tmp_path):
    outside_git(tmp_path)
    sd = tmp_path / "a" / ".superlite"
    sd.mkdir(parents=True)
    (tmp_path / "b").mkdir()
    try:
        os.symlink(sd, tmp_path / "b" / ".superlite", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("os.symlink unavailable")
    return tmp_path / "b", sd


def _own_is_a_file(tmp_path):
    outside_git(tmp_path)
    run = checkout(tmp_path / "run")
    (tmp_path / "c").mkdir()
    (tmp_path / "c" / ".superlite").write_text("x\n")
    return tmp_path / "c", run_of(run)


def _own_is_home(tmp_path):
    outside_git(tmp_path)
    run = checkout(tmp_path / "run")
    (tmp_path / "d" / ".superlite").mkdir(parents=True)
    return tmp_path / "d", run_of(run), tmp_path / "d" / ".superlite"


@pytest.mark.parametrize("layout", [_same, _linked_outside, _external_repo_tree, _submodule, _remote_tree,
                                    _symlinked_run, _cwd_outside_git, _state_outside_git, _cwd_holds_sd,
                                    _own_symlinks_to_sd, _own_is_a_file])
def test_the_env_is_kept(tmp_path, at, capsys, layout):
    cwd, sd = layout(tmp_path)
    launch = tmp_path / "launch"  # a known launch folder, distinct from the cwd: the keep comes from the layout
    launch.mkdir()
    at(cwd, env_sd=sd, launch=launch)
    assert state.foreign_project(sd) is None
    assert state.state_env() == str(sd)
    assert state.resolve() == sd
    assert capsys.readouterr().err == ""


def test_the_env_is_kept_for_the_home(tmp_path, at, monkeypatch, capsys):
    cwd, sd, home = _own_is_home(tmp_path)
    launch = tmp_path / "launch"
    launch.mkdir()
    at(cwd, env_sd=sd, launch=launch)
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    assert state.foreign_project(sd) is None
    assert state.state_env() == str(sd)
    assert capsys.readouterr().err == ""
    at(cwd, env_sd=home, launch=launch)
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    assert state.foreign_project(home) is None


def _symlink_to_home(tmp_path):
    """A probe whose `.superlite` is a symlink to the superlite home, a run's state folder in a checkout, a launch folder."""
    outside_git(tmp_path)
    run = checkout(tmp_path / "run")
    home = tmp_path / "h" / ".superlite"
    home.mkdir(parents=True)
    (tmp_path / "b").mkdir()
    try:
        os.symlink(home, tmp_path / "b" / ".superlite", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("os.symlink unavailable")
    return tmp_path / "b", run_of(run), home, run


def test_a_probe_symlinked_to_the_home_keeps_the_env(tmp_path, at, monkeypatch, capsys):
    probe, sd, home, run = _symlink_to_home(tmp_path)
    at(probe, env_sd=sd, launch=run)
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    assert state.foreign_project(sd) is None
    assert state.state_env() == str(sd)
    assert capsys.readouterr().err == ""


def test_a_probe_symlinked_to_the_home_keeps_the_binding(tmp_path, at, monkeypatch):
    probe, sd, home, run = _symlink_to_home(tmp_path)
    at(run, sid=A)
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    assert state.bind(sd, A) == A
    at(probe, sid=A, launch=run)
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    assert state.foreign_project(sd) is None
    assert state.resolve() == sd


def test_a_relative_override_aliasing_the_own_state_under_a_symlinked_pwd_is_kept(tmp_path, at, capsys):
    """sd `../state` is `a/state` logically (PWD `a/lnk`) but `b/state` physically; `a/state` links to the probe's own state."""
    outside_git(tmp_path)
    run = checkout(tmp_path / "run")
    probe = tmp_path / "b" / "probe"
    (probe / ".superlite").mkdir(parents=True)
    (tmp_path / "a").mkdir()
    try:
        os.symlink(probe, tmp_path / "a" / "lnk", target_is_directory=True)
        os.symlink(probe / ".superlite", tmp_path / "a" / "state", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("os.symlink unavailable")
    at(tmp_path / "a" / "lnk", env_sd="../state", launch=run)
    assert state.foreign_project("../state") is None
    assert capsys.readouterr().err == ""


def test_probe_with_own_state_ignores_the_env(tmp_path, at, capsys):
    probe, sd, run = _probe(tmp_path)
    at(probe, env_sd=sd, launch=run)
    assert state.foreign_project(sd) == probe
    assert state.state_env() == ""
    assert state._abs(state.resolve()) == probe / ".superlite"
    assert capsys.readouterr().err.splitlines() == [said(sd, run, probe)]


def test_probe_keeps_the_env_without_a_launch_folder(tmp_path, at, capsys):
    probe, sd, run = _probe(tmp_path)
    at(probe, env_sd=sd)
    assert state.foreign_project(sd) is None
    assert state.state_env() == str(sd)
    assert state.resolve() == sd
    assert capsys.readouterr().err == ""


def test_probe_that_is_the_launch_folder_keeps_the_env(tmp_path, at, capsys):
    probe, sd, run = _probe(tmp_path)
    at(probe, env_sd=sd, launch=probe)
    assert state.foreign_project(sd) is None
    assert state.state_env() == str(sd)
    assert state.resolve() == sd
    assert capsys.readouterr().err == ""
    at(probe, env_sd=sd, claude=probe)
    assert state.foreign_project(sd) is None


def test_claude_project_dir_wins_over_the_superlite_one(tmp_path, at):
    probe, sd, run = _probe(tmp_path)
    at(probe, env_sd=sd, launch=run, claude=probe)  # the launch folder is the probe: kept
    assert state.foreign_project(sd) is None
    at(probe, env_sd=sd, launch=probe, claude=run)  # the launch folder is the run: ignored
    assert state.foreign_project(sd) == probe


def test_probe_and_state_both_outside_git(tmp_path, at, capsys):
    b, sd, a = _probe_and_state_outside(tmp_path)
    at(b, env_sd=sd, launch=a)
    assert state.state_env() == ""
    assert state._abs(state.resolve()) == b / ".superlite"
    assert capsys.readouterr().err.splitlines() == [said(sd, a, b)]


def test_a_binding_is_skipped_from_a_probe(tmp_path, at):
    run = checkout(tmp_path / "run")
    sd = run_of(run)
    outside_git(tmp_path)
    probe = tmp_path / "probe"
    (probe / ".superlite").mkdir(parents=True)
    at(run, sid=A)
    assert state.bind(sd, A) == A
    at(probe, sid=A, launch=run)
    assert state._abs(state.resolve()) == probe / ".superlite"


def test_run_tests_from_a_probe_writes_its_own_state(tmp_path):
    probe, sd, run = _probe(tmp_path)
    cmd = f"{sys.executable} -c \"print('Executed 2 tests, with 0 failures (0 unexpected) in 0.1 (0.1) seconds')\""
    (probe / ".superlite" / "test-cmd.json").write_text(
        json.dumps({"language": "swift", "test": cmd, "test_file": cmd}), encoding="utf-8")
    r = subprocess.run([sys.executable, str(SCRIPTS / "run_tests.py"), "--fast", "a.py"], cwd=probe,
                       env=env_for(sd, probe, run), capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    for name in ("progress.md", "test-summary.json", "incidents.jsonl"):
        assert not (sd / name).exists(), name
    assert (probe / ".superlite" / "test-summary.json").is_file()
    assert "- tests" in (probe / ".superlite" / "progress.md").read_text(encoding="utf-8")


def test_a_no_result_run_from_a_probe_logs_into_the_probe(tmp_path):
    probe, sd, run = _probe(tmp_path)
    cmd = f"{sys.executable} -c \"print('nothing counted')\""
    (probe / ".superlite" / "test-cmd.json").write_text(
        json.dumps({"language": "swift", "test": cmd, "test_file": cmd}), encoding="utf-8")
    subprocess.run([sys.executable, str(SCRIPTS / "run_tests.py"), "--fast", "a.py"], cwd=probe,
                   env=env_for(sd, probe, run), capture_output=True, text=True, timeout=120)
    assert sorted(p.name for p in sd.iterdir()) == ["stable.json"]
    assert "no-result" in (probe / ".superlite" / "incidents.jsonl").read_text(encoding="utf-8")


@pytest.mark.parametrize("text,want", [
    ("gitdir: {c}/worktrees/wt", "{c}"),
    ("gitdir: {c}/modules/sub", "{c}/modules/sub"),
    ("garbage", None),
])
def test_common_dir_reads_the_git_file(tmp_path, text, want):
    c = tmp_path / "main" / ".git"
    c.mkdir(parents=True)
    w = tmp_path / "w"
    w.mkdir()
    (w / ".git").write_text(text.format(c=c) + "\n")
    assert state.common_dir(w) == (None if want is None else Path(want.format(c=c)).resolve())
    assert state.common_dir(tmp_path / "main") == c.resolve()
    assert state.common_dir(tmp_path) is None


def test_real_git_worktree_keeps_and_another_repo_ignores(tmp_path, at, capsys):
    run = tmp_path / "run"
    run.mkdir()
    git("init", "-q", cwd=run)
    git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "base", cwd=run)
    git("worktree", "add", "-q", "--detach", str(tmp_path / "wt"), cwd=run)
    sd = run_of(run)
    at(tmp_path / "wt", env_sd=sd)
    assert state.common_dir(tmp_path / "wt") == state.common_dir(run) == (run / ".git").resolve()
    assert state.resolve() == sd
    other = tmp_path / "other"
    other.mkdir()
    git("init", "-q", cwd=other)
    at(other, env_sd=sd)
    assert state._abs(state.resolve()) == other / ".superlite"
    assert capsys.readouterr().err.splitlines() == [said(sd, run, other)]


def test_a_binding_into_the_ignored_run_is_skipped(tmp_path, at):
    run = checkout(tmp_path / "run")
    sd = run_of(run)
    other = checkout(tmp_path / "other")
    at(run, sid=A)
    assert state.bind(sd, A) == A
    at(other, env_sd=sd, sid=A)
    assert state._abs(state.resolve()) == other / ".superlite"
    at(other, sid=A)
    assert state._abs(state.resolve()) == other / ".superlite"  # #1229, without the variable too


def _nested_below(tmp_path):
    run = checkout(tmp_path / "run")
    return checkout(run / ".build" / "n"), run_of(run), run


def _nested_in_task_tree(tmp_path):
    run = checkout(tmp_path / "run")
    sd = run_of(run)
    t = linked(sd / "trees" / "T1", run / ".git")
    return checkout(t / ".build" / "n"), sd, run


def _old_submodule(tmp_path):
    run = checkout(tmp_path / "run")
    return checkout(run / "sub"), run_of(run), run


NESTED = [_nested_below, _nested_in_task_tree, _old_submodule]


@pytest.mark.parametrize("layout", NESTED)
def test_nested_repo_is_another_project(tmp_path, at, capsys, layout):
    cwd, sd, run = layout(tmp_path)
    at(cwd, env_sd=sd)
    assert state.foreign_project(sd) == cwd
    assert state._abs(state.resolve()) == cwd / ".superlite"
    assert capsys.readouterr().err.splitlines() == [said(sd, run, cwd)]


def test_real_nested_repo_is_another_project(tmp_path, at):
    run = tmp_path / "run"
    n = run / ".build" / "n"
    n.mkdir(parents=True)
    git("init", "-q", cwd=run)
    git("init", "-q", cwd=n)
    sd = run_of(run)
    at(n, env_sd=sd)
    assert state._abs(state.resolve()) == n / ".superlite"


def test_a_binding_into_another_project_is_skipped_without_the_env(tmp_path, at, capsys):
    run = checkout(tmp_path / "run")
    sd = run_of(run)
    n = checkout(run / ".build" / "n")
    at(run, sid=A)
    assert state.bind(sd, A) == A
    at(n, sid=A)
    here = n / ".superlite"
    assert state._abs(state.resolve()) == here
    assert state._abs(state.default_dir()) == here
    assert state._abs(state.ledger_path()) == here / "progress.md"
    assert capsys.readouterr().err == ""
    at(run, sid=A)
    assert state.resolve() == sd
    wt = linked(tmp_path / "wt", run / ".git")
    at(wt, sid=A)
    with pytest.raises(state.Foreign):
        state.resolve()


def _bound_home(tmp_path, monkeypatch, run, sd):
    home = tmp_path / "home"
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    monkeypatch.chdir(run)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", A)
    monkeypatch.delenv("SUPERLITE_SESSION_ID", raising=False)
    assert state.bind(sd, A) == A
    return home


def test_where_names_the_skipped_binding(tmp_path, monkeypatch):
    run = checkout(tmp_path / "run")
    sd = run_of(run)
    n = checkout(run / ".build" / "n")
    home = _bound_home(tmp_path, monkeypatch, run, sd)
    env = env_for(sd, n)
    del env["SUPERLITE_STATE_DIR"]
    env.update(SUPERLITE_HOME=str(home), CLAUDE_CODE_SESSION_ID=A)
    r = subprocess.run([sys.executable, str(SCRIPTS / "state.py"), "where"], cwd=n, env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert r.stdout == f"{n / '.superlite'} (current directory; session binding {sd} skipped: cwd is in another project {n})\n"


@pytest.mark.parametrize("via", ["env", "binding"])
def test_incident_add_from_a_nested_repo_stays_out_of_the_run(tmp_path, monkeypatch, via):
    run = checkout(tmp_path / "run")
    sd = run_of(run)
    n = checkout(run / ".build" / "n")
    env = env_for(sd, n)
    if via == "binding":
        home = _bound_home(tmp_path, monkeypatch, run, sd)
        del env["SUPERLITE_STATE_DIR"]
        env.update(SUPERLITE_HOME=str(home), CLAUDE_CODE_SESSION_ID=A)
    r = subprocess.run([sys.executable, str(SCRIPTS / "incident.py"), "add", "--agent", "t", "--file", "a.py",
                        "--line", "1", "--context", "live check"], cwd=n, env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert not (sd / "incidents.jsonl").exists()
    assert (n / ".superlite" / "incidents.jsonl").is_file()


def test_for_plan_and_default_dir_treat_an_ignored_env_as_unset(tmp_path, repo, at):
    main, wa, _ = repo
    msd = run_of(main)
    at(main, sid=A)
    assert state.bind(msd, A) == A
    ysd = run_of(checkout(tmp_path / "y"))
    at(wa, env_sd=ysd, sid=A)
    assert state.state_env() == ""
    assert state._abs(state.default_dir()) == wa / ".superlite"
    plan = wa / "docs" / "superpowers" / "plans" / "p.md"
    plan.write_text("# p\n")
    assert state.for_plan(plan) == wa / ".superlite"


@pytest.mark.skipif(os.name == "nt", reason="Windows cannot delete the working folder")
def test_a_deleted_cwd_keeps_the_env(tmp_path, at, capsys):
    run = checkout(tmp_path / "run")
    sd = run_of(run)
    gone = tmp_path / "gone"
    gone.mkdir()
    at(gone, env_sd=sd)
    gone.rmdir()  # as a worker whose own task or mutate tree was removed
    assert state.foreign_project(sd) is None
    assert state.resolve() == sd
    assert state.for_plan(run / "p.md") == sd
    assert state.default_dir() == sd
    assert capsys.readouterr().err == ""


def test_where_names_the_ignored_env(tmp_path):
    run = checkout(tmp_path / "run")
    sd = run_of(run)
    other = checkout(tmp_path / "other")
    r = subprocess.run([sys.executable, str(SCRIPTS / "state.py"), "where"], cwd=other, env=env_for(sd, other),
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert r.stdout == f"{other / '.superlite'} (current directory; SUPERLITE_STATE_DIR ignored: cwd is in another project {other})\n"
    assert r.stderr.splitlines() == [said(sd, run, other)]


def test_incident_add_from_a_foreign_project_stays_out_of_the_run(tmp_path):
    run = checkout(tmp_path / "run")
    sd = run_of(run)
    other = checkout(tmp_path / "other")
    r = subprocess.run([sys.executable, str(SCRIPTS / "incident.py"), "add", "--agent", "t", "--file", "a.py",
                        "--line", "1", "--context", "live check"], cwd=other, env=env_for(sd, other),
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert not (sd / "incidents.jsonl").exists()
    assert (other / ".superlite" / "incidents.jsonl").is_file()


def test_orchestrator_refusal_names_the_binding_when_the_env_is_ignored(tmp_path, repo):
    from test_session_state import ORCH, sl
    main, wa, wb = (p.resolve() for p in repo)
    assert sl(main, A, "set", "ai", "--plan", wb / "docs" / "superpowers" / "plans" / "p.md").returncode == 0
    (wb / ".superlite" / "stable.json").write_text("{}\n")
    ysd = run_of(checkout(tmp_path / "y"))
    env = dict(env_for(ysd, wa), CLAUDE_CODE_SESSION_ID=A)
    r = subprocess.run([sys.executable, str(ORCH), "end"], cwd=wa, env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 2, r.stdout
    assert f"found is {wb / '.superlite'} (session binding)" in r.stderr, r.stderr
