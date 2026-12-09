# W5: how open-source coding agents run their own regression benchmarks

Method: web only (WebFetch and WebSearch summaries; the fetch tool summarizes pages, so quotes are as returned). "Not found" means the page I fetched did not say it.

## Conclusions

- Only three projects keep a regression gate in their repository: Gemini CLI (pass-rate policies), OpenHands SDK (label-triggered integration and behavior tests with cost) and Cline (pass@k, baselines folder, classifier). Aider, Roo Code and mini-swe-agent run benchmarks by hand, to compare models.
- Everyone uses a cheap tier with a mocked model on every commit and a live-model tier on demand. OpenHands states cost: $0.5 to $3 per LLM run, $100 to $1000 per benchmark run.
- Noise is handled by repeats and by probabilistic bars, never by one run. Aider quotes ±2%. Gemini CLI gates PRs only on tests with a stable nightly history.
- Failure classes that separate infrastructure from agent failure exist in Cline, SWE-agent and Gemini CLI. Factory reruns only non-harness failures.
- Goose's `/bench` bot is the closest match to AC5/AC6. It compares a PR with a fresh concurrent baseline and reports pass rate with a CI next to cost and requests. It refuses a verdict below 20 tasks.
- No project measures delegation overhead, grandchild constraint loss, or per-agent attribution. Anthropic reports multi-agent at about 15x chat tokens.

## 1. Per project

