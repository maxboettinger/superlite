# Superlite: a shell move run from interpreter code keeps a link's alias (#1286)

**Goal:** a shell `mv`, or a `cp`/`rsync` that keeps links, run from interpreter code (os.system, subprocess, Ruby/Perl/PHP `system`/`exec`, backticks, Node `execSync`) of a link the call made, or of a folder holding one, leaves a link at each new name, so a later write through that name is judged at the link's target (#1286).
**Architecture:** reading stays in `guard_tools.py`: shell text and argv run from code record each move or link-keeping copy in `_COPIED` (reported by `copies()`), and a link the same code made is carried to the new name in `_MADE` (reported by `links()`) in call order, merged with the Python moves of `_py_moves`. `guard_judge.py` is unchanged: `_code_copy_alias` already gives a link made elsewhere in the call an unknown-source alias at each `copies()` destination, and `_code_links` judges the carried links.
**Tech stack:** Python 3.10+ stdlib, pytest through `sl run_tests`.
**Spec:** this file, section Design; issue #1286.
**Detail:** tests
**Target-min:** 11
**Wave0:** none
**Worktree:** none
**Coverage:** off
**Max chars:** 30000

Global constraints:
- Every new or changed code line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment the existing lines carry.
- Files other batches own (never edit): skills/subagent-driven-development/scripts/orchestrator.py, tests/scripts/test_orchestrator_end_lead_brief_791.py. Existing tests stay green; an existing test file changes only when your task Owns it. An existing guard test whose verdict your change flips outside your Owns: stop and report NEEDS_CONTEXT with the test, the command and both verdicts; never edit it. Run `sl` as an executable; verify with `sl run_tests --fast <own test files> --task Tn`, then once more with the guard test files named in your task's Notes. No version edits.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b395-guard-shell-alias-from-code/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.
- Guard batch (#780): the coordinator's own session runs the installed guard; a measurement script that runs the new hook through `subprocess` runs in the worker, never in the coordinator's shell.

LAYERS: unit

## Design

Measured before (in-process `guard_judge.judge`, 1.6.10, `S=.superlite/scratch`, `P` the project): these pass, and the later write lands in `src/`:
`python3 -c "import os; os.symlink('P/src', 'S/d'); os.system('mv S/d S/e')"; echo y > S/e/a.py`;
`python3 -c "import os; os.system('ln -s P/src S/d; mv S/d S/e')"; echo y > S/e/a.py`;
`python3 -c "import os; os.system('ln -s P/src S/d'); os.system('mv S/d S/e')"; echo y > S/e/a.py`;
`ln -s P/src S/a/d; python3 -c "import os; os.system('mv S/a S/f')"; echo y > S/f/d/a.py`.
Already blocked: an in-code `mv` of a link the outer shell made (mv's source is judged through the alias), and every in-code `cp -a`/`-R`/`rsync -a` (`_argv` flags it as a link it cannot read, `_UNREAD`).

Ruling: #1286 (lead's, per the issue's suggested fix): shell text and argv run from interpreter code (`_a_sh` for every language, `_a_tick` backticks) record each `mv`, and each `cp` or `rsync` that keeps links (the option rules of guard_judge `_copy_alias`: cp `--recursive`, `--archive`, `--no-dereference` or a short option word holding one of `rRaPd`; rsync `--archive`, `--links` or a short option word holding `a` or `l`), as one `(source, destination, True)` record per source in `_COPIED`; mv and cp read `-t DIR`/`--target-directory=DIR` (every operand a source), else the last operand is the destination; rsync's last operand is always the destination. A `?` word stays `?`. Ends in a folder `cwd=` names, or after a `cd` in the shell text, are re-based the way `_move_links` re-bases links (unknown folder: a relative end becomes `?`).
Ruling: #1286 (lead's): a link this same code made (`_MADE` from the code's first index) is carried to each new name of such a record with its source, as `_py_moves` carries Python moves (`_renamed` with `move` for mv and `copy` for cp/rsync), in one position order with the Python moves, so a Python rename after a shell `mv` and a shell `mv` after a Python rename both follow the link; a link made in the same shell text or call as the move counts as made before it (an over-reading that only adds aliases); the `_MOVED_CAP` cap applies. This holds for every code language, not only Python.
Ruling: [scope] the in-code `cp -a`/`-R`/`rsync -a` stays an unreadable link that blocks the whole command, as today; its record in `copies()` and its carried links change no verdict (relaxing it needs B247's disk check in guard_tools: not asked by #1286).
Ruling: a git `!` alias (`_alias`) records no copies: its paths are joined with the work tree's top, and #1286 names interpreter code only; eval's dry run in `_is_cd` drops the copies it records, as it drops links.
Ruling: B395 also edits docs/hooks.md (one #1286 bullet; no open batch lists it) and this plan.

```mermaid
flowchart LR
  C["interpreter code: os.system, subprocess, system, exec, backticks"] --> SH["_a_sh / _a_tick: shell text or argv"]
  SH --> AR["_argv: mv, cp/rsync keeping links"]
  AR --> CP["_COPIED: (source, destination, True), re-based by cwd= or cd"]
  AR --> SM["shell move records with the call's position"]
  SM --> MV["_py_moves merged order: carry this code's links to the new name (_renamed)"]
  MV --> LK["links(): carried links with their source"]
  CP --> GJ["guard_judge _code_copy_alias: unknown-source alias for links made elsewhere"]
  LK --> GL["guard_judge _code_links: alias at the new name"]
```

## File structure

- `skills/subagent-driven-development/scripts/guard_tools.py`: record shell moves and link-keeping copies run from code; carry this code's links through them (T1).
- `tests/scripts/test_guard_link_alias_1263.py`: #1286 cases appended (T1).
- `docs/hooks.md`: one #1286 bullet (T1).

```mermaid
flowchart LR
  T1[shell moves from code keep link aliases]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 shell moves run from code keep a link :t1, 0, 211s
```

critical path: T1 (3.5 min) · peak width 1 · predicted build 3.5 min · predicted total ≈ 12.0 min (target ✗ 11.0)

## Guard

**Probe entry:** none (an in-process judge; every case is a named test in its task)
Review Focus: library; security (no write reaches the project through a link a shell move run from code renamed), state (only links made before the move count; call order across shell and Python moves), deep (folders holding links, chains of moves, `cwd=` and `cd` re-basing).

### T1 shell moves run from code keep a link's alias · Complexity 5 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/guard_tools.py, tests/scripts/test_guard_link_alias_1263.py, docs/hooks.md
**Components:** 1
**LOC owned:** 140
**Tests:** fast
**Model:** sonnet
**Produces:** guard_tools.copies() also reports shell moves and link-keeping copies run from code, e.g. `[("a", "b", True)]` after `python3 -c "import os; os.system('mv a b')"` · guard_tools.links() reports a code link a shell move took at its new name, e.g. `[("/p/src", "/t/l", True), ("/p/src", "/u", True), ("/p/src", "/u/l", True)]` after `os.symlink('/p/src', '/t/l'); os.system('mv /t/l /u')`
**Review Focus:** security: a link made by `os.symlink`, by `ln` in the same or another shell text, or by Ruby/Perl/PHP/Node link calls, then moved by a shell `mv` from code (os.system, subprocess argv, `cwd=`, `-t DIR`, into an existing folder, a folder holding it, chained with a Python rename either way), blocks a later write through the new name; a folder holding an outer-shell link moved from code gives the new name an unknown-source alias; state: a move before the link is made, a move of a path holding no link, and a write elsewhere still pass; `cd` in the shell text makes relative ends `?`; a git `!` alias records nothing
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- Record in `_argv` (after the wrapper skip, where `w` and `c` are known) only while a counter that `_a_sh` and `_a_tick`'s inner `f` raise around their `_shell`/`_argv` call is above 0, so a git `!` alias (`_alias`) records nothing. Split operands with `guard_files._parse(w, c)` (as guard_judge `_copy_words` and `guard_files._link_one` do); `_val(opts, "t", "--target-directory")` gives mv/cp's target folder.
- Keep a module list of the shell records (name `move` or `copy`, source, destination), cleared in `targets()` with `_MADE`/`_COPIED`. In `_code1`, `mark` gives each one the call's position like `copy_at`; pass them to `_py_moves` (run it for every language; scan Python calls only when `lang == "py"`) as extra entries in its sorted call list, whose ends are known; a shell entry takes links with position `<=` its own (a Python call keeps `<`).
- Re-base: in `_a_sh` next to `_move_links(made, d)`, and in `_shell1` next to `_move_links(n, None)`, apply `_in_dir(d, ·)` to both ends of the records added since (both lists). In `_is_cd`'s eval dry run, delete the records it added, as it deletes `_MADE[n:]`.
- docs/hooks.md: after the #1276/#1277/#1278 bullet add this bullet verbatim:
  - `` - `block-coordinator-edits`, shell moves run from interpreter code (#1286): a shell `mv`, or a `cp`/`rsync` that keeps links, run from interpreter code (`os.system`, `subprocess`, `system`, `exec`, backticks, `execSync`) of a link the call made, or a folder holding one, is a link at each new name: a link the same code made keeps its source there, one made elsewhere in the call gets an unknown source; such a `cp` or `rsync` stays a link the guard cannot read. ``
- Also run: tests/scripts/test_guard_link_alias_1263.py tests/scripts/test_guard_py_link_copy_1278.py tests/scripts/test_guard_link_alias_1242.py tests/scripts/test_guard_code_links_1242.py tests/scripts/test_guard_tools_links_1242.py tests/scripts/test_guard_tools.py tests/scripts/test_guard_folder_change_750.py tests/scripts/test_guard_import_alias_1276.py
**Test code (verbatim):** append to tests/scripts/test_guard_link_alias_1263.py
```python
# #1286: a shell mv, or a cp/rsync that keeps links, run from interpreter code keeps the link's alias


def copies(argv):
    guard_tools.targets(argv)
    return guard_tools.copies()


@pytest.mark.parametrize("code", [
    "import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {S}/d {S}/e')",
    "import os; os.system('ln -s {P}/src {S}/d; mv {S}/d {S}/e')",
    "import os; os.system('ln -s {P}/src {S}/d'); os.system('mv {S}/d {S}/e')",
    "import os, subprocess; os.symlink('{P}/src', '{S}/d'); subprocess.run(['mv', '{S}/d', '{S}/e'])",
    "import os, subprocess; os.symlink('{P}/src', '{S}/d'); subprocess.run(['mv', 'd', 'e'], cwd='{S}')",
    "import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {S}/d {S}/b'); os.rename('{S}/b', '{S}/e')",
    "import os; os.symlink('{P}/src', '{S}/d'); os.rename('{S}/d', '{S}/b'); os.system('mv {S}/b {S}/e')",
])
def test_shell_move_run_from_code_keeps_a_code_link_alias(P, code):
    v = run(pyc(code) + "; echo y > {S}/e/a.py", P)
    assert v is not None and v.rel.startswith("src"), v


@pytest.mark.parametrize("code, write", [
    ("import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {S}/d {S}/a')", "{S}/a/d/a.py"),
    ("import os; os.symlink('{P}/src', '{S}/d'); os.system('mv -t {S}/a {S}/d')", "{S}/a/d/a.py"),
    ("import os; os.symlink('{P}/src', '{S}/a/d'); os.system('mv {S}/a {S}/f')", "{S}/f/d/a.py"),
])
def test_shell_move_into_a_folder_or_of_a_folder_keeps_a_code_link_alias(P, code, write):
    v = run(pyc(code) + "; echo y > " + write, P)
    assert v is not None and v.rel.startswith("src"), v


def test_write_in_the_same_code_after_a_shell_move_is_judged_at_its_source(P):
    v = run(pyc("import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {S}/d {S}/e'); open('{S}/e/a.py', 'w')"), P)
    assert v is not None and v.rel.startswith("src"), v


@pytest.mark.parametrize("cmd", [
    "ruby -e \"File.symlink('{P}/src', '{S}/d'); system('mv {S}/d {S}/e')\"",
    "ruby -e 'File.symlink(\"{P}/src\", \"{S}/d\"); `mv {S}/d {S}/e`'",
    "perl -e \"symlink('{P}/src', '{S}/d'); system('mv {S}/d {S}/e')\"",
    "node -e \"require('fs').symlinkSync('{P}/src', '{S}/d'); require('child_process').execSync('mv {S}/d {S}/e')\"",
])
def test_shell_move_run_from_other_languages_keeps_a_code_link_alias(P, cmd):
    v = run(cmd + "; echo y > {S}/e/a.py", P)
    assert v is not None, v


@pytest.mark.parametrize("code", [
    "import os; os.system('mv {S}/a {S}/f')",
    "import subprocess; subprocess.run(['mv', '{S}/a', '{S}/f'])",
])
def test_shell_move_run_from_code_of_a_folder_holding_a_shell_link_is_an_alias(P, code):
    v = run("ln -s \"{P}/src\" {S}/a/d; " + pyc(code) + "; echo y > {S}/f/d/a.py", P)
    assert v is not None, v


@pytest.mark.parametrize("cmd", [
    pyc("import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {S}/d {S}/e')") + "; echo y > {S}/z.txt",
    pyc("import os; os.system('mv {S}/x {S}/y')") + "; echo y > {S}/y/a.py",
    pyc("import os; os.system('mv {S}/d {S}/e'); os.symlink('{P}/src', '{S}/d')") + "; echo y > {S}/e/a.py",
    "ln -s \"{P}/src\" {S}/l; " + pyc("import os; os.system('mv {S}/a {S}/f')") + "; echo y > {S}/f/b/x.txt",
])
def test_shell_moves_run_from_code_that_carry_no_link_pass(P, cmd):
    assert run(cmd, P) is None


@pytest.mark.parametrize("code, want", [
    ("import os; os.symlink('/p/src', '/t/l'); os.system('mv /t/l /u')",
     [("/p/src", "/t/l", True), ("/p/src", "/u", True), ("/p/src", "/u/l", True)]),
    ("import os; os.system('ln -s /p/src /t/l; mv /t/l /u')",
     [("/p/src", "/t/l", True), ("/p/src", "/u", True), ("/p/src", "/u/l", True)]),
    ("import subprocess; subprocess.run(['ln', '-s', '/p/src', 'l'], cwd='/t'); subprocess.run(['mv', 'l', 'n'], cwd='/t')",
     [("/p/src", "/t/l", True), ("/p/src", "/t/n", True), ("/p/src", "/t/n/l", True)]),
    ("import os; os.system('mv /t/l /t/n'); os.symlink('/p/src', '/t/l')", [("/p/src", "/t/l", True)]),
])
def test_links_report_the_new_name_of_a_code_link_a_shell_move_took(code, want):
    assert links(code) == want


@pytest.mark.parametrize("argv, want", [
    (["python3", "-c", "import os; os.system('mv a b')"], [("a", "b", True)]),
    (["python3", "-c", "import os; os.system('mv a b d')"], [("a", "d", True), ("b", "d", True)]),
    (["python3", "-c", "import os; os.system('mv -t d a b')"], [("a", "d", True), ("b", "d", True)]),
    (["python3", "-c", "import subprocess; subprocess.run(['mv', 'a', 'b'], cwd='/w')"], [("/w/a", "/w/b", True)]),
    (["python3", "-c", "import os; os.system('cp -a a b; cp a c; cp -R d e; rsync -a f g; rsync f h')"],
     [("a", "b", True), ("d", "e", True), ("f", "g", True)]),
    (["python3", "-c", "import os; os.system('cd /w && mv a /x/b')"], [("?", "/x/b", True)]),
    (["ruby", "-e", "system('mv a b')"], [("a", "b", True)]),
    (["perl", "-e", "`mv a b`"], [("a", "b", True)]),
    (["git", "-c", "alias.m=!mv a b", "m"], []),
])
def test_copies_report_shell_moves_and_link_keeping_copies_run_from_code(argv, want):
    assert copies(argv) == want
```

## Self-review

- Coverage: #1286's holes (a link the same code made, by code or shell text, moved by shell text run from code in Python, Ruby, Perl or Node; a folder holding an outer-shell link moved from code) and its Expected (`cp -a`/`-R` recorded too) are T1's tests; the docs bullet is T1's.
- One task: guard_tools.py is one file and the test cases pin one mechanism; no taskgraph edge.
