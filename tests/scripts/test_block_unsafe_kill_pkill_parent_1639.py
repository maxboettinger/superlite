import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HOOK = ROOT / "hooks" / "block-unsafe-kill"
DOCS = ROOT / "docs" / "hooks.md"
_GIT_BASH = r"C:\Program Files\Git\bin\bash.exe"
BASH = _GIT_BASH if os.name == "nt" and os.path.exists(_GIT_BASH) else shutil.which("bash")


@pytest.fixture(autouse=True)
def fake_ps(tmp_path, monkeypatch):
    """A harmless `ps` first on PATH, so no test reaches the real process table."""
    bindir = tmp_path / "fakebin"
    bindir.mkdir()
    ps = bindir / "ps"
    ps.write_text("#!/bin/sh\necho /usr/bin/true\n", encoding="utf-8")
    ps.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ.get("PATH", ""))


def run(command, tool="Bash", env=None):
    e = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_FLEET_")}
    e.update(env or {})
    raw = json.dumps({"tool_name": tool, "tool_input": {"command": command}})
    return subprocess.run([BASH, str(HOOK)], input=raw, capture_output=True, text=True, env=e)



WORKER = {"SUPERLITE_FLEET_WORKER": "W2", "SUPERLITE_FLEET_ROLE": "fixer"}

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


@pytest.mark.parametrize("command", PASS)
def test_own_children_pass(command):
    r = run(command)
    assert r.returncode == 0, (command, r.stderr)
    assert r.stderr == ""


def test_own_children_pass_monitor():
    r = run("pkill -P $$ x", tool="Monitor")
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


@pytest.mark.parametrize("command", OTHER)
def test_other_parents_block(command):
    r = run(command)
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


@pytest.mark.parametrize("command", MISREAD)
def test_misread_forms_block(command):
    assert run(command).returncode == 2, command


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
    assert run(command, tool=tool).returncode == 2


def test_nocasematch_restored():
    r = run("pkill -P $$ x; GIT stash", env=WORKER)
    assert r.returncode == 2
    assert "fleet workers never run git" in r.stderr


def test_block_message_names_pkill_parent():
    r = run("pkill -f server")
    assert r.returncode == 2
    assert "To end the children of this call's shell: pkill -P $$ <pattern>." in r.stderr
    r = run("Stop-Process -Name node", tool="PowerShell")
    assert r.returncode == 2
    assert "pkill -P" not in r.stderr


def test_docs_name_pkill_parent():
    line = next(l for l in DOCS.read_text(encoding="utf-8").splitlines() if l.startswith("- `block-unsafe-kill`: always on"))
    assert "`pkill -P $$`" in line
    assert "(#1639)" in line
