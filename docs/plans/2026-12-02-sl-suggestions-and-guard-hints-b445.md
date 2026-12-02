# B445: sl suggests tool subcommands; guard reads `$$` and explains protected unresolved blocks (#1422, #1423)

**Goal:** `sl lint` suggests `sl plan_tools lint` instead of `split`; the coordinator guard judges a `$$` target by its literal folder (`/tmp/r.$$` passes, `src/x.$$` stays refused), and a protected block that comes from an unresolved word prints the cause, the hint and the word.
**Architecture:** two independent fixes. `sl` (bash launcher): its unknown-tool error path scans the tool sources for argparse subcommand declarations before the tool-name guess. `guard_judge.py`: `_expand` reads `$$` as the digits placeholder `PID_PLACEHOLDER`; `main()` prints a cause line, the hint and `Unresolved word:` / `Blocked command:` for a protected verdict that carries a word.
**Tech stack:** bash, Python 3 stdlib (re, difflib), pytest via `sl run_tests`.
**Spec:** .superlite/spec-b445.md
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/sl, skills/subagent-driven-development/scripts/guard_judge.py, docs/tools.md (append-only: add one line at the end, never rewrite or reorder existing lines), the new tests/scripts/test_sl_subcommand_guess_1422.py and tests/scripts/test_guard_unresolved_1423.py, plus tests/scripts/test_guard_for_loop_289.py (one pin flips) and docs/hooks.md (one bullet), which no started batch holds. Never edit any other file; other batches hold backlog_brief.py, fleet.py, fleet_lead.py, trees.py, run_tests.py, worktree.py, feedback.py, status.py, probe_run.py, pt_review.py and pyproject.toml.
- Every new or changed line in `sl` and guard_judge.py keeps the file's trailing `# O(...)` complexity comment style.
- The `sl` success path (a known tool) is unchanged: no new process start, no new output; only the unknown-tool error path changes, and it still exits 2 with `tools: ...` as its last stderr line.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b445-sl-suggestions-and-guard-hints/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

**#1422.** In `sl`'s unknown-tool branch (after the `status` special case, inside the existing Python call) the word is looked up as a subcommand first: a tool file (`$here/*.py`, `$here/../probes/*.py`, no `_*` helpers) declares it when its text holds `add_parser(` with the word as its first string literal (`add_parser("lint"`, whitespace and either quote allowed), or a `("<word>", "<help>")` pair in a table it feeds to `add_parser(<name>, ...)` with a variable (backlog.py's and fleet.py's routed words). Matches print one stderr line before `tools: ...`: one tool `did you mean 'sl plan_tools lint'?`; several `did you mean one of 'sl backlog wait', 'sl fleet wait'?` (sorted by tool name, deduplicated). Then no tool-name guess. No match: the difflib tool-name guess as today.

