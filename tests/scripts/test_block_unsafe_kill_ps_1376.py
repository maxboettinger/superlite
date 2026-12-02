import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HOOK = ROOT / "hooks" / "block-unsafe-kill"
_GIT_BASH = r"C:\Program Files\Git\bin\bash.exe"
BASH = _GIT_BASH if os.name == "nt" and os.path.exists(_GIT_BASH) else shutil.which("bash")
WORKER = {"SUPERLITE_FLEET_WORKER": "W2", "SUPERLITE_FLEET_ROLE": "fixer"}


def run(command, tool="Bash", env=WORKER, home=None):
    e = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_FLEET_")}
    e.update(env)
    if home is not None:
        e["SUPERLITE_HOME"] = str(home)
    raw = json.dumps({"tool_name": tool, "tool_input": {"command": command}})
    return subprocess.run([BASH, str(HOOK)], input=raw, capture_output=True, text=True, env=e)


BLOCKED = [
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


@pytest.mark.parametrize("command", BLOCKED)
def test_worker_args_forms_blocked(command):
    r = run(command)
    assert r.returncode == 2, command
    assert "ps -o pid,comm" in r.stderr and "ps -eo pid,comm" in r.stderr and "pgrep -f" in r.stderr, r.stderr


@pytest.mark.parametrize("command", PASSES)
def test_worker_safe_forms_pass(command):
    r = run(command)
    assert (r.returncode, r.stdout, r.stderr) == (0, "", ""), command


@pytest.mark.parametrize("env", [{}, {"SUPERLITE_FLEET_WORKER": "W15", "SUPERLITE_FLEET_ROLE": "lead"}])
def test_only_fleet_workers(env):
    for command in ("ps aux", "pgrep -fl node"):
        assert run(command, env=env).returncode == 0, command


def test_monitor_is_judged_like_bash():
    assert run("ps aux", tool="Monitor").returncode == 2


def test_powershell_ps_is_get_process():
    assert run("ps -Name node", tool="PowerShell").returncode == 0


def test_git_and_kill_rules_keep_their_case_rules():
    # the ps rule switches case-insensitive matching off only for its own options
    assert run("ps -o pid,comm; GIT stash").returncode == 2
    assert run("pgrep -f x; git status").returncode == 0


def test_telemetry_rule(tmp_path):
    r = run("ps aux", home=tmp_path)
    assert r.returncode == 2
    text = "".join(p.read_text(encoding="utf-8") for p in tmp_path.rglob("*.jsonl"))
    assert '"worker-ps"' in text


def test_hooks_doc_names_the_rules():
    text = (ROOT / "docs" / "hooks.md").read_text(encoding="utf-8")
    ps = next(ln for ln in text.splitlines() if "`worker-ps`" in ln)
    assert "#1376" in ps and "`ps -o pid,comm`" in ps and "`pgrep -f`" in ps
    assert any("`command`" in ln and "#1378" in ln for ln in text.splitlines())
    assert any("leading plain words" in ln and "#1378" in ln for ln in text.splitlines())
