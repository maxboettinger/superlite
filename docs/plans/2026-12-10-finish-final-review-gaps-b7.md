# B7: finish and final-review gaps (#1775, #1794, #1865)

**Goal:** `sl finish` stops counting outdated run_tests failures as open (#1775) and names an inline build's owed final review (#1794); the inline compaction block sees a final reviewer's verdict from a remote fleet worker or from `final-reviews.jsonl` (#1865).
**Architecture:** finish.open_incidents adds pt_review.outdated_incidents after its stale filter. compact_text splits the closing-review part of inline_lines into a public review_lines(sd) that reads metrics.jsonl, remote/*/metrics.jsonl and branch-matched final-reviews.jsonl; finish's inline branch prints those lines when the review is not approved.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** .superlite/spec-b7.md
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Batch files: skills/subagent-driven-development/scripts/finish.py, skills/subagent-driven-development/scripts/compact_text.py, docs/hooks.md (append-only: add lines at its end; never reorder, rewrite or delete existing lines), new test files. Also edited (no started batch holds it): docs/tools.md.
- Never edit incident.py, pt_review.py, run_tests.py, state.py, report.py, hooks/session-start, hooks/final-review-check, hooks/hooks.json, docs/fleet.md or docs/testing.md.
- Exact lines (compact_text's existing texts stay byte-identical): `final review: approved at <YYYY-MM-DD HH:MM UTC>`; `final review: owed, no superlite:final-reviewer approved since <YYYY-MM-DD HH:MM UTC>`; `final review: owed, the superlite:final-reviewer at <time> requested changes`; finish prints each compact_text `next: X` line as `- X`.
- Verify with `<abs sl> run_tests --fast <files> --task Tn --plan .superlite --background`, then its `wait:` line in the foreground.
- Standing note from main: Run the unit layer through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`, once per batch. While editing, run only the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. Other projects' test runs share this machine. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a full run whose tree a green test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to the worktree's .superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

Ruling: open_incidents calls outdated_incidents with changed=None, as `incident resolve` does (incident.py:154), so finish and resolve agree; the packet's base-aware check of changed imported modules needs a base finish does not have (lead's ruling).
Ruling: a final-reviews.jsonl line counts only when its `branch` equals the checkout's branch, the rule hooks/final-review-check applies; a line with no branch does not count (lead's ruling).
Ruling: finish reuses compact_text's verdict reader and its flow-start bound (the issue's "no reviewer stop follows inline-flow.json or worktree.json"), not the Stop hook's 5-file, 150-line threshold; the owed line's next step already says a trivial change may skip the review (lead's ruling).
Ruling: finish only warns about an owed review and keeps exit 0, like `red runs: N missing` (finish.py:1108); approved, the small flow and a folder with no inline marker print nothing, so their output is unchanged (lead's ruling).
Ruling: hooks/final-review-check and hooks/hooks.json stay unchanged: Max ruled that the owed review is named in sl finish (Max's decision).
LAYERS: unit, headless, tui, evals

## Main diagram

```mermaid
flowchart LR
  Inc["incidents.jsonl"] --> OI["finish.open_incidents"]
  OD["pt_review.outdated_incidents"] --> OI
  OI --> Sum["finish summary and build report"]
  M["metrics.jsonl"] --> LR["compact_text._last_review"]
  RM["remote/*/metrics.jsonl"] --> LR
  FR["final-reviews.jsonl, branch matched"] --> LR
  LR --> RL["compact_text.review_lines"]
  RL --> IL["compact_text.inline_lines: compaction block"]
  RL --> IR["finish.inline_review"]
  IR --> Sum
```

## File structure

- skills/subagent-driven-development/scripts/finish.py: open_incidents drops outdated failures (T1); inline_review and its summary lines (T3).
- tests/scripts/test_finish_outdated_1775.py: open_incidents on outdated and current failures.
- skills/subagent-driven-development/scripts/compact_text.py: review_lines, _last_review reads remote mirrors and branch-matched kept verdicts.
- tests/scripts/test_compact_remote_review_1865.py: the verdict sources and review_lines.
- tests/scripts/test_finish_final_review_1794.py: finish on an inline git fixture.
- docs/tools.md: the finish row names both finish changes; docs/hooks.md: one appended line on the compaction block's verdict sources.

## Task graph

```mermaid
flowchart LR
  T1[finish drops outdated failures]
  T2[compact review lines read remote verdicts]
  T3[finish names owed final review]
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
  T2 compact review lines read remote verd :t2, 0, 105s
  T3 finish names owed final review :t3, 105, 104s
  section lane 2
  T1 finish drops outdated failures :t1, 0, 100s
```

critical path: T2 → T3 (3.5 min) · peak width 2 · predicted build 3.5 min · predicted total ≈ 10.1 min

## finish incidents

**Probe entry:** none (tests call finish.open_incidents on a log in tmp_path)

### T1 finish drops outdated failures · Complexity 2 (O-1) · Est. context 30k
**Owns:** tests/scripts/test_finish_outdated_1775.py
**Also-touches:** skills/subagent-driven-development/scripts/finish.py
**Components:** 1
**LOC owned:** 80
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2 min (1 component, about 80 LOC, fast tests)
**Covers:** 1
**Consumes:** pt_review.outdated_incidents(root: Path, entries: list[dict[str, Any]], changed: set[str] | None) -> list[tuple[dict[str, Any], str]] (existing) · finish.open_incidents(path: str | Path, summary: dict[str, Any] | list[dict[str, Any]] | None = None, ledger: str | Path | None = None) -> list[dict[str, Any]] (existing)
**Produces:** none (open_incidents leaves out a run_tests failure whose test file changed after it was logged)
**Review Focus:** state, file: `test_outdated_failure_not_open` (git repo in tmp_path, tests/test_a.py on disk, log `.superlite/incidents.jsonl` with one entry {"file": "tests/test_a.py", "line": 5, "kind": "test-failure", "resolution": "open", "context": "test_x failed", "agent": "run_tests", "epoch": T} where T = time.time() - 100, test file mtime set to T + 50 by os.utime: open_incidents(log) == []); `test_unchanged_failure_stays_open` (mtime T - 50: the entry stays, len == 1); `test_other_agent_stays_open` (agent "T1", mtime T + 50: stays); `test_outside_git_uses_log_grandparent` (no git repo, same layout: [] ); `test_filter_error_keeps_entries` (monkeypatch pt_review.outdated_incidents to raise RuntimeError: the entry stays); the cases of tests/scripts/test_finish_open_incidents.py still pass.
**Steps:** 1 write the test file (helpers `entry` and `write_log` may be imported from test_finish_open_incidents), 2 run it: the outdated cases FAIL, 3 in open_incidents, after the stale filter (finish.py:207) and before `pt.open_entries`, drop the entries `pt.outdated_incidents(top or Path(path).resolve().parent.parent, entries, None)` returns (compare by `id()`), inside try/except Exception that keeps the entries, 4 extend the module docstring's "Open means" sentence with "a run_tests test-failure whose test file changed after it was logged (as `sl incident resolve` rules, #1775)", 5 run it plus tests/scripts/test_finish_open_incidents.py, tests/scripts/test_finish_593.py and tests/scripts/test_incident_resolve_1506.py: PASS, 6 report DONE.
**Notes:** finish.py is owned by T3, which waits for this task; T1 changes only open_incidents and the docstring.

## compaction block

**Probe entry:** none (tests call compact_text.review_lines and inline_lines on state folders in tmp_path)

### T2 compact review lines read remote verdicts · Complexity 3 (O-1) · Est. context 34k
**Owns:** skills/subagent-driven-development/scripts/compact_text.py, tests/scripts/test_compact_remote_review_1865.py, docs/hooks.md
**Components:** 1
**LOC owned:** 120
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (1 component, about 120 LOC, fast tests)
**Covers:** 2
**Consumes:** compact_text.inline_lines(sd: Path) -> list[str] (existing) · compact_text._branch(w: Path) -> str (existing)
**Produces:** compact_text.review_lines(sd: Path) -> list[str]: the closing-review lines of sd's inline build, [] when sd marks none
  e.g. review_lines(sd) for a folder with neither inline-flow.json nor worktree.json -> []
  e.g. review_lines(sd) with inline-flow.json {"flow": "tdd", "at": 1765170000} and sd/remote/W3/metrics.jsonl holding {"ev": "stop", "t": 1765170060000, "type": "fleet:superlite:final-reviewer", "last": "Verdict: APPROVED"} -> ["final review: approved at 2025-12-08 05:01 UTC"]
  e.g. review_lines(sd) with inline-flow.json {"flow": "tdd", "at": 1765170000} and no stop -> ["final review: owed, no superlite:final-reviewer approved since 2025-12-08 05:00 UTC", "next: before a commit to the default branch, a push or a ship: save the design as .superlite/design.md, run sl plan_tools packet --inline --spec .superlite/design.md --base <start-sha>, then a fresh superlite:final-reviewer (a trivial change: say so and skip it)"]
  e.g. review_lines(sd) with inline-flow.json {"flow": "small", "at": 1765170000} -> ["review: small flow: one superlite:package-reviewer on the diff closes it; a build that grew into a feature owes a fresh superlite:final-reviewer instead"]
**Review Focus:** state, file: helpers AT, `_wt`, `_sd`, `_stop`, `_utc` imported from tests/scripts/test_compact_inline_1573.py; `test_remote_mirror_approves` (second e.g.: review_lines and inline_lines' last line both say approved); `test_kept_verdict_on_branch_approves` (`_wt` gives branch superlite/foo; sd/final-reviews.jsonl holds that stop plus "branch": "superlite/foo": approved); `test_kept_verdict_other_branch_owed` ("branch": "other": owed line); `test_kept_verdict_without_branch_owed` (no branch key: owed); `test_remote_stop_before_start_owed` (remote stop at AT - 60: owed); `test_worktree_remote_mirror_approves` (stop in w2/.superlite/remote/W3/metrics.jsonl: approved); `test_changes_requested_from_remote` (last "Verdict: CHANGES_REQUESTED": `final review: owed, the superlite:final-reviewer at <_utc(AT + 60)> requested changes`); `test_review_lines_examples` (the first, third and fourth e.g.); `test_inline_lines_ends_with_review_lines` (inline_lines(sd)[-len(review_lines(sd)):] == review_lines(sd)); the cases of tests/scripts/test_compact_inline_1573.py still pass unchanged.
**Steps:** 1 write the test file, 2 run it: FAIL, 3 give `_last_review` a `kept: list[Path]` and `branch: str` pair (a line from a kept file counts only when its `branch` is a non-empty str equal to `branch`), 4 move the part of inline_lines after its state lines into review_lines(sd) (shared setup in one private helper, no file read twice per call), reading per folder `metrics.jsonl`, `sorted(d.glob("remote/*/metrics.jsonl"))` and kept `final-reviews.jsonl`; the branch is `_branch(w)` when the build has a worktree, else `_branch(sd.parent)`; inline_lines returns its state lines plus review_lines' lines, 5 run it plus tests/scripts/test_compact_inline_1573.py and tests/scripts/test_compact_text*.py: PASS, 6 append one line at the end of docs/hooks.md: "- `session-start` inline block (#1865): the final review state reads `metrics.jsonl`, each remote fleet worker's mirror `remote/<worker>/metrics.jsonl` and `final-reviews.jsonl` (a kept line counts only for the branch it names) in the build's state folders, as `final-review-check` does; `sl finish` prints the same lines for an inline run whose final review is not approved (#1794).", 7 add review_lines to `__all__`, 8 report DONE.

## finish review

**Probe entry:** none (tests run finish.main on a git fixture)

### T3 finish names owed final review · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/finish.py, tests/scripts/test_finish_final_review_1794.py, docs/tools.md
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (1 component, about 110 LOC, fast tests)
**Covers:** 3, 4
**Consumes:** compact_text.review_lines(sd: Path) -> list[str] (T2)
**Produces:** finish.inline_review(sd: str | Path) -> list[str]: review_lines' lines when the review is not approved, each `next: X` as `- X`; [] when approved, small flow, no inline marker or any error
**Review Focus:** state: fixture `repo(tmp_path, "feat")` plus `commit(top, "b.txt", "fix a")` from tests/scripts/test_finish_plan_folder_668.py (its autouse `quiet` fixture imported too), `run_finish(capsys, monkeypatch, top, "--plan", str(sd))`, at = int(time.time()) - 60 written as sd/inline-flow.json {"flow": "tdd", "at": at}; `test_owed_review_named` (no stop: the output holds `final review: owed, no superlite:final-reviewer approved since <utc(at)>` and the next line starts `- before a commit to the default branch, a push or a ship: `; no line starts `next: before`); `test_approved_prints_nothing` (sd/metrics.jsonl stop type superlite:final-reviewer at at + 30 s, last "Verdict: APPROVED": no line starts `final review:`); `test_remote_approval_counts` (the same stop as type fleet:superlite:final-reviewer in sd/remote/W3/metrics.jsonl: no `final review:` line); `test_changes_requested_named` (last "Verdict: CHANGES_REQUESTED": a line `final review: owed, the superlite:final-reviewer at <utc(at + 30)> requested changes`, then `- fix its findings, then run a fresh superlite:final-reviewer before a commit to the default branch, a push or a ship`); `test_small_flow_silent` (flow "small": no `final review:` and no `review: small flow` line); `test_no_marker_silent` (no inline-flow.json: no `final review:` line); `test_plan_run_unchanged` (progress.md "- commit T1 abcdef1234 x\n": no `final review:` line); `test_inline_review_error_returns_empty` (monkeypatch compact_text.review_lines to raise RuntimeError: inline_review(sd) == [] and finish exits 0).
**Steps:** 1 write the test file, 2 run it: FAIL, 3 add inline_review beside inline_commits (lazy `import compact_text`; not approved means the lines are non-empty and the first starts `final review:` but not `final review: approved`), 4 in summary's inline branch (the `plan == "" or orchestrator.plan_file(run_sd) is None` block) compute `inline_rev = inline_review(run_sd)` and append its lines right after `out += review_lines(...)`, 5 run it plus tests/scripts/test_finish*.py: PASS, 6 docs/tools.md: in the finish row, after "open incidents" (line 96) add " (a run_tests test-failure whose test file changed after it was logged is not open, as `sl incident resolve` rules, #1775)"; in the inline sentence (line 154) after "since the base (#1793)" add ", and, while its final review is not approved, the compaction block's `final review:` line with each `next:` line as a `- ` line (warn only, exit 0, #1794)", 7 report DONE.

## Review Focus

- T1: only run_tests test-failures with a test file are dropped; a filter error never fails finish; report.py's count follows open_incidents.
- T2: the existing compaction texts and the flow-start bound are unchanged; a kept line of another branch never approves.
- T3: plan runs, approved and small-flow inline runs print exactly what they printed before; finish's last line stays `next: sl orchestrator end`.

## Self-review

Spec 1 maps to T1, 2 to T2, 3 and 4 to T3 (T2 appends the docs/hooks.md line); T3 waits for T1 (same file) and T2 (its tests run review_lines); T1 and T2 share no file.
