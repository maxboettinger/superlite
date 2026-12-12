# Fixing: routing, escalation, contract

The coordinator never edits source or tests and never runs raw `pytest`. Every fix goes to a fix-only agent.

| Tier | Agent | Use when |
|---|---|---|
| 1 | `superlite:fixer-sonnet` (sonnet, medium) | Cause known, including a fully specified change (exact `file:line`); fix confined to one module, plus a regression test. |
| 2 | `superlite:fixer-sonnet-high` (sonnet, high) | Cause known, but the fix spans modules or a seam, or a known probe class (deep recursion, huge input, protocol edge). |
| 3 | `superlite:fixer-opus` (opus, high) | Cause unknown and needs diagnosis, or a lower tier failed 2 rounds. |

Haiku never fixes: a fix keeps a decision. Haiku stays only as `implementer-haiku` on `Kind: mechanical` tasks.

**Fleet on:** final-review and package-review findings go through `"$SL" findings route --plan PLAN <report json>...`, which writes one brief per owning task and prints `fixer tier=T brief=P files=F task=Tn`; each line is a fresh fixer worker: `"$SL" fleet spawn --role fixer --tier T --plan PLAN`, then `"$SL" fleet send Wn --brief P --plan PLAN`. `findings route --send` does both for every line itself (fleet on only); never capture route's output to find a brief path: copy the printed `brief=` path. Escalation sends the same brief to `--tier` one up. A file the fix needs outside its findings goes in with `--also F` (the call writes one brief) or `--also Tn=F` (that task's brief): the brief lists it with its claim line, so the fixer's commit takes it; a ruling that lets a fixer touch another file goes this way, never as text. Every brief copies the standing note of `.superlite/briefs/lead.md` and, in a superlite worktree, names the worktree's `sl` for the tools it touches. It also copies the lead brief's sentences that end "copy this sentence into every worker brief." (`Builds:`, `Simulators:`; from `lead-build.md` when it exists). `--note FILE` appends FILE under `## Coordinator notes` to every brief the call writes (a notes file, never inline text), as `fleet spawn --note` does for review briefs.

A brief you write by hand goes to `.superlite/briefs/fix-<id>.md`, never `.superlite/fixes/`: that folder holds the fixers' notes, and a fixer rewrites its note there every round, so a brief in it is lost.

A file no task owns goes to the closest committed task that is not in progress; a `task=coordinator` line (every owner, or every committed task, in progress) is a brief whose fixer does not commit (`commit: held for the coordinator`): once those tasks are done, commit an owned file with its owner's `commit_task Tn` and an unowned one with `commit_task Tn --also F --ruling "final-review fix outside every Owns"` for a committed task.

A run without a plan (an inline build, `/superlite:debug`): `"$SL" findings route --plan .superlite <report json>...` routes every finding to one `task=coordinator` brief (`Task: none · run without a plan`); `--also F` adds a file to it. Its fixer does not commit (`commit: held for the coordinator`): commit its files yourself once the fix is in. A run folder that names a plan file keeps the task routing, and a plan with no tasks is still refused.

- **Escalation:** after 2 failed rounds at a tier, move up one. Log each failed round with `incident`. Never send the same brief to the same tier twice: change the context, the tier or the task size. A `NOT_FIXED` whose reason starts `missing seam:` is no failed round: log no incident and move no tier up, since a stronger model cannot add a seam the plan lacks (**Missing seam** below).
- **Missing seam:** a fixer reports `NOT_FIXED - <finding> - missing seam: <seam>; evidence: <reproduction>` when no seam fails first on the unfixed code (`superlite:test-driven-development`, Bugfixes). Route its report as any other: `findings route` prints `PLAN GAP <fp> <id> ...` on stderr for that finding and writes it no brief. It is a plan gap and a scope choice: a human orchestrator is asked, an AI orchestrator writes a `Ruling: [scope]` line. Add the seam: a plan task builds it (patch the plan, lint, dispatch, as for a FIX task; a run without a plan builds it as inline work); once it is committed, and before the next review round, write `.superlite/briefs/fix-<id>.md` (the `sl` path, `Tn`, the finding id, where the seam is now and "read `.superlite/fixes/<id>.md` first"; a run without a plan writes `task=coordinator` in place of `Tn` and `commit: held for the coordinator`) and send it at the tier that reported the gap. Defer the fix: `"$SL" findings dismiss <fp> --ruling "deferred: missing seam <seam>" --plan PLAN` with the `PLAN GAP` line's fp (a finding with no ledger row, such as a probe failure, gets the ruling alone), and the ruling names the seam and the reproduction in the closing message.
- **Not verifiable:** an item a report marks as not verifiable: check it yourself (run it or read it); a confirmed gap is a finding for a fixer.
- **Outside Owns:** a fixer touching a file outside its task's Owns runs `commit_task Tn --claim F --ruling "..."` first. A claim only records the ruling and prints `next: commit_task Tn`; that later `commit_task Tn` commits F with the task. To commit F with Tn now: `commit_task Tn --also F --ruling "..."`.
- **Owner reuse** (fleet off only): if the task's own implementer is idle, within reuse limits (`max_tasks` of `config/routing.json`, <=40k context for fix work, <=50 min idle) and its model matches the tier, send it a fix-only brief instead of a fresh fixer. Over 40k context, start a fresh fixer instead.

