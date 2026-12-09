# B540: the brief check warns on writer briefs that ask for commands, and the writer reads a named command for its limits (#1702)

**Goal:** a lead learns at `fleet brief check`, `fleet spawn --brief` and `fleet send --brief` that its writer brief asks for a command the writer cannot run, and a writer whose brief names such a command (a lint) reads it for the limits it checks, so one writer turn passes the project's lint.
**Architecture:** one more branch in `fleet_roles.brief_warnings` for role writer, fed by a new `fleet_roles.writer_commands` that finds only the commands a brief asks its worker to run (a writer brief quotes commands as file content); one bullet in agents/writer.md; one paragraph in docs/fleet.md.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** .superlite/spec-1702.md
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files: skills/subagent-driven-development/scripts/fleet_roles.py (this batch's), plus agents/writer.md, docs/fleet.md and the new tests/scripts/test_fleet_roles_writer_1702.py (no started batch holds them). Never edit any other file; skills/subagent-driven-development/scripts/fleet.py and fleet_io.py belong to other batches and need no change (their brief check, spawn and send already call `brief_warnings` for every role with `sd`).
- Existing warnings keep their text, order and roles; `brief_commands`, `_note_commands`, `fleet_research_refusal` and the research warning (#1610) keep their behaviour. Existing tests in tests/scripts/test_research_bash_check_987.py, test_research_run_steps_1677.py, test_fleet_roles_brief_1363.py, test_fleet_roles_remote_1385.py, test_fleet_brief_check_1250.py, test_fleet_roles_writer_604.py and test_docs_fleet_1385.py stay green unchanged.
- `launch()` and the writer's permissions stay unchanged: the writer keeps no shell.
- Standing note from main, binding: This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b540-writer-brief-lint-limits/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

Understanding: in max-core a writer had to fix one sentence of a note; the project's note lint (`scripts/lint-notes`, 500-character lines) failed it three times because the writer has no shell and did not know the limit. The issue offers two fixes: the writer brief carries the lint limits, or the writer may run one read-only lint command named in test-cmd.json. Success: the lead is told when a writer brief asks for a command, and a writer that sees one looks up its limits itself.

Ruling: [scope] the second fix (the writer may run a lint command from test-cmd.json) is not built: the writer keeps no shell, a project's `check` command may write files (`--fix`) or run on another host, and `launch()`'s caller (fleet.py) belongs to B536; the first fix is built as a spawn-time warning plus a writer rule to read the named command's script with Read or Grep (lead's ruling).
Ruling: a writer brief counts only commands it asks its worker to run: a backticked span whose clause ends in a writer run cue (run, execute, invoke, time, benchmark, measure, pass, passes, lint, then at most two of RUN_CUE's filler words), spans of one list sharing the first span's cue, and the prose run steps `brief_commands` finds after run, execute or invoke (RUN_RUNNER, the interpreter plus backticked file pairing, RUN_STEP). Fence lines, spans without the cue and an interpreter with a script but no run verb (INTERP_SCRIPT) never count, since a writer brief quotes commands as file content. PATH is never looked up (lead's ruling).
Ruling: the writer warning lists at most 5 commands, then `, and N more`, with no per-command reason; negated candidates and lines copied from the standing note and worker-rule sentences are skipped as for research briefs (lead's ruling).

## Main diagram

```mermaid
flowchart LR
  C["fleet brief check / spawn --brief / send --brief"] -->|"text, role, web, sd"| W["fleet_roles.brief_warnings"]
  W -->|"role writer"| U["findings.unquoted(text, sd)"]
  U --> B["fleet_roles.writer_commands"]
  B --> L["warning line (#1702) on stderr"]
  A["agents/writer.md"] -->|"rule"| R["writer reads the named command for its limits"]
```

## File structure

- skills/subagent-driven-development/scripts/fleet_roles.py: `WRITER_CUE`, `writer_commands`, the writer branch of `brief_warnings`, the module docstring line.
- agents/writer.md: one bullet, the command rule.
- docs/fleet.md: one `Writer commands (#1702)` paragraph after the `Research commands (#1610)` paragraph.
- tests/scripts/test_fleet_roles_writer_1702.py: the new tests.

## Task graph

```mermaid
flowchart LR
  T1[writer command warning]
  T2[plan-pass fixes]
  %% taskgraph
  T1 -->|hard| T2
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 writer command warning :t1, 0, 810s
  T2 plan-pass fixes :t2, 810, 802s
```

critical path: T1 → T2 (26.9 min) · peak width 1 · predicted build 26.9 min · predicted total ≈ 51.8 min

## Brief check

### T1 writer command warning · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/fleet_roles.py, agents/writer.md, docs/fleet.md, tests/scripts/test_fleet_roles_writer_1702.py
**Components:** 2
**LOC owned:** 120
**Tests:** fast
**Model:** sonnet
**Est. time:** 3 min (2 components, about 120 LOC, fast tests)
**Covers:** 1, 2
**Consumes:** fleet_roles._scan(text: str, strict: bool) -> list[str] (existing) · fleet_roles._note_commands(sd: Path) -> set[str] (existing) · findings.unquoted(text: str, sd: Path | None = None) -> str (existing) · backlog_brief.NOTE_HEAD: str (existing)
**Produces:** fleet_roles.writer_commands(text: str) -> list[str] · fleet_roles.brief_warnings(text: str, role: str, web: bool, sd: Path | None = None) -> list[str]
  e.g. writer_commands("Fix the sentence; it must pass `scripts/lint-notes tools/pool.md`.") -> ["scripts/lint-notes tools/pool.md"]
  e.g. writer_commands("Write this line: `sl run_tests --full` runs the unit layer.") -> []
**Review Focus:** encoding: unbalanced backticks, an unclosed fence, `~~~` fences, CRLF line ends; deep: a 1 MB brief stays under 2 s; `writer_commands` never raises on any str.
**Test code (verbatim):** new file tests/scripts/test_fleet_roles_writer_1702.py:
```python
"""A writer brief that asks its worker to run a command warns at brief check, spawn and send; the writer reads the command for its limits (#1702)."""
import pytest

import fleet_roles as fr
from test_fleet import world  # noqa: F401

HEAD = "warning: the brief asks for commands a writer cannot run: "
TAIL = ("; a writer has no shell, so write the limits each one checks (such as a line length or a banned word) into the brief, "
        "and run them yourself on its Output file after it reports (#1702)")


@pytest.fixture(autouse=True)
def no_path(monkeypatch):
    monkeypatch.setattr(fr.shutil, "which", lambda n, *a, **k: None)


def warn(text, sd=None):
    return [w for w in fr.brief_warnings(text, "writer", False, sd=sd) if "(#1702)" in w]


@pytest.mark.parametrize("text,cmds", [
    ("Fix the sentence in tools/pool.md; it must pass `scripts/lint-notes tools/pool.md`.", ["scripts/lint-notes tools/pool.md"]),
    ("Run `scripts/lint-notes tools/pool.md` and `markdownlint tools/pool.md` on the result.",
     ["scripts/lint-notes tools/pool.md", "markdownlint tools/pool.md"]),
    ("Lint it with `scripts/lint-notes`.", ["scripts/lint-notes"]),
    ("Make it pass `scripts/lint-notes`, then run `git diff`.", ["scripts/lint-notes", "git diff"]),
    ("Then run tests/scripts/check.sh on the file.", ["tests/scripts/check.sh"]),
    ("Run pytest -q tests/a.py.", ["pytest -q tests/a.py"]),
    ("Run `scripts/lint-notes` twice: run `scripts/lint-notes`.", ["scripts/lint-notes"]),
    ("Write this line: `sl run_tests --full` runs the unit layer.", []),
    ("The doc quotes `python3 tools/x.py --dry-run` as an example.", []),
    ("Add the example with python3 tools/x.py to the note.", []),
    ("```bash\nscripts/lint-notes x.md\n```\nCopy the block above into the note.", []),
    ("~~~\nrun `scripts/lint-notes`\n~~~", []),
    ("Do not run `git commit`; never run scripts/x.sh.", []),
    ("Read `docs/fleet.md` and `fleet_roles.py:353`.", []),
    ("Run `--help`.", []),
    ("an `unclosed span and run", []),
    ("It must pass `lint x`.\r\nRun `git diff`.\r\n", ["lint x", "git diff"]),
])
def test_writer_commands(text, cmds):
    assert fr.writer_commands(text) == cmds


def test_warning_text():
    assert warn("It must pass `scripts/lint-notes tools/pool.md`; run `git diff` after.") == [
        HEAD + "`scripts/lint-notes tools/pool.md`, `git diff`" + TAIL]


def test_warning_caps_at_five():
    got = warn(" ".join("Run `lint-%d x`." % i for i in range(7)))
    assert len(got) == 1 and got[0].count("`lint-") == 5 and "`lint-4 x`, and 2 more;" in got[0]


def test_no_warning_without_a_command():
    assert warn("Output: /tmp/x.md\nWrite one sentence about the pool; quote `sl fleet status` in it.") == []


@pytest.mark.parametrize("role", ["implementer", "research", "checker", "fixer", "package-reviewer", "final-reviewer"])
def test_other_roles_get_no_writer_warning(role):
    assert [w for w in fr.brief_warnings("Lint it with `scripts/lint-notes`.", role, True) if "(#1702)" in w] == []


def test_copied_standing_note_and_worker_rules_are_skipped(tmp_path):
    import backlog_brief as bb
    sd = tmp_path / ".superlite"
    (sd / "briefs").mkdir(parents=True)
    rule = "Simulators: run `xcrun simctl erase <udid>` first; copy this sentence into every worker brief."
    (sd / "briefs" / "lead.md").write_text(
        "\n".join(["# Lead", bb.NOTE_HEAD, "    Run `python3 scripts/test_layers.py run unit` for the unit layer.", rule, ""]))
    brief = "\n".join(["Run `python3 scripts/test_layers.py run unit` for the unit layer.", rule, "It must pass `scripts/lint-notes`."])
    assert "`python3 scripts/test_layers.py run unit`" in warn(brief)[0]
    got = warn(brief, sd=sd)
    assert len(got) == 1 and "`scripts/lint-notes`" in got[0] and "python3" not in got[0] and "xcrun" not in got[0]


def test_writer_commands_is_linear():
    import time
    text = "`" * 10000 + " lint " + "``" * 5000 + "\n" + "It must pass `lint x` and read `a.py`. " * 20000
    t0 = time.perf_counter()
    fr.writer_commands(text)
    assert time.perf_counter() - t0 < 2.0


def test_brief_check_cli_warns_for_writer(world, capsys):  # noqa: F811
    import fleet
    b = world.sd / "briefs" / "W1.md"
    b.parent.mkdir(exist_ok=True)
    b.write_text(f"Output: {world.sd}/briefs/W1-out.md\nFix one sentence; it must pass `scripts/lint-notes x.md`.\n")
    assert fleet.main(["brief", "check", str(b), "--role", "writer", "--plan", str(world.sd)]) == 0
    assert HEAD + "`scripts/lint-notes x.md`" + TAIL in capsys.readouterr().err


def test_writer_agent_reads_the_named_command():
    text = (fr.AGENTS / "writer.md").read_text(encoding="utf-8")
    assert "(#1702)" in text and "Read or Grep" in text


def test_docs_fleet_names_writer_commands():
    from pathlib import Path
    doc = (Path(fr.__file__).resolve().parents[3] / "docs" / "fleet.md").read_text(encoding="utf-8")
    assert "Writer commands (#1702)" in doc and "warning: the brief asks for commands a writer cannot run" in doc
```
**Steps:** 1 write the tests, 2 run: FAIL, 3 implement, 4 run: PASS, also tests/scripts/test_research_bash_check_987.py, test_research_run_steps_1677.py, test_fleet_roles_brief_1363.py, test_fleet_roles_remote_1385.py, test_fleet_brief_check_1250.py, test_fleet_roles_writer_604.py and test_docs_fleet_1385.py.
**Notes:**
- `writer_commands`: give `_scan` a keyword `writer: bool = False` (or a sibling helper that shares `_spans`, `_prose_runs`, `RUN_STEP`, `NEGATION` and `CLAUSE_END`); with it, fence lines are skipped, a span counts only when `WRITER_CUE` ends its clause (earlier spans removed, list spans sharing the verdict as today) and it is not negated, a span whose first word starts with `-` is skipped, `INTERP_SCRIPT` counts in neither spans nor prose, and `first_ok`/`shutil.which` is never called. `brief_commands` and `_note_commands` results stay byte-identical.
- `WRITER_CUE`: RUN_CUE's pattern with `pass|passes|lint` added to the verb group.
- `brief_warnings`: a `role == "writer"` branch after the research branch, judged on `writer_commands(findings.unquoted(text, sd))` minus `_note_commands(sd)` (when `sd` is given), message `HEAD + ", ".join(cmds[:CMD_CAP]) + more + TAIL` with `more = ", and %d more" % (len - CMD_CAP)` and each command in backticks, as the test's HEAD and TAIL constants say.
- agents/writer.md, new bullet after the `You have no shell` bullet: `- A command your brief asks you to run (a lint, a check) you cannot run: read its script with Read or Grep for the limits it checks (a line length, banned words, required headings), write within them, and name those limits in your report (#1702).`
- docs/fleet.md, new paragraph after `Research commands (#1610)`: `Writer commands (#1702): for a writer brief that asks its worker to run a command, \`fleet brief check\`, \`fleet spawn --brief\` and \`fleet send --brief\` print \`warning: the brief asks for commands a writer cannot run: ...\` on stderr (at most five); the brief still goes out. A writer has no shell, so the lead writes the limits each command checks (such as a line length) into the brief and runs the command on the Output file after the writer reports; a writer whose brief names one reads its script with Read or Grep for those limits (agents/writer.md). Only commands the brief asks to run count, since a writer brief quotes commands as file content: a backticked span right after run, execute, invoke, time, benchmark, measure, pass or lint (at most two filler words between; spans of one list share the cue) and a prose run step as for research briefs. Fence lines, spans without that cue and an interpreter with a script but no run verb do not count; negated ones and lines copied from the standing note and worker-rule sentences are skipped.`

### T2 plan-pass fixes · Complexity 3 (O-1) · Est. context 35k
**Owns:** skills/subagent-driven-development/scripts/fleet_roles.py, agents/writer.md, docs/fleet.md, tests/scripts/test_fleet_roles_writer_1702.py
**Components:** 2
**LOC owned:** 90
**Tests:** fast
**Model:** sonnet
**Est. time:** 3 min (2 components, about 90 LOC, fast tests)
**Covers:** 1, 2
**Consumes:** fleet_roles.writer_commands(text: str) -> list[str] (T1) · fleet_roles.brief_warnings(text: str, role: str, web: bool, sd: Path | None = None) -> list[str] (T1) · fleet_roles._runner_text(line: str, runner: str, end: int) -> str (existing)
**Produces:** fleet_roles.writer_commands(text: str) -> list[str]
  e.g. writer_commands("Run scripts/lint-notes tools/pool.md.") -> ["scripts/lint-notes tools/pool.md"]
  e.g. writer_commands("Do not lint it with `scripts/lint-notes`.") -> []
**Review Focus:** encoding: a path step next to a backticked span, CRLF; deep: doubling the brief at most triples the time.
**Test code (verbatim):** in tests/scripts/test_fleet_roles_writer_1702.py replace `TAIL` with the value below, replace `test_writer_commands_is_linear` with the one below, then append the other tests:
```python
TAIL = ("; a writer has no shell, so write the limits any check among them enforces (such as a line length or a banned word) "
        "into the brief, and run that check yourself on its Output file after it reports (#1702)")


@pytest.mark.parametrize("text,cmds", [
    ("Run scripts/lint-notes tools/pool.md.", ["scripts/lint-notes tools/pool.md"]),
    ("Then execute ./lint --strict on the note.", ["./lint --strict"]),
    ("Invoke tools/check-notes <file> after the edit.", ["tools/check-notes <file>"]),
    ("Then run tests/scripts/check.sh on the file.", ["tests/scripts/check.sh"]),
    ("Run docs/fleet.md through the review.", []),
    ("Do not run scripts/lint-notes on other files.", []),
    ("Do not lint it with `scripts/lint-notes`.", []),
    ("Never run the command `scripts/lint-notes x.md`.", []),
    ("Write this line in a fence:\n```\nRun `sl run_tests --full` before shipping.\n```", []),
])
def test_writer_commands_plan_pass(text, cmds):
    assert fr.writer_commands(text) == cmds


def test_research_negation_unchanged():
    assert fr.brief_commands("Never run the command `pytest -q x`.") == ["pytest -q x"]


def test_writer_commands_is_linear():
    from test_research_bash_check_987 import _assert_linear
    _assert_linear(fr.writer_commands, lambda n: "It must pass `lint x`, run scripts/lint-notes a/b and read `a.py`. " * n + "\n", 10000)
    _assert_linear(fr.writer_commands, lambda n: "`" * n + " lint " + "``" * n + "\n", 5000)


def _writer_brief(sd, out):
    (sd / "briefs").mkdir(exist_ok=True)
    b = sd / "briefs" / "W1.md"
    b.write_text(f"Output: {out}\nFix one sentence; it must pass `scripts/lint-notes x.md`.\n")
    return b


def test_spawn_brief_warns_for_writer(world, capsys, monkeypatch):  # noqa: F811
    import fleet
    import fleet_io
    fleet.main(["on"])
    capsys.readouterr()
    sent = []
    monkeypatch.setattr(fleet, "_spawn", lambda *a, **k: {"id": "W1"})
    monkeypatch.setattr(fleet.ml, "gate", lambda *a, **k: None)
    monkeypatch.setattr(fleet_io, "send_brief", lambda *a, **k: sent.append(a))
    b = _writer_brief(world.sd, world.sd / "briefs" / "W1-out.md")
    assert fleet.main(["spawn", "--brief", str(b), "--role", "writer", "--plan", str(world.sd)]) == 0
    assert HEAD + "`scripts/lint-notes x.md`" + TAIL in capsys.readouterr().err
    assert len(sent) == 1
```
Also one test `test_send_brief_warns_for_writer(io_world, capsys)`: register W1 as a writer whose launch argv is `["claude", *fr.launch("writer", None, {}, output=str(out))["argv"]]` with `out = io_world.proj.resolve() / ".superlite" / "briefs" / "W1-out.md"` (`setw` from tests/scripts/test_fleet_send_brief_outside_1024.py, `io` and the `world` fixture from tests/scripts/test_fleet_io.py, as `test_send_brief_skips_copied_note` in tests/scripts/test_research_bash_check_987.py does), write `_writer_brief(io_world.sd, out)`, assert `io.main(["send", "W1", "--brief", str(b)]) == 0` and `HEAD + "`scripts/lint-notes x.md`" + TAIL` in stderr. Keep every T1 test case; only `TAIL` and the linear test change.
**Steps:** 1 write the tests, 2 run: FAIL, 3 implement, 4 run: PASS, also tests/scripts/test_research_bash_check_987.py, test_research_run_steps_1677.py and test_docs_fleet_1385.py.
**Notes:**
- Path step, writer mode only: in the code-span-blanked prose, `\b(?:run|execute|invoke)\s+(?:(?:the|a)\s+)?` then a relative path word that holds a `/` and whose last part has no extension or a `SCRIPT_EXT` one (`scripts/lint-notes`, `./lint`, `tools/x.sh`; not `docs/fleet.md`) counts, with its arguments taken by `_runner_text(line, path, end)`; skip a position `RUN_STEP` or `RUN_RUNNER` already took, and a negated one (the existing `negated` helper). No PATH lookup. `brief_commands` stays byte-identical.
- Negation at the cue, writer mode only: a span is negated also when `NEGATION` matches the clause text before the `WRITER_CUE` match's start (`Do not lint it with`, `Never run the command`). The research scan keeps today's rule (`test_research_negation_unchanged`).
- `brief_warnings` writer tail: the new `TAIL` text above.
- agents/writer.md, the #1702 bullet becomes: `- A command your brief asks you to run (a lint, a check) you cannot run: read its script, or the configuration it reads, with Read or Grep for the limits it checks (a line length, banned words, required headings), write within them, and name those limits in your report; when neither shows them, name the limits you could not find (#1702).`
- docs/fleet.md `Writer commands (#1702)` paragraph: the lead writes into the brief the limits a check among the commands enforces and runs that check on the Output file after the writer reports; the writer reads the command's script or configuration; a prose run step also counts a relative path with a `/` right after run, execute or invoke (no extension or a script extension); a negation before the cue counts (`Do not lint it with`); text the writer should copy that holds a run instruction goes in a fenced block, since fence lines never count.

## Review Focus

Package brief check: library; categories encoding, deep. Risks: false warnings on writer briefs that quote commands as file content (the parametrized negatives), the copied standing note, regressions in `brief_commands` (the research tests).
**Probe entry:** call=fleet_roles.writer_commands

## Self-review

Coverage: spec section 1 (the lead knows the limits belong in the brief) and section 2 (the writer looks them up itself) map to T1's warning tests and its agents/writer.md test. One task: the warning, the writer rule and the doc paragraph are one test cycle.
