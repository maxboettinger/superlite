# B504: plan lint reads a signature without its trailing note, and the Coverage table has one shape for review and machine plans (#1578, #1594, #1596, #1612)

**Goal:** (1) a Produces or Consumes item keeps only its signature: a backticked signature followed by a note, and a return type followed by `(note)` or `: description`, parse to the bare signature (#1578, #1596); (2) the Consumes mismatch issue prints both return types (#1596); (3) coverage.check reads `state: basis` in the State cell and its messages name the `| Category | State | Basis |` table (#1612); (4) review-plan.md and coverage.md give the review plan that same table, and plan lint checks it on a review plan (#1594).
**Architecture:** parse_signature in plan_tools.py is the one parser every caller uses (lint, shape.py, task.py, wave0.py, fleet_io.py), so the note cut lives there. coverage.check is the one Coverage reader; lint_review_plan calls it as lint_plan does.
**Tech stack:** Python 3.10+ standard library; pytest through `sl run_tests`.
**Spec:** issues #1578, #1594, #1596, #1612; the Design section of this file.
**Detail:** contracts
**Wave0:** none
**Coverage:** off (bounded batch of four lint fixes; the Design section rules each choice)
**Edges:** hard

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/plan_tools.py, skills/subagent-driven-development/scripts/coverage.py, skills/writing-plans/review-plan.md, skills/writing-plans/task-template.md, skills/brainstorming/coverage.md, the test files each task owns, docs/plans/2026-12-09-plan-lint-signatures-coverage-b504.*. Never edit pt_review.py, shape.py, task.py or any other file.
- Keep the trailing `# O(...)` comment on every new or edited code line of plan_tools.py and coverage.py. `uv run ruff check` and `uv run ty check` stay clean for the touched files.
- Docs: add new sentences and leave the sentences tests/scripts/fixtures/rules_684/writing_plans.txt pins unchanged (test_writing_plans_split_684.py checks them).
- Standing note from main (follow it): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b504-plan-lint-signatures-coverage/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

### 1 Signature notes (#1578, #1596)

Today parse_signature (plan_tools.py:876) strips backticks only at the item's two ends and a trailing `(Tn, note)` (REF_TAIL); the rest after `->` is the return type. So the item [`DayString.monthEnd(d: Date) -> String?` (public enum `DayString` in `Core`)] returns the type [String?` (public enum `DayString` in `Core`)], the item [`slug(title: str) -> str`: lower case] returns [str`: lower case] (a structured type, so EXAMPLE asks for e.g. lines), and a producer's `-> Int (the printed line only)` never equals a consumer's `-> Int (T1, ...)`. The mismatch issue prints the consumer without its return type. (Square brackets here only delimit the quoted text.)

New, in parse_signature only:
1. Leading span: when the stripped item starts with a backtick and holds a second one, and the text after that closing backtick does not start with `->`, the signature is the span's text alone (the rest is a note: `: ...`, `(...)`, `, ...`). When it starts with `->` (the item [`load(p)` -> `Config`]), every backtick is dropped and parsing goes on over the whole text.
2. REF_TAIL removal as today.
3. Return type: the text after `->`, ticks stripped, is cut at its first top-level note start (depth over `()[]{}`): a `:` followed by whitespace or the end, or a `(` that follows whitespace when the text before it, right-stripped, is non-empty and ends in none of `->`, `=>`, `,`, `|`, `&`, `:`, `=`, `(`, `[`, `{`, `<`. Then `.rstrip(".;,").strip()` as today; empty means None.
4. `sig["item"]` is the kept signature text: the source text up to the end of the kept return type (or the arguments' closing parenthesis), right-stripped; an item without a note keeps today's value.
5. Callers that read producer refs with `re.search(REF_TAIL, strip_ticks(item))` keep reading the raw item: unchanged.

The mismatch issue becomes `T2 consumes <name>(<args>)[ -> <ret>] but T1 produces <name>(<args>)[ -> <ret>]`, both sides from one new helper `sig_line(sig)`, which sig_text also uses.

Ruling: one fix inside parse_signature, no new lint rule on how to write Produces items (because both issue shapes are ordinary notes and every caller then parses the same way); task-template.md gains one sentence on the accepted forms.
Ruling: a top-level `: ` ends a return type (because no Python, Swift or Kotlin return type holds one outside brackets; a TypeScript conditional type `A extends B ? C : D` would be cut, cost: a false mismatch on such a plan, fixed by bracketing the type). (superseded)
Ruling: pt_review.parse_sig (its own regex; B505's file) stays unchanged (because it reports nothing false for the issue shapes today: an unparsable return becomes None); a Follow-up names its Python-valid note case.

### 2 Coverage table (#1612, #1594)

coverage.check (coverage.py:103) reads the second cell as the state and the third as the basis; `settled: spec 2` in a two-column table fails as a state, and no message names the table shape. review-plan.md item 8 asks for "the coverage table in plain words", so review plans carry topic rows, which the machine plan copies and lint then rejects.

New in coverage.check: a State cell `<state>: <text>` (`*` and backticks ignored, state case-insensitive and one of STATES) gives that state; `<text>` is the basis when the row's third cell is missing or empty. Messages (TABLE is the text `| Category | State | Basis |` in backticks):
- `COVERAGE: no row for '<C>'; add it as settled, ruled, n/a, spike or open (`sl coverage` prints the `| Category | State | Basis |` table with every row)`
- `COVERAGE: '<C>' has state '<raw>'; use settled, ruled, n/a, spike or open in the State column of a `| Category | State | Basis |` table`
- `COVERAGE: '<C>' is <state> but gives no basis; write it in the Basis column of a `| Category | State | Basis |` table`
- the open message stays as it is.

New in plan_tools.lint_review_plan: unless `coverage_off(plan.text)`, run `load_coverage().check(plan.text, None, root)` (root as lint_plan computes croot, None on OSError or ValueError) and append its `COVERAGE:` lines to the issues; drop its notes, since the one-page form has no Coverage section.
review-plan.md item 8 and coverage.md step 5 say the review plan's table is that same category table, the basis in plain words, and that plan lint checks it there.

Ruling: [scope] plan lint also checks a review plan's Coverage table (because #1594's mismatch is then caught before the approval, where a fix is cheap; a review plan without the section gets no line).
Ruling: lint accepts `state: basis`, and the docs name only the three-column table (because #1612 accepts either fix, and one documented shape keeps plans uniform).

### 3 Plan pass round 1 (astra, sol)

Accepted, as follow-up tasks (T1 and T2 are dispatched and frozen):
- Task._items strips the item's two end backticks before parse_signature sees it, so the leading-span rule never runs through lint: `load(p)` -> `Config` loses its return type and a noted item keeps a stray backtick in `sig["item"]` (astra-1, sol-1). T3 makes parse_signature work on an item whose opening backtick is gone.
- A real return type is cut: `@Sendable (Int) -> String`, `suspend (Int) -> String`, `new () => Widget`, `"a: b" | "c"`, `A extends B ? C : D` (sol-2, astra-3, astra-2). T3 tightens return_note_start.
- lint --stable reports `FROZEN: Tn interface changed after dispatch` for an unchanged block whose stored interface an older parser wrote (sol-3). T3 compares interfaces only when the block changed.
- Review lint ignores a spec's `**Coverage:** off` (astra-5) and scans the plan's off switch twice (sol-8): T3. A numbered `## 8. Coverage` heading is not found (astra-6): T4.
- Tests: a return-only mismatch, a backticked Consumes with a `(Tn)` ref and two same-name producers, the EXAMPLE assert's `ISSUE: ` prefix (astra-7, astra-8, sol-4, sol-6): T3.
- review-plan.md step 1 and coverage.md step 6 contradict the new review check (sol-7): T4.
Rejected: sol-5 (lint checks category rows, never the header row), astra-4 (pt_review.py, B505's file: Follow-up).
Ruling: a top-level `:` ends a return type unless a top-level ` ? ` (whitespace on both sides) opened a conditional type before it (because TypeScript conditional types hold one; a Swift optional `String?` has no space before its `?`). (superseded)
Ruling: an unchanged dispatched block never reports an interface change (because only a parser change can move an unchanged block's interface; a real edit changes the block hash). (superseded)

### 4 Final review round 1 (FR1 APPROVED; sol 7 findings)

Ruling: lint --stable waives an interface change only when the current parser, reading the stored interface again, gives the new one (because the block hash ignores layout, so moving a Produces item out of its field kept the hash; sol review-1-sol-1).
Ruling: a top-level `:` ends a return type unless a top-level ` ? ` opened a conditional type; open ` ? ` are counted, so nested conditionals keep their outer branch; quoted text, with backslash escapes, never starts or ends a note, also in the trailing parenthesis scan (sol review-1-sol-3, -4, -5).
Ruling: a review plan whose `--spec` cannot be read gets `REVIEW: spec not readable: <path> (<error>)` and no coverage check; a `state:` cell whose tail is only markup has no basis (sol review-1-sol-7, -6).
Rejected: sol review-1-sol-2 (a backtick inside a return type cannot sit in the markdown code span plans write signatures in).

## Main diagram

```mermaid
flowchart LR
  P["Produces / Consumes item"] --> PS["parse_signature: span, REF tail, return note cut"]
  PS --> L["lint Consumes check, sig_line message"]
  PS --> O["shape EXAMPLE, task.py, wave0, fleet_io"]
  R["review plan ## Coverage"] --> LR["lint_review_plan"]
  M["machine plan ## Coverage"] --> LP["lint_plan"]
  LR --> C["coverage.check: state or state: basis"]
  LP --> C
```

## File structure

- skills/subagent-driven-development/scripts/plan_tools.py: parse_signature note cut, sig_line, the mismatch message, lint_review_plan's coverage call (T1).
- skills/writing-plans/task-template.md: one sentence on Produces item forms (T1).
- tests/scripts/test_signature_notes_1578.py, tests/scripts/test_lint_review_coverage_1594.py: T1's tests; tests/scripts/test_plan_tools.py: T1 updates the mismatch assert.
- skills/subagent-driven-development/scripts/coverage.py: `state: basis` and the messages (T2).
- skills/writing-plans/review-plan.md, skills/brainstorming/coverage.md: the review plan's table shape (T2).
- tests/scripts/test_coverage_state_basis_1612.py: T2's tests; tests/scripts/test_coverage.py: T2 updates the pinned messages.

## Task graph

```mermaid
flowchart LR
  T1[signature notes and review coverage lint]
  T2[coverage state basis and table docs]
  T3[plan pass fixes in plan lint]
  T4[plan pass fixes in coverage and docs]
  %% taskgraph
  T1 --> T3
  T2 --> T4
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 signature notes and review-plan cover :t1, 0, 1001s
  T3 plan pass fixes in plan lint :t3, 1001, 995s
  section lane 2
  T2 coverage state basis and the review p :t2, 0, 947s
  T4 plan pass fixes in coverage and docs :t4, 947, 933s
```

critical path: T1 → T3 (33.3 min) · peak width 2 · predicted build 33.3 min · predicted total ≈ 61.8 min

## Section: plan lint

**Probe entry:** none (plan_tools and coverage are CLIs over plan files; the named tests are the cases)

### T1 signature notes and review-plan coverage lint · Complexity 4 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/plan_tools.py, skills/writing-plans/task-template.md, tests/scripts/test_signature_notes_1578.py, tests/scripts/test_lint_review_coverage_1594.py, tests/scripts/test_plan_tools.py
**Components:** 2
**LOC owned:** 170
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 1 Signature notes (#1578, #1596)
**Consumes:** coverage.check(text: str, task_ids: set[str] | None = None, root: Path | None = None, source: Path | None = None) -> tuple[list[str], list[str]] (existing)
**Produces:** plan_tools.sig_line(sig: dict[str, Any]) -> str
**Review Focus:** `test_return_type_kept`; `test_backtick_span_with_parenthetical_note`; `test_review_plan_topic_table_is_flagged`
**Test code:** tests/scripts/test_signature_notes_1578.py imports `make_plan, pt, SCRIPTS` from test_plan_tools and `plan_tools as ptm` (as test_lint_review_plan_851.py does); `P = ptm.parse_signature`:
- `test_backtick_span_with_parenthetical_note`: `P("`DayString.monthEnd(d: Date) -> String?` (public nonisolated enum `DayString` in `Core`)")` has name `DayString.monthEnd`, args `d: Date`, ret `String?`, cls `DayString`, member `monthEnd`, item `DayString.monthEnd(d: Date) -> String?`.
- `test_backtick_span_with_description`: `P("`slug(title: str) -> str`: lower case, dashes")` has ret `str`, item `slug(title: str) -> str`.
- `test_backtick_name_with_return_outside`: `P("`load(path: str)` -> `Config`")` has args `path: str`, ret `Config`.
- `test_return_note_is_cut`: ret of `SeedBudget.count(full: Int, pr: Int) -> Int (the printed line only)` is `Int`; `f(x) -> int: the count` is `int`; `f() -> dict[str, int] (cached)` is `dict[str, int]`; `f() -> String? (nil when empty)` is `String?`; `f(x) -> int (T4, T5)` is `int`.
- `test_return_type_kept`: ret equals the text after `-> ` for `f() -> (Int, String)`, `f() -> (Int) -> (String)`, `f() -> [String: Int]`, `f() -> string | (() => void)`, `f() -> Result<(Int, Int), Error>`, `f() -> Callable[[int], str]`.
- `test_item_without_note_unchanged`: `P("minisheet.server.create_server(wb, port: int = 0) -> HTTPServer")["item"]` is that same string.
- `test_lint_noted_producer_matches_consumer`: make_plan with T1 produces `` `DayString.monthEnd(d: Date) -> String?` (public nonisolated enum `DayString` in `Core`) `` and T2 consumes `DayString.monthEnd(d: Date) -> String? (T1)`, edge T1 -> T2; `pt("lint", "--plan", p).out` holds no `T2 consumes`.
- `test_lint_1596_shape`: T1 produces `SeedBudget.count(full: Int, pr: Int, environment: [String: String] = ProcessInfo.processInfo.environment) -> Int (the printed line only)`, T2 consumes the same signature ending `-> Int (T1, the printed line only)`: no `T2 consumes` in the output.
- `test_lint_description_shape_needs_no_example`: T1 produces `` `slug(title: str) -> str`: lower case ``, T2 consumes `slug(title: str) -> str (T1)`: no `T2 consumes` and no `EXAMPLE:` line naming T2.
- `test_mismatch_prints_both_returns`: T1 produces `f(a: int, b: int) -> int`, T2 consumes `f(a: int) -> int (T1)`: output holds `T2 consumes f(a: int) -> int but T1 produces f(a: int, b: int) -> int`.
tests/scripts/test_lint_review_coverage_1594.py imports `review, lint, run_cli` from test_lint_review_plan_851; ROWS = one `| <name> | settled | the user's words |` row per `ptm.load_coverage().categories(root=Path("/nonexistent-root"))` name under `| Category | State | Basis |` and `|---|---|---|`:
- `test_no_coverage_section_no_line`: `lint(tmp_path, review())[0]` holds no item starting `COVERAGE:`.
- `test_review_plan_topic_table_is_flagged`: `review(extra="\n## Coverage\n\n| Topic | Answer |\n|---|---|\n| Storage | files on disk |\n")` gives an issue starting `COVERAGE: no row for 'Scope and success criteria'`.
- `test_review_plan_category_table_passes`: `review(extra="\n## Coverage\n\n" + ROWS)` gives no `COVERAGE:` item.
- `test_review_plan_coverage_off`: the topic table plus a line `**Coverage:** off (small)` gives no `COVERAGE:` item.
- `test_cli_prints_coverage_issue`: `run_cli` on the topic-table text returns code 1 and stdout holds `ISSUE: COVERAGE: no row for 'Scope and success criteria'`.
In tests/scripts/test_plan_tools.py change only the assert in `test_lint_flags_consumes_mismatch` to `T2 consumes evaluate(formula) -> Value but T1 produces evaluate(formula: str, get_cell) -> Value`.
**Steps:** 1 write the tests, 2 run: FAIL (keep the red summary line), 3 implement Design 1 steps 1-4, sig_line, the message and the lint_review_plan call from Design 2, 4 add one sentence after "Exact names, parameter types and return types." in task-template.md's `Consumes`/`Produces` row: write each item as the bare signature or as one backticked signature; lint reads the text after the closing backtick, a `: description` after the return type and a trailing `(note)` as a note, never as part of the signature, 5 run: PASS.
**Notes:** verify: `run_tests --fast tests/scripts/test_signature_notes_1578.py tests/scripts/test_lint_review_coverage_1594.py tests/scripts/test_plan_tools.py tests/scripts/test_stable_split.py tests/scripts/test_lint_review_plan_851.py tests/scripts/test_shape.py tests/scripts/test_plan_lint_import_check.py tests/scripts/test_plan_lint_imports_388.py tests/scripts/test_plan_lint_imports_python_404.py tests/scripts/test_plan_lint_imports_ts_404.py tests/scripts/test_plan_lint_import_origin_1317.py tests/scripts/test_writing_plans_split_684.py --task T1`. Fix a pinned test only when its old value carried the note this task cuts; name each such change in the report.

### T2 coverage state basis and the review plan's table · Complexity 3 (O-1) · Est. context 32k
**Owns:** skills/subagent-driven-development/scripts/coverage.py, skills/writing-plans/review-plan.md, skills/brainstorming/coverage.md, tests/scripts/test_coverage_state_basis_1612.py, tests/scripts/test_coverage.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 2 Coverage table (#1612, #1594)
**Consumes:** none (existing coverage.check)
**Produces:** none (coverage.check keeps its signature and return shape)
**Review Focus:** `test_two_column_state_basis_accepted`; `test_third_cell_wins`; `test_messages_name_the_table`
**Test code:** tests/scripts/test_coverage_state_basis_1612.py imports `cov, chk, NR` from test_coverage; NAMES = the names of `cov.categories(root=NR)`; `two(cells)` builds `## Coverage\n\n| Category | State |\n|---|---|\n` plus `| <name> | <cell> |` per name, cells a dict with default `settled: spec 2`:
- `test_two_column_state_basis_accepted`: `chk(two({}))` is `([], [])`.
- `test_state_basis_markup_and_case`: cells `**Settled**: spec 2` for Rollout and `` `ruled`: default 3 `` for Observability: `([], [])`.
- `test_state_basis_open_asks`: Rollout `open: who signs in?` gives `["COVERAGE: 'Rollout' is open; ask it or rule it (who signs in?)"]`.
- `test_third_cell_wins`: a three-column table (test_coverage `full`) with Rollout `("open: a", "b")` gives `COVERAGE: 'Rollout' is open; ask it or rule it (b)`.
- `test_state_colon_without_basis`: Rollout `settled:` gives `["COVERAGE: 'Rollout' is settled but gives no basis; write it in the Basis column of a `| Category | State | Basis |` table"]`.
- `test_unknown_state_with_colon`: Rollout `maybe: later` gives `["COVERAGE: 'Rollout' has state 'maybe: later'; use settled, ruled, n/a, spike or open in the State column of a `| Category | State | Basis |` table"]`.
- `test_spike_basis_in_cell`: Research unknowns `spike: S1` with task_ids {"S1"} passes; with task_ids {"T1"} gives `COVERAGE: 'Research unknowns' is spike but names no task of this plan`.
- `test_messages_name_the_table`: a table without the Rollout row gives `COVERAGE: no row for 'Rollout'; add it as settled, ruled, n/a, spike or open (`sl coverage` prints the `| Category | State | Basis |` table with every row)`.
In tests/scripts/test_coverage.py update only the pinned no-row, bad-state and no-basis strings to the Design 2 messages.
**Steps:** 1 write the tests, 2 run: FAIL (keep the red summary line), 3 implement Design 2's coverage.check change and messages, 4 rewrite review-plan.md item 8 as: `## Coverage`: the coverage table `| Category | State | Basis |`, one row per category (`sl coverage` prints them all): settled with where, ruled with the default, n/a with why, spike with its task, or open with the question, the basis in plain words. No row is open when you ask for approval. Plan lint checks the table on the review plan, so the machine plan copies it unchanged. 5 in coverage.md step 5 say the review plan carries the same three-column table, one row per category with the basis in plain words, and that plan lint checks it there, 6 run: PASS.
**Notes:** verify: `run_tests --fast tests/scripts/test_coverage_state_basis_1612.py tests/scripts/test_coverage.py tests/scripts/test_coverage_lint.py tests/scripts/test_coverage_docs.py tests/scripts/test_coverage_reference.py tests/scripts/test_review_plan_doc_851.py tests/scripts/test_writing_plans_split_684.py tests/scripts/test_evals_coverage_case.py --task T2`.

### T3 plan pass fixes in plan lint · Complexity 4 (O-1) · Est. context 38k
**Owns:** skills/subagent-driven-development/scripts/plan_tools.py, tests/scripts/test_signature_notes_1578.py, tests/scripts/test_lint_review_coverage_1594.py, tests/scripts/test_plan_pass_fixes_b504.py
**Components:** 2
**LOC owned:** 150
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 3 Plan pass round 1 (astra, sol)
**Consumes:** none (existing parse_signature, return_note_start, lint_review_plan, the FROZEN check in cmd_lint_stable)
**Produces:** plan_tools.lint_review_plan(plan: Plan, spec: str | None = None) -> tuple[list[str], list[str]]
**Review Focus:** `test_stripped_tick_matches_raw`; `test_return_type_kept_more`; `test_frozen_ignores_parser_change`
**Test code:** tests/scripts/test_plan_pass_fixes_b504.py reuses `make_plan, pt` from test_plan_tools and `review, run_cli` from test_lint_review_plan_851; `P = ptm.parse_signature`:
- `test_stripped_tick_matches_raw`: for X in `` `DayString.monthEnd(d: Date) -> String?` (public nonisolated enum `DayString` in `Core`) ``, `` `slug(title: str) -> str`: lower case ``, `` `load(p: str)` -> `Config` ``, `` `f(a: int)` (helper) ``, `` foo(a) -> `Bar` ``: `P(ptm.strip_ticks(X))` has the same name, args and ret as `P(X)`, and its item holds no backtick; rets are `String?`, `str`, `Config`, None, `Bar`.
- `test_return_type_kept_more`: ret equals the text after `-> ` for `f() -> @Sendable (Int) -> String`, `f() -> suspend (Int) -> String`, `f() -> new () => Widget`, `f() -> "a: b" | "c"`, `f() -> A extends B ? C : D`; with ` (note)` appended to each, ret is the same type.
- `test_lint_backticked_return_outside`: T1 produces `` `load(p: str)` -> `Config` ``, T2 consumes `load(p: str) -> Other (T1)`, edge T1 -> T2: output holds `T2 consumes load(p: str) -> Other but T1 produces load(p: str) -> Config`.
- `test_mismatch_return_only`: T1 produces `f(a: int) -> int`, T2 consumes `f(a: int) -> str (T1)`: output holds `T2 consumes f(a: int) -> str but T1 produces f(a: int) -> int`.
- `test_backticked_consumes_ref_picks_producer`: T1 produces `g(x: int) -> int`, T2 produces `g(x: int) -> str`, T3 consumes `` `g(x: int) -> int` (T2) ``, edges T1 -> T3 and T2 -> T3: output holds `T3 consumes g(x: int) -> int but T2 produces g(x: int) -> str`.
- `test_frozen_ignores_parser_change`: lint --stable a plan, then rewrite the stored interface of T1 in the run's sent record (as the #1315 tests in tests/scripts write it) to an older parse, keeping the block hash: a second lint --stable prints no `FROZEN: T1`; editing T1's Produces line still prints `FROZEN: T1 interface changed`.
- `test_review_spec_coverage_off`: plan_tools lint on a review plan with a topic Coverage table and `--spec` naming a file that holds `**Coverage:** off`: no `COVERAGE:` line, exit 0.
In test_signature_notes_1578.py change the EXAMPLE check to `"EXAMPLE: T2" not in out` (any prefix).
**Steps:** 1 write the tests, 2 run: FAIL, 3 parse_signature: after the arguments' closing parenthesis a backtick ends a span and is dropped; a backtick that opens the return body is dropped; the return type ends at the next backtick or at return_note_start, whichever is first; `item` holds no backtick, 4 return_note_start: skip text inside `"..."` or `'...'`; a `(` is a note start only when its matching `)` ends the body (whitespace may follow) and the existing operator rule holds; a top-level ` ? ` makes the next top-level `:` part of the type, 5 FROZEN: compare interfaces only when the block hash differs from the stored one, 6 lint_review_plan(plan, spec=None): skip the coverage check when the spec file exists and coverage_off(its text); call coverage.check once with no outer guard; cmd_lint passes args.spec, 7 run: PASS.
**Notes:** verify: `run_tests --fast tests/scripts/test_plan_pass_fixes_b504.py tests/scripts/test_signature_notes_1578.py tests/scripts/test_lint_review_coverage_1594.py tests/scripts/test_plan_tools.py tests/scripts/test_stable_split.py tests/scripts/test_lint_review_plan_851.py tests/scripts/test_shape.py tests/scripts/test_plan_lint_import_check.py tests/scripts/test_plan_lint_imports_388.py tests/scripts/test_plan_lint_imports_python_404.py tests/scripts/test_plan_lint_imports_ts_404.py tests/scripts/test_plan_lint_import_origin_1317.py --task T3`, plus the test files that pin FROZEN and sent.json (grep `FROZEN` and `sent.json` in tests/scripts).

### T4 plan pass fixes in coverage and docs · Complexity 2 (O-1) · Est. context 26k
**Owns:** skills/subagent-driven-development/scripts/coverage.py, skills/writing-plans/review-plan.md, skills/brainstorming/coverage.md, tests/scripts/test_coverage_numbered_b504.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 3 Plan pass round 1 (astra, sol)
**Consumes:** none (existing coverage.section_span)
**Produces:** none (section_span keeps its signature)
**Review Focus:** `test_numbered_heading_found`
**Test code:** tests/scripts/test_coverage_numbered_b504.py imports `cov, chk` from test_coverage:
- `test_numbered_heading_found`: `chk("## 8. Coverage\n\n| Topic | Answer |\n|---|---|\n| Storage | files |\n")` gives an issue starting `COVERAGE: no row for 'Scope and success criteria'`; the same with `## Coverage` gives the same issues; `## 8) Coverage` too.
- `test_other_heading_not_coverage`: `## Coverage of tests` still counts (today's prefix match); `## Discoverage` and `### Coverage` do not.
- `test_docs_name_review_check`: review-plan.md step 1 names the Coverage table among the review-plan checks; coverage.md step 6 says a review plan without the section gets no line, and step 5 says "plain words" once.
**Steps:** 1 write the tests, 2 run: FAIL, 3 COVERAGE_RE becomes `^##\s+(?:\d+[.)]?\s+)?coverage` (case-insensitive), 4 review-plan.md step 1: the review-plan checks are the snippet caps and, when the section exists, the Coverage table, 5 coverage.md step 5 as one statement (the same three-column table, one row per category, the basis in plain words, no row open, plan lint checks it, the machine plan copies it unchanged) and step 6: the `NOTE:` is for a machine plan without the section; a review plan without one gets no line, 6 run: PASS.
**Notes:** verify: `run_tests --fast tests/scripts/test_coverage_numbered_b504.py tests/scripts/test_coverage.py tests/scripts/test_coverage_state_basis_1612.py tests/scripts/test_coverage_lint.py tests/scripts/test_coverage_docs.py tests/scripts/test_coverage_reference.py tests/scripts/test_review_plan_doc_851.py tests/scripts/test_writing_plans_split_684.py tests/scripts/test_evals_coverage_case.py --task T4`.

## Review Focus

Package plan lint, app type CLI: categories parse (backtick spans, nested brackets, note starts), state (a note never changes name, args or refs), file (review plan vs machine plan paths). Specific risks: a real return type cut as a note (tuples, function types, dictionaries); an item whose `(Tn)` ref sits after a backticked span; a review plan of the one-page form that gains a COVERAGE issue.

## Self-review

- Coverage: Design 1 to T1; Design 2's coverage.check and docs to T2, its lint_review_plan call to T1 (plan_tools.py stays in one task).
- No edge: T1's review-plan test asserts only the `COVERAGE: no row for '<C>'` prefix, which T2's message keeps.
- No placeholders; sig_line is used inside plan_tools only.
