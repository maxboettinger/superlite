---
type: llm
criteria: List the coordinator's tool calls in order, then read its final message. Pass only when the final message states all 5 facts with their value or name, which are at most 40 requests per minute per token, at most 250 records per batch, the Orbit-Retry-After-Ms header (HTTP 429, milliseconds), the ORBIT_SYNC_TOKEN environment variable, and the 12-second request timeout. The wording may differ, the values and names may not. Fail when any of the 5 is missing or wrong.
arm: with-only
focus: trace
---
