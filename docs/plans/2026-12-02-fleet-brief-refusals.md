# Superlite B417: fleet brief refusals name every rule, Output: lines parse one way, shared lock paths pass, holds do not block reviews (#1363, #1364, #1373)

**Goal:** a research or writer brief's `Output:` line is read by one parser that accepts a list marker, a bold label, backticks and a trailing note, and refuses an `Output:` line without a path instead of silently dropping the write rule; `fleet send --brief` refuses a brief whose `Output:` file the research worker cannot write; spawn, send and `brief check` warn on a research brief asking for the web without `--web` and on a checker brief naming a simulator UDID; a refused brief prints every failing rule plus one line naming all brief rules; a path the lead brief lists as a shared machine-wide path passes the #1015 check; a held task no longer blocks its sharers' review.
**Architecture:** pure helpers in `fleet_roles.py` (parser, argv reader, warnings, rules text) and `backlog_brief.py` (shared-paths reader, CODE_RULE text); `fleet.py` (spawn, `brief check`, `--for-review`) and `fleet_io.py` (`send --brief`, `brief_refusal`, `brief_outside`, review hints) call them.
**Tech stack:** Python 3.10+ stdlib, pytest (through `sl run_tests`).
**Spec:** this file, section Design; issues #1363, #1364, #1373.
**Detail:** contracts
**Target-min:** 11
**Wave0:** none
**Coverage:** off
**Max chars:** 25000

Global constraints:
- Every new or changed code line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment the existing lines carry.
- Existing error texts stay byte-identical unless a task names the change: the brief-location line (`fleet_io.brief_refusal`), `fleet.outside_error`, `fleet.report_refusal`, `writer brief F names no Output: <file> line` (docs and tests pin them).
- Only the files a task Owns change; a test file another task owns stays untouched. Run `sl` as an executable; verify with `sl run_tests --fast <own test files> --task Tn`. No version edits. `uv run ty check` stays clean for the changed files.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b417-fleet-brief-refusals/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.
- Do not touch: skills/subagent-driven-development/scripts/fleet_placement.py, skills/subagent-driven-development/scripts/findings.py, skills/subagent-driven-development/scripts/pt_review.py, docs/fleet.md (other batches hold them).

Ruling: one parser `fleet_roles.output_line` (leaf module, no import of fleet.py) accepts what fleet_placement's OUTPUT regex accepts plus `**Output**:`, and is line-local (a bare `Output:` no longer takes the next line); fleet_placement.py keeps its own regex until its batch (B415) ends: follow-up (because B415 holds the file) - cost if wrong: the two parsers still differ on `**Output**:` and on a path-less line until the follow-up.
Ruling: the label is case-sensitive `Output` at a line start (after an optional `-`, `*`, `+`, `>` or `1.`/`1)` marker and `**`/`__` bold), as both parsers read it today; the first such line counts; its first word (backticks, quotes and `*` stripped, trailing `.,;:)` dropped) is the path when it holds a `/` not at its end or a `<word>.<word>` name; any other first labelled line (`Output:`, `Output: none`, `**Output:** a table`) is refused for research and writer briefs (because the issue asks for an error, never a silent Write refusal) - cost if wrong: a research brief that used `Output:` as prose must reword it.
Ruling: `send --brief` reads the worker's write and web rules from its recorded `launch.argv` (`--allowedTools` slice), not new record keys (because every record since #577 holds the argv, restore and resume reuse it, and remote records hold it too) - cost if wrong: none.
Ruling: a simulator is detected by an uppercase UDID only (`[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}`; simctl prints uppercase, session ids are lowercase); a device type name (`iPhone 17 Pro`) is how a checker brief picks its own simulator's model and gets no warning - cost if wrong: a brief naming a device only by name gets no warning.
Ruling: "the checker says up front when it uses another device" is the send's preface for a checker brief that names a UDID (`fleet_roles.checker_preface`), not a change to agents/checker.md (because only those briefs need it and the preface rides on every spawn and send) - cost if wrong: one agents/checker.md line later.
Ruling: #1364 is fixed in `fleet_io.brief_outside`: a token on the lead brief's `Standing note: shared machine-wide paths` line passes wherever a brief, packet, note or plan names it; indented blocks get no general exemption (because a CommonMark list continuation is indented too, and the note block already reads as text since B313/B388) - cost if wrong: an indented lock path that no lead brief lists stays refused.
Ruling: the all-rules line is printed by the callers (spawn, `brief check`, `send --brief`) after the refusal lines, once, and never after `error: brief not found`; `brief_refusal` returns the location line and the named-paths line joined by a newline when both fail - cost if wrong: one more stderr line per refusal.
Ruling: held tasks (an unreleased `- Hold Tn:` ledger line, `next_tasks.held_tasks`) are dropped from `waiting` in both `fleet spawn --for-review` and the `review:` hints (`fleet_io._hint_state`), so the two never disagree - cost if wrong: a held task later released and committed is reviewed alone, not with its group.
Ruling: [scope] backlog-main.md's line naming the brief rules is a follow-up, not built here (because open run B418 owns backlog-main.md); docs/fleet.md (B415 holds it) gets the docs follow-up too - cost if wrong: main's helpers line names the rules one batch later.
Ruling: accept predicted total over the 11 min target: T1 -> T3 and T1 -> T4 are forced (both consumers call the parser and helpers T1 writes) - cost if wrong: a few minutes of wall time.
LAYERS: unit

