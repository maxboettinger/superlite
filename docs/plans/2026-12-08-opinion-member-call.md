# Opinion members as T3 workflow steps

**Goal:** Inside a `t3` thread, each `sl opinion` member runs as one step of max-core's `member-call` T3 workflow instead of a top-level `t3 thread start` thread, so members get no sidebar row. Records, guard, cleanup and every stdout line keep their meaning.
**Architecture:** `t3_client` gains `workflow start/show/cancel`. A new pure-ish module `opinion_run.py` builds the payload, starts by key and reads a run view. `opinion_t3.ask` starts the run and polls it; `opinion_cleanup` closes run records (and still closes old thread records). `opinion.py` wiring and `docs/opinions.md` follow.
**Tech stack:** Python 3.11+, pytest, the fake `t3` CLI in `tests/scripts/fixtures/t3/t3`; `sl run_tests`; ruff and ty must pass.
**Spec:** .superlite/briefs/spec-s3.md (design §3); workflow contract: max-core `tools/t3-workflows.md` (branch superlite/t3-member-call).
**Max chars:** 22000
**Detail:** contracts
**Wave0:** none
**Read first:** skills/subagent-driven-development/scripts/opinion_t3.py, skills/subagent-driven-development/scripts/opinion_cleanup.py, skills/subagent-driven-development/scripts/opinion_records.py, docs/opinions.md (records and cleanup sections)

Global constraints:
- Workflow name `member-call`; start `t3 workflow start member-call --key <nonce> --input <json> --json`; show `t3 workflow show <runId> --json`; cancel `t3 workflow cancel <runId> --json`.
- Payload keys exactly: `project, baseRef, instance, model, options, title, brief, schema, caller, timeout`. `options` is `[{"id": "reasoningEffort", "value": "high"}]`; `title` is `sl opinion <stage> <member> <nonce>`; `caller` is `$T3CODE_THREAD_ID` or `""`; `timeout` is `"15 minutes"`; `schema` is the schema file's text; `baseRef` is the record's `sha`.
- Show JSON: `{"run": {"runId", "status", "result": null | {"value": <answer>, "thread": {"threadId"}}, "detail"}, "steps": [{"name": "member", "status", "threadId"}]}`. Run statuses: `running`, `waiting`, `paused`, `completed`, `failed`, `cancelled`; the last three are terminal. `paused` counts as failed and is cancelled.
- Real CLI errors (seen 0.1.16-nightly): `No workflow named <wf> is registered.` and `Workflow run <id> was not found.`, exit 1.
- Record keys added: `key` (= nonce), `input` (the exact payload), `run_id`. States stay `starting, submitted, pending, failed, done`. `client_pid` and the launcher go.
- Stdout lines keep their text: `t3-stop: call t3_thread_interrupt threadId=<id> stop=true`, `t3-stop: pending <member> nonce <nonce>`, `still running: ...`, `opinion: <member> ...`.
- Poll every 3 s. Member limit stays `opinion.TIMEOUT_S` (900 s).

## Coverage

| Category | Status | Basis |
|---|---|---|
| Scope and success criteria | settled | design §3; no sidebar row per member, same reports |
| Domain and data model | settled | record keys above |
| Persistence and migration | ruled | old thread records (no `run_id`) keep today's close path |
| Interfaces and contracts | settled | Global constraints; max-core tools/t3-workflows.md |
| UI states | n/a | CLI only |
| Concurrency and state ownership | settled | records change under `opinions/lock`; start by key is idempotent |
| Error handling and recovery | settled | T3 and T4 notes |
| Security and privacy | settled | member runs full-access in its own worktree; guard unchanged |
| Performance and limits | settled | 3 s poll, 900 s limit, 120 s cleanup wait |
| Observability | settled | existing stdout lines |
| Testing strategy | settled | fake `t3` gains workflow commands |
| Compatibility | ruled | needs T3 workflows on and member-call linked; else codex exec fallback |
| Rollout | ruled | max-core member-call merges and chezmoi applies first |
| Research unknowns | settled | spikes S10, S14, S16 and the 2026-12-08 live run |

- Ruling: the `t3-stop:` contract stays. A timeout cancels the run itself; only a cancel that fails prints a stop line, for the step thread when known (interrupting it fails the step), else `pending`. Because the lead's flow in fixing.md then needs no change.
- Ruling: any start error the CLI answered (exit 1 with a message) means no run exists: close the record, delete the ref, fall back to codex exec with that message. Only a `missing` or `timeout` T3Error keeps the record `submitted` for cleanup. Because a refused start creates nothing.
- Ruling (amended in final review round 1): `fleet_owned` and its fallback go. Members run in the reviewed repository's main-checkout project; a fleet removes only projects it added itself (`t3_projects.remove_ours`), and design §2 deletes that path with the CLI start. Cost if wrong: in an in-place run whose main checkout only the fleet registered, `fleet off` during a member run removes its project.
- Ruling: Detail `contracts`, because the module shapes copy existing code.

