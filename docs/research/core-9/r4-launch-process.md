# R4: launch, end and process facts for CORE-9

Paths are relative to the repository root. `S` = `skills/subagent-driven-development/scripts`.

## Conclusions

- Superlite never measures CPU time or peak memory of a model session. A search for `rusage|maxrss|psutil|getloadavg|process_time|os.times|ru_utime|/usr/bin/time` over `skills/`, `hooks/`, `bench/*.py`, `tests/e2e/`, `scripts/` and `docs/*.md` found nothing. `rusage` appears only in tests (`tests/scripts/test_block_unsafe_kill.py:50`).
- The one memory reader is the machine gate (`S/machine_load.py:33-47`, `ps` rss, one snapshot before a start). Its docstring says "No CPU or load-average check" (`machine_load.py:8`).
- Fleet workers are not children of a superlite script. Herdr starts them (`S/herdr_client.py:168`, `herdr agent start ... -- argv`), T3 starts T3 threads (`S/t3_client.py:67`), and remote ones start on another host. Superlite stores no pid for them (search `"pid"` in the fleet, herdr, t3 and worker_backend scripts: only `fleet wait --pid` hits).
- The processes superlite does start itself are test runs (`S/_pyrun.py:313`), the e2e `claude -p` (`tests/e2e/harness.py:77`), bench arms (`bench/harness.py:241`, `bench/mechanical_ab.py:284`) and layer shells. Only those can report rusage on exit.
- Existing per-worker data: `agent_stop` telemetry with `duration_s`, tokens, cost, `tool_calls` count, status, session id. It holds no tool inputs, no waiting-versus-working split and no parent link.
- `claude -p` stream output already gives `duration_ms`-class fields (`duration_api_ms`, `num_turns`, `modelUsage`, `total_cost_usd`): `bench/harness.py:1250-1266`, `bench/mechanical_ab.py:299-312`.
- No detector for a repeated identical tool call exists (search `repeat|identical call|same call` in hooks, `guard*.py`, `metrics.py`, `docs/hooks.md`: only unrelated hits).

## 1. Launch points

| Start | Where | Held by superlite |
|---|---|---|
| Interactive session | `SessionStart` hook `hooks/session-start:35-49` | session id; `<sid>.start` epoch file; no pid. `CLAUDE_PID` read at `session-start:55` for /clear only |
| In-process subagent | `PostToolUse` matcher Agent `hooks/hooks.json:89-99`, `hooks/capture-agent-launch:45` | `agent_id` in `.superlite/metrics.jsonl`; transcript path arrives at stop (`capture-agent-stop:36`) |
| Headless `claude -p` (tests) | `tests/e2e/harness.py:65-79`, `subprocess.run`, timeout 300 | child process; captures stream-json |
| Headless `claude -p` (bench) | `bench/harness.py:239-241` (`subprocess.run`, no timeout), `bench/mechanical_ab.py:284-295` (`Popen`, `proc.pid` stored, `timeout`, kill tree) | child; output in `.jsonl` per run |
| Fleet worker pane | `S/fleet.py:834` `_spawn`; `open_pane` `fleet.py:616`; start `fleet.py:877` | worker id `Wn`, pane id, agent name; Claude session id stored after start (`_store_session` `fleet.py:152`, call `fleet.py:929`); `launch` record (argv, env, cwd) `fleet.py:826` |
| T3 thread | `S/t3_spawn.py:57`, `t3_client.thread_start` `t3_spawn.py:80` | thread id, nonce, instance (`t3_spawn.py:76`); launch line `t3:<thread>` (`t3_spawn.py:102`) |
| Remote worker | `fleet.py` `open_pane(... machine=)`; host calls `S/fleet_remote.py:60`; docs/fleet.md:220-251 | worker id, machine label; stop records and transcripts mirrored to `<run>/.superlite/remote/<wid>/` (docs/fleet.md:243) |
| Lead | `S/fleet_lead.py:160` `_spawn_lead`, pane `fleet_lead.py:192` | worker id, `lead_sd` (own run folder) |
| Layer (test layer) | `S/fleet_layer.py:71`; shell writes pid and exit files (`fleet_layer.py:95`) | pid file, log, exit code file: the only worker with an exit code |

