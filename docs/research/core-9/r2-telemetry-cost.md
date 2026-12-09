# R2: what telemetry and cost accounting already record

`S/` = `skills/subagent-driven-development/scripts/`. Code read only; nothing was run.

## Conclusions

- Four ledgers exist: `events.jsonl` (per event), `metrics.jsonl` (launch and stop per agent), `batch-costs.jsonl` (batch and main rows), `~/.superlite/history.jsonl` (task per run). All are rebuilt from Claude Code transcripts after the fact.
- Token classes parsed: input, output, cache read, cache write (5m and 1h), thinking. Most output formats drop 5m/1h and thinking.
- A missing count becomes `0` (`S/metrics.py:257`). `null` or "unmeasured" marks only a whole lost record.
- No source splits tokens sent once from tokens reread. No brief or reply is sized. Only `prime_bytes` (a file size) exists.
- No `agent_stop` line carries an agent id, parent id or depth.
- Absent: CPU time, peak memory, retry, resend and stall counters, T3 thread usage.
- Failed attempts enter task and batch totals. No figure divides cost by successes, and the scoreboard keeps shipped batches only.
- `bench/harness.py` already reads stream-json per dispatch: API calls, first-call cache read, peak context.

## 1. Data model

| Record | File | Unit | Key fields |
|---|---|---|---|
| event | `~/.superlite/events.jsonl` | one event | `agent_stop`: task, role, model, duration_s, tokens, cost_usd, tool_calls, status (`S/telemetry.py:34-54`) |
| launch, stop | `<run>/.superlite/metrics.jsonl` | agent | agent_id, type, model, transcript (`hooks/capture-agent-launch:45`, `hooks/capture-worker-stop:67`) |
| task row | computed | task | tokens, cost_usd, tool_calls, dispatches, rework_* (`S/metrics.py:634-649`) |
| coordinator | computed | main transcript | turns, tokens, context peak, compactions (`S/metrics.py:360-377`) |
| batch, main row | `.superlite/batch-costs.jsonl` | batch, plan round | lead, workers by role, grade (`S/batch_cost.py:198-201`, `S/main_cost.py:112`) |
| history row | `~/.superlite/history.jsonl` | task per run | tokens, prime_bytes (`S/history.py:236-244`) |
| bench score | `bench/results/*.json` | arm run | cost, turns, model_usage, dispatches (`bench/harness.py:1262-1279`) |

## 2. Token classes

- Source fields: `input_tokens`, `output_tokens`, `cache_read_input_tokens`, `cache_creation.ephemeral_5m/1h_input_tokens` (else all `cache_creation_input_tokens` counts as 5m), `output_tokens_details.thinking_tokens` (`S/metrics.py:482-486`).
- Missing: `or 0` (`:257`, `:412`, `:487`). Thinking without the detail field is estimated from characters / 3.5 (`:517`). Output is raised to the same estimate (`:516`).
- Kept: task rows keep 5m and 1h, not thinking (`:640-642`). `agent_stop` and history keep in, out, cache_read, cache_write only (`S/telemetry_agents.py:78`, `S/history.py:241`). Batch and main rows keep thinking, merge cache write (`S/batch_cost.py:23`).
- `null`: fleet DEAD and STOPPED lines (`S/fleet.py:1612`), `_usage_since` with no turns (`S/fleet_io.py:1206-1211`), unmeasured workers (`S/batch_grade.py:100`).
- Thinking is part of output (`S/metrics.py:455-456`); summing both double counts.

## 3. Sources

- In-process subagent: its transcript, `sidechain=True` (`S/telemetry_agents.py:73`, hook `hooks/capture-agent-stop:51`).
- Coordinator and main: main transcript, found from a subagent path or `CLAUDE_CONFIG_DIR/projects/...` (`S/metrics.py:333-347`, `S/main_cost.py:35-52`).
- Fleet worker (interactive herdr pane): `transcript_path` from the stop hook (`hooks/capture-worker-stop:41`). Telemetry reads from `since=sent` (`S/fleet_io.py:1234`); batch totals read the whole latest transcript (`S/batch_grade.py:104`).
- Remote machine: stop lines and transcripts mirrored into `<sd>/remote/<wid>/` (`S/fleet_remote.py:7`, `S/metrics.py:299`).
- Headless JSON: only `bench/harness.py:191-197` (`--output-format stream-json`). `metrics.py --reconcile` compares to `total_cost_usd` (`S/metrics.py:551-565`).
- No usage: T3 threads and layer panes. Grep `usage|tokens|transcript|cost` over `S/t3_*.py` and `S/fleet_t3.py` matched nothing. `metrics.md:66` lists worker panes without stop records and layer panes as unmeasured.

## 4. Attribution, double counts, drops

