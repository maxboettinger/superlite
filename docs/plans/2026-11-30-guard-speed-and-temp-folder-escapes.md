# Superlite: guard judge stays linear on long loop scripts; no link or `..` back into the project from a temp folder (#1234, #1230)

**Goal:** `judge()` grows about linearly with the command's segments, so a 200 KB generated script with many loops is judged in about a second (#1234); a link into the project made outside it, a brace word below a variable and a dot glob that may be `..` no longer let a write reach the project (#1230).
**Architecture:** `guard_judge.py` only. #1234: the block feed map (`_block_stdin`) is built once per `_walk` and patched for the copies an unroll adds, never rebuilt; a group's closing redirect with no heredoc feeds nothing and walks nothing. #1230: `_targets` refuses a link whose source resolves into the project and whose destination lies outside it; brace words holding a variable expand like literal ones; a glob part that may match `..` makes the path unknown.
**Tech stack:** Python 3.10+ stdlib, pytest through `sl run_tests`.
**Spec:** this file, section Design; issues #1230, #1234.
**Detail:** tests
**Target-min:** 11
**Wave0:** none
**Worktree:** none
**Coverage:** off

Global constraints:
- Every new or changed code line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment the existing lines carry.
- Existing tests stay green; an existing test file changes only when the task Owns it. An existing guard test whose verdict your change flips: stop and report NEEDS_CONTEXT with the test, the command and both verdicts; never edit it. Run `sl` as an executable; verify with `sl run_tests --fast <own test files> --task Tn`. No version edits.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b370-guard-speed-and-temp-folder-escapes/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.
- Guard batch (#780): the coordinator's own session runs the installed guard; a measurement script that runs the new hook through `subprocess` runs in the worker, never in the coordinator's shell.

LAYERS: unit

## Design

Measured before (in-process `judge`, CPU seconds, this Mac): `for` loops 25/50 KB 0.46/1.51 s, 100 KB 19 s then the step or time budget's unknown; `{ for ...; done; } > log` groups 25/50 KB 2.3/16.4 s; `while read ...; done <<EOF` loops 200 KB 0.5 s (linear). cProfile: `_block_stdin` holds about 90% of the time: `_walk` rebuilds it after every `_unroll` (`bstdin = _block_stdin(segs)`), and each wordless group-closing segment walks every earlier segment (`for x in segs[:e]`), heredoc or not.

Ruling (main's, #1230): refuse a symlink into the project made in a temp folder in the same call.
Ruling: [scope] the refusal covers every link destination outside the project, not only temp folders: the guard has no temp notion for a literal path, and `ln -s "$CLAUDE_PROJECT_DIR/src" ~/l; echo y > ~/l/x.py` passes the same way today - cost if wrong: a coordinator that links project folders into an outside place is blocked.
Ruling: link destinations inside the project keep today's rules (B159: `ln -s ../src .build/s` alone passes in an ignored folder; a write below it in the same call blocks) - cost if wrong: the `.superlite/` hole below stays a follow-up.
Ruling: an unknown or `$`-holding link source with a destination outside the project is unknown (it blocks while the guard enforces) - cost if wrong: a false block on `ln -s "$x" /tmp/y`, written literally instead.
Ruling: a glob or brace part that may be `..` (literal `..`, or a part starting with `.` that `fnmatchcase("..", part)` matches: `.*`, `.?`, `.[.]`) at or after the first glob or brace part makes the target unknown, in or outside the project; except a dot glob that is the target's last part below a folder outside the project (its parent is outside too, so `rm -rf $t/.*` passes) - cost if wrong: a false block on a dot glob with more path below it.
Ruling: #1234 keeps every verdict: the per-segment feed keeps its texts and the `piped` flag; repeats of one text that a rebuild over reused body objects added may drop - cost if wrong: none for verdicts, a doc text is judged once instead of n times.
Ruling: a group closing with a heredoc or here-string (`{ ...; } <<EOF`) still feeds every earlier segment (the lexer drops `{` and `}`, so the group's start is unknown): many such groups stay O(segments x groups); a follow-up gives the lexer group bounds.
Ruling: Python-made links (`os.symlink` outside to inside) and a link into the project made under `.superlite/` and written through in the same call stay follow-ups (guard_tools, a different rule set).

```mermaid
flowchart LR
  C[command] --> W[_walk]
  W -->|once| B[block feed map]
  W -->|unroll| U[copies get their original's entry]
  W --> R[_run per segment]
  R --> TG[_targets]
  TG --> LK["link source into project, destination outside: refuse"]
  TG --> CF[_check_flagged: braces with a variable expand]
  CF --> GC["_glob_check: part that may be .. is unknown"]
```

## File structure

- `skills/subagent-driven-development/scripts/guard_judge.py`: `_block_stdin`, `_walk` (T1); `_link_hit`/`_targets` link refusal (T2); brace and glob judging in `_check_flagged`, `_glob_check`, `_judge_path` (T3).
- `tests/scripts/test_guard_block_stdin_312.py`: T1 appends.
- `tests/scripts/test_guard_temp_escape_1230.py`: new (T2).
- `tests/scripts/test_guard_temp_glob_1230.py`: new (T3).
- `docs/hooks.md`: one new bullet (T3).

```mermaid
flowchart LR
  T1[linear block feed]
  T2[refuse links into the project]
  T3[braces and dot globs below a folder]
  %% taskgraph
  T1 --> T2
  T2 --> T3
  T1 --> T3
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 linear block feed for long loop scrip :t1, 0, 1011s
  T2 refuse a link into the project made o :t2, 1011, 1011s
  T3 braces and dot globs below a folder c :t3, 2022, 1011s
```

critical path: T1 → T2 → T3 (50.6 min) · peak width 1 · predicted build 50.6 min · predicted total ≈ 77.1 min (target ✗ 11.0)

## Guard judge

**Probe entry:** none (an in-process judge; every case is a named test in its task)
Review Focus: library; security (no write reaches the project through a link, brace or dot glob), state (feed map after unroll), deep (nested loops and groups), numeric (CPU time).

### T1 linear block feed for long loop scripts · Complexity 4 (O-1) · Est. context 45k
**Owns:** tests/scripts/test_guard_block_stdin_312.py
**Also-touches:** skills/subagent-driven-development/scripts/guard_judge.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Review Focus:** state: an unrolled loop's copies (header and `done` copies are new objects, body segments are reused) still get the heredocs of every block around them, piped `cat <<EOF | while` included; numeric: each 200 KB shape under 5 s CPU
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- Build the map once per `_walk`. After `_unroll`, give each new header and `done` copy the entry of the segment it copies and keep every other entry; no rebuild. Read `_unroll` for which objects are new.
- A wordless group-closing segment whose `_docs_of` is empty adds nothing and walks nothing; one with docs keeps today's feed (Design ruling).
- No list copy per segment per block: append into one list per segment, or keep span tuples and look them up.
- After the change, profile the four shapes at 200 KB (`cProfile`); fix any other guard_judge.py site that keeps one over the bound (candidates: the per-segment whole-text `re.search` in `_walk_text` near the function-name check and the heredoc delimiter check).
- A shape whose walk ends on the step budget (`v.word == "step or time budget"`) after the fix: lengthen `PAD` so the shape stays 200 KB with fewer segments; never raise MAX_STEPS.
- Keep `_block_stdin`'s name and return shape if that is simplest; the tests do not call it.
**Test code (verbatim):** append to the file (it has `P`, `run`, `UNK`):
```python
import time  # noqa: E402

PAD = "x" * 60


def _long(kind, size=200_000):
    out, n, i = [], 0, 0
    while n < size:
        if kind == "for":
            s = f'for v in a b; do echo "{PAD}" > docs/f{i}_$v.md; done\n'
        elif kind == "while":
            s = f'while read l; do echo "$l {PAD}" >> docs/w{i}.md; done <<EOF\nline {i}\nEOF\n'
        elif kind == "group":
            s = f'{{ for v in a; do echo "{PAD}" > docs/g{i}.md; done; }} > .superlite/g{i}.log\n'
        else:
            s = f'if true; then for v in a b; do echo "{PAD}" > docs/n{i}_$v.md; done; fi\n'
        out.append(s)
        n += len(s)
        i += 1
    return "".join(out)


@pytest.mark.parametrize("kind", ["for", "while", "group", "nested"])
def test_long_loop_script_is_judged_fast(P, kind):  # #1234
    cmd = _long(kind) + "rm src/x.py"
    t = time.process_time()
    v = run(cmd, P)
    took = time.process_time() - t
    assert v is not None and v.rel == "src/x.py", v
    assert took < 5, f"{kind}: {took:.1f} s CPU"


@pytest.mark.parametrize("cmd", [
    "for v in a b; do sh; done <<EOF\nrm src/x.py\nEOF",
    "while true; do for v in a b; do sh; done; done <<EOF\nrm src/x.py\nEOF",
    "for v in a b; do for w in c d; do sh; done; done <<EOF\nrm src/x.py\nEOF",
    "cat <<EOF | while read l; do for v in a b; do sh; done; done\nrm src/x.py\nEOF",
    "for v in a b; do :; done; { for w in c; do sh; done; } <<EOF\nrm src/x.py\nEOF",
    "{ for v in a b; do sh; done; } <<EOF\nrm src/x.py\nEOF",
    "for v in a b; do :; done\nfor w in c d; do sh; done <<EOF\nrm src/x.py\nEOF",
])
def test_heredoc_reaches_unrolled_body(P, cmd):  # #1234: the feed survives the unroll
    v = run(cmd, P)
    assert v is not None and v.rel == "src/x.py", v


def test_group_log_redirect_feeds_nothing(P):  # #1234
    assert run("{ for v in a b; do echo hi > docs/$v.md; done; } > .superlite/g.log", P) is None
```

### T2 refuse a link into the project made outside it · Complexity 4 (O-1) · Est. context 45k
**Owns:** tests/scripts/test_guard_temp_escape_1230.py
**Also-touches:** skills/subagent-driven-development/scripts/guard_judge.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Review Focus:** security: every link maker `guard_files.link_sources` reads (`ln`, `ln -s`, `-sf`, `-t DIR`, several sources into a folder, `link`, `cp -s`/`-l`/`-rs`/`--symbolic-link`) with a project source and an outside destination is refused; a relative symlink source is read from the link's folder only (never from the shell's directory, so `ln -s a /tmp/b` stays outside)
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- Place: the `link_sources` loop in `_targets`, next to `_link_hit`. For each source and each destination `guard_files.targets` gives: when the destination's real path lies outside the project (`_rel(...) is None`; a `?` destination below an outside prefix counts as outside), resolve the source: absolute or `~`/`$` sources through `_expand`; a relative symlink source from the link's folder (`dest/..` for a link name, `dest/` for a folder target: keep `_link_hit`'s two candidates), a relative hard-link source from the shell's directories (`c.inn`). A source whose `_real(_clean(...))` lies in the project (the root too) gives `Verdict(rel or ".", abs, kind)` with kind `"protected"` when `_judge_path` calls the source protected, else `ctx.kind`.
- Unknown source (`?`, `$`, backtick after `_expand`) with an outside destination: `_unknown(ctx, src)`. A glob or brace source: judge the part before the first glob or brace like the `?` branch of `_judge_path` (in the project: refuse; holds the project: unknown; else pass).
- `ctx.enforce` False: refuse only a protected source or one whose folder holds the run folder (`_link_hit`'s `orchestrator.json` candidate already covers that; keep it).
- In-project destinations: unchanged (B159 tests in `test_guard_false_blocks_554.py` stay green).
**Test code (verbatim):**
```python
"""#1230: a link into the project made outside it is refused (main's ruling)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

from guard_judge import judge  # noqa: E402


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", "docs/plans", ".superlite/scratch"):
        (p / d).mkdir(parents=True)
    (p / "src" / "a.py").write_text("x = 1\n")
    return str(p)


@pytest.fixture
def T(tmp_path):
    t = (tmp_path / "t").resolve()
    t.mkdir()
    return str(t)


def run(cmd, P):
    return judge(cmd, P, P, "active")


@pytest.mark.parametrize("cmd, rel", [
    ('ln -s "$CLAUDE_PROJECT_DIR/src" "{T}/l"; echo y > "{T}/l/x.py"', "src"),
    ('t={T}; ln -s "$CLAUDE_PROJECT_DIR/src" "$t/l"; echo y > "$t/l/x.py"', "src"),
    ('ln -s "{P}/src" "{T}/l"', "src"),
    ('ln -sf "{P}/docs" "{T}/d"', "docs"),
    ('ln -s "{P}" "{T}/whole"', "."),
    ("cd {T} && ln -s ../p/src l && echo y > l/x.py", "src"),
    ('ln -s "{P}/src" ~/b370-l; echo y > ~/b370-l/x.py', "src"),
    ('ln -s "{P}/src" "{P}/docs" "{T}/"', "src"),
    ('cp -rs "{P}/src" "{T}/c"', "src"),
])
def test_link_into_project_made_outside_is_refused(P, T, cmd, rel):
    v = run(cmd.format(P=P, T=T), P)
    assert v is not None and v.rel == rel, v


def test_link_from_a_mktemp_folder_is_refused(P):
    v = run('t=$(mktemp -d); ln -s "$CLAUDE_PROJECT_DIR/src" "$t/l"', P)
    assert v is not None, v


@pytest.mark.parametrize("cmd", ['ln -s "$x" "{T}/l"', 'ln -s "$(cat f)" "{T}/l"'])
def test_unknown_link_source_outside_is_unknown(P, T, cmd):
    v = run(cmd.format(P=P, T=T), P)
    assert v is not None and v.rel == "?", v


@pytest.mark.parametrize("cmd", [
    'ln -s /usr/bin "{T}/l"',
    'ln -s "{T}/a" "{T}/b"; echo y > "{T}/b/x.py"',
    'ln -s a "{T}/b"',
    "cd {T} && ln -s x y && echo hi > y",
])
def test_link_outside_to_outside_passes(P, T, cmd):
    assert run(cmd.format(P=P, T=T), P) is None
```

### T3 braces and dot globs below a folder cannot climb into the project · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/guard_judge.py, tests/scripts/test_guard_temp_glob_1230.py, docs/hooks.md
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Review Focus:** security: `$t/{..,a}`, `"$t"/{..,a}`, `${t}/{a,..}` expand like a literal brace word; a dot glob that may be `..` anywhere after the first glob part is unknown, inside the project too; the last-part exception below an outside folder only
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- Today `touch {T}/x/{..,a}/{..,a}/p/src/n.py` blocks as `src/n.py` but `t={T}/x; touch $t/{..,a}/...` passes: find where the brace flag of a word holding a variable is lost (`_flags`/`_flag_of` against the expanded word, or the lexer's flag) and expand such words with `_braces` before or after `_expand`, judging each alternative with `_check` as `_check_flagged` does.
- Dot globs: `_glob_check` replaces only the first glob part with `?`, and `_judge_path`'s `?` branch applies `_may_climb` only to a prefix in `ctx.fresh` (B366's mktemp values). Apply the climb test to the replaced part and the rest for every glob target (Design ruling, with its last-part exception), keeping B366's mktemp behaviour.
- docs/hooks.md: append one bullet after the last `block-coordinator-edits` bullet: `- block-coordinator-edits, links and climbs out of a folder (#1230): ...` naming T2's link refusal (sources, destinations outside, unknown sources, in-project destinations unchanged) and this task's brace and dot-glob rules with the exception.
**Test code (verbatim):**
```python
"""#1230: a brace word below a variable and a dot glob that may be `..` cannot climb into the project."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

from guard_judge import judge  # noqa: E402


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", "docs/plans", ".superlite"):
        (p / d).mkdir(parents=True)
    (p / "src" / "a.py").write_text("x = 1\n")
    return str(p)


@pytest.fixture
def T(tmp_path):
    t = (tmp_path / "t").resolve()
    (t / "x").mkdir(parents=True)
    return str(t)


def run(cmd, P):
    return judge(cmd, P, P, "active")


@pytest.mark.parametrize("cmd", [
    "t={T}/x; touch $t/{{..,a}}/{{..,a}}/p/src/n.py",
    't={T}/x; touch "$t"/{{..,a}}/{{..,a}}/p/src/n.py',
    "t={T}/x; touch ${{t}}/{{a,..}}/{{a,..}}/p/src/n.py",
])
def test_brace_word_below_a_variable_climbs(P, T, cmd):
    v = run(cmd.format(T=T), P)
    assert v is not None and v.rel == "src/n.py", v


@pytest.mark.parametrize("cmd", [
    "t={T}/x; touch $t/.*/.*/p/src/n.py",
    "t={T}/x; touch $t/.?/.?/p/src/n.py",
    "touch {T}/x/.*/.*/p/src/n.py",
    "t={T}/x; touch $t/{{..,a}}/.*/p/src/n.py",
    "t={T}/x; echo y > $t/.[.]/.*/p/src/a.py",
    "echo y > docs/.*/x.md",
])
def test_dot_glob_that_may_climb_blocks(P, T, cmd):
    assert run(cmd.format(T=T), P) is not None


@pytest.mark.parametrize("cmd", [
    "t={T}/x; touch $t/{{a,b}}.txt",
    "t={T}/x; rm -rf $t/.cache",
    "t={T}/x; rm -rf $t/.*",
    "rm -rf {T}/x/.*",
    "t={T}/x; touch $t/*/a.txt",
    "t={T}/x; touch $t/.c*/a.txt",
    "t={T}/x; touch $t/{{a,b}}/.cache/n.py",
    "echo y > docs/plans/.*.md",
])
def test_harmless_folder_forms_still_pass(P, T, cmd):
    assert run(cmd.format(T=T), P) is None
```

## Review Focus

- Guard judge (library): security (links, braces, dot globs reaching the project), state (feed map after unroll), deep (nested loops, groups), numeric (CPU bound). Cases are the named tests in T1 to T3.

## Self-review

All three tasks edit guard_judge.py, so they run one after another (T3 owns it, T1 and T2 also touch it). No Consumes or Produces: nothing crosses tasks but the file.