Every fleet start also appends an `ev:launch` line to `metrics.jsonl` (`fleet.py:475-478`, called `fleet.py:931`).

## 2. End points

- Fleet worker: the `Stop` and `StopFailure` hooks run `hooks/capture-worker-stop` (`hooks/hooks.json:134-164`). It appends `{"ev":"stop","t":ms,"agent_id":Wn,"transcript","last","bg"}` to `metrics.jsonl` (`capture-worker-stop:67`) and marks the pane `reported` (`:70`). `fleet wait` then collects it (`S/fleet_io.py`, report `.md`/`.json` in `<sd>/fleet/reports/`, docs/fleet.md:84) and writes `agent_stop` telemetry (`fleet_io.py:1221-1237`).
- In-process subagent: `SubagentStop` hook, `capture-agent-stop:45` writes the stop line, `:50-52` runs `sl telemetry agent-stop`.
- Dead worker: `fleet wait` prints `DEAD` (`fleet_io.py:1576`); `mark_dead` writes `agent_stop` status `DEAD` (`fleet.py:1617-1629`).
- Stopped by superlite: `_tel_worker_stop` writes `STOPPED` (`fleet.py:1605-1612`).
- Session: `hooks/session-end:32` writes `session_end` with `duration_s`.
- Layer: exit code file (`fleet_layer.py:95`). Remote or T3 worker: same stop records through the hook inside the Claude process (T3 inferred from docs/fleet.md:259, not traced in code).

## 3. Process facts

- Reads of memory or load: machine gate only (`machine_load.py:33-47` per-process rss via `ps`; `:171-189` OS free memory and pressure; `gate` `:382-438`). `fleet_waits.py:115-125` reads `ps` etime to name a worker's background command; it records nothing.
- Child of a superlite script (OS can report on exit): test runs via `pyrun.run_tree` (`_pyrun.py:303-333`, called `run_tests.py:1704`); `full_gate.py:143`; `golden_seal.py:88`; bench and e2e headless runs.
- Not a child: fleet panes, leads, T3 threads, remote workers (all started by Herdr, T3 or the host), interactive and in-process sessions (the harness starts them).

## 4. Time

- Per worker: `sent` (ms, set at send `fleet_io.py:972,993`), `collected` (`fleet_io.py:135`), stop-record `t` (`capture-worker-stop:48`), launch line `t`. `fleet.json` keeps no start, end or state-change time (record fields: `S/fleet_state.py:453`, `fleet.py:825`).
- `agent_stop.duration_s` = `now_ms() - sent` at collection (`fleet_io.py:1237`). It includes the delay until `fleet wait` runs. The stop record `t` minus `sent` is the turn time.
- Per run: `run_start` (`plan_tools.py:4152`), `run_end.wall_s` from `report.collect` (`orchestrator.py:213-228`). Session: `session_start`, `session_end.duration_s`. Tests: `seconds` (`run_tests.py:1187`).
- Waiting is not separated. Machine-gate waits print to stderr only (`machine_load.py:418,428,435`); the waiter file is deleted at the end (`:389-390`). Queue time for the full-suite lock prints `run_tests.py:375` only. A worker blocked on a question shows as `busy` until its stop record.

## 5. Failure signals

| Signal | Detection | Record |
|---|---|---|
| Dead agent | probe every 10 s in wait (`fleet_io.py:1576`) | `agent_stop` status DEAD |
| Blocked dialog / sign-in | `fleet_io.py:1461-1466` | report status `BLOCKED-UI`; `signed_out` in fleet.json (`fleet.py:422-435`) |
| Stalled prime | `STALL_WAIT_MS` 30 s (`fleet.py:132,442-445`), one resend (`:906`) | stderr only |
| Slow start, other account | `fleet.py:783` | stderr only |
| Prompt resend | `fleet_io.py:801-825` | none |
| Brief not taken | `fleet_io.py:1043-1048` | stderr; second miss BLOCKED |
| Turn without status | `ASKED` once, then `UNKNOWN` (`fleet_io.py:1447`) | report json `status` |
| API error end of turn | `StopFailure` hook (`hooks.json:154-164`) | stop line `last` holds error text (docs/hooks.md:49, not run) |
| `fleet wait` TIMEOUT | `fleet_io.py:1959` | stdout only |
| Account limit | usage check before spawn (docs/fleet.md:50-53) | stderr and BLOCKED line |
| Headless stop reason | `subtype` of the result event (`bench/mechanical_ab.py:312,329`), `timed_out` (`:292`) | bench json |

