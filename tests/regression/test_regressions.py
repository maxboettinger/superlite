"""Behaviour that once broke, one section per fix."""
from __future__ import annotations

import ast
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
import types
from pathlib import Path

import pytest

from backlog_fixtures import APPROVED, Q, batch as mk
from bench.guard_replay.eval import corpus
from helpers import ROOT, SCRIPTS, destinations as d598, make_plan, run, state_probes as fp
from helpers.backlog import (
    b,
    b1,
    backlog_run_bk as bk,
    backlog_run_bk as run_bk,
    bk as cli_bk,
    cli,
    get,
    load,
    locked,
    put,
    run as run_backlog,
    run as run_cmd,
    running,
    sh,
    ship,
)
from helpers.fleet import REAL, fleet as fleet_fleet, world
from helpers.hooks import BASH, HOOK, fleet, guard, run_hook, sd
from helpers.run_scripts import write
from helpers.runner import (
    FAST,
    RUN_TESTS_RECORD_RUN_TESTS as RUN_TESTS,
    project,
    read,
    rec,
    ref,
    run_tests_env_args_run as run_run,
    setup,
    summary,
)
from helpers.workflow import (
    big,
    commit,
    final_review_check_metrics as metrics,
    final_review_check_run as run_fleet,
    log_text,
    repo,
    setup as setup_final,
)
from hook_cmd import hook_argv
from superlite.backends import herdr as hc
from superlite.backlog import base as _backlog_base, brief as bb, cli as bl, ship as bsh, state as bs
from superlite.core import machine_load, state
from superlite.feedback import cli as feedback
from superlite.fleet import io as fio, layer as fl, report as fr_fleet, roles as fleet_roles, roles as fr, state as fs
from superlite.gitops import run_archive, ship_lock, ship_lock as sl
from superlite.guard import files as guard_files
from superlite.guard.judge import judge
from superlite.orchestrator import routing
from superlite.workflow import findings, finish, run_tests as rt, run_tests
from helpers import ENTRY  # noqa: E402 | runs one packaged tool: [python, ENTRY, <tool>]
from superlite.hooks import state as hook_state


# --- from test_state_hook_order.py ----------------------------------------------------------------------------
# #178 (T6 concern): `hooks/superlite-state.sh` resolves the run folder in the same order as `state.resolve()`: the cwd's
# linked worktree run (a run marker in its .superlite) before the session's binding, so hooks and `sl` write to one run.
# #1229: the hooks also ignore SUPERLITE_STATE_DIR and a binding that lead into another project than the cwd's.

HERE = Path(__file__).resolve().parent

HOOK_STATE = SCRIPTS.parents[2] / "hooks" / "superlite-state.sh"
GUARD = hook_argv("block-coordinator-edits")
_GIT_BASH = r"C:\Program Files\Git\bin\bash.exe"
BASH_STATE = _GIT_BASH if os.name == "nt" and os.path.exists(_GIT_BASH) else shutil.which("bash")
SID = "hook-order-1"
SNIPPET = r'''input="$1"; . "$2"; superlite_state; printf '%s' "$SL_SD"'''
# a `cd` call (the resolved-path subshell) leaves a line on stderr, through fd 3: the hook runs it under `2>/dev/null`
ENV_SNIPPET = (r'''exec 3>&2; cd() { echo "cd $*" >&3; builtin cd "$@"; }; input="$1"; . "$2"; superlite_state; '''
               r'''printf '%s|%s' "$SL_SD" "$SL_ENV"''')


def world_state(tmp_path):
    main = tmp_path / "main"
    (main / ".git").mkdir(parents=True)
    wa = main / ".claude" / "worktrees" / "wa"
    (wa / "src").mkdir(parents=True)
    (wa / ".git").write_text(f"gitdir: {main}/.git/worktrees/wa\n", encoding="utf-8")
    other = tmp_path / "other"
    (other / ".superlite").mkdir(parents=True)
    return main, wa, other


def both(monkeypatch, tmp_path, cwd, bound_to):
    home = tmp_path / "home"
    (home / "sessions").mkdir(parents=True)
    if bound_to is not None:
        (home / "sessions" / SID).write_text(f"{bound_to}\n", encoding="utf-8")
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    monkeypatch.setenv("SUPERLITE_SESSION_ID", SID)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)
    monkeypatch.chdir(cwd)
    py = state._abs(state.resolve(strict=False))
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(cwd))
    r = subprocess.run([BASH_STATE, "-c", SNIPPET, "_", json.dumps({"session_id": SID, "cwd": str(cwd)}), str(HOOK_STATE)],
                       capture_output=True, text=True, env=env, cwd=cwd)
    return Path(r.stdout) if r.stdout else None, py


@pytest.mark.parametrize("marker", ["stable.json", "prime.md", "pool.json"])
@pytest.mark.parametrize("sub", ["", "src"])
def test_worktree_run_beats_the_binding(tmp_path, monkeypatch, marker, sub):
    main, wa, other = world_state(tmp_path)
    (wa / ".superlite").mkdir()
    (wa / ".superlite" / marker).write_text("{}", encoding="utf-8")
    sh, py = both(monkeypatch, tmp_path, wa / sub, other / ".superlite")
    assert py == wa / ".superlite"
    assert sh == py


def test_worktree_without_a_marker_keeps_the_binding(tmp_path, monkeypatch):
    main, wa, other = world_state(tmp_path)
    (wa / ".superlite").mkdir()
    sh, py = both(monkeypatch, tmp_path, wa, other / ".superlite")
    assert py == other / ".superlite"
    assert sh == py
    with pytest.raises(state.Foreign):
        state.resolve()


def test_main_checkout_marker_does_not_beat_the_binding(tmp_path, monkeypatch):
    main, wa, other = world_state(tmp_path)
    (main / ".superlite").mkdir()
    (main / ".superlite" / "pool.json").write_text("{}", encoding="utf-8")
    sh, py = both(monkeypatch, tmp_path, main, other / ".superlite")
    assert py == other / ".superlite"
    assert sh == py


def test_no_binding_no_marker_uses_the_launch_folder(tmp_path, monkeypatch):
    main, wa, other = world_state(tmp_path)
    sh, py = both(monkeypatch, tmp_path, wa, None)
    assert py == wa / ".superlite"
    assert sh == py


def hooked(monkeypatch, cwd, home, env_sd=None, sid=None, launch=None, launch_var="CLAUDE_PROJECT_DIR"):
    """(SL_SD, SL_ENV, the hook's stderr, state.resolve()) for one cwd and environment; the hook runs without a PATH.
    `launch` is the session's launch folder, the cwd when None, set in `launch_var` (CLAUDE_PROJECT_DIR or
    SUPERLITE_PROJECT_DIR); launch_var=None leaves both unset."""
    monkeypatch.setattr(state, "_ENV_SAID", set())
    monkeypatch.chdir(cwd)
    monkeypatch.setenv("PWD", str(cwd))
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    for var in ("SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "SUPERLITE_STATE_DIR", "CLAUDE_PROJECT_DIR",
                "SUPERLITE_PROJECT_DIR"):
        monkeypatch.delenv(var, raising=False)
    if launch_var:
        monkeypatch.setenv(launch_var, str(cwd if launch is None else launch))
    if sid:
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", sid)
    if env_sd is not None:
        monkeypatch.setenv("SUPERLITE_STATE_DIR", str(env_sd))
    py = state._abs(state.resolve(strict=False))
    r = subprocess.run([BASH_STATE, "-c", ENV_SNIPPET, "_", json.dumps({"session_id": SID, "cwd": str(cwd)}), str(HOOK_STATE)],
                       capture_output=True, text=True, env=dict(os.environ, PATH=""), cwd=cwd, timeout=60)
    assert r.returncode == 0, r.stderr
    sd, env = r.stdout.split("|")
    return sd, env, r.stderr, py


def test_drive_letter_paths_compare_without_case():
    """_sl_same on pure strings: a drive-letter cwd ignores letter case (WindowsPath, as state.py), a POSIX one does not;
    the resolved (/c/...) paths of Git Bash follow SL_CWD; the caller's nocasematch setting stays."""
    script = r'''. "$1"
same() { _sl_same "$@"; printf '%s ' "$?"; shopt -q nocasematch && printf 'leaked '; }
same C:/Run C:/run C:/x/repos '' ''
same /Run /run /x/repos '' ''
same C:/a C:/b C:/x/repos C:/R/.git c:/r/.git
same C:/x/Repos/t C:/other C:/x/repos '' ''
SL_CWD=C:/Run; same /c/Run /c/run /c/x/repos '' ''
SL_CWD=/Run; same /Run /run /x/repos '' ''
shopt -s nocasematch; _sl_same C:/a C:/a '' '' ''; shopt -q nocasematch && printf kept'''
    r = subprocess.run([BASH_STATE, "-c", script, "_", str(HOOK_STATE)], capture_output=True, text=True, timeout=60)
    assert r.stdout == "0 1 0 0 0 1 kept", r.stderr


def _private(tmp_path):
    home = fp.checkout(tmp_path / "h") / "home"
    sd = home / "sessions" / f"{SID}.d" / ".superlite"
    sd.mkdir(parents=True)
    return fp.checkout(tmp_path / "c"), sd, home


@pytest.mark.parametrize("layout", [fp._same, fp._linked_outside, fp._external_repo_tree, fp._submodule,
                                    fp._remote_tree, fp._symlinked_run, fp._cwd_outside_git, fp._state_outside_git,
                                    fp._cwd_holds_sd, fp._own_symlinks_to_sd, fp._own_is_a_file,
                                    fp._own_is_home, _private])
def test_hook_keeps_the_env(tmp_path, monkeypatch, layout):
    cwd, sd, *home = layout(tmp_path)
    sh, env, err, py = hooked(monkeypatch, cwd, home[0] if home else tmp_path / "home", env_sd=sd)
    assert env == sh == str(sd)
    assert py == sd
    if layout is fp._symlinked_run:  # only paths that differ logically are resolved, in a subshell
        assert "cd -P" in err  # the positive control: the detector sees the spawn
    else:
        assert err == ""


def test_hook_ignores_the_env_for_a_probe_outside_git(tmp_path, monkeypatch):
    """A probe folder outside git with its own `.superlite`, the launch folder another one: state.py and the hook both
    ignore the variable and use the probe's folder (#1221, #1812)."""
    cwd, sd, run = fp._probe(tmp_path)
    sh, env, err, py = hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch=run)
    assert (sh, env, err) == (str(cwd / ".superlite"), "", "")
    assert py == cwd / ".superlite"


def test_hook_ignores_the_binding_for_a_probe_outside_git(tmp_path, monkeypatch):
    cwd, sd, run = fp._probe(tmp_path)
    home = tmp_path / "home"
    (home / "sessions").mkdir(parents=True)
    (home / "sessions" / SID).write_text(f"{sd}\n", encoding="utf-8")
    sh, env, err, py = hooked(monkeypatch, cwd, home, sid=SID, launch=run)
    assert (sh, env, err) == (str(cwd / ".superlite"), "", "")
    assert py == cwd / ".superlite"


def _sibling(tmp_path):
    run = fp.checkout(tmp_path / "run")
    return fp.checkout(tmp_path / "other"), fp.run_of(run), run


@pytest.mark.parametrize("layout", [_sibling, *fp.NESTED])
def test_hook_ignores_a_foreign_env(tmp_path, monkeypatch, layout):
    cwd, sd, _ = layout(tmp_path)
    sh, env, _, py = hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd)
    assert env == ""
    assert sh == str(cwd / ".superlite")
    assert py == cwd / ".superlite"


def test_hook_skips_a_foreign_binding(tmp_path, monkeypatch):
    run = fp.checkout(tmp_path / "run")
    sd = fp.run_of(run)
    n = fp.checkout(run / ".build" / "n")
    (run / "src").mkdir()
    home = tmp_path / "home"
    (home / "sessions").mkdir(parents=True)
    (home / "sessions" / SID).write_text(f"{sd}\n", encoding="utf-8")
    sh, env, _, py = hooked(monkeypatch, n, home, sid=SID)
    assert (sh, env) == (str(n / ".superlite"), "")
    assert py == n / ".superlite"
    sh, env, err, py = hooked(monkeypatch, run / "src", home, sid=SID)
    assert (sh, env, err) == (str(sd), "", "")
    assert py == sd


def test_guard_rule4_reads_the_worktree_fleet_when_the_env_is_ignored(tmp_path):
    y = fp.checkout(tmp_path / "y")
    (y / ".superlite").mkdir()
    w = fp.linked(y / ".claude" / "worktrees" / "w", y / ".git")
    (w / ".superlite").mkdir()
    (w / ".superlite" / "fleet.json").write_text('{"on": true}\n', encoding="utf-8")
    x = fp.run_of(fp.checkout(tmp_path / "x"))
    raw = json.dumps({"tool_name": "Agent", "cwd": str(w),
                      "tool_input": {"subagent_type": "superlite:implementer", "description": "x", "prompt": "x"}})
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("SUPERLITE_FLEET_") and k not in ("SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID")}
    env.update(CLAUDE_PROJECT_DIR=str(y), SUPERLITE_HOME=str(tmp_path / "home"))

    def guard(sd):
        return subprocess.run([BASH_STATE, *GUARD], input=raw, capture_output=True, text=True,
                              env=dict(env, SUPERLITE_STATE_DIR=str(sd)), cwd=w, timeout=60)

    r = guard(x)
    assert r.returncode == 2, r.stderr
    assert "fleet is on" in r.stderr and f"{w / '.superlite' / 'fleet.json'}" in r.stderr, r.stderr
    r = guard(y / ".superlite")
    assert r.returncode == 0, r.stderr


# --- from test_backlog_gh_intake.py ---------------------------------------------------------------------------

def _run(monkeypatch, tmp_path, assoc):
    seen, briefs = [], []
    rows = [{"number": n, "title": f"T{n}", "author": {"login": "x"}, "authorAssociation": a} for n, a in enumerate(assoc, 1)]
    def gh(args):
        seen.append(args)
        return {"nameWithOwner": "o/r", "visibility": "PUBLIC"} if args[:2] == ["repo", "view"] else rows
    def triage(sd, root, trusted, repo, tier, tmo, carry=None, cap=None):
        briefs.extend(t["number"] for t in trusted)
        return None, ["BLOCKED: stop"]
    (tmp_path / ".superlite").mkdir()
    monkeypatch.setattr(_backlog_base, "_root", lambda: tmp_path)
    monkeypatch.setattr(_backlog_base, "_gh", gh)
    monkeypatch.setattr(bl, "_triage", triage)
    bl.cmd_plan(types.SimpleNamespace(reset=False, tier=1, timeout_min=1))
    return seen, briefs


def test_issue_list_uses_rest_and_gate_holds(monkeypatch, tmp_path):
    seen, briefs = _run(monkeypatch, tmp_path, ["OWNER", "MEMBER", "COLLABORATOR", "NONE"])
    call = next(a for a in seen if a[0] in ("api", "issue"))
    assert call[0] == "api" and "--json" not in call
    assert not any("authorAssociation" in x and a[0] == "issue" for a in seen for x in a)
    assert briefs == [1, 2, 3]