## Main diagram

```mermaid
flowchart LR
  OP[opinion.py _via_t3] --> OT[opinion_t3.ask]
  OT --> OR[opinion_run]
  OC[opinion_cleanup] --> OR
  OR --> TC[t3_client workflow_*]
  OT --> REC[opinion_records]
  OC --> REC
  OC --> GIT[opinion_git guard and removal]
  TC --> T3["t3 workflow start/show/cancel"]
```

## File structure

- `skills/subagent-driven-development/scripts/t3_client.py`: `workflow_start`, `workflow_show`, `workflow_cancel`.
- `tests/scripts/fixtures/t3/t3`: fake `workflow start|show|cancel`.
- `skills/subagent-driven-development/scripts/opinion_run.py` (new): payload, start by key, view reading.
- `opinion_t3.py`: `ask` over a run. `opinion_records.py`: launcher and `client_pid` removed.
- `opinion_cleanup.py`: run records closed, old thread records as today.
- `opinion.py`: wiring. `docs/opinions.md`, `skills/using-superlite/references/t3-tools.md`: docs.

## Task graph

```mermaid
flowchart LR
  T1[t3_client and fake]
  T2[opinion_run]
  T3[opinion_t3 ask]
  T4[opinion_cleanup]
  T5[opinion wiring]
  T6[docs]
  %% taskgraph
  T1 --> T3
  T1 --> T4
  T3 --> T5
  T4 --> T5
  T5 --> T6
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 t3_client and fake :t1, 0, 276s
  T3 opinion_t3 ask over a run :t3, 276, 289s
  T5 opinion wiring :t5, 565, 213s
  T6 docs :t6, 778, 206s
  section lane 2
  T2 opinion_run :t2, 0, 220s
  T4 opinion_cleanup for run records :t4, 276, 236s
```

critical path: T1 → T3 → T5 → T6 (16.4 min) · peak width 2 · predicted build 16.4 min · predicted total ≈ 28.6 min

## Predicted schedule

## Transport

### T1 t3_client and fake · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/t3_client.py, tests/scripts/fixtures/t3/t3, tests/scripts/_t3fake.py, tests/scripts/test_t3_client.py, tests/scripts/test_opinion_fakes.py
**Components:** 2
**LOC owned:** 150
**Tests:** fast
**Model:** sonnet
**Consumes:** t3_client._obj(args: Sequence[str], stdin: str | None = None) -> dict[str, Any] (existing)
**Produces:** t3_client.workflow_start(workflow: str, key: str, payload: dict[str, Any]) -> dict[str, Any] · t3_client.workflow_show(run: str) -> dict[str, Any] · t3_client.workflow_cancel(run: str) -> dict[str, Any]
  e.g. workflow_start("member-call", "n1", {...}) -> {"run": {"runId": "wf-1", "status": "running", "result": None, "detail": None}, "steps": []}
  e.g. workflow_show("wf-1") after the fake ran -> {"run": {"runId": "wf-1", "status": "completed", "result": {"value": {"verdict": "APPROVE", "findings": []}, "thread": {"threadId": "thr-1"}}, "detail": None}, "steps": [{"name": "member", "status": "completed", "threadId": "thr-1"}]}
  e.g. workflow_show("nope") -> raises T3Error("exit", "Workflow run nope was not found.")
**Review Focus:** `test_workflow_start_args`: argv logged is `["workflow", "start", "member-call", "--key", "n1", "--input", <json>, "--json"]`; `test_fake_same_key_same_run`: two starts with key n1 return runId wf-1 both times and create one thread; `test_fake_run_creates_worktree`: the step thread has a `worktreePath` under `$T3CODE_HOME/worktrees` on a `t3/fake-N` branch at `baseRef`; `test_fake_end_modes`: `FAKE_T3_WF_END` = completed (default), failed, paused, hang give run status completed, failed, paused, running and thread status completed, failed, failed, running; `test_fake_output_by_title_word`: `FAKE_T3_OUTPUT_<WORD>` sets `result.value` as for threads; `test_fake_cancel`: cancel of a running run gives run `cancelled` and thread `interrupted`; `test_fake_no_workflow`: `FAKE_T3_WF_ERROR="No workflow named member-call is registered."` makes start exit 1 with that line and create nothing; `test_fake_unknown_run`: show and cancel of an unknown id exit 1 with `Workflow run <id> was not found.`
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS (existing fake and client tests unchanged)
**Notes:** The fake keeps runs in its state file under `runs` keyed by run id plus a `keys` map. A start creates the thread at once (reuse `add_worktree` and `output_for(title)`), then settles it by `FAKE_T3_WF_END`; `hang` leaves both running. Add the new env names to `_t3fake.install`'s cleared list. `workflow_show`'s `--json` output is the fake's view, never `null` result on completed.

