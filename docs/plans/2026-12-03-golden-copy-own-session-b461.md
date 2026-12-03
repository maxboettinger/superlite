# B461: a golden case's sealed copy runs under no session of main's (#1463)

**Goal:** every command a sealed golden clone runs through `golden_seal._run` / `_env` (backlog_run start and wait, fleet stop, git, the patch) carries no session id and no Claude process id of the caller, so the copy's sl calls never bind to main's session, never move main's fleet pointer and never claim main's session fleet.
**Architecture:** golden_seal.py only: `DROP_ENV` gains `SUPERLITE_SESSION_ID`, `CLAUDE_CODE_SESSION_ID` and `CLAUDE_PID`; `_env`'s comment names #1463. Tests in tests/scripts/test_golden_seal.py.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** docs/plans/2026-12-03-golden-copy-own-session-b461.md (this file, section Design; issue #1463).
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/golden_seal.py, tests/scripts/test_golden_seal.py. Never edit pyproject.toml (B416), commit_task.py (B457), agents/fixer-*.md (B460), docs/fleet.md or fleet_state.py (B462), state.py, fleet.py.
- The existing golden_seal tests stay green unchanged, the #1049 keychain pin `test_seal_leaves_the_gh_keychain_login_readable` included.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b461-golden-copy-own-session/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Issue #1463: `golden_seal._env` drops `SUPERLITE_STATE_DIR` and `SUPERLITE_FLEET_*` but keeps `SUPERLITE_SESSION_ID`, so the copy's sl calls share main's session binding, fleet pointer and session fleet. Asked: give the copy its own session id or none.
Research (R1, read from code): `state.session_id()` reads `SUPERLITE_SESSION_ID`, then `CLAUDE_CODE_SESSION_ID` (state.py:81-87), so dropping only the first leaves the fallback binding the copy to main's Claude session. `CLAUDE_PID` is recorded as `owner_pid` in a fleet file (`fleet_state.owner`, fleet_state.py:174-185) and as line 2 of a binding (state.py:549), so a copy's fleet would name main's Claude process as its owner. With no id: `bind`, `remember` and `follow` return None, `set_on` keeps a plain `<clone>/.superlite/fleet.json` with no `owner_session`, and nothing lands in the shared superlite home (SUPERLITE_HOME). A lead the copy spawns gets its own id from its own SessionStart hook (fleet_lead.lead_env sets no session variable).
Change: `DROP_ENV` adds `SUPERLITE_SESSION_ID`, `CLAUDE_CODE_SESSION_ID`, `CLAUDE_PID`. The comment at `_env` becomes: the caller's state folder, session id, Claude process id, tokens and stored gh login never reach the clone's tools (#1463).

Ruling: the copy runs with no session id rather than a fresh one, because a fresh id leaves `fleets/<id>/`, `sessions/<id>.fleet` and its lock in the shared superlite home, outside the clone, which `golden_seal.cleanup` would have to remove, while no id leaves nothing there (lead's ruling).
Ruling: `CLAUDE_CODE_SESSION_ID` and `CLAUDE_PID` are dropped with `SUPERLITE_SESSION_ID`, because the first is `session_id()`'s fallback and the second marks main's Claude process as the owner of the copy's fleet and binding (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  G["golden.py attempt"] --> R["golden_seal._run(cmd)"]
  R --> E["_env(): os.environ minus DROP_ENV and SUPERLITE_FLEET_*"]
  E --> C["clone: backlog_run start / wait, fleet stop, git"]
  C --> S["state.session_id() is None; fleet_state.owner() is {}"]
```

## File structure

- skills/subagent-driven-development/scripts/golden_seal.py: `DROP_ENV` and the `_env` comment (T1).
- tests/scripts/test_golden_seal.py: T1's tests.

## Task graph

```mermaid
flowchart LR
  T1[sealed copy drops main's session]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 sealed copy drops main's session :t1, 0, 378s
```

critical path: T1 (6.3 min) · peak width 1 · predicted build 6.3 min · predicted total ≈ 21.7 min

## Seal env

### T1 sealed copy drops main's session · Complexity 1 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/golden_seal.py, tests/scripts/test_golden_seal.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (1 component, about 60 LOC, fast tests)
**Covers:** Design
**Consumes:** golden_seal._run(cmd: list, cwd=None, timeout=None) -> tuple[int, str] (existing) · golden_seal._env() -> dict (existing) · state.session_id() -> str | None (existing) · fleet_state.owner() -> dict (existing)
**Produces:** golden_seal.DROP_ENV: tuple[str, ...] holding "SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PID" besides today's names
  e.g. with SUPERLITE_SESSION_ID=main-sid, CLAUDE_CODE_SESSION_ID=main-cc, CLAUDE_PID=4242 and KEEP_ME=1 in os.environ, `_env()` has none of the three keys and KEEP_ME == "1"
**Review Focus:** state: `test_run_env_drops_main_session`, `test_clone_tools_see_no_session_of_main`; the existing golden_seal tests unchanged
**Test code (contracts):** in tests/scripts/test_golden_seal.py, after `test_run_env_has_no_gh_login`, under a `# (#1463)` comment:
- `test_run_env_drops_main_session(monkeypatch, tmp_path)`: setenv SUPERLITE_SESSION_ID=main-sid, CLAUDE_CODE_SESSION_ID=main-cc, CLAUDE_PID=4242, KEEP_ME=1; fake `gs.subprocess.run` capturing `kw["env"]` as `test_run_env_drops_caller_state` does; `gs._run(["true"], cwd=tmp_path)` -> none of the three keys in the captured env, `seen["KEEP_ME"] == "1"`.
- `test_clone_tools_see_no_session_of_main(monkeypatch, tmp_path)`: the issue's behaviour through a real subprocess: setenv the same three variables; `rc, out = gs._run([sys.executable, "-c", code], cwd=tmp_path)` where `code` inserts `str(SCRIPTS)` into `sys.path`, imports `state` and `fleet_state` and prints `json.dumps({"sid": state.session_id(), "owner": fleet_state.owner()})`; assert `rc == 0` and `json.loads(out.splitlines()[-1]) == {"sid": None, "owner": {}}`. Before the fix it gives `{"sid": "main-sid", "owner": {"owner_session": "main-sid", "owner_pid": 4242}}`.
**Steps:** 1 write both tests, 2 run them: FAIL, 3 extend `DROP_ENV` and the `_env` comment, 4 run tests/scripts/test_golden_seal.py whole: PASS
**Notes:** keep `DROP_ENV` one tuple on one line; append the three names after `"GH_CONFIG_DIR"`. The `_env` comment (golden_seal.py:37) reads `# the caller's state folder, session id, Claude process id, tokens and stored gh login never reach the clone's tools (#1463) | O(env)`. Keep the `# O(...)` suffixes the file uses on every line you write.

## Review Focus

- seal env (state): no session id and no Claude process id of the caller reach any command the clone runs; every other variable still passes (KEEP_ME); the gh seal (#1041, #1049) unchanged.
**Probe entry:** none (library code under `sl golden run`; the cases are the named tests above)

## Self-review

The Design maps to T1; no placeholders; one task, so no shared files; the existing golden_seal tests are the regression guard.