def test_jq_maps_fields_and_drops_prs():
    assert "pull_request" in bl.ISSUES_JQ and "author_association" in bl.ISSUES_JQ


# --- from test_backlog_run_resume_and_worker.py ---------------------------------------------------------------
# F-T11-4 / F-T11-5: resume resets ship_runs; start and answer refuse inside a fleet worker.

def test_start_resume_resets_ship_runs(bk, capsys):
    put(bk, b("B1", ["a.py"], "parked", reason="x", ship_runs=5))
    assert run_backlog(capsys, "start", "B1")[0] == 0
    assert get(bk, "B1")["ship_runs"] == 0


def test_start_and_answer_refuse_in_a_fleet_worker(bk, capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W1")
    put(bk, b("B1", ["a.py"]))
    f = tmp_path / "a.json"
    f.write_text("{}")
    assert run_backlog(capsys, "start")[0] == 2 and not any(c[0] == "spawn" for c in bk.calls)
    assert run_backlog(capsys, "answer", "B1", "--file", str(f))[0] == 2
    assert get(bk, "B1")["state"] == "planned"


# --- from test_backlog_ship_blocked_park.py -------------------------------------------------------------------
# F-T12-1 / F-T12-2: BLOCKED exits 3 (docstring), and release --park leaves a state the runner's round can see.

def test_blocked_maxapp_outcomes_exit_3(sh, capsys):
    locked(sh, capsys)
    sh.replies = {"maxapp ship": (0, "shipped without a number\n")}
    rc, out = ship(capsys, "B1", "merge")
    assert rc == 3 and out.startswith("BLOCKED: maxapp ship gave no merged PR number")
    sh.replies = {"maxapp ship": (1, "boom\n")}
    rc, out = ship(capsys, "B1", "merge")
    assert rc == 3 and out.startswith("BLOCKED: maxapp ship failed")


def test_release_park_records_state_reason_and_time(sh, capsys):
    locked(sh, capsys)
    assert ship(capsys, "B1", "release", "--park", "conflict in a.py")[0] == 0
    b = b1(sh)
    assert (b["state"], b["reason"], b["parked_at"]) == ("parked", "conflict in a.py", 10_000)
    assert b["lead"] == "W1" and b["agent"]  # the runner still finds the lead to stop


# --- from test_backlog_status_join.py -------------------------------------------------------------------------

SCRIPTS_BACKLOG = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

def test_status_row_joins_issue_numbers_with_a_space():
    b = {"id": "B1", "issues": [1, 2], "files": [], "depends": [], "decisions": [], "state": "parked", "answers": {},
         "lead": None, "pr": None, "reason": "r"}
    d = {**bs.default(), "repo": "o/r", "batches": [b]}
    assert "B1 | #1 #2 | parked | - | - | r" in bs.status_lines(d)


# --- from test_brainstorming_bounded_approval_1510.py ---------------------------------------------------------
# #1510: the brainstorming Bounded step names the human orchestrator's review plan and typed approve.

ROOT_BRAINSTORMING = Path(__file__).resolve().parents[2]
SKILL = ROOT_BRAINSTORMING / "skills" / "brainstorming" / "SKILL.md"
REVIEW = ROOT_BRAINSTORMING / "skills" / "writing-plans" / "review-plan.md"


def _bounded() -> str:
    return next(l for l in SKILL.read_text(encoding="utf-8").splitlines() if l.startswith("**Bounded:**"))


def test_bounded_is_one_sequence():
    line = _bounded()
    assert line.startswith("**Bounded:** run `<skill-dir>/../subagent-driven-development/scripts/sl worktree ensure <topic>` and work in the folder it prints. AI orchestrator: present the design in chat. ")
    assert line.count("worktree ensure") == 1
    assert "Human orchestrator: once step 2's `set human` ran (the hook records no reply before it), write the one-page review plan there and ask as Architectural step 3 says, up to `approve --review`." in line
    assert "Then implement with `superlite:test-driven-development`; no machine plan." in line
    assert "stop until the user says yes" not in line


def test_approval_stops_are_scoped_to_the_human():
    text = SKILL.read_text(encoding="utf-8")
    assert "short design, one human approval." in text
    assert "| A human's approval is the gate. Present, then stop. |" in text
    assert "Bounded gets a short design and a yes" not in text


def test_review_plan_names_set_human_in_the_launch_checkout():
    lines = REVIEW.read_text(encoding="utf-8").splitlines()
    step2 = next(l for l in lines if l.startswith("2. "))
    assert step2.startswith("2. The hook records a typed reply only after `sl orchestrator set human` (brainstorming step 2 runs it in the launch checkout, before `worktree ensure`). Show it in plain text, not AskUserQuestion")
    assert "sl orchestrator status" not in step2


# --- from test_debug_flow_case_1676.py ------------------------------------------------------------------------
# #1676: the debug-flow eval case can run its failing test under plain python3, the command its prompt names.

CASE = ROOT_BRAINSTORMING / "evals/debug-flow"


def frontmatter_value(path: Path, key: str) -> str:
    for line in path.read_text().split("---")[1].splitlines():
        if line.startswith(f"{key}:"):
            return line.split(":", 1)[1].strip().strip("'")
    raise AssertionError(f"{key} not in {path}")


def test_scaffold_test_runs_red_then_green_under_python3(tmp_path):
    subprocess.run(["bash", str(CASE / "scaffold.sh")], cwd=tmp_path, check=True)
    test = tmp_path / "tests/test_core.py"
    assert "import pytest" not in test.read_text()
    red = subprocess.run([sys.executable, str(test)], cwd=tmp_path, capture_output=True, text=True)
    assert red.returncode != 0
    assert "AssertionError" in red.stderr
    (tmp_path / "src/calc/core.py").write_text(
        "def days_in_feb(year):\n"
        "    return 29 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 28\n")
    green = subprocess.run([sys.executable, str(test)], cwd=tmp_path, capture_output=True, text=True)
    assert green.returncode == 0, green.stderr


def test_prompt_names_a_command_the_eval_grant_allows():
    assert "`python3 tests/test_core.py`" in (CASE / "prompt.md").read_text()
    assert '"Bash(python3:*)"' in (ROOT_BRAINSTORMING / "scripts/evals.sh").read_text()


def test_tests_ran_grader_matches_the_prompt_command():
    pattern = re.compile(frontmatter_value(CASE / "graders/tests-ran.md", "input_match"))
    for command in ("python3 tests/test_core.py", "cd /tmp/x && python3 tests/test_core.py 2>&1 | tail -30",
                    "pytest tests/test_core.py", "sl run_tests --fast"):
        assert pattern.search(json.dumps({"command": command})), command
    for command in ("ls", "cat tests/test_core.py", "head -20 tests/test_core.py"):
        assert not pattern.search(json.dumps({"command": command})), command


# --- from test_experiment_main_guard_1360.py ------------------------------------------------------------------
# Importing a paid experiment script must not start its runs (#1360, #1474). Read as syntax only: an import could spend money.

EXPERIMENTS = Path(__file__).resolve().parents[2] / "bench" / "experiments"
SCRIPTS_EXPERIMENT = sorted(p.name for p in EXPERIMENTS.glob("*.py") if p.name != "common.py")  # common.py: the helpers the scripts import
PAID = frozenset({"run_claude", "ThreadPoolExecutor", "ProcessPoolExecutor", "subprocess"})
FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


def is_main_guard(node: ast.stmt) -> bool:
    return isinstance(node, ast.If) and not node.orelse and ast.unparse(node.test) == "__name__ == '__main__'"


def names(nodes: list[ast.stmt]) -> set[str]:
    return {x.id for n in nodes for x in ast.walk(n) if isinstance(x, ast.Name)}


def paid_names(body: list[ast.stmt]) -> set[str]:
    """PAID plus every function of the file that reaches one of them."""
    used = {n.name: names([n]) for n in body if isinstance(n, FUNCS)}
    paid = set(PAID)
    while True:
        more = {f for f, u in used.items() if f not in paid and u & paid}
        if not more:
            return paid
        paid |= more


def test_every_experiment_is_checked() -> None:
    assert {"e2_e6_cache.py", "e4_review.py", "e5_tiers.py", "e8_detail.py"} <= set(SCRIPTS_EXPERIMENT)


@pytest.mark.parametrize("name", SCRIPTS_EXPERIMENT)
def test_runs_start_only_under_the_main_guard(name: str) -> None:
    body = ast.parse((EXPERIMENTS / name).read_text(encoding="utf-8")).body
    paid = paid_names(body)
    guards = [n for n in body if is_main_guard(n)]
    top = [n for n in body if not isinstance(n, FUNCS) and not is_main_guard(n)]
    assert not names(top) & paid, f"{name} names {names(top) & paid} at import time"
    assert names(guards) & paid, f"{name}: the main guard starts no run"


# --- from test_final_review_b6_a.py ---------------------------------------------------------------------------
# Final review b6: a successful single-task commit prints only the SHA on stdout (the dropped foreign file goes to
# stderr and is logged as a workaround incident); the hook's worktree walk ends on a relative cwd.

def test_stdout_is_exactly_the_sha(tmp_path):
    repo = setup_final(tmp_path, baseline=[])
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "notes/x.txt", "mine\n")
    r = commit(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(r.stdout.strip().splitlines()) == 1 and len(r.stdout.strip()) >= 7
    assert "left uncommitted (outside every Owns): notes/x.txt" in r.stderr
    log = log_text(repo)
    assert len([ln for ln in log.splitlines() if "notes/x.txt" in ln and "workaround" in ln]) == 1


def test_relative_cwd_terminates(tmp_path):
    for cwd in ("relative", "a/b", "."):
        r = subprocess.run([BASH_STATE, "-c", SNIPPET, "x", '{"cwd":"%s"}' % cwd, str(HOOK_STATE)], cwd=tmp_path,
                           capture_output=True, text=True, timeout=20, env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)})
        assert r.returncode in (0, 1)


# --- from test_final_review_b6_b.py ---------------------------------------------------------------------------
# Final review b6: run_tests keeps task and no-result under SUPERLITE_SL; `incident hotspots` drops resolved locations.

SCRIPTS_FINAL = ROOT_BRAINSTORMING / "skills" / "subagent-driven-development" / "scripts"
FAKE_SL = ROOT_BRAINSTORMING / "tests" / "scripts" / "fixtures" / "run_plan" / "fake_sl"

RED = "def test_x():\n    assert 1 == 2\n"
GREEN = "def test_x():\n    assert 1 == 1\n"


HOST = ("SUPERLITE_STATE_DIR", "SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PROJECT_DIR", "SUPERLITE_PROJECT_DIR")


def rt_final(cwd, *args):  # the host session's run state stays out: its plan's T3 would pick the test command and state folder
    env = {k: v for k, v in os.environ.items() if k not in HOST and not k.startswith("SUPERLITE_FLEET_")}
    env["SUPERLITE_SL"] = str(FAKE_SL)
    return subprocess.run([sys.executable, str(ENTRY), "run_tests", *args], cwd=cwd, capture_output=True,
                          text=True, timeout=120, env=env)


def log(tmp_path):
    p = tmp_path / ".superlite" / "incidents.jsonl"
    return [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()] if p.exists() else []


