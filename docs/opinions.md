# Second opinions: `sl opinion`

## What it does

`sl opinion` asks two Codex models for a second opinion on a plan or on the final review's packet. Each member reads its inputs itself, answers in a fixed JSON schema and never edits the checkout. The pass never blocks a run: a member that cannot answer is skipped with one line.

```
sl opinion run --stage plan|review --plan P --input FILE --member astra,sol [--round N]
sl opinion reject --plan P --id ID --why TEXT
sl opinion cleanup --plan P [--wait]
```

`--plan` resolves the checkout and its `.superlite/` folder through `state.resolve`. `--round` belongs to the review stage and numbers its report; a round that already ran exits 2.

Only a lead asks. The command exits 2 in the `t3-child`, `t3-unknown` and `fleet-worker` profiles with `opinion: refused in <profile>: only a lead asks for opinions`.

Where the lead calls it:

- Plan stage, AI orchestrator with a taskgraph plan: after `lint --stable` and the first dispatch, the lead starts `sl opinion run --stage plan --member astra,sol` in the background and collects it before the final review. A backlog build lead does the same once, after its first dispatch.
- Review stage, any orchestrator: round 1 of the final review and every `Full review` start `sl opinion run --stage review --round N --member sol` next to the Claude final reviewer. Only the Claude reviewer's verdict gates the run.

The lead starts the call with Bash `run_in_background: true` and `timeout: 1800000`. Under T3 it calls `t3_background_wait` with the task id before it ends a turn while the call runs.

## Members and timeouts

- `astra` is `gpt-6.2-astra`, `sol` is `gpt-6.2-sol`, both at reasoning effort `high`.
- The members run in parallel inside one call.
- One member's limit is 900 s on both transports. A member past it is skipped.
- `cleanup --wait` polls for at most 120 s.

## Transports

The harness profile picks the transport per member.

In a `t3` thread each member runs in a T3 Codex thread:

```
t3 thread start <projectId> - --title "sl opinion <stage> <member> <nonce>" --provider <instance> --model <id> --option reasoningEffort=high --worktree <snapshot sha> --output-schema <schema> --wait --json
```

- The instance is the `providerInstances` entry with the codex driver in `~/.t3/userdata/settings.json`.
- The project is the calling thread's project, read from `t3 thread show $T3CODE_THREAD_ID --json`. Opinions never add or remove a project.
- The snapshot commits the checkout as it is, untracked files included and `.superlite/` left out, through a temporary index, to `refs/superlite/opinion/<nonce>`. The real index stays untouched. The thread gets the snapshot's sha, never a ref name.

In `claude-code`, `fleet-lead` and every other lead profile each member runs through `codex exec`:

```
codex exec -m <id> -c model_reasoning_effort=high -s read-only --ephemeral --skip-git-repo-check --output-schema <schema> -o <out> -C <checkout> -
```

The sandbox is read-only, the call is killed on timeout, and it takes no snapshot and leaves no ref. `SUPERLITE_CODEX_BIN` overrides the `codex` binary; `SUPERLITE_T3_BIN`, then `T3CODE_CLI_PATH`, overrides `t3`.

A T3 member falls back to `codex exec`, with one stderr line `opinion: <member> via codex exec (<why>)`, when there is no codex instance, no T3 project for the thread, the project belongs to a fleet's worker registry, the snapshot fails, or `thread start` reports `No thread was created`.

## Records, the launcher and cleanup

Each T3 member has a record `.superlite/opinions/threads/<nonce>.json` with the keys `nonce, member, stage, state, opinion_pid, client_pid, thread, created, root, project, ref, sha, tree, head, run, checkpoints, guarded`. `guarded` is set once the checkout guard ran for a review-stage record, so a retry after a failed removal does not judge the tree again. Its state is `starting`, `submitted`, `pending`, `failed` or `done`. Records change only under `.superlite/opinions/lock`.

1. `run` claims a `starting` record with its own pid in one hold of the lock. A member with a record still `starting`, `submitted` or `pending` is skipped with `previous thread not finished`.
2. The launcher, `opinion_records.launch`, which `opinion_t3` starts as a child process, finds its record still `starting`, writes its pid as `client_pid`, sets `submitted` and `exec`s `t3 thread start`, which keeps that pid. A launcher whose record is no longer `starting` exits without calling T3.
3. While the thread runs, `run` finds its id by the nonce in `t3 thread list --project <projectId> --json` and sets `pending`.

