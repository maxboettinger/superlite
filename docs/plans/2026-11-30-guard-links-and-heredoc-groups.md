# Superlite: links made in a call are judged at their source; a group's heredoc and pipes reach only its own commands (#1242, #1249)

**Goal:** no write reaches the project through a link the same Bash call makes (a source holding the project, a link made by interpreter code, a link inside the project) (#1242); a `{ ...; } <<EOF` group feeds only its own commands, so long scripts stay linear, and pipes into and out of a group reach the commands they feed (#1249).
**Architecture:** `guard_lex.py` records each brace group's first segment on a wordless closing segment (`Segment.group`); `guard_judge._block_stdin` feeds a group's heredoc and pipe only to that span. `guard_tools.links()` reports each link interpreter code makes; `guard_judge` puts those links through `ln`'s gates, returns unknown for a link source that holds the project, and keeps a per-call alias map (link destination to source) that judges every later write below a link at its source too.
**Tech stack:** Python 3.10+ stdlib, pytest through `sl run_tests`.
**Spec:** this file, section Design; issues #1242, #1249.
**Detail:** tests
**Target-min:** 11
**Wave0:** none
**Worktree:** none
**Coverage:** off

Global constraints:
- Every new or changed code line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment the existing lines carry.
- Existing tests stay green; an existing test file changes only when the task Owns it. An existing guard test whose verdict your change flips: stop and report NEEDS_CONTEXT with the test, the command and both verdicts; never edit it. Run `sl` as an executable; verify with `sl run_tests --fast <own test files> --task Tn`, then once more with the guard test files named in your task's Notes. No version edits.
- Do not touch: skills/subagent-driven-development/scripts/fleet_roles.py (another batch owns it; it reads guard_lex output, so its tests must stay green).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b378-guard-links-and-heredoc-groups/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.
- Guard batch (#780): the coordinator's own session runs the installed guard; a measurement script that runs the new hook through `subprocess` runs in the worker, never in the coordinator's shell.

LAYERS: unit

## Design

Measured before (in-process `judge`, this Mac, 1.5.397): `ln -s "$CLAUDE_PROJECT_DIR/.." /tmp/l; echo y > /tmp/l/p/src/a.py`, `python3 -c "import os; os.symlink('$P/src', '/tmp/zz')"; echo y > /tmp/zz/a.py` and `ln -s "$P/src" .superlite/scratch/l; echo y > .superlite/scratch/l/a.py` all pass. `{ echo "rm src/a.py"; } | sh`, `echo "rm src/a.py" | { read x; sh; }` and `cat <<E | { :; sh; }` pass too: guard_lex drops `}` with the `|` after it, and a pipe into a group reaches only its first command. `sh; { :; } <<E` blocks (the group's heredoc feeds every earlier segment).

Ruling: #1242 item 1: a literal link source whose real path holds the project (`/`, `~`, `$P/..`) with a destination outside the project is unknown, as the glob branch of `_link_escape` already does (the issue's suggested fix).
Ruling: #1242 item 2: a link interpreter code makes (Python, Node, Ruby, Perl, PHP calls, and `ln`/`link`/`cp -s`/`-l` in shell text or subprocess lists inside the code) goes through the same gates as `ln`: `_link_hit` always, the #1230 outside-destination refusal while the guard enforces. A link guard_tools flags but cannot read as a call (an import alias such as `from os import symlink as s`) is reported as `("?", "?", True)` and judged an unknown target; `shutil.copytree(..., symlinks=True)` and `rsync --link-dest` report no link (they copy links that exist or hard-link files of a folder) and keep today's handling.
Ruling: #1242 item 3: every link the call makes (`ln`, `link`, `cp -s`/`-l`/`-rs`, interpreter code; symbolic and hard) is an alias of its source for the rest of the call: a later write at or below its destination is judged as written and again at source + rest, and the first refusal wins; an unknown source makes such a write unknown; chains are followed up to 8 hops, then unknown. The link-making command's own destination is judged as written (so `ln -s "$P/src" .superlite/scratch/l` alone, `ln -sfn` over it and `rm` of exactly the link keep passing).
Ruling: a destination that may be a folder or a link name (it does not exist and is not written with a trailing `/`, `-t` or several sources) gives both readings: the destination itself and destination/<source name>.
Ruling: [scope] adjacent fix: a pipe out of a group (`{ ...; } | sh`) and a pipe into one (`x | { read x; sh; }`) reach the commands they feed; both pass today, and the group bounds of #1249 fix them in guard_lex and guard_judge only.
Ruling: #1249: a group's wordless closing segment carries `group`, the index of the group's first segment in the same list; it exists when the `}` carries a redirect, heredoc or here-string (as today), when `|` or `|&` follows the `}`, or when the group is piped into. Braces that do not balance in a list set `group` to 0 on its closing segments (today's feed); a wordless heredoc segment that closes no group keeps `group` -1 and today's feed.
Ruling: guard_types.py (`Segment.group`) and docs/hooks.md (one bullet) are edited outside the brief's list; no open batch lists them.

```mermaid
flowchart LR
  LX[guard_lex.split] -->|"Segment.group on a group's closer"| BS[_block_stdin]
  BS --> W[_walk]
  W --> TG[_targets]
  GT["guard_tools.targets + links()"] --> TG
  TG --> LE["_link_hit / _link_escape: source holding the project is unknown"]
  TG --> AL["st.shared aliases: destination -> source"]
  AL --> JP["_judge_path: a write below a link is judged at its source too"]
```

## File structure

- `skills/subagent-driven-development/scripts/guard_types.py`: `Segment.group` (T1).
- `skills/subagent-driven-development/scripts/guard_lex.py`: group stack, closing segments (T1).
- `skills/subagent-driven-development/scripts/guard_judge.py`: `_block_stdin` group spans and pipes (T1); `_link_escape`, code links through `_tool_targets` and `_targets` (T3); alias map in `_targets` and `_judge_path` (T4).
- `skills/subagent-driven-development/scripts/guard_tools.py`: `links()` (T2).
- `tests/scripts/test_guard_group_bounds_1249.py`: new (T1).
- `tests/scripts/test_guard_tools_links_1242.py`: new (T2).
- `tests/scripts/test_guard_code_links_1242.py`: new (T3).
- `tests/scripts/test_guard_link_alias_1242.py`: new (T4).
- `docs/hooks.md`: one bullet (T4).

```mermaid
flowchart LR
  T1[group bounds]
  T2[code links reported]
  T3[code links and parent sources gated]
  T4[same-call link aliases]
  %% taskgraph
  T1 --> T3
  T2 --> T3
  T3 --> T4
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 group bounds a group's heredoc and pi :t1, 0, 612s
  T3 code links and parent sources pass ln :t3, 612, 562s
  T4 a write below a link made in the same :t4, 1174, 576s
  section lane 2
  T2 code links reported with source and d :t2, 0, 565s
```

critical path: T1 → T3 → T4 (29.2 min) · peak width 2 · predicted build 29.2 min · predicted total ≈ 45.7 min (target ✗ 11.0)

## Guard

**Probe entry:** none (an in-process judge; every case is a named test in its task)
Review Focus: library; security (no write reaches the project through a link, a group heredoc or a group pipe), state (alias map and feed map across unroll and loop re-walks), deep (nested groups, link chains), numeric (CPU time on 200 KB scripts).

### T1 group bounds: a group's heredoc and pipes reach only its own commands · Complexity 5 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/guard_lex.py, skills/subagent-driven-development/scripts/guard_types.py, tests/scripts/test_guard_group_bounds_1249.py
**Also-touches:** skills/subagent-driven-development/scripts/guard_judge.py
**Components:** 2
**LOC owned:** 150
**Tests:** fast
**Model:** sonnet
**Review Focus:** security: `{ ...; } | sh`, `x | { read x; sh; }`, `cat <<E | { :; sh; }` and nested groups never pass; state: an unrolled loop inside or around a group keeps its feed; numeric: 200 KB of heredoc groups under 5 s CPU
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- guard_types.py: `group: int = field(default=-1, compare=False)` on Segment, with a comment.
- guard_lex `_parse`: a stack of open groups, pushed where the `{` word is dropped (index `len(segs)` after any `finish` the `{` triggers, plus whether the group is piped into: the last finished segment's sep is `|` and `cur` is empty). At a dropped `}`: pop, and keep a pending close on `cur`. The pending close becomes a wordless closing segment with `group=start` when the `}` carries a redirect, heredoc or here-string (today's closing segment), when the next separator is `|` (also `|&`, which `finish` writes as `|`), or when the group was piped into (finish it at the next separator or at the end); otherwise drop it, so other groups lex exactly as today (`test_guard_lex.py` pins them). A `}` with no open group, or a `{` still open at the end of the list: every closing segment of that list gets `group=0`.
- guard_judge `_block_stdin`: a closing segment with `group >= 0` feeds `segs[group:e]` instead of `segs[:e]`; `group == -1` keeps `segs[:e]`. A group whose closing segment exists and whose segment before `group` has sep `|`: every segment in `[group, closer)` gets the pipe as a block piped into does (the `piped` flag and the doc of a `cat <<EOF |` before it).
- A closing segment with sep `|` pipes into the next command with no doc, so `{ cat <<EOF; } | sh` is a piped program (unknown).
- `_walk` must take a wordless closing segment with no redirect and no heredoc as a no-op; check every consumer of `split` (guard_judge.py, guard_tools.py, fleet_roles.py; read only) for `words[0]` on such a segment.
- A shape whose walk ends on the step budget (`v.word == "step or time budget"`) after the fix: lengthen `PAD`; never raise MAX_STEPS.
- Also run: tests/scripts/test_guard_lex.py tests/scripts/test_guard_block_stdin_312.py tests/scripts/test_lead_guard_heredoc_276.py tests/scripts/test_research_bash_check_987.py tests/scripts/test_guard_judge.py
**Test code (verbatim):**
```python
"""#1249: a brace group's heredoc feeds only its own commands; pipes into and out of a group reach the commands they feed."""
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

from guard_judge import judge  # noqa: E402
from guard_lex import split  # noqa: E402


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", "docs", ".superlite"):
        (p / d).mkdir(parents=True)
    (p / "src" / "x.py").write_text("x = 1\n")
    return str(p)


def run(cmd, P):
    return judge(cmd, P, P, "active")


PAD = "x" * 60


def _groups(kind, size=200_000):
    out, n, i = [], 0, 0
    while n < size:
        if kind == "heredoc":
            s = f'{{ echo "{PAD}" > docs/g{i}.md; cat; }} <<EOF\nline {i}\nEOF\n'
        elif kind == "herestring":
            s = f'{{ echo "{PAD}" > docs/h{i}.md; cat; }} <<< "line {i}"\n'
        else:
            s = f'{{ for v in a; do echo "{PAD}" > docs/l{i}.md; done; }} <<EOF\nline {i}\nEOF\n'
        out.append(s)
        n += len(s)
        i += 1
    return "".join(out)


@pytest.mark.parametrize("kind", ["heredoc", "herestring", "loop"])
def test_many_heredoc_groups_judge_fast(P, kind):
    cmd = _groups(kind) + "rm src/x.py"
    t = time.process_time()
    v = run(cmd, P)
    took = time.process_time() - t
    assert v is not None and v.rel == "src/x.py", v
    assert took < 5, f"{kind}: {took:.1f} s CPU"


@pytest.mark.parametrize("cmd", [
    "sh; { :; } <<EOF\nrm src/x.py\nEOF",
    "{ sh; }; { :; } <<EOF\nrm src/x.py\nEOF",
    "sh\n{ cat; } <<EOF\nrm src/x.py\nEOF",
    "{ sh; } && { :; } <<< 'rm src/x.py'",
])
def test_group_heredoc_does_not_feed_earlier_commands(P, cmd):
    assert run(cmd, P) is None


@pytest.mark.parametrize("cmd", [
    "{ sh; echo; } <<EOF\nrm src/x.py\nEOF",
    ":; { :; sh; } <<EOF\nrm src/x.py\nEOF",
    "{ :; { sh; }; } <<EOF\nrm src/x.py\nEOF",
    "{ { :; }; sh; } <<EOF\nrm src/x.py\nEOF",
    "if true; then { sh; } <<EOF\nrm src/x.py\nEOF\nfi",
    "for v in a b; do { sh; } <<EOF\nrm src/x.py\nEOF\ndone",
    "{ sh; } <<< 'rm src/x.py'",
    "while true; do :; done; { :; sh; } <<EOF\nrm src/x.py\nEOF",
    "sh; } <<EOF\nrm src/x.py\nEOF",
])
def test_group_heredoc_feeds_its_own_commands(P, cmd):
    v = run(cmd, P)
    assert v is not None and v.rel == "src/x.py", v


@pytest.mark.parametrize("cmd", [
    '{ echo "rm src/x.py"; } | sh',
    '{ :; } | { echo "rm src/x.py"; } | sh',
    "{ cat <<'EOF'; } | sh\nrm src/x.py\nEOF",
    '{ echo "rm src/x.py"; echo ls; } |& bash',
    'echo "rm src/x.py" | { read x; sh; }',
    'echo "rm src/x.py" | { :; { sh; }; }',
])
def test_pipe_into_or_out_of_a_group_reaches_the_shell(P, cmd):
    assert run(cmd, P) is not None


def test_cat_heredoc_piped_into_a_group_is_judged(P):
    v = run("cat <<EOF | { :; sh; }\nrm src/x.py\nEOF", P)
    assert v is not None and v.rel == "src/x.py", v


@pytest.mark.parametrize("cmd", [
    "{ echo a; echo b; } | sort",
    "{ echo hi; } | tee docs/a.md",
    'echo hi | { read x; echo "$x" > docs/a.md; }',
    "{ for v in a b; do echo hi > docs/$v.md; done; } > .superlite/g.log",
    "{ echo a; } 2>&1 | grep a",
])
def test_harmless_group_pipes_pass(P, cmd):
    assert run(cmd, P) is None


def test_lexer_marks_group_bounds():
    segs = split("a; { b; c; } <<EOF\nx\nEOF\nd")
    assert [s.words for s in segs] == [["a"], ["b"], ["c"], [], ["d"]]
    assert [s.group for s in segs] == [-1, -1, -1, 1, -1]
    segs = split("{ a; } | b")
    assert [s.words for s in segs] == [["a"], [], ["b"]]
    assert segs[1].group == 0 and segs[1].sep == "|"
    segs = split("x | { a; b; }")
    assert [s.words for s in segs] == [["x"], ["a"], ["b"], []]
    assert segs[3].group == 1
    assert [s.words for s in split("{ a; }; b")] == [["a"], ["b"]]
    assert [s.words for s in split("function f { rm x; }; f")] == [["function", "f"], ["rm", "x"], ["f"]]
    segs = split("{ { a; } <<E\nE\n}")
    assert [(s.words, s.group) for s in segs] == [(["a"], -1), ([], 0)]
    assert split("b; } <<E\nE")[1].group == 0
```

### T2 code links reported with source and destination · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/guard_tools.py, tests/scripts/test_guard_tools_links_1242.py
**Components:** 1
**LOC owned:** 120
**Tests:** fast
**Model:** sonnet
**Produces:** guard_tools.links() -> list[tuple[str, str, bool]]
  e.g. after targets(["python3", "-c", "import os; os.symlink('/p/src', '/t/l')"]): links() -> [("/p/src", "/t/l", True)]
  e.g. after targets(["python3", "-c", "from pathlib import Path; Path('/p/a.py').link_to('/t/h')"]): links() -> [("/p/a.py", "/t/h", False)]
  e.g. after targets(["python3", "-c", "from os import symlink as s; s('/p/src', '/t/l')"]): links() -> [("?", "?", True)]
**Review Focus:** security: every call `makes_link()` flags yields a triple or `("?", "?", True)`, except `shutil.copytree(..., symlinks=True)` and `rsync --link-dest`; argument order per language (Path.symlink_to/hardlink_to: the receiver is the link); a relative symbolic source stays as written under `cwd=`
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- `links()` returns the triples (source, destination, symbolic) of the last `targets()` call, in call order; module state like `_LINK`, cleared in `targets()`. `targets()` return values do not change, except that fs-extra `ensureSymlink`/`ensureLink`/`createSymlink`/`createLink` (and their `Sync` forms) now also return their destination as a target.
- Fill it where the link patterns are read (`_LINKS` near line 1910, the Python, Node, Ruby, Perl and PHP call readers, `_py_method` for Path methods) and for `ln`, `link` and `cp` in shell text and subprocess lists (`_argv`, near line 1700): one triple per `guard_files.link_sources` source and per `guard_files.targets` destination; symbolic when an option is `--symbolic`, `--symbolic-link` or a short cluster holding `s`.
- A non-literal argument is `?` (a composed one keeps its literal prefix as `prefix/?`, as targets do). A literal `cwd=` joins a relative destination and a relative hard-link source, never a relative symbolic source (it is read from the link's folder); an unknown `cwd=` or a `cd` in the shell text makes relative paths `?`, as for targets.
- After reading: `makes_link()` True and no triple, unless the text's link is `shutil.copytree(..., symlinks=True)` or `rsync --link-dest`: append `("?", "?", True)`.
- Also run: tests/scripts/test_guard_link_code_883.py tests/scripts/test_guard_tools.py tests/scripts/test_guard_subprocess_705.py
**Test code (verbatim):**
```python
"""#1242: guard_tools reports each link interpreter code makes as (source, destination, symbolic)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

import guard_tools  # noqa: E402


def made(words):
    guard_tools.targets(words)
    return guard_tools.links()


@pytest.mark.parametrize("words, want", [
    (["python3", "-c", "import os; os.symlink('/p/src', '/t/l')"], [("/p/src", "/t/l", True)]),
    (["python3", "-c", "import os; os.link('/p/a.py', '/t/h')"], [("/p/a.py", "/t/h", False)]),
    (["python3", "-c", "from os import symlink; symlink('/p/src', '/t/l')"], [("/p/src", "/t/l", True)]),
    (["python3", "-c", "from pathlib import Path; Path('/t/l').symlink_to('/p/src')"], [("/p/src", "/t/l", True)]),
    (["python3", "-c", "from pathlib import Path; Path('/t/h').hardlink_to('/p/a.py')"], [("/p/a.py", "/t/h", False)]),
    (["python3", "-c", "from pathlib import Path; Path('/p/a.py').link_to('/t/h')"], [("/p/a.py", "/t/h", False)]),
    (["python3", "-c", "import os; os.system('ln -s /p/src /t/l')"], [("/p/src", "/t/l", True)]),
    (["python3", "-c", "import subprocess; subprocess.run(['ln', '/p/a.py', '/t/h'])"], [("/p/a.py", "/t/h", False)]),
    (["python3", "-c", "import subprocess; subprocess.run(['cp', '-rs', '/p/src', '/t/c'])"], [("/p/src", "/t/c", True)]),
    (["node", "-e", "require('fs').symlinkSync('/p/src', '/t/l')"], [("/p/src", "/t/l", True)]),
    (["node", "-e", "require('fs').linkSync('/p/a.py', '/t/h')"], [("/p/a.py", "/t/h", False)]),
    (["node", "-e", "const fs = require('fs-extra'); fs.ensureSymlinkSync('/p/src', '/t/l')"], [("/p/src", "/t/l", True)]),
    (["perl", "-e", "symlink('/p/src', '/t/l')"], [("/p/src", "/t/l", True)]),
    (["perl", "-e", "link '/p/a.py', '/t/h'"], [("/p/a.py", "/t/h", False)]),
    (["ruby", "-e", "File.symlink('/p/src', '/t/l')"], [("/p/src", "/t/l", True)]),
    (["ruby", "-e", "require 'fileutils'; FileUtils.ln_s('/p/src', '/t/l')"], [("/p/src", "/t/l", True)]),
    (["php", "-r", "symlink('/p/src', '/t/l');"], [("/p/src", "/t/l", True)]),
])
def test_code_link_is_reported(words, want):
    assert made(words) == want


@pytest.mark.parametrize("words, want", [
    (["python3", "-c", "import os; os.symlink(input(), '/t/l')"], [("?", "/t/l", True)]),
    (["python3", "-c", "import os; os.symlink('src', 'l')"], [("src", "l", True)]),
    (["python3", "-c", "import subprocess; subprocess.run(['ln', '-s', 'src', 'l'], cwd='/t')"], [("src", "/t/l", True)]),
    (["python3", "-c", "import subprocess; subprocess.run(['ln', 'a.py', 'h'], cwd='/t')"], [("/t/a.py", "/t/h", False)]),
    (["python3", "-c", "from os import symlink as s; s('/p/src', '/t/l')"], [("?", "?", True)]),
    (["python3", "-c", "import os; os.symlink('/p/a', '/t/a'); os.symlink('/p/b', '/t/b')"],
     [("/p/a", "/t/a", True), ("/p/b", "/t/b", True)]),
])
def test_unknown_relative_and_unreadable_links(words, want):
    assert made(words) == want


@pytest.mark.parametrize("words", [
    ["python3", "-c", "import shutil; shutil.copytree('/a', '/b', symlinks=True)"],
    ["python3", "-c", "import subprocess; subprocess.run(['rsync', '-a', '--link-dest=../a', 'x/', 'y/'])"],
    ["python3", "-c", "import os; os.readlink('/t/l'); os.unlink('/t/l')"],
    ["python3", "-c", "open('/t/x', 'w')"],
])
def test_no_link_reported(words):
    assert made(words) == []


def test_each_call_clears_the_links():
    made(["python3", "-c", "import os; os.symlink('/p/src', '/t/l')"])
    assert made(["ls"]) == []
```

### T3 code links and parent sources pass ln's gates · Complexity 4 (O-1) · Est. context 45k
**Owns:** tests/scripts/test_guard_code_links_1242.py
**Also-touches:** skills/subagent-driven-development/scripts/guard_judge.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Consumes:** guard_tools.links() -> list[tuple[str, str, bool]] (T2)
**Review Focus:** security: a literal source that holds the project (`/`, `~`, `$P/..`) with an outside destination is unknown; every link `guard_tools.links()` reports from inline code, a heredoc program, a script file (`_code_run`) and a subprocess list passes `_link_hit` and, while enforcing, the #1230 refusal; a `?` destination is unknown
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- `_link_escape`: in its `rel is None` branch, return `_unknown(ctx, src)` when the real path holds the project for a literal source too (today only `lit != pre`, a glob source, does).
- `_tool_targets` keeps `guard_tools.links()` of each call on ctx (cleared where `ctx.made_link` is reset in `_targets`); route every `guard_tools.targets` call of guard_judge through it or read `links()` after it (`_code_run` for script files, the git path).
- In `_targets` (after the guard_tools targets) and in `_code_run`: per triple `(src, dst, symbolic)`, `_link_hit(src, [dst], c.inn, st, ctx)`; while `ctx.enforce`, `outs = _outside_dests([dst], c.inn, st, ctx)` and `_link_escape(src, symbolic, outs, c.inn, st, ctx)`; a `?` destination is `_unknown` with the cause `a link the guard cannot read` in `ctx.toolwhy` when it is empty. Return the first verdict before the call's other targets are judged.
- Also run: tests/scripts/test_guard_temp_escape_1230.py tests/scripts/test_guard_link_code_883.py tests/scripts/test_guard_false_blocks_554.py tests/scripts/test_guard_judge.py
**Test code (verbatim):**
```python
"""#1242: a link source holding the project is unknown; links made by interpreter code pass the same gates as ln."""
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


@pytest.mark.parametrize("src", ['"$CLAUDE_PROJECT_DIR/.."', '"{P}/.."', "/", '"{P}/../.."', "~"])
def test_link_source_holding_the_project_is_unknown(P, T, src, monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    v = run(f'ln -s {src.format(P=P)} "{T}/l"', P)
    assert v is not None and v.rel == "?", v


def test_issue_parent_link_then_write_blocks(P, T):
    v = run(f'ln -s "$CLAUDE_PROJECT_DIR/.." "{T}/l"; echo y > "{T}/l/p/src/a.py"', P)
    assert v is not None, v


@pytest.mark.parametrize("cmd", [
    "python3 -c \"import os; os.symlink('{P}/src', '{T}/l')\"",
    "python3 -c \"import os; os.link('{P}/src/a.py', '{T}/h')\"",
    "python3 -c \"from pathlib import Path; Path('{T}/l').symlink_to('{P}/src')\"",
    "python3 -c \"import os; os.system('ln -s {P}/src {T}/l')\"",
    "python3 -c \"import subprocess; subprocess.run(['ln', '-s', '{P}/src', '{T}/l'])\"",
    "node -e \"require('fs').symlinkSync('{P}/src', '{T}/l')\"",
    "python3 - <<'EOF'\nimport os\nos.symlink('{P}/src', '{T}/l')\nEOF",
])
def test_code_link_into_project_made_outside_is_refused(P, T, cmd):
    v = run(cmd.format(P=P, T=T), P)
    assert v is not None and v.rel.startswith("src"), v


def test_issue_code_link_then_write_blocks(P, T):
    v = run(f"python3 -c \"import os; os.symlink('{P}/src', '{T}/l')\"; echo y > {T}/l/a.py", P)
    assert v is not None, v


@pytest.mark.parametrize("cmd", [
    "python3 -c \"import os; os.symlink(input(), '{T}/l')\"",
    "python3 -c \"from os import symlink as s; s('{P}/src', '{T}/l')\"",
])
def test_unreadable_code_link_is_unknown(P, T, cmd):
    v = run(cmd.format(P=P, T=T), P)
    assert v is not None and v.rel == "?", v


@pytest.mark.parametrize("cmd", [
    "python3 -c \"import os; os.symlink('{T}/a', '{T}/b')\"",
    "python3 -c \"import os; os.symlink('/usr/bin', '{T}/b')\"",
    "node -e \"require('fs').symlinkSync('{T}/a', '{T}/b')\"",
    "python3 -c \"import shutil; shutil.copytree('{T}/a', '{T}/b', symlinks=True)\"",
    "python3 -c \"import os; os.symlink('{P}/src', '.superlite/scratch/l')\"",
    'ln -s /usr/bin "{T}/l"',
    'ln -s "{T}/a" "{T}/b"',
])
def test_harmless_links_pass(P, T, cmd):
    assert run(cmd.format(P=P, T=T), P) is None
```

### T4 a write below a link made in the same call is judged at its source · Complexity 5 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/guard_judge.py, tests/scripts/test_guard_link_alias_1242.py, docs/hooks.md
**Components:** 1
**LOC owned:** 160
**Tests:** fast
**Model:** sonnet
**Review Focus:** security: a write at or below a link of this call (ln, link, cp -s/-l/-rs, code links of T3) is judged at its source too, also in a later loop round and from another shell directory; state: the alias map lives in `st.shared` (shared by forks), never reset mid-call; deep: chains of 8 rewrites, then unknown
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- Record in `st.shared["aliases"]`: case-folded cleaned absolute destination (and its real path) -> cleaned absolute source, or None for an unknown source (`?`, `$` or a backtick after `_expand`). Sources: every `guard_files.link_sources` source with every `guard_files.targets` destination in `_targets`, and every triple T3 keeps on ctx. Record before the command's own targets are judged.
- Source path: absolute, `~` or `$` forms through `_expand`; a relative symbolic source joined to the link's folder; a relative hard-link source joined to each shell directory in `c.inn`. Destination: per shell directory in `c.inn` (a None one skipped, as `_outside_dests` does). A destination ending in `/`, after `-t`, with several sources, or an existing folder: the link is destination/<source name>; one that does not exist with none of these: both readings (Design ruling).
- Apply in `_judge_path` before `_real(full)` and in its `?` branch: when `full` or its real path equals or lies below a recorded destination, judge again with that destination replaced by its source (recursive, at most 8 rewrites, then `_unknown`); a None source is `_unknown`. Return the first verdict, the written path first.
- Never alias the link-making command's own destinations (pass them down while its targets are judged), nor a remove (`rm`, `unlink`, `rmdir`) of exactly a destination.
- Loop re-walks: a while/until/select/function body that re-walks while variables change must also re-walk once more when its walk added an alias.
- docs/hooks.md: one bullet right after the #1230 bullet, starting `` - `block-coordinator-edits`, links made in the call and brace groups (#1242, #1249): `` naming each Design ruling in one sentence: a literal link source holding the project is unknown; code links pass ln's gates, an unreadable one is unknown; a write at or below a link of the call is judged at its source too (chains of 8, unknown source unknown, own destination and removes as written); a group's heredoc feeds only its own commands; pipes into and out of a group reach the commands they feed.
- Also run: tests/scripts/test_guard_temp_escape_1230.py tests/scripts/test_guard_false_blocks_554.py tests/scripts/test_guard_link_code_883.py tests/scripts/test_guard_copy_run_780.py tests/scripts/test_guard_repeat_redirect_1161.py tests/scripts/test_guard_code_links_1242.py
**Test code (verbatim):**
```python
"""#1242: a write at or below a link the same call made is judged at the link's source too."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

from guard_judge import judge  # noqa: E402

S = ".superlite/scratch"


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", "docs/plans", S):
        (p / d).mkdir(parents=True)
    (p / "src" / "a.py").write_text("x = 1\n")
    return str(p)


@pytest.fixture
def T(tmp_path):
    t = (tmp_path / "t").resolve()
    (t / "a").mkdir(parents=True)
    return str(t)


def run(cmd, P):
    return judge(cmd, P, P, "active")


@pytest.mark.parametrize("cmd", [
    'ln -s "{P}/src" {S}/l; echo y > {S}/l/a.py',
    'ln -s "$CLAUDE_PROJECT_DIR/src" {S}/l && echo y > "{P}/{S}/l/a.py"',
    'ln -sfn "{P}/src" {S}/l; cp /etc/hosts {S}/l/a.py',
    'mkdir -p {S}/d; ln -s "{P}/src" {S}/d; echo y > {S}/d/src/a.py',
    'ln -s "{P}/src" "{P}/docs" {S}/; echo y > {S}/src/a.py',
    'cp -rs "{P}/src" {S}/c; echo y > {S}/c/a.py',
    'ln -s "{P}/src" {S}/a; ln -s "{P}/{S}/a" {S}/b; echo y > {S}/b/a.py',
    'cd {S} && ln -s ../../src l && echo y > l/a.py',
    'ln "{P}/src/a.py" {S}/h; echo y > {S}/h',
    'for i in 1 2; do echo y > {S}/l/a.py; ln -s "{P}/src" {S}/l; done',
    'while true; do echo y > {S}/l/a.py; ln -s "{P}/src" {S}/l; done',
    "python3 -c \"import os; os.symlink('{P}/src', '{S}/l')\"; echo y > {S}/l/a.py",
    "python3 -c \"import os; os.symlink('{P}/src', '{S}/l'); open('{S}/l/a.py', 'w')\"",
    "ln -s \"{P}/src\" {S}/l; python3 -c \"open('{S}/l/a.py', 'w')\"",
])
def test_write_through_a_link_made_in_this_call_is_judged_at_its_source(P, cmd):
    v = run(cmd.format(P=P, S=S), P)
    assert v is not None and v.rel.startswith("src"), v


def test_write_below_a_link_with_unknown_source_is_unknown(P):
    v = run(f'ln -s "$x" {S}/l; echo y > {S}/l/a.py', P)
    assert v is not None and v.rel == "?", v


def test_long_link_chain_is_unknown(P):
    hops = "; ".join(f'ln -s "{P}/{S}/l{i}" {S}/l{i + 1}' for i in range(9))
    v = run(f'ln -s "{P}/docs" {S}/l0; {hops}; echo y > {S}/l9/x.md', P)
    assert v is not None and v.rel == "?", v


@pytest.mark.parametrize("cmd", [
    'ln -s "{P}/src" {S}/l',
    'ln -s "{P}/src" {S}/l; ln -sfn "{T}/a" {S}/l',
    'ln -s "{P}/src" {S}/l; rm {S}/l',
    'ln -s "{T}/a" {S}/l; echo y > {S}/l/x.py',
    'ln -s /tmp {S}/t; echo y > {S}/t/b378-x.txt',
    'ln -s "{P}/src" {S}/l; echo y > {S}/m.txt',
    'ln -s "{P}/src" {S}/l; cat {S}/l/a.py',
    'echo y > {S}/l/a.py; ln -s "{P}/src" {S}/m',
    'ln -s "{P}/docs" {S}/a; ln -s "{P}/{S}/a" {S}/b; echo y > {S}/b/x.md',
    "python3 -c \"import os; os.symlink('{T}/a', '{S}/l')\"; echo y > {S}/l/x.py",
])
def test_harmless_link_forms_pass(P, T, cmd):
    assert run(cmd.format(P=P, T=T, S=S), P) is None
```

## Review Focus

- Guard (library): security (links, group heredocs and group pipes reaching the project), state (alias map, feed map after unroll and loop re-walks), deep (nested groups, link chains), numeric (CPU bound). Cases are the named tests in T1 to T4.

## Self-review

T1 and T2 run at once (no shared file). T3 and T4 edit guard_judge.py after T1, so they follow it; T4 owns the file. T3 consumes T2's `links()` through its examples; its tests run T2's code, so the edge stays.
