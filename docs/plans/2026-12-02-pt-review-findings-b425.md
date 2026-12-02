# B425: pt_review drops self/cls; findings rounds, route --task (#1370, #1382)

**Goal:** `pt_review contract` matches a method whose Produces line keeps `self`/`cls`; `findings rounds` shows a routed finding whose quote left its file as fixed; `findings route --task` names the task a finding goes to.
**Architecture:** two independent edits: `compare_sig` in pt_review.py (T1) and `rounds_text` plus `route`/`brief_text`/`main` in findings.py with the docs/tools.md findings row (T2).
**Tech stack:** Python 3.10+, pytest via `sl run_tests`.
**Spec:** issues #1370 and #1382 (Expected and Test idea paragraphs).
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/pt_review.py, skills/subagent-driven-development/scripts/findings.py, docs/tools.md (no batch lists it) and the new test files below. Never edit a file another batch holds (fleet.py, fleet_io.py, fleet_lead.py, backlog_*.py, run_tests.py, commit_task.py, finding_check.py and others).
- Every code line in these scripts carries the file's `# O(...)` cost comment, as its neighbours do; the code must stay valid on Python 3.10 and pass the project's `ty` gate.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b425-pt-review-findings/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

#1370: the introspection subprocess drops a method's leading `self`/`cls` (pt_review.py `if inspect.isclass(parent) and params and params[0].name in ("self", "cls")`), while `_params_from_src` keeps the planned `self`, so `compare_sig` reports `missing parameter 'self'`. Fix: `compare_sig` drops a leading `self` or `cls` from both the planned and the real list before it compares names, kinds, defaults and annotations.

#1382 part 1: `rounds_text(rows, root=None)` checks each `routed` row that has a quote with `finding_check.verify(root, row)`: reason `quote not in file` shows the state as `fixed (quote gone)`, reason `file not found` as `fixed (file gone)`; every other state and reason keeps the stored state. `findings rounds` passes the project root (`state.project(sd)`). The ledger is not rewritten: the check is made when the rounds are printed.

#1382 part 2: `findings route --task Tn` (every finding of the call) and `--task Tn=FILE` (the findings in FILE, which wins over a bare `--task`), repeatable. Errors exit 2 before any brief. A file outside Tn's Owns gets the brief's `commit_task Tn --claim FILE --ruling "<TASK_RULING>"` line.

#1382 part 3 needs no change: see the ruling.