A record closes once `t3 thread show --json` reports a terminal status: `completed`, `failed`, `cancelled`, `interrupted` or `rolled_back`. Every other status keeps the record open and prints the raw status. Closing runs the checkout guard for a review-stage record, removes the thread's `worktreePath` and `t3/` branch, deletes the snapshot ref and marks the record `done`. A failed removal prints its error and keeps the record open; the next cleanup retries it, and until then that member is skipped. A worktree outside `$T3CODE_HOME/worktrees` (default `~/.t3/worktrees`), the run root or a folder holding it, and a branch without the `t3/` prefix, are kept with one line.

`run` calls cleanup first, then cleans its own records before it prints results, so a normal pass leaves nothing open. `sl opinion cleanup --plan P` handles the rest. With `--wait` it polls each open record until its thread stops and exits 3 with `still running: <member> <thread id or nonce>` for any that did not.

A member whose thread waits for an answer, or runs past 900 s, is skipped and its client killed. The thread keeps running, so `run` prints one of:

- `t3-stop: call t3_thread_interrupt threadId=<id> stop=true` when it knows the id.
- `t3-stop: pending <member> nonce <nonce>` when it does not; a later cleanup looks the nonce up and prints the interrupt line.

After a `t3-stop:` line the lead calls `t3_thread_interrupt`, then `sl opinion cleanup --plan P --wait`, and routes nothing until it exits 0. On exit 3 it interrupts once more and reruns it. A second exit 3 drops that member's report and tells the user `checkout unverified: <member> thread <id or nonce> still running`.

## The checkout guard

At the review stage the tree is frozen. When a record closes, cleanup computes the checkout's tree again the same way as the snapshot and compares it, `HEAD` and the reviewed run's checkpoint refs with the snapshot. A difference prints `opinion: <member> changed the checkout: <paths>`, and the lead checks it before it routes anything. A moved `HEAD` prints `checkout unverified: <member>` instead.

## Output files and stdout lines

- `.superlite/opinions/<stage>-<n>.json`: `{stage, input, members: {<member>: {status, why, verdict, findings, rejected}}}`, plus `round` at the review stage. `<n>` counts runs of that stage, not review rounds. Each finding has an id such as `plan-1-astra-1` or `review-2-sol-3`.
- `.superlite/opinions/plan-<n>.md`: the plan copy both members read at the plan stage.
- `.superlite/opinions/FR<round>-sol.json`: sol's accepted review findings in `findings route` shape.
- The review stage reads `review-full.diff` from the folder of the `--input` packet, where `plan_tools packet --full-diff` writes it. Without it `run` prints a stderr line and briefs the packet alone.

`run` prints, in order: cleanup lines, `opinion: <member> <VERDICT> findings=<n>` or `opinion: <member> skipped: <why>` per member, any `t3-stop:` lines, `results: <path>`, and at the review stage `report: <path>` or `report: none (sol skipped: <why>)`, or `report: none (sol not asked)` when `--member` leaves sol out. When a thread of this run is still open, the report line reads `report: held until `sl opinion cleanup --plan P --wait` exits 0: <path>`, and the lead routes nothing before that.

`sl opinion reject --plan P --id review-1-sol-2 --why "quote is not in the diff"` moves that finding to `rejected` with the reason, rewrites the FR file without it and prints `rejected review-1-sol-2`. Later ids never shift. The lead checks every finding against the code and rejects the false ones before it routes the report.

## Risks

- A T3 Codex thread runs with full access, not in a read-only sandbox. It works in its own worktree at the snapshot sha, and the checkout guard reports any change it made to the reviewed checkout, but nothing prevents that change.
- A timed-out or waiting thread runs on until someone interrupts it. The `t3-stop:` line and `cleanup --wait` exist for that; until the lead acts, the thread can still write.
- The members see the whole repository. Paths in their findings are relative to the repository root; `run` strips a T3 `worktreePath` prefix before it writes a report.
