# B503: plan lint warnings a plan can act on (#1562, #1563, #1567, #1583, #1592, #1609, #1619)

**Goal:** plan lint stops warning where the plan cannot or need not change (OUTSIDE in a dispatched block, a shared lock path the Global constraints carry, PLATFORM code the host build compiles), honours rulings in `.superlite/progress.md` and a `Ruling: accept predicted N min` for MISSED TARGET, and adds two warnings: a new note whose folder index the task does not own, and a lockfile task that can run in parallel.
**Architecture:** all checks live in `plan_tools.lint_plan` and its helper functions; one predicate moves out of `backlog_brief.note_refs` so lint and the lead brief share the #1279 shared-path rule. Each task edits `plan_tools.py`, so the tasks run as a chain.
**Tech stack:** Python 3.10+ stdlib, pytest through `sl run_tests`.
**Spec:** issues #1562, #1563, #1567, #1583, #1592, #1609, #1619 (bodies quoted in each task); the Design section of this file.
**Detail:** contracts
**Wave0:** none
**Coverage:** off
**Edges:** hard
**Max chars:** 36000
LAYERS: unit

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/plan_tools.py, skills/subagent-driven-development/scripts/backlog_brief.py and the test files each task owns. Never edit testcmd.py, run_tests.py, fleet*.py, finish.py or any other file (other batches hold them).
- Every new or changed code line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment its neighbours carry. `uv run ruff check` and `uv run ty check` stay clean.
- Unit tests run on macOS and on Linux (mxn): a test that depends on the host platform sets it with `monkeypatch.setattr(plan_tools.sys, "platform", ...)`.
- Existing lint lines keep their exact text unless a task names the change. Verify with `sl run_tests --fast <own test files> --task Tn`.
- Standing note from main (follow it): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b503-plan-lint-warnings/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

