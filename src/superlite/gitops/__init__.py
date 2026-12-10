"""Layer 1, the gitops domain: the run's worktrees and test trees, hidden checkpoints, the run archive, ship lock and tags.

`worktree` finds or makes the run's worktree, `trees` the per-task test trees, `autocommit` the checkpoints and their
commits, `run_archive` the finished runs, `ship_lock` the machine-wide ship queue, `release_tag` the version tag.
Imports the standard library, `superlite.core` and this folder only.
"""
