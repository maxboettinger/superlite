# Superlite: graphify_gate accepts --plan (B406: #1312)

**Goal:** `sl graphify_gate --plan P` (anywhere, `--plan=P` too) is accepted and ignored, its `--help` epilog says so, and one test walks every tool's parser with `--plan x` so a new tool or subcommand cannot miss it (#1312).
**Architecture:** `graphify_gate.py` gains `--plan` and the standard epilog; a new test drives every tool and every subcommand that the doc-contract parser capture (`tests/scripts/doc_contract_parsers.py`) finds, in one child Python, and compares the leaves that reject `--plan` with a known-gap set.
**Tech stack:** Python 3.10+ stdlib, pytest through `sl run_tests`.
**Spec:** this file, section Design; issue #1312.
**Detail:** tests
**Target-min:** 11
**Wave0:** none
**Worktree:** none
**Coverage:** off

Global constraints:
- Every new or changed code line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment the existing lines carry.
- Files other open batches own (never edit): skills/subagent-driven-development/backlog.md, SKILL.md, fixing.md, backlog-main.md, docs/tools.md, docs/hooks.md, hooks/*, skills/*/SKILL.md, and every scripts file other than graphify_gate.py. Existing tests stay green; no existing test file changes. An existing test whose verdict your change flips: stop and report NEEDS_CONTEXT with the test, the command and both verdicts. No version edits.
- Verify with `sl run_tests --fast <your test files> --task Tn`, then once more with the existing test files your task's Notes name.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b406-graphify-gate-plan-flag/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

LAYERS: unit

## Design

Ruling: #1312 (lead's): `graphify_gate.py` adds `ap.add_argument("--plan")` (value unused) and `epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)"`, the text incident.py and worktree.py use; the module docstring gains the same sentence. argparse already takes an optional anywhere and as `--plan=P`.
Ruling: #1312 (lead's): the every-tool test is behavioural, not a source grep: for every tool file (`doc_contract_parsers._tool_files`) and every leaf of its parser tree (`_capture_all`, routed subcommands included) it runs `<tool> [sub ...] --help --plan x` in one child Python (temp HOME and cwd, stdin closed, as the doc-contract capture does) with `ArgumentParser.parse_known_args` recorded; the leaf rejects when the last parser called received `--plan` and has no `--plan` option. `--help` first makes every run exit before any work. A leaf that never reaches argparse (hand-written help, as `fleet <sub>`; an error before parsing, as `backlog start` outside a git repository) is not walked.
Ruling: [scope] #1312 (lead's): measured on 2026-12-01, 54 other leaves reject `--plan` today (accounts, backlog subcommands, corrections, coverage, experiment, feedback mark/triage, history, mutate, pool, release, run_config, scoreboard, telemetry and more); they are outside this batch's file (some are other open batches' files), so the test lists them in `KNOWN_GAPS` and fails on a new rejecting leaf or on a listed leaf that now accepts; fixing them is a follow-up (backlog.md adjacent-fix rule, #602).

```mermaid
flowchart LR
  T1[graphify_gate plan flag and every-tool test]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 graphify_gate plan flag and every-too :t1, 0, 794s
```

critical path: T1 (13.2 min) · peak width 1 · predicted build 13.2 min · predicted total ≈ 33.7 min (target ✗ 11.0)

## File structure

- `skills/subagent-driven-development/scripts/graphify_gate.py`: accepts and ignores `--plan`, epilog names it.
- `tests/scripts/test_plan_flag_every_tool_1312.py`: graphify_gate `--plan` runs and help; every tool leaf walked with `--plan x` against `KNOWN_GAPS`.

## Test command

**Probe entry:** none (CLI script; every case is a named test in its task)

