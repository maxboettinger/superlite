# B524: final-review-check reads a remote fleet reviewer's verdict, also after `orchestrator end` (#1559)

**Goal:** the Stop hook `hooks/final-review-check` stops reporting "no final review" when (1) the final reviewer was a remote fleet worker, whose stop record lands in the local mirror `<sd>/remote/<wid>/metrics.jsonl`, not in `<sd>/metrics.jsonl`, and (2) `sl orchestrator end` has already moved `<sd>/metrics.jsonl` into the run archive.
**Architecture:** the hook scans three files for a qualifying final-reviewer stop: `<sd>/metrics.jsonl`, the new `<sd>/final-reviews.jsonl`, and every `<sd>/remote/*/metrics.jsonl` (a bash glob, no new process). `orchestrator end` calls the new `run_archive.keep_final_reviews(sd)` before it moves the logs: it appends each qualifying stop line of `<sd>/metrics.jsonl` and `<sd>/remote/*/metrics.jsonl` to `<sd>/final-reviews.jsonl`, which `end` never moves.
**Tech stack:** Bash 3.2+ (macOS /bin/bash) and Bash 5 for the hook; Python 3.10+ stdlib; pytest through `sl run_tests`.
**Spec:** issue #1559; the Design section of this file.
**Detail:** tests
**Wave0:** none
**Coverage:** off
**Edges:** hard
**Max chars:** 28000

## Global constraints

- Files this batch may touch: hooks/final-review-check, skills/subagent-driven-development/scripts/run_archive.py, skills/subagent-driven-development/scripts/orchestrator.py, docs/hooks.md, and the new test files the tasks own. Never edit fleet.py, fleet_lead.py, fleet_roles.py, backlog_ship.py or config/run-configs.json (other batches hold them).
- Kept file: `<sd>/final-reviews.jsonl`, constant `run_archive.FINAL_REVIEWS = "final-reviews.jsonl"`; at most `run_archive.KEEP_REVIEWS = 100` lines, the newest kept.
- A qualifying line (hook and `keep_final_reviews` alike): a JSON object with `ev` == `stop` and `type` == `superlite:final-reviewer`, or `type` == `fleet:superlite:final-reviewer` whose `last` holds `Verdict:`. The hook keeps its current text match (compact `"k":"v"` and spaced `"k": "v"` forms both; `json.dumps` writes the spaced one) and its `t` (epoch ms) newer than the merge-base commit test.
- The hook: Bash builtins only on the new path, no new process (B490 cut its git spawns to 0 on the common path; tests/scripts/test_final_review_check_spawns_1531.py must stay green); no `mapfile`, no `shopt -s globstar`; fails open (a missing or unreadable file is no record).
- Every new or changed line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment its neighbours carry.
- Existing tests stay green; an existing test file changes only when the task Owns it. Run `sl` as an executable; verify with `sl run_tests --fast <own test files> --task Tn`. No version edits.
- Standing note from main (follow it): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b524-remote-final-verdict-recorded/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

## Design

Today the hook reads only `<sd>/metrics.jsonl` (hooks/final-review-check:120-134). A remote fleet worker's Stop hook (`hooks/capture-worker-stop`) writes its stop line on the remote host; `fleet_remote.sync` (fleet_remote.py:178-222) mirrors it into `<sd>/remote/<wid>/metrics.jsonl` with `type`, `ev`, `t` and `last` intact, and `fleet wait` syncs before it reads a remote worker's stop (fleet_io.py:1708-1734). Only the launch line (fleet.py `_launch_line`, written locally) reaches `<sd>/metrics.jsonl`. `sl orchestrator end` moves `metrics.jsonl` into `<main checkout>/.superlite/runs/<id>/` (orchestrator.py `RUN_FILES`) and leaves `remote/` and `final-review-warned` in place.

Fix: the hook also reads the mirror and a small kept file that `end` fills before it moves the logs.

