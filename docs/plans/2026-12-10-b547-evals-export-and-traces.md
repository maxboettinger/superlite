# B547: evals run on a copy of the plugin and keep the traces of failed runs (#1785, #1806)

**Goal:** (1) `scripts/evals.sh` runs `claude plugin eval` on a copy of the files git lists, so the evals run from the main checkout although its ignored folders (`.claude/worktrees`, `.superlite/runs`, `__pycache__`) hold more than the CLI's 20000 entries (#1785); (2) it keeps the `trace.jsonl` of every failed with-plugin run under `evals/results/`, so a red evals layer can be read later (#1806).
**Architecture:** evals.sh copies the files into a temporary folder and passes `--keep-temp` and `--output-dir`; a new `scripts/evals_traces.py` reads each run's result JSON, copies the failed with-plugin traces and removes every kept temporary folder. `scripts/test_layers.py` drops its 20000-entry refusal, which only guarded the old in-place run. `docs/testing.md` describes both.
**Tech stack:** bash, Python 3.10+ standard library, git and tar CLIs; pytest through `sl run_tests`.
**Spec:** issues #1785 and #1806; the Design section of this file.
**Detail:** contracts
**Wave0:** none
**Coverage:** off
**Edges:** hard

## Global constraints

- Files this batch may touch: scripts/evals.sh, docs/testing.md, the new scripts/evals_traces.py, scripts/test_layers.py, the new tests/scripts/test_evals_traces_1806.py, tests/scripts/test_evals_retry.py, tests/scripts/test_test_layers_eval_cap_1598.py (deleted), tests/scripts/test_test_layers_evals_wait_1696.py, docs/plans/2026-12-10-b547-*. Never edit tests/scripts/test_test_layers.py, scripts/layer_store.py or any other file (other batches hold some of them).
- Every Python line in scripts/ keeps the trailing `# O(...)` comment style. `uv run ruff check` and `uv run ty check` stay clean for the touched files.
- Standing note from main (follow it): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b547-evals-trace-and-docs/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

### 1 Copy of the plugin (#1785)