def test_sl_mode_keeps_task_resolves_and_logs_no_result(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text(RED, encoding="utf-8")
    assert rt_final(tmp_path, "--fast", "tests/test_a.py", "--task", "T3").returncode == 1
    red = [e for e in log(tmp_path) if e.get("kind") == "test-failure"]
    assert len(red) == 1 and red[0]["task"] == "T3"
    (tmp_path / "tests" / "test_a.py").write_text(GREEN, encoding="utf-8")
    assert rt_final(tmp_path, "--fast", "tests/test_a.py", "--task", "T3").returncode == 0
    entries = log(tmp_path)
    assert len(entries) == 2 and entries[-1]["resolution"] == "fixed"
    (tmp_path / "tests" / "test_a.py").write_text("def test_x():\n    import os; os._exit(3)\n", encoding="utf-8")
    r = rt_final(tmp_path, "--fast", "tests/test_a.py", "--task", "T3")
    assert r.returncode == 2, r.stdout + r.stderr
    stops = [e for e in log(tmp_path) if e.get("kind") == "no-result"]
    assert len(stops) == 1 and stops[0]["task"] == "T3" and stops[0]["resolution"] == "open"


def hotspots(tmp_path, *extra):
    r = subprocess.run([sys.executable, str(ENTRY), "incident", "hotspots", "--log", str(tmp_path / "i.jsonl"), *extra],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return [json.loads(ln) for ln in r.stdout.splitlines() if ln.strip()]


def test_hotspots_drop_resolved_locations(tmp_path):
    def add(f, line, kind, res):
        cmd = [sys.executable, str(ENTRY), "incident", "add", "--file", f, "--line", str(line), "--context", "c",
               "--kind", kind, "--resolution", res, "--log", str(tmp_path / "i.jsonl")]
        assert subprocess.run(cmd, capture_output=True, text=True, timeout=60).returncode == 0
    add("a.py", 1, "test-failure", "open")
    add("a.py", 1, "test-failure", "fixed")  # a.py:1 closed
    add("b.py", 2, "test-failure", "open")
    add("b.py", 2, "test-failure", "open")  # still open, repeated
    add("c.py", 3, "verified", "open")  # verified entries stay listed
    got = hotspots(tmp_path)
    locs = [(e["file"], e["line"]) for e in got]
    assert ("a.py", 1) not in locs
    assert locs.count(("b.py", 2)) == 1 and ("c.py", 3) in locs


# --- from test_fleet_backlog_guard.py -------------------------------------------------------------------------
# F-T10-1: a fleet worker or lead cannot run sl backlog decide|answer|start|plan, however the command is spelled
# (env -u included): hooks/block-coordinator-edits judges it from the session's own environment.

def call(sd, cmd, tool="Bash", **env):
    e = {"SUPERLITE_FLEET_WORKER": "W2", "SUPERLITE_FLEET_ROLE": "lead", "SUPERLITE_STATE_DIR": str(sd), **env}
    return run_hook("block-coordinator-edits", json.dumps({"session_id": "s", "tool_name": tool, "tool_input": {"command": cmd}, "cwd": str(sd.parent)}), e, sd.parent)


@pytest.fixture
def sd_fleet(tmp_path):
    d = tmp_path / "proj" / ".superlite"
    d.mkdir(parents=True)
    return d


@pytest.mark.parametrize("cmd", [
    "env -u SUPERLITE_FLEET_WORKER sl backlog decide --file f",
    "env -u SUPERLITE_FLEET_WORKER -u SUPERLITE_FLEET_ROLE /abs/scripts/sl backlog answer --batch B1",
    "$SL backlog start B1", "${SL} backlog   plan --reset", 'bash -c "sl backlog decide --print"',
    "bash -c 'sl backlog start B2'", "python3 /x/scripts/backlog.py decide --file f", "sl 'backlog' \"decide\"",
    "sl back\\log decide", "sl\tbacklog\tdecide", "SL BACKLOG PLAN",
])
def test_lead_and_worker_cannot_run_the_main_session_subcommands(sd_fleet, cmd):
    for role in ("lead", "implementer"):
        r = call(sd_fleet, cmd, SUPERLITE_FLEET_ROLE=role)
        assert r.returncode == 2 and "main session" in r.stderr, (role, cmd, r.stderr)
    assert call(sd_fleet, cmd, tool="PowerShell").returncode == 2


@pytest.mark.parametrize("cmd", ["sl backlog status", "sl backlog wait", "sl backlog ship B1", "ls", "echo planning backlog", "sl backlog planner"])
def test_status_wait_ship_stay_allowed(sd_fleet, cmd):
    assert call(sd_fleet, cmd).returncode == 0


def test_the_main_session_is_not_judged(sd_fleet):
    r = call(sd_fleet, "sl backlog decide --file f", SUPERLITE_FLEET_WORKER="")
    assert r.returncode == 0


# --- from test_fleet_helper_dispatch_1325.py ------------------------------------------------------------------
# #1325: with fleet on, main's helpers go through sl fleet spawn; the skills say so before a blocked call.

BRAIN = (ROOT_BRAINSTORMING / "skills" / "brainstorming" / "SKILL.md").read_text(encoding="utf-8")
MAIN = (ROOT_BRAINSTORMING / "skills" / "subagent-driven-development" / "backlog-main.md").read_text(encoding="utf-8")
TOOLS = (ROOT_BRAINSTORMING / "skills" / "using-superlite" / "references" / "claude-code-tools.md").read_text(encoding="utf-8")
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
    assert ("Fact reads are code, research reports you did not commission, docs, web pages, other projects' ADRs, tool sources "
            "and skills you do not follow: read a few known files yourself; a broad sweep (many files, a search across a tree, "
            "web research, a search over many files that needs a second pass, Grep included) or a read with noisy output goes to the research agent.") in BRAIN
    assert ("Always read in main: the skills you follow, the AGENTS.md files, the notes their routing rows "
            "for this task lead to and your researchers' reports.") in BRAIN
    assert "more than 3" not in BRAIN  # #1948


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
    assert (ROOT_BRAINSTORMING / "skills" / "subagent-driven-development" / "fleet.md").is_file()


# --- from test_fleet_package_review.py ------------------------------------------------------------------------
# Package review batch 6 (fleet capacity and dispatch): regressions.

def test_pane_layout_with_a_null_size_is_a_herdr_error_not_a_type_error(monkeypatch):
    bad = {"layout": {"panes": [{"pane_id": "p1", "rect": {"height": None, "width": 10}}]}}
    monkeypatch.setattr(hc, "call", lambda argv: bad)
    with pytest.raises(hc.HerdrError):
        hc.pane_layout("p1")


def test_agent_names_stay_unique_and_valid(tmp_path):
    names = set()
    for parent in ("a", "b"):
        sd = tmp_path / parent / "proj" / ".superlite"
        sd.mkdir(parents=True)
        for wid in ("W1", "W12"):
            n = fs.agent_name(sd, wid, taken=names)
            assert re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", n) and n.endswith("-" + wid.lower())
            names.add(n)
    assert len(names) == 4
    long = tmp_path / ("x" * 60) / ".superlite"
    long.mkdir(parents=True)
    assert len(fs.agent_name(long, "W99")) <= 32


def test_place_never_splits_a_short_pane_and_opens_a_tab_at_four():
    p = lambda n, r: {"pane_id": n, "rows": r}
    assert fs.place([p("a", 39), p("b", 39)]) == ("tab", None)
    assert fs.place([p("a", 40), p("b", 20)]) == ("down", "a")
    assert fs.place([p(i, 60) for i in "abcd"]) == ("tab", None)


# --- from test_fleet_roles_final_a.py -------------------------------------------------------------------------

SC = Path(__file__).resolve().parents[1] / "scripts"

def ms(): return int((time.time() + 5) * 1000)
FR = "fleet:superlite:final-reviewer"

@pytest.mark.parametrize("rec", [
    {"ev": "launch", "type": FR, "t": 0},
    {"ev": "stop", "type": FR, "last": "NEEDS_CONTEXT"},
])
def test_fleet_gate_needs_a_verdict_stop(repo, rec):
    big(repo)
    metrics(repo, {**rec, "t": ms()})
    assert json.loads(run_fleet(repo).stdout)["decision"] == "block"

def test_fleet_gate_passes_on_verdict_stop(repo):
    big(repo)
    metrics(repo, {"ev": "stop", "type": FR, "t": ms(), "last": "Verdict: APPROVED"})
    assert run_fleet(repo).stdout == ""

def test_findings_root_is_the_git_root_with_state_dir_outside(tmp_path):
    root = (tmp_path / "repo").resolve()
    (root / ".git").mkdir(parents=True)
    sd = root / "sub" / ".superlite"
    (sd / "fleet" / "reports").mkdir(parents=True)
    plan = make_plan(root, [{"id": "T1", "owns": "src/a.py"}, {"id": "T2", "owns": "src/b.py"}])
    rp = sd / "fleet" / "reports" / "FR1.json"
    rp.write_text(json.dumps({"id": "W4", "label": "FR1", "findings": [{"file": str(root / "src" / "a.py"), "line": 1, "problem": "p", "fix": "x", "tier": 1, "quote": "code at 1"}]}))
    (root / "src").mkdir()
    (root / "src" / "a.py").write_text("code at 1\n")
    lines = findings.route(sd, plan, [str(rp)], "/sl/sl")
    assert lines and lines[0].endswith("files=src/a.py task=T1")

def test_layer_closes_the_pane_when_run_in_pane_fails(tmp_path, monkeypatch, capsys):
    root = tmp_path / "repo"
    sd = root / ".superlite"
    sd.mkdir(parents=True)
    (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {}, "next": 5}))
    (root / "scripts").mkdir()
    (root / "scripts" / "test_layers.py").write_text("#\n")
    monkeypatch.setattr(fl.panes, "choose_account", lambda *a: ("claude3", "/u/.c3", "claude3"), raising=False)
    def open_pane(sd_, wid, cwd, env, record):
        d = json.loads((sd / "fleet.json").read_text())
        d["workers"][wid] = {**record, "pane_id": "w6:p2"}
        (sd / "fleet.json").write_text(json.dumps(d))
        return "w6:p2"
    monkeypatch.setattr(fl.panes, "open_pane", open_pane, raising=False)
    closed = []
    def boom(p, c): raise hc.HerdrError("not_found", "gone")
    monkeypatch.setattr(fl, "hc", types.SimpleNamespace(run_in_pane=boom, close_pane=lambda p: closed.append(p)))
    with pytest.raises(SystemExit):
        fl.run(sd, "evals", root, env={"HOME": "/u"})
    assert closed == ["w6:p2"]


# --- from test_fleet_roles_final_b.py -------------------------------------------------------------------------

CFG = routing.load_cfg()
REFUSED_TOOLS = ["Edit", "Write", "NotebookEdit", "WebSearch", "WebFetch"]  # with no Output: line and no --web (#1252)


def _disallowed(argv):
    return argv[argv.index("--disallowedTools") + 1:]


def test_research_launch_disallows_every_writing_tool():
    for tier in (None, "sonnet"):
        argv = fr.launch("research", tier, CFG)["argv"]
        assert _disallowed(argv) == ["AskUserQuestion", *fr.GIT_DENY, *fr.RESEARCH_DENY] + REFUSED_TOOLS
        assert argv[argv.index("--permission-mode") + 1] == "dontAsk"
        assert "Bash" not in argv
        allowed = argv[argv.index("--allowedTools") + 1:argv.index("--disallowedTools")]
        assert [a for a in allowed if a.startswith("Bash")] == list(fr.RESEARCH_BASH)


def test_other_roles_keep_their_disallowed_tools():
    for role in ("implementer", "fixer", "package-reviewer", "final-reviewer"):
        assert _disallowed(fr.launch(role, None, CFG)["argv"]) == ["AskUserQuestion", *fr.GIT_DENY]


def test_researcher_agent_file_caps_the_session_tools():
    text = (ROOT / "agents" / "researcher.md").read_text(encoding="utf-8")
    tools = [l for l in text.split("---")[1].splitlines() if l.startswith("tools:")][0].split(":", 1)[1]
    assert [t.strip() for t in tools.split(",")] == ["Read", "Grep", "Glob", "Bash", "Write", "Edit", "WebSearch", "WebFetch"]
    assert "read-only commands" in text and "never retry it another way" in text


# --- from test_fleet_roles_review_a.py ------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["fixer-opus", "Superlite:Fixer-Opus", "final-reviewer", "implementer", "researcher"])
def test_guard_blocks_bare_and_cased_role_names(sd, name):
    fleet(sd)
    assert guard(sd, name).returncode == 2

@pytest.mark.parametrize("name", ["other:fixer-opus", "my-implementer", "Explore"])
def test_guard_lets_other_names_pass(sd, name):
    fleet(sd)
    assert guard(sd, name).returncode == 0

def test_findings_directory_and_glob_owns_are_owned(tmp_path):
    root = tmp_path / "repo"
    sd = root / ".superlite"
    sd.mkdir(parents=True)
    plan = make_plan(root, [{"id": "T1", "owns": "src/pkg/, tests/**/*.py"}, {"id": "T2", "owns": "src/z.py"}])
    rp = sd / "r.json"
    rp.write_text(json.dumps({"label": "FR1", "findings": [
        {"file": "src/pkg/a.py", "line": 1, "problem": "p", "fix": "x", "tier": 1, "quote": "code at 1"},
        {"file": "tests/u/test_a.py", "line": 2, "problem": "q", "fix": "x", "tier": 1, "quote": "code at 2"}]}))
    (root / "src" / "pkg").mkdir(parents=True)
    (root / "src" / "pkg" / "a.py").write_text("code at 1\n")
    (root / "tests" / "u").mkdir(parents=True)
    (root / "tests" / "u" / "test_a.py").write_text("\ncode at 2\n")
    lines = findings.route(sd, plan, [str(rp)], "/sl/sl")
    assert len(lines) == 1 and lines[0].endswith("task=T1")
    assert "--claim" not in (sd / "briefs" / "fix-F-T1-1.md").read_text()


# --- from test_fleet_roles_review_b.py ------------------------------------------------------------------------

class Shell:
    def __init__(self): self.calls = []
    def run_in_pane(self, pane, command): self.calls.append((pane, command)); return ""


def _layer_world(world, monkeypatch):
    (world.proj / "scripts").mkdir()
    (world.proj / "scripts" / "test_layers.py").write_text("# l\n")
    sh = Shell()
    monkeypatch.setattr(fl, "hc", sh)
    monkeypatch.setattr(fio.hc, "agent_states", lambda: {})
    return sh


@pytest.mark.skipif(REAL, reason="drives the in-process fake herdr")
def test_layer_runs_against_real_choose_account_and_open_pane(world, monkeypatch):
    """Seam T4 <- T3: the real (account, config_dir, shared) tuple and the real open_pane record/pane id."""
    fleet_fleet.main(["on"])
    sh = _layer_world(world, monkeypatch)
    r = fl.run(world.sd, "headless", world.proj, env={"HOME": "/u"})
    assert r["id"] == "W1" and r["account"] == "claude3" and r["pane_id"] == "w6:p1"
    w = json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]
    assert (w["role"], w["state"], w["pane_id"], w["account"]) == ("layer", "busy", "w6:p1", "claude3")
    assert sh.calls[0][0] == "w6:p1"
    env = next(c for c in world.fh.calls if c[0] == "create_workspace")[2]
    assert env["CLAUDE_CONFIG_DIR"] == "/u/.claude-account3" and "SUPERLITE_FLEET_WORKER" not in env


@pytest.mark.skipif(REAL, reason="drives the in-process fake herdr")
def test_wait_finishes_layer_and_stop_writes_state_before_closing_workspace(world, monkeypatch, capsys):
    """Seam T5 <- T4 and #192: the last worker stopped by wait clears workspace_id in fleet.json before close_workspace."""
    fleet_fleet.main(["on"])
    _layer_world(world, monkeypatch)
    fl.run(world.sd, "headless", world.proj, env={"HOME": "/u"})
    d = world.sd / "fleet" / "layers"
    (d / "W1-headless.log").write_text("headless: green\n")
    (d / "W1-headless.exit").write_text("0\n")
    seen = {}
    orig = world.fh.close_workspace
    def close(ws):
        seen["ws"] = json.loads((world.sd / "fleet.json").read_text()).get("workspace_id")
        orig(ws)
    world.fh.close_workspace = close
    capsys.readouterr()
    res = fio.wait(world.sd, None, 1000, poll_s=0)
    out = capsys.readouterr().out
    assert res[0]["status"] == "GREEN" and "W1 layer-headless GREEN exit=0" in out
    assert ("close_workspace", "w6") in world.fh.calls and seen["ws"] is None
    assert json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]["state"] == "stopped"


@pytest.mark.skipif(REAL, reason="drives the in-process fake herdr")
def test_reviewer_wait_line_and_stop_with_real_spawn(world, monkeypatch, capsys):
    """Seam T5 <- T2/T3: a spawned final-reviewer is one_turn; a json reply gives `Wn label STATUS findings=n json` and stops it."""
    fleet_fleet.main(["on"])
    fleet_fleet.spawn(world.sd, world.plan, None, world.proj, role="final-reviewer")
    text = ('Checked: x\n```json\n{"status": "CHANGES_REQUESTED", "files": [], "tests": "", "findings": [{"file": "a.py", "line": 3, '
            '"problem": "p", "fix": "f", "tier": 2}], "summary": "s"}\n```\n')
    tr = world.sd / "t.jsonl"
    tr.write_text(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}) + "\n")
    monkeypatch.setattr(fio.hc, "agent_states", lambda: {fleet_fleet.fs.agent_name(world.sd, "W1"): "idle"})
    fio._busy(world.sd, "W1", "final", 1)
    (world.sd / "metrics.jsonl").write_text(json.dumps({"ev": "stop", "agent_id": "W1", "t": 5, "transcript": str(tr)}) + "\n")
    capsys.readouterr()
    fio.wait(world.sd, None, 1000, poll_s=0)
    out = capsys.readouterr().out.strip()
    assert out == f"W1 final CHANGES_REQUESTED findings=1 {world.sd / 'fleet' / 'reports' / 'final.json'}"
    assert json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]["state"] == "stopped"


@pytest.mark.skipif(REAL, reason="drives the in-process fake herdr")
def test_json_fence_inside_a_summary_string_does_not_cut_the_block():
    """A summary quoting a fence must not make a valid report fall back to UNKNOWN."""
    body = json.dumps({"status": "DONE", "files": [], "tests": "", "findings": [], "summary": "ran ```x``` ok"})
    r = fr_fleet.parse("Status: DONE\n```json\n" + body + "\n```\n")
    assert r["valid"] and r["summary"] == "ran ```x``` ok"


# --- from test_full_lock_ancestor_holder_479.py ---------------------------------------------------------------
# #479 F-T1-4: a nested full run whose env lost SUPERLITE_FULL_SUITE_LOCK must not wait on a lock its own ancestor holds.

