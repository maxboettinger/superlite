# B352: commit_task's import check notes another task's NotImplementedError stub instead of blocking (#1174)

**Goal:** an import that reaches a planned placeholder of a task that is neither the committing task nor committed (`NotImplementedError` whose message starts with that task's id) prints a non-blocking `import warning` and the commit goes through; the committing task's own stub, a committed task's stub, an unknown id and a message with no task id still block.
**Architecture:** `commit_task.import_errors` gains a keyword `stubs` (task ids whose stub an import may reach). A failure whose error is `NotImplementedError: <id>` (the id a whole word at the start of the message, in `stubs`) becomes a `("stub", file, line, text)` note instead of an error. `commit_one` passes `stubs` = the plan's task ids minus the committing task minus `committed_tasks(a.ledger)` and prints each stub note as `import warning F:L <error> (import reaches <id>'s stub, not blocking)`.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issue #1174 (Expected: "Say an import raises NotImplementedError, its message names a plan task id, and that task is neither the committing task nor already committed. Then the import check warns ('import reaches T5's stub, not blocking') and commits. If the message names the committing task, or no task, it still blocks.")
**Detail:** contracts
**Wave0:** none

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/commit_task.py, docs/tools.md (one sentence in the `commit_task` import check (#1068) row), the new test file tests/scripts/test_commit_task_stub_1174.py. Never edit plan_tools.py, run_tests.py, trees.py, fleet*.py, finish.py, SKILL.md or any other file; other batches own them.
- Task id form is next_tasks' `[A-Z]{1,3}\d+[A-Za-z]?`; the id must start the message right after `NotImplementedError: ` and end at a non-alphanumeric character or the end (`T5`, `T5: register_read ...`, `T5 x` match T5; `T55`, `T5b` never match T5).
- Note text, exact: `import warning <file>:<line> <driver error> (import reaches <id>'s stub, not blocking)`; it prints once per call through the existing gate-notes loop, logs no incident.
- `import_errors` without `stubs` behaves exactly as today (every existing caller and test unchanged).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b352-commit-task-stub-import/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

Ruling: the stub test is the plan's task set minus the committing task minus `committed_tasks(a.ledger)`, read per task inside `commit_one` (a task committed earlier in the same call counts as committed) (lead's ruling).
Ruling: the id must be a whole word at the start of the message; a stub raised with a different exception type (a subclass or `NotImplemented` misuse) still blocks (lead's ruling, the issue's "message starts with a known task id").
Ruling: docs/tools.md and this plan lie outside the brief's file list; no open batch lists them, so B352 edits them and names them in notes.md (lead's ruling).
LAYERS: unit

## Coverage

| Category | State | Basis |
|---|---|---|
| Scope and success criteria | settled | #1174 Expected paragraph; success = the issue's three cases (other pending task: note and commit; own task or no task: block) |
| Domain and data model | n/a | no new data; a new note kind `stub` beside skip, warn, env, venv |
| Persistence and migration | n/a | nothing stored; the ledger is only read |
| Interfaces and contracts | ruled | `import_errors(..., stubs=None)` keyword; CLI flags and stdout lines unchanged; one new stderr line form |
| UI states | n/a | CLI |
| Concurrency and state ownership | ruled | committed set read from the ledger per task, as commit_one does today |
| Error handling and recovery | ruled | own, committed or unknown id, and no id: the existing block text, unchanged |
| Security and privacy | n/a | no new input surface |
| Performance and limits | ruled | one regex per failure, O(failures); no extra process |
| Observability | ruled | the stderr `import warning ... (import reaches Tn's stub, not blocking)` line |
| Testing strategy | ruled | import_errors unit cases plus commit_task end-to-end runs in a tmp git repo (test_commit_pix_v2 helpers) |
| Compatibility | ruled | without `stubs` nothing changes |
| Rollout | n/a | next patch version |
| Research unknowns | n/a | the issue names the lines; the lead read them |

## Main diagram

```mermaid
flowchart LR
  CO["commit_one(tid)"] -->|"stubs = plan ids - tid - committed"| IE["import_errors(files, stubs)"]
  IE --> DRV["IMPORT_DRIVER subprocess"]
  DRV -->|"NotImplementedError: T5 ..."| IE
  IE -->|"T5 in stubs"| NOTE["notes: stub"]
  IE -->|"else"| ERR["errors: block"]
  NOTE --> PRINT["import warning ... (import reaches T5's stub, not blocking)"]
```

## File structure

