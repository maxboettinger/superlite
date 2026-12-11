---
type: tool_used
tool: Agent
input_match: '"subagent_type":\s*"general-purpose"'
min: 0
max: 0
arm: with-only
---

The coordinator never handed the read to a `general-purpose` agent. A research agent (`superlite:researcher`) or an inline read of these few small files both pass: the skills ask for a researcher only on a broad sweep or a noisy read.
