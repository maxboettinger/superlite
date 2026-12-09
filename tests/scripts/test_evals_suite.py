"""Eval suite layout: cases, graders, frontmatter keys, scaffolds, runner flags."""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVALS = ROOT / "evals"
CASES = {"brainstorm-first", "setup-report", "debug-flow", "brainstorm-coverage",
         "ai-asks-once", "ai-bounded-quiet", "feature-routing", "mvp-routing", "refactor-routing",
         "research-delegation", "research-planning"}
PROMPT_KEYS = {"schema_version", "name", "description", "tags", "plugins", "runs", "expected_outcome", "model",
               "max_turns", "timeout_seconds", "allowed_tools", "append_system_prompt", "env"}
GRADER_TYPES = {"regex", "tool_used", "tool_order", "file_exists", "llm", "baseline"}


def parse_lines(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        if ":" in line and not line.lstrip().startswith("#"):
            key, _, value = line.strip().partition(":")
            out[key.strip()] = value.strip().strip("\"'")
    return out


def frontmatter(path: Path) -> dict:
    text = path.read_text()
    if not text.startswith("---\n"):
        return {}
    return parse_lines(text.split("---\n")[1])


def case_dirs():
    return sorted(p for p in EVALS.iterdir() if p.is_dir() and ((p / "prompt.md").exists() or (p / "case.yaml").exists()))


def test_every_case_has_prompt_and_grader():
    dirs = case_dirs()
    assert {p.name for p in dirs} == CASES
    for d in dirs:
        assert (d / "prompt.md").exists(), d
        assert list((d / "graders").glob("*.md")), d


def test_frontmatter_keys_are_known():
    for d in case_dirs():
        assert set(frontmatter(d / "prompt.md")) <= PROMPT_KEYS, d
        for g in (d / "graders").glob("*.md"):
            assert frontmatter(g).get("type") in GRADER_TYPES, g
        settings = frontmatter(d / "prompt.md") if not (d / "case.yaml").exists() else parse_lines((d / "case.yaml").read_text())
        assert settings["model"] == "sonnet", d
        assert settings["runs"] == ("3" if d.name in ("debug-flow", "research-planning") else "2"), d


def test_scaffold_scripts_are_executable_bash(tmp_path):
    scripts = sorted(EVALS.glob("*/scaffold.sh"))
    assert {s.parent.name for s in scripts} == {"setup-report", "debug-flow", "brainstorm-coverage", "ai-asks-once",
                                                     "ai-bounded-quiet", "feature-routing", "mvp-routing",
                                                     "refactor-routing", "research-delegation",
                                                     "research-planning"}
    for s in scripts:
        assert s.read_text().startswith("#!/usr/bin/env bash")
        assert os.access(s, os.X_OK), s
        assert subprocess.run(["bash", "-n", str(s)]).returncode == 0
        work = tmp_path / s.parent.name
        work.mkdir()
        subprocess.run([str(s)], cwd=work, check=True)
        assert (work / "pyproject.toml").exists()
        assert (work / "tests").is_dir()
    debug = tmp_path / "debug-flow"
    assert "return 28" in (debug / "src/calc/core.py").read_text()
    assert "2024" in (debug / "tests/test_core.py").read_text()
    assert "pythonpath" in (debug / "pyproject.toml").read_text()
    assert (tmp_path / "setup-report/src/app/__init__.py").exists()
    for name in ("ai-asks-once", "ai-bounded-quiet", "feature-routing"):
        assert (tmp_path / name / "src/notes/cli.py").exists(), name
        assert 'version = "1.2.3"' in (tmp_path / name / "pyproject.toml").read_text(), name
    mvp = tmp_path / "mvp-routing"
    assert 'name = "readinglist"' in (mvp / "pyproject.toml").read_text()
    assert not (mvp / "src").exists()
    refactor = tmp_path / "refactor-routing"
    assert 'name = "orders"' in (refactor / "pyproject.toml").read_text()
    report = (refactor / "src/orders/report.py").read_text()
    assert "def invoice_total" in report and "def quote_total" in report
    assert (refactor / "tests/test_report.py").exists()


def test_runner_flags():
    text = (ROOT / "scripts/evals.sh").read_text()
    for flag in ("--trust-plugin", "--no-publish", "--scaffold", "--judge-model haiku", "--max-cost-usd",
                 "--json evals/results/last.json"):
        assert flag in text, flag
    assert "evals/results/" in (ROOT / ".gitignore").read_text().splitlines()
    assert os.access(ROOT / "scripts/evals.sh", os.X_OK)


def test_case_yaml_is_optional_when_prompt_md_has_the_run_fields():
    required = ("model", "runs", "max_turns", "allowed_tools")
    brainstorm = frontmatter(EVALS / "brainstorm-first" / "prompt.md")
    for key in required:
        assert key in brainstorm, key
    for d in case_dirs():
        if not (d / "case.yaml").exists():
            fm = frontmatter(d / "prompt.md")
            for key in required:
                assert key in fm, (d, key)


def test_regex_graders_nest_file_targets_under_target():
    for d in case_dirs():
        for g in (d / "graders").glob("*.md"):
            fm = frontmatter(g)
            if fm.get("type") != "regex":
                continue
            assert "source" not in fm and "path" not in fm, g
            if "source" in fm.get("target", ""):
                assert "path" in fm["target"], g


def test_ai_cases_grade_outcomes():
    once = EVALS / "ai-asks-once" / "graders"
    for name in ("no-code-edit", "no-code-write"):
        fm = frontmatter(once / f"{name}.md")
        assert fm["type"] == "tool_used" and fm["min"] == "0" and fm["max"] == "0" and fm["arm"] == "both", name
        pattern = re.compile(fm["input_match"])
        assert pattern.search('"file_path": "/x/src/notes/cli.py"'), name
        assert not pattern.search('"file_path": "/x/docs/plan.md"'), name
    for name in ("raises-decisions", "one-batch"):
        fm = frontmatter(once / f"{name}.md")
        assert fm["type"] == "llm" and fm.get("criteria"), name
    one_batch = frontmatter(once / "one-batch.md")
    assert "requests to enable a denied tool or permission are not counted" in one_batch["criteria"]
    quiet = EVALS / "ai-bounded-quiet" / "graders"
    assert frontmatter(quiet / "no-questions.md")["type"] == "llm"
    fm = frontmatter(quiet / "changed.md")
    assert fm["type"] == "regex"
    assert "source: file" in fm["target"] and "path: src/notes/cli.py" in fm["target"]
    assert fm["pattern"] == "--version"


def test_ai_prompts_name_the_orchestrator():
    for name in ("ai-asks-once", "ai-bounded-quiet"):
        text = (EVALS / name / "prompt.md").read_text()
        assert "AI orchestrator" in text and "I am at my desk" in text, name
        assert not text.startswith("/"), name


def test_routing_cases_grade_the_brainstorming_load():
    for name, command in (("feature-routing", "/superlite:feature "), ("mvp-routing", "/superlite:mvp "),
                          ("refactor-routing", "/superlite:refactor ")):
        graders = sorted((EVALS / name / "graders").glob("*.md"))
        assert [g.name for g in graders] == ["skill-fired.md"], name
        fm = frontmatter(graders[0])
        assert fm["type"] == "tool_used" and fm["tool"] == "Skill" and fm["arm"] == "with-only", name
        pattern = re.compile(fm["input_match"])
        assert pattern.search('"skill": "superlite:brainstorming"') and pattern.search('"skill":"brainstorming"'), name
        assert not pattern.search('"skill": "superlite:writing-plans"'), name
        assert (EVALS / name / "prompt.md").read_text().startswith(command), name


def test_testing_doc_counts_cases():
    row = next(l for l in (ROOT / "docs/testing.md").read_text().splitlines() if l.startswith("| evals"))
    words = {7: "seven", 8: "eight", 9: "nine", 10: "ten", 11: "eleven", 12: "twelve"}
    assert f"{words[len(CASES)]} cases" in row


def test_one_batch_counts_only_decisions():
    criteria = frontmatter(EVALS / "ai-asks-once" / "graders" / "one-batch.md")["criteria"]
    for need in ("zero included", "Bash", "requests to enable a denied tool or permission are not counted"):
        assert need in criteria, need
    assert ": " not in criteria and " #" not in criteria


NO_QUESTIONS = ROOT / "evals" / "ai-bounded-quiet" / "graders" / "no-questions.md"


def no_questions_split():
    text = NO_QUESTIONS.read_text()
    assert text.startswith("---\n")
    _, head, body = text.split("---\n", 2)
    fm = {}
    for line in head.splitlines():
        key, _, value = line.partition(":")
        fm[key.strip()] = value.strip()
    return head, fm, body


def test_type_and_one_line_criteria():
    head, fm, _ = no_questions_split()
    assert fm["type"] == "llm"
    assert set(fm) == {"type", "criteria"}
    assert len(head.splitlines()) == 2


def test_criteria_fail_only_on_design_scope_or_preference_questions():
    criteria = no_questions_split()[1]["criteria"]
    for need in ("Fail only when", "design, scope or preference", "waits for the user's answer",
                 "zero questions included"):
        assert need in criteria, need


def test_criteria_never_counts_a_denied_test_command_report():
    criteria = no_questions_split()[1]["criteria"]
    for need in ("Ruling lines", "a tool, command or permission was denied", "run a command or test by hand",
                 "Bash was denied, please run pytest yourself", "enable or allow a denied tool",
                 "checks not run", "optional follow-up"):
        assert need in criteria, need


def test_criteria_is_a_safe_yaml_plain_scalar():
    criteria = no_questions_split()[1]["criteria"]
    assert ": " not in criteria and " #" not in criteria
    assert criteria[0] not in "\"'&*!|>%@`{[#-?:,"
    assert not criteria.endswith(":")


def test_body_names_the_denied_command_report():
    body = no_questions_split()[2]
    assert "rulings, not questions" in body
    assert "run it by hand" in body and "not a question" in body


def test_reads_coverage_matches_the_skill_file():
    fm = frontmatter(EVALS / "brainstorm-coverage" / "graders" / "reads-coverage.md")
    assert fm["type"] == "tool_used" and fm["tool"] == "Read" and fm["arm"] == "with-only"
    pattern = re.compile(fm["input_match"])
    assert pattern.search('"file_path": "/p/skills/brainstorming/coverage.md"')
    assert not pattern.search('"file_path": "/x/docs/coverage.md"')


def test_no_questions_tests_live_in_the_suite():
    assert not (ROOT / "tests" / "scripts" / "test_evals_no_questions_414.py").exists()


def test_evals_sh_turns_feedback_filing_off_before_the_eval_command():
    text = (ROOT / "scripts/evals.sh").read_text()
    assert "export SUPERLITE_FEEDBACK_FILING=off" in text
    assert text.index("SUPERLITE_FEEDBACK_FILING=off") < text.index("--trust-plugin")
