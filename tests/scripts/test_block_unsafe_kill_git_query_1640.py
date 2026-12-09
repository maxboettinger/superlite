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
WORKER = {"SUPERLITE_FLEET_WORKER": "W2", "SUPERLITE_FLEET_ROLE": "fixer"}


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



MSG = "fleet workers never run git checkout"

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


@pytest.mark.parametrize("command", QUERY)
def test_query_options_pass(command):
    r = run(command, env=WORKER)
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


@pytest.mark.parametrize("command", STILL)
def test_subcommand_still_blocks(command):
    r = run(command, env=WORKER)
    assert r.returncode == 2, command
    assert MSG in r.stderr


def test_docs_name_git_query_options():
    line = next(l for l in DOCS.read_text(encoding="utf-8").splitlines() if "(#889)" in l)
    assert "`--exec-path`" in line
    assert "(#1640)" in line
