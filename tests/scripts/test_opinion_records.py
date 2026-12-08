import json
import os
import subprocess
import sys
import threading
import time

import _codexfake
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import opinion_records  # noqa: E402

LAUNCH = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import opinion_records; "
          "sys.exit(opinion_records.launch(Path(sys.argv[2]), sys.argv[3], sys.argv[4:]))")
PRINT_PID = [sys.executable, "-c", "import os; print(os.getpid())"]


def marker_argv(marker):
    return [sys.executable, "-c", "import sys; open(sys.argv[1], 'w').close()", str(marker)]


def launcher(sd, nonce, argv):
    return subprocess.Popen([sys.executable, "-c", LAUNCH, str(SCRIPTS), str(sd), nonce, *argv], stdout=subprocess.PIPE, text=True)


def test_claim_writes_starting_record(tmp_path):
    rec = opinion_records.claim(tmp_path, "sol", "review", {"root": "/r/ü", "project": "p1"})
    p = opinion_records.path(tmp_path, rec["nonce"])
    assert p == tmp_path / "opinions" / "threads" / f"{rec['nonce']}.json"
    assert json.loads(p.read_text(encoding="utf-8")) == rec == opinion_records.load(tmp_path, rec["nonce"])
    assert len(rec["nonce"]) == 16 and isinstance(rec["created"], float)
    assert (rec["member"], rec["stage"], rec["state"], rec["opinion_pid"]) == ("sol", "review", "starting", os.getpid())
    assert (rec["client_pid"], rec["thread"], rec["root"], rec["project"]) == (None, None, "/r/ü", "p1")


def test_second_claim_skipped_while_open(tmp_path):
    rec = opinion_records.claim(tmp_path, "sol", "review", {})
    for state in ("starting", "submitted", "pending"):
        opinion_records.update(tmp_path, rec["nonce"], state=state)
        assert opinion_records.claim(tmp_path, "sol", "plan", {}) is None
    assert opinion_records.claim(tmp_path, "astra", "review", {})["member"] == "astra"


def test_claim_again_after_done(tmp_path):
    for state in ("done", "failed"):
        rec = opinion_records.claim(tmp_path, "sol", "review", {})
        opinion_records.update(tmp_path, rec["nonce"], state=state)
    assert opinion_records.claim(tmp_path, "sol", "review", {}) is not None


