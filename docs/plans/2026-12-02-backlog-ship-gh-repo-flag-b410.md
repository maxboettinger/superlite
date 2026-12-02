# Superlite: backlog ship reads the merge commit with -R (B410: #1342)

**Goal:** every `gh` call `sl backlog ship` runs names the repository the batch ships to, so a fork checkout with an upstream remote never reads the parent repository's PR for the merge commit (#1342).
**Architecture:** `backlog_ship._merge` reads the merge commit for the patch tag with `gh pr view N --json mergeCommit`; it gains `-R ctx["repo"]` after the PR number, as the state and headRefOid reads already do. A regression test drives the lead merge and `merge --from-main` and checks every recorded `gh` call names `-R o/r`.
**Tech stack:** Python 3.10+ stdlib, pytest through `sl run_tests`.
**Spec:** this file, section Design; issue #1342.
**Detail:** tests
**Target-min:** 11
**Wave0:** none
**Worktree:** none
**Coverage:** off

Global constraints:
- Every new or changed code line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment the existing lines carry.
- Edit only the files your task owns. Existing tests stay green; no existing test function changes. An existing test whose verdict your change flips: stop and report NEEDS_CONTEXT with the test, the command and both verdicts. No version edits.
- Verify with `sl run_tests --fast <your test files> --task Tn`, then once more with the existing test files your task's Notes name.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b410-backlog-ship-gh-repo-flag/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

LAYERS: unit

Ruling: MISSED TARGET accepted: one one-line task; the predicted 15.1 min is the floor of one implementer cycle, nothing to split (lead's).

## Design

Ruling: #1342 (lead's): the merge-commit read in `backlog_ship._merge` becomes `["gh", "pr", "view", str(n), "-R", ctx["repo"], "--json", "mergeCommit", "-q", ".mergeCommit.oid"]`, `-R` after the number as the state and headRefOid reads in `_done` do; `ctx["repo"]` is always set, since `main` and `_from_main` refuse a batch with no recorded repo.
Ruling: #1342 (lead's): the merge-commit read is the only `gh` call in backlog_ship.py without `-R` (the issue view, the `_pr_wait` rollup, the state and headRefOid reads carry it; the `_stuck` rerun text already names `-R`); the ship-path helpers it calls (release_tag, backlog_run.project_cleanup and _shipped, ship_lock, batch_cost) run no `gh`, so the fix stays in one line.
Ruling: (lead's) the regression tests live in tests/scripts/test_backlog_ship_stuck_1291.py, the test file the lead brief lists, beside the existing ship-merge fakes: a lead merge and a `merge --from-main`, each with a version, whose fake answers the merge-commit read only when it names `-R o/r`, and each checks every recorded `gh` call names `-R o/r`.

```mermaid
flowchart LR
  M[backlog_ship._merge] -->|"gh pr view N -R repo --json mergeCommit"| G[GitHub]
  M -->|merge sha| RT[release_tag.tag]
```

```mermaid
flowchart LR
  T1[merge commit read names the repo]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 merge commit read names the repo :t1, 0, 274s
```

critical path: T1 (4.6 min) · peak width 1 · predicted build 4.6 min · predicted total ≈ 15.1 min (target ✗ 11.0)

## File structure

- `skills/subagent-driven-development/scripts/backlog_ship.py`: the merge-commit read passes `-R ctx["repo"]`.
- `tests/scripts/test_backlog_ship_stuck_1291.py`: two #1342 regression tests (lead merge, merge --from-main).

## Test command

**Probe entry:** none (CLI script; every case is a named test in its task)

### T1 merge commit read names the repo · Complexity 1 (O-1) · Est. context 25k
**Owns:** skills/subagent-driven-development/scripts/backlog_ship.py, tests/scripts/test_backlog_ship_stuck_1291.py
**Components:** 1
**LOC owned:** 30
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Review Focus:** `test_merge_commit_read_names_the_repo_1342`: a lead merge of B1 at version 1.5.8 whose fake answers only `gh pr view 201 -R o/r` with SHA prints `tag v1.5.8 at <SHA>` first, records the exact mergeCommit argv with `-R o/r`, and every recorded `gh` call names `-R o/r`; `test_from_main_merge_commit_read_names_the_repo_1342`: the same for `merge --from-main` and PR #301.
**Test code (verbatim):** append to tests/scripts/test_backlog_ship_stuck_1291.py, and add `import types` next to `import sys` at its top:
```python
SHA = "0123456789abcdef0123456789abcdef01234567"


def _tagged(monkeypatch):
    monkeypatch.setitem(sys.modules, "release_tag", types.SimpleNamespace(tag=lambda root, version, sha: f"tag v{version} at {sha}"))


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
```
**Steps:** 1 append the tests, 2 run: FAIL (both new tests: the fake gives no SHA without `-R o/r`, so the output says `tag v1.5.8 skipped: no merge commit`), 3 in `backlog_ship._merge` change the line `sha = _run(["gh", "pr", "view", str(n), "--json", "mergeCommit", "-q", ".mergeCommit.oid"], root)[1].strip()  # O(1)` to `sha = _run(["gh", "pr", "view", str(n), "-R", ctx["repo"], "--json", "mergeCommit", "-q", ".mergeCommit.oid"], root)[1].strip()  # O(1)`, 4 run: PASS
**Notes:** also run tests/scripts/test_backlog_ship.py and tests/scripts/test_backlog_ship_from_main.py: their `gh pr view 201` replies are prefixes and still match with `-R` after the number. Change nothing else in backlog_ship.py.

## Review Focus

Package scripts (CLI): categories args, contract. Cases are named in T1's Review Focus.

## Running-app checks

None: a CLI argument; no UI, widget, extension or browser target.

## Self-review

Coverage: #1342's expected behaviour (every gh call in backlog ship names the repository) and its suggested regression test map to T1. No placeholders. One task, no seams. Limits: one task under the size band.
