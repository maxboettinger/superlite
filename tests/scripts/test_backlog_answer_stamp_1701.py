"""#1701: a stamp-by-ruling answer runs test_layers.py stamp in the batch worktree."""
import json
import subprocess
import sys
import pytest
from helpers import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog_brief as bb  # noqa: E402
import backlog_run  # noqa: E402
from helpers.backlog import backlog_run_bk as bk, get, run, running, bs  # noqa: E402, F401

QTEXT = "Evals red on ai-asks-once"
PICK = "Main stamps the evals layer by ruling"
CMD = "python3 scripts/test_layers.py stamp headless --ruling 'x'"
LCTX = {"sl": "/x/sl", "repo": "o/r", "backlog_md": "b.md"}
OPTS = [{"label": PICK, "description": "stamp"}, {"label": "Wait for the fix", "description": "wait"}]


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)


def test_stamp_layer_examples():
    assert backlog_run.stamp_layer({"question": QTEXT, "options": []}, PICK, None) == "evals"
    assert backlog_run.stamp_layer({}, "Wait for the fix", {"runs": "main", "command": CMD}) == "headless"
    assert backlog_run.stamp_layer({}, "Main stamps it by ruling", {"runs": "main", "command": "rm -rf /"}) is None


def test_stamp_layer_label_rule():
    q = {"question": QTEXT, "options": OPTS}
    sl = backlog_run.stamp_layer
    assert sl({"question": "Evals red"}, "Do not stamp; wait for the fix", None) is None
    assert sl({"question": "Evals red"}, "Wait for the fix; note: main stamps by ruling later", None) is None
    assert sl(q, "Do not stamp evals by ruling", None) is None
    assert sl(q, "Stamp evals by ruling, never wait", None) is None
    assert sl(q, "Stamp the evals layer by ruling", None) is None  # matches no offered label
    assert sl({"options": [{"label": "Stamp evals and tui by ruling"}]}, "Stamp evals and tui by ruling", None) is None
    assert sl(q, PICK + "; note: no rush", None) == "evals"


def test_python_stamp_command_accepted():
    cmd = "python scripts/test_layers.py stamp tui --ruling 'x'"
    assert backlog_run.stamp_layer({}, "Wait", {"runs": "main", "command": cmd}) == "tui"


def setup(bk, tmp_path, script=True, by="main", step=None):
    wt = running(bk)
    bs.update(bs.path(bk.root), lambda d: bs.batch(d, "B1").update({"state": "needs_decision"}))
    if script:
        (wt / "scripts").mkdir(exist_ok=True)
        (wt / "scripts" / "test_layers.py").write_text("")
    qd = {"question": QTEXT, "header": "Evals", "options": OPTS, "multiSelect": False}
    (wt / ".superlite" / "question.json").write_text(json.dumps({"questions": [qd]}))
    f = tmp_path / "a.json"
    f.write_text(json.dumps({"answers": {QTEXT: PICK}, "by": by, **({"steps": {QTEXT: step}} if step else {})}))
    return wt, f


def fake_run(monkeypatch, rc=0, out="evals: stamped\n", err=""):
    calls = []

    def fake(argv, **kw):
        calls.append((argv, kw))
        return subprocess.CompletedProcess(argv, rc, out, err)
    monkeypatch.setattr(backlog_run.subprocess, "run", fake)
    return calls


def test_stamp_runs_in_worktree(bk, capsys, monkeypatch, tmp_path):
    wt, f = setup(bk, tmp_path, step={"runs": "main", "command": "python3 scripts/test_layers.py stamp evals --ruling 'x'", "why": "w"})
    calls = fake_run(monkeypatch)
    rc, out = run(capsys, "answer", "B1", "--file", str(f))
    assert rc == 0 and "B1 stamped evals: evals: stamped" in out
    ruling = f"main's answer to B1 question 1: {PICK}"
    assert [c[0] for c in calls] == [[sys.executable, "scripts/test_layers.py", "stamp", "evals", "--ruling", ruling, "--root", str(wt)]]
    assert str(calls[0][1]["cwd"]) == str(wt)
    msg = [c[1] for c in bk.calls if c[0] == "text"][-1][3]
    assert backlog_run.STAMPED.format(layer="evals", out="evals: stamped") in msg
    assert not get(bk, "B1").get("main_steps")


