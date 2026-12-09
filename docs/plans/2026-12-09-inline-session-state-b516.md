# B516: the post-compaction text finds an inline build and names its owed final review (#1573, #1586)

**Goal:** after a context compaction, a session whose state folder holds no plan, fleet off and no open batch, but an inline build, reads that build's state (flow, start, worktree and branch, design and review packet files) and whether its closing final review is still owed, instead of "No run is on record".
**Architecture:** `sl worktree ensure` records the worktree it prints in the session's state folder as `worktree.json`. `compact_text.continuation` reads `inline-flow.json`, `worktree.json` and the final-reviewer stop lines of `metrics.jsonl` when the folder has no planned run, and prints an inline block. `hooks/session-start` removes `worktree.json` with `inline-flow.json` at startup and `/clear`.
**Tech stack:** Python 3 stdlib, Bash 3.2+ hooks; pytest through `sl run_tests`.
**Spec:** issues #1573 and #1586; the Design section of this file.
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/worktree.py, skills/subagent-driven-development/scripts/compact_text.py, hooks/session-start, hooks/pre-compact, docs/tools.md (the `worktree` row only), docs/hooks.md, new test files under tests/scripts/, tests/scripts/test_compact_text.py, tests/scripts/test_session_start.py, and (T3 only) skills/subagent-driven-development/scripts/orchestrator.py. Never edit hooks/final-review-check, hooks/mark-inline-flow, hooks/superlite-state.sh, state.py, status.py, finish.py or any other file.
- Link file: `<state folder>/worktree.json`, one JSON object `{"path": "<absolute POSIX path of the worktree ensure printed>", "at": <epoch seconds, int>}` and a newline. e.g. `{"path": "/r/.claude/worktrees/superlite-foo", "at": 1765170000}`.
- Inline marker (existing, hooks/mark-inline-flow:92): `<state folder>/inline-flow.json` `{"flow": "small"|"debug"|"tdd"|"debugging", "at": <epoch s>, "inplace": null|"<reason>"}`.
- Final-reviewer stop (existing, hooks/capture-agent-stop:45-46): a `<state folder>/metrics.jsonl` line `{"ev":"stop","t":<epoch ms>,...,"type":"superlite:final-reviewer"|"fleet:superlite:final-reviewer","last":"<160 chars>"}`. It counts as a finished final review when `ev` is `stop` and type is `superlite:final-reviewer`, or type is `fleet:superlite:final-reviewer` and `last` holds `Verdict:` (hooks/final-review-check:126-133 counts the same lines).
- Times print as UTC `YYYY-MM-DD HH:MM UTC` (`time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(s))`).
- Every edited Python line keeps its trailing `# O(...)` comment like its neighbours. compact_text.py and worktree.py stay stdlib only. Hook tests run bash through `shutil.which("bash")`, never a quoted `/bin/bash`.
- Standing note from main (follow it): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b516-inline-session-state/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

