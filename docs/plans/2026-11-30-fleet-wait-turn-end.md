# Superlite: fleet wait keeps a worker whose turn ended on background work busy (#1180)

**Goal:** `fleet wait` never reads a turn that ended while the worker's own background shells, monitors or subagents still run as final, ASKED or UNKNOWN; a lead that wrote question.json reports NEEDS_DECISION; a turn whose stop record is missing is read from the transcript, not from an 80-line screen; a reply's last `Status:` line is its status.
**Architecture:** Claude Code's Stop hook input carries `background_tasks` (in-flight background work; `[]` when none; present in every installed CLI, 2.1.318 to 2.1.332). `hooks/capture-worker-stop` records it as `"bg": true|false` on the stop record (absent when the CLI sends no such field) and labels the pane through `fleet_io stopped --bg`. `fleet_io.wait` holds a `bg: true` stop (prints `IDLE-BG` once per wait call) until a newer stop record arrives; `_finish` turns a lead's UNKNOWN into NEEDS_DECISION when its question.json is newer than the send; the done/idle screen branch reads the worker's transcript first. `fleet_report.parse` takes the last `Status:` line.
**Tech stack:** Python 3.10+ stdlib, bash 3.2 builtins (the hook), pytest through `sl run_tests`.
**Spec:** this file, section Design; issue #1180.
**Detail:** contracts
**Target-min:** 11
**Wave0:** none
**Worktree:** none
**Coverage:** off

Global constraints:
- Every new or changed code line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment the existing lines carry.
- The hook stays bash builtins plus its one `sl fleet_io stopped` call; it never blocks and always exits 0.
- Existing tests stay green; an existing test file changes only when the task Owns it. Run `sl` as an executable; verify with `sl run_tests --fast <own test files> --task Tn`. No version edits.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b349-fleet-wait-turn-end/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

LAYERS: unit

## Design

What #1180 reports (feedback 2290, 2308, 2309, 2338, 2404, 2429, 2533 on 1.5.367): a lead or checker that ended its turn to wait for its own `run_in_background` shell or Monitor was read as UNKNOWN (leads are never asked) or ASKED; a one-turn fixer's interim `DONE_WITH_CONCERNS` ("I'll pick up when its completion notice arrives") was taken as final and the worker stopped, killing its dry run; a plan lead's DONE report followed by two stop hooks' text came back `UNKNOWN ... (screen)` (the 80-line screen no longer held the `Status:` line); a lead that wrote question.json and NEEDS_DECISION came back UNKNOWN.

Research: transcripts keep stop-hook text as `isMeta` user records that never start a sender turn (B303, B346 transcripts), so `report_text` still ranks the json report first; the hook writes no second stop record while `stop_hook_active` is true. The lost status came from the screen branch (no stop record read for the send). Claude Code 2.1.332's Stop hook input: `background_tasks: [{id, type: shell|monitor|subagent|workflow|..., status, description, command?}]`, "lets hooks distinguish 'session is done' from 'session is paused waiting for background work to wake it'".

Ruling: the signal is the Stop hook's `background_tasks`, recorded by the hook, not the pane footer or a transcript count (because the CLI computes it from its own task registry; a transcript count misses kills and per-event Monitor notices, and the footer text is unconfirmed) - cost if wrong: an old CLI or a remote machine on an older superlite keeps today's behaviour.
Ruling: a `bg: true` stop is never final, whatever status its text holds (because the interim report of feedback 2404 held DONE_WITH_CONCERNS, and Claude Code wakes the session when the work ends) - cost if wrong: a worker that leaves a server running after its report is held until the coordinator reads it with `fleet report Wn` and stops or tells it; the IDLE-BG line names it on every wait call.
Ruling: IDLE-BG prints once per wait call per worker, not once per stop record (a Monitor wakes the session on every event) - cost if wrong: none.
Ruling: the screen-branch transcript read needs a local worker and the transcript's newest sender message stamped at or after the send minus 2 s (so a send that never landed never returns the previous turn's report) - cost if wrong: a remote worker keeps the screen read.
Ruling: a lead's question.json counts only when its mtime is at or after the send (an answered question file stays on disk) - cost if wrong: none.
Ruling: [scope] the IDLE-BG docs sentences (docs/fleet.md, skills/subagent-driven-development/fleet.md) are a follow-up, not a task: lint shows open run B348 owns both files, and the fleet_io docstring carries the rule meanwhile - cost if wrong: coordinators learn IDLE-BG from the wait line and docstring only until the follow-up ships.
Ruling: `fleet._ended_stop` (fleet status `reported`, `fleet report`) and `backlog_run`'s lead stop read are follow-ups: fleet.py is B348's file, and backlog_run is main's wait, not `fleet wait`; both can call `fleet_io.waiting_bg(rec)`.

