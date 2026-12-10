# B537: final-review-check measures the branch against the local and the origin default branch (#1695)

**Goal:** the Stop hook `hooks/final-review-check` stops counting already merged PRs as branch work when the local default branch is behind `origin/<default>`: the merge-base comes from both default refs, so the newer one wins.
**Architecture:** one line of the hook changes. `git merge-base HEAD refs/heads/<def> refs/remotes/origin/<def>` computes the best common ancestor of HEAD and a merge of both default refs; when one of the two refs is missing the hook retries with the one that exists (origin first); when neither resolves it exits 0 as today.
**Tech stack:** Bash 3.2+ (macOS /bin/bash) and Bash 5 for the hook; Python 3.10+ stdlib and git for the tests; pytest through `sl run_tests`.
**Spec:** issue #1695; the Design section of this file.
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: hooks/final-review-check, docs/hooks.md (planned B545 lists it; this batch names it in notes.md) and the new test file T1 owns. Never edit fleet.py, fleet_roles.py, orchestrator.py, run_tests.py, full_gate.py, hooks/record-human-reply or any existing test file (other batches hold them).
- The hook stays fail-open: any git error exits 0 with no output. No `mapfile`, no `shopt -s globstar`, Bash 3.2 syntax only.
- Spawn count: with both `refs/heads/<def>` and `refs/remotes/origin/<def>` present, the hook runs `git merge-base` exactly once, as today; the default-branch, warned-branch and detached-HEAD paths spawn no git (tests/scripts/test_final_review_check_spawns_1531.py stays green unchanged).
- Use fully qualified ref names (`refs/heads/<def>`, `refs/remotes/origin/<def>`), never the bare `<def>`: a bare `main` resolves to a tag named `main` first and to nothing when only `origin/main` exists.
- Existing tests stay green; an existing test file changes only when the task Owns it. Run `sl` as an executable; verify with `sl run_tests --fast <own test files> --task T1`. No version edits.
- Standing note from main (follow it): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b537-final-review-check-origin-base/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

## Design

Today hooks/final-review-check:99 runs `git merge-base HEAD "$def"`, where `$def` is the bare default branch name (from `origin/HEAD`, else a local `main` or `master`). git resolves the bare name to the local branch. When the local default branch is behind `origin/<def>` and the feature branch starts from `origin/<def>`, the merge-base falls before PRs that are already merged, and `git diff --numstat "$base"` counts their files as branch work: the hook blocked a stop with "changes 34 files, 1205 lines" on a branch with no commits of its own.

Fix: replace the one `merge-base` call with

```
l="refs/heads/$def"; o="refs/remotes/origin/$def"
base="$(git merge-base HEAD "$l" "$o" 2>/dev/null)" \
  || base="$(git merge-base HEAD "$o" 2>/dev/null)" \
  || base="$(git merge-base HEAD "$l" 2>/dev/null)" || exit 0
```

`git merge-base A B C` returns the best common ancestor of A and a hypothetical merge of B and C, so a stale local branch yields the origin base, and a local default branch with unpushed commits the branch already holds still counts them. A missing ref makes the three-argument call fail (exit 128), so the fallback tries each ref alone.

