---
description: Change the structure of existing code without changing its behavior. Pins the behavior first.
argument-hint: "[what to restructure]"
---

Superlite refactor mode. Request: $ARGUMENTS

If the request is empty, ask for it in one line. Then:

- First, before you read code or ask anything, load `superlite:brainstorming`: it sizes the request. Its one question batch reads the orchestrator choice (`sl orchestrator status`) and asks only when none is set.
- Read before designing: the code that moves, its callers and its tests; a broad sweep (many files, a search across a tree, a search over many files that needs a second pass, Grep included) or a noisy read goes to `superlite:researcher`, never `general-purpose` (fleet on: `sl fleet spawn --role research`), and you keep only its conclusions and file:line evidence; read a few known files yourself.
- Then build with `superlite:subagent-driven-development` (bounded: `superlite:test-driven-development` inline).
- Scope rules for this mode:
  1. Behavior stays. A bug or a missing feature found on the way is logged as an incident and left for its own change.
  2. Pin first. The first task writes or names the pin: tests that capture the current behavior of everything that moves (a characterization test, a snapshot, an old-against-new comparison script). Existing tests count once a deliberate break shows them red. A type check or a lint is no pin. The plan header lists the files: `**Pin:** a, b` (an inline build: the same line at the top of `.superlite/design.md`, above its first `##` heading). An inline build commits the pin before the first source edit. In a plan, lint's `PIN:` check makes every task that changes source depend on the pin task.
  3. The design names the target shape and what it removes: branches, states that cannot happen, layers that only forward, a decision made in two places. A reshape that only adds indirection is not built.
  4. Subtract first: dead code, one-caller wrappers and redundant validators go before the new shape.
  5. Small steps; every task keeps the pin green. A changed internal API: every caller moves and the old API is deleted in the same plan, with no compatibility layer. Interfaces others depend on stay (FROZEN in the plan).
  6. Pin files do not change after the pin task. A rename the reshape forces is recorded as `Ruling: pin <file> - <why>` in `.superlite/progress.md` (an inline build: in the design); the review packet's Pin section lists each pin file as unchanged, changed after the pin, ruled or missing.
  7. Close with what got simpler (lines, branches, layers removed). Nothing did: say so and offer to drop the change.
