# B457: commit_task's import check never runs a file whose top-level code starts work (#1457)

**Goal:** commit_task compiles, and never imports, a touched Python file whose module-level code starts work (a call into subprocess, os.system and its family, concurrent.futures, threading, multiprocessing, asyncio.run) or makes a top-level call outside `if __name__ == "__main__":` that is no known setup call; the task's output names each such file as compiled only; a normal module with a broken import still fails the check.
**Architecture:** commit_task.py gains `starts_work(path)` (ast, beside #1068's `runs_on_import`); `import_errors` drops the files it flags before the import driver starts and adds one `skip` note per file, which `commit_one` already prints as `import check skipped (<msg>): F`. Docs: one new docs/tools.md row and the module docstring.
**Tech stack:** Python 3 stdlib (ast), pytest via `sl run_tests`.
**Spec:** docs/plans/2026-12-03-commit-task-starts-work-b457.md (this file, section Design; issue #1457).
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/commit_task.py, tests/scripts/test_commit_task_starts_work_1457.py (new), docs/tools.md (one new row only). Never edit pyproject.toml (B416 holds it), agents/package-reviewer.md, skills/subagent-driven-development/scripts/guard_tools.py (B458) or skills/subagent-driven-development/scripts/backlog_run.py (B459).
- #1068's path stays byte-for-byte in behaviour: `runs_on_import`, its `script: top-level code runs the program` note and the `no module name` note are unchanged; tests/scripts/test_commit_task_import_env_1068.py, test_commit_import_gate_471.py, test_commit_import_packages.py and test_commit_task_import_839.py stay green unchanged. The existing docs/tools.md rows stay byte-identical (tests/scripts/test_docs_tools_1087.py pins the #1068 row).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b457-commit-task-import-check-no-run/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Issue #1457: the import check imports every touched module; #1068 keeps out only a file whose top-level code reads `sys.argv`, parses arguments or exits. bench/experiments/e4_review.py, e5_tiers.py and e8_detail.py start a `ThreadPoolExecutor` at module level and e2_e6_cache.py calls `run_claude(...)` at module level; importing them started about 22 paid `claude -p` runs. Expected: such a file is never executed by the check; when unsure, compile only; the result names the files that were only compiled.

`starts_work(path) -> str | None` reads the file with ast and walks its module-level code: every statement that runs on import (module body, the bodies of module-level if/elif/else, for, while, with, try/except/else/finally, match and class statements) and the expressions inside them, never a def or async def statement (decorators and defaults included), never a lambda body, never the body of `if __name__ == "__main__":` (its else branch counts; `_is_main_guard` decides). It returns None for a file that cannot be read or parsed.
- Names resolve through the file's own imports (all Import and ImportFrom nodes, ast.walk): `import a.b` binds `a`; `import a.b as c` binds `c` to `a.b`; `from a.b import c as d` binds `d` to `a.b.c`; a relative import binds nothing. A callee `Name` or `Attribute` chain over a `Name` resolves to a dotted name; any other callee keeps only its last attribute.
- Rule 1, work starters: a call (anywhere in that code, assignments, with items and arguments included) whose resolved name starts with `subprocess.` or `concurrent.futures.`; is one of `os.system`, `os.popen`, `os.fork`, `os.forkpty`, `os.startfile`, `pty.spawn`, `asyncio.run`, `asyncio.create_subprocess_exec`, `asyncio.create_subprocess_shell`, `threading.Thread`, `threading.Timer`, `_thread.start_new_thread`, `_thread.start_new`; starts with `os.exec`, `os.spawn` or `os.posix_spawn`; starts with `multiprocessing.` and ends in `.Process`, `.Pool`, `.ThreadPool` or `.Manager`; or whose last name part (resolved or not) is `ThreadPoolExecutor`, `ProcessPoolExecutor`, `Popen`, `run_until_complete` or `run_forever`. Reason: `top-level code starts work: <resolved name> at line <N>`.
- Rule 2, unguarded top-level calls: an expression statement in that code whose value is a call (or holds a call outside a lambda; the first one ast.walk meets is named) whose callee is no setup call. Setup calls: a resolved name starting with `sys.path.`, `os.environ.`, `logging.` or `warnings.`; one of `sys.setrecursionlimit`, `sys.set_int_max_str_digits`, `csv.field_size_limit`, `atexit.register`, `faulthandler.enable`, `mimetypes.add_type`, `mimetypes.init`, `locale.setlocale`, `random.seed`, `codecs.register`, `copyreg.pickle`; or `X.m(...)` with `X` a bare name the file's imports do not bind and `m` one of append, extend, insert, update, add, setdefault, discard, remove, pop, clear, sort (a module-level container such as `PROBES.append(...)`, `__all__.extend(...)`). Reason: `top-level call <callee> at line <N> outside if __name__ == "__main__"`, callee as `ast.unparse(call.func)` cut to 60 characters.
- The first rule 1 hit in source order wins; else the first rule 2 hit; else None.

`import_errors`: after `scripts` (#1068), `work = {f: why for f in files if f not in scripts and (why := starts_work(Path(root) / f))}`; for each, in file order, `notes.append(("skip", f, 0, f"compiled only: {why}"))` when notes is not None; `files` becomes the rest. This happens before `_pyrun.project_env` runs, and with no file left the function returns `[]` without starting a process. `commit_one` prints the note unchanged: `import check skipped (compiled only: top-level code starts work: subprocess.run at line 2): bench/exp.py`. py_compile still checks every file first.

Ruling: detect by the file's own module-level code (the issue's first option) rather than importing only files another module imports (because the second needs a project-wide import scan per commit and still runs a script a test imports) (lead's ruling).
Ruling: a top-level expression-statement call is work unless it is a listed setup call (because 82 of the 91 repo modules with such calls call only `sys.path.insert`, and treating those as work would drop the import check for superlite's own scripts; the issue's safe default holds for every other call) (lead's ruling).
Ruling: the compiled-only files are named by the existing per-file stderr note `import check skipped (compiled only: ...): F`, not a new stdout line (because stdout of a one-task call is the bare SHA that callers read) (lead's ruling).
Ruling: a checked module's own imports still run as they would in the project (a flagged file imported by another checked module, a flagged package `__init__.py` run by its submodule's import); only the direct import of a flagged file is dropped (because that is production's own import path, and the issue names the files the check imports) (lead's ruling) (superseded).
Rulings from the final review rounds (they replace the plan text above where they differ):
Ruling: [scope] a checked file whose import would run a work starter (its package `__init__.py` or a project file in its module-level import closure, any depth, in the batch or not) is compiled only too (`imports_work`); only rule 1 reasons pass through the closure, a top-level call statement in an imported file does not count (FR1, FR5) (lead's ruling).
Ruling: decorators and default values of def and lambda count as module-level code; `if TYPE_CHECKING:` bodies do not; aliases come only from imports that run at import (FR2, FR3, FR7) (lead's ruling).
Ruling: `starts_work` and `imports_work` are a static best effort: `importlib.import_module`, `__import__`, `getattr`, `exec` and modules or callables rebound to other names (besides a logger or a multiprocessing context) are out of scope; a finding about one is a Follow-up, not a fix (lead's ruling).
Ruling: test_commit_task_import_839.py and test_commit_task_stub_1174.py fixtures block or reach a stub through an assignment (`_ = time.sleep(60)`, `_ = register_read()`), since a bare top-level call statement is compiled only (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  CO["commit_one: py_compile all"] --> IE["import_errors(files, roots, root, notes, stubs)"]
  IE --> RO["runs_on_import (#1068, unchanged)"]
  IE --> SW["starts_work(path) -> reason | None"]
  SW -->|"reason"| N["notes: (skip, f, 0, compiled only: reason)"]
  IE -->|"other files"| DR["IMPORT_DRIVER subprocess"]
  N --> P["stderr: import check skipped (compiled only: ...): F"]
```

## File structure

- skills/subagent-driven-development/scripts/commit_task.py: `starts_work`, the filter in `import_errors`, its docstring and the module docstring (T1).
- tests/scripts/test_commit_task_starts_work_1457.py: T1's tests.
- docs/tools.md: one new row after the `commit_task` import check (#1068) row (T1).

## Task graph

```mermaid
flowchart LR
  T1[compile only for work starters]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 compile only for work starters :t1, 0, 274s
```

critical path: T1 (4.6 min) · peak width 1 · predicted build 4.6 min · predicted total ≈ 16.0 min

## Import check

### T1 compile only for work starters · Complexity 4 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/commit_task.py, tests/scripts/test_commit_task_starts_work_1457.py, docs/tools.md
**Components:** 2
**LOC owned:** 190
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 5 min (2 components, about 190 LOC, fast tests)
**Covers:** Design
**Consumes:** commit_task.runs_on_import(path) -> bool (existing) · commit_task._is_main_guard(test) -> bool (existing) · commit_task.import_errors(files, roots=None, root=".", notes=None, stubs=None) -> list (existing)
**Produces:** commit_task.starts_work(path) -> str | None
  e.g. `starts_work(p)` for `import subprocess\nsubprocess.run(["true"])\n` -> `"top-level code starts work: subprocess.run at line 2"`
  e.g. `starts_work(p)` for `def main():\n    pass\nmain()\n` -> `'top-level call main at line 3 outside if __name__ == "__main__"'`
  e.g. `starts_work(p)` for `import threading\n_LOCK = threading.Lock()\n` -> `None`
**Review Focus:** deep and state: `test_starts_work_flags` (every flag case), `test_starts_work_leaves_modules_alone` (every None case), `test_marker_script_never_runs_in_commit`, `test_broken_import_still_fails_beside_a_work_file`, `test_all_work_files_start_no_process`, `test_experiment_scripts_are_compiled_only`
**Test code (contracts):** tests/scripts/test_commit_task_starts_work_1457.py, built on the helpers tests/scripts/test_commit_task_import_env_1068.py imports (`write`, `repo_with`, `task`, `commit`, `SCRIPTS`):
- `test_starts_work_flags` (parametrized; file written to `tmp_path / "m.py"`; expected reason exact):
  `import subprocess\nsubprocess.run(["true"])\n` -> `top-level code starts work: subprocess.run at line 2`;
  `from subprocess import Popen as P\nx = P(["true"])\n` -> `... subprocess.Popen at line 2`;
  `import os\nos.system("true")\n` -> `... os.system at line 2`;
  `from concurrent.futures import ThreadPoolExecutor\nwith ThreadPoolExecutor(2) as ex:\n    pass\n` -> `... concurrent.futures.ThreadPoolExecutor at line 2`;
  `import concurrent.futures as cf\nPOOL = cf.ProcessPoolExecutor()\n` -> `... concurrent.futures.ProcessPoolExecutor at line 2`;
  `import threading\nthreading.Thread(target=print).start()\n` -> `... threading.Thread at line 2`;
  `import multiprocessing as mp\np = mp.Pool(2)\n` -> `... multiprocessing.Pool at line 2`;
  `import asyncio\nasync def main():\n    pass\nasyncio.run(main())\n` -> `... asyncio.run at line 4`;
  `import subprocess\nif True:\n    OUT = subprocess.check_output(["true"])\n` -> `... subprocess.check_output at line 3`;
  `import subprocess\nclass C:\n    v = subprocess.run(["true"])\n` -> `... subprocess.run at line 3`;
  `import subprocess\nif __name__ == "__main__":\n    pass\nelse:\n    subprocess.call(["true"])\n` -> `... subprocess.call at line 5`;
  `from pathlib import Path\nOUT = Path("r")\nOUT.mkdir(exist_ok=True)\nfrom concurrent.futures import ThreadPoolExecutor\nwith ThreadPoolExecutor(4) as ex:\n    list(ex.map(str, [1]))\n` -> `... concurrent.futures.ThreadPoolExecutor at line 5` (rule 1 wins);
  `def main():\n    pass\nmain()\n` -> `top-level call main at line 3 outside if __name__ == "__main__"`;
  `print("hi")\n` -> `top-level call print at line 1 outside if __name__ == "__main__"`;
  `import sys\nsys.path.insert(0, ".")\nfrom pathlib import Path\nout = Path("r")\nout.mkdir(exist_ok=True)\n` -> `top-level call out.mkdir at line 5 outside if __name__ == "__main__"`;
  `for n in range(2):\n    print(n)\n` -> `top-level call print at line 2 outside if __name__ == "__main__"`.
- `test_starts_work_leaves_modules_alone` (parametrized, each -> None): a subprocess.run inside a def; `import subprocess\nif __name__ == "__main__":\n    subprocess.run(["true"])\n    main()\n`; `import threading\n_LOCK = threading.Lock()\n`; `import sys, os, logging, warnings\nsys.path.insert(0, "x")\nos.environ.setdefault("A", "1")\nlogging.basicConfig()\nwarnings.filterwarnings("ignore")\n`; `PROBES = []\nPROBES.append(dict(a=1))\n__all__ = []\n__all__.extend(["x"])\n`; `"""doc"""\nimport re\nPAT = re.compile("x")\n`; `import subprocess\nrunner = lambda: subprocess.run(["true"])\n`; `import subprocess\n@staticmethod\ndef f(x=1):\n    subprocess.run(["true"])\n`; also `def (:\n` and a missing path.
- `test_superlite_modules_keep_the_import_check`: `starts_work` is None for SCRIPTS / "commit_task.py", "pyroots.py", "_pyrun.py", "predict.py" and skills/subagent-driven-development/probes/pack/deep.py.
- `test_experiment_scripts_are_compiled_only`: for the repo's bench/experiments/e2_e6_cache.py, e4_review.py, e5_tiers.py, e8_detail.py `starts_work` is not None (e4, e5, e8 name `concurrent.futures.ThreadPoolExecutor`); bench/experiments/common.py gives None.
- `test_import_errors_notes_compiled_only`: `exp.py` = `import subprocess, sys\nsubprocess.run([sys.executable, "-c", "open('MARKER', 'w').write('x')"])\n` and `helper.py` = `def f():\n    return 1\n` in tmp_path; `import_errors(["exp.py", "helper.py"], [], root=tmp_path, notes=notes)` -> `[]`; notes == `[("skip", "exp.py", 0, "compiled only: top-level code starts work: subprocess.run at line 2")]`; `tmp_path / "MARKER"` does not exist (cwd of the driver is irrelevant: also assert no `MARKER` in the test's cwd).
- `test_all_work_files_start_no_process`: only `exp.py` passed; `monkeypatch.setattr(commit_task.subprocess, "run", <raises AssertionError>)` and the same for `commit_task._pyrun.project_env`; result `[]`, one skip note.
- `test_broken_import_still_fails_beside_a_work_file`: `exp.py` as above plus `app/mod.py` = `import does_not_exist_1457\n` -> errors `[("app/mod.py", 1, "ModuleNotFoundError: No module named 'does_not_exist_1457'")]`, the skip note for `exp.py`, no MARKER.
- `test_argv_script_keeps_its_1068_note`: `scripts/s.py` = `import subprocess, sys\nN = int(sys.argv[1])\nsubprocess.run(["true"])\n` -> notes `[("skip", "scripts/s.py", 0, "script: top-level code runs the program")]`.
- `test_marker_script_never_runs_in_commit` (the issue's test idea, end to end as `test_commit_goes_through_an_environment_gap_and_skips_a_script` does): `repo_with(tmp_path, task(1, ["bench/exp.py"]))`, write `bench/exp.py` = `import subprocess, sys\nsubprocess.run([sys.executable, "-c", "open('MARKER', 'w').write('x')"])\n`, `r = commit(repo, "T1")` -> exit 0; stderr contains `import check skipped (compiled only: top-level code starts work: subprocess.run at line 2): bench/exp.py`; no `MARKER` under repo (rglob) or in its parent.
- `test_docs_row_names_compiled_only`: docs/tools.md has exactly one line starting ``| `commit_task` import check, work starters (#1457) |`` that contains `compiled only`, `starts_work`, `subprocess`, `concurrent.futures`, `if __name__ == "__main__"` and `sys.path`.
**Steps:** 1 write the tests, 2 run: FAIL, 3 implement, 4 run the new file plus tests/scripts/test_commit_task_import_env_1068.py, test_commit_import_gate_471.py, test_commit_import_packages.py, test_commit_task_import_839.py, test_docs_tools_1087.py: PASS
**Notes:** `starts_work` sits right after `runs_on_import` with an O() comment like its neighbours. Alias map and resolution are local helpers inside it (or `_`-prefixed module functions). Module docstring (the long line 43 sentence): after the #1068 `import check skipped (script: top-level code runs the program): F` clause add `; #1457: a file whose module-level code starts work (subprocess, os.system and its family, concurrent.futures, threading.Thread, multiprocessing pools, asyncio.run) or calls anything but a setup call outside if __name__ == "__main__" is compiled only, never imported, noted import check skipped (compiled only: <reason>): F`. `import_errors` docstring gains one sentence for the same. docs/tools.md: insert right after the `| \`commit_task\` import check (#1068) |` row: `| \`commit_task\` import check, work starters (#1457) | A touched file whose module-level code starts work is compiled only, never imported (\`commit_task.starts_work\`): a call into \`subprocess\`, \`os.system\`, \`os.popen\`, \`os.exec*\`, \`os.spawn*\`, \`os.fork\`, \`concurrent.futures\`, \`threading.Thread\` or \`Timer\`, a \`multiprocessing\` pool, process or manager, or \`asyncio.run\`, outside def bodies and \`if __name__ == "__main__":\`; so is a top-level call statement outside that guard that is no setup call (\`sys.path.*\`, \`os.environ.*\`, \`logging.*\`, \`warnings.*\`, a few stdlib setters, or a container method such as \`PROBES.append\`). stderr names each: \`import check skipped (compiled only: top-level code starts work: subprocess.run at line 2): F\` or \`import check skipped (compiled only: top-level call main at line 9 outside if __name__ == "__main__"): F\`. A file #1068 already skips keeps its note. |`

## Review Focus

- import check (deep, state): every rule 1 and rule 2 shape in a module-level block, class body and main-guard else branch; nothing inside def, lambda or the guard body; aliases; rule 1 beats rule 2; #1068 unchanged; a broken normal module still blocks; no process starts when every file is compiled only.
**Probe entry:** none (commit_task runs git and the project's interpreter; the cases are the named tests above)

## Self-review

Every Design item maps to T1; no placeholders; the reasons in Design, Produces examples, tests and the docs row are the same strings; one task, so no shared files.