- Task: pool.json, else the leading `Tn` of the launch description (`S/metrics.py:320`). Role: agent type or `fleet.json` (`S/batch_grade.py:38-46`). Lead: own fields, excluded from `workers` (`:96`). Coordinator: own line (`S/metrics.py:380`). Parent and child totals are plain sums (`S/report.py:183`, `S/batch_cost.py:147-167`).
- Risks:
  1. Dropped: reviewers (`S/metrics.py:583`) and agents with no task id (`:594`) are skipped in task rows, so `report.collect` total omits them (`S/report.py:133,183`). `agents_cost` (`:544`) includes them.
  2. Misattributed: a batch splits evenly over its tasks (`S/metrics.py:117-127`); sums stay exact.
  3. Inconsistent window: telemetry uses `sidechain=False` (`S/fleet_io.py:1209`), batch totals `sidechain=True` (`S/batch_grade.py:104`).
  4. Thinking inside output (section 2).
  5. A worker gets a report line and later a `STOPPED` or `DEAD` line (`docs/telemetry.md:29`); counting lines overcounts agents.
  6. History dedupe key is date, language, task, duration, in, out, model (`S/history.py:76-80`); distinct rows can collapse.
  7. `telemetry export` backfill duplicates live lines if merged (`S/telemetry_export.py:177-191`).
  8. `agent_stop` has no agent id or parent (`S/telemetry.py:45-46`); a grandchild cannot be tied to its parent. Whether a subagent inside a worker shares the worker's `session` is unverified.
  9. Lead transcripts are summed per distinct path with no window (`S/batch_cost.py:78-93,115`). Whether a resumed session copies earlier messages into a new file is unverified.
  10. Main windows start at the last row's end (`S/main_cost.py:97`), which avoids double counts. A missing transcript is listed `unmeasured`.

## 5. Repeated context

- No split of sent-once from reread tokens. Nearest: cache read totals and context peak and median, input + cache read + write per message (`S/metrics.py:370`).
- `bench/harness.py:1008-1018` records per dispatch `api_calls`, `first_call_cache_read`, `first_call_cache_write`, `peak_context`, `total_cache_read`, `total_cache_write`, plus sibling cache sharing (`:1023-1033`). Stream-json only. Closest to AC2's split.
- Sizes: `prime_bytes` is the size of prime.md per tier (`S/history.py:220,240`). Grep `prime_bytes|brief.*bytes|reply_chars|handback` over `S/` found no brief or reply size. `brief_check.py` caps problems at `MAX = 5` (`:22`). Compactions and `pre_tokens` exist (`S/metrics.py:175-184`).

## 6. Other counts

- Turns: `session_usage.turns`, `lead_turns` (`S/metrics.py:537`, `S/scoreboard.py:21`); bench `num_turns` (`bench/harness.py:1250`).
- Tool calls: per task and `agent_stop` (`S/telemetry_agents.py:55-57`); lead turn kinds and wakeups (`S/batch_waits.py:19,33`). No redundant-call flag.
- Agents: `run_end.agents` (`S/report.py:177`); bench `agent_dispatches` (`bench/harness.py:343`). Grep `depth|nest|grandchild` over `fleet*.py`, `telemetry.py`, `metrics.py`, `batch_cost.py` found no depth counter. Only parent link: `SUPERLITE_FLEET_PARENT_DIR` (`S/fleet_lead.py:91`).
- Retries and rework: `dispatches`, `rework_dispatches`, `fixer_rounds`, `final_rounds` (`S/metrics.py:637,644`, `S/batch_grade.py:139-164`); an earlier `BLOCKED` report sets `retried` (`S/metrics.py:626`).
- Resends and stalls: one resend after `agent_prompt_stalled` (`S/fleet_io.py:801-807`, `S/fleet.py:35`); no counter written. DEAD and STOPPED are statuses, not counts.
- Handoffs: no counter; `questions` is the nearest (`S/batch_grade.py:177`).
- Time: `duration_s`, `wall_s`, `blocked_wait_s`, critical path (`S/batch_cost.py:135`, `S/metrics.py:656`).
- CPU and peak memory: none. Grep `rusage|psutil|maxrss|getrusage|process_time` over `skills`, `hooks`, `bench`, `tests` found one test bounding a hook's CPU (`tests/scripts/test_block_unsafe_kill.py:50`), vendored `rich`, and old plans.

## 7. Cost

- Tokens times list prices per million from `config/models.json:6-47` (input, output, cache write 5m, 1h, read) (`S/metrics.py:149-164`). An unknown model takes the highest-input family price (`:140-146`). List prices, not billed amounts (`metrics.md:66`).
- Failed attempts: every build dispatch of a task is summed (`S/metrics.py:617-620`); fixers are `rework_cost`. Parked batches get a row, but `scoreboard.shipped` keeps `end == "shipped"` only (`S/scoreboard.py:64`).

## 8. Gaps

- AC2 exists: input, output, cache, thinking from transcripts. Partial: unknown equals 0, thinking and 5m/1h absent from events, cache read not split. Missing: per-run delegation, reply and brief tokens; T3 and non-bench headless coverage.
- AC3 exists: turns, tool calls, agents, rework, wall time. Partial: no depth or parent id; section 4 risks. Missing: CPU, memory, stall and resend counters, redundant calls, handoffs.
- AC5 exists: `experiment_report` bootstraps arms on cost, wall and quality (`S/report.py:540-591`). Partial: quality is `100 - 10 x grade points`, marked an assumption (`:482-490`). Missing: success rate beside cost, cost per successful task, a versioned baseline file.

## Recommendations for CORE-9

1. AC2: add `agent_id`, `parent_agent`, `depth` to `agent_stop` and `dispatch`.
2. AC2: carry thinking and 5m/1h in `agent_stop`; write `null` for an absent class.
3. AC2: reuse `bench/harness.py` per-dispatch cache fields for nested runs.
4. AC3: include reviewer and unmapped agents in `report.collect` totals.
5. AC3: count resends, stalls and DEAD workers where the code already handles them.
6. AC5: compute cost per successful task from `batch-costs.jsonl` rows of every `end` value.
