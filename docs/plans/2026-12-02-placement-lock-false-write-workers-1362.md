# B415: write workers may go remote under "lock": false (#1362)

**Goal:** with test-cmd.json `"lock": false`, `fleet_placement.choose` places an implementer, fixer or package reviewer on a remote machine when the first words of `test_file` and `setup` start there (`test` is left out of the probe); with no `test_file`, or when the probe misses on every remote that won on room, the worker stays local with today's `LOCK_LINE`; a remote write worker's full run is refused by `run_tests` with a message naming the lead.
**Architecture:** `fleet_placement.py` (the lock-false branch of `choose`, a `keys` parameter on `probe_words`), `run_tests.py` (one refusal helper called in `main` before any run), docs/fleet.md (the #1265 bullet), two test files.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issue #1362 ("Expected. With "lock": false a write worker may be placed remotely when the commands a write worker runs can start there: probe the first word of test_file and setup (as today) and leave test out of the probe when lock is false. When test_file is absent, or is itself the wrapper and the probe fails, the worker stays local with today's placement: line. A worker-side full run on the remote machine (where test cannot start) must stay refused with a message that names the lead as the one who runs it.")
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/fleet_placement.py, tests/scripts/test_fleet_placement_testcmd_1265.py, docs/fleet.md (T1); skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_remote_full_1362.py (new) (T2); this plan. Never edit any other file (another batch holds tests/scripts/test_batch_cost_680.py and pyproject.toml). An existing test that breaks is reported, not edited.
- Every code line in `skills/subagent-driven-development/scripts/*.py` carries the trailing `# O(...)` complexity comment the existing lines carry; stdlib only; `uv run ty check` stays clean.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b415-placement-lock-false-write-workers/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Today `choose` returns None for every write role as soon as test-cmd.json sets `"lock": false` (fleet_placement.py:454), before room or probe, so this repository's write workers never leave the main machine although their `test_file` (`uv run ...`) runs anywhere.

Ruling: under `"lock": false` the probed keys are `LOCK_KEYS = ("test_file", "setup")`; `test` is left out, since a write worker runs `test_file` (`--fast`, `--task`) and `setup`, and the full suite is the lead's (lead's ruling, the issue's Expected).
Ruling: under `"lock": false` a `test_file` that is missing, not a string, or blank keeps the write worker local before room is read, with `LOCK_LINE` unchanged and no probe, since `--fast` then runs `test` itself (lead's ruling).
Ruling: under `"lock": false`, when one or more remotes won on room and every one was skipped by the probe, `choose` prints the per-machine `skips` lines as today, then `LOCK_LINE`, and returns None; when no remote won on room it returns None with no line, as with lock true (lead's ruling: "the existing line" of the issue is `LOCK_LINE`).
Ruling: `LOCK_LINE`'s text stays byte-identical (the issue asks for today's line).
Ruling: the remote marker for the refusal is `SUPERLITE_REMOTE_SNAPSHOT`, which fleet_remote_worker.spawn sets only for a remote write worker (fleet_remote_worker.py:245); run_tests refuses only under `"lock": false` (with lock true placement probed `test` there, so a full run can start) and never for a task's `**Tests:** cmd=` (lead's ruling).
Ruling: the refusal covers every run that runs test-cmd.json's `test`: label `full` (no flag, `--full`, `--task Tn --full`) and a `--fast` run whose paths were dropped so the whole command runs (`whole`); `--base-skips` is not covered (no worker runs it) (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  A["choose(sd, role, project)"] --> B{"write role?"}
  B -- no --> S["room scoring, no probe"]
  B -- yes --> C{"lock is false?"}
  C -- no --> W1["words: test, test_file, setup"]
  C -- yes --> D{"test_file a non-blank str?"}
  D -- no --> L["LOCK_LINE, None"]
  D -- yes --> W2["words: test_file, setup"]
  W1 --> P["candidates best first, probe each"]
  W2 --> P
  P -- found --> R["label"]
  P -- all skipped, lock false --> L
  RT["run_tests on remote write worker"] --> Q{"lock false and full or whole?"}
  Q -- yes --> X["exit 2: the lead runs the full suite"]
```

## File structure

- skills/subagent-driven-development/scripts/fleet_placement.py: `LOCK_KEYS`, `probe_words(..., keys=PROBE_KEYS)`, the lock-false branch of `choose`, docstring (T1).
- tests/scripts/test_fleet_placement_testcmd_1265.py: T1's tests (extended).
- docs/fleet.md: the #1265 bullet rewritten (T1).
- skills/subagent-driven-development/scripts/run_tests.py: `REMOTE_FULL`, `remote_full_refusal`, one call in `main`, docstring sentence (T2).
- tests/scripts/test_run_tests_remote_full_1362.py: T2's tests (new).

## Task graph

```mermaid
flowchart LR
  T1[placement under lock false]
  T2[remote full-run refusal]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 placement under lock false :t1, 0, 343s
  section lane 2
  T2 remote full-run refusal :t2, 0, 301s
```

critical path: T1 (5.7 min) · peak width 2 · predicted build 5.7 min · predicted total ≈ 16.2 min

## fleet_placement

**Probe entry:** `fleet_placement.choose(sd, "implementer", proj, now=1.0)` with the `env` fixture of tests/scripts/test_fleet_placement.py and a stubbed `fp._probe_remote`.

### T1 placement under lock false · Complexity 4 · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/fleet_placement.py, tests/scripts/test_fleet_placement_testcmd_1265.py, docs/fleet.md
**Components:** 2
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 3 min (2 components, about 110 LOC, fast tests)
**Consumes:** none
**Produces:** fleet_placement.LOCK_KEYS: tuple · fleet_placement.probe_words(sd, project, keys=PROBE_KEYS) -> list[str]
  e.g. probe_words(sd, proj, keys=("test_file", "setup")) with `{"test": "maxapp remote x", "test_file": "uv run pytest {files}"}` -> ["uv"]
  e.g. probe_words(sd, proj) with the same file -> ["maxapp", "uv"]
**Review Focus:** regression: lock true or missing probes test, test_file and setup exactly as before; research and final-reviewer unchanged; state: the probe.json cache keys on the word list, so a lock-false list (no `maxapp`) never reuses a lock-true answer; error-path: `choose` never raises
**Test code (contracts):** in tests/scripts/test_fleet_placement_testcmd_1265.py, with the file's `env`, `workers`, `_cmd`, `_fake` helpers (`workers(env, None, None, None, None, None)` makes `box` win):
- keep `test_lock_false_keeps_write_roles_local` and `test_lock_false_other_roles_still_placed` as they are (no test_file: local, LOCK_LINE, no probe).
- `test_lock_false_probes_test_file_only[implementer|fixer|package-reviewer]`: `{"test": "maxapp remote x", "test_file": "uv run pytest {files}", "lock": False}`, fake returns [] -> `choose` == "box"; calls == [("box", ["uv"])]; `LOCK_LINE.format(role=role)` not in stderr.
- `test_lock_false_setup_probed`: same plus `"setup": "npm ci"` -> calls == [("box", ["npm", "uv"])].
- `test_lock_false_wrapper_test_file_stays_local`: `{"test": "maxapp remote x", "test_file": "maxapp remote y {files}", "lock": False}`, fake returns ["maxapp"] -> None; stderr holds `placement: implementer worker skips box: its test command cannot start there (command not found: maxapp) (#1265)` and, after it, `fp.LOCK_LINE.format(role="implementer")`.
- `test_lock_false_blank_test_file_stays_local[missing|""|"  "|list]`: test_file absent, `""`, `"  "`, `["uv"]` with lock False -> None; LOCK_LINE in stderr; no fake call.
- `test_lock_false_no_candidate_no_line`: lock False, test_file `uv run pytest {files}`, no `workers(...)` call (local wins on room) -> None; no fake call; LOCK_LINE not in stderr.
- `test_lock_false_relative_test_file_no_probe`: lock False, test_file `./scripts/t.sh {files}` -> "box"; no fake call.
- `test_probe_words_keys`: `{"test": "maxapp x", "test_file": "uv run {files}"}`: `probe_words(sd, proj, keys=fp.LOCK_KEYS)` == ["uv"]; `probe_words(sd, proj)` == ["maxapp", "uv"].
- `test_fleet_md_bullet`: change to: docs/fleet.md has exactly one line holding `(#1265)`, `"lock": false`, `probe.json` and `(#1362)`.
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_fleet_placement_testcmd_1265.py --task T1`), 3 implement as Notes say, 4 run: PASS, then also `tests/scripts/test_fleet_placement.py tests/scripts/test_fleet_placement_research_1111.py tests/scripts/test_fleet_placement_ignored_1177.py tests/scripts/test_fleet_placement_exclude_1096.py tests/scripts/test_fleet_placement_spawn.py --task T1`: PASS.
**Notes:**
- `LOCK_KEYS = ("test_file", "setup")` beside `PROBE_KEYS`, comment: the commands a write worker runs when test-cmd.json's `test` goes through another machine (#1362).
- `probe_words(sd, project, keys=PROBE_KEYS)`: loop over `keys` instead of `PROBE_KEYS`; nothing else changes.
- `choose`, the write-role block: `cfg = test_cmd(sd, project)`; `lock_off = cfg.get("lock") is False`; when `lock_off` and `cfg.get("test_file")` is not a str with non-blank text: print `LOCK_LINE.format(role=role)` to stderr, return None. Then `words = probe_words(sd, project, LOCK_KEYS if lock_off else PROBE_KEYS)`. In the candidate loop count each probe skip; after the loop, when `lock_off` and at least one candidate was skipped, print `LOCK_LINE.format(role=role)` before `return None`. Non-write roles: `lock_off = False`, `words = []`.
- Module docstring line 11: say a write worker under `"lock": false` is probed for `test_file` and `setup` only and stays local (LOCK_LINE) without a `test_file` or when every remote lacks a word (#1362); otherwise `test`, `test_file` and `setup` as before (#1265).
- docs/fleet.md: rewrite the one bullet that starts `- A write worker (implementer, fixer, package reviewer) stays here when` so it says: under test-cmd.json's `"lock": false` (its `test` runs through another machine) placement checks only the first words of `test_file` and `setup`, never `test`, since a write worker runs only those, and the lead runs the full suite (#1362); with no `test_file`, or when every remote that won on room lacks a word, the worker stays here with `placement: <role> worker stays local: ... (#1265)`; on such a remote `sl run_tests` refuses a full run with exit 2 and `run_tests: a full run does not start on this remote machine: ... the lead runs the full suite (#1362)`; then the bullet's existing text from `Otherwise, before placing one on a remote that won on room` to its end, unchanged (it keeps `probe.json`). Code spans in backticks, one line.

## run_tests

**Probe entry:** `run_tests.remote_full_refusal({"lock": False}, "full", False, None, env={"SUPERLITE_REMOTE_SNAPSHOT": "refs/x"})`.

### T2 remote full-run refusal · Complexity 3 · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_remote_full_1362.py
**Components:** 1
**LOC owned:** 100
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 3 min (1 component, about 100 LOC, fast tests)
**Consumes:** none
**Produces:** run_tests.REMOTE_FULL: str · run_tests.remote_full_refusal(spec: dict, label: str, whole: bool, tspec, env=None) -> str
  e.g. remote_full_refusal({"lock": False}, "full", False, None, env={"SUPERLITE_REMOTE_SNAPSHOT": "refs/x"}) -> REMOTE_FULL
  e.g. remote_full_refusal({"lock": False}, "fast", False, None, env={"SUPERLITE_REMOTE_SNAPSHOT": "refs/x"}) -> ""
**Review Focus:** regression: a local run (no `SUPERLITE_REMOTE_SNAPSHOT`), a lock-true run and every `--fast` run that runs `test_file` are untouched; error-path: the refusal is a usage error (exit 2, zero summary with the reason as `error`, no incident) before any setup, tree or test command runs
**Test code (contracts):** tests/scripts/test_run_tests_remote_full_1362.py, built like tests/scripts/test_run_tests_dropped_lock_714.py (subprocess `run_tests.py` in `tmp_path`, env without `SUPERLITE_*` plus `DISK_FREE` and `SUPERLITE_HOME`); test-cmd.json `{"language": "shell", "test": "sh all.sh", "test_file": "sh run.sh {files}", "lock": false}`, `all.sh` writes `all.ran` and echoes `3 passed`, `run.sh` echoes `$# passed`:
- `test_helper_cases`: `remote_full_refusal` with env `{"SUPERLITE_REMOTE_SNAPSHOT": "refs/x"}`: (`{"lock": False}`, "full", False, None) -> REMOTE_FULL; ("fast", True, None) -> REMOTE_FULL; ("fast", False, None) -> ""; (`{"lock": False}`, "full", False, tspec={"command": "x"}) -> ""; (`{"lock": True}`, "full") -> ""; (`{}`, "full") -> ""; env `{}` or `{"SUPERLITE_REMOTE_SNAPSHOT": ""}` -> "".
- `test_remote_full_refused[--full|no flag]`: env plus `SUPERLITE_REMOTE_SNAPSHOT=refs/superlite/x` -> exit 2; stderr holds `run_tests: ` + REMOTE_FULL; `all.ran` does not exist; `.superlite/test-summary.json` `error` == REMOTE_FULL.
- `test_remote_fast_runs`: same env, `--fast t1.sh` (an existing file) -> exit 0, `1 passed`, not refused.
- `test_local_full_runs`: no `SUPERLITE_REMOTE_SNAPSHOT`, `--full` -> exit 0, `all.ran` exists.
- `test_remote_lock_true_full_runs`: test-cmd.json without `lock`, remote env, `--full` -> exit 0, `all.ran` exists.
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_run_tests_remote_full_1362.py --task T2`), 3 implement as Notes say, 4 run: PASS, then also `tests/scripts/test_run_tests_dropped_lock_714.py tests/scripts/test_run_tests_lock_key_630.py tests/scripts/test_run_tests_fleet_env.py tests/scripts/test_run_tests_command_1266.py --task T2`: PASS.
**Notes:**
- `REMOTE_FULL = 'a full run does not start on this remote machine: test-cmd.json sets "lock": false, so its test command runs through another machine; run --fast PATHS (with --task Tn) here, and the lead runs the full suite (#1362)'`.
- `remote_full_refusal(spec, label, whole, tspec, env=None)`: `env = os.environ if env is None else env`; return REMOTE_FULL when `env.get("SUPERLITE_REMOTE_SNAPSHOT")` is non-empty, `spec.get("lock") is False`, `tspec` is None and (`label == "full"` or `whole`); else "".
- In `main`, right after the line that sets `whole = bool(DROPPED) and ...` (before the `stamp_hit` block): `refusal = remote_full_refusal(spec, label, whole, tspec)`; when non-empty `return usage_error(a, label, refusal)`. Check that `spec` carries test-cmd.json's `lock` there (testcmd sets `spec["lock"]`); if it does not, read it the way `full_run_gate`'s `spec.get("lock", True)` call does.
- One docstring sentence near the `"lock": false` lines at the top: a remote write worker (`SUPERLITE_REMOTE_SNAPSHOT` set) whose test-cmd.json sets `"lock": false` gets exit 2 for a full run, since the lead runs the full suite (#1362).

## Review Focus

- fleet_placement (library): categories regression, state, error-path. Cases: T1's Review Focus.
- run_tests (CLI): categories regression, error-path. Cases: T2's Review Focus.

## Self-review

Coverage: #1362's three Expected sentences: the lock-false probe of test_file and setup (T1), stays local with LOCK_LINE without test_file or on a probe miss (T1), the remote full-run refusal naming the lead (T2); the docs/fleet.md bullet (T1). The issue's Check (one real remote implementer run) is the build's own T1 dispatch on a saved remote. No placeholders. No edges; T1 and T2 share no file.
