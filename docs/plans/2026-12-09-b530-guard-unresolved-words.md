# B530: guard reads `$?`, names a script's unresolved line, never rewrites `zsh -n` (#1423, #1503, #1699)

**Goal:** the coordinator guard reads `$?` as digits like `$$`; a refusal caused by a path inside script code names the script line and a fitting hint instead of a bare `? (from python3)`; an imported module's `extract()` is no archive call; the worker hook's `own-tests-cmd` rule leaves a shell's `-n` syntax check alone.
**Architecture:** three independent fixes. guard_judge.py: `$?` in `_expand`, a `SCRIPT_HINT` picked by `_hint` for a script-line word. guard_tools.py: the code scanner records `script line N: <line>` as the cause of a `?` that a write call yields with no cause of its own, and skips `extract`/`extractall` on an import-bound name. hooks/rewrite-test-runs: the own-cmd match skips a no-execute shell check.
**Tech stack:** Python 3 stdlib (re), bash 3.2+ builtins (the hook), pytest via `sl run_tests`.
**Spec:** .superlite/spec-b530.md
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/guard_judge.py, skills/subagent-driven-development/scripts/guard_tools.py, hooks/rewrite-test-runs, docs/hooks.md, and the new tests/scripts/test_guard_status_param_1423.py, tests/scripts/test_guard_script_causes_1503.py, tests/scripts/test_guard_script_lines_1503.py, tests/scripts/test_rewrite_noexec_1699.py. Never edit any other file; other batches hold orchestrator.py, run_archive.py, fleet_roles.py, backlog_run.py and skills/brainstorming/SKILL.md.
- Every new or changed line in guard_judge.py and guard_tools.py keeps the file's trailing `# O(...)` complexity comment style. The hook stays bash builtins only (no new external process).
- The last two stderr lines of a guard block stay `Unresolved word: <word>` and `Blocked command: <cmd>`; a hint line prints before them.
- Existing causes keep their text: `subprocess program is not a string literal`, `subprocess argument N is not a string literal` and the other `_why(...)` reasons; the B176 `SUBPROCESS_HINT` still matches them.
- Test text stays public: no home paths, hostnames or other project names in tests or docs.
- Standing note from main: This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b530-guard-unresolved-words/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

Measured on this branch (in-process `guard_judge.main` on the sighted commands, temp project): `echo x > /tmp/r.$?` and `> .superlite/scratch/c.$?` block as unresolved; `echo "exit $?" > c` passes, so `$?` was never the cause of the 1.9.17 sighting. That sighting's `? (from python3)` came from the session-written `bench/guard_replay/extract.py` line 78, `decode.extract(...)`, which guard_tools reads as an archive extract (guard_tools.py:2345). The scratch-probe sighting's `?` is line 19, `open(os.path.join(cdir, "d.png"), "wb")` with `cdir` built from a function's result; the `python3 -` heredoc's is `open(f'.superlite/fleet/reports/FR1-f{n}.json','w')`. All three printed `UNRESOLVED_HINT` ("name the path literally ... or write the file with the Write or Edit tool"), which does not apply to script code.

**#1423 `$?`.** `_expand` reads `$?` (left to right, like `$$`) as `PID_PLACEHOLDER` "00". `${?}` and every other special parameter keep today's reading.

**#1503 script line.** In guard_tools' code scan (the `_CALLS[lang]` loop and `_py_methods`), when one call's targets hold `?` and `_WHY` gained no reason during that call, `_why` records `script line N: <line>`: N is the 1-based line of the call's match start in the code text, `<line>` that whole source line stripped, cut to its first 80 characters plus `...` when longer. `unresolved()` already returns the first reason; guard_judge's word becomes `? (from python3: script line N: <line>)`. guard_judge's `_hint` returns the new `SCRIPT_HINT` for such a word. The extract rule (guard_tools.py:2345) yields no target when the receiver is a plain name that an import statement in the code binds (`import X`, `import a.b as X`, `from P import X`, `from P import Y as X`) and the code never assigns it (`X = ...`, `for X in`, `with ... as X`, walrus).

**#1699.** In hooks/rewrite-test-runs, where a segment equal to `own_cmd` sets `_own=1` (line ~685), a segment whose first word's basename is `sh`, `bash`, `zsh`, `dash` or `ksh` and whose option words before the first operand hold `n` in a single-dash cluster (`-n`, `-nv`, `-xn`) or the pair `-o noexec` is not rewritten; it runs as written. `task_tests_cmd` and the deny messages that name the task's own cmd= stay unchanged.

