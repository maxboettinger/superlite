# tests/scripts/test_capture_stop_bg_1180.py - the worker stop record says whether background work was in flight (#1180)
import json
from test_fleet_hooks import worker_env  # noqa: F401  (sd is a fixture)
from helpers.hooks import run_hook, sd  # noqa: F401  (sd is a fixture)


def hook(sd, stdin):
    r = run_hook("capture-worker-stop", stdin, worker_env(sd), sd.parent)
    assert r.returncode == 0
    return json.loads((sd / "metrics.jsonl").read_text().splitlines()[-1])


def inp(**extra):
    return json.dumps({"session_id": "s1", "transcript_path": "/t/w1.jsonl", "last_assistant_message": "Status: DONE", **extra})


def test_bg_true_when_tasks_in_flight(sd):
    tasks = [{"id": "bs5vdlml1", "type": "shell", "status": "running", "description": "dry run", "command": "maxapp testflight --skip-upload"}]
    rec = hook(sd, inp(background_tasks=tasks))
    assert rec["bg"] is True and rec["last"] == "Status: DONE"


def test_bg_false_when_empty(sd):
    assert hook(sd, inp(background_tasks=[]))["bg"] is False


def test_bg_absent_without_field(sd):
    assert "bg" not in hook(sd, inp())


def test_bg_ignores_text_mentioning_the_field(sd):
    assert hook(sd, inp(last_assistant_message='"background_tasks":[{"id":"x"}]', background_tasks=[]))["bg"] is False


def test_bg_pretty_printed_input(sd):
    stdin = json.dumps({"session_id": "s1", "transcript_path": "/t", "background_tasks": [{"id": "m1", "type": "monitor", "status": "running", "description": "watch"}]}, indent=2)
    assert hook(sd, stdin)["bg"] is True
