# B517: three sl CLI fixes (#1585, #1601, #1614)

**Goal:** `sl experiment report` keeps every arm's rows (#1585), `sl feedback list --session` finds entries stored under the other id of a session that shares one state folder (#1601), and `sl corrections add` and `rm` keep a leading frontmatter block (#1614).
**Architecture:** three independent fixes, each inside one module of skills/subagent-driven-development/scripts/, each with its own new test file; one docs task after them.
**Tech stack:** Python 3 stdlib only; pytest; tests run through `sl run_tests --fast <files> --task Tn`.
**Spec:** docs/plans/2026-12-09-cli-tool-fixes-b517.md (this file, `## Design`)
**Detail:** contracts
**Wave0:** none
**Coverage:** off

Global constraints:
- Stdlib only. Every new code line ends with a `# O(...)` complexity comment, as the rest of each file does.
- `uv run ruff check` and `uv run ty check` must pass for the files a task changes.
- Never run the whole pytest suite on this Mac; run only the test files a task touches.
- Keep every documented behaviour; existing tests stay green unchanged.

## Design

Understanding: the issues' own words, plus the evidence the researchers found (file:line from b7693a7).

- #1585: `experiment._report` takes an id missing from experiments.json from the first row with an `arms` list (experiment.py:252); `report.experiment_report` then skips every row whose arm is not in that list (report.py:551) without a word. In the 2026-12-08 replay, the 48 rows carry three different `arms` lists, so the 6 `impl-haiku` rows vanished.
- #1601: `feedback.new_entry` stores `session` from `SUPERLITE_SESSION_ID`, else `CLAUDE_CODE_SESSION_ID` (feedback.py:397). A session can know itself by a second id: `<superlite home>/sessions/<A>` is a binding file whose first line is `<home>/sessions/<B>.d/.superlite`, and that folder's `session` file holds A (state.py:298-304, 583-588). Entries stored under B are missed by `list --session A` (feedback.py:492).
- #1614: `corrections._render` rewrites the file from HEADER (corrections.py:98), so a frontmatter block added by hand goes on the next `add` or `rm`.

