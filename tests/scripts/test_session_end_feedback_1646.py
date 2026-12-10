"""hooks/session-end (#1646): removes the session's <sid>.fbremind and starts one background `sl feedback retry --quiet`
when `<SUPERLITE_HOME>/feedback-pending` exists and the session is not a fleet worker."""
import json
import os
import shutil
import stat
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_GIT_BASH = r"C:\Program Files\Git\bin\bash.exe"
BASH = _GIT_BASH if os.name == "nt" and os.path.exists(_GIT_BASH) else shutil.which("bash")
pytestmark = pytest.mark.skipif(os.name == "nt", reason="fake gh and sl are POSIX scripts")
SLEEP = 5


def fake_gh(tmp_path, delay=0.0):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text("#!/usr/bin/env python3\n"
                  "import sys, time\n"
                  "a = sys.argv[1:]\n"
                  "if a[:2] == ['repo', 'view']:\n    print('PRIVATE')\n"
                  "elif a[:2] == ['issue', 'list']:\n    print('[]')\n"
                  f"elif a[:2] == ['issue', 'create']:\n    time.sleep({delay!r}); print('https://github.com/o/max-core/issues/9')\n",
                  encoding="utf-8")
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    return f"{bin_dir}{os.pathsep}{os.environ['PATH']}"


def plugin_copy(tmp_path, sl_body):
    """A plugin folder holding the real hook files and a fake `sl`."""
    plug = tmp_path / "plugin"
    (plug / "hooks").mkdir(parents=True)
    for n in ("dispatch", "superlite-state.sh", "telemetry.sh"):
        shutil.copy(ROOT / "hooks" / n, plug / "hooks" / n)
    (plug / "hooks" / "_entry.py").symlink_to(ROOT / "hooks" / "_entry.py")  # the checks load from this checkout
    sl = plug / "skills" / "subagent-driven-development" / "scripts" / "sl"
    sl.parent.mkdir(parents=True)
    sl.write_text(sl_body, encoding="utf-8")
    sl.chmod(sl.stat().st_mode | stat.S_IEXEC)
    return plug


def run(hook_dir, home, env=None, sid="s1"):
    e = {k: v for k, v in os.environ.items() if k not in ("SUPERLITE_FLEET_WORKER", "SUPERLITE_FEEDBACK_FILING")}
    e.update({"SUPERLITE_HOME": str(home), **(env or {})})
    payload = json.dumps({"session_id": sid, "reason": "other", "cwd": str(home)})
    t = time.monotonic()
    r = subprocess.run([BASH, str(hook_dir / "dispatch"), "SessionEnd"], input=payload, capture_output=True, text=True, env=e, timeout=60)
    return r, time.monotonic() - t


def wait_for(path, secs=30):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if path.exists():
            return True
        time.sleep(0.1)
    return path.exists()


def pending_row(home, eid="aaaaaaaaaaaa"):
    row = {"v": 1, "id": eid, "date": "2026-11-01T10:00:00Z", "host": "h", "kind": "bug", "text": "plan skips neon",
           "version": "1", "harness": "x", "project": "p", "session": "", "plan": "", "file_target": "max-core",
           "file_repo": "o/max-core"}
    (home / "feedback.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    (home / "feedback-pending").write_text("1\n", encoding="utf-8")
    (home / "feedback-targets.json").write_text(
        json.dumps({"targets": {"max-core": {"repo": "o/max-core", "commands": ["council"]}}}), encoding="utf-8")


def marker_fake_sl(tmp_path):
    out = tmp_path / "sl-ran"
    return plugin_copy(tmp_path, f"#!/bin/sh\necho \"$@\" > {out}.tmp && mv {out}.tmp {out}\n"), out


def test_retry_files_pending(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    pending_row(home)
    r, _ = run(ROOT / "hooks", home, {"PATH": fake_gh(tmp_path)})
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""
    f = home / "feedback-filing.json"
    end = time.monotonic() + 30
    while time.monotonic() < end and not (f.exists() and json.loads(f.read_text()).get("aaaaaaaaaaaa", {}).get("status") == "filed"):
        time.sleep(0.1)
    assert json.loads(f.read_text())["aaaaaaaaaaaa"]["status"] == "filed"


def test_session_end_fast(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    pending_row(home)
    r, secs = run(ROOT / "hooks", home, {"PATH": fake_gh(tmp_path, delay=SLEEP)})
    assert r.returncode == 0 and secs < 1
    time.sleep(SLEEP + 2)  # let the detached retry finish before the tmp folder goes


def test_no_marker_no_spawn(tmp_path):
    plug, out = marker_fake_sl(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    r, _ = run(plug / "hooks", home)
    assert r.returncode == 0 and not wait_for(out, 1.5)


def test_marker_spawns_fake_sl(tmp_path):
    plug, out = marker_fake_sl(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    (home / "feedback-pending").write_text("1\n")
    r, _ = run(plug / "hooks", home)
    assert r.returncode == 0 and wait_for(out)
    assert out.read_text().split() == ["feedback", "retry", "--quiet"]


def test_worker_no_spawn(tmp_path):
    plug, out = marker_fake_sl(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    (home / "feedback-pending").write_text("1\n")
    r, _ = run(plug / "hooks", home, {"SUPERLITE_FLEET_WORKER": "W2"})
    assert r.returncode == 0 and not wait_for(out, 1.5)


def test_fbremind_removed(tmp_path):
    home = tmp_path / "home"
    sessions = home / "telemetry" / "sessions"
    sessions.mkdir(parents=True)
    (sessions / "s1.fbremind").write_text("")
    (sessions / "s2.fbremind").write_text("")
    r, _ = run(ROOT / "hooks", home)
    assert r.returncode == 0 and not (sessions / "s1.fbremind").exists() and (sessions / "s2.fbremind").exists()