Ruling: `$?` only; `$#` would also be digits but no sighting names it, and `$!` may be empty (`$!/x` is `/x`), so both keep today's reading (because the issue asks for `$?` and YAGNI).
Ruling: the script cause names the whole source line, not the matched call's text, so a method call (`.write_text(`) shows its receiver and a multi-line call shows its first line (because the coordinator finds its own line fastest).
Ruling: `extract`/`extractall` on a name bound by `from P import X` also counts as a module function; an archive object imported from another module and extracted into project code would pass, an accepted risk (because the guard stops coordinator slips, and that shape needs intent).
Ruling: the #1699 check sits at the match, not in `task_tests_cmd` (because the deny text for a worker's other raw runs must keep naming the task's real cmd=, which `run_tests --task Tn` runs).
Ruling: [scope] the issue's "guard replay corpus gets this row" is dropped: bench/guard_replay scores only the researcher-bash and block-unsafe-kill rules (corpus.py SCORED) and keeps its corpus outside the repository (in the user's superlite home folder), so a rewrite row has no place; the regression test pins the sighting instead (cost if wrong: one follow-up to teach the replay rewrite verdicts).
Ruling: the B479 folder list (only `.superlite/briefs/` and `.superlite/scratch/` take an unknown file name) stays; the `.superlite/fleet/reports/` heredoc now gets a named refusal, not a pass (because fleet reports are worker output, and the issue accepts a refusal that names its word).

## Main diagram

```mermaid
flowchart LR
  C["Bash command"] --> E["_expand: $$ and $? -> 00"] --> J["judge target"]
  C --> S["script text"] --> T["guard_tools.targets"]
  T -- "? with no cause" --> W["_why: script line N: line"]
  T -- "import-bound X.extract" --> N["no target"]
  W --> H["_hint: SCRIPT_HINT"] --> B["block: hint, Unresolved word, Blocked command"]
  R["worker Bash segment"] --> O{"equals own cmd="}
  O -- "shell -n check" --> P["runs as written"]
  O -- "other" --> RW["sl run_tests --task Tn --background"]
```

## File structure

- skills/subagent-driven-development/scripts/guard_judge.py: `$?` in `VAR`/`_expand`, `SCRIPT_HINT`, `SCRIPT_WORD`, `_hint` branch (T1).
- tests/scripts/test_guard_status_param_1423.py: T1's tests.
- skills/subagent-driven-development/scripts/guard_tools.py: script-line cause in the call scan, import-bound extract rule (T2).
- tests/scripts/test_guard_script_causes_1503.py: T2's tests.
- hooks/rewrite-test-runs: no-execute check at the own-cmd match, header comment line (T4).
- tests/scripts/test_rewrite_noexec_1699.py: T4's tests.
- tests/scripts/test_guard_script_lines_1503.py: end-to-end block text through `guard_judge.main` (T3).
- docs/hooks.md: one bullet each for #1423 `$?`, #1503 script lines, #1699 (T3).

## Task graph

```mermaid
flowchart LR
  T1[guard reads status param and script hint]
  T2[guard tools script line causes]
  T4[own tests cmd skips shell syntax check]
  T3[guard block text end to end and docs]
  %% taskgraph
  T1 --> T3
  T2 --> T3
  T4 --> T3
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 guard tools script line causes :t2, 0, 775s
  T3 guard block text end to end and docs :t3, 775, 765s
  section lane 2
  T1 guard reads status param and script h :t1, 0, 760s
  section lane 3
  T4 own tests cmd skips shell syntax chec :t4, 0, 752s
```

critical path: T2 → T3 (25.7 min) · peak width 3 · predicted build 25.7 min · predicted total ≈ 49.8 min

## Guard

**Probe entry:** `guard_judge.judge(cmd, cwd, project, "active")`, `guard_judge.main([...])` with the hook JSON on stdin, `guard_tools.targets(words)` then `guard_tools.unresolved()`