### T1 graphify_gate plan flag and every-tool test · Complexity 2 (O-1) · Est. context 35k
**Owns:** skills/subagent-driven-development/scripts/graphify_gate.py, tests/scripts/test_plan_flag_every_tool_1312.py
**Components:** 2
**LOC owned:** 130
**Tests:** fast
**Model:** sonnet
**Review Focus:** `test_graphify_gate_accepts_plan_anywhere`: `--plan x` first, `--plan=x` last and `--plan .superlite` between flags each exit 0 with the same JSON as the run without it; `test_graphify_gate_help_names_plan`: `--help` holds the epilog (whitespace-normalised, argparse wraps it); `test_every_tool_accepts_plan`: no rejecting leaf outside `KNOWN_GAPS`, no checked leaf in `KNOWN_GAPS` that accepts, `graphify_gate` walked, at least 50 leaves walked.
**Test code (verbatim):**
```python
"""#1312: every sl tool accepts --plan P (anywhere) and ignores it; graphify_gate did not.

The walk drives every tool and every subcommand the doc-contract parser capture finds:
`<tool> [sub ...] --help --plan x` in one child Python, with ArgumentParser.parse_known_args
recorded. A leaf rejects --plan when the last parser called received it and has no --plan
option (a tool that strips it first, as autocommit.split_plan callers do, passes). --help
makes every run exit before any work. A leaf that never reaches argparse is not walked.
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

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import doc_contract_parsers as dcp  # noqa: E402

GATE = dcp.SKILL / "scripts" / "graphify_gate.py"
EPILOG = "--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)"

# Leaves that still reject --plan (measured 2026-12-01, B406 follow-up).
# Fix one: give it --plan (accepted and ignored), then drop it here.
KNOWN_GAPS = {
    "accounts",
    "backlog answer", "backlog decide", "backlog note", "backlog park", "backlog plan",
    "backlog reset", "backlog run", "backlog skip", "backlog status", "backlog tell",
    "backlog unskip", "backlog wait",
    "backlog_run answer", "backlog_run run", "backlog_run start", "backlog_run tell",
    "backlog_run wait",
    "corrections add", "corrections list", "corrections rm",
    "coverage",
    "experiment clear", "experiment next", "experiment report", "experiment set",
    "experiment show",
    "feedback mark", "feedback triage",
    "fleet_io stopped",
    "golden_case list", "golden_case make", "golden_case verify",
    "history derive", "history import", "history read",
    "mutate end", "mutate start",
    "pool add", "pool busy", "pool free", "pool list", "pool prune", "pool remove",
    "pool sync",
    "release",
    "remote_apply snapshot",
    "run_config list", "run_config show",
    "scoreboard",
    "telemetry agent-stop", "telemetry export",
    "telemetry_export",
}


def _leaves(node, path):
    if not node["subs"]:
        yield path
        return
    for sub, child in sorted(node["subs"].items()):
        yield from _leaves(child, path + [sub])


def _walk() -> dict:
    """In this process: every tool leaf driven with --help --plan x."""
    tree = dcp._capture_all()["tools"]
    sys.path[:0] = [str(d) for d in dcp.SCRIPT_DIRS]
    rejects, checked = [], []
    for name, path in dcp._tool_files().items():
        node = tree.get(name)
        if node is None:
            continue
        for leaf in _leaves(node, []):
            seen = []
            orig = argparse.ArgumentParser.parse_known_args

            def rec(self, args=None, namespace=None, _orig=orig, _seen=seen):
                _seen.append((self, list(sys.argv[1:] if args is None else args)))
                return _orig(self, args, namespace)

            argparse.ArgumentParser.parse_known_args = rec
            try:
                sys.argv = [str(path), *leaf, "--help", "--plan", "x"]
                dcp._isolated(lambda: runpy.run_path(str(path), run_name="__main__"))
            except Exception:
                continue
            finally:
                argparse.ArgumentParser.parse_known_args = orig
            if not seen:
                continue
            key = " ".join([name, *leaf])
            checked.append(key)
            parser, args = seen[-1]
            got = any(a == "--plan" or a.startswith("--plan=") for a in args)
            if got and "--plan" not in parser._option_string_actions:
                rejects.append(key)
    return {"rejects": sorted(rejects), "checked": sorted(checked)}


def _run_walk() -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "HOME": tmp, "XDG_CACHE_HOME": tmp, "SUPERLITE_CACHE_DIR": tmp, "PYTHONUTF8": "1"}
        env.pop("SUPERLITE_SL", None)
        r = subprocess.run([sys.executable, str(Path(__file__).resolve())], cwd=tmp, env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-800:]
    return json.loads(r.stdout)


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


def test_every_tool_accepts_plan():
    data = _run_walk()
    rejects, checked = set(data["rejects"]), set(data["checked"])
    new = sorted(rejects - KNOWN_GAPS)
    assert not new, f"these sl tools reject --plan; give each --plan (accepted and ignored, #336): {new}"
    fixed = sorted((KNOWN_GAPS & checked) - rejects)
    assert not fixed, f"these now accept --plan; drop them from KNOWN_GAPS: {fixed}"
    assert "graphify_gate" in checked
    assert len(checked) >= 50, sorted(checked)


if __name__ == "__main__":
    real = sys.stdout
    data = _walk()
    real.write(json.dumps(data))
    real.flush()
```
**Steps:** 1 write the test file, 2 run: FAIL (`test_graphify_gate_accepts_plan_anywhere`, `test_graphify_gate_help_names_plan`, and `test_every_tool_accepts_plan` with `graphify_gate` in the new list), 3 change graphify_gate.py, 4 run: PASS
**Notes:**
- graphify_gate.py change: `argparse.ArgumentParser(epilog=EPILOG text above)`, `ap.add_argument("--plan")  # accepted and ignored (#1312) | O(1)`; docstring line 2 gains `--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336).`; nothing reads `a.plan`.
- When the walk on your machine finds a rejecting leaf outside `KNOWN_GAPS`, or a gap that accepts, other than `graphify_gate`: report it as DONE_WITH_CONCERNS with the leaf and keep the set as written.
- Existing tests to rerun: tests/scripts/test_graphify_gate.py tests/scripts/test_graphify_gate_exclude_599.py tests/scripts/test_doc_contract_parsers.py tests/scripts/test_doc_contract.py

## Review Focus

Package scripts (CLI): categories args, contract. Cases are named in T1's Review Focus.

## Running-app checks

None: a CLI flag; no UI, widget, extension or browser target.

## Self-review

Coverage: #1312's expected behaviour (accept and ignore anywhere, epilog) and its suggested every-tool test map to T1. No placeholders. One task, no seams. Limits: one task under the size band.