Ruling: #1585 takes the arms of a rows-only experiment from all rows: every row's `arms` list, then each row's own `arm`, in first-seen order without repeats, so the first row's first arm stays the baseline (because the issue asks for arms from all rows, and the baseline must not move).
Ruling: #1585 also names rows the report cannot place: when experiments.json defines the arms, a row of an arm it does not name is counted per arm in `excluded_arms` and printed as `excluded (arm not in the experiment): <arm> <n>, ...`, so no row vanishes silently; the change stays in experiment.py, and report.py is unchanged (because the issue's second option covers the stored-experiment case, which the union cannot).
Ruling: #1601 is a read-side fix: `list --session ID` matches an entry whose `session`, `owner_session` or `root_session` is any id in `feedback.session_ids(ID)`, so entries already written are found too; storing a second id at add time would miss them (because the issue's inbox already holds such entries).
Ruling: `session_ids` follows one step in each direction and only on this machine: forward, ID's binding file names `<home>/sessions/<B>.d/.superlite`, so B is added; backward, `<home>/sessions/<ID>.d/.superlite/session` names C, so C is added. Ids from other hosts' inboxes are matched against the same set (because the binding files exist only on the machine that ran the session).
Ruling: `session_ids` reads files only for an id matching `^[A-Za-z0-9_-]{1,128}$` (state.py's `_SID`); any other id, a missing or unreadable file, or any error returns `{ID}` (because the id becomes a file name).
Ruling: #1614 keeps a leading frontmatter block byte for byte, before HEADER: the text from a first line that is exactly `---` through the next line that is exactly `---`. `lines()` skips that block, so a YAML list item inside it is never a correction. The block counts toward the 2,048-byte cap, since every reader checks the file's size. Other hand-written text is still dropped, and a CRLF file comes back with LF line ends, as today (because the issue asks only for the frontmatter, and the cap is the file size).
Ruling: a configurable corrections path (#1614's second option) is not built: `FILE` is also read by finish.py and backlog_run.py, and keeping the frontmatter fixes the reported CI failure.
Ruling: docs/tools.md gets one sentence for each of #1601 and #1614 in a separate task T4, since two parallel tasks cannot share the file.

Rejected: a pointer-following change in state.py (B532, a later batch, lists it; feedback.py reads the binding file itself with state.home and state.private_dir).

## Main diagram

```mermaid
flowchart LR
  R["rows file"] --> E["experiment._report"] --> A["experiment.rows_arms"] --> P["report.experiment_report"]
  L["feedback list --session ID"] --> S["feedback.session_ids"] --> B["sessions/ID binding and sessions/ID.d/.superlite/session"]
  C["corrections add / rm"] --> F["corrections._frontmatter"] --> W["_render with prefix"]
```

## File structure

- skills/subagent-driven-development/scripts/experiment.py: arm list from all rows, excluded-arm count (T1).
- tests/scripts/test_experiment_report_arms_1585.py: T1's tests.
- docs/experiments.md: one sentence on the arm list and the excluded line (T1).
- skills/subagent-driven-development/scripts/feedback.py: `session_ids` and the list filter (T2).
- tests/scripts/test_feedback_list_session_alias_1601.py: T2's tests.
- skills/subagent-driven-development/scripts/corrections.py: frontmatter kept and skipped (T3).
- tests/scripts/test_corrections_frontmatter_1614.py: T3's tests.
- docs/tools.md: two sentences (T4).

## Task graph

```mermaid
flowchart LR
  T1[experiment arms]
  T2[feedback session ids]
  T3[corrections frontmatter]
  T4[tools.md lines]
  T5[experiment fixes]
  T6[feedback fixes]
  T7[corrections fixes]
  T8[tools.md wording]
  %% taskgraph
  T2 --> T4
  T3 --> T4
  T1 --> T5
  T2 --> T6
  T3 --> T7
  T4 --> T8
  T7 --> T8
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 feedback list follows a session's sec :t2, 0, 859s
  T6 feedback session ids checks per direc :t6, 859, 845s
  section lane 2
  T1 experiment report keeps every arm :t1, 0, 856s
  T5 experiment arms keep the declared bas :t5, 856, 840s
  T8 tools.md wording for the hook and rm :t8, 1696, 826s
  section lane 3
  T3 corrections keep a leading frontmatte :t3, 0, 856s
  T7 corrections rm keeps the cap and the :t7, 856, 840s
  section lane 4
  T4 tools.md names the two changes :t4, 859, 827s
```

critical path: T3 → T7 → T8 (42.0 min) · peak width 4 · predicted build 42.0 min · predicted total ≈ 68.3 min

## Experiment report

**Probe entry:** none (the experiment CLI's `set` writes the main checkout's experiments.json; the cases are named tests in T1)

### T1 experiment report keeps every arm · Complexity 3 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/experiment.py, tests/scripts/test_experiment_report_arms_1585.py, docs/experiments.md
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 2.5 min
**Consumes:** report.experiment_report(rows: list[dict[str, Any]], exp: dict[str, Any]) -> dict[str, Any] (existing) · report.experiment_text(rep: dict[str, Any]) -> str (existing)
**Produces:** experiment.rows_arms(rows: list[dict[str, Any]]) -> list[str] · experiment.excluded_arms(rows: list[dict[str, Any]], arms: list[str]) -> dict[str, int]
e.g. rows_arms([{"arms": ["s", "o", "f"], "arm": "s"}, {"arms": ["h", "s", "o"], "arm": "h"}]) -> ["s", "o", "f", "h"]
e.g. rows_arms([{"arm": "a"}, {"arm": "b"}, {"arm": "a"}]) -> ["a", "b"]
e.g. excluded_arms([{"row": "replay", "batch": "c#1", "arm": "h"}, {"row": "replay", "batch": "c#1", "arm": "h"}, {"row": "replay", "batch": "c#2", "arm": "s"}], ["s"]) -> {"h": 1}
**Review Focus:** state (which rows count), protocol (text and `--json` output)
**Test code (contracts):** in tests/scripts/test_experiment_report_arms_1585.py, through `experiment.main([...])` or the `_report` path the existing tests in tests/scripts/test_experiment_arms_682.py use (copy their fixture style):
- `test_rows_arms_union_first_seen`: the first e.g. above; also `[]` -> `[]`, and a row whose `arms` is not a list or whose `arm` is not a str adds nothing.
- `test_report_rows_file_keeps_every_arm`: a rows file of 8 replay rows, experiment `x` absent from experiments.json: 2 rows each for arms s, o (row `arms` ["s","o","f"]), 2 for h (row `arms` ["h","s","o"]), 2 for f; `sl experiment report x --rows F` stdout has `s: 2 batches`, `o: 2 batches`, `f: 2 batches`, `h: 2 batches`, the header line names baseline `s`, and no `excluded (arm not in the experiment)` line; `--json` gives `excluded_arms == {}` and the four arms in that order.
- `test_report_store_arms_counts_foreign_arm`: experiments.json defines `x` with arms ["s","o"]; a rows file holds 2 rows of s, 2 of o and 3 of h (3 distinct batches); stdout ends its exclusion lines with `excluded (arm not in the experiment): h 3`; `--json` has `excluded_arms == {"h": 3}`.
- `test_excluded_arms_skips_skipped_and_other_rows`: rows with `end: "skipped"`, a `row` other than batch or replay, and a duplicate (batch, arm) pair count once or not at all, as report.experiment_report would place them; the third e.g. above.
- `test_report_no_arms_still_unknown`: a rows file whose rows of `x` have neither `arms` nor `arm` exits as today (`unknown experiment x`).
**Steps:** 1 write the failing tests, 2 run: FAIL, 3 implement, 4 run: PASS, 5 docs/experiments.md: one sentence after line 27 (`Read it with ...`): the report takes the arms of an experiment missing from experiments.json from all rows, in first-seen order, and prints `excluded (arm not in the experiment): <arm> <n>` for rows of an arm the stored experiment does not name.
**Notes:** `_report` sets `rep["excluded_arms"] = excluded_arms(rows, exp["arms"])` after `report.experiment_report` (always present, `{}` when none), and prints the text line after `report.experiment_text` only when it is not empty, arms in first-seen order: `h 3, k 1`. A row counts for `excluded_arms` when `row` is batch or replay, `end` is not `skipped`, and its arm is a str not in `arms`; pairs (batch, arm) count once.

## Feedback

**Probe entry:** call=feedback.session_ids

### T2 feedback list follows a session's second id · Complexity 3 (O-1) · Est. context 32k
**Owns:** skills/subagent-driven-development/scripts/feedback.py, tests/scripts/test_feedback_list_session_alias_1601.py
**Components:** 1
**LOC owned:** 120
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 2.5 min
**Consumes:** state.home() -> Path (existing) · state.private_dir(sid: str) -> Path (existing) · state.owner(sd: str | Path) -> str | None (existing)
**Produces:** feedback.session_ids(sid: str) -> set[str]
e.g. with `<home>/sessions/A` holding `<home>/sessions/B.d/.superlite\n123\n/x\n`: session_ids("A") -> {"A", "B"}
e.g. with `<home>/sessions/B.d/.superlite/session` holding `A\n`: session_ids("B") -> {"B", "A"}
e.g. session_ids("../etc") -> {"../etc"} (no file read)
**Review Focus:** file (path traversal through the id), state (a binding to a project folder, a stale binding), encoding
**Test code (contracts):** in tests/scripts/test_feedback_list_session_alias_1601.py, with `SUPERLITE_HOME` (what `state.home()` reads) pointed at `tmp_path` and an inbox written the way tests/scripts/test_feedback_list_triage_1388.py writes one:
- `test_session_ids_forward_binding`: the first e.g.
- `test_session_ids_backward_owner_file`: the second e.g.
- `test_session_ids_plain`: no binding and no private folder: session_ids("A") -> {"A"}.
- `test_session_ids_binding_to_project_folder`: `<home>/sessions/A` names `/repo/.superlite` (not a private folder): {"A"}.
- `test_session_ids_bad_ids_read_nothing`: "../etc", "", "a/b", "x" * 129 each give {that id}; a binding file named by a valid id but holding a path to `<home>/sessions/../evil.d/.superlite` adds nothing.
- `test_list_session_finds_alias_entries`: the issue's case: entries with `session` B (3 of them) and one with `session` Z; `<home>/sessions/A` binds `<home>/sessions/B.d/.superlite` whose `session` file holds A; `sl feedback list --session A` prints `feedback list: 3 entries` and the three ids, and `--session B` prints the same three.
- `test_list_session_alias_matches_owner_and_root`: an entry with `owner_session` B and one with `root_session` B are listed by `--session A` with the same binding.
**Steps:** 1 write the failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** read the binding file's first line yourself (`state.home() / "sessions" / sid`; `state._target` is private); the forward alias B is taken only when that line, as an absolute path, has the name `.superlite`, its parent's name is `<B>.d` with B matching `^[A-Za-z0-9_-]{1,128}$`, and the grandparent is `state.home() / "sessions"`, compared with os.path.normpath on both sides. The backward alias is `state.owner(state.private_dir(sid))` when it matches the same pattern. Import state lazily inside `session_ids` and return `{sid}` on any exception. `cmd_list` computes the set once, not per entry. Update the `--session` help text and the module docstring line for `list` to say it also matches the session's other id from its state binding (#1601).

## Corrections

**Probe entry:** call=corrections._frontmatter

### T3 corrections keep a leading frontmatter block · Complexity 3 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/corrections.py, tests/scripts/test_corrections_frontmatter_1614.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 2.5 min
**Consumes:** none (existing module only)
**Produces:** corrections._frontmatter(text: str) -> str
e.g. _frontmatter("---\ntitle: C\n---\n# Corrections\n") -> "---\ntitle: C\n---\n"
e.g. _frontmatter("---\ntags:\n- a\n---") -> "---\ntags:\n- a\n---\n"
e.g. _frontmatter("# Corrections\n---\nx\n---\n") -> ""
**Review Focus:** file (cap with the block, a block with no closing line), encoding (CRLF), state (add then rm)
**Test code (contracts):** in tests/scripts/test_corrections_frontmatter_1614.py, with `--root tmp_path` and no git repository (as tests/scripts/test_corrections.py does):
- `test_frontmatter_examples`: the three e.g. lines; also `""` -> `""` and `"---\nno end\n"` -> `""`.
- `test_add_keeps_frontmatter`: the file starts `---\nname: corrections\ndescription: d\n---\n` then HEADER and `- one\n`; after `add two` it starts with those exact four lines, then HEADER, then `- one\n- two\n`.
- `test_rm_keeps_frontmatter`: same start, two lines; after `rm 1` it is the block + HEADER + `- two\n`.
- `test_yaml_list_in_frontmatter_is_no_correction`: a block holding `tags:\n- notes\n`; `lines()` gives only the lines after it, `section()` holds no `notes`, and `list` prints `1. one`.
- `test_cap_counts_frontmatter`: a block of 1,900 bytes plus one line: an `add` whose result would pass 2,048 bytes is refused with the existing cap message, and the file is unchanged.
- `test_no_frontmatter_unchanged_bytes`: a file without a block is rewritten exactly as before (starts `# Corrections\n\n`).
**Steps:** 1 write the failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `_render(items, prefix="")` returns `prefix + HEADER + ...`; `add` and `remove` read the prefix once with `_frontmatter(_read(root) or "")` and pass it to `_render` for both the size check and `_write`. `lines()` drops the first `len(_frontmatter(text))` characters before it collects `- ` lines. A block without a closing `---` line is no block. Add one docstring sentence: a leading frontmatter block (`---` to `---`) is kept on every rewrite and is not read as corrections (#1614). hooks/session-start still reads a `- ` line inside the block; B516 holds that file, so it is a follow-up, not this task.

## Docs

**Probe entry:** none (docs only)

### T4 tools.md names the two changes · Complexity 1 (O-1) · Est. context 22k
**Owns:** docs/tools.md
**Components:** 1
**LOC owned:** 4
**Tests:** fast cmd=grep -q 'other id from its state binding (#1601)' docs/tools.md && grep -q 'frontmatter block' docs/tools.md
**Model:** haiku
**Kind:** mechanical
**Est. time:** 1 min
**Consumes:** none (docs of T2 and T3)
**Produces:** none (docs only)
**Steps:** 1 append to the end of the line that starts with "`sl feedback add` and `add_auto` run by a fleet worker" (the #1424 and #1430 paragraph) this sentence: ``\`list --session ID\` also matches the session's other id from its state binding (#1601): the id whose `sessions/<B>.d/.superlite` folder ID's binding names, and the id that folder's `session` file holds, read on this machine only.`` 2 in the table row that starts "| `corrections` |" (not the default-branch row), add before its closing ` |` the sentence ``; a leading frontmatter block (`---` to `---`) stays on every rewrite, counts toward the 2,048-byte cap and is not read as corrections (#1614)``. 3 run the cmd check.

## Plan pass fixes

Ruling: the plan pass (astra, sol; 16 findings) found six real defects in dispatched tasks; T5 to T8 fix them, since dispatched blocks stay frozen. Rejected: the JSON arm order (T1's test checks the set and the text order), and the full unit run (the lead runs it before finish).
Ruling: #1601's forward alias needs the bound folder to exist and its `session` file to name the asked id or nothing, as `state.bound` reads a binding (because a folder another session took over is no proof that both ids are one session).
Ruling: `corrections rm` is refused, file unchanged, when its result with HEADER and the frontmatter block would pass the cap (because a file over the cap is ignored by every reader).

### T5 experiment arms keep the declared baseline · Complexity 2 (O-1) · Est. context 26k
**Owns:** skills/subagent-driven-development/scripts/experiment.py, tests/scripts/test_experiment_report_arms_1585.py
**Components:** 1
**LOC owned:** 50
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 1.5 min
**Consumes:** experiment.rows_arms(rows: list[dict[str, Any]]) -> list[str] (T1) · experiment.excluded_arms(rows: list[dict[str, Any]], arms: list[str]) -> dict[str, int] (T1)
**Produces:** none (fixes T1's two functions)
**Review Focus:** state (which row of a duplicate pair counts)
**Test code (contracts):** add to tests/scripts/test_experiment_report_arms_1585.py:
- `test_rows_arms_seeds_first_declared_list`: rows_arms([{"arm": "h"}, {"arms": ["s", "o"], "arm": "s"}]) -> ["s", "o", "h"]; rows with no `arms` list at all keep row order: rows_arms([{"arm": "a"}, {"arm": "b"}]) -> ["a", "b"].
- `test_excluded_arms_newest_row_wins`: [{"row": "replay", "batch": "c#1", "arm": "h"}, {"row": "replay", "batch": "c#1", "arm": "h", "end": "skipped"}] with arms ["s"] -> {}; the same two rows in the other order -> {"h": 1}.
**Steps:** 1 write the failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** rows_arms takes the first row whose `arms` is a list holding a str as the seed (its str items in order), then every row's `arms` items and `arm`, first seen first. excluded_arms keeps the last row per (batch, arm) among batch and replay rows, as report.experiment_report does, and only then drops a skipped row and an arm in `arms`.

### T6 feedback session ids: checks per direction · Complexity 3 (O-1) · Est. context 28k
**Owns:** skills/subagent-driven-development/scripts/feedback.py, tests/scripts/test_feedback_list_session_alias_1601.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 2 min
**Consumes:** feedback.session_ids(sid: str) -> set[str] (T2) · state.owner(sd: str | Path) -> str | None (existing)
**Produces:** none (fixes T2's function and filter)
**Review Focus:** state (a folder another session took over), encoding (non-string session fields)
**Test code (contracts):** in tests/scripts/test_feedback_list_session_alias_1601.py; the forward fixtures now also create the bound folder:
- `test_session_ids_forward_needs_live_folder`: `<home>/sessions/A` names `<home>/sessions/B.d/.superlite`; the folder missing -> {"A"}; the folder present with no `session` file -> {"A", "B"}; with `session` holding A -> {"A", "B"}; with `session` holding C -> {"A"}.
- `test_session_ids_directions_independent`: a binding file for A that is not UTF-8 (bytes b"\xff\xfe") plus `<home>/sessions/A.d/.superlite/session` holding C -> {"A", "C"}.
- `test_list_session_skips_non_string_fields`: an inbox entry whose `session` is ["A"] and `owner_session` is {"x": 1}, then a valid entry with `session` A: `sl feedback list --session A` exits 0 and prints `feedback list: 1 entries` with the valid entry's id.
**Steps:** 1 write the failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** each direction gets its own try; a failure keeps the other's alias. Forward: add B only when the bound path is a folder and `state.owner(path)` is None or the asked id. cmd_list matches an entry when any of its `session`, `owner_session`, `root_session` values is a str in the id set.

### T7 corrections rm keeps the cap and the block's bytes · Complexity 2 (O-1) · Est. context 26k
**Owns:** skills/subagent-driven-development/scripts/corrections.py, tests/scripts/test_corrections_frontmatter_1614.py
**Components:** 1
**LOC owned:** 50
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 1.5 min
**Consumes:** corrections._frontmatter(text: str) -> str (T3)
**Produces:** none (fixes T3's function and remove)
**Review Focus:** file (cap on rm), encoding (the closing line's bytes)
**Test code (contracts):** add to tests/scripts/test_corrections_frontmatter_1614.py:
- `test_rm_over_cap_refused_unchanged`: a file of a frontmatter block, no HEADER and two `- ` lines, 2,000 bytes in all; `rm 1` exits 2 with `corrections: refused: the file would pass the 2048-byte cap (<N> bytes); edit it by hand` and the file's bytes are unchanged.
- `test_frontmatter_keeps_closing_line`: _frontmatter("---\na: 1\n---  \nrest") -> "---\na: 1\n---  \n"; _frontmatter("---\na: 1\n---") -> "---\na: 1\n---\n".
**Steps:** 1 write the failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** remove renders and measures before `_write`; over MAX_BYTES it returns exit 2 and writes nothing. _frontmatter returns the closing line as written with its newline (a newline is added only when the closing line ends the text). Add `rm` to the docstring's refusal sentence.

### T8 tools.md wording for the hook and rm · Complexity 1 (O-1) · Est. context 20k
**Owns:** docs/tools.md
**Components:** 1
**LOC owned:** 2
**Tests:** fast cmd=grep -q 'hooks/session-start still reads' docs/tools.md && grep -q 'would pass the cap' docs/tools.md
**Model:** haiku
**Kind:** mechanical
**Est. time:** 1 min
**Consumes:** none (docs of T7)
**Produces:** none (docs only)
**Steps:** 1 in the table row that starts "| `corrections` |", replace ``and is not read as corrections (#1614)`` with ``and is not read as corrections by `sl corrections` or `corrections.section`, though hooks/session-start still reads a `- ` line inside it; `rm` is refused, file unchanged, when its result would pass the cap (#1614)``. 2 run the cmd check.

## Review Focus

- Experiment report (CLI): state (which rows count), protocol (text and json output). Specific risk: the baseline arm moves when the union reorders arms.
- Feedback (CLI): file (an id with `/` or `..` reads outside the sessions folder), state (a binding to a project `.superlite`), encoding.
- Corrections (file I/O): file (cap, unclosed block), encoding (CRLF), state (add then rm keeps the block).

## Self-review

Coverage: #1585 T1, #1601 T2, #1614 T3, docs T1 and T4. No placeholders. Consumes name existing functions. T4 waits for T2 and T3 because it describes their behaviour. No two parallel tasks share a file.
