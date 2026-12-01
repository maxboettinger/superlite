# Superlite: findings route and worker prime (B403: #1300, #1303, #1310, #1320)

**Goal:** `**Read first:**` entries keep a parenthetical note as a hint instead of breaking at its commas (#1300); `findings route` works in a run without a plan (#1303, main's ruling: route works without a plan); primes, fix briefs and review briefs copy the lead brief's "copy this sentence into every worker brief" sentences (#1310); `findings route --note FILE` appends coordinator notes to every fix brief (#1320).
**Architecture:** `findings.py` gains `worker_rules(sd)` beside `standing_note`, the `--note` option and a plan-free route to one coordinator brief; `build_prime.py` parses Read first entries with notes and adds a `## Worker rules (from the lead brief)` section to every prime kind; `fleet.py`'s review brief copies the same lines; skill docs and `docs/tools.md` name the new behaviour.
**Tech stack:** Python 3.10+ stdlib, pytest through `sl run_tests`.
**Spec:** this file, section Design; issues #1300 #1303 #1310 #1320.
**Detail:** contracts
**Target-min:** 11
**Wave0:** none
**Worktree:** none
**Coverage:** off
**Max chars:** 30000

Global constraints:
- Every new or changed code line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment the existing lines carry; update the module docstring where it states the changed behaviour.
- Never edit files outside your task's Owns. Existing tests stay green; an existing test file changes only when your task Owns it. An existing test whose verdict your change flips outside your Owns: stop and report NEEDS_CONTEXT with the test, the command and both verdicts. No version edits.
- docs/tools.md is append-only: add lines, never reorder, rewrite or delete existing ones.
- A run without a lead brief (`.superlite/briefs/lead.md` absent) keeps every prime, fix brief and review brief byte-identical to today.
- Verify with `sl run_tests --fast <your test files> --task Tn`, then once more with the existing test files your task's Notes name.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b403-findings-and-worker-prime/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

LAYERS: unit, headless, evals

## Design

Ruling: #1300 (lead's): `**Read first:**` splits only at commas outside parentheses (depth count of `(` and `)`, never below 0). Each entry: when the whole entry (backticks stripped) names an existing file or folder, it is the path with no note; else a trailing ` (...)` (the `(` that opens the final `)`, preceded by a space) is the note and the text before it (backticks stripped) the path. The prime lists `- <abs path> (<note>)`, or `- <abs path>` without a note; a missing path warns `build_prime: read first: <abs path> not found` as today, naming the path without its note; a path listed twice keeps its first note. test-cmd.json `read_first` entries take the same note rule (no comma split).
Ruling: #1300 (lead's): writing-plans SKILL.md keeps the pinned header sentence and gains one sentence after it; to stay under the 11960-byte cap of tests/scripts/test_writing_plans_roots_first_831.py, the unpinned list after "it holds the five steps" in the review-plan pointer is cut (review-plan.md itself holds the steps).
Ruling: #1303 (main's ruling: route works without a plan; lead's details): `findings.plan_free(plan)` is true when PLAN is a folder and `plan_tools.run_plan(state.plan_dir(plan))` finds no plan file. Then `route` loads no plan and writes one `task=coordinator` brief for every finding (ids `F-C-<n>`, tier = the highest): `Task: none · run without a plan`, Verify without `--task` and the line "No `--task` here: this run has no plan, so the project's test command runs these files.", and "Commit: none by you: this run has no plan, so no task commits these files. Do not run commit_task; end your report with `commit: held for the coordinator` instead of the commit id. The coordinator commits these files." `--also FILE` adds a file to that brief (an `Extra files (findings route --also; the fix may edit them too): ...` line, and in `files=`); `--also Tn=FILE` raises AlsoError `--also Tn=FILE: this run has no plan, so no task brief; pass --also FILE`. A plan file with no tasks and a missing path keep their errors.
Ruling: #1303 (lead's): the plan-free fixer never commits: in an inline or debug run the coordinator's own uncommitted work shares the tree, so the coordinator commits the fixed files.
Ruling: #1310 (lead's): `findings.worker_rules(sd)` reads `<sd>/briefs/lead-build.md` when it exists (the build lead's brief), else `<sd>/briefs/lead.md`. For each occurrence of `copy this sentence into every worker brief.` in a line, the sentence runs from the last `. ` before it (or the line start) through that phrase; lines of the standing-note block are skipped; duplicates dropped, file order kept.
Ruling: #1310 (lead's): every prime kind (full, slim, mini; the haiku prime is the mini one) gets `## Worker rules (from the lead brief)` with the sentences, one per line, right after its `## Standing note` section (or where it would stand); a sentence that already stands in the prime's plan text (full) or Global constraints (slim, mini), compared without list markers, is left out, and no sentence left means no section. Fix briefs (task and coordinator) put the sentences right after the standing-note lines (blank line between), before the corrections and `Findings:`; `fleet spawn --for-review`/`--package` briefs put them right after the standing note, before `## Coordinator notes`.
Ruling: #1310 [scope] (lead's): the final-review packet (pt_review.py) is not changed: the final reviewer has only Read, Grep and Glob, so neither rule applies to it, and the packet's head is never cut, so extra lines would only trim its excerpts.
Ruling: #1320 (lead's): `findings route --note FILE` reads FILE once and appends `## Coordinator notes`, the line "These notes add to the fix brief above; fix only the findings it lists all the same.", and FILE's text (stripped) to every brief the call writes, after the last line; an empty file adds nothing. A missing file exits 2 with `fleet spawn --note`'s message `error: note not found: <abs>; --note takes the path of a notes file, not inline text: write the notes to a file (for example under .superlite/briefs/) and pass its path`; a note naming paths outside the project, the run folder and the plugin skills folder (`fleet_io.brief_outside`) exits 2 with `fleet.outside_error("note", <abs>, paths, sd)`; both before any brief is written.

Ruling: accept predicted 33.0 min - T1→T4 and T2→T3 share one file each, T4 runs T2's code and the docs describe all four - a few minutes of wall time.

```mermaid
flowchart LR
  LEAD[".superlite/briefs/lead-build.md or lead.md"] --> WR["findings.worker_rules"]
  LEAD --> SN["findings.standing_note"]
  WR --> PR["build_prime: full, slim, mini primes"]
  WR --> FB["findings.route fix briefs"]
  WR --> RB["fleet.for_review review briefs"]
  NOTE["--note FILE"] --> FB
  PLAN["--plan run folder"] --> PF{"findings.plan_free"}
  PF -- yes --> CB["one coordinator brief"]
  PF -- no --> TB["task briefs as today"]
  RF["**Read first:** a (note), b"] --> RFS["build_prime.read_first_section"]
```

## File structure

- `skills/subagent-driven-development/scripts/build_prime.py`: Read first entries with notes (T1); the worker rules section (T4).
- `skills/subagent-driven-development/scripts/findings.py`: `worker_rules`, rules in fix briefs, `--note` (T2); plan-free route (T3).
- `skills/subagent-driven-development/scripts/fleet.py`: rules in review briefs (T4).
- `skills/writing-plans/SKILL.md`: the Read first note sentence (T1).
- `skills/subagent-driven-development/SKILL.md`, `skills/subagent-driven-development/fixing.md`, `skills/systematic-debugging/SKILL.md`, `docs/tools.md`: docs (T5).

```mermaid
flowchart LR
  T1[build_prime read first notes]
  T2[findings worker rules and note]
  T3[findings route without a plan]
  T4[primes and review briefs carry rules]
  T5[docs]
  %% taskgraph
  T1 --> T4
  T2 --> T3
  T2 --> T4
  T3 --> T5
  T4 --> T5
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 findings worker rules and note :t2, 0, 443s
  T4 primes and review briefs carry rules :t4, 443, 429s
  T5 docs :t5, 872, 361s
  section lane 2
  T1 build_prime read first notes :t1, 0, 434s
  T3 findings route without a plan :t3, 443, 398s
```

critical path: T2 → T4 → T5 (20.5 min) · peak width 2 · predicted build 20.5 min · predicted total ≈ 33.0 min (target ✗ 11.0)

## Scripts

**Probe entry:** none (CLI scripts; every case is a named test in its task)
Review Focus: cli; protocol (`route` flags, exit codes), encoding (parentheses, backticks, commas in entries), state (which lead brief file, which runs are plan-free), file (no brief written on a refused note).

### T1 build_prime read first notes · Complexity 4 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/build_prime.py, skills/writing-plans/SKILL.md, tests/scripts/test_build_prime_read_first_notes_1300.py
**Components:** 2
**LOC owned:** 130
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Produces:** build_prime.read_first_entries(text: str) -> list[str], e.g. read_first_entries("AGENTS.md (rules 1 to 9), spec.md (sections 4 to 6, 9, 10)") -> ["AGENTS.md (rules 1 to 9)", "spec.md (sections 4 to 6, 9, 10)"]; read_first_entries(" a.md, `b.md` ,") -> ["a.md", "`b.md`"] · build_prime.split_note(entry: str, root: Path) -> tuple[str, str], e.g. split_note("AGENTS.md (rules 1 to 9)", root) -> ("AGENTS.md", "rules 1 to 9"); split_note("notes (draft).md", root holding that file) -> ("notes (draft).md", ""); split_note("`spec.md` (sections 4 to 6)", root) -> ("spec.md", "sections 4 to 6")
**Review Focus:** in tmp root R with AGENTS.md and spec.md, `read_first_section(plan, R)` where the plan header is `**Read first:** ...`: `test_comma_inside_parens_not_split` (the #1300 line gives exactly `- R/AGENTS.md (rules 1 to 9)` and `- R/spec.md (sections 4 to 6, 9, 10)`, stderr empty); `test_backticked_path_with_note` (`` `AGENTS.md` (rules 1 to 9) `` -> `- R/AGENTS.md (rules 1 to 9)`); `test_file_name_with_parens_kept` (existing `notes (draft).md` -> `- R/notes (draft).md`); `test_missing_path_with_note_warns_path` (`gone.md (x)` -> `- R/gone.md (x)`, stderr `build_prime: read first: R/gone.md not found`); `test_plain_entries_unchanged` (`AGENTS.md, spec.md` as today); `test_duplicate_path_first_note_wins` (`AGENTS.md (one), AGENTS.md (two)` -> one line `(one)`); `test_nested_parens_note` (`AGENTS.md (see (x), y)` -> `- R/AGENTS.md (see (x), y)`); `test_testcmd_read_first_note` (test-cmd.json `read_first` ["AGENTS.md (rules 1 to 9)"] -> `- R/AGENTS.md (rules 1 to 9)`); `test_unbalanced_close_paren` (`a.md), spec.md` -> two entries); `test_writing_plans_names_note` (SKILL.md holds "A Read first entry may end in a `(note)` after its path; the prime lists the path with that note as a hint." and is under 11960 bytes).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- `read_first_section` (build_prime.py:240): replace the `split(",")` at :249 with `read_first_entries`; per raw entry use `split_note(x, root)` before the path lookup at :257; output `- {s} ({note})` when a note exists. Update the module docstring (:16).
- skills/writing-plans/SKILL.md line 31: insert, right after the sentence ending `global constraints (exact values copied from the spec: version floors, names, formats).`, one space and the sentence `A Read first entry may end in a `(note)` after its path; the prime lists the path with that note as a hint.`; on line 22 replace `it holds the five steps (review plan, show it and end the turn, `orchestrator approve --review`, machine plan, fixes after the yes).` with `it holds the five steps.` Change nothing else in that file.
- Fixture style: tests/scripts/test_build_prime_read_first_604.py (`cfg`, `touch`, `LEAD`).
- Also run: tests/scripts/test_build_prime_read_first_604.py tests/scripts/test_writing_plans_roots_first_831.py tests/scripts/test_writing_plans_split_684.py tests/scripts/test_slim_prime.py

### T2 findings worker rules and note · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/findings.py, tests/scripts/test_findings_rules_note_1310_1320.py
**Components:** 2
**LOC owned:** 160
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Produces:** findings.worker_rules(sd: Path) -> list[str], e.g. lead.md lines ["Build: x, the test layers. Builds: the verdict is `sl run_tests`; copy this sentence into every worker brief.", "Simulators: append each UDID to /w/.superlite/simulators.txt; copy this sentence into every worker brief.", "Other."] -> ["Builds: the verdict is `sl run_tests`; copy this sentence into every worker brief.", "Simulators: append each UDID to /w/.superlite/simulators.txt; copy this sentence into every worker brief."]; no briefs folder -> [] · findings.with_note(text: str, note: str | None) -> str, e.g. with_note("# Fix\n", "Rule A\n") -> "# Fix\n\n## Coordinator notes\n\nThese notes add to the fix brief above; fix only the findings it lists all the same.\n\nRule A\n"; with_note("# Fix\n", "  \n") -> "# Fix\n"
**Review Focus:** `test_worker_rules_from_lead_md` (Produces example); `test_worker_rules_prefers_lead_build` (lead-build.md `Simulators: B; copy this sentence into every worker brief.`, lead.md `Simulators: A; ...` -> only B's); `test_worker_rules_none` ([]); `test_worker_rules_skip_note_block` (a four-space line under `backlog_brief.NOTE_HEAD` holding the phrase is not returned); `test_worker_rules_dedup`; `test_fix_brief_rules_after_note` (lead.md with NOTE_HEAD block and both sentences: task brief holds the note, a blank line, then both sentences, all before `Findings:`); `test_coordinator_brief_rules`; `test_route_note_every_brief` (two task briefs both end with the with_note block holding the file's text); `test_route_note_missing_file_exits_2` (`main(["route", "--plan", P, "--note", "nope.md", R])` -> 2, stderr starts `error: note not found:`, no `fix-*.md` written); `test_route_note_outside_path_exits_2` (note names an existing file outside root and run folder -> 2, stderr holds `names paths outside the project`, no brief); `test_route_empty_note_no_section`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- `worker_rules` sits right after `standing_note` (findings.py:214); add it to the docstring's `Library:` line. In `route` (:508) build the note block once: `standing_note(sd)` lines, then (blank line between when both exist) `worker_rules(sd)`; pass that block as `note` to `brief_text` and `coordinator_text`, so no signature changes there.
- `--note`: `route(..., coord_note: str | None = None)` applies `with_note` to each brief text before `write_text`; `main` adds `r.add_argument("--note", metavar="FILE", help="path to a notes file appended as ## Coordinator notes to every fix brief; inline text is not accepted")`, reads and checks it before `route` (exact errors in the Design ruling; `fleet` and `fleet_io` imported lazily, as findings does today).
- Fixtures: tests/scripts/test_findings_brief_603.py (`run`, `f`, `LEAD`, `NOTE`), tests/scripts/test_fleet_note_rules_1107.py (outside note).
- Also run: tests/scripts/test_findings_brief_603.py tests/scripts/test_findings_route.py tests/scripts/test_findings_route_send_1069.py tests/scripts/test_findings_brief_text_1243.py tests/scripts/test_standing_note_unquoted_1264.py tests/scripts/test_brief_quoted_text_1089.py

### T3 findings route without a plan · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/findings.py, tests/scripts/test_findings_plan_free_1303.py
**Components:** 1
**LOC owned:** 140
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Produces:** findings.plan_free(plan: Path) -> bool, e.g. plan_free(<run folder holding only fleet.json>) -> True; plan_free(<run folder holding plan.md>) -> False; plan_free(<a plan file>) -> False; plan_free(<missing path>) -> False
**Review Focus:** with a run folder sd (no plan file) inside a git root holding a.py and b.py: `test_plan_free_cases` (Produces examples); `test_route_without_plan_one_coordinator_brief` (findings in a.py tier 1 and b.py tier 2 -> one line `fixer tier=sonnet-high brief=<sd>/briefs/fix-F-C-1.md files=a.py,b.py task=coordinator`; brief holds `Task: none · run without a plan`, the No-`--task` and Commit lines of the Design ruling, no `commit_task`); `test_main_route_without_plan_exits_0`; `test_plan_free_also_file` (`--also c.py` -> brief line `Extra files (findings route --also; the fix may edit them too): c.py`, files=a.py,b.py,c.py); `test_plan_free_also_task_form_exits_2` (`--also T1=c.py` -> 2, stderr names "this run has no plan"); `test_plan_free_ledger_rows` (findings.jsonl rows state routed, ids F-C-1, F-C-2); `test_plan_without_tasks_still_refused` (plan.md with no tasks -> 2, `plan has no tasks`); `test_missing_plan_path_still_refused` (`--plan nope.md` -> 2, `plan not found`); `test_plan_free_brief_keeps_note_and_rules` (lead.md with both worker sentences and `--note` file: the brief holds both).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- `route` (findings.py:457): when `plan_free(plan)`, skip `pt.Plan.load` and `pt.resolve_plan` (:463-466), use `tasks = []`, `plan_file = None`; every finding then lands in group "C". Give `coordinator_text` `plan_free: bool = False` and `extras=()`, and `shared_lines` `plan_free: bool = False` for the No-`--task` line; with `plan_free=False` every text stays byte-identical. `--also` (:491-503): in plan-free mode add plain `FILE` values to the coordinator brief's extras, refuse `Tn=FILE`.
- `plan_tools.run_plan` (plan_tools.py:68) and `state.plan_dir` resolve the run folder; `plan_tools.resolve_plan` (:82) shows the condition. Update the module docstring.
- Fixtures: tests/scripts/test_findings_route.py (`run`, `f`, report writer), tests/scripts/test_findings_brief_603.py.
- Also run: tests/scripts/test_findings_route.py tests/scripts/test_findings_brief_603.py tests/scripts/test_findings_route_484.py tests/scripts/test_findings_reroute_1155.py tests/scripts/test_findings_rules_note_1310_1320.py tests/scripts/test_findings_task_verify_744.py

### T4 primes and review briefs carry rules · Complexity 3 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/build_prime.py, skills/subagent-driven-development/scripts/fleet.py, tests/scripts/test_prime_worker_rules_1310.py
**Components:** 2
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Produces:** build_prime.rules_section(sd, skip=()) -> str, e.g. sd whose lead.md holds `Simulators: S; copy this sentence into every worker brief.` -> "## Worker rules (from the lead brief)\n\nSimulators: S; copy this sentence into every worker brief."; the same with skip ["- Simulators: S; copy this sentence into every worker brief."] -> ""; sd None -> ""
**Review Focus:** with a plan and `<sd>/briefs/lead.md` holding a standing-note block and both sentences: `test_slim_prime_rules_after_note` (slim prime holds the rules section right after `## Standing note`'s section, before `## Corrections` or `## Background`); `test_full_prime_rules`; `test_mini_prime_rules` (`--tier haiku`); `test_rules_skip_constraint_duplicate` (Global constraints hold `- Simulators: ...` verbatim: slim prime's section holds only the Builds sentence); `test_rules_all_duplicates_no_section`; `test_no_lead_md_prime_unchanged` (bytes equal to a build without briefs); `test_review_brief_rules_before_coordinator_notes` (`for_review` brief: standing note, then both sentences, then `## Coordinator notes`); `test_review_brief_without_lead_md_unchanged`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- T2's `findings.worker_rules(sd: Path) -> list[str]` (committed before this task starts; see `sl task T2`) gives the sentences. `rules_section` sits after `note_section` (build_prime.py:271); compare with `findings._note_key` on both sides. Add it after `nt_` in `build` (:330, skip = the plan's lines), `build_slim` (:389, skip = `cons`) and `build_mini` (:415, skip = `cons`). Update the module docstring.
- fleet.py `for_review` (:1100-1104): after the standing note, append `findings.worker_rules(sd)` lines (blank line before) when any; then the existing `--note` block. Update the module docstring line at :45.
- Fixtures: tests/scripts/test_prime_standing_note_738.py, tests/scripts/test_review_brief_note_738.py, tests/scripts/test_build_prime_both_tiers_735.py.
- Also run: tests/scripts/test_prime_standing_note_738.py tests/scripts/test_review_brief_note_738.py tests/scripts/test_build_prime_both_tiers_735.py tests/scripts/test_prime_corrections.py tests/scripts/test_prime_trim_914.py tests/scripts/test_fleet_for_review_422.py tests/scripts/test_build_prime_read_first_notes_1300.py

## Docs

**Probe entry:** none (docs only)

### T5 docs · Complexity 1 (O-1) · Est. context 25k
**Owns:** skills/subagent-driven-development/SKILL.md, skills/subagent-driven-development/fixing.md, skills/systematic-debugging/SKILL.md, docs/tools.md
**Components:** 1
**LOC owned:** 20
**Tests:** fast cmd=grep -qF 'a run without a plan too); then' skills/subagent-driven-development/SKILL.md && grep -qF 'routes every finding to one `task=coordinator` brief' skills/subagent-driven-development/fixing.md && grep -qF '`--note FILE` appends FILE under `## Coordinator notes`' skills/subagent-driven-development/fixing.md && grep -qF 'except for a final review' skills/systematic-debugging/SKILL.md && grep -qF 'without a plan (#1303) |' docs/tools.md && grep -qF 'route --note FILE` (#1320) |' docs/tools.md && grep -qF 'Worker rules (#1310) |' docs/tools.md && grep -qF 'Read first notes (#1300) |' docs/tools.md && python3 -c "import sys; sys.exit(len(open('skills/subagent-driven-development/SKILL.md', encoding='utf-8').read()) > 13500)" && git diff --numstat HEAD -- docs/tools.md | awk '$2 != 0 {exit 1}'
**Model:** haiku
**Kind:** mechanical
**Review Focus:** each edit below verbatim; SDD SKILL.md at most 13500 characters; docs/tools.md diff adds lines only.
**Steps:** 1 run the cmd= check: FAIL, 2 make the edits, 3 run: PASS
**Notes:**
- skills/subagent-driven-development/SKILL.md, Final review step 4: replace ``Send all to fixers (`fixing.md`); then `commit_task Tn` per owning task (`--claim F --ruling TEXT` for files outside Owns)`` with ``Send all to fixers (`fixing.md`; a run without a plan too); then `commit_task Tn` per owner (`--claim F --ruling TEXT` outside Owns)``.
- skills/subagent-driven-development/fixing.md: at the end of the paragraph that starts `**Fleet on:**` (after `names the worktree's `sl` for the tools it touches.`) append, after one space: ``It also copies the lead brief's sentences that end "copy this sentence into every worker brief." (`Builds:`, `Simulators:`; from `lead-build.md` when it exists). `--note FILE` appends FILE under `## Coordinator notes` to every brief the call writes (a notes file, never inline text), as `fleet spawn --note` does for review briefs.``
- fixing.md: after the paragraph that starts `A file no task owns goes to the closest committed task`, add one blank line and the paragraph: ``A run without a plan (an inline build, `/superlite:debug`): `"$SL" findings route --plan .superlite <report json>...` routes every finding to one `task=coordinator` brief (`Task: none · run without a plan`); `--also F` adds a file to it. Its fixer does not commit (`commit: held for the coordinator`): commit its files yourself once the fix is in. A run folder that names a plan file keeps the task routing, and a plan with no tasks is still refused.``
- skills/systematic-debugging/SKILL.md: replace ``fix-only agents run only inside a plan run (`subagent-driven-development/fixing.md`).`` with ``fix-only agents run only inside a plan run (`subagent-driven-development/fixing.md`), except for a final review's findings: `sl findings route --plan .superlite <report.json>` routes them without a plan to one brief whose files you commit.``
- docs/tools.md: directly after the row starting ``| `build_prime` |`` insert: ``| `build_prime` Read first notes (#1300) | `**Read first:**` splits only at commas outside parentheses; an entry that names no file keeps a trailing `(note)` as a hint (`- <abs path> (<note>)`) and looks up the path before it; test-cmd.json `read_first` entries take the same note rule. |``
- docs/tools.md: directly after the row starting ``| `findings route --send` (#1069) |`` insert three rows: ``| `findings route` without a plan (#1303) | `--plan <run folder>` whose stable.json, pool.json and plan.md name no plan file (an inline build, `/superlite:debug`) routes every finding to one `task=coordinator` brief (`Task: none · run without a plan`, no `--task` on its Verify line, `commit: held for the coordinator`); `--also FILE` adds a file to it, `--also Tn=FILE` exits 2. A plan file with no tasks and a missing path still exit 2. |`` then ``| `findings route --note FILE` (#1320) | Appends FILE under `## Coordinator notes` ("These notes add to the fix brief above; fix only the findings it lists all the same.") to every fix brief the call writes; a missing file, or a note naming paths outside the project, the run folder and the plugin skills folder, exits 2 before any brief with `fleet spawn --note`'s errors. |`` then ``| Worker rules (#1310) | Every prime (full, slim, mini/haiku) gets `## Worker rules (from the lead brief)` after its standing note, and every `findings route` fix brief and `fleet spawn --for-review`/`--package` review brief copies the same lines after the standing note: each sentence of `.superlite/briefs/lead-build.md` (else `lead.md`) that ends "copy this sentence into every worker brief." (`Builds:`, `Simulators:`), minus one the prime's plan text or Global constraints already hold. Without a lead brief, output is unchanged. |``
- Verify: `sl run_tests --task T5` runs the cmd= check; then `sl run_tests --fast tests/scripts/test_debug_inline_wording.py tests/scripts/test_docs_683.py tests/scripts/test_orchestrator.py tests/scripts/test_stale_tool_names_895.py tests/scripts/test_docs_684_stale.py --task T5`.

## Self-review

Coverage: #1300 T1 (+ T5 row), #1303 T3 (+ T5 docs), #1310 T2 and T4 (+ T5 rows), #1320 T2 (+ T5 rows). Shared files are serialized by edges (T1→T4 build_prime.py, T2→T3 findings.py). No placeholders.