## Members

### T2 opinion_run · Complexity 3 (O-1) · Est. context 32k
**Owns:** skills/subagent-driven-development/scripts/opinion_run.py, tests/scripts/test_opinion_run.py
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Model:** sonnet
**Consumes:** t3_client.workflow_start(workflow: str, key: str, payload: dict[str, Any]) -> dict[str, Any] (T1)
**Produces:** opinion_run.WORKFLOW: str = "member-call" · opinion_run.TERMINAL: frozenset = frozenset({"completed", "failed", "cancelled"}) · opinion_run.payload(rec: dict[str, Any], brief: str, schema: str, instance: str, model: str, timeout_s: float) -> dict[str, Any] · opinion_run.start(rec: dict[str, Any]) -> str · opinion_run.view(show: dict[str, Any]) -> dict[str, Any]
  e.g. payload({"project": "p1", "sha": "abc", "stage": "review", "member": "sol", "nonce": "n1"}, "B", "{}", "codex", "gpt-6.2-sol", 900) with T3CODE_THREAD_ID=t9 -> {"project": "p1", "baseRef": "abc", "instance": "codex", "model": "gpt-6.2-sol", "options": [{"id": "reasoningEffort", "value": "high"}], "title": "sl opinion review sol n1", "brief": "B", "schema": "{}", "caller": "t9", "timeout": "15 minutes"}
  e.g. start({"key": "n1", "input": {...}}) -> "wf-1"
  e.g. view({"run": {"runId": "wf-1", "status": "completed", "result": {"value": {"verdict": "OK"}, "thread": {"threadId": "thr-1"}}, "detail": None}, "steps": []}) -> {"status": "completed", "thread": "thr-1", "output": {"verdict": "OK"}, "detail": ""}
  e.g. view({"run": {"runId": "wf-2", "status": "paused", "result": None, "detail": "gave up"}, "steps": [{"name": "member", "status": "failed", "threadId": "thr-2"}]}) -> {"status": "paused", "thread": "thr-2", "output": None, "detail": "gave up"}
**Review Focus:** the four e.g. lines as tests; `test_payload_without_caller`: no T3CODE_THREAD_ID gives `"caller": ""`; `test_timeout_minutes_round_up`: 61 s gives `"2 minutes"`, 60 s `"1 minutes"` is written `"1 minute"`; `test_start_missing_run_id`: a start answer without `run.runId` raises t3_client.T3Error("parse", ...); `test_view_thread_from_steps_when_no_result`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `start` calls `workflow_start(WORKFLOW, rec["key"], rec["input"])` and nothing else, so a repeat with the stored record returns the same run. `view` takes the thread from `result.thread.threadId`, else the last step's `threadId`, else None; `detail` is `run.detail` or "".

### T3 opinion_t3 ask over a run · Complexity 5 (O-1) · Est. context 52k
**Owns:** skills/subagent-driven-development/scripts/opinion_t3.py, skills/subagent-driven-development/scripts/opinion_records.py, tests/scripts/test_opinion_t3.py, tests/scripts/test_opinion_records.py
**Components:** 2
**LOC owned:** 200
**Tests:** fast
**Model:** sonnet
**Covers:** "Members as workflow steps"
**Consumes:** opinion_run.payload(rec: dict[str, Any], brief: str, schema: str, instance: str, model: str, timeout_s: float) -> dict[str, Any] (T2) · opinion_run.start(rec: dict[str, Any]) -> str (T2) · opinion_run.view(show: dict[str, Any]) -> dict[str, Any] (T2) · opinion_run.TERMINAL: frozenset = frozenset({"completed", "failed", "cancelled"}) (T2) · t3_client.workflow_show(run: str) -> dict[str, Any] (T1)
**Produces:** opinion_t3.ask(sd: Path, rec: dict[str, Any], brief: str, schema: Path, instance: str, model: str, timeout: float = 900.0) -> dict[str, Any] · opinion_t3.POLL_S: float = 3.0
  e.g. ask(sd, rec, "B", schema, "codex", "gpt-6.2-sol") on a completed run -> {"status": "ok", "output": {"verdict": "APPROVE", "findings": []}, "why": "", "thread": "thr-1", "worktree": "<T3CODE_HOME>/worktrees/<root name>/t3-fake-1", "lines": []} and the record is `pending` with run_id "wf-1" and thread "thr-1"
  e.g. ask(sd, rec, "B", schema, "codex", "gpt-6.2-sol") with FAKE_T3_WF_ERROR set -> {"status": "fallback", "why": "No workflow named member-call is registered.", ...}, record `failed`, snapshot ref deleted
