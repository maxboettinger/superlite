# B360: pt_review contract reads .js function keys and class fields, and plans mark a removed Produces name (#1201, #1204)

**Goal:** (#1201) in `pt_review contract` part 1, a `.js/.mjs/.jsx/.cjs` object-literal key whose value is a function (`postJson: (url, body) => ...`, `load: async function () {`) and a class field (`count = 0;`, `static #cache = new Map();`, `handler = (e) => {` directly inside a class body, any JS/TS suffix) declare that name; a plain value key (`items: []`) stays a value. (#1204) a plan task may carry `**Removes:** <names>`: Produces names of earlier tasks that this task deletes; once that task is committed, the contract check (seam checks and the whole-plan review packet) skips those names instead of reporting them as not declared, and plan lint checks the field.
**Architecture:** T1 adds the Removes reader and the committed-aware skip to `pt_review.py` (`removes_entries`, `removes_hits`, `removal_of`, `committed_tasks`, `check_interfaces(..., committed=None)`, `contract --ledger`, packet ledger). T2 adds the JS key and class-field patterns to `pt_review.find_declaration`. T3 adds lint's `WARNING: REMOVES:` check to `plan_tools.py` (through T1's `removes_hits`) and the `Removes` row to the task template.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issues #1201 and #1204 (Expected: "a `.js` key whose value is a function or arrow function, and a class field, count as declarations of that name; a plain value key (`items: []`) stays a value"; "a plan can say a name is removed, or kept only until task Tn, and pt_review skips that name once Tn is committed"). Main's ruling on #1204: a `Removes:` task field.
**Detail:** contracts
**Wave0:** none

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/pt_review.py, skills/subagent-driven-development/scripts/plan_tools.py, skills/writing-plans/task-template.md, tests/scripts/test_plan_tools.py, tests/scripts/test_pt_review_declarations.py. Never edit docs/tools.md, run_tests.py, fleet*.py, mutate.py, predict.py, SKILL.md, orchestrator.md, commit_task.py or any other file; other batches own them.
- Every existing tests/scripts/test_pt_review*.py, test_plan_tools.py, test_lint_*.py and test_writing_plans_split_684.py case stays green unchanged; `test_calls_are_not_declarations` (test_pt_review_ts_methods.py) pins `.js` value keys and calls as no declaration.
- Existing note and mismatch texts keep their exact wording; `check_interfaces(plan, root, task_ids)` called with three arguments behaves as today when the ledger names no remover.
- plan_tools imports pt_review only lazily, inside the function that needs it, and only when some task has a `Removes` field (test_pt_review_is_only_imported_on_demand).
- Every new code line carries the file's `# O(...)` complexity comment, like its neighbours.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b360-pt-review-js-keys-and-removals/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

