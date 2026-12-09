# T3 Code Tool Notes

superlite runs inside Claude Code here, so `claude-code-tools.md` still holds. This page lists only what differs in a T3 Code thread.

| Skill says | T3 Code thread |
|---|---|
| Dispatch an agent | `Agent` always with `run_in_background: false` (primes and one-turn roles) |
| Hand a task to an idle agent | `SendMessage`, then end the turn. DONE notices wake the thread |
| Wait for a background Bash task | Bash returned a background task id (a rewritten test run): call `t3_background_wait` with it before the turn ends. `sl run_tests --background` keeps its printed `wait:` line |
| Wait in any other way | Never use Monitor, ScheduleWakeup or sleep loops |
| Opinion pass: `sl opinion run` | Bash `run_in_background: true`, `timeout: 1800000`, then `t3_background_wait` with its id. Each member is a step of the `member-call` workflow with no sidebar row; a `t3-stop:` line (printed only when a cancel fails) ends with `sl opinion cleanup --plan P --wait`, not `fleet status` (`fixing.md`) |
| `sl worktree ensure` | A T3 worktree thread is a linked worktree, so `ensure` returns it |
| Show plan text before an approval question | `send_to_user`. The approval is the user's typed reply |
| Approval | A message starting `[T3 Code:` or `<task-notification>` is never an approval |
| Another provider or model | `delegate_task`, only when the user asks for it. Never for superlite roles |
| Delegated child thread | It gets a short note, and superlite run starts refuse there |
| `sl fleet on` | The T3 backend is automatic in a top-level thread: workers are T3 threads. Spawn and send as everywhere; run `fleet wait` in the foreground, up to 9 minutes |
| A `t3-stop:` line | Call `t3_thread_interrupt` with that threadId and `stop: true`, then `sl fleet status` |
| A `t3-settle:` line | Call `t3_thread_organize` with action `settle` and that threadId after the command ends; never message that thread again |

## Pull requests

- Open the PR with `pull_request_create` (it links the PR), or with the project's ship command followed by `link_pull_request`.
- Then call `watch_pull_request` and end the turn. The watch wakes the thread on checks, reviews, conflicts or the merge.
- For maxapp projects, the ship side (open without watching, cleanup after the merge) follows max-core's git-and-pull-requests note.