Ruling: helper modules another tool routes to (`fleet_io` via `sl fleet`, `backlog_run` via `sl backlog`) are never named; their routed words come from the routing tool's own table (because `sl fleet_io wait` skips fleet's #1251 `--plan` handling and `fleet_io stopped` is no `sl fleet` word) (lead's ruling).
Ruling: suggest only, never run the guessed command, and match exact subcommand words only (a misspelt subcommand falls back to the tool-name guess) (because a word may belong to several tools, and running an inferred command is a surprise) (lead's ruling).
Ruling: without a working Python the error path prints no guess, as before (lead's ruling).

**#1423 `$$`.** `_expand` reads `$$` (left to right, so `$$name` is `$$` then the literal `name`, as bash reads it) as `PID_PLACEHOLDER = "00"`, wherever it already expands `$NAME`. The target is then a literal path: `/tmp/r.$$` lands outside and passes; `src/x.$$` is `src/x.00`, a code path, refused. A script written to `/tmp/r.$$` and run as `python3 /tmp/r.$$` in the same call is judged by its text, as for a literal path.

Ruling: the placeholder is `00` (because no PID has a leading zero, so it never names the file the shell writes, and digits are never a protected name, `..` or a glob); a block shows `src/x.00` as its target (lead's ruling).
Ruling: `${$}` and `$$` inside `$((...))` stay unknown (not in the issue) (lead's ruling).

**#1423 protected hint.** For a `protected` verdict that carries a word (`_unknown` with `ctx.mentions`), `main()` prints after the protected message and the `Refused command:` line: `Why protected: the command names a protected file (<names>); the target the guard cannot resolve may be one of them.` (`<names>`: each of `NAMES` the lowercased command holds, in `NAMES` order, joined by ", "), then the hint line (`guard_tools.capture_hint(cmd, word) or _hint(word)`), `Unresolved word: <word>` and `Blocked command: <cmd>`, the same tail as a `code` block. A protected verdict without a word prints as before.

Ruling: test_guard_for_loop_289.py's `test_protected_unknown_names_no_target` pins the opposite of #1423 and flips to the new tail (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  U["sl WORD (no tool file)"] --> S["scan tool sources for subcommand WORD"]
  S -- "found" --> G1["did you mean 'sl TOOL WORD'?"]
  S -- "none" --> G2["difflib tool-name guess"]
  C["Bash command"] --> E["_expand: $$ -> 00"] --> J["judge path by literal folder"]
  J --> V{"verdict"}
  V -- "protected + word" --> M["protected message, Why protected, hint, Unresolved word, Blocked command"]
```

## File structure

- skills/subagent-driven-development/scripts/sl: subcommand scan in the unknown-tool error path, header comment (T1).
- tests/scripts/test_sl_subcommand_guess_1422.py: T1's tests.
- docs/tools.md: one appended line naming the subcommand suggestion (T1).
- skills/subagent-driven-development/scripts/guard_judge.py: `PID_PLACEHOLDER`, `$$` in `_expand`, the protected tail in `main()` (T2).
- tests/scripts/test_guard_unresolved_1423.py: T2's tests.
- tests/scripts/test_guard_for_loop_289.py: one pin flips (T2).
- docs/hooks.md: one `block-coordinator-edits` bullet for #1423 (T2).

## Task graph

```mermaid
flowchart LR
  T1[sl subcommand guess]
  T2[guard dollar-dollar and protected hint]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 guard dollar-dollar and protected hin :t2, 0, 803s
  section lane 2
  T1 sl subcommand guess :t1, 0, 747s
```

critical path: T2 (13.4 min) · peak width 2 · predicted build 13.4 min · predicted total ≈ 33.9 min

## sl

**Probe entry:** `bash skills/subagent-driven-development/scripts/sl lint` (stderr)

### T1 sl subcommand guess · Complexity 2 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/sl, tests/scripts/test_sl_subcommand_guess_1422.py, docs/tools.md
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2.5 min (1 component, about 90 LOC, fast tests)
**Covers:** 1
**Consumes:** none
**Produces:** none (an error-path message of the `sl` launcher)
**Review Focus:** CLI protocol: `test_lint_suggests_plan_tools_lint`, `test_spawn_suggests_fleet_spawn`, `test_word_of_several_tools_lists_each_sorted`, `test_routed_words_name_the_routing_tool`, `test_helper_module_word_is_not_suggested`, `test_misspelt_tool_keeps_the_name_guess`, `test_no_match_prints_no_guess`
**Test code (verbatim):** tests/scripts/test_sl_subcommand_guess_1422.py:
```python
"""#1422: `sl WORD` for a word that is a tool's subcommand suggests `sl TOOL WORD` before any tool-name guess."""
from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SL = ROOT / "skills" / "subagent-driven-development" / "scripts" / "sl"


def sl(*args):
    return subprocess.run(["bash", str(SL), *args], capture_output=True, text=True, encoding="utf-8", timeout=60)


def guesses(err):
    return [x for x in err.splitlines() if x.startswith("did you mean")]


def test_lint_suggests_plan_tools_lint():
    r = sl("lint")
    assert r.returncode == 2
    assert "sl: unknown tool 'lint'" in r.stderr
    assert guesses(r.stderr) == ["did you mean 'sl plan_tools lint'?"]
    assert "'split'" not in r.stderr
    assert r.stderr.splitlines()[-1].startswith("tools: ")


def test_spawn_suggests_fleet_spawn():
    assert guesses(sl("spawn").stderr) == ["did you mean 'sl fleet spawn'?"]


def test_word_of_several_tools_lists_each_sorted():
    assert guesses(sl("prune").stderr) == ["did you mean one of 'sl plan_tools prune', 'sl pool prune'?"]


def test_routed_words_name_the_routing_tool():
    assert guesses(sl("wait").stderr) == ["did you mean one of 'sl backlog wait', 'sl fleet wait'?"]
    assert guesses(sl("tell").stderr) == ["did you mean 'sl backlog tell'?"]


def test_helper_module_word_is_not_suggested():
    err = sl("stopped").stderr
    assert "fleet_io" not in "\n".join(guesses(err))
    assert "'sl fleet stopped'" not in err


def test_misspelt_tool_keeps_the_name_guess():
    r = sl("plan_tool")
    assert r.returncode == 2
    assert guesses(r.stderr) == ["did you mean 'plan_tools'?"]


def test_no_match_prints_no_guess():
    r = sl("zzqqxxj")
    assert r.returncode == 2 and guesses(r.stderr) == []
    assert r.stderr.splitlines()[-1].startswith("tools: ")
```
**Steps:** 1 write the test file, 2 run it: FAIL (lint guesses split), 3 implement the scan in the existing Python one-liner of the error path (pass the two script folders, or the file list, as argv; a small inline program is fine), 4 run: PASS, 5 append one docs/tools.md line.
**Notes:** the success path must not change (no scan, no spawn). The scan reads only files the error path already lists (`list_tools`'s two folders, no `_*`). Skip `fleet_io` and `backlog_run` (Design ruling). The table form: a `("<word>", "<text>")` pair counts only in a file whose text also holds `add_parser(` with a variable first argument (`sub.add_parser(n, help=h)`, `sub.add_parser(name, help=text)`). The docs/tools.md line: "`sl WORD` (#1422): an unknown word that a tool declares as an argparse subcommand prints `did you mean 'sl TOOL WORD'?` (several: `did you mean one of ...`) before the tool-name guess; `fleet_io` and `backlog_run` words are named by `fleet` and `backlog`."

## Guard

**Probe entry:** `guard_judge.judge(cmd, cwd, project, "active")` and `guard_judge.main([...])` with the hook JSON on stdin

### T2 guard dollar-dollar and protected hint · Complexity 4 (O-1) · Est. context 42k
**Owns:** skills/subagent-driven-development/scripts/guard_judge.py, tests/scripts/test_guard_unresolved_1423.py, tests/scripts/test_guard_for_loop_289.py, docs/hooks.md
**Components:** 2
**LOC owned:** 150
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (2 components, about 150 LOC, fast tests)
**Covers:** 2
**Consumes:** none
**Produces:** guard_judge.PID_PLACEHOLDER: str
**Review Focus:** security (guard holes) and text: `test_dollar_dollar_outside_or_allowed_passes`, `test_dollar_dollar_in_project_code_blocks`, `test_placeholder_names_the_target`, `test_script_written_to_dollar_dollar_is_judged_by_its_text`, `test_protected_unresolved_names_word_and_way_out`, `test_protected_names_each_mentioned_file`, `test_code_unresolved_tail_unchanged`, `test_named_protected_block_unchanged`
**Test code (verbatim):** tests/scripts/test_guard_unresolved_1423.py:
```python
"""#1423: `$$` is digits, so a `$$` target is judged by its literal folder; a protected block from an unresolved word names the word and the way out."""
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

import guard_judge  # noqa: E402
from guard_judge import judge, main  # noqa: E402


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", "docs/plans", ".superlite/briefs"):
        (p / d).mkdir(parents=True)
    return str(p)


def run(cmd, P):
    return judge(cmd, P, P, "active")


def _main(P, tmp_path, monkeypatch, capsys, cmd):
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR", raising=False)
    monkeypatch.delenv("SUPERLITE_GUARD_NONCE", raising=False)
    sd = tmp_path / "sd"
    sd.mkdir(exist_ok=True)
    hook = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": P}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
    code = main(["--mode", "active", "--project", P, "--sd", str(sd)])
    err = capsys.readouterr().err
    inc = sd / "incidents.jsonl"
    rows = [json.loads(x) for x in inc.read_text().splitlines()] if inc.exists() else []
    return code, err, rows


@pytest.mark.parametrize("cmd", [
    "cat > /tmp/r.$$ <<'E'\nx\nE",
    "echo x > /tmp/r.$$",
    'echo x > "/tmp/r.$$"',
    'R=/tmp/r.$$; echo x > "$R"',
    "mkdir -p /tmp/d.$$ && echo x > /tmp/d.$$/f",
    "n=src; echo x > /tmp/x$$n",
    "echo x > .superlite/briefs/b.$$.md",
])
def test_dollar_dollar_outside_or_allowed_passes(P, cmd):
    assert run(cmd, P) is None


@pytest.mark.parametrize("cmd", [
    "cat > src/x.$$",
    "echo x > src/x.$$.py",
    'echo x > "src/$$"',
    "n=x; echo y > src/a$$n",
])
def test_dollar_dollar_in_project_code_blocks(P, cmd):
    v = run(cmd, P)
    assert v is not None and v.kind == "code" and v.rel.startswith("src/")


def test_placeholder_names_the_target(P):
    assert guard_judge.PID_PLACEHOLDER == "00"
    assert run("cat > src/x.$$", P).rel == "src/x.00"
    assert run("n=x; echo y > src/a$$n", P).rel == "src/a00x"


def test_script_written_to_dollar_dollar_is_judged_by_its_text(P):
    bad = "cat > /tmp/r.$$ <<'E'\nopen('src/x.py', 'w').write('x')\nE\npython3 /tmp/r.$$"
    v = run(bad, P)
    assert v is not None and v.kind == "code" and v.rel == "src/x.py"
    assert run("cat > /tmp/r.$$ <<'E'\nprint(1)\nE\npython3 /tmp/r.$$", P) is None


def test_protected_unresolved_names_word_and_way_out(P, tmp_path, monkeypatch, capsys):
    cmd = "echo x > .superlite/briefs/$name.md; cat .superlite/orchestrator.json"
    code, err, rows = _main(P, tmp_path, monkeypatch, capsys, cmd)
    lines = err.splitlines()
    assert code == 2 and "never written directly" in err
    why = ("Why protected: the command names a protected file (orchestrator.json); "
           "the target the guard cannot resolve may be one of them.")
    assert why in lines and guard_judge.UNRESOLVED_HINT in lines
    assert lines.index(why) < lines.index(guard_judge.UNRESOLVED_HINT)
    assert lines[-2:] == ["Unresolved word: .superlite/briefs/$name.md", "Blocked command: " + cmd]
    assert rows[-1]["rule"] == "protected"
    assert rows[-1]["target"].startswith("unresolved .superlite/briefs/$name.md in: ")


def test_protected_names_each_mentioned_file(P, tmp_path, monkeypatch, capsys):
    cmd = 'rm "$X"; cat .superlite/BACKLOG.json .superlite/orchestrator.json'
    code, err, _ = _main(P, tmp_path, monkeypatch, capsys, cmd)
    assert code == 2
    assert ("Why protected: the command names a protected file (orchestrator.json, backlog.json); "
            "the target the guard cannot resolve may be one of them.") in err.splitlines()


def test_code_unresolved_tail_unchanged(P, tmp_path, monkeypatch, capsys):
    cmd = "echo x > .superlite/briefs/$name.md"
    code, err, _ = _main(P, tmp_path, monkeypatch, capsys, cmd)
    lines = err.splitlines()
    assert code == 2 and "Why protected" not in err and "never written directly" not in err
    assert lines[-2:] == ["Unresolved word: .superlite/briefs/$name.md", "Blocked command: " + cmd]


def test_named_protected_block_unchanged(P, tmp_path, monkeypatch, capsys):
    code, err, _ = _main(P, tmp_path, monkeypatch, capsys, "echo x > .superlite/orchestrator.json")
    assert code == 2 and "never written directly" in err
    assert "Why protected" not in err and "Unresolved word" not in err and "Blocked command" not in err
```
**Steps:** 1 write the test file, 2 run it: FAIL, 3 add `PID_PLACEHOLDER` and the `$$` rule to `_expand` (VAR has one other user, line 745's `VAR.sub`; keep its group numbers or update that use), 4 make the in-call script lookup see the same placeholder if `python3 /tmp/r.$$` does not reach it, 5 add the protected tail in `main()`, 6 flip `test_protected_unknown_names_no_target` in test_guard_for_loop_289.py to assert `"Unresolved word: $X" in err` and `err.splitlines()[-1] == 'Blocked command: rm "$X"; cat .superlite/orchestrator.json'` (rename it `test_protected_unknown_names_its_word`), 7 run both files and every tests/scripts/test_guard*.py: PASS, 8 add the docs/hooks.md bullet.
**Notes:** `$$` is checked before a `$NAME` at the same place, so `$$n` never reads `$n`; `$$$` leaves one `$` (still unknown). The protected tail runs only when `v.kind == "protected" and v.word`. Names come from `cmd.lower()` against `NAMES` in `NAMES` order. The docs/hooks.md bullet goes after the `unresolved words (#780, #781)` bullet: "`block-coordinator-edits`, `$$` and protected unresolved blocks (#1423): `$$` expands to the digits placeholder `00` (no PID has a leading zero), so `/tmp/r.$$` passes and `src/x.$$` blocks as `src/x.00`; a protected block from a word the guard cannot resolve (the command names a protected file) adds `Why protected: ...`, the hint, `Unresolved word:` and `Blocked command:`."

## Review Focus

- T1 (CLI, error path): every guess line exact; the success path starts no extra process; helper modules never named.
- T2 (security): no new pass for a project write: the placeholder is no protected name, no `..`, no glob; a same-call script at a `$$` path is still judged by its text; a variable holding `$$` behaves like the literal; the protected tail keeps the incident row as before.

## Running-app checks

None: no UI, widget or extension target.

## Self-review

Both issues map to one task each; no edges (separate files); the Consumes/Produces sets are empty or local; tests named with exact strings.
