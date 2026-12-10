# B510: commit_task names its checkpoint and unstages a failed task; lead briefs name the commit and wait routes (#1576, #1606, #1624, #1625)

**Goal:** commit_task says on stderr that a checkpoint SHA is not on the branch; a failed autocommit-on commit leaves the index as it was before the call; both lead briefs say checkpoint, name `autocommit apply` before `finish`, name plain `git commit` for a run with no plan task ids, and name the foreground route for an ad-hoc check.
**Architecture:** two independent edits. T1: commit_task.py prints one stderr note per call in checkpoint mode and snapshots the index entries of a task's paths before its `git add`, restoring them on every failure after it; docs/tools.md gets one new row. T2: backlog_brief.py gains CHECKPOINT_RULE (used by FINISH_ORDER and fleet_lead.plan_brief) and one more WAVE_WAIT sentence.
**Tech stack:** Python 3, git, pytest via `sl run_tests`.
**Spec:** .superlite/spec-b510.md
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/commit_task.py, skills/subagent-driven-development/scripts/backlog_brief.py, skills/subagent-driven-development/scripts/fleet_lead.py, docs/tools.md, tests/scripts/test_commit_task_checkpoint_unstage_1606_1625.py, tests/scripts/test_lead_brief_commit_wait_1576_1606_1624.py, tests/scripts/test_lead_brief_texts_1245_1246.py. Do not touch autocommit.py (another batch holds it).
- commit_task's stdout keeps its bytes; every new commit_task line goes to stderr.
- Every function and statement keeps the file's `# O(...)` comment style.
- Standing note from main: This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b510-commit-task-and-lead-brief/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

Ruling: [scope] #1576 adds no `run_tests --command` runner: run_tests' `--command` only labels a `--record` result, and an ad-hoc command mode would be a new feature in run_tests.py, which two planned batches list; WAVE_WAIT names the foreground route instead (one Bash call of at most 600000 ms, a longer loop split), which needs no wait (lead's ruling).
Ruling: the checkpoint note goes to stderr once per call, since callers and tests read stdout's bare SHA (test_commit_restored_363.py pins stdout byte for byte) (lead's ruling).
Ruling: #1625 restores each index entry under the task's paths to its state before the call instead of `git reset -- <files>`: a reset would drop content staged before the call (lead's ruling).
Ruling: #1624's plan-less path and #1606's checkpoint words live in one constant, backlog_brief.CHECKPOINT_RULE, which FINISH_ORDER and fleet_lead.plan_brief both use, as plan_brief already shares WAVE_WAIT (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  CT["commit_task main()"] -->|"autocommit off"| N["stderr: Tn: checkpoint, not on the branch: sl autocommit apply --plan P"]
  CT -->|"autocommit on"| A["index_entries(add) then git add -A"]
  A --> C{"commit ok?"}
  C -- no --> R["restore_index(add, before)"]
  BB["backlog_brief.CHECKPOINT_RULE"] --> FO["FINISH_ORDER (batch lead)"]
  BB --> PB["fleet_lead.plan_brief (plan lead)"]
  WW["backlog_brief.WAVE_WAIT + ad-hoc check sentence"] --> PB
```

## File structure

- skills/subagent-driven-development/scripts/commit_task.py: the stderr checkpoint note; `index_entries` and `restore_index`; the restore on each failure after the task's `git add`.
- docs/tools.md: one new row `commit_task` checkpoint note, failed commit (#1606, #1625).
- skills/subagent-driven-development/scripts/backlog_brief.py: `CHECKPOINT_RULE`; FINISH_ORDER uses it; WAVE_WAIT gains the ad-hoc check sentence.
- skills/subagent-driven-development/scripts/fleet_lead.py: plan_brief's commit sentence uses `bb.CHECKPOINT_RULE`.
- tests/scripts/test_commit_task_checkpoint_unstage_1606_1625.py: T1's tests.
- tests/scripts/test_lead_brief_commit_wait_1576_1606_1624.py: T2's tests; tests/scripts/test_lead_brief_texts_1245_1246.py: its plan_brief pin follows the new sentence.

## Task graph

```mermaid
flowchart LR
  T1[commit_task note and unstage]
  T2[lead brief commit and wait words]
  T3[commit_task restore hardening]
  T4[lead brief route conditions]
  %% taskgraph
  T1 -->|hard| T3
  T2 --> T4
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 commit_task note and unstage :t1, 0, 900s
  T3 commit_task restore hardening :t3, 900, 902s
  section lane 2
  T2 lead brief commit and wait words :t2, 0, 834s
  T4 lead brief route conditions :t4, 834, 830s