Today `compact_text._has_run` counts a plan, fleet on or an open batch. An inline build has none, so `continuation` says "No run is on record in <sd> ... follow the summary" although `superlite_has_run` let the hook call it on `inline-flow.json` or `orchestrator.json` (#1573: the session folder was the private `sessions/<id>.d/.superlite` under the superlite home, the build's design.md and review packets sat in the worktree's `.superlite/`). Nothing records that worktree: `sl worktree ensure` makes `<worktree>/.superlite/` and prints the path, and the marker holds only flow, at and inplace. Nothing after a compaction names the closing final review either (#1586: flow tdd, the session committed and shipped). The final-review-check Stop hook fires only at a turn's end, after the ship command already ran.

1. `worktree.py` `main()` (ensure): in the branch that makes the run folder (`state != "no-repo" and not _not_a_run(path, None)`), after `make_run_folder`, call `record_link(path)`: `sd = state.resolve(strict=False)` made absolute; when `sd` is an existing folder and not `<path>/.superlite` (same folder after `os.path.realpath`), write `sd/worktree.json` atomically (temp file in sd, `os.replace`). Any exception: no file, no output; stdout, stderr lines and exit code stay as today.
2. `compact_text.inline_lines(sd)` returns the inline block's lines, or `[]` when there is no inline build: no `inline-flow.json` and no `worktree.json` whose path is an existing folder. The worktree is the link's path when it exists, else `sd.parent` when `state.linked_worktree(sd.parent)`, else none. `since` is the smallest `at` of the marker and the link. The state files are `design.md`, `review-packet.md` and `review-packet-tests.md` that exist in `<worktree>/.superlite/` and then in `sd` (each folder once, by realpath). The final review is done when the newest counted final-reviewer stop in `metrics.jsonl` of `sd` and of `<worktree>/.superlite/` has `t >= since * 1000`.
3. `continuation`: when `_state` finds no run, it computes `inline_lines(sd)` in the same worker thread (the 5 s limit covers both). Lines found: `_PREFIX + "This session runs an inline build (no plan, fleet off); trust its state below over the summary. " + _GO_ON + "\n\nInline build:\n" + <lines>`, capped like the run state (300 characters a line, 3,000 the block). None: today's "No run is on record" text, unchanged. A folder with a run never gets the inline block.
4. `_INSTRUCTIONS` gains item `6. For an inline build: its worktree path, where the design is (or that it was approved in chat), and which reviews already ran.`
5. `hooks/session-start` removes `worktree.json` in the same `rm -f` call that removes `inline-flow.json` at startup and `/clear` (no extra process: test_session_start_noforks_941).

Ruling: the final review line is printed for every flow but `small` and for a build with no marker (a brainstorming build); `small` gets `review: the small flow closes with its package review, no final review` (because commands/small.md:8 dispatches one package-reviewer and using-superlite owes a final reviewer only for non-trivial inline work).
Ruling: #1586's "or the ship step" is not built; the post-compaction text names the owed review (because finish.py is held by B502 and the project's ship command is outside superlite).
Ruling: the record is a new file, not a field in inline-flow.json (because brainstorming and feature builds write no marker, and mark-inline-flow rewrites the marker on `/superlite:small`).
Ruling: `orchestrator end` keeps worktree.json; once ship removes the worktree, the link names no folder and counts as no inline build.

## Main diagram

```mermaid
flowchart LR
  E["sl worktree ensure"] -->|"writes path, at"| L[("sd/worktree.json")]
  M["mark-inline-flow"] -->|"flow, at"| F[("sd/inline-flow.json")]
  S["capture-agent-stop"] -->|"final-reviewer stop"| X[("metrics.jsonl")]
  H["session-start compact"] --> C["compact_text.continuation"]
  C --> L
  C --> F
  C --> X
  C -->|"design.md, review packets"| W[("worktree/.superlite")]
  N["session-start startup, clear"] -->|"rm"| L
```

## File structure

- skills/subagent-driven-development/scripts/worktree.py: `record_link(path)` and its call in ensure.
- docs/tools.md: the `worktree` row names `worktree.json`.
- skills/subagent-driven-development/scripts/compact_text.py: `inline_lines`, the inline branch of `continuation`, instruction item 6.
- hooks/session-start: removes `worktree.json` at startup and `/clear`.
- docs/hooks.md: the `session-start` and `pre-compact` bullets name the inline block and item 6.
- tests/scripts/test_worktree_link_1573.py (new), tests/scripts/test_compact_inline_1573.py (new), tests/scripts/test_session_start_inline_1586.py (new).

## Task graph

```mermaid
flowchart LR
  T1[ensure records its worktree]
  T2[compaction text names the inline build]
  T3[worktree link fixes]
  T4[compaction text fixes]
  %% taskgraph
  T1 --> T3
  T2 -->|hard| T4
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 the post-compaction text names the in :t2, 0, 924s
  T4 compaction text fixes from the plan p :t4, 924, 918s
  section lane 2
  T1 worktree ensure records its worktree :t1, 0, 851s
  T3 worktree link fixes from the plan pas :t3, 851, 896s
```

critical path: T2 → T4 (30.7 min) · peak width 2 · predicted build 30.7 min · predicted total ≈ 56.9 min

## Section: worktree link

### T1 worktree ensure records its worktree in the session's state folder · Complexity 2 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/worktree.py, tests/scripts/test_worktree_link_1573.py, docs/tools.md
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** state.resolve(plan_or_dir=None, strict=False) -> Path (existing) · make_run_folder(path) -> Path (existing)
**Produces:** worktree.record_link(path: Path) -> Path | None
  e.g. record_link(Path("/r/.claude/worktrees/superlite-foo")) with resolve() = /s/.superlite (exists) -> Path("/s/.superlite/worktree.json") holding {"path": "/r/.claude/worktrees/superlite-foo", "at": 1765170000}
  e.g. record_link(p) with resolve() = p/.superlite -> None, nothing written
  e.g. record_link(p) with resolve() = /s/.superlite missing -> None, nothing written
**Review Focus:** `test_ensure_from_main_writes_link_in_session_folder`; `test_ensure_inside_worktree_writes_no_link`; `test_unwritable_state_folder_keeps_ensure_output`
**Test code:** tests/scripts/test_worktree_link_1573.py builds a git repo with one commit in tmp_path (model on tests/scripts/test_worktree.py's repo fixture and how it calls `worktree.main` or runs the script) with `SUPERLITE_STATE_DIR` unset and the session's state folder chosen by `monkeypatch.setenv("SUPERLITE_STATE_DIR", <dir>)` where a case needs it:
- `test_ensure_from_main_writes_link_in_session_folder`: state folder `<tmp>/s/.superlite` (exists); `ensure foo` from the main checkout exits 0, stdout's last line is the worktree path P; `<tmp>/s/.superlite/worktree.json` parses to `{"path": P, "at": int}` with `at` within 5 s of `time.time()`; no other key.
- `test_ensure_again_rewrites_link`: a second `ensure bar` makes the link's path the bar worktree.
- `test_ensure_inside_worktree_writes_no_link`: cwd = P, `SUPERLITE_STATE_DIR` unset: exit 0, no `P/.superlite/worktree.json`.
- `test_missing_state_folder_writes_nothing`: `SUPERLITE_STATE_DIR=<tmp>/none/.superlite` (absent): exit 0, the folder is still absent.
- `test_unwritable_state_folder_keeps_ensure_output`: state folder made read-only (chmod 0o500; skip when running as root): stdout and exit code equal a run with a writable folder; stderr holds no traceback.
- `test_no_repo_writes_no_link`: ensure in a folder outside git (state `no-repo`): no worktree.json in the state folder.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS, 5 docs/tools.md `worktree` row: one sentence after "so the SDD Setup step can write `- start <sha>` to its progress.md": "`ensure` also records the printed worktree as `worktree.json` (`{"path", "at"}`) in the calling session's state folder when that folder exists and is not the worktree's own, so the post-compaction text finds an inline build (#1573)."
**Notes:** state.resolve returns a relative `Path(".superlite")` for a plain launch folder: make it absolute before comparing. Import `state` lazily inside `record_link`, as `main()` does.

## Section: compaction text

### T2 the post-compaction text names the inline build and its owed final review · Complexity 4 (O-1) · Est. context 48k
**Owns:** skills/subagent-driven-development/scripts/compact_text.py, hooks/session-start, docs/hooks.md, tests/scripts/test_compact_inline_1573.py, tests/scripts/test_session_start_inline_1586.py, tests/scripts/test_compact_text.py
**Components:** 2
**LOC owned:** 220
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** state.linked_worktree(top) -> bool (existing) · the worktree.json format in Global constraints (T1 writes it; tests write the file themselves)
**Produces:** compact_text.inline_lines(sd: Path) -> list[str]
  e.g. sd holds inline-flow.json {"flow": "tdd", "at": 1765170000}, worktree.json naming W (exists, branch superlite/foo), no metrics.jsonl, no design.md -> ["inline build: flow tdd since 2025-12-08 05:00 UTC; worktree W (branch superlite/foo)", "inline state: no design.md or review packet yet", "final review: owed, no superlite:final-reviewer finished since 2025-12-08 05:00 UTC; before a commit to the default branch, a push or a ship: save the design as .superlite/design.md, run sl plan_tools packet --inline --spec .superlite/design.md --base <start-sha>, then a fresh superlite:final-reviewer (a trivial change: say so and skip it)"]
  e.g. same, plus W/.superlite/design.md and a metrics.jsonl stop of superlite:final-reviewer at t = 1765173600000 -> line 2 "inline state: W/.superlite/design.md", line 3 "final review: superlite:final-reviewer finished at 2025-12-08 06:00 UTC"
  e.g. sd holds only orchestrator.json -> []
**Review Focus:** `test_inline_folder_gets_inline_block_not_no_run`; `test_fleet_stop_without_verdict_does_not_count`; `test_review_before_start_is_owed`; `test_run_folder_gets_no_inline_block`; `test_compact_hook_prints_inline_block`
**Test code:** tests/scripts/test_compact_inline_1573.py calls `compact_text.continuation(str(sd))` and `compact_text.inline_lines(sd)`; W is a `git init` repo with `git worktree add` W2 on branch `superlite/foo` (or a hand-made `.git` file `gitdir: <common>/worktrees/w2` with `HEAD` `ref: refs/heads/superlite/foo`):
- `test_inline_folder_gets_inline_block_not_no_run`: sd with orchestrator.json, inline-flow.json flow tdd, worktree.json naming W2: text holds "This session runs an inline build (no plan, fleet off)", "Inline build:", "flow tdd", the path W2, "(branch superlite/foo)", "final review: owed"; text lacks "No run is on record".
- `test_link_alone_is_an_inline_build`: only orchestrator.json and worktree.json naming W2: line 1 starts "inline build: flow not marked since".
- `test_link_to_missing_folder_is_no_build`: only orchestrator.json and worktree.json naming an absent path: `inline_lines` is [] and the text holds "No run is on record".
- `test_state_files_listed_from_worktree_then_folder`: W2/.superlite/design.md, W2/.superlite/review-packet.md and sd/review-packet-tests.md exist: line 2 is "inline state: " + those three paths joined by ", " in that order.
- `test_review_after_start_is_done`: metrics.jsonl in sd with a `superlite:final-reviewer` stop at `t = (at + 60) * 1000`: line 3 "final review: superlite:final-reviewer finished at <that time>".
- `test_review_in_worktree_metrics_counts`: the same stop line in W2/.superlite/metrics.jsonl instead: done.
- `test_review_before_start_is_owed`: stop at `t = (at - 60) * 1000`: owed.
- `test_fleet_stop_without_verdict_does_not_count`: `fleet:superlite:final-reviewer` stop after start with `last` "working": owed; with `last` "Verdict: APPROVED": done.
- `test_small_flow_names_package_review`: flow small: line 3 is "review: the small flow closes with its package review, no final review".
- `test_since_is_the_earlier_at`: marker at 2000, link at 1000: line 1 names the time of 1000.
- `test_corrupt_marker_and_metrics_never_raise`: inline-flow.json "{", metrics.jsonl with a non-JSON line: `continuation` returns text and does not raise.
- `test_run_folder_gets_no_inline_block`: `_sl(tmp_path)` from test_compact_text.py plus inline-flow.json: text holds "Run state:" and lacks "Inline build:".
- `test_instructions_name_inline_build`: `instructions()` holds "6. For an inline build" and stays under 1,500 characters.
tests/scripts/test_session_start_inline_1586.py runs hooks/session-start (model on tests/scripts/test_session_start.py's runner, bash from `shutil.which("bash")`, `SUPERLITE_STATE_DIR` pointing at sd):
- `test_compact_hook_prints_inline_block`: source compact, sd with inline-flow.json flow tdd and worktree.json naming W2: the JSON's additionalContext holds "Inline build:" and "final review: owed".
- `test_startup_removes_link_and_marker`: source startup with a session id: sd/worktree.json and sd/inline-flow.json are gone.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS, 5 docs/hooks.md: the `session-start` bullet adds one sentence ("With no plan, fleet off and no open batch, an inline build (`inline-flow.json`, or `worktree.json` from `sl worktree ensure` naming an existing folder) gets an inline block instead of the no-run text: flow and start, worktree and branch, its design and review packet files, and whether a superlite:final-reviewer finished since the start or the closing final review is owed (#1573, #1586).") and its startup sentence names `worktree.json` with `inline-flow.json`; the `pre-compact` bullet names item 6.
**Notes:** read the branch from files only: `<W>/.git` is a file `gitdir: <p>` (relative to W when not absolute) or a folder; `HEAD` `ref: refs/heads/<b>` gives b, a bare SHA gives its first 7 characters, any error omits ` (branch ...)`. Scan metrics.jsonl line by line and parse only lines holding `final-reviewer`. Refactor the existing per-line cap loop of `_state` into one helper both blocks use. hooks/session-start: extend the existing `rm -f "$SL_SD/inline-flow.json"` call, add no command.

### T3 worktree link fixes from the plan pass · Complexity 3 (O-1) · Est. context 35k
**Owns:** skills/subagent-driven-development/scripts/worktree.py, skills/subagent-driven-development/scripts/orchestrator.py, docs/tools.md, tests/scripts/test_worktree_link_1573.py, tests/scripts/test_orchestrator_end_link_1573.py
**Components:** 2
**LOC owned:** 120
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** worktree.record_link(path: Path) -> Path | None (T1) · jsonfile.write_atomic(path, data, *, mode=0o666, mkdir=True) -> None (existing) · state.Refused(SystemExit) (existing)
**Produces:** none (fixes T1's record_link; adds one unlink to orchestrator end)
**Review Focus:** `test_failed_replace_keeps_previous_link`; `test_task_tree_ensure_leaves_link`; `test_refused_state_folder_keeps_ensure_output`; `test_repeat_ensure_keeps_at`
**Test code:** in tests/scripts/test_worktree_link_1573.py (keep its fixtures):
- rename `test_ensure_inside_worktree_writes_no_link` to `test_ensure_inside_worktree_links_its_own_folder`: cwd = P, `SUPERLITE_STATE_DIR` unset: `P/.superlite/worktree.json` names P.
- `test_repeat_ensure_keeps_at`: the state folder holds `{"path": P, "at": 1000}`; `ensure foo` again (prints P): `at` stays 1000; `ensure bar` (prints Q): path Q, `at` within 5 s of now.
- `test_failed_replace_keeps_previous_link`: a previous link `{"path": "/old", "at": 5}`; monkeypatch `os.replace` in the module `jsonfile` uses to raise OSError; ensure exits 0, stdout's last line is P, the link's bytes are unchanged, and no `.worktree.json.*.tmp` file is left in the state folder.
- `test_task_tree_ensure_leaves_link`: a linked worktree added at `<repo>/.superlite/trees/t1` (below a `.superlite/` folder, so `_not_a_run` holds); ensure run there leaves the session link's bytes unchanged.
- `test_refused_state_folder_keeps_ensure_output`: monkeypatch `state.PLUGIN_SKILLS` to `<tmp>/plugin/skills` and set `SUPERLITE_STATE_DIR=<tmp>/plugin/skills/x/.superlite`; ensure in process (`worktree.main([...])` with capsys): exit 0, stdout's last line P, and stderr equal to the same call with the variable unset (no refusal line).
tests/scripts/test_orchestrator_end_link_1573.py:
- `test_end_removes_link_with_marker`: a run folder holding orchestrator.json, inline-flow.json and worktree.json; `orchestrator end` on it (model the call on the existing orchestrator end tests, grep `inline-flow.json` under tests/scripts): both files are gone.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS, 5 docs/tools.md: the `worktree` row's worktree.json sentence also says that the worktree's own `.superlite` gets the link too, a repeat ensure of the same worktree keeps the first `at`, and `orchestrator end` and a new session (startup, /clear) remove it.
**Notes:** `main()` calls `record_link(path)` only inside the `state != "no-repo" and not _not_a_run(path, None)` branch, after the make_run_folder try. `record_link`: drop the same-folder exception (the worktree's own `.superlite` gets the link too, plan pass astra-2); keep the old `at` when the existing link's `path` equals the new path and its `at` is an int; write through `jsonfile.write_atomic(link, text, mkdir=False)`; run `state.resolve(strict=False)` under `contextlib.redirect_stderr(io.StringIO())` and catch `(Exception, SystemExit)`, so a refusal neither prints nor ends ensure. orchestrator.py: next to `(sd / "inline-flow.json").unlink(missing_ok=True)` add the same for `worktree.json` with a `# O(1)` comment.

### T4 compaction text fixes from the plan pass · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/compact_text.py, hooks/session-start, hooks/pre-compact, docs/hooks.md, tests/scripts/test_compact_inline_1573.py, tests/scripts/test_session_start_inline_1586.py, tests/scripts/test_inline_compact_e2e_1573.py
**Components:** 2
**LOC owned:** 200
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** compact_text.inline_lines(sd: Path) -> list[str] (T2) · state.has_run(sd) -> bool (existing) · state.private_dir(sid) -> Path (existing)
**Produces:** none (fixes T2's inline block and the two hook gates)
**Review Focus:** `test_link_only_folder_passes_both_hooks`; `test_inline_read_inside_deadline`; `test_review_between_two_ats_is_owed`; `test_changes_requested_is_owed`; `test_ensure_then_compact_through_private_session_folder`
**Test code:** update tests/scripts/test_compact_inline_1573.py and test_session_start_inline_1586.py where a line changes, and add:
- `test_link_only_folder_passes_both_hooks`: sd holds only worktree.json naming W2: session-start (source compact) additionalContext holds "Inline build:"; pre-compact stdout holds "6. For an inline build".
- `test_link_to_gone_folder_hook_says_no_run`: only worktree.json naming an absent path: session-start output holds "No run is on record".
- `test_inline_read_inside_deadline`: monkeypatch `_STATE_LIMIT_S` to 0.2 and `inline_lines` to sleep 3 s; sd with orchestrator.json only: `continuation` returns in under 2 s and holds "Run `sl status` first".
- `test_owed_lines_fit_the_cap`: the owed case: every line of the block is at most 300 characters and the text holds "sl plan_tools packet --inline --spec .superlite/design.md --base <start-sha>" whole.
- `test_review_between_two_ats_is_owed`: link at 1000 and marker at 2000 with an approved stop at t = 1500000: owed; and marker at 1000, link at 2000, the same stop: owed. Line 1 names the time of 1000 in both.
- `test_changes_requested_is_owed`: in-process stop after the bound, last "Verdict: CHANGES_REQUESTED ...": the line starts "final review: owed, the superlite:final-reviewer at" and holds "requested changes".
- `test_stop_without_verdict_names_no_approval`: last "Reviewing the packet": the line holds "names no approval".
- `test_partial_approval_is_not_approved`: last "Verdict: APPROVED (partial: lines 3-9 not read)": not "approved at".
- `test_later_approval_wins`: CHANGES_REQUESTED at bound+60 s, "Verdict: APPROVED" at bound+120 s: "final review: approved at <time of bound+120>".
- `test_planned_worktree_link_is_ignored`: W2/.superlite/stable.json exists; sd holds orchestrator.json and the link: `inline_lines(sd)` is [].
- `test_inline_text_keeps_go_on`: the inline text holds "without asking for confirmation" and "do not start it again".
- `test_small_flow_names_package_review`: the line is "review: small flow: one superlite:package-reviewer on the diff closes it; a build that grew into a feature owes a fresh superlite:final-reviewer instead".
tests/scripts/test_inline_compact_e2e_1573.py, `test_ensure_then_compact_through_private_session_folder`: `SUPERLITE_HOME` set to `tmp_path / "slhome"`, session id S, a git repo R with one commit; bind S to `state.private_dir(S)` the way existing tests do (grep `private_dir` under tests/scripts), no orchestrator.json; run `worktree.py ensure foo` from R with `SUPERLITE_SESSION_ID=S` and `CLAUDE_PROJECT_DIR=R`: the private folder holds worktree.json; then hooks/session-start with input `{"session_id": S, "source": "compact", "cwd": R}`: additionalContext holds "Inline build:", the printed worktree path and "final review: owed"; then source clear: worktree.json is gone.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS, 5 docs/hooks.md: the `session-start` and `pre-compact` bullets say the compaction gate also passes on `worktree.json`, and the session-start bullet names the review lines (approved, owed with its next line, changes requested, no approval named, small flow).
**Notes:** hooks: `superlite_has_run || [ -f "$SL_SD/worktree.json" ]` at hooks/session-start:265 and hooks/pre-compact:21 (builtin test, no process; compact-nudge keeps its gate). compact_text: compute the inline lines inside `_state`'s worker thread when `_has_run` is False, so the 5 s limit covers them (a timeout keeps today's fallback); drop `_INLINE_LINE_MAX`, every line uses `_LINE_MAX`. The start on line 1 is the earliest `at` of marker and live link; a review counts only at or after the latest. A link whose worktree's `.superlite` holds a run marker (`state.has_run`) counts as no link. The newest counted stop at or after the bound decides: `Verdict: APPROVED` without `partial` gives `final review: approved at <T>`; `Verdict: CHANGES_REQUESTED` gives `final review: owed, the superlite:final-reviewer at <T> requested changes` and `next: fix its findings, then run a fresh superlite:final-reviewer before a commit to the default branch, a push or a ship`; any other gives `final review: a superlite:final-reviewer stopped at <T>, its reply's start names no approval; read its verdict before a commit to the default branch, a push or a ship`; none gives `final review: owed, no superlite:final-reviewer approved since <T of bound>` and `next: before a commit to the default branch, a push or a ship: save the design as .superlite/design.md, run sl plan_tools packet --inline --spec .superlite/design.md --base <start-sha>, then a fresh superlite:final-reviewer (a trivial change: say so and skip it)`. Inline text: `_PREFIX + "This session runs an inline build (no plan, fleet off); trust its state below over the summary. " + _GO_ON + "\n\nInline build:\n" + block`.

## Review Focus

Package worktree link and compaction text: app type CLI tool and hooks; categories file (atomic write, unwritable or missing folder, corrupt JSON, a link to a removed folder), state (marker and link from different times, a final review before or after the start, fleet stops without a verdict, a planned run folder that also holds a marker), encoding (control characters and over-long paths in lines, the 300 and 3,000 caps), protocol (the hook's JSON output and its fork count; ensure's stdout last line unchanged).
**Probe entry:** none (a CLI subcommand and a hook; the tests run them)

## Self-review

Coverage: #1573 is T1 (record) and T2 (read, inline block); #1586 is T2 (final review line). No placeholders. T1 and T2 share no file and have no edge: T2's tests write worktree.json themselves from the Global constraints format.
