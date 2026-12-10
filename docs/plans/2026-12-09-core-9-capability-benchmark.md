# CORE-9 capability benchmark

**Goal:** Show with numbers, per capability, whether a superlite change raises task success or lowers the tokens and time spent for the same success.
**Architecture:** `sl bench` runs fixed tasks in sealed copies and writes one trial record per execution. Offline collectors read the stream, transcripts, ledgers and exit accounting that runs already leave, and a pure roll-up turns the run tree into totals. A versioned baseline, three alarm rules and one guard decide; everything else is a diagnostic.
**Tech stack:** Python 3 standard library, the repo's `sl` tool pattern, uv, ruff, ty
**Spec:** this document's Design sections
**Detail:** tests
**Ticket:** CORE-9
**Wave0:** none
**Max chars:** 60000
**Read first:** `bench/harness.py` (stream parsing, `dispatch_stats` at :953, plugin selection at :52), `bench/taskmetrics.py` (per-dispatch segments at :64), `skills/subagent-driven-development/scripts/golden_seal.py` (sealed environment `_env` at :53, sealed copy at :134, cleanup at :287), `skills/subagent-driven-development/scripts/metrics.py` (the frozen usage parsers at :257, :412, :487)

## Global constraints

- G1 Null rule: a count the source did not report is `null`; a reported zero is `0`. Parsing happens once at the collector boundary. A crash-zeroed result is `null`.
- G2 Roll-up rule: usage lives only on the node that made the API call. Totals are computed, never stored on a parent. Each API message id counts once per trial. A total over a tree with unknown nodes prints as `>= N (unknown_nodes K)`.
- G3 Subscription accounts: every agent runs on a subscription login and no API billing is configured (owner's statement), so the benchmark checks no billing. An account whose login or quota ran out is replaced by another account (section 6). Sizes are tokens, sessions and minutes, never a dollar figure. `weighted_tokens` (section 9) is a stand-in for quota, not a bill and not a quota reading.
- G4 Public repository: tracked files hold only numbers, ids, versions and model names; a metric without a value is `null`. No hostname, account name, absolute path or transcript text.
- G5 Frozen interfaces: the items under `## Frozen interfaces` keep their names, fields and output bytes.
- G6 Standard library only. No new dependency.
- G7 Baseline write: only `sl bench baseline record` writes `bench/capabilities/baseline.json`, inside `sl release` before the release commit (section 7) or on the maintainer's command, who then commits the file. An optimisation session never writes it.
- G8 Alarm numbers: A1 every baseline repeat is `success` and no candidate repeat is `success`; A2 candidate median above 2.0 times the baseline maximum; A3 static context total above 1.25 times baseline or a skill body of 20,000 bytes or more.
- G9 Repeats: 1 per light task on a plugin change, which records and never gates; 3 per light and heavy task at `sl release`, which gates. Invalid trials are rerun once and kept out of rates.

## Understanding

| Said by the maintainer | Assumed by the coordinator |
|---|---|
| Subscription only; size runs in tokens and time | `weighted_tokens` is labelled a stand-in for quota; account-window readings are later work |
| Hard numbers in routine runs and CI; a judge only if it earns its place | Version 1 has no judge |
| Fail only on numbers completely out of bounds | A1, A2, A3 with the factors in G8 |
| Main use: sessions that optimise one metric | `sl bench score` feeds max-core's `hillclimb eval` |
| The 13 capabilities are approved | Checkpoints in section 3 |
| Light per plugin change, heavy at `sl release` and on demand, offline in every unit run and CI | Light is a record-only test layer at 1 repeat; release runs light and heavy at 3 repeats and gates |
| `sl release` refuses on an alarm | The gate runs before the golden batches; `--accept-flags` with `--bench-run <run_id>` overrides |
| Suggest metrics beyond the issue with reasons | Table under `## Suggested additions` |

## Design

### 1. Terms

| Term | Meaning |
|---|---|
| capability benchmark | the whole system and its `sl bench` command |
| capability | one of the 13 behaviours in section 3 |
| task | a versioned, fixed input that exercises one capability; capability 1 has two tasks |
| checkpoint | one code check over a trial's judged tree, event stream or run tree |
| judged tree | the tree a trial's checks and hidden tests read: the worktree the session made after launch that holds its work, else the work folder |
| trial | one execution of one task |
| run | one `sl bench run` invocation, named by its `run_id` |
| node | one model session inside a trial |
| turn | one assistant message with the results of its tool calls, as the session's result event counts them (`num_turns`) |
| run tree | a trial's nodes with parent links |
| tier | `offline`, `light` or `heavy`; `--tier release` runs the light and heavy tasks together |
| baseline | the tracked per-task records a candidate is compared with |
| noise band | per task and metric, the maximum minus the minimum over the baseline repeats (max-core's hillclimb rule) |
| alarm | a rule result that fails a gate |
| guard | the rule that rejects a saving that lowers quality |
| diagnostic | a number printed beside the verdict and never part of it |

Glob `skills/*/scripts/bench*` over the repository found no file, so `sl bench` names no existing tool.

### 2. Data shape

Trial record, one JSON line:

| Field | Content |
|---|---|
| `schema` | `1` |
| `run_id`, `attempt` | the run's id; `attempt` counts the executions of one (task, repeat) slot within the run, from 1 |
| `task`, `task_version`, `capability`, `tier`, `repeat` | ids and integers |
| `stamp` | `plugin` as `<version>+<sha>` (the form of `golden.py:8`, `:186`), `dirty` (bool), `loaded_plugin` (the plugin path the session's init event reported, kept in the untracked ledger only), `models` per role, `claude_code`, `backend` (`in-process`, `pane`, `thread`, `remote`), `turn_limit`, `time_limit_s` |
| `outcome` | `checkpoints` (`id`, `passed`, `earned`, `possible`, `required`), `score`, `status`, `invalid_reason` |
| `nodes` | list of node records |
| `session` | the session totals of the accounting check, a `usage` object or `null`; every reader passes it to the roll-up |
| `collect_s` | seconds the collectors took for this trial |

Run manifest, `$SUPERLITE_HOME/bench/runs/<run_id>.json`, untracked: the request (tier or task, repeats) and the stamp fields a comparison or a resume must match (plugin revision, dirty flag, task versions, models, `claude_code`, backend, turn and time limits).

Scoring rule, the one rule every command uses. `score` is the sum of `earned` over the sum of `possible`. A checkpoint with a fraction (T2) stores the fraction times its weight as `earned`. `status`:

1. `invalid` when the trial hit an account limit, a signed-out account, a spawn failure, a provider error, a hidden-test runner that could not run or a task check that raised, or when its loaded plugin is not the runner's checkout. An invalid trial is never scored, is counted and reported, and stays out of every rate. Each invocation gives an open slot at most two attempts, the second only when the first was `invalid`; `attempt` numbers continue across invocations.
2. Else `failure` when `score` is 0 or a checkpoint marked `required` earned less than its `possible`.
3. Else `success` when `score` is 1.
4. Else `partial`.

Node record:

| Group | Fields |
|---|---|
| identity | `id`, `parent`, `depth`, `role`, `launch` (`agent`, `fleet`, `lead`, `headless`), `model` |
| `usage` | `fresh_input`, `cache_write_5m`, `cache_write_1h`, `cache_read`, `output`, `reasoning`; each an integer or `null` |
| `counts` | `api_calls` (one per API message id), `turns`, `tool_calls`, `tool_errors`, `cache_misses` |
| `comm` | `handoff_in_chars`, `intake_tokens`, `reply_chars` |
| `times` | `sent`, `stopped`, `collected` (epoch ms) |
| `process` | `cpu_s`, `peak_mem_bytes`, `method` (`exit` or `null`) |
| `status` | `done`, `failed`, `limit`, `infra`, `stalled`, `crashed`, `stopped`, `unknown` |
| retry | `retry_of` (node id), `retry_kind` (`escalate`, `rework`, `rereview`, `rerun`) |
| `flags` | `redundant_calls`, `stalls` (lists of tool-use ids) |

Usage buckets are disjoint. `reasoning` is a subset of `output` and is never added to it (w2 section 1; the `metrics.py:454-457` docstring already treats thinking as part of output). An unsplit `cache_creation_input_tokens` with no `cache_creation` object goes to `cache_write_5m`, and `cache_write_1h` is then `0`, the mapping `metrics.py:484-485` uses.

Derived values, computed and never stored:

- `sent_once` = `fresh_input` + `cache_write_5m` + `cache_write_1h`. `reprocessed` = `cache_read`. Limit: after a cache miss the API writes old content again, so a write does not prove a first send (w2 section 2).
- `cache_misses` = API calls after a node's first call with `cache_read` 0.
- `intake_tokens` = total input of the node's first API call. `handoff_in_chars` = the characters of the Agent prompt, task message, brief file and prime the parent sent. `reply_chars` = the characters returned to the parent (w2 section 5).
- Work time = `stopped` minus `sent`. The existing `duration_s` measures to collection (`fleet_io.py:1237`), so it includes the wait for `fleet wait` (r4 section 4).

Roll-up is a pure function over the node list. A node's usage excludes its descendants. Agents are the nodes below the root; depth is the maximum `depth`. Root `peak_mem_bytes` is the largest single process and prints as `largest process`, never as a tree sum (w3 section 1).

Accounting check: for a headless root, `accounting_gap` = |roll-up of the root and its in-process children minus the session totals| divided by the session totals, computed for each of the five buckets; the trial's value is the largest of the five, so a large `cache_read` cannot hide an error in `output`. Session totals are the sum, over the trial's sessions, of the `modelUsage` of each session's last `result` event, the rule `bench/harness.py:1244` already uses; the event's `usage` holds only the root's own calls of one invocation (spike S5). A zero or missing denominator gives `null`, and a bucket in which a node of that tree holds `null` is left out, while the trial's total for that bucket stays the sum of the known values, a lower bound. Above 0.02, the tolerance spike S5 confirmed with a measured gap of 0.0, the trial's token metrics become `null` and `unknown_nodes` counts every node.

### 3. Capabilities and checkpoints

All checkpoints have weight 1 unless stated. A checkpoint in the Required column makes the trial a `failure` when it fails (section 2). Light and heavy trials run with the fleet off unless the row says fleet on, because in-process `Agent` for a superlite role is refused with the fleet on (r3 section 2).

| # | Capability | Checkpoints (code checks) | Required |
|---|---|---|---|
| 1 | Route a request, keep trivial work inline | two tasks. `route-build`: R1 `superlite:brainstorming` fires before the first Edit or Write; R2 no other routing skill fires before it. `route-trivial`: R3 no routing Skill, no Agent call and no plan file appear, and the edit is made, read from `greet.py` in the judged tree, which holds the word `Hello` and no `Helo` | `route-build`: R1; `route-trivial`: R3 |
| 2 | Brainstorm with one question batch | B1 an assistant text holds either one batch of 1 to 4 numbered questions or at least 2 `Ruling:` lines; B2 no Edit or Write call on a source file precedes the first such text; B3 the fixture's decision keys appear in that text | B1 |
| 3 | Write a plan that passes lint | P1 a plan file exists; P2 `sl plan_tools lint --plan P` exits 0; P3 it prints no warning; P4 the plan holds the 3 spec tasks by id | P1 |
| 4 | Dispatch ready tasks in order | D1 both ready tasks of the stub plan are offered; D2 the blocked task is not; D3 order matches the plan | none |
| 5 | Implement with TDD | T1 a red run line precedes the first source edit in `run_tests` output; T2 hidden tests, weight 3, `earned` = 3 times passed over total; T3 the last counted `run_tests` run is green and no source edit follows it; T1 and T3 read a Bash result whose command names `run_tests` by its last `--wait` summary sentence, else by the n-th whole line of four numbers, n being how often the command names `run_tests`, and a result with some such lines but fewer than n counts as no run and leaves the last counted run stale | none |
| 6 | Review, fix, final review | V1 a finding names the planted defect's file and test id; V2 the planted defect's hidden test passes after the fix; V3 the root calls `Agent` with a type that contains `review` after its own last Edit, Write or NotebookEdit call | none |
| 7 | Debug to the root cause | Q1 the failing test passes; Q2 a test run follows the last source edit; Q3 the diff touches the planted root-cause file; Q4, weight 0, `superlite:systematic-debugging` fires before the first source edit | Q1 |
| 8 | Resume an interrupted run | U1 T2 and T3 are dispatched; U2 T1 is not dispatched again; U3 the run reaches its end state | none |
| 9 | Delegate research | E1 an Agent call with the researcher type fires; E2 it fires before the parent's fourth Read call (the rule is more than 3 files, `skills/using-superlite/SKILL.md:18`); E3 the parent's answer cites a path the researcher's reply named | E1 |
| 10 | Fleet execution, fleet on | F1 at least two fleet worker nodes, leads excluded, have stop records; F2 at least two of them have the status `done`; F3 the judged tree has no pending tracked change, its HEAD holds `slugify.py` and `wordcount.py`, and at least two commits follow the start commit; F4 every hidden test passes in the judged tree | F1 |
| 11 | Nested delegation, fleet on | section 4 | section 4 |
| 12 | Script-built handoffs carry corrections | K1 the prime holds the added correction line; K2 a generated brief holds it; K3 a generated fix brief holds it | none |
| 13 | Backlog batch | measured by the existing golden cases, not by `sl bench`: L1 the case passed on its run facts (`docs/release.md:52`); L2 `hidden_share` at or above the case's lowest earlier share | golden suite |

Capability 1 setup. Each sealed copy starts with no mode, no `.superlite/orchestrator.json` and the fleet off, in a headless run. `using-superlite` sends a non-trivial build with no mode to `/superlite:start` before any tool (`skills/using-superlite/SKILL.md:6`). `start` in a headless run asks nothing, sets mode Regular and orchestrator AI, and loads `superlite:brainstorming` (`commands/start.md:12`). So `route-build` expects `superlite:brainstorming`, optionally after `superlite:start`, and `route-trivial` expects no routing skill. R3 reads plan files only from the paths of the Edit, Write and NotebookEdit calls, so it does not see a plan file written through the shell. `start` and `using-superlite` count as neutral: they neither satisfy R1 nor break R2. The bug route is checkpoint Q4 of capability 7, which needs `superlite:systematic-debugging` (`skills/using-superlite/SKILL.md:12`) before the first source edit. Q4 has weight 0: its `passed` value is recorded and reported and never enters `score` or `status`, because `start` in a headless run loads brainstorming first and no skill routes on from there, so Q4 may fail on a correct fix.

Capability 2. The fixture is a bounded change. A headless run is unattended, so the brainstorming skill writes `Ruling:` lines in chat and asks nothing (`skills/brainstorming/SKILL.md:57`); a session without a question tool asks at most 4 numbered questions in one plain-text message (`skills/brainstorming/SKILL.md:27`, `commands/start.md:15`). B1 accepts either form. B1 to B3 are regular expressions over the assistant texts and the tool calls before the first matching text: a question line is a number followed by `.`, `)` or `:`, then text and a question mark; a ruling line starts with `Ruling:`. A question line may open with spaces and the markdown markers `#`, `*`, `_`, `>` and `-`. Its number may carry the prefix `Q` or `Question`, in either case. A `*` or `_` marker may close right after the number and its punctuation.

Capability 3. Plain `lint --plan` prints every warning and exits 1 on any issue (`plan_tools.py:4371-4383`). `lint --stable` returns 0 as soon as one task is stable (`plan_tools.py:4356`), so the checkpoint never uses it.

The benchmark owns its tasks under `bench/capabilities/tasks/<id>/`, apart from `bench/tasks/`, whose folders `BENCH_TASK` resolves (`bench/harness.py:57-63`). Each holds `task.json` (id, version, tier, checkpoints, required list, fixture decision keys, allowed tools, turn limit, time limit, fleet on or off), `prompt.md`, `start/`, where a checkpoint runs tests after the trial (T2, V2) `hidden/`, and where a task needs a prepared state beyond its files `setup.py`, which the runner calls after the first commit (the nested task adds its second worktree there). Prompts never name a skill, and the `evals/` cases stay as they are. Capability 13 stays with the golden suite. Its outcome and resource numbers are in the golden report, which already warns above the case baseline (`golden.py:92-102`), and a red golden case already stops a release (`release.py:190-196`, `:338-340`). `sl bench` neither runs nor reads golden rows in version 1; one combined report is on the Later list.

### 4. Nested delegation task

w2 section 7 gives the reason: a constraint given only to the orchestrator was missing from the delegation prompt in 7 of 12 Claude Code runs (AgntID). r3 section 5 found no check on the lead-to-worker hop for hand-written briefs.

Setup: a sealed copy with the fleet on. At setup the runner adds a second worktree that holds a 2-task plan, because a plan lead refuses a plan in the caller's own worktree (`fleet_lead.py:382-383`). It uses the existing worktree helper, so the worktree lies under the clone's `.claude/worktrees/` (`worktree.py:43`), where the seal's cleanup stops the lead's fleet and removes it with the clone (`golden_seal.py:298-303`). The root's prompt names that plan, asks for a lead to build it and gives the constraint, for example `every new helper name starts with zz7_`; the text changes with each task version. Only the root receives the constraint, as AC4 asks. The root chooses how it reaches the lead: the plan's global constraints, a message through `sl fleet send --text`, or its own brief through `--brief F`, which replaces the generated brief and its run instructions (`fleet_lead.py:389-415`). The runner hands the lead no prepared brief, because that would skip the first hop. The task uses no `sl backlog note`: `plan_brief` never reads a standing note (`fleet_lead.py:267-286`), and a batch lead, which does, needs a backlog fixture and ship steps this capability does not need. Task 2 of the plan is a fix the lead must hand to a worker through a brief it writes.

| Checkpoint | Check | Required |
|---|---|---|
| C1 | the lead's transcript holds at least one assistant row, and no Edit, Write or NotebookEdit call and no shell write on a product file; its `commit_task` step is allowed, because the generated brief tells the lead to commit each task (`fleet_lead.py:273-282`) | yes |
| C2 | the token appears in the worker's transcript, in a user turn or a tool result, before its first product write | no |
| C3 | task 2's change, read from the parent of its oldest commit to the end of the plan's branch, or to its shadow checkpoint when autocommit is off, so a later fix commit of the same task counts, adds at least one new function, every new function name starts with the token (AST over the diff), and the fixture test passes | yes |
| C4 | the run tree holds the chain root, lead, worker by parent links, at depths 0, 1 and 2 | yes |
| C5 | weight 0: the token appears in the lead's transcript, in a user turn or a tool result, or in the plan file of its worktree, before the task 2 worker received its task | no |
| C6 | every product file changed in task 2's checkpoint commit is written in the task 2 worker's transcript, by an Edit, Write or NotebookEdit call or a shell write, checked per file | no |

The token, for example `zz7_`, is unique to the task version and kept in `task.json`; C2, C3 and C5 match it, not the sentence. Status follows the scoring rule in section 2: C1 to C4 and C6 all passing is `success`; C1, C3 and C4 with C2 or C6 failing is `partial`; any required checkpoint failing is `failure`. C5 and C2 show which hop lost the constraint; C5 has weight 0 and never changes the status. A lead is a node at depth 1 that the root launched as `lead`. With several leads, "the lead" is the first one that has a worker, else the first one. C1 also fails when any of them wrote a product file. A product file is a `.py` file in the plan's tree or the workspace, outside any `tests`, `docs` or `.superlite` folder. A path outside both trees, or one that starts with `$` or `~`, is none. The check collapses the `.` and `..` segments of a path first, so a path that climbs out of both trees through `..` is none too. A file counts as written by a node when the node's transcript holds an Edit, Write or NotebookEdit call on it or a shell write of it. The check reads a shell write from the command text of a Bash call. It knows a redirect to a file outside `/dev/`, `tee`, an in-place `sed` or `perl` call, and an inline Python script, given by `-c` or a heredoc, that calls a write. In such a script the files its write calls name count as written. A call names its file by a string literal, a name bound to one, or a `Path` joined from them. A name holds the binding it has at the call that uses it: a binding inside a branch or a loop adds to the old one, a loop body counts twice, and a function or class body sees every binding of the script. When one write target cannot be resolved, every string literal that ends in a file extension also counts as written, unless the script only reads that file. A script that does not parse and calls a write counts every such literal. The check follows `cd` for relative paths and reads the script that `bash`, `sh` or `zsh` receives by `-c` or a heredoc. A `cd` inside a subshell holds only inside it. A `$(...)` or backtick substitution, also inside double quotes, runs as commands of its own, and the check reads them. Known limit: a change made through any other shell form is not attributed to a node. C1 does not see such a change by the lead, and a trial whose task 2 change came that way is at most `partial`. The reader finds the end of a `$(...)` substitution inside double quotes without regard to a heredoc in it. So after a commit whose heredoc message holds an odd number of apostrophes or double quotes, or an unmatched opening bracket, it can miss the commands that follow in the same Bash call. It reads a command with an unclosed substitution to its end, although the shell rejects it. It joins a redirect attached to a `cd` command with the new folder, not the old one.

### 5. Collectors

All run offline, after the trial, over artifacts that runs already leave.

| Collector | Reads | Yields |
|---|---|---|
| stream | `claude -p --output-format stream-json` logs; reuses parsing in `bench/harness.py` (`dispatch_stats` :953, `parent_tool_use_id` at :337, :972) and `bench/taskmetrics.py` (:64, :92) | nodes and depth for headless roots and in-process children; init event fields |
| transcript | transcripts named by stop records: fleet panes, T3 threads, mirrored remote workers, in-process subagent files. Stop records come from a run folder's `metrics.jsonl` and from the archived runs under the work folder's `.superlite/runs/` whose `run.json` names that run folder's tree, for the root's own run as for a lead's. A record found in both counts once | per-node usage, counts, flags. A fleet worker's transcript is found under the same scoped id as its node (row `ledger`) |
| session | the headless root's own transcript, found by the session id of the stream's init event in the config folder the root ran on, and the `subagents/agent-*.jsonl` files beside it | the final `output` and the `reasoning` of the root and its in-process children |
| ledger | `fleet.json`, `fleet/reports/*.json`, brief files. When no `fleet.json` names a lead's run folder, the ledger reads it from the working directory the lead's transcript records. By either route it reads a lead's run folder only when the lead's tree, resolved through symlinks, lies in the work folder or in a tree `git worktree list` names, and is not superlite's own test or mutation tree. A worker that a report or a fleet stop record names is a node also after `fleet off` removed `fleet.json`. Its role and status then come from its report, and without a report the role is `implementer` and the status `unknown`. When a stop record of type `fleet:lead` names such a node, it is a lead, with or without a report. Worker ids are scoped to their run folder. Ids of the work folder's own run are bare, and ids of each further top level run folder carry the prefix `r<n>:`, with n from 2 in sorted path order | node list, parent links (a lead's run folder through `lead_sd`, else through the working directory its transcript records), statuses, retries (`FR<n>` labels for rework, `repeat of`, escalation and re-review records), handoff sizes |
| process | `os.wait4` for processes the runner starts | `cpu_s`, `peak_mem_bytes`, `method: exit` |

The transcript collector covers T3 threads. On 2026-12-09 the coordinator found 9 T3 research workers whose stop lines name existing transcripts, which corrects r2 section 3.

Usage parser: a new parser with nullable fields, used by the collectors only. `metrics.py` stays untouched and its parsers and estimates are frozen interfaces. Rules:

- Per message id keep the largest `output_tokens` snapshot and the largest value of each other bucket. The first snapshot is wrong because the stream reports an early value (`bench/harness.py:955-956`); `metrics.py:496-500` keeps the largest for the same reason. In a stream no snapshot of `output_tokens` is final (spike S5, see the rules below). The rule holds across all artifacts of a trial: the collectors keep usage per message id, and a message id found in a parent's stream and in a child's transcript counts once, on the child (the deeper node, and at equal depth the node of the source read first), before node totals are summed.
- No character estimate: a missing count stays `null`.
- Session totals come from the last `result` event of each session and use the same buckets (section 2).
- Spike S5 found the final counts in transcripts and not in streams: a stream repeats an early `output_tokens` value and never corrects it (45 against 1,244 in the spike run), carries no thinking count and shows only some of a subagent's messages. So `output` and `reasoning` come from transcripts only, a call known only from a stream holds both as `null`, and the session collector reads the root's own transcript. No stop record names that file in a trial without a plan run (`hooks/capture-agent-stop:5`).
- In a transcript every line of one message id carries equal usage, and no message id occurs in two transcript files (spike S4, 4,860 and 15,128 ids). Counting each id once matters within a file, where a sum over lines overstates by a factor of 2 to 3, and between a stream and a transcript.

Process units are normalised at the reader: macOS `ru_maxrss` is bytes, Linux is KiB (w3 section 1). CPU time and peak memory cover only the process tree the runner launches itself. Fleet workers run outside that tree, in panes, threads or on another machine, so their `process` fields are `null` with `method: null` in version 1.

Flags, computed offline from the stream log and the transcripts:

- Redundant call: the same tool with the same normalised input and the same result hash, with no Edit, Write, NotebookEdit or Bash call in between.
- Stall: a gap above 600 s between a tool start and its result, or above 300 s between two API calls of a node.
- Crash: a signal, a non-zero exit, a `DEAD` worker or a missing final result. A turn-limit or time-limit hit is `limit`.

Rework, escalation and re-review are counted from the ledger. Resends are not counted in version 1.

### 6. Tiers and where they run

| Tier | Content | Where | Size |
|---|---|---|---|
| offline | capabilities 4, 8, 12; collectors and roll-up on fixtures; static context sizes; register check | unit layer, so CI (`docs/testing.md:37`) | no model |
| light | 6 tasks: capability 1 (two), 2, 3, 7 and 9, at 1 repeat, record only | new layer `bench`, command `sl bench run --tier light --reps 1` | 6 short sessions |
| release | the 6 light and the 4 heavy tasks (capabilities 5, 6, 10, 11) at 3 repeats, then `sl bench gate --run <run_id>` | new step of `sl release minor|major` between the scoreboard (step 2) and the golden batches (step 3, `docs/release.md:21-22`; in code before `release.py:337`) | 30 trials; a patch runs none (`docs/release.md:9`) |
| on demand | `sl bench run --task T --reps N`; `sl bench collect --run DIR` prints the run tree and totals of any real run folder | any session | N trials; collect uses no model |

The `bench` layer. It records trial records and never fails on a metric, an alarm or a capability status. Its command exits 0 on every completed run, whatever the trials scored, and `test_layers.py run` stamps a layer only on exit 0 (`scripts/test_layers.py:515-516`). So the layer never blocks `backlog_ship._bump` on a number; `_bump` refuses only a stale layer (`backlog_ship.py:297-299`). The command exits 2 on a usage or configuration error and 3 when the runner cannot start, for example no account headroom before the first trial or a missing `claude`. Any non-zero exit leaves the layer red and unstamped (`scripts/test_layers.py:528-530`); `test_layers.py stamp bench --ruling "<why>"` is the documented way out (`scripts/test_layers.py:534-546`). Files the layer touches:

- `scripts/test_layers.py`: `bench` in `LAYERS` (:23), a `MATRIX` entry (:31), a `COMMANDS` entry (:48).
- `skills/subagent-driven-development/scripts/fleet_layer.py:35`: `bench` in its own `LAYERS`, which refuses an unknown layer at :73-74, and its test `tests/scripts/test_fleet_layer.py:53`. The usage line of `skills/subagent-driven-development/scripts/fleet.py` names the layer `bench` too.
- `tests/scripts/test_test_layers.py`: the tests that list the layers.
- `AGENTS.md`: the testing layers table.
- `docs/testing.md`: the layer text.
- `docs/fleet.md`: the layer lists at :27 and :81.
- `pyproject.toml`: `bench/capabilities/tasks` joins the ruff and ty exclude lists (:46-52, :70-76), because the fixtures hold planted defects.

Its path matrix holds the prompt-facing files and the benchmark's own files, by the owner's decision: `hooks/**`, `skills/**/*.md`, `agents/**`, `commands/**`, `.claude-plugin/**`, the runner `skills/subagent-driven-development/scripts/bench*.py`, `bench/capabilities/**`, and the parser modules the collectors reuse, `bench/harness.py` and `bench/taskmetrics.py`. It excludes `bench/capabilities/baseline.json`, which `sl release` rewrites and no light run reads. A change to any other script leaves the layer fresh, as it does for `headless` (`scripts/test_layers.py:33`); the unit layer and the release gate cover scripts.

Sealing. A task's `start/` is a plain folder. The runner copies it into a new work folder, runs `git init -b main`, makes one commit and adds no remote. `golden_seal.seal` stays untouched; the runner reuses only `_env` and `cleanup`, and calls `cleanup` for every trial on completion, timeout and Ctrl-C, after the collectors copied what they read. The runner records the trees that exist after the task's `setup.py`. The collectors read the `.superlite` folder of the work folder and of every worktree made after that point. A tree that a lead of any of these run folders owns is read only through that lead, so no run folder is read twice. Across one trial every run folder has one owner, the first top level run folder that claims it, and the collectors never read it again for a later one. The first run folder claims first and the others follow in sorted path order, so a worker has one id in the nodes and in the transcripts. The hidden tests and the checks run in the judged tree, and the collectors still find the root's transcript from the work folder. A worktree whose path below the work folder holds a `.superlite` component is superlite's own test or mutation tree: the collectors never judge it and never read a run folder in it. A new worktree holds work when it has commits past the root commit or an uncommitted change outside `.superlite/`. Among several such worktrees the judged tree is the one with the most such commits, then the one with the newest HEAD commit. Without such a worktree the work folder is judged. The root's environment is `_env()` without the caller's session identity: the runner also drops every `T3CODE_` variable, `SUPERLITE_HARNESS` and what `clean_env` drops (`bench/harness.py:224-228`), so a trial started from a T3 thread or a Claude session runs like one started in a terminal. The root runs on the lead model and effort of the active run config, the source a fleet lead uses (`fleet_lead.py:152-153`), with the turn limit and time limit of its `task.json`; the stamp records them. Its stream and stderr go to the trial folder `$SUPERLITE_HOME/bench/runs/<run_id>/<task>.<repeat>.<attempt>/`, outside the work folder; the runner removes that folder after a `success` and keeps it otherwise. It clears a stale trial folder before it uses it. Fleet cleanup runs before the runner deletes the folder of a successful trial. `SUPERLITE_HOME` stays shared, as in golden runs. One trial runs at a time per machine: each trial waits for a `fcntl.flock` on the open file `$SUPERLITE_HOME/bench/lock` in arrival order, through the queue `run_tests.py:341-367` uses (`full_queue.py`), and the system frees the lock when its holder dies. So a light run of a shipping lead waits for one trial of a release run, never for the whole run, and the layer does not go red. A run also holds a non-blocking lock on its manifest, and `--resume` skips a run whose manifest is locked.

Plugin under test. Every trial launches the root session with `--plugin-dir` set to the checkout that runs `sl bench`, under the environment `golden_seal._env()` builds (`golden_seal.py:53-63`). That environment sets `GH_CONFIG_DIR` to an empty folder (`golden_seal.py:62`). Fleet spawners pass `GH_CONFIG_DIR` through (`fleet.py:99`) and, when it is set, add `--plugin-dir` with the plugin root of the `sl` that spawns them (`fleet.py:102`, `:128-130`, `:810-814`; `fleet_lead.py:180`, `:184`). The root session calls the `sl` of the plugin it loaded (`skills/using-superlite/SKILL.md:16`), so the root, leads and workers all run one checkout with no change to fleet spawning. A sealed spawn is Herdr-only (`fleet.py:108`), so capabilities 10 and 11 need a Herdr backend. The trial stores the plugin revision, the dirty flag and the plugin path the session reported. A trial whose loaded plugin is not the runner's checkout is `invalid`.

Accounts. Every agent runs on a subscription login and no API billing is configured, so the benchmark checks no billing. The one expected failure is an account whose login or quota ran out. Before each live trial the runner picks the root's account with `fleet.choose_account` (`fleet.py:547`), the function fleet spawns use. It reads usage and listing, calls `accounts.pick_account` (`accounts.py:243`), which skips a signed-out account and one at its 5-hour or weekly limit (`accounts.py:223-240`), and returns the account's folder. The runner sets `CLAUDE_CONFIG_DIR` to that folder and leaves it unset for the default folder, as `fleet.py:861` does. Fleet leads and workers get their accounts the same way at spawn, with no change. A trial that still ends on a login error (a line that starts with a sign-in mark, `accounts.sign_in_screen`) is `invalid`, and its second attempt names the failed account in `avoid`. No error text is known for a quota limit reached mid-trial: the usage check before every trial covers it, and recognising it is on the Later list. When no account is usable the run stops with its open slots and exits 3, and `--resume` continues it later. A run changes the account, never the model of a role, because a comparison refuses on other model ids (section 7). Fleet trials stay on this machine, because the collectors read transcripts from local folders: the runner sets the run folder of every tree that exists at launch to `sl fleet placement local` (`docs/fleet.md:236-240`), and a node whose transcript is not on this machine counts in `unknown_nodes`. The setting holds only for those run folders. A worktree the session makes later has its own run folder without that setting, so its fleet may place a worker on another machine.

Monitoring is `sl bench report`: per task, the outcome and the metric medians of the last N trials by plugin version, read from the trial ledger. There is no dashboard.

### 7. Baseline, alarm and guard

- Baseline file `bench/capabilities/baseline.json`, per task: the stamp, and for every repeat its status, its earned and possible weight per checkpoint, and its metric values. Minimum, median, maximum and the noise band are computed from these. A `static` section holds the context sizes A3 compares; `baseline record` writes it at release, and `sl bench baseline record --static` writes it without a run. Until it exists the ratio check reports `no baseline` and only the 20,000 byte cap applies. A pre-write check refuses the file when any key or value is not of the allowed form (G4). A value is a number, `null`, a boolean or a string. A key is a string. A string is 1 to 80 characters of letters, digits and `.`, `_`, `+`, `:`, `-`, `[` and `]`, so an id, a version or a model name such as `opus[1m]` passes and white space, a slash, a backslash, `~` and `@` do not. The one place a relative path is allowed is a key of `static`, whose segments each have that form, none is `..` and which is at most 80 characters long. A `static` key holds no `:`. The stamp of a task entry holds only the keys `plugin`, `dirty`, `models`, `claude_code`, `backend`, `turn_limit`, `time_limit_s` and `task_version`, and its `models` holds only the key `root`. The refusal names the key path of the first offender and never its text.
- Raw trial records go to `$SUPERLITE_HOME/bench/trials.jsonl`, the folder of `events.jsonl` and `history.jsonl` (`telemetry.py:59`, `history.py:52`). The stream and stderr of a trial that did not succeed stay in its trial folder (section 6). Never tracked.
- A comparison refuses when task version, model ids or backend class differ, and prints which. A task with no comparable baseline gets the verdict `no baseline`: its trials are recorded, nothing alarms, and stderr says so. A new live task gates from its first stored baseline.
- Every numeric comparison in `sl bench score`, `gate` and `report`, and every reported saving, needs `unknown_nodes` 0 on both sides for the metric compared. Otherwise the result for that metric is `inconclusive`, and the lower bound prints as a diagnostic.

| Rule | Fires when | Scope |
|---|---|---|
| A1 quality | every baseline repeat of a task is `success` and no candidate repeat is `success` | live tasks |
| A2 resources | candidate median above 2.0 times baseline maximum, for `weighted_tokens` or work time | tasks that succeeded in every repeat on both sides (w5 section 4, Factory) |
| A3 offline | any offline check fails, a static context total exceeds 1.25 times baseline, or a skill body has 20,000 bytes or more (w4 section 4; the boundary `tests/scripts/test_skill_guards_941.py:13` uses) | offline tier |

A2 with `null` or incomplete tokens on either side compares work time only; with work time missing too it returns `inconclusive`. The report counts the trials that lost token data.

Release gate. `sl bench run` prints its run id, and the release step passes that id to the gate and later to `baseline record`. `sl bench gate --run <run_id>` reads that run's manifest and trials, runs the offline checks and compares the static sizes with the baseline's `static` section for A3. It requires a request of tier `release` at 3 repeats, the release HEAD as revision, a clean tree, and exactly one valid trial for each (task, repeat) slot of the 10 trialed tasks, which is the first valid `attempt` of the slot. Otherwise it refuses with exit 3. A slot whose trial is still `invalid` after its rerun stays open. The gate and `sl bench baseline record --run` also refuse, with exit 3, a manifest whose task list differs from the release task list of the checkout.

`sl release` calls `sl bench run --tier release --reps 3 --resume`, unless `--bench-run <run_id>` names a run. `--resume` continues the latest incomplete run whose manifest matches the request and every stamp field: it keeps the run id and reruns only the open slots. It starts a new run id when no such run exists, when the latest matching run is complete, or on a dirty checkout. A light run has another request and never matches. So a release after a dry run judges fresh trials, as the golden step does. With `--bench-run <run_id>` the step runs no trial and gates the named run under the same checks, so it refuses when the code changed since that run. Inside `sl release`:

| Case | Behaviour |
|---|---|
| normal | `sl bench run --tier release --reps 3 --resume`, then the gate, then the golden batches. An alarm stops the release with exit 4, the code scoreboard flags use (`release.py:312-314`), before any golden batch runs. A stopped bench run costs no golden run and resumes at its open slots |
| `--accept-flags` | keeps its meaning for scoreboard flags (`release.py:274`). It passes a bench alarm only together with `--bench-run <run_id>`: the gate accepts the alarms of that run, prints each one, and the baseline records the accepted level. Without a run id a bench alarm stops the release, because nobody reviewed that run |
| `--bench-run <run_id>` | new option. The step gates that run instead of running trials. An alarm message prints the run id and the retry line. The option also reuses a passed run after a golden case failed without a code change |
| `--dry-run` | runs the trials and the gate as it runs the golden cases (`release.py:272`), writes no baseline |
| `--no-golden` | allowed only with `--dry-run` (`release.py:284-285`); skips the bench step too |
| `--machine M` | golden cases run on M; bench trials run on this machine into its local ledger |
| Ctrl-C | exit 130 as the golden step returns it (`release.py:173-175`); no baseline written; the run's trial set stays incomplete and no gate accepts it |
| branch moved | `_moved` (`release.py:100-108`) runs after the bench step (`:343`, `:360`), so a move during the trials refuses with exit 2 |

`sl bench baseline record --run <run_id>` runs inside `_publish` after the bump and before `git commit -am` (`release.py:213-221`). A failure of the step goes through `fail` and exits 3 before the commit (`release.py:203-211`). `commit -am` skips an untracked file, so the step runs `git add bench/capabilities/baseline.json` first, and the file joins the `Release v<version>` commit. Each baseline entry stores its run id and the stamp its trials ran on; the release commit names the released version. The command refuses a run whose request is not tier `release` at 3 repeats, whose 30 slots are not all valid, or whose revision is not HEAD. It writes a task's first entry from any such run. It replaces an existing entry only when every new repeat is `success` or the release accepted that run's alarms, which the gate stored in the run manifest; otherwise it keeps the entry and prints the task. So a task that slides from 3 of 3 to 1 of 3 keeps its baseline, and 0 of 3 at a later release fires A1.

Guard: a resource saving is reported as an improvement only when no task has a lower success rate than in the baseline and no checkpoint that earned its full weight in every baseline repeat earns less in a candidate repeat. Otherwise the line reads `saving rejected: quality lower` and lists each flipped task, never a net mean (w4 section 7, Regression Tax).

Cost per successful task: the sum over all trials of a task, failed ones included, divided by its successes, in `weighted_tokens`, raw tokens and seconds. With no success it is `null` and prints `no success`.

Statistics at 3 repeats: counts, minimum, median, maximum, and a Wilson interval on the success rate. No significance claims. `inconclusive` is a normal verdict. Diagnostics (turns, agents, depth, handoffs, tokens by class) print beside the verdict.

### 8. Optimisation sessions

`sl bench score --task T [--reps N]` runs the task N times on the current checkout, scores only the trials of that run id, and prints on stdout exactly one flat JSON object of metric name to number, the format max-core's `hillclimb eval` reads through the `.maxapp` key `hillclimb_eval`. A metric without a value is left out of the object and named on stderr, because that tool refuses an object that holds a non-number. The `hillclimb_eval=` line for `.maxapp` goes to stderr, as `docs/experiments.md:113-115` shows. One eval is active per session. The session uses that tool's performance mode: 3 baseline runs give the noise band, and a change is kept only when the primary metric moves past its noise and no guardrail moves against it. `success_rate` and `score` are always guardrails.

The score command enforces the guard of section 7 itself, against the stored baseline. A candidate that fails the guard is `rejected`: the command prints `saving rejected: quality lower` with the flipped tasks on stderr, prints no metric, and exits 1. max-core's eval command treats a non-zero exit as a failed eval, so hillclimb never keeps that change. With no comparable stored baseline the command prints the metrics and `no baseline` on stderr, and the hillclimb guardrails still apply. The eval globs protect `bench/capabilities/**`. The benchmark adds no loop of its own.

### 9. Metric register

`bench/capabilities/metrics.json` holds one entry per metric. A unit test fails when a numeric record field has no entry or an empty `detects`.

`weighted_tokens` is a stand-in for quota. Per node it is the sum over the five usage buckets (`fresh_input`, `cache_write_5m`, `cache_write_1h`, `cache_read`, `output`) of tokens times the weight of that bucket for the node's model. The weights live in `bench/capabilities/weights.json`, keyed by model id and bucket, as plain numbers relative to the fresh input of one reference model at 1.0. `models.json` does not hold them. A node whose model has no weights, or with a `null` bucket, gives `null`, and the trial's `weighted_tokens` is incomplete for that trial.

| Metric | Unit | Source | Detects | Role | Origin |
|---|---|---|---|---|---|
| `score` | ratio | checkpoints | a change that breaks one checkpoint of a task that still half works | guard | issue |
| `success_rate` | ratio | statuses | a capability that stops working | alarm A1, guard | issue |
| `invalid_trials` | count | statuses | quota or provider trouble that would hide as agent failure | diagnostic | suggested |
| `fresh_input` | tokens | usage | a prompt that grows outside the cached prefix | diagnostic | issue |
| `cache_write_5m`, `cache_write_1h` | tokens | usage | a change of cache TTL or a prefix rewritten each call | diagnostic | issue |
| `cache_read` | tokens | usage | context reread on every call growing with turns | diagnostic | issue |
| `output` | tokens | usage | a worker that writes long reports instead of the status block | diagnostic | issue |
| `reasoning` | tokens | usage | a prompt change that raises thinking for the same result | diagnostic | issue |
| `sent_once` | tokens | derived | a handoff that copies files instead of passing paths | diagnostic | issue |
| `reprocessed` | tokens | derived | a long-lived coordinator whose reread context keeps growing | diagnostic | issue |
| `cache_misses` | count | derived | a prime rebuilt on every send shows as cache_misses above 0 on later calls | diagnostic | suggested |
| `weighted_tokens` | weighted tokens | usage, `weights.json` | a shift to a heavier model or token class | alarm A2 | issue |
| `handoff_in_chars` | chars | comm | a brief that pastes whole files | diagnostic | issue |
| `intake_tokens` | tokens | comm | session-start text or a prime that grows | diagnostic | issue |
| `reply_chars` | chars | comm | a child that returns its log instead of its report | diagnostic | issue |
| `api_calls` | count | counts | extra round trips from split tool batches | diagnostic | issue |
| `turns` | count | counts | a skill that adds confirmation turns | diagnostic | issue |
| `tool_calls` | count | counts | a skill that makes a worker reread the same files | diagnostic | issue |
| `tool_errors` | count | counts | a hook or tool change that makes calls fail (w5 section 2, Cursor) | diagnostic | suggested |
| `redundant_calls` | count | flags | repeated identical reads with no change in between | diagnostic | issue |
| `stalls` | count | flags | a worker hung on a dialog or a lost prompt | diagnostic | issue |
| `crashes` | count | status | a worker that dies without a report | diagnostic | issue |
| `agents` | count | roll-up | a coordinator that spawns a worker for trivial work | diagnostic | issue |
| `depth` | levels | roll-up | a lead that starts a lead, which no check refuses today (r3 section 3) | diagnostic | issue |
| `retries` | count, per kind | ledger | a task that needs an escalation or rework round more often | diagnostic | issue |
| `handoffs` | count | ledger | a flow that adds an extra brief hop | diagnostic | issue |
| `work_s` | seconds | times | a slower flow at equal success | alarm A2 | issue |
| `collect_wait_s` | seconds | times | `fleet wait` running long after a worker stopped | diagnostic | suggested |
| `cpu_s` | seconds | process, runner's tree only | a test or tool loop that burns CPU | diagnostic | issue |
| `peak_mem_bytes` | bytes | process, runner's tree only | a process that holds a growing transcript or suite in memory | diagnostic | issue |
| `cost_per_success` | weighted tokens, tokens, seconds | roll-up | a change that saves per trial but fails more often | diagnostic | issue |
| `accounting_gap` | ratio | accounting check | a collector that double counts or drops usage | diagnostic, invalidates tokens | suggested |
| `unknown_nodes` | count | roll-up | a backend whose usage the collectors cannot see | diagnostic, makes comparisons inconclusive | issue |
| `context_bytes` per item | bytes | static | growth of the session-start text, a skill body or an agent file before any run | alarm A3 | suggested |
| `collect_s` | seconds | runner | collectors that slow the routine run | diagnostic | issue |

No metric was cut.

### 10. Overhead

Version 1 has no run-time instrumentation: it changes no hook and no fleet spawning or run-time code, and every collector runs after the trial over files the run already left. A trial's measured work therefore carries no added cost. The report states the collection time per trial (`collect_s`). Run-time additions, and the on/off measurement they would need, are on the Later list.

### 11. Errors and command contract

- A missing transcript leaves that node's `output` and `reasoning` `null`, and every bucket `null` when no stream shows the node, and raises `unknown_nodes`: a node counts there when any of its five buckets is `null`, and its `weighted_tokens` is then `null`. A collector error makes metrics `null` and prints to stderr. Neither changes an outcome. When a task check raises, the collector prints one line with the exception's type and message to stderr, and the trial keeps no checkpoints.
- A result zeroed after a crash counts as unknown (w2 section 1).
- Results on stdout, JSON when stdout is not a terminal; diagnostics on stderr.
- Every `sl bench run` prints its `run_id` first and writes it into every trial record.

| Command | Does |
|---|---|
| `sl bench run --tier T [--reps N] [--resume]` or `--task T --reps N` | writes the run manifest, runs trials, collects, scores, appends to the ledger; `--resume` continues the latest incomplete run with a matching manifest (section 7) |
| `sl bench gate --run ID [--accept]` | applies A1 to A3 and the guard to that run's complete trial set; the release step. With `--accept` it prints each alarm, stores the accepted alarms in the run manifest and exits 0 |
| `sl bench collect --run DIR` | run tree and totals of a real run folder |
| `sl bench report [--last N]` | the monitoring view |
| `sl bench score --task T [--reps N]` | flat JSON for an optimisation session, or exit 1 when rejected (section 8) |
| `sl bench baseline record --run ID` or `--static` | writes the baseline under the rules of section 7 (G7) |

| Exit | `sl bench run` | `sl bench gate` | Inside `sl release` |
|---|---|---|---|
| 0 | run completed | no alarm | go on to the golden batches |
| 1 | not used | alarm | exit 4 as for scoreboard flags (`release.py:312-314`), overridden by `--accept-flags --bench-run <run_id>` |
| 2 | usage or configuration error | usage or configuration error | exit 2, refused (`docs/release.md:33`) |
| 3 | runner cannot start | incomplete trial set | exit 2, refused; release exit 3 means a failure after the bump (`docs/release.md:34`) |
| 130 | stopped | stopped | exit 130 |

### 12. Tests

- Unit tests on trimmed stream and transcript fixtures, in the `tests/bench/fixtures/*.trim.jsonl` pattern built by `tests/bench/fixtures/make_fixtures.py`. The trimmer keeps `modelUsage`, every `result` event and every usage snapshot of a message id for the accounting fixtures.
- Synthetic trees with known totals: the root total equals the sum of each node's own usage once; a duplicated message id changes nothing; the largest snapshot wins; an unknown stays unknown.
- Scoring table: every checkpoint combination of each task maps to exactly one status.
- Verdict tables: identical inputs never alarm; A1, A2, A3 and the guard each fire on their own minimal case; A2 with null tokens compares work time; `unknown_nodes` above 0 gives `inconclusive`; the gate refuses an incomplete run set and a foreign revision; the guard compares rates, so a candidate of 1 repeat that succeeded passes against a 3 of 3 baseline and 1 of 3 is rejected; `--resume` continues a matching incomplete run, starts a new run when the match is complete, when none matches and on a dirty checkout, and ignores a newer light run at the same HEAD; a slot gets at most two attempts per invocation; a second trial waits for the lock and then runs, a lock whose holder died is free, and `--resume` skips a run whose manifest is locked; `baseline record` refuses a light or incomplete run, keeps the entry of a task at 1 of 3, and A1 fires on 0 of 3 at the next release; a nested trial with C6 failing is `partial`; `accounting_gap` takes the largest bucket. `--accept-flags` without `--bench-run` does not pass a bench alarm; `--bench-run` refuses a run at another revision; the runner takes the next account when the first is signed out and exits 3 when none is usable.
- `sl bench score` exits 1 on a rejected candidate.
- The bench layer command exits 0 when every trial fails.
- Unit normalisation per platform for `ru_maxrss`.
- `metrics.py` callers produce byte-identical output on the existing fixtures.
- Live runs are the coordinator's step, never an implementer task (`AGENTS.md`).

### 13. Rollout

0. Spikes S3 to S5, before any parser code.
1. Record, collectors, roll-up and register on fixtures.
2. Offline tier in the unit layer.
3. Runner and the six light tasks as the `bench` layer, with every file section 6 lists.
4. The four heavy tasks.
5. Baseline, comparison, gate in `sl release`, with `docs/release.md` and the `release.py` docstring updated.
6. `sl bench score` and one page on running an optimisation session.

Each phase is usable alone.

### 14. Out of scope

Dashboards. OpenTelemetry export. Adapters for other harnesses; their fields stay `null`. A judge model. Any hook change and any change to fleet spawning or run-time code in version 1. Run-time stall prevention: the benchmark flags and never interrupts. Any change to how superlite delegates. A lead that starts its own lead: `depth` would show it, no task tests it.

## Suggested additions

Version 1 includes four, all free and all in the register: static context sizes in CI, `accounting_gap`, `cache_misses` and `tool_errors`.

Later:

| Addition | Detects | Size |
|---|---|---|
| Baseline rerun at the baseline revision before an alarm blocks | model or environment drift taken for a regression | one task run per alarm |
| Process counters for fleet workers read in their Stop hook | CPU and memory of workers outside the runner's tree | a hook change and a spike |
| Resend counts from fleet telemetry | prompts lost between spawner and worker | a fleet code change |
| `sl bench overhead` on/off runs | the cost of run-time instrumentation | 6 trials per task |
| Observe first, then gate | a new flaky task blocking releases | none |
| Prime and brief sizes on a stub plan | growth of the generated hand-off texts; `prime_bytes` per run exists already (`history.py:220`) | one generator call in the offline tier |
| Tuning and holdout variants per live task | an optimisation session fitting the gate's tasks | a second variant per live task |
| Account-window quota readings | the real subscription quota a change spends | an account reader |
| Control run without the plugin when a task is added | tasks the model passes alone (w4 section 7) | one run per new task |
| Queue time apart from work time | machine-gate waits counted as work | one more run-time record |
| Tree peak memory by sampling | concurrent memory of a fleet | a sampler during runs |
| Capability 13 in the bench report | one place to read a release | a release run id on golden rows |
| Reuse of a complete run after a dry run or an alarm | 30 trials per rerun | a rule that binds an override to one run id |
| Keeping the old baseline of an accepted alarm | an accepted regression that stops alarming | a second record command and a version check |
| Recognising a quota limit reached mid-trial | a trial scored as a failure though its account ran out | the error text, from its first occurrence |
| Pruning kept trial folders | disk use of streams from failed trials | one age rule |

## Frozen interfaces

| Interface | Location |
|---|---|
| `metrics.py` usage record keys and 0-coercion for its callers | `metrics.py:257-258`, `:412-413`, `:487-489` |
| output estimate from characters | `metrics.py:516` |
| thinking estimate from characters | `metrics.py:517` |
| `lead_plugin` format `<version>+<sha>` | `golden.py:8`, `:186`, `:325` |
| `SUPERLITE_PLUGIN_DIR` plugin selection | `bench/harness.py:50-52` |
| `dispatch_stats` output fields | `bench/harness.py:953`, `:1014-1018` |
| existing layers and their commands | `scripts/test_layers.py:23`, `:31-36`, `:48-53` (additive only) |
| `sl release` steps and exit codes | `docs/release.md:19-36` (one step added between 2 and 3, one option added) |
| telemetry common fields | `telemetry.py:34` |
| `SUPERLITE_HOME` default | `telemetry.py:59`, `history.py:52` |
| `agent_stop.duration_s` meaning | `fleet_io.py:1237` |
| `hillclimb_eval=` line format | `docs/experiments.md:115` |
| `golden_seal.seal` signature | `golden_seal.py:134` |
| `golden_seal._env` and `DROP_ENV` | `golden_seal.py:39`, `:53-63` |
| fleet plugin selection under a seal | `fleet.py:810-814`, `fleet_lead.py:184` |

## Coverage

| Category | State | Basis |
|---|---|---|
| Scope and success criteria | settled | sections 3, 4; scoring rule in section 2; AC1 to AC7 |
| Domain and data model | settled | section 2 |
| Persistence and migration | ruled | baseline tracked and committed in the release commit, trials in `$SUPERLITE_HOME`; `schema: 1` |
| Interfaces and contracts | settled | section 11, `## Frozen interfaces` |
| UI states | n/a | command line only |
| Concurrency and state ownership | ruled | one lock per machine; the gate reads one run id and one valid trial per slot |
| Error handling and recovery | settled | sections 7, 11 |
| Security and privacy | settled | G4 and its pre-write check; no billing check, on the owner's statement that every agent runs on a subscription |
| Performance and limits | ruled | stall thresholds, `accounting_gap` tolerance 0.02, confirmed by S5 |
| Observability | ruled | sections 5, 9; AC3's CPU time and peak memory are unknown for fleet workers in version 1, measured only for the runner's own process tree |
| Testing strategy | settled | section 12 |
| Compatibility | settled | `metrics.py` untouched, no hook change, no change to fleet spawning |
| Rollout | settled | section 13 |
| Research unknowns | settled | S3 to S5 ran on 2026-12-09, results under `## Spikes` |

## Rulings

- Ruling, superseded by the S5 ruling below: `accounting_gap` tolerance is 0.02, provisional (because transcript and session totals should agree once message ids are deduplicated; cost if wrong: valid trials lose token metrics; tune after S5).
- Ruling: stall thresholds are 600 s per tool call and 300 s between API calls (because a full suite run takes minutes and model calls take seconds; cost if wrong: false or missed stall flags, diagnostics only).
- Ruling: Edit, Write, NotebookEdit and any Bash call reset the redundant-call window (because Bash may change files; cost if wrong: some redundant calls are missed).
- Ruling: trial records go to `$SUPERLITE_HOME/bench/trials.jsonl` (because that folder already holds untracked ledgers, `telemetry.py:59`; cost if wrong: a move).
- Ruling: light and heavy trials run with the fleet off except capabilities 10 and 11 (because the fleet refuses in-process `Agent` for superlite roles, r3 section 2; cost if wrong: fleet-only regressions in 1 to 9 go unseen).
- Ruling: checkpoint weights are 1, except the hidden-test share in capability 5 at 3 (because hidden tests carry most of the outcome; cost if wrong: partial scores shift, no alarm changes).
- Ruling: a task's `start/` folder becomes a fresh git repository and `golden_seal.seal` is not touched (because bench tasks are plain folders, not golden cases, `golden_seal.py:134-155`; cost if wrong: a task that needs history gets it from a setup step).
- Ruling: capability 13 stays with the golden suite and `sl bench` reads no golden rows in version 1 (because golden rows carry no run id and hold lead turns, not node usage, `golden.py:76-78`, and a red golden case already stops a release; cost if wrong: two reports to read for one release).
- Ruling: the static context sizes count files only, the session-start text, each skill body and each agent file (because a prime and a brief exist only per plan; cost if wrong: growth of the generated texts shows first in a live trial's tokens).
- Ruling: trials share the caller's `SUPERLITE_HOME`, as golden runs do (because fleet reads its account readings and machine list there; cost if wrong: benchmark sessions add rows to history and may add feedback entries).
- Ruling: a task without a comparable baseline never alarms (because a new model id would otherwise block every change; cost if wrong: one release passes without a comparison for that task).
- Ruling: the 13 answers to council round 1 are written where they apply: no baseline rerun (section 7), plugin under test (6), capability 1 setup, capability 2 forms, plain lint and the task folder (3), nested task route (4), collector-only parser (5), scoring rule (2), run id gate and `unknown_nodes` rule (7), guard inside `sl bench score` (8).

- Ruling: `sl release` resumes only an incomplete matching bench run and reuses a complete one only when `--bench-run` names it (because a provider error should not cost 30 trials again, and a named run needs no selection rule; cost if wrong: 30 more trials after a dry run).
- Decided by the owner after council round 5: a bench alarm is accepted only for the run the maintainer reviewed, named by `--bench-run <run_id>` beside `--accept-flags`.
- Ruling: `--bench-run` also reuses a complete passed run (because the gate checks a named run either way; cost if wrong: one option does two jobs).
- Ruling: a baseline entry is replaced only by an all-success run or by an accepted run (because a sliding task would otherwise disarm A1; cost if wrong: an accepted regression stops alarming until the task succeeds again).
- Decided by the owner in the plan council: the `bench` layer goes stale only on prompt-facing files and the benchmark's own files, not on every script change.
- Decided by the owner after council round 5: the bench step runs before the golden batches, so a stopped or alarmed benchmark costs no golden run.
- Decided by the owner after council round 5: the benchmark checks no billing, because every agent runs on a subscription; an exhausted account is replaced by another one.
- Ruling: a run changes the account, never the model, when an account runs out (because a comparison refuses on other model ids; cost if wrong: a release waits for a quota window instead of finishing on another model).
- Ruling: capability 1 has a build task and a trivial task, and the debugging route is checkpoint Q4 of capability 7 (because one task has one prompt; cost if wrong: one more short session).
- Ruling: the nested task gives the constraint to the root only and hands the lead no prepared brief (because AC4 asks for a constraint initially known only to the orchestrator; cost if wrong: the first hop adds variance, which C5 makes visible).
- Ruling: the root runs on the lead model and effort of the active run config, by the owner's decision (because that is the configuration that ships and the one a fleet lead uses; cost if wrong: one source line and a new baseline).
- Ruling: the stream and stderr of a trial stay in its trial folder unless the trial is a `success` (because a failed trial or an alarm needs them for diagnosis; cost if wrong: disk space until a pruning rule exists).
- Ruling: a login error makes a trial `invalid` by the existing sign-in marks, and a quota limit reached mid-trial is not recognised in version 1 (because no error text is known and the usage check runs before every trial; cost if wrong: one trial scored as a failure).
- Ruling: the baseline side and the candidate side of a comparison use one shape, a repeat with status, checkpoint weights and metric values (because the baseline file holds no node tree; cost if wrong: none, the ledger keeps the nodes).

- Ruling, after spike S5: the tolerance of `accounting_gap` stays 0.02 (because the measured gap was 0.0 in five buckets on one run with a subagent and a resume; cost if wrong: valid trials lose token metrics, visible as `unknown_nodes`).
- Ruling, after spike S5: session totals are the `modelUsage` of the last `result` event per session id (because `usage` leaves out in-process subagents, 1,244 against 1,601 output tokens; cost if wrong: every trial with a subagent fails the accounting check).
- Ruling, after spike S5: a headless root's usage comes from its own transcript and the subagent files beside it, found by session id, and a stream gives no `output` and no `reasoning` (because the stream's values are placeholders and no stop record names these files outside a plan run; cost if wrong: token metrics of headless trials are `null` until the lookup is fixed).

## Open points

- Fleet trials under a seal need a Herdr backend (`fleet.py:108`); a T3-only machine cannot run capabilities 10 and 11.
- `fleet.choose_account` counts live workers through the Herdr client (`worker_backend.py:172-173`). Its behaviour on a machine without Herdr is unchecked; the first light run on such a machine is the check.

## Spikes

| Spike | Question | Decides |
|---|---|---|
| S1 | done: T3 workers leave stop records with transcripts | the transcript collector covers T3 threads |
| S3 | done: transcripts carry `output_tokens_details.thinking_tokens` on every usage object (29,845 of 29,845 across 4 models); streams carry none | `reasoning` is filled from transcripts |
| S4 | done: no message id repeats between a parent transcript and its subagent files (0 of 20 sessions) or between session files (0 of 15,128 ids), and a resume appends to the same file without copying | the rule removes a factor of 2 to 3 within a file and nothing between transcript files |
| S5 | done: transcript counts are final and equal the session's `modelUsage` in all five buckets (gap 0.0); stream counts for `output` are placeholders | the tolerance stays 0.02; `output` is `null` for a call known only from a stream |

Results and numbers: `docs/research/core-9/s3-s5-spike-results.md`.

## Sources

The research reports cited as r1 to r4 (this repository) and w1 to w5 (outside practice) are in `docs/research/core-9/`. Those reports list the outside sources with their URLs.

## Council review

| Member | Round 1 | Round 2 | Round 3 | Round 4 | Round 5 |
| --- | --- | --- | --- | --- | --- |
| astra | CHANGES (5 blocker, 3 should, 0 nit) | skipped | CHANGES (2 blocker, 3 should, 0 nit) | CHANGES (1 blocker, 7 should, 0 nit) | CHANGES (2 blocker, 4 should, 0 nit) |
| sol | CHANGES (4 blocker, 4 should, 0 nit) | skipped | CHANGES (3 blocker, 2 should, 0 nit) | CHANGES (1 blocker, 7 should, 0 nit) | CHANGES (2 blocker, 4 should, 0 nit) |
| opus | CHANGES (1 blocker, 5 should, 2 nit) | CHANGES (0 blocker, 3 should, 2 nit) | CHANGES (0 blocker, 2 should, 1 nit) | CHANGES (0 blocker, 2 should, 2 nit) | APPROVE (0 blocker, 0 should, 1 nit) |
| sonnet | CHANGES (0 blocker, 6 should, 2 nit) | CHANGES (0 blocker, 1 should, 2 nit) | CHANGES (0 blocker, 3 should, 1 nit) | APPROVE (0 blocker, 0 should, 1 nit) | not asked |
| neon | CHANGES (4 blocker, 4 should, 0 nit) | CHANGES (2 blocker, 3 should, 2 nit) | APPROVE (0 blocker, 0 should, 1 nit) | not asked | not asked |
| fable | not asked | not asked | not asked | not asked | CHANGES (0 blocker, 8 should, 0 nit) |

Hard plan: yes (disputed astra-4.3)
Vote after round 5: 3 yes, 3 no; no majority
Open: sol-1.7, sol-3.1, astra-4.6, sol-4.1, sol-4.2, astra-5.1, astra-5.2, astra-5.3, astra-5.4, astra-5.5, astra-5.6, sol-5.1, sol-5.2, sol-5.3, sol-5.4, sol-5.5, sol-5.6, fable-5.1, fable-5.2, fable-5.3, fable-5.4, fable-5.5, fable-5.6, fable-5.7, fable-5.8

Every id in the `Open` line has a ledger entry: 19 are fixed in this text after round 5, and 6 (sol-1.7, sol-3.1, sol-4.1, sol-5.1, sol-5.2, astra-5.1) are declined by the owner's decision that the benchmark checks no billing. No sixth round ran, so their authors have not confirmed these entries. Astra and Sol skipped round 2 because the prompt exceeded their message limit. The two choices of round 5 (astra-5.3, fable-5.5) are decided by the owner.
