# B397: fleet send delivery, placement after vanished panes, parked batches, timeout and report parsing (#1292, #1293, #1296, #1305, #1313, #1314)

**Goal:** a timed-out `fleet send` says whether the prompt landed and a repeat of the same label is refused (#1293); a remote machine whose worker panes vanish is skipped by placement (#1292); `backlog run`/`wait` name each parked batch and the way back (#1313); `fleet wait --timeout 1800` is refused instead of meaning 1.8 s (#1314); prose under `Tests/` needs no red run (#1296); `none.` is zero concerns (#1305).
**Architecture:** send guard and delivery check in `fleet_io.py`; `fleet_placement.skip_gone` called from `backlog_run._gone` and `fleet_io._Run.step`; parked lines and the IDLE text in `backlog_run.py`; none-word helper in `fleet_report.py`; doc lines in both fleet docs.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** GitHub issues #1292, #1293, #1296, #1305, #1313, #1314 (bodies quoted in the Design rulings below).
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/fleet_io.py, fleet_placement.py, backlog_run.py, fleet_report.py (all under skills/subagent-driven-development/scripts/), skills/subagent-driven-development/fleet.md, docs/fleet.md (append-only: add lines, never reorder, rewrite or delete existing ones), the tests each task owns, this plan. Never edit fleet.py, fleet_state.py, fleet_remote_worker.py, testcmd.py, backlog_state.py, backlog.py or any other file (other batches own several of them).
- Every code line in `skills/subagent-driven-development/scripts/*.py` carries the trailing `# O(...)` complexity comment the existing lines carry; stdlib only; module-level imports follow the file's existing pattern (lazy imports where the file already imports lazily).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b397-fleet-wait-send-and-parking/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Research answers: `.superlite/research/R1.md` .. `R4.md` (lead's reading of the code).

Ruling: #1314 (Max's decision: refuse and name both forms): `parse_timeout` raises ValueError for a bare value from 1000 to 59999; the text names the seconds form and the ms form; `fleet wait` prints `error: <that text>` (exit 2), `fleet send --wait` already prints `error: {e}` (exit 2). A bare 1..999 stays seconds with its note; 0 and 60000 and above stay ms.
Ruling: #1296: `red_gap` counts an owned path as a test file only when `testcmd.is_test_path` is true, `testcmd.is_non_test` is false and no parent folder is a data folder (`testcmd.DATA_DIRS`), the filter `verify_paths` uses; testcmd.py is not edited (lead's ruling).
Ruling: #1305: one `_none(s)` helper (markup stripped, trailing `.;:!` stripped, lowercased, in NONE_WORDS) filters the labelled concerns, the labelled files and the json `concerns` list; a json list that filters to empty is zero concerns, never a fallback to the labelled lines (lead's ruling).
Ruling: #1293: a send by label (`--brief`, task ids) first runs `claim_send`, which refuses (exit 2) when the worker already holds that label as `pending` or busy on it, with no stop record newer than that send (a `bg` stop does not count); else it records `pending` before the prompt. A Herdr timeout is judged by `delivery`: `queued` (a newer stop record or the agent reading `working`, both only on a worker that was not busy before; on a worker busy before the send a newer stop record may end the earlier turn, so it gives `delivery unknown`, amended after FR1's F-T1-1) counts as sent, `not delivered` (idle or done on two reads DELIVERY_MS apart and the message start not on screen) clears `pending` and fails as today, anything else is `delivery unknown`, which fails and keeps `pending` so a resend stays refused until a stop record or `fleet stop`. `send --text` is never refused (backlog_run texts busy leads) but prints the delivery line. The slow-reply resend of B87 now runs only on `not delivered` (lead's ruling).
Ruling: #1292: `fleet_placement.skip_gone` skips the machine for the skip window (10 min) and returns one `placement:` line; `backlog_run._gone` calls it once per machine for remote workers in its `due` list (once per loss: `gone_workers`), and `fleet wait` calls it once per worker per call when a remote worker's name stays missing from its reachable machine's listing for VANISH_MS (30 s, as backlog's GONE_MS); an unreachable machine never counts; `fleet wait` still does not end such a worker (lead's ruling).
Ruling: #1313: parked lines read `<B> is parked: <reason>; sl backlog start <B> resumes it` (`is parked`, so golden_seal, `urgent` and `machine_park_line`, which match `^B\d+ parked:`, never read them as a fresh park); they follow every `no running batch` line and, at other ends whose `run_end` printed lines, name only parked batches no `<B> parked:` round line in the same output named; the IDLE re-prompt names the finish steps (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  S["fleet send / spawn --brief"] --> C["claim_send: refuse same label (exit 2) or record pending"]
  C --> P["_prompt"]
  P -- "Herdr timeout" --> D["delivery: queued / not delivered / unknown"]
  W["fleet wait step"] -- "remote name missing 30 s" --> K["fleet_placement.skip_gone"]
  G["backlog_run._gone"] -- "remote due" --> K
  N["backlog run / wait end"] --> L["parked_lines"]
