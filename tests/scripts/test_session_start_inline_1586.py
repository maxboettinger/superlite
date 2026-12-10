import json
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOOK = ROOT / "hooks" / "session-start"
BASH = shutil.which("bash")


def _run(tmp_path, sd, source, sid="s1"):
    env = {k: v for k, v in os.environ.items() if k not in ("SUPERLITE_STATE_DIR", "CLAUDE_ENV_FILE", "SUPERLITE_FLEET_WORKER")}
    env.update(CLAUDE_PLUGIN_ROOT=str(ROOT), SUPERLITE_HOME=str(tmp_path / "home"), CLAUDE_PROJECT_DIR=str(tmp_path),
               SUPERLITE_STATE_DIR=str(sd))
    r = subprocess.run([BASH, str(HOOK)], input=json.dumps({"session_id": sid, "source": source}), capture_output=True,
                       text=True, encoding="utf-8", cwd=tmp_path, env=env)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]


def _sd(tmp_path):
    w2 = tmp_path / "w2"
    w2.mkdir()
    sd = tmp_path / "sd"
    sd.mkdir()
    (sd / "inline-flow.json").write_text(json.dumps({"flow": "tdd", "at": 1765170000, "inplace": None}), encoding="utf-8")
    (sd / "worktree.json").write_text(json.dumps({"path": str(w2), "at": 1765170000}) + "\n", encoding="utf-8")
    return sd


def test_compact_hook_prints_inline_block(tmp_path):
    ctx = _run(tmp_path, _sd(tmp_path), "compact")
    assert "Inline build:" in ctx
    assert "final review: owed" in ctx


def test_startup_removes_link_and_marker(tmp_path):
    sd = _sd(tmp_path)
    _run(tmp_path, sd, "startup")
    assert not (sd / "worktree.json").exists()
    assert not (sd / "inline-flow.json").exists()
