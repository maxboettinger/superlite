# B363: commit_task claims a running task's file safely, claims spaced paths, and every run commit carries the stored trailers (#1212, #1214, #1218)

**Goal:** `commit_task Tn --claim F` never tells the coordinator to commit a task that is still running (#1212); a path with whitespace can be claimed and committed by its exact path (#1214); the run's attribution trailers are stored once and end every commit superlite makes in the run: task commits under autocommit on, `autocommit apply`, the `finish` archive commit (#1218).
**Architecture:** `autocommit.json` gains a `trailers` list written by a new `sl autocommit trailers` subcommand; `autocommit.with_stored` merges stored and explicit lines for `apply` and `finish`, and commit_task's autocommit-on commit appends `autocommit.stored_trailers()`. commit_task gets `ledger_name` (backticks a whitespace path) used by every `also commits` writer, an `ALSO_LINE` that reads either form, and `task_running` (pool.json or fleet.json) that picks the claim's `next:` line. Docs and the lead brief name the one trailer step.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issues #1212, #1214, #1218 (bodies in Global constraints); main's ruling for #1218: store the trailers once per run.
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: commands/commit.md, docs/tools.md, skills/finishing-a-development-branch/SKILL.md, skills/subagent-driven-development/SKILL.md, scripts autocommit.py, backlog_brief.py, commit_task.py, finish.py, fleet_remote_collect.py, run_tests.py (one line), new tests/scripts/test_commit_trailers_claims_1218.py, new tests/scripts/test_commit_task_claims_1212_1214.py, new tests/scripts/test_docs_trailers_1218.py, tests/scripts/test_fleet_remote_collect_984.py (two tests), this plan. Never edit state.py, guard_judge.py, guard_tools.py, remote_apply.py (other batches own them). An existing test that breaks and is not in your Owns: name it in the report, do not edit it.
- Scripts live in skills/subagent-driven-development/scripts/; keep each code line's `# O(...)` complexity comment where the file has them.
- #1212 expected: when Tn is busy, the claim prints `next: commit_task Tn ... once Tn reports DONE`; the current line stays for a Tn that is not busy. Exact lines: busy `next: commit_task {T} --plan {P} once {T} reports DONE (a claim commits nothing; {T} is still running)`, not busy (unchanged) `next: commit_task {T} --plan {P} (a claim commits nothing; it records the ruling)`.
- #1214 expected: `commit_task Tn --claim "a b/c.swift" --ruling TEXT` writes a ruling that `also_owned`, `fleet_io.claimed_files` and `fleet collect` read back as that one file. Ledger form for a path holding whitespace: `- Ruling: Tn also commits `a b/c.swift` - TEXT` (backticks around the path); other paths stay bare.
- #1218 expected: every commit superlite makes in a run (task commits, `autocommit apply`, the `finish` archive commit) carries the attribution lines the run was given. Stored lines come first, then each `--trailer` line not already stored (repeats among the given lines are kept, as B96 ruled). Hidden checkpoint commits get none (B96).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b363-commit-task-claims-trailers/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

Ruling: trailers live in `.superlite/autocommit.json` (key `trailers`) beside the autocommit switch, set by `sl autocommit trailers --trailer "Key: value"...` (replaces the stored list; `--clear` drops it); a new subcommand, not `on --trailer`, because leads run with autocommit off (lead's ruling).
Ruling: the stored list lasts until the next `trailers` call or `--clear`; a new session in the same checkout replaces it at its start (the lead brief names that step); a worktree's batch starts with none (lead's ruling).
Ruling: a task counts as running for the claim when a busy pool.json agent's `current` lists it or a busy fleet.json worker of an editing role (implementer or unset, fixer, package-reviewer, writer) has a task label naming it, since fleet mode may leave pool.json without the task (lead's ruling).
Ruling: the busy `next:` line keeps `--plan P` (every lead sl call needs it); it reads `once Tn reports DONE` as #1212 asks (lead's ruling).
Ruling: shell suggestions that name a claimable path (`fleet collect`'s `--claim` hint, commit_task's `--also` hint) quote it with `shlex.quote`, so a spaced path is one argument (lead's ruling).
Ruling: SDD SKILL.md sits 3 characters under its 13500 cap, so its finish line swaps its `--trailer` clause for one of equal length naming `autocommit trailers --trailer`; docs/tools.md holds the full rule (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  TR["sl autocommit trailers --trailer K: v"] --> CFG[".superlite/autocommit.json trailers"]
  CFG --> ST["autocommit.stored_trailers / with_stored"]
  ST --> AP["autocommit apply commits"]
  ST --> FI["finish archive commit"]
  ST --> CT["commit_task commit (autocommit on)"]
  CL["commit_task Tn --claim F"] --> LN["ledger_name: backtick spaced path"]
  LN --> LED["progress.md: Ruling: Tn also commits F"]
  LED --> AO["ALSO_LINE / also_owned"]
  AO --> CF["fleet_io.claimed_files, fleet collect grant"]
  CL --> RUN["task_running: pool.json, fleet.json"]
  RUN --> NX["next: line, busy or not"]
```

## File structure

- scripts/autocommit.py: stored trailers (read, merge, write), `trailers` subcommand, status line, apply uses them (T1).
- scripts/finish.py: archive commit uses the stored trailers (T1).
- scripts/commit_task.py: `ledger_name`, `ALSO_LINE`, `task_running`, claim `next:` line, autocommit-on trailers, docstring (T2).
- scripts/run_tests.py: its `--also` ledger line goes through `ct.ledger_name` (T2).
- scripts/fleet_remote_collect.py: drops the spaced-path workaround (T2).
- scripts/backlog_brief.py, docs/tools.md, commands/commit.md, skills/finishing-a-development-branch/SKILL.md, skills/subagent-driven-development/SKILL.md: the trailer step and the new claim forms (T3).

## Task graph

```mermaid
flowchart LR
  T1[stored run trailers in autocommit and finish]
  T2[commit_task claims, spaced paths, trailers]
  T3[docs and lead brief name the trailer step]
  %% taskgraph
  T1 --> T2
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
  T1 stored run trailers in autocommit and :t1, 0, 448s
  T2 commit_task claims spaced paths trail :t2, 448, 451s
  T3 docs and lead brief name the trailer :t3, 898, 358s
```

critical path: T1 → T2 → T3 (20.9 min) · peak width 1 · predicted build 20.9 min · predicted total ≈ 33.4 min

## Commits and claims

**Probe entry:** library `skills/subagent-driven-development/scripts/autocommit.py` and `commit_task.py` CLIs (`sl autocommit`, `sl commit_task`), driven from tests in a temp git repo.

### T1 stored run trailers in autocommit and finish · Complexity 4 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/autocommit.py, skills/subagent-driven-development/scripts/finish.py, tests/scripts/test_commit_trailers_claims_1218.py
**Components:** 2
**LOC owned:** 200
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (2 components, about 200 LOC, fast tests)
**Consumes:** none
**Produces:** autocommit.stored_trailers(root: str | Path = ".") -> list[str] · autocommit.with_stored(trailers: list[str], root: str | Path = ".") -> list[str] · autocommit.set_trailers(lines: list[str], root: str | Path = ".") -> None
  e.g. autocommit.json `{"autocommit": false, "trailers": ["Claude-Session: https://x/1"]}`: stored_trailers(repo) -> ["Claude-Session: https://x/1"]
  e.g. no autocommit.json, or `{` in it: stored_trailers(repo) -> []
  e.g. stored ["A: 1", "B: 2"]: with_stored(["B: 2", "C: 3", "C: 3"], repo) -> ["A: 1", "B: 2", "C: 3", "C: 3"]; stored []: with_stored(["C: 3"], repo) -> ["C: 3"]
**Review Focus:** `test_on_off_keep_trailers`: `autocommit on` after storing keeps the list; `test_apply_dedups_stored_and_given`: stored "A: 1" plus `apply --trailer "A: 1" --trailer "B: 2"` gives each commit exactly `A: 1` then `B: 2`; `test_bad_trailer_leaves_file`: a refused value writes nothing.
**Steps:** 1 write the tests below; 2 run: FAIL; 3 implement; 4 run the new file plus tests/scripts/test_autocommit*.py, test_finish_archive_commit_1175.py, test_finish_last_full_498.py: PASS.
**Notes:**
- `stored_trailers` reads `Path(root) / CONFIG`; key `trailers` must be a list; it keeps each str item that `TRAILER.fullmatch(item.strip())` accepts, written `Key: value`; anything else gives [].
- `set_trailers(lines)` writes `{"autocommit": <current value, false when none>, "trailers": lines}`; an empty list drops the key. `set_on(value)` keeps a stored `trailers` key; with none the file stays exactly `{"autocommit": true}` (tests pin it).
- CLI `autocommit trailers [--trailer "Key: value"]... [--clear] [--plan P]`: parse with `apply_options` (a `--no-squash` is `trailers: unknown option --no-squash`; any `apply:` prefix in an error reads `trailers:`), error -> stderr plus usage, exit 2, file untouched. With lines: store them (replacing), print `trailers stored: A: 1; B: 2`. `--clear` (never with `--trailer`: `trailers: --clear takes no --trailer`, exit 2): drop them, print `trailers cleared`. Neither: print the status line. `status` prints after its autocommit line `trailers: none` or `trailers: A: 1; B: 2`. Add `trailers` to the usage text and the module docstring (replace "trailers only from `apply --trailer`" with the stored lines plus `apply --trailer`).
- `apply(squash, trailers)` uses `with_stored(list(trailers))` (cwd is the checkout already). finish's `commit_archives(root, files, subject, trailers)` uses `autocommit.with_stored(trailers, root)`.
- Tests: build repos as tests/scripts/test_autocommit.py and test_finish_archive_commit_1175.py do; read messages with `git log --format=%B`.

**Test code (contracts):** tests/scripts/test_commit_trailers_claims_1218.py
- `test_store_and_read`: `sl autocommit trailers --trailer "Claude-Session: https://x/1" --trailer "Co-Authored-By: A <a@b.c>"` exit 0, stdout `trailers stored: Claude-Session: https://x/1; Co-Authored-By: A <a@b.c>`; json == `{"autocommit": false, "trailers": [both]}`; `trailers` alone and `status` print `trailers: Claude-Session: https://x/1; Co-Authored-By: A <a@b.c>`.
- `test_on_off_keep_trailers`: store `A: 1`, `autocommit on` -> json `{"autocommit": true, "trailers": ["A: 1"]}`; `off` -> `{"autocommit": false, "trailers": ["A: 1"]}`.
- `test_clear`: store, `trailers --clear` prints `trailers cleared`, json `{"autocommit": false}`, status prints `trailers: none`; `trailers --clear --trailer "A: 1"` exit 2.
- `test_bad_trailer_leaves_file`: `trailers --trailer "no colon"` exit 2, stderr has `trailers: --trailer takes one line`; file bytes unchanged.
- `test_with_stored_merges` and `test_stored_trailers_corrupt`: the Produces examples.
- `test_apply_uses_stored`: two checkpointed tasks, stored `A: 1`, `apply` -> each new commit's message ends `\n\nA: 1\n`.
- `test_apply_dedups_stored_and_given`: as Review Focus.
- `test_finish_archive_commit_uses_stored`: stored `A: 1`, `finish --plan P --trailer "A: 1"` -> archive commit message ends with exactly one `A: 1` line.

### T2 commit_task claims, spaced paths, trailers · Complexity 5 (O-1) · Est. context 60k
**Owns:** skills/subagent-driven-development/scripts/commit_task.py, skills/subagent-driven-development/scripts/run_tests.py, skills/subagent-driven-development/scripts/fleet_remote_collect.py, tests/scripts/test_commit_task_claims_1212_1214.py, tests/scripts/test_fleet_remote_collect_984.py
**Components:** 2
**LOC owned:** 210
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4.5 min (2 components, about 210 LOC, fast tests)
**Consumes:** autocommit.stored_trailers(root: str | Path = ".") -> list[str] (T1)
**Produces:** commit_task.ledger_name(path: str) -> str · commit_task.task_running(sd: Path, pool_path: str, tid: str) -> bool
  e.g. ledger_name("a b/c.swift") -> "`a b/c.swift`"; ledger_name("src/x.py") -> "src/x.py"; ledger_name("my dir/") -> "`my dir/`"
  e.g. pool.json `{"agents": [{"id": "A1", "busy": true, "current": "T1,T3"}]}`: task_running(sd, pool, "T3") -> True, task_running(sd, pool, "T2") -> False
  e.g. no pool, fleet.json workers `{"W1": {"state": "busy", "role": "implementer", "task": "T1"}}`: task_running(sd, missing, "T1") -> True; role `research` -> False
**Review Focus:** `test_claim_busy_task_waits`: busy T1 prints the busy `next:` line; `test_claimed_spaced_file_is_committed`: the claimed `a b/c.swift` lands in T1's checkpoint; `test_also_owned_reads_both_forms`: bare entries parse as before.
**Steps:** 1 write the new test file and change the two tests named below; 2 run: FAIL; 3 implement; 4 run the new file plus tests/scripts/test_fleet_remote_collect*.py, test_commit_also_touches_596.py, test_commit_claim_note_419.py, test_run_tests_paths_claims.py, test_remote_claims_1156.py, test_task_message_claims_1156.py, test_commit_task*.py: PASS.
**Notes:**
- `ALSO_LINE`: the path is `` `([^`]+)` `` or `(\S+)`, then ` - `; `also_owned` returns the unquoted path. Every writer of `also commits` goes through `ledger_name`: the `--claim` branch, commit_one's `--also` ledger line, run_tests.py's `--also` line (`ct.ledger_name(f)`).
- `task_running`: `tid in others_running(pool_path, [])`, or a fleet.json worker (`fleet_state.load(sd)`) with `state == "busy"`, role in `EDITOR_ROLES` and a task label naming tid by the word-boundary regex `busy_editors` uses; unreadable files count as not running. The claim branch picks its `next:` line from it (exact lines in Global constraints); `sd` is the run folder main() already has. Update docstring line 32 to name both lines.
- Autocommit on: `git("commit", "-m", title, *(["-m", "\n".join(trailers)] if trailers else []), check=False)` with `trailers = autocommit.stored_trailers()`; the docstring says so (#1218).
- commit_one's `--also` hint (`also_call`) quotes each path with `shlex.quote`.
- fleet_remote_collect.py: drop the `spaced` branch; every left path is claimable; the hint quotes `claimable[0]` with `shlex.quote`.

**Test code (contracts):** tests/scripts/test_commit_task_claims_1212_1214.py (repos as in tests/scripts/test_commit_also_touches_596.py)
- `test_ledger_name` and `test_task_running_*`: the Produces examples.
- `test_also_owned_reads_both_forms`: ledger lines `- Ruling: T2 also commits `a b/c.swift` - why` and `- Ruling: T1 also commits src/x.py - why` -> `{"a b/c.swift": "T2", "src/x.py": "T1"}`; `fleet_io.claimed_files(ledger, {"T2"}) == ["a b/c.swift"]`.
- `test_claim_spaced_path_backticked`: `commit_task T1 --claim "a b/c.swift" --ruling why --plan plan.md` -> stdout `T1 claimed a b/c.swift`, ledger line `- Ruling: T1 also commits `a b/c.swift` - why`.
- `test_claimed_spaced_file_is_committed`: then edit `a b/c.swift` and `commit_task T1` -> exit 0, the checkpoint's files (checkpoints.json entry) include `a b/c.swift`.
- `test_also_spaced_path_backticked`: `commit_task T1 --also "a b/c.swift" --ruling why` -> the same backticked ledger line.
- `test_run_tests_also_spaced_backticked`: `run_tests --task T1 --also "a b.txt" --ruling why` (as test_run_tests_paths_claims.py drives it) -> ledger line `- Ruling: T1 also commits `a b.txt` - why`.
- `test_claim_busy_task_waits`: pool.json agent busy on T1 -> last stdout line `next: commit_task T1 --plan plan.md once T1 reports DONE (a claim commits nothing; T1 is still running)`; fleet.json busy implementer W1 on `T1` and no pool -> same line.
- `test_claim_idle_task_keeps_line`: pool agent busy on T2 only -> `next: commit_task T1 --plan plan.md (a claim commits nothing; it records the ruling)`.
- `test_autocommit_on_commit_carries_stored_trailers`: autocommit on, stored `Claude-Session: https://x/1` -> `git log -1 --format=%B` ends `\n\nClaude-Session: https://x/1\n`; with none stored the message is the title alone.
- test_fleet_remote_collect_984.py: `test_grant_never_suggests_claim_for_spaced_path` becomes `test_grant_suggests_quoted_claim_for_spaced_path` (no `has a space in its path`; the `still outside the task:` line names `a b.txt` and `other.txt`, and its hint quotes a spaced first path as `--claim 'a b.txt'`); `test_grant_deleted_spaced_path_says_delete_it` becomes `test_grant_deleted_spaced_path_is_claimable`: `W2 T1 still outside the task: docs/o ld.md; commit_task T1 --claim 'docs/o ld.md' --ruling TEXT, then sl fleet collect W2`. Add `test_grant_claimed_spaced_path`: `commit_task.main(["T1", "--claim", "a b.txt", "--ruling", "r", "--plan", plan])` then `recollect` prints `granted: a b.txt`.

## Docs

**Probe entry:** none (docs and brief text; no runnable entry).

### T3 docs and lead brief name the trailer step · Complexity 2 (O-1) · Est. context 35k
**Owns:** skills/subagent-driven-development/scripts/backlog_brief.py, docs/tools.md, commands/commit.md, skills/finishing-a-development-branch/SKILL.md, skills/subagent-driven-development/SKILL.md, tests/scripts/test_docs_trailers_1218.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 2 min (1 component, about 60 LOC, fast tests)
**Consumes:** none
**Produces:** none
**Review Focus:** `test_skill_under_cap`: SDD SKILL.md stays at most 13500 characters and keeps `--trailer`.
**Steps:** 1 write the tests; 2 run: FAIL; 3 make the edits; 4 run the new file plus tests/scripts/test_docs*.py, test_lead_brief*.py, test_backlog_brief*.py, test_orchestrator.py: PASS.
**Notes:** exact edits:
- backlog_brief.py `FINISH_ORDER`: replace `(autocommit off: `{sl} autocommit apply --plan .superlite` first, one `--trailer \"Key: value\"` per attribution line your harness requires), then `{sl} finish --plan .superlite` with the same trailers (it commits` with `(store the attribution lines once, at the start: `{sl} autocommit trailers --plan .superlite --trailer \"Key: value\"`, one `--trailer` per attribution line your harness requires; commit_task, autocommit apply and finish end every commit with them; autocommit off: `{sl} autocommit apply --plan .superlite` first), then `{sl} finish --plan .superlite` (it commits`.
- SDD SKILL.md line 101: replace `` (`--trailer "Key: value"` per attribution line) `` with `` (attribution: `autocommit trailers --trailer`) ``.
- docs/tools.md `autocommit` row, append: `` `trailers [--trailer "Key: value"]... [--clear]` stores the run's attribution lines once in `autocommit.json` (`status` prints them); commit_task (autocommit on), `apply` and `finish` end every commit with them, then each `--trailer` line not stored already (#1218). ``
- docs/tools.md `commit_task` row: replace `(commits nothing, then prints `next: commit_task Tn --plan P`)` with `(commits nothing, then prints `next: commit_task Tn --plan P`, or `next: commit_task Tn --plan P once Tn reports DONE` while Tn is busy in pool.json or a busy editing fleet worker's label names it, #1212; a path holding whitespace is written backticked in the ledger ruling, #1214)`.
- commands/commit.md step 3 and finishing SKILL.md line 36, after the `--trailer` clause: `; lines stored with `sl autocommit trailers --trailer "Key: value"` are added without it`.

**Test code (contracts):** tests/scripts/test_docs_trailers_1218.py
- `test_brief_names_trailer_step`: `bb.FINISH_ORDER` starts `Finish order (#1175): commit every task` and holds `autocommit trailers --plan .superlite --trailer`.
- `test_tools_rows`: the `| `autocommit` |` row holds `` `trailers `` and `#1218`; the `| `commit_task` |` row holds `once Tn reports DONE` and `#1214`.
- `test_skill_under_cap`: SKILL.md holds `` `autocommit trailers --trailer` `` and `--trailer`, `len(text) <= 13500`.
- `test_commit_and_finishing_name_stored`: commands/commit.md and the finishing SKILL.md hold `sl autocommit trailers --trailer`.

## Review Focus

- Autocommit (library, CLI; state, encoding): T1's cases; a corrupt autocommit.json never breaks `is_on` or a commit.
- commit_task (library, CLI; state, protocol): T2's cases; a bare ledger line from an older run still parses; the claim with a busy fleet worker of role `research` keeps the idle line.
- Docs: each quoted line matches the code.

## Self-review

Coverage: #1212 -> T2 (task_running, next line, docstring), T3 (tools row); #1214 -> T2 (ledger_name, ALSO_LINE, writers, collect hint), T3; #1218 -> T1 (store, apply, finish), T2 (commit_task), T3 (brief, docs). No placeholders. Edges: T2's trailer test runs T1's code; T3 documents both.
