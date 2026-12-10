import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from hook_cmd import DISPATCH, hook_argv

from superlite.hooks.dispatch import (
    legacy_hooks,  # the old per-script registration, rebuilt from hooks.json
)

ROOT = Path(__file__).resolve().parents[2]
HOOK = hook_argv("rewrite-test-runs")
_GIT_BASH = r"C:\Program Files\Git\bin\bash.exe"
BASH = _GIT_BASH if os.name == "nt" and os.path.exists(_GIT_BASH) else shutil.which("bash")
SL = (ROOT / "skills" / "subagent-driven-development" / "scripts" / "sl").as_posix()


@pytest.fixture
def proj(tmp_path):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "pool.json").write_text("{}")
    return tmp_path


def run(proj, command=None, raw=None, **extra):
    if raw is None:
        raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, **extra})
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj)}
    env.pop("CLAUDE_PLUGIN_ROOT", None)
    return subprocess.run([BASH, *HOOK], input=raw, capture_output=True, text=True, env=env)


def rewritten(r, mode="full"):
    assert r.returncode == 0 and r.stderr == ""
    out = json.loads(r.stdout)["hookSpecificOutput"]
    assert out["hookEventName"] == "PreToolUse" and out["permissionDecision"] == "allow"
    assert out["updatedInput"]["run_in_background"] is True
    assert out["updatedInput"]["description"] == f"sl run_tests --{mode} (rewritten from a raw test run)"
    note = f"raw test run rewritten to a background sl run_tests --{mode}"
    assert out["additionalContext"].startswith(note)
    assert "`sl run_tests --wait` only at the final gate" in out["additionalContext"]
    return out["updatedInput"]["command"]


SLFULL = f'bash "{SL}" run_tests --full'
SLFAST = f'bash "{SL}" run_tests --fast'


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
    want = (SLFAST + tail) if mode == "fast" else SLFULL
    assert rewritten(run(proj, cmd), mode=mode).strip() == want.strip()


def test_chained_commands_keep_other_work(proj):
    assert rewritten(run(proj, "cd app && pytest -x")) == f"cd app && {SLFULL} -- -x "
    assert rewritten(run(proj, "npm run build && npm test")) == f"npm run build && {SLFULL} "
    assert rewritten(run(proj, "cd x; go test ./...; echo done"), mode="fast").endswith("; echo done")
    assert rewritten(run(proj, "pytest 2>&1 | tail -5")).endswith("| tail -5")
    assert rewritten(run(proj, "make build\npytest")).startswith("make build\n")


def test_subagent_bare_full_suite_denied(proj):
    r = run(proj, "pytest", agent_id="a1", agent_type="implementer")
    assert r.returncode == 2 and r.stdout == ""
    assert "sl run_tests --fast" in r.stderr


def test_subagent_scoped_untouched(proj):
    r = run(proj, "pytest tests/x.py", agent_id="a1", agent_type="implementer")
    assert r.returncode == 0 and r.stdout == ""


def test_sl_run_tests_untouched(proj):
    for cmd in ('bash "$SL" run_tests --wait', 'bash "$SL" run_tests --fast', f'bash "{SL}" run_tests --full',
                "cd x && sl run_tests --wait && pytest"):
        r = run(proj, cmd)
        assert r.returncode == 0 and r.stdout == "", cmd


def test_no_marker_untouched(tmp_path):
    r = run(tmp_path, "pytest")
    assert r.returncode == 0 and r.stdout == ""
    assert not (tmp_path / ".superlite").exists()


@pytest.mark.parametrize("cmd", [
    "ls", "git status", "git commit -m 'run pytest'", "echo pytest", "grep -rn pytest .", "cat tests/test_a.py",
    "pip install pytest", "npm install", "npm run build", "go build ./...", "cargo build", "python app.py",
    'echo "a; pytest b"', "python - <<'EOF'\nimport pytest\nEOF", "pytestfoo", "cat npm-test.txt",
])
def test_non_test_commands_untouched(proj, cmd):
    r = run(proj, cmd)
    assert r.returncode == 0 and r.stdout == "", cmd


