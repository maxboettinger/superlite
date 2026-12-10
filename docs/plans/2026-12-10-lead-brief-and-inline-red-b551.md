# B551: plan lead brief copy and inline red-run check (#1796, #1793)

**Goal:** a plan lead started with `--brief F` keeps F as its `briefs/lead.md`, so `sl orchestrator set` reopens its ended run (#1796); `sl finish` on an inline run lists each missing red run: a fixer's FIXED line without a proven `- red:` and changed tests with no failing run logged (#1793).
**Architecture:** fleet_lead.start_plan_lead copies the given brief into the lead's state folder after the gates and sends the copy. fleet_io gains `inline_red_gaps`, a pure reader of fixer reports and incidents.jsonl beside `red_gap`; finish.py's inline branch computes the base time and changed test files with git and prints its lines. Docs name both.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** .superlite/spec-b551.md
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Batch files: skills/subagent-driven-development/scripts/fleet_io.py, skills/subagent-driven-development/scripts/fleet_lead.py. Also edited (no started batch holds them): skills/subagent-driven-development/scripts/finish.py (planned B553 lists it), docs/tools.md, skills/verification-before-completion/SKILL.md, skills/subagent-driven-development/fleet.md and three new test files.
- Never edit plan_tools.py, run_tests.py, fleet.py, testcmd.py, pt_review.py, docs/fleet.md or skills/subagent-driven-development/SKILL.md (other batches hold them).
- `red_gap` and its callers stay byte-identical: red runs of plan tasks still count from implementer reports only (B421's ruling).
- Exact output lines: `red runs: N missing`, then one `- <gap>` per gap. Gap texts:
  - fixer, no red: ``fixer <label>: `FIXED - <finding>` has no `- red:` line``
  - fixer, red without a failure: ``fixer <label>: `FIXED - <finding>` red `<red>` names no failing test``
  - own: ``no failing run_tests run logged since <YYYY-MM-DD HH:MM> for <files>: take your fix out, run the test red, put it back (a fixer's fix shows it in its `- red:` line)``
  - `<finding>` and `<red>` are cut to 80 characters; `<files>` names the first 5 joined by `, `, then ` and N more`; the time is local time of `since`.
- Standing note from main: run only the touched test files locally (`sl run_tests --fast <files> --task Tn`); the unit layer runs only through `sl run_tests --full` on mxn; never the whole pytest suite on this Mac.

Ruling: inline red gaps live in a new fleet_io function, not in red_gap: B421 ruled that plan tasks count red runs from implementer reports only, and an inline run has no task ids (lead's ruling).
Ruling: finish's inline branch is the one tool that prints the gaps; it is the run summary every lead and SDD run ends with, and docs/tools.md already documents its inline branch (#668). No gap prints nothing, so existing finish output stays unchanged (lead's ruling).
Ruling: the coordinator's own red run is proven by an open `test-failure` incident on that test file logged since the base commit's time; `fixed` closing entries never count, and a fixer's remote red run counts only through its report line (lead's ruling).
Ruling: the copied brief is the one sent to the lead, so the record's `brief`, the READY resend and the reopen hash read the same bytes (lead's ruling) (superseded)
Ruling: a given brief is sent unchanged (F's own path, as docs/fleet.md:157 documents and test_fleet_plan_lead_906 and test_t3_plan_lead_1535 pin) and also copied to briefs/lead.md; the old test's `lead.md` does not exist line pinned the #1796 defect and now asserts the copy (lead's ruling).
LAYERS: unit, headless, evals, bench

## Main diagram

```mermaid
flowchart LR
  F["--brief F"] -->|"copy after gates"| L["worktree/.superlite/briefs/lead.md"]
  L -->|"send_brief"| Lead["plan lead"]
  L -->|"lead_brief_hash"| R["orchestrator set: reopen"]
  Rep["fleet/reports/*.json role fixer"] --> G["fleet_io.inline_red_gaps"]
  Inc["incidents.jsonl test-failure open"] --> G
  Git["git: base time, changed tests"] --> Fin["finish inline branch"]
  G --> Fin
  Fin -->|"red runs: N missing"| Out["run summary"]
```

## File structure

- skills/subagent-driven-development/scripts/fleet_lead.py: start_plan_lead copies `--brief F` to briefs/lead.md.
- skills/subagent-driven-development/fleet.md: the Lead line names the copy.
- tests/scripts/test_fleet_lead_brief_copy_1796.py: copy, same-file, gate refusal, reopen hash.
- skills/subagent-driven-development/scripts/fleet_io.py: `inline_red_gaps`.
- tests/scripts/test_inline_red_gaps_1793.py: the function's cases.
- skills/subagent-driven-development/scripts/finish.py: `inline_red` helper and the `red runs:` lines in the inline branch.
- tests/scripts/test_finish_inline_red_1793.py: finish prints the lines on a git fixture.
- docs/tools.md, skills/verification-before-completion/SKILL.md: name the `red runs:` line.

## Task graph

```mermaid
flowchart LR
  T1[plan lead brief copy]
  T2[inline red gaps]
  T3[finish prints red gaps]
  %% taskgraph
  T2 --> T3
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 inline red gaps :t2, 0, 498s
  T3 finish prints red gaps :t3, 498, 491s
  section lane 2
  T1 plan lead brief copy :t1, 0, 483s
```

critical path: T2 → T3 (16.5 min) · peak width 2 · predicted build 16.5 min · predicted total ≈ 35.8 min

## lead

**Probe entry:** none (tests drive fleet_lead.start_plan_lead with monkeypatched spawn, send and gates)

### T1 plan lead brief copy · Complexity 2 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/fleet_lead.py, skills/subagent-driven-development/fleet.md, tests/scripts/test_fleet_lead_brief_copy_1796.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2 min (1 component, about 70 LOC, fast tests)
**Covers:** 1
**Consumes:** fleet_lead.start_plan_lead(sd: str | Path, plan: str, brief: str | Path | None = None, label: str = "", over: bool = False, machine_wait: float = 100.0) -> tuple[int, str | None] (existing) · orchestrator.lead_brief_hash(sd: Path) -> str | None (existing)
**Produces:** none (start_plan_lead writes `<worktree>/.superlite/briefs/lead.md` for a given brief too)
**Review Focus:** state: `test_given_brief_is_copied_and_sent` (brief F with text "# Lead brief: plan x\nbody\n" outside both worktrees: start returns (0, "W2"); `<b>/.superlite/briefs/lead.md` bytes equal F's; send_brief got that path, not F; `orchestrator.lead_brief_hash(b/.superlite)` is not None); `test_brief_already_in_place_is_not_copied` (F is `<b>/.superlite/briefs/lead.md`: start returns 0, bytes unchanged, no SameFileError); `test_gate_refusal_writes_no_brief` (disk_gate returns ("refuse", "disk: low"): exit 3, no briefs/lead.md); `test_without_brief_still_writes_plan_brief` (no brief: lead.md starts `# Lead brief: plan`).
**Steps:** 1 write the test file on the fixture pattern of tests/scripts/test_fleet_lead.py::test_plan_lead_brief_send_with_vanished_record_raises_gone (two `.git` folders, monkeypatched spawn_lead, fleet_io.send_brief recording its args, machine_load.gate, trees.disk_gate), 2 run it with `sl run_tests --fast tests/scripts/test_fleet_lead_brief_copy_1796.py --task T1 --plan .superlite`: the copy tests FAIL, 3 in start_plan_lead set `bpath = lsd / "briefs" / "lead.md"` for both paths, mkdir its parent, and for a given brief copy F there with shutil.copyfile unless `bf == bpath.resolve()`, 4 run it plus tests/scripts/test_fleet_lead*.py: PASS, 5 add to the Lead line of skills/subagent-driven-development/fleet.md: "a given brief is copied to `<worktree>/.superlite/briefs/lead.md` and sent from there, so `sl orchestrator set` reopens the lead's run after `end`", 6 commit with commit_task.

## inline red

**Probe entry:** none (pure functions over files in tmp_path; finish.main on a git fixture)

### T2 inline red gaps · Complexity 3 (O-1) · Est. context 36k
**Owns:** skills/subagent-driven-development/scripts/fleet_io.py, tests/scripts/test_inline_red_gaps_1793.py
**Components:** 1
**LOC owned:** 130
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (1 component, about 130 LOC, fast tests)
**Covers:** 2
**Consumes:** fleet_io._proven(red: str) -> bool (existing) · fleet_io._test_file(o: str) -> bool (existing)
**Produces:** fleet_io.inline_red_gaps(sd: str | Path, since: float, tests: Iterable[str], log: str | Path | None = None) -> list[str]
  e.g. inline_red_gaps(sd, 0.0, []) with one fixer report labelled F1 whose text holds `FIXED - x off by one` -> ["fixer F1: `FIXED - x off by one` has no `- red:` line"]
  e.g. inline_red_gaps(sd, 0.0, ["tests/test_a.py"]) with an empty incidents.jsonl -> ["no failing run_tests run logged since 1970-01-01 01:00 for tests/test_a.py: take your fix out, run the test red, put it back (a fixer's fix shows it in its `- red:` line)"] (time in local time)
  e.g. inline_red_gaps(sd, 0.0, ["tests/test_a.py"]) with an incident {"file": "tests/test_a.py", "kind": "test-failure", "resolution": "open", "epoch": 5.0} -> []
**Review Focus:** numeric, state: `test_fixer_line_without_red` (first e.g.); `test_fixer_red_without_failure` (`FIXED - x - red: 3 passed` gives the `red \`3 passed\` names no failing test` line); `test_fixer_proven_red_and_no_test_lines_pass` (`FIXED - x - red: 1 failed, 2 passed` and `FIXED - y - no test: doc-only` give []); `test_not_fixed_and_implementer_reports_ignored` (`NOT_FIXED - z - reason` and a role implementer report give []); `test_old_fixer_report_ignored` (report file mtime set below since by os.utime gives []); `test_own_test_without_incident` (second e.g.); `test_open_incident_proves_red` (third e.g., also with the incident file `./tests/test_a.py` and an absolute path ending in `/tests/test_a.py`); `test_fixed_or_old_incident_does_not_count` (resolution "fixed", or epoch below since, still gives the own line); `test_non_test_files_ignored` (["src/a.py", "README.md"] gives []); `test_files_cut_after_five` (7 test files without incidents: the line names 5, then ` and 2 more`); `test_bad_json_skipped` (an unreadable report and a bad incidents line give no exception); `test_red_gap_unchanged` (the cases of tests/scripts/test_red_gap_reports_1379.py still pass).
**Steps:** 1 write the test file (reports as `<sd>/fleet/reports/<label>.json` with keys id, label, role, status, report pointing at a `.md` beside it holding the text; incidents as JSON lines), 2 run it with `sl run_tests --fast tests/scripts/test_inline_red_gaps_1793.py --task T2 --plan .superlite`: FAIL (no function), 3 write inline_red_gaps right after red_gap: a FIXED line matches `^[ \t]*(?:[-*][ \t]+)?\**FIXED\**[ \t]+-[ \t]+(.+?)[ \t]*$`; a ` - no test:` part skips it; the text after ` - red:` is the red, proven by `_proven`; the finding is the text before ` - red:`; incident files compare as posix paths with a leading `./` stripped, equal or one ending in `/` plus the other, 4 run it plus tests/scripts/test_red_gap*.py and tests/scripts/test_fleet_io*.py: PASS, 5 add a module-docstring line for inline_red_gaps beside the red_gap line, 6 commit with commit_task.

### T3 finish prints red gaps · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/finish.py, tests/scripts/test_finish_inline_red_1793.py, docs/tools.md, skills/verification-before-completion/SKILL.md
**Components:** 1
**LOC owned:** 100
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (1 component, about 100 LOC, fast tests)
**Covers:** 3
**Consumes:** fleet_io.inline_red_gaps(sd: str | Path, since: float, tests: Iterable[str], log: str | Path | None = None) -> list[str] (T2) · finish.inline_commits(sd: str | Path) -> tuple[str, list[tuple[str, ...]]] | None (existing)
**Produces:** finish.inline_red(sd: str | Path, base: str, log: str | Path) -> list[str]
**Review Focus:** state: `test_inline_run_lists_missing_red` (git fixture of tests/scripts/test_finish_plan_folder_668.py::test_inline_run_counts_branch_commits plus a commit adding tests/test_a.py, empty incidents.jsonl: the summary holds `red runs: 1 missing` and a `- no failing run_tests run logged since` line naming tests/test_a.py, right after the commit list); `test_incident_clears_the_line` (an open test-failure incident for tests/test_a.py with epoch now: no `red runs:` line); `test_uncommitted_and_untracked_tests_count` (an uncommitted change to a tracked test and an untracked new test file are both named); `test_fixer_gap_reaches_summary` (a fixer report without `- red:` in `<sd>/fleet/reports`: its fixer line appears); `test_error_prints_nothing` (inline_red with a base that is no commit returns [] and finish still exits 0); `test_plan_run_unchanged` (a run with ledger commit lines prints no `red runs:` line).
**Steps:** 1 write the test file, 2 run it with `sl run_tests --fast tests/scripts/test_finish_inline_red_1793.py --task T3 --plan .superlite`: FAIL, 3 add inline_red beside inline_commits (worktree.git like inline_commits: since from `git show -s --format=%ct <base>`, files from `git diff --name-only --diff-filter=AMR <base>` plus `git ls-files --others --exclude-standard`, run from the git top; lazy `import fleet_io`; any exception returns []), and in summary's `if inline:` branch, after the commit lines, append `red runs: N missing` and `- <gap>` lines when inline_red(run_sd, inline[0], log) is not empty, 4 run it plus tests/scripts/test_finish*.py and tests/scripts/test_docs*.py that name finish or verification-before-completion: PASS, 5 docs/tools.md: in the `finish --plan <run folder>` inline sentence add "and, for each red run it cannot see, `red runs: N missing` with one line per gap: a fixer's `FIXED` line without a proven `- red:`, and changed tests with no failing run_tests run logged since the base (#1793)"; verification-before-completion/SKILL.md: after "Name that run's summary line." add "`sl finish --plan .superlite` lists each red run it cannot see under `red runs:`.", 6 commit with commit_task.

## Review Focus

- T1: the copy happens after both gates, so a refused start leaves no new lead.md; F equal to the target path is not copied onto itself.
- T2: a `fixed` closing incident (written by a later green run) never proves a red run; NOT_FIXED and `no test:` lines produce no gap; red_gap is unchanged.
- T3: finish's output for plan runs and for inline runs without gaps is byte-identical to before; a git error never fails finish.

## Self-review

Spec 1 maps to T1, 2 to T2, 3 to T3; one edge (T3's tests run T2's function); no two parallel tasks share a file; every gap text is fixed in Global constraints.
