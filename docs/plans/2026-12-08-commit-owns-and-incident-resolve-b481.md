# B481: commit_task keeps to Owns, incident resolve agrees with the packet (#1505, #1506)

**Goal:** commit_task never commits a test file outside the task's Owns that no `--also`, `--claim`, ledger ruling or Also-touches names (#1505); `incident resolve`, the review packet and finish agree on which incidents are open, and resolving a spot closes every kind at it (#1506).
**Architecture:** T1 drops the #21 shared-test join in commit_task.commit_one and cuts the holds that only guarded it. T2 makes a resolve record never stale in pt_review and gives incident.py the packet's open rule through one new pt_review function. T3 updates docs/tools.md and its pins after both.
**Tech stack:** Python 3 stdlib; pytest via `sl run_tests`.
**Spec:** .superlite/spec-b481.md
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/commit_task.py, skills/subagent-driven-development/scripts/incident.py, skills/subagent-driven-development/scripts/pt_review.py, docs/tools.md (no started batch holds it), and the test files the tasks own. Never edit run_tests.py, findings.py, finish.py, plan_tools.py, fleet_io.py or any agents/*.md file.
- Note text for #1505, exactly: `left uncommitted (a test outside {tid}'s Owns; if {tid} changed it: commit_task {tid} --also {shlex.quote(f)} --ruling TEXT): {f}`, printed through note_once (once per call).
- Standing note from main (binding): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b481-commit-owns-and-incident-resolve/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

Ruling: commit_task drops the #21 shared-test join instead of gating it on fleet evidence, since the issue expects files outside Owns to stay out unless `--also` or `--claim` names them, findings route already gives fixers `--claim` lines for files outside Tn's Owns, and agents/fixer-*.md already tell fixers commit_task stages only Owns plus tests/regression/ (lead's ruling).
Ruling: the unowned test is left with a note, never blocked and logged as no incident, since it is a concurrent worker's or the task's own edit that stays in the tree for its owner or an `--also` call (lead's ruling).
Ruling: `sent_before` and the shared-test holds (`edited by busy`, `changed while busy` notes) are cut: their only caller was the shared-test branch (grep over skills, hooks, agents, commands, docs, tests and .pi); busy_briefs, busy_editors, report_files and brief_names stay (run_tests.py and the reviewer hold call them) (lead's ruling).
Ruling: `resolve --file/--line` closes the whole location, every kind at it, and `--kind` together with `--file/--line` stays exit 2 (B80): the packet and finish key incidents by location, not by kind, and the issue accepts either form (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  CT["commit_task.commit_one"] -->|"test outside Owns"| N["left uncommitted note"]
  IR["incident resolve"] --> OE["pt_review.open_entries"]
  PK["packet section 1"] --> ST["pt_review.stale_in_run: a ruling is never stale"]
  OE --> ST
  FI["finish.open_incidents"] --> ST
```

## File structure

- skills/subagent-driven-development/scripts/commit_task.py: commit_one leaves an unowned test out with the note; docstring.
- skills/subagent-driven-development/scripts/pt_review.py: stale_in_run and stale_test_failure skip rulings; new open_entries.
- skills/subagent-driven-development/scripts/incident.py: resolve reads the packet's view (normalized paths, stale drop, open_entries).
- docs/tools.md: commit_task rows, incident row.
- tests/scripts/test_commit_owns_1505.py, tests/scripts/test_incident_resolve_1506.py: new tests; other owned test files: changed pins.

## Task graph

```mermaid
flowchart LR
  T1[commit_task keeps to Owns]
  T2[incident resolve agrees]
  T3[docs rows]
  %% taskgraph
  T1 --> T3
  T2 --> T3
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 incident resolve agrees with the pack :t2, 0, 546s
  T3 docs rows :t3, 546, 475s
  section lane 2
  T1 commit_task keeps to Owns :t1, 0, 503s
```

critical path: T2 → T3 (17.0 min) · peak width 2 · predicted build 17.0 min · predicted total ≈ 35.2 min

## commit_task

**Probe entry:** none (git fixture tests)

### T1 commit_task keeps to Owns · Complexity 3 (O-1) · Est. context 60k
**Owns:** skills/subagent-driven-development/scripts/commit_task.py, tests/scripts/test_commit_owns_1505.py, tests/scripts/test_commit_shared_test.py, tests/scripts/test_commit_scope_batch.py, tests/scripts/test_finish_closeout.py, tests/scripts/test_commit_reviewer_hold_1097.py, tests/scripts/test_commit_task_b94.py
**Components:** 1
**LOC owned:** 140
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (1 component, about 140 LOC, fast tests)
**Covers:** 1
**Consumes:** shared_test(path: str, code: str) -> bool (existing) · note_once(a, text) (existing) · changed_vs_parent(files) -> list[str] (existing)
**Produces:** none (commit_task behaviour and stderr note)
**Review Focus:** boundaries: `test_unowned_test_left_uncommitted`, `test_docs_task_leaves_fixer_tests`, `test_also_commits_unowned_test`, `test_claim_commits_unowned_test`, `test_only_unowned_test_changed_fails_nothing_to_commit`, `test_note_once_per_call`
**Test code (verbatim):** tests/scripts/test_commit_owns_1505.py, written first, git fixtures like tests/scripts/test_commit_shared_test.py (plan T1 owns src/a.py, tracked tests/test_shared.py): (1) `test_unowned_test_left_uncommitted`: change src/a.py and tests/test_shared.py, `commit_task T1 --plan plan.md` exits 0, the new checkpoint (stdout sha) holds src/a.py's new text and tests/test_shared.py's old text, stderr holds the exact note for tests/test_shared.py, no `shared-test` anywhere, no `shared test adjusted` incident, and `git status --porcelain` still lists tests/test_shared.py; (2) `test_docs_task_leaves_fixer_tests`: the issue's case, plan I4 owns docs/page.md only, fleet.json has a busy fixer worker W2 and SUPERLITE_FLEET_WORKER names I4's worker W1 sent before both tests changed; change docs/page.md and two tracked tests; `commit_task I4` commits docs/page.md only and prints one note per test; (3) `test_also_commits_unowned_test`: `--also tests/test_shared.py --ruling "T1 updates the pin"` commits it; (4) `test_claim_commits_unowned_test`: `commit_task T1 --claim tests/test_shared.py --ruling R` then `commit_task T1` commits it; (5) `test_only_unowned_test_changed_fails_nothing_to_commit`: only tests/test_shared.py changed, exit 1, stdout `T1 FAILED: nothing to commit`, the note printed; (6) `test_note_once_per_call`: `commit_task T1 T2` (both own src files, both changed) prints the note for tests/test_shared.py once.
**Steps:** 1 failing tests, 2 run: FAIL, 3 change commit_one, 4 run: PASS, 5 rewrite the pins that expect the join or its holds
**Notes:** in commit_one the `elif tid != "T0" and shared_test(f, code)` branch sends f to a new list for every task, T0 included; after the loop, the note prints for each such file that `changed_vs_parent` keeps. Delete the cand/shared block (busy_held for shared tests, the `edited by busy` and `changed while busy` notes), the `shared-test {f}` print, the `shared test adjusted` incident and `sent_before` (no other caller). Keep busy_held for the reviewer hold (#1097) and drop its `shared = ...` line. Rewrite docstring items (7) to (9) and the shared-test sentences to the new rule. Pins: tests that assert the join, `shared-test`, the two busy notes or a shared test inside a checkpoint change to the note or go when another test already holds the assertion; name each deleted test in your report.

## incident

**Probe entry:** none (log fixture tests)

### T2 incident resolve agrees with the packet · Complexity 4 (O-1) · Est. context 70k
**Owns:** skills/subagent-driven-development/scripts/incident.py, skills/subagent-driven-development/scripts/pt_review.py, tests/scripts/test_incident_resolve_1506.py, tests/scripts/test_incident_bulk_resolve_416.py, tests/scripts/test_incident_resolve.py
**Components:** 2
**LOC owned:** 150
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3.5 min (2 components, about 150 LOC, fast tests)
**Covers:** 2
**Consumes:** pt_review.read_incidents(log: Path, root: Path) -> list[dict] (existing) · pt_review.superseded(entries) -> set (existing) · pt_review.is_ruling(entry) -> bool (existing) · pt_review.run_summaries(path: Path) -> list[dict] (existing) · pt_review.norm_summary(summary, root) -> dict (existing) · pt_review.norm_path(root, file) -> str (existing)
**Produces:** pt_review.open_entries(entries: list[dict], runs: list[dict]) -> list[dict]
**Review Focus:** state: `test_ruling_survives_a_later_green_run`, `test_resolve_by_spot_closes_exception_in_packet`, `test_kind_exception_under_a_stale_failure`, `test_resolve_matches_absolute_spelling`, `test_packet_incident_and_finish_agree`
**Test code (verbatim):** tests/scripts/test_incident_resolve_1506.py, written first; fixture: a git repo in tmp_path with .superlite/incidents.jsonl holding E1 `{"file": "tests/test_a.py", "line": 5, "agent": "pt_review", "kind": "exception", "resolution": "open"}` then E2 `{"file": "tests/test_a.py", "line": 5, "agent": "run_tests", "kind": "test-failure", "context": "tests/test_a.py::test_x failed", "resolution": "open"}`, and .superlite/test-summary.json a run started after the last log entry with `files: {"tests/test_a.py": [1, 0]}`, `failures: []`. (1) `test_ruling_survives_a_later_green_run`: for a record `incident resolve --file tests/test_a.py --line 5 --ruling R` wrote, `pt_review.stale_in_run(record, runs)` is False and `stale_test_failure(record, summary)` is False; (2) `test_resolve_by_spot_closes_exception_in_packet`: resolve, then write the green summary started after the record: `finish.open_incidents(log, summary)` holds nothing at tests/test_a.py:5, `pt_review.open_entries` holds nothing, and `incident resolve --kind exception --reason R` exits 2 with `no open incident of kind exception`; (3) `test_kind_exception_under_a_stale_failure`: no resolve; `incident resolve --kind exception --reason R` exits 0, prints `closed 1 of kind exception`, and open_entries is empty afterwards; (4) `test_resolve_matches_absolute_spelling`: E1 logged with the absolute path of tests/test_a.py, `--file tests/test_a.py --line 5` exits 0 and open_entries is empty; (5) `test_packet_incident_and_finish_agree`: for the fixture before and after each resolve, the locations of open_entries equal those of finish.open_incidents.
**Steps:** 1 failing tests, 2 run: FAIL, 3 pt_review, 4 incident.py, 5 run: PASS, 6 pins
**Notes:** stale_in_run and stale_test_failure return False first for `is_ruling(entry)`. open_entries drops entries stale_in_run marks, then returns those with kind not `verified`, resolution in (None, "open", "unresolved") and location not in superseded(kept), as finish.open_incidents does. incident.py: root is the git top of the log's folder (`git -C <dir> rev-parse --show-toplevel`; none: the log folder's parent), runs are `norm_summary`'d `run_summaries(<log folder>/test-summary.json)`; resolve --file matches `norm_path(root, F)` against read_incidents keys, writes the newest matching entry's logged spelling and kind as today; `--kind` matches K, its tool alias or `unknown` on any open entry, one ruling per location; the no-match and no-incident lists name open_entries locations. Keep `--kind` with `--file/--line` exit 2 and its message. An unreadable summary means no runs.

## docs

**Probe entry:** none (text)

### T3 docs rows · Complexity 1 (O-1) · Est. context 35k
**Owns:** docs/tools.md, tests/scripts/test_docs_b95_tools.py, tests/scripts/test_docs_b161_tools.py
**Components:** 1
**LOC owned:** 30
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 1.5 min (1 component, about 30 LOC, fast tests)
**Covers:** 3
**Consumes:** none
**Produces:** none (doc text)
**Review Focus:** boundaries: the pins in `test_docs_b95_tools.py` and `test_docs_b161_tools.py` match the new rows; docs/tools.md keeps no text of the retired shared-test rule (`a modified, tracked test under `tests/` that no task owns joins the task`, `shared-test`, `changed while busy`), while the `docs.md` join sentence stays
**Test code (verbatim):** extend tests/scripts/test_docs_b95_tools.py with `test_tools_commit_task_unowned_test_note_1505` (the commit_task row holds the exact note text from Global constraints and no `joins the task (logged)`) and `test_tools_incident_resolve_location_1506` (the incident row says resolve closes every kind at the location and `--kind` matches any open entry, stale test failures left out)
**Steps:** 1 failing tests, 2 run: FAIL, 3 edit the three rows (commit_task row, the reviewer-hold sentence `a shared test that a busy non-implementer worker's brief names is held out`, the #667 paragraph's shared-test clause; incident row), 4 run: PASS
**Notes:** read T1's and T2's committed diffs first (their package reviews changed them too) and describe what they built. tests/scripts/test_docs_b161_tools.py pins the #667 `changed while busy W3 (T6)` sentence: drop that one assertion and keep the other B161 ones. Run both docs test files.

## Review Focus

- commit_task never stages a file outside the task's owned set unless `--also`, `--claim`, a ledger ruling or Also-touches names it; the reviewer hold (#1097) and the running-sibling hold (#399) still work.
- After `incident resolve --file/--line`, no later run brings back an older incident at that spot in the packet, finish or `resolve --kind`.

## Self-review

Spec sections 1, 2 and 3 map to T1, T2 and T3; T1 and T2 share no file; T3 waits for both because it describes their output.