Measured (B507, #1598): `claude plugin eval <folder>` fails every case with `a plugin directory holds more than 20000 entries` when the folder holds more than 20000 entries, ignored ones included; it also runs case folders it finds in ignored folders (B527 follow-up). The main checkout holds over 55000 entries under `.claude/worktrees` alone; this worktree lists 4589 files with git.

New in evals.sh, after `cd` to the repo root and before the first eval: refuse outside a git work tree (`evals: <dir> is not a git checkout; evals.sh runs on a copy of the files git lists`, exit 2, no eval). Make a temporary folder (`mktemp -d`), remove it on exit (`trap`), and copy into it every regular file `git ls-files -z --cached --others --exclude-standard` lists, keeping paths, modes and symlinks (`tar --null -T - -cf - | tar -xf - -C <copy>`); a listed path that is no regular file (a deleted tracked file, a nested repository's folder) is skipped. Every eval call targets that folder instead of `.`. Results stay in the checkout: `--json` keeps its relative paths (`evals/results/last.json`, `evals/results/retry-<case>.json`), and a new `--output-dir <repo>/evals/results/<stamp>` (retry: `<stamp>-retry-<case>`) holds `aggregate-result.json` and `report.html`; `<stamp>` is the script's start time, `date -u +%Y-%m-%dT%H-%M-%SZ`.

`scripts/test_layers.py` drops `EVAL_ENTRY_CAP`, `EVAL_SKIP`, `plugin_entries`, `pycache_entries`, `eval_cap_refusal` and its call in `cmd_run`: the count of the repo root no longer reaches the CLI, so the check would refuse the main checkout, the case #1785 asks to run.
Ruling: the copy, not a docs-only note (because the issue offers both and only the copy lets main run evals; it also keeps case copies in ignored folders out of the run).
Ruling: no size check of the copy (because the CLI refuses an over-full folder itself at $0.00 and names the limit in each case's `error`).
Ruling: the evals layer's paths stay as they are (scripts/evals.sh is in none); B547 proves the script with a one-case live run instead of a full evals layer run.
Ruling: symlinks in the copy: every listed symlink is copied as a link and never followed (tar stores links), so it resolves as it does in the checkout; a listed real folder (a nested repository) is skipped, so tar never adds files git did not list (plan pass astra-4, sol-7).
Ruling: the copy leaves out `.superlite/` by pathspec too, since only the local `.git/info/exclude` ignores it (plan pass sol-6).
Ruling: each invocation's output folder is `<stamp>-<pid>`, and a retry's JSON is removed before the retry, so the trace step never reads an earlier run's JSON; two evals.sh runs at once in one checkout stay unsupported, as before (they share last.json; plan pass astra-1, sol-4).

### 2 Traces of failed runs (#1806)

Measured (R2 probe, Claude Code 2.1.341): each run's JSON names `tracePath` = `<tmp>/e-XXXXXX/out/trace.jsonl` (on macOS the system temp folder private/tmp; TMPDIR is not honoured). Without `--keep-temp` the folder is gone after exit; with it every run's folder stays, passed or failed, both arms. The kept folder is read-only (`dr-x------`) and holds `sealed/` at mode 000, so `rm -rf` fails until `chmod -R u+rwx`. The trace has the assistant turns and the `result` line.

New: evals.sh passes `--keep-temp` to every eval call and runs `python3 scripts/evals_traces.py <result json> <output dir>/traces` after each call, whatever its exit code, before it acts on that code; a failure of that step prints one stderr line and never changes the exit code. evals_traces.py copies the trace of each with-arm run whose `passed` is not true to `<dest>/<case>-with-<n>.jsonl` (n counts the case's with runs from 1), then removes every run's kept folder, both arms, passed or failed. It removes only a folder whose shape is `<root>/e-<6 or more of A-Za-z0-9_>/out/trace.jsonl` with `<root>` one of `TEMP_ROOTS` (T1 Notes; compared resolved), never a symlink and never by following one: it chmods each real folder u+rwx top-down before listing it, then removes the tree. A run killed before its JSON exists leaves its kept folders in the system temp folder (documented).

## Main diagram

```mermaid
flowchart LR
  SH["scripts/evals.sh"] -->|"git ls-files + tar"| CP["temporary copy"]
  SH -->|"claude plugin eval copy --keep-temp --output-dir"| CLI["claude plugin eval"]
  CLI -->|"--json"| J["evals/results/last.json, retry-case.json"]
  CLI -->|"kept"| K["temp root: e-XXXXXX"]
  SH --> TR["scripts/evals_traces.py"]
  J --> TR
  TR -->|"failed with runs"| T["evals/results/stamp/traces"]
  TR -->|"chmod + remove"| K
```

## File structure

- `scripts/evals_traces.py` (new): copy failed with-plugin traces, remove kept folders.
- `scripts/evals.sh`: copy, output folder, `--keep-temp`, trace step.
- `scripts/test_layers.py`: entry refusal removed.
- `docs/testing.md`: the evals paragraphs.
- tests: `tests/scripts/test_evals_traces_1806.py` (new), `tests/scripts/test_evals_retry.py` (end-to-end with a fake `claude`), `tests/scripts/test_test_layers_evals_wait_1696.py` (two cap tests removed), `tests/scripts/test_test_layers_eval_cap_1598.py` (deleted).

## Task graph

```mermaid
flowchart LR
  T1[evals_traces.py]
  T2[entry refusal cut]
  T3[evals.sh copy and traces]
  T4[evals_traces read guard]
  T5[evals.sh stale JSON and copy rules]
  %% taskgraph
  T1 --> T3
  T1 --> T4
  T3 --> T5
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 evals_traces.py keeps failed traces a :t1, 0, 514s
  T3 evals.sh runs on a copy and keeps tra :t3, 514, 551s
  T5 evals.sh drops stale retry JSON and p :t5, 1065, 487s
  section lane 2
  T2 test_layers drops the 20000-entry ref :t2, 0, 475s
  T4 evals_traces reads only from kept fol :t4, 514, 484s
```

critical path: T1 → T3 → T5 (25.9 min) · peak width 2 · predicted build 25.9 min · predicted total ≈ 45.1 min

## Tasks

### T1 evals_traces.py keeps failed traces and removes kept folders · Complexity 4 (O-1) · Est. context 34k
**Owns:** scripts/evals_traces.py, tests/scripts/test_evals_traces_1806.py
**Components:** 1
**LOC owned:** 190
**Tests:** fast
**Model:** sonnet
**Covers:** 2 Traces of failed runs (#1806)
**Consumes:** none (standard library only)
**Produces:** evals_traces.kept_folder(trace_path: str | None, roots: tuple[Path, ...] = TEMP_ROOTS) -> Path | None · evals_traces.keep_traces(result: dict, dest: Path, roots: tuple[Path, ...] = TEMP_ROOTS) -> tuple[int, int] · evals_traces.main(argv: list[str]) -> int
  e.g. kept_folder(f"{TEMP_ROOTS[0]}/e-dJA1Jb/out/trace.jsonl") -> TEMP_ROOTS[0] / "e-dJA1Jb" (roots compare resolved, so a macOS path below the resolved temp root matches too)
  e.g. kept_folder("/home/u/e-dJA1Jb/out/trace.jsonl") -> None
  e.g. keep_traces({"cases": [{"name": "c1", "arms": {"with": [run(passed=False), run(passed=True)], "without": [run(passed=False)]}}]}, dest) -> (1, 3)
  e.g. `python3 scripts/evals_traces.py evals/results/last.json evals/results/S/traces` -> exit 0, stderr `evals: kept 1 trace of failed with-plugin runs in evals/results/S/traces`
**Review Focus:** state, file: `test_symlink_inside_is_not_followed`, `test_folder_outside_roots_is_kept`, `test_unsafe_case_name_copies_nothing`
**Test code:** tests/scripts/test_evals_traces_1806.py imports the module from ROOT/"scripts" as tests/scripts/test_evals_retry.py does. Helper `kept(root, name, text, seal=True)` builds `root/name/out/trace.jsonl` holding `text`, a `root/name/sealed/home/f` file, then (seal) chmods `sealed` to 0o000 and `root/name` to 0o500, and returns the trace path. Every test passes `roots=(tmp_path,)`.
- `test_kept_folder_shape`: `kept_folder(str(tmp_path/"e-AbC123"/"out"/"trace.jsonl"), roots=(tmp_path,)) == tmp_path/"e-AbC123"`; None for: None, `""`, `.../e-AbC123/trace.jsonl` (no `out`), `.../e-AbC123/out/other.jsonl`, `.../x-AbC123/out/trace.jsonl`, `.../e-ab/out/trace.jsonl` (under 6 characters), `tmp_path/"sub"/"e-AbC123"/"out"/"trace.jsonl"` (not directly under a root), a path whose `e-AbC123` is a symlink to a folder.
- `test_keep_traces_copies_failed_with_runs_only`: case `c1`, with runs [failed (trace "A"), passed (trace "B")], without [failed (trace "C")]: returns `(1, 3)`; `dest/"c1-with-1.jsonl"` reads "A"; dest holds no other file; all three kept folders are gone.
- `test_sealed_folder_is_removed`: one sealed kept folder of a failed with run: returns `(1, 1)`; the folder is gone.
- `test_symlink_inside_is_not_followed`: `outside = tmp_path/"outside"` (mode 0o500, holds file `keep`); the kept folder holds `sealed/home/link -> outside` before sealing: after `keep_traces`, the kept folder is gone, `outside/keep` exists and `outside`'s mode is still 0o500 (restore 0o700 in `finally`).
- `test_missing_trace_and_errored_runs`: a with run `{"passed": False, "error": "boom", "tracePath": None}` and a failed with run whose kept folder exists but whose trace file was deleted: returns `(0, 1)`, no crash, dest holds nothing.
- `test_unsafe_case_name_copies_nothing`: case name `../x`: nothing written outside or inside dest, its kept folder still removed, stderr names the case.
- `test_folder_outside_roots_is_kept`: trace under `tmp_path/"elsewhere"/"e-AbC123"`, `roots=(tmp_path/"t",)`: returns `(1, 0)` (the trace is copied), the folder still exists.
- `test_cli`: a JSON file with one failed with run whose kept folder is made with `tempfile.mkdtemp(prefix="e-", dir=evals_traces.TEMP_ROOTS[0])`: `main([json, str(dest)])` returns 0, stderr `evals: kept 1 trace of failed with-plugin runs in <dest>`, the folder is gone; `main([str(tmp_path/"missing.json"), str(dest)])` returns 0 with stderr `evals: no result JSON at <path>; no traces kept`; a JSON file holding `[]` returns 0; no stderr line when no trace was kept.
**Steps:** 1 write the tests, 2 run: FAIL (record the red summary line), 3 implement, 4 run: PASS.
**Notes:** `TEMP_ROOTS` is a tuple of two paths: the root temp folder (`Path("/") / "tmp"`) and `Path(tempfile.gettempdir())`. `keep_traces` returns (traces copied, folders removed). A safe case name matches `[A-Za-z0-9._-]+` and is not `.` or `..` (as evals_retry.SAFE); an unsafe one gets the stderr line `evals: case name <name> is unsafe; its traces are not kept`. A run is failed when `passed is not True`. Removal: chmod the folder itself u+rwx, then `os.walk(top-down)` chmods each child folder that is no symlink before descending, then `shutil.rmtree`; an OSError prints `evals: could not remove <folder>: <error>` and does not count. `main` never returns non-zero. Verify: `<abs sl> run_tests --fast tests/scripts/test_evals_traces_1806.py --task T1`.

### T2 test_layers drops the 20000-entry refusal · Complexity 1 (O-1) · Est. context 24k
**Owns:** scripts/test_layers.py, tests/scripts/test_test_layers_eval_cap_1598.py, tests/scripts/test_test_layers_evals_wait_1696.py
**Components:** 1
**LOC owned:** 40
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Covers:** 1 Copy of the plugin (#1785)
**Consumes:** none (existing cmd_run)
**Produces:** none (removes EVAL_ENTRY_CAP, EVAL_SKIP, plugin_entries, pycache_entries, eval_cap_refusal)
**Review Focus:** none (a cut; the live-holder join keeps its tests in test_test_layers_evals_wait_1696.py)
**Test code:** no new test. Delete `tests/scripts/test_test_layers_eval_cap_1598.py` (all 8 tests pin only the removed functions). In `tests/scripts/test_test_layers_evals_wait_1696.py` delete `test_cap_over_joins_live_run_of_same_hash` and `test_cap_over_without_holder_still_refuses` and any import only they used. Then `grep -rn -E "EVAL_ENTRY_CAP|EVAL_SKIP|plugin_entries|pycache_entries|eval_cap_refusal" --include=*.py --include=*.md --include=*.sh . --exclude-dir=.git --exclude-dir=.superlite --exclude-dir=.claude --exclude-dir=plans` prints nothing outside docs/testing.md (T3 rewrites that paragraph).
**Steps:** 1 delete the two cap tests and the cap test file, 2 remove scripts/test_layers.py lines 482-516 (the constants and three functions) and the 3-line `if layer == "evals" and eval_cap_refusal(root):` block in cmd_run, keeping `os` and `sys` imports that other code uses, 3 run: PASS.
**Notes:** verify: `<abs sl> run_tests --fast tests/scripts/test_test_layers_evals_wait_1696.py tests/scripts/test_test_layers_wait_494.py --task T2`, then `uv run ruff check scripts/test_layers.py tests/scripts/test_test_layers_evals_wait_1696.py`.

### T3 evals.sh runs on a copy and keeps traces · Complexity 5 (O-1) · Est. context 44k
**Owns:** scripts/evals.sh, tests/scripts/test_evals_retry.py, docs/testing.md
**Components:** 2
**LOC owned:** 170
**Tests:** fast
**Model:** sonnet
**Covers:** 1 Copy of the plugin (#1785), 2 Traces of failed runs (#1806)
**Consumes:** `python3 scripts/evals_traces.py RESULT_JSON DEST_DIR` (T1): exit 0 always; copies failed with-plugin traces to `DEST_DIR/<case>-with-<n>.jsonl` and removes kept folders below `TEMP_ROOTS`
**Produces:** none (scripts/evals.sh keeps its usage line and exit codes; new: exit 2 outside a git checkout)
**Review Focus:** protocol, file, state: `test_evals_sh_skips_a_deleted_last_file`, `test_evals_sh_cleans_kept_folders_after_a_cost_ceiling_stop`, `test_evals_sh_refuses_outside_a_git_checkout`
**Test code:** in tests/scripts/test_evals_retry.py. `run_sh(tmp_path, queue, git=True)` also copies scripts/evals_traces.py, writes a `.gitignore` naming `.claude/worktrees/` and `.superlite/`, and with `git=True` runs `git init -q` there before the script. FAKE also writes `target.log` (the target argument `sys.argv[3]`, then its files relative to it, sorted, one per line) and replaces each `"@KEEP@"` in the queued JSON with a new `tempfile.mkdtemp(prefix="e-", dir=str(Path("/") / "tmp"))` folder's `out/trace.jsonl` (holding `{"n": <k>}` for the k-th placeholder, k from 1), sealed like claude (`sealed/` 0o000, folder 0o500), appending each folder to `kept.log`. The existing five tests pass unchanged apart from the helper. New:
- `test_evals_sh_runs_on_a_copy_of_the_listed_files`: tracked and committed `a.txt` and `.gitignore` (`git add`, `git -c user.name=t -c user.email=t@t commit -qm x`), untracked `b.txt`, ignored `.claude/worktrees/w/x.txt` and `.superlite/runs/r.txt`; queue `["0"]`: the target differs from tmp_path and no longer exists after the run; its list holds `a.txt`, `b.txt`, `.gitignore`, `scripts/evals.sh`, `scripts/evals_retry.py`, `scripts/evals_traces.py` and no path under `.claude/` or `.superlite/`.
- `test_evals_sh_skips_a_deleted_last_file`: commit every file including `zz.txt`, then delete `zz.txt`; queue `["0"]`: exit 0, one call, `zz.txt` not in the list.
- `test_evals_sh_writes_results_into_the_checkout`: queue `[f"1|{DIS}", "0"]`: every call holds `--keep-temp`; calls[0] holds `--output-dir <tmp_path>/evals/results/<stamp>` with `<stamp>` matching `\d{4}-\d\d-\d\dT\d\d-\d\d-\d\dZ`; calls[1] holds `--output-dir <tmp_path>/evals/results/<same stamp>-retry-ai-asks-once`.
- `test_evals_sh_refuses_outside_a_git_checkout`: `git=False`: exit 2, no call, stderr holds `is not a git checkout`.
- `test_evals_sh_keeps_traces_of_failed_with_runs`: queue `[f"1|{K}"]`, K = one case `ai-asks-once` scored 0.0 with two failed with runs and one failed without run, each `"tracePath": "@KEEP@"`: exit 1; `evals/results/<stamp>/traces/ai-asks-once-with-1.jsonl` reads `{"n": 1}` and `-with-2.jsonl` reads `{"n": 2}`; no third file; every folder in kept.log is gone; stderr holds `evals: kept 2 traces of failed with-plugin runs in`.
- `test_evals_sh_cleans_kept_folders_after_a_cost_ceiling_stop`: queue `[f"2|{P}"]`, P = one case with a passed and a failed with run, both `@KEEP@`, `"partial": true`: exit 2, one call, the failed run's trace kept as `ai-asks-once-with-2.jsonl`, every kept folder gone.
**Steps:** 1 write the tests, 2 run: FAIL (record the red summary line), 3 change evals.sh as Design 1 and 2 say: the refusal and the copy right after `export SUPERLITE_FEEDBACK_FILING=off`; `run` takes the output folder as its first argument and puts `--keep-temp --output-dir "$out"` before `--allow-tools`; `"$@"` and the `--case`/`--json` arguments keep their order, so the existing text pins (`--json evals/results/last.json`, `--runs 1 --case ai-asks-once --json evals/results/retry-ai-asks-once.json`) hold; the copy pipeline succeeds when the last listed path is no regular file; 4 run: PASS, 5 docs/testing.md: rewrite the paragraph that starts "`run evals` stops before it starts the command" to say evals.sh runs on a copy of the files git lists (why: the CLI's 20000-entry limit counts ignored folders and it runs case folders in them), where results, reports and traces land, that kept folders of every run are removed after it and that a run killed before its JSON leaves them in the system temp folder; in the join paragraph drop "They join before any start check, so `run evals` over the plugin-folder entry cap joins a live run and refuses only when it would start a command."; add one rules-of-thumb line: a red evals run keeps the trace of each failed with-plugin run in `evals/results/<stamp>/traces/`. Leave the layer table row unchanged.
**Notes:** verify: `<abs sl> run_tests --fast tests/scripts/test_evals_retry.py tests/scripts/test_evals_suite.py tests/regression/test_debug_flow_case_1676.py tests/scripts/test_docs_b95_testing.py tests/scripts/test_ci_contract.py tests/scripts/test_docs_t3_profile.py tests/scripts/test_docs_remote_run_630.py tests/scripts/test_test_layers_rebase_1577.py tests/scripts/test_testcmd_skipped_names_974.py --task T3`. Write docs prose by the unslop rules: no dashes as punctuation, plain words.

### T4 evals_traces reads only from kept folders and keeps a folder whose copy failed · Complexity 3 (O-1) · Est. context 30k
**Owns:** scripts/evals_traces.py, tests/scripts/test_evals_traces_1806.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Model:** sonnet
**Covers:** 2 Traces of failed runs (#1806)
**Consumes:** none (existing evals_traces.kept_folder, keep_traces from T1)
**Produces:** none (signatures unchanged; plan pass astra-2, sol-2, astra-3, sol-3)
**Review Focus:** file, state: `test_symlinked_trace_is_not_copied`, `test_copy_failure_keeps_the_folder`
**Test code:** in tests/scripts/test_evals_traces_1806.py:
- `test_folder_outside_roots_is_kept` changes to: returns `(0, 0)`, dest holds no file, the folder still exists.
- `test_symlinked_trace_is_not_copied`: a kept folder under the root whose `out/trace.jsonl` is a symlink to `tmp_path/"secret"` (text "S"): returns `(0, 1)`, dest holds no file, `secret` still reads "S".
- `test_symlinked_out_is_not_copied`: a kept folder whose `out` is a symlink to `tmp_path/"other"` holding `trace.jsonl`: returns `(0, 1)`, dest holds no file, `other/trace.jsonl` still exists.
- `test_copy_failure_keeps_the_folder`: dest is an existing regular file (so the copy fails); two failed with runs in two kept folders: returns `(0, 0)`, both folders still exist, stderr has one line per run `evals: could not keep the trace <trace path>: <error>; its folder stays: <folder>`; a passed run's folder in the same result is still removed (returns `(0, 1)` with it).
**Steps:** 1 write or change the tests, 2 run: FAIL (record the red summary line), 3 implement: copy only when `kept_folder(trace)` is not None, `out` is no symlink and `os.lstat(trace)` is a regular file; on an OSError from the copy print the line above and skip that run's removal, 4 run: PASS.
**Notes:** verify: `<abs sl> run_tests --fast tests/scripts/test_evals_traces_1806.py --task T4`.

### T5 evals.sh drops stale retry JSON and pins the copy rules · Complexity 3 (O-1) · Est. context 34k
**Owns:** scripts/evals.sh, tests/scripts/test_evals_retry.py
**Components:** 1
**LOC owned:** 80
**Tests:** fast
**Model:** sonnet
**Covers:** 1 Copy of the plugin (#1785)
**Consumes:** none (existing scripts/evals.sh from T3)
**Produces:** none (usage and exit codes unchanged; plan pass astra-1, sol-4, astra-4, sol-6, sol-7)
**Review Focus:** protocol, file: `test_evals_sh_retry_ignores_a_stale_retry_json`, `test_evals_sh_copy_keeps_modes_and_skips_nested_repos`
**Test code:** in tests/scripts/test_evals_retry.py (FAKE may add a `modes.log` with `<octal mode & 0o777> <relative path>` per file of the target):
- `test_evals_sh_writes_results_into_the_checkout` changes its stamp pattern to `\d{4}-\d\d-\d\dT\d\d-\d\d-\d\dZ-\d+`.
- `test_evals_sh_retry_ignores_a_stale_retry_json`: before the run, a folder made with `tempfile.mkdtemp(prefix="e-", dir=str(Path("/") / "tmp"))` holding `out/trace.jsonl`, and `evals/results/retry-ai-asks-once.json` naming it as a failed with run; queue `[f"1|{DIS}", "2"]` (the retry writes no JSON): exit 1, 2 calls, that folder still exists afterwards (the test removes it in `finally`).
- `test_evals_sh_copy_keeps_modes_and_skips_nested_repos`: committed `hooks/h` with mode 0o755, `skills/s.md` with 0o644, a link `l.md -> skills/s.md`, a dangling link `d.md -> missing`, a folder link `k -> skills`, a nested repository `nested/` (`git init` inside, file `nested/f`, not ignored), a `.superlite/runs/r.txt` with `.superlite/` NOT in `.gitignore`; queue `["0"]`: the copy holds `hooks/h` at 755 and `skills/s.md` at 644; `l.md`, `d.md` and `k` are symlinks with their original targets (`os.readlink`); the copy holds no `k/s.md` file of its own beyond the link, and none of `nested/f`, `.superlite/runs/r.txt`.
**Steps:** 1 write or change the tests, 2 run: FAIL (record the red summary line), 3 implement: the stamp becomes `$(date -u +%Y-%m-%dT%H-%M-%SZ)-$$`; `rm -f "evals/results/retry-$c.json"` before each retry; the copy lists `git ls-files -z --cached --others --exclude-standard -- . ':(exclude).superlite'` and keeps its `[ -f ] || [ -L ]` filter, 4 run: PASS, plus the docs tests T3 ran, 5 in docs/testing.md the results sentence names the folder `evals/results/<stamp>-<pid>/` (`<stamp>` the UTC start time) and its rerun folder `<stamp>-<pid>-retry-<case>`, and the traces line says the same; commit docs/testing.md with this task (the coordinator passes `--also`).
**Notes:** T5 edits docs/testing.md (owned by T3) only for the folder name. Verify: `<abs sl> run_tests --fast tests/scripts/test_evals_retry.py tests/scripts/test_evals_suite.py tests/regression/test_debug_flow_case_1676.py --task T5`.

## Live check (coordinator)

After T5 and before the final review, the coordinator runs `scripts/evals.sh --case brainstorm-first --runs 1 --disallow-tools Skill` once in this worktree, with 20001 empty files in `.superlite/scratch/b547-entries/` (over the CLI limit, ignored), and records the command, exit code, the `aggregate-result.json`, `report.html` and `traces/` paths and the temp root's `e-*` folders before and after in progress.md (plan pass astra-5, sol-5). Then it removes `.superlite/scratch/b547-entries/`.

## Review Focus

Package evals runner: app type CLI plus file I/O; categories protocol (evals.sh arguments and exit codes), file (copy, kept-folder removal), state (exit codes after a cost-ceiling stop). Specific risks: deleting outside a kept temp folder (symlinks, a path outside the temp roots), a pipeline that fails under `set -o pipefail` on a skipped last path, the trace step changing evals.sh's exit code.
**Probe entry:** none (evals.sh spends model quota and evals_traces.py deletes folders; both are covered by named tests)

## Self-review

Every Design point maps to a task (1: T2, T3; 2: T1, T3). T3 is the only consumer of T1 and its tests run T1's script, so the edge stays. No two parallel tasks share a file.
