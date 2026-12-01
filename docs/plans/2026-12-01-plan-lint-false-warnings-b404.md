# Superlite: plan lint false warnings (B404: #1315, #1317, #1318, #1324)

**Goal:** `lint --stable` compares a dispatched block with the block as sent, not as last linted (#1315); a dotted signature type is one type for IMPORT and TYPES (#1317); the TypeScript IMPORT check warns only when a type's origin is clear and unreachable (#1318); OVERLAP never names a task, worker or mutation tree as another open run (#1324).
**Architecture:** `plan_tools.record_sent` writes `.superlite/sent.json` at every send (`fleet_io.send`, `fleet_remote_worker.send_task`, `dispatch` CLI); `lint --stable` overlays those records on the previous lint's `blocks`/`interfaces` for dispatched tasks. `plan_tools.signature_types` reads a dotted chain as one type; `ts_import_issues` gains three skips. `worktree.open_runs` skips worktrees under `.superlite/trees|mutate` or under the run itself.
**Tech stack:** Python 3.10+ stdlib, pytest through `sl run_tests`.
**Spec:** this file, section Design; issues #1315 #1317 #1318 #1324.
**Detail:** contracts
**Target-min:** 11
**Wave0:** none
**Worktree:** none
**Coverage:** off

Global constraints:
- Every new or changed code line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment the existing lines carry.
- Existing tests stay green; an existing test file changes only when your task Owns it. An existing test whose verdict your change flips: stop and report NEEDS_CONTEXT with the test, the command and both verdicts. No version edits.
- Verify with `sl run_tests --fast <your test files> --task Tn`, then once more with the existing test files your task's Notes name.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b404-plan-lint-false-warnings/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

LAYERS: unit

## Design

Ruling: #1315 (lead's): the record of a send lives in `<run>/.superlite/sent.json`, `{"Tn": {"block": block_hash(task), "interface": task_interface(task)}}`, a file of its own (not a stable.json key: lint rewrites stable.json whole, so a send during a lint would be lost). Last send wins per task: a re-send hands the worker the current text (non-haiku workers read `sl task Tn` when they start), so that text is what it builds.
Ruling: #1315 (lead's): `lint --stable` overlays a record only for a task `dispatched_tasks` counts as sent: `old_blocks[t]` and `old_if[t]` become the record's values before the FROZEN checks, so the block, interface and stored `blocks`/`interfaces` all follow the sent text; a record for a task not yet dispatched is ignored. A sent task the previous lint never saw is now checked against its record.
Ruling: #1315 (lead's): senders record after the message is delivered: `fleet_io.send` (local) after `_deliver`, `fleet_remote_worker.send_task` (remote, also reached by `fleet._dispatch_machine`/`_dispatch_placed`) after `_prompt`, both into the fleet state folder `sd` (where pool.json and progress.md, lint's dispatch evidence, live). The `dispatch` CLI (fleet off: the lead sends right after it) records every plan task its stdout lines hand out into the ledger's folder; `dispatch.run()` (called by `fleet spawn --for-dispatch`, which records at send) records nothing. A failed record never fails a send: one stderr line `record_sent: <error>`.
Ruling: #1317 (lead's): `signature_types` reads each maximal dotted chain (`(?<![\w.])[A-Za-z_]\w*(?:\.\w+)*`) as one name and keeps its first segment that starts with an ASCII capital: `Font.Context` -> `Font`, `Outer.Inner.Leaf` -> `Outer`, `os.PathLike` -> `PathLike`, `models.User.Kind` -> `User`, `int` -> none. Module-qualified names keep today's lookup (the issue's regex would drop `models.User`, a true positive), only a capital after a capital is new. All four callers (Swift, Python, TS IMPORT and TYPES) get it.
Ruling: #1318 (lead's): for a signature type (never the producer's own name, group 1) `ts_import_issues` keeps today's warning only when none of these holds: (1) the importer package's TS source imports the name by a named import (`import { X }`, `import type { X }`, `import D, { X }`, `{ A as X }` binds X) from a relative specifier, from a package outside the name's declaring set, or from a package the importer may import; (2) two or more packages are in the declaring set (ambiguous origin); (3) a workspace package the importer may import has an export list naming it (`export { X }`, `export type { X } from '...'`, `export { A as X }`) or `export * from '<P>'` with P in the declaring set. "May import" is today's test: the importer itself, its package.json dependencies, its tsconfig names. A specifier's package is its first two `/` segments when it starts with `@`, else its first. The warning text is unchanged.
Ruling: #1324 (lead's): `open_runs` skips a listed worktree whose path lies below the run (`me in path.parents`) or below any `.superlite/trees` or `.superlite/mutate` folder (an ancestor named `trees` or `mutate` whose parent is named `.superlite`), in the worktree loop and the backlog batch loop: such a tree symlinks `.superlite` and so shows its own run's plan; that run, when it is another one, is listed on its own.
Ruling: [scope] B404 also edits fleet_remote_worker.py, dispatch.py and docs/tools.md, outside its file list (no open batch lists them): the issue asks for the record at every send path and in `dispatch`.
Ruling: accept predicted total over target - T1 -> T2a only share plan_tools.py and the docs wait for the code they describe - a few minutes of wall time.

```mermaid
flowchart LR
  FS["fleet_io.send / fleet_remote_worker.send_task"] --> RS["plan_tools.record_sent"]
  DC["dispatch CLI lines"] --> RS
  RS --> SJ[".superlite/sent.json"]
  SJ --> LS["lint --stable FROZEN checks"]
  ST[".superlite/stable.json blocks, interfaces"] --> LS
  SIG["signature_types: dotted chain"] --> IMP["swift / py / ts IMPORT, TYPES"]
  TS["ts_import_issues: import, ambiguity, re-export skips"] --> IMP
  OR["worktree.open_runs: skip trees"] --> OV["OVERLAP lines"]
```

## File structure

- `skills/subagent-driven-development/scripts/plan_tools.py`: `signature_types`, `ts_import_issues` (T1); `record_sent`, lint overlay (T2a).
- `skills/subagent-driven-development/scripts/fleet_io.py`, `fleet_remote_worker.py`, `dispatch.py`: call `record_sent` (T2b).
- `skills/subagent-driven-development/scripts/worktree.py`: `open_runs` skip (T3).
- `docs/tools.md`: three sentences (T4).

```mermaid
flowchart LR
  T1[import dotted and ts origin]
  T2a[record_sent and lint overlay]
  T2b[send paths record]
  T3[open_runs skips trees]
  T4[docs tools rows]
  %% taskgraph
  T1 --> T2a
  T1 --> T4
  T2a --> T4
  T2b --> T4
  T3 --> T4
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2b send paths record :t2b, 0, 467s
  T4 docs tools rows :t4, 877, 359s
  section lane 2
  T1 import dotted and ts origin :t1, 0, 440s
  T2a record_sent and lint overlay :t2a, 440, 437s
  section lane 3
  T3 open_runs skips trees :t3, 0, 381s
```

critical path: T1 → T2a → T4 (20.6 min) · peak width 3 · predicted build 20.6 min · predicted total ≈ 33.1 min (target ✗ 11.0)

## Plan lint

**Probe entry:** none (CLI scripts; every case is a named test in its task)
Review Focus: cli; deep (dotted chains, TS import and export statements), state (sent.json records vs dispatch evidence, last send wins), error (corrupt or missing sent.json, failed record never fails a send).

### T1 import dotted and ts origin · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/plan_tools.py, tests/scripts/test_plan_lint_import_origin_1317.py
**Components:** 2
**LOC owned:** 150
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Produces:** plan_tools.signature_types(sig: dict) -> list[str], e.g. `signature_types({"args": "font: Font.Context", "ret": "Outer.Inner.Leaf"}) -> ["Font", "Outer"]`; `signature_types({"args": "p: os.PathLike, u: models.User.Kind", "ret": "list[Font.Context]"}) -> ["PathLike", "User", "Font"]`; `signature_types({"args": "x: Dict[str, Card]", "ret": "React.FC<Props>"}) -> ["Dict", "Card", "React", "Props"]`
**Review Focus:** `test_signature_types_dotted` (the three e.g. values above; `{"args": "run(x: int)", "ret": "str"}`-style plain lowercase gives []); `test_swift_dotted_type_no_import_warning` (`swift_kit`-style fixture: target Lake declares `public struct Context {}`, consumed item `render(font: Font.Context) -> Ticker`: `swift_import_issues(...) == []`); `test_swift_bare_type_still_warns` (same fixture, item `render(ctx: Context) -> Ticker`: one warning naming `Context is declared in Lake`); `test_types_dotted_name_not_flagged` (a plan where T1 declares `Context` and an unrelated T2 Produces `f(c: Font.Context) -> int`: `types_issues` gives no TYPES issue naming Context); `test_ts_reexport_through_dependency_no_warning` (packages @shop/core declares `export type Context = { id: string }`, @shop/api has `export type { Context } from 'hono'`, consumer @shop/web depends on @shop/api only: `ts_import_issues == []`); `test_ts_unreachable_unique_origin_still_warns` (same without the api re-export line: one warning, text as today); `test_ts_consumer_import_resolves_origin` (parametrized: web source `import type { Context } from 'hono'`, `from './ctx'`, `from '@shop/api'` each give []; `import { Context } from '@shop/core'` keeps the warning); `test_ts_ambiguous_origin_no_warning` (@shop/core and @shop/util both declare `export interface Context {}`, neither a dependency: []); `test_ts_star_reexport_of_declaring_package` (@shop/api has `export * from '@shop/core'`: []; with `export * from './local'` instead: the warning stays).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- `signature_types` is at plan_tools.py:1690 (regex `\b[A-Z]\w*` at :1694); keep its order-preserving dedupe on the kept segment.
- `ts_import_issues` is at plan_tools.py:2270; the per-`ty` groups are built at :2299-2302 and the skip test is :2307. Apply the three new skips only to the `ty` groups (keep group 1, the producer's own name, as is); factor the existing "may import" test into one local helper and reuse it for skips 1 and 3. `texts` is keyed by package name.
- Fixture helpers to copy (not import-edit): tests/scripts/test_plan_lint_import_check.py `write`, `plan_in`, `pkg`, `ts_two`, `ts_plan`, `swift_kit`.
- Also run: tests/scripts/test_plan_lint_import_check.py tests/scripts/test_plan_lint_imports_388.py tests/scripts/test_lint_swift_594.py

### T2a record_sent and lint overlay · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/plan_tools.py, tests/scripts/test_lint_frozen_sent_1315.py
**Components:** 2
**LOC owned:** 140
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Produces:** plan_tools.record_sent(sl_dir: Path, plan_path: str, task_ids: list[str]) -> None
e.g. record_sent(Path(".superlite"), "docs/plan.md", ["T1"]) -> None; .superlite/sent.json is {"T1": {"block": "3f2a9c01b7de", "interface": {"consumes": [], "produces": ["f(x: int) -> int"]}}}
e.g. record_sent(Path(".superlite"), "docs/plan.md", ["T0", "T2"]) -> None; sent.json gains "T2" only (T0 is no plan task) and keeps "T1"
e.g. record_sent(Path(".superlite"), "missing.md", ["T1"]) -> None; stderr "record_sent: ..." and sent.json unchanged
**Review Focus:** `test_edit_before_send_no_frozen` (lint --stable, edit T1's Notes, `record_sent(sl_dir, plan, ["T1"])`, ledger `- unblocked: dispatched T1`, lint --stable: no `FROZEN:` line, stable.json `blocks["T1"]` equals the edited block's hash); `test_edit_after_send_still_frozen` (lint, record, dispatched, then edit: `FROZEN: T1 block changed after dispatch`); `test_interface_edit_before_send_no_frozen` (Produces changed before the record: no `FROZEN: T1 interface changed`; stable.json `interfaces["T1"]` is the new one); `test_record_for_undispatched_task_ignored` (record T2, edit T2, T2 not dispatched: no FROZEN for T2); `test_sent_task_new_since_last_lint_is_checked` (T3 added after the first lint, recorded, dispatched, then edited: FROZEN for T3); `test_record_sent_merges_and_skips_unknown`; `test_record_sent_replaces_corrupt_file` (sent.json holds `{`); `test_record_sent_never_raises` (missing plan: returns None, stderr starts `record_sent:`).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- Place `record_sent` next to `block_hash` (plan_tools.py:3495). Read-modify-write under an exclusive `fcntl.flock` on `<sl_dir>/sent.json.lock`, temp file in `sl_dir` then `os.replace`; create `sl_dir` if missing; a corrupt or non-dict file counts as `{}`; catch `OSError`, `ValueError` and `PlanError`.
- Overlay in the `lint --stable` body right after `old_if`/`old_blocks` and `sent = dispatched_tasks(sl_dir)` (plan_tools.py:3641-3643): for t in `sent` with a dict record holding `block` and `interface`, set `old_blocks[t]` and `old_if[t]` (copies, never mutating `old`). The checks at :3646-3667 stay as they are.
- Test pattern: tests/scripts/test_lint_dispatch_now.py (`ledger()` helper, FROZEN at :65-75) and test_stable_split.py:313-350 (`make_plan`, `pt` from test_plan_tools).
- Also run: tests/scripts/test_lint_dispatch_now.py tests/scripts/test_stable_split.py

### T2b send paths record · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/fleet_io.py, skills/subagent-driven-development/scripts/fleet_remote_worker.py, skills/subagent-driven-development/scripts/dispatch.py, tests/scripts/test_send_records_block_1315.py
**Components:** 3
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Consumes:** plan_tools.record_sent(sl_dir: Path, plan_path: str, task_ids: list[str]) -> None (T2a)
**Review Focus:** `test_fleet_send_records_after_delivery` (fio.send to a local worker with `_deliver`, `_busy`, `pane_label`, `_tel_dispatch` patched: the spy got `(sd, plan, ["T1"])` once, after `_deliver`); `test_fleet_send_failed_delivery_records_nothing` (`_deliver` raises OSError: no record call); `test_remote_send_task_records` (fleet_remote_worker.send_task with its herdr/remote calls patched as its existing tests do: spy called with `(sd, plan, ["T1"])` after `_prompt`); `test_dispatch_cli_records_offered_tasks` (dispatch.main on a two-task plan with a run folder: the spy got the plan tasks on its stdout lines, the ledger's folder as `sl_dir`; a `T0 wave0` line adds no T0); `test_dispatch_run_records_nothing` (dispatch.run: no record call).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- Tests replace `plan_tools.record_sent` with a spy via `monkeypatch.setattr(plan_tools, "record_sent", spy, raising=False)` (T2a builds it in parallel); call it as `pt.record_sent(...)` (module attribute, looked up at call time) in all three files.
- fleet_io.send: fleet_io.py:901-920; record between `_deliver` and `_busy`. fleet_remote_worker.send_task: :578-598; record right after `_prompt`. dispatch.main: dispatch.py:414; record after the lines are rendered, task ids split from each line's first word (`Tn` or `Tn,Tm`).
- Fixtures to model: tests/scripts/test_task_message_claims_1156.py (fio.send), test_fleet_remote_worker.py (send_task), test_0_3_1_scripts.py or test_batch_waits_680.py (dispatch).
- Also run: tests/scripts/test_fleet_remote_worker.py tests/scripts/test_task_message_claims_1156.py tests/scripts/test_batch_waits_680.py

### T3 open_runs skips trees · Complexity 2 (O-1) · Est. context 32k
**Owns:** skills/subagent-driven-development/scripts/worktree.py, tests/scripts/test_open_runs_trees_1324.py
**Components:** 1
**LOC owned:** 80
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Review Focus:** `test_own_task_tree_not_an_open_run` (mine = a run worktree with a plan; `git worktree add --detach mine/.superlite/trees/T2 HEAD`, `T2/.superlite` a symlink to `mine/.superlite`: `open_runs(mine, here=mine) == []`); `test_main_task_tree_not_a_second_run` (main has a plan and a tree `main/.superlite/trees/T1` with the symlink: only one run, label `main`, is returned); `test_mutate_tree_skipped` (tree under `mine/.superlite/mutate/m1`: []); `test_worktree_below_run_skipped` (a worktree at `mine/sub/wt` holding its own `.superlite/stable.json` plan: []); `test_lint_prints_no_overlap_for_own_tree` (plan_tools lint in mine with that tree: no `WARNING: OVERLAP` line).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- `open_runs` is worktree.py:226-259; the skip goes into the condition at :240 and the batch loop at :251-253. Fixture helpers: tests/scripts/test_owns_overlap_493.py (`git`, `repo`, `add_plan`, `add_wt`); lint-level pattern: tests/scripts/test_owns_overlap_lint_493.py.
- Also run: tests/scripts/test_owns_overlap_493.py tests/scripts/test_owns_overlap_lint_493.py

### T4 docs tools rows · Complexity 1 (O-1) · Est. context 22k
**Owns:** docs/tools.md
**Components:** 1
**LOC owned:** 6
**Tests:** fast cmd=grep -q "sent.json" docs/tools.md && grep -q "#1318" docs/tools.md && grep -q "#1324" docs/tools.md
**Model:** haiku
**Kind:** mechanical
**Steps:**
1. In docs/tools.md, the `plan_tools` row (it starts `| \`plan_tools\` |`) ends with `(#998) |`. Replace that `(#998) |` with `(#998). \`lint --stable\` compares a dispatched task's block and interface with the ones it was sent with: \`fleet send\`, \`fleet spawn --for-dispatch\` (local and remote workers) and the \`dispatch\` command record each task's block hash and interface in \`.superlite/sent.json\` (\`plan_tools.record_sent\`, the last send wins), and lint uses a dispatched task's record instead of its previous lint's entry, so an edit made before the send is no \`FROZEN:\` (#1315). A dotted name in a signature is one type: IMPORT and TYPES read its first capitalised segment (\`Font.Context\` is \`Font\`, \`models.User\` is \`User\`; #1317). The TypeScript IMPORT check of a signature type warns only when the origin is clear: never when the consumer's package imports the name from a relative path, from a package that does not declare it or from one it may import, when two or more packages declare it, or when a package it may import re-exports it (\`export { X }\`, \`export type { X } from\`, \`export * from '<declaring package>'\`; #1318). |`
2. In the `worktree` row, replace `with its worktree on disk)` with `with its worktree on disk; a task, worker or mutation tree below a \`.superlite/trees/\` or \`.superlite/mutate/\` folder and a worktree inside the run's own checkout never count, #1324)`.
3. Run the Tests command: exit 0.

## Self-review

Coverage: #1315 T2a+T2b, #1317 T1, #1318 T1, #1324 T3, docs T4. No placeholders. T1 and T2a share plan_tools.py and run in sequence; T2b tests use a spy, so it runs beside them. Each Consumes matches its Produces line.
