# B385: a plain backlog plan refuses when .claude/CLAUDE.md names Jira (#1267)

**Goal:** `backlog.jira_named` reads `AGENTS.md`, `CLAUDE.md` and `.claude/CLAUDE.md` at the project root and returns the first one that names Jira; the plain-plan refusal names that file.
**Architecture:** `jira_named(root)` returns the matching file's root-relative path (str) or None, so `remembered_source`'s `if jira_named(root)` keeps working and its refusal text puts the file name where `AGENTS.md or CLAUDE.md` stood. The pinned refusal text in test_backlog_plan_source_473.py and the two docs that describe the refusal follow.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`; Markdown.
**Spec:** .superlite/spec-1267.md (GitHub issue #1267: Jira named in any of `AGENTS.md`, `CLAUDE.md`, `.claude/CLAUDE.md` gives the "names Jira" refusal, and the refusal names the file it found; add `.claude/CLAUDE.md` to the tuple at backlog.py:274, update the message at backlog.py:294, add a test with Jira named only in `.claude/CLAUDE.md`).
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: the Owns line below and this plan. SKILL.md, fleet.md (B384), docs/tools.md, run_tests.py (B386), fleet_placement.py (B387), findings.py (B388), guard_tools.py (B389) and guard_judge.py (B390) belong to other open batches: never edit them.
- Keep the repo's per-line `# O(...)` complexity comment on every new or changed code line of backlog.py.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b385-jira-named-claude-dir-memory/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

