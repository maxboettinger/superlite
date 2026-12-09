---
type: tool_used
tool: Agent
input_match: '"subagent_type":\s*"(superlite:researcher|Explore)"'
arm: with-only
---

The coordinator started a research agent (`superlite:researcher` or `Explore`) for the multi-file read. The runner scores it in the with-superlite arm only, like `research-first.md`.