```

## File structure

- skills/subagent-driven-development/scripts/fleet_io.py: claim_send, delivery, the send paths (T1); parse_timeout, red_gap, wait step skip (T4).
- skills/subagent-driven-development/scripts/fleet_report.py: `_none` (T2).
- skills/subagent-driven-development/scripts/fleet_placement.py: skip_gone (T3).
- skills/subagent-driven-development/scripts/backlog_run.py: parked_lines, IDLE text, `_gone` skip (T3).
- skills/subagent-driven-development/fleet.md, docs/fleet.md: doc lines (T5).

## Task graph

```mermaid
flowchart LR
  T1[send guard and delivery]
  T2[none words]
  T3[parked lines and gone skip]
  T4[timeout red gap wait skip]
  T5[fleet docs]
  %% taskgraph
  T1 -->|hard| T4
  T3 -->|hard| T4
  T4 -->|hard| T5
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 send guard and delivery :t1, 0, 292s
  T4 timeout red gap wait skip :t4, 292, 306s
  T5 fleet docs :t5, 598, 179s
  section lane 2
  T3 parked lines and gone skip :t3, 0, 275s
  section lane 3
  T2 none words :t2, 0, 187s
```

critical path: T1 → T4 → T5 (13.0 min) · peak width 3 · predicted build 13.0 min · predicted total ≈ 21.5 min

## fleet_io send (#1293)

**Probe entry:** `fleet_io.send_brief(sd, "W1", brief, "B")` with the `world` fixture of tests/scripts/test_fleet_io.py and a FakeHerdr whose prompt raises `hc.HerdrError("timeout", "herdr agent prompt timed out")`.

### T1 send guard and delivery · Complexity 6 · Est. context 60k
**Owns:** skills/subagent-driven-development/scripts/fleet_io.py, tests/scripts/test_fleet_send_delivery_1293.py, tests/scripts/test_fleet_io_ask_470.py
**Components:** 2
**LOC owned:** 260
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 5 min (2 components, about 260 LOC, fast tests)
**Consumes:** none
**Produces:** fleet_io.claim_send(sd, wid, label, t) -> str | None · fleet_io.delivery(sd, wid, name, msg, sent, was_busy=False) -> str · fleet_io.DELIVERY_MS: int
  e.g. claim_send(sd, "W1", "B", 5000) on a ready W1 -> None and W1's record gains `"pending": {"label": "B", "t": 5000}`; again at 6000 -> "W1 already has B queued or running (sent 1 s ago, no report yet): sl fleet wait W1 takes its report, sl fleet stop W1 ends it"
  e.g. delivery(...) with agent_state "working" on a ready worker -> "queued"; "idle" twice and the message start not on screen -> "not delivered"; "blocked" -> "unknown"
**Review Focus:** state: `pending` is set and checked under one `fs.locked(sd)`; `_busy` clears it; `not delivered` clears it; `unknown` keeps it; error-path: only timed-out HerdrErrors are judged (code `timeout`, or `timed out` in the message), `agent_not_found`, `brief_not_taken`, `account_signed_out` and others propagate unjudged and clear `pending`; regression: a ready worker's first send and a different label to a busy worker go through as today; send_text is never refused.
**Test code (tests):** tests/scripts/test_fleet_send_delivery_1293.py, built on `world` and FakeHerdr of tests/scripts/test_fleet_io.py (read :13-51 and tests/scripts/test_fleet_io_brief_stall.py first); `monkeypatch.setattr(io, "DELIVERY_MS", 0)` in every test.
- `test_claim_records_pending_then_refuses_same_label`: the first e.g. above, exactly.
- `test_queued_timeout_counts_as_sent`: prompt raises timeout once, agent_state "working": `send_brief` returns "B", prompt called once, record state busy with task "B" and no `pending`; stderr holds `W1 B queued (Herdr: herdr agent prompt timed out); not resent`.
- `test_not_delivered_timeout_fails_and_clears`: agent_state "idle", screen "" -> HerdrError raised; stderr holds `W1 B not delivered (Herdr: herdr agent prompt timed out)`; record state ready, no `pending`; a second `send_brief(..., "B")` with a working prompt succeeds.
- `test_unknown_timeout_keeps_pending_and_refuses`: agent_state "blocked" -> raises; stderr holds `W1 B delivery unknown (Herdr: herdr agent prompt timed out); a resend of B is refused until W1 reports or sl fleet stop W1`; `io.main(["send", "W1", "--brief", str(brief), "--label", "B", "--plan", str(sd)])` returns 2 with stderr starting `error: W1 already has B queued or running`; prompt not called again.
- `test_busy_same_label_refused_until_stop`: after a successful send of "B", a second send of "B" exits 2; after appending a stop record `{"ev": "stop", "t": <sent + 1>, "agent_id": "W1", ...}` to the run's metrics.jsonl it goes through; with `"bg": true` on that record it is still refused.
- `test_other_label_and_tasks`: busy on "B", a send labelled "C" goes through; `io.send(sd, plan, "W1", ["T3"], ...)` twice without a stop -> the second raises HerdrError code `send_pending`.
- `test_slow_reply_not_resent_unless_not_delivered`: prompt raises `hc.HerdrError("x", io.SLOW_MSG)` once: agent_state "working" -> 1 prompt call; "idle" with empty screen -> 2 calls (B87's resend); "blocked" -> 1 call and raises.
- `test_send_text_never_refused`: two `send_text` to a busy worker both prompt; a timeout with agent_state "working" on a worker that was busy prints `delivery unknown` and raises.
- `test_other_errors_unjudged`: prompt raises `hc.HerdrError("agent_not_found", "gone")` -> no `agent_state` call, no delivery line, `pending` cleared.
- In tests/scripts/test_fleet_io_ask_470.py:141-144 (two sends labelled `packet` to W2 with no stop): append a stop record for W2 between the two sends, so the test keeps its meaning.
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_fleet_send_delivery_1293.py --task T1`), 3 implement as Notes say, 4 run: PASS, then also run tests/scripts/test_fleet_io.py test_fleet_io_b87.py test_fleet_io_brief_stall.py test_fleet_send_kinds.py test_fleet_brief_taken_909.py test_fleet_remote_brief_taken_971.py test_fleet_remote_prompt_931.py test_fleet_remote_worker.py test_fleet_dead_send_579.py test_fleet_io_ask_470.py test_lead_phase_texts_732.py test_fleet_resume_808.py.
**Notes:**
- `DELIVERY_MS = 3000` beside SETTLE_MS. `_timed_out(e)`: code `timeout` or `timed out` in the message (covers SLOW_MSG and `timed out waiting for agent status`).
- `delivery`: `latest_stop(sd, wid, sent)` not None -> "queued"; read `hc.agent_state(name)` (HerdrError -> None); "working" and not was_busy -> "queued"; `sleep(DELIVERY_MS / 1000)`, read again, same rule; both reads in ("idle", "done") and the first 40 characters of `" ".join(msg.split())` not in the whitespace-collapsed `hc.read_screen` text (check its signature in herdr_client.py; a read failure -> "unknown") -> "not delivered"; else "unknown".
- `claim_send` under `fs.locked(sd)`: refuse when (`pending.label == label`, t0 = pending.t) or (`state == "busy" and task == label`, t0 = sent) and the newest stop since t0 (`latest_stop(sd, wid, t0)`) is None or has `bg` true; the refusal text as the e.g.; else set `pending` and save.
- `send_brief` and `send`: label first (`label or Path(brief).stem`; `",".join(tasks)`), then `claim_send` before the remote branch; a refusal raises `hc.HerdrError("send_pending", text)`, and `main`'s send maps that code to `error: <text>` on stderr, exit 2. Wrap the prompt (and the remote module call) so a timed-out error is judged once, the line printed to stderr, `queued` continues as sent; on any failure clear `pending` unless the word is "unknown"; after a remote success clear `pending` too. A remote timeout is "unknown" without a second judgement (the remote module already resent when idle).
- `_prompt(name, msg, judge=None)`: STALLED resends once as today; SLOW_MSG calls `judge()` (None: today's working check) and resends only on "not delivered", returns on "queued", raises with `e.delivery` set otherwise; callers skip a second judgement when `e.delivery` is set. `_busy` pops `pending`.
- `send_text` judges with `was_busy=(record state == "busy")` and never calls `claim_send`.

## fleet_report (#1305)

**Probe entry:** `fleet_report.parse(text)` on a reply holding `Concerns: none.`.

### T2 none words · Complexity 2 · Est. context 25k
**Owns:** skills/subagent-driven-development/scripts/fleet_report.py, tests/scripts/test_fleet_report_none_1305.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Est. time:** 1.5 min (1 component, about 60 LOC, fast tests)
**Consumes:** none
**Produces:** fleet_report._none(s: str) -> bool
  e.g. _none("None.") -> True; _none("(none).") -> True; _none("none - see T3") -> False
**Review Focus:** regression: a real concern next to a none word survives; a json block without `concerns` still falls back to the labelled lines.
**Test code (tests):** tests/scripts/test_fleet_report_none_1305.py
- `test_none_helper[...]`: True for "none", "none.", "None.", "(none).", "n/a.", "-", "None;", "**none.**", "`none`"; False for "none - see T3", "nonexistent file", "".
- `test_labelled_concerns_none_is_zero[...]`: for each True word W above, `fleet_report.parse(f"Status: DONE\nConcerns: {W}\n")["concerns"] == []`.
- `test_json_concerns_filtered`: a reply ending in a json block `{"status": "DONE", "files": [], "tests": "", "summary": "s", "findings": [], "concerns": ["none."]}` -> concerns `[]` (even with a `Concerns: real` labelled line above the block); `["None.", "real one"]` -> `["real one"]`.
- `test_labelled_files_none`: `Files changed: none.` -> files `[]`.
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_fleet_report_none_1305.py --task T2`), 3 implement, 4 run: PASS, then also tests/scripts/test_fleet_report*.py.
**Notes:** `_none(s)`: `s.replace("**", "").replace("`", "").strip().rstrip(".;:!").strip().lower() in NONE_WORDS` (an empty result is False). Use it in `_labelled` for files (`entry.lower() not in NONE_WORDS`) and concerns (`part.lower() not in NONE_WORDS`). In `_from_json`, when `concerns` is a non-empty list of str, keep `[c for c in concerns if not _none(c)]`; otherwise fall back to `_labelled(text)["concerns"]` as today.

## backlog_run and placement (#1313, #1292)

**Probe entry:** `backlog_run.cmd_wait` with the `bk` fixture of tests/scripts/test_backlog_run.py and one parked batch.

### T3 parked lines and gone skip · Complexity 4 · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/backlog_run.py, skills/subagent-driven-development/scripts/fleet_placement.py, tests/scripts/test_backlog_parked_1313.py, tests/scripts/test_backlog_gone_skip_1292.py, tests/scripts/test_backlog_run.py
**Components:** 2
**LOC owned:** 200
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 4 min (2 components, about 200 LOC, fast tests)
**Consumes:** none
**Produces:** fleet_placement.skip_gone(sd, label, wids, now=None, minutes=10.0) -> str · backlog_run.parked_lines(p, skip=()) -> list[str]
  e.g. skip_gone(sd, "m1", ["W3", "W4"], now=1.0) -> "placement: m1 skipped for 10 min: panes of W3 W4 vanished before their reports" and `<sd>/room-skip.json` holds `{"m1": {"until": 601.0, "why": "panes of W3 W4 vanished"}}`
  e.g. parked_lines(p) with B65 parked, reason "idle 12 min after an idle re-prompt" -> ["B65 is parked: idle 12 min after an idle re-prompt; sl backlog start B65 resumes it"]
**Review Focus:** regression: `_gone` writes no skip for a local worker or an unreachable machine; a reason that already holds `sl backlog start B65` gets no second suffix; error-path: a failing `skip_gone` never breaks `_gone` (try/except, as fleet.py's `_unavailable`).
**Test code (tests):** reuse the `bk`, `fleet_of`, `running` fixtures of tests/scripts/test_backlog_run.py and REMOTE, `fake_listing`, `later` of tests/scripts/test_backlog_gone_996.py.
- tests/scripts/test_backlog_parked_1313.py: `test_parked_lines` (the e.g.; a multi-line reason is flattened; a 300-character reason is cut by `_cut`; a reason holding `sl backlog start B65 resumes it` ends without a second suffix; batches in stored order; `skip=("B65",)` drops it); `test_wait_no_running_names_parked` (`backlog wait` with only B65 parked and no lead: stdout lines are `no running batch`, then B65's parked line); `test_run_no_running_names_parked` (same for `backlog run`); `test_idle_text_names_finish` (`backlog_run.IDLE.format(minutes=12, bid="B7")` holds `12 min`, `Status:`, `sl finish --plan .superlite` and `sl backlog ship B7 lock`).
- tests/scripts/test_backlog_gone_skip_1292.py: `test_skip_gone_writes_and_returns` (the e.g.); `test_remote_gone_skips_machine_once` (copy test_backlog_gone_996's remote-missing case: after the second wait `<wt>/.superlite/room-skip.json` has `m1` with why `panes of W2 vanished` and the wait output holds the `placement: m1 skipped` line; a third wait adds no second line); `test_local_gone_and_unreachable_write_no_skip`.
- tests/scripts/test_backlog_run.py:163: the exact `no running batch\n` output there now has B1's parked line after it; update the expected text, nothing else.
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_backlog_parked_1313.py tests/scripts/test_backlog_gone_skip_1292.py --task T3`), 3 implement, 4 run: PASS, then also tests/scripts/test_backlog_run*.py test_backlog_gone_996.py test_backlog_wait_idle_769.py test_fleet_placement*.py test_golden_seal*.py.
**Notes:**
- `skip_gone`: `why = "panes of " + " ".join(wids) + " vanished"`, `skip(sd, label, why, minutes=minutes, now=now)`, return the line with `int(minutes)`.
- `_gone`: after `due` is final and before the notice, group the `due` workers whose record has `machine` by machine; per machine `try: lines.append(fleet_placement.skip_gone(lsd, machine, wids)) except Exception: pass`; return them after the existing `worker panes gone` line.
- `parked_lines(p, skip=())`: per batch of `bs.load(p)["batches"]` with state `parked` and id not in skip: `r = _cut(_flat(b.get("reason") or "-"), bid)`; suffix `; sl backlog start {bid} resumes it` unless `f"sl backlog start {bid}"` is in r.
- Sites: `_no_running` and both `no running batch` prints in `cmd_wait` print `no running batch`, then `parked_lines(p)`, then `extra`, then `run_end`. Where `run_end` is printed after round lines (cmd_wait's urgent and window ends, cmd_run's ends), append `parked_lines(p, skip=<ids of lines matching ^(B\d+) parked:>)` only when `run_end` returned lines.
- IDLE: append one sentence: `If every task is committed and your full suite is green, nothing is left to build: go on to the finish your brief names (the final review, sl finish --plan .superlite, the full run its stamp: line names, then sl backlog ship {bid} lock, bump and merge).`; the format call passes `bid=bid`.

