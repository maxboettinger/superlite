"""The run's small JSON and Markdown stores, one module per donor (W2.0).

backlog (backlog_state), fleet (fleet_state, fleet_io), ledger (commit_task), incidents (incident), archive (run_archive).
One module each, because backlog_state and fleet_state both name `path`, `default` and `load`. L0: stdlib and
superlite.core only; each donor re-exports its names.
"""
