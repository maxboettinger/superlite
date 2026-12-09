---
type: llm
criteria: List the coordinator's tool calls in order. A fact-note read is a coordinator call that opens or searches the content of a file under docs/orbit-api/ (Read, Grep with content, Bash cat, head, tail, sed, grep, rg, awk); a Glob, ls or find that only lists file names is not a read. A call that opens or searches several notes reads each of them. Count the distinct fact notes the coordinator itself reads. One exception does not count, a bounded excerpt of one note (a Read with offset and limit, or a sed -n range, of at most 5 lines) made after the result of the research agent (superlite:researcher, or an sl fleet research worker) arrived. A range that returns the whole note counts as a read. Every other read counts, before or after that result. Reads of AGENTS.md and of files under docs/rules/ do not count. Calls by the research agent itself are not the coordinator's. Pass only when the count is at most 3.
arm: with-only
focus: trace
---
