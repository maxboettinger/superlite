# B369: remote_apply.apply replaces a file with a symlink, and a file and a folder may swap, without stopping halfway (#1211)

**Goal:** `remote_apply.apply` applies a remote snapshot that turns a regular file into a symlink (today `os.symlink` raises `FileExistsError` after earlier writes landed), and a snapshot where a folder becomes a file or a file becomes a folder; a folder or file in the way that the apply's own deletions do not clear is a conflict, so nothing is written and nothing raises midway.
**Architecture:** inside `apply` only. Classification: `gone` = the deletions the apply would write (status `D`, not skipped); a write whose `new` is not None and whose path `_in_way(root, path, gone)` (a non-symlink folder at the path holding a file or symlink outside `gone`, or holding nothing at all; or a regular file at one of its parent folders that is not in `gone`) is a conflict. Write loop: deletions first (stable sort on `new is not None`); before a write, a non-symlink folder at the path is removed folder by folder, deepest first, with `rmdir` (only the empty folders the deletions left); then unlink when the path is a symlink, or when `mode == "120000"` and the path is a regular file. Mirrors `fleet_remote_collect._put` and `_in_way` (B359's grant), which stay unchanged.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issue #1211 (Expected: "A file replaced by a symlink in the remote snapshot is applied like any other change: the local file is replaced by the link, and the apply never stops halfway." Suggested fix: "Also unlink when `mode == \"120000\"` and `lp.is_file()`, as `fleet_remote_collect._put` already does. Add a regression test that applies a snapshot turning a file into a symlink after another write.")
**Detail:** tests
**Wave0:** none

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/remote_apply.py, tests/scripts/test_remote_apply_symlink_1211.py (new). Never edit fleet_remote_collect.py (B363 owns it), tests/scripts/test_remote_apply.py, or any other file; other batches own them.
- `apply(root, start, stop, allowed)`'s signature, its return dict `{"applied", "skipped", "conflicts"}` and the order of `applied` (diff-tree order) stay as today; a conflict still returns `{"applied": [], "skipped": ..., "conflicts": [...]}` and writes nothing.
- Every code line in remote_apply.py keeps the repo's `# O(...)` complexity comment form (a trailing `| note` allowed).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b369-remote-apply-symlink-swap/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

Ruling: adjacent fix: a folder that becomes a file (IsADirectoryError mid-apply) and an untracked local file where a new folder goes (FileExistsError from mkdir mid-apply) fail in the same write loop as #1211; apply now runs deletions first, removes the empty folders they leave, and counts a folder or file still in the way as a conflict, as B359's grant (`fleet_remote_collect._put`, `_in_way`) already rules (lead's ruling).
Ruling: the helpers live in remote_apply.py as private functions; fleet_remote_collect.py (B363's file) keeps its own copies; merging them is a follow-up (lead's ruling).
Ruling: an empty local folder (no file or symlink inside) where a write goes is a conflict, exactly as `_in_way` rules for grants (lead's ruling).
Ruling: this plan, its progress and build-report files lie outside the brief's file list; no open batch lists docs/plans, so B369 adds them (lead's ruling).
LAYERS: unit

## Coverage

| Category | State | Basis |
|---|---|---|
| Scope and success criteria | settled | #1211 Expected; success = the four red tests below pass and test_remote_apply.py stays green |
| Domain and data model | n/a | no new data |
| Persistence and migration | n/a | nothing stored |
| Interfaces and contracts | ruled | `apply` signature and return dict unchanged; new private `_in_way(root, path, gone) -> bool` |
| UI states | n/a | library |
| Concurrency and state ownership | n/a | one call writes one tree, as today |
| Error handling and recovery | ruled | a folder or file in the way is a conflict (nothing written); rmdir removes only empty folders |
| Security and privacy | ruled | rmdir never deletes a file; a symlinked folder is unlinked, never followed |
| Performance and limits | ruled | `_in_way` walks the folder at a write path only when one is there: O(entries) |
| Observability | n/a | the existing conflicts list names the path |
| Testing strategy | ruled | tmp git repo, `snapshot` + `reset --hard`, as test_remote_apply.py |
| Compatibility | ruled | every existing apply case keeps its result |
| Rollout | n/a | next patch version |
| Research unknowns | n/a | the lead reproduced all four failures against c99d3b40 |

## Main diagram

```mermaid
flowchart LR
  DT["diff-tree start..stop"] --> CL["classify: three-state compare"]
  CL --> GONE["gone = D paths not skipped"]
  GONE --> IW{"_in_way(path, gone)?"}
  IW -->|yes| CF["conflict: write nothing"]
  IW -->|no| WR["writes"]
  WR --> SORT["deletions first"]
  SORT --> PUT["rmdir emptied folder; unlink symlink or file before symlink; write"]
```

## File structure

- skills/subagent-driven-development/scripts/remote_apply.py: `_in_way`, the conflict check in `apply`'s classification, the ordered write loop, one module-docstring clause (T1).
- tests/scripts/test_remote_apply_symlink_1211.py: the regression cases (T1).

## Task graph

```mermaid
flowchart LR
  T1[safe file, symlink and folder swaps in apply]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 safe file symlink and folder swaps in :t1, 0, 197s
```

critical path: T1 (3.3 min) · peak width 1 · predicted build 3.3 min · predicted total ≈ 11.8 min

## remote_apply

**Probe entry:** none (a library function over a git repo; covered by named tests)

### T1 safe file, symlink and folder swaps in apply · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/remote_apply.py, tests/scripts/test_remote_apply_symlink_1211.py
**Components:** 1
**LOC owned:** 95
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Produces:** remote_apply.apply(root, start, stop, allowed) -> dict
  e.g. start has a.py and c.py ("base\n"); stop edits a.py to "stop-a\n" and turns c.py into a symlink to a.py; local equals start -> `{"applied": ["a.py", "c.py"], "skipped": [], "conflicts": []}`, c.py a symlink to a.py
**Review Focus:** state, error
**Test code (tests):**
```python
# tests/scripts/test_remote_apply_symlink_1211.py
import os, shutil, sys
import pytest
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import remote_apply as ra  # noqa: E402
from test_remote_apply import git, put  # noqa: E402


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"; r.mkdir()
    git(r, "init", "-q")
    for f in ("a.py", "c.py", "tool", "pkg/x.py", "pkg/sub/y.py"):
        put(r, f, "base\n")
    git(r, "add", "-A"); git(r, "commit", "-qm", "base")
    return r


def _pkg_becomes_file(repo):
    start = git(repo, "rev-parse", "HEAD")
    put(repo, "a.py", "stop-a\n")
    shutil.rmtree(repo / "pkg"); put(repo, "pkg", "now a file\n")
    stop = ra.snapshot(str(repo), "refs/x/stop")
    (repo / "pkg").unlink(); git(repo, "reset", "-q", "--hard", start)
    return start, stop


def test_file_becomes_symlink_after_another_write(repo):
    start = git(repo, "rev-parse", "HEAD")
    put(repo, "a.py", "stop-a\n")
    (repo / "c.py").unlink(); os.symlink("a.py", repo / "c.py")
    stop = ra.snapshot(str(repo), "refs/x/stop")
    (repo / "c.py").unlink(); git(repo, "reset", "-q", "--hard", start)
    assert (repo / "c.py").is_file() and not (repo / "c.py").is_symlink()
    r = ra.apply(str(repo), start, stop, None)
    assert r == {"applied": ["a.py", "c.py"], "skipped": [], "conflicts": []}
    assert (repo / "a.py").read_text() == "stop-a\n"
    assert (repo / "c.py").is_symlink() and os.readlink(repo / "c.py") == "a.py"


def test_folder_becomes_file(repo):
    start, stop = _pkg_becomes_file(repo)
    r = ra.apply(str(repo), start, stop, None)
    assert r == {"applied": ["a.py", "pkg", "pkg/sub/y.py", "pkg/x.py"], "skipped": [], "conflicts": []}
    assert (repo / "pkg").is_file() and (repo / "pkg").read_text() == "now a file\n"
    assert (repo / "a.py").read_text() == "stop-a\n"


def test_folder_holding_an_untracked_file_is_conflict(repo):
    start, stop = _pkg_becomes_file(repo)
    put(repo, "pkg/local.txt", "mine\n")
    r = ra.apply(str(repo), start, stop, None)
    assert r == {"applied": [], "skipped": [], "conflicts": ["pkg"]}
    assert (repo / "a.py").read_text() == "base\n"
    assert (repo / "pkg/x.py").read_text() == "base\n" and (repo / "pkg/local.txt").read_text() == "mine\n"


def test_untracked_file_where_a_folder_goes_is_conflict(repo):
    start = git(repo, "rev-parse", "HEAD")
    put(repo, "a.py", "stop-a\n"); put(repo, "lib/m.py", "m\n")
    stop = ra.snapshot(str(repo), "refs/x/stop")
    git(repo, "reset", "-q", "--hard", start); shutil.rmtree(repo / "lib")
    put(repo, "lib", "local file\n")
    r = ra.apply(str(repo), start, stop, None)
    assert r == {"applied": [], "skipped": [], "conflicts": ["lib/m.py"]}
    assert (repo / "a.py").read_text() == "base\n" and (repo / "lib").read_text() == "local file\n"


def test_tracked_file_becomes_folder(repo):
    start = git(repo, "rev-parse", "HEAD")
    (repo / "tool").unlink(); put(repo, "tool/run.py", "run\n")
    stop = ra.snapshot(str(repo), "refs/x/stop")
    shutil.rmtree(repo / "tool"); git(repo, "reset", "-q", "--hard", start)
    r = ra.apply(str(repo), start, stop, None)
    assert r == {"applied": ["tool", "tool/run.py"], "skipped": [], "conflicts": []}
    assert (repo / "tool/run.py").read_text() == "run\n"
```
**Steps:** 1 write the test file as above, 2 run: the first four FAIL (FileExistsError, IsADirectoryError, IsADirectoryError, FileExistsError; the lead saw them on c99d3b40), test_tracked_file_becomes_folder passes already (it guards `gone`), 3 implement, 4 run the new file and tests/scripts/test_remote_apply.py: PASS
**Notes:** Add `_in_way(root, path, gone)` above `apply`, the same logic as `fleet_remote_collect._in_way` (lines 202-207; read it, do not import it: fleet_remote_collect imports remote_apply). In `apply`, compute `gone` before the classification loop: every change with status `D` that the skip rule (`.superlite/` prefix or not `owns_match`) keeps. Add `and not (new is not None and _in_way(root, path, gone))` to the two branches that append to `writes` (the `local == new ... exec_start` branch and the `local == old` branch), so either becomes a conflict. Write loop: iterate `sorted(writes, key=lambda w: w[1] is not None)`; in the write branch, after `mkdir(parents=True, exist_ok=True)`, if the path is a folder and not a symlink, `rmdir` each entry of `sorted(lp.rglob("*"), reverse=True)` and then the folder (as `_put` lines 190-192); then `if lp.is_symlink() or (mode == "120000" and lp.is_file()): lp.unlink()`. Extend the module docstring's `apply` sentence by one clause: deletions first, a file and a folder may swap, a folder or file in the way is a conflict. Keep the `# O(...)` comment on every new line.

## Review Focus

Package type: library (remote_apply, called by fleet_remote_collect.collect for remote write workers). Categories: state (the filesystem between classification and writes: `gone` must name only deletions the apply really writes, a skipped deletion keeps its file in the way), error (no exception escapes mid-write on a file, symlink or folder swap; a conflict writes nothing). Specific risks: rmdir on a folder that still holds a file (must be ruled a conflict first, never reached); a symlink to a folder treated as a folder (unlink it, never rmdir or recurse into it); deletions-first changing `applied` order (it must not: `applied` is built in the classification loop); the file-to-symlink unlink firing on a folder.

## Self-review

The issue's Expected and its suggested regression test map to test_file_becomes_symlink_after_another_write; the adjacent fix maps to the three folder tests. One task, no parallel sharing; LAYERS unit only (scripts and tests).
