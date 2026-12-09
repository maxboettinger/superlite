# Design: tool feedback that reaches GitHub, one member-call lifecycle, no hard maxapp coupling

Date: 2026-12-09. Orchestrator: the max-core backlog main session (AI orchestrator). Repository: superlite, branch `superlite/tool-feedback-and-decoupling`.

## Goal

Agent sessions report every problem they hit with Max's own tools, the report reaches the right GitHub repository at once, and no capability is built twice across superlite and max-core.

Issues: maxboettinger/superlite#1646, #1647, #1648. Read each issue body; they hold the evidence.

## Max's decisions (2026-12-09)

1. `sl feedback` gets per-tool targets. superlite stays generic: a target is config. Max's targets (max-core, maxapp, council, hillclimb, hooks, rules) are configured from max-core, never hard-coded here (#1646).
2. A reported problem reaches GitHub right away: dedup search on the target's open issues, then a comment on the match or a new issue, after the existing privacy scrub. The inbox stays only as the offline fallback (#1646).
3. superlite owns the member-call run lifecycle; max-core council will call it and delete its copy in a max-core follow-up (#1647).
4. This session runs this plan through a plan lead; the superlite backlog's own session keeps its batches.

## Rulings (main, vetoable)

- The once-per-session reminder at Stop and SessionEnd belongs to the feedback capability and lives in superlite's hooks; using-superlite carries the rule text for sessions while they work. Codex and pi get the rule text.
- The ship and test command name becomes a config key whose value for Max is `maxapp`; remote tree paths come from `maxapp remote tree` (#1648).
- One documented `sl` command answers "is a superlite run active for this session or checkout" for outside hooks (#1648).
- Order: #1646, then #1648, then #1647. #1647 builds on #1565, which the superlite backlog builds now as B509 (lead W33): start #1647 only after B509 is merged on origin/main, and rebase onto it first.
- Release: follow AGENTS.md. Patch bump at ship through `scripts/bump-version.sh`; no minor or major release.

## Definition of done

- #1646: `sl feedback add --target <name> "<text>"` files or comments on a real GitHub issue in the target's repository (checked once on a real call against a test issue you then close), dedup and scrub covered by tests, offline fallback retried later; targets load from config, none configured means superlite alone; Stop/SessionEnd reminder fires once per session in Claude Code (hook test); the untriaged entries in this machine's feedback inbox are triaged and filed once.
- #1648: no fixed `maxapp` name and no copy of the remote tree rule remain in `skills/subagent-driven-development/scripts/` (grep in the final review); the run-active command is documented and tested.
- #1647: `sl opinion` runs unchanged on the shared interface; a test caller standing in for council starts, reads and closes a member call through the documented interface only.
- Every test layer the project defines is green; superlite's final review approves.

## Council (Max's order)

1. Plan: after your self-review of the task plan, run the max-core council skill in plan mode on it (`/Users/max/github/max-core/skills/council/SKILL.md`, `rules.md`, tool note `/Users/max/github/max-core/tools/council.md`), with `--rules` set to this repository's AGENTS.md, `/Users/max/github/max-core/principles/simplicity.md` and `/Users/max/github/max-core/principles/reuse-and-fit.md`. Answer every blocker and should through `council ledger` until `council status` gives `next.step` done.
2. Code: before you report DONE, run the council in code mode (sol loop) on the branch diff against `origin/main`, with the checks' output as `--checks`, until `next.step` is done; then `council cleanup --run <run> --final`.
3. Neon fails with "no structured_output" (max-core#389). Until #389 ships, a round whose only gap is neon skipped counts as accepted when every other member approves; note the skip.
4. Any other `to_max` is a decision: report NEEDS_DECISION with question.json. Name both run folders and their last rounds in your report.

## Rules

- No duplicates: before building, search superlite and max-core for a capability that does it and extend that. Name what you checked in your report.
- File every problem you hit with superlite (`sl feedback add`) or a max-core tool right away, also when you worked around it.
- Settle every T3 thread you or your workers created once it is done (`t3_thread_organize`, action settle).
- Never push, merge, open a pull request or ship; main integrates.

## Stop conditions (report NEEDS_DECISION)

- A change needs a file that a running superlite backlog batch changes (check `sl backlog status` in the main checkout and the batch branches), other than through a rebase after it merged.
- A decision above turns out wrong or impossible against the code or the docs.
- Scope beyond the three issues.

## Research

- `/Users/max/github/max-core/.superlite/research/tool-feedback.md`: what `sl feedback` does today, the gaps, the hook seams.
- `/Users/max/github/max-core/.superlite/research/dup-audit.md`: the duplicates between max-core and superlite with file:line.
- `/Users/max/github/max-core/.superlite/research/t3-thread-settle.md`: settling T3 threads.