```

critical path: T1 → T3 (30.0 min) · peak width 2 · predicted build 30.0 min · predicted total ≈ 56.8 min

## commit_task

**Probe entry:** none (commit_task runs as a CLI in each test's temporary repo)

### T1 commit_task note and unstage · Complexity 4 (O-1) · Est. context 60k
**Owns:** skills/subagent-driven-development/scripts/commit_task.py, docs/tools.md, tests/scripts/test_commit_task_checkpoint_unstage_1606_1625.py
**Components:** 2
**LOC owned:** 130
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (2 components, about 130 LOC, fast tests)
**Covers:** 1, 2
**Consumes:** autocommit.is_on() -> bool (existing) · commit_task.git(*args: str, check: bool = True, env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str] (existing) · commit_one's fail(code: int, why: str) (existing) · main()'s plan_arg and committed (existing)
**Produces:** commit_task.index_entries(paths: list[str]) -> dict[str, list[str]] · commit_task.restore_index(paths: list[str], before: dict[str, list[str]]) -> None
**Review Focus:** state: `test_failed_hook_keeps_earlier_staged` (an entry staged before the call keeps its blob); protocol: `test_checkpoint_note_once_per_call` (one stderr line for two tasks, stdout bytes unchanged)
**Test code (contracts):** helpers: reuse `make_repo`, `run`, `git`, `ENV` from tests/scripts/test_autocommit.py, `hooks(repo, tmp_path, pre_commit="exit 1")` from tests/scripts/test_autocommit_hooks_709.py and `ENV_ON` from tests/scripts/test_commit_owns_1505.py (read them first; build a plan with T1 owning src/a.py and T2 owning src/b.py as those files do).
- `test_checkpoint_note_one_task`: autocommit off, write src/a.py, `commit_task T1 --plan <plan>`: exit 0, stdout == `<sha>\n`, stderr holds exactly one line `T1: checkpoint, not on the branch: sl autocommit apply --plan <plan as passed>`, HEAD unchanged.
- `test_checkpoint_note_once_per_call`: autocommit off, `commit_task T1 T2`: stdout == `T1 <sha1>\nT2 <sha2>\n`, stderr counts `checkpoint, not on the branch` once, on the line `T1 T2: checkpoint, not on the branch: sl autocommit apply --plan <plan>`.
- `test_checkpoint_note_on_reuse`: a second `commit_task T1` with no change: stdout == `T1: no change since its last checkpoint <sha>\n`, stderr holds the T1 note line.
- `test_no_checkpoint_note_with_autocommit_on`: ENV_ON, `commit_task T1`: exit 0, `checkpoint, not on the branch` not in stderr.
- `test_failed_hook_unstages_task_files`: ENV_ON, pre-commit hook `exit 1`, new file src/a.py: exit 1, stdout starts `T1 FAILED: git commit failed`, `git diff --cached --name-only` is empty, src/a.py keeps its content.
- `test_failed_hook_keeps_earlier_staged`: ENV_ON, tracked src/a.py; write `A = 1` and `git add src/a.py`, record `git ls-files -s src/a.py`; write `A = 2`; unowned src/c.py written and staged; pre-commit hook `exit 1`; `commit_task T1` exits 1; `git ls-files -s src/a.py` equals the recorded entry, src/c.py is still in `git diff --cached --name-only`, src/a.py on disk holds `A = 2`.
- `test_commit_after_failed_hook_takes_only_its_files`: after a failed T1 (hook `exit 1`), drop the hook, write src/b.py, `commit_task T2`: exit 0, `git show --name-only --format= HEAD` lists only src/b.py, src/a.py is unstaged.
**Steps:** 1 write the tests, 2 run them: the note and unstage tests FAIL, 3 implement, 4 run: PASS, 5 run tests/scripts/test_commit_*.py and tests/scripts/test_docs_tools_*.py with `run_tests --fast`.
**Notes:**
- Note: in main(), after the per-task loop and before the `owned_notes` block, when `committed` is non-empty and `not autocommit.is_on()`, print once on stderr `f"{' '.join(committed)}: checkpoint, not on the branch: sl autocommit apply --plan {plan_arg}"`.
- Restore: `index_entries(paths)` runs `git --literal-pathspecs ls-files -s -z -- *paths` and maps each path to its `<mode> <id> <stage>\t<path>` records (a conflicted path has several). In commit_one's autocommit-on branch take `before = index_entries(add)` right before `git add -A`; on each return after that add (the merge or cherry-pick refusal, `nothing to commit`, `git commit failed`) call `restore_index(add, before)` first. `restore_index` reads `index_entries(paths)` again and, for every path in that result or in `before`, feeds `git update-index -z --index-info` a removal record `0 <null id>\t<path>` and then `before`'s records for the path; the null id is zeros of the length of the ids in those records. `git()` takes no stdin, so feed the records with `subprocess.run(["git", "update-index", "-z", "--index-info"], input=..., capture_output=True, text=True)`. It never touches the worktree. Paths in `add` may be folders: ls-files expands them to files.
- docs/tools.md: add a row after the `commit_task` reviewer hold (#1097) row: `| \`commit_task\` checkpoint note, failed commit (#1606, #1625) | With autocommit off, commit_task prints once per call on stderr \`<tasks>: checkpoint, not on the branch: sl autocommit apply --plan P\` after its per-task lines: the SHA is a hidden checkpoint under refs/superlite, and \`autocommit apply\` makes the branch commits. With autocommit on, a commit a pre-commit hook rejects, or a task refused after its \`git add\`, puts each index entry under the task's paths back to its state before the call, so no later commit takes the failed task's files; the worktree keeps them. |`. Quote only text that is literal in commit_task.py (tests/scripts/test_docs_tools_1106.py checks quoted messages against the script); if it refuses the `<tasks>:` prefix, quote `checkpoint, not on the branch: sl autocommit apply --plan` alone.