- Run folder: lint reads `stable_root(str(plan.path)) / ".superlite"`, the folder `cmd_lint_stable` and `dispatched_tasks` already use; a plan built from text (`plan.path` None) reads no run folder.
- Rulings (#1583, #1567): CHAIN and the new target ruling read the plan text plus that folder's `progress.md`, as B478's pin ruling does. `Ruling: accept predicted N min - <why>` accepts a MISSED TARGET while the predicted total, rounded to 0.1 min, is at most N; it then prints a `NOTE: accepted Ruling: ...` line instead, which `lint --stable` also writes to chain-rulings.json for `sl finish`.
- OUTSIDE (#1562, #1609): no send path checks task text (fleet_io.send has no #1015 call), and FROZEN forbids changing a dispatched block, so OUTSIDE skips lines inside dispatched task blocks. A shared machine-wide path by the #1279 rule that a fenced line of the Global constraints names (the standing-note form; #1015 skips fenced text) passes on task-block lines, whose text reaches workers only through the unchecked task message (T6 corrects T2 to this rule).
- PLATFORM (#1563): the covered set adds the host's conditions for a `swift test`/`swift build` segment without `--swift-sdk`/`--triple`, and macOS (plus iOS Simulator with `--ios`/`--ios-only`) for `maxapp test`.
- INDEX (#1592) and LOCKFILE (#1619) are new warnings, never issues.
- Plan pass (astra, sol): T6, T7 and T8 are follow-up fix tasks for the dispatched T2, T1 and T3; T4 and T5 took their findings in place.

Ruling: OUTSIDE does not try to tell "a path used as a value" from a file to read (because `fleet_io.brief_outside` reads backticked paths too and would still refuse a review packet or brief holding one; lint mirrors that check) - cost if wrong: a value path outside a dispatched block still warns once.
Ruling: only shared machine-wide paths (lock file, socket, FIFO, device, lockf/flock argument) that a fenced Global-constraints line names pass, and only on task-block lines (because a remote worker cannot read an ordinary file, and an unfenced constraints line or a plan-level line reaches #1015-checked briefs) - cost if wrong: a lock path a plan names unfenced still warns.
Ruling: B129's "swift test without a destination covers nothing" is superseded by the host rule; a command lint cannot read (make, just, scripts) still covers nothing - cost if wrong: a wrapper script keeps warning.
Ruling: the index is the folder's `index.md`, else its `README.md`, and counts only when it links at least one other `.md` file of that folder; the project root folder is skipped (its README is the project's readme) - cost if wrong: a docs folder with another index name stays unchecked.
Ruling: LOCKFILE fires on a task owning a lockfile (owning only a manifest does not), since the lockfile in Owns is the plan's sign of a dependency change - cost if wrong: a manifest-only dependency edit stays unwarned.
Ruling: a ruling counts only on its own line (optional list bullet or bold, then `Ruling:`), outside fences, with a reason after ` - `, and not marked `(superseded)`; chain-rulings.json stays chain-only, so `sl finish` keeps counting only sequential rulings (plan pass astra-4, astra-7, sol-2, sol-7) - cost if wrong: a ruling written mid-sentence no longer counts.
Ruling: T9 runs beside the code tasks with no edge: its text is fixed in the plan, so it needs no code (docs/tools.md's plan_tools row pins the PLATFORM sentence this batch changes) - cost if wrong: one docs fix.
Ruling: the skills' docs stay unchanged: SDD SKILL.md already teaches `Ruling: accept predicted <N> min` and progress.md, which lint now reads (B515 holds that file) - cost if wrong: writing-plans/SKILL.md line 94 keeps its vaguer wording.

## Main diagram

```mermaid
flowchart LR
  P["plan text"] --> L["plan_tools.lint_plan"]
  G[".superlite/progress.md"] -->|"Ruling: lines, - commit Tn"| L
  C["wave0.constraint_lines"] -->|"shared paths"| L
  B["backlog_brief.is_shared_path"] --> L
  T["testcmd.resolve command"] -->|"host and maxapp conds"| L
  L --> W["WARNING / NOTE / ISSUE lines, stable.json, chain-rulings.json"]
```

## File structure

- skills/subagent-driven-development/scripts/plan_tools.py: lint_plan and helpers (all tasks).
- skills/subagent-driven-development/scripts/backlog_brief.py: `is_shared_path`, used by note_refs and lint (T2).
- tests/scripts/test_lint_rulings_1567.py (T1), test_plan_lint_outside_frozen_1562.py (T2), test_lint_platform_host_1563.py (T3), test_lint_index_1592.py (T4), test_lint_lockfile_1619.py (T5): new.
- tests/scripts/test_lint_swift_594.py, tests/scripts/test_lint_platform_516.py: pinned PLATFORM text and the old swift test rule (T3).
- docs/tools.md and its pin tests/scripts/test_docs_b67_tools.py: the plan_tools row names the new behaviour (T9).

## Task graph

```mermaid
flowchart LR
  T1[rulings]
  T2[outside]
  T3[platform]
  T4[index]
  T5[lockfile]
  T6[outside fix]
  T7[rulings fix]
  T8[platform fix]
  T9[docs]
  %% taskgraph
  T1 --> T2
  T2 --> T3
  T3 --> T4
  T4 --> T5
  T5 --> T6
  T6 --> T7
  T7 --> T8
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 rulings in progress.md and accept pre :t1, 0, 1037s
  T2 OUTSIDE skips dispatched blocks and s :t2, 1037, 1078s
  T3 PLATFORM counts what swift test and m :t3, 2115, 1029s
  T4 INDEX warns on a new note whose folde :t4, 3144, 1032s
  T5 LOCKFILE warns on a lockfile task tha :t5, 4176, 1027s
  T6 OUTSIDE fix zero-based block range an :t6, 5202, 1021s
  T7 rulings fix standalone active ruling :t7, 6224, 1024s
  T8 PLATFORM fix quote-aware segments and :t8, 7248, 1021s
  section lane 2
  T9 docs/tools.md names the new lint beha :t9, 0, 1010s
```

critical path: T1 → T2 → T3 → T4 → T5 → T6 → T7 → T8 (137.8 min) · peak width 2 · predicted build 137.8 min · predicted total ≈ 168.7 min

## Section: plan lint

### T1 rulings in progress.md and accept predicted silence CHAIN and MISSED TARGET · Complexity 4 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/plan_tools.py, tests/scripts/test_lint_rulings_1567.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** none (existing lint_plan, shape.chain_id, stable_partition)
**Produces:** plan_tools.ruling_text(plan: Plan) -> str (the plan text, a newline, then the run folder's progress.md text; just the plan text when there is none)
**Review Focus:** `test_chain_ruling_in_progress_md_is_accepted`; `test_target_ruling_below_prediction_is_ignored`
**Test code:** tests/scripts/test_lint_rulings_1567.py; build the 4-task chain plan as tests/scripts/test_0_3_1_scripts.py `_chain_plan` and run lint as there (`--stated --max-task-min 10`), in a `git init` folder so `stable_root` finds it; progress.md goes to `<stable_root>/.superlite/progress.md`:
- `test_chain_ruling_in_progress_md_is_accepted`: progress.md `- Ruling: sequential [<cid>] - one shared parser` (cid from a first lint): no `CHAIN [` line, and the exact NOTE `test_lint_chain_ruling_needs_the_printed_chain_id` asserts.
- `test_chain_ruling_in_progress_md_with_wrong_id_is_ignored`: `- Ruling: sequential [chain-0000] - x`: the CHAIN issue stays and holds `without this id was ignored`.
- `test_chain_issue_names_progress_md`: the CHAIN issue ends `add Ruling: sequential [<cid>] - <why> to the plan or .superlite/progress.md`.
- `test_target_ruling_in_plan_is_accepted`: a plan whose header sets `**Target-min:** 1` and whose total T is over it; append `Ruling: accept predicted <X> min - forced order - a few minutes` with X = ceil(T): no line starts `MISSED TARGET`; one line is exactly `NOTE: accepted Ruling: accept predicted {X:g} min: predicted {T:.1f} min vs target 1.0 min: forced order - a few minutes`.
- `test_target_ruling_in_progress_md_with_tilde_is_accepted`: progress.md `- Ruling: accept predicted ~<X> min - forced order`: accepted as above.
- `test_target_ruling_below_prediction_is_ignored`: X = floor(T) - 1: the MISSED TARGET line stays and ends ` (a Ruling: accept predicted {X:g} min was ignored: the prediction is above it)`.
- `test_accepted_target_leaves_plan_issues`: `lint --stable` with the accepting ruling: stable.json `plan_issues` holds no entry starting `MISSED TARGET`, and `.superlite/chain-rulings.json` lists the accepted line without its `NOTE: ` prefix.
- `test_ruling_text_without_run_folder`: `ruling_text(Plan(text))` (no path) equals `text`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS.
**Notes:** regex `^.*?Ruling:\s*accept\s+predicted\s+~?(\d+(?:\.\d+)?)\s*min\b\s*-\s*(.*?)\s*$` (re.M, re.I). Accepted when `round(total_min, 1) <= X + 1e-9` for any match; the NOTE quotes the smallest such X and its reason; the ignored hint quotes the largest X. `cmd_lint_stable`'s chain-rulings list takes every warning starting `NOTE: accepted Ruling:`. Both CHAIN regexes (hit and the `ignored` check) read `ruling_text(plan)`.

### T2 OUTSIDE skips dispatched blocks and shared paths the Global constraints name · Complexity 4 (O-1) · Est. context 42k
**Owns:** skills/subagent-driven-development/scripts/plan_tools.py, skills/subagent-driven-development/scripts/backlog_brief.py, tests/scripts/test_plan_lint_outside_frozen_1562.py
**Components:** 2
**LOC owned:** 120
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** none (existing fleet_io.brief_outside, backlog_brief.lock_args, wave0.constraint_lines, dispatched_tasks)
**Produces:** backlog_brief.is_shared_path(tok: str, path: str, locks: set[str]) -> bool (True when tok is in locks, the base name of path ends in `.lock` in any case, or path exists and is neither a file nor a folder; note_refs uses it in place of its inline test, same result)
**Review Focus:** `test_dispatched_block_line_does_not_warn`; `test_lock_path_in_global_constraints_passes_in_task_text`; `test_plain_file_in_constraints_still_warns_in_task`
**Test code:** tests/scripts/test_plan_lint_outside_frozen_1562.py, modelled on tests/scripts/test_plan_lint_outside_1086.py (`git init`, an `outside` folder next to tmp_path, `make_plan`, `pt("lint", ...)`); `dispatched` means `<root>/.superlite/progress.md` holds `- commit T1 abc1234`:
- `test_dispatched_block_line_does_not_warn`: T1's text names `{outside}/spec.md`; without progress.md one `WARNING: OUTSIDE:` line; with T1 dispatched none.
- `test_undispatched_block_still_warns`: T1 dispatched names `{outside}/a.md`, T2 not dispatched names `{outside}/b.md`: one OUTSIDE line, naming b.md.
- `test_plan_line_outside_blocks_still_warns_after_dispatch`: a header line naming `{outside}/spec.md` warns with T1 dispatched.
- `test_lock_path_in_global_constraints_passes_in_task_text`: `{outside}/x.lock` exists; a `## Global constraints` section holds a fenced block with `lockf {outside}/x.lock make test`; T1's steps name `{outside}/x.lock`: no OUTSIDE line.
- `test_lockf_argument_in_constraints_passes`: `{outside}/gate` is a plain file; a constraints bullet `- run tests under lockf -k {outside}/gate make test`; T1 names `{outside}/gate`: no OUTSIDE line.
- `test_lock_path_named_only_in_a_task_still_warns`: `{outside}/x.lock` exists, the constraints do not name it, T1 names it: one OUTSIDE line.
- `test_plain_file_in_constraints_still_warns_in_task`: constraints fence names `{outside}/spec.md`, T1 names it: one OUTSIDE line.
- `test_is_shared_path`: `is_shared_path("/x/y.LOCK", "/x/y.LOCK", set())` True; `("/x/g", "/x/g", {"/x/g"})` True; a plain existing file with no lock args False; a FIFO made with `os.mkfifo` True.
- Run tests/scripts/test_backlog_note_refs_1067.py and every test file that names note_refs or `#1279` (grep): unchanged and green.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS.
**Notes:** a 0-based line i is inside task t's block when `t.line <= i + 1 <= t.line + t.text.count("\n")` (the owner rule at the placeholder check); check it against a test. Shared tokens: `locks = backlog_brief.lock_args(gc)` and `fleet.OUT_TOKEN` matches of `gc = "\n".join(wave0.constraint_lines(plan))`; a flagged token passes when it is among those matches (compare with trailing `.`/`/` stripped) and `is_shared_path` holds for it. Import wave0 and backlog_brief lazily (they import plan_tools).

### T3 PLATFORM counts what swift test and maxapp test build on this host · Complexity 3 (O-1) · Est. context 36k
**Owns:** skills/subagent-driven-development/scripts/plan_tools.py, tests/scripts/test_lint_platform_host_1563.py, tests/scripts/test_lint_swift_594.py, tests/scripts/test_lint_platform_516.py
**Components:** 1
**LOC owned:** 80
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** none (existing _covered_conds, destination_conds, testcmd.resolve)
**Produces:** plan_tools.host_conds() -> set[str] (darwin: destination_conds("platform=macOS"); linux: {"os(Linux)", "canImport(Glibc)"}; else empty; reads sys.platform on each call)
**Review Focus:** `test_swift_test_covers_macos_on_a_mac`; `test_swift_test_with_triple_covers_nothing`; `test_maxapp_test_covers_macos`
**Test code:** tests/scripts/test_lint_platform_host_1563.py, using test_lint_swift_594.py's `platform(tmp_path, cfg, lines)` helper; the host is set with monkeypatch on `plan_tools.sys.platform`:
- `test_swift_test_covers_macos_on_a_mac`: darwin, `{"language": "swift", "test": "swift test"}`, `#if os(macOS)` and `#if canImport(AppKit)`: `[]`.
- `test_swift_test_covers_linux_on_linux`: linux, same command, `#if os(Linux)`: `[]`; `#if os(macOS)`: one warning.
- `test_swift_test_with_triple_covers_nothing`: darwin, `swift test --triple x86_64-unknown-linux-gnu`, `#if os(macOS)`: one warning.
- `test_maxapp_test_covers_macos`: darwin or linux, `maxapp test`: `#if os(macOS)` `[]`, `#if os(iOS)` one warning.
- `test_maxapp_test_ios_covers_ios_simulator`: `maxapp test --ios`: `#if os(iOS)` and `#if targetEnvironment(simulator)` `[]`; `maxapp test --ios-only`: `#if os(macOS)` one warning.
- `test_negated_host_cond_still_warns`: darwin, `swift test`, `#if !os(macOS)`: one warning.
- `test_warning_text_names_the_test_command`: every PLATFORM line holds `; the project's test command does not build it: ` and none holds `a build for the host platform skips it`.
- test_lint_swift_594.py `test_swift_test_covers_nothing`: set linux, keep `os(macOS)` warning once; test_lint_platform_516.py: its pinned text takes the new wording, nothing else.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS.
**Notes:** split the resolved command on `&&`, `||`, `;`, `|`; skip leading `NAME=value` words; `swift test`/`swift build` add `host_conds()` unless the segment holds `--swift-sdk` or `--triple`; `maxapp test` adds destination_conds("platform=macOS") unless `--ios-only`, and destination_conds("platform=iOS Simulator") with `--ios` or `--ios-only`. Destinations stay additive.

### T4 INDEX warns on a new note whose folder index the task does not own · Complexity 3 (O-1) · Est. context 36k
**Owns:** skills/subagent-driven-development/scripts/plan_tools.py, tests/scripts/test_lint_index_1592.py
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** none (existing Task.owns, also-touches fields, stable_root)
**Produces:** plan_tools.index_warnings(plan: Plan, root: Path | None) -> list[str]
**Review Focus:** `test_new_note_without_index_warns`; `test_root_folder_is_skipped`
**Test code:** tests/scripts/test_lint_index_1592.py; a `git init` root, files written before lint, lint through `pt("lint", ...)` or `index_warnings(Plan.load(p), root)`:
- `test_new_note_without_index_warns`: `tools/index.md` = `- [Council](council.md)\n`, `tools/council.md` exists; T1 Owns `tools/council-label.md` (missing): exactly `WARNING: INDEX: T1 creates tools/council-label.md but does not own tools/index.md, which links the other notes in tools/; a notes check reports a new note as unlinked until the index links it: add tools/index.md to T1's Owns`.
- `test_two_new_notes_one_line`: T1 Owns `tools/a.md`, `tools/b.md` (both missing): one line, `creates tools/a.md, tools/b.md`.
- `test_owning_or_also_touching_the_index_is_quiet`: T1 Owns the index too: `[]`; T1 Owns `tools/*.md` and `tools/new.md`: `[]` (the glob covers the index and is no new note); T1 lists the index under `**Also-touches:**` while T2 Owns it with edge `T1 --> T2`: lint prints neither INDEX nor ALSO-TOUCHES.
- `test_existing_note_is_quiet`: T1 Owns `tools/council.md` (exists): `[]`.
- `test_index_without_sibling_links_is_quiet`: `tools/index.md` holds no link to a `.md` of `tools/`: `[]`; a folder with no index: `[]`.
- `test_readme_counts_as_index`: `docs/README.md` = `[A](./a.md)`, `docs/a.md` exists, T1 Owns `docs/b.md`: one line naming `docs/README.md`.
- `test_root_folder_is_skipped`: root `README.md` links `AGENTS.md`; T1 Owns `NOTES.md` (missing): `[]`.
- `test_draft_and_text_plan_are_quiet`: a `**Status:** draft` task: `[]`; `root=None`: `[]`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS.
**Notes:** a link is a markdown target `](name.md` or `](./name.md`, optionally followed by `#anchor`, naming an existing file in the same folder other than the new one; `index.md` wins over `README.md`; a new file named `index.md` or `README.md` is no note. A new-note candidate is a concrete path (no `*?[{`); index ownership uses `next_tasks.owns_match` over the task's Owns and Also-touches entries, as commit_task matches. Call it in lint_plan's `try` block beside `owns_link_warnings`.

### T5 LOCKFILE warns on a lockfile task that can run in parallel · Complexity 3 (O-1) · Est. context 34k
**Owns:** skills/subagent-driven-development/scripts/plan_tools.py, tests/scripts/test_lint_lockfile_1619.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** none (existing parse_taskgraph, ancestors, hard_edges, pin_lint's waits rule, wave0.LOCKFILES)
**Produces:** plan_tools.wait_ancestors(plan: Plan, graph: dict[str, list[str]]) -> dict[str, set[str]] (ancestors over the edges dispatch waits for: hard, or the consumer consumes nothing the producer produces; pin_lint's `sure` map, moved out and reused there) · plan_tools.lockfile_warnings(plan: Plan, graph: dict[str, list[str]]) -> list[str]
**Review Focus:** `test_lockfile_task_in_parallel_warns`; `test_ordered_lockfile_task_is_quiet`
**Test code:** tests/scripts/test_lint_lockfile_1619.py, plans built with test_plan_tools' `make_plan` (tasks and edges), lint through `pt("lint", ...)`:
- `test_lockfile_task_in_parallel_warns`: T1 Owns `package.json`, `bun.lock`; T2 Owns `src/a.ts`; no edge: exactly `WARNING: LOCKFILE: T1 owns package.json, bun.lock and can run in parallel with T2; a frozen-lockfile install in a parallel task fails while the manifest and the lockfile disagree: order T1 before or after every other task with taskgraph edges, and change the manifest and the lockfile in one step`.
- `test_ordered_lockfile_task_is_quiet`: edge T1 --> T2 (T2 consumes nothing of T1): no LOCKFILE line; add T3 with no edge: the line names only T3.
- `test_soft_interface_edge_still_warns`: T1 Produces `f(x: int) -> int`, T2 Consumes it (T1), edge T1 --> T2: one LOCKFILE line naming T2; the same edge written `T1 -->|hard| T2`: no line.
- `test_pin_lint_unchanged`: tests/scripts files that cover pin_lint (grep `pin_lint`, `#1514`) stay green.
- `test_manifest_alone_is_quiet`: T1 Owns `package.json` only: no line.
- `test_subfolder_lockfile_names_its_manifest`: T1 Owns `web/package.json`, `web/package-lock.json`, T2 parallel: `owns web/package.json, web/package-lock.json`.
- `test_other_lockfiles`: `uv.lock`, `Cargo.lock`, `Package.resolved`, `go.sum`, `poetry.lock`, `Gemfile.lock` each warn when owned with a parallel task.
- `test_draft_parallel_task_is_ignored`: T2 `**Status:** draft`: no line.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS.
**Notes:** lockfile names: `{name for name, _ in wave0.LOCKFILES} | {"Cargo.lock", "Package.resolved", "go.sum", "poetry.lock", "Gemfile.lock"}` (LOCKFILES holds `(file, install command)` pairs; import wave0 lazily); manifests named beside a lockfile when owned in its folder: package.json, pyproject.toml, Cargo.toml, Package.swift, go.mod, Gemfile. Files are listed in Owns order. Two tasks run in parallel when neither is in the other's `wait_ancestors` set; pass lint_plan's parsed graph; no graph, no check.

### T6 OUTSIDE fix: zero-based block range and fenced constraints only · Complexity 3 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/plan_tools.py, tests/scripts/test_plan_lint_outside_frozen_1562.py
**Components:** 1
**LOC owned:** 50
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** none (T2's OUTSIDE code in lint_plan, existing backlog_brief.is_shared_path)
**Produces:** none (fixes T2: plan pass findings astra-2, astra-3, sol-3, sol-4)
**Review Focus:** `test_line_before_dispatched_heading_warns`; `test_unfenced_lock_constraint_still_warns`
**Test code:** add to tests/scripts/test_plan_lint_outside_frozen_1562.py:
- `test_line_before_dispatched_heading_warns`: `{outside}/a.md` on the line right before T1's heading, T1 dispatched: one OUTSIDE line, naming a.md.
- `test_last_line_of_dispatched_block_is_quiet`: `{outside}/b.md` on the last line of dispatched T1's block (no blank line after it, next line is T2's heading): no OUTSIDE line for b.md.
- `test_unfenced_lock_constraint_still_warns`: `{outside}/x.lock` exists and an unfenced Global-constraints bullet names it, T1 names it too: the constraints line still warns (one OUTSIDE line, its line number).
- `test_fenced_lock_constraint_does_not_pass_plan_lines`: the lock named in a fenced constraints line and on a plan line outside any task block (a Review Focus bullet): that line warns.
- keep T2's tests green; adjust `test_lockf_argument_in_constraints_passes` to put the `lockf` line in the constraints fence.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS.
**Notes:** Task.line is the 0-based index of the heading and Task.text holds the heading, so block lines are `range(t.line, t.line + t.text.count("\n") + 1)`. Shared tokens come only from constraint lines that `plan.fenced` marks; the pass applies only when line i lies inside some task block.

### T7 rulings fix: standalone active ruling lines, chain-rulings stays chain-only · Complexity 3 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/plan_tools.py, tests/scripts/test_lint_rulings_1567.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** none (T1's ruling_text, the CHAIN and target checks in lint_plan)
**Produces:** plan_tools.active_rulings(plan: Plan) -> list[str] (the text after `Ruling:` of each standalone ruling line: plan lines outside fences, then progress.md lines; a line counts when it starts, after optional spaces, a list bullet and `**`, with `Ruling:`, and does not hold `(superseded)`) e.g. plan text `Ruling: sequential [chain-ab12] - one parser` plus progress.md `- Ruling: accept predicted 30 min - forced` -> ["sequential [chain-ab12] - one parser", "accept predicted 30 min - forced"]
**Review Focus:** `test_ruling_in_prose_or_fence_does_not_count`; `test_superseded_target_ruling_does_not_count`
**Test code:** add to tests/scripts/test_lint_rulings_1567.py:
- `test_ruling_in_prose_or_fence_does_not_count`: `Example: Ruling: accept predicted 999 min - x` as a plan line, and the same ruling inside a fenced block: MISSED TARGET stays; same for a CHAIN ruling with the right id inside a fence: CHAIN stays.
- `test_superseded_target_ruling_does_not_count`: progress.md `- Ruling: accept predicted 999 min - x (superseded)`: MISSED TARGET stays.
- `test_target_ruling_needs_a_reason`: `Ruling: accept predicted 999 min` with no ` - reason`: MISSED TARGET stays.
- `test_bold_ruling_counts`: `**Ruling:** accept predicted <X> min - forced`: accepted.
- `test_accepted_target_leaves_plan_issues`: change: chain-rulings.json holds no target line (an accepted chain ruling still goes there, as `test_lint_chain_ruling_needs_the_printed_chain_id` plans write it).
- tests/scripts/test_0_3_1_scripts.py, test_chain_id_stable_635.py, test_stable_split.py, test_plan_tools.py and tests/bench/test_build_shape_audit.py stay green.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS.
**Notes:** CHAIN (hit and the `ignored` hint) and the target ruling both match against `active_rulings(plan)`; `ruling_text` stays for callers that want the raw text or is removed if no caller is left (grep).

### T8 PLATFORM fix: quote-aware segments and maxapp test_full iOS · Complexity 3 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/plan_tools.py, tests/scripts/test_lint_platform_host_1563.py
**Components:** 1
**LOC owned:** 50
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** none (T3's _covered_conds code, existing testcmd._segments, suite_stamp.test_full_ios)
**Produces:** none (fixes T3: plan pass findings astra-5, sol-6)
**Review Focus:** `test_quoted_separator_is_not_a_segment`; `test_maxapp_test_full_ios_covers_ios`
**Test code:** add to tests/scripts/test_lint_platform_host_1563.py (host pinned with monkeypatch):
- `test_quoted_separator_is_not_a_segment`: darwin, `printf 'x ; swift test ; y'`, `#if os(macOS)`: one warning.
- `test_env_assignment_before_swift_test`: darwin, `make lint && FOO=1 swift test`: `#if os(macOS)` `[]`.
- `test_maxapp_test_full_ios_covers_ios`: a `.maxapp` with `test_full=macOS iOS` in the root, plain `maxapp test`: `#if os(iOS)` `[]`; without that key: one warning.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS.
**Notes:** split with `testcmd._segments` (unquoted `| || && ; &`, operators kept as their own items: take every other item) and `shlex.split` each segment; for plain `maxapp test`, `suite_stamp.test_full_ios(root)` not None adds destination_conds("platform=iOS Simulator"). Read suite_stamp.test_full_ios first for what it returns.

### T9 docs/tools.md names the new lint behaviour · Complexity 1 (O-1) · Est. context 22k
**Owns:** docs/tools.md, tests/scripts/test_docs_b67_tools.py
**Components:** 1
**LOC owned:** 12
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Consumes:** none (text only)
**Produces:** none (docs)
**Review Focus:** `test_plan_tools_row` (the existing pin, updated)
**Test code:** in tests/scripts/test_docs_b67_tools.py, the `PLAN_TOOLS` constant takes the same two edits as docs/tools.md's `plan_tools` row (line 9), so the existing assertion `"(`<stem>.build-report.md`/`.json`). " + PLAN_TOOLS in row("plan_tools")` holds.
**Steps:** 1 edit the constant, 2 run: FAIL, 3 edit docs/tools.md, 4 run: PASS (`sl run_tests --fast tests/scripts/test_docs_b67_tools.py --task T9`).
**Notes:** edit 1, replace exactly `says a build for the host platform skips that code.` with `says the project's test command does not build that code; \`swift test\` or \`swift build\` without \`--swift-sdk\` or \`--triple\` builds the host's conditions (macOS: \`os(macOS)\`, \`canImport(AppKit)\`; Linux: \`os(Linux)\`, \`canImport(Glibc)\`), and \`maxapp test\` builds macOS's, plus the iOS Simulator's with \`--ios\`, \`--ios-only\` or a \`.maxapp\` \`test_full\` that names iOS (#1563).` Edit 2, insert right after that sentence, before ` \`lint --stable\` rebuilds`, one space and: `\`WARNING: OUTSIDE:\` skips the lines of a dispatched task block (FROZEN keeps them) and, on task-block lines, a shared machine-wide path (a lock file, socket, FIFO, device or \`lockf\`/\`flock\` argument) that a fenced Global-constraints line names (#1562, #1609). \`Ruling: sequential [chain-id] - <why>\` and \`Ruling: accept predicted <N> min - <why>\` count in the plan or in the run's \`.superlite/progress.md\`, each on its own line outside fences and not marked \`(superseded)\`; an accepted target prints \`NOTE: accepted Ruling: accept predicted <N> min: ...\` instead of \`MISSED TARGET:\` while the predicted total is at most N (#1567, #1583). \`WARNING: INDEX:\` names a task that creates a note but does not own its folder's index (\`index.md\`, else \`README.md\`, when it links the folder's other notes; the project root is skipped) (#1592), and \`WARNING: LOCKFILE:\` names a task owning a lockfile that dispatch may run beside another task (#1619).` The backslashes above only escape backticks for this plan: write plain backticks. Change nothing else.

**Probe entry:** none (lint reads a plan file and its run folder; the named tests cover the cases)

## Review Focus

- plan lint (CLI over a plan file): categories file, state, encoding. Risks: a run folder missing or unreadable (lint must not crash), line numbers off by one at block edges, a ruling regex matching prose that only mentions a ruling, host-dependent tests that pass only on macOS.

## Self-review

Every issue maps to a task (#1567 #1583 T1, #1562 #1609 T2, #1563 T3, #1592 T4, #1619 T5). Each task owns plan_tools.py, so the graph is a chain with hard edges. No Consumes between tasks.