```mermaid
flowchart LR
  CC["Claude Code Stop hook input: background_tasks"] --> H["capture-worker-stop: stop record bg"]
  H --> M["metrics.jsonl stop record"]
  H --> S["fleet_io stopped --bg: pane label"]
  M --> W["fleet_io.wait"]
  W -->|"bg true"| I["IDLE-BG, keep pending"]
  W -->|"no stop, idle pane"| TR["transcript before screen"]
  W --> F["_finish: lead question.json gives NEEDS_DECISION"]
  F --> P["fleet_report.parse: last Status line"]
```

## File structure

- `hooks/capture-worker-stop`: writes the stop record; gains `bg`.
- `skills/subagent-driven-development/scripts/fleet_io.py`: wait hold, `waiting_bg`, `stopped --bg`, lead question rule, screen-branch transcript read, docstring.
- `skills/subagent-driven-development/scripts/fleet_report.py`: `parse` takes the last `Status:` line.
- Tests: `tests/scripts/test_capture_stop_bg_1180.py`, `test_fleet_wait_bg_1180.py`, `test_fleet_report_last_status_1180.py`.

```mermaid
flowchart LR
  T1[hook bg field]
  T2[fleet_io wait]
  T3[parse last Status]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 wait holds background turns :t2, 0, 646s
  section lane 2
  T1 stop record bg field :t1, 0, 537s
  section lane 3
  T3 parse takes the last Status line :t3, 0, 535s
```

critical path: T2 (10.8 min) · peak width 3 · predicted build 10.8 min · predicted total ≈ 27.3 min (target ✗ 11.0)

## Hook

