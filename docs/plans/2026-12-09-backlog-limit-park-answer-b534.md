# Plan: a usage-limit stop pauses the batch, a stamp answer runs the stamp, a park names killed background commands (B534)

**Goal:** `backlog wait`/`run` pause a batch whose lead stopped on a usage limit and resume it after the reset (#1692); the backlog answer runs `test_layers.py stamp` when main or Max picks a stamp-by-ruling option (#1701); a park records the lead's background commands and the resume brief lists them (#1704).
**Architecture:** one new stdlib module `usage_limits.py` parses limit stop texts and keeps a machine-wide `{account: reset}` file under `history.home()`; `backlog_run._round` pauses and resumes; `fleet.choose_account` and `backlog status` read the file; `cmd_answer` runs the stamp in the batch worktree; `fleet_waits.bg_commands` lists every background shell of a pane; `_park` stores them and `_resume_state` prints them.
**Tech stack:** Python 3.11 stdlib scripts in `skills/subagent-driven-development/scripts/` (every code line keeps the repo's `# O(...)` comment), pytest in `tests/scripts/`; `uv run ruff check` and `uv run ty check` pass.
**Spec:** this file, `## Design`
**Detail:** contracts
**Wave0:** none
**Max chars:** 32000
**Coverage:** off (bounded change to three existing backlog flows; the Requirements map holds every acceptance line)

## Design

Understanding (issues #1692, #1701, #1704; no Max decision):
- #1692: a lead's stop text "You've hit your 5-hour limit, resets 2:20pm" is today re-prompted into the limited pane, then parked as `no status in stop text`. Wanted: the account marked limited until the reset, the batch kept running but paused, the same lead resumed after the reset, the limit visible in `backlog status` and account placement.
- #1701: `cmd_answer` records an option's `runs`/`command` as a main step and only tells the lead. Wanted: picking a stamp-by-ruling option runs the stamp for the batch's tree.
- #1704: `_park` closes the lead's pane (`fleet.stop`), which kills its background shells. Wanted: the resume brief lists the commands that ran at park time.

Design:
- **Limit stop.** `usage_limits.limit_until(text, ref_ms)` returns the reset in ms for a short stop text (at most 300 characters, no `Status:` line) that starts with a limit phrase, else None. A limit text with no readable reset gives `ref_ms + FALLBACK_MS` (one hour). `_round` checks `rec["last"]` before the transcript and status checks. On a hit it marks the lead's account (`fleet.json` `workers[lead]["account"]`, the part before `@`) with `usage_limits.mark`, sets `limited_until` and `limited_account` on the batch, moves `since` and prints `B paused: ...`. A batch with `limited_until` is skipped each round until `now >= limited_until + RESUME_MS` (60 s). Then the loop clears both keys, sends `LIMIT_RESUME` into the lead's pane and prints `B resumed: ...`. When that send fails, the batch is parked as `usage limit reset: resume not delivered`. A new limit stop after the resume pauses the batch again.
- **Limit store.** `<history.home()>/usage-limits.json` `{"accounts": {name: until_ms}}`, one file per machine, so every run's `choose_account` sees it (conftest gives each test its own SUPERLITE_HOME). Writes happen under `fcntl.flock`, through a temporary file and `os.replace`; expired entries drop on write; an unreadable file reads as empty. `choose_account` drops each limited account beside the signed-out ones and prints `usage_limits.status_line()` to stderr. `backlog status` prints the same line, and a paused batch's `next` column reads `paused: usage limit of <account> until <clock>`.
- **Stamp answer.** For each answered question, `stamp_layer` returns a layer from the picked option's step command when that splits as `python3|python scripts/test_layers.py stamp <layer> ...`. Without a command, the picked label must hold `stamp` and `by ruling`, and the layer is the first of unit, headless, tui or evals named in the label, else in the question. When the worktree has `scripts/test_layers.py`, `cmd_answer` runs `sys.executable scripts/test_layers.py stamp <layer> --ruling <text> --root <worktree>` (argv list, cwd the worktree, timeout 120 s) before it writes anything. The lead's command text is never executed. A failed stamp refuses the answer (exit 2, nothing written, still needs_decision). A done stamp drops that question's step and adds `STAMPED` to the lead message. The lead brief gains one line that tells the lead to put `runs`/`command` on that option.
- **Park.** `_park` and `_round`'s self-parked branch call `_bg_at_park(sd, lead)` before `_stop`: it reads the lead's `pane_id` and calls `fleet_waits.bg_commands`. A remote lead, a T3 lead, a missing pane or any error gives `[]`. The list goes into the batch as `bg_at_park`, or the key is removed when the list is empty. `_resume_state` adds `BG_LINE` when the key is set. The park does not wait for those commands: a park comes from a stuck, idle or gone lead, and waiting would stall it.

Rulings:
- Ruling: the limit store is machine-wide in `history.home()`, not in one run's fleet.json, because an account's limit holds for every run on the machine (lead's ruling).
- Ruling: a limit stop is a short text that starts with a limit phrase: "you've hit/reached your ... limit", "... limit reached", "Claude usage limit reached". A report that quotes one keeps the re-prompt path (lead's ruling).
- Ruling: an unreadable reset time waits one hour (FALLBACK_MS), and a resume waits 60 s past the reset (RESUME_MS). A repeated limit stop pauses the batch again (lead's ruling).
- Ruling: the same lead resumes after the reset. The other path in #1692, "the worktree goes to a lead on another account", is the existing park plus `backlog start`, which now skips the limited account (lead's ruling).
- Ruling: `cmd_answer` builds the stamp argv itself and never runs the lead's command string, because question.json is lead-written text (lead's ruling).
- Ruling: a park lists the killed background commands and does not wait for them (lead's ruling).

## Global constraints

- Edit only the files a task owns or lists under Also-touches. `accounts.py`, `fleet_placement.py`, `state.py`, `orchestrator.py`, `scripts/test_layers.py`, `docs/fleet.md` and `fleet_roles.py` are held by other running batches: call them, never edit them.
- Tests never run the real `herdr`, `gh`, `claude-profile` or `ps`. Backlog loop tests use the `bk` fixture and helpers `put`, `get`, `run`, `running` from `tests/scripts/test_backlog_run.py`. Its fake `fleet_state.load(sd)` returns `bk.fleets.get(str(sd), {"workers": {}})`, `bk.stops[wid]` is a stop record, sends land in `bk.calls` as `("text", ...)`, and `br._now_ms` is fixed at 5000.
- Existing tests stay green unchanged unless the task names them.
- Run only the touched test files locally (`sl run_tests --fast <files>`); never the whole suite on this Mac.
- Standing note from main: This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b534-backlog-lead-limit-park-answer/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Requirements map

| Requirement | Tasks |
|---|---|
| #1692 limit stop marks the account until the reset | L1, L3 |
| #1692 batch stays running but paused, not parked | L3 |
| #1692 same lead resumes after the reset | L3 |
| #1692 backlog status and account placement show the limit | L2 (`sl fleet placement`'s machine table is fleet_placement.py, held by B531: a follow-up) |
| #1701 a stamp-by-ruling answer runs the stamp | A1 |
| #1704 resume brief lists background commands killed at the park | P1, P2 |
| docs for all three | D1 |

```mermaid
flowchart LR
  STOP[(lead stop record)] --> ROUND["backlog_run._round"]
  ROUND -->|limit text| UL["usage_limits.limit_until / mark"]
  UL --> FILE[(home/usage-limits.json)]
  FILE --> CA["fleet.choose_account"]
  FILE --> ST["backlog status"]
  ROUND -->|after reset| SEND["fleet_io send LIMIT_RESUME"]
  ANS["backlog_run.cmd_answer"] -->|stamp option| TL["scripts/test_layers.py stamp, in the worktree"]
  PARK["backlog_run._park"] --> BG["fleet_waits.bg_commands"]
  PARK --> REC[(batch bg_at_park)] --> BRIEF["_resume_state BG_LINE"]
```

```mermaid
flowchart LR
  L1[usage_limits]
  P1[bg_commands]
  A1[answer stamp]
  L2[limit readers]
  P2[park capture]
  L3[limit loop]
  D1[docs]
  %% taskgraph
  L1 --> L2
  L1 --> L3
  A1 --> P2
  P1 --> P2
  P2 --> L3
  L2 --> D1
  L3 --> D1
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  A1 stamp answer :a1, 0, 451s
  P2 park capture :p2, 451, 446s
  L3 limit loop :l3, 897, 454s
  D1 docs :d1, 1351, 498s
  section lane 2
  L1 usage limits :l1, 0, 415s
  L2 limit readers :l2, 415, 477s
  section lane 3
  P1 background commands of a pane :p1, 0, 388s
```

critical path: A1 → P2 → L3 → D1 (30.8 min) · peak width 3 · predicted build 30.8 min · predicted total ≈ 47.5 min

## Package: backlog loop and accounts (#1692, #1701, #1704)

App type: CLI and library. Categories: protocol (stop texts, answer files), state (batch keys, the limit file), file (atomic write), encoding (reset times).
**Probe entry:** none (each function needs batch state, a fleet fake or a reference time; the Review Focus cases are named tests)

### L1 usage limits · Complexity 4 · Est. context 32k
**Owns:** skills/subagent-driven-development/scripts/usage_limits.py, tests/scripts/test_usage_limits_1692.py
**Components:** 1
**LOC owned:** 150
**Tests:** fast
**Model:** sonnet
**Consumes:** history.home() -> Path (existing)
**Produces:** `usage_limits.limit_until(text: str | None, ref_ms: int, tz: str | None = None) -> int | None` · `usage_limits.mark(account: str, until_ms: int) -> None` · `usage_limits.active(now_ms: int | None = None) -> dict[str, int]` · `usage_limits.clock(ms: int, tz: str | None = None) -> str` · `usage_limits.status_line(now_ms: int | None = None, tz: str | None = None) -> str | None` · `usage_limits.FALLBACK_MS: int = 3600000`
  e.g. `limit_until("You've hit your 5-hour limit, resets 2:20pm", 1796810400000, "UTC")` -> `1796826000000`
  e.g. `limit_until("PONG", 1796810400000)` -> `None`
  e.g. `mark("c3", 1796826000000); active(1796810400000)` -> `{"c3": 1796826000000}`; `active(1796826000001)` -> `{}`
  e.g. `clock(1796826000000, "UTC")` -> `"Dec 09 14:20"`; `status_line(1796810400000, "UTC")` after that mark -> `"accounts limited: c3 until Dec 09 14:20 (usage limit)"`
**Review Focus:** `test_report_quoting_a_limit_is_no_stop`: `"Status: DONE\nYou've hit your limit, resets 2pm"` -> None; `test_long_text_is_no_stop`: `"You've hit your limit " + "x" * 300` -> None; `test_bad_hour_falls_back`: `"5-hour limit reached ∙ resets 25:00"` with ref R -> `R + FALLBACK_MS`; `test_corrupt_file_reads_empty`: file text `{` -> `active()` is `{}` and `mark` still writes
**Test code:** the four e.g. lines; `test_next_day`: `limit_until("5-hour limit reached ∙ resets 2pm", 1796828400000, "UTC")` -> `1796911200000`; `test_zone_in_text_wins`: `limit_until("Claude usage limit reached. Your limit will reset at 3pm (Europe/Berlin).", 1796810400000, "UTC")` -> `1796824800000`; `test_date_form`: `limit_until("You've hit your weekly limit · resets Dec 10, 3am", 1796810400000, "UTC")` -> `1796871600000`; `test_epoch_form`: `limit_until("Claude AI usage limit reached|1796826000", 1796810400000)` -> `1796826000000`; `test_no_reset_falls_back`: `limit_until("You've hit your limit", 1796810400000)` -> `1796814000000`; `test_none_text`: `limit_until(None, 1)` -> None; `test_mark_drops_expired`: `mark("a", 10); mark("b", 1796826000000)` then the file's accounts hold only b (time.time stays above 10 ms); `test_status_line_none`: `status_line(0)` with no file -> None.
**Notes:** stop phrase, matched case-insensitively at the start after leading non-word characters: `claude(?: ai)? usage limit reached`, `you(?:'|’)ve (?:hit|reached) your\b.{0,40}?\blimit\b`, `you have (?:hit|reached) your\b.{0,40}?\blimit\b`, `(?:[\w-]+ ){0,3}limit reached\b`. Reset: `\|(\d{10})\b` epoch seconds first, else `resets?` with an optional `at`, an optional `Mon D,` date (month names jan to dec, 3 letters or more), `H[:MM]`, an optional `am|pm`, and an optional `(Zone)`. Zone order: a valid ZoneInfo in the text, then `tz`, then the local zone. 12am is hour 0 and 12pm is hour 12. With no date, a candidate earlier than ref minus 60 s moves one day on; with a date, it moves one year on. File `history.home() / "usage-limits.json"`, lock file `usage-limits.json.lock`. `clock` formats `%b %d %H:%M` in `tz` or the local zone. status_line lists the active accounts sorted by name, joined `, `.

### P1 background commands of a pane · Complexity 2 · Est. context 26k
**Owns:** skills/subagent-driven-development/scripts/fleet_waits.py, tests/scripts/test_bg_commands_1704.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Consumes:** fleet_waits.bg_leaf(root: int, procs: list[tuple[int, int, int, str]]) -> str | None (existing)
**Produces:** `fleet_waits.bg_leaves(root: int, procs: list[tuple[int, int, int, str]]) -> list[str]` · `fleet_waits.bg_commands(pane_id: str) -> list[str]`
  e.g. `bg_leaves(100, [(101,100,900,"claude"),(102,101,600,"/bin/zsh -c eval 'council run --stage plan'"),(103,102,590,"python3 council.py"),(104,101,30,"/bin/zsh -c eval 'sl run_tests --full'"),(105,104,29,"python3 run_tests.py")])` -> `["council run --stage plan", "sl run_tests --full"]`
  e.g. `bg_leaves(100, [(101,100,900,"claude")])` -> `[]`
  e.g. `bg_commands("p1")` when `herdr pane process-info` fails -> `[]`
**Review Focus:** `test_nested_shell_listed_once`: a `-c` shell 106 under shell 102 is not listed apart from 102; `test_bg_leaf_unchanged`: `bg_leaf` returns `bg_leaves(...)[0]` or None for the e.g. inputs, and the existing tests/scripts/test_fleet_waits_bg_1366.py stays green.
**Test code:** the three e.g. lines (fake `hc.call` raising `hc.HerdrError`); `test_order_longest_first`: two shells of 10 s and 50 s -> the 50 s command first.
**Notes:** move bg_leaf's loop into bg_leaves: keep each `-c` shell below root whose subtree runs no `claude` and that sits below no other kept shell, sorted by (-seconds, pid), each turned into text as bg_leaf does today (EVAL text, else the longest-running leaf, cut to BG_MAX). bg_leaf becomes `(bg_leaves(root, procs) or [None])[0]`. bg_commands mirrors bg_command, with `[]` on the same exceptions.

### A1 stamp answer · Complexity 4 · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/backlog_brief.py, tests/scripts/test_backlog_answer_stamp_1701.py
**Also-touches:** skills/subagent-driven-development/scripts/backlog_run.py
**Components:** 2
**LOC owned:** 140
**Tests:** fast
**Model:** sonnet
**Consumes:** backlog_run.cmd_answer(a: argparse.Namespace) -> int (existing) · backlog_answer.answer_steps(obj: dict, answers: dict, questions: dict) -> tuple[dict, str] (existing)
**Produces:** `backlog_run.stamp_layer(question: dict[str, Any], answer: str, step: dict[str, Any] | None) -> str | None` · `backlog_run.STAMPED: str` · `backlog_brief` line `STAMP_OPTION`
  e.g. `stamp_layer({"question": "Evals red on ai-asks-once", "options": []}, "Main stamps the evals layer by ruling", None)` -> `"evals"`
  e.g. `stamp_layer({}, "Wait for the fix", {"runs": "main", "command": "python3 scripts/test_layers.py stamp headless --ruling 'x'"})` -> `"headless"`
  e.g. `stamp_layer({}, "Main stamps it by ruling", {"runs": "main", "command": "rm -rf /"})` -> `None`
**Review Focus:** `test_stamp_runs_in_worktree`: answering the e.g. 1 question by main runs argv `[sys.executable, "scripts/test_layers.py", "stamp", "evals", "--ruling", <text>, "--root", <worktree>]` with cwd the worktree, the lead message holds STAMPED's text, main_steps gets no stamp step; `test_stamp_failure_refuses`: the fake run exits 1 with stderr `boom` -> exit 2, stderr names `boom`, question.json stays, no answer-1.json, state needs_decision; `test_no_script_no_stamp`: a worktree without scripts/test_layers.py -> no run, the answer goes through as before; `test_user_answer_stamps_too`: by user also stamps, and the ruling text says Max.
**Test code:** the three e.g. lines; the four Review Focus tests (monkeypatch `subprocess.run` in backlog_run's namespace; copy `answer_file` and `test_answer_records_by` from tests/scripts/test_backlog_run_b90.py:69-90); `test_brief_has_stamp_option_line`: `bb.lead_brief({"id": "B1", "issues": [7]}, LCTX)` holds the STAMP_OPTION line right after the tests/scripts/test_backlog_brief_626.py RULE line, and that RULE line stays byte-identical.
**Notes:** in cmd_answer, after `_answers` succeeds and before `q.replace`, call stamp_layer for each answered question with its question dict and `steps.get(q)`. The ruling text is `"<main|Max>'s answer to <batch> question <n>: <label>"`, with Max when `by[q] == "user"`. On rc 0, drop `steps[q]` and append `STAMPED.format(layer=..., out=<last stdout line>)` to the lead message: "Main ran `python3 scripts/test_layers.py stamp {layer}` in your worktree ({out}); bump sees it. Edit no file the {layer} layer covers from now on, or ask again." Print `<batch> stamped <layer>: <out>` too. The STAMP_OPTION line goes right after the evals rule: "Give that stamp option `\"runs\": \"main\"` and `\"command\": \"python3 scripts/test_layers.py stamp evals --ruling '<why>'\"`: main's answer runs it in your worktree, so never ask whether it ran."

### L2 limit readers · Complexity 3 · Est. context 34k
**Owns:** skills/subagent-driven-development/scripts/fleet.py, skills/subagent-driven-development/scripts/backlog.py, skills/subagent-driven-development/scripts/backlog_state.py, tests/scripts/test_limited_accounts_1692.py
**Components:** 3
**LOC owned:** 90
**Tests:** fast
**Model:** sonnet
**Consumes:** usage_limits.active(now_ms: int | None = None) -> dict[str, int] (L1) · usage_limits.status_line(now_ms: int | None = None, tz: str | None = None) -> str | None (L1) · usage_limits.clock(ms: int, tz: str | None = None) -> str (L1) · fleet.choose_account(sd, model, env, avoid=None, lead=False, instances=None) -> tuple[str, str, str] (existing)
**Produces:** none (choose_account, `backlog status` and status_lines read the limit store)
**Review Focus:** `test_choose_account_skips_limited`: accounts c1 and c3, `usage_limits.mark("c3", now + 3600000)` -> choose_account picks c1 and stderr holds `accounts limited: c3 until`; `test_expired_limit_counts_again`: `mark("c3", now - 1000)` with only c3 listed -> c3 is picked and stderr holds no `accounts limited`; `test_all_limited_blocks`: every listed account limited -> the existing no-headroom BLOCKED exit 3
**Test code:** the three Review Focus tests (copy the choose_account fakes from an existing test that calls `fleet.choose_account` with fake `ac.read_usage`/`read_listing` and `worker_backend.live_by_account`; grep tests/scripts for `choose_account(`); `test_status_lines_show_paused_batch`: a running batch with `limited_until: 1796826000000, limited_account: "c3"` -> its row's next column is `paused: usage limit of c3 until ` + `usage_limits.clock(1796826000000)`; `test_status_lines_running_unpaused_unchanged`: a running batch with no `limited_until` keeps the `_lead_hint` text; `test_backlog_status_prints_limited_accounts`: `cmd_status` (with `refresh_open` and `machine_line` faked) prints `usage_limits.status_line()` after a mark, and no such line without one.
**Notes:** in choose_account put the limit filter right after the `signed_out_accounts` filter: `lim = usage_limits.active()`, drop entries whose `ac.entry_name(e)` is in lim, and print `usage_limits.status_line()` to stderr once when the filter dropped one. In status_lines (running branch) a batch with `limited_until` shows `paused: usage limit of <limited_account or "its account"> until <clock(limited_until)>` instead of `_lead_hint`. In cmd_status append the status_line after `owed_lines` when it is not None.

### P2 park capture · Complexity 4 · Est. context 38k
**Owns:** tests/scripts/test_backlog_park_bg_1704.py
**Also-touches:** skills/subagent-driven-development/scripts/backlog_run.py
**Components:** 2
**LOC owned:** 120
**Tests:** fast
**Model:** sonnet
**Consumes:** fleet_waits.bg_commands(pane_id: str) -> list[str] (P1) · backlog_run._park(p, sd, repo, b, reason, out) -> None (existing) · backlog_run._resume_state(batch, wt, branch) -> list[str] (existing)
**Produces:** `backlog_run._bg_at_park(sd: Path, lead: str) -> list[str]` · `backlog_run.BG_LINE: str` · `backlog_run._park(p: Path, sd: Path, repo: str, b: dict[str, Any], reason: str, out: list[str], capture: bool = True) -> None`
  e.g. `_bg_at_park(sd, "W1")` with fleet.json workers `{"W1": {"pane_id": "p1"}}` and `bg_commands("p1") -> ["council run --stage plan"]` -> `["council run --stage plan"]`
  e.g. `_bg_at_park(sd, "W1")` with workers `{"W1": {"pane_id": "p1", "machine": "mxn"}}` -> `[]`
  e.g. `BG_LINE.format(cmds="`council run --stage plan`")` -> "- Background commands running at the park (the park closed the lead's pane, which killed them; rerun each or check what it left before you plan): `council run --stage plan`"
**Review Focus:** `test_capture_before_stop`: the fake records call order; bg_commands runs before the `("stop", ...)` call of the same park; `test_pane_gone_park_records_nothing`: a `lead pane gone` park calls no bg_commands and leaves no `bg_at_park`; `test_capture_error_is_empty`: bg_commands raising OSError -> `[]` and the park still happens
**Test code:** the three e.g. lines; the three Review Focus tests; `test_park_records_bg_commands`: running(bk), workers `{"W1": {"pane_id": "p1"}}`, bg_commands faked to the e.g. list, stop record `{"t": 2000, "last": "Status: BLOCKED stuck"}`, `wait --timeout 0` -> `get(bk, "B1")["bg_at_park"] == ["council run --stage plan"]`; `test_park_without_bg_drops_key`: a batch with an old `bg_at_park` parks with bg_commands `[]` -> the key is gone; `test_self_parked_lead_recorded`: a parked batch whose agent still lives (the first loop of `_round`) records `bg_at_park` before its `_stop`; `test_resume_brief_lists_bg`: `_resume_state` of a batch with `bg_at_park` holds the BG_LINE line, and one without it holds no `Background commands` line (copy the worktree fixture of tests/scripts/test_backlog_run_resume_829.py).
**Notes:** `_bg_at_park` reads `fleet_state.load(sd)["workers"].get(lead)`; a record with `machine`, backend `t3` or no `pane_id` gives `[]`; any exception gives `[]`. In `_park`, call it before `bs.update` and set `x["bg_at_park"]` in `mark` when the list is non-empty, else pop it. Pass `capture=False` from the `lead pane gone` call (a new keyword `capture: bool = True` on `_park`). In the `_round` self-parked branch, capture and store the list with one `bs.update` before `_stop`. In `_resume_state`, append BG_LINE after the answers line, each command in backticks joined by `; ` and cut with `_clean`.

### L3 limit loop · Complexity 5 · Est. context 44k
**Owns:** skills/subagent-driven-development/scripts/backlog_run.py, tests/scripts/test_backlog_limit_pause_1692.py
**Components:** 2
**LOC owned:** 150
**Tests:** fast
**Model:** sonnet
**Consumes:** usage_limits.limit_until(text: str | None, ref_ms: int, tz: str | None = None) -> int | None (L1) · usage_limits.mark(account: str, until_ms: int) -> None (L1) · usage_limits.active(now_ms: int | None = None) -> dict[str, int] (L1) · usage_limits.clock(ms: int, tz: str | None = None) -> str (L1) · backlog_run._park(p: Path, sd: Path, repo: str, b: dict[str, Any], reason: str, out: list[str], capture: bool = True) -> None (P2)
**Produces:** `backlog_run.LIMIT_RESUME: str` · `backlog_run.RESUME_MS: int = 60000` · `backlog_run._limit_pause(p: Path, sd: Path, b: dict[str, Any], rec: dict[str, Any], until: int) -> list[str]` · `backlog_run._limit_wait(p: Path, sd: Path, data: dict[str, Any], b: dict[str, Any]) -> list[str]`
**Review Focus:** `test_quoted_limit_parks_by_status`: last `"Status: BLOCKED x\nYou've hit your limit, resets 2pm"` -> parked with the status reason, no pause; `test_new_limit_after_resume_pauses_again`: after a resume a second limit stop sets a new `limited_until`; `test_park_clears_limit_keys`: `_park` of a batch with `limited_until` and `limited_account` leaves neither key
**Test code:** the three Review Focus tests; `test_limit_stop_pauses_not_parks`: running(bk), workers `{"W1": {"account": "c3@mxn"}}`, stop `{"t": 2000, "last": "You've hit your 5-hour limit, resets 2:20pm"}`, `wait --timeout 0` -> output holds `B1 paused:`, state `running`, `limited_until == usage_limits.limit_until(<that text>, 2000)`, `limited_account == "c3"`, `"c3" in usage_limits.active(5000)`, no `("text", ...)` and no `("stop", ...)` call, `reprompted` not True; `test_paused_batch_waits_before_reset`: a second wait at the same now sends nothing and prints no B1 line; `test_resume_after_reset`: `br._now_ms` patched to `limited_until + RESUME_MS` -> one text send to W1 holding LIMIT_RESUME's opening words, `limited_until` and `limited_account` gone, `since` the new now, output holds `B1 resumed:`; `test_resume_send_fails_parks`: the fake send fails -> state `parked`, reason starts `usage limit reset: resume not delivered`; `test_unknown_account_still_pauses`: no worker record -> paused, no `limited_account`, `usage_limits.active(5000) == {}`, output says `account unknown`.
**Notes:** in `_round`'s running loop, first line per batch: `if b.get("limited_until"): out.extend(_limit_wait(p, sd, data, b)); continue`. After the `if b.get("merged")` block and before the transcript block: `until = usage_limits.limit_until(rec.get("last"), int(rec.get("t") or _now_ms()))`, and when not None: `out.extend(_limit_pause(p, sd, b, rec, until)); continue`. `_limit_pause` reads the account as `_bg_at_park` reads the pane (base before `@`), marks it when known, and sets `limited_until`, `limited_account` (when known), `since=_now_ms()`, `reprompted=False`. Then it returns `B paused: lead W hit the usage limit of account A; resumes after <clock(until)>`, with `account unknown` when no account is known. `_limit_wait` returns `[]` while `_now_ms() < limited_until + RESUME_MS`; else pops both keys, sets `since`, `idle_at=0`, sends LIMIT_RESUME ("superlite: the usage limit that stopped your last turn has reset. Go on with the batch from where you stopped; end your turn only with a Status line.") and returns `B resumed: usage limit of A reset at <clock>`; a failed send parks with reason `usage limit reset: resume not delivered`. `_park`'s `mark` also pops `limited_until` and `limited_account`.

## Package: docs

App type: docs. Categories: none (prose).
**Probe entry:** none (docs only)

### D1 docs · Complexity 2 · Est. context 30k
**Owns:** docs/tools.md, skills/subagent-driven-development/backlog-main.md, skills/subagent-driven-development/backlog.md
**Components:** 1
**LOC owned:** 30
**Tests:** fast cmd=grep -q 'usage-limits.json' docs/tools.md && grep -q 'paused' skills/subagent-driven-development/backlog-main.md && grep -q 'test_layers.py stamp' skills/subagent-driven-development/backlog-main.md && grep -q 'Background commands running at the park' skills/subagent-driven-development/backlog.md
**Model:** sonnet
**Consumes:** none (documents L2, L3, A1 and P2 as built; read their code)
**Produces:** none (docs)
**Review Focus:** `doc_pins_green`: `sl run_tests --fast` over every tests/scripts file that reads one of the three docs (grep the test files for their names) passes, with fixtures under tests/scripts/fixtures/rules_684/ updated only for a sentence this task changes on purpose
**Test code:** the cmd= check above; the pinned doc tests named in Review Focus.
**Notes:** add sentences; rewrite none. docs/tools.md `backlog_run` row: a usage-limit stop pauses the batch (`B paused:`, `B resumed:`), the store `~/.superlite/usage-limits.json`, the answer stamp and `bg_at_park`; the `fleet` row: choose_account skips limited accounts. backlog-main.md: a paused batch needs nothing from main, `backlog status` shows `paused: ...` and `accounts limited: ...`; picking a stamp-by-ruling option runs `python3 scripts/test_layers.py stamp <layer>` in the batch worktree (a failed stamp refuses the answer). backlog.md `## Lead`: give the stamp option `runs`/`command`; the resume brief's `Background commands running at the park` line. docs/fleet.md is held by B525: leave it alone.

## Review Focus

Package backlog loop and accounts: protocol (limit texts: the forms in L1, a quoting report; answer options with and without a command), state (`limited_until` keys in pause, resume and park; `bg_at_park` set and cleared), file (usage-limits.json lock, corrupt file), encoding (12am and 12pm, zone names, a date form). Package docs: none.

## Running-app checks

None (no UI, widget or browser target).

## Self-review

Every requirement row maps to a task; no placeholders; Consumes match Produces (`_park` gains `capture` in P2, used by L3); A1, P2 and L3 share backlog_run.py and run in that order (A1 -> P2 -> L3); docs wait for the code.