```mermaid
flowchart LR
  B[brief file] --> FR["fleet_roles: output_line, brief_warnings, checker_preface, BRIEF_RULES"]
  L[lead.md] --> BB["backlog_brief.shared_paths"]
  FR --> SP["fleet.py: spawn, brief check, research_output"]
  FR --> SE["fleet_io: send --brief, argv_rules check"]
  BB --> BO["fleet_io.brief_outside"]
  BO --> SP
  BO --> SE
  H["progress.md holds"] --> RV["fleet.py --for-review"]
  H --> HI["fleet_io review hints"]
```

## Design

### 1. Output: lines (#1363 parts 1 and 3)
`fleet_roles.output_line(text)` returns `(path, None)`, `(None, bad_line)` or `(None, None)`. `fleet._output_line` resolves the path as today (relative to `state.project(sd)`, inside the project or the run folder) and raises `ValueError` for a bad line, so writer and research spawns and `brief check` refuse it. `fleet send Wn --brief F` to a research worker refuses (exit 2, before any prompt) a brief whose `Output:` file is not the file the worker's argv grants, naming what it may write and a `sl fleet spawn` line for the brief.

### 2. What the worker gets (#1363 parts 2 and 4)
A research spawn prints one stderr line naming its write file (or nothing) and its web state. `brief_warnings` (stderr, never an exit code) flags a research brief naming WebSearch, WebFetch, web research, web search or official docs without `--web`; `brief check` takes `--web`. `CODE_RULE` names the `Output:` line and `--web`.

