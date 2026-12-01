# Superlite: links renamed or copied by interpreter code keep their alias; aliased modules and pax are read (#1263)

**Goal:** a link interpreter code makes and then renames, moves or copies with its links kept stays an alias of its source under its new name; `import os as o` (any `import M as X`) is read like the module; a Python rename's source is a write target like `mv`'s; a pax extraction is an unknown target (#1263).
**Architecture:** all reading lives in `guard_tools.py`: a Python pre-pass maps `X.` to `M.` for each `import M as X`; `_code1` keeps the links this code made with their offsets and, for each later move or link-keeping copy whose source is, or holds, one of them, appends the link under its new name to `_MADE` (so `links()` reports it and `guard_judge` aliases it, unchanged); the rename/move patterns also return their source; `pax` joins `COMMANDS` with a reader like `_cpio`.
**Tech stack:** Python 3.10+ stdlib, pytest through `sl run_tests`.
**Spec:** this file, section Design; issue #1263.
**Detail:** tests
**Target-min:** 11
**Wave0:** none
**Worktree:** none
**Coverage:** off
**Max chars:** 24000

Global constraints:
- Every new or changed code line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment the existing lines carry.
- Do not touch `skills/subagent-driven-development/scripts/guard_judge.py` (batch B390 owns it), `fleet_placement.py` or `findings.py` (other batches). Existing tests stay green; an existing test file changes only when your task Owns it. An existing guard test whose verdict your change flips outside your Owns: stop and report NEEDS_CONTEXT with the test, the command and both verdicts; never edit it. Run `sl` as an executable; verify with `sl run_tests --fast <own test files> --task Tn`, then once more with the guard test files named in your task's Notes. No version edits.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b389-guard-link-alias-rename-copy/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.
- Guard batch (#780): the coordinator's own session runs the installed guard; a measurement script that runs the new hook through `subprocess` runs in the worker, never in the coordinator's shell.

LAYERS: unit

## Design

Measured before (in-process `judge`, 1.6.3): all pass: `os.symlink(P/src, S/l); os.rename(S/l, S/n); open(S/n/a.py, 'w')`; `ln -s P/src S/l; python3 -c "os.rename(S/l, S/n)"; echo y > S/n/a.py`; `shutil.move`, `shutil.copy(..., follow_symlinks=False)` and `copytree(..., symlinks=True)` of a code link, then a write below the copy; `import os as o; f = o.symlink`; `import os as o; o.remove('src/a.py')`; `import shutil as sh; sh.rmtree('src')`; `import subprocess as sp; sp.run(['rm', '-rf', 'src'])`; `os.rename('src/a.py', S/a.py)`; `pax -r -f x.pax`. `import os as o; o.symlink(...)` blocks only as `?`.

Ruling: #1263 aliases: a Python `import M as X` (also inside `import a, M as X` lists) makes every code use of `X.` read as `M.` (any module, so os, shutil, subprocess, os.path and pathlib alike); `o.symlink(a, b)` is then a readable link and an uncalled `o.symlink` / `o.link` is unreadable, as for `os.`. `from M import f as g`, `X = os` and `__import__`/`importlib` stay as today (follow-up).
Ruling: #1263 same-code links: when Python code renames or moves (`os.rename`, `os.renames`, `os.replace`, `shutil.move`, a literal `Path(A).rename`/`.replace`) or copies with links kept (`shutil.copy`/`copy2`/`copyfile` with `follow_symlinks` not literally True; `shutil.copytree` with `symlinks` not literally False/absent) a path A that is, or holds, the destination of a link this code made earlier, the link is reported again at its new name with its source as written (a relative symbolic source is then read from the new folder). `shutil.move`, `copy` and `copy2` also give the folder reading B/<name of A>; `os.rename`/`replace`/`renames`, `copyfile` and Path methods give B only. A hard link survives a move, never a copy. An unknown A or B after a link the code made is `("?", B or "?", sym)`, so the call is unknown.
Ruling: [scope] adjacent fix: a Python rename or move (`os.rename`, `os.renames`, `os.replace`, `shutil.move`, literal `Path(A).rename`/`.replace`) returns its literal source as a target too, like `mv`: `os.rename('src/a.py', S/x)` now blocks, and a rename of a link the shell made earlier in the call is judged through guard_judge's alias at that link's source. An unknown source is left out as today (atomic writes from `mkstemp` keep passing).
Ruling: [scope] #1263 cross-segment link-keeping copies (a link the shell or another code block made, copied by Python with `follow_symlinks=False` or `symlinks=True`) need guard_judge's alias map (B390's file): follow-up, not built here.
Ruling: #1263 pax: `pax` joins `guard_tools.COMMANDS`; read mode (`-r`, also `-rw` copy) is `?` (entries may be absolute or climb, copy keeps links); write mode returns its `-f FILE` (none for `-` or stdout); list mode returns nothing; an unknown word where an option may stand is `?`.
Ruling: tests/scripts/test_guard_tools_links_1242.py and tests/scripts/test_guard_tools.py are edited outside the brief's list; no open batch lists them. docs/hooks.md belongs to B390 (running): its #1263 bullet is a follow-up.
Ruling: accept predicted 21.7 min - T1 and T2 share guard_tools.py and the test file, so they run in sequence - a later ship by about 10 min.

```mermaid
flowchart LR
  C[python code] --> AL["module alias pre-pass: X. -> M."]
  AL --> C1[_code1 patterns]
  C1 --> MV["rename/move: source + destination"]
  C1 --> LK["_MADE: code links + moved/copied links"]
  LK --> GJ["guard_judge: _code_links aliases (unchanged)"]
  W[shell words] --> PX["pax reader"] --> GJ
```

## File structure

- `skills/subagent-driven-development/scripts/guard_tools.py`: module alias pre-pass, pax reader (T1); moved/copied link records, rename sources (T2).
- `tests/scripts/test_guard_link_alias_1263.py`: new (T1), extended (T2).
- `tests/scripts/test_guard_tools_links_1242.py`: two pins flip (T1).
- `tests/scripts/test_guard_tools.py`: rename/move pins gain the source (T2).

```mermaid
flowchart LR
  T1[module aliases and pax]
  T2[moved and copied links keep their alias]
  %% taskgraph
  T1 --> T2
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 module aliases and pax are read :t1, 0, 331s
  T2 moved and copied code links keep thei :t2, 331, 343s
```

critical path: T1 → T2 (11.2 min) · peak width 1 · predicted build 11.2 min · predicted total ≈ 21.7 min (target ✗ 11.0)

Ruling: sequential - T2's tests read `o.rename` through T1's alias pre-pass and both edit guard_tools.py and the new test file.

## Guard

**Probe entry:** none (an in-process judge; every case is a named test in its task)
Review Focus: library; security (no write reaches the project through a renamed or copied link, an aliased module or a pax extraction), deep (link chains, folders holding links), state (only links made earlier in the code count).

### T1 module aliases and pax are read · Complexity 4 (O-1) · Est. context 45k
**Owns:** tests/scripts/test_guard_tools_links_1242.py
**Also-touches:** skills/subagent-driven-development/scripts/guard_tools.py, tests/scripts/test_guard_link_alias_1263.py
**Components:** 2
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Review Focus:** security: `o.remove`, `o.system`, `sh.rmtree`, `sp.run` after `import M as X` are read like `M.`; an uncalled aliased link function is unreadable; any pax read mode is `?`, pax write names its `-f` file
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- Alias pre-pass (Python only), run in `_code` before masking, `_SRC`/`_CODE` and `_assigned`: find `import` statements in code (not in strings or comments: use `_mask` positions); for each `M as X` with X != M, replace each code occurrence of `X` followed by `\s*\.` and not preceded by `[\w.]` with `M`. Everything after works on the rewritten text, so `_RUNS_TEXT`, `_LINKS`, `_PY_LINK_CALL`, `_py_links` and `_CALLS` need no change. An unmasked text (code that runs text) is rewritten the same way.
- pax: add `"pax"` to `COMMANDS`, dispatch in `_targets` next to `_cpio`. Short options cluster (`-rvf x`); value letters `b f o p s x B E G T U` take the rest of the cluster or the next word; `r` anywhere: return `["?"]` with `_why("pax read mode extracts names the archive holds")`; `w`: the `-f` value unless `-`; `guard_files._unknown(a, True)` on a word where an option may stand: `["?"]`.
- test_guard_tools_links_1242.py: delete the parameter lines `"import os as o\no.symlink('a.sh', 'b')",` (in `test_unreadable_link_is_unknown`) and `"import os as o; o.symlink('x', 'y')",` (in `test_a_readable_link_does_not_hide_an_unreadable_one`): both are readable links now (this task's `test_aliased_os_symlink_is_read_as_a_link`).
- Also run: tests/scripts/test_guard_tools.py tests/scripts/test_guard_link_code_883.py tests/scripts/test_guard_subprocess_names_780.py tests/scripts/test_guard_link_alias_1242.py tests/scripts/test_guard_code_links_1242.py tests/scripts/test_guard_unknown_option_727.py
**Test code (verbatim):**
```python
"""#1263: an aliased module is read like the module; pax extraction is unknown; links renamed or copied by
interpreter code keep their alias."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

import guard_tools  # noqa: E402
from guard_judge import judge  # noqa: E402

S = ".superlite/scratch"


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", "docs/plans", S + "/a/b"):
        (p / d).mkdir(parents=True)
    (p / "src" / "a.py").write_text("x = 1\n")
    return str(p)


def run(cmd, P):
    return judge(cmd.format(P=P, S=S), P, P, "active")


def pyc(code):
    return 'python3 -c "' + code + '"'


def links(code):
    guard_tools.targets(["python3", "-c", code])
    return guard_tools.links()


@pytest.mark.parametrize("code, want", [
    ("import os as o; o.remove('src/a.py')", "src/a.py"),
    ("import os as o; o.system('rm src/a.py')", "src/a.py"),
    ("import shutil as sh; sh.rmtree('src')", "src"),
    ("import subprocess as sp; sp.run(['rm', 'src/a.py'])", "src/a.py"),
    ("import os.path as op, os as o2; o2.unlink('src/a.py')", "src/a.py"),
    ("import json, os as o; o.rename('{S}/x', 'src/a.py')", "src/a.py"),
])
def test_aliased_module_call_is_read_like_the_module(P, code, want):
    v = run(pyc(code), P)
    assert v is not None and v.rel.startswith(want), v


@pytest.mark.parametrize("code", [
    "import os as o; o.remove('{S}/x')",
    "import os as o; print(o.getcwd())",
    "import shutil as sh; sh.rmtree('{S}/a')",
    "import subprocess as sp; sp.run(['ls', 'src'])",
])
def test_aliased_module_harmless_calls_pass(P, code):
    assert run(pyc(code), P) is None


def test_aliased_os_symlink_is_read_as_a_link():
    assert links("import os as o; o.symlink('a.sh', 'b')") == [("a.sh", "b", True)]


@pytest.mark.parametrize("code", [
    "import os as o\nf = o.symlink\nf('a.sh', 'b')",
    "import os as o\nlist(map(o.link, ['a.sh'], ['b']))",
])
def test_uncalled_aliased_link_function_is_unreadable(code):
    assert ("?", "?", True) in links(code)
    assert guard_tools.makes_link() is True


def test_write_through_an_aliased_os_symlink_is_judged_at_its_source(P):
    v = run(pyc("import os as o; o.symlink('{P}/src', '{S}/l')") + "; echo y > {S}/l/a.py", P)
    assert v is not None and v.rel.startswith("src"), v


@pytest.mark.parametrize("words", [
    ["pax", "-r", "-f", "x.pax"],
    ["pax", "-r"],
    ["pax", "-rv", "-f", "x.pax"],
    ["pax", "-rw", "a", "b"],
    ["pax", "-r", "-w", "a", "b"],
    ["pax", "-f", "x.pax", "-r"],
    ["pax", "-s", ",^/,,", "-r", "-f", "x.pax"],
    ["pax", "?", "-f", "x.pax"],
])
def test_pax_read_or_copy_is_unknown(words):
    assert guard_tools.targets(words) == ["?"]


@pytest.mark.parametrize("words, want", [
    (["pax", "-w", "-f", "out.pax", "src"], ["out.pax"]),
    (["pax", "-wf", "out.pax", "src"], ["out.pax"]),
    (["pax", "-w", "-a", "-f", "out.pax", "src"], ["out.pax"]),
    (["pax", "-w", "-x", "ustar", "-f", "out.pax", "src"], ["out.pax"]),
    (["pax", "-w", "src"], []),
    (["pax", "-w", "-f", "-", "src"], []),
    (["pax", "-f", "x.pax"], []),
    (["pax", "-v", "-f", "x.pax"], []),
])
def test_pax_archive_write_and_list(words, want):
    assert guard_tools.targets(words) == want


@pytest.mark.parametrize("cmd", [
    "pax -r -f {S}/x.pax",
    "cd {S} && pax -r < x.pax",
    "pax \"$o\" -f {S}/x.pax",
    "ln -s \"{P}/src\" {S}/l; pax -rw {S}/l {S}/m",
    pyc("import os; os.system('pax -r -f x.pax')"),
])
def test_pax_extraction_is_unknown(P, cmd):
    v = run(cmd, P)
    assert v is not None and v.rel == "?", v


@pytest.mark.parametrize("cmd, want", [
    ("pax -w -f {S}/x.pax src", None),
    ("pax -f {S}/x.pax", None),
    ("pax -w -f src/x.pax {S}", "src/x.pax"),
])
def test_pax_archive_write_is_judged_at_its_file(P, cmd, want):
    v = run(cmd, P)
    assert (v.rel if v else None) == want, v
```

### T2 moved and copied code links keep their alias · Complexity 5 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/guard_tools.py, tests/scripts/test_guard_link_alias_1263.py, tests/scripts/test_guard_tools.py
**Components:** 2
**LOC owned:** 150
**Tests:** fast
**Model:** sonnet
**Review Focus:** security: a moved, renamed or link-keeping copy of a code link (or of a folder holding one) is reported at its new name; a relative symbolic source keeps its text; a rename source is a target; deep: a moved link to a shell link follows the chain; state: only links made before the move count, copies of hard links and default copies report nothing
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- In `_code1` (Python), after the link and call patterns ran: for each match of the move and copy calls (Design rulings) at an offset after a link's offset (`at`), compare A, normalised with `os.path.normpath` (no cwd join; a relative A equal to the tail of an absolute destination after `/` counts), with each made link's destination d: d == A gives (src, B[, B/name(A)], sym); d below A (A + "/" + rest) gives (src, B/rest[, B/name(A)/rest], sym). `copytree` gives B/rest only (and B for d == A). Append the records to `_MADE` in that order, right after the call's own records.
- `follow_symlinks` / `symlinks` read from the call's keyword: only a literal `True`/`1` (copy) or a literal `False`/`0` or absence (copytree) means links are followed.
- Rename sources: the os/shutil rename and move patterns (the `_a_arg(1)` row) return `[A, B]` for the rename/move names (A only when it is a literal path without `?`), copies and links keep `[B]`; `_py_methods` `rename`/`replace` on a literal `Path(A)` receiver return A before B.
- test_guard_tools.py lines 135-144: `shutil.move('a', 'b')`, `os.rename('a', 'b')`, `os.replace('a', 'b')` and `Path('a').rename('b')` become `["a", "b"]`; `shutil.move('a', b)` becomes `["a", "?"]`; `shutil.move(a, 'b')` stays `["b"]`.
- Also run: tests/scripts/test_guard_tools.py tests/scripts/test_guard_tools_links_1242.py tests/scripts/test_guard_link_alias_1242.py tests/scripts/test_guard_code_links_1242.py tests/scripts/test_guard_review_124.py tests/scripts/test_guard_cd_mention_122.py tests/scripts/test_guard_link_code_883.py tests/scripts/test_guard_false_blocks.py
**Test code (verbatim, appended to test_guard_link_alias_1263.py):**
```python
@pytest.mark.parametrize("code", [
    "import os; os.symlink('{P}/src', '{S}/l'); os.rename('{S}/l', '{S}/n')",
    "import os; os.symlink('{P}/src', '{S}/l'); os.replace('{S}/l', '{S}/n')",
    "import os; os.symlink('{P}/src', '{S}/l'); os.renames('{S}/l', '{S}/n')",
    "import os, shutil; os.symlink('{P}/src', '{S}/l'); shutil.move('{S}/l', '{S}/n')",
    "import os; from pathlib import Path; os.symlink('{P}/src', '{S}/l'); Path('{S}/l').rename('{S}/n')",
    "import os, shutil; os.symlink('{P}/src', '{S}/l'); shutil.copy('{S}/l', '{S}/n', follow_symlinks=False)",
    "import os, shutil; os.symlink('{P}/src', '{S}/l'); shutil.copy2('{S}/l', '{S}/n', follow_symlinks=False)",
    "import os, shutil; os.symlink('{P}/src', '{S}/l'); shutil.copyfile('{S}/l', '{S}/n', follow_symlinks=False)",
    "import os; from pathlib import Path; Path('{S}/l').symlink_to('{P}/src'); os.rename('{S}/l', '{S}/n')",
    "import os as o; o.symlink('{P}/src', '{S}/l'); o.rename('{S}/l', '{S}/n')",
])
def test_moved_or_link_keeping_copy_of_a_code_link_keeps_its_alias(P, code):
    v = run(pyc(code) + "; echo y > {S}/n/a.py", P)
    assert v is not None and v.rel.startswith("src"), v


@pytest.mark.parametrize("code, write", [
    ("import os, shutil; os.makedirs('{S}/d'); os.symlink('{P}/src', '{S}/d/l'); shutil.copytree('{S}/d', '{S}/e', symlinks=True)", "{S}/e/l/a.py"),
    ("import os, shutil; os.makedirs('{S}/d'); os.symlink('{P}/src', '{S}/d/l'); shutil.move('{S}/d', '{S}/e')", "{S}/e/l/a.py"),
    ("import os, shutil; os.makedirs('{S}/d'); os.symlink('{P}/src', '{S}/d/l'); shutil.move('{S}/d', '{S}/a/')", "{S}/a/d/l/a.py"),
    ("import os; os.makedirs('{S}/d'); os.symlink('{P}/src', '{S}/d/l'); os.rename('{S}/d', '{S}/e')", "{S}/e/l/a.py"),
])
def test_moved_or_copied_folder_holding_a_code_link_keeps_its_alias(P, code, write):
    v = run(pyc(code) + "; echo y > " + write, P)
    assert v is not None and v.rel.startswith("src"), v


def test_write_in_the_same_code_through_the_moved_link_is_judged_at_its_source(P):
    v = run(pyc("import os; os.symlink('{P}/src', '{S}/l'); os.rename('{S}/l', '{S}/n'); open('{S}/n/a.py', 'w')"), P)
    assert v is not None and v.rel.startswith("src"), v


def test_moved_relative_symlink_is_read_from_its_new_folder(P):
    v = run(pyc("import os; os.symlink('../../src', '{S}/a/b/l'); os.rename('{S}/a/b/l', '{S}/n')") + "; echo y > {S}/n/a.py", P)
    assert v is not None and v.rel.startswith("src"), v


def test_moved_link_to_a_shell_link_follows_the_chain(P):
    cmd = "ln -s \"{P}/src\" {S}/a1; " + pyc("import os; os.symlink('{P}/{S}/a1', '{S}/b'); os.rename('{S}/b', '{S}/c')") + "; echo y > {S}/c/a.py"
    v = run(cmd, P)
    assert v is not None and v.rel.startswith("src"), v


@pytest.mark.parametrize("cmd", [
    "ln -s \"{P}/src\" {S}/l; " + pyc("import os; os.rename('{S}/l', '{S}/n')") + "; echo y > {S}/n/a.py",
    "ln -s \"{P}/src\" {S}/l; " + pyc("import shutil; shutil.move('{S}/l', '{S}/n')"),
    pyc("import os; os.symlink('{P}/src', '{S}/l')") + "; " + pyc("import os; os.replace('{S}/l', '{S}/n')"),
])
def test_rename_of_a_link_made_earlier_in_the_call_is_judged_at_its_source(P, cmd):
    v = run(cmd, P)
    assert v is not None and v.rel.startswith("src"), v


@pytest.mark.parametrize("code", [
    "import os; os.rename('src/a.py', '{S}/a.py')",
    "import os; os.replace('src/a.py', '{S}/a.py')",
    "import shutil; shutil.move('src/a.py', '{S}/')",
    "from pathlib import Path; Path('src/a.py').rename('{S}/a.py')",
])
def test_python_rename_source_is_a_target(P, code):
    v = run(pyc(code), P)
    assert v is not None and v.rel == "src/a.py", v


def test_unknown_move_source_after_a_code_link_is_unknown(P):
    v = run(pyc("import os, shutil; os.symlink('{P}/src', '{S}/l'); shutil.move(s, '{S}/n')"), P)
    assert v is not None and v.rel == "?", v


@pytest.mark.parametrize("cmd", [
    pyc("import os; os.rename('{S}/x', '{S}/y')") + "; echo y > {S}/y/a.py",
    pyc("import os; os.symlink('{P}/src', '{S}/l'); os.rename('{S}/x', '{S}/y')") + "; echo y > {S}/y/a.py",
    pyc("import os, shutil; os.makedirs('{S}/d'); os.symlink('{P}/src', '{S}/d/l'); shutil.copytree('{S}/d', '{S}/e')") + "; echo y > {S}/e/l/a.py",
    pyc("import shutil; shutil.move(x, '{S}/b')"),
])
def test_plain_moves_and_copies_pass(P, cmd):
    assert run(cmd, P) is None


@pytest.mark.parametrize("code, want", [
    ("import os; os.symlink('/p/src', '/t/l'); os.rename('/t/l', '/t/n')",
     [("/p/src", "/t/l", True), ("/p/src", "/t/n", True)]),
    ("import os; os.link('/p/a.py', '/t/h'); os.replace('/t/h', '/t/k')",
     [("/p/a.py", "/t/h", False), ("/p/a.py", "/t/k", False)]),
    ("import os, shutil; os.symlink('/p/src', '/t/l'); shutil.move('/t/l', '/u')",
     [("/p/src", "/t/l", True), ("/p/src", "/u", True), ("/p/src", "/u/l", True)]),
    ("import os, shutil; os.symlink('../src', '/t/d/l'); shutil.copytree('/t/d', '/u/e', symlinks=True)",
     [("../src", "/t/d/l", True), ("../src", "/u/e/l", True)]),
    ("import os, shutil; os.link('/p/a.py', '/t/h'); shutil.copy('/t/h', '/t/k', follow_symlinks=False)",
     [("/p/a.py", "/t/h", False)]),
    ("import os, shutil; os.symlink('/p/src', '/t/l'); shutil.copy('/t/l', '/t/k')", [("/p/src", "/t/l", True)]),
    ("import os; os.rename('/t/l', '/t/n'); os.symlink('/p/src', '/t/l')", [("/p/src", "/t/l", True)]),
])
def test_links_report_the_new_name_of_a_moved_or_copied_code_link(code, want):
    assert links(code) == want
```

## Review Focus

Guard package: library; categories security, deep, state; cases are named tests in T1 and T2.

## Self-review

Every #1263 bullet maps to a task (rename/move, link-keeping copy, `import os as o`, pax); the cross-segment copy is a scope ruling and a follow-up; no placeholders; T1 -> T2 is the only edge (shared files).
