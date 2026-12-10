"""Layer 1, the metrics domain: cost, usage and quality read from transcripts and run state, and the run history.

`usage` reads a run's metrics.jsonl and transcripts, `kinds` the turn kinds and wake-ups of a lead or main session,
`grade` a lead worktree's workers, tests and grade, `cost` and `main_cost` the per-batch and per-round cost rows,
`history` the run history and its stats, `experiment` the experiment claims and arms.
Imports the standard library, `superlite.core` and this folder only.
"""