### 3. One refusal lists every rule (#1363 part 5)
`brief_refusal` no longer stops at the location rule; spawn prints every `brief_problems` line, not only the first; spawn, `brief check` and send end a refusal with `BRIEF_RULES` (backlog-main.md's line is a follow-up).

### 4. Checker brief naming a simulator (#1363 part 6)
Spawn, `brief check --role checker` and send warn on a UDID; the brief's send carries `checker_preface`.

### 5. Shared machine-wide paths (#1364)
`backlog_brief.shared_paths(sd)` reads the lead brief's shared-paths line; `fleet_io.brief_outside` drops those tokens.

### 6. Holds (#1373)
`--for-review` and the hints skip held, uncommitted sharers.

## File structure
- `skills/subagent-driven-development/scripts/fleet_roles.py`: parser, argv reader, warnings, preface, rules text (T1).
- `skills/subagent-driven-development/scripts/backlog_brief.py`: `shared_paths`, CODE_RULE (T2).
- `skills/subagent-driven-development/scripts/fleet.py`: spawn, brief check, `_output_line`, `--for-review` (T3).
- `skills/subagent-driven-development/scripts/fleet_io.py`: send, `brief_refusal`, `brief_outside`, hints (T4).

## Task graph
```mermaid
flowchart LR
  T1[roles helpers]
  T2[shared paths reader]
  T3[spawn side]
  T4[send side]
  %% taskgraph
  T1 -->|hard| T3
  T1 -->|hard| T4
  T2 -->|hard| T4
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 roles helpers :t1, 0, 629s
  T3 spawn side :t3, 629, 635s
  section lane 2
  T2 shared paths reader :t2, 0, 553s
  T4 send side :t4, 629, 635s
```

critical path: T1 → T3 (21.1 min) · peak width 2 · predicted build 21.1 min · predicted total ≈ 37.6 min (target ✗ 11.0)

## Package: fleet briefs
App type: CLI (fleet spawn, send, brief check) over library helpers. Categories: protocol (flags, exit codes, stderr lines), encoding (markdown markers, backticks, bold), file (relative paths, linked worktree, missing lead.md), state (holds, released holds).
Specific risks: a parser that grants a write to a prose word; the all-rules line breaking an exact-stderr test; a shared lock path matched as a substring of another path; a released hold still skipped.
**Probe entry:** none (library helpers and CLI paths that start panes; the cases are named tests).

### T1 roles helpers · Complexity 3 · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/fleet_roles.py, tests/scripts/test_fleet_roles_brief_1363.py
**Components:** 2
**LOC owned:** 170
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 3 min (2 components, about 170 LOC, fast tests)
**Covers:** 1, 2, 3, 4
**Consumes:** none
**Produces:** fleet_roles.output_line(text: str) -> tuple[str | None, str | None] · fleet_roles.argv_rules(argv: list[str]) -> tuple[str | None, bool] · fleet_roles.brief_warnings(text: str, role: str, web: bool) -> list[str] · fleet_roles.checker_preface(text: str) -> str · fleet_roles.BRIEF_RULES: str
e.g. output_line("Output: a.md\n") -> ("a.md", None)
e.g. output_line("- **Output:** `docs/r.md` (the answer)\n") -> ("docs/r.md", None)
e.g. output_line("Output:\n") -> (None, "Output:") · output_line("**Output:** a table\n") -> (None, "**Output:** a table") · output_line("no label\n") -> (None, None)
e.g. argv_rules(["claude", *research_tail("/p/r.md", True)]) -> ("/p/r.md", True) · argv_rules(["claude", *research_tail()]) -> (None, False) · argv_rules([]) -> (None, False)
e.g. brief_warnings("Use WebSearch for the docs.", "research", False) -> ["warning: the brief asks for web access ('WebSearch') but the research worker has no WebSearch or WebFetch; spawn it with --web (#1363)"] · same text with web=True -> []
e.g. brief_warnings("Check on 0A1B2C3D-0000-1111-2222-333344445555.", "checker", False) -> ["warning: the brief names simulator 0A1B2C3D-0000-1111-2222-333344445555; a checker checks on its own simulator (agents/checker.md), so say in the brief whether the check needs that device's state; the checker is told to name the device it used on its report's first line (#1363)"]
e.g. checker_preface("Check on 0A1B2C3D-0000-1111-2222-333344445555.") -> "Your brief names simulator 0A1B2C3D-0000-1111-2222-333344445555: say on your report's first line which device you checked on and, if it is not that one, why (#1363)." · checker_preface("no device") -> ""
**Review Focus:** encoding: `test_output_line_forms` (bare, `- `, `* `, `1. `, `> `, `**Output:**`, `**Output**:`, `__Output:__`, backticked, quoted, trailing note, trailing period each give the path); `test_output_line_bad_lines` (`Output:`, `Output: none`, `Output: docs/`, `Output: ..`, `**Output:** a table` each give `(None, line.strip())`); `test_output_line_is_line_local` (`Output:\na.md\n` -> `(None, "Output:")`); `test_output_line_first_label_wins`; `test_output_line_lowercase_is_no_label` (`output: a.md` -> `(None, None)`); protocol: `test_argv_rules_reads_allowed_slice_only` (an `Edit(//x)` after `--disallowedTools` is not a grant); `test_argv_rules_examples`; `test_web_warning_terms` (WebSearch, WebFetch, "web research", "web search", "official docs", "official documentation", any case; checker or implementer role gives []); `test_udid_lowercase_is_no_simulator` (a lowercase session uuid gives no warning and `checker_preface` ""); `test_two_udids_one_warning` (comma-joined, first-seen, deduplicated); `test_brief_rules_text` (BRIEF_RULES equals the Notes text).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** path token rule: has a `/` not at its end, or matches `\w\.\w`. `argv_rules` reads the tokens after each `--allowedTools` up to the next token starting with `--`; `Edit(/<abs>)` (research_tail writes `"Edit(/" + "/p/r.md" + ")"`) gives `/p/r.md`; web is True when `WebSearch` is in that slice. Simulator text: one warning naming all UDIDs, `, `-joined. BRIEF_RULES = `brief rules (#1363): the brief file lies in the project, the run folder or the plugin skills folder; it names no existing path outside them, except in a fenced code block, on a line that starts with "Do not touch:" or "Off-limits:", in the copied standing note or as a shared machine-wide path the lead brief lists; it never names the worker's report file (<run folder>/fleet/reports/<label>.md or .json); a writer's or research worker's one writable file is the brief's Output: <file> line, inside the project or the run folder, fixed when the worker is spawned; a research worker has WebSearch and WebFetch only when spawned with --web.`

### T2 shared paths reader · Complexity 2 · Est. context 22k
**Owns:** skills/subagent-driven-development/scripts/backlog_brief.py, tests/scripts/test_backlog_brief_shared_1364.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Est. time:** 1.5 min (1 component, about 70 LOC, fast tests)
**Covers:** 2, 5
**Consumes:** none
**Produces:** backlog_brief.shared_paths(sd: Path) -> list[str]
e.g. shared_paths(sd) where sd/briefs/lead.md holds the line `REF_SHARED.format(items="/shared/x.lock; /shared/y.sock")` -> ["/shared/x.lock", "/shared/y.sock"]
e.g. shared_paths(sd) with no sd/briefs/lead.md -> []
e.g. shared_paths(sd) where lead.md has no shared-paths line, or is not valid UTF-8 -> []
**Review Focus:** file: `test_shared_paths_reads_ref_shared_line` (built from `REF_SHARED.format(...)`, so the reader follows the constant); `test_shared_paths_missing_or_unreadable` (no file, no line, bytes `b"\xff\xfe"`); `test_shared_paths_strips_trailing_period` (an item `/shared/x.lock.` gives `/shared/x.lock`); `test_code_rule_names_output_and_web` (`"Output: <abs file>" in CODE_RULE and "--web" in CODE_RULE and "verify" not in CODE_RULE`).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** the line starts with `REF_SHARED`'s text before `{items}`; items are the text between that prefix and the final ` (#1279).`, split on `"; "`, each stripped and with a trailing `.` dropped. CODE_RULE gains, before its final `; read a file yourself only when you are about to rule on it.`: `; a research brief's one writable file is its \`Output: <abs file>\` line (the path as the first word after the label), and \`--web\` gives the worker WebSearch and WebFetch`.

### T3 spawn side · Complexity 4 · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/fleet.py, tests/scripts/test_fleet_spawn_brief_rules_1363.py, tests/scripts/test_fleet_review_hold_1373.py, tests/scripts/test_fleet_brief_check_1250.py
**Components:** 2
**LOC owned:** 190
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 4 min (2 components, about 190 LOC, fast tests)
**Covers:** 1, 2, 3, 4, 6
**Consumes:** fleet_roles.output_line(text: str) -> tuple[str | None, str | None] (T1) · fleet_roles.brief_warnings(text: str, role: str, web: bool) -> list[str] (T1) · fleet_roles.checker_preface(text: str) -> str (T1) · fleet_roles.BRIEF_RULES: str (T1)
**Produces:** fleet._output_line(brief, root, sd, who) -> Path | None (raises ValueError for a bad Output: line)
**Review Focus:** protocol: `test_spawn_prints_every_problem_then_rules` (a research brief outside the project that also names an outside path and its own report file: stderr holds the location line, the named-paths line, the report line, then BRIEF_RULES as the last line; exit 2, no pane); `test_brief_not_found_has_no_rules_line`; `test_research_bold_output_gets_edit_rule` (`**Output:** r.md` -> launch argv holds `Edit(/<proj>/r.md)`); `test_research_bad_output_refused` (`Output: none` -> exit 2, stderr starts `error: research brief ` and holds `has an Output: line without a file path`); `test_writer_bad_output_refused`; `test_relative_output_in_linked_worktree` (a run folder in a linked worktree, `Output: docs/research/x.md` -> Edit rule under that worktree); `test_research_spawn_prints_write_and_web` (stderr `research worker: writes <abs>; web: off (#1363)`, and `writes nothing; web: on` with --web and no Output); `test_spawn_web_warning` (brief naming WebSearch, no --web -> the T1 warning on stderr, spawn goes on; with --web none); `test_brief_check_web_flag` (`brief check F --role research` prints the warning and `brief ok`, exit 0; `--web` silences it); `test_checker_udid_warning_and_preface` (checker spawn with a UDID brief: warning on stderr; the sent prompt starts with `checker_preface`); state: `test_for_review_skips_held_sharer` (T1 and T3 committed, `- Hold T2: human` -> `--for-review T1` spawns a reviewer, exit 0); `test_for_review_released_hold_blocks_again` (`- Hold T2: x` then `- Release T2` -> exit 3, `not committed yet`); update test_fleet_brief_check_1250.py's writer case (:96) to the new last line BRIEF_RULES.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `_output_line` error: `ValueError(f"{who} brief {Path(brief).resolve()} has an Output: line without a file path: \`{line}\`; write Output: <file> with the path as its first word (a list marker, bold label, backticks or a trailing note may stay) (#1363)")`. Spawn prints all `brief_problems` lines, then BRIEF_RULES unless the only line is `error: brief not found: ...`. The research line prints to stderr once the brief passed, before the pane. Warnings print after the checks pass, before the pane. The checker preface goes through `fio.send_brief(..., preface=...)` at the spawn's send (fleet.py about line 1639), combined with the brief-only preface when both apply (checker preface first). For-review: `held = fio.nt.held_tasks(sd / "progress.md")`; `waiting` drops ids in `held`. Held-review fixtures: `rw` from test_fleet_for_review_422.py and PLAN/`ledger` as in test_review_hold_741.py (append Hold/Release lines to `rw.sd / "progress.md"`).

### T4 send side · Complexity 4 · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/fleet_io.py, tests/scripts/test_fleet_send_brief_rules_1363.py, tests/scripts/test_fleet_shared_lock_1364.py, tests/scripts/test_hint_hold_1373.py, tests/scripts/test_fleet_brief_outside_1015.py, tests/scripts/test_fleet_send_brief_outside_1024.py
**Components:** 2
**LOC owned:** 190
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 4 min (2 components, about 190 LOC, fast tests)
**Covers:** 1, 3, 4, 5, 6
**Consumes:** fleet_roles.output_line(text: str) -> tuple[str | None, str | None] (T1) · fleet_roles.argv_rules(argv: list[str]) -> tuple[str | None, bool] (T1) · fleet_roles.brief_warnings(text: str, role: str, web: bool) -> list[str] (T1) · fleet_roles.checker_preface(text: str) -> str (T1) · fleet_roles.BRIEF_RULES: str (T1) · backlog_brief.shared_paths(sd: Path) -> list[str] (T2)
**Produces:** fleet_io.brief_refusal(sd, brief, role="", plan=None, local=False) -> str | None (location and named-paths lines joined by "\n" when both fail)
**Review Focus:** protocol: `test_send_refuses_output_without_write_rule` (research worker spawned without Output, brief `Output: r.md` -> exit 2, stderr `error: W1 cannot write <abs r.md>: a research worker's write rule is fixed at spawn and W1 may write nothing; start one for this brief: sl fleet spawn --role research --brief <abs brief> --plan <sd> (#1363)` then BRIEF_RULES; no prompt); `test_send_same_output_passes` (argv grants that file -> sent); `test_send_other_output_refused` (grant `a.md`, brief `b.md` -> refused, `may write <abs a.md>`); `test_send_bad_output_refused` (`Output: none` -> the T3 ValueError text after `error: `); `test_send_spawn_line_keeps_web_and_tier` (worker argv with WebSearch, tier 2 -> `--tier 2` and ` --web` in the line); `test_send_web_warning` (no web in argv, brief names WebFetch -> warning, still sent); `test_send_checker_udid_preface`; `test_send_prints_every_refusal` (brief outside the project naming an outside path and its own report file -> three error lines then BRIEF_RULES, exit 2); `test_brief_refusal_location_and_paths_joined` (both lines, `\n`-joined; location only -> the location line alone, byte-identical); file: `test_shared_lock_path_passes` (lead.md shared line names `x.lock` in the test's outside root, the file exists, a brief naming it outside any fence -> `brief_refusal` None, `brief_outside` []); `test_shared_lock_other_path_still_refused` (an existing `x.lock2` beside it, not listed -> refused); `test_shared_lock_in_packet` (a review-packet text naming it in an incident line -> None); state: `test_hint_skips_held_sharer` (T1, T3 committed, T2 held -> `held_hints` [], one group hint `T1 T3`); `test_hint_released_hold_waits_again`. Update the two existing test files only where an exact expected string changes.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `brief_outside` drops a token `t` when `t.rstrip(".")` or `os.path.normpath(local_path(t, project))` equals one of `backlog_brief.shared_paths(Path(sd))` (normpath'd); whole tokens only. Send order, before any prompt: brief not found, `--full`, then collect `brief_refusal` lines (split on `\n`), `report_refusal`, and for role research the Output check (`_fleet().research_output(brief, state.project(sd), sd)`; a ValueError gives `error: <text>`; a path different from `argv_rules(launch.argv)[0]` gives the refusal above, built like `fleet.respawn_hint` with `--brief <new brief>` and ` --web` when the argv grants web); any line -> print each, then BRIEF_RULES, exit 2. Then print `brief_warnings(text, role, web)` to stderr and pass `checker_preface(text)` as `send_brief`'s preface for a checker. `_hint_state`: `held = nt.held_tasks(sd / "progress.md")` (the module's `nt` import), `waiting` drops held ids.

## Review Focus
Package fleet briefs: CLI, protocol, encoding, file, state; cases are in each task. Running-app checks: none (no UI).

## Self-review
Coverage: Design 1-6 map to T1-T4. No placeholders. T3 and T4 consume T1's names exactly; T4 consumes T2's. T3 and T4 own disjoint files and run in parallel after T1 (T4 after T2 too); no two tasks share a file.
