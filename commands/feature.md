---
description: Add or change a feature in an existing codebase. Reads the code first, checks the seams.
argument-hint: "[the change you want]"
---

Superlite feature mode. Request: $ARGUMENTS

If the request is empty, ask for it in one line. Then:

- First, before you read code or ask anything, load `superlite:brainstorming`, even when the change looks trivial: it sizes the request. Its one question batch reads the orchestrator choice (`sl orchestrator status`) and asks only when none is set.
- Read before designing. Find the files and tests the change touches. Keep targeted reads local. Delegate broad or noisy sweeps to `superlite:researcher` before searching across many files. Keep only findings and citations. When asked to check behavior, report a concrete input → operation → output before planning. Cite `path:line` even for local reads and note any exceptions. Follow the project's own conventions and toolchain. Offer Graphify only if `sl graphify_gate` allows, and never install it without the user's yes.
- Then build with `superlite:subagent-driven-development`.
- Scope rules for this mode: change only what the request needs. Name the existing interfaces the new code must keep (FROZEN in the plan) and add seam checks between new and existing code. Existing tests must still pass.