### T1 stop record bg field · Complexity 2 (O-1) · Est. context 30k
**Owns:** hooks/capture-worker-stop, tests/scripts/test_capture_stop_bg_1180.py
**Components:** 1
**LOC owned:** 55
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Produces:** stop record field `bg` (true when the hook input's `background_tasks` holds an entry, false for `[]`, absent without the key); `sl fleet_io stopped WID --sd DIR --t MS --bg` call when bg is true
**Review Focus:** `test_bg_ignores_text_mentioning_the_field`: a `last_assistant_message` quoting `"background_tasks":[{"id":"x"}]` with `background_tasks: []` gives `bg` false
**Steps:** 1 write the test file below, 2 run: FAIL, 3 in the hook, after the `jstr last_assistant_message` line: `bg=""`; `re_bg='"background_tasks"[[:space:]]*:[[:space:]]*\['`, `re_bg0='"background_tasks"[[:space:]]*:[[:space:]]*\[[[:space:]]*\]'`; `[[ $input =~ $re_bg0 ]] && bg=false || { [[ $input =~ $re_bg ]] && bg=true; }`; append `${bg:+,\"bg\":$bg}` after `"last":"%s"` in the printf (before `%s` for snap); pass `--bg` to the `fleet_io stopped` call when `bg` is `true`; add one header comment line naming `bg`, 4 run: PASS
**Test code (verbatim):**
```python
# tests/scripts/test_capture_stop_bg_1180.py - the worker stop record says whether background work was in flight (#1180)
import json
from test_fleet_hooks import run_hook, worker_env, sd  # noqa: F401  (sd is a fixture)


def hook(sd, stdin):
    r = run_hook("capture-worker-stop", stdin, worker_env(sd), sd.parent)
    assert r.returncode == 0
    return json.loads((sd / "metrics.jsonl").read_text().splitlines()[-1])


def inp(**extra):
    return json.dumps({"session_id": "s1", "transcript_path": "/t/w1.jsonl", "last_assistant_message": "Status: DONE", **extra})


def test_bg_true_when_tasks_in_flight(sd):
    tasks = [{"id": "bs5vdlml1", "type": "shell", "status": "running", "description": "dry run", "command": "maxapp testflight --skip-upload"}]
    rec = hook(sd, inp(background_tasks=tasks))
    assert rec["bg"] is True and rec["last"] == "Status: DONE"


def test_bg_false_when_empty(sd):
    assert hook(sd, inp(background_tasks=[]))["bg"] is False


def test_bg_absent_without_field(sd):
    assert "bg" not in hook(sd, inp())


def test_bg_ignores_text_mentioning_the_field(sd):
    assert hook(sd, inp(last_assistant_message='"background_tasks":[{"id":"x"}]', background_tasks=[]))["bg"] is False


def test_bg_pretty_printed_input(sd):
    stdin = json.dumps({"session_id": "s1", "transcript_path": "/t", "background_tasks": [{"id": "m1", "type": "monitor", "status": "running", "description": "watch"}]}, indent=2)
    assert hook(sd, stdin)["bg"] is True
```

## Fleet I/O

### T2 wait holds background turns · Complexity 6 (O-1) · Est. context 70k
**Owns:** skills/subagent-driven-development/scripts/fleet_io.py, tests/scripts/test_fleet_wait_bg_1180.py
**Components:** 2
**LOC owned:** 260
**Tests:** fast
**Model:** sonnet
**Consumes:** stop record field `bg` (T1)
**Produces:** fleet_io.waiting_bg(rec: dict | None) -> bool · fleet_io.stopped(sd, wid: str, t_ms: int, bg: bool = False) -> bool · CLI `fleet_io.py stopped WID --sd DIR [--t MS] [--bg]`
e.g. waiting_bg({"ev": "stop", "t": 5, "bg": True}) -> True
e.g. waiting_bg({"ev": "stop", "t": 5}) -> False
e.g. waiting_bg(None) -> False
**Review Focus:** state: the hold never hides a blocked pane or a dead agent; protocol: the wait line and report json agree on the status
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- wait: right after the `kind == "note"` hold, when `rec` is not None, `waiting_bg(rec)` and Herdr's state is not `blocked`: print once per wait call per worker `{wid} {w.get('task') or wid} IDLE-BG (its turn ended while its own background work runs; waiting for that work's notification)`, run the same dead probe as the last `else` branch when `st is None` (local, listed, PROBE_MS apart), then `continue` (no transcript read, no ask, no `_finish`). A newer stop record without `bg: true` goes on as today. A `blocked` state falls through to today's branches.
- `stopped(..., bg=True)` labels the pane `pane_title(sd, wid, label, "idle with background work")`; the CLI passes `--bg`.
- `_finish` for `role == "lead"`: a report whose status is UNKNOWN while `Path(w["lead_sd"]) / "question.json"` is a file with `st_mtime * 1000 >= int(w.get("sent") or 0)` becomes NEEDS_DECISION: the report json gets `"status": "NEEDS_DECISION", "status_reported": "UNKNOWN"`, the wait line and the result dict say NEEDS_DECISION and keep ` question=<abs path>`. Put the override where `_result` writes the json so line, json and result agree.
- New `_turn_report(sd, wid, w) -> str`: for a worker with no `machine`, the transcript of `latest_stop(sd, wid, 0)`; when its newest `_starts_turn` record's `mx._ts` is at least `(sent - 2000) / 1000`, return `report_text(transcript)` if `fleet_report.parse(text, label)` is not UNKNOWN; else "". In wait's done/idle branch, after the sign-in check and before the ask: a screen that parses UNKNOWN and a non-empty `_turn_report` give `_take`, then `_finish(sd, wid, w, text, "transcript")`.
- Docstring: one sentence each for IDLE-BG, `stopped --bg`, the lead question rule and the transcript-before-screen read (#1180).
**Tests (named, in tests/scripts/test_fleet_wait_bg_1180.py; build on `world`, `io`, `rec`, `user`, `assistant` from test_fleet_io and the `at`/`stops` pattern of test_fleet_wait_stale_stop_1165.py, with `"bg": True` added to the stop record):**
- `test_waiting_bg_examples`: the three `e.g.` lines above.
- `test_bg_stop_with_status_is_held`: send T3 to W1; transcript user "# Task T3" at send+0.1 s, assistant "Dry run started. I'll pick up when it finishes.\nStatus: DONE_WITH_CONCERNS" at send+1 s; stop at send+1500 with bg true; Herdr state idle; `io.wait(sd, ["W1"], 30000)` returns `[]`, stdout holds `W1 T3 IDLE-BG` exactly once and `TIMEOUT W1`; no prompt after the send's own; no `fleet/reports/T3.md`; fleet.json W1 state busy.
- `test_bg_hold_ends_on_next_stop`: same, then a task-notification record at send+60 s, assistant json report DONE at send+61 s, a second stop at send+61500 without bg: the next wait returns `[("W1", "DONE")]`.
- `test_bg_stop_without_status_not_asked`: assistant "Build runs in the background." with a bg stop, state done: wait 30000 returns `[]`, no `ASKED` in stdout, no new prompt.
- `test_bg_false_stop_unchanged`: a stop with `"bg": False` and the json report: DONE at once.
- `test_bg_blocked_pane_reported`: a bg stop with Herdr state blocked: status BLOCKED-UI.
- `test_bg_dead_agent`: a bg stop, the worker unlisted and Herdr's probe answering agent_not_found (as the existing DEAD test in test_fleet_io.py fakes it): status DEAD.
- `test_stopped_bg_label`: `io.stopped(sd, "W1", t, bg=True)` renames the pane to a title ending `W1 idle with background work`; without bg it ends `reported, waiting for coordinator`.
- `test_lead_question_json_gives_needs_decision`: a lead worker (set up as tests/scripts/test_fleet_plan_lead_906.py does) whose stop text is "Waiting for main." and whose `lead_sd/question.json` is written after the send; state done: result status NEEDS_DECISION with `question`; the line ends `question=<path>`; the report json has status NEEDS_DECISION and status_reported UNKNOWN.
- `test_lead_old_question_json_stays_unknown`: same with the file's mtime set 60 s before the send (`os.utime`): UNKNOWN.
- `test_screen_branch_reads_transcript`: no stop record at or after the send, one stop before it naming transcript tr; tr holds user "# Task T3" at send+0.5 s, assistant json report DONE at send+2 s, then assistant "> Uncommitted work. Do /commit-merge now?"; state done; screen "no status here": result DONE, report json `source` transcript, no ASKED.
- `test_screen_branch_old_turn_ignored`: tr's newest user message stamped 10 s before the send: the screen branch runs as today (an implementer is ASKED).

## Reports

### T3 parse takes the last Status line · Complexity 1 (O-1) · Est. context 25k
**Owns:** skills/subagent-driven-development/scripts/fleet_report.py, tests/scripts/test_fleet_report_last_status_1180.py
**Components:** 1
**LOC owned:** 40
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Produces:** fleet_report.parse(text: str, label: str = "", allow_json: bool = True) -> dict whose `status` is the last `Status:` match of TEXT, else the first-line token
e.g. parse("Quoting the brief: Status: DONE once merge printed shipped\nStatus: BLOCKED merge denied")["status"] -> "BLOCKED"
e.g. parse("T4 gallery: DONE")["status"] -> "DONE"
**Review Focus:** `test_last_status_line_wins`: the first `e.g.` line
**Steps:** 1 write the test file below, 2 run: FAIL, 3 in `parse`, replace `status = mx.status_of(text)` with the last `mx.STATUS.finditer(text)` match's group 1 upper-cased, else `mx.status_of(text)` (the first-line token); one docstring clause in the module docstring: the last `Status:` line wins, 4 run: PASS
**Test code (verbatim):**
```python
# tests/scripts/test_fleet_report_last_status_1180.py - the last `Status:` line of a reply is its status (#1180)
import sys
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import fleet_report as fr  # noqa: E402