Ruling: the remote verdict's local record is the existing mirror `<sd>/remote/<wid>/metrics.jsonl`; `fleet_remote.sync` does not also append to `<sd>/metrics.jsonl` (because `metrics.agent_records` (metrics.py:299-300) already merges both files, so a copy would count each remote stop twice in reports and costs).
Ruling: `end` copies the qualifying lines into `<sd>/final-reviews.jsonl` instead of leaving a pointer to the archive (because a pointer names only the last ended run, so a branch with two runs, the reviewed one first, would block again; the copy also survives an archive on another volume or a later prune, and the hook reads one small file instead of searching about 300 archive folders).
Ruling: the kept file holds at most 100 lines, deduplicated by (`agent_id`, `t`, `type`), newest by `t` kept (because the main checkout ends a run per batch; 100 final reviews cover weeks of runs, and the hook only needs one line newer than the branch's merge-base).
Ruling: docs/tools.md stays unchanged (because the running batch B535's plan owns it); docs/hooks.md's `final-review-check` entry names the kept file and that `sl orchestrator end` fills it.
Ruling: plan pass (astra, sol) findings taken as follow-up tasks T3-T5, since T1 and T2 were dispatched: kept lines carry the branch `end` or `fleet wait` saw, and the hook counts a kept line only on that branch (a kept verdict outlives the run, so a second branch in the same checkout with an older merge-base would pass on the first branch's review); the hook requires `ev` stop for both reviewer types and `Verdict:` after the `last` key, as `keep_final_reviews` does (docs/hooks.md already says "stop"); malformed objects are skipped by type; the kept file is written under `jsonfile.locked`; the end test pins the leftovers order and a failed write.
Ruling: `fleet wait` records each final reviewer's collected verdict (APPROVED or CHANGES_REQUESTED) in `final-reviews.jsonl` (T5), so a verdict collected from a transcript or the screen with no stop record (fleet_io.py:1856-1887) is still recorded locally (#1559's "the collected remote verdict is recorded locally"); fleet_io.py is held by no started batch.
Ruling: plan pass finding "the kept file is lost after `state.unbind`" is dismissed: the hook reads its branch from the launch checkout, and a state folder bound from another checkout belongs to another branch (git keeps one branch per worktree), so its verdict never applied to the launch checkout's branch.
Ruling: `keep_final_reviews` runs first in `end`, before the leftovers move (because a metrics.jsonl older than the run start goes to `leftovers/`; the merge-base time test still rejects an old stop).

## Main diagram

```mermaid
flowchart LR
  RW["remote worker Stop hook"] -->|"stop line on the host"| RM[("host sd/metrics.jsonl")]
  RM -->|"fleet_remote.sync"| MIR[("sd/remote/wid/metrics.jsonl")]
  LW["local reviewer stop"] --> MET[("sd/metrics.jsonl")]
  END["orchestrator end"] -->|"keep_final_reviews"| KEPT[("sd/final-reviews.jsonl")]
  MET --> END
  MIR --> END
  END -->|"moves metrics.jsonl"| ARC[("main/.superlite/runs/id")]
  HOOK["final-review-check"] --> MET
  HOOK --> KEPT
  HOOK --> MIR
```

## File structure

- hooks/final-review-check: scans metrics.jsonl, final-reviews.jsonl and remote/*/metrics.jsonl for a verdict; header comment lines 2-7 say so.
- tests/scripts/test_final_review_remote_1559.py (new): hook tests on hand-written files.
- docs/hooks.md: the `final-review-check` entry names the three files.
- skills/subagent-driven-development/scripts/run_archive.py: `FINAL_REVIEWS`, `KEEP_REVIEWS`, `keep_final_reviews(sd)`; the API docstring lists them.
- skills/subagent-driven-development/scripts/orchestrator.py: `end` calls `run_archive.keep_final_reviews(sd)` first.
- tests/scripts/test_run_archive_final_reviews_1559.py (new): unit tests of `keep_final_reviews` plus the end-to-end test (end, then the hook).

## Task graph

```mermaid
flowchart LR
  T1[hook reads mirror and kept file]
  T2[end keeps final-reviewer stops]
  T3[kept lines carry the branch]
  T4[hook matches kept branch and stop rule]
  T5[fleet wait keeps a collected verdict]
  %% taskgraph
  T1 --> T2
  T2 --> T3
  T3 --> T4
  T3 --> T5
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 final-review-check reads the remote m :t1, 0, 315s
  T2 orchestrator end keeps final-reviewer :t2, 315, 365s
  T3 kept final-reviewer lines carry the b :t3, 680, 362s
  T4 final-review-check matches kept lines :t4, 1042, 307s
  section lane 2
  T5 fleet wait keeps a collected final-re :t5, 1042, 302s
```

critical path: T1 → T2 → T3 → T4 (22.5 min) · peak width 2 · predicted build 22.5 min · predicted total ≈ 37.6 min

## Section: hook

### T1 final-review-check reads the remote mirror and the kept file · Complexity 3 (O-1) · Est. context 34k
**Owns:** hooks/final-review-check, tests/scripts/test_final_review_remote_1559.py, docs/hooks.md
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** none (reads files; the line shape is in Global constraints)
**Produces:** none (shell hook; reads `<sd>/final-reviews.jsonl` and `<sd>/remote/*/metrics.jsonl`)
**Review Focus:** `test_remote_mirror_stop_with_verdict_is_silent`; `test_remote_mirror_stop_without_verdict_blocks`; `test_kept_file_counts_without_metrics`; `test_old_stop_in_every_file_blocks`
**Test code:** tests/scripts/test_final_review_remote_1559.py drives the hook as tests/scripts/test_final_review_check.py does (copy its `git`, `commit_files`, `repo`, `run` and `big` helpers; `big(repo)` makes the branch sizeable). `NEW = int(time.time() * 1000) + 5000`, `OLD = int((time.time() - 3600) * 1000)`. Lines are written with `json.dumps` (spaced form) unless named compact. A block is `json.loads(stdout)["decision"] == "block"`; silent is `stdout == ""` and no `feat` line in `.superlite/final-review-warned`.
- `test_remote_mirror_stop_with_verdict_is_silent`: `.superlite/metrics.jsonl` holds only `{"ev": "launch", "t": OLD, "agent_id": "W5", "type": "fleet:superlite:final-reviewer"}`; `.superlite/remote/W5/metrics.jsonl` holds `{"ev": "stop", "t": NEW, "agent_id": "W5", "type": "fleet:superlite:final-reviewer", "last": "Verdict: APPROVED, 0 findings"}`: silent.
- `test_remote_mirror_compact_form_is_silent`: the same stop written compact (`separators=(",", ":")`) under `remote/W2/`: silent.
- `test_remote_mirror_stop_without_verdict_blocks`: the mirror line's `last` is `still working`: block.
- `test_second_mirror_folder_counts`: `remote/W1/metrics.jsonl` holds an implementer stop (`type` `fleet:superlite:implementer`, NEW), `remote/W7/metrics.jsonl` the qualifying stop: silent.
- `test_kept_file_counts_without_metrics`: no `metrics.jsonl`; `.superlite/final-reviews.jsonl` holds `{"ev": "stop", "t": NEW, "agent_id": "a1", "type": "superlite:final-reviewer"}`: silent.
- `test_kept_fleet_line_needs_verdict`: `final-reviews.jsonl` holds a `fleet:superlite:final-reviewer` stop at NEW with `last` `no verdict here`: block.
- `test_old_stop_in_every_file_blocks`: the qualifying lines of the three files above, each at OLD: block.
- `test_remote_folder_without_metrics_blocks`: `.superlite/remote/W3/` exists with no file, plus a file `.superlite/remote/stray.jsonl` holding the qualifying NEW line: block (only `remote/*/metrics.jsonl` counts).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement (refactor the loop at lines 120-134 into a function `_verdict FILE` that returns 0 on a qualifying line newer than `$bms`; call it for `$sd/metrics.jsonl`, `$sd/final-reviews.jsonl`, then each `"$sd"/remote/*/metrics.jsonl` that is a file), 4 run: PASS, also tests/scripts/test_final_review_check.py and tests/scripts/test_final_review_check_spawns_1531.py, 5 docs/hooks.md `final-review-check` entry: "and none of `.superlite/metrics.jsonl`, `.superlite/final-reviews.jsonl` (`sl orchestrator end` keeps final-reviewer stops there) or a remote fleet worker's mirror `.superlite/remote/<worker>/metrics.jsonl` has a `superlite:final-reviewer` stop, or a `fleet:superlite:final-reviewer` stop naming a `Verdict:`, newer than the merge-base commit".
**Notes:** an unmatched glob stays literal in Bash: test `[ -f "$f" ]` before reading. Keep the per-line text tests as they are; only the file list grows.

## Section: archive

### T2 orchestrator end keeps final-reviewer stops for the hook · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/run_archive.py, skills/subagent-driven-development/scripts/orchestrator.py, tests/scripts/test_run_archive_final_reviews_1559.py
**Components:** 2
**LOC owned:** 140
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** none (T1's hook runs as a program in the end-to-end test)
**Produces:** run_archive.keep_final_reviews(sd: Path) -> int: appends the qualifying stop lines of `<sd>/metrics.jsonl` and `<sd>/remote/*/metrics.jsonl` that `<sd>/final-reviews.jsonl` lacks; returns the number added; never raises on OSError or an invalid line
  e.g. remote/W5/metrics.jsonl holds `{"ev": "stop", "t": 2000, "agent_id": "W5", "type": "fleet:superlite:final-reviewer", "last": "Verdict: APPROVED"}` -> keep_final_reviews(sd) == 1; a second call == 0
  e.g. metrics.jsonl holds only `{"ev": "launch", "t": 1000, "agent_id": "W5", "type": "fleet:superlite:final-reviewer"}` -> 0, and no final-reviews.jsonl is created
**Review Focus:** `test_keeps_remote_and_local_reviewer_stops`; `test_second_call_adds_nothing`; `test_cap_keeps_newest_100`; `test_end_then_hook_is_silent`
**Test code:** tests/scripts/test_run_archive_final_reviews_1559.py imports run_archive and orchestrator through `sys.path.insert` of the scripts folder, as tests/scripts/test_run_archive_843.py does.
- `test_keeps_remote_and_local_reviewer_stops`: `metrics.jsonl` holds a launch line (not kept), a subagent stop `{"ev":"stop","t":3000,"agent_id":"a1","type":"superlite:final-reviewer"}` and an implementer stop (not kept); `remote/W5/metrics.jsonl` the W5 stop of the Produces example: returns 2; the file holds exactly those two objects (compare parsed dicts).
- `test_fleet_stop_without_verdict_is_not_kept`: a mirror stop whose `last` is `working`: returns 0.
- `test_second_call_adds_nothing`: two calls on the same files: 2 then 0; the file holds 2 lines.
- `test_invalid_lines_are_skipped`: `metrics.jsonl` holds `not json`, `[]` and one qualifying stop: returns 1.
- `test_cap_keeps_newest_100`: `final-reviews.jsonl` holds 100 qualifying stops `t` = 1..100; metrics.jsonl adds `t` = 101: returns 1; the file holds 100 lines whose `t` are 2..101.
- `test_unwritable_state_dir_returns_zero`: `sd` is a path under a regular file: returns 0, no exception.
- `test_end_keeps_verdict_before_moving_metrics`: a run in `<tmp git repo>/.superlite` (write `stable.json` `{}` and the two metrics files of the first test), `orchestrator.end(sd)`: `metrics.jsonl` left `sd`, `final-reviews.jsonl` holds the 2 lines.
- `test_end_then_hook_is_silent`: in a git repo on branch `feat` with a sizeable branch (the helpers of tests/scripts/test_final_review_check.py), `.superlite/metrics.jsonl` holds the W5 launch line and `remote/W5/metrics.jsonl` its stop with `t` = now + 5000 ms; `orchestrator.end(sd)`, then `remove remote/` (as a later cleanup might), then run hooks/final-review-check with `CLAUDE_PROJECT_DIR` = the repo and `SUPERLITE_STATE_DIR` = "": stdout is empty.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement `keep_final_reviews` and the two constants in run_archive.py (and its API docstring), call it as the first statement after `plan_path` in orchestrator.py `end` inside `try/except Exception: pass` (end never fails on it), 4 run: PASS, also tests/scripts/test_run_archive_843.py and tests/scripts/test_lead_run_archive_1418.py.
**Notes:** write lines with `json.dumps(obj)`; read the existing file once into a set of (`agent_id`, `t`, `type`) keys; sort by `t` only when trimming to 100; write through a temp file and `os.replace` when trimming, a plain append otherwise. The archive of the e2e test lands in the temp repo's own `.superlite/runs` (its git common dir), never the real checkout.

## Section: follow-ups from the plan pass

### T3 kept final-reviewer lines carry the branch, typed keys and a lock · Complexity 3 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/run_archive.py, skills/subagent-driven-development/scripts/orchestrator.py, tests/scripts/test_run_archive_final_reviews_1559.py
**Components:** 2
**LOC owned:** 130
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** run_archive.keep_final_reviews(sd: Path) -> int (T2)
**Produces:** run_archive.keep_final_reviews(sd: Path, branch: str = "") -> int: as T2's, plus each line it writes gets `"branch": branch` (a source line's own `branch` key wins) · run_archive.keep_review(sd: Path, wid: str, verdict: str, branch: str) -> bool: appends one collected-verdict line; False on OSError · run_archive.branch_of(sd: Path) -> str: the checked-out branch of the checkout holding sd, "" when detached or unknown
  e.g. keep_final_reviews(sd, "feat") with the W5 mirror stop of T2's example -> 1; the kept line parses to that stop plus `"branch": "feat"`
  e.g. keep_review(sd, "W8", "APPROVED", "feat") -> True; the kept file gains `{"ev": "stop", "t": <now ms>, "agent_id": "W8", "type": "fleet:superlite:final-reviewer", "last": "Verdict: APPROVED (collected by fleet wait)", "branch": "feat"}`
  e.g. branch_of(<repo on branch feat>/.superlite) -> "feat"; branch_of(<detached checkout>/.superlite) -> ""
**Review Focus:** `test_end_keeps_verdict_when_metrics_goes_to_leftovers`; `test_failed_write_returns_zero_and_end_completes`; `test_malformed_objects_are_skipped`; `test_kept_lines_carry_branch`
**Test code:** in tests/scripts/test_run_archive_final_reviews_1559.py (keep T2's tests; update any assertion that compares whole kept dicts to expect the added `branch`):
- `test_kept_lines_carry_branch`: T2's two sources, `keep_final_reviews(sd, "feat")` -> 2; every kept line has `branch` == "feat"; a second call with "other" -> 0.
- `test_unicode_branch_is_written_raw`: branch `fix/ü` -> the kept file's text contains `"branch": "fix/ü"` (written with `ensure_ascii=False`).
- `test_malformed_objects_are_skipped`: metrics.jsonl holds qualifying-looking stops with `agent_id` `["x"]`, `t` `"5"`, `t` `true` and `type` `7`, then one valid stop: returns 1; a kept file that already holds such malformed lines plus one valid line keeps working (the call returns the new count, no exception).
- `test_failed_write_returns_zero_and_end_completes`: a qualifying source and `sd/final-reviews.jsonl` made a folder: `keep_final_reviews(sd, "feat")` -> 0 with no exception; `orchestrator.end(sd)` on the same sd still returns its `run ended` line.
- `test_end_keeps_verdict_when_metrics_goes_to_leftovers`: a run whose `orchestrator.json` `started` is now (write it as `sl orchestrator set` does, or call `orchestrator.set_mode`/the module's setter, whichever test_lead_run_archive_1418.py uses) and a metrics.jsonl holding the W5 stop whose mtime is 60 s before the start: after `orchestrator.end(sd)` the metrics file is in `<run>/leftovers/` and `final-reviews.jsonl` holds the stop with the checkout's branch.
- `test_end_passes_the_branch`: in a git repo on branch `feat`, end keeps lines with `branch` == "feat" and run.json's `branch` is still "feat" (one branch lookup reused).
- `test_keep_review_appends_collected_line` and `test_branch_of_detached_is_empty`: the Produces examples.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement (type checks in `_reviewer_stops`: `agent_id` str, `t` int or float and not bool, `type` str; read, dedup and write inside `jsonfile.locked(dest)` only when there is a candidate; `json.dumps(o, ensure_ascii=False)`; `branch_of` through `worktree.git(<sd parent>, "rev-parse", "--abbrev-ref", "HEAD")`, "HEAD" and errors give ""; in orchestrator.end compute `branch = _branch(checkout)` once before the keep call, pass `branch or ""`, and reuse it for run.json), 4 run: PASS, also tests/scripts/test_run_archive_843.py and tests/scripts/test_lead_run_archive_1418.py.
**Notes:** the T2 call sits right after `plan_path`; `checkout = Path(sd).resolve().parent` moves up with it.

### T4 final-review-check matches kept lines by branch and requires a stop · Complexity 2 (O-1) · Est. context 28k
**Owns:** hooks/final-review-check, tests/scripts/test_final_review_remote_1559.py, docs/hooks.md
**Components:** 1
**LOC owned:** 80
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** run_archive.keep_final_reviews(sd: Path, branch: str = "") -> int (T3)
**Produces:** none (shell hook)
**Review Focus:** `test_kept_line_of_another_branch_blocks`; `test_subagent_launch_line_does_not_count`; `test_verdict_outside_last_does_not_count`
**Test code:** in tests/scripts/test_final_review_remote_1559.py (keep T1's tests; kept-file fixtures gain `"branch": "feat"`):
- `test_kept_line_of_another_branch_blocks`: final-reviews.jsonl holds a qualifying NEW stop with `"branch": "other"`: block.
- `test_kept_line_without_branch_blocks`: the same line with no `branch` key: block.
- `test_kept_line_of_this_branch_compact_form_is_silent`: the line written compact with `"branch":"feat"`: silent.
- `test_kept_line_branch_with_quote_is_matched`: branch `fe"at` (create it with `git switch -c 'fe"at'`), kept line written by `json.dumps` with that branch: silent.
- `test_subagent_launch_line_does_not_count`: metrics.jsonl holds only `{"ev": "launch", "t": NEW, "agent_id": "a1", "type": "superlite:final-reviewer"}`: block.
- `test_verdict_outside_last_does_not_count`: a mirror stop with `"transcript": "/t/Verdict:/x.jsonl"` and `last` `working`: block.
- `test_end_written_kept_line_is_silent`: `run_archive.keep_final_reviews(sd, "feat")` on a mirror stop, then remove `remote/` and run the hook on branch feat: silent.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement (`_verdict FILE [BRANCH]`: with a BRANCH, a line counts only when it holds `"branch": "<json-escaped branch>"` or the compact form; escape `\` then `"` as the reason text does; every line needs `"ev": "stop"` in either form; a fleet line needs `Verdict:` after `"last":`), 4 run: PASS, also tests/scripts/test_final_review_check.py, tests/scripts/test_final_review_check_spawns_1531.py and tests/scripts/test_run_archive_final_reviews_1559.py, 5 header comment lines 2-7 and the docs/hooks.md entry say a kept line counts only for the branch it names.
**Notes:** Bash 3.2: no `${var@Q}`; build the two patterns once before the loop.

### T5 fleet wait keeps a collected final-review verdict · Complexity 2 (O-1) · Est. context 32k
**Owns:** skills/subagent-driven-development/scripts/fleet_io.py, tests/scripts/test_fleet_final_review_kept_1559.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** run_archive.keep_review(sd: Path, wid: str, verdict: str, branch: str) -> bool (T3) · run_archive.branch_of(sd: Path) -> str (T3)
**Produces:** none (fleet_io `_result` calls run_archive.keep_review for a final-reviewer report whose status is APPROVED or CHANGES_REQUESTED)
**Review Focus:** `test_screen_report_without_stop_is_kept`; `test_other_roles_keep_nothing`; `test_keep_failure_never_fails_the_report`
**Test code:** tests/scripts/test_fleet_final_review_kept_1559.py calls `fleet_io._result` directly (model the worker dict, `jp` and `mp` on an existing `_result` test; grep tests/scripts for `_result(`), with a final-reviewer worker `{"role": "final-reviewer", "one_turn": True}` and `text` ending in `Verdict: APPROVED`:
- `test_screen_report_without_stop_is_kept`: `source="screen"`, no metrics or mirror stop: `<sd>/final-reviews.jsonl` gains one line with `agent_id` the worker id, `last` starting `Verdict: APPROVED` and `branch` == `run_archive.branch_of(sd)`.
- `test_changes_requested_is_kept`: a `Verdict: CHANGES_REQUESTED` reply: one line whose `last` starts `Verdict: CHANGES_REQUESTED`.
- `test_other_roles_keep_nothing`: an implementer report `DONE` and a final-reviewer report `BLOCKED`: no kept file.
- `test_keep_failure_never_fails_the_report`: `run_archive.keep_review` patched to raise `RuntimeError`: `_result` still writes `jp` and returns the report.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement (after the report json is written in `_result`, inside `try/except Exception: pass`), 4 run: PASS, also the existing fleet_io wait tests the grep finds for `_result(`.
**Notes:** import run_archive lazily inside the branch (fleet_io loads on every wait poll).

## Review Focus

Package hook and archive: app type CLI hook and file I/O; categories file (three sources, a missing or unreadable file, a glob that matches nothing, an unwritable state folder), state (`end` order: copy before move; dedup across two ends; the 100-line cap), protocol (compact and spaced JSON forms; `Verdict:` only for fleet lines), performance (no new process in the hook).
**Probe entry:** none (a Bash hook and a Python helper; the tests run them directly)

## Self-review

Coverage: #1559 "the collected remote verdict is recorded locally" is the mirror (existing) plus `final-reviews.jsonl` (T2); "the hook reads it, also from an archived run" is T1 plus T2's end-to-end test. No placeholders. T1 and T2 share no file. T2's edge is real: its end-to-end test runs T1's hook.
