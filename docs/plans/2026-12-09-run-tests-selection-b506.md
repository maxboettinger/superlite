# B506: run_tests selects importing tests, names what it skips and why no test ran, fails fast on a missing summary, and records a remote run (#1579, #1589, #1591, #1593, #1602, #1617)

**Goal:** (1) `--task Tn --fast PATHS` names the listed paths its `**Tests:** cmd=` does not run (#1579); (2) `--fast` and `--affected` add every test file that imports a changed source file (#1589); (3) a no-count stop names its cause and the log lines that show it (#1591); (4) `--wait PATH` on a summary no run will write ends at once (#1593); (5) `--remote CMD` runs a command, parses its output and records it as a recorded run (#1602); (6) `--fast --task Tn` with no PATHS runs the task's cmd=, through the project's `maxapp remote` wrapper when its fast command uses one (#1617).
**Architecture:** testcmd.py gains `importers` (T1) and `no_count_cause` (T2), pure functions; run_tests.py gains the --wait check (T3), the task cmd= changes (T4), `--remote` (T5) and the wiring of T1 and T2 (T6). Each run_tests task adds its rows to docs/tools.md.
**Tech stack:** Python 3.10+ standard library; pytest through `sl run_tests`.
**Spec:** issues #1579, #1589, #1591, #1593, #1602, #1617; the Design section of this file.
**Detail:** contracts
**Wave0:** none
**Coverage:** off
**Edges:** hard
**Max chars:** 46000

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/run_tests.py, skills/subagent-driven-development/scripts/testcmd.py, docs/tools.md, docs/plans/2026-12-09-run-tests-selection-b506.*, new test files under tests/scripts/, and the existing test files a task's Owns names. Never edit finish.py, findings.py, plan_tools.py, pt_review.py, fleet*.py or any other file (other batches hold some of them).
- Every new or edited line in run_tests.py and testcmd.py keeps the trailing `# O(...)` comment style. `uv run ruff check` and `uv run ty check` stay clean for the touched files.
- Keep every existing message a test pins unless the task says otherwise; grep tests/scripts for a message before changing it.
- Run tests only as `sl run_tests --fast <files> --task Tn --background`, then the printed `wait:` line in the foreground.
- Standing note from main (follow it): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b506-run-tests-selection/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

### 1 Paths a task cmd= does not run (#1579)

Cause (from the feedback record): a fixer ran `run_tests --fast A B --task T7` where T7's Tests line is `cmd=`. run() (run_tests.py about 3514) runs the cmd= and drops every --fast path with one line, `--fast paths are not passed to T7's **Tests:** cmd=`, which names no file. Ruling 73 of B106 (cmd= wins, paths not passed) stays.
New: a listed path counts as run when one shell word of the cmd= (shlex, else whitespace split), normalised, equals it, ends with `/` + it, or it ends with `/` + that word. For the others stderr adds `run_tests: --fast paths not run: A, B (T7's **Tests:** cmd= runs instead); run them without --task: run_tests --fast A B`, the summary gets `paths_not_run: [A, B]`, and `summary_line` appends `; --fast paths not run: A, B` (first three, then ` (+N more)`). The existing line stays.
Ruling: name, never run (because run() runs one command per run and the summary holds one result; running both needs a merge of two runs; Follow-up). A listed file held at base in an isolated tree is already named by `WARNING: tested without your changes to N files (...)`.

### 2 Importing tests (#1589)

`select_affected` maps a source by name, related template, Swift module, test-map and a `\bstem\b` mention; `expand_fast_paths` maps only a .py source (to `tests/test_<stem>.py`) and passes a JS/TS source through, so `--fast src/cli/args.ts` runs no test. Neither resolves an import such as `../src/cli` (an index.ts).
New `testcmd.importers`: one regex pass over the candidate test files. JS/TS: the specifier of `from '...'`, `import '...'`, `require('...')`, `import('...')` and `mock('...')` when it starts with `./` or `../`, resolved against the test's folder; it names a source when equal to it, to it minus its extension, to it with `.js/.mjs/.cjs/.jsx` read as `.ts/.mts/.cts/.tsx`, or to its folder when the source is `<folder>/index.<ext>`. Python: `import a.b`, `from a.b import c` (names `a.b`, `a.b.c`), relative `from .x import y` and `from . import y` read from the test's own package path; every dotted name also names its parents; a source `x/y/z.py` has the names `x.y.z`, `y.z`, `z` (an `__init__.py` names its folder the same way). Other languages: no import rule.
`select_affected` adds hits with reason `import` after `mention` (first reason wins, so today's outputs stay). `expand_fast_paths` maps a source path to its related test (as today) plus its importers, prints `run_tests: --fast P: runs N test file(s) that import it: a, b, c (+N more)`, and passes the path through or raises as today only when both are empty.
Ruling: relative specifiers and Python module names only; tsconfig `paths` aliases, workspace package names and re-export chains are a Follow-up.

### 3 Why no test ran (#1591)

The archived pix-app run `20261208-152517-ci-PIX-2747-faster-verify` shows the case: exit 1, an xcsift block with zero counts and `"status" : "success"`, then `maxapp: --only ran 0 tests on platform=macOS: DesignSystemTests/AppKitBlinkFillTests (...)`. run_tests stopped with `its filter may select nothing` and kind `no test count`. Of 54 archived 0/0 exit-1 outputs, 53 were build failures that #912 already turns red.
New `testcmd.no_count_cause` picks the first match: filter (a `ran 0 tests`, `Executed 0 tests`, `no tests ran`, `No test files found`, `no tests found|matched` line), build (rc non-zero and a `** BUILD FAILED **` marker, a parsed `error`, an `xcodebuild failed` line, an `error:` line, or an xcsift `"errors" : N`/`"linker_errors" : N` above 0), unreadable (per-test result lines the parser did not count), else the fallback. The stop keeps its prefix and `runner:` part: `no tests ran: exit R from `CMD` with no test count; <cause>; log: <line> | <line>; runner: ...`; the incident kind becomes the cause's kind; the fallback text stays `its filter may select nothing`.

### 4 A missing summary (#1593)

`--wait PATH` loops until its deadline (540 s by default) when PATH never appears. New: an explicit PATH that does not exist, with no `.pid`, `.meta` or `.lockwait` file beside it and no pointer naming it, ends at once: `run_tests: no such summary: PATH (no run writes it)`, exit 2. A bare `--wait` is unchanged.
Ruling: adjacent fix (B485 follow-up): `atomic_write` becomes a one-line wrapper over `jsonfile.write_atomic`; the name stays.

### 5 A remote run (#1602)

`--record --passed N --command CMD` exists but takes hand-typed counts. New `--remote CMD [--scope W]` runs CMD from the project root with the project spec's parser and env (`--env` too), never its setup or run folder, and records it as `record_run` does: summary keys `scope` (W, default `remote`) and `recorded` (CMD cut to 200), ledger `- tests W passed=.. failed=.. skipped=.. seconds=.. recorded`. It opens and closes no incident, stamps nothing, takes no full-suite lock and runs no check. Exit 0 green, 1 red or no count. finish.py and pt_review.py already read such a record.
Ruling: `--remote` (the issue's name) over a new verb, because run_tests then sees the output itself.

### 6 A bare --fast with a task cmd= (#1617)

`--fast` is `nargs="+"`, so `--fast --task T4` dies in argparse. New: `--fast` takes zero or more PATHS; with none and a task whose Tests line has cmd=, the cmd= runs as with `--task T4`; with none otherwise, usage error exit 2: `--fast needs PATHS; only --task Tn whose **Tests:** line has cmd= runs without them`.
A task's cmd= runs where its text says (run_other with a plan spec). New: when the project's fast command (test-cmd.json `test_file`, else `test`) is a `maxapp remote` command and the cmd= is not, the cmd= runs as that command's words before its command word plus the quoted cmd=, with `run_tests: T4's **Tests:** cmd= runs through maxapp remote, as the project's fast command does: <command>`.
Ruling: the wrapper follows the fast command, not `test`, so this repository (local `test_file`) keeps running cmd= here.

## Main diagram

```mermaid
flowchart LR
  F["--fast PATHS"] -->|"source path"| IMP["testcmd.importers"]
  AF["--affected"] --> SEL["select_affected (+import)"] --> IMP
  T["--task Tn cmd="] -->|"maxapp remote fast cmd"| WRAP["remote_wrap"]
  T -->|"PATHS it does not name"| NR["paths_not_run"]
  R["--remote CMD"] --> RO["run_other"] --> REC["recorded summary + ledger"]
  RUN["any run, no count"] --> NC["testcmd.no_count_cause"] --> STOP["no tests ran: cause; log"]
  W["--wait PATH"] -->|"no file, no run"| NS["no such summary, exit 2"]
```

## File structure

- skills/subagent-driven-development/scripts/testcmd.py: `importers` and the `import` reason (T1); `no_count_cause` (T2).
- skills/subagent-driven-development/scripts/run_tests.py: --wait check, atomic_write (T3); bare --fast, remote_wrap, paths_not_run (T4); --remote (T5); expand_fast_paths importers, the no-count stop (T6).
- docs/tools.md: one row per issue (T3 to T6).
- tests/scripts/test_testcmd_importers_1589.py (T1), test_testcmd_no_count_cause_1591.py (T2), test_run_tests_wait_missing_1593.py (T3), test_run_tests_task_cmd_1579_1617.py (T4), test_run_tests_remote_1602.py (T5), test_run_tests_import_stop_1589_1591.py (T6).

## Task graph

```mermaid
flowchart LR
  T1[importers]
  T3[wait missing summary]
  T2[no_count_cause]
  T4[task cmd paths and bare fast]
  T5[remote run]
  T6[wire importers and cause]
  T8[plan-pass fixes testcmd]
  T7[plan-pass fixes run_tests]
  %% taskgraph
  T1 --> T2
  T3 --> T4
  T4 --> T5
  T5 --> T6
  T2 --> T6
  T2 --> T8
  T8 --> T6
  T6 --> T7
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 importers and the import reason :t1, 0, 957s
  T2 no_count_cause :t2, 957, 947s
  T8 plan-pass fixes in testcmd :t8, 1904, 936s
  T6 import mapping in --fast and the caus :t6, 2883, 985s
  T7 plan-pass fixes in run_tests :t7, 3868, 985s
  section lane 2
  T3 --wait ends on a summary no run write :t3, 0, 936s
  T4 task cmd= paths bare --fast and the r :t4, 936, 995s
  T5 --remote records a run it saw :t5, 1931, 952s
```

critical path: T3 → T4 → T5 → T6 → T7 (80.9 min) · peak width 2 · predicted build 80.9 min · predicted total ≈ 109.4 min

## Section: testcmd

**Probe entry:** none (library functions; each case is a named test)

### T1 importers and the import reason · Complexity 4 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/testcmd.py, tests/scripts/test_testcmd_importers_1589.py
**Components:** 1
**LOC owned:** 150
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 2 Importing tests (#1589)
**Consumes:** none (existing _candidates, _tree_files, resolve, is_test_path, JS_EXT)
**Produces:** testcmd.importers(root: str, sources: list[str], cands: list[str] | None = None) -> dict[str, list[str]]
  e.g. importers(root, ["src/cli/args.ts"]) -> {"src/cli/args.ts": ["test/args.test.ts"]} (test holds `import { parseArgs } from "../src/cli/args";`)
  e.g. importers(root, ["src/cli/index.ts", "src/lonely.ts"]) -> {"src/cli/index.ts": ["test/cli.test.ts"], "src/lonely.ts": []} (test holds `from '../src/cli'`)
  e.g. importers(root, ["pkg/mod.py"]) -> {"pkg/mod.py": ["tests/test_a.py", "tests/test_c.py"]} (`from pkg.mod import f`; `from pkg import mod`)
**Review Focus:** `test_index_and_js_suffix`; `test_python_forms`; `test_bare_specifier_ignored`; `test_affected_import_reason`
**Test code:** tests/scripts/test_testcmd_importers_1589.py loads testcmd like tests/scripts/test_testcmd_affected_847.py does. Each test builds a tmp project (no git, so `_tree_files` walks) with `.superlite/test-cmd.json` `{"language": "typescript", "test": "npx vitest run", "test_file": "npx vitest run {files}"}` (Python cases: `{"language": "python", "test": "pytest"}`):
- `test_ts_relative_import`: the first e.g. line, exact dict.
- `test_index_and_js_suffix`: the second e.g. line; plus `src/util.ts` with `test/util.test.ts` holding `import { u } from "../src/util.js"` -> `["test/util.test.ts"]`.
- `test_every_js_form`: `test/forms.test.ts` holds `export * from '../src/a'`, `const b = require('../src/b')`, `await import("../src/c")`, `import {\n  d,\n} from '../src/d'`, `import '../src/e'`, `vi.mock('../src/f')`: importers of `src/a.ts`..`src/f.ts` each `["test/forms.test.ts"]`.
- `test_bare_specifier_ignored`: `test/x.test.ts` holds `import y from "@scope/args"` and `import z from "args"`: importers of `src/args.ts` -> `[]`.
- `test_python_forms`: `pkg/__init__.py`, `pkg/mod.py`, `pkg/other.py`; tests `tests/test_a.py` `from pkg.mod import f`, `tests/test_b.py` `import pkg.mod as m`, `tests/test_c.py` `from pkg import mod`, `tests/test_d.py` `import mod`, `tests/test_e.py` `from pkg import other`: importers of `pkg/mod.py` -> `["tests/test_a.py", "tests/test_b.py", "tests/test_c.py", "tests/test_d.py"]`; of `pkg/__init__.py` -> all five except `tests/test_d.py`; of `pkg/other.py` -> `["tests/test_e.py"]`.
- `test_python_relative`: `tests/pkg/__init__.py`, `tests/pkg/helpers.py`, `tests/pkg/test_r.py` holding `from .helpers import h`: importers of `tests/pkg/helpers.py` -> `["tests/pkg/test_r.py"]`.
- `test_affected_import_reason`: `select_affected(root, ["src/cli/index.ts"])` with only `test/cli.test.ts` (`from '../src/cli'`, no word `index`): `reasons == {"test/cli.test.ts": "import"}`.
- `test_name_reason_still_first`: `select_affected(root, ["src/cli/args.ts"])` with `test/args.test.ts` importing it: `reasons == {"test/args.test.ts": "name"}`.
- `test_cands_given_skips_walk`: `importers(root, ["src/a.ts"], cands=["test/forms.test.ts"])` with `testcmd._tree_files` monkeypatched to raise: returns the hit.
**Steps:** 1 tests, 2 run: FAIL (record the red summary line), 3 implement `importers` (one read per candidate, a module-level compiled regex per language, an index of resolved targets built once per call) and call it once per `select_affected` call, reusing its `text()` cache through `cands`; 4 run: PASS, plus tests/scripts/test_testcmd_affected_847.py, tests/scripts/test_run_tests_affected_847.py, tests/scripts/test_session_cost_testcmd.py. 5 time `select_affected(".", ["skills/subagent-driven-development/scripts/run_tests.py"])` in this worktree 3 times before and after (python3 -c, in-process) and report both.
**Notes:** strip `#` comments from a Python line before matching; a JS specifier holding `?` or `#` is cut there. Sort each result list.

### T2 no_count_cause · Complexity 3 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/testcmd.py, tests/scripts/test_testcmd_no_count_cause_1591.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 3 Why no test ran (#1591)
**Consumes:** none (existing strip_ansi or its testcmd equivalent)
**Produces:** testcmd.no_count_cause(rc: int, parsed: dict[str, Any], text: str) -> tuple[str, str, list[str]]
  e.g. no_count_cause(1, {"empty": "xcsift summary: 0 passed, 0 failed tests"}, REAL) -> ("filter matched no test", "the filter matched no test", ["maxapp: --only ran 0 tests on platform=macOS: DesignSystemTests/AppKitBlinkFillTests (a parameterized test needs its lab"])
  e.g. no_count_cause(65, {"marker": "** BUILD FAILED **"}, "Compiling A\nerror: no such module 'Foo'\n** BUILD FAILED **\n") -> ("build failed before the tests", "the build failed before the tests ran", ["error: no such module 'Foo'", "** BUILD FAILED **"])
  e.g. no_count_cause(1, {}, "something odd\n\nlast line\n") -> ("no test count", "its filter may select nothing", ["something odd", "last line"])
**Review Focus:** `test_real_maxapp_log`; `test_build_needs_red_exit`; `test_json_lines_never_named`
**Test code:** tests/scripts/test_testcmd_no_count_cause_1591.py; REAL is the archived output body: `{\n  "summary" : {\n    "linker_errors" : 0,\n    "errors" : 0,\n    "warnings" : 0,\n    "failed_tests" : 0\n  },\n  "status" : "success"\n}\nmaxapp: waiting for the build gate (queue; 3 running, 2 waiting)\nmaxapp: --only ran 0 tests on platform=macOS: DesignSystemTests/AppKitBlinkFillTests (a parameterized test needs its labels, Target/Suite/test(label:); Suite is the type name)\n`.
- `test_real_maxapp_log`: the first e.g. line (the line cut to 120 characters).
- `test_filter_lines`: each of `Executed 0 tests, with 0 failures`, `no tests ran in 0.01s`, `No test files found, exiting with code 1`, `collected 0 items`, `error: no tests matched` (rc 1) gives kind `filter matched no test` and that line.
- `test_build_cases`: the second e.g. line; a parsed `error` of `A.swift:3: error: x` with rc 1 gives the build kind; text holding only xcsift JSON with `"errors" : 2` and rc 1 gives the build kind and lines `['"errors" : 2']`; `maxapp: xcodebuild failed` with rc 1 gives the build kind.
- `test_build_needs_red_exit`: the second e.g. text with rc 0 is not the build kind.
- `test_unreadable`: rc 1, `Test Case '-[A.B testX]' passed (0.001 seconds).\nTest Case '-[A.B testY]' failed (0.002 seconds).\n` -> `("summary not read", "the output holds test results run_tests cannot read", [both lines])`.
- `test_fallback`: the third e.g. line.
- `test_json_lines_never_named`: REAL without its two maxapp lines, rc 1 -> the fallback kind with `[]` lines (lines holding only `{}[],` and spaces, and `"key" : value` lines, are never named).
- `test_run_tests_lines_skipped`: a `run_tests: x` line is never named.
- `test_ansi_and_cap`: `\x1b[31m` codes are stripped; at most 3 lines, each at most 120 characters.
**Steps:** 1 tests, 2 run: FAIL (record the red summary line), 3 implement (module-level compiled regexes; order: filter, build when rc != 0, unreadable, fallback = last 2 named lines), 4 run: PASS, plus tests/scripts/test_testcmd_counts_481.py and tests/scripts/test_xcsift_log_lines_1091.py. 5 T1 follow-up (ruling: T1's report measured `select_affected` at 0.24 s, 0.12 s before, because `importers` reads every test file again): give `importers` an optional keyword `texts: dict[str, str] | None = None` that it reads from and fills, pass `select_affected`'s `texts` cache to it, keep 3-argument calls valid; add `test_importers_shares_texts` (a `texts` dict holding a candidate's text is used without reading the file: monkeypatch `Path.read_text` to raise for that path); time `select_affected(".", ["skills/subagent-driven-development/scripts/run_tests.py"])` 3 times in-process before and after and report both; run tests/scripts/test_testcmd_importers_1589.py and tests/scripts/test_testcmd_affected_847.py too.
**Notes:** filter regex, case-insensitive: `\bran 0 tests?\b|\bExecuted 0 tests?\b|\bno tests? ran\b|\bNo test files found\b|\bno tests? (?:found|matched)\b|\bdid not match any tests?\b|\bcollected 0 items\b`. Build lines: `error:` lines first (up to 2), then the `** BUILD FAILED **` or `xcodebuild failed` line, else the JSON count line. Unreadable lines match `^\s*(?:Test (?:Case|Suite) '.*' (?:passed|failed)|[✔✓✗✘]\s|(?:PASS|FAIL)\s+\S|(?:not )?ok \d+\b|--- (?:PASS|FAIL):|test \S+ \.\.\. (?:ok|FAILED))`.

## Section: run_tests

**Probe entry:** none (a CLI; each case is a named test)

### T3 --wait ends on a summary no run writes · Complexity 2 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_wait_missing_1593.py, docs/tools.md
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 4 A missing summary (#1593)
**Consumes:** none (existing wait_background, wait_target, read_pointer, pointer_path, run_meta, jsonfile.write_atomic)
**Produces:** none (wait_background and atomic_write keep their signatures)
**Review Focus:** `test_missing_path_fails_fast`; `test_meta_beside_keeps_waiting`; `test_pointer_names_path_keeps_waiting`
**Test code:** tests/scripts/test_run_tests_wait_missing_1593.py runs `run_tests.py` as a subprocess like tests/scripts/test_0_3_1_scripts.py does:
- `test_missing_path_fails_fast`: `--wait <tmp>/nope.json --timeout 30`: returncode 2 in under 5 s; stderr holds `run_tests: no such summary: ` and the path and `(no run writes it)`.
- `test_missing_folder_fails_fast`: `--wait <tmp>/gone/s.json`: returncode 2, same line.
- `test_meta_beside_keeps_waiting`: write `<tmp>/s.meta` (as start_background writes it, `{}` is enough) and no summary; `--wait <tmp>/s.json --timeout 1`: returncode is not 2-with-`no such summary` (the timeout line `no result yet` is printed).
- `test_pid_beside_keeps_waiting`: a `<tmp>/s.pid` holding the pid of a running `sleep 30` (killed in `finally`): timeout line, not `no such summary`.
- `test_pointer_names_path_keeps_waiting`: a pointer (rt.pointer_path of the default summary in a tmp project) whose `summary` is the path: timeout line.
- `test_existing_summary_unchanged`: a finished summary file at the path: exit 0 and the usual `tests (...)` line.
- `test_atomic_write_uses_jsonfile`: monkeypatch `rt.jsonfile.write_atomic` with a recorder; `rt.atomic_write(p, "x")` calls it once with `(p, "x")`.
**Steps:** 1 tests, 2 run: FAIL (record the red summary line), 3 implement the check at the top of wait_background for an explicit `a.wait_path` only (use the same suffix helpers start_background uses for `.pid`, `.meta`, `.lockwait`), and `atomic_write` as `jsonfile.write_atomic(path, text)` with `import jsonfile` beside `import testcmd`; 4 docs/tools.md: one row `run_tests --wait missing summary (#1593)` saying the rule; 5 run: PASS, plus tests/scripts/test_0_3_1_scripts.py and tests/scripts/test_full_suite_lock_480.py.
**Notes:** read tests/scripts/test_full_suite_lock_480.py (it builds a summary path by hand and waits on it) before choosing the signals; it must stay green.

### T4 task cmd= paths, bare --fast and the remote wrapper · Complexity 5 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_task_cmd_1579_1617.py, docs/tools.md
**Components:** 2
**LOC owned:** 150
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 1 Paths a task cmd= does not run (#1579), 6 A bare --fast with a task cmd= (#1617)
**Consumes:** none (existing task_cmd_spec, _remote_word, is_remote_command, testcmd.config_source, summary_line, write_summary, usage_error)
**Produces:** run_tests.remote_wrap(remote: str, cmd: str) -> str | None
  e.g. remote_wrap("maxapp remote --timeout 40 --kind file 'bunx vitest run {files}'", "bun run check:adr") -> "maxapp remote --timeout 40 --kind file 'bun run check:adr'"
  e.g. remote_wrap("uv run pytest {files}", "bun x") -> None
  e.g. remote_wrap("maxapp remote 'a {files}'", "maxapp remote 'b'") -> None
**Review Focus:** `test_bare_fast_runs_task_cmd`; `test_paths_not_named_are_listed`; `test_task_cmd_goes_remote`; `test_local_fast_command_keeps_cmd_local`
**Test code:** tests/scripts/test_run_tests_task_cmd_1579_1617.py builds a tmp project and plan as tests/scripts/test_run_tests_cause_778_793.py does (python project `{"language": "python", "test": "pytest"}` unless named) and runs run_tests.py as a subprocess:
- `test_bare_fast_runs_task_cmd`: T1 `**Tests:** fast cmd=echo hi > ran.txt`; `--fast --task T1 --plan P`: returncode 0, `ran.txt` exists, stderr holds `run_tests: T1 runs its **Tests:** cmd: `.
- `test_bare_fast_needs_cmd`: T1 without cmd=, and no --task at all: each returncode 2, stderr holds `--fast needs PATHS; only --task Tn whose **Tests:** line has cmd= runs without them`.
- `test_paths_not_named_are_listed`: cmd=`sh tests/a.sh` (the file exits 0); `--fast tests/a.sh tests/b.sh tests/c.py --task T1 --plan P`: stderr holds `run_tests: --fast paths not run: tests/b.sh, tests/c.py (T1's **Tests:** cmd= runs instead); run them without --task: run_tests --fast tests/b.sh tests/c.py` and still `--fast paths are not passed to T1's **Tests:** cmd=`; the summary JSON has `paths_not_run == ["tests/b.sh", "tests/c.py"]`.
- `test_all_named_lists_nothing`: `--fast tests/a.sh --task T1`: no `paths not run` line, no `paths_not_run` key; cmd=`cd sub && sh ./a.sh` with `--fast sub/a.sh`: none either.
- `test_summary_line_names_paths_not_run`: `rt.summary_line({"mode": "fast", "passed": 1, "failed": 0, "paths_not_run": ["a", "b", "c", "d"]}) == "tests (fast): 1 passed, 0 failed; --fast paths not run: a, b, c (+1 more)"`.
- `test_remote_wrap`: the three e.g. lines.
- `test_task_cmd_goes_remote`: a fake `maxapp` script first on PATH that appends its argv (one per line) to `maxapp.args` and runs its last argument with `sh -c`; test-cmd.json `{"language": "typescript", "test": "maxapp remote 'vitest run'", "test_file": "maxapp remote --kind file 'vitest run {files}'"}` (no package.json); T1 cmd=`echo hi > ran.txt`; `--task T1 --plan P`: returncode 0; `maxapp.args` lines are `remote`, `--kind`, `file`, `echo hi > ran.txt`; stderr holds `run_tests: T1's **Tests:** cmd= runs through maxapp remote, as the project's fast command does: maxapp remote --kind file 'echo hi > ran.txt'`.
- `test_local_fast_command_keeps_cmd_local`: test `maxapp remote 'pytest'`, test_file `pytest {files}`: no `maxapp.args`, no `runs through maxapp remote` line.
- `test_remote_cmd_not_wrapped_twice`: cmd=`maxapp remote 'echo hi'` under the remote config: `maxapp.args` holds one `remote` call whose last line is `echo hi`.
**Steps:** 1 tests, 2 run: FAIL (record the red summary line), 3 `--fast` to `nargs="*"` (a bare `--fast` is `[]`; check every `a.fast` truthiness test still means what it meant), the bare-fast rule in run_main or run() before any tree work, `remote_wrap` beside `remote_args` using `_remote_word`, the wrap inside `task_cmd_spec` (the fast command is `testcmd.config_source(root)[0]`'s `test_file`, else `test`), the `PATHS_NOT_RUN` module global reset per run like `DROPPED`, written by write_summary as `paths_not_run` and shown by summary_line; 4 docs/tools.md: one row `run_tests --task Tn cmd= paths and bare --fast (#1579, #1617)`; 5 run: PASS, plus tests/scripts/test_run_tests_cause_778_793.py, tests/scripts/test_fleet_io_task_cmd_475.py, tests/scripts/test_run_tests_593.py and every tests/scripts file that passes `--fast` (grep `"--fast"`; run them in one run_tests call).
**Notes:** a listed path counts as named when one cmd= word (shlex.split, else str.split), posixpath-normalised, equals it, ends with `/` + it, or it ends with `/` + that word.

### T5 --remote records a run it saw · Complexity 5 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_remote_1602.py, docs/tools.md
**Components:** 1
**LOC owned:** 130
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 5 A remote run (#1602)
**Consumes:** none (existing run_other, record_run, write_summary, finish_run, project_spec, start_background, wait_background)
**Produces:** none (a new `--remote CMD` flag; `--scope` now also applies to it)
**Review Focus:** `test_remote_records_green`; `test_remote_no_count_stops`; `test_remote_opens_no_incident`; `test_remote_background_then_wait`
**Test code:** tests/scripts/test_run_tests_remote_1602.py: tmp project `{"language": "python", "test": "pytest -q", "setup": "touch setup.ran"}`, run_tests.py as a subprocess; GREEN is `printf '=== 3 passed, 1 skipped in 0.50s ===\n'`, RED is `printf '=== 1 failed, 2 passed in 0.40s ===\n'; exit 1`:
- `test_remote_records_green`: `--remote GREEN`: returncode 0; the summary has passed 3, failed 0, skipped 1, `scope == "remote"`, `recorded == GREEN`; the ledger's last `- tests` line matches `^- tests remote passed=3 failed=0 skipped=1 seconds=[\d.]+ recorded$`; finish.py's `test_result(ledger)` (loaded by path) returns a run with mode `remote` and `recorded` True; `setup.ran` does not exist.
- `test_remote_red`: `--remote RED`: returncode 1; summary failed 1, passed 2; ledger line `- tests remote passed=2 failed=1 skipped=0 seconds=... recorded`.
- `test_remote_no_count_stops`: `--remote "echo hello"`: returncode 1; summary `error` starts `no tests ran:`; no new `- tests` ledger line.
- `test_remote_scope`: `--remote GREEN --scope full`: returncode 2, stderr holds `--scope must be one word other than full or fast`; `--scope ci`: ledger line starts `- tests ci passed=3`.
- `test_remote_refuses_other_modes`: `--remote GREEN` with `--task T1`, with `--fast a.py`, with `--full`, with `--record`: each returncode 2.
- `test_remote_opens_no_incident`: `--remote RED`: `.superlite/incidents.jsonl` gains no line.
- `test_remote_background_then_wait`: `--remote GREEN --background`, then `--wait` on its printed summary: returncode 0, the wait output holds `3 passed`.
- `test_remote_takes_env`: `--remote "sh -c 'printf \"=== \$N passed in 0.1s ===\\n\"'" --env N=4`: summary passed 4.
- `test_remote_red_exit_without_count_records_nothing` (plan pass astra-1): `--remote "echo 'ssh: connect to host x port 22: Connection refused'; exit 255"`: returncode 1; summary `error` starts `no tests ran:`; no new `- tests` ledger line; the summary's `failed` is 0 (no synthesized failure is recorded).
- `test_remote_every_exit_keeps_incidents` (plan pass astra-2, sol-1): seed `.superlite/incidents.jsonl` with one open incident line; after `--remote GREEN`, `--remote RED`, `--remote "echo hello"`, `--remote "no-such-cmd-1602"` and `--remote "sleep 5" --limit 1` (or the flag run_other's LimitHit reads) the file's bytes are unchanged and no `no-result-*.log` file appears.
- `test_remote_background_summary_has_scope` (sol-1): `--remote GREEN --background`, then `--wait`: the summary JSON the wait read holds `scope` and `recorded`.
**Steps:** 1 tests, 2 run: FAIL (record the red summary line), 3 implement: argparse `--remote CMD` (refused with --task, --fast, --full, --affected, --record, --wait; exit 2); a spec like task_cmd_spec's but `language` = the project's, `command` = CMD, `junit` "", setup "", `source` "remote" (run_other then skips the run folder lookup as for "plan"); run it through run_other with label `remote`; finish the run as record_run does (summary `scope` and `recorded` keys from the summary's first write, pointer kept for --background, the `recorded` ledger line only when the output held an observed count: `counted` true, never a synthesized failure), with no incident, no-result log, stamp, check, full-suite lock or suite_time on every exit path (green, red, no count, command not found, limit), so every `record_no_result` and incident call run_other makes is skipped for a `remote` run; 4 docs/tools.md: one row `run_tests --remote CMD (#1602)` naming the record it writes and that finish reads it as `tests (W, recorded)`; 5 run: PASS, plus tests/scripts/test_run_tests_593.py, tests/scripts/test_run_state_defaults_1131.py, tests/scripts/test_0_3_1_scripts.py, tests/scripts/test_docs_607_tools_tests.py.
**Notes:** read record_run, finish_run and the `ENV_MODE` handling before writing; the stdout last line stays `P F S SEC` as in every run.

### T6 import mapping in --fast and the cause in the stop · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_import_stop_1589_1591.py, docs/tools.md, tests/scripts/test_run_tests_cause_778_793.py, tests/scripts/test_run_tests_usage_1173.py
**Components:** 2
**LOC owned:** 110
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 2 Importing tests (#1589), 3 Why no test ran (#1591)
**Consumes:** testcmd.importers(root: str, sources: list[str], cands: list[str] | None = None) -> dict[str, list[str]] (T1) · testcmd.no_count_cause(rc: int, parsed: dict[str, Any], text: str) -> tuple[str, str, list[str]] (T2) · testcmd.test_files(root: str) -> list[str] (T8)
**Produces:** none (expand_fast_paths keeps its signature)
**Review Focus:** `test_fast_py_source_importers_without_related`; `test_stop_names_filter_cause`; `test_stop_reason_fits_400`
**Test code:** tests/scripts/test_run_tests_import_stop_1589_1591.py; the expand cases run in-process with `monkeypatch.chdir(tmp)` and T1's project layouts:
- `test_fast_ts_source_runs_importers`: `rt.expand_fast_paths(["src/cli/args.ts"]) == ["test/args.test.ts"]`; stderr holds `run_tests: --fast src/cli/args.ts: runs 1 test file(s) that import it: test/args.test.ts`.
- `test_fast_py_source_related_plus_importers`: `pkg/mod.py`, `tests/test_mod.py`, `tests/test_other.py` (`from pkg.mod import f`): `["tests/test_mod.py", "tests/test_other.py"]`.
- `test_fast_py_source_importers_without_related`: no `tests/test_mod.py`: `["tests/test_other.py"]`, no FileNotFoundError.
- `test_fast_source_without_importers_unchanged` (plan pass astra-6): `src/lonely.ts` -> `["src/lonely.ts"]`; `pkg/lonely.py` with no test: FileNotFoundError under the built-in pytest runner (a config whose resolve gives `python` True), pass-through under the explicit `"test": "pytest"` config, each as today; a collected test path passes through unread.
- `test_fast_test_dir_helper_maps_to_importers` (astra-5, sol-6): T1's `tests/pkg/helpers.py` layout: `rt.expand_fast_paths(["tests/pkg/helpers.py"]) == ["tests/pkg/test_r.py"]` (a path under a test folder that `testcmd.test_files` does not list is a source); with a fake test_file command that writes its `{files}` to a file, `run_tests --fast tests/pkg/helpers.py` hands it `tests/pkg/test_r.py`.
- `test_stop_names_filter_cause`: test-cmd.json `{"language": "swift", "test": "sh fake.sh", "test_file": "sh fake.sh {files}"}`, `fake.sh` prints T2's REAL and exits 1; a full run (end to end, as tests/scripts/test_testcmd_counts_481.py::test_run_tests_xcsift_zero_stops does): summary `error` starts `no tests ran: exit 1 from `, holds `with no test count; the filter matched no test; log: maxapp: --only ran 0 tests`, ends `; runner: xcsift summary: 0 passed, 0 failed tests`; the newest incident's target starts `filter matched no test (runner: xcsift summary`.
- `test_stop_build_cause` (plan pass sol-2): fake prints a zero-count xcsift JSON whose summary has `"errors" : 1` and no `errors[]` entries, then `maxapp: xcodebuild failed`, exit 1 (first check this output reaches the no-count stop: no parsed `error`); `error` holds `the build failed before the tests ran; log: ` and `maxapp: xcodebuild failed`. A parsed `path:N: error:` line stays #912's red result (tests/scripts/test_run_tests_build_error_912.py unchanged).
- `test_old_filter_kinds_renamed` (sol-3): in tests/scripts/test_run_tests_cause_778_793.py `test_target_names_no_test_count_runner` now expects the target to start `filter matched no test (runner: No test files found); exit 0 from `` ` ``, and in tests/scripts/test_run_tests_usage_1173.py `test_non_pytest_exit_4_stays_a_no_result_stop` expects `filter matched no test (runner: no tests ran in 0.01s); exit 4 from `` ` ``; `test_target_names_no_test_count` (`echo hello`) keeps `no test count; exit 0 from `` ` ``.
- `test_stop_fallback_keeps_text`: fake prints the zero JSON and `odd line`, exit 1: `error` holds `with no test count; its filter may select nothing; log: odd line`.
- `test_stop_reason_fits_400`: a 300-character command name: `error` is at most 400 characters and still ends with the `runner:` part.
**Steps:** 1 tests, 2 run: FAIL (record the red summary line), 3 expand_fast_paths per Design 2 (one `testcmd.importers` call for all source paths of the call; a path under a test folder that `testcmd.test_files(".")` does not list counts as a source); the stop in run_other per Design 3: reason `no tests ran: exit R from `CMD` with no test count; <cause>` + `; log: ` + lines joined by ` | ` (when any), cut so the reason plus the runner part fits 400 characters, kind = the cause's kind + the runner part as today; 4 docs/tools.md: rows `run_tests importing tests (#1589)` and `run_tests no-count cause (#1591)` (keep every phrase tests/scripts/test_docs_*.py pin, grep `no tests ran` and `runner:`); 5 run: PASS, plus tests/scripts/test_testcmd_counts_481.py, test_run_tests_build_error_912.py, test_xcsift_log_lines_1091.py, test_run_tests_paths_claims.py, test_run_tests_usage_1173.py, test_run_tests_fast_mapping_597.py, test_run_tests_cause_778_793.py, test_run_tests_no_result_trace.py, test_session_cost_testcmd.py, test_docs_b158_tools.py, test_docs_b95_tools.py, test_docs_b95_testing.py; 6 time `expand_fast_paths(["skills/subagent-driven-development/scripts/testcmd.py"])` in this worktree 3 times and report.
**Notes:** a pinned test that asserts the old reason text exactly changes only where the new `; log:` part or the new cause is the point; name each such change in the report.

### T8 plan-pass fixes in testcmd · Complexity 3 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/testcmd.py, tests/scripts/test_testcmd_plan_pass_b506.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 2 Importing tests (#1589), 3 Why no test ran (#1591)
**Consumes:** none (existing importers, select_affected, no_count_cause, _candidates, resolve)
**Produces:** testcmd.test_files(root: str) -> list[str]
  e.g. test_files(root) -> ["tests/pkg/test_r.py", "tests/test_a.py"] (T1's Python layout plus `tests/test_a.py`; `tests/pkg/helpers.py` and `tests/pkg/__init__.py` are not listed)
  e.g. test_files(root) -> ["test/args.test.ts"] (T1's TS layout)
**Review Focus:** `test_build_marker_beats_zero_tests`; `test_affected_test_dir_helper`
**Test code:** tests/scripts/test_testcmd_plan_pass_b506.py reuses T1's and T2's layouts and REAL by import from their test files where they are module-level, else rebuilds them:
- `test_build_marker_beats_zero_tests` (plan pass astra-7): `no_count_cause(65, {"marker": "** BUILD FAILED **"}, "Executed 0 tests, with 0 failures\nerror: no such module 'Foo'\n** BUILD FAILED **\n")` gives kind `build failed before the tests`; the same with a parsed `error` and rc 1, and with a `maxapp: xcodebuild failed` line and rc 1; `no_count_cause(1, {}, "error: no tests matched\n")` stays `filter matched no test`; with rc 0 the marker does not win.
- `test_affected_test_dir_helper` (astra-5, sol-6): `select_affected(root, ["tests/pkg/helpers.py"])["selected"]` holds `tests/pkg/test_r.py`; a support module whose stem no test names (`tests/support/zz_util.py`, imported by `tests/test_q.py` as `from tests.support.zz_util import q`) selects `tests/test_q.py` with reason `import`.
- `test_test_files`: the two e.g. lines.
**Steps:** 1 tests, 2 run: FAIL (record the red summary line), 3 implement: in no_count_cause a non-zero exit with a `** BUILD FAILED **` marker, a parsed `error` or an `xcodebuild failed` line is the build cause before the filter rule (a bare `error:` line alone is not); select_affected looks up importers for every changed path that is not itself a collected test file; `test_files(root)` is `_candidates(root, <resolved language>)` sorted; 4 run: PASS, plus tests/scripts/test_testcmd_no_count_cause_1591.py, tests/scripts/test_testcmd_importers_1589.py, tests/scripts/test_testcmd_affected_847.py.
**Notes:** update a T2 test only where the new build precedence is the point, and name it in the report.

### T7 plan-pass fixes in run_tests · Complexity 4 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_plan_pass_b506.py, tests/scripts/test_run_tests_task_cmd_1579_1617.py, tests/scripts/test_run_tests_wait_timeout_823.py, tests/scripts/test_run_tests_no_result_trace.py, docs/tools.md
**Components:** 2
**LOC owned:** 120
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 1 Paths a task cmd= does not run (#1579), 4 A missing summary (#1593), 6 A bare --fast with a task cmd= (#1617)
**Consumes:** none (existing wait_background, read_pointer, pointer_path, task_cmd_spec, remote_wrap, the --background parent's gates)
**Produces:** none
**Review Focus:** `test_wait_on_publication_destination`; `test_bad_pointer_summary`; `test_background_task_cmd_skips_parent_node_guard`
**Test code:** tests/scripts/test_run_tests_plan_pass_b506.py, run_tests.py as a subprocess unless named:
- `test_wait_on_publication_destination` (plan pass astra-4): start `run_tests --fast <a slow passing test> --background` in a tmp project, then at once `--wait .superlite/test-summary.json` (the publication destination the pointer belongs to): no `no such summary`, and it ends with the run's result.
- `test_bad_pointer_summary` (sol-7): a pointer `{"id": "x"}` and one `{"id": "x", "summary": 3}` beside the default summary: `--wait <tmp>/nope.json` exits 2 with `no such summary`, no traceback.
- `test_duplicate_basenames_listed` (astra-3, sol-5): cmd=`cd unit && sh a.sh`; `--fast unit/a.sh integration/a.sh --task T1`: both are listed as not run (a path counts as named only when a cmd= word, posixpath-normalised, equals it); cmd=`sh tests/a.sh` with `--fast tests/a.sh` lists nothing.
- `test_background_task_cmd_skips_parent_node_guard` (astra-8, sol-4): Node project (package.json with a devDependency, no node_modules), test `npx vitest run`, test_file `maxapp remote --kind file 'vitest run {files}'` with T4's fake `maxapp` on PATH; T1 cmd=`echo hi > ran.txt`; `--fast --task T1 --plan P --background` then its `wait:` line: green, `maxapp.args` ends with `echo hi > ran.txt`, no `node_modules missing`.
- In tests/scripts/test_run_tests_task_cmd_1579_1617.py `test_all_named_lists_nothing`: the `cd sub && sh ./a.sh` case now lists `sub/a.sh`.
- In tests/scripts/test_run_tests_wait_timeout_823.py `test_timeout_line_unchanged_without_meta`: set up what a just-started background run has before its meta (a pointer naming `s.json`), so the run counts as live; the asserted line stays as it is.
- In tests/scripts/test_run_tests_no_result_trace.py (T6's kind change): `test_zero_count_stop_names_command_exit_and_log` and `test_long_command_is_cut_in_target_and_incident` feed `Executed 0 tests`, so their target now starts `filter matched no test; exit 0 from `; change only that expectation.
**Steps:** 1 tests, 2 run: FAIL (record the red summary line), 3 implement: T3's check also keeps waiting when PATH's own pointer (`pointer_path(PATH)`) names a run, and treats a pointer whose `summary` is not a non-empty string as none; T4's named rule becomes exact equality only; the --background parent resolves `task_cmd_spec(a)` first and skips its Node and runner gates when a task cmd= will run (the child checks the command it runs); 4 docs/tools.md: adjust the #1579 and #1593 rows; 5 run: PASS, plus tests/scripts/test_run_tests_wait_missing_1593.py, tests/scripts/test_run_tests_wait_timeout_823.py, tests/scripts/test_run_tests_task_cmd_1579_1617.py, tests/scripts/test_0_3_1_scripts.py, tests/scripts/test_full_suite_lock_480.py, tests/scripts/test_fleet_io_task_cmd_475.py.
**Notes:** find the parent's gates by grepping `node_modules missing` and `no test command found` in run_tests.py; read ruling 76 in .superlite/research/rulings.txt.

## Review Focus

Package run_tests and testcmd, app type CLI and library: categories protocol (argparse modes, the --wait contract, maxapp remote quoting), parsing (import specifiers, log line regexes), state (summary keys, ledger lines, incidents), file (missing paths, pointer and pid files). Specific risks: a bare `--fast` that some caller passes as `[]` today; a wrapped remote cmd= whose quotes break; an import regex that reads a comment or a string as an import; a no-count cause that turns a real build failure into "filter matched no test".

## Self-review

- Coverage: Design 1 and 6 to T4, 2 to T1 and T6, 3 to T2 and T6, 4 to T3, 5 to T5.
- T3 to T6 form one chain because each owns run_tests.py and docs/tools.md; T1 to T2 because both own testcmd.py; T6 runs T1's and T2's code.
- docs/tools.md is in no started batch's brief list, but three running plans own it (lint OVERLAP): the rows are additions; named in notes.md.
