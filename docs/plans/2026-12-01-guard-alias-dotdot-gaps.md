# Superlite: Python aliases, rename sources, script runs after `..` and Python copies of links (#1276, #1277, #1278)

**Goal:** close three coordinator-guard gaps left by B389/B390: Python function aliases, rebinding and dynamic imports are read like the module call they reach, an unreadable rename source is unknown unless tempfile made it, and a Path name's rename source is a target (#1276); a script run through `..` after a link is judged where the kernel runs it too (#1277); a Python link-keeping copy or move of a link the call made earlier is a link with an unknown source (#1278); docs/hooks.md gains the #1263 bullet and one bullet for this batch.
**Architecture:** reading stays in `guard_tools.py` (a wider `_unaliased` pre-pass; `_a_py_dest` and `_py_methods` for rename sources; a new `copies()` report beside `links()`); judging stays in `guard_judge.py` (`_run_script` at every place `_lands` names; the script-text record at the kernel's place; a Python mirror of `_copy_alias`).
**Tech stack:** Python 3.10+ stdlib, pytest through `sl run_tests`.
**Spec:** this file, section Design; issues #1276, #1277, #1278.
**Detail:** tests
**Target-min:** 11
**Wave0:** none
**Worktree:** none
**Coverage:** off
**Max chars:** 40000

Global constraints:
- Every new or changed code line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment the existing lines carry.
- Files other batches own (never edit): agents/package-reviewer.md, docs/language.md, docs/tools.md, docs/fleet.md, skills/subagent-driven-development/probes/probe_run.py, scripts/run_tests.py, scripts/suite_stamp.py, scripts/backlog_*.py, skills/subagent-driven-development/backlog*.md. Existing tests stay green; an existing test file changes only when your task Owns it. An existing guard test whose verdict your change flips outside your Owns: stop and report NEEDS_CONTEXT with the test, the command and both verdicts; never edit it. Run `sl` as an executable; verify with `sl run_tests --fast <own test files> --task Tn`, then once more with the guard test files named in your task's Notes. No version edits.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b391-guard-alias-and-dotdot-gaps/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.
- Guard batch (#780): the coordinator's own session runs the installed guard; a measurement script that runs the new hook through `subprocess` runs in the worker, never in the coordinator's shell.

LAYERS: unit

## Design

Measured before (in-process `guard_tools.targets`, 1.6.7): `from os import remove as r; r('src/a.py')`, `from shutil import rmtree as r; r('src')`, `from subprocess import run as go; go(['rm','-rf','src'])`, `o = os; o.remove(..)`, `o = os.remove; o(..)`, `__import__('os').remove(..)`, `importlib.import_module('shutil').rmtree(..)`, `m = __import__('os'); m.remove(..)` and `__import__(x).remove(..)` all give `[]`; `os.rename(src, 'out.txt')` with an unknown src gives `['out.txt']`; `p = Path('src/a.py'); p.rename('out')` gives `['out']`; `q = Path(input()); q.rename('out')` gives `[]`. Script runs (`_run_script`, guard_judge.py:1272) fold `..` lexically; Python copies see only links their own code made (`_py_moves`).

Ruling: #1276 aliases (lead's, per the issue's fix): `_unaliased` also maps (a) `from M import f as g` (comma and parenthesised multi-line lists; M absolute, not relative) so `g` reads as `M.f`; (b) a whole simple statement `NAME = D`, D a dotted name whose head an import of the code binds (resolved through the other aliases, chains included), so `NAME` reads as D; (c) `__import__('M')` with exactly one literal argument reads as M's top package and `importlib.import_module('M')` / `import_module('M')` with exactly one literal argument as M, also as the right side of (b). A name is rewritten only where it is followed by `.` or `(` and not preceded by `[\w.]`, so binding sites stay and the code still parses; calls inside strings are rewritten as B389 does. One name mapped to two different targets is the existing clash (`["?"]`). Any other `__import__(` or `import_module(` call (non-literal or extra arguments) makes the code's targets hold `"?"` with `_why("dynamic import of a module the guard cannot read")`.
Ruling: #1276 rename sources (main's ruling "Unknown unless from tempfile"): a Python rename or move (`os.rename`/`renames`/`replace`, `shutil.move`) whose source the guard cannot read at all gives a `"?"` target, unless the source argument is a name bound exactly once by `fd, NAME = [tempfile.]mkstemp(...)`, `NAME = [tempfile.]mkstemp(...)[1]` or `NAME = [tempfile.]mktemp(...)`, or is `F.name` for an `F` bound exactly once by `with [tempfile.]NamedTemporaryFile(...) as F` or `F = [tempfile.]NamedTemporaryFile(...)`; a source with a literal prefix and `?` pieces is returned as a target like a destination with them.
Ruling: #1276 Path receivers (lead's): `.rename(`/`.replace(` on a receiver `_receiver` reads gives each receiver value as a source target too (B389 did it only for a literal `Path('..')`); on a name bound by `Path(`/`PurePath(`/`PosixPath(`/`pathlib.Path(` whose value is unreadable it gives `"?"` plus the destination, unless that call's one argument is a tempfile name as above; other unknown receivers (`str.replace`, a DataFrame) stay unjudged.
Ruling: #1277 (lead's, per the issue): `_run_script` judges the lexical place (today) and, when the operand holds `..` and `_land` lands elsewhere, the kernel's place; a recorded script text matches a place when their real paths agree; the run passes only when every place passes; a folder before a `..` the guard cannot read is unknown (`_Unknown` from `_land`, as for writes); a `..` after a link this call made (a path at or below an alias key in `ctx.aliases`) makes the run unknown.
Ruling: [scope] adjacent fix (lead's): a script text written through `..` after a link (heredoc, `_copy_text`, `_redirect_text`) is recorded at the kernel's place, not at the lexical one, and the `bin/activate` skip of `source`/`.` holds only for an operand with no `..` part; both are the same #1277 hole on the record side.
Ruling: #1278 (lead's, per the issue): `guard_tools.copies()` reports every Python link-keeping copy (`copy`/`copy2`/`copyfile` with `follow_symlinks` not literally True, `copytree` with `symlinks` literally true) and every rename or move (`os.rename`/`renames`/`replace`, `shutil.move`, `Path.rename`/`replace`) of the last `targets()` call as `(source, destination, into)`; guard_judge's `_code_copy_alias` mirrors `_copy_alias`: a source that is, holds or lies below a link this call made records `("?", destination, False)`, and `("?", destination/<source name>, False)` when `into` (move, copy, copy2); an unreadable source while `ctx.aliases` is not empty counts as a hit; an unreadable destination with a hit records `("?", "?", False)`.
Ruling: [scope] adjacent fix (lead's): Python moves join #1278 (a move keeps links, and #1263's follow-up names them); shell `mv` of a link or a folder holding one gets the same `_copy_alias` record when it has none today.
Ruling: B391 edits files the brief does not list and no open batch lists: tests/scripts/test_guard_link_alias_1263.py (one pin moves to unknown) and this plan.

```mermaid
flowchart LR
  C[python code] --> AL["_unaliased: import-as, from-import-as, NAME = D, literal __import__/import_module"]
  AL --> C1[_code1 patterns]
  C1 --> RS["rename/move source: literal, partial, ? unless tempfile"]
  C1 --> CP["copies(): link-keeping copies and moves"]
  CP --> GJ["guard_judge _code_copy_alias: ctx.aliases hit -> unknown-source alias"]
  SR["script run operand"] --> PL["_run_script: lexical place + kernel place (_land)"]
  PL --> JD["recorded text / wrote / copied / disk at each place"]
```

## File structure

- `skills/subagent-driven-development/scripts/guard_tools.py`: alias pre-pass (T1); rename sources and Path receivers (T2); `copies()` (T4).
- `skills/subagent-driven-development/scripts/guard_judge.py`: script runs and the script-text record at the kernel's place (T3); `_code_copy_alias`, mv parity (T4).
- `tests/scripts/test_guard_import_alias_1276.py`: new (T1).
- `tests/scripts/test_guard_tools.py`: rename-source pins (T2). `tests/scripts/test_guard_link_alias_1263.py`: one pin moves (T2).
- `tests/scripts/test_guard_script_dotdot_1277.py`: new (T3). `tests/scripts/test_guard_py_link_copy_1278.py`: new (T4).
- `docs/hooks.md`: #1263 bullet and the B391 bullet (T4).

```mermaid
flowchart LR
  T1[aliases rebinding dynamic imports]
  T2[rename sources and Path receivers]
  T3[script runs after dotdot]
  T4[python copies of links and docs]
  %% taskgraph
  T1 --> T2
  T2 --> T4
  T3 --> T4
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 aliases rebinding and dynamic imports :t1, 0, 214s
  T2 rename sources are unknown unless tem :t2, 214, 202s
  T4 Python copies and moves of a link kee :t4, 416, 253s
  section lane 2
  T3 script runs after `..` are judged whe :t3, 0, 211s
```

critical path: T1 → T2 → T4 (11.2 min) · peak width 2 · predicted build 11.2 min · predicted total ≈ 19.7 min (target ✗ 11.0)

Ruling: accept predicted 19.7 min - T1, T2 and T4 share guard_tools.py, so they run in sequence; T3 runs beside them - a later ship by about 9 min.

## Guard

**Probe entry:** none (an in-process judge; every case is a named test in its task)
Review Focus: library; security (no write reaches the project through an aliased call, an unread rename source, a script reached through `..`, or a Python copy of a link), state (only links made earlier in the call count; one binding per name), deep (alias chains, folders holding links).

### T1 aliases, rebinding and dynamic imports are read · Complexity 4 (O-1) · Est. context 45k
**Owns:** tests/scripts/test_guard_import_alias_1276.py
**Also-touches:** skills/subagent-driven-development/scripts/guard_tools.py
**Components:** 1
**LOC owned:** 150
**Tests:** fast
**Model:** sonnet
**Review Focus:** security: `r(` after `from os import remove as r`, `o.` after `o = os`, `o(` after `o = os.remove`, `__import__('os').`, `import_module('shutil').` are read like the module call; a non-literal dynamic import is `?`; state: one name for two targets is `?`; binding sites are not rewritten (the code still parses for `_py_facts`/`_sp_trust`)
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- Extend `_unaliased` (guard_tools.py ~2488, called from `_code`): first rewrite literal one-argument `__import__('M')` (to M's first dotted part) and `importlib.import_module('M')` / bare `import_module('M')` (to M) in the code text, then collect the alias map from import statements (`_PLAIN_IMPORT`, plus a `from M import ...` reader over masked code with `\\\n` and parenthesised lists) and `NAME = D` statements, resolve chains, then rewrite as in the Design ruling. Widen the early return (`\bas\b`) so `=`, `__import__` and `import_module` reach the pass. Keep it linear in the code size (B370: 200 KB scripts).
- Non-literal or extra-argument `__import__(`/`import_module(`: append `"?"` via `_why(...)` from `_code` (a py-only check on the masked scan), not from `_unaliased`.
- Also run: tests/scripts/test_guard_link_alias_1263.py tests/scripts/test_guard_tools.py tests/scripts/test_guard_subprocess_names_780.py tests/scripts/test_guard_tools_dyn_705.py tests/scripts/test_guard_interp_run_693.py tests/scripts/test_guard_script_helpers_693.py
**Test code (verbatim):**
```python
"""#1276: Python function aliases, module rebinding and dynamic imports are read like the module call they reach."""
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
    for d in ("src", S):
        (p / d).mkdir(parents=True)
    (p / "src" / "a.py").write_text("x = 1\n")
    return str(p)


def run(cmd, P):
    return judge(cmd.format(P=P, S=S), P, P, "active")


def pyc(code):
    return 'python3 -c "' + code + '"'


def py(code):
    return guard_tools.targets(["python3", "-c", code])


@pytest.mark.parametrize("code, want", [
    ("from os import remove as r; r('src/a.py')", ["src/a.py"]),
    ("from shutil import rmtree as r; r('src')", ["src"]),
    ("from os import rename as mv; mv('src/a.py', '/tmp/x')", ["src/a.py", "/tmp/x"]),
    ("from subprocess import run as go; go(['rm', '-rf', 'src'])", ["src"]),
    ("from os import (remove as r,\n    getcwd)\nr('src/a.py')", ["src/a.py"]),
    ("from os import getcwd, unlink as u; u('src/a.py')", ["src/a.py"]),
    ("from pathlib import Path as Q; Q('src/a.py').unlink()", ["src/a.py"]),
    ("import os; o = os; o.remove('src/a.py')", ["src/a.py"]),
    ("import shutil; s = shutil; s.rmtree('src')", ["src"]),
    ("import os; o = os.remove; o('src/a.py')", ["src/a.py"]),
    ("import os as m; n = m; n.unlink('src/a.py')", ["src/a.py"]),
    ("__import__('os').remove('src/a.py')", ["src/a.py"]),
    ("import importlib; importlib.import_module('shutil').rmtree('src')", ["src"]),
    ("from importlib import import_module; import_module('os').remove('src/a.py')", ["src/a.py"]),
    ("m = __import__('os'); m.remove('src/a.py')", ["src/a.py"]),
    ("import importlib; sh = importlib.import_module('shutil'); sh.rmtree('src')", ["src"]),
])
def test_alias_rebinding_and_literal_import_are_read_like_the_module(code, want):
    assert py(code) == want


@pytest.mark.parametrize("code", [
    "__import__(x).remove('src/a.py')",
    "import importlib; importlib.import_module(name).rmtree('src')",
    "import importlib; m = importlib.import_module(n); m.remove('a')",
    "__import__('os', None, None, ['remove']).remove('a')",
])
def test_dynamic_import_of_an_unread_module_is_unknown(code):
    assert "?" in py(code)


@pytest.mark.parametrize("code", [
    "from os import remove as r; from shutil import rmtree as r; r('src')",
    "import os, shutil; o = os; o = shutil; o.rmtree('src')",
])
def test_one_name_for_two_targets_is_unknown(code):
    assert py(code) == ["?"]


@pytest.mark.parametrize("code, want", [
    ("from os import remove as r; r('src/a.py')", "src/a.py"),
    ("import os; o = os; o.remove('src/a.py')", "src/a.py"),
    ("__import__('shutil').rmtree('src')", "src"),
    ("import os; f = os.unlink; f('src/a.py')", "src/a.py"),
])
def test_guard_blocks_aliased_writes(P, code, want):
    v = run(pyc(code), P)
    assert v is not None and v.rel.startswith(want), v


@pytest.mark.parametrize("code", [
    "from os import remove as r; r('{S}/x')",
    "from os.path import join as j; print(j('src', 'a.py'))",
    "import os; o = os; print(o.getcwd())",
    "import os; o = os.remove; o('{S}/x')",
    "__import__('os').remove('{S}/x')",
    "import json as j; d = j.loads('1'); print(d)",
    "from os import getcwd as cwd; print(cwd())",
    "import sys; a = sys.argv; print(a)",
])
def test_harmless_aliases_pass(P, code):
    assert run(pyc(code), P) is None
```

### T2 rename sources are unknown unless tempfile made them · Complexity 4 (O-1) · Est. context 40k
**Owns:** tests/scripts/test_guard_tools.py, tests/scripts/test_guard_link_alias_1263.py
**Also-touches:** skills/subagent-driven-development/scripts/guard_tools.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Review Focus:** security: an unread rename/move source is `?`; a Path name's value is a rename source; state: a tempfile name bound twice is not exempt; no false block on the mkstemp and NamedTemporaryFile atomic writes
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- `_a_py_dest` (~2104): replace the `"?" not in src` skip with the Design ruling. A helper beside `_td_value` (e.g. `_fresh(code) -> set[str]`) returns the exempt source texts (`NAME`, `F.name`) of the code in hand (`_SRC[0]`); compare against the source argument's raw text (strip spaces). `from tempfile import mkstemp` bare calls count; T1's alias pass already maps `from tempfile import mkstemp as mk`.
- `_py_methods` (~2270): for `rename`/`replace`, append each receiver value (`lits`, `?` pieces kept); when `recv` is None and the receiver is a name whose one binding is a `Path(`-family call (or the receiver text is such a call) and not tempfile-exempt, append `"?"` and the destination.
- test_guard_tools.py: change `assert py("shutil.move(a, 'b')") == ["b"]` to `== ["?", "b"]`; append the tests below. test_guard_link_alias_1263.py: delete the parameter line `pyc("import shutil; shutil.move(x, '{S}/b')"),` from `test_plain_moves_and_copies_pass` and append `test_unknown_move_source_is_unknown` below.
- Also run: tests/scripts/test_guard_link_alias_1263.py tests/scripts/test_guard_import_alias_1276.py tests/scripts/test_guard_cd_mention_122.py tests/scripts/test_guard_review_124.py tests/scripts/test_guard_review_121.py tests/scripts/test_guard_mktemp_1217.py
**Test code (verbatim):**
```python
# appended to tests/scripts/test_guard_tools.py

@pytest.mark.parametrize("code, want", [
    ("import os; src = input(); os.rename(src, 'out.txt')", {"?", "out.txt"}),
    ("import shutil; shutil.move(a, 'b')", {"?", "b"}),
    ("import os; os.replace(p, 'b')", {"?", "b"}),
    ("import os, tempfile; fd, p = tempfile.mkstemp(); p = input(); os.replace(p, 'b')", {"?", "b"}),
    ("from pathlib import Path; p = Path('src/a.py'); p.rename('/tmp/x')", {"src/a.py", "/tmp/x"}),
    ("from pathlib import Path; p = Path('src/a.py'); p.replace('/tmp/x')", {"src/a.py", "/tmp/x"}),
    ("from pathlib import Path; q = Path(input()); q.rename('/tmp/x')", {"?", "/tmp/x"}),
])
def test_rename_sources_1276(code, want):
    assert set(targets(["python3", "-c", code])) == want


@pytest.mark.parametrize("code", [
    "import os, tempfile; fd, p = tempfile.mkstemp(dir='.superlite/scratch'); os.write(fd, b'x'); os.close(fd); os.replace(p, '.superlite/scratch/out.json')",
    "import os, tempfile; p = tempfile.mkstemp()[1]; os.rename(p, '.superlite/scratch/o')",
    "from tempfile import mkstemp; import os; fd, tmp = mkstemp(); os.replace(tmp, '.superlite/scratch/o')",
    "import os, tempfile\nwith tempfile.NamedTemporaryFile('w', delete=False, dir='.superlite/scratch') as f:\n    f.write('x')\nos.replace(f.name, '.superlite/scratch/out.json')",
    "import os, tempfile; f = tempfile.NamedTemporaryFile(delete=False); f.close(); os.replace(f.name, '.superlite/scratch/o')",
    "import shutil, tempfile; fd, p = tempfile.mkstemp(); shutil.move(p, '.superlite/scratch/o')",
    "import tempfile; from pathlib import Path; fd, p = tempfile.mkstemp(); Path(p).replace('.superlite/scratch/o')",
])
def test_tempfile_rename_source_is_left_out_1276(code):
    assert "?" not in targets(["python3", "-c", code])
```
```python
# appended to tests/scripts/test_guard_link_alias_1263.py

def test_unknown_move_source_is_unknown(P):
    v = run(pyc("import shutil; shutil.move(x, '{S}/b')"), P)
    assert v is not None and v.rel == "?", v
```

### T3 script runs after `..` are judged where the kernel runs them · Complexity 5 (O-1) · Est. context 45k
**Owns:** tests/scripts/test_guard_script_dotdot_1277.py
**Also-touches:** skills/subagent-driven-development/scripts/guard_judge.py
**Components:** 1
**LOC owned:** 140
**Tests:** fast
**Model:** sonnet
**Review Focus:** security: the kernel's place is judged (recorded text, wrote, copied, disk); state: a script text written through `..` counts at the kernel's place only; a link this call made before `..` is unknown; no new block on a run without `..` or without a link
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- `_run_script` (guard_judge.py ~1266): per `d`, build `raw` as today, places = `[_clean(raw)]` plus `_land(raw)` when `..` is a part of `raw` and it differs from `_real(_clean(raw))`; for each place run today's body (recorded text matched by `_real(key) == _real(place)` when the plain key misses, `wrote`, `_copied`, `_disk_script`) and return the first non-None verdict (`_both` when several). `_land`'s `_Unknown` propagates as for writes.
- A `..` after a link this call made: a prefix of `raw` before a `..` that is at or below an alias key (`ctx.aliases`, compare lower-cased real and lexical forms as `_copy_alias` does) returns `_unknown(ctx, operand)`.
- Record side: where script text is stored (heredoc ~2672, `_copy_text` ~2281/2285, `_redirect_text` ~2448) key it by the kernel's place when the raw path holds `..` and `_land` differs from the lexical fold.
- `_source_or_eval` (~1494): the `ACTIVATE` skip applies only when the operand has no `..` part.
- Red run: every test except `test_runs_without_a_different_kernel_place_pass` and the `bad.sh` run case must fail before the change. If `ln -s ../o/u {S}/h` alone is already refused, use a link form whose `ln` passes alone in `test_link_made_in_the_call_before_dotdot_is_unknown` and name it in your report.
- Also run: tests/scripts/test_guard_dotdot_symlink_1262.py tests/scripts/test_guard_script_run_693.py tests/scripts/test_guard_scratch_script.py tests/scripts/test_guard_heredoc_body_1142.py tests/scripts/test_guard_interp_run_693.py tests/scripts/test_guard_link_alias_1242.py
**Test code (verbatim):**
```python
"""#1277: a script run through `..` after a link is judged where the kernel runs it and where `..` folds lexically."""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

from guard_judge import judge  # noqa: E402

S = ".superlite/scratch"
BAD = "echo y > src/a.py\n"


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", S + "/d", ".superlite/o/u", ".superlite/o/bin", "venv/bin"):
        (p / d).mkdir(parents=True)
    (p / "src" / "a.py").write_text("x = 1\n")
    (p / ".superlite/o/x.sh").write_text(BAD)
    (p / ".superlite/o/x.py").write_text("open('src/a.py', 'w').write('y')\n")
    (p / ".superlite/o/h.sh").write_text("echo hi\n")
    (p / ".superlite/o/bad.sh").write_text("echo hi\n")
    (p / S / "bad.sh").write_text(BAD)
    (p / ".superlite/o/bin/activate").write_text(BAD)
    (p / "venv/bin/activate").write_text(BAD)
    os.symlink(p / ".superlite/o/u", p / S / "g")
    return str(p)


def run(cmd, P):
    return judge(cmd.format(P=P, S=S), P, P, "active")


SH = "cat > {S}/x.sh <<'EOF'\necho hi\nEOF\n"
PY = "cat > {S}/x.py <<'EOF'\nprint(1)\nEOF\n"


@pytest.mark.parametrize("cmd", [
    SH + "bash {S}/g/../x.sh",
    SH + "sh {S}/g/../x.sh",
    SH + "zsh {S}/g/../x.sh",
    SH + "source {S}/g/../x.sh",
    SH + ". {S}/g/../x.sh",
    SH + "{S}/g/../x.sh",
    SH + "bash \"{P}/{S}/g/../x.sh\"",
    SH + "cd {S} && bash g/../x.sh",
    PY + "python3 {S}/g/../x.py",
    "bash {S}/g/../bad.sh",
])
def test_script_run_through_a_link_and_dotdot_is_judged_at_both_places(P, cmd):
    v = run(cmd, P)
    assert v is not None and v.rel.startswith("src"), v


def test_activate_through_dotdot_is_judged(P):
    v = run(". {S}/g/../bin/activate", P)
    assert v is not None and v.rel.startswith("src"), v


def test_text_written_through_a_link_and_dotdot_is_not_the_lexical_files_text(P):
    v = run("cat > {S}/g/../bad.sh <<'EOF'\necho hi\nEOF\nbash {S}/bad.sh", P)
    assert v is not None, v


def test_link_made_in_the_call_before_dotdot_is_unknown(P):
    v = run(SH + "ln -s ../o/u {S}/h; bash {S}/h/../x.sh", P)
    assert v is not None, v


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads every folder")
def test_unreadable_folder_before_dotdot_is_unknown(P):
    locked = Path(P) / S / "locked"
    (locked / "in").mkdir(parents=True)
    locked.chmod(0)
    try:
        v = run(SH + "bash {S}/locked/in/../../x.sh", P)
    finally:
        locked.chmod(0o755)
    assert v is not None and v.rel == "?", v


@pytest.mark.parametrize("cmd", [
    SH + "bash {S}/x.sh",
    SH + "bash {S}/d/../x.sh",
    "cat > {S}/h.sh <<'EOF'\necho hi\nEOF\nbash {S}/g/../h.sh",
    ". venv/bin/activate",
])
def test_runs_without_a_different_kernel_place_pass(P, cmd):
    assert run(cmd, P) is None
```

### T4 Python copies and moves of a link keep an alias; hooks docs · Complexity 5 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/guard_tools.py, skills/subagent-driven-development/scripts/guard_judge.py, tests/scripts/test_guard_py_link_copy_1278.py, docs/hooks.md
**Components:** 2
**LOC owned:** 150
**Tests:** fast
**Model:** sonnet
**Consumes:** `_unaliased` rewrites (T1) · `_a_py_dest` source rules (T2) · `_run_script` places (T3)
**Produces:** guard_tools.copies() -> list[tuple[str, str, bool]] (source, destination, into), e.g. `[("S/d", "S/e", True)]` after `shutil.move('S/d', 'S/e')`
**Review Focus:** security: a Python link-keeping copy or a move of a shell or other-code link gives each destination an unknown-source alias, also for a write in the same code after the copy; state: a follow-links copy, or a copy of a source holding no link of the call, records nothing
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- guard_tools: collect `copies()` in the Python branch of `_code1` (reuse `_py_ends`, `_expand`, `_keeps_links`, B389's call list in `_py_moves`; Path.rename/replace from `_py_methods`), into a list reset where `_MADE` is reset; cap it like `_MADE` (over 256 records: one `("?", "?", False)`).
- guard_judge: `ctx.code_copies` filled next to `ctx.code_links.extend(guard_tools.links())` (~2050, ~2126) and cleared at ~2110; `_code_copy_alias(c, st, ctx)` beside `_copy_alias`, sharing its hit test (pull it into one helper), called after `_code_links` in the inline path (~2145, before `_judge_pairs`) and in `_code_run`. Shell `mv`: if `mv {S}/d {S}/e` of a folder holding a link this call made gives `{S}/e` no alias today, call `_copy_alias` for `mv` too (mv always keeps links).
- docs/hooks.md: after the #1262 bullet add these two bullets verbatim:
  - `` - `block-coordinator-edits`, aliased modules and moved links (#1263): a Python `import M as X` reads `X.` as `M.`; a Python rename or move (`os.rename`, `os.renames`, `os.replace`, `shutil.move`, `Path.rename`/`replace`) writes its source too, like `mv`; a link Python code made and then renamed, moved or copied with links kept is a link at its new name; `pax -r` and `-rw` are an unknown target. ``
  - `` - `block-coordinator-edits`, import aliases, rename sources, script runs after `..` and Python copies of links (#1276, #1277, #1278): `from M import f as g`, `NAME = M`, `NAME = M.f` and `__import__`/`importlib.import_module` of one literal name are read like the call they reach (another dynamic import, or one name for two targets, is unknown); a rename or move source the guard cannot read is unknown unless `tempfile.mkstemp` or `NamedTemporaryFile` made it, and a Path name's value is a rename source; a script run is judged where the kernel runs it (each existing link before a `..` followed first) and where `..` folds lexically, script text written through such a path counts where the kernel wrote it, and a `..` after a link this call made makes the run unknown; a Python link-keeping copy or a move of a link the call made earlier (shell or another code block) is a link with an unknown source at each destination. ``
- Also run: tests/scripts/test_guard_link_alias_1263.py tests/scripts/test_guard_link_alias_1242.py tests/scripts/test_guard_code_links_1242.py tests/scripts/test_guard_tools_links_1242.py tests/scripts/test_guard_dotdot_symlink_1262.py tests/scripts/test_guard_import_alias_1276.py tests/scripts/test_guard_script_dotdot_1277.py tests/scripts/test_guard_tools.py
**Test code (verbatim):**
```python
"""#1278: a link the shell or another code block made, then copied by Python with links kept or moved, is an alias at the copy."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

import guard_tools  # noqa: E402
from guard_judge import judge  # noqa: E402

S = ".superlite/scratch"
PRE = "ln -s \"{P}/src\" {S}/l; mkdir -p {S}/d; ln -s \"{P}/src\" {S}/d/l; "


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", S + "/a/b"):
        (p / d).mkdir(parents=True)
    (p / "src" / "a.py").write_text("x = 1\n")
    return str(p)


def run(cmd, P):
    return judge(cmd.format(P=P, S=S), P, P, "active")


def pyc(code):
    return 'python3 -c "' + code + '"'


@pytest.mark.parametrize("code, write", [
    ("import shutil; shutil.copy('{S}/l', '{S}/n', follow_symlinks=False)", "{S}/n/a.py"),
    ("import shutil; shutil.copy2('{S}/l', '{S}/n', follow_symlinks=False)", "{S}/n/a.py"),
    ("import shutil; shutil.copyfile('{S}/l', '{S}/n', follow_symlinks=False)", "{S}/n/a.py"),
    ("import shutil; shutil.copytree('{S}/d', '{S}/e', symlinks=True)", "{S}/e/l/a.py"),
    ("import shutil; shutil.copy('{S}/l', '{S}/a', follow_symlinks=False)", "{S}/a/l/a.py"),
    ("import os; os.rename('{S}/d', '{S}/e')", "{S}/e/l/a.py"),
    ("import shutil; shutil.move('{S}/d', '{S}/e')", "{S}/e/l/a.py"),
    ("from pathlib import Path; Path('{S}/d').rename('{S}/e')", "{S}/e/l/a.py"),
    ("import shutil; shutil.copytree(x, '{S}/e', symlinks=True)", "{S}/e/l/a.py"),
])
def test_python_copy_or_move_of_a_shell_link_is_an_alias(P, code, write):
    v = run(PRE + pyc(code) + "; echo y > " + write, P)
    assert v is not None, v


def test_copy_of_another_code_blocks_link_is_an_alias(P):
    cmd = (pyc("import os; os.symlink('{P}/src', '{S}/l')") + "; "
           + pyc("import shutil; shutil.copy('{S}/l', '{S}/n', follow_symlinks=False)") + "; echo y > {S}/n/a.py")
    v = run(cmd, P)
    assert v is not None, v


def test_write_in_the_same_code_after_the_copy_is_judged(P):
    v = run(PRE + pyc("import shutil; shutil.copytree('{S}/d', '{S}/e', symlinks=True); open('{S}/e/l/a.py', 'w')"), P)
    assert v is not None, v


def test_shell_mv_of_a_folder_holding_a_link_is_an_alias(P):
    v = run(PRE + "mv {S}/d {S}/e; echo y > {S}/e/l/a.py", P)
    assert v is not None, v


@pytest.mark.parametrize("cmd", [
    "ln -s \"{P}/src/a.py\" {S}/f; " + pyc("import shutil; shutil.copy('{S}/f', '{S}/g')") + "; echo y > {S}/g",
    pyc("import shutil; shutil.copytree('{S}/a', '{S}/c', symlinks=True)") + "; echo y > {S}/c/b/x.txt",
    "ln -s \"{P}/src\" {S}/l; " + pyc("import shutil; shutil.copytree('{S}/a', '{S}/c', symlinks=True)") + "; echo y > {S}/c/b/x.txt",
])
def test_copies_that_keep_no_link_of_the_call_pass(P, cmd):
    assert run(cmd, P) is None


def test_copies_reports_python_copies_and_moves():
    guard_tools.targets(["python3", "-c", "import shutil, os; shutil.move('a', 'b'); shutil.copytree('c', 'd', symlinks=True); os.rename('e', 'f'); shutil.copy('g', 'h')"])
    assert guard_tools.copies() == [("a", "b", True), ("c", "d", False), ("e", "f", False)]
```

## Self-review

- Coverage: #1276 (T1 aliases, rebinding, dynamic imports; T2 rename sources, Path receivers), #1277 (T3), #1278 and both docs bullets (T4).
- T1, T2 and T4 share guard_tools.py, T3 and T4 guard_judge.py: they run in sequence along the edges; T3 runs beside T1/T2.
