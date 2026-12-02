# B452: checker command shapes and run messages (#1442, #1443)

**Goal:** a fleet checker knows up front which command shapes stop at a permission dialog nobody answers (#1442); the checker simulator line is informational, a packet warns on a stale `--previous` rounds file, `findings rounds` never shows a dismissed finding as open, and `sl orchestrator end` names the run it ended (#1443).
**Architecture:** text in agents/checker.md; one f-string in fleet_roles.brief_warnings; a staleness check in pt_review.cmd_packet plus a per-fingerprint fold in findings.rounds_text and one fixing.md bullet; one more clause in orchestrator.end's result line; three appended docs/tools.md lines.
**Tech stack:** Python 3 stdlib, Markdown, pytest via `sl run_tests`.
**Spec:** .superlite/spec-b452.md (issues #1442, #1443).
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files: agents/checker.md, docs/tools.md (append-only: add lines at the end, never reorder, rewrite or delete one), skills/subagent-driven-development/fixing.md, scripts findings.py, fleet_roles.py, orchestrator.py, pt_review.py, the tests each task owns. Never edit another file.
- Every existing pin stays green: agents/checker.md (test_checker_agent_600.py, test_agent_rules_1385.py, test_checker_command_check_1157.py, test_docs_601_launch.py: the `launch` bullet stays the last line of `## Every check runs`), the end line prefix `orchestrator: run ended; N files moved to ` and its `; scratch folder removed` / `; N older runs trimmed` endings, the packet's `## 0b. Earlier review rounds` cap, `findings rounds` single-row output.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b452-checker-rules-and-run-messages/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

## Design

Ruling: #1442 is text only: agents/checker.md gets `## Command shape` right after `## Every check runs`; the checker launch keeps its permission flags (dontAsk would refuse xcodebuild and simctl too) and hooks/deny-worker-permission keeps its message, which the new section overrides for a checker (a refused command makes that check NOT REACHABLE; a refused build still BLOCKED) (lead's ruling).
Ruling: the Web apps server form is `run_in_background: true` for the start command, then `lsof -nP -tiTCP:<port> -sTCP:LISTEN` and `kill <PID>` as separate calls (TaskStop is denied to the checker; a background task id is no PID) (lead's ruling).
Ruling: #1443 simulator line (main's ruling: reword as informational): prefix `note:`, says no brief wording turns it off, names the agents/checker.md rule and what a brief can ask for; the checker preface is unchanged (lead's ruling).
Ruling: the stale-rounds check compares mtimes: `<root>/.superlite/findings.jsonl` modified after the `--previous` file gives one stderr warning; no ledger, an equal or older ledger, or no `--previous` prints nothing; the packet is still written, exit 0 (a stamp line in the rounds text was rejected: it breaks the #1243 pinned rounds text) (lead's ruling).
Ruling: `findings rounds` prints one line per fingerprint and round, the newest row of that round, at the place of that fingerprint's first row in the round; rows without a fingerprint each keep their line; a line of a round before the round of the fingerprint's newest ledger row, when that row is dismissed, ends ` (dismissed in round N)`; the ledger stays append-only (lead's ruling).
Ruling: #1443 orchestrator end: the code trace shows end without --plan refuses from a linked worktree of the same repository (B4, #199) and never follows a binding into another repository, so no new refusal; the line gains `; run <folder> (branch <b>, plan <p>)` after `files moved to <dest>`, before the scratch and trim tails (branch or plan left out when unknown); test_orchestrator_end_summaries.py's `endswith(str(dest))` pin moves to `files moved to {dest}; run ` (lead's ruling).
LAYERS: unit headless evals

## Main diagram

```mermaid
flowchart LR
  C["agents/checker.md: Command shape, Web apps"] --> K["fleet checker"]
  B["fleet_roles.brief_warnings"] --> N["note: the brief names simulator"]
  L["findings.jsonl"] --> P["pt_review packet --previous: stale warning"]
  L --> R["findings.rounds_text: one line per fp and round"]
  E["orchestrator.end"] --> O["run ended line names folder, branch, plan"]
```

## File structure

- agents/checker.md: `## Command shape` section, Web apps bullet (T1).
- tests/scripts/test_checker_command_shape_1442.py: T1's text tests.
- skills/subagent-driven-development/scripts/fleet_roles.py: checker simulator note (T2).
- tests/scripts/test_fleet_roles_brief_1363.py, tests/scripts/test_fleet_send_brief_rules_1363.py: T2's pins.
- skills/subagent-driven-development/scripts/pt_review.py: `stale_previous` and its print in `cmd_packet` (T3).
- skills/subagent-driven-development/scripts/findings.py: `rounds_text` fold (T3).
- skills/subagent-driven-development/fixing.md: Later rounds bullet (T3).
- tests/scripts/test_run_messages_1443.py: T3's tests.
- skills/subagent-driven-development/scripts/orchestrator.py: end line (T4).
- tests/scripts/test_orchestrator_end_names_run_1443.py (new), tests/scripts/test_orchestrator_end_summaries.py (one pin): T4.
- docs/tools.md: three appended lines (T5).

## Task graph

```mermaid
flowchart LR
  T1[checker command shape]
  T2[checker simulator note]
  T3[stale rounds file]
  T4[end names the run]
  T5[tools doc lines]
  %% taskgraph
  T2 --> T5
  T3 --> T5
  T4 --> T5
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T3 stale rounds file :t3, 0, 431s
  T5 tools doc lines :t5, 431, 361s
  section lane 2
  T4 end names the run :t4, 0, 381s
  section lane 3
  T1 checker command shape :t1, 0, 368s
  section lane 4
  T2 checker simulator note :t2, 0, 365s
```

critical path: T3 → T5 (13.2 min) · peak width 4 · predicted build 13.2 min · predicted total ≈ 28.6 min

## Checker

### T1 checker command shape · Complexity 1 (O-1) · Est. context 24k
**Owns:** agents/checker.md, tests/scripts/test_checker_command_shape_1442.py
**Components:** 1
**LOC owned:** 50
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 1.5 min (1 component, about 50 LOC, fast tests)
**Covers:** 1
**Consumes:** none (text only)
**Produces:** none (agent text)
**Review Focus:** `test_command_shape_follows_every_check_runs`, `test_refused_command_is_not_reachable`, `test_web_server_has_an_allowed_form`.
**Steps:** 1 write the test file below, 2 run: FAIL, 3 insert a new level-2 heading `Command shape` between the `launch` bullet of `## Every check runs` and `## Command checks (no running app)`, a blank line, then this body, verbatim:

```
No human answers a permission dialog in your pane: a command that needs one is refused. Shape every command so it needs none:

- One command per Bash call: no `&&`, `||`, `;`, pipes or `$(...)` that you add, no `nohup` and no trailing `&`. A start command or a command check's `run <command>` runs exactly as the brief writes it.
- Build in the foreground, Bash timeout 600000 ms; never in the background, never through a script you write. A build still running at the timeout did not build (Build).
- A server runs only in the form Web apps gives. Delete by exact path, one path per `rm`, never by a pattern.
- A refused command (a dialog answered no, a hook's block) is an answer: never retry it in another shape. The check that needed it is NOT REACHABLE, naming the command and the refusal; go on with the next check. This replaces the refusal message's "Status: BLOCKED"; a refused build still ends BLOCKED (Build), since no check can run.
```

then replace the Web apps bullet with, verbatim:

```
- Start the brief's start command on a free port as its own Bash call with `run_in_background: true` (never `nohup` or a trailing `&`). Capture with the project's browser tool (Playwright, Puppeteer) headless. Then stop the server by PID: one call `lsof -nP -tiTCP:<port> -sTCP:LISTEN` prints it, the next `kill <PID>` stops it.
```

4 run: PASS, also tests/scripts/test_checker_agent_600.py, test_agent_rules_1385.py, test_checker_command_check_1157.py, test_docs_601_launch.py.
**Test code (verbatim):**
```python
"""agents/checker.md says up front which command shapes need no permission dialog (#1442)."""
import re
from pathlib import Path

TEXT = (Path(__file__).resolve().parents[2] / "agents" / "checker.md").read_text(encoding="utf-8")


def section(name):
    m = re.search(rf"^## {re.escape(name)}\n(.*?)(?=^## |\Z)", TEXT, re.S | re.M)
    assert m, name
    return m.group(1)


def test_command_shape_follows_every_check_runs():
    heads = re.findall(r"^## (.+)$", TEXT, re.M)
    assert heads.index("Command shape") == heads.index("Every check runs") + 1
    assert heads.index("Command shape") < heads.index("Command checks (no running app)")


def test_one_command_per_call():
    s = section("Command shape")
    assert "One command per Bash call" in s
    for shape in ("`&&`", "`;`", "`nohup`", "trailing `&`", "runs exactly as the brief writes it"):
        assert shape in s, shape


def test_build_in_the_foreground():
    s = section("Command shape")
    assert "Build in the foreground, Bash timeout 600000 ms" in s


def test_refused_command_is_not_reachable():
    s = section("Command shape")
    assert "never retry it in another shape" in s
    assert "is NOT REACHABLE, naming the command and the refusal" in s
    assert "replaces the refusal message's \"Status: BLOCKED\"" in s
    assert "a refused build still ends BLOCKED" in s


def test_web_server_has_an_allowed_form():
    s = section("Web apps")
    assert "`run_in_background: true`" in s and "never `nohup` or a trailing `&`" in s
    assert "`lsof -nP -tiTCP:<port> -sTCP:LISTEN`" in s and "`kill <PID>`" in s
    assert "stop the server by PID" in s
```

### T2 checker simulator note · Complexity 1 (O-1) · Est. context 22k
**Owns:** skills/subagent-driven-development/scripts/fleet_roles.py, tests/scripts/test_fleet_roles_brief_1363.py, tests/scripts/test_fleet_send_brief_rules_1363.py
**Components:** 1
**LOC owned:** 30
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 1.5 min (1 component, about 30 LOC, fast tests)
**Covers:** 2
**Consumes:** none (existing brief_warnings)
**Produces:** none (new text of the checker line in `fleet_roles.brief_warnings(text, role, web) -> list[str]`)
**Review Focus:** `test_udid_note_is_informational`: the exact text below; the remote (#1385) line still follows it.
**Steps:** 1 in test_fleet_roles_brief_1363.py replace the first assert of `test_udid_warning_and_preface` with the test below's assert (keep its preface asserts), and in test_fleet_send_brief_rules_1363.py line 79 change `warning: the brief names simulator` to `note: the brief names simulator`; 2 run: FAIL; 3 in `brief_warnings` replace the checker line with, verbatim: `f"note: the brief names simulator {', '.join(ids)}; informational only, no brief wording turns it off: a checker uses only its own sl-check-<ROOT folder name> simulator, never one with another name (agents/checker.md, Simulators), so a brief can ask for a device type, launch arguments or a URL, not that device or its state; the checker names the device it used on its report's first line (#1363)"` (split over two source lines as now) and say "warnings and notes" in its docstring; 4 run: PASS, also tests/scripts/test_fleet_roles_remote_1385.py and test_fleet_spawn_brief_rules_1363.py.
**Test code (verbatim):**
```python
def test_udid_warning_and_preface():
    assert fr.brief_warnings(f"Check on {UDID}.", "checker", False) == [
        f"note: the brief names simulator {UDID}; informational only, no brief wording turns it off: a checker uses only its own "
        "sl-check-<ROOT folder name> simulator, never one with another name (agents/checker.md, Simulators), so a brief can ask for "
        "a device type, launch arguments or a URL, not that device or its state; the checker names the device it used on its "
        "report's first line (#1363)"]
```

## Review rounds

### T3 stale rounds file · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/pt_review.py, skills/subagent-driven-development/scripts/findings.py, skills/subagent-driven-development/fixing.md, tests/scripts/test_run_messages_1443.py
**Components:** 2
**LOC owned:** 110
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (2 components, about 110 LOC, fast tests)
**Covers:** 3
**Consumes:** finding_check.LEDGER (existing) · findings._state(r, root) -> str (existing)
**Produces:** pt_review.stale_previous(previous: str, sl: Path) -> str ("" or the warning line) · findings.rounds_text(rows: list[dict], root: Path | None = None) -> str (folded)
**Review Focus:** state: an equal mtime or a missing ledger never warns; the packet is written either way. Fold order: line at the fingerprint's first row of the round; fp-less rows all kept.
**Steps:** 1 tests below, 2 run: FAIL, 3 `stale_previous` returns `warning: --previous {previous} is older than the findings ledger {ledger} (a findings route or dismiss ran after it was written): write it again with sl findings rounds --plan PLAN --out {previous}, then rebuild the packet (#1443)` when `sl / finding_check.LEDGER` exists and its `st_mtime` is greater than the file's, else ""; `cmd_packet` prints a non-empty one to stderr after `packet_inputs`; fold `rounds_text` per the Ruling; fixing.md line 50 becomes, verbatim: ``- **Later rounds:** right before each later packet, after every `findings route` and `findings dismiss`, write `"$SL" findings rounds --plan PLAN --out FILE` and pass FILE as the packet's `--previous`; a packet built from an older file warns (#1443).`` 4 run: PASS, also tests/scripts/test_findings_rounds_task_1382.py, test_findings_brief_text_1243.py, test_packet_inline.py and every test file that reads fixing.md (`grep -l fixing.md tests/scripts`).
**Test code (verbatim):**
```python
"""#1443: a packet warns when its --previous rounds file predates the findings ledger; findings rounds never shows an
earlier row of a dismissed finding as open; fixing.md says to write the rounds file right before the packet."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from test_packet_inline import git, repo, run  # noqa: F401  (repo is a fixture)
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import findings  # noqa: E402

FIXING = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "fixing.md"


def row(**kw):
    base = {"round": 1, "id": "F-T1-1", "file": "src/a.py", "line": 3, "problem": "p", "tier": 1, "fp": "abc",
            "state": "routed", "quote": ""}
    return base | kw


def packet(repo, prev):
    (repo / "plan.md").write_text("# p\n\n## Review Focus\n- none\n", encoding="utf-8")
    return run(repo, "--plan", str(repo / "plan.md"), "--base", git(repo, "rev-parse", "HEAD"), "--previous", str(prev))


def rounds_file(repo, ledger_age=None):
    prev = repo / "prev.md"
    prev.write_text("## Round 1\n\n- F-1 a.py:3 - p (tier 1) fp abc: routed\n", encoding="utf-8")
    if ledger_age is not None:
        sd = repo / ".superlite"
        sd.mkdir(exist_ok=True)
        led = sd / "findings.jsonl"
        led.write_text('{"fp": "abc", "state": "dismissed"}\n', encoding="utf-8")
        t = prev.stat().st_mtime + ledger_age
        os.utime(led, (t, t))
    return prev


def test_packet_warns_on_a_rounds_file_older_than_the_ledger(repo):
    prev = rounds_file(repo, ledger_age=60)
    r = packet(repo, prev)
    assert r.returncode == 0, r.stderr
    assert f"warning: --previous {prev} is older than the findings ledger " in r.stderr
    assert "findings.jsonl (a findings route or dismiss ran after it was written)" in r.stderr
    assert f"sl findings rounds --plan PLAN --out {prev}, then rebuild the packet (#1443)" in r.stderr
    assert (repo / "packet.md").is_file()


def test_packet_quiet_when_the_rounds_file_is_newer_or_no_ledger(repo):
    for age in (-60, 0, None):
        r = packet(repo, rounds_file(repo, ledger_age=age))
        assert r.returncode == 0 and "is older than the findings ledger" not in r.stderr, (age, r.stderr)


def test_rounds_one_line_per_fingerprint_and_round():
    rows = [row(), row(state="dismissed", ruling="no defect")]
    assert findings.rounds_text(rows) == "## Round 1\n\n- F-T1-1 src/a.py:3 - p (tier 1) fp abc: dismissed\n"


def test_rounds_marks_an_earlier_round_of_a_dismissed_finding():
    rows = [row(), row(round=2, id="F-T1-2", repeat="F-T1-1"), row(round=2, id="F-T1-2", state="dismissed")]
    assert findings.rounds_text(rows).splitlines() == [
        "## Round 1", "", "- F-T1-1 src/a.py:3 - p (tier 1) fp abc: routed (dismissed in round 2)",
        "", "## Round 2", "", "- F-T1-2 src/a.py:3 - p (tier 1) fp abc: dismissed"]


def test_rounds_rerouted_after_dismissal_is_not_marked():
    rows = [row(state="dismissed"), row(round=2, id="F-T1-2")]
    lines = findings.rounds_text(rows).splitlines()
    assert lines[2].endswith("fp abc: dismissed") and lines[-1].endswith("fp abc: routed")


def test_rounds_keeps_other_fingerprints_and_rows_without_one():
    rows = [row(), row(fp="def", id="F-T1-2"), row(fp="", id="F-T1-3"), row(fp="", id="F-T1-4"), row(state="dismissed")]
    lines = [ln for ln in findings.rounds_text(rows).splitlines() if ln.startswith("- ")]
    assert [ln.split()[1] for ln in lines] == ["F-T1-1", "F-T1-2", "F-T1-3", "F-T1-4"]
    assert lines[0].endswith("fp abc: dismissed")


def test_fixing_says_write_the_rounds_file_right_before_the_packet():
    line = next(ln for ln in FIXING.read_text(encoding="utf-8").splitlines() if ln.startswith("- **Later rounds:**"))
    assert "right before each later packet" in line and "findings rounds --plan PLAN --out FILE" in line
    assert "a packet built from an older file warns" in line
```

## Orchestrator

### T4 end names the run · Complexity 2 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/orchestrator.py, tests/scripts/test_orchestrator_end_names_run_1443.py, tests/scripts/test_orchestrator_end_summaries.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2 min (1 component, about 70 LOC, fast tests)
**Covers:** 4
**Consumes:** orchestrator._branch(checkout: Path) -> str | None (existing) · state.bound (existing)
**Produces:** none (orchestrator.end's result line gains `; run <folder> (branch <b>, plan <p>)`)
**Review Focus:** `test_line_leaves_out_an_unknown_branch_and_plan`; `test_end_from_another_repositorys_worktree_leaves_the_bound_run` (the reported case; passes today and guards it).
**Steps:** 1 tests below, and in test_orchestrator_end_summaries.py change `assert line.endswith(str(dest))` to `assert f"files moved to {dest}; run " in line`; 2 run: FAIL; 3 in `end`, compute `branch = _branch(checkout)` once (reuse it in `info`), build `who = f"; run {Path(sd).resolve()}"` plus ` (branch B, plan P)` / ` (branch B)` / ` (plan P)` from the known parts (P = `plan_path.resolve()`), return `f"orchestrator: run ended; {moved} files moved to {dest}{who}{tail}{more}"`; 4 run: PASS, also every tests/scripts/test_orchestrator_end_*.py, test_orchestrator_worktree_guard.py, test_telemetry_run_end_933.py.
**Test code (verbatim):**
```python
"""#1443: sl orchestrator end names the run it ended (folder, branch, plan); from another repository's worktree with
no run of its own it never ends the session's bound run."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from test_plan_tools import SCRIPTS
from test_session_state import A, repo, sl, state  # noqa: F401  (repo is a fixture)

sys.path.insert(0, str(SCRIPTS))
import orchestrator  # noqa: E402


def git(where: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(where), "-c", "user.name=T", "-c", "user.email=t@example.com",
                    "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)


def run_folder(root: Path) -> Path:
    sd = root / ".superlite"
    sd.mkdir(parents=True)
    (sd / "pool.json").write_text("{}", encoding="utf-8")
    return sd


def test_line_names_folder_branch_and_plan(tmp_path):
    git(tmp_path, "init", "-q", "-b", "feat/x")
    git(tmp_path, "commit", "-q", "--allow-empty", "-m", "base")
    sd = run_folder(tmp_path)
    plan = tmp_path / "plan.md"
    plan.write_text("# p\n", encoding="utf-8")
    line = orchestrator.end(sd, str(plan))
    assert line.startswith("orchestrator: run ended; 1 files moved to ")
    assert line.endswith(f"; run {sd.resolve()} (branch feat/x, plan {plan.resolve()})")


def test_line_leaves_out_an_unknown_branch_and_plan(tmp_path):
    sd = run_folder(tmp_path / "nogit")
    assert orchestrator.end(sd).endswith(f"; run {sd.resolve()}")


def test_run_part_comes_before_the_scratch_tail(tmp_path):
    sd = run_folder(tmp_path / "nogit")
    (sd / "scratch").mkdir()
    assert orchestrator.end(sd).endswith(f"; run {sd.resolve()}; scratch folder removed")


def test_end_from_another_repositorys_worktree_leaves_the_bound_run(repo, tmp_path):
    main, _, wb = (p.resolve() for p in repo)
    assert sl(main, A, "set", "ai", "--plan", wb / "docs" / "superpowers" / "plans" / "p.md").returncode == 0
    sb = wb / ".superlite"
    (sb / "stable.json").write_text("{}\n")
    other = tmp_path / "other"
    (other / ".git").mkdir(parents=True)
    wx = other / ".claude" / "worktrees" / "wx"
    wx.mkdir(parents=True)
    (wx / ".git").write_text(f"gitdir: {other}/.git/worktrees/wx\n")
    r = sl(wx, A, "end")
    assert r.returncode == 0, r.stderr
    assert str(sb) not in r.stdout
    assert (sb / "stable.json").exists() and state.bound(A) == sb
```

## Docs

### T5 tools doc lines · Complexity 1 (O-1) · Est. context 20k
**Owns:** docs/tools.md
**Components:** 1
**LOC owned:** 3
**Tests:** fast cmd=test "$(grep -c '(#1443)' docs/tools.md)" -ge 3
**Kind:** mechanical
**Model:** haiku
**Est. time:** 1.5 min (1 component, 3 lines, docs)
**Covers:** 5
**Consumes:** none (documents T2, T3, T4)
**Produces:** none (docs)
**Review Focus:** none (docs; append-only file).
**Steps:** append these three lines at the end of docs/tools.md, verbatim, changing no other line; then run the cmd= check.

```
`fleet spawn --brief`, `fleet send --brief` and `fleet brief check` print the checker simulator line as information (#1443): `note: the brief names simulator <UDIDs>; informational only, no brief wording turns it off: ...`; a checker uses only its own `sl-check-` simulator, so a brief asks for a device type, launch arguments or a URL instead.
`pt_review packet --previous F` prints `warning: --previous F is older than the findings ledger <root>/.superlite/findings.jsonl ...` on stderr when the ledger changed after F was written (a later `findings route` or `dismiss`), and still writes the packet; `findings rounds` prints one line per fingerprint and round, the newest row's, and a line of an earlier round of a fingerprint dismissed later ends ` (dismissed in round N)` (#1443).
`sl orchestrator end` names the run it ended (#1443): `orchestrator: run ended; N files moved to <dest>; run <folder> (branch <b>, plan <p>)`, the branch or plan left out when unknown, before the `; scratch folder removed` and `; N older runs trimmed` tails.
```

## Review Focus

- checker text (agents/checker.md): prompt; risks: a rule that contradicts Command checks or Build, a pinned phrase lost. **Probe entry:** none (agent text).
- fleet_roles, findings, pt_review, orchestrator (CLI): protocol, state, file; risks: an mtime race on equal times, the fold dropping fp-less rows, the end line losing a pinned prefix or tail. **Probe entry:** none (the changed functions need a run folder and git; the named tests cover the cases).

## Self-review

Every spec section maps to a task (1 T1, 2 T2, 3 T3, 4 T4, 5 T5); no two parallel tasks share a file; T5 waits for the code it documents.
