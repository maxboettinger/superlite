"""#1325: with fleet on, main's helpers go through sl fleet spawn; the skills say so before a blocked call."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import fleet_roles  # noqa: E402

BRAIN = (ROOT / "skills" / "brainstorming" / "SKILL.md").read_text(encoding="utf-8")
MAIN = (ROOT / "skills" / "subagent-driven-development" / "backlog-main.md").read_text(encoding="utf-8")
TOOLS = (ROOT / "skills" / "using-superlite" / "references" / "claude-code-tools.md").read_text(encoding="utf-8")
HELPERS = ("research", "checker", "writer")
BRAIN_LINE = ("Fleet on (`sl fleet status`): a researcher, checker or writer is "
              "`sl fleet spawn --role research|checker|writer --brief F --plan .superlite`; Explore stays in-process.")


def test_helper_roles_are_fleet_roles():
    assert all(r in fleet_roles.ROLES for r in HELPERS)


def test_brainstorming_names_the_fleet_route():
    step2 = BRAIN.split("## 2. Explore and ask, once")[1].split("**Coverage pass**")[0]
    assert ("(broad sweeps: `superlite:researcher`; Explore on sonnet, effort low, only before a human orchestrator "
            "approves the plan, when the hook refuses the researcher)") in step2
    assert BRAIN_LINE in step2
    assert step2.index("`sl` below is ") < step2.index(BRAIN_LINE)
    assert ("For a fleet research worker that needs web pages, add `--web` to `sl fleet spawn`.") in step2
    assert "Reading for the design is research: step 2." in BRAIN


def test_brainstorming_trim_keeps_the_rules():
    assert "Do not present three approaches by default." in BRAIN
    assert '| "I know this kind of app, so it\'s bounded" | A new project is architectural. |' in BRAIN
    assert "**Bounded** (a change to a flow that already exists in the repo)" in BRAIN
    assert "as little ceremony as it allows" in BRAIN
    assert ("Fact reads count: code, research reports you did not commission, docs, web pages, "
            "other projects' ADRs, tool sources and skills you do not follow; more than 3 go to the research agent.") in BRAIN
    assert ("Read in main, uncounted: the skills you follow, the AGENTS.md files, the notes their routing rows "
            "for this task lead to and your researchers' reports.") in BRAIN


def test_backlog_main_names_the_fleet_route():
    lines = MAIN.splitlines()
    i = next(n for n, line in enumerate(lines) if line.startswith("A running lead's progress without its pane:"))
    line = lines[i + 1]
    assert line.startswith("Main's helpers: before a checker, researcher or writer, read `\"$SL\" fleet status`")
    for s in ("`fleet: on`", "always while a lead runs", "`backlog start` (and so `backlog run`) turns main's fleet on",
              "`\"$SL\" fleet spawn --role checker|research|writer --brief F --plan <checkout>/.superlite`",
              "never an in-process `Agent` call", "Explore stays in-process", "(#1325)"):
        assert s in line, s


def test_claude_code_tools_row_names_the_fleet_route():
    row = next(line for line in TOOLS.splitlines() if line.startswith("| Dispatch an agent |"))
    assert row.count("|") == 3
    for s in ("`model` and `effort`; fleet on (`sl fleet status`):", "`superlite:researcher`", "`superlite:checker`",
              "`superlite:writer`", "`sl fleet spawn --role R --brief F --plan P`",
              "(R: `research`, `checker` or `writer`; P: the plan, or `.superlite` before one exists)",
              "`../../subagent-driven-development/fleet.md`", "`Explore` stays `Agent`"):
        assert s in row, s
    assert (ROOT / "skills" / "subagent-driven-development" / "fleet.md").is_file()
