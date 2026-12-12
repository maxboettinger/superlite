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

In [T3](../skills/using-superlite/references/t3-tools.md), the lead skips both passes unless the user explicitly requests the opinion workflow. The independent final reviewer remains mandatory.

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

In a `t3` thread each member is one run of the `member-call` T3 workflow, so a member gets no row in T3's sidebar:

```
t3 workflow start member-call --key <nonce> --input <json> --json
```

The input has the keys `project, baseRef, instance, model, options, title, brief, schema, caller, timeout`. `options` is `[{"id": "reasoningEffort", "value": "high"}]`, `title` is `sl opinion <stage> <member> <nonce>`, `baseRef` is the snapshot sha, `schema` is the text of the output schema, `caller` is `$T3CODE_THREAD_ID` or an empty string, and `timeout` is `15 minutes`. `run` then polls `t3 workflow show <runId> --json` every 3 s until the run is `completed`, `failed` or `cancelled`. A run that is `paused` counts as failed. A member past its limit and a paused run are stopped with `t3 workflow cancel <runId> --json`.

`member-call` comes from max-core `tools/t3-workflows/member-call.ts`, which chezmoi links into `~/.t3/workflows/`. It needs Settings, Labs, Workflows switched on in T3.

- The instance is the `providerInstances` entry with the codex driver in `~/.t3/userdata/settings.json`.
- The project is the folder of the reviewed repository's main checkout: the parent of `git rev-parse --path-format=absolute --git-common-dir`. That folder must be a T3 project, whatever project the calling thread belongs to. For an unregistered folder T3 pauses the run at once with `No project is registered at <folder>.`; `run` cancels it and the member falls back to `codex exec`. Opinions never add or remove a project.
- The snapshot commits the checkout as it is, untracked files included and `.superlite/` left out, through a temporary index, to `refs/superlite/opinion/<nonce>`. The real index stays untouched. The thread gets the snapshot's sha, never a ref name.

In `claude-code`, `fleet-lead` and every other lead profile each member runs through `codex exec`:

```
codex exec -m <id> -c model_reasoning_effort=high -s read-only --ephemeral --skip-git-repo-check --output-schema <schema> -o <out> -C <checkout> -
```

The sandbox is read-only, the call is killed on timeout, and it takes no snapshot and leaves no ref. `SUPERLITE_CODEX_BIN` overrides the `codex` binary; `SUPERLITE_T3_BIN`, then `T3CODE_CLI_PATH`, overrides `t3`.

A T3 member falls back to `codex exec`, with one stderr line `opinion: <member> via codex exec (<why>)`, when there is no codex instance, the repository has no git checkout, its main-checkout folder is not a T3 project, the snapshot fails, or T3 refuses the workflow start, for example with `No workflow named member-call is registered.`.

## Records and cleanup

Each T3 member has a record `.superlite/opinions/threads/<nonce>.json` with the keys `nonce, member, stage, state, opinion_pid, thread, created, root, project, ref, sha, tree, head, run, checkpoints, guarded, key, input, run_id`. `project` is the main-checkout folder. `guarded` is set once the checkout guard ran for a review-stage record, so a retry after a failed removal does not judge the tree again. `key` is the nonce, `input` is the exact start input and `run_id` is the workflow run. Its state is `starting`, `submitted`, `pending`, `failed` or `done`. Records change only under `.superlite/opinions/lock`.

1. `run` claims a `starting` record with its own pid in one hold of the lock. A member with a record still `starting`, `submitted` or `pending` is skipped with `previous thread not finished`.
2. Before it calls T3, `run` sets `submitted` and stores `key` and `input` in the same hold of the lock. There is no launcher process.
3. After `t3 workflow start` answers, `run` stores `run_id`, sets `pending` and records the step's thread id once `workflow show` reports it. A start that ends in `missing`, `timeout`, `signal` (the CLI was killed by a signal) or `parse` may have created the run, so `run` repeats it once with the same key and input and cleanup keeps the record; only an `exit` error, or `e2big` (the kernel refused the exec because the `--input` argument is over the OS limit, 128 KiB on Linux), means no run exists, and the member falls back to `codex exec`, which reads the brief on stdin. When the second start also ends in `timeout`, `signal` or `parse`, `run` skips the member and prints `t3-stop: pending <member> nonce <nonce>`, because its own process is still alive and cleanup would leave the `submitted` record alone; the lead then runs `sl opinion cleanup --plan P --wait`, whose separate process repeats the keyed start and cancels the run. After `missing` (no t3 binary) no line is printed.

A run record closes once `t3 workflow show --json` reports a terminal run status: `completed`, `failed` or `cancelled`. Cleanup handles it like this:

- A `submitted` record without `run_id` whose `opinion` process is dead repeats its stored start. The same key and input return the same run, and cleanup saves the id. A repeat that ends in `exit` or `e2big` closes the record as `failed` and deletes its snapshot ref; any other error keeps it open.
- A run that is not terminal and whose `opinion` process is alive stays open and prints `opinion: <member> run <id> is <status>`.
- A `paused` run, or a run whose `opinion` process is dead, is cancelled and the record stays open until the next pass sees the run end. A failed cancel prints a `t3-stop:` line.
- A terminal run closes the record the way a thread does below, from the step thread's `worktreePath` and `branch`. The record closes once the run is terminal and its step thread (when it has one) also reports a terminal status; until then it stays open and prints `opinion: <member> thread <id> is <status>`. A run without a thread only loses its snapshot ref.

An old thread record, one without `input`, closes the old way once `t3 thread show --json` reports a terminal status: `completed`, `failed`, `cancelled`, `interrupted` or `rolled_back`. Every other status keeps the record open and prints the raw status. Closing runs the checkout guard for a review-stage record, removes the thread's `worktreePath` and `t3/` branch, deletes the snapshot ref and marks the record `done`. A failed removal prints its error and keeps the record open; the next cleanup retries it, and until then that member is skipped. A worktree outside `$T3CODE_HOME/worktrees` (default `~/.t3/worktrees`), the run root or a folder holding it, and a branch without the `t3/` prefix, are kept with one line.

`run` calls cleanup first, then cleans its own records before it prints results, so a normal pass leaves nothing open. `sl opinion cleanup --plan P` handles the rest. With `--wait` it polls each open record until its thread stops and exits 3 with `still running: <member> <thread id or nonce>` for any that did not.

A member that runs past 900 s, or whose run is paused, is skipped and its run cancelled. Only when the cancel fails does the run keep going, and then `run` prints one of:

- `t3-stop: call t3_thread_interrupt threadId=<id> stop=true` when it knows the id.
- `t3-stop: pending <member> nonce <nonce>` when it does not; a later cleanup looks the nonce up and prints the interrupt line.
- `t3-settle: call t3_thread_organize action=settle threadId=<id>` once a member's thread is terminal and its record closed (#1565); the lead settles that thread after the command ends.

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
- A timed-out or paused run is cancelled by the caller itself with `t3 workflow cancel`. The lead acts only after a `t3-stop:` line, which `run` prints when that cancel fails; until the lead interrupts the thread, it can still write. `cleanup --wait` keeps a record open while the step thread of a finished run still reports a status that is not terminal.
- The members see the whole repository. Paths in their findings are relative to the repository root; `run` strips a T3 `worktreePath` prefix before it writes a report.
