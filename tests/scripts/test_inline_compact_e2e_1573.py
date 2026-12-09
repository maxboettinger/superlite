import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import state  # noqa: E402


def _git(cwd, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True, env=env).stdout


def test_ensure_then_compact_through_private_session_folder(tmp_path, monkeypatch):
    home = tmp_path / "slhome"
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    sid = "S"
    repo = tmp_path.resolve() / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "user.email", "t@t")
    (repo / "a.txt").write_text("one\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "init")
    priv = state.private_dir(sid)
    priv.mkdir(parents=True)
    assert state.bind(priv, sid) == sid
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "SUPERLITE_", "CLAUDE_"))}
    env.update(SUPERLITE_HOME=str(home), SUPERLITE_SESSION_ID=sid, CLAUDE_PROJECT_DIR=str(repo),
               CLAUDE_PLUGIN_ROOT=str(ROOT))
    r = subprocess.run([sys.executable, str(SCRIPTS / "worktree.py"), "ensure", "foo"], capture_output=True, text=True,
                       encoding="utf-8", cwd=repo, env=env)
    assert r.returncode == 0, r.stderr
    wt = r.stdout.splitlines()[-1]
    assert (priv / "worktree.json").is_file()

    def hook(source):
        h = subprocess.run([shutil.which("bash"), str(ROOT / "hooks" / "session-start")],
                           input=json.dumps({"session_id": sid, "source": source, "cwd": str(repo)}), capture_output=True,
                           text=True, encoding="utf-8", cwd=repo, env=env)
        assert h.returncode == 0, h.stderr
        return json.loads(h.stdout)["hookSpecificOutput"]["additionalContext"]

    ctx = hook("compact")
    assert "Inline build:" in ctx
    assert wt in ctx
    assert "final review: owed" in ctx
    hook("clear")
    assert not (priv / "worktree.json").exists()
