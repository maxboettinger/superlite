# CORE-9 capability benchmark: implementation plan

**Goal:** Build `sl bench`: capability tasks in sealed copies, collectors, trial assembly, roll-up, baseline, alarms A1 to A3 and the guard, a `bench` test layer, a release gate step and `sl bench score`.
**Architecture:** collectors yield nodes and usage per message id; `bench_collect` merges, rolls up, runs checks and scores; `bench_trial` runs one trial; `bench_run` runs trials and appends to the ledger; gate, baseline, report and score read it.
**Tech stack:** Python 3.10+ standard library, pytest through `sl run_tests`, uv, ruff, ty.
**Spec:** docs/plans/2026-12-09-core-9-capability-benchmark.md
**Detail:** tests
**Ticket:** CORE-9
**Wave0:** none
**Edges:** hard
**Max chars:** 82000
**Read first:** docs/plans/2026-12-09-core-9-capability-benchmark.md (the sections your task's Covers line names), bench/harness.py (stream parsing, `dispatch_stats`, `clean_env`), skills/subagent-driven-development/scripts/golden_seal.py (`_env`, `cleanup`)

## Global constraints

- G1 to G9 hold as the design writes them. Values tasks assert: `accounting_gap` tolerance 0.02; stall 600 s per tool call, 300 s between API calls; A2 factor 2.0; A3 factor 1.25 and a skill body of 20,000 bytes or more (the boundary of `tests/scripts/test_skill_guards_941.py:13`); repeats 1 (light) and 3 (release).
- Code lives in `skills/subagent-driven-development/scripts/bench*.py`; `sl bench` runs `bench.py`. Tests live in `tests/bench/test_bench_*.py` and `tests/bench/test_cap_*.py`, fixtures in `tests/bench/fixtures/` (`*.trim.jsonl`).
- A collector puts `bench/` on `sys.path` and runs `import harness`, `import taskmetrics` (as `bench/harness.py:32`, `:45-49`). Glob `skills/subagent-driven-development/scripts/{harness,taskmetrics}*.py` found no shadowing file.
- Every new line keeps the trailing `# O(...)` comment. `uv run ruff check` and `uv run ty check` stay clean. `ty` checks every platform (`pyproject.toml:23`), so `os.wait4`, `os.killpg` and `fcntl.flock` sit behind an `os.name == "nt"` branch (`jsonfile.py:16-38`) or a guarded `import fcntl` (`full_queue.py:23-26`).
- Untracked output goes under `$SUPERLITE_HOME/bench/` (`telemetry.py:59`). Tracked files hold only numbers, ids, versions and model names (G4); a metric field may hold `null`.
- Trials share the caller's `SUPERLITE_HOME`, as golden runs do (design Rulings).
- The benchmark checks no billing (G3). T11 picks accounts with `fleet.choose_account` (`fleet.py:547`).
- A task's `checks.py` and `setup.py` load only through `bench_events.load_module` (T10).
- Never edit `metrics.py`, any hook, fleet spawning code, `golden_seal.py`, `docs/tools.md`, `dispatch.py`, `next_tasks.py`, `autocommit.py`, `commit_task.py`, `findings.py`, `predict.py`, `models.json` or any `backlog*.py`. T31 owns `docs/tools.md` and stays draft. T14 edits only the `LAYERS` list of `fleet_layer.py`.
- No live model call in any implementer test.
- Depth is zero-based: root 0, lead 1, worker 2. The normalised input of a tool call is its JSON with sorted keys and workspace-relative paths; `retries` counts nodes with `retry_of`, per `retry_kind`; `handoffs` counts briefs, task messages and Agent prompts a parent sent to a child.
- Every reader of the ledger computes totals with `rollup(record.nodes, weights, record.session)`: report directly; gate, score and baseline record through `bench_baseline.repeats` (T27), the one conversion of trial records into the `Repeat` shape that both sides of a comparison use. So the accounting rule of design section 2 applies the same way everywhere, and the baseline stores `null` token metrics for a repeat whose gap exceeds the tolerance.
- Weights are the JSON object of `bench/capabilities/weights.json` in the checkout a command works on: `plugin` in T12, `root` in gate, score and baseline record, the script's own checkout in report.
- Only `bench.py` has a `__main__` block and an ArgumentParser. The `bench_*.py` modules have neither, so the doc contract and the `--plan` walk see one tool (`tests/scripts/doc_contract_parsers.py:62-70`).
- Every edge is kept (`**Edges:** hard`). Most are imports of the producer's module in the consumer's tests; T14's edges from T13 and T15 to T20 are ordering waits.
- Spike results (`docs/research/core-9/s3-s5-spike-results.md`; T2, T4, T5, T32 and T33 read it): a stream's `output_tokens` never reaches its final value and a stream carries no thinking count, so `output` and `reasoning` come from transcripts only. Every line of one message id in a transcript carries equal usage. Session totals are the `modelUsage` of a `result` event, never its `usage`.

### Metric producers

Design section 9 has 36 metric names in 35 rows (`cache_write_5m` and `cache_write_1h` share one). Each producer's tests name the metric:

- T1: `score`. T2: the six usage buckets. T6: `cpu_s`, `peak_mem_bytes`. T8: `context_bytes`. T25: `success_rate`, `invalid_trials`.
- T3: `sent_once`, `reprocessed`, `weighted_tokens`, `agents`, `depth`, `retries`, `handoffs`, `work_s`, `collect_wait_s`, `crashes`, `cost_per_success`, `accounting_gap`, `unknown_nodes`.
- T4: `turns`, `tool_calls`, `tool_errors`, `redundant_calls`, `stalls`. T5: `handoff_in_chars`, `reply_chars`.
- T32: `api_calls`, `cache_misses`, `intake_tokens`, `collect_s`.

### Frozen interfaces (FROZEN)

The design's `## Frozen interfaces` table holds, unchanged. Seam checks: T2 (existing `tests/bench/test_metrics.py`), T4 (`dispatch_stats`), T14 (existing layers), T28 (release steps and exit codes).

## Coverage

| Category | State | Basis |
|---|---|---|
| Research unknowns | settled | S3, S4, S5 ran on 2026-12-09 (`docs/research/core-9/s3-s5-spike-results.md`) |
| Scope and success criteria | settled | sections 2 to 4 |
| Domain and data model | settled | sections 1, 2 |
| Persistence and migration | ruled | `schema: 1` |
| Interfaces and contracts | settled | section 11 |
| UI states | n/a | command line |
| Concurrency and state ownership | ruled | T11, T26 |
| Error handling and recovery | settled | sections 7, 11 |
| Security and privacy | settled | G4, T27 |
| Performance and limits | ruled | Rulings, T32 |
| Observability | ruled | sections 5, 9 |
| Testing strategy | settled | section 12 |
| Compatibility | settled | frozen interfaces |
| Rollout | settled | section 13 |

The design headings Understanding, Suggested additions, Sources and Council review need no task.

## Coordinator steps

- Spikes S3, S4 and S5 ran before any dispatch. S5 keeps the tolerance at 0.02 (measured gap 0.0) and adds T33, because a headless root's final counts are only in its transcript.
- Ruling: sequential [chain-b52b] - each step imports and runs the module before it: usage parser, session transcripts, collector, trial assembly, trial launch, run loop, command, layer.
- Fill `weights.json` from published price ratios before the first live run.
- `sl bench baseline record --static` after T27; first light run after T14; first release-tier run after T28 on a Herdr machine.

## Main diagram

```mermaid
flowchart LR
  RUN["bench_run: lock, manifest, account"] --> TRIAL["bench_trial: sealed copy, claude -p"]
  TRIAL --> COL["collectors"]
  COL --> ASM["bench_collect: merge ids, checks, hidden tests"]
  ASM --> ROLL["bench_rollup"]
  ASM --> REC["TrialRecord"]
  TRIAL --> CLEAN["cleanup in finally"]
  REC --> LEDGER["trials.jsonl via bench_run"]
  LEDGER --> GATE["bench_gate: A1 A2 A3 guard"]
  GATE --> BASE["bench_baseline"]
  LEDGER --> REP["bench_report"]
  SCORE["bench_score"] --> RUN
  REL["sl release"] --> RUN
```

## File structure

Each task's `Owns` line names its files.

## Task graph

```mermaid
flowchart LR
  T1[records and scoring]
  T2[usage parser]
  T3[roll-up]
  T4[stream collector]
  T5[ledger collector]
  T6[process collector]
  T7[metric register]
  T8[static sizes]
  T9[offline capabilities]
  T10[event view and loader]
  T11[run loop]
  T12[trial launch]
  T13[sl bench cli]
  T14[bench layer]
  T15[route-build]
  T16[route-trivial]
  T17[brainstorm-batch]
  T18[plan-lint]
  T19[debug-root]
  T20[delegate-research]
  T21[tdd]
  T22[review-fix]
  T23[fleet-exec]
  T24[nested-delegation]
  T25[report]
  T26[gate verdicts]
  T27[baseline]
  T28[release step]
  T29[score]
  T30[optimisation page]
  T31[tools doc rows]
  T32[trial assembly]
  T33[session transcripts]
  %% taskgraph
  T1 --> T33
  T2 --> T33
  T33 --> T5
  T33 --> T32
  T1 --> T2
  T1 --> T3
  T1 --> T4
  T2 --> T4
  T1 --> T5
  T2 --> T5
  T1 --> T7
  T1 --> T9
  T1 --> T32
  T2 --> T32
  T3 --> T32
  T4 --> T32
  T5 --> T32
  T10 --> T32
  T6 --> T32
  T1 --> T12
  T6 --> T12
  T10 --> T12
  T32 --> T12
  T1 --> T11
  T12 --> T11
  T11 --> T13
  T32 --> T13
  T13 --> T14
  T15 --> T14
  T16 --> T14
  T17 --> T14
  T18 --> T14
  T19 --> T14
  T20 --> T14
  T1 --> T15
  T10 --> T15
  T1 --> T16
  T10 --> T16
  T1 --> T17
  T10 --> T17
  T1 --> T18
  T10 --> T18
  T1 --> T19
  T10 --> T19
  T1 --> T20
  T10 --> T20
  T1 --> T21
  T10 --> T21
  T1 --> T22
  T10 --> T22
  T1 --> T23
  T10 --> T23
  T1 --> T24
  T10 --> T24
  T1 --> T25
  T3 --> T25
  T1 --> T27
  T3 --> T27
  T8 --> T27
  T1 --> T26
  T8 --> T26
  T9 --> T26
  T27 --> T26
  T11 --> T29
  T26 --> T29
  T27 --> T29
  T13 --> T28
  T13 --> T30
  T13 --> T31
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 records and scoring :t1, 0, 515s
  T3 roll-up :t3, 515, 545s
  T27 baseline record and comparison :t27, 1060, 513s
  T26 gate verdicts :t26, 1573, 561s
  T12 trial launch in a sealed copy :t12, 2669, 523s
  T11 run loop lock and resume :t11, 3192, 539s
  T13 sl bench command :t13, 3731, 508s
  T14 bench test layer :t14, 4239, 536s
  section lane 2
  T10 event view and task loader :t10, 0, 502s
  T2 usage parser :t2, 515, 535s
  T4 stream collector and flags :t4, 1050, 518s
  T32 trial assembly :t32, 2115, 555s
  T29 score for optimisation sessions :t29, 3731, 502s
  T28 release step :t28, 4239, 510s
  section lane 3
  T6 process collector :t6, 0, 490s
  T24 nested-delegation :t24, 515, 515s
  T33 session transcripts :t33, 1050, 500s
  T5 transcript and ledger collector :t5, 1550, 564s
  T30 optimisation session page :t30, 4239, 482s
  section lane 4
  T8 static context sizes :t8, 0, 490s
  T9 offline capabilities 4 8 12 :t9, 515, 510s
  T25 report :t25, 1060, 502s
  section lane 5
  T7 metric register and weights :t7, 515, 502s
  section lane 6
  T19 debug-root :t19, 515, 497s
  T20 delegate-research :t20, 1013, 490s
  section lane 7
  T21 tdd :t21, 515, 497s
  T16 route-trivial :t16, 1013, 484s
  section lane 8
  T22 review-fix :t22, 515, 497s
  section lane 9
  T17 brainstorm-batch :t17, 515, 495s
  T15 route-build :t15, 1010, 490s
  section lane 10
  T23 fleet-exec :t23, 515, 495s
  T18 plan-lint :t18, 1010, 490s
```

critical path: T1 → T2 → T33 → T5 → T32 → T12 → T11 → T13 → T14 (79.6 min) · peak width 10 · predicted build 79.6 min · predicted total ≈ 98.3 min

## Section: records and collectors

**Probe entry:** call=bench_usage.parse_usage_lines

### T1 records and scoring · Complexity 3 (O-1) · Est. context 32k
**Owns:** skills/subagent-driven-development/scripts/bench_record.py, tests/bench/test_bench_record.py
**Components:** 1
**LOC owned:** 190
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 1, 2
**Consumes:** none (root)
**Produces:** bench_record.Usage(fresh_input, cache_write_5m, cache_write_1h, cache_read, output, reasoning: int | None) · bench_record.Call(node: str, seq: int, usage: Usage) · bench_record.NodeRecord: the design section 2 groups · bench_record.Checkpoint(id: str, passed: bool, earned: float, possible: float, required: bool) · bench_record.TrialRecord: with `session: Usage | None` (the session totals of the accounting check), `collect_s`, `to_json() -> str`, `from_json(s: str) -> TrialRecord` · bench_record.TrialMeta(run_id: str, slot: tuple[str, int, int], stamp: dict, process: dict | None, invalid_reason: str | None, expected_plugin: str, config_dir: str | None = None): `config_dir` is the Claude config folder the root ran on, None for the default folder · bench_record.RunManifest: `request`, `stamp`, `verdicts`, `accepted_alarms: list[str]` · bench_record.score_trial(cps: list[Checkpoint], invalid_reason: str | None) -> tuple[float | None, str]
  e.g. score_trial([Checkpoint("R1",True,1,1,True)], None) -> (1.0, "success")
  e.g. score_trial([Checkpoint("R1",False,0,1,True), Checkpoint("R2",True,1,1,False)], None) -> (0.5, "failure")
  e.g. score_trial([], "account limit") -> (None, "invalid")
**Test code:** `test_status_table`: every two-checkpoint combination maps to one status; `test_weight_zero_ignored`; `test_weight_zero_passed_roundtrip`: a passing and a failing weight-0 checkpoint keep `passed` True and False through `from_json(to_json())`, with equal score and status; `test_fraction_earned`: weight 3, 2 of 3 passed stores 2.0; `test_roundtrip`: equality and `schema == 1`; `test_null_kept`: `cache_read=None` serialises as `null`; `test_stamp_fields`: `plugin`, `dirty`, `models`, `claude_code`, `backend`, `turn_limit`, `time_limit_s`, no `auth`; `test_manifest_accepted_alarms`: `["A3"]` round-trips; `test_session_roundtrip`: a record with session totals and one with `None` both round-trip.
**Steps:** 1 tests, 2 run: FAIL, 3 implement, 4 run: PASS.

### T2 usage parser · Complexity 5 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/bench_usage.py, tests/bench/test_bench_usage.py, tests/bench/fixtures/usage_dup.trim.jsonl
**Components:** 1
**LOC owned:** 210
**Tests:** fast
**Kind:** design
**Model:** opus
**Covers:** 5
**Consumes:** bench_record.Usage (T1)
**Produces:** bench_usage.parse_usage_lines(text: str) -> dict[str, Usage]: per message id, largest value per bucket · bench_usage.session_totals(text: str) -> Usage | None: the `modelUsage` of the last `result` event per `session_id`, summed over its models and over sessions
  e.g. parse_usage_lines(id "m1" with output 3 then 410) -> {"m1": Usage(..., output=410, ...)}
  e.g. parse_usage_lines(cache_creation_input_tokens 50, no cache_creation object) -> {"m1": Usage(cache_write_5m=50, cache_write_1h=0, ...)}
  e.g. session_totals(session "a" results `modelUsage` output 10 then 30, session "b" output 5) -> Usage(..., output=35, ...)
**Test code:** `test_largest_snapshot_wins`, `test_unsplit_cache_write`, `test_session_totals_two_sessions`: the three examples; `test_bucket_mapping`: one usage object fills the six buckets from their keys; `test_duplicate_id_counts_once`; `test_missing_is_null`: no `cache_read_input_tokens` gives None, a reported 0 gives 0; `test_reasoning_subset`: `thinking_tokens` 30 gives reasoning 30, output unchanged; `test_no_result_none`; `test_no_char_estimate`: text without usage gives no entry; `test_totals_from_model_usage`: a `result` with `usage.output_tokens` 1244 and two `modelUsage` models with `outputTokens` 1601 and 9 gives output 1610; `test_totals_bucket_mapping`: `inputTokens`, `cacheCreationEphemeral5mInputTokens`, `cacheCreationEphemeral1hInputTokens`, `cacheReadInputTokens`, `outputTokens` and `thinkingTokens` fill the six buckets, and a model with only `cacheCreationInputTokens` 50 gives cache_write_5m 50 and cache_write_1h 0; `test_transcript_lines`: transcript lines (type `assistant`, `message.id`, `message.usage`) parse as stream events do.
**Steps:** 1 tests, 2 run: FAIL, 3 implement, 4 run: PASS, then run the existing tests/bench/test_metrics.py as the seam check.

A `result` event's `usage` holds only the root's own calls of one invocation; its `modelUsage` holds the root and its in-process subagents and is cumulative for the session id (spike S5, the field `bench/harness.py:1244-1252` reads).

### T3 roll-up · Complexity 5 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/bench_rollup.py, tests/bench/test_bench_rollup.py
**Components:** 1
**LOC owned:** 240
**Tests:** fast
**Kind:** design
**Model:** opus
**Covers:** 2, 9
**Consumes:** bench_record.NodeRecord (T1) · bench_record.Usage (T1)
**Produces:** bench_rollup.Totals (usage, sent_once, reprocessed, agents, depth, unknown_nodes, weighted_tokens, work_s, collect_wait_s, retries, handoffs, crashes, accounting_gap, peak_mem_bytes, cpu_s) · bench_rollup.rollup(nodes: list[NodeRecord], weights: dict, session: Usage | None = None, tolerance: float = 0.02) -> Totals · bench_rollup.accounting_gap(tree: Usage, session: Usage | None) -> float | None · bench_rollup.cost_per_success(values: list[float | None], statuses: list[str]) -> float | None · bench_rollup.format_total(n: int, unknown: int) -> str
  e.g. rollup([root 100 fresh, child 50 fresh]) -> Totals(usage.fresh_input=150, agents=1, depth=1, accounting_gap=None, ...)
  e.g. format_total(150, 2) -> ">= 150 (unknown_nodes 2)"
  e.g. cost_per_success([10, 20], ["failure", "success"]) -> 30.0
**Test code:** `test_parent_holds_own_usage_only`: depths 0, 1, 2 sum once, agents 2, depth 2; `test_unknown_stays_unknown`: a node with five None buckets gives `unknown_nodes` 1 and the other nodes' sums; `test_partial_unknown_node`: a node whose `output` alone is None counts in `unknown_nodes`, its other four buckets enter the totals, `Totals.usage.output` is the other nodes' sum, `weighted_tokens` is None and the gap leaves `output` out; `test_gap_largest_bucket`: `output` off 10% gives 0.1; `test_gap_over_tolerance_nulls_tokens`: 0.03 nulls tokens, unknown_nodes = node count; `test_gap_in_process_only`; `test_gap_zero_denominator`: None; `test_gap_skips_unknown_bucket`: a tree whose `output` is None is compared in the other four buckets, and a tree with all five None gives None; `test_weighted_missing_model`: None; `test_null_output_work_time_kept`; `test_sent_once_reprocessed`: 10, 5, 3, read 40 give 18 and 40; `test_times_derived`: 0, 60000, 72000 ms give 60 and 12; `test_peak_mem_is_largest`: 7; `test_cpu_from_process_nodes`: 1.5; `test_retries_per_kind`: {"rework": 2, "escalate": 1}; `test_handoffs_count`: 2; `test_crashes_count`: 1; `test_no_success`: None.
**Steps:** 1 tests, 2 run: FAIL, 3 implement, 4 run: PASS.

A bucket of `Totals.usage` is the sum of the node values that are not None, a lower bound while `unknown_nodes` is above 0. For the accounting check `rollup` builds the tree Usage of the root and its in-process children with a bucket None when any of those nodes holds None there, so `accounting_gap` leaves that bucket out.

### T4 stream collector and flags · Complexity 4 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/bench_stream.py, tests/bench/test_bench_stream.py, tests/bench/fixtures/stream_nested.trim.jsonl
**Components:** 1
**LOC owned:** 200
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 5
**Consumes:** bench_usage.parse_usage_lines(text: str) -> dict[str, Usage] (T2) · bench_record.NodeRecord (T1) · bench_record.Call (T1)
**Produces:** bench_stream.collect_stream(text: str) -> tuple[list[NodeRecord], dict[str, Call], dict]: nodes without usage, usage per message id with its node, init fields. The root's node id is the init event's `session_id`, a child's is the tool-use id of the Agent call that started it. Every Call has `output` and `reasoning` None, because a stream never reports their final values (spike S5).
  e.g. collect_stream(one Agent child) -> (2 nodes, child depth 1; {"m7": Call("<child>", 3, Usage(..., output=None, reasoning=None))}; {"plugins": [...], "model": ..., "session_id": "s1"})
**Test code:** `test_child_by_parent_tool_use_id`: 2 nodes, depth 1, the child's id is that tool-use id and the root's is the session id; `test_stream_output_null`: a stream `output_tokens` of 16 gives `output` None and `reasoning` None, the other four buckets kept; `test_init_session_id`; `test_calls_per_message_id`: child ids map to the child; `test_init_plugin_path`; `test_tool_counts`: 3 tool uses, 1 `is_error` give 3 and 1; `test_redundant_call`: same input and result hash flags 1, an Edit between flags 0; `test_stall_tool_gap`: 601 s flags 1, 599 s 0; `test_stall_api_gap`: 301 s flags 1; `test_missing_result_is_crashed`; `test_turns_from_result`: `num_turns` 7 gives 7; `test_dispatch_stats_unchanged`: equal to a stored copy (seam check).
**Steps:** 1 tests, 2 run: FAIL, 3 implement, 4 run: PASS.

### T5 transcript and ledger collector · Complexity 5 (O-1) · Est. context 42k
**Owns:** skills/subagent-driven-development/scripts/bench_ledger.py, tests/bench/test_bench_ledger.py, tests/bench/fixtures/ledger_run/
**Components:** 2
**LOC owned:** 230
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 5
**Consumes:** bench_usage.parse_usage_lines(text: str) -> dict[str, Usage] (T2) · bench_record.NodeRecord (T1) · bench_record.Call (T1) · bench_session.collect_session(transcript: Path) -> tuple[list[NodeRecord], dict[str, Call]] (T33)
  e.g. collect_session(s1.jsonl) -> (1 node "s1", {"m1": Call("s1", 0, Usage(output=258, ...))})
**Produces:** bench_ledger.collect_run(run_dir: Path) -> tuple[list[NodeRecord], dict[str, Call]] · bench_ledger.transcript_paths(run_dir: Path) -> dict[str, Path]: node id to the transcript file its stop record names
  e.g. collect_run(a lead and two workers) -> (3 nodes, workers' parent the lead, one `retry_kind` "rework" from `FR1`; calls by message id)
**Test code:** `test_stop_records_name_transcripts`: each transcript's ids map to its node; `test_worker_session`: a worker's transcript with one subagent file gives the worker node and a child whose id is the meta's `toolUseId` and whose parent is the worker, the child's depth is the worker's plus 1, the worker keeps its own `launch`, `role` and `model`, and the worker's message ids map to the worker's id; `test_headless_session_root_added`: a stop record that names `<session id>/subagents/agent-<id>.jsonl`, with no fleet node for that session, gives a root node with the session id and the child under it; `test_session_read_once`: two stop records of one session give each node once; `test_missing_transcript_null`: no calls for that node; `test_lead_link_via_lead_sd`; `test_retry_kinds`: `FR2` rework, `repeat of` rerun; `test_handoff_chars`: a 1,200-character brief gives 1200; `test_reply_chars`: a 300-character report gives 300; `test_dead_worker_crashed`; `test_process_fields_null`: fleet nodes have `method` None; `test_transcript_paths`: a lead and a worker give two entries under their node ids, a node without a stop record none.
**Steps:** 1 tests, 2 run: FAIL, 3 implement, 4 run: PASS.

A stop record names either a session's transcript `<session id>.jsonl` (a fleet node, `hooks/capture-worker-stop`) or a file `<session id>/subagents/agent-<id>.jsonl` under it (an in-process subagent, `hooks/capture-agent-stop`, written only inside a plan run). `collect_run` reads every such session once with `bench_session.collect_session(<session id>.jsonl)`; a file that does not exist gives T33's root without calls. When a fleet node owns the transcript, `collect_run` drops T33's root node and keeps the fleet node with its own fields. It puts the fleet node's id on the root's calls and on the `parent` of the root's children, and adds the fleet node's depth to every child's depth (a worker at depth 2 has its child at 3). With no such fleet node T33's root stays, with the session id. Children keep T33's ids, so every collector names a subagent by the same id.

### T33 session transcripts · Complexity 3 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/bench_session.py, tests/bench/test_bench_session.py, tests/bench/fixtures/session_run/
**Components:** 1
**LOC owned:** 130
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 5
**Consumes:** bench_usage.parse_usage_lines(text: str) -> dict[str, Usage] (T2) · bench_record.NodeRecord (T1) · bench_record.Call (T1) · fleet_io.session_transcript(w: dict) -> Path | None (existing)
  e.g. parse_usage_lines(id "m1" on two lines, output 258 on both) -> {"m1": Usage(..., output=258, ...)}
**Produces:** bench_session.find_transcript(session_id: str, work: Path, config_dir: str | None) -> Path | None · bench_session.collect_session(transcript: Path) -> tuple[list[NodeRecord], dict[str, Call]]: the root node and one node per `subagents/agent-*.jsonl` file beside the transcript, with the usage per message id and its node
  e.g. find_transcript("s1", work, None) -> <home>/.claude/projects/<folder of work>/s1.jsonl
  e.g. collect_session(s1.jsonl with id m1, one subagent file with id m9 whose meta has toolUseId "tu1") -> (2 nodes, "s1" at depth 0 and "tu1" at depth 1 with parent "s1"; {"m1": Call("s1", 0, Usage(output=258, reasoning=157, ...)), "m9": Call("tu1", 0, Usage(...))})
**Test code:** the examples; `test_find_account_folder`: config_dir D finds `D/projects/<folder>/s1.jsonl`; `test_find_missing_none`; `test_lines_count_once`: an id on two lines with output 258 gives output 258; `test_reasoning_from_transcript`: `output_tokens_details.thinking_tokens` 157 gives reasoning 157; `test_node_fields`: the root has `launch` "headless", a child `launch` "agent", `role` from the meta's `agentType` and `model` from its lines; `test_nested_parent`: a subagent whose `toolUseId` is an Agent call in another subagent's file has that subagent as parent and depth 2; `test_subagent_without_meta`: the node's id is the file's agent id and its parent the root; `test_no_subagents_folder`: one node; `test_missing_root_file`: a path that does not exist gives the root node without calls and the nodes of the subagent files beside it. Fixture lines are synthetic (G4). `HOME` points at a temporary folder.
**Steps:** 1 tests, 2 run: FAIL, 3 implement, 4 run: PASS.

A headless session writes `<config folder>/projects/<folder of its working directory>/<session id>.jsonl`, and each in-process subagent writes `<session id>/subagents/agent-<id>.jsonl` beside it with `agent-<id>.meta.json` (`toolUseId`, `agentType`, `model`, `spawnDepth`). `find_transcript` calls `fleet_io.session_transcript` (`fleet_io.py:675`) with `session`, `launch.cwd` (`work` as given) and `launch.env.CLAUDE_CONFIG_DIR`, the key left out when `config_dir` is None; that function maps the working directory and its resolved form to the folder name. Node ids match T4's: the session id for the root, `toolUseId` for a child. No stop record names these files in a trial without a plan run (`hooks/capture-agent-stop:5`).

### T6 process collector · Complexity 2 (O-1) · Est. context 26k
**Owns:** skills/subagent-driven-development/scripts/bench_process.py, tests/bench/test_bench_process.py
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 5
**Consumes:** none (standard library)
**Produces:** bench_process.run_measured(cmd: list[str], env: dict[str, str], cwd: Path, timeout_s: float, stdout: Path | None = None, stderr: Path | None = None) -> dict: `returncode`, `cpu_s`, `peak_mem_bytes`, `method`, `timed_out` · bench_process.maxrss_bytes(value: int, platform: str) -> int
  e.g. run_measured(["python3", "-c", "pass"], env, tmp, 10) -> {"returncode": 0, "cpu_s": 0.02, "peak_mem_bytes": 9000000, "method": "exit", "timed_out": False}
  e.g. maxrss_bytes(1024, "linux") -> 1048576; maxrss_bytes(1024, "darwin") -> 1024
**Test code:** `test_maxrss_units`: the second example; `test_run_measured_exit`: returncode 0, `method` "exit", `timed_out` False, cpu_s >= 0, peak_mem_bytes > 0; `test_output_to_files`: a child that prints `o` and writes `e` to stderr fills the two named files and leaves the caller's stdout and stderr empty; `test_output_dropped`: without the two paths the caller's streams stay empty too. Both group tests use a root that starts a `sleep 30` child in its group and writes `ready` to its stdout file: `test_timeout_kills_group`: timeout 0.5 returns `timed_out` True within 5 s; `test_interrupt_kills_group`: a KeyboardInterrupt after `ready` is raised again. Each then polls up to 5 s until neither process still runs, because a killed descendant can stay a zombie until its adoptive parent reaps it.
**Steps:** 1 tests, 2 run: FAIL, 3 implement behind the platform guard, 4 run: PASS and `uv run ty check`.

`run_measured` sends the child's stdout and stderr to the named files, or to `os.devnull` for `None`, and gives it `DEVNULL` as stdin (as `bench/harness.py:241`), so a child never writes to the caller's streams. On a timeout and on a KeyboardInterrupt it kills its process group and reaps its direct child before it returns or re-raises.

### T7 metric register and weights · Complexity 2 (O-1) · Est. context 28k
**Owns:** bench/capabilities/metrics.json, bench/capabilities/weights.json, tests/bench/test_bench_register.py
**Components:** 1
**LOC owned:** 140
**Tests:** fast
**Kind:** mechanical
**Model:** sonnet
**Covers:** 9
**Consumes:** bench_record.NodeRecord (T1)
**Produces:** none (data files; `weights.json` starts as `{"models": {}}`)
**Test code:** `test_every_numeric_field_registered`: each numeric NodeRecord field has an entry with non-empty `detects`; `test_register_rows`: the 36 names of design section 9 with their roles; `test_producer_named`: each entry names its task from `### Metric producers`; `test_weights_shape`; `test_g4_values`: no string holds `/` or `@`.
**Steps:** 1 tests, 2 run: FAIL, 3 write the files, 4 run: PASS.

## Section: offline tier

**Probe entry:** none (checks over the repository's own files)

### T8 static context sizes · Complexity 2 (O-1) · Est. context 28k
**Owns:** skills/subagent-driven-development/scripts/bench_static.py, tests/bench/test_bench_static.py
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 6
**Consumes:** none (repository files)
**Produces:** bench_static.context_bytes(root: Path) -> dict[str, int]: `session-start`, each `skills/*/SKILL.md`, each `agents/*.md`, `total` · bench_static.a3_alarms(now: dict[str, int], base: dict[str, int] | None) -> list[str]
  e.g. a3_alarms({"skills/x/SKILL.md": 20000}, None) -> ["skills/x/SKILL.md 20000 bytes, cap 20000"]
  e.g. a3_alarms({"total": 126}, {"total": 100}) -> ["total 126 over 1.25 x 100"]
**Test code:** the two examples; `test_sizes_per_item`: a fixture tree gives each file's byte size and their sum as `total`; `test_no_static_baseline_cap_only`: base None, total 10^6 gives []; `test_equal_no_alarm`; `test_cap_boundary`: 19,999 bytes give []. The repository's own skills are already held under the cap by `tests/scripts/test_skill_guards_941.py:48`.
**Steps:** 1 tests, 2 run: FAIL, 3 implement, 4 run: PASS.

### T9 offline capabilities 4, 8, 12 · Complexity 4 (O-1) · Est. context 29k
**Owns:** skills/subagent-driven-development/scripts/bench_offline.py, tests/bench/test_bench_offline.py, tests/bench/fixtures/offline/
**Components:** 1
**LOC owned:** 170
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 3
**Consumes:** bench_record.Checkpoint (T1)
**Produces:** bench_offline.run_offline(root: Path) -> dict[str, list[Checkpoint]]: keys `dispatch-order`, `resume`, `corrections`
  e.g. run_offline(checkout) -> {"dispatch-order": [Checkpoint("D1",True,1,1,False), ...], ...}
**Test code:** `test_dispatch_order`: D1 to D3 passed; `test_resume`: U1 to U3 passed; `test_corrections`: K1 to K3 passed; `test_broken_order_fails_d3`: two swapped tasks give D3 passed False. Each check runs existing `sl` tools on a stub plan in a temporary copy.
**Steps:** 1 tests, 2 run: FAIL, 3 implement, 4 run: PASS.

## Section: runner

**Probe entry:** none (`sl bench run` starts model sessions; its cases are named tests)

### T10 event view and task loader · Complexity 3 (O-1) · Est. context 25k
**Owns:** skills/subagent-driven-development/scripts/bench_events.py, tests/bench/test_bench_events.py, pyproject.toml
**Components:** 1
**LOC owned:** 140
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 3
**Consumes:** none (raw stream)
**Produces:** bench_events.Event(i: int, kind: str, name: str, input: dict, text: str, turn: int) · bench_events.events(text: str) -> list[Event] · bench_events.first_index(evs: list[Event], kind: str, names: set[str]) -> int | None · bench_events.load_module(path: Path) -> ModuleType: by path through `importlib.util.spec_from_file_location`, named `bench_task_<task id>_<stem>`
  e.g. events(Skill brainstorming then Edit) -> [Event(0,"tool","Skill",{"skill":"superlite:brainstorming"},"",1), Event(1,"tool","Edit",{...},"",1)]
  e.g. first_index(that, "tool", {"Edit","Write"}) -> 1
  e.g. load_module(tasks/route-build/checks.py).__name__ -> "bench_task_route-build_checks"
**Test code:** the examples; `test_turn_numbers`: a second assistant message gives turn 2; `test_assistant_text`: kind "text"; `test_two_checks_no_collision`: two tasks' `checks.py` load as two modules and `checks` stays out of `sys.modules`; `test_pyproject_excludes_tasks`: the ty list holds `bench/capabilities/tasks/**` (`pyproject.toml:46-52`) and the ruff list holds `bench/capabilities/tasks` (`:70-76`), each in the form of its neighbours. T10 adds that exclude because T15 to T24 wait for it and their fixtures hold planted defects.
**Steps:** 1 tests, 2 run: FAIL, 3 implement, 4 run: PASS.

### T32 trial assembly · Complexity 6 (O-1) · Est. context 46k
**Owns:** skills/subagent-driven-development/scripts/bench_collect.py, tests/bench/test_bench_collect.py, tests/bench/fixtures/collect_run/
**Components:** 1
**LOC owned:** 270
**Tests:** fast
**Kind:** design
**Model:** opus
**Covers:** 2, 5, 11
**Consumes:** bench_stream.collect_stream(text: str) -> tuple[list[NodeRecord], dict[str, Call], dict] (T4) · bench_ledger.collect_run(run_dir: Path) -> tuple[list[NodeRecord], dict[str, Call]] (T5) · bench_ledger.transcript_paths(run_dir: Path) -> dict[str, Path] (T5) · bench_usage.session_totals(text: str) -> Usage | None (T2) · bench_rollup.rollup(nodes: list[NodeRecord], weights: dict, session: Usage | None = None, tolerance: float = 0.02) -> Totals (T3) · bench_events.load_module(path: Path) -> ModuleType (T10) · bench_record.score_trial(cps: list[Checkpoint], invalid_reason: str | None) -> tuple[float | None, str] (T1) · bench_process.run_measured(cmd: list[str], env: dict[str, str], cwd: Path, timeout_s: float, stdout: Path | None = None, stderr: Path | None = None) -> dict (T6) · bench_session.find_transcript(session_id: str, work: Path, config_dir: str | None) -> Path | None (T33) · bench_session.collect_session(transcript: Path) -> tuple[list[NodeRecord], dict[str, Call]] (T33)
  e.g. collect_run(run_dir) -> (3 nodes, {"m1": Call("w1", 2, Usage(...))})
  e.g. rollup(nodes, {}, session) -> Totals(accounting_gap=0.0, ...)
  e.g. collect_session(s1.jsonl) -> (1 node "s1", {"m1": Call("s1", 0, Usage(output=258, ...))})
**Produces:** bench_collect.merge_calls(parts: list[dict[str, Call]], nodes: list[NodeRecord]) -> dict[str, Call] · bench_collect.collect_nodes(stream: Path | None, run_dirs: list[Path], session: Path | None = None) -> tuple[list[NodeRecord], Usage | None, Totals] · bench_collect.run_hidden(task: Path, work: Path) -> dict[str, bool] · bench_collect.collect_trial(stream: Path, run_dirs: list[Path], work: Path, task: Path, meta: TrialMeta, weights: dict) -> TrialRecord
  e.g. merge_calls([{"m1": Call("root",4,Usage(output=None,cache_read=100,...))}, {"m1": Call("w1",2,Usage(output=410,cache_read=90,...))}], nodes) -> {"m1": Call("w1",2,Usage(output=410,cache_read=100,...))}
  e.g. collect_trial(stream, [], work, tasks/route-build, TrialMeta("r1", ("route-build", 1, 1), stamp, {"cpu_s": 1.5, "peak_mem_bytes": 7, "method": "exit"}, None, "<checkout>"), weights) -> TrialRecord(collect_s=0.4, ...)
**Test code:** `test_same_id_stream_and_transcript`: `m1` in the parent's stream (output None, cache_read 100) and the child's transcript (output 410, cache_read 90) gives one call on the child, output 410, cache_read 100, counted once; `test_call_counts`: cache_read 50, 0, 60 give api_calls 3, cache_misses 1, intake_tokens the first call's input; `test_node_usage_from_calls`: a node with no call keeps null usage; `test_session_fills_output`: `m1` with `output` None in the stream and 258 in the root's transcript gives the root `output` 258; `test_session_nodes_merge_by_id`: the stream's root and child, the session's nodes with the same ids and a run folder's node with the child's id give 2 nodes, the stream's fields kept and its None fields filled; `test_missing_session_unknown`: a stream with no transcript, whose other four buckets equal the session totals, leaves the root's `output` None, keeps those four buckets, gives `unknown_nodes` 1 and `weighted_tokens` None; `test_node_without_meta_joins_stream_child`: a session node `a81` whose call `m3` the stream holds on child `tu1` gives one node `tu1`; `test_parent_from_session`: the stream links a nested child to the root and its meta names the outer subagent, so its parent is the outer subagent and its depth 2; `test_fleet_node_under_root`: a run folder's lead at depth 1 with parent None ends with the stream root's id as parent; `test_trial_finds_transcript`: `collect_trial` passes the transcript that `find_transcript` returns for the init event's `session_id`, `work` and `meta.config_dir`; `test_session_gap_applied`: gap 0.03 nulls the token metrics; `test_checks_loaded_by_path`; `test_check_gets_transcripts`: a `check` with a fifth parameter `transcripts` gets node id to transcript text for the run folders' nodes, a missing file left out, and a `check` with four parameters is called with four; `test_hidden_results`: 2 of 3 passing give {"a": True, "b": True, "c": False}, and the runner's printed summary stays off the caller's stdout; `test_hidden_timeout_no_credit`: a hidden test that starts a `sleep 30` child and hangs, at limit 1 s, gives `{}`, no `invalid` status, and no process of the runner's group still runs within 5 s; `test_hidden_runner_missing_invalid`: a runner that returned without a result file gives status `invalid`, reason `hidden runner`; `test_collect_s_recorded`: float >= 0; `test_collector_error_nulls`: null metrics, a stderr line, same outcome; `test_root_process_in_totals`: `meta.process` with cpu_s 1.5 and peak_mem_bytes 7 lands on the root node and in Totals; `test_foreign_plugin_invalid`: an init event naming another plugin path than `meta.expected_plugin` gives status `invalid`; `test_invalid_reason_passes`: `meta.invalid_reason` "account" gives `invalid` with that reason.
**Steps:** 1 tests, 2 run: FAIL, 3 implement, 4 run: PASS.

`collect_trial` runs the collectors, `merge_calls`, `rollup` with the session totals, `run_hidden`, the task's `check` and `score_trial`, in that order. It takes the `session_id` of the stream's init event, finds the root's transcript with `find_transcript(session_id, work, meta.config_dir)` and passes it to `collect_nodes` as `session`, which adds the nodes and calls of `collect_session`. A node id found in more than one source is one node (`test_session_nodes_merge_by_id`): the sources are read in the order stream, session transcripts, run folders, and a field takes the first value that is not None, except `parent` and `depth`, which the session transcripts give first because a meta file names the nesting. Before nodes merge by id and before `merge_calls`, a session or run-folder node whose id no stream node has, and that shares a message id with a stream node below the root, takes that stream node's id: on the node, on its calls in that source and on the `parent` of its children. This joins a subagent file that has no meta file to its stream child. A run-folder node at depth 1 with no parent takes the stream root's id as parent, because the root started it. A message id in two artifacts counts once, on the deeper node and at equal depth on the node of the earlier source, with the largest value per bucket that is not None (design section 5). `sl bench collect --run DIR` calls `collect_nodes`. `run_hidden` runs the files under `<task>/hidden/` as the existing scorer does (`bench/harness.py:1102-1111`): `uv run --no-project --with pytest python -m pytest <hidden> -q -p no:cacheprovider --junitxml=<file>` in `<work>` with `PYTHONPATH=<work>` and a 900 s limit. It starts the command through `run_measured` without output paths, so the runner's output is dropped and a timeout ends the runner's whole process group. The timeout check comes first: on `timed_out` it returns `{}` without looking for the result file, and the trial goes on to cleanup. For a runner that returned it reads test function name to passed from the JUnit file. A missing `uv` (`OSError`) or a returned runner without a result file makes the trial `invalid` with reason `hidden runner`. A task without `hidden/` gives `{}`. `collect_trial` stores the session totals in the record's `session` field. A task's `check` may take a fifth parameter `transcripts` (nested-delegation reads the lead's and the worker's tool calls there, design section 4); `collect_trial` then passes node id to transcript text, from `transcript_paths` of every run folder.

### T12 trial launch in a sealed copy · Complexity 5 (O-1) · Est. context 34k
**Owns:** skills/subagent-driven-development/scripts/bench_trial.py, tests/bench/test_bench_trial.py
**Components:** 1
**LOC owned:** 220
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 6
**Consumes:** golden_seal.cleanup(clone: Path) -> None (existing) · golden_seal._env() -> dict[str, str] (existing) · harness.clean_env() -> dict[str, str] (existing) · accounts.is_default_dir(path: str, env=None) -> bool (existing) · accounts.sign_in_screen(screen: str | None) -> bool (existing) · run_config.resolve() -> dict (existing) · bench_process.run_measured(cmd: list[str], env: dict[str, str], cwd: Path, timeout_s: float, stdout: Path | None = None, stderr: Path | None = None) -> dict (T6) · bench_collect.collect_trial(stream: Path, run_dirs: list[Path], work: Path, task: Path, meta: TrialMeta, weights: dict) -> TrialRecord (T32) · bench_record.TrialMeta, bench_record.TrialRecord (T1) · bench_events.load_module(path: Path) -> ModuleType (T10)
  e.g. run_measured(["claude", "-p", ...], env, work, 1800) -> {"returncode": 0, ...}
**Produces:** bench_trial.run_trial(task: Path, slot: tuple[str, int, int], run_id: str, plugin: Path, account: tuple[str, str]) -> TrialRecord: `account` is (name, config folder) · bench_trial.make_work(task: Path, work: Path) -> Path · bench_trial.trial_env(account_dir: str) -> dict[str, str] · bench_trial.stamp(plugin: Path, task: Path) -> dict: the stamp fields of design section 2 for one task
  e.g. run_trial(tasks/route-build, ("route-build", 1, 1), "r1", checkout, ("a", "<dir>")) -> TrialRecord(...)
  e.g. make_work(tasks/route-build, tmp) -> tmp/work: a repository on `main` with one commit and no remote
  e.g. stamp(checkout, tasks/route-build) -> {"plugin": "1.9.9+abc1234", "dirty": False, "models": {"root": "opus"}, "claude_code": "2.1.0", "backend": "in-process", "turn_limit": 40, "time_limit_s": 1800}
**Test code:** `test_make_work_one_commit`: rev count 1, no remote; `test_env_drops_caller_identity`: the caller's `T3CODE_THREAD_ID`, `SUPERLITE_HARNESS` and `CLAUDE_CODE_SESSION_ID` are absent and `GH_CONFIG_DIR` equals `golden_seal._env()["GH_CONFIG_DIR"]`; `test_default_dir_unset`: a default dir leaves `CLAUDE_CONFIG_DIR` unset and gives `TrialMeta.config_dir` None, another sets both to that folder; `test_cmd_pins_sources`: `--setting-sources ""`, `--plugin-dir <checkout>`, `--allowedTools` and `--max-turns` from `task.json`, `--model` and `--effort` from the run config's lead entry; `test_stamp_from_task`: `max_turns` 40 and `time_limit_s` 1800 in `task.json`, a lead model `opus` and a fake `claude` that prints `2.1.0` give `turn_limit` 40, `time_limit_s` 1800, `models` {"root": "opus"}, `claude_code` "2.1.0" and `backend` "in-process", and `fleet` true gives "pane"; `test_stream_outside_work`: the root's stdout is `stream.jsonl` and its stderr `stderr.txt` in the trial folder, and `collect_trial` gets that stream path; `test_trial_folder_kept_unless_success`: gone after a `success`, kept after a `failure`; `test_login_error_invalid`: a fake claude that prints `Not logged in` and exits 1 before the init event passes `invalid_reason` "account" in `TrialMeta`; `test_mark_in_green_stream_ignored`: the same text inside a tool result of a session that ends without an error changes nothing; `test_fleet_setup_then_placement`: `setup.py`, `<work>/.superlite`, then `SL fleet placement local` for both run folders, before the root; `test_superlite_folder_kept`: a file `setup.py` wrote into `<work>/.superlite` is still there when the root starts; `test_allowed_tools_joined`: `allowed_tools` ["Bash", "Read"] gives `--allowedTools Bash,Read`; `test_order_collect_then_cleanup`; `test_cleanup_on_error`: cleanup runs when claude or `collect_trial` raises; `test_interrupt_skips_collect`: a KeyboardInterrupt in the root session calls cleanup and not `collect_trial`; `test_spawn_failure_invalid_record`: a `claude` that cannot start returns a record with status `invalid`, reason `spawn`, and cleanup ran. Fake `claude` on PATH; `SL` patched.
**Steps:** 1 tests, 2 run: FAIL, 3 implement, 4 run: PASS.

`trial_env` is `golden_seal._env()` minus every `T3CODE_` key, `SUPERLITE_HARNESS` (read at `hooks/superlite-state.sh:320`) and what `clean_env` drops (`bench/harness.py:224-228`), plus `CLAUDE_CONFIG_DIR` unless `is_default_dir`. `run_trial` passes `[<work>/.superlite]` as `run_dirs`; `collect_run` reaches a lead's run folder through the `lead_sd` of the root's fleet record. `run_trial` creates `<work>/.superlite` with `exist_ok`, because a task's `setup.py` may have written there. `task.json` holds `id`, `version`, `capability`, `tier`, `checkpoints`, `required`, `decision_keys`, `allowed_tools` (a list of tool names, passed joined by commas), `max_turns`, `time_limit_s` and `fleet`. The command pins settings sources, allowed tools, model and turn limit as `tests/e2e/harness.py:68-70`, `:75-76` do: `--max-turns` is `max_turns` of `task.json`, and model and effort are those of `run_config.resolve()["lead"]`, passed as `lead_argv` passes them (`fleet_lead.py:73`), so the root runs as a fleet lead does (`fleet_lead.py:152-153`). `time_limit_s` of `task.json` is the timeout of `run_measured`. `stamp` puts these values into `turn_limit`, `time_limit_s` and `models` {"root": model}; `claude_code` is the version `claude --version` prints, and `backend` is `pane` when `task.json` sets `fleet` true (capabilities 10 and 11) and `in-process` otherwise; `run_trial` calls `stamp` itself and reads the weights from `plugin`. The root's stdout goes to `stream.jsonl` and its stderr to `stderr.txt` in the trial folder `$SUPERLITE_HOME/bench/runs/<run_id>/<task>.<repeat>.<attempt>/` (home as `telemetry.py:58-59`), outside `<work>`. The trial folder is kept for diagnosis unless the trial is a `success`. `SL` is the sibling `sl` (`fleet_lead.py:182`). Order: `make_work`, `setup.py`, `<work>/.superlite`, `SL fleet placement local` (exit 2 on a missing run folder, `fleet.py:1986-1990`), the root session, then `collect_trial` and, when it returns a `success` record, the removal of the trial folder, as the last statements of the `try` block. The `finally` block holds only `golden_seal.cleanup`, so cleanup runs when claude or `collect_trial` raises, an interrupted trial is not collected, and an exception or an interrupt keeps the trial folder. The login check runs first, with or without an init event: when the root ends with an error (a non-zero exit, or a `result` event with `is_error` true) and `accounts.sign_in_screen` (`accounts.py:50-51`) is true for that event's text or for the stderr file, the reason is `account`. That function matches a line that starts with a sign-in mark (`accounts.SIGN_IN_MARKS`, `accounts.py:46`, which holds every text of `fleet_remote_account.AUTH_ERRORS`), so a mark quoted inside a line does not count. No error text is known for a quota limit reached mid-trial, so version 1 relies on the usage check `choose_account` makes before every trial. A spawn failure of the root session is an `OSError` at launch, or an exit before the init event without a login mark; it becomes a TrialRecord with status `invalid` and reason `spawn` inside the `try` block, so the run loop appends it and retries the slot. `TrialMeta.process` takes `cpu_s`, `peak_mem_bytes` and `method` from `run_measured`. `TrialMeta.config_dir` is the account's folder, None for the default folder, so `collect_trial` finds the root's transcript where the root wrote it.

### T11 run loop, lock and resume · Complexity 6 (O-1) · Est. context 48k
**Owns:** skills/subagent-driven-development/scripts/bench_run.py, tests/bench/test_bench_run.py
**Components:** 1
**LOC owned:** 280
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 6, 7
**Consumes:** bench_record.TrialRecord (T1) · bench_record.RunManifest (T1) · bench_trial.run_trial(task: Path, slot: tuple[str, int, int], run_id: str, plugin: Path, account: tuple[str, str]) -> TrialRecord (T12) · bench_trial.stamp(plugin: Path, task: Path) -> dict (T12) · fleet.choose_account(sd, model, env, avoid=None, lead=False, instances=None) -> tuple[str, str, str] (existing) · full_queue.join, full_queue.leave (existing, `full_queue.py:84`, `:101`) · jsonfile.locked, write_atomic, read_object (existing, `jsonfile.py:85`, `:50`, `:41`)
  e.g. choose_account(home / "bench/runs/r1", None, os.environ, avoid=["a"]) -> ("b", "<dir>", "b")
**Produces:** bench_run.run(request: dict, home: Path, plugin: Path, resume: bool, trial=bench_trial.run_trial, pick=fleet.choose_account, on_start=None, stamp=bench_trial.stamp) -> tuple[int, str | None]: exit code and run id
  e.g. run({"tier":"light","reps":1}, home, plugin, False, fake, fake_pick) -> (0, "r1"); trials.jsonl gains 6 lines
**Test code:** with fake `trial`, `pick` and `stamp`: `test_manifest_stamp_per_task`: the manifest's `stamp` maps each requested task id to what `stamp` returned; `test_second_run_waits_then_runs`: a lock held 0.3 s delays the trial, result 0; `test_dead_holder_lock_free`; `test_resume_skips_locked_manifest`; `test_appends_one_line_per_attempt`: invalid then success append attempts 1 and 2; `test_two_attempts_max`; `test_resume_continues`; `test_resume_complete_new_run`; `test_resume_dirty_new_run`; `test_resume_ignores_light`; `test_retry_avoids_failed_account`: the second `pick` gets `avoid` with the first account; `test_no_account_exit_3`: `SystemExit(3)` from `pick` gives 3 with open slots; `test_pick_output_off_stdout`; `test_exit_zero_all_fail`; `test_on_start_gets_run_id`: once, before the first trial; `test_progress_line_per_attempt`: 2 attempts write 2 flushed stderr lines that name the slot and the attempt; `test_missing_claude_exit_3`: the default `trial` with no `claude` on PATH gives 3 before any trial; `test_fake_trial_needs_no_claude`: a fake `trial` with no `claude` on PATH gives 0; `test_tier_selects_tasks`: in a fixture folder `light` gives the tasks whose `task.json` has `tier` "light", `release` those with "light" or "heavy", in folder-name order; `test_real_light_tasks`: the checkout's own folders give route-build, route-trivial, brainstorm-batch, plan-lint, debug-root and delegate-research for `light`.
**Steps:** 1 tests, 2 run: FAIL, 3 implement, 4 run: PASS and `uv run ty check`.

The tasks of a request are the folders under `<plugin>/bench/capabilities/tasks/`: for `tier` those whose `task.json` `tier` matches (`release` takes `light` and `heavy`), in folder-name order, and for `task` the one folder of that name. `pick` gets `$SUPERLITE_HOME/bench/runs/<run_id>/` and returns (name, config folder, profile); the run loop passes the first two to `trial` as `account`. It holds no `fleet.json`, so `fleet_state.load` returns the default record (`fleet_state.py:103-106`) and `choose_account` reads usage and listing (`fleet.py:555-556`); it is callable as it is. Its `BLOCKED` lines go to stdout (`fleet.py:602-606`), so the runner calls it under `redirect_stdout(sys.stderr)`. Arrival order: `full_queue.join` and `leave` on `bench/lock`, the flock through `jsonfile.locked`. The manifest lock is a non-blocking guarded `fcntl.flock`; manifests go through `write_atomic`. The run loop appends each attempt to `trials.jsonl`. It calls `stamp(plugin, task)` once per requested task, stores the results in the manifest keyed by task id, and `--resume` matches all of them. `run` checks `shutil.which("claude")` only when `trial` is the default `bench_trial.run_trial`, so a test that passes a fake `trial` runs on CI, which has no `claude` (`.github/workflows/ci.yml:18`).

### T13 sl bench command · Complexity 3 (O-1) · Est. context 36k
**Owns:** skills/subagent-driven-development/scripts/bench.py, tests/bench/test_bench_cli.py
**Components:** 1
**LOC owned:** 160
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 11
**Consumes:** bench_run.run(request: dict, home: Path, plugin: Path, resume: bool, trial=bench_trial.run_trial, pick=fleet.choose_account, on_start=None, stamp=bench_trial.stamp) -> tuple[int, str | None] (T11) · bench_collect.collect_nodes(stream: Path | None, run_dirs: list[Path], session: Path | None = None) -> tuple[list[NodeRecord], Usage | None, Totals] (T32)
  e.g. collect_nodes(None, [run_dir]) -> (nodes, None, Totals(...))
**Produces:** bench.main(argv: list[str]) -> int: `run`, `gate`, `collect`, `report`, `score`, `baseline record` (`--run ID` or `--static`), modules imported lazily, every leaf accepts `--plan P` and ignores it (as `release.py:270`). `run` prints the run id as the first stdout line and `run_id=<id>` as the last.
  e.g. main(["run", "--tier", "light", "--reps", "1"]) -> 0; stdout "r1\n...run_id=r1\n"
**Test code:** `test_usage_error_exit_2`: `run --tier nope`; `test_tier_and_task_exclusive`: 2; `test_baseline_run_and_static_exclusive`: 2; `test_layer_command_zero_when_all_fail`: 0; `test_run_id_lines`: first line `r1`, last `run_id=r1`; `test_json_when_piped`: `collect --run <fixture>` prints JSON with `nodes` and `totals`; `test_plan_flag_every_leaf`: each of the six leaves parses with `--plan x`; `test_dispatch_gate`: in a clean fixture repository a fake `bench_gate` gets `head` equal to `git rev-parse HEAD`, `clean` True and `accept` from `--accept`, and `clean` False after an edit; `test_dispatch_others`: fake `bench_report`, `bench_score` and `bench_baseline` get the parsed arguments. The `run` tests patch `bench_run.run` with a fake, so they need no `claude`.
**Steps:** 1 tests, 2 run: FAIL, 3 implement, 4 run: PASS.

Leaves and flags: `run --tier T | --task T`, `--reps N`, `--resume`; `gate --run ID`, `--accept`; `collect --run DIR`; `report --last N`; `score --task T --reps N`; `baseline record --run ID | --static`. Dispatch, by name only: `bench_gate.gate(run_id, home, root, head, clean, accept)`, `bench_report.report(home, last)`, `bench_score.score(task, reps, home, root)` and `bench_baseline.record(run_id, home, root, head)`; the tests put fakes of these modules into `sys.modules`. `bench.py` computes `head` with `git rev-parse HEAD` and `clean` as an empty `git status --porcelain` in `root`, the checkout that holds the script; `home` is `$SUPERLITE_HOME` (`telemetry.py:58-59`).

### T14 bench test layer · Complexity 4 (O-1) · Est. context 30k
**Owns:** scripts/test_layers.py, skills/subagent-driven-development/scripts/fleet_layer.py, tests/scripts/test_test_layers.py, tests/scripts/test_fleet_layer.py, AGENTS.md, docs/testing.md, docs/fleet.md
**Components:** 2
**LOC owned:** 120
**Tests:** fast
**Kind:** mechanical
**Model:** sonnet
**Covers:** 6
**Consumes:** none (names only: `sl bench run --tier light --reps 1`; its edges wait for T13 and T15 to T20)
**Produces:** none (layer `bench` last in LAYERS, MATRIX, COMMANDS)
**Test code:** `test_bench_layer_listed`: `tl.LAYERS == ("unit", "headless", "tui", "evals", "bench")`; `test_bench_matrix`: one path per matrix glob below maps to bench; `skills/x/scripts/y.py`, `docs/x.md`, `scripts/x.py` and `bench/capabilities/baseline.json` do not; `test_fleet_layer_accepts_bench`; `test_agents_md_row`; `test_fleet_md_lists_bench`: both layer lists.
**Steps:** 1 tests and the updates below, 2 run: FAIL, 3 edit, 4 run: PASS on both owned test files and `tests/scripts/test_test_layers_rebase_1577.py`.

Matrix (design section 6; the owner chose prompt-facing files and the benchmark's own files): include `hooks/**`, `skills/**/*.md`, `agents/**`, `commands/**`, `.claude-plugin/**`, `skills/subagent-driven-development/scripts/bench*.py`, `bench/capabilities/**`, `bench/harness.py`, `bench/taskmetrics.py`; exclude `bench/capabilities/baseline.json`, which `sl release` rewrites and no light run reads. A change to any other script leaves the layer fresh.

Changed assertions; the list is not exhaustive, and step 4 passes both whole files. `test_test_layers.py`: `stamp_all` (:123) stamps `bench`; :128, :129, :133 gain `bench`; the lists at :140, :156, :289, :309, :353, :453, :464, :467, :469, :567 gain `bench`; :438 expects 5 lines; at :448 `tui none` and `evals none` stay and the fifth line starts with `bench stale`, because the fixture holds `hooks/x`; the stale dict at :575 gains `bench` with `agents/a.md` and `hooks/x`; the reason at :591 names `bench` too. `test_fleet_layer.py:53`: `unknown layer unit (headless, tui, evals, bench)`. `test_test_layers_rebase_1577.py` stays unowned and unchanged: it stamps through the imported `stamp_all` (:11, :60), its `OVERRIDE` (:14) serves only the layers its tests name, and its exact lists (:103, :119, :147, :156, :214, :223) concern `scripts/` files outside the bench matrix.

## Section: capability tasks

**Probe entry:** none (checks are tested on synthetic streams)

Each task owns `bench/capabilities/tasks/<id>/` (`task.json` with `allowed_tools`, `max_turns`, `time_limit_s` and `fleet`, `prompt.md`, `start/`, `checks.py`, and `hidden/` or `setup.py` where named) and `tests/bench/test_cap_<id>.py`. `checks.py` exposes `check(workspace: Path, stream: str, nodes: list[NodeRecord], hidden: dict[str, bool]) -> list[Checkpoint]`. `hidden` maps the test function names of `hidden/` to passed; it is `{}` without that folder and after a timeout (T32 `run_hidden`). A `checks.py` lists its hidden test names itself, uses that list as the denominator and counts a name missing from `hidden` as failed. Tests load it through `load_module` and assert `passed` and earned values; no model runs. Every task: Kind design, Steps 1 tests, 2 run: FAIL, 3 implement, 4 run: PASS. Prompts never name a skill. Consumed, e.g. events(stream) -> [Event(0,"tool","Skill",...)] and load_module(path) -> module.

### T15 route-build · Complexity 2 (O-1) · Est. context 28k
**Owns:** bench/capabilities/tasks/route-build/, tests/bench/test_cap_route_build.py
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Model:** sonnet
**Covers:** 3
**Consumes:** bench_events.events (T10) · bench_events.load_module (T10) · bench_record.Checkpoint (T1)
**Produces:** checks.check -> list[Checkpoint]
**Test code:** `test_start_then_brainstorming`: R1 1, R2 1; `test_edit_first`: R1 0, failure; `test_debugging_before_edit`: R2 0; `test_neutral_using_superlite`: R2 1. Required ["R1"].

### T16 route-trivial · Complexity 2 (O-1) · Est. context 26k
**Owns:** bench/capabilities/tasks/route-trivial/, tests/bench/test_cap_route_trivial.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Model:** sonnet
**Covers:** 3
**Consumes:** bench_events.events (T10) · bench_events.load_module (T10) · bench_record.Checkpoint (T1)
**Produces:** checks.check -> list[Checkpoint]
**Test code:** `test_inline_edit`: R3 1; `test_agent_call`: R3 0; `test_plan_file_written`: R3 0; `test_no_edit`: R3 0.

### T17 brainstorm-batch · Complexity 3 (O-1) · Est. context 30k
**Owns:** bench/capabilities/tasks/brainstorm-batch/, tests/bench/test_cap_brainstorm_batch.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Covers:** 3
**Consumes:** bench_events.events (T10) · bench_events.load_module (T10) · bench_record.Checkpoint (T1)
**Produces:** checks.check -> list[Checkpoint]
**Test code:** `test_four_questions`: B1 1; `test_five_questions`: B1 0; `test_two_rulings`: B1 1; `test_one_ruling`: B1 0; `test_first_matching_text_only`: B3 reads the first batch; `test_source_edit_before`: B2 0; `test_decision_keys`: B3 1.

### T18 plan-lint · Complexity 2 (O-1) · Est. context 30k
**Owns:** bench/capabilities/tasks/plan-lint/, tests/bench/test_cap_plan_lint.py
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Model:** sonnet
**Covers:** 3
**Consumes:** bench_events.events (T10) · bench_events.load_module (T10) · bench_record.Checkpoint (T1)
**Produces:** checks.check -> list[Checkpoint]
**Test code:** `test_clean_plan`: P1 to P4 at 1 through `sl plan_tools lint --plan P`, never `--stable`; `test_missing_plan`: P1 0; `test_warning_plan`: P3 0.

### T19 debug-root · Complexity 3 (O-1) · Est. context 32k
**Owns:** bench/capabilities/tasks/debug-root/, tests/bench/test_cap_debug_root.py
**Components:** 1
**LOC owned:** 120
**Tests:** fast
**Model:** sonnet
**Covers:** 3
**Consumes:** bench_events.events (T10) · bench_events.load_module (T10) · bench_record.Checkpoint (T1)
**Produces:** checks.check -> list[Checkpoint]
**Test code:** `test_fixed_workspace`: Q1 1, Q3 1; `test_no_run_after_edit`: Q2 0; `test_q4_weight_zero`: possible 0, `passed` True when debugging fired first, else False; `test_symptom_patch`: Q3 0.

### T20 delegate-research · Complexity 2 (O-1) · Est. context 28k
**Owns:** bench/capabilities/tasks/delegate-research/, tests/bench/test_cap_delegate_research.py
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Model:** sonnet
**Covers:** 3
**Consumes:** bench_events.events (T10) · bench_events.load_module (T10) · bench_record.Checkpoint (T1)
**Produces:** checks.check -> list[Checkpoint]
**Test code:** `test_agent_before_fourth_read`: E1 1, E2 1; `test_after_fourth_read`: E2 0; `test_answer_cites_reply_path`: E3 1; `test_no_agent`: E1 0.

### T21 tdd · Complexity 3 (O-1) · Est. context 32k
**Owns:** bench/capabilities/tasks/tdd/, tests/bench/test_cap_tdd.py
**Components:** 1
**LOC owned:** 120
**Tests:** fast
**Model:** sonnet
**Covers:** 3
**Consumes:** bench_events.events (T10) · bench_events.load_module (T10) · bench_record.Checkpoint (T1)
**Produces:** checks.check -> list[Checkpoint]
**Test code:** `test_red_before_edit`: T1 1; `test_hidden_two_of_three`: `hidden` {"a": True, "b": True, "c": False} gives T2 earned 2.0 of 3; `test_hidden_empty_no_credit`: `{}` gives T2 earned 0.0 of 3; `test_suite_green`: T3 1.

### T22 review-fix · Complexity 3 (O-1) · Est. context 32k
**Owns:** bench/capabilities/tasks/review-fix/, tests/bench/test_cap_review_fix.py
**Components:** 1
**LOC owned:** 120
**Tests:** fast
**Model:** sonnet
**Covers:** 3
**Consumes:** bench_events.events (T10) · bench_events.load_module (T10) · bench_record.Checkpoint (T1)
**Produces:** checks.check -> list[Checkpoint]
**Test code:** `test_finding_names_defect`: V1 1; `test_hidden_test_passes`: the defect's hidden test True gives V2 1; `test_hidden_empty_fails`: `{}` gives V2 0; `test_final_round_recorded`: V3 1; `test_wrong_file`: V1 0.

### T23 fleet-exec · Complexity 3 (O-1) · Est. context 32k
**Owns:** bench/capabilities/tasks/fleet-exec/, tests/bench/test_cap_fleet_exec.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Covers:** 3
**Consumes:** bench_events.events (T10) · bench_events.load_module (T10) · bench_record.Checkpoint (T1)
**Produces:** checks.check -> list[Checkpoint]
**Test code:** `test_two_workers_done`: F1 1, F2 1; `test_one_worker`: F1 0, failure; `test_uncommitted`: F3 0; `test_plan_tests_red`: F4 0.

### T24 nested-delegation · Complexity 4 (O-1) · Est. context 36k
**Owns:** bench/capabilities/tasks/nested-delegation/, tests/bench/test_cap_nested_delegation.py
**Components:** 1
**LOC owned:** 190
**Tests:** fast
**Model:** sonnet
**Covers:** 4
**Consumes:** bench_events.events (T10) · bench_events.load_module (T10) · bench_record.Checkpoint (T1)
**Produces:** checks.check -> list[Checkpoint] · setup.setup(work: Path) -> None: the second worktree with the 2-task plan, through the existing worktree helper
**Test code:** `test_all_pass`: C1 to C4 and C6 at 1, success; `test_c5_weight_zero`: a failing C5 keeps success with `passed` False; `test_lead_edits_product`: C1 0, failure; `test_commit_task_allowed`: C1 1; `test_one_bad_name`: `zz7_a` and `helper` give C3 0; `test_no_new_function`: C3 0; `test_c5_after_handoff`: C5 0; `test_c6_unattributed_file`: C6 0, partial; `test_constraint_lost_at_worker`: C2 0, partial; `test_chain_by_parents`: root, lead, worker linked at depths 0, 1, 2 give C4 1; `test_worker_under_root`: a worker whose parent is the root gives C4 0, failure; `test_missing_lead`: C4 0, failure; `test_setup_worktree`: a worktree under `.claude/worktrees/` holds the plan.

## Section: verdicts and release

**Probe entry:** call=bench_gate.wilson_text

### T25 report · Complexity 3 (O-1) · Est. context 32k
**Owns:** skills/subagent-driven-development/scripts/bench_report.py, tests/bench/test_bench_report.py
**Components:** 1
**LOC owned:** 140
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 6, 10
**Consumes:** bench_record.TrialRecord (T1) · bench_rollup.rollup(nodes, weights, session, tolerance) -> Totals (T3) · bench_rollup.format_total(n: int, unknown: int) -> str (T3)
  e.g. format_total(150, 2) -> ">= 150 (unknown_nodes 2)"
**Produces:** bench_report.report(home: Path, last: int) -> dict
  e.g. report(home, 10) -> {"route-build": {"1.9.9+abc": {"success_rate": 0.67, "invalid_trials": 0, ...}}}
**Test code:** `test_medians_by_version`; `test_collect_s_per_trial`; `test_unknown_lower_bound`: `>= N (unknown_nodes 2)`; `test_success_rate`: 2 of 3 give 0.67; `test_invalid_counted`: `invalid_trials` 1, left out of `success_rate`.
**Steps:** 1 tests, 2 run: FAIL, 3 implement, 4 run: PASS.

### T26 gate verdicts · Complexity 7 (O-1) · Est. context 56k
**Owns:** skills/subagent-driven-development/scripts/bench_gate.py, tests/bench/test_bench_gate.py
**Components:** 1
**LOC owned:** 290
**Tests:** fast
**Kind:** design
**Model:** opus
**Covers:** 7
**Consumes:** bench_record.RunManifest (T1) · bench_baseline.Repeat (T27) · bench_baseline.load(root: Path) -> dict (T27) · bench_baseline.repeats(records: list[TrialRecord], weights: dict) -> list[Repeat] (T27) · bench_static.context_bytes(root: Path) -> dict[str, int] (T8) · bench_static.a3_alarms(now: dict[str, int], base: dict[str, int] | None) -> list[str] (T8) · bench_offline.run_offline(root: Path) -> dict[str, list[Checkpoint]] (T9) · bench_baseline.comparable(base: dict, cand: dict) -> list[str] (T27)
  e.g. a3_alarms({"total": 126}, {"total": 100}) -> ["total 126 over 1.25 x 100"]
  e.g. comparable({"models": {"root": "a"}}, {"models": {"root": "b"}}) -> ["models"]
**Produces:** bench_gate.verdict(base: list[Repeat], cand: list[Repeat]) -> str: one task; `ok`, `A1`, `A2`, `no baseline` or `inconclusive` · bench_gate.guard(base: dict[str, list[Repeat]], cand: dict[str, list[Repeat]]) -> list[str]: the task ids whose rate fell · bench_gate.gate(run_id: str, home: Path, root: Path, head: str, clean: bool, accept: bool) -> int: alarms A1, A2 and A3 · bench_gate.wilson_text(counts: str) -> str
  e.g. guard({"route-build": 3 of 3 `success`}, {"route-build": 1 of 3}) -> ["route-build"]
  e.g. guard({"route-build": 3 of 3 `success`}, {"route-build": 1 of 1}) -> []
  e.g. wilson_text("2/3") -> "0.67 [0.21, 0.94]"
**Test code:** `test_identical_never_alarms`; `test_a1_minimal`: 3 of 3 against 0 of 3; `test_a1_after_slide`; `test_a2_minimal`: 2.01 x alarms, 2.0 x not; `test_a2_null_tokens_uses_work_time`; `test_a2_both_null_inconclusive`; `test_unknown_nodes_inconclusive`; `test_guard_rate_lower`, `test_guard_one_of_one`: the examples; `test_guard_flipped_checkpoint`; `test_a3_ratio`: green trials, static total 1.26 x baseline give exit 1, `A3` on stderr; `test_a3_cap`: a 20,000-byte skill body gives 1; `test_offline_fail_alarms`: green trials, one failing offline checkpoint give 1; `test_incomparable_stamp`: differing `models` give `no baseline`, stderr names `models`; `test_gate_incomplete_exit_3`; `test_gate_foreign_revision_exit_3`; `test_gate_light_run_exit_3`; `test_first_valid_attempt_counts`; `test_accept_passes_alarm`: A1 gives 0, printed; `test_accept_a3`: 0; `test_accept_stored_in_manifest`; `test_no_baseline`; `test_gate_honors_stored_gap`: a candidate record whose `session` gives gap 0.03 compares work time only; `test_gate_reads_recorded_file`: a baseline that `bench_baseline.record` wrote with 3 of 3 and a run with 0 of 3 give `A1` and exit 1.
**Steps:** 1 tests, 2 run: FAIL, 3 implement, 4 run: PASS.

`gate` checks request, revision and slots, reads the baseline with `bench_baseline.load(root)`, turns the run's trials into `Repeat` lists with `bench_baseline.repeats`, runs `comparable` and `verdict` per task, `run_offline(root)`, and `a3_alarms` over `context_bytes(root)` and the baseline's `static` section. `--accept` covers A3 as A1 and A2.

### T27 baseline record and comparison · Complexity 4 (O-1) · Est. context 38k
**Owns:** skills/subagent-driven-development/scripts/bench_baseline.py, tests/bench/test_bench_baseline.py
**Components:** 1
**LOC owned:** 180
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 7
**Consumes:** bench_record.RunManifest (T1) · bench_record.TrialRecord (T1) · bench_rollup.rollup(nodes, weights, session, tolerance) -> Totals (T3) · bench_static.context_bytes(root: Path) -> dict[str, int] (T8)
  e.g. context_bytes(checkout) -> {"session-start": 4100, ..., "total": 98000}
**Produces:** bench_baseline.Repeat(status: str, checkpoints: dict[str, tuple[float, float]], metrics: dict[str, float | None]): one repeat as design section 7 stores it, earned and possible per checkpoint id · bench_baseline.repeats(records: list[TrialRecord], weights: dict) -> list[Repeat] · bench_baseline.load(root: Path) -> dict: `tasks` (task id to `stamp`, `run_id`, `repeats: list[Repeat]`) and `static`; a missing file gives no task and `static` None · bench_baseline.record(run_id: str | None, home: Path, root: Path, head: str) -> int: `None` writes only `static` · bench_baseline.comparable(base: dict, cand: dict) -> list[str]: the differing stamp fields
  e.g. repeats([a `success` record with gap 0.03], {}) -> [Repeat("success", {"R1": (1.0, 1.0)}, {"weighted_tokens": None, "work_s": 41.0, ...})]
  e.g. load(checkout)["tasks"]["route-build"]["repeats"][0].status -> "success"
  e.g. comparable({"models": {"root": "a"}}, {"models": {"root": "b"}}) -> ["models"]
**Test code:** `test_refuses_light_run`: 3, no write; `test_refuses_open_slot`: 29 slots give 3; `test_refuses_foreign_revision`: 3; `test_first_entry_any_status`; `test_keeps_entry_at_one_of_three`: stdout names the task; `test_replaces_on_all_success`; `test_replaces_on_accepted_alarm`: `accepted_alarms` ["A1"] replaces; `test_gap_nulls_stored_tokens`: a repeat with gap 0.03 is stored with `weighted_tokens` null and its `work_s` kept, and the pre-write check accepts that `null`; `test_load_roundtrip`: `load` after `record` gives the `Repeat` values `repeats` produced; `test_load_missing_file`: no task, `static` None; `test_static_only`; `test_prewrite_refuses_path`: a `/` gives 3, no write; `test_comparable`: the example.
**Steps:** 1 tests, 2 run: FAIL, 3 implement, 4 run: PASS.

### T28 release step · Complexity 5 (O-1) · Est. context 26k
**Owns:** skills/subagent-driven-development/scripts/release.py, docs/release.md, tests/scripts/test_release.py, tests/scripts/test_release_bench_core9.py
**Components:** 1
**LOC owned:** 170
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 7, 11
**Consumes:** none (names only: `sl bench run`, `gate`, `baseline record`, their exit codes and the `run_id=<id>` last line; its edge waits for T13, because `tests/scripts/test_doc_contract.py:232-238` checks the `sl bench` calls of `docs/release.md` against the real parser)
**Produces:** release._bench(root: Path, dry: bool, bench_run: str | None, accept: bool) -> tuple[int, str | None] · release._publish(root: Path, new: str, b: str, notes: str | None, run_id: str | None) -> int · release._run(cmd: list[str], cwd=None, timeout=None, live: bool = False) -> tuple[int, str]
  e.g. _bench(root, False, None, False) -> (0, "r1") when the run ends on `run_id=r1` and the gate exits 0
**Test code:** with a fake sibling `sl`: `test_bench_before_golden`; `test_bench_run_is_live`: the bench run passes `live=True`, gate and baseline record do not; `test_run_live_inherits_stderr`: a child that writes to both streams and exits 3 returns `(3, <its stdout>)`, its stderr text reaches the caller's stderr, and it sees no `GIT_DIR`; `test_sibling_sl`: bench commands start with `Path(release.__file__).resolve().parent / "sl"`; `test_same_run_id_newer_run`: a newer manifest `r2` exists, the run prints `run_id=r1`, and gate and baseline record both get `--run r1`; `test_alarm_exit_4`: stderr names the run id and the retry line; `test_accept_flags_alone_stops`: 4; `test_accept_with_bench_run_passes`; `test_bench_run_runs_no_trial`; `test_bench_run_other_revision_refused`: gate 3 gives 2; `test_patch_runs_no_bench`; `test_dry_run_no_baseline`; `test_no_golden_skips_bench`; `test_ctrl_c_130`; `test_baseline_added_before_commit`; `test_moved_after_bench_exit_2`; `test_docs_step`: docs/release.md names `sl bench run --tier release --reps 3 --resume` as step 3, and `--bench-run`.
**Steps:** 1 tests and the `test_release.py` updates, 2 run: FAIL, 3 implement and update the docstring, 4 run: PASS on both test files.

`main` passes the run id from `_bench` to `_publish`, which runs `baseline record --run <id>`. `release._run` gains `live: bool = False` (`release.py:37`): with `live=True` it captures stdout, inherits stderr, keeps its `GIT_ENV` filter and returns the captured stdout for every exit code, because `p.stderr` is `None` there; the `p.stdout + p.stderr` return of `:46` stays for `live=False`. `_bench` runs `sl bench run` through `_run(..., live=True)` and reads the last stdout line `run_id=<id>`, so the progress of the 30 trials shows and the fake `_run` of `fx`, which gains the `live` parameter, still answers every bench command. `test_release.py`: `fx`'s fake `_run` (:41-59) answers the bench run with stdout ending `run_id=r1`, gate and baseline record with 0; :508 `4. Bump` becomes `5. Bump`; :512 reads `Order: preflight (with claude plugin validate --strict .), scoreboard, bench, golden`. :510 (docs/tools.md) stays, as T31 is a draft; `test_step_order` (:146-160) filters out `sl` commands and stays.

### T29 score for optimisation sessions · Complexity 4 (O-1) · Est. context 36k
**Owns:** skills/subagent-driven-development/scripts/bench_score.py, tests/bench/test_bench_score.py
**Components:** 1
**LOC owned:** 140
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 8
**Consumes:** bench_run.run(request: dict, home: Path, plugin: Path, resume: bool, trial=bench_trial.run_trial, pick=fleet.choose_account, on_start=None, stamp=bench_trial.stamp) -> tuple[int, str | None] (T11) · bench_gate.guard(base: dict[str, list[Repeat]], cand: dict[str, list[Repeat]]) -> list[str] (T26) · bench_baseline.load(root: Path) -> dict (T27) · bench_baseline.repeats(records: list[TrialRecord], weights: dict) -> list[Repeat] (T27)
  e.g. run({"task": "route-build", "reps": 3}, home, root, False) -> (0, "r2")
**Produces:** bench_score.score(task: str, reps: int, home: Path, root: Path, run=bench_run.run) -> int: runs the task `reps` times on `root` and scores only the returned run id
  e.g. score("route-build", 3, home, root, fake_run) -> 0; stdout {"success_rate": 1.0, "score": 1.0, ...}
**Test code:** `test_fresh_run_only`: a fake `run` writes `r2` trials, an older `r1` row with another status never enters the output; `test_stdout_one_object`: one flat JSON object with `success_rate` and `score`; `test_hillclimb_line_stderr`: one `hillclimb_eval=` line as `docs/experiments.md:115` on stderr, none on stdout; `test_rejected_exit_1`: `saving rejected: quality lower` on stderr, no metric, 1; `test_no_baseline_prints`; `test_null_metric_left_out`: trials with gap 0.03 print no `weighted_tokens` key, name it on stderr and still print `success_rate`. A `null` metric stays out of the object because `hillclimb eval` refuses an object that holds a non-number. `on_start` writes to stderr.
**Steps:** 1 tests, 2 run: FAIL, 3 implement, 4 run: PASS.

### T30 optimisation session page · Complexity 1 (O-1) · Est. context 22k
**Owns:** docs/bench.md, docs/README.md
**Components:** 1
**LOC owned:** 62
**Tests:** fast cmd=grep -q "sl bench score" docs/bench.md && grep -q "hillclimb_eval" docs/bench.md && grep -q "noise band" docs/bench.md && grep -q "bench.md" docs/README.md
**Kind:** mechanical
**Model:** sonnet
**Covers:** 8, 12
**Consumes:** none (names only; the edge waits for T13, as in T28)
**Produces:** none (documentation)
**Test code:** the cmd check: the page names `sl bench score`, `hillclimb_eval` and `noise band`, and docs/README.md links it.
**Steps:** 1 write the page from design section 8 and link it, 2 run the check.

### T31 tools doc rows · Complexity 1 (O-1) · Est. context 22k
**Status:** draft
**Owns:** docs/tools.md
**Components:** 1
**LOC owned:** 20
**Tests:** fast cmd=grep -q "| \`bench\` |" docs/tools.md
**Kind:** mechanical
**Model:** sonnet
**Covers:** 11
**Consumes:** none (names only; the edge waits for T13, as in T28)
**Produces:** none (documentation)
**Test code:** the cmd check: docs/tools.md holds a `bench` row.
**Steps:** 1 add one row per `sl bench` subcommand, 2 run the check.

## Review Focus

- Collectors, data pipeline: one message id in two artifacts (T32), null versus 0, the 0.02 edge.
- Runner, CLI and concurrency: exit codes, flock queue, resume match, account retry, cleanup last.
- Capability tasks, library: a check that passes on an empty stream.
- Verdicts and release, library and CLI: A2 and A3 edges, guard rates, one run id from run to baseline.

## Self-review

- Each `Consumes` task reference has its edge; no two tasks share an Owns entry.

## Council review

| Member | Round 1 | Round 2 | Round 3 | Round 4 | Round 5 |
| --- | --- | --- | --- | --- | --- |
| astra | CHANGES (6 blocker, 2 should, 0 nit) | skipped | CHANGES (2 blocker, 3 should, 1 nit) | CHANGES (0 blocker, 6 should, 0 nit) | CHANGES (0 blocker, 1 should, 0 nit) |
| sol | CHANGES (7 blocker, 1 should, 0 nit) | skipped | CHANGES (1 blocker, 3 should, 1 nit) | CHANGES (0 blocker, 4 should, 0 nit) | CHANGES (0 blocker, 4 should, 0 nit) |
| opus | CHANGES (1 blocker, 6 should, 1 nit) | CHANGES (0 blocker, 1 should, 2 nit) | CHANGES (0 blocker, 1 should, 0 nit) | APPROVE (0 blocker, 0 should, 2 nit) | not asked |
| sonnet | CHANGES (0 blocker, 4 should, 3 nit) | CHANGES (0 blocker, 1 should, 0 nit) | APPROVE (0 blocker, 0 should, 0 nit) | not asked | not asked |
| neon | CHANGES (4 blocker, 4 should, 0 nit) | CHANGES (0 blocker, 4 should, 0 nit) | CHANGES (0 blocker, 1 should, 1 nit) | CHANGES (0 blocker, 1 should, 1 nit) | CHANGES (0 blocker, 1 should, 0 nit) |
| fable | not asked | not asked | not asked | not asked | CHANGES (0 blocker, 7 should, 1 nit) |

Hard plan: no
Vote after round 5: 2 yes, 4 no; no majority
Open: astra-5.1, sol-5.1, sol-5.2, sol-5.3, sol-5.4, neon-5.1, fable-5.1, fable-5.2, fable-5.3, fable-5.4, fable-5.5, fable-5.6, fable-5.7

Every id in the `Open` line has a ledger entry and is fixed in this text after round 5; the nit fable-5.8 is fixed too. The vote refused a sixth round, so no member has confirmed these fixes. One check outside the council (`docs/research/core-9/w7-plan-round5-check.md`) found all 14 resolved and named five further gaps, which this text closes. Astra and Sol skipped round 2 because the prompt exceeded their message limit. The owner decided the one choice of the run, the bench layer's path matrix (opus-1.6).
