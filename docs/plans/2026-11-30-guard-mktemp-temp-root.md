# Superlite: a variable set from $(mktemp ...) names a fresh folder below the temp root (#1217)

**Goal:** the coordinator guard's shell judge resolves `NAME=$(mktemp [-d] [-q] [-t PREFIX])` to `<temp root>/?`, so writes below that folder pass the way other temp-root writes do (#1217), while a TMPDIR the command sets, `-p`, a template and every other form stay unknown.
**Architecture:** `guard_judge.py` only. The assignment branch of the segment walk (`if c.persist: for w, d in assigns:`) asks a new `_mktemp_value` before `_expand`; the value `<root>/?` is a fresh place, not a glob (`_expand` leaves it out of `ctx.vglob`), so its writes go through `_check` and are recorded for #780's script tracking. A `..` that climbs through its `?` part is unknown in `_judge_path` and `_cd_to`. `guard_tools.py` is unchanged (Python's `tempfile` already has `temp_root`).
**Tech stack:** Python 3.10+ stdlib, pytest through `sl run_tests`.
**Spec:** this file, section Design; issue #1217.
**Detail:** tests
**Target-min:** 11
**Wave0:** none
**Worktree:** none
**Coverage:** off

Global constraints:
- Every new or changed code line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment the existing lines carry.
- Existing tests stay green; an existing test file changes only when the task Owns it. Run `sl` as an executable; verify with `sl run_tests --fast <own test files> --task Tn`. No version edits.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b366-guard-mktemp-temp-root/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.
- Guard batch (#780): the coordinator's own session runs the installed guard; a measurement script that runs the new hook through `subprocess` runs in the worker, never in the coordinator's shell.

LAYERS: unit

## Design

#1217: session test scripts run `tmp=$(mktemp -d)` and write a stub to `$tmp/.local/bin/uv`; the guard reads the assigned `$(...)` as unknown (`guard_judge.py:2213`) and blocks the command (`unresolved $tmp/.local/bin/uv`). Python's `tempfile.mkdtemp()` already reads as `<root>/?` (`guard_tools._temp`, #458, #746); shell `mktemp` has nothing like it.

Ruling (main's, #1217): resolve the safe forms.
Ruling: resolved forms: a plain `NAME=` assignment (also after `export`, `local`, `declare`, `readonly`) whose whole value is one `$(mktemp ARGS)` or `` `mktemp ARGS` ``, optionally inside double quotes, where ARGS are only `-d`, `-q`, `-t PREFIX` (also clustered: `-dq`, `-dt PREFIX`), PREFIX matching `[A-Za-z0-9._-]+` and not starting with `-`. Every other form stays unknown as today: a template operand, `-p`/`--tmpdir`/`-u`/any long option or other flag, a redirect or `||`/`&&`/`;` inside, an assignment prefix inside (`$(TMPDIR=x mktemp)`), text around the substitution (`$(mktemp -d)/sub`), `NAME+=`, an array - cost if wrong: one more form a later issue adds.
Ruling: the root: the hook's TMPDIR when absolute (trailing `/` cut), `MKTEMP_FALLBACK` (the system default temp folder, value in T1 Notes) when TMPDIR is unset or empty; it must be an existing folder with no glob character, else unknown. macOS `mktemp` uses the per-user temp folder (`getconf DARWIN_USER_TEMP_DIR`), which equals TMPDIR in a normal session; Python has no confstr for it. A mktemp folder is new, so a path below it without `..` is never a project file whichever root is named - cost if wrong: a sandbox TMPDIR names the wrong temp folder; the verdict stays right.
Ruling: TMPDIR set: unknown when the variable state holds `TMPDIR` (assigned, exported, unset, read) or any text the walk judges in this call (the command, a `-c` body, a heredoc or a session script) names `TMPDIR` other than as a read (`$TMPDIR`, `${TMPDIR}`, `${TMPDIR:-x}`, `${TMPDIR-x}`, `${TMPDIR:+x}`, `${TMPDIR+x}`, `${TMPDIR:?x}`, `${TMPDIR?x}`). Only TMPDIR counts: `mktemp` reads no TEMP or TMP, and `TMP=$(mktemp -d)` is a common name - cost if wrong: a false block, as today.
Ruling: the `?` of a mktemp value is a fresh name, not a glob: words built from it are judged and recorded by `_check` like a literal temp path (writes enter `wrote`, a heredoc script written there is judged when run, any other write of it is unknown, #780). A value assigned with a literal glob stays a glob.
Ruling: a `..` that climbs through a `?` part is unknown: in a target (`$t/../x`), after `cd "$t"` (`../x`), and in a `cd` target - cost if wrong: a false block on a script that climbs out of its own temp folder.

```mermaid
flowchart LR
  A["NAME=$(mktemp -d)"] --> MV["_mktemp_value: root and form checks"]
  MV -->|"&lt;root&gt;/?"| V["st.vars NAME"]
  MV -->|None| U["unknown, as today"]
  V --> E["_expand: no vglob for the fresh part"]
  E --> C["_check: record write, _judge_path"]
  C --> J["? part: outside passes, holds project or .. is unknown"]
```

## File structure

- `skills/subagent-driven-development/scripts/guard_judge.py`: `MKTEMP_FALLBACK`, `_mktemp_root`, `_mktemp_value`, the TMPDIR-set flag in `_walk_text`, the assignment branch, `_expand`'s glob test, `_judge_path` and `_cd_to` for a `?` base.
- `tests/scripts/test_guard_mktemp_1217.py`: new.

```mermaid
flowchart LR
  T1[mktemp temp root]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 mktemp values name a fresh temp folde :t1, 0, 637s
```

critical path: T1 (10.6 min) · peak width 1 · predicted build 10.6 min · predicted total ≈ 27.1 min (target ✗ 11.0)

## Guard judge

### T1 mktemp values name a fresh temp folder · Complexity 5 (O-1) · Est. context 55k
**Owns:** skills/subagent-driven-development/scripts/guard_judge.py, tests/scripts/test_guard_mktemp_1217.py
**Components:** 2
**LOC owned:** 230
**Tests:** fast
**Model:** sonnet
**Produces:** guard_judge.MKTEMP_FALLBACK: str · guard_judge._mktemp_value(val: str, st, ctx) -> str | None
e.g. _mktemp_value("$(mktemp -d)", st, ctx) -> "/private/var/T/?" (hook TMPDIR "/private/var/T/")
e.g. _mktemp_value('"$(mktemp -dt sl)"', st, ctx) -> "/private/var/T/?"
e.g. _mktemp_value("$(mktemp -p /x -d)", st, ctx) -> None
**Review Focus:** security: no write below a mktemp value reaches the project (`..`, links, scripts written there and run); state: a TMPDIR the command or a judged script sets keeps the value unknown; protocol: every form outside the ruled list stays unknown
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- `MKTEMP_FALLBACK`: a module constant holding the value `test_tmpdir_unset_uses_fallback` asserts (the tests patch it). `_mktemp_root(ctx)`: `os.environ.get("TMPDIR") or ""`; empty: `MKTEMP_FALLBACK`; else `ctx.tmpdir` (None when relative); cut a trailing `/` (keep `/`); None unless `os.path.isdir` and no `*?[` in it.
- `_mktemp_value(val, st, ctx)`: None when `ctx.tmpset` or `"TMPDIR" in st.vars` or the root is None; strip one pair of surrounding double quotes; match the whole of `$( ... )` or `` ` ... ` ``; `shlex.split` the inner text (ValueError: None); `w[0] == "mktemp"`; the rest are the ruled flags only (no operand); return `root + "/?"`. Remember each returned value in `ctx.fresh` (a set).
- `ctx.tmpset`: False in the context's `__init__`; `_walk_text` sets it True when its text, after removing the read forms the Design ruling lists, still matches `\bTMPDIR\b`.
- Assignment branch (`if c.persist:` loop): when `d` and not `plus` and `_mktemp_value(val, st, ctx)` is not None, use that value instead of `_expand(val, ...)`; everything after it (`new`, `_assign`) is unchanged.
- `_expand`'s `sub`: the glob test uses the value with every `ctx.fresh` entry removed where it is followed by `/` or the end, so a fresh value is not added to `ctx.vglob`; a value that is still a glob after that keeps today's path.
- `_judge_path`: when `base` holds a `?` part and `p` is relative, judge `base + "/" + p` unnormalised, so the existing `".." in parts[k:]` rule applies; `_cd_to`: a target whose joined path has `..` after a `?` part gives None.
- The `?` path must reach `_check`'s recording: `echo X > "$t/w.sh"; bash "$t/w.sh"` is unknown or judged by X, never unjudged.
- The hook tests reuse `bash` and `proj` from `test_block_coordinator_edits` (as `test_guard_script_run_693.py` does); `monkeypatch.setenv("TMPDIR", ...)` reaches the hook through `os.environ`.
**Test code (verbatim):**
```python
"""#1217: a variable set from $(mktemp ...) names a fresh folder below the temp root."""
import sys

import pytest

from test_block_coordinator_edits import ROOT, bash, proj  # noqa: F401

sys.path.insert(0, str(ROOT / "skills" / "subagent-driven-development" / "scripts"))
import guard_judge  # noqa: E402
from guard_judge import judge  # noqa: E402


@pytest.fixture
def T(tmp_path_factory, monkeypatch):
    t = tmp_path_factory.mktemp("T").resolve()
    monkeypatch.setenv("TMPDIR", str(t) + "/")
    return t


@pytest.fixture
def P(tmp_path, T):
    p = (tmp_path / "p").resolve()
    (p / "src").mkdir(parents=True)
    (p / "src" / "x.py").write_text("x = 1\n")
    return str(p)


def run(cmd, P):
    return judge(cmd, P, P, "active")


INCIDENT = (
    "set -eu\n"
    "t=$(mktemp -d)\n"
    'mkdir -p "$t/.local/bin"\n'
    "cat > \"$t/.local/bin/uv\" <<'EOF'\n#!/bin/sh\necho stub\nEOF\n"
    'chmod +x "$t/.local/bin/uv"\n'
    'rm -rf "$t"\n'
)


def test_incident_shape_passes(P):
    assert run(INCIDENT, P) is None


@pytest.mark.parametrize("assign", [
    "t=$(mktemp -d)", 't="$(mktemp -d)"', "t=`mktemp -d`", "t=$(mktemp -d -t sl)",
    "t=$(mktemp -dt sl.run)", "t=$(mktemp -q -d)", "export t=$(mktemp -d)", "local t=$(mktemp -d)",
])
def test_dir_forms_pass(P, assign):
    assert run(assign + '; echo a > "$t/x.txt"; mkdir -p "$t/a/b" && echo b > "$t/a/b/y"', P) is None


@pytest.mark.parametrize("assign", ["f=$(mktemp)", "f=$(mktemp -t sl)", 'f="$(mktemp -q)"'])
def test_file_forms_pass(P, assign):
    assert run(assign + '; echo a > "$f"; echo b >> "$f"; rm -f "$f"', P) is None


@pytest.mark.parametrize("assign", [
    "t=$(mktemp -p /tmp -d)", "t=$(mktemp --tmpdir -d)", "t=$(mktemp -d /tmp/x.XXXXXX)",
    "t=$(mktemp src/x.XXXXXX)", "t=$(mktemp -t ../x)", 't=$(mktemp -t "a b")', "t=$(mktemp -u)",
    "t=$(TMPDIR=src mktemp -d)", "t=$(mktemp -d 2>/dev/null)", "t=$(mktemp -d || mktemp -d -t x)",
    "t=$(mktemp -d)/sub", "t=x; t+=$(mktemp -d)", "t=$(mktemp -d; true)",
])
def test_other_forms_stay_unknown(P, assign):
    assert run(assign + '; echo a > "$t/y.py"', P) is not None


@pytest.mark.parametrize("pre", [
    'export TMPDIR="$CLAUDE_PROJECT_DIR/src"; ', "TMPDIR=/elsewhere; ", "unset TMPDIR; ",
    "declare -x TMPDIR=src; ", ": ${TMPDIR:=src}; ",
])
def test_tmpdir_set_keeps_unknown(P, pre):
    assert run(pre + 't=$(mktemp -d); echo a > "$t/y.py"', P) is not None


def test_tmpdir_reads_keep_resolution(P):
    cmd = 'echo "${TMPDIR:-/tmp}" "$TMPDIR" "${TMPDIR}"; t=$(mktemp -d); echo a > "$t/y.txt"'
    assert run(cmd, P) is None


def test_tmpdir_unset_uses_fallback(P, T, monkeypatch):
    assert guard_judge.MKTEMP_FALLBACK == "/tmp"
    monkeypatch.delenv("TMPDIR")
    monkeypatch.setattr(guard_judge, "MKTEMP_FALLBACK", str(T))
    assert run('t=$(mktemp -d); echo a > "$t/x.txt"', P) is None


@pytest.mark.parametrize("value", ["rel/tmp", "/no/such/folder/T"])
def test_tmpdir_relative_or_missing_stays_unknown(P, monkeypatch, value):
    monkeypatch.setenv("TMPDIR", value)
    assert run('t=$(mktemp -d); echo a > "$t/x.txt"', P) is not None


def test_tmpdir_inside_project_blocks(P, monkeypatch):
    monkeypatch.setenv("TMPDIR", P + "/src/")
    assert run('t=$(mktemp -d); echo a > "$t/y.py"', P) is not None


def test_cd_into_fresh_folder_passes(P):
    assert run('t=$(mktemp -d); cd "$t"; echo a > x.txt; mkdir -p sub && echo b > sub/y', P) is None


@pytest.mark.parametrize("body", [
    'echo "echo y > src/x.py" > "$t/w.sh"; bash "$t/w.sh"',
    "cat > \"$t/w.sh\" <<'EOF'\necho y > src/x.py\nEOF\nbash \"$t/w.sh\"",
    'cp src/x.py "$t/w.sh"; sh "$t/w.sh"',
    'echo y > "$t/../x.py"',
    'cd "$t" && echo y > ../x.py',
    'cd "$t/.." && echo y > x.py',
    'echo y > src/x.py',
])
def test_escapes_and_scripts_below_still_judged(P, body):
    assert run("t=$(mktemp -d); " + body, P) is not None


def test_heredoc_script_below_judged_by_text(P):
    assert run("t=$(mktemp -d); cat > \"$t/w.sh\" <<'EOF'\necho hi\nEOF\nbash \"$t/w.sh\"", P) is None


def test_link_never_looser_than_a_literal_folder(P, T):
    body = 'ln -s "$CLAUDE_PROJECT_DIR/src" "$t/l"; echo y > "$t/l/x.py"'
    mk = run("t=$(mktemp -d); " + body, P)
    lit = run(f"t={T}/abc; mkdir -p $t; " + body, P)
    assert mk is not None or lit is None


def test_session_script_with_mktemp_passes(proj, T, tmp_path_factory):  # noqa: F811
    out = tmp_path_factory.mktemp("out")
    (out / "one").mkdir()
    (out / "one" / "test.sh").write_text(INCIDENT)
    r = bash(proj, f"for a in one; do bash {out}/$a/test.sh; done")
    assert r.returncode == 0, r.stderr


def test_session_script_tmpdir_prefix_blocks(proj, T, tmp_path_factory):  # noqa: F811
    out = tmp_path_factory.mktemp("out")
    (out / "s.sh").write_text('t=$(mktemp -d)\necho y > "$t/a.py"\n')
    r = bash(proj, f"TMPDIR={proj}/src bash {out}/s.sh")
    assert r.returncode == 2, r.stderr


def test_session_script_writing_project_still_blocks(proj, T, tmp_path_factory):  # noqa: F811
    out = tmp_path_factory.mktemp("out")
    (out / "s.sh").write_text(INCIDENT + "echo y > src/a.py\n")
    r = bash(proj, f"bash {out}/s.sh")
    assert r.returncode == 2, r.stderr
    assert r.stderr.splitlines()[-1] == "Blocked target: src/a.py"
```

## Review Focus

- Package guard (CLI hook, security): T1 security, state and protocol cases.
- **Probe entry:** none (the judge needs a project folder and a hook environment; the named tests cover the cases).

## Self-review

#1217's expected behaviour (`$(mktemp)`, `$(mktemp -d)`, `-t NAME`, writes below pass) and its keep-unknown list (TMPDIR set, `-p DIR`, a template) map to T1's tests. One task, two files, no edges.