def test_stamp_failure_refuses(bk, capsys, monkeypatch, tmp_path):
    wt, f = setup(bk, tmp_path)
    fake_run(monkeypatch, rc=1, out="", err="boom")
    rc, out = run(capsys, "answer", "B1", "--file", str(f))
    assert rc == 2 and "boom" in out
    assert (wt / ".superlite" / "question.json").is_file() and not (wt / ".superlite" / "answer-1.json").exists()
    assert get(bk, "B1")["state"] == "needs_decision"


def test_no_script_no_stamp(bk, capsys, monkeypatch, tmp_path):
    wt, f = setup(bk, tmp_path, script=False)
    calls = fake_run(monkeypatch)
    assert run(capsys, "answer", "B1", "--file", str(f))[0] == 0
    assert calls == [] and (wt / ".superlite" / "answer-1.json").is_file()


def test_user_answer_stamps_too(bk, capsys, monkeypatch, tmp_path):
    wt, f = setup(bk, tmp_path, by="user")
    calls = fake_run(monkeypatch)
    assert run(capsys, "answer", "B1", "--file", str(f))[0] == 0
    assert calls[0][0][5] == f"Max's answer to B1 question 1: {PICK}"


def test_brief_has_stamp_option_line():
    lines = bb.lead_brief({"id": "B1", "issues": [7]}, LCTX).splitlines()
    from test_backlog_brief_626 import RULE
    assert lines[lines.index(RULE) + 1] == bb.STAMP_OPTION
    assert '"runs": "main"' in bb.STAMP_OPTION and "stamp evals --ruling" in bb.STAMP_OPTION


@pytest.mark.parametrize("exc", [subprocess.TimeoutExpired("x", 120), OSError("gone")])
def test_stamp_timeout_or_oserror_refuses(bk, capsys, monkeypatch, tmp_path, exc):
    wt, f = setup(bk, tmp_path)
    kws = []

    def fake(argv, **kw):
        kws.append(kw)
        raise exc
    monkeypatch.setattr(backlog_run.subprocess, "run", fake)
    rc, out = run(capsys, "answer", "B1", "--file", str(f))
    assert rc == 2 and kws[0]["timeout"] == 120
    assert not (wt / ".superlite" / "answer-1.json").exists() and get(bk, "B1")["state"] == "needs_decision"


def test_ruling_text_uses_label_not_note(bk, capsys, monkeypatch, tmp_path):
    wt, f = setup(bk, tmp_path)
    f.write_text(json.dumps({"answers": {QTEXT: PICK + "; note: later, please"}, "by": "main"}))
    calls = fake_run(monkeypatch)
    assert run(capsys, "answer", "B1", "--file", str(f))[0] == 0
    assert calls[0][0][5] == f"main's answer to B1 question 1: {PICK}"


def test_partial_stamp_names_the_stamped_layers(bk, capsys, monkeypatch, tmp_path):
    wt, f = setup(bk, tmp_path)
    q2, pick2 = "Tui red on x", "Main stamps the tui layer by ruling"
    qd = [{"question": QTEXT, "header": "Evals", "options": OPTS, "multiSelect": False},
          {"question": q2, "header": "Tui", "options": [{"label": pick2, "description": "s"}, {"label": "Wait", "description": "w"}], "multiSelect": False}]
    (wt / ".superlite" / "question.json").write_text(json.dumps({"questions": qd}))
    f.write_text(json.dumps({"answers": {QTEXT: PICK, q2: pick2}, "by": "main"}))
    n = []

    def fake(argv, **kw):
        n.append(argv)
        return subprocess.CompletedProcess(argv, 0 if len(n) == 1 else 1, "ok\n", "" if len(n) == 1 else "boom")
    monkeypatch.setattr(backlog_run.subprocess, "run", fake)
    rc, out = run(capsys, "answer", "B1", "--file", str(f))
    assert rc == 2 and "boom" in out and "already stamped: evals" in out
