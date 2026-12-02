# B427: autocommit apply from the final tree, conventional archive subject, plan lint fixes (#1375, #1380)

**Goal:** `sl autocommit apply` never commits an intermediate checkpoint tree when the squash is skipped; finish's archive subject follows a conventional-commit convention; plan lint accepts Consumes of existing code, names both fixes, honours `**Coverage:** off` for SPEC lines, names the MISSED TARGET parts; a task's own `**Commit:**` wins; Global constraints edited after build_prime reach primed workers.
**Architecture:** changes inside autocommit.py (apply chain, subject template), finish.py (archive subject), plan_tools.py and shape.py (lint), build_prime.py and task.py (constraints digest), plus docs; each behaviour has its own issue-numbered test file.
**Tech stack:** Python 3.10+ scripts, pytest through `sl run_tests`, git plumbing.
**Spec:** .superlite/design.md (sections 1-9; research .superlite/research/R1.md to R5.md)
**Detail:** contracts
**Target-min:** 11
**Wave0:** none
**Worktree:** none
**Coverage:** off
**Max chars:** 40000
**Ticket:** B427

## Global constraints

- Edit only your task's Owns. Never touch files other batches hold: tests/scripts/test_batch_cost_680.py, docs/fleet.md, pyproject.toml, hooks/rewrite-test-runs, skills/subagent-driven-development/SKILL.md, and these scripts in skills/subagent-driven-development/scripts/: fleet.py, fleet_io.py, fleet_roles.py, fleet_placement.py, backlog_brief.py, backlog_run.py, findings.py, pt_review.py, mutate.py, run_tests.py, testcmd.py, guard_judge.py, worktree.py.
- An existing test outside your Owns whose verdict your change flips: stop and report NEEDS_CONTEXT with the test, the command and both verdicts.
- Every new or changed code line keeps the trailing `# O(...)` complexity comment where its neighbours in that file carry one (autocommit.py carries none).
- Python 3.10 compatible; `uv run ty check <each file you changed>` passes (the unit layer runs ty).
- Local runs: your task's test files only, through `sl run_tests --fast <paths> --task Tn --background` and its `wait:` line. Never the full suite.
- This repository is public: no hostnames and no names or paths of other projects in code, comments, tests or commit messages. No version edits.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b427-plan-autocommit-lint/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

LAYERS: unit, headless

## Design

The design is .superlite/design.md; these rulings bind the tasks.

