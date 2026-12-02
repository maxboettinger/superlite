import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

POSIX_ONLY = pytest.mark.skipif(os.name == "nt", reason="fake gh is an sh script")
ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "skills" / "subagent-driven-development" / "scripts" / "feedback.py"


@pytest.fixture
def env(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    e = {"v": 1, "id": "z1", "date": "2026-12-01T10:00:00Z", "host": "near-box", "kind": "bug", "text": "something broke",
         "version": "1.6.0", "harness": "claude-code", "project": "zebra-app", "session": "s1", "plan": ""}
    (home / "feedback.jsonl").write_text(json.dumps(e) + "\n", encoding="utf-8")
    d = tmp_path / "bin"
    d.mkdir()
    log = tmp_path / "gh.log"
    g = d / "gh"
    g.write_text(f"""#!/bin/sh
echo "$*" >> "{log}"
if [ "$1 $2" = "repo view" ]; then echo "$FAKE_GH_VIS"; exit 0; fi
if [ "$1 $2" = "issue create" ]; then cat > /dev/null; echo https://github.com/acme/superlite/issues/9; exit 0; fi
exit 1
""", encoding="utf-8")
    g.chmod(g.stat().st_mode | stat.S_IEXEC)
    out = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    out.update(SUPERLITE_HOME=str(home), FAKE_GH_VIS="PUBLIC", PATH=str(d) + os.pathsep + os.environ["PATH"])
    out["LOG"] = str(log)
    return out


def run(env, tmp_path, *args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, encoding="utf-8",
                          cwd=tmp_path, env=env)


def draft(tmp_path, text):
    f = tmp_path / "draft.md"
    f.write_text(text, encoding="utf-8")
    return str(f)


def test_cli_check_refuses_draft(env, tmp_path):
    d = draft(tmp_path, "see /Users/alice/x\nzebra-app helper\n")
    r = run(env, tmp_path, "check", d, "--repo", "acme/superlite")
    assert r.returncode == 2
    assert 'home path "/Users/alice"' in r.stdout and 'project "zebra-app"' in r.stdout


@POSIX_ONLY
def test_cli_file_public_refused(env, tmp_path):
    d = draft(tmp_path, "see /Users/alice/x\nzebra-app helper\n")
    r = run(env, tmp_path, "file", "T", "--body-file", d, "--repo", "acme/superlite")
    assert r.returncode == 2
    assert "issue create" not in Path(env["LOG"]).read_text()


@POSIX_ONLY
def test_cli_file_clean_files(env, tmp_path):
    d = draft(tmp_path, "all good\n")
    r = run(env, tmp_path, "file", "T", "--body-file", d, "--repo", "acme/superlite")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "https://github.com/acme/superlite/issues/9"


def test_docs_name_new_commands():
    row = next(ln for ln in (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines() if ln.startswith("| `feedback` |"))
    for phrase in ("list [--project P] [--session ID] [--since DATE]", "--since VERSION", "--json", "check FILE...",
                   "file TITLE --body-file F", "--allow TEXT", "feedback-allow"):
        assert phrase in row, phrase
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    line = next(ln for ln in agents.splitlines() if ln.startswith("- Triage:"))
    assert "sl feedback check" in line and "sl feedback file" in line
