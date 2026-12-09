---
name: subagent-driven-development
description: Use when executing a superlite plan that has a %% taskgraph. Runs a ready-queue scheduler over an idle agent pool.
---

# Subagent-Driven Development

You are the coordinator: you decide, dispatch and rule; scripts do definite work; agents write, review and fix.

Shorthand: `SUPERLITE` = plugin root, two levels above this skill's "Base directory for this skill: ..." path (`cygpath -u` it first). `SL="$SUPERLITE/skills/subagent-driven-development/scripts/sl"`; run it as `"$SL" ...`. `PLAN` = the plan file; pass `--plan $PLAN` everywhere. Exit 3: no Python.

**You never edit code or run raw `pytest`; fixes go to fixer agents per `fixing.md`. Never pass `model` to a superlite agent.**

**Rulings, not stalls.** Decide conflicts and plan defects (spec binds); append `Ruling: <decision> - <why> - <cost if wrong>` to `.superlite/progress.md`; a deliverable added, dropped or changed after approval: `Ruling: [scope] <decision> - <why> - <cost if wrong>` (`orchestrator.md` `## Scope rulings`).

## Setup

- Run root: a worktree (`"$SL" worktree ensure <topic>`; plan header `**Worktree:** none`: in place, branch `superlite/<topic>` off the default branch). Write the start SHA to `.superlite/progress.md` (`- start <sha>`). `commit_task` excludes `.superlite/` in `.git/info/exclude` itself. Resuming another session's run: `"$SL" orchestrator takeover --plan $PLAN` first.
- Wave 0 is not yours: `lint --stable` builds `.superlite/briefs/wave0.md` and prints `START FIRST:` with the Agent line for `superlite:implementer-haiku` (T0; `wave0 --plan $PLAN` reprints). Send it first; stub owners wait (`WAIT FOR T0:`) for `commit_task T0`. `Ruling: skip T0` or `**Wave0:** none` mutes it. Then `"$SL" plan_tools adapter --plan $PLAN`.

Fleet mode (user asks): `"$SL" fleet on` before the first dispatch, then `fleet.md`: every role a worker, never in-process; missing or BLOCKED: report BLOCKED.
- Names: each Agent `description` is what `"$SL" fleet name <Tn or role> --plan $PLAN` prints (`sl:<repo>-<worktree>-<id>`).
- Prime: `"$SL" build_prime --plan $PLAN` prints `hash size`, writes `.superlite/prime.md`.
- Incidents: a BLOCKED or NEEDS_CONTEXT report is `"$SL" incident add --agent coordinator --file <task file> --line 0 --context "BLOCKED Tn: <why>"` (`--file`, `--line`, `--context` required; `--kind` optional, `incident add --help` lists the kinds).
- MCP: agents inherit the session's MCP tools; a project MCP server is approved before dispatch (background agents prompt in main).
- Graphify: `"$SL" graphify_gate`: `use` false: skip. Installed: `graphify update .`. `needs_install` and `allowed`: `uv tool install graphifyy`, `graphify extract . --code-only`. Only you run it.

## Planning check

Order: plan -> `"$SL" plan_tools prune --plan $PLAN` -> `"$SL" plan_tools lint --plan $PLAN --spec SPEC --stable` (lists STABLE and FIX tasks, writes `.superlite/stable.json`; prints `SEND BEFORE ANY PLAN EDIT:`, ends `DISPATCH NOW: T2 T4` or `none`) -> `dispatch` and start every task on that line this turn -> only then patch the FIX tasks -> re-lint -> dispatch the newly stable ones -> repeat until lint passes.

Each round run lint's `THEN LOG` line.

Lint `WARNING: TESTS: no test command resolves`: run `"$SL" testcmd --propose`, then `--write` (or `**Tests:** fast cmd=`).

Dispatched tasks are frozen: keep blocks byte-identical, else lint says `FROZEN:` (restore them). `MISSED TARGET:` warns: split or stub those tasks, or `Ruling: accept predicted <N> min - <why sequential> - <cost>`.

## The scheduling loop

```mermaid
flowchart TB
  N[dispatch] --> A{per ready task}
  A -- agent=ID --> M[task message]
  A -- poll IDS --> Q[relevance poll] --> M
  A -- fresh --> P[prime file] -- READY --> M
  M --> D[DONE reports] --> C[commit_task T.. --dispatch] --> A
```

