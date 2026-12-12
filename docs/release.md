# Releases

## Version rule

- A lead bumps the patch number at ship, and the merged version gets the annotated tag `v<version>`.
- Minor and major versions only through `sl release minor|major`, in the maintainer's own session, after his confirmation.
- An agent may propose a level with its reason. It never runs the command unasked.
- `sl release` refuses inside a lead or worker (`SUPERLITE_FLEET_WORKER` set) and refuses the level `patch`.
- A patch runs no golden batch.
- A minor release runs 2 golden batches (small, typical), a major release 3 (small, typical, large).
- GitHub release entries and the `stable` branch move only at minor and major.

## `sl release minor|major`

Flags: `--dry-run`, `--no-golden` (only with `--dry-run`), `--accept-flags`, `--bench-run RUN_ID`, `--machine M`, `--root R`.

`--machine M` runs the golden cases on the saved Herdr machine `M`, as `sl golden run --machine M` does. Use it when this machine has no free cores. A machine that cannot run golden attempts refuses with exit 2 before any golden batch is paid for. That includes a Linux machine without bwrap or socat, which the sandbox of the evals layer needs (#1633). `local` or an empty value runs them here.

Steps:
1. Preflight: not in a lead or worker, on the default branch, clean tree, level with origin after `git fetch`, tag `v<next>` absent, then `claude plugin validate --strict .`: a failure refuses (exit 2) before any golden batch is paid for; a missing `claude` skips it (#1253).
2. Scoreboard: flags stop the run until `--accept-flags`.
3. Bench: `sl bench run --tier release --reps 3 --resume` runs the 10 benchmark tasks at 3 repeats (30 trials, one at a time per machine, on this machine even with `--machine`), then `sl bench gate --run <run_id>` applies alarms A1 to A3 and the guard to that run. `--resume` continues the latest incomplete run with a matching manifest and starts a new run when the latest matching run is complete or the tree is dirty. An alarm stops the release with exit 4 before any golden batch runs, and the message names the run id and the retry line. `--bench-run <run_id>` runs no trial and gates that run instead; it also reuses a passed run after a golden case failed without a code change. `--accept-flags` accepts a bench alarm only together with `--bench-run <run_id>`: the gate prints each alarm and stores it in the run manifest. A runner that cannot start, an incomplete trial set or a run on another revision refuses with exit 2. `--no-golden` skips this step too.
4. Golden batches for the level; results go to the main checkout's `.superlite/golden-results.jsonl`. A case whose lead did not start (no slot) prints `golden <case> NOT RUN: <reason>`; when no case is red, the release stops with exit 2 and `machine busy: retry sl release when a slot is free` (#1235). A red case whose lead ended needs_decision prints the lead's question, with its header and option labels, under the red line (#1632).
5. Bump with `scripts/bump-version.sh`, then `claude plugin validate --strict .` again on the bumped manifests (skipped when `claude` is missing). Then `sl bench baseline record --run <run_id>` writes `bench/capabilities/baseline.json` and `git add` stages it, so it joins the release commit; a failure exits 3 before the commit.
6. Commit `Release v<version>`, annotated tag, push branch and tag.
7. `gh release create` with generated notes, starting at the newest tag below the new version that `sl release` made (its commit is `Release vX.Y.0`); with none yet, at the newest `v*` tag below it.
8. Move `stable` to the tag. A failure here is only a warning.

The ship lock is held from the bump to the last push.

Exit codes:
- 0: released, or the dry run is fine
- 1: a golden batch is red
- 2: refused, also when a golden case did not start (machine busy) and none is red, when the bench runner cannot start, or when the bench trial set is incomplete
- 3: a step failed after the bump; the command prints the undo line
- 4: scoreboard flags need `--accept-flags`, a bench alarm needs `--accept-flags --bench-run <run_id>`
- 130: stopped by Ctrl-C, SIGTERM or SIGHUP during the golden run; nothing is released. Ctrl-C during the bench step also exits 130, writes no baseline and leaves the run open for `--resume`

`--dry-run` runs the paid golden batches too (`--no-golden` skips them) and prints `would release v<version> (tag v<version>, stable -> v<version>)`.

## Golden cases

A case is `bench/golden/<id>/case.json`: a base commit, frozen issue text, hidden tests taken from a merged pull request, and a baseline cost.

- Make: `sl golden_case make --pr N --id ID --size small|typical|large [--batch B]`
- Check: `sl golden_case verify [ID]` (hidden tests fail at the base commit, pass at the merge)
- Base patch: an optional `base_patch` (a git diff) fixes the base without changing the task. The sealed copy applies and commits it on top of the base before the lead starts, `verify` applies it at the base and the merge, the lead's saved patch leaves it out, and each result row names it as `base_patch` (12 hex digits of its SHA-256). `typical` and `small` carry the 92334dc1 fix of a test that failed on a long checkout path (#1681).
- List: `sl golden_case list`
- To replace a case: make the new one, verify it, then delete the old directory.

## Golden runs

- `sl golden run [--level minor|major | --ids a,b] [--no-rerun] [--timeout S]` runs cases in sealed copies; nothing is pushed and no pull request is opened.
- Golden runs stop a lead above three times its baseline cost unless its recorded launch account verifies as a Claude subscription. Cost reporting and the case timeout apply to every lead.
- A case passes on facts of the run: the lead ended at the ship stop, the cost row has plan tasks, a final review round and a full suite run, and the last full suite run was green.
- The hidden tests are a score, not a gate: they are the original pull request's tests and check choices the issue does not state, so a correct but different solution fails some of them. The row stores `hidden` (counts) and `hidden_share`; a share below the case's earlier runs only warns.
- A case whose lead got no slot (machine busy) prints `NOT RUN`, is stored with `started` false and is not rerun.
- A red case is rerun once unless `--no-rerun`.
- Ctrl-C, SIGTERM and SIGHUP end a run (exit 130, #1489): each attempt stops its lead, the lead's workers and every fleet in the copy's worktrees, the copies, the work folder and the one golden-gh folder are removed, and the stopped attempt writes no row. After a SIGKILL, stop each copy and each lead worktree by hand: `sl fleet stop --all --plan <folder>/.superlite`.
- Each attempt saves the lead's change as `.superlite/golden/<case>-<attempt>.patch` beside the results file and, for red hidden tests, the end of their output in the row (`hidden_out`).
- `--root R` picks the cases and the plugin under test; the results file and the patches stay in the main checkout's `.superlite/` also when R is a linked worktree, so they outlive it (#925).
- `sl golden history [ID]` prints stored runs. Once a case has 5 runs it also prints the run-to-run noise.

## Scoreboard

`sl scoreboard [--root R] [--window N] [--json]` reads the shipped batch rows. It compares the last 15 rows with all rows before them.

- Lead cost, total cost, lead turns: medians; flagged above +30 %.
- Points and first-pass rate: means; flagged at +2.0 points or -0.10.
- It needs 15 rows in each part, else it reports not enough rows.

## Install the stable line

`/plugin marketplace add maxboettinger/superlite@stable` (valid from the first minor release)
