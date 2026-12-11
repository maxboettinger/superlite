---
name: systematic-debugging
description: Use first on any bug report, failing test or unexpected behavior, even when the fix looks obvious, before changing code to fix it
---

# Systematic Debugging

Find the root cause before fixing. A fix without a known cause is a guess, and guesses create new bugs. Do not stack several changes at once.

In `/superlite:debug` without a plan you make the fix yourself; fix-only agents run only inside a plan run (`subagent-driven-development/fixing.md`), except for a final review's findings: `sl findings route --plan .superlite <report.json>` routes them without a plan to one brief whose files you commit.

Redact secrets: in every command, output and captured artifact you show, report or save as a fixture, write `<REDACTED>` in place of a secret. Build loops on environment variables so credentials stay out of commands, and quote only the lines of a capture that carry the signal. When redacted output is not enough to diagnose, say so and ask.

## Obvious failures: fix directly

A typo, a missing import, a clear stack trace pointing at the faulty line, a failing assertion whose cause is plain on reading the code. Fix it, re-run the focused test, move on. No ceremony.

## Everything else

1. **Build a feedback loop.** Most of the work is here: once a fast check goes red on this bug, the later steps only run it. Read the full error and stack trace, not just the first line. Ways to build one, roughly in this order (a fixer keeps to the commands its contract allows):
   - a failing test at the seam that reaches the bug (a failing test you were handed already is one);
   - an HTTP script against a running dev server, or a CLI run on a fixture whose output you diff against a known-good copy;
   - a headless browser script that drives the UI and asserts on the DOM, console or network;
   - a captured request, payload or event log replayed through the code path;
   - a throwaway harness: the smallest part of the system that reaches the code path in one call;
   - a fuzz loop over many random inputs, for "sometimes wrong";
   - a bisection script for `git bisect run`, when the bug appeared between two known states;
   - a differential run of the same input through the old and new version, or two configs;
   - last, a scripted human step (below).

   Tighten it: faster (cache setup, narrow the scope), sharper (assert the exact symptom, not "no crash"), deterministic (pin time, seed randomness, isolate the file system and network). A flaky bug needs a higher reproduction rate, not a clean repro: loop the trigger, add stress, narrow the timing window, until the rate is high enough to debug against.

   Done when you can name one command you already ran (show it and its output) that reaches the user's exact symptom and is:
   - red-capable: it goes red on this bug and green once fixed, not merely "runs";
   - fast: seconds, not minutes;
   - deterministic, or for a flaky bug a measured reproduction rate (for example 37 of 50 runs);
   - unattended, or a scripted human step when no unattended repro exists.

   Reading code to find where the loop should reach is part of building it; a fix still waits for the red loop. Cannot build one: stop, list what you tried, and ask for access to an environment that reproduces it or a redacted capture (log, HAR file, recording with timestamps). A fixer reports NOT_FIXED with that list.

   Scripted human step: when only a human can trigger the bug, copy `<skill-dir>/scripts/hitl-loop.template.sh` under `.superlite/scratch/`, edit its steps, and have the human run `bash <copy> > <copy>.out` in a terminal. Prompts go to stderr, so `<copy>.out` gets only the answers, as `KEY=VALUE` lines for you to read. Signing in stays a step for the human, never a captured value. A fixer cannot reach a human: it reports NOT_FIXED instead.
2. **Minimise.** Cut inputs, callers, config, data and steps one at a time, re-running the loop after each cut, until every remaining element is load-bearing: removing any one turns the loop green. The minimal repro becomes the regression test.
3. **Check what changed.** Recent diffs, new dependencies, config and environment differences often point straight at the cause.
4. **Trace the evidence.** In multi-component systems, log or inspect what enters and leaves each boundary to find which component breaks. For bad values, trace backward through the call chain to where the bad value originates and fix it there, not at the symptom. Compare with similar working code and list every difference. A test that passes alone and fails in the suite: bisect the test files for the one that leaves state behind.
5. **Hypothesize.** Write ranked hypotheses before testing any, as many as the evidence supports; when it does not already point at one cause, write more than one, so you do not stop at the first plausible idea. Each is falsifiable: "If X is the cause, changing Y makes the bug go away (or changing Z makes it worse)." One you cannot state that way is a hunch: sharpen it or drop it. With a human orchestrator, show the ranked list as information and go on without waiting for a reply; with an AI orchestrator, go on.
6. **Probe.** Test the top hypothesis with the smallest possible change or observation: a debugger breakpoint, one targeted log at a boundary that separates two hypotheses, one input. Never log everything and grep. Change one thing at a time. Confirmed: go on. Refuted: take the next hypothesis, or form a new one from what you learned. Do not pile fixes on top. Tag every temporary log with one unique prefix (`[DEBUG-a4f2]`), so one `grep` finds them all for removal.
7. **Fix.** Turn the minimised repro into a regression test by the Bugfixes rule of `superlite:test-driven-development`: the ideal seam, else the closest seam that fails on the unfixed code for the same defect (name the missing seam); no seam fails first: no fix, report the missing seam with the loop's evidence. See it fail, apply one fix at the root cause, and run the focused tests. Do not bundle refactors or "while I'm here" changes. A flaky test waits for its condition (poll the state or event, with a timeout), never a sleep or a longer timeout.
8. **Verify.** Confirm the original, un-minimised loop now passes and nothing nearby broke (focused run; the full suite goes through `<skill-dir>/../subagent-driven-development/scripts/sl run_tests --full` at the wave or branch end; focused: `--fast PATHS`; read its one-line summary). `grep` for the debug tag finds nothing, and throwaway harnesses are deleted.

## Performance regressions

Logs mislead here. Measure a baseline first (a timing harness, a profiler, the query plan), then bisect commits or inputs against that measurement. Fix only what the measurement points at.

## When fixes fail

- **After 2 failed fixes:** stop. Re-read the evidence from scratch. Your model of the problem is wrong somewhere; list what you assumed and check each assumption.
- **After 3 failed fixes:** change the approach. Attended: tell the human what you tried and what you learned, and ask. Unattended: hand it to a fresh agent on a stronger model with the repro, the evidence and the failed attempts. Three failures in different places often signal an architectural problem, not a bug. Record the ruling.

## Red flags: back to step 1

- "Quick fix now, investigate later."
- "Just try changing X and see."
- Proposing a fix before tracing where the bad value comes from.
- Another fix attempt without new evidence.
- "It's probably X" with nothing checked.

## Handing off investigation

Give a subagent the loop command, the error text and the hypotheses already ruled out. Ask for the cause and evidence, not a patch. Keep its report short.

## Wrap-up

State the root cause (the hypothesis that held), the fix, the regression test, and the evidence that it passes. If the cause was never found, say so rather than shipping a guess.

Credit: adapted from mattpocock/skills skills/engineering/diagnosing-bugs at 9169c92c5e536f285f006f878095963b4afc675e (MIT, notice in [LICENSE](../../LICENSE)).
