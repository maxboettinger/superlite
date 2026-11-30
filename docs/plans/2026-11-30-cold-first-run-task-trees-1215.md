# B368: the first run in a fresh task or worker tree is priced as a cold build (#1215)

**Goal:** a `run_tests --background` run that is the first in a task tree or a worker tree that does not exist yet, on a compiled stack, gets a predicted length (and so a `--wait` length and timed-out text) that prices the cold build, with a stderr line of the same form as a mutation tree's.
**Architecture:** run_tests' `start_background` asks a new `cold_tree(a)` (mutation tree: no `- tests` line in its ledger; task or worker tree: its folder `.superlite/trees/<key>` does not exist yet; both only on an isolated stack) before it spawns the child, and `write_run_meta` multiplies the predicted length by the factor and names the tree kind.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issue #1215 (Expected: "The first run in a fresh task or worker tree (no `- tests` ledger line for it yet) on an isolated compiled stack is priced at warm x `predict.cold_factor`, with the same stderr line as a mutation tree"); measurement in Design below.
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_cold_trees_1215.py, plus docs/tools.md and skills/subagent-driven-development/scripts/predict.py (one docstring sentence; no open batch lists either). No other file.
- `predicted_from` text of a cold-priced run: `f"{source} x {cold:g}, first build in a fresh {kind} tree"`, kind one of `mutation`, `task`, `worker`.
- Stderr line of a cold-priced background start: `f"run_tests: first run in a fresh {kind} tree builds from scratch: predicted {predicted:.0f} s ({source})"` where `source` is the cold `predicted_from` text. The mutation tree's texts stay byte-identical (tests/scripts/test_run_tests_cold_1205.py and test_docs_cold_1205.py pin them).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b368-cold-first-run-task-trees/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Measured on this Mac (Swift 6.4.2, Xcode 27.2; a 150-file SwiftPM library with one test target; test-cmd.json `swift test`, `isolate` true; `sl run_tests --fast` through a clean env): the first run in each fresh tree kind costs the same build work. CPU (user + sys) of the first run: task tree 20.5 and 19.9 s, worker tree 21.8 and 18.1 s, mutation tree (`sl mutate start`) 20.4 and 19.4 s; of the second run in the same tree: task 2.1 and 1.6 s, worker 2.0 and 1.7 s, mutation 1.6 and 3.0 s. Wall time was noisy (machine load 15 to 27 on 18 cores from other leads' builds): first runs task 14.1, 13.0, 10.9 s, worker 110.1, 31.3, 7.7 s, mutation 12.1, 21.7, 19.3 s; second runs task 4.3, 4.3, 1.9 s, worker 4.2, 8.6, 3.8 s. A task or worker tree builds in its own `<tree>/.build` exactly like a mutation tree, so its first run shows the same cold gap: the issue's condition holds, and the factor extends to them.

The ledger is shared: a task or worker tree links `.superlite` to the run root's, and a `- tests` line names no tree, so "no `- tests` line for the tree yet" cannot be read. A tree is fresh when its folder `trees.tree_path(".", key)` does not exist when the background run starts: the child creates it, so `cold_tree(a)` runs before the spawn. A reaped or dropped tree (committed task, stopped worker, `trees clean`) builds from scratch again and is priced cold again.

The key follows the child's choice in `run()`: `a.task` when set (any mode: `--fast`, `--full`, `--affected`, a `**Tests:** cmd=`), else the worker tree name `worker_tree_name(worker=a.worker)` (a fleet worker's id, else `--worker NAME`) only when `--fast` paths were given; a lead's or a plain run without `--task` builds in the run root and is never cold. A mutation tree keeps its own rule (its ledger), checked first.

Ruling: measured (Swift 6.4.2, 150-file package): the first run in a fresh task or worker tree costs the same CPU as in a fresh mutation tree (18 to 22 s against 1.6 to 3.0 s warm in every kind), so `predict.cold_factor` (default 2.2 from #1178) prices all three; the default stays 2.2, since this small package's ratio (about 10x CPU) is a size effect and #1178's real app measured 2.2 (lead's ruling).
Ruling: [scope] a task or worker tree is fresh when its folder `.superlite/trees/<key>` does not exist when the `--background` run starts, not by a `- tests` ledger line as #1215 words it: the tree's `.superlite` links to the run's shared ledger, whose lines name no tree; a reaped tree builds from scratch again and is priced cold again (lead's ruling).
Ruling: the stderr line and `predicted_from` keep the mutation tree's form and name the tree kind (`fresh task tree`, `fresh worker tree`); the mutation texts stay unchanged (lead's ruling).
Ruling: a worker tree is priced cold only for `--fast` paths: a worker's `--affected` run may select no paths and then runs in the run root (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  SB["start_background(a, argv)"] --> CT["cold_tree(a): kind and factor, before the spawn"]
  CT --> MT{"a.mutate?"}
  MT -->|yes| TH["tree_has_run(mutation tree)"]
  MT -->|no| TP["trees.tree_path(root, task or worker key) exists?"]
  CT --> CF["predict.cold_factor(config)"]
  SB --> SP["spawn the child: prepares the tree"]
  SB --> WM["write_run_meta(..., cold, kind)"]
  WM --> META["summary .meta: predicted, predicted_from"]
  META --> WAIT["run_tests --wait: wait length, timed-out text"]