Ruling: when the squash is skipped, a file several tasks touched goes with the first task (in first-seen order) that touched it, at its final content; a later task left with no file is skipped with the B63 line (because every commit then holds each file at its base or final content and the last tree equals the final tree by construction; cost if wrong: that file's history credits the first task).
Ruling: `--no-squash` keeps one commit per checkpoint (an explicit request for intermediate commits).
Ruling: conventional = the subject template starts with a type, optional scope, optional `!`, then `: `, or a commitlint config at the git root; no git-log sniffing (this repository's own log is mixed and must keep `Archive run`).
Ruling: `Task.consumes` drops `none`, `none (...)`, `X (existing)`, `X (exists)` and `existing X` entries, so every reader skips them in one place; predict no longer charges a read for them (cost: slightly lower forecasts for such tasks).
Ruling: `**Coverage:** off` in the plan header or the spec silences the `SPEC section ... has no task` lines (writing-plans says it "skips the coverage check"); `spec not found` stays.
Ruling: the MISSED TARGET line appends its parts; the gantt stays build-only and the tail itself (predict.py) is unchanged.
Ruling: a task's own `**Commit:**` template wins over the header's, extending B277's Ticket rule.
Ruling: the constraints digest lives in `<run folder>/prime-constraints.sha256` beside prime.md; no digest or no prime means never stale.
Ruling: plan_tools edits (T4 then T5) and autocommit edits (T1 then T5) are serialised by edges; T3's digest is consumed for real by T5's lint test.

## Main diagram

```mermaid
flowchart LR
  CK["checkpoints.json + refs/superlite"] --> AP["autocommit.apply"]
  AP -->|"squash skipped"| FT["per task from the final tree"]
  ST["autocommit.subject_template"] --> AP
  ST --> FI["finish.archive_subject"]
  PL["plan.md"] --> LT["plan_tools lint"]
  LT --> SH["shape.example_issues"]
  BP["build_prime"] -->|"prime-constraints.sha256"| PS["build_prime.prime_stale"]
  PS --> LT
  PS --> TK["sl task Tn"]
```

## File structure

- skills/subagent-driven-development/scripts/autocommit.py: apply chain from the final tree (T1); task-level Commit template (T5).
- skills/subagent-driven-development/scripts/finish.py: archive subject (T2).
- skills/subagent-driven-development/scripts/build_prime.py, task.py: constraints digest, stale check, current constraints in `sl task` (T3).
- skills/subagent-driven-development/scripts/plan_tools.py, shape.py: Consumes filter, messages, Coverage off, MISSED TARGET parts (T4); per-task COMMIT lint, PRIME warning (T5).
- docs/tools.md, skills/writing-plans/task-template.md: docs (T6).

## Task graph

```mermaid
flowchart LR
  T1[apply from final tree]
  T2[archive subject]
  T3[prime constraints digest]
  T4[lint consumes coverage target]
  T5[task commit and prime lint]
  T6[docs]
  %% taskgraph
  T1 --> T5
  T3 --> T5
  T4 --> T5
  T1 --> T6
  T2 --> T6
  T5 --> T6
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T4 Consumes of existing code both fixes :t4, 0, 714s
  T5 task-level Commit template and PRIME :t5, 714, 711s
  T6 docs for apply archive subject lint a :t6, 1425, 748s
  section lane 2
  T3 Global constraints digest and stale p :t3, 0, 705s
  section lane 3
  T1 apply from the final tree when the sq :t1, 0, 669s
  section lane 4
  T2 conventional archive commit subject :t2, 0, 663s
```

critical path: T4 → T5 → T6 (36.2 min) · peak width 4 · predicted build 36.2 min · predicted total ≈ 54.7 min (target ✗ 11.0)

## Autocommit

### T1 apply from the final tree when the squash is skipped · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/autocommit.py, tests/scripts/test_autocommit_squash.py, tests/scripts/test_autocommit_final_tree_1375.py
**Covers:** 1
**Components:** 1
**LOC owned:** 130
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 3.5 min (1 component, about 130 LOC, fast tests)
**Consumes:** none
**Produces:** none
**Review Focus:** state: no commit apply writes holds an intermediate checkpoint version of any file; HEAD's tree equals the newest checkpoint's tree; `--no-squash` output unchanged; the hook temp index sees each commit's tree.
**Test code:** in tests/scripts/test_autocommit_final_tree_1375.py (reuse `cp`, `subjects` from test_autocommit_squash.py and `make_repo`, `git`, `run`, `write` from test_autocommit.py; `cp` titles T1 "parser", T2 "lexer"):
- `test_interleave_commits_each_task_from_final_tree`: checkpoints T1 {s.py "1\n", a.py "a\n"}, T2 {s.py "2\n", b.py "b\n"}, T1 {s.py "3\n"}; `autocommit apply` exits 0; `subjects(repo, base) == ["T2: lexer", "T1: parser"]`; `git show HEAD~1:s.py == "3"`, `HEAD~1:a.py == "a"`, `git ls-tree --name-only HEAD~1` has no b.py; `HEAD:b.py == "b"`; HEAD's tree equals the newest checkpoint's tree; stdout has `tasks interleave on s.py: each task committed from the final tree`.
- `test_interleave_hook_never_sees_intermediate`: an executable `.git/hooks/pre-commit` that exits 1 when `git show :s.py` prints `1` or `2`; same checkpoints; apply exits 0 with 2 commits.
- `test_interleave_task_without_files_left_is_skipped`: T1 {s.py "1\n"}, T2 {s.py "2\n"}, T1 {a.py "a\n"}; apply exits 0; `subjects == ["T1: parser"]`; `HEAD:s.py == "2"`, `HEAD:a.py == "a"`; stdout has `apply: skipped` and `lexer`.
- `test_no_squash_interleave_keeps_checkpoints`: the first test's checkpoints with `--no-squash`: 3 commits, `HEAD~2:s.py == "1"`.
In tests/scripts/test_autocommit_squash.py: `test_squash_falls_back_on_interleave` and `test_squash_falls_back_on_plan_interleave` assert the new behaviour (1 commit, subject `T1: parser`, `HEAD:s.py == "3"` resp. `"2"`, the new note, `apply: skipped`); every other test there unchanged.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS.
**Notes:** apply (autocommit.py around 640-660): when `squash` and the per-task squash is skipped (`interleaved_file` hit, or the group chain's final tree differs from the checkpoint chain's), build the chain from `squash_entries(entries)` with each group's files deduplicated in order (a file goes to the first group that has it; drop groups with no file left only through the existing B63 skip loop) and each group's content read from the newest entry's sha (`replay_tree(parent, {**g, "files": deduped, "sha": entries[-1]["sha"]})`, also when HEAD moved). Note text: `tasks interleave on <file>: each task committed from the final tree`, printed where the old `squash skipped: ...` note was. The hook pass, trailers, subjects, `edited_since`, update-ref and reset stay as they are.

### T2 conventional archive commit subject · Complexity 2 (O-1) · Est. context 35k
**Owns:** skills/subagent-driven-development/scripts/finish.py, tests/scripts/test_finish_archive_subject_1375.py
**Covers:** 2
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 2.5 min (1 component, about 110 LOC, fast tests)
**Consumes:** none
**Produces:** finish.archive_subject(plan: str, root: Path, stem: str) -> str
  e.g. archive_subject(plan with header `**Commit:** fix(x): {ticket} {title}`, root, "p-20261202-ab12cd34") -> "chore(superlite): archive run p-20261202-ab12cd34"
  e.g. archive_subject(plan without a Commit header, root without test-cmd.json commit_subject or commitlint config, "p") -> "Archive run p: plan, build report and ledger"
**Review Focus:** file: package.json that is not JSON or has no `commitlint` key is no signal; protocol: the subject used by `commit_archives` is `archive_subject(...)`; this repository's own plans (no Commit header) keep `Archive run`.
**Test code:** tests/scripts/test_finish_archive_subject_1375.py, each in a `git init` tmp repo:
- `test_conventional_template_gives_chore_subject`: header `**Commit:** fix(x): {ticket} {title}` -> `chore(superlite): archive run p`; header `**Commit:** {type}({scope}): {title}` -> the same; header `**Commit:** feat!: {title}` -> the same.
- `test_testcmd_commit_subject_counts`: no header, `.superlite/test-cmd.json` `{"commit_subject": "chore: {tid} {title}"}` -> `chore(superlite): archive run p`.
- `test_commitlint_config_counts`: no template; each of `.commitlintrc`, `.commitlintrc.json`, `commitlint.config.js` at the root -> chore subject; `package.json` `{"commitlint": {}}` -> chore subject.
- `test_plain_repo_keeps_archive_subject`: no template, `package.json` `{"name": "x"}`, a `package.json` holding `not json` -> `Archive run p: plan, build report and ledger`; template `{ticket} {tid}: {title}` and template `Fix: {title}` -> the same.
- `test_commit_archives_uses_conventional_subject`: a repo with a commitlint config and a run to archive: `git log -1 --format=%s` after finish's archive commit starts with `chore(superlite): archive run `.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS.
**Notes:** template = `autocommit.subject_template(plan, root)` (it returns DEFAULT_SUBJECT when nothing is set); conventional regex `^(?:\{type\}|[a-z]+)(?:\([^)]*\))?!?: `. `archive_lines` (finish.py around 795) passes `archive_subject(plan_path, root, stem)` to `commit_archives` instead of the fixed f-string. tests/scripts/test_finish_archive_commit_1175.py and test_commit_trailers_claims_1218.py keep passing unchanged.

## Prime

### T3 Global constraints digest and stale prime · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/build_prime.py, skills/subagent-driven-development/scripts/task.py, tests/scripts/test_prime_stale_1380.py
**Covers:** 8
**Components:** 2
**LOC owned:** 120
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 3 min (2 components, about 120 LOC, fast tests)
**Consumes:** none
**Produces:** build_prime.constraints_digest(plan: plan_tools.Plan) -> str · build_prime.prime_stale(plan_path: str) -> bool
  e.g. constraints_digest(plan) -> hashlib.sha256("\n".join(wave0.constraint_lines(plan)).encode()).hexdigest()
  e.g. prime_stale(plan) right after `build_prime --plan plan` -> False
  e.g. prime_stale(plan) after a Global constraints line of the plan changed -> True
  e.g. prime_stale(plan) with no prime.md or no prime-constraints.sha256 in state.plan_dir(plan) -> False
**Review Focus:** state: the digest is written whenever prime.md (or prime-haiku.md) is written, to `out.parent / "prime-constraints.sha256"`; an unreadable plan or file makes prime_stale False, never an exception; `sl task Tn` output without a constraints change is byte-identical to today's.
**Test code:** tests/scripts/test_prime_stale_1380.py, a tmp run with a two-task plan holding a `## Global constraints` section with `- keep a.py`:
- `test_build_prime_writes_digest`: after `build_prime --plan P`, `state.plan_dir(P)/prime-constraints.sha256` holds `constraints_digest(Plan.load(P))` (one line).
- `test_prime_stale_after_constraint_edit`: False after build_prime; True after `- keep a.py` becomes `- drop a.py from T2`; False again after build_prime reruns.
- `test_prime_stale_without_prime`: False with no prime.md; False with prime.md but no digest file.
- `test_task_prints_current_constraints_when_stale`: after the edit, `sl task T2 --plan P` stdout has the line `Global constraints changed after your prime was built; this section is current and wins over your prime's.` and `- drop a.py from T2`; before the edit it has neither (the pointer line instead).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS.
**Notes:** task.py main: `constraints = a.constraints or build_prime.prime_stale(plan_path)`; when stale and not `--constraints`, the note line goes right under the `## Global constraints` heading render writes. Import build_prime lazily inside main.

## Lint

### T4 Consumes of existing code, both fixes, Coverage off, MISSED TARGET parts · Complexity 4 (O-1) · Est. context 55k
**Owns:** skills/subagent-driven-development/scripts/plan_tools.py, skills/subagent-driven-development/scripts/shape.py, tests/scripts/test_lint_consumes_existing_1380.py, tests/scripts/test_lint_pix_v2.py, tests/scripts/test_shape.py, tests/scripts/test_plan_tools.py
**Covers:** 3, 4, 5, 6
**Components:** 2
**LOC owned:** 150
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 4 min (2 components, about 150 LOC, fast tests)
**Consumes:** none
**Produces:** none
**Review Focus:** encoding: `none` matches only as a whole first word (`nonetheless(x)` stays a call), case-insensitive; `(existing)`/`(exists)` only as the trailing parenthesis; `Foo(existing: int)` stays a call. state: a plan whose Consumes are all such entries gets no seam, stub, EXAMPLE or EDGE.
**Test code:** tests/scripts/test_lint_consumes_existing_1380.py, plans written to tmp files and linted through `plan_tools lint --plan P`:
- `test_existing_marker_accepted`: T2 `**Consumes:** load(path: str) -> dict (existing)` and a second plan with `**Consumes:** existing load(path: str) -> dict` and one with `(exists)`: no `no Produces line defines it` line; `Plan.load(P).by_id["T2"].consumes == []`.
- `test_none_with_reason_accepted`: `**Consumes:** none (reads only the plan file)` and `**Consumes:** None`: no Consumes issue, `consumes == []`.
- `test_unknown_consumes_names_both_fixes`: `**Consumes:** missing_fn(x: int) -> int` with no producer: the issue line has `no Produces line defines it` and `(existing)` and `drop the entry`.
- `test_example_names_both_fixes`: consumer of a producer whose Produces has no `e.g.`: the EXAMPLE line has `add e.g. lines under T1's Produces` and `mark it (existing)`; with the producer frozen it still has `-->|hard|` and `mark it (existing)`.
- `test_coverage_off_silences_spec_lines`: spec with `## Uncovered part`, plan header `**Coverage:** off`, lint `--spec`: no `SPEC section` line; without the header the line is there; spec holding `**Coverage:** off`: no line; a missing spec path still gives `spec not found`.
- `test_missed_target_names_parts`: a plan over its `**Target-min:**`: the MISSED TARGET line ends `(build B + tail T min; the gantt draws the build only)` with B = rep build_min and T = rep tail_min to one decimal.
Update the pins in test_lint_pix_v2.py (around 58, 64), test_shape.py (around 53) and test_plan_tools.py (MISSED TARGET around 297) to the new texts; nothing else in them.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS.
**Notes:**
- `Task.consumes` (plan_tools.py around 313) drops an item matching `^none\b` (case-insensitive), `\((?:existing|exists)\)\s*$` or `^existing\s`.
- Consumes issue (around 3025): `{t.id} consumes {name}{where}, but no Produces line defines it; name it on a task's Produces line, mark code that exists before the run (existing), or drop the entry`.
- shape.py `example_issues` (around 85-87): non-frozen suffix ` (add e.g. lines under {pid}'s Produces, or drop this Consumes entry or mark it (existing) when {cid} uses only code that exists before the run)`; frozen: the hard-edge hint ends `, or drop this Consumes entry or mark it (existing) when {cid} uses only code that exists before the run)`.
- SPEC coverage block (around 3174-3195): compute `off = coverage_off(plan.text) or coverage_off(spec text)` once; skip the `spec_gaps` lines and the coverage table check when off.
- MISSED TARGET (around 3149): append ` (build {rep['build_min']:.1f} + tail {rep['tail_min']:.1f} min; the gantt draws the build only)` after the critical path.

### T5 task-level Commit template and PRIME lint warning · Complexity 3 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/autocommit.py, skills/subagent-driven-development/scripts/plan_tools.py, tests/scripts/test_commit_subject_task_1380.py, tests/scripts/test_lint_prime_stale_1380.py
**Covers:** 7, 8
**Components:** 2
**LOC owned:** 140
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 3.5 min (2 components, about 140 LOC, fast tests)
**Consumes:** build_prime.prime_stale(plan_path: str) -> bool (T3)
**Produces:** autocommit.subject_template(plan, root=None, info=None) -> str
**Review Focus:** protocol: commit_task (autocommit.message) and `autocommit apply` (entry_subjects) both use the task's own template; a task without a Commit field keeps the header template, test-cmd.json and default order unchanged (test_commit_subject_911.py green); the PRIME warning never fires without a prime or digest.
**Test code:**
tests/scripts/test_commit_subject_task_1380.py:
- `test_task_commit_wins`: header `**Commit:** fix(x): {ticket} {title}`, T2 `**Commit:** perf(x): {ticket} {title}`, header Ticket `K-1`: `autocommit.subject("T2", "speed", plan)` == `perf(x): K-1 speed`; `subject("T1", "base", plan)` == `fix(x): K-1 base`.
- `test_task_commit_without_header`: no header Commit, T1 `**Commit:** chore: {title}` -> `chore: base`; T2 without one -> `T2: speed` (default, no ticket).
- `test_apply_uses_task_commit`: a checkpoint of T2 in a tmp repo and `autocommit apply`: `git log -1 --format=%s` == `perf(x): K-1 speed`.
- `test_lint_commit_per_task`: T2 `**Commit:** {type}: {title}` and T2 has no `**Type:**`: lint prints a `COMMIT:` warning naming T2 and `type`; T1 (header template without fields) gets none.
tests/scripts/test_lint_prime_stale_1380.py:
- `test_lint_warns_stale_prime`: build_prime the plan, change a Global constraints line, lint: a line starting `WARNING: PRIME: Global constraints changed since build_prime` that names `build_prime --plan` and `sl task`; before the change and without a prime: no PRIME line.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS.
**Notes:** `subject_template(plan, root=None, info=None)`: `task_value(info, "commit")` first when info is given, then header Commit, test-cmd.json, DEFAULT_SUBJECT; `subject` passes `tasks.get(tid)`; `entry_subjects` resolves the template per entry. `plan_tools.subject_warnings` checks each task's fields against its own template. PRIME warning text: `WARNING: PRIME: Global constraints changed since build_prime wrote prime.md; run build_prime --plan <plan> again and tell each primed worker to re-read it (sl task Tn prints the current constraints meanwhile)`, added next to the `subject_warnings` call in lint (around 3074).

## Docs

### T6 docs for apply, archive subject, lint and task · Complexity 2 (O-1) · Est. context 35k
**Owns:** docs/tools.md, skills/writing-plans/task-template.md, tests/scripts/test_docs_b427.py
**Covers:** 9
**Components:** 1
**LOC owned:** 40
**Tests:** fast cmd=uv run --group dev python -m pytest -q -p no:cacheprovider -n 4 tests/scripts/test_docs_b427.py tests/scripts -k "docs or tools"
**Model:** sonnet
**Kind:** prose
**Est. time:** 3 min (1 component, about 40 LOC, prose)
**Consumes:** none
**Produces:** none
**Review Focus:** each added clause matches the code's message text; no existing docs pin turns red; rows keep their pinned ends.
**Test code:** tests/scripts/test_docs_b427.py pins: the docs/tools.md autocommit row says tasks that interleave are committed from the final tree (`each task committed from the final tree`) and `--no-squash` keeps checkpoints; the finish row (or the autocommit row when finish has none) names `chore(superlite): archive run`; the plan_tools lint row names `(existing)`, `**Coverage:** off` and `PRIME:`; the task row says a stale prime makes `sl task` print the current Global constraints; task-template.md's Consumes/Produces row names `(existing)` and `none (why)`, its Ticket row says a task's own `**Commit:**` wins over the header's.
**Steps:** 1 failing test, 2 run: FAIL, 3 edit the docs, 4 run: PASS.
**Notes:** add clauses; never reword or move a pinned phrase (tests/scripts/test_docs_*.py pin many row texts and row ends). Quote messages exactly as T1-T5 print them (read the committed code).

## Review Focus

Package scripts (CLI over git and plan files): protocol, state, file, encoding. Risks: a hook seeing an intermediate tree; a subject template regex that flags a non-conventional template; Consumes filters that swallow a real call; a stale-prime false positive on a fresh run.
**Probe entry:** none (apply and finish write git history; lint and task are covered by the named tests)

## Self-review

Coverage: design sections 1-9 each map to a task (Covers). Placeholders: none. Graph: T1 and T5 share autocommit.py, T4 and T5 share plan_tools.py (edges); T3 -> T5 is an execution dependency (the PRIME test runs build_prime); docs wait for the code. Each task has Components, LOC owned, Tests, Model.
