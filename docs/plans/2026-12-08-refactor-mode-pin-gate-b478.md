# B478: refactor mode with a pin gate; data-shape and symptom-guard checks (#1514)

**Goal:** `/superlite:refactor` and `/superlite:start refactor` restructure code with the behaviour pinned first; a plan's `**Pin:**` line is linted (`PIN:`) and the final review packet lists each pin file as unchanged, changed after the pin, ruled or missing; brainstorming, writing-plans and package-reviewer gain the data-shape and symptom-guard checks.
**Architecture:** prompt text for parts A and B (commands, skills, agents, docs, one eval case) and two additions to plan_tools.py for part C: a `**Pin:**` header parser with a `PIN:` lint rule, and a Pin section that `plan_tools.main` splices into the packet file after `packet` returns from `pt_review.main`.
**Tech stack:** Markdown prompt files, a bash hook, Python 3 stdlib (plan_tools.py: one `# O(...)` comment per code line), pytest through `sl run_tests`.
**Spec:** docs/plans/2026-12-08-refactor-mode-pin-gate-b478.md (this file, section Design; issue #1514).
**Detail:** contracts
**Wave0:** none

## Global constraints

- Files this batch may touch: agents/package-reviewer.md, agents/final-reviewer.md, commands/refactor.md, commands/start.md, hooks/mark-inline-flow, README.md, docs/gates.md, docs/tools.md, docs/testing.md, skills/brainstorming/SKILL.md, skills/writing-plans/SKILL.md, skills/subagent-driven-development/scripts/plan_tools.py, evals/refactor-routing/, and the test files a task owns. Never edit pt_review.py, commit_task.py, incident.py (B481), findings.py, fixing.md, agents/fixer-*.md (B477), guard_*.py (B479), full_gate.py, run_tests.py, trees.py, worktree.py (B480), feedback.py, sl (B482), skills/using-superlite/SKILL.md (at its cap).
- skills/brainstorming/SKILL.md stays at most 10000 characters and skills/writing-plans/SKILL.md under 11960 bytes: pay for each addition with a cut in the same file that keeps every phrase a test pins (`grep -rl "<file name>" tests/` first, then run those tests).
- A plan or spec without a `**Pin:**` header line behaves exactly as before: lint prints nothing new and the packet file is byte-identical.
- `uv run ruff check` and `uv run ty check` pass on plan_tools.py; every new code line there carries its `# O(...)` comment.
- Standing note from main (follow it): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b478-refactor-mode-pin-gate/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

Understanding: #1514 (maintainer-approved scope) asks for (A) a data-shape bullet in brainstorming, a `**Shapes:**` checklist item in writing-plans and three package-reviewer clauses; (B) refactor mode as a command file with an eval case; (C) a pin gate that makes "the pin did not change" a fact the final reviewer reads. The issue's draft wording is used.

Pin gate:
- Header: `**Pin:** <path>, <path>` above the plan's first `##` heading (inline build: above the first `##` of `.superlite/design.md`). `pin_files(text)` reads the first such line: split on commas, strip spaces and backticks, drop empty entries and repeats, keep order.
- Lint, `PIN:` lines: with pin files, the owners are the non-draft tasks whose Owns lists a pin file. Two or more owners: one task-scoped issue on them. No owner: each pin file missing under the plan's root is a plan-scoped issue. One owner P (the pin task): every other non-draft task that owns a path outside the pin list that `testcmd.is_test_path` rejects, and that does not reach P through the taskgraph (`P not in ancestors(graph)[T]`), gets a task-scoped issue. prune keeps these edges: an edge without a consumed interface is never removable (shape.removable_edges).
- Pin point: with a pin task, its first `- commit <P> <sha>` ledger line (a later fix commit under P still counts as a change); without one, `--base`, else the ledger's `- start <sha>` line. Without a pin task, a pin file absent at that point is pinned at the first later commit that adds it (`git log --reverse --diff-filter=A --format=%H <point>..HEAD -- <file>`), so an inline build's new pin tests work.
- Status per file against the working tree (`git diff --numstat <sha> -- <file>`): `unchanged`; `changed after the pin (+A -D)`; `changed, ruled: <why>` when a `Ruling: pin <file> - <why>` line is in the plan or spec text or the ledger; `missing` (not on disk); `no pin point (<reason>)`; a git or read error gives one `- pin check failed: <error>` line. Open lines: changed after the pin, missing, no pin point, pin check failed.
- Packet: `plan_tools.main` calls `pin_packet(argv)` after `pt_review.main(argv)` returns 0 for `packet`. It inserts the section before the `## 1. Open incidents` line (else before `## 4. Test summary`, else before the final `End of packet` line), adds the inserted line count to the head's `This packet has N lines ... End of packet (N lines)` line and the final `End of packet (N lines)` line, and prints `pin: F file(s), K open`. With K > 0 a `# Review packet: FAST PATH` title becomes `# Review packet: REVIEW REQUIRED (pin changed)` and the head line starting `Nothing is open:` becomes `Open items: K pin file(s) changed after the pin, missing or without a pin point (section 0d).`. The exit code stays pt_review's.

```
## 0d. Pin (tests that hold the behaviour; a pin file changed after the pin without a ruling is a finding)
Pin point: T1 abc1234567
- tests/test_a.py: unchanged
- tests/test_b.py: changed after the pin (+3 -1)
- tests/test_c.py: changed, ruled: the reshape renames Store to Repo
- tests/test_d.py: missing

```

- After the plan pass (astra, sol; T7, T2, T8 hold the detail): pin ownership uses `owns_match` (directories, globs); each pin is checked on its own and a missing one blocks the source tasks; the pin task may own only pins and tests; a pin path counts only over edges dispatch waits for (hard, or no consumed interface); content is compared blob against disk, never through the index; a new pin committed with or after a source change has no pin point; a ruled line also withdraws FAST PATH; an `Open items:` head line gains a `Pin:` clause; stdout says when FAST PATH was withdrawn; packet arguments are parsed with `pt_review.build_parser`; an inline build commits the pin before the first source edit; a missing pin's finding cites the `**Pin:**` line.

Rulings (lead's unless marked):
- Ruling: the pin gate lives in plan_tools.py plus the final review packet (main's ruling). pt_review.py is B481's, so plan_tools.main splices the section around `pt_review.main`; `sl pt_review packet` called directly gets no Pin section (Follow-up: move the call into cmd_packet).
- Ruling: rulings are read from the plan or spec text and the ledger (`.superlite/progress.md`), where `pt_review` reads `- Ruling:` lines too.
- Ruling: no `PIN:` rule on what the pin task owns: an old-against-new comparison script is a pin and no test path.
- Ruling: the `**Shapes:**` item is appended as item 8, so no checklist item is renumbered.
- Ruling: hooks/mark-inline-flow, README.md, docs/gates.md, docs/tools.md, docs/testing.md, agents/final-reviewer.md, evals/refactor-routing/ and the tests are outside the brief's list and held by no started batch: edited here and named in notes.md; skills/brainstorming/SKILL.md is listed by the planned B483 too.
- Ruling: version: a patch bump at ship (AGENTS.md: minor only through `sl release minor` on the maintainer's word); whether refactor mode warrants a minor release goes to main as a note.
- Ruling: pstack is not read: the issue's draft wording was written from it.
LAYERS: unit, headless, evals

## Coverage

| Category | State | Basis |
|---|---|---|
| Scope and success criteria | settled | #1514 Goal, Done when, Not in scope |
| Domain and data model | settled | Design: pin list, pin point, five statuses |
| Persistence and migration | n/a | nothing stored; reads the plan, the ledger and git |
| Interfaces and contracts | ruled | packet byte-identical without `**Pin:**`; section via plan_tools.main (Ruling, main's) |
| UI states | n/a | no UI |
| Concurrency and state ownership | n/a | one-shot reads in a CLI call |
| Error handling and recovery | ruled | an error gives a `pin check failed` line counted open; exit code unchanged |
| Security and privacy | ruled | git runs with an argument list, no shell, pin paths after `--` |
| Performance and limits | ruled | at most three git calls per pin file; lint stays linear in tasks |
| Observability | ruled | stdout `pin: F file(s), K open`; lint `PIN:` lines |
| Testing strategy | settled | named unit tests per task; eval case refactor-routing; layers unit, headless, evals |
| Compatibility | settled | Global constraints: plans without `**Pin:**` unchanged |
| Rollout | ruled | patch bump at ship; the minor-release call is main's |
| Research unknowns | n/a | research R1-R3 answered the code questions |

## Main diagram

```mermaid
flowchart LR
  RC["commands/refactor.md"] --> BR["brainstorming + writing-plans"]
  BR --> PL["plan with **Pin:**"]
  PL --> LI["plan_tools lint: PIN:"]
  PL --> PK["plan_tools packet"]
  PK --> PR["pt_review.main writes packet"]
  PR --> SP["pin_packet splices section 0d"]
  SP --> FR["final-reviewer: pin finding"]
```

## File structure

- skills/subagent-driven-development/scripts/plan_tools.py: `pin_files`, `Plan.header_pin`, `pin_lint` (T1); `pin_section`, `splice_pin`, `pin_packet` and the `packet` hook in `main` (T2).
- commands/refactor.md, commands/start.md, hooks/mark-inline-flow, README.md: the mode (T3).
- evals/refactor-routing/: the eval case (T4).
- skills/brainstorming/SKILL.md, skills/writing-plans/SKILL.md, agents/package-reviewer.md: part A and the `**Pin:**` header doc (T5).
- agents/final-reviewer.md, docs/gates.md, docs/tools.md: the gate's reviewer rule and docs (T6).

## Task graph

```mermaid
flowchart LR
  T1[pin header and PIN lint]
  T2[pin section in the packet]
  T3[refactor mode command]
  T4[refactor-routing eval case]
  T5[design and review checks]
  T6[pin gate docs and reviewer rule]
  T7[PIN lint hardening]
  T8[pin docs after the plan pass]
  %% taskgraph
  T1 -->|hard| T7
  T7 --> T2
  T3 --> T4
  T2 --> T8
  T3 --> T8
  T6 --> T8
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T3 refactor mode command :t3, 0, 706s
  T4 refactor-routing eval case :t4, 706, 721s
  T8 pin docs after the plan pass :t8, 2125, 655s
  section lane 2
  T1 pin header and PIN lint :t1, 0, 683s
  T7 PIN lint hardening :t7, 683, 678s
  T2 pin section in the packet :t2, 1361, 764s
  section lane 3
  T5 design and review checks :t5, 0, 660s
  section lane 4
  T6 pin gate docs and reviewer rule :t6, 0, 658s
```

critical path: T1 → T7 → T2 → T8 (46.3 min) · peak width 4 · predicted build 46.3 min · predicted total ≈ 68.5 min

## Pin gate (plan_tools.py)

### T1 pin header and PIN lint · Complexity 3 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/plan_tools.py, tests/scripts/test_pin_lint_1514.py
**Components:** 1
**LOC owned:** 140
**Tests:** fast
**Model:** sonnet
**Est. time:** 3 min (1 component, about 140 LOC, fast tests)
**Covers:** Design
**Consumes:** parse_taskgraph(plan: Plan) -> dict[str, list[str]] (existing) · ancestors(graph: dict[str, list[str]]) -> dict[str, set[str]] (existing) · testcmd.is_test_path(path: str) -> bool (existing)
**Produces:** plan_tools.pin_files(text: str) -> list[str] · Plan.header_pin(self) -> list[str] · plan_tools.pin_lint(plan: Plan, root: Path | None) -> list[Issue]
e.g. pin_files("# P\n**Pin:** tests/a.py, `tests/b.py`\n## T1 x\n") -> ["tests/a.py", "tests/b.py"]
e.g. pin_files("# P\n## T1 x\n**Pin:** tests/a.py\n") -> []
e.g. pin_files("# P\n**Wave0:** none\n") -> []
**Review Focus:** state: the PIN rule fires only with a `**Pin:**` line and names exactly the offending tasks
**Test code (contracts):** tests/scripts/test_pin_lint_1514.py; write plans with a header, a `%% taskgraph` and `**Owns:**` lines (the `make_plan` helper of tests/scripts/test_plan_tools.py shows the shape), load with `Plan.load`.
- `test_pin_files_header_only`: the three e.g. lines above.
- `test_pin_files_strips_and_dedupes`: `pin_files("# P\n**Pin:** a.py, , a.py, b.py\n")` == `["a.py", "b.py"]`.
- `test_no_pin_line_adds_nothing`: a three-task plan without `**Pin:**`: `pin_lint(plan, tmp_path)` == `[]`, and no `lint_plan` issue or warning contains `PIN:`.
- `test_source_task_without_edge`: `**Pin:** tests/test_pin.py`; T1 owns tests/test_pin.py; T2 owns src/a.py with `T1 --> T2`; T3 owns src/b.py with no edge: exactly one issue, `"PIN: T3 changes src/b.py but does not depend on the pin task T1; add T1 --> T3 to the taskgraph"`, `tasks == ("T3",)`, `scope == "task"`.
- `test_transitive_dependency_counts`: `T1 --> T2`, `T2 --> T3`, T3 owns src/c.py: no issue.
- `test_test_only_task_needs_no_edge`: T4 owns only tests/test_x.py, no edge: no issue.
- `test_two_owners`: `**Pin:** tests/test_a.py, tests/test_b.py`, T1 owns the first, T2 the second: one issue `"PIN: pin files are owned by T1, T2; one pin task owns them all"`, `tasks == ("T1", "T2")`.
- `test_unowned_missing_file`: `**Pin:** tests/test_gone.py`, no owner, absent under root: one issue `"PIN: tests/test_gone.py is a pin file but no task owns it and it does not exist"`, `scope == "plan"`.
- `test_unowned_existing_file`: the file exists under root, no owner, a source task with no edges: no issue.
- `test_lint_cli_prints_pin`: `plan_tools.main(["lint", "--plan", str(p)])` for the `test_source_task_without_edge` plan prints a line containing `PIN: T3 changes src/b.py`.
**Steps:** 1 write the tests, 2 run them: FAIL (keep the red summary line), 3 implement, 4 run them plus tests/scripts/test_plan_tools.py: PASS.
**Notes:** `pin_files` is module-level and reads only the text before the first `^#{2,}\s` heading, as `header_edges_hard` does; `Plan.header_pin` returns `pin_files(self.text)`. `lint_plan` calls `pin_lint` right after the Kind block, with `root = stable_root(str(plan.path))` guarded by `except (OSError, ValueError)` (None skips the missing-file check). A taskgraph `PlanError` leaves `pin_lint` silent: lint reports it already. Draft tasks and `**Repo:**` tasks (empty `owns`) are skipped. Import testcmd lazily, as `ui_file` does. Name the first offending file in Owns order.

### T7 PIN lint hardening · Complexity 3 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/plan_tools.py, tests/scripts/test_pin_lint_1514.py
**Components:** 1
**LOC owned:** 120
**Tests:** fast
**Model:** sonnet
**Est. time:** 3 min (1 component, about 120 LOC, fast tests)
**Covers:** Design
**Consumes:** plan_tools.pin_lint(plan: Plan, root: Path | None) -> list[Issue] (T1) · next_tasks.owns_match(path: str, owns: Iterable[str]) -> bool (existing) · hard_edges(plan: Plan) (existing) · sig_text(item: str) -> str (existing)
**Produces:** plan_tools.pin_owners(plan: Plan, pins: list[str]) -> dict[str, list[str]]
e.g. pin_owners(<T1 owns "tests/">, ["tests/test_a.py"]) -> {"tests/test_a.py": ["T1"]}
e.g. pin_owners(<no owner>, ["scripts/cmp.py"]) -> {"scripts/cmp.py": []}
**Review Focus:** state: a pin dependency counts only through edges dispatch waits for; ownership matches directories and globs as dispatch does
**Test code (contracts):** add to tests/scripts/test_pin_lint_1514.py (T1's tests stay green):
- `test_directory_owner`: T1 owns `tests/`, `**Pin:** tests/test_a.py`, T2 owns src/a.py with `T1 --> T2`, T3 owns src/b.py with no edge: one issue, on T3, naming the pin task T1.
- `test_glob_owner`: T1 owns `tests/**/*.py`, `**Pin:** tests/unit/test_a.py`: `pin_owners` gives `{"tests/unit/test_a.py": ["T1"]}`.
- `test_one_owned_one_missing`: `**Pin:** tests/test_a.py, tests/test_typo.py`, T1 owns the first, T2 owns src/a.py with `T1 --> T2`, the second file absent: one issue `"PIN: tests/test_typo.py is a pin file but no task owns it and it does not exist"`, `tasks == ("T2",)`, `scope == "task"`.
- `test_missing_pin_without_source_tasks_is_plan_scoped`: the same missing pin in a plan whose only task owns tests: `scope == "plan"`.
- `test_pin_task_changes_source`: T1 owns tests/test_a.py and src/a.py: one issue `"PIN: T1 is the pin task but also changes src/a.py; move that change into a task that depends on T1"`, `tasks == ("T1",)`.
- `test_pin_task_may_own_comparison_script`: `**Pin:** scripts/compare_old_new.py`, T1 owns it: no issue.
- `test_soft_consumes_path_does_not_count`: `T1 --> T2`, `T2 --> T3`; T2 owns src/b.py and produces `b.f(x: int) -> int` with an `e.g.` line; T3 owns src/c.py and consumes it: one issue `"PIN: T3 reaches the pin task T1 only through edges dispatch may skip; add T1 --> T3 to the taskgraph"`, `tasks == ("T3",)`.
- `test_hard_edge_path_counts`: as above with `T2 -->|hard| T3`: no issue.
**Steps:** 1 write the tests, 2 run them: FAIL (keep the red summary line), 3 implement, 4 run tests/scripts/test_pin_lint_1514.py and tests/scripts/test_plan_tools.py: PASS.
**Notes:** `pin_owners` uses `next_tasks.owns_match` over each non-draft task's `owns`. `pin_lint`: every pin is checked on its own (owned, or present under root); a source task is a non-draft task owning a path that is neither a pin (by `owns_match` either way) nor accepted by `testcmd.is_test_path`. An edge d -> t counts for the pin path when it is hard (in `hard_edges(plan)`, or the header says `**Edges:** hard`) or when t consumes none of d's Produces (compare `sig_text`); a path of counted edges from the pin task passes. A task with no path at all keeps T1's message; a task reached only through edges that do not count gets the new one.

### T2 pin section in the packet · Complexity 5 (O-1) · Est. context 55k
**Owns:** skills/subagent-driven-development/scripts/plan_tools.py, tests/scripts/test_pin_packet_1514.py
**Components:** 2
**LOC owned:** 300
**Tests:** fast
**Model:** sonnet
**Est. time:** 5 min (2 components, about 300 LOC, fast tests)
**Covers:** Design
**Consumes:** plan_tools.pin_files(text: str) -> list[str] (T1) · plan_tools.pin_owners(plan: Plan, pins: list[str]) -> dict[str, list[str]] (T7) · pt_review.main(argv: list[str]) -> int (existing) · pt_review.build_parser() -> argparse.ArgumentParser (existing)
**Produces:** class PinReport(NamedTuple): lines: list[str]; open: int; ruled: int · plan_tools.pin_section(plan_path: Path, root: Path, base: str | None, ledger: Path) -> PinReport · plan_tools.splice_pin(packet: str, report: PinReport) -> str · plan_tools.pin_packet(argv: list[str]) -> None
e.g. pin_section(<plan without **Pin:**>, root, None, ledger) -> PinReport([], 0, 0)
e.g. splice_pin(text, PinReport([], 0, 0)) -> text
**Review Focus:** state: pin point choice (pin task commit, base, the adding commit); protocol: the packet's two line counts, its head and stdout agree; file: the packet file is byte-identical without `**Pin:**`
**Test code (contracts):** tests/scripts/test_pin_packet_1514.py, each test in a git repo under tmp_path (`git init`, user name and email set, a `git()` helper as in tests/scripts/test_packet_outdated_366.py). Base commit: tests/test_a.py `def test_a():\n    assert 1\n` and src/a.py. Plan `plan.md`: header `**Pin:** tests/test_a.py`, task T1 owning tests/test_a.py. Ledger `.superlite/progress.md` holds `- start <base>`; after a commit "pin" that edits tests/test_a.py it gains `- commit T1 <sha10> pin`.
- `test_unchanged`: lines `Pin point: T1 <sha10>` and `- tests/test_a.py: unchanged`, open 0, ruled 0; the first line starts `## 0d. Pin`, the last is empty.
- `test_changed_after_pin`: then append one line to tests/test_a.py (uncommitted): `- tests/test_a.py: changed after the pin (+1 -0)`, open 1.
- `test_changed_ruled`: as above plus ledger line `- Ruling: pin tests/test_a.py - the reshape renames Store to Repo`: `- tests/test_a.py: changed, ruled: the reshape renames Store to Repo`, open 0, ruled 1.
- `test_missing`: tests/test_a.py deleted: `- tests/test_a.py: missing`, open 1.
- `test_shadow_checkpoint_untracked`: after the pin commit run `git rm --cached tests/test_a.py` (the file stays on disk, untracked, as a shadow checkpoint leaves it): `unchanged`; after appending a line: `changed after the pin (+1 -0)`.
- `test_directory_owner`: T1 owns `tests/`: `Pin point: T1 <sha10>`.
- `test_no_pin_task_uses_base`: the plan's T1 owns another file: `Pin point: base <base10>`, `- tests/test_a.py: unchanged`.
- `test_new_file_pinned_at_its_commit`: spec `design.md` (no tasks) with `**Pin:** tests/test_new.py`, the file added alone in a commit after base: `- tests/test_new.py: unchanged (pinned at <sha10>, the commit that added it)`, open 0.
- `test_new_pin_with_source_change`: as above, but that commit also edits src/a.py: `- tests/test_new.py: no pin point (source changed with or before the pin in <sha10>)`, open 1.
- `test_no_pin_point`: T1 owns the pin file and the ledger has no commit line for T1: `- tests/test_a.py: no pin point (T1 has no commit in the ledger)`, open 1.
- `test_splice_fast_path`: a fake 9-line packet (title `# Review packet: FAST PATH`, a head line `This packet has 9 lines and ends with \`End of packet (9 lines)\`; ...`, a line starting `Nothing is open:`, `## 1. Open incidents`, `- none`, final `End of packet (9 lines)`) with a 3-line report, open 1, ruled 0: title `# Review packet: REVIEW REQUIRED (pin changed)`, the `Nothing is open:` line replaced by `Open items: 1 pin file(s) changed after the pin, missing or without a pin point; 0 ruled (section 0d).`, the section directly before `## 1. Open incidents`, both counts 12. Open 0, ruled 1: the title flips too and the line reads `Open items: 0 pin file(s) changed after the pin, missing or without a pin point; 1 ruled (section 0d).`. Open 0, ruled 0: title and that line unchanged, counts 12.
- `test_splice_open_items_line`: a packet titled `# Review packet: REVIEW REQUIRED` whose head has `Open items: 2 (incidents 2, ...)`, report open 1, ruled 0: the title stays and that line ends ` Pin: 1 open, 0 ruled (section 0d).`.
- `test_splice_counts_only_head_and_end`: an excerpt line holding `End of packet (5 lines)` between them keeps its 5.
- `test_packet_command`: `plan_tools.main(["packet", "--plan", plan, "--root", repo, "--base", base, "--out", out, ...])` (the extra arguments a tmp repo needs: copy them from tests/scripts/test_packet_inline.py). Unchanged pin: the packet holds `## 0d. Pin` and stdout's last line is `pin: 1 file(s), 0 open, 0 ruled`. Changed pin: stdout's last line starts `pin: 1 file(s), 1 open, 0 ruled` and the packet head reports it (title `REVIEW REQUIRED (pin changed)` with `; FAST PATH withdrawn: REVIEW REQUIRED (pin changed)` on stdout, or the `Pin: 1 open` clause). The `**Pin:**` line removed: the file equals the one `pt_review.main` writes with the same arguments.
- `test_packet_abbreviated_out`: `--ou <custom path>` (argparse prefix): the section lands in the custom file.
**Steps:** 1 write the tests, 2 run them: FAIL (keep the red summary line), 3 implement, 4 run them plus tests/scripts/test_pin_lint_1514.py, tests/scripts/test_packet_inline.py and tests/scripts/test_packet_outdated_366.py: PASS.
**Notes:** parse argv with `pt_review.build_parser().parse_args(argv)` (it accepted them already), defaults: root ".", out `<root>/.superlite/review-packet.md`, ledger `<root>/.superlite/progress.md`; the plan is `--spec` with `--inline`, else `--plan`. pin_section reads the text, `pin_files`, and the pin task as the single owner from `pin_owners` over `Plan.load` (a spec without tasks has none; two owners: `no pin point (owned by T1, T2)`). Compare content, never the index: the blob `git show <sha>:<file>` against the bytes on disk; `+A -D` from difflib opcodes over lines. git runs as `subprocess.run([...], cwd=root, capture_output=True, timeout=30)` with paths after `--`. Ledger lines `- commit <id> <sha>` (first one wins) and `- start <sha>` with a bullet-optional regex. A pin file absent at the point, without a pin task: X = the first `git log --reverse --diff-filter=A --format=%H <point>..HEAD -- <file>`; `git diff --name-only <point> X` naming a path that is neither a test path nor a pin gives the source-change line; no X gives `no pin point (not committed)`. Splice edits only the first line (title), the first line starting `This packet has `, the first line starting `Nothing is open:` or `Open items: ` above the first `## ` heading, and the last line matching `^End of packet \(\d+ lines\)$`; the title flips when open + ruled > 0. stdout: `pin: F file(s), K open, R ruled`, plus `; FAST PATH withdrawn: REVIEW REQUIRED (pin changed)` when the title flipped.

## Refactor mode

### T3 refactor mode command · Complexity 2 (O-1) · Est. context 35k
**Owns:** commands/refactor.md, commands/start.md, hooks/mark-inline-flow, README.md, tests/scripts/test_telemetry_session_933.py
**Components:** 2
**LOC owned:** 70
**Tests:** fast
**Model:** sonnet
**Est. time:** 3 min (2 components, about 70 LOC, fast tests)
**Covers:** Design
**Consumes:** none (existing hooks/telemetry.sh)
**Produces:** none (command text and the hook's mode words)
**Review Focus:** protocol: `/superlite:refactor x` and `/superlite:start refactor x` record mode `refactor`
**Test code (contracts):** add to tests/scripts/test_telemetry_session_933.py, shaped like its `/superlite:feature` and `/superlite:start debug` tests (lines 91-119):
- `test_refactor_command_sets_mode`: prompt `/superlite:refactor tidy the store secretword`: one invoke line `("superlite:refactor", "command")`, mode `refactor`.
- `test_start_refactor_sets_mode`: prompt `/superlite:start refactor tidy y`: mode `refactor`.
**Steps:** 1 add the tests, 2 run: FAIL, 3 edit the files below, 4 run them plus tests/regression/test_start_plain_text_cap_1028.py, tests/scripts/test_start_unattended.py, tests/scripts/test_doc_contract.py, tests/scripts/test_sl_form.py and tests/scripts/test_docs_b32_sdd.py: PASS.
**Notes:** commands/refactor.md is the issue's draft (`gh issue view 1514`, section B.1) with two changes: rule 2 ends "The plan header lists the files: `**Pin:** a, b` (an inline build: the same line at the top of `.superlite/design.md`, above its first `##` heading); lint's `PIN:` check makes every task that changes source depend on the pin task."; rule 6 ends "is recorded as `Ruling: pin <file> - <why>` in `.superlite/progress.md` (an inline build: in the design); the review packet's Pin section lists each pin file as unchanged, changed after the pin, ruled or missing." commands/start.md: `refactor` joins the description (`regular, MVP, feature, refactor, debug`), the argument hint (`regular|mvp|feature|refactor|debug`), step 1 (`` `feature`, `refactor` or `debug` ``), step 2 (`Refactor (restructure existing code with its behavior pinned)` after Feature), a bullet `- Refactor: same as \`/superlite:refactor\`.` directly after the Debug bullet (test_start_plain_text_cap_1028 pins the four bullets above it), and the existing-code menu (`Feature, Refactor, Debug, Regular, ...`). hooks/mark-inline-flow: `refactor` joins the `re_st` alternation and the `case` line. README.md: a row after the feature row, `| **Restructure existing code** | "Split the 600-line store module without changing what it does" | \`/superlite:refactor\`: the behaviour is pinned by tests first, the plan removes code before it adds shape, and the final review flags any pin test that changed |`, and `/superlite:refactor <what>` in the Start commands sentence after feature.

### T4 refactor-routing eval case · Complexity 2 (O-1) · Est. context 35k
**Owns:** evals/refactor-routing/case.yaml, evals/refactor-routing/prompt.md, evals/refactor-routing/scaffold.sh, evals/refactor-routing/graders/skill-fired.md, tests/scripts/test_refactor_routing.py, tests/scripts/test_evals_suite.py, docs/testing.md
**Components:** 2
**LOC owned:** 130
**Tests:** fast
**Model:** sonnet
**Est. time:** 3 min (2 components, about 130 LOC, fast tests)
**Covers:** Design
**Consumes:** none (reads commands/refactor.md from T3)
**Produces:** none (eval case files and their tests)
**Review Focus:** file: the scaffold builds a small package with one obvious structural smell and a green test
**Test code (contracts):** tests/scripts/test_refactor_routing.py, modelled on tests/scripts/test_feature_routing.py:
- `test_refactor_command_loads_brainstorming_first`: the `- ` lines of commands/refactor.md are 4; the first starts ``- First, before you read code or ask anything, load `superlite:brainstorming` `` and holds `orchestrator choice`; brainstorming comes before `Read before designing`; no `Ask the orchestrator choice`.
- `test_refactor_scope_rules_name_the_pin`: the file holds `**Pin:** a, b`, `PIN:`, `Ruling: pin <file> - <why>`, `Subtract first` and `no compatibility layer`.
- `test_start_names_refactor`: commands/start.md holds `regular|mvp|feature|refactor|debug` and ``- Refactor: same as `/superlite:refactor`.``.
- `test_refactor_eval_case`: graders/ holds only skill-fired.md, with `type: tool_used`, `tool: Skill`, `brainstorming` and `arm: with-only`; prompt.md starts `/superlite:refactor ` and has no `orchestrator`.
tests/scripts/test_evals_suite.py: `refactor-routing` joins `CASES`, the scaffold set and the routing pairs (`("refactor-routing", "/superlite:refactor ")`). docs/testing.md: `eight cases` becomes `nine cases`.
**Steps:** 1 write the tests, 2 run: FAIL, 3 write the case, 4 run tests/scripts/test_refactor_routing.py and tests/scripts/test_evals_suite.py: PASS; `bash evals/refactor-routing/scaffold.sh` in a scratch folder under the worktree's .build/, then `python3 -m pytest -q` there: PASS; remove the folder.
**Notes:** copy evals/feature-routing/ (case.yaml with `name: refactor-routing`, description "A plain /superlite:refactor request loads brainstorming before anything else.", runs 2, model sonnet, the same limits and tools). scaffold.sh writes pyproject.toml (`name = "orders"`), src/orders/__init__.py, src/orders/report.py where `invoice_total` and `quote_total` each repeat the same 6-line discount computation, and tests/test_report.py asserting both totals for one order. prompt.md: `/superlite:refactor Pull the duplicated discount logic in the orders report into one function without changing any total.`

## Design and review checks

### T5 design and review checks · Complexity 2 (O-1) · Est. context 40k
**Owns:** skills/brainstorming/SKILL.md, skills/writing-plans/SKILL.md, agents/package-reviewer.md, tests/scripts/test_docs_design_checks_1514.py
**Components:** 1
**LOC owned:** 50
**Tests:** fast
**Model:** sonnet
**Est. time:** 3 min (1 component, about 50 LOC, fast tests)
**Covers:** Design
**Consumes:** none
**Produces:** none (prompt text)
**Review Focus:** text: each addition lands once, the size caps hold, no pinned phrase is lost
**Test code (contracts):** tests/scripts/test_docs_design_checks_1514.py:
- `test_brainstorming_data_shape_first`: the bullet below is the line right after the `- **Clear units.**` line; `len(text) <= 10000`.
- `test_writing_plans_shapes_item`: item 8 below is the line after item 7 of the Self-review checklist; the header list holds `` `**Pin:** a, b` ``; `len(text.encode()) < 11960`.
- `test_package_reviewer_clauses`: agents/package-reviewer.md holds the three clauses below verbatim.
**Steps:** 1 write the tests, 2 run: FAIL, 3 edit, 4 run them plus every test that names one of the three files (`grep -rl`): PASS.
**Notes:** brainstorming bullet: `- **Data shape first.** Name the core types and the owner of each piece of state before the logic. States that exclude each other are one type, never flags that must stay in sync; outside data is parsed once at the boundary and trusted inside.` writing-plans item: `8. **Shapes:** no signature carries two flags that must stay in sync, and no loose shape (a dict, a tuple, a bare id string) is repeated across tasks where one named type would do.` writing-plans header list, after the `**Read first:** a, b` entry: `` `**Pin:** a, b` (refactor mode: the files that pin behaviour; lint `PIN:` makes every task that changes source depend on the pin task, and review packet section 0d lists each file) ``. package-reviewer, the "Check, per task" sentence: `nothing extra was built (validation, options or compatibility code the contract does not name counts as extra)`; the "Look for correctness bugs" list gains `tests pinned to internals (they would fail on a change that keeps every observable result)` and `a guard, retry or default that hides a state which should not exist (the finding sits where that state is produced)` before `and Review Focus risks`. Cut wordiness elsewhere in the two capped files to pay for the additions (the standing note's cut rule).

### T6 pin gate docs and reviewer rule · Complexity 2 (O-1) · Est. context 35k
**Owns:** agents/final-reviewer.md, docs/gates.md, docs/tools.md, tests/scripts/test_docs_pin_gate_1514.py
**Components:** 1
**LOC owned:** 40
**Tests:** fast
**Model:** sonnet
**Est. time:** 2 min (1 component, about 40 LOC, fast tests)
**Covers:** Design
**Consumes:** none
**Produces:** none (prompt text and docs)
**Review Focus:** text: the reviewer rule names every open status and keeps the fast-path line's pinned words
**Test code (contracts):** tests/scripts/test_docs_pin_gate_1514.py:
- `test_final_reviewer_pin_rule`: agents/final-reviewer.md has the Pin bullet below right after the `- Fast path:` line, which still holds `` `FAST PATH` ``, `inline`, `` `Full review` `` and `` `Checked:` ``.
- `test_gates_row`: docs/gates.md has a table row starting `| **A refactor keeps its pin** |` naming `PIN:` and `section 0d`.
- `test_tools_rows`: docs/tools.md has rows starting `| plan_tools lint PIN (#1514) |` and `| plan_tools packet Pin section (#1514) |`; the second names `sl pt_review packet`.
**Steps:** 1 write the tests, 2 run: FAIL, 3 edit, 4 run them plus tests/scripts/test_fleet_wait_report_b91.py and tests/scripts/test_packet_inline.py: PASS.
**Notes:** final-reviewer bullet: `- Pin: in a packet with section 0d (a refactor), each \`changed after the pin\`, \`missing\`, \`no pin point\` or \`pin check failed\` line is a finding (tier 2: put the pin file back and adapt the code, or the coordinator records \`Ruling: pin <file> - <why>\`); the fast path does not apply while one is listed; judge a \`changed, ruled:\` line from its reason.` gates row: `| **A refactor keeps its pin** | A plan with \`**Pin:**\`: every task that changes source depends on the pin task, and the review packet lists each pin file as unchanged, changed after the pin, ruled or missing; a change without a \`Ruling: pin <file> - <why>\` line is a final-review finding | lint \`PIN:\`, packet section 0d |`. tools rows: the lint row says what each `PIN:` message means (Design, Lint); the packet row says pin point, statuses, splice place, the fast-path flip, the `pin:` stdout line, and that `sl pt_review packet` called directly has no Pin section.

### T8 pin docs after the plan pass · Complexity 1 (O-1) · Est. context 30k
**Owns:** commands/refactor.md, agents/final-reviewer.md, docs/tools.md, tests/scripts/test_docs_pin_gate_1514.py
**Components:** 1
**LOC owned:** 30
**Tests:** fast
**Model:** sonnet
**Est. time:** 2 min (1 component, about 30 LOC, fast tests)
**Covers:** Design
**Consumes:** none (describes T2 and T7)
**Produces:** none (prompt text and docs)
**Review Focus:** text: the reviewer rule gives a routable location for every open status; docs match T2 and T7
**Test code (contracts):** in tests/scripts/test_docs_pin_gate_1514.py, `test_final_reviewer_pin_rule` asserts the new bullet below; add `test_refactor_inline_pin_commit`: commands/refactor.md holds `An inline build commits the pin before the first source edit.`; `test_tools_rows` also asserts the packet row names `ruled` and `FAST PATH withdrawn` and the lint row names `edges dispatch may skip`.
**Steps:** 1 edit the tests, 2 run: FAIL, 3 edit, 4 run them plus tests/scripts/test_refactor_routing.py, tests/scripts/test_fleet_wait_report_b91.py and tests/scripts/test_packet_inline.py: PASS.
**Notes:** commands/refactor.md rule 2 gains the sentence `An inline build commits the pin before the first source edit.` after the `**Pin:** a, b` sentence. The final-reviewer Pin bullet becomes: `- Pin: in a packet with section 0d (a refactor), each \`changed after the pin\`, \`missing\`, \`no pin point\` or \`pin check failed\` line is a finding (tier 2: put the pin file back and adapt the code, or the coordinator records \`Ruling: pin <file> - <why>\`); cite the pin file's line, or for \`missing\` and \`pin check failed\` the \`**Pin:**\` line of the plan or design. Judge each \`changed, ruled:\` line from its reason; the fast path does not apply while section 0d lists anything but \`unchanged\`.` docs/tools.md: the lint row adds directory and glob owners, the per-pin missing check, the pin task's own source change and the `edges dispatch may skip` message (T7 Test code); the packet row adds the content comparison (index-independent), the two `no pin point` causes, the ruled count that also withdraws FAST PATH, the `Pin:` clause on an `Open items:` line, and the stdout line.

## Review Focus

- plan_tools (library; state, protocol, file): T1 and T2 cases above. Probe entry: none (a CLI module under skills/; its cases are named tests).
- prompt text (commands, skills, agents, docs, eval case): T3-T6 cases above. Probe entry: none (prompt text; no runnable entry).