- skills/subagent-driven-development/scripts/commit_task.py: `import_errors` stub classification, `commit_one` passes `stubs` and prints the note, module docstring names the note (T1).
- docs/tools.md: the `commit_task` import check (#1068) row names the stub note (T1).
- tests/scripts/test_commit_task_stub_1174.py: unit and end-to-end cases (T1).

## Task graph

```mermaid
flowchart LR
  T1[stub note in the import check]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 stub note in the import check :t1, 0, 295s
```

critical path: T1 (4.9 min) · peak width 1 · predicted build 4.9 min · predicted total ≈ 15.4 min

## commit_task import check

**Probe entry:** none (the import check runs inside commit_task on a git repo; covered by named tests)

### T1 stub note in the import check · Complexity 3 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/commit_task.py, docs/tools.md, tests/scripts/test_commit_task_stub_1174.py
**Components:** 1
**LOC owned:** 120
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Produces:** commit_task.import_errors(files, roots=None, root=".", notes=None, stubs=None) -> list[tuple[str, int, str]]
  e.g. pkg/errors.py runs `register_read()` at module level, pkg/reader.py `def register_read(): raise NotImplementedError("T5: register_read is not implemented")`; `import_errors(["pkg/errors.py"], [], root=tmp, notes=n, stubs={"T5"})` -> `[]`, n == `[("stub", "pkg/errors.py", 2, "NotImplementedError: T5: register_read is not implemented (import reaches T5's stub, not blocking)")]`
  e.g. the same with `stubs={"T6"}` -> `[("pkg/errors.py", 2, "NotImplementedError: T5: register_read is not implemented")]`, n == `[]`
**Review Focus:** state, protocol
**Test code (contracts):**
- `test_other_task_stub_is_a_note`: the first e.g. above (pkg/__init__.py empty, errors.py line 1 `from pkg.reader import register_read`, line 2 `register_read()`) -> returns `[]`, notes exactly the one stub tuple.
- `test_bare_id_stub_is_a_note`: reader raises `NotImplementedError("T5")` (plan_tools' Wave 0 form), stubs={"T5"} -> `[]`, note text `NotImplementedError: T5 (import reaches T5's stub, not blocking)`.
- `test_id_not_in_stubs_blocks`: the second e.g. above.
- `test_no_id_blocks`: `NotImplementedError("not yet")` and `NotImplementedError()` each, stubs={"T5"} -> one error tuple each, error text `NotImplementedError: not yet` / `NotImplementedError: `.
- `test_id_prefix_must_be_whole`: messages `T55: x` and `T5b` with stubs={"T5"} -> error tuples, no note.
- `test_without_stubs_unchanged`: the first e.g. without `stubs` -> the error tuple, notes `[]`.
- `test_commit_other_pending_stub_commits`: `repo_with(tmp_path, task(1, ["pkg/errors.py"]), task(5, ["pkg/reader.py"]))`; pkg/__init__.py and the stub reader.py committed in the base; T1 writes errors.py as above; `commit(repo, "T1")` -> exit 0, stdout has `T1 ` and a sha, stderr has exactly once `import warning pkg/errors.py:2 NotImplementedError: T5: register_read is not implemented (import reaches T5's stub, not blocking)`.
- `test_commit_committed_stub_blocks`: same repo, the ledger (`.superlite/progress.md` as test_commit_pix_v2's runs use it) holds `- commit T5 abcdef1234 t5` -> exit 1, stdout `import pkg/errors.py:2 NotImplementedError: T5: ...`, `T1 FAILED`.
- `test_commit_own_stub_blocks`: T5 owns pkg/reader.py and pkg/user.py; reader.py is the stub (base), T5 writes user.py importing and calling register_read at module level; `commit(repo, "T5")` -> exit 1, `T5 FAILED`, no `stub, not blocking` line.
- `test_docs_tools_names_stub_note`: docs/tools.md's `commit_task` import check (#1068) row contains `(import reaches Tn's stub, not blocking)`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** Classify in `import_errors`' result loop before the ModuleNotFoundError branches: `re.match(r"NotImplementedError: ([A-Z]{1,3}\d+[A-Za-z]?)(?![A-Za-z0-9])", f["error"])`, id in `stubs` -> notes append, continue. In `commit_one` (~1098) pass `stubs={t for t in info if t != tid and t not in done}` and add `elif kind == "stub": print(f"import warning {f}:{line} {msg}", file=sys.stderr)` before the final `else` of the gate loop. Add one clause to the module docstring's import-check sentence (line ~41) and one sentence mid-row to docs/tools.md row 26, never at the row's end (test_docs_* files pin row ends; run them). Use the helpers of tests/scripts/test_commit_pix_v2.py and test_run_scripts.py as tests/scripts/test_commit_import_gate_471.py does; read how test_commit_pix_v2 names the ledger before writing the committed case.

## Review Focus

Package type: CLI (commit_task). Categories: state (which ids count as pending: committing task, committed ledger, same-call commits), protocol (the note's exact stderr form, block text unchanged). Specific risks: a prefix match letting `T55` pass for T5; a committed task's still-raising stub slipping through; the new note kind falling into the optional-dependency `else` branch; `stubs` default changing existing callers.

## Self-review

The issue's Expected cases map to T1's named tests (other pending task, committed task, own task, no id). One task, no parallel sharing; LAYERS unit only (scripts and tests).
