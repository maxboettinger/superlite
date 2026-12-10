# Spikes S3 to S5: usage counts in streams and transcripts

Date: 2026-12-09. Claude Code 2.1.340. The coordinator ran these as steps before any task was dispatched (design, `## Spikes`).

## Material

- One fresh headless run: `claude -p --output-format stream-json --verbose`, model `claude-opus-5-5`, effort xhigh, plugin loaded. Turn 1 read a file, started one in-process subagent, wrote a file and ran one Bash command (5 API messages, 4 of the root and 1 of the subagent visible in the stream). Turn 2 resumed the same session id for one edit (2 API messages).
- Stored transcripts: sample A is 20 sessions with subagent files (101 subagent files, 4,860 message ids); sample B is 600 session files from 4 config folders (15,128 message ids, 29,845 usage objects).

## S5: per-step output counts and session totals

Per-step `output_tokens` in the stream are early values that the stream never corrects. Every message id repeats the same value on each of its events.

| Message | Stream `output_tokens` | Transcript `output_tokens` |
|---|---|---|
| root 1 | 8 | 258 |
| root 2 | 16 | 392 |
| subagent 1 | 16 | 274 |
| root 3 | 16 | 369 |
| root 4 | 5 | 225 |

The transcripts hold the final counts. All lines of one message id carry equal usage (8 of 8 ids).

Sums of the largest value per message id, turn 1:

| Source | fresh input | write 5m | write 1h | cache read | output | thinking |
|---|---|---|---|---|---|---|
| stream, root messages | 8 | 0 | 18,732 | 100,303 | 45 | field absent |
| stream, subagent messages (1 of 2 ids) | 2 | 18,846 | 0 | 0 | 16 | field absent |
| root transcript | 8 | 0 | 18,732 | 100,303 | 1,244 | 157 |
| subagent transcript (2 ids) | 4 | 25,128 | 0 | 18,846 | 357 | 18 |
| `result.usage` | 8 | 0 | 18,732 | 100,303 | 1,244 | 157 |
| `result.modelUsage` | 12 | 25,128 | 18,732 | 119,149 | 1,601 | 175 |

- `result.usage` equals the root transcript: the root's own calls of one invocation, without subagents.
- `result.modelUsage`, summed over models, equals root transcript plus subagent transcript in all five buckets and in thinking tokens. Gap 0.0.
- The stream alone gives a gap of 0.96 in `output` against either field, and shows 1 of the subagent's 2 messages.
- Resume: turn 2 has `usage.output_tokens` 202 and `modelUsage` output 1,803, which is 1,601 plus 202. `usage` is per invocation, `modelUsage` is cumulative for the session id. Both transcripts against the turn 2 `modelUsage`: gap 0.0 in all five buckets.
- `bench/harness.py:1244-1252` already keeps the last `result` per session and reads `modelUsage`.

## S3: thinking tokens

- Stream assistant events carry no `output_tokens_details` (0 of 11 usage objects).
- Transcript lines carry `output_tokens_details.thinking_tokens` on every usage object (13 of 13, 6 above 0). The per-id sum is 157 for the root and 18 for the subagent, equal to `result.usage` (157) and `modelUsage.thinkingTokens` (175).
- The stream's `system` events of subtype `thinking_tokens` hold estimates (50, then 249) and belong to no message id. They are not a count.
- Stored transcripts, sample B, usage objects with the field and with a value above 0, of all usage objects: `claude-opus-5-5` 19,964 and 14,381 of 19,964; `claude-sonnet-5-5` 6,864 and 4,036 of 6,864; `claude-fable-5-2` 2,303 and 1,973 of 2,303; `claude-haiku-5-5` 714 and 502 of 714.

## S4: repeated message ids

- Within one file, 3,153 of 4,860 message ids span several lines, one per content block. Their usage is equal on every line (0 unequal) and the lines are adjacent (0 far apart).
- A sum over every line overstates a parent file by 2.07 (fresh input), 2.15 (cache write), 2.03 (cache read) and 2.98 (output). With subagent files the factors are 1.91, 1.97, 1.96 and 2.62.
- No message id occurs in a parent file and one of its subagent files, or in two subagent files (0 of 20 sessions). Once ids are counted once per file, summing files adds no error (factor 1.000 in all four buckets).
- Across 600 session files no message id occurs in two files, and no file holds lines of more than one session id. 11 files carry a compaction mark; none writes an earlier message id again.
- Resume, controlled case: the resumed turn appended to the same root transcript file. The file holds 6 message ids, 4 of turn 1 and 2 of turn 2, none twice.
- The one real overlap is between a stream and the transcripts: every message id of the stream is also in a transcript (7 of 7).

## What a headless trial leaves

- The root transcript lies in the config folder the root ran on, under `projects/<folder>/<session id>.jsonl`. The session id is in the stream's init event.
- In-process subagents write `<session id>/subagents/agent-<id>.jsonl` beside it, with `agent-<id>.meta.json` holding `toolUseId`, `agentType`, `model` and `spawnDepth`. `toolUseId` is the `parent_tool_use_id` of the subagent's events in the stream.
- The run left no `.superlite/metrics.jsonl`: `hooks/capture-agent-stop` writes a stop record only when `.superlite/stable.json`, `prime.md` or `pool.json` exists (`hooks/capture-agent-stop:5`), and no hook records the root's own transcript. Stop records therefore do not lead to these files in a trial without a plan run.

## Decisions for the plan

- Session totals: `modelUsage` of the last `result` event per session id, summed over models. Never `result.usage`.
- Tolerance: 0.02 holds. The measured gap is 0.0 in five buckets once transcripts are the usage source.
- `output` and `reasoning` come from transcripts only. A stream gives no final `output` and no `reasoning`, so a call known only from a stream has both as `null`.
- A headless root needs its own transcript and its subagent files as a usage source, found by the session id of the init event. Without them every headless trial would lose its token metrics to the accounting check.
- The once-per-id rule is needed within a file (factor 2 to 3) and between a stream and a transcript. Between transcript files it removes nothing, and a resume duplicates no id.
