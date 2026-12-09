# CORE-9 context (shared by every research brief)

Jira CORE-9, reporter Max, status To Do. "Superlight" in the issue means this plugin, superlite.

## Summary

Measure superlite's core capabilities and fleet efficiency for regression tests and hill climbs.

Build a repeatable benchmark that shows whether a superlite change improves task success or reduces the resources needed for the same quality of output.

## Acceptance criteria

- AC1 Capabilities. Identify the plugin's core capabilities. Choose a representative task and explicit acceptance criteria for each. Record success, partial completion and failure by capability.
- AC2 Tokens. Instrument normal execution and fleet mode. Record input, output, cached and reasoning tokens when reported. Mark unavailable counts as unknown. Attribute delegation, replies and repeated context to individual runs. Distinguish tokens sent once from tokens processed repeatedly.
- AC3 Counts and resources. Count turns, spawned agents, nesting depth, retries and handoffs. Include descendants in root totals without double-counting. Measure elapsed time, CPU time and peak memory. Flag crashes, stalls and redundant tool calls.
- AC4 Coverage. Cover single-agent tasks and nested delegation. Include a task where a grandchild needs a constraint initially known only to the orchestrator.
- AC5 Baseline. Compare repeated runs against a versioned baseline. Report success rate alongside resource use. Include failed attempts in cost per successful task.
- AC6 Guard. Reject communication savings that worsen task success or output quality. Treat lower turn, agent and token counts as diagnostics rather than goals.
- AC7 Justification and overhead. Justify any proposed metric with a specific failure or improvement it would detect. Measure instrumentation overhead before enabling it by default.

## Standing constraints from the maintainer

- Experiments run offline on the same task and environment, never as A/B on live batches (issue #915).
- Evals and end-to-end layers spend quota. The benchmark must stay cheap enough to run often.
- Reuse before adding. The repository already has `bench/`, `evals/`, telemetry and cost scripts. Extend what exists where it fits.
- The plugin stays lean. Process is the cost superlite exists to remove.

## Report rules for every research worker

- Write the report to the file your brief's `Output:` line names. Markdown, at most 1,300 words.
- First section `## Conclusions`: at most 200 words, the facts a designer needs first.
- Every claim about this repository carries `file:line` evidence. Every claim from the web carries a URL and the source's date.
- A claim that something is absent names the search that showed it.
- Separate what a source measured from what it asserts.
- No design of your own beyond a short `## Recommendations for CORE-9` list, each item tied to one acceptance criterion (AC1 to AC7).
- Change nothing but your Output file.