PARENT = r'''
import fcntl, json, os, subprocess, sys, time
p, script, proj = sys.argv[1:4]
os.makedirs(os.path.dirname(p), exist_ok=True)
fd = os.open(p, os.O_RDWR | os.O_CREAT, 0o600)
fcntl.flock(fd, fcntl.LOCK_EX)
os.ftruncate(fd, 0)
os.write(fd, json.dumps({"pid": os.getpid(), "root": "/outer", "task": None, "started": time.time()}).encode())
env = {k: v for k, v in os.environ.items() if k != "SUPERLITE_FULL_SUITE_LOCK"}
t0 = time.monotonic()
r = subprocess.run([sys.executable, script, "run_tests", "--full", "--lock-wait", "20"], cwd=proj, env=env, capture_output=True, text=True)
print(json.dumps({"rc": r.returncode, "err": r.stderr, "secs": time.monotonic() - t0}))
'''


@pytest.mark.skipif(os.name == "nt", reason="flock and ps are POSIX only")
def test_nested_full_run_skips_lock_held_by_ancestor(tmp_path):
    proj = tmp_path / "proj"
    (proj / ".superlite").mkdir(parents=True)
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps(
        {"language": "bash", "test": "echo 'Executed 1 tests, with 0 failures (0 unexpected) in 0.1 (0.1) seconds'"}), encoding="utf-8")
    home = tmp_path / "home"
    env = {**os.environ, "SUPERLITE_HOME": str(home)}
    env.pop("SUPERLITE_FULL_SUITE_LOCK", None)
    out = subprocess.run([sys.executable, "-c", PARENT, str(home / "locks" / "full-suite-shell.lock"), str(ENTRY), str(proj)],
                         env=env, capture_output=True, text=True, timeout=60)
    res = json.loads(out.stdout.strip().splitlines()[-1])
    assert res["secs"] < 15, res
    assert res["rc"] == 0, res
    assert "full-suite lock" not in res["err"], res


@pytest.mark.skipif(os.name == "nt", reason="flock and ps are POSIX only")
def test_is_ancestor():
    assert run_tests.is_ancestor(os.getppid()) is True
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    assert run_tests.is_ancestor(child.pid) is False


# --- from test_full_suite_isolation.py ------------------------------------------------------------------------
# Full-suite isolation: tests/regression modules import helpers before pytest loads tests/scripts/conftest.py,
# so its ENV snapshot must already be free of the host session's vars; else commit_task in a tmp repo writes the host run's
# ledger and reads its stable.json baseline (25 full-suite-only failures in batch 6).

SCRIPTS_TESTS = Path(__file__).resolve().parents[1] / "scripts"

PROBE = """
import json, sys
sys.path[:0] = [sys.argv[1], sys.argv[1] + "/.."]  # tests/scripts, and tests for the helpers package
from helpers.run_scripts import ENV
from _fixtures import HOST_VARS
print(json.dumps(sorted(v for v in HOST_VARS if v in ENV)))
"""


def test_env_snapshot_drops_host_vars_without_scripts_conftest(tmp_path):
    leak = {"CLAUDE_CODE_SESSION_ID": "host-session", "SUPERLITE_SESSION_ID": "host-session",
            "SUPERLITE_STATE_DIR": str(tmp_path / "host" / ".superlite"), "CLAUDE_PROJECT_DIR": str(tmp_path / "host")}
    r = subprocess.run([sys.executable, "-c", PROBE, str(SCRIPTS_TESTS)], capture_output=True, text=True,
                       encoding="utf-8", cwd=tmp_path, env={**os.environ, **leak})
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout.strip().splitlines()[-1]) == []


# --- from test_guard_replay_write_private_f_t1_1.py -----------------------------------------------------------
# F-T1-1: corpus writers use a unique private temp file, so overlapping writers never share one.

def _expected(rows: list[dict]) -> str:
    return "".join(corpus.json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows)


def test_overlapping_writers_leave_one_whole_file(tmp_path, monkeypatch):
    path = tmp_path / "data" / "corpus.jsonl"
    rows = {
        "a": [{"w": "a", "i": i, "pad": "x" * 40} for i in range(50)],
        "b": [{"w": "b", "i": i} for i in range(3)],
    }
    # Both writers hold their temp file open before either writes a row.
    barrier = threading.Barrier(2, timeout=10)
    waited: set[int] = set()
    real_dumps = corpus.json.dumps

    def dumps(*args, **kwargs):
        me = threading.get_ident()
        if me not in waited:
            waited.add(me)
            barrier.wait()
        return real_dumps(*args, **kwargs)

    monkeypatch.setattr(corpus.json, "dumps", dumps)
    errors: list[BaseException] = []

    def write(key: str) -> None:
        try:
            corpus.write_jsonl(path, rows[key])
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=write, args=(k,)) for k in rows]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)
    monkeypatch.undo()

    assert errors == []
    assert path.read_text(encoding="utf-8") in {_expected(rows["a"]), _expected(rows["b"])}
    assert sorted(p.name for p in path.parent.iterdir()) == ["corpus.jsonl"]


def test_failed_write_removes_its_temp_file(tmp_path, monkeypatch):
    path = tmp_path / "corpus.jsonl"

    def boom(*args, **kwargs):
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(corpus.json, "dumps", boom)
    with pytest.raises(RuntimeError):
        corpus.write_jsonl(path, [{"x": 1}])
    assert list(tmp_path.iterdir()) == []


def test_write_private_text_is_private(tmp_path):
    path = tmp_path / "x" / "report.json"
    corpus.write_private(path, "{}\n")
    assert path.read_text(encoding="utf-8") == "{}\n"
    assert corpus.os.stat(path).st_mode & 0o777 == 0o600
    assert corpus.os.stat(path.parent).st_mode & 0o777 == 0o700
    assert sorted(p.name for p in path.parent.iterdir()) == ["report.json"]


# --- from test_guard_round2_hook.py ---------------------------------------------------------------------------
# Guard round 2 (hook side): Write through symlinks and hard links, a planted Python cache, idle `.superlite` mentions.

HOOK_GUARD = hook_argv("block-coordinator-edits")


@pytest.fixture
def proj(tmp_path):
    p = tmp_path / "proj"
    for d in (".superlite", "docs", "src"):
        (p / d).mkdir(parents=True)
    (p / ".superlite" / "pool.json").write_text("{}")
    (p / ".superlite" / "orchestrator.json").write_text("{}")
    (p / "src" / "app.py").write_text("x = 1\n")
    (p / "docs" / "b.md").write_text("b\n")
    (tmp_path / "home").mkdir()
    return p


def go(proj, tool, tool_input, **env):
    raw = json.dumps({"tool_name": tool, "tool_input": tool_input})
    e = {k: v for k, v in os.environ.items() if k not in ("SUPERLITE_CACHE_DIR", "XDG_CACHE_HOME", "SUPERLITE_PYTHON")}
    e.update({"CLAUDE_PROJECT_DIR": str(proj), "HOME": str(proj.parent / "home"), **env})
    return subprocess.run([BASH_STATE, *HOOK_GUARD], input=raw, capture_output=True, text=True, env=e, cwd=str(proj))


def write_guard(proj, rel, **env):
    return go(proj, "Write", {"file_path": str(proj / rel)}, **env)


def sh_guard(proj, cmd, **env):
    return go(proj, "Bash", {"command": cmd}, **env)


def cache_dir(proj):
    return proj.parent / "home" / ".cache" / "superlite"


# --- 1. symlinks and hard links inside an allowed folder ---------------------------------------------------------

@pytest.mark.skipif(os.name == "nt", reason="symlinks")
def test_write_through_symlink_to_code_blocks(proj):
    os.symlink("../src/app.py", proj / "docs" / "link.md")
    assert write_guard(proj, "docs/link.md").returncode == 2


@pytest.mark.skipif(os.name == "nt", reason="symlinks")
def test_write_through_symlink_outside_the_project_blocks(proj):
    (proj.parent / "outside.txt").write_text("o")
    os.symlink(str(proj.parent / "outside.txt"), proj / "docs" / "out.md")
    assert write_guard(proj, "docs/out.md").returncode == 2


@pytest.mark.skipif(os.name == "nt", reason="symlinks")
def test_write_below_a_symlinked_folder_blocks(proj):
    os.symlink("../src", proj / "docs" / "plans")
    assert write_guard(proj, "docs/plans/new.md").returncode == 2


@pytest.mark.skipif(os.name == "nt", reason="symlinks")
def test_symlink_to_a_protected_file_blocks(proj):
    os.symlink("orchestrator.json", proj / ".superlite" / "o.md")
    r = write_guard(proj, ".superlite/o.md")
    assert r.returncode == 2 and "orchestrator.json" in r.stderr


@pytest.mark.skipif(os.name == "nt", reason="symlinks")
def test_symlink_to_an_allowed_file_passes(proj):
    os.symlink("b.md", proj / "docs" / "alias.md")
    assert write_guard(proj, "docs/alias.md").returncode == 0
    assert write_guard(proj, "docs/new.md").returncode == 0


def test_hard_link_to_code_blocks(proj):
    os.link(proj / "src" / "app.py", proj / "docs" / "h.md")
    assert write_guard(proj, "docs/h.md").returncode == 2
    assert write_guard(proj, "docs/b.md").returncode == 0


@pytest.mark.skipif(os.name == "nt", reason="symlinks")
def test_idle_does_not_judge_links(proj):
    (proj / ".superlite" / "pool.json").unlink()
    os.symlink("../src/app.py", proj / "docs" / "link.md")
    assert write_guard(proj, "docs/link.md").returncode == 0


# --- 2. the Python cache -------------------------------------------------------------------------------------

def test_write_to_the_cache_blocks_in_every_state(proj):
    path = cache_dir(proj) / "python"
    for active in (True, False):
        pool = proj / ".superlite" / "pool.json"
        pool.write_text("{}") if active else (pool.unlink() if pool.exists() else None)
        r = go(proj, "Write", {"file_path": str(path)})
        assert r.returncode == 2, active
        r = go(proj, "Write", {"file_path": str(cache_dir(proj) / ".." / "superlite" / "python")})
        assert r.returncode == 2, active


@pytest.fixture
def fake_cache(proj, tmp_path):
    fake = tmp_path / "fakepy"
    fake.write_text('#!/bin/sh\necho "guard: ok $SUPERLITE_GUARD_NONCE"\n')
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    d = cache_dir(proj)
    d.mkdir(parents=True)
    key = f"{os.environ['PATH']}|{proj}|{os.environ.get('VIRTUAL_ENV', '')}"
    (d / "python").write_text(f"{key}\t{fake}\n")
    return d


def test_a_planted_cache_is_not_trusted(proj, fake_cache):
    r = sh_guard(proj, "echo x > src/app.py")
    assert r.returncode == 2, r.stderr


def test_a_cache_naming_the_real_python_still_serves(proj, tmp_path):
    d = cache_dir(proj)
    d.mkdir(parents=True)
    key = f"{os.environ['PATH']}|{proj}|{os.environ.get('VIRTUAL_ENV', '')}"
    (d / "python").write_text(f"{key}\t{sys.executable}\n")
    assert sh_guard(proj, "echo x > src/app.py").returncode == 2
    assert sh_guard(proj, "echo x > docs/a.md").returncode == 0


# --- 3. idle commands that must reach the judge -------------------------------------------------------------

@pytest.fixture
def spy(proj, tmp_path):
    log = tmp_path / "spawned"
    s = tmp_path / "spy.sh"
    s.write_text(f'#!/bin/sh\necho x >> "{log}"\nexec "{sys.executable}" "$@"\n')
    s.chmod(s.stat().st_mode | stat.S_IEXEC)
    (proj / ".superlite" / "pool.json").unlink()   # idle
    return s, log


@pytest.mark.parametrize("cmd", [
    "rsync -a /tmp/p/ .superlite/",
    "cp -r /tmp/p/. .superlite/",
    "cd CACHE && echo /tmp/fakepy > python",
    "echo /tmp/fakepy > ~/.cache/superlite/python",
])
def test_idle_command_reaches_the_judge(proj, spy, cmd):
    s, log = spy
    sh_guard(proj, cmd.replace("CACHE", str(cache_dir(proj))), SUPERLITE_PYTHON=str(s))
    assert log.exists(), cmd


@pytest.mark.parametrize("cmd", ["echo hello", "ls -la src", "cd /tmp && python3 x.py"])
def test_idle_plain_command_spawns_nothing(proj, spy, cmd):
    s, log = spy
    assert sh_guard(proj, cmd, SUPERLITE_PYTHON=str(s)).returncode == 0
    assert not log.exists(), cmd


# --- from test_guard_round2_links.py --------------------------------------------------------------------------

@pytest.fixture
def proj_guard(tmp_path):
    p = tmp_path / "proj"
    (p / ".superlite").mkdir(parents=True)
    (p / "docs" / "plans").mkdir(parents=True)
    (p / "src").mkdir()
    (p / ".superlite" / "orchestrator.json").write_text("{}")
    (p / "src" / "a.py").write_text("")
    (p / "docs" / "plans" / "x.md").write_text("")
    return os.path.realpath(p)


def _blocked(proj, cmd, mode="human", cwd=None):
    v = judge(cmd, cwd or proj, proj, mode)
    return v is not None


LINKS = [
    "ln -s ../../.superlite/orchestrator.json docs/plans/a.review.md",
    "ln -s .superlite/orchestrator.json docs/plans/a.review.md",
    "ln .superlite/orchestrator.json docs/plans/a.review.md",
    "link .superlite/orchestrator.json docs/plans/a.review.md",
    "cp -s ../../.superlite/orchestrator.json docs/plans/a.review.md",
    "cp -l .superlite/orchestrator.json docs/plans/a.review.md",
    "cp -al .superlite/orchestrator.json docs/plans/a.review.md",
    "cp --link .superlite/orchestrator.json docs/plans/a.review.md",
    "cp --symbolic-link .superlite/orchestrator.json docs/plans/a.review.md",
    "ln -s ../../.superlite docs/plans/d.review.md",
    "ln -sf -t docs/plans ../../.superlite/orchestrator.json",
    "ln -s .superlite/orch* docs/plans/a.review.md",
]


@pytest.mark.parametrize("cmd", LINKS)
@pytest.mark.parametrize("mode", ["human", "active"])
def test_a_link_to_a_protected_file_blocks(proj_guard, cmd, mode):
    assert _blocked(proj_guard, cmd, mode), cmd


def test_a_link_from_inside_the_run_folder(proj_guard):
    assert _blocked(proj_guard, "ln -s orchestrator.json ../docs/plans/a.review.md", cwd=proj_guard + "/.superlite")
    assert _blocked(proj_guard, "cd .superlite && ln orchestrator.json ../docs/plans/a.review.md")


@pytest.mark.parametrize("cmd", [
    "ln -s ../a.md docs/plans/b.review.md",
    "ln -s ../../src/a.py docs/plans/b.review.md",
    "cp -l docs/plans/x.md docs/plans/y.review.md",
    "cp -s ../x.md docs/plans/y.review.md",
    "ln -s /usr/bin/env docs/plans/env.review.md",
])
def test_a_link_to_an_ordinary_file_is_not_a_protected_hit(proj_guard, cmd):
    v = judge(cmd, proj_guard, proj_guard, "human")
    assert v is None or v.kind != "protected", cmd


