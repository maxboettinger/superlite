# B484: a checker verifies its recorded throwaways reach a remote run (#1507)

**Goal:** a checker that runs a recorded throwaway (a driver script, a snapshot test) through `maxapp remote` first checks that the run will send each recorded file, so an ignore line another session adds (`.git/info/exclude`, `.gitignore`) can no longer cost a lost remote run with `MODULE_NOT_FOUND`.
**Architecture:** `render_edit.py` gains a `verify` subcommand that asks git with the same file list `maxapp remote` ships (`git ls-files --cached --others --exclude-standard`) and names the ignore rule for each recorded file it would leave behind; `agents/checker.md` gains a `## Remote runs` section that runs it before each remote run; the SDD `fleet.md` tells the coordinator what a `not sent` line means.
**Tech stack:** Python 3.10+ stdlib, pytest through `sl run_tests`.
**Spec:** docs/plans/2026-12-09-checker-remote-sync-b484.md (this file, section Design); issue #1507.
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: agents/checker.md, skills/subagent-driven-development/fleet.md, skills/subagent-driven-development/scripts/render_edit.py, docs/tools.md (the `render_edit` row only) and the new test files named in the tasks. Never edit tests/scripts/test_docs_checker_600.py (another batch holds it) or any other existing test.
- Every new or changed code line in render_edit.py keeps the trailing `# O(...)` complexity comment the existing lines carry; render_edit stays hand-parsed (no argparse) and stdlib only.
- Existing tests stay green unchanged, in particular tests/scripts/test_render_edit_547.py, test_checker_agent_600.py, test_checker_captures_1495.py, test_docs_checker_600.py, test_docs_b118.py and test_doc_contract_parsers.py.
- Standing note from main (follow it): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b484-checker-throwaway-remote-sync/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

