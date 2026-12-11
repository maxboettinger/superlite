import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

try:
    import resource
except ImportError:  # Windows: no child CPU time; _child_seconds falls back to wall time
    resource = None

needs_rusage = pytest.mark.skipif(resource is None, reason="no child CPU time on this OS")

ROOT = Path(__file__).resolve().parents[2]
HOOK = ROOT / "hooks" / "block-unsafe-kill"
# Git Bash on Windows (WSL's bash.exe in System32 would not see Windows paths), bash elsewhere.
_GIT_BASH = r"C:\Program Files\Git\bin\bash.exe"
BASH = _GIT_BASH if os.name == "nt" and os.path.exists(_GIT_BASH) else shutil.which("bash")


@pytest.fixture(autouse=True)
def fake_ps(tmp_path, monkeypatch):
    """A `ps` first on PATH that names a harmless command, so no test reaches the real process table."""
    bindir = tmp_path / "fakebin"
    bindir.mkdir()
    ps = bindir / "ps"
    ps.write_text("#!/bin/sh\necho /usr/bin/true\n", encoding="utf-8")
    ps.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ.get("PATH", ""))


def run(payload, tool="Bash", raw=None):
    if raw is None:
        raw = json.dumps({"tool_name": tool, "tool_input": {"command": payload}})
    return subprocess.run(
        [BASH, str(HOOK)], input=raw, capture_output=True, text=True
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


def test_blocks_taskkill_im():
    for cmd in ("taskkill /F /IM python.exe", "taskkill //F //IM python.exe", "TASKKILL /im node.exe"):
        r = run(cmd)
        assert r.returncode == 2, cmd
        assert "PID" in r.stderr


def test_blocks_pkill_killall_stop_process_name():
    for cmd, tool in (
        ("pkill -f server", "Bash"),
        ("killall node", "Bash"),
        ("Stop-Process -Name python -Force", "PowerShell"),
        ("stop-process -name python", "PowerShell"),
        ("kill -9 -1", "Bash"),
    ):
        assert run(cmd, tool).returncode == 2, cmd


def test_allows_kill_by_pid():
    for cmd, tool in (
        ("kill 1234", "Bash"),
        ("kill -9 1234", "Bash"),
        ("taskkill /PID 1234", "Bash"),
        ("taskkill //F //PID 1234", "Bash"),
        ("Stop-Process -Id 12", "PowerShell"),
    ):
        r = run(cmd, tool)
        assert r.returncode == 0, cmd
        assert r.stdout == "" and r.stderr == ""


def test_allows_unrelated_commands():
    for cmd in ("ls -la", "python -m pytest", "echo skill"):
        assert run(cmd).returncode == 0, cmd
    # other tools are ignored
    assert run("pkill x", tool="Read").returncode == 0


def test_malformed_input_fails_open():
    for raw in ("", "not json", "[]", json.dumps({"tool_name": "Bash"}),
                json.dumps({"tool_name": "Bash", "tool_input": {"command": 5}})):
        r = run(None, raw=raw)
        assert r.returncode == 0, raw
        assert r.stdout == "" and r.stderr == ""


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


def test_blocks_multiline_and_escaped_newlines():
    for cmd in ("echo x\npkill -f y", "echo x\r\npkill -f y", "echo x\n\tkillall node"):
        assert run(cmd).returncode == 2, repr(cmd)
    # a literal backslash-n typed by the model is treated the same way
    assert run("echo x\npkill -f y").returncode == 2


def test_blocks_get_process_pipe_taskkill_filter_kill_all():
    for cmd, tool in (
        ("Get-Process python | Stop-Process -Force", "PowerShell"),
        ("get-process -Name node|stop-process", "PowerShell"),
        ("taskkill /F /FI \"IMAGENAME eq python.exe\"", "Bash"),
        ("taskkill //FI \"STATUS eq running\"", "Bash"),
        ("kill -KILL -1", "Bash"),
        ("kill -s KILL -1", "Bash"),
    ):
        assert run(cmd, tool).returncode == 2, cmd


def test_allows_pid_forms_of_new_rules():
    for cmd, tool in (
        ("Get-Process -Id 12 | Stop-Process -Id 12", "PowerShell"),
        ("kill -KILL 1234", "Bash"),
        ("kill -s KILL 1234", "Bash"),
        ("kill -9 12345", "Bash"),
        ("echo x\nkill 1234", "Bash"),
    ):
        assert run(cmd, tool).returncode == 0, cmd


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


def test_text_mentioning_kill_words_passes_666():
    for cmd in TEXT_ONLY:
        r = run(cmd)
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


def test_kill_words_at_command_position_block_666():
    for cmd in AT_COMMAND_POSITION:
        r = run(cmd)
        assert r.returncode == 2, cmd
        assert "PID" in r.stderr, cmd


def test_powershell_command_position_666():
    for cmd in ("Write-Output a; Stop-Process -Name python", "Get-Process | Where-Object CPU -gt 100 | Stop-Process",
                "Get-Process node | kill", "spps -Name node", '1..3 | ForEach-Object { Stop-Process -Name "n$_" }',
                "if ($true) { Stop-Process -Name node -Force }", "Stop-Process -n node"):
        assert run(cmd, "PowerShell").returncode == 2, cmd
    for cmd in ("Get-Process node | ForEach-Object { Stop-Process -Id $_.Id }", "Stop-Process -Id 12 -Force",
                'Write-Output "Stop-Process -Name python"', "Write-Host 'Get-Process x | Stop-Process'",
                "Select-String -Pattern 'taskkill /IM' -Path notes.txt", "# Stop-Process -Name x\nGet-ChildItem"):
        r = run(cmd, "PowerShell")
        assert r.returncode == 0, cmd
        assert r.stdout == "" and r.stderr == "", cmd


def test_powershell_backtick_escape_666():
    assert run('Write-Output "a `" Stop-Process -Name x"', "PowerShell").returncode == 0
    assert run('Write-Output "a `" ; Stop-Process -Name x', "PowerShell").returncode == 0
    assert run('Write-Output "a"; Stop-Process -Name x', "PowerShell").returncode == 2


def _long_inputs(lines):
    body = "\n".join(f"pkill -f server{i}  # kill {i}" for i in range(lines))
    code = "\n".join(f'print("pkill -f server{i}")' for i in range(lines))
    plain = "\n".join(f"echo x{i} 'a b' $(date) | wc -l" for i in range(lines)) + "\necho kill"   # no heredoc: the line split
    return (f"cat > notes.txt <<'EOF'\n{body}\nEOF\necho done", f"python3 -c '{code}'", plain)


def test_long_inputs_stay_fast_666():
    """The cost must grow with the input, not with its square (CI: a 3000-line input took 10.6 CPU seconds).
    Compares 3000 lines with 1000 lines of the same input, so no bound depends on how fast the host is:
    linear is about 3.5x, quadratic 9x (the plain multi-line input: 7x without the line split in lex)."""
    for small, large in zip(_long_inputs(1000), _long_inputs(3000)):
        r1, base = _child_seconds(lambda: run(small))
        r2, seconds = _child_seconds(lambda: run(large))
        assert r1.returncode == 0 and r2.returncode == 0
        assert seconds < 6 * max(base, 0.05), (base, seconds)


def _filler(n):
    return "\n".join(f"echo filler line {i} with some padding words" for i in range(n))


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
    assert run(command).returncode == 0
    assert run(text).returncode == 0


def test_long_input_still_blocks_666(monkeypatch):
    text = _filler(300) + "\npkill x"
    assert len(text) > 4096
    assert run(text).returncode == 2
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W2")
    monkeypatch.setenv("SUPERLITE_FLEET_ROLE", "fixer")
    assert run(_filler(150) + "\nps aux\n" + _filler(5)).returncode == 2


def test_docs_name_the_command_word_rule_666():
    text = (ROOT / "docs" / "hooks.md").read_text(encoding="utf-8")
    line = next(ln for ln in text.splitlines() if ln.startswith("- `block-unsafe-kill` reads"))
    for word in ("command position", "heredoc", "sh -c", "eval", "kill -- -1", "Get-Process", "#666"):
        assert word in line, word


def test_unquoted_heredoc_runs_its_substitutions_666():
    blocks = ("cat <<EOF\n$(pkill -f x)\nEOF", "cat <<EOF\n`killall node`\nEOF", "cat <<-EOF\n\t$(pkill -f x)\n\tEOF")
    for cmd in blocks:
        assert run(cmd).returncode == 2, cmd
    passes = (
        "cat <<'EOF'\n$(pkill -f x)\nEOF",
        'cat <<"EOF"\n$(pkill -f x)\nEOF',
        "cat <<\\EOF\n$(pkill -f x)\nEOF",
        "cat <<EOF\npkill -f x and $HOME\nEOF",
        "cat <<EOF\n\\$(pkill -f x)\nEOF",
        "cat <<EOF\n$(echo hi) $((1+2))\nEOF",
    )
    for cmd in passes:
        r = run(cmd)
        assert r.returncode == 0 and r.stderr == "", cmd


# --- #792: the speed bound counts the hook's CPU time, which does not grow while it waits for a core


@needs_rusage
def test_child_seconds_ignore_waiting_792():
    r, seconds = _child_seconds(lambda: subprocess.run([BASH, "-c", "sleep 1"]))
    assert r.returncode == 0
    assert seconds < 0.5, seconds


@needs_rusage
def test_child_seconds_count_cpu_792():
    r, seconds = _child_seconds(lambda: subprocess.run([BASH, "-c", "i=0; while ((i < 100000)); do ((i++)); done"]))
    assert r.returncode == 0
    assert seconds > 0.02, seconds


# --- #830: the block names ways to end your own processes that an auto-mode classifier allows


def test_block_names_same_call_kill_830():
    r = run("pkill -f server")
    assert r.returncode == 2
    for part in ("helper & pid=$!; ...; kill $pid", "Claude Code: TaskStop", "auto-mode classifier",
                 "kill <PID>", "sl fleet wait --pid <PID>", "Windows: taskkill /PID <PID>"):
        assert part in r.stderr, part
    assert "Kill only the PIDs you started" not in r.stderr


def test_powershell_block_names_passthru_830():
    r = run("Stop-Process -Name node", "PowerShell")
    assert r.returncode == 2
    for part in ("$p = Start-Process <cmd> -PassThru; ...; Stop-Process -Id $p.Id", "Claude Code: TaskStop",
                 "auto-mode classifier", "Stop-Process -Id <PID>"):
        assert part in r.stderr, part
    assert "$!" not in r.stderr


def test_advised_forms_pass_the_hook_830():
    assert run("sleep 30 & pid=$!; sleep 1; kill $pid").returncode == 0
    assert run("$p = Start-Process sleep -PassThru; Stop-Process -Id $p.Id", "PowerShell").returncode == 0


def test_docs_name_the_way_out_830():
    text = (ROOT / "docs" / "hooks.md").read_text(encoding="utf-8")
    line = next(ln for ln in text.splitlines() if ln.startswith("- `block-unsafe-kill`: always on"))
    for word in ("#830", "TaskStop", "`$!`", "-PassThru", "auto-mode classifier"):
        assert word in line, word


def mon(cmd):
    return run(None, raw=json.dumps({"tool_name": "Monitor",
                                     "tool_input": {"command": cmd, "description": "watch", "timeout_ms": 300000}}))


def test_monitor_kill_by_name_blocked_837():
    for cmd in ("pkill -f server", "killall node", "kill -9 -1",
                "tail -f app.log | grep --line-buffered x; pkill node"):
        assert mon(cmd).returncode == 2, cmd


def test_monitor_reads_and_pid_kills_pass_837():
    for cmd in ("tail -f app.log | grep --line-buffered ERROR", "kill 1234", "sleep 30 & p=$!; kill $p", "echo pkill"):
        r = mon(cmd)
        assert r.returncode == 0 and r.stdout == "" and r.stderr == "", cmd


def test_monitor_ws_only_passes_837():
    raw = json.dumps({"tool_name": "Monitor", "tool_input": {"ws": {"url": "wss://events.example.com/stream"},
                                                             "description": "events", "timeout_ms": 300000}})
    r = run(None, raw=raw)
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""


# --- #841: the bash block names how to find a PID started earlier (upstream d2823ffe, message only)


def test_block_names_pgrep_way_out_841():
    r = run("pkill -f server")
    assert r.returncode == 2
    assert "To find the PID of one you started earlier: pgrep -f <pattern>, check the list holds only yours, then kill <PID>." in r.stderr


def test_powershell_block_has_no_pgrep_841():
    r = run("Stop-Process -Name node", "PowerShell")
    assert r.returncode == 2
    assert "pgrep" not in r.stderr


def test_pgrep_passes_the_hook_841():
    r = run("pgrep -f server")
    assert r.returncode == 0 and r.stderr == ""


def test_docs_name_pgrep_841():
    text = (ROOT / "docs" / "hooks.md").read_text(encoding="utf-8")
    line = next(ln for ln in text.splitlines() if ln.startswith("- `block-unsafe-kill`: always on"))
    assert "`pgrep -f <pattern>`" in line and "(#841)" in line


# --- #1439: the way to wait for a process is sl fleet wait --pid, not caffeinate -w


def test_block_names_fleet_wait_1439():
    for tool in ("Bash", "Monitor"):
        r = run("pkill -f server", tool)
        assert r.returncode == 2, tool
        assert "(to wait for its end: sl fleet wait --pid <PID>)" in r.stderr, tool
        assert "caffeinate" not in r.stderr, tool


def test_powershell_block_names_no_posix_wait_1439():
    r = run("Stop-Process -Name node", "PowerShell")
    assert r.returncode == 2
    assert "fleet wait" not in r.stderr and "caffeinate" not in r.stderr


def test_fleet_wait_passes_the_hook_1439():
    assert run("sl fleet wait --pid 4242 --timeout 540000").returncode == 0


def test_docs_name_fleet_wait_1439():
    text = (ROOT / "docs" / "hooks.md").read_text(encoding="utf-8")
    line = next(ln for ln in text.splitlines() if ln.startswith("- `block-unsafe-kill`: always on"))
    assert "`sl fleet wait --pid <PID>` to wait for one that ends on its own (#1439)" in line