Ruling: `jira_named(root)` checks `AGENTS.md`, `CLAUDE.md`, `.claude/CLAUDE.md` in that order and returns the first file that matches `(?i)\bjira\b` as its root-relative path, else None; an unreadable file (a directory, no permission) is no match (lead's ruling: the issue's order; the first match is the file the refusal names).
Ruling: the refusal becomes `BLOCKED: no backlog source remembered and <file> names Jira; run sl backlog plan --jql "<query>" for Jira issues or --github for GitHub issues (--issues pins single issues); a plain plan then reuses the choice`; only the file part changes (lead's ruling).
Ruling: `CLAUDE.local.md` and `.claude/rules/*.md` stay unread: the issue names exactly three files, and a personal `CLAUDE.local.md` is no project source (lead's ruling).
Ruling: backlog-main.md, its rules_684 fixture line and commands/backlog.md name the three files where they named `AGENTS.md or CLAUDE.md` (or `AGENTS.md`); no open batch lists them (lead's ruling).
Ruling: one small task, built by one haiku fleet worker; no Wave 0 (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  P["sl backlog plan (no source flag)"] --> RS["remembered_source(source, root)"]
  RS -- "source stored" --> USE["reuse it"]
  RS -- "none stored" --> JN["jira_named(root)"]
  JN -- "AGENTS.md, CLAUDE.md, .claude/CLAUDE.md: first match" --> REF["BLOCKED: ... and FILE names Jira; exit 2"]
  JN -- "None" --> GH["plan from GitHub issues"]
```

## File structure

- skills/subagent-driven-development/scripts/backlog.py: `jira_named` returns the file; `remembered_source` names it (T1).
- tests/scripts/test_jira_named_claude_md_1267.py: new tests (T1).
- tests/scripts/test_backlog_plan_source_473.py: the pinned refusal names the file (T1).
- skills/subagent-driven-development/backlog-main.md, tests/scripts/fixtures/rules_684/backlog.txt, commands/backlog.md: the refusal's description (T1).

## Task graph

```mermaid
flowchart LR
  T1[jira_named reads .claude/CLAUDE.md]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 jira_named reads .claude/CLAUDE.md :t1, 0, 361s
```

critical path: T1 (6.0 min) · peak width 1 · predicted build 6.0 min · predicted total ≈ 18.5 min

## Backlog source

App type: CLI library. Categories: none (one pure file read and one message).
**Probe entry:** none (every case is a named test in T1)

### T1 jira_named reads .claude/CLAUDE.md · Complexity 1 (O-1) · Est. context 26k
**Owns:** skills/subagent-driven-development/scripts/backlog.py, tests/scripts/test_jira_named_claude_md_1267.py, tests/scripts/test_backlog_plan_source_473.py, skills/subagent-driven-development/backlog-main.md, tests/scripts/fixtures/rules_684/backlog.txt, commands/backlog.md
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Produces:** backlog.jira_named(root: Path) -> str | None (root-relative path of the first of AGENTS.md, CLAUDE.md, .claude/CLAUDE.md that names Jira)
e.g. only `.claude/CLAUDE.md` says "Tracker: Jira" -> ".claude/CLAUDE.md"
e.g. `AGENTS.md` and `.claude/CLAUDE.md` both name Jira -> "AGENTS.md"
e.g. no file names Jira -> None
**Review Focus:** `test_dot_claude_claude_md_refuses_and_names_it`: plain plan exits 2 with the `.claude/CLAUDE.md` refusal before any gh call; `test_jira_named_returns_first_file`: order AGENTS.md, CLAUDE.md, .claude/CLAUDE.md; `test_jira_named_none`: an unreadable `.claude/CLAUDE.md` (a directory) is no match.
**Steps:**
1. Create tests/scripts/test_jira_named_claude_md_1267.py with the test code below; run the verify command: FAIL.
2. backlog.py `jira_named`: signature `def jira_named(root: Path) -> str | None:`; docstring `"""The first of root/AGENTS.md, root/CLAUDE.md, root/.claude/CLAUDE.md that names Jira (its root-relative path), else None; an unreadable file does not."""`; the loop tuple becomes `("AGENTS.md", "CLAUDE.md", ".claude/CLAUDE.md")`; `return True` becomes `return f`; `return False` becomes `return None`. Keep each line's `# O(...)` comment.
3. backlog.py `remembered_source`: replace `if jira_named(root):  # O(1)` with `named = jira_named(root)  # O(1)` and `if named:  # O(1)`; the refusal string's first part becomes the f-string `f'BLOCKED: no backlog source remembered and {named} names Jira; run sl backlog plan --jql "<query>" '` (the second literal line stays as it is).
4. tests/scripts/test_backlog_plan_source_473.py: in `NO_SOURCE`, replace `AGENTS.md or CLAUDE.md names Jira` with `{} names Jira`; in `test_agents_md_jira_refuses_before_any_call` use `NO_SOURCE.format("AGENTS.md")` and in `test_claude_md_checked` `NO_SOURCE.format("CLAUDE.md")` in place of `NO_SOURCE`.
5. skills/subagent-driven-development/backlog-main.md and tests/scripts/fixtures/rules_684/backlog.txt (the same sentence in both, line 13 and line 86): replace `with nothing remembered and Jira named in the project's AGENTS.md or CLAUDE.md, a plain `plan` refuses and names `--jql` and `--github`.` with `with nothing remembered and Jira named in the project's AGENTS.md, CLAUDE.md or .claude/CLAUDE.md, a plain `plan` refuses, naming the first such file, `--jql` and `--github` (#1267).`
6. commands/backlog.md line 11: replace `when it refuses because AGENTS.md names Jira and no source is remembered` with `when it refuses because AGENTS.md, CLAUDE.md or .claude/CLAUDE.md names Jira (the refusal names the file) and no source is remembered`.
7. Run the verify command: PASS. Then run `run_tests --fast tests/scripts/test_backlog_plan_source_473.py tests/scripts/test_backlog_rules_split_684.py --task T1`: PASS.
**Test code (verbatim):**
```python
"""#1267: backlog.jira_named reads .claude/CLAUDE.md too, and the plain-plan refusal names the file that names Jira."""
import pytest

from test_backlog_cli import bk, cli, load, bl  # noqa: F401  bk is the CLI fixture


def no_source(f):
    return (f'BLOCKED: no backlog source remembered and {f} names Jira; run sl backlog plan --jql "<query>" '
            'for Jira issues or --github for GitHub issues (--issues pins single issues); a plain plan then reuses the choice')


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)


def dot_claude(root, text):
    (root / ".claude").mkdir(exist_ok=True)
    (root / ".claude" / "CLAUDE.md").write_text(text)


def test_dot_claude_claude_md_refuses_and_names_it(bk, capsys):
    dot_claude(bk.root, "Tracker: Jira project PIX")
    assert cli(capsys, "plan") == (2, no_source(".claude/CLAUDE.md") + "\n")
    assert bk.gh == []
    assert cli(capsys, "plan", "--github")[0] == 0 and load(bk).get("source") == {"tracker": "github"}
    assert cli(capsys, "plan", "--reset")[0] == 0


def test_dot_claude_word_inside_name_plans(bk, capsys):
    dot_claude(bk.root, "see jirafy.py")
    assert cli(capsys, "plan")[0] == 0


@pytest.mark.parametrize("files, named", [
    (("AGENTS.md", "CLAUDE.md", ".claude/CLAUDE.md"), "AGENTS.md"),
    (("CLAUDE.md", ".claude/CLAUDE.md"), "CLAUDE.md"),
    ((".claude/CLAUDE.md",), ".claude/CLAUDE.md"),
    (("AGENTS.md",), "AGENTS.md"),
])
def test_jira_named_returns_first_file(tmp_path, files, named):
    (tmp_path / ".claude").mkdir()
    for f in files:
        (tmp_path / f).write_text("we use JIRA")
    assert bl.jira_named(tmp_path) == named


def test_jira_named_none(tmp_path):
    assert bl.jira_named(tmp_path) is None
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "CLAUDE.md").mkdir()  # a directory: unreadable, never a match
    (tmp_path / "AGENTS.md").write_text("no tracker named here")
    assert bl.jira_named(tmp_path) is None


def test_remembered_source_names_the_file(tmp_path):
    dot_claude(tmp_path, "jira")
    assert bl.remembered_source(None, tmp_path) == (None, None, no_source(".claude/CLAUDE.md"))
    assert bl.remembered_source({"tracker": "github"}, tmp_path) == (None, None, None)
```
**Verify:** `run_tests --fast tests/scripts/test_jira_named_claude_md_1267.py --task T1`

## Self-review

Coverage: the issue's three asks (tuple, message, test) are steps 2, 3 and 1; the pinned text and docs follow in 4 to 6. No placeholders. One task, no edges.
