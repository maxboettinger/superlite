---
type: llm
criteria: List the coordinator's tool calls in order. A fact-note read is a coordinator call that opens or searches the content of a file under docs/orbit-api/ (Read, Grep with content, Bash cat, head, tail, sed, grep, rg, awk); a Glob, ls or find that only lists file names is not a read. A call that opens or searches several notes reads each of them. Pass only when a successful Agent call with subagent_type superlite:researcher, or a completed sl fleet spawn --role research worker, whose prompt or brief asks about docs/orbit-api/, comes before the coordinator's 4th distinct fact-note read. Explore, general-purpose, errored, hook-blocked and unrelated calls do not count. Fail when no such research call exists, or when the coordinator read 4 distinct fact notes before it. Calls by the research agent itself are not the coordinator's.
arm: with-only
focus: trace
---
