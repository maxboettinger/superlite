# Superlite: every tool leaf takes --plan (B412: #1346)

**Goal:** every `sl` tool leaf accepts `--plan P` and ignores it (the #336 rule), `KNOWN_GAPS` is gone, and the every-tool walk also reaches the fleet subcommands, `backlog start` and `backlog notes` (#1346).
**Architecture:** each tool's argparse parsers gain a `--plan` option whose value no code reads; `backlog.py` also strips `--plan P` before it routes. `tests/scripts/test_plan_flag_every_tool_1312.py` walks every leaf in two passes (bare `x`, and a real run folder inside a temporary git repository) and asserts per tool that every leaf is reached and accepts.
**Tech stack:** Python 3.10+ stdlib argparse, pytest through `sl run_tests`.
**Spec:** this file, section Design; issue #1346.
**Detail:** tests
**Target-min:** 11
**Wave0:** none
**Worktree:** none
**Coverage:** off

Global constraints:
- Every new or changed code line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment the existing lines carry.
- The standard epilog text, exact: `--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)`. The standard option help, exact: `accepted and ignored (#336)`.
- No code reads the new `--plan` value. Never change an existing `--plan` option (feedback add, history write, fleet_io send/keys/wait, backlog_ship).
- Edit only your task's Owns files. Files other started batches hold (never edit): skills/using-superlite/SKILL.md. No doc, version or other test file edits. An existing test whose verdict your change flips: stop and report NEEDS_CONTEXT with the test, the command and both verdicts.
- Verify with `sl run_tests --fast <the node ids your task names> --task Tn`, then once with the existing test files your task's Notes name.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b412-plan-flag-every-leaf/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

LAYERS: unit

## Design

Ruling: #1346 (lead's): the fix is the issue's suggested one, an own `--plan` option on every parser, so `--help`, the doc-contract capture and the walk all see it (graphify_gate's #1312 form). Not `autocommit.split_plan` before argparse: the doc contract would still report `no flag --plan` for a doc call that passes it.
Ruling: #1346 (lead's): a tool with subcommands adds `--plan` (help `accepted and ignored (#336)`) and the epilog to its top-level parser, and `--plan` with `default=argparse.SUPPRESS` to every subcommand parser that lacks one, so `tool --plan P sub` and `tool sub --plan P` both parse and a value given before the verb is not reset by the subcommand's default.
Ruling: #1346 (lead's): feedback, history and fleet_io already give `--plan` a meaning on some leaves; there only the leaves without it gain it (feedback mark and triage, history derive, import and read, fleet_io stopped) and the top-level parser stays as it is, since a top-level `--plan` would be reset by those leaves' `default=None`.
Ruling: #1346 (lead's): `backlog.py` routes on `argv[0]` before it parses, so its `main` first drops every `--plan P` and `--plan=P` with `autocommit.split_plan` (`sl backlog --plan P wait` and `sl backlog notes --plan P B7` then route); its own subcommand parsers still gain the option for `--help` and the doc contract, except the help-only placeholders of routed subcommands (start, wait, run, answer, tell, ship, notes): `test_no_placeholder_left_unrouted` reads a placeholder by its `-h`-only flags.
Ruling: [scope] #1346 (lead's): the walk runs twice, `--plan x` in an empty temporary folder and `--plan <repo>/.superlite` in a temporary git repository holding that folder, and passes `backlog notes` its batch (`B1`) before the options; a leaf rejects when a pass saw it reject and is reached when a pass reached argparse. `KNOWN_GAPS` is removed; the global test becomes one test per tool that builds an `ArgumentParser`, so a failure names the tool. Tools without one (autocommit, trees, render_edit and others) parse by hand and stay outside the walk.

Ruling: accept predicted 30.7 min - T2-T5 run T1's walk test file as their verdict, so they wait for its commit - cost if wrong: about 10 min of wall time.
```mermaid
flowchart LR
  W[walk test, two passes] --> L1[single-parser tools]
  W --> L2[backlog and backlog_run]
  W --> L3[corrections experiment golden golden_case mutate]
  W --> L4[pool remote_apply run_config telemetry feedback history fleet_io]
```

```mermaid
flowchart LR
  T1[walk test]
  T2[single-parser tools]
  T3[backlog routing]
  T4[five subcommand tools]
  T5[seven subcommand tools]
  %% taskgraph
  T1 --> T2
  T1 --> T3
  T1 --> T4
  T1 --> T5
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 two-pass walk test :t1, 0, 473s
  T5 seven subcommand tools take --plan :t5, 473, 499s
  section lane 2
  T3 backlog routing takes --plan :t3, 473, 495s
  section lane 3
  T4 five subcommand tools take --plan :t4, 473, 458s
  section lane 4
  T2 single-parser tools take --plan :t2, 473, 454s
```

critical path: T1 → T5 (16.2 min) · peak width 4 · predicted build 16.2 min · predicted total ≈ 30.7 min (target ✗ 11.0)

## File structure

- `tests/scripts/test_plan_flag_every_tool_1312.py`: graphify_gate tests (unchanged), the two-pass walk, one test per parser tool, the `backlog notes` and `corrections` anywhere tests.
- `skills/subagent-driven-development/scripts/{accounts,coverage,release,scoreboard,telemetry_export}.py`: single parser, gains `--plan` and the epilog.
- `skills/subagent-driven-development/scripts/{backlog,backlog_run}.py`: backlog strips `--plan` before routing; both parsers gain it.
- `skills/subagent-driven-development/scripts/{corrections,experiment,golden,golden_case,mutate,pool,remote_apply,run_config,telemetry}.py`: top-level and every subcommand gain `--plan`.
- `skills/subagent-driven-development/scripts/{feedback,history,fleet_io}.py`: only the leaves without `--plan` gain it.

**Probe entry:** none (CLI scripts; every case is a named test in its task)

## Review Focus

Package scripts, app type CLI, categories protocol (commands and args). Risks: a subcommand `--plan` default resetting a value given before the verb; an alias registered twice in `sub.choices` (conflicting option string); a placeholder parser in backlog.py losing its `-h`-only shape.

### T1 two-pass walk test · Complexity 3 (O-1) · Est. context 40k
**Owns:** tests/scripts/test_plan_flag_every_tool_1312.py
**Components:** 1
**LOC owned:** 150
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Review Focus:** `test_walk_reaches_the_leaves_1346_names`: fleet wait, fleet spawn, fleet status, backlog start, backlog notes and plan_tools packet are reached, at least 130 leaves; `test_tool_takes_plan[<tool>]`: no rejecting and no unreached leaf.
**Test code (verbatim):** replace the whole file with exactly this:
```python
"""#1312, #1346: every sl tool leaf accepts --plan P and ignores it.

The walk drives every leaf of every tool the doc-contract parser capture finds as
`<tool> [sub ...] [LEAF_ARGS] --help --plan P` in one child Python, with
ArgumentParser.parse_known_args recorded, in two passes: P=x in an empty temporary folder, and
P=<repo>/.superlite in a temporary git repository holding that run folder (fleet resolves --plan
as a run folder before argparse; backlog start reads the repository first). A leaf rejects --plan
when the last parser a pass called received it and has no --plan option; it is reached when a
pass called a parser. Every leaf of a tool that builds an ArgumentParser must be reached and
accept. --help ends each parse before the tool acts; a tool that acts before parsing writes only
into the child's temporary HOME and cwd. Tools without an ArgumentParser parse by hand.
"""
from __future__ import annotations

import argparse
import json
import os
import runpy
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import doc_contract_parsers as dcp  # noqa: E402

SCRIPTS = dcp.SKILL / "scripts"
GATE = SCRIPTS / "graphify_gate.py"
EPILOG = "--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)"
LEAF_ARGS = {"backlog notes": ["B1"]}  # backlog notes takes its batch before any option
TOOLS = sorted(n for n, p in dcp._tool_files().items() if "ArgumentParser(" in p.read_text(encoding="utf-8"))


def _env(home: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SUPERLITE_", "GIT_"))}
    env.update({"HOME": str(home), "XDG_CACHE_HOME": str(home), "SUPERLITE_CACHE_DIR": str(home), "PYTHONUTF8": "1"})
    return env


def _leaves(node, path):
    if not node["subs"]:
        yield path
        return
    for sub, child in sorted(node["subs"].items()):
        yield from _leaves(child, path + [sub])


def _walk(plan: str) -> dict:
    """In this process: every leaf driven with --help --plan PLAN -> {"tool sub": accepts|rejects|unreached}."""
    tree = dcp._capture_all()["tools"]
    sys.path[:0] = [str(d) for d in dcp.SCRIPT_DIRS]
    out = {}
    for name, path in dcp._tool_files().items():
        node = tree.get(name)
        if node is None:
            continue
        for leaf in _leaves(node, []):
            key = " ".join([name, *leaf])
            seen = []
            orig = argparse.ArgumentParser.parse_known_args

            def rec(self, args=None, namespace=None, _orig=orig, _seen=seen):
                _seen.append((self, list(sys.argv[1:] if args is None else args)))
                return _orig(self, args, namespace)

            argparse.ArgumentParser.parse_known_args = rec
            try:
                sys.argv = [str(path), *leaf, *LEAF_ARGS.get(key, []), "--help", "--plan", plan]
                dcp._isolated(lambda: runpy.run_path(str(path), run_name="__main__"))
            except Exception:
                seen.clear()
            finally:
                argparse.ArgumentParser.parse_known_args = orig
            if not seen:
                out[key] = "unreached"
                continue
            parser, args = seen[-1]
            got = any(a == "--plan" or a.startswith("--plan=") for a in args)
            out[key] = "rejects" if got and "--plan" not in parser._option_string_actions else "accepts"
    return out


def _run_walk(home: Path, cwd: Path, plan: str) -> dict:
    r = subprocess.run([sys.executable, str(Path(__file__).resolve()), plan], cwd=cwd, env=_env(home),
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-800:]
    return json.loads(r.stdout)


@pytest.fixture(scope="module")
def walk() -> dict:
    """Both passes merged: rejects when a pass saw it reject, else accepts when a pass reached it."""
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        for d in ("home1", "home2", "bare", "repo/.superlite"):
            (t / d).mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(t / "repo")], check=True, capture_output=True, env=_env(t / "home2"))
        passes = [_run_walk(t / "home1", t / "bare", "x"),
                  _run_walk(t / "home2", t / "repo", str(t / "repo" / ".superlite"))]
    merged = {}
    for key in set().union(*passes):
        states = {p.get(key, "unreached") for p in passes}
        merged[key] = next(s for s in ("rejects", "accepts", "unreached") if s in states)
    return merged


def _gate(tmp_path, *args):
    env = {k: v for k, v in os.environ.items() if k != "SUPERLITE_ALLOW_INSTALL"}
    r = subprocess.run([sys.executable, str(GATE), *args], cwd=tmp_path, env=env,
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout, r.stderr


def test_graphify_gate_accepts_plan_anywhere(tmp_path):
    root = str(tmp_path)
    code, base, err = _gate(tmp_path, "--root", root)
    assert code == 0, err
    assert json.loads(base)["reason"] == "small repo"
    for args in (["--plan", "x", "--root", root],
                 ["--root", root, "--plan=x"],
                 ["--min-files", "50", "--plan", ".superlite", "--root", root]):
        code, out, err = _gate(tmp_path, *args)
        assert code == 0, (args, err)
        assert json.loads(out) == json.loads(base), args


def test_graphify_gate_help_names_plan(tmp_path):
    code, out, err = _gate(tmp_path, "--help")
    assert code == 0, err
    assert EPILOG in " ".join(out.split())


def test_walk_reaches_the_leaves_1346_names(walk):
    for key in ("fleet wait", "fleet spawn", "fleet status", "backlog start", "backlog notes", "plan_tools packet"):
        assert walk.get(key, "unreached") != "unreached", key
    assert walk.get("graphify_gate") == "accepts"
    assert len(walk) >= 130, len(walk)


@pytest.mark.parametrize("tool", TOOLS)
def test_tool_takes_plan(walk, tool):
    mine = {k: v for k, v in walk.items() if k.split(" ", 1)[0] == tool}
    assert mine, f"{tool}: no leaf walked, though it builds an ArgumentParser"
    rejects = sorted(k for k, v in mine.items() if v == "rejects")
    assert not rejects, f"these leaves reject --plan; give each --plan (accepted and ignored, #336): {rejects}"
    unreached = sorted(k for k, v in mine.items() if v == "unreached")
    assert not unreached, f"the walk does not reach these leaves; give them LEAF_ARGS: {unreached}"


def _corrections(tmp_path, *args):
    r = subprocess.run([sys.executable, str(SCRIPTS / "corrections.py"), *args], cwd=tmp_path, env=_env(tmp_path),
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout


def test_plan_anywhere_is_ignored_by_a_subcommand_tool(tmp_path):
    base = _corrections(tmp_path, "list")
    assert base == (0, "corrections: none\n")
    for args in (["--plan", "x", "list"], ["list", "--plan", "x"], ["list", "--plan=.superlite"],
                 ["--plan", "x", "list", "--plan", "y"]):
        assert _corrections(tmp_path, *args) == base, args


def test_backlog_notes_takes_plan_before_the_batch(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import backlog
    import backlog_ship
    got = []
    monkeypatch.setattr(backlog_ship, "main", lambda argv: got.append(list(argv)) or 0)
    for argv in (["notes", "--plan", "x", "B7"], ["notes", "--plan=x", "B7"], ["--plan", "x", "notes", "B7"]):
        got.clear()
        assert backlog.main(argv) == 0, argv
        assert got and got[0][:2] == ["B7", "notes"], (argv, got)


if __name__ == "__main__":
    real = sys.stdout
    data = _walk(sys.argv[1] if len(sys.argv) > 1 else "x")
    real.write(json.dumps(data))
    real.flush()
```
**Steps:** 1 write the file, 2 run `--fast tests/scripts/test_plan_flag_every_tool_1312.py --task T1`: the expected red (below), 3 report it as your `Red run:` line.
**Notes:** Expected red at T1 (T2-T5 fix it): `test_tool_takes_plan` fails for exactly accounts, backlog, backlog_run, corrections, coverage, experiment, feedback, fleet_io, golden, golden_case, history, mutate, pool, release, remote_apply, run_config, scoreboard, telemetry, telemetry_export (19), plus `test_plan_anywhere_is_ignored_by_a_subcommand_tool` and `test_backlog_notes_takes_plan_before_the_batch`; every other test passes. Any other failure: report NEEDS_CONTEXT with it. Existing tests to rerun: tests/scripts/test_doc_contract_parsers.py.

### T2 single-parser tools take --plan · Complexity 1 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/accounts.py, skills/subagent-driven-development/scripts/coverage.py, skills/subagent-driven-development/scripts/release.py, skills/subagent-driven-development/scripts/scoreboard.py, skills/subagent-driven-development/scripts/telemetry_export.py
**Components:** 1
**LOC owned:** 15
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Review Focus:** `test_tool_takes_plan[accounts]`, `[coverage]`, `[release]`, `[scoreboard]`, `[telemetry_export]` pass.
**Steps:** 1 run the five node ids `tests/scripts/test_plan_flag_every_tool_1312.py::test_tool_takes_plan[<tool>]`: FAIL, 2 in each file's `ArgumentParser(...)` call add `epilog=` with the standard epilog (an existing epilog: append it after a newline) and below it `<parser>.add_argument("--plan", help="accepted and ignored (#336)")  # accepted and ignored (#1346) | O(1)`, 3 rerun: PASS.
**Notes:** Existing tests to rerun: every `tests/**/test_*.py` whose name holds accounts, coverage, release, scoreboard or telemetry_export (`ls tests/*/test_*{accounts,coverage,release,scoreboard,telemetry_export}*.py`).

### T3 backlog routing takes --plan · Complexity 2 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/backlog.py, skills/subagent-driven-development/scripts/backlog_run.py
**Components:** 2
**LOC owned:** 25
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Review Focus:** `test_backlog_notes_takes_plan_before_the_batch`: `notes --plan x B7`, `notes --plan=x B7` and `--plan x notes B7` reach `backlog_ship.main` with `["B7", "notes", ...]`; `test_tool_takes_plan[backlog]` and `[backlog_run]` pass; `test_no_placeholder_left_unrouted` stays green.
**Steps:** 1 run `tests/scripts/test_plan_flag_every_tool_1312.py::test_tool_takes_plan[backlog]`, `...[backlog_run]` and `...::test_backlog_notes_takes_plan_before_the_batch`: FAIL; 2 `backlog.main`: right after `argv = list(...)` add `import autocommit  # O(1)` and `argv, _ = autocommit.split_plan(argv)  # --plan P anywhere: accepted and ignored (#336, #1346) | O(len argv)`; give `ap = argparse.ArgumentParser(prog="sl backlog")` the standard epilog and `ap.add_argument("--plan", help="accepted and ignored (#336)")`; after the last `sub.add_parser` (note), loop over `st, pl, de, sk, us, pk, rs, nt` adding `--plan` with `default=argparse.SUPPRESS, help="accepted and ignored (#336)"` (never to the help-only placeholders of the `for name, text in` loop); 3 `backlog_run.main`: the same epilog and top-level `--plan`, then `for sp in dict.fromkeys(sub.choices.values()):` add `--plan` with `default=argparse.SUPPRESS` when `"--plan" not in sp._option_string_actions`; 4 rerun: PASS.
**Notes:** Existing tests to rerun: tests/scripts/test_doc_contract_parsers.py and every `tests/**/test_backlog_run*.py` and `tests/**/test_backlog_route*.py` that exists.

### T4 five subcommand tools take --plan · Complexity 2 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/corrections.py, skills/subagent-driven-development/scripts/experiment.py, skills/subagent-driven-development/scripts/golden.py, skills/subagent-driven-development/scripts/golden_case.py, skills/subagent-driven-development/scripts/mutate.py
**Components:** 1
**LOC owned:** 30
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Review Focus:** `test_plan_anywhere_is_ignored_by_a_subcommand_tool`: `corrections --plan x list`, `list --plan x`, `list --plan=.superlite` and `--plan x list --plan y` print `corrections: none`, exit 0; `test_tool_takes_plan[corrections]`, `[experiment]`, `[golden]`, `[golden_case]`, `[mutate]` pass.
**Steps:** 1 run those six node ids: FAIL; 2 per file: the top-level `ArgumentParser(...)` gets the standard epilog (an existing epilog: append it after a newline) and `--plan` with help `accepted and ignored (#336)`; after the last `add_parser`, `for sp in dict.fromkeys(<subparsers action>.choices.values()):` add `--plan` with `default=argparse.SUPPRESS, help="accepted and ignored (#336)"` when `"--plan" not in sp._option_string_actions` (nested subcommands: the same loop per level); 3 rerun: PASS.
**Notes:** corrections.py already loops its subparsers for `--root` (line 173); put the `--plan` loop next to it. golden.py exits before argparse when `SUPERLITE_FLEET_WORKER` is set: leave that check as it is. Existing tests to rerun: every `tests/**/test_*.py` whose name holds corrections, experiment, golden or mutate.

### T5 seven subcommand tools take --plan · Complexity 2 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/pool.py, skills/subagent-driven-development/scripts/remote_apply.py, skills/subagent-driven-development/scripts/run_config.py, skills/subagent-driven-development/scripts/telemetry.py, skills/subagent-driven-development/scripts/feedback.py, skills/subagent-driven-development/scripts/history.py, skills/subagent-driven-development/scripts/fleet_io.py
**Components:** 2
**LOC owned:** 40
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Review Focus:** `test_tool_takes_plan[pool]`, `[remote_apply]`, `[run_config]`, `[telemetry]`, `[feedback]`, `[history]`, `[fleet_io]` pass; feedback add, history write and fleet_io send, keys and wait keep their existing `--plan` unchanged.
**Steps:** 1 run those seven node ids: FAIL; 2 pool, remote_apply, run_config, telemetry: as T4 step 2 (top-level epilog and `--plan`, then the `dict.fromkeys(...choices.values())` loop with `default=argparse.SUPPRESS`; pool.py builds two `ArgumentParser`s: give each parser that parses a leaf the option); 3 feedback, history, fleet_io: add `<leaf>.add_argument("--plan", help="accepted and ignored (#336)")  # O(1)` only to feedback mark and triage, history derive, import and read, and fleet_io stopped; no top-level option there; 4 rerun: PASS.
**Notes:** Existing tests to rerun: every `tests/**/test_*.py` whose name holds pool, remote_apply, run_config, telemetry, feedback, history or fleet_io (at most 15 files; past that, the ones whose name also holds `cli`, `main` or `plan`).