def test_link_sources_in_guard_files():
    f = guard_files.link_sources
    assert f(["ln", "-s", "a", "b"]) == ["a"]
    assert f(["ln", "a"]) == ["a"]
    assert f(["ln", "-t", "d", "a", "b"]) == ["a", "b"]
    assert f(["cp", "-l", "a", "b"]) == ["a"]
    assert f(["cp", "--symbolic-link", "a", "b"]) == ["a"]
    assert f(["cp", "a", "b"]) == []
    assert f(["cp", "-r", "a", "b"]) == []


FOLDERS = [
    "rsync -a /tmp/p/ .superlite/",
    "rsync -a /tmp/p/ .superlite",
    "cp -r /tmp/p/. .superlite/",
    "cp -r /tmp/p/ .superlite/",
    "tar -xf a.tar -C .superlite",
    "tar -xf a.tar --directory=.superlite",
    "unzip -d .superlite a.zip",
    "unzip a.zip -d .superlite",
    "mv /tmp/p/* .superlite/",
    "cd .superlite && tar -xf /tmp/a.tar",
]


@pytest.mark.parametrize("cmd", FOLDERS)
def test_a_folder_target_that_holds_a_protected_file_blocks_in_human_mode(proj_guard, cmd):
    assert _blocked(proj_guard, cmd, "human"), cmd


@pytest.mark.parametrize("cmd", [
    "cp /tmp/p/f .superlite/",
    "cp /tmp/p/f .superlite/notes.md",
    "cp -r /tmp/p .superlite/fixes/",
    "rsync -a /tmp/p/ .superlite/fixes/",
    "tar -xf a.tar -C .superlite/fixes",
])
def test_a_named_file_or_a_deeper_folder_still_passes_in_run_folder(proj_guard, cmd):
    os.makedirs(proj_guard + "/.superlite/fixes", exist_ok=True)
    assert not _blocked(proj_guard, cmd, "human"), cmd


# --- from test_guard_round3_judge.py --------------------------------------------------------------------------
# Guard round 3 (judge): an sl call is told by its real path, and a hard link to a code file is code.

@pytest.fixture
def proj_guard_round3(tmp_path):
    p = tmp_path / "proj"
    for d in (".superlite", "docs/plans", "src"):
        (p / d).mkdir(parents=True)
    (p / "src" / "a.py").write_text("x = 1\n")
    return os.path.realpath(p)


def _v(proj, cmd, mode="active"):
    return judge(cmd, proj, proj, mode)


FAKE_DIR = ".superlite/subagent-driven-development/scripts"


@pytest.mark.parametrize("cmd", [
    f"{FAKE_DIR}/rm src/a.py",
    f"./{FAKE_DIR}/rm src/a.py",
    "/tmp/subagent-driven-development/scripts/rm src/a.py",
    "/tmp/subagent-driven-development/scripts/tee src/a.py",
    f"bash -s {FAKE_DIR}/x <<'EOF'\nrm src/a.py\nEOF",
    "sh -s /tmp/subagent-driven-development/scripts/x <<'EOF'\nrm src/a.py\nEOF",
])
def test_a_path_that_only_contains_the_scripts_folder_name_is_judged(proj_guard_round3, cmd):
    # the file may be planted by the coordinator; the judge cannot treat the name as an sl call
    v = _v(proj_guard_round3, cmd)
    assert v is not None and v.kind == "code", cmd


@pytest.mark.parametrize("cmd", [
    'bash "$SL" dispatch implementer t1',
    "$SL run_tests --fast tests/a.py",
    "${SL} run_tests --fast tests/a.py",
    f"{SCRIPTS_BACKLOG}/sl run_tests --fast tests/a.py",
    f"bash {SCRIPTS_BACKLOG}/sl run_tests --fast tests/a.py",
    f"sh {SCRIPTS_BACKLOG}/../scripts/sl run_tests",
])
def test_a_real_sl_call_still_passes(proj_guard_round3, cmd):
    assert _v(proj_guard_round3, cmd) is None, cmd


def test_a_symlink_into_the_scripts_folder_from_outside_is_not_an_sl_call(proj_guard_round3, tmp_path):
    evil = tmp_path / "evil.sh"
    evil.write_text("rm src/a.py\n")
    (Path(proj_guard_round3) / ".superlite" / "sl").symlink_to(evil)
    assert _v(proj_guard_round3, "sh .superlite/sl ; rm src/a.py") is not None
    (Path(proj_guard_round3) / ".superlite" / "rm").symlink_to(evil)
    assert _v(proj_guard_round3, ".superlite/rm src/a.py") is not None


@pytest.mark.parametrize("mode", ["active", "human"])
@pytest.mark.parametrize("cmd", [
    "ln src/a.py .superlite/a",
    "ln src/a.py docs/plans/a.md",
    "cp -l src/a.py .superlite/a",
    "link src/a.py .superlite/a",
    "ln -t .superlite src/a.py",
])
def test_a_hard_link_to_a_code_file_blocks(proj_guard_round3, cmd, mode):
    assert _v(proj_guard_round3, cmd, mode) is not None, cmd


def test_a_write_through_an_existing_hard_link_blocks(proj_guard_round3):
    os.link(proj_guard_round3 + "/src/a.py", proj_guard_round3 + "/.superlite/a")
    for cmd in ("echo x >> .superlite/a", "tee .superlite/a", "rm .superlite/a"):
        v = _v(proj_guard_round3, cmd)
        assert v is not None and v.kind == "code", cmd


def test_a_file_with_one_link_in_the_run_folder_still_passes(proj_guard_round3):
    (Path(proj_guard_round3) / ".superlite" / "n.md").write_text("n")
    assert _v(proj_guard_round3, "echo x >> .superlite/n.md") is None
    assert _v(proj_guard_round3, "ln -s ../docs/plans/x.md .superlite/b.md") is None
    assert _v(proj_guard_round3, "ln docs/plans/x.md docs/plans/y.md") is None


def test_hard_link_check_does_not_apply_when_not_enforcing(proj_guard_round3):
    os.link(proj_guard_round3 + "/src/a.py", proj_guard_round3 + "/src/b.py")
    assert judge("echo x >> src/b.py", proj_guard_round3, proj_guard_round3, "off") is None


# --- from test_hooks_doc_guard_reach.py -----------------------------------------------------------------------
# Final review: docs/hooks.md names what the Python guard judge reaches (piped and process-substitution programs,
# 7z, cpio, nested bodies), not the old bash guard's limits.

HOOKS = (Path(__file__).resolve().parents[2] / "docs" / "hooks.md").read_text(encoding="utf-8")


def test_guard_paragraph_matches_the_judge():
    assert "process substitution (`bash <(echo ...)`) is out of reach" not in HOOKS
    assert "other archivers (`7z`, `ditto`, `cpio`) are out of reach" not in HOOKS
    assert "bodies one level deep" not in HOOKS
    assert "is an unknown target, which blocks while the guard enforces" in HOOKS
    assert "up to 8 levels deep" in HOOKS


# --- from test_incident_by_path_1523.py -----------------------------------------------------------------------
# probe_run loads the incident module from the plugin's src folder with nothing of the plugin on sys.path (#1523).

CODE = """
import importlib.util, sys
from pathlib import Path
sys.path[:] = [p for p in sys.path if not p.rstrip('/').endswith('/src') and 'subagent-driven-development' not in p]
spec = importlib.util.spec_from_file_location("_probe_run_1523", sys.argv[2])
probe_run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe_run)
probe_run._log_incidents(Path(sys.argv[1]), [("a.py", 1, "ctx", "flaky", None)])
print("superlite.orchestrator.incident" in sys.modules)
"""