No crash record exists for a process that exits without Herdr noticing; no stall detection exists after a worker started.

## 6. Tool calls

- No superlite record lists tool-call inputs. Counts only: `tool_calls` in `agent_stop` (`telemetry_agents.py:52-57`, `fleet_io.py:1214-1218`).
- Inputs exist in the Claude transcript, whose path every stop record holds (`capture-worker-stop:41`, `capture-agent-stop:36`; `fleet_io.session_transcript` `:675`), and in `claude -p` stream-json (`bench/harness.py:713`). A remote worker's transcript is mirrored locally (docs/fleet.md:243).
- The `gate` telemetry line holds a 200-character `target` per blocked or allowed call (`telemetry.py:30,48`), for guarded tools only.

## 7. Identity

- Run id: `stable.json` `run_id`, read by `hooks/telemetry.sh:94-97` and `telemetry.py:77-86`. Workers of one run share it (their `SUPERLITE_STATE_DIR` is the run folder: `fleet.py:391-392`).
- Worker id `Wn` = `agent_id` in `metrics.jsonl`; session id in the `fleet.json` record (`fleet.py:152-163`); thread id and nonce for T3 (`t3_spawn.py:76`).
- Task id: parsed from the label with `T\d+` (`fleet_io.py:1235`, `capture-agent-launch:55`); other labels (`FR1`, research briefs) give null.
- Lead to main: env `SUPERLITE_FLEET_PARENT_DIR` (`fleet_lead.py:91`) and `SUPERLITE_FLEET_ROOT_SESSION` (`fleet.py:379-400`). The lead has its own run id; telemetry lines carry no parent run id (`telemetry.py:34`).
- Missing: parent worker of a nested subagent; nesting depth; a link from a worker's own `Agent` children to its worker id (the `dispatch` line has `worker` from env, `telemetry.sh:123`; `agent_stop` from the coordinator process takes `worker` from the coordinator's env, `telemetry.py:202`, so it is null for a fleet worker); pid; handoff or retry counters.

## 8. Measurement points (least invasive first)

1. `_pyrun.run_tree` (`_pyrun.py:313`): `resource.getrusage(RUSAGE_CHILDREN)` before and after, or `os.wait4`. Sees test runs only, not agents. POSIX only.
2. Stop-record readers: `fleet_io._tel_finish` (`fleet_io.py:1221`) already reads the transcript. Adding first-launch time, stop `t` minus `sent`, and a tool-call (name, input hash) list costs one more pass over a file already parsed. Sees fleet workers; in-process agents via `telemetry_agents._scan` (`telemetry_agents.py:39`).
3. Bench and e2e launchers: `bench/mechanical_ab.py:284` (`Popen`, pid known) and `tests/e2e/harness.py:77`. Use `os.wait4` or children rusage. Covers headless arms; the claude process tree includes its tools.
4. `ps` sample by pid tree: reuse `machine_load._ps` (`:33`) per worker pane during `fleet wait`. Samples rss for panes, but needs a pid superlite does not store, and misses short peaks.
5. `claude -p` result event: record `duration_ms`, `duration_api_ms`, `num_turns` as the bench already reads them (`harness.py:1266`).
6. Gate waits: `machine_load._gate` (`:404-438`) knows queue seconds; adding them to a record separates queued from working time.

What none can see: CPU or peak memory of a Herdr pane, T3 thread or remote Claude process; nesting depth; stalls after start.

## Recommendations for CORE-9

- AC3: measure CPU and peak memory only where the OS reports it (point 1, 3), and mark pane, thread and remote workers `unknown`.
- AC3: derive turn time from stop `t` minus `sent`, not from `duration_s`.
- AC2/AC3: join worker id to transcript path (stop record) to count tool calls and flag repeated (name, input) pairs offline.
- AC3: add a parent id and worker id to the `agent_stop` line before counting descendants without double counting.
- AC7: measure the cost of any added hook line against the existing builtin-only hooks.

Not checked: `docs/simulator-limits.md` (holds no machine-load content); `tests/e2e/test_headless.py` beyond line 60; `bench/watch.py` only prints.
