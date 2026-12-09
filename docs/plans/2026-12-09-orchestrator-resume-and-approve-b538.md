# B538: resume releases a stale dispatch, approve counts an AskUserQuestion answer (#1697, #1700)

**Goal:** (1) `sl orchestrator resume` releases each task that was dispatched before the stop and left no checkpoint and no changed file, so a later plan edit of that task is no longer `FROZEN` (#1697); (2) an AskUserQuestion answer that picks an approve option is recorded as an approving human reply, so `sl orchestrator approve` accepts it (#1700, Max's decision: count it as approval).
**Architecture:** #1697: `orchestrator.resume` (after its pool prune) appends one ledger line `- resume: released <ids> ...` to `.superlite/progress.md` and drops those ids from `.superlite/sent.json`; `plan_tools.dispatched_tasks` reads the ledger in order and drops an id a later `resume: released` line names, until a later `unblocked: dispatched` line names it again. #1700: hooks/hooks.json registers `hooks/record-human-reply` on PostToolUse with matcher `AskUserQuestion`; the hook reads the answers object of that payload and scores the answer text with its existing veto, strong-phrase and short-reply rules.
**Tech stack:** Python 3 stdlib (scripts), Bash 3.2+ builtins (hook), pytest through `sl run_tests`.
**Spec:** issues #1697 and #1700; the Design section of this file.
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: hooks/record-human-reply, hooks/hooks.json, skills/subagent-driven-development/scripts/orchestrator.py, skills/subagent-driven-development/scripts/plan_tools.py, skills/subagent-driven-development/orchestrator.md, docs/hooks.md, docs/tools.md, commands/resume.md, and the new test files each task names. Never edit fleet*.py, run_tests.py, commit_task.py, run_archive.py, hooks/final-review-check, agents/checker.md, run-configs.json, skills/brainstorming/SKILL.md or any other file (other batches hold them).
- Ledger release line, exact: `- resume: released T2 T5 (dispatched, no checkpoint, no changes) at HH:MM:SS` (ids space-separated in plan order, local time). Parse regex: `^[-*+ ]*resume:\s*released\s+((?:[A-Z]{1,3}\d+[A-Za-z]?\s*)+)`.
- Human reply record shape stays `{"t": <epoch ms>, "approves": true|false, "text": "<first 160 chars>"}` (test_human_gate pins these three keys). An AskUserQuestion record's text is `[AskUserQuestion] ` followed by the answers joined with `; `.
- `NO_REPLY` in orchestrator.py stays byte-identical (tests/scripts/test_orchestrator.py:13 pins it).
- Standing note from main (follow it): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b538-orchestrator-resume-and-approve/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

#1697. Today `lint --stable` freezes every id in `plan_tools.dispatched_tasks` (ledger `- commit Tn` lines, ledger `unblocked: dispatched` lines, pool.json agents). A task dispatched before a park whose worker died with nothing done keeps its ledger dispatch line forever, so dropping its sent.json record alone does not help (R1: the id stays in `sent`, and stable.json's old block is the baseline). `resume` already computes the set "no checkpoint, no changed file" (`none` in `resume_lines`). New: `resume_lines` becomes a wrapper over `resume_report(sd, plan) -> (lines, none)`; after the prune, `resume` calls `release_stale(sd, none)`, which keeps the ids that `plan_tools.ledger_dispatched(sd)` names and `plan_tools.pool_tasks(sd)` does not, appends the release line, calls `plan_tools.drop_sent(sd, ids)` and returns the ids; `resume` prints `resume: released T2: dispatched before the stop, no checkpoint, no changes; its sent record is dropped, so a plan edit is no longer FROZEN; dispatch it again when ready` (ids joined by spaces) after the report. A later dispatch appends a new `unblocked: dispatched` line and `record_sent` writes a new record, so the task freezes again.

Ruling: release only after the prune and only when no other live session owns the run (`state.live_owner(sd)` empty); with a live owner `resume` stays read-only, as its pool prune does (because a live coordinator may still own that worker).
Ruling: a task a pool.json agent still lists (`tasks` or `current`) after the prune is never released (because a live worker may still write it).
Ruling: `dispatched_tasks` keeps commit lines and pool entries unconditional; a release line removes an id only from the set the earlier `unblocked: dispatched` lines built (because a committed task is never released and a live pool entry wins).
Ruling: `drop_sent` lives in plan_tools.py beside `record_sent` and uses the same `sent.json.lock` and temp-file replace (because both writers must share one lock); plan_tools.py is outside the brief's list but no started batch holds it.

#1700. The gate reads `.superlite/human-replies.jsonl`, which only the UserPromptSubmit hook writes; an AskUserQuestion answer is a tool result, never a prompt. Payload shape (R3; local transcript of a T3 Code session): PostToolUse stdin holds `hook_event_name`, `tool_name`, `tool_input` and `tool_response`; for AskUserQuestion `tool_response` is `{"questions": [...], "answers": {"<question text>": "<picked label or typed text>"}}`; a multi-select value may be a string of labels joined by `, ` or an array of labels. The hook, on `hook_event_name` PostToolUse with `tool_name` AskUserQuestion, takes the first `"answers"` object in the input, collects its values in order (a string as is; an array's strings joined by `, `), removes a trailing ` (Recommended)` from each value (case-insensitive), joins them with `; `, and scores that text exactly as a prompt (veto words block; a strong phrase or a short yes-word reply approves). Question text and option descriptions are never scored. No answers object, or no string value: nothing is recorded. Every other gate stays: fleet worker, t3-child, mode human and approved false.

Ruling: an answer is scored like a typed reply, so a picked `Yes` approves as a typed `yes` does (because Max ruled "count it as approval" and the record is written only while a human run waits for approval).
Ruling: several answers are scored as one text, so a veto word in any answer blocks (because a typed message is scored whole).
Ruling: `NO_REPLY` and `guard_judge.py`'s approval text stay as they are; orchestrator.md and docs/hooks.md name the new source (because the BLOCKED line is pinned and still right: the human replies approve).
Ruling: no text-form fallback (`Your questions have been answered: "Q"="A"`) is parsed (because every seen payload carries the answers object).

## Main diagram

```mermaid
flowchart LR
  R["orchestrator resume"] -->|"prune"| P[("pool.json")]
  R -->|"release line"| L[("progress.md")]
  R -->|"drop_sent"| S[("sent.json")]
  LS["lint --stable"] -->|"dispatched_tasks"| L
  LS --> P
  LS --> S
  Q["AskUserQuestion answer"] -->|"PostToolUse"| H["record-human-reply"]
  U["typed prompt"] -->|"UserPromptSubmit"| H
  H --> J[("human-replies.jsonl")]
  A["orchestrator approve"] --> J
```

## File structure

- skills/subagent-driven-development/scripts/plan_tools.py: `ledger_dispatched`, `pool_tasks`, `drop_sent`; `dispatched_tasks` built from them.
- skills/subagent-driven-development/scripts/orchestrator.py: `resume_report`, `release_stale`, `resume` prints the release line; docstring and the `REPLIES` comment name both hook events.
- tests/scripts/test_resume_releases_sent_1697.py (new): resume, ledger and lint tests.
- docs/tools.md, commands/resume.md: resume releases a stale dispatch.
- hooks/record-human-reply: PostToolUse AskUserQuestion branch.
- hooks/hooks.json: PostToolUse entry `AskUserQuestion`.
- tests/scripts/test_human_reply_question_tool_1700.py (new): hook and approve tests.
- docs/hooks.md, skills/subagent-driven-development/orchestrator.md: the gate's two sources.

## Task graph

```mermaid
flowchart LR
  T1[resume releases stale dispatch]
  T2[question tool approval]
  T3[safe release checks]
  T4[approval answer scope]
  %% taskgraph
  T1 -->|hard| T3
  T2 --> T4
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 resume releases a stale dispatch :t1, 0, 557s
  T3 resume releases only a task it can pr :t3, 557, 545s
  section lane 2
  T2 AskUserQuestion answer counts as appr :t2, 0, 552s
  T4 approval counts only an approve answe :t4, 552, 495s
```

critical path: T1 → T3 (18.4 min) · peak width 2 · predicted build 18.4 min · predicted total ≈ 37.5 min

## Section: resume

### T1 resume releases a stale dispatch · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/orchestrator.py, skills/subagent-driven-development/scripts/plan_tools.py, tests/scripts/test_resume_releases_sent_1697.py, docs/tools.md, commands/resume.md
**Components:** 2
**LOC owned:** 190
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** none (existing: plan_tools.dispatched_tasks, plan_tools.record_sent, orchestrator.resume_lines, pool.prune_file, state.live_owner)
**Produces:** plan_tools.ledger_dispatched(sl_dir: Path) -> set[str] · plan_tools.pool_tasks(sl_dir: Path) -> set[str] · plan_tools.drop_sent(sl_dir: Path, task_ids: list[str]) -> None · orchestrator.resume_report(sd: Path, plan: Path) -> tuple[list[str], list[str]] · orchestrator.release_stale(sd: Path, ids: list[str]) -> list[str]
**Review Focus:** `test_park_resume_edit_no_frozen`; `test_redispatch_freezes_again`; `test_pool_held_task_not_released`; `test_live_owner_releases_nothing`
**Test code:** tests/scripts/test_resume_releases_sent_1697.py; build the git checkout and plan as tests/scripts/test_orchestrator_resume_384.py `repo()` does, and lint as tests/scripts/test_lint_frozen_sent_1315.py does (`lint --stable`, `record_sent`, a `**Notes:**` line added to a block as the edit):
- `test_park_resume_edit_no_frozen`: plan T1, T2; first `lint --stable`; ledger `- unblocked: dispatched T1 T2` plus `- commit T1 <HEAD sha>`; `record_sent` for T1 and T2; no pool.json; no changed file. `sl orchestrator resume --plan P` exits 0, prints a line starting `resume: released T2:`; progress.md's last line matches the release line format with ids `T2`; sent.json keeps T1 and has no T2. Add a Notes line to T2, `lint --stable`: no `FROZEN:` in stdout; add a second Notes line, lint again: still no `FROZEN:`.
- `test_checkpointed_task_stays_frozen`: same setup, after resume add a Notes line to T1: lint prints `FROZEN: T1 block changed after dispatch`.
- `test_changed_task_not_released`: T2's Owns file has an uncommitted edit: resume prints no `released` line, sent.json keeps T2, a T2 edit gives `FROZEN: T2`.
- `test_never_dispatched_task_not_released`: ledger dispatches only T1 (committed): resume prints no `released` line and appends nothing to progress.md.
- `test_pool_held_task_not_released`: pool.json with one agent whose `current` is `T2`: `orchestrator.release_stale(sd, ["T2"])` returns `[]`, progress.md and sent.json unchanged.
- `test_live_owner_releases_nothing`: `state.live_owner` monkeypatched to return `"other"`: `orchestrator.resume(sd, str(plan))` returns 0, prints no `released` line, sent.json keeps T2.
- `test_redispatch_freezes_again`: after the release, append `- unblocked: dispatched T2` and `record_sent` T2, add a Notes line to T2: lint prints `FROZEN: T2`.
- `test_dispatched_tasks_reads_ledger_in_order`: ledger `- unblocked: dispatched T1 T2`, `- resume: released T2 (dispatched, no checkpoint, no changes) at 10:00:00`: `plan_tools.dispatched_tasks(sd) == {"T1"}`; append `- unblocked: dispatched T2`: `{"T1", "T2"}`; a `- commit T3 abc1234` line plus `- resume: released T3 ...`: T3 stays in the set.
- `test_drop_sent_keeps_others_and_tolerates_missing`: sent.json `{"T1": {...}, "T2": {...}}`, `drop_sent(sd, ["T2", "T9"])` leaves exactly T1's record; with no sent.json, `drop_sent` creates nothing and raises nothing.
- `test_resume_lines_unchanged`: `orchestrator.resume_lines(sd, plan) == orchestrator.resume_report(sd, plan)[0]`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS (also `sl run_tests --fast` on tests/scripts/test_orchestrator_resume_384.py, test_orchestrator_resume_459.py, test_lint_frozen_sent_1315.py, test_send_records_block_1315.py, test_batching.py, test_stable_split.py).
**Notes:** `release_stale` returns ids in plan order as given; it writes nothing when no id qualifies. `drop_sent` never raises (a failure prints `drop_sent: <error>` to stderr, as `record_sent` does). In orchestrator.py also change the docstring's `(written only by the UserPromptSubmit hook, one` to `(written only by hooks/record-human-reply: on UserPromptSubmit per human prompt and on PostToolUse per AskUserQuestion answer, one` and the `REPLIES` comment to `# written only by hooks/record-human-reply | O(1)`; the docstring's resume line names the release. docs/tools.md `orchestrator` row and commands/resume.md step 1 gain one sentence each: resume releases a task dispatched before the stop with no checkpoint and no changed file (ledger line, sent record dropped), so a plan edit of it is no longer FROZEN. Every new line keeps its `# O(...)` comment.

## Section: approval gate

### T2 AskUserQuestion answer counts as approval · Complexity 4 (O-1) · Est. context 42k
**Owns:** hooks/record-human-reply, hooks/hooks.json, tests/scripts/test_human_reply_question_tool_1700.py, docs/hooks.md, skills/subagent-driven-development/orchestrator.md
**Components:** 2
**LOC owned:** 170
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** none (existing: hooks/record-human-reply scoring, orchestrator approve)
**Produces:** none (hook; the record shape is in Global constraints)
**Review Focus:** `test_pick_approve_option_records_approval`; `test_veto_in_any_answer_blocks`; `test_question_text_not_scored`; `test_approve_accepts_question_tool_answer`; `test_escaped_quote_in_answer`
**Test code:** tests/scripts/test_human_reply_question_tool_1700.py; set up the project and run the hook as tests/scripts/test_human_gate.py does (`reply(proj, None, raw=...)`, `lines(proj)`), with a payload helper `ask(answers, questions=None, event="PostToolUse", tool="AskUserQuestion")` that builds `{"hook_event_name", "cwd", "tool_name", "tool_input": {"questions": [...]}, "tool_response": {"questions": [...], "answers": answers}, "tool_use_id": "toolu_1"}` with `json.dumps`:
- `test_pick_approve_option_records_approval`: answers `{"Approve the review plan?": "Approve (Recommended)"}`: one line, approves true, text `[AskUserQuestion] Approve`.
- `test_pick_change_option_records_no_approval`: `"Change the plan"`: one line, approves false.
- `test_question_text_not_scored`: question `Approve the plan, or change it?` with option descriptions holding `not` and `but`, answer `Yes`: approves true.
- `test_veto_in_any_answer_blocks`: answers `{"Q1": "Approve", "Q2": "Postgres, not SQLite"}`: approves false, text `[AskUserQuestion] Approve; Postgres, not SQLite`.
- `test_multiselect_array_answer`: `{"Q": ["Approve", "Ship it"]}`: approves true, text `[AskUserQuestion] Approve, Ship it`.
- `test_typed_other_answer`: `{"Q": "looks good, go ahead"}`: approves true.
- `test_short_yes_word_with_recommended_suffix`: `{"Q": "Go (Recommended)"}`: approves true.
- `test_escaped_quote_in_answer`: `{"Q": "Approve \"as is\""}`: approves true; the jsonl line parses and its text is `[AskUserQuestion] Approve "as is"`.
- `test_other_tool_or_event_ignored`: PostToolUse with tool_name `Bash`, and PreToolUse with tool_name `AskUserQuestion`: no line.
- `test_no_answers_records_nothing`: tool_response `{"questions": [...]}` and a truncated payload (cut after `"answers": {`): exit 0, no line, empty stderr.
- `test_inactive_states_record_nothing`: mode ai, and mode human with approved true: no line.
- `test_approve_accepts_question_tool_answer`: `sl orchestrator set human`, write a review plan file, run the hook with an approve answer, then `sl orchestrator approve --review <file> --plan <sd>` exits 0; without the hook run it exits 3.
- `test_hooks_json_registers_question_tool`: hooks.json PostToolUse holds an entry with matcher `AskUserQuestion` whose command runs `hooks/record-human-reply`; UserPromptSubmit's first hook is still record-human-reply.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS (also `sl run_tests --fast` on tests/scripts/test_human_gate.py, tests/scripts/test_record_human_reply_stdin_489.py, tests/scripts/test_hooks_contract.py, tests/scripts/test_orchestrator.py).
**Notes:** builtins only (the hook's header rule; no new external process: reuse the existing `tr` call for lowercase); Bash 3.2 compatible. Parse the answers object with a `[[ =~ ]]` loop over `"key": value` pairs after the first `"answers"[[:space:]]*:[[:space:]]*\{`, decoding each string with the same rules as `jstr`; stop at the closing `}`; an unparsable pair ends the loop. The T3 banner check stays on the prompt path only. Update the hook's header comment (both events). docs/hooks.md: the `record-human-reply` lines name the PostToolUse AskUserQuestion source. orchestrator.md: the `approve` bullet names both sources; the hard rule keeps asking in plain text and replaces "never with AskUserQuestion, because the typed reply is what the hook verifies" with "an AskUserQuestion answer whose picked option approves (such as `Approve`) counts as the reply too (#1700)".

## Section: plan pass follow-ups

The astra and sol plan pass (`.superlite/opinions/plan-1.json`) found gaps in the dispatched T1 and T2; their blocks stay frozen, so these two tasks fix them.

Ruling: an AskUserQuestion pair counts as approval only when its answer passes the scorer and its question or its answer names approval (`approv`, `genehmig`, `freigeb`, `freigabe`, `lgtm`, any case); a veto word in any answer still blocks the whole set (because an unrelated `Yes` after the review plan must not open the build, and Max's decision names an answer "that picks an approve option").
Ruling: the hook reads only the `answers` object inside `tool_response`, and only when that object closes with `}` after its last pair (because `tool_input` may carry hook-supplied answers and a cut payload may drop a later veto).
Ruling: resume releases a task only when the pool prune succeeded, the selected plan is the run's plan (stable.json `plan`), the task has no `**Repo:**` line, no file it owns or lists in Also-touches changed, no pool agent or live fleet worker holds it, and its sent record was dropped first (because each gap lets a task with live or unseen work lose its freeze).
Ruling: a dead worker's uncollected task tree does not keep a task frozen (because nothing of it reached the run; a new dispatch starts the task again).
Ruling: the plain-text approval ask stays the default in review-plan.md, brainstorming and orchestrator.md; only the false claim "an AskUserQuestion answer does not count" changes (because the pinned wording and the plain-text summary stay right).

### T3 resume releases only a task it can prove idle · Complexity 4 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/orchestrator.py, skills/subagent-driven-development/scripts/plan_tools.py, tests/scripts/test_resume_releases_sent_1697.py
**Components:** 2
**LOC owned:** 140
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** orchestrator.release_stale(sd: Path, ids: list[str]) -> list[str] (T1) · plan_tools.drop_sent(sl_dir: Path, task_ids: list[str]) -> None (T1) · orchestrator.resume_report(sd: Path, plan: Path) -> tuple[list[str], list[str]] (T1)
**Produces:** plan_tools.drop_sent(sl_dir: Path, task_ids: list[str]) -> bool · orchestrator.release_stale(sd: Path, ids: list[str], plan: Path) -> list[str]
**Review Focus:** `test_failed_prune_releases_nothing`; `test_other_plan_releases_nothing`; `test_busy_fleet_worker_not_released`; `test_drop_failure_writes_no_release_line`; `test_dead_worker_task_released_and_offered`
**Test code:** add to tests/scripts/test_resume_releases_sent_1697.py (keep its existing tests green):
- `test_failed_prune_releases_nothing`: corrupt pool.json (`{`): resume exits 0, prints the report and a `pool: not pruned:` line, no `released` line, progress.md and sent.json unchanged.
- `test_other_plan_releases_nothing`: a second plan file in the same checkout with its own T2 (other Owns, clean); `sl orchestrator resume --plan <second plan>`: no `released` line, sent.json keeps T2, and one line `resume: nothing released: <second plan> is not the run's plan <stable.json plan>`.
- `test_external_task_not_released`: T2 has a `**Repo:**` line (copy its form from an existing external-task test): no `released` line.
- `test_also_touches_edit_not_released`: T2 lists `**Also-touches:** src/pkg/t1.py`, that file has an uncommitted edit, T2's Owns are clean: no `released` line.
- `test_busy_fleet_worker_not_released`: fleet.json with worker `W9` state `busy`, task `T2`, empty pool: `release_stale(sd, ["T2"], plan)` returns `[]`.
- `test_drop_failure_writes_no_release_line`: monkeypatch `plan_tools.drop_sent` to return False: `release_stale` returns `[]`, progress.md gains no line, resume prints `resume: not released T2: its sent record could not be dropped`.
- `test_drop_sent_returns_status`: `drop_sent` returns True on success and with no sent.json, False when the replace fails (monkeypatch `os.replace` to raise OSError), and the sent.json bytes stay as before on failure.
- `test_dead_worker_task_released_and_offered`: pool.json holds an in-process agent of another session with `current: "T2"` (the prune removes it as `not this session`); resume releases T2; `lint --stable` then lists T2 on its `DISPATCH NOW:` line and an edit of T2 gives no `FROZEN:`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS (also `sl run_tests --fast` on tests/scripts/test_orchestrator_resume_384.py, test_orchestrator_resume_459.py, test_lint_frozen_sent_1315.py, test_send_records_block_1315.py, test_batching.py, test_stable_split.py, test_fleet_for_dispatch.py).
**Notes:** `resume` passes `release_stale` only when its prune printed no `not pruned` line and raised nothing. Order inside `release_stale`: filter, `drop_sent` (False: print the not-released line, return `[]`), then append the ledger line. The changed-file check of a release candidate covers `t.owns` plus the task's Also-touches entries (plan_tools parses them; find the attribute); a task with a `**Repo:**` line is never a candidate. A live fleet worker is one in `.superlite/fleet.json` `workers` whose `state` is not `stopped` and whose `task` names the id (a comma list too); read the file as JSON, never import fleet.py. The plan check compares resolved paths; no stable.json `plan`: release nothing. Keep every `# O(...)` comment.

### T4 approval counts only an approve answer from tool_response · Complexity 3 (O-1) · Est. context 36k
**Owns:** hooks/record-human-reply, tests/scripts/test_human_reply_question_tool_1700.py, skills/subagent-driven-development/orchestrator.md, docs/hooks.md, skills/writing-plans/review-plan.md
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** none (existing: T2's PostToolUse branch in hooks/record-human-reply)
**Produces:** none (hook)
**Review Focus:** `test_unrelated_yes_does_not_approve`; `test_tool_input_answers_ignored`; `test_cut_answers_record_nothing`
**Test code:** add to tests/scripts/test_human_reply_question_tool_1700.py (keep its existing tests green; change only the cases the new rule changes, and say which):
- `test_unrelated_yes_does_not_approve`: answers `{"Should I add a cache?": "Yes"}`: one line, approves false.
- `test_yes_to_approval_question_approves`: `{"Approve the review plan?": "Yes"}` and `{"Genehmigst du den Plan?": "Ja"}`: approves true each.
- `test_approve_label_to_neutral_question_approves`: `{"How do we go on?": "Approve (Recommended)"}`: approves true.
- `test_mixed_pairs`: `{"Add a cache?": "Yes", "Approve the review plan?": "Approve"}`: approves true; `{"Add a cache?": "No", "Approve the review plan?": "Approve"}`: approves false (veto).
- `test_tool_input_answers_ignored`: tool_input `answers` `{"Approve?": "Approve"}`, tool_response answers `{"Approve?": "Change the plan"}`: approves false, text `[AskUserQuestion] Change the plan`; tool_input answers only, none in tool_response: no line.
- `test_cut_answers_record_nothing`: a raw payload cut right after the first complete pair of a two-pair answers object (`..."answers": {"Approve?": "Approve", "Q2": "no`): exit 0, no line.
- `test_cli_flow_unrelated_yes_blocks_approve`: set human, write the review, hook with `{"Add a cache?": "Yes"}`: `sl orchestrator approve --review <file>` exits 3; then hook with `{"Approve the review plan?": "Yes"}`: exits 0.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS (also `sl run_tests --fast` on tests/scripts/test_human_gate.py, tests/scripts/test_record_human_reply_stdin_489.py, tests/scripts/test_hooks_contract.py, tests/scripts/test_orchestrator.py, tests/regression/test_brainstorming_bounded_approval_1510.py, tests/scripts/test_review_plan_doc_851.py, tests/scripts/test_writing_plans_split_684.py).
**Notes:** find `"tool_response"[[:space:]]*:` first and search `"answers"` only after it. Score per pair: a pair approves when its answer passes the existing veto-free strong or short tier and its question or answer matches the approval words of the Ruling above; the record approves when one pair approves and no answer holds a veto word. Keep at most the one `tr` process the hook runs today (fold case for the approval words with `shopt -s nocasematch` or by lowercasing once). The recorded text stays `[AskUserQuestion] ` plus all answers joined with `; `. review-plan.md step 2: replace "(the hook checks your typed reply; an AskUserQuestion answer does not count)" with "(the hook checks your typed reply; an AskUserQuestion answer counts only when its question or picked option names approval)"; if tests/scripts/fixtures/rules_684/writing_plans.txt mirrors that line and a test compares them, update it with `commit_task --also`. orchestrator.md hard rule and docs/hooks.md: name the approval-word condition.

## Review Focus

App type: CLI tools and a shell hook; no runnable app. Categories: state (ledger order, release vs redispatch), protocol (hook payload parsing, escaping), concurrency (sent.json lock shared with record_sent). Probe entry: none (no runnable entry; the tests drive `sl` and the hook through subprocess).

## Self-review

Coverage: #1697 by T1 (its Done-when is `test_park_resume_edit_no_frozen`), #1700 by T2. No placeholders. T1 and T2 share no file and no edge. Each task names its tests with inputs and outputs.