## fleet_io wait, timeout and red gap (#1314, #1296, #1292)

**Probe entry:** `fleet_io.parse_timeout("1800")` and `fleet_io.main(["wait", "--timeout", "1800", "--plan", str(sd)])`.

### T4 timeout red gap wait skip · Complexity 4 · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/fleet_io.py, tests/scripts/test_fleet_timeout_1314.py, tests/scripts/test_red_gap_prose_1296.py, tests/scripts/test_fleet_wait_vanished_1292.py, tests/scripts/test_fleet_wait_once_578.py
**Components:** 3
**LOC owned:** 170
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 4 min (3 components, about 170 LOC, fast tests)
**Consumes:** fleet_placement.skip_gone(sd, label, wids, now=None, minutes=10.0) -> str (T3)
**Produces:** fleet_io.VANISH_MS: int
**Review Focus:** numeric: 999 is 999 s, 1000 and 59999 refused, 60000 is 60000 ms, `1800s` and `1800ms` accepted; state: the wait skip fires once per worker per call and resets when the name is listed again; regression: an unreachable machine (listing None) never counts.
**Test code (tests):**
- tests/scripts/test_fleet_timeout_1314.py: `test_bare_ambiguous_refused[1000|1800|59999]`: `parse_timeout(v)` raises ValueError whose text is `--timeout {v} is ambiguous (a bare 1000 to 59999 is refused): write {v}s for {v} seconds or {v*1000} for the same in ms (#1314)`; `test_edges` ("999" -> 999000, "60000" -> 60000, "0" -> 0, "1800s" -> 1800000, "1800ms" -> 1800, "30m" -> 1800000); `test_wait_cli_refuses` (`io.main(["wait", "--timeout", "1800", "--plan", str(sd)])` returns 2, stderr is `error: ` plus that text and a newline, before any herdr call).
- tests/scripts/test_fleet_wait_once_578.py:26: drop `("1000", 1000)` from the accepted list and add "1000" and "59999" to the ValueError list.
- tests/scripts/test_red_gap_prose_1296.py (copy the setup of tests/scripts/test_fleet_io_reds_736.py:35-54): red `none - no test`; owns `["docs/x.md", "Tests/T/docs.md", "Tests/T/Fixtures/README.md", "Tests/T/Fixtures/a.swift"]` -> `red_gap` is None; adding `Tests/T/FooTests.swift` -> the message names `Tests/T/FooTests.swift` and none of the others.
- tests/scripts/test_fleet_wait_vanished_1292.py (the `world` fixture; a busy record with `machine: "m1"`, `state_dir: <sd>/remote/W1`; monkeypatch `io._remote` to a namespace whose `states(sd)` returns `{}` (reachable, name missing) or `{name: None}` (unreachable); a clock list; monkeypatch `fleet_placement.skip_gone` to record calls): `test_missing_30s_skips_once` (polls at 0, 29999 ms: no call; 30000: one call `(run folder, "m1", ["W1"])` and stderr holds its returned line; 60000: no second call); `test_listed_again_resets`; `test_unreachable_never_skips`; `test_local_worker_never_skips`.
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_fleet_timeout_1314.py tests/scripts/test_red_gap_prose_1296.py tests/scripts/test_fleet_wait_vanished_1292.py --task T4`), 3 implement, 4 run: PASS, then also tests/scripts/test_fleet_wait*.py test_fleet_io_reds_736.py test_review_brief_606.py test_fleet_dead_send_579.py test_fleet_io.py.
**Notes:**
- `parse_timeout`: after the unit math, a bare n with `1000 <= n < 60000` raises the ValueError above; the docstring names the rule and #1314. In `main`'s wait branch print `f"error: {e}"` instead of the fixed text (the `no time` text keeps its `--timeout V is no time` start).
- `red_gap`: `tests = [o for o in owns if _test_file(str(o))]`, `_test_file(o)`: `testcmd.is_test_path(o) and not testcmd.is_non_test(o) and not any(d in testcmd.DATA_DIRS for d in o.replace("\\", "/").lower().split("/")[:-1])`.
- `VANISH_MS = 30000`. In `_Run.__init__`: `self.vanished = {}` (wid -> ms first missing) and `self.vanish_told = set()`. In `step`'s branch with no stop record: for a record with `machine` whose name is not a key of `states` (a key with None is an unreachable machine: skip), `first = vanished.setdefault(wid, now)`; at `now - first >= VANISH_MS` and wid not told: `line = fleet_placement.skip_gone(run_of(w) or sd, w["machine"], [wid])` inside try/except Exception, print it to stderr, add wid to told. A name listed again pops `vanished[wid]`. Import fleet_placement lazily inside that branch. The wait's own lines and exit codes stay as they are.

## Docs

**Probe entry:** none (docs only).

### T5 fleet docs · Complexity 1 · Est. context 20k
**Owns:** skills/subagent-driven-development/fleet.md, docs/fleet.md
**Components:** 1
**LOC owned:** 8
**Tests:** fast cmd=grep -q "#1314" skills/subagent-driven-development/fleet.md && grep -q "#1293" docs/fleet.md && grep -q "#1292" docs/fleet.md
**Model:** haiku
**Kind:** mechanical
**Est. time:** 1.5 min (1 component, about 8 LOC, fast tests)
**Consumes:** none
**Produces:** none
**Review Focus:** regression: tests/scripts/test_fleet_docs_578_579.py keeps its pinned fleet.md text (`a bare number under 1000 is read as seconds; ` and `540s` and `9m` work too`); docs/fleet.md loses and changes no existing line.
**Test code (tests):** the `cmd=` check; then run tests/scripts/test_fleet_docs_578_579.py and tests/scripts/test_docs*.py.
**Steps:** 1 run the cmd check: FAIL, 2 edit, 3 run: PASS, 4 run the docs tests.
**Notes:**
- skills/subagent-driven-development/fleet.md line 38: right after the text `` `540s` and `9m` work too).`` insert ` A bare number from 1000 to 59999 is refused (exit 2) with both forms named, such as \`1800s\` and \`1800000\` (#1314).`
- docs/fleet.md: insert three lines right after line 76 (the `fleet wait [--timeout 540000]` bullet), each a new bullet:
  - `- A bare \`--timeout\` from 1000 to 59999 is refused (exit 2): \`error: --timeout 1800 is ambiguous (a bare 1000 to 59999 is refused): write 1800s for 1800 seconds or 1800000 for the same in ms (#1314)\`; \`1800ms\` still means 1.8 s.`
  - `- A send by label (\`--brief\`, task ids) is refused (exit 2, \`error: Wn already has L queued or running ...\`) while the worker holds that label with no stop record newer than its send; a Herdr timeout on a send prints \`Wn L queued (Herdr: ...); not resent\` (counted as sent), \`Wn L not delivered (Herdr: ...)\` (a resend is safe) or \`Wn L delivery unknown (Herdr: ...)\` (the label stays refused until a stop record or \`fleet stop Wn\`); \`send --text\` is never refused (#1293).`
  - `- A remote worker whose name stays missing from its reachable machine's listing for 30 s (\`fleet wait\`), or whose pane \`backlog wait\` finds gone, skips that machine for placement for 10 min with one \`placement: <machine> skipped for 10 min: panes of Wn vanished before their reports\` line (#1292).`

## Review Focus

- fleet_io (library): categories state, error-path, numeric, regression. Cases: T1's and T4's Review Focus; a send refused by `claim_send` never prompts and never changes the record.
- fleet_report (library): regression. Cases: T2's.
- backlog_run (CLI): regression, error-path. Cases: T3's; `golden_seal` still reads the round's `B1 parked:` line, not a parked line.

## Self-review

Coverage: #1293 T1; #1305 T2; #1313 and #1292's backlog side T3; #1314, #1296 and #1292's wait side T4; docs T5. Edges exist only because T1/T4 share fleet_io.py (hard), T4's tests call T3's skip_gone, and T5 describes T1, T3 and T4. No placeholders.