**Review Focus:** `test_ask_ok` (first e.g.); `test_record_holds_key_and_input_before_start`: the record is `submitted` with `key` = nonce and `input` = the exact payload when the fake logs the start; `test_fallback_on_refused_start` (second e.g.); `test_unreachable_start_keeps_submitted`: SUPERLITE_T3_BIN pointing to a missing file gives status skipped, record `submitted`, ref kept, lines == []; `test_timeout_cancels_run`: FAKE_T3_WF_END=hang, timeout 1 s -> skipped "timed out after 1 s", the fake logged `workflow cancel wf-1`, lines == []; `test_cancel_failure_prints_stop_line`: cancel raising T3Error with a known step thread -> lines == ["t3-stop: call t3_thread_interrupt threadId=thr-1 stop=true"], record stays open; `test_paused_run_cancelled_and_skipped`: FAKE_T3_WF_END=paused -> skipped "run paused: <detail>", cancel logged; `test_failed_run_skipped`: skipped "run failed: <detail>"; `test_closed_record_not_started`: a record moved to `failed` before ask -> skipped "record closed before launch" and no `workflow start` logged; `test_records_have_no_launcher`: `opinion_records.launch` no longer exists.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** Cancel through T1's `t3_client.workflow_cancel(run)`; it raises T3Error on failure. Order: build the payload, `move(sd, nonce, "starting", state="submitted", key=nonce, input=payload)` (False: the closed-record skip), `start`, then update the record only while open with `state="pending", run_id=...`. Poll `workflow_show` every `POLL_S` until a terminal or `paused` status or the deadline; store `thread` in the record the first time `view` names one. `worktree` comes from `thread_show(thread, 0)["thread"]["worktreePath"]` as today. Remove `start_argv`, `_wait`, `_look`, `_answered`, `_errored`, `LAUNCH`, `NO_THREAD`, the `client_pid` key from `claim` and `opinion_records.launch` with its tests; keep `codex_instance`, `calling_project`, `fleet_owned`.

### T4 opinion_cleanup for run records · Complexity 5 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/opinion_cleanup.py, tests/scripts/test_opinion_cleanup.py
**Components:** 1
**LOC owned:** 150
**Tests:** fast
**Model:** sonnet
**Covers:** "Members as workflow steps"
**Consumes:** opinion_run.start(rec: dict[str, Any]) -> str (T2) · opinion_run.view(show: dict[str, Any]) -> dict[str, Any] (T2) · opinion_run.TERMINAL: frozenset = frozenset({"completed", "failed", "cancelled"}) (T2) · t3_client.workflow_show(run: str) -> dict[str, Any] (T1)
**Produces:** opinion_cleanup.clean_one(sd: Path, rec: dict[str, Any]) -> tuple[bool, list[str]] · opinion_cleanup.cleanup(sd: Path, wait: bool = False, only: Collection[str] | None = None, limit_s: float = 120.0) -> tuple[int, list[str]]
  e.g. cleanup(sd, wait=True) with one run still running past limit_s -> (3, ["opinion: sol run wf-1 is running", "still running: sol thr-1"])
  e.g. clean_one(sd, rec) for a `pending` run record whose run completed -> (True, []) after removing the step worktree, its `t3/` branch and the ref; record `done`
  e.g. clean_one(sd, rec) for a `submitted` record with `input` and no `run_id`, its opinion process dead -> the stored start repeats (same key, same run), the run is cancelled when not terminal, record `pending` with the run id -> (False, ["opinion: sol run wf-1 is cancelled"]) until the next pass closes it
