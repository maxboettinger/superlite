# B365: an inherited SUPERLITE_STATE_DIR is ignored in another project (#1221)

**Goal:** a superlite tool run from a checkout of another project (a package reviewer's throwaway project) never writes into the run's `.superlite` through the `SUPERLITE_STATE_DIR` every fleet worker inherits; the run's project, its linked worktrees and the task, mutation, external-repo and remote trees keep the variable.
**Architecture:** `state.py` gains `common_dir` (a checkout's git common dir, read from `.git` without running git), `foreign_project` (the cwd's checkout top when it belongs to another project than a state folder) and `state_env` (the variable's value when honoured, else `""` after one stderr line per process). `resolve` uses `state_env`, and when the variable was ignored it also skips a session binding into that other project; `for_plan`, `default_dir` and `where` treat an ignored variable as unset.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issue #1221 (Expected and Suggested fix quoted in Global constraints); main's ruling: ignore it in state.resolve.
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/state.py, new tests/scripts/test_state_foreign_project_1221.py, this plan; skills/subagent-driven-development/scripts/orchestrator.py line 588 by ruling (below). Never edit hooks, run_tests.py, fleet.py or docs (other batches own some; the rest are follow-ups).
- Issue #1221 expected: a superlite tool run in a project that is not the run's project (and not a worktree or mutate tree of it) does not write into the run's state folder. Suggested fix (main ruled it): in `state.resolve`, ignore an inherited `SUPERLITE_STATE_DIR` when the cwd's git top level is outside the state folder's project and its worktrees, and print one stderr line saying it was ignored.
- `state.common_dir(top) -> Path | None`: `top/.git` a folder: that folder, resolved. A file starting `gitdir:`: G = the path after the colon (stripped; a relative one joins `top`); G/commondir readable: `(G / its stripped text).resolve()`; else G's parent named `worktrees`: `G.parent.parent.resolve()`; else `G.resolve()`. No `.git`, unreadable or another text: None. Never runs git.
- `state.foreign_project(sd) -> Path | None`: None (keep the variable) when any holds: the cwd is outside git (`git_root(".")` None); `private(sd)`; sd is outside git (`git_root(sd)` None); the cwd's top equals or lies below `git_root(sd)` (compared logical, then resolved, as `foreign_worktree` does); `common_dir` of both tops is equal and not None. Otherwise the cwd's top (`git_root(".")`, logical form).
- `state.state_env() -> str`: `$SUPERLITE_STATE_DIR` as given when set and `foreign_project` of it is None; `""` when unset or empty; `""` when foreign, after printing on stderr once per process per (value, top) pair (module set `state._ENV_SAID`), exactly: `superlite: SUPERLITE_STATE_DIR {sd} belongs to {proj}; the cwd is in another project ({top}), so it is ignored. Pass --plan {sd} to use it (#1221)` with sd = `_abs(value)`, proj = `git_root(sd)`, top = the foreign top.
- `resolve`: step 1 uses `state_env()` (the plugin refusal stays, for an honoured value). When the variable is set but ignored, a `bound()` folder whose `foreign_project` is not None is skipped (resolution goes on to `./.superlite` or the private folder); with the variable unset the binding rules stay as they are (#224 unchanged).
- `for_plan` and `default_dir`: `not state_env()` replaces `not os.environ.get("SUPERLITE_STATE_DIR")`.
- `where`: `how` is `SUPERLITE_STATE_DIR` only when `state_env()` is honoured; `session binding` only when the resolved folder equals `bound()` (`_abs` both); with an ignored variable and no `--plan`, `how` ends `; SUPERLITE_STATE_DIR ignored: cwd is in another project {top}`.
- Update the module docstring: step 1 names the #1221 rule in one sentence; the Library line adds common_dir, foreign_project, state_env. Keep each code line's `# O(...)` comment.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b365-foreign-project-state-dir/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

Ruling: the rule compares checkouts, not plain paths: an external-repo task tree (`<run>/.superlite/repos/<task>`, a worktree of another repository) and a submodule lie inside the run's project and keep the variable; a throwaway project inside the run's project folder keeps it too (lead's ruling).
Ruling: a cwd outside git and a state folder outside git keep the variable: the issue's rule needs a git top level, and tests and hosts without git set it on plain folders (lead's ruling).
Ruling: [scope] orchestrator.py:588 (no open batch lists it) names its folder source through state.state_env(), so an ignored variable is not named as the source of a binding's folder; added after the package review (lead's ruling).
Ruling: the session binding is skipped only when the variable was ignored in the same resolution; a bound coordinator that changes into another main checkout keeps today's #224 behaviour (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  ENV["SUPERLITE_STATE_DIR"] --> SE["state.state_env"]
  SE --> FP["state.foreign_project: cwd top vs git_root(sd), common_dir"]
  FP -- "None" --> USE["resolve returns the run folder"]
  FP -- "foreign top" --> IGN["one stderr line; value ignored"]
  IGN --> BIND["binding into that project skipped"]
  BIND --> CWD["./.superlite of the cwd, or the private folder"]
  SE --> FD["for_plan, default_dir, where"]
```

## File structure

- skills/subagent-driven-development/scripts/state.py: common_dir, foreign_project, state_env, `_ENV_SAID`, the resolve, for_plan, default_dir and where changes, docstring (T1).
- tests/scripts/test_state_foreign_project_1221.py: new tests (T1).

## Task graph

```mermaid
flowchart LR
  T1[state ignores a foreign-project SUPERLITE_STATE_DIR]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 state ignores a foreign-project SUPER :t1, 0, 508s
```

critical path: T1 (8.5 min) · peak width 1 · predicted build 8.5 min · predicted total ≈ 23.0 min

## State

**Probe entry:** none (every case is a named test in T1)
Package: library; categories state, path. Risks: a legitimate worker (task, mutation, external-repo or remote tree, linked worktree) losing its run; a fake `.git` layout in older tests read differently; the line printed more than once.

### T1 state ignores a foreign-project SUPERLITE_STATE_DIR · Complexity 5 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/state.py, tests/scripts/test_state_foreign_project_1221.py
**Components:** 1
**LOC owned:** 230
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (1 component, about 230 LOC, fast tests)
**Consumes:** none
**Produces:** state.common_dir(top) -> Path | None · state.foreign_project(sd) -> Path | None · state.state_env() -> str · state._ENV_SAID: set
**Review Focus:** `test_the_env_is_kept[_external_repo_tree]`: a worktree of another repo under `<run>/.superlite/repos/T1` keeps the run; `test_foreign_project_ignores_the_env_once`: four resolutions print exactly one line; `test_for_plan_and_default_dir_treat_an_ignored_env_as_unset`: the #224 swap applies when the variable is ignored.
**Steps:** 1 write the test file below verbatim; 2 run it: FAIL; 3 implement in state.py per Global constraints; 4 run it: PASS; 5 also run tests/scripts/test_state_foreign_worktree.py, test_session_state.py, test_orchestrator_takeover.py, test_orchestrator_worktree_guard.py, test_run_tests_mutate_1178.py, test_run_state_defaults_1131.py, test_resolve_per_plan.py, test_final_review_check.py, test_commit_task_b94.py and test_plan_folder_707*.py with `--fast PATHS --task T1`: all green, none edited.
**Notes:** `foreign_project` reads only `.git` entries (no subprocess): `resolve` runs in every tool. `state_env` is the one reader of the variable inside state.py.

**Test code (verbatim):** tests/scripts/test_state_foreign_project_1221.py
```python
"""#1221: an inherited SUPERLITE_STATE_DIR is ignored, with one stderr line, when the cwd's checkout belongs to another
project: not at or below the state folder's git project and not a linked worktree of it (same git common dir). A cwd or
a state folder outside git keeps it, and a binding into the ignored folder's project is skipped too."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from test_session_state import A, repo, state  # noqa: F401  (repo is a fixture)

SCRIPTS = Path(state.__file__).resolve().parent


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


def env_for(sd, cwd):
    env = {k: v for k, v in os.environ.items() if k not in ("SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID")}
    env.update(SUPERLITE_STATE_DIR=str(sd), PWD=str(cwd), PYTHONIOENCODING="utf-8")
    return env


def git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True, timeout=60)


@pytest.fixture
def at(monkeypatch):
    monkeypatch.setattr(state, "_ENV_SAID", set())

    def go(cwd, env_sd=None, sid=None):
        monkeypatch.chdir(cwd)
        monkeypatch.setenv("PWD", str(cwd))
        for var in ("SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID"):
            monkeypatch.delenv(var, raising=False)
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


def _cwd_outside_git(tmp_path):
    outside_git(tmp_path)
    run = checkout(tmp_path / "run")
    (tmp_path / "plain").mkdir()
    return tmp_path / "plain", run_of(run)


def _state_outside_git(tmp_path):
    outside_git(tmp_path)
    return checkout(tmp_path / "other"), tmp_path / "plain" / ".superlite"


@pytest.mark.parametrize("layout", [_same, _linked_outside, _external_repo_tree, _submodule, _remote_tree,
                                    _cwd_outside_git, _state_outside_git])
def test_the_env_is_kept(tmp_path, at, capsys, layout):
    cwd, sd = layout(tmp_path)
    at(cwd, env_sd=sd)
    assert state.foreign_project(sd) is None
    assert state.state_env() == str(sd)
    assert state.resolve() == sd
    assert capsys.readouterr().err == ""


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
    assert state.resolve() == sd  # without the variable the binding still leads to the run, as before #1221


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
```

## Review Focus

- state (T1): every honoured layout in `test_the_env_is_kept` stays green; the binding skip fires only with an ignored variable (`test_a_binding_into_the_ignored_run_is_skipped`).
- path (T1): logical and resolved comparisons, as `foreign_worktree`; a relative `gitdir:` joins the checkout top (`test_the_env_is_kept[_submodule]`).

## Self-review

One task, one file pair; every Global constraint maps to a named test; no placeholders; no running-app checks (library change).
