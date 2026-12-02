# Superlite B421: fleet wait reads the transcript first, collects held complete reports, finds reports; red runs survive follow-ups (#1366, #1379)

**Goal:** `fleet wait` takes a done or idle worker's report from its transcript before the screen, marks a full screen capture as cut, collects a complete report held as IDLE-BG after 5 min and names the background command; `fleet report` finds a label's report in the worker's own run and says when a stop dropped one; spawn prints the report path; the `--timeout` note stops contradicting itself and docs list every timeout unit in one place; a red run in any implementer report of a task counts, also after a follow-up overwrote the report; commit_task leaves a foreign edit its task never reported to the owner and warns on a file that lost most of its lines.
**Architecture:** `fleet_io.py` (wait loop, `_finish`, `_result`, `red_gap`, timeout note), `fleet_waits.py` (process-tree helper naming a background shell's command), `fleet.py` (`_report`, `stop`, spawn line), `commit_task.py` (foreign-edit cue, shrink warning), `docs/fleet.md`.
**Tech stack:** Python 3.10+ stdlib, pytest (through `sl run_tests`).
**Spec:** this file, section Design; issues #1366, #1379.
**Detail:** contracts
**Target-min:** 11
**Wave0:** none
**Coverage:** off
**Max chars:** 29000

Global constraints:
- Every new or changed code line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment the existing lines carry.
- Existing output texts stay byte-identical unless a task names the change (docs and tests pin them).
- Only the files a task Owns change; update another existing test file only where an exact expected string changes, and name it in your report. Run `sl` as an executable; verify with `sl run_tests --fast <own test files> --task Tn`. No version edits. `uv run ty check` stays clean for the changed files.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b421-fleet-wait-report/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.
- Do not touch: pyproject.toml, skills/subagent-driven-development/scripts/backlog_run.py, skills/subagent-driven-development/scripts/autocommit.py, skills/subagent-driven-development/scripts/build_prime.py, skills/subagent-driven-development/scripts/finish.py, skills/subagent-driven-development/scripts/plan_tools.py, skills/subagent-driven-development/scripts/shape.py, skills/subagent-driven-development/scripts/feedback.py, skills/subagent-driven-development/fleet.md, and the test files tests/scripts/test_backlog_run_resume_829.py, test_backlog_scratch_614.py, test_batch_cost_leads_699.py, test_fleet_brief_taken_909.py, test_fleet_launch_record_577.py, test_fleet_spawn_gone_1341.py, test_fleet_usage_unknown_917.py (other batches hold them).

Ruling: the transcript of a worker without a stop record for the send is the one its newest stop record of any turn names (as #1180 reads it); a worker that never stopped keeps the screen, now with the cut note (because the session-to-transcript lookup needs the account's config folder, a new seam) - cost if wrong: a lead's first-turn reply still comes from the screen, marked cut.
Ruling: the cut note is added when the screen capture fills the 80 lines `fleet wait` reads (`SCREEN_LINES`); the wait line keeps ` (screen)` unchanged (because a shorter capture holds the reply's start) - cost if wrong: a wrapped long reply under 80 lines carries no note.
Ruling: a bg stop is collected once it is at least `BG_MS` = 300000 ms old (from the stop record's `t`, so a restarted wait counts the same) and its transcript turn holds a JSON-valid report (`_rank == 3`); a status without the JSON block stays held (B349) - cost if wrong: a worker that later continues after its notification has its first report collected; its next turn is a new send.
Ruling: the background command comes from the process list (`fleet_waits.bg_command`): the longest-running `-c` shell below the worker's pane shell whose subtree runs no `claude`, named by its `eval '...'` text, else its leaf's arguments, cut to 80 characters; the Stop hook stays unchanged (because its `background_tasks` entries have no documented shape) - cost if wrong: no command named on that line.
Ruling: red runs count from implementer reports only (a fixer's red run proves the fixer's test, not the task's), across every report file naming the task and the `reds_before` an overwritten report carried (because `send --text` reuses the label and overwrites `T2.json`) - cost if wrong: a task whose only red run is a fixer's still gets `no red run`.
Ruling: the `--timeout` note reads `note: --timeout 590 read as 590 s; bare values of 60000 and more are ms` (because 1000 to 59999 is refused since #1314, so the issue's "1000 and more" would be false) - cost if wrong: one wording change.
Ruling: the timeout-unit table goes in docs/fleet.md only; skills/subagent-driven-development/fleet.md keeps its pinned sentence (because a skills/ edit adds the headless layer and the table belongs in the reference doc) - cost if wrong: the skill file still lacks the table.
Ruling: the "leave it to its owner" cue replaces the `--also` cue only when Tn has a fresh report that does not list the file; with no fresh report (fleet off) today's cue stays; the refusal stays (nothing staged, B274) - cost if wrong: a forgotten `files` entry sends the coordinator to the owner first.
Ruling: the shrink warning covers a file present before and after the commit with at least 100 lines before and at most 30% of them after; a deleted or binary file gets none; it is a stderr line plus an open `unsure` incident, which reviewers see in their brief's incident hotspots and the final packet - cost if wrong: an intended large cut costs one incident dismissal.
Ruling: fleet_waits.py (no batch lists it) and docs/fleet.md (only planned B430 and B431 list it) are edited here and named in notes.md.
Ruling: accept predicted 37 min over the 11 min target - T5 documents T1 and T2's output, and T1 is one file's five changes - cost if wrong: some wall time.
LAYERS: unit

```mermaid
flowchart LR
  ST[stop record or none] --> W["fleet_io.wait: transcript first, BG_MS release"]
  PS[ps + herdr process-info] --> BC["fleet_waits.bg_command"] --> W
  W --> FI["_finish / _result: cut note, reds_before"]
  FI --> RP["fleet/reports/L.md, L.json"]
  RP --> RG["fleet_io.red_gap"] --> CT["commit_task red note, review brief"]
  RP --> FR["fleet._report: report_dir, dropped pointer"]
  SP["fleet stop"] --> FR
  CT2["commit_task: cue, shrink warning"] --> INC[incidents.jsonl]
```

## Design

### 1. Transcript first (#1366 part 1, part 2's send --text case)
In `fleet_io.wait`'s done/idle branch, `_turn_report` runs before the screen is judged; its text wins (source `transcript`). The screen is used only when it returns "". A compaction summary record in the turn must not hide the report that follows it.

### 2. Cut screen reports (#1366 part 2)
A screen-source `.md` whose capture holds `SCREEN_LINES` (80) lines or more starts with `CUT_NOTE` and a blank line; the parse still reads the screen text alone.

### 3. IDLE-BG (#1366 part 3)
A bg stop whose record is `BG_MS` old and whose transcript holds a JSON-valid report is collected (`_finish(..., "transcript", bg=True)`). The IDLE-BG line names the running background command when one is found.

### 4. Report location, stop, spawn (#1366 part 4)
`fleet report <label>` reads the run folder of the worker that held the label (`report_dir`). `fleet stop` records a dropped, uncollected task and says so; `fleet report` on that stopped worker points to its transcript instead of an older report. A spawn that sends a brief prints the report path.

### 5. Timeout note and units (#1366 part 5)
New note wording (Rulings); docs/fleet.md gets one table of timeout units.

### 6. Red runs across reports (#1379 part 1)
`red_gap` returns None when any implementer report naming the task proves a red run, counting `reds_before`; otherwise the newest report's gap text, unchanged.

### 7. Foreign-edit cue (#1379 part 2)
An edit in another task's file that Tn's fresh report does not list gets a cue to leave it to its owner.

### 8. Shrunk files (#1379 part 3)
commit_task warns on stderr and logs an open incident for a file that lost most of its lines.

## File structure
- `skills/subagent-driven-development/scripts/fleet_io.py`: wait loop, `_finish`, `_result`, `red_gap`, timeout note (T1).
- `skills/subagent-driven-development/scripts/fleet.py`: `_report`, `stop` and its CLI, spawn report line (T2).
- `skills/subagent-driven-development/scripts/commit_task.py`: cue, `shrunk`, warning (T3).
- `skills/subagent-driven-development/scripts/fleet_waits.py`: `bg_leaf`, `bg_command` (T4).
- `docs/fleet.md`: the user-facing text of all of it (T5).

## Task graph
```mermaid
flowchart LR
  T1[wait and red runs]
  T2[report stop spawn]
  T3[commit cue and shrink]
  T4[bg command name]
  T5[fleet docs]
  %% taskgraph
  T1 --> T5
  T2 --> T5
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 wait and red runs :t1, 0, 692s
  T5 fleet docs :t5, 692, 558s
  section lane 2
  T2 report stop spawn :t2, 0, 669s
  section lane 3
  T3 commit cue and shrink :t3, 0, 628s
  section lane 4
  T4 bg command name :t4, 0, 600s
```

critical path: T1 → T5 (20.8 min) · peak width 4 · predicted build 20.8 min · predicted total ≈ 37.3 min (target ✗ 11.0)

## Package: fleet wait and reports
App type: CLI (fleet wait, report, stop, spawn, commit_task) over library helpers. Categories: protocol (stdout and stderr lines, exit codes), state (stop records, worker records, report files), file (report folders of other runs, transcripts), numeric (thresholds, timeouts).
Specific risks: a transcript of an earlier turn taken as this send's report; a held bg report collected while the worker still works; a stale `dropped` after a resume; the cue changing for fleet-off runs; an exact-output test broken by a new line.
**Probe entry:** none (library helpers and CLI paths that start panes; the cases are named tests).

### T1 wait and red runs · Complexity 6 · Est. context 55k
**Owns:** skills/subagent-driven-development/scripts/fleet_io.py, tests/scripts/test_fleet_wait_report_1366.py, tests/scripts/test_red_gap_reports_1379.py, tests/scripts/test_fleet_wait_bg_1180.py
**Components:** 3
**LOC owned:** 260
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 5 min (3 components, about 260 LOC, fast tests)
**Covers:** 1, 2, 3, 5, 6
**Consumes:** none
**Produces:** fleet_io.BG_MS: int = 300000 · fleet_io.SCREEN_LINES: int = 80 · fleet_io.CUT_NOTE: str = "cut: screen capture, start may be missing (last 80 pane lines; the transcript held no report)" · fleet_io.red_gap(sd, tid, owns) -> str | None · fleet_io._bg_command(sd, wid, w) -> str | None
e.g. red_gap(sd, "T2", ["tests/test_a.py"]) with T1.json (label "T1,T2", role implementer, reds {"T2": "1 failed"}) and a newer T2.json (role implementer, red "none - no test") -> None
e.g. red_gap(sd, "T2", ["tests/test_a.py"]) with only T2.json (red "none - no test", no reds_before) -> "its report says `none - no test`, but it owns test files (tests/test_a.py)"
**Review Focus:** state: `test_idle_status_screen_reads_transcript_first` (worker done, no stop record for the send, an older stop record names transcript `tr`; `tr` holds the send's user turn, then a compaction record `{"type": "user", "isCompactSummary": true, ...}`, then the assistant's full report (Status line plus JSON block); the screen shows only `Status: DONE` -> result source `transcript`, `T3.md` equals `report_text(tr)`, no ` (screen)` on the line); `test_idle_screen_used_without_transcript_status` (transcript turn without a status -> source `screen`); `test_idle_earlier_turn_not_taken` (transcript's newest sender turn began before the send -> screen); file: `test_full_screen_report_has_cut_note` (80-line screen with a status -> `T3.md` starts `CUT_NOTE + "\n\n"`); `test_short_screen_report_no_note` (10 lines -> `.md` equals the screen text); state: `test_bg_complete_report_collected_after_bg_ms` (bg stop `t = now - BG_MS - 1000`, transcript turn with a JSON-valid DONE report -> one DONE result, source `transcript`, worker no longer busy); `test_bg_complete_report_held_before_bg_ms` (`t = now - 1000` -> `W1 T3 IDLE-BG` once, TIMEOUT); `test_bg_status_without_json_held` (old `t`, text with a status and no JSON -> held); protocol: `test_idle_bg_line_names_command` (`_bg_command` patched to `"cat > notes.txt"` -> line `W1 T3 IDLE-BG (its turn ended while its own background work runs: cat > notes.txt; waiting for that work's notification, or 5 min for a complete report)`); `test_idle_bg_line_without_command` (None -> the same line without `: cat > notes.txt`); `test_timeout_note_wording` (`fleet_io wait W1 --timeout 590` stderr holds `note: --timeout 590 read as 590 s; bare values of 60000 and more are ms`); state: `test_red_gap_any_report_counts` and `test_red_gap_newest_gap_when_none_proves` (the e.g. lines); `test_overwrite_carries_reds_before` (`_result` writes T2.json with red `1 failed`, then again for the same label with red `none - no test` -> json `reds_before == {"T2": "1 failed"}` and `red_gap` None); `test_red_gap_fixer_red_ignored` (a fixer-role report with red `1 failed` and an implementer report with none -> the implementer's gap text).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** Transcript first: in the done/idle branch call `late = _turn_report(sd, wid, w)` before `unread`; if `late`: `_take`, `_finish(..., late, "transcript")`, `continue`; keep `unread` for `_ask`. Use `SCREEN_LINES` in that branch's `read_screen` call. Cut note: in `_finish`, `source == "screen"`, `tail is None` and `len(text.splitlines()) >= SCREEN_LINES` -> `body = CUT_NOTE + "\n\n" + text`. BG release: in the `waiting_bg` branch after `_asks_main`: `tr = rec.get("transcript")`; if `tr` and `now - int(rec["t"]) >= BG_MS` and `_rank(report_text(tr)) == 3`: `_take`, `_finish(sd, wid, w, text, "transcript", bg=True)`, `continue`. The IDLE-BG line (printed once per wait call, as today) is `f"{wid} {label} IDLE-BG (its turn ended while its own background work runs{': ' + cmd if cmd else ''}; waiting for that work's notification, or {BG_MS // 60000} min for a complete report)"` with `cmd = _bg_command(sd, wid, w)`; `_bg_command` returns None for a remote worker or no `pane_id`, else `fleet_waits.bg_command(w["pane_id"])` (lazy import) inside `try/except Exception` -> None (T4 lands it; tests patch `_bg_command`). If an existing test in test_fleet_wait_bg_1180.py uses an old `t` with a JSON report, make its `t` recent. reds_before: in `_result`, before writing `jp`, when the file at `jp` is a role-implementer report and the new one is too, carry `old.get("reds_before", {})` plus each id of the old label whose red (its `reds[id]`, else `red`) is proven (`_red_names_failure` and not starting `none`) as `"reds_before": {id: red}` (only when non-empty). red_gap: gather every role-implementer report naming tid; if any proves a red run for tid (its own red or `reds_before[tid]`), return None; else the newest's gap as today. Update the module docstring lines for #1180 holds and `Red runs` to the new rules.

### T2 report stop spawn · Complexity 5 · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/fleet.py, tests/scripts/test_fleet_report_stop_1366.py
**Components:** 3
**LOC owned:** 180
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 4 min (3 components, about 180 LOC, fast tests)
**Covers:** 4
**Consumes:** none
**Produces:** fleet._dropped_where(sd, wid, w) -> str
e.g. _dropped_where(sd, "W4", w) with a stop record of W4 naming /t/s.jsonl -> "transcript: /t/s.jsonl"
e.g. _dropped_where(sd, "W4", {"session": "abc"}) with no stop record -> "session abc" · with neither -> "no transcript recorded"
**Review Focus:** file: `test_report_label_in_worker_run` (a worker whose `state_dir` is another existing run, `last_task` `seed-check`, report at `<other>/fleet/reports/seed-check.md` -> `fleet report seed-check` prints it, exit 0); `test_report_label_own_run_unchanged`; state: `test_stop_busy_prints_dropped_line` (W4 busy on R1, older stop record names `tr` -> stdout `stopped W4`, stderr `W4 R1: stopped before its report was collected; transcript: <tr>`); `test_stop_ready_worker_no_dropped_line`; `test_report_stopped_dropped_points_to_transcript` (W4 had `last_task` R0 with `R0.md`, then busy on R1 and stopped -> `fleet report W4` exits 1, stderr `error: W4 R1 was stopped before its report was collected; transcript: <tr>`, R0's report not printed); `test_report_stopped_after_ended_turn_prints_it` (a stop record after the send exists -> the ended-turn text prints as today); `test_dropped_cleared_by_new_send` (`dropped_sent` differs from the record's `sent` -> no pointer); protocol: `test_spawn_brief_prints_report_path` (`fleet spawn --role research --brief F --label R9` -> stdout has `W1 R9 sent` then `W1 R9 report: <report_dir>/R9.json`); `test_for_dispatch_prints_no_report_line`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `_report` for an id not in the workers: the worker whose `task` or `last_task` first comma part equals it (newest `sent` when several) gives `rd = fio.report_dir(sd, w)`, else `sd / "fleet" / "reports"` as today. `stop()`: for a local or remote target with a `task` before stopping, set `dropped` = that task and `dropped_sent` = its `sent` on the record after `fs.set_state(..., "stopped")` (under `fs.locked`); a target without a task gets `dropped` removed. The `stop` CLI branch prints, after each `stopped Wn`, for a worker whose record now has `dropped`: stderr `f"{wid} {dropped}: stopped before its report was collected; {_dropped_where(sd, wid, w)}"`. `_report`: after the `_ended_stop` branch and before the busy check, a `stopped` worker with `dropped` and `dropped_sent == sent` prints stderr `f"error: {x} {dropped} was stopped before its report was collected; {_dropped_where(...)}"`, exit 1. `_dropped_where` reads `fio.latest_stop(sd, wid, 0)`'s `transcript`, else `w["session"]`. Spawn: in `_spawn_cmd`, after the `--brief` send and before `if a.wait`, print `f"{wid} {label} report: {fio.report_dir(sd, record) / (label.split(',')[0] + '.json')}"`; `--for-review` and `--package` spawns print the same after their send; `--for-dispatch` prints none.

### T3 commit cue and shrink · Complexity 4 · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/commit_task.py, tests/scripts/test_commit_task_1379.py
**Components:** 2
**LOC owned:** 170
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 4 min (2 components, about 170 LOC, fast tests)
**Covers:** 7, 8
**Consumes:** none
**Produces:** commit_task.fresh_report(sd, tid, since) -> dict | None · commit_task.shrunk(sha: str, files: list[str]) -> list[tuple[str, int, int]]
e.g. shrunk(sha, ["a.py"]) where a.py had 600 lines at sha^ and 50 at sha -> [("a.py", 600, 50)]
e.g. shrunk(sha, ["a.py"]) for 600 -> 400, 90 -> 0, or a.py deleted at sha -> []
**Review Focus:** protocol: `test_unlisted_foreign_edit_cue_leaves_it_to_owner` (T3 committed owns b.py; T2's fresh report lists only a.py; b.py dirty -> exit 1, `T2 FAILED: edits b.py owned by T3`, next line exactly `next: b.py is not in T2's report; leave it to its owner: commit_task T3 --plan <P>, then commit_task T2 --plan <P>`, no `--also` in the output); `test_unlisted_running_owner_cue` (T3 running -> `next: b.py is not in T2's report; leave it to its owner: once T3 is done: commit_task T3 T2 --plan <P>`); `test_listed_foreign_edit_keeps_also_cue` (report lists b.py -> today's `next: commit_task T2 --also b.py --ruling TEXT --plan <P>`); `test_no_report_keeps_also_cue` (no fleet report -> today's cue); numeric: `test_shrunk_file_warns_and_logs_incident` (a.py 600 lines at base, T2 leaves 50 -> stderr `T2: a.py lost 550 of 600 lines (92%); check that a write did not truncate it (#1379)`; incidents.jsonl gains file a.py, line 0, kind `unsure`, open, that text); `test_shrunk_thresholds` (100 -> 30 warns; 100 -> 31, 600 -> 400, 99 -> 0, deleted, binary give none); `test_shrunk_reused_checkpoint_silent` (no change since the task's checkpoint -> no warning).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `fresh_report` is the newest report naming tid newer than `since` (as `fresh_report_files` picks it; that function then returns its `files`). In the edits block: `listed` = edits found in `reported`, `unlisted` = the ones added from `rest`; when `unlisted` and `fresh_report(...)` is not None, those files get the cue above (one `note_once` per owner group, owners in plan order) and only `listed` files go into `also_call`; with no listed file no `--also` cue prints. Refusal text unchanged. `shrunk`: one `git diff --numstat sha^ sha -- files` (skip `-` rows), old count from `git show sha^:<f>` lines, keep `old >= 100 and new * 10 <= old * 3` with the file present at sha. Call it after `sha` is known and `not reused` (both autocommit paths); print each line to stderr and log through `nt.add_incidents(a.log, [(f, 0, text, "unsure", "commit_task", "open")])`. Percent is `round((old - new) * 100 / old)`.

### T4 bg command name · Complexity 3 · Est. context 25k
**Owns:** skills/subagent-driven-development/scripts/fleet_waits.py, tests/scripts/test_fleet_waits_bg_1366.py
**Components:** 2
**LOC owned:** 130
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Est. time:** 2 min (2 components, about 130 LOC, fast tests)
**Covers:** 3
**Consumes:** none
**Produces:** fleet_waits.bg_leaf(root: int, procs: list[tuple[int, int, int, str]]) -> str | None · fleet_waits.bg_command(pane_id: str) -> str | None · fleet_waits.BG_MAX: int = 80
e.g. bg_leaf(100, [(100, 1, 900, "-zsh"), (101, 100, 890, "claude --model opus"), (102, 101, 300, "caffeinate -i -t 300"), (103, 101, 600, "/bin/zsh -c source /x/snap.sh 2>/dev/null || true && eval 'cat > notes.txt' < /dev/null && pwd -P >| /tmp/claude-1-cwd"), (104, 103, 600, "cat")]) -> "cat > notes.txt"
e.g. bg_leaf(100, [(100, 1, 900, "-zsh"), (101, 100, 890, "claude --model opus"), (102, 101, 300, "caffeinate -i -t 300")]) -> None
**Review Focus:** `test_bg_leaf_names_eval_command` (first e.g.); `test_bg_leaf_none_without_shell` (second e.g.); `test_bg_leaf_unescapes_quotes` (`eval 'echo '\''hi'\'''` -> `echo 'hi'`); `test_bg_leaf_longest_running_wins` (two bg shells, 600 s and 60 s -> the 600 s one's command); `test_bg_leaf_leaf_args_without_eval` (`/bin/sh -c sleep 100` with child `sleep 100` -> `sleep 100`; a childless one -> its own args); `test_bg_leaf_skips_shell_running_claude` (`zsh -c claude --model x` whose child is `claude --model x` -> None); `test_bg_leaf_cut_at_80` (a 200-char command -> at most 80 characters, ended at a word); `test_bg_command_failure_gives_none` (`hc.call` raising `HerdrError` -> None).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** A shell is a process strictly below `root` whose first word's basename (a leading `-` dropped) is `sh`, `bash`, `zsh`, `dash` or `ksh` and that has a word `-c` or a short-option word (one `-`) ending in `c`. Skip a shell with a strict descendant whose first word's basename is `claude`. Pick the shell with the largest seconds (tie: lowest pid). Name: the text inside its first `eval '...'` (the quoted part may hold `'\''`, read back as `'`), else the args of its longest-running leaf descendant, else its own args; cut with `_cut(text, BG_MAX)` (give `_cut` an optional limit, default `LABEL_MAX`). `bg_command`: `hc._pick(hc.call(["pane", "process-info", "--pane", pane_id]), "process_info")["shell_pid"]` as `suffixes` reads it, then `bg_leaf(root, _ps())`; any exception `suffixes` catches gives None.

### T5 fleet docs · Complexity 2 · Est. context 25k
**Owns:** docs/fleet.md, tests/scripts/test_fleet_docs_1366.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 1.5 min (1 component, about 60 LOC, fast tests)
**Covers:** 1, 2, 3, 4, 5
**Consumes:** none
**Produces:** docs/fleet.md sentences listed in Notes
**Review Focus:** `test_fleet_docs_1366_sentences` (each Notes sentence occurs exactly once in docs/fleet.md); `test_fleet_docs_timeout_table` (the table header row and its five flag rows occur once).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** Add, each as its own bullet after the `fleet wait` bullets (the one starting `- A bare \`--timeout\` from 1000 to 59999`): `- A done or idle worker without a stop record for the send is read from its transcript first (its newest turn, when it began after the send and holds a status); the screen is the fallback, and a screen report whose capture fills the 80 lines wait reads starts with \`cut: screen capture, start may be missing (last 80 pane lines; the transcript held no report)\` (#1366).` and `- \`Wn T3 IDLE-BG (its turn ended while its own background work runs: <command>; ...)\`: the turn ended while the worker's own background shell runs, named from the process list when one is found; a stop record at least 5 min old whose transcript holds a complete report (a Status line and the JSON block) is collected then (#1366).` After the `fleet report` bullet: `- \`fleet report <label>\` reads the run folder of the worker that held the label (its \`state_dir\`); a worker stopped before its report was collected prints \`error: Wn L was stopped before its report was collected; transcript: <path>\` (exit 1) instead of an older report (#1366).` After the first `fleet stop` bullet: `- Stopping a worker whose report was not collected prints \`Wn L: stopped before its report was collected; transcript: <path>\` on stderr (#1366).` After the `fleet spawn --tier sonnet` bullet: `- A spawn that sends a brief prints \`Wn L report: <run>/fleet/reports/<id>.json\` after its \`Wn L sent\` line (#1366).` Then, after the bullet list holding the `fleet wait` bullets, a paragraph `Timeout units (#1366):` and the table: header `| Flag | Unit |`, rows `| \`fleet wait --timeout\`, \`fleet spawn --wait --timeout\` | ms; a bare 1 to 999 is seconds (with a note), a bare 1000 to 59999 is refused, \`580s\`, \`9m\` and \`1500ms\` work, \`0\` waits without a limit; default 540000 |`, `| \`fleet spawn --machine-wait\` | seconds (default 100) |`, `| \`run_tests --wait --timeout\` | seconds |`, `| \`backlog wait --timeout\`, \`backlog run --timeout\` | seconds |`, `| \`golden run --timeout\` | seconds |`. Keep every existing sentence (tests/scripts/test_fleet_b1_docs.py pins some).

## Review Focus
Package fleet wait and reports: CLI, protocol, state, file, numeric; cases are in each task. Running-app checks: none (no UI).

## Self-review
Coverage: Design 1-8 map to T1-T5. No placeholders. No task consumes another's names (T1 calls T4's `bg_command` through `_bg_command`, which tests patch). No two tasks share a file; T5 follows T1 and T2 because it describes their output.
