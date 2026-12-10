---
name: verification-before-completion
description: Use when about to claim work is complete, fixed, or passing, before committing or creating PRs
---

# Verification Before Completion

Evidence before claims. Never say "done", "fixed" or "passing" without fresh proof from this session.

## Acceptable evidence

- The one-line summary (`passed failed skipped seconds`) from `<skill-dir>/../subagent-driven-development/scripts/sl run_tests --full` after the last change.
- Or a focused run you executed yourself after the last change, covering exactly what you claim.
- For a build, a lint or a type check: that command's exit status and summary line.
- For a bug fix: the original reproduction now passing, plus its regression test and the summary line of a run that saw that test fail.
- For UI work: one check of the screen in its real container and real data state (not the component alone, not the loading state), named as the evidence.

## Rules

1. Name the command that proves the claim.
2. Run it fresh, or reuse a result only if nothing changed since that green run. If nothing changed, do not re-run.
3. Read the 2 to 3 lines the claim rests on: the counts, the exit code, the failure ids. Not just "no error scrolled by".
4. State the result honestly: "47 passed, 0 failed (run_tests --full, after the last edit)", or the actual failures.
5. Scope the claim to the evidence. A passing unit test does not prove the build works. A clean lint does not prove tests pass. An agent saying "DONE" does not prove the diff is right: check `git status --short` and `git diff --stat`, and read the evidence it reports.

## Full-suite runs

Run `<skill-dir>/../subagent-driven-development/scripts/sl run_tests --full` for full suites (or `--fast PATHS` for a focused run); it prints one summary line, so logs stay out of your context. Run it once per wave and once at the end, not after every small edit.

## Requirements and delegated work

Re-read the plan or request and tick each requirement off against the code and tests. A green suite does not mean the spec is met. Confirm the files a subagent changed match what its task owned.

## After a final review

An inline build and a planned run follow the same rounds. `sl` is `<skill-dir>/../subagent-driven-development/scripts/sl`.

- `Verdict: CHANGES_REQUESTED`: send every finding to fixers (`../subagent-driven-development/fixing.md`). Then a fresh final reviewer reviews the next round. Rebuild its packet as round 1 did (`../subagent-driven-development/SKILL.md`, Final review 2), with `--since <reviewed head>` (the head the earlier packet printed as `reviewed head:`) and `--previous <rounds.md>` from `sl findings rounds --plan <PLAN> --out <rounds.md>` (inline: `--plan .superlite`). Add `--full-diff` and run the opinion pass only for a `Full review`. That reviewer reads the whole diff again and rechecks each earlier finding against its fix (section 0b).
- `Verdict: APPROVED` with an accepted opinion finding (a confirmed Sol finding): send it to fixers like a CHANGES_REQUESTED finding, then re-review the same way.
- Stop at a plain `Verdict: APPROVED` with a green suite and every accepted opinion finding fixed or ruled, or after round 3. Fix round 3's findings without a fourth round, and write one `Ruling:` line per such fix that says no reviewer saw it.
- A test added or changed after the final review needs a red run before you claim done. A fixer's report shows it in its `- red:` line; a fix without one goes back to its fixer for that run. A fix you wrote yourself in an inline build: take the fix out, run the test red, then put the fix back. Name that run's summary line. `sl finish --plan .superlite` lists each red run it cannot see under `red runs:`. A test never seen failing proves nothing: list it as open. A doc-only fix (no code a test runs) needs no test.

## Red flags: stop and verify first

- "Should work now", "probably fine", "I'm confident".
- Satisfaction before the check ("Great!", "Done!").
- About to commit, push or open a PR without a check.
- Trusting a report without looking at its evidence.
- "Just this once", or being tired and wanting to finish.

## Never claim

Success with failures you decided to ignore. Say what fails and why it is acceptable, or fix it.