def test_last_status_line_wins():
    assert fr.parse("Quoting the brief: Status: DONE once merge printed shipped\nStatus: BLOCKED merge denied")["status"] == "BLOCKED"


def test_status_then_hook_text():
    text = "Summary: shipped\nStatus: DONE\n\n> Uncommitted work. Do /commit-merge now?\nBranch x changes 3 files with no final review"
    assert fr.parse(text)["status"] == "DONE"


def test_first_line_token_still_read():
    assert fr.parse("T4 gallery: DONE")["status"] == "DONE"


def test_label_fallback_still_read():
    assert fr.parse("work log\nT4: NEEDS_CONTEXT on the API", "T4")["status"] == "NEEDS_CONTEXT"


def test_needs_decision_last():
    assert fr.parse("Status: DONE planned earlier\nWrote question.json.\nStatus: NEEDS_DECISION")["status"] == "NEEDS_DECISION"
```

## Review Focus

- Package fleet I/O (concurrency, state): state (a held worker is still busy in fleet.json, never stopped; blocked and dead still win), protocol (wait lines; report json `status_reported`). Probe entry: none (wait drives Herdr and fleet.json; its cases are T2's named tests).
- Package hook (file, encoding): a quoted field name inside a string never counts. Probe entry: none (a bash hook; T1's tests run it).
- Package reports (library): deep, encoding. Probe entry: call=fleet_report.parse

## Self-review

Every #1180 symptom maps to a task: background turn end (T1, T2), hook text after the report (T2 transcript-before-screen, T3), question.json (T2), interim report (T1, T2), checkers ASKED (T2). No placeholders; T2's Consumes matches T1's Produces.
