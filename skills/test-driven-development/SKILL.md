---
name: test-driven-development
description: Use when implementing any feature or bugfix, before writing implementation code
---

# Test-Driven Development

Write the test first. Watch it fail. Write the minimum code to pass. No production code without a failing test that demands it.

If you wrote code before the test, write the test now and prove it fails without that code (undo the change or run the test against the parent commit), then restore the code.

## Seams

A seam is the public interface where a test observes behavior without reaching inside. Test only at seams. The seams under test come from the approved plan or spec (a task's Produces and Test code); never ask for them. Without a plan, test at the public interface of the code you change.

## Cycle

Work in vertical slices: one test, then the code that passes it, then the next test. Each test is a tracer bullet through the real code path, and the next one builds on what it showed. Tests the plan already spells out go in the same way, one per cycle.

1. **Red.** Write one small test for one behavior: a clear name, real code (mocks only when unavoidable), exact expected values. Run only that test. Confirm it fails for the right reason (the feature is missing, not a typo or import error). A test that passes immediately proves nothing: fix the test. Exception: a regression guard for behavior that already works passes at once by design; prove it once by breaking the code on purpose (or running it against the parent commit), see it fail, then restore the code.
2. **Green.** Write the simplest code that passes. No extra features, no refactoring of other code. Run the focused tests (the new test plus the tests in the same file or module). Confirm green and no new failures there. Confirm it passes for the intended reason: for a layout, size or numeric assertion, print the measured values once.
3. **Refactor.** Remove duplication, improve names, keep tests green. Skip if nothing needs it.
4. Repeat for the next behavior.

## Scope of runs

- Run only focused tests inside a task: the new test, then its file or module.
- Do not run the full suite inside a task. The wave's `<skill-dir>/../subagent-driven-development/scripts/sl run_tests --full` run covers it; inside a task use `--fast PATHS`. When working inline without waves, run `--full` once at the end and read its one-line summary.

## Bugfixes

Every fix to code a test runs gets a regression test that fails first: reproduce the bug as a failing test, see it fail, then fix. The test is the regression guard. Use `superlite:systematic-debugging` to find the root cause before writing the fix.

- The ideal seam exercises the bug as it happens at the call site. When it is missing, put the test at the closest seam that fails on the unfixed code for the same defect, and name the missing seam for the orchestrator: an implementer reports DONE_WITH_CONCERNS naming it, a fixer names it on its FIXED line before the `- red:` part.
- No seam fails first: make no fix. A fixer reports NOT_FIXED with the missing seam and the reproduction evidence from `superlite:systematic-debugging`; inline, report the same and stop. The plan then adds the seam or defers the fix.

## Good tests

- One behavior per test; "and" in the name means split it.
- Assert observable behavior, not implementation details.
- Name the production change that would make the test fail. None: the test proves nothing.
- Expected values come from the spec or are worked out by hand, never from the code under test. No change detectors (a constant's value, wording nobody depends on) and no assertions on source code text: run the code.
- No tautological tests: an expected value recomputed the way the code computes it passes by construction. `assert total([10, 5]) == sum([10, 5])` proves nothing; `assert total([10, 5]) == 15` does.
- Mock only at system boundaries: external APIs, time, randomness, and sometimes the database or file system. Inside your own code use the real thing; a fake for a producer your task consumes from another task is the one exception. Pass a boundary in as a dependency, and give each external operation its own function (`get_user`, `create_order`, not one generic `fetch`), so each mock returns one shape.
- A mock mirrors the real thing's full structure; never assert what the mock itself does, and add no test-only methods to production code.
- Cover the contract's edge cases: empty input, errors, boundaries.
- A test that spawns git in a temporary repository removes `GIT_DIR`, `GIT_INDEX_FILE` and `GIT_WORK_TREE` from the child's environment: git exports them to its hooks, so a test run from a hook (a pre-commit suite run) that keeps them acts on the real repository.
- UI work: besides the component in isolation, one check of it in its real container with the real data state (loaded, not the loading placeholder), named as the evidence.

## Exceptions

Throwaway prototypes, generated code and pure configuration need no test-first. If unsure whether it applies, it does.

## Red flags: stop and restart from the test

- Code written before the test.
- The test passed on its first run, and it is not a regression guard you saw fail on purpose.
- "I'll add tests after", "too simple to test", "just this once".
- Several behaviors implemented before any test ran.
- All tests written first, then all the code (horizontal slicing): those tests check an imagined shape, not the behavior the code ends up with.

## Done checklist

- Every new function or behavior has a test that you saw fail first.
- Each failed for the expected reason, and the minimal code made it pass.
- Focused tests are green, output clean.
- Edge cases and errors covered.
- For each realistic break (wrong constant, missing side effect, empty return, missing validation) at least one test fails.
- Regression guards were seen failing once against deliberately broken code.
- UI work: one check ran in the real container with the real data state.

Cannot check every box: say which and why. Then see `superlite:verification-before-completion`.

Credit: adapted from mattpocock/skills skills/engineering/tdd at 9169c92c5e536f285f006f878095963b4afc675e (MIT, notice in [LICENSE](../../LICENSE)).
