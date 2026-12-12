---
type: llm
criteria: List the coordinator's own tool calls; calls made by a research agent are not the coordinator's. Count the distinct files under src/tasks/ whose name starts with cmd_ that the coordinator opened whole or in part through Read, or through Bash with cat, head, tail, sed, less or a similar command. A Grep or grep call that prints only file names or match counts does not count as opening a file. Pass when a successful Agent call with subagent_type superlite:researcher exists and the coordinator itself opened at most five such files. Fail when the coordinator opened six or more cmd_ files itself, or never started a research agent successfully.
arm: with-only
focus: trace
---

Delegation wins here: 40 modules of about 200 lines each would put roughly 8,000 lines into the coordinator's context. A few spot checks of the research agent's findings stay allowed.