Ruling: the Removes field sits on the removing task (`**Removes:** typealias AnyBoardCard (P1b) · kinds`), entries split on `,` and `·`, a trailing `(Tn)` names the producing task, any other trailing parenthetical is prose and dropped, declaration keywords (`typealias`, `func`, ...) and a `: Type` tail are dropped; an entry names a Produces item when the item's task is not the remover, the named producer (if any) is that task, and the item's qualified name equals the entry or ends with `.` + entry (main's ruling chose the field; the form is the lead's ruling).
Ruling: "committed" is a `- commit Tn <sha>` line in the run ledger (`<root>/.superlite/progress.md`, the same file the packet reads; `contract --ledger` overrides it), read by a pt_review copy of commit_task's COMMIT_LINE pattern, since pt_review cannot import commit_task (commit_task imports pt_review) (lead's ruling).
Ruling: a skipped item is not counted among the checked Produces and is named in one `note: part1: <Tp> Produces <name>: removed by <Tr>; not checked` line per item in both contract branches; the packet shows no note (it shows only mismatches today) (lead's ruling).
Ruling: lint's REMOVES check is a `WARNING:`, never an issue, like ALSO-TOUCHES: a wrong entry only loses a skip (lead's ruling).
Ruling: the class-field pattern applies to every JS/TS suffix (a TS class field `count = 0;` without a type is missed today too), the function-key pattern only to `.js/.mjs/.jsx/.cjs` (`.ts` reads every key already); a class body is tracked by brace depth from a `class` head, so an assignment in a method body never declares (lead's ruling).
Ruling: sequential - T1 and T2 both edit pt_review.py and test_pt_review_declarations.py; T3's lint calls T1's `removes_hits` (lead's ruling).
LAYERS: unit

## Coverage

| Category | State | Basis |
|---|---|---|
| Scope and success criteria | settled | #1201 and #1204 Expected lines; main's ruling: a `Removes:` field |
| Domain and data model | ruled | `Removes` entries: (remover, name, producer or None) |
| Persistence and migration | n/a | nothing stored; plans without the field parse as today |
| Interfaces and contracts | ruled | new optional `committed` parameter and `contract --ledger`; output lines only added |
| UI states | n/a | CLI |
| Concurrency and state ownership | n/a | single process, reads the ledger once per check |
| Error handling and recovery | ruled | missing or unreadable ledger: no task committed, nothing skipped |
| Security and privacy | n/a | reads plan, ledger and owned files only |
| Performance and limits | ruled | O(entries x Produces items) per check; class tracking O(file lines) once per JS file |
| Observability | ruled | `note: part1: ... removed by ...; not checked`; lint `WARNING: REMOVES:` |
| Testing strategy | ruled | unit cases on the parsers and find_declaration; end-to-end `check_interfaces` and `contract` on tmp plans with a ledger; lint via `plan_tools.lint_plan` |
| Compatibility | ruled | existing tests unchanged; the field is optional |
| Rollout | n/a | next patch version |
| Research unknowns | settled | R1/R2 traced callers (pt_review.py 1780, 1795, 3536), ledger helpers and lint's hook point |

## Main diagram

```mermaid
flowchart LR
  PL["plan: Removes field"] --> RE["removes_entries / removes_hits"]
  LG["ledger: commit lines"] --> CT["committed_tasks"]
  RE --> CI["check_interfaces: skip removed items"]
  CT --> CI
  CI --> CC["contract notes and mismatches"]
  CI --> PK["review packet mismatches"]
  RE --> LT["plan lint WARNING: REMOVES"]
  FD["find_declaration: JS function keys, class fields"] --> CI
```

## File structure

- skills/subagent-driven-development/scripts/pt_review.py: Removes reader, committed reader, skip in check_interfaces, contract `--ledger` and notes, packet ledger (T1); JS function-key and class-field patterns in find_declaration (T2).
- tests/scripts/test_pt_review_declarations.py: T1 and T2 cases (appended).
- skills/subagent-driven-development/scripts/plan_tools.py: `removes_warnings` and its lint_plan call, module docstring names `(REMOVES:)` (T3).
- skills/writing-plans/task-template.md: the `Removes` field row (T3).
- tests/scripts/test_plan_tools.py: T3 cases (appended).

## Task graph

```mermaid
flowchart LR
  T1[contract skips removed names]
  T2[js function keys and class fields]
  T3[lint checks Removes entries]
  %% taskgraph
  T1 --> T2
  T1 --> T3
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 contract skips removed names :t1, 0, 355s
  T2 js function keys and class fields :t2, 355, 295s
  section lane 2
  T3 lint checks Removes entries :t3, 355, 292s
```

critical path: T1 → T2 (10.8 min) · peak width 2 · predicted build 10.8 min · predicted total ≈ 21.3 min

## pt_review contract and plan lint

**Probe entry:** none (CLI checks over a plan and a tree; covered by named tests)

### T1 contract skips removed names · Complexity 5 · Est. context 55k
**Owns:** skills/subagent-driven-development/scripts/pt_review.py, tests/scripts/test_pt_review_declarations.py
**Components:** 2
**LOC owned:** 190
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Produces:** pt_review.committed_tasks(ledger: Path) -> set[str] · pt_review.removes_entries(plan: Plan) -> list[tuple[str, str, str | None]] · pt_review.removes_hits(plan: Plan) -> list[tuple[str, str, str | None, list[str]]] · pt_review.removal_of(plan: Plan, p: Planned) -> str | None · pt_review.check_interfaces(plan: Plan, root: Path, task_ids: list[str] | None, committed: set[str] | None = None) -> tuple[list[Mismatch], int]
  e.g. committed_tasks(ledger) where the ledger holds `- commit T1 abc1234` and `- commit X2 0123456789abcdef` and `- Ruling: commit T3 later` -> {"T1", "X2"}; a missing file -> set()
  e.g. removes_entries(plan) for X2 with `**Removes:** typealias AnyBoardCard (P1b) · `kinds`, PeriodTab: Codable (bridge)` -> [("X2", "AnyBoardCard", "P1b"), ("X2", "kinds", None), ("X2", "PeriodTab", None)]
  e.g. removes_hits(plan) for that plan where P1b produces `typealias AnyBoardCard = BoardCard` and no task produces `kinds` -> [("X2", "AnyBoardCard", "P1b", ["P1b"]), ("X2", "kinds", None, []), ("X2", "PeriodTab", None, [])]
**Review Focus:** state, protocol
**Test code (contracts):** build plans with the swift_plan-style helper of tests/scripts/test_pt_review_noise_batch.py (tmp_path files, `pt_review.parse_plan`):
- `test_committed_tasks_reads_commit_lines`: the first e.g. above; `* commit T2 abcdef1` counts; `- commit T4 zz` (no hex sha) does not.
- `test_removes_entries_forms`: the second e.g.; `**Removes:** none` -> []; a plan with no Removes field -> [].
- `test_removes_hits_matches_qualified_and_leaf`: P1 produces `` `Store.load(id: String) -> Item` `` (swift), X2 `**Removes:** load` -> hits ["P1"]; `**Removes:** Store.load` -> ["P1"]; `**Removes:** oad` -> []; `**Removes:** load (P9)` -> []; X2's own Produces never hit.
- `test_removed_name_skipped_once_remover_committed`: P1 owns A.swift (declares `struct Card {}` only), Produces `` `struct Card`, `typealias AnyBoardCard = Card` ``; X2 (edge P1 --> X2) `**Removes:** typealias AnyBoardCard (P1)`. `check_interfaces(plan, root, None, committed={"P1"})` -> one mismatch naming `AnyBoardCard`; `committed={"P1", "X2"}` -> ([], 1); `pt_review.REMOVED_NOTES == ["P1 Produces AnyBoardCard: removed by X2"]`.
- `test_check_interfaces_reads_root_ledger`: same plan, `<root>/.superlite/progress.md` holds `- commit X2 abc1234`; `check_interfaces(plan, root, None)` -> ([], 1); without the file -> one mismatch.
- `test_contract_prints_removed_note`: `pt_review.main(["contract", "--plan", P, "--root", R, "--ledger", L])` with L committing X2 -> exit 0 and stdout holds `note: part1: P1 Produces AnyBoardCard: removed by X2; not checked`; `--seam P1,X2` with the same ledger -> the same note and exit 0.
- `test_python_removed_item_skipped`: a `.py` task P1 producing `pkg.mod.gone(x: int) -> int` that the module lacks, X2 `**Removes:** gone (P1)` committed -> no mismatch; not committed -> today's not-found mismatch.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `Task.fields["removes"]` already holds the raw lines (`_collect_fields`). `removes_entries`: per task in plan order, per field line, `split_top(line, ",·")`; per token: strip a list lead `- `/`* `; a trailing `\(\s*([A-Z]{1,3}\d+[a-z]?)\s*\)\s*$` sets the producer, any other trailing `(...)` is dropped; strip backticks; drop `DECL_PREFIX_RE`; the name is `NAME_RE.match` (none, or `none`/`n/a`/`-`: skip the token). `removes_hits`: per entry, sorted unique task ids of `planned_items(plan)` items `p` with `p.task != remover`, producer None or `p.task == producer`, and `p.qual == name or p.qual.endswith("." + name)`; `removal_of` returns the first entry's remover that hits `p` by the same rule. `committed_tasks`: regex `^\s*[-*+]?\s*commit\s+([A-Z]{1,3}\d+[A-Za-z]?)\s+[0-9a-f]{7,40}` per line (commit_task.COMMIT_LINE; say so in a comment); OSError -> set(). `check_interfaces`: new module list `REMOVED_NOTES` cleared with the others; `committed=None` reads `committed_tasks(root / ".superlite" / "progress.md")`; after the DOCS_NOTES filter drop each item whose `removal_of` is in `committed`, append `f"{p.task} Produces {p.qual}: removed by {r}"`, and count only the kept items. `cmd_contract`: add `--ledger` to the contract subparser (help: default `<root>/.superlite/progress.md`), pass `committed=committed_tasks(Path(a.ledger))` when given, else None; both branches print `part1: {n}; not checked` per REMOVED_NOTES entry. Packet (~3536): pass `committed=committed_tasks(<the ledger path the rulings line ~3521 reads>)`.

### T2 js function keys and class fields · Complexity 4 · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/pt_review.py, tests/scripts/test_pt_review_declarations.py
**Components:** 1
**LOC owned:** 120
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Produces:** pt_review.find_declaration(root: Path, files: list[str], name: str, *, tests: bool = False) -> tuple[str, int] | None
  e.g. find_declaration(root, ["api.js"], "postJson") where api.js line 2 is `  postJson: (url, body) => fetch(url),` -> ("api.js", 2)
  e.g. find_declaration(root, ["api.js"], "items") where api.js line 3 is `  items: [],` -> None
**Review Focus:** protocol, state
**Test code (contracts):** files under tmp_path, `pt_review.find_declaration`:
- `test_js_function_keys_declare`: api.js = `export const api = {\n  postJson: (url, body) => fetch(url),\n  items: [],\n  load: async function (id) {\n  },\n  one: x => x + 1,\n  later: async (\n    a,\n  ) => a,\n  gen: function* () {},\n  count: 3,\n};\n`; `postJson` -> line 2, `load` -> 4, `one` -> 6, `later` -> 7, `gen` -> 10; `items`, `count` -> None. Same text as `.mjs`, `.cjs` and `.jsx` -> the same lines.
- `test_js_class_fields_declare`: store.js = `class Store {\n  count = 0;\n  static #cache = new Map();\n  handler = (e) => {\n    total = e.n;\n    this.x = 1;\n  };\n  ready;\n  save() {\n    pending = 1;\n  }\n}\nlimit = 5;\n`; `count` -> 2, `cache` -> 3, `handler` -> 4, `ready` -> 8; `total`, `x`, `pending`, `limit` -> None.
- `test_ts_class_field_without_type_declares`: shape.ts = `export class Shape {\n  sides = 4;\n  area(): number { return 0; }\n}\n`; `sides` -> 2.
- `test_js_value_keys_and_calls_stay_values`: the text of test_calls_are_not_declarations plus `  cb: callback,\n  label: "x" ? a : b,\n  case: 1,\n` -> `cb`, `label`, `items`, `load` -> None.
- `test_js_function_key_end_to_end`: a `.js` task (Owns src/api.js holding the first file) with Produces `` `api.postJson(url: string, body: object) -> Promise` `` -> `check_interfaces` gives no mismatch; Produces `` `api.missing(url: string) -> Promise` `` -> one `` `missing` not declared `` mismatch.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** Function key (only `.js/.mjs/.jsx/.cjs`, joined into those DECL_PATTERNS entries): `^\s*#?{name}\s*:\s*(?:async\s+)?(?:function\b|\((?:[^()]|\([^()]*\))*\)\s*=>|[A-Za-z_$][\w$]*\s*=>)`; a wrapped `(` head is judged on find_declaration's joined text like a method head. Class field (every JS_EXTS suffix): a helper returns the 0-based indexes of lines that sit directly in a class body: walk the lines once with strings blanked (STRING_RE) and `//` comments cut, keep a brace depth and a stack of class-body depths; a line whose code has `class` as a word not after `.` opens a pending class that the next `{` pushes; a `}` at a class-body depth pops it; a line is a member line when its starting depth equals the stack top. On a member line `^\s*(?:(?:static|readonly|declare|public|private|protected|override|accessor)\s+)*#?{name}\s*[?!]?\s*(?::[^=;]*)?(?:=(?![=>])|;|$)` declares. Keep the comment and string skipping of today.

### T3 lint checks Removes entries · Complexity 3 · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/plan_tools.py, skills/writing-plans/task-template.md, tests/scripts/test_plan_tools.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** pt_review.removes_hits(plan: Plan) -> list[tuple[str, str, str | None, list[str]]] (T1)
**Produces:** plan_tools.removes_warnings(plan: Plan) -> list[str]
  e.g. removes_warnings(plan) where X2 lists `kinds` that no other task produces -> ["WARNING: REMOVES: X2 lists kinds, which no other task's Produces declares; name a Produces item of the task that adds it"]
**Review Focus:** state
**Test code (contracts):** plans via `make_plan` (swift Owns, `extra` field lines added to the helper's dict or written by hand), `plan_tools.Plan.load` or the lint entry point the ALSO-TOUCHES tests use:
- `test_removes_no_producer_warns`: the e.g. above, exact line.
- `test_removes_named_producer_missing_warns`: X2 `**Removes:** AnyBoardCard (P9)` and P1 produces it -> `WARNING: REMOVES: X2 lists AnyBoardCard, which P9's Produces does not declare; name a Produces item of the task that adds it`.
- `test_removes_without_edge_warns`: P1 produces `` `typealias AnyBoardCard = Card` `` (Owns a.swift), X2 lists `AnyBoardCard`, no edge P1 --> X2 -> `WARNING: REMOVES: X2 lists AnyBoardCard from P1, but X2 does not depend on P1; add the edge P1 --> X2 so the removal lands after it`; with the edge -> no REMOVES line.
- `test_removes_in_lint_output`: `plan_tools lint --plan P` (subprocess `pt`) on the no-edge plan prints the REMOVES warning line; a plan with no Removes field prints none and does not import pt_review (`"pt_review" not in sys.modules` after `removes_warnings` in a fresh subprocess).
- `test_template_names_removes`: task-template.md holds a row starting ``| `Removes` |`` that names `(Tn)` and `REMOVES:`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `removes_warnings` returns [] when no live (non-draft) task has a `removes` field or `plan.path` is None; else lazy `import pt_review`, `pp = pt_review.parse_plan(plan.path)` (ToolError, OSError, ValueError -> []), `anc = ancestors(parse_taskgraph(plan))` (PlanError -> {}), and per `removes_hits(pp)` entry: no hits -> the no-producer line (with a named producer: the `<Tp>'s Produces does not declare` form); per hit producer `tp` with `tp not in anc.get(remover, set())` -> the edge line. Call it in lint_plan next to `also_touches_warnings` (~3003). Module docstring line 10: add `(REMOVES:) on a Removes entry no earlier task's Produces declares`. Template: one row after `Also-touches`: ``| `Removes` | Optional: Produces names of earlier tasks that this task deletes, such as a bridge kept until now (`**Removes:** typealias AnyBoardCard (P1b) · kinds`); a trailing `(Tn)` names the producing task. Once this task is committed, pt_review contract (seam checks and the review packet) skips those names instead of reporting them as not declared. Lint warns (`REMOVES:`) on an entry no other task's Produces declares and on one whose producer this task does not depend on. |`` Run tests/scripts/test_writing_plans_split_684.py too.

## Review Focus

Package type: CLI (pt_review contract, plan lint). Categories: protocol (Removes entry forms; JS key and class-field forms against values, calls, ternaries, `case x:`), state (the committed set from the ledger; class-body depth across nested braces, methods and template literals). Specific risks: a removed name skipped before its remover commits; a method-body assignment or a module-level assignment read as a class field; `items: []` or `cb: callback` read as a declaration; plan_tools importing pt_review on a plan without Removes.

## Self-review

#1201 Expected: function and arrow keys (T2 function key), class fields (T2 class field), value keys stay values (T2 tests, pinned test). #1204 Expected: a plan marks a removal (T1 Removes field, T3 template and lint), pt_review skips the name once the remover is committed (T1 committed-aware skip in seam checks and packet). Docs: docs/tools.md (pt_review and plan_tools rows) belongs to B358/B362, so its update is a follow-up.
