"""A council stand-in drives `sl member_call` through its CLI only (#1647): no superlite import."""
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import _t3fake

SCRIPT = Path(__file__).parents[2] / "skills" / "subagent-driven-development" / "scripts" / "member_call.py"


def call(tmp: Path, *args: str) -> tuple[int, Any]:
    space = ["--state-dir", str(tmp / "run"), "--ref-prefix", "refs/council/", "--caller", "council", "--json"]
    p = subprocess.run([sys.executable, str(SCRIPT), args[0], *space, *args[1:]], capture_output=True, text=True, timeout=60)
    return p.returncode, json.loads(p.stdout)


def git(root: Path, *args: str) -> str:
    base = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
    return subprocess.run([*base, *args], capture_output=True, text=True, timeout=30, check=True).stdout.strip()


def test_council_stand_in_cli(tmp_path: Path, monkeypatch: Any) -> None:
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "T3CODE_THREAD_ID"):
        monkeypatch.delenv(name, raising=False)
    t3 = _t3fake.install(tmp_path, monkeypatch)
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({"providerInstances": {"codex": {"driver": "codex", "enabled": True}}}))
    monkeypatch.setenv("SUPERLITE_T3_SETTINGS", str(settings))
    monkeypatch.setenv("T3CODE_HOME", str(tmp_path / "t3home"))
    monkeypatch.setenv("FAKE_T3_OUTPUT", json.dumps({"verdict": "APPROVE"}))
    root = tmp_path / "r"
    root.mkdir()
    t3.add_project(str(root))
    git(root, "init", "-q")
    git(root, "commit", "-q", "--allow-empty", "-m", "one")
    (tmp_path / "brief.md").write_text("brief", encoding="utf-8")
    (tmp_path / "schema.json").write_text('{"type": "object"}', encoding="utf-8")

    rc, started = call(tmp_path, "start", "--member", "astra", "--model", "gpt-6.2", "--root", str(root),
                       "--brief-file", str(tmp_path / "brief.md"), "--schema-file", str(tmp_path / "schema.json"), "--timeout", "30")
    assert (rc, started["status"], started["output"]) == (0, "ok", {"verdict": "APPROVE"})
    nonce = started["nonce"]
    assert git(root, "for-each-ref", f"refs/council/{nonce}") != ""

    rc, rec = call(tmp_path, "read", "--nonce", nonce)
    assert (rc, rec["state"]) == (0, "pending")

    rc, closed = call(tmp_path, "close", "--nonce", nonce)
    assert (rc, closed["rc"]) == (0, 0)
    assert closed["lines"] == [f"t3-settle: call t3_thread_organize action=settle threadId={started['thread']}"]
    assert git(root, "for-each-ref", f"refs/council/{nonce}") == ""

    rc, rec = call(tmp_path, "read", "--nonce", nonce)
    assert (rc, rec["state"]) == (0, "done")