### T1 guard reads status param and script hint · Complexity 2 (O-1) · Est. context 34k
**Owns:** skills/subagent-driven-development/scripts/guard_judge.py, tests/scripts/test_guard_status_param_1423.py
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2.5 min (1 component, about 90 LOC, fast tests)
**Covers:** 1, 2
**Consumes:** none
**Produces:** guard_judge.SCRIPT_HINT: str · guard_judge.SCRIPT_WORD: re.Pattern[str]
**Review Focus:** security (guard holes) and text: `test_status_param_outside_or_allowed_passes`, `test_status_param_in_project_code_blocks`, `test_braced_status_param_stays_unknown`, `test_script_word_gets_the_script_hint`, `test_other_words_keep_their_hint`
**Test code (verbatim):** tests/scripts/test_guard_status_param_1423.py:
```python
"""#1423: `$?` reads as digits like `$$`; a script-line word (#1503) gets the script hint."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

import guard_judge  # noqa: E402
from guard_judge import judge  # noqa: E402


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", "docs/plans", ".superlite/briefs", ".superlite/scratch"):
        (p / d).mkdir(parents=True)
    return str(p)


def run(cmd, P):
    return judge(cmd, P, P, "active")


@pytest.mark.parametrize("cmd", [
    "echo x > /tmp/r.$?",
    'echo x > "/tmp/r.$?"',
    "echo x > .superlite/scratch/c.$?",
    'true; echo "rc=$?" >> .superlite/scratch/log',
    'python3 -c 1 > .superlite/scratch/a.txt 2> .superlite/scratch/b.txt; echo "exit $?" > .superlite/scratch/c.txt',
    "R=/tmp/r.$?; echo x > \"$R\"",
])
def test_status_param_outside_or_allowed_passes(P, cmd):
    assert run(cmd, P) is None


@pytest.mark.parametrize("cmd, rel", [
    ("echo x > src/c.$?", "src/c.00"),
    ('echo x > "src/$?.py"', "src/00.py"),
    ("n=x; echo y > src/a$?n", "src/a00n"),
])
def test_status_param_in_project_code_blocks(P, cmd, rel):
    v = run(cmd, P)
    assert v is not None and v.kind == "code" and v.rel == rel


def test_braced_status_param_stays_unknown(P):
    v = run("echo x > /tmp/r.${?}", P)
    assert v is not None and v.word == "/tmp/r.${?}"


def test_script_word_gets_the_script_hint():
    w = '? (from python3: script line 19: with open(os.path.join(cdir, "d.png"), "wb") as g:)'
    assert guard_judge.SCRIPT_WORD.match(w)
    assert guard_judge._hint(w) == guard_judge.SCRIPT_HINT
    assert "script line" in guard_judge.SCRIPT_HINT and "sys.argv" in guard_judge.SCRIPT_HINT


@pytest.mark.parametrize("word, hint", [
    ("? (from python3)", "UNRESOLVED_HINT"),
    ("? (from python3: subprocess argument 2 is not a string literal)", "SUBPROCESS_HINT"),
    ("? (from node: subprocess program is not a string literal)", "SUBPROCESS_HINT"),
    ("src/x.$X", "UNRESOLVED_HINT"),
])
def test_other_words_keep_their_hint(word, hint):
    assert not guard_judge.SCRIPT_WORD.match(word)
    assert guard_judge._hint(word) == getattr(guard_judge, hint)
```
**Steps:** 1 write the test file, 2 run it: FAIL, 3 in `VAR` (guard_judge.py:103) add `\?` beside `\$` in the first alternative (`\$(?:[$?]|...)`) and in `sub` (~line 775) return `PID_PLACEHOLDER` for `$$` and `$?`; check VAR's other uses (`VAR.sub`, group numbers) still read the same groups, 4 add `SCRIPT_WORD = re.compile(r"^\? \(from [^:()]+: script line \d+: .+\)$")` and `SCRIPT_HINT` next to `SUBPROCESS_HINT`, and a `_hint` branch after the `SUBPROCESS_WORD` one, 5 run: PASS, then every tests/scripts/test_guard*.py through `sl run_tests --fast <files> --task T1`.
**Notes:** `SCRIPT_HINT` text, exactly: "The guard cannot resolve a path that the script line named below writes: build the path from string literals and the script's literal command-line arguments (sys.argv[N]), or write only below .superlite/scratch/ or .superlite/briefs/, where the file name alone may vary. A path that a function returns stays unknown." Update `PID_PLACEHOLDER`'s comment to name `$?` too. `$$$?` reads `$$` then `$?`.

