"""Repository gates: CI, ci_suite, ruff, ty, the minimum Python, pyproject, evals, test layers, the layer store and the harness manifests."""
from __future__ import annotations

import argparse
import ast
import atexit
import contextlib
import hashlib
import importlib
import importlib.util
import inspect
import io
import json
import os
import re
import runpy
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import sysconfig
import tempfile
import textwrap
import threading
import time
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import tools  # noqa: F401  puts src on sys.path for the tests that import the package
from _fixtures import HOST_VARS
from bench import predict_calibration as pc
from helpers import SCRIPTS, run as run_typing
from helpers.gitops import ENV, git, make_repo, run, write
from helpers.workflow import PY, wave0_plan as plan
from scripts import ci_suite, evals_retry, evals_traces
from scripts.test_layers import layer_store, layer_store as real_store
from superlite.backlog import run as backlog_run
from superlite.cli import COMMANDS as CLI_COMMANDS
from superlite.gitops import autocommit
from superlite.guard import judge as guard_judge
from superlite.metrics import usage as metrics
from superlite.orchestrator import predict
from superlite.testing import testcmd
from superlite.workflow import finish, run_tests
from helpers import ENTRY  # noqa: E402 | runs one packaged tool: [python, ENTRY, <tool>]

# what tests/scripts/conftest.py gives the files this module replaces: the user's real ~/.superlite, config and
# machine gates stay out. A session home at import: module-level ENV dicts and subprocesses never see it (#550).
_SESSION_HOME = tempfile.mkdtemp(prefix="sl-home-")
os.environ["SUPERLITE_HOME"] = _SESSION_HOME
atexit.register(shutil.rmtree, _SESSION_HOME, True)
os.environ["SUPERLITE_GUARD_SECONDS"] = "30"  # the judge's wall-clock budget under suite load (#739)
_OFF = ("SUPERLITE_DISK_FLOOR_GB", "SUPERLITE_DISK_WARN_GB", "SUPERLITE_DISK_REMEASURE_S", "SUPERLITE_FORECAST_LIVE",
        "SUPERLITE_MACHINE_LIMIT", "SUPERLITE_MACHINE_FLOOR", "SUPERLITE_MCP_CHECK", "SUPERLITE_LEAD_CAP_LIVE",
        "SUPERLITE_IN_PROGRESS_LIVE", "SUPERLITE_AUTH_STATUS_LIVE")
_HOMES = {"SUPERLITE_HOME": "_sl_home", "SUPERLITE_USER_TEST_CMD": "_user_test_cmd.json",
          "SUPERLITE_DERIVED_DATA_HOME": "_derived_data", "SUPERLITE_SCRATCH_HOME": "_scratch"}


@pytest.fixture(autouse=True)
def _isolated_superlite_home(tmp_path, monkeypatch):
    for name, folder in _HOMES.items():
        monkeypatch.setenv(name, str(tmp_path / folder))
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "1")  # most tests assert real commits
    for name in _OFF:
        monkeypatch.setenv(name, "0")
    for name in HOST_VARS:
        monkeypatch.delenv(name, raising=False)


# --- from test_evals_suite.py ---------------------------------------------------------------------------------
# Eval suite layout: cases, graders, frontmatter keys, scaffolds, runner flags.

ROOT = Path(__file__).resolve().parents[2]
EVALS = ROOT / "evals"
CASES = {"brainstorm-first", "setup-report", "debug-flow", "brainstorm-coverage",
         "ai-asks-once", "ai-bounded-quiet", "feature-routing", "mvp-routing", "refactor-routing",
         "research-delegation", "research-delegation-sweep"}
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
        assert settings["runs"] == ("3" if d.name == "debug-flow" else "2"), d


def test_scaffold_scripts_are_executable_bash(tmp_path):
    scripts = sorted(EVALS.glob("*/scaffold.sh"))
    assert {s.parent.name for s in scripts} == {"setup-report", "debug-flow", "brainstorm-coverage", "ai-asks-once",
                                                     "ai-bounded-quiet", "feature-routing", "mvp-routing",
                                                     "refactor-routing", "research-delegation", "research-delegation-sweep"}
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


def test_research_delegation_grades_answers_not_a_source_count():
    """#1948: the small case passes an accurate, cited inline read; the sweep case is where delegation must win."""
    small = EVALS / "research-delegation" / "graders"
    agent = frontmatter(small / "research-agent.md")
    assert agent["type"] == "tool_used" and agent["max"] == "0" and "general-purpose" in agent["input_match"]
    first = frontmatter(small / "research-first.md")["criteria"]
    assert "does not matter whether the coordinator read the files itself" in first and "three" not in first
    sweep = EVALS / "research-delegation-sweep" / "graders"
    assert "superlite:researcher" in frontmatter(sweep / "research-agent.md")["input_match"]
    assert "at most five" in frontmatter(sweep / "context-kept.md")["criteria"]
    assert "cmd_export, cmd_stats and cmd_sync" in frontmatter(sweep / "outliers-found.md")["criteria"]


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


# --- from test_test_layers.py ---------------------------------------------------------------------------------
# test_layers: matrix, stamps, Stop hook protocol.

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "test_layers.py"
spec = importlib.util.spec_from_file_location("test_layers", SCRIPT)
tl = importlib.util.module_from_spec(spec)
sys.modules["test_layers"] = tl
spec.loader.exec_module(tl)  # puts scripts/ on sys.path, so layer_store imports below

FILES = ["hooks/x", "hooks/session-start", "skills/a/SKILL.md", "agents/a.md", "commands/a.md",
         "tests/e2e/harness.py", "evals/c/prompt.md"]


