# Superlite: backlog intake, status and file ownership (B399: #1294, #1298, #1306, #1308, #1316)

**Goal:** a lead brief splits files of started batches from files of later, unstarted ones, which the lead may edit (#1294); a pinned issue of a shipped batch is planned again (#1298); backlog reads issues from `origin`'s repository, not gh's default (#1306); `backlog status` names a running lead that stopped or wrote question.json (#1308); a triage proposal with a JSON syntax error names the error and its position (#1316).
**Architecture:** `backlog_brief.lead_brief` splits `ctx["owned"]` by state; `backlog_intake.split_shipped` keeps pinned shipped issues; `backlog.origin_slug` names the repo for `gh repo view` and every REST path; `backlog_state.status_lines` reads each running batch's question.json and the lead's stop record; `backlog_checks.proposal_error` names a broken block for `backlog._triage` and `_read_proposal`.
**Tech stack:** Python 3.10+ stdlib, pytest through `sl run_tests`.
**Spec:** this file, section Design; issues #1294 #1298 #1306 #1308 #1316.
**Detail:** contracts
**Target-min:** 11
**Wave0:** none
**Worktree:** none
**Coverage:** off
**Max chars:** 26000

Global constraints:
- Every new or changed code line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment the existing lines carry.
- Files you may edit: only your task's Owns. Never edit backlog_ship.py, backlog_run.py, fleet*.py, SKILL.md, backlog-main.md, commands/, docs/tools.md or a version file. Existing tests stay green; an existing test file changes only when your task Owns it. An existing test whose verdict your change flips outside your Owns: stop and report NEEDS_CONTEXT with the test, the command and both verdicts.
- Verify with `sl run_tests --fast <your test files> <the Notes' Also run files> --task Tn --background`, then its `wait:` line in the foreground.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b399-backlog-intake-status-ownership/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

LAYERS: unit, headless

## Design

Ruling: #1294 (main's ruling: a running lead may edit files that only unstarted batches also list, and notes it in notes.md): a batch is started when its state is running, needs_decision or parked (each has a worktree and maybe work; any other non-planned state counts as started too), unstarted when planned. The lead brief's one `Files other open batches own:` line becomes two lines: `Files other started batches hold: <B> (<state>) <files>; ...` (or `none.`) always, and `Files later, unstarted batches list (yours to edit when your issues need it; name each such file in .superlite/notes.md): <B> (planned) <files>; ...` only when one exists.
Ruling: #1294 (lead's): ROOT_DOC_RULE and the backlog.md Lead bullet say the same: a file no other started batch holds (a shared root doc, or a file only later, unstarted batches list) is the lead's to edit and to name in notes.md; one another started batch holds is a follow-up. docs/fleet.md:132 still names the old line `Files other open batches own`; B398 (running) holds docs/fleet.md, so that wording change is a notes.md follow-up.
Ruling: #1298 (main's ruling: only when pinned): `split_shipped` keeps an issue a shipped batch names when it is pinned, with `already shipped?: #N in B<id> (PR #M): planned anyway (pinned); sl backlog skip N drops it`; unpinned it stays `already shipped: ...: not planned again`. A batch's `open_issues` list plans nothing by itself (main ruled pinning the only route).
Ruling: #1306 (lead's): `origin_slug(root)` reads `git -C root remote get-url origin` and returns `owner/repo` only for a github.com URL (https, ssh, scp form, with or without user info and `.git`); anything else (no origin, a local path, `file://`, another host) is None and keeps today's calls. `cmd_plan` runs `gh repo view <slug> --json ...` when a slug exists and builds every REST path from the answer's `nameWithOwner` (`repos/<nameWithOwner>/issues...`); an empty `nameWithOwner` keeps the `{owner}/{repo}` placeholder. The graphql reads and backlog_ship already take that stored repo.
Ruling: #1308 (lead's): a running row's next column is `lead <W> stopped with question.json: run sl backlog wait` when `<worktree>/.superlite/question.json` has an mtime at or after the batch's `since` (backlog wait's own freshness rule), else `lead <W> stopped: run sl backlog wait` when `status_lines` gets main's state folder and `fleet_io.latest_stop(sd, lead, since)` returns a record that is not a held background stop (`fleet_io.waiting_bg`), else `sl backlog wait`. A read error keeps `sl backlog wait`. `cmd_status` passes `sd=_root() / ".superlite"`.
Ruling: #1316 (lead's): `proposal_error(text)` returns `str(e)` of the JSONDecodeError of the last fenced json block that mentions `"batches"` and does not parse, None when any block parses to a proposal; with no fenced block, a text starting with `{` counts as the block. `_triage` then ends `BLOCKED: proposal block is not valid JSON: <error>; repair it in <report path> and run sl backlog plan --proposal <report path>`, `_read_proposal` ends `BLOCKED: proposal <f> is not valid JSON: <error>`. No worker re-ask (the issue's optional part; the message names the repair route).
Ruling: tests for every task are new files plus the pinned tests each task Owns; none of them is listed by an open batch.
Ruling: accept predicted 35.9 min - T3 and T6 share backlog.py and T6 runs T4's and T5's code - a few minutes of wall time.

```mermaid
flowchart LR
  OWN["ctx owned: open_batches"] --> BRIEF["lead_brief: started vs later lines"]
  ORIGIN["git remote origin"] --> SLUG["origin_slug"] --> VIEW["gh repo view slug"] --> REST["repos/nameWithOwner/issues"]
  REST --> SPLIT["split_shipped: pinned shipped kept"]
  TRI["triage report"] --> PROP["proposal_from / proposal_error"] --> PLAN["plan or BLOCKED with error"]
  Q["worktree question.json, stop record"] --> STATUS["status_lines next column"]
```

## File structure

- `skills/subagent-driven-development/scripts/backlog_brief.py`: brief ownership lines, ROOT_DOC_RULE (T1).
- `skills/subagent-driven-development/backlog.md`: rule wording (T1).
- `skills/subagent-driven-development/scripts/backlog_intake.py`: pinned shipped issues (T2).
- `skills/subagent-driven-development/scripts/backlog.py`: origin slug and REST paths (T3); status passes sd, proposal errors printed (T6).
- `skills/subagent-driven-development/scripts/backlog_state.py`: running-row hints (T4).
- `skills/subagent-driven-development/scripts/backlog_checks.py`: proposal_error (T5).

```mermaid
flowchart LR
  T1[brief ownership lines]
  T2[pinned shipped issues]
  T3[origin repo slug]
  T4[status lead hints]
  T5[proposal JSON error]
  T6[status and proposal wiring]
  %% taskgraph
  T3 --> T6
  T4 --> T6
  T5 --> T6
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T3 origin repo slug :t3, 0, 609s
  T6 status and proposal wiring :t6, 609, 555s
  section lane 2
  T1 brief ownership lines :t1, 0, 603s
  section lane 3
  T4 status lead hints :t4, 0, 558s
  section lane 4
  T2 pinned shipped issues :t2, 0, 555s
  section lane 5
  T5 proposal JSON error :t5, 0, 552s
```

critical path: T3 → T6 (19.4 min) · peak width 5 · predicted build 19.4 min · predicted total ≈ 35.9 min (target ✗ 11.0)

## Backlog scripts

**Probe entry:** none (CLI scripts; every case is a named test in its task)
Review Focus: cli; state (started vs planned batches, pinned vs unpinned, fresh vs stale question.json), error (JSON syntax error, missing origin, unreadable stop records), security (origin URL parsing is untrusted text).

### T1 brief ownership lines · Complexity 3 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/backlog_brief.py, skills/subagent-driven-development/backlog.md, tests/scripts/test_backlog_brief_owned_1294.py, tests/scripts/test_backlog_brief_b89.py, tests/scripts/test_backlog_brief_602.py, tests/scripts/test_backlog_docs_b89.py, tests/scripts/fixtures/rules_684/backlog.txt
**Components:** 2
**LOC owned:** 90
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Produces:** backlog_brief.lead_brief(batch, ctx) with ctx["owned"] [{"id": "B2", "state": "planned", "files": ["b.py", "c.py"]}, {"id": "B3", "state": "running", "files": ["d.py"]}] for batch B1 -> lines `Files other started batches hold: B3 (running) d.py.` then `Files later, unstarted batches list (yours to edit when your issues need it; name each such file in .superlite/notes.md): B2 (planned) b.py, c.py.` · backlog_brief.STARTED_LINE = "Files other started batches hold: " · backlog_brief.LATER_LINE = "Files later, unstarted batches list (yours to edit when your issues need it; name each such file in .superlite/notes.md): "
**Review Focus:** `test_started_and_later_split` (the Produces example, in that order, right after the `Files this batch may touch` line or the append-only line); `test_only_planned_others` (`Files other started batches hold: none.` then the later line with B2); `test_no_planned_no_later_line` (only B3 running: no `Files later` text); `test_parked_and_needs_decision_count_as_started` (B4 parked, B5 needs_decision both on the started line); `test_append_only_marker_kept` (a later batch's append-only file shows `(append-only)` as today); `test_no_owned_key_no_lines` (ctx without "owned": neither line); `test_root_doc_rule_names_later_batches` (ROOT_DOC_RULE contains "only later, unstarted batches list" and "another started batch holds it"); `test_lead_bullet_names_started_and_later` (backlog.md `## Lead` section holds "Files other started batches hold" and "later, unstarted").
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- backlog_brief.py:397-400 builds today's one line from `ctx["owned"]` minus the batch itself, via `_files(o)`; split `rest` by state (planned vs everything else) and keep each part's id order.
- ROOT_DOC_RULE (backlog_brief.py:21), new text: "A file your issues need outside this list is never dropped: if no other started batch holds it (a shared root doc such as CLAUDE.md, AGENTS.md or README.md too, and a file only later, unstarted batches list), edit it and name it in .superlite/notes.md; if another started batch holds it, write the needed change into .superlite/notes.md as a follow-up."
- backlog.md:11 first two sentences become: "- Your brief lists the files your batch may touch, the files other started batches (running, needs_decision, parked) hold (`Files other started batches hold`) and the files later, unstarted (planned) batches list (`Files later, unstarted batches list`). A file your issues need that no other started batch holds (a shared root doc such as CLAUDE.md, AGENTS.md or README.md too, and a file only later, unstarted batches list) is yours: edit it and name it in notes.md, and the later batch picks the change up from main (#1294); one another started batch holds goes into notes.md as a follow-up, never dropped." The rest of the bullet stays byte for byte.
- Never edit docs/fleet.md (B398, running, holds it); test_docs_b95_fleet.py stays green as it is.
- Update the pinned copies: test_backlog_docs_b89.py BULLET, fixtures/rules_684/backlog.txt line 13 (split into the new sentences as test_backlog_rules_split_684's splitter cuts them), test_backlog_brief_b89.py and test_backlog_brief_602.py expected lines.
- Also run: tests/scripts/test_backlog_rules_split_684.py tests/scripts/test_backlog_brief_jira_208.py tests/scripts/test_backlog_brief_563.py tests/scripts/test_docs_b95_fleet.py tests/scripts/test_backlog_docs_b89.py tests/scripts/test_backlog_brief_b89.py tests/scripts/test_backlog_brief_602.py

### T2 pinned shipped issues · Complexity 2 (O-1) · Est. context 35k
**Owns:** skills/subagent-driven-development/scripts/backlog_intake.py, tests/scripts/test_backlog_intake_pinned_1298.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Produces:** backlog_intake.split_shipped(trusted, batches, merged, pin) (unchanged signature) e.g. issue 5 open, batch B7 shipped issues [5] pr 608, pin [5] -> kept [issue 5], dropped [], lines ["already shipped?: #5 in B7 (PR #608): planned anyway (pinned); sl backlog skip 5 drops it"]; pin [] -> unchanged (`already shipped: #5 in B7 (PR #608): not planned again`, issue dropped)
**Review Focus:** `test_pinned_shipped_issue_kept` (the Produces example); `test_pinned_shipped_without_pr` (B7 with no pr: `already shipped?: #5 in B7: planned anyway (pinned); sl backlog skip 5 drops it`); `test_unpinned_shipped_still_dropped`; `test_pinned_reopened_shipped_keeps_reopened_line` (reopened wins: one `reopened:` line, no `already shipped?:`); `test_pinned_shipped_and_busy` (a busy hit on a pinned shipped issue: kept, `in progress?:` line then `already shipped?:` line); `test_plan_add_pins_shipped_issue` (end to end: `sl backlog plan --issues 5 --add` with B7 shipped naming #5 plans #5 in a new batch, prints the `already shipped?:` line, exit 0; model the harness on tests/scripts/test_backlog_plan_pin_433.py and tests/scripts/test_backlog_cli.py's `bk` fixture, copied, not imported from a file another task owns).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- backlog_intake.py:79 `gone` drops `n in shipped` even when pinned; make it `(n in shipped or n in merged) and n not in pin`, and add the pinned-shipped branch before the plain `elif n in shipped:` (line 96), shaped like the merged-and-pinned branch at :101-103 (same `_clean`, `pr` text and `_plain` skip hint as the shipped line).
- Update the module docstring line that says a shipped issue is not planned again, if any.
- If the end-to-end test finds another refusal of the pinned shipped issue in backlog.py or backlog_checks.py, stop and report NEEDS_CONTEXT with the line (T3 and T5 own those files).
- Also run: tests/scripts/test_backlog_intake.py tests/scripts/test_backlog_plan_in_progress_813.py tests/scripts/test_backlog_plan_pin_433.py

### T3 origin repo slug · Complexity 4 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/backlog.py, tests/scripts/test_backlog_origin_1306.py, tests/scripts/test_backlog_plan_pin_433.py, tests/scripts/test_backlog_plan_empty_1148.py
**Components:** 2
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Produces:** backlog.origin_slug(root: Path) -> str | None, e.g. origin `git@github.com:me/fork.git` -> "me/fork"; `https://github.com/me/fork` -> "me/fork"; `ssh://git@github.com/me/fork.git` -> "me/fork"; `https://tok@github.com/me/fork.git/` -> "me/fork"; `/srv/git/fork.git` -> None; `file:///srv/fork.git` -> None; `https://gitlab.com/me/fork.git` -> None; no origin remote -> None · backlog.read_issue(n: int, repo: str = "") -> tuple (REST path `repos/<repo>/issues/<n>`, `repos/{owner}/{repo}/issues/<n>` when repo is "") · backlog.probe_new(top: int, limit: int = PROBE_LIMIT, repo: str = "") -> tuple[list, list[str]] · backlog.pinned_issues(issues, nums, missing=None, repo: str = "") -> list
**Review Focus:** `test_origin_slug_forms` (each Produces example); `test_origin_slug_rejects_odd_names` (`https://github.com/me/../x` and `git@github.com:me/fo;rk.git` -> None: owner and name must match `[A-Za-z0-9_.-]+`, not `.` or `..`); `test_plan_views_origin_repo` (a git repo with origin `git@github.com:me/fork.git` and remote upstream `git@github.com:up/base.git`: the fake gh sees `["repo", "view", "me/fork", "--json", ...]` and the open-issue list path `repos/me/fork/issues?state=open&per_page=100`); `test_plan_pin_reads_by_number_on_origin` (`plan --issues 9` with #9 missing from the list reads `repos/me/fork/issues/9`); `test_plan_without_origin_keeps_default` (no origin: `["repo", "view", "--json", ...]` as today, paths from the fake's nameWithOwner "o/r"); `test_probe_uses_repo` (probe_new(3, 2, "me/fork") asks `repos/me/fork/issues/4` and `/5`).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- Calls today: backlog.py:162 (read_issue), :219 (probe_new), :243 (pinned_issues -> read_issue), :614 (`gh repo view`), :629 (open-issue list), :643 (probe_new). In cmd_plan compute `repo = info.get("nameWithOwner") or ""` once after :614 and pass it down; :664/:691/:773 keep using nameWithOwner.
- origin_slug: run `git -C <root> remote get-url origin` with a timeout (10 s), capture output; any failure, non-zero exit or empty output -> None. Host must be exactly `github.com` (case-insensitive) after dropping user info; strip one trailing `/` and one `.git`.
- Update test_backlog_plan_pin_433.py (DIRECT regex and the two asserted `repos/{owner}/{repo}/issues/4` paths: they become `repos/o/r/issues/4` where cmd_plan is the caller, and stay the placeholder where read_issue is called with no repo) and test_backlog_plan_empty_1148.py likewise.
- Update backlog.py's module docstring once: "plan reads issues from origin's repository (#1306)".
- Also run: tests/scripts/test_backlog_cli.py tests/scripts/test_backlog_plan_in_progress_813.py tests/scripts/test_backlog_plan_602.py tests/scripts/test_backlog_plan_add_505.py tests/scripts/test_backlog_plan_proposal_297.py tests/scripts/test_backlog_plan_round.py

### T4 status lead hints · Complexity 3 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/backlog_state.py, tests/scripts/test_backlog_status_hint_1308.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Produces:** backlog_state.status_lines(data: dict, all_: bool = False, sd: Path | None = None) -> list, e.g. running B2 lead W2 since 1000 with `<worktree>/.superlite/question.json` mtime 2.0 s -> row next `lead W2 stopped with question.json: run sl backlog wait`; sd whose stop records hold W2 at t=3000 -> `lead W2 stopped: run sl backlog wait`; neither -> `sl backlog wait`
**Review Focus:** `test_fresh_question_names_lead` (the first example); `test_stale_question_ignored` (mtime before since: `sl backlog wait`); `test_stop_record_names_lead` (monkeypatch `fleet_io.latest_stop` to return {"t": 3000, "agent_id": "W2"} and `fleet_io.waiting_bg` False); `test_background_stop_not_a_stop` (waiting_bg True: `sl backlog wait`); `test_no_sd_skips_stop_check` (latest_stop is never called); `test_stop_read_error_keeps_wait` (latest_stop raises OSError: `sl backlog wait`); `test_no_worktree_key` (running batch without worktree: no error, `sl backlog wait`); `test_no_lead_id` (empty lead, fresh question: `lead stopped with question.json: run sl backlog wait`, latest_stop never called).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- backlog_state.py:399-400 sets the running row's `nxt`; backlog_run.py:939-944 is the freshness rule to copy (`q.stat().st_mtime * 1000 >= since`, `since = b.get("since", 0)`). Import fleet_io inside the helper (lazy); catch (OSError, ValueError, KeyError, TypeError) around the stop read.
- A batch with an empty `lead` drops the id from the text; the stop check needs a lead id and is skipped without one.
- Never edit backlog.py (T3 and T6 own it); T6 passes sd from cmd_status.
- Also run: tests/scripts/test_backlog_status_rounds_406.py tests/scripts/test_backlog_cli.py tests/scripts/test_compact_text.py

### T5 proposal JSON error · Complexity 2 (O-1) · Est. context 28k
**Owns:** skills/subagent-driven-development/scripts/backlog_checks.py, tests/scripts/test_backlog_proposal_error_1316.py
**Components:** 1
**LOC owned:** 50
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Produces:** backlog_checks.proposal_error(text: str) -> str | None, e.g. "```json\n{\"batches\": [{\"files\": [\"\\.github\"]}]}\n```" -> "Invalid \\escape: line 1 column 25 (char 24)" (whatever `str(JSONDecodeError)` gives); a valid proposal block anywhere -> None; a broken block without "batches" -> None; text "{\"batches\": [" (no fence) -> "Expecting value: line 1 column 14 (char 13)"; text "no json here" -> None
**Review Focus:** `test_error_names_escape_and_position` (the first example; assert the result starts "Invalid \\escape: line 1 column"); `test_valid_block_wins` (one broken block then one valid proposal block, and the reverse order: proposal_from returns the valid one and proposal_error None); `test_last_broken_block_named` (two broken blocks with "batches": the later block's error); `test_block_without_batches_ignored`; `test_bare_json_text`; `test_no_json`; `test_recursion_gives_none` (a block of 100000 nested `[` holding "batches": None, no raise).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- backlog_checks.py:567 proposal_from stays as is; proposal_error reuses FENCE_RE (backlog_checks.py:9) and walks blocks from the last, like proposal_from. RecursionError counts as no proposal and gives no message.
- Never edit backlog.py (T6 prints the message).
- Also run: tests/scripts/test_backlog_checks.py tests/scripts/test_backlog_checks_583.py tests/scripts/test_backlog_checks_b86.py tests/scripts/test_backlog_plan_proposal_297.py

### T6 status and proposal wiring · Complexity 2 (O-1) · Est. context 35k
**Owns:** skills/subagent-driven-development/scripts/backlog.py, tests/scripts/test_backlog_wiring_1308_1316.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Consumes:** existing `backlog_state.status_lines` with its new `sd` keyword (committed by T4) · existing `backlog_checks.proposal_error` (committed by T5)
**Produces:** backlog.cmd_status passes sd=_root() / ".superlite" to status_lines · backlog._triage ends `BLOCKED: proposal block is not valid JSON: <error>; repair it in <report path> and run sl backlog plan --proposal <report path>` when proposal_error names one · backlog._read_proposal ends `BLOCKED: proposal <f> is not valid JSON: <error>`
**Review Focus:** `test_cmd_status_passes_state_dir` (monkeypatch status_lines; sd == root / ".superlite"); `test_status_shows_question_hint` (end to end: a running batch whose worktree holds a fresh question.json: `sl backlog status` prints `lead W2 stopped with question.json: run sl backlog wait`); `test_triage_blocked_names_error` (_triage reading a report with a `\.github` escape in its proposal block returns the BLOCKED line with `Invalid \escape: line` and the report path twice; stub the worker spawn and wait as the existing _triage tests do, `grep -ln "_triage" tests/scripts/*.py`); `test_triage_without_block_keeps_message` (`BLOCKED: no proposal block in the triage report`); `test_read_proposal_names_error` (`_read_proposal` on a file holding the broken block: `BLOCKED: proposal <f> is not valid JSON: Invalid \escape: ...`); `test_read_proposal_no_object_keeps_message` (a file "[]": `BLOCKED: proposal <f> holds no JSON object`).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- backlog.py:1189 (cmd_status) calls status_lines; the other callers (backlog.py:400, :795, compact_text.py:66) keep the default.
- backlog.py:450-452 (`_triage`, `rp` is the report path) and :455-467 (`_read_proposal`) print the messages.
- Also run: tests/scripts/test_backlog_cli.py tests/scripts/test_backlog_status_rounds_406.py tests/scripts/test_backlog_plan_proposal_297.py

## Self-review

- Coverage: #1294 (T1), #1298 (T2), #1306 (T3), #1308 (T4, T6), #1316 (T5, T6).
- Edges: T3 → T6 share backlog.py; T6 runs T4's and T5's code; T1, T2, T4 and T5 touch no file another task owns.
- Not built: backlog_ship.py:564 `gh pr view N` without `-R` (B400, running, holds it) and docs/fleet.md:132's line name (B398, running): notes.md follow-ups.