## lead briefs

**Probe entry:** none (brief texts are module constants and a pure function)

### T2 lead brief commit and wait words · Complexity 2 (O-1) · Est. context 35k
**Owns:** skills/subagent-driven-development/scripts/backlog_brief.py, skills/subagent-driven-development/scripts/fleet_lead.py, tests/scripts/test_lead_brief_commit_wait_1576_1606_1624.py, tests/scripts/test_lead_brief_texts_1245_1246.py
**Components:** 1
**LOC owned:** 45
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 1.5 min (1 component, about 45 LOC, fast tests)
**Covers:** 3, 4
**Consumes:** backlog_brief.FINISH_ORDER (existing) · backlog_brief.WAVE_WAIT (existing) · fleet_lead.plan_brief(plan, worktree, sl) -> str (existing)
**Produces:** backlog_brief.CHECKPOINT_RULE: str (a `.format(sl=...)` template)
**Review Focus:** protocol: `test_plan_brief_names_checkpoint_and_plain_commit` (exact sentence)
**Test code (verbatim):**
```python
# tests/scripts/test_lead_brief_commit_wait_1576_1606_1624.py
import sys
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog_brief as bb  # noqa: E402
import fleet_lead as fl  # noqa: E402

CHECKPOINT = ("autocommit off: commit_task's SHA is a checkpoint, not on the branch: `/s/sl autocommit apply --plan .superlite` "
              "puts every task on the branch before `/s/sl finish`; a run with no plan task ids (a debug run with scope from "
              "main) commits with plain `git commit`")
AD_HOC = ("An ad-hoc check (a repetition loop under load, a one-off `maxapp remote '<command>'` run) gets no background wait "
          "either: run it in the foreground, one Bash call with a timeout of at most 600000 ms each, and split a longer loop "
          "into several such calls.")


def test_finish_order_names_checkpoint_and_plain_commit():
    text = bb.FINISH_ORDER.format(sl="/s/sl")
    assert ("commit_task, autocommit apply and finish end every commit with them; " + CHECKPOINT
            + "), then `/s/sl finish --plan .superlite`") in text
    assert "autocommit off: `/s/sl autocommit apply --plan .superlite` first" not in text


def test_plan_brief_names_checkpoint_and_plain_commit():
    text = fl.plan_brief("p.md", "/r/b", "/s/sl")
    assert ("Commit every task with commit_task on this worktree's branch (" + CHECKPOINT + "). Never push, merge, open a pull "
            "request, bump a version (unless a plan task says to) or ship: main decides the integration after your DONE.") in text


def test_wave_wait_names_ad_hoc_check():
    assert bb.WAVE_WAIT.format(sl="/s/sl").endswith("wait with `fleet wait` or `run_tests --wait`. " + AD_HOC)
    assert AD_HOC in fl.plan_brief("p.md", "/r/b", "/s/sl")
```
In tests/scripts/test_lead_brief_texts_1245_1246.py, `test_plan_brief_lets_a_plan_task_bump` keeps `assert "bump a version or ship" not in text` and its first assert becomes:
```python
    assert ("Never push, merge, open a pull request, bump a version (unless a plan task says to) or ship: "
            "main decides the integration after your DONE.") in text
    assert "Commit every task with commit_task on this worktree's branch (autocommit off: " in text
```
**Steps:** 1 write the tests, 2 run them: FAIL, 3 implement, 4 run: PASS, plus tests/scripts/test_backlog_brief*.py, test_lead_brief*.py, test_fleet_plan_lead_906.py, test_docs_trailers_1218.py with `run_tests --fast`.
**Notes:**
- backlog_brief.py, above FINISH_ORDER: `CHECKPOINT_RULE = ("autocommit off: commit_task's SHA is a checkpoint, not on the branch: \`{sl} autocommit apply --plan .superlite\` " "puts every task on the branch before \`{sl} finish\`; a run with no plan task ids (a debug run with scope from " "main) commits with plain \`git commit\`")  # O(1) (#1606, #1624)`.
- FINISH_ORDER: replace `autocommit off: \`{sl} autocommit apply --plan .superlite\` first` with `" + CHECKPOINT_RULE + "`, so the text runs `...end every commit with them; autocommit off: commit_task's SHA is ... plain \`git commit\`), then \`{sl} finish --plan .superlite\` (it commits...`; the rest keeps its bytes.
- WAVE_WAIT: append `" An ad-hoc check (a repetition loop under load, a one-off \`maxapp remote '<command>'\` run) gets no background wait either: run it in the foreground, one Bash call with a timeout of at most 600000 ms each, and split a longer loop into several such calls."` after `wait with \`fleet wait\` or \`run_tests --wait\`.`
- fleet_lead.plan_brief: the line `"Commit every task with commit_task on this worktree's branch. Never push, ..."` becomes `f"Commit every task with commit_task on this worktree's branch ({bb.CHECKPOINT_RULE.format(sl=sl)}). Never push, merge, open a pull request, bump a version (unless a plan task says to) or ship: main decides the integration after your DONE."`.

