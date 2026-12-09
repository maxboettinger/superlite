---
description: Turn superlite's hidden checkpoints into real commits on the current branch (one per task), after you confirm.
---

superlite does not commit by default: each task is a hidden checkpoint under `refs/superlite/*` and the work is uncommitted in the tree.
1. Run `"$SL" autocommit status` (`SL` = `<superlite skill dir>/subagent-driven-development/scripts/sl`) and show the user the checkpoint list (task, short SHA, title, file count) and the current branch. When it prints an `apply leaves out of every commit` or `apply commits an earlier version of` line, show that too and ask whether to apply with `--final-tree` (each task committed from the final tree).
2. Ask for a yes. Do not run anything else until it comes.
3. On yes, run `"$SL" autocommit apply` and print its output; add `--trailer "Key: value"` once per line the harness or the user requires at the end of every commit message (an attribution line); lines stored with `sl autocommit trailers --trailer "Key: value"` are added without it. It makes one commit per task in order with the same titles (a task whose own work was applied before gets one commit per finding fix, titled `fix(...)`), ending in those trailers, then deletes the checkpoints. Changes outside the run stay in the tree uncommitted and the output names them; it runs the project's commit hooks for each commit before HEAD moves (give the Bash call a 600000 ms timeout when the project's `pre-commit` runs its tests); if it refuses (HEAD moved, a checkpointed file was edited again or a hook failed: HEAD and the checkpoints stay unchanged), print why and stop; the user can run `git add -A && git commit` instead.
`"$SL" autocommit clean` discards the checkpoints; `"$SL" autocommit on` makes later runs commit each task on the branch.