### T2 guard tools script line causes · Complexity 4 (O-1) · Est. context 48k
**Owns:** skills/subagent-driven-development/scripts/guard_tools.py, tests/scripts/test_guard_script_causes_1503.py
**Components:** 1
**LOC owned:** 150
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (1 component, about 150 LOC, fast tests)
**Covers:** 2
**Consumes:** none
**Produces:** guard_tools.unresolved() -> str (existing; now also `script line N: <line>`)
  e.g. targets(["python3", "-c", 'import os\nd = f()\nopen(os.path.join(d, "x"), "w")\n']) -> ["?"]; unresolved() -> 'script line 3: open(os.path.join(d, "x"), "w")'
  e.g. targets(["python3", "-c", "from pkg import decode\ndecode.extract(a, b)\n"]) -> []; unresolved() -> ""
**Review Focus:** security (guard holes) and text: `test_write_of_function_result_names_its_line`, `test_multiline_call_names_its_first_line`, `test_path_call_names_its_line`, `test_method_write_names_its_line`, `test_js_write_names_its_line`, `test_long_line_is_cut_at_80`, `test_existing_cause_wins_and_keeps_its_text`, `test_first_line_cause_wins`, `test_resolved_target_records_no_cause`, `test_extract_on_an_imported_module_is_no_archive_call`, `test_archive_extract_keeps_its_target`, `test_archive_extract_of_unknown_folder_names_its_line`, `test_rebound_import_name_is_an_archive_again`
**Test code (verbatim):** tests/scripts/test_guard_script_causes_1503.py:
```python
"""#1503, #1423: a `?` that script code yields names its script line; an imported module's extract() is no archive call."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

import guard_tools  # noqa: E402


def py(code):
    ts = guard_tools.targets(["python3", "-c", code])
    return ts, guard_tools.unresolved()


def test_write_of_function_result_names_its_line():
    assert py('import os\nd = f()\nopen(os.path.join(d, "x"), "w")\n') == (["?"], 'script line 3: open(os.path.join(d, "x"), "w")')


def test_multiline_call_names_its_first_line():
    assert py('import os\nopen(\n    os.path.join(f(), "x"),\n    "w")\n') == (["?"], "script line 2: open(")


def test_path_call_names_its_line():
    assert py('import shutil\nshutil.copy("a", d)\n') == (["?"], 'script line 2: shutil.copy("a", d)')


def test_method_write_names_its_line():
    assert py('from pathlib import Path\n\nPath(f()).write_text("x")\n') == (["?"], 'script line 3: Path(f()).write_text("x")')


def test_js_write_names_its_line():
    ts = guard_tools.targets(["node", "-e", 'const fs = require("fs");\n  fs.writeFileSync(p, "x");\n'])
    assert (ts, guard_tools.unresolved()) == (["?"], 'script line 2: fs.writeFileSync(p, "x");')


def test_long_line_is_cut_at_80():
    line = 'open(os.path.join(f(), "' + "a" * 100 + '"), "w")'
    assert py("import os\n" + line + "\n") == (["?"], "script line 2: " + line[:80] + "...")


def test_existing_cause_wins_and_keeps_its_text():
    code = 'import subprocess, os\nsubprocess.run([os.environ["X"], "a"])\nopen(f(), "w")\n'
    assert py(code) == (["?"], "subprocess program is not a string literal")


def test_first_line_cause_wins():
    assert py('open(f(), "w")\nopen(g(), "w")\n') == (["?"], 'script line 1: open(f(), "w")')


def test_resolved_target_records_no_cause():
    ts, why = py('open(".superlite/scratch/a.txt", "w")\n')
    assert "?" not in ts and why == ""


@pytest.mark.parametrize("code", [
    "from guard_replay import corpus, decode\nentries, report = decode.extract(decode.read_events(paths), a, b)\n",
    "import decode\ndecode.extract(x)\n",
    "import pkg.decode as d\nd.extractall(q)\n",
    "from pkg import tools as t\nt.extract(q, 'src')\n",
])
def test_extract_on_an_imported_module_is_no_archive_call(code):
    assert py(code) == ([], "")


@pytest.mark.parametrize("code, want", [
    ('import zipfile\nzipfile.ZipFile(a).extractall("src")\n', ["src"]),
    ("import tarfile\nwith tarfile.open(a) as t:\n    t.extractall()\n", ["./"]),
])
def test_archive_extract_keeps_its_target(code, want):
    assert py(code)[0] == want


def test_archive_extract_of_unknown_folder_names_its_line():
    assert py("import tarfile\nt = tarfile.open(a)\nt.extractall(p)\n") == (["?"], "script line 3: t.extractall(p)")


@pytest.mark.parametrize("code", [
    "import decode\ndecode = tarfile.open(a)\ndecode.extractall(p)\n",
    "import decode\nwith tarfile.open(a) as decode:\n    decode.extractall(p)\n",
    "from x import decode\nfor decode in archives:\n    decode.extractall(p)\n",
])
def test_rebound_import_name_is_an_archive_again(code):
    assert py(code)[0] == ["?"]
```
**Steps:** 1 write the test file, 2 run it: FAIL, 3 add a helper that turns a match start in the code text into `script line N: <line>` (count `\n` before the position; the line from the code, not the blanked scan; strip; cut at 80 plus `...`), 4 in the `_CALLS[lang]` loop (guard_tools.py ~2896) note `len(_WHY)` before each call's actions and call `_why(<cause>)` when the call's results hold `?` and `_WHY` did not grow; do the same in `_py_methods` for the method calls it reads (a `?` from `.write_text(`, `.open(`, `.replace(` ...), 5 in the extract action (guard_tools.py:2345) return `[]` when the receiver before `.extract`/`.extractall` is a plain name that an import statement binds (reuse `_IMPORT`) and the code never rebinds (`NAME =` not `==`, `for NAME in`, `as NAME`, `NAME :=`), 6 run: PASS, then every tests/scripts/test_guard*.py through `sl run_tests --fast <files> --task T2`.
**Notes:** `_why` returns `["?"]`; record the cause without changing the targets the call returns. The code text given to `targets` is what line numbers count (a heredoc body: its own lines; a script file: the file's lines; `_argv_sub` in guard_judge adds no newline). The extract receiver is the dotted word right before `.extract`; a call or subscript receiver (`ZipFile(a).extractall`, `x[0].extract`) is an archive as before. Where a check cannot see the binding (no import of that name in the code), keep the archive reading.

## Hook

**Probe entry:** `bash hooks/rewrite-test-runs` with the hook JSON on stdin (tests/scripts/test_rewrite_isolate.py `run`)

### T4 own tests cmd skips shell syntax check · Complexity 2 (O-1) · Est. context 30k
**Owns:** hooks/rewrite-test-runs, tests/scripts/test_rewrite_noexec_1699.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2 min (1 component, about 60 LOC, fast tests)
**Covers:** 3
**Consumes:** none
**Produces:** none (a match condition inside the hook)
**Review Focus:** CLI protocol: `test_noexec_own_cmd_runs_as_written`, `test_sighting_chain_runs_as_written`, `test_script_run_own_cmd_still_rewritten`, `test_noexec_other_task_cmd_unchanged`
**Test code (verbatim):** tests/scripts/test_rewrite_noexec_1699.py:
```python
"""#1699: own-tests-cmd never rewrites a shell's no-execute syntax check (`zsh -n F`, `bash -n F`, `sh -n F`)."""
import json

import pytest
from test_rewrite_isolate import run, setup


def plan(proj, cmd):
    (proj / ".superlite" / "plan.md").write_text("### T3 x\n**Owns:** a.swift\n**Tests:** slow cmd=" + cmd + "\n")


@pytest.fixture
def proj(tmp_path):
    return setup(tmp_path)


@pytest.mark.parametrize("cmd", [
    "zsh -n Scripts/capture.sh",
    "bash -n Scripts/x.sh",
    "sh -n Scripts/x.sh",
    "bash -nv Scripts/x.sh",
    "zsh -x -n Scripts/x.sh",
    "bash -o noexec Scripts/x.sh",
    "/bin/zsh -n Scripts/x.sh",
    "zsh -n Scripts/x.sh 2>&1",
])
def test_noexec_own_cmd_runs_as_written(proj, cmd):
    plan(proj, cmd.removesuffix(" 2>&1"))
    r = run(proj, cmd, agent_id="a1")
    assert r.returncode == 0 and r.stdout == ""


def test_sighting_chain_runs_as_written(proj):
    plan(proj, "zsh -n Scripts/capture.sh")
    cmd = (f"cd {proj}; zsh -n Scripts/capture.sh && echo ok; "
           "awk 'length>100{print FNR}' Scripts/capture.sh; rm -rf .build/probe-t")
    r = run(proj, cmd, agent_id="a1")
    assert r.returncode == 0 and r.stdout == ""


@pytest.mark.parametrize("cmd", ["Scripts/test.sh -n", "bash Scripts/test.sh -n", "zsh Scripts/test.sh"])
def test_script_run_own_cmd_still_rewritten(proj, cmd):
    plan(proj, cmd)
    r = run(proj, cmd, agent_id="a1")
    assert r.returncode == 0
    assert "run_tests --task T3 --background" in json.loads(r.stdout)["hookSpecificOutput"]["updatedInput"]["command"]


def test_noexec_other_task_cmd_unchanged(proj):
    plan(proj, "zsh -n Scripts/capture.sh")
    r = run(proj, "Scripts/test.sh -only-testing:AppTests/BarTests", agent_id="a1")
    assert r.returncode == 2 and "own **Tests:** cmd=" in r.stderr and "zsh -n Scripts/capture.sh" in r.stderr
```
**Steps:** 1 write the test file, 2 run it: FAIL (the no-exec cases are rewritten), 3 add a bash function `noexec_check SEG` (builtins only) that returns 0 when the segment's first word's basename is sh, bash, zsh, dash or ksh and an option word before the first operand is a single-dash cluster holding `n` (`-n`, `-nv`, `-xn`, not `--...`) or the pair `-o noexec`; stop scanning at the first word that does not start with `-` and at `--` or `-c`; 4 at the own-cmd match (hooks/rewrite-test-runs ~line 682-686) set `_own=1` only when `noexec_check` fails; 5 add one header-comment line naming the exception (#1699), 6 run: PASS, then tests/scripts/test_rewrite_*.py through `sl run_tests --fast <files> --task T4`.
**Notes:** `-o` takes the next word as its value: `-o noexec` counts, `-o pipefail` does not and is skipped with its value. The deny message for other raw runs (hooks/rewrite-test-runs ~line 630-634) keeps naming the task's own cmd=, so `test_noexec_other_task_cmd_unchanged` holds without a change there.

## Integration

**Probe entry:** `guard_judge.main(["--mode", "active", "--project", P, "--sd", P + "/.superlite"])` with the hook JSON on stdin

### T3 guard block text end to end and docs · Complexity 2 (O-1) · Est. context 32k
**Owns:** tests/scripts/test_guard_script_lines_1503.py, docs/hooks.md
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2.5 min (1 component, about 110 LOC, fast tests)
**Covers:** 1, 2, 3
**Consumes:** guard_judge.SCRIPT_HINT: str (T1) · guard_tools.unresolved() -> str (T2)
**Produces:** none (tests and docs)
**Review Focus:** security (guard holes) and text: `test_scratch_script_function_path_names_line_and_hint`, `test_scratch_script_writing_its_argv_folder_passes`, `test_same_script_writing_code_blocks`, `test_session_written_tool_with_module_extract_passes`, `test_heredoc_reports_split_names_its_line`
**Test code (verbatim):** tests/scripts/test_guard_script_lines_1503.py:
```python
"""#1503, #1423 end to end: a scratch or session-written script's unresolved path names its line and the script hint;
an imported module's extract() and a later `$?` no longer refuse the call."""
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

import guard_judge  # noqa: E402
from guard_judge import main  # noqa: E402

PROBE = ('import os\nimport sys\nimport helper\nout = sys.argv[1]\ncdir = os.path.join(helper.out_dir(out), "home")\n'
         'with open(os.path.join(cdir, "d.png"), "wb") as g:\n    g.write(b"x")\n')
WRITER = ('import os\nimport sys\nout = sys.argv[1]\nos.makedirs(os.path.join(out, "run"), exist_ok=True)\n'
          'with open(os.path.join(out, "run", "a.json"), "w") as f:\n    f.write("{}")\n')
TOOL = "from pkg import decode\nentries = decode.extract(decode.read_events(paths), a, b)\nprint(entries)\n"


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", "bench", "docs/plans", ".superlite/briefs", ".superlite/scratch", ".superlite/fleet/reports"):
        (p / d).mkdir(parents=True)
    (p / ".superlite/scratch/probe.py").write_text(PROBE)
    (p / ".superlite/scratch/w.py").write_text(WRITER)
    (p / "bench/tool.py").write_text(TOOL)
    return str(p)


def _main(P, monkeypatch, capsys, cmd):
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR", raising=False)
    monkeypatch.delenv("SUPERLITE_GUARD_NONCE", raising=False)
    hook = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": P}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
    code = main(["--mode", "active", "--project", P, "--sd", P + "/.superlite"])
    return code, capsys.readouterr().err.splitlines()


def test_scratch_script_function_path_names_line_and_hint(P, monkeypatch, capsys):
    cmd = "python3 -I -B .superlite/scratch/probe.py .superlite/scratch/out > .superlite/scratch/o.txt 2> .superlite/scratch/e.txt"
    code, lines = _main(P, monkeypatch, capsys, cmd)
    assert code == 2
    assert lines[-2] == 'Unresolved word: ? (from python3: script line 6: with open(os.path.join(cdir, "d.png"), "wb") as g:)'
    assert lines[-3] == guard_judge.SCRIPT_HINT
    assert lines[-1].startswith("Blocked command: python3 -I -B .superlite/scratch/probe.py")


def test_scratch_script_writing_its_argv_folder_passes(P, monkeypatch, capsys):
    assert _main(P, monkeypatch, capsys, "python3 .superlite/scratch/w.py .superlite/scratch/out")[0] == 0


def test_same_script_writing_code_blocks(P, monkeypatch, capsys):
    code, lines = _main(P, monkeypatch, capsys, "python3 .superlite/scratch/w.py src")
    assert code == 2 and not any(x.startswith("Unresolved word:") for x in lines)


def test_session_written_tool_with_module_extract_passes(P, monkeypatch, capsys):
    cmd = ('python3 bench/tool.py --dry-run > .superlite/scratch/o.txt 2> .superlite/scratch/e.txt; '
           'echo "exit $?" > .superlite/scratch/rc.txt')
    assert _main(P, monkeypatch, capsys, cmd)[0] == 0


def test_heredoc_reports_split_names_its_line(P, monkeypatch, capsys):
    cmd = ("python3 - <<'EOF'\nimport json\nd = json.load(open('.superlite/fleet/reports/FR1.json'))\n"
           "for n, f in enumerate(d['findings'], 1):\n    json.dump(f, open(f'.superlite/fleet/reports/FR1-f{n}.json', 'w'))\nEOF")
    code, lines = _main(P, monkeypatch, capsys, cmd)
    assert code == 2
    assert lines[-2] == "Unresolved word: ? (from python3: script line 4: json.dump(f, open(f'.superlite/fleet/reports/FR1-f{n}.json', 'w')))"
    assert lines[-3] == guard_judge.SCRIPT_HINT
```
**Steps:** 1 write the test file, 2 run it: PASS (T1 and T2 are in this task's tree, so it cannot run red; write `Red run: none - end-to-end pins of T1 and T2`), 3 add the three docs/hooks.md bullets, 4 run tests/scripts/test_guard_script_lines_1503.py, tests/scripts/test_guard_unresolved_1423.py and tests/scripts/test_guard_scratch_script.py through `sl run_tests --fast <files> --task T3`.
**Notes:** docs/hooks.md bullets, exactly. After the `$$` bullet (#1423, line ~30): "- `block-coordinator-edits`, `$?` (#1423): `$?` reads as the digits placeholder `00` like `$$`, so `> /tmp/r.$?` passes and `> src/x.$?` blocks as `src/x.00`; `${?}` stays unresolved." After it: "- `block-coordinator-edits`, script lines (#1503, #1423): a path inside judged script code (a scratch or session-written script, `python3 -`, `-c`, `node -e`) that the guard cannot resolve names its script line, `Unresolved word: ? (from python3: script line N: <line>)`, cut at 80 characters, and the hint says to build the path from literals and the script's literal arguments or to write below `.superlite/scratch/` or `.superlite/briefs/`; an existing cause (a subprocess call) keeps its text. `X.extract(...)` or `X.extractall(...)` on a name an import statement binds and the code never rebinds is a module function, not an archive extraction." After the `rewrite-test-runs`, isolated runs bullet (line ~48): "- `rewrite-test-runs`, syntax checks (#1699): a segment equal to the task's own cmd= that runs `sh`, `bash`, `zsh`, `dash` or `ksh` with `-n` (also in a cluster such as `-nv`) or `-o noexec` before the script is not rewritten; it runs as written."