def test_other_tools_untouched(proj):
    raw = json.dumps({"tool_name": "PowerShell", "tool_input": {"command": "pytest"}})
    assert run(proj, raw=raw).stdout == ""


def test_malformed_input_fails_open(proj):
    for raw in ("", "not json", "[]", "{", json.dumps({"tool_name": "Bash"}),
                json.dumps({"tool_name": "Bash", "tool_input": {"command": 5}})):
        r = run(proj, raw=raw)
        assert r.returncode == 0 and r.stdout == "" and r.stderr == "", raw


def test_logs_rewrites(proj):
    run(proj, "pytest -x")
    line = (proj / ".superlite" / "incidents.jsonl").read_text().splitlines()[0]
    rec = json.loads(line)
    assert rec["kind"] == "rule-rewrite" and rec["agent"] == "coordinator" and rec["command"] == "pytest -x"


def test_plugin_root_env_used(proj):
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj), "CLAUDE_PLUGIN_ROOT": "C:\\plug in"}
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": "pytest"}})
    r = subprocess.run([BASH, *HOOK], input=raw, capture_output=True, text=True, env=env)
    assert 'bash "C:/plug in/skills/subagent-driven-development/scripts/sl" run_tests --full' in rewritten(r, mode="full")


def test_hooks_json_registers_hook():
    data = legacy_hooks()
    cmds = [(e["matcher"], e["hooks"][0]["command"]) for e in data["hooks"]["PreToolUse"]]
    assert ("Bash|Monitor", 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/rewrite-test-runs"') in cmds


def test_lf_endings():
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
        t = best([BASH, *HOOK], raw)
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
    denied(run(proj, cmd))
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
    r = run(proj, cmd)
    assert r.returncode == 0 and r.stderr == "", (cmd, r.stderr)
    assert "deny" not in r.stdout


def test_plain_runner_is_still_rewritten_not_denied(proj):
    assert rewritten(run(proj, "npx vitest run")).strip() == SLFULL
    assert rewritten(run(proj, "pytest 2>/dev/null")).strip() == SLFULL


def test_denial_is_coordinator_only_and_needs_a_run(proj, tmp_path):
    loop = "until npx vitest run >/dev/null 2>&1; do sleep 20; done"
    # Subagent still hits the hidden-wait denial path only for coordinator; bare full suite
    # is denied separately. A /dev/null loop as a subagent is left to the subagent full-suite check
    # (vitest with no files → deny) or passes if it never matches re_test as bare.
    r = run(proj, loop, agent_id="a1", agent_type="implementer")
    # Loop with bare vitest: subagent path only denies bare full segments, not until-loops;
    # so this exits 0 untouched (subagent branch exits before hidden-wait checks).
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""
    other = tmp_path / "norun"
    other.mkdir()
    r = run(other, loop)
    assert r.returncode == 0 and r.stderr == ""


def test_project_test_command_counts_as_a_known_runner(proj):
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps(
        {"language": "swift", "test": "make check -j4", "test_file": "./run-tests.sh {files}"}), encoding="utf-8")
    denied(run(proj, "until make check; do sleep 5; done"))
    denied(run(proj, "make check -j4 >/dev/null 2>&1"))
    denied(run(proj, "until ./run-tests.sh a b; do sleep 5; done"))
    for ok in ("until make build; do sleep 5; done", "make check", "until make; do sleep 1; done", "make >/dev/null"):
        r = run(proj, ok)
        assert r.returncode == 0 and r.stderr == "", ok


def test_generic_one_word_project_command_is_not_a_runner(proj):
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps({"test": "python -c \"print(1)\""}), encoding="utf-8")
    r = run(proj, "until python server_check.py; do sleep 1; done")
    assert r.returncode == 0 and r.stderr == ""


