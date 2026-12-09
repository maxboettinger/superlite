# B501: checkpoint staging takes file names literally (#1557)

**Goal:** `autocommit.record` and `autocommit.edited_since` stage exactly the named files: a name holding glob characters (`tests/test_[s].py`, `src/*.py`) never pulls another path into a checkpoint.
**Architecture:** `autocommit.stage` runs `git ls-files` and `git add -A` with `GIT_LITERAL_PATHSPECS=1` merged into its temp-index env, the form `moved_overlap` and `replay_tree` in the same file already use. commit_task's autocommit-on path already passes `--literal-pathspecs`. No other function changes.
**Tech stack:** Python 3 stdlib, git, pytest via `sl run_tests`.
**Spec:** .superlite/spec-b501.md
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/autocommit.py, plus the new test tests/scripts/test_autocommit_literal_pathspecs_1557.py (held by no batch).
- commit_task.py (B510) and orchestrator.py stay unchanged.

Ruling: built inline (one task, two files), closed by a fresh fleet final reviewer; no AI plan pass, since an inline build has no dispatch (lead's ruling, B470 and B499 precedent).
Ruling: the env var `GIT_LITERAL_PATHSPECS=1`, not the `--literal-pathspecs` flag: it matches moved_overlap and replay_tree in autocommit.py and keeps the `git add -A failed` error text (lead's ruling).
Ruling: orchestrator.changed_since stays as it is: `git ls-tree` takes no glob magic (checked in a scratch repo, git 2.54) and its output is filtered by exact name (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  CT["commit_task, autocommit off"] --> R["autocommit.record"]
  AP["autocommit apply"] --> E["autocommit.edited_since"]
  R --> S["autocommit.stage: ls-files, add -A, literal pathspecs"]
  E --> S
  S --> T["temp index tree"]
```

## File structure

- skills/subagent-driven-development/scripts/autocommit.py: `stage` passes `GIT_LITERAL_PATHSPECS=1` to both git calls.
- tests/scripts/test_autocommit_literal_pathspecs_1557.py: record and edited_since with glob-like names, plus a removed directory.

## Task graph

```mermaid
flowchart LR
  T1[literal checkpoint staging]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 literal checkpoint staging :t1, 0, 933s
```

critical path: T1 (15.6 min) · peak width 1 · predicted build 15.6 min · predicted total ≈ 44.3 min

## autocommit

**Probe entry:** none (library function; the tests call it in a scratch repo)

### T1 literal checkpoint staging · Complexity 2 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/autocommit.py, tests/scripts/test_autocommit_literal_pathspecs_1557.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 1.5 min (1 component, about 60 LOC, fast tests)
**Covers:** 1, 2, 3
**Consumes:** autocommit.record(tid: str, title: str, files: list[str], plan: str | Path | None) -> tuple[str, bool] (existing) · autocommit.edited_since(tree: str, files: Sequence[str]) -> list[str] (existing)
**Produces:** none (stage keeps its signature)
**Review Focus:** state: `test_record_glob_name_stages_only_itself` and `test_record_star_name_stages_only_itself` keep the twin out of the tree; `test_record_removed_glob_name_leaves_twin_at_base` keeps the modified twin at its base blob; `test_edited_since_ignores_the_twin` returns []; `test_removed_directory_still_staged` drops pkg/x.py
**Test code (verbatim):**
```python
"""autocommit.stage takes file names as literal pathspecs: a glob-like name stages only itself (#1557)."""
import sys

import pytest

from test_autocommit import SCRIPTS, git, make_repo, write

sys.path.insert(0, str(SCRIPTS))
import autocommit  # noqa: E402

GLOB = "tests/test_[s].py"
TWIN = "tests/test_s.py"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    r = make_repo(tmp_path)
    monkeypatch.chdir(r)
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "0")
    return r


def tree_files(repo, rev):
    return {p for p in git(repo, "ls-tree", "-r", "-z", "--name-only", rev).split("\0") if p}


def commit_all(repo):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "files")


def test_record_glob_name_stages_only_itself(repo):
    write(repo, GLOB, "glob = 1\n")
    write(repo, TWIN, "twin = 1\n")
    sha, _ = autocommit.record("T1", "glob", [GLOB], "plan.md")
    files = tree_files(repo, sha)
    assert GLOB in files
    assert TWIN not in files


def test_record_star_name_stages_only_itself(repo):
    write(repo, "src/*.py", "star = 1\n")
    write(repo, "src/a.py", "a = 1\n")
    sha, _ = autocommit.record("T1", "star", ["src/*.py"], "plan.md")
    files = tree_files(repo, sha)
    assert "src/*.py" in files
    assert "src/a.py" not in files


def test_record_removed_glob_name_leaves_twin_at_base(repo):
    write(repo, GLOB, "glob = 1\n")
    write(repo, TWIN, "twin = 1\n")
    commit_all(repo)
    base_twin = git(repo, "rev-parse", f"HEAD:{TWIN}")
    (repo / GLOB).unlink()
    write(repo, TWIN, "twin = 2\n")
    sha, _ = autocommit.record("T1", "drop glob", [GLOB], "plan.md")
    assert GLOB not in tree_files(repo, sha)
    assert git(repo, "rev-parse", f"{sha}:{TWIN}") == base_twin


def test_edited_since_ignores_the_twin(repo):
    write(repo, GLOB, "glob = 1\n")
    git(repo, "--literal-pathspecs", "add", "--", GLOB)
    git(repo, "commit", "-q", "-m", "glob only")
    write(repo, TWIN, "twin = 1\n")
    tree = git(repo, "rev-parse", "HEAD^{tree}")
    assert autocommit.edited_since(tree, [GLOB]) == []


def test_removed_directory_still_staged(repo):
    write(repo, "pkg/x.py", "x = 1\n")
    commit_all(repo)
    (repo / "pkg/x.py").unlink()
    (repo / "pkg").rmdir()
    sha, _ = autocommit.record("T1", "drop pkg", ["pkg"], "plan.md")
    assert "pkg/x.py" not in tree_files(repo, sha)
```
**Steps:** 1 write the test file, 2 run it against the unchanged autocommit.py: the four glob tests FAIL, 3 add `GIT_LITERAL_PATHSPECS=1` to both git calls in `stage`, 4 run: PASS, 5 commit_task T1.
**Notes:** `{**env, "GIT_LITERAL_PATHSPECS": "1"}` keeps the caller's `GIT_INDEX_FILE`; the removed-directory test passes before and after the change and guards that a literal pathspec still matches the files below a directory.

## Review Focus

- The four glob tests fail on the unchanged autocommit.py (red run in step 2).
- A directory name still stages its removed files (`test_removed_directory_still_staged`).
- `stage` still writes only the temp index its env names: HEAD, the branch and the user's index stay untouched (the existing test_autocommit.py snapshot tests).

## Self-review

All three spec sections map to T1; no placeholder; one task, no edge.