| Project | Tasks, check | Recorded per run | Stored / when |
|---|---|---|---|
| Aider | Exercism polyglot, unit tests, up to `--tries` 2 ([README](https://raw.githubusercontent.com/Aider-AI/aider/main/benchmark/README.md), [benchmark.py](https://raw.githubusercontent.com/Aider-AI/aider/main/benchmark/benchmark.py)) | `pass_rate_N`, `percent_cases_well_formed`, malformed responses, syntax and indentation errors, `num_exhausted_context_windows`, `test_timeouts`, `lazy_comments`, cost, duration, prompt/completion tokens, `commit_hash` | YAML and `.aider.results.json` per case in untracked `tmp.benchmarks/`; leaderboard by PR; manual |
| OpenHands SDK | Programmatic tests per commit; LLM integration tests daily and on PR label; evals on label `run-eval-N` ([SDK paper](https://arxiv.org/html/2511.03690v2), [PR 6091](https://github.com/OpenHands/software-agent-sdk/pull/6091)) | Per model: success rate, n/N, cost, tokens, skipped, failure reason, log link | Bot comment on release PR; 10 integration and 5 behavior tests per model |
| OpenHands Index | 5 categories, e.g. SWE-bench Verified 500 ([about](https://index.openhands.dev/about)) | Score, mean USD and seconds per instance | Public leaderboard |
| Cline | 5 smoke, 12 e2e problems, `cline-bench` ([evals README](https://github.com/cline/cline/blob/main/evals/README.md)) | pass@k, pass^k, flaky label, failure pattern | `baselines/` folder; nightly e2e "not yet implemented" |
| Roo Code | Exercism, 5 languages ([evals repo](https://github.com/RooCodeInc/Roo-Code-Evals)) | `taskMetrics`: tokens in/out, cost, duration, tool usage; `toolErrors` ([DeepWiki summary](https://deepwiki.com/RooCodeInc/Roo-Code/16.1-evals-architecture-and-setup)) | Postgres, not the repo |
| Gemini CLI | `evals/*.eval.ts`, tool-call assertions ([README](https://github.com/google-gemini/gemini-cli/blob/main/evals/README.md)) | Pass rate per test, 7-night history | CI plus nightly |
| Goose | `/bench` bot, TB4 suite ([PR 13048](https://github.com/aaif-goose/goose/pull/13048), Oct 2026) | Pass rate ±CI, cost, requests per trial, tokens per request, median agent time | PR comment, details expire in 14 days |
| mini-swe-agent / SWE-agent | SWE-bench | `exit_status`, `instance_cost`, `api_calls` in `.traj.json` ([docs](http://mini-swe-agent.com/latest/usage/output_files/)) | Per-run files; limits $3, 250 steps |
| AutoGenBench | Scenario JSONL, `--repeat` | Logs, `[agent]_messages.json`; tabulate shows Successes, Failures, Missing ([PyPI](https://pypi.org/project/autogenbench/0.0.1a1/)) | Per repetition folders |

## 2. Efficiency metrics

- Aider records cost, tokens (prompt, completion, thinking), seconds per case and context exhaustion, beside pass rate.
- OpenHands comments and the Index print cost next to success. Goose adds requests per trial and tokens per request.
- Cursor trusts latency, token efficiency, tool-call count and cache-hit rate as "directionally useful" only, and treats tool-call error rate as a signal of broader issues ([Cursor, 2026-04-30](https://cursor.com/blog/continually-improving-agent-harness)).
- Artificial Analysis, via a secondary summary ([i10x](https://i10x.ai/news/artificial-analysis-harness-comparisons-coding-agents-cost)), holds the model fixed across 13 harnesses: score within a few points, cost per task $0.11 to $0.62. I did not open the primary data.
- Not found: tokens split by cache class in any in-repo benchmark. Roo's cache accounting is unconfirmed.

## 3. Failure classes

- Cline classifier: provider_bug, transient (rate limit, timeout, overloaded), harness, environment, policy, auth.
- SWE-agent: `exit_cost`, `exit_context`, `exit_format`, `exit_error`, `exit_command_timeout`, `exit_total_execution_time`, each also as `submitted (exit_*)`. SWE-bench Pro counts across 730 tasks per model are in [nilenso](https://nilenso.github.io/swe-bench-pro-cost-token-time-analysis/reference.html). The harness sets them, not the model.
- Google's gbench separates `exit_environment_error` ([gbench](https://github.com/google-deepmind/gbench/blob/main/docs/evals/swe_bench_live.md)).
- mini-swe-agent: Submitted, LimitsExceeded, ContextWindowExceededError.
- Cursor: InvalidArguments, UnexpectedEnvironment, ProviderError, UserAborted, Timeout; "any unknown error is treated as a harness bug".
- OpenHands StuckDetector: same action and observation 4 times, same error 3 or 4 times, A/B alternation 6 times ([docs](https://docs.openhands.dev/sdk/guides/agent-stuck-detector); search summary disagrees on thresholds). It is a runtime guard, not a benchmark metric.
- Anthropic: resource limits caused 5.8% infrastructure errors at strict caps and 0.5% uncapped; a 6-point score gap between setups ([infrastructure noise](https://www.anthropic.com/engineering/infrastructure-noise), date not shown).

## 4. Baselines and gates

- Gemini CLI: new evals start `USUALLY_PASSES`. Promotion to `ALWAYS_PASSES` needs at least 7 nightly runs. PR runs use only tests with at least 60% per night and an 80% aggregate over six days. A PR failure is rechecked on `main` and marked "Pre-existing". A test passes if at least half of up to four attempts pass.
- Goose: baseline run fresh and concurrently on `main`; CI on the delta; no verdict under 20 tasks; flipped tasks listed.
- OpenHands: release PR carries `integration-test` and `behavior-test` labels. Benchmark eval is "Optional but Recommended" per a third-party release skill, not an automatic gate.
- Cline: `baselines/` exists. Its format and thresholds are not documented in the README.
- Factory: three trials, rerun only non-harness failures, compare cost and time only on tasks passed in all three trials ([Factory](https://factory.com/articles/evaluating-coding-agents-on-your-codebase); the page's date is inconsistent, 2026-09-24).

## 5. Delegation

- Anthropic: multi-agent about 15x chat tokens, agents about 4x; token use explained 80% of BrowseComp variance; early lead agents spawned 50 subagents for simple queries; vague delegations caused duplicate work ([multi-agent research system](https://www.anthropic.com/engineering/multi-agent-research-system), date not shown). It measured the whole system, not delegation overhead.
- AutoGenBench logs messages per agent, but token use per agent is not a built-in metric.
- Searched for per-subagent metrics in Aider, OpenHands, Cline, Roo, Goose, SWE-agent: none found.

## 6. Lessons

- Aider: "There is always some variance in benchmark results, typically +/- 2% between runs with identical prompts" ([Aider, 2024-08-26](https://aider.chat/2024/08/26/sonnet-seems-fine.html)).
- Aider's 89-task laziness test reports no repeats and the author says it "is not a rigorous test" ([2023-12-21](https://aider.chat/2023/12/21/unified-diffs.html)).
- Anthropic: "a task that passed on one eval run might fail on the next"; shared state let Claude read git history from earlier trials; Opus 4.5 scored 42% on CORE-Bench until grading bugs were fixed ([Demystifying evals](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents), date not shown). Claude Code added evals after employee feedback, for narrow areas first.
- Anthropic: treat leaderboard gaps under 3 points with skepticism.
- Cursor: offline benchmarks "only approximate real usage"; adds A/B online Keep Rate and satisfaction. A costlier summarizer was dropped for negligible gain.
- Noise band (third-party, [DEV](https://dev.to/topuzas/your-harness-didnt-get-better-it-got-lucky-noise-bands-for-agent-evals-fjk)): Factory's Droid 5 runs differed by 3.4 points; a 2.5-point harness drop sat inside ±6.7. Secondary, unverified.
- Overfitting: no maintainer post found. I searched Aider only; the Aider overfitting claims I found are third-party.

## 7. Cheap proxies

- OpenHands: programmatic tests mock the LLM per commit.
- Cline: contract tests, no LLM calls, cover tool-call parsing.
- opencode: recorded HTTP cassettes ([DeepWiki](https://deepwiki.com/sst/opencode/9.5-nix-packaging); not verified in repo).
- Gemini CLI: static eval validator and `eval:validate` scripts.
- Aider: replays cached `.aider.results.json` instead of rerunning.
- Codex `codex-rs/core/tests`: names only seen; contents not confirmed.

## 8. What none measure

Tokens by class per agent in a tree; descendants rolled into the root without double counting; CPU time and peak memory; handoff and retry counts; a grandchild constraint test; cost per successful task including failed attempts (Factory comes closest); a rule that a token saving must not worsen success.

## Recommendations for CORE-9

1. AC5: record repeated trials per task and report a pass rate with an interval, as Goose does; refuse a verdict below a task floor.
2. AC5: store the baseline in the repository, keyed by superlite version, model and environment, as Aider's `commit_hash` and `model` allow.
3. AC1/AC6: start each capability task as non-gating and promote it after at least 7 stable runs, as Gemini CLI does, so only proven tests gate.
4. AC3: classify exits as agent failure, limit hit, infrastructure, stall, using SWE-agent and Cline classes; unknown counts as a harness bug (Cursor).
5. AC3: rerun only non-agent failures, and keep them in a separate count (Factory).
6. AC5: compare cost per success including failed attempts; compare efficiency only on tasks passed in all trials.
7. AC7: keep a mocked-model tier on every change and a live tier on demand, as OpenHands does.
8. AC6: gate on success first; show tokens and turns as diagnostics, as Cursor does.
9. AC2: record cache classes separately, since no project documents them.
10. AC4: build the grandchild-constraint task yourself; no project offers one.

## Mistakes others made

1. Single-run claims: Aider's unified-diff post has no repeats ([source](https://aider.chat/2023/12/21/unified-diffs.html)).
2. Unequal resources: a 6-point score gap came from caps, not the model ([Anthropic](https://www.anthropic.com/engineering/infrastructure-noise)).
3. Shared state between trials leaked git history ([Anthropic](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)).
4. Grading bugs hid capability: 42% scored on CORE-Bench until fixed (same source).
5. A cost-limit pass count mixed into "submitted" hides limit hits; SWE-agent prefixes them ([nilenso](https://nilenso.github.io/swe-bench-pro-cost-token-time-analysis/reference.html)).
6. Nightly e2e documented but not built in Cline ([README](https://github.com/cline/cline/blob/main/evals/README.md)).
7. Stuck detector re-fired at once after a resume ([OpenHands issue 6648](https://github.com/OpenHands/software-agent-sdk/issues/6648)).
8. Spawning 50 subagents for a simple query ([Anthropic](https://www.anthropic.com/engineering/multi-agent-research-system)).