## fix tasks from the AI plan pass

**Probe entry:** none (commit_task runs as a CLI in each test's temporary repo; brief texts are constants)

### T3 commit_task restore hardening · Complexity 5 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/commit_task.py, tests/scripts/test_commit_task_restore_1625.py, tests/scripts/test_commit_owns_1505.py
**Components:** 2
**LOC owned:** 140
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4.5 min (2 components, about 140 LOC, fast tests)
**Covers:** 1, 2
**Consumes:** commit_task.index_entries(paths: list[str]) -> dict[str, list[str]] (T1) · commit_task.restore_index(paths: list[str], before: dict[str, list[str]]) -> None (T1)
**Produces:** commit_task.restore_index(paths: list[str], before: dict[str, list[str]], after: dict[str, list[str]], ita: set[str]) -> str | None
**Review Focus:** state: `test_restore_skips_a_path_changed_since_the_add`, `test_intent_to_add_survives_a_rejected_commit`; protocol: `test_note_quotes_a_spaced_plan`
**Test code (contracts):** new file tests/scripts/test_commit_task_restore_1625.py, helpers as in tests/scripts/test_commit_task_checkpoint_unstage_1606_1625.py (read it first):
- `test_failed_hook_keeps_a_staged_t2_file`: ENV_ON, hook `exit 1`, T2 never started; src/b.py (T2's) written and staged before the call, its `git ls-files -s` recorded; src/a.py written; `commit_task T1` exits 1, stdout starts `T1 FAILED: git commit failed`; src/b.py's entry equals the recorded one; src/a.py is not in `git diff --cached --name-only`.
- `test_nothing_to_commit_restores_a_staged_edit`: ENV_ON, tracked src/a.py; write `A = 2`, `git add`, write back the HEAD content; `commit_task T1`: stdout `T1 FAILED: nothing to commit`, src/a.py's index entry is the `A = 2` blob again.
- `test_merge_refusal_restores_the_task_entry`: ENV_ON, a merge in progress (set up as the existing merge-refusal test does) with a foreign staged file; src/a.py staged as `A = 1`, worktree `A = 2`; `commit_task T1` refuses (`a merge or cherry-pick is in progress`), src/a.py's entry is the `A = 1` blob.
- `test_deletion_only_task_keeps_the_index`: ENV_ON, hook `exit 1`, tracked src/a.py removed with `git rm`, unrelated src/c.py staged; `commit_task T1` exits 1; `git diff --cached --name-status` still lists `D src/a.py` and src/c.py.
- `test_intent_to_add_survives_a_rejected_commit`: ENV_ON, hook `exit 1`, new src/a.py added with `git add -N`; `commit_task T1` exits 1; `git status --porcelain -- src/a.py` is ` A src/a.py` again and `git diff --cached --name-only` is empty.
- `test_restore_skips_a_path_changed_since_the_add` (in process, chdir into the repo): `before = index_entries(["src/a.py"])`; `git add` A = 1; `after = index_entries(["src/a.py"])`; then `git add` A = 2 (another writer); `restore_index(["src/a.py"], before, after, set())` returns None and src/a.py's entry stays the A = 2 blob.
- `test_restore_failure_is_reported`: in process, a held `.git/index.lock`: `restore_index` returns a text holding `index.lock`; through the CLI (the pre-commit hook script runs `touch "$(git rev-parse --git-dir)/index.lock"; exit 1`) stderr holds `T1: the index was not put back (` and the call exits 1.
- `test_die_after_add_restores`: in process, monkeypatch `commit_task.autocommit.subject` to raise SystemExit(1); commit_one raises SystemExit and src/a.py is unstaged.
- `test_note_quotes_a_spaced_plan`: autocommit off, plan at `<tmp>/my plan/plan.md`: the stderr note ends `sl autocommit apply --plan '<tmp>/my plan/plan.md'`.
- `test_note_names_the_resolved_plan`: autocommit off, no `--plan`, the plan at the path commit_task resolves without one: the note names that resolved path.
In tests/scripts/test_commit_owns_1505.py, `test_autocommit_nothing_of_its_own_commits_no_staged_file` expects `staged(repo) == ["src/a.py", "tests/test_shared.py"]` and src/a.py's index entry equal before and after the call; nothing else in that file changes.
**Steps:** 1 write the tests, 2 run: FAIL, 3 implement, 4 run: PASS, 5 run tests/scripts/test_commit_*.py with `run_tests --fast`.
**Notes:**
- `restore_index(paths, before, after, ita)`: for each path in `index_entries(paths)` or `before`, put it back only when its current records equal `after`'s (the records right after this call's `git add`; a later writer's change stays); an `ita` path (an intent-to-add entry before the call) gets the removal record and then `git add -N -- <path>` instead of its `before` records. It checks the exit codes of update-index and add -N and returns git's first stderr line, None on success.
- commit_one: after `before`, take `ita` = the paths `git status --porcelain -z --untracked-files=no -- <add>` marks ` A`, run only when some `before` record holds the empty blob id (`git hash-object -t blob --stdin` of empty input); take `after = index_entries(add)` right after the add. Wrap everything from the add to the `sha = git("rev-parse", "HEAD")` line in try/except SystemExit, so an `nt.die` there restores before it re-raises. Every failure return restores first; a restore that returns text adds one stderr line `{tid}: the index was not put back ({text}); staged by this call: {paths}` and the task stays FAILED.
- The note: `shlex.quote(plan_arg if given else a.plan)`, where `given` and `a.plan` are main()'s existing names.

### T4 lead brief route conditions · Complexity 2 (O-1) · Est. context 25k
**Owns:** skills/subagent-driven-development/scripts/backlog_brief.py, tests/scripts/test_lead_brief_commit_wait_1576_1606_1624.py, tests/scripts/test_lead_brief_texts_1245_1246.py
**Components:** 1
**LOC owned:** 20
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 1.5 min (1 component, about 20 LOC, fast tests)
**Covers:** 3
**Consumes:** backlog_brief.CHECKPOINT_RULE: str (T2)
**Produces:** none (a text change)
**Review Focus:** protocol: `test_plan_brief_names_checkpoint_and_plain_commit` with the new CHECKPOINT text
**Test code (verbatim):** in tests/scripts/test_lead_brief_commit_wait_1576_1606_1624.py, CHECKPOINT becomes:
```python
CHECKPOINT = ("with autocommit off, commit_task's SHA is a checkpoint, not on the branch: `/s/sl autocommit apply --plan .superlite` "
              "puts every task on the branch before `/s/sl finish`; a run with no plan task ids (a debug run with scope from "
              "main) commits with plain `git commit` instead of commit_task, with autocommit on or off")
```
and `test_finish_order_names_checkpoint_and_plain_commit` keeps its two asserts; every other line of the file keeps its bytes. In tests/scripts/test_lead_brief_texts_1245_1246.py the assert `"Commit every task with commit_task on this worktree's branch (autocommit off: " in text` becomes `"Commit every task with commit_task on this worktree's branch (with autocommit off, " in text`.
**Steps:** 1 change CHECKPOINT in the test, 2 run: FAIL, 3 change CHECKPOINT_RULE, 4 run: PASS, plus tests/scripts/test_lead_brief*.py and test_backlog_brief*.py.
**Notes:** CHECKPOINT_RULE becomes `"with autocommit off, commit_task's SHA is a checkpoint, not on the branch: \`{sl} autocommit apply --plan .superlite\` puts every task on the branch before \`{sl} finish\`; a run with no plan task ids (a debug run with scope from main) commits with plain \`git commit\` instead of commit_task, with autocommit on or off"`; fleet_lead.py needs no change, since it formats the constant.

## Review Focus

- T1: the restore puts back an entry staged before the call (not a reset to HEAD), covers all three failure returns after the add, and never touches the worktree; stdout bytes stay as the existing tests pin them.
- T2: the brief sentences read as one rule each; FINISH_ORDER's other pinned substrings (`Finish order (#1175): commit every task`, `autocommit trailers --plan .superlite --trailer`, `on that clean tree (none for a \`stamp: none (<why>)\` line), then ship;`) stay.

## Self-review

Spec 1 and 2 map to T1, 3 and 4 to T2; the two tasks share no file and have no edge; each test has a name and an asserted value.
