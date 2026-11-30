# Superlite: bg stops are no answer anywhere; a remote worker's edits outside its task survive collect (#1196, #1198)

**Goal:** `fleet status`, `fleet report` and `backlog wait` treat a `bg: true` stop record as no answer, as `fleet wait` does (#1196); a remote write worker's edits outside its task are saved locally at collect and `sl fleet collect Wn` applies the ones a later `commit_task Tn --claim F` grants, also after the worker stopped (#1198).
**Architecture:** `fleet._ended_stop` and `backlog_run._round` skip a held background stop (`fleet_io.waiting_bg`, minus a signed-out stop and a lead's fresh question). `fleet_remote_collect.collect` writes each skipped path's start and snapshot bytes into `<sd>/remote/<wid>/skipped/<rid>/`; `fleet_remote_collect.grant` applies the claimed ones under the three-state rule; `fleet_io.recollect` calls it for a stopped or already collected worker.
**Tech stack:** Python 3.10+ stdlib, pytest through `sl run_tests`.
**Spec:** this file, section Design; issues #1196, #1198.
**Detail:** contracts
**Target-min:** 11
**Wave0:** none
**Worktree:** none
**Coverage:** off

Global constraints:
- Every new or changed code line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment the existing lines carry.
- Existing tests stay green; an existing test file changes only when the task Owns it. Run `sl` as an executable; verify with `sl run_tests --fast <own test files> --task Tn`. No version edits.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b359-fleet-bg-stops-and-remote-grants/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

LAYERS: unit, headless

## Design

#1196: B349 (#1180) made `fleet wait` hold a stop record whose `bg` is true (the turn ended while the worker's own background work runs) and print `Wn <label> IDLE-BG`. `fleet._ended_stop` (fleet status `reported`, fleet report) and `backlog_run._round` (the lead's `latest_stop`) still read such a stop as the turn's answer, so a lead waiting on its own background run gets re-prompted or parked.

#1198: `remote_apply.apply` skips every snapshot path outside the task's allowed set; collect lists them in the concern `remote changes outside the task not applied: ...` and the bytes are gone once the host tree is removed. `recollect` refuses a stopped worker (`its remote tree is gone`).

Ruling (main's, #1198): save the skipped files locally; apply them on `sl fleet collect Wn` once a claim names them.
Ruling: the held-stop test mirrors `fleet wait`: `waiting_bg(rec)` and not `fleet_remote_account.signed_out_stop(rec)`, and for `_ended_stop` not a lead whose question.json is newer than its send (`fleet_io._asks_main(w)`), which stays an answer as in wait - cost if wrong: a lead's question shows as `reported` in `fleet status` while wait reports NEEDS_DECISION, which is the same outcome.
Ruling: `backlog wait` treats a held lead stop as no stop record yet (the `rec is None` branch: lead pane gone parks, `_gone`, `_idle`), except when the lead's question.json is fresh since `since`, which still reports needs_decision - cost if wrong: an idle re-prompt after `lead.idle_minutes` when the background work never wakes the lead, which is the wanted recovery.
Ruling: saved bytes, not a kept git ref (a fetched `refs/maxapp/...` ref belongs to maxapp's remote_tree and may be removed with the host tree); `.superlite/` paths are listed in the concern but never saved (run state, never grantable) - cost if wrong: disk for files a coordinator never grants, under the run folder.
Ruling: a granted saved file goes through the three-state rule against its saved start bytes; a mode-only difference is no conflict; a conflict writes nothing of that saved set and exits 3 - cost if wrong: a coordinator resolves a conflict by hand from the saved copy the line names.
Ruling: the concern keeps its prefix and gains the save folder and the grant route, so the two pinned assertions (`test_fleet_remote_collect.py`, `test_fleet_remote_worker_1109_1112.py`, no open batch lists them) change with T2 - cost if wrong: none.

```mermaid
flowchart LR
  STOP["stop record bg true"] --> ES["fleet._ended_stop: None"]
  STOP --> BW["backlog_run._round: no stop yet"]
  C["fleet_remote_collect.collect"] -->|"skipped paths"| S["remote/wid/skipped/rid: manifest.json, base/, new/"]
  CL["commit_task Tn --claim F"] --> L["progress.md ledger"]
  R["fleet collect Wn: fleet_io.recollect"] --> G["fleet_remote_collect.grant"]
  S --> G
  L --> G
  G -->|"three-state"| T["local tree"]
```

## File structure

- `skills/subagent-driven-development/scripts/fleet.py`: `_ended_stop` holds a bg stop; new `_held_bg`.
- `skills/subagent-driven-development/scripts/backlog_run.py`: `_round` treats a held lead stop as none.
- `skills/subagent-driven-development/scripts/fleet_remote_collect.py`: saves skipped paths at collect; `grant`, `saved`.
- `skills/subagent-driven-development/scripts/fleet_io.py`: `recollect` routes a stopped or collected worker with saved sets to `grant`.
- `docs/fleet.md`, `skills/subagent-driven-development/fleet.md`: the IDLE-BG line, the lead question rule, the saved-edit grant.
- Tests: `tests/scripts/test_fleet_wait_bg_1180.py`, `tests/scripts/test_backlog_run.py` (fake `fleet_io` gains `waiting_bg`), `tests/scripts/test_fleet_remote_collect_984.py`, the two pinned concern assertions.

```mermaid
flowchart LR
  T1[bg stops held]
  T2[remote grants]
  T3[fleet docs]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 remote edits outside the task saved a :t2, 0, 268s
  section lane 2
  T1 bg stops held in status report backlo :t1, 0, 241s
  section lane 3
  T3 fleet docs name IDLE-BG and saved gra :t3, 0, 170s
```

critical path: T2 (4.5 min) · peak width 3 · predicted build 4.5 min · predicted total ≈ 13.0 min (target ✗ 11.0)

## Background stops

### T1 bg stops held in status, report, backlog wait · Complexity 3 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/fleet.py, skills/subagent-driven-development/scripts/backlog_run.py, tests/scripts/test_fleet_wait_bg_1180.py, tests/scripts/test_backlog_run.py
**Components:** 2
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Produces:** fleet._held_bg(rec: dict | None, w: dict | None = None) -> bool
e.g. _held_bg({"ev": "stop", "t": 5, "bg": True}) -> True
e.g. _held_bg({"ev": "stop", "t": 5}) -> False
e.g. _held_bg(None) -> False
**Review Focus:** state: a held stop never hides a lead pane that is gone or a fresh question; protocol: `fleet report` and `fleet status` agree with `fleet wait` on the same record
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- `_held_bg(rec, w=None)`: `fio.waiting_bg(rec)` and not `fleet_remote_account.signed_out_stop(rec)` and not (`w` is not None and `fio._asks_main(w)`). Lazy imports, as `_ended_stop` does.
- `_ended_stop`: after the stale-turn rule, return None when `_held_bg(rec, w)`.
- `backlog_run._round`: compute the question.json freshness (`fresh`) before the `rec is None` branch; when `rec` is a held stop (`fleet_io.waiting_bg(rec)` and not `fleet_remote_account.signed_out_stop(rec)`) and not `fresh`, set `rec = None` so the existing no-stop branch runs. Keep every other branch unchanged.
- `tests/scripts/test_backlog_run.py`: the fake `fleet_io` namespace gains `waiting_bg=lambda rec: bool(rec) and rec.get("bg") is True`; no other change there.
- New tests go in `tests/scripts/test_fleet_wait_bg_1180.py` (reuse `stops`, `turn`, `lead`; the backlog ones import the `bk` fixture as `test_backlog_run` documents):
  - `test_ended_stop_holds_bg`: a busy worker with a bg stop after its send: `fleet._ended_stop` is None; `fleet report W1` exits 1 with `is busy`; `fleet status` shows W1 busy, not `reported`.
  - `test_ended_stop_bg_lead_question_is_answer`: a lead with a question.json newer than the send and a bg stop: `_ended_stop` returns the record.
  - `test_ended_stop_next_plain_stop_counts`: a bg stop then a newer stop without `bg`: `_ended_stop` returns the newer one.
  - `test_backlog_wait_bg_lead_stop_not_reprompted`: a running batch whose lead stop has `bg: True` and status-less text, lead agent alive: one round sends no re-prompt, the batch stays running, `reprompted` unset.
  - `test_backlog_wait_bg_lead_question_needs_decision`: same with a valid fresh question.json: the batch becomes needs_decision.
  - `test_backlog_wait_bg_lead_pane_gone_parks`: bg stop, lead agent missing from Herdr's states: parked `lead pane gone`.

## Remote grants

### T2 remote edits outside the task saved and granted · Complexity 5 (O-1) · Est. context 60k
**Owns:** skills/subagent-driven-development/scripts/fleet_remote_collect.py, skills/subagent-driven-development/scripts/fleet_io.py, tests/scripts/test_fleet_remote_collect_984.py, tests/scripts/test_fleet_remote_collect.py, tests/scripts/test_fleet_remote_worker_1109_1112.py
**Components:** 2
**LOC owned:** 200
**Tests:** fast
**Model:** sonnet
**Produces:** fleet_remote_collect.saved(sd, wid: str) -> list[Path] · fleet_remote_collect.grant(sd, wid: str) -> int
e.g. saved(sd, "W2") -> [Path("<sd>/remote/W2/skipped/T1")]
e.g. grant(sd, "W2") -> 0 (prints `W2 T1 granted: other.txt`)
e.g. grant(sd, "W2") -> 3 (prints `W2 T1 still outside the task: other.txt; commit_task T1 --claim other.txt --ruling TEXT, then sl fleet collect W2`)
**Review Focus:** file: binary, symlink and deleted paths survive the save and the grant byte for byte; state: a conflict writes nothing; a granted file leaves the saved set; protocol: exit codes 0, 2, 3
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- Saved set folder: `<sd>/remote/<wid>/skipped/<rid>/`, `rid` the first comma part of `rec.get("task") or rec.get("last_task") or wid`. `manifest.json`: `{"label", "tasks": [ids], "sha", "start", "files": {path: {"mode", "start_mode", "new": bool, "base": bool}}}`; bytes in `new/<path>` (absent when the snapshot deletes it) and `base/<path>` (absent when the start lacks it), read with `remote_apply._blob` and `_mode`; a symlink's bytes are its target. A later collect of the same rid replaces the set.
- `collect`: after a successful apply with skipped paths, save every skipped path not under `.superlite/`; the concern becomes `remote changes outside the task not applied: a, b (saved in <set folder>; commit_task <rid> --claim F --ruling TEXT, then sl fleet collect <wid> applies it)`; without a saved path (only `.superlite/`), today's text.
- `grant(sd, wid)`: per saved set, the files `fio.claimed_files(sd / "progress.md", tasks)` names (exact path). Three-state per file: local bytes (symlink target, file bytes, or None) equal new: applied; equal base: write new (or unlink; mode from the manifest, 120000 a symlink); else a conflict. Any conflict: write nothing of that set, print `<wid> <label> conflict: F (local edits since the task's start; saved copy in <set folder>)`. Applied files leave the manifest and the bytes; an empty set folder is removed. Print one `granted:` line per set that applied files and one `still outside the task:` line per set with unclaimed files. Return 3 on a conflict or when no file was applied and saved files remain; else 0.
- `recollect`: after the busy check, a `stopped` worker with `saved(sd, wid)` returns `grant(sd, wid)`; without it, today's refusal. An already collected report with saved sets returns `grant(sd, wid)` after its `already collected` line.
- Update the two pinned concern assertions to the new text.
- Tests in `tests/scripts/test_fleet_remote_collect_984.py` (fixtures `env`, `worker`, `host_snapshot`, `report` from `test_fleet_remote_collect`; set `task` on the worker record; a claim is a `Ruling: T1 also commits other.txt - granted` line in `env.sd / "progress.md"`; stop the worker with `fs.save`):
  - `test_collect_saves_skipped_edit`: snapshot changes `src/a.py` and `other.txt`, owns `src/*.py`: a.py applied, `skipped/T1/new/other.txt` holds the snapshot bytes, the concern names the folder and `sl fleet collect W2`.
  - `test_stopped_worker_grant_applies_claimed`: after that collect, stop W2, add the claim: `fleet_io.recollect(sd, "W2")` is 0, local `other.txt` equals the snapshot's, the saved set is gone, stdout has `granted: other.txt`.
  - `test_grant_without_claim_exits_3`: no claim: 3, `other.txt` unchanged, stdout names `commit_task T1 --claim other.txt`.
  - `test_grant_conflict_writes_nothing`: local `other.txt` edited after collect: 3, the local edit stays, the set stays, stdout has `conflict: other.txt`.
  - `test_grant_deletion_and_binary`: the snapshot deletes `docs/n.md` and adds binary `img.bin` (bytes 0-255), both claimed: n.md removed, img.bin byte-equal.
  - `test_superlite_paths_not_saved`: a skipped `.superlite/x.json` makes no saved set.
  - `test_stopped_without_saved_still_refused`: exit 2 with `its remote tree is gone`.

## Docs

### T3 fleet docs name IDLE-BG and saved grants · Complexity 1 (O-1) · Est. context 25k
**Owns:** docs/fleet.md, skills/subagent-driven-development/fleet.md
**Components:** 1
**LOC owned:** 8
**Tests:** fast cmd=grep -q 'IDLE-BG' docs/fleet.md && grep -q 'IDLE-BG' skills/subagent-driven-development/fleet.md && grep -q 'remote/<worker>/skipped/' docs/fleet.md && grep -q 'remote/<wid>/skipped/' skills/subagent-driven-development/fleet.md
**Kind:** mechanical
**Model:** haiku
**Steps:** 1 make the four edits below verbatim, 2 run the cmd check and `sl run_tests --fast tests/scripts/test_docs_fleet_stop_wait_1170.py --task T3`: PASS
**Notes:**
- `docs/fleet.md`: at the end of the bullet that starts ``- `fleet wait [--timeout 540000]`` (after its last sentence), append: ` A stop record whose `bg` is true (the turn ended while the worker's own background work runs) is no answer: `fleet wait` prints `Wn <label> IDLE-BG` once per call and keeps waiting for the next stop record, `fleet status` keeps the worker busy, `fleet report` refuses it as busy and `backlog wait` treats such a lead stop as no stop yet; a lead whose `question.json` is newer than the send reports NEEDS_DECISION instead (#1180, #1196).`
- `docs/fleet.md`: at the end of the paragraph `A remote implementer's snapshot applies its task's Owns ...`, append: ` Those paths (never `.superlite/`) are saved in `<run>/.superlite/remote/<worker>/skipped/<task>/` (start and snapshot bytes, `manifest.json`), and the concern names that folder; once `commit_task Tn --claim F --ruling TEXT` grants a saved file, `sl fleet collect Wn` applies it under the same three-state rule, also after the worker stopped and its tree is gone: exit 0 applied, 3 a conflict or nothing claimed yet (#1198).`
- `skills/subagent-driven-development/fleet.md`: after the line ``- `Wn <label> ASKED`: ...``, add the line: ``- `Wn <label> IDLE-BG`: the turn ended while the worker's own background work runs; no answer yet, wait again (a lead whose question.json is newer than the send reports NEEDS_DECISION instead); `fleet status` and `fleet report` treat it as busy (#1196).``
- `skills/subagent-driven-development/fleet.md`: at the end of the line that starts `A remote write worker's result comes back as a snapshot`, append: ` Its edits outside the task are saved in `<sd>/remote/<wid>/skipped/<task>/`; grant one with `commit_task Tn --claim F --ruling TEXT`, then `sl fleet collect Wn` applies it, also after the worker stopped (#1198).`

## Review Focus

- Package fleet (CLI, state, file): T1 state and protocol cases; T2 file, state and protocol cases.
- **Probe entry:** none (the readers need a fleet state folder and git trees; the named tests cover the cases).

## Self-review

Every issue line maps to a task: #1196 code in T1, docs in T3; #1198 code in T2, docs in T3. No two tasks share a file. No edges: T3's text names behaviour, it runs no code.
