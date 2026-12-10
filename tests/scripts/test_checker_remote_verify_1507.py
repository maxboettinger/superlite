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
                 "Never edit `.gitignore` or `.git/info/exclude`", "(#1507)", "Start the run only on exit 0",
                 "right before each such run", "Exit 1: start no run", "Any other exit: start no run",
                 "names a file the run needs"):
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
                 "send the check again", "a path no rule matches", "the global excludes file"):
        assert part in b, part