Ruling: the merge-base uses both refs at once, not "the newer of the two" by commit date (because a commit date says nothing about ancestry, and the union also covers a local default branch ahead of origin).
Ruling: the fallback chain instead of a `git for-each-ref` probe (because with both refs present it spawns one git process, as today; the chain costs extra spawns only when a ref is missing). (superseded by the plan pass ruling below)
Ruling: a clone with `origin/<def>` but no local `<def>` branch is now checked against `origin/<def>` when `origin/HEAD` names the default; before, the bare name resolved to nothing and the hook exited 0 silently (a consequence of the fix, not a new deliverable). Default discovery stays as it is: with no `origin/HEAD` and no local `main` or `master` the hook stays silent, as today.
Ruling: plan pass (astra, sol; 12 findings) taken as follow-up task T2, since T1 is committed: the combined lookup runs `git merge-base --all HEAD <local> <origin>`; two or more bases (HEAD holds both tips of a diverged local and origin default branch) take origin's base alone; a failed combined lookup retries only when exactly one default ref exists (one `git for-each-ref` call names it), else fails open; tests pin the verdict cutoff between the two bases, the no-origin-HEAD block, the local-only path and the fail-open path, and the hook subprocess gets git config isolation.
Ruling: plan pass findings rejected: test helpers stay in the new file rather than imported from a sibling test (its `git` helper sets config isolation and the files ref format, which the siblings' helpers do not); the full suite and the layers are the coordinator's final review steps, never plan tasks.
Ruling: the verdict time test stays "newer than the merge-base commit", now the newer base.
Ruling: docs/hooks.md's `final-review-check` entry and the hook's header comment say the merge-base is taken against the local and the origin default branch, since the documented behaviour changes.

## Main diagram

```mermaid
flowchart LR
  HEAD["HEAD"] --> MB["git merge-base HEAD refs/heads/def refs/remotes/origin/def"]
  L["refs/heads/def"] --> MB
  O["refs/remotes/origin/def"] --> MB
  MB -->|"base"| D["git diff --numstat base"]
  MB -->|"base time"| V["verdict newer than base"]
  D --> G{"5 files or 150 lines?"}
  G -->|"no"| S["silent"]
  G -->|"yes"| V
  V -->|"none"| B["block once"]
```

## File structure

- hooks/final-review-check: the merge-base call reads both default refs; header comment lines 4-5 say so.
- tests/scripts/test_final_review_check_stale_main_1695.py (new): hook tests on real clones with a stale or ahead local default branch.
- docs/hooks.md: the `final-review-check` entry names the merge-base with the local and the origin default branch.

## Task graph

```mermaid
flowchart LR
  T1[hook merge-base against both default refs]
  T2[diverged tips, missing-ref retry, verdict cutoff]
  %% taskgraph
  T1 --> T2
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 final-review-check takes the merge-ba :t1, 0, 690s
  T2 final-review-check settles diverged d :t2, 690, 677s
```

critical path: T1 → T2 (22.8 min) · peak width 1 · predicted build 22.8 min · predicted total ≈ 46.1 min

## Section: hook

### T1 final-review-check takes the merge-base against the local and the origin default branch · Complexity 2 (O-1) · Est. context 30k
**Owns:** hooks/final-review-check, tests/scripts/test_final_review_check_stale_main_1695.py, docs/hooks.md
**Components:** 1
**LOC owned:** 170
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** none (shell hook run as a program)
**Produces:** none (shell hook; the merge-base call reads `refs/heads/<def>` and `refs/remotes/origin/<def>`)
**Review Focus:** `test_stale_local_main_branch_without_own_commits_is_silent`; `test_own_work_counts_only_own_files_on_stale_main`; `test_no_local_default_branch_measures_against_origin`; `test_tag_named_like_default_branch_is_ignored`; `test_both_refs_present_runs_one_merge_base`
**Test code:** tests/scripts/test_final_review_check_stale_main_1695.py drives the hook as tests/scripts/test_final_review_check.py and tests/scripts/test_final_review_check_spawns_1531.py do (copy their `git`, `commit_files` and `run` helpers and the PATH-shim `log` fixture that records each git call; run the hook with `CLAUDE_PROJECT_DIR` = the clone and `SUPERLITE_STATE_DIR` = ""). Fixture `stale`: repo `up` on branch `main` with one commit (`README`); `git clone up work`; then 5 commits in `up`, each adding 2 new files of 25 lines (10 files, 250 lines); `git -C work fetch origin`; so `work`'s local `main` is 5 commits behind `origin/main` and `refs/remotes/origin/HEAD` points at `origin/main`. Silent is `stdout == ""` and no `feat` line in `work/.superlite/final-review-warned`; a block is `json.loads(stdout)["decision"] == "block"`.
- `test_stale_local_main_branch_without_own_commits_is_silent`: in `stale`, `git -C work switch -c feat origin/main`: silent (the #1695 acceptance; before the fix it blocks with 10 files).
- `test_stale_local_main_without_origin_head_is_silent`: as above after `git -C work remote set-head origin -d` (the default comes from the local `main`): silent.
- `test_own_work_counts_only_own_files_on_stale_main`: in `stale`, `feat` from `origin/main` plus one commit of 6 new files of 30 lines: block, and the reason holds `changes 6 files, 180 lines`.
- `test_local_main_ahead_of_origin_counts_its_commits`: plain clone (no upstream commits); 5 commits on the local `main` adding 10 files of 25 lines (not pushed); `git -C work switch -c feat main`: silent.
- `test_no_local_default_branch_measures_against_origin`: in `stale`, `feat` from `origin/main` plus 6 new files of 30 lines committed, then `git -C work branch -D main`: block with `changes 6 files, 180 lines`; with no own commit on `feat` instead: silent.
- `test_tag_named_like_default_branch_is_ignored`: plain clone whose `up` has 6 commits of 2 files of 25 lines each before the clone; `git -C work tag main <first commit>`; `feat` from `origin/main` with no own commit: silent (a bare `main` would resolve to the tag).
- `test_both_refs_present_runs_one_merge_base`: in `stale` with `feat` from `origin/main`: the log fixture shows exactly one `merge-base` call.
- `test_neither_default_ref_resolves_is_silent`: in `stale`, `feat` from `origin/main` plus 6 files of 30 lines, then `git -C work branch -D main` and `git -C work update-ref -d refs/remotes/origin/main` (origin/HEAD then dangles): silent, exit code 0, empty stderr.
**Steps:** 1 failing tests, 2 run: FAIL (record the `Red run:` summary line), 3 implement the Design section's three-line merge-base chain at hooks/final-review-check:99-100 and update header comment lines 4-5, 4 run: PASS, also tests/scripts/test_final_review_check.py, tests/scripts/test_final_review_check_spawns_1531.py and tests/scripts/test_final_review_remote_1559.py, 5 docs/hooks.md `final-review-check` entry: replace "against the merge-base" with "against its merge-base with the default branch, local and `origin/<default>` both counted (a stale local default branch adds no merged work)".
**Notes:** set `GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_NOSYSTEM=1`, a fixed author and committer and `init.defaultBranch=main` for every git call in the fixtures, as the copied helpers do. `git clone` writes the remote refs into packed-refs, so the hook's file-reading fast path reads only `origin/HEAD`; keep that path unchanged.

## Section: follow-ups from the plan pass

### T2 final-review-check settles diverged default tips and retries only a missing ref · Complexity 3 (O-1) · Est. context 32k
**Owns:** hooks/final-review-check, tests/scripts/test_final_review_check_stale_main_1695.py, docs/hooks.md
**Components:** 1
**LOC owned:** 120
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** none (shell hook run as a program)
**Produces:** none (shell hook; the merge-base lookup of T1 gains `--all`, a diverged-tips rule and a missing-ref retry)
**Review Focus:** `test_merge_of_diverged_default_tips_measures_against_origin`; `test_verdict_between_the_two_bases_still_blocks`; `test_failed_combined_lookup_with_both_refs_fails_open`; `test_no_origin_default_ref_measures_against_local`
**Test code:** extend tests/scripts/test_final_review_check_stale_main_1695.py. The `git` helper and `commit_files` gain an optional `date` (epoch seconds) that sets `GIT_AUTHOR_DATE` and `GIT_COMMITTER_DATE` to `@<date> +0000`. The `log` fixture's shim gains one line before its `exec`: when `$SHIM_FAIL_MB_ALL` is set and the arguments start `merge-base --all`, it exits 128. `run` takes optional extra env and always sets `GIT_CONFIG_GLOBAL=/dev/null` and `GIT_CONFIG_NOSYSTEM=1` for the hook process. A metrics line is `{"ev": "stop", "t": <ms>, "agent_id": "a1", "type": "superlite:final-reviewer"}` in `work/.superlite/metrics.jsonl`.
- `test_merge_of_diverged_default_tips_measures_against_origin`: plain clone; in `work` on `main` one commit of 6 new files of 30 lines (not pushed); in `up` one commit of 2 new files of 25 lines, then `git -C work fetch origin`; `git -C work switch -c feat origin/main`, `git -C work merge --no-edit main`: block, and the reason holds `changes 6 files, 180 lines` (origin's base decides; the local tip as base would count the 2 upstream files).
- `test_verdict_between_the_two_bases_still_blocks`: `stale` built with the README commit at `now - 7200` s and the 5 upstream commits at `now - 3600` s; `feat` from `origin/main` plus the 6 own files; a metrics stop at `(now - 5400) * 1000`: block.
- `test_verdict_after_the_origin_base_is_silent`: the same with the stop at `(now - 1800) * 1000`: silent.
- `test_stale_local_main_without_origin_head_blocks_own_work`: `stale`, `git -C work remote set-head origin -d`, `feat` from `origin/main` plus the 6 own files: block with `changes 6 files, 180 lines` (the default comes from the local `main`, the base from both refs).
- `test_no_origin_default_ref_measures_against_local`: `stale`, `git -C work remote set-head origin -d`, `git -C work update-ref -d refs/remotes/origin/main`, `feat` from `main` plus the 6 own files: block with `changes 6 files, 180 lines`; the log holds one `for-each-ref` call.
- `test_failed_combined_lookup_with_both_refs_fails_open`: `stale`, `feat` from `origin/main` plus the 6 own files, `SHIM_FAIL_MB_ALL=1`: silent, exit 0; the log holds exactly one `merge-base` call and one `for-each-ref` call.
- `test_both_refs_present_runs_one_merge_base` (T1's) still holds: one `merge-base` call and no `for-each-ref` call.
**Steps:** 1 failing tests, 2 run: FAIL (record the `Red run:` line), 3 replace T1's three-line chain at hooks/final-review-check:99-102 with the block in Notes, 4 run: PASS, also tests/scripts/test_final_review_check.py, tests/scripts/test_final_review_check_spawns_1531.py and tests/scripts/test_final_review_remote_1559.py, 5 docs/hooks.md `final-review-check` entry: after "(a stale local default branch adds no merged work" add "; when the branch holds both tips of a diverged local and origin default branch, origin's merge-base decides".
**Notes:** the hook block, Bash 3.2:
```
l="refs/heads/$def"; o="refs/remotes/origin/$def"   # both default refs: a stale local branch adds no merged work
if base="$(git merge-base --all HEAD "$l" "$o" 2>/dev/null)"; then
  case "$base" in *$'\n'*) base="$(git merge-base HEAD "$o" 2>/dev/null)" || exit 0 ;; esac   # HEAD holds two diverged default tips: origin decides
else   # a missing default ref fails the lookup: use the one that exists; both present or neither: fail open
  r="$(git for-each-ref --format='%(refname)' "$l" "$o" 2>/dev/null)"
  case "$r" in "$o"|"$l") base="$(git merge-base HEAD "$r" 2>/dev/null)" || exit 0 ;; *) exit 0 ;; esac
fi
```
The quoted `case` patterns match literally, so a ref such as `refs/heads/main/x` that `for-each-ref` also lists never matches.

## Review Focus

Package hook: app type CLI (a Stop hook run as a program); categories protocol (hook input and output), state (the ref layout of a clone: loose, packed, missing); specific risks: a missing local or remote default ref must not crash or block, a tag that shares the default branch's name, the git spawn count on the common path.
**Probe entry:** none (a Stop hook that reads the git checkout of its environment; the Review Focus cases are named tests in T1)

## Running-app checks

None: no UI, widget or browser target.

## Self-review

Coverage: #1695's acceptance is `test_stale_local_main_branch_without_own_commits_is_silent`. No placeholders. One task, no edges. Spawn count pinned by `test_both_refs_present_runs_one_merge_base` and the existing #1531 test.
