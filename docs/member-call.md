# Member calls: `sl member_call`

## What it does

`sl member_call` runs one Codex member in a T3 thread for a caller outside `sl opinion`, such as council. It uses the same lifecycle as `sl opinion`: claim a record, snapshot the checkout, start the `member-call` T3 workflow, poll, close. `sl opinion` calls the same module (`member_call.start` and `member_call.close`) on its own space.

The caller owns a space. A space has three values:

- `--state-dir D`: the folder that holds the records (`D/threads/<nonce>.json`) and the lock (`D/lock`).
- `--ref-prefix P`: the snapshot ref prefix. It starts with `refs/`, ends with `/` and holds no `..`. A bad prefix exits 2 with `member_call: <why>`.
- `--caller C`: the text every T3 run title starts with.

A caller owns its ref prefix alone: no other caller may use the same prefix, because close deletes every ref below the records' own nonces in it. `read` and `settle` take only nonces `start` generated; any other text is refused. The CLI refuses fleet workers and nested T3 threads (`t3-child`, `t3-unknown`, `fleet-worker` profiles): only a lead calls it.

Space values:

| Caller | state dir | ref prefix | caller |
| --- | --- | --- | --- |
| `sl opinion` | `<project>/.superlite/opinions` | `refs/superlite/opinion/` | `sl opinion` |
| council | the council's own folder | `refs/council/` | `council` |

Every subcommand takes the three space flags and accepts `--json`. Every answer is JSON on stdout.

## Subcommands

```
sl member_call start  SPACE --member M --model X --root R --brief-file F --schema-file S [--stage S] [--timeout N]
sl member_call read   SPACE --nonce N
sl member_call close  SPACE [--nonce N] [--wait]
sl member_call settle SPACE --nonce N
```

`SPACE` stands for `--state-dir D --ref-prefix P --caller C [--json]`. `--timeout` is in seconds, default 900.

### start

Prints one object and exits 0:

```json
{"status": "ok", "output": {"verdict": "APPROVE"}, "why": "", "thread": "t-1", "worktree": "/x/.t3/worktrees/t3-ab12", "lines": [], "nonce": "ab12"}
```

- `status` is `ok`, `skipped` or `fallback`.
- `skipped` means the member has an open record (`why` is `previous thread not finished`, `nonce` is null) or its run was paused or timed out. Nothing else is done.
- `fallback` means no T3 run was possible: no codex instance, no git checkout for `--root`, a failed snapshot, T3 refused the start, or the brief is too large for `t3 workflow start --input` (`E2BIG`, over 128 KiB on Linux). The caller runs the member another way.
- `lines` are lines the caller must show.

### read

Prints the record, for example `{"nonce": "ab12", "member": "astra", "state": "pending", "thread": "t-1", "ref": "refs/council/ab12"}`, and exits 0. An unknown nonce prints `null` and exits 1. `state` is `starting`, `submitted`, `pending`, `failed` or `done`.

### close

Cleans up one record (`--nonce`) or every open record of the space. `--wait` polls every 2 s for at most 120 s. Prints `{"rc": 0, "lines": [...]}` and exits with `rc`:

- 0: every record handled closed, or stays open without error. A running call prints `opinion: <member> run <id> is running` and its record stays open.
- 3: with `--wait`, a record was still open at the limit.

`close` also cancels a call whose starter process died. The pass that closes a record deletes its snapshot ref and removes the thread's checkout, then adds the settle line.

### settle

Prints the settle line of a `done` record that has a thread as a JSON list, else `[]`. Exit 0.

## Lines the caller gets

Two line kinds are for the coordinator model, not for the caller's code. The caller prints them and the coordinator acts on them:

- `t3-settle: call t3_thread_organize action=settle threadId=<id>` once the thread ended and the record closed.
- `t3-stop: call t3_thread_interrupt threadId=<id> stop=true` when a run could not be cancelled, or `t3-stop: pending <member> nonce <nonce>` when a start may still be in flight.

Other lines (`opinion: ...`) are for people.

## What council has that this interface lacks

- A partial `paths` snapshot: member_call snapshots the whole checkout.
- A start on the caller's commit with `keep_ref`: member_call starts on its own snapshot commit and always drops the ref on close.
- Cleanup per member: `close` works per nonce or per space.
- A stop line said once: the caller must deduplicate `t3-stop:` lines across calls.
