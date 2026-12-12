"""Review: review packets and plans, findings, fix routing, final review checks and the reviewer agents' contracts."""
from __future__ import annotations

import hashlib
import importlib.util
import inspect
import io
import itertools
import json
import os
import pytest
import re
import shlex
import shutil
import signal
import site
import subprocess
import sys
import textwrap
import threading
import time
import types

from collections.abc import Callable
from hook_cmd import hook_argv
from pathlib import Path
from types import SimpleNamespace
from typing import TypeVar
from _fixtures import FIXTURES
from helpers import PLAN_TOOLS, PREDICT, ROOT as ROOT_plan_tools, SCRIPTS as SCRIPTS_brief_corrections, make_plan, pt as pt_plan_tools
from helpers import run as run_slim_prime
from helpers.fleet import fleet_for_review_rw as rw, fleet_io_world as world_red_gap_reports_1379, fleet_io_world as world_review_gap_1384
from helpers.fleet import io as io_red_gap_prose_1296, world
from helpers.gitops import ENV, HERE as HERE_autocommit, PLAN_FIX, caller_git, git as git_autocommit, make_repo, run as run_autocommit
from helpers.gitops import write
from helpers.run_scripts import git as git_commit_task_b94, make_repo as make_repo_commit_task_b94, write as write_commit_task_b94
from helpers.workflow import BASH as BASH_final_review_check, HERE as HERE_packet_inline, HOOK as HOOK_final_review_check
from helpers.workflow import REVIEW_HOLD_PLAN as PLAN_review_hold_741, SCRIPT as SCRIPT_packet_cut_code_819, SPEC, _GIT_BASH, big
from helpers.workflow import commit_files, final_review_check_git as git_final_review_check, final_review_check_metrics as metrics
from helpers.workflow import final_review_check_run as run_final_review_check, inline, mech_plan, packet_inline_git as git
from helpers.workflow import packet_inline_repo as repo_brief_corrections, packet_inline_repo as repo_packet_cuts_591
from helpers.workflow import packet_inline_repo as repo_packet_inline, packet_inline_run as run, repo, setup_run
from superlite import cli
from superlite.backlog import brief as bb
from superlite.core import state
from superlite.fleet import cli as fleet, io as fio, io as fleet_io, roles as fleet_roles, state as fs
from superlite.guard import judge as gj
from superlite.orchestrator import corrections, incident, routing, wave0
from superlite.plan import next_tasks as nt, review_gap
from superlite.reporting import report
from superlite.testing import testcmd
from superlite.workflow import build_prime, build_prime as bp, commit_task, dispatch as dp, finding_check as fc, findings, finish
from superlite.workflow import hints as workflow_hints, plan_tools, previews as workflow_previews, pt_review, run_tests, task as task_mod
from helpers import ENTRY  # noqa: E402 | runs one packaged tool: [python, ENTRY, <tool>]

cli.wire()
HOST_VARS = ("CLAUDE_CODE_SESSION_ID", "SUPERLITE_SESSION_ID", "SUPERLITE_STATE_DIR", "CLAUDE_PROJECT_DIR", "CLAUDE_ENV_FILE",
             "SUPERLITE_PROJECT_DIR", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_FORK_SUBAGENT", "SUPERLITE_FLEET_WORKER",
             "SUPERLITE_FLEET_AGENT", "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "T3CODE_THREAD_ID", "T3CODE_CLI_PATH",
             "SUPERLITE_DISK_FLOOR_MIN_GB")
OFF = ("SUPERLITE_DISK_FLOOR_GB", "SUPERLITE_DISK_WARN_GB", "SUPERLITE_DISK_REMEASURE_S", "SUPERLITE_FORECAST_LIVE", "SUPERLITE_MACHINE_LIMIT",
       "SUPERLITE_MACHINE_FLOOR", "SUPERLITE_MCP_CHECK", "SUPERLITE_LEAD_CAP_LIVE", "SUPERLITE_IN_PROGRESS_LIVE", "SUPERLITE_AUTH_STATUS_LIVE")

@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    """The tests/scripts isolation: a test home, no host session, no live machine probes."""
    for var in OFF:
        monkeypatch.setenv(var, "0")
    for var, sub in (("SUPERLITE_HOME", "_sl_home"), ("SUPERLITE_USER_TEST_CMD", "_user_test_cmd.json"),
                     ("SUPERLITE_DERIVED_DATA_HOME", "_derived_data"), ("SUPERLITE_SCRATCH_HOME", "_scratch")):
        monkeypatch.setenv(var, str(tmp_path / sub))
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "1")
    for var in HOST_VARS:
        monkeypatch.delenv(var, raising=False)

TESTS_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"  # the folder the merged tests came from: fixtures and scripts beside them


_T = TypeVar("_T")


def _marks(marks: pytest.MarkDecorator | list[pytest.MarkDecorator]) -> Callable[[_T], _T]:
    """Apply one merged source file's module-level pytestmark to each of its tests."""
    def apply(obj: _T) -> _T:
        for mark in marks if isinstance(marks, list) else [marks]:
            obj = mark(obj)
        return obj
    return apply


# ---- test_adapter_and_packet
# #177 / #180: a stale adapter never lingers or runs, an arity error is a setup error, the packet names truncated files.
HERE = TESTS_SCRIPTS

ROOT = HERE.parents[1]

SDD = ROOT / "skills" / "subagent-driven-development"

PROBE_RUN = SDD / "probes" / "probe_run.py"

_spec = importlib.util.spec_from_file_location("pt_review_adapter_packet", ROOT / "src" / "superlite" / "workflow" / "pt_review.py")  # moved there (W3.9)

pt = importlib.util.module_from_spec(_spec)

sys.modules["pt_review_adapter_packet"] = pt

_spec.loader.exec_module(pt)

STALE = "probe_run: adapter is stale (plan entry changed); rebuild with plan_tools adapter"

ONE_ARG = "def f(text):\n    return text.upper()\n\n\ndef g(text):\n    return text.lower()\n"

def project(tmp_path: Path, source: str = ONE_ARG) -> Path:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text(source, encoding="utf-8")
    return tmp_path

def plan_with(root: Path, entry: str) -> Path:
    p = root / "plan.md"
    p.write_text(f"# p\n\n**Probe entry:** {entry}\n", encoding="utf-8")
    return p

def build_adapter(root: Path, plan: Path) -> Path:
    assert pt.main(["adapter", "--plan", str(plan), "--root", str(root)]) == 0
    return root / ".superlite" / "probes" / "adapter.py"

def probe_run(root: Path, adapter: Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(PROBE_RUN), "--adapter", str(adapter), "--root", str(root), *extra],
                          capture_output=True, text=True, timeout=300)

def results(root: Path) -> dict:
    return json.loads((root / ".superlite" / "probes" / "probe-results.json").read_text(encoding="utf-8"))

# ----------------------------------------------------------------------------- adapter and probe_run
def test_adapter_removed_when_entry_none(tmp_path, capsys):
    root = project(tmp_path)
    adapter = build_adapter(root, plan_with(root, "call=a.f"))
    assert adapter.is_file()
    capsys.readouterr()
    plan_with(root, "none")
    assert pt.main(["adapter", "--plan", str(root / "plan.md"), "--root", str(root)]) == 0
    assert not adapter.exists()
    assert "adapter: no Probe entry lines; removed stale adapter.py" in capsys.readouterr().out

def test_adapter_kept_when_not_generated(tmp_path, capsys):
    """Only a file this tool wrote is removed: a hand-written adapter at the same path stays."""
    root = project(tmp_path)
    mine = root / ".superlite" / "probes" / "adapter.py"
    mine.parent.mkdir(parents=True)
    mine.write_text("def call(text):\n    return text\n", encoding="utf-8")
    assert pt.main(["adapter", "--plan", str(plan_with(root, "none")), "--root", str(root)]) == 0
    assert mine.is_file() and "adapter: no Probe entry lines; probes skipped" in capsys.readouterr().out

def test_probe_run_refuses_mismatched_adapter(tmp_path):
    root = project(tmp_path)
    plan = plan_with(root, "call=a.f")
    adapter = build_adapter(root, plan)
    plan_with(root, "call=a.g")  # the plan's entry changed after the adapter was built
    p = probe_run(root, adapter, "--categories", "deep")
    assert p.returncode == 2 and STALE in p.stderr + p.stdout
    assert not (root / ".superlite" / "probes" / "probe-results.json").exists()  # nothing ran
    build_adapter(root, plan)  # rebuilt: the same plan now matches
    p = probe_run(root, adapter, "--categories", "deep")
    assert STALE not in p.stderr + p.stdout and results(root)["probes"]

def test_probe_run_without_a_recorded_plan_runs_as_before(tmp_path):
    """A hand-written adapter (no ENTRIES, no PLAN) is never judged stale."""
    root = project(tmp_path)
    adapter = root / "adapter.py"
    adapter.write_text("def call(text):\n    return text\n", encoding="utf-8")
    p = probe_run(root, adapter, "--categories", "deep")
    assert STALE not in p.stderr + p.stdout and results(root)["probes"]

def test_arity_error_is_setup_error(tmp_path):
    root = project(tmp_path, "def f(text, b, c):\n    return text\n")
    adapter = build_adapter(root, plan_with(root, "call=a.f"))
    p = probe_run(root, adapter, "--categories", "deep,encoding")
    probes = results(root)["probes"]
    assert probes and {x["status"] for x in probes} == {"setup-error"}, p.stdout + p.stderr
    assert not any(x["status"] == "crash" for x in probes)
    failures = results(root)["failures"]
    assert len(failures) == 1 and failures[0]["kind"] == "setup-error" and failures[0]["regression_test"] is None
    assert "a.f" in failures[0]["detail"] and "required" in failures[0]["detail"]
    assert not (root / "tests" / "regression").exists()  # no regression test for a setup error
    assert p.returncode == 1  # still a failure the reviewer sees

def test_one_argument_target_still_runs(tmp_path):
    root = project(tmp_path)
    adapter = build_adapter(root, plan_with(root, "call=a.f"))
    probe_run(root, adapter, "--categories", "deep")
    assert "setup-error" not in {x["status"] for x in results(root)["probes"]}

# ----------------------------------------------------------------------------- packet and final reviewer
def test_packet_names_truncated_paths():
    lines = [f"+line {i}" for i in range(300)]
    out = pt.render_excerpts(["src/a.py", "src/b.py"], [("src/a.py", lines), ("src/b.py", lines[:5])], per_file=50)
    assert re.search(r"\(truncated: 50 of 300 diff lines shown, per-file cap; read src/a\.py in full\)", out), out
    assert "src/b.py in full" not in out  # a file shown whole needs no note
    out = pt.render_excerpts(["src/a.py"], [("src/a.py", lines)], per_file=200, budget=1200, floor=10)
    assert re.search(r"\(truncated: \d+ of 300 diff lines shown, size cap; read src/a\.py in full\)", out), out

def test_packet_section_8_names_the_path(tmp_path):
    root = project(tmp_path, "".join(f"old {i}\n" for i in range(3)))
    git = lambda *a: subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t", *a], capture_output=True, text=True, check=True)
    (root / ".superlite").mkdir()
    plan = plan_with(root, "none")
    git("init", "-q"); git("add", "-A"); git("commit", "-qm", "base")
    (root / "src" / "a.py").write_text("".join(f"new {i}\n" for i in range(300)), encoding="utf-8")
    out = root / "packet.md"
    assert pt.main(["packet", "--plan", str(plan), "--root", str(root), "--out", str(out), "--max-tokens", "500000"]) == 0
    sec = out.read_text(encoding="utf-8").split("## 8.", 1)[1]
    assert "per-file cap; read src/a.py in full)" in sec

def test_final_reviewer_may_read_truncated():
    text = (ROOT / "agents" / "final-reviewer.md").read_text(encoding="utf-8")
    assert "read <path> in full" in text and "truncated" in text
    assert "may read" in text and "nothing else" in text  # that file only, still nothing else
    assert "tools: Read, Grep, Glob" in text  # the reviewer stays read-only


# ---- test_adapter_run_sandbox_711
# #711: the generated adapter's run= starts the planned command in a scratch HOME and working folder, without credential variables.
ROOT_adapter_run_sandbox_711 = Path(__file__).resolve().parents[2]

SDD_adapter_run_sandbox_711 = ROOT_adapter_run_sandbox_711 / "skills" / "subagent-driven-development"

_spec_adapter_run_sandbox_711 = importlib.util.spec_from_file_location("pt_review_sandbox_711", ROOT_adapter_run_sandbox_711 / "src" / "superlite" / "workflow" / "pt_review.py")

pt_adapter_run_sandbox_711 = importlib.util.module_from_spec(_spec_adapter_run_sandbox_711)

sys.modules["pt_review_sandbox_711"] = pt_adapter_run_sandbox_711

_spec_adapter_run_sandbox_711.loader.exec_module(pt_adapter_run_sandbox_711)

DROP = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN", "GH_CONFIG_DIR",
        "SSH_AUTH_SOCK", "SSH_AGENT_PID", "GIT_ASKPASS", "SSH_ASKPASS", "GIT_CONFIG_GLOBAL")

KEYS = ("HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "PWD", "GIT_TERMINAL_PROMPT", "GIT_CONFIG_NOSYSTEM",
        "PYTHONUSERBASE", "KEEP_ME") + DROP

SHOW = ("import json, os, sys\n"
        f"keys = {KEYS!r}\n"
        "print(json.dumps({'cwd': os.getcwd(), 'argv': sys.argv[1:], 'env': {k: os.environ.get(k) for k in keys}}))\n")

def project_adapter_run_sandbox_711(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    (root / "tools").mkdir(parents=True)
    (root / "tools" / "__init__.py").write_text("", encoding="utf-8")
    for rel in ("show.py", "tools/show.py", "tools/__main__.py"):
        (root / rel).write_text(SHOW, encoding="utf-8")
    return root

def adapter(root: Path, entry: str):
    plan = root / "plan.md"
    plan.write_text(f"# p\n\n**Probe entry:** {entry}\n", encoding="utf-8")
    assert pt_adapter_run_sandbox_711.main(["adapter", "--plan", str(plan), "--root", str(root)]) == 0
    spec = importlib.util.spec_from_file_location(f"adapter_711_{abs(hash((str(root), entry)))}",
                                                  root / ".superlite" / "probes" / "adapter.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

def shown(mod, *args) -> dict:
    rc, out, err = mod.run(list(args))
    assert rc == 0, err
    return json.loads(out)

def real(p) -> Path:
    return Path(os.path.realpath(p))

@pytest.fixture
def secrets(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path / "realhome"))
    monkeypatch.delenv("SUPERLITE_PROBE_SANDBOX", raising=False)
    monkeypatch.setenv("KEEP_ME", "kept")
    for k in DROP:
        monkeypatch.setenv(k, "secret")

def test_run_has_scratch_home_cwd_and_no_credentials(tmp_path, secrets):
    root = project_adapter_run_sandbox_711(tmp_path)
    out = shown(adapter(root, "run=python tools/show.py"), "--flag")
    cwd, env = real(out["cwd"]), out["env"]
    home = real(env["HOME"])
    assert cwd.name == "cwd" and home.name == "home" and cwd.parent == home.parent
    assert cwd != real(root) and real(root) not in cwd.parents
    assert real(env["XDG_CONFIG_HOME"]) == home / ".config" and real(env["XDG_CACHE_HOME"]) == home / ".cache"
    assert real(env["PWD"]) == cwd
    assert env["GIT_TERMINAL_PROMPT"] == "0" and env["GIT_CONFIG_NOSYSTEM"] == "1"
    assert env["KEEP_ME"] == "kept"
    assert {k: env[k] for k in DROP} == {k: None for k in DROP}
    assert out["argv"] == ["--flag"]

def test_planned_paths_resolve_against_the_root(tmp_path, secrets):
    root = project_adapter_run_sandbox_711(tmp_path)
    for entry in ("run=python show.py", "run=python -m tools"):
        assert real(shown(adapter(root, entry))["cwd"]).name == "cwd", entry
    out = shown(adapter(root, "run=python tools/show.py --config=tools/show.py"), "tools/show.py")
    assert out["argv"] == ["--config=" + str(real(root) / "tools" / "show.py"), "tools/show.py"]

@pytest.mark.skipif(os.name == "nt", reason="POSIX executable bit")
def test_relative_executable_runs_from_the_root(tmp_path, secrets):
    root = project_adapter_run_sandbox_711(tmp_path)
    exe = root / "bin" / "show"
    exe.parent.mkdir()
    exe.write_text(f"#!{sys.executable}\n" + SHOW, encoding="utf-8")
    exe.chmod(0o755)
    assert real(shown(adapter(root, "run=bin/show"))["cwd"]).name == "cwd"

def test_scratch_folders_live_under_the_probe_run_folder(tmp_path, secrets, monkeypatch):
    box = tmp_path / "worker-tmp"
    box.mkdir()
    monkeypatch.setenv("SUPERLITE_PROBE_SANDBOX", str(box))
    out = shown(adapter(project_adapter_run_sandbox_711(tmp_path), "run=python tools/show.py"))
    assert real(box) in real(out["cwd"]).parents and real(box) in real(out["env"]["HOME"]).parents

def test_scratch_folders_are_made_once_per_process(tmp_path, secrets):
    mod = adapter(project_adapter_run_sandbox_711(tmp_path), "run=python tools/show.py")
    a, b = shown(mod), shown(mod)
    assert a["cwd"] == b["cwd"] and a["env"]["HOME"] == b["env"]["HOME"]

def test_python_user_base_is_kept(tmp_path, secrets, monkeypatch):
    monkeypatch.delenv("PYTHONUSERBASE", raising=False)
    root = project_adapter_run_sandbox_711(tmp_path)
    assert shown(adapter(root, "run=python tools/show.py"))["env"]["PYTHONUSERBASE"] == site.getuserbase()
    monkeypatch.setenv("PYTHONUSERBASE", str(tmp_path / "ub"))
    assert shown(adapter(root, "run=python show.py"))["env"]["PYTHONUSERBASE"] == str(tmp_path / "ub")

def test_drop_list_is_the_planned_one(tmp_path):
    assert adapter(project_adapter_run_sandbox_711(tmp_path), "run=python show.py").SANDBOX_DROP == DROP

def test_code_token_after_dash_c_is_not_rooted(tmp_path, secrets):
    mod = adapter(project_adapter_run_sandbox_711(tmp_path), 'run=python -c "import sys; print(1/2)"')
    rc, out, err = mod.run([])
    assert (rc, out.strip()) == (0, "0.5"), err


# ---- test_adapter_sandbox_stale_711
# #711: an adapter generated before the run= sandbox is rebuilt by lint and refused by probe_run.
ROOT_adapter_sandbox_stale_711 = Path(__file__).resolve().parents[2]

SCRIPTS = ROOT_adapter_sandbox_stale_711 / "skills" / "subagent-driven-development" / "scripts"

PROBE_RUN_adapter_sandbox_stale_711 = ROOT_adapter_sandbox_stale_711 / "skills" / "subagent-driven-development" / "probes" / "probe_run.py"

_spec_adapter_sandbox_stale_711 = importlib.util.spec_from_file_location("probe_run_stale_711", PROBE_RUN_adapter_sandbox_stale_711)

pr = importlib.util.module_from_spec(_spec_adapter_sandbox_stale_711)

sys.modules["probe_run_stale_711"] = pr

_spec_adapter_sandbox_stale_711.loader.exec_module(pr)

REL = ".superlite/probes/adapter.py"

WHY = "the adapter's run= predates the sandbox"

REFUSED = "probe_run: adapter's run= predates the sandbox; rebuild with plan_tools adapter"

def built(root: Path, entry: str) -> tuple[Path, Path]:
    plan = root / "plan.md"
    plan.write_text(f"# p\n\n**Probe entry:** {entry}\n", encoding="utf-8")
    assert pt_review.main(["adapter", "--plan", str(plan), "--root", str(root)]) == 0
    return plan, root / REL

def aged(adapter: Path) -> None:
    adapter.write_text(adapter.read_text(encoding="utf-8").replace("SANDBOX_DROP", "OLD_DROP"), encoding="utf-8")

def test_old_run_adapter_is_rebuilt(tmp_path):
    plan, adapter = built(tmp_path, "run=python -m tool")
    aged(adapter)
    assert plan_tools.refresh_adapter(str(plan)) == f"ADAPTER: rebuilt {REL} ({WHY})"
    assert "SANDBOX_DROP" in adapter.read_text(encoding="utf-8")
    assert plan_tools.refresh_adapter(str(plan)) == ""

def test_plain_lint_names_the_rebuild(tmp_path):
    plan, adapter = built(tmp_path, "run=python -m tool")
    aged(adapter)
    line = plan_tools.refresh_adapter(str(plan), write=False)
    assert line.startswith("RUN: ") and line.endswith(f"(the probe adapter is stale: {WHY})")
    assert "OLD_DROP" in adapter.read_text(encoding="utf-8")

def test_call_only_adapter_stays_quiet(tmp_path):
    plan, adapter = built(tmp_path, "call=a.parse")
    assert "SANDBOX_DROP" not in adapter.read_text(encoding="utf-8")
    assert plan_tools.refresh_adapter(str(plan)) == ""

def test_unsandboxed_adapter_detection(tmp_path):
    _, adapter = built(tmp_path, "run=python -m tool")
    assert pr.unsandboxed_adapter(adapter) is False
    aged(adapter)
    assert pr.unsandboxed_adapter(adapter) is True
    hand = tmp_path / "hand.py"
    hand.write_text("def run(args, stdin):\n    return 0, '', ''\n", encoding="utf-8")
    assert pr.unsandboxed_adapter(hand) is False
    assert pr.unsandboxed_adapter(tmp_path / "missing.py") is False

def test_probe_run_refuses_an_unsandboxed_adapter(tmp_path):
    _, adapter = built(tmp_path, "run=python -m tool")
    aged(adapter)
    p = subprocess.run([sys.executable, str(PROBE_RUN_adapter_sandbox_stale_711), "--adapter", str(adapter), "--root", str(tmp_path)],
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 2 and REFUSED in p.stderr


# ---- test_agent_rules_1385
# Agent rules from issue #1385: refused commands, side effects, absence claims.
AGENTS = Path(__file__).resolve().parents[2] / "agents"

def _read(name):
    return (AGENTS / name).read_text(encoding="utf-8")

def test_reviewers_refused_command():
    for name in ("package-reviewer.md", "final-reviewer.md"):
        text = _read(name)
        assert text.count("is an answer: never retry it another way") == 1, name
        assert text.count("Not run: <command> - refused: <the reason given>") == 1, name

def test_checker_resolution_off():
    text = _read("checker.md")
    assert text.count("-onlyUsePackageVersionsFromResolvedFile") == 1
    assert text.count("--only-use-versions-from-resolved-file") == 1
    assert text.count("Build changed: <path>") >= 2
    assert "or a build changed a tracked path" in text

def test_checker_own_paths():
    text = _read("checker.md")
    assert text.count("lsregister -u") == 1
    assert text.count("never a path of another worktree, project or run") == 1

def test_remote_rule():
    for name in ("checker.md", "researcher.md"):
        assert _read(name).count("You cannot read a remote system: you have no ssh") == 1, name

def test_researcher_absence():
    text = _read("researcher.md")
    assert text.count("names the command or search that showed it") == 1
    assert text.count("git ls-files <path>") == 1

def test_researcher_concerns():
    assert _read("researcher.md").count("`concerns` list") == 1


# ---- test_agents_affected_899
# Agents offer `run_tests --affected --task Tn` next to the `--fast PATHS` run (#899).
ROOT_agents_affected_899 = Path(__file__).resolve().parents[2]

def test_haiku_offers_affected():
    text = (ROOT_agents_affected_899 / "agents" / "implementer-haiku.md").read_text(encoding="utf-8")
    assert (
        "`<abs sl> run_tests --fast PATHS --task Tn --background` (or `<abs sl> run_tests --affected --task Tn --background`: "
        "run_tests picks the tests your change touches; when no test covers it, it exits 2 naming the files, so write that test), "
        "then run the `wait:` line"
    ) in text

def test_fixers_offer_affected():
    for name in ("fixer-sonnet.md", "fixer-sonnet-high.md", "fixer-opus.md"):
        text = (ROOT_agents_affected_899 / "agents" / name).read_text(encoding="utf-8")
        assert (
            "`<abs sl> run_tests --fast <touched test files> --background` (or `<abs sl> run_tests --affected --task Tn --background` "
            "when your brief names the task Tn: run_tests picks the tests your change touches), then run the `wait:` line"
        ) in text, name

def test_reviewer_offers_affected():
    text = (ROOT_agents_affected_899 / "agents" / "package-reviewer.md").read_text(encoding="utf-8")
    assert (
        "`<abs sl> run_tests --fast PATHS --background` (or `<abs sl> run_tests --affected --task Tn --background` "
        "for the task under review: run_tests picks the tests its change touches), then run the `wait:` line"
    ) in text


# ---- test_brief_corrections
# Project corrections reach the review brief and the review packet (CR3).
HEAD = "## Corrections (binding, from the user)"

LINES = ["Use uv, never pip", "German UI strings"]

def put(root, lines=LINES):
    p = root / corrections.FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("# Corrections\n\n" + "".join(f"- {ln}\n" for ln in lines), encoding="utf-8")

def brief(world):
    (world.sd / "progress.md").write_text("- commit T1 abc1234 first\n")
    return fio.review_brief(world.sd, world.plan, ["T1"], "/x/sl", "/x")

def packet(repo, monkeypatch=None, *extra, fn=None):
    """Build an inline packet in-process (so corrections.section can be patched)."""
    if fn is not None:
        monkeypatch.setattr(corrections, "section", fn)
    base = git(repo, "rev-parse", "HEAD")
    out = repo / "packet.md"
    rc = pt_review.main(["packet", "--root", str(repo), "--out", str(out), "--wait-timeout", "1",
                         "--inline", "--spec", str(repo / "spec.md"), "--base", base, *extra])
    assert rc == 0
    return out.read_text(encoding="utf-8")

def test_review_brief_has_corrections(world):
    put(world.proj)
    text = brief(world)
    assert text.count(HEAD) == 1 and "- Use uv, never pip" in text and "- German UI strings" in text

def test_packet_head_has_corrections_after_the_standing_note(repo_brief_corrections):
    from superlite.backlog import brief as bb
    d = repo_brief_corrections / ".superlite" / "briefs"
    d.mkdir(parents=True)
    (d / "lead.md").write_text(f"# Lead\n{bb.NOTE_HEAD}\n    a rule\n", encoding="utf-8")
    put(repo_brief_corrections)
    text = inline(repo_brief_corrections)
    assert text.count(HEAD) == 1
    assert text.index("## Standing note") < text.index(HEAD) < text.index("## 4. Test summary")

def test_packet_corrections_survive_the_size_cap(repo_brief_corrections):
    put(repo_brief_corrections, [f"rule number {i} " + "x" * 80 for i in range(12)])
    text = inline(repo_brief_corrections, "--max-tokens", "2000")
    assert text.count(HEAD) == 1
    assert all(f"- rule number {i} " in text for i in range(12))

def test_inline_packet_has_corrections(repo_brief_corrections):
    put(repo_brief_corrections)
    text = inline(repo_brief_corrections)
    assert HEAD in text and "- Use uv, never pip" in text

def test_brief_and_packet_without_the_file_are_unchanged(world, repo_brief_corrections, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(corrections, "section", lambda root: None)
        b_none = brief(world)
        p_none = packet(repo_brief_corrections)
    assert HEAD not in b_none and HEAD not in p_none
    assert brief(world) == b_none and packet(repo_brief_corrections) == p_none

def test_a_corrections_error_changes_nothing(world, repo_brief_corrections, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(corrections, "section", lambda root: None)
        b_none, p_none = brief(world), packet(repo_brief_corrections)

    def boom(root):
        raise RuntimeError("nope")
    monkeypatch.setattr(corrections, "section", boom)
    assert brief(world) == b_none
    assert packet(repo_brief_corrections) == p_none


# ---- test_build_prime_both_tiers_735
# build_prime writes the haiku prime next to the main one when the plan has a haiku task (#735).
PLAN = """# Plan
**Goal:** g
**Spec:** s

Global constraints:
- c

### T1 one · Complexity 2 · Est. context 26k
**Owns:** a.py
**Components:** 1
**Model:** haiku
**Produces:** a.f() -> int

### T2 two · Complexity 2 · Est. context 26k
**Owns:** b.py
**Model:** sonnet
**Consumes:** `a.f()`
"""

def setup(tmp_path, monkeypatch, tiers=None):
    plan = tmp_path / "plan.md"
    plan.write_text(PLAN, encoding="utf-8")
    t = {"T1": "haiku", "T2": "sonnet"} if tiers is None else tiers
    monkeypatch.setattr(routing, "read_tiers", lambda _p: t)
    return plan

def run_build_prime_both_tiers_735(plan, out, capsys, *extra):
    code = build_prime.main(["--plan", str(plan), "--out", str(out), *extra])
    return code, capsys.readouterr().out.splitlines()

def test_plain_build_writes_the_haiku_prime_too(tmp_path, monkeypatch, capsys):
    plan = setup(tmp_path, monkeypatch)
    out = tmp_path / ".superlite" / "prime.md"
    code, lines = run_build_prime_both_tiers_735(plan, out, capsys)
    assert code == 0 and out.is_file() and (out.parent / "prime-haiku.md").is_file()
    assert len(lines) == 2 and lines[1].endswith(" prime-haiku.md")
    data = (out.parent / "prime-haiku.md").read_bytes()
    assert lines[1] == f"{hashlib.sha256(data).hexdigest()} {len(data)} prime-haiku.md"

def test_haiku_prime_bytes_match_tier_haiku(tmp_path, monkeypatch, capsys):
    plan = setup(tmp_path, monkeypatch)
    out = tmp_path / "a" / "prime.md"
    run_build_prime_both_tiers_735(plan, out, capsys)
    other = tmp_path / "b" / "prime.md"
    assert run_build_prime_both_tiers_735(plan, other, capsys, "--tier", "haiku")[0] == 0
    assert (out.parent / "prime-haiku.md").read_bytes() == other.read_bytes()

def test_no_haiku_task_writes_no_haiku_prime(tmp_path, monkeypatch, capsys):
    plan = setup(tmp_path, monkeypatch, {"T1": "sonnet", "T2": "sonnet"})
    out = tmp_path / "a" / "prime.md"
    code, lines = run_build_prime_both_tiers_735(plan, out, capsys)
    assert code == 0 and len(lines) == 1 and not (out.parent / "prime-haiku.md").exists()

def test_existing_haiku_prime_left_alone_without_haiku_task(tmp_path, monkeypatch, capsys):
    plan = setup(tmp_path, monkeypatch, {"T1": "sonnet", "T2": "sonnet"})
    out = tmp_path / "a" / "prime.md"
    out.parent.mkdir()
    (out.parent / "prime-haiku.md").write_text("old", encoding="utf-8")
    run_build_prime_both_tiers_735(plan, out, capsys)
    assert (out.parent / "prime-haiku.md").read_text(encoding="utf-8") == "old"

def test_haiku_prime_over_cap_writes_neither(tmp_path, monkeypatch, capsys):
    plan = setup(tmp_path, monkeypatch)
    a = tmp_path / "x" / "prime.md"
    run_build_prime_both_tiers_735(plan, a, capsys)
    big, small = sorted([a.stat().st_size, (a.parent / "prime-haiku.md").stat().st_size])
    out = tmp_path / "y" / "prime.md"
    with pytest.raises(SystemExit) as e:
        run_build_prime_both_tiers_735(plan, out, capsys, "--max-bytes", str((big + small) // 2))
    assert e.value.code == 1 and not out.exists() and not (out.parent / "prime-haiku.md").exists()

def test_tier_haiku_unchanged(tmp_path, monkeypatch, capsys):
    plan = setup(tmp_path, monkeypatch)
    out = tmp_path / "z" / "prime.md"
    code, lines = run_build_prime_both_tiers_735(plan, out, capsys, "--tier", "haiku")
    assert code == 0 and len(lines) == 1
    assert out.is_file() and not (out.parent / "prime-haiku.md").exists()

def test_plan_without_taskgraph_builds_only_the_main_prime(tmp_path, capsys):
    plan = tmp_path / "plan.md"
    plan.write_text(PLAN, encoding="utf-8")
    out = tmp_path / "a" / "prime.md"
    code, lines = run_build_prime_both_tiers_735(plan, out, capsys)
    assert code == 0 and len(lines) == 1 and out.is_file()
    assert not (out.parent / "prime-haiku.md").exists()


# ---- test_slim_prime
# Slim Sonnet prime (rules, plan header, constraints, stable tasks' interfaces) and the `sl task` lookup.
BUILD_PRIME = "build_prime"

TASK = "task"

ROUTING_JSON = SCRIPTS_brief_corrections.parent / "config" / "routing.json"

HEADER = ("# Fixture Plan (alpha + beta)\n**Goal:** build alpha and beta.\n**Architecture:** two packages, no shared code.\n"
          "**Tech stack:** Go 1.22, make.\n**Spec:** SPEC.md\n**Target-min:** 11\n")

CONSTRAINTS = "## Global constraints\n- Never import across packages.\n- Numbers are always float64.\n"

def task(n, title, produces, consumes=None, body=None, example=None):
    lines = [f"### T{n} {title} · Complexity 3 · Est. context 30k", f"**Owns:** pkg/t{n}.go, pkg/t{n}_test.go", "**Est. time:** 2 min",
             f"**Produces:** {produces}"]
    if consumes:
        lines.append(f"**Consumes:** {consumes}")
    if example:
        lines.append(f"e.g. {example}")
    lines.append(body or f"BODY-OF-T{n}: long implementation notes that only the task itself needs.")
    return "\n".join(lines) + "\n\n"

def make(tmp_path, stable=("T1", "T2", "T3"), body4="BODY-OF-T4 unstable."):
    """T1, T2 produce; T3 consumes both (stable); T4 consumes T3 and is a FIX task (not in stable.json)."""
    text = (HEADER + "\n" + CONSTRAINTS + "\n## Main diagram\n```mermaid\nflowchart LR\n  %% taskgraph\n  T1 --> T3\n  T2 --> T3\n  T3 --> T4\n```\n\n"
            "## Tasks\n\n"
            + task(1, "parse", "alpha.Parse(text string) (Doc, error)", example="alpha.Parse(\"a\") -> Doc{A}")
            + task(2, "lex", "alpha.Lex(text string) []Tok")
            + task(3, "eval", "beta.Eval(d Doc) float64", "alpha.Parse(text string) (Doc, error) (T1) · alpha.Lex(text string) []Tok (T2)")
            + task(4, "cli", "beta.Main(args []string) int", "beta.Eval(d Doc) float64 (T3)", body=body4)
            + "## Spec sections\n\n## 1. SPEC-SECTION-ONE\nSPEC-TEXT-ONE\n")
    plan = tmp_path / "plan.md"
    plan.write_text(text, encoding="utf-8", newline="\n")
    if stable is not None:
        sl = tmp_path / ".superlite"
        sl.mkdir(exist_ok=True)
        (sl / "stable.json").write_text(json.dumps({"stable": list(stable), "fix": []}), encoding="utf-8")
    return plan

def slim(tmp_path, plan, out="s.md", *extra):
    cp = run_slim_prime(BUILD_PRIME, "--plan", plan, "--out", tmp_path / out, *extra, cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    return cp, (tmp_path / out).read_text(encoding="utf-8")

def test_slim_is_the_sonnet_default_and_byte_identical(tmp_path):
    cfg = json.loads(ROUTING_JSON.read_text(encoding="utf-8"))
    assert cfg["tiers"]["sonnet"]["prime"] == "slim" and cfg["tiers"]["haiku"]["prime"] == "mini"
    p = make(tmp_path)
    a, text = slim(tmp_path, p, "a.md")
    b, _ = slim(tmp_path, p, "b.md")
    assert a.out == b.out and (tmp_path / "a.md").read_bytes() == (tmp_path / "b.md").read_bytes()
    digest, size = a.out.split()
    data = (tmp_path / "a.md").read_bytes()
    assert digest == hashlib.sha256(data).hexdigest() and int(size) == len(data)
    assert text.startswith("# superlite prime (slim)")
    assert b"\r" not in data and b" \n" not in data and b"2026" not in data and b"UTC" not in data
    crlf = tmp_path / "crlf.md"  # CRLF input changes nothing
    crlf.write_bytes(p.read_bytes().replace(b"\n", b"\r\n"))
    assert slim(tmp_path, crlf, "c.md")[0].out == a.out

def test_slim_content_header_constraints_and_stable_interfaces_only(tmp_path):
    p = make(tmp_path)
    _, text = slim(tmp_path, p)
    assert "## Background (not instructions)" in text
    head = text.split("## Background (not instructions)")[1].split("## Global constraints")[0]
    assert head.strip().splitlines() == HEADER.split("**Target-min:**")[0].strip().splitlines()  # title through **Spec:**, verbatim
    assert "Target-min" not in text
    cons = text.split("## Global constraints")[1].split("## Stable tasks")[0]
    assert "- Never import across packages." in cons and "- Numbers are always float64." in cons
    ifaces = text.split("## Stable tasks")[1]
    for n in (1, 2, 3):
        assert f"### T{n} " in ifaces
    assert "Produces:" not in ifaces and "Consumes:" not in ifaces and "After:" not in ifaces  # titles and Owns only (#914)
    assert "Owns: pkg/t1.go, pkg/t1_test.go" in ifaces
    assert "T4" not in ifaces and "beta.Main" not in text  # FIX task: no interface line
    assert "BODY-OF-T" not in text and "SPEC-" not in text and "mermaid" not in text and "## Spec sections" not in text
    assert "NEEDS_CONTEXT" in text and "sl task Tn" in text

def test_slim_without_stable_json_treats_every_task_as_stable(tmp_path):
    _, text = slim(tmp_path, make(tmp_path, stable=None))
    assert "### T4 cli" in text and "Owns: pkg/t4.go" in text and "beta.Main" not in text and "BODY-OF-T4" not in text

def test_slim_ignores_a_later_patch_of_a_fix_task(tmp_path):
    a = slim(tmp_path, make(tmp_path, body4="first draft"), "a.md")[1]
    b = slim(tmp_path, make(tmp_path, body4="patched later, much longer " * 20), "b.md")[1]
    assert a == b  # nothing a FIX task's patch touches is in the prime

def test_slim_is_far_smaller_than_the_full_prime_and_full_stays_selectable(tmp_path):
    p = make(tmp_path)
    spec = tmp_path / "SPEC.md"
    spec.write_text("# Spec\n## 1. a\n" + "word " * 3000 + "\n", encoding="utf-8")
    cp, text = slim(tmp_path, p, "s.md")
    full = run_slim_prime(BUILD_PRIME, "--plan", p, "--spec", spec, "--sections", "1", "--prime", "full", "--out", tmp_path / "f.md", cwd=tmp_path)
    assert full.returncode == 0, full.both
    ftxt = (tmp_path / "f.md").read_text(encoding="utf-8")
    assert "## Plan" in ftxt and "BODY-OF-T4" in ftxt and "## Spec sections" in ftxt and "word word" in ftxt
    assert int(cp.out.split()[1]) < int(full.out.split()[1]) / 3
    mini = run_slim_prime(BUILD_PRIME, "--plan", p, "--tier", "haiku", "--out", tmp_path / "m.md", cwd=tmp_path)
    assert mini.returncode == 0 and (tmp_path / "m.md").read_text(encoding="utf-8").startswith("# superlite prime (mini)")

def test_prime_override_config_and_bad_plan(tmp_path):
    p = make(tmp_path)
    cp = run_slim_prime(BUILD_PRIME, "--plan", p, "--prime", "mini", "--tier", "sonnet", "--out", tmp_path / "x.md", cwd=tmp_path)
    assert cp.returncode == 0 and (tmp_path / "x.md").read_text(encoding="utf-8").startswith("# superlite prime (mini)")
    bad = run_slim_prime(BUILD_PRIME, "--plan", tmp_path / "nope.md", "--out", tmp_path / "y.md", cwd=tmp_path)
    assert bad.returncode == 2 and "not found" in bad.err and not (tmp_path / "y.md").exists()

# ----------------------------------------------------------------- sl task
def test_task_prints_the_block_and_the_produces_of_what_it_consumes(tmp_path):
    p = make(tmp_path)
    cp = run_slim_prime(TASK, "T3", "--plan", p, cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    out = cp.out
    assert out.startswith("### T3 eval") and "BODY-OF-T3" in out
    consumed = out.split("## Consumed interfaces")[1]
    assert "### T1 parse" in consumed and "### T2 lex" in consumed
    assert "Produces: alpha.Parse(text string) (Doc, error)" in consumed and "e.g.: alpha.Parse(\"a\") -> Doc{A}" in consumed
    assert "BODY-OF-T1" not in out and "BODY-OF-T4" not in out and "### T4" not in out
    assert run_slim_prime(TASK, "T3", "--plan", p, cwd=tmp_path).out == out  # deterministic

def test_task_reads_the_current_plan_not_a_snapshot(tmp_path):
    p = make(tmp_path)
    assert "BODY-OF-T4 unstable." in run_slim_prime(TASK, "T4", "--plan", p, cwd=tmp_path).out
    p.write_text(p.read_text(encoding="utf-8").replace("BODY-OF-T4 unstable.", "PATCHED-T4 body."), encoding="utf-8")
    out = run_slim_prime(TASK, "T4", "--plan", p, cwd=tmp_path).out
    assert "PATCHED-T4 body." in out and "BODY-OF-T4 unstable." not in out
    assert "### T3 eval" in out.split("## Consumed interfaces")[1]

def test_task_without_consumes_and_errors(tmp_path):
    p = make(tmp_path)
    out = run_slim_prime(TASK, "T1", "--plan", p, cwd=tmp_path).out
    assert "Consumed interfaces" not in out and "BODY-OF-T1" in out
    bad = run_slim_prime(TASK, "T9", "--plan", p, cwd=tmp_path)
    assert bad.returncode == 2 and "no task T9" in bad.err
    assert run_slim_prime(TASK, "T1", "--plan", tmp_path / "nope.md", cwd=tmp_path).returncode == 2

def test_task_default_plan_comes_from_the_pool(tmp_path):
    p = make(tmp_path)
    (tmp_path / ".superlite" / "pool.json").write_text(json.dumps({"plan": str(p), "agents": []}), encoding="utf-8")
    cp = run_slim_prime(TASK, "T2", cwd=tmp_path)
    assert cp.returncode == 0 and "BODY-OF-T2" in cp.out

def test_sl_launcher_knows_task():
    import subprocess
    out = subprocess.run(["bash", str(SCRIPTS_brief_corrections / "sl"), "version"], capture_output=True, text=True, timeout=60).stdout
    assert " task " in out.splitlines()[-1] + " " and (ROOT_plan_tools / "src" / "superlite" / "workflow" / "task.py").is_file()

def test_slim_omits_plan_body(tmp_path):
    _, text = slim(tmp_path, make(tmp_path))
    assert "BODY-OF-T1" not in text and "long implementation notes" not in text

def test_slim_is_byte_stable(tmp_path):
    p = make(tmp_path)
    slim(tmp_path, p, "a.md")
    slim(tmp_path, p, "b.md")
    assert (tmp_path / "a.md").read_bytes() == (tmp_path / "b.md").read_bytes()

def test_task_reads_current_plan(tmp_path):
    p = make(tmp_path)
    before = run_slim_prime(TASK, "T1", "--plan", p, cwd=tmp_path).out
    p.write_text(p.read_text(encoding="utf-8").replace("BODY-OF-T1", "EDITED-T1"), encoding="utf-8")
    after = run_slim_prime(TASK, "T1", "--plan", p, cwd=tmp_path).out
    assert before != after and "EDITED-T1" in after

def test_task_unknown_exits_2(tmp_path):
    cp = run_slim_prime(TASK, "T99", "--plan", make(tmp_path), cwd=tmp_path)
    assert cp.returncode == 2 and "T1" in cp.err and "T4" in cp.err

def test_full_override(tmp_path):
    p = make(tmp_path)
    spec = tmp_path / "SPEC.md"
    spec.write_text("# Spec\n## 1. a\nSPEC-TEXT-ONE\n", encoding="utf-8")
    cp = run_slim_prime(BUILD_PRIME, "--plan", p, "--spec", spec, "--sections", "1", "--prime", "full", "--out", tmp_path / "f.md", cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    t = (tmp_path / "f.md").read_text(encoding="utf-8")
    assert "BODY-OF-T1" in t and "SPEC-TEXT-ONE" in t


# ---- test_build_prime_launch_601
# The prime's `## Running the app` section: the run root's `launch` map from .superlite/test-cmd.json (#601).
NOTE = 'test-cmd.json "launch" must map each platform to {"worker": true|false, "data": "...", "why": "..."}; ignored'

WHY_build_prime_launch_601 = "the Debug app shares bundle id, container and Keychain with the installed app"

def cfg(tmp_path, launch=None, **extra):
    d = {"language": "go", "test": "make test", **extra}
    if launch is not None:
        d["launch"] = launch
    (tmp_path / ".superlite").mkdir(exist_ok=True)
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(d), encoding="utf-8")

def section(text):
    return text.split("## Running the app")[1].split("\n## ")[0]

def lines(text):
    return [ln for ln in section(text).splitlines() if ln.startswith("- ")]

def test_slim_prime_lists_launch_platforms(tmp_path):
    cfg(tmp_path, {"ios": {"worker": True, "data": "-demo: demo account, 3 lists"},
                   "macos": {"worker": False, "why": WHY_build_prime_launch_601, "data": "SwiftUI previews only"}})
    _, text = slim(tmp_path, make(tmp_path))
    assert text.index("## Global constraints") < text.index("## Running the app") < text.index("## Stable tasks")
    assert lines(text) == ["- ios: a worker may launch it; data: -demo: demo account, 3 lists",
                           f"- macos: no worker launch ({WHY_build_prime_launch_601}); data: SwiftUI previews only"]

def test_full_prime_has_launch_section_before_plan(tmp_path):
    cfg(tmp_path, {"ios": {"worker": True}})
    _, text = slim(tmp_path, make(tmp_path), "f.md", "--prime", "full")
    assert text.index("Rules:") < text.index("## Running the app") < text.index("## Plan")

def test_no_launch_entry_leaves_prime_unchanged(tmp_path):
    p = make(tmp_path)
    _, base = slim(tmp_path, p, "a.md")
    cfg(tmp_path)
    _, with_cfg = slim(tmp_path, p, "b.md")
    assert base.encode() == with_cfg.encode() and "## Running the app" not in with_cfg
    assert (tmp_path / "a.md").read_bytes() == (tmp_path / "b.md").read_bytes()

def test_worker_missing_says_not_recorded(tmp_path):
    cfg(tmp_path, {"web": {"data": "seeded db"}})
    assert lines(slim(tmp_path, make(tmp_path))[1]) == ["- web: worker launch not recorded; data: seeded db"]
    cfg(tmp_path, {"web": {"worker": False}})
    assert lines(slim(tmp_path, make(tmp_path), "b.md")[1]) == ["- web: no worker launch"]

def test_string_platform_value_verbatim(tmp_path):
    cfg(tmp_path, {"web": "npm run dev on a free port; SEED=1 seeds 3 users"})
    assert lines(slim(tmp_path, make(tmp_path))[1]) == ["- web: npm run dev on a free port; SEED=1 seeds 3 users"]

def test_main_checkout_launch_used_from_worktree(tmp_path):
    main = tmp_path / "main"
    main.mkdir()
    g = lambda *a, cwd=main: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)  # noqa: E731
    g("init", "-q")
    g("commit", "-q", "--allow-empty", "-m", "init")
    cfg(main, {"ios": {"worker": True, "data": "demo"}})
    wt = tmp_path / "wt"
    g("worktree", "add", "-q", str(wt), "-b", "feat")
    assert not (wt / ".superlite" / "test-cmd.json").exists()
    _, text = slim(wt, make(wt))
    assert lines(text) == ["- ios: a worker may launch it; data: demo"]

def test_mini_prime_has_no_launch_section(tmp_path):
    cfg(tmp_path, {"ios": {"worker": True}})
    _, text = slim(tmp_path, make(tmp_path), "m.md", "--tier", "haiku")
    assert "## Running the app" not in text
    assert "## Running the app" not in (tmp_path / "m.md").read_text(encoding="utf-8")

def test_launch_not_object_ignored_with_note(tmp_path, capsys):
    cfg(tmp_path, ["ios"])
    assert build_prime.launch_section(tmp_path) == ""
    assert capsys.readouterr().err.strip() == NOTE

def test_platform_value_list_skipped(tmp_path, capsys):
    cfg(tmp_path, {"ios": ["x"], "web": "npm run dev"})
    out = build_prime.launch_section(tmp_path)
    assert [ln for ln in out.splitlines() if ln.startswith("- ")] == ["- web: npm run dev"]
    assert capsys.readouterr().err.count(NOTE) == 1

def test_multiline_data_collapsed(tmp_path):
    cfg(tmp_path, {"web": {"worker": True, "data": "a\n  b"}})
    assert "- web: a worker may launch it; data: a b" in build_prime.launch_section(tmp_path)

def test_user_entry_launch_ignored(tmp_path, monkeypatch):
    user = tmp_path / "user.json"
    user.write_text(json.dumps({"go": {"test": "make test", "launch": {"ios": {"worker": True}}},
                                "test": "make test", "launch": {"ios": {"worker": True}}}), encoding="utf-8")
    monkeypatch.setenv("SUPERLITE_USER_TEST_CMD", str(user))
    (tmp_path / "go.mod").write_text("module x\n", encoding="utf-8")
    assert build_prime.launch_section(tmp_path) == ""

def test_non_ascii_kept(tmp_path):
    cfg(tmp_path, {"web": {"worker": True, "data": "Größe ✓"}})
    _, text = slim(tmp_path, make(tmp_path))
    assert "data: Größe ✓" in text
    assert "Größe ✓".encode("utf-8") in (tmp_path / "s.md").read_bytes()


# ---- test_build_prime_mini
# Mini (haiku) prime: whole plan lines, the Global constraints bullets, balanced backticks.
ROOT_build_prime_mini = Path(__file__).resolve().parents[2]

SCRIPTS_build_prime_mini = ROOT_build_prime_mini / "skills" / "subagent-driven-development" / "scripts"

REAL = FIXTURES / "plans" / "2026-10-27-field-report-fixes.md"

PLAN_build_prime_mini = """# Plan
**Goal:** g
**Tech stack:** Python 3

Global constraints:
- first bullet `a`
- second bullet
  continued

```mermaid
flowchart LR
  T1 --> T2
  %% taskgraph
  T1 --> T2
```

## Section A

### T1 finish: group open incidents · Complexity 2 · Est. context 26k
**Owns:** a.py, tests/test_a.py
**Components:** 1
**Model:** haiku
**Consumes:** existing `finish.open_incidents(path)`
**Produces:** finish.group_incidents(incidents: list[dict], limit: int = 15) -> list[str]
e.g. `group_incidents([])` -> `[]`
**Steps:** 1 failing tests

### T2 other · Complexity 2 · Est. context 26k
**Owns:** b.py
**Model:** sonnet
**Consumes:** `finish.group_incidents(incidents)`
"""

def mini(tmp_path, text=PLAN_build_prime_mini, monkeypatch=None):
    from superlite.workflow import build_prime
    from superlite.orchestrator import routing
    plan = tmp_path / "plan.md"
    plan.write_text(text, encoding="utf-8")
    ids = [t.id for t in plan_tools.Plan.load(str(plan)).tasks]
    routing_read = lambda _p: {i: "haiku" for i in ids}  # noqa: E731
    old = routing.read_tiers
    routing.read_tiers = routing_read
    try:
        return build_prime.build_mini(str(plan), "haiku").decode("utf-8")
    finally:
        routing.read_tiers = old

def test_constraints_bullets_after_label_kept(tmp_path):
    lines = wave0.constraint_lines(plan_tools.Plan.load(str(_write(tmp_path))))
    assert "- first bullet `a`" in lines and "- second bullet" in lines
    assert "Global constraints:" in lines

def _write(tmp_path):
    p = tmp_path / "plan.md"
    p.write_text(PLAN_build_prime_mini, encoding="utf-8")
    return p

def test_backticks_balanced_in_interfaces(tmp_path):
    text = mini(tmp_path)
    assert "Consumes: existing `finish.open_incidents(path)`" in text
    for ln in text.split("## Interfaces your tasks touch")[1].split("\n"):
        assert ln.count("`") % 2 == 0, ln
    for ln in text.split("```yaml")[1].split("```")[0].split("\n"):
        assert ln.replace("\\`", "").count("`") % 2 == 0, ln

def test_constraints_section_holds_bullets(tmp_path):
    sec = mini(tmp_path).split("## Constraints")[1].split("## Stub spec")[0]
    assert "- first bullet `a`" in sec

@pytest.mark.skipif(not REAL.exists(), reason="this run's plan is absent")
def test_no_line_cut_mid_word(tmp_path):
    plan_lines = set(l.strip() for l in REAL.read_text(encoding="utf-8").split("\n"))
    text = mini(tmp_path, REAL.read_text(encoding="utf-8"))
    iface = text.split("## Interfaces your tasks touch")[1]
    for ln in iface.strip().split("\n"):
        if ln.startswith("###") or not ln.strip():
            continue
        label, _, body = ln.partition(": ")
        assert label in ("Owns", "Produces", "Consumes"), ln
        assert any(body in pl for pl in plan_lines), ln
        assert ln.count("`") % 2 == 0, ln
    assert "one docs ta\n" not in text
    sec = text.split("## Constraints")[1].split("## Stub spec")[0]
    assert sec.count("\n- ") >= 5

def test_mini_prime_still_small(tmp_path):
    tasks = "".join(PLAN_build_prime_mini.split("## Section A")[1].replace("T1", f"T{i}") for i in range(1, 9))
    text = mini(tmp_path, PLAN_build_prime_mini.split("## Section A")[0] + "## Section A" + tasks)
    assert len(text.encode()) < 8192


# ---- test_build_prime_plan_folder_1116
@pytest.fixture
def env(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    (proj / ".git").mkdir(parents=True)
    plan = make_plan(proj, [{"id": "T1", "owns": "src/a.py"}])
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)
    monkeypatch.chdir(elsewhere)
    return tmp_path, proj, plan, elsewhere

def test_default_out_is_the_plan_folder_not_the_cwd(env):
    tmp, proj, plan, elsewhere = env
    assert build_prime.main(["--plan", str(plan)]) == 0
    assert (proj / ".superlite" / "prime.md").is_file()
    assert not (elsewhere / ".superlite").exists()

def test_explicit_out_still_wins(env):
    tmp, proj, plan, elsewhere = env
    out = tmp / "x" / "prime.md"
    assert build_prime.main(["--plan", str(plan), "--out", str(out)]) == 0
    assert out.is_file()
    assert not (proj / ".superlite" / "prime.md").exists()

def test_haiku_default_goes_to_the_plan_folder(env):
    tmp, proj, plan, elsewhere = env
    assert build_prime.main(["--plan", str(plan), "--tier", "haiku"]) == 0
    assert (proj / ".superlite" / "prime-haiku.md").is_file()
    assert not (elsewhere / ".superlite").exists()

def test_run_folder_plan_writes_into_that_folder(env):
    tmp, proj, plan, elsewhere = env
    sd = proj / ".superlite"
    sd.mkdir(exist_ok=True)
    (sd / "stable.json").write_text(json.dumps({"plan": str(plan.resolve())}))
    assert build_prime.main(["--plan", str(sd)]) == 0
    assert (sd / "prime.md").is_file()


# ---- test_build_prime_previews_910
# #910: the prime's `Previews:` line for a linked worktree whose workers get the xcode server.
def LINE(m):
    return (f"- Previews: RenderPreview cannot show this run's views: it renders the workspace Xcode has open, the main checkout {m}, "
            "not this linked worktree. Never list or run it as a step and never report a preview as unrendered; "
            "the checker renders this run's previews into .superlite/render/ (plan section Running-app checks, reach: preview).")

def cfg_build_prime_previews_910(tmp_path, **d):
    (tmp_path / ".superlite").mkdir(exist_ok=True)
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(d), encoding="utf-8")

def fake_on(monkeypatch):
    monkeypatch.setattr(workflow_previews, "worktree_previews", lambda p: Path("/w/main"))

def after_fg(text):
    lines = text.splitlines()
    return lines, [i for i, x in enumerate(lines) if x.startswith("- Run the verify command")][0]

def test_preview_line_text(monkeypatch):
    fake_on(monkeypatch)
    assert build_prime.preview_line("/w/wt") == LINE("/w/main")
    monkeypatch.setattr(workflow_previews, "worktree_previews", lambda p: None)
    assert build_prime.preview_line("/w/wt") == ""

def test_line_follows_fg_in_every_kind(tmp_path, monkeypatch):
    fake_on(monkeypatch)
    cfg_build_prime_previews_910(tmp_path, language="python", test="pytest")
    p = make(tmp_path)
    monkeypatch.chdir(tmp_path)
    full = build_prime.build(str(p), None, None).decode()
    for text in (build_prime.build_slim(str(p)).decode(), full, mini(tmp_path)):
        lines, i = after_fg(text)
        assert lines.count(LINE("/w/main")) == 1
        assert lines[i + 1] == LINE("/w/main")

def test_after_verdict_line(tmp_path, monkeypatch):
    fake_on(monkeypatch)
    cfg_build_prime_previews_910(tmp_path, language="swift", test="maxapp test")
    lines, i = after_fg(build_prime.build_slim(str(make(tmp_path))).decode())
    assert lines[i + 1].startswith("- Verdict:") and lines[i + 2] == LINE("/w/main")

def test_main_checkout_prime_unchanged(tmp_path, monkeypatch):
    cfg_build_prime_previews_910(tmp_path, language="python", test="pytest")
    p = make(tmp_path)
    monkeypatch.setattr(workflow_previews, "worktree_previews", lambda q: None)
    a = build_prime.build_slim(str(p))
    monkeypatch.setattr(build_prime, "preview_line", lambda root: "")
    assert build_prime.build_slim(str(p)) == a and b"Previews:" not in a

def test_detector_error_adds_nothing(tmp_path, monkeypatch):
    def boom(p):
        raise RuntimeError("x")
    monkeypatch.setattr(workflow_previews, "worktree_previews", boom)
    assert build_prime.preview_line("/w/wt") == ""
    out = build_prime.build_slim(str(make(tmp_path))).decode()
    assert "Previews:" not in out and "# superlite prime" in out


# ---- test_build_prime_read_first_604
# The prime's `## Read first` section: a plan header line and test-cmd.json `read_first` (#604).
LEAD = "## Read first\n\nRead each of these files in full before your first task; they are not in this prime.\n\n"

def cfg_build_prime_read_first_604(root, **extra):
    (root / ".superlite").mkdir(exist_ok=True)
    (root / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "go", "test": "make test", **extra}), encoding="utf-8")

def home(monkeypatch, tmp_path):
    h = tmp_path / "home"
    (h / "notes").mkdir(parents=True)
    (h / "notes" / "x.md").write_text("x", encoding="utf-8")
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("USERPROFILE", str(h))
    return h

def touch(root, *names):
    for n in names:
        (root / n).parent.mkdir(parents=True, exist_ok=True)
        (root / n).write_text("x", encoding="utf-8")

def test_read_first_header_and_test_cmd(tmp_path, monkeypatch, capsys):
    h = home(monkeypatch, tmp_path)
    touch(tmp_path, "docs/ui-guide.md", "docs/style.md")
    cfg_build_prime_read_first_604(tmp_path, read_first=["docs/style.md", "docs/ui-guide.md"])
    plan = "# T\n**Read first:** docs/ui-guide.md, `~/notes/x.md`\n**Spec:** s\n\n## Tasks\n"
    got = build_prime.read_first_section(plan, tmp_path)
    r = tmp_path.as_posix()
    assert got == LEAD + f"- {r}/docs/ui-guide.md\n- {Path('~/notes/x.md').expanduser()}\n- {r}/docs/style.md"
    assert got.startswith("## Read first") and capsys.readouterr().err == ""

def test_read_first_none_is_empty(tmp_path):
    cfg_build_prime_read_first_604(tmp_path)
    assert build_prime.read_first_section("# T\n**Spec:** s\n", tmp_path) == ""

def test_read_first_bad_type_warns(tmp_path, capsys):
    cfg_build_prime_read_first_604(tmp_path, read_first="docs/a.md")
    assert build_prime.read_first_section("# T\n", tmp_path) == ""
    assert 'test-cmd.json "read_first" must be a list of paths; ignored' in capsys.readouterr().err

def test_read_first_missing_file_listed_with_warning(tmp_path, capsys):
    got = build_prime.read_first_section("# T\n**Read first:** docs/gone.md\n", tmp_path)
    p = f"{tmp_path.as_posix()}/docs/gone.md"
    assert got.endswith(f"- {p}")
    assert f"build_prime: read first: {p} not found" in capsys.readouterr().err

def test_read_first_only_in_header_block(tmp_path):
    plan = "# T\n**Spec:** s\n\n## Tasks\n**Read first:** docs/a.md\n"
    assert build_prime.read_first_section(plan, tmp_path) == ""

def _plans(tmp_path):
    p = make(tmp_path)
    p.write_text(p.read_text(encoding="utf-8").replace("**Spec:** SPEC.md\n", "**Spec:** SPEC.md\n**Read first:** docs/guide.md\n", 1), encoding="utf-8")
    return p

def _kinds(plan):
    from superlite.orchestrator import routing
    old = routing.read_tiers
    routing.read_tiers = lambda _p: {t: "haiku" for t in ("T1", "T2", "T3", "T4")}
    try:
        return [build_prime.build_slim(str(plan)), build_prime.build(str(plan), None, []), build_prime.build_mini(str(plan), "haiku")]
    finally:
        routing.read_tiers = old

def test_slim_full_and_mini_carry_section(tmp_path):
    plan = _plans(tmp_path)
    for data in _kinds(plan):
        text = data.decode("utf-8")
        assert text.count("## Read first") == 1
        assert text.index("Rules:") < text.index("## Read first") < text.index("docs/guide.md")
        nxt = [text.find(h) for h in ("## Background", "## Plan", "## Constraints")]
        assert text.index("## Read first") < min(i for i in nxt if i >= 0)

def test_prime_without_read_first_unchanged(tmp_path):
    for data in _kinds(make(tmp_path)):
        assert b"## Read first" not in data


# ---- test_build_prime_read_first_notes_1300
# A `**Read first:**` entry may end in a `(note)` that stays with its path as a hint (#1300).
WP = Path(__file__).resolve().parents[2] / "skills" / "writing-plans" / "SKILL.md"

def section_build_prime_read_first_notes_1300(root, line):
    return build_prime.read_first_section(f"# T\n**Read first:** {line}\n**Spec:** s\n", root)

def listed(root, *entries):
    return LEAD + "\n".join(f"- {root.as_posix()}/{e}" for e in entries)

def test_comma_inside_parens_not_split(tmp_path, capsys):
    touch(tmp_path, "AGENTS.md", "spec.md")
    got = section_build_prime_read_first_notes_1300(tmp_path, "AGENTS.md (rules 1 to 9), spec.md (sections 4 to 6, 9, 10)")
    assert got == listed(tmp_path, "AGENTS.md (rules 1 to 9)", "spec.md (sections 4 to 6, 9, 10)")
    assert capsys.readouterr().err == ""

def test_backticked_path_with_note(tmp_path, capsys):
    touch(tmp_path, "AGENTS.md")
    assert section_build_prime_read_first_notes_1300(tmp_path, "`AGENTS.md` (rules 1 to 9)") == listed(tmp_path, "AGENTS.md (rules 1 to 9)")
    assert capsys.readouterr().err == ""

def test_file_name_with_parens_kept(tmp_path, capsys):
    touch(tmp_path, "notes (draft).md", "notes (old)")
    got = section_build_prime_read_first_notes_1300(tmp_path, "notes (draft).md, notes (old)")
    assert got == listed(tmp_path, "notes (draft).md", "notes (old)")
    assert capsys.readouterr().err == ""

def test_missing_path_with_note_warns_path(tmp_path, capsys):
    assert section_build_prime_read_first_notes_1300(tmp_path, "gone.md (x)") == listed(tmp_path, "gone.md (x)")
    assert capsys.readouterr().err == f"build_prime: read first: {tmp_path.as_posix()}/gone.md not found\n"

def test_plain_entries_unchanged(tmp_path, capsys):
    touch(tmp_path, "AGENTS.md", "spec.md")
    assert section_build_prime_read_first_notes_1300(tmp_path, "AGENTS.md, spec.md") == listed(tmp_path, "AGENTS.md", "spec.md")
    assert capsys.readouterr().err == ""

def test_duplicate_path_first_note_wins(tmp_path):
    touch(tmp_path, "AGENTS.md")
    assert section_build_prime_read_first_notes_1300(tmp_path, "AGENTS.md (one), AGENTS.md (two)") == listed(tmp_path, "AGENTS.md (one)")

def test_later_note_fills_a_plain_duplicate(tmp_path):
    touch(tmp_path, "AGENTS.md")
    assert section_build_prime_read_first_notes_1300(tmp_path, "AGENTS.md, AGENTS.md (two)") == listed(tmp_path, "AGENTS.md (two)")

def test_nested_parens_note(tmp_path):
    touch(tmp_path, "AGENTS.md")
    assert section_build_prime_read_first_notes_1300(tmp_path, "AGENTS.md (see (x), y)") == listed(tmp_path, "AGENTS.md (see (x), y)")

def test_long_note_does_not_break_the_stat(tmp_path, capsys):
    touch(tmp_path, "AGENTS.md")
    note = "n" * 400
    assert section_build_prime_read_first_notes_1300(tmp_path, f"AGENTS.md ({note})") == listed(tmp_path, f"AGENTS.md ({note})")
    assert capsys.readouterr().err == ""

def test_testcmd_read_first_note(tmp_path, capsys):
    touch(tmp_path, "AGENTS.md")
    cfg_build_prime_read_first_604(tmp_path, read_first=["AGENTS.md (rules 1 to 9)"])
    assert build_prime.read_first_section("# T\n", tmp_path) == listed(tmp_path, "AGENTS.md (rules 1 to 9)")
    assert capsys.readouterr().err == ""

def test_unbalanced_close_paren(tmp_path):
    assert build_prime.read_first_entries("a.md), spec.md") == ["a.md)", "spec.md"]
    assert section_build_prime_read_first_notes_1300(tmp_path, "a.md), spec.md") == listed(tmp_path, "a.md)", "spec.md")

def test_read_first_entries_examples():
    got = build_prime.read_first_entries("AGENTS.md (rules 1 to 9), spec.md (sections 4 to 6, 9, 10)")
    assert got == ["AGENTS.md (rules 1 to 9)", "spec.md (sections 4 to 6, 9, 10)"]
    assert build_prime.read_first_entries(" a.md, `b.md` ,") == ["a.md", "`b.md`"]

def test_split_note_examples(tmp_path):
    touch(tmp_path, "notes (draft).md")
    assert build_prime.split_note("AGENTS.md (rules 1 to 9)", tmp_path) == ("AGENTS.md", "rules 1 to 9")
    assert build_prime.split_note("notes (draft).md", tmp_path) == ("notes (draft).md", "")
    assert build_prime.split_note("`spec.md` (sections 4 to 6)", tmp_path) == ("spec.md", "sections 4 to 6")

def test_writing_plans_names_note():
    s = WP.read_text(encoding="utf-8")
    assert "A Read first entry may end in a `(note)` after its path; the prime lists the path with that note as a hint." in s
    assert len(s.encode("utf-8")) < 11960


# ---- test_build_prime_run_folder_508
@pytest.fixture
def proj(tmp_path, monkeypatch):
    p = tmp_path / "proj"
    (p / ".superlite").mkdir(parents=True)
    monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)
    monkeypatch.chdir(p)
    return p, p / ".superlite", make_plan(p, [{"id": "T1", "owns": "src/a.py"}])

def test_run_folder_uses_stable_plan(proj, tmp_path):
    p, sd, plan = proj
    (sd / "stable.json").write_text(json.dumps({"plan": str(plan.resolve())}))
    o1, o2 = tmp_path / "o1.md", tmp_path / "o2.md"
    assert build_prime.main(["--plan", str(sd), "--out", str(o1)]) == 0
    assert build_prime.main(["--plan", str(plan), "--out", str(o2)]) == 0
    assert o1.read_bytes() == o2.read_bytes()

def test_run_folder_uses_plan_md(proj, tmp_path):
    p, sd, plan = proj
    shutil.copy(plan, sd / "plan.md")
    o1 = tmp_path / "o1.md"
    assert build_prime.main(["--plan", str(sd), "--out", str(o1)]) == 0
    assert o1.is_file()

def test_run_folder_without_plan_exits_2(proj, tmp_path, capsys):
    p, sd, plan = proj
    o1 = tmp_path / "o1.md"
    with pytest.raises(SystemExit) as e:
        build_prime.main(["--plan", str(sd), "--out", str(o1)])
    assert e.value.code == 2
    assert (f"error: --plan {sd} is a run folder with no plan file (stable.json, pool.json or plan.md name none); "
            "pass the plan file") in capsys.readouterr().err
    assert not o1.exists()


# ---- test_build_prime_stub_root
# build_mini builds its stub spec with the plan's root, like the wave0 brief.
PLAN_build_prime_stub_root = """# Plan
**Goal:** g

Global constraints:
- c

### T1 one · Complexity 2 · Est. context 26k
**Owns:** pkg/a.py, pkg/b.py, tests/test_a.py
**Components:** 1
**Model:** haiku
**Produces:** pkg.a.f() -> int
**Steps:** 1 failing tests

### T2 two · Complexity 2 · Est. context 26k
**Owns:** c.py
**Model:** haiku
**Consumes:** `pkg.a.f()`
"""

def mini_build_prime_stub_root(tmp_path, existing, monkeypatch):
    plan = tmp_path / "plan.md"
    plan.write_text(PLAN_build_prime_stub_root, encoding="utf-8")
    for f in existing:
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text("", encoding="utf-8")
    monkeypatch.setattr(routing, "read_tiers", lambda _p: {"T1": "haiku", "T2": "haiku"})
    return str(plan), build_prime.build_mini(str(plan), "haiku").decode("utf-8")

def stub(text):
    return text.split("## Stub spec")[1].split("```yaml")[1].split("```")[0]

def test_mini_stub_spec_skips_existing_file(tmp_path, monkeypatch):
    _, text = mini_build_prime_stub_root(tmp_path, ["pkg/a.py"], monkeypatch)
    sec = text.split("## Stub spec")[1].split("## Interfaces")[0]
    assert "pkg/b.py" in sec
    assert "pkg/a.py" not in sec

def test_mini_stub_spec_drops_task_whose_files_exist(tmp_path, monkeypatch):
    _, text = mini_build_prime_stub_root(tmp_path, ["pkg/a.py", "pkg/b.py"], monkeypatch)
    assert "id: T1" not in text.split("## Stub spec")[1].split("## Interfaces")[0]

def test_mini_and_wave0_brief_same_stub_spec(tmp_path, monkeypatch):
    plan, text = mini_build_prime_stub_root(tmp_path, ["pkg/a.py"], monkeypatch)
    pl = plan_tools.Plan.load(plan)
    want = build_prime.normalize(wave0.stub_spec(pl, plan_tools.stable_root(plan)))
    assert stub(text).strip("\n") == want.strip("\n")


# ---- test_build_prime_verdict_627
# #627: the prime's `Verdict:` line for a Swift project.
LINE_build_prime_verdict_627 = ("- Verdict: sl run_tests runs the project's test command (maxapp test); a build pool may run it on another Mac. "
        "A product build, simulator or device run stays on this machine and is no proof unless your task names it.")

def cfg_build_prime_verdict_627(tmp_path, **d):
    (tmp_path / ".superlite").mkdir(exist_ok=True)
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(d), encoding="utf-8")

def test_swift_prime_has_verdict_line(tmp_path):
    cfg_build_prime_verdict_627(tmp_path, language="swift", test="maxapp test")
    p = make(tmp_path)
    for extra in ((), ("--prime", "full")):
        _, text = slim(tmp_path, p, "s.md", *extra)
        assert text.splitlines().count(LINE_build_prime_verdict_627) == 1
        lines = text.splitlines()
        assert lines[[i for i, x in enumerate(lines) if x.startswith("- Run the verify command")][0] + 1] == LINE_build_prime_verdict_627

def test_python_prime_has_none(tmp_path):
    cfg_build_prime_verdict_627(tmp_path, language="python", test="pytest")
    _, text = slim(tmp_path, make(tmp_path))
    assert "Verdict:" not in text

def test_resolve_error_adds_nothing(tmp_path):
    p = make(tmp_path)
    (tmp_path / "sitecustomize.py").write_text("", encoding="utf-8")
    from superlite.workflow import build_prime
    real = testcmd.resolve
    testcmd.resolve = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x"))
    try:
        out = build_prime.build_slim(p).decode()
    finally:
        testcmd.resolve = real
    assert "Verdict:" not in out and "# superlite prime" in out


# ---- test_build_report_name
# report.py: the build report is `<plan>.build-report.*`; a plan task's `<plan>.report.md` is never touched.
def test_stored_paths_names():
    assert report.stored_paths("docs/plans/x.md") == (Path("docs/plans/x.build-report.md"), Path("docs/plans/x.build-report.json"))
    assert report.legacy_paths("docs/plans/x.md") == (Path("docs/plans/x.report.md"), Path("docs/plans/x.report.json"))

def test_write_report_leaves_plan_task_report(tmp_path):
    p = mech_plan(tmp_path, 2)
    setup_run(tmp_path)
    keep = p.with_name("plan.report.md")
    keep.write_bytes(b"task review results\n")
    report.write_report(p, tmp_path / ".superlite")
    assert keep.read_bytes() == b"task review results\n"
    assert p.with_name("plan.build-report.md").is_file() and p.with_name("plan.build-report.json").is_file()
    assert (tmp_path / ".superlite" / "report.md").is_file()

def test_list_reads_legacy_and_new(tmp_path):
    (tmp_path / "old.report.json").write_text(json.dumps({"headline": {}}), encoding="utf-8")
    (tmp_path / "new.build-report.json").write_text(json.dumps({"headline": {}}), encoding="utf-8")
    lines = report.list_reports(tmp_path).strip().splitlines()
    assert len(lines) == 2
    assert sorted(ln.split("  ")[0] for ln in lines) == ["new", "old"]
    assert any(ln.startswith("new  ") for ln in lines) and any(ln.startswith("old  ") for ln in lines)

def test_show_reads_legacy(tmp_path):
    p = mech_plan(tmp_path, 2)
    setup_run(tmp_path)
    report.write_report(p, tmp_path / ".superlite")
    md, js = report.stored_paths(p)
    md.rename(tmp_path / "old.report.md")
    js.rename(tmp_path / "old.report.json")
    assert not report.show_report("old", tmp_path).startswith("report: no stored report")
    assert report.show_report("old", tmp_path, full=True) == (tmp_path / "old.report.md").read_text(encoding="utf-8")

def test_show_prefers_new(tmp_path):
    for n, t in (("x.report", "old\n"), ("x.build-report", "new\n")):
        (tmp_path / (n + ".md")).write_text(t, encoding="utf-8")
        (tmp_path / (n + ".json")).write_text(json.dumps({"headline": {}}), encoding="utf-8")
    assert report.show_report("x", tmp_path, full=True) == "new\n"
    assert report.show_report("x.build-report.md", tmp_path, full=True) == "new\n"


# ---- test_checker_agent_600
# #600: the checker agent carries the standing rules for running-app checks.
TEXT = (Path(__file__).resolve().parents[2] / "agents" / "checker.md").read_text(encoding="utf-8")

def test_checker_frontmatter():
    fm = TEXT.split("---")[1]
    for s in ("\nname: checker\n", "\nmodel: sonnet\n", "\neffort: high\n", "disallowedTools: Agent, Task, Workflow, AskUserQuestion,"):
        assert s in fm, s

def test_checker_standing_rules():
    for s in ("absolute `sl` path", "PASS, FAIL or NOT REACHABLE", "none is skipped", "at most 5 minutes",
              "you never fix", "`sl-check-<basename of ROOT>`", "`xcrun simctl create <name> <device type> <runtime>`",
              "Never boot, shut down, erase, install on or delete a simulator with another name",
              "`xcrun simctl shutdown all`", "One simulator of yours booted at a time", "`Simulators:` line",
              "-derivedDataPath <ROOT>/.build/CheckDerivedData", "never `<ROOT>/.build/DerivedData`",
              "`screencapture -x -l <window id> <file>`", "Screen Recording permission", "render_edit start <file> --plan PLAN",
              "render_edit restore --plan PLAN", "<ROOT>/.superlite/render/index.md", "docs/simulator-limits.md",
              "`C<n> PASS|FAIL|NOT REACHABLE - ", "Simulators: none", "BLOCKED when none could run"):
        assert s in TEXT, s
    assert "$SL" not in TEXT and "$SUPERLITE" not in TEXT


# ---- test_autocommit (helpers only)
def checkpoint(repo, *tasks):
    return run_autocommit("commit_task", *tasks, "--plan", "plan.md", cwd=repo)


# ---- test_checker_baseline_1698
# #1698: a checker command check starts on a tree whose only changes are checkpointed task files.
ROOT_checker_baseline_1698 = Path(__file__).resolve().parents[2]

TASK_A = "def parse(t):\n    return t.split()\n"

REC = ("import os, pathlib\n"
       "pathlib.Path('generated').mkdir(exist_ok=True)\n"
       "pathlib.Path('generated/started').write_text('1')\n"
       "pathlib.Path('generated/load.json').write_text('{}')\n"
       "pathlib.Path('src/a.py').write_text('a = 2\\n')\n"
       "os.remove('bin/run.sh')\n")

def baseline(repo):
    r = run_autocommit("autocommit", "baseline", "--plan", "plan.md", cwd=repo)
    return r.returncode, r.stdout.splitlines()

def put_back(repo, lines):  # the forms agents/checker.md Command checks names, one command per line, in order
    q = shlex.quote
    for line in lines:
        word, _, rest = line.partition(" ")
        if word == "restore":
            rev, _, path = rest.partition(":")
            subprocess.run(["bash", "-c", f"mkdir -p {q(str((repo / path).parent))}"], check=True)
            subprocess.run(["bash", "-c", f"git -C {q(str(repo))} cat-file --filters {q(rev + ':' + path)} > {q(str(repo / path))}"], check=True)
        elif word == "chmod":
            flag, _, path = rest.partition(" ")
            subprocess.run(["chmod", flag, str(repo / path)], check=True)
        else:
            assert word == "delete", line
            subprocess.run(["rm", str(repo / rest)], check=True)

def test_command_check_starts_on_checkpointed_tree(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "a = 0\n")
    write(repo, "bin/run.sh", "#!/bin/sh\necho hi\n")
    (repo / "bin" / "run.sh").chmod(0o755)
    write(repo, "rec.py", REC)
    git_autocommit(repo, "add", "-A")
    git_autocommit(repo, "commit", "-q", "-m", "files")
    write(repo, "src/a.py", TASK_A)
    write(repo, "tests/test_a.py", "def test_p():\n    assert 1\n")
    assert checkpoint(repo, "T1").returncode == 0
    assert git_autocommit(repo, "status", "--porcelain") != ""
    rc, out = baseline(repo)
    assert rc == 0, out
    head_line = out[0]
    ran = subprocess.run([sys.executable, "rec.py"], cwd=repo)
    assert ran.returncode == 0 and (repo / "generated" / "started").exists()
    rc, out = baseline(repo)
    assert rc == 1 and out[0] == head_line
    assert [x.split(" ")[0] for x in out[1:]] == ["restore", "chmod", "delete", "delete", "restore"]
    put_back(repo, out[1:])
    assert baseline(repo) == (0, [head_line])
    assert (repo / "src" / "a.py").read_text() == TASK_A
    assert os.access(repo / "bin" / "run.sh", os.X_OK)
    assert not (repo / "generated" / "load.json").exists()

def test_checker_md_names_the_baseline():
    text = (ROOT_checker_baseline_1698 / "agents" / "checker.md").read_text(encoding="utf-8")
    sec = text.split("## Command checks", 1)[1].split("\n## ", 1)[0]
    for part in ("`<abs sl> autocommit baseline --plan PLAN`", "checkpoint", "NOT REACHABLE", "`restore <rev>:<path>`",
                 "`git -C <ROOT> cat-file --filters <rev>:<path> > <ROOT>/<path>`", "`chmod -x <ROOT>/<path>`",
                 "`delete <path>`", "`rm <ROOT>/<path>`", "`staged <path>`", "`symlink <path>`", "`blocked <path>`", "exit 2",
                 "`Not put back: <path>`"):
        assert part in sec, part
    assert "status --porcelain` must print nothing" not in sec
    fleet = (ROOT_checker_baseline_1698 / "skills" / "subagent-driven-development" / "fleet.md").read_text(encoding="utf-8")
    line = next(x for x in fleet.splitlines() if x.startswith("- Checker command check (#1157): "))
    assert "autocommit baseline --plan $PLAN` exits 0" in line and "no busy implementer, fixer or reviewer" in line



def test_checker_build_uses_baseline_1869():
    text = (ROOT_checker_baseline_1698 / "agents" / "checker.md").read_text(encoding="utf-8")
    sec = text.split("## Build", 1)[1].split("\n## ", 1)[0]
    assert "Run `<abs sl> autocommit baseline --plan PLAN` before the first build and after each build" in sec
    assert "Build changed: unknown (<why>)" in sec
    assert "Build changed: <path>" in sec
    assert "status --porcelain" not in sec


def test_baseline_sees_build_rewrite_of_checkpointed_file_1869(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", TASK_A)
    assert checkpoint(repo, "T1").returncode == 0
    rc1, out1 = baseline(repo)
    porcelain1 = git_autocommit(repo, "status", "--porcelain")
    write(repo, "src/a.py", "a = 3\n")
    rc2, out2 = baseline(repo)
    porcelain2 = git_autocommit(repo, "status", "--porcelain")
    assert porcelain1 == porcelain2
    assert rc1 == 0 and rc2 == 1, (out1, out2)
    new = [x for x in out2 if x not in out1]
    assert len(new) == 1
    assert new[0].startswith("restore ") and new[0].endswith(":src/a.py"), new


def test_checker_build_hashes_listed_paths_1869():
    text = (ROOT_checker_baseline_1698 / "agents" / "checker.md").read_text(encoding="utf-8")
    sec = text.split("## Build", 1)[1].split("\n## ", 1)[0]
    assert "git -C <ROOT> hash-object -- <path>" in sec
    assert "git -C <ROOT> ls-files -- <path>" in sec


def test_baseline_misses_second_rewrite_hash_sees_it_1869(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", TASK_A)
    assert checkpoint(repo, "T1").returncode == 0
    write(repo, "src/a.py", "a = 2\n")
    rc1, out1 = baseline(repo)
    hash1 = git_autocommit(repo, "hash-object", "src/a.py")
    write(repo, "src/a.py", "a = 3\n")
    rc2, out2 = baseline(repo)
    hash2 = git_autocommit(repo, "hash-object", "src/a.py")
    assert rc1 == 1 and rc2 == 1 and out1 == out2, (out1, out2)
    assert hash1 != hash2


def test_checker_build_reports_either_side_difference_1869():
    text = (ROOT_checker_baseline_1698 / "agents" / "checker.md").read_text(encoding="utf-8")
    sec = text.split("## Build", 1)[1].split("\n## ", 1)[0]
    assert "when one run lists a line for it that the other lacks" in sec
    assert "when its noted state changed: it appeared, disappeared or got another hash" in sec
    assert "Leave out a path that only `delete <path>` lines name and that `git -C <ROOT> ls-files -- <path>` does not print" in sec
    assert "whether it exists and, if it does, its `git -C <ROOT> hash-object -- <path>`" in sec
    assert "Give no `Build changed` line for a path `git -C <ROOT> ls-files" not in sec


def test_baseline_loses_line_when_build_recreates_deleted_file_1869(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", TASK_A)
    assert checkpoint(repo, "T1").returncode == 0
    (repo / "src" / "a.py").unlink()
    rc1, out1 = baseline(repo)
    assert rc1 == 1 and any(x.startswith("restore ") and x.endswith(":src/a.py") for x in out1), out1
    write(repo, "src/a.py", TASK_A)
    rc2, out2 = baseline(repo)
    lost = [x for x in out1 if x not in out2]
    assert len(lost) == 1 and lost[0].endswith(":src/a.py"), (out1, out2)


def test_untracked_checkpointed_file_rewrite_keeps_restore_line_1869(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", TASK_A)
    assert checkpoint(repo, "T1").returncode == 0
    assert git_autocommit(repo, "ls-files", "--", "src/a.py") == ""
    write(repo, "src/a.py", "a = 2\n")
    rc1, out1 = baseline(repo)
    write(repo, "src/a.py", "a = 3\n")
    rc2, out2 = baseline(repo)
    assert rc1 == 1 and rc2 == 1
    assert git_autocommit(repo, "ls-files", "--", "src/a.py") == ""
    assert any(x.startswith("restore ") and x.endswith(":src/a.py") for x in out2), out2


def test_deleted_file_written_back_changed_content_same_line_state_differs_1869(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", TASK_A)
    assert checkpoint(repo, "T1").returncode == 0
    (repo / "src" / "a.py").unlink()
    rc1, out1 = baseline(repo)
    existed1 = (repo / "src" / "a.py").exists()
    write(repo, "src/a.py", "a = 9\n")
    rc2, out2 = baseline(repo)
    existed2 = (repo / "src" / "a.py").exists()
    assert rc1 == 1 and rc2 == 1 and out1 == out2, (out1, out2)
    assert any(x.startswith("restore ") and x.endswith(":src/a.py") for x in out1)
    assert (existed1, existed2) == (False, True)

# ---- test_checker_command_check_1157
# #1157: a lead's project check that writes files goes to a checker; the guard's block text names that route.
ROOT_checker_command_check_1157 = Path(__file__).resolve().parents[2]

HOOK = hook_argv("block-coordinator-edits")

BASH = shutil.which("bash")

BULLET = ("- A project check that writes files (a reproduction or verification command such as `make record-fixtures`): "
          "give it to a checker as a `C<n>: run <command>; see: <what must hold>` line (fleet on: "
          "`sl fleet spawn --role checker --brief <file>`; fleet off: Agent `superlite:checker`); it runs the command "
          "in the run root, reports, and puts back what it wrote (agents/checker.md, Command checks).")

RENDER = "- A throwaway edit to check a render"

TWO = "# Plan\n\n### T1 a\n**Owns:** src/a.py\n\n### T2 b\n**Owns:** src/b.py\n"

def test_messages_hold_the_bullet_once_after_render_line():
    code = gj.MESSAGES["code"]
    assert code.count(BULLET) == 1
    i = code.index(BULLET)
    assert code[i - 1].startswith(RENDER)
    assert code[-1].startswith("- After the run,")

@pytest.fixture
def proj_checker_command_check_1157(tmp_path):
    p = tmp_path / "proj"
    (p / "src").mkdir(parents=True)
    (p / "docs" / "plans").mkdir(parents=True)
    (p / ".superlite").mkdir()
    plan = p / "docs" / "plans" / "plan.md"
    plan.write_text(TWO)
    (p / "Makefile").write_text("record-fixtures:\n\tpython3 rec.py > src/recorded-v2.json\n")
    subprocess.run(["git", "init", "-q", str(p)], check=True)
    (p / ".superlite" / "stable.json").write_text(json.dumps({"plan": str(plan), "stable": []}))
    return p

def test_judge_block_names_checker_route(proj_checker_command_check_1157, monkeypatch, capsys):
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": "python3 Scripts/record_fixtures.py > src/recorded-v2.json"}, "cwd": str(proj_checker_command_check_1157)})
    monkeypatch.setattr(sys, "stdin", io.StringIO(raw))
    rc = gj.main(["--mode", "active", "--project", str(proj_checker_command_check_1157), "--sd", str(proj_checker_command_check_1157 / ".superlite")])
    err = capsys.readouterr().err.splitlines()
    assert rc == 2
    assert BULLET in err
    assert err[err.index(BULLET) - 1].startswith(RENDER)

def _hook(p, tool, path):
    env = {k: v for k, v in os.environ.items()
           if k not in ("SUPERLITE_STATE_DIR", "SUPERLITE_SESSION_ID") and not k.startswith("SUPERLITE_FLEET_")}
    env["CLAUDE_PROJECT_DIR"] = str(p)
    raw = json.dumps({"tool_name": tool, "tool_input": {"file_path": path}, "cwd": str(p)})
    return subprocess.run([BASH, *HOOK], input=raw, capture_output=True, text=True, env=env)

@pytest.mark.parametrize("tool", ["Edit", "Write"])
def test_hook_edit_block_names_checker_route(proj_checker_command_check_1157, tool):
    r = _hook(proj_checker_command_check_1157, tool, str(proj_checker_command_check_1157 / "src" / "a.py"))
    lines = r.stderr.splitlines()
    assert r.returncode == 2
    assert lines.count(BULLET) == 1
    assert lines[lines.index(BULLET) - 1].startswith(RENDER)
    assert lines[-1] == "Blocked target: src/a.py"

def test_checker_md_command_checks():
    text = (ROOT_checker_command_check_1157 / "agents" / "checker.md").read_text(encoding="utf-8")
    sec = text.split("## Command checks", 1)[1].split("\n## ", 1)[0]
    for part in ("`C<n>: run <command>; see: <what must hold>`", "`make record-fixtures`",
                 "`<abs sl> autocommit baseline --plan PLAN`", "NOT REACHABLE", "`git -C <ROOT> cat-file --filters <rev>:<path> > <ROOT>/<path>`",
                 "`delete <path>`", "`.superlite/check/C<n>-"):
        assert part in sec, part
    assert "Change no product or test file, commit nothing, and leave git alone (no stash, checkout, reset or branch)." in text
    assert "a command check puts back what its own command wrote (Command checks)" in text
    assert "A command check is judged from its command's output instead (Command checks)." in text

def test_fleet_md_and_hooks_md_name_the_route():
    fleet = (ROOT_checker_command_check_1157 / "skills" / "subagent-driven-development" / "fleet.md").read_text(encoding="utf-8")
    checker = next(x for x in fleet.splitlines() if x.startswith("- Checker command check (#1157): "))
    for part in ("`make record-fixtures`", "`C<n>: run <command>; see: <what must hold>`", "Command checks", "#1157"):
        assert part in checker, part
    hooks = (ROOT_checker_command_check_1157 / "docs" / "hooks.md").read_text(encoding="utf-8")
    bullet = [x for x in hooks.splitlines() if x.startswith("- `block-coordinator-edits`, project checks that write files (#1157):")]
    assert len(bullet) == 1
    assert "agents/checker.md" in bullet[0] and "Edit and Write" in bullet[0]

def test_fleet_md_checker_bullet_does_not_claim_guard_sees_make():
    fleet = (ROOT_checker_command_check_1157 / "skills" / "subagent-driven-development" / "fleet.md").read_text(encoding="utf-8")
    checker = next(x for x in fleet.splitlines() if x.startswith("- Checker command check (#1157): "))
    assert "guard blocks" not in checker
    assert checker.startswith("- Checker command check (#1157): a project command that writes tracked files")
    assert "which the coordinator must not run itself" in checker

# --- #1449: a fleet checker puts a command check's tracked changes back with a form the worker-git rule allows
KILL_HOOK = ROOT_checker_command_check_1157 / "hooks" / "block-unsafe-kill"

RESTORE = "git -C <ROOT> cat-file --filters <rev>:<path> > <ROOT>/<path>"

def _sec(name):
    text = (ROOT_checker_command_check_1157 / "agents" / "checker.md").read_text(encoding="utf-8")
    return text.split(name, 1)[1].split("\n## ", 1)[0]

def _as_checker(cmd):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_FLEET_")}
    env.update(SUPERLITE_FLEET_WORKER="1", SUPERLITE_FLEET_ROLE="checker")
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})
    return subprocess.run([BASH, str(KILL_HOOK)], input=raw, capture_output=True, text=True, env=env)

def _git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout

def test_command_checks_name_no_refused_git_1449():
    sec = _sec("## Command checks")
    assert "checkout HEAD" not in sec
    for part in (f"`{RESTORE}`", "`mkdir -p <ROOT>/<folder>`", "`chmod +x <ROOT>/<path>`", "`chmod -x <ROOT>/<path>`", "`rm <ROOT>/<path>`",
                 "Never `git checkout`, `git restore` or `git stash`", "`Not put back: <path>`"):
        assert part in sec, part

def test_restore_forms_pass_the_worker_git_rule_1449(tmp_path):
    root = str(tmp_path / "proj")
    for form in (RESTORE, "mkdir -p <ROOT>/<folder>", "chmod +x <ROOT>/<path>", "chmod -x <ROOT>/<path>", "rm <ROOT>/<path>",
                 "git -C <ROOT> cat-file -p <rev>:<path>", "git -C <ROOT> diff -- <path>"):
        cmd = form.replace("<rev>", "HEAD").replace("<ROOT>", root).replace("<path>", "src/a.py").replace("<folder>", "src")
        r = _as_checker(cmd)
        assert r.returncode == 0, (cmd, r.stderr)
    old = _as_checker(f"git -C {root} checkout HEAD -- src/a.py")
    assert old.returncode == 2 and "never run git checkout" in old.stderr

def test_restore_form_puts_the_tree_back_1449(tmp_path):
    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "bin").mkdir()
    (root / "src" / "a.py").write_text("a = 1\n")
    (root / "bin" / "run.sh").write_text("#!/bin/sh\necho hi\n")
    (root / "bin" / "run.sh").chmod(0o755)
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
    (root / "src" / "a.py").write_text("a = 2\n")
    shutil.rmtree(root / "bin")
    assert _git(root, "status", "--porcelain") != ""
    steps = [("mkdir -p <ROOT>/<folder>", "bin", "bin/run.sh"), (RESTORE, "src", "src/a.py"), (RESTORE, "bin", "bin/run.sh")]
    for form, folder, path in steps:
        cmd = form.replace("<rev>", "HEAD").replace("<ROOT>", str(root)).replace("<path>", path).replace("<folder>", folder)
        assert _as_checker(cmd).returncode == 0, cmd
        subprocess.run([BASH, "-c", cmd], check=True)
    assert "old mode 100755" in _git(root, "diff", "--", "bin/run.sh")
    subprocess.run([BASH, "-c", f"chmod +x {root}/bin/run.sh"], check=True)
    assert _git(root, "status", "--porcelain") == ""
    assert (root / "src" / "a.py").read_text() == "a = 1\n"

def test_report_names_not_put_back_1449():
    rep = _sec("## Report")
    assert "- Then one `Not put back: <path>` line per path a command check could not put back (Command checks), or none." in rep
    assert "DONE_WITH_CONCERNS when any is NOT REACHABLE, a command check left a path not put back or a build changed a tracked path," in rep


# ---- test_checker_command_shape_1442
# agents/checker.md says up front which command shapes need no permission dialog (#1442).
def section_checker_command_shape_1442(name):
    m = re.search(rf"^## {re.escape(name)}\n(.*?)(?=^## |\Z)", TEXT, re.S | re.M)
    assert m, name
    return m.group(1)

def test_command_shape_follows_every_check_runs():
    heads = re.findall(r"^## (.+)$", TEXT, re.M)
    assert heads.index("Command shape") == heads.index("Every check runs") + 1
    assert heads.index("Command shape") < heads.index("Command checks (no running app)")

def test_one_command_per_call():
    s = section_checker_command_shape_1442("Command shape")
    assert "One command per Bash call" in s
    for shape in ("`&&`", "`;`", "`nohup`", "trailing `&`", "runs exactly as the brief writes it"):
        assert shape in s, shape

def test_build_in_the_foreground():
    s = section_checker_command_shape_1442("Command shape")
    assert "Build in the foreground, Bash timeout 600000 ms" in s

def test_refused_command_is_not_reachable():
    s = section_checker_command_shape_1442("Command shape")
    assert "never retry it in another shape" in s
    assert "is NOT REACHABLE, naming the command and the refusal" in s
    assert "replaces the refusal message's \"Status: BLOCKED\"" in s
    assert "a refused build still ends BLOCKED" in s

def test_web_server_has_an_allowed_form():
    s = section_checker_command_shape_1442("Web apps")
    assert "`run_in_background: true`" in s and "never `nohup` or a trailing `&`" in s
    assert "`lsof -nP -tiTCP:<port> -sTCP:LISTEN`" in s and "`kill <PID>`" in s
    assert "stop the server by PID" in s


# ---- test_checker_remote_verify_1507
# #1507: the checker verifies its recorded throwaways reach a remote run; fleet.md tells the coordinator what a not-sent line means.
ROOT_checker_remote_verify_1507 = Path(__file__).resolve().parents[2]

CHECKER = (ROOT_checker_remote_verify_1507 / "agents" / "checker.md").read_text(encoding="utf-8")

FLEET = (ROOT_checker_remote_verify_1507 / "skills" / "subagent-driven-development" / "fleet.md").read_text(encoding="utf-8")

def section_checker_remote_verify_1507(name):
    m = re.search(rf"^## {re.escape(name)}\n(.*?)(?=^## |\Z)", CHECKER, re.S | re.M)
    assert m, name
    return m.group(1)

def test_checker_remote_runs_section():
    s = section_checker_remote_verify_1507("Remote runs")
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


# ---- test_final_review_check
ROOT_final_review_check = Path(__file__).resolve().parents[2]

STOP = hook_argv("capture-agent-stop")

def test_blocks_once_on_big_branch(repo):
    big(repo)
    r = run_final_review_check(repo)
    assert r.returncode == 0
    out = json.loads(r.stdout)
    assert out["decision"] == "block" and "feat" in out["reason"]
    assert "superlite:final-reviewer" in out["reason"] and len(out["reason"]) < 300
    r2 = run_final_review_check(repo)
    assert r2.returncode == 0 and r2.stdout == ""

def test_silent_on_default_branch(repo):
    git_final_review_check(repo, "switch", "main")
    commit_files(repo, [f"src/f{i}.py" for i in range(6)])
    assert run_final_review_check(repo).stdout == ""

def test_silent_on_small_diff(repo):
    commit_files(repo, ["a.py", "b.py"], lines=10)
    assert run_final_review_check(repo).stdout == ""

def test_blocks_on_many_lines(repo):
    commit_files(repo, ["a.py"], lines=200)
    assert json.loads(run_final_review_check(repo).stdout)["decision"] == "block"

def test_docs_only_diff_is_small(repo):
    commit_files(repo, [f"docs/d{i}.md" for i in range(8)])
    assert run_final_review_check(repo).stdout == ""

def test_silent_when_reviewer_stopped_after_base(repo):
    big(repo)
    metrics(repo, {"ev": "stop", "t": time.time() * 1000 + 5000, "type": "superlite:final-reviewer"})
    assert run_final_review_check(repo).stdout == ""

def test_blocks_when_reviewer_stop_is_older_than_base(repo):
    big(repo)
    metrics(repo, {"ev": "stop", "t": (time.time() - 3600) * 1000, "type": "superlite:final-reviewer"})
    assert json.loads(run_final_review_check(repo).stdout)["decision"] == "block"

def test_other_agent_type_does_not_count(repo):
    big(repo)
    metrics(repo, {"ev": "stop", "t": time.time() * 1000 + 5000, "type": "implementer"})
    assert json.loads(run_final_review_check(repo).stdout)["decision"] == "block"

def test_unreadable_metrics_is_no_record(repo):
    big(repo)
    d = repo / ".superlite" / "metrics.jsonl"
    d.parent.mkdir()
    d.mkdir()  # a directory: cannot be read as a file
    assert json.loads(run_final_review_check(repo).stdout)["decision"] == "block"

def test_silent_when_stop_hook_active(repo):
    big(repo)
    assert run_final_review_check(repo, {"stop_hook_active": True}).stdout == ""

def test_silent_when_env_off(repo):
    big(repo)
    assert run_final_review_check(repo, env={"SUPERLITE_FINAL_REVIEW": "off"}).stdout == ""

def test_silent_on_detached_head(repo):
    big(repo)
    git_final_review_check(repo, "checkout", "--detach")
    assert run_final_review_check(repo).stdout == ""

def test_silent_outside_git(tmp_path):
    r = run_final_review_check(tmp_path)
    assert r.returncode == 0 and r.stdout == ""

def test_falls_back_to_master(tmp_path):
    git_final_review_check(tmp_path, "init", "-b", "master")
    commit_files(tmp_path, ["base.txt"])
    assert run_final_review_check(tmp_path).stdout == ""  # on the default branch
    git_final_review_check(tmp_path, "switch", "-c", "feat")
    big(tmp_path)
    assert json.loads(run_final_review_check(tmp_path).stdout)["decision"] == "block"

def test_capture_stop_records_final_reviewer_without_run(tmp_path):
    payload = {"agent_id": "a1", "agent_type": "superlite:final-reviewer", "last_assistant_message": "ok"}
    r = run_final_review_check(tmp_path, payload, hook=STOP)
    assert r.returncode == 0
    lines = (tmp_path / ".superlite" / "metrics.jsonl").read_text().splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["type"] == "superlite:final-reviewer"

def test_capture_stop_ignores_other_type_without_run(tmp_path):
    run_final_review_check(tmp_path, {"agent_id": "a1", "agent_type": "implementer"}, hook=STOP)
    assert not (tmp_path / ".superlite" / "metrics.jsonl").exists()

def test_untracked_files_count(repo):
    for i in range(6):
        (repo / f"new{i}.py").write_text("x\n")
    assert json.loads(run_final_review_check(repo).stdout)["decision"] == "block"

def test_untracked_docs_do_not_count(repo):
    (repo / "docs").mkdir()
    for i in range(6):
        (repo / "docs" / f"n{i}.md").write_text("x\n")
    assert run_final_review_check(repo).stdout == ""

def test_origin_head_default_branch(tmp_path):
    up = tmp_path / "up"
    up.mkdir()
    git_final_review_check(up, "init", "-b", "trunk")
    commit_files(up, ["base.txt"])
    cl = tmp_path / "cl"
    subprocess.run(["git", "clone", str(up), str(cl)], check=True, capture_output=True)
    assert run_final_review_check(cl).stdout == ""
    git_final_review_check(cl, "switch", "-c", "feat")
    big(cl)
    assert json.loads(run_final_review_check(cl).stdout)["decision"] == "block"
    git_final_review_check(cl, "switch", "trunk")
    assert run_final_review_check(cl).stdout == ""

def _status(cwd):
    return subprocess.run(["git", "status", "--porcelain"], cwd=cwd, capture_output=True, text=True).stdout

def test_block_does_not_litter_git_status(repo):
    big(repo)
    assert json.loads(run_final_review_check(repo).stdout)["decision"] == "block"
    assert (repo / ".superlite" / "final-review-warned").exists()
    assert ".superlite" not in _status(repo)

def test_capture_stop_without_run_does_not_litter_git_status(repo):
    run_final_review_check(repo, {"agent_id": "a", "agent_type": "superlite:final-reviewer"}, hook=STOP)
    assert (repo / ".superlite" / "metrics.jsonl").exists()
    assert ".superlite" not in _status(repo)
    run_final_review_check(repo, {"agent_id": "b", "agent_type": "superlite:final-reviewer"}, hook=STOP)
    assert (repo / ".git" / "info" / "exclude").read_text().count(".superlite") == 1

def test_reads_metrics_from_state_dir_override(repo, tmp_path_factory):
    big(repo)
    sd = tmp_path_factory.mktemp("sd")
    run_final_review_check(repo, {"agent_id": "a", "agent_type": "superlite:final-reviewer"}, env={"SUPERLITE_STATE_DIR": str(sd)}, hook=STOP)
    assert (sd / "metrics.jsonl").exists()
    assert run_final_review_check(repo, env={"SUPERLITE_STATE_DIR": str(sd)}).stdout == ""

def test_run_markers_not_created_by_hooks(repo):
    big(repo)
    run_final_review_check(repo)
    run_final_review_check(repo, {"agent_id": "a", "agent_type": "superlite:final-reviewer"}, hook=STOP)
    for m in ("pool.json", "prime.md", "stable.json"):
        assert not (repo / ".superlite" / m).exists()

def test_branch_with_slash_blocks_once(repo):
    git_final_review_check(repo, "switch", "-c", "topic/a-b")
    big(repo)
    assert json.loads(run_final_review_check(repo).stdout)["decision"] == "block"
    assert run_final_review_check(repo).stdout == ""


# ---- test_final_review_check_spawns_1531
pytestmark_final_review_check_spawns_1531 = pytest.mark.skipif(os.name == "nt", reason="the tests put sh shims on PATH")

ROOT_final_review_check_spawns_1531 = Path(__file__).resolve().parents[2]

HOOK_final_review_check_spawns_1531 = hook_argv("final-review-check")

GIT = shutil.which("git")

def git_final_review_check_spawns_1531(cwd, *a):
    # Ordinary fixtures use loose refs whatever ref format the machine defaults to; only the reftable test opts in.
    env = {k: v for k, v in os.environ.items() if k != "GIT_DEFAULT_REF_FORMAT"}
    subprocess.run([GIT, "-c", "init.defaultRefFormat=files", "-c", "user.name=t", "-c", "user.email=t@t", *a],
                   cwd=cwd, check=True, capture_output=True, env=env)

def commit_files_final_review_check_spawns_1531(cwd, names):
    for n in names:
        p = Path(cwd) / n
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x\n")
    git_final_review_check_spawns_1531(cwd, "add", "-A")
    git_final_review_check_spawns_1531(cwd, "commit", "-m", "c")

def big_final_review_check_spawns_1531(cwd):
    commit_files_final_review_check_spawns_1531(cwd, [f"src/f{i}.py" for i in range(6)])

@pytest.fixture
def log(tmp_path):
    """A `git` first on PATH that logs each call to git.log, then runs the real git."""
    (tmp_path / "shim").mkdir()
    g = tmp_path / "shim" / "git"
    g.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{tmp_path / "git.log"}"\nexec "{GIT}" "$@"\n')
    g.chmod(0o755)
    return tmp_path / "git.log"

@pytest.fixture
def clone(tmp_path):
    up = tmp_path / "up"
    up.mkdir()
    git_final_review_check_spawns_1531(up, "init", "-b", "trunk")
    commit_files_final_review_check_spawns_1531(up, ["base.txt"])
    git_final_review_check_spawns_1531(tmp_path, "clone", str(up), str(tmp_path / "cl"))
    return tmp_path / "cl"

def run_final_review_check_spawns_1531(proj, log, env=None):
    e = {k: v for k, v in os.environ.items()
         if not k.startswith(("SUPERLITE_", "GIT_")) and k not in ("CLAUDE_PLUGIN_ROOT", "CLAUDE_CODE_ENTRYPOINT")}
    e.update({"CLAUDE_PROJECT_DIR": str(proj), "SUPERLITE_HOME": str(log.parent / "home"),
              "PATH": f"{log.parent / 'shim'}{os.pathsep}{os.environ['PATH']}", **(env or {})})
    log.unlink(missing_ok=True)
    r = subprocess.run([BASH, *HOOK_final_review_check_spawns_1531], input="{}", capture_output=True, text=True, env=e)
    return r, (log.read_text().splitlines() if log.exists() else [])

@_marks(pytestmark_final_review_check_spawns_1531)
def test_default_branch_spawns_no_git(clone, log):
    r, calls = run_final_review_check_spawns_1531(clone, log)
    assert r.returncode == 0 and r.stdout == "" and calls == []

@_marks(pytestmark_final_review_check_spawns_1531)
def test_warned_branch_spawns_no_git(clone, log):
    git_final_review_check_spawns_1531(clone, "switch", "-c", "feat")
    big_final_review_check_spawns_1531(clone)
    assert json.loads(run_final_review_check_spawns_1531(clone, log)[0].stdout)["decision"] == "block"
    r, calls = run_final_review_check_spawns_1531(clone, log)
    assert r.stdout == "" and calls == []

@_marks(pytestmark_final_review_check_spawns_1531)
def test_warned_branch_without_origin_head_spawns_no_git(tmp_path, log):
    repo = tmp_path / "r"
    repo.mkdir()
    git_final_review_check_spawns_1531(repo, "init", "-b", "main")
    commit_files_final_review_check_spawns_1531(repo, ["base.txt"])
    git_final_review_check_spawns_1531(repo, "switch", "-c", "feat")
    big_final_review_check_spawns_1531(repo)
    assert json.loads(run_final_review_check_spawns_1531(repo, log)[0].stdout)["decision"] == "block"
    r, calls = run_final_review_check_spawns_1531(repo, log)
    assert r.stdout == "" and calls == []

@_marks(pytestmark_final_review_check_spawns_1531)
def test_detached_head_spawns_no_git(clone, log):
    git_final_review_check_spawns_1531(clone, "checkout", "--detach")
    r, calls = run_final_review_check_spawns_1531(clone, log)
    assert r.stdout == "" and calls == []

@_marks(pytestmark_final_review_check_spawns_1531)
def test_linked_worktree_reads_its_own_head_and_the_common_origin_head(clone, log, tmp_path):
    wt = tmp_path / "wt"
    git_final_review_check_spawns_1531(clone, "worktree", "add", "-b", "side", str(wt))
    big_final_review_check_spawns_1531(wt)
    assert "Branch side changes 6 files" in json.loads(run_final_review_check_spawns_1531(wt, log)[0].stdout)["reason"]
    git_final_review_check_spawns_1531(clone, "switch", "-c", "other")   # frees trunk for the worktree
    git_final_review_check_spawns_1531(wt, "switch", "trunk")
    r, calls = run_final_review_check_spawns_1531(wt, log)
    assert r.stdout == "" and calls == []

@_marks(pytestmark_final_review_check_spawns_1531)
def test_reftable_repo_asks_git(tmp_path, log):
    repo = tmp_path / "rt"
    repo.mkdir()
    if subprocess.run([GIT, "init", "--ref-format=reftable", "-b", "main"], cwd=repo, capture_output=True).returncode:
        pytest.skip("git without reftable support")
    commit_files_final_review_check_spawns_1531(repo, ["base.txt"])
    r, calls = run_final_review_check_spawns_1531(repo, log)
    assert r.stdout == "" and calls   # HEAD holds the `.invalid` stub there: git names the branch
    git_final_review_check_spawns_1531(repo, "switch", "-c", "feat")
    big_final_review_check_spawns_1531(repo)
    assert "Branch feat changes" in json.loads(run_final_review_check_spawns_1531(repo, log)[0].stdout)["reason"]

def _repo_on_feat(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    git_final_review_check_spawns_1531(repo, "init", "-b", "main")
    commit_files_final_review_check_spawns_1531(repo, ["base.txt"])
    git_final_review_check_spawns_1531(repo, "switch", "-c", "feat")
    big_final_review_check_spawns_1531(repo)
    return repo

@_marks(pytestmark_final_review_check_spawns_1531)
def test_git_dir_outside_the_work_tree_asks_git(tmp_path, log):
    repo = _repo_on_feat(tmp_path)
    gd = tmp_path / "gd"
    (repo / ".git").rename(gd)   # no `.git` above the work tree: only GIT_DIR and GIT_WORK_TREE name it
    r, calls = run_final_review_check_spawns_1531(repo, log, env={"GIT_DIR": str(gd), "GIT_WORK_TREE": str(repo)})
    assert json.loads(r.stdout)["decision"] == "block" and calls

@_marks(pytestmark_final_review_check_spawns_1531)
def test_symlinked_head_asks_git(tmp_path, log):
    repo = _repo_on_feat(tmp_path)
    head = repo / ".git" / "HEAD"
    head.unlink()
    head.symlink_to("refs/heads/feat")   # the core.preferSymlinkRefs layout
    r, calls = run_final_review_check_spawns_1531(repo, log)
    assert "Branch feat changes" in json.loads(r.stdout)["reason"] and calls

@_marks(pytestmark_final_review_check_spawns_1531)
def test_branch_alias_asks_git(tmp_path, log):
    repo = _repo_on_feat(tmp_path)
    git_final_review_check_spawns_1531(repo, "symbolic-ref", "refs/heads/alias", "refs/heads/feat")
    git_final_review_check_spawns_1531(repo, "symbolic-ref", "HEAD", "refs/heads/alias")
    shown = subprocess.run([GIT, "symbolic-ref", "--short", "-q", "HEAD"], cwd=repo, capture_output=True,
                           text=True).stdout.strip()
    r, calls = run_final_review_check_spawns_1531(repo, log)
    assert f"Branch {shown} changes" in json.loads(r.stdout)["reason"] and calls

@_marks(pytestmark_final_review_check_spawns_1531)
def test_chained_origin_head_asks_git(clone, log):
    git_final_review_check_spawns_1531(clone, "symbolic-ref", "refs/remotes/origin/current", "refs/remotes/origin/trunk")
    git_final_review_check_spawns_1531(clone, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/current")
    git_final_review_check_spawns_1531(clone, "switch", "-c", "current")
    big_final_review_check_spawns_1531(clone)
    r, calls = run_final_review_check_spawns_1531(clone, log)
    assert json.loads(r.stdout)["decision"] == "block" and calls

@_marks(pytestmark_final_review_check_spawns_1531)
@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs file modes that bind")
def test_unreadable_head_is_silent_on_stderr(clone, log):
    head = clone / ".git" / "HEAD"
    head.chmod(0)
    try:
        r, _ = run_final_review_check_spawns_1531(clone, log)
    finally:
        head.chmod(0o644)
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""

@_marks(pytestmark_final_review_check_spawns_1531)
def test_submodule_reads_its_own_head(clone, log, tmp_path):
    parent = tmp_path / "p"
    parent.mkdir()
    git_final_review_check_spawns_1531(parent, "init", "-b", "main")
    commit_files_final_review_check_spawns_1531(parent, ["base.txt"])
    git_final_review_check_spawns_1531(parent, "-c", "protocol.file.allow=always", "submodule", "add", str(tmp_path / "up"), "sub")
    sub = parent / "sub"
    r, calls = run_final_review_check_spawns_1531(sub, log)
    assert r.stdout == "" and calls == []   # the submodule sits on trunk, its own default
    git_final_review_check_spawns_1531(sub, "switch", "-c", "subfeat")
    big_final_review_check_spawns_1531(sub)
    assert "Branch subfeat changes" in json.loads(run_final_review_check_spawns_1531(sub, log)[0].stdout)["reason"]

@_marks(pytestmark_final_review_check_spawns_1531)
@pytest.mark.parametrize("name", ["GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE"])
@pytest.mark.parametrize("empty", [False, True])
def test_each_git_override_alone_asks_git(tmp_path, log, name, empty):
    repo = _repo_on_feat(tmp_path)
    value = "" if empty else str(repo if name == "GIT_WORK_TREE" else repo / ".git")
    r, calls = run_final_review_check_spawns_1531(repo, log, env={name: value})
    assert r.returncode == 0 and calls[:1] == ["rev-parse --is-inside-work-tree"]   # set at all, even empty: git decides
    if not empty:
        assert json.loads(r.stdout)["decision"] == "block"

@_marks(pytestmark_final_review_check_spawns_1531)
def test_project_opened_through_a_symlink_to_a_subdirectory_is_reviewed(tmp_path, log):
    repo = _repo_on_feat(tmp_path)
    link = tmp_path / "elsewhere" / "link"
    link.parent.mkdir()
    link.symlink_to(repo / "src")
    r, _ = run_final_review_check_spawns_1531(link, log)
    assert json.loads(r.stdout)["decision"] == "block"

@_marks(pytestmark_final_review_check_spawns_1531)
def test_origin_head_target_that_is_no_valid_ref_name_asks_git(tmp_path, log):
    repo = _repo_on_feat(tmp_path)
    git_final_review_check_spawns_1531(repo, "switch", "-c", "topic")
    commit_files_final_review_check_spawns_1531(repo, ["extra.txt"])   # topic~1 is the tip of feat: a merge-base against it leaves nothing to review
    git_final_review_check_spawns_1531(repo, "switch", "feat")
    (repo / ".git" / "refs" / "remotes" / "origin").mkdir(parents=True)
    (repo / ".git" / "refs" / "remotes" / "origin" / "HEAD").write_text("ref: refs/remotes/origin/topic~1\n")
    r, calls = run_final_review_check_spawns_1531(repo, log)
    assert json.loads(r.stdout)["decision"] == "block" and calls   # git falls back to main

@_marks(pytestmark_final_review_check_spawns_1531)
@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs file modes that bind")
def test_unreadable_warned_file_on_the_default_branch_is_silent(tmp_path, log):
    repo = tmp_path / "r"
    repo.mkdir()
    git_final_review_check_spawns_1531(repo, "init", "-b", "main")
    commit_files_final_review_check_spawns_1531(repo, ["base.txt"])
    warned = repo / ".superlite" / "final-review-warned"
    warned.parent.mkdir()
    warned.write_text("feat\n")
    warned.chmod(0)
    try:
        r, _ = run_final_review_check_spawns_1531(repo, log)
    finally:
        warned.chmod(0o644)
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""

@_marks(pytestmark_final_review_check_spawns_1531)
def test_fixtures_keep_loose_refs_under_a_reftable_default(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_DEFAULT_REF_FORMAT", "reftable")
    repo = tmp_path / "r"
    repo.mkdir()
    git_final_review_check_spawns_1531(repo, "init", "-b", "main")
    assert (repo / ".git" / "HEAD").read_text().strip() == "ref: refs/heads/main"


# ---- test_final_review_check_stale_main_1695
pytestmark_final_review_check_stale_main_1695 = pytest.mark.skipif(os.name == "nt", reason="the tests put sh shims on PATH")

ROOT_final_review_check_stale_main_1695 = Path(__file__).resolve().parents[2]

HOOK_final_review_check_stale_main_1695 = hook_argv("final-review-check")

def git_final_review_check_stale_main_1695(cwd, *a, date=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    if date is not None:
        env.update({"GIT_AUTHOR_DATE": f"@{date} +0000", "GIT_COMMITTER_DATE": f"@{date} +0000"})
    env.update({"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})
    subprocess.run([GIT, "-c", "init.defaultBranch=main", "-c", "init.defaultRefFormat=files", *a],
                   cwd=cwd, check=True, capture_output=True, env=env)

def commit_files_final_review_check_stale_main_1695(cwd, names, nlines=25, date=None):
    for n in names:
        p = Path(cwd) / n
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x\n" * nlines)
    git_final_review_check_stale_main_1695(cwd, "add", "-A")
    git_final_review_check_stale_main_1695(cwd, "commit", "-m", "c", date=date)

def upstream_commits(up, count, tag, date=None):
    for i in range(count):
        commit_files_final_review_check_stale_main_1695(up, [f"{tag}{i}a.txt", f"{tag}{i}b.txt"], date=date)

@pytest.fixture
def log_final_review_check_stale_main_1695(tmp_path):
    (tmp_path / "shim").mkdir()
    g = tmp_path / "shim" / "git"
    g.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{tmp_path / "git.log"}"\n'
                 f'case "$*" in "merge-base --all"*) [ -n "$SHIM_FAIL_MB_ALL" ] && exit 128;; esac\n'
                 'case "$*" in for-each-ref*) [ -n "$SHIM_FAIL_FER" ] && { echo refs/remotes/origin/main; exit 128; };; esac\n'
                 f'exec "{GIT}" "$@"\n')
    g.chmod(0o755)
    return tmp_path / "git.log"

def make_clone(tmp_path, before=0):
    up = tmp_path / "up"
    up.mkdir()
    git_final_review_check_stale_main_1695(up, "init", "-b", "main")
    commit_files_final_review_check_stale_main_1695(up, ["README"], 1)
    upstream_commits(up, before, "pre")
    git_final_review_check_stale_main_1695(tmp_path, "clone", str(up), str(tmp_path / "work"))
    return up, tmp_path / "work"

@pytest.fixture
def stale(tmp_path):
    up, work = make_clone(tmp_path)
    upstream_commits(up, 5, "n")
    git_final_review_check_stale_main_1695(work, "fetch", "origin")
    return work

def run_final_review_check_stale_main_1695(proj, log, env=None):
    e = {k: v for k, v in os.environ.items()
         if not k.startswith(("SUPERLITE_", "GIT_")) and k not in ("CLAUDE_PLUGIN_ROOT", "CLAUDE_CODE_ENTRYPOINT")}
    e.update({"CLAUDE_PROJECT_DIR": str(proj), "SUPERLITE_STATE_DIR": "", "SUPERLITE_HOME": str(log.parent / "home"),
              "PATH": f"{log.parent / 'shim'}{os.pathsep}{os.environ['PATH']}",
              "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", **(env or {})})
    log.unlink(missing_ok=True)
    r = subprocess.run([BASH, *HOOK_final_review_check_stale_main_1695], input="{}", capture_output=True, text=True, env=e)
    return r, (log.read_text().splitlines() if log.exists() else [])

def assert_silent(work, log):
    r, _ = run_final_review_check_stale_main_1695(work, log)
    assert r.returncode == 0 and r.stdout == ""
    warned = work / ".superlite" / "final-review-warned"
    assert not warned.exists() or "feat" not in warned.read_text().split()

def own_work(work):
    commit_files_final_review_check_stale_main_1695(work, [f"own/f{i}.txt" for i in range(6)], 30)

@_marks(pytestmark_final_review_check_stale_main_1695)
def test_stale_local_main_branch_without_own_commits_is_silent(stale, log_final_review_check_stale_main_1695):
    git_final_review_check_stale_main_1695(stale, "switch", "-c", "feat", "origin/main")
    assert_silent(stale, log_final_review_check_stale_main_1695)

@_marks(pytestmark_final_review_check_stale_main_1695)
def test_stale_local_main_without_origin_head_is_silent(stale, log_final_review_check_stale_main_1695):
    git_final_review_check_stale_main_1695(stale, "remote", "set-head", "origin", "-d")
    git_final_review_check_stale_main_1695(stale, "switch", "-c", "feat", "origin/main")
    assert_silent(stale, log_final_review_check_stale_main_1695)

@_marks(pytestmark_final_review_check_stale_main_1695)
def test_own_work_counts_only_own_files_on_stale_main(stale, log_final_review_check_stale_main_1695):
    git_final_review_check_stale_main_1695(stale, "switch", "-c", "feat", "origin/main")
    own_work(stale)
    r, _ = run_final_review_check_stale_main_1695(stale, log_final_review_check_stale_main_1695)
    assert json.loads(r.stdout)["decision"] == "block"
    assert "changes 6 files, 180 lines" in r.stdout

@_marks(pytestmark_final_review_check_stale_main_1695)
def test_local_main_ahead_of_origin_counts_its_commits(tmp_path, log_final_review_check_stale_main_1695):
    _, work = make_clone(tmp_path)
    upstream_commits(work, 5, "loc")
    git_final_review_check_stale_main_1695(work, "switch", "-c", "feat", "main")
    assert_silent(work, log_final_review_check_stale_main_1695)

@_marks(pytestmark_final_review_check_stale_main_1695)
def test_no_local_default_branch_measures_against_origin(stale, log_final_review_check_stale_main_1695):
    git_final_review_check_stale_main_1695(stale, "switch", "-c", "feat", "origin/main")
    own_work(stale)
    git_final_review_check_stale_main_1695(stale, "branch", "-D", "main")
    r, _ = run_final_review_check_stale_main_1695(stale, log_final_review_check_stale_main_1695)
    assert json.loads(r.stdout)["decision"] == "block"
    assert "changes 6 files, 180 lines" in r.stdout

@_marks(pytestmark_final_review_check_stale_main_1695)
def test_no_local_default_branch_without_own_commit_is_silent(stale, log_final_review_check_stale_main_1695):
    git_final_review_check_stale_main_1695(stale, "switch", "-c", "feat", "origin/main")
    git_final_review_check_stale_main_1695(stale, "branch", "-D", "main")
    assert_silent(stale, log_final_review_check_stale_main_1695)

@_marks(pytestmark_final_review_check_stale_main_1695)
def test_tag_named_like_default_branch_is_ignored(tmp_path, log_final_review_check_stale_main_1695):
    up, work = make_clone(tmp_path, before=6)
    first = subprocess.run([GIT, "rev-list", "--max-parents=0", "HEAD"], cwd=work, capture_output=True,
                           text=True, check=True).stdout.split()[0]
    git_final_review_check_stale_main_1695(work, "tag", "main", first)
    git_final_review_check_stale_main_1695(work, "switch", "-c", "feat", "origin/main")
    assert_silent(work, log_final_review_check_stale_main_1695)

@_marks(pytestmark_final_review_check_stale_main_1695)
def test_both_refs_present_runs_one_merge_base(stale, log_final_review_check_stale_main_1695):
    git_final_review_check_stale_main_1695(stale, "switch", "-c", "feat", "origin/main")
    _, calls = run_final_review_check_stale_main_1695(stale, log_final_review_check_stale_main_1695)
    assert len([c for c in calls if c.startswith("merge-base")]) == 1
    assert not [c for c in calls if c.startswith("for-each-ref")]

@_marks(pytestmark_final_review_check_stale_main_1695)
def test_tag_named_like_origin_default_with_git_discovery(stale, log_final_review_check_stale_main_1695):
    git_final_review_check_stale_main_1695(stale, "switch", "-c", "feat", "origin/main")
    own_work(stale)
    git_final_review_check_stale_main_1695(stale, "tag", "origin/main")
    r, calls = run_final_review_check_stale_main_1695(stale, log_final_review_check_stale_main_1695, {"GIT_DIR": str(stale / ".git")})  # GIT_DIR: the hook asks git for origin/HEAD
    assert any(c.startswith("symbolic-ref") and c.endswith("refs/remotes/origin/HEAD") for c in calls)
    assert r.stdout and json.loads(r.stdout)["decision"] == "block"
    assert "changes 6 files, 180 lines" in r.stdout

@_marks(pytestmark_final_review_check_stale_main_1695)
def test_branch_below_the_missing_local_default_is_ignored(stale, log_final_review_check_stale_main_1695):
    git_final_review_check_stale_main_1695(stale, "switch", "-c", "feat", "origin/main")
    own_work(stale)
    git_final_review_check_stale_main_1695(stale, "branch", "-D", "main")
    git_final_review_check_stale_main_1695(stale, "branch", "main/topic")
    r, _ = run_final_review_check_stale_main_1695(stale, log_final_review_check_stale_main_1695)
    assert r.stdout and json.loads(r.stdout)["decision"] == "block"
    assert "changes 6 files, 180 lines" in r.stdout

@_marks(pytestmark_final_review_check_stale_main_1695)
def test_failed_ref_enumeration_fails_open(stale, log_final_review_check_stale_main_1695):
    git_final_review_check_stale_main_1695(stale, "switch", "-c", "feat", "origin/main")
    own_work(stale)
    r, calls = run_final_review_check_stale_main_1695(stale, log_final_review_check_stale_main_1695, {"SHIM_FAIL_MB_ALL": "1", "SHIM_FAIL_FER": "1"})
    assert r.returncode == 0 and r.stdout == ""
    assert len([c for c in calls if c.startswith("merge-base")]) == 1

@_marks(pytestmark_final_review_check_stale_main_1695)
def test_neither_default_ref_resolves_is_silent(stale, log_final_review_check_stale_main_1695):
    git_final_review_check_stale_main_1695(stale, "switch", "-c", "feat", "origin/main")
    own_work(stale)
    git_final_review_check_stale_main_1695(stale, "branch", "-D", "main")
    git_final_review_check_stale_main_1695(stale, "update-ref", "-d", "refs/remotes/origin/main")
    r, _ = run_final_review_check_stale_main_1695(stale, log_final_review_check_stale_main_1695)
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""

@_marks(pytestmark_final_review_check_stale_main_1695)
def test_merge_of_diverged_default_tips_measures_against_origin(tmp_path, log_final_review_check_stale_main_1695):
    up, work = make_clone(tmp_path)
    commit_files_final_review_check_stale_main_1695(work, [f"loc/f{i}.txt" for i in range(6)], 30)
    upstream_commits(up, 1, "u")
    git_final_review_check_stale_main_1695(work, "fetch", "origin")
    git_final_review_check_stale_main_1695(work, "switch", "-c", "feat", "origin/main")
    git_final_review_check_stale_main_1695(work, "merge", "--no-edit", "main")
    r, _ = run_final_review_check_stale_main_1695(work, log_final_review_check_stale_main_1695)
    assert json.loads(r.stdout)["decision"] == "block"
    assert "changes 6 files, 180 lines" in r.stdout

def stale_dated(tmp_path, now):
    up = tmp_path / "up"
    up.mkdir()
    git_final_review_check_stale_main_1695(up, "init", "-b", "main")
    commit_files_final_review_check_stale_main_1695(up, ["README"], 1, date=now - 7200)
    git_final_review_check_stale_main_1695(tmp_path, "clone", str(up), str(tmp_path / "work"))
    work = tmp_path / "work"
    upstream_commits(up, 5, "n", date=now - 3600)
    git_final_review_check_stale_main_1695(work, "fetch", "origin")
    git_final_review_check_stale_main_1695(work, "switch", "-c", "feat", "origin/main")
    own_work(work)
    return work

def stop_at(work, t_ms):
    d = work / ".superlite"
    d.mkdir(exist_ok=True)
    (d / "metrics.jsonl").write_text(json.dumps(
        {"ev": "stop", "t": t_ms, "agent_id": "a1", "type": "superlite:final-reviewer"}) + "\n")

@_marks(pytestmark_final_review_check_stale_main_1695)
def test_verdict_between_the_two_bases_still_blocks(tmp_path, log_final_review_check_stale_main_1695):
    import time
    now = int(time.time())
    work = stale_dated(tmp_path, now)
    stop_at(work, (now - 5400) * 1000)
    r, _ = run_final_review_check_stale_main_1695(work, log_final_review_check_stale_main_1695)
    assert json.loads(r.stdout)["decision"] == "block"

@_marks(pytestmark_final_review_check_stale_main_1695)
def test_verdict_after_the_origin_base_is_silent(tmp_path, log_final_review_check_stale_main_1695):
    import time
    now = int(time.time())
    work = stale_dated(tmp_path, now)
    stop_at(work, (now - 1800) * 1000)
    assert_silent(work, log_final_review_check_stale_main_1695)

@_marks(pytestmark_final_review_check_stale_main_1695)
def test_stale_local_main_without_origin_head_blocks_own_work(stale, log_final_review_check_stale_main_1695):
    git_final_review_check_stale_main_1695(stale, "remote", "set-head", "origin", "-d")
    git_final_review_check_stale_main_1695(stale, "switch", "-c", "feat", "origin/main")
    own_work(stale)
    r, _ = run_final_review_check_stale_main_1695(stale, log_final_review_check_stale_main_1695)
    assert json.loads(r.stdout)["decision"] == "block"
    assert "changes 6 files, 180 lines" in r.stdout

@_marks(pytestmark_final_review_check_stale_main_1695)
def test_no_origin_default_ref_measures_against_local(stale, log_final_review_check_stale_main_1695):
    git_final_review_check_stale_main_1695(stale, "remote", "set-head", "origin", "-d")
    git_final_review_check_stale_main_1695(stale, "update-ref", "-d", "refs/remotes/origin/main")
    git_final_review_check_stale_main_1695(stale, "switch", "-c", "feat", "main")
    own_work(stale)
    r, calls = run_final_review_check_stale_main_1695(stale, log_final_review_check_stale_main_1695)
    assert json.loads(r.stdout)["decision"] == "block"
    assert "changes 6 files, 180 lines" in r.stdout
    assert len([c for c in calls if c.startswith("for-each-ref")]) == 1

@_marks(pytestmark_final_review_check_stale_main_1695)
def test_failed_combined_lookup_with_both_refs_fails_open(stale, log_final_review_check_stale_main_1695):
    git_final_review_check_stale_main_1695(stale, "switch", "-c", "feat", "origin/main")
    own_work(stale)
    r, calls = run_final_review_check_stale_main_1695(stale, log_final_review_check_stale_main_1695, {"SHIM_FAIL_MB_ALL": "1"})
    assert r.returncode == 0 and r.stdout == ""
    assert len([c for c in calls if c.startswith("merge-base")]) == 1
    assert len([c for c in calls if c.startswith("for-each-ref")]) == 1


# ---- test_final_review_fleet
def now_ms(offset_s=0):
    return int((time.time() + offset_s) * 1000)

def test_fleet_final_reviewer_stop_counts(repo):
    big(repo)
    metrics(repo, {"ev": "stop", "t": now_ms(5), "agent_id": "W4", "type": "fleet:superlite:final-reviewer", "last": "Verdict: APPROVED"})
    assert run_final_review_check(repo).stdout == ""

def test_fleet_record_as_capture_worker_stop_writes_it_counts(repo):
    big(repo)
    d = repo / ".superlite"; d.mkdir(exist_ok=True)
    (d / "metrics.jsonl").write_text('{"ev":"stop","t":%d,"agent_id":"W4","type":"fleet:superlite:final-reviewer","transcript":"/t.jsonl","last":"Verdict: APPROVED"}\n' % now_ms(5))
    assert run_final_review_check(repo).stdout == ""

def test_old_fleet_final_reviewer_stop_still_blocks(repo):
    big(repo)
    metrics(repo, {"ev": "stop", "t": now_ms(-3600), "agent_id": "W4", "type": "fleet:superlite:final-reviewer", "last": "Verdict: APPROVED"})
    assert json.loads(run_final_review_check(repo).stdout)["decision"] == "block"

@pytest.mark.parametrize("kind", ["fleet:superlite:implementer", "fleet:superlite:package-reviewer", "fleet:superlite:final-reviewer-x"])
def test_other_fleet_roles_do_not_count(repo, kind):
    big(repo)
    metrics(repo, {"ev": "stop", "t": now_ms(5), "agent_id": "W1", "type": kind})
    assert json.loads(run_final_review_check(repo).stdout)["decision"] == "block"


# ---- test_final_review_remote_1559
OLD = int((time.time() - 3600) * 1000)

FLEET_final_review_remote_1559 = "fleet:superlite:final-reviewer"

def new():
    return int(time.time() * 1000) + 5000

def rec(t=None, typ=FLEET_final_review_remote_1559, last="Verdict: APPROVED, 0 findings", ev="stop", compact=False, branch=None, **extra):
    d = {"ev": ev, "t": new() if t is None else t, "agent_id": "W5", "type": typ}
    if last is not None:
        d["last"] = last
    d.update(extra)
    if branch is not None:
        d["branch"] = branch
    return json.dumps(d, separators=(",", ":")) if compact else json.dumps(d)

def put_final_review_remote_1559(repo, rel, *lines):
    p = Path(repo) / ".superlite" / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(x + "\n" for x in lines))

def silent(repo):
    r = run_final_review_check(repo)
    assert r.returncode == 0
    warned = Path(repo) / ".superlite" / "final-review-warned"
    return r.stdout == "" and not (warned.exists() and "feat" in warned.read_text())

def blocked(repo):
    r = run_final_review_check(repo)
    return r.returncode == 0 and r.stdout != "" and json.loads(r.stdout)["decision"] == "block"

def test_remote_mirror_stop_with_verdict_is_silent(repo):
    big(repo)
    put_final_review_remote_1559(repo, "metrics.jsonl", rec(OLD, ev="launch", last=None))
    put_final_review_remote_1559(repo, "remote/W5/metrics.jsonl", rec())
    assert silent(repo)

def test_remote_mirror_compact_form_is_silent(repo):
    big(repo)
    put_final_review_remote_1559(repo, "remote/W2/metrics.jsonl", rec(compact=True))
    assert silent(repo)

def test_remote_mirror_stop_without_verdict_blocks(repo):
    big(repo)
    put_final_review_remote_1559(repo, "remote/W5/metrics.jsonl", rec(last="still working"))
    assert blocked(repo)

def test_second_mirror_folder_counts(repo):
    big(repo)
    put_final_review_remote_1559(repo, "remote/W1/metrics.jsonl", rec(typ="fleet:superlite:implementer"))
    put_final_review_remote_1559(repo, "remote/W7/metrics.jsonl", rec())
    assert silent(repo)

def test_kept_file_counts_without_metrics(repo):
    big(repo)
    put_final_review_remote_1559(repo, "final-reviews.jsonl", rec(typ="superlite:final-reviewer", last=None, branch="feat"))
    assert silent(repo)

def test_kept_fleet_line_needs_verdict(repo):
    big(repo)
    put_final_review_remote_1559(repo, "final-reviews.jsonl", rec(last="no verdict here", branch="feat"))
    assert blocked(repo)

def test_old_stop_in_every_file_blocks(repo):
    big(repo)
    put_final_review_remote_1559(repo, "metrics.jsonl", rec(OLD))
    put_final_review_remote_1559(repo, "final-reviews.jsonl", rec(OLD, branch="feat"))
    put_final_review_remote_1559(repo, "remote/W5/metrics.jsonl", rec(OLD))
    assert blocked(repo)

def test_remote_folder_without_metrics_blocks(repo):
    big(repo)
    (Path(repo) / ".superlite" / "remote" / "W3").mkdir(parents=True)
    put_final_review_remote_1559(repo, "remote/stray.jsonl", rec())
    assert blocked(repo)

def test_kept_line_of_another_branch_blocks(repo):
    big(repo)
    put_final_review_remote_1559(repo, "final-reviews.jsonl", rec(branch="other"))
    assert blocked(repo)

def test_kept_line_without_branch_blocks(repo):
    big(repo)
    put_final_review_remote_1559(repo, "final-reviews.jsonl", rec())
    assert blocked(repo)

def test_kept_line_of_this_branch_compact_form_is_silent(repo):
    big(repo)
    put_final_review_remote_1559(repo, "final-reviews.jsonl", rec(compact=True, branch="feat"))
    assert silent(repo)

def test_kept_line_branch_with_quote_is_matched(repo):
    git_final_review_check(repo, "switch", "-c", 'fe"at')
    big(repo)
    put_final_review_remote_1559(repo, "final-reviews.jsonl", rec(branch='fe"at'))
    assert run_final_review_check(repo).stdout == ""

def test_subagent_launch_line_does_not_count(repo):
    big(repo)
    put_final_review_remote_1559(repo, "metrics.jsonl", rec(typ="superlite:final-reviewer", ev="launch", last=None, agent_id="a1"))
    assert blocked(repo)

def test_verdict_outside_last_does_not_count(repo):
    big(repo)
    put_final_review_remote_1559(repo, "remote/W5/metrics.jsonl", rec(last="working", transcript="/t/Verdict:/x.jsonl"))
    assert blocked(repo)
    (Path(repo) / ".superlite" / "final-review-warned").unlink()  # one block per branch
    put_final_review_remote_1559(repo, "remote/W5/metrics.jsonl", rec(transcript="/t/Verdict:/x.jsonl", last="working", compact=True))
    assert blocked(repo)

def test_end_written_kept_line_is_silent(repo):
    import shutil
    import sys
    from helpers import SCRIPTS
    from superlite.gitops import run_archive
    big(repo)
    put_final_review_remote_1559(repo, "remote/W5/metrics.jsonl", rec())
    assert run_archive.keep_final_reviews(repo / ".superlite", "feat") == 1
    shutil.rmtree(repo / ".superlite" / "remote")
    assert silent(repo)

def test_default_time_is_taken_at_call_time(monkeypatch):
    later = time.time() + 60
    monkeypatch.setattr(time, "time", lambda: later)
    assert json.loads(rec())["t"] > later * 1000


# ---- test_final_reviewer_brief_564
# #564: a final reviewer whose brief names files to read or a search to run does it; the packet stays the default.
ROOT_final_reviewer_brief_564 = Path(__file__).resolve().parents[2]

REVIEWER = (ROOT_final_reviewer_brief_564 / "agents" / "final-reviewer.md").read_text(encoding="utf-8")

AGENTS_DOC = (ROOT_final_reviewer_brief_564 / "docs" / "skills-and-agents.md").read_text(encoding="utf-8")

R_BRIEF = ("- Your brief (the message, or the brief file sent as your packet) may name files to read or a search to run: "
           "read each named file to its end, and run each named search with Grep or Glob, also on the fast path, "
           "each with a `Checked:` line. A brief that names them overrides `nothing else` for exactly those; "
           "never answer that your role forbids them.")

def _frontmatter_description() -> str:
    head = REVIEWER.split("---", 2)[1]
    return next(ln for ln in head.splitlines() if ln.startswith("description:"))

def test_description_names_brief_files():
    desc = _frontmatter_description()
    assert "files its brief names" in desc
    assert "alone" not in desc

def test_brief_rule_follows_the_read_paragraph():
    lines = REVIEWER.splitlines()
    i = next(k for k, ln in enumerate(lines) if ln.startswith("Read `.superlite/review-packet.md` whole"))
    assert lines[i + 2] == R_BRIEF
    assert "no searching, no other reads" not in REVIEWER
    assert "Answer in one turn: no other searches or reads beyond the bounded checks below." in lines[i]


def test_bounded_checks_follow_the_brief_rule():  # #1950: a capped Grep, Glob or Read on a named risk, each with a Checked: line
    lines = REVIEWER.splitlines()
    i = next(k for k, ln in enumerate(lines) if ln.startswith("- Your brief (the message"))
    rule = lines[i + 2]
    assert rule.startswith("- Bounded checks: ")
    for s in ("concrete risk you can name", "at most 5 Grep, Glob or Read calls", "`Checked:` line", "Never browse the codebase",
              "never replace reading the packet to its last line"):
        assert s in rule, s

def test_checked_lines_cover_brief_files_and_searches():
    checked = next(ln for ln in REVIEWER.splitlines() if ln.startswith("After the findings, add `Checked:`"))
    assert "per brief file or search (`src/a.py: read`)" in checked

def test_contract_still_holds():
    assert "nothing else" in REVIEWER and "read <path> in full" in REVIEWER and "may read" in REVIEWER
    assert "tools: Read, Grep, Glob" in REVIEWER and "$SL" not in REVIEWER

def test_agents_doc_names_brief_files():
    line = next(ln for ln in AGENTS_DOC.splitlines() if ln.startswith("- `final-reviewer`"))
    assert "reads only the review packet" not in line
    assert "the review packet and any file or search its brief names" in line


# ---- test_final_reviewer_long_reads_1582
# #1582: the final reviewer reads long files in parts with offsets and counts the tests shard read at its End line.
ROOT_final_reviewer_long_reads_1582 = Path(__file__).resolve().parents[2]

REVIEWER_final_reviewer_long_reads_1582 = (ROOT_final_reviewer_long_reads_1582 / "agents" / "final-reviewer.md").read_text(encoding="utf-8")

def test_reviewer_reads_long_files_in_parts():
    assert "Read on with an offset" in REVIEWER_final_reviewer_long_reads_1582
    assert "one Read per such file" not in REVIEWER_final_reviewer_long_reads_1582
    assert "only when a Read was refused" in REVIEWER_final_reviewer_long_reads_1582

def test_shard_rule_names_the_end_line():
    assert "End of shard (N lines)" in REVIEWER_final_reviewer_long_reads_1582

def test_shard_left_out_files_still_count():
    shard = next(ln for ln in REVIEWER_final_reviewer_long_reads_1582.splitlines() if ln.startswith("- A `Tests shard:`"))
    assert "Left out:" in shard and "unverified" in shard

def test_section_0e_named():
    assert "0e" in REVIEWER_final_reviewer_long_reads_1582


# ---- test_final_reviewer_packet_builder_1616
ROOT_final_reviewer_packet_builder_1616 = Path(__file__).resolve().parents[2]

AGENT = (ROOT_final_reviewer_packet_builder_1616 / "agents" / "final-reviewer.md").read_text(encoding="utf-8")

INLINE = "`sl plan_tools packet --inline --spec <spec.md> --base <start-sha>`"

def description():
    head = AGENT.split("---\n", 2)[1]
    line = next(l for l in head.splitlines() if l.startswith("description: "))
    return line[len("description: "):]

def test_description_names_the_packet_builder_1616():
    d = description()
    assert "Reviews from .superlite/review-packet.md, written by `sl plan_tools packet` (an inline build runs " + INLINE + ")," in d
    assert ": " not in d and " #" not in d

def test_body_names_the_packet_builder_1616():
    body = AGENT.split("---\n", 2)[2]
    assert "`sl plan_tools packet` writes `.superlite/review-packet.md`; an inline build runs " + INLINE + "." in body
    assert "$SL" not in AGENT

def test_later_round_never_takes_the_fast_path_1604():
    fast = next(l for l in AGENT.splitlines() if l.startswith("- Fast path:"))
    assert fast.endswith("A packet with section 0b (a later round) never takes it either.")


# ---- test_finding_check
Q = "for i in range(n - 1):"

def test_normalize_and_fingerprint():
    assert fc.normalize("  `for i in   range(n - 1):` ") == Q
    a = fc.fingerprint("src/a.py", Q)
    assert a == fc.fingerprint("src/a.py", "  for i in  range(n - 1): ")
    assert len(a) == 10 and a == a.lower() and all(c in "0123456789abcdef" for c in a)
    assert fc.fingerprint("src/a.py", "", "off by one") != fc.fingerprint("src/a.py", "off by one")

def _repo(tmp_path, text, name="src/a.py"):
    p = tmp_path / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="")
    return tmp_path

def test_verify_matches_part_of_a_line_whitespace_blind_case_sensitive(tmp_path):
    root = _repo(tmp_path, "x\nfor i in  range(n - 1):\n")
    assert fc.verify(root, {"file": "src/a.py", "line": 2, "quote": "range(n - 1)"})["state"] == "verified"
    assert fc.verify(root, {"file": "src/a.py", "line": 2, "quote": "Range(n - 1)"})["state"] == "unverified"

def test_verify_window_and_moved(tmp_path):
    lines = ["pad"] * 100
    lines[11] = Q
    lines[79] = Q
    root = _repo(tmp_path, "\n".join(lines) + "\n")
    f = {"file": "src/a.py", "line": 14, "quote": Q}
    assert fc.verify(root, f) == {"state": "verified", "line": 12, "reason": ""}
    lines[11] = "pad"
    root = _repo(tmp_path, "\n".join(lines) + "\n")
    assert fc.verify(root, f) == {"state": "moved", "line": 80, "reason": "quote found at line 80"}
    lines[89] = Q
    lines[69] = Q
    root = _repo(tmp_path, "\n".join(lines) + "\n")
    assert fc.verify(root, f)["line"] == 70
    lines = ["pad"] * 100
    root = _repo(tmp_path, "\n".join(lines) + "\n")
    assert fc.verify(root, f) == {"state": "unverified", "line": 14, "reason": "quote not in file"}

def test_verify_reasons(tmp_path):
    root = _repo(tmp_path, "hello world\n")
    v = lambda **k: fc.verify(root, {"file": "src/a.py", "line": 1, **k})["reason"]  # noqa: E731
    assert v() == "no quote"
    assert v(quote="  ") == "no quote"
    assert v(quote="hell") == "quote too short"
    assert v(quote="12345") == "quote too short"
    assert fc.verify(root, {"file": "nope.py", "line": 1, "quote": "hello world"})["reason"] == "file not found"
    big = root / "big.py"
    big.write_bytes(b"a" * (2 * 1024 * 1024 + 1))
    assert fc.verify(root, {"file": "big.py", "line": 1, "quote": "aaaaaaaa"})["reason"] == "file too large"
    assert v(quote="not here") == "quote not in file"

def test_verify_refuses_paths_outside_the_root(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "out.py"
    outside.write_text("secret line here\n")
    (root / "link.py").symlink_to(outside)
    for f in ("../out.py", str(outside), "link.py"):
        r = fc.verify(root, {"file": f, "line": 1, "quote": "secret line here"})
        assert r["state"] == "unverified" and r["reason"] == "outside root"

def test_verify_reads_crlf_and_bad_utf8(tmp_path):
    p = tmp_path / "a.py"
    p.write_bytes(b"one\r\nbad \xff byte\r\nfor i in range(n - 1):\r\n")
    r = fc.verify(tmp_path, {"file": "a.py", "line": 3, "quote": Q})
    assert r == {"state": "verified", "line": 3, "reason": ""}

def test_ledger_append_load_and_bad_lines(tmp_path):
    assert fc.LEDGER == "findings.jsonl"
    fc.append(tmp_path, {"round": 1, "fp": "a"})
    fc.append(tmp_path, {"round": 2, "fp": "b"})
    with open(tmp_path / fc.LEDGER, "a") as f:
        f.write("garbage\n")
    assert fc.load(tmp_path) == [{"round": 1, "fp": "a"}, {"round": 2, "fp": "b"}]
    assert fc.load(tmp_path / "none") == []
    assert fc.next_round([]) == 1
    assert fc.next_round([{"round": 2}]) == 3

def test_prior_ignores_unverified_rows():
    rows = [{"fp": "ab12", "state": "routed", "n": 1}, {"fp": "ab12", "state": "dismissed", "n": 2},
            {"fp": "ab12", "state": "unverified", "n": 3}, {"fp": "zz", "state": "routed"}]
    assert fc.prior(rows, "ab12")["n"] == 2
    assert fc.prior(rows, "q") is None
    assert fc.prior([{"fp": "ab12", "state": "unverified"}], "ab12") is None

def test_non_string_fields_do_not_raise(tmp_path):
    root = _repo(tmp_path, "hello world\n")
    assert fc.normalize(None) == ""
    assert fc.fingerprint(None, None, None) == fc.fingerprint("", "", "")
    assert fc.fingerprint("a", 12345678) == fc.fingerprint("a", "12345678")
    r = fc.verify(root, {"file": "src/a.py", "line": 1, "quote": ["hello world"]})
    assert r["state"] == "unverified"
    assert fc.verify(root, {"file": "src/a.py", "line": 1, "quote": 12345678})["reason"] == "quote not in file"


# ---- test_findings_route
def f(file, line, tier, problem="p", fix="x", quote=None):
    return {"file": file, "line": line, "problem": problem, "fix": fix, "tier": tier, "quote": f"code at {line}" if quote is None else quote}

def put_findings_route(root, file, line, text):
    """Make `file` (relative to root, or absolute) hold `text` on `line`; other lines are kept or blank."""
    p = Path(str(file).removeprefix("./"))
    p = p if p.is_absolute() else root / p
    rows = p.read_text().split("\n") if p.exists() else []
    rows += [""] * (line - len(rows))
    rows[line - 1] = text
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(rows))

@pytest.fixture
def run_findings_route(tmp_path):
    root = tmp_path / "repo"; sd = root / ".superlite"; (sd / "fleet" / "reports").mkdir(parents=True)
    plan = make_plan(root, [{"id": "T1", "owns": "src/a.py, tests/test_a.py"}, {"id": "T2", "owns": "src/b.py, src/c.py"}, {"id": "T3", "owns": "src/d.py"}])
    def report(label, items):
        for it in items:
            if it.get("quote"):
                put_findings_route(root, it["file"], it["line"], it["quote"])
        p = sd / "fleet" / "reports" / f"{label}.json"
        p.write_text(json.dumps({"id": "W4", "label": label, "status": "CHANGES_REQUESTED", "findings": items, "valid": True}))
        return str(p)
    return root, sd, plan, report

def test_groups_by_owning_task_with_the_highest_tier(run_findings_route):
    root, sd, plan, report = run_findings_route
    r1 = report("FR1", [f("src/a.py", 12, 1, "off by one", "use <="), f("src/b.py", 3, 1), f("src/c.py", 9, 3)])
    r2 = report("R-T1", [f("src/a.py", 12, 1, "off by one", "use <="), f("tests/test_a.py", 4, 2)])
    lines = findings.route(sd, plan, [r1, r2], "/sl/sl")
    b = sd.resolve() / "briefs"
    assert lines == [f"fixer tier=sonnet-high brief={b / 'fix-F-T1-1.md'} files=src/a.py,tests/test_a.py task=T1",
                     f"fixer tier=opus brief={b / 'fix-F-T2-1.md'} files=src/b.py,src/c.py task=T2"]
    t1 = (b / "fix-F-T1-1.md").read_text()
    assert "- F-T1-1 src/a.py:12 - off by one - use <= (tier 1, from FR1)" in t1 and "- F-T1-2 tests/test_a.py:4 - p - x (tier 2, from R-T1)" in t1
    assert "F-T1-3" not in t1 and f"PLAN={plan.resolve()}" in t1 and f"/sl/sl commit_task T1 --fix F-T1-1,F-T1-2 --plan {plan.resolve()}" in t1 and ".superlite/fixes/<id>.md" in t1

def test_ids_continue_after_earlier_rounds(run_findings_route):
    root, sd, plan, report = run_findings_route
    (sd / "fixes").mkdir(); (sd / "fixes" / "F-T3-2.md").write_text("# F-T3-2 · tier 1 · round 1 · NOT_FIXED\n")
    assert findings.route(sd, plan, [report("FR2", [f("src/d.py", 5, 1)])], "/sl/sl") == [
        f"fixer tier=sonnet brief={sd.resolve() / 'briefs' / 'fix-F-T3-3.md'} files=src/d.py task=T3"]

def test_unowned_and_absolute_paths(run_findings_route):
    root, sd, plan, report = run_findings_route
    lines = findings.route(sd, plan, [report("FR1", [f(str(root / "src" / "d.py"), 1, 1), f("./scripts/x.py", 2, 1)])], "/sl/sl")
    assert lines == [f"fixer tier=sonnet brief={sd.resolve() / 'briefs' / 'fix-F-T3-1.md'} files=scripts/x.py,src/d.py task=T3"]
    assert "/sl/sl commit_task T3 --claim scripts/x.py --ruling" in (sd / "briefs" / "fix-F-T3-1.md").read_text()

def test_no_findings_and_bad_report(run_findings_route, capsys):
    root, sd, plan, report = run_findings_route
    assert findings.route(sd, plan, [report("FR3", [])], "/sl/sl") == []
    assert findings.main(["route", "--plan", str(plan), report("FR3", [])]) == 0 and capsys.readouterr().out.strip() == "findings: none"
    assert findings.main(["route", "--plan", str(plan), str(sd / "missing.json")]) == 2 and "cannot read report" in capsys.readouterr().err


# ---- test_findings_brief_603
# #603 #596: fixer briefs copy the standing note, name the worktree sl, carry the format and checkpoint rules; --also adds files.
TOOL = "skills/subagent-driven-development/scripts"

LEAD_findings_brief_603 = (f"# Lead brief: B1 (x)\nMax's decisions: none\n{bb.NOTE_HEAD}\n    run_tests -m is refused for now\n    second line\n"
        "Rulings from shipped batches: none\n")

NOTE_findings_brief_603 = f"{bb.NOTE_HEAD}\n    run_tests -m is refused for now\n    second line\n"

def brief_findings_brief_603(sd, name):
    return (sd / "briefs" / name).read_text(encoding="utf-8")

def test_brief_copies_the_standing_note(run_findings_route):
    root, sd, plan, report = run_findings_route
    (sd / "briefs").mkdir()
    (sd / "briefs" / "lead.md").write_text(LEAD_findings_brief_603, encoding="utf-8")
    findings.route(sd, plan, [report("FR1", [f("src/a.py", 1, 1)])], "/sl/sl")
    text = brief_findings_brief_603(sd, "fix-F-T1-1.md")
    assert NOTE_findings_brief_603 in text and text.index(NOTE_findings_brief_603) < text.index("Findings:")
    assert "Rulings from shipped batches" not in text and "Max's decisions" not in text

def test_no_lead_brief_no_note_and_no_worktree_sl(run_findings_route):
    root, sd, plan, report = run_findings_route
    findings.route(sd, plan, [report("FR1", [f("src/a.py", 1, 1)])], "/sl/sl")
    text = brief_findings_brief_603(sd, "fix-F-T1-1.md")
    assert bb.NOTE_HEAD not in text and "Worktree sl" not in text
    assert findings.standing_note(sd) == []

def test_coordinator_brief_gets_the_note_and_format_rule_only(run_findings_route):
    root, sd, plan, report = run_findings_route
    (sd / "briefs").mkdir()
    (sd / "briefs" / "lead.md").write_text(LEAD_findings_brief_603, encoding="utf-8")
    (sd / "fleet.json").write_text(json.dumps({"workers": {"W1": {"state": "busy", "role": "implementer", "task": "T1"}}}))
    findings.route(sd, plan, [report("FR1", [f("src/a.py", 1, 1)])], "/sl/sl")
    text = brief_findings_brief_603(sd, "fix-F-C-1.md")
    assert NOTE_findings_brief_603 in text and findings.FORMAT_RULE in text and findings.CHECKPOINT_RULE not in text

def test_brief_names_the_worktree_sl_for_a_tool_file(run_findings_route):
    root, sd, plan, report = run_findings_route
    sl = root / TOOL / "sl"
    sl.parent.mkdir(parents=True)
    sl.write_text("#!/bin/sh\n", encoding="utf-8")
    findings.route(sd, plan, [report("FR1", [f(f"{TOOL}/findings.py", 3, 1)])], "/sl/sl")
    text = brief_findings_brief_603(sd, "fix-F-T3-1.md")
    want = f"Worktree sl (live checks of the tools this fix touches: findings; type it literally): {root.resolve() / TOOL / 'sl'}"
    assert want in text and fleet_io.WORKTREE_REST in text

def test_task_brief_says_checkpoints_are_hidden_and_formats_own_files(run_findings_route, monkeypatch):
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "0")
    root, sd, plan, report = run_findings_route
    findings.route(sd, plan, [report("FR1", [f("src/a.py", 1, 1)])], "/sl/sl")
    text = brief_findings_brief_603(sd, "fix-F-T1-1.md")
    assert findings.FORMAT_RULE in text and findings.CHECKPOINT_RULE in text
    assert text.index(findings.CHECKPOINT_RULE) > text.index("Commit: `/sl/sl commit_task T1")
    for s in ("only when the project names a format command", "the files you changed", "never run it over the whole tree",
              "takes no paths", "the coordinator's, once at the final-review gate", "run no formatter at all"):
        assert s in findings.FORMAT_RULE
    for s in ("hidden checkpoint", "refs/superlite/", "stay modified in `git status`", "normal"):
        assert s in findings.CHECKPOINT_RULE

def test_also_file_joins_the_one_brief_with_a_claim_line(run_findings_route):
    root, sd, plan, report = run_findings_route
    lines = findings.route(sd, plan, [report("FR1", [f("src/a.py", 1, 1)])], "/sl/sl", also=["src/b.py"])
    b = sd.resolve() / "briefs"
    assert lines == [f"fixer tier=sonnet brief={b / 'fix-F-T1-1.md'} files=src/a.py,src/b.py task=T1"]
    text = (b / "fix-F-T1-1.md").read_text(encoding="utf-8")
    assert "Extra files (findings route --also; the fix may edit them too): src/b.py" in text
    assert f'/sl/sl commit_task T1 --claim src/b.py --ruling "{findings.ALSO_RULING}" --plan {plan.resolve()}' in text

def test_also_with_several_briefs_needs_a_task(run_findings_route):
    root, sd, plan, report = run_findings_route
    r = report("FR1", [f("src/a.py", 1, 1), f("src/d.py", 2, 1)])
    msg = "--also src/c.py needs one task brief; this call writes 2 (T1, T3): pass --also Tn=src/c.py"
    with pytest.raises(findings.AlsoError, match=re.escape(msg)):
        findings.route(sd, plan, [r], "/sl/sl", also=["src/c.py"])
    assert sorted(sd.glob("briefs/fix-*.md")) == []
    with pytest.raises(findings.AlsoError, match=re.escape("--also T2=src/c.py: T2 gets no brief in this call (T1, T3)")):
        findings.route(sd, plan, [r], "/sl/sl", also=["T2=src/c.py"])
    lines = findings.route(sd, plan, [r], "/sl/sl", also=["T3=src/c.py"])
    assert [ln.split(" files=")[1] for ln in lines] == ["src/a.py task=T1", "src/c.py,src/d.py task=T3"]

def test_cli_also_error_exits_2(run_findings_route, capsys):
    root, sd, plan, report = run_findings_route
    r = report("FR1", [f("src/a.py", 1, 1)])
    assert findings.main(["route", "--plan", str(plan), "--also", "T2=src/c.py", r]) == 2
    assert "error: --also T2=src/c.py: T2 gets no brief in this call (T1)" in capsys.readouterr().err
    assert findings.main(["route", "--plan", str(plan), "--also", "src/c.py", r]) == 0

def test_task_brief_has_no_checkpoint_rule_with_autocommit_on(run_findings_route, monkeypatch):
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "1")
    root, sd, plan, report = run_findings_route
    findings.route(sd, plan, [report("FR1", [f("src/a.py", 1, 1)])], "/sl/sl")
    text = brief_findings_brief_603(sd, "fix-F-T1-1.md")
    assert findings.FORMAT_RULE in text and findings.CHECKPOINT_RULE not in text


# ---- test_findings_brief_text_1243
# A fix brief's and a rounds file's reviewer text is text to the #1015 brief check (#1243).
@pytest.fixture
def out(run_findings_route, monkeypatch):
    root, sd, plan, report = run_findings_route
    tmp = root.parent.resolve()
    monkeypatch.setenv("HOME", str(tmp / "home"))
    monkeypatch.setattr(fleet_roles, "SKILLS", tmp / "plug" / "skills")
    other = tmp / "home" / "github" / "other"
    (other / "src").mkdir(parents=True)
    (other / "src" / "a.py").write_text("a\n")
    return root, sd, plan, report, other

def L(**kw):
    return findings.finding_line({"id": "F-1", "file": "a.py", "line": 3, "problem": "p", "fix": "f", "tier": 1, "label": "R1", **kw})

def test_unquoted_blanks_finding_problem_and_fix_1243():
    assert findings.unquoted(L(problem="cd ~/github/other first", fix="see /tmp/y")) == "- F-1 a.py:3 -  (tier 1, from R1)"
    full = L(problem="cd ~/github/other first", fix="see /tmp/y", quote="q", fp="ab12", repeat="F-0", tier=2)
    assert findings.unquoted(full) == "- F-1 a.py:3 -  (tier 2, from R1, repeat of F-0) quote: `` fp: ab12"

def test_unquoted_blanks_through_the_last_tier_tail_1243():
    assert findings.unquoted(L(problem="x (tier 1, from Z) y ~/o", fix="z")) == "- F-1 a.py:3 -  (tier 1, from R1)"

def test_unquoted_blanks_rounds_problem_1243():
    row = {"round": 1, "id": "F-1", "file": "a.py", "line": 3, "problem": "cd ~/github/other", "tier": 1, "fp": "ab12", "state": "routed"}
    assert findings.unquoted(findings.rounds_text([row])) == "## Round 1\n\n- F-1 a.py:3 -  (tier 1) fp ab12: routed\n"

def test_unquoted_keeps_file_and_other_lines_1243():
    assert findings.unquoted(L(file="/o/x.py")).startswith("- F-1 /o/x.py:3 - ")
    for text in ("- Read ~/x (tier 1, from R1)", "- note ~/x - y", "a\nb\n"):
        assert findings.unquoted(text) == text

def test_route_brief_with_outside_example_paths_passes_1243(out):
    root, sd, plan, report, other = out
    r = report("FR1", [f("src/a.py", 12, 1, problem=f"run `cd {other}` first", fix=f"compare with {other}/src/a.py")])
    lines = findings.route(sd, plan, [r], "/sl/sl")
    assert len(lines) == 1
    brief = sd / "briefs" / "fix-F-T1-1.md"
    assert str(other) in brief.read_text(encoding="utf-8")
    assert fleet_io.brief_refusal(sd, brief, "fixer") is None
    with brief.open("a", encoding="utf-8") as fh:
        fh.write(f"Read {other}/src/a.py\n")
    assert fleet_io.brief_refusal(sd, brief, "fixer").startswith("error: brief ")

def test_rounds_file_with_outside_example_paths_passes_1243(out):
    root, sd, plan, report, other = out
    r = report("FR1", [f("src/a.py", 12, 1, problem=f"run `cd {other}` first", fix=f"compare with {other}/src/a.py")])
    findings.route(sd, plan, [r], "/sl/sl")
    rounds = sd / "briefs" / "rounds.md"
    assert findings.main(["rounds", "--plan", str(plan), "--out", str(rounds)]) == 0
    assert str(other) in rounds.read_text(encoding="utf-8")
    assert fleet_io.brief_refusal(sd, rounds, "final-reviewer") is None


# ---- test_findings_carried_fp_1549
# #1549: findings route takes a report finding's carried `fp` when the ledger holds it for the same file.
GAP = "missing seam: parse() has no public entry; evidence: probe p3 raised KeyError"

FP0 = fc.fingerprint("src/a.py", "", "p wrong")

S1 = ("A finding you report open keeps its brief line's file and copies that line's `fp:` value into its JSON finding as "
      "`\"fp\"`, so `findings route` matches it to the finding it reports on (#1549).")

S2 = ("A report finding's `fp` (a fixer copies its brief line's `fp:`) is its fingerprint when a routed, plan-gap or "
      "dismissed ledger row of the same file holds it; otherwise the file and quote (the problem text when unquoted) make it.")

S3 = ("; a finding whose problem starts `missing seam:` (a fixer's plan gap) prints `PLAN GAP <fp> <id> ...` on stderr, gets no "
      "brief and keeps its tier, and `findings dismiss <fp> --ruling \"deferred: ...\"` records a deferred fix as well as a ruled "
      "no-defect (#1522); a report finding's `fp` (a fixer copies its brief line's `fp:`) is its fingerprint when a routed, "
      "plan-gap or dismissed row of the same file holds it, so a rewritten unquoted finding keeps its id and `findings dismiss` "
      "closes the original (#1549)")

S3B = ("; a finding whose problem starts `missing seam:` (a fixer's plan gap) prints `PLAN GAP <fp> <id> ...` on stderr, gets no "
       "brief and keeps its tier, and `findings dismiss <fp> --ruling \"deferred: ...\" --plan PLAN` with that line's fp records a "
       "deferred fix as well as a ruled no-defect (#1522); a verified report finding's `fp` (a fixer copies its brief line's `fp:`) "
       "is its fingerprint when a routed, plan-gap or dismissed row of the same file holds it, so a rewritten unquoted plan gap "
       "keeps the original's id and tier and its dismissal closes the original, and an ordinary repeat follows the repeat rules "
       "above (#1549)")

LEN_BEFORE = 6  # len(shared_lines) before the #1549 edit

def _round_one(run, tier=1, extra=()):
    root, sd, plan, report = run
    lines = findings.route(sd, plan, [report("R1", [f("src/a.py", 3, tier, "p wrong", "x", ""), *extra])], "/sl/sl")
    assert any("fix-F-T1-1.md" in ln for ln in lines)
    return lines

def _gap(report, carried, label="F-T1-1"):
    return report(label, [f("src/a.py", 3, 1, GAP, "", "") | {"fp": carried}])

def _gap_lines(capsys):
    return [ln for ln in capsys.readouterr().err.splitlines() if ln.startswith("PLAN GAP")]

def test_unquoted_gap_with_carried_fp_keeps_id_and_tier(run_findings_route, capsys):
    root, sd, plan, report = run_findings_route
    _round_one(run_findings_route, tier=2)
    capsys.readouterr()
    lines = findings.route(sd, plan, [_gap(report, FP0)], "/sl/sl")
    assert not any(ln.startswith("fixer") for ln in lines)
    err = _gap_lines(capsys)
    assert len(err) == 1 and err[0].startswith(f"PLAN GAP {FP0} F-T1-1 src/a.py:3")
    row = [r for r in fc.load(sd) if r.get("fp") == FP0][-1]
    assert (row["state"], row["id"], int(row["tier"])) == ("plan-gap", "F-T1-1", 2)

def test_dismissing_the_carried_gap_drops_a_later_repeat(run_findings_route, capsys):
    root, sd, plan, report = run_findings_route
    _round_one(run_findings_route)
    capsys.readouterr()
    findings.route(sd, plan, [_gap(report, FP0)], "/sl/sl")
    printed = _gap_lines(capsys)[0].split()[2]
    assert findings.dismiss(sd, printed, "deferred: missing seam parse()") == (0, f"dismissed {FP0}")
    for rep in (report("R2", [f("src/a.py", 3, 1, "p wrong", "x", "")]), _gap(report, FP0, "F-T1-1b")):
        assert findings.route(sd, plan, [rep], "/sl/sl") == []
        assert f"DISMISSED {FP0}" in capsys.readouterr().err

def test_carried_fp_is_normalized(run_findings_route, capsys):
    root, sd, plan, report = run_findings_route
    _round_one(run_findings_route)
    capsys.readouterr()
    findings.route(sd, plan, [_gap(report, " " + FP0.upper() + " ")], "/sl/sl")
    err = _gap_lines(capsys)
    assert len(err) == 1 and err[0].startswith(f"PLAN GAP {FP0} F-T1-1")

def test_unknown_carried_fp_falls_back(run_findings_route, capsys):
    root, sd, plan, report = run_findings_route
    _round_one(run_findings_route)
    capsys.readouterr()
    findings.route(sd, plan, [_gap(report, "0123456789")], "/sl/sl")
    err = _gap_lines(capsys)
    assert len(err) == 1 and err[0].startswith(f"PLAN GAP {fc.fingerprint('src/a.py', '', GAP)} - src/a.py:3")

@pytest.mark.parametrize("bad", ["abc", 12345, None, FP0 + "0", "zzzzzzzzzz"])
def test_malformed_carried_fp_is_ignored(run_findings_route, capsys, bad):
    root, sd, plan, report = run_findings_route
    _round_one(run_findings_route)
    capsys.readouterr()
    findings.route(sd, plan, [_gap(report, bad)], "/sl/sl")
    err = _gap_lines(capsys)
    assert len(err) == 1 and f"PLAN GAP {fc.fingerprint('src/a.py', '', GAP)} " in err[0] and FP0 not in err[0]

def test_carried_fp_of_another_file_is_ignored(run_findings_route, capsys):
    root, sd, plan, report = run_findings_route
    _round_one(run_findings_route, extra=[f("src/b.py", 4, 1, "q wrong", "y", "")])
    fpb = fc.fingerprint("src/b.py", "", "q wrong")
    findings.dismiss(sd, fpb, "no defect")
    capsys.readouterr()
    lines = findings.route(sd, plan, [report("R2", [f("src/a.py", 7, 1, "new bug", "z", "") | {"fp": fpb}])], "/sl/sl")
    fixers = [ln for ln in lines if ln.startswith("fixer")]
    assert len(fixers) == 1 and fixers[0].startswith("fixer tier=sonnet ") and fixers[0].endswith("task=T1")
    assert f"DISMISSED {fpb}" not in capsys.readouterr().err

def test_ordinary_carried_finding_is_a_repeat(run_findings_route):
    root, sd, plan, report = run_findings_route
    _round_one(run_findings_route)
    lines = findings.route(sd, plan, [report("F-T1-1", [f("src/a.py", 3, 1, "still wrong after the fix", "x", "") | {"fp": FP0}])], "/sl/sl")
    fixers = [ln for ln in lines if ln.startswith("fixer")]
    assert len(fixers) == 1 and fixers[0].startswith("fixer tier=sonnet-high ")
    brief = fixers[0].split(" brief=")[1].split(" ")[0]
    line = next(ln for ln in open(brief, encoding="utf-8").read().splitlines() if "still wrong after the fix" in ln)
    assert "repeat of F-T1-1" in line and line.endswith(f"fp: {FP0}")

def test_fix_brief_carries_the_fp_sentence():
    parts = findings.shared_lines("/abs/sl")
    text = "\n".join(parts)
    assert text.count(S1) == 1
    line = next(ln for ln in parts if ln.startswith("Per finding:"))
    assert line.count(" " + S1 + " Seams (") == 1
    assert line.endswith("(a plan gap the coordinator rules on).")
    assert len(parts) == LEN_BEFORE

def test_docstring_and_tools_row_name_the_carried_fp():
    assert findings.__doc__.count(S2) == 1
    tools = Path(__file__).resolve().parents[2] / "docs" / "tools.md"
    row = next(ln for ln in tools.read_text(encoding="utf-8").splitlines() if ln.startswith("| `findings` | "))
    assert row.count(S3B) == 1 and row.endswith(S3B + " |")
    assert "so a rewritten unquoted finding keeps its id" not in row

def test_unverified_finding_keeps_its_own_fp(run_findings_route, capsys):
    root, sd, plan, report = run_findings_route
    _round_one(run_findings_route, extra=[f("src/b.py", 4, 1, "q wrong", "y", "")])
    fpb = fc.fingerprint("src/b.py", "", "q wrong")
    capsys.readouterr()
    findings.route(sd, plan, [report("FR2", [f("src/a.py", 7, 1, "new bug", "z", "") | {"fp": fpb}])], "/sl/sl")
    assert "UNVERIFIED src/a.py:7" in capsys.readouterr().err
    rows = fc.load(sd)
    assert not [r for r in rows if r.get("fp") == fpb and r.get("file") == "src/a.py"]
    assert [r for r in rows if r.get("state") == "unverified"][-1]["fp"] == fc.fingerprint("src/a.py", "", "new bug")

def test_carried_fp_of_an_unverified_row_of_the_same_file_falls_back(run_findings_route, capsys):
    root, sd, plan, report = run_findings_route
    findings.route(sd, plan, [report("FR1", [f("src/a.py", 3, 1, "p wrong", "x", "")])], "/sl/sl")
    assert "UNVERIFIED src/a.py:3" in capsys.readouterr().err
    assert [r["state"] for r in fc.load(sd) if r.get("fp") == FP0] == ["unverified"]
    findings.route(sd, plan, [_gap(report, FP0)], "/sl/sl")
    err = _gap_lines(capsys)
    assert len(err) == 1 and err[0].startswith(f"PLAN GAP {fc.fingerprint('src/a.py', '', GAP)} - src/a.py:3")
    assert FP0 not in err[0]

@pytest.mark.parametrize("flip", [False, True])
def test_two_carried_gaps_with_one_text_keep_both_fps(run_findings_route, capsys, flip):
    root, sd, plan, report = run_findings_route
    _round_one(run_findings_route, extra=[f("src/a.py", 3, 1, "q wrong", "x", "")])
    fp1 = fc.fingerprint("src/a.py", "", "q wrong")
    capsys.readouterr()
    items = [f("src/a.py", 3, 1, GAP, "", "") | {"fp": FP0}, f("src/a.py", 3, 1, GAP, "", "") | {"fp": fp1}]
    findings.route(sd, plan, [report("F-T1-1", items[::-1] if flip else items)], "/sl/sl")
    err = _gap_lines(capsys)
    assert any(ln.startswith(f"PLAN GAP {FP0} F-T1-1 ") for ln in err)
    assert any(ln.startswith(f"PLAN GAP {fp1} F-T1-2 ") for ln in err)

@pytest.mark.parametrize("flip", [False, True])
def test_carried_fp_survives_an_uncarried_duplicate(run_findings_route, capsys, flip):
    root, sd, plan, report = run_findings_route
    _round_one(run_findings_route)
    capsys.readouterr()
    items = [f("src/a.py", 3, 1, GAP, "", ""), f("src/a.py", 3, 1, GAP, "", "") | {"fp": FP0}]
    findings.route(sd, plan, [report("F-T1-1", items[::-1] if flip else items)], "/sl/sl")
    assert any(ln.startswith(f"PLAN GAP {FP0} F-T1-1 ") for ln in _gap_lines(capsys))

def test_ordinary_carried_repeat_after_a_gap_keeps_the_gap_tier(run_findings_route):
    root, sd, plan, report = run_findings_route
    _round_one(run_findings_route, tier=2)
    findings.route(sd, plan, [_gap(report, FP0)], "/sl/sl")
    lines = findings.route(sd, plan, [report("R2", [f("src/a.py", 3, 1, "still wrong", "x", "") | {"fp": FP0}])], "/sl/sl")
    fixers = [ln for ln in lines if ln.startswith("fixer")]
    assert len(fixers) == 1 and fixers[0].startswith("fixer tier=sonnet-high ")
    brief = fixers[0].split(" brief=")[1].split(" ")[0]
    line = next(ln for ln in open(brief, encoding="utf-8").read().splitlines() if "still wrong" in ln)
    assert "repeat of F-T1-1" in line


# ---- test_findings_claim_quote_1214
# #1214: the brief's --claim hints quote a spaced path, so it stays one argument.
def test_claim_hints_quote_a_spaced_path_1214(tmp_path):
    task = SimpleNamespace(id="T1", owns=["src/a.py"], cmd=None)
    item = {"id": "F-T1-1", "file": "zz/a b.txt", "line": 1, "problem": "p", "fix": "x", "tier": 1, "label": "FR1"}
    text = findings.brief_text("/sl/sl", Path("/plan"), task, [item], 1, extras=["yy/c d.txt"], checkpoints={}, root=tmp_path)
    claims = [ln for ln in text.splitlines() if ln.startswith("Before committing")]
    assert len(claims) == 2
    for ln, path in zip(claims, ("zz/a b.txt", "yy/c d.txt")):
        assert f"--claim {shlex.quote(path)} --ruling" in ln


# ---- test_findings_format_rule_1470
# #1470 (B465): the fixer format rule is conditional; a project that names no format command runs no formatter.
ROOT_findings_format_rule_1470 = SCRIPTS_brief_corrections.parents[2]

RULE = ("Formatting: only when the project names a format command (its AGENTS.md, CLAUDE.md or scripts), and then only the lines of "
        "your fix: pass it only the paths of the files you changed, never run it over the whole tree, and leave a file unformatted when "
        "it would change lines outside your fix (preview with its check or diff mode); a format command that takes no paths is the "
        "coordinator's, once at the final-review gate. A project that names no format command: run no formatter at all, not even one "
        "you pick yourself (B416: a fixer ran a formatter over a whole 3,006-line file outside its fix).")

def brief_findings_format_rule_1470(sd, name):
    return (sd / "briefs" / name).read_text(encoding="utf-8")

def test_format_rule_text():
    assert findings.FORMAT_RULE == RULE

def test_rule_is_conditional():
    for s in ("only when the project names a format command", "only the lines of your fix", "never run it over the whole tree",
              "A project that names no format command: run no formatter at all", "not even one you pick yourself", "B416",
              "a format command that takes no paths is the coordinator's, once at the final-review gate"):
        assert s in findings.FORMAT_RULE
    assert "Format only the files you changed" not in findings.FORMAT_RULE

def test_task_brief_without_format_command(run_findings_route):
    root, sd, plan, report = run_findings_route
    findings.route(sd, plan, [report("FR1", [f("src/a.py", 1, 1)])], "/sl/sl")
    text = brief_findings_format_rule_1470(sd, "fix-F-T1-1.md")
    assert text.count(findings.FORMAT_RULE) == 1
    assert text.count("run no formatter at all") == 1
    assert "pass their paths to the project's format command" not in text

def test_coordinator_and_plan_free_briefs_carry_it(run_findings_route):
    root, sd, plan, report = run_findings_route
    (sd / "fleet.json").write_text(json.dumps({"workers": {"W1": {"state": "busy", "role": "implementer", "task": "T1"}}}))
    reports = [report("FR1", [f("src/a.py", 1, 1)])]
    findings.route(sd, plan, reports, "/sl/sl")
    assert brief_findings_format_rule_1470(sd, "fix-F-C-1.md").count(findings.FORMAT_RULE) == 1
    free = root / "free" / ".superlite"
    free.mkdir(parents=True)
    (free / "fleet.json").write_text("{}", encoding="utf-8")
    assert findings.plan_free(free)
    put_findings_route(free.parent, "src/a.py", 1, "code at 1")
    findings.route(free, free, reports, "/sl/sl")
    briefs = sorted((free / "briefs").glob("fix-*.md"))
    assert [p.read_text(encoding="utf-8").count(findings.FORMAT_RULE) for p in briefs] == [1]

def test_fixing_md_carries_the_rule():
    text = (ROOT_findings_format_rule_1470 / "skills/subagent-driven-development/fixing.md").read_text(encoding="utf-8")
    assert text.count(findings.FORMAT_RULE) == 1
    [line] = [ln for ln in text.splitlines() if ln.startswith("- **Fixer contract:**")]
    assert findings.FORMAT_RULE in line
    assert "Format only the files you changed (their paths" not in text

def test_tools_md_names_1470():
    lines = (ROOT_findings_format_rule_1470 / "docs/tools.md").read_text(encoding="utf-8").splitlines()
    assert len([ln for ln in lines if "#1470" in ln and "runs no formatter at all" in ln]) == 1


# ---- test_findings_plan_free_1303
# #1303: `findings route` works in a run without a plan: one coordinator brief whose fixer does not commit.
NO_TASK = "No `--task` here: this run has no plan, so the project's test command runs these files."

COMMIT = ("Commit: none by you: this run has no plan, so no task commits these files. Do not run commit_task; end your report with "
          "`commit: held for the coordinator` instead of the commit id. The coordinator commits these files.")

BUILD = "Builds: the verdict is `sl run_tests`; copy this sentence into every worker brief."

SIMS = "Simulators: append each UDID to /w/.superlite/simulators.txt; copy this sentence into every worker brief."

@pytest.fixture
def bare(tmp_path, monkeypatch):
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(name, raising=False)
    root = tmp_path / "repo"
    sd = root / ".superlite"
    (sd / "fleet" / "reports").mkdir(parents=True)
    (sd / "fleet.json").write_text("{}", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / "a.py").write_text("x\n", encoding="utf-8")
    (root / "b.py").write_text("x\n", encoding="utf-8")

    def report(label, items):
        for it in items:
            put_findings_route(root, it["file"], it["line"], it["quote"])
        p = sd / "fleet" / "reports" / f"{label}.json"
        p.write_text(json.dumps({"label": label, "findings": items}), encoding="utf-8")
        return str(p)
    return root, sd, report

def two(report):
    return report("FR1", [f("a.py", 1, 1), f("b.py", 2, 2)])

def brief_findings_plan_free_1303(sd):
    return (sd / "briefs" / "fix-F-C-1.md").read_text(encoding="utf-8")

def test_plan_free_cases(bare, tmp_path):
    root, sd, report = bare
    assert findings.plan_free(sd) is True
    assert findings.plan_free(tmp_path / "nope.md") is False
    plan = make_plan(root, [{"id": "T1", "owns": "a.py"}])
    assert findings.plan_free(plan) is False
    (sd / "plan.md").write_text(plan.read_text(encoding="utf-8"), encoding="utf-8")
    assert findings.plan_free(sd) is False

def test_route_without_plan_one_coordinator_brief(bare):
    root, sd, report = bare
    lines = findings.route(sd, sd, [two(report)], "/sl/sl")
    b = sd.resolve() / "briefs" / "fix-F-C-1.md"
    assert lines == [f"fixer tier=sonnet-high brief={b} files=a.py,b.py task=coordinator"]
    text = brief_findings_plan_free_1303(sd)
    assert "\nTask: none · run without a plan\n" in text
    assert NO_TASK in text and COMMIT in text
    assert "/sl/sl commit_task" not in text and "--task" not in text.replace(NO_TASK, "")
    assert "in progress" not in text and findings.CHECKPOINT_RULE not in text

def test_main_route_without_plan_exits_0(bare, capsys):
    root, sd, report = bare
    assert findings.main(["route", "--plan", str(sd), two(report)]) == 0
    assert "files=a.py,b.py task=coordinator" in capsys.readouterr().out

def test_plan_free_also_file(bare):
    root, sd, report = bare
    lines = findings.route(sd, sd, [two(report)], "/sl/sl", also=["./c.py", "c.py"])
    assert lines[0].endswith("files=a.py,b.py,c.py task=coordinator")
    assert "\nExtra files (findings route --also; the fix may edit them too): c.py\n" in brief_findings_plan_free_1303(sd)

def test_plan_free_also_task_form_exits_2(bare, capsys):
    root, sd, report = bare
    assert findings.main(["route", "--plan", str(sd), "--also", "T1=c.py", two(report)]) == 2
    assert "error: --also T1=c.py: this run has no plan, so no task brief; pass --also FILE" in capsys.readouterr().err
    assert sorted(sd.glob("briefs/fix-*.md")) == []

def test_plan_free_ledger_rows(bare):
    root, sd, report = bare
    findings.route(sd, sd, [two(report)], "/sl/sl")
    rows = [json.loads(ln) for ln in (sd / "findings.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(r["id"], r["state"]) for r in rows] == [("F-C-1", "routed"), ("F-C-2", "routed")]

def test_plan_without_tasks_still_refused(bare, capsys):
    root, sd, report = bare
    (sd / "plan.md").write_text("# Plan\n", encoding="utf-8")
    assert findings.main(["route", "--plan", str(sd / "plan.md"), two(report)]) == 2
    assert "plan has no tasks" in capsys.readouterr().err

def test_missing_plan_path_still_refused(bare, capsys):
    root, sd, report = bare
    assert findings.main(["route", "--plan", str(root / "nope.md"), two(report)]) == 2
    assert "plan not found" in capsys.readouterr().err

def test_plan_free_brief_keeps_note_and_rules(bare):
    root, sd, report = bare
    (sd / "briefs").mkdir()
    (sd / "briefs" / "lead.md").write_text(f"{BUILD}\n{SIMS}\n", encoding="utf-8")
    note = root / "notes.md"
    note.write_text("Rule A\n", encoding="utf-8")
    assert findings.main(["route", "--plan", str(sd), "--note", str(note), two(report)]) == 0
    text = brief_findings_plan_free_1303(sd)
    assert f"\n{BUILD}\n{SIMS}\n\nFindings:" in text
    assert text.endswith("\n\nRule A\n") and "## Coordinator notes" in text


# ---- test_findings_plan_gap_1522
# #1522: findings route holds a fixer's missing-seam finding as a plan gap: no brief, no tier raise.
QX, QY = "x = 1 # the start value", "y = 2 # the step size"  # finding_check refuses quotes under MIN_QUOTE

def _round_one_findings_plan_gap_1522(run, extra=()):
    root, sd, plan, report = run
    lines = findings.route(sd, plan, [report("FR1", [f("src/a.py", 3, 1, "p", "x", QX), *extra])], "/sl/sl")
    assert len(lines) == 1 and "fix-F-T1-1.md" in lines[0]
    return fc.fingerprint("src/a.py", QX)

def _gap_report(report, extra=()):
    return report("F-T1-1", [f("src/a.py", 3, 1, GAP, "", QX), *extra])

def test_missing_seam_finding_gets_no_brief(run_findings_route, capsys):
    root, sd, plan, report = run_findings_route
    fp = _round_one_findings_plan_gap_1522(run_findings_route)
    capsys.readouterr()
    lines = findings.route(sd, plan, [_gap_report(report)], "/sl/sl")
    assert not any(ln.startswith("fixer") for ln in lines)
    err = [ln for ln in capsys.readouterr().err.splitlines() if ln.startswith("PLAN GAP")]
    assert len(err) == 1
    assert err[0].startswith(f"PLAN GAP {fp} F-T1-1 src/a.py:") and err[0].endswith("from F-T1-1")
    row = [r for r in fc.load(sd) if r.get("fp") == fp][-1]
    assert (row["state"], int(row["tier"]), row["id"]) == ("plan-gap", 1, "F-T1-1")

def test_mixed_report_routes_only_the_ordinary_finding(run_findings_route):
    root, sd, plan, report = run_findings_route
    _round_one_findings_plan_gap_1522(run_findings_route, [f("src/a.py", 5, 1, "q", "y", QY)])
    lines = findings.route(sd, plan, [_gap_report(report, [f("src/a.py", 5, 1, "still wrong", "y", QY)])], "/sl/sl")
    fixers = [ln for ln in lines if ln.startswith("fixer")]
    assert len(fixers) == 1 and fixers[0].startswith("fixer tier=sonnet-high ")
    brief = fixers[0].split(" brief=")[1].split(" ")[0]
    text = open(brief, encoding="utf-8").read()
    assert QY in text and QX not in text and GAP not in text

def test_repeat_of_a_plan_gap_keeps_its_tier(run_findings_route):
    root, sd, plan, report = run_findings_route
    _round_one_findings_plan_gap_1522(run_findings_route)
    findings.route(sd, plan, [_gap_report(report)], "/sl/sl")
    lines = findings.route(sd, plan, [report("FR2", [f("src/a.py", 3, 1, "still off", "fix it", QX)])], "/sl/sl")
    assert len(lines) == 1 and lines[0].startswith("fixer tier=sonnet ")
    brief = lines[0].split(" brief=")[1].split(" ")[0]
    line = next(ln for ln in open(brief, encoding="utf-8").read().splitlines() if "still off" in ln)
    assert "repeat of F-T1-1" in line

def test_dismissed_wins_over_a_plan_gap(run_findings_route, capsys):
    root, sd, plan, report = run_findings_route
    fp = _round_one_findings_plan_gap_1522(run_findings_route)
    findings.dismiss(sd, fp, "no defect")
    capsys.readouterr()
    assert findings.route(sd, plan, [_gap_report(report)], "/sl/sl") == []
    err = capsys.readouterr().err
    assert f"DISMISSED {fp}" in err and "PLAN GAP" not in err

def test_none_routed_names_the_plan_gap(run_findings_route, capsys):
    root, sd, plan, report = run_findings_route
    _round_one_findings_plan_gap_1522(run_findings_route)
    capsys.readouterr()
    assert findings.main(["route", "--plan", str(sd), _gap_report(report)]) == 0
    assert capsys.readouterr().out.strip() == "findings: none routed (0 unverified, 0 dismissed, 1 plan gap)"

def test_dismiss_closes_a_plan_gap(run_findings_route):
    root, sd, plan, report = run_findings_route
    fp = _round_one_findings_plan_gap_1522(run_findings_route)
    findings.route(sd, plan, [_gap_report(report)], "/sl/sl")
    assert findings.dismiss(sd, fp, "deferred: missing seam parse()") == (0, f"dismissed {fp}")

def test_gap_report_cannot_raise_the_tier(run_findings_route):
    root, sd, plan, report = run_findings_route
    fp = _round_one_findings_plan_gap_1522(run_findings_route)
    findings.route(sd, plan, [report("F-T1-1", [f("src/a.py", 3, 3, GAP, "", QX)])], "/sl/sl")
    assert int([r for r in fc.load(sd) if r.get("fp") == fp][-1]["tier"]) == 1
    lines = findings.route(sd, plan, [report("FR2", [f("src/a.py", 3, 1, "still off", "fix it", QX)])], "/sl/sl")
    assert len(lines) == 1 and lines[0].startswith("fixer tier=sonnet ")

def test_gap_merged_behind_an_ordinary_finding_is_still_held(run_findings_route, capsys):
    root, sd, plan, report = run_findings_route
    _round_one_findings_plan_gap_1522(run_findings_route)
    capsys.readouterr()
    both = report("F-T1-1", [f("src/a.py", 3, 1, "also slow", "cache it", QX), f("src/a.py", 3, 1, GAP, "", QX)])
    assert findings.route(sd, plan, [both], "/sl/sl") == []
    err = capsys.readouterr().err
    assert "PLAN GAP" in err and "also slow" in err

def test_task_file_holding_only_a_gap_is_not_refused(run_findings_route):
    root, sd, plan, report = run_findings_route
    _round_one_findings_plan_gap_1522(run_findings_route)
    mixed = _gap_report(report, [f("src/b.py", 5, 1, "other", "y", QY)])
    lines = findings.route(sd, plan, [mixed], "/sl/sl", task=["T1=src/a.py"])
    assert len(lines) == 1 and lines[0].endswith("task=T2")


# ---- test_findings_reroute_1155
# #1155: a re-route of the same report keeps each finding's id and tier; a new report that repeats it raises.
QUOTE = "for i in range(n - 1):"

def brief_findings_reroute_1155(sd, name):
    return (sd / "briefs" / name).read_text(encoding="utf-8")

def a_finding(problem="off by one"):
    return f("src/a.py", 12, 1, problem, quote=QUOTE)

def test_report_src_1155():
    assert findings.report_src("FR1", []) == "FR1@" + hashlib.sha256(b"[]").hexdigest()[:12] == "FR1@4f53cda18c2b"
    assert findings.report_src("FR1", "nope") == findings.report_src("FR1", [])
    one = findings.report_src("FR1", [{"a": 1, "b": 2}])
    assert one == findings.report_src("FR1", [{"b": 2, "a": 1}])
    assert one != findings.report_src("FR2", [{"a": 1, "b": 2}])
    assert one != findings.report_src("FR1", [{"a": 1, "b": 3}])

def test_reroute_with_also_keeps_tier_and_id_1155(run_findings_route):
    root, sd, plan, report = run_findings_route
    r1 = report("FR1", [a_finding()])
    l1 = findings.route(sd, plan, [r1], "/sl/sl")
    l2 = findings.route(sd, plan, [r1], "/sl/sl", also=["src/c.py"])
    b = sd.resolve() / "briefs" / "fix-F-T1-1.md"
    assert l1[0].startswith(f"fixer tier=sonnet brief={b} ")
    assert l2[0].startswith(f"fixer tier=sonnet brief={b} ")
    assert " files=src/a.py,src/c.py " in l2[0]
    text = brief_findings_reroute_1155(sd, "fix-F-T1-1.md")
    assert "src/c.py" in text and "(tier 1, from FR1)" in text and "repeat of" not in text
    assert not (sd / "briefs" / "fix-F-T1-2.md").exists()
    rows = fc.load(sd)
    assert [r["id"] for r in rows] == ["F-T1-1", "F-T1-1"]
    assert [r["tier"] for r in rows] == [1, 1] and [r["round"] for r in rows] == [1, 2]
    src = findings.report_src("FR1", json.loads(open(r1).read())["findings"])
    assert all(r["srcs"] == [src] for r in rows)

def test_reroute_through_cli_keeps_tier_and_id_1155(run_findings_route, capsys):
    root, sd, plan, report = run_findings_route
    r1 = report("FR1", [a_finding()])
    assert findings.main(["route", "--plan", str(plan), r1]) == 0
    capsys.readouterr()
    assert findings.main(["route", "--plan", str(plan), "--also", "src/c.py", r1]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert out[0].startswith("fixer tier=sonnet ") and "fix-F-T1-1.md" in out[0]

def test_new_report_still_raises_a_repeat_1155(run_findings_route):
    root, sd, plan, report = run_findings_route
    findings.route(sd, plan, [report("FR1", [a_finding()])], "/sl/sl")
    r2 = report("FR2", [a_finding()])
    assert findings.route(sd, plan, [r2], "/sl/sl")[0].startswith("fixer tier=sonnet-high ")
    text = brief_findings_reroute_1155(sd, "fix-F-T1-2.md")
    assert "repeat of F-T1-1" in text and "(tier 2," in text
    again = findings.route(sd, plan, [r2], "/sl/sl")
    assert again[0].startswith("fixer tier=sonnet-high ") and "fix-F-T1-2.md" in again[0]
    assert "repeat of F-T1-1" in brief_findings_reroute_1155(sd, "fix-F-T1-2.md")

def test_rewritten_report_same_label_raises_1155(run_findings_route):
    root, sd, plan, report = run_findings_route
    findings.route(sd, plan, [report("FR1", [a_finding()])], "/sl/sl")
    r1 = report("FR1", [a_finding("off by one again")])
    lines = findings.route(sd, plan, [r1], "/sl/sl")
    assert lines[0].startswith("fixer tier=sonnet-high ") and "fix-F-T1-2.md" in lines[0]

def test_old_and_new_report_together_raise_1155(run_findings_route):
    root, sd, plan, report = run_findings_route
    r1 = report("FR1", [a_finding()])
    findings.route(sd, plan, [r1], "/sl/sl")
    r2 = report("FR2", [a_finding()])
    lines = findings.route(sd, plan, [r1, r2], "/sl/sl")
    assert len(lines) == 1 and lines[0].startswith("fixer tier=sonnet-high ")
    assert "fix-F-T1-2.md" in lines[0] and "repeat of F-T1-1" in brief_findings_reroute_1155(sd, "fix-F-T1-2.md")

def test_reroute_mixed_with_a_new_finding_1155(run_findings_route):
    root, sd, plan, report = run_findings_route
    r1 = report("FR1", [a_finding()])
    findings.route(sd, plan, [r1], "/sl/sl")
    r3 = report("FR3", [f("src/a.py", 30, 1, "leak", quote="x = open(p)")])
    lines = findings.route(sd, plan, [r1, r3], "/sl/sl")
    assert len(lines) == 1 and lines[0].startswith("fixer tier=sonnet ") and "fix-F-T1-1.md" in lines[0]
    text = brief_findings_reroute_1155(sd, "fix-F-T1-1.md")
    assert "F-T1-1 src/a.py:12" in text and "F-T1-2 src/a.py:30" in text

def test_legacy_rows_without_srcs_still_raise_1155(run_findings_route):
    root, sd, plan, report = run_findings_route
    r1 = report("FR1", [a_finding()])
    findings.route(sd, plan, [r1], "/sl/sl")
    p = sd / "findings.jsonl"
    rows = [json.loads(x) for x in p.read_text().splitlines() if x.strip()]
    for r in rows:
        r.pop("srcs", None)
    p.write_text("".join(json.dumps(r) + "\n" for r in rows))
    lines = findings.route(sd, plan, [r1], "/sl/sl")
    assert lines[0].startswith("fixer tier=sonnet-high ") and "fix-F-T1-2.md" in lines[0]

def test_screen_without_srcs_still_raises_1155(run_findings_route):
    root, sd, plan, report = run_findings_route
    findings.route(sd, plan, [report("FR1", [a_finding()])], "/sl/sl")
    out, _ = findings.screen([{**a_finding(), "label": "FR1"}], root, sd)
    assert len(out) == 1 and out[0]["tier"] == 2 and out[0]["repeat"] == "F-T1-1"


# ---- test_findings_root_784
# Fix briefs name Root after PLAN and carry the tree rule after the Reviewed version line (#784).
RULE_findings_root_784 = ("Edit only files under Root, by absolute paths; a copy elsewhere (the main checkout, the folder that holds sl) is not yours. "
        "`git status` showing files changed against HEAD is the run's normal state: never revert, restore or stash a file you did not change "
        "(`git checkout`, `git restore` and `git stash` are denied to workers).")

@pytest.fixture
def run_findings_root_784(tmp_path):
    root = tmp_path / "repo"; sd = root / ".superlite"; (sd / "fleet" / "reports").mkdir(parents=True)
    plan = make_plan(sd, [{"id": "T1", "owns": "src/a.py", "tests": "fast"}], name="plan.md")
    def report():
        p = sd / "fleet" / "reports" / "FR1.json"
        item = {"file": "src/a.py", "line": 3, "problem": "p", "fix": "x", "tier": 1, "quote": "code at 3"}
        put_findings_route(root, item["file"], item["line"], item["quote"])
        p.write_text(json.dumps({"id": "W4", "label": "FR1", "status": "CHANGES_REQUESTED", "findings": [item], "valid": True}))
        return str(p)
    return root, sd, plan, report

def lines_findings_root_784(sd, fid):
    return (sd / "briefs" / f"fix-{fid}.md").read_text().split("\n")

def check(ls, root):
    i = next(n for n, x in enumerate(ls) if x.startswith("PLAN="))
    assert ls[i + 1] == f"Root: {root.resolve().as_posix()}"
    j = next(n for n, x in enumerate(ls) if x.startswith("Reviewed version:"))
    assert ls[j + 1] == findings.TREE_RULE

def test_tree_rule_text():
    assert findings.TREE_RULE == RULE_findings_root_784

def test_task_brief_names_root_after_plan(run_findings_root_784):
    root, sd, plan, report = run_findings_root_784
    findings.route(sd, plan, [report()], "/sl/sl")
    check(lines_findings_root_784(sd, "F-T1-1"), root)

def test_coordinator_brief_names_root_after_plan(run_findings_root_784):
    root, sd, plan, report = run_findings_root_784
    (sd / "pool.json").write_text(json.dumps({"agents": [{"id": "W1", "busy": True, "current": "T1"}]}))
    findings.route(sd, plan, [report()], "/sl/sl")
    check(lines_findings_root_784(sd, "F-C-1"), root)

def test_brief_text_without_root(run_findings_root_784):
    root, sd, plan, report = run_findings_root_784
    task = SimpleNamespace(id="T1", owns=["src/a.py"], tests="fast", cmd=None)
    item = {"id": "F-T1-1", "file": "src/a.py", "line": 3, "problem": "p", "fix": "x", "tier": 1, "label": "FR1"}
    ls = findings.brief_text("/sl/sl", plan, task, [item], 1, checkpoints=None).split("\n")
    assert not any(x.startswith("Root:") for x in ls)
    j = next(n for n, x in enumerate(ls) if x.startswith("Reviewed version:"))
    assert ls[j + 1] == findings.TREE_RULE


# ---- test_findings_rounds_task_1382
# #1382: findings rounds marks a routed finding whose quote left its file; findings route --task names the owning task.
def row(**kw):
    base = {"round": 1, "id": "F-T1-1", "file": "src/a.py", "line": 3, "problem": "p", "tier": 1, "fp": "abc",
            "state": "routed", "quote": "x = compute(1)"}
    return base | kw

def first(text):
    return text.splitlines()[2]

def test_rounds_marks_gone_quote_fixed(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = compute(2)\n", encoding="utf-8")
    assert first(findings.rounds_text([row()], tmp_path)) == "- F-T1-1 src/a.py:3 - p (tier 1) fp abc: fixed (quote gone)"

def test_rounds_keeps_routed_when_quote_present(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("a\nb\n    x  =  compute(1)\n", encoding="utf-8")
    assert first(findings.rounds_text([row()], tmp_path)).endswith(": routed")

def test_rounds_file_gone(tmp_path):
    assert first(findings.rounds_text([row()], tmp_path)).endswith(": fixed (file gone)")

def test_rounds_without_root_or_quote_unchanged(tmp_path):
    assert first(findings.rounds_text([row()])).endswith(": routed")
    assert first(findings.rounds_text([row(quote="")], tmp_path)).endswith(": routed")
    assert first(findings.rounds_text([row(state="dismissed")], tmp_path)).endswith(": dismissed")

def test_rounds_cli_reads_project_files(run_findings_route, capsys):
    root, sd, plan, report = run_findings_route
    findings.route(sd, plan, [report("FR1", [f("src/a.py", 1, 1, quote="old_value = 1")])], "/sl/sl")
    (root / "src" / "a.py").write_text("new_value = 2\n", encoding="utf-8")
    assert findings.main(["rounds", "--plan", str(plan)]) == 0
    assert "fixed (quote gone)" in capsys.readouterr().out

def test_task_override_routes_unowned_file(run_findings_route):
    root, sd, plan, report = run_findings_route
    lines = findings.route(sd, plan, [report("FR1", [f("scripts/x.py", 2, 1)])], "/sl/sl", task=["T1"])
    b = sd.resolve() / "briefs"
    assert lines == [f"fixer tier=sonnet brief={b / 'fix-F-T1-1.md'} files=scripts/x.py task=T1"]
    text = (b / "fix-F-T1-1.md").read_text(encoding="utf-8")
    assert f"/sl/sl commit_task T1 --claim scripts/x.py --ruling \"{findings.TASK_RULING}\"" in text

def test_task_override_beats_owner(run_findings_route):
    root, sd, plan, report = run_findings_route
    lines = findings.route(sd, plan, [report("FR1", [f("src/d.py", 1, 1)])], "/sl/sl", task=["T2"])
    assert lines[0].endswith("files=src/d.py task=T2")
    assert "/sl/sl commit_task T2 --claim src/d.py" in (sd / "briefs" / "fix-F-T2-1.md").read_text(encoding="utf-8")

def test_task_file_override_wins_and_others_route_as_before(run_findings_route):
    root, sd, plan, report = run_findings_route
    r = report("FR1", [f("scripts/x.py", 2, 1), f("src/b.py", 3, 1)])
    lines = findings.route(sd, plan, [r], "/sl/sl", task=["T3", "T1=scripts/x.py"])
    assert [ln.split()[-1] for ln in lines] == ["task=T1", "task=T3"]
    lines = findings.route(sd, plan, [report("FR2", [f("scripts/y.py", 2, 1), f("src/b.py", 4, 1)])], "/sl/sl", task=["T1=scripts/y.py"])
    assert [ln.split()[-1] for ln in lines] == ["task=T1", "task=T2"]

@pytest.mark.parametrize("vals,msg", [
    (["T9"], "--task T9: no such task in the plan (T1, T2, T3)"),
    (["x.py"], "--task x.py: write Tn or Tn=FILE"),
    (["T1=src/zz.py"], "--task T1=src/zz.py: no finding of this call is in src/zz.py"),
    (["T1", "T2"], "--task T2: every finding already goes to T1"),
    (["T1=src/a.py", "T2=src/a.py"], "--task T2=src/a.py: src/a.py already goes to T1"),
])
def test_task_errors_exit_2_before_any_brief(run_findings_route, capsys, vals, msg):
    root, sd, plan, report = run_findings_route
    r = report("FR1", [f("src/a.py", 1, 1)])
    argv = ["route", "--plan", str(plan)]
    for v in vals:
        argv += ["--task", v]
    assert findings.main([*argv, r]) == 2
    assert capsys.readouterr().err.strip() == f"error: {msg}"
    assert not list(sd.glob("briefs/fix-*.md"))

def test_task_in_progress_exit_2(run_findings_route, capsys):
    root, sd, plan, report = run_findings_route
    (sd / "fleet.json").write_text(json.dumps({"workers": {"W1": {"state": "busy", "role": "implementer", "task": "T1"}}}))
    r = report("FR1", [f("src/a.py", 1, 1)])
    assert findings.main(["route", "--plan", str(plan), "--task", "T1", r]) == 2
    assert capsys.readouterr().err.strip() == "error: --task T1: T1 is in progress; route after its commit"
    assert not list(sd.glob("briefs/fix-*.md"))

def test_task_without_plan_exit_2(bare, capsys):
    root, sd, report = bare
    r = report("FR1", [f("a.py", 1, 1)])
    assert findings.main(["route", "--plan", str(sd), "--task", "T1", r]) == 2
    assert capsys.readouterr().err.strip() == "error: --task T1: this run has no plan, so no task brief"


# ---- test_findings_route_484
def f_findings_route_484(file, line, tier, problem="p", fix="x"):
    return {"file": file, "line": line, "problem": problem, "fix": fix, "tier": tier, "quote": f"code at {line}"}

@pytest.fixture
def run_findings_route_484(tmp_path):
    root = tmp_path / "repo"; sd = root / ".superlite"; (sd / "fleet" / "reports").mkdir(parents=True)

    def report(label, items):
        for it in items:
            put_findings_route(root, it["file"], it["line"], it["quote"])
        p = sd / "fleet" / "reports" / f"{label}.json"
        p.write_text(json.dumps({"id": "W4", "label": label, "status": "CHANGES_REQUESTED", "findings": items, "valid": True}))
        return str(p)

    def ledger(*ids):
        (sd / "progress.md").write_text("".join(f"- commit {i} abcdef1234 done\n" for i in ids))

    def pool(*busy):
        (sd / "pool.json").write_text(json.dumps({"agents": [{"id": f"W{n}", "busy": True, "current": t} for n, t in enumerate(busy, 1)]}))
    return root, sd, report, ledger, pool

def test_running_tasks_from_pool_and_fleet(run_findings_route_484):
    root, sd, report, ledger, pool = run_findings_route_484
    (sd / "pool.json").write_text(json.dumps({"agents": [{"id": "W1", "busy": True, "current": "T5"}, {"id": "W2", "busy": False, "current": "T4"}]}))
    (sd / "fleet.json").write_text(json.dumps({"workers": {"W3": {"state": "busy", "task": "T6,T7"},
                                                            "W4": {"state": "busy", "role": "fixer", "task": "fix-F-T1-1"}}}))
    assert findings.running_tasks(sd) == {"T5", "T6", "T7"}

def test_running_tasks_missing_files(run_findings_route_484):
    root, sd, *_ = run_findings_route_484
    assert findings.running_tasks(sd) == set()
    (sd / "pool.json").write_text("{bad")
    assert findings.running_tasks(sd) == set()

def test_unowned_file_goes_to_closest_committed_task(run_findings_route_484):
    root, sd, report, ledger, pool = run_findings_route_484
    plan = make_plan(root, [{"id": "T1", "owns": "src/registry/finance_store.py"}, {"id": "T2", "owns": "src/cli/main.py"}, {"id": "T3", "owns": "src/d.py"}])
    ledger("T1", "T2"); pool("T3")
    p = "tests/registry/test_registry_finance_store.py"
    lines = findings.route(sd, plan, [report("FR1", [f_findings_route_484(p, 4, 1)])], "/sl/sl")
    b = sd.resolve() / "briefs"
    assert lines == [f"fixer tier=sonnet brief={b / 'fix-F-T1-1.md'} files={p} task=T1"]
    assert f"commit_task T1 --claim {p} --ruling" in (b / "fix-F-T1-1.md").read_text()

def test_unowned_file_never_goes_to_running_task(run_findings_route_484):
    root, sd, report, ledger, pool = run_findings_route_484
    plan = make_plan(root, [{"id": "T1", "owns": "src/a.py"}, {"id": "T2", "owns": "src/b.py"}])
    ledger("T1"); pool("T2")
    lines = findings.route(sd, plan, [report("FR1", [f_findings_route_484("scripts/x.py", 2, 1)])], "/sl/sl")
    assert lines[0].endswith("files=scripts/x.py task=T1") and len(lines) == 1

def test_all_candidates_running_gives_coordinator_brief(run_findings_route_484):
    root, sd, report, ledger, pool = run_findings_route_484
    plan = make_plan(root, [{"id": "T1", "owns": "src/a.py"}, {"id": "T2", "owns": "src/b.py"}])
    pool("T1", "T2")
    lines = findings.route(sd, plan, [report("FR1", [f_findings_route_484("scripts/x.py", 2, 2)])], "/sl/sl")
    b = sd.resolve() / "briefs"
    assert lines == [f"fixer tier=sonnet-high brief={b / 'fix-F-C-1.md'} files=scripts/x.py task=coordinator"]
    t = (b / "fix-F-C-1.md").read_text()
    assert "# Fix F-C-1 · tier 2 · coordinator commit" in t and "Task: none · running: T1, T2" in t
    assert "commit: held for the coordinator" in t and "commit_task T" not in t

def test_owned_file_of_running_task_goes_to_coordinator(run_findings_route_484):
    root, sd, report, ledger, pool = run_findings_route_484
    plan = make_plan(root, [{"id": "T1", "owns": "src/a.py"}, {"id": "T2", "owns": "src/b.py"}])
    ledger("T1", "T2"); pool("T1")
    lines = findings.route(sd, plan, [report("FR1", [f_findings_route_484("src/a.py", 1, 1), f_findings_route_484("src/b.py", 2, 1)])], "/sl/sl")
    b = sd.resolve() / "briefs"
    assert lines == [f"fixer tier=sonnet brief={b / 'fix-F-T2-1.md'} files=src/b.py task=T2",
                     f"fixer tier=sonnet brief={b / 'fix-F-C-1.md'} files=src/a.py task=coordinator"]

def test_coordinator_ids_continue(run_findings_route_484):
    root, sd, report, ledger, pool = run_findings_route_484
    plan = make_plan(root, [{"id": "T1", "owns": "src/a.py"}])
    pool("T1")
    (sd / "briefs").mkdir(); (sd / "briefs" / "fix-F-C-2.md").write_text("# Fix F-C-2\n")
    lines = findings.route(sd, plan, [report("FR1", [f_findings_route_484("src/a.py", 1, 1)])], "/sl/sl")
    assert "fix-F-C-3.md" in lines[0]


# ---- test_findings_route_claims_1590
CLAIM = "- Ruling: T3 also commits lib/router.py - final-review fix outside every Owns\n"

@pytest.fixture
def run_findings_route_claims_1590(tmp_path):
    root = tmp_path / "repo"; sd = root / ".superlite"; (sd / "fleet" / "reports").mkdir(parents=True)
    plan = make_plan(root, [{"id": "T3", "owns": "src/a.py"}, {"id": "T7", "owns": "lib/route_model.py"}])
    (sd / "progress.md").write_text("- commit T3 1111111111 a\n- commit T7 2222222222 b\n")
    def go(label, items=None, ruling="", busy=(), extra=(), more=()):
        """Route one report (label, items), plus `more` = [(label, items)] as further reports of the same call."""
        if ruling:
            with (sd / "progress.md").open("a") as fh:
                fh.write(ruling)
        if busy:
            (sd / "pool.json").write_text(json.dumps({"agents": [{"id": f"W{n}", "busy": True, "current": t} for n, t in enumerate(busy, 1)]}))
        paths = []
        for lb, its in [(label, items or [f("lib/router.py", 3, 1)]), *more]:
            for it in its:
                put_findings_route(root, it["file"], it["line"], it["quote"])
            p = sd / "fleet" / "reports" / f"{lb}.json"
            p.write_text(json.dumps({"id": "W4", "label": lb, "status": "CHANGES_REQUESTED", "findings": its, "valid": True}))
            paths.append(str(p))
        return findings.route(sd, plan, paths, "/sl/sl", *extra), sd, plan
    return go

def brief_findings_route_claims_1590(sd, n=1, tid="T3"):
    return (sd / "briefs" / f"fix-F-{tid}-{n}.md").read_text()

def test_claimed_file_routes_to_claimer(run_findings_route_claims_1590):
    lines, sd, _ = run_findings_route_claims_1590("final-review", ruling=CLAIM)
    assert len(lines) == 1 and lines[0].endswith("task=T3")
    b = brief_findings_route_claims_1590(sd)
    assert "--claim lib/router.py" not in b
    assert any(ln.startswith("Task: T3") and ln.endswith(" · Claimed: lib/router.py") for ln in b.split("\n"))

def test_claimed_dir_entry_covers_file(run_findings_route_claims_1590):
    lines, _, _ = run_findings_route_claims_1590("final-review", ruling="- Ruling: T3 also commits lib/ - dir\n")
    assert lines[0].endswith("task=T3")

def test_running_claimer_goes_to_coordinator(run_findings_route_claims_1590):
    lines, _, _ = run_findings_route_claims_1590("final-review", ruling=CLAIM, busy=["T3"])
    assert lines[0].endswith("task=coordinator")

def test_review_label_routes_to_source_task(run_findings_route_claims_1590):
    lines, sd, _ = run_findings_route_claims_1590("review-T3")
    assert lines[0].endswith("task=T3")
    assert 'commit_task T3 --claim lib/router.py --ruling "final-review fix outside every Owns"' in brief_findings_route_claims_1590(sd)

def test_running_source_falls_back_to_closest(run_findings_route_claims_1590):
    lines, _, _ = run_findings_route_claims_1590("review-T3", busy=["T3"])
    assert lines[0].endswith("task=T7")

def test_several_sources_pick_the_closest(run_findings_route_claims_1590):
    lines, _, _ = run_findings_route_claims_1590("review-T3,T7")
    assert lines[0].endswith("task=T7")

def test_owner_wins_over_source(run_findings_route_claims_1590):
    lines, _, _ = run_findings_route_claims_1590("review-T3", items=[f("lib/route_model.py", 3, 1)])
    assert lines[0].endswith("task=T7")

def test_package_label_keeps_closest_task(run_findings_route_claims_1590):
    lines, _, _ = run_findings_route_claims_1590("review-history")
    assert lines[0].endswith("task=T7")

def test_commit_line_names_fix_ids(run_findings_route_claims_1590):
    lines, sd, plan = run_findings_route_claims_1590("review-T3", items=[f("lib/router.py", 3, 1), f("lib/other.py", 4, 1)])
    assert len(lines) == 1
    assert f"Commit: `/sl/sl commit_task T3 --fix F-T3-1,F-T3-2 --plan {plan.resolve()}`" in brief_findings_route_claims_1590(sd)

def test_source_tasks_examples():
    tasks = plan_tools.Plan.load(str(make_plan_tmp())).tasks
    ids = lambda label: [t.id for t in findings.source_tasks(label, tasks)]
    assert ids("review-T3") == ["T3"] and ids("review-T3,T7") == ["T3", "T7"]
    assert ids("review-history-pkg") == [] and ids("F-T3-1") == [] and ids("review-T9") == []

def test_two_reports_one_file_one_brief(run_findings_route_claims_1590):
    lines, sd, _ = run_findings_route_claims_1590("review-T3", items=[f("lib/router.py", 3, 1, "one")], more=[("final-review", [f("lib/router.py", 9, 1, "two")])])
    assert len(lines) == 1 and lines[0].endswith("task=T3")
    b = brief_findings_route_claims_1590(sd)
    assert "lib/router.py:3" in b and "lib/router.py:9" in b

@pytest.mark.parametrize("order", [0, 1])
def test_duplicate_finding_keeps_review_source(run_findings_route_claims_1590, order):
    a, b = ("final-review", [f("lib/router.py", 3, 1)]), ("review-T3", [f("lib/router.py", 3, 1)])
    first, second = (a, b) if order == 0 else (b, a)
    lines, _, _ = run_findings_route_claims_1590(first[0], items=first[1], more=[second])
    assert len(lines) == 1 and lines[0].endswith("task=T3")

def test_plan_owner_beats_earlier_claimer(run_findings_route_claims_1590):
    lines, _, _ = run_findings_route_claims_1590("final-review", items=[f("lib/route_model.py", 3, 1)], ruling="- Ruling: T3 also commits lib/route_model.py - x\n")
    assert lines[0].endswith("task=T7")

def test_claimer_takes_file_while_owner_runs(run_findings_route_claims_1590):
    lines, _, _ = run_findings_route_claims_1590("final-review", items=[f("lib/route_model.py", 3, 1)], ruling="- Ruling: T3 also commits lib/route_model.py - x\n", busy=["T7"])
    assert lines[0].endswith("task=T3")

def make_plan_tmp():
    import tempfile
    from pathlib import Path
    return make_plan(Path(tempfile.mkdtemp()), [{"id": "T3", "owns": "src/a.py"}, {"id": "T7", "owns": "lib/route_model.py"}])


# ---- test_findings_route_send_1069
# findings route --send starts one fixer worker per brief itself (#1069).
LINE_findings_route_send_1069 = "fixer tier=sonnet brief=/r/.superlite/briefs/fix-F-T1-1.md files=a.py task=T1"

def fake(rcs):
    calls = []

    def run(argv, **kw):
        calls.append(list(argv))
        rc = rcs[len(calls) - 1] if len(calls) <= len(rcs) else 0
        return subprocess.CompletedProcess(argv, rc, "W1 F-T1-1 sent\n", "")
    return run, calls

def test_send_lines_argv(capsys):
    run, calls = fake([0])
    assert findings.send_lines([LINE_findings_route_send_1069], "/s/sl", "/r/.superlite", run=run) == 0
    assert calls == [["/s/sl", "fleet", "spawn", "--role", "fixer", "--tier", "sonnet", "--brief", "/r/.superlite/briefs/fix-F-T1-1.md", "--label", "F-T1-1", "--plan", "/r/.superlite"]]
    assert "W1 F-T1-1 sent" in capsys.readouterr().out

def test_send_lines_empty():
    run, calls = fake([])
    assert findings.send_lines([], "/s/sl", "P", run=run) == 0
    assert calls == []

def test_send_failure_exit_code():
    run, calls = fake([3, 0])
    other = LINE_findings_route_send_1069.replace("fix-F-T1-1", "fix-F-T2-1").replace("task=T1", "task=T2")
    assert findings.send_lines([LINE_findings_route_send_1069, other], "/s/sl", "P", run=run) == 3
    assert len(calls) == 2

def test_send_coordinator_line():
    run, calls = fake([0])
    line = LINE_findings_route_send_1069.replace("task=T1", "task=coordinator")
    assert findings.send_lines([line], "/s/sl", "P", run=run) == 0
    assert calls[0][:4] == ["/s/sl", "fleet", "spawn", "--role"]

def test_route_send_flag_parses(tmp_path, monkeypatch, capsys):
    root = tmp_path / "repo"
    sd = root / ".superlite"
    sd.mkdir(parents=True)
    plan = make_plan(root, [{"id": "T1", "owns": "src/a.py"}])
    fs.path(sd).write_text(json.dumps({"on": True}), encoding="utf-8")
    sent = []
    monkeypatch.setattr(findings, "route", lambda *a, **k: [LINE_findings_route_send_1069])
    monkeypatch.setattr(findings, "send_lines", lambda lines, sl, p, **k: sent.append((lines, sl, p)) or 0)
    assert findings.main(["route", "--plan", str(plan), "--send", "r.json"]) == 0
    assert sent and sent[0][0] == [LINE_findings_route_send_1069] and sent[0][2] == str(plan)
    assert sent[0][1].startswith("/") and sent[0][1].endswith("/sl")
    assert capsys.readouterr().out.startswith("fixer tier=")

def test_send_refuses_when_fleet_off(tmp_path, monkeypatch, capsys):
    root = tmp_path / "repo"
    sd = root / ".superlite"
    sd.mkdir(parents=True)
    plan = make_plan(root, [{"id": "T1", "owns": "src/a.py"}])
    called = []
    monkeypatch.setattr(findings, "route", lambda *a, **k: called.append(1) or [LINE_findings_route_send_1069])
    assert findings.main(["route", "--plan", str(plan), "--send", "r.json"]) == 2
    err = capsys.readouterr().err
    assert "sl fleet on" in err and "--send needs the fleet on" in err
    assert not called and not (sd / "briefs").exists()


# ---- test_findings_rules_note_1310_1320
# #1310 #1320: fix briefs copy the lead brief's worker-brief sentences; `findings route --note FILE` adds coordinator notes.
LINES_findings_rules_note_1310_1320 = [f"Build: x, the test layers. {BUILD}", SIMS, "Other."]

NOTE_findings_rules_note_1310_1320 = f"{bb.NOTE_HEAD}\n    run_tests -m is refused for now\n"

HEADING = "## Coordinator notes\n\nThese notes add to the fix brief above; fix only the findings it lists all the same.\n"

def lead(sd, text, name="lead.md"):
    (sd / "briefs").mkdir(exist_ok=True)
    (sd / "briefs" / name).write_text(text, encoding="utf-8")

def test_worker_rules_from_lead_md(tmp_path):
    lead(tmp_path, "\n".join(LINES_findings_rules_note_1310_1320) + "\n")
    assert findings.worker_rules(tmp_path) == [BUILD, SIMS]

def test_worker_rules_prefers_lead_build(tmp_path):
    lead(tmp_path, "Simulators: A; copy this sentence into every worker brief.\n")
    lead(tmp_path, "Simulators: B; copy this sentence into every worker brief.\n", "lead-build.md")
    assert findings.worker_rules(tmp_path) == ["Simulators: B; copy this sentence into every worker brief."]

def test_worker_rules_none(tmp_path):
    assert findings.worker_rules(tmp_path) == []

def test_worker_rules_skip_note_block(tmp_path):
    lead(tmp_path, f"{bb.NOTE_HEAD}\n    Note: x; copy this sentence into every worker brief.\n{SIMS}\n")
    assert findings.worker_rules(tmp_path) == [SIMS]

def test_worker_rules_dedup(tmp_path):
    lead(tmp_path, f"{SIMS} {BUILD}\n{SIMS}\n")
    assert findings.worker_rules(tmp_path) == [SIMS, BUILD]

def test_with_note():
    assert findings.with_note("# Fix\n", "Rule A\n") == f"# Fix\n\n{HEADING}\nRule A\n"
    assert findings.with_note("# Fix\n", "  \n") == "# Fix\n"
    assert findings.with_note("# Fix\n", None) == "# Fix\n"

def test_fix_brief_rules_after_note(run_findings_route):
    root, sd, plan, report = run_findings_route
    lead(sd, NOTE_findings_rules_note_1310_1320 + "\n".join(LINES_findings_rules_note_1310_1320) + "\n")
    findings.route(sd, plan, [report("FR1", [f("src/a.py", 1, 1)])], "/sl/sl")
    text = (sd / "briefs" / "fix-F-T1-1.md").read_text(encoding="utf-8")
    block = f"{NOTE_findings_rules_note_1310_1320}\n{BUILD}\n{SIMS}\n"
    assert block in text and text.index(block) < text.index("Findings:")

def test_fix_brief_rules_without_note(run_findings_route):
    root, sd, plan, report = run_findings_route
    lead(sd, "\n".join(LINES_findings_rules_note_1310_1320) + "\n")
    findings.route(sd, plan, [report("FR1", [f("src/a.py", 1, 1)])], "/sl/sl")
    text = (sd / "briefs" / "fix-F-T1-1.md").read_text(encoding="utf-8")
    assert f"\n\n{BUILD}\n{SIMS}\n\nFindings:" in text

def test_coordinator_brief_rules(run_findings_route):
    root, sd, plan, report = run_findings_route
    lead(sd, NOTE_findings_rules_note_1310_1320 + "\n".join(LINES_findings_rules_note_1310_1320) + "\n")
    (sd / "fleet.json").write_text(json.dumps({"workers": {"W1": {"state": "busy", "role": "implementer", "task": "T1"}}}))
    findings.route(sd, plan, [report("FR1", [f("src/a.py", 1, 1)])], "/sl/sl")
    text = (sd / "briefs" / "fix-F-C-1.md").read_text(encoding="utf-8")
    block = f"{NOTE_findings_rules_note_1310_1320}\n{BUILD}\n{SIMS}\n"
    assert block in text and text.index(block) < text.index("Findings:")

def test_route_note_every_brief(run_findings_route):
    root, sd, plan, report = run_findings_route
    note = root / "notes.md"
    note.write_text("Rule A\n", encoding="utf-8")
    r = report("FR1", [f("src/a.py", 1, 1), f("src/d.py", 2, 1)])
    assert findings.main(["route", "--plan", str(plan), "--note", str(note), r]) == 0
    briefs = sorted(sd.glob("briefs/fix-*.md"))
    assert len(briefs) == 2
    for b in briefs:
        assert b.read_text(encoding="utf-8").endswith(f"\n\n{HEADING}\nRule A\n")

def test_route_note_missing_file_exits_2(run_findings_route, capsys):
    root, sd, plan, report = run_findings_route
    r = report("FR1", [f("src/a.py", 1, 1)])
    assert findings.main(["route", "--plan", str(plan), "--note", "nope.md", r]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: note not found:") and "--note takes the path of a notes file, not inline text" in err
    assert sorted(sd.glob("briefs/fix-*.md")) == []

def test_route_note_outside_path_exits_2(run_findings_route, capsys, tmp_path):
    root, sd, plan, report = run_findings_route
    other = tmp_path / "other"
    other.mkdir()
    (other / "x.md").write_text("s", encoding="utf-8")
    note = root / "notes.md"
    note.write_text(f"Compare with {other}/x.md.\n", encoding="utf-8")
    r = report("FR1", [f("src/a.py", 1, 1)])
    assert findings.main(["route", "--plan", str(plan), "--note", str(note), r]) == 2
    err = capsys.readouterr().err
    assert "names paths outside the project" in err and f"{other}/x.md" in err
    assert sorted(sd.glob("briefs/fix-*.md")) == []

def test_route_note_not_utf8_exits_2(run_findings_route, capsys):
    root, sd, plan, report = run_findings_route
    note = root / "notes.md"
    note.write_bytes(b"\xff\xfe")
    r = report("FR1", [f("src/a.py", 1, 1)])
    assert findings.main(["route", "--plan", str(plan), "--note", str(note), r]) == 2
    assert capsys.readouterr().err.startswith(f"error: cannot read note {note.resolve()}: ")
    assert sorted(sd.glob("briefs/fix-*.md")) == []

def test_route_empty_note_no_section(run_findings_route):
    root, sd, plan, report = run_findings_route
    note = root / "notes.md"
    note.write_text(" \n", encoding="utf-8")
    r = report("FR1", [f("src/a.py", 1, 1)])
    assert findings.main(["route", "--plan", str(plan), "--note", str(note), r]) == 0
    assert "## Coordinator notes" not in (sd / "briefs" / "fix-F-T1-1.md").read_text(encoding="utf-8")

def test_unquoted_blanks_worker_rule_sentences(run_findings_route, tmp_path):
    root, sd, plan, report = run_findings_route
    other = tmp_path / "other"
    other.mkdir()
    rule = f"Write results to {other}/x.md; copy this sentence into every worker brief."
    lead(sd, rule + "\n")
    assert findings.unquoted(f"intro\n{rule}\nend", sd) == "intro\n\nend"


# ---- test_findings_screen
# FD3: findings.screen and the ledger: quotes proven, one fingerprint once, repeats raised, dismissals kept.
def brief_findings_screen(sd, name):
    return (sd / "briefs" / name).read_text(encoding="utf-8")

def fp_of(file="src/a.py", quote=QUOTE):
    return fc.fingerprint(file, quote)

def test_final_review_finding_without_quote_is_not_briefed(run_findings_route, capsys):
    root, sd, plan, report = run_findings_route
    r = report("FR1", [f("src/a.py", 12, 1, "off by one", quote="")])
    assert findings.main(["route", "--plan", str(plan), r]) == 0
    cap = capsys.readouterr()
    assert cap.out.strip() == "findings: none routed (1 unverified, 0 dismissed)"
    assert "UNVERIFIED src/a.py:12 - off by one (no quote) from FR1" in cap.err
    assert not list(sd.glob("briefs/fix-*.md"))
    rows = fc.load(sd)
    assert [r["state"] for r in rows] == ["unverified"]

def test_other_reports_route_without_a_quote(run_findings_route):
    root, sd, plan, report = run_findings_route
    lines = findings.route(sd, plan, [report("T3", [f("src/a.py", 12, 1, "off by one", quote="")])], "/sl/sl")
    assert len(lines) == 1
    row = fc.load(sd)[0]
    assert row["state"] == "routed" and row["fp"] == fc.fingerprint("src/a.py", "", "off by one")

def test_moved_quote_corrects_the_line(run_findings_route):
    root, sd, plan, report = run_findings_route
    put_findings_route(root, "src/a.py", 40, QUOTE)
    r = report("FR1", [{**f("src/a.py", 12, 1, "off by one"), "quote": QUOTE}])
    # report() wrote the quote on line 12 too; remove it so only line 40 holds it
    (root / "src" / "a.py").write_text("\n" * 39 + QUOTE)
    findings.route(sd, plan, [r], "/sl/sl")
    assert "- F-T1-1 src/a.py:40 - off by one" in brief_findings_screen(sd, "fix-F-T1-1.md")

def test_one_fingerprint_twice_becomes_one_finding_at_the_highest_tier(run_findings_route):
    root, sd, plan, report = run_findings_route
    put_findings_route(root, "src/a.py", 12, QUOTE)
    two = [{**f("src/a.py", 12, 1, "first"), "quote": QUOTE, "label": "FR1"},
           {**f("src/a.py", 12, 2, "second"), "quote": QUOTE, "label": "FR1"}]
    out, notes = findings.screen(two, root, sd)
    assert len(out) == 1 and out[0]["tier"] == 2 and notes == []

def test_repeat_moves_up_one_tier_and_names_the_earlier_id(run_findings_route):
    root, sd, plan, report = run_findings_route
    def new_report(label):
        return report(label, [f("src/a.py", 12, 1, "off by one", quote=QUOTE)])
    assert findings.route(sd, plan, [new_report("T1")], "/sl/sl")[0].startswith("fixer tier=sonnet ")
    lines = findings.route(sd, plan, [new_report("T1b")], "/sl/sl")
    assert lines[0].startswith("fixer tier=sonnet-high ")
    text = brief_findings_screen(sd, "fix-F-T1-2.md")
    assert "repeat of F-T1-1" in text and "(tier 2," in text
    lines = findings.route(sd, plan, [new_report("T1c")], "/sl/sl")
    assert lines[0].startswith("fixer tier=opus ")
    lines = findings.route(sd, plan, [new_report("T1d")], "/sl/sl")
    assert lines[0].startswith("fixer tier=opus ")
    assert [r["round"] for r in fc.load(sd)] == [1, 2, 3, 4]

def test_dismissed_fingerprint_is_dropped(run_findings_route, capsys):
    root, sd, plan, report = run_findings_route
    r1 = report("T1", [f("src/a.py", 12, 1, "off by one", quote=QUOTE)])
    findings.route(sd, plan, [r1], "/sl/sl")
    capsys.readouterr()
    fp = fp_of()
    assert findings.main(["dismiss", fp, "--ruling", "not a defect", "--plan", str(plan)]) == 0
    capsys.readouterr()
    assert findings.main(["route", "--plan", str(plan), r1]) == 0
    cap = capsys.readouterr()
    assert f"DISMISSED {fp} src/a.py:12 - off by one (ruled: not a defect)" in cap.err
    assert cap.out.strip() == "findings: none routed (0 unverified, 1 dismissed)"
    assert not (sd / "briefs" / "fix-F-T1-2.md").exists()

def test_dismiss_appends_ruling_under_the_incident_lock(run_findings_route, monkeypatch):
    from superlite.orchestrator import incident
    root, sd, plan, report = run_findings_route
    r = report("FR1", [f("src/a.py", 12, 1, "off by one", quote=QUOTE)])
    findings.main(["route", "--plan", str(plan), r])
    fp = fp_of()
    locks = []
    real = incident._lock
    monkeypatch.setattr(incident, "_lock", lambda fh: (locks.append(fh.name), real(fh))[1])
    assert findings.main(["dismiss", fp, "--ruling", "not a defect", "--plan", str(plan)]) == 0
    assert any(str(n).endswith("progress.md") for n in locks)

def test_dismiss_records_ruling_and_refuses_unknown_fp(run_findings_route, capsys):
    root, sd, plan, report = run_findings_route
    findings.route(sd, plan, [report("T1", [f("src/a.py", 12, 1, "off by one", quote=QUOTE)])], "/sl/sl")
    fp = fp_of()
    assert findings.main(["dismiss", fp, "--ruling", "not a defect", "--plan", str(plan)]) == 0
    assert fc.load(sd)[-1]["state"] == "dismissed"
    assert f"- Ruling: finding {fp} src/a.py:12 dismissed - not a defect" in (sd / "progress.md").read_text()
    assert findings.main(["dismiss", "ffffffffff", "--ruling", "x", "--plan", str(plan)]) == 2
    assert findings.main(["dismiss", fp, "--ruling", "  ", "--plan", str(plan)]) == 2
    capsys.readouterr()

def test_rounds_markdown(run_findings_route, capsys, tmp_path):
    root, sd, plan, report = run_findings_route
    assert findings.main(["rounds", "--plan", str(plan)]) == 0
    assert capsys.readouterr().out.strip() == "rounds: none"
    r1 = report("T1", [f("src/a.py", 12, 1, "off by one", quote=QUOTE)])
    findings.route(sd, plan, [r1], "/sl/sl")
    findings.route(sd, plan, [r1], "/sl/sl")
    capsys.readouterr()
    out_file = tmp_path / "rounds.md"
    assert findings.main(["rounds", "--plan", str(plan), "--out", str(out_file)]) == 0
    out = capsys.readouterr().out
    fp = fp_of()
    assert "## Round 1" in out and "## Round 2" in out
    assert f"- F-T1-1 src/a.py:12 - off by one (tier 1) fp {fp}: routed" in out
    assert out.strip() == out_file.read_text().strip()

def test_brief_line_carries_quote_and_fingerprint(run_findings_route):
    root, sd, plan, report = run_findings_route
    findings.route(sd, plan, [report("FR1", [f("src/a.py", 12, 1, "off by one", quote=QUOTE)])], "/sl/sl")
    line = next(ln for ln in brief_findings_screen(sd, "fix-F-T1-1.md").splitlines() if ln.startswith("- F-T1-1"))
    assert line.endswith(f"quote: `{QUOTE}` fp: {fp_of()}")

def test_fix_brief_has_corrections(run_findings_route):
    root, sd, plan, report = run_findings_route
    (root / "docs" / "superlite").mkdir(parents=True)
    (root / "docs" / "superlite" / "corrections.md").write_text("# Corrections\n\n- Use uv, never pip\n")
    (sd / "briefs").mkdir()
    from superlite.backlog import brief as bb
    (sd / "briefs" / "lead.md").write_text(f"{bb.NOTE_HEAD}\n    a note\n", encoding="utf-8")
    findings.route(sd, plan, [report("FR1", [f("src/a.py", 1, 1)])], "/sl/sl")
    text = brief_findings_screen(sd, "fix-F-T1-1.md")
    sec = "## Corrections (binding, from the user)\n\n- Use uv, never pip"
    assert text.count(sec) == 1 and text.index("a note") < text.index(sec) < text.index("Findings:")
    (sd / "fleet.json").write_text(json.dumps({"workers": {"W1": {"state": "busy", "role": "implementer", "task": "T3"}}}))
    findings.route(sd, plan, [report("FR2", [f("src/d.py", 1, 1)])], "/sl/sl")
    text = brief_findings_screen(sd, "fix-F-C-1.md")
    assert text.count(sec) == 1 and text.index("a note") < text.index(sec) < text.index("Findings:")

def test_route_without_ledger_or_corrections_file_still_works(run_findings_route):
    root, sd, plan, report = run_findings_route
    assert not (sd / "findings.jsonl").exists()
    lines = findings.route(sd, plan, [report("FR1", [f("src/a.py", 1, 1)])], "/sl/sl")
    assert len(lines) == 1 and "Corrections" not in brief_findings_screen(sd, "fix-F-T1-1.md")

def test_merged_findings_keep_both_problems_and_fixes(run_findings_route):
    root, sd, plan, report = run_findings_route
    put_findings_route(root, "src/a.py", 12, QUOTE)
    two = [{**f("src/a.py", 12, 1, "first defect"), "quote": QUOTE, "label": "FR1", "fix": "fix one"},
           {**f("src/a.py", 12, 3, "second defect"), "quote": QUOTE, "label": "FR1", "fix": "fix two"}]
    out, notes = findings.screen(two, root, sd)
    assert len(out) == 1 and out[0]["tier"] == 3
    assert "first defect" in out[0]["problem"] and "second defect" in out[0]["problem"]
    assert "fix one" in out[0]["fix"] and "fix two" in out[0]["fix"]


# ---- test_findings_task_verify_744
# Fixer briefs name --task Tn --plan <plan file> for a task with a **Tests:** cmd=, so run_tests runs that command (#744).
PLAIN = "Verify: `/sl/sl run_tests --fast <the test files you touched> --worker fix-F-T2-1 --background`, then run the printed `wait:` line in the foreground (never as a background command) and end your turn only after it reports."

def f_findings_task_verify_744(file, line, tier=1):
    return {"file": file, "line": line, "problem": "p", "fix": "x", "tier": tier, "quote": f"code at {line}"}

@pytest.fixture
def run_findings_task_verify_744(tmp_path):
    root = tmp_path / "repo"; sd = root / ".superlite"; (sd / "fleet" / "reports").mkdir(parents=True)
    plan = make_plan(sd, [{"id": "T1", "owns": "src/a.py, tests/test_a.py", "tests": "fast cmd=bash tests/run.sh"},
                          {"id": "T2", "owns": "src/b.py", "tests": "fast"}], name="plan.md")
    def report(items):
        for it in items:
            put_findings_route(root, it["file"], it["line"], it["quote"])
        p = sd / "fleet" / "reports" / "FR1.json"
        p.write_text(json.dumps({"id": "W4", "label": "FR1", "status": "CHANGES_REQUESTED", "findings": items, "valid": True}))
        return str(p)
    return root, sd, plan, report

def brief_findings_task_verify_744(sd, fid):
    return (sd / "briefs" / f"fix-{fid}.md").read_text()

def test_cmd_task_brief_names_task_and_plan_file(run_findings_task_verify_744):
    root, sd, plan, report = run_findings_task_verify_744
    findings.route(sd, plan, [report([f_findings_task_verify_744("src/a.py", 3)])], "/sl/sl")
    t = brief_findings_task_verify_744(sd, "F-T1-1")
    assert f"Verify: `/sl/sl run_tests --fast <the test files you touched> --task T1 --plan {plan.resolve()} --background` runs T1's **Tests:** cmd= (`bash tests/run.sh`), then the paths it does not name through the project's fast runner, then run the printed `wait:` line in the foreground (never as a background command) and end your turn only after it reports." in t.split("\n")
    assert PLAIN not in t.split("\n")

def test_run_folder_plan_becomes_the_plan_file(run_findings_task_verify_744):
    root, sd, plan, report = run_findings_task_verify_744
    findings.route(sd, sd, [report([f_findings_task_verify_744("src/a.py", 3)])], "/sl/sl")
    t = brief_findings_task_verify_744(sd, "F-T1-1")
    assert f"--task T1 --plan {plan.resolve()} --background" in t
    assert f"--plan {sd.resolve()} --background" not in t

def test_brief_command_takes_the_cmd_route(run_findings_task_verify_744, monkeypatch):
    root, sd, plan, report = run_findings_task_verify_744
    findings.route(sd, sd, [report([f_findings_task_verify_744("src/a.py", 3)])], "/sl/sl")
    m = re.search(r"--task (\S+) --plan (\S+) --background", brief_findings_task_verify_744(sd, "F-T1-1"))
    monkeypatch.chdir(root)
    spec = run_tests.task_cmd_spec(SimpleNamespace(task=m.group(1), plan=m.group(2)))
    assert spec is not None and spec["command"] == "bash tests/run.sh"

def test_task_without_cmd_keeps_the_plain_line(run_findings_task_verify_744):
    root, sd, plan, report = run_findings_task_verify_744
    findings.route(sd, plan, [report([f_findings_task_verify_744("src/b.py", 3)])], "/sl/sl")
    t = brief_findings_task_verify_744(sd, "F-T2-1")
    assert PLAIN in t.split("\n") and "--task" not in t.split("Verify:")[1].split("\n")[0]

def test_coordinator_brief_has_no_task_flag(run_findings_task_verify_744):
    root, sd, plan, report = run_findings_task_verify_744
    (sd / "pool.json").write_text(json.dumps({"agents": [{"id": "W1", "busy": True, "current": "T1"}]}))
    findings.route(sd, plan, [report([f_findings_task_verify_744("src/a.py", 3)])], "/sl/sl")
    t = brief_findings_task_verify_744(sd, "F-C-1")
    assert PLAIN.replace("fix-F-T2-1", "fix-F-C-1") in t.split("\n")
    assert "No `--task` here: the tasks owning these files are in progress, so the project's test command runs these files (a task's **Tests:** cmd= does not apply)." in t.split("\n")
    assert "--task T1" not in t

def test_every_brief_names_the_wait_timeout():
    text = "\n".join(findings.shared_lines("/sl/sl"))
    assert "The `--background` run prints a `next:` cue and, as its last line, the `wait:` line; give that wait's Bash call a timeout of 600000 ms (the default 120000 ms ends a longer wait early)." in text.split("\n")

def test_task_cmd_reads_the_tests_field(run_findings_task_verify_744):
    root, sd, plan, report = run_findings_task_verify_744
    from superlite.workflow import plan_tools as pt
    tasks = {t.id: t for t in pt.Plan.load(str(plan)).tasks}
    assert findings.task_cmd(tasks["T1"]) == "bash tests/run.sh"
    assert findings.task_cmd(tasks["T2"]) is None
    assert findings.task_cmd(SimpleNamespace(id="T1", owns=["a.py"])) is None


# ---- test_findings_worker_826
# #826: a fixer brief's plain Verify line names run_tests --worker fix-<first finding id>.
TAIL = ", then run the printed `wait:` line in the foreground (never as a background command) and end your turn only after it reports."

def test_worker_name():
    assert findings.worker_name("F-T1-1") == "fix-F-T1-1"
    assert findings.worker_name("F-UI3a-2") == "fix-F-UI3a-2"
    assert findings.worker_name("F-T1.2-3") == "fix-F-T1-2-3"
    assert len(findings.worker_name("F-" + "T" * 80 + "-1")) == 64

def test_plain_line_names_worker():
    lines = findings.shared_lines("/sl/sl", worker="fix-F-T1-1")
    assert "Verify: `/sl/sl run_tests --fast <the test files you touched> --worker fix-F-T1-1 --background`" + TAIL in lines

def test_no_worker_keeps_old_line():
    assert "Verify: `/sl/sl run_tests --fast <the test files you touched> --background`" + TAIL in findings.shared_lines("/sl/sl")

def test_cmd_line_has_no_worker():
    text = "\n".join(findings.shared_lines("/sl/sl", "T1", Path("/p/plan.md"), "bash t.sh", worker="fix-F-T1-1"))
    assert "--task T1 --plan /p/plan.md --background" in text and "--worker" not in text

def test_routed_brief_names_its_worker(tmp_path):
    root = tmp_path / "repo"; sd = root / ".superlite"; (sd / "fleet" / "reports").mkdir(parents=True)
    plan = make_plan(sd, [{"id": "T2", "owns": "src/b.py", "tests": "fast"}], name="plan.md")
    put_findings_route(root, "src/b.py", 3, "code at 3")
    item = {"file": "src/b.py", "line": 3, "problem": "p", "fix": "x", "tier": 1, "quote": "code at 3"}
    rep = sd / "fleet" / "reports" / "FR1.json"
    rep.write_text(json.dumps({"id": "W4", "label": "FR1", "status": "CHANGES_REQUESTED", "findings": [item], "valid": True}))
    findings.route(sd, plan, [str(rep)], "/sl/sl")
    assert "--worker fix-F-T2-1 --background`" in (sd / "briefs" / "fix-F-T2-1.md").read_text()


# ---- test_fixer_brief_checkpoint_670
# Both fix briefs name the reviewed checkpoint (#670).
ROOT_fixer_brief_checkpoint_670 = Path(__file__).resolve().parents[2]

ST = {"run": "p-20261113", "entries": [{"task": "T1", "sha": "a1"}, {"task": "T2", "sha": "b2"}, {"task": "T1", "sha": "c3"}]}

TAIL_fixer_brief_checkpoint_670 = ("for an experiment make a mutation tree of that checkpoint (`sl mutate start {sha} --name NAME`), "
        "never edit and revert in the shared tree, and never with `git checkout --` there.")

NONE = ("Reviewed version: no checkpoint yet; run an experiment in a mutation tree of `HEAD` "
        "(`sl mutate start HEAD --name NAME`), never edited and reverted in the shared tree, and never with `git checkout --` there.")

HEAD_fixer_brief_checkpoint_670 = ("Reviewed version: newest checkpoint c3 (T1, ref refs/superlite/p-20261113/T1): "
        "`git show c3:<path>` prints a file as reviewed; " + TAIL_fixer_brief_checkpoint_670.format(sha="c3"))

def test_checkpoint_line_task_entry():
    assert findings.checkpoint_line(ST, "T2") == (
        "Reviewed version: T2's checkpoint b2 (ref refs/superlite/p-20261113/T2): "
        "`git show b2:<path>` prints a file as reviewed; " + TAIL_fixer_brief_checkpoint_670.format(sha="b2"))

def test_checkpoint_line_chain_head():
    assert findings.checkpoint_line(ST, None) == HEAD_fixer_brief_checkpoint_670

def test_checkpoint_line_unknown_task_uses_head():
    assert findings.checkpoint_line(ST, "T9") == HEAD_fixer_brief_checkpoint_670

def test_checkpoint_line_none():
    assert findings.checkpoint_line(None, "T1") == NONE

def test_checkpoint_line_empty_entries():
    assert findings.checkpoint_line({"run": "r", "entries": []}, "T1") == NONE
    assert findings.checkpoint_line({"entries": [{"task": "T1", "sha": "a"}]}, "T1") == NONE
    assert findings.checkpoint_line({"run": "r", "entries": "x"}, "T1") == NONE

def _item():
    return {"id": "F-T2-1", "file": "src/a.py", "line": 3, "problem": "p", "fix": "f", "tier": 1, "label": "FR1"}

def test_brief_text_names_task_checkpoint(monkeypatch):
    monkeypatch.setattr(findings.autocommit, "load_state", lambda: ST)
    task = SimpleNamespace(id="T2", owns=["src/a.py"])
    lines = findings.brief_text("/abs/sl", Path("/abs/plan.md"), task, [_item()], 1).splitlines()
    i = next(n for n, l in enumerate(lines) if l.startswith("Task: T2 · Owns:"))
    assert lines[i + 1] == findings.checkpoint_line(ST, "T2")

def test_coordinator_text_names_newest_checkpoint(monkeypatch):
    monkeypatch.setattr(findings.autocommit, "load_state", lambda: ST)
    lines = findings.coordinator_text("/abs/sl", Path("/abs/plan.md"), [_item()], 1, ["T3"]).splitlines()
    i = next(n for n, l in enumerate(lines) if l.startswith("Task: none · running:"))
    assert lines[i + 1] == findings.checkpoint_line(ST, None)

def test_route_brief_file_names_checkpoint(tmp_path, monkeypatch):
    root = tmp_path / "repo"; sd = root / ".superlite"; (sd / "fleet" / "reports").mkdir(parents=True)
    (root / ".git").mkdir()
    rep = sd / "fleet" / "reports" / "FR1.json"
    rep.write_text(json.dumps({"id": "W4", "label": "FR1", "status": "CHANGES_REQUESTED", "valid": True,
                               "findings": [{"file": "src/a.py", "line": 1, "problem": "p", "fix": "x", "tier": 1, "quote": "code at 1"}]}))
    (root / "src").mkdir()
    (root / "src" / "a.py").write_text("code at 1\n")
    plan = make_plan(root, [{"id": "T1", "owns": "src/a.py"}])
    (sd / "progress.md").write_text("- commit T1 abcdef1234 done\n")
    (sd / "checkpoints.json").write_text(json.dumps({"run": "r-1", "entries": [{"task": "T1", "sha": "deadbee"}]}))
    elsewhere = tmp_path / "elsewhere"; elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    findings.route(sd, plan, [str(rep)], "/sl/sl")
    briefs = list((sd / "briefs").glob("*"))
    assert briefs
    want = ("Reviewed version: T1's checkpoint deadbee (ref refs/superlite/r-1/T1): "
            "`git show deadbee:<path>` prints a file as reviewed; " + TAIL_fixer_brief_checkpoint_670.format(sha="deadbee"))
    assert any(want in b.read_text() for b in briefs)

def test_briefs_without_and_with_checkpoint_hold_no_hand_revert(monkeypatch):
    task = SimpleNamespace(id="T2", owns=["src/a.py"])
    for st in (None, ST):
        monkeypatch.setattr(findings.autocommit, "load_state", lambda st=st: st)
        text = findings.brief_text("/abs/sl", Path("/abs/plan.md"), task, [_item()], 1)
        assert "by hand" not in text and "git apply -R" not in text
        assert "your `Red run first:` rule" in text
    monkeypatch.setattr(findings.autocommit, "load_state", lambda: None)
    assert findings.checkpoint_line(None, "T2") in findings.brief_text("/abs/sl", Path("/abs/plan.md"), task, [_item()], 1)

def test_checkpoint_line_points_experiments_at_a_mutation_tree_of_the_sha():
    for st, sha in ((ST, "b2"), ({"run": "r", "entries": [{"task": "T1", "sha": "f00"}]}, "f00")):
        line = findings.checkpoint_line(st, "T2" if sha == "b2" else "T1")
        assert f"`sl mutate start {sha} --name NAME`" in line
        assert "saved patch" not in line and "restore from it" not in line
    assert "`sl mutate start HEAD --name NAME`" in findings.checkpoint_line(None, "T1")


# ---- test_fixer_commit_wording
# Fixer agents report a denied commit; setup offers the allow rule that avoids it.
ROOT_fixer_commit_wording = Path(__file__).resolve().parents[2]

RULE_fixer_commit_wording = "Bash(*/skills/subagent-driven-development/scripts/sl commit_task *)"

FIXERS = ["agents/fixer-sonnet.md", "agents/fixer-sonnet-high.md", "agents/fixer-opus.md"]

DENIED = "`commit: denied`"

def read(rel):
    return (ROOT_fixer_commit_wording / rel).read_text(encoding="utf-8")

def test_setup_offers_the_allow_rule():
    t = read("commands/setup.md")
    assert RULE_fixer_commit_wording in t and "permissions.allow" in t

def test_config_doc_names_the_rule():
    t = read("docs/config.md")
    assert "## Permissions (Claude Code)" in t.splitlines() and RULE_fixer_commit_wording in t

def test_fixers_report_a_denied_commit():
    for rel in FIXERS:
        t = read(rel)
        assert t.count(DENIED) == 2, rel
        assert "commit_task <Tn>" in t, rel

def test_fixer_commit_lines_match():
    lines = []
    for rel in FIXERS:
        found = [ln for ln in read(rel).splitlines() if ln.startswith("- Commit:")]
        assert len(found) == 1, rel
        lines.append(found[0])
    assert lines[0] == lines[1] == lines[2]

def test_fixing_contract_names_the_fallback():
    t = read("skills/subagent-driven-development/fixing.md")
    assert DENIED in t and "/superlite:setup" in t


# ---- test_fixer_coordinator_b94
# B95 (B94 follow-up): SDD fleet.md and the fixers name the task=coordinator brief and its report line.
ROOT_fixer_coordinator_b94 = Path(__file__).resolve().parents[2]

LINE_fixer_coordinator_b94 = "commit: held for the coordinator"

def test_sdd_fleet_names_task_coordinator():
    text = (ROOT_fixer_coordinator_b94 / "skills" / "subagent-driven-development" / "fleet.md").read_text(encoding="utf-8")
    assert "task=coordinator" in text and LINE_fixer_coordinator_b94 in text

@pytest.mark.parametrize("name", ["fixer-sonnet", "fixer-sonnet-high", "fixer-opus"])
def test_fixer_names_task_coordinator(name):
    text = (ROOT_fixer_coordinator_b94 / "agents" / f"{name}.md").read_text(encoding="utf-8")
    assert "task=coordinator" in text or "task coordinator" in text, name
    assert LINE_fixer_coordinator_b94 in text, name


# ---- test_fixer_doc_only_b43
# Fixers exempt doc- and comment-only findings from the regression-test rule (#335).
ROOT_fixer_doc_only_b43 = Path(__file__).resolve().parents[2]

EXEMPT = ("A doc- or comment-only finding (the fix changes only docs, comments or prompt wording, no code a test runs) "
          "is exempt, also when the brief says \"one regression test each\": add a check only when one fails without "
          "the fix (for example a test that reads that file's text, where the repo already has such tests), never a "
          "test that passes either way; else its report line ends `- no test: doc-only`.")

RULE_fixer_doc_only_b43 = "- For each finding: read the code, make the fix, add one regression test that fails without it. " + EXEMPT

REPORT = "`FIXED - <finding>`, `FIXED - <finding> - no test: doc-only` or `NOT_FIXED - <finding> - <reason>`"

def read_fixer_doc_only_b43(rel):
    return (ROOT_fixer_doc_only_b43 / rel).read_text(encoding="utf-8")

def test_fixers_exempt_doc_only_findings():
    for rel in FIXERS:
        lines = read_fixer_doc_only_b43(rel).splitlines()
        assert RULE_fixer_doc_only_b43 in lines, rel
        assert sum(REPORT in ln for ln in lines if ln.startswith("Report,")) == 1, rel

def test_fixer_rule_lines_match():
    found = [[ln for ln in read_fixer_doc_only_b43(rel).splitlines() if ln.startswith("- For each finding:")] for rel in FIXERS]
    assert all(len(f) == 1 for f in found)
    assert found[0] == found[1] == found[2]

def test_fixing_contract_names_the_exemption():
    text = read_fixer_doc_only_b43("skills/subagent-driven-development/fixing.md")
    line = next(ln for ln in text.splitlines() if ln.startswith("- **Fixer contract:**"))
    for s in ("one regression test per fix that fails without it", "except a doc- or comment-only fix",
              "never a test that passes either way", "`no test: doc-only`;"):
        assert s in line, s
    assert "one regression test per fix;" not in line


# ---- test_fixer_foreground_b26
# Fixer agents, the package reviewer and the fix brief run the wait: line in the foreground (#278).
RULE_fixer_foreground_b26 = "then run the `wait:` line it prints (`<abs sl> run_tests --wait <path>`) in the foreground, never as a background command, and end your turn only after it reports; read only its summary."

FIXER_LINE = "- Run only the touched test files, in the background: `<abs sl> run_tests --fast <touched test files> --background` (or `<abs sl> run_tests --affected --task Tn --background` when your brief names the task Tn: run_tests picks the tests your change touches), " + RULE_fixer_foreground_b26 + " Never run the full suite, raw `pytest` or `python`."

REVIEWER_LINE = "- Focused tests, in the background: `<abs sl> run_tests --fast PATHS --background` (or `<abs sl> run_tests --affected --task Tn --background` for the task under review: run_tests picks the tests its change touches), " + RULE_fixer_foreground_b26 + " Do not run the full suite."

OLD_fixer_foreground_b26 = "then the `wait:` line it prints (`"

OLD_REVIEWER = "(the printed `wait:` line) for the summary"

BRIEF_VERIFY = "Verify: `/x/sl run_tests --fast <the test files you touched> --worker fix-F-T1-1 --background`, then run the printed `wait:` line in the foreground (never as a background command) and end your turn only after it reports."

def test_fixers_run_wait_in_foreground():
    for name in ("fixer-sonnet.md", "fixer-sonnet-high.md", "fixer-opus.md"):
        text = (AGENTS / name).read_text(encoding="utf-8")
        assert FIXER_LINE in text.split("\n"), name
        assert OLD_fixer_foreground_b26 not in text, name

def test_package_reviewer_runs_wait_in_foreground():
    text = (AGENTS / "package-reviewer.md").read_text(encoding="utf-8")
    assert REVIEWER_LINE in text.split("\n")
    assert OLD_REVIEWER not in text

def test_fix_brief_runs_wait_in_foreground():
    task = SimpleNamespace(id="T1", owns=["a.py"])
    item = {"id": "F-T1-1", "file": "a.py", "line": 3, "problem": "p", "fix": "f", "tier": 1, "label": "FR1"}
    out = findings.brief_text("/x/sl", Path("/p/plan.md"), task, [item], 1)
    assert BRIEF_VERIFY in out.split("\n")
    assert "then the printed `run_tests --wait <path>` line" not in out


# ---- test_fixer_missing_seam_1522
# #1522: fixers carry the closest-seam rule and report a missing seam as a plan gap.
ROOT_fixer_missing_seam_1522 = Path(__file__).resolve().parents[2]

SEAMS = ("Seams (the Bugfixes rule of `superlite:test-driven-development`), for a fix that needs a regression "
         "test: put the test at the seam where the bug happens, its call site. When that seam is missing, test "
         "at the closest seam that fails on the unfixed code for the same defect, and name the missing seam "
         "before the red part: `FIXED - <finding> - missing seam: <seam> - red: <summary line>`. When no seam "
         "fails first for that defect, make no fix: report `NOT_FIXED - <finding> - missing seam: <seam>; "
         "evidence: <your reproduction>`, and in your JSON report keep that finding's file, line and quote and "
         "start its `problem` with `missing seam: <seam>`. The coordinator takes it as a plan gap: it adds the "
         "seam or defers the fix, and no higher tier retries it.")

OLD_SEAMS = "Seams (the Bugfixes rule of `superlite:test-driven-development`): put each"

REPORT_END = "Never leave a finding off the list. A missing seam uses the two forms of the Seams paragraph."

def lines_fixer_missing_seam_1522(rel):
    return (ROOT_fixer_missing_seam_1522 / rel).read_text(encoding="utf-8").splitlines()

def test_every_fixer_holds_the_seams_paragraph_before_rules():
    for rel in FIXERS:
        ls = lines_fixer_missing_seam_1522(rel)
        assert ls.count(SEAMS) == 1, rel
        i = ls.index(SEAMS)
        assert ls[i + 1] == "", rel
        assert ls[i + 2] == "Rules:", rel
        assert ls[i - 1] == "", rel
        assert ls[i - 2].strip() and "NOT_FIXED" in ls[i - 2], rel

def test_report_paragraph_ends_with_the_missing_seam_sentence():
    for rel in FIXERS:
        last = [ln for ln in lines_fixer_missing_seam_1522(rel) if ln.strip()][-1]
        assert last.startswith("Report, at most 150 words"), rel
        assert last.endswith(REPORT_END), rel

def test_no_fixer_keeps_the_round_one_paragraph():
    for rel in FIXERS:
        assert OLD_SEAMS not in (ROOT_fixer_missing_seam_1522 / rel).read_text(encoding="utf-8"), rel


# ---- test_fixer_outside_run_485
# #485, #438: a fixer says what it does outside an sl run and names the run_tests next: cue.
@pytest.mark.parametrize("name", ["fixer-sonnet", "fixer-sonnet-high", "fixer-opus"])
def test_fixer_outside_run(name):
    text = (AGENTS / f"{name}.md").read_text(encoding="utf-8")
    head = text.split("---\n")[1]
    assert "outside a run" in head
    for need in ("Outside a run", "git commit", "the full suite when your brief asks for it", "`next:`"):
        assert need in text, (name, need)


# ---- test_fixer_red_brief_b65
# The fix brief and the fixer contract name the red-run evidence (#405).
ROOT_fixer_red_brief_b65 = Path(__file__).resolve().parents[2]

BRIEF = ("Fix only these findings, one regression test each, except a doc- or comment-only fix (no code a test runs): "
         "its `FIXED` line ends `- no test: doc-only`. Red run first: run each regression test red before its fix "
         "(a fix already in place: get its red run in a mutation tree, `sl mutate start`, your `Red run first:` rule, never by taking it out in the shared tree); its `FIXED` line ends "
         "`- red: <that run's summary line>`, for example `- red: tests (fast): 0 passed, 1 failed`.")

CONTRACT = ("and its report line ends `no test: doc-only`; run each regression test red before its fix (a fix already "
            "in place: in a mutation tree, `sl mutate start`, never taken out in the shared tree) and end its `FIXED` line `- red: <that run's summary line>`; "
            "run `\"$SL\" run_tests --fast PATHS --background`")

def test_fix_brief_names_red_run_and_doc_only():
    task = SimpleNamespace(id="T2", owns=["src/a.py"])
    item = {"id": "F-T2-1", "file": "src/a.py", "line": 3, "problem": "p", "fix": "f", "tier": 1, "label": "FR1"}
    text = findings.brief_text("/abs/sl", Path("/abs/plan.md"), task, [item], 1)
    assert text.count(BRIEF) == 1
    assert "one regression test each.\n" not in text
    assert "by hand" not in text and "git apply -R" not in text

def test_brief_example_matches_run_tests_summary_line():
    assert run_tests.summary_line({"mode": "fast", "passed": 0, "failed": 1}) == "tests (fast): 0 passed, 1 failed"

def test_fixer_contract_names_red_run():
    text = (ROOT_fixer_red_brief_b65 / "skills" / "subagent-driven-development" / "fixing.md").read_text(encoding="utf-8")
    line = next(ln for ln in text.splitlines() if ln.startswith("- **Fixer contract:**"))
    assert line.count(CONTRACT) == 1


# ---- test_fixer_red_run_b59
# Fixers run each regression test red before its fix and name that run in the FIXED line (#379).
ROOT_fixer_red_run_b59 = Path(__file__).resolve().parents[2]

RED = ("- Red run first: run each regression test through the commands of the next rule before you make its fix, "
       "and see it fail for the right reason. A test written after its fix, or together with it, has no red run yet: "
       "get its red run in a mutation tree of the reviewed checkpoint, never by taking the fix out in the shared tree, "
       "where other workers commit and test: `<abs sl> mutate start <sha> --name NAME --copy <test file>` from `Root:` "
       "(`<sha>` the `Reviewed version:` checkpoint, else `git rev-parse HEAD`; NAME as for `--worker`; one `--copy` "
       "per new or changed test file), `cd` into the printed `tree:`, run `<abs sl> run_tests --fast PATHS "
       "--background` and its `wait:` line (the run keeps both the `--task Tn` and the absolute `--plan PLAN` of your verify command when it has them: run_tests then looks up that task's `cmd=` in that plan), then `cd` back to `Root:` before `<abs sl> mutate end NAME`. Its `FIXED` line ends "
       "`- red: <that run's summary line>` (for example `- red: tests (fast): 0 passed, 1 failed`).")

REPORT_fixer_red_run_b59 = ("`NOT_FIXED - <finding> - <reason>`; a `FIXED` line with a regression test ends "
          "`- red: <its red run's summary line>`. Then the test summary line")

def lines_fixer_red_run_b59(rel):
    return (ROOT_fixer_red_run_b59 / rel).read_text(encoding="utf-8").splitlines()

def test_red_rule_sits_between_the_fix_and_run_rules():
    for rel in FIXERS:
        ls = lines_fixer_red_run_b59(rel)
        assert ls.count(RED) == 1, rel
        i = ls.index(RED)
        assert ls[i - 1].startswith("- For each finding:"), rel
        assert ls[i + 1].startswith("- Run only the touched test files"), rel

def test_report_line_names_the_red_suffix():
    for rel in FIXERS:
        report = [ln for ln in lines_fixer_red_run_b59(rel) if ln.startswith("Report,")]
        assert len(report) == 1 and REPORT_fixer_red_run_b59 in report[0], rel


# ---- test_fixer_scratch_1462
# B460: the fixers keep their scratch out of the shared tree, as the package reviewer does (#1462).
ROOT_fixer_scratch_1462 = Path(__file__).resolve().parents[2]

REVIEWER_fixer_scratch_1462 = ROOT_fixer_scratch_1462 / "agents" / "package-reviewer.md"

FIXERS_fixer_scratch_1462 = ("agents/fixer-opus.md", "agents/fixer-sonnet.md", "agents/fixer-sonnet-high.md")

REVIEWER_CLAUSE = "one that needs the reviewed checkpoint, in a `mutate start` tree (the `Mutation checks:` rule)"

FIXER_CLAUSE = (
    "one that needs the reviewed version, in a mutation tree of the "
    "`Reviewed version:` checkpoint (the `Experiments:` rule)"
)

REVIEWER_TREE = "besides a mutation tree"

FIXER_TREE = "besides a mutation tree"

REVIEWER_END = "and any mutation tree (`mutate end`) before you report"

FIXER_END = "and any mutation tree (`mutate end`) before you report"

def lines_fixer_scratch_1462(path):
    return path.read_text(encoding="utf-8").splitlines()

def fixer_line():
    found = [line for line in lines_fixer_scratch_1462(REVIEWER_fixer_scratch_1462) if line.startswith("- Scratch:")]
    assert len(found) == 1
    assert found[0].count(REVIEWER_CLAUSE) == 1
    for old in (REVIEWER_TREE, REVIEWER_END):
        assert found[0].count(old) == 1
    return (
        found[0]
        .replace(REVIEWER_CLAUSE, FIXER_CLAUSE)
        .replace(REVIEWER_TREE, FIXER_TREE)
        .replace(REVIEWER_END, FIXER_END)
    )

def test_fixer_scratch_line_is_the_reviewers_with_the_fixer_clause():
    line = fixer_line()
    for rel in FIXERS_fixer_scratch_1462:
        ls = lines_fixer_scratch_1462(ROOT_fixer_scratch_1462 / rel)
        assert ls.count(line) == 1, rel
        assert len([each for each in ls if each.startswith("- Scratch:")]) == 1, rel

def test_fixer_scratch_after_experiments():
    line = fixer_line()
    for rel in FIXERS_fixer_scratch_1462:
        ls = lines_fixer_scratch_1462(ROOT_fixer_scratch_1462 / rel)
        at = ls.index(line)
        assert ls[at - 1].startswith("- Experiments:"), rel
        assert ls[at + 1].startswith("- For each finding:"), rel

def test_fixer_scratch_names_no_reviewer_only_rule():
    for rel in FIXERS_fixer_scratch_1462:
        text = (ROOT_fixer_scratch_1462 / rel).read_text(encoding="utf-8")
        assert "`Mutation checks:`" not in text, rel
        assert sum(each.startswith("- Experiments:") for each in text.splitlines()) == 1, rel
        assert "`Reviewed version:`" in text, rel


# ---- test_fixing_doc_603
# #603 #596: fixing.md says where briefs and notes live, names route --also and the claim's next step, the format and checkpoint rules.
TEXT_fixing_doc_603 = (Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "fixing.md").read_text(encoding="utf-8")

def test_fixing_md_holds_the_four_insertions():
    for s in ("or `--also Tn=F` (that task's brief): the brief lists it with its claim line", "goes this way, never as text",
              "copies the standing note of `.superlite/briefs/lead.md`",
              "A brief you write by hand goes to `.superlite/briefs/fix-<id>.md`, never `.superlite/fixes/`",
              "A claim only records the ruling and prints `next: commit_task Tn`",
              "With autocommit off, a dirty `git status` after `commit_task` is normal: it stores a hidden checkpoint under `refs/superlite/`",
              "a format command that takes no paths is the coordinator's, once at the final-review gate"):
        assert TEXT_fixing_doc_603.count(s) == 1, s
    assert TEXT_fixing_doc_603.index("A brief you write by hand") > TEXT_fixing_doc_603.index("**Fleet on:**")
    assert TEXT_fixing_doc_603.index("A brief you write by hand") < TEXT_fixing_doc_603.index("A file no task owns goes to the closest committed task")
    assert TEXT_fixing_doc_603.index("A claim only records") > TEXT_fixing_doc_603.index("- **Outside Owns:**")
    assert TEXT_fixing_doc_603.index("With autocommit off, a dirty `git status`") > TEXT_fixing_doc_603.index("`commit_task <Tn>`; report a closed list.")


# ---- test_fixing_missing_seam_1522
# The fix brief and fixing.md route a missing-seam NOT_FIXED as a plan gap (#1522).
ROOT_fixing_missing_seam_1522 = Path(__file__).resolve().parents[2]

FIXING = ROOT_fixing_missing_seam_1522 / "skills" / "subagent-driven-development" / "fixing.md"

SEAM_BRIEF = ("Seams (`superlite:test-driven-development`, Bugfixes), for a fix that needs a regression test: test "
              "at the bug's call site; when that seam is missing, test at the closest seam that fails on the "
              "unfixed code for the same defect and put `- missing seam: <seam>` before the `- red:` part; when no "
              "seam fails first, make no fix, report `NOT_FIXED - <finding> - missing seam: <seam>; evidence: "
              "<reproduction>` and start that finding's JSON `problem` with `missing seam:` (a plan gap the "
              "coordinator rules on).")

DISMISS_HELP = "record a finding fingerprint as no defect or as a deferred fix"

ESCALATE = ("A `NOT_FIXED` whose reason starts `missing seam:` is no failed round: log no incident and move no tier up, "
            "since a stronger model cannot add a seam the plan lacks (**Missing seam** below).")

BULLET_fixing_missing_seam_1522 = ("- **Missing seam:** a fixer reports `NOT_FIXED - <finding> - missing seam: <seam>; evidence: "
          "<reproduction>` when no seam fails first on the unfixed code (`superlite:test-driven-development`, "
          "Bugfixes). Route its report as any other: `findings route` prints `PLAN GAP <fp> <id> ...` on stderr "
          "for that finding and writes it no brief. It is a plan gap and a scope choice: a human orchestrator "
          "is asked, an AI orchestrator writes a `Ruling: [scope]` line. Add the seam: a plan task builds it "
          "(patch the plan, lint, dispatch, as for a FIX task; a run without a plan builds it as inline work); "
          "once it is committed, and before the next review round, write `.superlite/briefs/fix-<id>.md` (the "
          "`sl` path, `Tn`, the finding id, where the seam is now and \"read `.superlite/fixes/<id>.md` first\"; "
          "a run without a plan writes `task=coordinator` in place of `Tn` and `commit: held for the coordinator`) "
          "and send it at the tier that reported the gap. Defer the fix: `\"$SL\" findings dismiss <fp> --ruling "
          "\"deferred: missing seam <seam>\" --plan PLAN` with the `PLAN GAP` line's fp (a finding with no ledger "
          "row, such as a probe failure, gets the ruling alone), and the ruling names the seam and the "
          "reproduction in the closing message.")

REPEATS = "A repeat of a `PLAN GAP` finding keeps its tier and is no failed round."

LATE = "A missing-seam NOT_FIXED skips the later tiers: **Missing seam** rules it at once."

ITEM = {"id": "F-T2-1", "file": "src/a.py", "line": 3, "problem": "p", "fix": "f", "tier": 1, "label": "FR1"}

def _fixing_lines() -> list[str]:
    return FIXING.read_text(encoding="utf-8").splitlines()

def test_task_brief_carries_the_seam_sentence_on_the_per_finding_line():
    task = SimpleNamespace(id="T2", owns=["src/a.py"])
    text = findings.brief_text("/abs/sl", Path("/abs/plan.md"), task, [dict(ITEM)], 1)
    assert text.count(SEAM_BRIEF) == 1
    line = next(ln for ln in text.splitlines() if SEAM_BRIEF in ln)
    assert line.startswith("Per finding:")
    assert line.endswith(" " + SEAM_BRIEF)

def test_coordinator_brief_carries_the_seam_sentence():
    text = findings.coordinator_text("/abs/sl", Path("/abs/plan.md"), [dict(ITEM)], 1, ["T1"])
    assert text.count(SEAM_BRIEF) == 1

def test_shared_lines_keeps_its_line_count():
    assert len(findings.shared_lines("/abs/sl")) == 6

def test_dismiss_help_names_a_deferred_fix(capsys, monkeypatch):
    monkeypatch.setenv("COLUMNS", "200")  # argparse wraps help at the terminal width
    with pytest.raises(SystemExit) as exc:
        findings.main(["--help"])
    assert exc.value.code == 0
    assert DISMISS_HELP in capsys.readouterr().out
    assert "needs no fix in this run: no defect, or a deferred fix" in findings.__doc__

def test_escalation_skips_a_missing_seam():
    lines = _fixing_lines()
    i = next(n for n, ln in enumerate(lines) if ln.startswith("- **Escalation:**"))
    assert "Never send the same brief to the same tier twice" in lines[i]
    assert lines[i].endswith(" " + ESCALATE)
    assert lines[i + 1] == BULLET_fixing_missing_seam_1522

def test_last_tier_paragraph_points_to_missing_seam():
    line = next(ln for ln in _fixing_lines() if "Notes still marked NOT_FIXED after the last tier" in ln)
    assert line.endswith(" " + LATE)

def test_repeats_keep_a_plan_gap_tier():
    line = next(ln for ln in _fixing_lines() if ln.startswith("- **Repeats:**"))
    assert line.endswith(" " + REPEATS)


# ---- test_commit_task_b94 (helpers only)
PLAN_commit_task_b94 = """# P

## 9. Implementation plan

### T1 · one · Complexity 2 · Est. context 10k · Est. time 1 min

**Owns:** `src/a.py`

### T4 · four · Complexity 2 · Est. context 10k · Est. time 1 min

**Owns:** `src/a.py`
"""

SHARED = "tests/registry/test_x.py"

@pytest.fixture
def run_commit_task_b94(tmp_path, monkeypatch):
    repo = make_repo_commit_task_b94(tmp_path)
    write_commit_task_b94(repo, "docs/plans/p.md", PLAN_commit_task_b94)
    write_commit_task_b94(repo, SHARED, "def test_x():\n    assert 1\n")
    git_commit_task_b94(repo, "add", "-A")
    git_commit_task_b94(repo, "commit", "-q", "-m", "plan")
    monkeypatch.chdir(repo)
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "0")
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setattr(commit_task, "spawn_background", lambda cmd: None)
    sd = repo / ".superlite"
    sd.mkdir(exist_ok=True)
    return repo, sd, str(repo / "docs/plans/p.md")


# ---- test_review_hold_741
# #741: a committed task that shares a file with an uncommitted one gets a held line, then one group hint.
def mk(tmp_path, text=PLAN_review_hold_741):
    proj = tmp_path / "proj"; sd = proj / ".superlite"; sd.mkdir(parents=True)
    plan = proj / "plan.md"; plan.write_text(text, encoding="utf-8")
    return sd, str(plan)

def ledger(sd, *tids):
    (sd / "progress.md").write_text("".join(f"- commit {t} abc1234 x\n" for t in tids), encoding="utf-8")

def test_hint_held_while_sharer_uncommitted(tmp_path):
    sd, plan = mk(tmp_path)
    ledger(sd, "T1")
    assert fio.review_hints(sd, plan) == []
    assert fio.held_hints(sd, plan) == [("T1", ["T2", "T3"], ["src/a.py", "src/b.py"])]

def test_held_names_waiting_and_shared_file_for_pair(tmp_path):
    sd, plan = mk(tmp_path, PLAN_review_hold_741.replace("### T3", "### T9").replace("src/b.py\n\n### T4", "src/q.py\n\n### T4").replace("**Owns:** src/a.py, src/b.py", "**Owns:** src/a.py"))
    ledger(sd, "T1")
    assert fio.held_hints(sd, plan) == [("T1", ["T2"], ["src/a.py"])]

def test_group_hint_after_last_commit(tmp_path):
    text = PLAN_review_hold_741.replace("### T3 third", "### T9 third").replace("src/b.py\n\n### T4", "src/q.py\n\n### T4").replace("**Owns:** src/a.py, src/b.py", "**Owns:** src/a.py")
    sd, plan = mk(tmp_path, text)
    ledger(sd, "T1", "T2")
    assert fio.review_hints(sd, plan) == [("T1 T2", ["T1: seam T1↔T2", "T2: seam T1↔T2", "shared src/a.py"])]
    assert fio.held_hints(sd, plan) == []

def test_unshared_task_hint_unchanged(tmp_path):
    sd, plan = mk(tmp_path)
    ledger(sd, "T4")
    assert fio.review_hints(sd, plan) == [("T4", ["Complexity 6"])]
    assert fio.held_hints(sd, plan) == []

def test_also_touches_counts_as_shared(tmp_path):
    text = PLAN_review_hold_741.replace("**Owns:** src/z.py", "**Owns:** src/z.py\n**Also-touches:** src/a.py")
    sd, plan = mk(tmp_path, text)
    pl = fio.pt.Plan.load(plan)
    assert "T4" in fio.share_group(pl, "T1")
    ledger(sd, "T4")
    assert fio.review_hints(sd, plan) == []
    assert fio.held_hints(sd, plan)[0][0] == "T4"

def test_transitive_group(tmp_path):
    sd, plan = mk(tmp_path)
    pl = fio.pt.Plan.load(plan)
    assert fio.share_group(pl, "T1") == ["T1", "T2", "T3"]
    assert fio.share_group(pl, "T4") == ["T4"]
    ledger(sd, "T1", "T2")
    assert fio.review_hints(sd, plan) == []
    assert [h[0] for h in fio.held_hints(sd, plan)] == ["T1", "T2"]
    assert fio.held_hints(sd, plan)[0][1] == ["T3"]
    ledger(sd, "T1", "T2", "T3")
    hints = fio.review_hints(sd, plan)
    assert [h[0] for h in hints] == ["T1 T2 T3"]
    assert hints[0][1][-1] == "shared src/a.py, src/b.py"

def test_covered_member_left_out_of_label(tmp_path):
    sd, plan = mk(tmp_path)
    ledger(sd, "T1", "T2", "T3")
    (sd / "fleet.json").write_text(json.dumps({"workers": {"W5": {"review": ["T1"]}}}))
    assert fio.review_hints(sd, plan)[0][0] == "T2 T3"

def test_hint_lines_text(tmp_path):
    sd, plan = mk(tmp_path)
    ledger(sd, "T1")
    assert fio.hint_lines(sd, plan, "/sl") == ["review: T1 held until T2, T3 commit (shared src/a.py, src/b.py)"]
    ledger(sd, "T1", "T2", "T3")
    lines = fio.hint_lines(sd, plan, "/sl")
    assert lines == [f"review: T1 T2 T3 ({'; '.join(fio.review_hints(sd, plan)[0][1])}); run /sl fleet spawn --for-review T1 T2 T3 --plan {plan}"]
    assert fio.hint_lines(sd, plan, "/sl", {"T9"}) == []

# ---- selective package reviews (#1964): under selective an open incident is a review reason and the one-task fallback goes; all stays as it was
def _incidents(sd, *rows):
    (sd / "incidents.jsonl").write_text("".join(json.dumps({"line": 0, "epoch": 1.0, **r}) + "\n" for r in rows), encoding="utf-8")

def _selective(sd):
    from superlite.core import run_config
    run_config.write_active(sd, run_config.resolve("pkg-selective"))

def test_open_incident_is_a_review_reason_under_selective_only_until_resolved(tmp_path):
    sd, plan = mk(tmp_path)
    ledger(sd, "T4")
    _incidents(sd, {"file": "src/z.py", "line": 3, "context": "probe failed", "agent": "probe_run"})
    assert fio.review_hints(sd, plan) == [("T4", ["Complexity 6"])]  # all: unchanged
    _selective(sd)
    assert fio.review_hints(sd, plan) == [("T4", ["Complexity 6", "open incident src/z.py:3"])]
    _incidents(sd, {"file": "src/z.py", "line": 3, "context": "probe failed", "agent": "probe_run"},
               {"file": "src/z.py", "line": 3, "context": "fixed: guard added", "resolution": "fixed"})
    assert fio.review_hints(sd, plan) == [("T4", ["Complexity 6"])]

def test_open_incident_naming_the_task_is_a_review_reason(tmp_path):
    text = ("# Plan\n**Goal:** x.\n\n### T1 one · Complexity 2 · Est. context 30k\n**Owns:** src/a.py\n\n"
            "### T10 ten · Complexity 2 · Est. context 30k\n**Owns:** src/b.py\n")
    sd, plan = mk(tmp_path, text)
    _incidents(sd, {"file": "docs/plans/p.md", "context": "BLOCKED T1: no fixture", "agent": "coordinator"})
    inc = fio.open_incidents(sd)
    assert fio.review_reasons(plan, "T1", inc, selective=True) == ["open incident docs/plans/p.md:0"]
    assert fio.review_reasons(plan, "T10", inc, selective=True) == []
    assert fio.review_reasons(plan, "T1", inc) == []  # all: no incident reason

def test_selective_package_reviews_drop_the_only_task_fallback(tmp_path):
    sd, plan = mk(tmp_path, "# Plan\n**Goal:** x.\n\n### T1 only · Complexity 2 · Est. context 30k\n**Owns:** src/a.py\n")
    ledger(sd, "T1")
    assert fio.review_hints(sd, plan) == [("T1", ["only task"])]
    assert "Why: T1: only task" in fio.review_brief(sd, plan, ["T1"], "/sl/sl", "/sl").splitlines()
    _selective(sd)
    assert fio.review_hints(sd, plan) == []
    assert "Why: T1: asked for" in fio.review_brief(sd, plan, ["T1"], "/sl/sl", "/sl").splitlines()
    _incidents(sd, {"file": "src/a.py", "context": "probe failed", "agent": "probe_run"})
    assert fio.review_hints(sd, plan) == [("T1", ["open incident src/a.py:0"])]
    assert "Why: T1: open incident src/a.py:0" in fio.review_brief(sd, plan, ["T1"], "/sl/sl", "/sl").splitlines()

def test_for_dispatch_prints_held_line(world, monkeypatch, capsys):
    from superlite.workflow import dispatch
    sd = world.sd
    (sd / "progress.md").write_text("- commit T1 abc1234 x\n")
    monkeypatch.setattr(dispatch, "run", lambda *a, **k: ([], {}))
    monkeypatch.setattr(dispatch, "render", lambda *a, **k: None)
    plan = world.proj / "p2.md"; plan.write_text(PLAN_review_hold_741)
    fleet.main(["on"]); capsys.readouterr()
    fleet.main(["spawn", "--for-dispatch", "--plan", str(plan)])
    out = capsys.readouterr().out
    assert "review: T1 held until T2, T3 commit (shared src/a.py, src/b.py)" in out
    assert "fleet spawn --for-review T1 " not in out

def test_commit_task_dispatch_prints_held_and_group_lines(run_commit_task_b94, monkeypatch, capsys):
    from superlite.workflow import dispatch; from superlite.workflow import commit_task
    write = write_commit_task_b94
    repo, sd, plan = run_commit_task_b94
    (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {}}), encoding="utf-8")
    monkeypatch.setattr(fio, "review_hints", lambda s, p: [("T1 T7", ["T1: Complexity 6", "shared a.py"]), ("T8", ["x"])])
    monkeypatch.setattr(workflow_hints, "review_hints", lambda s, p: [("T1 T7", ["T1: Complexity 6", "shared a.py"]), ("T8", ["x"])])
    monkeypatch.setattr(fio, "held_hints", lambda s, p: [("T1", ["T2", "T3"], ["a.py", "b.py"]), ("T9", ["T2"], ["c.py"])])
    monkeypatch.setattr(workflow_hints, "held_hints", lambda s, p: [("T1", ["T2", "T3"], ["a.py", "b.py"]), ("T9", ["T2"], ["c.py"])])
    monkeypatch.setattr(dispatch, "run", lambda *a, **k: ())
    monkeypatch.setattr(dispatch, "render", lambda *a, **k: None)
    write(repo, "src/a.py", "X = 1\n")
    assert commit_task.main(["T1", "--plan", plan, "--dispatch"]) == 0
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("review:")]
    sl = commit_task.nt.SCRIPTS / "sl"
    assert lines == [f"review: T1 T7 (T1: Complexity 6; shared a.py); run {sl} fleet spawn --for-review T1 T7 --plan {plan}",
                     "review: T1 held until T2, T3 commit (shared a.py, b.py)"]

def refuse(rw, *args):
    assert fleet.main(["spawn", *args, "--plan", str(rw.plan)]) == 3

def test_for_review_refuses_held_task(rw, capsys):
    rw.plan.write_text(PLAN_review_hold_741)
    (rw.sd / "progress.md").write_text("- commit T1 abc1234 x\n")
    capsys.readouterr()
    refuse(rw, "--for-review", "T1")
    assert "BLOCKED: T1 shares src/a.py with T2, T3, not committed yet; run --for-review T1 T2 T3 after T2, T3 commit" in capsys.readouterr().out
    assert rw.spawns == [] and rw.sends == []
    assert not (rw.sd / "briefs" / "review-T1.md").exists()

def test_for_review_refuses_held_package(rw, capsys):
    rw.plan.write_text(PLAN_review_hold_741)
    (rw.sd / "progress.md").write_text("- commit T1 abc1234 x\n")
    capsys.readouterr()
    refuse(rw, "--package", "core")
    assert "BLOCKED: T1 shares" in capsys.readouterr().out
    assert rw.spawns == [] and not list((rw.sd / "briefs").glob("review-*.md"))

def test_for_review_single_waiting_text_and_ok_when_all_committed(rw, capsys):
    rw.plan.write_text(PLAN_review_hold_741.replace("### T3", "### T9").replace("src/b.py\n\n### T4", "src/q.py\n\n### T4").replace("**Owns:** src/a.py, src/b.py", "**Owns:** src/a.py"))
    (rw.sd / "progress.md").write_text("- commit T1 abc1234 x\n")
    capsys.readouterr()
    refuse(rw, "--for-review", "T1")
    assert "BLOCKED: T1 shares src/a.py with T2, not committed yet; run --for-review T1 T2 after T2 commits" in capsys.readouterr().out
    (rw.sd / "progress.md").write_text("- commit T1 abc1234 x\n- commit T2 abc1235 y\n")
    assert fleet.main(["spawn", "--for-review", "T1", "T2", "--plan", str(rw.plan)]) == 0


# ---- test_hint_hold_1373
# A held task no longer blocks its sharers' review (#1373).
def ledger_hint_hold_1373(sd, *extra):
    (sd / "progress.md").write_text("".join(f"- commit {t} abc1234 x\n" for t in ("T1", "T3")) + "".join(f"{x}\n" for x in extra), encoding="utf-8")

def test_hint_skips_held_sharer(tmp_path):
    sd, plan = mk(tmp_path)
    ledger_hint_hold_1373(sd, "- Hold T2: blocked on a decision")
    assert fio.held_hints(sd, plan) == []
    assert [h[0] for h in fio.review_hints(sd, plan)] == ["T1 T3"]

def test_released_hold_waits_again(tmp_path):
    sd, plan = mk(tmp_path)
    ledger_hint_hold_1373(sd, "- Hold T2: blocked on a decision", "- Release T2")
    assert fio.review_hints(sd, plan) == []
    assert [(h[0], h[1]) for h in fio.held_hints(sd, plan)] == [("T1", ["T2"])]


# ---- test_implementer_opus_agent
ROOT_implementer_opus_agent = Path(__file__).resolve().parents[2]

def split(p):
    text = (ROOT_implementer_opus_agent / p).read_text(encoding="utf-8")
    _, front, body = text.split("---\n", 2)
    return front, body

def test_opus_agent_matches_implementer():
    front, body = split("agents/implementer-opus.md")
    base_front, base_body = split("agents/implementer.md")
    assert body == base_body
    lines = front.splitlines()
    assert "name: implementer-opus" in lines
    assert "model: opus" in lines
    assert "effort: medium" in lines
    disallowed = [l for l in base_front.splitlines() if l.startswith("disallowedTools:")]
    assert disallowed and disallowed[0] in lines


# ---- test_implementer_red_prime_b65
# The prime's TDD lines and the SDD task-message report list name the red-run evidence (#405).
ROOT_implementer_red_prime_b65 = Path(__file__).resolve().parents[2]

RED_implementer_red_prime_b65 = ("- Red run first: run your new tests through the verify command before you write the code they test, and see "
       "them fail for the right reason. A test written together with its code, or one that passes at once, has no red "
       "run yet: break the code on purpose, run it red, then restore the code. Your report's `Red run:` line copies "
       "that run's summary line (for example `tests (fast): 0 passed, 1 failed`), or says `none - no test`.")

TDD = {"PREAMBLE": "- Test first: write the failing test, run it, implement, run it again.",
       "PREAMBLE_SLIM": "- Test first: write the failing test, run it, implement, run it again.",
       "PREAMBLE_MINI": "- Test first, run only the fast focused tests, code to the interfaces below. Never change a signature."}

SKILL = ROOT_implementer_red_prime_b65 / "skills" / "subagent-driven-development" / "SKILL.md"

def test_each_prime_names_the_red_run_after_its_tdd_line():
    for name, tdd in TDD.items():
        lines = getattr(build_prime, name).splitlines()
        assert lines.count(RED_implementer_red_prime_b65) == 1, name
        assert lines[lines.index(RED_implementer_red_prime_b65) - 1] == tdd, name

def test_task_message_report_list_names_the_red_run_line():
    text = SKILL.read_text(encoding="utf-8")
    step3 = next(ln for ln in text.splitlines() if ln.startswith("3. "))
    assert ("status DONE / DONE_WITH_CONCERNS / NEEDS_CONTEXT / BLOCKED, files, test result, "
            "`Red run:` line, open questions\"") in step3


# ---- test_implementer_red_run_b59
# Implementers run each new test red before its code and report that run's summary line (#379).
ROOT_implementer_red_run_b59 = Path(__file__).resolve().parents[2]

IMPLEMENTERS = ["agents/implementer.md", "agents/implementer-haiku.md", "agents/implementer-opus.md"]

RED_implementer_red_run_b59 = ("- Red run first: run the new tests through that fast check before you write the code they test, and see them "
       "fail for the right reason (the behavior is missing, not a typo or an import error). A test written together "
       "with its code, or one that passes at once (a regression guard for behavior that already works), has no red "
       "run yet: break the code on purpose, run the test red, then restore the code. Your report's `Red run:` line "
       "copies that run's summary line.")

REPORT_implementer_red_run_b59 = ("- Red run: the summary line of the run that saw your new tests fail (for example "
          "`tests (fast): 0 passed, 1 failed`), or `none - no test` for a task that adds no test")

def lines_implementer_red_run_b59(rel):
    return (ROOT_implementer_red_run_b59 / rel).read_text(encoding="utf-8").splitlines()

def test_red_rule_follows_the_tdd_rule():
    for rel in IMPLEMENTERS:
        ls = lines_implementer_red_run_b59(rel)
        assert ls.count(RED_implementer_red_run_b59) == 1, rel
        assert ls[ls.index(RED_implementer_red_run_b59) - 1].startswith("- TDD."), rel

def test_report_names_the_red_run():
    for rel in IMPLEMENTERS:
        ls = lines_implementer_red_run_b59(rel)
        assert ls.count(REPORT_implementer_red_run_b59) == 1, rel
        i = ls.index(REPORT_implementer_red_run_b59)
        assert ls[i - 1] == "- Test command and its result line", rel
        assert ls[i + 1] == "- Concerns or open questions", rel

def test_example_is_the_wait_summary_line():
    from superlite.workflow import run_tests
    data = {"passed": 0, "failed": 1, "skipped": 0, "mode": "fast"}
    assert run_tests.summary_line(data) == "tests (fast): 0 passed, 1 failed"


# ---- test_implementer_seam_rule
# #243: the implementer prime asks for the SUPERLITE_REAL switch only on pytest projects.
ROOT_implementer_seam_rule = Path(__file__).resolve().parents[2]

RULE_implementer_seam_rule = ("- For each producer your task consumes, test against a fake. pytest projects only: make it **swappable**, "
        "one fixture returns the fake by default and the real implementation when `SUPERLITE_REAL=1`; "
        "the seam check reruns those Python tests against real code. Other test runners never see `SUPERLITE_REAL`: "
        "add no such switch; keep the fake in a test-support file, or test against the real implementation.")

@pytest.mark.parametrize("name", ["implementer.md", "implementer-haiku.md", "implementer-opus.md"])
def test_real_switch_rule_is_pytest_only(name):
    text = (ROOT_implementer_seam_rule / "agents" / name).read_text(encoding="utf-8")
    assert RULE_implementer_seam_rule in text.splitlines()
    assert text.count("SUPERLITE_REAL") == 2
    assert "swappable fake" not in text and "reruns the same tests" not in text


# ---- test_implementer_wait_cue_b36
# #286: the implementer agents name the next: cue and the cost of ending the turn before the wait reports.
RULE_implementer_wait_cue_b36 = ("then run the `wait:` line it prints (`<abs sl> run_tests --wait <path>`) in the foreground, "
        "never as a background command, and end your turn only after it reports; read only its summary.")

AGENT_CUE = ("The run prints a `next:` cue and, as its last line, that `wait:` line; a turn ended before "
             "the wait reports reaches the coordinator as your report, with no test result.")

@pytest.mark.parametrize("name", ["implementer.md", "implementer-haiku.md", "implementer-opus.md"])
def test_agents_name_the_cue(name):
    lines = (AGENTS / name).read_text(encoding="utf-8").splitlines()
    assert any(RULE_implementer_wait_cue_b36 + " " + AGENT_CUE in ln and ln.startswith("- TDD.") for ln in lines)

@pytest.mark.parametrize("name", ["implementer.md", "implementer-haiku.md", "implementer-opus.md"])
def test_agent_rule_kept(name):
    text = (AGENTS / name).read_text(encoding="utf-8")
    assert text.count(RULE_implementer_wait_cue_b36) == 1 and text.count(AGENT_CUE) == 1


# ---- test_packet_batch
# Review packet: hunks of every changed file (#62), stale test failures judged over the whole run (#55).
SCRIPTS_packet_batch = HERE.parent.parent / "skills" / "subagent-driven-development" / "scripts"

SCRIPT = "pt_review"

_spec_packet_batch = importlib.util.spec_from_file_location("pt_review_batch", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_packet_batch = importlib.util.module_from_spec(_spec_packet_batch)

sys.modules["pt_review_batch"] = pt_packet_batch

_spec_packet_batch.loader.exec_module(pt_packet_batch)

PLAN_packet_batch = "# p\n\n### T1 thing · Complexity 1\n**Owns:** src/a.py\n\n## Review Focus\n- none\n"

def git_packet_batch(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t", *args],
                          capture_output=True, text=True, check=True).stdout

@pytest.fixture()
def proj_packet_batch(tmp_path: Path) -> Path:
    (tmp_path / ".superlite").mkdir()
    (tmp_path / "plan.md").write_text(PLAN_packet_batch, encoding="utf-8")
    git_packet_batch(tmp_path, "init", "-q")
    return tmp_path

def commit_base(proj: Path, files: dict[str, int]) -> None:
    for name, n in files.items():
        f = proj / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("".join(f"old {i}\n" for i in range(n)), encoding="utf-8")
    git_packet_batch(proj, "add", "-A")
    git_packet_batch(proj, "commit", "-qm", "base")

def change(proj: Path, name: str, n: int) -> None:
    f = proj / name
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("".join(f"new {i}\n" for i in range(n)), encoding="utf-8")

def packet_packet_batch(proj: Path, *extra: str) -> str:
    r = subprocess.run([sys.executable, str(ENTRY), SCRIPT, "packet", "--plan", str(proj / "plan.md"),
                        "--root", str(proj), "--out", str(proj / "packet.md"), *extra],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return (proj / "packet.md").read_text(encoding="utf-8")

def sec8(text: str) -> str:
    return text.split("## 8.", 1)[1]

def test_changed_file_without_item_gets_hunks(proj_packet_batch):
    commit_base(proj_packet_batch, {"hooks/guard": 3})
    change(proj_packet_batch, "hooks/guard", 3)
    s = sec8(packet_packet_batch(proj_packet_batch))
    assert "### hooks/guard" in s and "+new 0" in s

def test_order_hot_hooks_code_rest(proj_packet_batch):
    commit_base(proj_packet_batch, {"src/a.py": 2, "hooks/guard": 2, "src/b.py": 2, "tests/test_b.py": 2, "README.md": 2})
    for n in ("src/a.py", "hooks/guard", "src/b.py", "tests/test_b.py", "README.md"):
        change(proj_packet_batch, n, 2)
    (proj_packet_batch / ".superlite" / "incidents.jsonl").write_text(json.dumps(
        {"kind": "exception", "file": "src/a.py", "line": 1, "context": "boom", "resolution": "", "agent": "T1"}) + "\n",
        encoding="utf-8")
    s = sec8(packet_packet_batch(proj_packet_batch))
    order = ("src/a.py", "hooks/guard", "src/b.py", "tests/test_b.py", "README.md")
    heads = [h[4:] for h in s.splitlines() if h.startswith("### ")]
    assert heads == list(order)

def test_hook_uncapped_at_default_budget(proj_packet_batch):
    commit_base(proj_packet_batch, {"hooks/h500": 1})
    change(proj_packet_batch, "hooks/h500", 500)
    s = sec8(packet_packet_batch(proj_packet_batch))
    assert "+new 499" in s and "(truncated:" not in s

def test_hook_cut_by_size_cap(proj_packet_batch):
    commit_base(proj_packet_batch, {"hooks/h500": 1})
    change(proj_packet_batch, "hooks/h500", 500)
    s = sec8(packet_packet_batch(proj_packet_batch, "--max-tokens", "2000"))
    assert "size cap" in s and "of 506" in s and "+new 499" not in s

def fill_total(proj: Path) -> None:
    commit_base(proj, {f"src/f{i}.py": 1 for i in range(8)})
    for i in range(8):
        change(proj, f"src/f{i}.py", 300)

def test_left_out_named(proj_packet_batch):
    fill_total(proj_packet_batch)
    s = sec8(packet_packet_batch(proj_packet_batch, "--max-tokens", "2000")).splitlines()
    first = next(line for line in s[1:] if line.strip())
    assert first.startswith("Left out: ") and "src/f7.py" in first and "src/f0.py" not in first

def change_wide(proj: Path, name: str, n: int, width: int = 60) -> None:
    f = proj / name
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("".join(f"new {i} ".ljust(width, "x") + "\n" for i in range(n)), encoding="utf-8")

def headed(s: str) -> list[str]:
    return [h[4:] for h in s.splitlines() if h.startswith("### ")]

def test_default_budget_scales_with_changed_code(proj_packet_batch):
    """#80: by default every changed code file gets its capped hunks; the packet grows past 20k tokens to fit them."""
    names = [f"src/f{i}.py" for i in range(8)]
    commit_base(proj_packet_batch, {n: 1 for n in names})
    for n in names:
        change_wide(proj_packet_batch, n, 300)
    text = packet_packet_batch(proj_packet_batch)
    s = sec8(text)
    assert headed(s) == names
    assert "Left out:" not in text
    assert s.count("(truncated: 120 of") == 8
    assert int(20000 * 1.9) < len(text) <= int(60000 * 1.9)

def test_default_budget_ceiling_60k(proj_packet_batch):
    """#80: the scaled default stops at 60k tokens; files past the ceiling are named in Left out."""
    names = [f"src/f{i:02}.py" for i in range(40)]
    commit_base(proj_packet_batch, {n: 1 for n in names})
    for n in names:
        change_wide(proj_packet_batch, n, 300, width=80)
    text = packet_packet_batch(proj_packet_batch)
    assert len(text) <= int(60000 * 1.9)
    assert "Left out: " in text and "src/f39.py" in text.split("Left out: ", 1)[1]
    assert "(truncated: 40 of" in sec8(text)  # past the ceiling every shown file gets the floor first

def test_floor_before_fill(proj_packet_batch):
    """#80: one large hook no longer crowds out the core files; each changed code file gets hunks first."""
    code = [f"src/f{i}.py" for i in range(6)]
    commit_base(proj_packet_batch, {"hooks/guard": 1, **{n: 1 for n in code}})
    change_wide(proj_packet_batch, "hooks/guard", 500, width=20)
    for n in code:
        change_wide(proj_packet_batch, n, 300, width=20)
    s = sec8(packet_packet_batch(proj_packet_batch, "--max-tokens", "20000"))
    assert headed(s) == ["hooks/guard", *code]
    assert "Left out:" not in s

def test_explicit_max_tokens_still_caps(proj_packet_batch):
    names = [f"src/f{i}.py" for i in range(8)]
    commit_base(proj_packet_batch, {n: 1 for n in names})
    for n in names:
        change_wide(proj_packet_batch, n, 300)
    assert len(packet_packet_batch(proj_packet_batch, "--max-tokens", "3000")) <= int(3000 * 1.9)

def test_hot_test_file_gets_the_floor(proj_packet_batch):
    """#80 review: a hot-spot test file (an incident points at it) gets its floor before the code files."""
    code = [f"src/f{i}.py" for i in range(10)]
    commit_base(proj_packet_batch, {"tests/test_hot.py": 1, **{n: 1 for n in code}})
    change_wide(proj_packet_batch, "tests/test_hot.py", 300)
    for n in code:
        change_wide(proj_packet_batch, n, 300)
    (proj_packet_batch / ".superlite" / "incidents.jsonl").write_text(json.dumps(
        {"kind": "exception", "file": "tests/test_hot.py", "line": 1, "context": "boom", "resolution": "", "agent": "T1"})
        + "\n", encoding="utf-8")
    s = sec8(packet_packet_batch(proj_packet_batch, "--max-tokens", "6000"))
    assert headed(s)[0] == "tests/test_hot.py"

def test_excerpts_fit_their_budget(proj_packet_batch):
    """#80 review: long paths, truncation notes and the Left out line are charged; every fence is closed."""
    names = [f"skills/subagent-driven-development/scripts/module_number_{i:02}.py" for i in range(40)]
    commit_base(proj_packet_batch, {n: 1 for n in names})
    for n in names:
        change_wide(proj_packet_batch, n, 300)
    for budget in (3000, 5000, 20000):
        out = pt_packet_batch.source_excerpts(proj_packet_batch, None, [], budget=budget)
        assert len(out) <= budget, budget
        assert out.startswith("Left out: ")
        assert out.count("```diff") == sum(1 for ln in out.splitlines() if ln == "```"), budget

def test_max_tokens_must_be_positive(proj_packet_batch):
    for bad in ("0", "-5"):
        r = subprocess.run([sys.executable, str(ENTRY), SCRIPT, "packet", "--plan", str(proj_packet_batch / "plan.md"),
                            "--root", str(proj_packet_batch), "--out", str(proj_packet_batch / "packet.md"), "--max-tokens", bad],
                           capture_output=True, text=True, timeout=60)
        assert r.returncode == 2, bad

def test_items_keep_their_share_when_excerpts_grow(proj_packet_batch):
    """#80 review: a large diff grows the packet for its excerpts, not at the expense of the items."""
    log = "\n".join(json.dumps({"kind": "perf", "file": "src/a.py", "line": n + 1, "context": f"issue {n} " + "x" * 120,
                                "resolution": "", "agent": "T1"}) for n in range(200)) + "\n"
    names = [f"src/f{i}.py" for i in range(8)]
    commit_base(proj_packet_batch, {"src/a.py": 1, **{n: 1 for n in names}})
    (proj_packet_batch / ".superlite" / "incidents.jsonl").write_text(log, encoding="utf-8")
    for n in names:
        change_wide(proj_packet_batch, n, 300)
    fixed = packet_packet_batch(proj_packet_batch, "--max-tokens", "20000")  # the old default: excerpts get a third
    grown = packet_packet_batch(proj_packet_batch)
    count = lambda t: sum(1 for ln in t.splitlines() if ln.startswith("### [")) # noqa: E731
    assert count(grown) == count(fixed) > 0
    assert len(grown) > len(fixed)

def test_left_out_survives_size_cap(proj_packet_batch):
    fill_total(proj_packet_batch)
    text = packet_packet_batch(proj_packet_batch, "--max-tokens", "500")
    assert "Left out: " in text and "src/f7.py" in text

def test_nothing_left_out_no_line(proj_packet_batch):
    commit_base(proj_packet_batch, {"src/a.py": 2})
    change(proj_packet_batch, "src/a.py", 2)
    assert "Left out:" not in packet_packet_batch(proj_packet_batch)

def test_checkpoint_diff_used(proj_packet_batch):
    commit_base(proj_packet_batch, {"src/a.py": 2, "src/b.py": 2})
    change(proj_packet_batch, "src/a.py", 2)
    git_packet_batch(proj_packet_batch, "add", "-A")
    git_packet_batch(proj_packet_batch, "commit", "-qm", "ckpt")
    sha = git_packet_batch(proj_packet_batch, "rev-parse", "HEAD").strip()
    change(proj_packet_batch, "src/b.py", 2)  # after the checkpoint: not part of the diff
    first = git_packet_batch(proj_packet_batch, "rev-list", "--max-parents=0", "HEAD").split()[0]
    (proj_packet_batch / pt_packet_batch.autocommit.STATE).write_text(json.dumps({"entries": [{"sha": sha}]}), encoding="utf-8")
    s = sec8(packet_packet_batch(proj_packet_batch, "--base", first))
    assert "### src/a.py" in s and "src/b.py" not in s and "Left out:" not in s

# ---- stale over the whole run
def inc(file="tests/a.py", ctx="tests/a.py::test_x failed"):
    return {"kind": "test-failure", "file": file, "line": 1, "context": ctx, "resolution": "open", "agent": "T1"}

def summ(path: Path, files: dict, failures=(), mtime: float | None = None):
    path.write_text(json.dumps({"passed": 1, "failed": len(failures), "skipped": 0, "mode": "full",
                                "failures": list(failures), "skipped_tests": [], "files": files}), encoding="utf-8")
    if mtime:
        os.utime(path, (mtime, mtime))

def log_packet_batch(proj: Path, entries):
    for e in entries:
        f = e.get("file", "")
        if f and f != "-" and not (proj / f).exists():
            (proj / f).parent.mkdir(parents=True, exist_ok=True)
            (proj / f).write_text("# placeholder\n", encoding="utf-8")
    (proj / ".superlite" / "incidents.jsonl").write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")

def open_count(text: str) -> str:
    return text.split("\n")[3]

def test_focused_summary_keeps_stale(proj_packet_batch):
    sl = proj_packet_batch / ".superlite"
    log_packet_batch(proj_packet_batch, [inc()])
    summ(sl / "test-summary-1.json", {"tests/a.py": [3, 0]}, mtime=1000)
    summ(sl / "test-summary.json", {"tests/b.py": [1, 0]}, mtime=2000)
    t = packet_packet_batch(proj_packet_batch)
    assert "dropped 1 stale" in t and "Nothing is open" in t

def test_newest_covering_summary_decides(proj_packet_batch):
    sl = proj_packet_batch / ".superlite"
    log_packet_batch(proj_packet_batch, [inc()])
    summ(sl / "test-summary-1.json", {"tests/a.py": [3, 0]}, mtime=1000)
    summ(sl / "test-summary.json", {"tests/a.py": [3, 1]}, failures=["tests/a.py::test_x"], mtime=2000)
    t = packet_packet_batch(proj_packet_batch)
    assert "dropped" not in t and "Nothing is open" not in t

def test_no_covering_summary_stays_open(proj_packet_batch):
    sl = proj_packet_batch / ".superlite"
    log_packet_batch(proj_packet_batch, [inc()])
    summ(sl / "test-summary.json", {"tests/b.py": [1, 0]})
    assert "dropped" not in packet_packet_batch(proj_packet_batch)

@pytest.mark.parametrize("newest_red", [False, True])
def test_finish_matches_packet(proj_packet_batch, newest_red):
    from superlite.workflow import finish
    sl = proj_packet_batch / ".superlite"
    log_packet_batch(proj_packet_batch, [inc()])
    summ(sl / "test-summary-1.json", {"tests/a.py": [3, 0]}, mtime=1000)
    if newest_red:
        summ(sl / "test-summary.json", {"tests/a.py": [3, 1]}, failures=["tests/a.py::test_x"], mtime=2000)
    else:
        summ(sl / "test-summary.json", {"tests/b.py": [1, 0]}, mtime=2000)
    opened = finish.open_incidents(sl / "incidents.jsonl", finish.load_run_summaries(sl))
    assert bool(opened) == newest_red
    assert ("dropped" not in packet_packet_batch(proj_packet_batch)) == newest_red

def test_report_counts_open_over_whole_run(tmp_path):
    from superlite.reporting import report
    from helpers.workflow import setup_run
    from helpers.workflow import mech_plan
    plan = mech_plan(tmp_path, 2)
    setup_run(tmp_path)
    sl = tmp_path / ".superlite"
    (sl / "incidents.jsonl").write_text(json.dumps(inc()) + "\n", encoding="utf-8")
    summ(sl / "test-summary-1.json", {"tests/a.py": [3, 0]}, mtime=1000)
    summ(sl / "test-summary.json", {"tests/b.py": [1, 0]}, mtime=2000)
    assert report.collect(plan, sl)["quality"]["open_incidents"] == 0

def _tool(res, ctx):
    return {"kind": "exception", "file": "hooks/x.sh", "line": 0, "context": ctx, "resolution": res, "agent": "commit_task"}

def test_resolved_tool_refusal_not_open(proj_packet_batch):
    log_packet_batch(proj_packet_batch, [_tool("open", "T1 out-of-scope block"), _tool("fixed", "committed with T3; earlier block resolved")])
    t = packet_packet_batch(proj_packet_batch)
    assert "FAST PATH" in t and "hooks/x.sh:0" not in t

def test_resolved_repeat_from_reviewer_still_listed(proj_packet_batch):
    es = [dict(_tool("open", "a"), agent="package-reviewer"), dict(_tool("fixed", "b"), agent="package-reviewer")]
    log_packet_batch(proj_packet_batch, es)
    assert "hooks/x.sh:0" in packet_packet_batch(proj_packet_batch)


# ---- test_packet_claimed_fix
# Tests for pt_review packet: claimed fixes whose file is unchanged since base.
_spec_packet_claimed_fix = importlib.util.spec_from_file_location("pt_review_claimed", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_packet_claimed_fix = importlib.util.module_from_spec(_spec_packet_claimed_fix)

sys.modules["pt_review_claimed"] = pt_packet_claimed_fix

_spec_packet_claimed_fix.loader.exec_module(pt_packet_claimed_fix)

PLAN_packet_claimed_fix = "# p\n\n### T1 thing · Complexity 1\n**Owns:** a.py\n\n## Review Focus\n- none\n"

def git_packet_claimed_fix(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()

@pytest.fixture()
def repo_packet_claimed_fix(tmp_path: Path) -> Path:
    git_packet_claimed_fix(tmp_path, "init", "-q")
    git_packet_claimed_fix(tmp_path, "config", "user.name", "T")
    git_packet_claimed_fix(tmp_path, "config", "user.email", "t@example.com")
    git_packet_claimed_fix(tmp_path, "config", "commit.gpgsign", "false")
    (tmp_path / ".gitignore").write_text(".superlite/\npacket.md\nplan.md\n", encoding="utf-8")
    (tmp_path / ".superlite").mkdir()
    (tmp_path / "plan.md").write_text(PLAN_packet_claimed_fix, encoding="utf-8")
    (tmp_path / "a.py").write_text("x = 1\ny = 2\nz = 3\n", encoding="utf-8")
    git_packet_claimed_fix(tmp_path, "add", "-A")
    git_packet_claimed_fix(tmp_path, "commit", "-qm", "base")
    return tmp_path

def entry(res: str = "fixed", line: int = 3, file: str = "a.py") -> dict:
    return {"kind": "exception", "file": file, "line": line, "context": "x", "resolution": res,
            "agent": "package-reviewer"}

def packet_packet_claimed_fix(repo: Path, entries: list[dict], base: str | None = None) -> str:
    (repo / ".superlite" / "incidents.jsonl").write_text(
        "\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")
    base = base or git_packet_claimed_fix(repo, "rev-parse", "HEAD")
    r = subprocess.run([sys.executable, str(ENTRY), "pt_review", "packet", "--plan", str(repo / "plan.md"),
                        "--root", str(repo), "--out", str(repo / "packet.md"), "--base", base],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return (repo / "packet.md").read_text(encoding="utf-8")

def test_claimed_fix_unchanged_file_listed(repo_packet_claimed_fix):
    s = packet_packet_claimed_fix(repo_packet_claimed_fix, [entry()])
    assert "claimed fixed by package-reviewer" in s and "REVIEW REQUIRED" in s

def test_claimed_fix_changed_file_not_listed(repo_packet_claimed_fix):
    base = git_packet_claimed_fix(repo_packet_claimed_fix, "rev-parse", "HEAD")
    (repo_packet_claimed_fix / "a.py").write_text("x = 1\ny = 2\nz = 4\n", encoding="utf-8")
    s = packet_packet_claimed_fix(repo_packet_claimed_fix, [entry()], base)
    assert "claimed fixed by" not in s and "FAST PATH" in s

def test_claimed_fix_newest_entry_wins(repo_packet_claimed_fix):
    s = packet_packet_claimed_fix(repo_packet_claimed_fix, [entry("fixed"), entry("")])
    assert "claimed fixed by" not in s

def test_claimed_fix_deleted_file_counts_changed(repo_packet_claimed_fix):
    base = git_packet_claimed_fix(repo_packet_claimed_fix, "rev-parse", "HEAD")
    (repo_packet_claimed_fix / "a.py").unlink()
    assert "a.py" in pt_packet_claimed_fix.changed_since(repo_packet_claimed_fix, base)
    assert "claimed fixed by" not in packet_packet_claimed_fix(repo_packet_claimed_fix, [entry()], base)

def test_changed_since_includes_untracked(repo_packet_claimed_fix):
    base = git_packet_claimed_fix(repo_packet_claimed_fix, "rev-parse", "HEAD")
    (repo_packet_claimed_fix / "a.py").write_text("changed\n", encoding="utf-8")
    (repo_packet_claimed_fix / "new.py").write_text("n\n", encoding="utf-8")
    assert pt_packet_claimed_fix.changed_since(repo_packet_claimed_fix, base) == {"a.py", "new.py"}

def test_bad_base_renders_and_skips_claimed(repo_packet_claimed_fix):
    assert pt_packet_claimed_fix.changed_since(repo_packet_claimed_fix, "0" * 40) is None
    s = packet_packet_claimed_fix(repo_packet_claimed_fix, [entry()], "0" * 40)
    assert "claimed fixed by" not in s and "# Review packet" in s

def test_claimed_fix_items_direct():
    es = [entry()]
    (it,) = pt_packet_claimed_fix.claimed_fix_items(es, {"b.py"})
    assert it.section == "claimed"
    assert it.title == "a.py:3  claimed fixed by package-reviewer, file unchanged since base"
    assert pt_packet_claimed_fix.claimed_fix_items(es, {"a.py"}) == []

def test_claimed_fix_absolute_and_dotslash_paths(repo_packet_claimed_fix):
    base = git_packet_claimed_fix(repo_packet_claimed_fix, "rev-parse", "HEAD")
    (repo_packet_claimed_fix / "a.py").write_text("changed\n", encoding="utf-8")
    ch = pt_packet_claimed_fix.changed_since(repo_packet_claimed_fix, base)
    assert pt_packet_claimed_fix.claimed_fix_items([entry(file=str(repo_packet_claimed_fix / "a.py"))], ch, repo_packet_claimed_fix) == []
    assert pt_packet_claimed_fix.claimed_fix_items([entry(file="./a.py")], ch, repo_packet_claimed_fix) == []
    assert pt_packet_claimed_fix.claimed_fix_items([entry(file="a\\b.py")], ch, repo_packet_claimed_fix)[0].file == "a/b.py"

def test_changed_since_rename_lists_both_paths(repo_packet_claimed_fix):
    base = git_packet_claimed_fix(repo_packet_claimed_fix, "rev-parse", "HEAD")
    git_packet_claimed_fix(repo_packet_claimed_fix, "mv", "a.py", "b.py")
    assert pt_packet_claimed_fix.changed_since(repo_packet_claimed_fix, base) == {"a.py", "b.py"}

def test_changed_since_relative_to_subdir_root(repo_packet_claimed_fix):
    (repo_packet_claimed_fix / "sub").mkdir()
    (repo_packet_claimed_fix / "sub" / "c.py").write_text("c\n", encoding="utf-8")
    git_packet_claimed_fix(repo_packet_claimed_fix, "add", "-A")
    git_packet_claimed_fix(repo_packet_claimed_fix, "commit", "-qm", "sub")
    base = git_packet_claimed_fix(repo_packet_claimed_fix, "rev-parse", "HEAD")
    (repo_packet_claimed_fix / "sub" / "c.py").write_text("d\n", encoding="utf-8")
    (repo_packet_claimed_fix / "a.py").write_text("zz\n", encoding="utf-8")
    assert pt_packet_claimed_fix.changed_since(repo_packet_claimed_fix / "sub", base) == {"c.py"}

def test_claimed_rank_never_raises_against_probe_rank():
    it = pt_packet_claimed_fix.claimed_fix_items([entry(file="x", line=5)], set())[0]
    assert sorted([it.rank, (3, "x", "f", 1)])

def _fail_diff(monkeypatch):
    real = subprocess.run

    def fake(cmd, *a, **k):
        if "diff" in cmd:
            raise subprocess.TimeoutExpired(cmd, 1)
        return real(cmd, *a, **k)
    monkeypatch.setattr(pt_packet_claimed_fix.subprocess, "run", fake)

def test_changed_since_none_on_diff_failure(repo_packet_claimed_fix, monkeypatch):
    base = git_packet_claimed_fix(repo_packet_claimed_fix, "rev-parse", "HEAD")
    _fail_diff(monkeypatch)
    assert pt_packet_claimed_fix.changed_since(repo_packet_claimed_fix, base) is None

def _run_packet(repo, monkeypatch, fake):
    (repo / ".superlite" / "incidents.jsonl").write_text(json.dumps(entry()) + "\n", encoding="utf-8")
    monkeypatch.setattr(pt_packet_claimed_fix.subprocess, "run", fake)
    pt_packet_claimed_fix.main(["packet", "--plan", str(repo / "plan.md"), "--root", str(repo),
             "--out", str(repo / "packet.md"), "--base", "HEAD"])
    return (repo / "packet.md").read_text(encoding="utf-8")

def test_packet_skips_claimed_when_diff_fails(repo_packet_claimed_fix, monkeypatch):
    real = subprocess.run

    def fake(cmd, *a, **k):
        if "diff" in cmd:
            return subprocess.CompletedProcess(cmd, 1, "", "boom")
        return real(cmd, *a, **k)
    assert "claimed fixed by" not in _run_packet(repo_packet_claimed_fix, monkeypatch, fake)

def test_packet_survives_rev_parse_failure(repo_packet_claimed_fix, monkeypatch):
    real = subprocess.run

    def fake(cmd, *a, **k):
        if "rev-parse" in cmd:
            raise FileNotFoundError("git")
        return real(cmd, *a, **k)
    s = _run_packet(repo_packet_claimed_fix, monkeypatch, fake)
    assert "claimed fixed by" not in s and "# Review packet" in s

def test_rel_strips_symlinked_root(repo_packet_claimed_fix, tmp_path_factory):
    link = tmp_path_factory.mktemp("lnk") / "link"
    link.symlink_to(repo_packet_claimed_fix, target_is_directory=True)
    assert pt_packet_claimed_fix._rel(str(link / "a.py"), link) == "a.py"
    assert pt_packet_claimed_fix.claimed_fix_items([entry(file=str(link / "a.py"))], {"a.py"}, link) == []


# ---- test_packet_cut_code_819
# #819: a packet whose section 8 cut a changed code file's diff is never the fast path and names the files to read.
PLAN_packet_cut_code_819 = ("# p\n\n### T1 thing · Complexity 1\n**Owns:** src/big.py, docs/big.md, tests/test_big.py\n\n"
        "## Review Focus\n- none\n")

CUT = "Nothing is open, but section 8 cut the diff of changed code files: read each file the `Read in full` line above names, then review it; the fast path does not apply."

@pytest.fixture()
def proj_packet_cut_code_819(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.name", "T")
    git(tmp_path, "config", "user.email", "t@example.com")
    git(tmp_path, "config", "commit.gpgsign", "false")
    (tmp_path / ".gitignore").write_text("packet.md\n.superlite/\n", encoding="utf-8")
    (tmp_path / ".superlite").mkdir()
    (tmp_path / "plan.md").write_text(PLAN_packet_cut_code_819, encoding="utf-8")
    for f in ("src/big.py", "docs/big.md", "tests/test_big.py"):
        (tmp_path / f).parent.mkdir(exist_ok=True)
        (tmp_path / f).write_text("# base\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "base")
    return tmp_path

def change_packet_cut_code_819(proj: Path, files: list[str], n: int) -> None:
    for f in files:
        (proj / f).write_text("".join(f"line_{i} = {i}\n" for i in range(n)), encoding="utf-8")

def packet_packet_cut_code_819(proj: Path, *extra: str) -> tuple[subprocess.CompletedProcess, str]:
    base = git(proj, "rev-parse", "HEAD")
    r = subprocess.run([sys.executable, str(ENTRY), SCRIPT_packet_cut_code_819, "packet", "--plan", str(proj / "plan.md"), "--root", str(proj),
                        "--out", str(proj / "packet.md"), "--base", base, "--wait-timeout", "1", *extra],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return r, (proj / "packet.md").read_text(encoding="utf-8")

def test_cut_code_files_filters():
    text = ("Left out: a.py, docs/x.md\n(truncated: 5 of 90 diff lines shown, size cap; read b/c.py in full)\n"
            "(truncated: 5 of 9 diff lines shown, size cap; read tests/test_d.py in full)")
    assert pt_review.cut_code_files(text) == ["a.py", "b/c.py"]
    assert pt_review.cut_code_files("- none (no changed hunks in the hot-spot files)") == []

def test_fast_packet_with_cut_code_is_review_required(proj_packet_cut_code_819):
    change_packet_cut_code_819(proj_packet_cut_code_819, ["src/big.py"], 400)
    r, t = packet_packet_cut_code_819(proj_packet_cut_code_819, "--max-tokens", "1500")
    assert t.splitlines()[0] == "# Review packet: REVIEW REQUIRED (code diffs cut)"
    assert CUT in t.splitlines()
    ls = t.splitlines()
    assert next(k for k, x in enumerate(ls) if x.startswith("Read in full before your verdict")) < ls.index(CUT)
    assert "Reply with a short APPROVED" not in t
    assert r.stdout.splitlines()[0].endswith("- 0 open item(s), 1 cut code diff(s)")

def test_must_read_line_names_cut_code(proj_packet_cut_code_819):
    change_packet_cut_code_819(proj_packet_cut_code_819, ["src/big.py"], 400)
    _, t = packet_packet_cut_code_819(proj_packet_cut_code_819, "--max-tokens", "1500")
    lines = t.splitlines()
    assert "Read in full before your verdict (section 8 cut their diff; read each to its end, with offsets when one Read stops early): src/big.py" in lines
    (proj_packet_cut_code_819 / ".superlite" / "test-summary.json").write_text(json.dumps(
        {"passed": 2, "failed": 1, "skipped": 0, "seconds": 1.0, "mode": "full",
         "failures": ["tests/test_big.py::test_x: bad"], "skipped_tests": [], "files": {"tests/test_big.py": [2, 1]}}),
        encoding="utf-8")
    _, t = packet_packet_cut_code_819(proj_packet_cut_code_819, "--max-tokens", "1500")
    lines = t.splitlines()
    assert lines[0] == "# Review packet: REVIEW REQUIRED"
    assert any(x.startswith("Read in full before your verdict") for x in lines)

def test_uncut_packet_stays_fast(proj_packet_cut_code_819):
    change_packet_cut_code_819(proj_packet_cut_code_819, ["src/big.py"], 5)
    r, t = packet_packet_cut_code_819(proj_packet_cut_code_819)
    assert t.splitlines()[0] == "# Review packet: FAST PATH"
    assert "Read in full before your verdict" not in t
    assert r.stdout.splitlines()[0].endswith("- FAST PATH")

def test_cut_test_or_md_only_stays_fast(proj_packet_cut_code_819):
    change_packet_cut_code_819(proj_packet_cut_code_819, ["docs/big.md", "tests/test_big.py"], 400)
    _, t = packet_packet_cut_code_819(proj_packet_cut_code_819, "--max-tokens", "1500")
    assert t.splitlines()[0] == "# Review packet: FAST PATH"

def test_cut_line_reads_to_the_end(proj_packet_cut_code_819):
    change_packet_cut_code_819(proj_packet_cut_code_819, ["src/big.py"], 400)
    _, t = packet_packet_cut_code_819(proj_packet_cut_code_819, "--max-tokens", "1500")
    assert ("Read in full before your verdict (section 8 cut their diff; read each to its end, "
            "with offsets when one Read stops early): src/big.py") in t.splitlines()


# ---- test_packet_inline
# Tests for pt_review packet --inline (#130): a review packet for an inline build, from a spec instead of a plan.
def section_packet_inline(text: str, title: str) -> str:
    start = text.index(title)
    nxt = text.find("\n## ", start + len(title))
    return text[start: nxt if nxt != -1 else len(text)]

def test_inline_never_takes_the_fast_path(repo_packet_inline):
    s = inline(repo_packet_inline)
    assert s.startswith("# Review packet: REVIEW REQUIRED (inline build)")
    assert "FAST PATH" not in s and "Reply with a short APPROVED" not in s

def test_inline_spec_section_holds_the_spec_without_its_focus(repo_packet_inline):
    spec = section_packet_inline(inline(repo_packet_inline), "## 0. Spec")
    assert "Ruling: keep the module flat." in spec
    assert "FOCUS-LINE" not in spec

def test_inline_review_focus_comes_from_the_spec(repo_packet_inline):
    assert "FOCUS-LINE check the doubling" in section_packet_inline(inline(repo_packet_inline), "## 7. Review Focus")

def test_inline_skips_probe_coverage_items(repo_packet_inline):
    s = inline(repo_packet_inline)
    assert "no `verified` entry for category" not in s

def test_inline_marks_the_contract_check_not_run(repo_packet_inline):
    assert "## 3. Contract check: not run (inline build)" in inline(repo_packet_inline)

def test_inline_lists_untracked_files_in_the_stat(repo_packet_inline):
    (repo_packet_inline / "a" / "new.py").write_text("x = 1\ny = 2\n", encoding="utf-8")
    stat = section_packet_inline(inline(repo_packet_inline), "## 6. Diff stat")
    assert re.search(r"^ a/new\.py +\| \+2 -0$", stat, re.M)
    assert "2 files changed" in stat

def test_inline_shows_untracked_files_as_added_hunks(repo_packet_inline):
    (repo_packet_inline / "a" / "new.py").write_text("x = 1\nNEW-LINE = 2\n", encoding="utf-8")
    ex = section_packet_inline(inline(repo_packet_inline), "## 8. Source excerpts")
    assert "### a/new.py" in ex and "+NEW-LINE = 2" in ex

def test_inline_leaves_out_untracked_superlite_files(repo_packet_inline):
    (repo_packet_inline / ".superlite").mkdir()
    (repo_packet_inline / ".superlite" / "notes.md").write_text("scratch\n", encoding="utf-8")
    assert ".superlite/notes.md" not in inline(repo_packet_inline)

def test_regular_packet_still_leaves_out_untracked_files(repo_packet_inline):
    (repo_packet_inline / "plan.md").write_text("# p\n\n## Review Focus\n- none\n", encoding="utf-8")
    (repo_packet_inline / "a" / "new.py").write_text("x = 1\n", encoding="utf-8")
    r = run(repo_packet_inline, "--plan", str(repo_packet_inline / "plan.md"), "--base", git(repo_packet_inline, "rev-parse", "HEAD"))
    assert r.returncode == 0, r.stderr
    assert "a/new.py" not in (repo_packet_inline / "packet.md").read_text(encoding="utf-8")

def test_previous_rounds_get_their_own_section(repo_packet_inline):
    (repo_packet_inline / "prev.md").write_text("Round 1: a/core.py:2 - off by one - fixed in abc123\n", encoding="utf-8")
    prev = section_packet_inline(inline(repo_packet_inline, "--previous", str(repo_packet_inline / "prev.md")), "## 0b. Earlier review rounds")
    assert "Round 1: a/core.py:2 - off by one - fixed in abc123" in prev

def test_previous_rounds_are_capped(repo_packet_inline):
    (repo_packet_inline / "prev.md").write_text("finding line\n" * 1000, encoding="utf-8")
    prev = section_packet_inline(inline(repo_packet_inline, "--previous", str(repo_packet_inline / "prev.md")), "## 0b. Earlier review rounds")
    assert len(prev) < 4200 and "(truncated: earlier rounds cut at 4000 of" in prev

def test_inline_needs_a_spec(repo_packet_inline):
    r = run(repo_packet_inline, "--inline")
    assert r.returncode == 2 and "--inline needs --spec" in r.stderr

def test_inline_rejects_a_plan(repo_packet_inline):
    r = run(repo_packet_inline, "--inline", "--spec", str(repo_packet_inline / "spec.md"), "--plan", str(repo_packet_inline / "spec.md"))
    assert r.returncode == 2 and "--spec in place of --plan" in r.stderr

def test_spec_needs_inline(repo_packet_inline):
    r = run(repo_packet_inline, "--spec", str(repo_packet_inline / "spec.md"))
    assert r.returncode == 2 and "--spec needs --inline" in r.stderr

def test_packet_without_inline_needs_a_plan(repo_packet_inline):
    r = run(repo_packet_inline)
    assert r.returncode == 2 and "packet needs --plan" in r.stderr

def test_missing_spec_file_is_an_error(repo_packet_inline):
    r = run(repo_packet_inline, "--inline", "--spec", str(repo_packet_inline / "nope.md"))
    assert r.returncode == 2 and "spec not found" in r.stderr

def test_missing_previous_file_is_an_error(repo_packet_inline):
    r = run(repo_packet_inline, "--inline", "--spec", str(repo_packet_inline / "spec.md"), "--previous", str(repo_packet_inline / "nope.md"))
    assert r.returncode == 2 and "previous rounds not found" in r.stderr

def test_final_reviewer_fast_path_keys_on_the_header():
    agent = (HERE_packet_inline.parent.parent / "agents" / "final-reviewer.md").read_text(encoding="utf-8")
    rule = next(ln for ln in agent.splitlines() if ln.startswith("- Fast path"))
    assert "`FAST PATH`" in rule and "inline" in rule

def stat_of(repo: Path) -> str:
    return section_packet_inline(inline(repo), "## 6. Diff stat")

def test_inline_leaves_out_untracked_input_files_given_from_another_cwd(repo_packet_inline):
    notes = repo_packet_inline / "notes"
    notes.mkdir()
    (notes / "spec.md").write_text(SPEC, encoding="utf-8")
    (notes / "prev.md").write_text("Round 1: none\n", encoding="utf-8")
    rel = Path(repo_packet_inline.name) / "notes"
    r = subprocess.run([sys.executable, str(ENTRY), SCRIPT_packet_cut_code_819, "packet", "--root", str(repo_packet_inline), "--inline",
                        "--spec", str(rel / "spec.md"), "--previous", str(rel / "prev.md"), "--out", str(rel / "out.md"),
                        "--base", git(repo_packet_inline, "rev-parse", "HEAD"), "--wait-timeout", "1"],
                       capture_output=True, text=True, timeout=60, cwd=repo_packet_inline.parent)
    assert r.returncode == 0, r.stderr
    assert "notes/" not in section_packet_inline((notes / "out.md").read_text(encoding="utf-8"), "## 6. Diff stat")

def test_inline_shows_a_binary_untracked_file_as_bin(repo_packet_inline):
    (repo_packet_inline / "a" / "blob.bin").write_bytes(b"\x00\x01\x02\x00")
    assert re.search(r"^ a/blob\.bin +\| Bin$", stat_of(repo_packet_inline), re.M)

def test_inline_counts_an_empty_untracked_file(repo_packet_inline):
    (repo_packet_inline / "a" / "empty.py").write_text("", encoding="utf-8")
    assert re.search(r"^ a/empty\.py +\| \+0 -0$", stat_of(repo_packet_inline), re.M)

def test_inline_leaves_out_an_untracked_nested_repo(repo_packet_inline):
    sub = repo_packet_inline / "sub"
    sub.mkdir()
    git(sub, "init", "-q")
    (sub / "x.py").write_text("x = 1\n", encoding="utf-8")
    assert "sub" not in stat_of(repo_packet_inline)

def test_inline_caps_the_untracked_files(repo_packet_inline):
    many = repo_packet_inline / "gen"
    many.mkdir()
    for n in range(203):
        (many / f"f{n:03}.py").write_text("x = 1\n", encoding="utf-8")
    s = inline(repo_packet_inline)
    assert "gen/f000.py" in s and "gen/f200.py" not in s
    assert "(+3 more untracked files not shown)" in section_packet_inline(s, "## 6. Diff stat")

def test_inline_lists_hidden_untracked_folders_last(repo_packet_inline):
    env = repo_packet_inline / ".venv"
    env.mkdir()
    for n in range(201):
        (env / f"m{n:03}.py").write_text("x = 1\n", encoding="utf-8")
    (repo_packet_inline / "a" / "new.py").write_text("x = 1\n", encoding="utf-8")
    assert "### a/new.py" in section_packet_inline(inline(repo_packet_inline), "## 8. Source excerpts")

def test_spec_section_keeps_fenced_heading_lines(repo_packet_inline):
    (repo_packet_inline / "spec.md").write_text("# Spec\n\n```\n# not a heading\n```\n\n## Review Focus\n- x\n", encoding="utf-8")
    spec = section_packet_inline(inline(repo_packet_inline), "## 0. Spec")
    assert "\n# not a heading\n" in spec and "### Spec" in spec

def test_final_reviewer_lists_what_it_checked():
    agent = (HERE_packet_inline.parent.parent / "agents" / "final-reviewer.md").read_text(encoding="utf-8")
    assert "`Checked:`" in agent and "8 words" in agent and "unverified" in agent
    assert "outside the 300-word cap" in agent
    assert "starting directly with:\n`Verdict:" in agent


# ---- test_packet_cuts_591
# #591: the packet never cuts the diff stat or Review Focus, names every cut in its head and on stdout, and ends with a line count.
TOOL_LINE = ("Answer in one turn: a verdict, then findings as `file:line - problem - fix`. Read the whole packet first; "
             "beyond it, Read only a file a `read <path> in full` marker or the Cut line names, the Render evidence images "
             "and what your brief names. Anything marked unverified is judged from its excerpt or listed as a finding.")

END_HEAD = ("This packet has {n} lines and ends with `End of packet ({n} lines)`; when one Read stops early, Read on with an offset. "
            "An APPROVED that leaves lines unread is `Verdict: APPROVED (partial: lines A-B not read)`.")

def plan_of(tmp_path: Path, body: str):
    p = tmp_path / "spec.md"
    p.write_text(body, encoding="utf-8")
    return pt_review.parse_plan(p), p

def test_spec_section_values(tmp_path):
    plan, p = plan_of(tmp_path, "# Spec\n\n" + "x" * 2000 + "\n")
    assert pt_review.spec_section(plan, Path("/r/spec.md")) == (pt_review.spec_text(plan), [])
    rul = "".join(f"- Ruling: r{i} " + "y" * 70 + "\n" for i in range(1, 101))
    plan, p = plan_of(tmp_path, "# Spec\n\n" + "b" * 1000 + "\n\n" + rul + "\n## Reviewer notes\n\nPREAMBLE-LINE\n")
    text, notes = pt_review.spec_section(plan, Path("/r/spec.md"), 6000)
    assert len(text) <= 6000 and "b" * 1000 in text and "- Ruling: r1 " in text and "PREAMBLE-LINE" in text
    assert "- Ruling: r100 " not in text
    m = re.search(r"\(truncated: (\d+) of 100 ruling lines cut at the spec cap; read /r/spec.md in full\)", text)
    assert m and 1 <= int(m.group(1)) <= 100
    assert text.index(m.group(0)) < text.index("PREAMBLE-LINE")
    assert notes == [f"section 0: {m.group(1)} of 100 ruling lines cut (read /r/spec.md in full)"]
    plan, p = plan_of(tmp_path, "# Spec\n\n" + "z" * 20000 + "\n")
    total = len(pt_review.spec_text(plan))
    text, notes = pt_review.spec_section(plan, Path("/r/spec.md"), 6000)
    assert len(text) <= 6000 and text.endswith(f"(truncated: spec cut at 6000 of {total} characters; read /r/spec.md in full)")
    assert notes == [f"section 0: spec cut at 6000 of {total} characters (read /r/spec.md in full)"]

def test_rulings_cut_before_spec_text(repo_packet_cuts_591):
    rul = "".join(f"- Ruling: r{i} " + "y" * 70 + "\n" for i in range(1, 101))
    (repo_packet_cuts_591 / "spec.md").write_text("# Spec\n\n" + "b" * 1000 + "\n\n" + rul + "\n## Reviewer notes\n\nPREAMBLE-LINE\n\n"
                                 "## Review Focus\n\n- a: numeric\n", encoding="utf-8")
    base = git(repo_packet_cuts_591, "rev-parse", "HEAD")
    r = run(repo_packet_cuts_591, "--inline", "--spec", str(repo_packet_cuts_591 / "spec.md"), "--base", base)
    s0 = section_packet_inline((repo_packet_cuts_591 / "packet.md").read_text(encoding="utf-8"), "## 0. Spec")
    assert "PREAMBLE-LINE" in s0 and "ruling lines cut at the spec cap" in s0
    assert "cut: section 0: " in r.stdout and f" ruling lines cut (read {repo_packet_cuts_591 / 'spec.md'} in full)" in r.stdout

def test_head_tool_line_matches_reviewer(repo_packet_cuts_591):
    s = inline(repo_packet_cuts_591)
    assert s.splitlines()[2] == TOOL_LINE
    assert "no tools" not in s

def test_end_of_packet_line_counts_lines(repo_packet_cuts_591):
    s = inline(repo_packet_cuts_591)
    lines = s.splitlines()
    n = len(lines)
    assert lines[-1] == f"End of packet ({n} lines)"
    assert END_HEAD.format(n=n) in lines

def test_focus_and_stat_never_cut(repo_packet_cuts_591):
    items = "".join(f"- RF-ITEM-{i} " + "f" * 108 + "\n" for i in range(1, 41))
    (repo_packet_cuts_591 / "spec.md").write_text("# Spec\n\n`a.py` doubles z.\n\n## Review Focus\n\n" + items, encoding="utf-8")
    d = repo_packet_cuts_591 / "many"
    d.mkdir()
    for i in range(300):
        (d / f"f{i:03d}.txt").write_text("1\n", encoding="utf-8")
    git(repo_packet_cuts_591, "add", "-A")
    git(repo_packet_cuts_591, "commit", "-qm", "many")
    for i in range(300):
        (d / f"f{i:03d}.txt").write_text("2\n", encoding="utf-8")
    base = git(repo_packet_cuts_591, "rev-parse", "HEAD")
    r = run(repo_packet_cuts_591, "--inline", "--spec", str(repo_packet_cuts_591 / "spec.md"), "--base", base, "--max-tokens", "2000")
    assert r.returncode == 0, r.stderr
    s = (repo_packet_cuts_591 / "packet.md").read_text(encoding="utf-8")
    assert "- RF-ITEM-40 " in section_packet_inline(s, "## 7. Review Focus")
    assert "many/f299.txt" in section_packet_inline(s, "## 6. Diff stat")
    assert "packet over the size cap by " in r.stdout
    assert "(packet truncated at the size cap)" not in s

def test_over_cap_shrinks_section_8_only(repo_packet_cuts_591):
    for i in range(8):
        (repo_packet_cuts_591 / "a" / f"m{i}.py").write_text("".join(f"v{j} = {j}\n" for j in range(5)), encoding="utf-8")
    git(repo_packet_cuts_591, "add", "-A")
    git(repo_packet_cuts_591, "commit", "-qm", "m")
    for i in range(8):
        (repo_packet_cuts_591 / "a" / f"m{i}.py").write_text("".join(f"v{j} = {j + 1}\n" for j in range(400)), encoding="utf-8")
    base = git(repo_packet_cuts_591, "rev-parse", "HEAD")
    r = run(repo_packet_cuts_591, "--inline", "--spec", str(repo_packet_cuts_591 / "spec.md"), "--base", base, "--max-tokens", "3000")
    assert r.returncode == 0, r.stderr
    s = (repo_packet_cuts_591 / "packet.md").read_text(encoding="utf-8")
    assert "FOCUS-LINE" in section_packet_inline(s, "## 7. Review Focus") and "a/m7.py" in section_packet_inline(s, "## 6. Diff stat")
    assert "insertion" in section_packet_inline(s, "## 6. Diff stat")
    assert section_packet_inline(s, "## 8. Source excerpts").split("\n", 1)[1].startswith("Left out: ")
    assert "(packet truncated at the size cap)" not in s

def test_cut_notes_on_stdout_and_head(repo_packet_cuts_591):
    (repo_packet_cuts_591 / "prev.md").write_text("p" * 9000, encoding="utf-8")
    prev = repo_packet_cuts_591 / "prev.md"
    r = run(repo_packet_cuts_591, "--inline", "--spec", str(repo_packet_cuts_591 / "spec.md"), "--base", git(repo_packet_cuts_591, "rev-parse", "HEAD"), "--previous", str(prev))
    s = (repo_packet_cuts_591 / "packet.md").read_text(encoding="utf-8")
    assert section_packet_inline(s, "## 0b. Earlier review rounds").rstrip().endswith(
        f"(truncated: earlier rounds cut at 4000 of 9000 characters; read {prev} in full)")
    note = f"section 0b: earlier rounds cut at 4000 of 9000 characters (read {prev} in full)"
    assert f"cut: {note}" in r.stdout.splitlines()
    assert any(ln.startswith("Cut to fit the size cap: ") and note in ln for ln in s.splitlines())

def test_left_out_files_named_in_head(repo_packet_cuts_591):
    base = git(repo_packet_cuts_591, "rev-parse", "HEAD")
    r0 = run(repo_packet_cuts_591, "--inline", "--spec", str(repo_packet_cuts_591 / "spec.md"), "--base", base)
    assert "Cut to fit" not in (repo_packet_cuts_591 / "packet.md").read_text(encoding="utf-8") and "cut:" not in r0.stdout
    for i in range(8):
        (repo_packet_cuts_591 / "a" / f"f{i}.py").write_text("".join(f"v{j} = {j}\n" for j in range(300)), encoding="utf-8")
    r = run(repo_packet_cuts_591, "--inline", "--spec", str(repo_packet_cuts_591 / "spec.md"), "--base", base, "--max-tokens", "2500")
    s = (repo_packet_cuts_591 / "packet.md").read_text(encoding="utf-8")
    left = next(ln for ln in section_packet_inline(s, "## 8. Source excerpts").splitlines() if ln.startswith("Left out: "))
    names = left[len("Left out: "):]
    head = next(ln for ln in s.splitlines() if ln.startswith("Cut to fit the size cap: "))
    assert f"section 8 left out: {names}" in head
    assert f"cut: section 8 left out: {names}" in r.stdout.splitlines()


# ---- test_packet_doubled_prefix_822
# Tests for pt_review norm_path: a doubled multi-folder prefix collapses (#822).
_spec_packet_doubled_prefix_822 = importlib.util.spec_from_file_location("pt_review_822", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_packet_doubled_prefix_822 = importlib.util.module_from_spec(_spec_packet_doubled_prefix_822)

sys.modules["pt_review_822"] = pt_packet_doubled_prefix_822

_spec_packet_doubled_prefix_822.loader.exec_module(pt_packet_doubled_prefix_822)

PLAN_packet_doubled_prefix_822 = "# p\n\n### T1 thing · Complexity 1\n**Owns:** a.py\n\n## Review Focus\n- none\n"

def touch_packet_doubled_prefix_822(root: Path, rel: str) -> None:
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_text("X\n", encoding="utf-8")

@pytest.fixture()
def proj_packet_doubled_prefix_822(tmp_path: Path) -> Path:
    touch_packet_doubled_prefix_822(tmp_path, "Packages/P/Tests/x.swift")
    return tmp_path

def test_two_folder_prefix_collapsed(proj_packet_doubled_prefix_822):
    assert pt_packet_doubled_prefix_822.norm_path(proj_packet_doubled_prefix_822, "Packages/P/Packages/P/Tests/x.swift") == "Packages/P/Tests/x.swift"

def test_one_folder_prefix_still_collapsed(tmp_path):
    touch_packet_doubled_prefix_822(tmp_path, "pkg/src/a.py")
    assert pt_packet_doubled_prefix_822.norm_path(tmp_path, "pkg/pkg/src/a.py") == "pkg/src/a.py"

def test_neither_exists_kept(proj_packet_doubled_prefix_822):
    assert pt_packet_doubled_prefix_822.norm_path(proj_packet_doubled_prefix_822, "Packages/Q/Packages/Q/Tests/y.swift") == "Packages/Q/Packages/Q/Tests/y.swift"

def test_doubled_exists_kept(tmp_path):
    touch_packet_doubled_prefix_822(tmp_path, "src/src/x.py")
    touch_packet_doubled_prefix_822(tmp_path, "src/x.py")
    assert pt_packet_doubled_prefix_822.norm_path(tmp_path, "src/src/x.py") == "src/src/x.py"

def test_section4_incident_path(proj_packet_doubled_prefix_822):
    (proj_packet_doubled_prefix_822 / ".superlite").mkdir()
    (proj_packet_doubled_prefix_822 / "plan.md").write_text(PLAN_packet_doubled_prefix_822, encoding="utf-8")
    touch_packet_doubled_prefix_822(proj_packet_doubled_prefix_822, "a.py")
    e = {"file": "Packages/P/Packages/P/Tests/x.swift", "line": 3, "context": "boom", "agent": "T1",
         "kind": "test-failure", "ts": "2026-01-01T00:00:00Z"}
    (proj_packet_doubled_prefix_822 / ".superlite" / "incidents.jsonl").write_text(json.dumps(e) + "\n", encoding="utf-8")
    cmd = [sys.executable, str(ENTRY), "pt_review", "packet", "--plan", str(proj_packet_doubled_prefix_822 / "plan.md"), "--root", str(proj_packet_doubled_prefix_822),
           "--out", str(proj_packet_doubled_prefix_822 / "packet.md"), "--wait-timeout", "1"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    text = (proj_packet_doubled_prefix_822 / "packet.md").read_text(encoding="utf-8")
    assert "Packages/P/Tests/x.swift" in text
    assert "Packages/P/Packages/P" not in text


# ---- test_packet_fast_forward
# Review packet after a mid-run fast-forward: merged files are not the run's changes (#100).
TASK_FILES = ["src/a.py", "src/b.py", "tests/test_a.py"]

@pytest.fixture()
def ff_repo(tmp_path):
    """T1 checkpoint on A, HEAD fast-forwarded to B (adds social/feed.py), T2 checkpoint after the move."""
    repo = make_repo(tmp_path)
    start = git_autocommit(repo, "rev-parse", "HEAD")
    git_autocommit(repo, "branch", "social")
    write(repo, "src/a.py", "def parse(t):\n    return t.split()\n")
    write(repo, "tests/test_a.py", "def test_p():\n    assert 1\n")
    r = checkpoint(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    git_autocommit(repo, "worktree", "add", "-q", str(tmp_path / "social"), "social")
    write(tmp_path / "social", "social/feed.py", "FEED = []\n")
    git_autocommit(tmp_path / "social", "add", "-A")
    git_autocommit(tmp_path / "social", "commit", "-q", "-m", "social feed")
    git_autocommit(repo, "merge", "-q", "--ff-only", "social")
    write(repo, "src/b.py", "def lex(t):\n    return list(t)\n")
    r = checkpoint(repo, "T2")
    assert r.returncode == 0, r.stdout + r.stderr
    return repo, start

@pytest.fixture()
def pt_review_packet_fast_forward():
    from superlite.workflow import pt_review as mod
    return mod

@pytest.mark.parametrize("which", ["HEAD", "start"])
def test_diff_stat_and_excerpts_show_only_task_files(ff_repo, pt_review_packet_fast_forward, which):
    repo, start = ff_repo
    base = "HEAD" if which == "HEAD" else start
    stat = pt_review_packet_fast_forward.git_diff_stat(repo, base)
    assert "social/feed.py" not in stat
    assert all(f in stat for f in TASK_FILES)
    changed, diffs = pt_review_packet_fast_forward.changed_diffs(repo, base, [])
    assert sorted(changed) == TASK_FILES
    assert sorted(f for f, _ in diffs) == TASK_FILES

def test_diff_stat_without_moved_run_file_matches_git(ff_repo, pt_review_packet_fast_forward):
    """#109: the stat is built from --numstat; with no run file the merge changed it reads as git's own --stat."""
    repo, _ = ff_repo
    rng = pt_review_packet_fast_forward.diff_range(repo, "HEAD")
    lines = [x.strip() for x in pt_review_packet_fast_forward.git_diff_stat(repo, "HEAD").splitlines()]
    for row in git_autocommit(repo, "diff", "--numstat", *rng).splitlines():
        a, d, path = row.split("\t", 2)
        assert f"{path} | +{a} -{d}" in lines
    assert lines[-1] == git_autocommit(repo, "diff", "--shortstat", *rng).strip()

@pytest.fixture()
def ff_shared(tmp_path):
    """T1 checkpoint on A, HEAD fast-forwarded to B (changes src/b.py), T2 edits src/b.py and checkpoints (#104)."""
    repo = make_repo(tmp_path)
    write(repo, "src/b.py", "def lex(t):\n    return list(t)\n")
    git_autocommit(repo, "add", "-A")
    git_autocommit(repo, "commit", "-q", "-m", "b")
    start = git_autocommit(repo, "rev-parse", "HEAD")
    git_autocommit(repo, "branch", "social")
    write(repo, "src/a.py", "def parse(t):\n    return t.split()\n")
    r = checkpoint(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    git_autocommit(repo, "worktree", "add", "-q", str(tmp_path / "social"), "social")
    write(tmp_path / "social", "src/b.py", "MERGED = 1\n\n\ndef lex(t):\n    return list(t)\n")
    git_autocommit(tmp_path / "social", "commit", "-q", "-am", "social: b")
    git_autocommit(repo, "merge", "-q", "--ff-only", "social")
    write(repo, "src/b.py", "MERGED = 1\n\n\ndef lex(t):\n    return list(t)\n\n\nRUN_LINE = 2\n")
    r = checkpoint(repo, "T2")
    assert r.returncode == 0, r.stdout + r.stderr
    return repo, start

def added(lines):
    return [ln for ln in lines if ln.startswith("+") and not ln.startswith("+++") and ln.strip("+ ")]

@pytest.mark.parametrize("which", ["HEAD", "start"])
def test_owned_file_the_merge_changed_shows_only_run_lines(ff_shared, pt_review_packet_fast_forward, which):
    """#104: a file T2 checkpointed after the fast-forward holds the merged lines; its hunk shows only T2's."""
    repo, start = ff_shared
    changed, diffs = pt_review_packet_fast_forward.changed_diffs(repo, "HEAD" if which == "HEAD" else start, [])
    assert sorted(changed) == ["src/a.py", "src/b.py"]
    assert added(dict(diffs)["src/b.py"]) == ["+RUN_LINE = 2"]

@pytest.mark.parametrize("which", ["HEAD", "start"])
def test_diff_stat_counts_only_run_lines_of_merged_owned_file(ff_shared, pt_review_packet_fast_forward, which):
    """#109: the stat counts the same lines as the hunk: T2's 3 lines in src/b.py, not the 3 merged ones too."""
    repo, start = ff_shared
    stat = pt_review_packet_fast_forward.git_diff_stat(repo, "HEAD" if which == "HEAD" else start)
    rows = {ln.split("|")[0].strip(): ln.split("|")[1].strip() for ln in stat.splitlines() if "|" in ln}
    assert rows == {"src/a.py": "+2 -0", "src/b.py": "+3 -0"}
    assert stat.splitlines()[-1].strip() == "2 files changed, 5 insertions(+)"

def test_packet_hunk_of_merged_owned_file_has_no_merged_lines(ff_shared):
    repo, _ = ff_shared
    r = run_autocommit("pt_review", "packet", "--plan", "plan.md", "--root", str(repo), "--base", "HEAD",
            "--wait-timeout", "0", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    packet = (repo / ".superlite" / "review-packet.md").read_text(encoding="utf-8")
    assert "+RUN_LINE = 2" in packet
    assert "+MERGED = 1" not in packet

def test_packet_after_fast_forward_lists_no_merged_file(ff_repo):
    repo, _ = ff_repo
    r = run_autocommit("pt_review", "packet", "--plan", "plan.md", "--root", str(repo), "--base", "HEAD",
            "--wait-timeout", "0", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    packet = (repo / ".superlite" / "review-packet.md").read_text(encoding="utf-8")
    assert "social/feed.py" not in packet
    assert "src/b.py" in packet

def test_stat_and_hunks_read_one_per_file_range(ff_shared, pt_review_packet_fast_forward, monkeypatch):
    """#113: a per-file range change reaches the stat and the hunks together; here src/a.py gets an empty range."""
    repo, _ = ff_shared
    rr = pt_review_packet_fast_forward.run_ranges(repo, "HEAD")
    assert rr.of("src/b.py") == ["HEAD", pt_review_packet_fast_forward.diff_head(repo)]  # moved: HEAD against the checkpoint
    assert rr.of("src/a.py") == pt_review_packet_fast_forward.diff_range(repo, "HEAD")
    of = pt_review_packet_fast_forward.RunRanges.of
    monkeypatch.setattr(pt_review_packet_fast_forward.RunRanges, "of", lambda self, f: ["HEAD", "HEAD"] if f == "src/a.py" else of(self, f))
    stat = pt_review_packet_fast_forward.git_diff_stat(repo, "HEAD")
    assert "src/a.py" not in stat and "src/b.py" in stat
    _, diffs = pt_review_packet_fast_forward.changed_diffs(repo, "HEAD", [])
    assert [f for f, _ in diffs] == ["src/b.py"]

def test_packet_lists_moved_files_once(ff_shared, pt_review_packet_fast_forward, monkeypatch):
    """#113: one packet resolves the files HEAD changed since the run started once, for the stat and the hunks."""
    repo, start = ff_shared
    real, calls = pt_review_packet_fast_forward.subprocess.run, []

    def spy(cmd, *a, **kw):
        calls.append(list(cmd))
        return real(cmd, *a, **kw)

    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.chdir(repo)
    monkeypatch.setattr(pt_review_packet_fast_forward.subprocess, "run", spy)
    assert pt_review_packet_fast_forward.main(["packet", "--plan", "plan.md", "--root", str(repo), "--base", "HEAD",
                           "--wait-timeout", "0"]) == 0
    assert sum(c[-5:] == ["diff", "--name-only", "-z", start, "HEAD"] for c in calls) == 1

def fast_forward(repo, tmp_path, files):
    """Fast-forward repo's HEAD over a commit that writes `files` ({path: text}) on a side branch."""
    git_autocommit(repo, "branch", "-f", "social", "HEAD")
    side = tmp_path / "social"
    if not side.exists():
        git_autocommit(repo, "worktree", "add", "-q", str(side), "social")
    for rel, text in files.items():
        write(side, rel, text)
    git_autocommit(side, "add", "-A")
    git_autocommit(side, "commit", "-q", "-m", "social")
    git_autocommit(repo, "merge", "-q", "--ff-only", "social")

def packet_for(repo, base):
    r = run_autocommit("pt_review", "packet", "--plan", "plan.md", "--root", str(repo), "--base", base,
            "--wait-timeout", "0", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    return (repo / ".superlite" / "review-packet.md").read_text(encoding="utf-8")

def test_ff_glob_owns_post_merge_checkpoint(tmp_path, pt_review_packet_fast_forward):
    """#158: T4 owns the directory docs/; a fast-forward adds docs/merged.md before its checkpoint."""
    repo = make_repo(tmp_path)
    old = git_autocommit(repo, "rev-parse", "HEAD")
    write(repo, "src/a.py", "def parse(t):\n    return t.split()\n")
    assert checkpoint(repo, "T1").returncode == 0
    fast_forward(repo, tmp_path, {"docs/merged.md": "merged\n"})
    write(repo, "docs/mine.md", "mine\n")
    r = checkpoint(repo, "T4")
    assert r.returncode == 0, r.stdout + r.stderr
    new = git_autocommit(repo, "rev-parse", "HEAD")
    assert new != old
    changed, diffs = pt_review_packet_fast_forward.changed_diffs(repo, new, [])
    assert "docs/merged.md" not in changed and "docs/mine.md" in changed
    assert "docs/merged.md" not in pt_review_packet_fast_forward.git_diff_stat(repo, new)
    assert "docs/merged.md" not in packet_for(repo, new)

def test_ff_merged_file_checkpointed_before_merge(tmp_path, pt_review_packet_fast_forward):
    """#158: the run checkpoints src/b.py, then a fast-forward changes lines of it the run did not touch."""
    repo = make_repo(tmp_path)
    write(repo, "src/b.py", "def lex(t):\n    return list(t)\n")
    git_autocommit(repo, "add", "-A")
    git_autocommit(repo, "commit", "-q", "-m", "b")
    write(repo, "src/b.py", "def lex(t):\n    return list(t)\n\n\nRUN_LINE = 2\n")
    assert checkpoint(repo, "T2").returncode == 0
    git_autocommit(repo, "checkout", "-q", "--", "src/b.py")  # git refuses a fast-forward over a dirty tracked file
    fast_forward(repo, tmp_path, {"src/b.py": "MERGED = 1\n\n\ndef lex(t):\n    return list(t)\n"})
    new = git_autocommit(repo, "rev-parse", "HEAD")
    changed, diffs = pt_review_packet_fast_forward.changed_diffs(repo, new, [])
    assert changed == ["src/b.py"]
    lines = dict(diffs)["src/b.py"]
    assert "+RUN_LINE = 2" in lines and "+MERGED = 1" not in lines
    assert not any(ln.startswith("-") and not ln.startswith("---") for ln in lines)
    packet = packet_for(repo, new)
    assert "+MERGED = 1" not in packet

def test_ff_non_ascii_file_checkpointed_before_merge(tmp_path, pt_review_packet_fast_forward):
    """#158: a path git quotes in numstat (non-ASCII, space) still picks the run range for a merged file."""
    repo = make_repo(tmp_path)
    name = "docs/\u00e4 b.md"
    write(repo, name, "def lex(t):\n    return list(t)\n")
    git_autocommit(repo, "add", "-A")
    git_autocommit(repo, "commit", "-q", "-m", "b")
    write(repo, name, "def lex(t):\n    return list(t)\n\n\nRUN_LINE = 2\n")
    assert checkpoint(repo, "T4").returncode == 0
    git_autocommit(repo, "checkout", "-q", "--", name)
    fast_forward(repo, tmp_path, {name: "MERGED = 1\n\n\ndef lex(t):\n    return list(t)\n"})
    new = git_autocommit(repo, "rev-parse", "HEAD")
    changed, diffs = pt_review_packet_fast_forward.changed_diffs(repo, new, [])
    assert changed == [name]
    lines = dict(diffs)[name]
    assert "+RUN_LINE = 2" in lines and "+MERGED = 1" not in lines
    assert not any(ln.startswith("-") and not ln.startswith("---") for ln in lines)

def test_ff_explicit_sha_base(ff_repo, pt_review_packet_fast_forward):
    """#158: an explicit sha as --base gives the same files and stat as the word HEAD."""
    repo, _ = ff_repo
    new = git_autocommit(repo, "rev-parse", "HEAD")
    assert pt_review_packet_fast_forward.git_diff_stat(repo, new) == pt_review_packet_fast_forward.git_diff_stat(repo, "HEAD")
    assert pt_review_packet_fast_forward.changed_diffs(repo, new, []) == pt_review_packet_fast_forward.changed_diffs(repo, "HEAD", [])
    packet = packet_for(repo, new)
    assert "social/feed.py" not in packet and "src/b.py" in packet

def _shown(pt_review, repo):
    new = git_autocommit(repo, "rev-parse", "HEAD")
    changed, diffs = pt_review.changed_diffs(repo, new, [])
    return changed, dict(diffs)

def test_ff_run_only_deletes_lines_checkpointed_before_merge(tmp_path, pt_review_packet_fast_forward):
    """#158: a run that only deletes lines of a file the merge then extends shows its deletions, not the merged lines."""
    repo = make_repo(tmp_path)
    write(repo, "src/b.py", "".join(f"L{i} = {i}\n" for i in range(10)))
    git_autocommit(repo, "add", "-A")
    git_autocommit(repo, "commit", "-q", "-m", "c")
    write(repo, "src/b.py", "".join(f"L{i} = {i}\n" for i in range(2, 10)))
    assert checkpoint(repo, "T2").returncode == 0
    git_autocommit(repo, "checkout", "-q", "--", "src/b.py")
    fast_forward(repo, tmp_path, {"src/b.py": "".join(f"L{i} = {i}\n" for i in range(10)) + "M1 = 1\nM2 = 2\n"})
    changed, diffs = _shown(pt_review_packet_fast_forward, repo)
    lines = diffs["src/b.py"]
    assert "-L0 = 0" in lines and "-L1 = 1" in lines
    assert not any("M1" in ln or "M2" in ln for ln in lines)

def test_ff_run_only_deletes_lines_checkpointed_after_merge(tmp_path, pt_review_packet_fast_forward):
    repo = make_repo(tmp_path)
    write(repo, "src/b.py", "".join(f"L{i} = {i}\n" for i in range(10)))
    git_autocommit(repo, "add", "-A")
    git_autocommit(repo, "commit", "-q", "-m", "c")
    fast_forward(repo, tmp_path, {"src/b.py": "".join(f"L{i} = {i}\n" for i in range(10)) + "M1 = 1\nM2 = 2\n"})
    write(repo, "src/b.py", "".join(f"L{i} = {i}\n" for i in range(2, 10)) + "M1 = 1\nM2 = 2\n")
    assert checkpoint(repo, "T2").returncode == 0
    changed, diffs = _shown(pt_review_packet_fast_forward, repo)
    lines = diffs["src/b.py"]
    assert "-L0 = 0" in lines and not any("M1" in ln for ln in lines)

def test_ff_merge_deletes_file_run_changed(tmp_path, pt_review_packet_fast_forward):
    repo = make_repo(tmp_path)
    write(repo, "src/b.py", "A = 1\nB = 2\n")
    git_autocommit(repo, "add", "-A")
    git_autocommit(repo, "commit", "-q", "-m", "d")
    write(repo, "src/b.py", "A = 1\nB = 2\nRUN = 3\n")
    assert checkpoint(repo, "T2").returncode == 0
    git_autocommit(repo, "checkout", "-q", "--", "src/b.py")
    git_autocommit(repo, "branch", "-f", "social", "HEAD")
    side = tmp_path / "social"
    git_autocommit(repo, "worktree", "add", "-q", str(side), "social")
    git_autocommit(side, "rm", "-q", "src/b.py")
    git_autocommit(side, "commit", "-q", "-m", "rm")
    git_autocommit(repo, "merge", "-q", "--ff-only", "social")
    changed, diffs = _shown(pt_review_packet_fast_forward, repo)
    lines = diffs.get("src/b.py", [])
    assert "+RUN = 3" in lines and "-A = 1" not in lines


# ---- test_packet_full_diff
# pt_review packet --full-diff: the run's whole diff, unclipped, in review-full.diff next to the packet (phase 2d).
SCRIPTS_packet_full_diff = HERE.parent.parent / "skills" / "subagent-driven-development" / "scripts"

SPEC_packet_full_diff = "# Spec: double\n\n## Review Focus\n\n- a: numeric\n"

ENV_packet_full_diff = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}

def git_packet_full_diff(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8", env=ENV_packet_full_diff)
    assert r.returncode == 0, r.stderr
    return r.stdout

def make_packet_full_diff(tmp_path: Path, text: str) -> tuple[Path, str]:
    """A repo with spec.md (ignored) and a.py committed as `text`; returns (repo, base sha)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git_packet_full_diff(repo, "init", "-q")
    git_packet_full_diff(repo, "config", "user.name", "T")
    git_packet_full_diff(repo, "config", "user.email", "t@example.com")
    git_packet_full_diff(repo, "config", "commit.gpgsign", "false")
    (repo / ".gitignore").write_text("spec.md\n", encoding="utf-8")
    (repo / "spec.md").write_text(SPEC_packet_full_diff, encoding="utf-8")
    (repo / "a.py").write_text(text, encoding="utf-8")
    git_packet_full_diff(repo, "add", "-A")
    git_packet_full_diff(repo, "commit", "-qm", "base")
    return repo, git_packet_full_diff(repo, "rev-parse", "HEAD").strip()

def packet_packet_full_diff(repo: Path, base: str, out: Path, *extra: str) -> None:
    r = subprocess.run([sys.executable, str(ENTRY), "pt_review", "packet", "--root", str(repo), "--out", str(out),
                        "--wait-timeout", "0", "--inline", "--spec", str(repo / "spec.md"), "--base", base, *extra],
                       capture_output=True, text=True, timeout=120, env=ENV_packet_full_diff)
    assert r.returncode == 0, r.stdout + r.stderr

def file_hunk(full: str, f: str) -> str:
    """The `diff --git a/f b/f` block of a full diff, up to the next file's block."""
    start = full.index(f"diff --git a/{f} b/{f}")
    nxt = full.find("\ndiff --git ", start + 1)
    return full[start: nxt + 1 if nxt != -1 else len(full)]

def test_full_diff_only_when_asked(tmp_path):
    repo, base = make_packet_full_diff(tmp_path, "X = 1\n")
    (repo / "a.py").write_text("X = 2\n", encoding="utf-8")
    out = tmp_path / "pk" / "packet.md"
    packet_packet_full_diff(repo, base, out)
    assert out.exists()
    assert not (out.parent / "review-full.diff").exists()
    packet_packet_full_diff(repo, base, out, "--full-diff")
    full = (out.parent / "review-full.diff").read_text(encoding="utf-8")
    assert "diff --git a/a.py b/a.py" in full and "-X = 1\n+X = 2\n" in full

def test_full_diff_keeps_long_deleted_line(tmp_path):
    long = "x" * 1000
    repo, base = make_packet_full_diff(tmp_path, long + "\n")
    (repo / "a.py").write_text("short\n", encoding="utf-8")
    out = tmp_path / "pk" / "packet.md"
    packet_packet_full_diff(repo, base, out, "--full-diff")
    assert "-" + long + "\n" not in out.read_text(encoding="utf-8")
    assert "-" + long + "\n" in (out.parent / "review-full.diff").read_text(encoding="utf-8")

def test_full_diff_moved_file_after_fast_forward(ff_shared):  # noqa: F811
    repo, _ = ff_shared
    rr = pt_review.run_ranges(repo, "HEAD")
    assert rr is not None and rr.of("src/b.py") != rr.rng  # src/b.py is the moved file
    full = pt_review.full_diff(repo, "HEAD")
    want = git_packet_full_diff(repo, "diff", "-U3", *rr.of("src/b.py"), "--", "src/b.py")
    assert file_hunk(full, "src/b.py") == want
    assert "+MERGED = 1" not in full

def test_full_diff_lists_201st_untracked_file(tmp_path):
    repo, base = make_packet_full_diff(tmp_path, "X = 1\n")
    names = [f"new/f{i:03}.py" for i in range(201)]
    for n in names:
        p = repo / n
        p.parent.mkdir(exist_ok=True)
        p.write_text(f"N = '{n}'\n", encoding="utf-8")
    out = repo / "out" / "packet.md"
    packet_packet_full_diff(repo, base, out, "--full-diff")
    full = (out.parent / "review-full.diff").read_text(encoding="utf-8")
    assert all(f"diff --git a/{n} b/{n}" in full for n in names)
    assert "spec.md" not in full
    assert "out/packet.md" not in full

def test_full_diff_keeps_both_sides_of_committed_rename(tmp_path):
    """F-T6-1: a committed rename shows the source's deletion and the destination's addition, not only the latter."""
    repo, base = make_packet_full_diff(tmp_path, "X = 1\nY = 2\nZ = 3\n")
    git_packet_full_diff(repo, "mv", "a.py", "b.py")
    git_packet_full_diff(repo, "commit", "-qm", "rename")
    full = pt_review.full_diff(repo, base)
    gone = file_hunk(full, "a.py")
    assert "deleted file mode" in gone and "-X = 1\n" in gone
    born = file_hunk(full, "b.py")
    assert "new file mode" in born and "+X = 1\n" in born


# ---- test_packet_full_run_593
# Packet section 4 reports the newest full run whatever ran later; newer runs and commits after it get one row each (#593).
SCRIPTS_packet_full_run_593 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

def s(mode="full", started=100.0, passed=3893, failed=0, skipped=8, **kw):
    return {"mode": mode, "started": started, "passed": passed, "failed": failed, "skipped": skipped, "failures": [], "files": {}, **kw}

FULL = s()

FAST = s("fast", 200.0, 12, 0, 0)

REC_packet_full_run_593 = s("recorded", 300.0, 1, 0, 0, scope="integration", recorded="pytest -m integration")

OLDREC = s("full", 400.0, 1, 0, 0, recorded="x.sh")

KILLED = s("full", 500.0, 0, 1, 0, error="run_tests stopped by SIGTERM")

def write_packet_full_run_593(p, d):
    p.write_text(json.dumps(d), encoding="utf-8")
    return p

def test_full_and_newer_picks_the_newest_full_run_with_a_result():
    full, newer = pt_review.full_and_newer([FAST, REC_packet_full_run_593, FULL, s(started=50.0, passed=1)])
    assert full is FULL and newer == [REC_packet_full_run_593, FAST]
    assert pt_review.full_and_newer([OLDREC, KILLED, FULL]) == (FULL, [KILLED, OLDREC])
    assert pt_review.full_and_newer([FAST, REC_packet_full_run_593]) == (None, [])
    assert pt_review.full_and_newer([]) == (None, [])

def test_full_and_newer_drops_repeated_copies():
    assert pt_review.full_and_newer([dict(FAST), FULL, dict(FAST), dict(FULL)]) == (FULL, [FAST])

def test_an_untimed_full_run_ranks_below_timed_ones():
    untimed = {k: v for k, v in s(passed=7).items() if k != "started"}
    assert pt_review.full_and_newer([untimed, FULL])[0] is FULL
    assert pt_review.full_and_newer([untimed, FAST]) == (untimed, [])

def test_section4_shows_the_full_run_and_one_newer_row(tmp_path):
    text, nfail = pt_review.read_test_summary(write_packet_full_run_593(tmp_path / "test-summary.json", FAST), runs=[FAST, FULL])
    assert text == ("- passed 3893 · failed 0 · skipped 8\n"
                    "- newer fast run (not the full run's result): 12 passed, 0 failed, 0 skipped")
    assert nfail == 0

def test_section4_counts_several_newer_runs_and_labels_recorded_and_errors(tmp_path):
    text, _ = pt_review.read_test_summary(write_packet_full_run_593(tmp_path / "test-summary.json", REC_packet_full_run_593), runs=[REC_packet_full_run_593, FAST, FULL])
    assert text.splitlines()[-1] == ("- 2 newer runs (not the full run's result), newest recorded integration: "
                                     "1 passed, 0 failed, 0 skipped")
    text, _ = pt_review.read_test_summary(write_packet_full_run_593(tmp_path / "test-summary.json", FAST), runs=[FAST, KILLED, FULL])
    assert text.splitlines()[-1] == ("- 2 newer runs (not the full run's result), newest full: 0 passed, 1 failed, 0 skipped; "
                                     "error: run_tests stopped by SIGTERM")
    text, _ = pt_review.read_test_summary(write_packet_full_run_593(tmp_path / "test-summary.json", KILLED), runs=[KILLED, FULL])
    assert text.splitlines()[0] == "- killed run, no result: run_tests stopped by SIGTERM"
    assert text.splitlines()[1:] == ["- newest run with a result:", "- passed 3893 · failed 0 · skipped 8"]

def test_section4_names_commits_after_the_full_run(tmp_path, monkeypatch):
    monkeypatch.setattr(finish, "commits_after_full", lambda ledger: ["T3", "T4"], raising=False)
    text, _ = pt_review.read_test_summary(write_packet_full_run_593(tmp_path / "test-summary.json", FULL), runs=[FULL], ledger=tmp_path / "progress.md")
    assert text.splitlines()[-1] == "- committed after this full run: T3, T4 (it does not cover them; rerun run_tests --full)"
    text, _ = pt_review.read_test_summary(write_packet_full_run_593(tmp_path / "test-summary.json", FULL), runs=[FULL])
    assert "committed after" not in text

def test_section4_without_a_full_run_keeps_the_fast_label_and_labels_a_recorded_run(tmp_path):
    text, _ = pt_review.read_test_summary(write_packet_full_run_593(tmp_path / "test-summary.json", FAST), runs=[FAST])
    assert text.startswith("- full suite not run yet (it runs alongside this review); newest fast run:\n")
    text, _ = pt_review.read_test_summary(write_packet_full_run_593(tmp_path / "test-summary.json", REC_packet_full_run_593), runs=[REC_packet_full_run_593])
    assert text == ("- recorded integration run outside run_tests (`pytest -m integration`), not the full suite:\n"
                    "- passed 1 · failed 0 · skipped 0")

def test_packet_section4_reads_the_full_run_a_later_fast_run_overwrote(tmp_path):
    sl = tmp_path / ".superlite"
    sl.mkdir()
    (tmp_path / "plan.md").write_text("# p\n\n### T1 thing · Complexity 1\n**Owns:** src/a.py\n\n## Review Focus\n- none\n", encoding="utf-8")
    write_packet_full_run_593(sl / "test-summary-full.json", {**FULL, "skipped_tests": []})
    write_packet_full_run_593(sl / "test-summary.json", {**FAST, "skipped_tests": []})
    (sl / "progress.md").write_text("- tests full passed=3893 failed=0 skipped=8 seconds=812.3\n"
                                    "- tests fast passed=12 failed=0 skipped=0 seconds=1.2\n", encoding="utf-8")
    r = subprocess.run([sys.executable, str(ENTRY), "pt_review", "packet", "--plan", str(tmp_path / "plan.md"),
                        "--root", str(tmp_path), "--out", str(tmp_path / "packet.md")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    sec = (tmp_path / "packet.md").read_text(encoding="utf-8").split("## 4. Test summary\n", 1)[1].split("\n## 5.", 1)[0]
    assert "full suite not run yet" not in sec
    assert sec.startswith("- passed 3893 · failed 0 · skipped 8\n"
                          "- newer fast run (not the full run's result): 12 passed, 0 failed, 0 skipped")

def test_packet_section4_lists_tasks_committed_after_the_full_run(tmp_path):
    sl = tmp_path / ".superlite"
    sl.mkdir()
    (tmp_path / "plan.md").write_text("# p\n\n### T1 thing · Complexity 1\n**Owns:** src/a.py\n\n## Review Focus\n- none\n", encoding="utf-8")
    write_packet_full_run_593(sl / "test-summary-full.json", {**FULL, "skipped_tests": []})
    write_packet_full_run_593(sl / "test-summary.json", {**FULL, "skipped_tests": []})
    (sl / "progress.md").write_text("- tests full passed=3893 failed=0 skipped=8 seconds=812.3\n"
                                    "- commit T1 abc1234 x\n", encoding="utf-8")
    r = subprocess.run([sys.executable, str(ENTRY), "pt_review", "packet", "--plan", str(tmp_path / "plan.md"),
                        "--root", str(tmp_path), "--out", str(tmp_path / "packet.md")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    sec = (tmp_path / "packet.md").read_text(encoding="utf-8").split("## 4. Test summary\n", 1)[1].split("\n## 5.", 1)[0]
    assert "- committed after this full run: T1 (it does not cover them; rerun run_tests --full)" in sec

def test_error_is_cut_at_120_and_a_recorded_summary_without_scope_says_external(tmp_path):
    long = s("fast", 500.0, 0, 1, 0, error="e" * 300)
    text, _ = pt_review.read_test_summary(write_packet_full_run_593(tmp_path / "test-summary.json", FULL), runs=[long, FULL])
    assert text.splitlines()[-1].endswith("error: " + "e" * 120 + "[… 180 chars cut …]")
    rec = {k: v for k, v in REC_packet_full_run_593.items() if k != "scope"}
    text, _ = pt_review.read_test_summary(write_packet_full_run_593(tmp_path / "test-summary.json", rec), runs=[rec])
    assert text.startswith("- recorded external run outside run_tests")
    text, _ = pt_review.read_test_summary(write_packet_full_run_593(tmp_path / "test-summary.json", rec), runs=[rec, FULL])
    assert "- newer recorded external run (not the full run's result)" in text

def test_a_missing_run_summary_with_a_full_copy_still_reports_the_full_run(tmp_path):
    text, nfail = pt_review.read_test_summary(tmp_path / "missing.json", runs=[FAST, FULL])
    assert text.startswith("- passed 3893 · failed 0 · skipped 8\n- newer fast run")
    assert pt_review.read_test_summary(tmp_path / "missing.json", runs=[])[0].startswith("- no test summary recorded")

def test_newer_runs_are_distinct_by_key_not_by_whole_dict(tmp_path):
    a, b = {**FAST, "output": "a.log"}, {**FAST, "output": "b.log"}
    assert pt_review.full_and_newer([a, b, FULL]) == (FULL, [a])
    c1, c2 = {**FAST, "files": {"x": [1, 0]}}, {**FAST, "files": {"y": [1, 0]}}
    assert pt_review.full_and_newer([c1, c2, FULL]) == (FULL, [c1, c2])

def test_an_untimed_run_listed_before_the_full_run_is_newer():
    untimed = {k: v for k, v in s("fast", passed=2).items() if k != "started"}
    assert pt_review.full_and_newer([untimed, FULL]) == (FULL, [untimed])
    assert pt_review.full_and_newer([FULL, untimed]) == (FULL, [])
    assert pt_review.full_and_newer([untimed, FAST, FULL]) == (FULL, [FAST, untimed])

def test_an_error_path_run_keeps_the_592_rows_then_the_full_run_and_newer_runs(tmp_path):
    err = s("fast", 150.0, 0, 1, 0, error="no test command found: add one")
    green = s("fast", 200.0, 12, 0, 0)
    text, nfail = pt_review.read_test_summary(write_packet_full_run_593(tmp_path / "test-summary.json", err), runs=[err, green, FULL])
    assert text.splitlines() == ["- run without a result: no test command found: add one",
                                 "- FAILING: no test command found: add one",
                                 "- newest run with a result:",
                                 "- passed 3893 · failed 0 · skipped 8",
                                 "- newer fast run (not the full run's result): 12 passed, 0 failed, 0 skipped"]
    assert nfail == 1

def test_an_incident_context_of_180_characters_shows_whole(tmp_path):
    ctx = "c" * 180
    items = pt_review.incident_items([{"file": "a.py", "line": 1, "kind": "exception", "resolution": "open", "context": ctx}])
    assert f"- [exception/open] {ctx}" in items[0].body


# ---- #2013: packet full verdict selection, superseded labels, completion orders, and isolation ----
def _packet_sec4(root: Path, *extra: str) -> str:
    (root / "plan.md").write_text("# p\n\n### T1 thing · Complexity 1\n**Owns:** src/a.py\n\n## Review Focus\n- none\n", encoding="utf-8")
    out = root / "packet.md"
    r = subprocess.run([sys.executable, str(ENTRY), "pt_review", "packet", "--plan", str(root / "plan.md"),
                        "--root", str(root), "--out", str(out), "--wait-timeout", "1", *extra],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return out.read_text(encoding="utf-8").split("## 4. Test summary\n", 1)[1].split("\n## 5.", 1)[0]


def test_2013_bg_full_error_then_fg_full_pass_shows_pass_and_superseded(tmp_path):
    sl = tmp_path / ".superlite"
    sl.mkdir()
    bg = sl / "test-summary-20261212T100000-1-abcdef.json"
    bg_log = bg.with_suffix(".log")
    bg_log.write_text("diagnostic log\n", encoding="utf-8")
    write_packet_full_run_593(bg, s("full", 100.0, 0, 1, 0, error="no tests ran", failures=["no tests ran"]))
    write_packet_full_run_593(sl / "test-summary.latest", {"id": "20261212T100000-1-abcdef", "summary": str(bg), "started": 100.0, "mode": "full"})
    fg = s("full", 200.0, 22, 0, 0)
    write_packet_full_run_593(sl / "test-summary.json", fg)
    write_packet_full_run_593(sl / "test-summary-full.json", fg)
    sec = _packet_sec4(tmp_path)
    assert "- passed 22 · failed 0 · skipped 0" in sec
    assert "- FAILING:" not in sec
    assert "- superseded earlier full run: 0 passed, 1 failed, 0 skipped; error: no tests ran" in sec
    assert bg.is_file() and bg_log.is_file()


def test_2013_fg_pass_then_newer_bg_full_error_and_later_fast_pass(tmp_path):
    sl = tmp_path / ".superlite"
    sl.mkdir()
    fg_pass = s("full", 100.0, 22, 0, 0)
    write_packet_full_run_593(sl / "test-summary-full.json", fg_pass)
    bg_err = sl / "test-summary-20261212T100500-1-fedcba.json"
    write_packet_full_run_593(bg_err, s("full", 200.0, 0, 1, 0, error="no tests ran", failures=["no tests ran"]))
    write_packet_full_run_593(sl / "test-summary.json", s("fast", 300.0, 5, 0, 0))
    sec = _packet_sec4(tmp_path)
    assert "- FAILING: no tests ran" in sec
    assert "- newer fast run (not the full run's result): 5 passed, 0 failed, 0 skipped" in sec
    assert "- superseded earlier full run: 22 passed, 0 failed, 0 skipped" in sec
    # Full error + newer fast error keeps full error as sole FAILING and nfail=1 (D.3 footnote)
    write_packet_full_run_593(sl / "test-summary.json", s("fast", 350.0, 0, 1, 0, error="fast boom"))
    runs = pt_review.run_summaries(sl / "test-summary.json")
    text, nfail = pt_review.read_test_summary(sl / "test-summary.json", runs=runs)
    assert nfail == 1 and "- FAILING: no tests ran" in text and "- FAILING: fast boom" not in text
    assert "error: fast boom" in text


def test_2013_full_test_failures_plus_newer_fast_error_and_pass(tmp_path):
    sl = tmp_path / ".superlite"
    sl.mkdir()
    fg_fail = s("full", 200.0, 10, 2, 0, failures=["tests/a.py::test_1: bad", "tests/a.py::test_2: bad"])
    write_packet_full_run_593(sl / "test-summary-full.json", fg_fail)
    write_packet_full_run_593(sl / "test-summary.json", s("fast", 250.0, 1, 0, 0))
    text, nfail = pt_review.read_test_summary(sl / "test-summary.json", runs=pt_review.run_summaries(sl / "test-summary.json"))
    assert nfail == 2 and "- newer fast run (not the full run's result): 1 passed, 0 failed, 0 skipped" in text
    # Newer fast error at primary path triggers D.2 header with nfail = full nfail + 1
    write_packet_full_run_593(sl / "test-summary.json", s("fast", 300.0, 0, 1, 0, error="no test command found"))
    text2, nfail2 = pt_review.read_test_summary(sl / "test-summary.json", runs=pt_review.run_summaries(sl / "test-summary.json"))
    assert nfail2 == 3 and "- FAILING: no test command found" in text2 and "- newest run with a result:" in text2


def test_2013_mixed_timed_and_untimed_direct_mtime_comparison(tmp_path):
    sl = tmp_path / ".superlite"
    sl.mkdir()
    # Older-started full has newest mtime (30), untimed primary fast error has mtime 20, latest full pass has mtime 10
    old_full = sl / "test-summary-20261212T100000-1-aaaaaa.json"
    write_packet_full_run_593(old_full, s("full", 100.0, 1, 0, 0))
    latest_pass = sl / "test-summary-full.json"
    write_packet_full_run_593(latest_pass, s("full", 200.0, 22, 0, 0))
    fast_err = sl / "test-summary.json"
    write_packet_full_run_593(fast_err, {"mode": "fast", "passed": 0, "failed": 1, "skipped": 0, "error": "fast untimed err", "failures": ["fast untimed err"]})
    os.utime(latest_pass, (1010, 1010))
    os.utime(fast_err, (1020, 1020))
    os.utime(old_full, (1030, 1030))
    sec = _packet_sec4(tmp_path)
    assert "- FAILING: fast untimed err" in sec and "- passed 22 · failed 0 · skipped 0" in sec
    # When untimed fast error has older mtime (5 < 10), it does not trigger D.2 header
    os.utime(fast_err, (1005, 1005))
    sec2 = _packet_sec4(tmp_path)
    assert "- FAILING: fast untimed err" not in sec2 and "- passed 22 · failed 0 · skipped 0" in sec2


def test_2013_legacy_exact_tie_prefers_failure_and_legacy_fast_coverage_kept(tmp_path):
    sl = tmp_path / ".superlite"
    sl.mkdir()
    # Equal started & equal mtime legacy error in test-summary-full-error.json vs legacy pass in test-summary-full.json
    p_pass = sl / "test-summary-full.json"
    p_err = sl / "test-summary-full-error.json"
    write_packet_full_run_593(p_pass, s("full", 100, 22, 0, 0))  # integer-stamped legacy summary
    write_packet_full_run_593(p_err, s("full", 100, 0, 1, 0, error="no tests ran", failures=["no tests ran"]))
    os.utime(p_pass, (2000, 2000))
    os.utime(p_err, (2000, 2000))
    write_packet_full_run_593(sl / "test-summary.json", s("fast", 300.0, 1, 0, 0))
    sec = _packet_sec4(tmp_path)
    assert "- FAILING: no tests ran" in sec and "- superseded earlier full run: 22 passed, 0 failed, 0 skipped" in sec
    # Two legacy fast runs with equal started and counts but different file coverage stay distinct for stale_in_run
    sl2 = tmp_path / "cov"
    sl2.mkdir()
    f1 = sl2 / "test-summary-a.json"
    f2 = sl2 / "test-summary-b.json"
    write_packet_full_run_593(f1, {"mode": "fast", "started": 100, "passed": 1, "failed": 0, "skipped": 0, "files": {"tests/test_a.py": [1, 0]}, "failures": []})
    write_packet_full_run_593(f2, {"mode": "fast", "started": 100, "passed": 1, "failed": 0, "skipped": 0, "files": {"tests/test_b.py": [1, 0]}, "failures": []})
    runs = pt_review.run_summaries(sl2 / "test-summary.json")
    assert len(runs) == 2
    assert pt_review.stale_in_run({"kind": "test-failure", "file": "tests/test_a.py", "context": "test_1 failed", "epoch": 50}, runs)
    assert pt_review.stale_in_run({"kind": "test-failure", "file": "tests/test_b.py", "context": "test_2 failed", "epoch": 50}, runs)


def test_2013_exclusions_and_run_directory_isolation(tmp_path):
    (tmp_path / "tests").mkdir()
    tx = tmp_path / "tests" / "x.py"
    tx.write_text("def test_z():\n    assert False\n", encoding="utf-8")
    os.utime(tx, (50, 50))
    run_a, run_b = tmp_path / "run_a", tmp_path / "run_b"
    run_a.mkdir()
    run_b.mkdir()
    write_packet_full_run_593(run_a / "test-summary-full.json", s("full", 500.0, 99, 0, 0))
    # Out-of-directory pointer target in run_b pointing at run_a must be ignored
    write_packet_full_run_593(run_b / "test-summary.latest", {"id": "ext", "summary": str(run_a / "test-summary-full.json"), "started": 500.0, "mode": "full"})
    write_packet_full_run_593(run_b / "test-summary.json", s("full", 100.0, 4, 1, 0, failures=["tests/x.py::test_z: fail"]))
    # --env and killed runs are excluded from applicable full verdicts
    write_packet_full_run_593(run_b / "test-summary-env.json", {"mode": "env", "env": ["FOO"], "started": 600.0, "passed": 50, "failed": 0, "skipped": 0})
    write_packet_full_run_593(run_b / "test-summary-killed.json", s("full", 650.0, 0, 1, 0, error="run_tests stopped by SIGTERM"))
    assert pt_review.newest_summary_path(run_b / "test-summary.json") == run_b / "test-summary.json"
    sec = _packet_sec4(tmp_path, "--tests", str(run_b / "test-summary.json"))
    assert "- passed 4 · failed 1 · skipped 0" in sec and "passed 99" not in sec and "passed 50" not in sec


# ---- test_packet_incidents_592
# Tests for pt_review packet: stale, ruled, gone and killed-run incidents are not open findings (#592).
_spec_packet_incidents_592 = importlib.util.spec_from_file_location("pt_review_592", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_packet_incidents_592 = importlib.util.module_from_spec(_spec_packet_incidents_592)

sys.modules["pt_review_592"] = pt_packet_incidents_592

_spec_packet_incidents_592.loader.exec_module(pt_packet_incidents_592)

PLAN_packet_incidents_592 = "# p\n\n### T1 thing · Complexity 1\n**Owns:** a.py\n\n## Review Focus\n- none\n"

NOW = time.time()

KILLED_packet_incidents_592 = "run_tests stopped by SIGTERM; its test processes were killed"

def git_packet_incidents_592(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout.strip()

@pytest.fixture()
def proj_packet_incidents_592(tmp_path: Path) -> Path:
    (tmp_path / ".superlite").mkdir()
    (tmp_path / "pkg" / "src").mkdir(parents=True)
    (tmp_path / "tests").mkdir()
    (tmp_path / "plan.md").write_text(PLAN_packet_incidents_592, encoding="utf-8")
    for f in ("a.py", "b.py", "pkg/src/a.py", "tests/test_m.py"):
        (tmp_path / f).write_text("X = 1\n", encoding="utf-8")
    git_packet_incidents_592(tmp_path, "init", "-q")
    git_packet_incidents_592(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "add", "-A", ":!.superlite")
    git_packet_incidents_592(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")
    return tmp_path

def log_packet_incidents_592(proj: Path, *entries: dict) -> None:
    (proj / ".superlite" / "incidents.jsonl").write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")

def summary(proj: Path, d: dict, name: str = "test-summary.json", age: float = 0) -> None:
    p = proj / ".superlite" / name
    p.write_text(json.dumps(d), encoding="utf-8")
    if age:
        os.utime(p, (NOW - age, NOW - age))

def packet_packet_incidents_592(proj: Path, base: str | None = None) -> str:
    cmd = [sys.executable, str(ENTRY), "pt_review", "packet", "--plan", str(proj / "plan.md"), "--root", str(proj),
           "--out", str(proj / "packet.md"), "--wait-timeout", "1"] + (["--base", base] if base else [])
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return (proj / "packet.md").read_text(encoding="utf-8")

def sec(t: str, n: int) -> str:
    return t.split(f"## {n}. ")[1].split("\n## ")[0]

def exc(file: str, line: int, **kw) -> dict:
    return {"file": file, "line": line, "kind": "exception", "agent": "package-reviewer", "resolution": "open",
            "context": "boom", "epoch": NOW - 100, **kw}

def nores(**kw) -> dict:
    return {"file": "-", "line": 0, "kind": "no-result", "agent": "run_tests", "task": "T1", "resolution": "open",
            "context": "no tests ran: x", "epoch": NOW - 100, **kw}

def later(**kw) -> dict:
    return {"passed": 4, "failed": 0, "skipped": 0, "mode": "fast", "task": "T1", "started": NOW - 50,
            "failures": [], "files": {"tests/test_m.py": [4, 0]}, **kw}

def test_norm_path_values(proj_packet_incidents_592):
    assert pt_packet_incidents_592.norm_path(proj_packet_incidents_592, f"{proj_packet_incidents_592}/pkg/src/a.py") == "pkg/src/a.py"
    assert pt_packet_incidents_592.norm_path(proj_packet_incidents_592, "pkg/pkg/src/a.py") == "pkg/src/a.py"
    assert pt_packet_incidents_592.norm_path(proj_packet_incidents_592, "-") == "-"
    assert pt_packet_incidents_592.norm_path(proj_packet_incidents_592, "./a.py") == "a.py"

def test_ruled_and_killed_values():
    assert pt_packet_incidents_592.ruled({"file": "a.py", "line": 3, "kind": "exception"}, ["a.py:3 is out of plan"]) is True
    assert pt_packet_incidents_592.ruled({"file": "a.py", "line": 3}, ["a.py:30 waits"]) is False
    assert pt_packet_incidents_592.ruled({"file": "tests/t.py", "line": 0, "kind": "test-failure", "context": "tests/t.py::test_x: boom"},
                    ["tests/t.py::test_x fails on main too"]) is True
    assert pt_packet_incidents_592.killed({"error": KILLED_packet_incidents_592}) is True
    assert pt_packet_incidents_592.killed({"error": "no test command found: ..."}) is False
    assert pt_packet_incidents_592.killed({"passed": 3}) is False

def test_doubled_package_path_resolved_once(proj_packet_incidents_592):
    log_packet_incidents_592(proj_packet_incidents_592, exc("pkg/pkg/src/a.py", 2))
    s1 = sec(packet_packet_incidents_592(proj_packet_incidents_592), 1)
    assert "pkg/src/a.py:2" in s1 and "pkg/pkg/" not in s1

def test_incident_on_deleted_file_left_out_and_named(proj_packet_incidents_592):
    log_packet_incidents_592(proj_packet_incidents_592, exc("tests/test_tmp.py", 4))
    t = packet_packet_incidents_592(proj_packet_incidents_592)
    assert "left out 1 incident(s) on files no longer on disk: tests/test_tmp.py" in sec(t, 1)
    assert "### [" not in sec(t, 1) and "FAST PATH" in t

def test_ledger_ruling_leaves_incident_out(proj_packet_incidents_592):
    log_packet_incidents_592(proj_packet_incidents_592, exc("a.py", 3))
    (proj_packet_incidents_592 / ".superlite" / "progress.md").write_text("- Ruling: a.py:3 is out of plan - pre-existing - none\n", encoding="utf-8")
    s1 = sec(packet_packet_incidents_592(proj_packet_incidents_592), 1)
    assert "left out 1 incident(s) a ledger Ruling: names" in s1 and "### [" not in s1
    (proj_packet_incidents_592 / ".superlite" / "progress.md").write_text("- Ruling: a.py:30 is out of plan - pre-existing - none\n", encoding="utf-8")
    assert "a.py:3 " in sec(packet_packet_incidents_592(proj_packet_incidents_592), 1)

@pytest.mark.parametrize("extra,gone", [({}, True), ({"task": "T2"}, False), ({"task": None, "mode": "full"}, True)])
def test_no_result_closed_by_later_task_run(proj_packet_incidents_592, extra, gone):
    log_packet_incidents_592(proj_packet_incidents_592, nores())
    d = later(**{k: v for k, v in extra.items() if v is not None})
    if extra.get("task", 1) is None:
        d.pop("task")
    summary(proj_packet_incidents_592, d)
    assert ("-:0" not in sec(packet_packet_incidents_592(proj_packet_incidents_592), 1)) is gone

def test_dash_failure_closed_by_later_green_task_run(proj_packet_incidents_592):
    e = nores(kind="test-failure", context="boom")
    log_packet_incidents_592(proj_packet_incidents_592, e)
    summary(proj_packet_incidents_592, later())
    assert "-:0" not in sec(packet_packet_incidents_592(proj_packet_incidents_592), 1)
    summary(proj_packet_incidents_592, later(failed=1, failures=["tests/test_m.py::test_x: boom"]))
    assert "-:0" in sec(packet_packet_incidents_592(proj_packet_incidents_592), 1)

def test_dash_entry_never_outdated(proj_packet_incidents_592):
    log_packet_incidents_592(proj_packet_incidents_592, nores(kind="test-failure", context="boom"))
    summary(proj_packet_incidents_592, {"passed": 0, "failed": 1, "skipped": 0, "mode": "fast", "started": NOW - 110,
                   "failures": ["tests/test_m.py::test_x: boom"], "files": {"tests/test_m.py": [0, 1]}})
    base = git_packet_incidents_592(proj_packet_incidents_592, "rev-parse", "HEAD")
    (proj_packet_incidents_592 / "a.py").write_text("X = 2\n", encoding="utf-8")
    assert "OUTDATED incident: -:0" not in sec(packet_packet_incidents_592(proj_packet_incidents_592, base), 4)

def test_run_tests_close_is_no_claimed_fix(proj_packet_incidents_592):
    o = {"file": "tests/test_m.py", "line": 0, "kind": "test-failure", "agent": "run_tests", "resolution": "open",
         "context": "tests/test_m.py::test_x: boom", "epoch": NOW - 100}
    log_packet_incidents_592(proj_packet_incidents_592, o, {**o, "resolution": "fixed", "context": "fixed: passed on a later run", "epoch": NOW - 10})
    base = git_packet_incidents_592(proj_packet_incidents_592, "rev-parse", "HEAD")
    (proj_packet_incidents_592 / "a.py").write_text("X = 2\n", encoding="utf-8")
    assert "claimed fixed by" not in packet_packet_incidents_592(proj_packet_incidents_592, base)

def test_claim_naming_changed_file_is_no_claimed_fix(proj_packet_incidents_592):
    base = git_packet_incidents_592(proj_packet_incidents_592, "rev-parse", "HEAD")
    (proj_packet_incidents_592 / "b.py").write_text("X = 2\n", encoding="utf-8")
    log_packet_incidents_592(proj_packet_incidents_592, exc("a.py", 3), exc("a.py", 3, resolution="fixed", context="fixed in b.py: moved the guard"))
    assert "claimed fixed by" not in packet_packet_incidents_592(proj_packet_incidents_592, base)
    log_packet_incidents_592(proj_packet_incidents_592, exc("a.py", 3), exc("a.py", 3, resolution="fixed", context="fixed"))
    assert "a.py:3  claimed fixed by package-reviewer, file unchanged since base" in packet_packet_incidents_592(proj_packet_incidents_592, base)

def test_killed_run_shows_no_result(proj_packet_incidents_592):
    summary(proj_packet_incidents_592, {"passed": 0, "failed": 1, "skipped": 0, "mode": "fast", "error": KILLED_packet_incidents_592, "failures": [KILLED_packet_incidents_592], "files": {}})
    t = packet_packet_incidents_592(proj_packet_incidents_592)
    assert sec(t, 4).split("\n", 1)[1].startswith("- killed run, no result: run_tests stopped by SIGTERM")
    assert "FAILING" not in sec(t, 4) and "FAST PATH" in t

def test_error_summary_shows_newest_result_run(proj_packet_incidents_592):
    summary(proj_packet_incidents_592, {"passed": 0, "failed": 1, "skipped": 0, "mode": "fast",
                   "error": "no test command found: add one", "failures": ["no test command found: add one"], "files": {}}, age=100)
    summary(proj_packet_incidents_592, {"passed": 5, "failed": 1, "mode": "full", "failures": ["tests/test_m.py::test_y: boom"],
                   "files": {"tests/test_m.py": [5, 1]}, "started": NOW - 50}, "test-summary-b2.json", age=200)
    os.utime(proj_packet_incidents_592 / "tests" / "test_m.py", (NOW - 500, NOW - 500))
    t = packet_packet_incidents_592(proj_packet_incidents_592)
    s4 = sec(t, 4)
    assert "- run without a result: no test command found" in s4
    assert "- newest run with a result:" in s4
    assert "- FAILING: tests/test_m.py::test_y: boom" in s4
    assert "failing tests 2" in t

def packet_args(proj: Path, *extra: str) -> str:
    cmd = [sys.executable, str(ENTRY), "pt_review", "packet", "--plan", str(proj / "plan.md"), "--root", str(proj),
           "--out", str(proj / "packet.md"), "--wait-timeout", "1", *extra]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return (proj / "packet.md").read_text(encoding="utf-8")

def test_open_incident_survives_oversized_diff_stat(proj_packet_incidents_592):
    base = git_packet_incidents_592(proj_packet_incidents_592, "rev-parse", "HEAD")
    for i in range(300):
        (proj_packet_incidents_592 / f"gen_module_with_a_long_name_{i}.py").write_text("X = 1\n", encoding="utf-8")
    git_packet_incidents_592(proj_packet_incidents_592, "-c", "user.name=t", "-c", "user.email=t@t", "add", "-A", ":!.superlite")
    git_packet_incidents_592(proj_packet_incidents_592, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "many")
    log_packet_incidents_592(proj_packet_incidents_592, exc("a.py", 1))
    t = packet_args(proj_packet_incidents_592, "--base", base, "--max-tokens", "500")
    assert "a.py:1" in sec(t, 1)
    assert "omitted to stay within the size cap" not in sec(t, 1)

def test_n_token_in_diff_is_not_replaced(proj_packet_incidents_592):
    base = git_packet_incidents_592(proj_packet_incidents_592, "rev-parse", "HEAD")
    (proj_packet_incidents_592 / "a.py").write_text("X = 1\nMARK = '@@N@@'\n", encoding="utf-8")
    log_packet_incidents_592(proj_packet_incidents_592, exc("a.py", 2))
    t = packet_args(proj_packet_incidents_592, "--base", base)
    assert "MARK = '@@N@@'" in t
    assert t.count("@@N@@") >= 1
    assert "This packet has " in t and "@@N@@ lines" not in t

def test_incident_on_directory_stays_listed(proj_packet_incidents_592):
    log_packet_incidents_592(proj_packet_incidents_592, exc("pkg", 1))
    t = packet_packet_incidents_592(proj_packet_incidents_592)
    assert "no longer on disk" not in sec(t, 1) and "pkg:1" in sec(t, 1) and "FAST PATH" not in t

def test_incident_on_subpackage_relative_path_is_rewritten(proj_packet_incidents_592):
    base = git_packet_incidents_592(proj_packet_incidents_592, "rev-parse", "HEAD")
    (proj_packet_incidents_592 / "packages" / "app" / "src").mkdir(parents=True)
    (proj_packet_incidents_592 / "packages" / "app" / "src" / "x.py").write_text("X = 1\n", encoding="utf-8")
    log_packet_incidents_592(proj_packet_incidents_592, exc("src/x.py", 1))
    s1 = sec(packet_args(proj_packet_incidents_592, "--base", base), 1)
    assert "packages/app/src/x.py:1" in s1 and "no longer on disk" not in s1

def test_verified_entry_on_gone_file_still_covers_category(proj_packet_incidents_592):
    (proj_packet_incidents_592 / "plan.md").write_text(PLAN_packet_incidents_592.replace("- none", "- pkg: security"), encoding="utf-8")
    log_packet_incidents_592(proj_packet_incidents_592, {"file": "pkg/gone.py", "line": 1, "kind": "verified", "agent": "package-reviewer", "resolution": "fixed",
               "category": "security", "context": "security checked", "epoch": NOW - 100})
    t = packet_packet_incidents_592(proj_packet_incidents_592)
    assert "no longer on disk" not in sec(t, 1) and "FAST PATH" in t

def test_ledger_ruling_line_names_left_out_incidents(proj_packet_incidents_592):
    log_packet_incidents_592(proj_packet_incidents_592, exc("a.py", 3), exc("b.py", 4))
    (proj_packet_incidents_592 / ".superlite" / "progress.md").write_text(
        "- Ruling: a.py:3 still open\n- Ruling: b.py:4 out of plan\n", encoding="utf-8")
    assert "left out 2 incident(s) a ledger Ruling: names: a.py:3, b.py:4" in sec(packet_packet_incidents_592(proj_packet_incidents_592), 1)

def test_end_line_count_ignores_form_feed(proj_packet_incidents_592):
    log_packet_incidents_592(proj_packet_incidents_592, exc("a.py", 1, context="boom\fhere"))
    t = packet_packet_incidents_592(proj_packet_incidents_592)
    n = int(t.rsplit("End of packet (", 1)[1].split(" lines", 1)[0])
    assert "\f" in t and n == t.count("\n")

def test_incident_on_file_this_run_deleted_stays_open(proj_packet_incidents_592):
    base = git_packet_incidents_592(proj_packet_incidents_592, "rev-parse", "HEAD")
    git_packet_incidents_592(proj_packet_incidents_592, "rm", "-q", "a.py")
    git_packet_incidents_592(proj_packet_incidents_592, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "rm")
    log_packet_incidents_592(proj_packet_incidents_592, exc("a.py", 1))
    t = packet_args(proj_packet_incidents_592, "--base", base)
    assert "a.py:1" in sec(t, 1) and "FAST PATH" not in t

def test_n_token_in_spec_and_previous_is_not_replaced(proj_packet_incidents_592):
    spec = proj_packet_incidents_592 / "spec.md"
    spec.write_text("# s\n\nKeep @@N@@ literal in spec.\n\n## Review Focus\n- none\n", encoding="utf-8")
    prev = proj_packet_incidents_592 / "prev.md"
    prev.write_text("round one said @@N@@ here\n", encoding="utf-8")
    cmd = [sys.executable, str(ENTRY), "pt_review", "packet", "--inline", "--spec", str(spec), "--previous", str(prev),
           "--root", str(proj_packet_incidents_592), "--out", str(proj_packet_incidents_592 / "packet.md"), "--wait-timeout", "1"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    t = (proj_packet_incidents_592 / "packet.md").read_text(encoding="utf-8")
    assert "Keep @@N@@ literal in spec." in t and "round one said @@N@@ here" in t
    assert "This packet has " in t and "@@N@@ lines" not in t


# ---- test_packet_long_added_lines_1248
# The review packet keeps an added line, and a -/+ pair's changed span, whole up to 2000 chars (#1248).
clip = pt_review.clip_diff_lines

mark = pt_review.cut_mark

REST = " [+{n} chars; read the file for the rest]"

def test_added_line_of_560_chars_is_whole():
    ln = "+" + "w" * 559
    assert clip([ln]) == [ln]
    assert clip([ln])[0] is ln

def test_added_line_at_the_cap_is_whole():
    ln = "+" + "w" * 1999
    assert clip([ln])[0] is ln

def test_added_line_over_the_cap_keeps_2000():
    assert clip(["+" + "w" * 2000]) == ["+" + "w" * 1999 + REST.format(n=1)]

def test_removed_and_context_lines_keep_400():
    assert clip(["-" + "r" * 559]) == ["-" + "r" * 399 + REST.format(n=160)]
    assert clip([" " + "c" * 559]) == [" " + "c" * 399 + REST.format(n=160)]

def test_pair_span_of_610_is_whole():
    head, tail = "h" * 50, "t" * 50
    old = "-" + head + "A" * 300 + "OLD" + "B" * 307 + tail
    new = "+" + head + "C" * 300 + "NEW" + "D" * 307 + tail
    a, b = clip([old, new])
    assert "A" * 300 + "OLD" + "B" * 307 in a
    assert "C" * 300 + "NEW" + "D" * 307 in b
    assert "chars cut" not in a and "chars cut" not in b
    assert a.endswith(" [line of 710 chars, changed at col 51]")
    assert b.endswith(" [line of 710 chars, changed at col 51]")

def test_pair_span_over_2000_keeps_first_and_last_1000():
    head, tail = "h" * 50, "t" * 50
    old = "-" + head + "A" * 1245 + "OLD" + "B" * 1252 + tail
    new = "+" + head + "C" * 1245 + "NEW" + "D" * 1252 + tail
    a, b = clip([old, new])
    note = " [line of 2600 chars, changed at col 51; read the file for the rest]"
    assert b == "+" + head + "C" * 1000 + mark(500) + "D" * 1000 + tail + note
    assert a == "-" + head + "A" * 1000 + mark(500) + "B" * 1000 + tail + note

def test_lone_added_line_beside_a_pair():
    lines = ["-" + "o" * 500, "+" + "o" * 500 + "X", "+" + "z" * 900]
    assert clip(lines)[2] is lines[2]

def test_packet_shows_a_new_560_char_doc_line_whole(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

    def git(*a):
        subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                       check=True, capture_output=True, env=env)
    git("init", "-q")
    (tmp_path / "doc.md").write_text("# t\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "base")
    base = subprocess.run(["git", "-C", str(tmp_path), "rev-parse", "HEAD"], capture_output=True, text=True,
                          check=True, env=env).stdout.strip()
    (tmp_path / "doc.md").write_text("# t\n" + "word " * 112 + "\n", encoding="utf-8")
    sec = pt_review.source_excerpts(tmp_path, base, ["doc.md"])
    assert ("+" + "word " * 112) in sec
    assert "read the file for the rest" not in sec


# ---- test_packet_long_lines_914
# Review packet clips very long diff lines (#914).
def test_short_lines_unchanged():
    lines = ["+a", " b", "-c"]
    out = clip(lines)
    assert out == ["+a", " b", "-c"]
    assert all(a is b for a, b in zip(out, lines))

def test_pair_shows_the_changed_word():
    pre, post = "a" * 7000, "b" * 7997
    old, new = "-" + pre + "old" + post, "+" + pre + "new" + post
    assert len(old) == 15001
    a, b = clip([old, new])
    note = " [line of 15000 chars, changed at col 7001; read the file for the rest]"
    assert len(a) < 800 and len(b) < 800
    assert "old" in a and "new" in b and "new" not in a and "old" not in b
    assert a.endswith(note) and b.endswith(note)

def test_pair_of_different_lengths():
    a, b = clip(["-" + "x" * 500, "+" + "x" * 500 + "tail"])
    assert "changed at col 501" in a and "changed at col 501" in b
    assert "tail" in b

def test_lone_long_line_keeps_its_head():
    assert clip(["+" + "y" * 3000]) == ["+" + "y" * 1999 + " [+1001 chars; read the file for the rest]"]

def test_headers_never_clipped():
    h = "+++ b/" + "p" * 600
    d = "--- a/" + "p" * 600
    assert clip([d, h]) == [d, h]
    assert clip(["@@ " + "z" * 600]) == ["@@ " + "z" * 600]

def test_excerpts_use_clipped_lines(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

    def git(*a):
        subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                       check=True, capture_output=True, env=env)
    git("init", "-q")
    (tmp_path / "t.txt").write_text("| " + "a" * 7000 + " old " + "b" * 8000 + "\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "base")
    base = subprocess.run(["git", "-C", str(tmp_path), "rev-parse", "HEAD"], capture_output=True, text=True,
                          check=True, env=env).stdout.strip()
    (tmp_path / "t.txt").write_text("| " + "a" * 7000 + " new " + "b" * 8000 + "\n", encoding="utf-8")
    sec = pt_review.source_excerpts(tmp_path, base, ["t.txt"])
    assert len(sec) < 2500 and "read the file for the rest" in sec
    need = pt_review.excerpt_need(pt_review.changed_diffs(tmp_path, base, ["t.txt"])[1])
    assert need < 2500


# ---- test_packet_outdated_366
# Tests for pt_review packet: a run whose code changed afterwards is outdated, not open (#366).
_spec_packet_outdated_366 = importlib.util.spec_from_file_location("pt_review_outdated", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_packet_outdated_366 = importlib.util.module_from_spec(_spec_packet_outdated_366)

sys.modules["pt_review_outdated"] = pt_packet_outdated_366

_spec_packet_outdated_366.loader.exec_module(pt_packet_outdated_366)

PLAN_packet_outdated_366 = "# p\n\n### T1 thing · Complexity 1\n**Owns:** src/mod.py\n\n## Review Focus\n- none\n"

FAIL = "tests/test_mod.py::test_x: AssertionError"

def git_packet_outdated_366(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout.strip()

@pytest.fixture()
def proj_packet_outdated_366(tmp_path: Path) -> Path:
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / ".superlite").mkdir()
    (tmp_path / "plan.md").write_text(PLAN_packet_outdated_366, encoding="utf-8")
    (tmp_path / "src" / "mod.py").write_text("X = 1\n", encoding="utf-8")
    (tmp_path / "src" / "other.py").write_text("Y = 1\n", encoding="utf-8")
    (tmp_path / "tests" / "test_mod.py").write_text("import mod\n\n\ndef test_x():\n    assert mod.X == 2\n", encoding="utf-8")
    git_packet_outdated_366(tmp_path, "init", "-q")
    git_packet_outdated_366(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "add", "-A", ":!.superlite")
    git_packet_outdated_366(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")
    return tmp_path

def setup_packet_outdated_366(proj: Path, mtimes: dict[str, float], agent: str = "run_tests", change: tuple[str, ...] = ("src/mod.py",)) -> str:
    base = git_packet_outdated_366(proj, "rev-parse", "HEAD")
    for f in change:
        p = proj / f
        p.write_text(p.read_text(encoding="utf-8") + "# changed\n", encoding="utf-8")
    for f, t in mtimes.items():
        os.utime(proj / f, (t, t))
    inc = {"file": "tests/test_mod.py", "line": 3, "context": "test_x: AssertionError", "agent": agent,
           "kind": "test-failure", "resolution": "open", "epoch": NOW - 100}
    (proj / ".superlite" / "incidents.jsonl").write_text(json.dumps(inc) + "\n", encoding="utf-8")
    summ = {"passed": 0, "failed": 1, "skipped": 0, "mode": "fast", "started": NOW - 110, "failures": [FAIL],
            "skipped_tests": [], "files": {"tests/test_mod.py": [0, 1]}}
    (proj / ".superlite" / "test-summary.json").write_text(json.dumps(summ), encoding="utf-8")
    return base

def packet_packet_outdated_366(proj: Path, base: str | None) -> str:
    cmd = [sys.executable, str(ENTRY), "pt_review", "packet", "--plan", str(proj / "plan.md"), "--root", str(proj),
           "--out", str(proj / "packet.md")] + (["--base", base] if base else [])
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return (proj / "packet.md").read_text(encoding="utf-8")

OLD_packet_outdated_366 = {"tests/test_mod.py": NOW - 200}

def test_redstep_incident_is_outdated(proj_packet_outdated_366):
    base = setup_packet_outdated_366(proj_packet_outdated_366, {**OLD_packet_outdated_366, "src/mod.py": NOW - 50})
    t = packet_packet_outdated_366(proj_packet_outdated_366, base)
    assert "FAST PATH" in t
    assert "- none" in sec(t, 1) and "moved 1 outdated test-failure incident(s) to section 4" in sec(t, 1)
    s4 = sec(t, 4)
    assert "- passed 0 · failed 1 (1 outdated) · skipped 0" in s4
    assert f"- OUTDATED: {FAIL} (src/mod.py changed after this run; the full suite decides)" in s4
    assert "- OUTDATED incident: tests/test_mod.py:3 test_x: AssertionError (src/mod.py changed after it)" in s4
    assert "FAILING" not in s4

def test_outdated_incident_not_counted_as_stale(proj_packet_outdated_366):
    base = setup_packet_outdated_366(proj_packet_outdated_366, {**OLD_packet_outdated_366, "src/mod.py": NOW - 50})
    assert "dropped" not in sec(packet_packet_outdated_366(proj_packet_outdated_366, base), 1)

def test_failure_after_last_change_stays_open(proj_packet_outdated_366):
    base = setup_packet_outdated_366(proj_packet_outdated_366, {**OLD_packet_outdated_366, "src/mod.py": NOW - 200})
    t = packet_packet_outdated_366(proj_packet_outdated_366, base)
    assert "failing tests 1" in t and "tests/test_mod.py" in sec(t, 1)
    assert "OUTDATED" not in t

def test_unrelated_change_keeps_failure_open(proj_packet_outdated_366):
    base = setup_packet_outdated_366(proj_packet_outdated_366, {**OLD_packet_outdated_366, "src/mod.py": NOW - 200, "src/other.py": NOW - 50}, change=("src/mod.py", "src/other.py"))
    t = packet_packet_outdated_366(proj_packet_outdated_366, base)
    assert "failing tests 1" in t and "OUTDATED" not in t

def test_edited_test_file_makes_failure_outdated(proj_packet_outdated_366):
    base = setup_packet_outdated_366(proj_packet_outdated_366, {"tests/test_mod.py": NOW - 50, "src/mod.py": NOW - 200})
    t = packet_packet_outdated_366(proj_packet_outdated_366, base)
    assert "(tests/test_mod.py changed after this run" in sec(t, 4)
    assert "FAST PATH" in t

def test_agent_logged_failure_never_outdated(proj_packet_outdated_366):
    base = setup_packet_outdated_366(proj_packet_outdated_366, {**OLD_packet_outdated_366, "src/mod.py": NOW - 50}, agent="T1")
    t = packet_packet_outdated_366(proj_packet_outdated_366, base)
    assert "test_x: AssertionError" in sec(t, 1) and "moved" not in sec(t, 1)
    assert "FAST PATH" not in t

def test_no_base_checks_only_test_file(proj_packet_outdated_366):
    setup_packet_outdated_366(proj_packet_outdated_366, {**OLD_packet_outdated_366, "src/mod.py": NOW - 50})
    t = packet_packet_outdated_366(proj_packet_outdated_366, None)
    assert "OUTDATED" not in t and "failing tests 1" in t

def test_summary_without_started_never_outdated(proj_packet_outdated_366):
    base = setup_packet_outdated_366(proj_packet_outdated_366, {**OLD_packet_outdated_366, "src/mod.py": NOW - 50})
    p = proj_packet_outdated_366 / ".superlite" / "test-summary.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    del d["started"]
    p.write_text(json.dumps(d), encoding="utf-8")
    t = packet_packet_outdated_366(proj_packet_outdated_366, base)
    assert "FAILING: " + FAIL in sec(t, 4)

def test_test_inputs_values(proj_packet_outdated_366):
    changed = {"src/mod.py", "src/other.py", "tests/conftest.py"}
    (proj_packet_outdated_366 / "tests" / "conftest.py").write_text("", encoding="utf-8")
    assert pt_packet_outdated_366.test_inputs(proj_packet_outdated_366, "tests/test_mod.py", changed) == ["tests/test_mod.py", "src/mod.py", "tests/conftest.py"]
    assert pt_packet_outdated_366.test_inputs(proj_packet_outdated_366, "tests/test_mod.py", None) == ["tests/test_mod.py"]
    assert pt_packet_outdated_366.test_inputs(proj_packet_outdated_366, "tests/missing.py", changed) == ["tests/missing.py"]

def test_test_inputs_dotted_prefix(proj_packet_outdated_366):
    (proj_packet_outdated_366 / "tests" / "test_pkg.py").write_text("from pkg.sub import thing\n", encoding="utf-8")
    (proj_packet_outdated_366 / "src" / "pkg").mkdir()
    (proj_packet_outdated_366 / "src" / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (proj_packet_outdated_366 / "src" / "pkg" / "sub.py").write_text("", encoding="utf-8")
    got = pt_packet_outdated_366.test_inputs(proj_packet_outdated_366, "tests/test_pkg.py", {"src/pkg/__init__.py", "src/pkg/sub.py", "src/other.py"})
    assert got == ["tests/test_pkg.py", "src/pkg/__init__.py", "src/pkg/sub.py"]

def test_changed_after_values(proj_packet_outdated_366):
    for f in ("tests/test_mod.py", "src/mod.py"):
        os.utime(proj_packet_outdated_366 / f, (900, 900))
    os.utime(proj_packet_outdated_366 / "src" / "mod.py", (1100, 1100))
    assert pt_packet_outdated_366.changed_after(proj_packet_outdated_366, ["tests/test_mod.py", "src/mod.py"], 1000.0) == "src/mod.py"
    assert pt_packet_outdated_366.changed_after(proj_packet_outdated_366, ["tests/test_mod.py"], 1000.0) is None
    assert pt_packet_outdated_366.changed_after(proj_packet_outdated_366, ["tests/test_mod.py", "gone.py"], 1000.0) == "gone.py"


# ---- test_packet_plan_pass_b505
# Packet fixes from the B505 plan pass: seen_failing rows, the --since range, its cap, the fast path and the reviewed head (#1570, #1621).
SD = Path(__file__).resolve().parent.parent.parent / "skills" / "subagent-driven-development" / "scripts"

SPEC_packet_plan_pass_b505 = "# Spec\n\nDoubles z.\n\n## Review Focus\n\n- a: numeric\n"

PLAN_packet_plan_pass_b505 = "# p\n\n### T1 thing · Complexity 1\n**Owns:** a.py\n\n## Review Focus\n- none\n"

def git_packet_plan_pass_b505(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()

def commit(repo: Path, files: dict[str, str], msg: str) -> str:
    for name, body in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(body, encoding="utf-8")
    git_packet_plan_pass_b505(repo, "add", "-A")
    git_packet_plan_pass_b505(repo, "commit", "-qm", msg)
    return git_packet_plan_pass_b505(repo, "rev-parse", "HEAD")

@pytest.fixture()
def repo_packet_plan_pass_b505(tmp_path: Path) -> Path:
    git_packet_plan_pass_b505(tmp_path, "init", "-q")
    git_packet_plan_pass_b505(tmp_path, "config", "user.name", "T")
    git_packet_plan_pass_b505(tmp_path, "config", "user.email", "t@example.com")
    git_packet_plan_pass_b505(tmp_path, "config", "commit.gpgsign", "false")
    (tmp_path / ".gitignore").write_text("out.md\nspec.md\nplan.md\nlog.txt\nreview-since.diff\n.superlite/\n", encoding="utf-8")
    (tmp_path / "spec.md").write_text(SPEC_packet_plan_pass_b505, encoding="utf-8")
    (tmp_path / "plan.md").write_text(PLAN_packet_plan_pass_b505, encoding="utf-8")
    (tmp_path / ".superlite").mkdir()
    commit(tmp_path, {"a.py": "x = 1\n"}, "A")
    return tmp_path

def run_packet_plan_pass_b505(repo: Path, mode: str, *extra: str) -> subprocess.CompletedProcess:
    base = git_packet_plan_pass_b505(repo, "rev-list", "--max-parents=0", "HEAD")
    head = ["--inline", "--spec", str(repo / "spec.md")] if mode == "inline" else ["--plan", str(repo / "plan.md")]
    r = subprocess.run([sys.executable, str(ENTRY), "pt_review", "packet", *head, "--root", str(repo), "--out", str(repo / "out.md"),
                        "--wait-timeout", "1", "--base", base, *extra], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    return r

def packet_packet_plan_pass_b505(repo: Path, mode: str, *extra: str) -> str:
    run_packet_plan_pass_b505(repo, mode, *extra)
    return (repo / "out.md").read_text(encoding="utf-8")

def section_packet_plan_pass_b505(text: str, title: str) -> str:
    i = text.index(title)
    j = text.find("\n## ", i + len(title))
    return text[i: j if j != -1 else len(text)]

def test_seen_failing_reads_run_tests_rows():
    rows = [{"file": "tests/t.py", "line": 3, "context": "tests/t.py::test_a: assert 1 == 2", "kind": "test-failure", "agent": "run_tests", "resolution": "open"},
            {"file": "tests/t.py", "line": 3, "context": "fixed: passed on a later run", "kind": "test-failure", "agent": "run_tests", "resolution": "fixed"}]
    assert pt_review.seen_failing(rows) == ["tests/t.py::test_a"]

def test_since_shows_edits_after_a_checkpoint(repo_packet_plan_pass_b505):
    b = commit(repo_packet_plan_pass_b505, {"a.py": "x = 1\nSECOND = 2\n"}, "B")
    c = commit(repo_packet_plan_pass_b505, {"a.py": "x = 1\nSECOND = 2\nTHIRD = 3\n"}, "C")
    (repo_packet_plan_pass_b505 / ".superlite" / "checkpoints.json").write_text(json.dumps({"head": b, "entries": [{"sha": c}]}), encoding="utf-8")
    (repo_packet_plan_pass_b505 / "a.py").write_text("x = 1\nSECOND = 2\nTHIRD = 3\nUNCOMMITTED_EDIT = 4\n", encoding="utf-8")
    text = packet_packet_plan_pass_b505(repo_packet_plan_pass_b505, "inline", "--since", b)
    assert "+UNCOMMITTED_EDIT = 4" in section_packet_plan_pass_b505(text, "## 0e. ")
    assert "+UNCOMMITTED_EDIT = 4" in (repo_packet_plan_pass_b505 / "review-since.diff").read_text(encoding="utf-8")

def test_since_section_caps_the_stat_too(repo_packet_plan_pass_b505):
    base = git_packet_plan_pass_b505(repo_packet_plan_pass_b505, "rev-parse", "HEAD")
    names = [f"dir/file_{i:04d}_with_a_long_padding_name.txt" for i in range(300)]
    commit(repo_packet_plan_pass_b505, {n: "y\n" for n in names}, "B")
    text = packet_packet_plan_pass_b505(repo_packet_plan_pass_b505, "inline", "--since", base)
    s = section_packet_plan_pass_b505(text, "## 0e. ")
    assert len(s) < 9000
    assert "## 4. Test summary" in text.split("## 0e. ")[1]
    diff = (repo_packet_plan_pass_b505 / "review-since.diff").read_text(encoding="utf-8")
    assert all(n in diff for n in names)

def test_text_log_withdraws_the_fast_path(repo_packet_plan_pass_b505):
    (repo_packet_plan_pass_b505 / "log.txt").write_text("1 passed\n", encoding="utf-8")
    text = packet_packet_plan_pass_b505(repo_packet_plan_pass_b505, "plan", "--tests", str(repo_packet_plan_pass_b505 / "log.txt"))
    assert text.splitlines()[0] == "# Review packet: REVIEW REQUIRED"
    assert "a --tests log the packet cannot check" in text.split("\n## ")[0]

def test_since_withdraws_the_fast_path(repo_packet_plan_pass_b505):
    text = packet_packet_plan_pass_b505(repo_packet_plan_pass_b505, "plan", "--since", git_packet_plan_pass_b505(repo_packet_plan_pass_b505, "rev-parse", "HEAD"))
    assert text.splitlines()[0] == "# Review packet: REVIEW REQUIRED"
    assert "a second pass (--since)" in text.split("\n## ")[0]

def test_packet_prints_the_reviewed_head(repo_packet_plan_pass_b505):
    head = git_packet_plan_pass_b505(repo_packet_plan_pass_b505, "rev-parse", "HEAD")
    out = run_packet_plan_pass_b505(repo_packet_plan_pass_b505, "plan").stdout
    assert f"reviewed head: {head}\n" in out
    assert "uncommitted changes" not in out
    (repo_packet_plan_pass_b505 / "a.py").write_text("x = 2\n", encoding="utf-8")
    out = run_packet_plan_pass_b505(repo_packet_plan_pass_b505, "plan").stdout
    assert f"reviewed head: {head} (the tree has uncommitted changes, which a later --since <sha> shows again)" in out


# ---- test_packet_render_490
# #490, #445: the review packet lists render screenshots; the final reviewer opens them.
ROOT_packet_render_490 = Path(__file__).resolve().parents[2]

LEAD_packet_render_490 = "Open each image with Read and judge the rendered UI against the spec and the Review Focus:"

def test_render_section_lists_images(tmp_path):
    d = tmp_path / ".superlite" / "render"
    d.mkdir(parents=True)
    for n in ("b.png", "a.jpg", "c.jpeg", "notes.txt"):
        (d / n).write_bytes(b"x")
    text = pt_review.render_section(tmp_path)
    lines = text.strip().splitlines()
    assert lines[0] == "## Render evidence"
    assert lines[1] == LEAD_packet_render_490
    assert lines[2:] == [f"- {(d / n).resolve().as_posix()}" for n in ("a.jpg", "b.png", "c.jpeg")]

def test_render_section_caps_at_20(tmp_path):
    d = tmp_path / ".superlite" / "render"
    d.mkdir(parents=True)
    for i in range(25):
        (d / f"s{i:02d}.png").write_bytes(b"x")
    lines = pt_review.render_section(tmp_path).strip().splitlines()
    assert len(lines) == 2 + 20 + 1 and lines[-1] == "- (+5 more not listed)"

def test_render_section_empty(tmp_path):
    assert pt_review.render_section(tmp_path) == ""
    (tmp_path / ".superlite" / "render").mkdir(parents=True)
    (tmp_path / ".superlite" / "render" / "x.txt").write_text("x")
    assert pt_review.render_section(tmp_path) == ""

def test_final_reviewer_names_render_and_import():
    text = (ROOT_packet_render_490 / "agents" / "final-reviewer.md").read_text(encoding="utf-8")
    for need in ("## Render evidence", "also on the fast path", "import-linter", "package.json"):
        assert need in text, need
    assert "SwiftPM target its `Package.swift` does not list) is not in the packet" not in text


# ---- test_packet_render_index_558
# #558: the packet's Render evidence reads .superlite/render/index.md and lists only the current images.
ROOT_packet_render_index_558 = Path(__file__).resolve().parents[2]

LEAD_packet_render_index_558 = "Open each image with Read and judge the rendered UI against the spec and the Review Focus:"

def shots(tmp_path, *names):
    d = tmp_path / ".superlite" / "render"
    d.mkdir(parents=True)
    for n in names:
        (d / n).write_bytes(b"x")
    return d

def p(d, n):
    return (d / n).resolve().as_posix()

def body(tmp_path):
    return pt_review.render_section(tmp_path).strip().splitlines()

def test_read_render_index_examples(tmp_path):
    (tmp_path / "index.md").write_text("# Shots\n- `b.png` - after fix\n1. a.png\n", encoding="utf-8")
    assert pt_review.read_render_index(tmp_path) == [("b.png", "after fix"), ("a.png", "")]
    assert pt_review.read_render_index(tmp_path / "nowhere") == []

def test_index_lists_only_named_images_in_index_order_with_captions(tmp_path):
    d = shots(tmp_path, "a-before.png", "b-after.png", "c-detail.jpg")
    (d / "index.md").write_text("# Current shots\n\nSome prose.\n- c-detail.jpg: settings sheet at 390pt\n"
                                "- `b-after.png` - login after the fix\n", encoding="utf-8")
    assert body(tmp_path) == ["## Render evidence", LEAD_packet_render_index_558,
                              f"- {p(d, 'c-detail.jpg')}: settings sheet at 390pt",
                              f"- {p(d, 'b-after.png')}: login after the fix",
                              "- (1 other image not named in index.md, not listed)"]

def test_index_entry_without_caption_and_duplicates(tmp_path):
    d = shots(tmp_path, "a.png", "b.png")
    (d / "index.md").write_text("a.png\n* a.png: second mention ignored\n1. b.png — dark mode\n", encoding="utf-8")
    assert body(tmp_path)[2:] == [f"- {p(d, 'a.png')}", f"- {p(d, 'b.png')}: dark mode"]

def test_index_name_with_spaces(tmp_path):
    d = shots(tmp_path, "Screen Shot 1.PNG", "old.png")
    (d / "index.md").write_text("+ Screen Shot 1.PNG: home tab\n", encoding="utf-8")
    assert body(tmp_path)[2:] == [f"- {p(d, 'Screen Shot 1.PNG')}: home tab",
                                  "- (1 other image not named in index.md, not listed)"]

def test_index_names_missing_file(tmp_path):
    d = shots(tmp_path, "a.png")
    (d / "index.md").write_text("- a.png: home\n- gone.png: deleted shot\n", encoding="utf-8")
    assert body(tmp_path)[2:] == [f"- {p(d, 'a.png')}: home", "- (index.md names files not found: gone.png)"]

def test_index_without_existing_image_falls_back_to_all(tmp_path):
    d = shots(tmp_path, "b.png", "a.png")
    (d / "index.md").write_text("Notes only, no file names here.\n- gone.png: old\n- sub/a.png: nested\n", encoding="utf-8")
    assert body(tmp_path)[2:] == [f"- {p(d, 'a.png')}", f"- {p(d, 'b.png')}",
                                  "- (index.md names files not found: gone.png)"]

def test_index_caps_at_20(tmp_path):
    names = [f"s{i:02d}.png" for i in range(23)]
    d = shots(tmp_path, *names, "old.png")
    (d / "index.md").write_text("".join(f"- {n}: shot {n}\n" for n in names), encoding="utf-8")
    lines = body(tmp_path)
    assert len(lines) == 2 + 20 + 2
    assert lines[21] == f"- {p(d, 's19.png')}: shot s19.png"
    assert lines[-2:] == ["- (+3 more not listed)", "- (1 other image not named in index.md, not listed)"]

def test_index_caption_cut_at_200(tmp_path):
    d = shots(tmp_path, "a.png", "b.png")
    (d / "index.md").write_text("- a.png: " + "x" * 300 + "\n- b.png: " + "y" * 200 + "\n", encoding="utf-8")
    assert body(tmp_path)[2:] == [f"- {p(d, 'a.png')}: " + "x" * 197 + "...", f"- {p(d, 'b.png')}: " + "y" * 200]

def test_index_counts_other_images_plural(tmp_path):
    shots(tmp_path, "a.png", "b.png", "c.png")
    (tmp_path / ".superlite" / "render" / "index.md").write_text("- c.png: final\n", encoding="utf-8")
    assert body(tmp_path)[-1] == "- (2 other images not named in index.md, not listed)"

def test_index_only_no_images_gives_empty(tmp_path):
    d = tmp_path / ".superlite" / "render"
    d.mkdir(parents=True)
    (d / "index.md").write_text("- a.png: gone\n", encoding="utf-8")
    assert pt_review.render_section(tmp_path) == ""

def test_index_bad_bytes_and_directory(tmp_path):
    d = shots(tmp_path, "a.png", "b.png")
    (d / "index.md").write_bytes(b"- b.png: caf\xe9\n")
    assert body(tmp_path)[2:] == [f"- {p(d, 'b.png')}: caf�",
                                  "- (1 other image not named in index.md, not listed)"]
    (d / "index.md").unlink()
    (d / "index.md").mkdir()
    assert body(tmp_path)[2:] == [f"- {p(d, 'a.png')}", f"- {p(d, 'b.png')}"]


# ---- test_packet_resolve_331
# #331: an `sl incident resolve` record closes its location in the review packet, also after repeated entries.
def add(log, **e):
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(e) + "\n")

def items(log):
    return pt_review.incident_items(pt_review.read_incidents(log))

def resolve(log, file, line, *extra):
    assert incident.main(["resolve", "--file", file, "--line", str(line), "--ruling", "fixed by T3",
                          "--log", str(log), *extra]) == 0

def test_is_ruling():
    assert pt_review.is_ruling({"resolution": "resolved", "context": "resolved: fixed by T3"})
    assert pt_review.is_ruling({"resolution": "Accepted", "context": "Accepted: known gap"})
    assert not pt_review.is_ruling({"resolution": "fixed", "context": "off-by-one"})
    assert not pt_review.is_ruling({"resolution": "open", "context": "open: x"})
    assert not pt_review.is_ruling({"context": "resolved: x"})

def test_resolve_record_closes_its_location(tmp_path):
    log = tmp_path / "incidents.jsonl"
    add(log, file="skills/x/backlog_ship.py", line=249, context="AssertionError boom", kind="test-failure",
        resolution="open", agent="run_tests", epoch=1.0)
    assert len(items(log)) == 1
    resolve(log, "skills/x/backlog_ship.py", 249)
    assert items(log) == []

def test_resolve_closes_a_repeated_location(tmp_path):
    log = tmp_path / "incidents.jsonl"
    for ctx in ("first boom", "second boom"):
        add(log, file="a.py", line=3, context=ctx, kind="exception", resolution="open", agent="T1")
    resolve(log, "a.py", 3, "--resolution", "accepted")
    assert items(log) == []

def test_entry_after_the_resolve_reopens(tmp_path):
    log = tmp_path / "incidents.jsonl"
    add(log, file="a.py", line=3, context="first boom", kind="exception", resolution="open", agent="T1")
    resolve(log, "a.py", 3)
    add(log, file="a.py", line=3, context="third boom", kind="exception", resolution="open", agent="T2")
    it = items(log)
    assert len(it) == 1 and "unresolved" in it[0].title

def test_fixed_findings_without_a_ruling_stay_repeated():
    es = [{"file": "a.py", "line": 3, "context": "first", "kind": "exception", "resolution": "fixed"},
          {"file": "a.py", "line": 3, "context": "second", "kind": "exception", "resolution": "fixed"}]
    it = pt_review.incident_items(es)
    assert len(it) == 1 and "repeated" in it[0].title


# ---- test_packet_run_folder_1575
# An inline packet takes the run folder as --plan (#1575).
SD_packet_run_folder_1575 = HERE.parent.parent / "skills" / "subagent-driven-development" / "scripts"

SPEC_packet_run_folder_1575 = "# Spec\n\nDoubles z.\n\n## Review Focus\n\n- a: numeric\n"

def git_packet_run_folder_1575(repo: Path, *args: str) -> None:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr

@pytest.fixture()
def repo_packet_run_folder_1575(tmp_path: Path) -> Path:
    git_packet_run_folder_1575(tmp_path, "init", "-q")
    git_packet_run_folder_1575(tmp_path, "config", "user.name", "T")
    git_packet_run_folder_1575(tmp_path, "config", "user.email", "t@example.com")
    git_packet_run_folder_1575(tmp_path, "config", "commit.gpgsign", "false")
    (tmp_path / "spec.md").write_text(SPEC_packet_run_folder_1575, encoding="utf-8")
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    git_packet_run_folder_1575(tmp_path, "add", "-A")
    git_packet_run_folder_1575(tmp_path, "commit", "-qm", "base")
    return tmp_path

@pytest.fixture()
def folder(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("run")
    (d / "progress.md").write_text("# progress\n", encoding="utf-8")
    (d / "test-summary.json").write_text(json.dumps({"passed": 77, "failed": 0, "skipped": 0, "files": {}}), encoding="utf-8")
    return d

def argv(repo: Path, plan: Path, cmd: str = "packet") -> list[str]:
    return [cmd, "--inline", "--spec", str(repo / "spec.md"), "--plan", str(plan), "--root", str(repo),
            "--out", str(repo / "out.md"), "--wait-timeout", "1"]

def test_inline_takes_a_run_folder(repo_packet_run_folder_1575, folder):
    r = subprocess.run([sys.executable, str(ENTRY), "pt_review", *argv(repo_packet_run_folder_1575, folder)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    text = (repo_packet_run_folder_1575 / "out.md").read_text(encoding="utf-8")
    assert "passed 77" in text.split("## 4. Test summary")[1].split("\n## 5.")[0]

def test_inline_with_a_plan_file_is_refused(repo_packet_run_folder_1575):
    r = subprocess.run([sys.executable, str(ENTRY), "pt_review", *argv(repo_packet_run_folder_1575, repo_packet_run_folder_1575 / "spec.md")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 2 and "--spec in place of --plan" in r.stderr and "run folder" in r.stderr

def test_plan_tools_keeps_the_run_folder_for_inline(repo_packet_run_folder_1575, folder):
    assert plan_tools.main(argv(repo_packet_run_folder_1575, folder)) == 0

def test_pt_review_contract_resolves_a_run_folder(repo_packet_run_folder_1575, folder, monkeypatch):
    folder = folder / ".superlite"  # state.plan_dir reads a bare folder as a project folder
    folder.mkdir()
    plan = folder / "plan.md"
    plan.write_text("# Plan\n", encoding="utf-8")
    seen = []
    monkeypatch.setattr(pt_review, "cmd_contract", lambda a: seen.append(a.plan) or 0)
    assert pt_review.main(["contract", "--plan", str(folder), "--root", str(repo_packet_run_folder_1575)]) == 0
    assert seen == [str(plan)]

def test_packet_state_defaults(tmp_path):
    from argparse import Namespace
    assert pt_review.packet_state(Namespace(inline=True, plan=str(tmp_path)), tmp_path / "w") == tmp_path
    assert pt_review.packet_state(Namespace(inline=True, plan=None), tmp_path) == tmp_path / ".superlite"


# ---- test_packet_run_start
# A test run closes an incident only when it started after the incident was logged (#101).
SCRIPTS_packet_run_start = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

_spec_packet_run_start = importlib.util.spec_from_file_location("pt_review_run_start", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_packet_run_start = importlib.util.module_from_spec(_spec_packet_run_start)

sys.modules["pt_review_run_start"] = pt_packet_run_start

_spec_packet_run_start.loader.exec_module(pt_packet_run_start)

def rt(ctx: str = "frontend: failed", file: str = "-", **kw) -> dict:
    return {"kind": "test-failure", "file": file, "line": 0, "context": ctx, "resolution": "open", "agent": "run_tests", **kw}

def full(**kw) -> dict:
    return {"mode": "full", "passed": 10, "failed": 0, "skipped": 0, "failures": [], "files": {}, **kw}

def test_full_run_started_before_the_incident_keeps_it_open():
    e = rt(epoch=10.0)
    assert not pt_packet_run_start.stale_in_run(e, [full(started=5.0)])  # started before, finished after: never ran the failing code
    assert pt_packet_run_start.stale_in_run(e, [full(started=15.0)])

def test_file_run_started_before_the_incident_keeps_it_open():
    e = rt("test_x: boom", file="tests/a.py", epoch=10.0)
    green = {"mode": "fast", "passed": 3, "failed": 0, "failures": [], "files": {"tests/a.py": [3, 0]}}
    assert not pt_packet_run_start.stale_in_run(e, [{**green, "started": 5.0}])
    assert pt_packet_run_start.stale_in_run(e, [{**green, "started": 15.0}])

def test_an_earlier_started_newer_summary_does_not_decide():
    e = rt("test_x: boom", file="tests/a.py", epoch=10.0)
    green_fast = {"mode": "fast", "passed": 3, "failed": 0, "failures": [], "files": {"tests/a.py": [3, 0]}, "started": 15.0}
    assert pt_packet_run_start.stale_in_run(e, [full(started=5.0), green_fast])  # newest by mtime started too early: the next one decides
    assert not pt_packet_run_start.stale_in_run(e, [full(started=5.0)])

def test_entries_or_summaries_without_the_fields_keep_todays_rule():
    assert pt_packet_run_start.stale_in_run(rt(), [full(started=5.0)])  # an entry logged before epoch existed
    assert pt_packet_run_start.stale_in_run(rt(epoch=10.0), [full()])  # a summary written before started existed
    assert pt_packet_run_start.stale_in_run(rt(epoch=True), [full(started=5.0)])  # not a number: ignored
    assert pt_packet_run_start.stale_in_run(rt(epoch=10.0), [full(started="5")])

def test_incident_entries_carry_an_epoch():
    before = time.time()
    e = incident.make_entry("a.py", 1, "ctx")
    assert abs(e["epoch"] - before) < 120
    assert e["time"] == time.strftime("%H:%M:%S", time.localtime(e["epoch"]))

def test_run_tests_summary_records_its_start(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_ok.py").write_text("def test_ok():\n    assert True\n")
    before = time.time()
    r = subprocess.run([sys.executable, str(ENTRY), "run_tests", "--full"], cwd=tmp_path,
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    s = json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert abs(s["started"] - before) < 120


# ---- test_packet_since_1570
# packet --since: a second pass gets the delta since the reviewed head (#1570).
SPEC_packet_since_1570 = "# Spec\n\nDoubles z.\n\n## Review Focus\n\n- a: numeric\n"

def git_packet_since_1570(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()

def commit_packet_since_1570(repo: Path, body: str, msg: str) -> str:
    (repo / "a.py").write_text(body, encoding="utf-8")
    git_packet_since_1570(repo, "add", "-A")
    git_packet_since_1570(repo, "commit", "-qm", msg)
    return git_packet_since_1570(repo, "rev-parse", "HEAD")

@pytest.fixture()
def repo_packet_since_1570(tmp_path: Path) -> Path:
    git_packet_since_1570(tmp_path, "init", "-q")
    git_packet_since_1570(tmp_path, "config", "user.name", "T")
    git_packet_since_1570(tmp_path, "config", "user.email", "t@example.com")
    git_packet_since_1570(tmp_path, "config", "commit.gpgsign", "false")
    (tmp_path / ".gitignore").write_text("out.md\nspec.md\nreview-since.diff\n.superlite/\n", encoding="utf-8")
    (tmp_path / "spec.md").write_text(SPEC_packet_since_1570, encoding="utf-8")
    (tmp_path / ".superlite").mkdir()
    commit_packet_since_1570(tmp_path, "x = 1\n", "A")
    return tmp_path

def run_packet_since_1570(repo: Path, *extra: str) -> subprocess.CompletedProcess:
    base = git_packet_since_1570(repo, "rev-list", "--max-parents=0", "HEAD")
    return subprocess.run([sys.executable, str(ENTRY), "pt_review", "packet", "--inline", "--spec", str(repo / "spec.md"), "--root", str(repo),
                           "--out", str(repo / "out.md"), "--wait-timeout", "1", "--base", base, *extra],
                          capture_output=True, text=True, timeout=60)

def packet_packet_since_1570(repo: Path, *extra: str) -> str:
    r = run_packet_since_1570(repo, *extra)
    assert r.returncode == 0, r.stderr
    return (repo / "out.md").read_text(encoding="utf-8")

def section_packet_since_1570(text: str, title: str) -> str:
    i = text.index(title)
    j = text.find("\n## ", i + len(title))
    return text[i: j if j != -1 else len(text)]

def two_commits(repo: Path) -> str:
    b = commit_packet_since_1570(repo, "x = 1\nSECOND_CHANGE = 2\n", "B")
    (repo / "a.py").write_text("x = 1\nSECOND_CHANGE = 2\nTHIRD_CHANGE = 3\n", encoding="utf-8")
    return b

def test_since_adds_section_0e(repo_packet_since_1570):
    b = two_commits(repo_packet_since_1570)
    s = section_packet_since_1570(packet_packet_since_1570(repo_packet_since_1570, "--since", b), f"## 0e. Changes since the reviewed head {b[:12]}")
    assert "+THIRD_CHANGE = 3" in s and "SECOND_CHANGE" not in s.replace(" SECOND_CHANGE = 2", "")
    assert "a.py" in s

def test_since_writes_the_whole_delta(repo_packet_since_1570):
    b = two_commits(repo_packet_since_1570)
    packet_packet_since_1570(repo_packet_since_1570, "--since", b)
    assert "+THIRD_CHANGE = 3" in (repo_packet_since_1570 / "review-since.diff").read_text(encoding="utf-8")
    packet_packet_since_1570(repo_packet_since_1570)
    assert not (repo_packet_since_1570 / "review-since.diff").exists()

def test_since_caps_section_0e(repo_packet_since_1570):
    b = commit_packet_since_1570(repo_packet_since_1570, "x = 1\ny = 2\n", "B")
    (repo_packet_since_1570 / "a.py").write_text("".join(f"line_{i:05d} = {i}\n" for i in range(2000)), encoding="utf-8")
    text = packet_packet_since_1570(repo_packet_since_1570, "--since", b)
    s = section_packet_since_1570(text, "## 0e. ")
    assert len(s) < 9000
    assert "(truncated: since delta cut at 8000 of" in s and "review-since.diff" in s
    assert len((repo_packet_since_1570 / "review-since.diff").read_text(encoding="utf-8")) > 8000

def test_since_not_a_commit(repo_packet_since_1570):
    r = run_packet_since_1570(repo_packet_since_1570, "--since", "nope")
    assert r.returncode == 2 and "--since nope" in r.stderr

def test_since_fills_0b_from_the_findings_ledger(repo_packet_since_1570):
    b = two_commits(repo_packet_since_1570)
    row = {"id": "F1", "round": 1, "fp": "abc", "file": "a.py", "line": 1, "problem": "bad", "tier": 1, "state": "open"}
    (repo_packet_since_1570 / ".superlite" / "findings.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    text = packet_packet_since_1570(repo_packet_since_1570, "--since", b)
    assert "## Round 1" in text.split("## 0b.")[1].split("## 0e.")[0]

def test_since_without_findings_says_so(repo_packet_since_1570):
    b = two_commits(repo_packet_since_1570)
    text = packet_packet_since_1570(repo_packet_since_1570, "--since", b)
    assert "No earlier findings given" in text.split("## ")[0]
    assert "Second pass: section 0e holds the changes since the reviewed head" in text.split("## ")[0]

def test_since_files_are_not_new_untracked_files(repo_packet_since_1570):
    """review-since.diff and the tests shard next to --out never list as new files, without a gitignore line (F-T1-4)."""
    (repo_packet_since_1570 / ".gitignore").write_text("out.md\nspec.md\n.superlite/\n", encoding="utf-8")
    git_packet_since_1570(repo_packet_since_1570, "commit", "-qa", "--amend", "--no-edit")  # the base commit itself drops the ignore line
    b = two_commits(repo_packet_since_1570)
    packet_packet_since_1570(repo_packet_since_1570, "--since", b)
    assert (repo_packet_since_1570 / "review-since.diff").exists()
    text = packet_packet_since_1570(repo_packet_since_1570, "--since", b)
    assert "review-since.diff" not in text
    assert "out-tests.md" not in text

def test_since_section_fences_the_delta(repo_packet_since_1570):
    """A fenced markdown hunk in the delta cannot close or break section 0e's fence (F-T1-5)."""
    b = commit_packet_since_1570(repo_packet_since_1570, "x = 1\ny = 2\n", "B")
    (repo_packet_since_1570 / "a.py").write_text("x = 1\n```\n# Heading in a hunk\n````\n", encoding="utf-8")
    s = section_packet_since_1570(packet_packet_since_1570(repo_packet_since_1570, "--since", b), "## 0e. ")
    lines = s.splitlines()
    fences = [ln for ln in lines if ln.startswith("`")]
    assert len(fences) == 2 and fences[0] == fences[1] and len(fences[0]) >= 5
    assert lines.index(fences[0]) < lines.index("+# Heading in a hunk")


# ---- test_packet_small_fixes
# Review packet small fixes: dash file entries (#129), recorded summaries never close incidents (#110).
def test_dash_incident_has_no_file_not_found(proj_packet_batch):
    log_packet_batch(proj_packet_batch, [{"kind": "test-failure", "file": "-", "line": 0, "context": "suite red somewhere",
                "resolution": "open", "agent": "T1"}])
    t = packet_packet_batch(proj_packet_batch)
    assert "suite red somewhere" in t and "(file not found)" not in t

def test_recorded_summary_does_not_close_incidents(proj_packet_batch):
    sl = proj_packet_batch / ".superlite"
    log_packet_batch(proj_packet_batch, [{"kind": "test-failure", "file": "-", "line": 0, "context": "run_tests red",
                "resolution": "open", "agent": "run_tests"}])
    summ(sl / "test-summary.json", {})
    d = json.loads((sl / "test-summary.json").read_text(encoding="utf-8"))
    d["recorded"] = "make test"
    (sl / "test-summary.json").write_text(json.dumps(d), encoding="utf-8")
    t = packet_packet_batch(proj_packet_batch)
    assert "run_tests red" in t and "dropped" not in t


# ---- test_packet_stale
# Tests for pt_review packet: stale test-failure incidents, fast-summary label, wait on an older full run.
_spec_packet_stale = importlib.util.spec_from_file_location("pt_review_stale", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_packet_stale = importlib.util.module_from_spec(_spec_packet_stale)

sys.modules["pt_review_stale"] = pt_packet_stale

_spec_packet_stale.loader.exec_module(pt_packet_stale)

PLAN_packet_stale = "# p\n\n### T1 thing · Complexity 1\n**Owns:** src/a.py\n\n## Review Focus\n- none\n"

@pytest.fixture()
def proj_packet_stale(tmp_path: Path) -> Path:
    (tmp_path / ".superlite").mkdir()
    (tmp_path / "plan.md").write_text(PLAN_packet_stale, encoding="utf-8")
    return tmp_path

def inc_packet_stale(kind: str, ctx: str, file: str = "tests/a.py", line: int = 1) -> dict:
    return {"kind": kind, "file": file, "line": line, "context": ctx, "resolution": "", "agent": "T1"}

def write_log(proj: Path, entries: list[dict]) -> None:
    for e in entries:
        f = e.get("file", "")
        if f and f != "-" and not (proj / f).exists():
            (proj / f).parent.mkdir(parents=True, exist_ok=True)
            (proj / f).write_text("# placeholder\n", encoding="utf-8")
    (proj / ".superlite" / "incidents.jsonl").write_text(
        "\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")

def write_summary(path: Path, **kw) -> None:
    d = {"passed": 3, "failed": 0, "skipped": 0, "seconds": 1.0, "mode": "full",
         "failures": [], "skipped_tests": [], "files": {"tests/a.py": [3, 0]}}
    d.update(kw)
    path.write_text(json.dumps(d), encoding="utf-8")

def packet_packet_stale(proj: Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(ENTRY), "pt_review", "packet", "--plan", str(proj / "plan.md"),
                           "--root", str(proj), "--out", str(proj / "packet.md"), *extra],
                          capture_output=True, text=True, timeout=60)

def text(proj: Path) -> str:
    return (proj / "packet.md").read_text(encoding="utf-8")

def test_packet_drops_green_tdd_red_incidents(proj_packet_stale):
    write_log(proj_packet_stale, [inc_packet_stale("test-failure", f"test_{n}: AssertionError", line=n) for n in "xyz"]
              + [inc_packet_stale("exception", "boom happened", file="src/a.py", line=7)])
    write_summary(proj_packet_stale / ".superlite" / "test-summary.json")
    r = packet_packet_stale(proj_packet_stale)
    assert r.returncode == 0, r.stderr
    t = text(proj_packet_stale)
    assert "boom happened" in t
    assert "test_x" not in t and "test_y" not in t and "test_z" not in t
    assert "dropped 3 stale test-failure incident(s)" in t

def test_packet_keeps_still_failing_incident(proj_packet_stale):
    write_log(proj_packet_stale, [inc_packet_stale("test-failure", "test_x: AssertionError")])
    write_summary(proj_packet_stale / ".superlite" / "test-summary.json", passed=2, failed=1,
                  failures=["tests/a.py::test_x: AssertionError"], files={"tests/a.py": [2, 1]})
    packet_packet_stale(proj_packet_stale)
    t = text(proj_packet_stale)
    assert "test_x: AssertionError" in t
    assert "dropped" not in t

def test_fast_summary_labelled_and_failures_count(proj_packet_stale):
    write_summary(proj_packet_stale / ".superlite" / "test-summary.json", mode="fast", passed=2, failed=1,
                  failures=["tests/a.py::test_x: bad"], files={"tests/a.py": [2, 1]})
    packet_packet_stale(proj_packet_stale)
    t = text(proj_packet_stale)
    sec = t.split("## 4. Test summary")[1].split("## 5.")[0]
    assert "full suite not run yet" in sec
    assert "FAILING: tests/a.py::test_x: bad" in sec
    assert "REVIEW REQUIRED" in t

def test_full_summary_unchanged(proj_packet_stale):
    write_summary(proj_packet_stale / ".superlite" / "test-summary.json")
    packet_packet_stale(proj_packet_stale)
    sec = text(proj_packet_stale).split("## 4. Test summary")[1].lstrip("\n")
    assert sec.startswith("- passed 3")

def write_pointer(proj: Path, started: float, mode: str = "full") -> Path:
    target = proj / ".superlite" / "test-summary-run1.json"
    (proj / ".superlite" / "test-summary.latest").write_text(
        json.dumps({"id": "run1", "summary": str(target), "started": started, "mode": mode}), encoding="utf-8")
    return target

def test_packet_waits_for_older_full_run(proj_packet_stale):
    target = write_pointer(proj_packet_stale, time.time() - 3600)
    threading.Timer(1.0, lambda: write_summary(target, passed=42)).start()
    r = packet_packet_stale(proj_packet_stale, "--wait-timeout", "5")
    assert r.returncode == 0, r.stderr
    assert "- passed 42" in text(proj_packet_stale)

def test_packet_ignores_fresh_full_run(proj_packet_stale):
    write_pointer(proj_packet_stale, time.time() + 3600)
    write_summary(proj_packet_stale / ".superlite" / "test-summary.json", passed=7)
    t0 = time.monotonic()
    packet_packet_stale(proj_packet_stale, "--wait-timeout", "30")
    assert time.monotonic() - t0 < 5
    assert "- passed 7" in text(proj_packet_stale)

def test_wait_timeout_falls_back(proj_packet_stale):
    write_pointer(proj_packet_stale, time.time() - 3600)
    r = packet_packet_stale(proj_packet_stale, "--wait-timeout", "1")
    assert r.returncode == 0
    assert "timed out" in r.stderr
    assert (proj_packet_stale / "packet.md").is_file()

def test_fast_pointer_never_waits(proj_packet_stale):
    write_pointer(proj_packet_stale, time.time() - 3600, mode="fast")
    t0 = time.monotonic()
    packet_packet_stale(proj_packet_stale, "--wait-timeout", "30")
    assert time.monotonic() - t0 < 5

def test_stale_test_failure_cases():
    e = {"kind": "test-failure", "file": "tests/a.py", "context": "test_x: AssertionError"}
    assert pt_packet_stale.stale_test_failure(e, {"files": {"tests/a.py": [3, 0]}, "failures": []}) is True
    red = {"files": {"tests/a.py": [2, 1]}, "failures": ["tests/a.py::test_x: AssertionError"]}
    assert pt_packet_stale.stale_test_failure(e, red) is False
    other = {"files": {"tests/a.py": [2, 1]}, "failures": ["tests/a.py::test_y: boom"]}
    assert pt_packet_stale.stale_test_failure(e, other) is True
    n = {"kind": "test-failure", "file": "tests/a.py", "context": "next_tasks fails; shared state"}
    assert pt_packet_stale.stale_test_failure(n, {"files": {"tests/a.py": [4, 0]}}) is True
    assert pt_packet_stale.stale_test_failure(n, {"files": {"tests/a.py": [3, 1]}}) is False
    assert pt_packet_stale.stale_test_failure(e, {"files": {"tests/b.py": [4, 0]}}) is False
    assert pt_packet_stale.stale_test_failure({**e, "kind": "exception"}, {"files": {"tests/a.py": [3, 0]}}) is False
    assert pt_packet_stale.stale_test_failure(e, None) is False
    assert pt_packet_stale.stale_test_failure(e, {"passed": 3}) is False

def rt_packet_stale(ctx: str, file: str = "-", line: int = 0) -> dict:
    """A test-failure incident as run_tests logs it (`-` when the runner wrote no JUnit)."""
    return {"kind": "test-failure", "file": file, "line": line, "context": ctx, "resolution": "open", "agent": "run_tests"}

def full_packet_stale(**kw) -> dict:
    d = {"mode": "full", "passed": 10, "failed": 0, "skipped": 0, "failures": [], "files": {}}
    d.update(kw)
    return d

def test_full_run_closes_run_tests_failure_it_does_not_list():
    """#81: a later full run supersedes every run_tests failure it does not list, `-` (no JUnit) entries included."""
    e = rt_packet_stale("frontend: failed")
    assert pt_packet_stale.stale_in_run(e, [full_packet_stale()])
    assert pt_packet_stale.stale_in_run(e, [full_packet_stale(failed=1, failures=["-::backend: failed"])])
    assert not pt_packet_stale.stale_in_run(e, [full_packet_stale(failed=1, failures=["-::frontend: failed"])])
    junit = rt_packet_stale("testBar(): XCTAssertEqual failed", file="Tests/AppTests/FooTests.swift", line=12)
    assert pt_packet_stale.stale_in_run(junit, [full_packet_stale(files={"AppTests.FooTests": [10, 0]})])  # the full run keys the file differently

def test_newest_covering_summary_still_decides():
    """#81: a newer run that lists the failure keeps it open; a newer fast run that says nothing does not decide."""
    e = rt_packet_stale("frontend: failed")
    red_fast = {"mode": "fast", "passed": 0, "failed": 1, "failures": ["-::frontend: failed"], "files": {}}
    green_fast = {"mode": "fast", "passed": 3, "failed": 0, "failures": [], "files": {"tests/b.py": [3, 0]}}
    assert not pt_packet_stale.stale_in_run(e, [red_fast, full_packet_stale()])
    assert pt_packet_stale.stale_in_run(e, [green_fast, full_packet_stale()])
    assert not pt_packet_stale.stale_in_run(e, [green_fast])

def test_full_run_rule_only_for_run_tests_entries():
    """#81: an agent's own test-failure note is closed by its file's run only, as before; a crashed full run decides nothing."""
    agent = dict(rt_packet_stale("test_x: boom", file="src/a.py", line=3), agent="T3")
    assert not pt_packet_stale.stale_in_run(agent, [full_packet_stale()])
    crashed = full_packet_stale(passed=0, failed=1, failures=["no test command found"])
    assert not pt_packet_stale.stale_in_run(rt_packet_stale("frontend: failed"), [crashed])

def test_listed_survives_200_char_cuts():
    """#81 review: a red full run whose failure line was cut at 200 chars still lists a long test."""
    name = "test_" + "x" * 210
    cut = rt_packet_stale((name + ": AssertionError")[:199] + "\u2026", file="tests/test_long.py")  # make_entry's 200-char cut
    line = f"tests/test_long.py::{name}: AssertionError"[:200]  # write_summary's 200-char cut
    assert not pt_packet_stale.stale_in_run(cut, [full_packet_stale(failed=1, failures=[line])])
    deep = "/".join(["pkg"] * 15) + "/test_deep.py"
    long_head = rt_packet_stale("test_" + "y" * 140 + ": boom", file=deep)
    line = f"{deep}::test_{'y' * 140}: boom"[:200]
    assert len(line) == 200
    assert not pt_packet_stale.stale_in_run(long_head, [full_packet_stale(failed=1, failures=[line])])
    assert pt_packet_stale.stale_in_run(long_head, [full_packet_stale()])

def test_listed_under_another_file_key():
    """#81 review: a red full run that keys the same test under another file keeps it open."""
    e = rt_packet_stale("testBar(): XCTAssertEqual failed", file="Tests/AppTests/FooTests.swift", line=12)
    red = full_packet_stale(failed=1, failures=["AppTests.FooTests::testBar(): XCTAssertEqual failed"], files={"AppTests.FooTests": [9, 1]})
    assert not pt_packet_stale.stale_in_run(e, [red])

def test_crash_with_double_colons_decides_nothing():
    """#81 review: a crashed full run is known by its error key, even when the message holds `::`."""
    msg = "error: Foo::bar panicked"
    assert not pt_packet_stale.stale_in_run(rt_packet_stale("frontend: failed"), [full_packet_stale(passed=0, failed=1, failures=[msg], error=msg)])

def test_packet_drops_unfiled_failure_after_green_full_run(proj_packet_stale):
    """#81 end to end: a mid-build `-` failure from a run without JUnit is dropped once a full run is green."""
    write_log(proj_packet_stale, [rt_packet_stale("frontend: failed"), inc_packet_stale("exception", "boom happened", file="src/a.py", line=7)])
    write_summary(proj_packet_stale / ".superlite" / "test-summary.json", files={})
    r = packet_packet_stale(proj_packet_stale)
    assert r.returncode == 0, r.stderr
    t = text(proj_packet_stale)
    assert "frontend: failed" not in t and "boom happened" in t
    assert "dropped 1 stale test-failure incident(s)" in t

def by(agent: str, ctx: str = "boom", file: str = "src/a.py", line: int = 7, kind: str = "exception") -> dict:
    return {"kind": kind, "file": file, "line": line, "context": ctx, "resolution": "open", "agent": agent}

def test_items_name_their_checker():
    """#12: every packet item names the checker that produced it, tool or agent."""
    [tool] = pt_packet_stale.incident_items([by("commit_task")])
    [agent] = pt_packet_stale.incident_items([by("T3")])
    [mixed] = pt_packet_stale.incident_items([by("run_tests", kind="test-failure"), by("reviewer", ctx="other")])
    assert (tool.checker, tool.tool) == ("commit_task (tool)", True)
    assert (agent.checker, agent.tool) == ("T3 (agent)", False)
    assert (mixed.checker, mixed.tool) == ("reviewer (agent), run_tests (tool)", False)
    [claimed] = pt_packet_stale.claimed_fix_items([dict(by("T3"), resolution="fixed")], set())
    assert claimed.tool and claimed.checker.startswith("pt_review claimed-fix check (tool)")

def test_packet_shows_checker_lines(proj_packet_stale):
    write_log(proj_packet_stale, [by("commit_task"), by("T3", ctx="race", line=9)])
    assert packet_packet_stale(proj_packet_stale).returncode == 0
    t = text(proj_packet_stale)
    assert "checker: commit_task (tool)" in t and "checker: T3 (agent)" in t

def test_tool_only_header(proj_packet_stale):
    """#12: when every open item comes from a tool, the header says so and asks to confirm or dismiss each item."""
    write_log(proj_packet_stale, [by("commit_task"), by("run_tests", ctx="frontend: failed", file="-", line=0, kind="test-failure")])
    packet_packet_stale(proj_packet_stale)
    head = text(proj_packet_stale).split("## 1.", 1)[0]
    assert "REVIEW REQUIRED (tool checks only)" in head
    assert "confirm or dismiss each" in head
    write_log(proj_packet_stale, [by("commit_task"), by("T3", ctx="race", line=9)])
    packet_packet_stale(proj_packet_stale)
    head = text(proj_packet_stale).split("## 1.", 1)[0]
    assert "REVIEW REQUIRED" in head and "tool checks only" not in head

def test_failing_tests_rule_out_tool_only(proj_packet_stale):
    """#12 review: a red suite has no item to dismiss, so it never gets the tool-only header."""
    write_summary(proj_packet_stale / ".superlite" / "test-summary.json", passed=2, failed=1,
                  failures=["tests/a.py::test_x: bad"], files={"tests/a.py": [2, 1]})
    packet_packet_stale(proj_packet_stale)
    assert "tool checks only" not in text(proj_packet_stale)
    write_log(proj_packet_stale, [by("commit_task")])
    packet_packet_stale(proj_packet_stale)
    assert "tool checks only" not in text(proj_packet_stale)

def test_checker_label_capped_and_default_is_agent():
    """#12 review: at most 3 names per label; an Item built without the flag is not a tool check."""
    [it] = pt_packet_stale.incident_items([by(a, ctx=f"c{a}") for a in ("T1", "T2", "T3", "T4", "T5")])
    assert it.checker == "T1 (agent), T2 (agent), T3 (agent), +2 more"
    assert pt_packet_stale.Item("incidents", (0,), "t", "b").tool is False

def test_fast_path_unchanged_without_items(proj_packet_stale):
    write_summary(proj_packet_stale / ".superlite" / "test-summary.json")
    packet_packet_stale(proj_packet_stale)
    assert text(proj_packet_stale).startswith("# Review packet: FAST PATH")

def test_read_test_summary_fast_label(tmp_path):
    p = tmp_path / "s.json"
    write_summary(p, mode="fast", passed=16)
    assert pt_packet_stale.read_test_summary(p) == (
        "- full suite not run yet (it runs alongside this review); newest fast run:\n"
        "- passed 16 · failed 0 · skipped 0", 0)

def test_stale_name_match_is_exact():
    e = {"kind": "test-failure", "file": "tests/a.py", "context": "test_x: boom"}
    f2 = {"files": {"tests/a.py": [2, 1]}, "failures": ["tests/a.py::test_x2: boom"]}
    assert pt_packet_stale.stale_test_failure(e, f2) is True  # test_x is green, only test_x2 fails
    e2 = {**e, "context": "test_x2: boom"}
    assert pt_packet_stale.stale_test_failure(e2, {"files": {"tests/a.py": [2, 1]},
                                      "failures": ["tests/a.py::test_x: boom"]}) is True
    param = {"files": {"tests/a.py": [2, 1]}, "failures": ["tests/a.py::test_x[1]: boom"]}
    assert pt_packet_stale.stale_test_failure(e, param) is False

def test_corrupt_summary_and_pointer_do_not_crash(tmp_path):
    s = tmp_path / "test-summary.json"
    s.write_text("{not json", encoding="utf-8")
    (tmp_path / "test-summary.latest").write_text("[1,2", encoding="utf-8")
    assert pt_packet_stale.load_summary(s) is None
    pt_packet_stale.wait_for_full(s, 1)
    assert pt_packet_stale.newest_summary_path(s) == s
    (tmp_path / "test-summary.latest").write_text('{"summary": "x", "mode": "full", "started": "bad"}',
                                                  encoding="utf-8")
    pt_packet_stale.wait_for_full(s, 1)
    s.write_text("[1]", encoding="utf-8")
    assert pt_packet_stale.load_summary(s) is None

@pytest.mark.parametrize("val", ["none", "-", "`none`", "N/A", ""])
def test_produces_none_values_are_empty(val: str):
    plan = f"# p\n\n### T1 docs · Complexity 1\n**Owns:** docs/x.md\n**Produces:** {val}\n"
    (p := Path(__import__("tempfile").mkdtemp()) / "plan.md").write_text(plan, encoding="utf-8")
    assert pt_packet_stale.parse_plan(p).tasks["T1"].produces() == []

def test_contract_produces_none_passes(proj_packet_stale: Path):
    (proj_packet_stale / "docs").mkdir()
    (proj_packet_stale / "docs" / "x.md").write_text("x\n", encoding="utf-8")
    (proj_packet_stale / "plan.md").write_text(
        "# p\n\n### T1 docs · Complexity 1\n**Owns:** docs/x.md\n**Produces:** none\n", encoding="utf-8")
    r = subprocess.run([sys.executable, str(ENTRY), "pt_review", "contract", "--plan", str(proj_packet_stale / "plan.md"),
                        "--root", str(proj_packet_stale)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "MISMATCH" not in r.stdout.upper() and "MISSED" not in r.stdout.upper()


# ---- test_packet_test_result_1621
# A packet shows a --tests log and the tests seen failing, then fixed (#1621).
SPEC_packet_test_result_1621 = "# Spec\n\nDoubles z.\n\n## Review Focus\n\n- a: numeric\n"

def git_packet_test_result_1621(repo: Path, *args: str) -> None:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr

@pytest.fixture()
def repo_packet_test_result_1621(tmp_path: Path) -> Path:
    git_packet_test_result_1621(tmp_path, "init", "-q")
    git_packet_test_result_1621(tmp_path, "config", "user.name", "T")
    git_packet_test_result_1621(tmp_path, "config", "user.email", "t@example.com")
    git_packet_test_result_1621(tmp_path, "config", "commit.gpgsign", "false")
    (tmp_path / ".gitignore").write_text("out.md\nspec.md\nlog.txt\nsum.json\n", encoding="utf-8")
    (tmp_path / "spec.md").write_text(SPEC_packet_test_result_1621, encoding="utf-8")
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    git_packet_test_result_1621(tmp_path, "add", "-A")
    git_packet_test_result_1621(tmp_path, "commit", "-qm", "base")
    (tmp_path / ".superlite").mkdir()
    return tmp_path

def section4(repo: Path, *extra: str) -> str:
    r = subprocess.run([sys.executable, str(ENTRY), "pt_review", "packet", "--inline", "--spec", str(repo / "spec.md"), "--root", str(repo),
                        "--out", str(repo / "out.md"), "--wait-timeout", "1", *extra], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    text = (repo / "out.md").read_text(encoding="utf-8")
    return text.split("## 4. Test summary")[1].split("\n## 5.")[0]

def log_failures(repo: Path, names: list[str]) -> None:
    rows = []
    for n in names:
        f = f"tests/{n}.py"
        rows.append({"file": f, "line": 3, "context": f"{f}::test_{n}: assert 1 == 2", "kind": "test-failure", "agent": "run_tests", "resolution": "open"})
        rows.append({"file": f, "line": 3, "context": "fixed: passed on a later run", "kind": "test-failure", "resolution": "fixed"})
    (repo / ".superlite" / "incidents.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

def test_tests_log_is_shown(repo_packet_test_result_1621):
    (repo_packet_test_result_1621 / "log.txt").write_text("".join(f"line {i}\n" for i in range(1, 61)), encoding="utf-8")
    s = section4(repo_packet_test_result_1621, "--tests", str(repo_packet_test_result_1621 / "log.txt"))
    assert "cannot check it" in s and "line 60" in s and "line 1\n" not in s

def test_tests_json_summary_unchanged(repo_packet_test_result_1621):
    (repo_packet_test_result_1621 / "sum.json").write_text(json.dumps({"passed": 5, "failed": 0, "skipped": 0, "files": {}}), encoding="utf-8")
    s = section4(repo_packet_test_result_1621, "--tests", str(repo_packet_test_result_1621 / "sum.json"))
    assert "passed" in s and "cannot check it" not in s

def test_seen_failing_listed(repo_packet_test_result_1621):
    log_failures(repo_packet_test_result_1621, ["a"])
    assert "seen failing, then fixed: 1 test(s): tests/a.py::test_a" in section4(repo_packet_test_result_1621)

def test_seen_failing_caps_at_ten(repo_packet_test_result_1621):
    log_failures(repo_packet_test_result_1621, [f"t{i:02d}" for i in range(12)])
    s = section4(repo_packet_test_result_1621)
    assert "12 test(s)" in s and "+2 more" in s and "test_t09" in s and "test_t10" not in s

def test_seen_failing_bare_name_gets_file_prefix(repo_packet_test_result_1621):
    rows = [{"file": "tests/t.py", "line": 3, "context": "test_a: assert 1 == 2", "kind": "test-failure", "agent": "run_tests", "resolution": "open"},
            {"file": "tests/t.py", "line": 3, "context": "fixed: passed on a later run", "kind": "test-failure", "resolution": "fixed"}]
    (repo_packet_test_result_1621 / ".superlite" / "incidents.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    assert "tests/t.py::test_a" in section4(repo_packet_test_result_1621)

def test_open_failure_not_listed(repo_packet_test_result_1621):
    row = {"file": "tests/a.py", "line": 3, "context": "tests/a.py::test_a: boom", "kind": "test-failure", "agent": "run_tests", "resolution": "open"}
    (repo_packet_test_result_1621 / ".superlite" / "incidents.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    assert "seen failing" not in section4(repo_packet_test_result_1621)


# ---- test_packet_tests_shard_381
# Tests for pt_review packet: changed test files that do not fit section 8 go to a second shard in full (#381).
_spec_packet_tests_shard_381 = importlib.util.spec_from_file_location("pt_review_shard", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_packet_tests_shard_381 = importlib.util.module_from_spec(_spec_packet_tests_shard_381)

sys.modules["pt_review_shard"] = pt_packet_tests_shard_381

_spec_packet_tests_shard_381.loader.exec_module(pt_packet_tests_shard_381)

PLAN_packet_tests_shard_381 = "# p\n\n### T1 thing · Complexity 1\n**Owns:** src/a.py\n\n## Review Focus\n- none\n"

SPEC_packet_tests_shard_381 = "# Spec: a\n\n`a.py` grows.\n\n## Review Focus\n\n- a: numeric\n"

def git_packet_tests_shard_381(root: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()

def body_packet_tests_shard_381(n: int) -> str:
    return "".join(f"x_{i} = {i}\n" for i in range(n))

@pytest.fixture()
def repo_packet_tests_shard_381(tmp_path: Path) -> Path:
    git_packet_tests_shard_381(tmp_path, "init", "-q")
    git_packet_tests_shard_381(tmp_path, "config", "user.name", "T")
    git_packet_tests_shard_381(tmp_path, "config", "user.email", "t@example.com")
    git_packet_tests_shard_381(tmp_path, "config", "commit.gpgsign", "false")
    (tmp_path / ".gitignore").write_text("packet.md\npacket-tests.md\nspec.md\nplan.md\n", encoding="utf-8")
    (tmp_path / "plan.md").write_text(PLAN_packet_tests_shard_381, encoding="utf-8")
    (tmp_path / "spec.md").write_text(SPEC_packet_tests_shard_381, encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("A = 0\n", encoding="utf-8")
    git_packet_tests_shard_381(tmp_path, "add", "-A")
    git_packet_tests_shard_381(tmp_path, "commit", "-qm", "base")
    (tmp_path / "src" / "a.py").write_text("A = 0\n" + "".join(f"B{i} = {i}\n" for i in range(10)), encoding="utf-8")
    (tmp_path / "tests").mkdir()
    return tmp_path

def packet_packet_tests_shard_381(repo: Path, n_test_lines: int, *extra: str, inline: bool = False) -> tuple[str, subprocess.CompletedProcess]:
    base = git_packet_tests_shard_381(repo, "rev-parse", "HEAD")
    (repo / "tests" / "test_a.py").write_text(body_packet_tests_shard_381(n_test_lines), encoding="utf-8")
    if not inline:
        git_packet_tests_shard_381(repo, "add", "tests/test_a.py")
    src = ["--inline", "--spec", str(repo / "spec.md")] if inline else ["--plan", str(repo / "plan.md")]
    r = subprocess.run([sys.executable, str(ENTRY), "pt_review", "packet", *src, "--root", str(repo), "--out", str(repo / "packet.md"),
                        "--wait-timeout", "1", "--base", base, *extra], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return (repo / "packet.md").read_text(encoding="utf-8"), r

def test_cut_files_values():
    text = ("Left out: a.py, tests/b.py\n### x\n(truncated: 5 of 9 diff lines shown, size cap; read tests/c.py in full)")
    assert pt_packet_tests_shard_381.cut_files(text) == {"a.py", "tests/b.py", "tests/c.py"}
    assert pt_packet_tests_shard_381.cut_files("### x\n```diff\n+a\n```") == set()

def test_shard_path_values():
    assert pt_packet_tests_shard_381.shard_path(Path("/r/.superlite/review-packet.md")) == Path("/r/.superlite/review-packet-tests.md")

def test_long_test_file_goes_to_shard(repo_packet_tests_shard_381):
    text, r = packet_packet_tests_shard_381(repo_packet_tests_shard_381, 300)
    shard = repo_packet_tests_shard_381 / "packet-tests.md"
    assert shard.is_file()
    s = shard.read_text(encoding="utf-8")
    assert "+x_0 = 0" in s and "+x_299 = 299" in s and "(truncated:" not in s
    assert "### tests/test_a.py" not in text and "### src/a.py" in text
    head = text.split("## ")[0]
    line = next(ln for ln in head.splitlines() if ln.startswith("Tests shard: 1 changed test file(s)"))
    assert f"read {shard} in full); it has " in line and line.endswith(" lines: read it to its End line")
    assert r.stdout.splitlines()[1].startswith(f"wrote {shard}")

def test_small_change_has_no_shard_and_removes_old_one(repo_packet_tests_shard_381):
    (repo_packet_tests_shard_381 / "packet-tests.md").write_text("old shard\n", encoding="utf-8")
    text, _ = packet_packet_tests_shard_381(repo_packet_tests_shard_381, 20)
    assert not (repo_packet_tests_shard_381 / "packet-tests.md").exists()
    assert "Tests shard:" not in text
    assert "### tests/test_a.py" in text.split("## 8. ")[1]

def test_shard_respects_max_tokens(repo_packet_tests_shard_381):
    _, _ = packet_packet_tests_shard_381(repo_packet_tests_shard_381, 300, "--max-tokens", "2000")
    s = (repo_packet_tests_shard_381 / "packet-tests.md").read_text(encoding="utf-8")
    assert len(s) <= int(2000 * 1.9)
    assert "(truncated:" in s

def test_inline_packet_shards_too(repo_packet_tests_shard_381):
    packet_packet_tests_shard_381(repo_packet_tests_shard_381, 300, inline=True)
    s = (repo_packet_tests_shard_381 / "packet-tests.md").read_text(encoding="utf-8")
    assert "+x_299 = 299" in s

def test_hot_test_file_stays_in_section_8(repo_packet_tests_shard_381):
    import json
    (repo_packet_tests_shard_381 / ".superlite").mkdir(exist_ok=True)
    (repo_packet_tests_shard_381 / ".superlite" / "incidents.jsonl").write_text(json.dumps(
        {"kind": "exception", "file": "tests/test_a.py", "line": 1, "context": "boom", "resolution": "", "agent": "T1"})
        + "\n", encoding="utf-8")
    text, _ = packet_packet_tests_shard_381(repo_packet_tests_shard_381, 300)
    assert "### tests/test_a.py" in text.split("## 8. ")[1]
    assert "+x_299 = 299" in (repo_packet_tests_shard_381 / "packet-tests.md").read_text(encoding="utf-8")

def test_shard_ends_with_its_line_count(repo_packet_tests_shard_381):
    text, _ = packet_packet_tests_shard_381(repo_packet_tests_shard_381, 300)
    lines = (repo_packet_tests_shard_381 / "packet-tests.md").read_text(encoding="utf-8").splitlines()
    n = len(lines)
    assert lines[-1] == f"End of shard ({n} lines)" and lines[-2] == ""
    assert f"This shard has {n} lines and ends with `End of shard ({n} lines)`; when one Read stops early, Read on with an offset." in lines[:6]
    assert f"it has {n} lines: read it to its End line" in text


# ---- test_packet_trim_1085
# Packet trims (#1085): diff stat rows without padding or bars; the Cut line names each section-8 file once.
def test_stat_rows_carry_counts_without_padding_or_bars():
    rows = {"a.py": (3, 1), "deep/dir/long_name.py": (120, 0), "img.png": None}
    assert pt_review._format_stat(rows).splitlines() == [
        " a.py | +3 -1",
        " deep/dir/long_name.py | +120 -0",
        " img.png | Bin",
        " 3 files changed, 123 insertions(+), 1 deletion(-)",
    ]
    assert pt_review._format_stat({}) == ""

def test_head_cut_entries_merge_truncated_and_skip_must_read():
    cuts = ["section 0b: earlier rounds cut at 4000 of 9000 characters", "section 8 left out: a.py, b.md",
            "section 8 truncated: src/big.py", "section 8 truncated: docs/x.md", "section 8 truncated: tests/test_big.py"]
    assert pt_review.head_cut_entries(cuts, ["src/big.py", "a.py"]) == [
        "section 0b: earlier rounds cut at 4000 of 9000 characters", "section 8 left out: a.py, b.md",
        "section 8 truncated: docs/x.md, tests/test_big.py"]
    assert pt_review.head_cut_entries(["section 8 truncated: src/big.py"], ["src/big.py"]) == []
    assert pt_review.head_cut_entries(cuts[:2], []) == cuts[:2]

def test_packet_head_names_a_cut_code_file_once(proj_packet_cut_code_819):  # noqa: F811
    change_packet_cut_code_819(proj_packet_cut_code_819, ["src/big.py"], 400)
    r, t = packet_packet_cut_code_819(proj_packet_cut_code_819, "--max-tokens", "1500")
    lines = t.splitlines()
    assert "Read in full before your verdict (section 8 cut their diff; read each to its end, with offsets when one Read stops early): src/big.py" in lines
    assert not [x for x in lines if x.startswith("Cut to fit the size cap:") and "src/big.py" in x]
    assert any(x.startswith("cut: section 8 truncated: ") and "src/big.py" in x for x in r.stdout.splitlines())


# ---- test_pin_lint_1514
# The `**Pin:**` plan header and its `PIN:` lint rule (#1514).
ROOT_pin_lint_1514 = Path(__file__).resolve().parents[2]

SCRIPTS_pin_lint_1514 = ROOT_pin_lint_1514 / "skills" / "subagent-driven-development" / "scripts"

def make_plan_pin_lint_1514(tmp_path, owns, edges=(), pin=None):
    """owns: {task id: Owns line}; pin: the `**Pin:**` header value."""
    out = ["# Generated Plan", "**Goal:** test.", f"**Pin:** {pin}" if pin else "", "",
           "```mermaid", "%% taskgraph", "flowchart LR"]
    out += [f"  {tid}" for tid in owns]
    out += [f"  {a} --> {b}" for a, b in edges]
    out += ["```", ""]
    for tid, files in owns.items():
        out += [f"### {tid} task {tid.lower()}", f"**Owns:** {files}", ""]
    p = tmp_path / "plan.md"
    p.write_text("\n".join(out), encoding="utf-8")
    return p

def lint(tmp_path, owns, edges=(), pin=None):
    return plan_tools.pin_lint(plan_tools.Plan.load(str(make_plan_pin_lint_1514(tmp_path, owns, edges, pin))), tmp_path)

def source_task_without_edge(tmp_path):
    return make_plan_pin_lint_1514(tmp_path, {"T1": "tests/test_pin.py", "T2": "src/a.py", "T3": "src/b.py"},
                     edges=[("T1", "T2")], pin="tests/test_pin.py")

def test_pin_files_header_only():
    assert plan_tools.pin_files("# P\n**Pin:** tests/a.py, `tests/b.py`\n## T1 x\n") == ["tests/a.py", "tests/b.py"]
    assert plan_tools.pin_files("# P\n## T1 x\n**Pin:** tests/a.py\n") == []
    assert plan_tools.pin_files("# P\n**Wave0:** none\n") == []

def test_pin_files_strips_and_dedupes():
    assert plan_tools.pin_files("# P\n**Pin:** a.py, , a.py, b.py\n") == ["a.py", "b.py"]

def test_header_pin_method():
    assert plan_tools.Plan("# P\n**Pin:** a.py\n").header_pin() == ["a.py"]

def test_no_pin_line_adds_nothing(tmp_path):
    p = make_plan_pin_lint_1514(tmp_path, {"T1": "tests/test_a.py", "T2": "src/a.py", "T3": "src/b.py"})
    plan = plan_tools.Plan.load(str(p))
    assert plan_tools.pin_lint(plan, tmp_path) == []
    issues, warnings = plan_tools.lint_plan(plan, plan_tools.build_parser().parse_args(["lint", "--plan", str(p)]))
    assert not [m for m in [*issues, *warnings] if "PIN:" in m]

def test_source_task_without_edge(tmp_path):
    p = source_task_without_edge(tmp_path)
    issues = plan_tools.pin_lint(plan_tools.Plan.load(str(p)), tmp_path)
    assert issues == ["PIN: T3 changes src/b.py but does not depend on the pin task T1; add T1 --> T3 to the taskgraph"]
    assert issues[0].tasks == ("T3",)
    assert issues[0].scope == "task"

def test_transitive_dependency_counts(tmp_path):
    assert lint(tmp_path, {"T1": "tests/test_pin.py", "T2": "src/a.py", "T3": "src/c.py"},
                edges=[("T1", "T2"), ("T2", "T3")], pin="tests/test_pin.py") == []

def test_test_only_task_needs_no_edge(tmp_path):
    assert lint(tmp_path, {"T1": "tests/test_pin.py", "T4": "tests/test_x.py"}, pin="tests/test_pin.py") == []

def test_first_offending_file_in_owns_order(tmp_path):
    issues = lint(tmp_path, {"T1": "tests/test_pin.py", "T2": "tests/test_x.py, src/z.py, src/a.py"},
                  pin="tests/test_pin.py")
    assert len(issues) == 1 and issues[0].startswith("PIN: T2 changes src/z.py ")

def test_two_owners(tmp_path):
    issues = lint(tmp_path, {"T1": "tests/test_a.py", "T2": "tests/test_b.py"},
                  pin="tests/test_a.py, tests/test_b.py")
    assert issues == ["PIN: pin files are owned by T1, T2; one pin task owns them all"]
    assert issues[0].tasks == ("T1", "T2")

def test_unowned_missing_file(tmp_path):
    issues = lint(tmp_path, {"T1": "tests/test_x.py"}, pin="tests/test_gone.py")
    assert issues == ["PIN: tests/test_gone.py is a pin file but no task owns it and it does not exist"]
    assert issues[0].scope == "plan"

def test_unowned_existing_file(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_here.py").write_text("", encoding="utf-8")
    assert lint(tmp_path, {"T1": "src/a.py"}, pin="tests/test_here.py") == []

def test_lint_cli_prints_pin(tmp_path, capsys):
    p = source_task_without_edge(tmp_path)
    plan_tools.main(["lint", "--plan", str(p)])
    assert "PIN: T3 changes src/b.py" in capsys.readouterr().out

def plan_of_pin_lint_1514(tmp_path, owns, edges=(), pin=None):
    return plan_tools.Plan.load(str(make_plan_pin_lint_1514(tmp_path, owns, edges, pin)))

def test_directory_owner(tmp_path):
    owns = {"T1": "tests/", "T2": "src/a.py", "T3": "src/b.py"}
    issues = lint(tmp_path, owns, edges=[("T1", "T2")], pin="tests/test_a.py")
    assert issues == ["PIN: T3 changes src/b.py but does not depend on the pin task T1; add T1 --> T3 to the taskgraph"]
    assert issues[0].tasks == ("T3",)

def test_glob_owner(tmp_path):
    plan = plan_of_pin_lint_1514(tmp_path, {"T1": "tests/**/*.py"}, pin="tests/unit/test_a.py")
    assert plan_tools.pin_owners(plan, ["tests/unit/test_a.py"]) == {"tests/unit/test_a.py": ["T1"]}

def test_pin_owners_without_owner(tmp_path):
    plan = plan_of_pin_lint_1514(tmp_path, {"T1": "src/a.py"})
    assert plan_tools.pin_owners(plan, ["scripts/cmp.py"]) == {"scripts/cmp.py": []}

def test_one_owned_one_missing(tmp_path):
    issues = lint(tmp_path, {"T1": "tests/test_a.py", "T2": "src/a.py"}, edges=[("T1", "T2")],
                  pin="tests/test_a.py, tests/test_typo.py")
    assert issues == ["PIN: tests/test_typo.py is a pin file but no task owns it and it does not exist"]
    assert issues[0].tasks == ("T2",)
    assert issues[0].scope == "task"

def test_missing_pin_without_source_tasks_is_plan_scoped(tmp_path):
    issues = lint(tmp_path, {"T1": "tests/test_a.py"}, pin="tests/test_a.py, tests/test_typo.py")
    assert issues == ["PIN: tests/test_typo.py is a pin file but no task owns it and it does not exist"]
    assert issues[0].scope == "plan"

def test_pin_task_changes_source(tmp_path):
    issues = lint(tmp_path, {"T1": "tests/test_a.py, src/a.py"}, pin="tests/test_a.py")
    assert issues == ["PIN: T1 is the pin task but also changes src/a.py; move that change into a task that depends on T1"]
    assert issues[0].tasks == ("T1",)

def test_pin_task_may_own_comparison_script(tmp_path):
    assert lint(tmp_path, {"T1": "scripts/compare_old_new.py"}, pin="scripts/compare_old_new.py") == []

def consumes_plan(tmp_path, arrow):
    """T1 --> T2 <arrow> T3, where T3 consumes what T2 produces."""
    out = ["# Generated Plan", "**Pin:** tests/test_pin.py", "", "```mermaid", "%% taskgraph", "flowchart LR",
           "  T1 --> T2", f"  T2 {arrow} T3", "```", "",
           "### T1 pin", "**Owns:** tests/test_pin.py", "",
           "### T2 producer", "**Owns:** src/b.py", "**Produces:** b.f(x: int) -> int", "e.g. b.f(1) -> 2", "",
           "### T3 consumer", "**Owns:** src/c.py", "**Consumes:** b.f(x: int) -> int (T2)", ""]
    p = tmp_path / "plan.md"
    p.write_text("\n".join(out), encoding="utf-8")
    return plan_tools.pin_lint(plan_tools.Plan.load(str(p)), tmp_path)

def test_soft_consumes_path_does_not_count(tmp_path):
    issues = consumes_plan(tmp_path, "-->")
    assert issues == ["PIN: T3 reaches the pin task T1 only through edges dispatch may skip; add T1 --> T3 to the taskgraph"]
    assert issues[0].tasks == ("T3",)

def test_hard_edge_path_counts(tmp_path):
    assert consumes_plan(tmp_path, "-->|hard|") == []


# ---- test_pin_packet_1514
# #1514: the review packet's Pin section lists each pin file as unchanged, changed after the pin, ruled or missing.
ROOT_pin_packet_1514 = Path(__file__).resolve().parents[2]

HEAD_pin_packet_1514 = "## 0d. Pin"

PLAN_pin_packet_1514 = ("# Plan: reshape\n\n**Pin:** tests/test_a.py\n\n"
        "### T1 pin the behaviour\n**Owns:** {owns}\n**Tests:** fast\n\n"
        "### T2 reshape\n**Owns:** src/a.py\n**Tests:** fast\n")

def env_pin_packet_1514() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}

def git_pin_packet_1514(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8", env=env_pin_packet_1514())
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()

def commit_pin_packet_1514(repo: Path, msg: str) -> str:
    git_pin_packet_1514(repo, "add", "-A")
    git_pin_packet_1514(repo, "commit", "-qm", msg)
    return git_pin_packet_1514(repo, "rev-parse", "HEAD")

@pytest.fixture()
def repo_pin_packet_1514(tmp_path: Path) -> Path:
    git_pin_packet_1514(tmp_path, "init", "-q")
    git_pin_packet_1514(tmp_path, "config", "user.name", "T")
    git_pin_packet_1514(tmp_path, "config", "user.email", "t@example.com")
    git_pin_packet_1514(tmp_path, "config", "commit.gpgsign", "false")
    (tmp_path / ".gitignore").write_text(".superlite/\nplan.md\ndesign.md\npacket*.md\ncustom/\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_a():\n    assert 1\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("X = 1\n", encoding="utf-8")
    base = commit_pin_packet_1514(tmp_path, "base")
    (tmp_path / ".superlite").mkdir()
    ledger_pin_packet_1514(tmp_path).write_text(f"# Ledger\n- start {base}\n", encoding="utf-8")
    (tmp_path / ".superlite" / "base.txt").write_text(base, encoding="utf-8")
    return tmp_path

def base_of(repo: Path) -> str:
    return (repo / ".superlite" / "base.txt").read_text(encoding="utf-8")

def ledger_pin_packet_1514(repo: Path) -> Path:
    return repo / ".superlite" / "progress.md"

def write_plan(repo: Path, owns: str = "tests/test_a.py") -> Path:
    p = repo / "plan.md"
    p.write_text(PLAN_pin_packet_1514.format(owns=owns), encoding="utf-8")
    return p

def pin_commit(repo: Path) -> str:
    """The pin task T1 edits tests/test_a.py and commits; the ledger records it as commit_task does."""
    (repo / "tests" / "test_a.py").write_text("def test_a():\n    assert 1 == 1\n", encoding="utf-8")
    sha = commit_pin_packet_1514(repo, "pin")
    with ledger_pin_packet_1514(repo).open("a", encoding="utf-8") as f:
        f.write(f"- commit T1 {sha[:10]} pin\n")
    return sha

def section_pin_packet_1514(repo: Path, plan: Path, base: str | None = None) -> plan_tools.PinReport:
    return plan_tools.pin_section(plan, repo, base, ledger_pin_packet_1514(repo))

def append_line(repo: Path, rel: str = "tests/test_a.py") -> None:
    with (repo / rel).open("a", encoding="utf-8") as f:
        f.write("    assert 2\n")

@pytest.fixture()
def pinned(repo_pin_packet_1514: Path) -> tuple[Path, Path, str]:
    plan = write_plan(repo_pin_packet_1514)
    sha = pin_commit(repo_pin_packet_1514)
    return repo_pin_packet_1514, plan, sha

def test_no_pin_header_gives_an_empty_report(repo_pin_packet_1514):
    plan = repo_pin_packet_1514 / "plan.md"
    plan.write_text("# Plan\n\n### T1 x\n**Owns:** src/a.py\n", encoding="utf-8")
    assert section_pin_packet_1514(repo_pin_packet_1514, plan) == plan_tools.PinReport([], 0, 0)

def test_unchanged(pinned):
    repo, plan, sha = pinned
    r = section_pin_packet_1514(repo, plan)
    assert r.lines[0].startswith(HEAD_pin_packet_1514) and r.lines[-1] == ""
    assert f"Pin point: T1 {sha[:10]}" in r.lines
    assert "- tests/test_a.py: unchanged" in r.lines
    assert (r.open, r.ruled) == (0, 0)

def test_changed_after_pin(pinned):
    repo, plan, _ = pinned
    append_line(repo)
    r = section_pin_packet_1514(repo, plan)
    assert "- tests/test_a.py: changed after the pin (+1 -0)" in r.lines
    assert r.open == 1

def test_changed_ruled(pinned):
    repo, plan, _ = pinned
    append_line(repo)
    with ledger_pin_packet_1514(repo).open("a", encoding="utf-8") as f:
        f.write("- Ruling: pin tests/test_a.py - the reshape renames Store to Repo\n")
    r = section_pin_packet_1514(repo, plan)
    assert "- tests/test_a.py: changed, ruled: the reshape renames Store to Repo" in r.lines
    assert (r.open, r.ruled) == (0, 1)

def test_missing(pinned):
    repo, plan, _ = pinned
    (repo / "tests" / "test_a.py").unlink()
    r = section_pin_packet_1514(repo, plan)
    assert "- tests/test_a.py: missing" in r.lines
    assert r.open == 1

def test_shadow_checkpoint_untracked(pinned):
    repo, plan, _ = pinned
    git_pin_packet_1514(repo, "rm", "-q", "--cached", "tests/test_a.py")
    assert (repo / "tests" / "test_a.py").exists()
    assert "- tests/test_a.py: unchanged" in section_pin_packet_1514(repo, plan).lines
    append_line(repo)
    assert "- tests/test_a.py: changed after the pin (+1 -0)" in section_pin_packet_1514(repo, plan).lines

def test_directory_owner__pin_packet_1514(repo_pin_packet_1514):
    plan = write_plan(repo_pin_packet_1514, owns="tests/")
    sha = pin_commit(repo_pin_packet_1514)
    assert f"Pin point: T1 {sha[:10]}" in section_pin_packet_1514(repo_pin_packet_1514, plan).lines

def test_no_pin_task_uses_base(repo_pin_packet_1514):
    base = base_of(repo_pin_packet_1514)
    plan = write_plan(repo_pin_packet_1514, owns="tests/test_other.py")
    r = section_pin_packet_1514(repo_pin_packet_1514, plan, base)
    assert f"Pin point: base {base[:10]}" in r.lines
    assert "- tests/test_a.py: unchanged" in r.lines
    assert r.open == 0

def test_no_pin_task_falls_back_to_the_start_line(repo_pin_packet_1514):
    base = base_of(repo_pin_packet_1514)
    plan = write_plan(repo_pin_packet_1514, owns="tests/test_other.py")
    assert f"Pin point: base {base[:10]}" in section_pin_packet_1514(repo_pin_packet_1514, plan, None).lines

def new_pin(repo: Path, *, with_source: bool) -> tuple[Path, str]:
    spec = repo / "design.md"
    spec.write_text("**Pin:** tests/test_new.py\n\n# Design\n\n## Understanding\nreshape\n", encoding="utf-8")
    (repo / "tests" / "test_new.py").write_text("def test_new():\n    assert 1\n", encoding="utf-8")
    if with_source:
        (repo / "src" / "a.py").write_text("X = 2\n", encoding="utf-8")
    return spec, commit_pin_packet_1514(repo, "new pin")

def test_new_file_pinned_at_its_commit(repo_pin_packet_1514):
    base = base_of(repo_pin_packet_1514)
    spec, sha = new_pin(repo_pin_packet_1514, with_source=False)
    r = section_pin_packet_1514(repo_pin_packet_1514, spec, base)
    assert f"- tests/test_new.py: unchanged (pinned at {sha[:10]}, the commit that added it)" in r.lines
    assert r.open == 0

def test_new_pin_with_source_change(repo_pin_packet_1514):
    base = base_of(repo_pin_packet_1514)
    spec, sha = new_pin(repo_pin_packet_1514, with_source=True)
    r = section_pin_packet_1514(repo_pin_packet_1514, spec, base)
    assert f"- tests/test_new.py: no pin point (source changed with or before the pin in {sha[:10]})" in r.lines
    assert r.open == 1

def test_new_pin_after_docs_only_commit_ruled(repo_pin_packet_1514):
    base = base_of(repo_pin_packet_1514)
    (repo_pin_packet_1514 / "NOTES.md").write_text("notes\n", encoding="utf-8")
    commit_pin_packet_1514(repo_pin_packet_1514, "docs only")
    spec, sha = new_pin(repo_pin_packet_1514, with_source=False)
    why = "the docs commit is no source change"
    with ledger_pin_packet_1514(repo_pin_packet_1514).open("a", encoding="utf-8") as f:
        f.write(f"- Ruling: pin tests/test_new.py - {why}\n")
    r = section_pin_packet_1514(repo_pin_packet_1514, spec, base)
    assert f"- tests/test_new.py: no pin point (source changed with or before the pin in {sha[:10]}), ruled: {why}" in r.lines
    assert (r.open, r.ruled) == (0, 1)

def test_missing_ruled(pinned):
    repo, plan, _ = pinned
    (repo / "tests" / "test_a.py").unlink()
    with ledger_pin_packet_1514(repo).open("a", encoding="utf-8") as f:
        f.write("- Ruling: pin tests/test_a.py - the test moved to tests/test_b.py\n")
    r = section_pin_packet_1514(repo, plan)
    assert "- tests/test_a.py: missing, ruled: the test moved to tests/test_b.py" in r.lines
    assert (r.open, r.ruled) == (0, 1)

def test_no_pin_point(repo_pin_packet_1514):
    plan = write_plan(repo_pin_packet_1514)
    r = section_pin_packet_1514(repo_pin_packet_1514, plan)
    assert "- tests/test_a.py: no pin point (T1 has no commit in the ledger)" in r.lines
    assert r.open == 1

def test_two_owners__pin_packet_1514(repo_pin_packet_1514):
    plan = repo_pin_packet_1514 / "plan.md"
    plan.write_text("# P\n\n**Pin:** tests/test_a.py, tests/test_b.py\n\n### T1 a\n**Owns:** tests/test_a.py\n\n"
                    "### T2 b\n**Owns:** tests/test_b.py\n", encoding="utf-8")
    r = section_pin_packet_1514(repo_pin_packet_1514, plan)
    assert "- tests/test_a.py: no pin point (owned by T1, T2)" in r.lines
    assert r.open == 2

def test_bad_pin_point_gives_one_failed_line(repo_pin_packet_1514):
    plan = write_plan(repo_pin_packet_1514)
    with ledger_pin_packet_1514(repo_pin_packet_1514).open("a", encoding="utf-8") as f:
        f.write("- commit T1 deadbeefde pin\n")
    r = section_pin_packet_1514(repo_pin_packet_1514, plan)
    failed = [ln for ln in r.lines if ln.startswith("- ")]
    assert len(failed) == 1 and failed[0].startswith("- pin check failed: ")
    assert r.open == 1

def fake_packet(title: str, status: str) -> list[str]:
    return [
        f"# Review packet: {title}",
        "plan: plan.md",
        "This packet has 9 lines and ends with `End of packet (9 lines)`; when one Read stops early, Read on.",
        status,
        "",
    ]

REPORT_pin_packet_1514 = ["## 0d. Pin (tests)", "- tests/test_a.py: changed after the pin (+1 -0)", ""]

OPEN_ONE = "Open items: 1 pin file(s) changed after the pin, missing or without a pin point; 0 ruled (section 0d)."

def test_pin_head_fast_path():
    parts = fake_packet("FAST PATH", "Nothing is open: no open incidents. Reply with a short APPROVED.")
    out = pt_review.pin_head(parts, plan_tools.PinReport(REPORT_pin_packet_1514, 1, 0))
    assert out[0] == "# Review packet: REVIEW REQUIRED (pin changed)"
    assert OPEN_ONE in out
    assert not any(ln.startswith("Nothing is open:") for ln in out)
    ruled = pt_review.pin_head(parts, plan_tools.PinReport(REPORT_pin_packet_1514, 0, 1))
    assert ruled[0] == "# Review packet: REVIEW REQUIRED (pin changed)"
    assert ("Open items: 0 pin file(s) changed after the pin, missing or without a pin point; 1 ruled (section 0d)."
            in ruled)
    calm = pt_review.pin_head(parts, plan_tools.PinReport(REPORT_pin_packet_1514, 0, 0))
    assert calm[0] == "# Review packet: FAST PATH" and calm[3].startswith("Nothing is open:")

def test_pin_head_empty_report_is_identity():
    parts = fake_packet("FAST PATH", "Nothing is open: x")
    assert pt_review.pin_head(parts, plan_tools.PinReport([], 0, 0)) == parts

def test_pin_head_open_items_line():
    parts = fake_packet("REVIEW REQUIRED", "Open items: 2 (incidents 2, probe failures 0). Excerpts are +-12 lines.")
    out = pt_review.pin_head(parts, plan_tools.PinReport(REPORT_pin_packet_1514, 1, 0))
    assert out[0] == "# Review packet: REVIEW REQUIRED"
    assert out[3].startswith("Open items: 2 (") and out[3].endswith(" Pin: 1 open, 0 ruled (section 0d).")

def test_pin_head_cut_diff_line_gains_pin_clause():
    cut = ("Nothing is open, but section 8 cut the diff of changed code files: read each file the `Read in full` "
           "line above names, then review it; the fast path does not apply.")
    parts = fake_packet("REVIEW REQUIRED (code diffs cut)", cut)
    out = pt_review.pin_head(parts, plan_tools.PinReport(REPORT_pin_packet_1514, 1, 0))
    assert out[0] == "# Review packet: REVIEW REQUIRED (code diffs cut)"
    assert out[3] == cut + " Pin: 1 open, 0 ruled (section 0d)."
    ruled = pt_review.pin_head(parts, plan_tools.PinReport(REPORT_pin_packet_1514, 0, 1))
    assert ruled[3] == cut + " Pin: 0 open, 1 ruled (section 0d)."
    calm = pt_review.pin_head(parts, plan_tools.PinReport(REPORT_pin_packet_1514, 0, 0))
    assert calm[0] == "# Review packet: REVIEW REQUIRED (code diffs cut)" and calm[3] == cut

def packet_args_pin_packet_1514(repo: Path, plan: Path, out: Path, flag: str = "--out") -> list[str]:
    return ["packet", "--plan", str(plan), "--root", str(repo), "--base", base_of(repo), flag, str(out),
            "--wait-timeout", "1"]

def test_packet_command(pinned, capsys):
    repo, plan, _ = pinned
    out = repo / "packet.md"
    assert plan_tools.main(packet_args_pin_packet_1514(repo, plan, out)) == 0
    text = out.read_text(encoding="utf-8")
    assert HEAD_pin_packet_1514 in text
    assert capsys.readouterr().out.strip().splitlines()[-1] == "pin: 1 file(s), 0 open, 0 ruled"
    n = len(text.splitlines())
    assert f"This packet has {n} lines" in text and text.endswith(f"End of packet ({n} lines)\n")

    append_line(repo)
    assert plan_tools.main(packet_args_pin_packet_1514(repo, plan, out)) == 0
    last = capsys.readouterr().out.strip().splitlines()[-1]
    assert last.startswith("pin: 1 file(s), 1 open, 0 ruled")
    text = out.read_text(encoding="utf-8")
    flipped = text.startswith("# Review packet: REVIEW REQUIRED (pin changed)")
    assert (flipped and last.endswith("; FAST PATH withdrawn: REVIEW REQUIRED (pin changed)")) or (
        "Pin: 1 open" in text.split("\n## ", 1)[0])
    n = len(text.splitlines())
    assert f"This packet has {n} lines" in text and text.endswith(f"End of packet ({n} lines)\n")

    plan.write_text(plan.read_text(encoding="utf-8").replace("**Pin:** tests/test_a.py\n", ""), encoding="utf-8")
    assert plan_tools.main(packet_args_pin_packet_1514(repo, plan, out)) == 0
    ours = out.read_text(encoding="utf-8")
    assert "pin:" not in capsys.readouterr().out
    plain = repo / "packet-plain.md"
    assert pt_review.main(packet_args_pin_packet_1514(repo, plan, plain)) == 0
    assert ours == plain.read_text(encoding="utf-8")

def test_packet_abbreviated_out(pinned):
    repo, plan, _ = pinned
    custom = repo / "custom" / "p.md"
    assert plan_tools.main(packet_args_pin_packet_1514(repo, plan, custom, flag="--ou")) == 0
    assert HEAD_pin_packet_1514 in custom.read_text(encoding="utf-8")

def pin_block(lines: list[str]) -> list[str]:
    at = next(i for i, x in enumerate(lines) if x.startswith("## 0d. Pin"))
    return lines[at:next(i for i, x in enumerate(lines) if x.startswith("## 1. Open incidents"))]

def test_direct_pt_review_packet_has_pin_section(pinned, capsys):
    repo, plan, _ = pinned
    append_line(repo)
    out = repo / "packet.md"
    assert pt_review.main(packet_args_pin_packet_1514(repo, plan, out)) == 0
    text = out.read_text(encoding="utf-8")
    lines = text.splitlines()
    assert sum(x.startswith("## 0d. Pin") for x in lines) == 1
    assert pin_block(lines)[-1] == ""
    assert lines[0] == "# Review packet: REVIEW REQUIRED (pin changed)"
    assert capsys.readouterr().out.strip().splitlines()[-1] == (
        "pin: 1 file(s), 1 open, 0 ruled; FAST PATH withdrawn: REVIEW REQUIRED (pin changed)")
    n = len(lines)
    assert f"This packet has {n} lines" in text and text.endswith(f"End of packet ({n} lines)\n")

def test_both_entry_points_write_one_identical_packet(pinned):
    repo, plan, _ = pinned
    append_line(repo)
    a, b = repo / "packet-a.md", repo / "packet-b.md"
    assert plan_tools.main(packet_args_pin_packet_1514(repo, plan, a)) == 0
    assert pt_review.main(packet_args_pin_packet_1514(repo, plan, b)) == 0
    assert a.read_bytes() == b.read_bytes()
    assert a.read_text(encoding="utf-8").count("\n## 0d. Pin") == 1

def test_ruled_pin_flips_fast_path(pinned):
    repo, plan, _ = pinned
    append_line(repo)
    with ledger_pin_packet_1514(repo).open("a", encoding="utf-8") as f:
        f.write("- Ruling: pin tests/test_a.py - renamed\n")
    out = repo / "packet.md"
    assert pt_review.main(packet_args_pin_packet_1514(repo, plan, out)) == 0
    lines = out.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "# Review packet: REVIEW REQUIRED (pin changed)"
    assert ("Open items: 0 pin file(s) changed after the pin, missing or without a pin point; 1 ruled (section 0d)."
            in lines[:12])

def test_open_incident_gains_pin_clause(pinned):
    import json
    repo, plan, _ = pinned
    entry = {"file": "src/a.py", "line": 1, "kind": "exception", "resolution": "open", "context": "boom",
             "agent": "package-reviewer"}
    (repo / ".superlite" / "incidents.jsonl").write_text(json.dumps(entry) + "\n", encoding="utf-8")
    append_line(repo)
    out = repo / "packet.md"
    assert pt_review.main(packet_args_pin_packet_1514(repo, plan, out)) == 0
    head = out.read_text(encoding="utf-8").split("\n## ", 1)[0].splitlines()
    line = next(x for x in head if x.startswith("Open items: 1 ("))
    assert line.endswith(" Pin: 1 open, 0 ruled (section 0d).")

def test_no_pin_line_prints_nothing(repo_pin_packet_1514, capsys):
    plan = repo_pin_packet_1514 / "plan.md"
    plan.write_text("# Plan\n\n### T1 x\n**Owns:** src/a.py\n**Tests:** fast\n", encoding="utf-8")
    out = repo_pin_packet_1514 / "packet.md"
    assert pt_review.main(packet_args_pin_packet_1514(repo_pin_packet_1514, plan, out)) == 0
    assert "## 0d." not in out.read_text(encoding="utf-8")
    assert not any(x.startswith("pin:") for x in capsys.readouterr().out.splitlines())

def wrote_line(capsys) -> str:
    return next(x for x in capsys.readouterr().out.splitlines() if x.startswith("wrote "))

def test_wrote_line_after_pin_only_flip(pinned, capsys):
    repo, plan, _ = pinned
    append_line(repo)
    assert pt_review.main(packet_args_pin_packet_1514(repo, plan, repo / "packet.md")) == 0
    line = wrote_line(capsys)
    assert line.endswith("- 1 open item(s)") and "FAST PATH" not in line

def test_wrote_line_counts_pin_and_incident(pinned, capsys):
    import json
    repo, plan, _ = pinned
    entry = {"file": "src/a.py", "line": 1, "kind": "exception", "resolution": "open", "context": "boom",
             "agent": "package-reviewer"}
    (repo / ".superlite" / "incidents.jsonl").write_text(json.dumps(entry) + "\n", encoding="utf-8")
    append_line(repo)
    assert pt_review.main(packet_args_pin_packet_1514(repo, plan, repo / "packet.md")) == 0
    assert wrote_line(capsys).endswith("- 2 open item(s)")

def test_inline_spec_pin_and_custom_ledger(pinned, capsys):
    repo, _, _ = pinned
    design = repo / ".superlite" / "design.md"
    design.write_text("**Pin:** tests/test_a.py\n\n# Design\n\n## 1. Intent\nreshape\n", encoding="utf-8")
    (repo / "custom").mkdir()
    led = repo / "custom" / "ledger.md"
    led.write_text(f"- start {base_of(repo)}\n- Ruling: pin tests/test_a.py - renamed\n", encoding="utf-8")
    append_line(repo)
    out = repo / "packet.md"
    args = ["packet", "--inline", "--spec", str(design), "--root", str(repo), "--base", base_of(repo),
            "--ledger", str(led), "--out", str(out), "--wait-timeout", "1"]
    assert pt_review.main(args) == 0
    lines = out.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "# Review packet: REVIEW REQUIRED (inline build)"
    assert sum(x.startswith("## 0d. Pin") for x in lines) == 1
    head = lines[:next(i for i, x in enumerate(lines) if x.startswith("## "))]
    assert next(x for x in head if x.startswith("Open items: ")).endswith(" Pin: 0 open, 1 ruled (section 0d).")
    assert capsys.readouterr().out.strip().splitlines()[-1] == "pin: 1 file(s), 0 open, 1 ruled"

def test_pin_count_survives_a_failed_check(repo_pin_packet_1514, capsys):
    plan = repo_pin_packet_1514 / "plan.md"
    plan.write_text("# P\n\n**Pin:** tests/test_a.py, tests/test_b.py\n\n### T1 pin\n**Owns:** tests/test_a.py, "
                    "tests/test_b.py\n**Tests:** fast\n", encoding="utf-8")
    with ledger_pin_packet_1514(repo_pin_packet_1514).open("a", encoding="utf-8") as f:
        f.write("- commit T1 deadbeefde pin\n")
    assert pt_review.main(packet_args_pin_packet_1514(repo_pin_packet_1514, plan, repo_pin_packet_1514 / "packet.md")) == 0
    assert capsys.readouterr().out.strip().splitlines()[-1].startswith("pin: 2 file(s), 1 open, 0 ruled")

def test_pin_section_counts_toward_the_cap(pinned):
    repo, plan, _ = pinned
    report = section_pin_packet_1514(repo, plan)
    assert report.files == 1
    out = repo / "packet.md"
    assert pt_review.main([*packet_args_pin_packet_1514(repo, plan, out), "--max-tokens", "2000"]) == 0
    lines = out.read_text(encoding="utf-8").splitlines()
    at = next(i for i, x in enumerate(lines) if x.startswith("## 1. Open incidents"))
    assert lines[at - len(report.lines):at] == report.lines

def test_pin_section_forces_the_diff_trim(pinned):
    repo, plan, _ = pinned
    (repo / "src" / "a.py").write_text("".join(f"X{i} = {i}  # {'pad ' * 12}\n" for i in range(400)), encoding="utf-8")
    report = section_pin_packet_1514(repo, plan)
    bare = repo / "bare.md"
    bare.write_text(plan.read_text(encoding="utf-8").replace("**Pin:** tests/test_a.py\n", ""), encoding="utf-8")

    def packet(p: Path, name: str) -> list[str]:
        out = repo / name
        assert pt_review.main([*packet_args_pin_packet_1514(repo, p, out), "--max-tokens", "1450"]) == 0
        return out.read_text(encoding="utf-8").splitlines()

    shown = lambda ls: sum(x.startswith("+X") for x in ls)  # noqa: E731
    with_pin, without = packet(plan, "packet.md"), packet(bare, "packet2.md")
    assert shown(without) < 400 and shown(with_pin) < shown(without)  # the pin section took room from the diff
    at = next(i for i, x in enumerate(with_pin) if x.startswith("## 1. Open incidents"))
    assert with_pin[at - len(report.lines):at] == report.lines


# ---- test_prime_standing_note_738
# Every prime kind carries the standing note of briefs/lead.md once (#738).
L1, L2 = "    first rule of main", "    second rule of main"

def lead_prime_standing_note_738(root, text):
    (root / ".superlite" / "briefs").mkdir(parents=True, exist_ok=True)
    (root / ".superlite" / "briefs" / "lead.md").write_text(text, encoding="utf-8")
    return root / ".superlite"

def kinds(plan, sd):
    old = routing.read_tiers
    routing.read_tiers = lambda _p: {t: "haiku" for t in ("T1", "T2", "T3", "T4")}
    try:
        return [build_prime.build_slim(str(plan), sd), build_prime.build(str(plan), None, [], sd), build_prime.build_mini(str(plan), "haiku", sd)]
    finally:
        routing.read_tiers = old

def test_slim_full_mini_carry_the_note(tmp_path):
    plan = make(tmp_path)
    sd = lead_prime_standing_note_738(tmp_path, f"# Lead\n{bb.NOTE_HEAD}\n{L1}\n{L2}\nother\n")
    for data in kinds(plan, sd):
        text = data.decode("utf-8")
        assert text.count("## Standing note") == 1
        assert text.count(L1) == 1 and text.count(L2) == 1
        assert text.index("Rules:") < text.index("## Standing note")

def test_no_lead_md_prime_unchanged(tmp_path):
    plan = make(tmp_path)
    sd = tmp_path / ".superlite"
    without = kinds(plan, sd)
    lead_prime_standing_note_738(tmp_path, "# Lead\nno note line here\n")
    assert kinds(plan, sd) == without
    assert all(b"Standing note" not in x for x in without)

def test_note_section_text(tmp_path):
    sd = lead_prime_standing_note_738(tmp_path, f"{bb.NOTE_HEAD}\n{L1}\n")
    assert build_prime.note_section(sd) == f"## Standing note\n\n{bb.NOTE_HEAD}\n{L1}"
    assert build_prime.note_section(tmp_path / "none") == ""


# ---- test_prime_corrections
# Every prime kind carries the project corrections once, after the standing note; finish names the file.
FINISH = "finish"

def put_prime_corrections(root, *items):
    for it in items:
        assert corrections.add(root, it, commit=False)[0] == 0

def test_slim_prime_has_corrections_after_the_standing_note(tmp_path):
    plan = make(tmp_path)
    sd = lead_prime_standing_note_738(tmp_path, f"# Lead\n{bb.NOTE_HEAD}\n    first rule of main\n")
    put_prime_corrections(tmp_path, "Use uv, never pip")
    text = build_prime.build_slim(str(plan), sd).decode("utf-8")
    assert text.index("## Standing note") < text.index(HEAD) < text.index("## Background")
    assert "- Use uv, never pip" in text

def test_mini_and_full_primes_have_the_section(tmp_path):
    plan = make(tmp_path)
    sd = lead_prime_standing_note_738(tmp_path, f"# Lead\n{bb.NOTE_HEAD}\n    first rule of main\n")
    put_prime_corrections(tmp_path, "Use uv, never pip")
    for data in kinds(plan, sd):
        text = data.decode("utf-8")
        assert text.count(HEAD) == 1
        assert text.index("## Standing note") < text.index(HEAD)

def test_corrections_follow_read_first_when_there_is_no_note(tmp_path):
    plan = make(tmp_path)
    put_prime_corrections(tmp_path, "Use uv, never pip")
    for data in kinds(plan, tmp_path / ".superlite"):
        text = data.decode("utf-8")
        assert text.count(HEAD) == 1 and text.index("Rules:") < text.index(HEAD)

def test_prime_without_the_file_has_no_section(tmp_path):
    plan = make(tmp_path)
    for data in kinds(plan, tmp_path / ".superlite"):
        assert b"## Corrections" not in data

def test_prime_survives_a_corrections_error(tmp_path, monkeypatch):
    plan = make(tmp_path)
    put_prime_corrections(tmp_path, "Use uv, never pip")

    def boom(_root):
        raise RuntimeError("boom")

    monkeypatch.setattr(corrections, "section", boom)
    for data in kinds(plan, tmp_path / ".superlite"):
        assert data and b"## Corrections" not in data

def summary_prime_corrections(tmp_path):
    led = tmp_path / "progress.md"
    led.write_text("", encoding="utf-8")
    return run_slim_prime(FINISH, "--ledger", led, "--log", tmp_path / "incidents.jsonl", cwd=tmp_path).out

def test_finish_summary_names_corrections(tmp_path):
    assert "corrections: 0 lines, 0/2048 bytes" in summary_prime_corrections(tmp_path)
    put_prime_corrections(tmp_path, "Use uv, never pip", "German UI strings")
    n = (tmp_path / corrections.FILE).stat().st_size
    assert (f"corrections: 2 lines, {n}/2048 bytes (docs/superlite/corrections.md); a user correction from this run "
            'that later runs need: sl corrections add "<rule>"') in summary_prime_corrections(tmp_path)

def test_finish_summary_singular_for_one_correction(tmp_path):
    put_prime_corrections(tmp_path, "Use uv, never pip")
    out = summary_prime_corrections(tmp_path)
    assert "corrections: 1 line, " in out and "1 lines" not in out


# ---- test_prime_root
# The prime names the run's root folder on one `Root:` line; the agent files tell agents to cd there.
AGENTS_prime_root = SCRIPTS_brief_corrections.parents[2] / "agents"

OWNED = ["implementer", "implementer-haiku", "implementer-opus", "fixer-sonnet", "fixer-sonnet-high", "fixer-opus", "package-reviewer"]

def build(tmp_path, plan, *extra):
    out = tmp_path / "p.md"
    cp = run_slim_prime(BUILD_PRIME, "--plan", plan, "--out", out, *extra, cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    return out.read_text(encoding="utf-8")

def test_root_line_in_every_prime_kind(tmp_path):
    plan = make(tmp_path)
    for extra in ((), ("--tier", "haiku"), ("--prime", "full")):
        text = build(tmp_path, plan, *extra)
        lines = text.split("\n")
        hits = [i for i, ln in enumerate(lines) if re.match(r"^Root: /", ln)]
        first_h2 = next(i for i, ln in enumerate(lines) if ln.startswith("## "))
        assert len(hits) == 1, extra
        assert hits[0] < first_h2, extra

def test_root_is_the_plans_toplevel(tmp_path):
    repo = tmp_path / "repo"
    (repo / "docs" / "plans").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    plan = make(repo / "docs" / "plans", stable=None)
    text = build(tmp_path, plan)
    assert f"\nRoot: {repo.resolve().as_posix()}\n" in text
    outside = tmp_path / "loose"
    outside.mkdir()
    plan2 = make(outside, stable=None)
    import sys
    from superlite.workflow import plan_tools
    want = plan_tools.stable_root(str(plan2)).resolve().as_posix()
    assert f"\nRoot: {want}\n" in build(tmp_path, plan2)

def test_agent_files_name_root():
    for name in OWNED:
        t = (AGENTS_prime_root / f"{name}.md").read_text(encoding="utf-8")
        assert "Root:" in t and "`cd`" in t, name


# ---- test_prime_stale_1380
NOTE_prime_stale_1380 = "Global constraints changed after your prime was built; this section is current and wins over your prime's."

@pytest.fixture
def plan(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    (proj / ".git").mkdir(parents=True)
    monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    p = make_plan(proj, [{"id": "T1", "owns": "src/a.py"}, {"id": "T2", "owns": "src/b.py"}])
    p.write_text(p.read_text(encoding="utf-8") + "\n## Global constraints\n\n- keep a.py\n", encoding="utf-8")
    return p

def edit(p):
    p.write_text(p.read_text(encoding="utf-8").replace("- keep a.py", "- drop a.py from T2"), encoding="utf-8")

def test_build_prime_writes_digest(plan):
    assert build_prime.main(["--plan", str(plan)]) == 0
    f = state.plan_dir(str(plan)) / "prime-constraints.sha256"
    assert f.read_text(encoding="utf-8").strip() == build_prime.constraints_digest(plan_tools.Plan.load(str(plan)))
    assert len(f.read_text(encoding="utf-8").splitlines()) == 1

def test_prime_stale_after_constraint_edit(plan):
    build_prime.main(["--plan", str(plan)])
    assert build_prime.prime_stale(str(plan)) is False
    edit(plan)
    assert build_prime.prime_stale(str(plan)) is True
    build_prime.main(["--plan", str(plan)])
    assert build_prime.prime_stale(str(plan)) is False

def test_prime_stale_without_prime(plan):
    assert build_prime.prime_stale(str(plan)) is False
    d = state.plan_dir(str(plan))
    d.mkdir(parents=True, exist_ok=True)
    (d / "prime.md").write_text("x", encoding="utf-8")
    assert build_prime.prime_stale(str(plan)) is False
    assert build_prime.prime_stale(str(plan.parent / "missing.md")) is False

def test_task_prints_current_constraints_when_stale(plan, capsys):
    build_prime.main(["--plan", str(plan)])
    capsys.readouterr()
    task_mod.main(["T2", "--plan", str(plan)])
    before = capsys.readouterr().out
    assert NOTE_prime_stale_1380 not in before and "- drop a.py from T2" not in before
    assert "`sl task T2 --constraints`" in before
    edit(plan)
    task_mod.main(["T2", "--plan", str(plan)])
    after = capsys.readouterr().out
    assert NOTE_prime_stale_1380 in after and "- drop a.py from T2" in after
    assert after.index("## Global constraints") < after.index(NOTE_prime_stale_1380) < after.index("- drop a.py")

@pytest.mark.parametrize("flags", [["--tier", "haiku"], ["--prime", "mini"]])
def test_mini_only_build_keeps_prime_stale(plan, flags):
    build_prime.main(["--plan", str(plan)])
    edit(plan)
    assert build_prime.prime_stale(str(plan)) is True
    build_prime.main(["--plan", str(plan), *flags])
    assert build_prime.prime_stale(str(plan)) is True
    build_prime.main(["--plan", str(plan)])
    assert build_prime.prime_stale(str(plan)) is False


# ---- test_prime_tree_rule_784
# #784: every prime kind says to edit only under Root and that a dirty git status is the run's normal state.
OWNS = "- Build only what your task owns (its `Owns` files). Never edit other files."

FULL_prime_tree_rule_784 = [
    "- Edit only files under Root (above), by absolute paths that start with Root. A copy of the same file elsewhere "
    "(the main checkout, the folder that holds sl) is not yours, even when your shell's cwd is there.",
    "- `git status` showing files changed against HEAD is the run's normal state (other tasks' and the coordinator's "
    "uncommitted work), never stale files: never revert, restore or stash a file you did not change. `git checkout`, "
    "`git restore` and `git stash` are denied to workers; undo your own edit by editing it back.",
]

MINI = ("- Edit only files under Root, by absolute paths. A dirty `git status` is the run's normal state: never revert, "
        "restore or stash a file you did not change (`git checkout`, `git restore` and `git stash` are denied).")

@pytest.mark.parametrize("pre", [bp.PREAMBLE, bp.PREAMBLE_SLIM])
def test_full_and_slim_carry_both_rules_after_the_owns_rule(pre):
    lines = pre.splitlines()
    i = lines.index(OWNS)
    assert lines[i + 1:i + 3] == FULL_prime_tree_rule_784

def test_mini_carries_the_short_rule_only():
    lines = bp.PREAMBLE_MINI.splitlines()
    i = lines.index(OWNS)
    assert lines[i + 1] == MINI
    assert FULL_prime_tree_rule_784[0] not in lines and FULL_prime_tree_rule_784[1] not in lines

@pytest.mark.parametrize("pre", [bp.PREAMBLE, bp.PREAMBLE_SLIM, bp.PREAMBLE_MINI])
def test_rules_sit_after_the_root_slot(pre):
    assert pre.index("\n\nRules:") < pre.index("Edit only files under Root")


# ---- test_prime_trim_914
# The slim prime lists each stable task's title and Owns only; the standing note drops lines the constraints already print (#914).
def slim_text(plan, sd=None):
    return build_prime.build_slim(str(plan), sd).decode("utf-8")

def test_slim_prime_lists_title_and_owns_only(tmp_path):
    text = slim_text(make(tmp_path))
    tasks = text.split("## Stable tasks")[1]
    assert "### T1 " in tasks and tasks.count("Owns: ") == 3
    for bad in ("After: T1", "Produces: alpha.Parse", "Consumes: alpha.Parse"):
        assert bad not in tasks
    assert not [ln for ln in tasks.splitlines() if ln.startswith(("After:", "Produces:", "Consumes:"))]
    assert "### T4" not in tasks  # unstable task stays out

def test_slim_prime_points_at_sl_task(tmp_path):
    text = slim_text(make(tmp_path))
    assert "## Stable tasks: titles and files" in text
    assert "(any task id, not only yours)" in text
    assert "purpose, dependencies, interfaces" not in text
    assert "Code to the Consumes and Produces lines of your task (`sl task Tn` prints them)." in text
    assert "interfaces below" not in text

def test_slim_prime_is_smaller(tmp_path):
    plan = make(tmp_path)
    new = slim_text(plan)
    added = new + "After: T1, T2\nProduces: alpha.Parse(text string) (Doc, error)\nConsumes: alpha.Lex(text string) []Tok (T2)\n"
    assert len(new) < len(added)

def test_haiku_prime_keeps_interfaces(tmp_path):
    plan = make(tmp_path)
    old = routing.read_tiers
    routing.read_tiers = lambda _p: {t: "haiku" for t in ("T1", "T2", "T3", "T4")}
    try:
        text = build_prime.build_mini(str(plan), "haiku").decode("utf-8")
    finally:
        routing.read_tiers = old
    assert "Produces: alpha.Parse(text string) (Doc, error)" in text

def test_standing_note_not_printed_twice(tmp_path):
    plan = make(tmp_path)
    sd = lead_prime_standing_note_738(tmp_path, f"# Lead\n{bb.NOTE_HEAD}\n    - Never import across packages.\n")
    text = slim_text(plan, sd)
    assert text.count("Never import across packages.") == 1
    assert "- Never import across packages." in text.split("## Global constraints")[1]
    assert "## Standing note" in text and bb.NOTE_HEAD in text
    assert build_prime.note_section(sd, skip=(bb.NOTE_HEAD, "- Never import across packages.")) == ""

def test_standing_note_other_lines_stay(tmp_path):
    plan = make(tmp_path)
    sd = lead_prime_standing_note_738(tmp_path, f"# Lead\n{bb.NOTE_HEAD}\n    unrelated rule of main\n")
    text = slim_text(plan, sd)
    assert "## Standing note" in text and "unrelated rule of main" in text


# ---- test_prime_worker_rules_1310
# Every prime kind and every review brief copy the lead brief's "copy this sentence into every worker brief." sentences (#1310).
BUILDS = "Builds: the verdict is `sl run_tests`; copy this sentence into every worker brief."

SIMS_prime_worker_rules_1310 = "Simulators: S; copy this sentence into every worker brief."

RULES = "## Worker rules (from the lead brief)\n\n"

NOTE_prime_worker_rules_1310 = f"{bb.NOTE_HEAD}\n    first rule of main"

LEAD_prime_worker_rules_1310 = f"# Lead\n{NOTE_prime_worker_rules_1310}\nBuild: x, the test layers. {BUILDS}\n{SIMS_prime_worker_rules_1310}\nOther.\n"

def lead_prime_worker_rules_1310(sd, text=LEAD_prime_worker_rules_1310):
    (sd / "briefs").mkdir(parents=True, exist_ok=True)
    (sd / "briefs" / "lead.md").write_text(text, encoding="utf-8")
    return sd

def constrain(plan, *lines):
    old = "- Numbers are always float64.\n"
    plan.write_text(plan.read_text(encoding="utf-8").replace(old, old + "".join(x + "\n" for x in lines), 1), encoding="utf-8")

def check_placed(text, after):
    assert text.count(RULES) == 1
    assert f"## Standing note\n\n{NOTE_prime_worker_rules_1310}\n\n{RULES}{BUILDS}\n{SIMS_prime_worker_rules_1310}\n\n" in text
    assert text.index(RULES) < text.index(HEAD) < text.index(after)

def test_rules_section_text(tmp_path):
    sd = lead_prime_worker_rules_1310(tmp_path / ".superlite", SIMS_prime_worker_rules_1310 + "\n")
    assert build_prime.rules_section(sd) == RULES + SIMS_prime_worker_rules_1310
    assert build_prime.rules_section(sd, skip=[f"- {SIMS_prime_worker_rules_1310}"]) == ""
    assert build_prime.rules_section(None) == ""
    assert build_prime.rules_section(tmp_path / "none") == ""

def test_slim_prime_rules_after_note(tmp_path):
    plan = make(tmp_path)
    sd = lead_prime_worker_rules_1310(tmp_path / ".superlite")
    put_prime_corrections(tmp_path, "Use uv, never pip")
    check_placed(build_prime.build_slim(str(plan), sd).decode("utf-8"), "## Background")

def test_full_prime_rules(tmp_path):
    plan = make(tmp_path)
    sd = lead_prime_worker_rules_1310(tmp_path / ".superlite")
    put_prime_corrections(tmp_path, "Use uv, never pip")
    check_placed(build_prime.build(str(plan), None, [], sd).decode("utf-8"), "## Plan")

def test_mini_prime_rules(tmp_path):
    plan = make(tmp_path)
    sd = lead_prime_worker_rules_1310(tmp_path / ".superlite")
    put_prime_corrections(tmp_path, "Use uv, never pip")
    check_placed(build_prime.build_mini(str(plan), "haiku", sd).decode("utf-8"), "## Constraints")

def test_rules_stand_alone_without_a_standing_note(tmp_path):
    plan = make(tmp_path)
    sd = lead_prime_worker_rules_1310(tmp_path / ".superlite", SIMS_prime_worker_rules_1310 + "\n")
    for data in kinds(plan, sd):
        text = data.decode("utf-8")
        assert f"{RULES}{SIMS_prime_worker_rules_1310}\n\n" in text and "## Standing note" not in text
        assert text.index("Rules:") < text.index(RULES)

def test_rules_skip_constraint_duplicate(tmp_path):
    plan = make(tmp_path)
    constrain(plan, f"- {SIMS_prime_worker_rules_1310}")
    sd = lead_prime_worker_rules_1310(tmp_path / ".superlite")
    for data in kinds(plan, sd):
        text = data.decode("utf-8")
        assert f"{RULES}{BUILDS}\n\n" in text
        assert text.count(SIMS_prime_worker_rules_1310) == 1

def test_rules_skip_sentence_inside_a_longer_constraint_line(tmp_path):
    plan = make(tmp_path)
    constrain(plan, f"- Build: x, the test layers. {BUILDS}")
    sd = lead_prime_worker_rules_1310(tmp_path / ".superlite")
    for data in kinds(plan, sd):
        text = data.decode("utf-8")
        assert f"{RULES}{SIMS_prime_worker_rules_1310}\n\n" in text
        assert text.count(BUILDS) == 1

def test_rules_all_duplicates_no_section(tmp_path):
    plan = make(tmp_path)
    constrain(plan, f"- {BUILDS}", f"- {SIMS_prime_worker_rules_1310}")
    sd = lead_prime_worker_rules_1310(tmp_path / ".superlite")
    for data in kinds(plan, sd):
        assert b"## Worker rules" not in data

def test_no_lead_md_prime_unchanged__prime_worker_rules_1310(tmp_path):
    plan = make(tmp_path)
    sd = tmp_path / ".superlite"
    without = kinds(plan, None)
    assert kinds(plan, sd) == without
    lead_prime_worker_rules_1310(sd, "# Lead\nno rule here\n")
    assert kinds(plan, sd) == without
    assert all(b"## Worker rules" not in x for x in without)

def review(rw, *a):
    assert fleet.main(["spawn", "--for-review", "T3", "--plan", str(rw.plan), *a]) == 0
    return (rw.sd / "briefs" / "review-T3.md").read_text(encoding="utf-8")

def test_review_brief_rules_before_coordinator_notes(rw):  # noqa: F811
    lead_prime_worker_rules_1310(rw.sd)
    (rw.sd / "notes.txt").write_text("my note", encoding="utf-8")
    text = review(rw, "--note", str(rw.sd / "notes.txt"))
    assert f"\n\n{NOTE_prime_worker_rules_1310}\n\n{BUILDS}\n{SIMS_prime_worker_rules_1310}\n\n## Coordinator notes\n\n" in text
    assert text.count(BUILDS) == 1 and text.count(SIMS_prime_worker_rules_1310) == 1
    assert text.endswith("my note\n")

def test_review_brief_rules_without_standing_note(rw):  # noqa: F811
    plain = review(rw)
    lead_prime_worker_rules_1310(rw.sd, SIMS_prime_worker_rules_1310 + "\n")
    assert review(rw) == plain.rstrip("\n") + f"\n\n{SIMS_prime_worker_rules_1310}\n"

def test_review_brief_without_lead_md_unchanged(rw):  # noqa: F811
    plain = review(rw)
    lead_prime_worker_rules_1310(rw.sd, "# Lead\nno rule here\n")
    assert review(rw) == plain
    assert "worker brief" not in plain

def test_unreadable_note_is_refused_without_traceback(rw, capsys):  # noqa: F811
    note = rw.sd / "notes.txt"
    note.write_bytes(b"\xff\xfe bad")
    assert fleet.main(["spawn", "--for-review", "T3", "--plan", str(rw.plan), "--note", str(note)]) == 2
    assert f"error: cannot read note {note.resolve()}: " in capsys.readouterr().err
    assert not (rw.sd / "briefs" / "review-T3.md").exists()


# ---- test_pt_review
# Tests for scripts/pt_review.py: adapter, packet, contract.
FIXTURE = FIXTURES / "review_basic"

_spec_pt_review = importlib.util.spec_from_file_location("pt_review", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_review_pt_review = importlib.util.module_from_spec(_spec_pt_review)

sys.modules["pt_review"] = pt_review_pt_review

_spec_pt_review.loader.exec_module(pt_review_pt_review)

CONSUMER_TEST = textwrap.dedent('''\
    import os


    def test_runs_against_real_producer():
        assert os.environ.get("SUPERLITE_REAL") == "1"
''')

SUB_TEST = textwrap.dedent('''\
    import os

    import subpkg


    def test_sub_package_with_real_producer():
        assert subpkg.VALUE == 42
        assert os.environ.get("SUPERLITE_REAL") == "1"
''')

def sub_consumer(proj: Path, cmd: str | None, test: str = SUB_TEST) -> None:
    """T3 owns sub/tests/test_sub.py; its package sub/subpkg imports only from sub/."""
    (proj / "sub" / "subpkg").mkdir(parents=True)
    (proj / "sub" / "subpkg" / "__init__.py").write_text("VALUE = 42\n", encoding="utf-8")
    (proj / "sub" / "tests").mkdir()
    (proj / "sub" / "tests" / "test_sub.py").write_text(test, encoding="utf-8")
    tests = f"\n**Tests:** fast cmd={cmd}" if cmd else ""
    edit_pt_review(proj / "plan.md", "**Owns:** src/minisheet/static/index.html, tests/test_ui.py",
         "**Owns:** src/minisheet/static/index.html, sub/tests/test_sub.py" + tests)

def sub_cmd() -> str:
    return f"cd sub && {shlex.quote(sys.executable)} -m pytest -q -p no:cacheprovider tests"

@pytest.fixture()
def proj_pt_review(tmp_path: Path) -> Path:
    dest = tmp_path / "proj"
    shutil.copytree(FIXTURE, dest)
    return dest

def run_pt_review(*argv: str) -> int:
    return pt_review_pt_review.main(list(argv))

def edit_pt_review(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, f"{old!r} not in {path}"
    path.write_text(text.replace(old, new), encoding="utf-8")

def packet_pt_review(proj: Path, log: Path | None = None, **extra: str) -> tuple[int, str]:
    out = proj / "packet.md"
    argv = ["packet", "--plan", str(proj / "plan.md"), "--root", str(proj),
            "--log", str(log or proj / "incidents.jsonl"), "--out", str(out)]
    for k, v in extra.items():
        argv += [f"--{k.replace('_', '-')}", v]
    rc = run_pt_review(*argv)
    return rc, out.read_text(encoding="utf-8")

def write_log_pt_review(path: Path, entries: list[dict]) -> None:
    path.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")

def verified(file: str, context: str) -> dict:
    return {"file": file, "line": 0, "context": context, "agent": "probe_run", "kind": "verified"}

# ----------------------------------------------------------------------------- adapter
def make_pkg(root: Path) -> None:
    pkg = root / "src" / "pkg"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "mod.py").write_text("def fn(text):\n    return text.upper()\n", encoding="utf-8")
    (pkg / "__main__.py").write_text(
        "import sys\nprint('hello', ' '.join(sys.argv[1:]), sys.stdin.read().strip())\n", encoding="utf-8")

def test_adapter_from_probe_entry(tmp_path: Path):
    make_pkg(tmp_path)
    plan = tmp_path / "plan.md"
    plan.write_text("**Probe entry:** call=pkg.mod.fn · run=python -m pkg\n", encoding="utf-8")
    out = tmp_path / ".superlite" / "probes" / "adapter.py"
    assert run_pt_review("adapter", "--plan", str(plan), "--root", str(tmp_path), "--out", str(out)) == 0
    src = out.read_text(encoding="utf-8")
    assert "pkg.mod.fn" in src and "python -m pkg" in src
    spec = importlib.util.spec_from_file_location("probe_adapter", out)
    adapter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    assert adapter.call("abc") == "ABC"
    rc, so, _err = adapter.run(["x", "y"], stdin="in")
    assert rc == 0 and so.strip() == "hello x y in"
    assert not hasattr(adapter, "request")  # no serve= entry, no server kind

def test_adapter_serve_request(proj_pt_review: Path):
    out = proj_pt_review / "adapter.py"
    assert run_pt_review("adapter", "--plan", str(proj_pt_review / "plan.md"), "--root", str(proj_pt_review), "--out", str(out)) == 0
    spec = importlib.util.spec_from_file_location("probe_adapter_srv", out)
    adapter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    try:
        assert adapter.request("POST", "/api/cells", {"ref": "A1", "raw": "x"}) == (200, {"cells": {"A1": "x"}})
        status, body = adapter.request("GET", "/nope")
        assert status == 404 and body == {"error": "not found"}
    finally:
        adapter.close()
        for name in [n for n in sys.modules if n.split(".")[0] in ("minisheet",)]:
            del sys.modules[name]
        sys.path[:] = [p for p in sys.path if not p.startswith(str(proj_pt_review))]

def test_adapter_without_entries_exits_0(tmp_path: Path, capsys):
    plan = tmp_path / "plan.md"
    plan.write_text("# nothing here\n", encoding="utf-8")
    assert run_pt_review("adapter", "--plan", str(plan), "--out", str(tmp_path / "a.py")) == 0
    assert "adapter: no Probe entry lines; probes skipped" in capsys.readouterr().out
    assert not (tmp_path / "a.py").exists()

# ----------------------------------------------------------------------------- packet
def test_packet_lists_open_and_uncovered(proj_pt_review: Path):
    rc, text = packet_pt_review(proj_pt_review)
    assert rc == 0
    assert "REVIEW REQUIRED" in text and "FAST PATH" not in text.splitlines()[0]
    # the open incident, with a +-12 line excerpt around workbook.py:8
    assert "src/minisheet/workbook.py:8" in text
    assert "def set(self, ref: str, raw: str)" in text
    # minisheet has a verified `state` entry but no `deep`; sitegen has no `encoding`
    assert "package minisheet: no `verified` entry for category `deep`" in text
    assert "package minisheet: no `verified` entry for category `state`" not in text
    assert "package sitegen: no `verified` entry for category `encoding`" in text
    # the fixed, high-confidence incident is not open
    assert "off-by-one" not in text

def test_packet_repeated_location_ranks_first(proj_pt_review: Path):
    log = proj_pt_review / "log.jsonl"
    write_log_pt_review(log, [
        {"file": "src/minisheet/workbook.py", "line": 8, "context": "unresolved guess", "kind": "assumption"},
        {"file": "src/minisheet/evaluator.py", "line": 8, "context": "first", "kind": "exception",
         "resolution": "fixed", "confidence": "high"},
        {"file": "src/minisheet/evaluator.py", "line": 8, "context": "second", "kind": "exception",
         "resolution": "fixed", "confidence": "high"},
    ])
    _rc, text = packet_pt_review(proj_pt_review, log)
    assert text.index("src/minisheet/evaluator.py:8") < text.index("src/minisheet/workbook.py:8")
    assert "repeated" in text

def test_packet_contract_mismatch(proj_pt_review: Path):
    edit_pt_review(proj_pt_review / "src/minisheet/evaluator.py", "def evaluate(formula: str, get_cell)", "def evaluate(formula: str)")
    _rc, text = packet_pt_review(proj_pt_review)
    assert "missing parameter 'get_cell'" in text
    assert "src/minisheet/evaluator.py:" in text
    assert "1 mismatch(es)" in text
    # excerpt of the real definition
    assert "def evaluate(formula: str)" in text

def test_packet_probe_failures_and_tests(proj_pt_review: Path):
    probes = proj_pt_review / "probes"
    probes.mkdir()
    (probes / "probe-results.json").write_text(json.dumps({"results": [
        {"category": "deep", "file": "src/minisheet/evaluator.py", "line": 8, "status": "crash",
         "detail": "RecursionError at depth 2000"},
        {"category": "numeric", "file": "src/minisheet/evaluator.py", "line": 8, "status": "pass"},
    ]}), encoding="utf-8")
    tests = proj_pt_review / "tests.json"
    tests.write_text(json.dumps({"passed": 9, "failed": 1, "skipped": 1, "failures": ["tests/test_x.py::test_a"],
                                 "skipped_tests": ["tests/test_x.py::test_slow"]}), encoding="utf-8")
    _rc, text = packet_pt_review(proj_pt_review, probes=str(probes), tests=str(tests))
    assert "probe deep crash" in text and "RecursionError at depth 2000" in text
    assert "probe numeric" not in text
    assert "passed 9" in text and "FAILING: tests/test_x.py::test_a" in text
    assert "SKIPPED: tests/test_x.py::test_slow" in text

def test_packet_lists_cross_package_seams(proj_pt_review: Path):
    _rc, text = packet_pt_review(proj_pt_review)
    assert "src/sitegen/render.py:7  sitegen -> minisheet: minisheet.evaluator.evaluate()" in text

def test_packet_size_cap(proj_pt_review: Path):
    log = proj_pt_review / "big.jsonl"
    entries = [{"file": "src/minisheet/evaluator.py", "line": 8, "context": "dup " + "x" * 150,
                "kind": "exception", "agent": "A"}] * 2  # repeated -> top rank
    for n in range(500):
        entries.append({"file": "src/minisheet/workbook.py", "line": 1 + n, "context": f"issue {n:03d} " + "y" * 150,
                        "kind": "perf", "agent": "A"})
    write_log_pt_review(log, entries)
    rc, text = packet_pt_review(proj_pt_review, log)
    assert rc == 0
    assert len(text) <= int(20000 * 1.9)
    assert "src/minisheet/evaluator.py:8" in text  # top-ranked kept
    assert "issue 499" not in text  # lowest-ranked dropped
    assert "lower-ranked item(s) omitted" in text

def test_packet_max_tokens_flag(proj_pt_review: Path):
    log = proj_pt_review / "big.jsonl"
    write_log_pt_review(log, [{"file": "src/minisheet/workbook.py", "line": 1 + n, "context": f"issue {n}", "kind": "perf"}
                    for n in range(200)])
    _rc, text = packet_pt_review(proj_pt_review, log, max_tokens="3000")
    assert len(text) <= int(3000 * 1.9)

def test_packet_empty_is_fast_path(proj_pt_review: Path):
    log = proj_pt_review / "clean.jsonl"
    write_log_pt_review(log, [verified("src/minisheet/evaluator.py", "probe deep: nesting returns #VALUE!"),
                    verified("src/minisheet/evaluator.py", "probe state: consistent after error"),
                    verified("src/sitegen/render.py", "probe encoding: BOM and surrogates ok")])
    rc, text = packet_pt_review(proj_pt_review, log)
    assert rc == 0
    assert text.splitlines()[0] == "# Review packet: FAST PATH"
    assert "APPROVED" in text
    assert "REVIEW REQUIRED" not in text

def test_packet_missing_log_is_not_an_error(proj_pt_review: Path):
    rc, text = packet_pt_review(proj_pt_review, proj_pt_review / "does-not-exist.jsonl")
    assert rc == 0 and "Review packet" in text

# ----------------------------------------------------------------------------- contract
def contract(proj: Path, *extra: str) -> int:
    return run_pt_review("contract", "--plan", str(proj / "plan.md"), "--root", str(proj), *extra)

def test_contract_seam_ok_and_mismatch(proj_pt_review: Path, capsys):
    (proj_pt_review / "tests").mkdir()
    (proj_pt_review / "tests" / "test_ui.py").write_text(CONSUMER_TEST, encoding="utf-8")
    assert contract(proj_pt_review, "--seam", "T1,T2") == 0
    assert "PASS: verified: seam T1↔T2" in capsys.readouterr().out
    edit_pt_review(proj_pt_review / "src/minisheet/workbook.py", "def set(self, ref: str, raw: str)", "def set(self, ref: str)")
    assert contract(proj_pt_review, "--seam", "T1,T2") == 1  # T1 is the producer; T2 the consumer
    out = capsys.readouterr().out
    assert "missing parameter 'raw'" in out
    assert "src/minisheet/workbook.py:" in out

def test_contract_without_seam_checks_all_produces(proj_pt_review: Path, capsys):
    assert contract(proj_pt_review) == 0
    assert "4 Produces signature(s) checked" in capsys.readouterr().out
    edit_pt_review(proj_pt_review / "src/minisheet/server.py", "port: int = 0", "port: int = 8080")
    assert contract(proj_pt_review) == 1
    assert "default is 8080, planned 0" in capsys.readouterr().out

def test_contract_param_order_and_return(proj_pt_review: Path, capsys):
    edit_pt_review(proj_pt_review / "src/minisheet/workbook.py", "def set(self, ref: str, raw: str) -> list[str]",
         "def set(self, raw: str, ref: str) -> set[str]")
    assert contract(proj_pt_review) == 1
    out = capsys.readouterr().out
    assert "parameter order differs" in out

def test_contract_missing_method(proj_pt_review: Path, capsys):
    edit_pt_review(proj_pt_review / "src/minisheet/workbook.py", "def get(self, ref: str)", "def fetch(self, ref: str)")
    assert contract(proj_pt_review) == 1
    assert "Workbook.get not found" in capsys.readouterr().out

def test_contract_data_contract_shape_mismatch(proj_pt_review: Path, capsys):
    edit_pt_review(proj_pt_review / "src/minisheet/server.py", '{"cells":', '{"cell":')
    assert contract(proj_pt_review, "--seam", "T2,T3") == 1
    out = capsys.readouterr().out
    assert "part2" in out and "lacks required key 'cells'" in out
    assert "src/minisheet/server.py:" in out

def test_contract_data_contract_wrong_status(proj_pt_review: Path, capsys):
    edit_pt_review(proj_pt_review / "src/minisheet/server.py", 'self._send(404, {"error": "not found"})\n\n        def do_GET',
         'self._send(400, {"error": "not found"})\n\n        def do_GET')
    edit_pt_review(proj_pt_review / "plan.md", "POST /api/cells {", "POST /nowhere {")
    assert contract(proj_pt_review, "--seam", "T2,T3") == 1
    out = capsys.readouterr().out
    assert "POST /nowhere" in out and "returned status 400, contract says 200" in out

def test_contract_consumer_call_not_in_contract(proj_pt_review: Path, capsys):
    edit_pt_review(proj_pt_review / "src/minisheet/static/index.html", "fetch('/api/cells', {method: 'POST'",
         "fetch('/api/cellz', {method: 'POST'")
    assert contract(proj_pt_review, "--seam", "T2,T3") == 1
    out = capsys.readouterr().out
    assert "src/minisheet/static/index.html:4" in out
    assert "POST /api/cellz" in out and "not in the data contract" in out

def test_contract_template_literal_call_is_in_contract(proj_pt_review: Path, capsys):
    assert contract(proj_pt_review, "--seam", "T2,T3") == 0
    out = capsys.readouterr().out
    assert "not in the data contract" not in out

def test_contract_consumer_tests_run_with_superlite_real(proj_pt_review: Path, capsys):
    (proj_pt_review / "tests").mkdir()
    (proj_pt_review / "tests" / "test_ui.py").write_text(CONSUMER_TEST, encoding="utf-8")
    assert contract(proj_pt_review, "--seam", "T2,T3") == 0  # passes only if SUPERLITE_REAL=1 reached the tests
    (proj_pt_review / "tests" / "test_ui.py").write_text(
        "def test_fake_producer_only():\n    raise AssertionError('real producer broke the consumer')\n",
        encoding="utf-8")
    assert contract(proj_pt_review, "--seam", "T2,T3") == 1
    out = capsys.readouterr().out
    assert "part3" in out and "SUPERLITE_REAL=1" in out

def test_part3_runs_consumer_cmd_for_subfolder_package(proj_pt_review: Path, capsys):
    sub_consumer(proj_pt_review, sub_cmd())
    assert contract(proj_pt_review, "--seam", "T2,T3") == 0
    out = capsys.readouterr().out
    assert "MISMATCH part3" not in out and "part3 skipped" not in out

def test_part3_bare_pytest_cannot_import_subfolder_package(proj_pt_review: Path, capsys):
    sub_consumer(proj_pt_review, None)
    assert contract(proj_pt_review, "--seam", "T2,T3") == 1
    assert "MISMATCH part3 sub/tests/test_sub.py:" in capsys.readouterr().out

def test_part3_cmd_failure_names_owned_test_file(proj_pt_review: Path, capsys):
    sub_consumer(proj_pt_review, sub_cmd(), "def test_real_producer_breaks_consumer():\n    assert 1 == 2\n")
    log = proj_pt_review / "seam.jsonl"
    assert contract(proj_pt_review, "--seam", "T2,T3", "--log", str(log)) == 1
    assert ("MISMATCH part3 sub/tests/test_sub.py:2 - T3 tests fail with the real producer (SUPERLITE_REAL=1)"
            in capsys.readouterr().out)
    entry = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
    assert entry["file"] == "sub/tests/test_sub.py" and entry["line"] == 2

def test_part3_cmd_exit_5_is_skip(proj_pt_review: Path, capsys):
    sub_consumer(proj_pt_review, "exit 5")
    assert contract(proj_pt_review, "--seam", "T2,T3") == 0
    assert "note: part3 skipped: T3 cmd= collected no tests (exit 5)" in capsys.readouterr().out

def test_part3_cmd_hang_is_mismatch(proj_pt_review: Path, capsys):
    sub_consumer(proj_pt_review, "sleep 30")
    assert contract(proj_pt_review, "--seam", "T2,T3", "--timeout", "1") == 1
    assert "T3 tests hung (> 1s) with SUPERLITE_REAL=1" in capsys.readouterr().out

def test_part3_cmd_needs_no_pytest_of_its_own(proj_pt_review: Path, capsys, monkeypatch):
    def raiser():
        raise pt_review_pt_review.pyrun.PytestUnavailable("no pytest here")

    monkeypatch.setattr(pt_review_pt_review.pyrun, "pytest_cmd", raiser)
    sub_consumer(proj_pt_review, sub_cmd())
    assert contract(proj_pt_review, "--seam", "T2,T3") == 0
    assert "no pytest here" not in capsys.readouterr().out

def test_part3_import_error_names_owned_file_not_stdlib(proj_pt_review: Path, capsys):
    (proj_pt_review / "tests").mkdir()
    (proj_pt_review / "tests" / "test_ui.py").write_text(
        "import nosuchmodule_b374\n\n\ndef test_x():\n    pass\n", encoding="utf-8")
    assert contract(proj_pt_review, "--seam", "T2,T3") == 1
    out = capsys.readouterr().out
    assert "MISMATCH part3 tests/test_ui.py:1 -" in out
    assert not any("importlib" in ln for ln in out.splitlines() if ln.startswith("MISMATCH part3"))

def test_part3_location_helper(tmp_path: Path):
    for rel in ("sub/tests/test_sub.py", "tests/test_ui.py"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("", encoding="utf-8")
    loc = pt_review_pt_review._part3_location
    assert loc(tmp_path, ["sub/tests/test_sub.py"],
               "tests/test_sub.py:2: AssertionError") == ("sub/tests/test_sub.py", 2)
    assert loc(tmp_path, ["tests/test_ui.py"],
               "/usr/lib/python3.12/importlib/__init__.py:88: in import_module\n"
               "tests/test_ui.py:1: in <module>") == ("tests/test_ui.py", 1)
    assert loc(tmp_path, ["tests/test_ui.py"], "boom\nno location") == ("tests/test_ui.py", 1)

def test_part3_cmd_junit_placeholder_leaves_no_file_in_project(proj_pt_review: Path, capsys):
    sub_consumer(proj_pt_review, sub_cmd() + " --junitxml={junit}")
    assert contract(proj_pt_review, "--seam", "T2,T3") == 0
    assert "MISMATCH part3" not in capsys.readouterr().out
    assert not (proj_pt_review / "sub" / "{junit}").exists()

def test_part3_location_exact_owned_file_beats_suffix(tmp_path: Path):
    files = ["sub/tests/test_a.py", "tests/test_a.py"]
    assert pt_review_pt_review._part3_location(tmp_path, files, "tests/test_a.py:4: AssertionError") == ("tests/test_a.py", 4)

def test_part3_location_ignores_file_outside_root(tmp_path: Path):
    root = tmp_path / "proj"
    root.mkdir()
    (tmp_path / "outside.py").write_text("", encoding="utf-8")
    assert pt_review_pt_review._part3_location(root, ["tests/test_ui.py"],
                                     "../outside.py:3: ValueError") == ("tests/test_ui.py", 1)

def test_contract_logs_verified_entry(proj_pt_review: Path):
    (proj_pt_review / "tests").mkdir()
    (proj_pt_review / "tests" / "test_ui.py").write_text(CONSUMER_TEST, encoding="utf-8")
    log = proj_pt_review / "seam.jsonl"
    assert contract(proj_pt_review, "--seam", "T2,T3", "--log", str(log)) == 0
    entry = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
    assert entry["kind"] == "verified" and "seam T2↔T3" in entry["context"]

def test_contract_unknown_seam_exits_2(proj_pt_review: Path):
    assert contract(proj_pt_review, "--seam", "T1,T3") == 2  # no edge between them
    assert contract(proj_pt_review, "--seam", "T1,T9") == 2

def test_shape_checker():
    shape = pt_review_pt_review.parse_shape("{a: int, b?: list[str], c: str|null, d: {e: bool}}")
    assert pt_review_pt_review.check_shape({"a": 1, "c": None, "d": {"e": True}}, shape) == []
    probs = pt_review_pt_review.check_shape({"a": "1", "b": [1], "c": 3, "d": {}}, shape)
    assert len(probs) == 4

# ----------------------------------------------------------------------------- standalone
def test_standalone_cli(proj_pt_review: Path):
    out = proj_pt_review / "packet.md"
    p = subprocess.run([sys.executable, str(ENTRY), "pt_review", "packet", "--plan", str(proj_pt_review / "plan.md"),
                        "--root", str(proj_pt_review), "--log", str(proj_pt_review / "incidents.jsonl"), "--out", str(out)],
                       capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0, p.stderr
    assert out.is_file() and "Review packet" in out.read_text(encoding="utf-8")

def test_bad_usage_returns_2():
    assert run_pt_review("packet") == 2
    assert run_pt_review("nonsense") == 2
    assert run_pt_review("packet", "--plan", "no-such-plan.md") == 2

def test_packet_reads_default_probe_and_test_summary_paths(proj_pt_review: Path):
    """Packet defaults: .superlite/probes/probe-results.json and .superlite/test-summary.json."""
    sl = proj_pt_review / ".superlite"
    (sl / "probes").mkdir(parents=True)
    (sl / "probes" / "probe-results.json").write_text(json.dumps({"results": [
        {"category": "state", "file": "src/minisheet/workbook.py", "line": 3, "status": "crash",
         "detail": "default-path probe failure"}]}), encoding="utf-8")
    (sl / "test-summary.json").write_text(json.dumps({
        "passed": 4, "failed": 1, "skipped": 0, "failures": ["tests/test_d.py::test_default"],
        "skipped_tests": []}), encoding="utf-8")
    assert run_pt_review("packet", "--plan", str(proj_pt_review / "plan.md"), "--root", str(proj_pt_review)) == 0
    text = (sl / "review-packet.md").read_text(encoding="utf-8")
    assert "default-path probe failure" in text
    assert "FAILING: tests/test_d.py::test_default" in text

def test_contract_seam_logs_incident_by_default_and_verified_on_pass(proj_pt_review: Path, capsys):
    (proj_pt_review / "tests").mkdir()
    (proj_pt_review / "tests" / "test_ui.py").write_text(CONSUMER_TEST, encoding="utf-8")
    log = proj_pt_review / ".superlite" / "incidents.jsonl"
    assert contract(proj_pt_review, "--seam", "T1,T2") == 0          # no --log: default incident log
    entries = [json.loads(ln) for ln in log.read_text(encoding="utf-8").splitlines()]
    assert [(e["kind"], e["agent"]) for e in entries] == [("verified", "pt_review")]
    edit_pt_review(proj_pt_review / "src/minisheet/workbook.py", "def set(self, ref: str, raw: str)", "def set(self, ref: str)")
    assert contract(proj_pt_review, "--seam", "T1,T2") == 1
    entries = [json.loads(ln) for ln in log.read_text(encoding="utf-8").splitlines()]
    bad = [e for e in entries if e["kind"] == "exception"]
    assert bad and all(e["agent"] == "pt_review" and e["resolution"] == "open" for e in bad)
    assert any("missing parameter 'raw'" in e["context"] for e in bad)
    assert bad[0]["file"] == "src/minisheet/workbook.py"
    capsys.readouterr()
    # the packet then lists it as an open incident
    assert run_pt_review("packet", "--plan", str(proj_pt_review / "plan.md"), "--root", str(proj_pt_review)) == 0
    assert "missing parameter 'raw'" in (proj_pt_review / ".superlite" / "review-packet.md").read_text(encoding="utf-8")

def test_contract_without_seam_does_not_write_a_log(proj_pt_review: Path):
    assert contract(proj_pt_review) == 0
    assert not (proj_pt_review / ".superlite" / "incidents.jsonl").exists()

# ----------------------------------------------------------------------------- adapter: run= paths (#347)
@pytest.mark.parametrize("entry, package", [
    ("run=.venv/bin/dashmax registry sunsama-sync", "dashmax"),
    ("run=./tool --verbose", "tool"),
    ("run=.build/debug/MyExec", "MyExec"),
    ("run=bin/tool", "tool"),
    ("run=.venv/bin/python -m dashmax sync", "dashmax"),
    ("run=python -m minisheet", "minisheet"),
    ("call=minisheet.Workbook.set", "minisheet"),
    ("serve=minisheet.server.create_server(Workbook())", "minisheet"),
    ("run=./", "p0"),
])
def test_plan_entries_package_from_command_347(tmp_path: Path, entry: str, package: str):
    plan = tmp_path / "plan.md"
    plan.write_text(f"**Probe entry:** {entry}\n", encoding="utf-8")
    assert pt_review_pt_review.plan_entries(pt_review_pt_review.parse_plan(plan))[0]["package"] == package

@pytest.mark.skipif(sys.platform == "win32", reason="runs a POSIX shell script")
def test_adapter_skips_package_without_probe_entry_347(tmp_path: Path):
    tool = tmp_path / ".venv" / "bin" / "pkgtool"
    tool.parent.mkdir(parents=True)
    tool.write_text('#!/bin/sh\necho synced "$@"\n', encoding="utf-8")
    tool.chmod(0o755)
    plan = tmp_path / "plan.md"
    plan.write_text("# Plan\n\n## Package lib\n**Probe entry:** call=pkg.mod.fn\n\n"
                    "## Package cli\n**Probe entry:** run=.venv/bin/pkgtool sync\n\n"
                    "## Package http\nNetwork-only client, no runnable entry.\n", encoding="utf-8")
    out = tmp_path / ".superlite" / "probes" / "adapter.py"
    assert run_pt_review("adapter", "--plan", str(plan), "--root", str(tmp_path), "--out", str(out)) == 0
    assert pt_review_pt_review.plan_entries(pt_review_pt_review.parse_plan(plan)) == [
        {"package": "pkg", "call": "pkg.mod.fn"}, {"package": "pkgtool", "run": ".venv/bin/pkgtool sync"}]
    spec = importlib.util.spec_from_file_location("probe_adapter_347", out)
    adapter = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(adapter)
        rc, so, _err = adapter.run(["now"], package="pkgtool")
        assert rc == 0 and so.strip() == "synced sync now"
    finally:
        sys.path[:] = [p for p in sys.path if not p.startswith(str(tmp_path))]

# ----------------------------------------------------------------------------- contract: package-relative Produces names (#348)
RELATIVE_348 = "core.sunsama_api.client(token: str) -> object · registry.settings.ToolTokens(a: str)"

def dashmax(root: Path, produces: str = RELATIVE_348) -> Path:
    pkg = root / "src" / "dashmax"
    for d in (pkg / "core", pkg / "registry"):
        d.mkdir(parents=True)
        (d / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "use.py").write_text("", encoding="utf-8")
    (pkg / "core" / "sunsama_api.py").write_text(
        "def client(token: str) -> object:\n    return token\n", encoding="utf-8")
    (pkg / "registry" / "settings.py").write_text(
        "class ToolTokens:\n    def __init__(self, a: str):\n        self.a = a\n", encoding="utf-8")
    plan = root / "plan.md"
    plan.write_text("\n".join([
        "# dashmax plan", "", "```mermaid", "flowchart LR", "%% taskgraph", "T1 --> T2", "```", "",
        "### T1 api",
        "**Owns:** src/dashmax/core/sunsama_api.py, src/dashmax/registry/settings.py",
        f"**Produces:** {produces}", "",
        "### T2 use",
        "**Owns:** src/dashmax/use.py",
        "**Consumes:** core.sunsama_api.client (T1)", ""]), encoding="utf-8")
    return plan

def seam_348(plan: Path, root: Path, log: Path) -> int:
    return run_pt_review("contract", "--plan", str(plan), "--root", str(root), "--seam", "T1,T2", "--log", str(log))

def test_contract_relative_produces_names_verified_348(tmp_path: Path, capsys):
    log = tmp_path / "incidents.jsonl"
    assert seam_348(dashmax(tmp_path), tmp_path, log) == 0
    out = capsys.readouterr().out
    assert "PASS: verified: seam T1↔T2" in out and "AttributeError" not in out
    assert [json.loads(ln)["kind"] for ln in log.read_text(encoding="utf-8").splitlines()] == ["verified"]

def test_contract_absolute_produces_names_still_verified_348(tmp_path: Path, capsys):
    plan = dashmax(tmp_path, "dashmax.core.sunsama_api.client(token: str) -> object · "
                             "dashmax.registry.settings.ToolTokens(a: str)")
    assert seam_348(plan, tmp_path, tmp_path / "incidents.jsonl") == 0
    assert "PASS: verified: seam T1↔T2" in capsys.readouterr().out

def test_contract_relative_name_missing_attribute_still_reported_348(tmp_path: Path, capsys):
    plan = dashmax(tmp_path, "core.sunsama_api.missing(token: str) -> object")
    assert seam_348(plan, tmp_path, tmp_path / "incidents.jsonl") == 1
    assert "AttributeError: missing not found in dashmax.core.sunsama_api" in capsys.readouterr().out

def test_locate_tries_project_package_prefix_first_348(tmp_path: Path):
    plan_path = dashmax(tmp_path)
    top = tmp_path / "src" / "core"
    top.mkdir()
    (top / "__init__.py").write_text("", encoding="utf-8")
    (top / "sunsama_api.py").write_text("def client(other: int) -> int:\n    return other\n", encoding="utf-8")
    plan = pt_review_pt_review.parse_plan(plan_path)
    items = {p.qual: p for p in pt_review_pt_review.planned_items(plan, ["T1"])}
    mod, chain, f = pt_review_pt_review.locate(tmp_path, plan, items["core.sunsama_api.client"])
    assert (mod, chain) == ("dashmax.core.sunsama_api", ["client"])
    assert f.resolve() == (tmp_path / "src" / "dashmax" / "core" / "sunsama_api.py").resolve()
    mod, chain, _f = pt_review_pt_review.locate(tmp_path, plan, items["registry.settings.ToolTokens"])
    assert (mod, chain) == ("dashmax.registry.settings", ["ToolTokens"])

def test_project_packages_from_owned_files_348(tmp_path: Path):
    plan = pt_review_pt_review.parse_plan(dashmax(tmp_path))
    assert pt_review_pt_review.project_packages(tmp_path, plan, "T1") == ["dashmax"]
    assert pt_review_pt_review.project_packages(tmp_path, plan, "T2") == ["dashmax"]

def test_locate_prefix_requires_exact_case_of_every_component_348(tmp_path: Path):
    plan_path = dashmax(tmp_path)
    probe = tmp_path / "CaseProbe"
    probe.mkdir()
    if (tmp_path / "caseprobe").exists():
        pass
    else:
        pytest.skip("case-sensitive filesystem")
    plan = pt_review_pt_review.parse_plan(plan_path)
    f = tmp_path / "src" / "dashmax" / "core" / "sunsama_api.py"
    assert pt_review_pt_review._exact_case(f, 3)
    assert not pt_review_pt_review._exact_case(tmp_path / "src" / "DashMax" / "core" / "sunsama_api.py", 3)
    assert not pt_review_pt_review._exact_case(tmp_path / "src" / "dashmax" / "Core" / "sunsama_api.py", 3)
    assert not pt_review_pt_review._exact_case(tmp_path / "src" / "dashmax" / "core" / "Sunsama_api.py", 3)
    item = next(p for p in pt_review_pt_review.planned_items(plan, ["T1"]) if p.qual == "core.sunsama_api.client")
    assert pt_review_pt_review.locate(tmp_path, plan, item)[0] == "dashmax.core.sunsama_api"

# --- #453: a dotted base in a Produces class item ---------------------------------------------------------------------
DOTTED_ERRORS = '''\
class Base(Exception):
    pass


class ParseError(Base):
    pass


class CodedError(ValueError):
    def __init__(self, msg: str, code: int = 1) -> None:
        super().__init__(msg)
        self.code = code


def boom(n: int) -> None:
    raise ParseError(n)
'''

def _dotted_check(root: Path, produces: str) -> tuple[list[str], int]:
    (root / "src" / "pkg").mkdir(parents=True)
    (root / "src" / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (root / "src" / "pkg" / "errors.py").write_text(DOTTED_ERRORS, encoding="utf-8")
    (root / "plan.md").write_text(
        "# p\n\n```mermaid\nflowchart LR\n%% taskgraph\nT1\n```\n\n"
        f"### T1 errors · Complexity 3\n**Owns:** src/pkg/errors.py\n**Produces:** {produces}\n\n"
        "## Review Focus\n- errors: state\n", encoding="utf-8")
    out, n = pt_review_pt_review.check_interfaces(pt_review_pt_review.parse_plan(root / "plan.md"), root, None)
    return [m.msg for m in out], n

@pytest.mark.parametrize("item, want", [
    ("pkg.errors.ParseError(errors.Base)", ("pkg.errors.ParseError", "errors.Base", None)),
    ("`pkg.errors.ParseError(Exception, pkg.errors.Base)`",
     ("pkg.errors.ParseError", "Exception, pkg.errors.Base", None)),
    ("pkg.errors.ParseError(errors.Base) -> None", ("pkg.errors.ParseError", "errors.Base", "None")),
    ("pkg.errors.ParseError(typing.Generic[T])", None),
    ("pkg.errors.ParseError(errors.make())", None),
    ("pkg.errors.ParseError(errors.Base, metaclass=Meta)", None),
    ("pkg.errors.ParseError(*errors.bases)", None),
    ("pkg.errors.ParseError(a.b=1)", None),
])
def test_parse_sig_reads_dotted_bases(item, want):
    assert pt_review_pt_review.parse_sig(item) == want

def test_parse_sig_def_form_unchanged():
    assert pt_review_pt_review.parse_sig("pkg.mod.f(a: int, b=1) -> str") == ("pkg.mod.f", "a: int, b=1", "str")
    assert pt_review_pt_review.parse_sig("pkg.errors.ParseError(Exception)") == ("pkg.errors.ParseError", "Exception", None)
    assert pt_review_pt_review.parse_sig("pkg.mod.f(a b)") is None

@pytest.mark.parametrize("args_src, names", [
    ("errors.Base", ["errors.Base"]),
    ("Exception, pkg.errors.Base", ["Exception", "pkg.errors.Base"]),
    ("typing.Generic[T]", None),
    ("errors.Base, metaclass=Meta", None),
    ("Exception", ["Exception"]),
])
def test_base_names_dotted(args_src, names):
    assert pt_review_pt_review._base_names(args_src) == names

def test_dotted_base_matches_by_last_name(tmp_path):
    produces = ("pkg.errors.ParseError(errors.Base) · pkg.errors.ParseError(pkg.errors.Base) · "
                "pkg.errors.ParseError(builtins.Exception) · pkg.errors.ParseError(Exception, errors.Base)")
    assert _dotted_check(tmp_path, produces) == ([], 4)

def test_wrong_dotted_base_is_a_mismatch(tmp_path):
    msgs, n = _dotted_check(tmp_path, "pkg.errors.ParseError(errors.KeyError)")
    assert (msgs, n) == (["T1 Produces: pkg.errors.ParseError: base class 'errors.KeyError' not in its bases "
                          "(Base, Exception, BaseException, object)"], 1)

def test_dotted_base_on_class_with_init_checks_bases_only(tmp_path):
    assert _dotted_check(tmp_path / "a", "pkg.errors.CodedError(builtins.ValueError)") == ([], 1)
    msgs, _n = _dotted_check(tmp_path / "b", "pkg.errors.CodedError(errors.Base)")
    assert msgs == ["T1 Produces: pkg.errors.CodedError: base class 'errors.Base' not in its bases "
                    "(ValueError, Exception, BaseException, object)"]

def test_dotted_base_on_a_function_is_a_mismatch(tmp_path):
    msgs, n = _dotted_check(tmp_path, "pkg.errors.boom(errors.Base)")
    assert (msgs, n) == (["T1 Produces: pkg.errors.boom: planned base classes (errors.Base), but it is not a class"], 1)



@pytest.mark.parametrize("item, want", [
    ("pkg.mod.f(a: int) -> int (cached)", ("pkg.mod.f", "a: int", "int")),
    ("pkg.mod.f(a: int) -> str (lower case)", ("pkg.mod.f", "a: int", "str")),
    ("pkg.mod.f(a: int) -> int (T3)", ("pkg.mod.f", "a: int", "int")),
    ("pkg.mod.f(a: int) -> int (T3, T4)", ("pkg.mod.f", "a: int", "int")),
    ("pkg.mod.f(a: int) -> int: the count", ("pkg.mod.f", "a: int", "int")),
    ("`pkg.mod.f(a: int) -> int`: the count", ("pkg.mod.f", "a: int", "int")),
    ("`pkg.mod.f(a: int)` -> `int`", ("pkg.mod.f", "a: int", "int")),
    ("`pkg.mod.f(a: int)` (T2, helper)", ("pkg.mod.f", "a: int", None)),
    ("pkg.mod.f(...) -> int (cached)", ("pkg.mod.f", None, "int")),
    ("pkg.errors.ParseError(errors.Base) (T1)", ("pkg.errors.ParseError", "errors.Base", None)),
    ("pkg.mod.f(a) -> Callable[[int], str] | None", ("pkg.mod.f", "a", "Callable[[int], str] | None")),
    ("pkg.mod.f(a) -> some Shape", ("pkg.mod.f", "a", None)),
    ("Foo.bar(_:) -> Baz", None),
    ("`Foo.bar()` and `Baz: View`", None),
    ("`f(x)`, `g(y)`", None),
    ("`f(x)` / `g(y)`", None),
    ("`Foo.bar()` or `Baz()`", None),
    ("Foo.bar() and `Baz()`", None),
    ("Foo.bar(), `Baz()`", None),
])
def test_parse_sig_cuts_produces_note_1781(item, want):
    assert pt_review.parse_sig(item) == want


@pytest.mark.parametrize("produces, want", [
    ("pkg.errors.boom(n: int) -> None (raises ParseError)", ([], 1)),
    ("pkg.errors.boom(n: int) -> None (T1)", ([], 1)),
    ("`pkg.errors.boom(n: int)` -> `None`", ([], 1)),
    ("pkg.errors.boom(n: int) -> str (lower case)",
     (["T1 Produces: pkg.errors.boom: returns None, planned str"], 1)),
])
def test_contract_reads_return_without_note_1781(tmp_path, produces, want):
    assert _dotted_check(tmp_path, produces) == want


def _swift_plan_b8(tmp_path: Path, produces: str) -> "pt_review.Plan":
    (tmp_path / "plan.md").write_text(
        "# kit plan\n\n```mermaid\nflowchart LR\n%% taskgraph\nT1 --> T2\n```\n\n"
        f"### T1 kit · Complexity 3\n**Owns:** Sources/Kit/Foo.swift\n**Produces:** {produces}\n\n"
        "### T2 client · Complexity 3\n**Owns:** Sources/Kit/Client.swift\n**Consumes:** x (T1)\n"
        "**Produces:** none\n\n## Review Focus\n- kit: state\n", encoding="utf-8")
    return pt_review.parse_plan(tmp_path / "plan.md")


@pytest.mark.parametrize("produces", [
    "`Foo.bar()` or `Baz()`", "Foo.bar() and `Baz()`", "Foo.bar(), `Baz()`",
])
def test_planned_items_reads_both_names_of_an_unticked_list_b8(tmp_path, produces):
    got = [(p.task, p.qual, p.args_src) for p in pt_review.planned_items(_swift_plan_b8(tmp_path, produces), ["T1"])]
    assert got == [("T1", "Foo.bar", None), ("T1", "Baz", None)]

# ---- test_pt_review_alias_statement_594
# #594: the contract check skips statement lines and expands module-level type aliases.
_spec_pt_review_alias_statement_594 = importlib.util.spec_from_file_location("pt_review", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_review_pt_review_alias_statement_594 = importlib.util.module_from_spec(_spec_pt_review_alias_statement_594)

sys.modules["pt_review"] = pt_review_pt_review_alias_statement_594

_spec_pt_review_alias_statement_594.loader.exec_module(pt_review_pt_review_alias_statement_594)

KEY = "tuple[str, tuple[tuple[str, str], ...], int]"

def write_pt_review_alias_statement_594(root: Path, rel: str, text: str) -> None:
    f = root / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")

def run_pt_review_alias_statement_594(tmp_path: Path, code: str, produces: str, extra: dict | None = None):
    write_pt_review_alias_statement_594(tmp_path, "dm/__init__.py", "")
    write_pt_review_alias_statement_594(tmp_path, "dm/series.py", code)
    for rel, text in (extra or {}).items():
        write_pt_review_alias_statement_594(tmp_path, rel, text)
    write_pt_review_alias_statement_594(tmp_path, "plan.md", "# Plan\n\n### T1 series\n**Owns:** dm/series.py\n"
                              f"**Produces:** {produces}\n")
    plan = pt_review_pt_review_alias_statement_594.parse_plan(tmp_path / "plan.md")
    return pt_review_pt_review_alias_statement_594.check_interfaces(plan, tmp_path, None)

def test_alias_return_matches_expansion(tmp_path):
    code = f"SeriesKey = {KEY}\n\ndef key_of(row: dict) -> {KEY}:\n    return ('a', (), 1)\n"
    mism, n = run_pt_review_alias_statement_594(tmp_path, code, "dm.series.key_of(row: dict) -> SeriesKey")
    assert mism == [] and n == 1

def test_alias_mismatch_still_reported(tmp_path):
    code = f"SeriesKey = {KEY}\n\ndef key_of(row: dict) -> tuple[str, int]:\n    return ('a', 1)\n"
    mism, _n = run_pt_review_alias_statement_594(tmp_path, code, "dm.series.key_of(row: dict) -> SeriesKey")
    assert len(mism) == 1 and "SeriesKey" in mism[0].msg

def test_fixture_statement_line_skipped(tmp_path):
    write_pt_review_alias_statement_594(tmp_path, "Package.swift", "// swift-tools-version:5.9\n")
    write_pt_review_alias_statement_594(tmp_path, "Sources/App/CardSamples.swift", "struct Sample {}\n")
    write_pt_review_alias_statement_594(tmp_path, "plan.md", "# Plan\n\n### T1 samples\n**Owns:** Sources/App/CardSamples.swift\n"
          "**Produces:** weekly:heart:2026-W37 card ranges == [7d, 30d, 90d]\n")
    plan = pt_review_pt_review_alias_statement_594.parse_plan(tmp_path / "plan.md")
    mism, _n = pt_review_pt_review_alias_statement_594.check_interfaces(plan, tmp_path, None)
    assert not any("not declared" in m.msg for m in mism)

def test_alias_param_matches(tmp_path):
    code = f"SeriesKey = {KEY}\n\ndef f(k: {KEY}) -> int:\n    return 1\n"
    mism, _n = run_pt_review_alias_statement_594(tmp_path, code, "dm.series.f(k: SeriesKey) -> int")
    assert mism == []

def test_code_alias_plan_expansion(tmp_path):
    code = f"SeriesKey = {KEY}\n\ndef key_of(row: dict) -> SeriesKey:\n    return ('a', (), 1)\n"
    mism, _n = run_pt_review_alias_statement_594(tmp_path, code, f"dm.series.key_of(row: dict) -> {KEY}")
    assert mism == []

def test_typealias_annotation(tmp_path):
    f = tmp_path / "m.py"
    write_pt_review_alias_statement_594(tmp_path, "m.py", "from typing import TypeAlias\nRows: TypeAlias = list[dict[str, int]]\n"
                            "LIMIT = 3\nname = 'x'\n")
    assert pt_review_pt_review_alias_statement_594.module_aliases(f) == {"Rows": "list[dict[str, int]]"}

def test_alias_examples(tmp_path):
    write_pt_review_alias_statement_594(tmp_path, "a.py", f"SeriesKey = {KEY}\nLIMIT = 3\nname = 'x'\n")
    assert pt_review_pt_review_alias_statement_594.module_aliases(tmp_path / "a.py") == {"SeriesKey": KEY}

def test_imported_alias(tmp_path):
    write_pt_review_alias_statement_594(tmp_path, "pkg/__init__.py", "")
    write_pt_review_alias_statement_594(tmp_path, "pkg/kinds.py", f"SeriesKey = {KEY}\n")
    write_pt_review_alias_statement_594(tmp_path, "pkg/use.py", "from .kinds import SeriesKey\n")
    assert pt_review_pt_review_alias_statement_594.module_aliases(tmp_path / "pkg" / "use.py") == {"SeriesKey": KEY}

def test_symbol_names_statement():
    assert pt_review_pt_review_alias_statement_594.symbol_names("weekly:heart:2026-W37 card ranges == [7d, 30d, 90d]") == []
    assert pt_review_pt_review_alias_statement_594.symbol_names("total: Int") == ["total"]
    assert pt_review_pt_review_alias_statement_594.symbol_names("`weekly: [Card]` fixture == 3 cards") == ["weekly"]


# ---- test_pt_review_base_skips_886
# Tests for the packet's base-skips tag (#886): SKIPPED rows the base commit skips too.
_spec_pt_review_base_skips_886 = importlib.util.spec_from_file_location("pt_review", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_review_pt_review_base_skips_886 = importlib.util.module_from_spec(_spec_pt_review_base_skips_886)

sys.modules["pt_review"] = pt_review_pt_review_base_skips_886

_spec_pt_review_base_skips_886.loader.exec_module(pt_review_pt_review_base_skips_886)

BASE_FILE = {"mode": "base", "base": "abc1234def5678", "skipped_tests": ["t.py::a"], "compared": ["t.py::a", "t.py::b"]}

@pytest.fixture()
def proj_pt_review_base_skips_886(tmp_path: Path) -> Path:
    dest = tmp_path / "proj"
    shutil.copytree(FIXTURES / "review_basic", dest)
    return dest

def make_run(proj: Path, base_file: dict | str | None) -> Path:
    run = proj / "run"
    run.mkdir()
    (run / "test-summary-full.json").write_text(json.dumps({
        "mode": "full", "passed": 5, "failed": 0, "skipped": 2, "started": 1.0,
        "skipped_tests": ["t.py::a", "t.py::b"]}), encoding="utf-8")
    if base_file is not None:
        text = base_file if isinstance(base_file, str) else json.dumps(base_file)
        (run / "test-summary-base.json").write_text(text, encoding="utf-8")
    return run

def packet_pt_review_base_skips_886(proj: Path, run: Path, base: str, capsys) -> tuple[str, str]:
    out = proj / "packet.md"
    rc = pt_review_pt_review_base_skips_886.main(["packet", "--plan", str(proj / "plan.md"), "--root", str(proj), "--log", str(proj / "incidents.jsonl"),
                         "--out", str(out), "--tests", str(run / "test-summary-full.json"), "--base", base])
    assert rc in (0, 1)
    return out.read_text(encoding="utf-8"), capsys.readouterr().out

def test_skipped_rows_tagged(proj_pt_review_base_skips_886, capsys):
    run = make_run(proj_pt_review_base_skips_886, BASE_FILE)
    text, _ = packet_pt_review_base_skips_886(proj_pt_review_base_skips_886, run, "abc1234", capsys)
    assert "- SKIPPED: t.py::a (base skips too)\n" in text
    assert "- SKIPPED: t.py::b\n" in text

def test_base_mismatch_no_tag(proj_pt_review_base_skips_886, capsys):
    run = make_run(proj_pt_review_base_skips_886, BASE_FILE)
    text, out = packet_pt_review_base_skips_886(proj_pt_review_base_skips_886, run, "fff0000", capsys)
    assert "(base skips too)" not in text
    assert "note: skipped tests not compared with the base" in out

def test_no_base_file_note(proj_pt_review_base_skips_886, capsys):
    run = make_run(proj_pt_review_base_skips_886, None)
    _, out = packet_pt_review_base_skips_886(proj_pt_review_base_skips_886, run, "abc1234", capsys)
    assert "note: skipped tests not compared with the base; run " in out
    assert "run_tests --base-skips" in out
    run2 = proj_pt_review_base_skips_886 / "run2"
    run2.mkdir()
    (run2 / "test-summary-full.json").write_text(json.dumps({"mode": "full", "passed": 5, "failed": 0, "skipped": 0, "started": 1.0}), encoding="utf-8")
    _, out2 = packet_pt_review_base_skips_886(proj_pt_review_base_skips_886, run2, "abc1234", capsys)
    assert "not compared with the base" not in out2

def test_base_file_not_a_run_summary(proj_pt_review_base_skips_886):
    run = make_run(proj_pt_review_base_skips_886, BASE_FILE)
    runs = pt_review_pt_review_base_skips_886.run_summaries(run / "test-summary-full.json")
    assert runs and not any(r.get("mode") == "base" for r in runs)

def test_base_skipped_bad_file(proj_pt_review_base_skips_886):
    run = make_run(proj_pt_review_base_skips_886, "not json")
    assert pt_review_pt_review_base_skips_886.base_skipped(run / "test-summary.json", "abc1234") is None
    (run / "test-summary-base.json").write_text(json.dumps({**BASE_FILE, "mode": "fast"}), encoding="utf-8")
    assert pt_review_pt_review_base_skips_886.base_skipped(run / "test-summary.json", "abc1234") is None
    (run / "test-summary-base.json").write_text(json.dumps(BASE_FILE), encoding="utf-8")
    assert pt_review_pt_review_base_skips_886.base_skipped(run / "test-summary.json", "abc1234") == {"t.py::a"}
    assert pt_review_pt_review_base_skips_886.base_skipped(run / "test-summary.json", "fff0000") is None
    assert pt_review_pt_review_base_skips_886.base_skipped(run / "test-summary.json", None) == {"t.py::a"}


# ---- test_pt_review_constant_default_402
# #402: a Produces default that names a module constant matches by name; #432: a literal or a call in the code is a mismatch.
_spec_pt_review_constant_default_402 = importlib.util.spec_from_file_location("pt_review", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_review_pt_review_constant_default_402 = importlib.util.module_from_spec(_spec_pt_review_constant_default_402)

sys.modules["pt_review"] = pt_review_pt_review_constant_default_402

_spec_pt_review_constant_default_402.loader.exec_module(pt_review_pt_review_constant_default_402)

CORE = '''\
import functools
import re


def id_re():
    return re.compile(r"T\\d+")


TID = id_re()
OTHER = re.compile("x")
PORT = 8080


def handover(text: str, tid=TID) -> list:
    return []


def kw(text: str, *, tid=TID) -> list:
    return []


def serve(port: int = 8080) -> None:
    return None


def wrap(fn):
    @functools.wraps(fn)
    def inner(*a, **k):
        return fn(*a, **k)
    return inner


@wrap
def wrapped(text: str, tid=TID) -> list:
    return []


class Box:
    def put(self, x: int, tid=TID) -> None:
        return None
'''

def project_pt_review_constant_default_402(root: Path) -> Path:
    (root / "src" / "pkg").mkdir(parents=True)
    (root / "src" / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (root / "src" / "pkg" / "core.py").write_text(CORE, encoding="utf-8")
    return root

def check_pt_review_constant_default_402(root: Path, produces: str) -> tuple[list[str], int]:
    project_pt_review_constant_default_402(root)
    (root / "plan.md").write_text(
        "# p\n\n```mermaid\nflowchart LR\n%% taskgraph\nT1\n```\n\n"
        f"### T1 core · Complexity 3\n**Owns:** src/pkg/core.py\n**Produces:** {produces}\n\n"
        "## Review Focus\n- core: state\n", encoding="utf-8")
    out, n = pt_review_pt_review_constant_default_402.check_interfaces(pt_review_pt_review_constant_default_402.parse_plan(root / "plan.md"), root, None)
    return [m.msg for m in out], n

@pytest.mark.parametrize("planned, real_repr, real_src, same", [
    ("TID", "re.compile('T\\\\d+')", "TID", True),
    ("metrics.TID", "re.compile('x')", "TID", True),
    ("TID", "re.compile('x')", "metrics.TID", True),
    ("TID", "re.compile('x')", None, True),
    ("TID", "re.compile('x')", "id_re()", False),
    ("TID", "None", "None", False),
    ("TID", "re.compile('x')", "OTHER", False),
    ("Path('.')", "PosixPath('.')", "Path('.')", True),
    ("0", "8080", "8080", False),
    ("0", "0", "ZERO", True),
    ("None", "re.compile('x')", "TID", False),
])
def test_same_default(planned, real_repr, real_src, same):
    assert pt_review_pt_review_constant_default_402._same_default(planned, real_repr, real_src) is same

def test_same_default_two_arguments_unchanged():
    assert pt_review_pt_review_constant_default_402._same_default("0", "0") is True
    assert pt_review_pt_review_constant_default_402._same_default("0", "8080") is False

@pytest.mark.parametrize("expr, parts", [
    ("TID", ["TID"]),
    ("metrics.TID", ["metrics", "TID"]),
    ("a.b.C", ["a", "b", "C"]),
    ("id_re()", None),
    ("None", None),
    ("x[0]", None),
    ("", None),
    (None, None),
    ("(", None),
])
def test_dotted(expr, parts):
    assert pt_review_pt_review_constant_default_402._dotted(expr) == parts

def test_constant_built_by_call_matches_by_name(tmp_path):
    assert check_pt_review_constant_default_402(tmp_path, "pkg.core.handover(text: str, tid=TID) -> list") == ([], 1)

def test_dotted_planned_name_matches_last_component(tmp_path):
    assert check_pt_review_constant_default_402(tmp_path, "pkg.core.handover(text: str, tid=core.TID) -> list") == ([], 1)

def test_keyword_only_method_and_wrapped_defaults_match(tmp_path):
    produces = ("pkg.core.kw(text: str, *, tid=TID) -> list · pkg.core.Box.put(x: int, tid=TID) -> None"
                " · pkg.core.wrapped(text: str, tid=TID) -> list")
    assert check_pt_review_constant_default_402(tmp_path, produces) == ([], 3)

def test_other_constant_name_is_a_mismatch(tmp_path):
    msgs, _n = check_pt_review_constant_default_402(tmp_path, "pkg.core.handover(text: str, tid=OTHER) -> list")
    assert len(msgs) == 1
    assert msgs[0].endswith("parameter 'tid' default is TID, planned OTHER")

def test_literal_default_still_compared(tmp_path):
    msgs, _n = check_pt_review_constant_default_402(tmp_path, "pkg.core.serve(port: int = 0) -> None")
    assert len(msgs) == 1
    assert msgs[0].endswith("parameter 'port' default is 8080, planned 0")

def test_planned_name_for_literal_source_is_a_mismatch(tmp_path):
    msgs, _n = check_pt_review_constant_default_402(tmp_path, "pkg.core.serve(port: int = PORT) -> None")
    assert len(msgs) == 1
    assert msgs[0].endswith("parameter 'port' default is 8080, planned PORT")

def test_read_real_reports_default_source(tmp_path):
    project_pt_review_constant_default_402(tmp_path)
    got = pt_review_pt_review_constant_default_402.read_real(tmp_path, [("pkg.core", ["handover"]), ("pkg.core", ["Box", "put"]),
                                         ("pkg.core", ["serve"]), ("pkg.core", ["wrapped"])])
    assert [p["default_src"] for p in got[0]["params"]] == [None, "TID"]
    assert [p["default_src"] for p in got[1]["params"]] == [None, "TID"]
    assert got[2]["params"][0]["default_src"] == "8080"
    assert [p["default_src"] for p in got[3]["params"]] == [None, "TID"]

def test_two_lambdas_on_one_line_do_not_borrow_each_others_default(tmp_path):
    project_pt_review_constant_default_402(tmp_path)
    mod = tmp_path / "src" / "pkg" / "lam.py"
    mod.write_text("ONE = 1\nTID = object()\nfirst, second = (lambda x=ONE: x), (lambda x=TID: x)\n", encoding="utf-8")
    (tmp_path / "plan.md").write_text(
        "# p\n\n```mermaid\nflowchart LR\n%% taskgraph\nT1\n```\n\n"
        "### T1 lam · Complexity 3\n**Owns:** src/pkg/lam.py\n**Produces:** pkg.lam.second(x=TID)\n\n"
        "## Review Focus\n- lam: state\n", encoding="utf-8")
    out, _n = pt_review_pt_review_constant_default_402.check_interfaces(pt_review_pt_review_constant_default_402.parse_plan(tmp_path / "plan.md"), tmp_path, None)
    assert [m.msg for m in out] == []


# ---- test_pt_review_decl_search_1184
# pt_review contract part 1 reads every task file: spaced Owns paths, Also-touches, JS properties and exports (#1184).
_spec_pt_review_decl_search_1184 = importlib.util.spec_from_file_location("pt_review", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_review_pt_review_decl_search_1184 = importlib.util.module_from_spec(_spec_pt_review_decl_search_1184)

sys.modules["pt_review"] = pt_review_pt_review_decl_search_1184

_spec_pt_review_decl_search_1184.loader.exec_module(pt_review_pt_review_decl_search_1184)

SPACED_JS = "90 - Utils/_scripts/atlas-entity.js"

SPACED_TEST = "90 - Utils/_tests/atlas-entity.test.js"

def make_plan_pt_review_decl_search_1184(tmp_path: Path, owns: str, produces: str, extra: str = "") -> "pt_review.Plan":
    (tmp_path / "plan.md").write_text(
        f"# kit plan\n\n### T1 kit · Complexity 3\n**Owns:** {owns}\n{extra}**Produces:** {produces}\n\n"
        "## Review Focus\n- kit: state\n", encoding="utf-8")
    return pt_review_pt_review_decl_search_1184.parse_plan(tmp_path / "plan.md")

def write_pt_review_decl_search_1184(root: Path, rel: str, text: str) -> None:
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_text(text, encoding="utf-8")

def messages(plan, root: Path) -> list[str]:
    return [m.msg for m in pt_review_pt_review_decl_search_1184.check_interfaces(plan, root, None)[0]]

def test_owns_keeps_backticked_path_with_spaces(tmp_path):
    plan = make_plan_pt_review_decl_search_1184(tmp_path, f"`{SPACED_JS}`, `{SPACED_TEST}`", "none")
    assert plan.tasks["T1"].owns() == [SPACED_JS, SPACED_TEST]
    plan = make_plan_pt_review_decl_search_1184(tmp_path, f"foo bar.js, `{SPACED_JS}` (new), src/a.js", "none")
    assert plan.tasks["T1"].owns() == [SPACED_JS, "src/a.js"]

def test_also_touches_parsed(tmp_path):
    plan = make_plan_pt_review_decl_search_1184(tmp_path, "Sources/A/Scope.swift", "none",
                     "**Also-touches:** Sources/A/AnyCard.swift, Sources/A/Scope.swift\n")
    assert plan.tasks["T1"].also_touches() == ["Sources/A/AnyCard.swift"]
    assert plan.tasks["T1"].owns() == ["Sources/A/Scope.swift"]
    assert make_plan_pt_review_decl_search_1184(tmp_path, "Sources/A/Scope.swift", "none").tasks["T1"].also_touches() == []

def test_also_touches_searched(tmp_path):
    also = "**Also-touches:** Sources/A/AnyCard.swift\n"
    write_pt_review_decl_search_1184(tmp_path, "Sources/A/Scope.swift", "struct Scope {\n}\n")
    write_pt_review_decl_search_1184(tmp_path, "Sources/A/AnyCard.swift", "extension AnyCard {\n    var isChart: Bool { true }\n}\n")
    produces = "`var isChart: Bool`"
    assert messages(make_plan_pt_review_decl_search_1184(tmp_path, "Sources/A/Scope.swift", produces, also), tmp_path) == []
    assert messages(make_plan_pt_review_decl_search_1184(tmp_path, "Sources/A/Scope.swift", produces), tmp_path) == [
        "T1 Produces: `isChart` not declared in Sources/A/Scope.swift"]
    write_pt_review_decl_search_1184(tmp_path, "Sources/A/AnyCard.swift", "extension AnyCard {\n}\n")
    assert messages(make_plan_pt_review_decl_search_1184(tmp_path, "Sources/A/Scope.swift", produces, also), tmp_path) == [
        "T1 Produces: `isChart` not declared in Sources/A/Scope.swift, Sources/A/AnyCard.swift"]

def test_also_touches_test_files_searched_and_listed_last(tmp_path):
    write_pt_review_decl_search_1184(tmp_path, "src/a.ts", "export const a = 1;\n")
    write_pt_review_decl_search_1184(tmp_path, "tests/helper.ts", "export function fake() {}\n")
    also = "**Also-touches:** tests/helper.ts, src/b.ts\n"
    plan = make_plan_pt_review_decl_search_1184(tmp_path, "src/a.ts, tests/a.test.ts", "`fake()`", also)
    assert messages(plan, tmp_path) == []
    plan = make_plan_pt_review_decl_search_1184(tmp_path, "src/a.ts, tests/a.test.ts", "`gone()`", also)
    assert messages(plan, tmp_path) == [
        "T1 Produces: `gone` not declared in src/a.ts, src/b.ts, tests/a.test.ts, tests/helper.ts"]

def test_code_only_in_also_touches_is_searched_by_declaration(tmp_path):
    write_pt_review_decl_search_1184(tmp_path, "src/b.ts", "export function make() {}\n")
    plan = make_plan_pt_review_decl_search_1184(tmp_path, "docs/guide.md", "`make()`", "**Also-touches:** src/b.ts\n")
    assert messages(plan, tmp_path) == []
    assert pt_review_pt_review_decl_search_1184.DOCS_NOTES == []
    plan = make_plan_pt_review_decl_search_1184(tmp_path, "docs/guide.md", "`gone()`", "**Also-touches:** src/b.ts\n")
    assert messages(plan, tmp_path) == ["T1 Produces: `gone` not declared in src/b.ts"]
    plan = make_plan_pt_review_decl_search_1184(tmp_path, "docs/guide.md", "`gone()`", "**Also-touches:** tools/gen.py\n")
    assert messages(plan, tmp_path) == []
    assert pt_review_pt_review_decl_search_1184.DOCS_NOTES == ["T1"]

def test_ts_object_property_declared(tmp_path):
    write_pt_review_decl_search_1184(tmp_path, "session/agent.ts",
          "runPasswordLogin({\n  postJson: (url, body, referer) =>\n    exchange(url, body),\n});\n")
    plan = make_plan_pt_review_decl_search_1184(tmp_path, "session/agent.ts",
                     "`passwordLogin` passes `postJson: (url, body, referer) => exchange(…)` to `runPasswordLogin`")
    assert messages(plan, tmp_path) == []

def test_ts_interface_property_declared(tmp_path):
    write_pt_review_decl_search_1184(tmp_path, "src/deps.ts",
          "interface Deps {\n  readonly postJson?: (url: string) => Promise<Response>;\n}\n")
    assert pt_review_pt_review_decl_search_1184.find_declaration(tmp_path, ["src/deps.ts"], "postJson") == ("src/deps.ts", 2)

def test_ts_switch_case_is_not_a_property(tmp_path):
    write_pt_review_decl_search_1184(tmp_path, "src/a.ts", "switch (x) {\n  case postJson:\n    break;\n}\n// postJson: nope\n")
    assert pt_review_pt_review_decl_search_1184.find_declaration(tmp_path, ["src/a.ts"], "postJson") is None

def test_commonjs_export_declared(tmp_path):
    write_pt_review_decl_search_1184(tmp_path, "src/atlas-entity.cjs",
          "module.exports.bridgeApi = function (app) {\n  return null;\n};\nexports.findNote = findNote;\n")
    plan = make_plan_pt_review_decl_search_1184(tmp_path, "src/atlas-entity.cjs",
                     "atlasEntity.bridgeApi(app: object) -> object | null · atlasEntity.findNote(app: object) -> object")
    assert messages(plan, tmp_path) == []
    assert pt_review_pt_review_decl_search_1184.DOCS_NOTES == []
    plan = make_plan_pt_review_decl_search_1184(tmp_path, "src/atlas-entity.cjs", "atlasEntity.missing(x: object) -> object")
    assert messages(plan, tmp_path) == ["T1 Produces: `missing` not declared in src/atlas-entity.cjs"]

def test_commonjs_comparison_is_not_an_export(tmp_path):
    write_pt_review_decl_search_1184(tmp_path, "src/a.cjs", "if (exports.findNote === undefined) {}\n")
    assert pt_review_pt_review_decl_search_1184.find_declaration(tmp_path, ["src/a.cjs"], "findNote") is None

def test_commonjs_plan_with_spaces_no_module_noise(tmp_path):
    write_pt_review_decl_search_1184(tmp_path, SPACED_JS, "function bridgeApi(app) {\n  return null;\n}\n")
    plan = make_plan_pt_review_decl_search_1184(tmp_path, f"`{SPACED_JS}`, `{SPACED_TEST}`",
                     "atlasEntity.bridgeApi(app: object) -> object | null")
    found = messages(plan, tmp_path)
    assert found == []
    assert not any("no module found" in m for m in found)
    assert pt_review_pt_review_decl_search_1184.DECLARED_NOTES == ["T1"]

def test_unreadable_stack_is_a_note(tmp_path, capsys):
    plan = make_plan_pt_review_decl_search_1184(tmp_path, "the Lua scripts of the vault", "`mount(el: Element) -> App`")
    assert plan.tasks["T1"].owns() == []
    assert messages(plan, tmp_path) == []
    code = pt_review_pt_review_decl_search_1184.main(["contract", "--plan", str(tmp_path / "plan.md"), "--root", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 0
    assert "note: part1: T1 has no code files; Produces not checked" in out
    assert "no module found" not in out

def test_swift_subscript_declared(tmp_path):
    write_pt_review_decl_search_1184(tmp_path, "Sources/A/Scope.swift",
          "struct Scope {\n    public subscript(home: CardHome) -> ScopeSelection {\n        sel\n    }\n}\n")
    write_pt_review_decl_search_1184(tmp_path, "Sources/A/Use.swift", "let a = self.subscript(x)\n")
    assert pt_review_pt_review_decl_search_1184.find_declaration(tmp_path, ["Sources/A/Scope.swift"], "subscript") == ("Sources/A/Scope.swift", 2)
    assert pt_review_pt_review_decl_search_1184.find_declaration(tmp_path, ["Sources/A/Use.swift"], "subscript") is None

def test_python_path_unchanged(tmp_path):
    write_pt_review_decl_search_1184(tmp_path, "kit.py", "def make(a: str):\n    return a\n")
    write_pt_review_decl_search_1184(tmp_path, "extra.ts", "export function other() {}\n")
    plan = make_plan_pt_review_decl_search_1184(tmp_path, "kit.py", "kit.make(a: int)", "**Also-touches:** extra.ts\n")
    found = messages(plan, tmp_path)
    assert len(found) == 1 and found[0].startswith("T1 Produces: ") and "int" in found[0], found
    assert pt_review_pt_review_decl_search_1184.DECLARED_NOTES == []

def test_quoted_property_with_lower_case_type_declares():
    assert pt_review_pt_review_decl_search_1184.symbol_names("`count: number`", (".ts",)) == ["count"]
    assert pt_review_pt_review_decl_search_1184.symbol_names("`stored: pinned`", (".swift",)) == []


# ---- test_pt_review_declarations
# Tests for pt_review: declaration contract for non-Python producers and the checkpoint diff.
_spec_pt_review_declarations = importlib.util.spec_from_file_location("pt_review", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_review_pt_review_declarations = importlib.util.module_from_spec(_spec_pt_review_declarations)

sys.modules["pt_review"] = pt_review_pt_review_declarations

_spec_pt_review_declarations.loader.exec_module(pt_review_pt_review_declarations)

def swift(tmp_path: Path) -> Path:
    dest = tmp_path / "swiftproj"
    shutil.copytree(FIXTURES / "review_swift", dest)
    return dest

def basic(tmp_path: Path) -> Path:
    dest = tmp_path / "basicproj"
    shutil.copytree(FIXTURES / "review_basic", dest)
    return dest

def contract_pt_review_declarations(proj: Path, *extra: str) -> int:
    return pt_review_pt_review_declarations.main(["contract", "--plan", str(proj / "plan.md"), "--root", str(proj), *extra])

def test_swift_produces_declared_is_verified(tmp_path, capsys):
    proj = swift(tmp_path)
    assert contract_pt_review_declarations(proj, "--seam", "T1,T2") == 0
    out = capsys.readouterr().out
    assert "part1:" in out and "checked by declaration" in out
    log = [json.loads(ln) for ln in (proj / ".superlite" / "incidents.jsonl").read_text().splitlines()]
    assert [e["kind"] for e in log] == ["verified"]

def test_swift_produces_missing_is_mismatch(tmp_path, capsys):
    proj = swift(tmp_path)
    plan = proj / "plan.md"
    plan.write_text(plan.read_text().replace("NotificationPreferences.level(for", "Missing.thing(for", 1))
    assert contract_pt_review_declarations(proj, "--seam", "T1,T2") == 1
    out = capsys.readouterr().out
    lines = [ln for ln in out.splitlines() if ln.startswith("MISMATCH part1")]
    assert len(lines) == 1 and "`thing`" in lines[0] and "Sources/Kit/Notifications.swift" in lines[0]

def test_check_interfaces_values(tmp_path):
    proj = swift(tmp_path)
    plan = pt_review_pt_review_declarations.parse_plan(proj / "plan.md")
    assert pt_review_pt_review_declarations.check_interfaces(plan, proj, ["T1"]) == ([], 1)

def test_declaration_ignores_comments_and_strings(tmp_path):
    (tmp_path / "A.swift").write_text(
        '// struct OnlyComment {\n'
        'let s = "struct OnlyString"\n'
        '    * class Starred\n'
        'let x = 1 // enum Trailing\n'
        'public struct Real: Sendable {\n', encoding="utf-8")
    find = pt_review_pt_review_declarations.find_declaration
    assert find(tmp_path, ["A.swift"], "OnlyComment") is None
    assert find(tmp_path, ["A.swift"], "OnlyString") is None
    assert find(tmp_path, ["A.swift"], "Starred") is None
    assert find(tmp_path, ["A.swift"], "Trailing") is None
    assert find(tmp_path, ["A.swift"], "Real") == ("A.swift", 5)

def test_swift_case_list_declares_every_case(tmp_path):
    """#78: `case small, medium, large` declares all three; payloads and raw values do not hide a case."""
    (tmp_path / "A.swift").write_text(
        "enum Size {\n"
        "    case small, medium, large\n"
        "    case ok(Int), failed(code: Int, msg: String)\n"
        '    case a = "x", b = "y"\n'
        "}\n"
        "switch s { case .tiny, .huge: break }\n", encoding="utf-8")
    find = pt_review_pt_review_declarations.find_declaration
    assert find(tmp_path, ["A.swift"], "small") == ("A.swift", 2)
    assert find(tmp_path, ["A.swift"], "medium") == ("A.swift", 2)
    assert find(tmp_path, ["A.swift"], "large") == ("A.swift", 2)
    assert find(tmp_path, ["A.swift"], "failed") == ("A.swift", 3)
    assert find(tmp_path, ["A.swift"], "b") == ("A.swift", 4)
    assert find(tmp_path, ["A.swift"], "code") is None  # a payload label is not a case
    assert find(tmp_path, ["A.swift"], "huge") is None  # a switch pattern is not a declaration

def test_swift_case_list_nested_payload_and_wrapped_lines(tmp_path):
    """#78 review: nested payload parentheses and a list wrapped across lines still declare every case."""
    (tmp_path / "A.swift").write_text(
        "enum E {\n"
        "    case ok((Int, Int)), run(handler: (Int) -> Void), stop\n"
        "    case small,\n"
        "         medium,\n"
        "         large\n"
        "}\n", encoding="utf-8")
    find = pt_review_pt_review_declarations.find_declaration
    assert find(tmp_path, ["A.swift"], "run") == ("A.swift", 2)
    assert find(tmp_path, ["A.swift"], "stop") == ("A.swift", 2)
    assert find(tmp_path, ["A.swift"], "medium") == ("A.swift", 3)
    assert find(tmp_path, ["A.swift"], "large") == ("A.swift", 3)

def test_declaration_skips_test_files(tmp_path):
    (tmp_path / "Tests").mkdir()
    (tmp_path / "Tests" / "T.swift").write_text("struct Foo {}\n", encoding="utf-8")
    assert pt_review_pt_review_declarations.find_declaration(tmp_path, ["Tests/T.swift"], "Foo") is None

def test_declaration_line_in_fixture(tmp_path):
    proj = swift(tmp_path)
    hit = pt_review_pt_review_declarations.find_declaration(proj, ["Sources/Kit/Notifications.swift"], "NotificationPreferences")
    assert hit == ("Sources/Kit/Notifications.swift", 12)

def test_python_fixture_unchanged(tmp_path, capsys):
    proj = basic(tmp_path)
    assert contract_pt_review_declarations(proj) == 0
    assert "declaration" not in capsys.readouterr().out
    wb = proj / "src" / "minisheet" / "workbook.py"
    wb.write_text(wb.read_text(encoding="utf-8").replace(
        "def set(self, ref: str, raw: str) -> list[str]", "def set(self, raw: str, ref: str) -> set[str]"), encoding="utf-8")
    assert contract_pt_review_declarations(proj) == 1
    assert "parameter order differs" in capsys.readouterr().out

def git_pt_review_declarations(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout.strip()

@pytest.fixture()
def repo_pt_review_declarations(tmp_path: Path) -> Path:
    r = tmp_path / "repo"
    r.mkdir()
    git_pt_review_declarations(r, "init", "-q")
    git_pt_review_declarations(r, "config", "user.email", "t@t")
    git_pt_review_declarations(r, "config", "user.name", "t")
    (r / "base.py").write_text("x = 1\n", encoding="utf-8")
    git_pt_review_declarations(r, "add", "base.py")
    git_pt_review_declarations(r, "commit", "-q", "-m", "base")
    return r

def test_diff_uses_newest_checkpoint_sha(repo_pt_review_declarations):
    base = git_pt_review_declarations(repo_pt_review_declarations, "rev-parse", "HEAD")
    (repo_pt_review_declarations / "new.py").write_text("y = 2\n", encoding="utf-8")
    git_pt_review_declarations(repo_pt_review_declarations, "add", "new.py")  # shadow commit holding new.py without moving HEAD
    tree = git_pt_review_declarations(repo_pt_review_declarations, "write-tree")
    sha = git_pt_review_declarations(repo_pt_review_declarations, "commit-tree", tree, "-p", base, "-m", "T1")
    git_pt_review_declarations(repo_pt_review_declarations, "update-ref", "refs/superlite/r/T1", sha)
    git_pt_review_declarations(repo_pt_review_declarations, "reset", "-q")
    (repo_pt_review_declarations / ".superlite").mkdir()
    (repo_pt_review_declarations / ".superlite" / "checkpoints.json").write_text(
        json.dumps({"entries": [{"task": "T0", "sha": base}, {"task": "T1", "sha": sha}]}), encoding="utf-8")
    assert pt_review_pt_review_declarations.diff_head(repo_pt_review_declarations) == sha
    assert "new.py" in pt_review_pt_review_declarations.git_diff_stat(repo_pt_review_declarations, base)
    assert "new.py" in pt_review_pt_review_declarations.source_excerpts(repo_pt_review_declarations, base, ["new.py"])

def test_diff_without_checkpoints_uses_working_tree(repo_pt_review_declarations):
    base = git_pt_review_declarations(repo_pt_review_declarations, "rev-parse", "HEAD")
    assert pt_review_pt_review_declarations.diff_head(repo_pt_review_declarations) is None
    (repo_pt_review_declarations / "base.py").write_text("x = 2\n", encoding="utf-8")
    assert "base.py" in pt_review_pt_review_declarations.git_diff_stat(repo_pt_review_declarations, base)

@pytest.mark.parametrize("entries", [[{"sha": None}], [{"sha": "--output=x"}], [{"sha": 5}], "abc", {"a": 1}, [], [{}]])
def test_diff_head_malformed_entries_is_none(tmp_path, entries):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "checkpoints.json").write_text(json.dumps({"entries": entries}), encoding="utf-8")
    assert pt_review_pt_review_declarations.diff_head(tmp_path) is None

def test_diff_head_accepts_short_ids(tmp_path):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "checkpoints.json").write_text(json.dumps({"entries": [{"sha": "a1"}, {"sha": "b2"}]}), encoding="utf-8")
    assert pt_review_pt_review_declarations.diff_head(tmp_path) == "b2"

# ---- Removes: the contract skips names a committed task removed
RM_HEAD = "# plan\n\n```mermaid\nflowchart LR\n%% taskgraph\nP1 --> X2\n```\n\n"

def rm_plan(tmp_path: Path, p1_owns: str = "A.swift", p1_produces: str = "`struct Card`, `typealias AnyBoardCard = Card`",
            removes: str = "typealias AnyBoardCard (P1)") -> "pt_review.Plan":
    (tmp_path / "A.swift").write_text("struct Card {}\n", encoding="utf-8")
    (tmp_path / "plan.md").write_text(
        RM_HEAD + f"### P1 cards · Complexity 3\n**Owns:** {p1_owns}\n**Produces:** {p1_produces}\n\n"
        f"### X2 drop · Complexity 3\n**Owns:** B.swift\n**Removes:** {removes}\n**Produces:** none\n\n"
        "## Review Focus\n- cards: state\n", encoding="utf-8")
    return pt_review_pt_review_declarations.parse_plan(tmp_path / "plan.md")

def ledger_pt_review_declarations(tmp_path: Path, text: str) -> Path:
    p = tmp_path / ".superlite" / "progress.md"
    p.parent.mkdir(exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p

def test_committed_tasks_reads_commit_lines(tmp_path):
    p = ledger_pt_review_declarations(tmp_path, "- commit T1 abc1234\n- commit X2 0123456789abcdef\n- Ruling: commit T3 later\n* commit T2 abcdef1\n- commit T4 zz\n")
    assert pt_review_pt_review_declarations.committed_tasks(p) == {"T1", "X2", "T2"}
    assert pt_review_pt_review_declarations.committed_tasks(tmp_path / "missing.md") == set()

def test_removes_entries_forms(tmp_path):
    plan = rm_plan(tmp_path, removes="typealias AnyBoardCard (P1b) · `kinds`, PeriodTab: Codable (bridge)")
    assert pt_review_pt_review_declarations.removes_entries(plan) == [("X2", "AnyBoardCard", "P1b"), ("X2", "kinds", None), ("X2", "PeriodTab", None)]
    assert pt_review_pt_review_declarations.removes_entries(rm_plan(tmp_path, removes="none")) == []
    (tmp_path / "plan.md").write_text(RM_HEAD + "### P1 c · Complexity 3\n**Owns:** A.swift\n**Produces:** `struct Card`\n", encoding="utf-8")
    assert pt_review_pt_review_declarations.removes_entries(pt_review_pt_review_declarations.parse_plan(tmp_path / "plan.md")) == []

@pytest.mark.parametrize("removes,hits", [("load", ["P1"]), ("Store.load", ["P1"]), ("oad", []), ("load (P9)", [])])
def test_removes_hits_matches_qualified_and_leaf(tmp_path, removes, hits):
    plan = rm_plan(tmp_path, p1_produces="`Store.load(id: String) -> Item`", removes=removes)
    assert [h[3] for h in pt_review_pt_review_declarations.removes_hits(plan)] == [hits]

def test_removes_hits_never_hits_the_remover(tmp_path):
    plan = rm_plan(tmp_path, removes="Card")
    (tmp_path / "plan.md").write_text(
        RM_HEAD + "### P1 c · Complexity 3\n**Owns:** A.swift\n**Produces:** none\n\n"
        "### X2 d · Complexity 3\n**Owns:** B.swift\n**Removes:** Card\n**Produces:** `struct Card`\n", encoding="utf-8")
    assert [h[3] for h in pt_review_pt_review_declarations.removes_hits(pt_review_pt_review_declarations.parse_plan(tmp_path / "plan.md"))] == [[]]
    assert plan

def test_removed_name_skipped_once_remover_committed(tmp_path):
    plan = rm_plan(tmp_path)
    ms, _n = pt_review_pt_review_declarations.check_interfaces(plan, tmp_path, None, committed={"P1"})
    assert len(ms) == 1 and "AnyBoardCard" in ms[0].msg
    assert pt_review_pt_review_declarations.check_interfaces(plan, tmp_path, None, committed={"P1", "X2"}) == ([], 1)
    assert pt_review_pt_review_declarations.REMOVED_NOTES == ["P1 Produces AnyBoardCard: removed by X2"]

def test_check_interfaces_reads_root_ledger(tmp_path):
    plan = rm_plan(tmp_path)
    assert len(pt_review_pt_review_declarations.check_interfaces(plan, tmp_path, None)[0]) == 1
    ledger_pt_review_declarations(tmp_path, "- commit X2 abc1234\n")
    assert pt_review_pt_review_declarations.check_interfaces(plan, tmp_path, None) == ([], 1)

@pytest.mark.parametrize("seam", [None, "P1,X2"])
def test_contract_prints_removed_note(tmp_path, capsys, seam):
    rm_plan(tmp_path)
    led = ledger_pt_review_declarations(tmp_path, "- commit X2 abc1234\n")
    argv = ["contract", "--plan", str(tmp_path / "plan.md"), "--root", str(tmp_path), "--ledger", str(led)]
    if seam:
        argv += ["--seam", seam]
    assert pt_review_pt_review_declarations.main(argv) == 0
    assert "note: part1: P1 Produces AnyBoardCard: removed by X2; not checked" in capsys.readouterr().out

@pytest.mark.parametrize("done", [True, False])
def test_python_removed_item_skipped(tmp_path, done):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "pkg" / "mod.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "plan.md").write_text(
        RM_HEAD + "### P1 m · Complexity 3\n**Owns:** pkg/mod.py\n**Produces:** `pkg.mod.gone(x: int) -> int`\n\n"
        "### X2 d · Complexity 3\n**Owns:** pkg/other.py\n**Removes:** gone (P1)\n**Produces:** none\n", encoding="utf-8")
    plan = pt_review_pt_review_declarations.parse_plan(tmp_path / "plan.md")
    ms, _n = pt_review_pt_review_declarations.check_interfaces(plan, tmp_path, None, committed={"X2"} if done else set())
    assert (ms == []) if done else (len(ms) == 1)

# ---- JS function keys and class fields declare
API_JS = ("export const api = {\n  postJson: (url, body) => fetch(url),\n  items: [],\n  load: async function (id) {\n  },\n"
          "  one: x => x + 1,\n  later: async (\n    a,\n  ) => a,\n  gen: function* () {},\n  count: 3,\n};\n")

@pytest.mark.parametrize("suffix", [".js", ".mjs", ".cjs", ".jsx"])
def test_js_function_keys_declare(tmp_path, suffix):
    (tmp_path / f"api{suffix}").write_text(API_JS, encoding="utf-8")
    find = pt_review_pt_review_declarations.find_declaration
    for name, line in (("postJson", 2), ("load", 4), ("one", 6), ("later", 7), ("gen", 10)):
        assert find(tmp_path, [f"api{suffix}"], name) == (f"api{suffix}", line), name
    for name in ("items", "count"):
        assert find(tmp_path, [f"api{suffix}"], name) is None, name

def test_js_class_fields_declare(tmp_path):
    (tmp_path / "store.js").write_text(
        "class Store {\n  count = 0;\n  static #cache = new Map();\n  handler = (e) => {\n    total = e.n;\n    this.x = 1;\n  };\n"
        "  ready;\n  save() {\n    pending = 1;\n  }\n}\nlimit = 5;\n", encoding="utf-8")
    find = pt_review_pt_review_declarations.find_declaration
    for name, line in (("count", 2), ("cache", 3), ("handler", 4), ("ready", 8)):
        assert find(tmp_path, ["store.js"], name) == ("store.js", line), name
    for name in ("total", "x", "pending", "limit"):
        assert find(tmp_path, ["store.js"], name) is None, name

def test_ts_class_field_without_type_declares(tmp_path):
    (tmp_path / "shape.ts").write_text("export class Shape {\n  sides = 4;\n  area(): number { return 0; }\n}\n", encoding="utf-8")
    assert pt_review_pt_review_declarations.find_declaration(tmp_path, ["shape.ts"], "sides") == ("shape.ts", 2)

def test_js_value_keys_and_calls_stay_values(tmp_path):
    (tmp_path / "app.js").write_text(
        "export function main() {\n  load();\n  this.flush();\n  const r = render(x);\n  items: [],\n"
        "  cb: callback,\n  label: \"x\" ? a : b,\n  case: 1,\n}\n", encoding="utf-8")
    for name in ("cb", "label", "items", "load"):
        assert pt_review_pt_review_declarations.find_declaration(tmp_path, ["app.js"], name) is None, name

@pytest.mark.parametrize("produces,bad", [("`api.postJson(url: string, body: object) -> Promise`", 0), ("`api.missing(url: string) -> Promise`", 1)])
def test_js_function_key_end_to_end(tmp_path, produces, bad):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "api.js").write_text(API_JS, encoding="utf-8")
    (tmp_path / "plan.md").write_text(
        RM_HEAD + f"### P1 api · Complexity 3\n**Owns:** src/api.js\n**Produces:** {produces}\n\n"
        "### X2 d · Complexity 3\n**Owns:** src/b.js\n**Produces:** none\n", encoding="utf-8")
    ms, _n = pt_review_pt_review_declarations.check_interfaces(pt_review_pt_review_declarations.parse_plan(tmp_path / "plan.md"), tmp_path, None)
    assert len(ms) == bad
    if bad:
        assert "`missing` not declared" in ms[0].msg

def test_js_class_fields_survive_generator_methods(tmp_path):
    (tmp_path / "gen.js").write_text(
        "class A {\n  *walk() {\n    inner = 1;\n  }\n  ready;\n}\n", encoding="utf-8")
    assert pt_review_pt_review_declarations.find_declaration(tmp_path, ["gen.js"], "ready") == ("gen.js", 5)
    assert pt_review_pt_review_declarations.find_declaration(tmp_path, ["gen.js"], "inner") is None

def test_js_class_wrapped_params_and_array_elements_are_not_fields(tmp_path):
    (tmp_path / "w.js").write_text(
        "class A {\n  constructor(\n    wrapped\n  ) {}\n  list = [\n    element\n  ];\n  real;\n}\n", encoding="utf-8")
    assert pt_review_pt_review_declarations.find_declaration(tmp_path, ["w.js"], "wrapped") is None
    assert pt_review_pt_review_declarations.find_declaration(tmp_path, ["w.js"], "element") is None
    assert pt_review_pt_review_declarations.find_declaration(tmp_path, ["w.js"], "real") == ("w.js", 8)

def test_js_class_word_that_is_not_a_class_head_opens_no_class_body(tmp_path):
    (tmp_path / "k.js").write_text(
        "const o = {\n  class: \"btn\",\n  run() {\n    x = 1;\n  },\n};\n"
        "const t = `<p class=\"row\">`;\nfunction f() {\n  y = 2;\n}\n", encoding="utf-8")
    assert pt_review_pt_review_declarations.find_declaration(tmp_path, ["k.js"], "x") is None
    assert pt_review_pt_review_declarations.find_declaration(tmp_path, ["k.js"], "y") is None


# ---- test_pt_review_exception_class_415
# #415: a class with no signature of its own (an exception subclass) is checked by existence and base class.
_spec_pt_review_exception_class_415 = importlib.util.spec_from_file_location("pt_review", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_review_pt_review_exception_class_415 = importlib.util.module_from_spec(_spec_pt_review_exception_class_415)

sys.modules["pt_review"] = pt_review_pt_review_exception_class_415

_spec_pt_review_exception_class_415.loader.exec_module(pt_review_pt_review_exception_class_415)

ERRORS = '''\
class ParseError(Exception):
    pass


class LookupFailed(KeyError):
    """No __init__ of its own."""


class CodedError(ValueError):
    def __init__(self, msg: str, code: int = 1) -> None:
        super().__init__(msg)
        self.code = code


class Store(dict):
    pass


class Plain:
    def __init__(self, path: str) -> None:
        self.path = path


def boom(n: int) -> None:
    raise ParseError(n)
'''

def project_pt_review_exception_class_415(root: Path) -> Path:
    (root / "src" / "pkg").mkdir(parents=True)
    (root / "src" / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (root / "src" / "pkg" / "errors.py").write_text(ERRORS, encoding="utf-8")
    return root

def check_pt_review_exception_class_415(root: Path, produces: str) -> tuple[list[str], int]:
    project_pt_review_exception_class_415(root)
    (root / "plan.md").write_text(
        "# p\n\n```mermaid\nflowchart LR\n%% taskgraph\nT1\n```\n\n"
        f"### T1 errors · Complexity 3\n**Owns:** src/pkg/errors.py\n**Produces:** {produces}\n\n"
        "## Review Focus\n- errors: state\n", encoding="utf-8")
    out, n = pt_review_pt_review_exception_class_415.check_interfaces(pt_review_pt_review_exception_class_415.parse_plan(root / "plan.md"), root, None)
    return [m.msg for m in out], n

@pytest.mark.parametrize("args_src, names", [
    ("Exception", ["Exception"]),
    ("KeyError, Mixin", ["KeyError", "Mixin"]),
    ("path: str", None),
    ("x=1", None),
    ("*a", None),
    ("a, /", None),
    ("*, a", None),
    ("", None),
])
def test_base_names(args_src, names):
    assert pt_review_pt_review_exception_class_415._base_names(args_src) == names

def test_exception_class_without_init_matches_its_base(tmp_path):
    assert check_pt_review_exception_class_415(tmp_path, "pkg.errors.ParseError(Exception)") == ([], 1)

def test_indirect_base_matches(tmp_path):
    assert check_pt_review_exception_class_415(tmp_path, "pkg.errors.LookupFailed(LookupError)") == ([], 1)

def test_several_exception_classes_log_nothing(tmp_path):
    produces = "pkg.errors.ParseError(Exception) · pkg.errors.LookupFailed(KeyError) · pkg.errors.CodedError(ValueError)"
    assert check_pt_review_exception_class_415(tmp_path, produces) == ([], 3)

def test_wrong_base_is_a_mismatch(tmp_path):
    msgs, _n = check_pt_review_exception_class_415(tmp_path, "pkg.errors.ParseError(ValueError)")
    assert msgs == ["T1 Produces: pkg.errors.ParseError: base class 'ValueError' not in its bases "
                    "(Exception, BaseException, object)"]

def test_no_signature_error_is_gone(tmp_path):
    msgs, _n = check_pt_review_exception_class_415(tmp_path, "pkg.errors.ParseError(Exception) · pkg.errors.Store(path: str)")
    assert not any("no signature found" in m for m in msgs)
    assert msgs == []

def test_missing_class_still_reported(tmp_path):
    msgs, _n = check_pt_review_exception_class_415(tmp_path, "pkg.errors.Missing(Exception)")
    assert msgs == ["T1 Produces: pkg.errors.Missing: AttributeError: Missing not found in pkg.errors"]

def test_constructor_signature_still_compared(tmp_path):
    msgs, _n = check_pt_review_exception_class_415(tmp_path, "pkg.errors.CodedError(msg: str, code: int = 2)")
    assert len(msgs) == 1
    assert msgs[0].endswith("parameter 'code' default is 1, planned 2")

def test_plain_class_constructor_unchanged(tmp_path):
    assert check_pt_review_exception_class_415(tmp_path, "pkg.errors.Plain(path: str) · pkg.errors.Plain(path)") == ([], 2)

def test_read_real_reports_bases(tmp_path):
    project_pt_review_exception_class_415(tmp_path)
    got = pt_review_pt_review_exception_class_415.read_real(tmp_path, [("pkg.errors", ["ParseError"]), ("pkg.errors", ["Plain"]),
                                         ("pkg.errors", ["boom"])])
    assert got[0]["ok"] is True
    assert got[0]["params"] is None
    assert got[0]["bases"] == ["Exception", "BaseException", "object"]
    assert got[0]["file"].endswith("errors.py")
    assert got[1]["bases"] == ["object"]
    assert [p["name"] for p in got[1]["params"]] == ["path"]
    assert got[2]["bases"] is None


# ---- test_pt_review_keyword_spans_1319
# pt_review contract part 1: a span made only of keywords declares no name (#1319).
ROOT_pt_review_keyword_spans_1319 = Path(__file__).resolve().parents[2]

_spec_pt_review_keyword_spans_1319 = importlib.util.spec_from_file_location("pt_review", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_review_pt_review_keyword_spans_1319 = importlib.util.module_from_spec(_spec_pt_review_keyword_spans_1319)

sys.modules["pt_review"] = pt_review_pt_review_keyword_spans_1319

_spec_pt_review_keyword_spans_1319.loader.exec_module(pt_review_pt_review_keyword_spans_1319)

@pytest.mark.parametrize("exts", [(".swift",), (".ts",), (".kt",)])
@pytest.mark.parametrize("span", [
    "async let", "static func", "class func", "case let", "export default",
    "public static func", "static let", "final class", "export const", "async  let",
])
def test_keyword_only_spans_declare_nothing(span, exts):
    assert pt_review_pt_review_keyword_spans_1319.symbol_names(f"`{span}`", exts) == []
    assert pt_review_pt_review_keyword_spans_1319.symbol_names(f"runs both fetches with `{span}`", exts) == []
    assert pt_review_pt_review_keyword_spans_1319.symbol_names(span, exts) == []

@pytest.mark.parametrize("item, want", [
    ("`func open()`", ["open"]),
    ("`var type: String`", ["type"]),
    ("`case open, closed`", ["open", "closed"]),
    ("`async let x = f()`", ["x"]),
    ("`public static func make() -> Foo`", ["make"]),
    ("`static let shared = Store()`", ["shared"]),
    ("`case let`, `struct Loader`", ["Loader"]),
])
def test_keyword_names_with_a_tail_still_declare(item, want):
    assert pt_review_pt_review_keyword_spans_1319.symbol_names(item, (".swift",)) == want

def test_async_let_prose_gives_no_mismatch(tmp_path):
    (tmp_path / "Loader.swift").write_text(
        "struct Loader {\n    func load() async {\n        async let a = fetch()\n        _ = await a\n    }\n}\n",
        encoding="utf-8")
    (tmp_path / "plan.md").write_text(
        "# p\n\n### T1 loader · Complexity 2\n**Owns:** Loader.swift\n"
        "**Produces:** `Loader.load()` runs both fetches with `async let` · `static func` helpers stay private\n\n"
        "## Review Focus\n- loader: state\n", encoding="utf-8")
    plan = pt_review_pt_review_keyword_spans_1319.parse_plan(tmp_path / "plan.md")
    assert [m.msg for m in pt_review_pt_review_keyword_spans_1319.check_interfaces(plan, tmp_path, None)[0]] == []

@pytest.mark.parametrize("span, ext", [
    ("`async throws`", ".swift"),
    ("`async throws -> Data`", ".swift"),
    ("`async rethrows`", ".swift"),
    ("`public readonly`", ".ts"),
    ("`static readonly`", ".ts"),
    ("`public suspend`", ".kt"),
])
def test_effect_keywords_after_a_prefix_declare_nothing(span, ext):
    assert pt_review_pt_review_keyword_spans_1319.symbol_names(span, (ext,)) == []

@pytest.mark.parametrize("span, ext, want", [
    ("`func suspend()`", ".swift", ["suspend"]),
    ("`public func suspend() async`", ".swift", ["suspend"]),
    ("`var readonly: Bool`", ".swift", ["readonly"]),
    ("`def readonly(self) -> bool`", ".swift", ["readonly"]),
    ("`public readonly()`", ".ts", ["readonly"]),
    ("`var readonly = true`", ".swift", ["readonly"]),
    ("`readonly: boolean`", ".ts", ["readonly"]),
    ("`func load() async throws -> Data`", ".swift", ["load"]),
])
def test_effect_keyword_names_with_a_tail_still_declare(span, ext, want):
    assert pt_review_pt_review_keyword_spans_1319.symbol_names(span, (ext,)) == want


# ---- test_pt_review_locate_512
# #512: a Produces name resolves to the module the owning task owns before any same-named package module.
_spec_pt_review_locate_512 = importlib.util.spec_from_file_location("pt_review", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_review_pt_review_locate_512 = importlib.util.module_from_spec(_spec_pt_review_locate_512)

sys.modules["pt_review"] = pt_review_pt_review_locate_512

_spec_pt_review_locate_512.loader.exec_module(pt_review_pt_review_locate_512)

NOTE_pt_review_locate_512 = ("note: part1: T1 Produces registry.register: registry matches "
        "src/proj/a/registry.py, src/proj/b/registry.py; write the full module path")

def write_pt_review_locate_512(root: Path, rel: str, text: str) -> None:
    f = root / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")

def base(root: Path) -> None:
    write_pt_review_locate_512(root, "src/proj/__init__.py", "")
    write_pt_review_locate_512(root, "src/proj/sub/__init__.py", "")

def make_plan_pt_review_locate_512(root: Path, owns: str, produces: str, consumer: bool = False) -> Path:
    t2 = ""
    edge = ""
    if consumer:
        edge = "T1 --> T2\n"
        t2 = ("### T2 use · Complexity 2\n**Owns:** src/proj/use.py\n"
              "**Consumes:** registry.register(name: str) -> None (T1)\n\n")
    (root / "plan.md").write_text(
        f"# p\n\n```mermaid\nflowchart LR\n%% taskgraph\nT1\n{edge}```\n\n"
        f"### T1 reg · Complexity 3\n**Owns:** {owns}\n**Produces:** {produces}\n\n{t2}"
        "## Review Focus\n- reg: state\n", encoding="utf-8")
    return root / "plan.md"

def locate(root: Path, plan_path: Path):
    plan = pt_review_pt_review_locate_512.parse_plan(plan_path)
    items = pt_review_pt_review_locate_512.planned_items(plan, None)
    return pt_review_pt_review_locate_512.locate(root, plan, items[0])

def two_registries(root: Path, same: bool) -> None:
    base(root)
    write_pt_review_locate_512(root, "src/proj/a/__init__.py", "")
    write_pt_review_locate_512(root, "src/proj/b/__init__.py", "")
    write_pt_review_locate_512(root, "src/proj/a/registry.py", "def register(name: str) -> None: pass\n")
    write_pt_review_locate_512(root, "src/proj/b/registry.py",
          "def register(a, b): pass\n" if same else "def other(): pass\n")

def run_contract(root: Path, *extra: str, capsys) -> tuple[int, str]:
    rc = pt_review_pt_review_locate_512.main(["contract", "--plan", str(root / "plan.md"), "--root", str(root), *extra])
    return rc, capsys.readouterr().out

def split_registry(root: Path) -> None:
    base(root)
    write_pt_review_locate_512(root, "src/proj/registry.py", "def register(a, b): pass\n")
    write_pt_review_locate_512(root, "src/proj/sub/registry.py", "def register(name: str) -> None: pass\n")

def test_owned_module_wins_over_same_named_package_module(tmp_path, capsys):
    split_registry(tmp_path)
    p = make_plan_pt_review_locate_512(tmp_path, "src/proj/sub/registry.py, tests/test_registry.py",
                  "registry.register(name: str) -> None")
    assert locate(tmp_path, p) == ("proj.sub.registry", ["register"], tmp_path / "src/proj/sub/registry.py")
    rc, out = run_contract(tmp_path, capsys=capsys)
    assert rc == 0 and "PASS: verified: contract" in out

def test_owned_suffix_of_two_parts(tmp_path):
    split_registry(tmp_path)
    p = make_plan_pt_review_locate_512(tmp_path, "src/proj/sub/registry.py", "sub.registry.register(name: str) -> None")
    assert locate(tmp_path, p)[0] == "proj.sub.registry"

def test_full_module_path_still_resolves(tmp_path, capsys):
    split_registry(tmp_path)
    p = make_plan_pt_review_locate_512(tmp_path, "src/proj/sub/registry.py", "proj.sub.registry.register(name: str) -> None")
    assert locate(tmp_path, p)[0] == "proj.sub.registry"
    rc, out = run_contract(tmp_path, capsys=capsys)
    assert rc == 0

def test_two_owned_modules_pick_the_one_that_defines_the_name(tmp_path):
    two_registries(tmp_path, same=False)
    p = make_plan_pt_review_locate_512(tmp_path, "src/proj/a/registry.py, src/proj/b/registry.py",
                  "registry.register(name: str) -> None")
    assert locate(tmp_path, p)[0] == "proj.a.registry"

def test_ambiguous_owned_modules_note_instead_of_mismatch(tmp_path, capsys):
    two_registries(tmp_path, same=True)
    p = make_plan_pt_review_locate_512(tmp_path, "src/proj/a/registry.py, src/proj/b/registry.py",
                  "registry.register(name: str) -> None")
    rc, out = run_contract(tmp_path, capsys=capsys)
    assert rc == 0
    assert NOTE_pt_review_locate_512 in out
    assert "Produces:" not in out
    mism, n = pt_review_pt_review_locate_512.check_interfaces(pt_review_pt_review_locate_512.parse_plan(p), tmp_path, None)
    assert mism == [] and n == 1

def test_ambiguous_note_in_seam_run(tmp_path, capsys):
    two_registries(tmp_path, same=True)
    make_plan_pt_review_locate_512(tmp_path, "src/proj/a/registry.py, src/proj/b/registry.py",
              "registry.register(name: str) -> None", consumer=True)
    rc, out = run_contract(tmp_path, "--seam", "T1,T2", capsys=capsys)
    assert NOTE_pt_review_locate_512 in out

def test_unowned_name_keeps_old_resolution(tmp_path):
    base(tmp_path)
    write_pt_review_locate_512(tmp_path, "src/proj/registry.py", "def register(a, b): pass\n")
    write_pt_review_locate_512(tmp_path, "src/proj/sub/other.py", "def x(): pass\n")
    p = make_plan_pt_review_locate_512(tmp_path, "src/proj/sub/other.py", "registry.register(a, b) -> None")
    assert locate(tmp_path, p)[0] == "proj.registry"


# ---- test_pt_review_name_default_432
# #432: a planned name default is a mismatch when the code's default is a literal or a call.
_spec_pt_review_name_default_432 = importlib.util.spec_from_file_location("pt_review", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_review_pt_review_name_default_432 = importlib.util.module_from_spec(_spec_pt_review_name_default_432)

sys.modules["pt_review"] = pt_review_pt_review_name_default_432

_spec_pt_review_name_default_432.loader.exec_module(pt_review_pt_review_name_default_432)

CORE_pt_review_name_default_432 = '''\
import re

TID = re.compile("T")
LIMIT = 10


def none_default(text: str, tid=None) -> list:
    return []


def call_default(text: str, tid=re.compile("T")) -> list:
    return []


def name_default(text: str, tid=TID) -> list:
    return []


def neg_default(n: int = -1) -> int:
    return n


def kw_none(text: str, *, tid=None) -> list:
    return []


def expr_default(n: int = LIMIT + 1) -> int:
    return n


class Box:
    def put(self, x: int, tid=None) -> None:
        return None
'''

def check_pt_review_name_default_432(root: Path, produces: str) -> tuple[list[str], int]:
    (root / "src" / "pkg").mkdir(parents=True)
    (root / "src" / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (root / "src" / "pkg" / "core.py").write_text(CORE_pt_review_name_default_432, encoding="utf-8")
    (root / "plan.md").write_text(
        "# p\n\n```mermaid\nflowchart LR\n%% taskgraph\nT1\n```\n\n"
        f"### T1 core · Complexity 3\n**Owns:** src/pkg/core.py\n**Produces:** {produces}\n\n"
        "## Review Focus\n- core: state\n", encoding="utf-8")
    out, n = pt_review_pt_review_name_default_432.check_interfaces(pt_review_pt_review_name_default_432.parse_plan(root / "plan.md"), root, None)
    return [m.msg for m in out], n

@pytest.mark.parametrize("src, hit", [
    ("None", True), ("-1", True), ("'x'", True), ("(1, 2)", True), ("[]", True), ("{}", True),
    ("set()", True), ("re.compile('T')", True), ("id_re()", True),
    ("TID", False), ("a.b", False), ("LIMIT + 1", False), ("x[0]", False), ("lambda: 0", False),
    ("{[]}", False), ("", False), (None, False), ("(", False),
])
def test_literal_or_call(src, hit):
    assert pt_review_pt_review_name_default_432._literal_or_call(src) is hit

@pytest.mark.parametrize("planned, real_repr, real_src, same", [
    ("TID", "None", "None", False),
    ("TID", "re.compile('T')", "re.compile('T')", False),
    ("TID", "re.compile('x')", "id_re()", False),
    ("metrics.TID", "8080", "8080", False),
    ("TID", "-1", "-1", False),
    ("TID", "'x'", "'x'", False),
    ("TID", "()", "()", False),
    ("TID", "re.compile('x')", "TID", True),
    ("TID", "re.compile('x')", "metrics.TID", True),
    ("TID", "re.compile('x')", "OTHER", False),
    ("TID", "11", "LIMIT + 1", True),
    ("TID", "re.compile('x')", "x[0]", True),
    ("TID", "re.compile('x')", None, True),
    ("TID", "re.compile('x')", "", True),
    ("Path('.')", "PosixPath('.')", "None", True),
    ("0", "8080", "8080", False),
    ("0", "0", "ZERO", True),
])
def test_same_default__pt_review_name_default_432(planned, real_repr, real_src, same):
    assert pt_review_pt_review_name_default_432._same_default(planned, real_repr, real_src) is same

def test_none_default_is_a_mismatch(tmp_path):
    msgs, _n = check_pt_review_name_default_432(tmp_path, "pkg.core.none_default(text: str, tid=TID) -> list")
    assert len(msgs) == 1
    assert msgs[0].endswith("pkg.core.none_default: parameter 'tid' default is None, planned TID")

def test_call_default_is_a_mismatch(tmp_path):
    msgs, _n = check_pt_review_name_default_432(tmp_path, "pkg.core.call_default(text: str, tid=TID) -> list")
    assert len(msgs) == 1
    assert msgs[0].endswith("parameter 'tid' default is re.compile('T'), planned TID")

def test_keyword_only_and_method_none_defaults_are_mismatches(tmp_path):
    msgs, n = check_pt_review_name_default_432(tmp_path, "pkg.core.kw_none(text: str, *, tid=TID) -> list · pkg.core.Box.put(x: int, tid=TID) -> None")
    assert n == 2
    assert len(msgs) == 2
    assert all(m.endswith("parameter 'tid' default is None, planned TID") for m in msgs)

def test_negative_literal_default_is_a_mismatch(tmp_path):
    msgs, _n = check_pt_review_name_default_432(tmp_path, "pkg.core.neg_default(n: int = LIMIT) -> int")
    assert len(msgs) == 1
    assert msgs[0].endswith("parameter 'n' default is -1, planned LIMIT")

def test_dotted_planned_name_against_none_is_a_mismatch(tmp_path):
    msgs, _n = check_pt_review_name_default_432(tmp_path, "pkg.core.none_default(text: str, tid=core.TID) -> list")
    assert len(msgs) == 1
    assert msgs[0].endswith("parameter 'tid' default is None, planned core.TID")

def test_name_default_still_matches_by_name(tmp_path):
    assert check_pt_review_name_default_432(tmp_path, "pkg.core.name_default(text: str, tid=TID) -> list") == ([], 1)

def test_other_expression_is_skipped(tmp_path):
    assert check_pt_review_name_default_432(tmp_path, "pkg.core.expr_default(n: int = LIMIT) -> int") == ([], 1)


# ---- test_pt_review_noise
# Tests for pt_review noise fixes: one Produces parser, member names, no duplicate incidents.
_spec_pt_review_noise = importlib.util.spec_from_file_location("pt_review", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_review_pt_review_noise = importlib.util.module_from_spec(_spec_pt_review_noise)

sys.modules["pt_review"] = pt_review_pt_review_noise

_spec_pt_review_noise.loader.exec_module(pt_review_pt_review_noise)

def proj_pt_review_noise(tmp_path: Path) -> Path:
    dest = tmp_path / "noiseproj"
    shutil.copytree(FIXTURES / "review_noise", dest)
    return dest

def contract_pt_review_noise(p: Path, *extra: str) -> int:
    return pt_review_pt_review_noise.main(["contract", "--plan", str(p / "plan.md"), "--root", str(p), *extra])

def mismatch_lines(out: str) -> list[str]:
    return [ln for ln in out.splitlines() if ln.startswith("MISMATCH")]

def test_eg_lines_not_produces(tmp_path, capsys):
    p = proj_pt_review_noise(tmp_path)
    plan = pt_review_pt_review_noise.parse_plan(p / "plan.md")
    assert plan.tasks["T1"].produces() == ["Strings.libraryMoreTags(_ n: Int) -> String", "Theme.Symbol.libraryTag: String"]
    assert contract_pt_review_noise(p, "--seam", "T1,T2") == 0
    out = capsys.readouterr().out
    assert mismatch_lines(out) == []

def test_dotted_member_checked_by_leaf(tmp_path, capsys):
    p = proj_pt_review_noise(tmp_path)
    assert contract_pt_review_noise(p, "--seam", "T1,T2") == 0
    capsys.readouterr()
    (p / "Sources/Kit/ThemeSymbol.swift").write_text("extension Mode {\n    case dark\n}\n")
    assert contract_pt_review_noise(p, "--seam", "T1,T2") == 1
    lines = mismatch_lines(capsys.readouterr().out)
    assert len(lines) == 1 and "`libraryTag`" in lines[0]

def test_swift_extension_and_case_declare(tmp_path):
    p = proj_pt_review_noise(tmp_path)
    plan = pt_review_pt_review_noise.parse_plan(p / "plan.md")
    files = ["Sources/Kit/ThemeSymbol.swift"]
    assert pt_review_pt_review_noise.find_declaration(p, files, "Mode")
    assert pt_review_pt_review_noise.find_declaration(p, files, "dark")
    assert pt_review_pt_review_noise.find_declaration(p, files, "nothere") is None
    assert pt_review_pt_review_noise.code_owns(plan, "T1") == ["Sources/Kit/Strings.swift", "Sources/Kit/ThemeSymbol.swift"]

def test_docs_only_task_skipped(tmp_path, capsys):
    p = proj_pt_review_noise(tmp_path)
    plan = pt_review_pt_review_noise.parse_plan(p / "plan.md")
    assert pt_review_pt_review_noise.code_owns(plan, "T3") == []
    assert contract_pt_review_noise(p) == 0
    out = capsys.readouterr().out
    assert "note: part1: T3 has no code files; Produces not checked" in out
    assert mismatch_lines(out) == []

def test_seam_run_does_not_duplicate_open_incident(tmp_path, capsys):
    p = proj_pt_review_noise(tmp_path)
    (p / "Sources/Kit/ThemeSymbol.swift").write_text("extension Mode {\n}\n")
    assert contract_pt_review_noise(p, "--seam", "T1,T2") == 1
    assert contract_pt_review_noise(p, "--seam", "T1,T2") == 1
    capsys.readouterr()
    log = [json.loads(ln) for ln in (p / ".superlite" / "incidents.jsonl").read_text().splitlines()]
    open_ = [e for e in log if e["agent"] == "pt_review" and e["resolution"] == "open"]
    assert len(open_) == 1

def test_packet_counts_distinct_items(tmp_path):
    entry = {"file": "a.swift", "line": 3, "context": "same", "agent": "pt_review", "kind": "exception",
             "resolution": "open"}
    items = pt_review_pt_review_noise.incident_items([dict(entry), dict(entry)])
    assert len(items) == 1
    assert "1 entry" in items[0].title
    other = dict(entry, context="different")
    assert "2 entries" in pt_review_pt_review_noise.incident_items([dict(entry), other])[0].title

def test_adapter_without_probe_entries_exits_0(tmp_path, capsys):
    p = proj_pt_review_noise(tmp_path)
    out_file = tmp_path / "adapter.py"
    rc = pt_review_pt_review_noise.main(["adapter", "--plan", str(p / "plan.md"), "--root", str(p), "--out", str(out_file)])
    assert rc == 0
    assert "adapter: no Probe entry lines; probes skipped" in capsys.readouterr().out
    assert not out_file.exists()

def test_same_mismatch_twice_in_one_run_logs_once(tmp_path, capsys):
    p = proj_pt_review_noise(tmp_path)
    plan = (p / "plan.md").read_text()
    (p / "Sources/Kit/ThemeSymbol.swift").write_text("extension Mode {\n}\n")
    m = pt_review_pt_review_noise.Mismatch(1, "Sources/Kit/ThemeSymbol.swift", 1, "T1 Produces: `x` not declared in a", "T1")
    orig = pt_review_pt_review_noise.check_interfaces
    pt_review_pt_review_noise.check_interfaces = lambda *a, **k: ([m, m], 2)
    try:
        assert contract_pt_review_noise(p, "--seam", "T1,T2") == 1
    finally:
        pt_review_pt_review_noise.check_interfaces = orig
    capsys.readouterr()
    log = [json.loads(ln) for ln in (p / ".superlite" / "incidents.jsonl").read_text().splitlines()]
    assert len([e for e in log if e["agent"] == "pt_review" and e["resolution"] == "open"]) == 1


# ---- test_pt_review_noise_batch
# pt_review noise batch: prose is not a symbol, the newest incident entry wins, checks run in the project's Python.
_spec_pt_review_noise_batch = importlib.util.spec_from_file_location("pt_review", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_review_pt_review_noise_batch = importlib.util.module_from_spec(_spec_pt_review_noise_batch)

sys.modules["pt_review"] = pt_review_pt_review_noise_batch

_spec_pt_review_noise_batch.loader.exec_module(pt_review_pt_review_noise_batch)

PLAN_HEAD = """# kit plan

```mermaid
flowchart LR
%% taskgraph
T1 --> T2
```

"""

@pytest.fixture
def project_python(monkeypatch):
    """Swappable fake of _pyrun.project_python (T1): fake by default, the real one when SUPERLITE_REAL=1.
    Returns expected(root): call it before the code under test; it returns the interpreter pt_review must use for root."""
    if os.environ.get("SUPERLITE_REAL") == "1":
        def expected(root):
            venv_python = Path(root) / ".venv" / "bin" / "python"
            venv_python.parent.mkdir(parents=True, exist_ok=True)
            venv_python.write_text("")  # looked up by is_file(), never run
            return str(venv_python)
        return expected
    monkeypatch.setattr(pt_review_pt_review_noise_batch.pyrun, "project_python", lambda root: f"/fake/python-for-{Path(root).name}")
    return lambda root: f"/fake/python-for-{Path(root).name}"

def swift_plan(tmp_path: Path, produces: str, owns: str = "Sources/Kit/Foo.swift") -> "pt_review.Plan":
    (tmp_path / "plan.md").write_text(
        PLAN_HEAD + f"### T1 kit · Complexity 3\n**Owns:** {owns}\n**Produces:** {produces}\n\n"
        "### T2 client · Complexity 3\n**Owns:** Sources/Kit/Client.swift\n**Consumes:** x (T1)\n"
        "**Produces:** none\n\n## Review Focus\n- kit: state\n", encoding="utf-8")
    return pt_review_pt_review_noise_batch.parse_plan(tmp_path / "plan.md")

# ---- symbol_names
def test_backticked_signatures_only():
    names = pt_review_pt_review_noise_batch.symbol_names
    assert names("`Theme.Symbol.libraryTag: String`") == ["Theme.Symbol.libraryTag"]
    assert names("`Foo.bar()` and `Baz<T>`") == ["Foo.bar", "Baz"]
    assert names("Foo.bar() and `Baz()`") == ["Foo.bar", "Baz"]  # #102: the unquoted signature is read too
    assert names("`LibraryView: View`") == ["LibraryView"]
    assert names("`Strings.libraryMoreTags(_ n: Int) -> String`") == ["Strings.libraryMoreTags"]
    assert names("`Box<T> wraps a value`") == ["Box"]
    assert names("`Foo -> Bar`") == ["Foo"]
    assert names("`.iOS(.v17)`") == []
    assert names("`Foo()` and `Foo()`") == ["Foo"]

def test_bare_names_are_not_signatures():
    """#78: a bare name, backticked or not, is prose (a command, an SDK name, a word), never a Produces symbol."""
    names = pt_review_pt_review_noise_batch.symbol_names
    for item in ("`xcodebuild`", "`swift test`", "`NSHomeDirectory`", "`translated`", "`AppModel`",
                 "`Theme.Symbol.libraryTag`", "`static`", "Foo.bar", "AppModel", "xcodebuild"):
        assert names(item) == [], item
    assert names("builds with `xcodebuild`, tests with `swift test` under `NSHomeDirectory`, strings `translated`") == []
    assert names("`AppModel(store:)` built with `xcodebuild`") == ["AppModel"]

def test_case_list_declares_every_name():
    """#78: `case small, medium, large` declares three names, with or without payloads and raw values."""
    names = pt_review_pt_review_noise_batch.symbol_names
    assert names("`case small, medium, large`") == ["small", "medium", "large"]
    assert names("case small, medium, large") == ["small", "medium", "large"]
    assert names("`case ok(Int), failed(code: Int, msg: String)`") == ["ok", "failed"]
    assert names('`case a = "x", b = "y"`') == ["a", "b"]
    assert names("`indirect case node(Tree)`") == ["node"]

def test_review_findings_symbol_rules():
    """#78 review: unquoted text is the fallback when no span names a symbol; a case list must parse whole;
    a URL or a lone `label:` is not a signature."""
    names = pt_review_pt_review_noise_batch.symbol_names
    assert names("Strings.make(_ n: Int) -> String, built with `xcodebuild`") == ["Strings.make"]
    assert names("case folding, normalisation of names") == []
    assert names("`case small, large for sizes`") == []
    assert names("`case ok((Int, Int)), failed`") == ["ok", "failed"]
    assert names("`https://api.example.com`") == []
    assert names("`store:`") == []
    assert names("`Foo: View`") == ["Foo"]

def test_unquoted_leading_identifier_only():
    names = pt_review_pt_review_noise_batch.symbol_names
    assert names("Strings.libraryMoreTags(_ n: Int) -> String") == ["Strings.libraryMoreTags"]
    assert names("LibraryView: View") == ["LibraryView"]
    assert names("Box<T>") == ["Box"]
    assert names("Foo -> Bar") == ["Foo"]
    assert names("Foo.bar") == []

def test_prose_item_yields_nothing(tmp_path):
    prose = "Package.swift platforms [.iOS(.v17)], targets Kit, init order"
    assert pt_review_pt_review_noise_batch.symbol_names(prose) == []
    assert pt_review_pt_review_noise_batch.symbol_names(f"`{prose}`") == []
    assert pt_review_pt_review_noise_batch.symbol_names("init order") == []
    assert pt_review_pt_review_noise_batch.symbol_names("") == []
    for produces in (prose, f"`{prose}`"):
        plan = swift_plan(tmp_path, produces, owns="Package.swift, Sources/Kit/Foo.swift")
        msgs, checked = pt_review_pt_review_noise_batch.check_interfaces(plan, tmp_path, ["T1"])
        assert [m.msg for m in msgs] == [], produces
        assert checked == 0

def test_file_name_is_not_a_symbol():
    names = pt_review_pt_review_noise_batch.symbol_names
    assert names("`Package.swift`") == []
    assert names("Package.swift") == []
    assert names("`Theme.md`") == []
    assert names("`data.json`") == []
    assert names("`Foo()` in `Foo.swift`") == ["Foo"]
    assert names("`Foo.swiftUI()`") == ["Foo.swiftUI"]

def test_declaration_keywords_are_not_symbols():
    names = pt_review_pt_review_noise_batch.symbol_names
    assert names("`struct Foo`") == ["Foo"]
    assert names("`public final class Foo: Bar`") == ["Foo"]
    assert names("`static func make(_ x: Int) -> Foo`") == ["make"]
    assert names("`enum Mode: String`") == ["Mode"]
    assert names("`func make`") == ["make"]
    assert names("`var count: Int`") == ["count"]
    assert names("`let x = 1`") == ["x"]
    assert names("`static`") == []  # a lone keyword declares nothing
    assert names("struct Foo") == ["Foo"]
    assert names("enum Mode: String") == ["Mode"]
    assert names("func make(x: Int)") == ["make"]
    assert names("static func make() -> Foo") == ["make"]
    assert names("class hierarchy") == []  # lowercase word after a keyword is prose
    assert names("type system") == []
    assert names("struct Foo and Bar") == []
    assert names("classify(x)") == ["classify"]  # a name that merely starts with a keyword

def test_keyword_led_symbol_checked_by_name(tmp_path):
    (tmp_path / "Sources" / "Kit").mkdir(parents=True)
    (tmp_path / "Sources" / "Kit" / "Foo.swift").write_text("struct Foo {}\n", encoding="utf-8")
    for produces in ("`struct Foo`", "struct Foo"):
        msgs, checked = pt_review_pt_review_noise_batch.check_interfaces(swift_plan(tmp_path, produces), tmp_path, ["T1"])
        assert (msgs, checked) == ([], 1), produces
    for produces in ("`struct Missing`", "struct Missing"):
        msgs, checked = pt_review_pt_review_noise_batch.check_interfaces(swift_plan(tmp_path, produces), tmp_path, ["T1"])
        assert checked == 1 and len(msgs) == 1 and "`Missing`" in msgs[0].msg, produces

def test_swift_init_is_declared_by_init_signature(tmp_path):
    (tmp_path / "Sources" / "Kit").mkdir(parents=True)
    swift = tmp_path / "Sources" / "Kit" / "Foo.swift"
    for body in ("struct Foo {\n    init(x: Int) {}\n}\n", "struct Foo {\n    init?(x: Int) { return nil }\n}\n",
                 "struct Foo {\n    public init!(x: Int) {}\n}\n", "class Foo {\n    required init<T>(x: T) {}\n}\n"):
        swift.write_text(body, encoding="utf-8")
        msgs, checked = pt_review_pt_review_noise_batch.check_interfaces(swift_plan(tmp_path, "Foo.init(x: Int)"), tmp_path, ["T1"])
        assert (msgs, checked) == ([], 1), body
    for body in ("struct Foo {}\n", "struct Foo {\n    // init(x: Int) {}\n    func make() { self.init(x: 1) }\n}\n",
                 "struct Foo {\n    var initial = 0\n}\n"):  # no declaration: a comment, a call, a longer name
        swift.write_text(body, encoding="utf-8")
        msgs, checked = pt_review_pt_review_noise_batch.check_interfaces(swift_plan(tmp_path, "Foo.init(x: Int)"), tmp_path, ["T1"])
        assert checked == 1 and len(msgs) == 1 and "`init`" in msgs[0].msg, body

def test_planned_items_one_per_name(tmp_path):
    plan = swift_plan(tmp_path, "`Foo.bar()` and `Baz: View`")
    assert [(p.task, p.qual, p.args_src) for p in pt_review_pt_review_noise_batch.planned_items(plan)] == \
        [("T1", "Foo.bar", None), ("T1", "Baz", None)]

def test_signature_item_still_checked(tmp_path):
    (tmp_path / "Sources" / "Kit").mkdir(parents=True)
    (tmp_path / "Sources" / "Kit" / "Foo.swift").write_text("struct Foo {}\n", encoding="utf-8")
    plan = swift_plan(tmp_path, "Foo.missing(x: Int) -> Int")
    msgs, checked = pt_review_pt_review_noise_batch.check_interfaces(plan, tmp_path, ["T1"])
    assert checked == 1
    assert len(msgs) == 1 and "`missing`" in msgs[0].msg
    plan = swift_plan(tmp_path, "Foo.missing(_ x: Int) -> Int")  # not a Python signature: name-only branch
    msgs, _ = pt_review_pt_review_noise_batch.check_interfaces(plan, tmp_path, ["T1"])
    assert len(msgs) == 1 and "`missing`" in msgs[0].msg

def test_prose_produces_gives_no_mismatch(tmp_path):
    """#78: the prose of a Swift Produces line (commands, SDK names, words) is not checked; the signature is."""
    (tmp_path / "Sources" / "Kit").mkdir(parents=True)
    (tmp_path / "Sources" / "Kit" / "Foo.swift").write_text(
        "struct AppModel {\n    init(store: Int) {}\n}\n", encoding="utf-8")
    plan = swift_plan(tmp_path, "`AppModel(store:)`, built with `xcodebuild` and `swift test`, "
                                "writes under `NSHomeDirectory`, strings `translated`")
    assert pt_review_pt_review_noise_batch.check_interfaces(plan, tmp_path, ["T1"]) == ([], 1)

def test_sdk_call_is_a_use_not_a_declaration():
    """#102: a backticked call (empty `()` or bare labels, nothing typed) after prose uses a name; the task's own
    signature next to it is still read, and a call in the item's leading list still declares."""
    names = pt_review_pt_review_noise_batch.symbol_names
    assert names("Paths.base() -> URL, built on `NSHomeDirectory()`") == ["Paths.base"]
    assert names("Paths.base(for kind: Kind) -> URL, built on `NSHomeDirectory()`") == ["Paths.base"]
    assert names("reads `NSHomeDirectory()`") == []
    assert names("uses `FileManager.default.urls(for:in:)`") == []
    assert names("`Paths.base()` built on `NSHomeDirectory()`") == ["Paths.base"]
    assert names("`load()`, `save()` and `reset(to:)`, built on `FileManager.default.removeItem(at:)`") == \
        ["load", "save", "reset"]
    assert names("reads `Config.path: String` via `NSHomeDirectory()`") == ["Config.path"]  # typed: declares

def test_sdk_call_gives_no_mismatch_signature_still_checked(tmp_path):
    """#102: an SDK call in a Swift Produces line is no false mismatch, and a missing own signature is caught."""
    (tmp_path / "Sources" / "Kit").mkdir(parents=True)
    swift = tmp_path / "Sources" / "Kit" / "Foo.swift"
    swift.write_text("enum Paths {\n    static func base(for kind: Kind) -> URL { URL(fileURLWithPath: "
                     "NSHomeDirectory()) }\n}\n", encoding="utf-8")
    for produces in ("Paths.base(for kind: Kind) -> URL, built on `NSHomeDirectory()`",
                     "`Paths.base(for:)` reads `NSHomeDirectory()` and uses `FileManager.default.urls(for:in:)`"):
        assert pt_review_pt_review_noise_batch.check_interfaces(swift_plan(tmp_path, produces), tmp_path, ["T1"]) == ([], 1), produces
    swift.write_text("enum Paths {}\n", encoding="utf-8")
    msgs, checked = pt_review_pt_review_noise_batch.check_interfaces(
        swift_plan(tmp_path, "Paths.base(for kind: Kind) -> URL, built on `NSHomeDirectory()`"), tmp_path, ["T1"])
    assert checked == 1 and [m.msg for m in msgs] == ["T1 Produces: `base` not declared in Sources/Kit/Foo.swift"]

def test_case_list_produces_checked_per_case(tmp_path):
    """#78: every case of a one-line case list is declared; a missing one is still a mismatch."""
    (tmp_path / "Sources" / "Kit").mkdir(parents=True)
    (tmp_path / "Sources" / "Kit" / "Foo.swift").write_text(
        "enum Size {\n    case small, medium, large\n}\n", encoding="utf-8")
    for produces in ("`case medium`", "`case large`", "`enum Size`: `case small, medium, large`"):
        msgs, _ = pt_review_pt_review_noise_batch.check_interfaces(swift_plan(tmp_path, produces), tmp_path, ["T1"])
        assert msgs == [], produces
    msgs, checked = pt_review_pt_review_noise_batch.check_interfaces(swift_plan(tmp_path, "`case small, huge`"), tmp_path, ["T1"])
    assert checked == 2 and len(msgs) == 1 and "`huge`" in msgs[0].msg

# ---- superseded and incident_items
def entry_pt_review_noise_batch(resolution, kind="exception", file="a.py", line=3, context="boom", agent="T1"):
    return {"file": file, "line": line, "kind": kind, "resolution": resolution, "context": context, "agent": agent}

def test_fixed_after_open_is_resolved():
    pair = [entry_pt_review_noise_batch("open"), entry_pt_review_noise_batch("fixed")]
    assert pt_review_pt_review_noise_batch.superseded(pair) == {("a.py", 3)}
    items = pt_review_pt_review_noise_batch.incident_items(pair)
    assert not any("unresolved" in it.title for it in items)

def test_open_after_fixed_stays_open():
    pair = [entry_pt_review_noise_batch("fixed"), entry_pt_review_noise_batch("open")]
    assert pt_review_pt_review_noise_batch.superseded(pair) == set()
    items = pt_review_pt_review_noise_batch.incident_items(pair)
    assert len(items) == 1 and "unresolved" in items[0].title

def test_identical_open_entry_after_fix_stays_open():
    log = [entry_pt_review_noise_batch("open"), entry_pt_review_noise_batch("fixed"), entry_pt_review_noise_batch("open")]  # the last entry equals the first: dedupe must not hide it
    assert pt_review_pt_review_noise_batch.superseded(log) == set()
    items = pt_review_pt_review_noise_batch.incident_items(log)
    assert len(items) == 1 and "unresolved" in items[0].title

def test_regression_after_fix_is_logged_again(tmp_path, capsys):
    p = tmp_path / "noiseproj"
    shutil.copytree(FIXTURES / "review_noise", p)
    (p / "Sources/Kit/ThemeSymbol.swift").write_text("extension Mode {\n}\n")
    argv = ["contract", "--plan", str(p / "plan.md"), "--root", str(p), "--seam", "T1,T2"]
    log_path = p / ".superlite" / "incidents.jsonl"
    assert pt_review_pt_review_noise_batch.main(argv) == 1
    first = json.loads(log_path.read_text().splitlines()[0])
    with open(log_path, "a", encoding="utf-8") as fh:  # the reviewer fixes it: newest entry at the location is resolved
        fh.write(json.dumps(dict(first, resolution="fixed", agent="reviewer")) + "\n")
    assert pt_review_pt_review_noise_batch.main(argv) == 1  # the same mismatch is back: it must not be hidden by the superseded open entry
    capsys.readouterr()
    log = [json.loads(ln) for ln in log_path.read_text().splitlines()]
    assert [e["resolution"] for e in log] == ["open", "fixed", "open"]
    assert pt_review_pt_review_noise_batch.superseded(log) == set()
    assert "unresolved" in pt_review_pt_review_noise_batch.incident_items(log)[0].title
    assert pt_review_pt_review_noise_batch.main(argv) == 1  # still open: a second run adds nothing
    capsys.readouterr()
    assert len(log_path.read_text().splitlines()) == 3

def test_verified_entries_ignored_by_superseded():
    assert pt_review_pt_review_noise_batch.superseded([entry_pt_review_noise_batch("open"), entry_pt_review_noise_batch("fixed", kind="verified")]) == set()
    assert pt_review_pt_review_noise_batch.superseded([entry_pt_review_noise_batch("fixed"), entry_pt_review_noise_batch("", kind="verified")]) == {("a.py", 3)}
    assert pt_review_pt_review_noise_batch.superseded([entry_pt_review_noise_batch("fixed", kind="verified")]) == set()

def test_superseded_resolution_case_and_locations():
    log = [entry_pt_review_noise_batch("open"), entry_pt_review_noise_batch("FIXED"), entry_pt_review_noise_batch("open", line=9), entry_pt_review_noise_batch("Wontfix", file="b.py", line=1)]
    assert pt_review_pt_review_noise_batch.superseded(log) == {("a.py", 3), ("b.py", 1)}
    assert pt_review_pt_review_noise_batch.superseded([]) == set()

def test_single_entries_unchanged():
    assert "unresolved" in pt_review_pt_review_noise_batch.incident_items([entry_pt_review_noise_batch("open")])[0].title
    assert pt_review_pt_review_noise_batch.incident_items([entry_pt_review_noise_batch("fixed")]) == []
    low = dict(entry_pt_review_noise_batch("fixed"), confidence="low")
    assert "low confidence" in pt_review_pt_review_noise_batch.incident_items([low])[0].title

# ---- test-failure incidents: the test name comes from the node id, not from the file name
def failure(context, file="tests/test_a.py"):
    return {"kind": "test-failure", "file": file, "context": context}

def test_failure_test_prefers_node_id_name():
    ft = pt_review_pt_review_noise_batch._failure_test
    assert ft(failure("tests/test_a.py::test_x failed")) == ("tests/test_a.py", "test_x")
    assert ft(failure("tests/test_a.py::TestK::test_x failed")) == ("tests/test_a.py", "TestK::test_x")
    assert ft(failure("tests/test_a.py::test_x[1-2]: boom")) == ("tests/test_a.py", "test_x")
    assert ft(failure("test_x: AssertionError")) == ("tests/test_a.py", "test_x")
    assert ft(failure("tests/test_a.py failed")) == ("tests/test_a.py", "")  # only a path: file-level check
    assert ft(failure("see tests/test_a.py then test_y fails")) == ("tests/test_a.py", "test_y")
    assert ft(failure("next_tasks fails; shared state")) == ("tests/test_a.py", "")

def test_node_id_failure_stale_only_when_that_test_is_green():
    e = failure("tests/test_a.py::test_x failed")
    red = {"files": {"tests/test_a.py": [2, 1]}, "failures": ["tests/test_a.py::test_x: AssertionError"]}
    assert pt_review_pt_review_noise_batch.stale_test_failure(e, red) is False  # the named test still fails: not hidden
    green = {"files": {"tests/test_a.py": [3, 0]}, "failures": []}
    assert pt_review_pt_review_noise_batch.stale_test_failure(e, green) is True
    other = {"files": {"tests/test_a.py": [2, 1]}, "failures": ["tests/test_a.py::test_y: boom"]}
    assert pt_review_pt_review_noise_batch.stale_test_failure(e, other) is True
    longer = {"files": {"tests/test_a.py": [2, 1]}, "failures": ["tests/test_a.py::test_x2: boom"]}
    assert pt_review_pt_review_noise_batch.stale_test_failure(e, longer) is True  # test_x2 is another test
    in_class = {"files": {"tests/test_a.py": [2, 1]}, "failures": ["tests/test_a.py::TestK::test_x: boom"]}
    assert pt_review_pt_review_noise_batch.stale_test_failure(failure("tests/test_a.py::TestK::test_x failed"), in_class) is False
    assert pt_review_pt_review_noise_batch.stale_test_failure(failure("tests/test_a.py::TestK::test_x failed"), green) is True

# ---- project interpreter
class _Proc:
    def __init__(self, argv, **kw):
        _Proc.argv = list(argv)
        self.pid = 0

    def poll(self):
        return 0

    def kill(self):
        pass

    def wait(self, timeout=None):
        return 0

def test_read_real_uses_project_python(tmp_path, monkeypatch, project_python):
    seen = []

    def fake_run(argv, **kw):
        seen.append(list(argv))
        return SimpleNamespace(stdout="@@SIG@@" + json.dumps([{"ok": True}]), stderr="")

    monkeypatch.setattr(pt_review_pt_review_noise_batch.subprocess, "run", fake_run)
    want = project_python(tmp_path)
    pt_review_pt_review_noise_batch.read_real(tmp_path, [("kit.mod", ["f"])])
    assert len(seen) == 1
    assert seen[0][0] == want
    assert seen[0][0] != sys.executable

def test_server_probe_uses_project_python(tmp_path, monkeypatch, project_python):
    monkeypatch.setattr(pt_review_pt_review_noise_batch.subprocess, "Popen", _Proc)
    want = project_python(tmp_path)
    handle = pt_review_pt_review_noise_batch.ServerHandle(tmp_path, "app:make", None, timeout=0.2)
    try:
        assert _Proc.argv[0] == want
        assert _Proc.argv[0] != sys.executable
    finally:
        handle.close()


# ---- test_pt_review_owned_decl_383
# #383: the contract check searches every file the task owns, source files first, then owned test code.
_spec_pt_review_owned_decl_383 = importlib.util.spec_from_file_location("pt_review", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_review_pt_review_owned_decl_383 = importlib.util.module_from_spec(_spec_pt_review_owned_decl_383)

sys.modules["pt_review"] = pt_review_pt_review_owned_decl_383

_spec_pt_review_owned_decl_383.loader.exec_module(pt_review_pt_review_owned_decl_383)

SWIFT_OWNS = "Sources/Kit/A.swift, Tests/KitTests/Support/FakeA.swift"

def write_pt_review_owned_decl_383(root: Path, rel: str, text: str) -> None:
    f = root / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")

def make_plan_pt_review_owned_decl_383(root: Path, owns: str, produces: str):
    (root / "plan.md").write_text(
        "# p\n\n```mermaid\nflowchart LR\n%% taskgraph\nT1\n```\n\n"
        f"### T1 kit · Complexity 3\n**Owns:** {owns}\n**Produces:** {produces}\n\n## Review Focus\n- kit: state\n",
        encoding="utf-8")
    return pt_review_pt_review_owned_decl_383.parse_plan(root / "plan.md")

def swift_root(tmp_path: Path) -> Path:
    write_pt_review_owned_decl_383(tmp_path, "Sources/Kit/A.swift", "public struct A {}\n")
    write_pt_review_owned_decl_383(tmp_path, "Tests/KitTests/Support/FakeA.swift", "final class FakeA {}\n")
    return tmp_path

def py_root(tmp_path: Path) -> Path:
    write_pt_review_owned_decl_383(tmp_path, "src/pkg/core.py", "def run(x): return x\n")
    write_pt_review_owned_decl_383(tmp_path, "tests/helpers.py", "def make_fake(n: int) -> list: return [0] * n\n")
    return tmp_path

def test_find_declaration_tests_flag(tmp_path):
    write_pt_review_owned_decl_383(tmp_path, "Tests/T.swift", "struct Foo {}\n")
    assert pt_review_pt_review_owned_decl_383.find_declaration(tmp_path, ["Tests/T.swift"], "Foo") is None
    assert pt_review_pt_review_owned_decl_383.find_declaration(tmp_path, ["Tests/T.swift"], "Foo", tests=True) == ("Tests/T.swift", 1)

def test_test_owns_lists_owned_test_code(tmp_path):
    plan = make_plan_pt_review_owned_decl_383(tmp_path, "Sources/Kit/A.swift, Tests/KitTests/Support/FakeA.swift, docs/a.md", "A")
    assert pt_review_pt_review_owned_decl_383.test_owns(plan, "T1") == ["Tests/KitTests/Support/FakeA.swift"]

def test_swift_name_in_owned_test_helper_is_declared(tmp_path):
    root = swift_root(tmp_path)
    plan = make_plan_pt_review_owned_decl_383(root, SWIFT_OWNS, "struct A · class FakeA")
    assert pt_review_pt_review_owned_decl_383.check_interfaces(plan, root, None) == ([], 2)

def test_swift_name_missing_everywhere_names_every_owned_file(tmp_path):
    root = swift_root(tmp_path)
    plan = make_plan_pt_review_owned_decl_383(root, SWIFT_OWNS, "struct Missing")
    out, _n = pt_review_pt_review_owned_decl_383.check_interfaces(plan, root, None)
    assert len(out) == 1
    assert out[0].file == "Sources/Kit/A.swift"
    assert out[0].msg.endswith("`Missing` not declared in Sources/Kit/A.swift, Tests/KitTests/Support/FakeA.swift")

def test_python_name_in_owned_test_helper_located(tmp_path):
    root = py_root(tmp_path)
    plan = make_plan_pt_review_owned_decl_383(root, "src/pkg/core.py, tests/helpers.py", "pkg.core.run(x) · make_fake(n: int) -> list")
    items = {p.parts[-1]: p for p in pt_review_pt_review_owned_decl_383.planned_items(plan, None)}
    _mod, _chain, f = pt_review_pt_review_owned_decl_383.locate(root, plan, items["make_fake"])
    assert f == root / "tests/helpers.py"
    out, _n = pt_review_pt_review_owned_decl_383.check_interfaces(plan, root, None)
    assert not [m for m in out if "make_fake" in m.msg]

def test_python_source_still_wins(tmp_path):
    root = py_root(tmp_path)
    write_pt_review_owned_decl_383(root, "tests/helpers.py", "def run(x): return x\n")
    plan = make_plan_pt_review_owned_decl_383(root, "src/pkg/core.py, tests/helpers.py", "run(x)")
    p = pt_review_pt_review_owned_decl_383.planned_items(plan, None)[0]
    _mod, _chain, f = pt_review_pt_review_owned_decl_383.locate(root, plan, p)
    assert f == root / "src/pkg/core.py"


# ---- test_pt_review_packet_guards_594
# #594 follow-ups: the packet refuses while render edits are applied and shows the summary warning.
_spec_pt_review_packet_guards_594 = importlib.util.spec_from_file_location("pt_review", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_review_pt_review_packet_guards_594 = importlib.util.module_from_spec(_spec_pt_review_packet_guards_594)

sys.modules["pt_review"] = pt_review_pt_review_packet_guards_594

_spec_pt_review_packet_guards_594.loader.exec_module(pt_review_pt_review_packet_guards_594)

WARN = "Package.swift declares platforms iOS, macOS; no destination built iOS"

def setup_pt_review_packet_guards_594(tmp_path: Path, summary: dict | None = None, edits: dict | None = None) -> Path:
    sl = tmp_path / ".superlite"
    sl.mkdir()
    (tmp_path / "plan.md").write_text("# Plan\n\n### T1 a\n**Owns:** a.py\n", encoding="utf-8")
    if summary is not None:
        (sl / "test-summary.json").write_text(json.dumps(summary), encoding="utf-8")
    if edits is not None:
        (sl / "render-edits.json").write_text(json.dumps(edits), encoding="utf-8")
    return sl

def packet_pt_review_packet_guards_594(tmp_path: Path) -> int:
    return pt_review_pt_review_packet_guards_594.main(["packet", "--plan", str(tmp_path / "plan.md"), "--root", str(tmp_path)])

def section4_pt_review_packet_guards_594(text: str) -> str:
    return text.split("## 4. Test summary", 1)[1]

def test_packet_refuses_applied_render_edits(tmp_path, capsys):
    sl = setup_pt_review_packet_guards_594(tmp_path, edits={"files": {"Sources/App/Demo.swift": {"original": "x"}}})
    assert packet_pt_review_packet_guards_594(tmp_path) == 2
    assert ("BLOCKED: render edits still applied: Sources/App/Demo.swift; "
            "run sl render_edit restore first") in capsys.readouterr().out
    assert not (sl / "review-packet.md").exists()

def test_packet_after_restore_builds(tmp_path):
    sl = setup_pt_review_packet_guards_594(tmp_path, edits={"files": {}})
    assert packet_pt_review_packet_guards_594(tmp_path) == 0
    assert (sl / "review-packet.md").is_file()

def test_packet_shows_summary_warning(tmp_path):
    sl = setup_pt_review_packet_guards_594(tmp_path, summary={"passed": 3, "failed": 0, "skipped": 0, "mode": "full", "warning": WARN})
    assert packet_pt_review_packet_guards_594(tmp_path) == 0
    assert f"- WARNING: {WARN}" in section4_pt_review_packet_guards_594((sl / "review-packet.md").read_text(encoding="utf-8"))

def test_no_warning_key_no_line(tmp_path):
    sl = setup_pt_review_packet_guards_594(tmp_path, summary={"passed": 3, "failed": 0, "skipped": 0, "mode": "full"})
    assert packet_pt_review_packet_guards_594(tmp_path) == 0
    assert "WARNING" not in section4_pt_review_packet_guards_594((sl / "review-packet.md").read_text(encoding="utf-8"))
    for bad in ("", "  ", None, 0, False, []):
        rows, _n = pt_review_pt_review_packet_guards_594._summary_rows({"passed": 1, "failed": 0, "warning": bad}, None, None)
        assert not any("WARNING" in r for r in rows)

def test_warning_on_newest_summary(tmp_path):
    rows, _n = pt_review_pt_review_packet_guards_594._summary_rows({"passed": 1, "failed": 0, "mode": "fast", "warning": "w" * 400}, None, None)
    assert rows[-1] == "- WARNING: " + "w" * 400

HINT = "this worktree lacks 3 commits of main; run `git merge main` before trusting this red run"

def test_warning_with_hint_shown_whole(tmp_path):
    warn = "p" * 350 + "; " + HINT
    sl = setup_pt_review_packet_guards_594(tmp_path, summary={"passed": 3, "failed": 0, "skipped": 0, "mode": "full", "warning": warn})
    assert packet_pt_review_packet_guards_594(tmp_path) == 0
    assert f"- WARNING: {warn}" in section4_pt_review_packet_guards_594((sl / "review-packet.md").read_text(encoding="utf-8"))

def test_warning_list_one_line_each(tmp_path):
    rows, _n = pt_review_pt_review_packet_guards_594._summary_rows({"passed": 1, "failed": 0, "warning": ["a", "", "b"]}, None, None)
    assert [r for r in rows if "WARNING" in r] == ["- WARNING: a", "- WARNING: b"]

def test_warning_on_error_summary(tmp_path):
    sl = setup_pt_review_packet_guards_594(tmp_path, summary={"error": "killed by signal 15", "warning": "behind main"})
    assert packet_pt_review_packet_guards_594(tmp_path) == 0
    assert "- WARNING: behind main" in section4_pt_review_packet_guards_594((sl / "review-packet.md").read_text(encoding="utf-8"))

def test_warning_over_cap_truncated(tmp_path):
    rows, _n = pt_review_pt_review_packet_guards_594._summary_rows({"passed": 1, "failed": 0, "warning": "w" * 2500}, None, None)
    assert rows[-1] == "- WARNING: " + "w" * 2000 + " (truncated)"


# ---- test_pt_review_part3_env_1244
# #1244: pt_review part 3 runs a consumer's cmd= with test-cmd.json env and after its setup.
SCRIPTS_pt_review_part3_env_1244 = HERE.parent.parent / "skills" / "subagent-driven-development" / "scripts"

_spec_pt_review_part3_env_1244 = importlib.util.spec_from_file_location("pt_review", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_review_pt_review_part3_env_1244 = importlib.util.module_from_spec(_spec_pt_review_part3_env_1244)

sys.modules["pt_review"] = pt_review_pt_review_part3_env_1244

_spec_pt_review_part3_env_1244.loader.exec_module(pt_review_pt_review_part3_env_1244)

if str(SCRIPTS_pt_review_part3_env_1244) not in sys.path:
    pass

ENV_TEST = textwrap.dedent('''\
    import os


    def test_sees_config_env():
        assert os.environ.get("B379_FLAG") == "on"
        assert os.environ.get("SUPERLITE_REAL") == "1"
''')

def edit_pt_review_part3_env_1244(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, f"{old!r} not in {path}"
    path.write_text(text.replace(old, new), encoding="utf-8")

def sub_consumer_pt_review_part3_env_1244(proj: Path, cmd: str | None, test: str = SUB_TEST) -> None:
    (proj / "sub" / "subpkg").mkdir(parents=True)
    (proj / "sub" / "subpkg" / "__init__.py").write_text("VALUE = 42\n", encoding="utf-8")
    (proj / "sub" / "tests").mkdir()
    (proj / "sub" / "tests" / "test_sub.py").write_text(test, encoding="utf-8")
    tests = f"\n**Tests:** fast cmd={cmd}" if cmd else ""
    edit_pt_review_part3_env_1244(proj / "plan.md", "**Owns:** src/minisheet/static/index.html, tests/test_ui.py",
         "**Owns:** src/minisheet/static/index.html, sub/tests/test_sub.py" + tests)

@pytest.fixture()
def proj_pt_review_part3_env_1244(tmp_path: Path) -> Path:
    dest = tmp_path / "proj"
    shutil.copytree(FIXTURE, dest)
    return dest

def contract_pt_review_part3_env_1244(proj: Path, *extra: str) -> int:
    return pt_review_pt_review_part3_env_1244.main(["contract", "--plan", str(proj / "plan.md"), "--root", str(proj), *extra])

def config(proj: Path, **cfg) -> None:
    (proj / ".superlite").mkdir(exist_ok=True)
    (proj / ".superlite" / "test-cmd.json").write_text(
        json.dumps({"language": "sh", "test": "true", **cfg}), encoding="utf-8")

def test_cmd_gets_config_env(proj_pt_review_part3_env_1244: Path, capsys):
    config(proj_pt_review_part3_env_1244, env={"B379_FLAG": "on"})
    sub_consumer_pt_review_part3_env_1244(proj_pt_review_part3_env_1244, sub_cmd(), ENV_TEST)
    assert contract_pt_review_part3_env_1244(proj_pt_review_part3_env_1244, "--seam", "T2,T3") == 0
    assert "MISMATCH part3" not in capsys.readouterr().out

def test_superlite_real_wins_over_config_env(proj_pt_review_part3_env_1244: Path, capsys):
    config(proj_pt_review_part3_env_1244, env={"B379_FLAG": "on", "SUPERLITE_REAL": "0"})
    sub_consumer_pt_review_part3_env_1244(proj_pt_review_part3_env_1244, sub_cmd(), ENV_TEST)
    assert contract_pt_review_part3_env_1244(proj_pt_review_part3_env_1244, "--seam", "T2,T3") == 0
    assert "MISMATCH part3" not in capsys.readouterr().out

def test_config_env_junit_placeholder_is_a_temp_path(proj_pt_review_part3_env_1244: Path, capsys):
    config(proj_pt_review_part3_env_1244, env={"B379_FLAG": "on", "B379_REPORT": "{junit}"})
    test = ENV_TEST + textwrap.dedent(f'''\


        def test_report_is_temp():
            report = os.environ["B379_REPORT"]
            assert report.endswith("junit.xml")
            assert not report.startswith({str(proj_pt_review_part3_env_1244)!r})
    ''')
    sub_consumer_pt_review_part3_env_1244(proj_pt_review_part3_env_1244, sub_cmd(), test)
    assert contract_pt_review_part3_env_1244(proj_pt_review_part3_env_1244, "--seam", "T2,T3") == 0
    assert "MISMATCH part3" not in capsys.readouterr().out

def test_fleet_env_is_not_passed(proj_pt_review_part3_env_1244: Path, monkeypatch, capsys):
    monkeypatch.setenv("SUPERLITE_FLEET_B379", "1")
    test = SUB_TEST + textwrap.dedent('''\


        def test_no_fleet():
            assert "SUPERLITE_FLEET_B379" not in os.environ
    ''')
    config(proj_pt_review_part3_env_1244)
    sub_consumer_pt_review_part3_env_1244(proj_pt_review_part3_env_1244, sub_cmd(), test)
    assert contract_pt_review_part3_env_1244(proj_pt_review_part3_env_1244, "--seam", "T2,T3") == 0
    assert "MISMATCH part3" not in capsys.readouterr().out

def test_setup_runs_once_before_cmd(proj_pt_review_part3_env_1244: Path, capsys):
    config(proj_pt_review_part3_env_1244, setup="echo ran >> setup.log")
    sub_consumer_pt_review_part3_env_1244(proj_pt_review_part3_env_1244, "test -f setup.log && " + sub_cmd())
    assert contract_pt_review_part3_env_1244(proj_pt_review_part3_env_1244, "--seam", "T2,T3") == 0
    assert contract_pt_review_part3_env_1244(proj_pt_review_part3_env_1244, "--seam", "T2,T3") == 0
    assert "MISMATCH part3" not in capsys.readouterr().out
    assert (proj_pt_review_part3_env_1244 / "setup.log").read_text() == "ran\n"
    assert (proj_pt_review_part3_env_1244 / ".superlite-setup.done").is_file()

def test_setup_failure_is_a_skip_note(proj_pt_review_part3_env_1244: Path, capsys):
    config(proj_pt_review_part3_env_1244, setup="echo broke; exit 3")
    sub_consumer_pt_review_part3_env_1244(proj_pt_review_part3_env_1244, sub_cmd())
    log = proj_pt_review_part3_env_1244 / "seam.jsonl"
    assert contract_pt_review_part3_env_1244(proj_pt_review_part3_env_1244, "--seam", "T2,T3", "--log", str(log)) == 0
    out = capsys.readouterr().out
    assert "note: part3 skipped: T3 test-cmd.json setup failed (exit 3): broke" in out
    assert "MISMATCH part3" not in out
    assert not (proj_pt_review_part3_env_1244 / ".superlite-setup.done").exists()

def test_setup_hang_is_a_skip_note(proj_pt_review_part3_env_1244: Path, capsys):
    config(proj_pt_review_part3_env_1244, setup="sleep 30")
    sub_consumer_pt_review_part3_env_1244(proj_pt_review_part3_env_1244, sub_cmd())
    assert contract_pt_review_part3_env_1244(proj_pt_review_part3_env_1244, "--seam", "T2,T3", "--timeout", "1") == 0
    assert "note: part3 skipped: T3 test-cmd.json setup hung (> 1s)" in capsys.readouterr().out

@pytest.mark.skipif(os.name == "nt", reason="POSIX shell job control")
def test_setup_that_leaves_a_background_process_is_not_hung(proj_pt_review_part3_env_1244: Path, capsys):
    config(proj_pt_review_part3_env_1244, setup="sleep 60 & echo $! > bg.pid")  # the child keeps setup's stdout open, as a started server does
    sub_consumer_pt_review_part3_env_1244(proj_pt_review_part3_env_1244, sub_cmd())
    try:
        assert contract_pt_review_part3_env_1244(proj_pt_review_part3_env_1244, "--seam", "T2,T3", "--timeout", "20") == 0
        assert "part3 skipped" not in capsys.readouterr().out
        assert (proj_pt_review_part3_env_1244 / ".superlite-setup.done").is_file()
        os.kill(int((proj_pt_review_part3_env_1244 / "bg.pid").read_text()), 0)  # still running for the cmd=, as after run_tests' setup
    finally:
        try:
            os.kill(int((proj_pt_review_part3_env_1244 / "bg.pid").read_text()), signal.SIGTERM)
        except (OSError, ValueError):
            pass

@pytest.mark.skipif(os.name == "nt", reason="POSIX shell job control")
def test_cmd_that_leaves_a_background_process_is_not_hung(proj_pt_review_part3_env_1244: Path, capsys):
    sub_consumer_pt_review_part3_env_1244(proj_pt_review_part3_env_1244, f"(sleep 30 & echo $! > {shlex.quote(str(proj_pt_review_part3_env_1244))}/cmdbg.pid) && {sub_cmd()}")  # stdout stays open
    try:
        assert contract_pt_review_part3_env_1244(proj_pt_review_part3_env_1244, "--seam", "T2,T3", "--timeout", "10") == 0
        assert "tests hung" not in capsys.readouterr().out
    finally:
        try:
            os.kill(int((proj_pt_review_part3_env_1244 / "cmdbg.pid").read_text()), signal.SIGTERM)
        except (OSError, ValueError):
            pass

def test_marker_skips_setup(proj_pt_review_part3_env_1244: Path, capsys):
    config(proj_pt_review_part3_env_1244, setup="exit 9")
    (proj_pt_review_part3_env_1244 / ".superlite-setup.done").write_text("ok\n")
    sub_consumer_pt_review_part3_env_1244(proj_pt_review_part3_env_1244, sub_cmd())
    assert contract_pt_review_part3_env_1244(proj_pt_review_part3_env_1244, "--seam", "T2,T3") == 0
    assert "setup failed" not in capsys.readouterr().out

def test_bare_pytest_fallback_ignores_config(proj_pt_review_part3_env_1244: Path, capsys):
    config(proj_pt_review_part3_env_1244, env={"B379_FLAG": "on"}, setup="exit 9")
    (proj_pt_review_part3_env_1244 / "tests").mkdir()
    (proj_pt_review_part3_env_1244 / "tests" / "test_ui.py").write_text(
        ENV_TEST.replace('assert os.environ.get("B379_FLAG") == "on"', 'assert "B379_FLAG" not in os.environ'),
        encoding="utf-8")
    assert contract_pt_review_part3_env_1244(proj_pt_review_part3_env_1244, "--seam", "T1,T2") == 0
    assert "setup failed" not in capsys.readouterr().out

def test_project_spec_and_setup_marker(tmp_path: Path, monkeypatch):
    root = tmp_path / "p"
    (root / ".superlite").mkdir(parents=True)
    (root / ".superlite" / "test-cmd.json").write_text(
        json.dumps({"language": "sh", "test": "true", "env": {"B379_FLAG": "on"}, "setup": "touch ready"}),
        encoding="utf-8")
    spec = run_tests.project_spec(root)
    assert spec["env"] == {"B379_FLAG": "on"} and spec["setup"] == "touch ready"
    empty = tmp_path / "empty"
    empty.mkdir()
    assert "B379_FLAG" not in (run_tests.project_spec(empty).get("env") or {})

    def raiser(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(run_tests.testcmd, "resolve", raiser)
    assert run_tests.project_spec(root) == {}
    assert run_tests.setup_marker("/x/tree") == Path("/x/tree/.superlite-setup.done")
    assert run_tests.setup_marker(None) == run_tests.state.default_dir() / "setup.done"


# ---- test_pt_review_pix_v2
# pt_review pix v2: import roots, docs-only seam, bytes-safe adapter, seam usage text.
_spec_pt_review_pix_v2 = importlib.util.spec_from_file_location("pt_review", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_review_pt_review_pix_v2 = importlib.util.module_from_spec(_spec_pt_review_pix_v2)

sys.modules["pt_review"] = pt_review_pt_review_pix_v2

_spec_pt_review_pix_v2.loader.exec_module(pt_review_pt_review_pix_v2)

PKG = "config/skills/reviewing-periods/scripts"

def hyphen_proj(tmp_path: Path, key: bool = True) -> Path:
    p = tmp_path / "hy"
    pk = p / PKG / "review"
    pk.mkdir(parents=True)
    (pk / "__init__.py").write_text("")
    (pk / "shell.py").write_text("def run_json(argv: list[str]) -> dict:\n    return {}\n")
    (p / ".superlite").mkdir()
    if key:
        (p / ".superlite" / "test-cmd.json").write_text(json.dumps({"test": "pytest", "pythonpath": [PKG]}))
    (p / "plan.md").write_text(
        "# p\n\n```mermaid\nflowchart LR\n%% taskgraph\nT1 --> T2\n```\n\n"
        f"### T1 shell · Complexity 2\n**Owns:** {PKG}/review/shell.py\n"
        "**Produces:** review.shell.run_json(argv: list[str]) -> dict\n\n"
        "### T2 use · Complexity 2\n**Owns:** x.md\n"
        "**Consumes:** review.shell.run_json(argv: list[str]) -> dict (T1)\n\n## Review Focus\n- x\n")
    return p

def contract_pt_review_pix_v2(p: Path, *extra: str) -> int:
    return pt_review_pt_review_pix_v2.main(["contract", "--plan", str(p / "plan.md"), "--root", str(p), *extra])

def test_contract_hyphen_package(tmp_path, capsys):
    p = hyphen_proj(tmp_path)
    assert contract_pt_review_pix_v2(p) == 0
    out = capsys.readouterr().out
    assert "PASS" in out and "not found" not in out

def test_contract_hyphen_package_derived(tmp_path, capsys):
    p = hyphen_proj(tmp_path, key=False)
    assert contract_pt_review_pix_v2(p) == 0
    assert "PASS" in capsys.readouterr().out

def test_docs_producer_seam_quiet(tmp_path, capsys):
    p = tmp_path / "docs"
    (p / "config/skills/x/references").mkdir(parents=True)
    (p / "plan.md").write_text(
        "# p\n\n```mermaid\nflowchart LR\n%% taskgraph\nT9 --> T10a\n```\n\n"
        "### T9 skill · Complexity 1\n**Owns:** config/skills/x/SKILL.md\n"
        '**Produces:** SKILL.md sections "Voice"\n\n'
        "### T10a refs · Complexity 1\n**Owns:** config/skills/x/references/a.md\n"
        '**Consumes:** SKILL.md sections "Voice" (T9)\n\n## Review Focus\n- x\n')
    (p / "config/skills/x/SKILL.md").write_text("# X\n\n## Voice\n")
    contract_pt_review_pix_v2(p, "--seam", "T9,T10a")
    assert "not declared" not in capsys.readouterr().out

def make_adapter(tmp_path: Path, run: str, roots: list[str] | None = None):
    plan = pt_review_pt_review_pix_v2.parse_plan(_plan(tmp_path, run))
    pt_review_pt_review_pix_v2.IMPORT_ROOTS[:] = roots or []
    try:
        src = pt_review_pt_review_pix_v2.build_adapter(plan, tmp_path / "adapter.py", tmp_path)
    finally:
        pt_review_pt_review_pix_v2.IMPORT_ROOTS[:] = []
    (tmp_path / "adapter.py").write_text(src)
    spec = importlib.util.spec_from_file_location("adapter_x", tmp_path / "adapter.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod, src

def _plan(tmp_path: Path, run: str) -> Path:
    f = tmp_path / "ap.md"
    f.write_text(f"# p\n\n### T1 a · Complexity 1\n**Owns:** a.py\n\n**Probe entry:** run={run}\n\n## Review Focus\n- x\n")
    return f

def test_adapter_run_bytes_stdin(tmp_path):
    mod, _ = make_adapter(tmp_path, "python -c \"import sys; sys.stdin.buffer.read(); print('ok')\"")
    assert mod.run((), b"\xff\xfe") == (0, "ok\n", "")

def test_adapter_run_str_stdin_unchanged(tmp_path):
    mod, _ = make_adapter(tmp_path, "python -c \"import sys; print(sys.stdin.read().upper())\"")
    assert mod.run((), "abc") == (0, "ABC\n", "")

def test_adapter_has_import_roots(tmp_path):
    mod, src = make_adapter(tmp_path, "python -c \"import os; print(os.environ['PYTHONPATH'])\"", [PKG])
    assert str(mod.ROOT / PKG) in sys.path
    rc, out, _ = mod.run()
    assert str(mod.ROOT / PKG) in out
    sys.path.remove(str(mod.ROOT / PKG))

def test_seam_error_names_comma_form(tmp_path, capsys):
    p = hyphen_proj(tmp_path)
    assert contract_pt_review_pix_v2(p, "--seam", "T1") == 2
    assert "Ta,Tb" in capsys.readouterr().err

def test_module_name_deepest_import_root(tmp_path):
    p = hyphen_proj(tmp_path)
    pt_review_pt_review_pix_v2.IMPORT_ROOTS[:] = [PKG]
    try:
        assert pt_review_pt_review_pix_v2.module_name(p, p / PKG / "review" / "shell.py") == "review.shell"
        assert pt_review_pt_review_pix_v2.module_name(p, p / PKG / "review" / "__init__.py") == "review"
    finally:
        pt_review_pt_review_pix_v2.IMPORT_ROOTS[:] = []
    assert pt_review_pt_review_pix_v2.module_name(p, p / PKG / "review" / "shell.py").endswith("review.shell")
    assert pt_review_pt_review_pix_v2.module_name(p, p / PKG / "review" / "shell.py").startswith("config.")


# ---- test_pt_review_prose_names_1184
# pt_review contract part 1: prose, values and expressions declare no name (#1184).
ROOT_pt_review_prose_names_1184 = Path(__file__).resolve().parents[2]

_spec_pt_review_prose_names_1184 = importlib.util.spec_from_file_location("pt_review", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_review_pt_review_prose_names_1184 = importlib.util.module_from_spec(_spec_pt_review_prose_names_1184)

sys.modules["pt_review"] = pt_review_pt_review_prose_names_1184

_spec_pt_review_prose_names_1184.loader.exec_module(pt_review_pt_review_prose_names_1184)

SW = (".swift",)

NV1 = ("`SectionTable.compactTabs(areas:pinned: [String]) -> [AppSection]`: Now when registered, "
       "`PinnedTabs.resolve(stored: pinned, choosable: choosablePins(areas:), defaults: defaultPins)`, `.more`")

def names(item: str, exts: tuple[str, ...] = SW) -> list[str]:
    return pt_review_pt_review_prose_names_1184.symbol_names(item, exts)

def test_behaviour_item_declares_nothing():
    assert names("behaviour: `BarChart(_ model: BarChartModel)` keeps its API") == []
    assert names("Behavior: the cards") == []
    assert names("behaviour: these tests and `StubCard` use only `CardSpec`") == []

def test_label_lead_is_prose():
    assert names("behaviour: these tests and use only") == []
    assert names("words: `static func frameTitle(_ kind: PeriodKind) -> String` (Today)") == ["frameTitle"]
    assert names("total: Int") == ["total"]
    assert names("total: [String: Int] = [:]") == ["total"]
    assert names("status: C2 §5 row 20") == []
    assert names("count: 3") == []

@pytest.mark.parametrize("item", [
    '`ScopedBoard(title: "📊 Review", book:)`',
    '`Image(systemName: "chevron.right")`',
    "`open(.scope(home, p))`",
    "`Shell.screen(for: .destination(.scope(home, _)))` -> `.section`",
    "`BoardModel(title:, window: <.current(frame) when current>)`",
    "`PinnedTabs.choosing(section, at: slot, in: slots)`",
    "`NoticeScreen(text: Shell.unavailable)`",
    "`restore(stored, timeZone:)`",
    "`apply(router.scopeRequest, now:)`",
    "`.bars` draws `BarChart(model)`",
    "`PinnedTabs.resolve(stored: pinned, defaults: defaultPins)`",
])
def test_value_arguments_are_uses(item):
    assert names(item) == []

@pytest.mark.parametrize("item, want", [
    ("`cards(_:from:on:in home: CardHome, derivedEnabled:)`", ["cards"]),
    ("`Destination.scope(CardHome, Period)`", ["Destination.scope"]),
    ("`init<W: CardSpec>(_ card: W)`", ["init"]),
    ("`init(id: CardID, bind: @escaping @Sendable (Scope) -> AnyCard)`", ["init"]),
    ('`func f(_ x: Int = 0, label y: String = "a")`', ["f"]),
    ("`init(emoji:title:home:)`", ["init"]),
    ("`func at(_ frame: PeriodKind) -> AnyCard`, `var isChart: Bool`", ["at", "isChart"]),
])
def test_typed_signatures_still_declare(item, want):
    assert names(item) == want

@pytest.mark.parametrize("item, want", [
    ("`PeriodCards.hideable` scopes with `in: nil`", []),
    ("`drawsChart: Bool? = nil`", ["drawsChart"]),
    ("`AppSettings.pinnedTabs: [String]`", ["AppSettings.pinnedTabs"]),
    ("`weekly: [Card]` fixture == 3 cards", ["weekly"]),
])
def test_value_spans_after_colon(item, want):
    assert names(item) == want

@pytest.mark.parametrize("item, want", [
    ("`period.start <= now < period.end`", []),
    ("`LakeError.query(what).loadFailure`", []),
    ("`chrome.at(frame)`", []),
    ("`Foo<T>` (struct)", ["Foo"]),
])
def test_expressions_declare_nothing(item, want):
    assert names(item) == want

def test_language_gates():
    assert names("`createRequest(kind: string, answers: object) -> object`", (".js",)) == ["createRequest"]
    assert names("`f(model)`", (".js",)) == ["f"]
    assert names("`f(model)`", (".ts",)) == []
    assert names("`f(count: number)`", (".ts",)) == ["f"]
    assert names('`f("x")`', ()) == []
    assert names("`f(stored: pinned)`", ()) == ["f"]

def test_baseline_plan_items():
    assert names(NV1) == ["SectionTable.compactTabs"]

def test_end_to_end_swift_task(tmp_path):
    (tmp_path / "Board.swift").write_text("struct SectionTable {\n    func compactTabs(areas: [Area]) {}\n}\n", encoding="utf-8")
    (tmp_path / "plan.md").write_text(
        "# p\n\n### T1 board · Complexity 3\n**Owns:** Board.swift\n"
        f"**Produces:** {NV1}\n  behaviour: these tests and `StubCard` use only `CardSpec`\n\n"
        "## Review Focus\n- board: state\n", encoding="utf-8")
    plan = pt_review_pt_review_prose_names_1184.parse_plan(tmp_path / "plan.md")
    assert [m.msg for m in pt_review_pt_review_prose_names_1184.check_interfaces(plan, tmp_path, None)[0]] == []

def test_docs_tools_names_rules():
    row = next(l for l in (ROOT_pt_review_prose_names_1184 / "docs" / "tools.md").read_text(encoding="utf-8").splitlines() if l.startswith("| `pt_review` |"))
    assert "then its Also-touches files" in row
    assert "a `behaviour:` item" in row

@pytest.mark.parametrize("item, exts, want", [
    ("`Board.make(...)` -> [Card]", SW, ["Board.make"]),
    ("`init(... kinds: ...)`", SW, ["init"]),
    ("`start(...args)`", (".ts",), ["start"]),
])
def test_elided_or_rest_arguments_are_no_values(item, exts, want):
    assert names(item, exts) == want

@pytest.mark.parametrize("item, exts, want", [
    ("`init<each T: CardSpec>(_ cards: repeat each T)`", SW, ["init"]),
    ("`run(_ body: nonisolated(nonsending) () async -> Void)`", SW, ["run"]),
    ("`launch(block: suspend () -> Unit)`", (".kt",), ["launch"]),
])
def test_type_position_keywords_are_no_values(item, exts, want):
    assert names(item, exts) == want

def test_commas_inside_generics_split_no_argument():
    assert names("`use(handler: Handler<Req, any, Res>)`", (".ts",)) == ["use"]
    assert names("`pick(a < b, other)`", (".ts",)) == []

def test_unquoted_label_type_is_judged_before_its_prose():
    assert names("total: Int - running sum, see: below") == ["total"]
    assert names("stored: pinned") == []


# ---- test_pt_review_self_param_1370
# #1370: pt_review contract drops a leading self/cls on both sides of a method's signature.
_spec_pt_review_self_param_1370 = importlib.util.spec_from_file_location("pt_review_1370", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_review_pt_review_self_param_1370 = importlib.util.module_from_spec(_spec_pt_review_self_param_1370)

sys.modules["pt_review_1370"] = pt_review_pt_review_self_param_1370

_spec_pt_review_self_param_1370.loader.exec_module(pt_review_pt_review_self_param_1370)

CODE = '''class Codec:
    def decode(self, a: bytes) -> list[int]:
        return list(a)

    @classmethod
    def build(cls, n: int) -> int:
        return n


def free(a: int) -> int:
    return a
'''

def check_pt_review_self_param_1370(root: Path, produces: str) -> list[str]:
    (root / "src" / "pkg").mkdir(parents=True)
    (root / "src" / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (root / "src" / "pkg" / "codec.py").write_text(CODE, encoding="utf-8")
    (root / "plan.md").write_text(
        "# p\n\n```mermaid\nflowchart LR\n%% taskgraph\nT1\n```\n\n"
        f"### T1 codec · Complexity 3\n**Owns:** src/pkg/codec.py\n**Produces:** {produces}\n\n"
        "## Review Focus\n- codec: state\n", encoding="utf-8")
    out, _ = pt_review_pt_review_self_param_1370.check_interfaces(pt_review_pt_review_self_param_1370.parse_plan(root / "plan.md"), root, None)
    return [m.msg for m in out]

def test_method_with_self_matches(tmp_path):
    assert check_pt_review_self_param_1370(tmp_path, "pkg.codec.Codec.decode(self, a: bytes) -> list[int]") == []

def test_method_without_self_still_matches(tmp_path):
    assert check_pt_review_self_param_1370(tmp_path, "pkg.codec.Codec.decode(a: bytes) -> list[int]") == []

def test_classmethod_with_cls_matches(tmp_path):
    assert check_pt_review_self_param_1370(tmp_path, "pkg.codec.Codec.build(cls, n: int) -> int") == []

def test_function_unchanged(tmp_path):
    assert check_pt_review_self_param_1370(tmp_path, "pkg.codec.free(a: int) -> int") == []

def test_wrong_param_after_self_still_reported(tmp_path):
    msgs = check_pt_review_self_param_1370(tmp_path, "pkg.codec.Codec.decode(self, b: bytes) -> list[int]")
    assert any("missing parameter 'b'" in m for m in msgs) and any("extra parameter 'a'" in m for m in msgs)
    assert not any("'self'" in m for m in msgs)

def test_annotation_after_self_compared(tmp_path):
    msgs = check_pt_review_self_param_1370(tmp_path, "pkg.codec.Codec.decode(self, a: str) -> list[int]")
    assert len(msgs) == 1 and "parameter 'a' annotated bytes, planned str" in msgs[0]

def test_drop_self_helper():
    assert pt_review_pt_review_self_param_1370._drop_self([{"name": "self"}, {"name": "a"}]) == [{"name": "a"}]
    assert pt_review_pt_review_self_param_1370._drop_self([{"name": "cls"}]) == []
    assert pt_review_pt_review_self_param_1370._drop_self([{"name": "a"}, {"name": "self"}]) == [{"name": "a"}, {"name": "self"}]
    assert pt_review_pt_review_self_param_1370._drop_self([]) == []


# ---- test_pt_review_serve_args_838
# #838: pt_review reads serve= arguments with ast, never eval: literals, the serve module's names and calls of the project's own code.
_spec_pt_review_serve_args_838 = importlib.util.spec_from_file_location("pt_review", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_review_pt_review_serve_args_838 = importlib.util.module_from_spec(_spec_pt_review_serve_args_838)

sys.modules["pt_review"] = pt_review_pt_review_serve_args_838

_spec_pt_review_serve_args_838.loader.exec_module(pt_review_pt_review_serve_args_838)

APP = '''\
import os
from types import SimpleNamespace

import models838 as models

LIMIT = 3
_PRIVATE = "p"
cfg = SimpleNamespace(name="cfg")
TRACE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "called")


class Workbook:
    def __init__(self, rows=0):
        self.rows = rows


class Trace:
    def __init__(self):
        open(TRACE, "w").close()


def make(*args, port=0, **kw):
    return {"args": args, "port": port, "kw": kw}
'''

MODELS = '''\
class Store:
    def __init__(self, path=":memory:"):
        self.path = path


def default_path():
    return "d.db"
'''

SERVER_APP = '''\
from http.server import BaseHTTPRequestHandler, HTTPServer


class Store:
    def __init__(self, path):
        self.path = path


def make(store=None, port=0):
    return HTTPServer(("127.0.0.1", port), BaseHTTPRequestHandler)
'''

@pytest.fixture()
def make_server(tmp_path, monkeypatch):
    (tmp_path / "app838.py").write_text(APP, encoding="utf-8")
    (tmp_path / "models838.py").write_text(MODELS, encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    ns: dict = {}
    exec(pt_review_pt_review_serve_args_838._SERVE_SNIPPET, ns)  # our own snippet text, the code under test
    yield ns["_make_server"]
    for name in ("app838", "models838"):
        sys.modules.pop(name, None)

def test_snippet_has_no_dynamic_execution():
    for word in ("eval(", "exec(", "compile("):
        assert word not in pt_review_pt_review_serve_args_838._SERVE_SNIPPET

def test_no_arguments_calls_the_factory_with_port_0(make_server):
    for args in (None, ""):
        got, fn = make_server("app838.make", args)
        assert got == {"args": (), "port": 0, "kw": {}} and fn.__name__ == "make"

def test_literals_names_and_project_calls_are_read(make_server):
    got, _fn = make_server("app838.make",
                           "Workbook(rows=2), models.Store(models.default_path()), LIMIT, cfg.name, -1, 2.5, 'x', "
                           "None, True, [1, (2, 3)], {'a': {4}}, set(), port=7, extra=_PRIVATE")
    wb, store, *rest = got["args"]
    assert type(wb).__name__ == "Workbook" and wb.rows == 2
    assert type(store).__name__ == "Store" and store.path == "d.db"
    assert rest == [3, "cfg", -1, 2.5, "x", None, True, [1, (2, 3)], {"a": {4}}, set()]
    assert got["port"] == 7 and got["kw"] == {"extra": "p"}

def test_starred_arguments_are_read(make_server):
    got, _fn = make_server("app838.make", "*[1, 2], *(LIMIT,), **{'k': cfg.name}")
    assert got["args"] == (1, 2, 3) and got["kw"] == {"k": "cfg"} and got["port"] == 0

REFUSED_pt_review_serve_args_838 = [
    "__import__('os').system('touch {mark}')",  # #838: a builtin reached by name
    "os.system('touch {mark}')",  # the module imports os: a stdlib callee
    "Workbook.__init__.__globals__['os'].system('touch {mark}')",  # dunder attribute
    "__builtins__",  # dunder name
    "Trace(), os.system('touch {mark}')",  # refused before Trace() runs
    "1), __import__('os').system('touch {mark}'",  # closes the argument list early
    "(lambda: os.system('touch {mark}'))()",  # lambda callee
    "[os.system('touch {mark}') for _ in (1,)]",  # comprehension
    "open('{mark}', 'w')",  # a builtin is no module name
    "SimpleNamespace(a=1)",  # a stdlib class is not the project's own code
    "LIMIT + 1",  # arithmetic on a name
    "cfg['name']",  # subscript
    "Workbook()(1)",  # callee is a call result
    "f'{{LIMIT}}'",  # f-string
    "nosuch",  # unknown name
    "Workbook(",  # does not parse
]

@pytest.mark.parametrize("args", REFUSED_pt_review_serve_args_838)
def test_refused_arguments_run_nothing_and_read_as_unparsable(make_server, tmp_path, args):
    mark = tmp_path / "mark"
    with pytest.raises(SyntaxError, match="serve arguments unparsable"):
        make_server("app838.make", args.format(mark=mark))
    assert not mark.exists() and not (tmp_path / "called").exists()

def test_server_handle_reports_a_refused_argument_and_runs_nothing(tmp_path):
    (tmp_path / "srv838.py").write_text(SERVER_APP, encoding="utf-8")
    mark = tmp_path / "mark"
    handle = pt_review_pt_review_serve_args_838.ServerHandle(tmp_path, "srv838.make", f"__import__('os').system('touch {mark}')", timeout=20)
    try:
        assert handle.info is None
        assert handle.error.startswith("SyntaxError: serve arguments unparsable"), handle.error
    finally:
        handle.close()
    assert not mark.exists()

def test_server_handle_starts_with_a_project_call_argument(tmp_path):
    (tmp_path / "srv838.py").write_text(SERVER_APP, encoding="utf-8")
    handle = pt_review_pt_review_serve_args_838.ServerHandle(tmp_path, "srv838.make", "Store('x.db')", timeout=20)
    try:
        assert handle.error is None and handle.info and handle.info["port"] > 0
    finally:
        handle.close()

def test_generated_adapter_refuses_the_same_argument(tmp_path):
    (tmp_path / "srv838.py").write_text(SERVER_APP, encoding="utf-8")
    mark = tmp_path / "mark"
    plan = tmp_path / "plan.md"
    plan.write_text(f"**Probe entry:** serve=srv838.make(__import__('os').system('touch {mark}'))\n", encoding="utf-8")
    out = tmp_path / "adapter.py"
    assert pt_review_pt_review_serve_args_838.main(["adapter", "--plan", str(plan), "--root", str(tmp_path), "--out", str(out)]) == 0
    spec = importlib.util.spec_from_file_location("probe_adapter_838", out)
    adapter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    try:
        with pytest.raises(SyntaxError, match="serve arguments unparsable"):
            adapter.start_server()
    finally:
        adapter.close()
        sys.modules.pop("srv838", None)
    assert not mark.exists()


# ---- test_pt_review_server_start_1817
# #1817: pt_review's producer server start waits on the monotonic clock and names why it did not start.
_spec_pt_review_server_start_1817 = importlib.util.spec_from_file_location("pt_review_1817", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_review_pt_review_server_start_1817 = importlib.util.module_from_spec(_spec_pt_review_server_start_1817)

sys.modules["pt_review_1817"] = pt_review_pt_review_server_start_1817

_spec_pt_review_server_start_1817.loader.exec_module(pt_review_pt_review_server_start_1817)

SERVER = '''from http.server import BaseHTTPRequestHandler, HTTPServer


def make(port=0):
    return HTTPServer(("127.0.0.1", port), BaseHTTPRequestHandler)
'''

HUNG = '''import time


def make(port=0):
    time.sleep(30)
'''

def start(root: Path, source: str, **kw):
    (root / "srv1817.py").write_text(source, encoding="utf-8")
    return pt_review_pt_review_server_start_1817.ServerHandle(root, "srv1817.make", None, **kw)

def test_wall_clock_step_does_not_end_the_wait(tmp_path, monkeypatch):
    real, calls = pt_review_pt_review_server_start_1817.time.time, itertools.count(1)
    monkeypatch.setattr(pt_review_pt_review_server_start_1817.time, "time", lambda: real() + 100 * next(calls))
    handle = start(tmp_path, SERVER, timeout=20)
    try:
        assert handle.error is None and handle.info, handle.error
    finally:
        handle.close()

def test_exited_child_names_its_exit_code(tmp_path):
    began = time.monotonic()
    handle = start(tmp_path, "import os\nos._exit(3)\n")
    waited = time.monotonic() - began
    try:
        assert handle.error == "server did not start: exited 3"
        assert waited < 30, f"waited {waited:.0f} s of the 60 s default on an exited child"
    finally:
        handle.close()

def test_exited_child_appends_the_last_200_stderr_characters(tmp_path):
    line = "".join(chr(97 + i % 26) for i in range(300))
    handle = start(tmp_path, f"import os, sys\nsys.stderr.write({line!r})\nsys.stderr.flush()\nos._exit(3)\n")
    try:
        assert handle.error == f"server did not start: exited 3: {line[-200:]}"
    finally:
        handle.close()

def test_hung_child_names_the_wait(tmp_path):
    handle = start(tmp_path, HUNG, timeout=0.5)
    try:
        assert handle.error == "server did not start in 0.5 s"
    finally:
        handle.close()
    assert handle.proc.poll() is not None

def test_default_wait_is_60_s():
    assert inspect.signature(pt_review_pt_review_server_start_1817.ServerHandle).parameters["timeout"].default == 60.0

def write_during_the_last_sleep(tmp_path, monkeypatch, written: str) -> None:
    """Fake clock: `written` lands in the child's stdout file and the deadline passes during the same sleep."""
    out = tmp_path / "wait"
    out.mkdir()
    now = [0.0]

    def sleep(_seconds):
        (out / "out.txt").write_text(written, encoding="utf-8")
        now[0] = 100.0

    monkeypatch.setattr(pt_review_pt_review_server_start_1817.tempfile, "mkdtemp", lambda **kw: str(out))
    monkeypatch.setattr(pt_review_pt_review_server_start_1817, "time", types.SimpleNamespace(
        time=lambda: now[0], monotonic=lambda: now[0], sleep=sleep))

def test_partial_ready_line_at_the_deadline_names_the_wait(tmp_path, monkeypatch):
    write_during_the_last_sleep(tmp_path, monkeypatch, '@@READY@@{"port"')
    handle = start(tmp_path, HUNG, timeout=0.3)
    try:
        assert handle.info is None and handle.error == "server did not start in 0.3 s"
    finally:
        handle.close()
    assert handle.proc.poll() is not None

def test_ready_after_the_last_poll_counts(tmp_path, monkeypatch):
    write_during_the_last_sleep(tmp_path, monkeypatch, '@@READY@@{"port": 1}\n')
    handle = start(tmp_path, HUNG, timeout=0.3)
    try:
        assert handle.error is None and handle.info == {"port": 1}, handle.error
    finally:
        handle.close()


# ---- test_pt_review_ts_methods
# #238: pt_review contract finds TypeScript and JavaScript class method declarations.
_spec_pt_review_ts_methods = importlib.util.spec_from_file_location("pt_review", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_review_pt_review_ts_methods = importlib.util.module_from_spec(_spec_pt_review_ts_methods)

sys.modules["pt_review"] = pt_review_pt_review_ts_methods

_spec_pt_review_ts_methods.loader.exec_module(pt_review_pt_review_ts_methods)

STORE_TS = (
    "export class Store {\n"
    "  private items: Item[] = [];\n"
    "  static create<T extends Map<string, number>>(seed: T): Store {\n"
    "    return new Store();\n"
    "  }\n"
    "  async fetchAll(opts: Opts): Promise<Item[]> {\n"
    "    await this.load();\n"
    "    return this.items;\n"
    "  }\n"
    "  get size(): number {\n"
    "    return this.items.length;\n"
    "  }\n"
    "  private helper(): void {\n"
    "    flush();\n"
    "  }\n"
    "  public save(cb: (e: Error) => void): void {\n"
    "    this.helper();\n"
    "  }\n"
    "}\n")

PLAN_pt_review_ts_methods = """# web plan

```mermaid
flowchart LR
%% taskgraph
T1 --> T2
```

### T1 store · Complexity 3
**Owns:** src/store.ts, tests/store.test.ts
**Produces:** Store.fetchAll(opts: Opts) -> Promise<Item[]>

### T2 view · Complexity 3
**Owns:** src/view.ts, tests/view.test.ts
**Consumes:** Store.fetchAll(opts: Opts) -> Promise<Item[]> (T1)
**Produces:** View.render(items: Item[]) -> string

## Review Focus
- web: state
"""

def project_pt_review_ts_methods(tmp_path: Path, plan: str = PLAN_pt_review_ts_methods) -> Path:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "store.ts").write_text(STORE_TS, encoding="utf-8")
    (tmp_path / "src" / "view.ts").write_text(
        "export class View {\n  render(items: Item[]): string {\n    return '';\n  }\n}\n", encoding="utf-8")
    (tmp_path / "plan.md").write_text(plan, encoding="utf-8")
    return tmp_path

@pytest.mark.parametrize("name, line", [("Store", 1), ("create", 3), ("fetchAll", 6), ("size", 10), ("helper", 13), ("save", 16)])
def test_ts_class_methods_are_declared(tmp_path, name, line):
    project_pt_review_ts_methods(tmp_path)
    assert pt_review_pt_review_ts_methods.find_declaration(tmp_path, ["src/store.ts"], name) == ("src/store.ts", line)

def test_calls_are_not_declarations(tmp_path):
    (tmp_path / "app.js").write_text(
        "export function main() {\n"
        "  load();\n"
        "  this.flush();\n"
        "  await fetchAll();\n"
        "  const r = render(x);\n"
        "  stream(x).then(() => {\n"
        "  loadMore(x)\n"
        "  items: [],\n"
        "}\n", encoding="utf-8")
    find = pt_review_pt_review_ts_methods.find_declaration
    for name in ("load", "flush", "fetchAll", "render", "stream", "loadMore", "items"):
        assert find(tmp_path, ["app.js"], name) is None, name
    assert find(tmp_path, ["app.js"], "main") == ("app.js", 1)

def test_multiline_heads_and_signatures_are_declared(tmp_path):
    (tmp_path / "shape.ts").write_text(
        "export abstract class Shape {\n"
        "  abstract area(): number;\n"
        "  protected override render(\n"
        "    ctx: Ctx,\n"
        "  ) {\n"
        "  }\n"
        "  async *walk(): AsyncGenerator<number> {\n"
        "  }\n"
        "}\n"
        "export interface Repo {\n"
        "  find?(id: string): Item;\n"
        "}\n", encoding="utf-8")
    find = pt_review_pt_review_ts_methods.find_declaration
    assert find(tmp_path, ["shape.ts"], "area") == ("shape.ts", 2)
    assert find(tmp_path, ["shape.ts"], "render") == ("shape.ts", 3)
    assert find(tmp_path, ["shape.ts"], "walk") == ("shape.ts", 7)
    assert find(tmp_path, ["shape.ts"], "find") == ("shape.ts", 11)

def test_contract_verifies_a_ts_class_method(tmp_path, capsys):
    proj = project_pt_review_ts_methods(tmp_path)
    assert pt_review_pt_review_ts_methods.main(["contract", "--plan", str(proj / "plan.md"), "--root", str(proj), "--seam", "T1,T2"]) == 0
    out = capsys.readouterr().out
    assert "checked by declaration" in out and "not declared" not in out

def test_contract_reports_a_missing_ts_method(tmp_path, capsys):
    proj = project_pt_review_ts_methods(tmp_path, PLAN_pt_review_ts_methods.replace("Store.fetchAll(", "Store.fetchMissing("))
    assert pt_review_pt_review_ts_methods.main(["contract", "--plan", str(proj / "plan.md"), "--root", str(proj), "--seam", "T1,T2"]) == 1
    out = capsys.readouterr().out
    assert "T1 Produces: `fetchMissing` not declared in src/store.ts" in out

def test_generator_private_and_generic_callback_heads_are_declared(tmp_path):
    (tmp_path / "gen.ts").write_text(
        "class G {\n"
        "  /**\n"
        "   * walk(x): number {\n"
        "   */\n"
        "  *walk() {\n"
        "  }\n"
        "  #secret(x: number) {\n"
        "  }\n"
        "  pick<T extends (a: number) => void>(fn: T): void {\n"
        "  }\n"
        "}\n", encoding="utf-8")
    find = pt_review_pt_review_ts_methods.find_declaration
    assert find(tmp_path, ["gen.ts"], "walk") == ("gen.ts", 5)
    assert find(tmp_path, ["gen.ts"], "secret") == ("gen.ts", 7)
    assert find(tmp_path, ["gen.ts"], "pick") == ("gen.ts", 9)

def test_long_lines_do_not_backtrack(tmp_path):
    import time
    (tmp_path / "long.ts").write_text("  foo<" + "a" * 20000 + "(" + "x, " * 20000 + "\n", encoding="utf-8")
    t = time.monotonic()
    pt_review_pt_review_ts_methods.find_declaration(tmp_path, ["long.ts"], "foo")
    assert time.monotonic() - t < 2

def test_wrapped_and_callback_calls_are_not_declarations(tmp_path):
    (tmp_path / "app.ts").write_text(
        "  render(\n    x,\n  );\n"
        "  subscribe((e) => {\n    log(e);\n  });\n"
        "  useEffect(() => {\n  }, []);\n"
        "  fetchAll(\n    opts: Opts,\n  ): Promise<Item[]> {\n  }\n", encoding="utf-8")
    find = pt_review_pt_review_ts_methods.find_declaration
    for name in ("render", "subscribe", "useEffect"):
        assert find(tmp_path, ["app.ts"], name) is None, name
    assert find(tmp_path, ["app.ts"], "fetchAll") == ("app.ts", 9)


# ---- test_pt_review_typing_bases_795
# Tests for pt_review: a typing base (NamedTuple, TypedDict) reads as a base (#795).
_spec_pt_review_typing_bases_795 = importlib.util.spec_from_file_location("pt_review_795", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_review_pt_review_typing_bases_795 = importlib.util.module_from_spec(_spec_pt_review_typing_bases_795)

sys.modules["pt_review_795"] = pt_review_pt_review_typing_bases_795

_spec_pt_review_typing_bases_795.loader.exec_module(pt_review_pt_review_typing_bases_795)

GATE = '''from typing import NamedTuple, TypedDict


class Admission(NamedTuple):
    gate: str
    ok: bool


class Opts(TypedDict):
    name: str
'''

def project_pt_review_typing_bases_795(root: Path) -> Path:
    (root / "src" / "pkg").mkdir(parents=True)
    (root / "src" / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (root / "src" / "pkg" / "full_gate.py").write_text(GATE, encoding="utf-8")
    return root

def check_pt_review_typing_bases_795(root: Path, produces: str) -> list[str]:
    project_pt_review_typing_bases_795(root)
    (root / "plan.md").write_text(
        "# p\n\n```mermaid\nflowchart LR\n%% taskgraph\nT1\n```\n\n"
        f"### T1 gate · Complexity 3\n**Owns:** src/pkg/full_gate.py\n**Produces:** {produces}\n\n"
        "## Review Focus\n- gate: state\n", encoding="utf-8")
    out, _ = pt_review_pt_review_typing_bases_795.check_interfaces(pt_review_pt_review_typing_bases_795.parse_plan(root / "plan.md"), root, None)
    return [m.msg for m in out]

def test_namedtuple_base_matches(tmp_path):
    assert check_pt_review_typing_bases_795(tmp_path, "pkg.full_gate.Admission(NamedTuple)") == []

def test_typeddict_base_matches(tmp_path):
    assert check_pt_review_typing_bases_795(tmp_path, "pkg.full_gate.Opts(TypedDict)") == []

def test_namedtuple_fields_still_compared(tmp_path):
    assert check_pt_review_typing_bases_795(tmp_path / "a", "pkg.full_gate.Admission(gate: str, ok: bool)") == []
    msgs = check_pt_review_typing_bases_795(tmp_path / "b", "pkg.full_gate.Admission(gate: str)")
    assert any("extra parameter 'ok'" in m for m in msgs)

def test_wrong_base_still_reported(tmp_path):
    assert len(check_pt_review_typing_bases_795(tmp_path, "pkg.full_gate.Admission(Exception)")) >= 1


# ---- test_pt_review_unwrap_1436
# #1436: pt_review contract reads a decorated function's file and line through __wrapped__, never from the wrapper's module.
_spec_pt_review_unwrap_1436 = importlib.util.spec_from_file_location("pt_review_1436", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_review_pt_review_unwrap_1436 = importlib.util.module_from_spec(_spec_pt_review_unwrap_1436)

sys.modules["pt_review_1436"] = pt_review_pt_review_unwrap_1436

_spec_pt_review_unwrap_1436.loader.exec_module(pt_review_pt_review_unwrap_1436)

DECO = '''import functools


def traced(fn):
    @functools.wraps(fn)
    def inner(*a, **kw):
        return fn(*a, **kw)
    return inner
'''

CODE_pt_review_unwrap_1436 = '''from __future__ import annotations

import contextlib

from pkg.deco import traced

Key = str


@contextlib.contextmanager
def seam_lock(path: Key, timeout: float = 1.0):
    yield path


@traced
def run(a: int) -> int:
    return a


def plain(a: int) -> int:
    return a


class Box:
    @contextlib.contextmanager
    def held(self, n: int):
        yield n
'''

SERVER_pt_review_unwrap_1436 = '''from http.server import BaseHTTPRequestHandler, HTTPServer

from deco1436 import traced


@traced
def make(store=None, port=0):
    return HTTPServer(("127.0.0.1", port), BaseHTTPRequestHandler)
'''

def line_of(text: str, src: str) -> int:
    return src.splitlines().index(text) + 1

def project_pt_review_unwrap_1436(root: Path) -> Path:
    pkg = root / "src" / "pkg"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "deco.py").write_text(DECO, encoding="utf-8")
    (pkg / "codec.py").write_text(CODE_pt_review_unwrap_1436, encoding="utf-8")
    return pkg / "codec.py"

def real_pt_review_unwrap_1436(root: Path, *chain: str) -> dict:
    return pt_review_pt_review_unwrap_1436.read_real(root, [("pkg.codec", list(chain))])[0]

def check_pt_review_unwrap_1436(root: Path, produces: str) -> list:
    project_pt_review_unwrap_1436(root)
    (root / "plan.md").write_text(
        "# p\n\n```mermaid\nflowchart LR\n%% taskgraph\nT1\n```\n\n"
        f"### T1 codec · Complexity 3\n**Owns:** src/pkg/codec.py\n**Produces:** {produces}\n\n"
        "## Review Focus\n- codec: state\n", encoding="utf-8")
    out, _ = pt_review_pt_review_unwrap_1436.check_interfaces(pt_review_pt_review_unwrap_1436.parse_plan(root / "plan.md"), root, None)
    return out

def test_contextmanager_function_located_in_its_own_file(tmp_path):
    codec = project_pt_review_unwrap_1436(tmp_path)
    r = real_pt_review_unwrap_1436(tmp_path, "seam_lock")
    assert r["ok"], r
    assert Path(r["file"]).resolve() == codec.resolve()
    assert r["line"] == line_of("@contextlib.contextmanager", CODE_pt_review_unwrap_1436)

def test_project_decorator_located_at_the_decorated_function(tmp_path):
    codec = project_pt_review_unwrap_1436(tmp_path)
    r = real_pt_review_unwrap_1436(tmp_path, "run")
    assert r["ok"], r
    assert Path(r["file"]).resolve() == codec.resolve()
    assert r["line"] == line_of("@traced", CODE_pt_review_unwrap_1436)

def test_contextmanager_method_located_in_its_own_file(tmp_path):
    codec = project_pt_review_unwrap_1436(tmp_path)
    r = real_pt_review_unwrap_1436(tmp_path, "Box", "held")
    assert r["ok"], r
    assert Path(r["file"]).resolve() == codec.resolve()
    assert r["line"] == line_of("    @contextlib.contextmanager", CODE_pt_review_unwrap_1436)

def test_undecorated_function_unchanged(tmp_path):
    codec = project_pt_review_unwrap_1436(tmp_path)
    r = real_pt_review_unwrap_1436(tmp_path, "plain")
    assert r["ok"], r
    assert Path(r["file"]).resolve() == codec.resolve()
    assert r["line"] == line_of("def plain(a: int) -> int:", CODE_pt_review_unwrap_1436)

def test_mismatch_names_the_project_file_not_contextlib(tmp_path):
    out = check_pt_review_unwrap_1436(tmp_path, "pkg.codec.seam_lock(path: str, timeout: int = 1)")
    assert out, "expected a mismatch"
    assert {(m.file, m.line) for m in out} == {("src/pkg/codec.py", line_of("@contextlib.contextmanager", CODE_pt_review_unwrap_1436))}
    assert not any("contextlib" in str(m) for m in out)

def test_alias_resolved_from_the_decorated_functions_module(tmp_path):
    assert [m.msg for m in check_pt_review_unwrap_1436(tmp_path, "pkg.codec.seam_lock(path: str, timeout: float = 1.0)")] == []

def test_server_location_is_the_decorated_factory(tmp_path):
    (tmp_path / "deco1436.py").write_text(DECO, encoding="utf-8")
    (tmp_path / "srv1436.py").write_text(SERVER_pt_review_unwrap_1436, encoding="utf-8")
    handle = pt_review_pt_review_unwrap_1436.ServerHandle(tmp_path, "srv1436.make", None, timeout=20)
    try:
        assert handle.error is None and handle.info, handle.error
        assert Path(handle.info["file"]).resolve() == (tmp_path / "srv1436.py").resolve()
        assert handle.info["line"] == line_of("@traced", SERVER_pt_review_unwrap_1436)
    finally:
        handle.close()


# ---- test_red_gap_prose_1296
# Prose and fixture data under Tests/ need no red run (#1296).
def write_red_gap_prose_1296(sd, red):
    d = Path(sd) / "fleet" / "reports"; d.mkdir(parents=True, exist_ok=True)
    (d / "T5.json").write_text(json.dumps({"red": red, "reds": {}, "label": "T5", "role": "implementer"}))

def test_prose_under_tests_needs_no_red(tmp_path):
    write_red_gap_prose_1296(tmp_path, "none - no test")
    owns = ["docs/x.md", "Tests/T/docs.md", "Tests/T/Fixtures/README.md", "Tests/T/Fixtures/a.swift"]
    assert io_red_gap_prose_1296.red_gap(tmp_path, "T5", owns) is None
    gap = io_red_gap_prose_1296.red_gap(tmp_path, "T5", owns + ["Tests/T/FooTests.swift"])
    assert gap and "Tests/T/FooTests.swift" in gap
    assert not any(x in gap for x in owns)


# ---- test_red_gap_reports_1379
OWNS_red_gap_reports_1379 = ["tests/test_a.py"]

NONE_red_gap_reports_1379 = "none - no test"

def put_red_gap_reports_1379(sd, name, label, role="implementer", mtime=None, **rep):
    d = Path(sd) / "fleet" / "reports"; d.mkdir(parents=True, exist_ok=True)
    p = d / name; p.write_text(json.dumps({"label": label, "role": role, **rep}))
    if mtime is not None:
        os.utime(p, (mtime, mtime))

def test_red_gap_any_report_counts(tmp_path):
    put_red_gap_reports_1379(tmp_path, "T1.json", "T1,T2", mtime=1000, red="", reds={"T2": "1 failed"})
    put_red_gap_reports_1379(tmp_path, "T2.json", "T2", mtime=2000, red=NONE_red_gap_reports_1379)
    assert io_red_gap_prose_1296.red_gap(tmp_path, "T2", OWNS_red_gap_reports_1379) is None

def test_red_gap_newest_gap_when_none_proves(tmp_path):
    put_red_gap_reports_1379(tmp_path, "T2.json", "T2", red=NONE_red_gap_reports_1379)
    assert io_red_gap_prose_1296.red_gap(tmp_path, "T2", OWNS_red_gap_reports_1379) == f"its report says `{NONE_red_gap_reports_1379}`, but it owns test files (tests/test_a.py)"

def test_overwrite_carries_reds_before(world_red_gap_reports_1379):
    w = {"role": "implementer", "task": "T2"}
    d = world_red_gap_reports_1379.sd / "fleet" / "reports"; d.mkdir(parents=True, exist_ok=True)
    jp, mp = d / "T2.json", d / "T2.md"
    body = lambda red: "Status: DONE\n```json\n" + json.dumps({"status": "DONE", "files": ["a.py"], "tests": "3 passed", "red": red, "findings": [], "summary": "ok"}) + "\n```"
    io_red_gap_prose_1296._result(world_red_gap_reports_1379.sd, "W1", w, body("1 failed"), "transcript", "T2", jp, mp)
    io_red_gap_prose_1296._result(world_red_gap_reports_1379.sd, "W1", w, body(NONE_red_gap_reports_1379), "transcript", "T2", jp, mp)
    assert json.loads(jp.read_text())["reds_before"] == {"T2": "1 failed"}
    assert io_red_gap_prose_1296.red_gap(world_red_gap_reports_1379.sd, "T2", OWNS_red_gap_reports_1379) is None

def test_red_gap_fixer_red_ignored(tmp_path):
    put_red_gap_reports_1379(tmp_path, "T2f.json", "T2", role="fixer", mtime=3000, red="1 failed")
    put_red_gap_reports_1379(tmp_path, "T2.json", "T2", mtime=1000, red=NONE_red_gap_reports_1379)
    assert io_red_gap_prose_1296.red_gap(tmp_path, "T2", OWNS_red_gap_reports_1379) == f"its report says `{NONE_red_gap_reports_1379}`, but it owns test files (tests/test_a.py)"

def test_red_gap_reds_before_survives_label_overwrite(tmp_path):  # a T1-only overwrite of the batch T1.json keeps T2's proven red
    put_red_gap_reports_1379(tmp_path, "T1.json", "T1", mtime=2000, red="1 failed", reds_before={"T1": "1 failed", "T2": "1 failed"})
    put_red_gap_reports_1379(tmp_path, "T2.json", "T2", mtime=3000, red=NONE_red_gap_reports_1379)
    assert io_red_gap_prose_1296.red_gap(tmp_path, "T2", OWNS_red_gap_reports_1379) is None


# ---- test_review_brief_606
# #606: review briefs flag a task whose report shows no red run and list the plan lines that name its types.
FENCE = "```"

PLAN_TEXT = f"""# Plan
**Goal:** x.

| Type | Conforms to | Task |
|---|---|---|
| FooConfig | Codable, Sendable | T1 |
| Other | Equatable | T2 |

{FENCE}mermaid
flowchart LR
  T1[FooConfig]
  T2[loader]
  %% taskgraph
  T1 --> T2
{FENCE}

## Package: core (library)

### T1 config · Complexity 3 · Est. context 30k
**Owns:** Sources/Core/FooConfig.swift, Tests/CoreTests/FooConfigTests.swift
**Produces:** FooConfig.init(retries: Int) -> FooConfig
**Notes:** FooConfig holds retries.

### T2 loader · Complexity 3 · Est. context 30k
**Owns:** Sources/Core/Loader.swift
**Consumes:** FooConfig.init(retries: Int) -> FooConfig (T1)
**Steps:** 1 decode a FooConfig from JSON through its Codable conformance
"""

OWNS_review_brief_606 = ["Sources/Core/FooConfig.swift", "Tests/CoreTests/FooConfigTests.swift"]

ROW6 = "- plan:6 (table): | FooConfig | Codable, Sendable | T1 |"

@pytest.fixture
def world_review_brief_606(tmp_path):
    proj = tmp_path / "proj"
    sd = proj / ".superlite"
    sd.mkdir(parents=True)
    (proj / ".git").mkdir()
    plan = proj / "plan.md"
    plan.write_text(PLAN_TEXT, encoding="utf-8")
    return type("W", (), {"proj": proj, "sd": sd, "plan": str(plan)})

def report_review_brief_606(world, name, label, red, role="implementer", age=0):
    d = world.sd / "fleet" / "reports"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{name}.json"
    p.write_text(json.dumps({"status": "DONE", "label": label, "role": role, "red": red}), encoding="utf-8")
    t = 1_700_000_000 - age
    os.utime(p, (t, t))
    return p

def test_red_gap_kinds(world_review_brief_606):
    assert fio.red_gap(world_review_brief_606.sd, "T1", OWNS_review_brief_606) is None
    report_review_brief_606(world_review_brief_606, "T1", "T1", "")
    assert fio.red_gap(world_review_brief_606.sd, "T1", OWNS_review_brief_606) == "its report names no red run"
    report_review_brief_606(world_review_brief_606, "T1", "T1", "none - no test")
    assert fio.red_gap(world_review_brief_606.sd, "T1", OWNS_review_brief_606) == ("its report says `none - no test`, but it owns test files "
                                                "(Tests/CoreTests/FooConfigTests.swift)")
    assert fio.red_gap(world_review_brief_606.sd, "T1", OWNS_review_brief_606[:1]) is None
    report_review_brief_606(world_review_brief_606, "T1", "T1", "tests (fast): 3 passed")
    assert fio.red_gap(world_review_brief_606.sd, "T1", OWNS_review_brief_606) == "its red run `tests (fast): 3 passed` names no failing test"
    report_review_brief_606(world_review_brief_606, "T1", "T1", "tests (fast): 0 passed, 1 failed")
    assert fio.red_gap(world_review_brief_606.sd, "T1", OWNS_review_brief_606) is None

def test_red_gap_reads_batch_labels_and_the_newest_implementer_report(world_review_brief_606):
    report_review_brief_606(world_review_brief_606, "review-T1", "review-T1", "", role="package-reviewer")
    assert fio.red_gap(world_review_brief_606.sd, "T1", OWNS_review_brief_606) is None
    report_review_brief_606(world_review_brief_606, "T1", "T1", "tests (fast): 0 passed, 1 failed", age=60)
    report_review_brief_606(world_review_brief_606, "T2", "T2,T1", "", age=0)
    assert fio.red_gap(world_review_brief_606.sd, "T1", OWNS_review_brief_606) is None  # an older implementer report proved a red run (#1379)
    assert fio.red_gap(world_review_brief_606.sd, "T2", []) == "its report names no red run"
    (world_review_brief_606.sd / "fleet" / "reports" / "T3.json").write_text("{broken", encoding="utf-8")
    assert fio.red_gap(world_review_brief_606.sd, "T3", []) is None

def test_contract_mentions(world_review_brief_606):
    pl = plan_tools.Plan.load(world_review_brief_606.plan)
    names, rows, total = fio.contract_mentions(pl, "T1")
    assert names == ["FooConfig"]
    assert rows == [(6, "table", "| FooConfig | Codable, Sendable | T1 |"),
                    (26, "T2", "**Consumes:** FooConfig.init(retries: Int) -> FooConfig (T1)"),
                    (27, "T2", "**Steps:** 1 decode a FooConfig from JSON through its Codable conformance")]
    assert total == 3
    assert fio.contract_mentions(pl, "T1", limit=1)[1:] == ([(6, "table", "| FooConfig | Codable, Sendable | T1 |")], 3)
    assert fio.contract_mentions(pl, "T2") == (["Loader"], [], 0)

def test_review_brief_flags_the_red_run_and_lists_the_contract(world_review_brief_606):
    report_review_brief_606(world_review_brief_606, "T1", "T1", "")
    lines = fio.review_brief(world_review_brief_606.sd, world_review_brief_606.plan, ["T1"], "/sl/sl", "/sl").splitlines()
    i = lines.index("Red runs (task reports):")
    assert lines[i + 1:i + 3] == ["- T1: its report names no red run", fio.RED_PROOF]
    j = lines.index("Plan contract outside T1's Produces (other plan lines that name FooConfig; "
                    "the build must fit each line, a mismatch is a finding):")
    assert lines[j + 1:j + 4] == [ROW6, "- plan:26 (T2): **Consumes:** FooConfig.init(retries: Int) -> FooConfig (T1)",
                                  "- plan:27 (T2): **Steps:** 1 decode a FooConfig from JSON through its Codable conformance"]
    assert j < i
    assert [ln for ln in lines if ln.strip()][-1].startswith("Probe adapter:")

def test_review_brief_without_gaps_or_mentions_adds_nothing(world_review_brief_606):
    report_review_brief_606(world_review_brief_606, "T2", "T2", "tests (fast): 0 passed, 1 failed")
    out = fio.review_brief(world_review_brief_606.sd, world_review_brief_606.plan, ["T2"], "/sl/sl", "/sl")
    assert "Red runs" not in out and "Plan contract outside" not in out

def test_contract_rows_over_the_limit_name_the_rest(world_review_brief_606, monkeypatch):
    monkeypatch.setattr(fio, "CONTRACT_LIMIT", 1)
    lines = fio.review_brief(world_review_brief_606.sd, world_review_brief_606.plan, ["T1"], "/sl/sl", "/sl").splitlines()
    j = [n for n, ln in enumerate(lines) if ln.startswith("Plan contract outside T1")][0]
    assert lines[j + 1:j + 3] == [ROW6, "- (2 more: grep the plan for FooConfig)"]

def test_review_hints_name_a_missing_red_run(world_review_brief_606):
    (world_review_brief_606.sd / "progress.md").write_text("- commit T1 abc1234 config\n", encoding="utf-8")
    report_review_brief_606(world_review_brief_606, "T1", "T1", "")
    assert dict(fio.review_hints(world_review_brief_606.sd, world_review_brief_606.plan))["T1"] == ["seam T1↔T2", "no red run"]

def test_red_gap_zero_failed_is_not_a_red_run(world_review_brief_606):
    for red in ("tests (fast): 3 passed, 0 failed", "3 passed, 0 errors"):
        report_review_brief_606(world_review_brief_606, "T1", "T1", red)
        assert fio.red_gap(world_review_brief_606.sd, "T1", OWNS_review_brief_606) == f"its red run `{red}` names no failing test"
    report_review_brief_606(world_review_brief_606, "T1", "T1", "tests (fast): 1 FAILED test_x")
    assert fio.red_gap(world_review_brief_606.sd, "T1", OWNS_review_brief_606) is None

def test_red_gap_counts_and_fail_words(world_review_brief_606):
    for red, gap in (("3 passed, 0 failed", True), ("1 failed, 2 passed", False), ("0 failed, 1 failing", False),
                     ("2 errors", True), ("1 error in collection", True), ("FAIL test_x", False), ("red: test_x Failure", False)):
        report_review_brief_606(world_review_brief_606, "T1", "T1", red)
        got = fio.red_gap(world_review_brief_606.sd, "T1", OWNS_review_brief_606)
        assert (got == f"its red run `{red}` names no failing test") is gap, (red, got)
        assert (got is None) is (not gap)

def test_red_gap_none_message_uses_the_reports_text_and_three_files(world_review_brief_606):
    report_review_brief_606(world_review_brief_606, "T1", "T1", "None - nothing to test")
    owns = ["a/Tests/AT.swift", "tests/b.py", "c_test.go", "d.spec.ts", "src/x.py"]
    assert fio.red_gap(world_review_brief_606.sd, "T1", owns) == ("its report says `None - nothing to test`, but it owns test files "
                                               "(a/Tests/AT.swift, tests/b.py, c_test.go)")

def test_contract_mentions_lists_other_tasks_code_blocks_and_skips_prose(world_review_brief_606):
    extra = (f"\n### T3 use · Complexity 1 · Est. context 1k\n**Owns:** Sources/Use.swift\n{FENCE}swift\n"
             f"struct Use: Codable {{ let c: FooConfig }}\n{FENCE}\n")
    prose = "\nThe FooConfig design is described here.\n#### FooConfig heading\n"
    text = PLAN_TEXT.replace("## Package: core (library)", prose + "## Package: core (library)") + extra
    world_review_brief_606.proj.joinpath("plan.md").write_text(text, encoding="utf-8")
    pl = plan_tools.Plan.load(world_review_brief_606.plan)
    rows = fio.contract_mentions(pl, "T1")[1]
    assert [(w, t[:12]) for _, w, t in rows] == [("table", "| FooConfig "), ("T2", "**Consumes:*"),
                                                  ("T2", "**Steps:** 1"), ("T3", "struct Use: ")]


# ---- test_review_gap_1384
def git_review_gap_1384(root, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
                          check=True, capture_output=True, text=True, env=env).stdout.strip()

def commit_review_gap_1384(root, msg="c"):
    git_review_gap_1384(root, "commit", "--allow-empty", "-m", msg)
    return git_review_gap_1384(root, "rev-parse", "HEAD")

def init(root):
    root.mkdir(exist_ok=True); git_review_gap_1384(root, "init", "-q")
    return commit_review_gap_1384(root)

@pytest.fixture
def repo_review_gap_1384(tmp_path):
    root = tmp_path / "repo"; head = init(root); sd = tmp_path / "sd"; sd.mkdir()
    return root, sd, head

def test_record_writes_head(repo_review_gap_1384):
    root, sd, head = repo_review_gap_1384
    assert review_gap.record(sd, root, "FR1") == head
    d = json.loads((sd / "final-review.json").read_text())
    assert (d["head"], d["root"], d["label"]) == (head, str(root), "FR1") and isinstance(d["t"], int)

def test_reviewed_gives_the_head_of_the_labelled_round(repo_review_gap_1384):  # #1970
    root, sd, head = repo_review_gap_1384
    assert review_gap.reviewed(sd, "FR1") is None
    review_gap.record(sd, root, "FR1")
    assert review_gap.reviewed(sd, "FR1") == {"label": "FR1", "head": head, "dirty": False}
    assert review_gap.reviewed(sd, "FR2") is None
    (root / "new.txt").write_text("x")
    review_gap.record(sd, root, "FR2")
    assert review_gap.reviewed(sd, "FR2") == {"label": "FR2", "head": head, "dirty": True}

def test_failed_status_leaves_dirty_unknown(repo_review_gap_1384, monkeypatch):  # #1970
    root, sd, head = repo_review_gap_1384
    real = review_gap._git
    monkeypatch.setattr(review_gap, "_git", lambda r, *a: (None, "") if a[0] == "status" else real(r, *a))
    review_gap.record(sd, root, "FR1")
    assert review_gap.reviewed(sd, "FR1") == {"label": "FR1", "head": head, "dirty": None}

@pytest.mark.parametrize("rel", [".superlite/a.json", "docs/plans/p.md", "docs/superpowers/plans/p.md"])
def test_run_state_and_the_plan_are_no_uncommitted_change(repo_review_gap_1384, rel):  # #1970: finish commits the plan after the final review
    root, sd, _ = repo_review_gap_1384
    (root / rel).parent.mkdir(parents=True); (root / rel).write_text("x")
    review_gap.record(sd, root, "FR1")
    assert review_gap.reviewed(sd, "FR1")["dirty"] is False

def test_line_counts_commits_after(repo_review_gap_1384):
    root, sd, head = repo_review_gap_1384
    review_gap.record(sd, root); commit_review_gap_1384(root); commit_review_gap_1384(root)
    assert review_gap.line(sd) == f"2 commits after the last final review ({head[:7]})"

def test_line_singular(repo_review_gap_1384):
    root, sd, head = repo_review_gap_1384
    review_gap.record(sd, root); commit_review_gap_1384(root)
    assert review_gap.line(sd) == f"1 commit after the last final review ({head[:7]})"

def test_line_none_without_record(repo_review_gap_1384):
    _, sd, _ = repo_review_gap_1384
    assert review_gap.gap(sd) is None and review_gap.line(sd) is None
    (sd / "final-review.json").write_text("not json")
    assert review_gap.line(sd) is None

def test_line_none_at_zero(repo_review_gap_1384):
    root, sd, _ = repo_review_gap_1384
    review_gap.record(sd, root)
    assert review_gap.line(sd) is None

def test_line_not_ancestor(repo_review_gap_1384):
    root, sd, _ = repo_review_gap_1384
    head = commit_review_gap_1384(root, "reviewed"); review_gap.record(sd, root)
    git_review_gap_1384(root, "reset", "-q", "--hard", "HEAD~1"); commit_review_gap_1384(root, "other")
    assert review_gap.line(sd) == f"the last final review ({head[:7]}) is not in HEAD's history"

def test_record_outside_git_returns_none(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    assert review_gap.record(tmp_path, tmp_path) is None
    assert not (tmp_path / "final-review.json").exists()

def test_gap_root_gone_is_none(repo_review_gap_1384):
    root, sd, _ = repo_review_gap_1384
    review_gap.record(sd, root); root.rename(root.parent / "moved")
    assert review_gap.gap(sd) is None and review_gap.line(sd) is None

def send(world, role, cwd=None):
    p = world.sd / "fleet.json"; data = json.loads(p.read_text())
    data["workers"]["W2"].update(role=role, **({"launch": {"cwd": str(cwd)}} if cwd else {})); p.write_text(json.dumps(data))
    b = world.sd / "briefs" / "review-packet.md"; b.parent.mkdir(exist_ok=True); b.write_text("x\n")
    return io_red_gap_prose_1296.send_brief(world.sd, "W2", str(b), "FR1")

def test_send_brief_final_reviewer_records_head(world_review_gap_1384):
    head = init(world_review_gap_1384.proj)
    send(world_review_gap_1384, "final-reviewer")
    d = json.loads((world_review_gap_1384.sd / "final-review.json").read_text())
    assert (d["head"], d["root"], d["label"]) == (head, str(world_review_gap_1384.sd.resolve().parent), "FR1")

def test_send_brief_records_in_the_launch_cwd(world_review_gap_1384, tmp_path):
    head = init(world_review_gap_1384.proj); init(tmp_path / "tree")
    send(world_review_gap_1384, "final-reviewer", tmp_path / "tree")
    d = json.loads((world_review_gap_1384.sd / "final-review.json").read_text())
    assert (d["head"], d["root"]) == (head, str(world_review_gap_1384.sd.resolve().parent))
    commit_review_gap_1384(world_review_gap_1384.proj)
    assert review_gap.line(world_review_gap_1384.sd) == f"1 commit after the last final review ({head[:7]})"

def test_send_brief_private_folder_records_the_launch_repository(world_review_gap_1384, tmp_path, monkeypatch):  # #1970
    head = init(tmp_path / "launch")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path / "launch"))
    monkeypatch.setattr(state, "private", lambda sd: True)
    send(world_review_gap_1384, "final-reviewer")
    assert json.loads((world_review_gap_1384.sd / "final-review.json").read_text())["head"] == head

def test_send_brief_remote_launch_cwd_records_the_local_head(world_review_gap_1384, tmp_path):
    head = init(world_review_gap_1384.proj)
    send(world_review_gap_1384, "final-reviewer", tmp_path / "no-such-machine-tree")
    d = json.loads((world_review_gap_1384.sd / "final-review.json").read_text())
    assert (d["head"], d["root"]) == (head, str(world_review_gap_1384.sd.resolve().parent))

def test_send_brief_record_error_keeps_the_send(world_review_gap_1384, monkeypatch):
    def boom(*a): raise OSError("disk full")
    monkeypatch.setattr(review_gap, "record", boom)
    assert send(world_review_gap_1384, "final-reviewer") == "FR1"

def test_send_brief_implementer_records_nothing(world_review_gap_1384):
    init(world_review_gap_1384.proj)
    send(world_review_gap_1384, "implementer")
    assert not (world_review_gap_1384.sd / "final-review.json").exists()

def test_finish_review_lines(repo_review_gap_1384):
    root, sd, head = repo_review_gap_1384
    assert finish.review_lines(sd) == []
    review_gap.record(sd, root); commit_review_gap_1384(root); commit_review_gap_1384(root)
    assert finish.review_lines(sd) == [f"2 commits after the last final review ({head[:7]})"]


# ---- test_plan_tools (helpers only)
CONFIG = ROOT_plan_tools / "skills" / "subagent-driven-development" / "config"


# ---- test_stable_split (helpers only)
DISPATCH = "dispatch"


# ---- test_review_held_1608
# #1608: next_tasks holds the sharers of a task under package review.
TASKS = [{"id": "T1", "owns": "src/a.py"}, {"id": "T2", "owns": "tools/maxapp"},
         {"id": "T4", "owns": "tools/maxapp, src/d.py"}, {"id": "T5", "owns": "src/e.py"}]

BUSY = "shares tools/maxapp with T2 under package review (W3); offered once W3 reports and its fixes are committed"

def reviewer(state="busy", **extra):
    return {"role": "package-reviewer", "state": state, "task": "review-T2", "review": ["T2"], "sent": 5, **extra}

def fleet_review_held_1608(sd, workers, on=True):
    sd.mkdir(exist_ok=True)
    (sd / "fleet.json").write_text(json.dumps({"on": on, "workers": workers, "next": 4, "accounts": [],
                                               "workspace_id": None, "root_pane": None, "label": "sl:x"}), encoding="utf-8")

def setup_review_held_1608(tmp_path, also=False, tasks=TASKS):
    plan = make_plan(tmp_path, tasks)
    if also:
        plan.write_text(plan.read_text(encoding="utf-8").replace("**Owns:** tools/maxapp\n", "**Owns:** tools/maxapp\n**Also-touches:** src/e.py\n", 1), encoding="utf-8")
    return plan, tmp_path / ".superlite"

def held(plan, sd, committed=("T1", "T2"), running=()):
    return nt.review_held(plan, sd, committed, running)

def git_review_held_1608(cwd, *args, date=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    if date:
        env["GIT_COMMITTER_DATE"] = date
        env["GIT_AUTHOR_DATE"] = date
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True)
    return r.stdout.strip()

def commit_review_held_1608(tmp_path, name, date):
    (tmp_path / name).write_text(name, encoding="utf-8")
    git_review_held_1608(tmp_path, "add", name)
    git_review_held_1608(tmp_path, "commit", "-m", name, date=date)
    return git_review_held_1608(tmp_path, "rev-parse", "HEAD")

def test_task_paths_owns_and_also(tmp_path):
    plan, _ = setup_review_held_1608(tmp_path, also=True)
    assert nt.task_paths(nt.parse_plan(plan), "T2") == ["tools/maxapp", "src/e.py"]
    (tmp_path / "x").mkdir()
    plan2, _ = setup_review_held_1608(tmp_path / "x")
    assert nt.task_paths(nt.parse_plan(plan2), "T2") == ["tools/maxapp"]

def test_busy_reviewer_holds_sharer(tmp_path):
    plan, sd = setup_review_held_1608(tmp_path)
    for st in ("busy", "blocked"):
        fleet_review_held_1608(sd, {"W3": reviewer(st)})
        assert held(plan, sd) == {"T4": BUSY}

def test_committed_or_running_sharer_not_held(tmp_path):
    plan, sd = setup_review_held_1608(tmp_path)
    fleet_review_held_1608(sd, {"W3": reviewer()})
    assert held(plan, sd, ("T1", "T2", "T4")) == {}
    assert held(plan, sd, ("T1", "T2"), ("T4",)) == {}

def test_fleet_off_or_no_reviewer(tmp_path):
    plan, sd = setup_review_held_1608(tmp_path)
    assert held(plan, sd) == {}
    fleet_review_held_1608(sd, {"W3": reviewer()}, on=False)
    assert held(plan, sd) == {}
    fleet_review_held_1608(sd, {"W3": {**reviewer(), "role": "implementer"}})
    assert held(plan, sd) == {}

def reported(sd, files, last="review-T2", sent=1000000500000, review=("T2",), **extra):
    fleet_review_held_1608(sd, {"W3": {"role": "package-reviewer", "state": "stopped", "task": None, "last_task": last, "review": list(review), "sent": sent, **extra}})
    rep = sd / "fleet" / "reports"
    rep.mkdir(parents=True, exist_ok=True)
    (rep / f"{last}.json").write_text(json.dumps({"files": files}), encoding="utf-8")

def test_reported_with_files_holds_until_commit(tmp_path):
    plan, sd = setup_review_held_1608(tmp_path)
    git_review_held_1608(tmp_path, "init")
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "maxapp").write_text("v1", encoding="utf-8")
    git_review_held_1608(tmp_path, "add", "tools/maxapp")
    git_review_held_1608(tmp_path, "commit", "-m", "v1", date="@1000000000 +0000")
    sha = git_review_held_1608(tmp_path, "rev-parse", "HEAD")
    sd.mkdir(exist_ok=True)
    ledger = sd / "progress.md"
    ledger.write_text(f"- commit T2 {sha} t2\n", encoding="utf-8")
    fleet_review_held_1608(sd, {"W3": {"role": "package-reviewer", "state": "stopped", "task": None, "last_task": "review-T2", "review": ["T2"], "sent": 1000000500000}})
    assert held(plan, sd) == {}  # no report
    rep = sd / "fleet" / "reports"
    rep.mkdir(parents=True)
    (rep / "review-T2.json").write_text(json.dumps({"files": []}), encoding="utf-8")
    assert held(plan, sd) == {}
    (rep / "review-T2.json").write_text(json.dumps({"files": ["tools/maxapp"]}), encoding="utf-8")
    assert held(plan, sd) == {}  # work tree equals the checkpoint: nothing to commit
    (tmp_path / "tools" / "maxapp").write_text("v2", encoding="utf-8")
    assert held(plan, sd) == {"T4": "shares tools/maxapp with T2 under package review (W3 reported; run commit_task T2 for its fixes)"}
    (rep / "review-T2.json").write_text(json.dumps({"files": [str(tmp_path / "tools" / "maxapp")]}), encoding="utf-8")
    assert set(held(plan, sd)) == {"T4"}  # an absolute path under the repo root counts
    git_review_held_1608(tmp_path, "add", "tools/maxapp")
    git_review_held_1608(tmp_path, "commit", "-m", "v2", date="@1000000900 +0000")
    ledger.write_text(f"- commit T2 {sha} t2\n- commit T2 {git_review_held_1608(tmp_path, 'rev-parse', 'HEAD')} t2\n", encoding="utf-8")
    assert held(plan, sd) == {}

def test_report_files_of_other_task_hold_no_sharer(tmp_path):  # F-T2-1
    plan, sd = setup_review_held_1608(tmp_path)
    git_review_held_1608(tmp_path, "init")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("v1", encoding="utf-8")
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "maxapp").write_text("v1", encoding="utf-8")
    git_review_held_1608(tmp_path, "add", "-A")
    git_review_held_1608(tmp_path, "commit", "-m", "v1", date="@1000000000 +0000")
    sha = git_review_held_1608(tmp_path, "rev-parse", "HEAD")
    (sd).mkdir(exist_ok=True)
    (sd / "progress.md").write_text(f"- commit T1 {sha} t1\n- commit T2 {sha} t2\n", encoding="utf-8")
    (tmp_path / "src" / "a.py").write_text("fixed", encoding="utf-8")  # a T1 file only
    reported(sd, ["src/a.py"], review=("T1", "T2"))
    assert held(plan, sd, ("T1",)) == {}  # T2's sharer T4 is not held by a fix of T1's files

def test_same_second_checkpoint_lifts_hold(tmp_path):  # F-T2-1
    plan, sd = setup_review_held_1608(tmp_path)
    git_review_held_1608(tmp_path, "init")
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "maxapp").write_text("v1", encoding="utf-8")
    git_review_held_1608(tmp_path, "add", "-A")
    git_review_held_1608(tmp_path, "commit", "-m", "v1", date="@1000000500 +0000")
    sha = git_review_held_1608(tmp_path, "rev-parse", "HEAD")
    sd.mkdir(exist_ok=True)
    (sd / "progress.md").write_text(f"- commit T2 {sha} t2\n", encoding="utf-8")
    reported(sd, ["tools/maxapp"], sent=1000000500500)  # checkpoint older than sent, files equal it
    assert held(plan, sd) == {}

def test_git_error_counts_as_committed(tmp_path):
    plan, sd = setup_review_held_1608(tmp_path)
    sd.mkdir(exist_ok=True)
    (sd / "progress.md").write_text("- commit T2 deadbeef1 t2\n", encoding="utf-8")
    fleet_review_held_1608(sd, {"W3": {"role": "package-reviewer", "state": "stopped", "task": "review-T2", "review": ["T2"], "sent": 5}})
    (sd / "fleet" / "reports").mkdir(parents=True)
    (sd / "fleet" / "reports" / "review-T2.json").write_text(json.dumps({"files": ["tools/maxapp"]}), encoding="utf-8")
    assert held(plan, sd) == {}

def test_other_run_worker_ignored(tmp_path):
    plan, sd = setup_review_held_1608(tmp_path)
    fleet_review_held_1608(sd, {"W3": reviewer(state_dir=str(tmp_path / "other"))})
    assert held(plan, sd) == {}
    fleet_review_held_1608(sd, {"W3": reviewer(state_dir=str(sd))})
    assert held(plan, sd) == {"T4": BUSY}

def test_also_touches_shares(tmp_path):
    plan, sd = setup_review_held_1608(tmp_path, also=True)
    fleet_review_held_1608(sd, {"W3": reviewer()})
    h = held(plan, sd)
    assert h["T5"].startswith("shares src/e.py with T2 ")

def test_ledger_hold_wins(tmp_path, capsys):
    plan, sd = setup_review_held_1608(tmp_path)
    fleet_review_held_1608(sd, {"W3": reviewer()})
    sd.mkdir(exist_ok=True)
    ledger = sd / "progress.md"
    ledger.write_text("- Hold T4: waits for ssh\n", encoding="utf-8")
    assert nt.main(["--plan", str(plan), "--committed", "T1,T2"]) == 0
    cap = capsys.readouterr()
    assert "held=T4 waits for ssh" in cap.err and "under package review" not in cap.err
    assert "T4" not in cap.out
    ledger.write_text("", encoding="utf-8")
    assert nt.main(["--plan", str(plan), "--committed", "T1,T2"]) == 0
    cap = capsys.readouterr()
    assert "held=T4 shares tools/maxapp with T2 under package review (W3)" in cap.err

def test_ledger_outside_run_folder(tmp_path):  # F-T2-2
    plan, sd = setup_review_held_1608(tmp_path)
    git_review_held_1608(tmp_path, "init")
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "maxapp").write_text("v1", encoding="utf-8")
    git_review_held_1608(tmp_path, "add", "-A")
    git_review_held_1608(tmp_path, "commit", "-m", "v1", date="@1000000000 +0000")
    v1 = git_review_held_1608(tmp_path, "rev-parse", "HEAD")
    (tmp_path / "tools" / "maxapp").write_text("v2", encoding="utf-8")
    git_review_held_1608(tmp_path, "add", "-A")
    git_review_held_1608(tmp_path, "commit", "-m", "v2", date="@1000000100 +0000")
    v2 = git_review_held_1608(tmp_path, "rev-parse", "HEAD")
    sd.mkdir(exist_ok=True)
    (sd / "progress.md").write_text(f"- commit T2 {v1} t2\n", encoding="utf-8")
    other = tmp_path / "other-ledger.md"
    other.write_text(f"- commit T2 {v2} t2\n", encoding="utf-8")
    (tmp_path / "tools" / "maxapp").write_text("v2", encoding="utf-8")
    reported(sd, ["tools/maxapp"])
    assert set(nt.review_held(plan, sd, ("T1", "T2"))) == {"T4"}  # run-folder ledger: v1 differs from the tree
    assert nt.review_held(plan, sd, ("T1", "T2"), ledger=other) == {}

def test_remote_reviewer_holds_sharer(tmp_path):  # F-T2-3
    plan, sd = setup_review_held_1608(tmp_path)
    fleet_review_held_1608(sd, {"W3": reviewer(machine="mxn", state_dir=str(sd / "remote" / "W3"))})
    assert held(plan, sd) == {"T4": BUSY}
    fleet_review_held_1608(sd, {"W3": reviewer(machine="mxn", state_dir=str(tmp_path / "other" / "remote" / "W3"))})
    assert held(plan, sd) == {}

def test_stopping_reviewer_holds_sharer(tmp_path):  # F-T2-4
    plan, sd = setup_review_held_1608(tmp_path)
    fleet_review_held_1608(sd, {"W3": reviewer("stopping")})
    assert held(plan, sd) == {"T4": BUSY}

def test_directory_and_glob_owns_share(tmp_path):  # F-T2-5
    for owns_t2, owns_t4, shared in (("src/", "src/a.py", "src/a.py"), ("src/*.py", "src/a.py", "src/a.py"), ("src/a.py", "src/", "src/")):
        d = tmp_path / owns_t2.replace("/", "_").replace("*", "S")
        d.mkdir()
        plan, sd = setup_review_held_1608(d, tasks=[{"id": "T1", "owns": "x.py"}, {"id": "T2", "owns": owns_t2}, {"id": "T4", "owns": owns_t4}])
        fleet_review_held_1608(sd, {"W3": reviewer()})
        assert held(plan, sd) == {"T4": BUSY.replace("tools/maxapp", shared)}, (owns_t2, owns_t4)

def test_share_lines_directory_owns(tmp_path):  # F-T2-5
    plan = make_plan(tmp_path, [{"id": "T1", "owns": "src/"}, {"id": "T2", "owns": "src/a.py"}])
    out = dp.share_lines([("T2", "agent=a tier=sonnet")], nt.parse_plan(plan), ["T1"])
    assert len(out) == 1 and out[0].startswith("shares=T2 T1 src/a.py: review T1 together with T2 once T2 commits")

def test_share_lines_transitive_group(tmp_path):  # F-T1-1
    tasks = [{"id": "T2", "owns": "a.py"}, {"id": "T4", "owns": "a.py, b.py"}, {"id": "T5", "owns": "b.py"}]
    plan = make_plan(tmp_path, tasks)
    out = dp.share_lines([("T4", "agent=a tier=sonnet")], nt.parse_plan(plan), ["T2"])
    assert len(out) == 1
    assert out[0].startswith("shares=T4 T2 a.py: review T2 together with T4, T5 once T4, T5 commit, not while they run; ")

def repo_with(tmp_path, files, date="@1000000000 +0000"):  # a git repo whose first commit holds `files` {path: text}
    git_review_held_1608(tmp_path, "init")
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    git_review_held_1608(tmp_path, "add", "-A")
    git_review_held_1608(tmp_path, "commit", "-m", "base", date=date)
    return git_review_held_1608(tmp_path, "rev-parse", "HEAD")

def stamp(path, seconds):
    os.utime(path, (seconds, seconds))

def test_reported_file_absent_from_checkpoint_holds(tmp_path):  # F-T2-8: a file the reviewer created is untracked
    plan, sd = setup_review_held_1608(tmp_path)
    sha = repo_with(tmp_path, {"README": "x"})
    (sd).mkdir(exist_ok=True)
    (sd / "progress.md").write_text(f"- commit T2 {sha} t2\n", encoding="utf-8")
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "maxapp").write_text("new", encoding="utf-8")  # untracked in the real index
    reported(sd, ["tools/maxapp"])
    assert set(held(plan, sd)) == {"T4"}

def test_reported_untracked_file_equal_to_checkpoint_lifts(tmp_path):  # F-T2-8
    plan, sd = setup_review_held_1608(tmp_path)
    sha = repo_with(tmp_path, {"tools/maxapp": "v1"})
    git_review_held_1608(tmp_path, "rm", "--cached", "-q", "tools/maxapp")  # in the checkpoint, not in the real index
    sd.mkdir(exist_ok=True)
    (sd / "progress.md").write_text(f"- commit T2 {sha} t2\n", encoding="utf-8")
    reported(sd, ["tools/maxapp"])
    assert held(plan, sd) == {}
    (tmp_path / "tools" / "maxapp").write_text("v2", encoding="utf-8")
    assert set(held(plan, sd)) == {"T4"}

def test_checkpoint_after_send_before_report_keeps_hold(tmp_path):  # F-T2-8: the time shortcut reads the report's mtime
    plan, sd = setup_review_held_1608(tmp_path)
    sha = repo_with(tmp_path, {"tools/maxapp": "v1"}, date="@1000000300 +0000")
    sd.mkdir(exist_ok=True)
    (sd / "progress.md").write_text(f"- commit T2 {sha} t2\n", encoding="utf-8")
    (tmp_path / "tools" / "maxapp").write_text("v2", encoding="utf-8")  # the reviewer's fix, uncommitted
    reported(sd, ["tools/maxapp"], sent=1000000200000)  # checkpoint is newer than sent, older than the report
    stamp(sd / "fleet" / "reports" / "review-T2.json", 1000000500)
    assert set(held(plan, sd)) == {"T4"}
    stamp(sd / "fleet" / "reports" / "review-T2.json", 1000000300)  # checkpoint made at or after the report
    assert held(plan, sd) == {}

def test_relative_pool_path_keeps_absolute_report_path_held(tmp_path):  # F-T2-9
    plan, sd = setup_review_held_1608(tmp_path)
    sha = repo_with(tmp_path, {"tools/maxapp": "v1", "src/d.py": "d"})
    sd.mkdir(exist_ok=True)
    (sd / "pool.json").write_text(json.dumps({"agents": []}), encoding="utf-8")
    (sd / "progress.md").write_text(f"- commit T1 {sha} t1\n- commit T2 {sha} t2\n", encoding="utf-8")
    (tmp_path / "tools" / "maxapp").write_text("v2", encoding="utf-8")
    reported(sd, [str((tmp_path / "tools" / "maxapp").resolve())])
    r = run_slim_prime(DISPATCH, "--plan", plan, "--pool", ".superlite/pool.json", cwd=tmp_path)
    assert r.returncode == 0, r.both
    assert "held=T4 shares tools/maxapp with T2 under package review (W3 reported" in r.err
    assert "T4" not in [t for ln in r.out.splitlines() if ln.strip() for t in ln.split()[0].split(",")]

def test_file_committed_by_one_owner_lifts_the_other(tmp_path):  # F-T2-10
    tasks = [{"id": "T1", "owns": "src/f.py"}, {"id": "T2", "owns": "src/f.py, tools/maxapp"}, {"id": "T4", "owns": "tools/maxapp"}]
    plan, sd = setup_review_held_1608(tmp_path, tasks=tasks)
    sha1 = repo_with(tmp_path, {"src/f.py": "v1", "tools/maxapp": "m"})
    (tmp_path / "src" / "f.py").write_text("v2", encoding="utf-8")
    git_review_held_1608(tmp_path, "add", "-A")
    git_review_held_1608(tmp_path, "commit", "-m", "fix", date="@1000000900 +0000")
    sha2 = git_review_held_1608(tmp_path, "rev-parse", "HEAD")
    sd.mkdir(exist_ok=True)
    (sd / "progress.md").write_text(f"- commit T2 {sha1} t2\n- commit T1 {sha2} t1\n", encoding="utf-8")
    reported(sd, ["src/f.py"], review=("T1", "T2"))
    stamp(sd / "fleet" / "reports" / "review-T2.json", 1000000500)  # T1's checkpoint is after it, T2's before
    assert held(plan, sd) == {}  # T2's sharer T4 stays free: the tree holds T1's committed fix
    ledger = sd / "progress.md"
    ledger.write_text(f"- commit T2 {sha1} t2\n- commit T1 {sha1} t1\n", encoding="utf-8")  # no owner has a checkpoint after the report
    assert set(held(plan, sd)) == {"T4"}

def dispatch_cli(tmp_path, tasks, edges, ledger, wave0=None):
    plan = make_plan(tmp_path, tasks, edges=edges)
    sd = tmp_path / ".superlite"
    sd.mkdir(exist_ok=True)
    (sd / "pool.json").write_text(json.dumps({"agents": []}), encoding="utf-8")
    (sd / "progress.md").write_text(ledger, encoding="utf-8")
    if wave0 is not None:
        (sd / "briefs").mkdir()
        (sd / "briefs" / "wave0.json").write_text(json.dumps(wave0), encoding="utf-8")
    r = run_slim_prime(DISPATCH, "--plan", plan, "--pool", sd / "pool.json", "--ledger", sd / "progress.md", cwd=tmp_path)
    assert r.returncode == 0, r.both
    return r

def test_shares_line_leaves_ledger_held_member_out(tmp_path):  # F-T2-6
    tasks = [{"id": "T2", "owns": "a.py"}, {"id": "T4", "owns": "a.py, b.py"}, {"id": "T5", "owns": "b.py"}]
    r = dispatch_cli(tmp_path, tasks, [("T2", "T4")], "- commit T2 bbbbbbb t2\n- Hold T5: x\n")
    lines = [ln for ln in r.err.splitlines() if ln.startswith("shares=")]
    assert len(lines) == 1 and lines[0].startswith("shares=T4 T2 a.py: review T2 together with T4 once T4 commits, not while T4 runs; "), r.err
    out = dp.share_lines([("T4", "agent=a tier=sonnet")], nt.parse_plan(tmp_path / "plan.md"), ["T2"], held={"T5": "x"})
    assert out == lines

def test_shares_line_for_plan_wave0_task_not_synthesized_t0(tmp_path):  # F-T2-7
    tasks = [{"id": "T1", "owns": "src/a.py"}, {"id": "T3", "owns": "src/a.py, pyproject.toml"}]
    w0 = {"id": "T3", "synthetic": False, "owns": ["src/a.py", "pyproject.toml"], "stubs": [], "wait": []}
    r = dispatch_cli(tmp_path, tasks, [], "- commit T1 aaaaaaa t1\n", wave0=w0)
    assert r.out.startswith("T3 wave0 "), r.both
    assert "shares=T3 T1 src/a.py" in r.err
    (tmp_path / "x").mkdir()
    r = dispatch_cli(tmp_path / "x", tasks[:1], [], "- commit T1 aaaaaaa t1\n", wave0={"id": "T0", "synthetic": True, "owns": ["src/a.py"], "stubs": [], "wait": []})
    assert r.out.startswith("T0 wave0 ") and "shares=" not in r.err, r.both


# ---- test_review_plan_doc_851
# #851: review-plan.md allows one `## Key code changes` section (1 to 4 snippets of at most 15 lines), and its own example passes review-plan lint.
ROOT_review_plan_doc_851 = Path(__file__).resolve().parents[2]

DOC = ROOT_review_plan_doc_851 / "skills" / "writing-plans" / "review-plan.md"

def doc():
    return DOC.read_text(encoding="utf-8")

def example():
    m = re.search(r"^````markdown\n(.*?)^````$", doc(), re.S | re.M)
    assert m, "review-plan.md lost its ````markdown example"
    return m.group(1)

def test_required_sections_name_key_code_changes_with_caps():
    text = doc()
    item = re.search(r"^5\. `## Key code changes`.*$", text, re.M)
    assert item, "no item 5 `## Key code changes` in Required sections"
    assert "1 to 4" in item.group(0) and "15 lines" in item.group(0)
    assert text.index("`## How it fits together`") < item.start() < text.index("`## How it gets built`")

def test_do_not_list_keeps_code_out_elsewhere():
    rule = next(l for l in doc().splitlines() if l.startswith("- No ") and "taskgraph" in l)
    assert rule.startswith("- No code outside `## Key code changes`"), rule

def test_step_one_names_the_lint_command():
    assert "run `sl plan_tools lint --plan <path>`" in doc()

def test_example_has_a_snippet_and_passes_review_lint(tmp_path):
    ex = example()
    assert "## Key code changes" in ex and "```python" in ex
    p = tmp_path / "2026-11-15-word-counter.review.md"
    p.write_text(ex, encoding="utf-8")
    r = subprocess.run([sys.executable, str(ENTRY), "plan_tools", "lint", "--plan", str(p)],
                       capture_output=True, text=True, cwd=tmp_path)
    assert r.returncode == 0 and r.stdout.strip().splitlines()[-1] == "lint: ok", r.stdout + r.stderr

def test_tools_doc_names_review_lint():
    tools = (ROOT_review_plan_doc_851 / "docs" / "tools.md").read_text(encoding="utf-8")
    row = next(l for l in tools.splitlines() if l.startswith("| `plan_tools` |"))
    assert ".review.md" in row and "Key code changes" in row and "ISSUE: REVIEW:" in row


# ---- test_reviewer_scope_b59
# The package reviewer reports an out-of-scope fix as an open finding instead of applying it (#385).
REVIEWER_reviewer_scope_b59 = Path(__file__).resolve().parents[2] / "agents" / "package-reviewer.md"

FIX = ("- Fix every finding you report, including findings the coordinator sends you later, and add a regression test "
       "per fix that fails before the fix (a red run; a test written together with its fix has none), except for a "
       "doc- or comment-only fix, which needs no test. Log each with `resolution`. No finding stays open unless you "
       "cannot verify it or its fix is out of scope.")

SCOPE = ("- Out of scope: change only the files in scope and their regression tests (in `tests/regression/` or an "
         "in-scope test file). A fix that needs another file, a new dependency (a package manifest, lockfile or build "
         "target entry) or a wider allowlist, exemption or threshold in a test, lint or config file is never applied: "
         "leave the code as it is, list the finding under open with `out of scope: <what the fix needs>`, and log it "
         "`--resolution open`.")

REPORT_reviewer_scope_b59 = ("Report in at most 300 words: findings fixed or open (`file:line — problem — fix`; an out-of-scope fix is "
          "open, never fixed), tests added (each with its red run's summary line), probes run, and a final "
          "`Status: DONE | DONE_WITH_CONCERNS | BLOCKED`. No file contents or logs.")

def lines_reviewer_scope_b59():
    return REVIEWER_reviewer_scope_b59.read_text(encoding="utf-8").splitlines()

def test_scope_rule_follows_the_fix_rule():
    ls = lines_reviewer_scope_b59()
    assert ls.count(FIX) == 1 and ls.count(SCOPE) == 1
    assert ls.index(SCOPE) == ls.index(FIX) + 1
    assert not any(ln.startswith("- Fix every finding") and "add a regression test per fix. Log" in ln for ln in ls)

def test_report_keeps_out_of_scope_fixes_open():
    ls = lines_reviewer_scope_b59()
    assert ls.count(REPORT_reviewer_scope_b59) == 1
    assert sum(ln.startswith("Report in at most 300 words:") for ln in ls) == 1


# ---- test_reviewer_scratch_1458
# B458: the package reviewer keeps its scratch out of the shared tree (#1458).
AGENT_reviewer_scratch_1458 = Path(__file__).resolve().parents[2] / "agents" / "package-reviewer.md"

SCRATCH_LINE = (
    "- Scratch: every scratch file or folder you make besides a mutation tree "
    "(a copied manifest or lockfile, a virtualenv, a script, a log) goes under "
    "`.superlite/scratch/<NAME>/` in `Root:` (NAME as for `--worker`; `.superlite/` never "
    "shows in `git status`), never elsewhere in the shared tree: the checker refuses its "
    "command checks while `git status` lists an untracked path. A command that needs the "
    "run's start tree runs through `<abs sl> worktree scratch -- COMMAND`; one that needs "
    "the reviewed checkpoint, in a `mutate start` tree (the `Mutation checks:` rule). Remove "
    "your scratch folder and any mutation tree (`mutate end`) before you report; then "
    "`git status --porcelain --untracked-files=all` lists no untracked path you made except "
    "your new regression tests: name each one you could not remove on a "
    "`shared tree: left <path>` report line and end with status DONE_WITH_CONCERNS."
)

def lines_reviewer_scratch_1458():
    return AGENT_reviewer_scratch_1458.read_text(encoding="utf-8").splitlines()

def scratch_line():
    found = [line for line in lines_reviewer_scratch_1458() if line.startswith("- Scratch:")]
    assert len(found) == 1
    return found[0]

def test_scratch_rule_text():
    assert lines_reviewer_scratch_1458().count(SCRATCH_LINE) == 1

def test_scratch_rule_after_red_runs():
    all_lines = lines_reviewer_scratch_1458()
    red = [i for i, line in enumerate(all_lines) if line.startswith("- A `Red runs (task reports):`")]
    assert len(red) == 1
    assert all_lines.index(scratch_line()) == red[0] + 1

def test_scratch_rule_names_place_and_check():
    line = scratch_line()
    for text in (
        ".superlite/scratch/<NAME>/",
        "worktree scratch -- COMMAND",
        "before you report",
        "git status --porcelain --untracked-files=all",
        "shared tree: left <path>",
    ):
        assert text in line
    assert not any("rev-scratch" in each for each in lines_reviewer_scratch_1458())


# ---- test_plan_edges_probe_stack_491_496 (helpers only)
def task_plan_edges_probe_stack_491_496(tid, owns, produces=None, consumes=None, eg=(), probe=None):
    lines = [f"### {tid} task {tid.lower()} · Complexity 3 · Est. context 30k",
             f"**Owns:** {owns}", "**Components:** 1", "**LOC owned:** 100", "**Tests:** fast"]
    if produces:
        lines.append(f"**Produces:** {produces}")
    lines += [f"e.g. {x}" for x in eg]
    if consumes:
        lines.append(f"**Consumes:** {consumes}")
    if probe:
        lines.append(f"**Probe entry:** {probe}")
    return "\n".join(lines) + "\n\n"

def plan_plan_edges_probe_stack_491_496(tmp_path, tasks, edges=(), stack="Python", header="", after="", name="plan.md"):
    head = (f"# Plan\n**Goal:** x.\n**Tech stack:** {stack}\n" + header + "\n```mermaid\n%% taskgraph\nflowchart LR\n"
            + "".join(f"  {a}\n" for a in edges) + "```\n\n" + after)
    p = tmp_path / name
    p.write_text(head + "".join(tasks), encoding="utf-8")
    return p

def lint_plan_edges_probe_stack_491_496(p, *extra):
    return run_slim_prime("plan_tools", "lint", "--plan", p, *extra).out


# ---- test_serve_args_static_891
# #891: serve= arguments pt_review is certain to refuse fail plan lint, with the runtime's reasons.
TAIL_serve_args_static_891 = "write literals, names of pkg.server and calls of the project's own code"

STD = "{0} is imported from the standard library ({1}), not the project's own code"

@pytest.mark.parametrize("src, want", [
    ("Workbook(), port=0", None),
    ("1, 'a', [1, 2], {'k': (1,)}, *ARGS, **KW", None),
    ("cfg.Settings(debug=True)", None),
    ("lambda: 1", "Lambda"),
    ("x[0]", "Subscript"),
    ("f()()", "callee Call"),
    ("a + b", "BinOp"),
    ("{**d}", "dict ** entry"),
    ("__import__('os')", "name '__import__'"),
    ("obj.__class__", "attribute '__class__'"),
    ("f'x{y}'", "JoinedStr"),
    ("-1, 2.5", None),
])
def test_static_shapes(src, want):
    assert pt_review.serve_args_problem("pkg.server.create_server", src) == want

def test_static_shapes_parse_error():
    assert pt_review.serve_args_problem("pkg.server.create_server", "1, (")

def test_static_module_names(tmp_path):
    mod = tmp_path / "server.py"
    mod.write_text("from pathlib import Path\nfrom pkg.model import Workbook\nimport os\nDEFAULT = 3\n"
                   "def create_server(wb, port=0):\n    pass\n", encoding="utf-8")
    prob = lambda src, m=mod: pt_review.serve_args_problem("pkg.server.create_server", src, m)  # noqa: E731
    assert prob("Path('x')") == STD.format("Path", "pathlib")
    assert prob("os.getcwd()") == STD.format("os", "os")
    assert prob("Workbook()") is None
    assert prob("DEFAULT") is None
    assert prob("dict(a=1)") == "name 'dict'"
    assert prob("Missing()") == "name 'Missing'"
    assert prob("requests.get('u')") == "name 'requests'"
    star = tmp_path / "star.py"
    star.write_text("from x import *\n", encoding="utf-8")
    assert prob("Missing()", star) is None
    assert prob("Missing()", tmp_path / "none.py") is None
    assert prob("lambda: 1", tmp_path / "none.py") == "Lambda"

def serve_plan(tmp_path, entry):
    return plan_plan_edges_probe_stack_491_496(tmp_path, [task_plan_edges_probe_stack_491_496("T1", "pkg/server.py, pkg/__init__.py, tests/test_server.py", probe=f"serve={entry}")])

def test_lint_probe_serve_args(tmp_path):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "server.py").write_text("from pathlib import Path\nfrom pkg.model import Workbook\n"
                                   "def create_server(wb=None, port=0):\n    pass\n", encoding="utf-8")
    entry = 'pkg.server.create_server(Path("x"))'
    out = lint_plan_edges_probe_stack_491_496(serve_plan(tmp_path, entry))
    assert f"PROBE: serve={entry} arguments: {STD.format('Path', 'pathlib')}; {TAIL_serve_args_static_891}" in out
    assert "PROBE: serve=pkg.server.create_server(Workbook())" not in lint_plan_edges_probe_stack_491_496(serve_plan(tmp_path, "pkg.server.create_server(Workbook())"))
    assert "arguments:" not in lint_plan_edges_probe_stack_491_496(serve_plan(tmp_path, "pkg.server.create_server"))
    other = tmp_path / "other"
    other.mkdir()
    out = lint_plan_edges_probe_stack_491_496(serve_plan(other, "pkg.server.create_server(lambda: 1)"))
    assert f"PROBE: serve=pkg.server.create_server(lambda: 1) arguments: Lambda; {TAIL_serve_args_static_891}" in out