def test_denial_check_stays_fast(proj):
    def best(cmd):
        raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj)}
        times = []
        for _ in range(3):
            t = time.perf_counter()
            subprocess.run([BASH, *HOOK], input=raw, capture_output=True, text=True, env=env)
            times.append(time.perf_counter() - t)
        return min(times)

    base = best("git status && ls")
    for cmd in ("until curl -s localhost:3000; do sleep 1; done", "ls > /dev/null", "until npx vitest run >/dev/null; do sleep 2; done"):
        assert best(cmd) < max(0.7, base + 0.4), cmd


def test_redirect_in_a_kept_segment_survives_the_rewrite(proj):
    assert rewritten(run(proj, "npm run build 2>&1 && npm test")) == f"npm run build 2>&1 && {SLFULL} "


def test_rewrite_needs_state_dir(tmp_path):
    # run markers are read from $SL_SD, not $proj/.superlite
    proj = tmp_path / "p"
    proj.mkdir()
    sd = tmp_path / "elsewhere"
    sd.mkdir()
    (sd / "pool.json").write_text("{}")
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": "pytest tests/a.py"}})
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj), "SUPERLITE_STATE_DIR": str(sd)}
    r = subprocess.run([BASH, *HOOK], input=raw, capture_output=True, text=True, env=env)
    assert r.returncode == 0 and "--fast" in r.stdout
    env["SUPERLITE_STATE_DIR"] = str(proj / "none")
    (proj / ".superlite").mkdir()
    (proj / ".superlite" / "pool.json").write_text("{}")
    r = subprocess.run([BASH, *HOOK], input=raw, capture_output=True, text=True, env=env)
    assert r.returncode == 0 and r.stdout == ""


def test_ampersand_literal(proj):
    out = rewritten(run(proj, "make &> out.log && pytest 2>&1 | tail -1"))
    assert out.startswith("make &> out.log && ") and out.endswith("| tail -1")


def test_subagent_run_tests_fast_passes(proj):
    r = run(proj, 'bash "x/sl" run_tests --fast tests/a.py', agent_id="a1", agent_type="implementer")
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""


def test_subagent_bare_run_tests_passes(proj):
    r = run(proj, 'bash "x/sl" run_tests', agent_id="a1", agent_type="implementer")
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""


@pytest.mark.parametrize("cmd", [
    'until false; do git commit -m "fix; pytest foo"; done',
    "while true; do echo 'a; npm test'; done",
    'git commit -m "a; pytest x"',
])
@pytest.mark.parametrize("agent", [False, True])
def test_quoted_runner_name_not_denied(proj, cmd, agent):
    extra = {"agent_id": "a1", "agent_type": "implementer"} if agent else {}
    r = run(proj, cmd, **extra)
    assert r.returncode == 0 and r.stderr == ""


@pytest.mark.parametrize("cmd,mode,want", [
    ("uv run pytest -m integration tests/integration", "fast", SLFAST + " tests/integration -m integration"),
    ('pytest -m "not slow"', "full", SLFULL + ' -m "not slow"'),
    ("pytest -m 'a or b' tests/x.py", "fast", SLFAST + " tests/x.py -m 'a or b'"),
    ("pytest -mslow tests/x.py", "fast", SLFAST + " tests/x.py -m slow"),
    ("python -m pytest -m integration tests", "full", SLFULL + " -m integration"),
    ("py -3 -m pytest -x", "full", SLFULL + " -- -x"),
])
def test_marker_kept(proj, cmd, mode, want):
    assert rewritten(run(proj, cmd), mode=mode).strip() == want


def test_marker_in_chain(proj):
    assert rewritten(run(proj, "cd app && pytest -m integration")) == f"cd app && {SLFULL} -m integration "


def test_other_quote_still_unchanged(proj):
    r = run(proj, 'pytest -m "x" -k "y" tests')
    assert r.returncode == 0 and r.stdout == ""
    assert not (proj / ".superlite" / "incidents.jsonl").exists()


def test_npm_keeps_no_marker(proj):
    assert rewritten(run(proj, "npm test -- -m x")).strip() == SLFULL