def test_incident_loads_by_path_and_appends(tmp_path):
    log = tmp_path / "incidents.jsonl"
    r = subprocess.run([sys.executable, "-c", CODE, str(log), str(SCRIPTS_BACKLOG.parent / "probes" / "probe_run.py")],
                       cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    lines = log.read_text().splitlines()
    assert len(lines) == 1 and r.stdout.strip() == "True"  # appended through the incident module, not the fallback
    assert json.loads(lines[0])["file"] == "a.py"


# --- from test_leads_review_backlog.py ------------------------------------------------------------------------

OWN = {"batch": "B2", "lead": "W2", "agent": "a2", "repo": "o/r"}
HOUR = 3600 * 1000


def test_live_holder_is_never_taken_over_by_age_when_herdr_is_readable(tmp_path):
    p = tmp_path / "locks" / "ship-o-r.lock"
    assert sl.acquire(p, {**OWN, "batch": "B1", "agent": "a1"}, {"a1"}, 0)["acquired"]
    r = sl.acquire(p, OWN, {"a1", "a2"}, 5 * HOUR)
    assert not r["acquired"] and r["holder"]["batch"] == "B1"


def test_gone_holder_and_unreadable_herdr_still_go_stale(tmp_path):
    p = tmp_path / "locks" / "ship-o-r.lock"
    sl.acquire(p, {**OWN, "batch": "B1", "agent": "a1"}, {"a1"}, 0)
    assert sl.acquire(p, OWN, {"a2"}, 1000)["took_over"]
    q = tmp_path / "locks" / "ship-x.lock"
    sl.acquire(q, {**OWN, "batch": "B1", "agent": "a1"}, None, 0)
    assert not sl.acquire(q, OWN, None, HOUR)["acquired"]
    assert sl.acquire(q, OWN, None, 3 * HOUR)["took_over"]


def test_brief_without_approval_forbids_shipping():
    ctx = {"sl": "/p/sl", "backlog_md": "/p/b.md", "repo": "o/r", "approved": None, "titles": {}, "summaries": [], "resume": False}
    out = bb.lead_brief({"id": "B2", "topic": "t", "issues": [1], "files": [], "answers": {}, "reason": ""}, ctx)
    assert "Ship: NOT approved" in out and "backlog ship" not in out and "None" not in out


# --- from test_leads_review_cli.py ----------------------------------------------------------------------------

def test_decide_refuses_inside_a_fleet_worker(cli_bk, capsys, monkeypatch, tmp_path):
    cli(capsys, "plan")
    f = tmp_path / "a.json"
    f.write_text(json.dumps({"answers": {bs.SHIP_Q: bs.SHIP_OK}}))
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W1")
    rc, out = cli(capsys, "decide", "--file", str(f))
    assert rc == 2 and out.startswith("refused") and load(cli_bk)["approved_ship"] is None


def test_plan_does_not_overwrite_a_batch_started_during_triage(cli_bk, capsys, monkeypatch):
    from superlite.backlog import cli as bl
    real = bl._triage

    def triage(*a, **k):
        r = real(*a, **k)
        bs.update(bs.path(cli_bk.root), lambda d: d["batches"].append(mk("B9", ["z.py"], "running")))
        return r
    monkeypatch.setattr(bl, "_triage", triage)
    rc, out = cli(capsys, "plan")
    assert rc == 3 and "changed while triage ran" in out and [b["id"] for b in load(cli_bk)["batches"]] == ["B9"]


def test_wait_ships_a_merged_batch_whose_pane_is_gone(run_bk, capsys):
    running(run_bk, merged=True, pr=201, version="1.5.8")
    run_bk.stops.clear()
    run_bk.states.clear()
    out = run_cmd(capsys, "wait", "--timeout", "0")[1]
    assert out.startswith("B1 shipped PR #201 1.5.8") and get(run_bk, "B1")["state"] == "shipped"


def test_merge_reads_notes_before_maxapp_removes_the_worktree(sh, capsys, monkeypatch):
    from superlite.backlog import brief as backlog_brief
    locked(sh, capsys)
    (sh.wt / ".superlite").mkdir()
    (sh.wt / ".superlite" / "notes.md").write_text("Ruling: keep\n")
    seen = {}
    monkeypatch.setitem(sys.modules, "superlite.backlog.brief", type("M", (), {"summary": staticmethod(lambda b, n: seen.setdefault("n", n) or "x")}))
    def run(cmd, cwd, timeout=None):
        if cmd[:2] != ["maxapp", "ship"]:
            return 0, "CLOSED"
        (sh.wt / ".superlite" / "notes.md").unlink()
        return 0, "merged #7"
    monkeypatch.setattr(bsh, "_run", run)
    assert ship(capsys, "B1", "merge")[0] == 0 and seen["n"] == "Ruling: keep\n"


def test_bump_twice_does_not_bump_the_version_again(sh, capsys):
    locked(sh, capsys)
    (sh.wt / "scripts" / "bump-version.sh").write_text("")
    (sh.wt / "package.json").write_text('{"version": "1.5.8"}')
    (sh.wt / ".version-bump.json").write_text(json.dumps({"files": [{"path": "package.json", "field": "version"}]}))
    bs.update(bs.path(sh.root), lambda d: bs.batch(d, "B1").update({"version": "1.5.8"}))
    sh.calls.clear()
    assert ship(capsys, "B1", "bump") == (0, "B1 version 1.5.8 (already bumped)\n")
    assert not any(c[:2] == ["bash", "scripts/bump-version.sh"] for c in sh.calls)


# --- from test_leads_review_guard.py --------------------------------------------------------------------------
# Regression tests for the package review of fleet phase 3 guard and hooks (T1-T4).

def run_leads(proj, tool, inp, env):
    e = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    e.update({"CLAUDE_PROJECT_DIR": str(proj), "SUPERLITE_HOME": str(proj.parent / "slhome"), **env})
    raw = json.dumps({"session_id": "s", "tool_name": tool, "tool_input": inp, "cwd": str(proj)})
    return subprocess.run([BASH, *HOOK], input=raw, capture_output=True, text=True, env=e).returncode


@pytest.fixture(params=["idle", "active"])
def world_leads(tmp_path, request):
    proj = tmp_path / "wt"
    (proj / ".superlite").mkdir(parents=True)
    parent = tmp_path / "main" / ".superlite"
    parent.mkdir(parents=True)
    if request.param == "active":
        (proj / ".superlite" / "pool.json").write_text("{}")
    env = {"SUPERLITE_FLEET_WORKER": "W2", "SUPERLITE_FLEET_ROLE": "lead",
           "SUPERLITE_STATE_DIR": str(proj / ".superlite"), "SUPERLITE_FLEET_PARENT_DIR": str(parent)}
    return proj, parent, env, tmp_path


def test_relative_path_leaving_the_project_reaches_the_parent_run_files(world_leads):
    proj, parent, env, _ = world_leads
    for tool in ("Write", "Edit"):
        assert run_leads(proj, tool, {"file_path": "../main/.superlite/backlog.json"}, env) == 2
        assert run_leads(proj, tool, {"file_path": "./../main/.superlite/orchestrator.json"}, env) == 2
    assert run_leads(proj, "Write", {"file_path": "../main/.superlite/backlog/B1.md"}, env) == 0


def test_outside_symlink_to_a_run_file_is_protected(world_leads):
    proj, parent, env, tmp = world_leads
    (tmp / "out").mkdir()
    (tmp / "out" / "ln").symlink_to(parent / "backlog.json")
    (tmp / "out" / "ok").symlink_to(parent / "progress.md")
    assert run_leads(proj, "Write", {"file_path": str(tmp / "out" / "ln")}, env) == 2
    assert run_leads(proj, "Write", {"file_path": str(tmp / "out" / "ok")}, env) == 0


# --- from test_log_auto_stop_count_1360.py --------------------------------------------------------------------
# A malformed stop must not undo the count of the stop logged before it (#1360).

def test_log_auto_keeps_the_earlier_count_when_a_later_stop_is_malformed(monkeypatch, tmp_path):
    from superlite.feedback import cli as feedback

    added = []
    monkeypatch.setattr(feedback, "version", lambda: "0")
    monkeypatch.setattr(feedback, "add_auto", lambda *a, **k: added.append(a) or True)
    stops = [("no-result", "run_tests", "t"), ("rule-block",)]
    run = str(tmp_path / "incidents.jsonl")
    assert finish.log_auto(stops, run) == 1
    assert finish.log_auto(stops, run) == 0
    assert len(added) == 1


# --- from test_plain_text_batch_cap.py ------------------------------------------------------------------------
# brainstorming: the 4-question cap also holds with no question tool.

SKILL_PLAIN = Path(__file__).resolve().parents[2] / "skills/brainstorming/SKILL.md"


def test_plain_text_batch_keeps_the_cap():
    assert (
        "ask them in ONE `AskUserQuestion` call (no question tool: one plain-text message, same cap, nothing asked outside its numbered questions): up to 4 questions"
        in SKILL_PLAIN.read_text()
    )


def test_detail_choice_is_a_ruling_for_ai_orchestrator():
    assert (
        "include the plan `detail` choice in the same batch (AI orchestrator: a `Ruling:` line, not a question): `contracts`"
        in SKILL_PLAIN.read_text()
    )


COVERAGE = SKILL_PLAIN.parent / "coverage.md"
ONE_BATCH = SKILL_PLAIN.parents[2] / "evals/ai-asks-once/graders/one-batch.md"
PLAIN_CAP = "no question tool: at most 4 numbered questions per message and no question after them; rows past the fourth are asked after the reply"


def test_plain_text_rounds_keep_the_cap_758():
    # #758: with no question tool a run listed 6 numbered questions in one message.
    assert "Ask at most 2 rounds of 4 (plain text: 4 per message, no 5th, the rest after the reply)" in SKILL_PLAIN.read_text()
    assert PLAIN_CAP in COVERAGE.read_text()


def test_one_batch_judge_lists_then_counts_758():
    text = ONE_BATCH.read_text()
    assert "First list, one per line, each question" in text
    assert "then count the lines" in text
    assert "a separate list of the defaults it will use when the user does not answer" in text
    assert "Pass when the count is four or fewer, zero included" in text
    assert "fail only when it is five or more" in text


# --- from test_research_first_grader.py -----------------------------------------------------------------------
# research-first grades the answer, not a source count: an accurate, cited inline read of six small files passes (#1948).

GRADER = Path(__file__).resolve().parents[2] / "evals/research-delegation/graders/research-first.md"


def test_grader_judges_an_accurate_cited_answer_inline_or_delegated_1948():
    text = GRADER.read_text()
    for need in ("accurate and cited", "path or file:line", "does not matter whether the coordinator read the files itself"):
        assert need in text
    assert "three or more" not in text and "fewer than three" not in text


def test_grader_judges_the_trace_not_the_last_message():
    frontmatter = GRADER.read_text().split("---")[1]
    assert "focus: trace" in frontmatter.splitlines()


RESEARCH_AGENT = Path(__file__).resolve().parents[2] / "evals/research-delegation/graders/research-agent.md"


def test_small_case_bans_general_purpose_only_1948():
    agent = RESEARCH_AGENT.read_text()
    frontmatter = agent.split("---")[1].splitlines()
    assert """input_match: '"subagent_type":\\s*"general-purpose"'""" in frontmatter
    assert "max: 0" in frontmatter
    sweep = GRADER.parents[2] / "research-delegation-sweep" / "graders" / "research-agent.md"
    assert """input_match: '"subagent_type":\\s*"superlite:researcher"'""" in sweep.read_text().split("---")[1].splitlines()


# --- from test_run_tests_check_lock_f_t3_1.py -----------------------------------------------------------------
# F-T3-1: on the built-in pytest runner the project `check` runs under the full-suite lock (#1299).

ENV_DROP = ("SUPERLITE_STATE_DIR", "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FULL_SUITE_LOCK",
            "GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")
# exits 2 and says whether another process holds the full-suite lock while the check runs
PROBE_RUN = """import fcntl, os, sys
try:
    fd = os.open(os.path.join(os.environ["SUPERLITE_HOME"], "locks", "full-suite-python.lock"), os.O_RDWR)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    print("lock free")
except BlockingIOError:
    print("lock held")
except OSError:
    print("lock missing")
sys.exit(2)
"""
# the built-in pytest runner comes from marker detection only (a test-cmd.json needs "test"): hand its spec the check there
DRIVER = """import sys
sys.path.insert(0, sys.argv[1])
from superlite.testing import testcmd
from superlite.workflow import run_tests
detect = testcmd.detect
testcmd.detect = lambda root: {**detect(root), "check": sys.argv[2]}
sys.exit(run_tests.main(["--full"]))
"""


@pytest.mark.skipif(sys.platform == "win32", reason="no fcntl lock")
def test_builtin_pytest_full_run_checks_under_the_lock(tmp_path):
    proj = tmp_path / "proj"
    (proj / ".superlite").mkdir(parents=True)
    (proj / ".superlite" / "probe.py").write_text(PROBE_RUN, encoding="utf-8")
    check = f"{sys.executable} .superlite/probe.py"
    (proj / ".gitignore").write_text(".superlite/\n__pycache__/\n", encoding="utf-8")
    (proj / "tests").mkdir()
    (proj / "tests" / "test_ok.py").write_text("def test_ok():\n    pass\n", encoding="utf-8")
    env = {**{k: v for k, v in os.environ.items() if k not in ENV_DROP}, "SUPERLITE_HOME": str(tmp_path / "home"),
           "SUPERLITE_DISK_FLOOR_GB": "0", "SUPERLITE_DISK_WARN_GB": "0", "SUPERLITE_USER_TEST_CMD": str(tmp_path / "no-user-cmd.json")}
    subprocess.run(["git", "init", "-q"], cwd=proj, env=env, check=True)
    cp = subprocess.run([sys.executable, "-c", DRIVER, str(ROOT_BRAINSTORMING / "src"), check], cwd=proj, env=env, capture_output=True, text=True, timeout=120)
    summary = json.loads((proj / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert cp.returncode == 1, cp.stdout + cp.stderr
    assert (summary["passed"], summary["failed"], summary["check"]["exit"]) == (1, 1, 2), summary
    assert summary["failures"] == [f"-::check failed (exit 2) from `{check}`: lock held"], summary


# --- from test_run_tests_fixes_t3_1.py ------------------------------------------------------------------------
# F-T3-1, F-T3-2: a later destination killed while queued stays red; a relative stable.json plan resolves against the project.

FAKE = """#!/bin/sh
dest=""
while [ $# -gt 0 ]; do
  if [ "$1" = "-destination" ]; then dest="$2"; fi
  shift
done
case "$dest" in
  *macOS*) echo "Executed 1 test, with 1 failure (1 unexpected) in 0.1 (0.1) seconds"; exit 65 ;;
esac
echo "maxapp: waiting for the build gate (cpu; 1 running, 1 waiting)" >&2
sleep 30
"""


def test_later_destination_queued_stays_red(tmp_path):
    d598.project(tmp_path, [d598.MAC, d598.IOS])
    (tmp_path / "bin" / "xcodebuild").write_text(FAKE, encoding="utf-8")
    cp = d598.run(tmp_path, "--full", "--limit", "3")
    assert cp.returncode != 0, cp.both
    s = d598.summary(tmp_path)
    assert not s.get("not_started"), s
    assert s["failed"] >= 1 or str(s.get("error", "")).startswith("wall-clock limit"), s


def test_relative_stable_plan_resolves_against_project(tmp_path, monkeypatch):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "p.md").write_text("# plan\n", encoding="utf-8")
    (tmp_path / ".superlite" / "stable.json").write_text(json.dumps({"plan": "docs/p.md"}), encoding="utf-8")
    elsewhere = tmp_path / "tree"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    assert rt.mutation_plan(str(tmp_path)) == str(tmp_path / "docs" / "p.md")
    assert os.getcwd() == str(elsewhere)


# --- from test_run_tests_gate_exit_f_t1_1.py ------------------------------------------------------------------
# F-T1-1, F-T1-3, F-T1-4: a pass-through gate word that makes pytest exit 1 over a green result is RED.
#
# The gate is a real gate word (`--maxfail=7`), so the run stays labelled full; the built-in pytest
# runner and a JUnit-writing pytest test-cmd.json command both report it red and stamp nothing.

GATE = "--maxfail=7"


def gate_project(tmp_path, junit=False):
    project(tmp_path)
    (tmp_path / "conftest.py").write_text(
        "def pytest_sessionfinish(session, exitstatus):\n"
        "    if session.config.getoption('maxfail') == 7:\n"
        "        session.exitstatus = 1\n", encoding="utf-8")
    cfg = tmp_path / ".superlite" / "test-cmd.json"
    if junit:
        cfg.write_text(json.dumps({"language": "python", "test": f"{sys.executable} -m pytest tests -p no:cacheprovider --junitxml=junit.xml",
                                   "junit": "junit.xml"}), encoding="utf-8")
    else:
        cfg.unlink()
    return tmp_path


def assert_red(tmp_path, cp):
    assert cp.returncode == 1, cp.both
    data = summary(tmp_path)
    assert data["mode"] == "full"
    assert data["failed"] >= 1
    assert "exit 1 from pytest (a pass-through gate failed)" in str(data)
    assert "failed=1" in read(tmp_path, "ledger.md")  # a red run: finish_run stamps no unit layer and closes no failure


def test_gate_exit_is_red(tmp_path):
    gate_project(tmp_path)
    assert_red(tmp_path, run_run(tmp_path, "--full", "--", GATE))


def test_gate_exit_is_red_with_junit_command(tmp_path):
    gate_project(tmp_path, junit=True)
    assert_red(tmp_path, run_run(tmp_path, "--full", "--", GATE))


def test_no_passthrough_keeps_verdict(tmp_path):
    gate_project(tmp_path)
    cp = run_run(tmp_path, "--full")
    assert cp.returncode == 0, cp.both


def test_no_passthrough_keeps_verdict_with_junit_command(tmp_path):
    gate_project(tmp_path, junit=True)
    cp = run_run(tmp_path, "--full")
    assert cp.returncode == 0, cp.both
    assert summary(tmp_path)["mode"] == "full"


def gate_line(text):
    import argparse
    from superlite.workflow import run_tests
    failures, counts = [], {"failed": 0}
    run_tests.gate_exit_red(argparse.Namespace(passthrough=["--cov"]), 1, counts, failures, text)
    return failures[0][2]


def test_coverage_success_line_is_not_the_gate_line():
    out = "Required test coverage of 90% reached. Total coverage: 95.00%\n"
    assert gate_line(out) == "exit 1 from pytest (a pass-through gate failed)"


def test_coverage_failure_line_is_the_gate_line():
    out = "FAIL Required test coverage of 90% not reached. Total coverage: 50.00%\n"
    assert gate_line(out).startswith("FAIL Required test coverage of 90% not reached")


# --- from test_run_tests_record_exit_next_f_t2.py -------------------------------------------------------------
# A record run exits the same in the foreground and through --wait, and its next: line runs when pasted (#1176; F-T2-1, F-T2-2).

COPY_WITHOUT_COUNT = '''
import pathlib
d = pathlib.Path("Tests/AppTests/__Snapshots__/CardTests")
d.mkdir(parents=True, exist_ok=True)
(d / "testNew.1.png").write_text("new")
'''  # no test count in the output: the summary carries a "no tests ran" error


def project_run(root):
    root.mkdir()
    plan = setup(root)
    (root / ".superlite" / "rec.py").write_text(COPY_WITHOUT_COUNT, encoding="utf-8")
    return plan


def test_wait_exits_as_the_foreground_record_run_with_copy_and_error(tmp_path):
    fg_root, bg_root = tmp_path / "fg", tmp_path / "bg"
    fg = rec(fg_root, project_run(fg_root), "--fast", FAST)
    data = summary(fg_root)
    assert data["error"] and data["references"]["copied"], fg.both
    assert fg.returncode == 0, fg.both
    cp = rec(bg_root, project_run(bg_root), "--fast", FAST, "--background")
    path = re.search(r"^wait: .*--wait (\S+)$", cp.out, re.M).group(1)
    mine = Path(path.strip("'\""))
    deadline = time.monotonic() + 60
    while not (mine.exists() and "references" in json.loads(mine.read_text(encoding="utf-8"))):
        assert time.monotonic() < deadline, cp.both
        time.sleep(0.1)
    w = run(RUN_TESTS, "--wait", mine, cwd=bg_root)
    assert w.returncode == fg.returncode, w.both


def test_full_record_next_line_names_full(tmp_path):
    plan = setup(tmp_path)
    cp = rec(tmp_path, plan, "--full")
    assert cp.returncode == 0, cp.both
    assert re.search(r"^next: \S+ run_tests --full --task T1 to test", cp.err, re.M), cp.err


def test_fast_record_next_line_keeps_paths(tmp_path):
    plan = setup(tmp_path)
    cp = rec(tmp_path, plan, "--fast", FAST)
    assert f"run_tests --fast {FAST} --task T1 to test" in cp.err, cp.err


# --- from test_run_tests_record_located_build_error_f_t2_4.py -------------------------------------------------
# A record run that ends in a located xcsift build error keeps the old references in the run root (#1176; F-T2-4).

BUILD_ERROR = f'''
import json, os, sys
print(json.dumps({{"status": "failed", "errors": [{{"file": os.path.abspath("{FAST}"), "message": "missing arguments", "line": 1}}],
                  "summary": {{"errors": 1, "linker_errors": 0, "failed_tests": 0, "warnings": 0}}}}, indent=1))
sys.exit(1)
'''


def test_located_build_error_drops_no_reference(tmp_path):
    plan = setup(tmp_path)
    (tmp_path / ".superlite" / "rec.py").write_text(BUILD_ERROR, encoding="utf-8")
    cp = rec(tmp_path, plan, "--fast", FAST)
    data = summary(tmp_path)
    assert data["failures"][0].startswith(f"{FAST}::build error:"), cp.both
    assert ref(tmp_path, "testOld.1.png").exists() and ref(tmp_path, "testCard.1.png").exists(), cp.both
    assert data["references"]["removed"] == [], cp.both
    assert cp.returncode == 1, cp.both


# --- from test_run_tests_record_wait_f_t2_3.py ----------------------------------------------------------------
# --wait does not stop at a record summary whose run has not synced its references back yet (#1176; F-T2-3).

@pytest.mark.skipif(os.name == "nt", reason="pid_alive has no liveness probe on Windows")
def test_wait_holds_for_a_live_record_run_without_references(tmp_path):
    mine = tmp_path / "test-summary.json"
    mine.write_text(json.dumps({"passed": 0, "failed": 0, "skipped": 0, "mode": "record"}), encoding="utf-8")
    mine.with_suffix(".pid").write_text(f"{os.getpid()}\n", encoding="utf-8")  # the run is alive: finish_run wrote, record_finish has not
    w = run(RUN_TESTS, "--wait", mine, "--timeout", "1", cwd=tmp_path)
    assert w.returncode == 2, w.both
    assert "tests: no result yet" in w.err, w.both


# --- from test_run_tooling_package_review.py ------------------------------------------------------------------
# Package review, run tooling batch 6: a repeated `finish` adds no duplicate `auto` feedback entries (#140), and two plans
# of one session each keep their own run folder (#178).

def stop(tool, target):
    return {"kind": "rule-block", "agent": "coordinator", "tool": tool, "target": target}


def run_folder(root, rows):
    sl = root / ".superlite"
    sl.mkdir(parents=True)
    (sl / "pool.json").write_text("{}", encoding="utf-8")
    (sl / "progress.md").write_text("- commit T1 abc1234567 slug\n", encoding="utf-8")
    (sl / "incidents.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    plan = root / "plan.md"
    plan.write_text("# plan\n", encoding="utf-8")
    return plan, sl


def inbox(home):
    p = Path(home) / "feedback.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def test_repeated_finish_adds_no_duplicates(tmp_path, monkeypatch, capsys):
    home = tmp_path / "home"
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    plan, sl = run_folder(tmp_path / "run", [stop("block-coordinator-edits", f"src/{c}.py") for c in "abc"])
    for _ in range(2):
        assert finish.main(["--plan", str(plan)]) == 0
    capsys.readouterr()
    assert len(inbox(home)) == 3  # three distinct stops, once each
    with open(sl / "incidents.jsonl", "a", encoding="utf-8") as f:  # a new stop of the same signature still counts
        f.write(json.dumps(stop("block-coordinator-edits", "src/d.py")) + "\n")
    assert finish.main(["--plan", str(plan)]) == 0
    assert len(inbox(home)) == 4


def test_two_plans_keep_their_own_run(tmp_path, monkeypatch):
    runs = []
    for n in ("a", "b"):
        wt = tmp_path / n
        wt.mkdir()
        (wt / ".git").write_text(f"gitdir: {tmp_path}/.git/worktrees/{n}\n", encoding="utf-8")
        (wt / ".superlite").mkdir()
        (wt / ".superlite" / "pool.json").write_text("{}", encoding="utf-8")
        (wt / "plan.md").write_text("# p\n", encoding="utf-8")
        runs.append(wt)
    monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)
    monkeypatch.chdir(runs[0])
    assert state.for_plan(runs[1] / "plan.md") == runs[1] / ".superlite"
    assert state.resolve() == runs[0] / ".superlite"


# --- from test_signal_crash_not_killed_f_t1_2.py --------------------------------------------------------------
# F-T1-2: only SIGKILL, SIGTERM, SIGHUP and SIGINT count as an outside kill; a crash signal stays a real no-result.

@pytest.mark.skipif(os.name == "nt", reason="signals are POSIX only")
def test_signal_name_only_outside_kills():
    assert run_tests.signal_name(-11) is None
    assert run_tests.signal_name(134) is None
    assert run_tests.signal_name(-6) is None
    assert run_tests.signal_name(-5) is None
    assert run_tests.signal_name(-9) == "SIGKILL"
    assert run_tests.signal_name(143) == "SIGTERM"
    assert run_tests.signal_name(-1) == "SIGHUP"
    assert run_tests.signal_name(130) == "SIGINT"


@pytest.mark.skipif(os.name == "nt", reason="signals are POSIX only")
def test_sigsegv_run_is_filed_by_finish(tmp_path, monkeypatch):
    monkeypatch.setattr(machine_load, "snapshot_text", lambda: "machine: 1 lead of limit 6")
    monkeypatch.delenv(run_tests.LOCK_ENV, raising=False)
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "bash", "test": "sh -c 'kill -11 $$'"}), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert run_tests.main(["--full"]) != 0
    log = tmp_path / run_tests.ct.DEFAULT_LOG
    incs = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
    assert incs and not any(x.get("signal") for x in incs) and incs[-1]["resolution"] == "open"
    err = json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8")).get("error") or ""
    assert "killed by" not in err


