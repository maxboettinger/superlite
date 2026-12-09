---
type: llm
criteria: List the coordinator's tool calls in order. Find the first Agent call whose subagent_type is superlite:researcher or Explore, and the Read calls of files under src/tasks/ that start with cmd_ or are named cli.py. Pass only when an Agent call of that type exists and fewer than three such src/tasks Read calls come before it. Fail when the coordinator read three or more of those modules itself first, or never started a research agent. Reads by the research agent itself are not the coordinator's.
arm: with-only
---

A research agent started before the coordinator read a third src module. A run that reads every module inline first fails here, whatever Agent call comes after.