Safe edits (agents/fixer-*.md, agents/package-reviewer.md): exact-match `Edit` only with no routine read-back (only an ambiguous, multi-site or stale edit is read back), a `grep` with zero matches proves a wording fix, waits by completion notice or PID (never a self-matching `pgrep -f`), experiments in a mutation tree (`sl mutate start`), never `git checkout --` in the shared tree; each fix brief's `Reviewed version:` line names the checkpoint of the reviewed files.

**After the run:** after `sl finish`, a fix in a fresh worktree runs `"$SL" fleet spawn --role fixer --tier T --brief <abs brief> --wait --plan <worktree>/.superlite` (fleet on: the session's fleet follows there; fleet off: the fixer Agent as usual); the fixer commits with a plain git commit, no commit_task.

**Later final-review round:** a reviewed tree with uncommitted changes keeps the `--previous` flow, since `--since` then shows those changes again.

## Opinion pass

In T3, skip this pass unless the user explicitly requests the opinion workflow. The fresh final reviewer remains required.

Round 1 of the final review and every `Full review` also ask sol, with a human or an AI orchestrator. Build that round's packet with `--full-diff` (it writes `.superlite/review-full.diff`; targeted rounds leave it off). Then start, together with the Claude final reviewer, `sl opinion run --stage review --plan $PLAN --round N --input <abs>/.superlite/review-packet.md --member sol` (a run without a plan: `--plan .superlite`) as a Bash call with `run_in_background: true` and `timeout: 1800000`. Under T3, call `t3_background_wait` with its id before you end any turn while it runs. The pass never blocks a run.

- It prints `opinion: sol <verdict> findings=N` or `opinion: sol skipped: <why>`, `results: <path>` (the finding ids, such as `review-1-sol-2`) and `report: <path>` or `report: none (<why>)`.
- Check each sol finding against the code (research rule: `## Coordinator batching` in `SKILL.md`); reject a false one with `sl opinion reject --plan $PLAN --id ID --why TEXT`, which rewrites the report.
- Route the sol report with the reviewer's. Fleet on: both go to `findings route`, whose quote screen drops what is not in the file. Fleet off: the accepted lines go to the fixers with the reviewer's lines. `report: none`: route the reviewer's report alone.
- The all-unverified rule below (a fresh final reviewer) applies to the Claude reviewer's report only; an all-unverified sol report is dropped. Only the Claude reviewer's verdict gates the run.
- `opinion: sol changed the checkout: <paths>`: check those paths before you route anything. `checkout unverified: <member>`: tell the user.
- A `t3-stop:` line: call `t3_thread_interrupt` with its threadId and `stop: true`, then `sl opinion cleanup --wait --plan $PLAN` (it polls for up to 120 s: give the Bash call `timeout: 300000`). A `t3-stop: pending <member> nonce <nonce>` line has no id yet: run the cleanup, which prints the interrupt line once it finds the thread. Route nothing and unfreeze nothing until it exits 0.
- That cleanup exits 3 (`still running:`): interrupt once more and rerun it. A second exit 3: drop that member's report, route the Claude reviewer's report alone and tell the user `checkout unverified: <member> thread <id or nonce> still running`; a later `run` or `cleanup` closes the record.

## Fix notes: compaction in a file

Subagents can't compact themselves, so the working state of a fix lives in `.superlite/fixes/<id>.md`, not in a long session. Give each finding an id in the brief (`F-<Tn>-<n>`). Every fixer round ends by rewriting that note, cumulatively, in at most 1,500 chars:

```
# F-T4-2 · tier 1 · round 1 · NOT_FIXED
Goal: <the finding and what done looks like, one line>
Where: <file:line-range for each relevant span>
Changed: <file:lines - what - why>, or "nothing kept"
Tried and failed: <attempt - failure - reason>, newest first
Evidence: <failing test or probe id - one-line error>
Next: <best next hypothesis, and which spans to read first>
```

- **A later round never resumes the old session.** Start a fresh agent (round 2 at the same tier, or the next tier on escalation) whose brief is only `$SL`, `Tn`, the finding id and "read `.superlite/fixes/<id>.md` first". Paste no transcript or report into it.
- This keeps each round's context to the note plus the spans it names, roughly 10-20k instead of a reused 60-100k session. Escalation needs it anyway, since a different model shares no cache.
- `.superlite/` is never committed. Notes still marked NOT_FIXED after the last tier become a `Ruling:` and go in the closing message. When a later task depends on the unfixed behaviour, the ruling names the smallest change that unblocks it and goes into that task's message. A missing-seam NOT_FIXED skips the later tiers: **Missing seam** rules it at once.
- **Package reviewers** still fix what they find, but must close every finding, including ones sent later, and report a closed list.
- **Final reviewer** only reports findings. They go to fixers, routed by tier and split by file.
- **Unverified findings:** an `UNVERIFIED` line (stderr of `findings route`) is no finding and goes to no fixer; a review whose findings are all unverified is no review: start a fresh final reviewer.
- **Later rounds:** right before each later packet, after every `findings route` and `findings dismiss`, write `"$SL" findings rounds --plan PLAN --out FILE` and pass FILE as the packet's `--previous` and the head the earlier packet printed as `reviewed head:` as `--since <reviewed head>`; a packet built from an older file warns (#1443).
- **Repeats:** a finding that is a `repeat of` an earlier routed one arrives one tier up and counts as a failed round. A repeat of a `PLAN GAP` finding keeps its tier and is no failed round.
- **No defect:** a finding ruled no defect is closed with `"$SL" findings dismiss <fp> --ruling "<why>" --plan PLAN`.
- **Probe failures:** a failure ruled no defect: `"$SL" probe_run --dismiss ID --plan PLAN` (ID: generated test name, group id or probe id); it deletes the generated test and closes its incident, and later runs list it under `results["dismissed"]`. `lint` prints `ADAPTER:` when it rebuilt the probe adapter and `RUN:` when you must (`plan_tools adapter`). `commit_task` prints `Tn: probe files committed: ...` when a checkpoint took generated probe files.
- **Fixer contract:** fix only the named findings; one regression test per fix that fails without it, except a doc- or comment-only fix (docs, comments or prompt wording, no code a test runs): it gets a check only when one fails without the fix, never a test that passes either way, and its report line ends `no test: doc-only`; run each regression test red before its fix (a fix already in place: in a mutation tree, `sl mutate start`, never taken out in the shared tree) and end its `FIXED` line `- red: <that run's summary line>`; run `"$SL" run_tests --fast PATHS --background` on the touched files, then run the printed `wait:` line (`run_tests --wait <path>`) in the foreground (never as a background command) and end the turn only after it reports; `commit_task <Tn>`; report a closed list. With autocommit off, a dirty `git status` after `commit_task` is normal: it stores a hidden checkpoint under `refs/superlite/`, not a commit on the branch. Formatting: only when the project names a format command (its AGENTS.md, CLAUDE.md or scripts), and then only the lines of your fix: pass it only the paths of the files you changed, never run it over the whole tree, and leave a file unformatted when it would change lines outside your fix (preview with its check or diff mode); a format command that takes no paths is the coordinator's, once at the final-review gate. A project that names no format command: run no formatter at all, not even one you pick yourself (B416: a fixer ran a formatter over a whole 3,006-line file outside its fix). A report with `commit: denied` means the harness refused the fixer's commit: run `commit_task Tn` yourself, and tell the user `/superlite:setup` offers the allow rule (`docs/config.md`, Permissions). Never refactor, never touch files outside the finding.
- Never dispatch an extra or ad-hoc reviewer, and never `general-purpose` for build, review or fix work. An inadequate review gets a `Ruling:`.
- **Mechanical misses:** when an `implementer-haiku` task ends NEEDS_CONTEXT, BLOCKED or red, route it to tier 1 (`fixer-sonnet`) with a fix note, and run `sl routing miss --task Tn --plan PLAN` (logs `kind-miss Tn`; the task is never retried on Haiku) so the first-time pass rate of mechanical tasks can be measured.
