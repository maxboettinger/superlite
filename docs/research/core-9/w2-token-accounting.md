# W2: token accounting and attribution across nested agents

Web research, fetched 2026-12-09. Vendor docs are undated; "fetched" is the date. No repository file was read. "Search summary" means I saw only a search-result summary, not the page.

## Conclusions

- Anthropic `usage` has three disjoint input buckets and one output count. Total input = `input_tokens` + `cache_creation_input_tokens` + `cache_read_input_tokens`. OpenAI, Gemini, Codex and OpenTelemetry (OTel) treat cached tokens as a subset of input and reasoning as a subset of output. Normalise per provider before summing.
- Claude Code `result.usage` excludes subagents. `total_cost_usd` and `modelUsage` include them.
- A subagent's `total_tokens` (hook, `subagent_completed`) is its final request only. It is not run cost.
- Dedupe by API message id. Per-step `output_tokens` in Claude Code messages is a placeholder; real output is on the result.
- Tracing tools keep usage on leaf LLM-call records and derive subtree totals. Totals stored on parents double-count.
- No tool reports "repeated processing" directly. Derive it from cache fields, with limits (section 2).
- Published overhead numbers are thin: one vendor figure (about 15x chat tokens), one preprint on constraint loss (85% attenuation, 32B model), one 12-run anecdote.

## 1. Token classes