def test_rewrite_row_names_both_commands(proj):
    import sys
    sys.path.insert(0, str(ROOT / "skills" / "subagent-driven-development" / "scripts"))
    import finish
    cmd = 'pytest -m "not slow" tests/a.py'
    rewritten(run(proj, cmd, cwd=str(proj)), mode="fast")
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
    rewritten(run(proj, cmd))
    rec = json.loads((proj / ".superlite" / "incidents.jsonl").read_text().splitlines()[0])
    assert len(rec["command"]) == 200 and "\t" not in rec["command"]


def test_subagent_marker_with_file_allowed(proj):
    r = run(proj, "pytest -m integration tests/integration", agent_id="a1")
    assert r.returncode == 0 and r.stdout == ""


USUAL = ("Start the run with `sl run_tests --full --background` (focused: `sl run_tests --fast <file>`), "
         "then wait with `sl run_tests --wait`.")


def mon(proj, cmd, **extra):
    return run(proj, raw=json.dumps({"tool_name": "Monitor",
                                     "tool_input": {"command": cmd, "description": "watch", "timeout_ms": 300000}, **extra}))


def rows(proj):
    return [json.loads(x) for x in (proj / ".superlite" / "incidents.jsonl").read_text().splitlines()]


@pytest.mark.parametrize("cmd", ["pytest -x", "cd app && npm test", "python -m pytest tests/test_a.py"])
def test_monitor_raw_test_run_denied_837(proj, cmd):
    r = mon(proj, cmd)
    assert r.returncode == 2 and r.stdout == "", cmd
    assert "Monitor" in r.stderr and USUAL in r.stderr


def test_monitor_deny_names_bash_command_837(proj):
    r = mon(proj, "pytest tests/test_a.py")
    assert r.returncode == 2 and "sl run_tests --fast tests/test_a.py" in r.stderr


def test_monitor_deny_row_837(proj):
    assert mon(proj, "pytest -x").returncode == 2
    rec = rows(proj)[-1]
    assert rec["kind"] == "rule-block" and rec["agent"] == "coordinator"
    assert rec["tool"] == "Monitor" and rec["rule"] == "monitor-test-run"
    assert not any(r["kind"] == "rule-rewrite" for r in rows(proj))


@pytest.mark.parametrize("cmd", ["tail -f .superlite/test-output.log | grep --line-buffered -E 'passed|failed'",
                                 "sl run_tests --wait", "git status"])
def test_monitor_non_test_passes_837(proj, cmd):
    r = mon(proj, cmd)
    assert r.returncode == 0 and r.stdout == "" and r.stderr == "", cmd


def test_monitor_ws_only_passes_837(proj):
    raw = json.dumps({"tool_name": "Monitor", "tool_input": {"ws": {"url": "wss://events.example.com/stream"},
                                                             "description": "events", "timeout_ms": 300000}})
    r = run(proj, raw=raw)
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""


def test_monitor_hidden_wait_denied_837(proj):
    r = mon(proj, "until pytest -x; do sleep 5; done")
    assert r.returncode == 2 and "never wait on tests through a loop" in r.stderr
    rec = rows(proj)[-1]
    assert rec["tool"] == "Monitor" and rec["rule"] == "hidden-test-wait"


def test_monitor_without_run_passes_837(tmp_path):
    (tmp_path / ".superlite").mkdir()   # no pool.json: no active run
    r = mon(tmp_path, "pytest -x")
    assert r.returncode == 0 and r.stdout == ""


def test_monitor_deny_advice_not_cut_837(proj):
    files = [f"tests/test_module_number_{i:02d}_with_a_long_name.py" for i in range(8)]
    r = mon(proj, "pytest " + " ".join(files))
    assert r.returncode == 2
    advice = [ln for ln in r.stderr.splitlines() if ln.startswith("Run it as a Bash call instead:")][0]
    assert len(advice) > 200 and advice.endswith(files[-1] + "`"), advice
    assert len(rows(proj)[-1]["target"]) < 600
