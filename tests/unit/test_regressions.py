"""Behaviour that once broke: backlog, fleet roles, the guard, run_tests, incidents and the experiment scripts."""

import ast
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from backlog_fixtures import batch as mk
from helpers import state_probes as fp
from helpers.backlog import b, b1, backlog_run_bk as bk, bk as cli_bk, cli, get, load, locked, put, run, sh, ship
from helpers.hooks import run_hook
from hook_cmd import hook_argv
from superlite.backlog import state as bs
from superlite.core import machine_load, state
from superlite.fleet import report as fr_fleet_review, roles as fr
from superlite.gitops import run_archive, ship_lock as sl
from superlite.guard.judge import judge
from superlite.orchestrator import routing
from superlite.workflow import finish, run_tests
from _fixtures import HOST_VARS

pytestmark = pytest.mark.skipif(os.name == "nt", reason="signals, flock and ps are POSIX only")

@pytest.fixture(autouse=True)
def _isolated_superlite_home(tmp_path, monkeypatch):
    for var in HOST_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "_sl_home"))
    monkeypatch.setenv("SUPERLITE_MACHINE_LIMIT", "0")
    monkeypatch.setenv("SUPERLITE_MACHINE_FLOOR", "0")
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_GB", "0")
    monkeypatch.setenv("SUPERLITE_DISK_WARN_GB", "0")


# --- backlog -------------------------------------------------------------------------------------------------------

def test_start_resume_resets_ship_runs(bk, capsys):
    put(bk, b("B1", ["a.py"], "parked", reason="x", ship_runs=5))
    assert run(capsys, "start", "B1")[0] == 0
    assert get(bk, "B1")["ship_runs"] == 0