**Review Focus:** both e.g. lines as tests; `test_run_record_running_caller_alive_kept`: (False, ["opinion: sol run wf-1 is running"]) and no cancel; `test_run_record_running_caller_dead_cancelled`: cancel logged, record open; `test_paused_run_cancelled`; `test_failed_run_without_thread_drops_ref`: run failed and no thread -> record `done`, ref gone; `test_guard_runs_for_review_run_record`; `test_cancel_failure_prints_stop_line`: step thread known -> the `t3-stop: call t3_thread_interrupt` line, else `t3-stop: pending sol nonce n1`; `test_show_failure_keeps_record`: T3Error -> (False, ["opinion: sol cleanup failed: ..."]); `test_wait_exits_3_names_run`: `still running: sol <thread or nonce>`; `test_old_thread_records_unchanged`: every existing test for records without `input` still passes.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** Cancel through T1's `t3_client.workflow_cancel(run)`; it raises T3Error on failure. A record is a run record when it has `input`. Run path: `starting` as today; `submitted` without `run_id` -> `start` (T3Error keeps it open with the cleanup-failed line), then `_move` to `pending` with `run_id`; `pending` -> `view(workflow_show(run_id))`: `paused`, or not terminal with `opinion_pid` dead -> `workflow_cancel` and keep open; terminal -> with a thread, reuse `_finish`'s guard, `drop_thread_checkout` and ref removal on `thread_show(thread)`'s `worktreePath` and `branch` (accept any terminal thread status there, the run already ended); without a thread, `_close`-style ref drop and `done`. `find_thread`, `STALE_S` and the `client_pid` checks stay only on the old-record path.

### T5 opinion wiring · Complexity 2 (O-1) · Est. context 36k
**Owns:** skills/subagent-driven-development/scripts/opinion.py, tests/scripts/test_opinion_cli.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Model:** sonnet
**Consumes:** opinion_t3.ask(sd: Path, rec: dict[str, Any], brief: str, schema: Path, instance: str, model: str, timeout: float = 900.0) -> dict[str, Any] (T3) · opinion_cleanup.cleanup(sd: Path, wait: bool = False, only: Collection[str] | None = None, limit_s: float = 120.0) -> tuple[int, list[str]] (T4)
**Produces:** none (command wiring; `sl opinion run|cleanup` keep their interface)
**Review Focus:** `test_t3_run_end_to_end_workflow`: in a fake `t3` thread, `sl opinion run --stage review --member sol` logs `workflow start member-call`, no `thread start`, prints `opinion: sol APPROVE findings=0` and leaves no open record; `test_t3_timeout_holds_report`: FAKE_T3_WF_END=hang with a 1 s limit -> skipped, report line not held after the run's own cleanup closed the cancelled run; existing CLI tests ported from `FAKE_T3_WAIT` to `FAKE_T3_WF_END`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** Drop the `pending_line ... move submitted to pending` branch after `opinion_t3.ask`; the docstring says members run as `member-call` workflow steps. The stop lines at the end of `cmd_run` stay as they are.

### T6 docs · Complexity 1 (O-1) · Est. context 26k
**Owns:** docs/opinions.md, skills/using-superlite/references/t3-tools.md
**Components:** 1
**LOC owned:** 60
**Tests:** fast cmd=python3 -m pytest -q tests/scripts/test_docs_opinion_tiers.py
**Kind:** mechanical
**Model:** haiku
**Consumes:** none (docs describe the behaviour of T3 to T5)
**Produces:** none (docs)
**Review Focus:** `docs/opinions.md` Transports names the `t3 workflow start member-call` command and the payload keys, the fallback list adds a refused workflow start, Records lists `key, input, run_id` and drops `client_pid` and the launcher, cleanup describes run records and the 3 s poll; `t3-tools.md` opinion row says each member is a `member-call` workflow step with no sidebar row.
**Steps:** 1 edit, 2 run the cmd check

## Review Focus

App type: CLI, concurrency. Categories: state (record states), protocol (workflow CLI and stdout lines), file (worktrees, refs). Risks: a record closed while its run still writes, a repeated start that creates a second run, a lost run id, a stop line the lead cannot act on, an old thread record left unclosable.

**Probe entry:** `sl opinion run --stage review --plan P --input F --member sol` and `sl opinion cleanup --plan P --wait` under the fake `t3` with `T3CODE_THREAD_ID` set; cases sit in T1 to T5.

## Running-app checks

None: no UI. The coordinator runs one live `sl opinion run --stage plan --member sol` in this T3 thread after the merge, with member-call linked, and checks that no sidebar row appears.

## Self-review

Every §3 requirement for opinions maps to T1 to T6. No placeholders. Consumes match Produces. Edges are execution dependencies (T3 and T4 run the fake CLI from T1). No two parallel tasks share a file.
