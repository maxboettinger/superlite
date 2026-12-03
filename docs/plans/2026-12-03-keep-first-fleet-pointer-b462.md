# B462: the session's fleet pointer stays on its first live fleet (#1464)

**Goal:** A second run's `fleet on` never moves the session's fleet pointer (`sessions/<sid>.fleet` in the superlite home) away from a fleet of the session that is on; an off of the pointed fleet hands the pointer to the session's next fleet that is on.
**Architecture:** fleet_state.py: `_point` (guarded `remember`) replaces `remember` in `set_on` and `follow`; `_hand_over` runs at the end of `set_off`; `follow` uses its fallback also when the pointed fleet holds a live lead. backlog_run.py: `_repoint` (the same scan, now in `set_off`) gives way to `_session_fleet`, which only reads the pointer for the run end line. docs/fleet.md names the rule.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** docs/plans/2026-12-03-keep-first-fleet-pointer-b462.md (this file, section Design; issue #1464).
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/fleet_state.py, skills/subagent-driven-development/scripts/backlog_run.py, docs/fleet.md, tests/scripts/test_fleet_pointer_1464.py, tests/scripts/test_backlog_run_end_session_1459.py. Never edit pyproject.toml (B416), commit_task.py (B457), agents/fixer-*.md or tests/scripts/test_fixer_scratch_1462.py (B460), golden_seal.py or tests/scripts/test_golden_seal.py (B461); fleet.py, state.py and docs/tools.md stay unchanged.
- These tests stay green unchanged: tests/scripts/test_fleet_follow_580.py, test_fleet_follow_cli_580.py, test_fleet_session_folder_786.py, test_fleet_claim_1311.py, test_fleet_state.py, test_backlog_run_end_590.py, test_backlog_run_end_1365.py, test_backlog_run_end_note_777.py, test_backlog_cost_hooks_680.py. The fake `fleet_state` of the 590 tests has only `is_on`, `load`, `name_of`.
- `set_off` and `set_on` never raise because the pointer cannot be read or written (a read-only superlite home).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b462-keep-first-fleet-pointer/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Today: run A's session fleet `fleets/<sid>` holds a live lead. `follow(B)` refuses (`_blocked`), so B's `fleet on` gets `fleets/<sid>-2` from `new_home`, and `set_on` ends with `remember(B)`: the pointer names `<sid>-2`. Until B's fleet goes off, every later `follow` of the session serves B's fleet instead of A's.

New rules, all in fleet_state.py:
- `_point(sd, sid)`: `first = session_fleet(sid)`; when `first` is None (no pointer, or it names no fleet of the session that is on) or `path(first).parent.resolve() == path(sd).parent.resolve()` (same fleet, also when the pointer still names a run folder that links to it), `remember(sd, sid)`; else nothing.
- `set_on` calls `_point(sd, sid)` after its save and still inside the `claim(sid)` block, so of two runs turning fleet on at once the one that claims first keeps the pointer. Without a session id it writes no pointer, as today.
- `follow` calls `_point` where it calls `remember` today, and takes its `fallback` (the run the session leaves, `state.bind`) also when the pointed fleet holds a live lead: `if fallback is not None and (src is None or _blocked(src, sd)) and _owned(Path(fallback), sid)`. So a session that moves from run B (own second fleet) to B's new worktree keeps B's fleet there (#580), and the pointer stays on A's.
- `set_off` reads `owner_session` before it removes the file and, after the lock on the fleet file is released, calls `_hand_over(owner)` when that is a non-empty string. `_hand_over(sid)`, under `claim(sid)`: nothing when `session_fleet(sid)` is not None; else the session folders named `sid` or `sid-<n>` in numeric order, the first with `_owned(d, sid)` gets `remember(d, sid)`. It returns None and swallows OSError.

backlog_run.py: `_repoint` goes. `_session_fleet()` returns `fleet_state.session_fleet()` resolved, None without one and on any Exception. `_run_end_lines` reads it before and after the off; when the folder after the off is not None and differs, the off line ends `; this session's fleet is <folder> now`.

Ruling: "first live fleet" is the fleet the pointer names while it is on and the session owns it, not the lowest folder number: `new_home` reuses a freed low number, so a later fleet can hold a lower one (lead's ruling).
Ruling: [scope] `set_off` hands the pointer on, because with the pointer kept on the first fleet a plain `sl fleet off` there would leave the session without a pointer while its second fleet is on; today the pointer is already on the second (lead's ruling).
Ruling: [scope] `backlog_run._repoint` (B459) is removed, its scan moves into `fleet_state._hand_over`; the run end line says `; this session's fleet is <folder> now` instead of `again` (lead's ruling).
Ruling: [scope] `follow` takes its fallback while the pointed fleet holds a live lead, else a session moving from its second fleet's run into a worktree (#580) would lose that fleet (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  ON["fleet on: set_on(sd)"] --> PT["_point(sd, sid)"]
  FO["follow(sd, sid, fallback)"] --> PT
  PT -->|"pointer names no live fleet, or this one"| RM["remember: sessions/sid.fleet"]
  PT -->|"pointer names another live fleet"| KEEP["pointer stays"]
  OFF["fleet off: set_off(sd)"] --> HO["_hand_over(owner)"]
  HO -->|"pointer names no live fleet"| RM
  RE["backlog_run run end"] --> OFF
  RE --> SF["_session_fleet before and after"]
```

## File structure

- skills/subagent-driven-development/scripts/fleet_state.py: `_point`, `_hand_over`, their callers (T1).
- skills/subagent-driven-development/scripts/backlog_run.py: `_session_fleet` instead of `_repoint` (T1).
- docs/fleet.md: the pointer rule (T1).
- tests/scripts/test_fleet_pointer_1464.py: new tests (T1).
- tests/scripts/test_backlog_run_end_session_1459.py: the two `_repoint` tests follow the new rule (T1).

## Task graph

```mermaid
flowchart LR
  T1[pointer stays on the first live fleet]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 pointer stays on the first live fleet :t1, 0, 544s
```

critical path: T1 (9.1 min) · peak width 1 · predicted build 9.1 min · predicted total ≈ 26.5 min

## Pointer

### T1 pointer stays on the first live fleet · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/fleet_state.py, skills/subagent-driven-development/scripts/backlog_run.py, docs/fleet.md, tests/scripts/test_fleet_pointer_1464.py, tests/scripts/test_backlog_run_end_session_1459.py
**Components:** 2
**LOC owned:** 190
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 5 min (2 components, about 190 LOC, fast tests)
**Covers:** Design
**Consumes:** fleet_state.session_fleet(sid=None) -> Path | None, remember(sd, sid=None), pointer_path(sid) -> Path, path(sd) -> Path, claim(sid), locked(sd), load(sd) -> dict, _fleets() -> Path, _owned(d, sid) -> bool, _blocked(src, sd) -> bool (existing)
**Produces:** fleet_state._point(sd, sid) -> None · fleet_state._hand_over(sid: str) -> None · backlog_run._session_fleet() -> Path | None
  e.g. `_point(B, "s1")` with the pointer naming `fleets/s1` (on, owner s1) and `B/fleet.json` linking to `fleets/s1-2` -> the pointer still names `fleets/s1`; with `fleets/s1` off -> it names `fleets/s1-2`
  e.g. `_hand_over("s1")` with the pointer naming `fleets/s1` (off) and `fleets/s1-10`, `fleets/s1-9` on and owned by s1 -> the pointer names `fleets/s1-9`
**Review Focus:** state (which fleet the pointer names after each on, off and follow; two concurrent `fleet on`) and protocol (another session's fleet is never pointed at; no raise on an unwritable home): every test below
**Test code (contracts):** tests/scripts/test_fleet_pointer_1464.py with the real fleet_state; fixture, `run`, `home` and `same` as tests/scripts/test_fleet_session_folder_786.py has them (session `s1`). Helper `two(tmp_path)`: runs A and B, `set_on(A)`, a worker `L` `{"role": "lead", "state": "busy"}` saved into A's fleet, `set_on(B)`; B's fleet is `home("s1-2")`. "Pointer == X" means `fs.pointer_path("s1").read_text() == f"{X}\n"`.
- `test_second_fleet_on_keeps_the_pointer`: `two` -> pointer == `home()`; `fs.session_fleet("s1")` is `home()`; `fs.path(B)` is `home("s1-2") / "fleet.json"`.
- `test_a_later_follow_serves_the_first_fleet`: `two`, run C: `fs.follow(C, "s1")` is None and `C/fleet.json` does not exist; L set to `stopped`: `fs.follow(C, "s1")["home"] == str(home())`, `fs.path(C)` is `home() / "fleet.json"`, pointer == `home()`.
- `test_fleet_on_again_in_the_second_run_keeps_the_pointer`: `two`, L stopped, `set_on(B)` again -> pointer == `home()`, B still on `home("s1-2")`.
- `test_fleet_on_moves_a_pointer_to_no_live_fleet`: pointer file written to name `home("s1-7")` (no such folder), `set_on(A)` -> pointer == `home()`.
- `test_fleet_on_moves_a_pointer_from_the_run_folder_to_its_session_folder`: A holds a plain fleet file that is on and owned by s1, `fs.remember(A, "s1")`, `set_on(A)` -> pointer == `home()`.
- `test_off_of_the_first_fleet_hands_the_pointer_to_the_second`: `two`, `set_off(A)` -> pointer == `home("s1-2")`; `fs.follow(C, "s1")["home"] == str(home("s1-2"))`.
- `test_off_of_the_second_fleet_keeps_the_pointer`: `two`, `set_off(B)` -> pointer == `home()`.
- `test_off_hands_over_in_numeric_order`: A on; `fleets/s1-10` and `fleets/s1-9` saved on with `owner_session` s1; `set_off(A)` -> pointer == `home("s1-9")`.
- `test_off_never_hands_over_to_another_sessions_fleet`: A on; `fleets/s1-2` on with `owner_session` s2, `fleets/s1-3` off with owner s1; `set_off(A)` -> pointer text unchanged, `fs.session_fleet("s1")` is None.
- `test_off_by_another_session_repairs_the_owners_pointer`: `two`, then `SUPERLITE_SESSION_ID=s2`, `set_off(A)` -> s1's pointer == `home("s1-2")`; `fs.pointer_path("s2")` does not exist.
- `test_off_without_session_id`: session id unset, `set_on(A)`, `set_off(A)` -> `A/fleet.json` gone, no `*.fleet.lock` and no `*.fleet` file under `state.home() / "sessions"`.
- `test_off_survives_an_unwritable_home`: A on with pointer `home()`, `fleets/s1-2` on and owned; `fs.remember` patched to return None (as it does when the write fails) -> `set_off(A)` returns, A off; a second case: `state.home() / "sessions"` replaced by a plain file before `set_off(A)` -> returns, A off.
- `test_a_session_moving_from_the_second_run_keeps_its_fleet`: `two`, run W: `fs.follow(W, "s1", fallback=B)["home"] == str(home("s1-2"))`, W links there, pointer == `home()`; run V: `fs.follow(V, "s1", fallback=A)` is None (A's fleet holds the lead).
- `test_concurrent_fleet_on_keeps_the_first_claims_pointer`: the thread setup of `test_concurrent_set_on_takes_two_folders` (tests/scripts/test_fleet_claim_1311.py) -> pointer == the folder of A (`fs.path(A).parent`).
- `test_docs_1464`: docs/fleet.md contains `#1464`.
tests/scripts/test_backlog_run_end_session_1459.py: `test_run_end_points_the_session_back_at_its_live_fleet` and `test_repoint_keeps_a_pointer_it_did_not_cause` are replaced by:
- `test_run_end_of_the_second_run_keeps_the_session_on_the_first`: A on, A's lead W1 busy, B on (`home("s1-2")`) -> `end(B) == [HEAD + "fleet off (stopped workers cleared: 0)"]`; `fs.session_fleet("s1").resolve() == home()`; A on.
- `test_run_end_of_the_first_run_names_the_fleet_it_hands_over_to`: A on, W1 busy, B on, W1 stopped -> `end(A) == [HEAD + f"fleet off (stopped workers cleared: 1); this session's fleet is {home('s1-2')} now"]`.
- `test_run_end_repairs_a_pointer_an_older_version_moved`: A on, W1 busy, B on, `fs.remember(B, "s1")` -> `end(B) == [HEAD + f"fleet off (stopped workers cleared: 0); this session's fleet is {home()} now"]`.
**Steps:** 1 write the tests, 2 run: FAIL (keep the red summary line), 3 implement, 4 run both test files plus the files the Global constraints list: PASS
**Notes:** fleet_state: compile the folder name as `re.escape(sid) + r"(?:-(\d+))?"` with `fullmatch` and sort by `int(m.group(1) or 1)` (the deleted `_repoint` in backlog_run.py shows it); `_hand_over` is called after `set_off`'s `locked` block (order: claim, then locked). In `follow`, `_point(held, sid)` gets the folder `held`, whose `path` is its own fleet file. Update the module docstring (one clause: the pointer stays on the first fleet that is on, #1464) and the `set_on`/`set_off` complexity comments in the file's style; backlog_run: the module docstring's #1459 clause stays. `_session_fleet` wraps its whole body (import too) in try/except Exception -> None. docs/fleet.md: in the bullet that starts `- \`fleet on\` holds the session's claim lock`, after `the second takes \`<sid>-2\`` add sentences saying: the session's pointer (`sessions/<sid>.fleet`) stays on the first of its fleets that is on, so a second run's `fleet on` beside a live lead never redirects the session's later runs (#1464); `fleet off` of the pointed fleet hands the pointer to the session's next fleet that is on (lowest folder number); a session that moves from the run of such a second fleet into another run takes that fleet along while the first holds a live lead.

## Review Focus

- fleet pointer (state): after every order of on, off and follow the pointer names a live fleet of its session when one is in a session folder, and the one it named before while that stays on.
- fleet pointer (protocol): never another session's fleet; no raise when the superlite home cannot be written; no lock order but claim before locked.
**Probe entry:** none (library code under `sl fleet`; the cases are the named tests above)

## Self-review

Every Design bullet maps to T1; no placeholders; one task, so no shared files; the guard tests are named in the Global constraints.
