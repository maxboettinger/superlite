"""#1470 (B465): the fixer format rule is conditional; a project that names no format command runs no formatter."""
import json
import sys

from test_plan_tools import SCRIPTS
from test_findings_route import f, run  # noqa: F401  (the fixture)

sys.path.insert(0, str(SCRIPTS))
import findings  # noqa: E402
from test_findings_route import put  # noqa: E402

ROOT = SCRIPTS.parents[2]
RULE = ("Formatting: only when the project names a format command (its AGENTS.md, CLAUDE.md or scripts), and then only the lines of "
        "your fix: pass it only the paths of the files you changed, never run it over the whole tree, and leave a file unformatted when "
        "it would change lines outside your fix (preview with its check or diff mode); a format command that takes no paths is the "
        "coordinator's, once at the final-review gate. A project that names no format command: run no formatter at all, not even one "
        "you pick yourself (B416: a fixer ran a formatter over a whole 3,006-line file outside its fix).")


def brief(sd, name):
    return (sd / "briefs" / name).read_text(encoding="utf-8")


def test_format_rule_text():
    assert findings.FORMAT_RULE == RULE


def test_rule_is_conditional():
    for s in ("only when the project names a format command", "only the lines of your fix", "never run it over the whole tree",
              "A project that names no format command: run no formatter at all", "not even one you pick yourself", "B416",
              "a format command that takes no paths is the coordinator's, once at the final-review gate"):
        assert s in findings.FORMAT_RULE
    assert "Format only the files you changed" not in findings.FORMAT_RULE


def test_task_brief_without_format_command(run):
    root, sd, plan, report = run
    findings.route(sd, plan, [report("FR1", [f("src/a.py", 1, 1)])], "/sl/sl")
    text = brief(sd, "fix-F-T1-1.md")
    assert text.count(findings.FORMAT_RULE) == 1
    assert text.count("run no formatter at all") == 1
    assert "pass their paths to the project's format command" not in text


def test_coordinator_and_plan_free_briefs_carry_it(run):
    root, sd, plan, report = run
    (sd / "fleet.json").write_text(json.dumps({"workers": {"W1": {"state": "busy", "role": "implementer", "task": "T1"}}}))
    reports = [report("FR1", [f("src/a.py", 1, 1)])]
    findings.route(sd, plan, reports, "/sl/sl")
    assert brief(sd, "fix-F-C-1.md").count(findings.FORMAT_RULE) == 1
    free = root / "free" / ".superlite"
    free.mkdir(parents=True)
    (free / "fleet.json").write_text("{}", encoding="utf-8")
    assert findings.plan_free(free)
    put(free.parent, "src/a.py", 1, "code at 1")
    findings.route(free, free, reports, "/sl/sl")
    briefs = sorted((free / "briefs").glob("fix-*.md"))
    assert [p.read_text(encoding="utf-8").count(findings.FORMAT_RULE) for p in briefs] == [1]


def test_fixing_md_carries_the_rule():
    text = (ROOT / "skills/subagent-driven-development/fixing.md").read_text(encoding="utf-8")
    assert text.count(findings.FORMAT_RULE) == 1
    [line] = [ln for ln in text.splitlines() if ln.startswith("- **Fixer contract:**")]
    assert findings.FORMAT_RULE in line
    assert "Format only the files you changed (their paths" not in text


def test_tools_md_names_1470():
    lines = (ROOT / "docs/tools.md").read_text(encoding="utf-8").splitlines()
    assert len([ln for ln in lines if "#1470" in ln and "runs no formatter at all" in ln]) == 1
