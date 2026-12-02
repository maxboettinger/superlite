# B429: sl worktree scratch help names the command; ensure leaves the run folder (#1381)

**Goal:** `sl worktree scratch --help` shows `-- COMMAND...` and says COMMAND runs with SUPERLITE_RUN_ROOT set; `sl worktree ensure` leaves `<run folder>/.superlite/` in place, so the SDD Setup step "write the start SHA to `.superlite/progress.md`" no longer fails in a fresh worktree.
**Architecture:** worktree.py only: the `scratch` subparser gets the existing SCRATCH_USAGE as its usage plus a description; `main()` calls a new `make_run_folder(path)` after `ensure()` for every state but `no-repo`. docs/tools.md's `worktree` row names both.
**Tech stack:** Python 3 stdlib (argparse, pathlib), pytest via `sl run_tests`.
**Spec:** .superlite/spec-1381.md (issue #1381: two feedback entries from #1353, quoted in the Design below).
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/worktree.py, docs/tools.md (no started batch holds it) and the new tests/scripts/test_worktree_1381.py. Never edit skills/subagent-driven-development/SKILL.md (13497 of its 13500 cap) or any file another started batch holds (backlog_run.py, fleet*.py, run_tests.py, trees.py among them).
- `worktree ensure` stdout stays exactly the path line and its exit codes stay unchanged; no new stderr line on success (B115: exact-stderr tests).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b429-worktree-scratch-ensure/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Issue part 1: "`sl worktree scratch --help` lists only `--rev` and `--repo`. Cause (1.7.21): worktree.py `main` cuts the command off before argparse, and the subparser has no usage text although SCRATCH_USAGE exists. Expected: help shows `-- COMMAND...` and says SUPERLITE_RUN_ROOT is set for it."
Fix: `sub.add_parser("scratch", usage=<SCRATCH_USAGE without its "usage: " prefix>, description=SCRATCH_HELP)`; `--repo` gets `metavar="DIR"`. SCRATCH_HELP names the arguments after `--` (one item a shell string, several joined), the start SHA (`--rev` overrides), the removal of the tree, and the five variables COMMAND sees, SUPERLITE_RUN_ROOT first.

Issue part 2: "in a fresh worktree from `sl worktree ensure <topic>` the Setup step writes `- start <sha>` to .superlite/progress.md and fails with 'No such file or directory'. Expected: `ensure` creates .superlite/ (and may write the start line), or a `sl progress start` command writes it."
Fix: `make_run_folder(path)` makes `<path>/.superlite` (exist_ok) and adds `.superlite/` to the repository's info/exclude through the existing `add_exclude`; `main()` calls it for states `created`, `exists` and `linked`, unless the run folder lies below a `.superlite` folder (a task, worker, scratch or mutation tree, #1324). An OSError prints one stderr line `worktree: cannot make <path>/.superlite: <reason>`; stdout and exit stay as before.

Ruling: `ensure` makes the folder and writes no start line (because the SDD Setup step already writes `- start <sha>` by hand and works once the folder exists; writing it too would double the line unless SDD SKILL.md changed, which sits at 13497 of its 13500 cap and would pull in the headless and evals layers) (lead's ruling).
Ruling: the folder is made in `main()`, not in `ensure()` (because backlog_run calls `worktree.ensure()` for lead worktrees and makes their `.superlite/` itself; the CLI is what the Setup step runs) (lead's ruling).
Ruling: no-repo makes nothing (because the start folder is not a git run root and has no SHA to record) and a tree below a `.superlite` folder makes nothing (because its state is its owner's, #1324) (lead's ruling).
Ruling: a folder that cannot be made is a stderr warning with exit 0 (because the worktree itself is ready and callers read only stdout) (lead's ruling).
Ruling: the top-level `--plan` usage line keeps naming only ensure and inplace (test_worktree_plan.py pins it; the issue is about the scratch help) (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  CLI["sl worktree ensure TOPIC"] --> E["ensure(): path, state"]
  E --> M["make_run_folder(path)"]
  M --> S["path/.superlite + info/exclude"]
  H["sl worktree scratch --help"] --> P["scratch subparser: usage + description"]
```

## File structure

- skills/subagent-driven-development/scripts/worktree.py: SCRATCH_HELP, the scratch subparser's usage and description, `make_run_folder`, its call in `main()`, docstring lines (T1).
- docs/tools.md: the `worktree` row names the run folder and the scratch help (T1).
- tests/scripts/test_worktree_1381.py: the tests below (T1).

## Task graph

```mermaid
flowchart LR
  T1[scratch help and run folder]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 scratch help and run folder :t1, 0, 523s
```

critical path: T1 (8.7 min) · peak width 1 · predicted build 8.7 min · predicted total ≈ 23.2 min

## Worktree

### T1 scratch help and run folder · Complexity 2 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/worktree.py, docs/tools.md, tests/scripts/test_worktree_1381.py
**Components:** 2
**LOC owned:** 110
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (2 components, about 110 LOC, fast tests)
**Covers:** 1, 2
**Consumes:** none
**Produces:** worktree.make_run_folder(path: Path) -> Path · worktree.SCRATCH_HELP: str
**Review Focus:** CLI protocol and file state: `test_scratch_help_names_the_command_and_run_root`, `test_scratch_help_before_the_command_runs_nothing`, `test_ensure_makes_an_ignored_run_folder`, `test_ensure_keeps_an_existing_run_folder`, `test_ensure_from_a_linked_worktree_makes_its_folder`, `test_ensure_no_repo_makes_nothing`, `test_ensure_in_a_task_tree_makes_no_folder`, `test_ensure_with_a_file_at_superlite_warns`
**Test code (verbatim):** tests/scripts/test_worktree_1381.py:
```python
"""#1381: `sl worktree scratch --help` shows `-- COMMAND...` and SUPERLITE_RUN_ROOT; `worktree ensure` leaves the run folder's .superlite/ in place."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"
SL = SCRIPTS / "sl"
sys.path.insert(0, str(SCRIPTS))

import worktree  # noqa: E402


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True).stdout


def cli(*args, cwd=None):
    return subprocess.run(["bash", str(SL), "worktree", *map(str, args)], capture_output=True, text=True,
                          encoding="utf-8", cwd=cwd)


@pytest.fixture
def repo(tmp_path):
    path = tmp_path.resolve() / "repo"
    path.mkdir()
    git(path, "init", "-q", "-b", "main")
    git(path, "config", "user.name", "t")
    git(path, "config", "user.email", "t@t")
    (path / "a.txt").write_text("one\n", encoding="utf-8")
    git(path, "add", ".")
    git(path, "commit", "-q", "-m", "init")
    return path


def test_scratch_help_names_the_command_and_run_root():
    r = cli("scratch", "--help")
    assert r.returncode == 0
    assert "usage: worktree scratch [--rev REV] [--repo DIR] -- COMMAND..." in r.stdout
    assert "SUPERLITE_RUN_ROOT" in r.stdout and "SUPERLITE_SCRATCH_TREE" in r.stdout
    assert "--repo DIR" in r.stdout
    assert worktree.SCRATCH_HELP.split()[0] in r.stdout


def test_scratch_help_before_the_command_runs_nothing(tmp_path):
    marker = tmp_path / "ran"
    r = cli("scratch", "--help", "--", f"touch {marker}")
    assert r.returncode == 0
    assert "-- COMMAND..." in r.stdout
    assert not marker.exists()


def test_ensure_makes_an_ignored_run_folder(repo):
    r = cli("ensure", "x", "--repo", repo)
    assert r.returncode == 0
    wt = repo / ".claude/worktrees/superlite-x"
    assert r.stdout.splitlines() == [wt.as_posix()]
    assert (wt / ".superlite").is_dir()
    (wt / ".superlite" / "progress.md").write_text("- start abc\n", encoding="utf-8")  # the SDD Setup step
    assert git(wt, "status", "--porcelain") == ""
    assert (repo / ".git" / "info" / "exclude").read_text(encoding="utf-8").splitlines().count(".superlite/") == 1


def test_ensure_keeps_an_existing_run_folder(repo):
    wt = Path(cli("ensure", "x", "--repo", repo).stdout.strip())
    led = wt / ".superlite" / "progress.md"
    led.write_text("- start abc\n", encoding="utf-8")
    r = cli("ensure", "x", "--repo", repo)  # state exists
    assert r.returncode == 0 and r.stdout.strip() == wt.as_posix()
    r = cli("ensure", "y", cwd=wt)  # state linked
    assert r.returncode == 0 and r.stdout.strip() == wt.as_posix()
    assert led.read_text(encoding="utf-8") == "- start abc\n"
    assert (repo / ".git" / "info" / "exclude").read_text(encoding="utf-8").splitlines().count(".superlite/") == 1


def test_ensure_from_a_linked_worktree_makes_its_folder(repo, tmp_path):
    other = tmp_path.resolve() / "other"
    git(repo, "worktree", "add", "-q", "-b", "feat", str(other))
    r = cli("ensure", "x", cwd=other)
    assert r.returncode == 0 and r.stdout.strip() == other.as_posix()
    assert (other / ".superlite").is_dir()
    assert not (repo / ".claude" / "worktrees").exists()


def test_ensure_no_repo_makes_nothing(tmp_path):
    plain = tmp_path.resolve() / "plain"
    plain.mkdir()
    r = cli("ensure", "x", "--repo", plain)
    assert r.returncode == 0 and r.stdout.strip() == plain.as_posix()
    assert not (plain / ".superlite").exists()


def test_ensure_in_a_task_tree_makes_no_folder(repo):
    tree = repo / ".superlite" / "trees" / "T1"
    git(repo, "worktree", "add", "-q", "--detach", str(tree), "HEAD")
    r = cli("ensure", "x", cwd=tree)
    assert r.returncode == 0 and r.stdout.strip() == tree.as_posix()
    assert not (tree / ".superlite").exists()


def test_ensure_with_a_file_at_superlite_warns(repo):
    wt = Path(cli("ensure", "x", "--repo", repo).stdout.strip())
    (wt / ".superlite").rmdir()
    (wt / ".superlite").write_text("not a folder\n", encoding="utf-8")
    r = cli("ensure", "x", "--repo", repo)
    assert r.returncode == 0
    assert r.stdout.splitlines() == [wt.as_posix()]
    assert f"worktree: cannot make {wt.as_posix()}/.superlite: " in r.stderr


def test_make_run_folder_is_idempotent(repo):
    sd = worktree.make_run_folder(repo)
    assert sd == repo / ".superlite" and sd.is_dir()
    assert worktree.make_run_folder(repo) == sd
    assert (repo / ".git" / "info" / "exclude").read_text(encoding="utf-8").splitlines().count(".superlite/") == 1


def test_tools_row_names_the_run_folder_and_scratch_help():
    row = next(ln for ln in (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines() if ln.startswith("| `worktree` |"))
    assert "leaves the run's state folder `<run folder>/.superlite/` in place" in row
    assert "`worktree: cannot make <path>/.superlite: <reason>`" in row
    assert "`worktree scratch --help` prints that usage line and names the variables COMMAND sees (#1381)." in row
```
**Steps:** 1 write the test file, 2 run it: FAIL, 3 implement the worktree.py and docs/tools.md edits in Notes, 4 run the verify command: PASS
**Notes:**
- `SCRATCH_HELP` (module constant after SCRATCH_USAGE), exactly: `"Run COMMAND (the arguments after --; one item is a shell string, several are joined) through sh in a detached scratch tree at the run's start SHA (--rev REV overrides), then remove the tree. COMMAND runs with SUPERLITE_RUN_ROOT (the run root), SUPERLITE_SCRATCH_TREE, SUPERLITE_SCRATCH_SHA, SUPERLITE_DERIVED_DATA_PATH and SUPERLITE_SOURCE_PACKAGES set."`
- scratch subparser: `sub.add_parser("scratch", usage=SCRATCH_USAGE[len("usage: "):], description=SCRATCH_HELP)`; `sc.add_argument("--repo", default=".", metavar="DIR")`. The `--` cut in `main()` stays as it is.
- `make_run_folder(path)`: `sd = Path(path) / ".superlite"`; `sd.mkdir(exist_ok=True)`; `add_exclude(path, ".superlite", ".superlite/x")`; return `sd`. OSError propagates.
- In `main()`, after the state-specific `elif` chain and before the `ensure_lines` loop: when `state != "no-repo"` and no parent of `path` is named `.superlite` (`_not_a_run(path, None)` is that test), call `make_run_folder(path)`; on OSError print `f"worktree: cannot make {path.as_posix()}/.superlite: {ex.strerror or ex}"` to stderr and go on (exit 0, stdout unchanged).
- worktree.py docstring: at the end of the paragraph that starts "From a linked worktree" (after "from a linked worktree `--dir` changes nothing.") append: "Every state but no-repo leaves `<run folder>/.superlite/` in place (made when missing, `.superlite/` added to info/exclude) unless the run folder lies below a `.superlite` folder; a folder it cannot make is one stderr line, exit unchanged (#1381)." Every new line keeps the file's ` # O(...)` comment convention.
- docs/tools.md `worktree` row: right after "the start folder is printed with a stderr note (`no-repo`)." insert " Every other state leaves the run's state folder `<run folder>/.superlite/` in place (made when missing, `.superlite/` added to `.git/info/exclude`), so the SDD Setup step can write `- start <sha>` to its progress.md; a run folder below a `.superlite/` folder (a task, worker, scratch or mutation tree) gets none, and a folder it cannot make is one stderr line `worktree: cannot make <path>/.superlite: <reason>` with the exit unchanged (#1381)." and right after "1 tree not prepared (#816)." insert " `worktree scratch --help` prints that usage line and names the variables COMMAND sees (#1381)."
- Verify: `<abs sl> run_tests --fast tests/scripts/test_worktree_1381.py tests/scripts/test_worktree.py tests/scripts/test_worktree_plan.py tests/scripts/test_worktree_dir_502.py tests/scripts/test_worktree_bootstrap.py tests/scripts/test_worktree_bare_589.py tests/scripts/test_worktree_scratch_816.py tests/scripts/test_docs_b262_scratch.py tests/scripts/test_hooks_doc.py --task T1 --background --plan .superlite`, then its `wait:` line.
- Kind design: the folder guard and the error path need judgment; no Review Focus case is deep or numeric.

**Probe entry:** none (a CLI that creates git worktrees; its cases are the named tests above)

## Review Focus

Package worktree (CLI, file I/O): protocol (subcommand help, `--` cut), state (exists and linked runs keep their ledger), file (exclude written once, a file where the folder goes). Cases are in T1.

## Self-review

Coverage: part 1 and part 2 of #1381 map to T1. No placeholders. One task, no edges. Plan under 15k characters.