Ruling: compare_sig drops a leading `self`/`cls` on both sides (the issue's Expected); a module-level function whose first parameter is named `self` or `cls` is compared without it too, which keeps a match a match (lead's ruling).
Ruling: `fixed (quote gone)` and `fixed (file gone)` are shown only for `routed` rows; a row without a quote, a quote under 6 characters, a file outside the root or over the size cap keeps its stored state; the ledger stays append-only (lead's ruling).
Ruling: `--task` refuses (exit 2) a task in progress, an unknown task, a run without a plan, a second task for the same scope and a FILE no finding of the call is in, matching route's rule that no fix goes to a running task (B94) and `--also`'s refusals (lead's ruling).
Ruling: #1382 part 3 (fix briefs without the Builds: and Simulators: sentences) already holds at 1.7.21: B403 (#1310) made `route` copy the lead brief's "copy this sentence into every worker brief." sentences into every fix brief (`findings.worker_rules`), `test_fix_brief_rules_without_note` pins it, and `worker_rules` returns both sentences for this run's own lead.md; no change (lead's ruling).
Ruling: docs/tools.md's findings row names `--task` and the rounds states; no started or later batch lists that file (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  P["plan Produces line"] --> C["pt_review.compare_sig"]
  I["introspection params"] --> C
  L["findings ledger rows"] --> R["findings.rounds_text"]
  F["project files"] --> R
  O["route --task Tn=FILE"] --> T["findings.route target"]
  T --> B["brief_text claim line"]
```

## File structure

- skills/subagent-driven-development/scripts/pt_review.py: `_drop_self` and its use in `compare_sig` (T1).
- tests/scripts/test_pt_review_self_param_1370.py: the contract check against a class with methods (T1).
- skills/subagent-driven-development/scripts/findings.py: `rounds_text` root check, `TASK_RULING`, `TaskError`, `route(task=...)`, `brief_text(forced=...)`, the `--task` option (T2).
- tests/scripts/test_findings_rounds_task_1382.py: rounds states and route --task (T2).
- docs/tools.md: the findings row (T2).

## Task graph

```mermaid
flowchart LR
  T1[pt_review self and cls]
  T2[findings rounds and route task]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 findings rounds and route task :t2, 0, 365s
  section lane 2
  T1 pt_review self and cls :t1, 0, 281s
```

critical path: T2 (6.1 min) · peak width 2 · predicted build 6.1 min · predicted total ≈ 16.6 min

## pt_review

**Probe entry:** none (the change is inside the contract check; its cases are named tests in T1)

### T1 pt_review self and cls · Complexity 2 (O-1) · Est. context 20k
**Owns:** skills/subagent-driven-development/scripts/pt_review.py, tests/scripts/test_pt_review_self_param_1370.py
**Components:** 1
**LOC owned:** 50
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 2 min (1 component, about 50 LOC, fast tests)
**Consumes:** none
**Produces:** pt_review._drop_self(params: list[dict]) -> list[dict]
**Review Focus:** `test_annotation_after_self_compared`: the planned and real lists stay aligned after the drop, so `a` is compared with `a`
**Test code (verbatim):** new file tests/scripts/test_pt_review_self_param_1370.py:
```python
"""#1370: pt_review contract drops a leading self/cls on both sides of a method's signature."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent.parent / "skills" / "subagent-driven-development" / "scripts" / "pt_review.py"
_spec = importlib.util.spec_from_file_location("pt_review_1370", SCRIPT)
pt_review = importlib.util.module_from_spec(_spec)
sys.modules["pt_review_1370"] = pt_review
_spec.loader.exec_module(pt_review)

CODE = '''class Codec:
    def decode(self, a: bytes) -> list[int]:
        return list(a)

    @classmethod
    def build(cls, n: int) -> int:
        return n


def free(a: int) -> int:
    return a
'''


def check(root: Path, produces: str) -> list[str]:
    (root / "src" / "pkg").mkdir(parents=True)
    (root / "src" / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (root / "src" / "pkg" / "codec.py").write_text(CODE, encoding="utf-8")
    (root / "plan.md").write_text(
        "# p\n\n```mermaid\nflowchart LR\n%% taskgraph\nT1\n```\n\n"
        f"### T1 codec · Complexity 3\n**Owns:** src/pkg/codec.py\n**Produces:** {produces}\n\n"
        "## Review Focus\n- codec: state\n", encoding="utf-8")
    out, _ = pt_review.check_interfaces(pt_review.parse_plan(root / "plan.md"), root, None)
    return [m.msg for m in out]


def test_method_with_self_matches(tmp_path):
    assert check(tmp_path, "pkg.codec.Codec.decode(self, a: bytes) -> list[int]") == []


def test_method_without_self_still_matches(tmp_path):
    assert check(tmp_path, "pkg.codec.Codec.decode(a: bytes) -> list[int]") == []


def test_classmethod_with_cls_matches(tmp_path):
    assert check(tmp_path, "pkg.codec.Codec.build(cls, n: int) -> int") == []


def test_function_unchanged(tmp_path):
    assert check(tmp_path, "pkg.codec.free(a: int) -> int") == []


def test_wrong_param_after_self_still_reported(tmp_path):
    msgs = check(tmp_path, "pkg.codec.Codec.decode(self, b: bytes) -> list[int]")
    assert any("missing parameter 'b'" in m for m in msgs) and any("extra parameter 'a'" in m for m in msgs)
    assert not any("'self'" in m for m in msgs)


def test_annotation_after_self_compared(tmp_path):
    msgs = check(tmp_path, "pkg.codec.Codec.decode(self, a: str) -> list[int]")
    assert len(msgs) == 1 and "parameter 'a' annotated bytes, planned str" in msgs[0]


def test_drop_self_helper():
    assert pt_review._drop_self([{"name": "self"}, {"name": "a"}]) == [{"name": "a"}]
    assert pt_review._drop_self([{"name": "cls"}]) == []
    assert pt_review._drop_self([{"name": "a"}, {"name": "self"}]) == [{"name": "a"}, {"name": "self"}]
    assert pt_review._drop_self([]) == []
```
**Steps:** 1 write the test file, 2 run it: FAIL (`missing parameter 'self'`, no `_drop_self`), 3 implement, 4 run it and tests/scripts/test_pt_review.py tests/scripts/test_pt_review_typing_bases_795.py: PASS
**Notes:** add above `compare_sig`:
```python
def _drop_self(params: list[dict]) -> list[dict]:  # O(p) total
    """PARAMS without a leading `self` or `cls` (#1370): the introspection drops it for a method, a Produces line may keep it."""  # O(1)
    return params[1:] if params and params[0].get("name") in ("self", "cls") else params  # O(p)
```
In `compare_sig` replace `want = _params_from_src(p.args_src)` with `want = _drop_self(_params_from_src(p.args_src))` and `have = real["params"]` with `have = _drop_self(real["params"])`; nothing else changes.

## findings

**Probe entry:** none (CLI subcommands of a coordinator tool that write briefs and ledger rows; the cases are named tests in T2)

### T2 findings rounds and route task · Complexity 4 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/findings.py, tests/scripts/test_findings_rounds_task_1382.py, docs/tools.md
**Components:** 2
**LOC owned:** 190
**Tests:** fast
**Model:** sonnet
**Est. time:** 4 min (2 components, about 190 LOC, fast tests)
**Consumes:** none
**Produces:** findings.rounds_text(rows: list[dict], root: Path | None = None) -> str · findings.route(sd: Path, plan: Path, reports: list[str], sl_path: str, also: list[str] | None = None, superlite_root: str | None = None, notes: list[str] | None = None, coord_note: str | None = None, task: list[str] | None = None) -> list[str] · findings.TaskError(ValueError)
**Review Focus:** state: `test_task_errors_exit_2_before_any_brief` (no brief written on any refusal); protocol: `test_task_file_override_wins_and_others_route_as_before`; file: `test_rounds_file_gone`
**Test code (verbatim):** new file tests/scripts/test_findings_rounds_task_1382.py:
```python
"""#1382: findings rounds marks a routed finding whose quote left its file; findings route --task names the owning task."""
import json
import sys

import pytest
from test_plan_tools import SCRIPTS
from test_findings_route import f, run  # noqa: F401  (the fixture)
from test_findings_plan_free_1303 import bare  # noqa: F401  (the fixture)

sys.path.insert(0, str(SCRIPTS))
import findings  # noqa: E402


def row(**kw):
    base = {"round": 1, "id": "F-T1-1", "file": "src/a.py", "line": 3, "problem": "p", "tier": 1, "fp": "abc",
            "state": "routed", "quote": "x = compute(1)"}
    return base | kw


def first(text):
    return text.splitlines()[2]


def test_rounds_marks_gone_quote_fixed(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = compute(2)\n", encoding="utf-8")
    assert first(findings.rounds_text([row()], tmp_path)) == "- F-T1-1 src/a.py:3 - p (tier 1) fp abc: fixed (quote gone)"


def test_rounds_keeps_routed_when_quote_present(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("a\nb\n    x  =  compute(1)\n", encoding="utf-8")
    assert first(findings.rounds_text([row()], tmp_path)).endswith(": routed")


def test_rounds_file_gone(tmp_path):
    assert first(findings.rounds_text([row()], tmp_path)).endswith(": fixed (file gone)")


def test_rounds_without_root_or_quote_unchanged(tmp_path):
    assert first(findings.rounds_text([row()])).endswith(": routed")
    assert first(findings.rounds_text([row(quote="")], tmp_path)).endswith(": routed")
    assert first(findings.rounds_text([row(state="dismissed")], tmp_path)).endswith(": dismissed")


def test_rounds_cli_reads_project_files(run, capsys):
    root, sd, plan, report = run
    findings.route(sd, plan, [report("FR1", [f("src/a.py", 1, 1, quote="old_value = 1")])], "/sl/sl")
    (root / "src" / "a.py").write_text("new_value = 2\n", encoding="utf-8")
    assert findings.main(["rounds", "--plan", str(plan)]) == 0
    assert "fixed (quote gone)" in capsys.readouterr().out


def test_task_override_routes_unowned_file(run):
    root, sd, plan, report = run
    lines = findings.route(sd, plan, [report("FR1", [f("scripts/x.py", 2, 1)])], "/sl/sl", task=["T1"])
    b = sd.resolve() / "briefs"
    assert lines == [f"fixer tier=sonnet brief={b / 'fix-F-T1-1.md'} files=scripts/x.py task=T1"]
    text = (b / "fix-F-T1-1.md").read_text(encoding="utf-8")
    assert f"/sl/sl commit_task T1 --claim scripts/x.py --ruling \"{findings.TASK_RULING}\"" in text


def test_task_override_beats_owner(run):
    root, sd, plan, report = run
    lines = findings.route(sd, plan, [report("FR1", [f("src/d.py", 1, 1)])], "/sl/sl", task=["T2"])
    assert lines[0].endswith("files=src/d.py task=T2")
    assert "/sl/sl commit_task T2 --claim src/d.py" in (sd / "briefs" / "fix-F-T2-1.md").read_text(encoding="utf-8")


def test_task_file_override_wins_and_others_route_as_before(run):
    root, sd, plan, report = run
    r = report("FR1", [f("scripts/x.py", 2, 1), f("src/b.py", 3, 1)])
    lines = findings.route(sd, plan, [r], "/sl/sl", task=["T3", "T1=scripts/x.py"])
    assert [ln.split()[-1] for ln in lines] == ["task=T1", "task=T3"]
    lines = findings.route(sd, plan, [report("FR2", [f("scripts/y.py", 2, 1), f("src/b.py", 4, 1)])], "/sl/sl", task=["T1=scripts/y.py"])
    assert [ln.split()[-1] for ln in lines] == ["task=T1", "task=T2"]


@pytest.mark.parametrize("vals,msg", [
    (["T9"], "--task T9: no such task in the plan (T1, T2, T3)"),
    (["x.py"], "--task x.py: write Tn or Tn=FILE"),
    (["T1=src/zz.py"], "--task T1=src/zz.py: no finding of this call is in src/zz.py"),
    (["T1", "T2"], "--task T2: every finding already goes to T1"),
    (["T1=src/a.py", "T2=src/a.py"], "--task T2=src/a.py: src/a.py already goes to T1"),
])
def test_task_errors_exit_2_before_any_brief(run, capsys, vals, msg):
    root, sd, plan, report = run
    r = report("FR1", [f("src/a.py", 1, 1)])
    argv = ["route", "--plan", str(plan)]
    for v in vals:
        argv += ["--task", v]
    assert findings.main([*argv, r]) == 2
    assert capsys.readouterr().err.strip() == f"error: {msg}"
    assert not list(sd.glob("briefs/fix-*.md"))


def test_task_in_progress_exit_2(run, capsys):
    root, sd, plan, report = run
    (sd / "fleet.json").write_text(json.dumps({"workers": {"W1": {"state": "busy", "role": "implementer", "task": "T1"}}}))
    r = report("FR1", [f("src/a.py", 1, 1)])
    assert findings.main(["route", "--plan", str(plan), "--task", "T1", r]) == 2
    assert capsys.readouterr().err.strip() == "error: --task T1: T1 is in progress; route after its commit"
    assert not list(sd.glob("briefs/fix-*.md"))


def test_task_without_plan_exit_2(bare, capsys):
    root, sd, report = bare
    r = report("FR1", [f("a.py", 1, 1)])
    assert findings.main(["route", "--plan", str(sd), "--task", "T1", r]) == 2
    assert capsys.readouterr().err.strip() == "error: --task T1: this run has no plan, so no task brief"
```
**Steps:** 1 write the test file, 2 run it: FAIL, 3 implement, 4 run it and every tests/scripts/test_findings*.py: PASS
**Notes:**
- `rounds_text(rows, root=None)`: for a row whose `state` is `routed`, `root` is given and `quote` is non-empty, call `fc.verify(root, row)`; reason `quote not in file` shows `fixed (quote gone)`, reason `file not found` shows `fixed (file gone)`; anything else prints the stored state. `main`'s `rounds` branch passes `Path(state.project(sd))` with `sd = state.resolve(a.plan)`.
- `TASK_RULING = "coordinator ruling: findings route --task names this task"` (module constant beside `RULING`); `class TaskError(ValueError)` beside `AlsoError`; `main` catches it like `AlsoError` (`error: <text>`, exit 2).
- `route(..., task=None)`: parse each value before the `groups` loop and after `_screen`: `ALSO_RE` match -> per file (`rel(file, root)`), else `TASK_ID` match -> every finding, else `--task V: write Tn or Tn=FILE`. Checks in this order per value: no-plan run, unknown id (list the plan's ids comma-joined), task in `running`, a second different task for every finding or for the same file; a repeat of the same value is fine. Then, when `found` is non-empty, each per-file value whose file holds no finding of `found` exits with the `no finding of this call is in` text. `target(path)` returns the per-file task first, then the every-finding task, then the existing rules.
- `brief_text(..., forced=())`: files routed to this task by `--task`; a file outside Tn's Owns in `forced` gets the `--claim` line with `TASK_RULING`, the others keep `RULING`. `route` passes the files of the task's findings that `--task` placed.
- CLI: `r.add_argument("--task", action="append", default=[], metavar="Tn[=FILE]", help="route every finding (or those in FILE) to task Tn (repeatable)")`, passed as `task=a.task`. Name `--task` in the module docstring's route paragraph.
- docs/tools.md findings row: the usage becomes `findings route --plan P [--also [Tn=]FILE ...] [--task Tn[=FILE] ...] REPORT.json ...`; before the row's closing ` |` add `; --task Tn routes every finding of the call to Tn and --task Tn=FILE those in FILE, ahead of the owner rules; a task in progress, an unknown task, a run without a plan, a second task for the same scope or a FILE without a finding exits 2, and a file outside Tn's Owns gets its --claim line (#1382); findings rounds shows a routed finding whose quote left its file as fixed (quote gone), or fixed (file gone) (#1382)` with each command and state in backticks.

## Review Focus

- pt_review (library, contract check): deep, state. Risk: the planned and real lists misalign after the drop (T1 `test_annotation_after_self_compared`).
- findings (CLI): protocol, state, file. Risks: a refusal after a brief was written (T2 `test_task_errors_exit_2_before_any_brief`), a deleted file read as an error (T2 `test_rounds_file_gone`).

## Self-review

Both issues' Expected lines map to T1 and T2 (part 3: ruling, no change); no placeholders; T1 and T2 share no file and have no edge.
