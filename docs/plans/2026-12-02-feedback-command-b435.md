# B435: auto feedback entries of a guard block carry the refused command (#1398)

**Goal:** a rule-block stop row's `command` field (B428, #1378) reaches the `auto` feedback entry `finish` logs from it, and `sl feedback triage` prints each group's commands (text and `--json`), while the grouping (`auto_sig`: tool, reason, rule, target pattern) stays as it is.
**Architecture:** finish.py: `read_stops(path, commands=False)` adds the row's `command` as a 4th item only when asked; `main()` asks; `log_auto` passes `command=` to `feedback.add_auto` for a stop that has one. feedback.py: `add_auto(..., command="")` stores a scrubbed `command` field; new `group_commands(entries)`; triage prints `- commands:` and the JSON group gains `commands`.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** .superlite/spec-1398.md (issue #1398).
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/feedback.py, skills/subagent-driven-development/scripts/finish.py and the new tests/scripts/test_feedback_command_1398.py. Never edit an existing test file or any file another started batch holds (backlog*.py, commit_task.py, fleet*.py, fleet_placement.py, pyproject.toml).
- `read_stops(path)` without `commands=True` returns exactly today's 3-tuples (seven test files compare them); `stops_line` output is unchanged.
- `log_auto` calls `feedback.add_auto(tool, kind, target, version)` with exactly these four positional arguments as today and adds the keyword `command=` only for a stop whose command is non-empty (test fakes in tests/scripts/test_finish_closeout.py take `*a` only). Its `finish-auto.json` marker key stays `tool|kind|target`.
- An entry's `text` and `target` do not change; `auto_sig`, `split_target`, `target_pattern` and `split_groups` keep their behaviour.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b435-feedback-entries-of-a-guard-block-c/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Ruling: the command is a separate entry field, never part of `target` or `text` (because `text` tokens drive issue matching and a command's parentheses would break the `(rule R, cwd D)` suffix parse) (lead's ruling).
Ruling: `read_stops` keeps its 3-tuples unless `commands=True` (because seven test files compare its 3-tuples and `stops_line` needs no command) (lead's ruling).
Ruling: `log_auto` adds `command=` only for a stop with a command, and its marker key stays `tool|kind|target` (because existing fakes take positional arguments only, and a rerun finish of an older run must not log its stops again) (lead's ruling).
Ruling: triage prints `- commands: "c1"; "c2"; "c3" (+N more)` after `- also:` for a group holding commands (distinct, in group order, scrubbed again for older and remote entries); `--json` groups always carry `commands`, the full distinct list (lead's ruling).
Ruling: held-back one-off entries and `sl feedback list` show no command (the issue asks for triage groups only) (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  I["incidents.jsonl rule-block row with command"] --> R["finish.read_stops(log, commands=True)"]
  R --> L["finish.log_auto"]
  L --> A["feedback.add_auto(..., command=)"]
  A --> F["feedback.jsonl entry with command"]
  F --> T["feedback triage: - commands: line and JSON commands"]
```

## File structure

- skills/subagent-driven-development/scripts/finish.py: `read_stops` `commands` flag, `log_auto` passes the command, `main()` asks for commands, docstrings (T1).
- skills/subagent-driven-development/scripts/feedback.py: `add_auto` `command` field, `group_commands`, triage text line and JSON key, module docstring's Library line (T1).
- tests/scripts/test_feedback_command_1398.py: the tests below (T1).

## Task graph

```mermaid
flowchart LR
  T1[command in auto feedback and triage]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 command in auto feedback and triage :t1, 0, 620s
```

critical path: T1 (10.3 min) · peak width 1 · predicted build 10.3 min · predicted total ≈ 26.8 min

## Feedback

### T1 command in auto feedback and triage · Complexity 2 (O-1) · Est. context 32k
**Owns:** skills/subagent-driven-development/scripts/finish.py, skills/subagent-driven-development/scripts/feedback.py, tests/scripts/test_feedback_command_1398.py
**Components:** 2
**LOC owned:** 140
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (2 components, about 140 LOC, fast tests)
**Covers:** 1, 2, 3
**Consumes:** finish.read_stops(path) (existing) · finish.log_auto(stops, run="") -> int (existing) · feedback.add_auto(tool, reason, target, version) -> bool (existing) · feedback.split_groups(entries) -> tuple (existing)
**Produces:** finish.read_stops(path, commands: bool = False) -> list[tuple] · feedback.add_auto(tool: str, reason: str, target: str, version: str, command: str = "") -> bool · feedback.group_commands(entries: list) -> list[str]
**Review Focus:** data and CLI output: `test_read_stops_default_stays_three_items`, `test_read_stops_with_commands_adds_the_command`, `test_read_stops_command_is_one_line`, `test_log_auto_entry_holds_the_command`, `test_log_auto_takes_three_item_stops`, `test_add_auto_scrubs_the_command`, `test_add_auto_without_command_writes_no_field`, `test_finish_main_logs_the_command`, `test_same_target_different_commands_form_one_group`, `test_triage_cuts_commands_after_three`, `test_triage_json_group_lists_commands`, `test_group_without_commands_prints_no_line`, `test_hand_written_group_shows_a_joined_blocks_command`
**Test code (verbatim):** tests/scripts/test_feedback_command_1398.py:
```python
"""#1398: a rule-block stop row's `command` reaches its auto feedback entry, and triage prints it without changing the grouping."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import feedback  # noqa: E402
import finish  # noqa: E402

ROW = {"kind": "rule-block", "agent": "coordinator", "tool": "Bash", "target": "src/a.py", "rule": "code", "cwd": "/p",
       "command": "printf x > src/a.py"}
BARE = {k: v for k, v in ROW.items() if k != "command"}


def write(tmp_path, *rows):
    p = tmp_path / "incidents.jsonl"
    p.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return p


def inbox():
    f = Path(os.environ["SUPERLITE_HOME"]) / "feedback.jsonl"
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]


def cli(tmp_path, *args):
    r = subprocess.run([sys.executable, str(SCRIPTS / "feedback.py"), *args], capture_output=True, text=True,
                       cwd=tmp_path, env=dict(os.environ))
    assert r.returncode == 0, r.stderr
    return r.stdout


def triage(tmp_path, *extra):
    f = tmp_path / "issues.json"
    f.write_text("[]", encoding="utf-8")
    return cli(tmp_path, "triage", "--issues", str(f), *extra)


def log(tmp_path, *rows):
    return finish.log_auto(finish.read_stops(write(tmp_path, *rows), commands=True))


def test_read_stops_default_stays_three_items(tmp_path):
    assert finish.read_stops(write(tmp_path, ROW)) == [("rule-block", "Bash", "src/a.py (rule code, cwd /p)")]


def test_read_stops_with_commands_adds_the_command(tmp_path):
    assert finish.read_stops(write(tmp_path, ROW, BARE), commands=True) == [
        ("rule-block", "Bash", "src/a.py (rule code, cwd /p)", "printf x > src/a.py"),
        ("rule-block", "Bash", "src/a.py (rule code, cwd /p)", "")]


def test_read_stops_command_is_one_line(tmp_path):
    row = dict(ROW, command="printf x\n  > src/a.py")
    assert finish.read_stops(write(tmp_path, row), commands=True)[0][3] == "printf x > src/a.py"


def test_log_auto_entry_holds_the_command(tmp_path):
    assert log(tmp_path, ROW) == 1
    (e,) = inbox()
    assert e["command"] == "printf x > src/a.py"
    assert e["target"] == "src/a.py (rule code, cwd /p)"
    assert "printf" not in e["text"]


def test_log_auto_takes_three_item_stops(tmp_path):
    assert finish.log_auto([("rule-block", "Bash", "src/a.py")]) == 1
    assert "command" not in inbox()[0]


def test_add_auto_scrubs_the_command():
    assert feedback.add_auto("Bash", "rule-block", "src/a.py", "1.7.31", command="rm /Users/x/p/src/a.py") is True
    assert inbox()[-1]["command"] == "rm ~/p/src/a.py"


def test_add_auto_without_command_writes_no_field():
    assert feedback.add_auto("Bash", "rule-block", "src/a.py", "1.7.31") is True
    assert "command" not in inbox()[-1]


def test_finish_main_logs_the_command(tmp_path, capsys):
    from test_finish_closeout import finish_out, run_folder
    plan = run_folder(tmp_path / "r", [ROW, dict(ROW, command="rm src/a.py")])
    finish_out(capsys, "--plan", str(plan))
    assert [e.get("command") for e in inbox()] == ["printf x > src/a.py", "rm src/a.py"]


def test_same_target_different_commands_form_one_group(tmp_path):
    assert log(tmp_path, ROW, dict(ROW, command="rm src/a.py")) == 2
    out = triage(tmp_path)
    assert ", 1 groups" in out.splitlines()[0]
    assert out.count("\n## ") == 1 and "## 1. ×2 auto:" in out
    assert '- commands: "printf x > src/a.py"; "rm src/a.py"\n' in out


def test_triage_cuts_commands_after_three(tmp_path):
    assert log(tmp_path, *[dict(ROW, command=f"rm src/a{i}.py") for i in range(5)]) == 5
    out = triage(tmp_path)
    assert '- commands: "rm src/a0.py"; "rm src/a1.py"; "rm src/a2.py" (+2 more)\n' in out


def test_triage_json_group_lists_commands(tmp_path):
    assert log(tmp_path, ROW, dict(ROW, command="rm src/a.py"), dict(ROW, command="rm src/a.py")) == 3
    (g,) = json.loads(triage(tmp_path, "--json"))["groups"]
    assert g["count"] == 3 and g["commands"] == ["printf x > src/a.py", "rm src/a.py"]


def test_group_without_commands_prints_no_line(tmp_path):
    assert log(tmp_path, BARE, BARE) == 2
    out = triage(tmp_path)
    assert "## 1. ×2 auto:" in out and "- commands:" not in out
    (g,) = json.loads(triage(tmp_path, "--json"))["groups"]
    assert g["commands"] == []


def test_hand_written_group_shows_a_joined_blocks_command(tmp_path):
    cli(tmp_path, "add", "the guard refuses src/a.py although the task owns it", "--kind", "bug")
    assert log(tmp_path, ROW) == 1
    out = triage(tmp_path)
    assert out.count("\n## ") == 1 and "## 1. ×2 " in out
    assert '- commands: "printf x > src/a.py"\n' in out
    assert feedback.group_commands(inbox()) == ["printf x > src/a.py"]
```
**Steps:** 1 write the test file, 2 run it with `sl run_tests --task T1`: FAIL, 3 implement the Notes, 4 run it: PASS, then `sl run_tests --fast` for the feedback and finish tests next to it
**Notes:**
- finish.read_stops: new keyword `commands=False`; when true each tuple gains `" ".join(str(e.get("command") or "").split())` as its 4th item (also "" for rows without the field: no-result, exception). Docstring names it.
- finish.log_auto: loop over stops as `kind, tool, target = s[:3]` and `cmd = s[3] if len(s) > 3 else ""`; call `feedback.add_auto(tool, kind, target, version, command=cmd)` when `cmd`, else `feedback.add_auto(tool, kind, target, version)`; key `"|".join((tool, kind, target))` unchanged. `stops_line` iterates `for kind, tool, *_ in stops`.
- finish.main: `log_auto(read_stops(log, commands=True), ...)`; `stops_line(read_stops(log))` stays.
- feedback.add_auto: `command = scrub(" ".join(str(command or "").split()))`; `new_entry(..., target=target, **({"command": command} if command else {}))`. Text unchanged. Docstring and the module docstring's Library line name `command`.
- feedback.group_commands(entries): the distinct non-empty `scrub(str(e.get("command") or ""))` of the entries, first-seen order (list(dict.fromkeys(...))).
- cmd_triage text: after the `- also:` line and before `- ids:`, when `cs := group_commands(es)`: `- commands: ` + `"; ".join(f'"{c}"' for c in cs[:3])` + (f" (+{len(cs) - 3} more)" if len(cs) > 3 else "").
- _group_json: add `"commands": group_commands(es)`.
**Probe entry:** none (a library and CLI over an inbox file; its cases are the named tests above)

## Review Focus

Package feedback (CLI, file I/O): data (the command reaches the entry once, scrubbed, one line; 3-tuple callers unchanged), CLI output (the `- commands:` line, its cut at three, the JSON key), grouping (different commands, one group; a hand-written group shows a joined block's command). Cases are in T1.

## Self-review

Coverage: spec 1, 2, 3 map to T1. Placeholders: none. One task, so no shared files and no edges. Measurable fields set. Probe entry none with reason.