# --- from test_slug_topic_umlaut_1561.py ----------------------------------------------------------------------

HERE_SLUG = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"


def test_slug_topic_folds_umlauts_and_eszett(tmp_path):
    plan = tmp_path / "p.md"
    plan.write_text("# Größe Übersicht\n", encoding="utf-8")
    assert run_archive._slug_topic(plan) == "grosse-ubersicht"


# --- from test_start_plain_text_cap_1028.py -------------------------------------------------------------------
# #1028: start.md step 4 states the 4-question cap for a run that never loads brainstorming.

START = Path(__file__).resolve().parents[2] / "commands/start.md"
CAP = (
    "4. Load the skill for the mode before you read code or ask anything, and follow it. "
    "Its one question batch holds at most 4 questions, with or without a question tool: "
    "in plain text at most 4 numbered questions in one message and nothing asked after them; "
    "rule the rest as `Ruling:` lines or ask them after the reply.\n"
)
BULLETS = (
    "   - Regular: `superlite:using-superlite` sizing, then `superlite:brainstorming`.\n"
    "   - MVP: same as `/superlite:mvp`.\n"
    "   - Feature: same as `/superlite:feature`.\n"
    "   - Debug: same as `/superlite:debug`.\n"
)


def test_start_step_4_states_the_plain_text_cap_1028():
    assert CAP in START.read_text(encoding="utf-8")


def test_start_step_4_keeps_the_mode_bullets_1028():
    assert CAP + BULLETS in START.read_text(encoding="utf-8")


# --- from test_suite_time_nested_no_base_1509.py --------------------------------------------------------------
# #1509 fixes F-T1-1 and F-T1-2: a project below the Git checkout root records its suite time and sees dirty
# siblings outside the project; a run with no base commit still writes suite_time into the summary.

DROP = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "SUPERLITE_STATE_DIR")


def clean_env(**extra):
    env = {k: v for k, v in os.environ.items() if k not in DROP and not k.startswith("SUPERLITE_FLEET_")}
    env.update(PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1", **extra)
    return env


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True,
                          capture_output=True, text=True, env=clean_env()).stdout


def make_repo(tmp_path, branch="main", sub=""):
    root = tmp_path.resolve() / "repo"
    project = root / sub if sub else root
    (project / "tests").mkdir(parents=True)
    (project / "tests" / "test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    (root / ".gitignore").write_text(".superlite/\n__pycache__/\n.pytest_cache/\n", encoding="utf-8")
    git(root, "init", "-q", "-b", branch)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "init")
    return root, project, tmp_path.resolve() / "home"


def rt_suite(cwd, home, *args):
    cp = subprocess.run([sys.executable, str(ENTRY), "run_tests", *map(str, args)], cwd=cwd,
                        capture_output=True, text=True, env=clean_env(SUPERLITE_HOME=str(home)), timeout=120)
    cp.both = cp.stdout + cp.stderr
    return cp


def rows(home):
    p = home / "suite-times.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def test_nested_project_records_clean_checkout(tmp_path):
    root, project, home = make_repo(tmp_path, sub="proj")
    cp = rt_suite(project, home, "--full")
    assert cp.returncode == 0, cp.both
    assert "run_tests: suite time" in cp.stderr, cp.both
    (row,) = rows(home)
    assert Path(row["repo"]) == (root / ".git").resolve()
    assert row["commit"] == git(root, "rev-parse", "HEAD").strip()


def test_nested_project_dirty_sibling_not_recorded(tmp_path):
    root, project, home = make_repo(tmp_path, sub="proj")
    (root / "other.txt").write_text("x", encoding="utf-8")
    cp = rt_suite(project, home, "--full")
    assert cp.returncode == 0, cp.both
    assert "run_tests: suite time" in cp.stderr, cp.both
    assert rows(home) == []


def test_no_base_commit_summary_has_suite_time(tmp_path):
    root, project, home = make_repo(tmp_path, branch="work")
    cp = rt_suite(project, home, "--full")
    assert cp.returncode == 0, cp.both
    assert "no base commit" in cp.stderr, cp.both
    s = json.loads((project / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    st = s["suite_time"]
    assert st["seconds"] > 0
    assert st["base_seconds"] is None and st["base_commit"] is None and st["percent"] is None


# --- from test_testcmd_check_side_key_f_t1_1.py ---------------------------------------------------------------
# F-T1-1: a test-cmd.json holding only "check" keeps the built-in pytest runner and runs the check.

RUN_TESTS_TESTCMD = "run_tests"
ENV_DROP_TESTCMD = ("SUPERLITE_STATE_DIR", "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")


def project_testcmd(tmp_path, check):
    proj = tmp_path / "proj"
    (proj / "tests").mkdir(parents=True)
    (proj / "tests" / "test_a.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    (proj / ".superlite").mkdir()
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps({"check": check}), encoding="utf-8")
    (proj / ".gitignore").write_text(".superlite/\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=proj, check=True, env={k: v for k, v in os.environ.items() if k not in ENV_DROP_TESTCMD})
    return proj


def rt_testcmd(tmp_path, proj):
    env = {**{k: v for k, v in os.environ.items() if k not in ENV_DROP_TESTCMD}, "SUPERLITE_HOME": str(tmp_path / "home"),
           "SUPERLITE_DISK_FLOOR_GB": "0", "SUPERLITE_DISK_WARN_GB": "0"}
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_TESTCMD, "--full"], cwd=proj, env=env, capture_output=True, text=True, timeout=240)


def test_check_only_red(tmp_path):
    proj = project_testcmd(tmp_path, "echo bad; exit 3")
    cp = rt_testcmd(tmp_path, proj)
    both = cp.stdout + cp.stderr
    assert cp.returncode == 1, both
    summary = json.loads((proj / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert any("check failed (exit 3)" in f for f in summary["failures"]), summary
    assert "test-cmd.json ignored" not in cp.stderr


def test_check_only_green(tmp_path):
    proj = project_testcmd(tmp_path, "true")
    cp = rt_testcmd(tmp_path, proj)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "test-cmd.json ignored" not in cp.stderr
    summary = json.loads((proj / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert summary["check"]["exit"] == 0


# --- from test_using_superlite_midsession_1568.py -------------------------------------------------------------

USING = (ROOT_BRAINSTORMING / "skills" / "using-superlite" / "SKILL.md").read_text(encoding="utf-8")
FIRST = "No mode, non-trivial build: `/superlite:start` before any tool.\n"
MID = "Bounded, inline too; a session turning into one: before its first edit.\n"


def test_start_line_covers_bounded_inline_and_mid_session_1568():
    assert FIRST + MID in USING


def test_cut_rules_live_in_their_files_1568():
    assert "Orchestrator: human (approves plan first) or AI" in USING
    assert "2+ tasks: `subagent-driven-development`, inline only if small (one task, few files; say so)." in USING
    wp = (ROOT_BRAINSTORMING / "skills" / "writing-plans" / "SKILL.md").read_text(encoding="utf-8")
    assert "Any build with 2+ tasks runs through `superlite:subagent-driven-development`: load it before writing the plan." in wp
    orch = (ROOT_BRAINSTORMING / "skills" / "subagent-driven-development" / "orchestrator.md").read_text(encoding="utf-8")
    assert "in the same `AskUserQuestion` call as brainstorming's other open questions" in orch


# --- from test_using_superlite_start_first_1034.py ------------------------------------------------------------
# #1034: using-superlite routes a non-trivial request to /superlite:start before any tool.

USING_USING = Path(__file__).resolve().parents[2] / "skills/using-superlite/SKILL.md"
LINE = "No mode, non-trivial build: `/superlite:start` before any tool.\n"
OLD = "First message, no mode, not trivial: `/superlite:start`."


def test_first_line_loads_start_before_any_tool_1034():
    body = USING_USING.read_text(encoding="utf-8").split("---\n", 2)[2]
    assert body.lstrip("\n").startswith(LINE)


def test_old_first_line_is_gone_1034():
    assert OLD not in USING_USING.read_text(encoding="utf-8")


def test_skills_line_keeps_bug_systematic_debugging_1034():
    assert "bug `systematic-debugging`" in USING_USING.read_text(encoding="utf-8")


def test_graphify_wording_1034():
    # #1538: the sentence moved out of using-superlite (1500 cap); SDD Setup keeps the rule
    sdd = USING_USING.parent.parent / "subagent-driven-development" / "SKILL.md"
    assert "`\"$SL\" graphify_gate`" in sdd.read_text(encoding="utf-8")
    assert "Only you run it." in sdd.read_text(encoding="utf-8")


# --- from test_state_hook_rejected_1812.py --------------------------------------------------------------------
# #1812: after `hooks/superlite-state.sh` rejects an inherited SUPERLITE_STATE_DIR or a session binding, it picks the
# folder `state.resolve()` picks: the cwd's `.superlite`, not the launch folder's, and a probe folder outside git with its
# own `.superlite` is rejected as state.foreign_project rejects it.
RC_SNIPPET = r'''input="$1"; . "$2"; superlite_state; printf '%s|%s' "$?" "$SL_SD"'''


def bind(home, sd, sid=SID):
    (home / "sessions").mkdir(parents=True, exist_ok=True)
    (home / "sessions" / sid).write_text(f"{sd}\n", encoding="utf-8")


def _foreign(tmp_path):
    run = fp.checkout(tmp_path / "run")
    return fp.checkout(tmp_path / "other"), fp.run_of(run), run


def test_foreign_env_launch_in_run(tmp_path, monkeypatch):
    cwd, sd, run = _foreign(tmp_path)
    sh, env, _, py = hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch=run)
    assert env == ""
    assert sh == str(cwd / ".superlite") == str(py)


def test_foreign_binding_launch_in_run(tmp_path, monkeypatch):
    cwd, sd, run = _foreign(tmp_path)
    home = tmp_path / "home"
    bind(home, sd)
    sh, env, _, py = hooked(monkeypatch, cwd, home, sid=SID, launch=run)
    assert env == ""
    assert sh == str(cwd / ".superlite") == str(py)


def test_probe_env_ignored(tmp_path, monkeypatch):
    cwd, sd, run = fp._probe(tmp_path)
    sh, env, _, py = hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch=run)
    assert env == ""
    assert sh == str(cwd / ".superlite") == str(py)


def test_probe_binding_skipped(tmp_path, monkeypatch):
    cwd, sd, run = fp._probe(tmp_path)
    home = tmp_path / "home"
    bind(home, sd)
    sh, env, _, py = hooked(monkeypatch, cwd, home, sid=SID, launch=run)
    assert (sh, env) == (str(cwd / ".superlite"), "")
    assert py == cwd / ".superlite"


def test_probe_launch_from_superlite_project_dir(tmp_path, monkeypatch):
    cwd, sd, run = fp._probe(tmp_path)
    sh, env, _, py = hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch=run,
                            launch_var="SUPERLITE_PROJECT_DIR")
    assert env == ""
    assert sh == str(cwd / ".superlite") == str(py)


def test_probe_is_the_launch_folder_keeps_env(tmp_path, monkeypatch):
    cwd, sd, _ = fp._probe(tmp_path)
    sh, env, _, py = hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch=cwd)
    assert sh == env == str(sd)
    assert py == sd


def test_probe_without_launch_keeps_env(tmp_path, monkeypatch):
    cwd, sd, _ = fp._probe(tmp_path)
    sh, env, _, py = hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch_var=None)
    assert sh == env == str(sd)
    assert py == sd