| Source | Fields | Relations |
|---|---|---|
| Anthropic API | `input_tokens` (after last cache breakpoint), `cache_creation_input_tokens` (= `cache_creation.ephemeral_5m_input_tokens` + `ephemeral_1h_input_tokens`), `cache_read_input_tokens`, `output_tokens`, `output_tokens_details.thinking_tokens` | input buckets disjoint; thinking is inside billed output (platform.claude.com prompt-caching, extended-thinking) |
| Claude Code OTel | metric `claude_code.token.usage` `type`=`input`/`output`/`cacheRead`/`cacheCreation`; event `api_request`: `input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_creation_tokens`, `cache_creation_5m_tokens`, `cache_creation_1h_tokens` | `input` excludes cache (code.claude.com/docs/en/monitoring-usage) |
| OTel GenAI | `gen_ai.usage.input_tokens`, `.output_tokens`, `.cache_read.input_tokens`, `.cache_creation.input_tokens`, `.reasoning.output_tokens` | cache in input, reasoning in output (opentelemetry.io registry; page marks them moved) |
| OpenAI Responses | `input_tokens`, `input_tokens_details.cached_tokens`, `output_tokens`, `output_tokens_details.reasoning_tokens` | subsets (search summary; official page showed names only) |
| Codex rollout | `token_count`: `total_token_usage` (cumulative), `last_token_usage`: `input_tokens`, `cached_input_tokens`, `output_tokens`, `reasoning_output_tokens` | subsets; `codex exec --json` omits reasoning (search summary of openai/codex#19022) |
| Gemini | `promptTokenCount`, `cachedContentTokenCount`, `candidatesTokenCount`, `thoughtsTokenCount`, `totalTokenCount` | cached inside prompt; thoughts apart from candidates (search summary) |

Not established: whether adaptive-thinking Anthropic responses report `thinking_tokens`. Only the manual-thinking page names it.

Unknown: store `null`, never 0. Claude Code can zero cost fields after a crash (`error_during_execution`), so a zero there means unknown (agent-sdk/cost-tracking). A blog analysis also keeps `None` apart from `0.0` (dev.to/khan5v, March, year not shown).

## 2. Repeated processing

Per request: sent fresh = `input_tokens` + `cache_creation`; reprocessed = `cache_read`. Later requests that re-send a prefix report it as `cache_read`, or as `input_tokens`/`cache_creation` again after a miss.

Limits:
- A miss re-creates old content. The docs example shows a changed `budget_tokens` re-creating 1,370 tokens (extended-thinking page). Creation does not prove first send.
- TTL is 5 minutes or 1 hour. Write price 1.25x or 2x, read 0.1x (0.05x on Sonnet 5.5) (prompt-caching page).
- A provider without cache fields cannot be split. Mark unknown.
- OpenAI and Gemini give cached only as a subset; uncached = total minus cached.

## 3. Roll-up

- Langfuse: usage only on `generation`/`embedding` observations; each token in one key; overlapping buckets double-count (langfuse.com token-and-cost-tracking). Tree aggregation not documented there.
- Phoenix: counts only on LLM spans; ingestion adds `cumulative_llm_token_count_*` ("this span and descendants"); trace total sums roots. A tracer that also put sums on a CHAIN root counted every turn twice (nicsuzor/academicOps PR 2952, search summary).
- LangSmith: parents show aggregated values; docs do not say whether stored or computed (docs.langchain.com cost-tracking).
- Weave: redirects only; nothing read.
- Neither OTel nor OpenInference says whether span token attributes are own or cumulative (dev.to/khan5v). That post says Langfuse double-counted when a Microsoft Agent Framework integration typed model-bearing spans as generations (secondhand).

Rule: own usage on the leaf call; subtree sum derived; never stored on parents.

## 4. Claude Code

- Subagent transcript: `~/.claude/projects/<project>/<session>/subagents/agent-<id>.jsonl` (sub-agents page; hooks page). `SubagentStop` input: `agent_id`, `agent_type`, `agent_transcript_path`, `last_assistant_message`; no usage fields.
- `result`: `usage` excludes subagents; `total_cost_usd` and `modelUsage` include them; docs say use `modelUsage` for tree totals (agent-sdk/cost-tracking). In streaming input mode `usage` covers one turn's main loop.
- Dedupe: parallel tool calls share one message id; count once. Read output from the result, not from steps.
- Resumed sessions: the result already contains earlier spend (v2.1.277+). Do not sum.
- Per subagent run: PostToolUse `Agent` response has `totalTokens`, `totalDurationMs`, `totalToolUseCount`, `usage`, all final-request only (hooks page). Docs say sum via `query_source` `subagent` metrics.
- OTel `agent_id`, `parent_agent_id` (v2.1.310+), `agent.name` give tree edges. Stream `parent_tool_use_id` links nested messages at any depth (headless page). Default depth cap 3.
- Separate process (`claude -p` child): reports its own `result`, `total_cost_usd`, `modelUsage`. The parent sees only Bash output, so its totals exclude the child. This is my inference from the cost model; no doc states it.
- Overlap between parent and subagent files is disputed: one report found 22 of 176 subagent files repeating a parent message id (about 3.1M of 6.9B tokens), another found none (search summaries). Key dedupe on message id across the whole session tree.

## 5. Attributing communication

- Parent to child: the Agent tool prompt string is the only content the parent passes (agent-sdk/subagents). The child also loads CLAUDE.md files, git status, its system prompt and a roster (sub-agents page). Size the prompt string, and size the child's first-request input as the full intake.
- Child to parent: the Agent tool result text, same as `last_assistant_message`.
- Repeated context: the child's `cache_read` on later requests, plus the prefix shared with siblings.
- OrchBench defines an Information-Loss Rate between agents (arXiv 2607.25656, search summary).

## 6. Measured overhead

- Anthropic, 2025-06-13: agents about 4x chat tokens, multi-agent about 15x. On BrowseComp, token use explained 80% of performance variance. Opus 4 lead plus Sonnet 4 subagents beat single Opus 4 by 90.2% on an internal research eval. Vendor-measured. Vague delegation produced duplicated searches (anecdote).
- Cognition, 2025-06-12: no measurements; argues from a Flappy Bird example.
- MAST (arXiv 2503.13657; v1 2025-03-17, v3 2025-10-26): 1,600+ traces, 7 frameworks, 14 modes. Final-version figures from a search summary: loss of conversation history 2.8%, information withholding 0.80%. Earlier drafts differ (6.02%). Cite the version.
- Communication-token papers, summaries only: KVComm 2510.12872, PACT 2606.05304 (19–23% of debate tokens), 2608.17188.

## 7. Constraint propagation tests

- Fiducia-bench (arXiv 2608.16055, 2026-08-17): 626 episodes, 100 variants. Share of discovered facts attenuated at distance 2: 0% single loop, 56% fixed pipeline, 85% orchestrator-subagent for a 32B open model; gpt-4.1-mini 3–6%. Scored by trajectory replay.
- AgntID blog (2026-05-26): Claude Code 2.1.138, haiku-4-5, "do not modify" given only to the orchestrator, 12 runs. Constraint missing from the verbatim delegation prompt in 7 of 12. Scored on the delegation prompt, then on write attempts. No statistics; vendor blog.
- SPAR proposal: three constraint classes, four depths, no results.
- PerspectiveGap and OrchBench score delegation prompts without running workers (summaries only).

## Recommendations for CORE-9

1. AC2: store per-call usage as disjoint buckets (`fresh_input`, `cache_creation`, `cache_read`, `output`) plus optional `reasoning` as a subset of output. Convert OpenAI, Gemini and Codex on ingest.
2. AC2: record unknown as `null`; treat crash-zeroed results as unknown.
3. AC2: define sent once = `fresh_input` + `cache_creation`; processed repeatedly = `cache_read`. Note the miss caveat.
4. AC3: dedupe on API message id across parent and subagent transcripts.
5. AC3: take root totals from `modelUsage` or OTel `query_source=subagent`, never `result.usage`. Cross-check against a transcript sum.
6. AC3: keep usage on leaf calls and derive subtree sums. Do not use `total_tokens` from `subagent_completed` as cost.
7. AC2: attribute delegation as prompt-string size plus child first-request input, and replies as returned-text size.
8. AC4: check the grandchild constraint twice: present in each hop's verbatim prompt, and forbidden action absent in the outcome.
9. AC5, AC6: report success rate beside tokens; Anthropic found token use tracks success, so token cuts are diagnostics only.
10. AC7: time the capture path (transcript parse versus OTel) before default-on.

## Mistakes others made

1. Summing per-message usage without id dedupe over-counts parallel tool calls (agent-sdk/cost-tracking).
2. Reading per-step `output_tokens` as real output (same page).
3. Reading `result.usage` as the tree total (same page).
4. Summing resumed-session results (same page).
5. Storing turn sums on a parent span and on LLM spans (academicOps PR 2952, search summary).
6. Counting Codex `token_count` rows with an unchanged cumulative total: 41,624 of 105,966 rows in one user's data (ccusage#884, search summary).
7. Adding Gemini `cachedContentTokenCount` to `promptTokenCount` double-charges cache (search summary of several GitHub issues).
8. Treating a subagent's final-request `total_tokens` as run cost (hooks page and monitoring-usage page say it is not).