def test_concurrent_claims_give_one_record(tmp_path):
    got = []
    threads = [threading.Thread(target=lambda: got.append(opinion_records.claim(tmp_path, "sol", "review", {}))) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(got) == 20 and len([r for r in got if r]) == 1


def test_open_records_and_missing(tmp_path):
    assert opinion_records.open_records(tmp_path) == []
    assert opinion_records.load(tmp_path, "0123456789abcdef") is None
    a = opinion_records.claim(tmp_path, "astra", "plan", {})
    s = opinion_records.claim(tmp_path, "sol", "plan", {})
    opinion_records.update(tmp_path, a["nonce"], state="done")
    opinion_records.update(tmp_path, s["nonce"], state="pending", thread="thr-1")
    assert [(r["nonce"], r["state"], r["thread"]) for r in opinion_records.open_records(tmp_path)] == [(s["nonce"], "pending", "thr-1")]


def test_launch_exits_when_record_closed(tmp_path):
    rec = opinion_records.claim(tmp_path, "sol", "review", {})
    opinion_records.update(tmp_path, rec["nonce"], state="failed")
    marker = tmp_path / "ran"
    for nonce in (rec["nonce"], "0123456789abcdef"):
        p = launcher(tmp_path, nonce, marker_argv(marker))
        p.communicate(timeout=30)
        assert p.returncode == 0
    assert not marker.exists()
    assert opinion_records.load(tmp_path, rec["nonce"])["client_pid"] is None


def test_launch_waits_for_lock_and_sees_late_close(tmp_path):
    rec = opinion_records.claim(tmp_path, "sol", "review", {})
    marker = tmp_path / "ran"
    with opinion_records.locked(tmp_path):
        p = launcher(tmp_path, rec["nonce"], marker_argv(marker))
        time.sleep(0.5)
        assert p.poll() is None and not marker.exists()
        opinion_records.path(tmp_path, rec["nonce"]).write_text(json.dumps({**rec, "state": "failed"}))
    p.communicate(timeout=30)
    assert p.returncode == 0 and not marker.exists()


def test_launch_marks_submitted_and_execs(tmp_path):
    rec = opinion_records.claim(tmp_path, "sol", "review", {})
    p = launcher(tmp_path, rec["nonce"], PRINT_PID)
    out, _ = p.communicate(timeout=30)
    got = opinion_records.load(tmp_path, rec["nonce"])
    assert p.returncode == 0
    assert (got["state"], got["client_pid"]) == ("submitted", int(out))
    assert int(out) == p.pid


def test_update_under_lock_from_threads(tmp_path):
    nonce = opinion_records.claim(tmp_path, "sol", "review", {})["nonce"]
    threads = [threading.Thread(target=opinion_records.update, args=(tmp_path, nonce), kwargs={f"f{i}": i}) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    rec = opinion_records.load(tmp_path, nonce)
    assert [rec.get(f"f{i}") for i in range(20)] == list(range(20))


WINDOWS_CLI = """
import argparse, json, os, pathlib, subprocess, sys, time, types
calls = []
sys.modules["fcntl"] = None  # `import fcntl` raises ImportError, as on Windows
sys.modules["msvcrt"] = types.SimpleNamespace(LK_LOCK=1, LK_UNLCK=0, locking=lambda fd, mode, n: calls.append(mode))
sys.path.insert(0, sys.argv[1])
os.name = "nt"  # only while the lock module loads: pathlib cannot build paths under it here
import incident
os.name = "posix"
import opinion
code = opinion.main(sys.argv[2:])
print("locks:", calls.count(1), calls.count(0))
sys.exit(code)
"""


def test_opinion_cli_runs_codex_without_fcntl(tmp_path):
    plan = tmp_path / "plan.md"
    plan.write_text("# Plan\n", encoding="utf-8")
    dropped = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_ROLE", "SUPERLITE_STATE_DIR")
    env = {k: v for k, v in os.environ.items() if k not in dropped}
    env.update(SUPERLITE_HARNESS="claude-code", SUPERLITE_CODEX_BIN=str(_codexfake.FAKE),
               FAKE_CODEX_OUTPUT='{"verdict": "APPROVE", "findings": []}')
    r = subprocess.run([sys.executable, "-c", WINDOWS_CLI, str(SCRIPTS), "run", "--stage", "plan", "--plan", str(plan),
                        "--input", str(plan), "--member", "sol"], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert "opinion: sol APPROVE findings=0" in r.stdout
    taken, released = map(int, r.stdout.rsplit("locks: ", 1)[1].split())
    assert taken == released > 0


def test_pid_alive():
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait(timeout=30)
    assert opinion_records.pid_alive(os.getpid()) is True
    assert opinion_records.pid_alive(child.pid) is False
    for bad in (None, "x", 0, -1, True):
        assert opinion_records.pid_alive(bad) is False


def test_pid_alive_on_windows_never_signals(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(opinion_records.os, "kill", lambda pid, sig: sent.append((pid, sig)))  # on nt, signal 0 is CTRL_C_EVENT
    monkeypatch.setattr(opinion_records.os, "name", "nt")
    assert opinion_records.pid_alive(4242) is True  # no probe: unknown counts as alive, so no caller closes a live record
    for bad in (None, "x", 0, -1, True):
        assert opinion_records.pid_alive(bad) is False
    import opinion_cleanup
    rec = opinion_records.claim(tmp_path, "sol", "review", {"root": str(tmp_path), "project": "p1"})
    assert opinion_cleanup.clean_one(tmp_path, rec) == (False, [])  # a starting record with an unknown launcher stays open
    assert sent == []