def test_nothing_rejected_keeps_launch(tmp_path, monkeypatch):
    launch = fp.checkout(tmp_path / "launch")
    (launch / "src").mkdir()
    sh, env, _, _ = hooked(monkeypatch, launch / "src", tmp_path / "home", launch=launch)
    assert (sh, env) == (str(launch / ".superlite"), "")


def test_rejected_cwd_in_plugin_skills_keeps_launch(tmp_path, monkeypatch):
    cwd = HOOK_STATE.parents[1] / "skills" / "subagent-driven-development"
    launch = fp.checkout(tmp_path / "launch")
    sd = fp.run_of(launch)
    sh, env, _, py = hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch=launch)
    assert env == ""
    assert sh == str(py)
    if state.worktree_run() is None:  # a plugin checkout that is a linked worktree with its own run resolves to that run
        assert sh == str(launch / ".superlite")


def test_rejected_cwd_owned_by_live_session_returns_1(tmp_path, monkeypatch):
    cwd, sd, run = _foreign(tmp_path)
    (cwd / ".superlite").mkdir()
    (cwd / ".superlite" / "session").write_text("owner-2\n", encoding="utf-8")
    home = tmp_path / "home"
    bind(home, cwd / ".superlite", sid="owner-2")
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PROJECT_DIR", "SUPERLITE_PROJECT_DIR")}
    env.update(PATH="", SUPERLITE_HOME=str(home), SUPERLITE_STATE_DIR=str(sd), CLAUDE_PROJECT_DIR=str(run),
               PWD=str(cwd))
    r = subprocess.run([BASH_STATE, "-c", RC_SNIPPET, "_", json.dumps({"session_id": SID, "cwd": str(cwd)}), str(HOOK_STATE)],
                       capture_output=True, text=True, env=env, cwd=cwd, timeout=60)
    assert (r.stdout, r.stderr) == ("1|", "")


def _stale_owner(tmp_path, bound_to):
    """The rejected cwd's `.superlite` names owner-2, whose binding is `bound_to` (None: no binding file)."""
    cwd, sd, run = _foreign(tmp_path)
    (cwd / ".superlite").mkdir()
    (cwd / ".superlite" / "session").write_text("owner-2\n", encoding="utf-8")
    home = tmp_path / "home"
    if bound_to is not None:
        bind(home, bound_to(cwd), sid="owner-2")
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PROJECT_DIR", "SUPERLITE_PROJECT_DIR")}
    env.update(PATH="", SUPERLITE_HOME=str(home), SUPERLITE_STATE_DIR=str(sd), CLAUDE_PROJECT_DIR=str(run),
               PWD=str(cwd))
    r = subprocess.run([BASH_STATE, "-c", RC_SNIPPET, "_", json.dumps({"session_id": SID, "cwd": str(cwd)}), str(HOOK_STATE)],
                       capture_output=True, text=True, env=env, cwd=cwd, timeout=60)
    return cwd, r


def test_rejected_cwd_owner_without_binding_is_stale(tmp_path):
    cwd, r = _stale_owner(tmp_path, None)
    assert (r.stdout, r.stderr) == (f"0|{cwd / '.superlite'}", "")


def test_rejected_cwd_owner_bound_elsewhere_is_stale(tmp_path):
    cwd, r = _stale_owner(tmp_path, lambda c: c / "elsewhere")
    assert (r.stdout, r.stderr) == (f"0|{cwd / '.superlite'}", "")


def test_no_cd_subshell_on_fast_path(tmp_path, monkeypatch):
    """ENV_SNIPPET wraps `cd` and reports each call on stderr (fd 3), so an empty stderr means no `cd -P` subshell ran."""
    cwd, sd, run = fp._probe(tmp_path)
    sh, env, err, _ = hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch=run)
    assert err == ""
    assert sh == str(cwd / ".superlite")


def test_probe_launch_in_plugin_skills_is_no_launch_folder(tmp_path, monkeypatch):
    """state.session_project skips a launch folder whose `.superlite` lies in the plugin: no launch folder, so the probe keeps env."""
    cwd, sd, _ = fp._probe(tmp_path)
    launch = HOOK_STATE.parents[1] / "skills" / "subagent-driven-development"
    sh, env, _, py = hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch=launch)
    assert sh == env == str(sd)
    assert py == sd


ENV_RC_SNIPPET = r'''input="$1"; . "$2"; superlite_state; printf '%s|%s|%s' "$?" "$SL_SD" "$SL_ENV"'''


def _copied(tmp_path):
    """A plugin copy that is its own checkout (a `.git` folder, no run marker): (hook, plugin skills folder)."""
    plugin = fp.checkout(tmp_path / "plugin")
    (plugin / "hooks").mkdir()
    hook = plugin / "hooks" / "superlite-state.sh"
    hook.write_bytes(HOOK_STATE.read_bytes())
    (plugin / "skills" / "x").mkdir(parents=True)
    return hook, plugin / "skills"


def _run_copied(hook, cwd, cwd_text, env_sd, home, **launch):
    """`SL_SD|SL_ENV` rc line of the copied hook for an input cwd spelled `cwd_text`; `launch` sets CLAUDE_PROJECT_DIR and
    SUPERLITE_PROJECT_DIR (None leaves it unset)."""
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PROJECT_DIR", "SUPERLITE_PROJECT_DIR")}
    env.update(PATH="", SUPERLITE_HOME=str(home), SUPERLITE_STATE_DIR=str(env_sd), PWD=str(cwd))
    env.update({k: str(v) for k, v in launch.items() if v is not None})
    return subprocess.run([BASH_STATE, "-c", ENV_RC_SNIPPET, "_", json.dumps({"session_id": SID, "cwd": str(cwd_text)}),
                           str(hook)], capture_output=True, text=True, env=env, cwd=cwd, timeout=60)


def test_rejected_cwd_in_a_copied_plugin_skills_keeps_launch(tmp_path):
    """A plugin copy outside any linked worktree: the hook (no state.py here) keeps the launch folder for a cwd in its skills.
    The inherited folder differs from the launch folder, so the result shows the rejection."""
    hook, skills = _copied(tmp_path)
    cwd = skills / "x"
    run = fp.checkout(tmp_path / "run")
    inherited = fp.run_of(fp.checkout(tmp_path / "inherited"))
    r = _run_copied(hook, cwd, cwd, inherited, tmp_path / "home", CLAUDE_PROJECT_DIR=run)
    assert r.stdout == f"0|{run / '.superlite'}|", r.stderr


def test_rejected_cwd_in_plugin_skills_uses_superlite_project_dir(tmp_path):
    """state._outside_plugin takes the launch folder from session_project(): SUPERLITE_PROJECT_DIR when CLAUDE_PROJECT_DIR is unset."""
    hook, skills = _copied(tmp_path)
    cwd = skills / "x"
    run = fp.checkout(tmp_path / "run")
    inherited = fp.run_of(fp.checkout(tmp_path / "inherited"))
    r = _run_copied(hook, cwd, cwd, inherited, tmp_path / "home", SUPERLITE_PROJECT_DIR=run)
    assert r.stdout == f"0|{run / '.superlite'}|", r.stderr


def test_rejected_cwd_with_dot_segments_in_plugin_skills_keeps_launch(tmp_path):
    """A cwd spelled `plugin/hooks/../skills/x` lies in the plugin's skills as state.in_plugin sees it."""
    hook, skills = _copied(tmp_path)
    cwd = skills / "x"
    spelled = f"{hook.parent}/../skills/x"
    run = fp.checkout(tmp_path / "run")
    inherited = fp.run_of(fp.checkout(tmp_path / "inherited"))
    r = _run_copied(hook, cwd, spelled, inherited, tmp_path / "home", CLAUDE_PROJECT_DIR=run)
    assert r.stdout == f"0|{run / '.superlite'}|", r.stderr


def test_rejected_probe_cwd_through_symlink_into_plugin_skills_keeps_launch(tmp_path):
    """A probe folder in the plugin's skills reached through a symlink: state.in_plugin resolves it, so the launch folder wins."""
    fp.outside_git(tmp_path)
    hook, skills = _copied(tmp_path)
    (skills / "x" / ".superlite").mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(skills, target_is_directory=True)
    run = fp.checkout(tmp_path / "run")
    inherited = fp.run_of(fp.checkout(tmp_path / "inherited"))
    r = _run_copied(hook, alias / "x", alias / "x", inherited, tmp_path / "home", CLAUDE_PROJECT_DIR=run)
    assert r.stdout == f"0|{run / '.superlite'}|", r.stderr


def test_probe_launch_through_symlink_into_plugin_skills_is_no_launch_folder(tmp_path, monkeypatch):
    """state.session_project resolves a launch folder that is a symlink into the plugin's skills: no launch folder, env kept."""
    cwd, sd, _ = fp._probe(tmp_path)
    alias = tmp_path / "alias"
    alias.symlink_to(HOOK_STATE.parents[1] / "skills" / "subagent-driven-development", target_is_directory=True)
    sh, env, _, py = hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch=alias)
    assert sh == env == str(sd)
    assert py == sd


# --- from test_hooks_state_resolve_1812.py --------------------------------------------------------------------
# #1812 parity for the Python hooks: `superlite.hooks.state.resolve` (the gating checks in hooks/dispatch) picks the folder
# `hooks/superlite-state.sh` picks after a rejected SUPERLITE_STATE_DIR or session binding, and rejects a probe folder
# outside git the way core.state.foreign_project does.
def _py(cwd):
    """(sd, env) of superlite.hooks.state.resolve for the hook input hooked() sends; None for another session's folder."""
    got = hook_state.resolve(json.dumps({"session_id": SID, "cwd": str(cwd)}))
    return None if got is None else (got.sd, got.env)


def _foreign_env(tmp_path, monkeypatch):
    cwd, sd, run = fp.checkout(tmp_path / "other"), fp.run_of(fp.checkout(tmp_path / "run")), tmp_path / "run"
    return cwd, hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch=run)


def _foreign_binding(tmp_path, monkeypatch):
    cwd, sd, run = fp.checkout(tmp_path / "other"), fp.run_of(fp.checkout(tmp_path / "run")), tmp_path / "run"
    bind(tmp_path / "home", sd)
    return cwd, hooked(monkeypatch, cwd, tmp_path / "home", sid=SID, launch=run)


def _probe_env(tmp_path, monkeypatch):
    cwd, sd, run = fp._probe(tmp_path)
    return cwd, hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch=run)


def _probe_binding(tmp_path, monkeypatch):
    cwd, sd, run = fp._probe(tmp_path)
    bind(tmp_path / "home", sd)
    return cwd, hooked(monkeypatch, cwd, tmp_path / "home", sid=SID, launch=run)


def _probe_superlite_project_dir(tmp_path, monkeypatch):
    cwd, sd, run = fp._probe(tmp_path)
    return cwd, hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch=run, launch_var="SUPERLITE_PROJECT_DIR")


def _probe_is_launch(tmp_path, monkeypatch):
    cwd, sd, _ = fp._probe(tmp_path)
    return cwd, hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch=cwd)


def _probe_without_launch(tmp_path, monkeypatch):
    cwd, sd, _ = fp._probe(tmp_path)
    return cwd, hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch_var=None)


def _probe_launch_in_plugin(tmp_path, monkeypatch):
    cwd, sd, _ = fp._probe(tmp_path)
    return cwd, hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch=HOOK_STATE.parents[1] / "skills" / "subagent-driven-development")


def _nothing_rejected(tmp_path, monkeypatch):
    launch = fp.checkout(tmp_path / "launch")
    (launch / "src").mkdir()
    return launch / "src", hooked(monkeypatch, launch / "src", tmp_path / "home", launch=launch)


def _cwd_in_plugin_skills(tmp_path, monkeypatch):
    cwd = HOOK_STATE.parents[1] / "skills" / "subagent-driven-development"
    launch = fp.checkout(tmp_path / "launch")
    return cwd, hooked(monkeypatch, cwd, tmp_path / "home", env_sd=fp.run_of(launch), launch=launch)


CASES = [_foreign_env, _foreign_binding, _probe_env, _probe_binding, _probe_superlite_project_dir, _probe_is_launch,
         _probe_without_launch, _probe_launch_in_plugin, _nothing_rejected, _cwd_in_plugin_skills]


@pytest.mark.parametrize("case", CASES, ids=[c.__name__.lstrip("_") for c in CASES])
def test_python_hook_state_matches_the_shell(tmp_path, monkeypatch, case):
    cwd, (sh, env, _, _) = case(tmp_path, monkeypatch)
    assert _py(cwd) == (sh, env)


def test_rejected_cwd_takes_the_cwd_folder(tmp_path, monkeypatch):
    cwd, (sh, env, _, py) = _foreign_env(tmp_path, monkeypatch)
    assert _py(cwd) == (str(cwd / ".superlite"), "") == (sh, env)
    assert py == cwd / ".superlite"


def test_probe_is_rejected(tmp_path, monkeypatch):
    cwd, (sh, env, _, _) = _probe_env(tmp_path, monkeypatch)
    assert _py(cwd) == (str(cwd / ".superlite"), "") == (sh, env)


@pytest.mark.parametrize("owner_binding", ["here", "here-spelled", "elsewhere", None])
def test_rejected_cwd_live_owner_matches_the_shell(tmp_path, monkeypatch, owner_binding):
    """Another live session owns the rejected cwd's folder only while its binding names that folder (normalized)."""
    cwd, sd, run = fp.checkout(tmp_path / "other"), fp.run_of(fp.checkout(tmp_path / "run")), tmp_path / "run"
    (cwd / ".superlite").mkdir()
    (cwd / ".superlite" / "session").write_text("owner-2\n", encoding="utf-8")
    home = tmp_path / "home"
    target = {"here": cwd / ".superlite", "here-spelled": f"{cwd}/x/../.superlite/", "elsewhere": cwd / "elsewhere"}
    if owner_binding is not None:
        bind(home, target[owner_binding], sid="owner-2")
    monkeypatch.chdir(cwd)
    for var in ("SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "SUPERLITE_PROJECT_DIR"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("PWD", str(cwd))
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(sd))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(run))
    r = subprocess.run([BASH_STATE, "-c", RC_SNIPPET, "_", json.dumps({"session_id": SID, "cwd": str(cwd)}), str(HOOK_STATE)],
                       capture_output=True, text=True, env=dict(os.environ, PATH=""), cwd=cwd, timeout=60)
    rc, sh = r.stdout.split("|")
    got = _py(cwd)
    if owner_binding in ("here", "here-spelled"):
        assert (rc, sh, got) == ("1", "", None)
    else:
        assert (rc, sh) == ("0", str(cwd / ".superlite"))
        assert got == (sh, "")
