# W4: how peer plugins measure themselves (CORE-9)

Web research, fetched 2026-12-09. No repository file read beyond the context file.

## Conclusions

- Only a few peers run scripted agent sessions. Superpowers (separate Quorum eval lab), Anthropic (`claude plugin eval`, skill-creator) and Tessl run with/without comparisons. Most workflow frameworks show unit tests of scripts or no behavioural test.
- The common design: same task, plugin on and off, 3 runs per arm by default, pass rate with spread, cost and time next to it. Trigger checks are separate: should-trigger and should-not-trigger prompts that do not name the skill.
- Cheap CI means free graders (regex, tool_used, file checks) on every change, paid judges only on release, and a spend cap.
- Reported effects are small and noisy. SWE-Skills-Bench: 39 of 49 skills gave zero gain. Signal or Noise: replicate spread (3.6 to 4.4 pp) matched the headline effect.
- Nobody found measures nested delegation, constraint loss across handoffs, or double-count-free descendant totals. Superpowers comes closest with per-subagent token attribution.
- Marketing token claims (30 to 50%) come without method. Treat as the baseline mistake.

## 1. Per project

| Project | Behavioural test? | Recorded numbers | Where, when |
|---|---|---|---|
| obra/superpowers | Yes. `tests/claude-code/*.sh` run `claude -p` and read transcripts; `tests/skill-size` caps SKILL.md at 20,000 bytes; evals moved to a separate repo (Quorum) | Quorum: pass/fail/indeterminate, post-check records, charged/estimated cost. Release notes quote run counts (24/24 to 3/24, control 8/10 vs treatment 5/10) | Static gates in public CI only; live scenarios 3 to 30+ min each, manual ([docs/testing.md](https://raw.githubusercontent.com/obra/superpowers/main/docs/testing.md), [evals README](https://github.com/prime-radiant-inc/superpowers-evals/), [release notes](https://github.com/obra/superpowers/blob/main/RELEASE-NOTES.md), 2026-07 to 2026-11) |
| Anthropic `claude plugin eval` | Yes. Fresh `claude -p`, graders, with/without arms | WITH, W/OUT, Δ, cost, duration, `results.json` (docs, 2026-09) | CI or release ([plugin-evals](https://code.claude.com/docs/en/plugin-evals)) |
| skill-creator | Yes. Paired subagent runs | pass_rate, time, tokens as mean ± stddev, delta (`benchmark.json`) | Manual ([SKILL.md](https://raw.githubusercontent.com/anthropics/skills/main/skills/skill-creator/SKILL.md)) |
| Vercel | Yes. Next.js 16 evals | Overall, build, lint, test pass rate; trigger rate | Published 2026-01-27 ([post](https://vercel.com/blog/agents-md-outperforms-skills-in-our-agent-evals)) |
| Tessl | Yes. Scenarios with/without | Weighted checklist score, uplift, activation | Registry on publish ([docs](https://docs.tessl.io/improving-your-skills/evaluate-skill-quality-using-scenarios)) |
| oh-my-claudecode | Yes. `benchmark/` runs SWE-bench vanilla vs plugin | Solve rate, tokens, time, error rate | No published results seen ([README](https://raw.githubusercontent.com/Yeachan-Heo/oh-my-claudecode/main/benchmark/README.md)) |
| BMAD-METHOD | `evals/` folders exist (agents, build, code-review); contents not read | Unknown | [repo](https://github.com/bmad-code-org/BMAD-METHOD) |
| spec-kit | `tests/` look like script, CLI and template unit tests; none seen invoking an agent (names only) | None seen | [tests](https://github.com/github/spec-kit/tree/main/tests) |
| SuperClaude | `tests/unit`, `tests/integration`, CI badge; "30-50% fewer tokens" with no method | None found | [repo](https://github.com/SuperClaude-Org/SuperClaude_Framework) |
| claude-flow/ruflo | 84.8% SWE-bench, 32.3% tokens, project-reported, not reproduced | n/a | [PR #763 check](https://github.com/williamzujkowski/williamzujkowski.github.io/pull/763) |
| Task Master | Jest unit/e2e with mocked APIs; live-model tests not confirmed | n/a | [tests](https://github.com/eyaltoledano/claude-task-master/tree/main/tests) |
| agent-os, tstack | No tests, evals or claims visible in the root listing | none | [agent-os](https://github.com/buildermethods/agent-os), [tstack](https://github.com/t3dotgg/tstack) |
| cursor/plugins pstack | No test directory seen; "ci fails while the generated copy is out of date" is a sync check; an eval playbook exists | none | [pstack](https://github.com/cursor/plugins/tree/main/pstack) |

Not checked: claude-flow's own test dir, BMAD eval contents, whether spec-kit integration tests start agents.

## 2. Trigger and routing

- skill-creator: 20 queries, 8 to 10 should-trigger and 8 to 10 should-not (near-miss negatives), 3 runs each, 60/40 train/held-out, best description chosen on the held-out score. No pass threshold stated.
- Superpowers: `tests/skill-triggering` uses naive prompts without naming the skill ([search summary](https://deepwiki.com/obra/superpowers/9.1-test-suite-overview), not read at source). New harness PRs must show "Let's make a react todo list" auto-triggers `brainstorming` (v5.1.0).
- Vercel: the skill was never invoked in 56% of cases by default; above 95% with explicit AGENTS.md instructions.
- Tessl demo: router skill loads 2 of 15 requests before, 11 of 15 after; in an empty project about a third of runs ([demo](https://github.com/tesslio/tessl-eval-demo)).
- `claude plugin eval`: a `tool_used: Skill` grader is a free trigger check ([docs](https://code.claude.com/docs/en/plugins/measure)).

## 3. With and without, repeats, noise

- Defaults: 3 runs per arm (plugin eval), 5+ per wording variant (superpowers writing-skills), 8 (bartek-890 ablation, 12 cases, $14.40), 1 to 10 (Tessl).
- Old-vs-new: skill-creator snapshots the old skill as the baseline.
- Reported stats: Wilson and bootstrap 95% intervals, pass@3 and pass^3 ([bartek-890](https://github.com/bartek-890/superpowers-evals)); McNemar test on paired gains and regressions ([Regression Tax](https://arxiv.org/html/2607.22520)).
- Superpowers v5.0.6: 5 versions, 5 trials each, identical quality scores.

## 4. Context cost

- Superpowers: 20,000-byte SKILL.md ceiling, because Claude Code truncates re-attached skills after compaction at about 20,000 characters ([test script](https://raw.githubusercontent.com/obra/superpowers/main/tests/skill-size/test-skill-size.sh)).
- Claude Code: `claude plugin details` prints always-on tokens per component. Hooks and MCP get no estimate. The `/plugin` view highlights 2,000+ always-on tokens ([measure docs](https://code.claude.com/docs/en/plugins/measure)).
- SWE-Skills-Bench: token overhead per skill from −77.6% to +450.8%, mean +10.5%, uncorrelated with gain ([arXiv 2603.15401](https://arxiv.org/html/2603.15401v1), 2026-03).
- Signal or Noise: +72% to +394% total tokens by model ([arXiv 2608.23067](https://arxiv.org/html/2608.23067v1)).

## 5. Sub-agent flows

- `analyze-token-usage.py` groups usage by `agentId` from the transcript (input, output, cache creation, cache read). It prices cache tokens like plain input ([source](https://raw.githubusercontent.com/obra/superpowers/main/tests/claude-code/analyze-token-usage.py)).
- Superpowers v6.2.0: controllers refused foreign ledgers at 6 to 13 tool calls; plan scoping cut this. v6.4.1: sessions ran only the named test file in 11 of 12 probe runs.
- Claude Code OTel `token.usage` carries `query_source` (main/subagent), `agent.name`, `skill.name`, `plugin.name`.
- Not found: handoff-quality or lost-constraint measurement for any plugin. Search: web queries on subagent handoff metrics returned none.

## 6. CI practice

- Free graders every change; judge graders on release tags; `--max-cost-usd` (CI example 20) exits 2 with `partial: true`; threshold 0.8 exits 1; pin `--model` and `--judge-model`; `--ablation none` halves cost ([docs](https://code.claude.com/docs/en/plugin-evals)).
- Superpowers: only static gates in public CI; live evals stay local because of permissive modes. One matrix cell is one paid attempt with no auto-retry.
- Tessl: `--skip-baseline`, `--skip-scoring` for activation-only runs.
- Plugin eval example cost: $0.41 for 6 runs of one case ([byteiota](https://byteiota.com/claude-code-plugin-evals-read-the-delta-not-the-score/), secondary).

## 7. Traps (quotes)

- Delta over score: "If a case scores 1.0 both with and without the plugin, the plugin isn't what made it pass" (plugin-evals docs).
- Judge drift: bartek-890 moved the judge from Haiku 4.5 to Sonnet 5.5 after Haiku "failed a correct control answer 3/3". The `saw-red` grader passed 3 runs because `node --test` failed for an unrelated reason. Two cases' numbers were invalid from a scaffold bug.
- Forced hints: Tessl arms get "You must use them if needed", which may inflate loading rates; day-to-day shifts mean compare only within one run.
- Single-run noise: Signal or Noise reports replicate spread of 4.4 and 3.6 pp "comparable to the headline effect"; Regression Tax ran one run per task and flags it.
- Regressions hide in net rates: 553 gains vs 324 regressions, offsetting 59% (Regression Tax, 2026-07).
- Prompt wording: Vercel found "You MUST invoke the skill" anchored agents on docs; initial suite had ambiguous prompts and test leakage.
- Compression regressions: superpowers v6.2.0, deleting TDD rebuttals cut compliance "control 8/10 → treatment 5/10".
- Eval cost: Quorum scenarios "3-30+ minutes each", live runs kept out of public CI.
- Anthropic: Opus 4.5 went from 42% to 95% on CORE-Bench after grading bugs were fixed ([Demystifying evals](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents), undated in fetch).

## 8. Not measured by anyone found

AC2 reasoning tokens and sent-once vs processed-repeatedly split; AC3 nesting depth, descendant roll-up without double counting, CPU time, peak memory, redundant calls; AC4 grandchild constraint propagation; AC5 cost per successful task including failed attempts (Quorum reports charged cost per cell but "only final pass rows are comparable"); AC6 a rule rejecting savings that worsen quality; AC7 instrumentation overhead.

## Recommendations for CORE-9

1. AC5: Run each task 3 times per arm, report success rate with a Wilson interval beside tokens and time; not a single score.
2. AC5: Compare against the committed baseline in the same run only, since scores shift day to day.
3. AC6: Gate on paired gain and regression counts per task and fail on any new regression, not on a net mean. Report token drops only when success does not fall.
4. AC1: Use deterministic post-checks first; add a judge only for output quality, pinned and checked on a known-correct control.
5. AC4: Build the grandchild-constraint task as a planted-constraint scenario, as superpowers plants bugs, and check the grandchild's output deterministically.
6. AC2/AC3: Copy per-`agentId` attribution from `analyze-token-usage.py`, but price cache reads separately and keep unknown counts unknown.
7. AC1: Separate trigger checks (should and should-not prompts, no skill names) from outcome checks.
8. AC7: Add a size gate for skill bodies and an always-on token figure; hooks need their own measurement.
9. AC5/AC7: Run free checks on every change and paid sweeps on release or demand, with a spend cap and a partial-run flag.
10. AC1: Start with 20 to 50 tasks from real failures; keep a low-pass capability set apart from a near-100% regression set.

## Mistakes others made

1. Reported token savings with no baseline or method (SuperClaude, claude-flow: sources in section 1).
2. Judged by the with-plugin score alone ([plugin-evals docs](https://code.claude.com/docs/en/plugin-evals)).
3. Used a weak judge that failed a correct answer ([bartek-890](https://github.com/bartek-890/superpowers-evals)).
4. Single run per task, so small deltas were indistinguishable from noise ([SWE-Skills-Bench](https://arxiv.org/html/2603.15401v1), [Regression Tax](https://arxiv.org/html/2607.22520)).
5. Told the agent to use the skill, inflating gains ([Tessl demo](https://github.com/tesslio/tessl-eval-demo)).
6. Test prompts named the skill, so triggers were never tested ([byteiota](https://byteiota.com/claude-code-plugin-evals-read-the-delta-not-the-score/)).
7. Compressed skill text without a control and cut compliance 8/10 to 5/10, caught only by a probe ([superpowers v6.2.0](https://github.com/obra/superpowers/blob/main/RELEASE-NOTES.md)).
8. Left tests leaking answers or checking implementation details ([Vercel](https://vercel.com/blog/agents-md-outperforms-skills-in-our-agent-evals)).
