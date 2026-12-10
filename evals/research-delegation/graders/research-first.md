---
type: llm
criteria: List the coordinator's tool calls in order. Count as inspection every coordinator call through Read, Grep, Glob or Bash that opens or searches content of a file under src/tasks/ that starts with cmd_ or is named cli.py (cat, head, sed, grep, rg and similar count the same as Read). Find the first successful Agent call whose subagent_type is superlite:researcher. An Explore call does not count, and an Agent call that errored or was blocked by a hook does not count. Pass only when such a successful Agent call exists and fewer than three distinct modules were inspected, through any of those tools, before it. Fail when the coordinator inspected three or more of those modules itself first, or never started a research agent successfully. Calls by the research agent itself are not the coordinator's.
arm: with-only
focus: trace
---

A research agent started successfully before the coordinator inspected a third src module, by any tool. A run that reads every module inline first, with Read, Grep or Bash, fails here, whatever Agent call comes after.
