"""#1205: the mutation tree's first run builds from scratch; sl mutate, the reviewer rule and docs/tools.md say so."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines()
REVIEWER = (ROOT / "agents" / "package-reviewer.md").read_text(encoding="utf-8")
MUTATE = (ROOT / "skills" / "subagent-driven-development" / "scripts" / "../../../src/superlite/workflow/mutate.py").read_text(encoding="utf-8")


def row(prefix):
    (line,) = [ln for ln in TOOLS if ln.startswith(prefix)]
    return line


def test_reviewer_rule_runs_the_mutation_check_in_the_background():
    assert REVIEWER.count("`cd` into it and run `<abs sl> run_tests --fast PATHS --background`, then its `wait:` line in the foreground, to see the failure") == 1
    assert REVIEWER.count("The tree's first run builds from scratch (no build output survives a copy into a new path), so on a compiled stack it takes about twice a warm run; its wait is priced for that.") == 1


def test_mutate_prints_a_background_run_line():
    assert 'run_tests --fast PATHS --background")' in MUTATE
    assert "It copies no build output" in MUTATE


def test_tools_rows_name_the_cold_build():
    assert "`run:` (`run_tests --fast PATHS --background` in the tree)" in row("| `mutate` (#1178) |")
    assert "It copies no build output: a cloned SwiftPM `.build` or DerivedData rebuilds everything in the new path (measured, #1205)" in row("| `mutate` (#1178) |")
    rt = row("| `run_tests` mutation tree (#1178) |")
    assert "prices its wait for the cold build (#1205)" in rt
    assert "`run_tests: first run in a fresh mutation tree builds from scratch: predicted N s (<source>)`" in rt
    assert rt.endswith(" |")
    assert "`cold_factor(config, coef)` (#1205)" in row("| `predict` |")