def test_start_and_answer_refuse_in_a_fleet_worker(bk, capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W1")
    put(bk, b("B1", ["a.py"]))
    f = tmp_path / "a.json"; f.write_text("{}")
    assert run(capsys, "start")[0] == 2 and not any(c[0] == "spawn" for c in bk.calls)
    assert run(capsys, "answer", "B1", "--file", str(f))[0] == 2
    assert get(bk, "B1")["state"] == "planned"


# --- ship_blocked --------------------------------------------------------------------------------------------------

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


# --- leads_cli -----------------------------------------------------------------------------------------------------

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


def test_bump_twice_does_not_bump_the_version_again(sh, capsys):
    locked(sh, capsys)
    (sh.wt / "scripts" / "bump-version.sh").write_text(""); (sh.wt / "package.json").write_text('{"version": "1.5.8"}')
    (sh.wt / ".version-bump.json").write_text(json.dumps({"files": [{"path": "package.json", "field": "version"}]}))
    bs.update(bs.path(sh.root), lambda d: bs.batch(d, "B1").update({"version": "1.5.8"}))
    sh.calls.clear()
    assert ship(capsys, "B1", "bump") == (0, "B1 version 1.5.8 (already bumped)\n")
    assert not any(c[:2] == ["bash", "scripts/bump-version.sh"] for c in sh.calls)


# --- leads_backlog -------------------------------------------------------------------------------------------------

OWN = {"batch": "B2", "lead": "W2", "agent": "a2", "repo": "o/r"}
HOUR = 3600 * 1000


def test_live_holder_is_never_taken_over_by_age_when_herdr_is_readable(tmp_path):
    p = tmp_path / "locks" / "ship-o-r.lock"
    assert sl.acquire(p, {**OWN, "batch": "B1", "agent": "a1"}, {"a1"}, 0)["acquired"]
    r = sl.acquire(p, OWN, {"a1", "a2"}, 5 * HOUR)
    assert not r["acquired"] and r["holder"]["batch"] == "B1"


# --- fleet_guard ---------------------------------------------------------------------------------------------------

def call(sd, cmd, tool="Bash", **env):
    e = {"SUPERLITE_FLEET_WORKER": "W2", "SUPERLITE_FLEET_ROLE": "lead", "SUPERLITE_STATE_DIR": str(sd), **env}
    return run_hook("block-coordinator-edits", json.dumps({"session_id": "s", "tool_name": tool, "tool_input": {"command": cmd}, "cwd": str(sd.parent)}), e, sd.parent)


@pytest.fixture
def sd(tmp_path):
    d = tmp_path / "proj" / ".superlite"; d.mkdir(parents=True); return d


@pytest.mark.parametrize("cmd", [
    "env -u SUPERLITE_FLEET_WORKER sl backlog decide --file f",
    "env -u SUPERLITE_FLEET_WORKER -u SUPERLITE_FLEET_ROLE /abs/scripts/sl backlog answer --batch B1",
    "$SL backlog start B1", "${SL} backlog   plan --reset", 'bash -c "sl backlog decide --print"',
    "bash -c 'sl backlog start B2'", "python3 /x/scripts/backlog.py decide --file f", "sl 'backlog' \"decide\"",
    "sl back\\log decide", "sl\tbacklog\tdecide", "SL BACKLOG PLAN",
])
def test_lead_and_worker_cannot_run_the_main_session_subcommands(sd, cmd):
    for role in ("lead", "implementer"):
        r = call(sd, cmd, SUPERLITE_FLEET_ROLE=role)
        assert r.returncode == 2 and "main session" in r.stderr, (role, cmd, r.stderr)
    assert call(sd, cmd, tool="PowerShell").returncode == 2


@pytest.mark.parametrize("cmd", ["sl backlog status", "sl backlog wait", "sl backlog ship B1", "ls", "echo planning backlog", "sl backlog planner"])
def test_status_wait_ship_stay_allowed(sd, cmd):
    assert call(sd, cmd).returncode == 0


def test_the_main_session_is_not_judged(sd):
    r = call(sd, "sl backlog decide --file f", SUPERLITE_FLEET_WORKER="")
    assert r.returncode == 0


# --- guard_judge ---------------------------------------------------------------------------------------------------

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"


@pytest.fixture
def proj(tmp_path):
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
def test_a_path_that_only_contains_the_scripts_folder_name_is_judged(proj, cmd):
    # the file may be planted by the coordinator; the judge cannot treat the name as an sl call
    v = _v(proj, cmd)
    assert v is not None and v.kind == "code", cmd


@pytest.mark.parametrize("cmd", [
    'bash "$SL" dispatch implementer t1',
    "$SL run_tests --fast tests/a.py",
    "${SL} run_tests --fast tests/a.py",
    f"{SCRIPTS}/sl run_tests --fast tests/a.py",
    f"bash {SCRIPTS}/sl run_tests --fast tests/a.py",
    f"sh {SCRIPTS}/../scripts/sl run_tests",
])
def test_a_real_sl_call_still_passes(proj, cmd):
    assert _v(proj, cmd) is None, cmd


@pytest.mark.parametrize("mode", ["active", "human"])
@pytest.mark.parametrize("cmd", [
    "ln src/a.py .superlite/a",
    "ln src/a.py docs/plans/a.md",
    "cp -l src/a.py .superlite/a",
    "link src/a.py .superlite/a",
    "ln -t .superlite src/a.py",
])
def test_a_hard_link_to_a_code_file_blocks(proj, cmd, mode):
    assert _v(proj, cmd, mode) is not None, cmd


def test_a_write_through_an_existing_hard_link_blocks(proj):
    os.link(proj + "/src/a.py", proj + "/.superlite/a")
    for cmd in ("echo x >> .superlite/a", "tee .superlite/a", "rm .superlite/a"):
        v = _v(proj, cmd)
        assert v is not None and v.kind == "code", cmd


# --- guard_hook ----------------------------------------------------------------------------------------------------

HOOK = hook_argv("block-coordinator-edits")
_GIT_BASH = r"C:\Program Files\Git\bin\bash.exe"
BASH = _GIT_BASH if os.name == "nt" and os.path.exists(_GIT_BASH) else shutil.which("bash")


@pytest.fixture
def proj_guard_hook(tmp_path):
    p = tmp_path / "proj"
    for d in (".superlite", "docs", "src"):
        (p / d).mkdir(parents=True)
    (p / ".superlite" / "pool.json").write_text("{}")
    (p / ".superlite" / "orchestrator.json").write_text("{}")
    (p / "src" / "app.py").write_text("x = 1\n")
    (p / "docs" / "b.md").write_text("b\n")
    (tmp_path / "home").mkdir()
    return p


def go(proj_guard_hook, tool, tool_input, **env):
    raw = json.dumps({"tool_name": tool, "tool_input": tool_input})
    e = {k: v for k, v in os.environ.items() if k not in ("SUPERLITE_CACHE_DIR", "XDG_CACHE_HOME", "SUPERLITE_PYTHON")}
    e.update({"CLAUDE_PROJECT_DIR": str(proj_guard_hook), "HOME": str(proj_guard_hook.parent / "home"), **env})
    return subprocess.run([BASH, *HOOK], input=raw, capture_output=True, text=True, env=e, cwd=str(proj_guard_hook))


def write(proj_guard_hook, rel, **env):
    return go(proj_guard_hook, "Write", {"file_path": str(proj_guard_hook / rel)}, **env)


def cache_dir(proj_guard_hook):
    return proj_guard_hook.parent / "home" / ".cache" / "superlite"


@pytest.mark.skipif(os.name == "nt", reason="symlinks")
def test_write_through_symlink_to_code_blocks(proj_guard_hook):
    os.symlink("../src/app.py", proj_guard_hook / "docs" / "link.md")
    assert write(proj_guard_hook, "docs/link.md").returncode == 2


def test_write_to_the_cache_blocks_in_every_state(proj_guard_hook):
    path = cache_dir(proj_guard_hook) / "python"
    for active in (True, False):
        pool = proj_guard_hook / ".superlite" / "pool.json"
        pool.write_text("{}") if active else (pool.unlink() if pool.exists() else None)
        r = go(proj_guard_hook, "Write", {"file_path": str(path)})
        assert r.returncode == 2, active
        r = go(proj_guard_hook, "Write", {"file_path": str(cache_dir(proj_guard_hook) / ".." / "superlite" / "python")})
        assert r.returncode == 2, active


# --- hook_order ----------------------------------------------------------------------------------------------------

HOOK_hook_order = SCRIPTS.parents[2] / "hooks" / "superlite-state.sh"
SID = "hook-order-1"
SNIPPET = r'''input="$1"; . "$2"; superlite_state; printf '%s' "$SL_SD"'''
# a `cd` call (the resolved-path subshell) leaves a line on stderr, through fd 3: the hook runs it under `2>/dev/null`
ENV_SNIPPET = (r'''exec 3>&2; cd() { echo "cd $*" >&3; builtin cd "$@"; }; input="$1"; . "$2"; superlite_state; '''
               r'''printf '%s|%s' "$SL_SD" "$SL_ENV"''')


def world(tmp_path):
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
    r = subprocess.run([BASH, "-c", SNIPPET, "_", json.dumps({"session_id": SID, "cwd": str(cwd)}), str(HOOK_hook_order)],
                       capture_output=True, text=True, env=env, cwd=cwd)
    return Path(r.stdout) if r.stdout else None, py


@pytest.mark.parametrize("marker", ["stable.json", "prime.md", "pool.json"])
@pytest.mark.parametrize("sub", ["", "src"])
def test_worktree_run_beats_the_binding(tmp_path, monkeypatch, marker, sub):
    main, wa, other = world(tmp_path)
    (wa / ".superlite").mkdir()
    (wa / ".superlite" / marker).write_text("{}", encoding="utf-8")
    sh, py = both(monkeypatch, tmp_path, wa / sub, other / ".superlite")
    assert py == wa / ".superlite"
    assert sh == py


def hooked(monkeypatch, cwd, home, env_sd=None, sid=None, launch=None):
    monkeypatch.setattr(state, "_ENV_SAID", set())
    monkeypatch.chdir(cwd)
    monkeypatch.setenv("PWD", str(cwd))
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(cwd if launch is None else launch))
    for var in ("SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(var, raising=False)
    if sid:
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", sid)
    if env_sd is not None:
        monkeypatch.setenv("SUPERLITE_STATE_DIR", str(env_sd))
    py = state._abs(state.resolve(strict=False))
    r = subprocess.run([BASH, "-c", ENV_SNIPPET, "_", json.dumps({"session_id": SID, "cwd": str(cwd)}), str(HOOK_hook_order)],
                       capture_output=True, text=True, env=dict(os.environ, PATH=""), cwd=cwd, timeout=60)
    assert r.returncode == 0, r.stderr
    sd, env = r.stdout.split("|")
    return sd, env, r.stderr, py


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


# --- run_tests_signal ----------------------------------------------------------------------------------------------



def test_signal_name_only_outside_kills():
    assert run_tests.signal_name(-11) is None
    assert run_tests.signal_name(134) is None
    assert run_tests.signal_name(-6) is None
    assert run_tests.signal_name(-5) is None
    assert run_tests.signal_name(-9) == "SIGKILL"
    assert run_tests.signal_name(143) == "SIGTERM"
    assert run_tests.signal_name(-1) == "SIGHUP"
    assert run_tests.signal_name(130) == "SIGINT"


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


# --- run_tests_check -----------------------------------------------------------------------------------------------

RUN_TESTS = SCRIPTS / "run_tests.py"
ENV_DROP = ("SUPERLITE_STATE_DIR", "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")


def project(tmp_path, check):
    proj = tmp_path / "proj"
    (proj / "tests").mkdir(parents=True)
    (proj / "tests" / "test_a.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    (proj / ".superlite").mkdir()
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps({"check": check}), encoding="utf-8")
    (proj / ".gitignore").write_text(".superlite/\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=proj, check=True, env={k: v for k, v in os.environ.items() if k not in ENV_DROP})
    return proj


def rt(tmp_path, proj):
    env = {**{k: v for k, v in os.environ.items() if k not in ENV_DROP}, "SUPERLITE_HOME": str(tmp_path / "home"),
           "SUPERLITE_DISK_FLOOR_GB": "0", "SUPERLITE_DISK_WARN_GB": "0"}
    return subprocess.run([sys.executable, str(RUN_TESTS), "--full"], cwd=proj, env=env, capture_output=True, text=True, timeout=240)


def test_check_only_red(tmp_path):
    proj = project(tmp_path, "echo bad; exit 3")
    cp = rt(tmp_path, proj)
    both = cp.stdout + cp.stderr
    assert cp.returncode == 1, both
    summary = json.loads((proj / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert any("check failed (exit 3)" in f for f in summary["failures"]), summary
    assert "test-cmd.json ignored" not in cp.stderr


# --- full_lock -----------------------------------------------------------------------------------------------------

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
r = subprocess.run([sys.executable, script, "--full", "--lock-wait", "20"], cwd=proj, env=env, capture_output=True, text=True)
print(json.dumps({"rc": r.returncode, "err": r.stderr, "secs": time.monotonic() - t0}))
'''


def test_nested_full_run_skips_lock_held_by_ancestor(tmp_path):
    proj = tmp_path / "proj"
    (proj / ".superlite").mkdir(parents=True)
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps(
        {"language": "bash", "test": "echo 'Executed 1 tests, with 0 failures (0 unexpected) in 0.1 (0.1) seconds'"}), encoding="utf-8")
    home = tmp_path / "home"
    env = {**os.environ, "SUPERLITE_HOME": str(home)}
    env.pop("SUPERLITE_FULL_SUITE_LOCK", None)
    out = subprocess.run([sys.executable, "-c", PARENT, str(home / "locks" / "full-suite-shell.lock"), str(SCRIPTS / "run_tests.py"), str(proj)],
                         env=env, capture_output=True, text=True, timeout=60)
    res = json.loads(out.stdout.strip().splitlines()[-1])
    assert res["secs"] < 15, res
    assert res["rc"] == 0, res
    assert "full-suite lock" not in res["err"], res


def test_is_ancestor():
    assert run_tests.is_ancestor(os.getppid()) is True
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    assert run_tests.is_ancestor(child.pid) is False


# --- suite_time ----------------------------------------------------------------------------------------------------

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


def rt_suite_time(cwd, home, *args):
    cp = subprocess.run([sys.executable, str(SCRIPTS / "run_tests.py"), *map(str, args)], cwd=cwd,
                        capture_output=True, text=True, env=clean_env(SUPERLITE_HOME=str(home)), timeout=120)
    cp.both = cp.stdout + cp.stderr
    return cp


def rows(home):
    p = home / "suite-times.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def test_nested_project_dirty_sibling_not_recorded(tmp_path):
    root, project, home = make_repo(tmp_path, sub="proj")
    (root / "other.txt").write_text("x", encoding="utf-8")
    cp = rt_suite_time(project, home, "--full")
    assert cp.returncode == 0, cp.both
    assert "run_tests: suite time" in cp.stderr, cp.both
    assert rows(home) == []


# --- fleet_final ---------------------------------------------------------------------------------------------------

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


# --- fleet_review --------------------------------------------------------------------------------------------------



def test_json_fence_inside_a_summary_string_does_not_cut_the_block():
    """A summary quoting a fence must not make a valid report fall back to UNKNOWN."""
    body = json.dumps({"status": "DONE", "files": [], "tests": "", "findings": [], "summary": "ran ```x``` ok"})
    r = fr_fleet_review.parse("Status: DONE\n```json\n" + body + "\n```\n")
    assert r["valid"] and r["summary"] == "ran ```x``` ok"


# --- log_auto ------------------------------------------------------------------------------------------------------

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


# --- incident ------------------------------------------------------------------------------------------------------

CODE = """
import importlib.util, sys
sys.path[:] = [p for p in sys.path if 'subagent-driven-development' not in p]
spec = importlib.util.spec_from_file_location("_superlite_incident", sys.argv[2])
incident = importlib.util.module_from_spec(spec)
spec.loader.exec_module(incident)
incident.append(sys.argv[1], [incident.make_entry("a.py", 1, "ctx", agent="probe_run")])
"""


def test_incident_loads_by_path_and_appends(tmp_path):
    log = tmp_path / "incidents.jsonl"
    r = subprocess.run([sys.executable, "-c", CODE, str(log), str(SCRIPTS / "incident.py")],
                       cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    lines = log.read_text().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["file"] == "a.py"


# --- slug ----------------------------------------------------------------------------------------------------------

def test_slug_topic_folds_umlauts_and_eszett(tmp_path):
    plan = tmp_path / "p.md"
    plan.write_text("# Größe Übersicht\n", encoding="utf-8")
    assert run_archive._slug_topic(plan) == "grosse-ubersicht"


# --- experiments ---------------------------------------------------------------------------------------------------

EXPERIMENTS = Path(__file__).resolve().parents[2] / "bench" / "experiments"
SCRIPTS_experiments = sorted(p.name for p in EXPERIMENTS.glob("*.py") if p.name != "common.py")  # common.py: the helpers the scripts import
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
    assert {"e2_e6_cache.py", "e4_review.py", "e5_tiers.py", "e8_detail.py"} <= set(SCRIPTS_experiments)


@pytest.mark.parametrize("name", SCRIPTS_experiments)
def test_runs_start_only_under_the_main_guard(name: str) -> None:
    body = ast.parse((EXPERIMENTS / name).read_text(encoding="utf-8")).body
    paid = paid_names(body)
    guards = [n for n in body if is_main_guard(n)]
    top = [n for n in body if not isinstance(n, FUNCS) and not is_main_guard(n)]
    assert not names(top) & paid, f"{name} names {names(top) & paid} at import time"
    assert names(guards) & paid, f"{name}: the main guard starts no run"


# --- graders -------------------------------------------------------------------------------------------------------

GRADER = Path(__file__).resolve().parents[2] / "evals/research-delegation/graders/research-first.md"


def test_grader_counts_bash_and_grep_inspection_and_successful_agent():
    text = GRADER.read_text()
    for tool in ("Bash", "Grep", "Glob"):
        assert tool in text
    assert "successful" in text
