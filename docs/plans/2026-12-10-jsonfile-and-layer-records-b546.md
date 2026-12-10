# Remaining jsonfile copies (#1772) and per-run test-layer run records (#1814)

**Goal:** every reader, atomic writer and lock copy #1772 names calls `jsonfile`; `scripts/layer_store.py` keeps one `running.json` record per run, so a run of the same layer elsewhere, or of changed files, never overwrites or removes the first run's record, and the #1696 join wait finds the right holder.
**Architecture:** `jsonfile.locked` gains `best_effort` (run the block unlocked when the lock file cannot be opened or locked). The sites swap their own temp-file-then-replace writer and flock code for `jsonfile.write_atomic` and `jsonfile.locked`, each keeping its file mode and folder behaviour. `layer_store` stores runs as `{layer: {"<pid>": record}}`; `scripts/test_layers.py` reads the records through `layer_store.runs`.
**Tech stack:** Python 3.10+ stdlib, pytest (through `sl run_tests`).
**Spec:** this file, section Design; issues #1772 and #1814.
**Detail:** contracts
**Coverage:** off (two follow-ups that move existing flows; no new subsystem)
**Target-min:** 11
**Wave0:** none

Global constraints:
- Every new or changed code line keeps the trailing `# O(...)` complexity comment the file's lines carry; `uv run ruff check` and `uv run ty check` stay clean on the changed files.
- Keep each site's file mode and folder behaviour (B485 ruling): a former `tempfile.mkstemp` writer passes `mode=0o600`; a site that did not create the folder passes `mkdir=False`; a site that created it drops its own `mkdir` line and uses the default. Remove an import (`tempfile`, `fcntl`, `os`, `json`) only when nothing else in the file uses it.
- Verify with `/Users/max/github/superlite/skills/subagent-driven-development/scripts/sl run_tests --fast <the task's test files and the existing test files of the modules it changes> --task Tn`; never the whole suite.
- Standing note from main (sl backlog note): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b546-jsonfile-and-layer-records/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

