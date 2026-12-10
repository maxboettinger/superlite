# B505: review packet inputs, second pass, long reads, seam blame (#1570 #1575 #1581 #1582 #1621)

**Goal:** an inline packet takes the run folder as `--plan` and shows the test result, a second pass gets the delta since the reviewed head, the final reviewer reads long files in parts, and a seam check blames the task that produces a missing name, honours rulings and closes when that task commits.
**Architecture:** all packet changes live in `pt_review.cmd_packet` and its helpers; the seam changes live in `pt_review` part 3 and `cmd_contract`, plus `commit_task.launch_seam_checks`; docs and the final-reviewer agent text follow the code. Every code task edits pt_review.py, so the code tasks run in a chain.
**Tech stack:** Python 3 stdlib, git, pytest via `sl run_tests`.
**Spec:** .superlite/spec-b505.md
**Detail:** contracts
**Wave0:** none
**Coverage:** off (a batch of five bounded issues; the spec and the rulings below settle every choice)

## Global constraints

- Files: skills/subagent-driven-development/scripts/pt_review.py and plan_tools.py (brief list); commit_task.py, agents/final-reviewer.md, skills/subagent-driven-development/SKILL.md, skills/brainstorming/SKILL.md, skills/subagent-driven-development/fixing.md (later batches list them), skills/subagent-driven-development/fleet.md, docs/tools.md and tests (no batch lists them). Never edit finish.py, run_tests.py, findings.py, backlog.py or other files another started batch holds.
- Standing note: put compute on mxn; local test runs only for the test files a change touches (`sl run_tests --fast <files> --task Tn`); never run the whole suite on this Mac.
- Every new message keeps the repo's style: plain sentences, `(#<issue>)` at the end of a new comment, the `# O(...)` complexity comment on every new code line as the file does.
- An existing documented behaviour stays unless the spec changes it.

