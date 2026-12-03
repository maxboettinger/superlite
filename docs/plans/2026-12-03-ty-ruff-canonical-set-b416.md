# Superlite: canonical ty and ruff tables, and the ty pin's update mechanism (#1360, #1359)

**Goal:** `uv run ty check` (strict-like set) and `uv run ruff check` (ANN, PYI) pass on skills/, scripts/, tests/ and bench/ and gate the unit layer; Renovate moves the dev-group pins.
**Architecture:** T1 puts the canonical `[tool.ty]` and `[tool.ruff]` tables and the ruff pin in pyproject.toml; T3-T20 annotate every product function and close the strict-set diagnostics file group by file group with runtime behaviour unchanged; T21 closes the tests the override does not cover; T22 adds the ruff gate test and docs; T2 adds renovate.json.
**Tech stack:** Python 3.10+ scripts, pytest through `sl run_tests`, uv, ty 1.0.0, ruff 0.17.6.
**Spec:** .superlite/design.md
**Detail:** contracts
**Target-min:** 11
**Wave0:** none
**Worktree:** none
**Coverage:** off
**Max chars:** 120000
**Ticket:** #1360
**Type:** chore
**Commit:** {type}: {ticket} {tid} {title}

Global constraints:
- ruff is pinned `ruff==0.17.6` and ty `ty==1.0.0` in the `dev` group; gates are `uv run ruff check` and `uv run ty check` (no paths: pyproject scopes them). Never `uvx ruff`/`uvx ty` in a tracked file.
- Annotations (T3-T20): every parameter (not self/cls), `*args`/`**kwargs` and return of every function in your files gets a real type (`None` for no return). Types come from actual use and call sites (grep them), never guessed: `Path`, `str | Path` when callers pass both, `list[str]`, `dict[str, Any]` for parsed JSON or loosely shaped records, `list[dict[str, Any]]`, `argparse.Namespace`, `subprocess.CompletedProcess[str]`, `Callable[..., X]`, `X | None` for a None default, `Sequence`/`Mapping`/`Iterable` for read-only inputs. Bare `Any` in a signature is ANN401: use `object` (or a concrete type). No `TypedDict`, `Protocol`, `NamedTuple` rewrite, `cast`, `# type: ignore`, `# noqa: ANN...`, `# ruff: noqa`.
- Each product file you annotate has `from __future__ import annotations` as its first import (a shebang line and module docstring stay above it; keep the line's `# O(1)` comment style); names needed only for types go under `if TYPE_CHECKING:` when a plain import would be circular or slow.
- Strict ty set (T1's config): missing type arguments (`dict` -> `dict[str, Any]`, `list` -> `list[...]`, `CompletedProcess[str]`, `re.Pattern[str]`), unsound-return, possibly-unresolved-reference (initialise the name before the branch, with the value that keeps today's behaviour) and, through return-type-inference, missing-union-attribute, not-subscriptable, invalid-argument-type, invalid-assignment, unsupported-operator: close with narrowing (an early `if x is None:` branch doing what that path does today, `assert x is not None` only where None is impossible), a wider annotation or an explicit dict/list annotation (`dict[str, Any]`). Behaviour on every path stays exactly as it is; no refactor beyond typing.
- Suppressions only for a genuine ty false positive, `# ty: ignore[<rule>]  # <reason>`, reported as `Suppression: <file>:<line> <rule> - <pattern>`; more than 2 in one task: stop and report NEEDS_CONTEXT.
- A diagnostic that exposes a real runtime bug: failing regression test first in the task's `tests/scripts/test_typing_bugs_<task>_1360.py`, then the fix; report `Bug: <file>:<line> - <what>`.
- Work in bulk: list the diagnostics with `uv run ruff check --output-format concise <files>` and `uv run ty check --output-format concise <files>`, then write edits with Python patch scripts or multi-edit calls, file by file; never one tool call per line. `uv run ruff check --fix --unsafe-fixes --select ANN <file>` adds the obvious `-> None` and literal returns first; check each with ty.
- A diagnostic in your file caused by a signature in another task's file, or a call site in another file that your signature breaks: do not edit that file; report it as `Residual: <file>:<line> <rule>`.
- Every new or changed code line in `skills/**` and `scripts/*.py` keeps the trailing `# O(...)` complexity comment its neighbours carry.
- Python 3.10 compatibility: no 3.11+ syntax or `typing` names (`Self`, `NotRequired`, `Required`); `tests/scripts/test_min_python_compile_1354.py` compiles every script on 3.10.
- Verify per task: the task's `cmd=` (ruff and ty clean for your files; residuals listed), then `sl run_tests --affected --task Tn` (the tests your change touches; run from the message's verify line). Never a whole-tree `ty check`/`ruff check` or the full suite on this Mac.
- Edit only your Owns. Existing tests stay green and unchanged unless your task owns them; a test whose verdict your change flips: stop and report NEEDS_CONTEXT with the test, the command and both verdicts. No version edits.
- This repository is public: no hostnames and no names or paths of other projects in code, comments, tests or commit messages.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b416-ty-ruff-strict-set-and-pin-updates/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

LAYERS: unit, headless

## Design

