"""PreToolUse hooks end to end: the coordinator edit guard and its Bash judge through the hook, the kill guard,
the researcher and lead guards, the inline worktree and flow guards, and the test-run rewrite."""
from __future__ import annotations

import atexit
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import sys as _sys665
import tempfile
import time
from pathlib import Path, Path as _P665, Path as _Path

import pytest
import pytest as _pt665
from helpers import ENTRY, SCRIPTS
from helpers.hooks import _GIT_BASH, agent_call, BANNED, BASH, fleet, guard, HOOK, offences, run_hook, sd
from hook_cmd import DISPATCH, hook_argv

from superlite.fleet import roles as fleet_roles
from superlite.guard import judge as gj
from superlite.guard import judge as guard_judge
from superlite.guard import lex as guard_lex
from superlite.guard import tools as guard_tools
from superlite.hooks.dispatch import legacy_hooks
from superlite.orchestrator import routing

import _fixtures  # noqa: F401  drops the host vars, sets the disk floor 0 and a git identity, copies the fixtures
from _fixtures import HOST_VARS

# a session home at import: module-level ENV dicts and subprocesses never see the real ~/.superlite (#550)
_SESSION_HOME = tempfile.mkdtemp(prefix="sl-home-")
os.environ["SUPERLITE_HOME"] = _SESSION_HOME
atexit.register(shutil.rmtree, _SESSION_HOME, True)
os.environ["SUPERLITE_GUARD_SECONDS"] = "30"  # the judge's wall-clock budget under suite load (#739)
QUIET = {"SUPERLITE_AUTOCOMMIT": "1", "SUPERLITE_DISK_FLOOR_GB": "0", "SUPERLITE_DISK_WARN_GB": "0",
         "SUPERLITE_DISK_REMEASURE_S": "0", "SUPERLITE_FORECAST_LIVE": "0", "SUPERLITE_MACHINE_LIMIT": "0",
         "SUPERLITE_MACHINE_FLOOR": "0", "SUPERLITE_MCP_CHECK": "0", "SUPERLITE_LEAD_CAP_LIVE": "0",
         "SUPERLITE_IN_PROGRESS_LIVE": "0", "SUPERLITE_AUTH_STATUS_LIVE": "0"}


@pytest.fixture(autouse=True)
def _isolated_superlite_home(tmp_path, monkeypatch):
    """The user's ~/.superlite, real machine load, MCP servers and host session stay out of every test."""
    homes = {"SUPERLITE_HOME": "_sl_home", "SUPERLITE_USER_TEST_CMD": "_user_test_cmd.json",
             "SUPERLITE_DERIVED_DATA_HOME": "_derived_data", "SUPERLITE_SCRATCH_HOME": "_scratch"}
    for k, v in {**QUIET, **{k: str(tmp_path / v) for k, v in homes.items()}}.items():
        monkeypatch.setenv(k, v)
    for var in HOST_VARS:
        monkeypatch.delenv(var, raising=False)



# --- block_coordinator_edits
ROOT = Path(__file__).resolve().parents[2]
@pytest.fixture
def proj(tmp_path):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "pool.json").write_text("{}")
    return tmp_path
def run(proj, tool, tool_input, raw=None, **extra):
    if raw is None:
        raw = json.dumps({"tool_name": tool, "tool_input": tool_input, **extra})
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj)}
    return subprocess.run([BASH, *HOOK], input=raw, capture_output=True, text=True, env=env)
def bash(proj, cmd, tool="Bash"):
    return run(proj, tool, {"command": cmd})
def test_blocks_coordinator_edit_of_source(proj):
    for tool in ("Edit", "Write"):
        r = run(proj, tool, {"file_path": str(proj / "src" / "app.py")})
        assert r.returncode == 2
    assert run(proj, "NotebookEdit", {"notebook_path": str(proj / "a.ipynb")}).returncode == 2
    assert run(proj, "Write", {"file_path": "src/main.rs"}).returncode == 2
    assert run(proj, "Write", {"file_path": str(proj / "pyproject.toml")}).returncode == 2
def test_message_names_fixer_tiers(proj):
    r = run(proj, "Edit", {"file_path": str(proj / "a.go")})
    for s in ("fixer-sonnet", "fixer-sonnet-high", "fixer-opus",
              "F-<Tn>-<n>", ".superlite/fixes/", "implementer-haiku", "fixing.md"):
        assert s in r.stderr
    incidents = (proj / ".superlite" / "incidents.jsonl").read_text().splitlines()
    assert json.loads(incidents[0])["kind"] == "rule-block"
def test_subagent_allowed(proj):
    r = run(proj, "Edit", {"file_path": str(proj / "src" / "app.py")}, agent_id="a1", agent_type="implementer")
    assert r.returncode == 0 and r.stderr == ""
    assert bash(proj, "sed -i s/a/b/ src/app.py").returncode == 2
    r = run(proj, "Bash", {"command": "sed -i s/a/b/ src/app.py"}, agent_id="a1")
    assert r.returncode == 0
def test_allowed_paths(proj):
    for p in ("docs/plans/x/plan.md", "SPEC.md", "SPEC-v2.md", "docs/guide.md", "docs/a/b/c.md",
              ".superlite/progress.md", ".superlite/fixes/F-T1-1.md", ".superlite/briefs/t1.md",
              str(proj / "docs" / "plans" / "p.md"), "/elsewhere/outside/file.py"):
        assert run(proj, "Write", {"file_path": p}).returncode == 0, p
    assert run(proj, "Write", {"file_path": "docs/code.py"}).returncode == 2
def test_inactive_run_allowed(tmp_path):
    assert run(tmp_path, "Edit", {"file_path": str(tmp_path / "a.py")}).returncode == 0
    assert bash(tmp_path, "sed -i s/a/b/ a.py").returncode == 0
def test_stable_json_marker_activates_before_wave_0(tmp_path):
    # lint --stable writes stable.json before Wave 0, so the guard is already on when the skeleton is written.
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "stable.json").write_text("{}")
    assert run(tmp_path, "Write", {"file_path": "pyproject.toml"}).returncode == 2
def test_prime_marker_activates(tmp_path):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "prime.md").write_text("x")
    assert run(tmp_path, "Edit", {"file_path": "a.py"}).returncode == 2
@pytest.mark.parametrize("cmd", [
    "sed -i 's/a/b/' src/app.py",
    "sed -i.bak s/a/b/ src/app.py",
    "perl -pi -e 's/a/b/' src/app.py",
    "echo hi | tee src/app.py",
    "tee -a src/app.py < /dev/null",
    "echo hi > src/app.py",
    "echo hi >> src/app.py",
    "cat > src/app.py <<'EOF'\nprint(1)\nEOF",
    "cat <<EOF > src/app.py\nx\nEOF",
    "python3 -c \"open('src/a.py','w').write('x')\"",
    "node -e \"require('fs').writeFileSync('a.js','x')\"",
    "python - <<'EOF'\nfrom pathlib import Path\nPath('a.py').write_text('x')\nEOF",
    "git apply fix.patch",
    "patch -p1 < fix.patch",
    "mv src/a.py src/b.py",
    "cp /tmp/x.py src/a.py",
    "rm src/a.py",
    "ls && rm -f src/a.py",
    "cp /tmp/x.py src/a.py 2>/dev/null",
    "echo \"multi\nline\" > src/a.py",
    "echo \"x\\\"y\" > src/a.py",
])
def test_blocks_bash_writes(proj, cmd):
    assert bash(proj, cmd).returncode == 2, cmd
def test_blocks_powershell_write(proj):
    assert bash(proj, "'x' | Out-File a.txt > src/a.py", "PowerShell").returncode == 2
@pytest.mark.parametrize("cmd", [
    "cat src/app.py", "grep -rn foo src", "ls -la", "git status", "git log --oneline", "git diff",
    "git commit -m 'fix a > b'", "python3 -m pytest -q", "pytest tests 2>&1 | tail -5",
    "npm test 2>/dev/null", 'bash "$SL" dispatch implementer t1', 'bash "$SL" fix F-T1-1 > .superlite/out.txt',
    "echo hi > .superlite/progress.md", "cat > docs/plans/p.md <<'EOF'\nuse a -> b > c\nEOF",
    "sed -n 1,5p src/app.py", "sed -i s/a/b/ .superlite/progress.md", "echo hi > /dev/null",
    "echo hi > /tmp/x.txt", "cp src/a.py /tmp/a.py", "rm -f /tmp/x", "python3 -c \"print(open('a.py').read())\"",
    "echo \"a > b\"", "tee .superlite/log.txt",
    # Redirects are not cp operands; escaped and multi-line quotes hide their '>'.
    "cp src/a.py /tmp/a.py 2>/dev/null", "grep -E \"href=\\\"[^>]*>\" x.html",
    "grep -c \"<li[^>]*>\nfoo\" x.html",
])
def test_allows_bash_reads_and_safe_writes(proj, cmd):
    r = bash(proj, cmd)
    assert r.returncode == 0, cmd
def test_malformed_input_fails_open(proj):
    for raw in ("", "not json", "[]", json.dumps({"tool_name": "Bash"}),
                json.dumps({"tool_name": "Edit", "tool_input": {}}),
                json.dumps({"tool_name": "Bash", "tool_input": {"command": 5}})):
        r = run(proj, None, None, raw=raw)
        assert r.returncode == 0, raw
        assert r.stdout == "" and r.stderr == ""
def test_other_tools_ignored(proj):
    assert run(proj, "Read", {"file_path": str(proj / "a.py")}).returncode == 0
def test_hooks_json_registers_hook():
    data = legacy_hooks()
    e = data["hooks"]["PreToolUse"][1]
    assert e["matcher"] == ("Edit|Write|NotebookEdit|Bash|PowerShell|Monitor|Agent|mcp__t3-code__delegate_task"
                            "|mcp__t3-code__t3_thread_launch|mcp__t3-code__create_threads")
    assert e["hooks"][0]["command"] == 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/block-coordinator-edits"'
def monitor(proj, cmd):
    return run(proj, "Monitor", {"command": cmd, "description": "watch", "timeout_ms": 300000})
def test_monitor_write_blocked_837(proj):
    r = monitor(proj, "echo hi > src/app.py")
    assert r.returncode == 2 and "src/app.py" in r.stderr
def test_monitor_protected_file_blocked_837(tmp_path):
    (tmp_path / ".superlite").mkdir()   # no pool.json: no run; a protected file blocks in every state
    r = monitor(tmp_path, f"echo x >> {tmp_path.as_posix()}/.superlite/human-replies.jsonl")
    assert r.returncode == 2
def test_monitor_read_only_passes_837(proj):
    r = monitor(proj, "tail -f .superlite/incidents.jsonl | grep --line-buffered rule-block")
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""
def test_monitor_ws_only_passes_837(proj):
    r = run(proj, "Monitor", {"ws": {"url": "wss://events.example.com/stream"}, "description": "events", "timeout_ms": 300000})
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""
def test_monitor_block_row_names_monitor_837(proj):
    assert monitor(proj, "echo hi > src/app.py").returncode == 2
    rows = [json.loads(x) for x in (proj / ".superlite" / "incidents.jsonl").read_text().splitlines()]
    assert any(r["kind"] == "rule-block" and r["tool"] == "Monitor" for r in rows)
    assert not any(r.get("tool") == "Bash" for r in rows)
def test_monitor_backlog_guard_837(proj, monkeypatch):
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W1")
    monkeypatch.setenv("SUPERLITE_FLEET_ROLE", "lead")
    r = monitor(proj, "sl backlog decide B1")
    assert r.returncode == 2 and "runs only in the main session" in r.stderr
    r = monitor(proj, "cat > docs/x.md <<'EOF'\nsl backlog decide\nEOF")
    assert "runs only in the main session" not in r.stderr
def test_hook_has_lf_endings():
    assert b"\r" not in DISPATCH.read_bytes()
def test_typical_allowed_call_is_fast(proj):
    import time
    def best(argv, raw=""):
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj)}
        times = []
        for _ in range(3):
            t = time.perf_counter()
            subprocess.run(argv, input=raw, capture_output=True, text=True, env=env)
            times.append(time.perf_counter() - t)
        return min(times)
    base = best([BASH, "-c", "exit 0"])
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git status && ls src"}})
    for hook_raw in (raw, json.dumps({"tool_name": "Edit", "tool_input": {"file_path": "x"}, "agent_id": "a"})):
        t = best([BASH, *HOOK], hook_raw)
        assert t < max(0.6, base + 0.35), (t, base)
# PIX-837: interpreter writes are judged by their target, not by the interpreter.
@pytest.mark.parametrize("cmd", [
    "python3 - <<'EOF'\nfrom pathlib import Path\np = Path('docs/superpowers/plans/p.md')\np.write_text(p.read_text().replace('a', 'b'))\nEOF",
    "python3 -c \"import json; d=json.load(open('.superlite/pool.json')); open('.superlite/pool.json','w').write(json.dumps(d))\"",
    "python3 -c \"open('docs/superpowers/plans/p.incidents.jsonl','a').write('x')\"",
    "node -e \"require('fs').writeFileSync('/tmp/out.json','x')\"",
])
def test_allows_interpreter_writes_to_allowed_targets(proj, cmd):
    assert bash(proj, cmd).returncode == 0, cmd
@pytest.mark.parametrize("cmd", [
    "python3 -c \"open('.superlite/pool.json','w'); open('src/a.py','w').write('x')\"",
    "python3 - <<'EOF'\nimport sys\nopen(sys.argv[1], 'w').write('x')\nEOF",
])
def test_blocks_interpreter_writes_with_project_or_unknown_targets(proj, cmd):
    assert bash(proj, cmd).returncode == 2, cmd
def test_allows_nested_plans_folders(proj):
    for p in ("docs/superpowers/plans/p.progress.md", "docs/superpowers/plans/p.incidents.jsonl"):
        assert run(proj, "Write", {"file_path": p}).returncode == 0, p
def test_removing_the_state_folder_points_to_orchestrator_end(proj):
    r = bash(proj, "rm -rf .superlite")
    assert r.returncode == 2 and "sl orchestrator end" in r.stderr
# Directory targets of cp/mv/tee are judged by <dir>/<basename of the first source>.
def test_cp_into_state_dir_allowed(proj):
    assert bash(proj, "cp ../../.superlite/test-cmd.json .superlite/").returncode == 0
    assert bash(proj, "mv docs/plans/a.md .superlite/").returncode == 0
def test_mv_source_out_of_project_blocked(proj):
    assert bash(proj, "mv src/a.py .superlite/").returncode == 2
def test_cp_into_source_dir_blocked(proj):
    assert bash(proj, "cp /tmp/x.py src/").returncode == 2
def test_mv_into_existing_source_dir_blocked(proj):
    (proj / "src").mkdir()
    assert bash(proj, "mv /tmp/x.py src").returncode == 2
    assert bash(proj, "mv /tmp/x.py .superlite").returncode == 0
# sys.argv[N] resolves to the interpreter's N-th positional argument.
_ARGV_BODY = "import sys\nopen(sys.argv[1],'w').write('x')\nEOF"
def test_argv_target_through_variable_allowed(proj):
    cmd = "P=docs/plans/p.md; python3 - \"$P\" <<'EOF'\n" + _ARGV_BODY
    assert bash(proj, cmd).returncode == 0
    cmd = "P=docs/plans/p.md; python3 - \"$P\" <<'EOF'\nimport sys\np=sys.argv[1]\nopen(p,'w').write('x')\nEOF"
    assert bash(proj, cmd).returncode == 0
    assert bash(proj, "python3 - docs/plans/p.md <<'EOF'\n" + _ARGV_BODY).returncode == 0
def test_argv_target_to_source_blocked(proj):
    assert bash(proj, "python3 - src/a.py <<'EOF'\n" + _ARGV_BODY).returncode == 2
    assert bash(proj, "P=src/a.py; python3 - \"$P\" <<'EOF'\n" + _ARGV_BODY).returncode == 2
    assert bash(proj, "P=a.py; P=docs/plans/p.md; python3 - \"$P\" <<'EOF'\n" + _ARGV_BODY).returncode == 2
def test_argv_without_argument_still_blocks(proj):
    assert bash(proj, "python3 - <<'EOF'\n" + _ARGV_BODY).returncode == 2
    assert bash(proj, "python3 - docs/plans/p.md <<'EOF'\nimport sys\nopen(sys.argv[2],'w').write('x')\nEOF").returncode == 2
def test_argv_flag_with_value_does_not_shift_positions(proj):
    body = "<<'EOF'\n" + _ARGV_BODY
    assert bash(proj, "python3 -W ignore - src/a.py " + body).returncode == 2
def test_dir_target_judged_against_project_not_cwd(proj, tmp_path_factory):
    (proj / "docs" / "plans").mkdir(parents=True)
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": "cp /tmp/x.md docs/plans"}})
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj)}
    r = subprocess.run([BASH, *HOOK], input=raw, capture_output=True, text=True, env=env,
                       cwd=str(tmp_path_factory.mktemp("elsewhere")))
    assert r.returncode == 0
def test_redirect_not_operand(proj):
    assert bash(proj, "cp a /tmp/b 2>/dev/null").returncode == 0
def test_real_write_stays_blocked(proj):
    assert bash(proj, "cp x src/a.py 2>/dev/null").returncode == 2
def test_escaped_quote_blocked(proj):
    assert bash(proj, 'echo "x\\"y" > src/a.py').returncode == 2
def test_multiline_quote_blocked(proj):
    assert bash(proj, 'echo "multi\nline" > src/a.py').returncode == 2
# ---- #690: the coordinator's scratch folder -------------------------------------------------------------------------
def _srun(proj, tool, tool_input, home, env_extra=None, bash_exe=None):
    env = {k: v for k, v in os.environ.items() if k != "SUPERLITE_STATE_DIR" and not k.startswith("SUPERLITE_FLEET_")}
    env.update({"CLAUDE_PROJECT_DIR": str(proj), "SUPERLITE_HOME": str(home), **(env_extra or {})})
    raw = json.dumps({"tool_name": tool, "tool_input": tool_input})
    return subprocess.run([bash_exe or BASH, *HOOK], input=raw, capture_output=True, text=True, env=env)
@pytest.fixture
def sproj(proj, tmp_path_factory):
    (proj / "src").mkdir()
    (proj / "src" / "a.py").write_text("a\nb\nc\n")
    (proj / ".superlite" / "scratch").mkdir()
    home = tmp_path_factory.mktemp("slhome")
    class P:
        path = proj
        home_dir = home
        scratch = proj / ".superlite" / "scratch"
        def put(self, name, text):
            (self.scratch / name).write_text(text)
        def sh(self, cmd, **kw):
            return _srun(proj, "Bash", {"command": cmd}, home, **kw)
        def tool(self, tool, ti, **kw):
            return _srun(proj, tool, ti, home, **kw)
    return P()
BAD = "open('src/a.py','w').write('y')"
def test_scratch_write_passes(sproj):
    assert sproj.tool("Write", {"file_path": str(sproj.path / ".superlite" / "scratch" / "m.py")}).returncode == 0
    assert sproj.sh("cat > .superlite/scratch/m.py <<'EOF'\nprint(1)\nEOF").returncode == 0
def test_scratch_read_only_script_runs(sproj):
    sproj.put("m.py", "print(sum(1 for _ in open('src/a.py')))")
    sproj.put("t.sh", "wc -l src/a.py")
    assert sproj.sh("python3 .superlite/scratch/m.py").returncode == 0
    assert sproj.sh("python3 .superlite/scratch/m.py > .superlite/scratch/out.txt").returncode == 0
    assert sproj.sh("bash .superlite/scratch/t.sh").returncode == 0
@pytest.mark.parametrize("cmd", [
    "python3 .superlite/scratch/bad.py",
    "python3 {proj}/.superlite/scratch/bad.py",
    "cd src && python3 ../.superlite/scratch/bad.py",
])
def test_scratch_code_writer_blocked(sproj, cmd):
    sproj.put("bad.py", BAD)
    r = sproj.sh(cmd.format(proj=sproj.path))
    assert r.returncode == 2
    # the script writes src/a.py relative to the working directory: after `cd src` the judge resolves src/src/a.py
    assert r.stderr.rstrip("\n").splitlines()[-1] == ("Blocked target: src/src/a.py" if "cd src" in cmd else "Blocked target: src/a.py")
    assert "SL_SCRATCH_" not in r.stderr
def test_scratch_shell_code_writer_blocked(sproj):
    sproj.put("t.sh", "echo y > src/a.py")
    assert sproj.sh("bash .superlite/scratch/t.sh").returncode == 2
def test_scratch_writer_to_scratch_passes(sproj):
    sproj.put("w.py", "open('.superlite/scratch/o.txt','w').write('1')")
    assert sproj.sh("python3 .superlite/scratch/w.py").returncode == 0
def test_scratch_escaping_reaches_judge(sproj):
    head = "print(\"a\tb\", '\\\\', \"\\\"x\\\"\")\n"
    sproj.put("q.py", head + BAD + "\n")
    assert sproj.sh("python3 .superlite/scratch/q.py").returncode == 2
    sproj.put("q.py", head)
    assert sproj.sh("python3 .superlite/scratch/q.py").returncode == 0
    inc = sproj.path / ".superlite" / "incidents.jsonl"
    assert "guard-error" not in (inc.read_text() if inc.exists() else "")
def test_scratch_delimiter_line_in_body(sproj):
    sproj.put("d.py", "SL_SCRATCH_1\n" + BAD + "\n")
    assert sproj.sh("python3 .superlite/scratch/d.py").returncode == 2
def test_scratch_data_file_not_inlined(sproj):
    sproj.put("notes.txt", BAD)
    assert sproj.sh("cat .superlite/scratch/notes.txt").returncode == 0
def test_scratch_symlink_and_oversize_judged(sproj):
    sproj.put("bad.py", BAD)
    try:
        os.symlink(sproj.scratch / "bad.py", sproj.scratch / "link.py")
    except (OSError, NotImplementedError):
        pytest.skip("no symlinks")
    assert sproj.sh("python3 .superlite/scratch/link.py").returncode == 2
    sproj.put("big.py", "# x\n" * 17500 + BAD + "\n")
    r = sproj.sh("python3 .superlite/scratch/big.py")
    assert r.returncode == 2
    assert "over 65536 characters" in r.stderr
def test_scratch_large_script_is_quick(sproj):
    # ~60000 characters in ~2000 lines, each with a double quote and a backslash: the escaping must stay linear
    line = 'x = "ab\\cd"  # ' + "p" * 14
    body = (line + "\n") * 2000
    assert 55000 < len(body) < 65536
    sproj.put("big2.py", body + BAD + "\n")
    start = time.monotonic()
    r = sproj.sh("python3 .superlite/scratch/big2.py")
    assert r.returncode == 2
    assert time.monotonic() - start < 3
def test_scratch_unresolved_block_names_original_command(sproj):
    sproj.put("u.py", "import os\nopen(os.environ['OUT'], 'w').write('1')")
    r = sproj.sh("python3 .superlite/scratch/u.py")
    assert r.returncode == 2
    assert "Blocked command: python3 .superlite/scratch/u.py" in r.stderr.splitlines()
    assert "SL_SCRATCH_" not in r.stderr
def test_scratch_idle_not_judged(sproj):
    (sproj.path / ".superlite" / "pool.json").unlink()
    sproj.put("bad.py", BAD)
    assert sproj.sh("python3 .superlite/scratch/bad.py").returncode == 0
HINT_START = "- A throwaway script (count lines, compare outputs, time a command): write it under "
def _hint_before_after_run(stderr):
    lines = stderr.splitlines()
    hints = [i for i, ln in enumerate(lines) if "throwaway script" in ln]
    assert len(hints) == 1
    assert lines[hints[0] + 1].startswith("- After the run")
    assert ".superlite/scratch/" in lines[hints[0]]
    return lines
def test_scratch_hint_in_write_block(sproj):
    r = sproj.tool("Write", {"file_path": str(sproj.path / "src" / "x.py")})
    assert r.returncode == 2
    _hint_before_after_run(r.stderr)
def test_scratch_hint_in_bash_block(sproj):
    r = sproj.sh("cat > src/x.py <<'EOF'\nprint(1)\nEOF")
    assert r.returncode == 2
    lines = _hint_before_after_run(r.stderr)
    assert lines[-1] == "Blocked target: src/x.py"
def test_scratch_hint_not_in_protected_block(sproj):
    r = sproj.tool("Write", {"file_path": str(sproj.path / ".superlite" / "orchestrator.json")})
    assert r.returncode == 2
    assert "throwaway script" not in r.stderr
def test_scratch_hint_names_outside_state_dir(sproj):
    st = sproj.home_dir / "sessions" / "s1"   # a private state folder: paths are judged against the launch directory
    st.mkdir(parents=True)
    (st / "pool.json").write_text("{}")
    r = sproj.tool("Write", {"file_path": str(sproj.path / "src" / "x.py")},
                   env_extra={"SUPERLITE_STATE_DIR": str(st)})
    assert r.returncode == 2
    assert f"under {st}/scratch/ and" in r.stderr
def test_scratch_inline_quote_in_state_path(sproj):
    st = sproj.home_dir / "sessions" / "it's"   # a quote in the state folder path must survive the heredoc line
    (st / "scratch").mkdir(parents=True)
    (st / "pool.json").write_text("{}")
    (st / "scratch" / "bad.py").write_text(BAD)
    cmd = "python3 '" + str(st).replace("'", "'\\''") + "/scratch/bad.py'"
    r = sproj.sh(cmd, env_extra={"SUPERLITE_STATE_DIR": str(st)})
    assert r.returncode == 2, r.stderr


# --- guard_false_blocks
PY_SRC = "import sys\np = sys.argv[1]\nt = open(p, encoding=\"utf-8\").read()\nopen(p, \"w\", encoding=\"utf-8\").write(t)\nEOF"
def at(proj, cmd, cwd):
    return run(proj, "Bash", {"command": cmd}, cwd=str(cwd))
def worktree(proj, name="wt"):
    wt = proj / ".claude" / "worktrees" / name
    wt.mkdir(parents=True)
    (wt / ".git").write_text(f"gitdir: {proj}/.git/worktrees/{name}\n")
    return wt
def human_proj(tmp_path):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "orchestrator.json").write_text('{"mode": "human", "approved": false}')
    return tmp_path
# Case 1a: a module-qualified pathlib.Path(...) target is a literal like Path(...).
@pytest.mark.parametrize("target,code", [("docs/plans/a.md", 0), ("src/a.py", 2)])
def test_pathlib_path_target_is_read(proj, target, code):
    heredoc = f"python3 - <<'EOF'\nimport pathlib\np=pathlib.Path(\"{target}\"); s=p.read_text()\np.write_text(s)\nEOF"
    assert bash(proj, heredoc).returncode == code
    inline = f"python3 -c \"import pathlib; pathlib.Path('{target}').write_text('x')\""
    assert bash(proj, inline).returncode == code
# Case 1b: a $( ) inside a double-quoted word is judged alone, not with the whole command's quoted words unreadable.
def test_substitution_in_double_quotes_judges_its_body_alone(proj):
    log = "echo \"- dispatched T2 at $(date +%H:%M:%S); waiting: T6\" >> .superlite/progress.md; "
    assert bash(proj, log + "sed -i '' -e 's/^## A/## 1/' -e 's/^## B/## 2/' docs/plans/a.spec.md").returncode == 0
    assert bash(proj, log + "sed -i '' -e 's/a/b/' src/a.py").returncode == 2
    assert bash(proj, "echo \"$(rm src/a.py)\"; sed -i '' -e 's/a/b/' docs/plans/a.md").returncode == 2
# Case 3b: relative targets are judged from the directory the shell is in, inside the project too.
def test_cd_into_state_folder_judges_relative_targets_from_there(proj):
    fixes = proj / ".superlite" / "fixes"
    note = f"cat > F-T5-1.md <<'EOF'\n# F-T5-1\nWhere: Packages/Kit/Sources/A.swift\nEOF"
    assert bash(proj, f"mkdir -p {fixes} && cd {fixes} && {note}").returncode == 0   # folder made by the chain
    fixes.mkdir()
    assert bash(proj, f"cd {fixes} && {note}").returncode == 0
    assert bash(proj, f"cd {fixes}; echo x > F-1.md").returncode == 0
def test_cd_base_applies_only_after_the_cd(proj):
    (proj / ".superlite" / "fixes").mkdir()
    sd = proj / ".superlite"
    assert bash(proj, f"echo x > a.py; cd {sd} && echo y > b.md").returncode == 2
    assert bash(proj, f"cd {sd}/missing; echo x > a.py").returncode == 2   # a failed cd moves nowhere
    (proj / "src").mkdir()
    assert bash(proj, f"cd {proj}/src && echo x > docs/plans/a.md").returncode == 2   # src/docs/plans/a.md
@pytest.mark.parametrize("cmd", [
    # a missing folder: only a pure && chain stops when the cd fails
    "cd /tmp/nope-79 && true; echo x > src/a.py",
    "cd PROJ/.superlite/nope && echo ok || echo x > src/a.py",
    "echo go; cd PROJ/.superlite/nope && true; echo x > src/a.py",
    "! cd PROJ/.superlite/nope && echo x > src/a.py",
    # a cd that may not run moves nothing for sure: later paths are judged from both directories
    "false && cd PROJ/.superlite; echo x > src/a.py",
    "if [ -d /nope ]; then cd PROJ/.superlite; fi; echo x > src/a.py",
    "while false; do cd PROJ/.superlite; done; echo x > src/a.py",
    "a && (cd PROJ/.superlite && b) && echo x > src/a.py",
    # interpreter writer targets after a later cd are judged from both directories
    "true; cd PROJ/src && python3 -c \"open('docs/plans/a.py','w').write('x')\"",
    "true && cd PROJ/src && python3 -c \"open('docs/plans/a.py','w').write('x')\"",
])
def test_uncertain_cd_never_lets_project_code_through(proj, cmd):
    (proj / "src").mkdir()
    assert bash(proj, cmd.replace("PROJ", str(proj))).returncode == 2, cmd
@pytest.mark.parametrize("cmd,cwd", [
    # a relative cd moves nothing for the commands before it or outside its subshell
    ("echo x > src/a.py; cd .superlite", None),
    ("(cd .superlite && ls); echo x > src/a.py", None),
    # patch and git apply after a later cd into the project
    ("true; cd PROJ/src; git apply /tmp/fix.diff", "/tmp"),
    ("true; cd PROJ/src; patch -p1 -i /tmp/x.diff", "/tmp"),
    # a body that changes directory is judged from the project root
    ("bash -c \"cd PROJ/src && echo x > a.py\"", "PROJ/.superlite"),
    ("eval \"cd PROJ/src\"; echo x > a.py", "PROJ/.superlite"),
    ("cd PROJ/.superlite && eval \"cd PROJ/src\" && echo x > a.py", None),
    # loops and functions run a write after the cd
    ("for i in 1 2; do echo x > a.py; cd PROJ/src; done", "/tmp"),
    ("f(){ echo x > a.py; }; cd PROJ/src; f", "PROJ/.superlite"),
    # a voided base still judges from the cwd
    ("echo x > docs/plans/a.md; cd /tmp", "PROJ/src"),
    ("pushd .; echo x > ../a.py", "PROJ/src/pkg"),
    # cd targets that are part quoted or carry an option void the base
    ("true; cd \"$CLAUDE_PROJECT_DIR\"/src; echo x > a.py", "/tmp"),
    ("true; cd -P PROJ/src; echo x > a.py", "/tmp"),
    # an unreadable quoted target never fails open (bash 3.2 rejects a negative substring length)
    ("cd \"$(cat <<'EOF'\n/x\nEOF\n)\"; echo x > src/a.py", None),
])
def test_cd_forms_that_keep_project_code_blocked(proj, cmd, cwd):
    (proj / "src" / "pkg").mkdir(parents=True)
    cmd = cmd.replace("PROJ", str(proj))
    r = at(proj, cmd, cwd.replace("PROJ", str(proj))) if cwd else bash(proj, cmd)
    assert r.returncode == 2, cmd
def test_known_cd_targets_keep_the_start_base(proj, tmp_path_factory):
    outside = tmp_path_factory.mktemp("elsewhere")
    fixes = proj / ".superlite" / "fixes"
    notes = (f"mkdir -p {fixes} && cd {fixes} && cat > F-T5-1.md <<'EOF'\n# F-T5-1\nEOF\n"
             "cat > F-T5-2.md <<'EOF'\n# F-T5-2\nEOF\n")
    assert at(proj, notes, outside).returncode == 0   # the transcript form: the cwd outside the project
    assert at(proj, notes, proj).returncode == 0      # #122: `mkdir -p X && cd X` counts as reaching X
    assert at(proj, notes.replace("mkdir -p", "mkdir"), proj).returncode == 2   # plain mkdir may fail: F-T5-2.md at the root
    assert at(proj, f"echo x; cd {proj}/src; echo y > a.py", outside).returncode == 2
    assert at(proj, f"eval \"cd {proj}/src\"; echo x > a.py", outside).returncode == 2
@pytest.mark.parametrize("cmd,cwd", [
    # an unknown directory: a relative path with .. may climb into the project from anywhere
    ("cd .superlite/fixes && cd .. && echo x > ../src/a.py", None),
    ("pushd .superlite && echo x > ../src/a.py", None),
    ("bash -c \"cd .superlite && echo x > ../src/a.py\"", None),
    ("cd .superlite/fixes && cd .. && python3 -c \"open('../src/a.py','w').write('x')\"", None),
    # env -C and sudo -D run their command elsewhere
    ("env -C PROJ/src tee a.py < /tmp/x", "PROJ/.superlite"),
    ("env -C PROJ/src sh -c 'echo x > a.py'", "PROJ/.superlite"),
    ("sudo -D PROJ/src tee a.py < /tmp/x", "PROJ/.superlite"),
    # a wrapper's own options are not the command it runs
    ("env -i tee src/a.py < /tmp/x", None),
    ("sudo -u root tee src/a.py < /tmp/x", None),
    ("env -u HOME sed -i s/a/b/ src/a.py", None),
])
def test_unknown_directory_forms_stay_blocked(proj, cmd, cwd):
    (proj / ".superlite" / "fixes").mkdir()
    (proj / "src").mkdir()
    cmd = cmd.replace("PROJ", str(proj))
    r = at(proj, cmd, cwd.replace("PROJ", str(proj))) if cwd else bash(proj, cmd)
    assert r.returncode == 2, cmd
def test_project_dir_variable_in_a_cd_target(proj):
    (proj / ".superlite" / "fixes").mkdir()
    assert bash(proj, "cd \"$CLAUDE_PROJECT_DIR/.superlite/fixes\" && echo x > F-1.md").returncode == 0
    assert bash(proj, "cd $CLAUDE_PROJECT_DIR/.superlite/fixes && echo x > F-1.md").returncode == 0
    assert bash(proj, "cd \"${CLAUDE_PROJECT_DIR}/src\" && echo x > a.py").returncode == 2
def test_human_gate_relative_cd_after_a_write(tmp_path):
    proj = human_proj(tmp_path)
    assert bash(proj, "echo x > src/a.py; cd .superlite").returncode == 2
def test_submodule_inside_a_linked_worktree_is_no_worktree_root(proj):
    wt = worktree(proj)
    sub = wt / "vendor" / "lib"
    sub.mkdir(parents=True)
    (sub / ".git").write_text(f"gitdir: {proj}/.git/worktrees/wt/modules/lib\n")
    assert run(proj, "Write", {"file_path": str(sub / "docs" / "plans" / "p.md")}).returncode == 2
def test_quoted_later_cd_moves_the_base(proj):
    fixes = proj / ".superlite" / "fixes"
    assert bash(proj, f"mkdir -p \"{fixes}\" && cd \"{fixes}\" && cat > F-T5-1.md <<'EOF'\nx\nEOF").returncode == 0
    assert bash(proj, f"git status && cd '{fixes}' && echo x > F-1.md").returncode == 0
    (proj / "src").mkdir()
    assert bash(proj, f"git status && cd \"{proj}/src\" && echo x > docs/plans/a.md").returncode == 2
def test_commands_before_a_later_cd_keep_the_cwd(proj):
    (proj / "src").mkdir()
    assert at(proj, f"echo x > docs/plans/a.md && cd {proj} && echo y > docs/plans/b.md", proj / "src").returncode == 2
def test_inside_cwd_and_relative_cd_are_the_base(proj):
    (proj / "src").mkdir()
    (proj / "docs").mkdir()
    assert at(proj, "echo x > progress.md", proj / ".superlite").returncode == 0
    assert at(proj, "echo x > docs/plans/a.md", proj / "src").returncode == 2
    assert bash(proj, "cd docs && echo x > plans/a.md").returncode == 0
    assert bash(proj, "cd src && echo x > a.py").returncode == 2
# Case 2: paths in a linked worktree inside the project are judged from that worktree's root.
def test_linked_worktree_paths_judged_from_its_root(proj):
    wt = worktree(proj)
    assert run(proj, "Write", {"file_path": str(wt / "docs" / "plans" / "p.md")}).returncode == 0
    assert run(proj, "Write", {"file_path": str(wt / "src" / "a.py")}).returncode == 2
    assert run(proj, "Write", {"file_path": ".claude/worktrees/wt/docs/plans/p.md"}).returncode == 0
    assert run(proj, "Write", {"file_path": ".claude/worktrees/wt/.superlite/progress.md"}).returncode == 0
    r = run(proj, "Write", {"file_path": str(wt / ".superlite" / "orchestrator.json")})
    assert r.returncode == 2 and "never written directly" in r.stderr
    assert run(proj, "Write", {"file_path": str(wt / "docs" / ".." / "src" / "a.py")}).returncode == 2
    cmd = "python3 - <<'EOF'\nimport pathlib\np=pathlib.Path(\"docs/plans/a.md\"); s=p.read_text()\np.write_text(s)\nEOF"
    assert at(proj, cmd, wt).returncode == 0
    assert at(proj, cmd.replace("docs/plans/a.md", "src/a.py"), wt).returncode == 2
def test_folder_that_is_no_linked_worktree_keeps_project_paths(proj):
    sub = proj / "vendor" / "lib"
    sub.mkdir(parents=True)
    (sub / ".git").write_text("gitdir: ../../.git/modules/lib\n")   # a submodule, not a worktree
    assert run(proj, "Write", {"file_path": str(sub / "docs" / "plans" / "p.md")}).returncode == 2
    assert run(proj, "Write", {"file_path": str(proj / "plain" / "docs" / "plans" / "p.md")}).returncode == 2
def test_human_gate_allows_review_plan_in_linked_worktree(tmp_path):
    proj = human_proj(tmp_path)
    wt = worktree(proj, "wishes")
    plan = wt / "docs" / "superpowers" / "plans" / "2026-11-03-wishes.review.md"
    assert run(proj, "Write", {"file_path": str(plan)}).returncode == 0
    assert run(proj, "Write", {"file_path": str(wt / "docs" / "plans" / "p.md")}).returncode == 2
    assert run(proj, "Write", {"file_path": str(wt / "src" / "a.py")}).returncode == 2
# Case 3a: a docs.md (Noridocs) in any folder is documentation.
def test_docs_md_anywhere_allowed_during_a_run(proj):
    for p in ("Packages/Kit/Sources/AppFeatures/docs.md", "docs.md", str(proj / "src" / "docs.md")):
        assert run(proj, "Write", {"file_path": p}).returncode == 0, p
    for p in ("Packages/Kit/README.md", "Packages/Kit/mydocs.md", "Packages/Kit/docs.md.bak", "src/docs.md/a.py"):
        assert run(proj, "Write", {"file_path": p}).returncode == 2, p
    cmd = f"cd {proj} && python3 -I - Packages/Kit/Sources/AppFeatures/docs.md <<'EOF'\n" + PY_SRC
    assert bash(proj, cmd).returncode == 0
def test_docs_md_stays_blocked_by_the_human_gate(tmp_path):
    proj = human_proj(tmp_path)
    assert run(proj, "Write", {"file_path": "Packages/Kit/docs.md"}).returncode == 2
# #64 limit 3: a mode-first Path(x).open('w') is a writer call.
@pytest.mark.parametrize("call,code", [
    ("Path('src/a.py').open('w').write('x')", 2), ("Path('src/a.py').open('rb+')", 2),
    ("Path('src/a.py').open(mode='a')", 2), ("Path('docs/plans/a.md').open('w').write('x')", 0),
    ("print(Path('src/a.py').open().read())", 0), ("print(Path('src/a.py').open('r').read())", 0),
])
def test_mode_first_path_open(proj, call, code):
    assert bash(proj, f"python3 -c \"from pathlib import Path; {call}\"").returncode == code
# A cd sent to the background (`cd dir &`) moves nothing the later commands see.
def test_background_cd_moves_nothing(proj):
    assert bash(proj, "cd /tmp & echo x > src/a.py").returncode == 2
    assert bash(proj, "cd /tmp && echo x > a.py").returncode == 0
    assert bash(proj, "sleep 1 & echo x > /tmp/a.txt").returncode == 0
def test_hooks_doc_names_accepted_limits():
    from pathlib import Path
    doc = (Path(__file__).resolve().parents[2] / "docs" / "hooks.md").read_text()
    line = [x for x in doc.splitlines() if x.startswith("- `block-coordinator-edits`")][0]
    for s in ("docs.md", "worktree", "quadratic", "nested quotes"):
        assert s in line, s
# --- #478: arithmetic is no command, redirect or heredoc; only its substitutions run ---------------------------------
def test_dollar_arith_keeps_its_text_and_only_its_substitutions():
    (s,) = guard_lex.split("echo $(( $(date +%s) - start ))")
    assert s.words == ["echo", "$(( $(date +%s) - start ))"] and s.dyn == [False, True]
    assert s.bodies == ["date +%s"] and s.redirects == []
    (s,) = guard_lex.split('echo "t $(( $(date) - s ))s"')
    assert s.words == ["echo", "t $(( $(date) - s ))s"] and s.bodies == ["date"]
    (s,) = guard_lex.split("echo $((a>b)) $((c<<2)) ${x:-$((d>e))}")
    assert s.bodies == [] and s.redirects == [] and s.heredocs == []
def test_arith_command_and_for_header():
    (s,) = guard_lex.split("(( n > 3 ))")
    assert (s.words, s.redirects, s.subshell, s.arith) == ([], [], None, " n > 3 ")
    segs = guard_lex.split("for (( i=0; i>5; i++ )); do :; done")
    assert segs[0].words == ["for"] and segs[0].arith == " i=0; i>5; i++ " and segs[0].subshell is None
    segs = guard_lex.split("if (( $(date +%s) > 3 )); then :; fi")
    assert segs[0].words == ["if"] and segs[0].bodies == ["date +%s"] and segs[0].redirects == []
def test_unbalanced_double_paren_stays_a_substitution_or_group():
    (s,) = guard_lex.split("x=$((echo hi > a) )")
    assert s.bodies == ["(echo hi > a) "]
    (s,) = guard_lex.split("((echo a) )")
    assert s.subshell == "(echo a)" and s.arith is None
def test_unquoted_heredoc_arith_runs_only_its_substitution():
    (s,) = guard_lex.split("cat > /tmp/b99.txt <<EOF\nelapsed $(( $(date +%s) - start ))\nEOF")
    assert s.bodies == ["date +%s"]
@pytest.mark.parametrize("cmd", [
    "start=$(date +%s); sleep 0; echo \"took $(( $(date +%s) - start ))s\"",
    "start=$(date +%s); x=$(( $(date +%s) - start )); echo $x",
    "start=$(date +%s); CI=true Scripts/ci.sh ios-test > /tmp/b99-ci.log 2>&1; code=$?; "
    "echo \"exit=$code seconds=$(( $(date +%s) - start ))\"",
    "echo $((a>b)) $((c<<2))",
    "(( n > 3 )) && echo ok",
    "for (( i=0; i>5; i++ )); do :; done",
    "while (( n > 0 )); do n=$((n-1)); done",
    "start=1; cat > /tmp/b99.txt <<EOF\nelapsed $(( $(date +%s) - start ))\nEOF",
])
def test_arithmetic_is_no_write_target(proj, cmd):
    assert bash(proj, cmd).returncode == 0, cmd
@pytest.mark.parametrize("cmd", [
    "echo $(( $(echo 1 | tee src/a.py) + 1 ))",
    "(( $(echo 1 > src/a.py) ))",
    "echo $(( 1 + 2 )) > src/a.py",
    "x=$((echo hi > src/a.py) )",
    "((echo hi > src/a.py) )",
    "v=.superlite/a; while (( v++ < 3 )); do :; done; echo > $v",
])
def test_arithmetic_keeps_real_writes_blocked(proj, cmd):
    assert bash(proj, cmd).returncode == 2, cmd
# --- #458: a heredoc script writing below tempfile's temp root ---------------------------------------------------
TMP_PROG = "import tempfile, os\nd = tempfile.mkdtemp()\nopen(os.path.join(d, 'a.txt'), 'w').write('x')\n"
def hook_tmpdir(proj, cmd, tmpdir):
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj), "TMPDIR": str(tmpdir)}
    return subprocess.run([BASH, *HOOK], input=raw, capture_output=True, text=True, env=env)
def test_heredoc_script_writing_below_the_temp_root_passes(proj, tmp_path_factory):
    troot, s = tmp_path_factory.mktemp("troot"), tmp_path_factory.mktemp("scratch")
    cmd = f"S={s}; cat > $S/x.py <<'EOF'\n{TMP_PROG}EOF\npython3 $S/x.py"
    assert hook_tmpdir(proj, cmd, troot).returncode == 0
    gettemp = cmd.replace("d = tempfile.mkdtemp()", "d = tempfile.gettempdir()")
    assert hook_tmpdir(proj, gettemp, troot).returncode == 0
    inline = "python3 -c \"" + TMP_PROG.replace("\n", "; ") + "\""
    assert hook_tmpdir(proj, inline, troot).returncode == 0
@pytest.mark.parametrize("change", [
    ("d = tempfile.mkdtemp()", "d = tempfile.mkdtemp(dir='src')"),
    ("import tempfile, os", "import tempfile, os\ntempfile.tempdir = 'src'"),
    ("S=", "export TMPDIR=PROJ/src; S="),
])
def test_temp_root_with_a_named_folder_stays_unknown(proj, tmp_path_factory, change):
    troot, s = tmp_path_factory.mktemp("troot"), tmp_path_factory.mktemp("scratch")
    cmd = f"S={s}; cat > $S/x.py <<'EOF'\n{TMP_PROG}EOF\npython3 $S/x.py"
    cmd = cmd.replace(change[0], change[1], 1).replace("PROJ", str(proj))
    assert hook_tmpdir(proj, cmd, troot).returncode == 2, cmd
def _lex_calls(cmd):
    # #739: calls into guard_lex while it splits cmd, a step count no machine load changes
    calls = 0
    lex = guard_lex.__file__
    def count(frame, event, arg):
        nonlocal calls
        if event == "call" and frame.f_code.co_filename == lex:
            calls += 1
    sys.setprofile(count)
    try:
        guard_lex.split(cmd)
    finally:
        sys.setprofile(None)
    return calls
# F-T1-1: a failing `$((` or command-position `((` is tried as arithmetic once per start index, so nesting does not
# grow exponentially. #739: counted in lexer calls, not wall clock: doubling the depth from 10 to 20 multiplied them
# by 1.9 to 7.1 when measured; an exponential retry multiplies them by about a thousand.
@pytest.mark.parametrize("head,opener,mid,closer", [
    ("echo ", "$(( (", "", ")"),
    ("echo ", "$(( (", "rm src/a.py", ")"),
    ("", "((", "echo a", ")"),
    ("(( ", "$(( (", "", ")"),
    ("", "(( ", "rm src/a.py", ") "),
])
def test_nested_failing_arithmetic_lexes_in_linear_time(head, opener, mid, closer):
    small, big = (_lex_calls(head + opener * n + mid + closer * n) for n in (10, 20))
    assert 0 < small and big <= 16 * small, (small, big)
def test_nested_failing_arithmetic_keeps_the_hook_verdict(proj):
    def verdict(cmd):
        raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj)}
        return subprocess.run([BASH, *HOOK], input=raw, capture_output=True, text=True, env=env, timeout=60).returncode
    assert verdict("echo " + "$(( (" * 40 + ")" * 40) == 2  # nested past the judge's depth: an unknown target, blocked as before
    assert verdict("echo " + "$(( (" * 40 + "echo 1 > src/a.py" + ")" * 40) == 2
# #693: runs the script judge must keep letting through.
def _src(proj):
    (proj / "src").mkdir(exist_ok=True)
    (proj / "src" / "a.py").write_text("x = 1\n")
@pytest.mark.parametrize("cmd", [
    "bash script.sh", "python3 nothere.py", "./nothere.sh", "python3 -m pytest -q", "uv run pytest -q",
])
def test_693_missing_and_module_runs_pass(proj, cmd):
    _src(proj)
    assert bash(proj, cmd).returncode == 0
def test_693_tracked_script_passes(proj):
    _src(proj)
    (proj / "tools").mkdir()
    w = proj / "tools" / "w.sh"
    w.write_text("echo y > src/a.py\n")
    w.chmod(0o755)
    subprocess.run(["git", "init", "-q"], cwd=proj, check=True)
    subprocess.run(["git", "add", "tools/w.sh"], cwd=proj, check=True)
    assert bash(proj, "bash tools/w.sh").returncode == 0
    assert bash(proj, "./tools/w.sh").returncode == 0
def test_693_old_untracked_script_passes(proj, tmp_path_factory):
    import datetime
    import time
    _src(proj)
    now = time.time()
    stamp = datetime.datetime.fromtimestamp(now - 3600, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    t = proj / "t.jsonl"
    t.write_text(json.dumps({"type": "user", "timestamp": stamp}) + "\n")
    old = tmp_path_factory.mktemp("old") / "old.sh"
    old.write_text("echo y > src/a.py\n")
    os.utime(old, (now - 7200, now - 7200))
    assert run(proj, "Bash", {"command": f"bash {old}"}, transcript_path=str(t)).returncode == 0
@pytest.mark.parametrize("cmd", [
    "eval \"$(ssh-agent -s)\"", "eval 'ls'", "eval ls -la", "x='ls docs'; eval \"$x\"",
    "eval \"$(cat)\" <<'EOF'\nls\nEOF",
])
def test_693_eval_forms_pass(proj, cmd):
    _src(proj)
    assert bash(proj, cmd).returncode == 0
def test_693_quoted_tmpdir_with_space_passes(proj, tmp_path_factory):
    _src(proj)
    d = tmp_path_factory.mktemp("tmp") / "a b"  # proj is tmp_path itself: the folder must lie outside it
    d.mkdir()
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": 'echo x > "$TMPDIR/o.txt"'}})
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj), "TMPDIR": str(d)}
    r = subprocess.run([BASH, *HOOK], input=raw, capture_output=True, text=True, env=env)
    assert r.returncode == 0
def test_693_binary_and_activate_pass(proj, tmp_path_factory):
    _src(proj)
    app = tmp_path_factory.mktemp("bin") / "app"
    app.write_bytes(b"\x7fELF" + b"\0" * 64)
    app.chmod(0o755)
    assert bash(proj, f"{app} --version").returncode == 0
    (proj / ".venv" / "bin").mkdir(parents=True)
    (proj / ".venv" / "bin" / "activate").write_text("export X=1\n")
    assert bash(proj, "source .venv/bin/activate").returncode == 0


# --- guard_cd_mention_122
ORCH = "orchestrator.json"
NOTE = "<<'EOF'\n# note\nEOF"
@pytest.fixture
def tree(proj):
    (proj / "src").mkdir()
    (proj / "src" / "a.py").write_text("x\n")
    (proj / ".superlite" / "fixes").mkdir()
    return proj
def at_cdment122(proj, cmd, cwd=None):
    return run(proj, "Bash", {"command": cmd.replace("PROJ", str(proj))}, cwd=str(cwd or proj))
# Item 1a: a cd that starts a later && chain moves the commands after it in that chain.
@pytest.mark.parametrize("cmd", [
    f"echo a; cd PROJ/.superlite/fixes && cat > F.md {NOTE}",
    "echo a; cd PROJ/.superlite/fixes && echo x > F.md",
    "ls; cd .superlite/fixes && echo x > F.md",
    "echo a\ncd PROJ/.superlite/fixes && echo x > F.md",
])
def test_cd_starting_a_later_chain_judges_that_chain_from_its_target(tree, cmd):
    assert at_cdment122(tree, cmd).returncode == 0, cmd
# A cd that starts its chain into an existing folder succeeds: the lines after it are judged from there.
@pytest.mark.parametrize("cmd,code", [
    ("echo a; cd PROJ/.superlite/fixes && true; echo x > F.md", 0),
    ("echo a; cd PROJ/.superlite/fixes; echo x > F.md", 0),
    ("echo a; cd PROJ/.superlite/fixes && true; echo x > ../../src/b.py", 2),
    ("echo a; cd PROJ/src; echo x > b.py", 2),
])
def test_a_sure_cd_moves_the_later_lines(tree, cmd, code):
    assert at_cdment122(tree, cmd).returncode == code, cmd
# Item 1b: `mkdir -p X && cd X` counts as reaching X, for the lines after the chain too.
@pytest.mark.parametrize("cmd", [
    f"mkdir -p .superlite/n && cd .superlite/n && cat > F1.md {NOTE}\ncat > F2.md {NOTE}",
    f"mkdir -p PROJ/.superlite/n && cd PROJ/.superlite/n && cat > F1.md {NOTE}\ncat > F2.md {NOTE}",
    "echo a; mkdir -p PROJ/.superlite/a/b && cd PROJ/.superlite/a && echo x > F.md; echo y > G.md",
    "mkdir -pv .superlite/n && cd .superlite/n; echo y > G.md",
    "mkdir --parents .superlite/n && cd .superlite/n; echo y > G.md",
])
def test_mkdir_p_then_cd_reaches_the_folder(tree, cmd):
    assert at_cdment122(tree, cmd).returncode == 0, cmd
@pytest.mark.parametrize("cmd", [
    f"mkdir -p .superlite/n && cd .superlite/n && cat > F1.md {NOTE}\ncat > F2.md {NOTE}",
    "echo a; cd PROJ/.superlite/fixes && echo x > F.md",
])
def test_cwd_outside_still_passes(tree, tmp_path_factory, cmd):
    assert at_cdment122(tree, cmd, tmp_path_factory.mktemp("out")).returncode == 0, cmd
# A cd that may not run, or may fail, leaves both directories possible for the lines after its chain.
@pytest.mark.parametrize("cmd", [
    "echo a; true && cd PROJ/.superlite/fixes; echo x > a.py",
    "echo a; cd PROJ/.superlite/new && echo x > F.md; echo y > a.py",
    "mkdir .superlite/n && cd .superlite/n && echo x > F.md\necho y > a.py",
    "mkdir -p .superlite/m && cd .superlite/n; echo y > a.py",
    "false && mkdir -p .superlite/n && cd .superlite/n; echo y > a.py",
    "mkdir -p .superlite/f && cd .superlite/f; echo y > a.py",
    "mkdir -p \"$X\" && cd .superlite/n; echo y > a.py",
    # control flow: the cd may not run at all
    "if false; then\ncd PROJ/.superlite/fixes\nfi\necho x > a.py",
    "for d in x; do\ncd PROJ/.superlite/fixes\ndone; echo x > a.py",
    "{ false; } && cd PROJ/.superlite/fixes; echo x > a.py",
    # a line that ends in && or \ joins the next one to its chain
    "false &&\ncd PROJ/.superlite/fixes\necho x > a.py",
    "false && \\\ncd PROJ/.superlite/fixes\necho x > a.py",
    # a cd with more words fails
    "echo a; cd PROJ/.superlite/fixes PROJ/src; echo x > a.py",
])
def test_an_uncertain_cd_never_lets_project_code_through(tree, cmd):
    (tree / ".superlite" / "f").write_text("a file, so mkdir -p fails\n")
    assert at_cdment122(tree, cmd).returncode == 2, cmd
# Commands that can redefine or skip cd, or move the shell unseen, leave case D to the older, stricter judgement.
@pytest.mark.parametrize("cmd", [
    "enable -n cd; cd PROJ/.superlite/fixes; echo x > a.py",
    "shopt -s expand_aliases; alias cd=true\ncd PROJ/.superlite/fixes; echo x > a.py",
    "echo a; cd PROJ/.superlite/fixes; source ./s.sh; echo x > a.py",
    "echo a; cd PROJ/.superlite/fixes; . ./s.sh; echo x > a.py",
    "echo a; cd PROJ/.superlite/fixes; eval \"$X\"; echo x > a.py",
])
def test_cd_redefinitions_and_unseen_moves_are_not_walked(tree, cmd):
    assert at_cdment122(tree, cmd).returncode == 2, cmd
# Final review round 1: earlier commands can remove, lock or block the folder; mkdir -m; wrappers; CDPATH; comments.
@pytest.mark.parametrize("cmd", [
    "chmod 000 .superlite/fixes; cd .superlite/fixes; echo x > a.py",
    "mv .superlite/fixes /tmp/z; cd .superlite/fixes; echo x > a.py",
    "rm -rf PROJ/.superlite/fixes; cd PROJ/.superlite/fixes; echo x > a.py",
    "echo a > .superlite/n; mkdir -p .superlite/n && cd .superlite/n; echo y > a.py",
    "mkdir -p -m 000 .superlite/n && cd .superlite/n; echo y > a.py",
    "mkdir -pm 000 .superlite/n && cd .superlite/n; echo y > a.py",
    "mkdir -p --mode=000 .superlite/n && cd .superlite/n; echo y > a.py",
    "echo a; cd PROJ/.superlite/fixes; command source ./s.sh; echo x > a.py",
    "echo a; cd PROJ/.superlite/fixes; builtin eval \"$X\"; echo x > a.py",
    "echo a; cd PROJ/.superlite/fixes; command -p . ./s.sh; echo x > a.py",
    "trap '. ./s.sh' DEBUG; echo a; cd PROJ/.superlite/fixes; echo x > a.py",
    "export CDPATH=PROJ/src; mkdir -p docs/plans/x src/docs/plans/x && cd docs/plans/x && echo x > a.py",
    "echo a #; cd PROJ/.superlite/fixes\necho x > a.py",
])
def test_round1_a_cd_that_may_fail_or_move_elsewhere_blocks(tree, cmd):
    assert at_cdment122(tree, cmd).returncode == 2, cmd
@pytest.mark.parametrize("cmd", [
    "echo a; ls .superlite; cd PROJ/.superlite/fixes; echo x > F.md",
    "echo a 2>/dev/null; cd PROJ/.superlite/fixes; echo x > F.md",
])
def test_round1_read_only_commands_before_a_sure_cd_pass(tree, cmd):
    assert at_cdment122(tree, cmd).returncode == 0, cmd
def test_round1_a_folder_without_search_permission_is_no_sure_cd(tree):
    nox = tree / ".superlite" / "nox"
    nox.mkdir()
    nox.chmod(0o600)
    try:
        assert at_cdment122(tree, "cd PROJ/.superlite/nox; echo a; cd PROJ/.superlite/nox; echo x > a.py").returncode == 2
        assert at_cdment122(tree, "echo a; mkdir -p PROJ/.superlite/nox/y && cd PROJ/.superlite/nox/y; echo x > a.py").returncode == 2
    finally:
        nox.chmod(0o700)
def test_round1_cdpath_in_the_environment_voids_relative_cds(tree):
    import json
    import os
    import subprocess
    from helpers.hooks import BASH, HOOK
    (tree / "src" / "docs" / "plans" / "x").mkdir(parents=True)
    (tree / "docs" / "plans" / "x").mkdir(parents=True)
    cmd = "echo a; cd docs/plans/x && echo x > a.py"
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(tree)})
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(tree), "CDPATH": f"{tree}/src"}
    assert subprocess.run([BASH, *HOOK], input=raw, capture_output=True, text=True, env=env).returncode == 2
    env.pop("CDPATH")
    assert subprocess.run([BASH, *HOOK], input=raw, capture_output=True, text=True, env=env).returncode == 0
def test_a_redirect_on_the_cd_is_no_extra_word(tree):
    assert at_cdment122(tree, "echo a; cd PROJ/.superlite/fixes 2>/dev/null && echo x > F.md").returncode == 0
# Item 2: the mention rule judges the writer targets; scratch writers that only name the protected files pass.
def scratch_writers(out):
    return [
        f"python3 - <<'EOF'\nfrom pathlib import Path\nd = Path('{out}/.superlite'); d.mkdir(parents=True, exist_ok=True)\n"
        f"(d / '{ORCH}').write_text('{{}}')\nEOF",
        f"python3 - <<'EOF'\nopen('{out}/c.md','w').write('see .superlite/{ORCH}')\nEOF",
        f"python3 -c \"open('{out}/c.md','w').write('see .superlite/{ORCH}')\"",
        f"python3 - <<'EOF'\nt = open('.superlite/{ORCH}').read()\nopen('{out}/c.md','w').write(t)\nEOF",
        f"python3 - <<'EOF'\nt = 'see X'.replace('X', '.superlite/{ORCH}')\nopen('{out}/c.md','w').write(t)\nEOF",
    ]
def idle(tmp_path):
    (tmp_path / ".superlite").mkdir(parents=True)
    return tmp_path
@pytest.mark.parametrize("i", range(5))
def test_scratch_writer_naming_a_protected_file_passes_during_a_run(tree, tmp_path_factory, i):
    cmd = scratch_writers(tmp_path_factory.mktemp("out"))[i]
    assert at_cdment122(tree, cmd).returncode == 0, cmd
@pytest.mark.parametrize("i", range(5))
def test_scratch_writer_naming_a_protected_file_passes_without_a_run(tmp_path, tmp_path_factory, i):
    p = idle(tmp_path)
    cmd = scratch_writers(tmp_path_factory.mktemp("out"))[i]
    assert at_cdment122(p, cmd).returncode == 0, cmd
PROTECTED_WRITERS = [
    f"python3 - <<'EOF'\nopen('PROJ/.superlite/{ORCH}','w').write('{{}}')\nEOF",
    "python3 - <<'EOF'\nopen('.superlite/human-replies.jsonl','a').write('x')\nEOF",
    f"python3 -c \"from pathlib import Path; Path('.superlite/{ORCH}').write_text('x')\"",
    # an unknown target next to the name may be the protected file
    f"python3 - <<'EOF'\np = '.superlite/' + '{ORCH}'\nopen(p, 'w').write('x')\nEOF",
    f"python3 - <<'EOF'\nd = '.superlite'\nopen(f'{{d}}/{ORCH}', 'w').write('x')\nEOF",
    # round 1: a scratch write moved, copied or linked onto the protected file
    f"python3 -c \"open('/tmp/t','w').write('{{}}');import os;os.replace('/tmp/t','.superlite/{ORCH}')\"",
    f"python3 -c \"open('/tmp/t','w').write('{{}}');import shutil;shutil.copy('/tmp/t','.superlite/{ORCH}')\"",
    f"python3 -c \"from pathlib import Path;Path('/tmp/t').write_text('x');Path('/tmp/t').rename('.superlite/{ORCH}')\"",
    f"python3 -c \"from pathlib import Path;Path('/tmp/t').write_text('x');Path('/tmp/t').replace('.superlite/{ORCH}')\"",
    # last review: a read-write open on a parenthesised path, and a replace whose argument holds parentheses
    f"python3 -c \"from pathlib import Path; (Path('.superlite')/'{ORCH}').open('r+').write('{{}}')\"",
    f"python3 -c \"from pathlib import Path; (Path('.superlite')/'{ORCH}').open(mode='rb+').write(b'x')\"",
    f"python3 -c \"from pathlib import Path; Path('/tmp/s').write_text('x'); Path('/tmp/s').replace(Path('.superlite/{ORCH}'))\"",
    f"python3 -c \"from pathlib import Path; p=Path('.superlite/{ORCH}'); Path('/tmp/s').write_text('x'); Path('/tmp/s').replace(str(p))\"",
]
def human(tmp_path):
    (tmp_path / ".superlite").mkdir(parents=True)
    (tmp_path / ".superlite" / ORCH).write_text('{"mode": "human", "approved": false}')
    return tmp_path
@pytest.mark.parametrize("cmd", PROTECTED_WRITERS)
def test_protected_or_unknown_writer_target_blocks_in_every_state(tree, tmp_path_factory, cmd):
    for p in (tree, idle(tmp_path_factory.mktemp("idle")), human(tmp_path_factory.mktemp("human"))):
        r = at_cdment122(p, cmd)
        assert r.returncode == 2, (p, cmd)
        assert "never written directly" in r.stderr, (p, cmd)
def test_a_read_write_open_on_a_parenthesised_path_blocks_during_a_run(tree):
    assert at_cdment122(tree, "python3 -c \"from pathlib import Path; (Path('src')/'a.py').open('r+').write('x')\"").returncode == 2
# Last review: a command word glued to a redirect is still the command word; pushd leaves case D.
@pytest.mark.parametrize("cmd", [
    "rmdir>/dev/null test .superlite/fixes; cd .superlite/fixes; echo x > a.py",
    "rmdir</dev/null true .superlite/fixes; cd .superlite/fixes; echo x > a.py",
    "echo a; cd PROJ/.superlite/fixes; pushd ../../src; echo x > a.py",
])
def test_last_review_glued_redirects_and_pushd_block(tree, cmd):
    assert at_cdment122(tree, cmd).returncode == 2, cmd
def test_a_project_writer_naming_the_file_passes_only_without_a_run(tree, tmp_path_factory):
    cmd = f"python3 -c \"open('src/a.py','w').write('{ORCH}')\""
    assert at_cdment122(idle(tmp_path_factory.mktemp("idle")), cmd).returncode == 0
    r = at_cdment122(tree, cmd)
    assert r.returncode == 2 and "must not write project code" in r.stderr
# Item 3: the docs say where the guard takes the shell's directory from.
def test_hooks_doc_cites_the_cwd_source_and_the_new_rules():
    doc = (ROOT / "docs" / "hooks.md").read_text(encoding="utf-8")
    line = next(x for x in doc.splitlines() if x.startswith("- `block-coordinator-edits`"))
    for needle in ("the new directory after Claude runs `cd`", "`mkdir -p X && cd X`", "names a protected file",
                   "a move, copy or link API next to it"):   # #124 dropped the writer-call condition
        assert needle in line, needle
    assert re.search(r"own `&&` chain", line)


# --- guard_cp_glob_554
def test_cp_md_glob_into_docs(proj):
    (proj / "docs" / "x").mkdir(parents=True, exist_ok=True)
    assert bash(proj, "cp a/*.md docs/x/").returncode == 0
    assert bash(proj, "cp a/*.py docs/x/").returncode == 2
    assert bash(proj, "mv docs/a/*.md docs/x").returncode == 0
    assert bash(proj, "cp a/* docs/x/").returncode == 2


# --- guard_eval_vars_693
JUDGE = "guard_judge"  # a packaged tool: [python, ENTRY, JUDGE]
@pytest.mark.parametrize("cmd", [
    'eval "$(echo rm -rf src)"',
    "eval $(echo rm -rf src)",
    'eval "`echo rm -rf src`"',
    "eval \"$(printf 'rm -rf src')\"",
    "eval \"$(printf '%s ' rm -rf src)\"",
    "x='rm -rf src'; eval \"$x\"",
])
def test_eval_echo_substitution_blocks(proj, cmd):
    r = bash(proj, cmd)
    assert r.returncode == 2, r.stderr
    assert r.stderr.splitlines()[-1] == "Blocked target: src"
@pytest.mark.parametrize("cmd", [
    'eval "$(some-tool --print)"',
    'eval "$Y"',
    'x=$(date); eval "$x"',
    "eval \"$(echo -e 'rm src')\"",
])
def test_eval_unresolved_refused(proj, cmd):
    r = bash(proj, cmd)
    assert r.returncode == 2, r.stderr
    assert "text the guard cannot resolve" in r.stderr
@pytest.mark.parametrize("cmd", [
    "eval 'ls'",
    "eval ls -la",
    'eval "$(echo ls docs)"',
    "x='ls docs'; eval \"$x\"",
    'eval "$(ssh-agent -s)"',
    "eval \"$(cat)\" <<'EOF'\nls\nEOF",
])
def test_eval_still_passes(proj, cmd):
    assert bash(proj, cmd).returncode == 0
def test_eval_cat_heredoc_judged(proj):
    assert bash(proj, "eval \"$(cat)\" <<'EOF'\nrm -rf src\nEOF").returncode == 2
def test_eval_idle_not_judged(proj):
    (proj / ".superlite" / "pool.json").unlink()
    assert bash(proj, 'eval "$(some-tool --print)"').returncode == 0
def _hook(proj, cmd, cwd=None, env_extra=None):
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, **({"cwd": str(cwd)} if cwd else {})})
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj), **(env_extra or {})}
    return subprocess.run([BASH, *HOOK], input=raw, capture_output=True, text=True, env=env)
@pytest.mark.parametrize("var", ["TMPDIR", "CLAUDE_PROJECT_DIR", "PWD"])
def test_unquoted_vars_with_space_unknown(tmp_path, var):
    if var == "CLAUDE_PROJECT_DIR":
        p = tmp_path / "p q"
        p.mkdir()
    else:
        p = tmp_path / "proj"
        p.mkdir()
    (p / ".superlite").mkdir(exist_ok=True)
    (p / ".superlite" / "pool.json").write_text("{}")
    cwd, env = p, {}
    tail = "docs/plans/n.md"
    if var == "TMPDIR":
        spaced = tmp_path / "t d"   # outside the project, so the quoted form writes nothing the guard judges
        spaced.mkdir()
        env["TMPDIR"] = str(spaced)
        tail = "n.txt"
    elif var == "PWD":
        cwd = p / "docs" / "plans" / "a b"
        cwd.mkdir(parents=True)
        tail = "n.md"
    unq = f"echo x > ${var}/{tail}"
    quo = f'echo x > "${var}"/{tail}'
    r = _hook(p, unq, cwd, env)
    assert r.returncode == 2, r.stderr
    assert f"Unresolved word: ${var}/{tail}" in r.stderr   # an unknown word, as for $HOME
    assert _hook(p, quo, cwd, env).returncode == 0
    if var == "TMPDIR":
        plain = tmp_path / "td"
        plain.mkdir()
        assert _hook(p, unq, cwd, {"TMPDIR": str(plain)}).returncode == 0
def test_code_message_carries_scratch_hint(proj):
    cmd = "cat > src/x.py <<'EOF'\nprint(1)\nEOF"
    r = bash(proj, cmd)
    assert r.returncode == 2
    lines = r.stderr.splitlines()
    hints = [i for i, ln in enumerate(lines) if ln.startswith("- A throwaway script")]
    assert len(hints) == 1 and ".superlite/scratch/" in lines[hints[0]]
    assert lines[hints[0] + 1].startswith("- After the run, ")
    j = subprocess.run([sys.executable, "-I", str(ENTRY), JUDGE, "--mode", "active", "--project", str(proj),
                        "--sd", str(proj / ".superlite")],
                       input=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}}),
                       capture_output=True, text=True)
    assert j.returncode == 2
    assert j.stderr.count("- A throwaway script") == 1 and ".superlite/scratch/" in j.stderr
    p = bash(proj, "echo x > .superlite/orchestrator.json")
    assert p.returncode == 2 and "throwaway script" not in p.stderr


# --- guard_false_blocks_554
def test_git_apply_check_reads_only(proj):
    pre = "D=/tmp/x; git diff HEAD --binary > $D/b.patch; "
    assert bash(proj, pre + "git apply --check -R $D/b.patch").returncode == 0
    assert bash(proj, "git apply x.patch").returncode == 2
def test_argv_tuple_unpack(proj):
    body = "import sys\np,img=sys.argv[1],sys.argv[2]\nopen(p,'w').write('x')\nEOF"
    cmd = 'S=/tmp/sc; python3 -I - "$S/copy/A.swift" "$S/q.png" <<\'EOF\'\n' + body
    assert bash(proj, cmd).returncode == 0
    cmd2 = 'python3 -I - "src/A.swift" "/tmp/sc/q.png" <<\'EOF\'\n' + body
    assert bash(proj, cmd2).returncode == 2
def test_fstring_with_unknown_piece_stays_blocked(proj):
    def code(target: str) -> str:
        return "python3 - <<'EOF'\nfrom pathlib import Path\nx='../../src/a'\n" + target + ".write_text(x)\nEOF"
    assert bash(proj, code('Path(f".superlite/plan-parts/{letter}.md")')).returncode == 2
    assert bash(proj, code('Path(f"src/{n}.py")')).returncode == 2
    assert bash(proj, code("Path(f'.superlite/plan-parts/{x}')")).returncode == 2
def test_pins_that_pass_today(proj):
    note = 'echo "Left undone: x" >> .superlite/notes.md; python3 - <<\'EOF\'\nimport json\nprint(json.load(open("docs/plans/a.json")))\nEOF'
    assert bash(proj, note).returncode == 0
    assert bash(proj, "python3 -I - <<EOF\nimport json\nprint(json.load(open('docs/plans/a.json')))\nEOF").returncode == 0
def test_fstring_glob_directly_below_superlite_root_blocks(proj):
    bad = "python3 - <<'EOF'\nimport sys\nfrom pathlib import Path\nx = sys.argv[1]\nPath(f\".superlite/{x}\").write_text('a')\nEOF"
    assert bash(proj, bad).returncode == 2
# --- #664: a git-ignored, unowned path passes as an rm target and as a write target ----------------------------
PLAN_664 = "# Plan\n\n### T1 a\n**Owns:** src/a.py, .build/owned/\n\n### T2 b\n**Owns:** lib/b.py\n"
def _git(p, *a):
    subprocess.run(["git", "-C", str(p), "-c", "user.email=t@t", "-c", "user.name=t", *a], check=True, capture_output=True)
@pytest.fixture
def G(tmp_path):
    p = (tmp_path / "proj").resolve()
    (p / "src").mkdir(parents=True)
    (p / ".superlite").mkdir()
    (p / ".superlite" / "pool.json").write_text("{}")
    (p / "docs" / "plans").mkdir(parents=True)
    plan = p / "docs" / "plans" / "plan.md"
    plan.write_text(PLAN_664)
    (p / "src" / "a.py").write_text("x = 1\n")
    (p / ".gitignore").write_text(".build/\n*.log\ntmp/\n")
    subprocess.run(["git", "init", "-q", str(p)], check=True)
    _git(p, "add", "-A")
    _git(p, "commit", "-q", "-m", "init")
    (p / ".superlite" / "stable.json").write_text(json.dumps({"plan": str(plan), "stable": []}))
    return p
def jg(G, cmd, cwd=None):
    return guard_judge.judge(cmd, cwd=str(cwd or G), project=str(G), mode="active", sds=(str(G / ".superlite"),))
def _files(d, n):
    d.mkdir(parents=True, exist_ok=True)
    for i in range(n):
        (d / f"f{i}").write_text("x")
    return d
def test_rm_ignored_folder_of_2100_files_passes(G):
    _files(G / ".build" / "dd", 2100)
    os.symlink(G / "src" / "a.py", G / ".build" / "dd" / "link")
    os.link(G / "src" / "a.py", G / ".build" / "dd" / "hard")
    for cmd in ("rm -rf .build/dd", "rm -r .build/dd/", "cd .build && rm -rf dd", "rmdir .build/dd"):
        assert jg(G, cmd) is None, cmd
    assert jg(G, "rm .build/dd/hard") is None  # one name of a hard-linked file
    assert jg(G, "unlink .build/dd/f1") is None
    _files(G / "tmp" / "x", 3)
    assert jg(G, "rm -rf tmp") is None
def test_rm_ignored_owned_path_blocks(G):
    _files(G / ".build" / "owned", 3)
    for cmd in ("rm -rf .build/owned", "rm -rf .build"):
        v = jg(G, cmd)
        assert v is not None and v.kind == "code" and v.why == "owned by task T1", cmd
def test_rm_untracked_not_ignored_folder_of_2100_files_blocks(G):
    _files(G / "untr", 2100)
    v = jg(G, "rm -rf untr")
    assert v is not None and v.kind == "code" and v.rel == "untr"
    assert v.why == "not git-ignored; more than 2000 entries"
def test_untracked_not_ignored_folder_reasons(G):
    os.symlink(G / "src" / "a.py", _files(G / "t1", 1) / "l")
    os.link(G / "src" / "a.py", _files(G / "t2", 1) / "h")
    assert jg(G, "rm -r t1") is None
    assert jg(G, "rm -r t2") is None
    assert jg(G, "rm -r src").why == "tracked by git"
def test_redirect_tee_cp_mv_into_ignored_folder_pass(G):
    (G / ".build").mkdir()
    (G / ".build" / "old.log").write_text("x")
    for cmd in ("echo hi > .build/x.log", "xcodebuild test > .build/new/b.log 2>&1", "echo hi | tee .build/t.log",
                "cp src/a.py .build/copy.py", "mv .build/old.log .build/older.log", "echo hi >> run.log",
                "cd .build && echo hi > here.txt"):
        assert jg(G, cmd) is None, cmd
def test_writes_keep_their_blocks(G):
    (G / ".build").mkdir()
    os.link(G / "src" / "a.py", G / ".build" / "hard.log")
    v = jg(G, "echo hi > .build/hard.log")  # a write through a hard link reaches src/a.py
    assert v is not None and v.kind == "code"
    v = jg(G, "echo hi > src/new.py")
    assert v is not None and v.rel == "src/new.py" and v.why == "not git-ignored"
    v = jg(G, "echo hi > src/a.py")
    assert v is not None and v.rel == "src/a.py" and v.why == "tracked by git"
    _files(G / ".build" / "owned", 1)
    v = jg(G, "cp src/a.py .build/owned/f0")
    assert v is not None and v.why == "owned by task T1"
    v = jg(G, "echo hi > .build/*.log")  # a glob target: not housekeeping
    assert v is not None
def test_ignored_folder_holding_a_worktree_blocks(G):
    _git(G, "worktree", "add", "-q", str(G / "tmp" / "wts" / "wt"))
    for cmd in ("rm -rf tmp", "rm -rf tmp/wts", "rm -rf tmp/wts/wt"):
        v = jg(G, cmd)
        assert v is not None and v.why == "holds the linked worktree tmp/wts/wt", cmd
    v = jg(G, "echo hi > tmp/wts/wt/src/a.py")  # tracked in that worktree
    assert v is not None and v.why == "tracked by git"
    assert jg(G, "echo hi > tmp/wts/wt/build.log") is None  # ignored in that worktree too
def test_ignored_folder_holding_the_state_folder_blocks(G):
    sd = _files(G / "tmp" / "state", 1)
    v = guard_judge.judge("rm -rf tmp", cwd=str(G), project=str(G), mode="active", sds=(str(G / ".superlite"), str(sd)))
    assert v is not None and v.why == "holds the run's state folder"
def test_git_and_run_paths_keep_their_rules(G):
    _git(G, "init", "-q", str(G / ".build" / "repo"))
    v = jg(G, "rm -rf .build/repo/.git")
    assert v is not None and v.why == ".git, .superlite and run files keep their own rules"
    assert jg(G, "rm -rf .build/repo") is None  # a nested repository under an ignored folder is build output
def test_no_plan_no_housekeeping(G):
    _files(G / ".build" / "dd", 1)
    (G / ".superlite" / "stable.json").unlink()
    v = jg(G, "rm -rf .build/dd")
    assert v is not None and v.why == "no run plan to read Owns from"
def test_block_prints_why_after_the_refused_line(G, monkeypatch, capsys):
    _files(G / ".build" / "owned", 1)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(
        {"tool_name": "Bash", "tool_input": {"command": "rm -rf .build/owned"}, "cwd": str(G)})))
    rc = guard_judge.main(["--mode", "active", "--project", str(G), "--sd", str(G / ".superlite")])
    lines = capsys.readouterr().err.splitlines()
    assert rc == 2
    k = lines.index(guard_judge.REFUSED.format("rm -rf .build/owned"))
    assert lines[k + 1] == "Not housekeeping: owned by task T1"
    assert lines[-2:] == [f"Absolute target: {G}/.build/owned", "Blocked target: .build/owned"]
# --- #665: $HOME, quoted values with spaces, perl's exec @ARGV, git config in a grep pattern --------------------
@pytest.fixture
def H(tmp_path, monkeypatch):
    p = (tmp_path / "p").resolve()
    (p / "src").mkdir(parents=True)
    (p / "src" / "x.py").write_text("x = 1\n")
    (p / ".superlite").mkdir()
    home = (tmp_path / "home").resolve()
    (home / "Library").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    for name in ("S", "T", "DD", "NOPE_665"):
        monkeypatch.delenv(name, raising=False)
    return str(p)
def jh(cmd, P):
    return guard_judge.judge(cmd, P, P, "active")
def test_home_resolves_like_tilde(H):
    for cmd in ('cp /tmp/x "$HOME/Library/x/x.pdf"', "cp /tmp/x $HOME/Library/x/x.pdf", "cp /tmp/x ${HOME}/Library/x.pdf",
                'T="$HOME/Library/x"; cp /tmp/x "$T/x.pdf"',
                'DD="$HOME/Library/Developer/Xcode/DerivedData"; for d in a b; do rm -rf "$DD/$d"; done'):
        assert jh(cmd, H) is None, cmd
def test_home_inside_the_project_still_blocks(H, monkeypatch):
    v = jh(f'HOME={H}; echo hi > "$HOME/src/y.py"', H)  # an assigned HOME wins
    assert v is not None and v.rel == "src/y.py"
    monkeypatch.setenv("HOME", H)
    v = jh('cp /tmp/x "$HOME/src/x.py"', H)
    assert v is not None and v.rel == "src/x.py"
@pytest.mark.parametrize("value", ["", "rel/home"])
def test_home_unset_or_relative_stays_unknown(H, monkeypatch, value):
    monkeypatch.setenv("HOME", value)
    v = jh("echo hi > $HOME/x.txt", H)
    assert v is not None and v.word == "$HOME/x.txt"
def test_quoted_value_with_spaces_resolves(H, tmp_path):
    out = str((tmp_path / "a b").resolve())
    for cmd in (f'T="{out}/c"; cp /tmp/x "$T/x.pdf"', f'T="{out}"; echo hi > "$T/x.log"',
                'S=/tmp/s; T="$HOME/Library/x/File Provider Storage"; cp "$S/x.pdf" "$T/x.pdf"'):
        assert jh(cmd, H) is None, cmd
def test_unquoted_value_with_spaces_stays_unknown(H, tmp_path):
    v = jh(f'T="{tmp_path}/a b"; cp /tmp/x $T/x.pdf', H)
    assert v is not None and v.word == "$T/x.pdf"
    v = jh(f'T="{tmp_path}/a b"; cp /tmp/x "$T"/$T/x.pdf', H)
    assert v is not None and v.rel == "?"
def test_targets_in_the_project_still_block(H):
    v = jh(f'T="{H}/src/a b"; echo hi > "$T.py"', H)
    assert v is not None and v.rel == "src/a b.py"
    v = jh('cp /tmp/x "$NOPE_665/x.py"', H)
    assert v is not None and v.word == "$NOPE_665/x.py"
def test_perl_alarm_exec_argv_is_judged_by_its_command(H):
    for cmd in ("perl -e 'alarm 30; exec @ARGV' xcrun simctl launch booted x", "perl -e 'alarm 30; exec @ARGV' echo hi",
                "perl -e 'alarm shift; exec @ARGV' 30 echo hi", "perl -E 'alarm 5;exec(@ARGV);' ls"):
        assert jh(cmd, H) is None, cmd
    v = jh("perl -e 'alarm 30; exec @ARGV' rm src/x.py", H)
    assert v is not None and v.rel == "src/x.py"
    v = jh("perl -e 'alarm 30; exec @ARGV' sh -c 'echo hi > src/x.py'", H)
    assert v is not None and v.rel == "src/x.py"
    v = jh("perl -e 'alarm 30; system @ARGV' echo hi", H)  # another program: as today
    assert v is not None and v.rel == "?"
def test_git_lfs_env_with_a_grep_pattern_passes(H):
    assert jh("git lfs env 2>&1 | grep -i -e A -e B -e 'git config filter'", H) is None
    assert jh('git lfs env | grep -e "git config filter"', H) is None
def test_unknown_git_target_names_its_token(H):
    v = jh("git config alias.lfs x; git lfs env", H)
    assert v is not None and v.rel == "?"
    assert v.word == "? (from git: lfs: no git command, read as an alias while the command names git config)"
    v = jh("perl -e 'alarm 30; system @ARGV' echo hi", H)
    assert v.word == "? (from perl: subprocess program is not a string literal)"
# --- only a tracked .gitignore makes a path housekeeping (F-T1-1) and every non-git writer is covered (F-T1-2) ---
def test_exclude_file_ignore_does_not_count(G):
    with open(G / ".git" / "info" / "exclude", "a") as f:
        f.write("gen/\n")
    _files(G / "gen", 2100)  # over the 2000-entry limit of the not-ignored rule
    v = jg(G, "echo hi > gen/new.py")
    assert v is not None and v.why == "not git-ignored"
    v = jg(G, "rm -r gen")
    assert v is not None and v.why.startswith("not git-ignored")
def test_untracked_gitignore_does_not_count(G):
    (G / "extra").mkdir()
    (G / "extra" / ".gitignore").write_text("*.dat\n")
    v = jg(G, "echo hi > extra/a.dat")
    assert v is not None and v.why == "not git-ignored"
def test_negated_pattern_does_not_count(G):
    (G / ".gitignore").write_text(".build/\n*.log\n!keep.log\ntmp/\n")
    _git(G, "add", ".gitignore")
    _git(G, "commit", "-q", "-m", "neg")
    assert jg(G, "echo hi > other.log") is None
    v = jg(G, "echo hi > keep.log")
    assert v is not None and v.why == "not git-ignored"
def test_every_non_git_writer_covers_ignored_paths(G):
    (G / ".build").mkdir()
    (G / ".build" / "x.log").write_text("a")
    assert jg(G, "sed -i '' s/a/b/ .build/x.log") is None
    assert jg(G, "python3 -c \"open('.build/y.log','w')\"") is None
    v = jg(G, "sed -i '' s/a/b/ src/a.py")
    assert v is not None and v.kind == "code"
# --- perl alarm unwrap, deadline, .claude settings, per-command HOME (F-T1-3 .. F-T1-6) ---
def test_perl_alarm_unwrap_keeps_sh_and_switch_readings(H):
    for cmd in ("perl -e 'alarm 30; exec @ARGV' 'echo hi > src/x.py'", "perl -e 'alarm 30; exec @ARGV' -- rm src/x.py"):
        v = jh(cmd, H)
        assert v is not None and v.rel == "src/x.py", cmd
    assert jh("perl -e 'alarm 30; exec @ARGV' -w rm src/x.py", H) is not None
    assert jh("perl -e 'alarm 30; exec @ARGV' -- echo hi", H) is None
    assert jh("perl -e 'alarm 30; exec @ARGV' 'echo hi'", H) is None
def test_housekeeping_past_deadline_runs_no_git(G, monkeypatch):
    ctx = guard_judge._Ctx("rm -rf .build/dd", str(G), "active", (str(G / ".superlite"),))
    ctx.deadline = 0.0
    from types import SimpleNamespace
    v = SimpleNamespace(rel=".build/dd", abs=str(G / ".build" / "dd"), kind="code", why="")
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: calls.append(a))
    assert guard_judge._housekeeping(v, ctx, True) == (False, "git could not tell")
    assert not calls
def test_claude_settings_keep_their_rules(G):
    (G / ".gitignore").write_text(".build/\n*.log\ntmp/\n.claude/\n")
    _git(G, "add", ".gitignore")
    _git(G, "commit", "-q", "-m", "claude")
    (G / ".claude").mkdir()
    (G / ".claude" / "settings.local.json").write_text("{}")
    v = jg(G, "echo '{}' > .claude/settings.local.json")
    assert v is not None and v.why == ".claude settings keep their own rules"
    v = jg(G, "rm -rf .claude")
    assert v is not None and v.why == ".claude settings keep their own rules"
def test_linked_worktree_under_claude_is_judged_from_its_root(G):
    (G / ".gitignore").write_text(".build/\n*.log\ntmp/\n.claude/\n")
    _git(G, "add", ".gitignore")
    _git(G, "commit", "-q", "-m", "claude")
    (G / ".claude" / "worktrees").mkdir(parents=True)
    _git(G, "worktree", "add", "-q", "-b", "wt", ".claude/worktrees/wt")
    _files(G / ".claude" / "worktrees" / "wt" / ".build" / "dd", 3)
    assert jg(G, "rm -rf .claude/worktrees/wt/.build/dd") is None
    v = jg(G, "echo x > .claude/worktrees/wt/.claude/settings.local.json")
    assert v is not None and v.why == ".claude settings keep their own rules"
def test_per_command_home_does_not_reach_a_nested_shell(H, monkeypatch, tmp_path):
    for cmd in ('HOME=$PWD bash -c \'echo hi > "$HOME/src/x.py"\'', "env HOME=src sh -c 'echo hi > $HOME/x.py'"):
        v = jh(cmd, H)
        assert v is not None and v.word.startswith("$HOME/"), cmd
    t = (tmp_path / "tmp").resolve()
    t.mkdir()
    monkeypatch.setenv("TMPDIR", str(t))
    assert jh('bash -c \'echo hi > "$TMPDIR/x.py"\'', H) is None
    v = jh('TMPDIR=src bash -c \'echo hi > "$TMPDIR/x.py"\'', H)
    assert v is not None and v.word.startswith("$TMPDIR/")
def test_env_split_string_skips_leading_assignments(H):  # F-T1-7
    v = jh("env -S 'X=1 rm -rf src'", H)
    assert v is not None and v.rel == "src"
    v = jh("env -S \"HOME=x sh -c 'echo hi > \\$HOME/a'\"", H)
    assert v is not None and v.word.startswith("$HOME/")
def test_bare_cd_and_tilde_loop_use_the_assigned_home(H):  # F-T1-8
    v = jh("HOME=src; cd; rm a.py", H)
    assert v is not None and v.rel in ("src/a.py", "?")
    v = jh("HOME=src cd; rm src/a.py", H)
    assert v is not None and v.rel == "src/a.py"
    v = jh("HOME=src; for d in ~; do echo hi > $d/x; done", H)
    assert v is not None
def test_find_exec_keeps_the_per_command_home(H):  # F-T1-9
    for cmd in ("HOME=$PWD find . -maxdepth 0 -exec sh -c 'rm -rf \"$HOME/src\"' \\;",
                "env HOME=$PWD find . -maxdepth 0 -exec sh -c 'rm -rf \"$HOME/src\"' \\;"):
        v = jh(cmd, H)
        assert v is not None and v.word.startswith("$HOME/"), cmd
def test_cp_r_into_existing_ignored_folder_checks_links_below(G):
    out = G / ".build" / "out"
    (out / "src").mkdir(parents=True)
    os.link(G / "src" / "a.py", out / "src" / "a.py")
    v = jg(G, "cp -r src .build/out")  # writes through the hard link into src/a.py
    assert v is not None and v.why == "hard link a.py", v
    (out / "src" / "a.py").unlink()
    (out / "src").rmdir()
    (out / "src").mkdir()
    os.symlink(G / "src", out / "src" / "lnk")
    v = jg(G, "cp -r src .build/out")  # a folder symlink into the project
    assert v is not None and v.why == "symlink lnk", v
    (out / "src" / "lnk").unlink()
    os.symlink("/tmp", out / "src" / "lnk")  # outside the project: fine
    assert jg(G, "cp -r src .build/out") is None
    assert jg(G, "cp -r src .build/fresh") is None
def test_relative_exclude_file_on_a_tracked_gitignore_elsewhere_does_not_count(G):  # F-T1-11
    (G / "tests" / "keep").mkdir(parents=True)
    (G / "tests" / "keep" / ".gitignore").write_text("*\n")
    _git(G, "add", "-f", "tests/keep/.gitignore")
    _git(G, "commit", "-q", "-m", "keep")
    _git(G, "config", "core.excludesFile", "tests/keep/.gitignore")
    _files(G / "untr", 2100)  # over the limit of the not-ignored rule
    v = jg(G, "echo x > src/new.py")
    assert v is not None and v.why == "not git-ignored", v
    v = jg(G, "rm -rf untr")
    assert v is not None and v.why.startswith("not git-ignored"), v
    assert jg(G, "echo x > tmp/new.log") is None  # the root .gitignore still counts
    assert jg(G, "echo x > tests/keep/new.txt") is None  # a folder holding that .gitignore
def test_link_made_earlier_in_the_command_blocks_later_writes(G):
    (G / ".build").mkdir()
    for cmd in ("ln -s ../src .build/s && echo hi > .build/s/a.py",
                "cp -s src/a.py .build/l && echo hi > .build/l",
                "ln -s ../src .build/s && rm -rf .build/s/",
                "python3 -c \"import os; os.symlink('../src', '.build/s'); open('.build/s/a.py', 'w')\""):
        v = jg(G, cmd)
        assert v is not None and v.kind == "code", cmd
    assert jg(G, "mkdir -p .build/logs && echo hi > .build/logs/b.log") is None
    assert jg(G, "ln -s ../src .build/s") is None
    os.symlink("../src", G / ".build" / "s")
    v = jg(G, "echo hi > .build/s/a.py")
    assert v is not None and v.rel == "src/a.py"
def test_home_with_ifs_character_splits_unquoted_only(H, tmp_path, monkeypatch):
    sp = (tmp_path / "a b").resolve()
    sp.mkdir()
    monkeypatch.setenv("HOME", str(sp))
    assert jh("rm -rf $HOME/x", H) is not None
    assert jh('rm -rf "$HOME/x"', H) is None
    assert jh("echo hi > $HOME/x.log", H) is not None
    assert jh('echo hi > "$HOME/x.log"', H) is None
    monkeypatch.setenv("HOME", str((tmp_path / "home").resolve()))
    assert jh("rm -rf $HOME/x", H) is None
def test_shell_script_written_to_an_ignored_path_is_judged_when_run(G):  # F-T1-15
    body = "cat > .build/x.sh <<'EOF'\nrm -rf src\nEOF\n"
    for run in ("sh .build/x.sh", "bash .build/x.sh", ". .build/x.sh", "source .build/x.sh",
                "chmod +x .build/x.sh && ./.build/x.sh"):
        assert jg(G, body + run) is not None, run
    assert jg(G, "cp tools/run.sh .build/x.sh && sh .build/x.sh") is not None
    assert jg(G, "cat > .build/x.sh <<'EOF'\necho hi > .build/out.log\nEOF\nsh .build/x.sh") is None
    assert jg(G, "sh .build/x.sh") is None  # a script from an earlier call is a follow-up
def test_ignored_target_that_is_a_symlink_into_the_project_blocks(G, tmp_path):  # F-T1-16
    (G / ".build").mkdir()
    os.symlink("../src/a.py", G / ".build" / "l")
    os.symlink("../src", G / ".build" / "s")
    out = tmp_path / "outside"
    out.mkdir()
    os.symlink(out, G / ".build" / "o")
    (G / ".build" / "x.log").write_text("x")
    v = jg(G, "echo x > .build/l")
    assert v is not None and v.why == "symlink", v
    for cmd in ("rm -rf .build/s/", "rm -rf .build/s"):
        v = jg(G, cmd)
        assert v is not None and v.why == "symlink", cmd
    assert jg(G, "rm -rf .build/o") is None
    assert jg(G, "echo x > .build/x.log") is None


# --- guard_fix_brief_603
FIX = ("- Fix: give a fixer a finding id F-<Tn>-<n>, tiered per skills/subagent-driven-development/fixing.md: known cause, "
       "one module -> fixer-sonnet; cross-module -> fixer-sonnet-high; unknown cause -> fixer-opus. A brief you write by "
       "hand goes to .superlite/briefs/fix-<id>.md (`sl findings route` writes them for you); .superlite/fixes/<id>.md "
       "holds only the note the fixer writes itself.")
def test_hook_fix_line(proj):  # noqa: F811
    r = run(proj, "Edit", {"file_path": str(proj / "src" / "app.py")})
    assert r.returncode == 2
    assert [ln for ln in r.stderr.splitlines() if ln.startswith("- Fix:")] == [FIX]
def test_judge_fix_line_matches_the_hook():
    assert [ln for ln in guard_judge.MESSAGES["code"] if ln.startswith("- Fix:")] == [FIX]


# --- guard_folder_change_750
FOLDER = "subprocess folder option (cwd, chdir, proc_open cwd) is not followed"
SHELL = "shell text changes folder (cd, pushd, popd)"
CP = "require('child_process')"
def t(*words):
    return guard_tools.targets(list(words))
@pytest.mark.parametrize("code", [
    f"{CP}.execSync('rm a.py', {{cwd: 'src'}})",
    f"const o = {{cwd: 'src'}}; {CP}.execSync('rm a.py', o)",
    f"{CP}.spawnSync('rm', ['a.py'], {{cwd: 'src'}})",
])
def test_js_cwd_makes_relative_unknown(code):
    assert t("node", "-e", code) == ["?"]
    assert guard_tools.unresolved() == FOLDER
def test_js_cwd_absolute_target_stays():
    assert t("node", "-e", f"{CP}.execSync('rm /abs/a.py', {{cwd: 'src'}})") == ["/abs/a.py"]
def test_js_process_cwd_call_changes_nothing():
    assert t("node", "-e", f"const d = process.cwd(); {CP}.execSync('rm a.py')") == ["a.py"]
@pytest.mark.parametrize("code", [
    'system("rm a.py", chdir: "src")',
    'require "open3"; Open3.capture2("rm a.py", chdir: "src")',
])
def test_ruby_chdir_makes_relative_unknown(code):
    assert t("ruby", "-e", code) == ["?"]
@pytest.mark.parametrize("code,want", [
    ('proc_open("rm a.py", [], $p, "src");', ["?"]),
    ('proc_open("rm a.py", [], $p, null);', ["a.py"]),
    ('proc_open("rm a.py", [], $p);', ["a.py"]),
])
def test_php_proc_open_cwd(code, want):
    assert t("php", "-r", code) == want
@pytest.mark.parametrize("code", [
    'import os; os.system("cd src && rm a.py")',
    'import subprocess; subprocess.run("cd src; rm a.py", shell=True)',
    'import subprocess; subprocess.run(["sh", "-c", "pushd src; rm a.py"])',
    'import os; os.system("(cd src && touch b) ; rm a.py")',
    'import os; os.system("{ cd src; } ; rm a.py")',
])
def test_cd_in_shell_text(code):
    out = t("python3", "-c", code)
    assert "?" in out and "a.py" not in out
    assert guard_tools.unresolved() == SHELL
def test_cd_after_target_and_absolute_target():
    assert t("python3", "-c", 'import os; os.system("rm a.py && cd src")') == ["a.py"]
    assert t("python3", "-c", 'import os; os.system("cd src && rm /abs/a.py")') == ["/abs/a.py"]
def test_cd_in_ruby_and_perl_shell_text():
    assert t("ruby", "-e", "`cd src && rm a.py`") == ["?"]
    assert t("perl", "-e", 'system("cd src && rm a.py")') == ["?"]
def test_python_cwd_literal_unchanged():
    assert t("python3", "-c", 'import subprocess; subprocess.run(["rm", "a.py"], cwd="src")') == ["src/a.py"]
def test_no_state_leaks_into_next_call():
    t("python3", "-c", 'import os; os.system("cd src && rm a.py")')
    t("node", "-e", f"{CP}.execSync('rm a.py', {{cwd: 'src'}})")
    assert t("python3", "-c", 'import os; os.system("rm a.py")') == ["a.py"]
    assert guard_tools.unresolved() == ""
    assert t("node", "-e", f"{CP}.execSync('rm a.py')") == ["a.py"]
def test_bash_walk_keeps_cd_reading(proj):  # noqa: F811
    r = bash(proj, "bash -c 'cd .superlite && rm -f x.txt'")  # the start commit's verdict: the judge's own walk, not guard_tools' shell text
    assert r.returncode == 2 and "Blocked target: x.txt" in r.stderr
    assert "folder (cd, pushd, popd)" not in r.stderr
@pytest.mark.parametrize("code", [
    'import os; os.system("if true; then cd src; fi; rm a.py")',
    'import os; os.system("for i in 1; do cd src; done; rm a.py")',
    'import os; os.system("! cd src; rm a.py")',
])
def test_cd_after_shell_keyword(code):
    assert t("python3", "-c", code) == ["?"]
def test_python_newline_escape_in_shell_text_splits_commands():
    assert t("python3", "-c", 'import os; os.system("cd src\\nrm a.py")') == ["?"]
    assert t("python3", "-c", 'import os; os.system("rm a.py\\nrm b.py")') == ["a.py", "b.py"]
def test_python_tab_escape_is_a_separator_not_a_letter():
    out = t("python3", "-c", 'import os; os.system("rm a\\tb.py")')
    assert out in (["a", "b.py"], ["?"])
def test_python_raw_string_keeps_its_backslashes():
    assert t("python3", "-c", 'import os; os.system(r"rm a\\nrm b.py")') == ["anrm", "b.py"]
def test_python_unreadable_escape_is_unknown():
    assert t("python3", "-c", 'import os; os.system("rm \\N{DIGIT ONE}.py")') == ["?"]
def test_node_newline_escape_in_shell_text():
    assert t("node", "-e", f"{CP}.execSync(\"cd src\\nrm a.py\")") == ["?"]
    assert t("node", "-e", f"{CP}.execSync(\"rm a.py\\nrm b.py\")") == ["a.py", "b.py"]
def test_node_process_chdir_makes_relative_unknown():
    assert t("node", "-e", f"process.chdir('src'); {CP}.execSync('rm a.py')") == ["?"]
    assert guard_tools.unresolved() == FOLDER
def test_perl_chdir_makes_relative_unknown():
    assert t("perl", "-e", 'chdir("src"); system("rm a.py")') == ["?"]
@pytest.mark.parametrize("code", [
    's = "docs/x"; from cfg import s; open(s + "/a.py", "w")',
    's = "docs/x"; import cfg as s; open(s + "/a.py", "w")',
    's = "docs/x"\nif 1: from cfg import s\nopen(s + "/a.py", "w")',
    's = "docs/x"\ntry: import cfg as s\nexcept Exception: pass\nopen(s + "/a.py", "w")',
])
def test_python_one_liner_import_rebinds_name(code):
    assert "?" in t("python3", "-c", code)
def test_git_shell_alias_cd_makes_relative_unknown():
    assert t("git", "-c", "alias.x=!cd src && rm a.py", "x") == ["?"]
@pytest.mark.parametrize("code", [
    f"{CP}.execSync(\"rm \\a.py\")",
    f"{CP}.execSync(\"rm \\e.py\")",
])
def test_js_has_no_bell_or_escape_letter_escapes(code):
    assert t("node", "-e", code) == ["?"]
def test_js_reads_its_own_escapes():
    assert t("node", "-e", f"{CP}.execSync(\"rm \\x41.py\")") == ["A.py"]
    assert t("node", "-e", f"{CP}.execSync(\"rm \\u0041.py\")") == ["A.py"]
    assert t("node", "-e", f"{CP}.execSync(\"rm \\u{{41}}.py\")") == ["A.py"]
@pytest.mark.parametrize("code,want", [
    ('shell_exec("rm \\a.py");', ["?"]),
    ('shell_exec("rm \\u0041.py");', ["?"]),
    ('shell_exec("rm \\b.py");', ["?"]),
    ('shell_exec("rm A.py");', ["A.py"]),
    ('shell_exec("rm \\u{41}.py");', ["A.py"]),
    ('shell_exec("rm \\x41.py");', ["A.py"]),
])
def test_php_escape_table(code, want):
    assert t("php", "-r", code) == want
@pytest.mark.filterwarnings("ignore::SyntaxWarning")  # the judged code itself holds the invalid escape `\u` in a bytes literal
def test_python_bytes_literal_has_no_unicode_escape():
    assert t("python3", "-c", 'import os; os.system(b"rm \\u0041.py")') == ["?"]
    assert t("python3", "-c", 'import os; os.system("rm \\u0041.py")') == ["A.py"]
    assert t("python3", "-c", 'import os; os.system(b"rm \\x41.py")') == ["A.py"]
def test_perl_case_modifier_escape_is_unknown():
    assert t("perl", "-e", 'system("rm \\u\\x61.py");') == ["?"]
    assert t("perl", "-e", 'system("rm \\x61.py");') == ["a.py"]
def test_ruby_escape_table():
    assert t("ruby", "-e", 'system("rm \\x61.py")') == ["a.py"]
    assert t("ruby", "-e", 'system("rm \\q.py")') == ["?"]
@pytest.mark.parametrize("code", [
    'import os; os.system("if cd src; then rm a.py; fi")',
    'import os; os.system("while cd src; do rm a.py; done")',
    'import os; os.system("until cd src; do rm a.py; done")',
    'import os; os.system("eval cd src; rm a.py")',
    'import os; os.system("eval \\"cd src\\"; rm a.py")',
    'import os; os.system("{ cd src; rm a.py; }")',
])
def test_cd_after_any_control_word_or_in_eval(code):
    assert t("python3", "-c", code) == ["?"]


# --- guard_git_archive
@pytest.fixture
def tree_gitarch(proj):
    (proj / "src").mkdir()
    (proj / "src" / "a.py").write_text("x\n")
    (proj / "docs" / "plans").mkdir(parents=True)
    (proj / "docs" / "plans" / "p.md").write_text("x\n")
    return proj
@pytest.mark.parametrize("cmd", [
    "git checkout -- src/a.py",
    "git checkout HEAD -- src/a.py",
    "git checkout .",
    "git checkout HEAD~1 src/a.py",
    "git checkout src/a.py",
    "git checkout -f -- src",
    "git restore src/a.py",
    "git restore --source HEAD~1 src/a.py",
    "git restore --source=HEAD~1 -- src/a.py",
    "git restore -W -S src/a.py",
    "git restore .",
    "git restore ':/src/a.py'",
    "git restore --pathspec-from-file=/tmp/list",
    "cd src && git restore a.py",
    "git stash pop",
    "git stash apply",
    "git stash apply stash@{1}",
    "git stash branch fix",
    "git reset --hard",
    "git reset --hard HEAD~1",
    "git reset --merge ORIG_HEAD",
    "git reset --keep HEAD~1",
    "git rm src/a.py",
    "git rm -r src",
    "git mv src/a.py src/b.py",
    "git mv docs/plans/p.md src/p.md",
    "git clean -fd",
    "git clean -fd src",
    "git clean -fdx -e .env",
    "git -c core.pager=cat checkout -- src/a.py",
    "tar -C src -xf /tmp/x.tar",
    "tar -xf /tmp/x.tar",
    "tar xf /tmp/x.tar -C src",
    "tar xvzf /tmp/x.tgz",
    "tar --extract --file=/tmp/x.tar --directory=src",
    "tar -xzf /tmp/x.tgz --directory src",
    "tar -xPf /tmp/x.tar -C /tmp/out",
    "bsdtar -xf /tmp/x.tar",
    "unzip -d src /tmp/x.zip",
    "unzip /tmp/x.zip",
    "unzip -o /tmp/x.zip -d src",
    "unzip -q /tmp/x.zip -dsrc",
])
def test_rewrites_of_project_files_block(tree_gitarch, cmd):
    assert bash(tree_gitarch, cmd).returncode == 2, cmd
@pytest.mark.parametrize("cmd", [
    "git checkout main",
    "git checkout -b feature",
    "git checkout -B feature origin/main",
    "git switch main",
    "git checkout -- docs/plans/p.md",
    "git restore docs/plans/p.md .superlite/fixes/F.md",
    "git restore --staged src/a.py",
    "git restore -S src/a.py",
    "git rm --cached src/a.py",
    "git rm -n src/a.py",
    "git mv docs/plans/p.md docs/plans/q.md",
    "git clean -n",
    "git clean -fd .superlite/tmp",
    "cd .superlite && git clean -fd",
    "git reset HEAD src/a.py",
    "git reset --soft HEAD~1",
    "git reset",
    "git stash",
    "git stash list",
    "git stash show -p",
    "git stash drop",
    "git merge feature",
    "git pull",
    "git status && git diff && git log -1",
    "git -C /tmp/other restore src/a.py",
    "git -C /tmp/other stash pop",
    "git -C /tmp/other reset --hard",
    "tar -cf /tmp/x.tar src",
    "tar -tf /tmp/x.tar",
    "tar -xf /tmp/x.tar -C /tmp/out",
    "tar -xf /tmp/x.tar -C .superlite/fixes",
    "unzip -l /tmp/x.zip",
    "unzip -d /tmp/out /tmp/x.zip",
    "unzip -p /tmp/x.zip a.txt",
])
def test_reads_branch_moves_and_allowed_targets_pass(tree_gitarch, cmd):
    assert bash(tree_gitarch, cmd).returncode == 0, cmd
def test_outside_the_project_relative_paths_are_not_project_code(tree_gitarch, tmp_path_factory):
    out = tmp_path_factory.mktemp("elsewhere")
    for cmd in ("git restore src/a.py", "git stash pop", "git reset --hard", "tar -xf /tmp/x.tar", "unzip /tmp/x.zip"):
        assert run(tree_gitarch, "Bash", {"command": cmd}, cwd=str(out)).returncode == 0, cmd
    assert run(tree_gitarch, "Bash", {"command": f"git -C {tree_gitarch} restore src/a.py"}, cwd=str(out)).returncode == 2
    assert run(tree_gitarch, "Bash", {"command": f"tar -xf /tmp/x.tar -C {tree_gitarch}/src"}, cwd=str(out)).returncode == 2
def test_outside_a_run_only_protected_files_block(tmp_path):
    (tmp_path / ".superlite").mkdir()
    for cmd in ("git checkout -- src/a.py", "git stash pop", "git reset --hard", "git clean -fd", "tar -xf /tmp/x.tar"):
        assert bash(tmp_path, cmd).returncode == 0, cmd
    assert bash(tmp_path, "git checkout -- .superlite/orchestrator.json").returncode == 2
def test_hooks_doc_names_git_and_archive_rules():
    from pathlib import Path
    doc = (Path(__file__).resolve().parents[2] / "docs" / "hooks.md").read_text()
    line = [x for x in doc.splitlines() if x.startswith("- `block-coordinator-edits`")][0]
    for s in ("`stash pop|apply|branch`", "branch moves", "`tar -x` and `unzip`", "other archivers"):
        assert s in line, s


# --- guard_git_option_749
@pytest.fixture
def code_proj(proj):  # noqa: F811
    (proj / "src").mkdir()
    (proj / "src" / "a.py").write_text("x\n")
    return proj
@pytest.mark.parametrize("words,want", [
    (["git", "restore", "--staged", "$o", "f"], ["f"]),  # $o may be -W
    (["git", "restore", "--staged", "?", "f"], ["f"]),
    (["git", "restore", "--staged", "$o", "src/a?.py"], ["src/a?.py"]),  # a literal glob path
    (["git", "checkout", "-b", "n", "$o", "a?"], ["a?", "."]),  # a glob path does not hide the -f reading
    (["git", "switch", "$o", "b"], ["."]),  # -f
    (["git", "switch", "-c", "n", "$o"], ["."]),
    (["git", "reset", "$o"], ["."]),  # --hard
    (["git", "reset", "-q", "$(cat m)"], ["."]),
    (["git", "-C", "sub", "reset", "$o"], ["sub"]),
    (["git", "checkout", "-b", "n", "$o"], ["."]),  # -f
    (["git", "checkout", "-B", "$x", "$y"], ["."]),
    (["git", "checkout", "--detach", "$x"], ["."]),
    (["git", "read-tree", "$o", "HEAD"], ["."]),  # -u
    (["git", "checkout-index", "$o"], ["."]),  # -a
    (["git", "reset", "--$o"], ["."]),  # an expansion in the option name
])
def test_unknown_option_word_writes(words, want, tmp_path, monkeypatch):  # #749
    monkeypatch.chdir(tmp_path)
    assert guard_tools.targets(words) == want
@pytest.mark.parametrize("words", [
    ["git", "switch", "$b"],
    ["git", "switch", "-c", "$b"],
    ["git", "switch", "-C", "$b"],
    ["git", "checkout", "-b", "$x"],
    ["git", "checkout", "--orphan", "$x"],
    ["git", "restore", "--staged", "$f"],
    ["git", "restore", "-s", "$s", "--staged", "f"],
    ["git", "reset", "--soft", "$c"],
    ["git", "reset", "--mixed", "$c"],
    ["git", "reset", "$c", "--", "f"],
    ["git", "reset", "src/$x"],
    ["git", "log", "$range"],
    ["git", "diff", "$a", "$b"],
    ["git", "status", "$x"],
])
def test_reading_git_refuses_passes(words, tmp_path, monkeypatch):  # #749
    monkeypatch.chdir(tmp_path)
    assert guard_tools.targets(words) == []
@pytest.mark.parametrize("words,want", [
    (["git", "checkout", "$x", "--", "src/a.py"], ["src/a.py"]),
    (["git", "checkout", "$x", "$y"], ["$y", "?"]),
    (["git", "restore", "$x"], ["$x"]),
])
def test_written_unknown_keeps_its_targets(words, want, tmp_path, monkeypatch):  # #749
    monkeypatch.chdir(tmp_path)
    assert guard_tools.targets(words) == want
@pytest.mark.parametrize("cmd", [
    'git restore --staged "$o" src/a.py',
    'git switch "$o" main',
    'git reset "$o"',
    'git checkout -b n "$o"',
    "python3 - <<'EOF'\nimport subprocess, sys\nsubprocess.run([\"git\", \"reset\", sys.argv[1]])\nEOF",
])
def test_hook_blocks_unknown_git_option(code_proj, cmd):  # #749
    assert bash(code_proj, cmd).returncode == 2, cmd
@pytest.mark.parametrize("cmd", [
    'git switch "$b"',
    'git reset --soft "$c"',
    'git restore --staged "$f"',
    'git log "$range"',
])
def test_hook_passes_git_readings_that_cannot_write(code_proj, cmd):  # #749
    assert bash(code_proj, cmd).returncode == 0, cmd


# --- guard_interp_run_693
@pytest.fixture
def out(tmp_path_factory):
    return tmp_path_factory.mktemp("out")
def put(path, text, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)
    return path
PYW = "open('src/a.py','w').write('y')\n"
@pytest.mark.parametrize("form", ["python3 {o}/w.py", "python3 -u {o}/w.py", "python3 -W ignore {o}/w.py",
                                  "uv run {o}/w.py", "uv run --script {o}/w.py", "uv run python {o}/w.py",
                                  "python3 < {o}/w.py", "python3 - < {o}/w.py", "{o}/w.py"])
def test_session_interp_script_writer_blocked(proj, out, form):  # noqa: F811
    shebang = "#!/usr/bin/env python3\n" if form == "{o}/w.py" else ""
    put(out / "w.py", shebang + PYW, 0o755)
    r = bash(proj, form.format(o=out))
    assert r.returncode == 2, r.stderr
    assert r.stderr.splitlines()[-1] == "Blocked target: src/a.py"
@pytest.mark.parametrize("name,body,cmd", [
    ("w.js", "require('fs').writeFileSync('src/a.js','y')\n", "node {o}/w.js"),
    ("w.rb", "File.write('src/a.rb','y')\n", "ruby {o}/w.rb")])
def test_session_other_interp_script_blocked(proj, out, name, body, cmd):  # noqa: F811
    put(out / name, body)
    r = bash(proj, cmd.format(o=out))
    assert r.returncode == 2, r.stderr
def test_session_interp_argv_target(proj, out):  # noqa: F811
    put(out / "a.py", "import sys\nopen(sys.argv[1],'w').write('y')\n")
    r = bash(proj, f"python3 {out}/a.py src/a.py")
    assert r.returncode == 2, r.stderr
    assert bash(proj, f"python3 {out}/a.py docs/plans/x.md").returncode == 0
@pytest.mark.parametrize("cmd", ["python3 -m pytest -q", "python3 -c 'print(1)'", "node -e '1'", "uv run pytest -q"])
def test_interp_code_and_module_untouched(proj, cmd):  # noqa: F811
    assert bash(proj, cmd).returncode == 0
@pytest.mark.parametrize("run_,up", [("cd .superlite/scratch && python3 m.py", "../../"), ("uv run .superlite/scratch/m.py", ""),
                                     ("cd .superlite/scratch && uv run m.py", "../../")])
@pytest.mark.parametrize("bad", [True, False])
def test_heredoc_script_matched_after_cd(proj, run_, up, bad):  # noqa: F811
    # the script's own cwd is where it runs: after the cd a project path is reached with ../../
    body = f"open('{up}src/a.py','w').write('y')\n" if bad else "print(1)\n"
    r = bash(proj, f"mkdir -p .superlite/scratch\ncat > .superlite/scratch/m.py <<'EOF'\n{body}EOF\n{run_}")
    assert r.returncode == (2 if bad else 0), r.stderr
def test_file_dunder_in_session_script(proj):  # noqa: F811
    s = proj / ".superlite" / "scratch" / "m.py"
    put(s, "from pathlib import Path\nopen(Path(__file__).parent / 'o.json','w').write('{}')\n")
    assert bash(proj, "python3 .superlite/scratch/m.py").returncode == 0
    put(s, "from pathlib import Path\nopen(Path(__file__).parent.parent.parent / 'src' / 'a.py','w').write('y')\n")
    r = bash(proj, "python3 .superlite/scratch/m.py")
    assert r.returncode == 2, r.stderr
    assert r.stderr.splitlines()[-1] == "Blocked target: src/a.py"
def test_ruby_require_option_skips_its_value(proj, out):  # noqa: F811
    put(out / "w.rb", "File.write('src/a.rb','y')\n")
    r = bash(proj, f"ruby -r set {out}/w.rb")
    assert r.returncode == 2, r.stderr
    assert r.stderr.splitlines()[-1] == "Blocked target: src/a.rb"
    assert bash(proj, "ruby -r set -e '1'").returncode == 0
@pytest.mark.parametrize("form", ["bash -s < {o}/w.sh", "bash - < {o}/w.sh", "bash /dev/stdin < {o}/w.sh",
                                  "sh -s -- arg < {o}/w.sh"])
def test_shell_stdin_file_with_dash_forms_judged(proj, out, form):  # noqa: F811
    put(out / "w.sh", "echo y > src/a.py\n")
    r = bash(proj, form.format(o=out))
    assert r.returncode == 2, r.stderr
    assert r.stderr.splitlines()[-1] == "Blocked target: src/a.py"
    put(out / "r.sh", "wc -l src/a.py\n")
    assert bash(proj, form.format(o=out).replace("w.sh", "r.sh")).returncode == 0
@pytest.mark.parametrize("form", ["python3 -E {o}/w.py", "python3 -E -u {o}/w.py"])
def test_python_E_is_a_flag_not_code(proj, out, form):  # noqa: F811
    put(out / "w.py", PYW)
    r = bash(proj, form.format(o=out))
    assert r.returncode == 2, r.stderr
    assert r.stderr.splitlines()[-1] == "Blocked target: src/a.py"
def test_perl_p_is_a_flag_not_code(proj, out):  # noqa: F811
    put(out / "w.pl", "open(F, '>src/a.pl'); print F 'y';\n")
    r = bash(proj, f"perl -p {out}/w.pl")
    assert r.returncode == 2, r.stderr


# --- guard_mktemp_1217
@pytest.fixture
def T(tmp_path_factory, monkeypatch):
    t = tmp_path_factory.mktemp("T").resolve()
    monkeypatch.setenv("TMPDIR", str(t) + "/")
    return t
@pytest.fixture
def P(tmp_path, T):
    p = (tmp_path / "p").resolve()
    (p / "src").mkdir(parents=True)
    (p / "src" / "x.py").write_text("x = 1\n")
    return str(p)
def run_mkte1217(cmd, P):
    return guard_judge.judge(cmd, P, P, "active")
INCIDENT = (
    "set -eu\n"
    "t=$(mktemp -d)\n"
    'mkdir -p "$t/.local/bin"\n'
    "cat > \"$t/.local/bin/uv\" <<'EOF'\n#!/bin/sh\necho stub\nEOF\n"
    'chmod +x "$t/.local/bin/uv"\n'
    'rm -rf "$t"\n'
)
def test_incident_shape_passes(P):
    assert run_mkte1217(INCIDENT, P) is None
@pytest.mark.parametrize("assign", [
    "t=$(mktemp -d)", 't="$(mktemp -d)"', "t=`mktemp -d`", "t=$(mktemp -d -t sl)",
    "t=$(mktemp -dt sl.run)", "t=$(mktemp -q -d)", "export t=$(mktemp -d)", "local t=$(mktemp -d)",
])
def test_dir_forms_pass(P, assign):
    assert run_mkte1217(assign + '; echo a > "$t/x.txt"; mkdir -p "$t/a/b" && echo b > "$t/a/b/y"', P) is None
@pytest.mark.parametrize("assign", ["f=$(mktemp)", "f=$(mktemp -t sl)", 'f="$(mktemp -q)"'])
def test_file_forms_pass(P, assign):
    assert run_mkte1217(assign + '; echo a > "$f"; echo b >> "$f"; rm -f "$f"', P) is None
@pytest.mark.parametrize("assign", [
    "t=$(mktemp -p /tmp -d)", "t=$(mktemp --tmpdir -d)", "t=$(mktemp -d /tmp/x.XXXXXX)",
    "t=$(mktemp src/x.XXXXXX)", "t=$(mktemp -t ../x)", 't=$(mktemp -t "a b")', "t=$(mktemp -u)",
    "t=$(TMPDIR=src mktemp -d)", "t=$(mktemp -d 2>/dev/null)", "t=$(mktemp -d || mktemp -d -t x)",
    "t=$(mktemp -d)/sub", "t=x; t+=$(mktemp -d)", "t=$(mktemp -d; true)",
])
def test_other_forms_stay_unknown(P, assign):
    assert run_mkte1217(assign + '; echo a > "$t/y.py"', P) is not None
@pytest.mark.parametrize("pre", [
    'export TMPDIR="$CLAUDE_PROJECT_DIR/src"; ', "TMPDIR=/elsewhere; ", "unset TMPDIR; ",
    "declare -x TMPDIR=src; ", ": ${TMPDIR:=src}; ",
])
def test_tmpdir_set_keeps_unknown(P, pre):
    assert run_mkte1217(pre + 't=$(mktemp -d); echo a > "$t/y.py"', P) is not None
def test_tmpdir_reads_keep_resolution(P):
    cmd = 'echo "${TMPDIR:-/tmp}" "$TMPDIR" "${TMPDIR}"; t=$(mktemp -d); echo a > "$t/y.txt"'
    assert run_mkte1217(cmd, P) is None
def test_tmpdir_unset_uses_fallback(P, T, monkeypatch):
    assert guard_judge.MKTEMP_FALLBACK == "/tmp"
    monkeypatch.delenv("TMPDIR")
    monkeypatch.setattr(guard_judge, "MKTEMP_FALLBACK", str(T))
    assert run_mkte1217('t=$(mktemp -d); echo a > "$t/x.txt"', P) is None
@pytest.mark.parametrize("value", ["rel/tmp", "/no/such/folder/T"])
def test_tmpdir_relative_or_missing_stays_unknown(P, monkeypatch, value):
    monkeypatch.setenv("TMPDIR", value)
    assert run_mkte1217('t=$(mktemp -d); echo a > "$t/x.txt"', P) is not None
def test_tmpdir_inside_project_blocks(P, monkeypatch):
    monkeypatch.setenv("TMPDIR", P + "/src/")
    assert run_mkte1217('t=$(mktemp -d); echo a > "$t/y.py"', P) is not None
def test_cd_into_fresh_folder_passes(P):
    assert run_mkte1217('t=$(mktemp -d); cd "$t"; echo a > x.txt; mkdir -p sub && echo b > sub/y', P) is None
@pytest.mark.parametrize("body", [
    'echo "echo y > src/x.py" > "$t/w.sh"; bash "$t/w.sh"',
    "cat > \"$t/w.sh\" <<'EOF'\necho y > src/x.py\nEOF\nbash \"$t/w.sh\"",
    'cp src/x.py "$t/w.sh"; sh "$t/w.sh"',
    'echo y > "$t/../x.py"',
    'cd "$t" && echo y > ../x.py',
    'cd "$t/.." && echo y > x.py',
    'echo y > src/x.py',
])
def test_escapes_and_scripts_below_still_judged(P, body):
    assert run_mkte1217("t=$(mktemp -d); " + body, P) is not None
def test_heredoc_script_below_judged_by_text(P):
    assert run_mkte1217("t=$(mktemp -d); cat > \"$t/w.sh\" <<'EOF'\necho hi\nEOF\nbash \"$t/w.sh\"", P) is None
def test_link_never_looser_than_a_literal_folder(P, T):
    body = 'ln -s "$CLAUDE_PROJECT_DIR/src" "$t/l"; echo y > "$t/l/x.py"'
    mk = run_mkte1217("t=$(mktemp -d); " + body, P)
    lit = run_mkte1217(f"t={T}/abc; mkdir -p $t; " + body, P)
    assert mk is not None or lit is None
def test_session_script_with_mktemp_passes(proj, T, tmp_path_factory):  # noqa: F811
    out = tmp_path_factory.mktemp("out")
    (out / "one").mkdir()
    (out / "one" / "test.sh").write_text(INCIDENT)
    r = bash(proj, f"for a in one; do bash {out}/$a/test.sh; done")
    assert r.returncode == 0, r.stderr
def test_session_script_tmpdir_prefix_blocks(proj, T, tmp_path_factory):  # noqa: F811
    out = tmp_path_factory.mktemp("out")
    (out / "s.sh").write_text('t=$(mktemp -d)\necho y > "$t/a.py"\n')
    r = bash(proj, f"TMPDIR={proj}/src bash {out}/s.sh")
    assert r.returncode == 2, r.stderr
def test_session_script_writing_project_still_blocks(proj, T, tmp_path_factory):  # noqa: F811
    out = tmp_path_factory.mktemp("out")
    (out / "s.sh").write_text(INCIDENT + "echo y > src/a.py\n")
    r = bash(proj, f"bash {out}/s.sh")
    assert r.returncode == 2, r.stderr
    assert r.stderr.splitlines()[-1] == "Blocked target: src/a.py"
# Review T1: each command below writes into the project in a real shell.
@pytest.mark.parametrize("cmd", [
    't=$(mktemp -d); cd "$t/nosuch"; echo y > src/x.py',
    'f=$(mktemp); cd "$f"; echo y > src/x.py',
    'f=$(mktemp); mkdir -p "$f"; cd "$f"; echo y > src/x.py',
    'f=$(mktemp); mkdir -p "$f/s"; cd "$f/s"; echo y > src/x.py',
    't=$(mktemp -d); f=$(mktemp); cd "$f"; echo y > src/x.py',
    't=$(mktemp -d); u=$(mktemp -d); mkdir -p "$t/sub"; cd "$u/sub"; echo y > src/x.py',
    't=$(mktemp -d); mkdir -p "$t/sub"; t=$(mktemp -d); cd "$t/sub"; echo y > src/x.py',
])
def test_cd_that_may_fail_keeps_the_project(P, cmd):
    assert run_mkte1217(cmd, P) is not None
def test_cd_into_a_folder_made_below_passes(P):
    assert run_mkte1217('t=$(mktemp -d); mkdir -p "$t/sub"; cd "$t/sub"; echo a > x.txt', P) is None
def test_cd_into_each_of_two_fresh_folders_passes(P):
    assert run_mkte1217('t=$(mktemp -d); u=$(mktemp -d); cd "$u"; echo a > x.txt', P) is None
@pytest.mark.parametrize("platform,prefix,passes", [
    ("linux", "sl", False), ("linux", "sl.XXXXXX", True), ("darwin", "sl", True),
])
def test_prefix_without_xs_fails_outside_macos(P, monkeypatch, platform, prefix, passes):
    # GNU mktemp rejects `-t sl`: the value is empty and `cd ""` stays in the project
    monkeypatch.setattr(guard_judge.sys, "platform", platform)
    v = run_mkte1217(f't=$(mktemp -d -t {prefix}); cd "$t"; echo a > x.txt', P)
    assert (v is None) == passes
EVIL = "cat > \"$t/w.sh\" <<'EOF'\necho y > src/x.py\nEOF\n"
BENIGN = "cat > \"$u/w.sh\" <<'EOF'\necho hi\nEOF\n"
@pytest.mark.parametrize("body", [
    EVIL + BENIGN,
    'echo "echo y > src/x.py" > "$t/w.sh"\n' + BENIGN,
    'cp -R payload/. "$t/"\n' + BENIGN,
    EVIL + 'cd "$u"\ncp PROJECT/README w.sh\n',
    EVIL + 'cd "$u"\ncat PROJECT/README > w.sh\n',
])
def test_second_folder_never_vouches_for_the_first_ones_script(P, body):
    (Path(P) / "README").write_text("echo hi\n")
    cmd = "t=$(mktemp -d); u=$(mktemp -d)\n" + body.replace("PROJECT", P) + 'bash "$t/w.sh"'
    assert run_mkte1217(cmd, P) is not None
@pytest.mark.parametrize("cmd", [
    't=$(mktemp -d); mkdir -p "$t/p"; cd "$t/p"; while read x; do :; done; echo a > f',
    "c() { :; }; t=$(mktemp -d)\ncat > \"$t/w.sh\" <<'EOF'\necho hi\nEOF\nbash \"$t/w.sh\"",
])
def test_one_mktemp_walked_twice_is_still_one_folder(P, cmd):
    assert run_mkte1217(cmd, P) is None
@pytest.mark.parametrize("cmd", [
    'm() { t=$(mktemp -d); }; m; mkdir -p "$t/s"; m; cd "$t/s"; echo y > src/x.py',
    "m() { { :; }; t=$(mktemp -d); }; m; a=$t\ncat > \"$t/w.sh\" <<'EOF'\necho y > src/x.py\nEOF\n"
    "m\ncat > \"$t/w.sh\" <<'EOF'\necho hi\nEOF\nbash \"$a/w.sh\"",
    'for i in 1 2; do t=$(mktemp -d); [ $i = 1 ] && mkdir -p "$t/s"; done; cd "$t/s"; echo y > src/x.py',
    'while read i; do t=$(mktemp -d); [ $i = 1 ] && mkdir -p "$t/s"; done; cd "$t/s"; echo y > src/x.py',
    'a=$(mktemp -d) b=$(mktemp -d); mkdir -p "$a/s"; cd "$b/s"; echo y > src/x.py',
])
def test_one_mktemp_site_run_twice_makes_two_folders(P, cmd):
    assert run_mkte1217(cmd, P) is not None
def test_copy_through_the_second_folder_gets_no_earlier_text(P, T):
    # the second folder has no w.sh: cp fails and dest.sh keeps whatever an earlier call left there
    dest = T / "dest.sh"
    cmd = ("t=$(mktemp -d)\ncat > \"$t/w.sh\" <<'EOF'\necho hi\nEOF\n"
           f'u=$(mktemp -d); cd "$u"; cp w.sh {dest}; bash {dest}')
    assert run_mkte1217(cmd, P) is not None
@pytest.mark.parametrize("pre", [
    "mktemp() { echo src; }; ",
    "function mktemp { echo src; }; ",
    "eval 'mktemp () { echo src; }'; ",
    "shopt -s expand_aliases; alias mktemp='echo src'\n",
    "hash -p ./bin/mktemp mktemp; ",
    'PATH="$PWD/bin:$PATH"; ',
    'export PATH="$PWD/bin:$PATH"; ',
    'if true; then PATH="$PWD/bin:$PATH"; fi; ',
    'true && export PATH="$PWD/bin:$PATH"; ',
])
def test_replaced_mktemp_stays_unknown(P, pre):
    assert run_mkte1217(pre + 't=$(mktemp -d); echo y > "$t/y.py"', P) is not None
def test_path_change_after_mktemp_survives_the_second_walk(P):
    cmd = 'c() { :; }; t=$(mktemp -d); export PATH="$t/bin:$PATH"; echo a > "$t/x.txt"'
    assert run_mkte1217(cmd, P) is None
def test_path_change_inside_a_loop_reaches_the_next_mktemp(P):
    cmd = 'while read x; do t=$(mktemp -d); echo y > "$t/y.py"; PATH="$PWD/bin:$PATH"; done'
    assert run_mkte1217(cmd, P) is not None
def test_path_prefix_on_another_command_keeps_resolution(P):
    assert run_mkte1217('t=$(mktemp -d); PATH="$t/bin:$PATH" ls; echo a > "$t/x.txt"', P) is None
@pytest.mark.parametrize("prefix", ["PATH={out}/bin:$PATH", "env PATH={out}/bin"])
def test_session_script_path_prefix_blocks(proj, T, tmp_path_factory, prefix):  # noqa: F811
    out = tmp_path_factory.mktemp("out")
    (out / "s.sh").write_text('t=$(mktemp -d)\necho y > "$t/a.py"\n')
    r = bash(proj, f"{prefix.format(out=out)} bash {out}/s.sh")
    assert r.returncode == 2, r.stderr
@pytest.mark.parametrize("cmd", [
    "touch $t/{..,a}/{..,a}/p/src/x.py",
    'rm -rf "$t"/{..,a}/{..,a}/p/src',
    "touch $t/.{.,x}/.{.,x}/p/src/x.py",
    "rm -f $t/.?/.?/p/src/x.py",
])
def test_brace_or_dot_glob_that_may_climb_stays_unknown(P, cmd):
    assert run_mkte1217("t=$(mktemp -d); " + cmd, P) is not None
def test_braces_and_globs_staying_below_pass(P):
    assert run_mkte1217('t=$(mktemp -d); touch $t/{a,b}.txt; rm -f "$t"/*.log $t/.cache', P) is None
@pytest.mark.parametrize("fn", [
    "m() { echo '}'; t=$(mktemp -d); }",
    "m() { { { { :; }; }; }; t=$(mktemp -d); }",
])
def test_function_body_with_quoted_brace_or_deep_nesting_repeats(P, fn):
    cmd = (fn + "; m; a=$t\ncat > \"$t/w.sh\" <<'EOF'\necho y > src/x.py\nEOF\n"
           "m\ncat > \"$t/w.sh\" <<'EOF'\necho hi\nEOF\nbash \"$a/w.sh\"")
    assert run_mkte1217(cmd, P) is not None
def test_large_input_with_many_do_lines_decides_repeats_in_time():
    import time
    big = "for i in 1 2; do :; done\n" * 8000 + "m() { :; }\n" * 8000 + "t=$(mktemp -d)"
    assert len(big) > 200_000
    t0 = time.monotonic()
    assert guard_judge._repeats(big) is True
    assert guard_judge._repeats(big.replace("do ", "xx ")) is False
    assert time.monotonic() - t0 < 2
@pytest.mark.parametrize("pre", [
    "declare -n p=PATH; p=\"$PWD/bin:$PATH\"",
    "n=PA; export ${n}TH=\"$PWD/bin\"",
    "n=TMP; export ${n}DIR=src",
])
def test_dynamic_or_nameref_path_and_tmpdir_stay_unknown(P, pre):
    assert run_mkte1217(pre + '; t=$(mktemp -d); echo a > "$t/y.py"', P) is not None
def test_function_mktemp_before_a_later_top_level_mktemp_repeats(P):
    cmd = ("m() { t=$(mktemp -d); }; m; a=$t\ncat > \"$t/w.sh\" <<'EOF'\necho y > src/x.py\nEOF\n"
           "m\ncat > \"$t/w.sh\" <<'EOF'\necho hi\nEOF\nbash \"$a/w.sh\"; u=$(mktemp -d)")
    assert run_mkte1217(cmd, P) is not None
def test_function_mktemp_before_a_later_top_level_mktemp_is_a_repeat():
    assert guard_judge._repeats("m() { t=$(mktemp -d); }; m; m; u=$(mktemp -d)") is True


# --- guard_outside
@pytest.fixture
def other(tmp_path_factory):
    return tmp_path_factory.mktemp("other")
def test_cd_other_repo_relative_edit_allowed(proj, other):  # noqa: F811
    assert bash(proj, f"cd {other} && sed -i s/a/b/ src/x.py").returncode == 0
    assert bash(proj, f'cd "{other}" && sed -i s/a/b/ src/x.py').returncode == 0
def test_cd_other_repo_interpreter_allowed(proj, other):  # noqa: F811
    cmd = f"cd {other} && python3 -c \"open('src/x.py','w').write('x')\""
    assert bash(proj, cmd).returncode == 0
def test_cd_other_repo_git_apply_allowed(proj, other):  # noqa: F811
    assert bash(proj, f"cd {other} && git apply f.patch").returncode == 0
    assert bash(proj, f"cd {other} && patch -p1 < f.patch").returncode == 0
    assert bash(proj, "git apply f.patch").returncode == 2
def test_input_cwd_outside_allowed(proj, other):  # noqa: F811
    r = run(proj, "Bash", {"command": "sed -i s/a/b/ src/x.py"}, cwd=str(other))
    assert r.returncode == 0
def test_input_cwd_inside_blocked(proj):  # noqa: F811
    r = run(proj, "Bash", {"command": "sed -i s/a/b/ src/x.py"}, cwd=str(proj / "src"))
    assert r.returncode == 2
def test_cd_inside_project_blocked(proj, other):  # noqa: F811
    assert bash(proj, f"cd {proj} && sed -i s/a/b/ src/x.py").returncode == 2
    r = run(proj, "Bash", {"command": f"cd {proj} && sed -i s/a/b/ src/x.py"}, cwd=str(other))
    assert r.returncode == 2
def test_cd_back_blocked(proj, other):  # noqa: F811
    assert bash(proj, f"cd {other} && ls; cd {proj} && rm src/a.py").returncode == 2
def test_cwd_outside_then_cd_into_project_blocked(proj, other):  # noqa: F811
    for cmd in (
        f"ls; cd {proj} && rm src/a.py",
        f"cd {other} && cd {proj} && rm src/a.py",
        f"cd {other} && cd .. && rm src/a.py",
        f"pushd {proj} && rm src/a.py",
        f"cd {other} && (cd {proj} && rm src/a.py)",
        f"cd {other} && cd - && rm src/a.py",
    ):
        for extra in ({}, {"cwd": str(other)}):
            r = run(proj, "Bash", {"command": cmd}, **extra)
            assert r.returncode == 2, (cmd, extra)
def test_chdir_in_interpreter_blocked_from_outside(proj, other):  # noqa: F811
    cmd = f"cd {other} && python3 -c \"import os; os.chdir('{proj}'); open('src/a.py','w').write('x')\""
    assert bash(proj, cmd).returncode == 2
def test_dotdot_into_project_from_outside_blocked(proj, other):  # noqa: F811
    r = run(proj, "Bash", {"command": f"sed -i s/a/b/ ../{proj.name}/src/a.py"}, cwd=str(other))
    assert r.returncode == 2
    r = run(proj, "Bash", {"command": f"sed -i s/a/b/ {other}/../{proj.name}/src/a.py"})
    assert r.returncode == 2
def test_patch_and_apply_into_project_from_outside_blocked(proj, other):  # noqa: F811
    for cmd in (f"git -C {proj} apply f.patch", f"patch -d {proj} -p1 < f.patch",
                f"git apply --directory={proj} f.patch", f"patch {proj}/src/a.py < f.patch"):
        assert bash(proj, f"cd {other} && {cmd}").returncode == 2, cmd
def test_relative_cd_keeps_base(proj):  # noqa: F811
    assert bash(proj, "cd src && rm a.py").returncode == 2
def test_outside_absolute_into_project_blocked(proj, other):  # noqa: F811
    assert bash(proj, f"cd {other} && rm {proj}/src/a.py").returncode == 2
def test_protected_file_absolute_blocked_from_outside(proj, other):  # noqa: F811
    cmd = f"cd {other} && echo x > {proj}/.superlite/orchestrator.json"
    assert bash(proj, cmd).returncode == 2
def test_fstring_root_outside_allowed(proj):  # noqa: F811
    cmd = "python3 - <<'EOF'\nimport json\nopen(f\"/tmp/s/{1}.json\",'w').write('x')\nEOF"
    assert bash(proj, cmd).returncode == 0
def test_path_of_name_outside_allowed(proj):  # noqa: F811
    cmd = "python3 - <<'EOF'\nfrom pathlib import Path\np = '/tmp/s/x.json'\nPath(p).write_text('x')\nEOF"
    assert bash(proj, cmd).returncode == 0
def test_path_join_root_outside_allowed(proj):  # noqa: F811
    cmd = "python3 -c \"import os; open(os.path.join('/tmp/s','x'),'w').write('x')\""
    assert bash(proj, cmd).returncode == 0
    assert bash(proj, cmd.replace("'/tmp/s'", f"'{proj}/src'")).returncode == 2
def test_name_join_root_outside_allowed(proj):  # noqa: F811
    cmd = "uv run python - <<'EOF'\nfrom pathlib import Path\nd = Path('/tmp/s')\n(d / 'x.json').write_text('x')\nEOF"
    assert bash(proj, cmd).returncode == 0
def test_fstring_root_in_project_blocked(proj):  # noqa: F811
    assert bash(proj, "python3 -c \"open(f'{d}/a.py','w').write('x')\"").returncode == 2
    assert bash(proj, "python3 -c \"open(f\\\"src/{n}.py\\\",'w').write('x')\"").returncode == 2
    cmd = f"python3 - <<'EOF'\nd = '{proj}/src'\nopen(f\"{{d}}/a.py\",'w').write('x')\nEOF"
    assert bash(proj, cmd).returncode == 2
def test_unresolved_root_blocked(proj):  # noqa: F811
    cmd = "python3 -c \"import os; open(os.environ['X'],'w').write('x')\""
    assert bash(proj, cmd).returncode == 2
def test_relative_cd_into_project_from_ancestor_blocked(proj):  # noqa: F811
    parent = str(proj.parent)
    for cmd in (f"cd {proj.name} && rm src/a.py", f"cd {proj.name}/src && rm a.py", f"cd ./{proj.name} && rm src/a.py"):
        assert run(proj, "Bash", {"command": cmd}, cwd=parent).returncode == 2, cmd
    assert run(proj, "Bash", {"command": "cd sibling && rm a.py"}, cwd=parent).returncode == 0
@pytest.mark.parametrize("opened", ["open(Path('src/a.py'),'w')", "open(os.path.join('src','a.py'),'w')",
                                    "open('src/a.py',mode='w')", "open('src/a.py','wt')"])
def test_open_forms_with_project_target_blocked(proj, opened):  # noqa: F811
    assert bash(proj, f'python3 -c "import os; {opened}.write(1)"').returncode == 2
def test_open_reads_followed_by_mode_like_literal_allowed(proj):  # noqa: F811
    for cmd in (
        "python3 -c \"d=json.load(open('.superlite/orchestrator.json')); print(d.get('mode', 'auto'))\"",
        "python3 -c \"x=open(str(p)); y=d.get('a', 'w')\"",
        "python3 -c \"p.open(encoding='utf-8'); d.get('a', 'x')\"",
        "python3 -c \"Image.open(x)\ny=d.get('a', 'a')\"",
    ):
        assert bash(proj, cmd).returncode == 0, cmd
    assert bash(proj, "python3 -c \"open(Path('src/a.py'), 'w')\"").returncode == 2
    assert bash(proj, "python3 -c \"open(os.path.join('src','a.py'),'w')\"").returncode == 2
def test_path_join_project_target_blocked(proj):  # noqa: F811
    cmd = "python3 -c \"import os; open(os.path.join('src','x'),'w').write('x')\""
    assert bash(proj, cmd).returncode == 2
    assert bash(proj, cmd.replace("'src'", f"'{proj}/src'")).returncode == 2
def test_git_dash_c_relative_into_project_blocked(proj, other):  # noqa: F811
    cmd = f"git -C {proj.name} apply f.patch"
    assert bash(proj, f"cd {proj.parent} && {cmd}").returncode == 2
    assert run(proj, "Bash", {"command": cmd}, cwd=str(proj.parent)).returncode == 2
    assert bash(proj, f"cd {proj.parent} && git -C sibling apply f.patch").returncode == 0
    assert bash(proj, f"cd {other} && patch -d ../{proj.name} -p1 < f.patch").returncode == 2
def test_writer_root_ancestor_or_brace_blocked(proj):  # noqa: F811
    parent = str(proj.parent)
    assert bash(proj, f"python3 -c \"open(f'{parent}/{{x}}.py','w').write('x')\"").returncode == 2
    assert bash(proj, f"python3 -c \"open(f'{parent}/{{x}}','w').write('x')\"").returncode == 2
    assert bash(proj, "python3 -c \"open(f'/tmp/s/{x}.json','w').write('x')\"").returncode == 0
@pytest.mark.skipif(os.name == "nt", reason="needs symlinks")
def test_symlinked_cwd_is_the_project(proj, other):  # noqa: F811
    link = other / "link"
    link.symlink_to(proj, target_is_directory=True)
    assert run(proj, "Bash", {"command": "rm src/a.py"}, cwd=str(link)).returncode == 2
    assert run(proj, "Bash", {"command": "rm src/a.py"}, cwd=str(other)).returncode == 0
def test_git_stash_apply_and_outside_dash_c_allowed(proj, other):  # noqa: F811
    # `git stash apply` is no `git apply`; since #121 it blocks in the project as a rewrite of tracked files
    assert bash(proj, "git stash apply").returncode == 2
    assert bash(proj, f"git -C {other} stash apply").returncode == 0
    assert bash(proj, f"git -C {other} apply f.patch").returncode == 0
    assert bash(proj, f"git -c core.x=1 -C {other} apply f.patch").returncode == 0
    assert bash(proj, f"git -C {proj} apply f.patch").returncode == 2
    assert bash(proj, "git --no-pager apply f.patch").returncode == 2
def test_nested_path_division_target(proj):  # noqa: F811
    cmd = "python3 -c \"from pathlib import Path; (Path('/tmp/s') / 'a' / 'x').write_text('x')\""
    assert bash(proj, cmd).returncode == 0
    assert bash(proj, cmd.replace("'/tmp/s'", "'src'")).returncode == 2
@pytest.mark.skipif(os.name == "nt", reason="needs a shell stub for tr")
def test_no_tr_spawn_on_the_hot_path(proj, tmp_path_factory):  # noqa: F811
    fake = tmp_path_factory.mktemp("fakebin")
    marker = fake / "tr-ran"
    tr = fake / "tr"
    tr.write_text(f"#!/bin/sh\ntouch '{marker}'\ncat\n")
    tr.chmod(0o755)
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj), "PATH": f"{fake}{os.pathsep}{os.environ['PATH']}"}
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": "RM SRC/A.py; Python3 -c \"X\""}})
    r = subprocess.run([BASH, *HOOK], input=raw, capture_output=True, text=True, env=env)
    assert r.returncode == 0 and not marker.exists()


# --- guard_python_cache_1529
def setup(proj, tmp_path):
    b = tmp_path / "bin"
    b.mkdir()
    (b / "python3").symlink_to(sys.executable)
    cache = tmp_path / "cache"
    cache.mkdir()
    path = f"{b}{os.pathsep}{os.environ['PATH']}"
    return b, cache, path
def call(proj, cache, path, folder, cmd="rm src/a.py"):
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj), "PATH": path, "SUPERLITE_CACHE_DIR": str(cache), "PWD": str(folder)}
    for k in ("SUPERLITE_PYTHON", "VIRTUAL_ENV", "GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        env.pop(k, None)
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})
    return subprocess.run([BASH, *HOOK], input=raw, capture_output=True, text=True, env=env, cwd=str(folder))
def keyof(path, folder):
    return f"{path}|{folder}|"
def lines(cache):
    return (cache / "python").read_text(encoding="utf-8").splitlines()
def test_planted_line_for_key_is_not_trusted(proj, tmp_path):
    b, cache, path = setup(proj, tmp_path)
    (cache / "python").write_text(f"{keyof(path, tmp_path)}\t/usr/bin/true\n", encoding="utf-8")
    assert call(proj, cache, path, tmp_path).returncode == 2
    key, exe = lines(cache)[0].rsplit("\t", 1)
    assert key == keyof(path, tmp_path) and os.path.samefile(exe, b / "python3")
def test_real_python_line_serves_without_probe(proj, tmp_path):
    b, cache, path = setup(proj, tmp_path)
    f = cache / "python"
    f.write_text(f"{keyof(path, tmp_path)}\t{b}/python3\nother\t/x\n", encoding="utf-8")
    before = (f.stat().st_ino, f.read_bytes())
    assert call(proj, cache, path, tmp_path).returncode == 2
    assert call(proj, cache, path, tmp_path, "rm docs/plans/a.md").returncode == 0
    assert (f.stat().st_ino, f.read_bytes()) == before
def test_probe_keeps_other_keys(proj, tmp_path):
    b, cache, path = setup(proj, tmp_path)
    a, c = tmp_path / "a", tmp_path / "c"
    a.mkdir(); c.mkdir()
    line_a = f"{keyof(path, a)}\t{b}/python3"
    (cache / "python").write_text(line_a + "\n", encoding="utf-8")
    assert call(proj, cache, path, c).returncode == 2
    got = lines(cache)
    assert got[0].startswith(keyof(path, c) + "\t") and got[1] == line_a and len(got) == 2
def test_old_format_is_rewritten(proj, tmp_path):
    b, cache, path = setup(proj, tmp_path)
    (cache / "python").write_text(f"{b}/python3\n{keyof(path, tmp_path)}\n", encoding="utf-8")
    assert call(proj, cache, path, tmp_path).returncode == 2
    got = lines(cache)
    assert len(got) == 1 and got[0].startswith(keyof(path, tmp_path) + "\t")
def test_cap_keeps_newest_32(proj, tmp_path):
    b, cache, path = setup(proj, tmp_path)
    (cache / "python").write_text("".join(f"k{i}\t{b}/python3\n" for i in range(40)), encoding="utf-8")
    assert call(proj, cache, path, tmp_path).returncode == 2
    got = lines(cache)
    assert len(got) == 32 and got[0].startswith(keyof(path, tmp_path) + "\t")
    assert [g.split("\t")[0] for g in got[1:]] == [f"k{i}" for i in range(31)]
def test_nocache_still_writes(proj, tmp_path):
    # a python3 that exits 0 and prints nothing: the judge's first run has no `guard: ok`, so the hook runs find_py nocache
    b, cache, path = setup(proj, tmp_path)
    fake = tmp_path / "fakebin"
    fake.mkdir()
    log = tmp_path / "fake.log"
    py3 = fake / "python3"
    py3.write_text(f'#!/bin/sh\necho x >> "{log}"\nexit 0\n', encoding="utf-8")
    py3.chmod(0o755)
    (fake / "python").symlink_to(sys.executable)
    path2 = f"{fake}{os.pathsep}{os.environ['PATH']}"
    other = f"other\t{b}/python3"
    (cache / "python").write_text(f"{keyof(path2, tmp_path)}\t{py3}\n{other}\n", encoding="utf-8")
    assert call(proj, cache, path2, tmp_path).returncode == 2
    assert len(log.read_text(encoding="utf-8").splitlines()) >= 1   # the judge ran through the fake first
    got = lines(cache)
    assert len(got) == 2 and got[1] == other
    key, exe = got[0].rsplit("\t", 1)
    assert key == keyof(path2, tmp_path) and exe != str(py3) and os.path.samefile(exe, sys.executable)
def test_failed_replace_leaves_no_temp_file(proj, tmp_path):
    b, cache, path = setup(proj, tmp_path)
    d = cache / "python"
    d.mkdir()
    (d / "keep").write_text("x", encoding="utf-8")
    d.chmod(0o500)   # mv -f of the temp file into it fails
    try:
        assert call(proj, cache, path, tmp_path).returncode == 2
    finally:
        d.chmod(0o700)
    left = [p.name for p in cache.iterdir() if p.name.startswith("python.")]
    assert left == []


# --- guard_quoted
PY = "open('src/a.py','w').write('x')"
@pytest.mark.parametrize("name,cmd", [
    ("issue_body_double_quoted", "gh issue create --body \"see python3 -c \\\"open('src/a.py','w')\\\"\""),
    ("issue_body_heredoc_substitution",
     "gh issue create --title t --body \"$(cat <<'EOF'\npython3 -c \"open(sys.argv[1],'w')\"\nEOF\n)\""),
    ("commit_message_quotes_writer", "git commit -m \"fix python3 Path('a.py').write_text('x')\""),
    ("heredoc_into_plan_quotes_writer",
     "cat > docs/plans/p.md <<'EOF'\npython3 -c \"open('src/a.py','w')\"\nEOF"),
    ("feedback_add_quotes_writer",
     "bash \"$SL\" feedback add \"guard hit node -e writeFileSync('a.js')\""),
    ("quoted_protected_name_not_flagged",
     "gh issue comment 1 --body \"python3 wrote orchestrator.json via open('x','w')\""),
])
def test_quoted_text_allowed(proj, name, cmd):  # noqa: F811
    assert bash(proj, cmd).returncode == 0
def test_real_interpreter_still_blocked(proj):  # noqa: F811
    assert bash(proj, f'python3 -c "{PY}"').returncode == 2
@pytest.mark.parametrize("sh", ["bash -c", "sh -c", "zsh -lc"])
def test_shell_c_wrapper_blocked(proj, sh):  # noqa: F811
    assert bash(proj, f'{sh} "python3 -c \\"{PY}\\""').returncode == 2
def test_eval_wrapper_blocked(proj):  # noqa: F811
    assert bash(proj, f'eval "python3 -c \\"{PY}\\""').returncode == 2
def test_dollar_paren_substitution_blocked(proj):  # noqa: F811
    assert bash(proj, f'echo "$(python3 -c "{PY}")"').returncode == 2
def test_pipe_into_interpreter_blocked(proj):  # noqa: F811
    assert bash(proj, f"cat <<'EOF' | python3\n{PY}\nEOF").returncode == 2
HEREDOC_BODY = "gh issue create --body \"$(cat <<'EOF'\nbody\nEOF\n)\""
def test_command_after_quoted_heredoc_judged(proj):  # noqa: F811
    assert bash(proj, HEREDOC_BODY + " && rm src/a.py").returncode == 2
def test_interpreter_after_quoted_heredoc_judged(proj):  # noqa: F811
    assert bash(proj, HEREDOC_BODY + f' && python3 -c "{PY}"').returncode == 2
@pytest.mark.parametrize("cmd", [
    f'"python3" -c "{PY}"',
    f"'python3' -c \"{PY}\"",
    f"echo \\' ; python3 -c \"{PY}\"",
    f'echo \\" ; python3 -c "{PY}"',
    f"echo hi # it's\npython3 -c \"{PY}\"",
    f'python3 -c "{PY}" # "',
    f"echo $'a\\'b' ; python3 -c \"{PY}\"",
])
def test_stripper_evasions_still_scanned(proj, cmd):  # noqa: F811
    assert bash(proj, cmd).returncode == 2
def test_protected_write_through_shell_c_blocked(proj):  # noqa: F811
    r = bash(proj, "sh -c \"python3 -c \\\"open('.superlite/orchestrator.json','w')\\\"\"")
    assert r.returncode == 2 and "sl orchestrator" in r.stderr
@pytest.mark.parametrize("cmd", [
    f"bash <<'EOF'\npython3 -c \"{PY}\"\nEOF",
    f"cat <<'EOF' | sh\npython3 -c \"{PY}\"\nEOF",
    f"cat <<'EOF' | bash -s\npython3 -c \"{PY}\"\nEOF",
    f"bash -s <<'EOF'\npython3 -c \"{PY}\"\nEOF",
])
def test_stdin_shell_body_scanned(proj, cmd):  # noqa: F811
    assert bash(proj, cmd).returncode == 2
@pytest.mark.parametrize("head", [
    "bash <<'EOF' 2>&1", "bash <<'EOF' > log", "bash -euo pipefail <<'EOF'", "VAR=x bash <<'EOF'",
    "timeout 60 bash <<'EOF'", "bash <<'EOF' >> log 2>&1", "env A=1 bash -s <<'EOF'",
])
def test_stdin_shell_forms_scanned(proj, head):  # noqa: F811
    assert bash(proj, f"{head}\npython3 -c \"{PY}\"\nEOF").returncode == 2
def test_stdin_shell_without_writer_allowed(proj):  # noqa: F811
    assert bash(proj, "cat <<'EOF' | sh\necho hi\nEOF").returncode == 0
@pytest.mark.parametrize("wrapper", ["uv run python", "env A=1 python3", "timeout 5 python3", "python3"])
def test_substitution_with_wrapper_blocked(proj, wrapper):  # noqa: F811
    assert bash(proj, f'x="$({wrapper} -c "{PY}")"').returncode == 2
def test_quoted_interpreter_name_inside_argument_allowed(proj):  # noqa: F811
    cmd = "gh pr create --body \"runs 'python3' ... open('x','w')\""
    assert bash(proj, cmd).returncode == 0
    assert bash(proj, f"x=1; 'python3' -c \"{PY}\"").returncode == 2


# --- guard_render_edits_547
def record(proj, *files):
    data = {"files": {f: {"existed": True} for f in files}, "started": 1}
    (proj / ".superlite" / "render-edits.json").write_text(json.dumps(data, indent=1, sort_keys=True))
@pytest.fixture
def tree_rendedit547(proj):
    (proj / "Demo").mkdir()
    for n in ("Seed.swift", "Other.swift"):
        (proj / "Demo" / n).write_text("a\n")
    return proj
def test_edit_of_recorded_file_allowed(tree_rendedit547):
    record(tree_rendedit547, "Demo/Seed.swift")
    for tool in ("Edit", "Write"):
        assert run(tree_rendedit547, tool, {"file_path": str(tree_rendedit547 / "Demo" / "Seed.swift")}).returncode == 0
        assert run(tree_rendedit547, tool, {"file_path": "Demo/Seed.swift"}).returncode == 0
        assert run(tree_rendedit547, tool, {"file_path": str(tree_rendedit547 / "Demo" / "Other.swift")}).returncode == 2
def test_unrecorded_stays_blocked(tree_rendedit547):
    assert run(tree_rendedit547, "Edit", {"file_path": str(tree_rendedit547 / "Demo" / "Seed.swift")}).returncode == 2
    assert bash(tree_rendedit547, "sed -i '' s/a/b/ Demo/Seed.swift").returncode == 2
def test_bash_write_and_checkout_allowed(tree_rendedit547):
    record(tree_rendedit547, "Demo/Seed.swift")
    assert bash(tree_rendedit547, "sed -i '' s/a/b/ Demo/Seed.swift").returncode == 0
    assert bash(tree_rendedit547, "git checkout HEAD -- Demo/Seed.swift").returncode == 0
    assert bash(tree_rendedit547, "sed -i '' s/a/b/ Demo/Other.swift").returncode == 2
def test_block_message_names_render_edit(tree_rendedit547):
    r = run(tree_rendedit547, "Edit", {"file_path": str(tree_rendedit547 / "Demo" / "Other.swift")})
    assert r.returncode == 2 and "sl render_edit start" in r.stderr
    last = r.stderr.splitlines()[-2:]
    assert last[-1] == "Blocked target: Demo/Other.swift"
    assert "sl orchestrator end" in last[0]
    r = bash(tree_rendedit547, "sed -i '' s/a/b/ Demo/Other.swift")
    assert "sl render_edit start" in r.stderr
def test_quoted_key_only(tree_rendedit547):
    record(tree_rendedit547, "Demo/Seed.swift.bak")
    assert run(tree_rendedit547, "Edit", {"file_path": "Demo/Seed.swift"}).returncode == 2
    assert bash(tree_rendedit547, "sed -i '' s/a/b/ Demo/Seed.swift").returncode == 2
def test_render_edits_file_is_protected(tree_rendedit547):
    record(tree_rendedit547, "Demo/Seed.swift")
    target = tree_rendedit547 / ".superlite" / "render-edits.json"
    for tool in ("Edit", "Write"):
        assert run(tree_rendedit547, tool, {"file_path": str(target)}).returncode == 2
        assert run(tree_rendedit547, tool, {"file_path": ".superlite/render-edits.json"}).returncode == 2
    assert bash(tree_rendedit547, "echo '{}' > .superlite/render-edits.json").returncode == 2
    assert bash(tree_rendedit547, "cp /tmp/x .superlite/render-edits.json").returncode == 2
def test_recorded_hardlink_is_blocked(tree_rendedit547):
    (tree_rendedit547 / "src").mkdir()
    (tree_rendedit547 / "src" / "app.py").write_text("a\n")
    try:
        os.link(tree_rendedit547 / "src" / "app.py", tree_rendedit547 / "Demo" / "Hard.swift")
    except OSError:
        pytest.skip("no hard links")
    record(tree_rendedit547, "Demo/Hard.swift")
    assert run(tree_rendedit547, "Write", {"file_path": str(tree_rendedit547 / "Demo" / "Hard.swift")}).returncode == 2
    assert run(tree_rendedit547, "Write", {"file_path": "Demo/Hard.swift"}).returncode == 2
    assert bash(tree_rendedit547, "sed -i '' s/a/b/ Demo/Hard.swift").returncode == 2
def test_recorded_symlink_is_blocked(tree_rendedit547):
    (tree_rendedit547 / "src").mkdir()
    (tree_rendedit547 / "src" / "app.py").write_text("a\n")
    try:
        os.symlink(tree_rendedit547 / "src" / "app.py", tree_rendedit547 / "Demo" / "Link.swift")
    except OSError:
        pytest.skip("no symlinks")
    record(tree_rendedit547, "Demo/Link.swift")
    assert run(tree_rendedit547, "Write", {"file_path": str(tree_rendedit547 / "Demo" / "Link.swift")}).returncode == 2
    assert run(tree_rendedit547, "Write", {"file_path": "Demo/Link.swift"}).returncode == 2
    assert bash(tree_rendedit547, "sed -i '' s/a/b/ Demo/Link.swift").returncode == 2


# --- guard_review_121
@pytest.fixture
def tree_revi121(proj):
    (proj / "src").mkdir()
    (proj / "src" / "a.py").write_text("x\n")
    (proj / "docs" / "plans").mkdir(parents=True)
    return proj
def at_revi121(proj, cmd, cwd):
    return run(proj, "Bash", {"command": cmd}, cwd=str(cwd)).returncode
# Relative cd steps walk from the shell's directory; a step into a missing folder leaves the directory unknown.
def test_relative_cd_walk_starts_at_the_cwd_and_a_missing_step_voids_it(tree_revi121):
    assert at_revi121(tree_revi121, "mkdir -p t/u; cd t/u; rm ../../src/a.py", tree_revi121) == 2
    assert at_revi121(tree_revi121, "ls; cd plans; rm ../../src/a.py", tree_revi121 / "docs") == 2
    # #122: a cd that starts its chain into an existing folder succeeds; one after `ls &&` may not run, so the cwd is a
    # base too: ../plans/p.md from docs/ is plans/p.md, project code
    assert at_revi121(tree_revi121, "ls; cd plans; echo x > ../plans/p.md", tree_revi121 / "docs") == 0
    assert at_revi121(tree_revi121, "ls && cd plans; echo x > ../plans/p.md", tree_revi121 / "docs") == 2
    assert at_revi121(tree_revi121, "ls; cd plans; echo x > ./p.md", tree_revi121 / "docs") == 0
# A wrapper's --opt=value is its option, not the end of the wrapper.
@pytest.mark.parametrize("cmd", [
    "sudo --user=root -E rm src/a.py",
    "env --unset=X -i rm src/a.py",
    "timeout --kill-after=2 -s KILL 5 rm src/a.py",
    "nice --adjustment=3 -n 2 rm src/a.py",
])
def test_wrapper_long_options_with_values(tree_revi121, cmd):
    assert bash(tree_revi121, cmd).returncode == 2, cmd
# env -S splits its string into the command; sudo -s / -i with no command run a shell on stdin.
@pytest.mark.parametrize("cmd,code", [
    ("env -S 'rm src/a.py'", 2),
    ("env -S 'sed -i s/a/b/' src/a.py", 2),
    ("env --split-string='rm src/a.py'", 2),
    ("env -S 'echo hi' > /tmp/x", 0),
    ("sudo -s <<'EOF'\nrm src/a.py\nEOF", 2),
    ("sudo -i <<'EOF'\nrm src/a.py\nEOF", 2),
    ("sudo -s <<'EOF'\necho hi > /tmp/x\nEOF", 0),
])
def test_env_split_string_and_sudo_shell(tree_revi121, cmd, code):
    assert bash(tree_revi121, cmd).returncode == code, cmd
# Heredocs: an fd prefix, and several on one line, each body read in order.
@pytest.mark.parametrize("cmd,code", [
    ("bash 0<<'EOF'\nrm src/a.py\nEOF", 2),
    ("bash <<A; cat <<B >/dev/null\nrm src/a.py\nA\nB", 2),
    ("cat <<A; bash <<B\nrm src/a.py\nA\nrm src/a.py\nB", 2),
    ("cat <<A; bash <<'B'\nrm src/a.py\nA\necho hi\nB", 0),
    ("cat <<<x; bash <<'B'\nrm src/a.py\nB", 2),
    ("python3<<'EOF'\nprint(1)\nEOF", 0),
    ("cat <\"in.txt\" >/dev/null; bash <<'EOF'\nrm src/a.py\nEOF", 2),
])
def test_heredoc_forms(tree_revi121, cmd, code):
    assert bash(tree_revi121, cmd).returncode == code, cmd
# tar/unzip: a directory inside an option cluster or old-style word; extraction to stdout writes nothing.
def test_archive_clusters_and_stdout(tree_revi121, tmp_path_factory):
    out = tmp_path_factory.mktemp("elsewhere")
    for cmd in (f"tar -xzC {tree_revi121}/src -f /tmp/x.tgz", f"tar xCf {tree_revi121}/src /tmp/x.tar",
                f"unzip -od {tree_revi121}/src /tmp/x.zip", f"tar -x -C{tree_revi121}/src -f /tmp/x.tar"):
        assert at_revi121(tree_revi121, cmd, out) == 2, cmd
    for cmd in (f"tar -xzC {out} -f /tmp/x.tgz", "tar -xzf /tmp/x.tgz", f"unzip -od {out} /tmp/x.zip"):
        assert at_revi121(tree_revi121, cmd, out) == 0, cmd
    for cmd in ("tar -xOf /tmp/x.tar a.txt", "tar --to-stdout -xf /tmp/x.tar", "tar -xf /tmp/x.tar -O"):
        assert bash(tree_revi121, cmd).returncode == 0, cmd
# git: a folder operand stands for what lies in it; forced discards block in the project.
@pytest.mark.parametrize("cmd,code", [
    ("git clean -fd docs/plans", 0),
    ("git restore .superlite", 0),
    ("git rm -r docs/plans", 0),
    ("git restore docs/plans/", 0),
    ("git rm -r src", 2),
    ("git clean -fd docs", 2),
    ("git checkout -f", 2),
    ("git checkout --force main", 2),
    ("git switch --discard-changes main", 2),
    ("git switch -f main", 2),
    ("git checkout-index -a -f", 2),
    ("git checkout-index --all", 2),
    ("git read-tree -u --reset HEAD", 2),
    ("git read-tree -m -u HEAD", 2),
    ("git switch main", 0),
    ("git switch -c fix", 0),
    ("git read-tree HEAD", 0),
    ("git -C /tmp/other checkout -f", 0),
])
def test_git_folders_and_forced_forms(tree_revi121, cmd, code):
    assert bash(tree_revi121, cmd).returncode == code, cmd
# env -C / sudo -D are read off env's and sudo's own option words only, case-sensitively.
def test_directory_options_only_on_the_wrappers_own_words(tree_revi121, tmp_path_factory):
    out = tmp_path_factory.mktemp("elsewhere")
    assert at_revi121(tree_revi121, "env LC_ALL=C python3 -c \"open('out.txt','w')\"", out) == 0
    assert at_revi121(tree_revi121, "env X=1 sh -c 'echo x > notes.md'", tree_revi121 / "docs") == 0
    assert at_revi121(tree_revi121, f"env -C {tree_revi121} rm src/a.py", out) == 2
    assert at_revi121(tree_revi121, f"env -u X -C {tree_revi121} rm src/a.py", out) == 2
    assert at_revi121(tree_revi121, f"sudo -D {tree_revi121} rm src/a.py", out) == 2
    assert at_revi121(tree_revi121, f"sudo --chdir={tree_revi121} rm src/a.py", out) == 2
def test_hooks_doc_names_process_substitution():
    from pathlib import Path
    doc = (Path(__file__).resolve().parents[2] / "docs" / "hooks.md").read_text()
    line = [x for x in doc.splitlines() if x.startswith("- `block-coordinator-edits`")][0]
    assert "process substitution" in line
# Round 2 of the review.
@pytest.mark.parametrize("cmd,code", [
    # the heredoc delimiter is the whole word; << inside $(( )) is a shift, no heredoc
    ("cat <<'EOF-1'\nx\nEOF-1\nrm src/a.py\nEOF", 2),
    ("cat <<EOF.x\nrm src/a.py\nEOF.x", 0),
    ("cat <<\\EOF\nrm src/a.py\nEOF", 0),
    ("echo $((1<<x))\nrm src/a.py\nx", 2),
    ("(( y = 1 << 2 ))\nrm src/a.py\n2", 2),
    ("echo $(( (1<<2) + 1 )) && cat <<'EOF'\nrm src/a.py\nEOF", 0),
    # here-string words: an escaped space joins, $'...' is a quoted string
    ("bash <<< rm\\ src/a.py", 2),
    ("bash <<< $'rm src/a.py'", 2),
    ("env -S $'rm src/a.py'", 2),
    ("bash -c $'rm src/a.py'", 2),
    ("eval $'rm src/a.py'", 2),
    ("bash <<< echo\\ hi", 0),
])
def test_round2_heredoc_and_string_forms(tree_revi121, cmd, code):
    assert bash(tree_revi121, cmd).returncode == code, cmd
# env and sudo options are read like getopt, each wrapper with its own value letters.
@pytest.mark.parametrize("cmd", [
    "env -iS 'rm src/a.py'",
    "sudo -Eu root rm src/a.py",
    "sudo -S rm src/a.py",
    "env -P /bin rm src/a.py",
    "sudo -u root -S -E rm src/a.py",
    "env -u X -iS 'rm src/a.py'",
])
def test_round2_wrapper_clusters(tree_revi121, cmd):
    assert bash(tree_revi121, cmd).returncode == 2, cmd
@pytest.mark.parametrize("cmd,code", [
    ("git clean -fdx -e.env", 2),
    ("git restore -sv2-RELEASE src/a.py", 2),
    ("git checkout -bfix", 0),
    ("git switch -cfix", 0),
    ("git switch -Cfix origin/main", 0),
    ("git am /tmp/x.patch", 2),
    ("git -C /tmp/other am /tmp/x.patch", 0),
    ("unzip -Plazy /tmp/x.zip", 2),
    ("unzip -P lazy -l /tmp/x.zip", 0),
])
def test_round2_option_values_and_git_am(tree_revi121, cmd, code):
    assert bash(tree_revi121, cmd).returncode == code, cmd
def test_round2_git_directory_candidates_and_work_tree(tree_revi121, tmp_path_factory):
    out = tmp_path_factory.mktemp("elsewhere")
    assert at_revi121(tree_revi121, "ls; cd src; git checkout a.py", tree_revi121) == 2
    assert at_revi121(tree_revi121, f"git --git-dir={tree_revi121}/.git --work-tree={tree_revi121} -C /tmp checkout -- src/a.py", out) == 2
    assert at_revi121(tree_revi121, f"tar -xf /tmp/x.tar --cd {tree_revi121}/src", out) == 2
    assert at_revi121(tree_revi121, f"tar -xf /tmp/x.tar --cd={tree_revi121}/src", out) == 2
    assert at_revi121(tree_revi121, f"tar -xf /tmp/x.tar --cd {out}", out) == 0


# --- guard_review_124
@pytest.fixture
def tree_revi124(proj):
    (proj / "src").mkdir()
    (proj / "src" / "a.py").write_text("x\n")
    (proj / ".superlite" / "fixes").mkdir()
    (proj / "docs" / "plans").mkdir(parents=True)
    return proj
def at_revi124(proj, cmd, cwd=None):
    return run(proj, "Bash", {"command": cmd.replace("PROJ", str(proj))}, cwd=str(cwd or proj))
def states(tree_revi124, factory):
    return (tree_revi124, idle(factory.mktemp("idle")), human(factory.mktemp("human")))
# Item 13: next to a protected name every .replace( blocks unless it reads as str.replace (quoted first argument, comma).
@pytest.mark.parametrize("cmd", [
    f"python3 -c \"from pathlib import Path; Path('/tmp/s').write_text('x'); Path('/tmp/s').replace(str(Path('.superlite/{ORCH}')))\"",
    f"python3 -c \"import os; from pathlib import Path; d='.superlite'; Path('/tmp/s').write_text('x'); Path('/tmp/s').replace(Path(os.path.join(d, '{ORCH}')))\"",
    f"python3 -c \"from pathlib import Path; Path('/tmp/s').write_text('x'); Path('/tmp/s').replace(t := '.superlite/{ORCH}')\"",
    f"python3 -c \"from pathlib import Path; p='.superlite/{ORCH}'; Path('/tmp/s').write_text('x'); Path('/tmp/s').replace(p)\"",
    # a trailing comma is no second argument
    f"python3 -c \"from pathlib import Path; Path('/tmp/s').write_text('x'); Path('/tmp/s').replace('.superlite/{ORCH}', )\"",
])
def test_item13_replace_onto_a_protected_file_blocks_in_every_state(tree_revi124, tmp_path_factory, cmd):
    for p in states(tree_revi124, tmp_path_factory):
        r = at_revi124(p, cmd)
        assert r.returncode == 2, (p, cmd)
        assert "never written directly" in r.stderr, (p, cmd)
@pytest.mark.parametrize("cmd", [
    f"python3 -c \"from pathlib import Path; Path('/tmp/s').write_text(open('.superlite/{ORCH}').read().replace('a', 'b'))\"",
    f"python3 -c \"from pathlib import Path; Path('/tmp/s').write_text(open('.superlite/{ORCH}').read().replace(\\\"a\\\" , 'b'))\"",
])
def test_item13_str_replace_next_to_the_name_passes(tree_revi124, tmp_path_factory, cmd):
    for p in states(tree_revi124, tmp_path_factory):
        assert at_revi124(p, cmd).returncode == 0, (p, cmd)
# Item 12: redirect words after `--` are no git paths.
@pytest.mark.parametrize("cmd,code", [
    ("git checkout -- docs/plans/p.md 2>/dev/null", 0),
    ("git checkout -- docs/plans/p.md 2> /dev/null", 0),
    ("git restore -- docs/plans/p.md >/dev/null 2>&1", 0),
    ("git checkout -- src/a.py 2>/dev/null", 2),
    ("git checkout -- docs/plans/p.md > src/b.py", 2),
])
def test_item12_redirects_after_double_dash_are_not_paths(tree_revi124, cmd, code):
    assert at_revi124(tree_revi124, cmd).returncode == code, cmd
# Item 1: a heredoc ends only on its exact delimiter line (`<<-` strips leading tabs only).
RM = "r" + "m"
@pytest.mark.parametrize("cmd,code", [
    (f"cat <<A\n A\ncat <<B\nA\n{RM} src/a.py\nB", 2),
    (f"cat <<A\nA \ncat <<B\nA\n{RM} src/a.py\nB", 2),
    (f"cat <<-A\n  A\ncat <<B\nA\n{RM} src/a.py\nB", 2),
    (f"x=\"$(cat <<'A'\n A\ncat <<B\nA\n)\"\n{RM} src/a.py\nB", 2),
    ("cat <<-A > docs/plans/a.md\n\tbody\n\tA\necho x > docs/plans/b.md", 0),
    (f"cat <<-A > docs/plans/a.md\n\tA\ncat <<B > docs/plans/b.md\n{RM} src/a.py\nB", 0),
    ("cat <<A > docs/plans/a.md\nbody\nA\necho x > docs/plans/b.md", 0),
])
def test_item1_heredoc_ends_only_on_its_exact_delimiter(tree_revi124, cmd, code):
    assert at_revi124(tree_revi124, cmd).returncode == code, repr(cmd)
# Item 2: a << inside a comment starts no heredoc; a # inside a word starts no comment.
@pytest.mark.parametrize("cmd,code", [
    (f"echo hi # <<B\n{RM} src/a.py\nB", 2),
    (f"echo hi;# <<B\n{RM} src/a.py\nB", 2),
    (f"# <<B\n{RM} src/a.py\nB", 2),
    (f"echo hi # x \"$(cat <<'B'\n{RM} src/a.py\nB", 2),
    (f"echo a#b <<B > docs/plans/a.md\n{RM} src/a.py\nB", 0),
    (f"echo ${{#x}} <<B > docs/plans/a.md\n{RM} src/a.py\nB", 0),
    (f"echo 'a'#b <<B > docs/plans/a.md\n{RM} src/a.py\nB", 0),
])
def test_item2_a_heredoc_in_a_comment_is_no_heredoc(tree_revi124, cmd, code):
    assert at_revi124(tree_revi124, cmd).returncode == code, repr(cmd)
# Item 3: tar joins a relative -C onto the one before it; members may go to every -C, so each one is judged.
@pytest.mark.parametrize("cmd,code", [
    ("tar -xf /tmp/x.tar -C PROJ -C src", 2),
    ("tar -x -f /tmp/x.tar -CPROJ -Csrc", 2),
    ("tar --directory=PROJ --directory=src -xf /tmp/x.tar", 2),
    ("tar xCf PROJ /tmp/x.tar -C src", 2),
    ("tar -xf /tmp/x.tar -C PROJ/src a.py -C /tmp b", 2),
    ("tar -xf /tmp/x.tar -C PROJ -C .superlite", 0),
    ("tar -xf /tmp/x.tar -C /tmp -C PROJ/docs/plans", 0),
    ("tar -xf /tmp/x.tar -C PROJ/src -C /tmp", 0),
    ("tar -xf /tmp/x.tar a.py -C /tmp", 0),
])
def test_item3_tar_joins_relative_dirs_and_judges_each(tree_revi124, tmp_path_factory, cmd, code):
    assert at_revi124(tree_revi124, cmd, tmp_path_factory.mktemp("out")).returncode == code, cmd
# Item 4: tar takes a long option shortened to a prefix; an unclear prefix counts as the riskier option.
@pytest.mark.parametrize("cmd,out,code", [
    ("tar --ext -f /tmp/x.tar", 0, 2),
    ("tar --extr -f /tmp/x.tar", 0, 2),
    ("tar --ge -f /tmp/x.tar", 0, 2),
    ("tar -xf /tmp/x.tar --dir=PROJ/src", 1, 2),
    ("tar -xf /tmp/x.tar --dire PROJ/src", 1, 2),
    ("tar -xf /tmp/x.tar --to", 0, 2),
    ("tar -xf /tmp/x.tar --abs -C /tmp", 0, 2),
    ("tar -xf /tmp/x.tar --to-s", 0, 0),
    ("tar -tf /tmp/x.tar --dir=PROJ/src", 0, 0),
    ("tar -xf /tmp/x.tar --dir=/tmp", 0, 0),
])
def test_item4_tar_long_option_prefixes(tree_revi124, tmp_path_factory, cmd, out, code):
    cwd = tmp_path_factory.mktemp("out") if out else None
    assert at_revi124(tree_revi124, cmd, cwd).returncode == code, cmd
# Item 5: git takes a long option shortened to a unique prefix.
@pytest.mark.parametrize("cmd,code", [
    ("git reset --har", 2),
    ("git reset --m HEAD~1", 2),
    ("git reset --kee", 2),
    ("git checkout --forc", 2),
    ("git switch --discard main", 2),
    ("git switch --forc main", 2),
    ("git checkout-index --al", 2),
    ("git checkout --pathspec-fr=/tmp/l", 2),
    ("git restore --stag --work src/a.py", 2),
    ("git reset --mixed", 0),
    ("git reset --mi HEAD~1", 0),
    ("git rm --cac src/a.py", 0),
    ("git clean --dry", 0),
    ("git restore --stag src/a.py", 0),
])
def test_item5_git_long_option_prefixes(tree_revi124, cmd, code):
    assert at_revi124(tree_revi124, cmd).returncode == code, cmd
# Item 6: GIT_WORK_TREE and core.worktree name the work tree like --work-tree; a -c alias is judged as what it runs.
@pytest.mark.parametrize("cmd,out,code", [
    ("GIT_DIR=PROJ/.git GIT_WORK_TREE=PROJ git checkout -- src/a.py", 1, 2),
    ("env GIT_WORK_TREE=PROJ git checkout -- src/a.py", 1, 2),
    ("GIT_WORK_TREE='PROJ' git checkout -- src/a.py", 1, 2),
    ("export GIT_WORK_TREE=PROJ; git checkout -- src/a.py", 1, 2),
    ("git -C \"$X\" checkout -- src/a.py", 1, 2),
    ("git --git-dir=PROJ/.git -c core.worktree=PROJ checkout -- src/a.py", 1, 2),
    ("GIT_WORK_TREE=/tmp/x git checkout -- src/a.py", 1, 0),
    ("GIT_WORK_TREE=PROJ git --work-tree=/tmp/x checkout -- src/a.py", 1, 0),
    (f"git -c 'alias.x=!{RM} src/a.py' x", 0, 2),
    (f"git -c 'alias.x=!{RM}' x src/a.py", 0, 2),
    ("git -c alias.co=checkout co -- src/a.py", 0, 2),
    ("git -c alias.x='checkout -f' x", 0, 2),
    ("git --config-env=alias.x=CMD x", 0, 2),
    ("git -c include.path=/tmp/cfg x", 0, 2),
    (f"GIT_CONFIG_PARAMETERS=\"'alias.x=!{RM} src/a.py'\" git x", 0, 2),
    ("git -c alias.st=status st", 0, 0),
    ("git -c 'alias.x=!echo hi > docs/plans/a.md' x", 0, 0),
    ("git -c user.name=x checkout -- docs/plans/p.md", 0, 0),
])
def test_item6_git_work_tree_env_and_aliases(tree_revi124, tmp_path_factory, cmd, out, code):
    cwd = tmp_path_factory.mktemp("out") if out else None
    assert at_revi124(tree_revi124, cmd, cwd).returncode == code, cmd
def test_item6_an_alias_writing_a_protected_file_blocks_without_a_run(tmp_path):
    r = at_revi124(idle(tmp_path), f"git -c 'alias.x=!echo x > .superlite/{ORCH}' x")
    assert r.returncode == 2 and "never written directly" in r.stderr
# Item 7: a -c or eval body that reads stdin as its program runs the segment's heredocs and here-strings.
@pytest.mark.parametrize("cmd,code", [
    (f"bash -c \"$(cat)\" <<'EOF'\n{RM} src/a.py\nEOF", 2),
    (f"eval \"$(cat)\" <<'EOF'\n{RM} src/a.py\nEOF", 2),
    (f"eval `cat` <<'EOF'\n{RM} src/a.py\nEOF", 2),
    (f"bash -c \"$(cat)\" <<<'{RM} src/a.py'", 2),
    (f"bash -c 'source /dev/stdin' <<'EOF'\n{RM} src/a.py\nEOF", 2),
    (f"bash -c 'bash' <<<'{RM} src/a.py'", 2),
    (f"sh -c 'eval \"$(cat)\"' <<'EOF'\n{RM} src/a.py\nEOF", 2),
    (f"bash -c 'cat > docs/plans/a.md' <<'EOF'\n{RM} src/a.py\nEOF", 0),
    ("bash -c \"$(cat)\" <<'EOF'\necho x > docs/plans/a.md\nEOF", 0),
])
def test_item7_a_body_reading_stdin_runs_the_heredoc(tree_revi124, cmd, code):
    assert at_revi124(tree_revi124, cmd).returncode == code, repr(cmd)
# Item 8: an unquoted -c word is read like the shell reads it: escaped spaces join words, escapes are undone.
@pytest.mark.parametrize("cmd,code", [
    (f"bash -c {RM}\\ src/a.py", 2),
    (f"sh -ec {RM}\\ \\src/a.py", 2),
    (f"bash -c {RM}\\ 'src/a.py'", 2),
    (f"bash -c echo\\ x\\ >\\ docs/plans/a.md", 0),
    (f"bash -c {RM} src/a.py", 0),
])
def test_item8_an_unquoted_c_word_is_decoded(tree_revi124, cmd, code):
    assert at_revi124(tree_revi124, cmd).returncode == code, cmd
# Item 9: a command word glued to a redirect, after a leading redirect, or spelled with escapes is still the command.
@pytest.mark.parametrize("cmd,code", [
    (f"bash<<<'{RM} src/a.py'", 2),
    (f"bash<<<\"{RM} src/a.py\"", 2),
    (f"<<<'{RM} src/a.py' bash", 2),
    (f"{RM}>/dev/null src/a.py", 2),
    (f"/bin/{RM}>/dev/null src/a.py", 2),
    (f"{RM}&>/dev/null src/a.py", 2),
    (f"{RM}2>/dev/null src/a.py", 0),
    (f">/dev/null {RM} src/a.py", 2),
    (f"2>/dev/null {RM} src/a.py", 2),
    (f"> /tmp/o {RM} src/a.py", 2),
    (f"\\{RM} src/a.py", 2),
    (f"r\\m src/a.py", 2),
    (f"\\env {RM} src/a.py", 2),
    (f"env >/dev/null {RM} src/a.py", 2),
    ("\\git checkout -- src/a.py", 2),
    ("sed>/dev/null -i s/x/y/ src/a.py", 2),
    (f"{RM}>/dev/null docs/plans/a.md", 0),
    ("\\echo x > docs/plans/a.md", 0),
    ("echo x>docs/plans/a.md", 0),
    ("cat<docs/plans/p.md", 0),
    ("bash<<<'echo x > docs/plans/a.md'", 0),
])
def test_item9_the_command_word_is_read_past_redirects_and_escapes(tree_revi124, cmd, code):
    assert at_revi124(tree_revi124, cmd).returncode == code, cmd
# Item 10: a relative path is judged from every directory the relative cd steps visit, too; while the directory is
# unknown, a relative path that passes only by its allowed prefix (docs/plans/...) blocks (Max: "Block them").
@pytest.mark.parametrize("cmd,code", [
    ("ls; cd src; mkdir -p docs/plans; echo x > docs/plans/a.py", 2),
    ("ls | cat; cd src; mkdir -p docs/plans; echo x > docs/plans/a.py", 2),
    ("ls | cat; cd src; echo x > docs/plans/a.md", 2),
    ("ls | cat; cd src; echo x > docs/plans/a.md; cd sub; ls", 2),
    ("ls | cat; cd nope; echo x > docs/plans/a.md", 2),
    ("ls | cat; cd nope; echo x > ./docs/plans/a.md", 2),
    ("ls | cat; cd nope; echo x > .superlite/fixes/a.md", 2),
    ("bash -c 'cd /tmp; echo x > docs/plans/a.md'", 2),
    ("ls | cat; cd nope; echo x > SPEC.md", 0),
    ("ls | cat; cd nope; echo x > PROJ/docs/plans/a.md", 0),
    ("ls | cat; echo x > docs/plans/a.md", 0),
    ("ls | cat; cd src; echo x > SPEC.md", 0),
])
def test_item10_relative_paths_follow_the_cd_steps(tree_revi124, cmd, code):
    (tree_revi124 / "src" / "sub").mkdir()
    assert at_revi124(tree_revi124, cmd).returncode == code, cmd
def test_item10_an_unknown_directory_changes_nothing_without_a_run(tmp_path):
    assert at_revi124(idle(tmp_path), "ls | cat; cd nope; echo x > docs/plans/a.md").returncode == 0
# Item 11: a cd the cd block cannot read (c''d, "cd", c\d, a hidden pushd) leaves the directory unknown from there on.
@pytest.mark.parametrize("cmd,out,code", [
    (f"c''d PROJ/src; {RM} a.py", 1, 2),
    (f"\"cd\" PROJ/src; {RM} a.py", 1, 2),
    (f"c\\d PROJ/src; {RM} a.py", 1, 2),
    (f"pu''shd PROJ/src; {RM} a.py", 1, 2),
    (f"bash -c \"c''d PROJ/src; {RM} a.py\"", 1, 2),
    (f"cd PROJ/docs/plans && c''d PROJ/src && {RM} docs/plans/a.py", 0, 2),
    (f"cd PROJ/docs/plans && ls; c''d PROJ/src; {RM} a.py", 0, 2),
    (f"cd PROJ/docs/plans && ls; c''d PROJ/src; cd PROJ/docs/plans; {RM} a.md", 0, 2),
    ("c''d /tmp; ls", 1, 0),
    ("c''d PROJ/src; echo x > /tmp/o", 1, 0),
    ("cd PROJ/docs/plans && ls; echo x > a.md", 0, 0),
])
def test_item11_a_cd_the_cd_block_cannot_read_voids_the_base(tree_revi124, tmp_path_factory, cmd, out, code):
    cwd = tmp_path_factory.mktemp("out") if out else None
    assert at_revi124(tree_revi124, cmd, cwd).returncode == code, cmd
# Item 14: case B (one && chain, or one leading cd) is no sure walk when a command may move the shell unseen (source, .,
# eval, alias, enable, trap; also after VAR=, builtin, command, time), when the leading cd's folder cannot be entered, or
# when CDPATH may send a relative cd elsewhere. A leading cd into the project is then still judged as a directory.
@pytest.mark.parametrize("cmd,code", [
    ("cd PROJ/.superlite/fixes; source ./s.sh; echo x > a.py", 2),
    ("cd PROJ/.superlite/fixes; . ./s.sh; echo x > a.py", 2),
    ("cd PROJ/.superlite/fixes; eval \"$X\"; echo x > a.py", 2),
    ("cd PROJ/.superlite/fixes && source ./s.sh && echo x > a.py", 2),
    ("cd PROJ/.superlite/fixes; X=1 source ./s.sh; echo x > a.py", 2),
    ("cd PROJ/.superlite/fixes; time source ./s.sh; echo x > a.py", 2),
    ("cd PROJ/.superlite/fixes; builtin source ./s.sh; echo x > a.py", 2),
    ("cd PROJ/.superlite/fixes; alias ls=x; echo x > a.py", 2),
    ("cd PROJ/.superlite/fixes; 2>/dev/null eval \"$X\"; echo x > a.py", 2),
    ("echo a; cd PROJ/.superlite/fixes; X=1 source ./s.sh; echo x > a.py", 2),
    ("echo a; cd PROJ/.superlite/fixes; time eval \"$X\"; echo x > a.py", 2),
    ("cd PROJ/src; source ./s.sh; echo x > docs/plans/a.md", 2),
    ("cd PROJ/.superlite/fixes; if true; then source ./s.sh; fi; echo x > a.py", 2),
    ("cd PROJ/.superlite/fixes; for i in 1; do eval \"$X\"; done; echo x > a.py", 2),
    ("cd PROJ/.superlite/fixes; { . ./s.sh; }; echo x > a.py", 2),
    ("cd PROJ/.superlite/fixes; function f { source ./s.sh; }; f; echo x > a.py", 2),
    ("cd PROJ/.superlite/fixes; case x in x) source ./s.sh;; esac; echo x > a.py", 2),
    ("cd PROJ/.superlite/fixes; if true; then echo a; fi; echo x > a.py", 0),
    ("cd PROJ/.superlite/fixes; echo x > a.py", 0),
    ("cd PROJ/.superlite/fixes && echo x > a.md", 0),
    ("cd PROJ/.superlite/fixes; ls .; echo x > a.py", 0),
    ("cd PROJ; source .venv/bin/activate; echo x > .superlite/out.json", 0),
])
def test_item14_case_b_needs_a_shell_nothing_moves_unseen(tree_revi124, cmd, code):
    assert at_revi124(tree_revi124, cmd).returncode == code, cmd
def test_item14_a_leading_cd_into_a_folder_without_search_permission_is_no_walk(tree_revi124, tmp_path_factory):
    nox = tree_revi124 / ".superlite" / "nox"
    onx = tmp_path_factory.mktemp("onx")
    nox.mkdir()
    for d in (nox, onx):
        d.chmod(0o600)
    try:
        assert at_revi124(tree_revi124, "cd PROJ/.superlite/nox; echo x > a.py").returncode == 2
        assert at_revi124(tree_revi124, f"cd {onx}; {RM} a.py").returncode == 2
    finally:
        for d in (nox, onx):
            d.chmod(0o700)
@pytest.mark.parametrize("cmd,code", [
    ("cd fixes; echo x > a.py", 2),
    ("cd fixes; echo x > ./a.py", 2),
    ("cd fixes && echo x > a.py", 2),
    ("cd ./fixes; echo x > a.py", 0),
    ("cd PROJ/.superlite/fixes; echo x > a.py", 0),
])
def test_item14_cdpath_may_send_a_relative_cd_elsewhere(tree_revi124, monkeypatch, cmd, code):
    (tree_revi124 / "src" / "fixes").mkdir()
    monkeypatch.setenv("CDPATH", str(tree_revi124 / "src"))
    assert at_revi124(tree_revi124, cmd, tree_revi124 / ".superlite").returncode == code, cmd
def test_item14_cdpath_set_in_the_command_voids_relative_cds(tree_revi124):
    (tree_revi124 / "src" / "fixes").mkdir()
    assert at_revi124(tree_revi124, "CDPATH=PROJ/src; cd fixes; echo x > ./a.py", tree_revi124 / ".superlite").returncode == 2
# Item 15: next to a protected file's name, a move, copy or link API blocks in every state, with no writer call too.
@pytest.mark.parametrize("cmd", [
    f"python3 -c \"import shutil; shutil.copy('/tmp/p', '.superlite/{ORCH}')\"",
    f"python3 -c \"import os; os.replace('/tmp/p', '.superlite/{ORCH}')\"",
    f"python3 -c \"from pathlib import Path; Path('/tmp/p').rename('.superlite/{ORCH}')\"",
    f"node -e \"require('fs').copyFileSync('/tmp/p', '.superlite/{ORCH}')\"",
    "python3 -c \"import os; os.symlink('/tmp/p', '.superlite/human-replies.jsonl')\"",
    f"bash -c \"python3 -c 'import shutil; shutil.move(\\\"/tmp/p\\\", \\\".superlite/{ORCH}\\\")'\"",
])
def test_item15_a_move_api_next_to_a_protected_name_blocks_without_a_writer(tree_revi124, tmp_path_factory, cmd):
    for p in states(tree_revi124, tmp_path_factory):
        r = at_revi124(p, cmd)
        assert r.returncode == 2, (p, cmd)
        assert "never written directly" in r.stderr, (p, cmd)
@pytest.mark.parametrize("cmd", [
    f"python3 -c \"import json; print(json.load(open('.superlite/{ORCH}')))\"",
    f"echo \"shutil.copy('/tmp/p', '.superlite/{ORCH}')\"",
    "python3 -c \"import shutil; shutil.copy('/tmp/p', '/tmp/q')\"",
])
def test_item15_reads_and_quoted_text_pass(tree_revi124, tmp_path_factory, cmd):
    for p in states(tree_revi124, tmp_path_factory):
        assert at_revi124(p, cmd).returncode == 0, (p, cmd)
# Review round 1 (#124).
# R1-1: a git operand glued to a redirect keeps the text before it (main blocked these; regression).
@pytest.mark.parametrize("cmd,code", [
    ("git checkout -- src/a.py>/dev/null", 2),
    ("git restore -- src/a.py>/dev/null", 2),
    ("git rm -- src/a.py2>/dev/null", 2),
    ("git checkout HEAD src/a.py>/dev/null", 2),
    ("git checkout -- docs/plans/p.md>/dev/null", 0),
    ("git checkout -- docs/plans/p.md 2>/dev/null", 0),
])
def test_r1_git_operand_glued_to_a_redirect(tree_revi124, cmd, code):
    assert at_revi124(tree_revi124, cmd).returncode == code, cmd
# R1-2: an alias that runs another -c alias blocks (one level deep); a ! alias runs at the work tree's top.
@pytest.mark.parametrize("cmd,cwd,code", [
    (f"git -c alias.a=b -c 'alias.b=!{RM} src/a.py' a", "", 2),
    ("git -c alias.a=b -c alias.b=status a", "", 2),
    ("git -c 'alias.w=!printf x > src/a.py' w", "docs/plans", 2),
    ("git -c 'alias.w=!printf x > docs/plans/a.md' w", "docs/plans", 0),
])
def test_r1_git_alias_chains_and_shell_alias_directory(tree_revi124, cmd, cwd, code):
    assert at_revi124(tree_revi124, cmd, tree_revi124 / cwd if cwd else None).returncode == code, cmd
# R1-3: a git config written, or a git dir named, in the command is a config the guard cannot read.
@pytest.mark.parametrize("cmd,out,code", [
    (f"git config alias.w '!{RM} src/a.py' && git w", 0, 2),
    ("git --git-dir=PROJ/.git config core.worktree PROJ && git --git-dir=PROJ/.git checkout HEAD -- src/a.py", 1, 2),
    ("GIT_DIR=PROJ/.git git x", 0, 2),
    ("git config user.name x && git status", 0, 0),
    ("git --git-dir=PROJ/.git log", 1, 0),
])
def test_r1_git_config_in_the_command_is_unknown(tree_revi124, tmp_path_factory, cmd, out, code):
    cwd = tmp_path_factory.mktemp("out") if out else None
    assert at_revi124(tree_revi124, cmd, cwd).returncode == code, cmd
# R1-4: while the directory is unknown, a relative path ending in a protected name is protected; an unreadable git
# directory, and a stdin body after a cd, judge from the root with the directory unknown.
def test_r1_unknown_dir_and_a_protected_name(tmp_path):
    p = idle(tmp_path)
    for cmd in (f"c''d .superlite; printf '{{}}' > {ORCH}", "ls | cat; cd nope; printf x > human-replies.jsonl"):
        r = at_revi124(p, cmd)
        assert r.returncode == 2 and "never written directly" in r.stderr, cmd
    assert at_revi124(p, "c''d .superlite; printf x > notes.md").returncode == 0
@pytest.mark.parametrize("cmd,code", [
    ("git -C \"$X\" checkout HEAD -- docs/plans/p.md", 2),
    ("cd src; bash -c \"$(cat)\" <<'EOF'\necho x > docs/plans/a.md\nEOF", 2),
    ("git -C \"$X\" checkout HEAD -- SPEC.md", 0),
])
def test_r1_unknown_git_dir_and_stdin_body_judge_with_the_dir_unknown(tree_revi124, cmd, code):
    assert at_revi124(tree_revi124, cmd).returncode == code, repr(cmd)
# Last review (#124): a tar option's value is no member name, so it sends no extraction to the shell's directory.
@pytest.mark.parametrize("cmd,code", [
    ("tar -x --file /tmp/x.tar -C /tmp", 0),
    ("tar -x --fil /tmp/x.tar -C /tmp", 0),
    ("tar -xf /tmp/x.tar --strip-components 1 -C /tmp", 0),
    ("tar -x -I zstd -f /tmp/x.tar -C /tmp", 0),
    ("tar -x --use-compress-program zstd -f /tmp/x.tar -C /tmp", 0),
    ("tar -x --exclude a.py -f /tmp/x.tar -C /tmp", 0),
    ("tar -x --file /tmp/x.tar a.py -C /tmp", 2),
    ("tar -x --strip-components 1 -f /tmp/x.tar", 2),
    ("tar -x --exclude a.py -f /tmp/x.tar", 2),
])
def test_last_tar_option_values_are_no_members(tree_revi124, cmd, code):
    assert at_revi124(tree_revi124, cmd).returncode == code, cmd


# --- guard_scratch_746
@pytest.fixture
def troot(monkeypatch, tmp_path):
    r = tmp_path / "troot"
    r.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(r))
    return str(r)
def _py(code):
    return guard_tools.targets(["python3", "-c", code], text=code)
@pytest.mark.parametrize("code,want", [
    ('x = f"run() {y}"\n', 'x = f"' + " " * 6 + '{y}"\n'),
    ("x = f'{{a}} {b!r:>{w}}'\n", "x = f'" + " " * 6 + "{b!r:>{w}}'\n"),
    ('x = rf"run( {y}"\n', 'x = rf"' + " " * 5 + '{y}"\n'),
    ('x = f"""a\n{b}"""\n', 'x = f""" \n{b}"""\n'),
    ('x = "run()"  # open(\n', "x = " + " " * 16 + "\n"),
])
def test_mask_blanks_fstring_literal_parts(code, want):
    assert guard_tools._mask(code) == want
@pytest.mark.parametrize("code", [
    'import sys\nprint(f"run() {sys.argv[1]}")\n',
    "import sys\nprint(f\"open('src/a.py', 'w') {sys.argv[1]}\")\n",
    'import sys\nprint(f"{{run()}} {sys.argv[1]:>{10}} run()")\n',
    'print(f"""run(\n{1}""")\n',
    "print(F'run() {1}')\n",
])
def test_fstring_literal_text_is_no_call(code):
    assert _py(code) == []
def test_fstring_field_code_is_still_judged():
    assert _py("print(f\"{open('src/a.py', 'w').write('y')}\")\n") == ["src/a.py"]
    # code that can run text (subprocess) keeps every string visible, so the f-string's "run()" still reads as a call
    assert _py("import subprocess\nprint(f\"run() {1}\")\nsubprocess.run(['rm', 'src/a.py'])\n") == ["?", "src/a.py"]
    assert _py("import os\nprint(f\"run() {1}\")\nos.remove('src/a.py')\n") == ["src/a.py"]
@pytest.mark.parametrize("code", [
    "import tempfile, pathlib\nwith tempfile.TemporaryDirectory() as d:\n    (pathlib.Path(d) / 'x.txt').write_text('x')\n",
    "import tempfile, os\nwith tempfile.TemporaryDirectory(prefix='sl-', suffix='.d') as d:\n"
    "    open(os.path.join(d, 'x.txt'), 'w').write('x')\n",
    "import tempfile, os\nwith tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d, open('README') as f:\n"
    "    open(os.path.join(d, 'x.txt'), 'w')\n",
    "import tempfile, os\nd = tempfile.TemporaryDirectory().name\nopen(os.path.join(d, 'x.txt'), 'w')\n",
    "import tempfile, os\nt = tempfile.TemporaryDirectory()\nopen(os.path.join(t.name, 'x.txt'), 'w')\nt.cleanup()\n",
])
def test_temporary_directory_is_a_fresh_folder_below_the_temp_root(troot, code):
    assert _py(code) == [troot + "/?/x.txt"]
@pytest.mark.parametrize("code", [
    "import tempfile, os\nwith tempfile.TemporaryDirectory(dir='src') as d:\n    open(os.path.join(d, 'a'), 'w')\n",
    "import tempfile, os\nwith tempfile.TemporaryDirectory('', '', 'src') as d:\n    open(os.path.join(d, 'a'), 'w')\n",
    "import tempfile, os\nwith tempfile.TemporaryDirectory(prefix='../x') as d:\n    open(os.path.join(d, 'a'), 'w')\n",
    "import tempfile, os\ntempfile.tempdir = 'src'\nwith tempfile.TemporaryDirectory() as d:\n    open(os.path.join(d, 'a'), 'w')\n",
    "import os\nwith open('x') as d:\n    open(os.path.join(d, 'a'), 'w')\n",
    "import tempfile, os\nt = tempfile.TemporaryDirectory()\nt.name = 'src'\nopen(os.path.join(t.name, 'a'), 'w')\n",
    "import tempfile, os\nt = tempfile.TemporaryDirectory()\nsetattr(t, 'name', 'src')\nopen(os.path.join(t.name, 'a'), 'w')\n",
    "import tempfile, os\nt = tempfile.TemporaryDirectory()\nt = 'src'\nopen(os.path.join(t.name, 'a'), 'w')\n",
    "import tempfile\nt = tempfile.TemporaryDirectory()\nopen(f'{t}.txt', 'w')\n",
    "from tempfile import TemporaryDirectory\nimport os\nwith TemporaryDirectory() as d:\n    open(os.path.join(d, 'a'), 'w')\n",
])
def test_temporary_directories_the_guard_cannot_place_stay_unknown(troot, code):
    assert _py(code) == ["?"]
@pytest.mark.parametrize("code", [
    "import tempfile\nt = tempfile.TemporaryDirectory()\n(t := open('x'))\nopen(t.name + '/a', 'w')\n",
    "import tempfile\nt = tempfile.TemporaryDirectory()\nt.name, y = 'src', 1\nopen(t.name + '/a', 'w')\n",
    "import tempfile\nt = tempfile.TemporaryDirectory()\nfor t.name in ['src']: pass\nopen(t.name + '/a', 'w')\n",
    "import tempfile\nt = tempfile.TemporaryDirectory()\nu = t\nu.name = 'src'\nopen(t.name + '/a', 'w')\n",
    "import tempfile\nt = tempfile.TemporaryDirectory()\nvars(t)['name'] = 'src'\nopen(t.name + '/a', 'w')\n",
    "import tempfile\nt = tempfile.TemporaryDirectory()\nt.__dict__['name'] = 'src'\nopen(t.name + '/a', 'w')\n",
    "import tempfile, os\nt = tempfile.TemporaryDirectory()\n[t.name] = ['src']\nopen(os.path.join(t.name, 'a'), 'w')\n",
    "import tempfile, os\nt = tempfile.TemporaryDirectory()\n(t.name) = 'src'\nopen(os.path.join(t.name, 'a'), 'w')\n",
    "import tempfile, os\nt = tempfile.TemporaryDirectory()\nt.name: str = 'src'\nopen(os.path.join(t.name, 'a'), 'w')\n",
    "import tempfile, os\nt = tempfile.TemporaryDirectory()\ndel t.name\nopen(os.path.join(t.name, 'a'), 'w')\n",
])
def test_a_temporary_directory_object_used_in_any_other_way_stays_unknown(troot, code):
    assert _py(code) == ["?"]
def test_issue_fstring_script_runs(sproj, tmp_path_factory):
    sproj.put("x.py", 'import sys\nprint(f"run() {sys.argv[1]}")\n')
    r = sproj.sh("python3 .superlite/scratch/x.py v", env_extra={"TMPDIR": str(tmp_path_factory.mktemp("troot"))})
    assert r.returncode == 0, r.stderr
def test_issue_temporary_directory_script_runs(sproj, tmp_path_factory):
    sproj.put("t.py", 'import pathlib, tempfile\nwith tempfile.TemporaryDirectory() as d:\n'
                      '    p = pathlib.Path(d) / "x.txt"\n    p.write_text("x")\n')
    r = sproj.sh("python3 .superlite/scratch/t.py", env_extra={"TMPDIR": str(tmp_path_factory.mktemp("troot"))})
    assert r.returncode == 0, r.stderr
def test_scratch_fstring_field_writing_project_code_blocks(sproj):
    sproj.put("w.py", "print(f\"{open('src/a.py', 'w').write('y')}\")\n")
    r = sproj.sh("python3 .superlite/scratch/w.py")
    assert r.returncode == 2 and r.stderr.rstrip("\n").splitlines()[-1] == "Blocked target: src/a.py", r.stderr


# --- guard_script_run_693
def put_scrirun693(path, text, mode=0o644, when=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(text, bytes):
        path.write_bytes(text)
    else:
        path.write_text(text)
    path.chmod(mode)
    if when is not None:
        os.utime(path, (when, when))
    return path
@pytest.mark.parametrize("form", ["sh {o}/w.sh", "bash {o}/w.sh", "zsh {o}/w.sh", "{o}/w.sh", "source {o}/w.sh",
                                  ". {o}/w.sh", "bash < {o}/w.sh", "bash scripts/w.sh"])
def test_session_shell_script_writer_blocked(proj, out, form):  # noqa: F811
    put_scrirun693(out / "w.sh", "echo y > src/a.py\n", 0o755)
    put_scrirun693(proj / "scripts" / "w.sh", "echo y > src/a.py\n")
    r = bash(proj, form.format(o=out))
    assert r.returncode == 2, r.stderr
    assert r.stderr.splitlines()[-1] == "Blocked target: src/a.py"
@pytest.mark.parametrize("form", ["sh {o}/r.sh", "{o}/r.sh"])
def test_session_shell_script_reader_passes(proj, out, form):  # noqa: F811
    put_scrirun693(out / "r.sh", "wc -l src/a.py\n", 0o755)
    assert bash(proj, form.format(o=out)).returncode == 0
def test_session_script_eval_inside(proj, out):  # noqa: F811
    put_scrirun693(out / "e.sh", 'eval "$(echo rm -rf src)"\n')
    assert bash(proj, f"sh {out}/e.sh").returncode == 2
@pytest.mark.parametrize("kind", ["big", "latin", "mode0", "swift"])
def test_session_script_unreadable_refused(proj, out, kind):  # noqa: F811
    cmd, want = f"sh {out}/s", ""
    if kind == "big":
        put_scrirun693(out / "s", "# c\n" * 17500 + "ls\n")
        want = "over 65536 characters"
    elif kind == "latin":
        put_scrirun693(out / "s", b"\xff\xfe ls")
        want = "not UTF-8 text"
    elif kind == "mode0":
        if os.geteuid() == 0:
            pytest.skip("root reads mode 000")
        put_scrirun693(out / "s", "ls\n", 0)
        want = "unreadable"
    else:
        put_scrirun693(out / "s", "#!/usr/bin/env swift\nprint(1)\n", 0o755)
        cmd, want = f"{out}/s", "swift"
    r = bash(proj, cmd)
    assert r.returncode == 2, r.stderr
    assert want in r.stderr
def test_binary_and_missing_run(proj, out):  # noqa: F811
    put_scrirun693(out / "app", b"\x7fELF" + b"\0" * 64, 0o755)
    assert bash(proj, f"{out}/app --version").returncode == 0
    assert bash(proj, "bash nothere.sh").returncode == 0
    assert bash(proj, f"{out}/none.sh").returncode == 0
    assert bash(proj, 'bash "$SL" x').returncode == 0
def test_old_and_tracked_scripts_pass(proj, out):  # noqa: F811
    t = out / "t.jsonl"
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 3600))
    t.write_text(json.dumps({"type": "user", "timestamp": stamp}) + "\n")
    w = put_scrirun693(out / "w.sh", "echo y > src/a.py\n", when=time.time() - 7200)
    r = run(proj, "Bash", {"command": f"sh {w}"}, transcript_path=str(t))
    assert r.returncode == 0, r.stderr
    os.utime(w, None)
    r = run(proj, "Bash", {"command": f"sh {w}"}, transcript_path=str(t))
    assert r.returncode == 2, r.stderr
    subprocess.run(["git", "init", "-q"], cwd=proj, check=True)
    put_scrirun693(proj / "tools" / "w.sh", "echo y > src/a.py\n")
    subprocess.run(["git", "add", "tools/w.sh"], cwd=proj, check=True)
    r = run(proj, "Bash", {"command": "bash tools/w.sh"}, transcript_path=str(t))
    assert r.returncode == 0, r.stderr
def test_plugin_tree_exempt(tmp_path, monkeypatch):
    plugin = tmp_path / "plugin"
    monkeypatch.setattr(guard_judge, "PLUGIN_ROOT", os.path.realpath(plugin))
    sd = tmp_path / "sd"
    sd.mkdir()
    outside = tmp_path / "proj"
    (outside / ".superlite").mkdir(parents=True)
    s = put_scrirun693(plugin / "tools" / "s.sh", "ls\n")
    ctx = guard_judge._Ctx("", str(outside), "active", (str(sd),))
    assert guard_judge._session_written(os.path.realpath(s), ctx) is False
    inner = plugin / "proj"
    (inner / ".superlite").mkdir(parents=True)
    s2 = put_scrirun693(inner / "s.sh", "ls\n")
    ctx2 = guard_judge._Ctx("", str(inner), "active", (str(sd),))
    assert guard_judge._session_written(os.path.realpath(s2), ctx2) is True
def test_activate_still_passes(proj):  # noqa: F811
    put_scrirun693(proj / ".venv" / "bin" / "activate", "rm -rf src\n")
    assert bash(proj, "source .venv/bin/activate").returncode == 0


# --- guard_segments
PYW_segm = "python3 -c \"open('src/a.py','w')\""
def blocked(proj, cmd):
    assert bash(proj, cmd).returncode == 2, cmd
def allowed(proj, cmd):
    assert bash(proj, cmd).returncode == 0, cmd
def test_trailing_comment(proj):
    blocked(proj, "rm src/a.py # don't")
def test_quoted_heredoc_marker(proj):
    blocked(proj, 'echo "<<EOF"\nrm src/a.py')
    blocked(proj, "cat <<< hi\nrm src/a.py")
    blocked(proj, 'echo "<<EOF"\n' + PYW_segm)
    blocked(proj, "cat <<< hi\n" + PYW_segm)
def test_unterminated_heredoc(proj):
    blocked(proj, "cat <<EOF\nrm src/a.py")
def test_background_and_groups(proj):
    blocked(proj, "true & rm src/a.py")
    blocked(proj, "(rm src/a.py)")
    blocked(proj, "{ rm src/a.py; }")
    blocked(proj, "if x; then rm src/a.py; fi")
    blocked(proj, "while x; do rm src/a.py; done")
def test_clobber_redirect(proj):
    blocked(proj, "echo x >| src/a.py")
def test_shell_c_body_judged(proj):
    blocked(proj, 'bash -c "rm src/a.py"')
    blocked(proj, "sh -c 'rm src/a.py'")
    blocked(proj, 'bash -o pipefail -c "rm src/a.py"')
    blocked(proj, 'ksh -c "rm src/a.py"')
    blocked(proj, 'zsh -c "rm src/a.py"')
def test_substitution_body_judged(proj):
    blocked(proj, 'echo "$(true; python3 -c "open(\'src/a.py\',\'w\')")"')
    blocked(proj, 'echo "$(rm src/a.py)"')
    blocked(proj, "echo `rm src/a.py`")
def test_harmless_stays_allowed(proj):
    allowed(proj, 'echo "a & b"')
    allowed(proj, 'echo "if x; then rm src/a.py; fi"')
    allowed(proj, 'git commit -m "rm src/a.py"')
    allowed(proj, "cat <<EOF\nrm src/a.py\nEOF")
    allowed(proj, "echo hi # rm src/a.py")
    allowed(proj, "grep '<<EOF' src/a.py")
    allowed(proj, "gh issue create --title 'x > y' --body-file -")
def test_quoted_words_keep_order_across_segments(proj):
    # the regex engine may match the first or the last quoted text first; each Q mark must get its own text
    blocked(proj, 'echo "x" && bash -c "echo hi > src/a.py"')
    blocked(proj, "echo 'x' && sh -c \"echo hi > src/a.py\"")
    blocked(proj, 'echo "a" "b" && sh -c "echo hi > src/a.py"')
    blocked(proj, 'echo "x" | bash -c "cat > src/a.py"')
    blocked(proj, 'echo "a" > "docs/plans/p.md" && echo "b" > "src/a.py"')
    allowed(proj, 'echo "src/a.py" "x" > "docs/plans/p.md"')
    allowed(proj, 'echo "x" && bash -c "echo hi > docs/a.md"')
def test_eval_body_judged(proj):
    blocked(proj, 'eval "echo x > src/a.py"')
    blocked(proj, "echo 'a' && eval 'sed -i s/a/b/ src/a.py'")
    allowed(proj, 'eval "echo x > docs/a.md"')
    allowed(proj, 'eval "$(ssh-agent -s)"')
def test_sl_exemption_reads_the_raw_segment(proj):
    # the exemption must not read a quoted text: a path in a string is not an sl call (F-T8-1 #1)
    blocked(proj, 'sed -i "s#subagent-driven-development/scripts#x#" src/a.py')
    blocked(proj, 'echo "see subagent-driven-development/scripts" > src/app.py')
    allowed(proj, "/x/skills/subagent-driven-development/scripts/sl run_tests --fast tests/a.py")
    allowed(proj, "$SL run_tests --fast tests/a.py")
def test_open_rb_plus_is_a_write(proj):
    # F-T8-1 #2
    blocked(proj, "python3 -c \"open('src/a.py','rb+')\"")
    blocked(proj, "python3 -c \"open('src/a.py','r+b')\"")
    allowed(proj, "python3 -c \"open('src/a.py','rb')\"")
def test_quote_marks_survive_multiline_and_comments(proj):
    # F-T8-1 #3: a multi-line quote or a comment with a quote must not unpair the quoted texts
    blocked(proj, 'bash -c "rm src/a.py" # "x"')
    blocked(proj, 'echo "a" "multi\nline" && bash -c "rm src/a.py"')
    blocked(proj, 'echo "a" "multi\nline" && echo hi > "src/a.py"')
    blocked(proj, 'echo "multi\nline" # "c"\nbash -c "rm src/a.py"')
    allowed(proj, 'echo "a" "multi\nline" && bash -c "echo hi > docs/a.md"')
def test_eval_unquoted_words_judged(proj):
    # F-T8-1 #4
    blocked(proj, "eval rm src/a.py")
    blocked(proj, 'eval rm "src/a.py"')
    blocked(proj, "eval echo x > src/a.py")
    allowed(proj, "eval echo hi")
def test_escaped_substitutions_in_quotes_do_not_run(proj):
    # F-T8-1 #5
    allowed(proj, 'git commit -m "see \\`rm src/a.py\\` and \\$(rm src/a.py)"')
    blocked(proj, 'echo "$(rm src/a.py)"')
    blocked(proj, 'echo "x \\\\$(rm src/a.py)"')
def test_sed_empty_suffix_counts(proj):
    # F-T8-1 #6
    allowed(proj, "sed -i '' 's/x$/y/' /tmp/f")
    blocked(proj, "sed -i '' s/a/b/ src/a.py")
    blocked(proj, "sed -i '' 's/x$/y/' src/a.py")
    blocked(proj, "sed -i '' -e 's/x$/y/' src/a.py")


# --- guard_stdin_shell
def idle_proj(tmp_path):
    (tmp_path / ".superlite").mkdir()
    return tmp_path
@pytest.mark.parametrize("cmd", [
    "bash <<'EOF'\necho x > src/a.py\nEOF",
    "sh -s <<'EOF'\nrm src/a.py\nEOF",
    "bash <<EOF\nrm src/a.py\nEOF",
    "bash <<\"EOF\"\nrm src/a.py\nEOF",
    "bash -e <<-EOF\n\trm src/a.py\n\tEOF",
    "zsh<<'EOF'\nrm src/a.py\nEOF",
    "bash << 'EOF'\nrm src/a.py\nEOF",
    "bash <<- EOF\n\trm src/a.py\n\tEOF",
    "bash 2> /dev/null <<'EOF'\nrm src/a.py\nEOF",
    "bash --norc -x <<'EOF'\nrm src/a.py\nEOF",
    "echo hi && bash <<'EOF'\nrm src/a.py\nEOF",
    "sudo bash <<'EOF'\nrm src/a.py\nEOF",
    "env X=1 sh <<'EOF'\nrm src/a.py\nEOF",
    "bash -s -- arg <<'EOF'\nrm src/a.py\nEOF",
    "bash -o pipefail <<'EOF'\nrm src/a.py\nEOF",
    "bash /dev/stdin <<'EOF'\nrm src/a.py\nEOF",
    "bash - <<'EOF'\nrm src/a.py\nEOF",
    "source /dev/stdin <<'EOF'\nrm src/a.py\nEOF",
    ". /dev/stdin <<'EOF'\nrm src/a.py\nEOF",
    "bash <<'EOF'\nsed -i s/a/b/ src/a.py\nEOF",
    "bash <<'EOF'\necho ok\ncp /tmp/x src/a.py\nEOF",
    "bash <<'EOF' && echo done\nrm src/a.py\nEOF",
    # the same tag twice: the second body is the shell's program
    "cat > /tmp/notes <<'EOF'\nhello\nEOF\nbash <<'EOF'\nrm src/a.py\nEOF",
    "bash <<< 'rm src/a.py'",
    'sh <<< "echo x > src/a.py"',
    "bash <<<'rm src/a.py'",
])
def test_stdin_shell_program_is_judged(proj, cmd):
    assert bash(proj, cmd).returncode == 2, cmd
@pytest.mark.parametrize("cmd", [
    "cat <<'EOF'\nrm src/a.py\nEOF",
    "cat > /tmp/x.sh <<'EOF'\nrm src/a.py\nEOF",
    "bash script.sh <<'EOF'\nrm src/a.py\nEOF",
    "bash -c 'cat' <<'EOF'\nrm src/a.py\nEOF",
    "bash <<'EOF'\necho x > docs/plans/p.md\nEOF",
    "bash <<'EOF'\necho x > .superlite/fixes/F.md\nEOF",
    "bash <<'EOF'\necho x > /tmp/out.txt\nEOF",
    "cat > /tmp/a <<'EOF'\nrm src/a.py\nEOF\nbash <<'EOF'\necho hi\nEOF",
    "bash <<< 'echo hi'",
    "grep -c x <<< 'rm src/a.py'",
])
def test_stdin_data_and_allowed_programs_pass(proj, cmd):
    assert bash(proj, cmd).returncode == 0, cmd
def test_stdishel_outside_a_run_only_protected_files_block(tmp_path):
    p = idle_proj(tmp_path)
    assert bash(p, "bash <<'EOF'\nrm src/a.py\nEOF").returncode == 0
    assert bash(p, "bash <<'EOF'\necho x > .superlite/orchestrator.json\nEOF").returncode == 2
def test_hooks_doc_names_the_stdin_shell_rule_and_its_limit():
    from pathlib import Path
    doc = (Path(__file__).resolve().parents[2] / "docs" / "hooks.md").read_text()
    line = [x for x in doc.splitlines() if x.startswith("- `block-coordinator-edits`")][0]
    for s in ("stdin shell's program", "piped into a shell", "`nohup`, `timeout`, `nice` and `exec`"):
        assert s in line, s


# --- guard_targets
@pytest.fixture
def T_targ(tmp_path_factory):
    return str(tmp_path_factory.mktemp("outside"))
def test_quoted_target_judged(proj, T_targ):
    assert bash(proj, f'cd {T_targ} && echo x > "{proj}/.superlite/orchestrator.json"').returncode == 2
    assert bash(proj, f'cd {T_targ} && rm "{proj}/src/a.py"').returncode == 2
    assert bash(proj, f'rm "{T_targ}/x"').returncode == 0
    assert bash(proj, f"echo x > '{proj}/src/a.py'").returncode == 2
    assert bash(proj, 'rm "$HOME/x y"').returncode == 0
    assert bash(proj, f'HOME={proj}; rm "$HOME/src/a.py"').returncode == 2
def test_cd_only_when_it_moves(proj, T_targ):
    assert bash(proj, "cd /nonexistent-dir; rm src/a.py").returncode == 2
    assert bash(proj, f"cd {T_targ} | true; rm src/a.py").returncode == 2
    assert bash(proj, f"cd {T_targ}; rm src/a.py").returncode == 0
    assert bash(proj, f"cd {T_targ} && rm src/a.py").returncode == 0
def test_dots_resolved(proj, T_targ):
    (proj / "src").mkdir()
    assert bash(proj, "cd src && rm ../b.py").returncode == 2
    assert bash(proj, f"rm ../{proj.name}/src/a.py").returncode == 2
    assert bash(proj, f"cd {T_targ} && rm ../x").returncode == 0
def test_protected_dots_when_idle(proj):
    (proj / ".superlite" / "pool.json").unlink()
    assert bash(proj, "echo x > .superlite/./orchestrator.json").returncode == 2
def test_project_variable_expanded(proj):
    assert bash(proj, "echo x > $CLAUDE_PROJECT_DIR/.superlite/orchestrator.json").returncode == 2
    assert bash(proj, "echo x > ${CLAUDE_PROJECT_DIR}/src/a.py").returncode == 2
def test_join_absolute_part(proj, T_targ):
    code = f"import os; open(os.path.join('{T_targ}','{proj}/src/a.py'),'w')"
    assert bash(proj, f'python3 -c "{code}"').returncode == 2
    code = f"from pathlib import Path; (Path('{T_targ}') / '{proj}/src/a.py').write_text('x')"
    assert bash(proj, f'python3 -c "{code}"').returncode == 2
    code = f"import os; open(os.path.join('{T_targ}','a.py'),'w')"
    assert bash(proj, f'python3 -c "{code}"').returncode == 0


# --- guard_time_739
UNK = guard_judge.Verdict("?", "?", "code")
@pytest.fixture
def P_time739(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", "docs/plans", ".superlite"):
        (p / d).mkdir(parents=True)
    return str(p)
def test_the_suite_raises_the_time_budget():
    # conftest.py sets it at import: hook subprocesses and nested pytest runs inherit it
    assert guard_judge._seconds() == 30.0
@pytest.mark.parametrize("raw,want", [
    ("30", 30.0), ("0.5", 0.5), ("12", 12.0),
    ("", 1.5), ("abc", 1.5), ("0", 1.5), ("-1", 1.5), ("31", 1.5), ("nan", 1.5), ("inf", 1.5),
])
def test_seconds_reads_the_variable(monkeypatch, raw, want):
    monkeypatch.setenv("SUPERLITE_GUARD_SECONDS", raw)
    assert guard_judge._seconds() == want
def test_seconds_without_the_variable_is_max_seconds(monkeypatch):
    monkeypatch.delenv("SUPERLITE_GUARD_SECONDS", raising=False)
    monkeypatch.setattr(guard_judge, "MAX_SECONDS", 2.5)
    assert guard_judge._seconds() == 2.5
def test_a_spent_time_budget_makes_the_command_unknown(P_time739, monkeypatch, proj):  # noqa: F811
    monkeypatch.setenv("SUPERLITE_GUARD_SECONDS", "1e-9")
    assert guard_judge.judge("echo hi > docs/plans/a.md", P_time739, P_time739, "active") == UNK
    assert bash(proj, "echo hi > docs/plans/a.md").returncode == 2  # the hook's judge reads it too
    monkeypatch.setenv("SUPERLITE_GUARD_SECONDS", "30")
    assert guard_judge.judge("echo hi > docs/plans/a.md", P_time739, P_time739, "active") is None
    assert bash(proj, "echo hi > docs/plans/a.md").returncode == 0
def test_the_step_budget_holds_with_a_raised_time_budget(P_time739, monkeypatch):
    monkeypatch.setenv("SUPERLITE_GUARD_SECONDS", "30")
    monkeypatch.setattr(guard_judge, "MAX_STEPS", 0)
    assert guard_judge.judge("echo hi > docs/plans/a.md", P_time739, P_time739, "active") == UNK


# --- guard_unknown_option_727
@pytest.mark.parametrize("cmd", [
    'sed "$F" s/a/b/ src/a.py',
    'perl "$F" -pe s/a/b/ src/a.py',
    'sed -n "$A" "$B" src/a.py',
    'cp "$F" src /tmp/n.py',
    'cp "$F" src/a.py /tmp/l.py',
    'install "$M" src/x /tmp/y',
    'rsync -a "$F" src/ /tmp/b/',
    'F=$(cat opts.txt); sed "$F" s/a/b/ src/a.py',
    "python3 - <<'EOF'\nimport subprocess, sys\np = sys.argv[1]\nsubprocess.run([\"sed\", p, \"s/a/b/\", \"src/a.py\"])\nEOF",
    "python3 -c 'import os; os.system(\"sed \\\"$F\\\" s/a/b/ src/a.py\")'",
])
def test_unknown_option_word_blocks(code_proj, cmd):  # #727
    assert bash(code_proj, cmd).returncode == 2, cmd
@pytest.mark.parametrize("cmd", [
    'sed -n "${A},${B}p" src/a.py',
    'sed -n "$R" "$f"',
    "sed -n '$p' src/a.py src/b.py",
    'sed "s/$A/$B/" src/a.py',
    'sed -e "$S" src/a.py',
    'perl -ne "$X" src/a.py',
    'cp "$f" /tmp/x/',
    'cp -r "$d" .superlite/scratch/',
    'for f in $(git ls-files src); do sed -n 1,5p "$f"; done',
    'git diff --name-only | xargs sed -n 1p',
])
def test_unknown_word_that_cannot_write_passes(code_proj, cmd):  # #727
    assert bash(code_proj, cmd).returncode == 0, cmd
@pytest.mark.parametrize("words,want", [
    (["tar", "?", "-f", "a.tar", "src/a.py"], ["?"]),  # ? may be -x
    (["tar", "-f", "a.tar", "?"], ["?"]),
    (["tar", "-xf", "a.tar", "-C", "/tmp/x", "?"], ["?"]),  # ? may be -P
    (["tar", "xf", "a.tar", "?"], ["?"]),
    (["tar", "$F", "a.tar"], ["?"]),  # the judge's word for an unread $F
    (["tar", "--extract", "-f", "a.tar", "?"], ["?"]),
    (["tar", "-czf", "/tmp/x.tgz", "?"], []),  # a literal create: one mode only
    (["tar", "-tzf", "?"], []),  # the value of -f, not an option
    (["tar", "czf", "?", "src/"], []),
    (["tar", "--create", "-f", "/tmp/x.tar", "?"], []),
    (["tar", "-cf", "x.tar", "--", "?"], []),
    (["tar", "-xOf", "a.tar", "?"], []),  # members go to stdout
    (["tar", "-f", "?", "-x"], ["./"]),
    (["tar", "-xf", "a.tar", "-C", "/tmp/x"], ["/tmp/x/"]),  # no unknown word: unchanged
    (["tar", "?", "-s,a,c,", "-f", "a.tar"], ["?"]),  # bsdtar -s value holds a letter that is no mode
    (["tar", "?", "-f", "a.tar", "-s|a|t|"], ["?"]),
])
def test_unknown_option_word_of_tar_727(words, want):
    assert guard_tools.targets(words) == want
@pytest.mark.parametrize("cmd", [
    'tar "$F" -f a.tar src/a.py',
    'tar -f a.tar "$F"',
    "python3 - <<'EOF'\nimport subprocess, sys\np = sys.argv[1]\nsubprocess.run([\"tar\", p, \"a.tar\"])\nEOF",
])
def test_unknown_tar_word_blocks(code_proj, cmd):  # #727
    assert bash(code_proj, cmd).returncode == 2, cmd
@pytest.mark.parametrize("cmd", [
    'tar -czf /tmp/x.tgz "$d"',
    'tar -tzf "$A"',
    'tar czf "$OUT" src/',
    "tar -xzf a.tgz -C /tmp/x",
])
def test_tar_that_cannot_extract_an_unknown_word_passes(code_proj, cmd):  # #727
    assert bash(code_proj, cmd).returncode == 0, cmd


# --- guard_wrappers
@pytest.mark.parametrize("cmd", [
    "nohup rm src/a.py",
    "nice rm src/a.py",
    "nice -n 5 rm src/a.py",
    "nice -10 rm src/a.py",
    "nice --adjustment=5 rm src/a.py",
    "timeout 5 rm src/a.py",
    "timeout -s KILL 5s rm src/a.py",
    "timeout --kill-after=2 5 rm src/a.py",
    "timeout --preserve-status 1m sed -i s/a/b/ src/a.py",
    "exec rm src/a.py",
    "exec -a name rm src/a.py",
    "nohup sed -i s/a/b/ src/a.py",
    "sudo nice rm src/a.py",
    "nohup nice timeout 5 cp /tmp/x src/a.py",
    "timeout 5 bash <<'EOF'\nrm src/a.py\nEOF",
])
def test_wrapped_writes_block(proj, cmd):
    assert bash(proj, cmd).returncode == 2, cmd
@pytest.mark.parametrize("cmd", [
    "nohup sleep 1 > /tmp/log 2>&1",
    "timeout 5 sleep 1",
    "timeout 5 rm /tmp/x",
    "nice -n 5 echo hi > docs/plans/p.md",
    "exec 3>&1",
    "nohup rm .superlite/tmp.json",
])
def test_wrapped_harmless_commands_pass(proj, cmd):
    assert bash(proj, cmd).returncode == 0, cmd


# --- guard_writers
def blocked_writ(proj, cmds):
    for c in cmds:
        assert bash(proj, c).returncode == 2, c
def test_sed_clusters(proj):
    blocked_writ(proj, ["sed -Ei s/a/b/ src/a.py", "sed -ni s/a/b/ src/a.py", "perl -0pi -e s/a/b/ src/a.py"])
def test_sed_every_operand(proj):
    blocked_writ(proj, ["sed -i s/a/b/ src/a.py docs/plans/p.md", "sed -i s/a/b/ docs/plans/p.md src/a.py"])
    assert bash(proj, "sed -i s/a/b/ docs/plans/p.md").returncode == 0
def test_ruby_php_writers(proj):
    blocked_writ(proj, ["ruby -e \"File.write('src/a.py','x')\"", "php -r \"file_put_contents('src/a.py','x');\""])
def test_open_update_mode(proj):
    blocked_writ(proj, ["python3 -c \"open('src/a.py','r+')\""])
def test_read_open_stays_allowed(proj):
    for c in ["python3 -c \"open('src/a.py').read()\"", "python3 -c \"open('src/a.py','r')\"",
              "sed -n 1,5p src/a.py", "sed -E s/a/b/ src/a.py", "perl -ne 'print' src/a.py",
              "ruby -e \"puts File.read('src/a.py')\""]:
        assert bash(proj, c).returncode == 0, c
def test_nested_interpreter_in_shell_c(proj):
    blocked_writ(proj, ["bash -o pipefail -c \"python3 -c \\\"open('src/a.py','w')\\\"\"",
                   "ksh -c \"python3 -c \\\"open('src/a.py','w')\\\"\""])
def test_hooks_doc_names_limit():
    from pathlib import Path
    doc = (Path(__file__).resolve().parents[2] / "docs" / "hooks.md").read_text()
    line = [x for x in doc.splitlines() if x.startswith("- `block-coordinator-edits`")][0]
    assert "best-effort" in line and "one level" in line
def test_sed_script_forms_never_hide_the_file(proj):
    blocked_writ(proj, ["sed -ie s/a/b/ src/a.py", "sed -i.bak s/a/b/ src/a.py", "sed -i '' s/a/b/ src/a.py",
                   "sed -i -e s/a/b/ src/a.py", "sed -e s/a/b/ -i src/a.py", "sed -ie -e s/a/b/ src/a.py",
                   "sed -i -es/a/b/ src/a.py", "sed -n -i -es/a/b/p src/a.py", "sed -i --expression=s/a/b/ src/a.py",
                   "sed --in-place --expression=s/a/b/ src/a.py", "sed -i --file=s.sed src/a.py",
                   "perl -i -pes/a/b/ src/a.py", "perl -pi -E s/a/b/ src/a.py"])
    for c in ["sed -i -es/a/b/ docs/plans/p.md", "sed -i --expression=s/a/b/ docs/plans/p.md",
              "sed -ie s/a/b/ docs/plans/p.md", "sed -i -e s/a/b/ -e s/c/d/ .superlite/x.md"]:
        assert bash(proj, c).returncode == 0, c


# --- guard_fleet_run_state_495
# tests/scripts/test_guard_fleet_run_state_495.py: rule 4 of hooks/block-coordinator-edits reads the session's own run (#495)
ROLES = ["implementer", "fixer-opus", "package-reviewer", "final-reviewer"]
class Env:
    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.home = tmp_path / "home"
        (self.home / "sessions").mkdir(parents=True)
        self.main = tmp_path / "main"
        (self.main / ".git").mkdir(parents=True)
        self.msd = self.main / ".superlite"
        self.msd.mkdir()
        (self.msd / "session").write_text("s1")
        self.wt = self.main / ".claude" / "worktrees" / "wt1"
        self.wt.mkdir(parents=True)
        (self.wt / ".git").write_text(f"gitdir: {self.main}/.git/worktrees/wt1\n")
        self.bind("s1", f"{self.msd}\n123\n{self.main}\n")
    def bind(self, sid, text):
        (self.home / "sessions" / sid).write_text(text)
    def on(self, folder, **owner):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "fleet.json").write_text(json.dumps({"on": True, "label": "sl:x", "next": 1, "workers": {}, **owner}, indent=2))
    def call(self, cwd, agent="superlite:final-reviewer", env=None):
        stdin = json.dumps({"session_id": "s1", "tool_name": "Agent", "cwd": str(cwd),
                            "tool_input": {"subagent_type": agent, "description": "d", "prompt": "p",
                                           **({"model": "sonnet"} if agent == "Explore" else {})}})
        e = {"SUPERLITE_HOME": str(self.home), "CLAUDE_PROJECT_DIR": "", "CLAUDE_PID": "999", **(env or {})}
        return run_hook("block-coordinator-edits", stdin, e, cwd)
@pytest.fixture
def e(tmp_path):
    return Env(tmp_path)
def test_worktree_ignores_main_checkout_fleet(e):
    e.on(e.msd)
    assert e.call(e.wt).returncode == 0
    assert not (e.msd / "incidents.jsonl").exists()
def test_worktree_own_fleet_blocks(e):
    e.on(e.msd)
    e.on(e.wt / ".superlite", owner_session="s1")
    r = e.call(e.wt)
    assert r.returncode == 2
    assert f"PLAN is the plan file, or {e.wt}/.superlite for a build without a plan." in r.stderr
    rows = (e.wt / ".superlite" / "incidents.jsonl").read_text().splitlines()
    assert json.loads(rows[-1])["rule"] == "fleet"
    assert not (e.msd / "incidents.jsonl").exists()
def test_main_checkout_keeps_binding(e):
    e.on(e.msd)
    r = e.call(e.main)
    assert r.returncode == 2
    assert f"or {e.msd} for a build without a plan." in r.stderr
def test_binding_inside_worktree_kept(e):
    w = e.wt / ".superlite"
    w.mkdir()
    (w / "session").write_text("s1")
    e.bind("s1", f"{w}\n123\n{e.wt}\n")
    e.on(w)
    (e.wt / "sub").mkdir()
    assert e.call(e.wt / "sub").returncode == 2
def test_private_folder_kept(e):
    p = e.home / "sessions" / "s1.d" / ".superlite"
    p.mkdir(parents=True)
    e.bind("s1", f"{p}\n123\n{e.main}\n")
    e.on(p)
    r = e.call(e.wt)
    assert r.returncode == 2
    assert str(p) in r.stderr
def test_submodule_git_file_is_no_worktree(e):
    sub = e.main / "sub"
    sub.mkdir()
    (sub / ".git").write_text("gitdir: ../.git/modules/sub\n")
    e.on(e.msd)
    assert e.call(sub).returncode == 2
def test_state_dir_env_wins(e):
    e.on(e.msd, owner_session="s0")
    assert e.call(e.wt, env={"SUPERLITE_STATE_DIR": str(e.msd)}).returncode == 2
def test_other_finished_session_passes(e):
    e.on(e.msd, owner_session="s0", owner_pid=111)
    assert e.call(e.main).returncode == 0
    assert not (e.msd / "incidents.jsonl").exists()
def test_own_session_blocks(e):
    e.on(e.msd, owner_session="s1", owner_pid=111)
    assert e.call(e.main).returncode == 2
def test_same_process_after_clear_blocks(e):
    e.on(e.msd, owner_session="s0", owner_pid=999)
    assert e.call(e.main).returncode == 2
def test_live_owner_bound_here_blocks(e):
    e.on(e.msd, owner_session="s0", owner_pid=111)
    e.bind("s0", f"{e.msd}/\n111\n")
    assert e.call(e.main).returncode == 2
def test_owner_bound_elsewhere_passes(e):
    e.on(e.msd, owner_session="s0", owner_pid=111)
    e.bind("s0", f"{e.tmp}/other/.superlite\n111\n")
    assert e.call(e.main).returncode == 0
def test_fleet_without_owner_blocks(e):
    e.on(e.msd)
    assert e.call(e.main).returncode == 2
@pytest.mark.parametrize("role", ROLES)
def test_generic_hint_names_the_no_plan_form(e, role):
    e.on(e.msd)
    r = e.call(e.main, agent=f"superlite:{role}")
    assert f"(fleet.md). PLAN is the plan file, or {e.msd} for a build without a plan. sl fleet off goes back to in-process agents." in r.stderr
def test_research_path_names_the_run_folder(e):
    e.on(e.wt / ".superlite", owner_session="s1")
    r = e.call(e.wt, agent="superlite:researcher")
    assert r.returncode == 2
    assert f"write the prompt to {e.wt}/.superlite/briefs/<name>.md;" in r.stderr
    assert f"PLAN is the plan file, or {e.wt}/.superlite before a plan exists." in r.stderr
def test_other_agents_pass_a_live_fleet(e):
    e.on(e.msd)
    assert e.call(e.main, agent="Explore").returncode == 0


# --- guard_git_metadata
@pytest.fixture(params=["active", "human"])
def state(request, proj, tmp_path_factory):  # noqa: F811
    if request.param == "active":
        return proj
    return human_proj(tmp_path_factory.mktemp("h"))
def test_exclude_allowed_in_both_states(state):
    assert bash(state, "echo '.claude/worktrees/' >> .git/info/exclude").returncode == 0
    assert run(state, "Write", {"file_path": ".git/info/exclude"}).returncode == 0
def test_worktree_add_with_exclude_passes(proj):  # noqa: F811
    assert bash(proj, "git worktree add wt -b b && echo wt >> .git/info/exclude").returncode == 0
@pytest.mark.parametrize("cmd", [
    "echo x > .git/hooks/pre-commit",
    "echo x >> .git/config",
    "echo x > .git/info/../hooks/pre-commit",
    "echo x > .git/info/exclude.bak",
])
def test_other_git_paths_stay_blocked(state, cmd):
    assert bash(state, cmd).returncode == 2
def test_block_message_names_the_target(proj):  # noqa: F811
    r = bash(proj, "echo x > src/a.py")
    assert r.returncode == 2 and r.stderr.splitlines()[-1] == "Blocked target: src/a.py"
    r = bash(proj, "echo a > docs/plans/p.md; echo b > lib/b.py")
    assert r.returncode == 2 and r.stderr.splitlines()[-1] == "Blocked target: lib/b.py"
    r = bash(proj, "git stash pop")
    assert r.returncode == 2 and r.stderr.splitlines()[-1] == "Blocked command: git stash pop"
def test_protected_file_message_unchanged(proj):  # noqa: F811
    r = run(proj, "Write", {"file_path": ".superlite/orchestrator.json"})
    assert r.returncode == 2
    assert "never written directly" in r.stderr
    assert "Blocked target" not in r.stderr and "Blocked command" not in r.stderr
@pytest.mark.parametrize("cmd, last", [
    ("echo x > 'my dir/a.py'", "Blocked target: my dir/a.py"),
    ("echo x | tee src/a.py", "Blocked target: src/a.py"),
    ("cp a.txt src/b.py", "Blocked target: src/b.py"),
    ("rm src/a.py", "Blocked target: src/a.py"),
    ("sed -i s/a/b/ src/a.py", "Blocked target: src/a.py"),
    ("echo x > ./src/a.py", "Blocked target: src/a.py"),
    ("git stash pop", "Blocked command: git stash pop"),
    ("python3 -c \"open('src/q.py','w').write('x')\"", "Blocked target: src/q.py"),
    ("cat <<EOF > src/h.py\nx\nEOF", "Blocked target: src/h.py"),
])
def test_last_line_is_clean_and_project_relative(proj, cmd, last):  # noqa: F811
    r = bash(proj, cmd)
    assert r.returncode == 2 and r.stderr.splitlines()[-1] == last
    assert not any(c in r.stderr for c in "\x03\x05\x06")
def test_tool_path_with_space_and_absolute_path(proj):  # noqa: F811
    r = run(proj, "Write", {"file_path": "my dir/a.py"})
    assert r.stderr.splitlines()[-1] == "Blocked target: my dir/a.py"
    r = run(proj, "Write", {"file_path": str(proj / "src" / "a.py")})
    assert r.stderr.splitlines()[-1] == "Blocked target: src/a.py"
def test_exclude_lookalikes_stay_blocked(state):
    for cmd in ("echo x > .git/info/exclude/x", "echo x > .git/info/./hooks/x", "cp a .git/hooks/x",
                "tee .git/config </dev/null"):
        assert bash(state, cmd).returncode == 2
def test_no_run_blocks_nothing_new(tmp_path):
    (tmp_path / ".superlite").mkdir()
    assert bash(tmp_path, "echo x > src/a.py").returncode == 0
    assert bash(tmp_path, "echo x >> .git/info/exclude").returncode == 0


# --- python_cache_parity_1529
SL = SCRIPTS / "sl"
def run_sl(cache, path, folder):
    env = {**os.environ, "PATH": path, "SUPERLITE_CACHE_DIR": str(cache), "PWD": str(folder)}
    for k in ("SUPERLITE_PYTHON", "VIRTUAL_ENV"):
        env.pop(k, None)
    return subprocess.run([BASH, str(SL), "pool", "--help"], capture_output=True, text=True,
                          env=env, cwd=str(folder))
def snap(f):
    return f.stat().st_ino, f.read_bytes()
def test_hook_hits_a_line_sl_wrote(proj, tmp_path):
    b, cache, path = setup(proj, tmp_path)
    assert run_sl(cache, path, tmp_path).returncode == 0
    f = cache / "python"
    before = snap(f)
    assert call(proj, cache, path, tmp_path).returncode == 2
    assert snap(f) == before
def test_sl_hits_a_line_the_hook_wrote(proj, tmp_path):
    b, cache, path = setup(proj, tmp_path)
    assert call(proj, cache, path, tmp_path).returncode == 2
    f = cache / "python"
    before = snap(f)
    assert run_sl(cache, path, tmp_path).returncode == 0
    assert snap(f) == before
def test_both_keys_survive(proj, tmp_path):
    b, cache, path = setup(proj, tmp_path)
    a, c = tmp_path / "a", tmp_path / "c"
    a.mkdir()
    c.mkdir()
    assert run_sl(cache, path, a).returncode == 0
    assert call(proj, cache, path, c).returncode == 2
    got = lines(cache)
    assert len(got) == 2
    assert got[0].startswith(keyof(path, c) + "\t") and got[1].startswith(keyof(path, a) + "\t")


# --- guard_fleet_private_plan_1072
# tests/scripts/test_guard_fleet_private_plan_1072.py: rule 4 names a session's private state folder as PLAN like any other (#1072, #1088)
AGENTS = ["superlite:researcher", "superlite:writer", "superlite:final-reviewer"]
def _private(e):
    p = e.home / "sessions" / "s1.d" / ".superlite"
    p.mkdir(parents=True)
    e.bind("s1", f"{p}\n123\n{e.main}\n")
    e.on(p)
    return p
@pytest.mark.parametrize("agent,tail", [("superlite:researcher", "before a plan exists."),
                                        ("superlite:writer", "for a build without a plan."),
                                        ("superlite:final-reviewer", "for a build without a plan.")])
def test_private_folder_named_as_plan_again(e, agent, tail):
    p = _private(e)
    r = e.call(e.main, agent=agent)
    assert r.returncode == 2
    assert f"PLAN is the plan file, or {p} {tail}" in r.stderr
    assert "never " not in r.stderr and "#1072" not in r.stderr
    rows = (p / "incidents.jsonl").read_text().splitlines()
    assert json.loads(rows[-1])["rule"] == "fleet"
@pytest.mark.parametrize("agent,tail", [("superlite:researcher", "before a plan exists."),
                                        ("superlite:writer", "for a build without a plan."),
                                        ("superlite:final-reviewer", "for a build without a plan.")])
def test_project_folder_text_unchanged(e, agent, tail):
    e.on(e.msd)
    r = e.call(e.main, agent=agent)
    assert r.returncode == 2
    assert f"PLAN is the plan file, or {e.msd} {tail}" in r.stderr and "never " not in r.stderr


# --- block_unsafe_kill
try:
    import resource
except ImportError:  # Windows: no child CPU time; _child_seconds falls back to wall time
    resource = None
needs_rusage = pytest.mark.skipif(resource is None, reason="no child CPU time on this OS")
HOOK_blocunsa = ROOT / "hooks" / "block-unsafe-kill"
# Git Bash on Windows (WSL's bash.exe in System32 would not see Windows paths), bash elsewhere.
@pytest.fixture
def fake_ps(tmp_path, monkeypatch):
    """A `ps` first on PATH that names a harmless command, so no test reaches the real process table."""
    bindir = tmp_path / "fakebin"
    bindir.mkdir()
    ps = bindir / "ps"
    ps.write_text("#!/bin/sh\necho /usr/bin/true\n", encoding="utf-8")
    ps.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ.get("PATH", ""))
def run_blocunsa(payload, tool="Bash", raw=None):
    if raw is None:
        raw = json.dumps({"tool_name": tool, "tool_input": {"command": payload}})
    return subprocess.run(
        [BASH, str(HOOK_blocunsa)], input=raw, capture_output=True, text=True
    )
def _child_seconds(fn):
    """Call fn once; return (its result, seconds). Seconds is the children's CPU time (#792): unlike wall time
    it does not grow while a parallel suite keeps the hook waiting for a core. Wall time where `resource` is missing."""
    if resource is None:
        t0 = time.monotonic()
        result = fn()
        return result, time.monotonic() - t0
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    result = fn()
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    return result, (after.ru_utime + after.ru_stime) - (before.ru_utime + before.ru_stime)
@pytest.mark.usefixtures("fake_ps")
def test_blocks_taskkill_im():
    for cmd in ("taskkill /F /IM python.exe", "taskkill //F //IM python.exe", "TASKKILL /im node.exe"):
        r = run_blocunsa(cmd)
        assert r.returncode == 2, cmd
        assert "PID" in r.stderr
@pytest.mark.usefixtures("fake_ps")
def test_blocks_pkill_killall_stop_process_name():
    for cmd, tool in (
        ("pkill -f server", "Bash"),
        ("killall node", "Bash"),
        ("Stop-Process -Name python -Force", "PowerShell"),
        ("stop-process -name python", "PowerShell"),
        ("kill -9 -1", "Bash"),
    ):
        assert run_blocunsa(cmd, tool).returncode == 2, cmd
@pytest.mark.usefixtures("fake_ps")
def test_allows_kill_by_pid():
    for cmd, tool in (
        ("kill 1234", "Bash"),
        ("kill -9 1234", "Bash"),
        ("taskkill /PID 1234", "Bash"),
        ("taskkill //F //PID 1234", "Bash"),
        ("Stop-Process -Id 12", "PowerShell"),
    ):
        r = run_blocunsa(cmd, tool)
        assert r.returncode == 0, cmd
        assert r.stdout == "" and r.stderr == ""
@pytest.mark.usefixtures("fake_ps")
def test_allows_unrelated_commands():
    for cmd in ("ls -la", "python -m pytest", "echo skill"):
        assert run_blocunsa(cmd).returncode == 0, cmd
    # other tools are ignored
    assert run_blocunsa("pkill x", tool="Read").returncode == 0
@pytest.mark.usefixtures("fake_ps")
def test_blocunsa_malformed_input_fails_open():
    for raw in ("", "not json", "[]", json.dumps({"tool_name": "Bash"}),
                json.dumps({"tool_name": "Bash", "tool_input": {"command": 5}})):
        r = run_blocunsa(None, raw=raw)
        assert r.returncode == 0, raw
        assert r.stdout == "" and r.stderr == ""
@pytest.mark.usefixtures("fake_ps")
def test_hooks_json_has_both_entries():
    data = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    assert "SessionStart" in data["hooks"]
    pre = data["hooks"]["PreToolUse"]
    assert {"Bash", "PowerShell", "Monitor"} <= set(pre[0]["matcher"].split("|"))
    assert pre[0]["hooks"][0]["command"] == 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/dispatch" PreToolUse'
    from superlite.hooks import (
        dispatch,  # the kill check runs first of the event's checks
    )
    assert dispatch.EVENTS["PreToolUse"][0][0] == "block-unsafe-kill"
    assert dispatch.CHECKS["block-unsafe-kill"].matcher == "Bash|PowerShell|Monitor"
@pytest.mark.usefixtures("fake_ps")
def test_blocks_multiline_and_escaped_newlines():
    for cmd in ("echo x\npkill -f y", "echo x\r\npkill -f y", "echo x\n\tkillall node"):
        assert run_blocunsa(cmd).returncode == 2, repr(cmd)
    # a literal backslash-n typed by the model is treated the same way
    assert run_blocunsa("echo x\npkill -f y").returncode == 2
@pytest.mark.usefixtures("fake_ps")
def test_blocks_get_process_pipe_taskkill_filter_kill_all():
    for cmd, tool in (
        ("Get-Process python | Stop-Process -Force", "PowerShell"),
        ("get-process -Name node|stop-process", "PowerShell"),
        ("taskkill /F /FI \"IMAGENAME eq python.exe\"", "Bash"),
        ("taskkill //FI \"STATUS eq running\"", "Bash"),
        ("kill -KILL -1", "Bash"),
        ("kill -s KILL -1", "Bash"),
    ):
        assert run_blocunsa(cmd, tool).returncode == 2, cmd
@pytest.mark.usefixtures("fake_ps")
def test_allows_pid_forms_of_new_rules():
    for cmd, tool in (
        ("Get-Process -Id 12 | Stop-Process -Id 12", "PowerShell"),
        ("kill -KILL 1234", "Bash"),
        ("kill -s KILL 1234", "Bash"),
        ("kill -9 12345", "Bash"),
        ("echo x\nkill 1234", "Bash"),
    ):
        assert run_blocunsa(cmd, tool).returncode == 0, cmd
# --- #666: only a command word is read; quotes, heredocs and other commands' arguments are data
TEXT_ONLY = (
    'echo "--- kill job 1 wrapper"',
    'sl feedback add "pkill -f server and killall node were refused as text"',
    "echo 'killall node'",
    'printf "%s\\n" "taskkill /F /IM python.exe"',
    'grep -rn "pkill\\|killall" hooks/',
    "grep -E '(pkill|killall)' notes.txt",
    "python3 -c \"import re; print(re.findall(r'\\b(kill|pkill|killall)\\b', 'x'))\"",
    "python3 -c 'import json; print(json.dumps({\"cmd\": \"killall node\"}))'",
    "python3 - <<'EOF'\nimport re\nPAT = re.compile(r'\\b(kill|pkill|killall)\\b')\nprint('pkill -f server')\nEOF\necho done",
    "cat > notes.json <<EOF\n{\"cmd\": \"killall node\", \"all\": \"kill -9 -1\"}\nEOF",
    "cat <<-EOF > x.txt\n\tpkill -f x\n\tEOF\nls",
    'git commit -m "Block pkill and killall only at command position"',
    "jq -n '{\"cmd\": \"pkill -f x\"}'",
    "# pkill -f x\nls",
    "ls  # killall node",
    "echo pkill; echo killall",
    "echo $'pkill -f x'",
    'echo "$(echo pkill -f x)"',
    "man pkill",
    "which killall taskkill",
    'echo "unterminated pkill -f x',
)
@pytest.mark.usefixtures("fake_ps")
def test_text_mentioning_kill_words_passes_666():
    for cmd in TEXT_ONLY:
        r = run_blocunsa(cmd)
        assert r.returncode == 0, cmd
        assert r.stdout == "" and r.stderr == "", cmd
AT_COMMAND_POSITION = (
    "x; pkill -f server", "x && killall node", "false || pkill -f x", "ls | killall node",
    "echo node | xargs killall", "echo $(pkill -f x)", "echo `killall node`", 'echo "$(pkill -f x)"',
    "cat <(pkill -f x)", "env FOO=1 pkill -f x", "env -u HOME killall node", "sudo pkill -f x",
    "sudo -u root killall node", "nohup pkill -f x &", "time pkill -f x", "xargs -n 1 pkill -f < names.txt",
    "FOO=1 BAR=2 pkill -f x", "/usr/bin/pkill -f x", "if true; then pkill -f x; fi",
    "while true; do killall node; done", "(pkill -f x)", "{ killall node; }", "! pkill -f x",
    "timeout 5 pkill -f x", "nice -n 5 killall node", "exec pkill -f x", "command pkill -f x",
    "bash -c 'pkill -f x'", 'sh -c "killall node"', "bash -lc 'echo a; pkill -f x'", "eval 'pkill -f x'",
    "bash <<'EOF'\npkill -f x\nEOF", "cat <<'EOF' | sh\nkillall node\nEOF", "bash <<< 'pkill -f x'",
    "env -S 'pkill -f x'", "find . -name '*.pid' -exec pkill -F {} \\;", "taskkill.exe /F /IM node.exe",
    "cmd /c taskkill /F /IM node.exe", 'powershell -Command "Stop-Process -Name node"',
    "echo ok \\\n&& pkill -f x", "cat <<'EOF'\npkill -f x\nEOF\nkillall node",
    "cat <<-EOF > x.txt\n\tdata\n\tEOF\npkill -f x", "echo 'a' \"b\" c; pkill -f x", 'pkill "unterminated',
    "kill -- -1", "kill -TERM -1", "kill -s TERM -1",
)
@pytest.mark.usefixtures("fake_ps")
def test_kill_words_at_command_position_block_666():
    for cmd in AT_COMMAND_POSITION:
        r = run_blocunsa(cmd)
        assert r.returncode == 2, cmd
        assert "PID" in r.stderr, cmd
@pytest.mark.usefixtures("fake_ps")
def test_powershell_command_position_666():
    for cmd in ("Write-Output a; Stop-Process -Name python", "Get-Process | Where-Object CPU -gt 100 | Stop-Process",
                "Get-Process node | kill", "spps -Name node", '1..3 | ForEach-Object { Stop-Process -Name "n$_" }',
                "if ($true) { Stop-Process -Name node -Force }", "Stop-Process -n node"):
        assert run_blocunsa(cmd, "PowerShell").returncode == 2, cmd
    for cmd in ("Get-Process node | ForEach-Object { Stop-Process -Id $_.Id }", "Stop-Process -Id 12 -Force",
                'Write-Output "Stop-Process -Name python"', "Write-Host 'Get-Process x | Stop-Process'",
                "Select-String -Pattern 'taskkill /IM' -Path notes.txt", "# Stop-Process -Name x\nGet-ChildItem"):
        r = run_blocunsa(cmd, "PowerShell")
        assert r.returncode == 0, cmd
        assert r.stdout == "" and r.stderr == "", cmd
@pytest.mark.usefixtures("fake_ps")
def test_powershell_backtick_escape_666():
    assert run_blocunsa('Write-Output "a `" Stop-Process -Name x"', "PowerShell").returncode == 0
    assert run_blocunsa('Write-Output "a `" ; Stop-Process -Name x', "PowerShell").returncode == 0
    assert run_blocunsa('Write-Output "a"; Stop-Process -Name x', "PowerShell").returncode == 2
def _long_inputs(lines):
    body = "\n".join(f"pkill -f server{i}  # kill {i}" for i in range(lines))
    code = "\n".join(f'print("pkill -f server{i}")' for i in range(lines))
    plain = "\n".join(f"echo x{i} 'a b' $(date) | wc -l" for i in range(lines)) + "\necho kill"   # no heredoc: the line split
    return (f"cat > notes.txt <<'EOF'\n{body}\nEOF\necho done", f"python3 -c '{code}'", plain)
@pytest.mark.usefixtures("fake_ps")
def test_long_inputs_stay_fast_666():
    """The cost must grow with the input, not with its square (CI: a 3000-line input took 10.6 CPU seconds).
    Compares 3000 lines with 1000 lines of the same input, so no bound depends on how fast the host is:
    linear is about 3.5x, quadratic 9x (the plain multi-line input: 7x without the line split in lex)."""
    for small, large in zip(_long_inputs(1000), _long_inputs(3000)):
        r1, base = _child_seconds(lambda: run_blocunsa(small))
        r2, seconds = _child_seconds(lambda: run_blocunsa(large))
        assert r1.returncode == 0 and r2.returncode == 0
        assert seconds < 6 * max(base, 0.05), (base, seconds)
def _filler(n):
    return "\n".join(f"echo filler line {i} with some padding words" for i in range(n))
@pytest.mark.usefixtures("fake_ps")
@pytest.mark.parametrize(
    "command, worker",
    [
        ("ps \\\n-o pid,comm", True),
        ("ps -p 4 \\\n  -o pid,comm", True),
        ("gps | spps \\\n-id 5", False),
    ],
)
def test_long_input_continued_command_is_judged_whole_666(monkeypatch, command, worker):
    """A text of 4096+ characters is lexed line by line; a line that ends in a backslash must not be judged
    on its own (`ps \\` alone is a bare ps, the next line makes it `ps -o pid,comm`). Same verdict as a short text."""
    if worker:
        monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W2")
        monkeypatch.setenv("SUPERLITE_FLEET_ROLE", "fixer")
    text = _filler(150) + "\n" + command + "\n" + _filler(5)
    assert len(text) > 4096
    assert run_blocunsa(command).returncode == 0
    assert run_blocunsa(text).returncode == 0
@pytest.mark.usefixtures("fake_ps")
def test_long_input_still_blocks_666(monkeypatch):
    text = _filler(300) + "\npkill x"
    assert len(text) > 4096
    assert run_blocunsa(text).returncode == 2
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W2")
    monkeypatch.setenv("SUPERLITE_FLEET_ROLE", "fixer")
    assert run_blocunsa(_filler(150) + "\nps aux\n" + _filler(5)).returncode == 2
@pytest.mark.usefixtures("fake_ps")
def test_docs_name_the_command_word_rule_666():
    text = (ROOT / "docs" / "hooks.md").read_text(encoding="utf-8")
    line = next(ln for ln in text.splitlines() if ln.startswith("- `block-unsafe-kill` reads"))
    for word in ("command position", "heredoc", "sh -c", "eval", "kill -- -1", "Get-Process", "#666"):
        assert word in line, word
@pytest.mark.usefixtures("fake_ps")
def test_unquoted_heredoc_runs_its_substitutions_666():
    blocks = ("cat <<EOF\n$(pkill -f x)\nEOF", "cat <<EOF\n`killall node`\nEOF", "cat <<-EOF\n\t$(pkill -f x)\n\tEOF")
    for cmd in blocks:
        assert run_blocunsa(cmd).returncode == 2, cmd
    passes = (
        "cat <<'EOF'\n$(pkill -f x)\nEOF",
        'cat <<"EOF"\n$(pkill -f x)\nEOF',
        "cat <<\\EOF\n$(pkill -f x)\nEOF",
        "cat <<EOF\npkill -f x and $HOME\nEOF",
        "cat <<EOF\n\\$(pkill -f x)\nEOF",
        "cat <<EOF\n$(echo hi) $((1+2))\nEOF",
    )
    for cmd in passes:
        r = run_blocunsa(cmd)
        assert r.returncode == 0 and r.stderr == "", cmd
# --- #792: the speed bound counts the hook's CPU time, which does not grow while it waits for a core
@pytest.mark.usefixtures("fake_ps")
@needs_rusage
def test_child_seconds_ignore_waiting_792():
    r, seconds = _child_seconds(lambda: subprocess.run([BASH, "-c", "sleep 1"]))
    assert r.returncode == 0
    assert seconds < 0.5, seconds
@pytest.mark.usefixtures("fake_ps")
@needs_rusage
def test_child_seconds_count_cpu_792():
    r, seconds = _child_seconds(lambda: subprocess.run([BASH, "-c", "i=0; while ((i < 100000)); do ((i++)); done"]))
    assert r.returncode == 0
    assert seconds > 0.02, seconds
# --- #830: the block names ways to end your own processes that an auto-mode classifier allows
@pytest.mark.usefixtures("fake_ps")
def test_block_names_same_call_kill_830():
    r = run_blocunsa("pkill -f server")
    assert r.returncode == 2
    for part in ("helper & pid=$!; ...; kill $pid", "Claude Code: TaskStop", "auto-mode classifier",
                 "kill <PID>", "sl fleet wait --pid <PID>", "Windows: taskkill /PID <PID>"):
        assert part in r.stderr, part
    assert "Kill only the PIDs you started" not in r.stderr
@pytest.mark.usefixtures("fake_ps")
def test_powershell_block_names_passthru_830():
    r = run_blocunsa("Stop-Process -Name node", "PowerShell")
    assert r.returncode == 2
    for part in ("$p = Start-Process <cmd> -PassThru; ...; Stop-Process -Id $p.Id", "Claude Code: TaskStop",
                 "auto-mode classifier", "Stop-Process -Id <PID>"):
        assert part in r.stderr, part
    assert "$!" not in r.stderr
@pytest.mark.usefixtures("fake_ps")
def test_advised_forms_pass_the_hook_830():
    assert run_blocunsa("sleep 30 & pid=$!; sleep 1; kill $pid").returncode == 0
    assert run_blocunsa("$p = Start-Process sleep -PassThru; Stop-Process -Id $p.Id", "PowerShell").returncode == 0
@pytest.mark.usefixtures("fake_ps")
def test_docs_name_the_way_out_830():
    text = (ROOT / "docs" / "hooks.md").read_text(encoding="utf-8")
    line = next(ln for ln in text.splitlines() if ln.startswith("- `block-unsafe-kill`: always on"))
    for word in ("#830", "TaskStop", "`$!`", "-PassThru", "auto-mode classifier"):
        assert word in line, word
def mon(cmd):
    return run_blocunsa(None, raw=json.dumps({"tool_name": "Monitor",
                                     "tool_input": {"command": cmd, "description": "watch", "timeout_ms": 300000}}))
@pytest.mark.usefixtures("fake_ps")
def test_monitor_kill_by_name_blocked_837():
    for cmd in ("pkill -f server", "killall node", "kill -9 -1",
                "tail -f app.log | grep --line-buffered x; pkill node"):
        assert mon(cmd).returncode == 2, cmd
@pytest.mark.usefixtures("fake_ps")
def test_monitor_reads_and_pid_kills_pass_837():
    for cmd in ("tail -f app.log | grep --line-buffered ERROR", "kill 1234", "sleep 30 & p=$!; kill $p", "echo pkill"):
        r = mon(cmd)
        assert r.returncode == 0 and r.stdout == "" and r.stderr == "", cmd
@pytest.mark.usefixtures("fake_ps")
def test_blocunsa_monitor_ws_only_passes_837():
    raw = json.dumps({"tool_name": "Monitor", "tool_input": {"ws": {"url": "wss://events.example.com/stream"},
                                                             "description": "events", "timeout_ms": 300000}})
    r = run_blocunsa(None, raw=raw)
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""
# --- #841: the bash block names how to find a PID started earlier (upstream d2823ffe, message only)
@pytest.mark.usefixtures("fake_ps")
def test_block_names_pgrep_way_out_841():
    r = run_blocunsa("pkill -f server")
    assert r.returncode == 2
    assert "To find the PID of one you started earlier: pgrep -f <pattern>, check the list holds only yours, then kill <PID>." in r.stderr
@pytest.mark.usefixtures("fake_ps")
def test_powershell_block_has_no_pgrep_841():
    r = run_blocunsa("Stop-Process -Name node", "PowerShell")
    assert r.returncode == 2
    assert "pgrep" not in r.stderr
@pytest.mark.usefixtures("fake_ps")
def test_pgrep_passes_the_hook_841():
    r = run_blocunsa("pgrep -f server")
    assert r.returncode == 0 and r.stderr == ""
@pytest.mark.usefixtures("fake_ps")
def test_docs_name_pgrep_841():
    text = (ROOT / "docs" / "hooks.md").read_text(encoding="utf-8")
    line = next(ln for ln in text.splitlines() if ln.startswith("- `block-unsafe-kill`: always on"))
    assert "`pgrep -f <pattern>`" in line and "(#841)" in line
# --- #1439: the way to wait for a process is sl fleet wait --pid, not caffeinate -w
@pytest.mark.usefixtures("fake_ps")
def test_block_names_fleet_wait_1439():
    for tool in ("Bash", "Monitor"):
        r = run_blocunsa("pkill -f server", tool)
        assert r.returncode == 2, tool
        assert "(to wait for its end: sl fleet wait --pid <PID>)" in r.stderr, tool
        assert "caffeinate" not in r.stderr, tool
@pytest.mark.usefixtures("fake_ps")
def test_powershell_block_names_no_posix_wait_1439():
    r = run_blocunsa("Stop-Process -Name node", "PowerShell")
    assert r.returncode == 2
    assert "fleet wait" not in r.stderr and "caffeinate" not in r.stderr
@pytest.mark.usefixtures("fake_ps")
def test_fleet_wait_passes_the_hook_1439():
    assert run_blocunsa("sl fleet wait --pid 4242 --timeout 540000").returncode == 0
@pytest.mark.usefixtures("fake_ps")
def test_docs_name_fleet_wait_1439():
    text = (ROOT / "docs" / "hooks.md").read_text(encoding="utf-8")
    line = next(ln for ln in text.splitlines() if ln.startswith("- `block-unsafe-kill`: always on"))
    assert "`sl fleet wait --pid <PID>` to wait for one that ends on its own (#1439)" in line


# --- block_unsafe_kill_git_889
HOOK_blocunsa889 = ROOT / "hooks" / "block-unsafe-kill"
MSG = "fleet workers never run git checkout, git restore or git stash"
WORKER = {"SUPERLITE_FLEET_WORKER": "W2", "SUPERLITE_FLEET_ROLE": "fixer"}
@pytest.fixture
def fake_ps_blocunsa889(tmp_path, monkeypatch):
    """A harmless `ps` first on PATH, so no test reaches the real process table."""
    bindir = tmp_path / "fakebin"
    bindir.mkdir()
    ps = bindir / "ps"
    ps.write_text("#!/bin/sh\necho /usr/bin/true\n", encoding="utf-8")
    ps.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ.get("PATH", ""))
def run_blocunsa889(command, tool="Bash", env=WORKER, home=None):
    e = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_FLEET_")}
    e.update(env)
    if home is not None:
        e["SUPERLITE_HOME"] = str(home)
    raw = json.dumps({"tool_name": tool, "tool_input": {"command": command}})
    return subprocess.run([BASH, str(HOOK_blocunsa889)], input=raw, capture_output=True, text=True, env=e)
BLOCKED = [
    "git checkout -- a.py",
    "git -C /tmp/x checkout -- a.py",
    "git -C /tmp/x restore a.py",
    "git -C /tmp/x stash",
    "git -C a -C b stash pop",
    "git -c core.x=1 restore --staged a.py",
    "git --git-dir=/tmp/x/.git --work-tree=/tmp/x checkout main",
    "git --git-dir /tmp/x/.git checkout main",
    "git --no-pager -P stash list",
    "/usr/bin/git -C d restore .",
    "cd /tmp && git -C d checkout x",
    "echo $(git -C d stash)",
    "bash -c 'git -C d restore a'",
    "env GIT_DIR=x git checkout y",
    "sudo git -C d restore a",
]
@pytest.mark.usefixtures("fake_ps_blocunsa889")
@pytest.mark.parametrize("command", BLOCKED)
def test_worker_git_forms_blocked(command):
    r = run_blocunsa889(command)
    assert r.returncode == 2, command
    assert MSG in r.stderr
@pytest.mark.usefixtures("fake_ps_blocunsa889")
def test_worker_git_forms_blocked_monitor():
    r = run_blocunsa889("git -C d checkout x", tool="Monitor")
    assert r.returncode == 2
    assert MSG in r.stderr
@pytest.mark.usefixtures("fake_ps_blocunsa889")
@pytest.mark.parametrize(
    "command",
    [
        "git -C /tmp/x status",
        "git -C /tmp/x diff -- a.py",
        "git -C d log --oneline",
        'git add a.py && git commit -m "fix checkout"',
        "git -C d show HEAD:a.py",
        "git branch --list",
        "git -c x=1 rev-parse HEAD",
    ],
)
def test_worker_git_allowed_forms(command):
    r = run_blocunsa889(command)
    assert (r.returncode, r.stderr) == (0, ""), command
@pytest.mark.usefixtures("fake_ps_blocunsa889")
@pytest.mark.parametrize(
    "command",
    [
        'echo "git checkout x"',
        'grep -n "git restore" a.md',
        "printf '%s\\n' 'git -C d stash'",
        "cat <<'EOF'\ngit stash\nEOF",
        "ls # git checkout x",
    ],
)
def test_git_words_in_data_never_block(command):
    assert run_blocunsa889(command).returncode == 0, command
@pytest.mark.usefixtures("fake_ps_blocunsa889")
@pytest.mark.parametrize("command", ["git -C d checkout x", "git stash"])
@pytest.mark.parametrize(
    "env", [{"SUPERLITE_FLEET_ROLE": "lead", "SUPERLITE_FLEET_WORKER": "L1"}, {}], ids=["lead", "no-fleet"]
)
def test_lead_and_coordinator_not_blocked(command, env):
    assert run_blocunsa889(command, env=env).returncode == 0
@pytest.mark.usefixtures("fake_ps_blocunsa889")
def test_kill_rules_unchanged_for_worker():
    r = run_blocunsa889("pkill -f x")
    assert r.returncode == 2 and "kills processes by name or pattern" in r.stderr
    assert run_blocunsa889("kill 123").returncode == 0
@pytest.mark.usefixtures("fake_ps_blocunsa889")
def test_worker_git_block_telemetry(tmp_path):
    r = run_blocunsa889("git -C d checkout x", home=tmp_path)
    assert r.returncode == 2
    lines = [json.loads(x) for x in (tmp_path / "events.jsonl").read_text().splitlines()]
    assert len(lines) == 1
    assert (lines[0]["kind"], lines[0]["decision"], lines[0]["rule"]) == ("gate", "block", "worker-git")
@pytest.mark.usefixtures("fake_ps_blocunsa889")
def test_powershell_worker_git_blocked():
    r = run_blocunsa889("git -C d checkout x", tool="PowerShell")
    assert r.returncode == 2
    assert MSG in r.stderr


# --- block_unsafe_kill_git_query_1640
HOOK_blocunsa1640 = ROOT / "hooks" / "block-unsafe-kill"
DOCS = ROOT / "docs" / "hooks.md"
@pytest.fixture
def fake_ps_blocunsa1640(tmp_path, monkeypatch):
    """A harmless `ps` first on PATH, so no test reaches the real process table."""
    bindir = tmp_path / "fakebin"
    bindir.mkdir()
    ps = bindir / "ps"
    ps.write_text("#!/bin/sh\necho /usr/bin/true\n", encoding="utf-8")
    ps.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ.get("PATH", ""))
def run_blocunsa1640(command, tool="Bash", env=None):
    e = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_FLEET_")}
    e.update(env or {})
    raw = json.dumps({"tool_name": tool, "tool_input": {"command": command}})
    return subprocess.run([BASH, str(HOOK_blocunsa1640)], input=raw, capture_output=True, text=True, env=e)
MSG_blocunsa1640 = "fleet workers never run git checkout"
QUERY = [
    "git --exec-path stash",
    "git --exec-path",
    "git --version stash",
    "git --help stash",
    "git -h stash",
    "git -v checkout main",
    "git --html-path restore a",
    "git --man-path stash",
    "git --info-path checkout x",
    "git -C libexec/git-core --exec-path stash",
    "git --no-pager --version stash",
]
@pytest.mark.usefixtures("fake_ps_blocunsa1640")
@pytest.mark.parametrize("command", QUERY)
def test_query_options_pass(command):
    r = run_blocunsa1640(command, env=WORKER)
    assert r.returncode == 0, (command, r.stderr)
    assert r.stderr == ""
STILL = [
    "git --exec-path=libexec/git-core stash",
    "git --exec-path=libexec/git-core -C d checkout main",
    "git --git-dir --exec-path stash",
    "git -C --version stash",
    "git stash --exec-path",
    "git --shallow-file --version checkout main",
    "git --shallow-file f checkout main",
    "git --attr-source --help stash",
    "git --attr-source HEAD restore a",
]
@pytest.mark.usefixtures("fake_ps_blocunsa1640")
@pytest.mark.parametrize("command", STILL)
def test_subcommand_still_blocks(command):
    r = run_blocunsa1640(command, env=WORKER)
    assert r.returncode == 2, command
    assert MSG_blocunsa1640 in r.stderr
@pytest.mark.usefixtures("fake_ps_blocunsa1640")
def test_docs_name_git_query_options():
    line = next(l for l in DOCS.read_text(encoding="utf-8").splitlines() if "(#889)" in l)
    assert "`--exec-path`" in line
    assert "(#1640)" in line


# --- block_unsafe_kill_pkill_parent_1639
HOOK_blocunsa1639 = ROOT / "hooks" / "block-unsafe-kill"
@pytest.fixture
def fake_ps_blocunsa1639(tmp_path, monkeypatch):
    """A harmless `ps` first on PATH, so no test reaches the real process table."""
    bindir = tmp_path / "fakebin"
    bindir.mkdir()
    ps = bindir / "ps"
    ps.write_text("#!/bin/sh\necho /usr/bin/true\n", encoding="utf-8")
    ps.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ.get("PATH", ""))
def run_blocunsa1639(command, tool="Bash", env=None):
    e = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_FLEET_")}
    e.update(env or {})
    raw = json.dumps({"tool_name": tool, "tool_input": {"command": command}})
    return subprocess.run([BASH, str(HOOK_blocunsa1639)], input=raw, capture_output=True, text=True, env=e)
PASS = [
    "pkill -P $$ python3 2>/dev/null; true",
    "pkill -P $$",
    "pkill -P $$ -f 'node server.js'",
    "pkill -f -P $$ server",
    "pkill -9 -P $$ python3",
    "pkill -TERM -P $$ -x sleep",
    "pkill -sigkill -P $$ x",
    'pkill -P "$$" sleep',
    "pkill -P$$ sleep",
    "pkill --parent $$ sleep",
    "pkill --parent=$$ sleep",
    "pkill -P $$ -P $$ sleep",
    "pkill -P $$ -- -dash-name",
    "sleep 30 & pkill -P $$ sleep",
    "sudo pkill -P $$ x",
    "bash -c 'pkill -P $$ x'",
    "/usr/bin/pkill -P $$ x",
    "pkill -l -P $$ x",
    "nohup pkill -P $$ x",
    "timeout 5 pkill -P $$ x",
    "env pkill -P $$ x",
    "pkill --signal TERM -P $$ x",
    "pkill --signal=TERM -P $$ x",
]
@pytest.mark.usefixtures("fake_ps_blocunsa1639")
@pytest.mark.parametrize("command", PASS)
def test_own_children_pass(command):
    r = run_blocunsa1639(command)
    assert r.returncode == 0, (command, r.stderr)
    assert r.stderr == ""
@pytest.mark.usefixtures("fake_ps_blocunsa1639")
def test_own_children_pass_monitor():
    r = run_blocunsa1639("pkill -P $$ x", tool="Monitor")
    assert r.returncode == 0, r.stderr
OTHER = [
    "pkill -P 1 python3",
    "pkill -P 1",
    "pkill -P 4242 sleep",
    'pkill -P "$X" sleep',
    "pkill -P $PPID sleep",
    "pkill -P ${$} sleep",
    "pkill -P $$1 sleep",
    "pkill -P $$,1 sleep",
    "pkill -P 1,$$ sleep",
    "pkill -P $$ -P 1 sleep",
    "pkill -P",
    "pkill python3",
    "pkill -f python3",
    "pkill -p $$ sleep",
]
@pytest.mark.usefixtures("fake_ps_blocunsa1639")
@pytest.mark.parametrize("command", OTHER)
def test_other_parents_block(command):
    r = run_blocunsa1639(command)
    assert r.returncode == 2, command
    assert "kills processes by name or pattern" in r.stderr
MISREAD = [
    "pkill -v -P $$ sleep",
    "pkill -fv -P $$ sleep",
    "pkill --inverse -P $$ sleep",
    "pkill -F -P $$ sleep",
    "pkill -u -P $$ sleep",
    "pkill -f -int -P $$ sleep",
    "pkill sleep -P $$",
    "pkill -P $$ sleep -v",
    "pkill -fP $$ sleep",
    "pkill -iot -P $$ sleep",
    "echo x | xargs pkill -P $$",
    "xargs -I{} pkill -P $$ {} < names.txt",
    "watch pkill -P $$ x",
    "pkill -P $$ $NAME",
    'pkill -P $$ "$NAME"',
    'pkill -P $$ -f "$(cat pat)"',
    "pkill -P $$ $OPTS x",
    "pkill $SIG -P $$ x",
    "pkill -P $$ --signal",
    "pkill --signal -P $$ x",
]
@pytest.mark.usefixtures("fake_ps_blocunsa1639")
@pytest.mark.parametrize("command", MISREAD)
def test_misread_forms_block(command):
    assert run_blocunsa1639(command).returncode == 2, command
@pytest.mark.usefixtures("fake_ps_blocunsa1639")
@pytest.mark.parametrize(
    "tool,command",
    [
        ("Bash", "killall node"),
        ("Bash", "taskkill /IM node.exe"),
        ("PowerShell", "Stop-Process -Name node"),
        ("PowerShell", "pkill -P $$ x"),
    ],
)
def test_unchanged_blocks(tool, command):
    assert run_blocunsa1639(command, tool=tool).returncode == 2
@pytest.mark.usefixtures("fake_ps_blocunsa1639")
def test_nocasematch_restored():
    r = run_blocunsa1639("pkill -P $$ x; GIT stash", env=WORKER)
    assert r.returncode == 2
    assert "fleet workers never run git" in r.stderr
@pytest.mark.usefixtures("fake_ps_blocunsa1639")
def test_block_message_names_pkill_parent():
    r = run_blocunsa1639("pkill -f server")
    assert r.returncode == 2
    assert "To end the children of this call's shell: pkill -P $$ <pattern>." in r.stderr
    r = run_blocunsa1639("Stop-Process -Name node", tool="PowerShell")
    assert r.returncode == 2
    assert "pkill -P" not in r.stderr
@pytest.mark.usefixtures("fake_ps_blocunsa1639")
def test_docs_name_pkill_parent():
    line = next(l for l in DOCS.read_text(encoding="utf-8").splitlines() if l.startswith("- `block-unsafe-kill`: always on"))
    assert "`pkill -P $$`" in line
    assert "(#1639)" in line


# --- block_unsafe_kill_ps_1376
HOOK_blocunsa1376 = ROOT / "hooks" / "block-unsafe-kill"
def run_blocunsa1376(command, tool="Bash", env=WORKER, home=None):
    e = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_FLEET_")}
    e.update(env)
    if home is not None:
        e["SUPERLITE_HOME"] = str(home)
    raw = json.dumps({"tool_name": tool, "tool_input": {"command": command}})
    return subprocess.run([BASH, str(HOOK_blocunsa1376)], input=raw, capture_output=True, text=True, env=e)
BLOCKED_blocunsa1376 = [
    "ps", "ps aux", "ps auxww", "ps ax", "ps -aux", "ps -ef", "ps -e", "ps -A", "ps -p 123", "ps -fp 123", "ps -u root", "ps --user root",
    "ps -o args", "ps -o pid,args", "ps -opid,args", "ps -eo pid,command", "ps -axo pid,cmd", "ps axo pid,args", "ps ax o pid,args",
    "ps -o pid -o args= -p 1", "ps -o args=CMD", "ps -o args:50", "ps -o 'pid args'", "ps --format pid,args", "ps --format=args",
    "ps -o '%p %a'", "ps -O comm", "ps -f -o pid,comm", "ps -lo pid,comm", "ps -Fo pid,comm", "ps aux -o pid,comm",
    "ps axeo pid,comm", "ps e -o pid,comm", "ps -Eo pid,comm", "ps eo pid,comm",
    "ps -C node", "ps -e --sort -pcpu", "ps aux | grep node", "ps aux | awk '{print $2}'",
    "/bin/ps aux", "sudo ps aux", "env X=1 ps -ef", "watch -n 1 ps aux", "echo 12 | xargs ps -fp", "bash -c 'ps aux'", "echo $(ps -ef)",
    "cd /tmp && ps aux", "true\nps aux", "true;\tps aux", "cat <<EOF | sh\nps aux\nEOF", "PS aux",
    "pgrep -a node", "pgrep -af node", "pgrep -fl node", "pgrep -lf node", "pgrep -l -f node", "pgrep node -a", "pgrep --list-full node", "pgrep -u root -fl x",
]
PASSES = [
    "ps -o pid,comm", "ps -o pid,comm -p 123", "ps -eo pid,comm", "ps -axo pid,comm", "ps axo pid,comm", "ps ax o pid,comm",
    "ps -o comm= -p $PID", "ps -o stat= -p \"$PID\"", "ps -p $! -o pid,etime,comm", "ps -o pid -o ppid,comm", "ps -o pid,comm $$",
    "ps -u root -o pid,comm", "ps -C node -o pid,comm", "ps --format pid,comm", "ps --format=pid,comm:30 --sort=-etime", "ps -eo pid,comm --sort -pcpu",
    "ps --no-headers -o pid,comm -p 3", "ps -o pid,%cpu,%mem,comm | sort", "ps --help", "ps -V", "ps --version",
    "pgrep node", "pgrep -f 'run_tests --full'", "pgrep -l node", "pgrep -F /tmp/x.pid -l", "pgrep -P 12 -f x", "pgrep -d, -f a", "pgrep -u al -f x",
    "echo ps aux", "grep 'ps -ef' notes.md", "man ps", "which ps", "cat ps.txt", "git log --grep 'ps aux'", "ls apps ops", "ssh host ps aux",
    "cat <<'EOF' > n.md\nps aux\nEOF", "steps=1; echo $steps", "# ps aux",
]
@pytest.mark.parametrize("command", BLOCKED_blocunsa1376)
def test_worker_args_forms_blocked(command):
    r = run_blocunsa1376(command)
    assert r.returncode == 2, command
    assert "ps -o pid,comm" in r.stderr and "ps -eo pid,comm" in r.stderr and "pgrep -f" in r.stderr, r.stderr
@pytest.mark.parametrize("command", PASSES)
def test_worker_safe_forms_pass(command):
    r = run_blocunsa1376(command)
    assert (r.returncode, r.stdout, r.stderr) == (0, "", ""), command
@pytest.mark.parametrize("env", [{}, {"SUPERLITE_FLEET_WORKER": "W15", "SUPERLITE_FLEET_ROLE": "lead"}])
def test_only_fleet_workers(env):
    for command in ("ps aux", "pgrep -fl node"):
        assert run_blocunsa1376(command, env=env).returncode == 0, command
def test_monitor_is_judged_like_bash():
    assert run_blocunsa1376("ps aux", tool="Monitor").returncode == 2
def test_powershell_ps_is_get_process():
    assert run_blocunsa1376("ps -Name node", tool="PowerShell").returncode == 0
def test_git_and_kill_rules_keep_their_case_rules():
    # the ps rule switches case-insensitive matching off only for its own options
    assert run_blocunsa1376("ps -o pid,comm; GIT stash").returncode == 2
    assert run_blocunsa1376("pgrep -f x; git status").returncode == 0
def test_telemetry_rule(tmp_path):
    r = run_blocunsa1376("ps aux", home=tmp_path)
    assert r.returncode == 2
    text = "".join(p.read_text(encoding="utf-8") for p in tmp_path.rglob("*.jsonl"))
    assert '"worker-ps"' in text
def test_hooks_doc_names_the_rules():
    text = (ROOT / "docs" / "hooks.md").read_text(encoding="utf-8")
    ps = next(ln for ln in text.splitlines() if "`worker-ps`" in ln)
    assert "#1376" in ps and "`ps -o pid,comm`" in ps and "`pgrep -f`" in ps
    assert any("`command`" in ln and "#1378" in ln for ln in text.splitlines())
    assert any("leading plain words" in ln and "#1378" in ln for ln in text.splitlines())


# --- guard_concat_362
SIGHTING = (
    "mkdir -p {S} && cd {T} && python3 - <<'EOF'\n"
    "import json\n"
    "out='{S}/'\n"
    "for l in open('t.jsonl'):\n"
    "    r=json.loads(l); m=r.get('message',{{}}); c=m.get('content') if isinstance(m,dict) else None\n"
    "    if r.get('type')=='assistant' and isinstance(c,list):\n"
    "        for b in c:\n"
    "            if b.get('type')=='tool_use' and b['name']=='Agent':\n"
    "                d=b['input'].get('description','')\n"
    "                if 'Review' in d:\n"
    "                    open(out+'prev-brief-'+d.replace(' ','_')+'.md','w').write(b['input']['prompt'])\n"
    "            if b.get('type')=='tool_use' and b['name']=='SendMessage':\n"
    "                open(out+'prev-task-msg-P4B1.md','w').write(b['input']['message']); print('P4 msg')\n"
    "EOF\n"
    "cat \"{S}/prev-task-msg-P4B1.md\""
)
def py(code):
    return guard_tools.targets(["python3", "-c", code])
@pytest.fixture
def proj_conc362(tmp_path):
    p = tmp_path / "P"
    (p / ".superlite").mkdir(parents=True)
    (p / ".superlite" / "pool.json").write_text("{}")
    (p / "src").mkdir()
    return p
def hook(proj_conc362, cmd):
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj_conc362)}
    return subprocess.run([BASH, *HOOK], input=raw, capture_output=True, text=True, env=env, cwd=proj_conc362)
@pytest.mark.parametrize("code,expected", [
    ("out='/tmp/s/'\nopen(out+'a.md','w')", ["/tmp/s/a.md"]),
    ("out = '/tmp/s'\nopen(out + '/a.md', 'w')", ["/tmp/s/a.md"]),
    ("open('/tmp/s/' + 'x' + '.md', 'w')", ["/tmp/s/x.md"]),
    ("out='/tmp/s/'\nopen(out+'b-'+d.replace(' ','_')+'.md','w')", ["/tmp/s/?"]),
    ("out='docs/plans/'\nopen(out + 'a.md', 'w')", ["docs/plans/a.md"]),
    ("p = 'src/' + 'a.py'\nopen(p, 'w')", ["src/a.py"]),
    ("import os\nopen(os.path.join('/tmp/s', 'a' + '.md'), 'w')", ["/tmp/s/a.md"]),
])
def test_string_plus_composes(code, expected):
    assert py(code) == expected
def test_plus_binds_looser_than_slash():
    assert py("from pathlib import Path\nopen(str(Path('/tmp/s') / 'a') + '.md', 'w')") == ["/tmp/s/a.md"]
    assert py("from pathlib import Path\nopen('/tmp/x' + str(Path('a') / 'b'), 'w')") == ["/tmp/xa/b"]
@pytest.mark.parametrize("code", [
    "open(name + '.md', 'w')",
    "open('src/' + name, 'w')",
    "p='a'+x\nopen(p,'w')",
    "p='a'\np+='x'\nopen(p,'w')",
    "p = 'docs/plans/' + sys.argv[1]\nopen(p, 'w')",
])
def test_unknown_piece_stays_unknown(code):
    assert py(code) == ["?"]
def test_sighting_scratch_concat_passes(proj_conc362, tmp_path):
    s, t = tmp_path / "scratch", tmp_path / "transcripts"
    t.mkdir()
    r = hook(proj_conc362, SIGHTING.format(S=s, T=t))
    assert r.returncode == 0, r.stderr
def test_concat_into_project_code_blocks(proj_conc362):
    r = hook(proj_conc362, f"python3 - <<'EOF'\nout='{proj_conc362}/src/'\nopen(out+'a.py','w').write('x')\nEOF")
    assert r.returncode == 2 and r.stderr.strip().splitlines()[-1] == "Blocked target: src/a.py"
def test_relative_concat_into_plans_passes_and_into_src_blocks(proj_conc362):
    ok = "python3 - <<'EOF'\nout='docs/plans/'\nopen(out+'a.md','w').write('x')\nEOF"
    bad = "python3 - <<'EOF'\nout='src/'\nopen(out+'a.py','w').write('x')\nEOF"
    assert hook(proj_conc362, ok).returncode == 0
    r = hook(proj_conc362, bad)
    assert r.returncode == 2 and r.stderr.strip().splitlines()[-1] == "Blocked target: src/a.py"
def test_unknown_concat_still_blocks(proj_conc362):
    r = hook(proj_conc362, "python3 - <<'EOF'\nimport sys\nopen(sys.stdin.readline() + '.md','w')\nEOF")
    want = "Unresolved word: ? (from python3: script line 2: open(sys.stdin.readline() + '.md','w'))"
    assert r.returncode == 2 and want in r.stderr
def test_heredoc_written_outside_not_run_passes(proj_conc362, tmp_path):
    s = tmp_path / "scratch"
    s.mkdir()
    body = "import os\nopen(P + '/src/x.py', 'w').write('x')\nprint(open('.superlite/orchestrator.json').read())\n"
    r = hook(proj_conc362, f"cd {proj_conc362}; S={s}; cat > $S/pre.py <<'PYEOF'\n{body}PYEOF")
    assert r.returncode == 0, r.stderr
def test_heredoc_script_that_runs_is_still_judged(proj_conc362, tmp_path):
    s = tmp_path / "scratch"
    s.mkdir()
    r = hook(proj_conc362, f"S={s}; cat > $S/pre.py <<'PYEOF'\nopen('src/x.py', 'w').write('x')\nPYEOF\npython3 $S/pre.py")
    assert r.returncode == 2 and r.stderr.strip().splitlines()[-1] == "Blocked target: src/x.py"
def _lits(n):
    return ", ".join(f"'f{i}'" for i in range(n))
@pytest.mark.parametrize("use", [
    "open('/tmp/s/' + p, 'w')",
    "open(Path('/tmp/s') / p, 'w')",
    "open(os.path.join('/tmp/s', p), 'w')",
    "open(f'/tmp/s/{p}', 'w')",
])
def test_over_64_combinations_are_unknown_not_cut(use):
    got = py(f"for p in ({_lits(65)}):\n    {use}")
    assert got == ["/tmp/s/?"]
@pytest.mark.parametrize("use", [
    "open('/tmp/s/' + p, 'w')",
    "open(Path('/tmp/s') / p, 'w')",
])
def test_exactly_64_combinations_still_compose(use):
    got = py(f"for p in ({_lits(64)}):\n    {use}")
    assert len(got) == 64 and "?" not in got


# --- guard_fleet_agents
# tests/scripts/test_guard_fleet_agents.py
@pytest.mark.parametrize("agent,hint", [
    ("superlite:implementer", "sl fleet spawn --role implementer "),
    ("superlite:implementer-haiku", "sl fleet spawn --role implementer --tier haiku"),
    ("superlite:implementer-opus", "sl fleet spawn --role implementer --tier opus"),
    ("superlite:fixer-sonnet", "sl fleet spawn --role fixer --tier sonnet "),
    ("superlite:fixer-sonnet-high", "sl fleet spawn --role fixer --tier sonnet-high"),
    ("superlite:fixer-opus", "sl fleet spawn --role fixer --tier opus"),
    ("superlite:package-reviewer", "sl fleet spawn --role package-reviewer"),
    ("superlite:final-reviewer", "sl fleet spawn --role final-reviewer"),
    ("superlite:researcher", "sl fleet spawn --role research"),
    ("superlite:checker", "sl fleet spawn --role checker"),
    ("Superlite:Checker", "sl fleet spawn --role checker")])
def test_fleet_on_blocks_each_superlite_role(sd, agent, hint):
    fleet(sd)
    r = guard(sd, agent)
    assert r.returncode == 2 and hint in r.stderr and "fleet send Wn --brief" in r.stderr and "sl fleet off" in r.stderr
    inc = json.loads((sd / "incidents.jsonl").read_text().splitlines()[-1])
    assert (inc["kind"], inc["agent"], inc["tool"]) == ("rule-block", "coordinator", "Agent") and agent in inc["target"]
@pytest.mark.parametrize("agent", ["superlite:writer", "Superlite:Writer", "writer", "WRITER"])
def test_fleet_on_blocks_writer_with_its_brief_path(sd, agent):  # #710
    fleet(sd)
    r = guard(sd, agent)
    assert r.returncode == 2, r.stderr
    assert "sl fleet spawn --role writer --brief <abs brief file> --plan PLAN" in r.stderr
    assert "Output: line names the one file" in r.stderr and "fleet send" not in r.stderr
    assert "do not retry it" in r.stderr and "sl fleet off" in r.stderr
    inc = json.loads((sd / "incidents.jsonl").read_text().splitlines()[-1])
    assert (inc["kind"], inc["agent"], inc["tool"], inc["rule"]) == ("rule-block", "coordinator", "Agent", "fleet")
    assert agent in inc["target"]
def test_fleet_off_or_absent_changes_nothing(sd):
    assert guard(sd, "superlite:fixer-opus").returncode == 0
    fleet(sd, on=False)
    assert guard(sd, "superlite:final-reviewer").returncode == 0
def test_other_agents_workers_and_subagents_pass(sd):
    fleet(sd)
    assert guard(sd, "Explore").returncode == 0 and guard(sd, "general-purpose").returncode == 0
    assert guard(sd, "superlite:implementer", env={"SUPERLITE_FLEET_WORKER": "W1"}).returncode == 0
    assert guard(sd, "superlite:implementer", agent_id="a123").returncode == 0


# --- guard_fleet_moved_580
def put_fleemove580(d, **kw):
    d.mkdir(parents=True, exist_ok=True)
    (d / "fleet.json").write_text(json.dumps(kw))
def test_block_names_fleet_folder(sd):
    put_fleemove580(sd, on=True)
    r = guard(sd, "superlite:implementer")
    assert r.returncode == 2
    assert f" Fleet state read: {sd}/fleet.json." in r.stderr
def test_moved_fleet_blocks_and_names_both(sd):
    other = sd.parent.parent / "other"
    put_fleemove580(sd, on=False, moved_to=str(other))
    put_fleemove580(other, on=True)
    r = guard(sd, "superlite:implementer")
    assert r.returncode == 2
    assert f" Fleet state read: {sd}/fleet.json, moved to {other}/fleet.json." in r.stderr
    assert f"PLAN is the plan file, or {other} for a build without a plan." in r.stderr
    assert (other / "incidents.jsonl").exists()
def test_moved_research_hint_uses_target(sd):
    other = sd.parent.parent / "other"
    put_fleemove580(sd, on=False, moved_to=str(other))
    put_fleemove580(other, on=True)
    r = guard(sd, "superlite:researcher")
    assert r.returncode == 2
    assert f"write the prompt to {other}/briefs/<name>.md;" in r.stderr
def test_moved_to_off_target_passes(sd):
    other = sd.parent.parent / "other"
    put_fleemove580(sd, on=False, moved_to=str(other))
    put_fleemove580(other, on=False)
    assert guard(sd, "superlite:implementer").returncode == 0
def chain(sd, n):
    base = sd.parent.parent
    dirs = [sd] + [base / f"d{i}" for i in range(1, n + 1)]
    for i, d in enumerate(dirs):
        if i < n:
            put_fleemove580(d, on=False, moved_to=str(dirs[i + 1]))
        else:
            put_fleemove580(d, on=True)
def test_chain_limit(sd):
    chain(sd, 5)
    assert guard(sd, "superlite:implementer").returncode == 2
    for f in sd.parent.parent.glob("d*/fleet.json"):
        f.unlink()
    chain(sd, 6)
    assert guard(sd, "superlite:implementer").returncode == 0
def test_relative_moved_to_ignored(sd):
    put_fleemove580(sd, on=False, moved_to="rel/x")
    assert guard(sd, "superlite:implementer").returncode == 0
def test_backslash_moved_to_read_as_slash(sd):
    other = sd.parent.parent / "other"
    put_fleemove580(sd, on=False)
    (sd / "fleet.json").write_text('{"on": false, "moved_to": "' + str(other).replace("/", "\\\\") + '"}')
    put_fleemove580(other, on=True)
    assert guard(sd, "superlite:implementer").returncode == 2
def test_checker_blocked_with_fleet_on(sd):
    put_fleemove580(sd, on=True)
    for name in ("superlite:checker", "Superlite:Checker"):
        r = guard(sd, name)
        assert r.returncode == 2
        assert "sl fleet spawn --role checker" in r.stderr


# --- guard_fleet_research_hint
AGENTS_fleerese = ["superlite:implementer", "superlite:implementer-haiku", "superlite:fixer-sonnet",
          "superlite:fixer-sonnet-high", "superlite:fixer-opus", "superlite:package-reviewer",
          "superlite:final-reviewer", "superlite:researcher"]
NO_RETRY = "It is blocked on every call while fleet is on: do not retry it."
HINT = re.compile(r"sl fleet spawn --role (\S+)(?: --tier (\S+))? --plan PLAN")
@pytest.mark.parametrize("agent", AGENTS_fleerese)
def test_block_says_do_not_retry(sd, agent):
    fleet(sd)
    r = guard(sd, agent)
    assert r.returncode == 2 and NO_RETRY in r.stderr
def test_researcher_block_names_full_research_path(sd):
    fleet(sd)
    r = guard(sd, "superlite:researcher")
    assert r.returncode == 2
    for part in ("superlite:researcher runs as a fleet worker",
                 "Research path (fleet.md), one worker per prompt",
                 f"write the prompt to {sd}/briefs/<name>.md;",
                 "sl fleet spawn --role research --plan PLAN prints Wn;",
                 f"sl fleet send Wn --brief {sd}/briefs/<name>.md --plan PLAN;",
                 "sl fleet wait Wn --plan PLAN (up to 9 min: Bash timeout 600000);",
                 f"the answer is in {sd}/fleet/reports/<name>.md.",
                 f"PLAN is the plan file, or {sd} before a plan exists.",
                 "sl fleet off goes back to in-process agents."):
        assert part in r.stderr, part
    assert "<abs brief>" not in r.stderr
def test_researcher_any_case_gets_research_path(sd):
    fleet(sd)
    r = guard(sd, "Superlite:Researcher")
    assert r.returncode == 2
    assert "Superlite:Researcher runs as a fleet worker" in r.stderr
    assert "sl fleet spawn --role research --plan PLAN prints Wn;" in r.stderr
@pytest.mark.parametrize("agent,hint", [("superlite:fixer-opus", "sl fleet spawn --role fixer --tier opus --plan PLAN"),
                                        ("superlite:final-reviewer", "sl fleet spawn --role final-reviewer --plan PLAN")])
def test_other_roles_keep_generic_hint(sd, agent, hint):
    fleet(sd)
    r = guard(sd, agent)
    assert r.returncode == 2 and hint in r.stderr
    assert "then sl fleet send Wn --brief <abs brief> --plan PLAN (fleet.md)." in r.stderr
    assert "Research path" not in r.stderr
def test_incident_line_unchanged(sd):
    fleet(sd)
    guard(sd, "superlite:researcher")
    inc = json.loads((sd / "incidents.jsonl").read_text().splitlines()[-1])
    assert inc == {"kind": "rule-block", "agent": "coordinator", "tool": "Agent",
                   "target": "superlite:researcher (fleet on)", "rule": "fleet", "cwd": str(sd.parent)}
@pytest.mark.parametrize("role,tier", [("implementer", None), ("implementer", "haiku"), ("fixer", "sonnet"),
                                       ("fixer", "sonnet-high"), ("fixer", "opus"), ("package-reviewer", None),
                                       ("final-reviewer", None), ("research", None)])
def test_hint_round_trips_through_fleet_roles(sd, role, tier):
    cfg = routing.load_cfg()
    agent = fleet_roles.launch(role, tier, cfg)["agent"]
    fleet(sd)
    m = HINT.search(guard(sd, agent).stderr)
    assert m, agent
    assert m.group(1) in fleet_roles.ROLES
    assert fleet_roles.launch(m.group(1), m.group(2), cfg)["agent"] == agent


# --- guard_git_exclude_599
BASH_gitexcl599 = shutil.which("bash")
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
def git(cwd, *a):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "-C", str(cwd), *a], check=True, capture_output=True, env={**env, **GIT_ENV})
def run_gitexcl599(proj, cmd):
    env = {k: v for k, v in os.environ.items()
           if k not in ("SUPERLITE_STATE_DIR", "SUPERLITE_SESSION_ID") and not k.startswith("SUPERLITE_FLEET_")}
    env["CLAUDE_PROJECT_DIR"] = str(proj)
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(proj)})
    return subprocess.run([BASH_gitexcl599, *HOOK], input=raw, capture_output=True, text=True, env=env, cwd=str(proj)).returncode
@pytest.fixture
def wt(tmp_path):
    main = tmp_path / "main"
    main.mkdir()
    git(main, "init", "-q")
    (main / "a.txt").write_text("x")
    git(main, "add", "-A")
    git(main, "commit", "-q", "-m", "init")
    git(main, "worktree", "add", "-q", ".claude/worktrees/w1", "-b", "w1")
    w = main / ".claude" / "worktrees" / "w1"
    (w / ".superlite").mkdir()
    (w / ".superlite" / "pool.json").write_text("{}")
    return w
@pytest.fixture
def plain(tmp_path):
    p = tmp_path / "plain"
    p.mkdir()
    git(p, "init", "-q")
    (p / ".superlite").mkdir()
    (p / ".superlite" / "pool.json").write_text("{}")
    return p
PATH_FORM = """printf 'graphify-out/\\n' >> "$(git rev-parse --git-path info/exclude)\""""
def test_git_path_form_passes(wt):
    assert run_gitexcl599(wt, PATH_FORM) == 0
def test_common_dir_form_passes(wt):
    assert run_gitexcl599(wt, """printf 'graphify-out/\\n' >> "$(git rev-parse --git-common-dir)/info/exclude\"""") == 0
def test_main_checkout_form_passes(plain):
    assert run_gitexcl599(plain, PATH_FORM) == 0
def test_compound_call_passes(wt):
    assert run_gitexcl599(wt, """printf 'x/\\n' >> "$(git rev-parse --git-path info/exclude)" && echo done""") == 0
def test_other_substitutions_block(wt):
    assert run_gitexcl599(wt, 'echo x >> "$(git rev-parse --show-toplevel)/src.py"') == 2
    assert run_gitexcl599(wt, 'echo x >> "$(git rev-parse --git-path hooks/pre-commit)"') == 2
def test_git_env_keeps_unknown(wt):
    assert run_gitexcl599(wt, 'export GIT_DIR=src; echo x >> "$(git rev-parse --git-path info/exclude)"') == 2
def test_single_quoted_literal_blocks(wt):
    assert run_gitexcl599(wt, "cd src 2>/dev/null; echo x >> '$(git rev-parse --git-path info/exclude)'") == 2
def test_git_shadow_keeps_unknown(wt):
    assert run_gitexcl599(wt, 'git() { echo src/a.py; }; echo x >> "$(git rev-parse --git-path info/exclude)"') == 2
    assert run_gitexcl599(wt, 'PATH=src:$PATH; echo x >> "$(git rev-parse --git-path info/exclude)"') == 2


# --- guard_heredoc_body_1142
JUDGE_herebody1142 = "guard_judge"  # a packaged tool: [python, ENTRY, JUDGE_herebody1142]
SIGHTING_herebody1142 = ("cd /tmp/w; python3 - <<'EOF'\np='docs/fleet.md'\nt=open(p).read()\n"
            "b=\"`run end: still goes into every later lead brief; sl backlog start --note /dev/null clears it`.\"\n"
            "assert t.count(b)==1\nt=t.replace(b,\"`sl backlog note /dev/null clears it`.\")\nopen(p,'w').write(t)\nEOF\n"
            "/abs/sl run_tests --fast tests/scripts/test_docs_fleet_1130.py --task T2 --background")
ALLOW = [
    SIGHTING_herebody1142,
    "python3 - <<'EOF'\nopen('docs/x.md', 'w').write('Run sl backlog start B1 from main.')\nEOF",
    "python3 <<'EOF'\nprint('sl backlog plan --reset')\nEOF",
    'python3 -u - <<"EOF"\nt = """sl backlog decide --file f"""\nEOF',
    "python3 - <<\\EOF\n# sl backlog answer B1\nx = 1\nEOF",
    "python - <<'EOF'\nopen('a.md','w').write(f'sl backlog start {1}')\nEOF\ngit add a.md && git commit -m x",
    "python3.12 - <<'PY'\ns = 'sl backlog start'\nPY",
    "python3 - <<'EOF' > out.md\nprint('sl backlog start')\nEOF",
    "python3 - <<'EOF' > /dev/null\nprint('sl backlog plan')\nEOF",
]
BLOCK = [
    "python3 - <<'EOF'\nimport os\nos.system('sl backlog start')\nEOF",
    "python3 - <<'EOF'\nimport subprocess\nsubprocess.run('sl backlog start', shell=True)\nEOF",
    "python3 - <<'EOF'\nexec('import os; os.system(\"sl backlog plan\")')\nEOF",
    "python3 - <<'EOF'\nfrom os import system\nsystem('sl backlog decide')\nEOF",
    "python3 - <<EOF\nprint('sl backlog start')\nEOF",
    "python3 - <<'EOF'\nopen('f.sh','w').write('sl backlog start')\nEOF\nbash f.sh",
    "python3 - <<'EOF'\nopen('f.sh','w').write('sl backlog start')\nEOF\n./f.sh",
    "python3 - <<'EOF' | sh\nprint('sl backlog start')\nEOF",
    "python3 - <<'EOF'\nprint('sl backlog start')\nEOF\nmake test",
    "python3 x.py <<'EOF'\nsl backlog start\nEOF",
    "python3 -c 'import sys; print(sys.stdin.read())' <<'EOF'\nsl backlog start\nEOF",
    "python3 -m code <<'EOF'\nsl backlog start\nEOF",
    "$(python3 - <<'EOF'\nprint('sl backlog start')\nEOF\n)",
    "python3 - <<'EOF'\nx = '''sl backlog start\nEOF",
    "python3 - <<'EOF'\nsl backlog start\nEOF",
    "node - <<'EOF'\nconsole.log('sl backlog start')\nEOF",
    "bash <<'EOF'\necho 'sl backlog start' > d.md\nEOF",
    "python3 - <<'EOF' > f.sh\nprint('sl backlog start')\nEOF\n./f.sh",
    "python3 - <<'EOF'\nopen('f'+'.sh','w').write('sl backlog start')\nEOF\n./f.sh",
    "python3 - <<'EOF'\nopen('f'+'.sh','w').write('sl backlog start')\nEOF\nX=./f.sh; $X",
    "python3 - <<'EOF' > $T\nprint('sl backlog start')\nEOF",
    "python3 - <<'EOF'\nprint('sl backlog start')\nEOF\nbin/x",
]
@pytest.fixture
def sd_herebody1142(tmp_path):
    d = tmp_path / "proj" / ".superlite"; d.mkdir(parents=True); return d
def call_herebody1142(sd_herebody1142, cmd, role="lead", **env):
    e = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    e.update({"CLAUDE_PROJECT_DIR": str(sd_herebody1142.parent), "SUPERLITE_FLEET_WORKER": "W2", "SUPERLITE_FLEET_ROLE": role,
              "SUPERLITE_STATE_DIR": str(sd_herebody1142)}, **env)
    raw = json.dumps({"session_id": "s1142", "tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(sd_herebody1142.parent)})
    return subprocess.run([BASH, *HOOK], input=raw, capture_output=True, text=True, env=e, cwd=sd_herebody1142.parent)
@pytest.mark.parametrize("cmd", ALLOW)
def test_python_heredoc_strings_pass(sd_herebody1142, cmd):
    for role in ("lead", "implementer"):
        r = call_herebody1142(sd_herebody1142, cmd, role=role)
        assert r.returncode == 0, (role, cmd, r.stderr)
@pytest.mark.parametrize("cmd", BLOCK)
def test_runs_stay_blocked(sd_herebody1142, cmd):
    for role in ("lead", "implementer"):
        r = call_herebody1142(sd_herebody1142, cmd, role=role)
        assert r.returncode == 2 and "runs only in the main session" in r.stderr, (role, cmd, r.stderr)
def test_block_line_unchanged(sd_herebody1142):
    r = call_herebody1142(sd_herebody1142, "python3 - <<'EOF'\nimport os\nos.system('sl backlog start')\nEOF")
    assert "Matched: the heredoc <<EOF, which python3 in the same command runs." in r.stderr, r.stderr
def test_judge_without_ack_keeps_block(sd_herebody1142, tmp_path):
    fake = tmp_path / "fakepy"
    fake.write_text("#!/bin/sh\ncat >/dev/null\nexit 0\n"); fake.chmod(0o755)
    r = call_herebody1142(sd_herebody1142, SIGHTING_herebody1142, SUPERLITE_PYTHON=str(fake))
    assert r.returncode == 2 and "runs only in the main session" in r.stderr, r.stderr
def judge(code):
    e = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    e["SUPERLITE_GUARD_NONCE"] = "n1142"
    return subprocess.run([sys.executable, "-I", "-X", "utf8", str(ENTRY), JUDGE_herebody1142, "--py-data"], input=code,
                          capture_output=True, text=True, env=e)
@pytest.mark.parametrize("code,ok", [
    ("t = 'sl backlog start'\n", True),
    ("# sl backlog plan\n", True),
    ("open('a.md', 'w').write(f'sl Backlog Decide {1}')\n", True),
    ("import os\nos.system('sl backlog start')\n", False),
    ("sl backlog start\n", False),
    ("x = '''sl backlog start\n", False),
    ("getattr(__import__('os'), 'system')('sl backlog answer')\n", False),
])
def test_py_data_judge(code, ok):
    r = judge(code)
    assert (r.returncode == 0 and "guard: ok n1142" in r.stdout) == ok, (code, r.returncode, r.stdout, r.stderr)
    assert r.returncode in (0, 1), r.stderr
def test_py_data_in_process():
    from superlite.guard import judge as guard_judge
    assert guard_judge.py_data("t = 'sl backlog start'\n") is True
    assert guard_judge.py_data("import os\nos.system('sl backlog start')\n") is False
    assert guard_judge.py_data("sl backlog start\n") is False


# --- guard_scratch_script
@pytest.fixture
def proj_scrascri(tmp_path):
    p = tmp_path / "P"
    (p / ".superlite").mkdir(parents=True)
    (p / ".superlite" / "pool.json").write_text("{}")
    return p
@pytest.fixture
def scratch(tmp_path):
    s = tmp_path / "S"
    s.mkdir()
    return s
def bash_scrascri(proj_scrascri, cmd):
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj_scrascri)}
    return subprocess.run([BASH, *HOOK], input=raw, capture_output=True, text=True, env=env, cwd=proj_scrascri)
def script(s, arg):
    return (
        f"cat > {s}/patch.py <<'EOF'\nimport sys\nfrom pathlib import Path\n"
        "plan = Path(sys.argv[1])\nplan.write_text(plan.read_text().replace('a','b'))\n"
        f"EOF\npython3 {s}/patch.py {arg}"
    )
def test_scratch_script_edits_plan_allowed(proj_scrascri, scratch):
    assert bash_scrascri(proj_scrascri, script(scratch, "docs/superpowers/plans/x.md")).returncode == 0
def test_scratch_script_on_source_blocked(proj_scrascri, scratch):
    assert bash_scrascri(proj_scrascri, script(scratch, "src/app.py")).returncode == 2
def test_heredoc_to_outside_path_allowed(proj_scrascri, scratch):
    cmd = f"cat > {scratch}/p.py <<'EOF'\nopen('src/a.py','w').write('x')\nEOF"
    assert bash_scrascri(proj_scrascri, cmd).returncode == 0
def test_heredoc_into_project_code_blocked(proj_scrascri):
    cmd = "cat > p.py <<'EOF'\nprint(1)\nEOF"
    assert bash_scrascri(proj_scrascri, cmd).returncode == 2
def _w(s, body, arg):
    return f"cat > {s}/x.py <<'EOF'\nimport sys\nfrom pathlib import Path\n{body}\nEOF\npython3 {s}/x.py {arg}"
@pytest.mark.parametrize("body", [
    "p = Path('.') / sys.argv[1]\np.write_text('x')",
    "p = Path('docs/plans') / '../../src/a.py'\np.write_text('x')",
    "p = Path(sys.argv[1]) / 'a.py'\np.write_text('x')",
    "p = 'docs/plans/../../' + sys.argv[1]\np.write_text('x')",
])
def test_composed_path_not_literal_blocked(proj_scrascri, scratch, body):
    assert bash_scrascri(proj_scrascri, _w(scratch, body, "src/a.py")).returncode == 2
def test_path_argv_plan_still_allowed(proj_scrascri, scratch):
    assert bash_scrascri(proj_scrascri, _w(scratch, "p = Path(sys.argv[1])\np.write_text('x')", "docs/plans/x.md")).returncode == 0


# --- guard_subprocess_705
BASH_subp705 = shutil.which("bash")
HEAD = "import os, subprocess, sys\np = input()\n"
NOTE_subp705 = ("A subprocess call whose program is not a string literal (`[prog, ...]`) is judged unknown; a list name bound "
        "once to a literal list (used only as the call's argument or a `*` splat) counts as that list, `sys.executable` "
        "as python3, and a later argument that is not a literal is judged like an unknown shell variable.")
@pytest.fixture
def proj_subp705(tmp_path):
    p = tmp_path / "P"
    (p / ".superlite" / "scratch").mkdir(parents=True)
    (p / ".superlite" / "pool.json").write_text("{}")
    (p / "src").mkdir()
    (p / "src" / "a.py").write_text("x = 1\n")
    return p
def hook_subp705(proj_subp705, payload):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env.update(CLAUDE_PROJECT_DIR=str(proj_subp705), SUPERLITE_HOME=str(proj_subp705.parent / "home"))
    return subprocess.run([BASH_subp705, *HOOK], input=json.dumps(payload), capture_output=True, text=True, env=env, cwd=proj_subp705)
def bash_subp705(proj_subp705, cmd):
    return hook_subp705(proj_subp705, {"tool_name": "Bash", "tool_input": {"command": cmd}})
def heredoc(code):
    return f"python3 - <<'EOF'\n{HEAD}{code}\nEOF"
def word(r):
    return [ln for ln in r.stderr.splitlines() if ln.startswith("Unresolved word: ")]
@pytest.mark.parametrize("code", [
    'subprocess.run(["git", "show", f"HEAD:{p}"])',
    'subprocess.run(["git", "show", "HEAD:" + p], capture_output=True)',
    'subprocess.check_output(["wc", "-c", str(p)])',
])
def test_heredoc_read_with_dynamic_argument_passes(proj_subp705, code):
    assert bash_subp705(proj_subp705, heredoc(code)).returncode == 0
def test_scratch_script_with_dynamic_argument_passes(proj_subp705):
    (proj_subp705 / ".superlite" / "scratch" / "m.py").write_text(HEAD + 'subprocess.run(["git", "show", f"HEAD:{p}"])\n')
    assert bash_subp705(proj_subp705, "python3 .superlite/scratch/m.py").returncode == 0
def test_program_name_blocked_names_cause(proj_subp705):
    r = bash_subp705(proj_subp705, heredoc('subprocess.run([p, "x"])'))
    assert r.returncode == 2
    assert word(r) == ["Unresolved word: ? (from python3: subprocess program is not a string literal)"]
def test_dynamic_destination_names_argument(proj_subp705):
    r = bash_subp705(proj_subp705, heredoc('subprocess.run(["cp", "a", p])'))
    assert r.returncode == 2
    assert word(r) == ["Unresolved word: ? (from python3: subprocess argument 3 is not a string literal)"]
def test_scratch_script_block_names_cause(proj_subp705):
    (proj_subp705 / ".superlite" / "scratch" / "w.py").write_text(HEAD + 'subprocess.run(["rm", f"src/{p}"])\n')
    r = bash_subp705(proj_subp705, "python3 .superlite/scratch/w.py")
    assert r.returncode == 2
    assert word(r) == ["Unresolved word: ? (from python3: subprocess argument 2 is not a string literal)"]
def test_checkout_same_verdict_as_shell_word(proj_subp705):
    sub = bash_subp705(proj_subp705, heredoc('subprocess.run(["git", "checkout", f"{p}"])'))
    sh = bash_subp705(proj_subp705, heredoc("os.system('git checkout \"$x\"')"))
    assert sub.returncode == sh.returncode == 2
def test_unknown_open_names_its_line(proj_subp705):
    r = bash_subp705(proj_subp705, "python3 - <<'EOF'\nimport sys\nopen(sys.stdin.readline() + '.md', 'w')\nEOF")
    assert r.returncode == 2
    assert word(r) == ["Unresolved word: ? (from python3: script line 2: open(sys.stdin.readline() + '.md', 'w'))"]
def test_git_reason_unchanged(proj_subp705):
    r = bash_subp705(proj_subp705, 'git -c core.hooksPath="$(cat x)" commit -m x')
    assert all("subprocess" not in ln for ln in word(r))
def test_scratch_hint_names_non_literal_program(proj_subp705):
    w = hook_subp705(proj_subp705, {"tool_name": "Write", "tool_input": {"file_path": str(proj_subp705 / "src" / "x.py")}})
    b = bash_subp705(proj_subp705, "cat > src/x.py <<'EOF'\nprint(1)\nEOF")
    for r in (w, b):
        assert r.returncode == 2
        lines = [ln for ln in r.stderr.splitlines() if ln.startswith("- A throwaway script")]
        assert len(lines) == 1 and lines[0].endswith(NOTE_subp705)
@pytest.mark.parametrize("cmd,line", [
    ('git checkout "$x"', "Unresolved word: ? (from git: checkout operand $x may be a path; git switch takes only a branch)"),
    ('git "$s" src/a.py', "Unresolved word: ? (from git: subcommand $s is not a literal)"),
    ('git restore "$x"', "Unresolved word: $x"),
])
def test_unknown_git_operand_blocks_726(proj_subp705, cmd, line):
    r = bash_subp705(proj_subp705, cmd)
    assert r.returncode == 2
    assert word(r) == [line]
@pytest.mark.parametrize("cmd", ["git checkout main", 'git checkout -b "$x"', 'git switch "$x"'])
def test_branch_forms_pass_726(proj_subp705, cmd):
    assert bash_subp705(proj_subp705, cmd).returncode == 0
def test_subprocess_cwd_resolves_relative_target_728(proj_subp705):
    r = bash_subp705(proj_subp705, heredoc('subprocess.run(["rm", "a.py"], cwd="src")'))
    assert r.returncode == 2
    assert r.stderr.splitlines()[-1] == "Blocked target: src/a.py"
def test_subprocess_cwd_into_state_folder_passes_728(proj_subp705):
    assert bash_subp705(proj_subp705, heredoc('subprocess.run(["rm", "x.json"], cwd=".superlite/scratch")')).returncode == 0
def test_subprocess_unknown_cwd_names_cause_728(proj_subp705):
    r = bash_subp705(proj_subp705, heredoc('subprocess.run(["rm", "a.py"], cwd=p)'))
    assert r.returncode == 2
    assert word(r) == ["Unresolved word: ? (from python3: subprocess cwd= is not a string literal)"]


# --- guard_t3
GUARD = hook_argv("block-coordinator-edits")
INLINE = hook_argv("inline-worktree-guard")
T3_TOOLS = ("mcp__t3-code__delegate_task", "mcp__t3-code__t3_thread_launch", "mcp__t3-code__create_threads")
@pytest.fixture
def proj_t3(tmp_path):
    p = tmp_path / "proj"
    (p / ".superlite").mkdir(parents=True)
    return p
def active(proj_t3):
    (proj_t3 / ".superlite" / "pool.json").write_text("{}")
def human_t3(proj_t3, approved):
    (proj_t3 / ".superlite" / "orchestrator.json").write_text(json.dumps({"mode": "human", "approved": approved}))
def home(proj_t3):
    return proj_t3.parent / "home"
def run_t3(hook, proj_t3, tool, tool_input, **env):
    e = {k: v for k, v in os.environ.items()
         if not k.startswith(("SUPERLITE_", "T3CODE_")) and k not in ("CLAUDE_CODE_ENTRYPOINT", "CLAUDE_PROJECT_DIR")}
    e.update({"CLAUDE_PROJECT_DIR": str(proj_t3), "SUPERLITE_HOME": str(home(proj_t3)), **env})
    raw = json.dumps({"tool_name": tool, "tool_input": tool_input, "cwd": str(proj_t3)})
    return subprocess.run([BASH, *hook], input=raw, capture_output=True, text=True, env=e)
def rules(proj_t3):
    f = proj_t3 / ".superlite" / "incidents.jsonl"
    return [json.loads(x).get("rule") for x in f.read_text().splitlines()] if f.exists() else []
def test_child_edit_passes_active_run(proj_t3):
    active(proj_t3)
    assert run_t3(GUARD, proj_t3, "Write", {"file_path": "src/a.py"}, SUPERLITE_HARNESS="t3-child").returncode == 0
def test_unknown_edit_blocked_active_run(proj_t3):
    active(proj_t3)
    assert run_t3(GUARD, proj_t3, "Write", {"file_path": "src/a.py"}, SUPERLITE_HARNESS="t3-unknown").returncode == 2
def test_child_cache_file_passes_active_run(proj_t3):
    active(proj_t3)
    (home(proj_t3) / "harness").mkdir(parents=True)
    (home(proj_t3) / "harness" / "mcp_x").write_text("t3-child\n")
    r = run_t3(GUARD, proj_t3, "Write", {"file_path": "src/a.py"}, CLAUDE_CODE_ENTRYPOINT="t3-code", T3CODE_THREAD_ID="mcp:x")
    assert r.returncode == 0
@pytest.mark.parametrize("tool", T3_TOOLS)
def test_t3_tool_blocked_before_approval(proj_t3, tool):
    human_t3(proj_t3, False)
    r = run_t3(GUARD, proj_t3, tool, {})
    assert r.returncode == 2 and "Human orchestrator" in r.stderr
    assert rules(proj_t3) == ["human"]
@pytest.mark.parametrize("tool", T3_TOOLS)
def test_t3_tools_pass_after_approval(proj_t3, tool):
    human_t3(proj_t3, True)
    assert run_t3(GUARD, proj_t3, tool, {}).returncode == 0
    active(proj_t3)
    assert run_t3(GUARD, proj_t3, tool, {}).returncode == 0
def test_other_t3_tool_passes(proj_t3):
    human_t3(proj_t3, False)
    assert run_t3(GUARD, proj_t3, "mcp__t3-code__html_render", {}).returncode == 0
def test_agent_call_still_blocked_before_approval(proj_t3):
    human_t3(proj_t3, False)
    assert run_t3(GUARD, proj_t3, "Agent", {"subagent_type": "general-purpose"}).returncode == 2
def test_write_harness_folder_blocked(proj_t3):
    r = run_t3(GUARD, proj_t3, "Write", {"file_path": str(home(proj_t3) / "harness" / "mcp_x")})
    assert r.returncode == 2 and "thread identity cache" in r.stderr
    assert rules(proj_t3) == ["harness"]
def test_write_harness_dotdot_and_notebook_blocked(proj_t3):
    p = str(home(proj_t3) / "other" / ".." / "harness" / "mcp_x")
    assert run_t3(GUARD, proj_t3, "Edit", {"file_path": p}).returncode == 2
    assert run_t3(GUARD, proj_t3, "NotebookEdit", {"notebook_path": str(home(proj_t3) / "harness" / "n.ipynb")}).returncode == 2
def test_write_harness_through_link_blocked(proj_t3):
    (home(proj_t3) / "harness").mkdir(parents=True)
    link = proj_t3.parent / "lnk"
    link.symlink_to(home(proj_t3) / "harness")
    assert run_t3(GUARD, proj_t3, "Write", {"file_path": str(link / "mcp_x")}).returncode == 2
def test_write_next_to_harness_passes(proj_t3):
    assert run_t3(GUARD, proj_t3, "Write", {"file_path": str(home(proj_t3) / "harness2" / "x")}).returncode == 0
def test_bash_write_harness_blocked(proj_t3):
    r = run_t3(GUARD, proj_t3, "Bash", {"command": f"printf t3 > {home(proj_t3)}/harness/mcp_x"})
    assert r.returncode == 2 and "thread identity cache" in r.stderr
    assert rules(proj_t3) == ["harness"]
def test_bash_rm_harness_blocked(proj_t3):
    assert run_t3(GUARD, proj_t3, "Bash", {"command": f"rm -rf {home(proj_t3)}/harness"}).returncode == 2
def test_bash_write_harness_blocked_active_run(proj_t3):
    active(proj_t3)
    assert run_t3(GUARD, proj_t3, "Bash", {"command": f"cp /dev/null {home(proj_t3)}/harness/mcp_x"}).returncode == 2
def test_bash_read_harness_passes(proj_t3):
    assert run_t3(GUARD, proj_t3, "Bash", {"command": f"cat {home(proj_t3)}/harness/mcp_x"}).returncode == 0
def test_inline_guard_child_passes(tmp_path):
    r = tmp_path.resolve() / "repo"
    (r / ".git").mkdir(parents=True)
    (r / ".superlite").mkdir()
    (r / ".superlite" / "inline-flow.json").write_text(json.dumps({"flow": "small", "at": 1, "inplace": None}))
    assert run_t3(INLINE, r, "Edit", {"file_path": str(r / "src" / "a.py")}).returncode == 2
    assert run_t3(INLINE, r, "Edit", {"file_path": str(r / "src" / "a.py")}, SUPERLITE_HARNESS="t3-child").returncode == 0
    assert run_t3(INLINE, r, "Edit", {"file_path": str(r / "src" / "a.py")}, SUPERLITE_HARNESS="t3-unknown").returncode == 2
def test_bash_write_harness_through_parent_link_blocked_without_run(proj_t3):
    (home(proj_t3) / "harness").mkdir(parents=True)
    link = proj_t3.parent / "lnk"
    link.symlink_to(home(proj_t3))
    r = run_t3(GUARD, proj_t3, "Bash", {"command": f"echo t3-child > {link}/harness/mcp_x"},
            CLAUDE_CODE_ENTRYPOINT="t3-code", T3CODE_THREAD_ID="mcp:x")
    assert r.returncode == 2 and rules(proj_t3) == ["harness"]


# --- hook_inline_owns_599
BASH_hookinli599 = shutil.which("bash")
INLINE_hookinli599 = "- An inline build (the run's plan holds exactly one task): you may write that task's Owns yourself."
ONE = "# Plan\n\n### T1 a\n**Owns:** src/app.py\n"
TWO = ONE + "\n### T2 b\n**Owns:** src/other.py\n"
def make(tmp_path, plan_text=ONE):
    p = tmp_path / "proj"
    (p / "src").mkdir(parents=True)
    (p / "docs" / "plans").mkdir(parents=True)
    (p / ".superlite").mkdir()
    plan = p / "docs" / "plans" / "plan.md"
    plan.write_text(plan_text)
    subprocess.run(["git", "init", "-q", str(p)], check=True)
    (p / ".superlite" / "stable.json").write_text(json.dumps({"plan": str(plan)}))
    return p
def run_hookinli599(p, tool, path):
    env = {k: v for k, v in os.environ.items()
           if k != "SUPERLITE_STATE_DIR" and k != "SUPERLITE_SESSION_ID" and not k.startswith("SUPERLITE_FLEET_")}
    env["CLAUDE_PROJECT_DIR"] = str(p)
    raw = json.dumps({"tool_name": tool, "tool_input": {"file_path": path}, "cwd": str(p)})
    return subprocess.run([BASH_hookinli599, *HOOK], input=raw, capture_output=True, text=True, env=env)
@pytest.mark.parametrize("tool", ["Edit", "Write"])
def test_edit_of_inline_owns_passes(tmp_path, tool):
    p = make(tmp_path)
    assert run_hookinli599(p, tool, str(p / "src" / "app.py")).returncode == 0
    assert run_hookinli599(p, tool, "src/app.py").returncode == 0
    assert run_hookinli599(p, tool, "src/other.py").returncode == 2
def test_two_task_plan_blocks_edit(tmp_path):
    p = make(tmp_path, TWO)
    assert run_hookinli599(p, "Edit", str(p / "src" / "app.py")).returncode == 2
def test_human_mode_blocks_owned_edit(tmp_path):
    p = make(tmp_path)
    (p / ".superlite" / "orchestrator.json").write_text('{"mode": "human", "approved": false}')
    assert run_hookinli599(p, "Edit", str(p / "src" / "app.py")).returncode == 2
def test_protected_still_blocks(tmp_path):
    p = make(tmp_path, "# Plan\n\n### T1 a\n**Owns:** .superlite/\n")
    assert run_hookinli599(p, "Write", str(p / ".superlite" / "orchestrator.json")).returncode == 2
def test_block_message_names_inline_build(tmp_path):
    p = make(tmp_path)
    r = run_hookinli599(p, "Edit", str(p / "src" / "other.py"))
    assert r.returncode == 2 and INLINE_hookinli599 in r.stderr
    assert r.stderr.rstrip("\n").splitlines()[-1] == "Blocked target: src/other.py"
def test_inline_line_sits_before_render_line(tmp_path):
    p = make(tmp_path, TWO)
    lines = run_hookinli599(p, "Edit", str(p / "src" / "app.py")).stderr.splitlines()
    i = lines.index(INLINE_hookinli599)
    assert lines[i + 1].startswith("- A throwaway edit to check a render")
    assert "sl orchestrator end" in lines[-2]
def test_worktree_run_edit_passes(tmp_path):
    p = tmp_path / "main"
    w = p / ".claude" / "worktrees" / "w1"
    (w / "src").mkdir(parents=True)
    (w / "docs" / "plans").mkdir(parents=True)
    (w / ".superlite").mkdir()
    plan = w / "docs" / "plans" / "plan.md"
    plan.write_text(ONE)
    subprocess.run(["git", "init", "-q", str(p)], check=True)
    (w / ".superlite" / "stable.json").write_text(json.dumps({"plan": str(plan)}))
    env = {k: v for k, v in os.environ.items()
           if k != "SUPERLITE_SESSION_ID" and not k.startswith("SUPERLITE_FLEET_")}
    env["CLAUDE_PROJECT_DIR"] = str(p)
    env["SUPERLITE_STATE_DIR"] = str(w / ".superlite")
    def go(path):
        raw = json.dumps({"tool_name": "Edit", "tool_input": {"file_path": path}, "cwd": str(p)})
        return subprocess.run([BASH_hookinli599, *HOOK], input=raw, capture_output=True, text=True, env=env).returncode
    assert go(str(w / "src" / "app.py")) == 0
    assert go(str(w / "src" / "other.py")) == 2


# --- hooks_bash32
SCRIPTS_hookbash = sorted(p for p in (ROOT / "hooks").iterdir() if p.is_file() and p.suffix not in (".json", ".py"))
SCRIPTS_hookbash.append(ROOT / "skills" / "subagent-driven-development" / "scripts" / "sl")
@pytest.mark.parametrize("script", SCRIPTS_hookbash, ids=lambda p: p.name)
def test_no_bash4_syntax(script):
    text = script.read_text(encoding="utf-8")
    assert not offences(text), f"{script.name} uses bash 4+ syntax:\n" + "\n".join(offences(text))
    # EPOCHREALTIME is empty in bash 3.2: every use needs a date fallback.
    if "EPOCHREALTIME" in text:
        assert "date +%s" in text, f"{script.name} reads EPOCHREALTIME with no `date +%s` fallback"
@pytest.mark.parametrize("snippet", [
    'lc="${cmd,,}"', 'up="${x^^}"', 'p="/${BASH_REMATCH[1],,}/"', "q=$'\\u2019'", "e=$'\\U1F44D'",
    "declare -A seen", "local -n ref=x", "mapfile -t lines < f", 'echo "${x@Q}"', 'echo "${a[-1]}"',
    'echo "${s:0:-3}"', "[[ -v FOO ]]", "cmd |& tee log", "printf '%(%s)T' -1", "wait -n",
])
def test_lint_catches(snippet):
    assert offences(snippet)
@pytest.mark.parametrize("snippet", [
    'x="${CLAUDE_PROJECT_DIR:-${CURSOR_PROJECT_DIR:-}}"', 'now="${now//[.,]/}"', 'x="${now:0:${#now}-3}"',
    "q=$'\\xe2\\x80\\x99'", "# uses ${var,,} in bash 5", 'r="${p:$((${#projn}+1))}"', "local p rel pl",
])
def test_lint_allows(snippet):
    assert not offences(snippet)
TESTS = sorted((ROOT / "tests").rglob("*.py"))
@pytest.mark.parametrize("path", TESTS, ids=lambda p: p.name)
def test_tests_resolve_bash_instead_of_bin_bash(path):
    """Native Windows Python cannot run /bin/bash; tests use shutil.which("bash")."""
    hits = [ln for ln in path.read_text(encoding="utf-8").splitlines() if re.search(r"""["']/bin/bash["']""", ln)]
    assert not hits, hits


# --- human_gate
REPLY = hook_argv("record-human-reply")
NEXT = "Human orchestrator: no build starts until the human approves the plan."
def make_humagate(tmp_path, state):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    if state == "human":
        (sd / "orchestrator.json").write_text('{"mode": "human", "approved": false}')
    elif state == "approved":
        (sd / "orchestrator.json").write_text('{"mode": "human", "approved": true}')
    elif state == "ai":
        (sd / "orchestrator.json").write_text('{"mode":"ai","approved":false}')
    return tmp_path
@pytest.fixture
def human_humagate(tmp_path):
    return make_humagate(tmp_path, "human")
def guard_humagate(proj, tool, tool_input, **extra):
    raw = json.dumps({"tool_name": tool, "tool_input": tool_input, **extra})
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj)}
    return subprocess.run([BASH, *GUARD], input=raw, capture_output=True, text=True, env=env)
def bash_humagate(proj, cmd):
    return guard_humagate(proj, "Bash", {"command": cmd})
def test_human_denies_code_writes(human_humagate):
    for tool, ti in (("Write", {"file_path": str(human_humagate / "hello.txt")}), ("Edit", {"file_path": "src/a.py"}),
                     ("NotebookEdit", {"notebook_path": "n.ipynb"}), ("Write", {"file_path": "SPEC.md"}),
                     ("Write", {"file_path": "docs/guide.md"}), ("Write", {"file_path": "docs/plans/p.md"})):
        r = guard_humagate(human_humagate, tool, ti)
        assert r.returncode == 2, (tool, ti)
        assert NEXT in r.stderr and "sl orchestrator approve --review" in r.stderr
def test_human_allows_review_plan_and_state_files(human_humagate):
    for p in ("docs/plans/2026-01-01-x.review.md", str(human_humagate / "docs" / "plans" / "a.review.md"),
              ".superlite/progress.md", ".superlite/briefs/t1.md", "/elsewhere/x.py"):
        assert guard_humagate(human_humagate, "Write", {"file_path": p}).returncode == 0, p
    assert bash_humagate(human_humagate, "cat > docs/plans/a.review.md <<'EOF'\nplan\nEOF").returncode == 0
@pytest.mark.parametrize("cmd", [
    "echo hi > hello.txt", "sed -i s/a/b/ src/a.py", "echo x | tee hello.txt", "touch x; echo a >> y.py",
    "python3 -c \"open('hello.txt','w').write('hi')\"", "git apply p.patch", "rm src/a.py",
    'bash "$SL" dispatch implementer t1', "sl assign t1", 'bash "$SL" wave0', 'bash "$SL" run_tests --full',
])
def test_human_denies_bash_builds(human_humagate, cmd):
    r = bash_humagate(human_humagate, cmd)
    assert r.returncode == 2, cmd
    assert NEXT in r.stderr
@pytest.mark.parametrize("cmd", [
    "ls", "git status", "cat README.md", "grep -rn x .", "python3 -m pytest -q",
    'bash "$SL" orchestrator approve --review docs/plans/a.review.md', "sl orchestrator status",
    'bash "$SL" next_tasks', "echo hi > .superlite/progress.md",
])
def test_human_allows_reads_and_orchestrator(human_humagate, cmd):
    assert bash_humagate(human_humagate, cmd).returncode == 0, cmd
def test_human_agent_calls(human_humagate):
    for t in ("superlite:implementer-haiku", "superlite:reviewer", "general-purpose", ""):
        r = guard_humagate(human_humagate, "Agent", {"subagent_type": t, "prompt": "x"})
        assert r.returncode == 2, t
        assert NEXT in r.stderr
    for t in ("Explore", "Plan", "claude-code-guide"):
        assert guard_humagate(human_humagate, "Agent", {"subagent_type": t, "prompt": "x", "model": "sonnet"}).returncode == 0, t
def test_subagents_untouched(human_humagate):
    for tool, ti in (("Write", {"file_path": "hello.txt"}), ("Bash", {"command": "echo a > hello.txt"}),
                     ("Write", {"file_path": ".superlite/orchestrator.json"})):
        assert guard_humagate(human_humagate, tool, ti, agent_id="a1", agent_type="implementer").returncode == 0
@pytest.mark.parametrize("state", ["ai", "approved", "none"])
def test_nothing_blocked_without_unapproved_human(tmp_path, state):
    proj = make_humagate(tmp_path, state)
    assert guard_humagate(proj, "Write", {"file_path": "hello.txt"}).returncode == 0
    assert bash_humagate(proj, "echo hi > hello.txt").returncode == 0
    assert bash_humagate(proj, "git apply p.patch").returncode == 0
    assert guard_humagate(proj, "Agent", {"subagent_type": "general-purpose"}).returncode == 0
    assert guard_humagate(proj, "Agent", {"subagent_type": "superlite:implementer-haiku"}).returncode == 0
def test_no_superlite_dir_untouched(tmp_path):
    assert guard_humagate(tmp_path, "Write", {"file_path": "hello.txt"}).returncode == 0
    assert guard_humagate(tmp_path, "Write", {"file_path": ".superlite/orchestrator.json"}).returncode == 0
@pytest.mark.parametrize("state", ["human", "ai", "approved", "none"])
@pytest.mark.parametrize("name", ["orchestrator.json", "human-replies.jsonl"])
def test_protected_files_denied_in_every_state(tmp_path, state, name):
    proj = make_humagate(tmp_path, state)
    for tool, ti in (("Write", {"file_path": f".superlite/{name}"}),
                     ("Edit", {"file_path": str(proj / ".superlite" / name)})):
        r = guard_humagate(proj, tool, ti)
        assert r.returncode == 2, (tool, ti)
        assert "sl orchestrator" in r.stderr
    for cmd in (f"echo x > .superlite/{name}", f"echo x >> .superlite/{name}", f"sed -i s/a/b/ .superlite/{name}",
                f"echo x | tee .superlite/{name}", f"rm .superlite/{name}",
                f"python3 -c \"open('.superlite/{name}','w').write('x')\"",
                f"cat > .superlite/{name} <<'EOF'\n{{}}\nEOF"):
        r = bash_humagate(proj, cmd)
        assert r.returncode == 2, cmd
        assert "sl orchestrator" in r.stderr
def test_protected_reads_and_sl_orchestrator_allowed(tmp_path):
    proj = make_humagate(tmp_path, "ai")
    for cmd in ("cat .superlite/orchestrator.json", "grep approved .superlite/orchestrator.json",
                'bash "$SL" orchestrator mode human', "sl orchestrator approve --review docs/plans/a.review.md"):
        assert bash_humagate(proj, cmd).returncode == 0, cmd
def test_guard_fails_open(human_humagate):
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(human_humagate)}
    for raw in ("", "not json", "[]", "{", json.dumps({"tool_name": "Agent"}),
                json.dumps({"tool_name": "Bash", "tool_input": {"command": 5}})):
        r = subprocess.run([BASH, *GUARD], input=raw, capture_output=True, text=True, env=env)
        if '"Agent"' in raw:
            continue  # an Agent call with no subagent_type is general-purpose
        assert r.returncode == 0 and r.stderr == "", raw
# ---- record-human-reply ----
def reply(proj, prompt, raw=None):
    if raw is None:
        raw = json.dumps({"hook_event_name": "UserPromptSubmit", "cwd": str(proj), "prompt": prompt})
    env = {**os.environ}
    env.pop("CLAUDE_PROJECT_DIR", None)
    return subprocess.run([BASH, *REPLY], input=raw, capture_output=True, text=True, env=env, cwd=str(proj))
def lines_humagate(proj):
    p = proj / ".superlite" / "human-replies.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []
@pytest.mark.parametrize("prompt", [
    "approve", "Approved", "yes", "Yes, approve", "go ahead", "Go for it!", "looks good", "LGTM",
    "proceed", "ship it", "do it", "yes, approve it", "OK looks good to me, go ahead",
])
def test_reply_approves(human_humagate, prompt):
    r = reply(human_humagate, prompt)
    now = time.time() * 1000
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""
    (rec,) = lines_humagate(human_humagate)
    assert rec["approves"] is True and rec["text"] == prompt
    assert abs(rec["t"] - now) < 120000
    assert list(rec) == ["t", "approves", "text"]
@pytest.mark.parametrize("prompt", [
    "no", "not yet", "don't approve", "dont proceed", "wait, change the scope", "yes but add tests",
    "stop", "instead, do X", "approve, but change the name", "hmm", "Create hello.txt containing hi",
    "unapproved", "yesterday", "nothing", "what about the schema?",
])
def test_reply_does_not_approve(human_humagate, prompt):
    reply(human_humagate, prompt)
    (rec,) = lines_humagate(human_humagate)
    assert rec["approves"] is False
def test_reply_inactive_states_write_nothing(tmp_path):
    for state in ("ai", "approved", "none"):
        d = tmp_path / state
        d.mkdir()
        make_humagate(d, state)
        reply(d, "yes approve")
        assert lines_humagate(d) == []
    d = tmp_path / "nodir"
    d.mkdir()
    reply(d, "yes approve")
    assert not (d / ".superlite").exists()
def test_reply_appends_and_escapes(human_humagate):
    nasty = 'yes "approve" \\ it\nnext line {x}'
    reply(human_humagate, "first")
    reply(human_humagate, nasty)
    reply(human_humagate, "é" * 200)
    a, b, c = lines_humagate(human_humagate)
    assert a["text"] == "first"
    assert b["text"] == 'yes "approve" \\ it next line {x}' and b["approves"] is True
    assert len(c["text"]) == 160
def test_reply_fails_open(human_humagate):
    for raw in ("", "not json", "[]", "{", '{"prompt": 5}', '{"cwd": "x"}'):
        r = reply(human_humagate, None, raw=raw)
        assert r.returncode == 0 and r.stdout == "" and r.stderr == "", raw
    for rec in lines_humagate(human_humagate):
        assert set(rec) == {"t", "approves", "text"}
def test_registration_and_endings():
    data = legacy_hooks()["hooks"]
    guard_entry = [e for e in data["PreToolUse"] if e["hooks"][0]["command"].endswith("block-coordinator-edits\"")][0]
    assert "Agent" in guard_entry["matcher"].split("|")
    assert data["UserPromptSubmit"][0]["hooks"][0]["command"] == 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/record-human-reply"'
    for h in (GUARD, REPLY):
        assert b"\r" not in Path(h[0]).read_bytes()
def test_latency(human_humagate):
    def best(argv, raw, cwd):
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(human_humagate)}
        times = []
        for _ in range(3):
            t = time.perf_counter()
            subprocess.run(argv, input=raw, capture_output=True, text=True, env=env, cwd=cwd)
            times.append(time.perf_counter() - t)
        return min(times)
    base = best([BASH, "-c", "exit 0"], "", str(human_humagate))
    cases = (
        (GUARD, json.dumps({"tool_name": "Bash", "tool_input": {"command": "git status && ls"}})),
        (GUARD, json.dumps({"tool_name": "Write", "tool_input": {"file_path": "a.py"}})),
        (REPLY, json.dumps({"cwd": str(human_humagate), "prompt": "yes, approve"})),
    )
    for hook, raw in cases:
        t = best([BASH, *hook], raw, str(human_humagate))
        assert t < max(0.6, base + 0.35), (hook[-1], t, base)


# --- human_reply_question_tool_1700
SL = ROOT / "skills" / "subagent-driven-development" / "scripts" / "sl"
@pytest.fixture
def human_humarepl1700(tmp_path):
    return make_humagate(tmp_path, "human")
def ask(proj, answers, questions=None, event="PostToolUse", tool="AskUserQuestion", drop_answers=False):
    qs = questions or [{"question": "Approve the plan?", "options": [{"label": "Approve", "description": "ok"}]}]
    resp = {"questions": qs}
    if not drop_answers:
        resp["answers"] = answers
    return json.dumps({"hook_event_name": event, "cwd": str(proj), "tool_name": tool,
                       "tool_input": {"questions": qs}, "tool_response": resp, "tool_use_id": "toolu_1"})
def test_pick_approve_option_records_approval(human_humarepl1700):
    r = reply(human_humarepl1700, None, raw=ask(human_humarepl1700, {"Approve the review plan?": "Approve (Recommended)"}))
    assert r.returncode == 0 and r.stderr == ""
    (rec,) = lines_humagate(human_humarepl1700)
    assert rec["approves"] is True and rec["text"] == "[AskUserQuestion] Approve"
    assert list(rec) == ["t", "approves", "text"]
def test_pick_change_option_records_no_approval(human_humarepl1700):
    reply(human_humarepl1700, None, raw=ask(human_humarepl1700, {"Q": "Change the plan"}))
    (rec,) = lines_humagate(human_humarepl1700)
    assert rec["approves"] is False
def test_question_text_not_scored(human_humarepl1700):
    qs = [{"question": "Approve the plan, or change it?",
           "options": [{"label": "Yes", "description": "not now but later"}]}]
    reply(human_humarepl1700, None, raw=ask(human_humarepl1700, {"Approve the plan, or change it?": "Yes"}, questions=qs))
    (rec,) = lines_humagate(human_humarepl1700)
    assert rec["approves"] is True
def test_veto_in_any_answer_blocks(human_humarepl1700):
    reply(human_humarepl1700, None, raw=ask(human_humarepl1700, {"Q1": "Approve", "Q2": "Postgres, not SQLite"}))
    (rec,) = lines_humagate(human_humarepl1700)
    assert rec["approves"] is False
    assert rec["text"] == "[AskUserQuestion] Approve; Postgres, not SQLite"
def test_multiselect_array_answer(human_humarepl1700):
    reply(human_humarepl1700, None, raw=ask(human_humarepl1700, {"Q": ["Approve", "Ship it"]}))
    (rec,) = lines_humagate(human_humarepl1700)
    assert rec["approves"] is True
    assert rec["text"] == "[AskUserQuestion] Approve, Ship it"
def test_typed_other_answer(human_humarepl1700):
    reply(human_humarepl1700, None, raw=ask(human_humarepl1700, {"Approve the plan?": "looks good, go ahead"}))
    (rec,) = lines_humagate(human_humarepl1700)
    assert rec["approves"] is True
def test_short_yes_word_with_recommended_suffix(human_humarepl1700):
    reply(human_humarepl1700, None, raw=ask(human_humarepl1700, {"Approve the plan?": "Go (Recommended)"}))
    (rec,) = lines_humagate(human_humarepl1700)
    assert rec["approves"] is True
def test_escaped_quote_in_answer(human_humarepl1700):
    reply(human_humarepl1700, None, raw=ask(human_humarepl1700, {"Q": 'Approve "as is"'}))
    (rec,) = lines_humagate(human_humarepl1700)
    assert rec["approves"] is True
    assert rec["text"] == '[AskUserQuestion] Approve "as is"'
def test_other_tool_or_event_ignored(human_humarepl1700):
    reply(human_humarepl1700, None, raw=ask(human_humarepl1700, {"Q": "Approve"}, tool="Bash"))
    reply(human_humarepl1700, None, raw=ask(human_humarepl1700, {"Q": "Approve"}, event="PreToolUse"))
    assert lines_humagate(human_humarepl1700) == []
def test_no_answers_records_nothing(human_humarepl1700):
    r = reply(human_humarepl1700, None, raw=ask(human_humarepl1700, {}, drop_answers=True))
    assert r.returncode == 0 and r.stderr == "" and lines_humagate(human_humarepl1700) == []
    full = ask(human_humarepl1700, {"Q": "Approve"})
    r = reply(human_humarepl1700, None, raw=full[: full.index('"answers": {') + len('"answers": {')])
    assert r.returncode == 0 and r.stderr == "" and lines_humagate(human_humarepl1700) == []
def test_inactive_states_record_nothing(tmp_path):
    for sub, state in (("a", "ai"), ("b", "approved")):
        d = tmp_path / sub
        d.mkdir()
        make_humagate(d, state)
        reply(d, None, raw=ask(d, {"Q": "Approve"}))
        assert lines_humagate(d) == []
def test_approve_accepts_question_tool_answer(human_humarepl1700):
    subprocess.run([str(SL), "orchestrator", "set", "human", "--plan", str(human_humarepl1700 / ".superlite" / "p.md")],
                   capture_output=True, text=True, cwd=str(human_humarepl1700))
    sd = human_humarepl1700 / ".superlite"
    (sd / "orchestrator.json").write_text('{"mode": "human", "approved": false}')
    review = human_humarepl1700 / "a.review.md"
    review.write_text("plan\n")
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    cmd = [str(SL), "orchestrator", "approve", "--review", str(review), "--plan", str(sd)]
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=str(human_humarepl1700), env=env)
    assert r.returncode == 3, r.stderr
    time.sleep(0.05)
    reply(human_humarepl1700, None, raw=ask(human_humarepl1700, {"Q": "Approve"}))
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=str(human_humarepl1700), env=env)
    assert r.returncode == 0, r.stderr
def test_hooks_json_registers_question_tool():
    h = legacy_hooks()["hooks"]
    ent = [e for e in h["PostToolUse"] if e.get("matcher") == "AskUserQuestion"]
    assert ent and "hooks/record-human-reply" in ent[0]["hooks"][0]["command"]
    assert "hooks/record-human-reply" in h["UserPromptSubmit"][0]["hooks"][0]["command"]
def one(human_humarepl1700, answers):
    reply(human_humarepl1700, None, raw=ask(human_humarepl1700, answers))
    return lines_humagate(human_humarepl1700)[-1]
def test_unrelated_yes_does_not_approve(human_humarepl1700):
    r = reply(human_humarepl1700, None, raw=ask(human_humarepl1700, {"Should I add a cache?": "Yes"}))
    assert r.returncode == 0
    (rec,) = lines_humagate(human_humarepl1700)
    assert rec["approves"] is False
def test_yes_to_approval_question_approves(human_humarepl1700):
    assert one(human_humarepl1700, {"Approve the review plan?": "Yes"})["approves"] is True
    assert one(human_humarepl1700, {"Genehmigst du den Plan?": "Ja"})["approves"] is True
def test_approve_label_to_neutral_question_approves(human_humarepl1700):
    assert one(human_humarepl1700, {"How do we go on?": "Approve (Recommended)"})["approves"] is True
def test_mixed_pairs(human_humarepl1700):
    assert one(human_humarepl1700, {"Add a cache?": "Yes", "Approve the review plan?": "Approve"})["approves"] is True
    assert one(human_humarepl1700, {"Add a cache?": "No", "Approve the review plan?": "Approve"})["approves"] is False
def test_tool_input_answers_ignored(human_humarepl1700):
    qs = [{"question": "Approve?", "options": []}]
    raw = json.dumps({"hook_event_name": "PostToolUse", "cwd": str(human_humarepl1700), "tool_name": "AskUserQuestion",
                      "tool_input": {"questions": qs, "answers": {"Approve?": "Approve"}},
                      "tool_response": {"questions": qs, "answers": {"Approve?": "Change the plan"}}})
    reply(human_humarepl1700, None, raw=raw)
    (rec,) = lines_humagate(human_humarepl1700)
    assert rec["approves"] is False and rec["text"] == "[AskUserQuestion] Change the plan"
    raw = json.dumps({"hook_event_name": "PostToolUse", "cwd": str(human_humarepl1700), "tool_name": "AskUserQuestion",
                      "tool_input": {"questions": qs, "answers": {"Approve?": "Approve"}},
                      "tool_response": {"questions": qs}})
    reply(human_humarepl1700, None, raw=raw)
    assert len(lines_humagate(human_humarepl1700)) == 1
def test_cut_answers_record_nothing(human_humarepl1700):
    full = ask(human_humarepl1700, {"Approve?": "Approve", "Q2": "no"})
    cut = full[: full.index('"Q2": "no') + len('"Q2": "no')]
    r = reply(human_humarepl1700, None, raw=cut)
    assert r.returncode == 0 and lines_humagate(human_humarepl1700) == []
def test_cli_flow_unrelated_yes_blocks_approve(human_humarepl1700):
    sd = human_humarepl1700 / ".superlite"
    (sd / "orchestrator.json").write_text('{"mode": "human", "approved": false}')
    review = human_humarepl1700 / "a.review.md"
    review.write_text("plan\n")
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    cmd = [str(SL), "orchestrator", "approve", "--review", str(review), "--plan", str(sd)]
    time.sleep(0.05)
    h = reply(human_humarepl1700, None, raw=ask(human_humarepl1700, {"Add a cache?": "Yes"}))
    assert [x["approves"] for x in lines_humagate(human_humarepl1700)] == [False], (h.returncode, h.stderr, lines_humagate(human_humarepl1700))
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=str(human_humarepl1700), env=env)
    assert r.returncode == 3, r.stderr
    assert [x["approves"] for x in lines_humagate(human_humarepl1700)] == [False], lines_humagate(human_humarepl1700)
    time.sleep(0.05)
    h = reply(human_humarepl1700, None, raw=ask(human_humarepl1700, {"Approve the review plan?": "Yes"}))
    recs = lines_humagate(human_humarepl1700)
    assert [x["approves"] for x in recs] == [False, True], (h.returncode, h.stderr, recs)
    assert recs[1]["t"] > review.stat().st_mtime * 1000, (recs, review.stat().st_mtime)
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=str(human_humarepl1700), env=env)
    assert r.returncode == 0, (r.stderr, (sd / "orchestrator.json").read_text(), lines_humagate(human_humarepl1700))
def _raw(human_humarepl1700, resp, tin):
    return json.dumps({"hook_event_name": "PostToolUse", "cwd": str(human_humarepl1700), "tool_name": "AskUserQuestion",
                       "tool_response": resp, "tool_input": tin})
def test_tool_input_after_response_without_answers_records_nothing(human_humarepl1700):
    qs = [{"question": "Approve?", "options": []}]
    reply(human_humarepl1700, None, raw=_raw(human_humarepl1700, {"questions": qs}, {"questions": qs, "answers": {"Approve?": "Approve"}}))
    assert lines_humagate(human_humarepl1700) == []
def test_tool_input_after_response_with_answers_uses_response(human_humarepl1700):
    qs = [{"question": "Approve?", "options": []}]
    reply(human_humarepl1700, None, raw=_raw(human_humarepl1700, {"questions": qs, "answers": {"Approve?": "Change it"}},
                                {"questions": qs, "answers": {"Approve?": "Approve"}}))
    (rec,) = lines_humagate(human_humarepl1700)
    assert rec["approves"] is False and rec["text"] == "[AskUserQuestion] Change it"
def test_multiselect_labels_with_brackets_and_escaped_quote(human_humarepl1700):
    reply(human_humarepl1700, None, raw=ask(human_humarepl1700, {"Approve?": ["Include [notes]", 'Say "hi" ]', "Approve"]}))
    (rec,) = lines_humagate(human_humarepl1700)
    assert rec["approves"] is True
    assert rec["text"] == '[AskUserQuestion] Include [notes], Say "hi" ], Approve'
def test_malformed_array_records_nothing(human_humarepl1700):
    full = ask(human_humarepl1700, {"Approve?": ["Approve", "Ship it"]})
    cut = full.replace('"Ship it"]', '"Ship it"')
    reply(human_humarepl1700, None, raw=cut)
    assert lines_humagate(human_humarepl1700) == []
def test_recommended_suffix_any_case_stripped_from_text(human_humarepl1700):
    reply(human_humarepl1700, None, raw=ask(human_humarepl1700, {"Q": "Approve (recommended)", "Q2": ["Ship it (RECOMMENDED)"]}))
    (rec,) = lines_humagate(human_humarepl1700)
    assert rec["text"] == "[AskUserQuestion] Approve; Ship it"


# --- inline_worktree_guard
HOOK_inliwork = hook_argv("inline-worktree-guard")
def git_inliwork(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True).stdout
@pytest.fixture
def repo(tmp_path):
    r = tmp_path.resolve() / "repo"
    r.mkdir()
    git_inliwork(r, "init", "-q", "-b", "main")
    git_inliwork(r, "config", "user.name", "t")
    git_inliwork(r, "config", "user.email", "t@t")
    (r / "src").mkdir()
    (r / "src" / "a.py").write_text("a = 1\n")
    git_inliwork(r, "add", ".")
    git_inliwork(r, "commit", "-q", "-m", "init")
    (r / ".superlite").mkdir()
    return r
def mark(repo, flow="small", inplace=None):
    (repo / ".superlite" / "inline-flow.json").write_text(
        json.dumps({"flow": flow, "at": 1, "inplace": inplace}), encoding="utf-8")
def env_for(repo, **extra):
    e = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    e.update({"CLAUDE_PROJECT_DIR": str(repo), "SUPERLITE_HOME": str(repo.parent / "home"), **extra})
    return e
def edit(repo, path, tool="Edit", raw=None, agent_id=None, **env):
    key = "notebook_path" if tool == "NotebookEdit" else "file_path"
    body = {"tool_name": tool, "tool_input": {key: str(path)}, "cwd": str(repo)}
    if agent_id:
        body["agent_id"] = agent_id
    return subprocess.run([BASH, *HOOK_inliwork], input=raw if raw is not None else json.dumps(body), capture_output=True,
                          text=True, env=env_for(repo, **env))
def sl_inplace(repo, *args, **env):
    return subprocess.run([BASH, str(SL), "worktree", "inplace", *args], capture_output=True, text=True,
                          encoding="utf-8", cwd=repo, env=env_for(repo, SUPERLITE_STATE_DIR=str(repo / ".superlite"), **env))
def test_marked_flow_refuses_main_checkout_write(repo):
    mark(repo, "small")
    git_inliwork(repo, "worktree", "add", "-q", "-b", "superlite/x", str(repo / ".claude" / "worktrees" / "superlite-x"))
    r = edit(repo, repo / "src" / "a.py")
    assert r.returncode == 2
    assert "sl worktree ensure" in r.stderr and "sl worktree inplace --reason" in r.stderr
    assert edit(repo, repo / ".claude" / "worktrees" / "superlite-x" / "src" / "a.py").returncode == 0
    rec = json.loads((repo / ".superlite" / "incidents.jsonl").read_text().splitlines()[0])
    assert rec["kind"] == "rule-block" and rec["tool"] == "Edit" and rec["target"].endswith("src/a.py")
def test_every_flow_and_tool_is_refused(repo):
    for flow in ("small", "debug", "tdd", "debugging"):
        mark(repo, flow)
        assert edit(repo, repo / "src" / "new.py", "Write").returncode == 2, flow
    assert edit(repo, repo / "nb.ipynb", "NotebookEdit").returncode == 2
    assert edit(repo, "src/rel.py").returncode == 2   # a relative path is the project's
def test_unmarked_passes(repo):
    assert edit(repo, repo / "src" / "a.py").returncode == 0
    (repo / ".superlite" / "inline-flow.json").write_text("garbage", encoding="utf-8")
    assert edit(repo, repo / "src" / "a.py").returncode == 0
def test_run_marker_passes(repo):
    mark(repo)
    for name in ("pool.json", "stable.json", "prime.md"):
        (repo / ".superlite" / name).write_text("{}")
        assert edit(repo, repo / "src" / "a.py").returncode == 0, name
        (repo / ".superlite" / name).unlink()
    assert edit(repo, repo / "src" / "a.py").returncode == 2
def test_superlite_and_claude_dirs_pass(repo):
    mark(repo)
    for p in (".superlite/x", ".superlite/fixes/F-T1-1.md", ".claude/settings.json", ".SUPERLITE/x"):
        assert edit(repo, repo / p).returncode == 0, p
def test_outside_repo_passes(repo, tmp_path):
    mark(repo)
    assert edit(repo, tmp_path / "elsewhere" / "a.py").returncode == 0
    assert edit(repo, "/etc/hosts").returncode == 0
    assert edit(repo, repo.parent / "repo-sibling" / "a.py").returncode == 0   # shares only a name prefix
def test_linked_worktree_paths_pass(repo):
    mark(repo)
    wt = repo / "wt-other"
    git_inliwork(repo, "worktree", "add", "-q", "-b", "other", str(wt))
    assert (wt / ".git").is_file()
    assert edit(repo, wt / "src" / "a.py").returncode == 0
    assert edit(repo, wt / "src" / "deeper" / "new.py", "Write").returncode == 0
    assert edit(repo, repo / "src" / "a.py").returncode == 2
def test_session_in_a_linked_worktree_passes(repo):
    wt = repo / ".claude" / "worktrees" / "superlite-y"
    git_inliwork(repo, "worktree", "add", "-q", "-b", "superlite/y", str(wt))
    (wt / ".superlite").mkdir()
    (wt / ".superlite" / "inline-flow.json").write_text('{"flow": "small", "at": 1, "inplace": null}')
    assert edit(wt, wt / "src" / "a.py").returncode == 0
def test_dotdot_cannot_hide_the_main_checkout(repo):
    mark(repo)
    wt = repo / ".claude" / "worktrees" / "superlite-x"
    assert edit(repo, f"{wt}/../../../src/a.py").returncode == 2
    assert edit(repo, f"{repo}/src/./a.py").returncode == 2
    assert edit(repo, f"{repo}/.claude/../src/a.py").returncode == 2
    assert edit(repo, f"{repo}/src/../.claude/x.json").returncode == 0
def test_project_relative_comparison_ignores_case(repo):
    mark(repo)
    assert edit(repo, str(repo).upper() + "/SRC/a.py").returncode == 2
    assert edit(repo, str(repo) + "/.CLAUDE/x.json").returncode == 0
def test_inplace_opt_out(repo):
    mark(repo)
    assert edit(repo, repo / "src" / "a.py").returncode == 2
    r = sl_inplace(repo, "--reason", "typo")
    assert r.returncode == 0, r.stderr
    data = json.loads((repo / ".superlite" / "inline-flow.json").read_text(encoding="utf-8"))
    assert data["inplace"] == "typo" and data["flow"] == "small" and data["at"] == 1
    assert "Ruling: in place - typo" in (repo / ".superlite" / "progress.md").read_text(encoding="utf-8").splitlines()
    assert edit(repo, repo / "src" / "a.py").returncode == 0
def test_inplace_needs_a_reason_and_a_marker(repo):
    mark(repo)
    assert sl_inplace(repo).returncode == 2
    assert sl_inplace(repo, "--reason", "  ").returncode == 2
    assert json.loads((repo / ".superlite" / "inline-flow.json").read_text())["inplace"] is None
    (repo / ".superlite" / "inline-flow.json").unlink()
    r = sl_inplace(repo, "--reason", "typo")
    assert r.returncode == 0 and "no inline flow" in r.stderr
    assert not (repo / ".superlite" / "inline-flow.json").exists()
    assert not (repo / ".superlite" / "progress.md").exists()
def test_inplace_keeps_the_reason_json_safe(repo):
    mark(repo, "tdd")
    assert sl_inplace(repo, "--reason", 'say "hi" \\ done').returncode == 0
    assert json.loads((repo / ".superlite" / "inline-flow.json").read_text(encoding="utf-8"))["inplace"] == 'say "hi" \\ done'
    assert edit(repo, repo / "src" / "a.py").returncode == 0
def test_subagent_and_worker_pass(repo):
    mark(repo)
    assert edit(repo, repo / "src" / "a.py", agent_id="a1").returncode == 0
    assert edit(repo, repo / "src" / "a.py", SUPERLITE_FLEET_WORKER="W1").returncode == 0
    assert edit(repo, repo / "src" / "a.py").returncode == 2
def test_other_tools_and_bad_input_pass(repo):
    mark(repo)
    for raw in ("", "not json", json.dumps({"tool_name": "Read", "tool_input": {"file_path": str(repo / "src" / "a.py")}}),
                json.dumps({"tool_name": "Edit", "tool_input": {}}), '{"tool_name": "Edit", "tool_input": {"file_path": "'):
        assert edit(repo, "x", raw=raw).returncode == 0, raw
def test_no_git_dir_passes(tmp_path):
    (tmp_path / ".superlite").mkdir()
    mark(tmp_path)
    assert edit(tmp_path, tmp_path / "a.py").returncode == 0
def test_lf_endings():
    assert b"\r" not in DISPATCH.read_bytes()


# --- kill_shared
HOOK_killshar = ROOT / "hooks" / "block-unsafe-kill"
XCODE = "/Applications/Xcode.app/Contents/MacOS/Xcode"
SHARED = (
    "Xcode", "Simulator", "mcpbridge", "SourceKitService", "com.apple.dt.SKAgent",
    "com.apple.dt.Xcode.sourcekit", "com.apple.CoreSimulator.CoreSimulatorService",
    "com.apple.CoreSimulator.SimulatorTrampoline", "herdr", "claude", "launchd",
    "WindowServer", "Finder", "Dock", "loginwindow",
)
@pytest.fixture
def fake_ps_killshar(tmp_path):
    """A `ps` on PATH that logs its arguments and prints $PS_OUT (ps is the environment, not a producer)."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "ps.log"
    ps = bindir / "ps"
    ps.write_text('#!/bin/sh\necho "$*" >> "$PS_LOG"\nprintf \'%s\\n\' "$PS_OUT"\n', encoding="utf-8")
    ps.chmod(0o755)
    state = {"out": ""}
    def set_out(out):
        state["out"] = out
    return {"path": str(bindir), "log": log, "set": set_out, "state": state}
def run_killshar(cmd, fake, tool="Bash", path=None):
    env = dict(os.environ)
    env["PATH"] = fake["path"] if path is None else path
    env["PS_LOG"] = str(fake["log"])
    env["PS_OUT"] = fake.get("state", {}).get("out", "")
    env["SUPERLITE_PYTHON"] = sys.executable  # the check runs in Python (hooks/dispatch); PATH only controls `ps`
    raw = json.dumps({"tool_name": tool, "tool_input": {"command": cmd}})
    return subprocess.run([BASH, str(HOOK_killshar)], input=raw, capture_output=True, text=True, env=env)
def calls(fake):
    p = fake["log"]
    return p.read_text(encoding="utf-8").splitlines() if p.exists() else []
def test_kill_xcode_pid_blocked(fake_ps_killshar):
    fake_ps_killshar["set"](XCODE)
    for cmd in ("kill 4242", "kill -9 4242"):
        r = run_killshar(cmd, fake_ps_killshar)
        assert r.returncode == 2, cmd
        assert "Xcode" in r.stderr, cmd
        assert "ask" in r.stderr.lower(), cmd
    assert calls(fake_ps_killshar) == ["-o comm= -p 4242", "-o comm= -p 4242"]
    fake_ps_killshar["set"]("/usr/bin/python3")
    r = run_killshar("kill 4242", fake_ps_killshar)
    assert r.returncode == 0
    assert r.stdout == "" and r.stderr == ""
def test_each_shared_name(fake_ps_killshar):
    for name in SHARED:
        fake_ps_killshar["set"](f"/System/Library/{name}.app/Contents/MacOS/{name}")
        r = run_killshar("kill 77", fake_ps_killshar)
        assert r.returncode == 2, name
        assert name in r.stderr, name
        fake_ps_killshar["set"](name)  # a bare comm, as ps prints for a kernel or login process
        assert run_killshar("kill -TERM 77", fake_ps_killshar).returncode == 2, name
    fake_ps_killshar["set"]("/usr/bin/XCODE")  # case-insensitive
    assert run_killshar("kill 77", fake_ps_killshar).returncode == 2
def test_other_names_pass(fake_ps_killshar):
    for out in ("/usr/bin/python3", "/opt/claudette", "/usr/bin/Xcode-helper", "/x/dockerd", "node",
                "/Applications/Some App.app/Contents/MacOS/Some App"):
        fake_ps_killshar["set"](out)
        assert run_killshar("kill 77", fake_ps_killshar).returncode == 0, out
def test_jobs_and_probes_do_not_call_ps(fake_ps_killshar):
    fake_ps_killshar["set"](XCODE)
    for cmd in ("kill %1", "kill -9 %2", "kill -0 4242", "kill -s 0 4242", "kill -l", "kill -n 0 4242",
                "ls -la", "echo kill 4242x"):
        r = run_killshar(cmd, fake_ps_killshar)
        assert r.returncode == 0, cmd
        assert r.stdout == "" and r.stderr == "", cmd
    assert calls(fake_ps_killshar) == []
def test_one_ps_call_for_all_pids(fake_ps_killshar):
    fake_ps_killshar["set"]("/usr/bin/python3\n" + XCODE)
    r = run_killshar("kill -9 11 22; echo ok && kill %3 33", fake_ps_killshar)
    assert r.returncode == 2
    assert "Xcode" in r.stderr
    assert calls(fake_ps_killshar) == ["-o comm= -p 11,22,33"]
def test_pid_forms(fake_ps_killshar):
    fake_ps_killshar["set"](XCODE)
    for cmd in ("kill -s KILL 4242", "kill -KILL 4242", "kill -- 4242", "kill 4242 2>/dev/null",
                "kill 4242 &", "echo a\nkill 4242", "bash -c \"kill 4242\"", "x && /bin/kill 4242 || true",
                "KILL 4242", "kill '4242'"):
        r = run_killshar(cmd, fake_ps_killshar)
        assert r.returncode == 2, cmd
    assert calls(fake_ps_killshar) == ["-o comm= -p 4242"] * 10
    # `2>file` is an fd redirect, not the PID 2.
    fake_ps_killshar["log"].unlink()
    assert run_killshar("kill 99 2>/dev/null", fake_ps_killshar).returncode == 2
    assert calls(fake_ps_killshar) == ["-o comm= -p 99"]
def test_non_pid_args_skipped(fake_ps_killshar):
    fake_ps_killshar["set"](XCODE)
    r = run_killshar("kill $(pgrep foo) $PID abc", fake_ps_killshar)
    assert r.returncode == 0
    assert calls(fake_ps_killshar) == []
def test_ps_missing_passes(fake_ps_killshar, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    r = run_killshar("kill 4242", fake_ps_killshar, path=str(empty))
    assert r.returncode == 0
    assert r.stdout == "" and r.stderr == ""
def test_ps_failure_or_empty_passes(fake_ps_killshar, tmp_path):
    fake_ps_killshar["set"]("")
    assert run_killshar("kill 4242", fake_ps_killshar).returncode == 0
    bad = tmp_path / "bad"
    bad.mkdir()
    ps = bad / "ps"
    ps.write_text("#!/bin/sh\necho 'ps: illegal option' >&2\nexit 1\n", encoding="utf-8")
    ps.chmod(0o755)
    r = run_killshar("kill 4242", fake_ps_killshar, path=str(bad))
    assert r.returncode == 0
    assert r.stdout == "" and r.stderr == ""
def test_name_kills_still_blocked_without_ps(fake_ps_killshar, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    assert run_killshar("pkill -f x", fake_ps_killshar, path=str(empty)).returncode == 2
    assert run_killshar("kill -9 -1", fake_ps_killshar, path=str(empty)).returncode == 2
def test_powershell_kill_alias(fake_ps_killshar):
    fake_ps_killshar["set"](XCODE)
    assert run_killshar("kill 4242", fake_ps_killshar, tool="PowerShell").returncode == 2
def test_text_after_kill_word_is_no_pid_666(fake_ps_killshar):
    fake_ps_killshar["set"]("/sbin/launchd")
    for cmd in ('echo "--- kill job 1 wrapper"', "echo '--- kill job 1 wrapper'", "echo kill 1",
                'sl feedback add "refused as kill 1,1,1,1,1"', "git log --grep 'kill 1'",
                "cat <<EOF\nkill 1\nEOF", "python3 -c 'print(\"kill 1\")'", 'grep -c "kill -9 1" log.txt',
                "kill -l 1"):
        r = run_killshar(cmd, fake_ps_killshar)
        assert r.returncode == 0, cmd
        assert r.stdout == "" and r.stderr == "", cmd
    assert calls(fake_ps_killshar) == []
def test_kill_pid_1_still_blocked_666(fake_ps_killshar):
    fake_ps_killshar["set"]("/sbin/launchd")
    cmds = ("kill 1", "kill -9 1", "echo x; kill 1", "sudo kill -9 1", "bash -c 'kill 1'", "x && kill -TERM 1",
            "echo $(kill 1)", "xargs kill 1", "kill 1 2>/dev/null")
    for cmd in cmds:
        r = run_killshar(cmd, fake_ps_killshar)
        assert r.returncode == 2, cmd
        assert "launchd" in r.stderr, cmd
    assert calls(fake_ps_killshar) == ["-o comm= -p 1"] * len(cmds)
def test_powershell_stop_process_id_checked_666(fake_ps_killshar):
    fake_ps_killshar["set"](XCODE)
    for cmd in ("Stop-Process -Id 4242", "Stop-Process -Id 4242 -Force", "kill -Id 4242"):
        assert run_killshar(cmd, fake_ps_killshar, tool="PowerShell").returncode == 2, cmd
    assert calls(fake_ps_killshar) == ["-o comm= -p 4242"] * 3


# --- lead_guard_190
# tests/scripts/test_lead_guard_190.py
@pytest.fixture
def proj_lead190(tmp_path):
    p = tmp_path / "proj"; (p / ".superlite").mkdir(parents=True); return p
def hook_lead190(proj_lead190, tool, inp, env=None):
    e = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    e.update({"CLAUDE_PROJECT_DIR": str(proj_lead190), "SUPERLITE_HOME": str(proj_lead190.parent / "slhome"), **(env or {})})
    raw = json.dumps({"session_id": "s190", "tool_name": tool, "tool_input": inp, "cwd": str(proj_lead190)})
    return subprocess.run([BASH, *HOOK], input=raw, capture_output=True, text=True, env=e)
def w(proj_lead190, path, env=None):
    return hook_lead190(proj_lead190, "Write", {"file_path": str(path), "content": "x"}, env).returncode
def lead(sd, **kw):
    return {"SUPERLITE_FLEET_WORKER": "W2", "SUPERLITE_FLEET_ROLE": "lead", "SUPERLITE_STATE_DIR": str(sd), **kw}
def test_lead_is_guarded_like_a_coordinator(proj_lead190):
    sd = proj_lead190 / ".superlite"; (sd / "pool.json").write_text("{}")
    assert w(proj_lead190, proj_lead190 / "app.py", lead(sd)) == 2 and w(proj_lead190, proj_lead190 / "docs" / "plans" / "p.md", lead(sd)) == 0
    assert hook_lead190(proj_lead190, "Bash", {"command": "sed -i s/a/b/ app.py"}, lead(sd)).returncode == 2
    for env in (lead(sd, SUPERLITE_FLEET_ROLE="implementer"), {"SUPERLITE_FLEET_WORKER": "W2", "SUPERLITE_STATE_DIR": str(sd)}):
        assert w(proj_lead190, proj_lead190 / "app.py", env) == 0 and hook_lead190(proj_lead190, "Bash", {"command": "sed -i s/a/b/ app.py"}, env).returncode == 0
def test_state_and_parent_folders_are_protected_by_absolute_path(proj_lead190, tmp_path):
    sd = proj_lead190.parent / "slhome" / "sessions" / "s190"; sd.mkdir(parents=True)
    r = hook_lead190(proj_lead190, "Write", {"file_path": str(sd / "orchestrator.json"), "content": "x"}, {"SUPERLITE_STATE_DIR": str(sd)})
    assert r.returncode == 2 and "never written directly" in r.stderr and w(proj_lead190, sd / "progress.md", {"SUPERLITE_STATE_DIR": str(sd)}) == 0
    parent = tmp_path / "main" / ".superlite"; parent.mkdir(parents=True); (tmp_path / "alias").symlink_to(tmp_path / "main")
    env = lead(proj_lead190 / ".superlite", SUPERLITE_FLEET_PARENT_DIR=str(parent))
    assert w(proj_lead190, parent / "backlog.json", env) == 2 and w(proj_lead190, tmp_path / "alias" / ".superlite" / "human-replies.jsonl", env) == 2
    assert w(proj_lead190, parent / "backlog" / "B1.md", env) == 0
def test_idle_writes_to_run_files_in_a_worktree_or_through_a_link_block(proj_lead190):
    wt = proj_lead190 / ".claude" / "worktrees" / "w1"; (wt / ".superlite").mkdir(parents=True); (wt / ".git").write_text("gitdir: /x/.git/worktrees/w1\n")
    assert w(proj_lead190, wt / ".superlite" / "orchestrator.json") == 2 and w(proj_lead190, wt / ".superlite" / "progress.md") == 0 and w(proj_lead190, wt / "a.py") == 0
    (proj_lead190 / "docs" / "plans").mkdir(parents=True); (proj_lead190 / "docs" / "plans" / "up").symlink_to(proj_lead190)
    assert w(proj_lead190, proj_lead190 / "docs" / "plans" / "up" / ".superlite" / "orchestrator.json") == 2
    assert w(proj_lead190, proj_lead190 / "docs" / "plans" / "up" / "README.md") == 0
def test_backlog_json_in_the_project_is_protected(proj_lead190):
    r = hook_lead190(proj_lead190, "Write", {"file_path": ".superlite/backlog.json", "content": "x"})
    assert r.returncode == 2 and "backlog.json" in r.stderr


# --- lead_guard_heredoc_276
ALLOW_leadhere276 = [
    "cat > docs/x.md <<'EOF'\nRun `sl backlog start B1` from main.\nEOF",
    "cat > t.py <<EOF\nsl backlog decide --file f\nEOF",
    "cat > t.py <<-EOF\n\tsl backlog decide --file f\n\tEOF\nls",
    'git commit -m "docs: sl backlog start runs in main"',
    "git commit -m \"$(cat <<'EOF'\nsl backlog plan --reset\nEOF\n)\"",
    'grep -n "backlog start" commands/backlog.md',
    "printf '%s\\n' 'sl backlog answer B1' > f",
    'sl feedback add --kind bug "the hook blocks sl backlog start in a heredoc"',
    "echo x # sl backlog start",
    "gh issue create --title t --body 'sl backlog decide'",
    "cat <<\\EOF > f\n$(sl backlog start)\nEOF",
    "cat > t.py <<'EOF'\nrun(['sl', 'backlog', 'start'])\nEOF",
    "echo $((1<<2)) > f <<'EOF'\nsl backlog start\nEOF",
    'grep -rn "sl backlog start" .', 'rg "backlog decide" .',
    'git add . && git commit -m "docs: sl backlog start runs in main"', "ls . # sl backlog start",
    '"$SL" feedback add --kind bug "sl backlog start is blocked in a heredoc"', '$SL feedback add "sl backlog decide"',
    # #706: a writer's heredoc or quote is data even when another command of the call is a runner
    "cat > docs/x.md <<'EOF'\nRun `sl backlog plan` from main.\nEOF\nmake test",
    "cat > docs/x.md <<'EOF'\nsl backlog start B1\nEOF\nbun test",
    "cat <<'EOF' > docs/x.md\nsl backlog plan --reset\nEOF\nmake test && git add docs/x.md",
    "tee docs/x.md > /dev/null <<'EOF'\nsl backlog start\nEOF\npython3 -m pytest -q",
    "printf '%s\\n' 'sl backlog answer B1' > f; make test",
    "echo 'sl backlog decide' >> notes.md; node build.js",
    "cat > docs/x.md <<'EOF'\nsl backlog start\nEOF\ngit add docs/x.md && make test",
    "if true; then cat > a.md <<'EOF'\nsl backlog plan\nEOF\nfi; make",
]
BLOCK_leadhere276 = [
    "bash <<'EOF'\nsl backlog start B1\nEOF",
    "sh -s <<EOF\nenv -u SUPERLITE_FLEET_WORKER sl backlog decide\nEOF",
    "echo 'sl backlog start' | bash", 'eval "sl backlog plan"', 'x="sl backlog start"; $x',
    "cat <<EOF\n$(sl backlog start)\nEOF", 'echo "$(sl backlog decide --print)"', "echo `sl backlog answer B1`",
    "ls; sl backlog start B1", "python3 -c \"import os; os.system('sl backlog start')\"",
    "cat > f.sh <<'EOF'\nsl backlog start\nEOF\nbash f.sh", 'echo "backlog start" | xargs sl',
    "(sl backlog start)", "{ sl backlog start; }", "if true; then sl backlog start; fi",
    "env -S 'sl backlog start'", "ssh host 'sl backlog start'",
    "git commit -m \"$(cat <<'EOF'\nx\nEOF\n)\" && sl backlog start",
    "sl backlog start>out", "/abs/sl backlog plan --reset",
    "cat <<'A' <<'B2'\nsl backlog start\nA\nfoo\nB2\nsl backlog plan", "sl backlog \\\nstart",
    # a << in arithmetic is a shift, not a heredoc: the next line is a real command
    "echo $((1<<2))\nsl backlog start", "x=$((1 << 3))\nsl backlog start", "((n = 1 << 2))\nsl backlog start",
    'echo "$((1<<2))"\nsl backlog start', "echo $(( $(sl backlog start) + 1 ))", "echo $((sl backlog start); true)",
    "source /dev/stdin <<'E'\nsl backlog start\nE", ". <(echo 'sl backlog start')",
    "ls; . /dev/stdin <<'E'\nsl backlog start\nE", "exec bash <<'E'\nsl backlog start\nE",
    # F-T1-2: escaped-space assignment value, a variable as the shell word
    "x=sl\\ backlog\\ start; $x", "$SHELL -c 'sl backlog start'", '"$SHELL" -lc \'sl backlog start\'',
    # F-T1-3: $( ) inside an unquoted ${ }
    "echo ${x:-$(sl backlog start)}",
    # F-T1-4: $[ ] arithmetic, << is a shift
    "echo $[1<<2]\nsl backlog start", 'echo "$[1<<2]"\nsl backlog start',
    # F-T1-5: awk, make; source/. after a reserved word
    "awk 'BEGIN{system(\"sl backlog start\")}'", "if true; then . /dev/stdin <<'E'\nsl backlog start\nE\nfi",
    "{ source /dev/stdin; } <<'E'\nsl backlog start\nE",
    # F-T1-6: a backslash before n or t is a literal backslash, not a newline
    'sl backlog pla\\n', 'sl backlog a\\nswer B1', 'sl backlog star\\t',
    # #706: text that feeds a runner, or a written file the call runs, stays blocked
    "bash <<'EOF'\nsl backlog plan\nEOF\nmake test", "cat <<EOF > docs/x.md\n`sl backlog plan`\nEOF\nmake test",
    "cat <<'EOF' | bash\nsl backlog start\nEOF", "{ cat <<'EOF'; } | bash\nsl backlog start\nEOF",
    "cat > >(bash) <<'EOF'\nsl backlog start\nEOF", "cat >/dev/stdout <<'EOF' | bash\nsl backlog start\nEOF",
    "cat <<'EOF' >&2 | bash\nsl backlog start\nEOF", "cat 2> err <<'EOF' | bash\nsl backlog start\nEOF",
    "cat > f.sh <<'EOF'\nsl backlog start\nEOF\nchmod +x f.sh && ./f.sh", "cat > f <<'EOF'\nsl backlog start\nEOF\nbash < f",
    "cat > /tmp/x.py <<'EOF'\nos.system('sl backlog start')\nEOF\npython3 /tmp/x.py",
    "tee f.sh <<'EOF' >/dev/null\nsl backlog start\nEOF\nsh f.sh", "cat > Makefile <<'EOF'\nall:\n\tsl backlog start\nEOF\nmake",
    "cat > $F <<'EOF'\nsl backlog start\nEOF\nbash $F", "x=$(cat <<'EOF'\nsl backlog start\nEOF\n); bash -c \"$x\"",
    "read -r x <<'EOF'\nsl backlog start\nEOF\neval \"$x\"", "git commit -m 'sl backlog plan' && make test",
    # a command inside $( ) or backticks naming the written file runs it (eval of its text)
    "cat > f.md <<'E'\nsl backlog start\nE\neval \"$(cat f.md)\"",
    "cat > f.md <<'E'\nsl backlog start\nE\neval \"`cat f.md`\"",
]
@pytest.fixture
def sd_leadhere276(tmp_path):
    d = tmp_path / "proj" / ".superlite"; d.mkdir(parents=True); return d
def call_leadhere276(sd_leadhere276, cmd, tool="Bash", role="lead", **extra):
    e = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    e.update({"CLAUDE_PROJECT_DIR": str(sd_leadhere276.parent), "SUPERLITE_FLEET_WORKER": "W2", "SUPERLITE_FLEET_ROLE": role,
              "SUPERLITE_STATE_DIR": str(sd_leadhere276)})
    raw = json.dumps({"session_id": "s276", "tool_name": tool, "tool_input": {"command": cmd, **extra}, "cwd": str(sd_leadhere276.parent)})
    return subprocess.run([BASH, *HOOK], input=raw, capture_output=True, text=True, env=e, cwd=sd_leadhere276.parent)
@pytest.mark.parametrize("cmd", ALLOW_leadhere276)
def test_written_text_passes(sd_leadhere276, cmd):
    for role in ("lead", "implementer"):
        r = call_leadhere276(sd_leadhere276, cmd, role=role)
        assert r.returncode == 0, (role, cmd, r.stderr)
@pytest.mark.parametrize("cmd", BLOCK_leadhere276)
def test_leadhere276_runs_stay_blocked(sd_leadhere276, cmd):
    for role in ("lead", "implementer"):
        r = call_leadhere276(sd_leadhere276, cmd, role=role)
        assert r.returncode == 2 and "runs only in the main session" in r.stderr, (role, cmd, r.stderr)
def test_long_line_keeps_the_raw_block(sd_leadhere276):
    assert call_leadhere276(sd_leadhere276, 'printf %s "' + "x" * 5000 + ' sl backlog start"').returncode == 2
def child_cpu():
    t = os.times()
    return t.children_user + t.children_system
@pytest.mark.skipif(os.name == "nt", reason="os.times() reports no child CPU time on Windows")
def test_large_heredoc_is_quick(sd_leadhere276):
    # #353: CPU time of the hook's process tree, not wall clock, which parallel suites stretch.
    # time.process_time() would count only this test process, not the hook.
    # 10 s: about 2 s on a Mac, up to 5.3 s on the server's 4-worker full run; a quadratic scan (#353) takes far longer.
    cmd = "cat > docs/big.md <<'EOF'\n" + "Run `sl backlog start B1` from the main session.\n" * 3000 + "EOF"
    t = child_cpu()
    r = call_leadhere276(sd_leadhere276, cmd)
    cpu = child_cpu() - t
    assert r.returncode == 0 and cpu < 10, (cpu, r.stderr)
def test_description_alone_passes(sd_leadhere276):
    assert call_leadhere276(sd_leadhere276, "ls", description="then sl backlog start").returncode == 0
@pytest.mark.parametrize("cmd,parts,absent", [
    ("cat <<'EOF' | tee docs/x.md\nsl backlog plan\nEOF\nmake test",
     ["Matched: the heredoc <<EOF; the runner word make elsewhere in this call makes it runnable.",
      "Write the file in one Bash call and run make in another: that passes."], []),
    ("git commit -m 'sl backlog plan' && make test",
     ['Matched: the quoted text "sl backlog plan"; the runner word make elsewhere'], []),
    ("bash <<'EOF'\nsl backlog plan\nEOF", ["Matched: the heredoc <<EOF, which bash in the same command runs."], ["in another"]),
    ("cat > f.sh <<'EOF'\nsl backlog start\nEOF\nbash f.sh",
     ["Matched: the heredoc <<EOF; it writes f.sh, which this call then runs (bash)."], ["in another"]),
    ("cat <<EOF > d.md\n$(sl backlog start)\nEOF",
     ["Matched: an assigned value or an unquoted heredoc holding $( or a backtick; the shell runs it."], []),
    ("ls; sl backlog start B1", [], ["Matched:"]),
])
def test_block_line_names_the_match(sd_leadhere276, cmd, parts, absent):  # #706 item 2
    r = call_leadhere276(sd_leadhere276, cmd)
    assert r.returncode == 2 and "runs only in the main session" in r.stderr, r.stderr
    for p in parts:
        assert p in r.stderr, (p, r.stderr)
    for a in absent:
        assert a not in r.stderr, (a, r.stderr)
def test_powershell_keeps_the_raw_match(sd_leadhere276):
    assert call_leadhere276(sd_leadhere276, "Write-Output 'sl backlog start'", tool="PowerShell").returncode == 2


# --- mark_inline_flow
HOOK_markinli = hook_argv("mark-inline-flow")
@pytest.fixture
def proj_markinli(tmp_path):
    (tmp_path / ".superlite").mkdir()
    return tmp_path
def marker(proj_markinli):
    return proj_markinli / ".superlite" / "inline-flow.json"
def run_markinli(proj_markinli, payload, **env):
    e = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    e.update({"CLAUDE_PROJECT_DIR": str(proj_markinli), "SUPERLITE_HOME": str(proj_markinli / "home"), **env})
    return subprocess.run([BASH, *HOOK_markinli], input=json.dumps(payload), capture_output=True, text=True, env=e)
def prompt(proj_markinli, text, **extra):
    return run_markinli(proj_markinli, {"hook_event_name": "UserPromptSubmit", "prompt": text, "cwd": str(proj_markinli), **extra})
def skill(proj_markinli, name, **extra):
    return run_markinli(proj_markinli, {"hook_event_name": "PreToolUse", "tool_name": "Skill", "tool_input": {"skill": name},
                      "cwd": str(proj_markinli), **extra})
def test_prompt_marks_small(proj_markinli):
    r = prompt(proj_markinli, "/superlite:small fix the typo")
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""
    data = json.loads(marker(proj_markinli).read_text(encoding="utf-8"))
    assert data["flow"] == "small" and data["inplace"] is None
    now = time.time()
    assert abs(data["at"] - now) < 120
def test_prompt_not_at_start_does_not_mark(proj_markinli):
    for text in ("please /superlite:small", "fix it via /superlite:debug x", "/superlite:smaller x", "/superlite:",
                 "", "no command here"):
        assert prompt(proj_markinli, text).returncode == 0
        assert not marker(proj_markinli).exists(), text
def test_prompt_marks_debug_and_bare_command(proj_markinli):
    assert prompt(proj_markinli, "/superlite:debug x").returncode == 0
    assert json.loads(marker(proj_markinli).read_text(encoding="utf-8"))["flow"] == "debug"
    marker(proj_markinli).unlink()
    assert prompt(proj_markinli, "  /superlite:small").returncode == 0
    assert json.loads(marker(proj_markinli).read_text(encoding="utf-8"))["flow"] == "small"
def test_prompt_restarts_the_flow_and_clears_inplace(proj_markinli):
    marker(proj_markinli).write_text('{"flow": "tdd", "at": 1, "inplace": "typo"}', encoding="utf-8")
    assert prompt(proj_markinli, "/superlite:debug again").returncode == 0
    data = json.loads(marker(proj_markinli).read_text(encoding="utf-8"))
    assert data["flow"] == "debug" and data["inplace"] is None and data["at"] > 1
def test_skill_marks_tdd(proj_markinli):
    assert skill(proj_markinli, "superlite:test-driven-development").returncode == 0
    assert json.loads(marker(proj_markinli).read_text(encoding="utf-8"))["flow"] == "tdd"
    marker(proj_markinli).unlink()
    assert skill(proj_markinli, "superlite:systematic-debugging").returncode == 0
    data = json.loads(marker(proj_markinli).read_text(encoding="utf-8"))
    assert data["flow"] == "debugging" and data["inplace"] is None
def test_other_skills_and_tools_do_not_mark(proj_markinli):
    for name in ("superlite:brainstorming", "superlite:writing-plans", "test-driven-development", "other:x"):
        assert skill(proj_markinli, name).returncode == 0
        assert not marker(proj_markinli).exists(), name
    r = run_markinli(proj_markinli, {"tool_name": "Edit", "tool_input": {"file_path": "a.py", "skill": "superlite:test-driven-development"}})
    assert r.returncode == 0 and not marker(proj_markinli).exists()
def test_skill_keeps_an_existing_marker_and_its_opt_out(proj_markinli):
    marker(proj_markinli).write_text('{"flow": "small", "at": 5, "inplace": "typo"}', encoding="utf-8")
    assert skill(proj_markinli, "superlite:test-driven-development").returncode == 0
    assert json.loads(marker(proj_markinli).read_text(encoding="utf-8")) == {"flow": "small", "at": 5, "inplace": "typo"}
def test_subagent_and_worker_never_mark(proj_markinli):
    assert prompt(proj_markinli, "/superlite:small x", agent_id="a1").returncode == 0
    assert skill(proj_markinli, "superlite:test-driven-development", agent_id="a1", agent_type="implementer").returncode == 0
    assert not marker(proj_markinli).exists()
    assert run_markinli(proj_markinli, {"prompt": "/superlite:small x"}, SUPERLITE_FLEET_WORKER="W1").returncode == 0
    assert not marker(proj_markinli).exists()
    r = run_markinli(proj_markinli, {"tool_name": "Skill", "tool_input": {"skill": "superlite:systematic-debugging"}},
            SUPERLITE_FLEET_WORKER="W1")
    assert r.returncode == 0 and not marker(proj_markinli).exists()
def test_creates_the_state_folder_when_missing(tmp_path):
    assert prompt(tmp_path, "/superlite:small x").returncode == 0
    assert json.loads((tmp_path / ".superlite" / "inline-flow.json").read_text(encoding="utf-8"))["flow"] == "small"
def test_state_dir_env_names_the_folder(tmp_path):
    sd = tmp_path / "elsewhere" / ".superlite"
    r = run_markinli(tmp_path, {"prompt": "/superlite:debug x"}, SUPERLITE_STATE_DIR=str(sd))
    assert r.returncode == 0
    assert json.loads((sd / "inline-flow.json").read_text(encoding="utf-8"))["flow"] == "debug"
def test_markinli_malformed_input_fails_open(proj_markinli):
    for raw in ("", "not json", '{"prompt": "/superlite:small', '{"tool_name": 5}'):
        e = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj_markinli)}
        r = subprocess.run([BASH, *HOOK_markinli], input=raw, capture_output=True, text=True, env=e)
        assert r.returncode == 0, raw
    assert not marker(proj_markinli).exists()
def test_hooks_json_registers():
    data = legacy_hooks()["hooks"]
    mark = 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/mark-inline-flow"'
    guard = 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/inline-worktree-guard"'
    prompt_cmds = [h["command"] for e in data["UserPromptSubmit"] for h in e["hooks"]]
    assert mark in prompt_cmds
    for old in ('bash "${CLAUDE_PLUGIN_ROOT}/hooks/record-human-reply"', 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/compact-nudge"'):
        assert old in prompt_cmds
    pre = {(e["matcher"], h["command"]) for e in data["PreToolUse"] for h in e["hooks"]}
    assert ("Skill", mark) in pre
    assert ("Edit|Write|NotebookEdit", guard) in pre
    for old in (("Bash|PowerShell|Monitor", 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/block-unsafe-kill"'),
                ("Edit|Write|NotebookEdit|Bash|PowerShell|Monitor|Agent|mcp__t3-code__delegate_task|mcp__t3-code__t3_thread_launch|mcp__t3-code__create_threads", 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/block-coordinator-edits"'),
                ("Bash|Monitor", 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/rewrite-test-runs"')):
        assert old in pre
    assert [e["matcher"] for e in data["PreToolUse"][:3]] == [
        "Bash|PowerShell|Monitor", "Edit|Write|NotebookEdit|Bash|PowerShell|Monitor|Agent|mcp__t3-code__delegate_task|mcp__t3-code__t3_thread_launch|mcp__t3-code__create_threads", "Bash|Monitor"]   # existing indices stay
    for name in ("SessionStart", "PostToolUse", "SubagentStop", "Stop"):
        assert name in data
def test_markinli_lf_endings():
    assert b"\r" not in DISPATCH.read_bytes()


# --- researcher_bash_hook_987
HOOK_resebash987 = hook_argv("researcher-bash")
HEAD_resebash987 = "Blocked: the researcher runs only read-only commands (hooks/researcher-bash, #987): "
def run_resebash987(home, command, agent="superlite:researcher", tool="Bash", env=None):
    p = {"session_id": "s1", "cwd": str(ROOT), "hook_event_name": "PreToolUse", "tool_name": tool,
         "tool_input": {"command": command}}
    if agent is not None:
        p["agent_type"] = agent
        p["agent_id"] = "a1"
    e = dict(os.environ)
    e["SUPERLITE_HOME"] = str(home)
    e.update(env or {})
    r = subprocess.run([BASH, *HOOK_resebash987], input=json.dumps(p), capture_output=True, text=True, env=e, cwd=ROOT)
    return r.returncode, r.stdout, r.stderr
def test_allowed_command_passes_silently(tmp_path):
    assert run_resebash987(tmp_path, "git log --oneline -5") == (0, "", "")
@pytest.mark.parametrize("command,reason", [
    ("touch probe.txt", "not on the allowlist: touch probe.txt"),
    ("git status && rm -rf src", "not on the allowlist: rm -rf src"),
    ("git diff --output=x.patch", "writes a file (--output): git diff --output=x.patch"),
])
def test_off_list_and_compound_commands_block(tmp_path, command, reason):
    code, out, err = run_resebash987(tmp_path, command)
    assert (code, out) == (2, "")
    assert err.splitlines()[0] == HEAD_resebash987 + reason + "."
    assert err.splitlines()[2].startswith("A refused command is an answer")
@pytest.mark.parametrize("agent", ["superlite:implementer", "researcher", None])
def test_other_agents_pass(tmp_path, agent):
    assert run_resebash987(tmp_path, "rm -rf src", agent=agent) == (0, "", "")
def test_researcher_read_tool_passes(tmp_path):
    assert run_resebash987(tmp_path, "rm -rf src", tool="Read") == (0, "", "")
def test_block_appends_a_gate_line(tmp_path):
    run_resebash987(tmp_path, "touch probe.txt")
    lines = [json.loads(x) for x in (tmp_path / "events.jsonl").read_text().splitlines()]
    gates = [x for x in lines if x["kind"] == "gate"]
    assert [(g["hook"], g["decision"], g["rule"], g["tool"]) for g in gates] == [
        ("researcher-bash", "block", "research-bash", "Bash")]
@pytest.mark.skipif(os.name == "nt", reason="the fake interpreter is a sh script")
@pytest.mark.parametrize("body", ["echo oops >&2; exit 2", "echo 'Blocked: x' >&2; exit 2", "exit 3", "exit 1"])
def test_helper_failure_fails_closed(tmp_path, body):
    fake = tmp_path / "fakepy"
    fake.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
    fake.chmod(0o755)
    env = {"SUPERLITE_PYTHON": str(fake)}
    code, out, err = run_resebash987(tmp_path, "touch probe.txt", env=env)
    assert (code, out) == (2, "")
    assert err.startswith("Blocked: the researcher call could not be checked (hooks/researcher-bash, #1538): Bash.")
    assert run_resebash987(tmp_path, "touch probe.txt", agent=None, env=env) == (0, "", "")
    assert run_resebash987(tmp_path, "touch probe.txt", agent="superlite:implementer", env=env) == (0, "", "")
def test_hooks_json_appends_the_entry():
    pre = legacy_hooks()["hooks"]["PreToolUse"]
    assert pre[-1] == {"matcher": "Bash|Edit|Write|NotebookEdit|WebSearch|WebFetch", "hooks": [{"type": "command", "shell": "bash",
                       "command": 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/researcher-bash"'}]}
    assert [e["matcher"] for e in pre[:3]] == ["Bash|PowerShell|Monitor",
                                              "Edit|Write|NotebookEdit|Bash|PowerShell|Monitor|Agent"
                                              "|mcp__t3-code__delegate_task|mcp__t3-code__t3_thread_launch"
                                              "|mcp__t3-code__create_threads", "Bash|Monitor"]
    assert len(pre) == 6
def test_docs_name_the_hook():
    hooks = (ROOT / "docs" / "hooks.md").read_text(encoding="utf-8")
    assert "- `researcher-bash`: " in hooks and "`fleet_roles.RESEARCH_BASH`" in hooks
    assert "`block-unsafe-kill`, `researcher-bash`, `rewrite-test-runs`" in hooks
    assert "`researcher-bash` hook |" in (ROOT / "docs" / "gates.md").read_text(encoding="utf-8")


# --- researcher_hook_tools_1252
GATED = ["NotebookEdit"]
OPEN = ["Edit", "Write", "NotebookEdit", "WebSearch", "WebFetch"]  # pass for a fleet research worker
def run_resehook1252(home, tool, agent="superlite:researcher", env=None):
    p = {"session_id": "s1", "cwd": str(ROOT), "hook_event_name": "PreToolUse", "tool_name": tool,
         "tool_input": {"file_path": "/p/x"}, "agent_type": agent, "agent_id": "a1"}
    e = dict(os.environ)
    e.pop("SUPERLITE_FLEET_ROLE", None)
    e["SUPERLITE_HOME"] = str(home)
    e.update(env or {})
    r = subprocess.run([BASH, *HOOK_resebash987], input=json.dumps(p), capture_output=True, text=True, env=e, cwd=ROOT)
    return r.returncode, r.stdout, r.stderr
@pytest.mark.parametrize("tool", GATED)
def test_hook_refuses_in_process_write_and_web(tmp_path, tool):
    code, out, err = run_resehook1252(tmp_path, tool)
    assert (code, out) == (2, "")
    assert err.startswith("Blocked: NotebookEdit is refused")
    assert err.splitlines()[0].endswith("#1252): %s." % tool)
@pytest.mark.parametrize("tool", OPEN)
def test_hook_lets_fleet_research_worker_write(tmp_path, tool):
    assert run_resehook1252(tmp_path, tool, env={"SUPERLITE_FLEET_ROLE": "research"}) == (0, "", "")
def test_hook_web_passes_in_process(tmp_path):
    assert run_resehook1252(tmp_path, "WebFetch") == (0, "", "")
    assert run_resehook1252(tmp_path, "WebSearch") == (0, "", "")
def test_hook_other_agent_write_passes(tmp_path):
    assert run_resehook1252(tmp_path, "Write", agent="superlite:implementer") == (0, "", "")
@pytest.mark.parametrize("tool", ["NotebookEdit"])
def test_hook_telemetry_reason_for_write(tmp_path, tool):
    run_resehook1252(tmp_path, tool)
    lines = [json.loads(x) for x in (tmp_path / "events.jsonl").read_text().splitlines()]
    gates = [x for x in lines if x["kind"] == "gate"]
    assert [(g["hook"], g["decision"], g["rule"], g["tool"], g["target"]) for g in gates] == [
        ("researcher-bash", "block", "research-tools", tool, tool)]
@pytest.mark.skipif(os.name == "nt", reason="the fake interpreter is a sh script")
@pytest.mark.parametrize("tool", GATED)
@pytest.mark.parametrize("body", ["exit 1", "exit 3", "echo oops >&2; exit 2"])
def test_broken_helper_still_refuses_gated_tool(tmp_path, tool, body):
    import sys
    from superlite.fleet import roles as fleet_roles
    fake = tmp_path / "fakepy"
    fake.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
    fake.chmod(0o755)
    payload = {"session_id": "s1", "cwd": str(ROOT), "hook_event_name": "PreToolUse", "tool_name": tool,
               "tool_input": {"file_path": "/p/x"}, "agent_type": "superlite:researcher", "agent_id": "a1"}
    code, out, err = run_resehook1252(tmp_path, tool, env={"SUPERLITE_PYTHON": str(fake)})
    assert (code, out) == (2, "")
    assert err == fleet_roles.research_hook(json.dumps(payload), {})[1] + "\n"
    assert run_resehook1252(tmp_path, tool, env={"SUPERLITE_PYTHON": str(fake), "SUPERLITE_FLEET_ROLE": "research"}) == (0, "", "")
    assert run_resehook1252(tmp_path, "WebFetch", env={"SUPERLITE_PYTHON": str(fake)}) == (0, "", "")


# --- researcher_inproc_hook_1538
def setup_reseinpr1538(tmp_path, out=None, prompt=None):
    out = out or str(tmp_path / "out" / "R1.md")
    sub = tmp_path / "s1" / "subagents"
    sub.mkdir(parents=True, exist_ok=True)
    text = prompt if prompt is not None else "Research it.\nOutput: %s\n" % out
    line = json.dumps({"type": "user", "message": {"role": "user", "content": text}})
    (sub / "agent-a1.jsonl").write_text(line + "\n", encoding="utf-8")
    return out
def run_reseinpr1538(tmp_path, tool, path=None, env=None, agent="superlite:researcher", transcript=True, **tool_input):
    ti = dict(tool_input)
    if path is not None:
        ti["file_path"] = path
    p = {"session_id": "s1", "cwd": str(ROOT), "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": ti,
         "agent_type": agent, "agent_id": "a1"}
    if transcript:
        p["transcript_path"] = str(tmp_path / "s1.jsonl")
    e = dict(os.environ)
    e.pop("SUPERLITE_FLEET_ROLE", None)
    e["SUPERLITE_HOME"] = str(tmp_path / "home")
    e.update(env or {})
    r = subprocess.run([BASH, *HOOK_resebash987], input=json.dumps(p), capture_output=True, text=True, env=e, cwd=ROOT)
    return r.returncode, r.stdout, r.stderr
def fake(tmp_path, body):
    f = tmp_path / "fakepy"
    f.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
    f.chmod(0o755)
    return {"SUPERLITE_PYTHON": str(f)}
@pytest.mark.parametrize("tool", ["Write", "Edit"])
def test_write_output_passes(tmp_path, tool):
    out = setup_reseinpr1538(tmp_path)
    assert run_reseinpr1538(tmp_path, tool, out) == (0, "", "")
def test_write_other_refused(tmp_path):
    out = setup_reseinpr1538(tmp_path)
    code, o, err = run_reseinpr1538(tmp_path, "Write", str(tmp_path / "other.md"))
    assert (code, o) == (2, "")
    assert err.startswith("Blocked: the researcher writes only its brief's `Output:` file (hooks/researcher-bash, #1538): Write ")
    assert out in err
def test_no_output_refused(tmp_path):
    setup_reseinpr1538(tmp_path, prompt="Research it, no label.")
    code, _, err = run_reseinpr1538(tmp_path, "Write", str(tmp_path / "x.md"))
    assert code == 2 and "no `Output:` line" in err
    code, _, err = run_reseinpr1538(tmp_path, "Write", str(tmp_path / "x.md"), transcript=False)
    assert code == 2 and "no `Output:` line" in err
def test_symlink_target(tmp_path):
    out = setup_reseinpr1538(tmp_path)
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "R1.md").write_text("x")
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "link.md").symlink_to(out)
    (tmp_path / "other" / "bad.md").symlink_to(tmp_path / "out" / "elsewhere.md")
    assert run_reseinpr1538(tmp_path, "Write", str(tmp_path / "other" / "link.md")) == (0, "", "")
    assert run_reseinpr1538(tmp_path, "Write", str(tmp_path / "other" / "bad.md"))[0] == 2
@pytest.mark.parametrize("tool", ["WebSearch", "WebFetch"])
def test_web_passes_in_process(tmp_path, tool):
    assert run_reseinpr1538(tmp_path, tool, transcript=False) == (0, "", "")
def test_notebook_refused(tmp_path):
    out = setup_reseinpr1538(tmp_path)
    code, o, err = run_reseinpr1538(tmp_path, "NotebookEdit", out)
    assert (code, o) == (2, "")
    assert err.splitlines()[0].endswith("#1252): NotebookEdit.")
@pytest.mark.skipif(os.name == "nt", reason="the fake interpreter is a sh script")
def test_broken_helper_refuses_write(tmp_path):
    out = setup_reseinpr1538(tmp_path)
    for body in ("exit 1", "exit 3", "echo oops >&2; exit 2"):
        code, o, err = run_reseinpr1538(tmp_path, "Write", out, env=fake(tmp_path, body))
        assert (code, o) == (2, "")
        assert err.startswith("Blocked: the researcher call could not be checked (hooks/researcher-bash, #1538): Write.")
    assert run_reseinpr1538(tmp_path, "WebFetch", env=fake(tmp_path, "exit 1")) == (0, "", "")
def test_fleet_role_unchanged(tmp_path):
    setup_reseinpr1538(tmp_path)
    env = {"SUPERLITE_FLEET_ROLE": "research"}
    for tool in ("Write", "Edit", "NotebookEdit", "WebFetch"):
        assert run_reseinpr1538(tmp_path, tool, "/anywhere/x", env=env) == (0, "", "")
    assert run_reseinpr1538(tmp_path, "Write", "/anywhere/x", env={**env, **fake(tmp_path, "exit 1")}) == (0, "", "")
def test_reseinpr1538_telemetry_rule(tmp_path):
    setup_reseinpr1538(tmp_path)
    run_reseinpr1538(tmp_path, "Write", str(tmp_path / "other.md"))
    lines = [json.loads(x) for x in (tmp_path / "home" / "events.jsonl").read_text().splitlines()]
    gates = [x for x in lines if x["kind"] == "gate"]
    assert [(g["hook"], g["decision"], g["rule"], g["tool"]) for g in gates] == [
        ("researcher-bash", "block", "research-tools", "Write")]
@pytest.mark.skipif(os.name == "nt", reason="symlinks")
def test_resolved_dot_git_refused(tmp_path):
    hooks = tmp_path / "repo" / ".git" / "hooks"
    hooks.mkdir(parents=True)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "R1.md").symlink_to(hooks / "pre-commit")
    out = setup_reseinpr1538(tmp_path, out=str(out_dir / "R1.md"))
    assert run_reseinpr1538(tmp_path, "Write", out)[0] == 2
    (tmp_path / "lnk").symlink_to(hooks)
    out = setup_reseinpr1538(tmp_path, out=str(tmp_path / "lnk" / "R2.md"))
    assert run_reseinpr1538(tmp_path, "Write", out)[0] == 2
@pytest.mark.skipif(os.name == "nt", reason="symlinks")
def test_resolved_upper_dot_git_refused(tmp_path):
    hooks = tmp_path / "repo" / ".GIT" / "hooks"
    hooks.mkdir(parents=True)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "R1.md").symlink_to(hooks / "pre-commit")
    out = setup_reseinpr1538(tmp_path, out=str(out_dir / "R1.md"))
    assert run_reseinpr1538(tmp_path, "Write", out)[0] == 2
@pytest.mark.skipif(os.name == "nt", reason="the fake interpreter is a sh script")
def test_bash_fails_closed(tmp_path):
    setup_reseinpr1538(tmp_path)
    env = fake(tmp_path, "exit 1")
    for extra in ({}, {"SUPERLITE_FLEET_ROLE": "research"}):
        code, o, err = run_reseinpr1538(tmp_path, "Bash", env={**env, **extra}, command="git log -1")
        assert (code, o) == (2, "")
        assert err.startswith("Blocked: the researcher call could not be checked")
    marker = tmp_path / "ran"
    env = fake(tmp_path, "touch %s; exit 1" % marker)
    assert run_reseinpr1538(tmp_path, "Bash", env=env, agent="superlite:implementer", command="rm -rf x") == (0, "", "")
    assert not marker.exists()


# --- rewrite_collect_only
HOOK_rewrcoll = hook_argv("rewrite-test-runs")
def run_rewrcoll(proj, command, env_extra=None, **extra):
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, **extra})
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj), **(env_extra or {})}
    env.pop("CLAUDE_PLUGIN_ROOT", None)
    if not env_extra:
        env.pop("SUPERLITE_FLEET_ROLE", None)
        env.pop("SUPERLITE_FLEET_WORKER", None)
    return subprocess.run([BASH, *HOOK_rewrcoll], input=raw, capture_output=True, text=True, env=env)
def rows(proj):
    f = proj / ".superlite" / "incidents.jsonl"
    return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []
@pytest.mark.parametrize("cmd", [
    "uv run pytest --collect-only",
    "pytest --co -q",
    "python -m pytest --collect-only tests/",
    "uv run pytest --collect-only -q && echo ok",
])
def test_worker_collect_only_passes(proj, cmd):
    r = run_rewrcoll(proj, cmd, agent_id="a1")
    assert r.returncode == 0 and r.stdout == ""
    assert rows(proj) == []
def test_fleet_worker_collect_only_passes(proj):
    r = run_rewrcoll(proj, "pytest --collect-only", {"SUPERLITE_FLEET_WORKER": "W1", "SUPERLITE_FLEET_ROLE": "implementer"})
    assert r.returncode == 0 and r.stdout == ""
@pytest.mark.parametrize("cmd", ["pytest --cov", "pytest --co-x"])
def test_cov_is_not_co(proj, cmd):
    assert run_rewrcoll(proj, cmd, agent_id="a1").returncode == 2
def test_worker_block_names_the_full_route(proj):
    r = run_rewrcoll(proj, "pytest", agent_id="a1")
    assert r.returncode == 2
    assert "sl run_tests --full" in r.stderr and "sl run_tests --fast <files>" in r.stderr
def test_coordinator_collect_only_not_rewritten(proj):
    r = run_rewrcoll(proj, "uv run pytest --collect-only")
    assert r.returncode == 0 and r.stdout == ""
def test_deny_rows_carry_rule_and_cwd(proj):
    inner = proj.as_posix() + "/sub"
    run_rewrcoll(proj, "pytest", agent_id="a1", cwd=inner)
    row = rows(proj)[-1]
    assert row["rule"] == "subagent-full-suite" and row["cwd"] == inner
    run_rewrcoll(proj, "until pytest; do sleep 1; done", cwd=inner)
    row = rows(proj)[-1]
    assert row["rule"] == "hidden-test-wait" and row["cwd"] == inner
    run_rewrcoll(proj, "pytest " + "x" * 500, agent_id="a1", cwd=inner)
    # a path-less long command is still a full-suite run only when no path-like arg; 'xxx' has none
    row = rows(proj)[-1]
    assert row["rule"] == "subagent-full-suite"
    prefix = "full suite: "
    assert row["target"].startswith(prefix) and len(row["target"]) - len(prefix) <= 400


# --- rewrite_isolate
HOOK_rewrisol = hook_argv("rewrite-test-runs")
SL_rewrisol = (ROOT / "skills" / "subagent-driven-development" / "scripts" / "sl").as_posix()
SWIFT = {"language": "swift", "test": "xcodebuild test -scheme X {only_testing}",
         "test_file": "Scripts/test.sh -only-testing:{file}"}
RAW = "Scripts/test.sh -only-testing:AppTests/FooTests"
POOL = {"agents": [{"id": "a1", "tier": "sonnet", "busy": True, "current": "T3"},
                   {"id": "W2", "tier": "sonnet", "busy": True, "current": "T5,T6"}]}
HOST = ("SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_AGENT", "SUPERLITE_STATE_DIR", "CLAUDE_PLUGIN_ROOT",
        "CLAUDE_CODE_SESSION_ID", "SUPERLITE_SESSION_ID")
def setup_rewrisol(proj_rewrisol, cfg=SWIFT):
    sd = proj_rewrisol / ".superlite"
    sd.mkdir(exist_ok=True)
    (sd / "pool.json").write_text(json.dumps(POOL))
    if cfg is not None:
        (sd / "test-cmd.json").write_text(json.dumps(cfg))
    return proj_rewrisol
@pytest.fixture
def proj_rewrisol(tmp_path):
    return setup_rewrisol(tmp_path)
def run_rewrisol(proj_rewrisol, command, agent_id=None, env=None):
    data = {"tool_name": "Bash", "tool_input": {"command": command}}
    if agent_id:
        data["agent_id"] = agent_id
    base = {k: v for k, v in os.environ.items() if k not in HOST}  # the host may itself be a fleet worker
    base.update({"CLAUDE_PROJECT_DIR": str(proj_rewrisol), "SUPERLITE_HOME": str(proj_rewrisol / "_home"), **(env or {})})
    return subprocess.run([BASH, *HOOK_rewrisol], input=json.dumps(data), capture_output=True, text=True, env=base)
def test_subagent_raw_swift_run_denied(proj_rewrisol):
    r = run_rewrisol(proj_rewrisol, RAW, agent_id="a1")
    assert r.returncode == 2 and r.stdout == ""
    assert "run_tests --fast" in r.stderr and "--task T3" in r.stderr and "--background" in r.stderr
    assert "T5" not in r.stderr
    rows = [json.loads(ln) for ln in (proj_rewrisol / ".superlite" / "incidents.jsonl").read_text().splitlines()]
    assert rows[-1]["kind"] == "rule-block" and rows[-1]["agent"] == "subagent" and "Scripts/test.sh" in rows[-1]["target"]
def test_fleet_worker_matched_by_env(proj_rewrisol):
    r = run_rewrisol(proj_rewrisol, RAW, env={"SUPERLITE_FLEET_WORKER": "W2"})
    assert r.returncode == 2 and r.stdout == ""
    assert "run_tests --fast" in r.stderr and "--task T5" in r.stderr and "T6" not in r.stderr
def test_lead_pane_vars_cleared_for_tests():
    from _fixtures import HOST_VARS  # a batch lead pane exports these; left set, the hook sees a lead, not a worker
    for var in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_STATE_DIR"):
        assert var in HOST_VARS
        assert var not in os.environ
def test_configured_command_by_its_two_words_denied(proj_rewrisol):
    r = run_rewrisol(proj_rewrisol, "xcodebuild test -scheme X -only-testing:AppTests/FooTests", agent_id="a1")
    assert r.returncode == 2 and "--task T3" in r.stderr
def test_chained_segment_denied(proj_rewrisol):
    r = run_rewrisol(proj_rewrisol, "cd app && Scripts/test.sh -only-testing:AppTests/FooTests 2>&1 | tail -5", agent_id="a1")
    assert r.returncode == 2 and "--task T3" in r.stderr
@pytest.mark.parametrize("cmd", ["ls -la", "xcodebuild -version", "git status", "echo Scripts/test.sh"])
def test_other_subagent_commands_pass(proj_rewrisol, cmd):
    r = run_rewrisol(proj_rewrisol, cmd, agent_id="a1")
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
def test_python_stack_not_isolated(proj_rewrisol):
    setup_rewrisol(proj_rewrisol, {**SWIFT, "language": "python"})
    r = run_rewrisol(proj_rewrisol, RAW, agent_id="a1")
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
def test_explicit_isolate_false_not_denied(proj_rewrisol):
    setup_rewrisol(proj_rewrisol, {**SWIFT, "isolate": False})
    assert run_rewrisol(proj_rewrisol, RAW, agent_id="a1").returncode == 0
def test_sl_run_tests_passes(proj_rewrisol):
    r = run_rewrisol(proj_rewrisol, f'bash "{SL_rewrisol}" run_tests --fast x --task T3', agent_id="a1")
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    r = run_rewrisol(proj_rewrisol, f'bash "{SL_rewrisol}" run_tests --fast x --task T5', env={"SUPERLITE_FLEET_WORKER": "W2"})
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
def test_coordinator_run_untouched(proj_rewrisol):
    r = run_rewrisol(proj_rewrisol, RAW)
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
def test_unknown_agent_still_denied_without_task_id(proj_rewrisol):
    r = run_rewrisol(proj_rewrisol, RAW, agent_id="zz")
    assert r.returncode == 2 and "run_tests --fast" in r.stderr and "no plan task" in r.stderr
def test_main_checkout_config_fallback(tmp_path):
    main = tmp_path / "main"
    main.mkdir()
    for args in (["init", "-q"], ["config", "user.name", "T"], ["config", "user.email", "t@example.com"],
                 ["commit", "-q", "--allow-empty", "-m", "base"]):
        subprocess.run(["git", *args], cwd=main, check=True, capture_output=True)
    (main / ".superlite").mkdir()
    (main / ".superlite" / "test-cmd.json").write_text(json.dumps(SWIFT))
    wt = tmp_path / "wt"
    subprocess.run(["git", "worktree", "add", "-q", str(wt), "-b", "wt"], cwd=main, check=True, capture_output=True)
    setup_rewrisol(wt, cfg=None)  # a run marker in the worktree, no test-cmd.json of its own
    assert not (wt / ".superlite" / "test-cmd.json").exists()
    r = run_rewrisol(wt, RAW, agent_id="a1")
    assert r.returncode == 2 and "--task T3" in r.stderr
    plain = tmp_path / "plain"  # not a worktree, no config anywhere: nothing is isolated
    plain.mkdir()
    setup_rewrisol(plain, cfg=None)
    assert run_rewrisol(plain, RAW, agent_id="a1").returncode == 0
def test_quoted_command_denied(proj_rewrisol):
    r = run_rewrisol(proj_rewrisol, 'Scripts/test.sh -only-testing:"AppTests/Foo Tests"', agent_id="a1")
    assert r.returncode == 2 and "--task T3" in r.stderr
def test_batch_current_names_first_task(proj_rewrisol):
    (proj_rewrisol / ".superlite" / "pool.json").write_text(json.dumps({"agents": [{"id": "a1", "current": "T2,T4"}]}))
    r = run_rewrisol(proj_rewrisol, RAW, agent_id="a1")
    assert r.returncode == 2 and "--task T2" in r.stderr and "T4" not in r.stderr
def test_agent_without_current_and_no_pool(proj_rewrisol):
    (proj_rewrisol / ".superlite" / "pool.json").write_text(json.dumps({"agents": [{"id": "a1", "busy": False}]}))
    r = run_rewrisol(proj_rewrisol, RAW, agent_id="a1")
    assert r.returncode == 2 and "no plan task" in r.stderr
    (proj_rewrisol / ".superlite" / "pool.json").unlink()
    (proj_rewrisol / ".superlite" / "prime.md").write_text("run\n")  # still an active run, but no pool
    r = run_rewrisol(proj_rewrisol, RAW, agent_id="a1")
    assert r.returncode == 2 and "no plan task" in r.stderr
@pytest.mark.parametrize("body", ["{not json", "", '{"language": swift', '{"test": "Scripts/test.sh x", "isolate": }'])
def test_malformed_test_cmd_passes_without_crash(proj_rewrisol, body):
    (proj_rewrisol / ".superlite" / "test-cmd.json").write_text(body)
    r = run_rewrisol(proj_rewrisol, RAW, agent_id="a1")
    assert r.returncode == 0 and "Traceback" not in r.stderr and "syntax error" not in r.stderr


# --- rewrite_noexec_1699
def plan(proj_rewrnoex1699, cmd):
    (proj_rewrnoex1699 / ".superlite" / "plan.md").write_text("### T3 x\n**Owns:** a.swift\n**Tests:** slow cmd=" + cmd + "\n")
@pytest.fixture
def proj_rewrnoex1699(tmp_path):
    return setup_rewrisol(tmp_path)
@pytest.mark.parametrize("cmd", [
    "zsh -n Scripts/capture.sh",
    "bash -n Scripts/x.sh",
    "sh -n Scripts/x.sh",
    "bash -nv Scripts/x.sh",
    "zsh -x -n Scripts/x.sh",
    "bash -o noexec Scripts/x.sh",
    "/bin/zsh -n Scripts/x.sh",
    "zsh -n Scripts/x.sh 2>&1",
])
def test_noexec_own_cmd_runs_as_written(proj_rewrnoex1699, cmd):
    plan(proj_rewrnoex1699, cmd.removesuffix(" 2>&1"))
    r = run_rewrisol(proj_rewrnoex1699, cmd, agent_id="a1")
    assert r.returncode == 0 and r.stdout == ""
def test_sighting_chain_runs_as_written(proj_rewrnoex1699):
    plan(proj_rewrnoex1699, "zsh -n Scripts/capture.sh")
    cmd = (f"cd {proj_rewrnoex1699}; zsh -n Scripts/capture.sh && echo ok; "
           "awk 'length>100{print FNR}' Scripts/capture.sh; rm -rf .build/probe-t")
    r = run_rewrisol(proj_rewrnoex1699, cmd, agent_id="a1")
    assert r.returncode == 0 and r.stdout == ""
@pytest.mark.parametrize("cmd", ["Scripts/test.sh -n", "bash Scripts/test.sh -n", "zsh Scripts/test.sh"])
def test_script_run_own_cmd_still_rewritten(proj_rewrnoex1699, cmd):
    plan(proj_rewrnoex1699, cmd)
    r = run_rewrisol(proj_rewrnoex1699, cmd, agent_id="a1")
    assert r.returncode == 0
    assert "run_tests --task T3 --background" in json.loads(r.stdout)["hookSpecificOutput"]["updatedInput"]["command"]
def test_noexec_other_task_cmd_unchanged(proj_rewrnoex1699):
    plan(proj_rewrnoex1699, "zsh -n Scripts/capture.sh")
    r = run_rewrisol(proj_rewrnoex1699, "Scripts/test.sh -only-testing:AppTests/BarTests", agent_id="a1")
    assert r.returncode == 2 and "own **Tests:** cmd=" in r.stderr and "zsh -n Scripts/capture.sh" in r.stderr
    assert ("Run your task's own **Tests:** cmd= as written (exactly: zsh -n Scripts/capture.sh): it is a syntax check, "
            "so it runs as written with no rewrite and nothing to wait for.") in r.stderr
    assert "rewritten to" not in r.stderr
def test_rewritten_own_cmd_deny_text_unchanged(proj_rewrnoex1699):
    plan(proj_rewrnoex1699, "Scripts/test.sh")
    r = run_rewrisol(proj_rewrnoex1699, "Scripts/test.sh -only-testing:AppTests/BarTests", agent_id="a1")
    assert r.returncode == 2 and "it is rewritten to" in r.stderr and "nothing to wait for" not in r.stderr
@pytest.mark.parametrize("cmd", ["bash -n +n Scripts/x.sh", "bash -o noexec +o noexec Scripts/x.sh"])
def test_noexec_cleared_before_script_is_rewritten(proj_rewrnoex1699, cmd):
    plan(proj_rewrnoex1699, cmd)
    r = run_rewrisol(proj_rewrnoex1699, cmd, agent_id="a1")
    assert r.returncode == 0
    assert "run_tests --task T3 --background" in json.loads(r.stdout)["hookSpecificOutput"]["updatedInput"]["command"]
@pytest.mark.parametrize("cmd", ["bash +n -n Scripts/x.sh", "bash --noprofile -n Scripts/x.sh"])
def test_noexec_after_clear_or_long_option_runs_as_written(proj_rewrnoex1699, cmd):
    plan(proj_rewrnoex1699, cmd)
    r = run_rewrisol(proj_rewrnoex1699, cmd, agent_id="a1")
    assert r.returncode == 0 and r.stdout == ""


# --- rewrite_own_tests_779
PLAN = "### T3 x\n**Owns:** a.swift\n**Tests:** fast cmd=" + RAW + "\n\n### T5 y\n**Tests:** fast\n"
@pytest.fixture
def proj_rewrown779(tmp_path):
    setup_rewrisol(tmp_path)
    (tmp_path / ".superlite" / "plan.md").write_text(PLAN)
    return tmp_path
def out_rewrown779(r):
    return json.loads(r.stdout)["hookSpecificOutput"]
def rows_rewrown779(proj_rewrown779):
    return [json.loads(ln) for ln in (proj_rewrown779 / ".superlite" / "incidents.jsonl").read_text().splitlines()]
def test_own_cmd_rewritten(proj_rewrown779):
    r = run_rewrisol(proj_rewrown779, RAW, agent_id="a1")
    assert r.returncode == 0
    h = out_rewrown779(r)
    cmd = h["updatedInput"]["command"]
    assert h["permissionDecision"] == "allow"
    assert "--fast" not in cmd
    assert "run_tests --task T3 --background" in cmd and "Scripts/test.sh" not in cmd
    assert "sl run_tests --wait" in h["additionalContext"]
    assert "run_in_background" not in h["updatedInput"]
    last = rows_rewrown779(proj_rewrown779)[-1]
    assert last["kind"] == "rule-rewrite" and last["rule"] == "own-tests-cmd"
def test_backticked_cmd_matches(proj_rewrown779):
    (proj_rewrown779 / ".superlite" / "plan.md").write_text(PLAN.replace("cmd=" + RAW, "cmd=`" + RAW + "`"))
    r = run_rewrisol(proj_rewrown779, RAW, agent_id="a1")
    assert r.returncode == 0 and "run_tests --task T3 --background" in out_rewrown779(r)["updatedInput"]["command"]
def test_chain_keeps_other_segments(proj_rewrown779):
    r = run_rewrisol(proj_rewrown779, f"cd {proj_rewrown779} && {RAW} 2>&1 | tail -15", agent_id="a1")
    assert r.returncode == 0
    cmd = out_rewrown779(r)["updatedInput"]["command"]
    assert "cd " in cmd and "run_tests --task T3 --background" in cmd and "| tail -15" in cmd
    assert "2>&1" not in cmd
def test_stable_plan_path(proj_rewrown779):
    (proj_rewrown779 / "docs" / "plans").mkdir(parents=True)
    (proj_rewrown779 / "docs" / "plans" / "p.md").write_text("### T5 y\n**Tests:** fast cmd=" + RAW + "\n")
    (proj_rewrown779 / ".superlite" / "stable.json").write_text(json.dumps({"plan": "docs/plans/p.md"}))
    r = run_rewrisol(proj_rewrown779, RAW, env={"SUPERLITE_FLEET_WORKER": "W2"})
    assert r.returncode == 0 and "run_tests --task T5 --background" in out_rewrown779(r)["updatedInput"]["command"]
def test_quotes_escaped(proj_rewrown779):
    cmd_in = 'Scripts/test.sh -only-testing:A "b"'
    (proj_rewrown779 / ".superlite" / "plan.md").write_text("### T3 x\n**Tests:** fast cmd=`" + cmd_in + "`\n")
    r = run_rewrisol(proj_rewrown779, cmd_in, agent_id="a1")
    assert r.returncode == 0
    assert "run_tests --task T3 --background" in out_rewrown779(r)["updatedInput"]["command"]
    row = rows_rewrown779(proj_rewrown779)[-1]
    assert row["rule"] == "own-tests-cmd" and '"' in row["command"]
def test_other_command_still_denied(proj_rewrown779):
    r = run_rewrisol(proj_rewrown779, "Scripts/test.sh -only-testing:AppTests/BarTests", agent_id="a1")
    assert r.returncode == 2
    assert "--task T3" in r.stderr and "own **Tests:** cmd=" in r.stderr and "-- <args>" not in r.stderr
def test_task_without_cmd_denied(proj_rewrown779):
    r = run_rewrisol(proj_rewrown779, RAW, env={"SUPERLITE_FLEET_WORKER": "W2"})
    assert r.returncode == 2 and "-- <args>" in r.stderr and "own **Tests:** cmd=" not in r.stderr
def test_monitor_never_rewritten(proj_rewrown779):
    import os
    import subprocess
    data = {"tool_name": "Monitor", "tool_input": {"command": RAW}, "agent_id": "a1"}
    env = {k: v for k, v in os.environ.items() if k not in HOST}
    env.update({"CLAUDE_PROJECT_DIR": str(proj_rewrown779), "SUPERLITE_HOME": str(proj_rewrown779 / "_home")})
    r = subprocess.run([BASH, *HOOK_rewrisol], input=json.dumps(data), capture_output=True, text=True, env=env)
    assert r.returncode == 2 and r.stdout == ""
def test_no_plan_denied(proj_rewrown779):
    (proj_rewrown779 / ".superlite" / "plan.md").unlink()
    r = run_rewrisol(proj_rewrown779, RAW, agent_id="a1")
    assert r.returncode == 2
def test_non_isolate_own_cmd_untouched(tmp_path):
    cmd = "pytest tests/test_a.py"
    setup_rewrisol(tmp_path, {"language": "python", "test": "pytest {files}", "test_file": "pytest {file}"})
    (tmp_path / ".superlite" / "plan.md").write_text("### T3 x\n**Tests:** fast cmd=" + cmd + "\n")
    r = run_rewrisol(tmp_path, cmd, agent_id="a1")
    assert r.returncode == 0 and r.stdout == ""


# --- rewrite_task_run_1071
MAXAPP = {"language": "swift", "test": "maxapp test", "test_file": "maxapp test {only_testing}"}
OWN = "maxapp test --only AppTests/OwnTests"
PLAN_rewrtask1071 = "### T3 x\n**Owns:** a.swift\n**Tests:** fast\n\n### T5 y\n**Owns:** b.swift\n**Tests:** fast cmd=" + OWN + "\n"
@pytest.fixture
def proj_rewrtask1071(tmp_path):
    setup_rewrisol(tmp_path, MAXAPP)
    (tmp_path / ".superlite" / "plan.md").write_text(PLAN_rewrtask1071)
    return tmp_path
def out_rewrtask1071(r):
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)["hookSpecificOutput"]
def rows_rewrtask1071(proj_rewrtask1071):
    return [json.loads(ln) for ln in (proj_rewrtask1071 / ".superlite" / "incidents.jsonl").read_text().splitlines()]
def sl_words(cmd, proj_rewrtask1071):
    seg = next(s for s in cmd.replace("&&", ";").replace("|", ";").split(";") if "run_tests" in s)
    words = shlex.split(seg)
    assert words[0] == "bash" and words[1] == SL_rewrisol and words[2] == "-C"
    assert os.path.realpath(words[3]) == os.path.realpath(proj_rewrtask1071) and words[4] == "run_tests"
    return words[1:]
def parses(cmd, proj_rewrtask1071):
    """run_tests' argparse takes the rewritten arguments: --help before the pass-through exits 0."""
    words = sl_words(cmd, proj_rewrtask1071)
    i = words.index("--") if "--" in words else len(words)
    return subprocess.run([BASH, *words[:i], "--help"], capture_output=True, text=True).returncode == 0
def run_monitor(proj_rewrtask1071, command, agent_id):
    data = {"tool_name": "Monitor", "tool_input": {"command": command}, "agent_id": agent_id}
    env = {k: v for k, v in os.environ.items() if k not in HOST}
    env.update({"CLAUDE_PROJECT_DIR": str(proj_rewrtask1071), "SUPERLITE_HOME": str(proj_rewrtask1071 / "_home")})
    return subprocess.run([BASH, *HOOK_rewrisol], input=json.dumps(data), capture_output=True, text=True, env=env)
FIELD = [
    ("maxapp test --only AreaTests/PlanTests --only ArchitectureTests 2>&1 | tail -15",
     "-- --only AreaTests/PlanTests --only ArchitectureTests", ["| tail -15"]),
    ("sleep 120; maxapp test --only AreaTests/PlanMoveTests 2>&1 | tail -12",
     "-- --only AreaTests/PlanMoveTests", ["sleep 120;", "| tail -12"]),
    ("maxapp test --ios-only --only ScreenSnapshotTests > .build/t.log 2>&1; echo exit $?; tail -5 .build/t.log",
     "-- --ios-only --only ScreenSnapshotTests", ["echo exit $?", "tail -5 .build/t.log"]),
    ("maxapp test '-only-testing:AppTests/RetryTests/aRetry()' >/tmp/repro.log 2>&1; echo ex $?",
     "-- '-only-testing:AppTests/RetryTests/aRetry()'", ["echo ex $?"]),
    ("git diff --stat | cat; cd . && maxapp test --ios --only HealthTests 2>&1 | tail -25",
     "-- --ios --only HealthTests", ["git diff --stat", "cd . &&", "| tail -25"]),
]
@pytest.mark.parametrize("raw,args,kept", FIELD)
def test_field_forms_rewritten(proj_rewrtask1071, raw, args, kept):
    h = out_rewrtask1071(run_rewrisol(proj_rewrtask1071, raw, agent_id="a1"))
    cmd = h["updatedInput"]["command"]
    assert h["permissionDecision"] == "allow"
    assert "run_tests --task T3 --background " + args in cmd
    assert "maxapp test" not in cmd and "--fast" not in cmd and "2>&1" not in cmd and "repro.log" not in cmd
    assert all(k in cmd for k in kept)
    assert parses(cmd, proj_rewrtask1071)
    assert "--task T3" in h["additionalContext"] and "sl run_tests --wait" in h["additionalContext"]
    last = rows_rewrtask1071(proj_rewrtask1071)[-1]
    assert (last["kind"], last["rule"], last["agent"]) == ("rule-rewrite", "task-test-run", "subagent")
    assert "maxapp test" in last["command"]
    assert last["rewritten"].count("sl -C ") == 1 and "-> sl -C " in last["target"]
def test_fleet_worker_rewritten(proj_rewrtask1071):
    (proj_rewrtask1071 / ".superlite" / "pool.json").write_text(json.dumps({"agents": [{"id": "W4", "busy": True, "current": "T3"}]}))
    r = run_rewrisol(proj_rewrtask1071, "maxapp test --only AreaTests 2>&1 | tail -5", env={"SUPERLITE_FLEET_WORKER": "W4"})
    cmd = out_rewrtask1071(r)["updatedInput"]["command"]
    assert "run_tests --task T3 --background -- --only AreaTests" in cmd and parses(cmd, proj_rewrtask1071)
def test_help_passes(proj_rewrtask1071):
    r = run_rewrisol(proj_rewrtask1071, "maxapp test --help 2>&1 | head -30", agent_id="a1")
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
@pytest.mark.parametrize("raw,why", [
    ("maxapp test 2>&1 | tail -5", "no runner arguments"),
    ('maxapp test --only "Area Tests/PlanTests"', "quoted space"),
    ("maxapp test --only $(cat list.txt)", "$("),
    ("maxapp test --only A 2>&1 | tail -4; maxapp test --only B 2>&1 | tail -4", "more than one test run"),
    ("(maxapp test --only A; maxapp test --only B)", "more than one test run"),
])
def test_not_rewritten_denied(proj_rewrtask1071, raw, why):
    r = run_rewrisol(proj_rewrtask1071, raw, agent_id="a1")
    assert r.returncode == 2 and r.stdout == ""
    assert "--task T3 --background -- <args>" in r.stderr and "Not rewritten: " in r.stderr and why in r.stderr
    assert rows_rewrtask1071(proj_rewrtask1071)[-1]["rule"] == "isolated-test-run"
def test_rewrtask1071_monitor_never_rewritten(proj_rewrtask1071):
    r = run_monitor(proj_rewrtask1071, "maxapp test --only AreaTests 2>&1 | tail -5", "a1")
    assert r.returncode == 2 and r.stdout == "" and "Monitor call is never rewritten" in r.stderr
def test_own_cmd_rewritten_without_fast(proj_rewrtask1071):
    h = out_rewrtask1071(run_rewrisol(proj_rewrtask1071, OWN + " 2>&1 | tail -5", env={"SUPERLITE_FLEET_WORKER": "W2"}))
    cmd = h["updatedInput"]["command"]
    assert "run_tests --task T5 --background" in cmd and "--fast" not in cmd and " -- " not in cmd
    assert parses(cmd, proj_rewrtask1071) and rows_rewrtask1071(proj_rewrtask1071)[-1]["rule"] == "own-tests-cmd"
def test_cmd_task_other_run_denied(proj_rewrtask1071):
    r = run_rewrisol(proj_rewrtask1071, "maxapp test --only AppTests/OtherTests", env={"SUPERLITE_FLEET_WORKER": "W2"})
    assert r.returncode == 2 and r.stdout == ""
    assert "exactly: " + OWN in r.stderr and "run_tests --task T5 --background" in r.stderr
    assert "-- <args>" not in r.stderr
def test_no_task_subagent_names_worker_tree(proj_rewrtask1071):
    r = run_rewrisol(proj_rewrtask1071, "maxapp test --only AreaTests", agent_id="b9")
    assert r.returncode == 2 and r.stdout == "" and "no plan task" in r.stderr
    assert "run_tests --fast <test files or Suite names> --worker b9 --background" in r.stderr
    assert "--task" not in r.stderr
def test_no_task_fleet_worker(proj_rewrtask1071):
    r = run_rewrisol(proj_rewrtask1071, "maxapp test --only AreaTests", env={"SUPERLITE_FLEET_WORKER": "W7"})
    assert r.returncode == 2 and "no plan task" in r.stderr
    assert "run_tests --fast <test files or Suite names> --background" in r.stderr
    assert "--worker" not in r.stderr and "--task" not in r.stderr
def test_pool_task_missing_from_plan_is_no_task(proj_rewrtask1071):
    (proj_rewrtask1071 / ".superlite" / "pool.json").write_text(json.dumps({"agents": [{"id": "a1", "busy": True, "current": "FR1"}]}))
    r = run_rewrisol(proj_rewrtask1071, "maxapp test --only AreaTests", agent_id="a1")
    assert r.returncode == 2 and "no plan task" in r.stderr and "--task" not in r.stderr
def test_unreadable_plan_keeps_task_line(proj_rewrtask1071):
    (proj_rewrtask1071 / ".superlite" / "plan.md").unlink()
    r = run_rewrisol(proj_rewrtask1071, "maxapp test --only AreaTests", agent_id="a1")
    assert r.returncode == 2 and r.stdout == ""
    assert "--task T3 --background -- <args>" in r.stderr and "no readable plan names T3" in r.stderr
def test_test_file_runner_not_test_command_denied(proj_rewrtask1071):
    cfg = {"language": "swift", "test": "xcodebuild test -scheme X {only_testing}",
           "test_file": "Scripts/test.sh -only-testing:{file}"}
    (proj_rewrtask1071 / ".superlite" / "test-cmd.json").write_text(json.dumps(cfg))
    r = run_rewrisol(proj_rewrtask1071, "Scripts/test.sh -only-testing:AppTests/BarTests", agent_id="a1")
    assert r.returncode == 2 and r.stdout == "" and 'not the test-cmd.json "test" command' in r.stderr
def test_outside_plan_root_untouched(proj_rewrtask1071, tmp_path_factory):
    other = tmp_path_factory.mktemp("other")
    r = run_rewrisol(proj_rewrtask1071, f"cd {other} && maxapp test --only AreaTests", agent_id="a1")
    assert (r.returncode, r.stdout) == (0, "")
def test_odd_quote_after_raw_run_denied(proj_rewrtask1071):
    r = run_rewrisol(proj_rewrtask1071, 'maxapp test --only X; echo "a;b"', agent_id="a1")
    assert r.returncode == 2 and r.stdout == "" and "a quote spans a separator" in r.stderr
    assert rows_rewrtask1071(proj_rewrtask1071)[-1]["rule"] == "isolated-test-run"
def test_odd_quote_before_raw_run_passes(proj_rewrtask1071):
    r = run_rewrisol(proj_rewrtask1071, 'echo "a;b"; maxapp test --only X', agent_id="a1")
    assert (r.returncode, r.stdout) == (0, "")
def test_own_cmd_plus_second_raw_run_denied(proj_rewrtask1071):
    r = run_rewrisol(proj_rewrtask1071, OWN + "; maxapp test --only B", env={"SUPERLITE_FLEET_WORKER": "W2"})
    assert r.returncode == 2 and r.stdout == "" and "exactly: " + OWN in r.stderr
def test_monitor_own_cmd_says_never_rewritten(proj_rewrtask1071):
    (proj_rewrtask1071 / ".superlite" / "pool.json").write_text(json.dumps({"agents": [{"id": "a1", "busy": True, "current": "T5"}]}))
    r = run_monitor(proj_rewrtask1071, OWN, "a1")
    assert r.returncode == 2 and "Monitor call is never rewritten" in r.stderr and "exactly: " + OWN in r.stderr


# --- rewrite_other_repo_565
HOOK_rewrothe565 = hook_argv("rewrite-test-runs")
BASH_rewrothe565 = shutil.which("bash")
SL_rewrothe565 = (ROOT / "skills" / "subagent-driven-development" / "scripts" / "sl").as_posix()
SLFULL = f'bash "{SL_rewrothe565}" run_tests --full'
SLFAST = f'bash "{SL_rewrothe565}" run_tests --fast'
pytestmark = pytest.mark.skipif(os.name == "nt", reason="POSIX paths")
@pytest.fixture
def tree_rewrothe565(tmp_path):
    main = tmp_path / "main"
    proj = main / ".claude" / "worktrees" / "wt"
    (proj / ".superlite").mkdir(parents=True)
    (proj / ".superlite" / "pool.json").write_text("{}")
    (proj / "tests").mkdir()
    other = tmp_path / "other"
    (other / "tests").mkdir(parents=True)
    return {"main": main, "proj": proj, "other": other, "tmp": tmp_path}
def run_rewrothe565(proj, command, env_extra=None, **extra):
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, **extra})
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env.pop("CLAUDE_PLUGIN_ROOT", None)
    env["CLAUDE_PROJECT_DIR"] = str(proj)
    env.update(env_extra or {})
    return subprocess.run([BASH_rewrothe565, *HOOK_rewrothe565], input=raw, capture_output=True, text=True, env=env)
def unchanged(r):
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    return True
def rewritten(r):
    assert r.returncode == 0 and r.stderr == "", r.stderr
    return json.loads(r.stdout)["hookSpecificOutput"]["updatedInput"]["command"]
def test_issue_565_cross_repo_check_left_as_written(tree_rewrothe565):
    cmd = f"cd {tree_rewrothe565['other']} && npm install && npm run build && npm test > /tmp/x-565.log 2>&1"
    assert unchanged(run_rewrothe565(tree_rewrothe565["proj"], cmd, cwd=str(tree_rewrothe565["proj"])))
@pytest.mark.parametrize("form", [
    "cd {o} && npm test",
    "cd {o}; npm test",
    "pushd {o} && npm test",
    "(cd {o} && npm test -- --ci)",
    "cd {o} && pytest -x",
    "cd {o} && pytest tests/test_a.py",
    "cd {o} && go test ./...",
    "cd '{o}' && npm test",
    'cd "{o}" && npm test',
    "cd -P {o} && npm test",
    "cd {o}/tests && cd .. && npm test",
    "cd {main} && pytest",
])
def test_cd_into_another_repo_left_as_written(tree_rewrothe565, form):
    assert unchanged(run_rewrothe565(tree_rewrothe565["proj"], form.format(o=tree_rewrothe565["other"], main=tree_rewrothe565["main"])))
def test_cwd_in_another_repo_left_as_written(tree_rewrothe565):
    assert unchanged(run_rewrothe565(tree_rewrothe565["proj"], "npm test", cwd=str(tree_rewrothe565["other"])))
    assert unchanged(run_rewrothe565(tree_rewrothe565["proj"], "pytest tests/test_a.py", cwd=str(tree_rewrothe565["other"])))
def test_runs_in_the_plan_root_still_rewritten(tree_rewrothe565):
    p = tree_rewrothe565["proj"]
    assert rewritten(run_rewrothe565(p, "pytest", cwd=str(p))).strip() == SLFULL
    assert rewritten(run_rewrothe565(p, "pytest tests/test_a.py", cwd=str(p / "tests"))).strip() == f"{SLFAST} tests/test_a.py"
    assert rewritten(run_rewrothe565(p, f"pytest {p}/tests/test_a.py")).strip() == f"{SLFAST} {p}/tests/test_a.py"
    assert rewritten(run_rewrothe565(p, f"cd {p} && pytest -x")) == f"cd {p} && {SLFULL} -- -x "
    assert rewritten(run_rewrothe565(p, f"cd {p}/tests && pytest")) == f"cd {p}/tests && {SLFULL} "
    assert rewritten(run_rewrothe565(p, "cd tests && pytest", cwd=str(p))) == f"cd tests && {SLFULL} "
def test_cwd_above_the_plan_root_still_rewritten(tree_rewrothe565):
    p = tree_rewrothe565["proj"]
    assert rewritten(run_rewrothe565(p, "pytest tests/test_a.py", cwd=str(tree_rewrothe565["main"]))).strip() == f"{SLFAST} tests/test_a.py"
    assert rewritten(run_rewrothe565(p, "npm test", cwd=str(tree_rewrothe565["main"]))).strip() == SLFULL
def test_back_into_the_plan_root_rewrites_only_that_run(tree_rewrothe565):
    o, p = tree_rewrothe565["other"], tree_rewrothe565["proj"]
    cmd = f"cd {o} && npm run build && npm test; cd {p} && pytest"
    assert rewritten(run_rewrothe565(p, cmd)) == f"cd {o} && npm run build && npm test; cd {p} && {SLFULL} "
@pytest.mark.parametrize("cmd", [
    "cd $REPO && npm test",
    'cd "$REPO" && pytest',
    "cd $(git rev-parse --show-toplevel) && pytest",
    "cd - && pytest",
    "popd && pytest",
    "cd ~other && npm test",
    "cd *x && npm test",
])
def test_unreadable_directory_left_as_written(tree_rewrothe565, cmd):
    assert unchanged(run_rewrothe565(tree_rewrothe565["proj"], cmd))
def test_tilde_is_home(tree_rewrothe565):
    p = tree_rewrothe565["proj"]
    assert rewritten(run_rewrothe565(p, "cd ~/tests && pytest", env_extra={"HOME": str(p)})) == f"cd ~/tests && {SLFULL} "
    assert unchanged(run_rewrothe565(p, "cd ~ && pytest", env_extra={"HOME": str(tree_rewrothe565["other"])}))
    assert unchanged(run_rewrothe565(p, "cd && pytest", env_extra={"HOME": str(tree_rewrothe565["other"])}))
def test_symlinked_spelling_of_the_plan_root_still_rewritten(tree_rewrothe565):
    link = tree_rewrothe565["tmp"] / "alias"
    link.symlink_to(tree_rewrothe565["proj"], target_is_directory=True)
    assert rewritten(run_rewrothe565(tree_rewrothe565["proj"], f"cd {link} && pytest")) == f"cd {link} && {SLFULL} "
    assert rewritten(run_rewrothe565(tree_rewrothe565["proj"], f"cd {link}/tests && pytest")) == f"cd {link}/tests && {SLFULL} "
    out = tree_rewrothe565["tmp"] / "out-link"
    out.symlink_to(tree_rewrothe565["other"], target_is_directory=True)
    assert unchanged(run_rewrothe565(tree_rewrothe565["proj"], f"cd {out} && pytest"))
@pytest.mark.parametrize("cmd", [
    "pytest {o}/tests/test_a.py",
    "pytest ../../../../other/tests/test_a.py",
    "cargo test --manifest-path {o}/Cargo.toml",
])
def test_named_path_outside_the_plan_root_left_as_written(tree_rewrothe565, cmd):
    assert unchanged(run_rewrothe565(tree_rewrothe565["proj"], cmd.format(o=tree_rewrothe565["other"]), cwd=str(tree_rewrothe565["proj"])))
@pytest.mark.parametrize("cmd,want", [
    ("pytest tests/test_a.py > out/log.txt", " tests/test_a.py"),
    ("pytest tests/test_a.py >/tmp/x-565.log 2>&1", " tests/test_a.py"),
    ("pytest tests/test_a.py 2> err/x.log", " tests/test_a.py"),
    ("pytest tests/test_a.py >> logs/x.log", " tests/test_a.py"),
    ("pytest tests/test_a.py &> logs/x.log", " tests/test_a.py"),
    ("pytest tests/test_a.py < in/x.txt", " tests/test_a.py"),
    ("npm test > /tmp/x-565.log 2>&1", None),
    ("npm test 2>logs/err.txt", None),
])
def test_redirect_target_is_no_test_path(tree_rewrothe565, cmd, want):
    got = rewritten(run_rewrothe565(tree_rewrothe565["proj"], cmd)).strip()
    assert got == (f"{SLFAST}{want}" if want else SLFULL)
def test_outside_runs_are_never_denied(tree_rewrothe565):
    o, p = tree_rewrothe565["other"], tree_rewrothe565["proj"]
    assert unchanged(run_rewrothe565(p, f"cd {o} && until npm test; do sleep 1; done"))
    assert unchanged(run_rewrothe565(p, f"cd {o} && npm test > /dev/null"))
    assert unchanged(run_rewrothe565(p, f"cd {o} && npm test", agent_id="a1"))
    assert unchanged(run_rewrothe565(p, f"cd {o} && pytest", env_extra={"SUPERLITE_FLEET_WORKER": "W3"}))
def test_inside_runs_still_denied(tree_rewrothe565):
    p = tree_rewrothe565["proj"]
    assert run_rewrothe565(p, "until npm test; do sleep 1; done").returncode == 2
    assert run_rewrothe565(p, f"cd {p} && npm test > /dev/null").returncode == 2
    assert run_rewrothe565(p, "npm test", agent_id="a1").returncode == 2
    assert run_rewrothe565(p, "pytest", env_extra={"SUPERLITE_FLEET_WORKER": "W3"}).returncode == 2
def test_isolate_stack_runner_in_another_repo_not_denied(tree_rewrothe565):
    p, o = tree_rewrothe565["proj"], tree_rewrothe565["other"]
    (p / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "swift", "test": "xcodebuild test -scheme App"}))
    assert run_rewrothe565(p, "xcodebuild test -scheme App", agent_id="a1").returncode == 2
    assert unchanged(run_rewrothe565(p, f"cd {o} && xcodebuild test -scheme App", agent_id="a1"))
def test_builtins_only(tree_rewrothe565):
    """No tool from PATH: the checks need only the interpreter SUPERLITE_PYTHON names."""
    o, p = tree_rewrothe565["other"], tree_rewrothe565["proj"]
    bare = {"PATH": "", "SUPERLITE_PYTHON": sys.executable}
    assert unchanged(run_rewrothe565(p, f"cd {o} && npm test", env_extra=bare))
    link = tree_rewrothe565["tmp"] / "alias2"
    link.symlink_to(p, target_is_directory=True)
    assert rewritten(run_rewrothe565(p, f"cd {link} && pytest", env_extra=bare)) == f"cd {link} && {SLFULL} "
def test_null_runner_with_spanning_quote_still_denied(tree_rewrothe565):
    p = tree_rewrothe565["proj"]
    assert run_rewrothe565(p, "npm test > /dev/null \"a; b\"").returncode == 2
def test_cwd_above_root_through_a_symlink_still_rewritten(tree_rewrothe565):
    link = tree_rewrothe565["tmp"] / "main-link"
    link.symlink_to(tree_rewrothe565["main"], target_is_directory=True)
    assert rewritten(run_rewrothe565(tree_rewrothe565["proj"], "npm test", cwd=str(link))).strip() == SLFULL


# --- rewrite_quoted_paths
HOOK_rewrquot = hook_argv("rewrite-test-runs")
def run_rewrquot(proj, command, **extra):
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, **extra})
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj)}
    env.pop("CLAUDE_PLUGIN_ROOT", None)
    return subprocess.run([BASH, *HOOK_rewrquot], input=raw, capture_output=True, text=True, env=env)
def unchanged_rewrquot(r, proj):
    assert r.returncode == 0 and r.stdout == ""
    assert not (proj / ".superlite" / "incidents.jsonl").exists()
def test_double_quoted_path_unchanged(proj):
    unchanged_rewrquot(run_rewrquot(proj, 'pytest "tests/my dir/a.py"'), proj)
def test_single_quoted_path_unchanged(proj):
    unchanged_rewrquot(run_rewrquot(proj, "pytest 'tests/my dir/a.py'"), proj)
def test_unquoted_path_still_rewritten(proj):
    r = run_rewrquot(proj, "pytest tests/a.py")
    assert r.returncode == 0
    cmd = json.loads(r.stdout)["hookSpecificOutput"]["updatedInput"]["command"]
    assert cmd.rstrip().endswith("run_tests --fast tests/a.py")
def test_subagent_quoted_not_denied(proj):
    r = run_rewrquot(proj, "pytest 'tests/my dir/a.py'", agent_id="a1", agent_type="implementer")
    assert r.returncode == 0 and "Blocked" not in r.stderr
@pytest.mark.parametrize("cmd", ['pytest "my test.py"', "pytest -x 'my test.py'"])
def test_subagent_quoted_name_without_slash_not_denied(proj, cmd):
    """No `/` in the quoted name: the old word split saw `test.py"` and denied it as a bare full suite."""
    r = run_rewrquot(proj, cmd, agent_id="a1", agent_type="implementer")
    assert r.returncode == 0 and "Blocked" not in r.stderr
@pytest.mark.parametrize("cmd", ['pytest -m "not slow"', "pytest -k 'foo'", 'npm test "x y"'])
def test_subagent_quoted_flag_value_still_denied(proj, cmd):
    """A quote alone is not a target: a quoted flag value on a bare runner is still the full suite."""
    r = run_rewrquot(proj, cmd, agent_id="a1", agent_type="implementer")
    assert r.returncode == 2 and "Blocked" in r.stderr
def test_double_quoted_name_without_slash_unchanged(proj):
    unchanged_rewrquot(run_rewrquot(proj, 'pytest "my test.py"'), proj)
def test_chained_quoted_segment_unchanged(proj):
    unchanged_rewrquot(run_rewrquot(proj, 'cd x && pytest "a b/t.py"'), proj)


# --- rewrite_t3
HOOK_rewrt3 = hook_argv("rewrite-test-runs")
DROP = ("SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_AGENT", "SUPERLITE_STATE_DIR",
        "CLAUDE_PLUGIN_ROOT", "CLAUDE_CODE_SESSION_ID", "SUPERLITE_SESSION_ID", "SUPERLITE_HARNESS",
        "CLAUDE_CODE_ENTRYPOINT", "T3CODE_THREAD_ID", "T3CODE_CLI_PATH")
REMINDER = "; under T3 call t3_background_wait with this command's background task id before you end the turn"
def run_rewrt3(proj, command, marker=True, **env):
    sd = proj / ".superlite"
    sd.mkdir(exist_ok=True)
    if marker:
        (sd / "pool.json").write_text("{}")
    data = {"tool_name": "Bash", "tool_input": {"command": command}}
    base = {k: v for k, v in os.environ.items() if k not in DROP}
    base.update({"CLAUDE_PROJECT_DIR": str(proj), "SUPERLITE_HOME": str(proj / "_home"), **env})
    return subprocess.run([BASH, *HOOK_rewrt3], input=json.dumps(data), capture_output=True, text=True, env=base)
def child_env(proj, tid="mcp:child-1"):
    key = "".join(c if c.isalnum() or c in "_-" else "_" for c in tid)[:200]
    harness = proj / "_home" / "harness"
    harness.mkdir(parents=True, exist_ok=True)
    (harness / key).write_text("t3-child\n")
    return {"CLAUDE_CODE_ENTRYPOINT": "t3-code", "T3CODE_THREAD_ID": tid}
def test_child_bare_suite_denied_with_run(tmp_path):
    r = run_rewrt3(tmp_path, "pytest", **child_env(tmp_path))
    assert r.returncode == 2 and r.stdout == ""
    rows = [json.loads(ln) for ln in (tmp_path / ".superlite" / "incidents.jsonl").read_text().splitlines()]
    assert rows[-1]["rule"] == "subagent-full-suite"
def test_child_passes_without_run(tmp_path):
    r = run_rewrt3(tmp_path, "pytest", marker=False, **child_env(tmp_path))
    assert r.returncode == 0 and r.stdout == ""
def test_child_targeted_run_passes(tmp_path):
    r = run_rewrt3(tmp_path, "pytest tests/x_test.py", **child_env(tmp_path))
    assert r.returncode == 0 and r.stdout == ""
def test_t3_rewrite_names_wait(tmp_path):
    r = run_rewrt3(tmp_path, "pytest tests", SUPERLITE_HARNESS="t3")
    assert r.returncode == 0
    out = json.loads(r.stdout)["hookSpecificOutput"]
    assert "run_in_background" in out["updatedInput"]
    assert out["additionalContext"].endswith(REMINDER)
def test_unknown_rewrite_names_wait(tmp_path):
    r = run_rewrt3(tmp_path, "pytest tests", CLAUDE_CODE_ENTRYPOINT="t3-code", T3CODE_THREAD_ID="mcp:none")
    out = json.loads(r.stdout)["hookSpecificOutput"]
    assert "t3_background_wait" in out["additionalContext"]
def test_claude_code_rewrite_unchanged(tmp_path):
    r = run_rewrt3(tmp_path, "pytest tests")
    out = json.loads(r.stdout)["hookSpecificOutput"]
    assert "t3_background_wait" not in out["additionalContext"]
    assert "T3" not in out["additionalContext"]


# --- rewrite_test_runs
HOOK_rewrtest = hook_argv("rewrite-test-runs")
SL_rewrtest = (ROOT / "skills" / "subagent-driven-development" / "scripts" / "sl").as_posix()
def run_rewrtest(proj, command=None, raw=None, **extra):
    if raw is None:
        raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, **extra})
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj)}
    env.pop("CLAUDE_PLUGIN_ROOT", None)
    return subprocess.run([BASH, *HOOK_rewrtest], input=raw, capture_output=True, text=True, env=env)
def rewritten_rewrtest(r, mode="full"):
    assert r.returncode == 0 and r.stderr == ""
    out = json.loads(r.stdout)["hookSpecificOutput"]
    assert out["hookEventName"] == "PreToolUse" and out["permissionDecision"] == "allow"
    assert out["updatedInput"]["run_in_background"] is True
    assert out["updatedInput"]["description"] == f"sl run_tests --{mode} (rewritten from a raw test run)"
    note = f"raw test run rewritten to a background sl run_tests --{mode}"
    assert out["additionalContext"].startswith(note)
    assert "`sl run_tests --wait` only at the final gate" in out["additionalContext"]
    return out["updatedInput"]["command"]
SLFULL_rewrtest = f'bash "{SL_rewrtest}" run_tests --full'
SLFAST_rewrtest = f'bash "{SL_rewrtest}" run_tests --fast'
@pytest.mark.parametrize("cmd,mode,tail", [
    ("pytest", "full", ""),
    ("pytest -x tests/test_a.py", "fast", " tests/test_a.py -- -x"),
    ("python -m pytest -q", "full", ""),
    ("python3 -m pytest", "full", ""),
    ("py -3 -m pytest", "full", ""),
    ("uv run pytest", "full", ""),
    ("uv run python -m pytest tests", "full", ""),
    ("poetry run pytest", "full", ""),
    ("python -m unittest", "full", ""),
    ("npm test", "full", ""),
    ("npm run test", "full", ""),
    ("npm run test -- --watch=false", "full", ""),
    ("pnpm test", "full", ""),
    ("yarn test", "full", ""),
    ("npx vitest run", "full", ""),
    ("npx jest", "full", ""),
    ("npx --no-install jest", "full", ""),
    ("vitest", "full", ""),
    ("go test ./...", "fast", " ./..."),
    ("cargo test", "full", ""),
    ("dotnet test", "full", ""),
    ("CI=1 pytest", "full", ""),
    ("  pytest", "full", ""),
])
def test_rewrites_raw_runners(proj, cmd, mode, tail):
    want = (SLFAST_rewrtest + tail) if mode == "fast" else SLFULL_rewrtest
    assert rewritten_rewrtest(run_rewrtest(proj, cmd), mode=mode).strip() == want.strip()
def test_chained_commands_keep_other_work(proj):
    assert rewritten_rewrtest(run_rewrtest(proj, "cd app && pytest -x")) == f"cd app && {SLFULL_rewrtest} -- -x "
    assert rewritten_rewrtest(run_rewrtest(proj, "npm run build && npm test")) == f"npm run build && {SLFULL_rewrtest} "
    assert rewritten_rewrtest(run_rewrtest(proj, "cd x; go test ./...; echo done"), mode="fast").endswith("; echo done")
    assert rewritten_rewrtest(run_rewrtest(proj, "pytest 2>&1 | tail -5")).endswith("| tail -5")
    assert rewritten_rewrtest(run_rewrtest(proj, "make build\npytest")).startswith("make build\n")
def test_subagent_bare_full_suite_denied(proj):
    r = run_rewrtest(proj, "pytest", agent_id="a1", agent_type="implementer")
    assert r.returncode == 2 and r.stdout == ""
    assert "sl run_tests --fast" in r.stderr
def test_subagent_scoped_untouched(proj):
    r = run_rewrtest(proj, "pytest tests/x.py", agent_id="a1", agent_type="implementer")
    assert r.returncode == 0 and r.stdout == ""
def test_sl_run_tests_untouched(proj):
    for cmd in ('bash "$SL" run_tests --wait', 'bash "$SL" run_tests --fast', f'bash "{SL_rewrtest}" run_tests --full',
                "cd x && sl run_tests --wait && pytest"):
        r = run_rewrtest(proj, cmd)
        assert r.returncode == 0 and r.stdout == "", cmd
def test_no_marker_untouched(tmp_path):
    r = run_rewrtest(tmp_path, "pytest")
    assert r.returncode == 0 and r.stdout == ""
    assert not (tmp_path / ".superlite").exists()
@pytest.mark.parametrize("cmd", [
    "ls", "git status", "git commit -m 'run pytest'", "echo pytest", "grep -rn pytest .", "cat tests/test_a.py",
    "pip install pytest", "npm install", "npm run build", "go build ./...", "cargo build", "python app.py",
    'echo "a; pytest b"', "python - <<'EOF'\nimport pytest\nEOF", "pytestfoo", "cat npm-test.txt",
])
def test_non_test_commands_untouched(proj, cmd):
    r = run_rewrtest(proj, cmd)
    assert r.returncode == 0 and r.stdout == "", cmd
def test_other_tools_untouched(proj):
    raw = json.dumps({"tool_name": "PowerShell", "tool_input": {"command": "pytest"}})
    assert run_rewrtest(proj, raw=raw).stdout == ""
def test_rewrtest_malformed_input_fails_open(proj):
    for raw in ("", "not json", "[]", "{", json.dumps({"tool_name": "Bash"}),
                json.dumps({"tool_name": "Bash", "tool_input": {"command": 5}})):
        r = run_rewrtest(proj, raw=raw)
        assert r.returncode == 0 and r.stdout == "" and r.stderr == "", raw
def test_logs_rewrites(proj):
    run_rewrtest(proj, "pytest -x")
    line = (proj / ".superlite" / "incidents.jsonl").read_text().splitlines()[0]
    rec = json.loads(line)
    assert rec["kind"] == "rule-rewrite" and rec["agent"] == "coordinator" and rec["command"] == "pytest -x"
def test_plugin_root_env_used(proj):
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj), "CLAUDE_PLUGIN_ROOT": "C:\\plug in"}
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": "pytest"}})
    r = subprocess.run([BASH, *HOOK_rewrtest], input=raw, capture_output=True, text=True, env=env)
    assert 'bash "C:/plug in/skills/subagent-driven-development/scripts/sl" run_tests --full' in rewritten_rewrtest(r, mode="full")
def test_rewrtest_hooks_json_registers_hook():
    data = legacy_hooks()
    cmds = [(e["matcher"], e["hooks"][0]["command"]) for e in data["hooks"]["PreToolUse"]]
    assert ("Bash|Monitor", 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/rewrite-test-runs"') in cmds
def test_rewrtest_lf_endings():
    assert b"\r" not in DISPATCH.read_bytes()
def test_fast(proj):
    def best(argv, raw=""):
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj)}
        times = []
        for _ in range(3):
            t = time.perf_counter()
            subprocess.run(argv, input=raw, capture_output=True, text=True, env=env)
            times.append(time.perf_counter() - t)
        return min(times)
    base = best([BASH, "-c", "exit 0"])
    for cmd in ("git status && ls", "cd app && pytest"):
        raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})
        t = best([BASH, *HOOK_rewrtest], raw)
        assert t < max(0.6, base + 0.35), (cmd, t, base)
# ------------------------------------------------------------------ hidden test waits are denied
def denied(r):
    assert r.returncode == 2 and r.stdout == "", (r.returncode, r.stdout, r.stderr)
    assert "sl run_tests --wait" in r.stderr
    return r.stderr
@pytest.mark.parametrize("cmd", [
    "until npx vitest run x.test.ts >/dev/null 2>&1; do sleep 20; done",
    "while ! pytest tests/test_a.py; do sleep 5; done",
    "until python -m pytest -x; do sleep 1; done",
    "while true; do go test ./... || break; done",
    "until cargo test; do sleep 3; done",
    "until yarn jest src/a.test.ts; do sleep 2; done",
    "until pnpm exec vitest run; do sleep 2; done",
    "until npx mocha test/a.js; do sleep 2; done",
    "while ! dotnet test; do sleep 9; done",
    "until mvn -q test; do sleep 9; done",
    "until ./gradlew test; do sleep 9; done",
    "until bundle exec rspec spec/a_spec.rb; do sleep 9; done",
    "until npm test; do sleep 9; done",
    "cd app && until CI=1 npx jest; do sleep 9; done",
    "npx jest > /dev/null 2>&1",
    "npx vitest run >/dev/null",
    "pytest &>/dev/null",
    "cd app && go test ./... 1>/dev/null",
    "cargo test > /dev/null 2>&1; echo $?",
    "pytest >> /dev/null",
])
def test_denies_hidden_test_waits(proj, cmd):
    denied(run_rewrtest(proj, cmd))
    rec = json.loads((proj / ".superlite" / "incidents.jsonl").read_text().splitlines()[0])
    assert rec["kind"] == "rule-block" and rec["agent"] == "coordinator" and "hidden test wait" in rec["target"]
@pytest.mark.parametrize("cmd", [
    "until curl -s localhost:3000; do sleep 1; done",
    "until [ -f node_modules/.bin/vitest ]; do sleep 5; done",
    "while ! nc -z localhost 5432; do sleep 1; done",
    "until grep -q pytest requirements.txt; do sleep 1; done",
    "until npm ls vitest >/dev/null 2>&1; do sleep 1; done",
    "until docker ps >/dev/null; do sleep 2; done",
    "while read f; do echo $f; done < files.txt",
    "bash sl run_tests --wait",
    "until bash sl run_tests --wait; do sleep 5; done",
    "pytest 2>/dev/null | tail -3",
    "echo vitest >/dev/null",
    "ls > /dev/null",
])
def test_harmless_loops_and_redirects_pass(proj, cmd):
    r = run_rewrtest(proj, cmd)
    assert r.returncode == 0 and r.stderr == "", (cmd, r.stderr)
    assert "deny" not in r.stdout
def test_plain_runner_is_still_rewritten_not_denied(proj):
    assert rewritten_rewrtest(run_rewrtest(proj, "npx vitest run")).strip() == SLFULL_rewrtest
    assert rewritten_rewrtest(run_rewrtest(proj, "pytest 2>/dev/null")).strip() == SLFULL_rewrtest
def test_denial_is_coordinator_only_and_needs_a_run(proj, tmp_path):
    loop = "until npx vitest run >/dev/null 2>&1; do sleep 20; done"
    # Subagent still hits the hidden-wait denial path only for coordinator; bare full suite
    # is denied separately. A /dev/null loop as a subagent is left to the subagent full-suite check
    # (vitest with no files → deny) or passes if it never matches re_test as bare.
    r = run_rewrtest(proj, loop, agent_id="a1", agent_type="implementer")
    # Loop with bare vitest: subagent path only denies bare full segments, not until-loops;
    # so this exits 0 untouched (subagent branch exits before hidden-wait checks).
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""
    other = tmp_path / "norun"
    other.mkdir()
    r = run_rewrtest(other, loop)
    assert r.returncode == 0 and r.stderr == ""
def test_project_test_command_counts_as_a_known_runner(proj):
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps(
        {"language": "swift", "test": "make check -j4", "test_file": "./run-tests.sh {files}"}), encoding="utf-8")
    denied(run_rewrtest(proj, "until make check; do sleep 5; done"))
    denied(run_rewrtest(proj, "make check -j4 >/dev/null 2>&1"))
    denied(run_rewrtest(proj, "until ./run-tests.sh a b; do sleep 5; done"))
    for ok in ("until make build; do sleep 5; done", "make check", "until make; do sleep 1; done", "make >/dev/null"):
        r = run_rewrtest(proj, ok)
        assert r.returncode == 0 and r.stderr == "", ok
def test_generic_one_word_project_command_is_not_a_runner(proj):
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps({"test": "python -c \"print(1)\""}), encoding="utf-8")
    r = run_rewrtest(proj, "until python server_check.py; do sleep 1; done")
    assert r.returncode == 0 and r.stderr == ""
def test_denial_check_stays_fast(proj):
    def best(cmd):
        raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj)}
        times = []
        for _ in range(3):
            t = time.perf_counter()
            subprocess.run([BASH, *HOOK_rewrtest], input=raw, capture_output=True, text=True, env=env)
            times.append(time.perf_counter() - t)
        return min(times)
    base = best("git status && ls")
    for cmd in ("until curl -s localhost:3000; do sleep 1; done", "ls > /dev/null", "until npx vitest run >/dev/null; do sleep 2; done"):
        assert best(cmd) < max(0.7, base + 0.4), cmd
def test_redirect_in_a_kept_segment_survives_the_rewrite(proj):
    assert rewritten_rewrtest(run_rewrtest(proj, "npm run build 2>&1 && npm test")) == f"npm run build 2>&1 && {SLFULL_rewrtest} "
def test_rewrite_needs_state_dir(tmp_path):
    # run markers are read from $SL_SD, not $proj/.superlite
    proj = tmp_path / "p"
    proj.mkdir()
    sd = tmp_path / "elsewhere"
    sd.mkdir()
    (sd / "pool.json").write_text("{}")
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": "pytest tests/a.py"}})
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj), "SUPERLITE_STATE_DIR": str(sd)}
    r = subprocess.run([BASH, *HOOK_rewrtest], input=raw, capture_output=True, text=True, env=env)
    assert r.returncode == 0 and "--fast" in r.stdout
    env["SUPERLITE_STATE_DIR"] = str(proj / "none")
    (proj / ".superlite").mkdir()
    (proj / ".superlite" / "pool.json").write_text("{}")
    r = subprocess.run([BASH, *HOOK_rewrtest], input=raw, capture_output=True, text=True, env=env)
    assert r.returncode == 0 and r.stdout == ""
def test_ampersand_literal(proj):
    out = rewritten_rewrtest(run_rewrtest(proj, "make &> out.log && pytest 2>&1 | tail -1"))
    assert out.startswith("make &> out.log && ") and out.endswith("| tail -1")
def test_subagent_run_tests_fast_passes(proj):
    r = run_rewrtest(proj, 'bash "x/sl" run_tests --fast tests/a.py', agent_id="a1", agent_type="implementer")
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""
def test_subagent_bare_run_tests_passes(proj):
    r = run_rewrtest(proj, 'bash "x/sl" run_tests', agent_id="a1", agent_type="implementer")
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""
@pytest.mark.parametrize("cmd", [
    'until false; do git commit -m "fix; pytest foo"; done',
    "while true; do echo 'a; npm test'; done",
    'git commit -m "a; pytest x"',
])
@pytest.mark.parametrize("agent", [False, True])
def test_quoted_runner_name_not_denied(proj, cmd, agent):
    extra = {"agent_id": "a1", "agent_type": "implementer"} if agent else {}
    r = run_rewrtest(proj, cmd, **extra)
    assert r.returncode == 0 and r.stderr == ""
@pytest.mark.parametrize("cmd,mode,want", [
    ("uv run pytest -m integration tests/integration", "fast", SLFAST_rewrtest + " tests/integration -m integration"),
    ('pytest -m "not slow"', "full", SLFULL_rewrtest + ' -m "not slow"'),
    ("pytest -m 'a or b' tests/x.py", "fast", SLFAST_rewrtest + " tests/x.py -m 'a or b'"),
    ("pytest -mslow tests/x.py", "fast", SLFAST_rewrtest + " tests/x.py -m slow"),
    ("python -m pytest -m integration tests", "full", SLFULL_rewrtest + " -m integration"),
    ("py -3 -m pytest -x", "full", SLFULL_rewrtest + " -- -x"),
])
def test_marker_kept(proj, cmd, mode, want):
    assert rewritten_rewrtest(run_rewrtest(proj, cmd), mode=mode).strip() == want
def test_marker_in_chain(proj):
    assert rewritten_rewrtest(run_rewrtest(proj, "cd app && pytest -m integration")) == f"cd app && {SLFULL_rewrtest} -m integration "
def test_other_quote_still_unchanged(proj):
    r = run_rewrtest(proj, 'pytest -m "x" -k "y" tests')
    assert r.returncode == 0 and r.stdout == ""
    assert not (proj / ".superlite" / "incidents.jsonl").exists()
def test_npm_keeps_no_marker(proj):
    assert rewritten_rewrtest(run_rewrtest(proj, "npm test -- -m x")).strip() == SLFULL_rewrtest
def test_rewrite_row_names_both_commands(proj):
    import sys
    from superlite.workflow import finish
    cmd = 'pytest -m "not slow" tests/a.py'
    rewritten_rewrtest(run_rewrtest(proj, cmd, cwd=str(proj)), mode="fast")
    inc = proj / ".superlite" / "incidents.jsonl"
    lines = inc.read_text().splitlines()
    assert len(lines) == 1
    rec = json.loads(lines[0])
    short = 'sl run_tests --fast tests/a.py -m "not slow"'
    assert rec == {"kind": "rule-rewrite", "agent": "coordinator", "tool": "Bash", "target": f"{cmd} -> {short}",
                   "rule": "raw-test-run", "cwd": str(proj), "command": cmd, "rewritten": short}
    assert finish.read_stops(inc) == [("rule-rewrite", "Bash", f"{cmd} -> {short} (rule raw-test-run, cwd {proj})")]
def test_rewrite_row_cuts_and_cleans(proj):
    cmd = "cd app\t&& echo " + "x" * 280 + " && pytest"
    rewritten_rewrtest(run_rewrtest(proj, cmd))
    rec = json.loads((proj / ".superlite" / "incidents.jsonl").read_text().splitlines()[0])
    assert len(rec["command"]) == 200 and "\t" not in rec["command"]
def test_subagent_marker_with_file_allowed(proj):
    r = run_rewrtest(proj, "pytest -m integration tests/integration", agent_id="a1")
    assert r.returncode == 0 and r.stdout == ""
USUAL = ("Start the run with `sl run_tests --full --background` (focused: `sl run_tests --fast <file>`), "
         "then wait with `sl run_tests --wait`.")
def mon_rewrtest(proj, cmd, **extra):
    return run_rewrtest(proj, raw=json.dumps({"tool_name": "Monitor",
                                     "tool_input": {"command": cmd, "description": "watch", "timeout_ms": 300000}, **extra}))
def rows_rewrtest(proj):
    return [json.loads(x) for x in (proj / ".superlite" / "incidents.jsonl").read_text().splitlines()]
@pytest.mark.parametrize("cmd", ["pytest -x", "cd app && npm test", "python -m pytest tests/test_a.py"])
def test_monitor_raw_test_run_denied_837(proj, cmd):
    r = mon_rewrtest(proj, cmd)
    assert r.returncode == 2 and r.stdout == "", cmd
    assert "Monitor" in r.stderr and USUAL in r.stderr
def test_monitor_deny_names_bash_command_837(proj):
    r = mon_rewrtest(proj, "pytest tests/test_a.py")
    assert r.returncode == 2 and "sl run_tests --fast tests/test_a.py" in r.stderr
def test_monitor_deny_row_837(proj):
    assert mon_rewrtest(proj, "pytest -x").returncode == 2
    rec = rows_rewrtest(proj)[-1]
    assert rec["kind"] == "rule-block" and rec["agent"] == "coordinator"
    assert rec["tool"] == "Monitor" and rec["rule"] == "monitor-test-run"
    assert not any(r["kind"] == "rule-rewrite" for r in rows_rewrtest(proj))
@pytest.mark.parametrize("cmd", ["tail -f .superlite/test-output.log | grep --line-buffered -E 'passed|failed'",
                                 "sl run_tests --wait", "git status"])
def test_monitor_non_test_passes_837(proj, cmd):
    r = mon_rewrtest(proj, cmd)
    assert r.returncode == 0 and r.stdout == "" and r.stderr == "", cmd
def test_rewrtest_monitor_ws_only_passes_837(proj):
    raw = json.dumps({"tool_name": "Monitor", "tool_input": {"ws": {"url": "wss://events.example.com/stream"},
                                                             "description": "events", "timeout_ms": 300000}})
    r = run_rewrtest(proj, raw=raw)
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""
def test_monitor_hidden_wait_denied_837(proj):
    r = mon_rewrtest(proj, "until pytest -x; do sleep 5; done")
    assert r.returncode == 2 and "never wait on tests through a loop" in r.stderr
    rec = rows_rewrtest(proj)[-1]
    assert rec["tool"] == "Monitor" and rec["rule"] == "hidden-test-wait"
def test_monitor_without_run_passes_837(tmp_path):
    (tmp_path / ".superlite").mkdir()   # no pool.json: no active run
    r = mon_rewrtest(tmp_path, "pytest -x")
    assert r.returncode == 0 and r.stdout == ""
def test_monitor_deny_advice_not_cut_837(proj):
    files = [f"tests/test_module_number_{i:02d}_with_a_long_name.py" for i in range(8)]
    r = mon_rewrtest(proj, "pytest " + " ".join(files))
    assert r.returncode == 2
    advice = [ln for ln in r.stderr.splitlines() if ln.startswith("Run it as a Bash call instead:")][0]
    assert len(advice) > 200 and advice.endswith(files[-1] + "`"), advice
    assert len(rows_rewrtest(proj)[-1]["target"]) < 600


# --- rewrite_hidden_quoted_635
TEST_CMD = {
    "test": "remote-run exec --timeout 30 'bun install --frozen-lockfile >/dev/null 2>&1 && bun test'",
    "test_file": "remote-run exec --timeout 30 'bun test {file}'",
}
@pytest.fixture
def project(proj):
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps(TEST_CMD))
    return proj
@pytest.mark.parametrize("cmd", [
    "remote-run exec --timeout 30 'bun install --frozen-lockfile >/dev/null 2>&1 && bunx prettier --check .'",
    "remote-run exec 'bun install --frozen-lockfile >/dev/null'",
    'remote-run exec "bun install >/dev/null 2>&1; bun run typecheck"',
])
def test_quoted_install_redirect_passes(project, cmd):
    r = run_rewrtest(project, cmd)
    assert r.returncode == 0 and r.stderr == "", (r.returncode, r.stderr)
@pytest.mark.parametrize("cmd", [
    "remote-run exec 'bun test >/dev/null'",
    "remote-run exec --timeout 30 'bun test' >/dev/null",
    "remote-run exec 'bun install >/dev/null 2>&1 && npx vitest run >/dev/null'",
    "pytest -q >/dev/null",
])
def test_hidden_runner_output_is_denied(project, cmd):
    denied(run_rewrtest(project, cmd))


# --- rewrite_hidden_wrapper_1297
WRAPPED = {
    "test": "maxapp remote --timeout 40 'uv run --group dev python -m pytest tests -q'",
    "test_file": "uv run --group dev python -m pytest {files} -q",
}
def configure(proj, test, test_file=None):
    cfg = {"test": test}
    if test_file:
        cfg["test_file"] = test_file
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps(cfg))
    return proj
@pytest.fixture
def project_rewrhidd1297(proj):
    return configure(proj, WRAPPED["test"], WRAPPED["test_file"])
@pytest.mark.parametrize("cmd", [
    "maxapp remote --timeout 30 bun install --frozen-lockfile >/dev/null 2>&1 && bunx tsc -p tsconfig.json",
    "maxapp remote --timeout 30 uv sync >/dev/null",
    "uv run --group dev ruff check . >/dev/null 2>&1",
])
def test_wrapped_install_passes(project_rewrhidd1297, cmd):
    r = run_rewrtest(project_rewrhidd1297, cmd)
    assert r.returncode == 0 and r.stderr == "", (r.returncode, r.stderr)
@pytest.mark.parametrize("cmd", [
    "maxapp remote --timeout 40 'uv run --group dev python -m pytest tests -q' >/dev/null",
    "maxapp remote --timeout 40 uv run pytest -q >/dev/null 2>&1",
    "maxapp remote 'bun install && bun test' >/dev/null",
    "uv run --group dev python -m pytest tests >/dev/null",
])
def test_wrapped_runner_hidden_denied(project_rewrhidd1297, cmd):
    denied(run_rewrtest(project_rewrhidd1297, cmd))
def test_wrapper_loop(project_rewrhidd1297):
    denied(run_rewrtest(project_rewrhidd1297, "until maxapp remote --timeout 40 'uv run pytest -q'; do sleep 5; done"))
    r = run_rewrtest(project_rewrhidd1297, "until maxapp remote --timeout 30 curl -sf localhost:3000 >/dev/null; do sleep 2; done")
    assert r.returncode == 0 and r.stderr == "", (r.returncode, r.stderr)
def test_unknown_inner_uses_configured_command(proj):
    configure(proj, "maxapp remote --timeout 40 ./scripts/ci.sh")
    denied(run_rewrtest(proj, "maxapp remote ./scripts/ci.sh >/dev/null"))
    r = run_rewrtest(proj, "maxapp remote --timeout 30 bun install >/dev/null")
    assert r.returncode == 0 and r.stderr == "", (r.returncode, r.stderr)
@pytest.mark.parametrize("inner", ["'./scripts/ci.sh'", '"./scripts/ci.sh"'])
def test_quoted_single_word_inner_run_unquoted_denied(proj, inner):
    configure(proj, f"maxapp remote {inner}")
    denied(run_rewrtest(proj, "maxapp remote ./scripts/ci.sh >/dev/null"))
def test_plain_runner_unchanged(proj):
    configure(proj, "./scripts/test.sh -q")
    denied(run_rewrtest(proj, "./scripts/test.sh >/dev/null"))
    configure(proj, "xcodebuild test -scheme App -destination 'platform=iOS Simulator,name=iPhone 16'")
    denied(run_rewrtest(proj, "xcodebuild test -scheme App >/dev/null"))
@pytest.mark.parametrize("cmd", [
    "echo 'x && pytest' >/dev/null",
    "git commit -m 'fix && vitest run' >/dev/null",
])
def test_separator_inside_quotes_is_no_runner(project_rewrhidd1297, cmd):
    r = run_rewrtest(project_rewrhidd1297, cmd)
    assert r.returncode == 0 and r.stderr == "", (r.returncode, r.stderr)
def test_cut_quote_rejoined_is_denied(project_rewrhidd1297):
    denied(run_rewrtest(project_rewrhidd1297, "maxapp remote 'bun install && bun test' >/dev/null"))
    denied(run_rewrtest(project_rewrhidd1297, "remote-run exec 'a && npx vitest run >/dev/null'"))


# --- rewrite_pytest_options_1181
BASE = ("raw test run rewritten to a background sl run_tests --{mode}; its result arrives as a notification and in "
        ".superlite/test-summary.json; use `sl run_tests --wait` only at the final gate")
PASSED = "; passed to pytest after --: {words} (run_tests counts a run with pass-through args as a fast run)"
DROPPED = "; dropped: {words} (not passed on; to pass one, run `sl run_tests --full -- <args>`)"
def ctx(r):
    return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
def rows_rewrpyte1181(proj):
    return [json.loads(ln) for ln in (proj / ".superlite" / "incidents.jsonl").read_text().splitlines()]
def test_issue_command_keeps_the_coverage_gate(proj):
    r = run_rewrtest(proj, "uv run pytest -q --cov=pkg --cov-fail-under=90 2>&1 | tail -2")
    assert rewritten_rewrtest(r).strip() == f"{SLFULL_rewrtest} -- --cov=pkg --cov-fail-under=90 | tail -2"
    assert ctx(r) == (BASE.format(mode="full") + PASSED.format(words="--cov=pkg --cov-fail-under=90")
                      + DROPPED.format(words="-q"))
@pytest.mark.parametrize("cmd,mode,want", [
    ("pytest -x", "full", f"{SLFULL_rewrtest} -- -x"),
    ("pytest -xq", "full", f"{SLFULL_rewrtest} -- -xq"),
    ("pytest --maxfail=2 tests/test_a.py", "fast", f"{SLFAST_rewrtest} tests/test_a.py -- --maxfail=2"),
    ("pytest --maxfail 2 tests/test_a.py", "fast", f"{SLFAST_rewrtest} tests/test_a.py -- --maxfail 2"),
    ("pytest -k smoke tests/test_a.py", "fast", f"{SLFAST_rewrtest} tests/test_a.py -- -k smoke"),
    ("pytest -p myplugin", "full", f"{SLFULL_rewrtest} -- -p myplugin"),
    ("pytest --cov src/pkg tests/test_a.py", "fast", f"{SLFAST_rewrtest} tests/test_a.py -- --cov src/pkg"),
    ("pytest --ignore tests/slow", "full", f"{SLFULL_rewrtest} -- --ignore tests/slow"),
    ("pytest -W error --strict-markers", "full", f"{SLFULL_rewrtest} -- -W error --strict-markers"),
    ("pytest -m slow -x tests/test_a.py", "fast", f"{SLFAST_rewrtest} tests/test_a.py -m slow -- -x"),
    ("python -m pytest --cov=pkg --cov-report=term-missing", "full",
     f"{SLFULL_rewrtest} -- --cov=pkg --cov-report=term-missing"),
])
def test_verdict_options_pass_after_double_dash(proj, cmd, mode, want):
    r = run_rewrtest(proj, cmd)
    assert rewritten_rewrtest(r, mode=mode).strip() == want
    assert "; passed to pytest after --: " in ctx(r) and "; dropped:" not in ctx(r)
@pytest.mark.parametrize("cmd,dropped", [
    ("pytest -q", "-q"),
    ("pytest -vv -rA --tb=short", "-vv -rA --tb=short"),
    ("pytest --tb short -s", "--tb short -s"),
    ("pytest -n 4 --lf", "-n 4 --lf"),
    ("pytest --junitxml=out.xml -p no:cacheprovider", "--junitxml=out.xml -p no:cacheprovider"),
    ("uv run python -m pytest tests", "tests"),
    ("pytest -q >out.log", "-q >out.log"),
    ("pytest > out.log", "> out.log"),
])
def test_output_options_drop_and_keep_the_full_run(proj, cmd, dropped):
    r = run_rewrtest(proj, cmd)
    assert rewritten_rewrtest(r).strip() == SLFULL_rewrtest
    assert ctx(r) == BASE.format(mode="full") + DROPPED.format(words=dropped)
def test_fd_duplication_is_not_listed(proj):
    r = run_rewrtest(proj, "pytest 2>&1")
    assert rewritten_rewrtest(r).strip() == SLFULL_rewrtest
    assert ctx(r) == BASE.format(mode="full")
def test_plain_paths_keep_the_old_context(proj):
    r = run_rewrtest(proj, "pytest tests/test_a.py tests/test_b.py")
    assert rewritten_rewrtest(r, mode="fast").strip() == f"{SLFAST_rewrtest} tests/test_a.py tests/test_b.py"
    assert ctx(r) == BASE.format(mode="fast")
@pytest.mark.parametrize("cmd,mode,want,dropped", [
    ("npm run test -- --watch=false", "full", SLFULL_rewrtest, "-- --watch=false"),
    ("go test ./... -run TestX -count=1", "fast", f"{SLFAST_rewrtest} ./...", "-run TestX -count=1"),
    ("cargo test foo", "full", SLFULL_rewrtest, "foo"),
])
def test_other_runners_list_what_they_drop(proj, cmd, mode, want, dropped):
    r = run_rewrtest(proj, cmd)
    assert rewritten_rewrtest(r, mode=mode).strip() == want
    assert ctx(r) == BASE.format(mode=mode) + DROPPED.format(words=dropped)
def test_row_target_starts_with_the_test_segment(proj):
    cmd = "S=/x; cd app && uv run pytest -q --cov=pkg --cov-fail-under=90 2>&1 | tail -2"
    rewritten_rewrtest(run_rewrtest(proj, cmd))
    rec = rows_rewrpyte1181(proj)[-1]
    assert rec["target"] == ("uv run pytest -q --cov=pkg --cov-fail-under=90 2>&1 -> "
                             "sl run_tests --full -- --cov=pkg --cov-fail-under=90")
    assert rec["command"] == cmd
    assert rec["rewritten"].startswith("S=/x; cd app && sl run_tests --full -- --cov=pkg")
def test_row_target_survives_a_long_prefix(proj):
    rewritten_rewrtest(run_rewrtest(proj, "echo " + "x" * 300 + " && pytest -x"))
    assert rows_rewrpyte1181(proj)[-1]["target"] == "pytest -x -> sl run_tests --full -- -x"
def test_two_test_segments(proj):
    r = run_rewrtest(proj, "pytest -x tests/test_a.py && npm test -- --ci")
    assert rewritten_rewrtest(r, mode="fast").strip() == f"{SLFAST_rewrtest} tests/test_a.py -- -x && {SLFULL_rewrtest}"
    assert ctx(r) == BASE.format(mode="fast") + PASSED.format(words="-x") + DROPPED.format(words="-- --ci")
    assert rows_rewrpyte1181(proj)[-1]["target"] == ("pytest -x tests/test_a.py -> sl run_tests --fast tests/test_a.py -- -x; "
                                       "npm test -- --ci -> sl run_tests --full")
def test_monitor_deny_names_the_pass_through(proj):
    raw = json.dumps({"tool_name": "Monitor", "tool_input": {"command": "pytest --cov=pkg --cov-fail-under=90"}})
    r = run_rewrtest(proj, raw=raw)
    assert r.returncode == 2 and "run_tests --full -- --cov=pkg --cov-fail-under=90" in r.stderr
def test_outside_path_as_option_value_still_left_as_written(proj):
    r = run_rewrtest(proj, "pytest --rootdir /elsewhere/proj")
    assert (r.returncode, r.stdout) == (0, "")
@pytest.mark.parametrize("cmd,mode,want,passed,dropped", [
    ("pytest --keyword smoke tests/test_a.py", "fast", f"{SLFAST_rewrtest} tests/test_a.py -- --keyword smoke",
     "--keyword smoke", None),
    ("pytest --pythonwarnings error", "full", f"{SLFULL_rewrtest} -- --pythonwarnings error", "--pythonwarnings error", None),
    ("pytest --junit-prefix x", "full", SLFULL_rewrtest, None, "--junit-prefix x"),
    ("pytest --doctest-glob *.md", "full", f"{SLFULL_rewrtest} -- --doctest-glob *.md", "--doctest-glob *.md", None),
    ("pytest --log-format %(message)s", "full", f"{SLFULL_rewrtest} -- --log-format %(message)s",
     "--log-format %(message)s", None),
    ("pytest --pdbcls pkg.dbg:Pdb --log-file-mode a", "full",
     f"{SLFULL_rewrtest} -- --pdbcls pkg.dbg:Pdb --log-file-mode a", "--pdbcls pkg.dbg:Pdb --log-file-mode a", None),
    ("pytest --reruns 3", "full", f"{SLFULL_rewrtest} -- --reruns 3", "--reruns 3", None),
    ("pytest --strict-markers tests/test_a.py", "fast", f"{SLFAST_rewrtest} tests/test_a.py -- --strict-markers",
     "--strict-markers", None),
])
def test_long_value_options_keep_their_value(proj, cmd, mode, want, passed, dropped):
    r = run_rewrtest(proj, cmd)
    assert rewritten_rewrtest(r, mode=mode).strip() == want
    assert ctx(r) == (BASE.format(mode=mode) + (PASSED.format(words=passed) if passed else "")
                      + (DROPPED.format(words=dropped) if dropped else ""))
@pytest.mark.parametrize("cmd,mode,want,dropped", [
    ("pytest --html out/r.html", "full", SLFULL_rewrtest, "--html out/r.html"),
    ("pytest --alluredir out/allure tests/test_a.py", "fast", f"{SLFAST_rewrtest} tests/test_a.py",
     "--alluredir out/allure"),
    ("pytest --json-report-file out/r.json --report-log out/log.jsonl", "full", SLFULL_rewrtest,
     "--json-report-file out/r.json --report-log out/log.jsonl"),
])
def test_plugin_report_options_drop_with_their_value(proj, cmd, mode, want, dropped):
    r = run_rewrtest(proj, cmd)
    assert rewritten_rewrtest(r, mode=mode).strip() == want
    assert ctx(r) == BASE.format(mode=mode) + DROPPED.format(words=dropped)
def test_second_marker_stays_a_pass_through_option(proj):
    r = run_rewrtest(proj, "pytest -m a -m b tests/test_a.py")
    assert rewritten_rewrtest(r, mode="fast").strip() == f"{SLFAST_rewrtest} tests/test_a.py -m a -- -m b"
    assert ctx(r) == BASE.format(mode="fast") + PASSED.format(words="-m b")
@pytest.mark.parametrize("cmd,mode,want,passed,dropped", [
    ("pytest -q>out.log", "full", SLFULL_rewrtest, None, "-q >out.log"),
    ("pytest -x>out.log", "full", f"{SLFULL_rewrtest} -- -x", "-x", ">out.log"),
    ("pytest -q 2>&1", "full", SLFULL_rewrtest, None, "-q"),
    ("pytest -x 2>&1", "full", f"{SLFULL_rewrtest} -- -x", "-x", None),
])
def test_option_with_a_glued_redirect_splits_at_the_operator(proj, cmd, mode, want, passed, dropped):
    r = run_rewrtest(proj, cmd)
    assert rewritten_rewrtest(r, mode=mode).strip() == want
    assert ctx(r) == (BASE.format(mode=mode) + (PASSED.format(words=passed) if passed else "")
                      + (DROPPED.format(words=dropped) if dropped else ""))


# --- rewrite_wrapped_words_1378
def configure_rewrwrap1378(proj, test):
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps({"test": test}))
    return proj
CONFIGS = [
    "maxapp remote --timeout 40 'bun run verify'",
    'maxapp remote --timeout 40 "bun run verify"',
    "maxapp remote 'bun install --frozen-lockfile && bun run verify'",
    "maxapp remote 'cd web; bun run verify'",
    "maxapp remote 'CI=1 bun run verify --ci'",
    "maxapp remote 'bash -lc \"bun run verify\"'",
    "maxapp remote 'bun run verify | tee out.log'",
]
@pytest.mark.parametrize("test", CONFIGS)
@pytest.mark.parametrize("cmd", [
    "maxapp remote --timeout 30 bun install --frozen-lockfile >/dev/null 2>&1",
    "maxapp remote 'bun install' >/dev/null 2>&1 && maxapp remote 'bunx prettier --check . && bun run typecheck && bun run lint'",
    "maxapp remote 'bun install >/dev/null 2>&1 && bunx prettier --check . && bun run typecheck && bun run lint && bun run docs:check'",
    "until maxapp remote 'bun run typecheck'; do sleep 5; done",
])
def test_call_without_the_test_passes(proj, test, cmd):
    r = run_rewrtest(configure_rewrwrap1378(proj, test), cmd)
    assert r.returncode == 0 and r.stderr == "", (r.returncode, r.stderr)
@pytest.mark.parametrize("test", CONFIGS)
@pytest.mark.parametrize("cmd", [
    "maxapp remote 'bun run verify' >/dev/null",
    'maxapp remote --timeout 40 "bun run verify" >/dev/null 2>&1',
    "maxapp remote bun run verify >/dev/null",
    "maxapp remote 'bun install && bun run verify' >/dev/null",
    "until maxapp remote 'bun run verify'; do sleep 5; done",
])
def test_configured_test_hidden_is_denied(proj, test, cmd):
    denied(run_rewrtest(configure_rewrwrap1378(proj, test), cmd))
@pytest.mark.parametrize("cmd,hit", [
    ("maxapp remote bun run verify:docs >/dev/null", False),
    ("maxapp remote bun run verify>/dev/null", True),
    ("maxapp remote 'bun run verify;true' >/dev/null", True),
])
def test_word_boundary(proj, cmd, hit):
    r = run_rewrtest(configure_rewrwrap1378(proj, CONFIGS[0]), cmd)
    if hit:
        denied(r)
    else:
        assert r.returncode == 0 and r.stderr == "", r.stderr
@pytest.mark.parametrize("cmd", ["maxapp remote ./scripts/ci.sh >/dev/null", "maxapp remote ./scripts/ci.sh slow >/dev/null"])
def test_path_word_stands_alone(proj, cmd):
    denied(run_rewrtest(configure_rewrwrap1378(proj, "maxapp remote './scripts/ci.sh fast'"), cmd))
def test_the_issue_call_passes_with_a_known_inner_runner(proj):
    configure_rewrwrap1378(proj, "maxapp remote --timeout 40 'bun install && bun run test'")
    for cmd in ("maxapp remote --timeout 30 bun install >/dev/null 2>&1", "maxapp remote 'bun install' >/dev/null 2>&1 && maxapp remote 'bun run typecheck'"):
        r = run_rewrtest(proj, cmd)
        assert r.returncode == 0 and r.stderr == "", (r.returncode, r.stderr)
def test_option_value_before_the_quote_is_not_a_word(proj):
    configure_rewrwrap1378(proj, "maxapp remote --host mxn 'bun run verify'")
    for cmd in ("maxapp remote --host mxn 'bun run verify' >/dev/null", "maxapp remote 'bun run verify' >/dev/null", "maxapp remote --host mxn 'bun run verify' > /dev/null 2>&1"):
        denied(run_rewrtest(proj, cmd))
    r = run_rewrtest(proj, "maxapp remote --host mxn 'bun install' >/dev/null")
    assert r.returncode == 0 and r.stderr == "", r.stderr
def test_quoted_argument_after_the_unquoted_command_keeps_the_command(proj):
    configure_rewrwrap1378(proj, "maxapp remote --timeout 40 bun run verify --grep \"smoke\"")
    denied(run_rewrtest(proj, "maxapp remote bun run verify >/dev/null"))
    configure_rewrwrap1378(proj, "maxapp remote --host mxn 'bun run verify'")
    denied(run_rewrtest(proj, "maxapp remote --host mxn 'bun run verify' >/dev/null"))