Ruling: the run folder given as `--plan` with `--inline` is the packet's state folder; a plan file with `--inline` stays refused (lead's ruling, #1575).
Ruling: `--tests` takes a file only, never a literal one-line text: a typo in a path must not become a test result (lead's ruling, #1621).
Ruling: the tests seen failing come from incidents.jsonl, since run_tests keeps no red-run history; the summary JSON holds only its own run (lead's ruling, #1621).
Ruling: `--since` writes the whole delta to review-since.diff and caps section 0e at 8000 characters, so a long fix delta never pushes other sections out (lead's ruling, #1570).
Ruling: long files are read in parts with offsets; the shard stays one file with a line count and an End line, as the packet does, instead of being split into several files (lead's ruling, #1582).
Ruling: the seam check gets no new pair source; part 3 names the producing task from the test output, and `contract --after Tn` closes the incidents that await Tn (lead's ruling, #1581).
Ruling: a resolve record keeps its location closed while the file's mtime is not newer than the record's epoch; a touched file reopens it, which errs on the side of review (lead's ruling, #1581 owner comment).
LAYERS: unit, headless, evals
Ruling: plan pass findings astra-1, astra-5, astra-6, astra-7, sol-4, sol-5, sol-6 and sol-7 hit the committed T1 and T2, so the fix task T7 takes them before T3; astra-2, astra-3, astra-4, sol-1, sol-2, sol-5 and sol-8 patch T3 to T6 before their dispatch; astra-8 and sol-3 add the headless and evals layers, which the lead runs once after T5 and T6 (lead's ruling).

## Main diagram

```mermaid
flowchart LR
  CLI["sl pt_review / sl plan_tools packet"] --> IN["packet inputs: spec, run folder, tests, since"]
  IN --> PK["cmd_packet"]
  PK --> P["review-packet.md"]
  PK --> SH["review-packet-tests.md shard"]
  PK --> SD["review-since.diff"]
  CT["commit_task"] --> SC["contract --seam"]
  CT --> AF["contract --after Tn"]
  SC --> LOG["incidents.jsonl"]
  AF --> LOG
  LOG --> PK
  FR["final-reviewer agent"] --> P
```

## File structure

- skills/subagent-driven-development/scripts/pt_review.py: packet state folder, test result, since section, shard End line, part 3 blame, contract rulings and `--after`.
- skills/subagent-driven-development/scripts/plan_tools.py: `main` keeps a folder given as `--plan` for `packet --inline`.
- skills/subagent-driven-development/scripts/commit_task.py: seam runs get `--ledger`; `--after` runs start on commit.
- agents/final-reviewer.md: read in parts.
- docs/tools.md, skills texts: the new flags and lines.

## Task graph

```mermaid
flowchart LR
  T1[packet run folder and test result]
  T2[packet since section and shard end]
  T3[seam blame and rulings]
  T4[seam after commit]
  T5[final reviewer reads in parts]
  T6[docs for packet and seam]
  T7[packet fixes from the plan pass]
  %% taskgraph
  T1 --> T2
  T2 --> T7
  T1 -->|hard| T7
  T7 --> T3
  T3 --> T4
  T2 --> T5
  T4 --> T6
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 packet run folder and test result :t1, 0, 995s
  T2 packet since section and shard end :t2, 995, 992s
  T7 packet fixes from the plan pass :t7, 1987, 984s
  T3 seam blame and rulings :t3, 2970, 1036s
  T4 seam after commit :t4, 4006, 984s
  T6 docs for packet and seam :t6, 4990, 933s
  section lane 2
  T5 final reviewer reads in parts :t5, 1987, 930s
```

critical path: T1 → T2 → T7 → T3 → T4 → T6 (98.7 min) · peak width 2 · predicted build 98.7 min · predicted total ≈ 127.4 min

## packet

**Probe entry:** none (CLI subcommands over git and run state; the named tests drive them in scratch repos)

### T1 packet run folder and test result · Complexity 4 (O-1) · Est. context 55k
**Owns:** skills/subagent-driven-development/scripts/pt_review.py, skills/subagent-driven-development/scripts/plan_tools.py, tests/scripts/test_packet_run_folder_1575.py, tests/scripts/test_packet_test_result_1621.py
**Components:** 2
**LOC owned:** 150
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (2 components, about 150 LOC, fast tests)
**Covers:** 1, 2
**Consumes:** pt_review.packet_inputs(a: argparse.Namespace) -> tuple[bool, Plan, str] (existing) · plan_tools.resolve_plan(path: str) -> Path (existing) · pt_review.read_incidents(path: Path, root: Path | None = None) -> list[dict[str, Any]] (existing)
**Produces:** pt_review.packet_state(a: argparse.Namespace, root: Path) -> Path · pt_review.test_log_text(path: Path) -> str | None · pt_review.seen_failing(entries: list[dict[str, Any]]) -> list[str]
  e.g. packet_state(Namespace(inline=True, plan="/w/.superlite"), Path("/w")) -> Path("/w/.superlite"); packet_state(Namespace(inline=True, plan=None), Path("/w")) -> Path("/w/.superlite")
  e.g. seen_failing([{"file": "tests/t.py", "line": 3, "context": "tests/t.py::test_a: assert 1 == 2", "kind": "test-failure", "agent": "run_tests", "resolution": "open"}, {"file": "tests/t.py", "line": 3, "context": "fixed: passed on a later run", "kind": "test-failure", "resolution": "fixed"}]) -> ["tests/t.py::test_a"]
**Review Focus:** protocol: `test_inline_takes_a_run_folder` (a folder with progress.md and test-summary.json, `--inline --spec S --plan <folder>`: exit 0, section 4 shows that summary's counts); `test_inline_with_a_plan_file_is_refused` (exit 2, stderr holds `--spec in place of --plan` and `run folder`); `test_plan_tools_keeps_the_run_folder_for_inline` (`plan_tools.main(["packet", "--inline", "--spec", S, "--plan", <folder without a plan>, ...])` exits 0); `test_pt_review_contract_resolves_a_run_folder` (`pt_review.main(["contract", "--plan", <folder whose plan.md exists>, ...])` reads that plan). file: `test_tests_log_is_shown` (`--tests log.txt` holding 60 lines: section 4 holds `cannot check it`, line 60 and not line 1); `test_tests_json_summary_unchanged` (a summary JSON still shows `passed`); `test_seen_failing_listed` (log above: section 4 holds `seen failing, then fixed: 1 test(s): tests/t.py::test_a`); `test_seen_failing_caps_at_ten` (12 fixed failures: 10 names and `+2 more`); `test_open_failure_not_listed` (an open test-failure is not in the seen line).
**Steps:** 1 write the two test files, 2 run them: FAIL, 3 implement, 4 run them plus tests/scripts/test_packet_inline.py and tests/scripts/test_packet_incidents_592.py: PASS, 5 report.
**Notes:** `packet_inputs` accepts `inline and a.plan` when `Path(a.plan).is_dir()`; for a file it raises `--inline takes --spec in place of --plan; --plan may name only the run folder, got the file <path>`. `cmd_packet` takes `sl = packet_state(a, root)` instead of `root / ".superlite"`; `pin_src` stays the spec for an inline packet. In `plan_tools.main`, the run-folder rewrite skips a folder when `argv[0] == "packet"` and `"--inline" in argv`. In `pt_review.main`, a folder given as `--plan` for any command but `packet --inline` becomes `plan_tools.resolve_plan(folder)`; its PlanError prints `error: <text>` and returns 2. `test_log_text` returns None for a missing file and for a file that parses as a JSON object; else `- test result from <path> (given with --tests; not a sl run_tests summary, so the packet cannot check it):` plus a fenced block of its last 40 lines, cut to 3000 characters from the front. `seen_failing` keeps `agent == "run_tests"` `test-failure` entries whose location's newest non-verified entry has a resolution in RESOLVED, in log order, without duplicates; the name is the context before its first `": "`. Section 4 gets `- seen failing, then fixed: N test(s): a, b (+M more)` after the summary rows when the list is not empty; the read uses every entry of the log, before the gone, ruled and stale filters.

### T2 packet since section and shard end · Complexity 4 (O-1) · Est. context 50k
**Owns:** tests/scripts/test_packet_since_1570.py, tests/scripts/test_packet_tests_shard_381.py, tests/scripts/test_packet_cut_code_819.py, tests/scripts/test_packet_trim_1085.py
**Also-touches:** skills/subagent-driven-development/scripts/pt_review.py, docs/tools.md, tests/scripts/test_docs_b268_tools.py
**Components:** 2
**LOC owned:** 140
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (2 components, about 140 LOC, fast tests)
**Covers:** 3, 4
**Consumes:** pt_review.run_ranges(root: Path, base: str | None) -> RunRanges (existing) · pt_review.git_diff_stat(root: Path, base: str | None, ranges: RunRanges | None = None, extra: Sequence[str] = ()) -> str (existing) · pt_review.full_diff(root: Path, base: str | None, ranges: RunRanges | None = None, extra: Sequence[str] = ()) -> str (existing) · findings.rounds_text(rows: list[dict[str, Any]], root: Path | None = None) -> str (existing) · finding_check.load(sd: str | Path) -> list[dict[str, Any]] (existing)
**Produces:** none (cmd_packet gains --since and the shard End line; the helpers stay private)
**Review Focus:** protocol: `test_since_adds_section_0e` (commit A, change a.py, commit B, change a.py again; `--since B`: section `## 0e. Changes since the reviewed head <B[:12]>` holds only the second change and its stat names a.py); `test_since_writes_the_whole_delta` (review-since.diff next to the packet holds the delta; a run without --since removes it); `test_since_caps_section_0e` (a 20000-character delta: section 0e under 9000 characters, marker `(truncated: since delta cut at 8000 of` naming review-since.diff); `test_since_not_a_commit` (`--since nope`: exit 2, stderr names `--since nope`); `test_since_fills_0b_from_the_findings_ledger` (findings.jsonl with one row, no --previous: section 0b holds `## Round 1`); `test_since_without_findings_says_so` (no ledger, no --previous: head holds `No earlier findings given`). file: `test_shard_ends_with_its_line_count` (a shard: its second-last line... last line is `End of shard (N lines)` and N equals the file's line count; its head names the same N); `test_cut_line_reads_to_the_end` (the cut-code line reads `Read in full before your verdict (section 8 cut their diff; read each to its end, with offsets when one Read stops early): src/big.py`).
**Steps:** 1 write test_packet_since_1570.py and the shard and cut-line asserts, 2 run them: FAIL, 3 implement, 4 run them plus tests/scripts/test_packet_inline.py, tests/scripts/test_packet_cuts_591.py and tests/scripts/test_docs_b268_tools.py: PASS, 5 report.
**Notes:** pt_review.py and docs/tools.md belong to other tasks (T1, T6): this task edits them in order, after T1. Add `--since` to the packet parser (help: `reviewed head of an earlier round: section 0e shows the diff from it; review-since.diff holds it whole`); check it as `--base` is checked, a failure raising ToolError `--since <sha> is not a commit`. Section 0e goes into `front` after the pin lines (0d): the title, `Recheck each earlier finding (section 0b) against this delta; section 8 still shows the whole change.`, the fenced stat of `git_diff_stat(root, since, run_ranges(root, since), extra)`, then `marked_cap(delta, 8000, "since delta", <abs review-since.diff>)` of `full_diff(root, since, ranges, fresh)`; its cut note goes into `cuts` as `section 0e: ...`. A head line after the shard line: `Second pass: section 0e holds the changes since the reviewed head <short>; recheck every earlier finding against them.` Without --previous and with --since, `finding_check.load(sl)` rows feed `findings.rounds_text(rows, root)` into section 0b (capped like --previous, path `<sl>/findings.jsonl`); an import or read error counts as no rows; no rows adds the head line `No earlier findings given: pass --previous F (sl findings rounds --plan P --out F writes it).` stdout gains `wrote <abs review-since.diff> (N chars) - changes since <short>`. The shard head gets `This shard has N lines and ends with `End of shard (N lines)`; when one Read stops early, Read on with an offset.` after its third line and the shard ends with a blank line and `End of shard (N lines)`; the packet's `Tests shard:` line keeps its truncated marker and appends `; it has N lines: read it to its End line`. Change the cut-code line text as the test says, and the same words in the docs/tools.md row that test_docs_b268_tools.py pins.

### T7 packet fixes from the plan pass · Complexity 4 (O-1) · Est. context 30k
**Owns:** tests/scripts/test_packet_plan_pass_b505.py
**Also-touches:** skills/subagent-driven-development/scripts/pt_review.py
**Components:** 2
**LOC owned:** 110
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3.5 min (2 components, about 110 LOC, fast tests)
**Covers:** 2, 3
**Consumes:** pt_review.seen_failing(entries: list[dict[str, Any]]) -> list[str] (T1) · pt_review.test_log_text(path: Path) -> str | None (T1)
**Produces:** none (fixes inside cmd_packet, seen_failing and the since section)
**Review Focus:** state: `test_seen_failing_reads_run_tests_rows` (a `test-failure` row and the `fixed: passed on a later run` row run_tests.resolve_passed writes, both with `agent` run_tests and `kind` test-failure: exactly `["tests/t.py::test_a"]`); `test_since_shows_edits_after_a_checkpoint` (a run whose checkpoint commit C follows the reviewed head B, then an uncommitted edit: section 0e and review-since.diff hold that edit); `test_since_section_caps_the_stat_too` (300 changed files: section 0e under 9000 characters, section 0c or 4 still follows, review-since.diff names all 300); protocol: `test_text_log_withdraws_the_fast_path` (a plan packet with nothing open and `--tests log.txt`: title `REVIEW REQUIRED`); `test_since_withdraws_the_fast_path` (a plan packet with nothing open and `--since`: title `REVIEW REQUIRED`); `test_packet_prints_the_reviewed_head` (clean tree: stdout `reviewed head: <HEAD sha>`; a dirty tree adds `uncommitted changes`).
**Steps:** 1 write test_packet_plan_pass_b505.py, 2 run it: FAIL, 3 fix pt_review.py, 4 run it plus tests/scripts/test_packet_since_1570.py, tests/scripts/test_packet_test_result_1621.py and tests/scripts/test_packet_cut_code_819.py: PASS, 5 report.
**Notes:** pt_review.py is T1's file; this task edits it after T2. `seen_failing` takes names only from rows whose resolution is not in RESOLVED; resolved rows only mark their location closed. Section 0e and review-since.diff use a plain range from the resolved `--since` SHA to the working tree (a RunRanges of that SHA with no checkpoint and no moved files), never `run_ranges`' checkpoint ranges; section 8 keeps `run_ranges`. The 8000-character cap covers section 0e's stat and hunks together, the marker still naming review-since.diff. A `--tests` text log and `--since` each withdraw the fast path: the title becomes `REVIEW REQUIRED` and the head gives the reason (`a --tests log the packet cannot check`, `a second pass (--since)`). Every packet in a git repo prints `reviewed head: <HEAD sha>` on stdout after the `wrote` line; when `git status --porcelain` lists anything outside `.superlite/`, the line adds ` (the tree has uncommitted changes, which a later --since <sha> shows again)`.

## seam

**Probe entry:** none (seam checks run consumer tests in scratch projects; the named tests build them)

### T3 seam blame and rulings · Complexity 6 (O-1) · Est. context 60k
**Owns:** tests/scripts/test_seam_blame_1581.py
**Also-touches:** skills/subagent-driven-development/scripts/pt_review.py
**Components:** 2
**LOC owned:** 170
**Tests:** fast
**Kind:** design
**Model:** opus
**Est. time:** 5 min (2 components, about 170 LOC, fast tests)
**Covers:** 5
**Consumes:** pt_review.planned_items(plan: Plan, task_ids: list[str] | None = None) -> list[Planned] (existing) · pt_review.ledger_rulings(path: Path) -> list[str] (existing) · pt_review.ruled(entry: dict[str, Any], rulings: list[str]) -> bool (existing) · pt_review.is_ruling(entry: dict[str, Any]) -> bool (existing) · pt_review.committed_tasks(ledger: Path) -> set[str] (existing)
**Produces:** pt_review.missing_names(out: str) -> list[str] · pt_review.producer_of(plan: Plan, name: str) -> str | None · pt_review.ruling_for(name: str, producer: str, rulings: list[str]) -> str | None · pt_review.stays_resolved(root: Path, entries: list[dict[str, Any]], file: str, line: int) -> dict[str, Any] | None
  e.g. missing_names("tests/test_trend.py:3:5: error[unresolved-attribute]: Type `Runner` has no attribute `trend`") -> ["Runner.trend"]
  e.g. missing_names("E   AttributeError: 'Runner' object has no attribute 'trend'") -> ["Runner.trend"]; missing_names("E   ImportError: cannot import name 'trend' from 'pkg.runner' (/x/pkg/runner.py)") -> ["pkg.runner.trend"]
  e.g. with T7 producing `pkg.runner.Runner.trend(self, days: int) -> list[float]`: producer_of(plan, "Runner.trend") -> "T7"; producer_of(plan, "Other.trend") -> None
  e.g. ruling_for("Runner.trend", "T7", ["T7 adds Runner.trend later by design"]) -> "T7 adds Runner.trend later by design"; ruling_for("trend", "T7", ["`trend` comes with T7"]) -> "`trend` comes with T7"; ruling_for("trend", "T7", ["trend is fine"]) -> None
**Review Focus:** state: `test_part3_blames_the_producing_task` (plan T2 --> T6, T7 produces Runner.trend, T6's test fails with `'Runner' object has no attribute 'trend'`, ledger commits T2 and T6: one incident, context starts `seam T7↔T6:`, ends `missing Runner.trend comes from T7, not committed yet`, keys `task` T6 and `awaits` T7); `test_part3_without_a_name_keeps_the_pair` (a plain assert failure: context starts `seam T2↔T6:`, no `awaits`); `test_ruling_naming_the_name_logs_nothing` (ledger `- Ruling: T7 adds Runner.trend later by design`: exit 0, stdout `RULED:`, log unchanged); `test_ruling_naming_the_location_logs_nothing`; `test_resolved_record_stays_closed` (a resolve record with epoch after the file's mtime: rerun logs nothing); `test_touched_file_reopens` (file mtime after the record: a new open entry); `test_automatic_close_does_not_keep_closed` (the newest entry is a `fixed: T7 committed; ...` record with `agent` pt_review, file untouched: the mismatch is logged); `test_missing_names_formats` (ty, mypy `"Runner" has no attribute "trend"`, pyright `Cannot access attribute "trend" for class "Runner"`, CPython type object and module forms).
**Steps:** 1 write test_seam_blame_1581.py, 2 run it: FAIL, 3 implement, 4 run it plus tests/scripts/test_seam_retry_1420.py, tests/scripts/test_pt_review_part3_env_1244.py and tests/scripts/test_pt_review.py: PASS, 5 report.
**Notes:** pt_review.py is T1's file; this task edits it after T2. `Mismatch` gains `producer: str = ""` and `missing: str = ""`. Part 3's failure path runs `missing_names` over the whole output and takes the first name whose `producer_of` is a task other than the consumer; it sets both fields and appends `; missing <name> comes from <task>` to the message. `producer_of` matches dotted suffixes (`Runner.trend` matches `pkg.runner.Runner.trend`), returns the task only when exactly one task matches. `ruling_for` matches a dotted name as a whole token; a bare name needs backticks around it and the producer id as a whole word in the same ruling. In `cmd_contract --seam`, a part 3 mismatch with a producer uses the label `seam <producer>↔<consumer>`; `, not committed yet` is added and the entry gets `awaits` only when `--ledger` is given and lacks the producer; every seam entry gets `task` (the consumer) and `epoch`. Before appending, a mismatch is skipped with `note: <file>:<line> not logged: <why>` when `ruled` matches its location or `ruling_for` its missing name (rulings from `--ledger`, else `<root>/.superlite/progress.md`), or `stays_resolved` returns the location's newest non-verified entry because it is an `is_ruling` record whose `agent` is neither `pt_review` nor `run_tests` (an automatic close never keeps a location closed) and whose `epoch` is not older than the file's mtime. When every mismatch is skipped the run prints `RULED: <label>: N mismatch(es) ruled or resolved before`, logs nothing and exits 0.

### T4 seam after commit · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/commit_task.py, tests/scripts/test_seam_after_1581.py, tests/scripts/test_commit_recheckpoint.py
**Also-touches:** skills/subagent-driven-development/scripts/pt_review.py
**Components:** 2
**LOC owned:** 110
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3.5 min (2 components, about 110 LOC, fast tests)
**Covers:** 5
**Consumes:** pt_review.rerun_consumer_tests(root: Path, consumer: Task, timeout: float) -> tuple[list[Mismatch], list[str]] (existing) · pt_review.open_entries(entries: list[dict[str, Any]], runs: list[dict[str, Any]]) -> list[dict[str, Any]] (existing) · pt_review.missing_names(out: str) -> list[str] (T3)
**Produces:** pt_review.recheck_after(plan: Plan, root: Path, task: str, log: Path, ledger: Path | None, timeout: float) -> int · commit_task.awaiting(log: str | Path, task: str) -> bool
  e.g. awaiting(log_with_entry_awaits_T7, "T7") -> True; awaiting(log_with_entry_awaits_T7, "T8") -> False; awaiting(missing_log, "T7") -> False
**Review Focus:** state: `test_after_closes_a_passing_incident` (open entry awaits T7, consumer T6's test now passes: exit 0, a `fixed` record at the same file:line whose context starts `fixed: T7 committed`); `test_after_keeps_a_failing_one_open` (test still fails: exit 1, a new open entry); `test_after_skipped_rerun_stays_open` (the consumer owns no existing test file, and a test file that collects no tests: no `fixed` record, stdout `SKIP:`, exit 1); `test_awaiting_ignores_a_closed_waiter` (the waiter's location has a newer `fixed` record: False); `test_seam_rechecks_when_the_producer_committed_meanwhile` (the ledger names T7 by the time the awaits entry is written: the same run appends the `fixed` record or the open entry without `awaits`); `test_after_with_nothing_awaiting` (stdout `after T7: no incident awaits it`, exit 0); `test_after_and_seam_exclude_each_other` (exit 2); `test_launch_starts_after_run` (launch_seam_checks with a log awaiting T7, task T7: a spawn whose args hold `--after`, `T7`, `--ledger`); `test_seam_launch_passes_the_ledger`.
**Steps:** 1 write test_seam_after_1581.py, 2 run it: FAIL, 3 implement, 4 run it plus tests/scripts/test_commit_recheckpoint.py and tests/scripts/test_commit_task_b94.py: PASS, 5 report.
**Notes:** `contract --after Tn` (exclusive with --seam; `--log` defaults to `<root>/.superlite/incidents.jsonl`) calls `recheck_after`: every entry of `open_entries(read_incidents(log), [])` whose `awaits` is Tn, once per location; its consumer is `entry["task"]` (a missing task: `note: <file>:<line> awaits Tn but names no plan task; left open`). A pass is a rerun that returned no mismatch and no note starting `part3 skipped`: it appends `{"file", "line", "context": "fixed: Tn committed; <consumer> tests pass with the real producer", "agent": "pt_review", "kind": "exception", "resolution": "fixed", "time", "epoch"}` and prints `PASS: <file>:<line> closed: Tn committed`; a skipped rerun appends nothing and prints `SKIP: <file>:<line> left open: <note>`; a failure appends an open entry as T3's seam logging does and prints `FAIL: ...`. Exit 0 when all closed, else 1. After a `--seam` run appends an entry with `awaits`, `cmd_contract` reads the ledger again; when the awaited task is committed by then, it calls `recheck_after` for that task in the same run, so a producer that committed meanwhile is not missed. `commit_task.launch_seam_checks` adds `--ledger <ledger>` to each seam run and, when `awaiting(log, task)`, starts `pt_review contract --plan P --after Tn --log L --ledger <ledger>` and adds `after Tn` to its list; T3 left the 200-character context cut as it was: clip the part 3 output line inside the message instead, so the `; missing <name> comes from <task>` ending survives (`test_long_output_line_keeps_the_blame`: a 400-character last line, the logged context still ends with `comes from T7, not committed yet`). `awaiting` is True when an entry with `awaits` equal to the task is its location's newest non-verified entry and its resolution is not resolved (`fixed`, `resolved`, `closed`, `wontfix`, `accepted`).

## reviewer and docs

**Probe entry:** none (agent text and docs; text tests check them)

### T5 final reviewer reads in parts · Complexity 2 (O-1) · Est. context 30k
**Owns:** agents/final-reviewer.md, tests/scripts/test_final_reviewer_partial_591.py, tests/scripts/test_final_reviewer_brief_564.py, tests/scripts/test_docs_b67_review_finish.py, tests/scripts/test_final_reviewer_long_reads_1582.py
**Components:** 1
**LOC owned:** 50
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2 min (1 component, about 50 LOC, fast tests)
**Covers:** 4
**Consumes:** none (agent text only)
**Produces:** none (agent text)
**Review Focus:** protocol: `test_reviewer_reads_long_files_in_parts` (agents/final-reviewer.md holds `Read on with an offset` for every file it may read and no `one Read per such file`); `test_shard_rule_names_the_end_line` (holds `End of shard (N lines)`); `test_section_0e_named` (holds `0e`); the three pinned tests updated to the new words.
**Steps:** 1 write test_final_reviewer_long_reads_1582.py, 2 run it: FAIL, 3 edit the agent text and the pinned tests, 4 run all four test files: PASS, 5 report.
**Notes:** The packet itself and images keep their rules. A truncated file, a Cut file, the tests shard and every file the brief names are read to their end: when one Read stops early, Read on with an offset until the last line; the reviewer lists a file as `unverified` only when a Read was refused. The shard line says the shard ends with `End of shard (N lines)` and counts as read once that line was read; a test file the shard's own `Left out:` line or a truncated marker in it names is read in full or listed `unverified`, like a truncated file of the packet (`test_shard_left_out_files_still_count`: the agent text names `Left out:` in the shard rule). The section 0b rule adds that section 0e (from `--since`) shows the changes since the reviewed head and is where each earlier fix is checked first. Keep the 300-word output rule and the tier list unchanged.

### T6 docs for packet and seam · Complexity 2 (O-1) · Est. context 40k
**Owns:** docs/tools.md, skills/subagent-driven-development/SKILL.md, skills/brainstorming/SKILL.md, skills/subagent-driven-development/fixing.md, skills/subagent-driven-development/fleet.md, tests/scripts/test_docs_b67_tools.py, tests/scripts/test_docs_b268_tools.py, tests/scripts/test_docs_packet_b505.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2.5 min (1 component, about 60 LOC, fast tests)
**Covers:** 1, 2, 3, 4, 5
**Consumes:** none (docs only)
**Produces:** none (docs)
**Review Focus:** protocol: `test_tools_doc_names_the_new_packet_flags` (docs/tools.md holds `--since`, `review-since.diff`, `section 0e`, `End of shard`, `seen failing, then fixed`, `--plan <run folder>`); `test_tools_doc_names_the_seam_changes` (holds `--after`, `awaits`, `RULED:`); `test_sdd_final_review_names_since` (skills/subagent-driven-development/SKILL.md holds `--since`).
**Steps:** 1 write test_docs_packet_b505.py, 2 run it: FAIL, 3 edit the docs, 4 run it plus the two pinned docs tests and tests/scripts/test_docs_inline_review_1386.py: PASS, 5 report.
**Notes:** docs/tools.md: the pt_review row says what spec sections 1-5 say, in its existing style; the commit_task row names the `--after` run. SKILL.md Final review 2: an inline packet may take `--plan <run folder>`; a later round adds `--since <sha>` (the `reviewed head:` line the earlier round's packet printed) with `--previous <rounds.md>`; a reviewed tree with uncommitted changes keeps the `--previous` flow, since `--since` then shows those changes again. brainstorming SKILL.md step 4, fixing.md and fleet.md: add `--since <reviewed head>` beside `--previous` where they name a later round. Keep every other sentence unchanged.

## Review Focus

- packet (CLI): protocol (flags, refusals, exit codes), file (review-since.diff, the shard, the state folder), state (incidents read before the filters, findings ledger).
- seam (CLI over a scratch project): state (awaits, rulings, resolve records, mtime), protocol (`--after` and `--seam` exclusive).
- reviewer and docs: protocol (the words the tests pin).

## Self-review

Spec sections 1-5 each map to a task (T1: 1, 2; T2: 3, 4; T3 and T4: 5; T5: 4; T6: all). The code tasks share pt_review.py, so T1 to T4 run in a chain; T5 runs beside T3 and T4.
