---
description: Add or change a feature in an existing codebase. Reads the code first, checks the seams.
argument-hint: "[the change you want]"
---

Superlite feature mode. Request: $ARGUMENTS

If the request is empty, ask for it in one line. Then:

- First, before you read code or ask anything, load `superlite:brainstorming`, even when the change looks trivial: it sizes the request. Its one question batch reads the orchestrator choice (`sl orchestrator status`) and asks only when none is set.
- Read before designing: find the files and tests the change touches; a broad sweep (many files, a search across a tree, a search over many files that needs a second pass, Grep included) or a noisy read goes to `superlite:researcher`, never `general-purpose` (fleet on: `sl fleet spawn --role research`), and you keep only its conclusions and file:line evidence; read a few known files yourself. Follow the project's own conventions and toolchain. Offer Graphify only if `sl graphify_gate` allows, and never install it without the user's yes.
- Then build with `superlite:subagent-driven-development`.
- Scope rules for this mode: change only what the request needs. Name the existing interfaces the new code must keep (FROZEN in the plan) and add seam checks between new and existing code. Existing tests must still pass.
