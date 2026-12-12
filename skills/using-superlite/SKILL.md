---
name: using-superlite
description: Use when starting
---

No mode, non-trivial build: `/superlite:start` before any tool.
Bounded, inline too; a session turning into one: before its first edit.

Trivial: do it (human mode: after an approved review plan). A new app is never trivial. Bounded (existing flow): chat design, build. Architectural: one AskUserQuestion (≤4), one design+plan.

Orchestrator: human (approves plan first) or AI; "decide yourself", away, headless, no AskUserQuestion: AI (a Ruling), `brainstorming`, no menu. `sl orchestrator set human|ai`.

Skills (`superlite:`): build `brainstorming`, plan `writing-plans`, bug `systematic-debugging`, TDD `test-driven-development`, done `verification-before-completion`, finish `finishing-a-development-branch`.

2+ tasks: `subagent-driven-development`, inline only if small (one task, few files; say so). Non-trivial, inline too: fresh `superlite:final-reviewer` last. Fleet: `sl fleet on` before the first dispatch; every role is a fleet worker; inline starts no implementer.

`<skill-dir>/../subagent-driven-development/scripts/sl <tool>`, never `python`.

Coordinator: sweeps (2+ Greps too), noisy reads: `superlite:researcher`, not `general-purpose` (fleet `--role research`); few known files: read yourself; cite file:line or URL+section.

Superlite broke/unclear? `sl feedback add --kind bug|slow|unclear|repeat|idea "<what, where, expected>"`; don't fix mid-task.
Other harness: `references/<harness>-tools.md`, `agents/*.md`.