**Cause (#1507):** `maxapp remote` (max-core `tools/maxapp-remote`, the file list at its `git ls-files -z --cached --others --exclude-standard` call) ships tracked files plus untracked files git does not ignore, and only those that exist. A checker's new throwaway is untracked, so an ignore line naming it drops it from the next remote run; a tracked file stays shipped whatever the ignore files say.

**Fix (main's ruling: verify recorded files reached remote):** `sl render_edit verify [--plan P]` reads the run's `render-edits.json` and asks git, in one `ls-files` call over the recorded paths (literal pathspecs), which of them a remote run ships. It prints one line per recorded file, sorted:
- `sent <file>`: listed, so a remote run ships it;
- `absent <file>`: not in the tree (a throwaway not written yet, or a deleted one): the remote run lacks it as the local tree does, so it is no failure;
- `not sent <file>: ignored by <source>:<line>:<pattern>` (from one `git check-ignore -v -z` call), or `not sent <file>: git does not list it` when no ignore rule matches (a file inside a nested repository).
Exit 1 when any line is `not sent`, else 0; nothing recorded prints `nothing recorded`, exit 0; outside a git repository exit 2 as today.

The checker runs it right before every remote run while a throwaway is recorded (an ignore line can appear between two runs, as in #1507). Exit 1: it starts no run, and that check is NOT REACHABLE naming the `not sent` line; it never edits an ignore file. The coordinator takes the file's line out of the named ignore file and sends the check again.

Ruling: a local check with the same `git ls-files` rule `maxapp remote` uses, not a second remote job that lists the sandbox's files: a remote job waits in mxn's queue and costs a slot per check, and the selection rule is the same git call (lead's ruling).
Ruling: `verify` is a new subcommand, not a flag on `status`: `status` exits 1 whenever anything is recorded (commit_task and finish depend on that), while `verify` exits 1 only when a file would be left behind (lead's ruling).
Ruling: `render_edit start` stays unchanged; an ignore line can appear after `start`, so only a check right before each run catches #1507 (lead's ruling).
LAYERS: unit, headless, evals

## Main diagram

```mermaid
flowchart LR
  C[checker] -->|render_edit start| R[render-edits.json]
  C -->|render_edit verify| V[verify]
  V -->|reads| R
  V -->|ls-files --cached --others --exclude-standard| G[git]
  V -->|check-ignore -v| G
  V -->|exit 0| M[maxapp remote run]
  V -->|exit 1| N[C n NOT REACHABLE]
```

## File structure

- skills/subagent-driven-development/scripts/render_edit.py: the `verify` subcommand next to start, restore and status.
- tests/scripts/test_render_edit_verify_1507.py: verify's behaviour on a real git repository.
- docs/tools.md: the `render_edit` row names `verify`.
- agents/checker.md: `## Remote runs` section.
- skills/subagent-driven-development/fleet.md: one `- Checker remote runs (#1507):` bullet after the `- Checker command check (#1157):` bullet.
- tests/scripts/test_checker_remote_verify_1507.py: pins the checker and fleet.md text.

## Task graph

```mermaid
flowchart LR
  T1[render_edit verify]
  T2[checker and fleet text]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 render_edit verify :t1, 0, 228s
  section lane 2
  T2 checker and fleet text :t2, 0, 205s
```

critical path: T1 (3.8 min) · peak width 2 · predicted build 3.8 min · predicted total ≈ 16.7 min

## render_edit verify

**Probe entry:** none (render_edit.main reads the cwd's git repository and run folder; its cases are named tests in T1)

### T1 render_edit verify · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/render_edit.py, tests/scripts/test_render_edit_verify_1507.py, docs/tools.md
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Consumes:** render_edit.applied(sd) -> list[str] (existing) · render_edit._git(root, *args) -> CompletedProcess (existing)
**Produces:** render_edit.verify(root: Path, sd: Path) -> int
**Review Focus:** file: `test_verify_glob_name_literal`: a recorded `Demo/a[b].mjs` with an ignore line `Demo/ab.mjs` for a sibling is `sent`, not matched as a glob; encoding: `test_verify_names_ignore_rule`: the `not sent` line carries git's `<source>:<line>:<pattern>`.
**Test code (verbatim):**
```python
"""#1507: `sl render_edit verify` names each recorded throwaway a `maxapp remote` run would leave behind."""
from __future__ import annotations

import os
import subprocess

import render_edit
from test_render_edit_547 import repo


def _exclude(r, *lines):
    p = r / ".git" / "info" / "exclude"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(x + "\n" for x in lines), encoding="utf-8")


def _env(monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)


def test_verify_nothing_recorded(tmp_path, monkeypatch, capsys):
    _env(monkeypatch)
    repo(tmp_path, monkeypatch)
    assert render_edit.main(["verify"]) == 0
    assert capsys.readouterr().out == "nothing recorded\n"


def test_verify_new_file_sent(tmp_path, monkeypatch, capsys):
    _env(monkeypatch)
    r = repo(tmp_path, monkeypatch)
    assert render_edit.main(["start", "Demo/driver.mjs"]) == 0
    (r / "Demo" / "driver.mjs").write_text("x\n", encoding="utf-8")
    capsys.readouterr()
    assert render_edit.main(["verify"]) == 0
    assert capsys.readouterr().out == "sent Demo/driver.mjs\n"


def test_verify_names_ignore_rule(tmp_path, monkeypatch, capsys):
    _env(monkeypatch)
    r = repo(tmp_path, monkeypatch)
    assert render_edit.main(["start", "Demo/driver.mjs"]) == 0
    (r / "Demo" / "driver.mjs").write_text("x\n", encoding="utf-8")
    _exclude(r, "# local", "driver.mjs")
    capsys.readouterr()
    assert render_edit.main(["verify"]) == 1
    assert capsys.readouterr().out == "not sent Demo/driver.mjs: ignored by .git/info/exclude:2:driver.mjs\n"


def test_verify_tracked_file_sent_despite_exclude(tmp_path, monkeypatch, capsys):
    _env(monkeypatch)
    r = repo(tmp_path, monkeypatch)
    assert render_edit.main(["start", "Demo/Seed.swift"]) == 0
    (r / "Demo" / "Seed.swift").write_text("let a = 2\n", encoding="utf-8")
    _exclude(r, "Seed.swift")
    capsys.readouterr()
    assert render_edit.main(["verify"]) == 0
    assert capsys.readouterr().out == "sent Demo/Seed.swift\n"


def test_verify_absent_and_mixed(tmp_path, monkeypatch, capsys):
    _env(monkeypatch)
    r = repo(tmp_path, monkeypatch)
    assert render_edit.main(["start", "Demo/a.mjs", "Demo/b.mjs", "Demo/c.mjs"]) == 0
    (r / "Demo" / "a.mjs").write_text("a\n", encoding="utf-8")
    (r / "Demo" / "b.mjs").write_text("b\n", encoding="utf-8")
    (r / ".gitignore").write_text("b.mjs\n", encoding="utf-8")
    capsys.readouterr()
    assert render_edit.main(["verify"]) == 1
    assert capsys.readouterr().out == (
        "sent Demo/a.mjs\n"
        "not sent Demo/b.mjs: ignored by .gitignore:1:b.mjs\n"
        "absent Demo/c.mjs\n")


def test_verify_glob_name_literal(tmp_path, monkeypatch, capsys):
    _env(monkeypatch)
    r = repo(tmp_path, monkeypatch)
    assert render_edit.main(["start", "Demo/a[b].mjs"]) == 0
    (r / "Demo" / "a[b].mjs").write_text("x\n", encoding="utf-8")
    (r / "Demo" / "ab.mjs").write_text("y\n", encoding="utf-8")
    _exclude(r, "Demo/ab.mjs")
    capsys.readouterr()
    assert render_edit.main(["verify"]) == 0
    assert capsys.readouterr().out == "sent Demo/a[b].mjs\n"


def test_verify_plan_flag_reads_that_run(tmp_path, monkeypatch, capsys):
    _env(monkeypatch)
    r = repo(tmp_path, monkeypatch)
    assert render_edit.main(["start", "Demo/driver.mjs", "--plan", str(r / "plan.md")]) == 0
    (r / "Demo" / "driver.mjs").write_text("x\n", encoding="utf-8")
    _exclude(r, "driver.mjs")
    capsys.readouterr()
    assert render_edit.main(["verify", "--plan", str(r / "plan.md")]) == 1
    assert capsys.readouterr().out.startswith("not sent Demo/driver.mjs: ignored by ")


def test_verify_outside_git(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert render_edit.main(["verify"]) == 2
    assert "not inside a git repository" in capsys.readouterr().err


def test_usage_names_verify(tmp_path, monkeypatch, capsys):
    repo(tmp_path, monkeypatch)
    assert render_edit.main(["bogus"]) == 2
    assert "verify" in capsys.readouterr().err
```
**Steps:** 1 write the test file, 2 run it: FAIL, 3 implement `verify` (dispatch in `main`, the module docstring and `USAGE` name it), 4 run: PASS, 5 docs/tools.md `render_edit` row: add `| verify` to the usage and one clause naming the `sent`, `absent` and `not sent <file>: ignored by <source>:<line>:<pattern>` lines, exit 1 when any is not sent, and that it uses the file list `maxapp remote` ships (#1507); keep the row's existing words (test_docs_b118 pins `start F`, `restore`, `status`, `finish refuses`).
**Notes:** run `git -C root --literal-pathspecs ls-files -z --cached --others --exclude-standard -- <recorded paths>` once; existing paths it does not list go to one `git -C root check-ignore -v -z --stdin` call with the paths NUL-separated on stdin (`-z` needs `--stdin`; output: source, line, pattern, path, each NUL-terminated; exit 1 means none matched). Print `source` as git gives it. A subprocess failure other than check-ignore's exit 1 is exit 2 with `render_edit: <reason>`. `verify` is a read: it writes no file.

## Checker and fleet text

**Probe entry:** none (prose only; its cases are named tests in T2)

### T2 checker and fleet text · Complexity 1 (O-1) · Est. context 30k
**Owns:** agents/checker.md, skills/subagent-driven-development/fleet.md, tests/scripts/test_checker_remote_verify_1507.py
**Components:** 1
**LOC owned:** 40
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Consumes:** none (names the `sl render_edit verify` command only)
**Produces:** none (prose)
**Review Focus:** none (fixed text)
**Test code (verbatim):**
```python
"""#1507: the checker verifies its recorded throwaways reach a remote run; fleet.md tells the coordinator what a not-sent line means."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHECKER = (ROOT / "agents" / "checker.md").read_text(encoding="utf-8")
FLEET = (ROOT / "skills" / "subagent-driven-development" / "fleet.md").read_text(encoding="utf-8")


def section(name):
    m = re.search(rf"^## {re.escape(name)}\n(.*?)(?=^## |\Z)", CHECKER, re.S | re.M)
    assert m, name
    return m.group(1)


def test_checker_remote_runs_section():
    s = section("Remote runs")
    for part in ("`maxapp remote`", "`git ls-files --cached --others --exclude-standard`", "`.git/info/exclude`",
                 "`<abs sl> render_edit verify --plan PLAN`", "`not sent <file>: <reason>`", "NOT REACHABLE",
                 "Never edit `.gitignore` or `.git/info/exclude`", "(#1507)"):
        assert part in s, part


def test_remote_runs_follows_views_section():
    order = [m.group(1) for m in re.finditer(r"^## (.+)$", CHECKER, re.M)]
    assert order.index("Remote runs") == order.index("Views no running state reaches (SwiftUI views, widget families)") + 1


def test_fleet_bullet():
    lines = FLEET.splitlines()
    i = next(n for n, x in enumerate(lines) if x.startswith("- Checker command check (#1157):"))
    b = lines[i + 1]
    assert b.startswith("- Checker remote runs (#1507):")
    for part in ("`sl render_edit verify`", "`maxapp remote`", "`not sent <file>: ignored by <rule>`", "NOT REACHABLE",
                 "send the check again"):
        assert part in b, part
```
**Steps:** 1 write the test file, 2 run it: FAIL, 3 add the text below, 4 run: PASS.
In agents/checker.md, insert this section between `## Views no running state reaches (SwiftUI views, widget families)`'s bullet and `## Screenshots` (a blank line before and after):
```markdown
## Remote runs

- A run on another machine (`maxapp remote`, or a command of your brief that calls it) gets only the files `git ls-files --cached --others --exclude-standard` lists: a recorded throwaway that `.gitignore` or `.git/info/exclude` names stays behind, and another session in ROOT may add such a line between two of your runs (#1507).
- While a throwaway is recorded, run `<abs sl> render_edit verify --plan PLAN` right before each such run. Exit 0 (only `sent` and `absent` lines): start the run. Exit 1: start no run; each `not sent <file>: <reason>` line names a file the run would leave behind, and the check that needed the run is NOT REACHABLE, naming that line. Never edit `.gitignore` or `.git/info/exclude`: the coordinator does.
```
In skills/subagent-driven-development/fleet.md, insert this line directly after the line that starts `- Checker command check (#1157):`:
```markdown
- Checker remote runs (#1507): before each `maxapp remote` run that needs a recorded throwaway, a checker runs `sl render_edit verify`, which uses the file list `maxapp remote` ships and so leaves out what `.gitignore` or `.git/info/exclude` names. A `not sent <file>: ignored by <rule>` line makes that check NOT REACHABLE: take the file's line out of the named ignore file, then send the check again.
```
**Notes:** change no other line of either file.

## Review Focus

- render_edit verify (CLI): file (literal paths, tracked versus untracked, absent files), encoding (git's NUL-separated check-ignore output), state (verify writes nothing; `status` and `restore` unchanged). Specific risk: a recorded path git does not list for another reason than an ignore rule.
- Checker and fleet text (prose): exact text from the plan.

## Self-review

Coverage: #1507's expected rule (the checker verifies before the run) is T1 plus T2. No placeholders. T1 and T2 share no file and no edge: T2 only names the command. Both are under 150 LOC.
