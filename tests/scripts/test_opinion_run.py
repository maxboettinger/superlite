import sys
import pytest
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import opinion_run  # noqa: E402
import t3_client  # noqa: E402

REC = {"project": "p1", "sha": "abc", "stage": "review", "member": "sol", "nonce": "n1"}
KEYS = ["project", "baseRef", "instance", "model", "options", "title", "brief", "schema", "caller", "timeout"]


def make(timeout=900, **rec):
    return opinion_run.payload({**REC, **rec}, "B", "{}", "codex", "gpt-6.2-sol", timeout)


def test_payload(monkeypatch):
    monkeypatch.setenv("T3CODE_THREAD_ID", "t9")
    got = make()
    assert got == {"project": "p1", "baseRef": "abc", "instance": "codex", "model": "gpt-6.2-sol",
                   "options": [{"id": "reasoningEffort", "value": "high"}], "title": "sl opinion review sol n1",
                   "brief": "B", "schema": "{}", "caller": "t9", "timeout": "15 minutes"}
    assert sorted(got) == sorted(KEYS)


def test_payload_without_caller(monkeypatch):
    monkeypatch.delenv("T3CODE_THREAD_ID", raising=False)
    assert make()["caller"] == ""


def test_timeout_minutes_round_up():
    assert make(900)["timeout"] == "15 minutes"
    assert make(61)["timeout"] == "2 minutes"
    assert make(60)["timeout"] == "1 minute"


def test_start_repeats_with_stored_key_and_input(monkeypatch):
    calls = []

    def fake(workflow, key, payload):
        calls.append((workflow, key, payload))
        return {"run": {"runId": "wf-1", "status": "running", "result": None, "detail": None}, "steps": []}

    monkeypatch.setattr(opinion_run.t3_client, "workflow_start", fake)
    rec = {"key": "n1", "input": {"a": 1}}
    assert opinion_run.start(rec) == "wf-1"
    assert opinion_run.start(rec) == "wf-1"
    assert calls == [("member-call", "n1", {"a": 1})] * 2


@pytest.mark.parametrize("answer", [{}, {"run": {}}, {"run": None}, {"run": {"runId": ""}}, []])
def test_start_missing_run_id(monkeypatch, answer):
    monkeypatch.setattr(opinion_run.t3_client, "workflow_start", lambda *a: answer)
    with pytest.raises(t3_client.T3Error) as e:
        opinion_run.start({"key": "n1", "input": {}})
    assert e.value.code == "parse"


def test_view_completed():
    show = {"run": {"runId": "wf-1", "status": "completed", "result": {"value": {"verdict": "OK"}, "thread": {"threadId": "thr-1"}}, "detail": None}, "steps": []}
    assert opinion_run.view(show) == {"status": "completed", "thread": "thr-1", "output": {"verdict": "OK"}, "detail": ""}


def test_view_thread_from_steps_when_no_result():
    show = {"run": {"runId": "wf-2", "status": "paused", "result": None, "detail": "gave up"},
            "steps": [{"name": "member", "status": "failed", "threadId": "thr-2"}]}
    assert opinion_run.view(show) == {"status": "paused", "thread": "thr-2", "output": None, "detail": "gave up"}


def test_view_no_thread():
    show = {"run": {"runId": "wf-3", "status": "running", "result": None, "detail": None}, "steps": []}
    assert opinion_run.view(show)["thread"] is None


def test_terminal():
    assert opinion_run.TERMINAL == frozenset({"completed", "failed", "cancelled"})
    assert opinion_run.WORKFLOW == "member-call"


@pytest.mark.parametrize("show", [
    {"run": []},
    {"run": "x"},
    {"run": {"result": []}},
    {"run": {"result": "x"}},
    {"run": {"result": {"thread": "thr-1"}}},
    {"run": {"result": {"thread": []}}},
    {"run": {}, "steps": {"a": 1}},
    {"run": {}, "steps": ["x"]},
    {"run": {}, "steps": [[]]},
])
def test_view_malformed_shape_is_a_parse_error(show):
    with pytest.raises(t3_client.T3Error) as e:
        opinion_run.view(show)
    assert e.value.code == "parse"