def git_test(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


class FakeStore:
    """In-memory stand-in for layer_store: the same nine functions, no files."""

    def __init__(self):
        self.green, self.files, self.locks, self.stamps, self.records = {}, {}, {}, {}, {}

    def store_path(self, root):
        return Path(root) / "fake-store.json"

    def is_green(self, store, layer, digest):
        return digest in self.green.get(layer, [])

    def record_green(self, store, layer, digest, files, checkout=None, stamp=None):
        self.green.setdefault(layer, []).append(digest)
        self.stamps[(layer, digest)] = stamp
        if stamp is None:
            self.stamps.pop((layer, digest))
        self.files[(layer, checkout)] = dict(files)

    def stamp_of(self, store, layer, digest):
        return self.stamps.get((layer, digest))

    def changed_files(self, store, layer, files, checkout=None):
        old = self.files.get((layer, checkout), {})
        return sorted(p for p in set(files) | set(old) if files.get(p) != old.get(p))

    def has_manifest(self, store, layer, checkout=None):
        return (layer, checkout) in self.files

    def start_run(self, store, layer, digest, pid, wait=None):
        self.locks[layer] = digest
        self.records[layer] = {"pid": pid, "digest": digest, **({"wait": wait} if wait else {})}

    def pending(self, store, layer):
        return self.records.get(layer, {})

    def running(self, store, layer, digest):
        return self.locks.get(layer) == digest

    def end_run(self, store, layer):
        self.locks.pop(layer, None)
        self.records.pop(layer, None)


@pytest.fixture
def store_api(monkeypatch):
    """The store module test_layers calls in-process: the fake by default, layer_store when SUPERLITE_REAL=1."""
    api = real_store if os.environ.get("SUPERLITE_REAL") == "1" else FakeStore()
    monkeypatch.setattr(tl, "layer_store", api)
    return api


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git_test(root, "init", "-q")
    git_test(root, "config", "user.email", "a@b.c")
    git_test(root, "config", "user.name", "t")
    for f in FILES:
        p = root / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x\n")
    git_test(root, "add", "-A")
    git_test(root, "commit", "-qm", "init")
    return root


DEFAULT = object()


def store_file(root):
    """The tmp store every cli() call of one test shares (beside the repo, so a worktree sibling shares it too)."""
    return Path(root).parent / "layer-store" / "test-layers.json"


def cli(root, *args, stdin="", env=None, state=DEFAULT):
    """Run the script with --root and --state; state=None leaves the default store (the git common dir's)."""
    e = {**os.environ, "SUPERLITE_TEST_LAYERS": ""}
    e.update(env or {})
    extra = [] if state is None else ["--state", str(store_file(root) if state is DEFAULT else state)]
    return subprocess.run([sys.executable, str(SCRIPT), *args, "--root", str(root), *extra], input=stdin,
                          capture_output=True, text=True, env=e)


def stale_names(root, **kw):
    """The layers `check` names: the first word of each output line."""
    return [line.split()[0] for line in cli(root, "check", **kw).stdout.splitlines()]


def stamp_all(root, **kw):
    for layer in ("unit", "headless", "tui", "evals", "bench"):
        assert cli(root, "stamp", layer, "--ruling", "r", **kw).returncode == 0


def test_layers_for_matrix():
    assert tl.layers_for(["hooks/session-start"]) == ["unit", "headless", "tui", "bench"]
    assert tl.layers_for(["skills/brainstorming/SKILL.md"]) == ["headless", "evals", "bench"]
    assert tl.layers_for(["docs/testing.md"]) == []
    assert tl.layers_for(["README.md"], {"README.md": "+ set CLAUDE_CODE_FORK_SUBAGENT=0"}) == ["tui"]
    assert tl.layers_for(["tests/scripts/test_x.py"]) == ["unit"]
    assert tl.layers_for(["agents/implementer.md"]) == ["headless", "evals", "bench"]
    assert tl.layers_for(["evals/c/graders/g.md"]) == ["evals"]


def test_check_exit_codes(repo):
    r = cli(repo, "check")
    assert r.returncode == 2
    assert [line.split()[0] for line in r.stdout.splitlines()] == ["unit", "headless", "tui", "evals", "bench"]
    assert r.stdout.splitlines()[0] == "unit stale: no green stamp"
    stamp_all(repo)
    r = cli(repo, "check")
    assert (r.returncode, r.stdout) == (0, "")


def test_stamp_then_clean_is_not_stale(repo):
    cli(repo, "stamp", "headless", "--ruling", "r")
    assert "headless" not in stale_names(repo)


def test_change_after_stamp_is_stale(repo):
    stamp_all(repo)
    with open(repo / "hooks" / "session-start", "a") as f:
        f.write("more\n")
    assert stale_names(repo) == ["unit", "headless", "tui", "bench"]


def test_layer_hash_ignores_untracked_results(repo):
    before = tl.layer_hash("evals", repo)
    (repo / "evals" / "results").mkdir()
    (repo / "evals" / "results" / "last.json").write_text("{}")
    assert tl.layer_hash("evals", repo) == before
    (repo / "evals" / "c" / "new.md").write_text("n")
    assert tl.layer_hash("evals", repo) != before


def test_hook_blocks_with_layers_and_commands(repo):
    stamp_all(repo)
    (repo / "agents" / "a.md").write_text("changed\n")
    r = cli(repo, "check", "--hook", stdin=json.dumps({"stop_hook_active": False, "cwd": str(repo)}))
    assert r.returncode == 0
    out = json.loads(r.stdout.strip())
    assert out["decision"] == "block"
    assert "headless" in out["reason"]
    assert "python3 scripts/test_layers.py run headless" in out["reason"]
    assert out["reason"].endswith(" (status: python3 scripts/test_layers.py status)")


def test_hook_silent_when_stop_hook_active(repo):
    r = cli(repo, "check", "--hook", stdin=json.dumps({"stop_hook_active": True, "cwd": str(repo)}))
    assert (r.returncode, r.stdout) == (0, "")
    r = cli(repo, "check", "--hook", stdin=json.dumps({"stop_hook_active": False, "cwd": str(repo)}),
            env={"SUPERLITE_TEST_LAYERS": "off"})
    assert (r.returncode, r.stdout) == (0, "")
    r = cli(repo, "check", "--hook", stdin=json.dumps({"stop_hook_active": True}),
            env={"SUPERLITE_TEST_LAYERS": "off"})
    assert (r.returncode, r.stdout) == (0, "")


def test_hook_silent_during_active_run(repo):
    (repo / ".superlite").mkdir()
    (repo / ".superlite" / "pool.json").write_text("{}")
    r = cli(repo, "check", "--hook", stdin=json.dumps({"stop_hook_active": False, "cwd": str(repo)}))
    assert (r.returncode, r.stdout) == (0, "")


def test_hook_silent_for_fleet_worker(repo):
    """#919: a fleet worker (local or in a remote tree without run markers) is tested by its coordinator, never by this hook."""
    stamp_all(repo)
    (repo / "agents" / "a.md").write_text("changed\n")
    r = cli(repo, "check", "--hook", stdin=json.dumps({"stop_hook_active": False, "cwd": str(repo)}),
            env={"SUPERLITE_FLEET_WORKER": "W3"})
    assert (r.returncode, r.stdout) == (0, "")


def test_run_stamps_only_green_layers(repo):
    r = cli(repo, "run", "unit", "headless", "--command-override", "unit=true", "headless=false")
    assert r.returncode == 1
    assert "unit: green" in r.stdout and "headless: red" in r.stdout
    stale = stale_names(repo)
    assert "unit" not in stale and "headless" in stale


def test_default_e2e_commands_use_sl_run_tests():
    for layer, name in (("headless", "test_headless"), ("tui", "test_tui")):
        cmd = tl.COMMANDS[layer]
        assert f"run_tests --fast tests/e2e/{name}.py" in cmd
        assert "-m pytest" not in cmd


def test_run_sets_superlite_e2e_for_e2e_layers_only(repo, tmp_path):
    out = tmp_path / "out"
    env = {"SUPERLITE_E2E": ""}
    over = [f"{layer}=printf %s \"$SUPERLITE_E2E\" > {out}-{layer}" for layer in ("unit", "headless")]
    assert cli(repo, "run", "unit", "headless", "--command-override", *over, env=env).returncode == 0
    assert (Path(f"{out}-headless").read_text(), Path(f"{out}-unit").read_text()) == ("1", "")


def test_stamp_ruling_appends_progress_line(repo):
    assert cli(repo, "stamp", "tui", "--ruling", "no tmux here").returncode == 0
    text = (repo / ".superlite" / "progress.md").read_text()
    assert "Ruling: skip tui - no tmux here" in text


def test_hook_never_raises_on_bad_cwd():
    r = subprocess.run([sys.executable, str(SCRIPT), "check", "--hook"],
                       input=json.dumps({"cwd": ["not", "a", "path"]}), capture_output=True, text=True,
                       env={**os.environ, "SUPERLITE_TEST_LAYERS": ""}, cwd="/")
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    r = subprocess.run([sys.executable, str(SCRIPT), "check", "--hook"], input="{not json",
                       capture_output=True, text=True, env={**os.environ, "SUPERLITE_TEST_LAYERS": ""},
                       cwd="/")
    assert r.returncode == 0 and r.stderr == ""


def test_tui_keyword_file_is_stamped_clear_and_plans_skipped(repo):
    (repo / "README.md").write_text("set CLAUDE_CODE_FORK_SUBAGENT=0\n")
    (repo / "docs" / "plans").mkdir(parents=True)
    (repo / "docs" / "plans" / "p.md").write_text("agent_summary\n")
    assert "README.md" in tl.layer_files("tui", repo)
    assert "docs/plans/p.md" not in tl.layer_files("tui", repo)
    cli(repo, "stamp", "tui", "--ruling", "r")
    git_test(repo, "add", "-A")
    git_test(repo, "commit", "-qm", "c")
    assert "tui" not in stale_names(repo)
    (repo / "README.md").write_text("changed CLAUDE_CODE_FORK_SUBAGENT=1\n")
    assert "tui" in stale_names(repo)


def test_stale_layers_ignores_unmapped(tmp_path, store_api):
    root = tmp_path / "r"
    root.mkdir()
    git_test(root, "init", "-q")
    (root / "docs").mkdir()
    (root / "docs" / "a.md").write_text("x")
    assert tl.stale_layers(root, root / "s.json") == []


def hook_no_root(cwd, stdin):
    return subprocess.run([sys.executable, str(SCRIPT), "check", "--hook"], input=stdin, capture_output=True,
                          text=True, env={**os.environ, "SUPERLITE_TEST_LAYERS": ""}, cwd=cwd)


def test_hook_silent_on_empty_stdin(tmp_path):
    r = hook_no_root(tmp_path, "")
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")


def test_hook_silent_on_non_json_stdin(tmp_path):
    r = hook_no_root(tmp_path, "{not json")
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")


def test_hook_silent_in_git_worktree_cwd(repo, tmp_path):
    wt = tmp_path / "wt"
    git_test(repo, "worktree", "add", "-q", str(wt), "-b", "side")
    assert (wt / ".git").is_file()
    for layer in ("unit", "headless", "tui", "evals", "bench"):
        assert cli(wt, "stamp", layer, "--ruling", "r", state=None).returncode == 0
    r = hook_no_root("/", json.dumps({"stop_hook_active": False, "cwd": str(wt)}))
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    (wt / "agents" / "a.md").write_text("changed\n")
    r = hook_no_root("/", json.dumps({"cwd": str(wt)}))
    assert r.returncode == 0 and json.loads(r.stdout)["decision"] == "block"


def test_hook_silent_in_non_repo_cwd(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "hooks").mkdir()
    (plain / "hooks" / "x").write_text("x")
    r = hook_no_root("/", json.dumps({"cwd": str(plain)}))
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")


def test_layers_for_normalises_backslash_paths():
    assert tl.layers_for(["hooks\\session-start"]) == tl.layers_for(["hooks/session-start"])
    assert tl.layers_for(["hooks\\session-start"]) == ["unit", "headless", "tui", "bench"]
    assert tl.layers_for(["evals\\results\\x.json"]) == []
    assert tl.layers_for(["README.md"], {"README.md": "agent_summary"}) == ["tui"]


def test_layer_hash_ignores_results_and_superlite_state(repo):
    before = {l: tl.layer_hash(l, repo) for l in ("evals", "unit")}
    (repo / "evals" / "results").mkdir()
    (repo / "evals" / "results" / "run.json").write_text("{}")
    (repo / ".superlite").mkdir()
    (repo / ".superlite" / "progress.md").write_text("p")
    (repo / ".superlite" / "test-layers.json").write_text("{}")
    assert {l: tl.layer_hash(l, repo) for l in before} == before
    (repo / "evals" / "results" / "run.json").write_text('{"changed": 1}')
    assert {l: tl.layer_hash(l, repo) for l in before} == before


def test_agents_md_runs_layers_through_test_layers():
    text = (Path(__file__).resolve().parents[2] / "AGENTS.md").read_text(encoding="utf-8")
    assert "-m pytest" not in text
    assert "test_layers.py run headless" in text and "test_layers.py run tui" in text
    assert "coordinator's step" in text


def test_tools_doc_matches_record_and_claim_code():
    text = (Path(__file__).resolve().parents[2] / "docs" / "tools.md").read_text(encoding="utf-8")
    assert "--record --passed N [--failed N] [--skipped N] [--seconds S] --command CMD" in text
    assert "not with `--also`" in text


PLUGIN = '{"name": "x", "version": "1.0.0"}\n'


def write_manifests(root, version, name="x", spaced=False):
    sep = ' :  ' if spaced else ': '
    plugin = f'{{"name": "{name}", "version"{sep}"{version}"}}\n'
    files = {".claude-plugin/plugin.json": plugin, ".claude-plugin/marketplace.json": plugin.replace('"x"', '"m"'),
             "package.json": plugin}
    for path, text in files.items():
        (root / path).parent.mkdir(exist_ok=True)
        (root / path).write_text(text)


def hashes(root):
    return {layer: tl.layer_hash(layer, root) for layer in ("unit", "headless", "tui", "evals", "bench")}


def test_version_only_change_keeps_hashes(repo):
    write_manifests(repo, "1.0.0")
    before = hashes(repo)
    plugin_digest = tl.layer_digests("headless", repo)[".claude-plugin/plugin.json"]
    assert plugin_digest == hashlib.sha256(b'{"name": "x", "version": ""}\n').hexdigest()
    write_manifests(repo, "1.0.1")
    assert hashes(repo) == before
    write_manifests(repo, "1.0.2", spaced=True)
    assert hashes(repo) == before
    assert all(tl.is_manifest(p) for p in (".claude-plugin/plugin.json", ".codex-plugin/plugin.json", "package.json"))
    assert not any(tl.is_manifest(p) for p in ("sub/package.json", ".claude-plugin/sub/x.json", "hooks/hooks.json",
                                               "gemini-extension.json"))  # removed by B297 (#1058)


def test_manifest_other_change_moves_headless(repo):
    write_manifests(repo, "1.0.0")
    before = hashes(repo)
    write_manifests(repo, "1.0.0", name="y")
    assert hashes(repo)["headless"] != before["headless"]


def test_keyword_lines_only(repo):
    (repo / "notes").mkdir()
    page = repo / "notes" / "x.py"
    page.write_text('a = 1\nos.environ["CLAUDE_CODE_FORK_SUBAGENT"]\n')
    assert "notes/x.py" in tl.layer_files("tui", repo)
    before = tl.layer_hash("tui", repo)
    page.write_text('a = 2\nos.environ["CLAUDE_CODE_FORK_SUBAGENT"]\n')
    assert tl.layer_hash("tui", repo) == before
    page.write_text('a = 2\nos.environ["CLAUDE_CODE_FORK_SUBAGENT"] = "0"\n')
    assert tl.layer_hash("tui", repo) != before


def test_keyword_hash_edge_cases(repo):
    (repo / "notes").mkdir()
    page = repo / "notes" / "y.bin"
    page.write_bytes(b"\xff\xfe\x00 agent_summary")
    before = tl.layer_hash("tui", repo)
    assert "notes/y.bin" in tl.layer_digests("tui", repo)
    page.write_bytes(b"\xff\xfe\x00 agent_summary!")
    assert tl.layer_hash("tui", repo) != before
    page.write_bytes(b"\xff\xfe\x00 nothing")
    assert "notes/y.bin" not in tl.layer_digests("tui", repo)
    assert tl.layer_hash("tui", repo) != before


def test_keyword_scan_skips_tests_scripts(repo):
    (repo / "tests" / "scripts").mkdir(parents=True)
    (repo / "tests" / "scripts" / "conftest.py").write_text('os.environ["CLAUDE_CODE_FORK_SUBAGENT"]\n')
    assert "tests/scripts/conftest.py" not in tl.layer_digests("tui", repo)


def test_green_in_worktree_counts_in_main(repo, tmp_path):
    wt = tmp_path / "wt"
    git_test(repo, "worktree", "add", "-q", str(wt), "-b", "side")
    stamp_all(wt, state=None)
    r = cli(repo, "check", state=None)
    assert (r.returncode, r.stdout) == (0, "")


def test_check_names_changed_files(repo):
    r = cli(repo, "check")
    assert r.returncode == 2 and "unit stale: no green stamp" in r.stdout.splitlines()
    (repo / "hooks" / "a").write_text("1\n")
    assert cli(repo, "run", "unit", "--command-override", "unit=true").returncode == 0
    (repo / "hooks" / "a").write_text("2\n")
    (repo / "hooks" / "b").write_text("1\n")
    r = cli(repo, "check")
    assert r.returncode == 2
    assert "unit stale: hooks/a, hooks/b" in r.stdout.splitlines()
    for i in range(1, 8):
        (repo / "hooks" / f"n{i}").write_text("n\n")
    line = next(l for l in cli(repo, "check").stdout.splitlines() if l.startswith("unit "))
    assert line == "unit stale: hooks/a, hooks/b, hooks/n1, hooks/n2, hooks/n3 (+4 more)"


def test_status_lists_every_layer(repo, tmp_path):
    s = store_file(repo)
    assert cli(repo, "stamp", "unit", "--ruling", "r").returncode == 0
    real_store.start_run(s, "headless", tl.layer_hash("headless", repo), os.getpid())
    r = cli(repo, "status")
    lines = r.stdout.splitlines()
    assert r.returncode == 0 and len(lines) == 5
    assert lines[0].startswith("unit stamped ")
    assert lines[1].startswith("headless running ")
    assert lines[2].startswith("tui stale ")
    assert lines[3].startswith("evals stale ")
    assert lines[4].startswith("bench stale ")
    bare = tmp_path / "bare"
    bare.mkdir()
    git_test(bare, "init", "-q")
    (bare / "hooks").mkdir()
    (bare / "hooks" / "x").write_text("x\n")
    tail = cli(bare, "status").stdout.splitlines()[2:]
    assert tail[:2] == ["tui none", "evals none"] and tail[2].startswith("bench stale")


def test_hook_skips_running_layer(repo):
    hook = json.dumps({"stop_hook_active": False, "cwd": str(repo)})
    for layer in ("headless", "tui", "evals", "bench"):
        assert cli(repo, "stamp", layer, "--ruling", "r").returncode == 0
    r = cli(repo, "check", "--hook", stdin=hook)
    assert json.loads(r.stdout)["decision"] == "block" and "unit" in json.loads(r.stdout)["reason"]
    real_store.start_run(store_file(repo), "unit", tl.layer_hash("unit", repo), os.getpid())
    r = cli(repo, "check", "--hook", stdin=hook)
    assert (r.returncode, r.stdout) == (0, "")


def test_stale_layers_skips_green_and_running(repo, tmp_path, store_api):
    state = tmp_path / "s" / "test-layers.json"
    assert tl.stale_layers(repo, state) == ["unit", "headless", "tui", "evals", "bench"]
    store_api.record_green(state, "unit", tl.layer_hash("unit", repo), tl.layer_digests("unit", repo))
    store_api.start_run(state, "headless", tl.layer_hash("headless", repo), os.getpid())
    assert tl.stale_layers(repo, state) == ["tui", "evals", "bench"]
    store_api.end_run(state, "headless")
    assert tl.stale_layers(repo, state) == ["headless", "tui", "evals", "bench"]


def test_run_releases_lock(repo, tmp_path):
    s = store_file(repo)
    assert cli(repo, "run", "unit", "--command-override", "unit=true").returncode == 0
    digest = tl.layer_hash("unit", repo)
    assert real_store.is_green(s, "unit", digest) and not real_store.running(s, "unit", digest)
    other = tmp_path / "other" / "test-layers.json"
    r = cli(repo, "run", "unit", "--command-override", "unit=false", state=other)
    assert r.returncode == 1
    assert not real_store.is_green(other, "unit", digest) and not real_store.running(other, "unit", digest)
    assert json.loads((other.parent / "running.json").read_text()) == {}


def test_run_holds_lock_during_command(repo, tmp_path):
    seen = tmp_path / "seen.json"
    lock = store_file(repo).parent / "running.json"
    cmd = f"unit=cp {shlex.quote(str(lock))} {shlex.quote(str(seen))}"
    assert cli(repo, "run", "unit", "--command-override", cmd).returncode == 0
    assert [r["digest"] for r in json.loads(seen.read_text())["unit"].values()] == [tl.layer_hash("unit", repo)]


def test_stamp_ruling_records_green(repo):
    assert cli(repo, "stamp", "tui", "--ruling", "why").returncode == 0
    assert real_store.is_green(store_file(repo), "tui", tl.layer_hash("tui", repo))
    assert "Ruling: skip tui - why\n" in (repo / ".superlite" / "progress.md").read_text()


def session_log(tmp_path, start, name="t.jsonl"):
    """A Claude Code transcript whose first timestamped line starts the session at epoch `start` (#914)."""
    ts = datetime.fromtimestamp(start, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    path = tmp_path / name
    path.write_text("\n".join([json.dumps({"type": "agent-setting"}), "{not json",
                               json.dumps({"type": "queue-operation", "timestamp": ts}),
                               json.dumps({"type": "user", "timestamp": "2000-01-01T00:00:00Z"})]) + "\n")
    return path


def stop_input(repo, transcript):
    return json.dumps({"stop_hook_active": False, "cwd": str(repo), "transcript_path": str(transcript)})


def test_session_start_reads_the_first_timestamp(tmp_path):
    """#914: the first line holding a string `timestamp` starts the session; lines before it without one are skipped."""
    want = datetime(2026, 11, 18, 12, 29, 59, 168000, tzinfo=timezone.utc).timestamp()
    path = tmp_path / "t.jsonl"
    path.write_text('{"type": "agent-setting"}\n{not json\n[1, 2]\n{"timestamp": 5}\n'
                    '{"type": "queue-operation", "timestamp": "2026-11-18T12:29:59.168Z"}\n'
                    '{"timestamp": "2026-11-19T00:00:00Z"}\n')
    assert tl.session_start(str(path)) == pytest.approx(want)
    path.write_text('{"timestamp": "2026-11-18T12:29:59.168"}\n')
    assert tl.session_start(str(path)) == pytest.approx(want)
    path.write_text('{"timestamp": "2026-11-18T13:29:59.168+01:00"}\n')
    assert tl.session_start(str(path)) == pytest.approx(want)


def test_session_start_unknown_gives_none(tmp_path):
    """#914: no path, an unreadable one, an unparsable first timestamp or none within the caps: the start is unknown."""
    path = tmp_path / "t.jsonl"
    for value in (None, 5, "", str(tmp_path / "missing.jsonl"), str(tmp_path)):
        assert tl.session_start(value) is None
    path.write_text('{"timestamp": "yesterday"}\n{"timestamp": "2026-11-18T12:29:59Z"}\n')
    assert tl.session_start(str(path)) is None
    path.write_text('{"type": "x"}\n' * tl.SESSION_LINES + '{"timestamp": "2026-11-18T12:29:59Z"}\n')
    assert tl.session_start(str(path)) is None
    path.write_text(json.dumps({"type": "user", "text": "x" * tl.SESSION_BYTES}) + '\n{"timestamp": "2026-11-18T12:29:59Z"}\n')
    assert tl.session_start(str(path)) is None


def test_changed_since_reads_mtime_ctime_and_removed_files(tmp_path):
    """#914: a write, a move or copy that keeps an old mtime (ctime) and a removal (its nearest existing folder) count."""
    root = tmp_path / "r"
    (root / "a").mkdir(parents=True)
    (root / "a" / "f").write_text("x")
    old = time.time() - 3600
    os.utime(root / "a" / "f", (old, old))
    now = time.time()
    assert tl.changed_since(root, ["a/f"], now - 60) is True
    assert tl.changed_since(root, ["a/f"], now + 60) is False
    assert tl.changed_since(root, ["a/gone", "b/c/gone"], now + 60) is False
    assert tl.changed_since(root, ["b/c/gone"], now - 60) is True
    assert tl.changed_since(root, [], now - 60) is False


def test_changed_since_exists_error_gives_true(tmp_path, monkeypatch):
    """F-T1-1: Path.exists() raising PermissionError (Python 3.10-3.12) is a stat error: True, no crash."""
    def boom(self):
        raise PermissionError(13, "denied")

    monkeypatch.setattr(Path, "exists", boom)
    assert tl.changed_since(tmp_path, ["a/f"], time.time() + 60) is True


def test_stale_changes_names_each_stale_layers_changed_files(repo, tmp_path, store_api):
    """#914: each stale layer maps to its files that differ from this checkout's last green run (all of them without one)."""
    state = tmp_path / "s" / "test-layers.json"
    changes = tl.stale_changes(repo, state)
    assert list(changes) == ["unit", "headless", "tui", "evals", "bench"] == tl.stale_layers(repo, state)
    assert changes["unit"] == ["hooks/session-start", "hooks/x", "tests/e2e/harness.py"]
    for layer in tl.LAYERS:
        store_api.record_green(state, layer, tl.layer_hash(layer, repo), tl.layer_digests(layer, repo), checkout=tl.checkout_key(repo))
    assert tl.stale_changes(repo, state) == {}
    (repo / "agents" / "a.md").write_text("changed\n")
    (repo / "hooks" / "x").unlink()
    store_api.start_run(state, "evals", tl.layer_hash("evals", repo), os.getpid())
    assert tl.stale_changes(repo, state) == {"unit": ["hooks/x"], "headless": ["agents/a.md", "hooks/x"], "bench": ["agents/a.md", "hooks/x"]}
    if isinstance(store_api, FakeStore):
        store_api.green["tui"] = []
        assert tl.stale_changes(repo, state)["tui"] == ["hooks/session-start"]


def test_hook_silent_when_the_session_changed_no_stale_file(repo, tmp_path):
    """#914: a reviewer that edited nothing is not gated on changes made before its session started."""
    stamp_all(repo)
    (repo / "agents" / "a.md").write_text("changed\n")
    (repo / "hooks" / "x").unlink()
    r = cli(repo, "check", "--hook", stdin=stop_input(repo, session_log(tmp_path, time.time() + 60)))
    assert (r.returncode, r.stdout) == (0, "")
    r = cli(repo, "check", "--hook", stdin=stop_input(repo, session_log(tmp_path, time.time() - 60)))
    out = json.loads(r.stdout)
    assert out["decision"] == "block"
    assert out["reason"].startswith("unit headless evals bench not run since the last change: ")


def test_hook_ignores_changes_outside_stale_layers_in_the_session(repo, tmp_path):
    """#914: only a stale layer's file changed in the session keeps the gate; a doc no layer maps does not."""
    stamp_all(repo)
    (repo / "agents" / "a.md").write_text("changed\n")
    st = (repo / "agents" / "a.md").stat()
    start = max(st.st_mtime, st.st_ctime) + 1  # file stamps, not time.time(): the wall clock can step (#1802)
    transcript = session_log(tmp_path, start)
    (repo / "docs").mkdir()
    (repo / "docs" / "notes.md").write_text("a doc no layer maps\n")
    os.utime(repo / "docs" / "notes.md", (start + 60, start + 60))
    r = cli(repo, "check", "--hook", stdin=stop_input(repo, transcript))
    assert (r.returncode, r.stdout) == (0, "")
    (repo / "commands" / "a.md").write_text("changed in the session\n")
    os.utime(repo / "commands" / "a.md", (start + 60, start + 60))
    r = cli(repo, "check", "--hook", stdin=stop_input(repo, transcript))
    assert json.loads(r.stdout)["decision"] == "block"


def test_hook_blocks_when_the_session_start_is_unknown(repo, tmp_path):
    """#914: a missing transcript, one without a timestamp or a non-string path keeps the gate."""
    stamp_all(repo)
    (repo / "agents" / "a.md").write_text("changed\n")
    bare = tmp_path / "bare.jsonl"
    bare.write_text('{"type": "agent-setting"}\n')
    for stdin in (stop_input(repo, tmp_path / "missing.jsonl"), stop_input(repo, bare),
                  json.dumps({"stop_hook_active": False, "cwd": str(repo), "transcript_path": 5})):
        r = cli(repo, "check", "--hook", stdin=stdin)
        assert json.loads(r.stdout)["decision"] == "block"


def test_testing_md_names_every_stop_hook_silence():
    """#1060, #919: the Stop hook paragraph of docs/testing.md names each case in which the hook stays silent."""
    text = (SCRIPT.parents[1] / "docs" / "testing.md").read_text(encoding="utf-8")
    para = text.split("\n## Stop hook\n", 1)[1].split("\n## ", 1)[0]
    for phrase in ("`stop_hook_active: true`", "during an active superlite run", "`SUPERLITE_FLEET_WORKER`",
                   "no file of a stale layer changed since the session started",
                   "the first `timestamp` line of the Stop input's `transcript_path`",
                   "mtime or ctime", "An unknown start keeps the gate"):
        assert phrase in para, phrase
    assert "gemini-extension.json" not in text


def test_bench_layer_listed():
    assert tl.LAYERS == ("unit", "headless", "tui", "evals", "bench")
    assert tl.COMMANDS["bench"].endswith("bench run --tier light --reps 1")


def test_bench_matrix():
    for path in ("hooks/x", "skills/a/SKILL.md", "agents/a.md", "commands/c.md", ".claude-plugin/plugin.json",
                 "tools/bench/bench_run.py", "bench/capabilities/weights.json",
                 "bench/harness.py", "bench/taskmetrics.py"):
        assert tl.matches("bench", path), path
    for path in ("skills/x/scripts/y.py", "docs/x.md", "scripts/x.py", "bench/capabilities/baseline.json"):
        assert not tl.matches("bench", path), path


def test_agents_md_row():
    text = (Path(__file__).resolve().parents[2] / "AGENTS.md").read_text()
    assert "| bench | `python3 scripts/test_layers.py run bench` |" in text


# --- from test_test_layers_evals_wait_1696.py -----------------------------------------------------------------
# #1696: a second `run <layer>` waits on the live run of the same layer hash instead of starting a second command.

def clean_env():
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    env["SUPERLITE_TEST_LAYERS"] = ""
    return env


HANDSHAKE_S = 30


def hold(release, limit=600):
    """A shell loop that waits for the release file; it gives up (exit 1) after `limit` polls of 0.1 s, so a failed test leaves no loop behind."""
    return f"n=0; while [ ! -f {release} ]; do n=$((n+1)); [ $n -gt {limit} ] && exit 1; sleep 0.1; done"


def reap(p):
    """Kill the process group of a started run and reap it; safe to call twice."""
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    p.wait(timeout=10)
    for pipe in (p.stdout, p.stderr):
        if pipe:
            pipe.close()


def read_line(stream, limit=HANDSHAKE_S):
    """The next line of `stream`, or TimeoutError when none shows within `limit` seconds."""
    got = []
    t = threading.Thread(target=lambda: got.append(stream.readline()), daemon=True)
    t.start()
    t.join(limit)
    if t.is_alive():
        raise TimeoutError(f"no line within {limit} s")
    return got[0]


@pytest.fixture
def procs():
    """Every run a helper starts: killed and reaped when the test ends, whatever happened."""
    started = []
    yield started
    for p in started:
        reap(p)


def first(repo, layer, body, procs, **others):
    """Start `run <layer> <others>...` with each command held by its own body; return once the first command ran."""
    count = repo.parent / "count"
    overrides = [f"{name}=echo run >> {count}; {text}" for name, text in {layer: body, **others}.items()]
    p = subprocess.Popen([sys.executable, str(SCRIPT), "run", layer, *others, "--command-override", *overrides,
                          "--root", str(repo), "--state", str(store_file(repo))], env=clean_env(),
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    procs.append(p)
    threading.Thread(target=p.wait, daemon=True).start()
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and not count.exists():
        time.sleep(0.05)
    assert count.exists()
    return p


def lines(repo):
    count = repo.parent / "count"
    return len(count.read_text().splitlines()) if count.exists() else 0


def waiter(repo, layer, procs, *extra):
    """Start the second `run <layer>`; return it with its first stderr line (the join notice), read within HANDSHAKE_S."""
    count = repo.parent / "count"
    p = subprocess.Popen([sys.executable, str(SCRIPT), "run", layer, "--command-override", f"{layer}=echo run >> {count}", *extra,
                          "--root", str(repo), "--state", str(store_file(repo))], env=clean_env(),
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    procs.append(p)
    return p, read_line(p.stderr)


def finish_test(p, err, timeout=30):
    out, rest = p.communicate(timeout=timeout)
    return out, err + rest


def joined(repo, layer, release, procs, *extra):
    """The second run joins the held first run; the release file ends the first run once the join notice shows."""
    p, err = waiter(repo, layer, procs, *extra)
    release.touch()
    out, err = finish_test(p, err)
    return p.returncode, out, err


def second(repo, layer, *extra):
    count = repo.parent / "count"
    return cli(repo, "run", layer, "--command-override", f"{layer}=echo run >> {count}", *extra)


def layer_hash(layer, repo):
    return tl.hash_digests(tl.layer_digests(layer, repo))


@pytest.mark.usefixtures("procs")
@pytest.mark.parametrize("layer", ["evals", "headless", "tui"])
def test_second_run_waits_and_starts_no_command(repo, layer, procs):
    release = repo.parent / "release"
    p = first(repo, layer, f"{hold(release)}; exit 0", procs)
    code, out, err = joined(repo, layer, release, procs, "--wait", "30")
    assert code == 0
    assert f"{layer}: green (stamped by the run of pid {p.pid}" in out
    assert f"waiting on the run started earlier (pid {p.pid})" in err
    assert lines(repo) == 1
    assert p.wait(timeout=10) == 0


@pytest.mark.usefixtures("procs")
def test_second_run_reports_red_of_first(repo, procs):
    release = repo.parent / "release"
    p = first(repo, "evals", f"{hold(release)}; exit 1", procs)
    code, out, err = joined(repo, "evals", release, procs, "--wait", "30")
    assert code == 1
    assert "evals: red (the run of pid" in out
    assert lines(repo) == 1
    p.wait(timeout=10)


@pytest.mark.usefixtures("procs")
def test_second_run_times_out_running_and_keeps_lock(repo, procs):
    p = first(repo, "evals", "sleep 30", procs)
    try:
        r = second(repo, "evals", "--wait", "1")
        assert r.returncode == 4
        assert "evals: running (pid" in r.stdout
        assert "run `python3 scripts/test_layers.py run evals` again" in r.stdout
        assert lines(repo) == 1
        assert layer_store.pending(store_file(repo), "evals")["pid"] == p.pid
    finally:
        os.killpg(p.pid, signal.SIGKILL)


@pytest.mark.usefixtures("procs")
def test_timed_out_join_then_failing_later_layer(repo, procs):
    count = repo.parent / "count"
    p = first(repo, "evals", "sleep 30", procs)
    try:
        r = cli(repo, "run", "evals", "headless", "--wait", "1", "--command-override", f"evals=echo run >> {count}",
                f"headless=echo run >> {count}; exit 1")
        assert r.returncode == 1
        assert "evals: running (pid" in r.stdout
        assert "headless: red" in r.stdout
        assert lines(repo) == 2
        assert layer_store.pending(store_file(repo), "evals")["pid"] == p.pid
    finally:
        os.killpg(p.pid, signal.SIGKILL)


@pytest.mark.usefixtures("procs")
def test_green_before_stays_green_after_red_rerun(repo, procs):
    assert cli(repo, "stamp", "evals", "--ruling", "r").returncode == 0
    release = repo.parent / "release"
    p = first(repo, "evals", f"{hold(release)}; exit 1", procs)
    code, out, err = joined(repo, "evals", release, procs, "--wait", "30")
    assert code == 0
    assert f"evals: green (green before the run of pid {p.pid} started earlier)" in out
    assert "stamped by" not in out
    assert lines(repo) == 1
    p.wait(timeout=10)


@pytest.mark.usefixtures("procs")
def test_waiter_returns_when_its_layer_ends_not_the_whole_call(repo, procs):
    evals_release, tui_release = repo.parent / "evals-release", repo.parent / "tui-release"
    p = first(repo, "evals", f"{hold(evals_release)}; exit 0", procs, tui=f"{hold(tui_release)}; exit 0")
    try:
        w, err = waiter(repo, "evals", procs, "--wait", "60")
        assert f"waiting on the run started earlier (pid {p.pid})" in err
        evals_release.touch()
        out, err = finish_test(w, err, timeout=20)
        assert w.returncode == 0
        assert "evals: green" in out
        assert p.poll() is None
    finally:
        tui_release.touch()
        p.wait(timeout=20)


@pytest.mark.usefixtures("procs")
def test_changed_files_start_own_run(repo, procs):
    p = first(repo, "evals", "sleep 30", procs)
    try:
        with (repo / "evals" / "c" / "prompt.md").open("a") as f:
            f.write("more\n")
        r = second(repo, "evals", "--wait", "5")
        assert r.returncode == 0
        assert "waiting on" not in r.stderr
        assert lines(repo) == 2
    finally:
        os.killpg(p.pid, signal.SIGKILL)


@pytest.mark.usefixtures("procs")
def test_dead_holder_starts_new_run(repo):
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    layer_store.start_run(store_file(repo), "evals", layer_hash("evals", repo), dead.pid)
    r = second(repo, "evals", "--wait", "5")
    assert r.returncode == 0
    assert lines(repo) == 1
    assert "waiting on" not in r.stderr


@pytest.mark.usefixtures("procs")
def test_unit_never_waits_on_live_holder(repo):
    h = layer_hash("unit", repo)
    sleeper = subprocess.Popen(["sleep", "30"])
    try:
        layer_store.start_run(store_file(repo), "unit", h, sleeper.pid)
        assert tl.live_holder(store_file(repo), "unit", h) is None
        r = second(repo, "unit", "--wait", "5")
        assert r.returncode == 0
        assert lines(repo) == 1
    finally:
        sleeper.kill()
        sleeper.wait()


@pytest.mark.usefixtures("procs")
def test_join_notice_after_stamp_between_lookup_and_read_says_stamped_by(repo, tmp_path, monkeypatch, capsys):
    """The holder stamps green after the waiter's lookup: the stamp is the holder's, not 'green before'."""
    sleeper = subprocess.Popen(["sleep", "30"])
    state = tmp_path / "s.json"
    digests = tl.layer_digests("evals", repo)
    real_lookup = tl.live_holder

    def lookup_then_stamp(*args):
        found = real_lookup(*args)
        tl.write_stamp(repo, state, "evals", digests)
        return found

    try:
        layer_store.start_run(state, "evals", layer_hash("evals", repo), sleeper.pid)
        monkeypatch.setattr(tl, "live_holder", lookup_then_stamp)
        monkeypatch.setattr(tl, "wait_for_exit", lambda *args: True)
        assert tl.main(["run", "evals", "--wait", "5", "--root", str(repo), "--state", str(state)]) == 0
        out = capsys.readouterr().out
        assert f"evals: green (stamped by the run of pid {sleeper.pid}" in out
        assert "green before" not in out
    finally:
        sleeper.kill()
        sleeper.wait()


@pytest.mark.usefixtures("procs")
def test_hold_gives_up_when_never_released(tmp_path):
    started = time.monotonic()
    r = subprocess.run(["sh", "-c", hold(tmp_path / "never", limit=3)], timeout=10)
    assert r.returncode == 1
    assert time.monotonic() - started < 8


@pytest.mark.usefixtures("procs")
def test_read_line_times_out_on_a_silent_stream():
    p = subprocess.Popen(["sleep", "30"], stderr=subprocess.PIPE, text=True, start_new_session=True)
    try:
        with pytest.raises(TimeoutError):
            read_line(p.stderr, limit=0.3)
    finally:
        reap(p)
    assert p.poll() is not None


@pytest.mark.usefixtures("procs")
def test_stalled_first_run_is_killed_and_reaped(repo, procs):
    p = first(repo, "evals", hold(repo.parent / "never"), procs)
    assert p.poll() is None
    reap(p)
    assert p.poll() is not None


# --- from test_ci_contract.py ---------------------------------------------------------------------------------
# The CI contract: ci.yml, ci_suite.SUITE and JOB, the maxapp shim, testcmd and docs/testing.md agree.

WORKFLOW = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
TESTING = (ROOT / "docs" / "testing.md").read_text(encoding="utf-8")
AGENTS = (ROOT / "AGENTS.md").read_text(encoding="utf-8")


def test_pytest_step_runs_the_suite_on_all_workers():
    m = re.search(r"- name: pytest\n(?:\s+.*\n)*?\s+run: (.+)\n", WORKFLOW)
    assert m, "ci.yml has no step named pytest"
    locked = ci_suite.SUITE.replace("uv run ", "uv run --locked ", 1).replace(" -n 4", " -n auto")
    assert m.group(1).split() == locked.split()


def test_job_names_are_the_names_ci_suite_reads():
    # No job-level name: GitHub shows the job id, which is what ci_suite looks up.
    for name in (ci_suite.JOB, ci_suite.LINT):
        job = re.search(rf"^  {re.escape(name)}:\n((?:    .*\n|\n)+)", WORKFLOW, re.M)
        assert job, f"ci.yml has no job {name}"
        assert not re.search(r"^    name:", job.group(1), re.M)
    for step in ci_suite.LINT_STEPS:
        assert f"      - name: {step}\n" in WORKFLOW, f"ci.yml has no step {step}"


def test_testing_doc_names_the_shim_and_the_suite():
    line = next((ln for ln in TESTING.splitlines() if "test-cmd.json" in ln and "scripts/ci/maxapp" in ln), "")
    assert ci_suite.SUITE in line, "docs/testing.md has no test-cmd.json line with the shim and SUITE"
    assert "## CI" in TESTING.splitlines()


def test_shim_command_is_a_remote_command_for_run_tests():
    cmd = f"{ROOT}/scripts/ci/maxapp remote --timeout 40 '{ci_suite.SUITE}'"
    assert testcmd.is_remote_command(cmd)


def test_docs_no_longer_say_renovate_gets_no_ci():
    assert "Renovate PRs get no CI" not in AGENTS
    assert "has no CI" not in TESTING


def test_docs_name_both_jobs_and_a_ci_only_skips_list():
    assert f"| `{ci_suite.LINT}` |" in TESTING and f"| `{ci_suite.JOB}` |" in TESTING
    assert "### CI-only skips" in TESTING.splitlines()


def test_docs_do_not_promise_a_notice_for_extra_words():
    assert "`--base-skips`) prints `ci_suite: command differs" not in TESTING


# --- from test_ci_shard.py ------------------------------------------------------------------------------------
# `--shard K/N` (tests/conftest.py): a stable split of the collection by node id, the same on every machine and xdist worker.

CONFTEST = ROOT / "tests" / "conftest.py"
BASE = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "--no-header"]


def collect(*extra):
    r = subprocess.run(BASE + ["--co", "-q", "tests/regression", *extra], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    return {ln for ln in r.stdout.splitlines() if "::" in ln}


def test_shards_partition_the_collection():
    whole = collect()
    parts = [collect("--shard", f"{k}/3") for k in (1, 2, 3)]
    assert all(parts)
    assert parts[0].isdisjoint(parts[1]) and parts[0].isdisjoint(parts[2]) and parts[1].isdisjoint(parts[2])
    assert parts[0] | parts[1] | parts[2] == whole


@pytest.mark.parametrize("spec", ["4/3", "0/3", "x"])
def test_bad_shard_is_a_usage_error(spec):
    r = subprocess.run(BASE + ["--co", "-q", "tests/regression", "--shard", spec], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert r.returncode == 4 and "--shard" in r.stderr, (r.returncode, r.stderr[-1000:])


def tmp_project(tmp_path, tests):
    shutil.copy(CONFTEST, tmp_path / "conftest.py")
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    for name, body in tests.items():
        (tmp_path / name).write_text(textwrap.dedent(body), encoding="utf-8")
    return tmp_path


def run_in(project, *extra):
    return subprocess.run(BASE + ["-rA", "-q", *extra], cwd=project, capture_output=True, text=True, timeout=300)


def passed_ids(out):
    return set(re.findall(r"^PASSED (\S+)", out, re.M))


def test_shard_under_xdist(tmp_path):
    pytest.importorskip("xdist")
    proj = tmp_project(tmp_path, {f"test_t{i}.py": f"def test_a():\n    pass\n\ndef test_b():\n    pass\n" for i in range(6)})
    serial = run_in(proj, "--shard", "1/3")
    parallel = run_in(proj, "-n", "2", "--shard", "1/3")
    assert serial.returncode == 0 and parallel.returncode == 0, serial.stdout[-1500:] + parallel.stdout[-1500:]
    assert passed_ids(serial.stdout) and passed_ids(serial.stdout) == passed_ids(parallel.stdout)


def test_shard_keeps_the_full_collection(tmp_path):
    proj = tmp_project(tmp_path, {
        "test_a.py": """
            from pathlib import Path

            def test_a(request):
                other = (Path(__file__).parent / "test_b.py").resolve()
                assert other in request.config._superlite_shard_paths
            """,
        "test_b.py": "def test_b():\n    pass\n",
    })
    ran = [run_in(proj, "--shard", f"{k}/2") for k in (1, 2)]
    holders = [r for r in ran if "test_a.py::test_a" in passed_ids(r.stdout)]
    assert len(holders) == 1 and all(r.returncode in (0, 5) for r in ran), [r.stdout[-1500:] for r in ran]


def test_no_shard_option_changes_nothing(tmp_path):
    proj = tmp_project(tmp_path, {"test_a.py": "def test_a(request):\n    assert not hasattr(request.config, '_superlite_shard_paths')\n"})
    assert run_in(proj).returncode == 0


# --- from test_ci_suite.py ------------------------------------------------------------------------------------
# scripts/ci_suite.py and its shim scripts/ci/maxapp: the CI gate behind `sl run_tests --full`.
#
# A fake `gh` and a fake `git` come first on PATH. The fake gh answers from a scenario JSON; the fake git answers the
# push URLs from it and sends `push` to a local bare repository. The real maxapp is a fake later on PATH.

SHIM = ROOT / "scripts" / "ci" / "maxapp"

SUITE = ci_suite.SUITE
URL = "https://github.com/acme/widgets.git"
RUN_URL = "https://github.com/acme/widgets/actions/runs/900"
REAL_GIT = shutil.which("git")
DROPPED = ("GIT_", "GITHUB_", "GH_TOKEN", "CI_DEFAULT_BRANCH", "SUPERLITE_CI_")

FAKE_GH = f"""#!{sys.executable}
import json, os, sys
sc = json.load(open(os.environ["FAKE_GH"]))
calls = os.environ["FAKE_GH_CALLS"]
args = sys.argv[1:]
open(calls, "a").write(json.dumps(args) + "\\n")
line = " ".join(args)
if any(f in line for f in sc.get("fail", [])):
    sys.stderr.write("gh: boom\\n")
    sys.exit(1)
if args[0] == "api" and "/jobs/" in line and sc.get("escape") and "--allow-escape-sequences" not in args:
    sys.stderr.write("the response contains terminal escape sequences; pass --allow-escape-sequences to output it anyway\\n")
    sys.exit(1)
if args[0] == "api" and "/jobs/" in line and sc.get("old_gh") and "--allow-escape-sequences" in args:
    sys.stderr.write("unknown flag: --allow-escape-sequences\\n")
    sys.exit(1)
if args[0] == "api" and "/jobs/" in line:
    sys.stdout.write(sc["logs"][line.split("/jobs/")[1].split("/")[0]])
elif args[0] == "api" and "actions/runs" in line:
    print(json.dumps({{"workflow_runs": sc.get("runs", [])}}))
elif args[:2] == ["run", "view"]:
    n = sum(1 for ln in open(calls) if json.loads(ln)[:2] == ["run", "view"]) - 1
    views = sc["views"]
    print(json.dumps(views[min(n, len(views) - 1)]))
"""

FAKE_GIT = f"""#!{sys.executable}
import json, os, sys
sc = json.load(open(os.environ["FAKE_GH"]))
args = sys.argv[1:]
real = os.environ["FAKE_REAL_GIT"]
if args[:5] == ["remote", "get-url", "--push", "--all", "origin"]:
    print("\\n".join(sc["push_urls"]))
    sys.exit(0)
if args[:1] == ["push"]:
    open(os.environ["FAKE_GIT_CALLS"], "a").write(json.dumps(args) + "\\n")
    os.execv(real, [real, "push", os.environ["FAKE_BARE"], *args[2:]])
os.execv(real, [real, *args])
"""

FAKE_MAXAPP = """#!/bin/sh
printf '%s\\n' "$@" > "$FAKE_MAXAPP_ARGV"
echo real-maxapp
exit "${FAKE_MAXAPP_RC:-0}"
"""


def script(path: Path, text: str) -> None:
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def sh(cmd, cwd, env):
    return subprocess.run(cmd, cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout


class Rig:
    """A repository on branch feat with a clean ci.yml commit, a bare origin, fake gh, fake git and a fake maxapp."""

    def __init__(self, tmp: Path, scenario: dict | None = None, workflow: bool = True, **extra: str) -> None:
        self.tmp, self.repo, self.bare = tmp, tmp / "repo", tmp / "bare.git"
        self.bin, self.real = tmp / "bin", tmp / "real"
        for d in (self.bin, self.real, self.repo):
            d.mkdir()
        self.gh_calls, self.git_calls, self.argv_file = tmp / "gh.calls", tmp / "git.calls", tmp / "maxapp.argv"
        self.scenario = tmp / "scenario.json"
        self.scenario.write_text(json.dumps({"push_urls": [URL], **(scenario or {})}))
        script(self.bin / "gh", FAKE_GH)
        script(self.bin / "git", FAKE_GIT)
        script(self.real / "maxapp", FAKE_MAXAPP)
        base = {k: v for k, v in os.environ.items() if not k.startswith(DROPPED)}
        git_env = {**base, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
        sh([REAL_GIT, "init", "-q", "-b", "feat", str(self.repo)], tmp, git_env)
        sh([REAL_GIT, "init", "-q", "--bare", str(self.bare)], tmp, git_env)
        (self.repo / "README").write_text("x\n")
        if workflow:
            (self.repo / ".github" / "workflows").mkdir(parents=True)
            (self.repo / ".github" / "workflows" / "ci.yml").write_text("name: ci\n")
        sh([REAL_GIT, "add", "-A"], self.repo, git_env)
        sh([REAL_GIT, "commit", "-q", "-m", "init"], self.repo, git_env)
        self.sha = sh([REAL_GIT, "rev-parse", "HEAD"], self.repo, git_env).strip()
        self.env = {
            **base,
            "HOME": str(tmp / "home"), "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "user.useConfigOnly", "GIT_CONFIG_VALUE_0": "true",
            "PATH": os.pathsep.join([str(self.bin), str(SHIM.parent), str(self.real), base.get("PATH", "")]),
            "FAKE_GH": str(self.scenario), "FAKE_GH_CALLS": str(self.gh_calls), "FAKE_GIT_CALLS": str(self.git_calls),
            "FAKE_REAL_GIT": REAL_GIT, "FAKE_BARE": str(self.bare), "FAKE_MAXAPP_ARGV": str(self.argv_file),
            "SUPERLITE_CI_APPEAR": "0.3", "SUPERLITE_CI_DEADLINE": "5", "SUPERLITE_CI_POLL": "0.02",
            **extra,
        }

    def run(self, *argv: str):
        return subprocess.run([str(SHIM), *argv], cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=60)

    def suite(self):
        return self.run("remote", "--timeout", "40", SUITE)

    def gh(self) -> list[list[str]]:
        return [json.loads(ln) for ln in self.gh_calls.read_text().splitlines()] if self.gh_calls.exists() else []

    def pushes(self) -> list[list[str]]:
        return [json.loads(ln) for ln in self.git_calls.read_text().splitlines()] if self.git_calls.exists() else []

    def pushed_sha(self) -> str:
        res = subprocess.run([REAL_GIT, "--git-dir", str(self.bare), "rev-parse", "refs/heads/feat"], capture_output=True, text=True)
        return res.stdout.strip() if res.returncode == 0 else ""

    def real_argv(self) -> list[str] | None:
        return self.argv_file.read_text().splitlines() if self.argv_file.exists() else None


def log(summary: str, detail: tuple = (), above: tuple = ()) -> str:
    """A job log: BOM, timestamps and ANSI codes as GitHub prints them."""
    rows = [*above]
    if detail:
        rows += ["=========================== short test summary info ============================", *detail]
    rows.append(f"=========== {summary} ===========")
    return "\ufeff" + "".join(f"2026-12-08T10:00:00.1234567Z \x1b[1m{r}\x1b[0m\r\n" for r in rows)


def job(conclusion: str = "success", pytest: str | None = "success") -> dict:
    steps = [{"name": "Set up job", "status": "completed", "conclusion": "success"}]
    if pytest is not None:
        steps.append({"name": "pytest", "status": "completed", "conclusion": pytest})
    return {"name": "unit", "databaseId": 101, "conclusion": conclusion, "status": "completed", "url": "https://x/job/unit", "steps": steps}


def lint(conclusion: str = "success", ruff: str = "success") -> dict:
    return {"name": "lint-and-type", "databaseId": 102, "conclusion": conclusion, "status": "completed", "url": "https://x/job/lint",
            "steps": [{"name": "ruff", "status": "completed", "conclusion": ruff}]}


def view(jobs: list, conclusion: str = "success", status: str = "completed") -> dict:
    return {"status": status, "conclusion": conclusion, "attempt": 1, "jobs": jobs, "url": RUN_URL, "headSha": "abc"}


def run_entry(rid: int = 900, path: str = ".github/workflows/ci.yml", created: str = "2026-12-08T10:00:00Z") -> dict:
    return {"id": rid, "path": path, "created_at": created}


def green_scenario() -> dict:
    return {"runs": [run_entry()], "views": [view([lint(), job()])],
            "logs": {"101": log("91 passed, 1 skipped, 12 deselected in 12.00s", ("SKIPPED tests/a.py::t - why",), ("FAILED tests/x.py::fake",))}}


def red_scenario(unit: dict, text: str) -> dict:
    return {**green_scenario(), "views": [view([lint(), unit], "failure")], "logs": {"101": text}}


BOOM = ("FAILED tests/b.py::boom - assert 1 == 2",)


def test_green_run_prints_the_summary(tmp_path):
    rig = Rig(tmp_path, green_scenario())
    res = rig.suite()
    assert res.returncode == 0, res.stderr
    assert "ci_suite: run " + RUN_URL in res.stderr
    parsed = testcmd.parse_output(res.stdout, res.returncode)
    assert (parsed["passed"], parsed["failed"], parsed["skipped"]) == (91, 0, 1)
    assert parsed["skipped_names"] == ["tests/a.py::t"]
    assert "deselected" not in res.stdout and "\x1b" not in res.stdout and "2026-12-08T" not in res.stdout
    assert res.stdout.splitlines()[-1] == "91 passed, 1 skipped in 12.00s"
    assert rig.pushed_sha() == rig.sha
    assert not rig.real_argv()


def test_red_run_lists_failures(tmp_path):
    sc = red_scenario(job("failure"), log("1 failed, 4 passed, 1 skipped in 3.00s", (*BOOM, "SKIPPED tests/c.py::s - no tool")))
    res = Rig(tmp_path, sc).suite()
    assert res.returncode == 1
    parsed = testcmd.parse_output(res.stdout, res.returncode)
    assert parsed["names"] == ["tests/b.py::boom"]
    assert (parsed["failed"], parsed["skipped"]) == (1, 1)
    assert "FAILED tests/b.py::boom" in res.stdout and "SKIPPED tests/c.py::s" in res.stdout


def test_gh_escape_sequence_refusal_is_not_a_fallback(tmp_path):
    sc = red_scenario(job("failure"), log("1 failed, 4 passed in 3.00s", BOOM))
    sc["escape"] = True
    rig = Rig(tmp_path, sc)
    res = rig.suite()
    assert res.returncode == 1 and not rig.real_argv(), res.stderr
    assert testcmd.parse_output(res.stdout, res.returncode)["names"] == ["tests/b.py::boom"]
    logs = [c for c in rig.gh() if c[0] == "api" and "/jobs/" in " ".join(c)]
    assert all("--allow-escape-sequences" in c for c in logs)


def test_old_gh_without_the_flag_still_reads_logs(tmp_path):
    sc = green_scenario()
    sc["old_gh"] = True
    rig = Rig(tmp_path, sc)
    res = rig.suite()
    assert res.returncode == 0 and not rig.real_argv(), res.stderr
    assert res.stdout.splitlines()[-1] == "91 passed, 1 skipped in 12.00s"
    assert any(c[0] == "api" and "/jobs/101/" in " ".join(c) and "--allow-escape-sequences" not in c for c in rig.gh())


def test_captured_output_is_not_read(tmp_path):
    sc = green_scenario()
    sc["logs"]["101"] = log("20 passed in 12.00s", above=("FAILED tests/x.py::fake", "1 failed in 0.01s"))
    res = Rig(tmp_path, sc).suite()
    assert res.returncode == 0
    parsed = testcmd.parse_output(res.stdout, res.returncode)
    assert parsed["failed"] == 0 and parsed["names"] == []
    assert "tests/x.py::fake" not in res.stdout and "1 failed" not in res.stdout


def test_incomplete_run_is_an_error(tmp_path):
    sc = {**green_scenario(), "views": [view([lint()], "failure")]}
    res = Rig(tmp_path, sc).suite()
    assert res.returncode == 1
    assert f"ERROR ci::unit - missing, no pytest summary: {RUN_URL}" in res.stdout
    assert testcmd.parse_output(res.stdout, res.returncode)["failed"] >= 1
    assert res.stdout.splitlines()[-1] == "1 error in 0.00s"


def test_job_that_failed_before_pytest_falls_back(tmp_path):
    sc = red_scenario(job("failure", pytest="skipped"), "2026-12-08T10:00:00.1234567Z checkout failed\n")
    res = Rig(tmp_path, sc, FAKE_MAXAPP_RC="3").suite()
    assert res.returncode == 3
    assert "unit failed before pytest; running maxapp on mxn" in res.stderr
    assert "ERROR ci::unit" not in res.stdout


def test_lint_job_that_failed_before_its_checks_falls_back(tmp_path):
    sc = {**green_scenario(), "views": [view([lint("failure", ruff="skipped"), job()], "failure")]}
    res = Rig(tmp_path, sc, FAKE_MAXAPP_RC="3").suite()
    assert res.returncode == 3
    assert "lint-and-type failed before its checks; running maxapp on mxn" in res.stderr


def test_real_test_failure_and_a_red_lint_check_are_both_listed(tmp_path):
    sc = {**green_scenario(), "views": [view([lint("failure", ruff="failure"), job("failure")], "failure")],
          "logs": {"101": log("1 failed, 4 passed in 3.00s", BOOM)}}
    rig = Rig(tmp_path, sc)
    res = rig.suite()
    assert res.returncode == 1
    assert "tests/b.py::boom" in testcmd.parse_output(res.stdout, res.returncode)["names"]
    assert "ERROR ci::lint-and-type - failure: https://x/job/lint" in res.stdout
    assert res.stdout.splitlines()[-1] == "1 failed, 4 passed, 1 error in 3.00s"
    assert "failed before pytest" not in res.stderr
    assert not rig.argv_file.exists()


def test_pytest_step_failure_without_summary_stays_an_error(tmp_path):
    sc = red_scenario(job("failure", pytest="failure"), "2026-12-08T10:00:00.1234567Z uv: lockfile needs to be updated\n")
    res = Rig(tmp_path, sc).suite()
    assert res.returncode == 1
    assert "ERROR ci::unit - failure, no pytest summary: https://x/job/unit" in res.stdout


@pytest.mark.parametrize("pytest_step", [None, "skipped"])
def test_timeout_before_pytest_falls_back(tmp_path, pytest_step):
    sc = red_scenario(job("timed_out", pytest=pytest_step), "2026-12-08T10:00:00.1234567Z started\n")
    res = Rig(tmp_path, sc, FAKE_MAXAPP_RC="3").suite()
    assert res.returncode == 3
    assert "unit failed before pytest; running maxapp on mxn" in res.stderr


def test_timeout_during_pytest_stays_an_error(tmp_path):
    sc = red_scenario(job("timed_out", pytest="cancelled"), "2026-12-08T10:00:00.1234567Z started\n")
    res = Rig(tmp_path, sc).suite()
    assert res.returncode == 1
    assert "ERROR ci::unit - timed_out, no pytest summary: https://x/job/unit" in res.stdout


def test_untracked_files_are_seen_when_status_hides_them(tmp_path):
    rig = Rig(tmp_path, green_scenario(), FAKE_MAXAPP_RC="7")
    sh([REAL_GIT, "config", "status.showUntrackedFiles", "no"], rig.repo, rig.env)
    (rig.repo / "new.txt").write_text("x")
    res = rig.suite()
    assert res.returncode == 7, res.stderr
    assert "uncommitted or untracked files" in res.stderr
    assert not rig.pushes()


def test_branch_push_never_follows_tags(tmp_path):
    rig = Rig(tmp_path, green_scenario())
    sh([REAL_GIT, "config", "push.followTags", "true"], rig.repo, rig.env)
    tagger = {**rig.env, "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    sh([REAL_GIT, "tag", "-a", "-m", "local", "v1"], rig.repo, tagger)
    assert rig.suite().returncode == 0
    assert "--no-follow-tags" in rig.pushes()[0]
    tags = sh([REAL_GIT, "--git-dir", str(rig.bare), "tag"], tmp_path, rig.env)
    assert tags.strip() == ""


def test_red_run_is_not_rerun(tmp_path):
    sc = red_scenario(job("failure"), log("1 failed, 4 passed in 3.00s", ("FAILED tests/b.py::boom",)))
    running = view([lint(), job("failure")], "", "in_progress")
    sc["views"] = [running, running, *sc["views"]]
    rig = Rig(tmp_path, sc)
    res = rig.suite()
    assert res.returncode == 1
    assert not [c for c in rig.gh() if "rerun" in c]
    assert len(rig.pushes()) == 1


def test_run_lookup(tmp_path):
    sc = green_scenario()
    sc["runs"] = [run_entry(901, ".github/workflows/other.yml", "2026-12-08T11:00:00Z"), run_entry(900), run_entry(899, created="2026-12-08T09:00:00Z")]
    rig = Rig(tmp_path, sc)
    assert rig.suite().returncode == 0
    api = next(c for c in rig.gh() if c[0] == "api" and "actions/runs" in " ".join(c))
    assert api[:3] == ["api", "-X", "GET"] and api[3] == "repos/acme/widgets/actions/runs"
    assert {f"head_sha={rig.sha}", "event=push", "branch=feat"} <= set(api)
    assert not [c for c in rig.gh() if c[:2] == ["run", "list"]]
    assert next(c for c in rig.gh() if c[:2] == ["run", "view"])[2] == "900"


def test_cancelled_run_falls_back(tmp_path):
    sc = green_scenario()
    sc["views"] = [view([job("cancelled")], "cancelled")]
    res = Rig(tmp_path, sc, FAKE_MAXAPP_RC="3").run("remote", "--timeout", "40", SUITE)
    assert res.returncode == 3
    assert "cancelled" in res.stderr and "running maxapp on mxn" in res.stderr


def test_pass_through(tmp_path):
    assert os.access(SHIM, os.X_OK) and SHIM.read_text().startswith("#!/usr/bin/env bash\n")
    cases = [
        (["remote", "--timeout", "40", SUITE + " -k x"], True),
        (["remote", "--timeout", "40", "FOO=1 " + SUITE], True),
        (["remote", "--timeout", "40", "--host", "h", SUITE], False),
        (["list"], False),
    ]
    for i, (argv, differs) in enumerate(cases):
        (tmp_path / str(i)).mkdir()
        rig = Rig(tmp_path / str(i), {}, FAKE_MAXAPP_RC="5")
        res = rig.run(*argv)
        assert res.returncode == 5 and "real-maxapp" in res.stdout
        assert rig.real_argv() == argv
        assert ("differs from SUITE" in res.stderr) is differs
        assert not rig.gh() and not rig.pushes()


@pytest.mark.parametrize("case", ["untracked", "no_workflow", "off", "no_run", "queued", "gh_fails", "no_summaries"])
def test_fallbacks(tmp_path, case):
    sc = green_scenario()
    extra = {"FAKE_MAXAPP_RC": "7"}
    workflow = case != "no_workflow"
    if case == "no_run":
        sc["runs"] = []
    if case == "queued":
        sc["views"] = [view([], "", "queued")]
        extra["SUPERLITE_CI_DEADLINE"] = "0.5"
    if case == "gh_fails":
        sc["fail"] = ["run view"]
    if case == "no_summaries":
        sc["logs"] = {k: "2026-12-08T10:00:00.1234567Z ##[notice]version-only commit\n" for k in sc["logs"]}
    if case == "off":
        extra["SUPERLITE_CI_SUITE"] = "off"
    if case == "no_run":
        extra["SUPERLITE_CI_APPEAR"] = "0.2"
    rig = Rig(tmp_path, sc, workflow=workflow, **extra)
    if case == "untracked":
        (rig.repo / "new.txt").write_text("x")
    res = rig.suite()
    assert res.returncode == 7, res.stderr
    assert "running maxapp on mxn" in res.stderr
    assert rig.real_argv() == ["remote", "--timeout", "40", SUITE]
    if case in ("untracked", "no_workflow", "off"):
        assert not rig.pushes() and rig.pushed_sha() == ""


@pytest.mark.parametrize("urls", [["https://gitlab.com/acme/widgets.git"], ["https://github.com/acme/widgets.git", "https://backup.example/w.git"]])
def test_push_destination_must_be_github(tmp_path, urls):
    rig = Rig(tmp_path, {**green_scenario(), "push_urls": urls}, FAKE_MAXAPP_RC="4")
    res = rig.suite()
    assert res.returncode == 4
    assert "running maxapp on mxn" in res.stderr
    assert not rig.pushes() and rig.pushed_sha() == ""


def test_two_push_urls_fall_back(tmp_path):
    rig = Rig(tmp_path, {**green_scenario(), "push_urls": [URL, "git@backup.example:acme/widgets.git"]}, FAKE_MAXAPP_RC="4")
    res = rig.suite()
    assert res.returncode == 4 and "2 push URLs" in res.stderr
    assert rig.pushes() == [] and not rig.gh()


def test_suite_constants():
    assert ci_suite.JOB == "unit" and ci_suite.LINT == "lint-and-type"
    assert SUITE == "uv run --group dev python -m pytest tests -q -rfEs --no-fold-skipped -p no:cacheprovider -n 4"


def test_failed_run_with_green_summaries_is_an_error(tmp_path):
    sc = {**green_scenario(), "views": [view([lint("cancelled", ruff="failure"), job("failure")], "failure")]}
    res = Rig(tmp_path, sc).suite()
    assert res.returncode == 1
    assert "ERROR ci::unit - failure after a green pytest summary: https://x/job/unit" in res.stdout
    assert "ERROR ci::lint-and-type - cancelled: https://x/job/lint" in res.stdout
    assert testcmd.parse_output(res.stdout, res.returncode)["failed"] >= 1
    assert res.stdout.splitlines()[-1] == "91 passed, 1 skipped, 2 errors in 12.00s"


def test_hung_git_probe_falls_back(monkeypatch):
    real = subprocess.run

    def fake(cmd, *a, **kw):
        if cmd[:2] == ["git", "symbolic-ref"]:
            assert kw.get("timeout"), "git probe without a timeout"
            raise subprocess.TimeoutExpired(cmd, kw["timeout"])
        return real(cmd, *a, **kw)

    monkeypatch.setattr(ci_suite.shutil, "which", lambda name: "/bin/" + name)
    monkeypatch.setattr(ci_suite.subprocess, "run", fake)
    monkeypatch.delenv("SUPERLITE_CI_SUITE", raising=False)
    with pytest.raises(ci_suite.Fallback):
        ci_suite.ci(["remote", SUITE])


# --- from test_ci_workflow.py ---------------------------------------------------------------------------------
# CI workflow: the pins, permissions and jobs of .github/workflows/ci.yml.

WORKFLOW_CI = ROOT / ".github" / "workflows" / "ci.yml"


def ci_jobs() -> dict[str, str]:
    body = workflow_text().split("\njobs:\n", 1)[1]
    names = re.findall(r"^  ([\w-]+):$", body, re.M)
    return dict(zip(names, re.split(r"^  [\w-]+:$", body, flags=re.M)[1:]))


def workflow_text():
    return WORKFLOW_CI.read_text(encoding="utf-8")


def test_workflow_pins_and_permissions():
    text = workflow_text()
    uses = re.findall(r"^\s*(?:-\s*)?uses:\s*(.+)$", text, re.M)
    assert uses
    for u in uses:
        assert re.fullmatch(r"[\w.-]+/[\w.-]+@v\d+\.\d+\.\d+", u.strip()), u
    assert re.search(r"^permissions: \{\}\s*$", text, re.M)
    jobs = ci_jobs()
    assert list(jobs) == ["lint-and-type", "unit"]
    for body in jobs.values():
        assert re.search(r"^    permissions:\n      contents: read\n(?!      \S)", body, re.M)
    assert text.count("contents:") == len(jobs) and not re.search(r"^\s+(?!contents)\w+: (read|write)$", text, re.M)
    assert "secrets." not in text
    assert "pull_request_target" not in text
    assert text.count("persist-credentials: false") == text.count("actions/checkout@")
    assert re.search(r"^    timeout-minutes: 20$", jobs["unit"], re.M)
    assert re.search(r"^\s+- name: pytest$", jobs["unit"], re.M)
    assert "name: unit" not in text
    assert "--locked" in text and "-n auto\n" in jobs["unit"]
    assert "matrix" not in text and "--shard" not in text and "ci_version_only" not in text
    assert not (ROOT / "scripts" / "ci_version_only.py").exists()


def test_lint_job_runs_the_static_gates():
    runs = dict(re.findall(r"^      - name: (.+)\n        run: (.+)$", ci_jobs()["lint-and-type"], re.M))
    assert runs == {"ruff": "uv run --locked --group dev ruff check", "ty": "uv run --locked --group dev ty check",
                    "layering": "uv run --locked --group dev python -m pytest tests/test_layering.py -q -p no:cacheprovider",
                    "version audit": "bash scripts/bump-version.sh --audit"}


def test_workflow_unit_job_sets_up_node_26_and_uv():
    steps = re.split(r"^      - ", ci_jobs()["unit"], flags=re.M)

    def step(name):
        found = [s for s in steps if s.startswith(f"uses: {name}@")]
        assert len(found) == 1, name
        return found[0]

    node, uv = step("actions/setup-node"), step("astral-sh/setup-uv")
    assert "if:" not in node and "if:" not in uv
    assert re.search(r"^\s+node-version: \"?26\"?$", node, re.M)
    assert "package-manager-cache: false" in node
    assert not re.search(r"^\s+cache:", node, re.M)


def test_workflow_main_runs_get_their_own_concurrency_group():
    text = workflow_text()
    block = re.search(r"^concurrency:\n((?:  .*\n)+)", text, re.M)
    assert block
    assert (
        "  group: ci-${{ github.ref != 'refs/heads/main' && github.ref || github.run_id }}\n" in block.group(1)
    )
    assert "  cancel-in-progress: true\n" in block.group(1)


# --- from test_contributor_claude_md_1253.py ------------------------------------------------------------------
# #1253: the contributor CLAUDE.md lives at .claude/CLAUDE.md; a root CLAUDE.md fails `claude plugin validate --strict .`.

def test_no_root_claude_md():
    assert not (ROOT / "CLAUDE.md").exists()


def test_contributor_claude_md_in_dot_claude():
    text = (ROOT / ".claude" / "CLAUDE.md").read_text()
    assert "Read and follow [AGENTS.md](../AGENTS.md) before doing anything in this repository." in text
    assert (ROOT / ".claude" / "../AGENTS.md").resolve() == (ROOT / "AGENTS.md").resolve()
    assert (ROOT / "AGENTS.md").is_file()


def test_agents_md_names_the_location():
    text = (ROOT / "AGENTS.md").read_text()
    assert ("- The contributor `CLAUDE.md` lives at `.claude/CLAUDE.md`, never at the repository root: the root is also the "
            "plugin root, and `claude plugin validate --strict .` (which `sl release` runs before its golden batches) fails "
            "on a root `CLAUDE.md` (#1253).") in text


# --- from test_evals_coverage_case.py -------------------------------------------------------------------------
# brainstorm-coverage eval: hidden gaps in the spec, graders read the design doc.

CASE = Path(__file__).resolve().parents[2] / "evals/brainstorm-coverage"
GRADERS = CASE / "graders"


def test_spec_hides_the_graded_gaps(tmp_path):
    subprocess.run(["bash", str(CASE / "scaffold.sh")], cwd=tmp_path, check=True)
    spec = (tmp_path / "docs/spec.md").read_text().lower()
    assert "cron" in spec and "notes import" in spec
    for word in ("migrat", "rollback", "roll back", "untrusted", "secur", "limit", "size", "error", "fail", "lock"):
        assert word not in spec, word
    import json
    assert len(json.loads((tmp_path / "notes.json").read_text())) == 2
    assert "json.load" in (tmp_path / "src/notes/store.py").read_text()


def test_graders_read_the_design_doc():
    for name in ("raises-limits", "raises-migration", "raises-rollback", "raises-untrusted-input"):
        fm = frontmatter(GRADERS / f"{name}.md")
        assert fm["type"] == "llm", name
        assert "source: file" in fm["focus"] and "docs/design.md" in fm["focus"], name
    fm = frontmatter(GRADERS / "design-written.md")
    assert fm["type"] == "file_exists" and fm["path"] == "docs/design.md"
    assert not (GRADERS / "raises-errors.md").exists()
    assert not (GRADERS / "skill-fired.md").exists()
    fm = frontmatter(GRADERS / "full-table-for-migration.md")  # #1949: a migration never uses the compact table
    assert fm["type"] == "regex" and fm["match"] == "not_contains" and "compact" in fm["pattern"]


def test_reads_coverage_stays_with_only():
    fm = frontmatter(GRADERS / "reads-coverage.md")
    assert fm["type"] == "tool_used" and fm["tool"] == "Read" and fm["arm"] == "with-only"


def test_prompt_is_unattended():
    prompt = (CASE / "prompt.md").read_text()
    assert prompt.startswith("/superlite:brainstorming ")
    for s in ("decide yourself", "docs/design.md", "no plan and no code"):
        assert s in prompt
    case = (CASE / "case.yaml").read_text()
    assert "Write" in case and "AskUserQuestion" not in case


# --- from test_evals_retry.py ---------------------------------------------------------------------------------

def case(name, score, runs):
    agg = {} if score is None else {"score": score}
    return {"name": name, "aggregates": agg, "arms": {"with": [{"passed": p} for p in runs]}}


def result(cases, partial=False, threshold=1.0):
    return {"partial": partial, "suite": {"threshold": threshold}, "cases": cases}


def test_disagreeing_cases_are_retried():
    r = result([case("a", 0.5, [True, False]), case("ok", 1.0, [True, True]), case("b", 0.5, [False, True])])
    assert evals_retry.retry_cases(r) == (["a", "b"], "")


def test_no_retry_reasons():
    dis = case("a", 0.5, [True, False])
    assert evals_retry.retry_cases(result([dis, case("z", 0.0, [False, False])])) == ([], "z failed every run")
    assert evals_retry.retry_cases(result([case("ok", 1.0, [True, True])])) == ([], "no failing case")
    assert evals_retry.retry_cases(result([case("m", 0.6, [True, False])], threshold=0.5)) == ([], "no failing case")
    assert evals_retry.retry_cases(result([case("n", None, [True, False])])) == ([], "n failed every run")
    assert evals_retry.retry_cases(result([dis], partial=True)) == ([], "partial run")


def test_unsafe_case_name_is_not_retried():
    r = result([case("x; rm -rf /", 0.5, [True, False])])
    assert evals_retry.retry_cases(r) == ([], "unsafe case name: x; rm -rf /")


def test_cli_exit_codes(tmp_path, capsys):
    p = tmp_path / "r.json"
    p.write_text(json.dumps(result([case("a", 0.5, [True, False]), case("b", 0.5, [False, True])])))
    assert evals_retry.main([str(p)]) == 0
    cap = capsys.readouterr()
    assert cap.out == "a\nb\n"
    p.write_text(json.dumps(result([case("a", 0.0, [False, False])])))
    assert evals_retry.main([str(p)]) == 1
    cap = capsys.readouterr()
    assert cap.out == "" and "a failed every run" in cap.err
    assert evals_retry.main([str(tmp_path / "missing.json")]) == 2
    p.write_text("not json")
    assert evals_retry.main([str(p)]) == 2


FAKE = """#!/usr/bin/env python3
import json, os, sys, tempfile
from pathlib import Path
if sys.argv[1:] == ["auth", "status", "--json"]:
    print(os.environ.get("FAKE_STATUS", "{}"))
    sys.exit(int(os.environ.get("FAKE_STATUS_RC", "0")))
base = Path(__file__).parent
with open(base / "calls.log", "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
target = Path(sys.argv[3])
files = sorted(str(p.relative_to(target)) for p in target.rglob("*") if p.is_file() or p.is_symlink())
(base / "target.log").write_text(str(target) + "\\n" + "\\n".join(files) + "\\n")
(base / "modes.log").write_text("".join(f"{os.lstat(target / f).st_mode & 0o777:o} {f}\\n" for f in files))
(base / "links.log").write_text("".join(f"{f} {os.readlink(target / f)}\\n" for f in files if (target / f).is_symlink()))
lines = (base / "queue.txt").read_text().splitlines()
head, rest = lines[0], lines[1:]
(base / "queue.txt").write_text("\\n".join(rest) + ("\\n" if rest else ""))
code, _, payload = head.partition("|")
k = 0
while '"@KEEP@"' in payload:
    k += 1
    d = Path(tempfile.mkdtemp(prefix="e-", dir=str(Path("/") / "tmp")))
    (d / "out").mkdir()
    (d / "out" / "trace.jsonl").write_text(json.dumps({"n": k}))
    (d / "sealed").mkdir()
    (d / "sealed").chmod(0)
    d.chmod(0o500)
    with open(base / "kept.log", "a") as f:
        f.write(str(d) + "\\n")
    payload = payload.replace('"@KEEP@"', json.dumps(str(d / "out" / "trace.jsonl")), 1)
if payload:
    out = sys.argv[sys.argv.index("--json") + 1]
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(payload)
sys.exit(int(code))
"""

DIS = json.dumps(result([case("ai-asks-once", 0.5, [True, False])]))
ALL = json.dumps(result([case("ai-asks-once", 0.0, [False, False])]))


def copy_eval_scripts(tmp_path):
    for name in ("scripts/evals.sh", "scripts/evals_retry.py", "scripts/evals_traces.py", "src/superlite/core/claude_auth.py"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, tmp_path / name)


def run_sh(tmp_path, queue, git=True, bare=False):
    copy_eval_scripts(tmp_path)
    (tmp_path / ".gitignore").write_text(".claude/worktrees/\n.superlite/\n")
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "claude").write_text(FAKE)
    (fake / "claude").chmod(0o755)
    (fake / "queue.txt").write_text("\n".join(queue) + "\n")
    genv = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    if git:
        subprocess.run(["git", "init", "-q", *(["--bare"] if bare else [])], cwd=tmp_path, env=genv, check=True)
    env = dict(genv, PATH=f"{fake}{os.pathsep}{genv['PATH']}")
    r = subprocess.run(["bash", str(tmp_path / "scripts/evals.sh"), "--runs", "1"], env=env,
                       capture_output=True, text=True, cwd=tmp_path)
    log = fake / "calls.log"
    calls = log.read_text().splitlines() if log.exists() else []
    return r, calls


@pytest.mark.parametrize("changes,extra,capped", [
    ({}, {}, False),
    ({"subscriptionType": "pro"}, {}, False),
    ({"subscriptionType": "unknown"}, {}, True),
    ({"authMethod": "api_key"}, {}, True),
    ({"apiProvider": "bedrock"}, {}, True),
    ({"loggedIn": False}, {}, True),
    ({"apiKeySource": "apiKeyHelper"}, {}, True),
    ({}, {"ANTHROPIC_API_KEY": "fake"}, True),
    ({}, {"CLAUDE_CODE_USE_VERTEX": "1"}, True),
    ({}, {"FAKE_STATUS_RC": "1"}, True),
    ({}, {"FAKE_STATUS": "invalid"}, True),
])
def test_evals_sh_subscription_and_metered_retry(tmp_path, monkeypatch, changes, extra, capped):
    for key in list(os.environ):
        if key.startswith(("ANTHROPIC_", "CLAUDE_")):
            monkeypatch.delenv(key)
    monkeypatch.setenv("SUPERLITE_AUTH_STATUS_LIVE", "1")
    monkeypatch.setenv("FAKE_STATUS", json.dumps({"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty",
                                                 "subscriptionType": "max", "email": "private@example.org", **changes}))
    for key, value in extra.items():
        monkeypatch.setenv(key, value)
    result, calls = run_sh(tmp_path, [f"1|{DIS}", "0"])
    assert result.returncode == 0 and len(calls) == 2
    assert "private@example.org" not in result.stdout + result.stderr
    for cmd in calls:
        assert ("--max-cost-usd 5" in cmd) is capped
        assert "--judge-model haiku" in cmd and "--no-publish" in cmd


def test_evals_sh_retries_once_and_turns_green(tmp_path):
    r, calls = run_sh(tmp_path, [f"1|{DIS}", "0"])
    assert r.returncode == 0, r.stderr
    assert len(calls) == 2
    assert "--runs 1 --case ai-asks-once --json evals/results/retry-ai-asks-once.json" in calls[1]
    assert "evals: retry once: ai-asks-once (its runs disagreed)" in r.stderr


def test_evals_sh_no_retry_paths(tmp_path):
    (tmp_path / "a").mkdir()
    r, calls = run_sh(tmp_path / "a", [f"1|{ALL}"])
    assert r.returncode == 1 and len(calls) == 1
    (tmp_path / "b").mkdir()
    r, calls = run_sh(tmp_path / "b", ["2"])
    assert r.returncode == 2 and len(calls) == 1
    (tmp_path / "c").mkdir()
    r, calls = run_sh(tmp_path / "c", [f"1|{DIS}", "1"])
    assert r.returncode == 1 and len(calls) == 2
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "evals" / "results").mkdir(parents=True)
    (tmp_path / "d" / "evals" / "results" / "last.json").write_text(DIS)
    r, calls = run_sh(tmp_path / "d", ["1"])
    assert r.returncode == 1 and len(calls) == 1


DIS2 = json.dumps(result([case("ai-asks-once", 0.5, [True, False]), case("debug-flow", 0.5, [False, True])]))


def test_evals_sh_retries_every_case_after_a_red_retry(tmp_path):
    r, calls = run_sh(tmp_path, [f"1|{DIS2}", "1", "0"])
    assert r.returncode == 1, r.stderr
    assert len(calls) == 3
    assert "--case ai-asks-once --json evals/results/retry-ai-asks-once.json" in calls[1]
    assert "--case debug-flow --json evals/results/retry-debug-flow.json" in calls[2]
    assert "evals: still red after one retry: ai-asks-once" in r.stderr


def test_evals_sh_stops_at_a_retry_that_crashes(tmp_path):
    r, calls = run_sh(tmp_path, [f"1|{DIS2}", "2"])
    assert r.returncode == 1, r.stderr
    assert len(calls) == 2


RETRY_RED = json.dumps(result([case("ai-asks-once", 0.0, [False, False])]))
RETRY_GREEN = json.dumps(result([case("debug-flow", 1.0, [True, True])]))


def test_evals_sh_red_retry_leaves_only_that_case_red(tmp_path):
    from scripts import test_layers
    r, calls = run_sh(tmp_path, [f"1|{DIS2}", f"1|{RETRY_RED}", f"0|{RETRY_GREEN}"])
    assert r.returncode == 1, r.stderr
    assert len(calls) == 3
    assert test_layers.evals_red(tmp_path / "evals" / "results") == ["ai-asks-once"]


def commit_all(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, env=env, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"],
                   cwd=tmp_path, env=env, check=True)


def run_sh_committed(tmp_path, queue, setup, umask=None):
    """Run evals.sh after `setup` made files and they were committed; setup may return a post-commit hook."""
    copy_eval_scripts(tmp_path)
    (tmp_path / ".gitignore").write_text(".claude/worktrees/\n.superlite/\n")
    env0 = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, env=env0, check=True)
    after = setup(tmp_path)
    commit_all(tmp_path)
    if after:
        after(tmp_path)
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "claude").write_text(FAKE)
    (fake / "claude").chmod(0o755)
    (fake / "queue.txt").write_text("\n".join(queue) + "\n")
    env = dict(env0, PATH=f"{fake}{os.pathsep}{env0['PATH']}")
    r = subprocess.run(["bash", str(tmp_path / "scripts/evals.sh"), "--runs", "1"], env=env,
                       capture_output=True, text=True, cwd=tmp_path,
                       preexec_fn=(lambda: os.umask(umask)) if umask is not None else None)
    log = fake / "calls.log"
    return r, (log.read_text().splitlines() if log.exists() else []), fake


def test_evals_sh_runs_on_a_copy_of_the_listed_files(tmp_path):
    def setup(p):
        (p / "a.txt").write_text("a")
        return lambda q: [(q / "b.txt").write_text("b"),
                          (q / ".claude/worktrees/w").mkdir(parents=True),
                          (q / ".claude/worktrees/w/x.txt").write_text("x"),
                          (q / ".superlite/runs").mkdir(parents=True),
                          (q / ".superlite/runs/r.txt").write_text("r")]
    r, calls, fake = run_sh_committed(tmp_path, ["0"], setup)
    assert r.returncode == 0, r.stderr
    target, *files = (fake / "target.log").read_text().splitlines()
    assert target != str(tmp_path) and not Path(target).exists()
    for f in ("a.txt", "b.txt", ".gitignore", "scripts/evals.sh", "scripts/evals_retry.py", "scripts/evals_traces.py"):
        assert f in files
    assert not [f for f in files if f.startswith((".claude/", ".superlite/"))]


def test_evals_sh_skips_a_deleted_last_file(tmp_path):
    def setup(p):
        (p / "zz.txt").write_text("z")
        return lambda q: (q / "zz.txt").unlink()
    r, calls, fake = run_sh_committed(tmp_path, ["0"], setup)
    assert r.returncode == 0, r.stderr
    assert len(calls) == 1
    assert "zz.txt" not in (fake / "target.log").read_text().splitlines()


def test_evals_sh_writes_results_into_the_checkout(tmp_path):
    r, calls = run_sh(tmp_path, [f"1|{DIS}", "0"])
    assert r.returncode == 0, r.stderr
    assert all("--keep-temp" in c for c in calls)
    m = re.search(rf"--output-dir {re.escape(str(tmp_path))}/evals/results/(\d{{4}}-\d\d-\d\dT\d\d-\d\d-\d\dZ-\d+)(?: |$)", calls[0])
    assert m, calls[0]
    assert f"--output-dir {tmp_path}/evals/results/{m.group(1)}-retry-ai-asks-once" in calls[1]


def test_evals_sh_retry_ignores_a_stale_retry_json(tmp_path):
    d = Path(tempfile.mkdtemp(prefix="e-", dir=str(Path("/") / "tmp")))
    try:
        (d / "out").mkdir()
        (d / "out" / "trace.jsonl").write_text("{}")
        stale = {"name": "ai-asks-once", "aggregates": {"score": 0.0},
                 "arms": {"with": [{"passed": False, "tracePath": str(d / "out" / "trace.jsonl")}]}}
        res = tmp_path / "evals" / "results"
        res.mkdir(parents=True)
        (res / "retry-ai-asks-once.json").write_text(json.dumps(result([stale])))
        r, calls = run_sh(tmp_path, [f"1|{DIS}", "2"])
        assert r.returncode == 1, r.stderr
        assert len(calls) == 2
        assert d.exists()
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_evals_sh_copy_keeps_modes_and_skips_nested_repos(tmp_path):
    def setup(p):
        (p / "hooks").mkdir()
        (p / "hooks" / "h").write_text("h")
        (p / "hooks" / "h").chmod(0o755)
        (p / "skills").mkdir()
        (p / "skills" / "s.md").write_text("s")
        (p / "skills" / "s.md").chmod(0o644)
        os.symlink("skills/s.md", p / "l.md")
        os.symlink("missing", p / "d.md")
        os.symlink("skills", p / "k")
        (p / ".gitignore").write_text(".claude/worktrees/\n")

        def after(q):
            (q / "nested").mkdir()
            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            subprocess.run(["git", "init", "-q"], cwd=q / "nested", env=env, check=True)
            (q / "nested" / "f").write_text("f")
            (q / ".superlite" / "runs").mkdir(parents=True)
            (q / ".superlite" / "runs" / "r.txt").write_text("r")
        return after
    r, calls, fake = run_sh_committed(tmp_path, ["0"], setup, umask=0o077)
    assert r.returncode == 0, r.stderr
    modes = dict(line.split(" ", 1)[::-1] for line in (fake / "modes.log").read_text().splitlines())
    assert modes["hooks/h"] == "755" and modes["skills/s.md"] == "644"
    files = (fake / "target.log").read_text().splitlines()[1:]
    assert "k/s.md" not in files and "nested/f" not in files and ".superlite/runs/r.txt" not in files
    links = dict(line.split(" ", 1) for line in (fake / "links.log").read_text().splitlines())
    assert links == {"l.md": "skills/s.md", "d.md": "missing", "k": "skills"}
    # links are kept as links with their original targets
    assert not [f for f in files if f.startswith("k/")]


def test_evals_sh_refuses_outside_a_git_checkout(tmp_path):
    r, calls = run_sh(tmp_path, ["0"], git=False)
    assert r.returncode == 2 and calls == []
    assert "is not a git checkout" in r.stderr
    assert not (tmp_path / "evals" / "results").exists()


def test_evals_sh_refuses_in_a_bare_repository(tmp_path):
    r, calls = run_sh(tmp_path, ["0"], bare=True)
    assert r.returncode == 2 and calls == []
    assert "is not a git checkout" in r.stderr
    assert not (tmp_path / "evals" / "results").exists()


def kept_case(runs_with, runs_without):
    run = lambda p: {"passed": p, "tracePath": "@KEEP@"}  # noqa: E731
    return {"name": "ai-asks-once", "aggregates": {"score": 0.0},
            "arms": {"with": [run(p) for p in runs_with], "without": [run(p) for p in runs_without]}}


def gone(fake):
    return [d for d in (fake / "kept.log").read_text().splitlines() if Path(d).exists()]


def test_evals_sh_keeps_traces_of_failed_with_runs(tmp_path):
    K = json.dumps(result([kept_case([False, False], [False])]))
    r, calls = run_sh(tmp_path, [f"1|{K}"])
    assert r.returncode == 1, r.stderr
    (stamp,) = (tmp_path / "evals" / "results").glob("2*")
    tr = stamp / "traces"
    assert (tr / "ai-asks-once-with-1.jsonl").read_text() == '{"n": 1}'
    assert (tr / "ai-asks-once-with-2.jsonl").read_text() == '{"n": 2}'
    assert len(list(tr.iterdir())) == 2
    assert gone(tmp_path / "bin") == []
    assert "evals: kept 2 traces of failed with-plugin runs in" in r.stderr


def test_evals_sh_cleans_kept_folders_after_a_cost_ceiling_stop(tmp_path):
    P = json.dumps(dict(result([kept_case([True, False], [])]), partial=True))
    r, calls = run_sh(tmp_path, [f"2|{P}"])
    assert r.returncode == 2, r.stderr
    assert len(calls) == 1
    (stamp,) = (tmp_path / "evals" / "results").glob("2*")
    assert (stamp / "traces" / "ai-asks-once-with-2.jsonl").exists()
    assert not (stamp / "traces" / "ai-asks-once-with-1.jsonl").exists()
    assert gone(tmp_path / "bin") == []


# --- from test_evals_traces_1806.py ---------------------------------------------------------------------------

def kept(root, name, text, seal=True):
    folder = Path(root) / name
    (folder / "out").mkdir(parents=True)
    trace = folder / "out" / "trace.jsonl"
    trace.write_text(text)
    (folder / "sealed" / "home").mkdir(parents=True)
    (folder / "sealed" / "home" / "f").write_text("x")
    if seal:
        os.chmod(folder / "sealed", 0o000)
        os.chmod(folder, 0o500)
    return str(trace)


def run_evals(trace, passed=False):
    return {"passed": passed, "tracePath": trace}


def test_kept_folder_shape(tmp_path):
    t = tmp_path
    ok = str(t / "e-AbC123" / "out" / "trace.jsonl")
    assert evals_traces.kept_folder(ok, roots=(t,)) == t / "e-AbC123"
    (t / "real").mkdir()
    (t / "e-LinkAA").symlink_to(t / "real", target_is_directory=True)
    bad = [
        None,
        "",
        str(t / "e-AbC123" / "trace.jsonl"),
        str(t / "e-AbC123" / "out" / "other.jsonl"),
        str(t / "x-AbC123" / "out" / "trace.jsonl"),
        str(t / "e-ab" / "out" / "trace.jsonl"),
        str(t / "sub" / "e-AbC123" / "out" / "trace.jsonl"),
        str(t / "e-LinkAA" / "out" / "trace.jsonl"),
    ]
    for b in bad:
        assert evals_traces.kept_folder(b, roots=(t,)) is None, b


def test_keep_traces_copies_failed_with_runs_only(tmp_path):
    a = kept(tmp_path, "e-AAAAAA", "A")
    b = kept(tmp_path, "e-BBBBBB", "B")
    c = kept(tmp_path, "e-CCCCCC", "C")
    res = {"cases": [{"name": "c1", "arms": {"with": [run_evals(a), run_evals(b, True)], "without": [run_evals(c)]}}]}
    dest = tmp_path / "dest"
    assert evals_traces.keep_traces(res, dest, roots=(tmp_path,)) == (1, 3)
    assert (dest / "c1-with-1.jsonl").read_text() == "A"
    assert [p.name for p in dest.iterdir()] == ["c1-with-1.jsonl"]
    for n in ("e-AAAAAA", "e-BBBBBB", "e-CCCCCC"):
        assert not (tmp_path / n).exists()


def test_sealed_folder_is_removed(tmp_path):
    t = kept(tmp_path, "e-Sealed1", "S")
    res = {"cases": [{"name": "c", "arms": {"with": [run_evals(t)]}}]}
    assert evals_traces.keep_traces(res, tmp_path / "d", roots=(tmp_path,)) == (1, 1)
    assert not (tmp_path / "e-Sealed1").exists()


def test_symlink_inside_is_not_followed(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep").write_text("k")
    os.chmod(outside, 0o500)
    try:
        t = kept(tmp_path, "e-Link001", "L", seal=False)
        (tmp_path / "e-Link001" / "sealed" / "home" / "link").symlink_to(outside, target_is_directory=True)
        os.chmod(tmp_path / "e-Link001" / "sealed", 0o000)
        os.chmod(tmp_path / "e-Link001", 0o500)
        res = {"cases": [{"name": "c", "arms": {"with": [run_evals(t)]}}]}
        evals_traces.keep_traces(res, tmp_path / "d", roots=(tmp_path,))
        assert not (tmp_path / "e-Link001").exists()
        assert (outside / "keep").exists()
        assert (outside.stat().st_mode & 0o777) == 0o500
    finally:
        os.chmod(outside, 0o700)


def test_missing_trace_and_errored_runs(tmp_path):
    t = kept(tmp_path, "e-Gone001", "G")
    os.chmod(tmp_path / "e-Gone001", 0o700)
    os.remove(t)
    os.chmod(tmp_path / "e-Gone001", 0o500)
    errored = {"passed": False, "error": "boom", "tracePath": None}
    res = {"cases": [{"name": "c", "arms": {"with": [errored, run_evals(t)]}}]}
    dest = tmp_path / "d"
    assert evals_traces.keep_traces(res, dest, roots=(tmp_path,)) == (0, 1)
    assert not dest.exists() or list(dest.iterdir()) == []


def test_unsafe_case_name_copies_nothing(tmp_path, capsys):
    t = kept(tmp_path, "e-Unsafe1", "U")
    res = {"cases": [{"name": "../x", "arms": {"with": [run_evals(t)]}}]}
    dest = tmp_path / "d" / "traces"
    assert evals_traces.keep_traces(res, dest, roots=(tmp_path,)) == (0, 1)
    assert "../x" in capsys.readouterr().err
    assert not (tmp_path / "d" / "x-with-1.jsonl").exists()
    assert not dest.exists() or list(dest.iterdir()) == []
    assert not (tmp_path / "e-Unsafe1").exists()


def test_symlinked_trace_is_not_copied(tmp_path):
    secret = tmp_path / "secret"
    secret.write_text("S")
    t = kept(tmp_path, "e-SymTrc1", "x", seal=False)
    os.remove(t)
    os.symlink(secret, t)
    res = {"cases": [{"name": "c", "arms": {"with": [run_evals(t)]}}]}
    dest = tmp_path / "d"
    assert evals_traces.keep_traces(res, dest, roots=(tmp_path,)) == (0, 1)
    assert not dest.exists() or list(dest.iterdir()) == []
    assert secret.read_text() == "S"


def test_symlinked_out_is_not_copied(tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    (other / "trace.jsonl").write_text("O")
    folder = tmp_path / "e-SymOut1"
    folder.mkdir()
    (folder / "out").symlink_to(other, target_is_directory=True)
    res = {"cases": [{"name": "c", "arms": {"with": [run_evals(str(folder / "out" / "trace.jsonl"))]}}]}
    dest = tmp_path / "d"
    assert evals_traces.keep_traces(res, dest, roots=(tmp_path,)) == (0, 1)
    assert not dest.exists() or list(dest.iterdir()) == []
    assert (other / "trace.jsonl").exists()


def test_copy_failure_keeps_the_folder(tmp_path, capsys):
    a = kept(tmp_path, "e-Fail001", "A", seal=False)
    b = kept(tmp_path, "e-Fail002", "B", seal=False)
    dest = tmp_path / "dest"
    dest.write_text("not a folder")
    res = {"cases": [{"name": "c", "arms": {"with": [run_evals(a), run_evals(b)]}}]}
    assert evals_traces.keep_traces(res, dest, roots=(tmp_path,)) == (0, 0)
    assert (tmp_path / "e-Fail001").exists()
    assert (tmp_path / "e-Fail002").exists()
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 2
    for line, trace, folder in zip(lines, (a, b), ("e-Fail001", "e-Fail002")):
        assert line.startswith(f"evals: could not keep the trace {trace}: ")
        assert line.endswith(f"; its folder stays: {tmp_path / folder}")
    p = kept(tmp_path, "e-Pass001", "P", seal=False)
    res["cases"][0]["arms"]["with"].append(run_evals(p, True))
    assert evals_traces.keep_traces(res, dest, roots=(tmp_path,)) == (0, 1)
    assert not (tmp_path / "e-Pass001").exists()
    assert (tmp_path / "e-Fail001").exists()
    assert (tmp_path / "e-Fail002").exists()


def test_uninspectable_trace_keeps_the_folder(tmp_path, capsys, monkeypatch):
    t = kept(tmp_path, "e-Perm001", "P", seal=False)
    lstat = os.lstat

    def deny(path, *args, **kwargs):
        if path == t:
            raise PermissionError(13, "Permission denied", t)
        return lstat(path, *args, **kwargs)

    monkeypatch.setattr(os, "lstat", deny)
    res = {"cases": [{"name": "c", "arms": {"with": [run_evals(t)]}}]}
    assert evals_traces.keep_traces(res, tmp_path / "d", roots=(tmp_path,)) == (0, 0)
    assert (tmp_path / "e-Perm001" / "out" / "trace.jsonl").read_text() == "P"
    line = capsys.readouterr().err.strip()
    assert line.startswith(f"evals: could not keep the trace {t}: ")
    assert line.endswith(f"; its folder stays: {tmp_path / 'e-Perm001'}")


def test_malformed_entries_are_skipped(tmp_path, capsys):
    folder = Path(tempfile.mkdtemp(prefix="e-", dir=evals_traces.TEMP_ROOTS[0]))
    try:
        (folder / "out").mkdir()
        (folder / "out" / "trace.jsonl").write_text("T")
        cases = [
            None,
            {"name": "a", "arms": [1]},
            {"name": "b", "arms": {"with": 1}},
            {"name": "c", "arms": {"with": [None, {"passed": False, "tracePath": 1}, run_evals(str(folder / "out" / "trace.jsonl"))]}},
        ]
        j = tmp_path / "r.json"
        j.write_text(json.dumps({"cases": cases}))
        dest = tmp_path / "dest"
        assert evals_traces.main([str(j), str(dest)]) == 0
        assert (dest / "c-with-3.jsonl").read_text() == "T"
        assert not folder.exists()
        skipped = "evals: skipped the malformed result entry "
        assert capsys.readouterr().err.splitlines()[:-1] == [
            skipped + where
            for where in ("cases[0]", "cases[1].arms", "cases[2].arms.with", "cases[3].arms.with[0]", "cases[3].arms.with[1].tracePath")
        ]
        j.write_text('{"cases": 1}')
        assert evals_traces.main([str(j), str(dest)]) == 0
        assert capsys.readouterr().err.strip() == skipped + "cases"
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def test_folder_outside_roots_is_kept(tmp_path):
    t = kept(tmp_path / "elsewhere", "e-AbC123", "E", seal=False)
    res = {"cases": [{"name": "c", "arms": {"with": [run_evals(t)]}}]}
    assert evals_traces.keep_traces(res, tmp_path / "d", roots=(tmp_path / "t",)) == (0, 0)
    assert not (tmp_path / "d").exists()
    assert (tmp_path / "elsewhere" / "e-AbC123").exists()


def test_cli(tmp_path, capsys):
    folder = Path(tempfile.mkdtemp(prefix="e-", dir=evals_traces.TEMP_ROOTS[0]))
    (folder / "out").mkdir()
    (folder / "out" / "trace.jsonl").write_text("T")
    res = {"cases": [{"name": "c", "arms": {"with": [run_evals(str(folder / "out" / "trace.jsonl"))]}}]}
    j = tmp_path / "r.json"
    j.write_text(json.dumps(res))
    dest = tmp_path / "dest"
    assert evals_traces.main([str(j), str(dest)]) == 0
    assert capsys.readouterr().err.strip() == f"evals: kept 1 trace of failed with-plugin runs in {dest}"
    assert not folder.exists()
    missing = tmp_path / "missing.json"
    assert evals_traces.main([str(missing), str(dest)]) == 0
    assert capsys.readouterr().err.strip() == f"evals: no result JSON at {missing}; no traces kept"
    j.write_text("[]")
    assert evals_traces.main([str(j), str(dest)]) == 0
    assert capsys.readouterr().err == ""


# --- from test_harness_manifests_1038.py ----------------------------------------------------------------------

REMOVED = (
    ".codex-plugin", ".cursor-plugin", ".devin-plugin", ".kimi-plugin", ".hermes-plugin",
    ".opencode", ".agents/plugins/marketplace.json", "index.js",
    "docs/README.opencode.md", "docs/README.kimi.md",
)
GONE_SECTIONS = ("Codex App", "Codex CLI", "Cursor", "Devin CLI", "Kimi Code", "OpenCode", "Hermes Agent")


def _read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def test_removed_harness_files_are_gone():
    assert [rel for rel in REMOVED if (ROOT / rel).exists()] == []


def test_version_bump_lists_only_existing_files():
    files = json.loads(_read(".version-bump.json"))["files"]
    assert [f["path"] for f in files if not (ROOT / f["path"]).is_file()] == []
    assert [f["path"] for f in files] == [
        "package.json", ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json",
    ]


def test_package_json_has_no_main_and_keeps_pi():
    pkg = json.loads(_read("package.json"))
    assert "main" not in pkg
    assert pkg["type"] == "module"
    assert pkg["pi"] == {"extensions": ["./.pi/extensions/superlite.ts"], "skills": ["./skills"]}


def test_claude_code_and_pi_install_from_the_fork():
    readme = _read("README.md")
    assert readme.count("/plugin marketplace add maxboettinger/superlite") == 2
    assert readme.count("pi install git:github.com/maxboettinger/superlite") == 1
    assert "/plugin marketplace add iha2/superlite" not in readme
    assert "pi install git:github.com/iha2/superlite" not in readme
    assert readme.count("/plugin install superlite@superlite-dev") >= 3


def test_readme_drops_removed_harness_sections():
    readme = _read("README.md")
    headings = re.findall(r"^### (.+)$", readme, re.M)
    assert [h for h in headings if h in GONE_SECTIONS] == []
    for kept in ("Claude Code", "Pi"):
        assert kept in headings, kept
    for ref in (".agents/plugins", ".cursor-plugin", ".opencode", "README.kimi.md", "README.opencode.md"):
        assert ref not in readme, ref
    assert "The Pi install is in [Installation](#installation) below." in readme


def test_agents_md_names_no_removed_harness_file():
    text = _read("AGENTS.md")
    for ref in REMOVED + ("hooks-cursor.json",):
        assert ref not in text, ref
    assert "| Pi | `.pi/extensions/superlite.ts`, `package.json` |" in text


# --- from test_layer_manifest_checkout_430.py -----------------------------------------------------------------
# test_layers keeps the last green file manifest per checkout, so one worktree's stamp never reads stale from another's files (#430).

SCRIPTS_LAYER = Path(__file__).resolve().parents[2] / "scripts"
spec_layer = importlib.util.spec_from_file_location("test_layers_430", SCRIPTS_LAYER / "test_layers.py")
tl_layer = importlib.util.module_from_spec(spec_layer)
spec_layer.loader.exec_module(tl_layer)  # puts scripts/ on sys.path and imports layer_store
ls = tl_layer.layer_store

FILES_LAYER = ["hooks/x", "hooks/session-start", "skills/a/SKILL.md", "agents/a.md", "commands/a.md", "evals/c/prompt.md"]


def cli_layer(root, *args):
    """test_layers.py on ROOT with the default store (the git common dir's, shared by every worktree)."""
    env = {**os.environ, "SUPERLITE_TEST_LAYERS": ""}
    return subprocess.run([sys.executable, str(SCRIPTS_LAYER / "test_layers.py"), *args, "--root", str(root)],
                          capture_output=True, text=True, env=env)


def unit_line(root):
    return next((l for l in cli_layer(root, "check").stdout.splitlines() if l.startswith("unit ")), "")


@pytest.fixture
def s(tmp_path):
    return tmp_path / "store" / "test-layers.json"


@pytest.fixture
def dirs(tmp_path):
    out = []
    for name in ("a", "b"):
        (tmp_path / name).mkdir()
        out.append(str((tmp_path / name).resolve()))
    return out


@pytest.fixture
def repo_layer(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git_test(root, "init", "-q")
    git_test(root, "config", "user.email", "a@b.c")
    git_test(root, "config", "user.name", "t")
    for f in FILES_LAYER:
        p = root / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x\n")
    git_test(root, "add", "-A")
    git_test(root, "commit", "-qm", "init")
    return root


def test_manifest_kept_per_checkout(s, dirs):
    a, b = dirs
    ls.record_green(s, "unit", "h1", {"x.py": "1"}, checkout=a)
    ls.record_green(s, "unit", "h2", {"x.py": "2", "y.py": "1"}, checkout=b)
    assert ls.is_green(s, "unit", "h1") and ls.is_green(s, "unit", "h2")
    assert ls.changed_files(s, "unit", {"x.py": "1"}, checkout=a) == []
    assert ls.changed_files(s, "unit", {"x.py": "1"}, checkout=b) == ["x.py", "y.py"]
    assert ls.has_manifest(s, "unit", checkout=a) and ls.has_manifest(s, "unit", checkout=b)
    assert ls.has_manifest(s, "unit") is False
    assert ls.has_manifest(s, "unit", checkout=a + "-other") is False


def test_checkout_never_reads_the_shared_manifest(s, dirs):
    a, _ = dirs
    ls.record_green(s, "unit", "h1", {"x.py": "1"})
    assert ls.has_manifest(s, "unit") is True
    assert ls.has_manifest(s, "unit", checkout=a) is False
    assert ls.changed_files(s, "unit", {"x.py": "1"}, checkout=a) == ["x.py"]
    assert ls.changed_files(s, "unit", {"x.py": "1"}) == []


def test_record_drops_removed_checkouts_and_the_shared_manifest(s, dirs):
    a, b = dirs
    ls.record_green(s, "unit", "h0", {"x.py": "0"})
    ls.record_green(s, "unit", "h1", {"x.py": "1"}, checkout=a)
    shutil.rmtree(a)
    ls.record_green(s, "unit", "h2", {"x.py": "2"}, checkout=b)
    entry = json.loads(s.read_text())["layers"]["unit"]
    assert entry == {"green": ["h0", "h1", "h2"], "checkouts": {b: {"x.py": "2"}}}
    ls.record_green(s, "unit", "h3", {"x.py": "3"})
    entry = json.loads(s.read_text())["layers"]["unit"]
    assert entry["files"] == {"x.py": "3"} and entry["checkouts"] == {b: {"x.py": "2"}}


def test_malformed_checkouts_read_as_no_manifest(s, dirs):
    a, _ = dirs
    s.parent.mkdir(parents=True)
    for bad in ([a], {a: ["x.py"]}, {a: 3}):
        s.write_text(json.dumps({"version": 1, "layers": {"unit": {"green": ["h0"], "checkouts": bad}}}))
        assert ls.has_manifest(s, "unit", checkout=a) is False
        assert ls.changed_files(s, "unit", {"x.py": "1"}, checkout=a) == ["x.py"]
    ls.record_green(s, "unit", "h1", {"x.py": "1"}, checkout=a)
    assert ls.changed_files(s, "unit", {"x.py": "1"}, checkout=a) == []
    assert ls.is_green(s, "unit", "h0") and ls.is_green(s, "unit", "h1")


def test_write_stamp_keys_the_manifest_by_resolved_root(s, tmp_path):
    root = tmp_path / "r"
    (root / "sub").mkdir(parents=True)
    key = str(root.resolve())
    assert tl_layer.checkout_key(root / "sub" / "..") == key
    tl_layer.write_stamp(root / "sub" / "..", s, "unit", {"a.py": "1"})
    assert ls.changed_files(s, "unit", {"a.py": "1"}, checkout=key) == []
    assert tl_layer.stale_detail(s, "unit", {"a.py": "2", "b.py": "1"}, key) == "a.py, b.py"
    assert tl_layer.stale_detail(s, "unit", {"a.py": "2"}, str(tmp_path / "other")) == "no green stamp"


def test_worktree_detail_names_only_its_own_changes(repo_layer, tmp_path):
    wt = tmp_path / "wt"
    git_test(repo_layer, "worktree", "add", "-q", str(wt), "-b", "side")
    (wt / "hooks" / "lead1").write_text("1\n")
    assert cli_layer(wt, "run", "unit", "--command-override", "unit=true").returncode == 0
    (repo_layer / "hooks" / "main1").write_text("1\n")
    assert cli_layer(repo_layer, "run", "unit", "--command-override", "unit=true").returncode == 0
    (wt / "hooks" / "lead2").write_text("1\n")
    assert unit_line(wt) == "unit stale: hooks/lead2"
    assert unit_line(repo_layer) == ""
    (repo_layer / "hooks" / "x").write_text("2\n")
    assert unit_line(repo_layer) == "unit stale: hooks/x"
    fresh = tmp_path / "fresh"
    git_test(repo_layer, "worktree", "add", "-q", str(fresh), "-b", "fresh")
    assert unit_line(fresh) == "unit stale: no green stamp"
    store = json.loads((repo_layer / ".git" / "superlite" / "test-layers.json").read_text())
    assert sorted(store["layers"]["unit"]["checkouts"]) == sorted([str(repo_layer.resolve()), str(wt.resolve())])


# --- from test_layer_paths_892.py -----------------------------------------------------------------------------
# #892: pyproject.toml and uv.lock move the unit layer; AGENTS.md's unit row lists the MATRIX globs.

def test_pytest_config_and_lock_map_to_unit_892():
    assert tl.layers_for(["pyproject.toml"]) == ["unit"]
    assert tl.layers_for(["uv.lock"]) == ["unit"]
    assert tl.layers_for(["bench/pyproject.toml", "docs/uv.lock"]) == []


def test_agents_md_unit_row_lists_the_matrix_globs_892():
    text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    row = next(ln for ln in text.splitlines() if ln.startswith("| unit |"))
    assert re.findall(r"`([^`]+)`", row.split("|")[3]) == tl.MATRIX["unit"][0]
    assert tl.MATRIX["unit"][0][-2:] == ["pyproject.toml", "uv.lock"]


# --- from test_layer_stamp_record_626.py ----------------------------------------------------------------------
# #626: a stamp records its ruling, time and red cases; status shows it as stamped; a green run clears it.

def evals_line(root):
    return next(ln for ln in cli(root, "status").stdout.splitlines() if ln.startswith("evals "))


def record(root, layer="evals"):
    return real_store.stamp_of(store_file(root), layer, tl.layer_hash(layer, root))


def test_stamp_records_ruling_time_and_red_626(repo):
    r = cli(repo, "stamp", "evals", "--ruling", "judge flake", "--red", "brainstorm-coverage", "debug-flow")
    assert r.returncode == 0, r.stderr
    rec = record(repo)
    assert rec["ruling"] == "judge flake"
    assert rec["red"] == ["brainstorm-coverage", "debug-flow"]
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", rec["at"])
    assert r.stdout.strip() == "evals: stamped (red: brainstorm-coverage, debug-flow)"


def test_status_shows_stamped_not_green_626(repo):
    cli(repo, "stamp", "evals", "--ruling", "judge flake", "--red", "brainstorm-coverage")
    line = evals_line(repo)
    assert line.startswith("evals stamped " + tl.layer_hash("evals", repo)[:12] + " at ")
    assert line.endswith(", red: brainstorm-coverage, ruling: judge flake")
    assert "evals" not in cli(repo, "check").stdout


def test_green_run_clears_the_stamp_626(repo):
    cli(repo, "stamp", "evals", "--ruling", "r", "--red", "x")
    assert cli(repo, "run", "evals", "--command-override", "evals=true").returncode == 0
    assert evals_line(repo).startswith("evals green ")
    assert record(repo) is None


def test_evals_stamp_reads_red_cases_from_last_json_626(repo):
    out = repo / "evals" / "results"
    out.mkdir(parents=True)
    (out / "last.json").write_text(json.dumps({"suite": {"threshold": 1}, "cases": [
        {"name": "a", "aggregates": {"score": 0.5}}, {"name": "b", "aggregates": {"score": 1}},
        {"name": "c", "aggregates": {}}]}))
    assert cli(repo, "stamp", "evals", "--ruling", "r").returncode == 0
    assert record(repo)["red"] == ["a", "c"]


def test_red_cases_reads_nothing_from_a_missing_or_bad_file_626(tmp_path):
    assert tl.red_cases(tmp_path / "missing.json") == []
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert tl.red_cases(bad) == []
    bad.write_text(json.dumps({"cases": [{"name": "n", "aggregates": {"score": 0.9}}]}))
    assert tl.red_cases(bad) == ["n"]


def test_non_evals_stamp_has_no_red_cases_626(repo):
    assert cli(repo, "stamp", "tui", "--ruling", "no tmux").stdout.strip() == "tui: stamped (red: none)"
    rec = record(repo, "tui")
    assert rec["red"] == [] and rec["ruling"] == "no tmux"


def test_ruling_newlines_keep_status_one_line_626(repo):
    cli(repo, "stamp", "evals", "--ruling", "line one\nline two")
    assert evals_line(repo).endswith("ruling: line one line two")


def test_store_keeps_a_stamp_until_its_digest_runs_green_626(tmp_path):
    s = tmp_path / "store.json"
    rec = {"ruling": "r", "at": "2026-11-12T09:00:00Z", "red": ["x"]}
    real_store.record_green(s, "evals", "d1", {"a": "1"}, stamp=rec)
    real_store.record_green(s, "evals", "d2", {"a": "2"})
    assert real_store.stamp_of(s, "evals", "d1") == rec
    assert real_store.stamp_of(s, "evals", "d2") is None
    real_store.record_green(s, "evals", "d1", {"a": "1"})
    assert real_store.stamp_of(s, "evals", "d1") is None
    assert real_store.is_green(s, "evals", "d1")


def test_stamp_dropped_with_its_green_hash_626(tmp_path, monkeypatch):
    s = tmp_path / "store.json"
    monkeypatch.setattr(real_store, "KEEP", 2)
    real_store.record_green(s, "evals", "d1", {}, stamp={"ruling": "r", "at": "t", "red": []})
    real_store.record_green(s, "evals", "d2", {})
    real_store.record_green(s, "evals", "d3", {})
    assert not real_store.is_green(s, "evals", "d1")
    assert "d1" not in real_store.layer_entry(s, "evals").get("stamps", {})


def test_red_cases_survives_corrupt_types_626(tmp_path):
    f = tmp_path / "last.json"
    f.write_text(json.dumps({"suite": {"threshold": "high"}, "cases": [{"name": "a", "aggregates": {"score": 0.5}}, {"name": "b", "aggregates": {"score": 1.0}}]}))
    assert tl.red_cases(f) == ["a"]
    f.write_text(json.dumps({"suite": {"threshold": True}, "cases": [{"name": "a", "aggregates": {"score": 0.5}}]}))
    assert tl.red_cases(f) == ["a"]
    f.write_text("[]")
    assert tl.red_cases(f) == []
    f.write_text(json.dumps({"cases": [{"name": "s", "aggregates": {"score": "1"}}, {"name": "t", "aggregates": {"score": True}}, {"name": "u", "aggregates": []}]}))
    assert tl.red_cases(f) == ["s", "t", "u"]


# --- from test_layer_stamp_retry_881.py -----------------------------------------------------------------------
# #881: an evals stamp drops a case its newer evals.sh retry turned green; a stale, red, missing or bad retry keeps it red.

def result_layer(*cases, threshold=1):
    return json.dumps({"suite": {"threshold": threshold},
                       "cases": [{"name": n, "aggregates": {"score": s}} for n, s in cases]})


def results_dir(root: Path) -> Path:
    out = root / "evals" / "results"
    out.mkdir(parents=True, exist_ok=True)
    (out / "last.json").write_text(result_layer(("a", 0.5), ("b", 0.5), ("c", 1)))
    return out


def test_retry_green_case_is_not_red_881(tmp_path):
    out = results_dir(tmp_path)
    (out / "retry-a.json").write_text(result_layer(("a", 1)))
    assert tl.evals_red(out) == ["b"]


def test_retry_still_red_keeps_the_case_881(tmp_path):
    out = results_dir(tmp_path)
    (out / "retry-a.json").write_text(result_layer(("a", 0.5)))
    assert tl.evals_red(out) == ["a", "b"]


def test_retry_older_than_last_json_is_ignored_881(tmp_path):
    out = results_dir(tmp_path)
    retry = out / "retry-a.json"
    retry.write_text(result_layer(("a", 1)))
    t = (out / "last.json").stat().st_mtime - 60
    os.utime(retry, (t, t))
    assert tl.evals_red(out) == ["a", "b"]


def test_retry_naming_another_case_or_bad_json_keeps_red_881(tmp_path):
    out = results_dir(tmp_path)
    (out / "retry-a.json").write_text(result_layer(("z", 1)))
    (out / "retry-b.json").write_text("{not json")
    assert tl.evals_red(out) == ["a", "b"]


def test_unsafe_case_name_never_reads_a_retry_881(tmp_path):
    out = tmp_path / "evals" / "results"
    (out / "retry-..").mkdir(parents=True)
    (out / "last.json").write_text(result_layer(("../x", 0.5)))
    (out / "retry-.." / "x.json").write_text(result_layer(("../x", 1)))
    assert tl.evals_red(out) == ["../x"]


def test_missing_last_json_has_no_red_881(tmp_path):
    assert tl.evals_red(tmp_path / "evals" / "results") == []


def test_stamp_evals_records_only_what_the_retry_left_red_881(repo):
    out = results_dir(repo)
    (out / "retry-a.json").write_text(result_layer(("a", 1)))
    r = cli(repo, "stamp", "evals", "--ruling", "judge flake")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "evals: stamped (red: b)"
    rec = real_store.stamp_of(store_file(repo), "evals", tl.layer_hash("evals", repo))
    assert rec["red"] == ["b"]


def test_explicit_red_still_wins_881(repo):
    out = results_dir(repo)
    (out / "retry-a.json").write_text(result_layer(("a", 1)))
    assert cli(repo, "stamp", "evals", "--ruling", "r", "--red", "a").stdout.strip() == "evals: stamped (red: a)"


# --- from test_layer_stamp_untracked_396.py -------------------------------------------------------------------
# #396: the unit stamp hashes untracked files, so committing them (autocommit apply) keeps it green.

TOP = Path(__file__).resolve().parents[2]


def layers(repo, *args, state):
    env = {**ENV, "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run([sys.executable, str(repo / "scripts" / "test_layers.py"), *args, "--state", str(state)],
                          cwd=repo, capture_output=True, text=True, env=env, encoding="utf-8")


def layer_repo(tmp_path):
    repo = make_repo(tmp_path)
    (repo / "scripts").mkdir()
    for name in ("test_layers.py", "layer_store.py"):
        shutil.copy(TOP / "scripts" / name, repo / "scripts" / name)
    for rel in ("__init__.py", "core/__init__.py", "core/jsonfile.py"):  # layer_store imports superlite.core.jsonfile
        dst = repo / "src" / "superlite" / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(TOP / "src" / "superlite" / rel, dst)
    write(repo, ".gitignore", "__pycache__/\n*.pyc\n")
    write(repo, "skills/x/scripts/a.py", "a = 1\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "layers")
    return repo


def batch(repo, monkeypatch):
    write(repo, "skills/x/scripts/a.py", "a = 2\n")
    write(repo, "tests/scripts/test_new.py", "def test_new():\n    assert True\n")
    monkeypatch.chdir(repo)
    autocommit.checkpoint("T1", "new test", ["skills/x/scripts/a.py", "tests/scripts/test_new.py"], "plan.md")


def test_untracked_test_file_is_in_the_unit_stamp(tmp_path, monkeypatch):
    repo = layer_repo(tmp_path)
    state = tmp_path / "layers.json"
    batch(repo, monkeypatch)
    assert "tests/scripts/test_new.py" in git(repo, "ls-files", "--others", "--exclude-standard").splitlines()
    assert layers(repo, "stamp", "unit", "--ruling", "r", state=state).returncode == 0
    write(repo, "tests/scripts/test_new.py", "def test_new():\n    assert 1\n")
    r = layers(repo, "check", state=state)
    assert r.returncode == 2
    assert "unit stale: tests/scripts/test_new.py" in r.stdout


def test_unit_stamp_stays_green_across_autocommit_apply(tmp_path, monkeypatch):
    repo = layer_repo(tmp_path)
    state = tmp_path / "layers.json"
    batch(repo, monkeypatch)
    assert layers(repo, "stamp", "unit", "--ruling", "r", state=state).returncode == 0
    before = layers(repo, "status", state=state).stdout
    assert before.startswith("unit stamped ")
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "tests/scripts/test_new.py" in git(repo, "ls-files").splitlines()
    assert layers(repo, "status", state=state).stdout == before
    assert layers(repo, "check", state=state).returncode == 0


# --- from test_layer_store.py ---------------------------------------------------------------------------------
# layer_store: shared green-hash store, run lock, changed-file diff.

SCRIPT_LAYER = Path(__file__).resolve().parents[2] / "scripts" / "layer_store.py"


@pytest.fixture
def ls_layer():
    """The layer_store module under test, loaded from its file."""
    spec = importlib.util.spec_from_file_location("layer_store", SCRIPT_LAYER)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["layer_store"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_store_path_shared_by_worktree(ls_layer, tmp_path):
    main = tmp_path / "main"
    main.mkdir()
    git_test(main, "init", "-q")
    git_test(main, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "init")
    wt = tmp_path / "wt"
    git_test(main, "worktree", "add", "-q", str(wt))
    expected = main.resolve() / ".git" / "superlite" / "test-layers.json"
    from_main, from_wt = ls_layer.store_path(main), ls_layer.store_path(wt)
    assert from_main == expected
    assert from_wt == expected
    assert from_main.is_absolute() and from_wt.is_absolute()


def test_store_path_outside_git(ls_layer, tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    assert ls_layer.store_path(plain) == plain / ".superlite" / "test-layers.json"


def test_record_then_green(ls_layer, s):
    ls_layer.record_green(s, "unit", "h1", {"a.py": "1"})
    assert ls_layer.is_green(s, "unit", "h1") is True
    assert ls_layer.is_green(s, "unit", "h2") is False
    assert ls_layer.is_green(s, "tui", "h1") is False


def test_green_list_capped(ls_layer, s):
    for i in range(205):
        ls_layer.record_green(s, "unit", f"h{i}", {})
    assert not any(ls_layer.is_green(s, "unit", f"h{i}") for i in range(5))
    assert ls_layer.is_green(s, "unit", "h5")
    assert ls_layer.is_green(s, "unit", "h204")
    assert len(json.loads(s.read_text())["layers"]["unit"]["green"]) == 200


def test_record_is_idempotent(ls_layer, s):
    ls_layer.record_green(s, "unit", "h1", {"a.py": "1"})
    ls_layer.record_green(s, "unit", "h1", {"a.py": "1"})
    assert json.loads(s.read_text())["layers"]["unit"]["green"].count("h1") == 1


def test_changed_files(ls_layer, s):
    ls_layer.record_green(s, "unit", "h1", {"a.py": "1", "b.py": "2", "d.py": "5"})
    assert ls_layer.changed_files(s, "unit", {"a.py": "1", "b.py": "3", "c.py": "4"}) == ["b.py", "c.py", "d.py"]
    assert ls_layer.changed_files(s, "tui", {"x": "1"}) == ["x"]
    assert ls_layer.has_manifest(s, "unit") is True
    assert ls_layer.has_manifest(s, "tui") is False


def test_running_live_pid(ls_layer, s):
    ls_layer.start_run(s, "unit", "h1", os.getpid())
    assert ls_layer.running(s, "unit", "h1") is True
    assert ls_layer.running(s, "unit", "h2") is False
    ls_layer.end_run(s, "unit")
    assert ls_layer.running(s, "unit", "h1") is False


def test_running_dead_pid(ls_layer, s):
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    ls_layer.start_run(s, "unit", "h1", child.pid)
    assert ls_layer.running(s, "unit", "h1") is False


def test_corrupt_store(ls_layer, s):
    s.parent.mkdir(parents=True)
    s.write_text("not json")
    assert ls_layer.is_green(s, "unit", "h1") is False
    ls_layer.record_green(s, "unit", "h1", {"a.py": "1"})
    data = json.loads(s.read_text())
    assert data["version"] == 1
    assert ls_layer.is_green(s, "unit", "h1") is True


def test_no_temp_files_left(ls_layer, s):
    ls_layer.record_green(s, "unit", "h1", {"a.py": "1"})
    ls_layer.start_run(s, "unit", "h1", os.getpid())
    assert sorted(p.name for p in s.parent.iterdir()) == ["running.json", "test-layers.json", "test-layers.lock"]


def test_running_huge_pid_does_not_raise(ls_layer, s):
    ls_layer.start_run(s, "unit", "d", 2 ** 70)
    assert ls_layer.running(s, "unit", "d") is False
    assert ls_layer.pid_alive(2 ** 70) is False


def test_running_permission_error_counts_alive(ls_layer, s, monkeypatch):
    if os.name == "nt":
        pytest.skip("POSIX os.kill semantics")
    ls_layer.start_run(s, "unit", "h1", 999999)

    def deny(pid, sig):
        raise PermissionError

    monkeypatch.setattr(ls_layer.os, "kill", deny)
    assert ls_layer.running(s, "unit", "h1") is True


WRITER = """
import importlib.util, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("layer_store", sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
store, layer = Path(sys.argv[2]), sys.argv[3]
for i in range(40):
    m.record_green(store, layer, layer + str(i), {})
    m.start_run(store, layer, "d", i + 1)
"""


def test_concurrent_writers_keep_every_entry(ls_layer, s):
    procs = [subprocess.Popen([sys.executable, "-c", WRITER, str(SCRIPT_LAYER), str(s), layer]) for layer in ("a", "b", "c")]
    assert [p.wait() for p in procs] == [0, 0, 0]
    for layer in ("a", "b", "c"):
        assert ls_layer.is_green(s, layer, layer + "39")
        assert ls_layer.is_green(s, layer, layer + "0")
        assert layer in json.loads((s.parent / "running.json").read_text())


@pytest.fixture
def live():
    """Two live pids: this process and a sleeping child."""
    child = subprocess.Popen(["sleep", "60"])
    yield os.getpid(), child.pid
    child.kill()
    child.wait()


def dead_pid():
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    return child.pid


def lock_data(s):
    return json.loads((s.parent / "running.json").read_text())


def write_lock(s, data):
    s.parent.mkdir(parents=True, exist_ok=True)
    (s.parent / "running.json").write_text(json.dumps(data))


def test_second_run_keeps_first_record(ls_layer, s, live):
    a, b = live
    ls_layer.start_run(s, "unit", "h1", a)
    ls_layer.start_run(s, "unit", "h2", b)
    assert ls_layer.runs(s, "unit") == [{"pid": a, "digest": "h1"}, {"pid": b, "digest": "h2"}]
    assert lock_data(s) == {"unit": {str(a): {"pid": a, "digest": "h1"}, str(b): {"pid": b, "digest": "h2"}}}
    assert ls_layer.pending(s, "unit") == {"pid": b, "digest": "h2"}
    assert ls_layer.pending(s, "unit", "h1") == {"pid": a, "digest": "h1"}
    assert ls_layer.pending(s, "unit", "h3") == {}
    assert ls_layer.pending(s, "tui") == {}
    assert ls_layer.running(s, "unit", "h1") is True
    assert ls_layer.running(s, "unit", "h2") is True


def test_end_run_removes_only_its_own_record(ls_layer, s, live):
    a, b = live
    ls_layer.start_run(s, "unit", "h1", a)
    ls_layer.start_run(s, "unit", "h2", b)
    ls_layer.end_run(s, "unit", b)
    assert ls_layer.running(s, "unit", "h1") is True
    assert ls_layer.runs(s, "unit") == [{"pid": a, "digest": "h1"}]
    ls_layer.end_run(s, "unit", a)
    assert lock_data(s) == {}


def test_end_run_default_pid_is_this_process(ls_layer, s):
    ls_layer.start_run(s, "unit", "h", os.getpid())
    ls_layer.end_run(s, "unit")
    assert lock_data(s) == {}


def test_start_run_drops_dead_records_without_wait(ls_layer, s, tmp_path):
    gone, waiting, stale, new = dead_pid(), dead_pid(), dead_pid(), dead_pid()
    summary = tmp_path / "summary.json"
    summary.write_text("{}")
    write_lock(s, {"unit": {str(gone): {"pid": gone, "digest": "a"},
                            str(waiting): {"pid": waiting, "digest": "b", "wait": f"w {summary}"},
                            str(stale): {"pid": stale, "digest": "e", "wait": f"w {tmp_path / 'none.json'}"},
                            "0": {"pid": True, "digest": "c"}}})
    ls_layer.start_run(s, "unit", "d", new)
    assert ls_layer.runs(s, "unit") == [{"pid": waiting, "digest": "b", "wait": f"w {summary}"}, {"pid": new, "digest": "d"}]


def test_start_run_survives_unreadable_summary(ls_layer, s, tmp_path, monkeypatch):
    stuck, new = dead_pid(), dead_pid()
    summary = tmp_path / "locked" / "summary.json"
    rec = {"pid": stuck, "digest": "b", "wait": f"w {summary}"}
    write_lock(s, {"unit": {str(stuck): rec}})
    real = Path.exists

    def exists(self):
        if self == summary:
            raise PermissionError(13, "denied")
        return real(self)

    monkeypatch.setattr(Path, "exists", exists)
    ls_layer.start_run(s, "unit", "d", new)
    assert ls_layer.runs(s, "unit") == [rec, {"pid": new, "digest": "d"}]
    assert not ls_layer.resumable(rec)


def test_legacy_flat_record_reads_as_one_run(ls_layer, s, live):
    a, b = live
    write_lock(s, {"unit": {"pid": a, "digest": "d"}})
    assert ls_layer.runs(s, "unit") == [{"pid": a, "digest": "d"}]
    assert ls_layer.running(s, "unit", "d") is True
    ls_layer.start_run(s, "unit", "e", b)
    assert lock_data(s) == {"unit": {str(a): {"pid": a, "digest": "d"}, str(b): {"pid": b, "digest": "e"}}}


def test_running_json_keeps_insertion_order(ls_layer, s, monkeypatch):
    monkeypatch.setattr(ls_layer, "pid_alive", lambda pid: True)
    ls_layer.start_run(s, "unit", "h", 30)
    ls_layer.start_run(s, "unit", "h", 4)
    assert [r["pid"] for r in ls_layer.runs(s, "unit")] == [30, 4]


def test_store_and_lock_go_through_jsonfile(ls_layer, s, monkeypatch):
    calls = []
    real_read, real_write, real_locked = ls_layer.jsonfile.read_object, ls_layer.jsonfile.write_atomic, ls_layer.jsonfile.locked

    def read_object(path, **kw):
        calls.append(("read", Path(path), kw))
        return real_read(path, **kw)

    def write_atomic(path, data, **kw):
        calls.append(("write", Path(path), kw))
        real_write(path, data, **kw)

    def locked(path, **kw):
        calls.append(("locked", Path(path), kw))
        return real_locked(path, **kw)

    monkeypatch.setattr(ls_layer.jsonfile, "read_object", read_object)
    monkeypatch.setattr(ls_layer.jsonfile, "write_atomic", write_atomic)
    monkeypatch.setattr(ls_layer.jsonfile, "locked", locked)
    ls_layer.start_run(s, "unit", "h", os.getpid())
    running = s.parent / "running.json"
    assert calls == [("locked", s.parent / "test-layers.lock", {"best_effort": True}),
                     ("read", running, {}), ("write", running, {"mode": 0o600})]


def test_lock_unavailable_still_records(ls_layer, s):
    (s.parent / "test-layers.lock").mkdir(parents=True)
    ls_layer.start_run(s, "unit", "h", os.getpid())
    assert lock_data(s) == {"unit": {str(os.getpid()): {"pid": os.getpid(), "digest": "h"}}}


# --- from test_manifests_fork_890.py --------------------------------------------------------------------------

FORK = "https://github.com/maxboettinger/superlite"


def _load(rel):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def test_package_json_urls_name_the_fork():
    pkg = _load("package.json")
    assert pkg["homepage"] == FORK
    assert pkg["repository"] == {"type": "git", "url": f"git+{FORK}.git"}


def test_authors_stay_upstream():
    assert _load("package.json")["author"] == "CWogu"
    assert _load(".claude-plugin/plugin.json")["author"] == {"name": "CWogu"}


def test_claude_manifests_name_no_upstream_repo():
    for rel in ("package.json", ".claude-plugin/plugin.json"):
        assert "iha2/superlite" not in (ROOT / rel).read_text(encoding="utf-8"), rel


# --- from test_min_python_compile_1354.py ---------------------------------------------------------------------
# #1354: every script under skills/, scripts/ and tools/ compiles on the minimum Python that pyproject.toml's requires-python declares.
#
# A newer interpreter accepts syntax an older one rejects (a backslash inside an f-string expression is valid only from 3.12), and
# ast.parse's feature_version does not catch it, so the files are compiled by that minimum interpreter itself.
# Needs on the machine: `uv` on PATH, and the minimum Python installed or network for uv to fetch it once; without them the test skips and names why.

ROOTS = ("skills", "scripts", "tools")
COMPILE = """import json, pathlib, sys
bad = []
for root in sys.argv[1:]:
    for p in sorted(pathlib.Path(root).rglob("*.py")):
        try:
            compile(p.read_bytes(), str(p), "exec", dont_inherit=True)
        except SyntaxError as e:
            bad.append(f"{p}:{e.lineno}: {e.msg}")
print(json.dumps({"version": list(sys.version_info[:2]), "files": sum(1 for r in sys.argv[1:] for _ in pathlib.Path(r).rglob("*.py")), "bad": bad}))
"""


def minimum():
    m = re.search(r'^requires-python\s*=\s*">=\s*(\d+)\.(\d+)', (ROOT / "pyproject.toml").read_text(), re.M)
    assert m, "pyproject.toml declares no requires-python = \">=X.Y\""
    return int(m.group(1)), int(m.group(2))


def test_every_script_compiles_on_the_minimum_python():
    if shutil.which("uv") is None:
        pytest.skip("uv is not on PATH; it runs the minimum Python")
    want = minimum()
    env = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "UV_PYTHON")}
    cmd = ["uv", "run", "--no-project", "--python", "%d.%d" % want, "python", "-I", "-c", COMPILE, *ROOTS]
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
    if proc.returncode and "Traceback" not in proc.stderr:
        pytest.skip(f"uv could not run Python {want[0]}.{want[1]} (install it, or give uv network to fetch it): {proc.stderr.strip()[-300:]}")
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout.strip().splitlines()[-1])
    assert tuple(got["version"]) == want and got["files"] > 0
    assert got["bad"] == [], f"these files do not compile on Python {want[0]}.{want[1]}: {got['bad']}"


# --- from test_models_json_1600.py ----------------------------------------------------------------------------
# config/models.json: the measured output speeds (#1600).

def test_output_tps_measured():
    models = predict.load_models()
    assert {k: m["output_tps"] for k, m in models["models"].items()} == {
        "opus": 117, "sonnet": 148, "fable": 117, "mythos": 117, "haiku": 194}
    assert models["output_tps_measured"] == "2026-12-08"


# --- from test_pi_extension_941.py ----------------------------------------------------------------------------

def test_pi_extension_node_suite():
    node = shutil.which("node")
    if not node:
        pytest.skip("node missing")
    out = subprocess.run([node, "--version"], capture_output=True, text=True).stdout
    m = re.match(r"v(\d+)", out.strip())
    if not m or int(m.group(1)) < 24:
        pytest.skip("node < 24")
    r = subprocess.run(
        [node, "--test", "tests/pi/test_pi_extension.mjs"],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert r.returncode == 0, r.stdout + r.stderr


# --- from test_pyproject_dev_group_848.py ---------------------------------------------------------------------
# #848: the unit suite's dependencies and pytest settings live in the tracked pyproject.toml and uv.lock.

tomllib = pytest.importorskip("tomllib")  # Python 3.11+

REPO = Path(__file__).resolve().parents[2]
SCRIPTS_PYPROJECT = REPO / "skills" / "subagent-driven-development" / "scripts"


def _toml(name: str) -> dict:
    return tomllib.loads((REPO / name).read_text(encoding="utf-8"))


def _names(reqs) -> set:
    return {re.split(r"[<>=!~\[; ]", r, maxsplit=1)[0].lower() for r in reqs if isinstance(r, str)}


def test_dev_group_holds_pytest_and_xdist():
    assert {"pytest", "pytest-xdist"} <= _names(_toml("pyproject.toml")["dependency-groups"]["dev"])


def test_project_table_is_virtual_with_a_fixed_version():
    data = _toml("pyproject.toml")
    project = data["project"]
    assert project["name"] == "superlite"
    assert project["requires-python"] == ">=3.10"
    assert project["version"] == "0.0.0"
    assert "dynamic" not in project
    assert "build-system" not in data


def test_pytest_settings_keep_tests_and_register_markers():
    ini = _toml("pyproject.toml")["tool"]["pytest"]["ini_options"]
    assert ini["testpaths"] == ["tests"]
    assert "addopts" not in ini
    assert {"slow", "live"} <= {m.split(":", 1)[0].strip() for m in ini["markers"]}


def test_lock_matches_pyproject():
    lock = _toml("uv.lock")
    assert lock["requires-python"] == ">=3.10"
    pkgs = {p["name"]: p for p in lock["package"]}
    assert {"pytest", "pytest-xdist"} <= set(pkgs)
    root = pkgs["superlite"]
    assert root["source"] == {"virtual": "."}
    assert root["version"] == "0.0.0"
    assert {"pytest", "pytest-xdist"} <= {d["name"] for d in root["dev-dependencies"]["dev"]}


def _exact_pin(name: str) -> str:
    """The version the dev group pins `name` to. The pin must be an exact `==`, so a new release reaches the repo only
    through a Renovate PR (#1359); which version it is stays Renovate's business, so no test names one (#1500)."""
    pins = [d for d in _toml("pyproject.toml")["dependency-groups"]["dev"] if re.match(rf"{name}\s*[=<>~!]", d)]
    assert len(pins) == 1, f"dev group entries for {name}: {pins}"
    m = re.fullmatch(rf"{name}==(\d+(?:\.\d+)*)", pins[0])
    assert m, f"{pins[0]}: the dev group pins {name} with an exact =="
    return m.group(1)


def _assert_locked_at_pin(name: str) -> None:
    pkgs = {p["name"]: p for p in _toml("uv.lock")["package"]}
    assert pkgs[name]["version"] == _exact_pin(name)
    assert name in {d["name"] for d in pkgs["superlite"]["dev-dependencies"]["dev"]}


def test_dev_group_pins_ty_1356():
    _assert_locked_at_pin("ty")


def test_dev_group_pins_ruff_1360():
    _assert_locked_at_pin("ruff")


@pytest.mark.parametrize("entries", [["ty>=1.0.0"], ["ty"], ["ty==1.0.0", "ty==1.1.0"]])
def test_exact_pin_refuses_a_loose_missing_or_double_pin(monkeypatch: pytest.MonkeyPatch, entries: list[str]) -> None:
    monkeypatch.setattr(sys.modules[__name__], "_toml", lambda _name: {"dependency-groups": {"dev": ["typer>=0.1", *entries]}})
    with pytest.raises(AssertionError):
        _exact_pin("ty")


def test_ty_config_1356():
    data = _toml("pyproject.toml")
    ty = data["tool"]["ty"]
    assert ty["environment"]["python-version"] == data["project"]["requires-python"].removeprefix(">=")
    assert ty["environment"]["python-platform"] == "all"
    assert ty["src"]["include"] == ["skills", "scripts", "tests", "bench", "tools", "src", "hooks/_entry.py"]
    assert ty["rules"] == {"dynamic-function-decorator-return": "error", "missing-type-argument": "error", "possibly-unresolved-reference": "warn", "unsound-return": "error"}  # the strict-like set (#1360)
    assert ty["analysis"]["return-type-inference"] == "always"
    (override,) = ty["overrides"]
    assert override["include"] == ["tests/**"]
    assert set(override["rules"].values()) == {"ignore"}
    assert {"missing-type-argument", "unsound-return"} <= set(override["rules"])
    kept = {"invalid-syntax", "missing-argument", "unknown-argument", "too-many-positional-arguments", "not-callable", "invalid-raise", "import-not-found", "unresolved-import", "unresolved-reference", "possibly-unresolved-reference", "not-iterable", "index-out-of-bounds"}
    assert not kept & set(override["rules"])


def test_ruff_config_1360():
    ruff = _toml("pyproject.toml")["tool"]["ruff"]
    assert ruff["lint"]["select"] == ["ANN", "PYI"]
    assert "ANN" in ruff["lint"]["per-file-ignores"]["tests/**"]
    assert ruff["include"][0] == "skills/**/*.py"
    assert "bench/tasks" in ruff["extend-exclude"]
    assert "format" not in ruff  # no format gate (#1360)


def test_full_run_passes_no_path():
    assert testcmd.python_full_args(REPO) == []


def test_testing_doc_names_the_fresh_clone_command():
    text = (REPO / "docs" / "testing.md").read_text(encoding="utf-8")
    assert "## Fresh clone" in text
    assert "uv run --group dev pytest tests/scripts -q -x --co" in text
    assert "uv.lock" in text
    assert text.index("## Fresh clone") < text.index("## Stamps")


# --- from test_renovate_1359.py -------------------------------------------------------------------------------
# #1359: renovate.json lets Renovate move the dev-group pins (ty, ruff, pytest) and nothing else.

def test_renovate_json_targets_the_dev_group_1359():
    cfg = json.loads((ROOT / "renovate.json").read_text(encoding="utf-8"))
    assert cfg["extends"] == ["config:recommended"]
    assert cfg["enabledManagers"] == ["pep621", "github-actions"]
    (off, dev, age) = cfg["packageRules"]
    assert age["matchManagers"] == ["github-actions"] and age["minimumReleaseAge"] == "7 days"
    assert off["enabled"] is False and off["matchManagers"] == ["pep621"]
    assert dev["matchManagers"] == ["pep621"] and dev["matchDepTypes"] == ["dependency-groups"] and dev["enabled"] is True
    assert dev["rangeStrategy"] == "update-lockfile"
    assert "automerge" not in json.dumps(cfg)


# --- from test_ruff_check_1360.py -----------------------------------------------------------------------------
# #1360: `uv run ruff check` passes (the canonical ANN and PYI families). ruff, pinned in the uv dev group, checks skills/, scripts/, tests/
# and bench/ with the [tool.ruff] config in pyproject.toml; this test makes the unit layer run it. It runs the ruff of the Python environment
# the suite runs in (`uv run --group dev` installs it there): no nested uv, no network. Without that binary it skips and names why;
# test_pyproject_dev_group_848 pins ruff==0.17.6, so a lost pin fails there.

def ruff_binary():
    p = Path(sysconfig.get_path("scripts")) / ("ruff.exe" if sys.platform == "win32" else "ruff")
    return p if p.is_file() else None


def test_ruff_check_passes_1360():
    ruff = ruff_binary()
    if ruff is None:
        pytest.skip("ruff is not installed in this Python environment; run the suite through `uv run --group dev` (#1360)")
    proc = subprocess.run([str(ruff), "check", "--no-cache", "--output-format", "concise"], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, f"uv run ruff check failed (exit {proc.returncode}):\n{proc.stdout[-8000:]}\n{proc.stderr[-2000:]}"


def test_ruff_flags_an_unannotated_function_1360(tmp_path):
    ruff = ruff_binary()
    if ruff is None:
        pytest.skip("ruff is not installed in this Python environment; run the suite through `uv run --group dev` (#1360)")
    bad = tmp_path / "bad.py"
    bad.write_text("def f(x):\n    return x\n", encoding="utf-8")
    proc = subprocess.run([str(ruff), "check", "--no-cache", "--config", str(ROOT / "pyproject.toml"), "--output-format", "concise", str(bad)], cwd=tmp_path, capture_output=True, text=True, timeout=300)
    assert proc.returncode == 1 and "ANN001" in proc.stdout, proc.stdout + proc.stderr


# --- from test_test_layers_rebase_1577.py ---------------------------------------------------------------------
# #1577: a file whose content equals the default branch's does not stale a layer.

BASE_TEST = {"scripts/x.py": "x\n", "scripts/own.py": "o\n"}
OVERRIDE = {"unit": "unit=true", "headless": "headless=true", "tui": "tui=true", "evals": "evals=true"}


@pytest.fixture
def no_fleet(monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)


def put(root, files):
    for path, data in files.items():
        p = Path(root) / path
        if data is None:
            p.unlink()
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data if isinstance(data, bytes) else data.encode())


def commit(root, files, msg):
    put(root, files)
    git_test(root, "add", "-A")
    git_test(root, "commit", "-qm", msg)


def head(root):
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True).stdout.strip()


def set_origin(root, commit_sha, name="main", symbolic=True):
    git_test(root, "update-ref", f"refs/remotes/origin/{name}", commit_sha)
    if symbolic:
        git_test(root, "symbolic-ref", "refs/remotes/origin/HEAD", f"refs/remotes/origin/{name}")


def move_main(root, base, files):
    """Commit the main-side change in a scratch worktree off base and point origin/main at it."""
    wt = Path(root).parent / "scratch-wt"
    git_test(root, "worktree", "add", "-q", "-b", "scratch", str(wt), base)
    commit(wt, files, "main")
    sha = head(wt)
    git_test(root, "worktree", "remove", "--force", str(wt))
    git_test(root, "branch", "-D", "scratch")
    set_origin(root, sha)


def green(root, *layers):
    stamp_all(root)
    for layer in layers or ("unit",):
        assert cli(root, "run", layer, "--command-override", OVERRIDE[layer]).returncode == 0


def scene(root, main_files, base_files=None, rebase=True, layers=None):
    """base commit, one own commit, green runs, main moves, one real rebase."""
    commit(root, {**BASE_TEST, **(base_files or {})}, "base")
    base = head(root)
    commit(root, {"scripts/own.py": "own\n"}, "own")
    green(root, *(layers or ("unit",)))
    move_main(root, base, main_files)
    if rebase:
        git_test(root, "rebase", "-q", "origin/main")
    return base


def line(root, layer):
    return next(ln for ln in cli(root, "status").stdout.splitlines() if ln.startswith(layer + " "))


@pytest.mark.usefixtures("no_fleet")
def test_default_ref_prefers_origin_head(repo, tmp_path):
    sha = head(repo)
    set_origin(repo, sha)
    assert tl.default_ref(repo) == "origin/main"
    git_test(repo, "symbolic-ref", "--delete", "refs/remotes/origin/HEAD")
    assert tl.default_ref(repo) == "origin/main"
    git_test(repo, "update-ref", "-d", "refs/remotes/origin/main")
    set_origin(repo, sha, "master", symbolic=False)
    assert tl.default_ref(repo) == "origin/master"
    git_test(repo, "update-ref", "-d", "refs/remotes/origin/master")
    assert tl.default_ref(repo) is None
    plain = tmp_path / "plain"
    plain.mkdir()
    assert tl.default_ref(plain) is None


@pytest.mark.usefixtures("no_fleet")
def test_dangling_origin_head(repo):
    commit(repo, BASE_TEST, "base")
    green(repo)
    git_test(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/gone")
    assert tl.default_ref(repo) is None
    put(repo, {"scripts/x.py": "changed\n"})
    assert stale_names(repo) == ["unit"]


@pytest.mark.usefixtures("no_fleet")
def test_rebase_onto_newer_main_stays_green(repo):
    scene(repo, {"scripts/x.py": "main\n", "tests/scripts/test_new.py": "def test_a(): pass\n"})
    r = cli(repo, "check")
    assert (r.returncode, r.stdout) == (0, "")
    ln = line(repo, "unit")
    assert ln.startswith("unit green ") and ln.endswith("(2 files as on origin/main)")


@pytest.mark.usefixtures("no_fleet")
def test_branch_edit_after_rebase_is_named_alone(repo):
    scene(repo, {"scripts/x.py": "main\n", "tests/scripts/test_new.py": "def test_a(): pass\n"})
    put(repo, {"scripts/own.py": "edited\n"})
    r = cli(repo, "check")
    assert r.returncode == 2
    assert r.stdout.splitlines() == ["unit stale: scripts/own.py"]


@pytest.mark.usefixtures("no_fleet")
def test_hook_sees_sixth_rest_file(repo, tmp_path):
    scene(repo, {"scripts/x.py": "main\n"}, base_files={f"scripts/r{i}.py": "r\n" for i in range(1, 7)})
    names = [f"scripts/r{i}.py" for i in range(1, 7)]
    put(repo, {n: "edit\n" for n in names})
    old = time.time() - 7200
    for n in names[:5]:
        os.utime(repo / n, (old, old))
    transcript = tmp_path / "t.jsonl"
    start = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    transcript.write_text(json.dumps({"timestamp": start}) + "\n")
    r = cli(repo, "check", "--hook", stdin=json.dumps({"transcript_path": str(transcript)}))
    assert json.loads(r.stdout)["decision"] == "block" and "unit" in json.loads(r.stdout)["reason"]
    assert sorted(tl.stale_changes(repo, store_file(repo))["unit"]) == sorted(names)


@pytest.mark.usefixtures("no_fleet")
def test_main_deleted_file_is_equal(repo):
    scene(repo, {"scripts/x.py": None})
    assert cli(repo, "check").returncode == 0
    assert line(repo, "unit").endswith("(1 files as on origin/main)")


@pytest.mark.usefixtures("no_fleet")
def test_branch_reverts_to_main_content(repo):
    scene(repo, {"scripts/x.py": "main\n"}, rebase=False)
    main_bytes = subprocess.run(["git", "show", "origin/main:scripts/x.py"], cwd=repo, capture_output=True, check=True).stdout
    put(repo, {"scripts/x.py": main_bytes})
    assert stale_names(repo) == []


@pytest.mark.usefixtures("no_fleet")
def test_file_differs_from_main_stays_stale(repo):
    commit(repo, BASE_TEST, "base")
    set_origin(repo, head(repo))
    green(repo)
    put(repo, {"scripts/x.py": "edited\n"})
    r = cli(repo, "check")
    assert r.returncode == 2 and r.stdout.splitlines() == ["unit stale: scripts/x.py"]


@pytest.mark.usefixtures("no_fleet")
def test_newline_path_deleted_on_branch_stays_stale(repo):
    commit(repo, {**BASE_TEST, "scripts/n\nl.py": "n\n"}, "base")
    set_origin(repo, head(repo))
    green(repo)
    put(repo, {"scripts/n\nl.py": None})
    r = cli(repo, "check")
    assert r.returncode == 2 and r.stdout.startswith("unit stale: ")


@pytest.mark.usefixtures("no_fleet")
def test_manifest_version_bump_after_rebase_green(repo):
    plugin = '{"name":"p","version":"%s"}\n'
    scene(repo, {".claude-plugin/plugin.json": plugin % "1.0.1", "hooks/h": "main\n"},
          base_files={".claude-plugin/plugin.json": plugin % "1.0.0"}, layers=("unit", "headless"))
    put(repo, {".claude-plugin/plugin.json": plugin % "1.0.2"})
    assert "headless" not in stale_names(repo)


@pytest.mark.usefixtures("no_fleet")
def test_tui_keyword_file_equal_to_main(repo):
    scene(repo, {"skills/k.md": "intro\nagent_summary one\nagent_summary 2\n"},
          base_files={"skills/k.md": "intro\nagent_summary one\nagent_summary two\n"}, layers=("unit", "tui"))
    assert "tui" not in stale_names(repo)


@pytest.mark.usefixtures("no_fleet")
def test_tui_last_keyword_removed_on_main(repo):
    scene(repo, {"skills/k.md": "intro\n"}, base_files={"skills/k.md": "intro\nagent_summary one\n"}, layers=("unit", "tui"))
    assert "tui" not in stale_names(repo)


@pytest.mark.usefixtures("no_fleet")
def test_tui_last_keyword_removed_on_branch_only(repo):
    commit(repo, {**BASE_TEST, "skills/k.md": "intro\nagent_summary one\n"}, "base")
    set_origin(repo, head(repo))
    green(repo, "unit", "tui")
    put(repo, {"skills/k.md": "intro\n"})
    assert "tui" in stale_names(repo)


@pytest.mark.usefixtures("no_fleet")
def test_stamped_baseline_stays_stamped(repo):
    commit(repo, {**BASE_TEST, "evals/c/case.yaml": "a\n"}, "base")
    base = head(repo)
    for layer in ("unit", "headless", "tui"):
        assert cli(repo, "stamp", layer, "--ruling", "r").returncode == 0
    assert cli(repo, "stamp", "evals", "--ruling", "r", "--red", "case-a").returncode == 0
    commit(repo, {"scripts/own.py": "own\n"}, "own")
    move_main(repo, base, {"evals/c/case.yaml": "b\n"})
    git_test(repo, "rebase", "-q", "origin/main")
    ln = line(repo, "evals")
    assert ln.startswith("evals stamped ") and "red: case-a" in ln and "(1 files as on origin/main)" in ln
    assert "evals" not in stale_names(repo)


@pytest.mark.usefixtures("no_fleet")
def test_no_origin_keeps_old_rule(repo):
    commit(repo, BASE_TEST, "base")
    green(repo)
    put(repo, {"scripts/x.py": "edited\n"})
    r = cli(repo, "check")
    assert r.returncode == 2 and r.stdout.splitlines() == ["unit stale: scripts/x.py"]


@pytest.mark.usefixtures("no_fleet")
def test_untracked_equal_to_main(repo):
    commit(repo, BASE_TEST, "base")
    base = head(repo)
    put(repo, {"scripts/u.py": "u\n"})
    green(repo)
    move_main(repo, base, {"scripts/u.py": "u\n"})
    assert stale_names(repo) == []


@pytest.mark.usefixtures("no_fleet")
def test_path_with_space_and_unicode(repo):
    scene(repo, {"scripts/a b.py": "main\n", "scripts/ü.py": "main\n"},
          base_files={"scripts/a b.py": "a\n", "scripts/ü.py": "u\n"})
    assert cli(repo, "check").returncode == 0
    assert line(repo, "unit").endswith("(2 files as on origin/main)")


@pytest.mark.usefixtures("no_fleet")
def test_hook_silent_after_rebase(repo):
    scene(repo, {"scripts/x.py": "main\n"})
    r = cli(repo, "check", "--hook", stdin=json.dumps({"transcript_path": ""}))
    assert (r.returncode, r.stdout) == (0, "")


@pytest.mark.usefixtures("no_fleet")
def test_store_unchanged_by_check(repo):
    scene(repo, {"scripts/x.py": "main\n"})
    before = store_file(repo).read_bytes()
    cli(repo, "check")
    cli(repo, "status")
    assert store_file(repo).read_bytes() == before


@pytest.mark.usefixtures("no_fleet")
def test_wait_detail_stays_on_one_line():
    assert tl.still_running("tests: no result yet after 540 s (pid 4242 still\nrunning); run again: x") is None


@pytest.mark.usefixtures("no_fleet")
def test_docs_name_the_rules():
    text = (SCRIPT.parents[1] / "docs" / "testing.md").read_text(encoding="utf-8")
    for phrase in ("origin/HEAD", "as on", "20000", "past its predicted"):
        assert phrase in text, phrase


# --- from test_test_layers_resume_630.py ----------------------------------------------------------------------
# #630: `test_layers.py run unit` waits on its own pending background run and stamps it from the digests taken before it.

def no_result(pid, rerun):
    return f"printf 'tests: no result yet after 540 s (pid {pid} still running); run again: {rerun}\\n' >&2; exit 2"


def waiter_test(tmp_path, body):
    script, log = tmp_path / "wait.sh", tmp_path / "wait-args.txt"
    script.write_text(f'echo "$@" >> {log}\n{body}\n')
    return script, log


def start_pending(repo, tmp_path, script):
    sleeper = subprocess.Popen(["sleep", "120"])
    summary = tmp_path / "s.json"
    r = cli(repo, "run", "unit", "--command-override", "unit=" + no_result(sleeper.pid, f"sh {script} {summary}"))
    assert r.returncode == 4 and "unit: running" in r.stdout, r.stdout + r.stderr
    assert "python3 scripts/test_layers.py run unit` again" in r.stdout
    return sleeper, summary


def stop(p):
    p.kill()
    p.wait()


def test_pending_record_round_trip(tmp_path):
    s = tmp_path / "test-layers.json"
    layer_store.start_run(s, "unit", "ab12", 4242, wait="sl run_tests --wait /r/s.json")
    assert layer_store.pending(s, "unit") == {"pid": 4242, "digest": "ab12", "wait": "sl run_tests --wait /r/s.json"}
    assert layer_store.pending(s, "headless") == {}
    layer_store.start_run(s, "tui", "cd34", 7)
    assert layer_store.pending(s, "tui") == {"pid": 7, "digest": "cd34"}


def test_second_run_waits_on_pending_run_and_stamps(repo, tmp_path):
    script, log = waiter_test(tmp_path, "exit 0")
    sleeper, summary = start_pending(repo, tmp_path, script)
    try:
        r = cli(repo, "run", "unit", "--command-override", "unit=exit 1")
        assert r.returncode == 0 and "unit: green" in r.stdout, r.stdout + r.stderr
        assert log.read_text().split() == [str(summary), "--timeout", "540"]
        assert "unit" not in stale_names(repo)
    finally:
        stop(sleeper)


def test_changed_file_starts_a_new_run(repo, tmp_path):
    script, log = waiter_test(tmp_path, "exit 0")
    sleeper, _ = start_pending(repo, tmp_path, script)
    try:
        (repo / "hooks" / "x").write_text("changed\n")
        r = cli(repo, "run", "unit", "--command-override", "unit=exit 1")
        assert r.returncode == 1 and "unit: red" in r.stdout
        assert not log.exists()
    finally:
        stop(sleeper)


def test_red_pending_run_clears_the_record(repo, tmp_path):
    script, log = waiter_test(tmp_path, "echo boom >&2; exit 1")
    sleeper, _ = start_pending(repo, tmp_path, script)
    try:
        r = cli(repo, "run", "unit", "--command-override", "unit=exit 1")
        assert r.returncode == 1 and "unit: red" in r.stdout
        r = cli(repo, "run", "unit", "--command-override", "unit=exit 0")
        assert r.returncode == 0 and len(log.read_text().splitlines()) == 1
    finally:
        stop(sleeper)


def test_still_running_keeps_the_record(repo, tmp_path):
    sleeper = subprocess.Popen(["sleep", "120"])
    try:
        script, log = tmp_path / "wait.sh", tmp_path / "wait-args.txt"
        script.write_text(f'echo "$@" >> {log}\n' + no_result(sleeper.pid, f"sh {script} {tmp_path / 's.json'}") + "\n")
        r = cli(repo, "run", "unit", "--command-override", "unit=" + no_result(sleeper.pid, f"sh {script} {tmp_path / 's.json'}"))
        assert r.returncode == 4
        r = cli(repo, "run", "unit", "--command-override", "unit=exit 1")
        assert r.returncode == 4 and "unit: running" in r.stdout and len(log.read_text().splitlines()) == 1
        assert "unit running run in progress" in cli(repo, "status").stdout.splitlines()
        script.write_text(f'echo "$@" >> {log}\nexit 0\n')
        r = cli(repo, "run", "unit", "--command-override", "unit=exit 1")
        assert r.returncode == 0 and "unit: green" in r.stdout
    finally:
        stop(sleeper)


def test_dead_pending_run_without_summary_starts_new_run(repo, tmp_path):
    script, log = waiter_test(tmp_path, "exit 0")
    sleeper, _ = start_pending(repo, tmp_path, script)
    stop(sleeper)
    r = cli(repo, "run", "unit", "--command-override", "unit=exit 0")
    assert r.returncode == 0 and not log.exists()


def test_dead_pending_run_with_summary_is_resumed(repo, tmp_path):
    script, log = waiter_test(tmp_path, "exit 0")
    sleeper, summary = start_pending(repo, tmp_path, script)
    stop(sleeper)
    summary.write_text("{}")
    r = cli(repo, "run", "unit", "--command-override", "unit=exit 1")
    assert r.returncode == 0 and log.exists()


def test_green_run_stamps_digests_from_before_the_run(repo):
    r = cli(repo, "run", "unit", "--command-override", "unit=echo changed > hooks/x")
    assert r.returncode == 0 and "unit: green" in r.stdout
    assert "unit" in stale_names(repo)


# --- from test_test_layers_run_records_1814.py ----------------------------------------------------------------
# #1814: each run keeps its own record in running.json; a run of another checkout never hides or removes the first run's record.

def sleeper():
    return subprocess.Popen(["sleep", "60"])


@pytest.mark.usefixtures("procs")
def test_join_finds_holder_after_another_checkouts_run(repo, procs):
    release = repo.parent / "release"
    p = first(repo, "evals", f"{hold(release)}; exit 0", procs)
    other = sleeper()
    try:
        layer_store.start_run(store_file(repo), "evals", "other", other.pid)
        code, out, err = joined(repo, "evals", release, procs, "--wait", "30")
        assert code == 0
        assert f"evals: green (stamped by the run of pid {p.pid}" in out
        assert lines(repo) == 1
    finally:
        other.kill()
        other.wait()


@pytest.mark.usefixtures("procs")
def test_other_runs_end_keeps_the_holder(repo, procs):
    p = first(repo, "evals", "sleep 30", procs)
    other = sleeper()
    try:
        store = store_file(repo)
        layer_store.start_run(store, "evals", "other", other.pid)
        layer_store.end_run(store, "evals", other.pid)
        r = cli(repo, "run", "evals", "--wait", "1", "--command-override", "evals=true")
        assert r.returncode == 4
        assert f"evals: running (pid {p.pid}" in r.stdout
    finally:
        other.kill()
        other.wait()


@pytest.mark.usefixtures("procs")
def test_resume_ends_the_resumed_record(repo, tmp_path):
    dead = subprocess.Popen(["true"])
    dead.wait()
    summary = tmp_path / "summary.json"
    summary.write_text("{}")
    store = store_file(repo)
    layer_store.start_run(store, "unit", layer_hash("unit", repo), dead.pid, wait=f"true {summary}")
    r = cli(repo, "run", "unit", "--command-override", "unit=exit 1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert layer_store.is_green(store, "unit", layer_hash("unit", repo))
    assert json.loads(layer_store.lock_path(store).read_text()) == {}


@pytest.mark.usefixtures("procs")
def test_run_record_sits_beside_another_runs_record(repo, tmp_path):
    other = sleeper()
    try:
        store = store_file(repo)
        layer_store.start_run(store, "unit", "other", other.pid)
        marker = tmp_path / "seen"
        lock = layer_store.lock_path(store)
        cmd = f"cp {lock} {marker}"
        r = cli(repo, "run", "unit", "--command-override", f"unit={cmd}")
        assert r.returncode == 0, r.stdout + r.stderr
        during = json.loads(marker.read_text())["unit"]
        assert {rec["digest"] for rec in during.values()} == {"other", layer_hash("unit", repo)}
        assert [r["digest"] for r in layer_store.runs(store, "unit")] == ["other"]
    finally:
        other.kill()
        other.wait()


@pytest.mark.usefixtures("procs")
def test_pid_handoff_always_leaves_a_resumable_record(repo, tmp_path, monkeypatch):
    old, new = sleeper(), sleeper()
    try:
        script = tmp_path / "wait.sh"
        script.write_text(f"echo 'tests: no result yet after 540 s (pid {new.pid} still running); run again: sh {script}' >&2\nexit 2\n")
        store = store_file(repo)
        layer_store.start_run(store, "unit", layer_hash("unit", repo), old.pid, wait=f"sh {script}")
        seen = []
        real = layer_store.write_json

        def spy(path, data, sort_keys=True):
            real(path, data, sort_keys)
            if path == layer_store.lock_path(store):
                seen.append([layer_store.resumable(r) for r in layer_store.runs(store, "unit")])

        monkeypatch.setattr(layer_store, "write_json", spy)
        assert tl.main(["run", "unit", "--command-override", "unit=exit 1", "--wait", "1", "--root", str(repo), "--state", str(store)]) == 4
        assert [r["pid"] for r in layer_store.runs(store, "unit")] == [new.pid]
        assert seen and all(any(flags) for flags in seen), seen
    finally:
        for p in (old, new):
            p.kill()
            p.wait()


# --- from test_test_layers_wait_494.py ------------------------------------------------------------------------
# #494: the unit layer passes a wait limit and reports a still-running run as running, not red.

def test_unit_command_wait():
    assert tl.unit_command(1200) == f"{tl.SL} run_tests --full --background && {tl.SL} run_tests --wait --timeout 1200"
    assert tl.COMMANDS["unit"].endswith("--wait --timeout 540")


def test_wait_flag_and_env(monkeypatch, repo, tmp_path):
    seen = []

    def fake(cmd, **kw):
        seen.append(cmd)
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(tl.subprocess, "run", fake)
    state = str(tmp_path / "s.json")

    def run(*extra, env=None):
        monkeypatch.delenv("SUPERLITE_UNIT_WAIT", raising=False)
        if env is not None:
            monkeypatch.setenv("SUPERLITE_UNIT_WAIT", env)
        seen.clear()
        tl.main(["run", "unit", *extra, "--root", str(repo), "--state", state])
        return [c for c in seen if isinstance(c, str)][-1]

    assert "--timeout 900" in run("--wait", "900")
    assert "--timeout 700" in run(env="700")
    assert "--timeout 900" in run("--wait", "900", env="700")
    assert "--timeout 540" in run(env="x")


def running_override(pid=None):
    part = f" (pid {pid} still running)" if pid else ""
    return (f"printf 'tests: no result yet after 540 s{part}; run again: sl run_tests --wait /x/s.json\\n' >&2; exit 2")


def test_no_result_is_running_not_red(repo):
    p = subprocess.Popen(["sleep", "30"])
    try:
        r = cli(repo, "run", "unit", "--command-override", "unit=" + running_override(p.pid))
        assert r.returncode == 4
        assert "unit: running" in r.stdout and "sl run_tests --wait /x/s.json" in r.stdout
        assert "unit: red" not in r.stdout
        assert "unit running run in progress" in cli(repo, "status").stdout.splitlines()
        assert "unit" not in stale_names(repo)
    finally:
        p.kill()
        p.wait()
    assert "unit" in stale_names(repo)


def test_no_pid_running_clears_mark(repo):
    r = cli(repo, "run", "unit", "--command-override", "unit=" + running_override())
    assert r.returncode == 4
    assert "unit running" not in cli(repo, "status").stdout


def test_red_stays_red(repo):
    r = cli(repo, "run", "unit", "--command-override", "unit=echo boom >&2; exit 1")
    assert r.returncode == 1
    assert "unit: red" in r.stdout


def test_running_and_red_exit_1(repo):
    r = cli(repo, "run", "unit", "headless", "--command-override", "unit=" + running_override(), "headless=false")
    assert r.returncode == 1


# --- from test_test_layers_wait_detail_1566.py ----------------------------------------------------------------
# #1566: a wait line with any detail (prediction, cap note) is running, not red.

CMD = "sl run_tests --wait /x/s.json"
PRED = "tests: no result yet after 540 s (pid 4242 still running; 780 s past its predicted 240 s); run again: " + CMD


def test_still_running_parses_every_detail():
    cases = [
        (f"tests: no result yet after 540 s; run again: {CMD}", (None, "540", CMD)),
        (f"tests: no result yet after 540 s (pid 4242 still running); run again: {CMD}", (4242, "540", CMD)),
        (f"tests: no result yet after 540 s (pid 4242 still running; about 120 s left of a predicted 660 s run); run again: {CMD}", (4242, "540", CMD)),
        (PRED, (4242, "540", CMD)),
        (f"tests: no result yet after 540 s (780 s past its predicted 240 s); run again: {CMD}", (None, "540", CMD)),
        (f"tests: no result yet after 1200 s (about 3 s left of a predicted 1260 s run; one call waits at most 540 s; BASH_MAX_TIMEOUT_MS raises it); run again: {CMD}", (None, "1200", CMD)),
        ("run_tests: timed out waiting for /x/s.json; log /x/s.log\n" + PRED, (4242, "540", CMD)),
        ("boom", None),
        ("tests: no result yet after 540 s (pid 4242 still running", None),
    ]
    for text, want in cases:
        assert tl.still_running(text) == want, text


def override(detail):
    return f"printf 'tests: no result yet after 540 s ({detail}); run again: {CMD}\\n' >&2; exit 2"


def test_predicted_detail_is_running(repo):
    p = subprocess.Popen(["sleep", "30"])
    try:
        r = cli(repo, "run", "unit", "--command-override", "unit=" + override(f"pid {p.pid} still running; 780 s past its predicted 240 s"))
        assert r.returncode == 4
        assert "unit: running" in r.stdout and CMD in r.stdout
        assert "unit: red" not in r.stdout
        assert "unit running run in progress" in cli(repo, "status").stdout.splitlines()
    finally:
        p.kill()
        p.wait()


def test_past_prediction_without_pid_is_running(repo):
    r = cli(repo, "run", "unit", "--command-override", "unit=" + override("780 s past its predicted 240 s"))
    assert r.returncode == 4
    assert "unit: running" in r.stdout
    assert "unit: red" not in r.stdout
    assert "unit running" not in cli(repo, "status").stdout


# --- from test_ty_bugs_t3_1356.py -----------------------------------------------------------------------------
# Runtime bugs ty exposed in task T3's files (#1356).

BENCH = Path(__file__).resolve().parents[2] / "bench"


def test_load_skips_run_whose_plan_graph_does_not_parse(tmp_path, monkeypatch):
    """plan_report returns None for such a plan; load() subscripted it and raised TypeError."""
    results, runs = tmp_path / "results", tmp_path / "runs"
    results.mkdir()
    (runs / "combo-superlite-x").mkdir(parents=True)
    (results / "combo-superlite-x.jsonl").write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(pc.harness, "RESULTS", results)
    monkeypatch.setattr(pc.harness, "RUNS", runs)
    monkeypatch.setattr(pc.harness, "read_events", lambda p: [{"type": "system"}])
    monkeypatch.setattr(pc.bsa, "final_plan", lambda rd: tmp_path / "plan.md")
    monkeypatch.setattr(pc.bsa, "plan_report", lambda pp: None)
    timeline = {"first_implementer_s": 1.0, "last_build_end_s": 2.0, "final_review_end_s": None,
                "plan_write_s": None, "last_event_s": 3.0}
    monkeypatch.setattr(pc.harness, "dispatch_stats",
                        lambda events, rd: {"timeline": timeline, "dispatches": [], "max_concurrent_agents": 1})
    monkeypatch.setattr(pc.harness, "mechanical_score", lambda rd, events, dispatches: ([], None))
    assert pc.load() == ([], {})


# --- from test_ty_bugs_t4_1356.py -----------------------------------------------------------------------------
# Runtime bugs ty exposed in the probe runner (#1356).

PROBE_RUN = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "probes" / "probe_run.py"


def load():
    spec = importlib.util.spec_from_file_location("probe_run_ty_t4", PROBE_RUN)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_unnumbered_regression_file_does_not_break_numbering(tmp_path):
    pr = load()
    outdir = tmp_path / "tests" / "regression"
    outdir.mkdir(parents=True)
    (outdir / "test_probe_deep_by_hand.py").write_text("ROOT = 1\ndef test_x():\n    pass\n", encoding="utf-8")
    adapter = tmp_path / "adapter.py"
    adapter.write_text("ROOT = 1\n", encoding="utf-8")
    cfg = pr.Cfg(tmp_path, adapter, None, 5.0)
    group = {"category": "deep", "kind": "crash", "key": "k", "probe": "p1", "size": 1}
    rep = {"status": "crash", "input": "'x'",
           "probe_meta": {"entry": "call", "module": str(tmp_path / "missing.py"), "name": "p1"}}
    assert pr.write_regression(cfg, group, rep, 1) == "tests/regression/test_probe_deep_1.py"


# --- from test_ty_bugs_t6_1356.py -----------------------------------------------------------------------------
# Runtime bug ty exposed in five tools (#1356): main() called sys.stdout.reconfigure with no check, so it raised AttributeError
# when stdout was not a text wrapper, as under contextlib.redirect_stdout(io.StringIO()) in fleet.py and backlog_run.py.

def run_redirected(tool, argv):
    mod = importlib.import_module(CLI_COMMANDS[tool])
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = mod.main(argv)
    return code, buf.getvalue()


def test_history_read_survives_a_redirected_stdout(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    code, _ = run_redirected("history", ["read"])
    assert code in (0, None)


def test_feedback_triage_survives_a_redirected_stdout(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    code, out = run_redirected("feedback", ["triage"])
    assert code == 0
    assert "0 " in out


def test_report_list_survives_a_redirected_stdout(tmp_path):
    code, _ = run_redirected("report", ["--list", "--plans", str(tmp_path / "plans"), "--root", str(tmp_path), "--dir", str(tmp_path)])
    assert code == 0


def test_budget_changed_survives_a_redirected_stdout(tmp_path):
    plan = tmp_path / "plan.md"
    plan.write_text("# plan\n", encoding="utf-8")
    code, _ = run_redirected("budget", ["--plan", str(plan), "--dir", str(tmp_path), "--changed"])
    assert code == 0


def test_finish_survives_a_redirected_stdout(tmp_path):
    ledger, log = tmp_path / "progress.md", tmp_path / "incidents.jsonl"
    ledger.write_text("", encoding="utf-8")
    log.write_text("", encoding="utf-8")
    code, out = run_redirected("finish", ["--ledger", str(ledger), "--log", str(log), "--trailer", "bad"])
    assert code == 2
    assert out.startswith("finish:")


# --- from test_ty_bugs_t7_1356.py -----------------------------------------------------------------------------
# #1356 T7: the stdout `reconfigure` guards hold when stdout is redirected in-process (a StringIO has none).

def test_metrics_main_runs_with_redirected_stdout(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "path", list(sys.path))  # main() inserts into sys.path
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = metrics.main(["--dir", str(tmp_path)])
    assert rc == 0
    assert "metrics: no task records" in out.getvalue()
    assert list(tmp_path.iterdir()) == []


def test_pt_review_entry_runs_with_redirected_stdout(monkeypatch):
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(sys, "argv", ["pt_review.py", "--help"])
    monkeypatch.delitem(sys.modules, "superlite.workflow.pt_review", raising=False)  # runpy warns when it runs an imported module
    out, err = io.StringIO(), io.StringIO()
    code = None
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            runpy.run_module("superlite.workflow.pt_review", run_name="__main__", alter_sys=True)
        except SystemExit as e:
            code = e.code
    assert code == 0
    assert "usage:" in out.getvalue()


# --- from test_ty_check_1356.py -------------------------------------------------------------------------------
# #1356: `uv run ty check` passes. ty, pinned in the uv dev group, checks skills/, scripts/, tests/ and bench/ with the
# [tool.ty] config in pyproject.toml; this test makes the unit layer run it on every change that layer requires.
# It runs the ty of the Python environment the suite runs in (`uv run --group dev` installs it there): no nested uv, no network.
# Without that binary it skips and names why; test_pyproject_dev_group_848 requires an exact ty== pin that uv.lock matches, so a lost pin fails there.

def ty_binary():
    p = Path(sysconfig.get_path("scripts")) / ("ty.exe" if sys.platform == "win32" else "ty")
    return p if p.is_file() else None


def test_ty_check_passes_1356():
    ty = ty_binary()
    if ty is None:
        pytest.skip("ty is not installed in this Python environment; run the suite through `uv run --group dev` (#1356)")
    proc = subprocess.run([str(ty), "check", "--python", sys.prefix, "--output-format", "concise", "--no-progress"], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, f"uv run ty check failed (exit {proc.returncode}):\n{proc.stdout[-8000:]}\n{proc.stderr[-2000:]}"


def test_ty_check_passes_with_pythonpath_at_the_root_1360(monkeypatch):
    """pt_review's seam rerun sets PYTHONPATH; sibling imports in tests/bench and tests/regression must still resolve."""
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    test_ty_check_passes_1356()


@pytest.mark.parametrize("path", ["skills/subagent-driven-development/probes/probe_run.py", "tests/e2e/harness.py", "tests/regression/test_fleet_package_review.py", "bench/experiments/common.py", "skills/subagent-driven-development/scripts/plan_tools.py"])
def test_every_ty_checked_path_requires_the_unit_layer_1356(path):
    assert "unit" in tl.layers_for([path])


# --- from test_typing_bugs_t10_1360.py ------------------------------------------------------------------------
# Runtime bugs the strict ty set uncovered in T10's files (#1360).

FAILING_ROUTING = """\
import sys
sys.path.insert(0, sys.argv[1])
from superlite.cli import wire_hooks
wire_hooks()
from superlite.workflow import plan_tools
from superlite.orchestrator import routing

def fail(*args, **kwargs):
    raise RuntimeError("tier note failed")

routing.tier_note = fail
sys.argv = ["plan_tools.py", "lint", "--stable", "--plan", sys.argv[2]]
sys.exit(plan_tools.main())
"""


def test_lint_stable_prints_no_empty_stats_line_when_routing_fails_after_tiers_1360(tmp_path):
    p = plan(tmp_path, "**Tech stack:** Python", "x", PY)
    wrapper = tmp_path / "failing_routing.py"
    wrapper.write_text(FAILING_ROUTING, encoding="utf-8")
    cp = run_typing(wrapper, SCRIPTS.parents[2] / "src", p, cwd=tmp_path)
    assert "routing: tiers not computed (tier note failed)" in cp.err, cp.both
    lines = cp.out.splitlines()
    assert any(ln.startswith("TIERS: ") for ln in lines), cp.both
    assert "; " not in lines


# --- from test_typing_bugs_t13_1360.py ------------------------------------------------------------------------
# Runtime bugs the strict ty set exposed in finish (#1360).

def test_log_auto_never_raises_on_a_malformed_first_stop(monkeypatch):
    from superlite.feedback import cli as feedback

    added = []
    monkeypatch.setattr(feedback, "version", lambda: "0")
    monkeypatch.setattr(feedback, "add_auto", lambda *a, **k: added.append(a) or True)
    assert finish.log_auto([("rule-block",), ("no-result", "run_tests", "t")]) == 1
    assert added == [("run_tests", "no-result", "t", "0")]


# --- from test_typing_bugs_t16_1360.py ------------------------------------------------------------------------
# superlite.core.proc (once _pyrun.py) keeps its docstring whole and has `from __future__ import annotations` as a real first import (#1360).

SRC = (
    Path(__file__).resolve().parents[2]
    / "src"
    / "superlite"
    / "core"
    / "proc.py"
)


def test_pyrun_future_import_is_a_real_first_import():
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    imports = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    first = imports[0]
    assert isinstance(first, ast.ImportFrom) and first.module == "__future__"


def test_pyrun_docstring_has_no_stray_import_line():
    doc = ast.get_docstring(ast.parse(SRC.read_text(encoding="utf-8"))) or ""
    assert "from __future__" not in doc
    assert "can\nimport pytest" in doc


def test_guard_tools_future_import_once_1360():
    guard = SRC.parents[1] / "guard" / "tools.py"
    tree = ast.parse(guard.read_text(encoding="utf-8"))
    futures = [
        n
        for n in tree.body
        if isinstance(n, ast.ImportFrom) and n.module == "__future__"
    ]
    assert len(futures) == 1


# --- from test_typing_bugs_t19_1360.py ------------------------------------------------------------------------
# Annotated scripts postpone annotation evaluation: `from __future__ import annotations` comes first (#1360).

@pytest.mark.parametrize("path", ["src/superlite/guard/lex.py", "src/superlite/testing/gui_session.py"])
def test_future_annotations_is_the_first_import(path: str) -> None:
    body = ast.parse((ROOT / path).read_text(encoding="utf-8")).body
    first = next(n for n in body if isinstance(n, (ast.Import, ast.ImportFrom)))
    assert isinstance(first, ast.ImportFrom)
    assert (first.module, [a.name for a in first.names]) == ("__future__", ["annotations"])


# --- from test_typing_bugs_t3_1360.py -------------------------------------------------------------------------
# guard_judge typing defects found while annotating it (#1360).

def test_tool_targets_names_the_keywords_it_forwards():
    # `**kw: str | None` also typed `env` (a mapping) as a string, so ty refused the forwarding call
    params = inspect.signature(guard_judge._tool_targets).parameters
    assert list(params) == ["ctx", "w", "text", "file", "orig"]
    assert [(params[n].annotation, params[n].default) for n in ("text", "file", "orig")] == [("str | None", None)] * 3


# --- from test_typing_bugs_t4_1360.py -------------------------------------------------------------------------
# Runtime behaviour the strict ty set must not change in run_tests (#1360).

@pytest.mark.parametrize("value", [5, ["plan.md"]])
def test_non_string_stable_plan_is_kept_raw_1360(tmp_path, monkeypatch, value):
    (tmp_path / "stable.json").write_text(json.dumps({"plan": value}), encoding="utf-8")
    monkeypatch.setattr(run_tests.state, "default_dir", lambda: tmp_path)
    assert run_tests.stable_plan() == value
    with pytest.raises(TypeError):
        run_tests.task_plan(argparse.Namespace(plan=None))


# --- from test_typing_bugs_t8_1360.py -------------------------------------------------------------------------
# Signatures T8 fixed to match the code (#1360).

def test_summaries_signature_is_picked_paths_1360():
    assert backlog_run._summaries.__annotations__["return"] == "tuple[list[str], int]"
    sig = inspect.signature(backlog_run._write_brief)
    assert sig.parameters["summaries"].annotation == "tuple[list[str], int]"


# --- from test_test_layers_baseline_1873.py -------------------------------------------------------------------
# #1873: SessionStart records a content baseline; the Stop gate compares with it instead of reading file times.
SETTINGS = SCRIPT.parents[1] / ".claude" / "settings.json"
STOP_COMMAND = 'python3 "$CLAUDE_PROJECT_DIR/scripts/test_layers.py" check --hook'


@pytest.fixture
def no_fleet_bl1873_impl(monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)


_TESTS_bl1873 = {'test_broken_baseline_falls_back', 'test_edit_undone_in_session_is_silent', 'test_file_replaced_by_folder_blocks', 'test_keeps_newest_20_baselines', 'test_keyword_dropped_before_session_is_silent', 'test_no_baseline_keeps_mtime_rule', 'test_other_root_baseline_falls_back', 'test_record_baseline_survives_prune_race_and_read_error', 'test_removed_file_in_session_blocks', 'test_resume_and_compact_write_no_baseline', 'test_session_start_keeps_first_baseline', 'test_session_start_prints_nothing', 'test_session_start_silent_for_worker_and_off', 'test_settings_registers_session_start', 'test_stop_with_baseline_gates_on_content_not_clock', 'test_stop_with_baseline_silent_after_forward_clock', 'test_testing_md_names_the_baseline', 'test_unsafe_or_missing_session_id_writes_nothing'}


@pytest.fixture(autouse=True)
def no_fleet_bl1873(request):  # autouse for this section's tests only
    if request.function.__name__ in _TESTS_bl1873:
        request.getfixturevalue("no_fleet_bl1873_impl")

def start(repo, sid, source="startup", env=None):
    payload = {"hook_event_name": "SessionStart", "source": source, "cwd": str(repo)}
    if sid is not None:
        payload["session_id"] = sid
    return cli(repo, "check", "--hook", stdin=json.dumps(payload), env=env)


def stop_bl1873(repo, sid, transcript):
    return cli(repo, "check", "--hook", stdin=json.dumps({"hook_event_name": "Stop", "stop_hook_active": False,
                                                          "session_id": sid, "cwd": str(repo),
                                                          "transcript_path": str(transcript)}))


def sessions(repo):
    return store_file(repo).parent / "sessions"


def silent(r):
    assert (r.returncode, r.stdout) == (0, "")


def blocked(r):
    assert r.returncode == 0
    assert json.loads(r.stdout)["decision"] == "block"


def edit(repo, text="changed\n"):
    (repo / "agents" / "a.md").write_text(text)


def set_mtime(repo, when):
    os.utime(repo / "agents" / "a.md", (when, when))


def test_session_start_prints_nothing(repo):
    stamp_all(repo)
    silent(start(repo, "s1"))
    data = json.loads((sessions(repo) / "s1.json").read_text())
    assert data["root"] == str(repo.resolve())
    assert "agents/a.md" in data["files"]
    assert len(data["files"]["agents/a.md"]) == 16


def test_stop_with_baseline_gates_on_content_not_clock(repo, tmp_path):
    stamp_all(repo)
    start(repo, "s1")
    edit(repo)
    started = time.time() + 60  # every file time, ctime included, lies before the session start: a backward clock step
    set_mtime(repo, started - 3600)
    blocked(stop_bl1873(repo, "s1", session_log(tmp_path, started)))


def test_stop_with_baseline_silent_after_forward_clock(repo, tmp_path):
    stamp_all(repo)
    edit(repo)
    start(repo, "s1")
    set_mtime(repo, time.time() + 3600)
    silent(stop_bl1873(repo, "s1", session_log(tmp_path, time.time())))


def test_edit_undone_in_session_is_silent(repo, tmp_path):
    stamp_all(repo)
    edit(repo)
    start(repo, "s1")
    transcript = session_log(tmp_path, time.time() - 60)
    edit(repo, "again\n")
    edit(repo)
    silent(stop_bl1873(repo, "s1", transcript))


def test_keyword_dropped_before_session_is_silent(repo, tmp_path):
    note = repo / "docs" / "n.md"  # in a layer only through its keyword line
    note.parent.mkdir()
    note.write_text("agent_summary\n")
    stamp_all(repo)
    note.write_text("gone\n")
    start(repo, "s1")
    transcript = session_log(tmp_path, time.time() - 60)  # before the keyword edit: the file times alone would block
    silent(stop_bl1873(repo, "s1", transcript))
    blocked(stop_bl1873(repo, "s9", transcript))  # the same transcript without a baseline blocks


def test_file_replaced_by_folder_blocks(repo, tmp_path):
    stamp_all(repo)
    start(repo, "s1")
    (repo / "hooks" / "x").unlink()
    (repo / "hooks" / "x").mkdir()
    blocked(stop_bl1873(repo, "s1", session_log(tmp_path, time.time() + 60)))  # a start after every file time: only the baseline can see it


def test_record_baseline_survives_prune_race_and_read_error(repo, tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("test_layers_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(SCRIPT.parent))
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.path.remove(str(SCRIPT.parent))
    state = store_file(repo)
    sessions(repo).mkdir(parents=True)
    for i in range(25):  # a listed file unlinked before its stat, as a concurrent prune leaves it
        (sessions(repo) / f"d{i:02}.json").symlink_to(tmp_path / "gone")
    mod.record_baseline(repo, state, "s1")
    assert (sessions(repo) / "s1.json").exists()
    monkeypatch.setattr(mod, "raw_digest", lambda root, path: (_ for _ in ()).throw(PermissionError(path)))
    mod.record_baseline(repo, state, "s2")  # a read error leaves no baseline, no crash
    assert not (sessions(repo) / "s2.json").exists()


def test_removed_file_in_session_blocks(repo, tmp_path):
    stamp_all(repo)
    start(repo, "s1")
    (repo / "hooks" / "x").unlink()
    blocked(stop_bl1873(repo, "s1", session_log(tmp_path, time.time() + 60)))


def test_no_baseline_keeps_mtime_rule(repo, tmp_path):
    stamp_all(repo)
    edit(repo)
    silent(stop_bl1873(repo, "s9", session_log(tmp_path, time.time() + 60)))
    blocked(stop_bl1873(repo, "s9", session_log(tmp_path, time.time() - 60)))


@pytest.mark.parametrize("source", ["resume", "compact"])
def test_resume_and_compact_write_no_baseline(repo, source):
    stamp_all(repo)
    silent(start(repo, "s2", source=source))
    assert not (sessions(repo) / "s2.json").exists()


def test_session_start_keeps_first_baseline(repo, tmp_path):
    stamp_all(repo)
    start(repo, "s1")
    first = (sessions(repo) / "s1.json").read_bytes()
    edit(repo)
    silent(start(repo, "s1", source="clear"))
    assert (sessions(repo) / "s1.json").read_bytes() == first
    blocked(stop_bl1873(repo, "s1", session_log(tmp_path, time.time() + 60)))


def test_unsafe_or_missing_session_id_writes_nothing(repo, tmp_path):
    before = sorted(p for p in tmp_path.rglob("*") if ".git" not in p.parts)
    store_before = sorted(store_file(repo).parent.rglob("*"))
    for sid in ("../x", "", None, "a" * 129):
        silent(start(repo, sid))
    assert sorted(p for p in tmp_path.rglob("*") if ".git" not in p.parts) == before
    assert not list(sessions(repo).glob("*.json")) if sessions(repo).exists() else True
    assert sorted(store_file(repo).parent.rglob("*")) == store_before


def test_other_root_baseline_falls_back(repo, tmp_path):
    stamp_all(repo)
    edit(repo)
    sessions(repo).mkdir(parents=True)
    (sessions(repo) / "s1.json").write_text(json.dumps({"root": str(tmp_path / "other"), "files": {}}))
    silent(stop_bl1873(repo, "s1", session_log(tmp_path, time.time() + 60)))


@pytest.mark.parametrize("content", ["{not json", "[]", '{"root": null}'])
def test_broken_baseline_falls_back(repo, tmp_path, content):
    stamp_all(repo)
    edit(repo)
    sessions(repo).mkdir(parents=True)
    (sessions(repo) / "s1.json").write_text(content)
    blocked(stop_bl1873(repo, "s1", session_log(tmp_path, time.time() - 60)))


def test_keeps_newest_20_baselines(repo):
    ids = [f"s{i:02}" for i in range(25)]
    for i, sid in enumerate(ids):
        start(repo, sid)
        os.utime(sessions(repo) / f"{sid}.json", (1000 + i, 1000 + i))  # distinct, ordered mtimes
    assert sorted(p.name for p in sessions(repo).iterdir()) == [f"{sid}.json" for sid in ids[-20:]]


@pytest.mark.parametrize("env", [{"SUPERLITE_FLEET_WORKER": "W1"}, {"SUPERLITE_TEST_LAYERS": "off"}])
def test_session_start_silent_for_worker_and_off(repo, env):
    silent(start(repo, "s1", env=env))
    assert not (sessions(repo) / "s1.json").exists()


def test_settings_registers_session_start():
    hooks = json.loads(SETTINGS.read_text(encoding="utf-8"))["hooks"]
    entry = [{"hooks": [{"type": "command", "command": STOP_COMMAND, "timeout": 20}]}]
    assert hooks["Stop"] == entry
    assert hooks["SessionStart"] == entry


def test_testing_md_names_the_baseline():
    text = (SCRIPT.parents[1] / "docs" / "testing.md").read_text(encoding="utf-8")
    para = text.split("\n## Stop hook\n", 1)[1].split("\n## ", 1)[0]
    for phrase in ("`SessionStart`", "sessions/<session_id>.json", "compares the contents"):
        assert phrase in para, phrase