Keep `.superlite/pool.json` (agents: id, tasks, files, context_k, idle_min, busy, current, tier = the line's, T0 haiku). Sending a task sets `busy: true`, `current: Tn` (batch `Tn,Tm`); `commit_task` frees members singly. Never edit pool.json by hand (zsh: quote loop vars; `status`, `path` reserved): `"$SL" pool` and `dispatch` keep it.

1. `"$SL" dispatch --plan $PLAN --cap 10` prints per ready task: `Tn agent=ID tier=T`, `Tn poll ID,ID tier=T` or `Tn fresh tier=T agent=TYPE`; `Tn` may be a batch `Tn,Tm` (same tier, never critical-path; `--batch 1` turns it off). Tiers come from `config/routing.json` via lint, never overridden (but `routing retry`); agents take only their tier. Start all.
2. Per line: `agent=ID`: SendMessage it the task. `poll ID,ID`: one SendMessage to each, "Relevance 0-10 for Tn (files, consumes)? Reply `score: N - reason`"; next turn highest wins (tie: least `context_k`). `fresh tier=T agent=TYPE`: Agent TYPE with the message "Read <abs>/.superlite/prime.md, then reply READY" (haiku: `prime-haiku.md`); never paste the prime; send the task only after its reply `READY`, then `"$SL" pool add ID --tier T --current Tn`. Idle: `"$SL" pool busy ID Tn[,Tm]` (batch: `pool add --current Tn,Tm`). `evict=ID` (stderr): drop it. `dispatch` never offers a busy agent or one past `routing.json` limits. Stderr `unstable=Tn <reason>; rerun sl plan_tools lint --stable`: patch, re-lint; a FIX task held only by `depends on unstable <ids>` is offered once those ids are committed.
3. Task message (batch: one message, in order): heading, `SUPERLITE=<abs plugin root>`, `PLAN=<abs plan path>`, `ROOT=<abs run root>`, "your task text: `<abs sl> task Tn --plan PLAN`", Owns and files not to touch, Review Focus categories, rulings and interface names (a fake returns the producer's `e.g.` examples), the literal absolute `sl` path (no `$SL`), verify command (batch: one per member, each with its own `--task Tn` and PATHS, run on its own: `<abs sl> run_tests --fast PATHS --task Tn --background` (or `--affected` for `--fast PATHS`), then run the printed `wait:` line in the foreground (never as a background command) and end the turn only after it reports), "before DONE remove what you created (simulators, build folders, temp files)", and for haiku the full task block instead of `task`, and "reply in at most 200 words: status DONE / DONE_WITH_CONCERNS / NEEDS_CONTEXT / BLOCKED, files, test result, `Red run:` line, open questions".
4. Record DONE tasks in one call (hidden checkpoints; `sl autocommit on`: real): `"$SL" commit_task T3 T5 --plan $PLAN --dispatch` commits each task's files, prints `Tn <sha>`, `Tn FAILED` or `Tn: no change since its last checkpoint <sha>` (one task: the SHA), then `next:`/dispatch lines. FAILED (unowned files, syntax/import): send it back. DONE_WITH_CONCERNS: fix correctness ones first. NEEDS_CONTEXT: answer. BLOCKED: log it; Sonnet (also red after DONE, before commit): `pool remove ID`, `routing retry --task Tn` once, else a fixer a tier up. A haiku miss (NEEDS_CONTEXT, BLOCKED, red): `routing miss --task Tn`; no Haiku retry. Act on `next:` lines. Human step: `"$SL" hold Tn --reason R`, `--release Tn`. A task touching another task's file: `commit_task Tn --also F --ruling "..."`; it then owns it for the run (several: the first). A file granted to running Tn outside its Owns: register it now, `commit_task Tn --claim F --ruling TEXT` (or `run_tests --task Tn --also F`); commit Tn at DONE (that `next:` waits); other trees hold F at base till then.
5. `commit_task` starts `probe_run --commit` and, per fully committed seam, `pt_review contract --seam` in the background. A pass logs `verified`; a mismatch is an incident (`fixing.md`).
6. Probe failures: `incident hotspots --files <task files>` first; open ones to fixers (`fixing.md`); false positive: `probe_run --dismiss ID`. `commit_task` accepts any task's generated `tests/regression/` files.

## Reviews (D16)

```mermaid
flowchart LR
  C[commit] --> T{seam, Complexity >= 5, Review Focus risk, open incident?}
  T -- yes --> R1[package-reviewer on that task]
  T -- no --> W[wait for the package] --> R2[one package-reviewer, all its diffs]
  R1 & R2 --> X[fixes + regression tests] --> K[commit_task again]
```

- Matching tasks get `superlite:package-reviewer` on commit; others one per package (last: per task). Fleet: `fleet spawn --for-review Tn` or `--package X`; `--for-dispatch` prints `review: Tn`.
- Brief: absolute `sl` path, commit or range, spec slice, `PLAN`, files, `incident hotspots`, adapter path. It reviews, fixes with regression tests, logs; no commits.

## Coordinator batching

- One message per turn: dispatches, reviews, background starts.
- Every test run is `run_tests ... --background`; wait in Final review 2 and 5.
- Re-record snapshot references: `run_tests --task Tn --record --fast PATHS` (in Tn's tree, copied back).
- `run_tests`, `dispatch` refuse below 20 GB free (warn below 50): `"$SL" trees clean`.
- Research or a finding check that spans more than 3 files goes to a research agent with a pointed brief (fleet on: `sl fleet spawn --role research`; off: `superlite:researcher`, or Explore for a broad sweep); keep only its conclusions and file:line evidence.

## Final review

```mermaid
flowchart TB
  G[all tasks reviewed + committed] --> ST[run_tests --full, wait]
  ST --> PK[packet from its summary]
  PK --> FR[reviewer] --> V{findings, suite red?}
  V -- yes --> FX[fixers] --> ST2[run_tests --background]
  V -- no --> W[run_tests --wait] --> Z[freeze]
```

1. Gate: all tasks and reviews committed, all seams `verified`. Then run the project's format command once: over the run's changed files, or the whole tree when it takes no paths (workers skip that one), between `"$SL" format_edit start` and `format_edit restore` (it undoes edits outside the run's files); `commit_task Tn` per owning task for what it changed.
2. `run_tests --full --background` (a run that ships: clean committed tree; autocommit off: `autocommit apply` first), then its `wait:` line, then `run_tests --base-skips` if it skipped tests. A plan's `## Running-app checks` run here once, by a checker (fleet.md; a worktree run also checks previews per package); FAIL lines are findings. Then build the packet: `"$SL" plan_tools packet --plan $PLAN --base <start-sha>` (a run without a plan: `"$SL" plan_tools packet --inline --spec <spec.md> --base <start-sha>`, no `--plan`; an inline packet may take `--plan <run folder>` for its state; later rounds add `--since <sha>` (the `reviewed head:` line the earlier round's packet printed) with `--previous <rounds.md>`; a reviewed tree with uncommitted changes keeps the `--previous` flow, since `--since` then shows those changes again) uses that run's summary, and writes `.superlite/review-packet.md`. UI screenshots (`.png`, `.jpg`, `.jpeg`) go in `.superlite/render/` first: the packet's `## Render evidence` section lists them. Write `.superlite/render/index.md` too, one `- <file>: <caption>` line per current screenshot: only those are listed.
3. Start a fresh final reviewer. Fleet on (inline builds too): `"$SL" fleet spawn --role final-reviewer --plan $PLAN`, then `"$SL" fleet send Wn --brief <abs>/.superlite/review-packet.md --label FR<round> --plan $PLAN`. Fleet off: Agent `superlite:final-reviewer`, brief = the absolute `sl` path and "read .superlite/review-packet.md", nothing more. Plus opinion pass (`fixing.md`). The tree stays frozen. Reply: `Verdict: APPROVED`/`CHANGES_REQUESTED`, `file:line - problem - fix - tier N` lines. No `Checked:` block (fast path too) or a ` partial` APPROVED is no review: start a fresh one. Full: `--full` on `fleet send` (Agent: `Full review` in the brief).
4. Red suite lines are findings. Send all to fixers (`fixing.md`; a run without a plan too); then `commit_task Tn` per owner (`--claim F --ruling TEXT` outside Owns) and one more `run_tests --background`.
5. Before the final commit, `"$SL" run_tests --wait`; green means freeze.

## Measure and budget

`lint` and `dispatch` print `budget:` lines. At `WARN` finish in-flight work; over the cap: `BLOCKED: budget`: `budget extend` once, then the user's `budget raise` (`metrics.md`).

## Freeze, rulings, finish

Green: freeze. Archive `incidents.jsonl`, `progress.md` by the plan. Run `"$SL" fleet stop --all`, `"$SL" trees clean` (`--module-cache-hours 24`: module cache too), delete what you created (simulators, build folders, `-derivedDataPath` folders in your session scratchpad), then `"$SL" finish --plan $PLAN` (attribution: `autocommit trailers --trailer`): it commits the archives; run its `stamp:` line next (`stamp: none (...)`: no run), commit nothing after; never report DONE with uncommitted work; print its rulings under "Rulings I made" with cost, and its last block (report summary) before any merge or PR option; full: `<plan>.build-report.md`. Then `superlite:finishing-a-development-branch`.

## Stop conditions

Ask only for an irreversible, destructive, security-sensitive or outward step (merge, push, publish), or a plan so broken all paths are guesses.

**AI orchestrator** (`sl orchestrator status`; also user away, "decide yourself"): never end your turn to wait, except a budget pause after the one extension. Take the safe path: defer outward or destructive actions, read a broken plan conservatively, record the ruling and the deferral. **Human orchestrator**: nothing is built, dispatched or written but the review plan before the human's approving reply; ask in plain text, end the turn, then `"$SL" orchestrator approve --review PATH` and the machine plan; `lint --stable`, `dispatch`, `wave0`, `build_prime` refuse before (`orchestrator.md`).

## Red flags

| Thought or act | Do instead |
|---|---|
| Editing code, raw `pytest`, or a foreground suite | Fixer agent; `run_tests --background` |
| `sleep`/`until grep` polling loop | `fleet wait --wave`, `run_tests --wait` |
