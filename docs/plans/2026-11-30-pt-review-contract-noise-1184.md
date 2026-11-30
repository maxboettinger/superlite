# B354: pt_review contract stops reading prose, values and unread files as undeclared names (#1184)

**Goal:** `pt_review contract` part 1 (by-declaration check of non-Python Produces) stops opening false mismatches for: `behaviour:` and other `label:` prose leads; backticked calls and `name: value` spans that pass values (literals, `.member`, Swift lower-case values, chained calls, comparisons); names declared in the task's Also-touches files; TypeScript object-literal and interface properties; CommonJS plans whose Owns paths hold spaces (today every item gives `no module found (file missing)`).
**Architecture:** two sequential tasks in `pt_review.py`. T1 widens where a name is looked up (Owns paths with spaces, an `Also-touches` field, `.cjs/.cts/.mts`, JS property and CommonJS export declarations, Swift `subscript`, and a task whose Owns hold no file the checker reads is a docs note, never the Python path). T2 narrows what counts as a declared name (`symbol_names` gets the task's code suffixes and drops label leads, `behaviour:` items, expression spans and value arguments).
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issue #1184 (Expected: "Only backticked signatures are checked. A `behaviour:` line is skipped. Also-touches files are searched. A stack the checker cannot resolve gets one skipped note instead of high incidents.")
**Detail:** contracts
**Wave0:** none

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/pt_review.py, docs/tools.md (the `pt_review` row only, mid-row edits), new test files tests/scripts/test_pt_review_decl_search_1184.py and tests/scripts/test_pt_review_prose_names_1184.py. Never edit plan_tools.py, next_tasks.py, commit_task.py, fleet*.py, run_tests.py, trees.py, finish.py, SKILL.md, orchestrator.md or any other file; other batches own them.
- Python Produces (a task owning a `.py` file) keep today's path (parse_sig, locate, introspection) unchanged; every existing tests/scripts/test_pt_review*.py and test_0_3_1_scripts.py case stays green unchanged.
- Note and mismatch texts that exist today keep their exact wording (`part1: Tn has no code files; Produces not checked`, `` Tn Produces: `x` not declared in <files> ``).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b354-pt-review-contract-noise/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

Ruling: "only backticked signatures are checked" is read as "only signatures": an unquoted lead still declares when it is a signature (`total: Int`, `func make() -> Foo`, `Foo.bar(x: Int)`), since #78 and #594 pin those; a lead `label: <prose>` and every `behaviour:`/`behavior:` item declare nothing (lead's ruling).
Ruling: [scope] a name a later task removes (P1b's `typealias AnyBoardCard`, deleted by X2) stays a mismatch: no plan text marks a removal today, so telling a removal from a miss needs a plan-format decision; follow-up (lead's ruling).
Ruling: the Swift lower-case value rule (`stored: pinned`, `section`, `Shell.unavailable`) applies only when every code file of the task is `.swift` or `.kt`; an unlabelled bare lower-case argument is a value also for `.ts`, `.tsx`, `.java`, `.cs`; `.js/.mjs/.cjs/.jsx/.rb/.go/.rs` (untyped parameters or lower-case types) get only the literal, `.member` and `<placeholder>` rules (lead's ruling).
Ruling: adjacent fix: Swift `subscript(...)` declarations are found like `init` (baseline: SK1's `subscript(home:)` read as not declared) (lead's ruling).
LAYERS: unit

## Coverage

| Category | State | Basis |
|---|---|---|
| Scope and success criteria | settled | #1184 Expected; success = the 4 plans in the baseline (maxOS phase 2/3, piX doctolib, obsidian atlas bridge) lose every false mismatch the rules name; 79 today |
| Domain and data model | ruled | `Task.also_touches()`; `symbol_names(item, exts=())` |
| Persistence and migration | n/a | nothing stored |
| Interfaces and contracts | ruled | CLI and output forms unchanged; new optional parameters only |
| UI states | n/a | CLI |
| Concurrency and state ownership | n/a | single process |
| Error handling and recovery | ruled | an unreadable Also-touches file is skipped like an Owns file |
| Security and privacy | n/a | reads plan and owned files only |
| Performance and limits | ruled | O(item length) per span; Also-touches adds its files to the existing scan |
| Observability | ruled | existing note and mismatch lines; Also-touches files appear in the `not declared in` list |
| Testing strategy | ruled | unit cases on symbol_names and Task, end-to-end `check_interfaces` on tmp plans (swift_plan pattern of test_pt_review_noise_batch.py) |
| Compatibility | ruled | Python path and existing tests unchanged |
| Rollout | n/a | next patch version |
| Research unknowns | settled | R1/R2 traced each case to its plan and code line |

## Main diagram

```mermaid
flowchart LR
  P["parse_plan: Owns (spaces), Also-touches"] --> PI["planned_items"]
  PI -->|".py task"| PY["parse_sig, locate, introspection (unchanged)"]
  PI -->|"declaration task"| SN["symbol_names(item, exts)"]
  SN --> CD["check_declarations: Owns, Also-touches, tests"]
  CD --> FD["find_declaration: JS property, CommonJS export, Swift subscript"]
  P -->|"Owns but no readable code file"| DN["note: has no code files"]
```

## File structure

- skills/subagent-driven-development/scripts/pt_review.py: Task.owns/also_touches, LABEL_RE, JS_EXTS, DECL_PATTERNS, find_declaration, check_declarations, check_interfaces (T1); symbol_names, _span_names, SIG_END_RE, planned_items (T2).
- docs/tools.md: the `pt_review` row names Also-touches and the new prose rules (T2).
- tests/scripts/test_pt_review_decl_search_1184.py (T1), tests/scripts/test_pt_review_prose_names_1184.py (T2).

## Task graph

```mermaid
flowchart LR
  T1[declaration search reads every task file]
  T2[prose and values declare no name]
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
  T1 declaration search reads every task f :t1, 0, 490s
  T2 prose and values declare no name :t2, 490, 508s
```

critical path: T1 → T2 (16.6 min) · peak width 1 · predicted build 16.6 min · predicted total ≈ 31.1 min

Ruling: sequential - T1 and T2 both edit pt_review.py, and T2's `planned_items` reads T1's `Task.also_touches()` (lead's ruling).

## pt_review contract part 1

**Probe entry:** none (a CLI check over a plan and a tree; covered by named tests)

### T1 declaration search reads every task file · Complexity 4 · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/pt_review.py, tests/scripts/test_pt_review_decl_search_1184.py
**Components:** 1
**LOC owned:** 170
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Produces:** pt_review.Task.also_touches() -> list[str]
  e.g. a task with `**Owns:** Sources/A/Scope.swift` and `**Also-touches:** Sources/A/AnyCard.swift, Sources/A/Scope.swift` -> `["Sources/A/AnyCard.swift"]`
**Review Focus:** state, file
**Test code (contracts):**
- `test_owns_keeps_backticked_path_with_spaces`: Owns `` `90 - Utils/_scripts/atlas-entity.js`, `90 - Utils/_tests/atlas-entity.test.js` `` -> `owns()` == both paths; an unbackticked `foo bar.js` is still dropped.
- `test_also_touches_parsed`: the e.g. above; a task without the field -> `[]`.
- `test_also_touches_searched`: swift task owns Scope.swift (declares `struct Scope`), Also-touches AnyCard.swift declares `var isChart: Bool`; Produces `` `var isChart: Bool` `` -> `check_interfaces` gives no mismatch; with the Also-touches line removed -> one mismatch whose text lists Scope.swift; with neither file declaring it -> the mismatch names both files (Owns first, then Also-touches).
- `test_ts_object_property_declared`: task owns session/agent.ts holding `runPasswordLogin({\n  postJson: (url, body, referer) =>\n    exchange(url, body),\n});`; Produces `` `passwordLogin` passes `postJson: (url, body, referer) => exchange(…)` to `runPasswordLogin` `` -> no mismatch.
- `test_ts_interface_property_declared`: `interface Deps {\n  readonly postJson?: (url: string) => Promise<Response>;\n}` declares `postJson`.
- `test_commonjs_export_declared`: atlas-entity.cjs with `module.exports.bridgeApi = function (app) {` and `exports.findNote = findNote;`; Produces `atlasEntity.bridgeApi(app: object) -> object | null · atlasEntity.findNote(app: object) -> object` -> no mismatch; Produces `atlasEntity.missing(x: object) -> object` -> one `` `missing` not declared `` mismatch.
- `test_commonjs_plan_with_spaces_no_module_noise`: the obsidian shape: Owns two backticked `.js` paths with spaces, the module declares `function bridgeApi(app) {`; Produces `atlasEntity.bridgeApi(app: object) -> object | null` -> no mismatch and no `no module found` text.
- `test_unreadable_stack_is_a_note`: Owns `the Lua scripts of the vault` (prose: `owns()` returns `[]`) with Produces `` `mount(el: Element) -> App` `` -> no mismatch and no `no module found`; `cmd_contract` stdout has `note: part1: T1 has no code files; Produces not checked`.
- `test_swift_subscript_declared`: `public subscript(home: CardHome) -> ScopeSelection {` declares `subscript`; `self.subscript(x)` alone does not.
- `test_python_path_unchanged`: a `.py` task with a mis-typed Produces still yields today's signature mismatch.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `Task.owns()` (~123): a token that is wrapped in backticks may hold spaces; keep the `"." in tok or "/" in tok` test. `LABEL_RE` (~71) allows `-` inside a label so `**Also-touches:**` becomes field `also-touches`; `also_touches()` splits it with the owns() token rules and drops paths owns() returns. `JS_EXTS` gains `.cjs`, `.cts`, `.mts` (FILE_SUFFIXES follows). The JS pattern gains a line-start property `^\s*(?:(?:readonly|static|public|private|protected|declare|override|abstract)\s+)*#?{name}\s*[?!]?\s*:` and a CommonJS export `\b(?:module\.)?exports\.{name}\s*=`; a `case x:` line stays no match. Swift: `subscript` uses a SWIFT_INIT_RE-like pattern. `check_declarations`: code Owns, then code Also-touches (non-test), then test Owns and test Also-touches with `tests=True`; the message lists them in that order. `check_interfaces` DOCS_NOTES: a task with Produces whose raw `owns` field has a value but `code_owns` (after Also-touches code files are added) is empty is a docs note, also when `owns()` returns nothing; `code_owns` stays Owns-only for by_declaration's language test, and Also-touches code files only widen the search. Build plans with the `swift_plan`-style helper of tests/scripts/test_pt_review_noise_batch.py:51 and write files under tmp_path.

### T2 prose and values declare no name · Complexity 6 · Est. context 60k
**Owns:** skills/subagent-driven-development/scripts/pt_review.py, docs/tools.md, tests/scripts/test_pt_review_prose_names_1184.py
**Components:** 1
**LOC owned:** 230
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Produces:** pt_review.symbol_names(item: str, exts: tuple[str, ...] = ()) -> list[str]
  e.g. symbol_names("behaviour: these tests and `StubCard` use only `CardSpec`", (".swift",)) -> []
  e.g. symbol_names("`PinnedTabs.resolve(stored: pinned, defaults: defaultPins)`", (".swift",)) -> []
  e.g. symbol_names("`func at(_ frame: PeriodKind) -> AnyCard`, `var isChart: Bool`", (".swift",)) -> ["at", "isChart"]
**Review Focus:** protocol, state
**Test code (contracts):** all with `exts=(".swift",)` unless named:
- `test_behaviour_item_declares_nothing`: `behaviour: `BarChart(_ model: BarChartModel)` keeps its API` and `Behavior: the cards` -> `[]`.
- `test_label_lead_is_prose`: `behaviour: these tests and use only` -> `[]`; `words: `static func frameTitle(_ kind: PeriodKind) -> String` (Today)` -> `["frameTitle"]`; `total: Int` -> `["total"]`; `total: [String: Int] = [:]` -> `["total"]`; `status: C2 §5 row 20` -> `[]`; `count: 3` -> `[]`.
- `test_value_arguments_are_uses`: each -> `[]`: `` `ScopedBoard(title: "📊 Review", book:)` ``, `` `Image(systemName: "chevron.right")` ``, `` `open(.scope(home, p))` ``, `` `Shell.screen(for: .destination(.scope(home, _)))` -> `.section` ``, `` `BoardModel(title:, window: <.current(frame) when current>)` ``, `` `PinnedTabs.choosing(section, at: slot, in: slots)` ``, `` `NoticeScreen(text: Shell.unavailable)` ``, `` `restore(stored, timeZone:)` ``, `` `apply(router.scopeRequest, now:)` ``, `` `.bars` draws `BarChart(model)` ``.
- `test_typed_signatures_still_declare`: `` `cards(_:from:on:in home: CardHome, derivedEnabled:)` `` -> `["cards"]`; `` `Destination.scope(CardHome, Period)` `` -> `["Destination.scope"]`; `` `init<W: CardSpec>(_ card: W)` `` -> `["init"]`; `` `init(id: CardID, bind: @escaping @Sendable (Scope) -> AnyCard)` `` -> `["init"]`; `` `func f(_ x: Int = 0, label y: String = "a")` `` -> `["f"]`; `` `init(emoji:title:home:)` `` -> `["init"]`.
- `test_value_spans_after_colon`: `` `PeriodCards.hideable` scopes with `in: nil` `` -> `[]`; `` `drawsChart: Bool? = nil` `` -> `["drawsChart"]`; `` `AppSettings.pinnedTabs: [String]` `` -> `["AppSettings.pinnedTabs"]`; `` `weekly: [Card]` fixture == 3 cards `` -> `["weekly"]`.
- `test_expressions_declare_nothing`: `` `period.start <= now < period.end` ``, `` `LakeError.query(what).loadFailure` ``, `` `chrome.at(frame)` `` -> `[]`; `` `Foo<T>` (struct) `` -> `["Foo"]`.
- `test_language_gates`: `symbol_names("`createRequest(kind: string, answers: object) -> object`", (".js",))` -> `["createRequest"]`; `symbol_names("`f(model)`", (".js",))` -> `["f"]`; `symbol_names("`f(model)`", (".ts",))` -> `[]`; `symbol_names("`f(count: number)`", (".ts",))` -> `["f"]`; `symbol_names("`f(\"x\")`", ())` -> `[]`; `symbol_names("`f(stored: pinned)`", ())` -> `["f"]`.
- `test_baseline_plan_items`: the phase-3 NV1 item (`` `SectionTable.compactTabs(areas:pinned: [String]) -> [AppSection]`: Now when registered, `PinnedTabs.resolve(stored: pinned, choosable: choosablePins(areas:), defaults: defaultPins)`, `.more` ``) -> `["SectionTable.compactTabs"]`.
- `test_end_to_end_swift_task`: swift task owns Board.swift declaring `func compactTabs(`; Produces the NV1 item above plus `behaviour: these tests and `StubCard` use only `CardSpec`` -> `check_interfaces` gives no mismatch.
- `test_docs_tools_names_rules`: docs/tools.md's `pt_review` row contains `then its Also-touches files` and `` a `behaviour:` item ``.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `planned_items` passes `exts` = the suffixes of `code_owns` plus the code files of T1's `Task.also_touches()` (committed before T2 starts). Rules, in `symbol_names`/`_span_names`: (1) an item whose unquoted text starts with `behaviour:`/`behavior:` (any case) gives `[]`. (2) An unquoted lead `name:` with no declaration keyword declares only when its tail is a lone type: a tail starting with `[`, `(` or `@` is a type; a tail starting with a letter or `_` is a type when after its first identifier (with any `<...>`, `[...]`, `?`, `!`, `.`) comes the end or, after optional spaces, one of `- = ( { [ < | & ? ! , ;`; any other tail (a backtick, digit, quote, or a second prose word) is no type. (3) `SIG_END_RE`'s `<` must be followed by a non-space, non-`=` character. (4) A call span whose closing `)` is followed by `.`, `(` or `[` is an expression. (5) Value slots: split the call's arguments at top level by `,`; drop a top-level `= default`; the type part is the text after the slot's last top-level `:` (an empty one is a selector label, never a value), else the whole slot; it is a value when it is a string or number literal, `nil|null|true|false|undefined|None`, starts with `.` or `<`; for `.swift`/`.kt`-only tasks also when it starts with a lower-case identifier other than `some any inout borrowing consuming sending isolated` or is dotted with a lower-case last part; for `.ts/.tsx/.java/.cs` (and swift/kt) an unlabelled slot that is one (dotted) lower-case identifier. One value slot makes the span a use. (6) A backticked `name: tail` span applies (5) to its tail. Keyword-led spans (`func`, `var`, `case`, ...) keep today's rules. docs/tools.md row 41: change `searches a task's source files, then its owned test files` to `searches a task's source files, then its Also-touches files, then its owned test files`, and append to the parenthetical that ends `after prose it is a use and not checked` the clause `; a `behaviour:` item, a `label: prose` lead and a span that passes a value (a literal, `.member`, a chained call, a comparison) declare nothing`; never at the row's end; run tests/scripts/test_docs_*.py.

## Review Focus

Package type: CLI (pt_review contract). Categories: protocol (which item forms declare a name; the value-slot parse of nested brackets, selector labels and defaults), state (Also-touches parse via LABEL_RE: a bulleted bold hyphen label now ends the previous field), file (Owns paths with spaces; `.cjs` reads). Specific risks: a true Swift/TS declaration losing its check (typed slots, generics, `@escaping` closures, selector forms); the JS property pattern matching a `case x:` or ternary line; the Python path changing.

## Self-review

Issue Expected: `behaviour:` skipped (T2 rule 1), only signatures (T2 rules 2-6), Also-touches searched (T1), unresolvable stack noted (T1 docs note, CommonJS paths). Removal by a later task is ruled out (scope ruling). Two tasks share pt_review.py, so T2 waits for T1 (sequential ruling).