```

## File structure

- skills/subagent-driven-development/scripts/run_tests.py: `cold_tree(a)` replaces `mutation_cold_factor(a)`, `write_run_meta(..., cold, kind)`, the stderr line, a docstring sentence (T1).
- tests/scripts/test_run_tests_cold_trees_1215.py: T1's tests, the docs pin included.
- skills/subagent-driven-development/scripts/predict.py: `cold_factor` docstring names task and worker trees (T1).
- docs/tools.md: one new row after the `run_tests` mutation tree row (T1).

## Task graph

```mermaid
flowchart LR
  T1[cold pricing for fresh task and worker trees]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 cold pricing for fresh task and worke :t1, 0, 243s
```

critical path: T1 (4.0 min) · peak width 1 · predicted build 4.0 min · predicted total ≈ 12.5 min

## run_tests

**Probe entry:** `sl run_tests --fast src/b.py --task T1 --background` in a project whose test-cmd.json is `{"language": "swift", "isolate": true, "run_min": 5, ...}` and that has no `.superlite/trees/T1` yet.

### T1 cold pricing for fresh task and worker trees · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_cold_trees_1215.py, skills/subagent-driven-development/scripts/predict.py, docs/tools.md
**Components:** 2
**LOC owned:** 120
**Tests:** fast
**Model:** sonnet
**Est. time:** 4 min (2 components, about 120 LOC, fast tests)
**Consumes:** none
**Produces:** run_tests.cold_tree(a) -> tuple · run_tests.write_run_meta(mine, started: float, mode: str, limit: float, root, cold: float = 1.0, kind: str = "mutation") -> tuple
  e.g. run_tests.cold_tree(argparse.Namespace(mutate=None, task=None, worker=None, fast=None)) -> (1.0, None)
**Review Focus:** `test_first_background_run_in_task_tree_is_priced_cold`: meta predicted 660 and the task tree stderr line; `test_second_run_in_task_tree_is_priced_warm`: an existing tree keeps 300; the factor is read before the spawn (a child that creates the tree first must not turn a cold run warm)
**Test code (contracts):** tests/scripts/test_run_tests_cold_trees_1215.py; import `repo`, `go` from `test_run_tests_mutate_1178` and `with_config` from `test_run_tests_cold_1205` (as those files import their helpers). `repo(tmp_path)` gives `x, tree, plan`: a git project on a swift `isolate` stack whose plan has T1 owning `src/a.py`; `go` runs with a fleet env of package reviewer W3. Helper `bg(x, *args)`: `cp = go(x, x, plan, "--fast", "src/b.py", *args, "--background")`, assert exit 0, summary = the path after `summary: ` in `cp.out`, then `go(x, x, plan, "--wait", str(summary))` exits 0; returns `(cp, json.loads(summary.with_suffix(".meta").read_text()))`.
- `test_first_background_run_in_task_tree_is_priced_cold`: `with_config(x, run_min=5)`, `bg(x, "--task", "T1")`: meta `predicted` approx 660, `predicted_from == "run_min in test-cmd.json x 2.2, first build in a fresh task tree"`, `cp.err` holds `run_tests: first run in a fresh task tree builds from scratch: predicted 660 s (run_min in test-cmd.json x 2.2, first build in a fresh task tree)`.
- `test_second_run_in_task_tree_is_priced_warm`: after one `bg(x, "--task", "T1")`, `x/.superlite/trees/T1` exists; a second `bg(x, "--task", "T1")`: `predicted` approx 300, `predicted_from == "run_min in test-cmd.json"`, `"builds from scratch" not in cp.err`.
- `test_dropped_task_tree_is_priced_cold_again`: first `bg(x, "--task", "T1")`, then `trees.drop(x, "T1")` (import `trees` from the scripts folder; run it with cwd x or pass the root as the module expects), then `bg(x, "--task", "T1")`: `predicted` approx 660.
- `test_first_worker_tree_run_is_priced_cold`: `bg(x)` (fleet env W3, `--fast` paths, no --task): `predicted` approx 660, `predicted_from == "run_min in test-cmd.json x 2.2, first build in a fresh worker tree"`, `cp.err` holds `run_tests: first run in a fresh worker tree builds from scratch: predicted 660 s`; a second `bg(x)`: approx 300.
- `test_worker_flag_tree_is_priced_cold`: same as above with `bg(x, "--worker", "rev-T9")` under an env without `SUPERLITE_FLEET_*` (build it like `fleet_env` minus those keys, `SUPERLITE_STATE_DIR` kept): approx 660 and `fresh worker tree`; and the env-free `go` with `--fast src/b.py --background` and no `--worker` (a run in the run root): approx 300, `"builds from scratch" not in cp.err`.
- `test_task_cold_factor_from_test_cmd_json`: `with_config(x, run_min=5, cold_factor=3)`, `bg(x, "--task", "T1")`: approx 900, `predicted_from == "run_min in test-cmd.json x 3, first build in a fresh task tree"`.
- `test_non_isolated_stack_task_tree_is_priced_warm`: `with_config(x, run_min=5, isolate=False)`, `bg(x, "--task", "T1")`: approx 300, `"builds from scratch" not in cp.err`.
- `test_write_run_meta_names_the_tree_kind` (monkeypatch `run_tests.predicted_length` to `(300.0, "median of 4 ledger runs")`): `write_run_meta(tmp/"s.json", 1.0, "fast", 3600.0, tmp, 2.2, "task")` returns `(approx 660.0, "median of 4 ledger runs x 2.2, first build in a fresh task tree")`; without `kind` it ends `first build in a fresh mutation tree`.
- `test_cold_tree_plain_runs` (unit, `argparse.Namespace`, cwd a tmp git project via monkeypatch.chdir set up with `repo`): no mutate, task, worker or fast -> `(1.0, None)`; `task="T1"` with no tree -> `(2.2, "task")`; after creating `x/.superlite/trees/T1` -> `(1.0, None)`.
- `test_tools_row_names_task_and_worker_trees`: docs/tools.md holds exactly one row starting `| \`run_tests\` cold task and worker trees (#1215) |`, it comes after the row starting `| \`run_tests\` mutation tree (#1178) |`, ends with ` |` and holds `` `run_tests: first run in a fresh task tree builds from scratch: predicted N s (<source>)` `` and `measured: the same cold build as a mutation tree`.
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_run_tests_cold_trees_1215.py --task T1`), 3 implement as Notes say, 4 run: PASS, then `sl run_tests --fast tests/scripts/test_run_tests_cold_1205.py tests/scripts/test_docs_cold_1205.py tests/scripts/test_run_tests_mutate_1178.py tests/scripts/test_run_tests_wait_timeout_823.py tests/scripts/test_docs_tools_1106.py --task T1`: PASS.
**Notes:**
- `cold_tree(a)` returns `(factor, kind)`: when `getattr(a, "mutate", None)`: `(1.0, None)` if `tree_has_run(a.mutate[1])`, else kind `"mutation"`; otherwise key = `a.task` or, when `getattr(a, "fast", None)` is non-empty, `worker_tree_name(worker=getattr(a, "worker", None))`; no key, or `trees.tree_path(".", key).exists()`: `(1.0, None)`; else kind `"task"` when `a.task` else `"worker"`. Then the stack check and factor of today's `mutation_cold_factor` (`testcmd.resolve(".", ())`: None, `python` or not `isolate` -> `(1.0, None)`; `predict.cold_factor(config)` from `testcmd.config_source(Path("."))`). Any exception: `(1.0, None)`. Remove `mutation_cold_factor`; nothing else calls it.
- `start_background`: call `cold, kind = cold_tree(a)` before `pyrun.spawn_detached` (the child prepares the tree); after the spawn the meta write passes `cold, kind`; when `cold > 1` and predicted is not None print the Global constraints stderr line with that kind (before `summary:`; stdout unchanged, the wait line last).
- `write_run_meta(..., cold=1.0, kind="mutation")`: the cold `source` text from Global constraints; its inline comment names #1205 and #1215.
- run_tests.py module docstring, after the sentence ending `named in predicted_from and one stderr line (#1205).`: `A --background run that is the first in a task tree or a worker tree whose folder (.superlite/trees/<key>) does not exist yet, on a compiled stack, is priced the same way, named "fresh task tree" or "fresh worker tree" (measured: the same cold build as a mutation tree, #1215).`
- predict.py `cold_factor` docstring: `for the first run in a fresh mutation tree` becomes `for the first run in a fresh mutation, task or worker tree` and `(#1205)` becomes `(#1205, #1215)`.
- docs/tools.md: insert right after the `| \`run_tests\` mutation tree (#1178) |` row: `| \`run_tests\` cold task and worker trees (#1215) | A \`--background\` run that is the first in a task tree or a worker tree whose folder \`.superlite/trees/<key>\` does not exist yet (the shared ledger names no tree; a reaped tree is fresh again), on a compiled stack (test-cmd.json \`isolate\`), is priced like a mutation tree's first run (measured: the same cold build as a mutation tree): the predicted length times \`predict.cold_factor\`, \`predicted_from\` ending \`x F, first build in a fresh task tree\` (or \`worker tree\`), and one stderr line \`run_tests: first run in a fresh task tree builds from scratch: predicted N s (<source>)\` (or \`worker tree\`). A worker tree counts only for \`--fast\` paths; a run without \`--task\` or a worker id stays in the run root and is never priced cold. |`

## Review Focus

- run_tests (CLI): categories regression, error-path, concurrency. Cases: T1's Review Focus; the mutation tree texts unchanged; a forecast failure never blocks a background start (the factor call and the meta write stay inside their `try`); a lead's `--fast` run without `--task` is never priced cold.

## Self-review

Coverage: #1215's measurement is in Design; the cold factor for task and worker trees, the meta, the wait length and the stderr line are T1. No placeholders. One task, no edges. Measurable fields set.
