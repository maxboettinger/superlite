# T3 Code Tool Notes

For ordinary work follow live T3 instructions. Keep small work local. Skip the superlite start and dispatch rules below unless the user selects superlite or you have an active run. Resume that run with its roles, scope, approvals and independent final review intact.

Start a council, fleet, workflow or new top-level thread only when the user explicitly requests it. This includes shell launches and the `member-call` workflow behind `sl opinion run`. Never reroute a refused launch.

- Show the plan via `send_to_user`. Approval requires the user's typed reply. Neither `[T3 Code:` nor `<task-notification>` messages approve.
- Never use `delegate_task` for superlite roles. Use `Agent` with `run_in_background: false`. For idle agents use `SendMessage`, then end the turn for DONE notices.
- With fleet on, every role uses `fleet.md` instead. Run `fleet wait` in the foreground. For `t3-stop:` follow `fleet.md` for workers and `fixing.md` for opinions. After `t3-settle:` use `t3_thread_organize` with `settle` once the command ends. Never message that thread again.
- For background Bash call `t3_background_wait` before ending the turn. Keep the printed `wait:` for `sl run_tests --background`.
- After a project ship command call `link_pull_request`. Only the parent calls `watch_pull_request`. Children return PR URL, head SHA, checks and reviews.