Ruling: `jsonfile.locked(path, *, best_effort=False)` is the one lock helper; layer_store's `_lock` and telemetry's rotate lock pass `best_effort=True`, since both ran unlocked when the lock was unavailable (because a second copy of that fallback is what #1772 removes) - cost if wrong: one keyword.
Ruling: `layer_store` appends `skills/subagent-driven-development/scripts` to `sys.path` (append, not insert, so it never shadows a module of `scripts/`) - cost if wrong: none.
Ruling: run records are keyed by pid under the layer, `{"unit": {"4242": {"pid": 4242, "digest": "ab12"}}}`; `running.json` is written without `sort_keys`, so the newest record is last; a legacy flat record (`{"unit": {"pid": 7, "digest": "d"}}`) reads as one run (because one process runs a layer once at a time, and the #630 background run has its own pid) - cost if wrong: a key change.
Ruling: `start_run` drops the layer's records that carry no `wait` and whose pid is dead (a run killed before its `finally`); a `wait` record stays until the resume that used it ends it - cost if wrong: a few stale records.
Ruling: two runs of different hashes in one checkout still both run, as docs/testing.md says ("a layer file changed since the first run started, starts a new run"); per-run records fix the case the issue names, where another checkout's record hid the first run from the join wait - cost if wrong: a follow-up for same-checkout serialisation.
Ruling: B546 also edits files outside its list that no started batch holds: telemetry.py, ship_lock.py, suite_time.py, run_config.py, opinion_results.py, golden.py, scripts/test_layers.py and docs/tools.md; docs/testing.md stays unchanged because the running batch B547 holds it (a Follow-up line) - cost if wrong: none.
LAYERS: unit

```mermaid
flowchart LR
  J["jsonfile: read_object, write_atomic, locked(best_effort)"]
  LS["layer_store: runs, start_run, pending, end_run, running"]
  TL["test_layers cmd_run: pending_wait, live_holder, holds_run"]
  SITES["ship_lock, suite_time, run_config, opinion_results, golden, plan_tools, testcmd, telemetry"]
  SITES --> J
  LS --> J
  TL --> LS
  LS --> RJ[("running.json: layer, pid, record")]
```

## Design

**#1772.** Each named site replaces its own copy with the jsonfile call below; text, mode and folder behaviour stay byte-identical.

| Site | Today | After |
|---|---|---|
| ship_lock._write | mkstemp, json.dump | `write_atomic(p, json.dumps(obj), mode=0o600, mkdir=False)` |
| suite_time.record trim | mkstemp, unlink on OSError | `write_atomic(p, text, mode=0o600, mkdir=False)` inside the existing `except OSError: return True` |
| run_config.write_active | `<name>.<pid>.tmp`, mkdir | `write_atomic(dest, json.dumps(cfg, indent=1, sort_keys=True))` |
| opinion_results._save | `<name>.<pid>.tmp`, no mkdir | `write_atomic(p, json.dumps(data, indent=1, ensure_ascii=False) + "\n", mkdir=False)` |
| golden.py about line 504 | `<dest>.tmp`, mkdir | `write_atomic(dest, json.dumps(row) + "\n")` |
| plan_tools.record_sent | flock (ImportError: unlocked), `sent.json.<pid>.tmp` | `with jsonfile.locked(sl_dir / "sent.json.lock"):` then `write_atomic(out, text, mkdir=False)` |
| testcmd.record_seed | `<name>.tmp` bytes | `write_atomic(dst, src.read_bytes(), mkdir=False)` |
| telemetry._rotate | flock, (ImportError, OSError): unlocked | `with jsonfile.locked(d / "rotate.lock", best_effort=True):` |
| layer_store read_json, write_json, _locked | own copies | `read_object`; `write_atomic(..., mode=0o600)`; `_lock` = mkdir (OSError ignored) + `locked(..., best_effort=True)` |

**#1814.** `running.json` holds `{layer: {"<pid>": {"pid", "digest", "wait"?}}}`. `start_run` adds or replaces its own pid's record (moved to the end), `end_run(store, layer, pid=None)` removes only the record of `pid` (default `os.getpid()`) and the layer key once it is empty. `runs` lists a layer's records oldest first; `pending` returns the newest one, or the newest whose digest matches. `running` is true when any record holds the digest and a live pid. In `test_layers.py`, `live_holder` takes the oldest live record with the same digest and no `wait`; `holds_run` checks that the pid's own record is still there; a resumed unit run ends the record it resumed once its command returns.

## Task graph

```mermaid
flowchart LR
  T1[jsonfile best_effort and telemetry]
  T2[layer_store onto jsonfile, per-run records]
  T3[test_layers reads per-run records]
  T4[plan_tools and testcmd writers]
  T5[five writers onto write_atomic]
  %% taskgraph
  T1 --> T2
  T2 --> T3
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T5 ship_lock suite_time run_config opini :t5, 0, 672s
  T3 test_layers reads per-run records :t3, 1259, 458s
  section lane 2
  T1 jsonfile.locked best_effort telemetry :t1, 0, 622s
  T2 layer_store onto jsonfile per-run rec :t2, 622, 637s
  section lane 3
  T4 plan_tools.record_sent and testcmd.re :t4, 0, 612s
```

critical path: T1 → T2 → T3 (28.6 min) · peak width 3 · predicted build 28.6 min · predicted total ≈ 50.0 min (target ✗ 11.0)

## Package: jsonfile and its callers

**Probe entry:** none (library helpers with file side effects; the named tests cover them)

### T1 jsonfile.locked best_effort, telemetry rotate lock · Complexity 2 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/jsonfile.py, skills/subagent-driven-development/scripts/telemetry.py, tests/scripts/test_jsonfile_best_effort_1772.py, docs/tools.md
**Components:** 2
**LOC owned:** 90
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 2 min (2 components, about 90 LOC, fast tests)
**Consumes:** jsonfile.locked(path: str | Path) -> Generator[None] (existing)
**Produces:** jsonfile.locked(path: str | Path, *, best_effort: bool = False) -> Generator[None]
  e.g. `with jsonfile.locked(tmp / "missing-dir" / "x.lock", best_effort=True): ran = True` -> the block runs, no file is created, no error
  e.g. `with jsonfile.locked(tmp / "missing-dir" / "x.lock"): ...` -> raises FileNotFoundError, the block never runs
**Review Focus:** `test_best_effort_runs_block_when_open_fails`; `test_best_effort_runs_block_when_lock_raises` (monkeypatch `jsonfile._lock` to raise OSError: block runs once, file closed); `test_strict_lock_still_raises`; `test_block_exception_propagates_under_best_effort` (a ValueError raised in the block is raised once, not swallowed, and the block does not run twice); `test_rotate_uses_jsonfile_lock_best_effort` (spy on `jsonfile.locked`: called once with `<home>/telemetry/rotate.lock` and `best_effort=True`; the rotation still renames `<log>` to `<log>.1`); `test_rotate_runs_when_lock_unavailable` (monkeypatch `jsonfile._lock` to raise OSError: rotation still happens)
**Test code (contracts):** names and outcomes in Review Focus; reach `telemetry._rotate` with a log file at or over `telemetry.MAX_BYTES` in a tmp home, as tests/scripts/test_telemetry*.py do.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS (with the existing tests/scripts/test_jsonfile_*_1523.py and tests/scripts/test_telemetry*.py), 5 docs.
**Notes:** Body exceptions must not be caught by the fallback: open and lock inside `try`, yield outside it. On Windows `_lock` keeps its retry loop. telemetry drops its `import fcntl` branch and the `lock` variable; `d.mkdir` stays where it is. docs/tools.md `jsonfile` row: add "or run the block unlocked when the lock file is unavailable (`best_effort=True`)".

### T4 plan_tools.record_sent and testcmd.record_seed onto jsonfile · Complexity 1 (O-1) · Est. context 26k
**Owns:** tests/scripts/test_jsonfile_sites_b546.py, skills/subagent-driven-development/scripts/plan_tools.py, skills/subagent-driven-development/scripts/testcmd.py
**Components:** 2
**LOC owned:** 70
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Est. time:** 1.5 min (2 components, about 70 LOC, fast tests)
**Consumes:** jsonfile.write_atomic(path: str | Path, data: str | bytes, *, mode: int = 0o666, mkdir: bool = True) -> None (existing) · jsonfile.locked(path: str | Path) -> Generator[None] (existing)
**Produces:** none (internal call-site swaps; public signatures unchanged)
**Review Focus:** `test_record_sent_locks_and_writes_through_jsonfile`: spy `jsonfile.locked` and `jsonfile.write_atomic`; `plan_tools.record_sent(sd, plan, ["T1"])` calls `locked(sd / "sent.json.lock")` once and `write_atomic(sd / "sent.json", <text>, mkdir=False)` once; the file equals `json.dumps({...}, indent=1) + "\n"` and merges an earlier record; `test_record_seed_writes_bytes_through_jsonfile`: `testcmd.record_seed(wt)` calls `write_atomic(wt / testcmd.SEEDED, <bytes of the config>, mkdir=False)`, the copy is byte-identical and no `*.tmp` file is left
**Test code (contracts):** spy as `record()` in tests/scripts/test_jsonfile_writers_1523.py does (wrap the real function, keep its effect); a plan file for record_sent as tests/scripts/test_jsonfile_readers_1523.py `test_plan_tools_sent_records_use_read_object` builds one.
**Steps:** 1 failing tests, 2 run: FAIL, 3 swap the two sites as the Design table says, 4 run: PASS with tests/scripts/test_testcmd_seed_638.py and the plan_tools sent tests (`grep -l record_sent tests/scripts`).

### T5 ship_lock, suite_time, run_config, opinion_results, golden onto write_atomic · Complexity 2 (O-1) · Est. context 34k
**Owns:** tests/scripts/test_jsonfile_writers_b546.py, skills/subagent-driven-development/scripts/ship_lock.py, skills/subagent-driven-development/scripts/suite_time.py, skills/subagent-driven-development/scripts/run_config.py, skills/subagent-driven-development/scripts/opinion_results.py, skills/subagent-driven-development/scripts/golden.py
**Components:** 3
**LOC owned:** 120
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 2.5 min (3 components, about 120 LOC, fast tests)
**Consumes:** jsonfile.write_atomic(path: str | Path, data: str | bytes, *, mode: int = 0o666, mkdir: bool = True) -> None (existing)
**Produces:** none (internal call-site swaps; public signatures unchanged)
**Review Focus:** one spy test per site asserting the keyword arguments of the Design table and the same file text: `test_ship_lock_write_mode_0600_no_mkdir` (lock file mode 0o600), `test_suite_time_trim_mode_0600_keeps_last_rows` (write KEEP + SLACK + 1 rows: the file keeps the last KEEP rows, mode 0o600), `test_suite_time_trim_failure_keeps_row` (make write_atomic raise OSError: `record` returns True, the appended row stays, no temp file left), `test_run_config_write_active_same_text` (text `json.dumps(cfg, indent=1, sort_keys=True)`, no kwargs, missing folder created), `test_opinion_results_save_no_mkdir` (`mkdir=False`; a missing folder raises FileNotFoundError), `test_golden_row_written_atomically` (the row file equals `json.dumps(row) + "\n"`, no kwargs, no `.tmp` left; reach it through the code path tests/scripts/test_golden.py line 599 uses)
**Test code (contracts):** names and outcomes in Review Focus; spy as in tests/scripts/test_jsonfile_writers_1523.py.
**Steps:** 1 failing tests, 2 run: FAIL, 3 swap the five sites, 4 run: PASS with tests/scripts/test_ship_lock*.py, test_suite_time*.py, test_run_config*.py, test_opinion*.py and test_golden.py.
**Notes:** each module imports `jsonfile` as its sibling imports work today (ship_lock and suite_time insert their folder into sys.path; opinion_results imports `opinion_git`; check golden and run_config by running their tests).

## Package: test layers run records

**Probe entry:** none (cmd_run starts layer commands that spend quota; the named tests cover it)

### T2 layer_store onto jsonfile, per-run records · Complexity 3 (O-1) · Est. context 38k
**Owns:** scripts/layer_store.py, tests/scripts/test_layer_store.py
**Components:** 2
**LOC owned:** 150
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 3 min (2 components, about 150 LOC, fast tests)
**Consumes:** jsonfile.locked(path: str | Path, *, best_effort: bool = False) -> Generator[None] (T1) · jsonfile.read_object(path: str | Path) -> dict[str, Any] (existing) · jsonfile.write_atomic(path: str | Path, data: str | bytes, *, mode: int = 0o666, mkdir: bool = True) -> None (existing)
**Produces:** layer_store.runs(store: Path, layer: str) -> list[dict[str, Any]] · layer_store.start_run(store: Path, layer: str, digest: str, pid: int, wait: str | None = None) -> None · layer_store.pending(store: Path, layer: str, digest: str | None = None) -> dict[str, Any] · layer_store.end_run(store: Path, layer: str, pid: int | None = None) -> None · layer_store.running(store: Path, layer: str, digest: str) -> bool
  e.g. with live pids A then B: `start_run(s, "unit", "h1", A)`, `start_run(s, "unit", "h2", B)` -> `runs(s, "unit") == [{"pid": A, "digest": "h1"}, {"pid": B, "digest": "h2"}]`, running.json `{"unit": {"A": {...}, "B": {...}}}`
  e.g. then `pending(s, "unit") == {"pid": B, "digest": "h2"}`, `pending(s, "unit", "h1") == {"pid": A, "digest": "h1"}`, `pending(s, "tui") == {}`
  e.g. then `end_run(s, "unit", B)` -> `running(s, "unit", "h1") is True`; `end_run(s, "unit", A)` -> running.json `{}`
  e.g. legacy running.json `{"unit": {"pid": A, "digest": "d"}}` -> `runs(s, "unit") == [{"pid": A, "digest": "d"}]`, `running(s, "unit", "d") is True`
**Review Focus:** `test_second_run_keeps_first_record` (the issue: two live runs of one layer, other digests, both recorded); `test_end_run_removes_only_its_own_record`; `test_end_run_default_pid_is_this_process` (`start_run(s, "unit", "h", os.getpid())`, `end_run(s, "unit")` -> running.json `{}`); `test_start_run_drops_dead_records_without_wait` (a dead pid's record goes, a dead pid's `wait` record stays, the new record stays even with a dead pid); `test_legacy_flat_record_reads_as_one_run` (also: the next `start_run` rewrites it into the keyed shape); `test_running_json_keeps_insertion_order` (pids 30 then 4 live-patched: `runs` order 30, 4); `test_store_and_lock_go_through_jsonfile` (spy: `read_json` calls `read_object`, `write_json` calls `write_atomic(..., mode=0o600)`, `_lock` calls `locked(<dir>/test-layers.lock, best_effort=True)`); `test_lock_unavailable_still_records` (the lock path is a folder: `start_run` still writes the record)
**Test code (contracts):** names and outcomes in Review Focus; live pids come from `os.getpid()` and a `subprocess.Popen(["sleep", "60"])` killed after; a dead pid from a reaped child, as `test_running_dead_pid` does. Existing tests in the file stay and pass.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS with tests/scripts/test_test_layers_resume_630.py, tests/scripts/test_test_layers_evals_wait_1696.py and tests/scripts/test_test_layers.py.
**Notes:** `read_json` and `write_json` keep their names (test_layers.py calls `read_json`); `_locked` and `tempfile` go (no caller outside the file). running.json is written with `json.dumps(lock, indent=1)` (no sort_keys) through `write_atomic(..., mode=0o600)`; test-layers.json keeps `sort_keys=True`. A record whose pid is not an int above 0 (or is a bool) never counts as running. Records are read only from dict values that are dicts.

### T3 test_layers reads per-run records · Complexity 3 (O-1) · Est. context 40k
**Owns:** scripts/test_layers.py, tests/scripts/test_test_layers_run_records_1814.py, tests/scripts/test_layer_stamp_untracked_396.py, tests/scripts/test_run_tests_unit_stamp.py
**Components:** 2
**LOC owned:** 150
**Tests:** slow
**Model:** sonnet
**Kind:** design
**Est. time:** 3 min (2 components, about 130 LOC, slow tests)
**Consumes:** layer_store.runs(store: Path, layer: str) -> list[dict[str, Any]] (T2) · layer_store.end_run(store: Path, layer: str, pid: int | None = None) -> None (T2) · layer_store.start_run(store: Path, layer: str, digest: str, pid: int, wait: str | None = None) -> None (T2)
**Produces:** test_layers.pending_wait(state: Path, layer: str, before: str) -> dict[str, Any] | None · test_layers.live_holder(state: Path, layer: str, before: str) -> int | None · test_layers.holds_run(state: Path, layer: str, before: str, pid: int) -> bool
**Review Focus:** `test_join_finds_holder_after_another_checkouts_run` (the issue: first `run evals` A holds hash h; `layer_store.start_run(store, "evals", "other", <live sleeper pid>)` stands for another checkout; a second `run evals` waits on A, prints `evals: green (stamped by the run of pid A`, the count file has 1 line); `test_other_runs_end_keeps_the_holder` (A live; `start_run` then `end_run` of a sleeper pid with another digest; a second run with `--wait 1` exits 4 naming pid A); `test_resume_ends_the_resumed_record` (unit `wait` record of a dead pid whose summary exists, wait command `true <summary>`: `run unit` exits 0, stamps unit, and running.json is `{}` after); `test_run_record_sits_beside_another_runs_record` (a sleeper's unit record with another digest stays during and after `run unit --command-override unit=true`)
**Test code (contracts):** reuse `cli`, `repo`, `store_file` from test_test_layers and the `first`, `hold`, `joined`, `lines`, `procs` helpers of tests/scripts/test_test_layers_evals_wait_1696.py (import them; do not edit that file).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS with tests/scripts/test_test_layers*.py.
**Notes:** `pending_wait` returns the newest unit record with a str `wait`, `digest == before`, and a live pid or an existing summary (`shlex.split(wait)[-1]`); `cmd_run` uses `rec["wait"]` where it used the string. `live_holder` scans `runs` oldest first. `cmd_run`'s `finally` calls `end_run(state, layer)` (its own record). A resumed record stays visible until the result is known: a still-running result with pid P records P (`start_run`, which replaces the same key when P is the resumed pid) and then ends the resumed record only when its pid differs; any other result ends the resumed record. Stale wait records (plan pass plan-1-astra-8): move the resumable test into `layer_store.resumable(rec: dict[str, Any]) -> bool` (a str `wait`, and a live pid or an existing `shlex.split(wait)[-1]` path); `pending_wait` uses it, and `layer_store.start_run` also drops a layer's `wait` record that is not resumable; this edits scripts/layer_store.py and tests/scripts/test_layer_store.py, which T2 owns: commit with `commit_task T3 --also` (the coordinator does). The fixtures in tests/scripts/test_layer_stamp_untracked_396.py (about line 25) and tests/scripts/test_run_tests_unit_stamp.py (about lines 39 and 152) copy `layer_store.py` and `test_layers.py` into a temp `scripts/`: copy `skills/subagent-driven-development/scripts/jsonfile.py` there too (layer_store imports it), and run both files. docs/testing.md is held by the running batch B547: leave it unchanged (the lead writes a follow-up). tests/scripts/test_test_layers.py `test_run_holds_lock_during_command` asserts the old shape (`["unit"]["digest"]`): the running batch B543 holds that file: do not edit it in this task; that one test stays red in your runs, name it in your report (the lead settles the edit, `[r["digest"] for r in data["unit"].values()] == [hash]`, with main).

## Review Focus

Package jsonfile and its callers: app type file I/O and concurrency; categories file (mode, folder creation, temp files left), state (lock held across read-modify-write, unlocked fallback never swallows a body exception). Package test layers run records: app type CLI and concurrency; categories state (records of other runs survive start and end, dead records pruned, legacy shape read), protocol (exit codes 0, 1, 4 and the join lines unchanged).

## Running-app checks

None: library and CLI changes, covered by the named tests.

## Self-review

Coverage: #1772's nine sites map to T1, T2, T4 and T5; #1814 maps to T2 and T3. Shapes: run records are one dict shape `{"pid", "digest", "wait"?}` in every task. T4 and T5 touch disjoint files and run beside T1.
Ruling: MISSED TARGET accepted: T1 -> T2 -> T3 is sequential (T2 locks through T1's `best_effort`, T3 reads T2's records); T4 and T5 run beside it.