Ruling: [scope] ruff selects ANN and PYI only, as the issue names them; the canonical table's other families (E, F, I, UP, B, SIM, RUF, line-length 100) and `ruff format --check` would touch 1,718 files and report about 11k product findings - a follow-up issue - cost if wrong: one later PR.
Ruling: tests override ignores missing-type-argument and unsound-return beside #1356's seven (96 and 19 of the 132 test diagnostics, helpers and fakes); the other test diagnostics are fixed in T21 (the not-callable and index ones are real findings) - cost if wrong: a later rule review.
Ruling: ruff tests ignore ANN (canonical) and PYI034 (typing.Self needs 3.11; the lower bound is 3.10); PYI024 in tests is fixed - cost if wrong: none.
Ruling: PYI034 and fixture trees (bench/tasks, reference, ladder10, hidden_tests, tests/scripts/fixtures) are excluded like ty's; no ruff format gate (see the scope ruling).
Ruling: Renovate (main's ruling: config for the dev group) enables only pep621's dependency-groups, one PR per pin, no automerge; the Renovate app's access to this repository is Max's step (Left undone).
Ruling: exclude ANN from no product file; every suppression of ANN is forbidden, since the issue asks for the canonical set.
Ruling: tests that pin source lines of annotated files are edited only by the task that owns the test, otherwise reported as NEEDS_CONTEXT.
Ruling: accept predicted 42.9 min - T1's config first, then the annotation tasks in parallel, then T21 and T22 (they need the final signatures) - cost if wrong: about 15 min.

```mermaid
flowchart LR
  PY["pyproject.toml [tool.ty] [tool.ruff]"] --> TY["uv run ty check"]
  PY --> RU["uv run ruff check"]
  LOCK["uv.lock"] --> TY
  LOCK --> RU
  TY --> PROD["skills/ scripts/ bench/ annotated"]
  RU --> PROD
  TY --> TST["tests/: override ignores 9 noise rules"]
  GATE["tests/scripts/test_ruff_check_1360.py + test_ty_check_1356.py"] --> UNIT["unit layer"]
  REN["renovate.json"] -.->|"moves pins"| LOCK
```

## File structure

- `pyproject.toml`, `uv.lock`, `tests/scripts/test_pyproject_dev_group_848.py`: pins and tables (T1).
- `renovate.json`, `tests/scripts/test_renovate_1359.py`: pin updates (T2).
- `skills/subagent-driven-development/scripts/*.py`, `probes/**`, `scripts/*.py`, `bench/*.py`, `bench/experiments/*.py`: annotations (T3-T20).
- `tests/**`: residual ty diagnostics and PYI024 (T21).
- `tests/scripts/test_ruff_check_1360.py`, `AGENTS.md`, `docs/testing.md`: the gate and the docs (T22).

```mermaid
flowchart LR
  T1["pins and tables"]
  T2["renovate config"]
  T3["guard judge annotations"]
  T4["run_tests annotations"]
  T5["fleet_io annotations"]
  T6["fleet annotations"]
  T7["trees and commit annotations"]
  T8["backlog run and ship annotations"]
  T9["backlog core annotations"]
  T10["testcmd, plan tools and predict annotations"]
  T11["fleet remote annotations"]
  T12["fleet state, placement and lead annotations"]
  T13["finish, dispatch and prime annotations"]
  T14["probes, metrics, pt_review and report annotations"]
  T15["herdr, worktree, accounts and guard files annotations"]
  T16["pool, telemetry, state and feedback annotations"]
  T17["incident, golden and findings annotations"]
  T18["orchestrator and edit tools annotations"]
  T19["small tools annotations"]
  T20["bench and scripts annotations"]
  T21["residual test diagnostics"]
  T22["ruff gate test and docs"]
  %% taskgraph
  T1 --> T3
  T1 --> T4
  T1 --> T5
  T1 --> T6
  T1 --> T7
  T1 --> T8
  T1 --> T9
  T1 --> T10
  T1 --> T11
  T1 --> T12
  T1 --> T13
  T1 --> T14
  T1 --> T15
  T1 --> T16
  T1 --> T17
  T1 --> T18
  T1 --> T19
  T1 --> T20
  T3 --> T21
  T4 --> T21
  T5 --> T21
  T6 --> T21
  T7 --> T21
  T8 --> T21
  T9 --> T21
  T10 --> T21
  T11 --> T21
  T12 --> T21
  T13 --> T21
  T14 --> T21
  T15 --> T21
  T16 --> T21
  T17 --> T21
  T18 --> T21
  T19 --> T21
  T20 --> T21
  T21 --> T22
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 canonical ty and ruff tables :t1, 0, 281s
  T3 guard judge annotations :t3, 281, 499s
  T21 residual test diagnostics :t21, 1159, 282s
  T22 ruff gate test and docs :t22, 1441, 326s
  section lane 2
  T2 renovate config :t2, 0, 278s
  T4 run_tests annotations :t4, 281, 494s
  section lane 3
  T5 fleet_io annotations :t5, 281, 462s
  T19 small tools annotations :t19, 743, 389s
  section lane 4
  T7 trees and commit annotations :t7, 281, 460s
  T18 orchestrator and edit tools annotati :t18, 741, 418s
  section lane 5
  T8 backlog run and ship annotations :t8, 281, 451s
  T15 herdr worktree accounts and guard fi :t15, 732, 426s
  section lane 6
  T6 fleet annotations :t6, 281, 446s
  T16 pool telemetry state and feedback an :t16, 727, 427s
  section lane 7
  T9 backlog core annotations :t9, 281, 441s
  T12 fleet state placement and lead annot :t12, 722, 427s
  section lane 8
  T14 probes metrics pt_review and report :t14, 281, 439s
  T11 fleet remote annotations :t11, 720, 428s
  section lane 9
  T10 testcmd plan tools and predict annot :t10, 281, 432s
  T20 bench and scripts annotations :t20, 713, 428s
  section lane 10
  T17 incident golden and findings annotat :t17, 281, 431s
  T13 finish dispatch and prime annotation :t13, 712, 431s
```

critical path: T1 → T3 → T21 → T22 (23.1 min) · peak width 10 · predicted build 29.4 min · predicted total ≈ 42.9 min (target ✗ 11.0)

## Config

**Probe entry:** none (configuration)
Review Focus: file (config keys valid for ty 1.0.0 and ruff 0.17.6), state (lockfile consistent).

### T1 canonical ty and ruff tables · Complexity 2 (O-1) · Est. context 30k
**Owns:** pyproject.toml, uv.lock, tests/scripts/test_pyproject_dev_group_848.py
**Covers:** 1
**Components:** 1
**LOC owned:** 70
**Tests:** fast cmd=uv run --group dev python -m pytest -q -p no:cacheprovider tests/scripts/test_pyproject_dev_group_848.py tests/scripts/test_layer_paths_892.py && uv run ty check --exit-zero tests/scripts/test_testcmd_counts_481.py && uv run ruff check --exit-zero skills/subagent-driven-development/scripts/guard_judge.py
**Model:** haiku
**Kind:** mechanical
**Review Focus:** `test_dev_group_pins_ruff_1360`: pyproject dev group holds `"ruff==0.17.6"`; uv.lock has package `ruff` version `0.17.6` and `ruff` in the root's `dev-dependencies.dev`. `test_ty_config_1356` (rewritten): `[tool.ty.rules]` equals exactly the four entries below, `analysis.return-type-inference == "always"`, the tests override's rule values are all `"ignore"` and its keys include `missing-type-argument` and `unsound-return`; the existing `kept` assertion stays. `test_ruff_config_1360`: `[tool.ruff.lint] select == ["ANN", "PYI"]`, `per-file-ignores["tests/**"]` contains `ANN`, `[tool.ruff] include` starts with `skills/**/*.py`, `extend-exclude` contains `bench/tasks`.
**Steps:** 1 add and rewrite the tests below in tests/scripts/test_pyproject_dev_group_848.py (keep every other test), 2 run the cmd: FAIL, 3 `uv add --group dev "ruff==0.17.6"`, 4 apply the config edits below to pyproject.toml verbatim, 5 run the cmd: PASS, 6 `git diff uv.lock` shows only the ruff package and its dev-dependency entries (requires-python and version 0.0.0 unchanged).
**Test code:**
```python
def test_dev_group_pins_ruff_1360():
    assert "ruff==0.17.6" in _toml("pyproject.toml")["dependency-groups"]["dev"]
    pkgs = {p["name"]: p for p in _toml("uv.lock")["package"]}
    assert pkgs["ruff"]["version"] == "0.17.6"
    assert "ruff" in {d["name"] for d in pkgs["superlite"]["dev-dependencies"]["dev"]}


def test_ty_config_1356():  # replaces the existing test; keep its environment, src, override include and `kept` assertions
    data = _toml("pyproject.toml")
    ty = data["tool"]["ty"]
    assert ty["environment"]["python-version"] == data["project"]["requires-python"].removeprefix(">=")
    assert ty["environment"]["python-platform"] == "all"
    assert ty["src"]["include"] == ["skills", "scripts", "tests", "bench"]
    assert ty["rules"] == {"dynamic-function-decorator-return": "error", "missing-type-argument": "error", "possibly-unresolved-reference": "warn", "unsound-return": "error"}  # the strict-like set (#1360)
    assert ty["analysis"]["return-type-inference"] == "always"
    (override,) = ty["overrides"]
    assert override["include"] == ["tests/**"]
    assert set(override["rules"].values()) == {"ignore"}
    assert {"missing-type-argument", "unsound-return"} <= set(override["rules"])
    kept = {"invalid-syntax", "missing-argument", "unknown-argument", "too-many-positional-arguments", "not-callable", "invalid-raise", "import-not-found", "unresolved-import", "unresolved-reference", "possibly-unresolved-reference", "not-iterable", "index-out-of-bounds"}
    assert not kept & set(override["rules"])


def test_ruff_config_1360():
    ruff = _toml("pyproject.toml")["tool"]["ruff"]
    assert ruff["lint"]["select"] == ["ANN", "PYI"]
    assert "ANN" in ruff["lint"]["per-file-ignores"]["tests/**"]
    assert ruff["include"][0] == "skills/**/*.py"
    assert "bench/tasks" in ruff["extend-exclude"]
    assert "format" not in ruff  # no format gate (#1360)
```
**Notes:** Config edits (verbatim): (a) `ruff==0.17.6` goes into the `dev` list (alphabetical, between `pytest-xdist` and `ty`; `uv add` places it); (b) after the `[tool.ty.environment]` block, before `[tool.ty.src]`, insert:
```toml
[tool.ty.rules]  # the strict-like set of the migration guide; tests relax theirs in the override below
dynamic-function-decorator-return = "error"
missing-type-argument = "error"
possibly-unresolved-reference = "warn"
unsound-return = "error"

[tool.ty.analysis]
return-type-inference = "always"
```
(c) append to the `[tool.ty.overrides.rules]` table (keep its seven rows) the two rows
`missing-type-argument = "ignore"  # helper signatures in tests stay untyped (dict, list, CompletedProcess without arguments)` and `unsound-return = "ignore"  # fakes and helpers return Any or parsed JSON`; (d) append at the end of the file:
```toml
[tool.ruff]
include = ["skills/**/*.py", "scripts/**/*.py", "tests/**/*.py", "bench/**/*.py"]
extend-exclude = [  # fixture trees, as in [tool.ty.src]
    "bench/tasks",
    "bench/reference",
    "bench/ladder10",
    "bench/hidden_tests",
    "tests/scripts/fixtures",
]

[tool.ruff.lint]
select = ["ANN", "PYI"]  # the canonical table's ANN and PYI families (#1360)

[tool.ruff.lint.per-file-ignores]
"tests/**" = [
    "ANN",  # tests: helpers and fakes stay untyped
    "PYI034",  # typing.Self needs Python 3.11, the lower bound is 3.10
]
```
If `uv add` rewrites other lines of pyproject.toml, restore them by hand. `uv run ruff check --show-files | grep -c .` must print no path under bench/tasks, bench/reference, bench/ladder10, bench/hidden_tests or tests/scripts/fixtures (report the output of the grep for those paths).

### T2 renovate config · Complexity 2 (O-1) · Est. context 25k
**Owns:** renovate.json, tests/scripts/test_renovate_1359.py
**Covers:** 2
**Components:** 1
**LOC owned:** 50
**Tests:** fast cmd=uv run --group dev python -m pytest -q -p no:cacheprovider tests/scripts/test_renovate_1359.py
**Model:** haiku
**Kind:** mechanical
**Review Focus:** `test_renovate_json_targets_the_dev_group_1359`: see the test code (a Renovate config naming no other manager).
**Steps:** 1 write the test, 2 run the cmd: FAIL, 3 write renovate.json, 4 run the cmd: PASS.
**Test code:**
```python
"""#1359: renovate.json lets Renovate move the dev-group pins (ty, ruff, pytest) and nothing else."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_renovate_json_targets_the_dev_group_1359():
    cfg = json.loads((ROOT / "renovate.json").read_text(encoding="utf-8"))
    assert cfg["extends"] == ["config:recommended"]
    assert cfg["enabledManagers"] == ["pep621"]
    (off, dev) = cfg["packageRules"]
    assert off["enabled"] is False and off["matchManagers"] == ["pep621"]
    assert dev["matchManagers"] == ["pep621"] and dev["matchDepTypes"] == ["dependency-groups"] and dev["enabled"] is True
    assert dev["rangeStrategy"] == "update-lockfile"
    assert "automerge" not in json.dumps(cfg)
```
**Notes:** renovate.json verbatim:
```json
{
  "$schema": "https://docs.renovatebot.com/renovate-schema.json",
  "extends": ["config:recommended"],
  "enabledManagers": ["pep621"],
  "packageRules": [
    {
      "description": "Only the dev group moves by Renovate; requires-python and other pep621 entries stay manual.",
      "matchManagers": ["pep621"],
      "enabled": false
    },
    {
      "description": "Dev tool pins (ty, ruff, pytest): an in-range release updates uv.lock only, a pinned release (ty, ruff) opens a PR that moves the pin.",
      "matchManagers": ["pep621"],
      "matchDepTypes": ["dependency-groups"],
      "enabled": true,
      "rangeStrategy": "update-lockfile"
    }
  ]
}
```
The test needs no `automerge` key; a lead may later turn it on.

## Annotations: guard and machine tools

**Probe entry:** none (annotation-only changes to existing scripts; ruff, ty and the existing suite cover them)
Review Focus: state (behaviour unchanged on every path), compat (Python 3.10, annotations lazy through `from __future__`).

### T3 guard judge annotations · Complexity 3 (O-1) · Est. context 75k
**Owns:** skills/subagent-driven-development/scripts/guard_judge.py, tests/scripts/test_typing_bugs_t3_1360.py
**Covers:** 3
**Components:** 2
**LOC owned:** 652
**Tests:** fast cmd=uv run ruff check skills/subagent-driven-development/scripts/guard_judge.py && uv run ty check skills/subagent-driven-development/scripts/guard_judge.py
**Model:** sonnet
**Kind:** design
**Consumes:** none (existing code)
**Produces:** none (annotations of existing functions)
**Review Focus:** `annotated_t3`: `uv run ruff check skills/subagent-driven-development/scripts/guard_judge.py` prints `All checks passed!` (before: 647 ANN findings) and `uv run ty check skills/subagent-driven-development/scripts/guard_judge.py` prints `All checks passed!` (before: 5 diagnostics) except listed residuals; `behaviour_kept_t3`: only signatures, imports and narrowing change, every changed line does on each path what it did before; `sl run_tests --affected --task T3` stays green.
**Steps:** 1 run the cmd: FAIL (the red run), 2 annotate and close diagnostics per the Global constraints, 3 cmd PASS, 4 `sl run_tests --affected --task T3` green, 5 report suppressions, bugs, residuals.
**Notes:** biggest file counts: guard_judge.py 652. Read the files in slices (function by function), not whole; scan call sites in the same package with `grep -rn` before choosing a parameter type.

### T15 herdr, worktree, accounts and guard files annotations · Complexity 3 (O-1) · Est. context 75k
**Owns:** skills/subagent-driven-development/scripts/herdr_client.py, skills/subagent-driven-development/scripts/worktree.py, skills/subagent-driven-development/scripts/accounts.py, skills/subagent-driven-development/scripts/guard_files.py, skills/subagent-driven-development/scripts/machine_load.py, tests/scripts/test_typing_bugs_t15_1360.py
**Covers:** 3
**Components:** 2
**LOC owned:** 403
**Tests:** fast cmd=uv run ruff check skills/subagent-driven-development/scripts/herdr_client.py skills/subagent-driven-development/scripts/worktree.py skills/subagent-driven-development/scripts/accounts.py skills/subagent-driven-development/scripts/guard_files.py skills/subagent-driven-development/scripts/machine_load.py && uv run ty check skills/subagent-driven-development/scripts/herdr_client.py skills/subagent-driven-development/scripts/worktree.py skills/subagent-driven-development/scripts/accounts.py skills/subagent-driven-development/scripts/guard_files.py skills/subagent-driven-development/scripts/machine_load.py
**Model:** sonnet
**Kind:** design
**Consumes:** none (existing code)
**Produces:** none (annotations of existing functions)
**Review Focus:** `annotated_t15`: `uv run ruff check skills/subagent-driven-development/scripts/herdr_client.py skills/subagent-driven-development/scripts/worktree.py skills/subagent-driven-development/scripts/accounts.py skills/subagent-driven-development/scripts/guard_files.py skills/subagent-driven-development/scripts/machine_load.py` prints `All checks passed!` (before: 368 ANN findings) and `uv run ty check skills/subagent-driven-development/scripts/herdr_client.py skills/subagent-driven-development/scripts/worktree.py skills/subagent-driven-development/scripts/accounts.py skills/subagent-driven-development/scripts/guard_files.py skills/subagent-driven-development/scripts/machine_load.py` prints `All checks passed!` (before: 35 diagnostics) except listed residuals; `behaviour_kept_t15`: only signatures, imports and narrowing change, every changed line does on each path what it did before; `sl run_tests --affected --task T15` stays green.
**Steps:** 1 run the cmd: FAIL (the red run), 2 annotate and close diagnostics per the Global constraints, 3 cmd PASS, 4 `sl run_tests --affected --task T15` green, 5 report suppressions, bugs, residuals.
**Notes:** biggest file counts: herdr_client.py 90, worktree.py 87, accounts.py 85, guard_files.py 72. Read the files in slices (function by function), not whole; scan call sites in the same package with `grep -rn` before choosing a parameter type.

## Annotations: run_tests, trees and commit

**Probe entry:** none (annotation-only changes to existing scripts; ruff, ty and the existing suite cover them)
Review Focus: state (behaviour unchanged on every path), compat (Python 3.10, annotations lazy through `from __future__`).

### T4 run_tests annotations · Complexity 3 (O-1) · Est. context 75k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_typing_bugs_t4_1360.py
**Covers:** 3
**Components:** 2
**LOC owned:** 636
**Tests:** fast cmd=uv run ruff check skills/subagent-driven-development/scripts/run_tests.py && uv run ty check skills/subagent-driven-development/scripts/run_tests.py
**Model:** sonnet
**Kind:** design
**Consumes:** none (existing code)
**Produces:** none (annotations of existing functions)
**Review Focus:** `annotated_t4`: `uv run ruff check skills/subagent-driven-development/scripts/run_tests.py` prints `All checks passed!` (before: 592 ANN findings) and `uv run ty check skills/subagent-driven-development/scripts/run_tests.py` prints `All checks passed!` (before: 44 diagnostics) except listed residuals; `behaviour_kept_t4`: only signatures, imports and narrowing change, every changed line does on each path what it did before; `sl run_tests --affected --task T4` stays green.
**Steps:** 1 run the cmd: FAIL (the red run), 2 annotate and close diagnostics per the Global constraints, 3 cmd PASS, 4 `sl run_tests --affected --task T4` green, 5 report suppressions, bugs, residuals.
**Notes:** biggest file counts: run_tests.py 636. Read the files in slices (function by function), not whole; scan call sites in the same package with `grep -rn` before choosing a parameter type.

### T7 trees and commit annotations · Complexity 3 (O-1) · Est. context 75k
**Owns:** skills/subagent-driven-development/scripts/trees.py, skills/subagent-driven-development/scripts/commit_task.py, skills/subagent-driven-development/scripts/autocommit.py, tests/scripts/test_typing_bugs_t7_1360.py
**Covers:** 3
**Components:** 2
**LOC owned:** 520
**Tests:** fast cmd=uv run ruff check skills/subagent-driven-development/scripts/trees.py skills/subagent-driven-development/scripts/commit_task.py skills/subagent-driven-development/scripts/autocommit.py && uv run ty check skills/subagent-driven-development/scripts/trees.py skills/subagent-driven-development/scripts/commit_task.py skills/subagent-driven-development/scripts/autocommit.py
**Model:** sonnet
**Kind:** design
**Consumes:** none (existing code)
**Produces:** none (annotations of existing functions)
**Review Focus:** `annotated_t7`: `uv run ruff check skills/subagent-driven-development/scripts/trees.py skills/subagent-driven-development/scripts/commit_task.py skills/subagent-driven-development/scripts/autocommit.py` prints `All checks passed!` (before: 493 ANN findings) and `uv run ty check skills/subagent-driven-development/scripts/trees.py skills/subagent-driven-development/scripts/commit_task.py skills/subagent-driven-development/scripts/autocommit.py` prints `All checks passed!` (before: 27 diagnostics) except listed residuals; `behaviour_kept_t7`: only signatures, imports and narrowing change, every changed line does on each path what it did before; `sl run_tests --affected --task T7` stays green.
**Steps:** 1 run the cmd: FAIL (the red run), 2 annotate and close diagnostics per the Global constraints, 3 cmd PASS, 4 `sl run_tests --affected --task T7` green, 5 report suppressions, bugs, residuals.
**Notes:** biggest file counts: trees.py 196, commit_task.py 184, autocommit.py 140. Read the files in slices (function by function), not whole; scan call sites in the same package with `grep -rn` before choosing a parameter type.

## Annotations: fleet

**Probe entry:** none (annotation-only changes to existing scripts; ruff, ty and the existing suite cover them)
Review Focus: state (behaviour unchanged on every path), compat (Python 3.10, annotations lazy through `from __future__`).

### T5 fleet_io annotations · Complexity 3 (O-1) · Est. context 75k
**Owns:** skills/subagent-driven-development/scripts/fleet_io.py, tests/scripts/test_typing_bugs_t5_1360.py
**Covers:** 3
**Components:** 2
**LOC owned:** 526
**Tests:** fast cmd=uv run ruff check skills/subagent-driven-development/scripts/fleet_io.py && uv run ty check skills/subagent-driven-development/scripts/fleet_io.py
**Model:** sonnet
**Kind:** design
**Consumes:** none (existing code)
**Produces:** none (annotations of existing functions)
**Review Focus:** `annotated_t5`: `uv run ruff check skills/subagent-driven-development/scripts/fleet_io.py` prints `All checks passed!` (before: 458 ANN findings) and `uv run ty check skills/subagent-driven-development/scripts/fleet_io.py` prints `All checks passed!` (before: 68 diagnostics) except listed residuals; `behaviour_kept_t5`: only signatures, imports and narrowing change, every changed line does on each path what it did before; `sl run_tests --affected --task T5` stays green.
**Steps:** 1 run the cmd: FAIL (the red run), 2 annotate and close diagnostics per the Global constraints, 3 cmd PASS, 4 `sl run_tests --affected --task T5` green, 5 report suppressions, bugs, residuals.
**Notes:** biggest file counts: fleet_io.py 526. Read the files in slices (function by function), not whole; scan call sites in the same package with `grep -rn` before choosing a parameter type.

### T6 fleet annotations · Complexity 3 (O-1) · Est. context 75k
**Owns:** skills/subagent-driven-development/scripts/fleet.py, tests/scripts/test_typing_bugs_t6_1360.py
**Covers:** 3
**Components:** 2
**LOC owned:** 470
**Tests:** fast cmd=uv run ruff check skills/subagent-driven-development/scripts/fleet.py && uv run ty check skills/subagent-driven-development/scripts/fleet.py
**Model:** sonnet
**Kind:** design
**Consumes:** none (existing code)
**Produces:** none (annotations of existing functions)
**Review Focus:** `annotated_t6`: `uv run ruff check skills/subagent-driven-development/scripts/fleet.py` prints `All checks passed!` (before: 378 ANN findings) and `uv run ty check skills/subagent-driven-development/scripts/fleet.py` prints `All checks passed!` (before: 92 diagnostics) except listed residuals; `behaviour_kept_t6`: only signatures, imports and narrowing change, every changed line does on each path what it did before; `sl run_tests --affected --task T6` stays green.
**Steps:** 1 run the cmd: FAIL (the red run), 2 annotate and close diagnostics per the Global constraints, 3 cmd PASS, 4 `sl run_tests --affected --task T6` green, 5 report suppressions, bugs, residuals.
**Notes:** biggest file counts: fleet.py 470. Read the files in slices (function by function), not whole; scan call sites in the same package with `grep -rn` before choosing a parameter type.

### T11 fleet remote annotations · Complexity 3 (O-1) · Est. context 75k
**Owns:** skills/subagent-driven-development/scripts/fleet_remote_worker.py, skills/subagent-driven-development/scripts/fleet_remote_collect.py, skills/subagent-driven-development/scripts/fleet_remote.py, skills/subagent-driven-development/scripts/remote_apply.py, skills/subagent-driven-development/scripts/fleet_remote_account.py, skills/subagent-driven-development/scripts/fleet_layer.py, tests/scripts/test_typing_bugs_t11_1360.py
**Covers:** 3
**Components:** 2
**LOC owned:** 408
**Tests:** fast cmd=uv run ruff check skills/subagent-driven-development/scripts/fleet_remote_worker.py skills/subagent-driven-development/scripts/fleet_remote_collect.py skills/subagent-driven-development/scripts/fleet_remote.py skills/subagent-driven-development/scripts/remote_apply.py skills/subagent-driven-development/scripts/fleet_remote_account.py skills/subagent-driven-development/scripts/fleet_layer.py && uv run ty check skills/subagent-driven-development/scripts/fleet_remote_worker.py skills/subagent-driven-development/scripts/fleet_remote_collect.py skills/subagent-driven-development/scripts/fleet_remote.py skills/subagent-driven-development/scripts/remote_apply.py skills/subagent-driven-development/scripts/fleet_remote_account.py skills/subagent-driven-development/scripts/fleet_layer.py
**Model:** sonnet
**Kind:** design
**Consumes:** none (existing code)
**Produces:** none (annotations of existing functions)
**Review Focus:** `annotated_t11`: `uv run ruff check skills/subagent-driven-development/scripts/fleet_remote_worker.py skills/subagent-driven-development/scripts/fleet_remote_collect.py skills/subagent-driven-development/scripts/fleet_remote.py skills/subagent-driven-development/scripts/remote_apply.py skills/subagent-driven-development/scripts/fleet_remote_account.py skills/subagent-driven-development/scripts/fleet_layer.py` prints `All checks passed!` (before: 354 ANN findings) and `uv run ty check skills/subagent-driven-development/scripts/fleet_remote_worker.py skills/subagent-driven-development/scripts/fleet_remote_collect.py skills/subagent-driven-development/scripts/fleet_remote.py skills/subagent-driven-development/scripts/remote_apply.py skills/subagent-driven-development/scripts/fleet_remote_account.py skills/subagent-driven-development/scripts/fleet_layer.py` prints `All checks passed!` (before: 54 diagnostics) except listed residuals; `behaviour_kept_t11`: only signatures, imports and narrowing change, every changed line does on each path what it did before; `sl run_tests --affected --task T11` stays green.
**Steps:** 1 run the cmd: FAIL (the red run), 2 annotate and close diagnostics per the Global constraints, 3 cmd PASS, 4 `sl run_tests --affected --task T11` green, 5 report suppressions, bugs, residuals.
**Notes:** biggest file counts: fleet_remote_worker.py 192, fleet_remote_collect.py 61, fleet_remote.py 59, remote_apply.py 58. Read the files in slices (function by function), not whole; scan call sites in the same package with `grep -rn` before choosing a parameter type.

### T12 fleet state, placement and lead annotations · Complexity 3 (O-1) · Est. context 75k
**Owns:** skills/subagent-driven-development/scripts/fleet_state.py, skills/subagent-driven-development/scripts/fleet_placement.py, skills/subagent-driven-development/scripts/fleet_lead.py, skills/subagent-driven-development/scripts/fleet_restore.py, tests/scripts/test_typing_bugs_t12_1360.py
**Covers:** 3
**Components:** 2
**LOC owned:** 406
**Tests:** fast cmd=uv run ruff check skills/subagent-driven-development/scripts/fleet_state.py skills/subagent-driven-development/scripts/fleet_placement.py skills/subagent-driven-development/scripts/fleet_lead.py skills/subagent-driven-development/scripts/fleet_restore.py && uv run ty check skills/subagent-driven-development/scripts/fleet_state.py skills/subagent-driven-development/scripts/fleet_placement.py skills/subagent-driven-development/scripts/fleet_lead.py skills/subagent-driven-development/scripts/fleet_restore.py
**Model:** sonnet
**Kind:** design
**Consumes:** none (existing code)
**Produces:** none (annotations of existing functions)
**Review Focus:** `annotated_t12`: `uv run ruff check skills/subagent-driven-development/scripts/fleet_state.py skills/subagent-driven-development/scripts/fleet_placement.py skills/subagent-driven-development/scripts/fleet_lead.py skills/subagent-driven-development/scripts/fleet_restore.py` prints `All checks passed!` (before: 375 ANN findings) and `uv run ty check skills/subagent-driven-development/scripts/fleet_state.py skills/subagent-driven-development/scripts/fleet_placement.py skills/subagent-driven-development/scripts/fleet_lead.py skills/subagent-driven-development/scripts/fleet_restore.py` prints `All checks passed!` (before: 31 diagnostics) except listed residuals; `behaviour_kept_t12`: only signatures, imports and narrowing change, every changed line does on each path what it did before; `sl run_tests --affected --task T12` stays green.
**Steps:** 1 run the cmd: FAIL (the red run), 2 annotate and close diagnostics per the Global constraints, 3 cmd PASS, 4 `sl run_tests --affected --task T12` green, 5 report suppressions, bugs, residuals.
**Notes:** biggest file counts: fleet_state.py 141, fleet_placement.py 97, fleet_lead.py 92, fleet_restore.py 76. Read the files in slices (function by function), not whole; scan call sites in the same package with `grep -rn` before choosing a parameter type.

## Annotations: backlog

**Probe entry:** none (annotation-only changes to existing scripts; ruff, ty and the existing suite cover them)
Review Focus: state (behaviour unchanged on every path), compat (Python 3.10, annotations lazy through `from __future__`).

### T8 backlog run and ship annotations · Complexity 3 (O-1) · Est. context 75k
**Owns:** skills/subagent-driven-development/scripts/backlog_run.py, skills/subagent-driven-development/scripts/backlog_ship.py, skills/subagent-driven-development/scripts/backlog_state.py, skills/subagent-driven-development/scripts/backlog_checks.py, tests/scripts/test_typing_bugs_t8_1360.py
**Covers:** 3
**Components:** 2
**LOC owned:** 488
**Tests:** fast cmd=uv run ruff check skills/subagent-driven-development/scripts/backlog_run.py skills/subagent-driven-development/scripts/backlog_ship.py skills/subagent-driven-development/scripts/backlog_state.py skills/subagent-driven-development/scripts/backlog_checks.py && uv run ty check skills/subagent-driven-development/scripts/backlog_run.py skills/subagent-driven-development/scripts/backlog_ship.py skills/subagent-driven-development/scripts/backlog_state.py skills/subagent-driven-development/scripts/backlog_checks.py
**Model:** sonnet
**Kind:** design
**Consumes:** none (existing code)
**Produces:** none (annotations of existing functions)
**Review Focus:** `annotated_t8`: `uv run ruff check skills/subagent-driven-development/scripts/backlog_run.py skills/subagent-driven-development/scripts/backlog_ship.py skills/subagent-driven-development/scripts/backlog_state.py skills/subagent-driven-development/scripts/backlog_checks.py` prints `All checks passed!` (before: 284 ANN findings) and `uv run ty check skills/subagent-driven-development/scripts/backlog_run.py skills/subagent-driven-development/scripts/backlog_ship.py skills/subagent-driven-development/scripts/backlog_state.py skills/subagent-driven-development/scripts/backlog_checks.py` prints `All checks passed!` (before: 204 diagnostics) except listed residuals; `behaviour_kept_t8`: only signatures, imports and narrowing change, every changed line does on each path what it did before; `sl run_tests --affected --task T8` stays green.
**Steps:** 1 run the cmd: FAIL (the red run), 2 annotate and close diagnostics per the Global constraints, 3 cmd PASS, 4 `sl run_tests --affected --task T8` green, 5 report suppressions, bugs, residuals.
**Notes:** biggest file counts: backlog_run.py 187, backlog_ship.py 160, backlog_state.py 72, backlog_checks.py 69. Read the files in slices (function by function), not whole; scan call sites in the same package with `grep -rn` before choosing a parameter type.

### T9 backlog core annotations · Complexity 3 (O-1) · Est. context 75k
**Owns:** skills/subagent-driven-development/scripts/backlog.py, skills/subagent-driven-development/scripts/backlog_brief.py, skills/subagent-driven-development/scripts/backlog_cap.py, skills/subagent-driven-development/scripts/backlog_intake.py, skills/subagent-driven-development/scripts/backlog_in_progress.py, skills/subagent-driven-development/scripts/backlog_undo.py, skills/subagent-driven-development/scripts/backlog_tracker.py, skills/subagent-driven-development/scripts/backlog_answer.py, skills/subagent-driven-development/scripts/backlog_followups.py, skills/subagent-driven-development/scripts/batch_cost.py, skills/subagent-driven-development/scripts/batch_grade.py, skills/subagent-driven-development/scripts/batch_waits.py, tests/scripts/test_typing_bugs_t9_1360.py
**Covers:** 3
**Components:** 2
**LOC owned:** 453
**Tests:** fast cmd=uv run ruff check skills/subagent-driven-development/scripts/backlog.py skills/subagent-driven-development/scripts/backlog_brief.py skills/subagent-driven-development/scripts/backlog_cap.py skills/subagent-driven-development/scripts/backlog_intake.py skills/subagent-driven-development/scripts/backlog_in_progress.py skills/subagent-driven-development/scripts/backlog_undo.py skills/subagent-driven-development/scripts/backlog_tracker.py skills/subagent-driven-development/scripts/backlog_answer.py skills/subagent-driven-development/scripts/backlog_followups.py skills/subagent-driven-development/scripts/batch_cost.py skills/subagent-driven-development/scripts/batch_grade.py skills/subagent-driven-development/scripts/batch_waits.py && uv run ty check skills/subagent-driven-development/scripts/backlog.py skills/subagent-driven-development/scripts/backlog_brief.py skills/subagent-driven-development/scripts/backlog_cap.py skills/subagent-driven-development/scripts/backlog_intake.py skills/subagent-driven-development/scripts/backlog_in_progress.py skills/subagent-driven-development/scripts/backlog_undo.py skills/subagent-driven-development/scripts/backlog_tracker.py skills/subagent-driven-development/scripts/backlog_answer.py skills/subagent-driven-development/scripts/backlog_followups.py skills/subagent-driven-development/scripts/batch_cost.py skills/subagent-driven-development/scripts/batch_grade.py skills/subagent-driven-development/scripts/batch_waits.py
**Model:** sonnet
**Kind:** design
**Consumes:** none (existing code)
**Produces:** none (annotations of existing functions)
**Review Focus:** `annotated_t9`: `uv run ruff check skills/subagent-driven-development/scripts/backlog.py skills/subagent-driven-development/scripts/backlog_brief.py skills/subagent-driven-development/scripts/backlog_cap.py skills/subagent-driven-development/scripts/backlog_intake.py skills/subagent-driven-development/scripts/backlog_in_progress.py skills/subagent-driven-development/scripts/backlog_undo.py skills/subagent-driven-development/scripts/backlog_tracker.py skills/subagent-driven-development/scripts/backlog_answer.py skills/subagent-driven-development/scripts/backlog_followups.py skills/subagent-driven-development/scripts/batch_cost.py skills/subagent-driven-development/scripts/batch_grade.py skills/subagent-driven-development/scripts/batch_waits.py` prints `All checks passed!` (before: 231 ANN findings) and `uv run ty check skills/subagent-driven-development/scripts/backlog.py skills/subagent-driven-development/scripts/backlog_brief.py skills/subagent-driven-development/scripts/backlog_cap.py skills/subagent-driven-development/scripts/backlog_intake.py skills/subagent-driven-development/scripts/backlog_in_progress.py skills/subagent-driven-development/scripts/backlog_undo.py skills/subagent-driven-development/scripts/backlog_tracker.py skills/subagent-driven-development/scripts/backlog_answer.py skills/subagent-driven-development/scripts/backlog_followups.py skills/subagent-driven-development/scripts/batch_cost.py skills/subagent-driven-development/scripts/batch_grade.py skills/subagent-driven-development/scripts/batch_waits.py` prints `All checks passed!` (before: 222 diagnostics) except listed residuals; `behaviour_kept_t9`: only signatures, imports and narrowing change, every changed line does on each path what it did before; `sl run_tests --affected --task T9` stays green.
**Steps:** 1 run the cmd: FAIL (the red run), 2 annotate and close diagnostics per the Global constraints, 3 cmd PASS, 4 `sl run_tests --affected --task T9` green, 5 report suppressions, bugs, residuals.
**Notes:** biggest file counts: backlog.py 165, backlog_brief.py 69, backlog_cap.py 42, batch_cost.py 39. Read the files in slices (function by function), not whole; scan call sites in the same package with `grep -rn` before choosing a parameter type.

## Annotations: plan tools, testcmd, finish

**Probe entry:** none (annotation-only changes to existing scripts; ruff, ty and the existing suite cover them)
Review Focus: state (behaviour unchanged on every path), compat (Python 3.10, annotations lazy through `from __future__`).

### T10 testcmd, plan tools and predict annotations · Complexity 3 (O-1) · Est. context 75k
**Owns:** skills/subagent-driven-development/scripts/testcmd.py, skills/subagent-driven-development/scripts/plan_tools.py, skills/subagent-driven-development/scripts/predict.py, skills/subagent-driven-development/scripts/predict_live.py, tests/scripts/test_typing_bugs_t10_1360.py
**Covers:** 3
**Components:** 2
**LOC owned:** 424
**Tests:** fast cmd=uv run ruff check skills/subagent-driven-development/scripts/testcmd.py skills/subagent-driven-development/scripts/plan_tools.py skills/subagent-driven-development/scripts/predict.py skills/subagent-driven-development/scripts/predict_live.py && uv run ty check skills/subagent-driven-development/scripts/testcmd.py skills/subagent-driven-development/scripts/plan_tools.py skills/subagent-driven-development/scripts/predict.py skills/subagent-driven-development/scripts/predict_live.py
**Model:** sonnet
**Kind:** design
**Consumes:** none (existing code)
**Produces:** none (annotations of existing functions)
**Review Focus:** `annotated_t10`: `uv run ruff check skills/subagent-driven-development/scripts/testcmd.py skills/subagent-driven-development/scripts/plan_tools.py skills/subagent-driven-development/scripts/predict.py skills/subagent-driven-development/scripts/predict_live.py` prints `All checks passed!` (before: 148 ANN findings) and `uv run ty check skills/subagent-driven-development/scripts/testcmd.py skills/subagent-driven-development/scripts/plan_tools.py skills/subagent-driven-development/scripts/predict.py skills/subagent-driven-development/scripts/predict_live.py` prints `All checks passed!` (before: 276 diagnostics) except listed residuals; `behaviour_kept_t10`: only signatures, imports and narrowing change, every changed line does on each path what it did before; `sl run_tests --affected --task T10` stays green.
**Steps:** 1 run the cmd: FAIL (the red run), 2 annotate and close diagnostics per the Global constraints, 3 cmd PASS, 4 `sl run_tests --affected --task T10` green, 5 report suppressions, bugs, residuals.
**Notes:** biggest file counts: testcmd.py 147, plan_tools.py 146, predict.py 117, predict_live.py 14. Read the files in slices (function by function), not whole; scan call sites in the same package with `grep -rn` before choosing a parameter type.

### T13 finish, dispatch and prime annotations · Complexity 3 (O-1) · Est. context 75k
**Owns:** skills/subagent-driven-development/scripts/finish.py, skills/subagent-driven-development/scripts/next_tasks.py, skills/subagent-driven-development/scripts/dispatch.py, skills/subagent-driven-development/scripts/build_prime.py, skills/subagent-driven-development/scripts/wave0.py, tests/scripts/test_typing_bugs_t13_1360.py
**Covers:** 3
**Components:** 2
**LOC owned:** 419
**Tests:** fast cmd=uv run ruff check skills/subagent-driven-development/scripts/finish.py skills/subagent-driven-development/scripts/next_tasks.py skills/subagent-driven-development/scripts/dispatch.py skills/subagent-driven-development/scripts/build_prime.py skills/subagent-driven-development/scripts/wave0.py && uv run ty check skills/subagent-driven-development/scripts/finish.py skills/subagent-driven-development/scripts/next_tasks.py skills/subagent-driven-development/scripts/dispatch.py skills/subagent-driven-development/scripts/build_prime.py skills/subagent-driven-development/scripts/wave0.py
**Model:** sonnet
**Kind:** design
**Consumes:** none (existing code)
**Produces:** none (annotations of existing functions)
**Review Focus:** `annotated_t13`: `uv run ruff check skills/subagent-driven-development/scripts/finish.py skills/subagent-driven-development/scripts/next_tasks.py skills/subagent-driven-development/scripts/dispatch.py skills/subagent-driven-development/scripts/build_prime.py skills/subagent-driven-development/scripts/wave0.py` prints `All checks passed!` (before: 398 ANN findings) and `uv run ty check skills/subagent-driven-development/scripts/finish.py skills/subagent-driven-development/scripts/next_tasks.py skills/subagent-driven-development/scripts/dispatch.py skills/subagent-driven-development/scripts/build_prime.py skills/subagent-driven-development/scripts/wave0.py` prints `All checks passed!` (before: 21 diagnostics) except listed residuals; `behaviour_kept_t13`: only signatures, imports and narrowing change, every changed line does on each path what it did before; `sl run_tests --affected --task T13` stays green.
**Steps:** 1 run the cmd: FAIL (the red run), 2 annotate and close diagnostics per the Global constraints, 3 cmd PASS, 4 `sl run_tests --affected --task T13` green, 5 report suppressions, bugs, residuals.
**Notes:** biggest file counts: finish.py 132, next_tasks.py 105, dispatch.py 91, build_prime.py 65. Read the files in slices (function by function), not whole; scan call sites in the same package with `grep -rn` before choosing a parameter type.

## Annotations: probes, metrics and findings

**Probe entry:** none (annotation-only changes to existing scripts; ruff, ty and the existing suite cover them)
Review Focus: state (behaviour unchanged on every path), compat (Python 3.10, annotations lazy through `from __future__`).

### T14 probes, metrics, pt_review and report annotations · Complexity 3 (O-1) · Est. context 75k
**Owns:** skills/subagent-driven-development/probes/probe_run.py, skills/subagent-driven-development/probes/adapter_template.py, skills/subagent-driven-development/probes/dismiss.py, skills/subagent-driven-development/probes/pack/_common.py, skills/subagent-driven-development/probes/pack/file.py, skills/subagent-driven-development/probes/pack/state.py, skills/subagent-driven-development/probes/pack/protocol.py, skills/subagent-driven-development/scripts/metrics.py, skills/subagent-driven-development/scripts/pt_review.py, skills/subagent-driven-development/scripts/report.py, tests/scripts/test_typing_bugs_t14_1360.py
**Covers:** 3
**Components:** 2
**LOC owned:** 446
**Tests:** fast cmd=uv run ruff check skills/subagent-driven-development/probes/probe_run.py skills/subagent-driven-development/probes/adapter_template.py skills/subagent-driven-development/probes/dismiss.py skills/subagent-driven-development/probes/pack/_common.py skills/subagent-driven-development/probes/pack/file.py skills/subagent-driven-development/probes/pack/state.py skills/subagent-driven-development/probes/pack/protocol.py skills/subagent-driven-development/scripts/metrics.py skills/subagent-driven-development/scripts/pt_review.py skills/subagent-driven-development/scripts/report.py && uv run ty check skills/subagent-driven-development/probes/probe_run.py skills/subagent-driven-development/probes/adapter_template.py skills/subagent-driven-development/probes/dismiss.py skills/subagent-driven-development/probes/pack/_common.py skills/subagent-driven-development/probes/pack/file.py skills/subagent-driven-development/probes/pack/state.py skills/subagent-driven-development/probes/pack/protocol.py skills/subagent-driven-development/scripts/metrics.py skills/subagent-driven-development/scripts/pt_review.py skills/subagent-driven-development/scripts/report.py
**Model:** sonnet
**Kind:** design
**Consumes:** none (existing code)
**Produces:** none (annotations of existing functions)
**Review Focus:** `annotated_t14`: `uv run ruff check skills/subagent-driven-development/probes/probe_run.py skills/subagent-driven-development/probes/adapter_template.py skills/subagent-driven-development/probes/dismiss.py skills/subagent-driven-development/probes/pack/_common.py skills/subagent-driven-development/probes/pack/file.py skills/subagent-driven-development/probes/pack/state.py skills/subagent-driven-development/probes/pack/protocol.py skills/subagent-driven-development/scripts/metrics.py skills/subagent-driven-development/scripts/pt_review.py skills/subagent-driven-development/scripts/report.py` prints `All checks passed!` (before: 225 ANN findings) and `uv run ty check skills/subagent-driven-development/probes/probe_run.py skills/subagent-driven-development/probes/adapter_template.py skills/subagent-driven-development/probes/dismiss.py skills/subagent-driven-development/probes/pack/_common.py skills/subagent-driven-development/probes/pack/file.py skills/subagent-driven-development/probes/pack/state.py skills/subagent-driven-development/probes/pack/protocol.py skills/subagent-driven-development/scripts/metrics.py skills/subagent-driven-development/scripts/pt_review.py skills/subagent-driven-development/scripts/report.py` prints `All checks passed!` (before: 221 diagnostics) except listed residuals; `behaviour_kept_t14`: only signatures, imports and narrowing change, every changed line does on each path what it did before; `sl run_tests --affected --task T14` stays green.
**Steps:** 1 run the cmd: FAIL (the red run), 2 annotate and close diagnostics per the Global constraints, 3 cmd PASS, 4 `sl run_tests --affected --task T14` green, 5 report suppressions, bugs, residuals.
**Notes:** biggest file counts: probe_run.py 102, metrics.py 95, pt_review.py 94, report.py 83. Read the files in slices (function by function), not whole; scan call sites in the same package with `grep -rn` before choosing a parameter type.

### T16 pool, telemetry, state and feedback annotations · Complexity 3 (O-1) · Est. context 75k
**Owns:** skills/subagent-driven-development/scripts/pool.py, skills/subagent-driven-development/scripts/telemetry.py, skills/subagent-driven-development/scripts/state.py, skills/subagent-driven-development/scripts/guard_tools.py, skills/subagent-driven-development/scripts/feedback.py, skills/subagent-driven-development/scripts/_pyrun.py, skills/subagent-driven-development/scripts/routing.py, tests/scripts/test_typing_bugs_t16_1360.py
**Covers:** 3
**Components:** 2
**LOC owned:** 405
**Tests:** fast cmd=uv run ruff check skills/subagent-driven-development/scripts/pool.py skills/subagent-driven-development/scripts/telemetry.py skills/subagent-driven-development/scripts/state.py skills/subagent-driven-development/scripts/guard_tools.py skills/subagent-driven-development/scripts/feedback.py skills/subagent-driven-development/scripts/_pyrun.py skills/subagent-driven-development/scripts/routing.py && uv run ty check skills/subagent-driven-development/scripts/pool.py skills/subagent-driven-development/scripts/telemetry.py skills/subagent-driven-development/scripts/state.py skills/subagent-driven-development/scripts/guard_tools.py skills/subagent-driven-development/scripts/feedback.py skills/subagent-driven-development/scripts/_pyrun.py skills/subagent-driven-development/scripts/routing.py
**Model:** sonnet
**Kind:** design
**Consumes:** none (existing code)
**Produces:** none (annotations of existing functions)
**Review Focus:** `annotated_t16`: `uv run ruff check skills/subagent-driven-development/scripts/pool.py skills/subagent-driven-development/scripts/telemetry.py skills/subagent-driven-development/scripts/state.py skills/subagent-driven-development/scripts/guard_tools.py skills/subagent-driven-development/scripts/feedback.py skills/subagent-driven-development/scripts/_pyrun.py skills/subagent-driven-development/scripts/routing.py` prints `All checks passed!` (before: 296 ANN findings) and `uv run ty check skills/subagent-driven-development/scripts/pool.py skills/subagent-driven-development/scripts/telemetry.py skills/subagent-driven-development/scripts/state.py skills/subagent-driven-development/scripts/guard_tools.py skills/subagent-driven-development/scripts/feedback.py skills/subagent-driven-development/scripts/_pyrun.py skills/subagent-driven-development/scripts/routing.py` prints `All checks passed!` (before: 109 diagnostics) except listed residuals; `behaviour_kept_t16`: only signatures, imports and narrowing change, every changed line does on each path what it did before; `sl run_tests --affected --task T16` stays green.
**Steps:** 1 run the cmd: FAIL (the red run), 2 annotate and close diagnostics per the Global constraints, 3 cmd PASS, 4 `sl run_tests --affected --task T16` green, 5 report suppressions, bugs, residuals.
**Notes:** biggest file counts: pool.py 68, telemetry.py 62, state.py 61, guard_tools.py 58. Read the files in slices (function by function), not whole; scan call sites in the same package with `grep -rn` before choosing a parameter type.

### T17 incident, golden and findings annotations · Complexity 3 (O-1) · Est. context 75k
**Owns:** skills/subagent-driven-development/scripts/incident.py, skills/subagent-driven-development/scripts/pyroots.py, skills/subagent-driven-development/scripts/golden.py, skills/subagent-driven-development/scripts/findings.py, skills/subagent-driven-development/scripts/history.py, skills/subagent-driven-development/scripts/telemetry_export.py, skills/subagent-driven-development/scripts/shape.py, skills/subagent-driven-development/scripts/mutate.py, skills/subagent-driven-development/scripts/experiment.py, skills/subagent-driven-development/scripts/status.py, tests/scripts/test_typing_bugs_t17_1360.py
**Covers:** 3
**Components:** 2
**LOC owned:** 421
**Tests:** fast cmd=uv run ruff check skills/subagent-driven-development/scripts/incident.py skills/subagent-driven-development/scripts/pyroots.py skills/subagent-driven-development/scripts/golden.py skills/subagent-driven-development/scripts/findings.py skills/subagent-driven-development/scripts/history.py skills/subagent-driven-development/scripts/telemetry_export.py skills/subagent-driven-development/scripts/shape.py skills/subagent-driven-development/scripts/mutate.py skills/subagent-driven-development/scripts/experiment.py skills/subagent-driven-development/scripts/status.py && uv run ty check skills/subagent-driven-development/scripts/incident.py skills/subagent-driven-development/scripts/pyroots.py skills/subagent-driven-development/scripts/golden.py skills/subagent-driven-development/scripts/findings.py skills/subagent-driven-development/scripts/history.py skills/subagent-driven-development/scripts/telemetry_export.py skills/subagent-driven-development/scripts/shape.py skills/subagent-driven-development/scripts/mutate.py skills/subagent-driven-development/scripts/experiment.py skills/subagent-driven-development/scripts/status.py
**Model:** sonnet
**Kind:** design
**Consumes:** none (existing code)
**Produces:** none (annotations of existing functions)
**Review Focus:** `annotated_t17`: `uv run ruff check skills/subagent-driven-development/scripts/incident.py skills/subagent-driven-development/scripts/pyroots.py skills/subagent-driven-development/scripts/golden.py skills/subagent-driven-development/scripts/findings.py skills/subagent-driven-development/scripts/history.py skills/subagent-driven-development/scripts/telemetry_export.py skills/subagent-driven-development/scripts/shape.py skills/subagent-driven-development/scripts/mutate.py skills/subagent-driven-development/scripts/experiment.py skills/subagent-driven-development/scripts/status.py` prints `All checks passed!` (before: 289 ANN findings) and `uv run ty check skills/subagent-driven-development/scripts/incident.py skills/subagent-driven-development/scripts/pyroots.py skills/subagent-driven-development/scripts/golden.py skills/subagent-driven-development/scripts/findings.py skills/subagent-driven-development/scripts/history.py skills/subagent-driven-development/scripts/telemetry_export.py skills/subagent-driven-development/scripts/shape.py skills/subagent-driven-development/scripts/mutate.py skills/subagent-driven-development/scripts/experiment.py skills/subagent-driven-development/scripts/status.py` prints `All checks passed!` (before: 132 diagnostics) except listed residuals; `behaviour_kept_t17`: only signatures, imports and narrowing change, every changed line does on each path what it did before; `sl run_tests --affected --task T17` stays green.
**Steps:** 1 run the cmd: FAIL (the red run), 2 annotate and close diagnostics per the Global constraints, 3 cmd PASS, 4 `sl run_tests --affected --task T17` green, 5 report suppressions, bugs, residuals.
**Notes:** biggest file counts: incident.py 49, pyroots.py 46, golden.py 45, findings.py 45. Read the files in slices (function by function), not whole; scan call sites in the same package with `grep -rn` before choosing a parameter type.

## Annotations: small tools and bench

**Probe entry:** none (annotation-only changes to existing scripts; ruff, ty and the existing suite cover them)
Review Focus: state (behaviour unchanged on every path), compat (Python 3.10, annotations lazy through `from __future__`).

### T18 orchestrator and edit tools annotations · Complexity 3 (O-1) · Est. context 75k
**Owns:** skills/subagent-driven-development/scripts/ship_lock.py, skills/subagent-driven-development/scripts/orchestrator.py, skills/subagent-driven-development/scripts/split.py, skills/subagent-driven-development/scripts/run_config.py, skills/subagent-driven-development/scripts/render_edit.py, skills/subagent-driven-development/scripts/budget.py, skills/subagent-driven-development/scripts/format_edit.py, skills/subagent-driven-development/scripts/assign.py, skills/subagent-driven-development/scripts/finding_check.py, skills/subagent-driven-development/scripts/main_cost.py, skills/subagent-driven-development/scripts/fleet_waits.py, skills/subagent-driven-development/scripts/full_gate.py, skills/subagent-driven-development/scripts/mcp_check.py, tests/scripts/test_typing_bugs_t18_1360.py
**Covers:** 3
**Components:** 2
**LOC owned:** 375
**Tests:** fast cmd=uv run ruff check skills/subagent-driven-development/scripts/ship_lock.py skills/subagent-driven-development/scripts/orchestrator.py skills/subagent-driven-development/scripts/split.py skills/subagent-driven-development/scripts/run_config.py skills/subagent-driven-development/scripts/render_edit.py skills/subagent-driven-development/scripts/budget.py skills/subagent-driven-development/scripts/format_edit.py skills/subagent-driven-development/scripts/assign.py skills/subagent-driven-development/scripts/finding_check.py skills/subagent-driven-development/scripts/main_cost.py skills/subagent-driven-development/scripts/fleet_waits.py skills/subagent-driven-development/scripts/full_gate.py skills/subagent-driven-development/scripts/mcp_check.py && uv run ty check skills/subagent-driven-development/scripts/ship_lock.py skills/subagent-driven-development/scripts/orchestrator.py skills/subagent-driven-development/scripts/split.py skills/subagent-driven-development/scripts/run_config.py skills/subagent-driven-development/scripts/render_edit.py skills/subagent-driven-development/scripts/budget.py skills/subagent-driven-development/scripts/format_edit.py skills/subagent-driven-development/scripts/assign.py skills/subagent-driven-development/scripts/finding_check.py skills/subagent-driven-development/scripts/main_cost.py skills/subagent-driven-development/scripts/fleet_waits.py skills/subagent-driven-development/scripts/full_gate.py skills/subagent-driven-development/scripts/mcp_check.py
**Model:** sonnet
**Kind:** design
**Consumes:** none (existing code)
**Produces:** none (annotations of existing functions)
**Review Focus:** `annotated_t18`: `uv run ruff check skills/subagent-driven-development/scripts/ship_lock.py skills/subagent-driven-development/scripts/orchestrator.py skills/subagent-driven-development/scripts/split.py skills/subagent-driven-development/scripts/run_config.py skills/subagent-driven-development/scripts/render_edit.py skills/subagent-driven-development/scripts/budget.py skills/subagent-driven-development/scripts/format_edit.py skills/subagent-driven-development/scripts/assign.py skills/subagent-driven-development/scripts/finding_check.py skills/subagent-driven-development/scripts/main_cost.py skills/subagent-driven-development/scripts/fleet_waits.py skills/subagent-driven-development/scripts/full_gate.py skills/subagent-driven-development/scripts/mcp_check.py` prints `All checks passed!` (before: 325 ANN findings) and `uv run ty check skills/subagent-driven-development/scripts/ship_lock.py skills/subagent-driven-development/scripts/orchestrator.py skills/subagent-driven-development/scripts/split.py skills/subagent-driven-development/scripts/run_config.py skills/subagent-driven-development/scripts/render_edit.py skills/subagent-driven-development/scripts/budget.py skills/subagent-driven-development/scripts/format_edit.py skills/subagent-driven-development/scripts/assign.py skills/subagent-driven-development/scripts/finding_check.py skills/subagent-driven-development/scripts/main_cost.py skills/subagent-driven-development/scripts/fleet_waits.py skills/subagent-driven-development/scripts/full_gate.py skills/subagent-driven-development/scripts/mcp_check.py` prints `All checks passed!` (before: 50 diagnostics) except listed residuals; `behaviour_kept_t18`: only signatures, imports and narrowing change, every changed line does on each path what it did before; `sl run_tests --affected --task T18` stays green.
**Steps:** 1 run the cmd: FAIL (the red run), 2 annotate and close diagnostics per the Global constraints, 3 cmd PASS, 4 `sl run_tests --affected --task T18` green, 5 report suppressions, bugs, residuals.
**Notes:** biggest file counts: ship_lock.py 36, orchestrator.py 35, split.py 34, run_config.py 34. Read the files in slices (function by function), not whole; scan call sites in the same package with `grep -rn` before choosing a parameter type.

### T19 small tools annotations · Complexity 3 (O-1) · Est. context 75k
**Owns:** skills/subagent-driven-development/scripts/full_queue.py, skills/subagent-driven-development/scripts/telemetry_agents.py, skills/subagent-driven-development/scripts/fleet_mcp.py, skills/subagent-driven-development/scripts/task.py, skills/subagent-driven-development/scripts/start_gate.py, skills/subagent-driven-development/scripts/golden_seal.py, skills/subagent-driven-development/scripts/golden_case.py, skills/subagent-driven-development/scripts/golden_remote.py, skills/subagent-driven-development/scripts/fleet_resume.py, skills/subagent-driven-development/scripts/fleet_roles.py, skills/subagent-driven-development/scripts/scoreboard.py, skills/subagent-driven-development/scripts/release.py, skills/subagent-driven-development/scripts/fleet_report.py, skills/subagent-driven-development/scripts/corrections.py, skills/subagent-driven-development/scripts/graphify_gate.py, skills/subagent-driven-development/scripts/suite_stamp.py, skills/subagent-driven-development/scripts/fleet_rearm.py, skills/subagent-driven-development/scripts/run_archive.py, skills/subagent-driven-development/scripts/feedback_privacy.py, skills/subagent-driven-development/scripts/compact_text.py, skills/subagent-driven-development/scripts/review_gap.py, skills/subagent-driven-development/scripts/hold.py, skills/subagent-driven-development/scripts/brief_check.py, skills/subagent-driven-development/scripts/release_tag.py, skills/subagent-driven-development/scripts/failure_sites.py, skills/subagent-driven-development/scripts/run.py, skills/subagent-driven-development/scripts/guard_lex.py, skills/subagent-driven-development/scripts/gui_session.py, skills/subagent-driven-development/scripts/compact_due.py, tests/scripts/test_typing_bugs_t19_1360.py
**Covers:** 3
**Components:** 2
**LOC owned:** 278
**Tests:** fast cmd=uv run ruff check skills/subagent-driven-development/scripts/full_queue.py skills/subagent-driven-development/scripts/telemetry_agents.py skills/subagent-driven-development/scripts/fleet_mcp.py skills/subagent-driven-development/scripts/task.py skills/subagent-driven-development/scripts/start_gate.py skills/subagent-driven-development/scripts/golden_seal.py skills/subagent-driven-development/scripts/golden_case.py skills/subagent-driven-development/scripts/golden_remote.py skills/subagent-driven-development/scripts/fleet_resume.py skills/subagent-driven-development/scripts/fleet_roles.py skills/subagent-driven-development/scripts/scoreboard.py skills/subagent-driven-development/scripts/release.py skills/subagent-driven-development/scripts/fleet_report.py skills/subagent-driven-development/scripts/corrections.py skills/subagent-driven-development/scripts/graphify_gate.py skills/subagent-driven-development/scripts/suite_stamp.py skills/subagent-driven-development/scripts/fleet_rearm.py skills/subagent-driven-development/scripts/run_archive.py skills/subagent-driven-development/scripts/feedback_privacy.py skills/subagent-driven-development/scripts/compact_text.py skills/subagent-driven-development/scripts/review_gap.py skills/subagent-driven-development/scripts/hold.py skills/subagent-driven-development/scripts/brief_check.py skills/subagent-driven-development/scripts/release_tag.py skills/subagent-driven-development/scripts/failure_sites.py skills/subagent-driven-development/scripts/run.py skills/subagent-driven-development/scripts/guard_lex.py skills/subagent-driven-development/scripts/gui_session.py skills/subagent-driven-development/scripts/compact_due.py && uv run ty check skills/subagent-driven-development/scripts/full_queue.py skills/subagent-driven-development/scripts/telemetry_agents.py skills/subagent-driven-development/scripts/fleet_mcp.py skills/subagent-driven-development/scripts/task.py skills/subagent-driven-development/scripts/start_gate.py skills/subagent-driven-development/scripts/golden_seal.py skills/subagent-driven-development/scripts/golden_case.py skills/subagent-driven-development/scripts/golden_remote.py skills/subagent-driven-development/scripts/fleet_resume.py skills/subagent-driven-development/scripts/fleet_roles.py skills/subagent-driven-development/scripts/scoreboard.py skills/subagent-driven-development/scripts/release.py skills/subagent-driven-development/scripts/fleet_report.py skills/subagent-driven-development/scripts/corrections.py skills/subagent-driven-development/scripts/graphify_gate.py skills/subagent-driven-development/scripts/suite_stamp.py skills/subagent-driven-development/scripts/fleet_rearm.py skills/subagent-driven-development/scripts/run_archive.py skills/subagent-driven-development/scripts/feedback_privacy.py skills/subagent-driven-development/scripts/compact_text.py skills/subagent-driven-development/scripts/review_gap.py skills/subagent-driven-development/scripts/hold.py skills/subagent-driven-development/scripts/brief_check.py skills/subagent-driven-development/scripts/release_tag.py skills/subagent-driven-development/scripts/failure_sites.py skills/subagent-driven-development/scripts/run.py skills/subagent-driven-development/scripts/guard_lex.py skills/subagent-driven-development/scripts/gui_session.py skills/subagent-driven-development/scripts/compact_due.py
**Model:** sonnet
**Kind:** design
**Consumes:** none (existing code)
**Produces:** none (annotations of existing functions)
**Review Focus:** `annotated_t19`: `uv run ruff check skills/subagent-driven-development/scripts/full_queue.py skills/subagent-driven-development/scripts/telemetry_agents.py skills/subagent-driven-development/scripts/fleet_mcp.py skills/subagent-driven-development/scripts/task.py skills/subagent-driven-development/scripts/start_gate.py skills/subagent-driven-development/scripts/golden_seal.py skills/subagent-driven-development/scripts/golden_case.py skills/subagent-driven-development/scripts/golden_remote.py skills/subagent-driven-development/scripts/fleet_resume.py skills/subagent-driven-development/scripts/fleet_roles.py skills/subagent-driven-development/scripts/scoreboard.py skills/subagent-driven-development/scripts/release.py skills/subagent-driven-development/scripts/fleet_report.py skills/subagent-driven-development/scripts/corrections.py skills/subagent-driven-development/scripts/graphify_gate.py skills/subagent-driven-development/scripts/suite_stamp.py skills/subagent-driven-development/scripts/fleet_rearm.py skills/subagent-driven-development/scripts/run_archive.py skills/subagent-driven-development/scripts/feedback_privacy.py skills/subagent-driven-development/scripts/compact_text.py skills/subagent-driven-development/scripts/review_gap.py skills/subagent-driven-development/scripts/hold.py skills/subagent-driven-development/scripts/brief_check.py skills/subagent-driven-development/scripts/release_tag.py skills/subagent-driven-development/scripts/failure_sites.py skills/subagent-driven-development/scripts/run.py skills/subagent-driven-development/scripts/guard_lex.py skills/subagent-driven-development/scripts/gui_session.py skills/subagent-driven-development/scripts/compact_due.py` prints `All checks passed!` (before: 164 ANN findings) and `uv run ty check skills/subagent-driven-development/scripts/full_queue.py skills/subagent-driven-development/scripts/telemetry_agents.py skills/subagent-driven-development/scripts/fleet_mcp.py skills/subagent-driven-development/scripts/task.py skills/subagent-driven-development/scripts/start_gate.py skills/subagent-driven-development/scripts/golden_seal.py skills/subagent-driven-development/scripts/golden_case.py skills/subagent-driven-development/scripts/golden_remote.py skills/subagent-driven-development/scripts/fleet_resume.py skills/subagent-driven-development/scripts/fleet_roles.py skills/subagent-driven-development/scripts/scoreboard.py skills/subagent-driven-development/scripts/release.py skills/subagent-driven-development/scripts/fleet_report.py skills/subagent-driven-development/scripts/corrections.py skills/subagent-driven-development/scripts/graphify_gate.py skills/subagent-driven-development/scripts/suite_stamp.py skills/subagent-driven-development/scripts/fleet_rearm.py skills/subagent-driven-development/scripts/run_archive.py skills/subagent-driven-development/scripts/feedback_privacy.py skills/subagent-driven-development/scripts/compact_text.py skills/subagent-driven-development/scripts/review_gap.py skills/subagent-driven-development/scripts/hold.py skills/subagent-driven-development/scripts/brief_check.py skills/subagent-driven-development/scripts/release_tag.py skills/subagent-driven-development/scripts/failure_sites.py skills/subagent-driven-development/scripts/run.py skills/subagent-driven-development/scripts/guard_lex.py skills/subagent-driven-development/scripts/gui_session.py skills/subagent-driven-development/scripts/compact_due.py` prints `All checks passed!` (before: 114 diagnostics) except listed residuals; `behaviour_kept_t19`: only signatures, imports and narrowing change, every changed line does on each path what it did before; `sl run_tests --affected --task T19` stays green.
**Steps:** 1 run the cmd: FAIL (the red run), 2 annotate and close diagnostics per the Global constraints, 3 cmd PASS, 4 `sl run_tests --affected --task T19` green, 5 report suppressions, bugs, residuals.
**Notes:** biggest file counts: full_queue.py 25, telemetry_agents.py 18, fleet_mcp.py 18, task.py 17. Read the files in slices (function by function), not whole; scan call sites in the same package with `grep -rn` before choosing a parameter type.

### T20 bench and scripts annotations · Complexity 3 (O-1) · Est. context 75k
**Owns:** bench/harness.py, bench/taskmetrics.py, bench/routing_evidence.py, bench/mechanical_ab.py, bench/reviewer_eval.py, bench/reviewer_eval_live.py, bench/report_mechanical.py, bench/build_shape_audit.py, bench/predict_calibration.py, bench/reviewer_eval_cli.py, scripts/test_layers.py, scripts/layer_store.py, bench/experiments/e8_detail.py, bench/watch.py, bench/experiments/e5_tiers.py, bench/experiments/common.py, bench/history_import.py, bench/experiments/e4_review.py, scripts/evals_retry.py, tests/scripts/test_typing_bugs_t20_1360.py
**Covers:** 3
**Components:** 2
**LOC owned:** 410
**Tests:** fast cmd=uv run ruff check bench/harness.py bench/taskmetrics.py bench/routing_evidence.py bench/mechanical_ab.py bench/reviewer_eval.py bench/reviewer_eval_live.py bench/report_mechanical.py bench/build_shape_audit.py bench/predict_calibration.py bench/reviewer_eval_cli.py scripts/test_layers.py scripts/layer_store.py bench/experiments/e8_detail.py bench/watch.py bench/experiments/e5_tiers.py bench/experiments/common.py bench/history_import.py bench/experiments/e4_review.py scripts/evals_retry.py && uv run ty check bench/harness.py bench/taskmetrics.py bench/routing_evidence.py bench/mechanical_ab.py bench/reviewer_eval.py bench/reviewer_eval_live.py bench/report_mechanical.py bench/build_shape_audit.py bench/predict_calibration.py bench/reviewer_eval_cli.py scripts/test_layers.py scripts/layer_store.py bench/experiments/e8_detail.py bench/watch.py bench/experiments/e5_tiers.py bench/experiments/common.py bench/history_import.py bench/experiments/e4_review.py scripts/evals_retry.py
**Model:** sonnet
**Kind:** design
**Consumes:** none (existing code)
**Produces:** none (annotations of existing functions)
**Review Focus:** `annotated_t20`: `uv run ruff check bench/harness.py bench/taskmetrics.py bench/routing_evidence.py bench/mechanical_ab.py bench/reviewer_eval.py bench/reviewer_eval_live.py bench/report_mechanical.py bench/build_shape_audit.py bench/predict_calibration.py bench/reviewer_eval_cli.py scripts/test_layers.py scripts/layer_store.py bench/experiments/e8_detail.py bench/watch.py bench/experiments/e5_tiers.py bench/experiments/common.py bench/history_import.py bench/experiments/e4_review.py scripts/evals_retry.py` prints `All checks passed!` (before: 157 ANN findings) and `uv run ty check bench/harness.py bench/taskmetrics.py bench/routing_evidence.py bench/mechanical_ab.py bench/reviewer_eval.py bench/reviewer_eval_live.py bench/report_mechanical.py bench/build_shape_audit.py bench/predict_calibration.py bench/reviewer_eval_cli.py scripts/test_layers.py scripts/layer_store.py bench/experiments/e8_detail.py bench/watch.py bench/experiments/e5_tiers.py bench/experiments/common.py bench/history_import.py bench/experiments/e4_review.py scripts/evals_retry.py` prints `All checks passed!` (before: 253 diagnostics) except listed residuals; `behaviour_kept_t20`: only signatures, imports and narrowing change, every changed line does on each path what it did before; `sl run_tests --affected --task T20` stays green.
**Steps:** 1 run the cmd: FAIL (the red run), 2 annotate and close diagnostics per the Global constraints, 3 cmd PASS, 4 `sl run_tests --affected --task T20` green, 5 report suppressions, bugs, residuals.
**Notes:** biggest file counts: harness.py 61, taskmetrics.py 60, routing_evidence.py 59, mechanical_ab.py 33. Read the files in slices (function by function), not whole; scan call sites in the same package with `grep -rn` before choosing a parameter type.

## Tests

**Probe entry:** none (test-only changes)
Review Focus: state (each test still asserts what it asserted).

### T21 residual test diagnostics · Complexity 2 (O-1) · Est. context 45k
**Owns:** tests/scripts/test_accounts.py, tests/scripts/test_accounts_fallback_909.py, tests/scripts/test_backlog_state_left_out.py, tests/scripts/test_feedback_command_1398.py, tests/scripts/test_fleet_lead.py, tests/scripts/test_fleet_usage_unknown_917.py, tests/scripts/test_guard_judge.py, tests/scripts/test_probe_unreadable.py, tests/scripts/test_backlog_status_brief_672.py, tests/scripts/test_backlog_status_machine_627.py, tests/scripts/test_disk_leftovers_1326.py, tests/scripts/test_trees_cleanup_574.py
**Covers:** 4
**Components:** 1
**LOC owned:** 40
**Tests:** fast cmd=uv run ty check tests && uv run ruff check tests && uv run --group dev python -m pytest -q -p no:cacheprovider -n 4 tests/scripts/test_accounts.py tests/scripts/test_accounts_fallback_909.py tests/scripts/test_backlog_state_left_out.py tests/scripts/test_feedback_command_1398.py tests/scripts/test_fleet_lead.py tests/scripts/test_fleet_usage_unknown_917.py tests/scripts/test_guard_judge.py tests/scripts/test_probe_unreadable.py tests/scripts/test_backlog_status_brief_672.py tests/scripts/test_backlog_status_machine_627.py tests/scripts/test_disk_leftovers_1326.py tests/scripts/test_trees_cleanup_574.py
**Model:** sonnet
**Kind:** design
**Consumes:** none (existing code)
**Produces:** none (tests)
**Review Focus:** `ty_clean_t21`: `uv run ty check tests` exits 0 and `uv run ruff check tests` exits 0; `test_kept_meaning_t21`: each test still asserts what it asserted; a diagnostic that shows a test never exercised its branch (a fake with the wrong arity, an index that cannot exist, `None` called) is made to exercise it with a red run, reported as `Bug:`.
**Steps:** 1 run the cmd: FAIL, 2 fix each line below and the PYI024 ones (`collections.namedtuple` -> `class Usage(NamedTuple): total: int; used: int; free: int`, keeping positional construction), 3 run the cmd: PASS.
**Notes:** lines on the pre-run tree (they shift; `uv run ty check tests --output-format concise` is the truth after T3-T20): test_accounts.py:128 and test_accounts_fallback_909.py:40, test_backlog_state_left_out.py:46, test_fleet_usage_unknown_917.py:40 not-iterable; test_feedback_command_1398.py:60 index-out-of-bounds (may vanish once finish.read_stops is annotated; if not, check whether read_stops returns a 3- or 4-tuple); test_fleet_lead.py:210 too-many-positional-arguments on `list.pop`; test_guard_judge.py:425 possibly-unresolved-reference; test_probe_unreadable.py:22-23 not-callable (a dict of callables and None: narrow with `callable()` or an assert). Run the whole `ty check tests`, not only these files: anything else outside the override's ignored rules is yours too.

## Gate and docs

**Probe entry:** none (a pytest test and docs)
Review Focus: protocol (the gate's exit code and skip reason), file (AGENTS.md and docs agree with the config).

### T22 ruff gate test and docs · Complexity 3 (O-1) · Est. context 40k
**Owns:** tests/scripts/test_ruff_check_1360.py, AGENTS.md, docs/testing.md
**Covers:** 5
**Components:** 2
**LOC owned:** 60
**Tests:** fast cmd=uv run --group dev python -m pytest -q -p no:cacheprovider tests/scripts/test_ruff_check_1360.py tests/scripts/test_ty_check_1356.py tests/scripts/test_layer_paths_892.py tests/scripts/test_pyproject_dev_group_848.py
**Model:** sonnet
**Kind:** design
**Consumes:** none (existing code)
**Produces:** none (docs and a test)
**Review Focus:** `test_ruff_check_passes_1360`: the environment's ruff runs `check` in the repository root and exits 0; on a failure the assertion message holds ruff's concise output; without a ruff binary in the environment it skips and names why. Docs: AGENTS.md "Type check" paragraph says `uv run ruff check` (ANN and PYI) and `uv run ty check` (the strict-like set) must pass before finishing, names the gate tests, that `renovate.json` moves the pins, and the rules tests relax; docs/testing.md "Fresh clone"/type-check paragraph names ruff the same way.
**Steps:** 1 write the test below, 2 run the cmd: FAIL (no ruff gate file/green), 3 docs, 4 run the cmd: PASS.
**Test code:**
```python
"""#1360: `uv run ruff check` passes (the canonical ANN and PYI families). ruff, pinned in the uv dev group, checks skills/, scripts/, tests/
and bench/ with the [tool.ruff] config in pyproject.toml; this test makes the unit layer run it. It runs the ruff of the Python environment
the suite runs in (`uv run --group dev` installs it there): no nested uv, no network. Without that binary it skips and names why;
test_pyproject_dev_group_848 pins ruff==0.17.6, so a lost pin fails there."""
import subprocess
import sys
import sysconfig
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def ruff_binary():
    p = Path(sysconfig.get_path("scripts")) / ("ruff.exe" if sys.platform == "win32" else "ruff")
    return p if p.is_file() else None


def test_ruff_check_passes_1360():
    ruff = ruff_binary()
    if ruff is None:
        pytest.skip("ruff is not installed in this Python environment; run the suite through `uv run --group dev` (#1360)")
    proc = subprocess.run([str(ruff), "check", "--no-cache", "--output-format", "concise"], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, f"uv run ruff check failed (exit {proc.returncode}):\n{proc.stdout[-8000:]}\n{proc.stderr[-2000:]}"


def test_ruff_flags_an_unannotated_function_1360(tmp_path):
    ruff = ruff_binary()
    if ruff is None:
        pytest.skip("ruff is not installed in this Python environment; run the suite through `uv run --group dev` (#1360)")
    bad = tmp_path / "bad.py"
    bad.write_text("def f(x):\n    return x\n", encoding="utf-8")
    proc = subprocess.run([str(ruff), "check", "--no-cache", "--config", str(ROOT / "pyproject.toml"), "--output-format", "concise", str(bad)], cwd=tmp_path, capture_output=True, text=True, timeout=300)
    assert proc.returncode == 1 and "ANN001" in proc.stdout, proc.stdout + proc.stderr
```
**Notes:** the second test proves the gate can fail; adjust only if ruff's `--config` behaviour makes it not find ANN001 (e.g. the include globs apply relative to the config file): then make the bad file part of a tree under tmp_path that the include globs match or drop `include` from the command with `--isolated --select ANN --target-version py310`, and say so in the report. `test_ty_check_passes_1356` (existing) runs the strict set through T1's config.

