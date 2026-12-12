# Metrics, history and budget

A reference for maintainers and the docs: no brief, command or worker loads this file.

Reference for `sl metrics`, `sl history`, `sl budget` (D37). Language-neutral; stdlib Python only.

## Capture
Two hooks append to `.superlite/metrics.jsonl` (epoch ms in `t`):
`{"ev":"launch","t","agent_id","type","model","desc"}` and `{"ev":"stop","t","agent_id","type","transcript","last"}`.
`transcript` is the subagent's own JSONL (`agent_transcript_path`).

## `sl metrics [--plan P] [--json] [--task Tn]`
Joins launch and stop by `agent_id`, reads each transcript once (usage per assistant message, deduplicated by message
id; tool calls; timestamps), prices tokens from `config/models.json`, and maps agents to tasks through
`.superlite/pool.json` or the `Tn` in the launch description. An agent reused for several tasks is split at the user
messages that name a `Tn`. Fields match `bench/taskmetrics.py`: task, kind, model, agent, agent_type, dispatches,
start_s, end_s, duration_s, tokens, cost_usd, tool_calls, status, complete, rework_dispatches, rework_s, rework_cost,
kind_miss_incidents, fix_notes, first_time_pass, done_s, start_lag_s, slack_s, on_critical_path.
`--json --all --plan P` adds `critical_chain_s` and `critical_chain`: the longest dependency path over the plan's tasks by
summed `duration_s` (gaps between tasks left out; a task without dependencies is a chain of its own; equal totals: the
path met first in plan id order), `null` for a taskgraph that does not parse or a planned task without a duration.
Works offline after the run; well under a second.

## `sl history write|read|derive|import`
Append-only `~/.superlite/history.jsonl` (override with `SUPERLITE_HOME`), one aggregate row per task per run (schema in
the header of `history.py`), a per-project copy under `.superlite/`, and `stats.json` by band
(`kind/loc band/tests`) and by tier: n, first-time pass rate, mean and p90 duration, mean cost.
`import` converts `bench/results/*.json` score files (idempotent). `finish --plan $PLAN` writes the run's rows and
refreshes stats. Rows hold no code, prompts or file contents.

## Feed forward (deterministic: same plan plus same history gives the same result)
- `predict.load_coef()` refits from history when at least 30 usable rows exist (`SUPERLITE_HISTORY_MIN`), else the
  shipped `config/predictor.json`; the size band's `high_min` follows the refit's p90. An explicit `--coef` is never
  replaced.
- `routing.json` `stats_gate`: a tier|band with at least `min_n` samples and a first-time pass rate below
  `min_first_time_pass` stays on Sonnet. `lint --stable` prints `stats: n=..` (and which tasks the gate moved) plus the
  predicted time and cost, marked history-backed or shipped.

## `sl budget [--plan P] [--changed] [--json]`
One line: elapsed, cost so far, projected finish and cost against `**Target-min:**` and `**Budget-usd:**`, `[stats n=..]`.
`WARN` at 70% of the cap, naming the projected cost; `OVER CAP`: the run is paused (`dispatch` and `fleet spawn` exit 3 with `dispatch: BLOCKED: budget: paused ...` and `BLOCKED: fleet spawn: budget: paused ...`), finish what
is in flight; `LATE: critical path T1 -> T5` when the projection overruns the target. `lint` and `dispatch` print it
only when it changed (`.superlite/budget.state`) and only when `metrics.jsonl` exists.
The cap is the newest ledger line `- Budget cap: <usd> (extend|raise) - <ruling>`, else the header.
`sl budget extend --plan P --ruling TEXT`: the AI orchestrator's one +25% extension per run (exit 2 without a cap or ruling, after an extension, or for a human orchestrator).
`sl budget raise --to USD --ruling TEXT --plan P`: the user's raise, run on their word (exit 2 unless USD is above the spend).
Paused again after the extension or refused: commit, write `.superlite/stopped.md`, `fleet stop --all`, end the turn with the least cap. After the user's raise run `/superlite:resume`.
Not built: a PreToolUse hook that refuses new `Agent` calls over the cap; auto-downgrading optional reviewers to the haiku tier.

## Coordinator, accuracy and reconcile
- The coordinator is its own line: `metrics.py --json --all` returns `{coordinator, tasks}` (turns, tokens, cost by model, median and
  peak context, duration) for the run alone: from the first dispatch (the last `Agent`/`Task` call at or before the first agent's
  launch or first message) to the transcript's end; `session` holds turns, cost and duration of the whole transcript, design and
  planning included (`scope: session` before any agent ran). Its transcript is a `session_transcript` / `transcript_path` key on any metrics line, else derived from an
  agent transcript path (`<dir>/<session>/subagents/agent-X.jsonl` -> `<dir>/<session>.jsonl`). `sl budget` totals coordinator + agents
  (`coordinator $2.10 | agents $3.05 | total $5.15 of $8 cap`) and hints when the coordinator is 40%+ of the cost with 30+ turns at 60k+
  median context.
- Transcripts store an early snapshot of `output_tokens` per streamed message (one message id spans several entries), so output is
  topped up from text, thinking and tool-input length at 3.5 chars per token; thinking tokens are read from `usage.output_tokens_details.thinking_tokens` (part of output; `session_usage` reports them beside it).
- `metrics.py --reconcile STREAM_LOG` compares the coordinator's session + agents with the stream-json log's last `total_cost_usd`
  (diff, percent, which side is higher). On the z2 benchmark-style run (agents killed at the $3 budget): 2.78 vs 3.09 USD, -9.9%
  (metrics lower; before the output top-up it was -23%).

## Batch cost record

- `batch_cost.record` appends one `"row": "batch"` line per batch to `.superlite/batch-costs.jsonl` (next to `backlog.json`, append-only) when the batch ships, finds no change or parks. Fields: `lead` (model, effort, turns, tokens with thinking, `cost_usd`, `wall_s`, `blocked_wait_s`, `compactions` (the transcript's `compact_boundary` entries) and `pre_tokens` (their largest `compactMetadata.preTokens`, 0 without one), `wakeups` by kind, `kinds` = cost by turn kind), `workers` by role and `workers_total`, `tests` (full and fast runs with minutes) and `grade`.
- `grade` counts tasks, first-time passes, package findings, final rounds, fixer rounds, red CI runs, ship reruns and questions; `letter` is A (0 points), B (1-3), C (4-7) or D (8+). The worktree's `.superlite` is saved as a snapshot before ship removes it.
- Main's cost per plan round is one `"row": "main"` line written at the run end: sessions, `unmeasured` sessions, turns, tokens, compactions and the largest pre_tokens, cost and turns by backlog subcommand. `sl report --batches` prints both.
- Unmeasured: main turns of a session that never ran `backlog start` or `backlog wait`; a main session after `/clear` until it runs one; worker panes without a stop record; layer panes (shell, no tokens); lead effort when the launch has no `--effort`; list prices (not billed amounts).
- Unmeasured workers (#1233): a batch row with `workers_total.unmeasured` > 0, or `workers_total.n` > 0 and `cost_usd` 0 or missing (`scoreboard.workers_unmeasured`), has no worker total. `sl report --batches` prints `workers unmeasured` on its line, leaves its worker cost out of `workers_usd` and the row out of `lead_share`, and names `, N unmeasured` after the workers total; the experiment comparison leaves it out of the arm's cost and token means (`n_cost` counts the rest); scoreboard and golden give it no `total_usd`.
