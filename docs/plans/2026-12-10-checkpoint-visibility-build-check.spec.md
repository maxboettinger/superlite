# Spec: fixer checkpoints stay visible to apply; the checker's build check sees rewrites (#1856, #1869)

## Intent

#1856: `sl autocommit apply` printed `apply: no checkpoints recorded (nothing to commit)` after fleet fixer workers ran `commit_task` for T2, T3 and T4 (later T1 and T3) and reported checkpoint SHAs; the lead had to rerun `commit_task` for the same tasks before apply found them (B542, twice). Expected: a fleet fixer's commit_task checkpoint is visible to the run's autocommit apply.

#1869: `agents/checker.md` Build compares `git status --porcelain` lines before and after a build, so a file a checkpoint already shows as modified gets no new line when the build changes it again; compare `sl autocommit baseline` lines before and after the build instead.

## 1 Checker build check (#1869)

The checker's Build bullet runs `<abs sl> autocommit baseline --plan PLAN` before the first build and after each build. Each line of the after-build run that the before-build run lacks, other than a `delete <path>` line, gets one `Build changed: <path>` line. Either run exiting 2, or the two first lines differing, gives `Build changed: unknown (<why>)`. `autocommit baseline` already hashes checkpointed files against their newest checkpoint (autocommit.py:629-717), so autocommit.py needs no change for this.

## 2 Parallel checkpoint records (#1856)

`autocommit.record` reads `.superlite/checkpoints.json`, commits through one shared temporary index and writes the file back with no lock and no atomic write. Two fixers on this machine that checkpoint at the same moment each append to the state they read, and the last writer drops the other's entry. `record` holds an exclusive lock from its read to its write, and the write is atomic.

## 3 Remote fixer grant (#1856)

A remote fixer's files outside its task are saved; the lead claims one with `commit_task Tn --claim F`, and `sl fleet collect Wn` applies it through `fleet_remote_collect.grant`. `grant` never re-checkpoints the task, so the local checkpoint lacks the granted file. After `grant` applies files of a fixer worker, it moves the fixer's task checkpoint here, as `collect` does through `_recheckpoint` (#1494).

Dropped after the plan pass: a remote fixer gets no Owns list, so `collect` applies all its files and `grant` never runs for a fixer; T3 was reverted.

## 4 Apply names the next step (#1856)

With no checkpoint recorded, `apply` names each plan task whose owned files are changed in the tree and the one `commit_task` command that checkpoints them. It never checkpoints on its own.

## Out of scope

- Proving which path lost B542's checkpoints: its run records are on another machine. B542 placed its workers on a remote machine, and its archived ledger holds no commit line from a fixer, only the lead's reruns.
- `autocommit baseline` missing a rewrite of a file that is changed but neither checkpointed nor in HEAD.
