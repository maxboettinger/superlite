# B485: one JSON object reader, one atomic writer and one lock helper shared across scripts (#1523)

**Goal:** replace the copied "read a JSON object, {} when unreadable" bodies, the copied "temp file in the same folder, then os.replace" writers and the copied "open <name>.lock, flock LOCK_EX" blocks in skills/subagent-driven-development/scripts with three helpers in one new stdlib module, keeping every site's behaviour.
**Architecture:** new `skills/subagent-driven-development/scripts/jsonfile.py` holds `read_object`, `write_atomic`, `locked` and the portable `_lock`/`_unlock` pair moved from incident.py (main's ruling: the shared lock lives in jsonfile.py; incident.py's batch has shipped, so incident.py moves onto it here). Each site calls the helper and passes its own difference as a keyword (`errors=`, `mode=`, `mkdir=`). jsonfile.py imports only the standard library, so no import cycle is possible and every script can import it.
**Tech stack:** Python 3.10+ stdlib, pytest through `sl run_tests`.
**Spec:** docs/plans/2026-12-09-shared-json-and-flock-helpers-b485.md (this file, section Design); issue #1523.
**Detail:** contracts
**Wave0:** none
**Coverage:** off
**Edges:** hard

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/{jsonfile,accounts,autocommit,backlog_state,corrections,experiment,fleet,fleet_mcp,fleet_placement,fleet_remote,fleet_state,full_queue,mcp_check,run_archive,t3_registry,telemetry_export,testcmd,incident,opinion_records,plan_tools}.py, docs/tools.md, new test files under tests/scripts/, and the existing tests named in a task. Never edit run_tests.py, golden.py, golden_remote.py, release.py, fleet_roles.py, guard_judge.py, docs/fleet.md, docs/gates.md, docs/hooks.md, hooks/*, budget.py, findings.py (other batches hold them).
- Every new or changed code line in skills/subagent-driven-development/scripts/*.py keeps the trailing `# O(...)` complexity comment the existing lines carry; a new module starts with a docstring, then a `# Complexity notation:` header.
- A replaced private helper is deleted when no caller is left (grep the repo, tests, hooks, docs, .pi); a name a test or another module calls stays as a thin wrapper or alias: `run_tests.atomic_write`, `run_archive.read_manifest`, `fleet_state.save`, `full_queue.write`, `fleet.write_gh_seal`, `fleet_mcp.write_config`, `incident._lock`, `incident._unlock`, `opinion_records.locked`, `backlog_state.update`.
- Standing note from main (follow it): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b485-shared-json-and-flock-helpers/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

Research: .superlite/research/R1-answer.md (readers, writers) and R2-answer.md (locks) quote every site.

**read_object(path, *, errors="strict") -> dict:** `json.loads(Path(path).read_text(encoding="utf-8", errors=errors))`; `(OSError, ValueError, RecursionError)` and a non-dict give `{}`. Sites: autocommit.read_config, fleet_mcp._load, fleet_placement._json/_machine_cfg/_margin, fleet_remote.tree_argv, mcp_check._load, plan_tools._sent_records, run_archive.read_manifest, telemetry_export._json (`errors="replace"`), testcmd._read_map, accounts._load and the read inside accounts._remember.
Ruling: every reader now also maps RecursionError to {} (only autocommit did): a too-deeply nested file is unreadable like a corrupt one, and the other sites crashed on it.
Ruling: mcp_check._load and run_archive.read_manifest read UTF-8 instead of the locale encoding; both files are written by `json.dumps` with ensure_ascii, so the bytes are ASCII and the result is the same.
Ruling: [scope] backlog_cap._read_json stays as it is: it returns why the file is unusable ("missing" or "machine.json unreadable"), which read_object drops; the issue named it as a copy.

**write_atomic(path, data: str | bytes, *, mode=0o666, mkdir=True) -> None:** mkdir the parent when `mkdir`; create `.<name>.<pid>.<8 hex>.tmp` in the same folder with `os.open(O_WRONLY|O_CREAT|O_EXCL|O_BINARY when present, mode)` (the umask applies, as for `open`); write str as UTF-8; `os.replace`; on any BaseException after the create, unlink the temp file and re-raise. JSON formatting (indent, sort_keys, trailing newline) stays at each site.
Ruling: the sites that used `tempfile.mkstemp` keep their 0600 file mode by passing `mode=0o600` (fleet_state.save, fleet_placement._write, full_queue.write, corrections._write, accounts._remember, t3_registry._atomic); the `write_text` sites keep the default (0666 less the umask). Sites with no mkdir today pass `mkdir=False` (fleet_placement._write, full_queue.write, fleet.write_gh_seal, t3_registry._atomic).
Ruling: every site now removes its temp file on any failure (full_queue and accounts removed it only on OSError, the write_text sites never), and the temp name always carries pid and a random part (backlog_state used a fixed `<name>.tmp` under its lock).

**locked(path) -> ContextManager[None]:** `with open(path, "a") as f: _lock(f); try: yield; finally: _unlock(f)`. No mkdir, no OSError catch (callers keep theirs). `_lock`/`_unlock` move from incident.py unchanged (msvcrt on `os.name == "nt"`, chosen at import; fcntl elsewhere); incident.py re-imports both names, so `incident._lock` patches in test_budget_pause.py and test_findings_screen.py and the callers budget.py and findings.py keep working. jsonfile.py builds no Path at import time (test_opinion_records.py WINDOWS_CLI imports incident with `os.name = "nt"`).
Sites: accounts._remember, backlog_state.update, fleet_placement._lock (`room-skip.json.lock`), opinion_records.locked (`opinions/lock`), experiment.py's claim lock; incident.append keeps locking the log itself through `_lock`/`_unlock` ("ab+" plus fsync is not the .lock pattern). fleet_state.locked, fleet_state.claim and full_queue.guarded stay as they are (the issue: they add behaviour).

## Main diagram

```mermaid
flowchart LR
  J[jsonfile.py: read_object, write_atomic, locked, _lock, _unlock]
  R[readers: autocommit, telemetry_export, testcmd, run_archive, plan_tools] --> J
  M[fleet_mcp, mcp_check, fleet] --> J
  P[fleet_placement, fleet_remote] --> J
  W[writers: fleet_state, full_queue, corrections, t3_registry] --> J
  L[locks: incident, opinion_records, accounts, backlog_state, experiment] --> J
```

## File structure

- skills/subagent-driven-development/scripts/jsonfile.py: the three helpers and the portable lock pair (new).
- tests/scripts/test_jsonfile_1523.py: their contract tests (new).
- Each other script: its site calls the helper; tests per task below.

## Task graph

```mermaid
flowchart LR
  T1[jsonfile module]
  T2[reader sites]
  T3[mcp and seal sites]
  T4[placement sites]
  T5[writer sites]
  T6[lock sites]
  %% taskgraph
  T1 --> T2
  T1 --> T3
  T1 --> T4
  T1 --> T5
  T1 --> T6
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 jsonfile module :t1, 0, 947s
  T6 lock sites :t6, 947, 985s
  section lane 2
  T2 reader sites :t2, 947, 980s
  section lane 3
  T5 writer sites :t5, 947, 980s
  section lane 4
  T3 mcp and seal sites :t3, 947, 977s
  section lane 5
  T4 placement sites :t4, 947, 977s
```

critical path: T1 → T6 (32.2 min) · peak width 5 · predicted build 32.2 min · predicted total ≈ 61.2 min

## Helpers

### T1 jsonfile module · Complexity 3 · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/jsonfile.py, skills/subagent-driven-development/scripts/incident.py, tests/scripts/test_jsonfile_1523.py, docs/tools.md
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 2.5 min (1 component, about 110 LOC, fast tests)
**Covers:** Design
**Consumes:** none (stdlib only)
**Produces:** jsonfile.read_object(path: str | Path, *, errors: str = "strict") -> dict[str, Any] · jsonfile.write_atomic(path: str | Path, data: str | bytes, *, mode: int = 0o666, mkdir: bool = True) -> None · jsonfile.locked(path: str | Path) -> Iterator[None] · jsonfile._lock(f: IO[Any]) -> None · jsonfile._unlock(f: IO[Any]) -> None
e.g. read_object(p) with p holding '{"a": 1}' -> {"a": 1}; holding '[1]' -> {}; missing -> {}; holding '{nope' -> {}; holding "[" * 100000 -> {}
e.g. read_object(p, errors="replace") with p holding b'{"a": "\xff"}' -> {"a": "�"}; same file with errors="strict" -> {}
e.g. write_atomic(tmp/"x"/"a.json", '{"a": 1}\n') -> None; tmp/"x" created, a.json reads '{"a": 1}\n', no other file in tmp/"x"; with mode=0o600 the file mode & 0o777 == 0o600
**Review Focus:** file: `test_read_object_missing_bad_list_deep_give_empty`, `test_read_object_errors_replace`, `test_write_atomic_creates_parent_and_leaves_no_temp`, `test_write_atomic_bytes_and_mode_0600`, `test_write_atomic_default_mode_follows_umask` (umask 0o022: mode 0o644), `test_write_atomic_mkdir_false_missing_parent_raises` (FileNotFoundError, no file created), `test_write_atomic_failure_removes_temp` (monkeypatch `jsonfile.os.replace` to raise OSError: raises, folder holds no `.tmp`), `test_locked_excludes_second_process` (a child process blocks on `locked(p)` while the test holds it: the child's start-to-acquire time >= 0.3 s after a 0.3 s hold), `test_locked_releases_on_exception` (an exception in the block propagates; a second `locked(p)` in the same process then enters), `test_incident_reexports_lock_pair` (`incident._lock is jsonfile._lock`).
**Steps:** 1 write the failing tests, 2 run: FAIL, 3 implement jsonfile.py and move `_lock`/`_unlock` (both platform branches, comments kept) from incident.py into it; in incident.py replace them with `from jsonfile import _lock, _unlock`, 4 run the new file plus tests/scripts/test_incident.py, test_budget_pause.py, test_findings_screen.py, test_opinion_records.py, test_min_python_compile_1354.py: PASS
**Notes:** Module docstring first (one line: what it holds, stdlib only), then `# Complexity notation:` with `k = bytes of the file`. `write_atomic` opens the temp file before its try block, so a failed create unlinks nothing. Add one docs/tools.md row next to the other `(library)` rows: `| \`jsonfile\` | Read a JSON object ({} when missing or unusable), replace a file atomically through a temp file in its folder, hold a lock file (library) |`.

## Sites

Each task below imports `jsonfile` the way its file imports its other siblings (after the file's `sys.path` insert when it has one, `# noqa: E402 | O(1)`), drops imports left unused (`fcntl`, `tempfile`, `contextlib`), and deletes a private helper whose callers are all replaced. Every site test patches the helper in the module under test with a recording wrapper that calls the real helper (`monkeypatch.setattr(mod.jsonfile, "read_object", rec)`), so it fails before the change and pins the site's keywords. Keep every existing test of the touched modules green unchanged.

### T2 reader sites · Complexity 2 · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/autocommit.py, skills/subagent-driven-development/scripts/telemetry_export.py, skills/subagent-driven-development/scripts/testcmd.py, skills/subagent-driven-development/scripts/run_archive.py, skills/subagent-driven-development/scripts/plan_tools.py, tests/scripts/test_jsonfile_readers_1523.py
**Components:** 2
**LOC owned:** 90
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 3 min (2 components, about 90 LOC, fast tests)
**Covers:** Design
**Consumes:** jsonfile.read_object(path: str | Path, *, errors: str = "strict") -> dict[str, Any] (T1)
**Produces:** none (call sites only)
**Review Focus:** file: `test_autocommit_read_config_uses_read_object` (read_config(root) with CONFIG holding '{"x": 1}' -> {"x": 1}; holding "[" * 100000 -> {}; the recorder saw `root/CONFIG`); `test_telemetry_export_reads_with_errors_replace` (the recorder saw `errors="replace"` for every read the export makes; a run file holding b'{"a": "\xff"}' still yields its object); `test_testcmd_read_map_uses_read_object`; `test_run_archive_read_manifest_uses_read_object` (name kept: `{nope`, `[1]` and a missing file give {}); `test_plan_tools_sent_records_use_read_object` (the sent.json read goes through the recorder).
**Steps:** 1 write the failing tests, 2 run: FAIL, 3 replace each body: autocommit.read_config returns `jsonfile.read_object(Path(root) / CONFIG)`; telemetry_export's `_json` callers call `jsonfile.read_object(p, errors="replace")` and `_json` goes; testcmd `_read_map` and plan_tools `_sent_records` read through `jsonfile.read_object` (delete each helper when its callers call jsonfile directly, else keep it one line); run_archive.read_manifest keeps its name and returns `jsonfile.read_object(...)`, 4 run the new file plus test_autocommit.py, test_telemetry_export_933.py, test_telemetry_export_935.py, test_testcmd_affected_847.py, test_run_archive_843.py, test_send_records_block_1315.py, test_lint_frozen_sent_1315.py: PASS
**Notes:** plan_tools.py: change only `_sent_records` (about line 3820) and its two callers; `record_sent`'s writer and lock stay (follow-up). run_archive.py keeps its `# O(` on every code line (test_run_archive_843.py checks it).

### T3 mcp and seal sites · Complexity 2 · Est. context 38k
**Owns:** skills/subagent-driven-development/scripts/fleet_mcp.py, skills/subagent-driven-development/scripts/mcp_check.py, skills/subagent-driven-development/scripts/fleet.py, tests/scripts/test_jsonfile_mcp_1523.py
**Components:** 2
**LOC owned:** 80
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 3 min (2 components, about 80 LOC, fast tests)
**Covers:** Design
**Consumes:** jsonfile.read_object(path: str | Path, *, errors: str = "strict") -> dict[str, Any] (T1) · jsonfile.write_atomic(path: str | Path, data: str | bytes, *, mode: int = 0o666, mkdir: bool = True) -> None (T1)
**Produces:** none (call sites only)
**Review Focus:** file: `test_fleet_mcp_load_and_write_config_use_helpers` (write_config writes the same file name and text as before; the recorder saw default mode and mkdir; the folder holds only that file); `test_mcp_check_store_swallows_oserror` (write_atomic patched to raise OSError: `_store`'s caller returns normally, as before); `test_mcp_check_load_uses_read_object`; `test_write_gh_seal_uses_write_atomic_mkdir_false` (returns the path; text `json.dumps({"env": env}, indent=2) + "\n"`; `fl.write_gh_seal is fleet.write_gh_seal` still holds).
**Steps:** 1 write the failing tests, 2 run: FAIL, 3 replace `fleet_mcp._load`, `fleet_mcp.write_config`'s temp-and-replace lines, `mcp_check._load`, `mcp_check._store`'s write (its `try/except OSError: pass` stays) and `fleet.write_gh_seal`'s write (`mkdir=False`), 4 run the new file plus test_fleet_mcp_576.py, test_fleet_mcp_worktree_910.py, test_fleet_spawn_mcp_576.py, test_mcp_check_576.py, test_fleet_lead.py: PASS
**Notes:** fleet_mcp.write_config keeps its hash-named file and return value; only the temp file and replace move into the helper.

### T4 placement sites · Complexity 3 · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/fleet_placement.py, skills/subagent-driven-development/scripts/fleet_remote.py, tests/scripts/test_jsonfile_placement_1523.py
**Components:** 2
**LOC owned:** 80
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 3 min (2 components, about 80 LOC, fast tests)
**Covers:** Design
**Consumes:** jsonfile.read_object(path: str | Path, *, errors: str = "strict") -> dict[str, Any] (T1) · jsonfile.write_atomic(path: str | Path, data: str | bytes, *, mode: int = 0o666, mkdir: bool = True) -> None (T1) · jsonfile.locked(path: str | Path) -> Iterator[None] (T1)
**Produces:** none (call sites only)
**Review Focus:** file, state: `test_machine_cfg_and_margin_read_through_read_object` (machine.json `{"remote_tree": ["ssh", "x"], "remote_margin": -2}` -> `_machine_cfg("remote_tree") == ["ssh", "x"]`, `_margin() == -2`; machine.json `[1]`, missing, `{nope`, `{"remote_margin": true}` -> None and MARGIN); `test_tree_argv_reads_through_read_object` (same four bad files -> None; `{"remote_tree": []}` -> None); `test_placement_write_keeps_mode_0600_and_no_mkdir` (the recorder saw `mode=0o600, mkdir=False`; room-skip.json mode & 0o777 == 0o600); `test_placement_lock_file_name_kept` (the recorder for `jsonfile.locked` saw `<sd>/room-skip.json.lock`).
**Steps:** 1 write the failing tests, 2 run: FAIL, 3 replace `_json` (callers call `jsonfile.read_object`), the bodies of `_machine_cfg` and `_margin` (`jsonfile.read_object(state.home() / "machine.json").get(key)`, then the existing type checks), `_write`'s body (`jsonfile.write_atomic(p, json.dumps(data), mode=0o600, mkdir=False)`), `_lock`'s body (`jsonfile.locked(Path(sd) / "room-skip.json.lock")`), and fleet_remote.tree_argv's read the same way as `_machine_cfg`, 4 run the new file plus test_fleet_placement.py, test_fleet_placement_exclude_1096.py, test_fleet_placement_ignored_1177.py, test_fleet_placement_output_1400.py, test_fleet_placement_spawn.py, test_fleet_placement_signed_out_932.py, test_fleet_remote.py: PASS

### T5 writer sites · Complexity 3 · Est. context 42k
**Owns:** skills/subagent-driven-development/scripts/fleet_state.py, skills/subagent-driven-development/scripts/full_queue.py, skills/subagent-driven-development/scripts/corrections.py, skills/subagent-driven-development/scripts/t3_registry.py, tests/scripts/test_jsonfile_writers_1523.py
**Components:** 2
**LOC owned:** 80
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 3 min (2 components, about 80 LOC, fast tests)
**Covers:** Design
**Consumes:** jsonfile.write_atomic(path: str | Path, data: str | bytes, *, mode: int = 0o666, mkdir: bool = True) -> None (T1)
**Produces:** none (call sites only)
**Review Focus:** file: `test_fleet_state_save_mode_0600_same_text` (save writes `json.dumps(data, indent=2) + "\n"`, mode & 0o777 == 0o600, recorder saw `mode=0o600`); `test_full_queue_write_mode_0600_no_mkdir`; `test_corrections_write_bytes_mode_0600`; `test_t3_registry_files_stay_0600` (a written registry file mode & 0o777 == 0o600 and no `.tmp` left).
**Steps:** 1 write the failing tests, 2 run: FAIL, 3 replace the temp-and-replace bodies of `fleet_state.save` (name kept: tests patch it), `full_queue.write`, `corrections._write` and `t3_registry._atomic` (`mode=0o600, mkdir=False`), 4 run the new file plus test_fleet_state.py, test_fleet_claim_1311.py, test_fleet_pointer_1464.py, test_full_queue_655.py, test_corrections.py, test_t3_registry.py, test_opinion_records.py: PASS
**Notes:** run_tests.py is held by the running batch B500: leave `run_tests.atomic_write` as it is (a follow-up moves it onto jsonfile). t3_registry.py: change only the writer; `fleet_state.register_agent`, `fleet_state.link` and `t3_registry.bind` stay.

### T6 lock sites · Complexity 4 · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/accounts.py, skills/subagent-driven-development/scripts/backlog_state.py, skills/subagent-driven-development/scripts/opinion_records.py, skills/subagent-driven-development/scripts/experiment.py, tests/scripts/test_jsonfile_locks_1523.py
**Components:** 2
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 4 min (2 components, about 110 LOC, fast tests)
**Covers:** Design
**Consumes:** jsonfile.read_object(path: str | Path, *, errors: str = "strict") -> dict[str, Any] (T1) · jsonfile.write_atomic(path: str | Path, data: str | bytes, *, mode: int = 0o666, mkdir: bool = True) -> None (T1) · jsonfile.locked(path: str | Path) -> Iterator[None] (T1) · jsonfile._lock(f: IO[Any]) -> None (T1) · jsonfile._unlock(f: IO[Any]) -> None (T1)
**Produces:** none (call sites only)
**Review Focus:** state, file: `test_accounts_remember_locks_reads_writes_through_helpers` (recorders saw `locked(<store>.lock)`, `read_object(<store>)`, `write_atomic(<store>, ..., mode=0o600)`; a store holding `[1]` is replaced by the merged object; write_atomic raising OSError leaves `_remember` returning None); `test_accounts_load_uses_read_object`; `test_backlog_state_update_locks_and_writes_through_helpers` (lock file `<p>.lock`; the result of `fn` is returned; the file holds `json.dumps(d, indent=2)` as before); `test_opinion_records_locked_uses_jsonfile` (`<sd>/opinions/lock`, folder created); `test_experiment_locks_use_jsonfile` (claim and the arms lock take `jsonfile` locks; `_write` goes through write_atomic with default mode).
**Steps:** 1 write the failing tests, 2 run: FAIL, 3 accounts `_remember` (keeps its mkdir and outer `except OSError`) and `_load`, backlog_state.update (lock and write; `load` stays), opinion_records.locked (keeps its mkdir; body `with jsonfile.locked(d / "lock"): yield`) and its `_save` (write_atomic, ending the fixed `.tmp` name), experiment.py (`_write`, the claim lock as `jsonfile.locked`, the arms class takes `_lock`/`_unlock` from jsonfile instead of incident), 4 run the new file plus test_accounts.py, test_accounts_cli_b54.py, test_accounts_fallback_909.py, test_backlog_state.py, test_backlog_state_b89.py, test_backlog_state_b90.py, test_opinion_records.py, test_opinion_cli.py, test_experiment.py, test_experiment_arms_682.py: PASS
**Notes:** Ruling: opinion_records._save moves to write_atomic too (adjacent: same file, the fixed `<nonce>.tmp` name raced). Each `with` keeps the code it held before; no lock is taken twice.

## Review Focus

- helpers (file, state): T1's cases; the lock test uses a second process. Probe entry: none (library; the named tests drive it).
- sites (file): T2 to T6 cases; each pins the keywords that keep the site's behaviour (errors, mode, mkdir, lock path). Probe entry: none (library call sites; their own test files drive them).

## Self-review

Every site the issue names maps to T2 to T6 or to a ruling (backlog_cap). No two tasks share a file. Every consumer edge is hard (T1's module must exist for the real call sites to import it).
