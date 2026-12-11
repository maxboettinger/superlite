"""Telemetry events, agents, bash, sessions and fleet records."""
import contextlib
import json
import os
import pytest
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from helpers import SCRIPTS
from helpers.fleet import (
    FleetIoFakeHerdr as FakeHerdr, FakeHerdr as FakeHerdrStopped, fleet_io_world, fleet_remote_worker_world, Routed,
    world,
)
from hook_cmd import hook_argv

from unit.fleet_support import started

from superlite.core import telemetry
from superlite.fleet import (
    cli as fleet, io as fleet_io, remote_worker as fleet_remote_worker, state as fleet_state, wire as fleet_wire,
)
from superlite.hooks.dispatch import legacy_hooks
from superlite.reporting import telemetry_agents
from helpers import ENTRY  # noqa: E402 | runs one packaged tool: [python, ENTRY, <tool>]


# --- telemetry_agents_933 -------------------------------------------------------------------------------------------
# #933 T5: `dispatch`, `agent_stop` and `review` lines from capture-agent-launch and capture-agent-stop.

ROOT = Path(__file__).resolve().parents[2]
LAUNCH = hook_argv("capture-agent-launch")
STOP = hook_argv("capture-agent-stop")
_GIT_BASH = r"C:\Program Files\Git\bin\bash.exe"
BASH_AGENTS = _GIT_BASH if os.name == "nt" and os.path.exists(_GIT_BASH) else shutil.which("bash")
SESSION_ENV = ("CLAUDE_CODE_SESSION_ID", "SUPERLITE_SESSION_ID", "SUPERLITE_STATE_DIR")


@pytest.fixture
def proj(tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "stable.json").write_text('{"run_id": "20261116T130500Z-a1b2c3"}')
    return tmp_path


def run(hook, proj, payload):
    env = {k: v for k, v in os.environ.items() if k not in SESSION_ENV}
    env["CLAUDE_PROJECT_DIR"] = str(proj)
    return subprocess.run([BASH_AGENTS, *hook], input=json.dumps(payload), capture_output=True, text=True, env=env, cwd=proj)


def launch(desc="T3 parser", model="claude-sonnet-5-5", agent_id="a1", typ="superlite:implementer"):
    return {"tool_name": "Agent", "session_id": "s1",
            "tool_input": {"subagent_type": typ, "description": desc, "prompt": "secret prompt"},
            "tool_response": {"status": "async_launched", "agentId": agent_id, "description": desc,
                              "resolvedModel": model}}


def entry(ts, mid, text=None, tools=0, usage=None):
    content = [{"type": "tool_use", "id": f"{mid}-{i}", "name": "Read", "input": {}} for i in range(tools)]
    if text is not None:
        content.append({"type": "text", "text": text})
    return {"type": "assistant", "timestamp": ts, "isSidechain": True,
            "message": {"id": mid, "model": "claude-sonnet-5-5", "content": content, "usage": usage or {}}}


def transcript(tmp_path, last="Status: DONE", name="t.jsonl"):
    rows = [
        {"type": "user", "timestamp": "2026-11-16T12:00:00.000Z", "message": {"content": "private task text"}},
        entry("2026-11-16T12:00:10.000Z", "m1", tools=2,
              usage={"input_tokens": 60, "output_tokens": 10, "cache_read_input_tokens": 20, "cache_creation_input_tokens": 4}),
        entry("2026-11-16T12:00:30.000Z", "m2", text=last, tools=1,
              usage={"input_tokens": 100, "output_tokens": 20, "cache_read_input_tokens": 50,
                     "cache_creation": {"ephemeral_5m_input_tokens": 6, "ephemeral_1h_input_tokens": 4}}),
    ]
    p = tmp_path / name
    p.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    return p


def stop_payload(tr, typ="superlite:implementer", agent_id="a1"):
    return {"hook_event_name": "SubagentStop", "agent_id": agent_id, "agent_type": typ, "session_id": "s1",
            "agent_transcript_path": str(tr), "last_assistant_message": "x"}


def events(kind):
    return [e for e in telemetry.read_events() if e["kind"] == kind]


def test_kind_dispatch_agent_launch(proj):
    r = run(LAUNCH, proj, launch())
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    (e,) = events("dispatch")
    assert telemetry.validate(e) == []
    assert (e["task"], e["role"], e["agent_type"], e["model"]) == ("T3", "implementer", "superlite:implementer", "claude-sonnet-5-5")
    assert e["run"] == "20261116T130500Z-a1b2c3" and e["session"] == "s1"
    assert "parser" not in json.dumps(e) and "secret" not in json.dumps(e)
    assert (proj / ".superlite" / "metrics.jsonl").exists()


def test_kind_dispatch_agent_launch_no_task_id(proj):
    run(LAUNCH, proj, launch(desc="Review the thing"))
    (e,) = events("dispatch")
    assert e["task"] is None and telemetry.validate(e) == []


def test_kind_agent_stop_subagent(proj, tmp_path):
    tr = transcript(tmp_path)
    run(LAUNCH, proj, launch())
    r = run(STOP, proj, stop_payload(tr))
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    (e,) = events("agent_stop")
    assert telemetry.validate(e) == []
    assert e["role"] == "implementer" and e["model"] == "claude-sonnet-5-5" and e["status"] == "DONE"
    assert e["tokens"] == {"in": 160, "out": 30, "cache_read": 70, "cache_write": 14}
    assert e["tool_calls"] == 3 and e["duration_s"] == 30.0 and e["cost_usd"] > 0
    assert e["task"] == "T3" and e["session"] == "s1"
    assert "private task" not in json.dumps(e)
    assert events("review") == []


def test_agent_stop_function(tmp_path):
    tr = transcript(tmp_path)
    d = telemetry_agents.agent_stop(tr, "superlite:implementer")
    assert d["role"] == "implementer" and d["status"] == "DONE" and d["tool_calls"] == 3
    assert d["tokens"]["in"] == 160 and d["task"] is None
    assert telemetry_agents.agent_stop(tmp_path / "none.jsonl", "superlite:implementer") is None


def test_kind_review_final_reviewer(proj, tmp_path):
    last = "Verdict: CHANGES_REQUESTED\n- a.py:3 - bad - fix it - tier 1\n- b.py:9 - worse - fix it - tier 1\n"
    tr = transcript(tmp_path, last=last)
    run(STOP, proj, stop_payload(tr, "superlite:final-reviewer"))
    (e,) = events("review")
    assert telemetry.validate(e) == []
    assert (e["review_kind"], e["verdict"], e["findings"], e["round"]) == ("final", "CHANGES_REQUESTED", 2, 1)
    assert "bad" not in json.dumps(e)
    run(STOP, proj, stop_payload(tr, "superlite:final-reviewer"))
    assert [x["round"] for x in events("review")] == [1, 2]
    assert len(events("agent_stop")) == 2


def test_kind_review_package_reviewer(proj, tmp_path):
    tr = transcript(tmp_path, last="Verdict: APPROVED\n")
    run(STOP, proj, stop_payload(tr, "superlite:package-reviewer"))
    (e,) = events("review")
    assert (e["review_kind"], e["verdict"], e["findings"], e["round"]) == ("package", "APPROVED", 0, 1)


def test_agent_stop_missing_transcript(proj, tmp_path):
    r = run(STOP, proj, stop_payload(tmp_path / "gone.jsonl"))
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    assert events("agent_stop") == []
    rows = [json.loads(x) for x in (proj / ".superlite" / "metrics.jsonl").read_text().splitlines()]
    assert [x["ev"] for x in rows] == ["stop"]


def test_agent_hooks_outside_run_silent(tmp_path):
    (tmp_path / ".git").mkdir()
    tr = transcript(tmp_path)
    for hook, payload in ((LAUNCH, launch()), (STOP, stop_payload(tr))):
        r = run(hook, tmp_path, payload)
        assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    assert telemetry.read_events() == []


def test_kind_review_null_run_round(tmp_path):
    tr = transcript(tmp_path, last="Verdict: APPROVED\n")
    for task in (None, None, "FR2"):
        telemetry_agents._review(tr, "final-reviewer", None, {"status": "APPROVED", "task": task}, str(tmp_path))
    rounds = [e["round"] for e in events("review")]
    assert rounds == [None, None, 2]
    assert all(telemetry.validate(e) == [] for e in events("review"))


# --- telemetry_bash_933 ---------------------------------------------------------------------------------------------
# The bash telemetry writer hooks/telemetry.sh (#933): same line shape as the Python writer, fail open.

SCRIPTS_BASH = ROOT / "skills" / "subagent-driven-development" / "scripts"
LIB = ROOT / "hooks" / "telemetry.sh"
BASH = shutil.which("bash")


@pytest.fixture
def _clean_env(monkeypatch, tmp_path):
    for var in ("SUPERLITE_TELEMETRY", "CLAUDE_CODE_SESSION_ID", "SUPERLITE_SESSION_ID", "SUPERLITE_STATE_DIR",
                "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_WORKER", "CLAUDE_CONFIG_DIR", "SUPERLITE_HARNESS",
                "SL_SD", "SL_TEL_SESSION", "SL_TEL_CWD", "PYTEST_CURRENT_TEST"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".git").mkdir()


def home() -> Path:
    return Path(os.environ["SUPERLITE_HOME"])


def sh(script, **env):
    e = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    e.update(env)
    return subprocess.run([BASH, "-c", f". '{LIB}'; {script}"], capture_output=True, text=True, env=e)


@pytest.mark.usefixtures("_clean_env")
def test_bash_json_helper():
    r = sh("""sl_tel_json V 'a"b\\c'; echo "$V"; sl_tel_json V ''; echo "$V"; sl_tel_json V abcdefgh 3; echo "$V\"""")
    assert r.returncode == 0
    assert r.stdout.splitlines() == ['"a\\"b\\\\c"', "null", '"abc"']


@pytest.mark.usefixtures("_clean_env")
def test_kind_gate_bash_example():
    r = sh("SL_TEL_SESSION=s1 SL_TEL_CWD=/tmp/p; sl_tel_gate block-unsafe-kill block kill-pattern Bash 'pkill -f node'")
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    (line,) = telemetry.read_events()
    assert telemetry.validate(line) == []
    assert line["v"] == 1 and line["kind"] == "gate" and line["session"] == "s1" and line["harness"] == "claude-code"
    assert (line["hook"], line["decision"], line["rule"], line["tool"], line["target"]) == (
        "block-unsafe-kill", "block", "kill-pattern", "Bash", "pkill -f node")
    assert line["version"] == json.loads((ROOT / "package.json").read_text())["version"]


@pytest.mark.usefixtures("_clean_env")
def test_kind_mode_bash_fragment():
    r = sh("""sl_tel_json M feature; sl_tel_emit mode "\\"mode\\":$M\"""", CLAUDE_CODE_SESSION_ID="abc")
    assert r.returncode == 0
    (line,) = telemetry.read_events()
    assert telemetry.validate(line) == []
    assert line["mode"] == "feature" and line["session"] == "abc"


@pytest.mark.usefixtures("_clean_env")
def test_bash_escapes_quotes_backslash_newline():
    target = 'a"b\\c\td\te'
    r = sh('sl_tel_gate h block r Bash "$T"', T=target)
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    raw = (home() / "events.jsonl").read_text().splitlines()
    assert len(raw) == 1
    line = json.loads(raw[0])
    assert telemetry.validate(line) == []
    assert line["target"] == 'a"b\\c d e'


@pytest.mark.usefixtures("_clean_env")
def test_bash_target_cut_and_line_cap():
    sh('sl_tel_gate h block r Bash "$T"', T="x" * 1000)
    (line,) = telemetry.read_events()
    assert len(line["target"]) == 200
    assert len((home() / "events.jsonl").read_bytes()) <= 4096


@pytest.mark.usefixtures("_clean_env")
def test_bash_line_matches_python_keys(tmp_path):
    sh("sl_tel_gate h block r Bash t")
    assert telemetry.emit("gate", hook="h", decision="block", rule="r", tool="Bash", target="t")
    a, b = telemetry.read_events()
    assert list(a) == list(b)
    assert telemetry.validate(a) == [] and telemetry.validate(b) == []
    assert a["repo_root"] == b["repo_root"]


@pytest.mark.usefixtures("_clean_env")
def test_bash_read_only_home_silent(tmp_path):
    h = tmp_path / "ro"
    h.mkdir()
    h.chmod(0o500)
    try:
        r = sh("sl_tel_gate h block r Bash t; sl_tel_emit mode '\"mode\":\"x\"'; echo done", SUPERLITE_HOME=str(h))
    finally:
        h.chmod(0o700)
    assert r.returncode == 0 and r.stdout == "done\n" and r.stderr == ""
    assert list(h.iterdir()) == []


@pytest.mark.usefixtures("_clean_env")
def test_bash_off_switches(tmp_path):
    sh("sl_tel_gate h block r Bash t", SUPERLITE_TELEMETRY="0")
    assert not (home() / "events.jsonl").exists()
    home().mkdir(parents=True, exist_ok=True)
    (home() / "telemetry-off").write_text("")
    sh("sl_tel_gate h block r Bash t")
    assert not (home() / "events.jsonl").exists()
    (home() / "telemetry-off").unlink()
    e = {k: v for k, v in os.environ.items() if k != "SUPERLITE_HOME"}
    e["PYTEST_CURRENT_TEST"] = "x"
    e["HOME"] = str(tmp_path / "fakehome")
    subprocess.run([BASH, "-c", f". '{LIB}'; sl_tel_gate h block r Bash t"], env=e, capture_output=True)
    assert not (tmp_path / "fakehome").exists()
    assert sh("sl_tel_gate h block r Bash t").returncode == 0
    assert len(telemetry.read_events()) == 1


@pytest.mark.usefixtures("_clean_env")
def test_bash_run_from_sl_sd(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "stable.json").write_text('{"x": 1, "run_id" : "R1"}')
    sh("sl_tel_gate h block r Bash t", SL_SD=str(sd))
    sh("sl_tel_gate h block r Bash t")
    a, b = telemetry.read_events()
    assert a["run"] == "R1" and b["run"] is None


@pytest.mark.usefixtures("_clean_env")
def test_bash_session_and_fleet_context(tmp_path):
    sh("sl_tel_gate h block r Bash t", SUPERLITE_SESSION_ID="s2", SUPERLITE_FLEET_WORKER="W1",
       SUPERLITE_FLEET_ROLE="implementer", SL_TEL_CWD=str(tmp_path / "sub"))
    (line,) = telemetry.read_events()
    assert (line["session"], line["worker"], line["role"]) == ("s2", "W1", "implementer")
    assert line["repo_root"] == str(tmp_path)


@pytest.mark.usefixtures("_clean_env")
def test_bash_session_file():
    r = sh("sl_tel_session_file s-1_A start; echo \"rc=$? f=$SL_TEL_FILE\"; sl_tel_session_file '../x' start; "
           "echo \"rc=$? f=[$SL_TEL_FILE]\"; sl_tel_session_file '' mode; echo \"rc=$? f=[$SL_TEL_FILE]\"")
    out = r.stdout.splitlines()
    assert len(out) == 3
    assert out[0].startswith("rc=0 f=" + str(home())) and out[0].endswith("/telemetry/sessions/s-1_A.start")
    assert out[1:] == ["rc=1 f=[]", "rc=1 f=[]"]


@pytest.mark.usefixtures("_clean_env")
def test_bash_session_file_prints_nothing_and_spawns_no_subshell():
    r = sh("sl_tel_session_file s1 mode; echo done")
    assert r.stdout == "done\n"
    for hook in ("session-start", "dispatch"):
        text = (LIB.parent / hook).read_text(encoding="utf-8")
        assert "$(sl_tel_session_file" not in text


@pytest.mark.usefixtures("_clean_env")
def test_bash_timestamp_fallback_without_epochrealtime():
    r = sh("unset EPOCHREALTIME; sl_tel_gate h block r Bash t; EPOCHREALTIME=; sl_tel_gate h block r Bash t")
    assert r.returncode == 0
    lines = telemetry.read_events()
    assert len(lines) == 2 and all(telemetry.validate(x) == [] for x in lines)


@pytest.mark.usefixtures("_clean_env")
def test_bash32_lint_passes():
    from helpers.hooks import offences
    text = LIB.read_text(encoding="utf-8")
    assert offences(text) == []
    assert b"\r" not in LIB.read_bytes()
    assert subprocess.run([BASH, "-n", str(LIB)]).returncode == 0


@pytest.mark.usefixtures("_clean_env")
def test_bash_line_cap_counts_bytes_not_characters():
    big = "€" * 200
    sh(
        "SL_TEL_SESSION=\"$BIG\"; sl_tel_gate h block r Bash \"$BIG\"",
        BIG=big,
        LC_ALL="C.UTF-8",
        CLAUDE_CONFIG_DIR="€" * 500,
        SUPERLITE_FLEET_WORKER=big,
        SUPERLITE_FLEET_ROLE=big,
    )
    p = home() / "events.jsonl"
    assert not p.exists() or len(p.read_bytes()) <= 4096
    assert not p.exists() or p.read_bytes() == b""


@pytest.mark.usefixtures("_clean_env")
def test_bash_gate_target_cut_at_newline_and_heredoc():
    sh('sl_tel_gate h block r Bash "$T"', T="cat > f.txt <<EOF\nsecret body\nEOF")
    sh('sl_tel_gate h block r Bash "$T"', T="echo hi\nsecret body")
    sh('sl_tel_gate h block r Bash "$T"', T="cat <<'EOF' > f")
    lines = telemetry.read_events()
    assert [ln["target"] for ln in lines] == ["cat > f.txt ", "echo hi", "cat "]
    assert "secret" not in (home() / "events.jsonl").read_text()


# --- telemetry_dead_937 ---------------------------------------------------------------------------------------------

def lines(kind): return [e for e in telemetry.read_events() if e["kind"] == kind]


def fj(w): return json.loads((w.sd / "fleet.json").read_text())["workers"]


def set_worker(w, wid, **kw):
    d = json.loads((w.sd / "fleet.json").read_text()); d["workers"][wid].update(kw)
    (w.sd / "fleet.json").write_text(json.dumps(d))


def test_kind_agent_stop_dead_in_wait(fleet_io_world):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl")
    sent = fleet_io_world.clock.t[0]
    fleet_io_world.fh.states = [{"sl-proj-w2": "working"}]; fleet_io_world.fh.gone = {"sl-proj-w1"}
    out = fleet_io.wait(fleet_io_world.sd, ["W1"], 60000)
    assert [r["status"] for r in out] == ["DEAD"]
    (e,) = lines("agent_stop")
    assert telemetry.validate(e) == []
    assert (e["status"], e["task"], e["role"], e["model"], e["account"], e["machine"], e["effort"]) == \
        ("DEAD", "T3", "implementer", "sonnet", "claude1", None, None)
    assert (e["tokens"], e["cost_usd"], e["tool_calls"]) == (None, None, None)
    assert 0 <= e["duration_s"] <= round((fleet_io_world.clock.t[0] - sent) / 1000, 1)
    assert lines("review") == []


def test_kind_agent_stop_dead_once(fleet_io_world):
    set_worker(fleet_io_world, "W1", state="busy", task="T4", sent=fleet_io_world.clock.t[0])
    fleet.mark_dead(fleet_io_world.sd, "W1")
    fleet.mark_dead(fleet_io_world.sd, "W1")
    assert fj(fleet_io_world)["W1"]["dead"] is True
    (e,) = lines("agent_stop")
    assert telemetry.validate(e) == [] and (e["status"], e["task"], e["duration_s"]) == ("DEAD", "T4", 0.0)


def test_kind_agent_stop_dead_idle_worker(fleet_io_world):
    set_worker(fleet_io_world, "W2", role="research", last_task="R1")
    fleet.mark_dead(fleet_io_world.sd, "W2")
    (e,) = lines("agent_stop")
    assert telemetry.validate(e) == []
    assert (e["status"], e["role"], e["task"], e["duration_s"], e["model"]) == ("DEAD", "research", None, None, "sonnet")


def test_kind_agent_stop_dead_reviewer_writes_no_review(fleet_io_world):
    set_worker(fleet_io_world, "W1", role="final-reviewer", state="busy", task="FR2", sent=fleet_io_world.clock.t[0] - 3000)
    fleet.mark_dead(fleet_io_world.sd, "W1")
    (e,) = lines("agent_stop")
    assert telemetry.validate(e) == []
    assert (e["status"], e["role"], e["task"], e["duration_s"]) == ("DEAD", "final-reviewer", None, 3.0)
    assert lines("review") == []


def test_kind_agent_stop_dead_send_not_found(fleet_io_world, capsys):
    def gone(name, text, until, timeout_ms): raise fleet_io_world.fh.HerdrError("agent_not_found", "gone")
    fleet_io_world.fh.prompt = gone
    assert fleet_io.main(["send", "W1", "--text", "hi"]) == 2
    assert fj(fleet_io_world)["W1"]["dead"] is True
    (e,) = lines("agent_stop")
    assert telemetry.validate(e) == [] and e["status"] == "DEAD" and e["role"] == "implementer"


def test_kind_agent_stop_dead_unknown_worker_writes_nothing(fleet_io_world):
    fleet.mark_dead(fleet_io_world.sd, "W9")
    assert lines("agent_stop") == []


def test_mark_dead_fails_open(fleet_io_world, monkeypatch):
    def boom(*a, **k): raise SystemExit(3)
    monkeypatch.setattr(telemetry, "emit", boom)
    fleet.mark_dead(fleet_io_world.sd, "W1")
    assert fj(fleet_io_world)["W1"]["state"] == "stopped" and fj(fleet_io_world)["W1"]["dead"] is True


def test_kind_agent_stop_dead_off_switch(fleet_io_world, monkeypatch):
    monkeypatch.setenv("SUPERLITE_TELEMETRY", "0")
    fleet.mark_dead(fleet_io_world.sd, "W1")
    assert fj(fleet_io_world)["W1"]["dead"] is True
    assert lines("agent_stop") == []


def test_docs_name_dead_status():
    doc = (SCRIPTS.parents[2] / "docs" / "telemetry.md").read_text(encoding="utf-8")
    assert "`DEAD` when superlite marks a fleet worker dead" in doc
    row = next(l for l in doc.splitlines() if l.startswith("| `agent_stop` |"))
    assert "`fleet_io.py`" in row and "`fleet.py`" in row


# --- telemetry_docs_933 ---------------------------------------------------------------------------------------------
# docs/telemetry.md matches telemetry.KINDS and COMMON; hooks.md and tools.md carry their lines (#933).

DOC = (ROOT / "docs" / "telemetry.md").read_text(encoding="utf-8")


def _rows():
    rows = {}
    for line in DOC.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("|") and len(cells) >= 2 and re.fullmatch(r"`[a-z_]+`", cells[0]):
            rows[cells[0].strip("`")] = re.findall(r"`([a-z_]+)`", cells[1])
    return rows


def test_docs_table_matches_kinds():
    rows = _rows()
    assert set(rows) == set(telemetry.KINDS)
    for kind, fields in telemetry.KINDS.items():
        assert tuple(rows[kind]) == fields, kind
    common = "Common fields, in order: " + ", ".join(f"`{f}`" for f in telemetry.COMMON)
    assert common in DOC


def test_docs_name_off_switches_and_rotation():
    for word in ("SUPERLITE_TELEMETRY=0", "telemetry-off", "events.jsonl", "20 MB", "events.jsonl.5",
                 "review_kind", "writer_role", "backfill", "4096"):
        assert word in DOC, word


def test_hooks_md_lists_session_end():
    assert "- `session-end`" in (ROOT / "docs" / "hooks.md").read_text(encoding="utf-8")


def test_tools_md_has_telemetry_row():
    assert "| `telemetry` |" in (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")


# --- telemetry_events -----------------------------------------------------------------------------------------------
# The Python telemetry writer (#933): line shape, cut, rotation, fail-open, off switches, deferred run end.

SCRIPTS_EVENTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"


@pytest.fixture
def _clean_env_events(monkeypatch, tmp_path):
    for var in ("SUPERLITE_TELEMETRY", "CLAUDE_CODE_SESSION_ID", "SUPERLITE_SESSION_ID", "SUPERLITE_STATE_DIR",
                "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_WORKER", "CLAUDE_CONFIG_DIR", "SUPERLITE_HARNESS"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".git").mkdir()


@pytest.mark.usefixtures("_clean_env_events")
def test_kind_tests_line_shape(tmp_path):
    assert telemetry.emit("tests", mode="fast", passed=3, failed=0, skipped=1, seconds=2.5, task="T2") is True
    (line,) = telemetry.read_events()
    assert telemetry.validate(line) == []
    assert list(line) == list(telemetry.COMMON) + list(telemetry.KINDS["tests"])
    assert re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$", line["t"])
    assert line["v"] == 1 and line["kind"] == "tests" and line["harness"] == "claude-code"
    assert line["repo_root"] == str(tmp_path.resolve()) or line["repo_root"] == str(tmp_path)
    assert (line["mode"], line["passed"], line["seconds"], line["task"]) == ("fast", 3, 2.5, "T2")
    assert line["session"] is None and line["run"] is None and line["worker"] is None


@pytest.mark.usefixtures("_clean_env_events")
def test_repo_root_logical_path_matches_bash_writer(tmp_path, monkeypatch):
    real = tmp_path / "real"
    (real / "sub").mkdir(parents=True)
    (real / ".git").mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    logical = str(link / "sub")
    assert telemetry.emit("gate", cwd=logical, hook="h", decision="block", rule="r", tool="Bash", target="t")
    monkeypatch.chdir(real / "sub")
    monkeypatch.setenv("PWD", logical)
    assert telemetry.emit("gate", hook="h", decision="block", rule="r", tool="Bash", target="t")
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    env["SL_TEL_CWD"] = logical
    hooks_lib = Path(__file__).resolve().parents[2] / "hooks" / "telemetry.sh"
    r = subprocess.run([shutil.which("bash"), "-c", f". '{hooks_lib}'; sl_tel_gate h block r Bash t"],
                       capture_output=True, text=True, env=env)
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    lines = telemetry.read_events()
    assert len(lines) == 3
    assert {x["repo_root"] for x in lines} == {str(link)}


@pytest.mark.usefixtures("_clean_env_events")
def test_kind_gate_cut_to_4096():
    assert telemetry.emit("gate", hook="h", decision="block", rule="r", tool="Bash", target="x" * 10000)
    assert telemetry.emit("gate", hook="h", decision="block", rule="r" * 9000, tool="Bash", target="y" * 200)
    raw = (home() / "events.jsonl").read_bytes().splitlines()
    assert len(raw) == 2
    for r in raw:
        assert len(r) + 1 <= 4096 and r.endswith(b"}")
        assert telemetry.validate(json.loads(r)) == []
    assert len(json.loads(raw[0])["target"]) == 200


@pytest.mark.usefixtures("_clean_env_events")
def test_unknown_kind_and_extra_keys():
    assert telemetry.emit("nope", x=1) is False
    assert not (home() / "events.jsonl").exists()
    assert telemetry.emit("tests", mode="fast", passed=1, failed=0, skipped=0, seconds=1, task="T1", stray="no")
    (line,) = telemetry.read_events()
    assert "stray" not in line


@pytest.mark.usefixtures("_clean_env_events")
def test_validate_missing_field():
    telemetry.emit("tests", mode="fast", passed=1, failed=0, skipped=0, seconds=1, task="T1")
    (line,) = telemetry.read_events()
    del line["task"]
    assert telemetry.validate(line) == ["tests: missing task"]


@pytest.mark.usefixtures("_clean_env_events")
def test_dispatch_writer_role_from_env(monkeypatch):
    monkeypatch.setenv("SUPERLITE_FLEET_ROLE", "lead")
    assert telemetry.emit("dispatch", task="T1", role="implementer")
    (line,) = telemetry.read_events()
    assert line["role"] == "implementer" and line["writer_role"] == "lead"
    assert list(line)[-1] == "writer_role" and telemetry.validate(line) == []


@pytest.mark.usefixtures("_clean_env_events")
def test_rotation_keeps_five(monkeypatch):
    monkeypatch.setattr(telemetry, "MAX_BYTES", 100)
    for _ in range(8):
        assert telemetry.emit("tests", mode="fast", passed=1, failed=0, skipped=0, seconds=1, task="T1")
    names = sorted(p.name for p in home().glob("events.jsonl*"))
    assert names == ["events.jsonl", "events.jsonl.1", "events.jsonl.2", "events.jsonl.3", "events.jsonl.4",
                     "events.jsonl.5"]


@pytest.mark.usefixtures("_clean_env_events")
@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs POSIX permissions and a non-root user")
def test_read_only_home_fails_open(capfd):
    home().mkdir(parents=True)
    home().chmod(0o500)
    try:
        assert telemetry.emit("tests", mode="fast", passed=1, failed=0, skipped=0, seconds=1, task="T1") is False
    finally:
        home().chmod(0o700)
    assert capfd.readouterr().err == ""


@pytest.mark.usefixtures("_clean_env_events")
def test_off_switches(monkeypatch):
    assert telemetry.events_path() == home() / "events.jsonl"
    monkeypatch.setenv("SUPERLITE_TELEMETRY", "0")
    assert telemetry.events_path() is None
    assert telemetry.emit("tests", mode="fast", passed=1, failed=0, skipped=0, seconds=1, task="T1") is False
    monkeypatch.delenv("SUPERLITE_TELEMETRY")
    home().mkdir(parents=True, exist_ok=True)
    (home() / "telemetry-off").write_text("")
    assert telemetry.events_path() is None
    (home() / "telemetry-off").unlink()
    monkeypatch.delenv("SUPERLITE_HOME")
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "x")
    assert telemetry.events_path() is None


@pytest.mark.usefixtures("_clean_env_events")
def test_run_id_from_stable_json(tmp_path, monkeypatch):
    sd = tmp_path / "p" / ".superlite"
    sd.mkdir(parents=True)
    (sd / "stable.json").write_text(json.dumps({"run_id": "20261116T130500Z-a1b2c3"}))
    assert telemetry.run_id(sd) == "20261116T130500Z-a1b2c3"
    assert telemetry.run_id(None) is None
    assert telemetry.run_id(tmp_path / "missing") is None
    telemetry.emit("tests", sd=sd, mode="fast", passed=1, failed=0, skipped=0, seconds=1, task="T1")
    assert telemetry.read_events()[0]["run"] == "20261116T130500Z-a1b2c3"
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(sd))
    telemetry.emit("tests", mode="fast", passed=1, failed=0, skipped=0, seconds=1, task="T1")
    assert telemetry.read_events()[1]["run"] == "20261116T130500Z-a1b2c3"


@pytest.mark.usefixtures("_clean_env_events")
def test_new_run_id():
    rid = telemetry.new_run_id(datetime(2026, 11, 16, 13, 5, 0, tzinfo=timezone.utc))
    assert re.fullmatch(r"20261116T130500Z-[0-9a-f]{6}", rid)


@pytest.mark.usefixtures("_clean_env_events")
def test_session_mode_reads_file(monkeypatch):
    d = home() / "telemetry" / "sessions"
    d.mkdir(parents=True)
    (d / "s1.mode").write_text("feature\n")
    assert telemetry.session_mode("s1") == "feature"
    assert telemetry.session_mode("s2") is None
    assert telemetry.session_mode(None) is None
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s1")
    assert telemetry.session_mode() == "feature"


@pytest.mark.usefixtures("_clean_env_events")
def test_session_mode_rejects_bad_id():
    (home() / "telemetry").mkdir(parents=True)
    (home() / "telemetry" / "x.mode").write_text("regular")
    assert telemetry.session_mode("../x") is None
    assert telemetry.session_mode("a/b") is None
    assert telemetry.session_mode("") is None


@pytest.mark.usefixtures("_clean_env_events")
def test_session_from_env_and_param(monkeypatch):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "fallback")
    telemetry.emit("tests", mode="fast", passed=1, failed=0, skipped=0, seconds=1, task="T1")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "primary")
    telemetry.emit("tests", mode="fast", passed=1, failed=0, skipped=0, seconds=1, task="T1")
    telemetry.emit("tests", session="given", mode="fast", passed=1, failed=0, skipped=0, seconds=1, task="T1")
    assert [e["session"] for e in telemetry.read_events()] == ["fallback", "primary", "given"]


@pytest.mark.usefixtures("_clean_env_events")
def test_read_events_skips_bad_lines():
    assert telemetry.read_events() == []
    telemetry.emit("tests", mode="fast", passed=1, failed=0, skipped=0, seconds=1, task="T1")
    with open(home() / "events.jsonl", "a") as f:
        f.write("not json\n[1]\n")
    assert len(telemetry.read_events()) == 1


@pytest.mark.usefixtures("_clean_env_events")
def test_count_reads_current_and_first_rotation():
    for i in range(3):
        telemetry.emit("tests", mode="fast", passed=i, failed=0, skipped=0, seconds=1, task="T1")
    telemetry.emit("tests", mode="full", passed=1, failed=0, skipped=0, seconds=1, task="T1")
    p = home() / "events.jsonl"
    p.rename(home() / "events.jsonl.1")
    telemetry.emit("tests", mode="fast", passed=9, failed=0, skipped=0, seconds=1, task="T1")
    assert telemetry.count("tests", None) == 5
    assert telemetry.count("tests", None, mode="fast") == 4
    assert telemetry.count("tests", "other") == 0
    assert telemetry.count("gate", None) == 0


@pytest.mark.usefixtures("_clean_env_events")
def test_batch_key_uses_main_repository_name(tmp_path):
    main = tmp_path / "superlite"
    (main / ".git" / "worktrees" / "b233").mkdir(parents=True)
    wt = main / ".claude" / "worktrees" / "b233"
    wt.mkdir(parents=True)
    (wt / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / 'b233'}\n")
    assert telemetry.batch_key(wt, "B233") == "superlite-B233"


def _run_ends():
    return [e for e in telemetry.read_events() if e["kind"] == "run_end"]


FIELDS = {"wall_s": 10, "cost_usd": 1.5, "tasks": 3}


@pytest.mark.usefixtures("_clean_env_events")
def test_kind_run_end_deferred_either_order():
    assert telemetry.defer_run_end("k1", dict(FIELDS, outcome="done"))
    assert _run_ends() == []
    assert telemetry.finish_deferred("k1", "shipped") is True
    (line,) = _run_ends()
    assert telemetry.validate(line) == []
    assert line["outcome"] == "shipped" and line["wall_s"] == 10 and line["tasks"] == 3
    assert telemetry.finish_deferred("k1", "shipped") is not None  # a second finish never writes a line
    assert len(_run_ends()) == 1

    assert telemetry.finish_deferred("k2", "parked", "why") is True
    assert _run_ends()[1:] == []
    assert telemetry.defer_run_end("k2", dict(FIELDS)) is True
    ends = _run_ends()
    assert len(ends) == 2 and ends[1]["outcome"] == "parked" and ends[1]["reason"] == "why"
    assert telemetry.validate(ends[1]) == []


@pytest.mark.usefixtures("_clean_env_events")
def test_deferred_unsafe_key_is_refused():
    assert telemetry.defer_run_end("../x", dict(FIELDS)) is False
    assert telemetry.finish_deferred("a/b", "done") is False


@pytest.mark.usefixtures("_clean_env_events")
def test_cli_export_bad_date_exits_2():
    r = subprocess.run([sys.executable, str(ENTRY), "telemetry", "export", "--since", "nope"],
                       capture_output=True, text=True, env=dict(os.environ))
    assert r.returncode == 2


@pytest.mark.usefixtures("_clean_env_events")
def test_cli_agent_stop_fails_open_silently(tmp_path):
    r = subprocess.run([sys.executable, str(ENTRY), "telemetry", "agent-stop", "--transcript",
                        str(tmp_path / "none.jsonl"), "--agent-type", "superlite:implementer"],
                       capture_output=True, text=True, env=dict(os.environ))
    assert r.returncode == 0 and r.stderr == ""


@pytest.mark.usefixtures("_clean_env_events")
def test_session_and_key_ids_reject_trailing_newline():
    (home() / "telemetry" / "sessions").mkdir(parents=True)
    (home() / "telemetry" / "sessions" / "s1\n.mode").write_text("feature")
    assert telemetry.session_mode("s1\n") is None
    assert telemetry.defer_run_end("k\n", dict(FIELDS)) is False
    assert telemetry.finish_deferred("k\n", "done") is False


@pytest.mark.usefixtures("_clean_env_events")
def test_read_events_validate_annotations():
    assert telemetry.read_events.__annotations__["return"] in (list[dict], "list[dict]", "list[dict[str, Any]]")
    assert telemetry.validate.__annotations__["return"] in (list[str], "list[str]")


# --- telemetry_fleet_933 --------------------------------------------------------------------------------------------

def iso(sec): return datetime.fromtimestamp(sec, timezone.utc).isoformat()


def usage_transcript(path, sent_s):
    def asst(i, text, ts, tools=0):
        blocks = [{"type": "text", "text": text}] + [{"type": "tool_use", "id": f"t{i}{k}", "name": "Bash", "input": {}} for k in range(tools)]
        return {"type": "assistant", "timestamp": iso(ts), "message": {"id": f"m{i}", "model": "claude-sonnet-5-5", "content": blocks,
                "usage": {"input_tokens": 100, "output_tokens": 20, "cache_read_input_tokens": 50, "cache_creation_input_tokens": 10}}}
    recs = [{"type": "user", "timestamp": iso(sent_s - 500), "message": {"content": "task"}},
            asst(0, "old turn before the send", sent_s - 400),
            {"type": "user", "timestamp": iso(sent_s + 0.005), "message": {"content": "task"}},
            asst(1, "Status: DONE", sent_s + 5, tools=2)]
    path.write_text("".join(json.dumps(r) + "\n" for r in recs))


def finish(world, tmp_path, text, label="T3", wid="W1"):
    sent = world.clock.t[0]
    tr = tmp_path / "w.jsonl"; usage_transcript(tr, sent / 1000)
    (world.sd / "metrics.jsonl").write_text(json.dumps({"ev": "stop", "t": sent + 10, "agent_id": wid, "type": "x", "transcript": str(tr), "last": text}) + "\n")
    world.fh.states = [{"sl-proj-w1": "done"}]
    return sent


def test_kind_fleet_on_off(tmp_path, capsys):
    plan = tmp_path / "docs" / "p.md"
    assert fleet.main(["on", "--accounts", "a1,a2", "--plan", str(plan)]) == 0
    assert fleet.main(["off", "--plan", str(plan)]) == 0
    ev = lines("fleet")
    assert [e["on"] for e in ev] == [True, False]
    assert ev[0]["accounts"] == ["a1", "a2"] and ev[1]["accounts"] == ["a1", "a2"]
    assert all(telemetry.validate(e) == [] for e in ev)


def test_kind_dispatch_fleet_send(fleet_io_world, tmp_path):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3", "T4"], "/sl/sl", "/sl")
    ev = lines("dispatch")
    assert [e["task"] for e in ev] == ["T3", "T4"]
    for e in ev:
        assert telemetry.validate(e) == []
        assert (e["role"], e["agent_type"], e["model"], e["tier"], e["account"], e["label"], e["machine"]) == \
            ("implementer", "superlite:implementer", "sonnet", "sonnet", "claude1", "T3,T4", None)
    b = tmp_path / "b.md"; b.write_text("do it")
    fleet_io.send_brief(fleet_io_world.sd, "W2", b, "brief1")
    last = lines("dispatch")[-1]
    assert last["label"] == "brief1" and last["task"] is None and telemetry.validate(last) == []


def test_kind_agent_stop_fleet_worker(fleet_io_world, tmp_path):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl")
    sent = finish(fleet_io_world, tmp_path, "Status: DONE")
    fleet_io_world.clock.t[0] += 4200
    out = fleet_io.wait(fleet_io_world.sd, ["W1"], 5000)
    assert out[0]["status"] == "DONE"
    (e,) = lines("agent_stop")
    assert telemetry.validate(e) == []
    assert e["status"] == "DONE" and e["task"] == "T3" and e["role"] == "implementer" and e["account"] == "claude1" and e["machine"] is None
    assert e["duration_s"] == round((fleet_io_world.clock.t[0] - sent) / 1000, 1) and e["duration_s"] >= 4.2
    assert e["tokens"] == {"in": 100, "out": 20, "cache_read": 50, "cache_write": 10} and e["tool_calls"] == 2 and e["cost_usd"] > 0
    assert lines("review") == []


def test_kind_review_fleet_final(fleet_io_world, tmp_path):
    d = json.loads((fleet_io_world.sd / "fleet.json").read_text())
    d["workers"]["W1"].update(role="final-reviewer", one_turn=True)
    (fleet_io_world.sd / "fleet.json").write_text(json.dumps(d))
    fleet_io.send_brief(fleet_io_world.sd, "W1", tmp_path / "b.md" if (tmp_path / "b.md").write_text("x") else None, "FR2")
    finish(fleet_io_world, tmp_path, "Verdict: APPROVED")
    (fleet_io_world.sd / "metrics.jsonl").write_text(json.dumps({"ev": "stop", "t": fleet_io_world.clock.t[0] + 10, "agent_id": "W1", "type": "x", "transcript": str(tmp_path / "w.jsonl"), "last": "Verdict: APPROVED"}) + "\n")
    (tmp_path / "w.jsonl").write_text(json.dumps({"type": "user", "message": {"content": "task"}}) + "\n" + json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "Verdict: APPROVED"}]}}) + "\n")
    fleet_io.wait(fleet_io_world.sd, ["W1"], 5000)
    (e,) = lines("review")
    assert telemetry.validate(e) == []
    assert (e["review_kind"], e["verdict"], e["findings"], e["round"]) == ("final", "APPROVED", 0, 2)


def test_fleet_finish_twice_one_line(fleet_io_world, tmp_path):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl")
    finish(fleet_io_world, tmp_path, "Status: DONE")
    w = json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]["W1"]
    fleet_io._finish(fleet_io_world.sd, "W1", w, "Status: DONE", "transcript")
    fleet_io._finish(fleet_io_world.sd, "W1", w, "Status: DONE", "transcript")
    assert len(lines("agent_stop")) == 1


def test_fleet_telemetry_failure_keeps_output(fleet_io_world, capsys, monkeypatch):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl")
    want = capsys.readouterr().out
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W2", ["T4"], "/sl/sl", "/sl")
    base = capsys.readouterr().out
    def boom(*a, **k): raise RuntimeError("x")
    monkeypatch.setattr(telemetry, "emit", boom)
    monkeypatch.setattr(telemetry, "count", boom)
    d = json.loads((fleet_io_world.sd / "fleet.json").read_text())
    d["workers"]["W1"].update(state="ready", task=None); (fleet_io_world.sd / "fleet.json").write_text(json.dumps(d))
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl")
    assert capsys.readouterr().out == want
    assert base == "W2 T4 sent\n"


def test_kind_review_fleet_null_run_no_label_round_none(fleet_io_world, tmp_path):
    assert telemetry.run_id(fleet_io_world.sd) is None
    w = json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]["W1"]
    for n in range(2):
        fleet_io._finish(fleet_io_world.sd, "W1", {**w, "role": "package-reviewer", "sent": 1000 + n, "task": f"brief{n}"}, "Verdict: APPROVED", "transcript")
    ev = lines("review")
    assert len(ev) == 2 and [e["round"] for e in ev] == [None, None]
    assert all(telemetry.validate(e) == [] for e in ev)


# --- telemetry_gates_933 --------------------------------------------------------------------------------------------
# Gate events from the six decision hooks (#933): one `gate` line per decision, the hook's own output unchanged.

HOOKS = ROOT / "hooks"
SID = "s933"


def git(cwd, *a):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd, check=True, capture_output=True, env=env)


@pytest.fixture
def proj_gates(tmp_path):
    p = tmp_path / "proj"
    (p / ".superlite").mkdir(parents=True)
    (p / ".superlite" / "pool.json").write_text("{}")
    return p


def env_for(proj, **extra):
    e = {k: v for k, v in os.environ.items()
         if not k.startswith("SUPERLITE_") or k == "SUPERLITE_HOME"}
    for k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "CLAUDE_CODE_SESSION_ID"):
        e.pop(k, None)
    e.update({"CLAUDE_PROJECT_DIR": str(proj), "SUPERLITE_STATE_DIR": str(proj / ".superlite")})
    e.update(extra)
    return e


def run_hook(name, payload, env):
    return subprocess.run([BASH_AGENTS, *hook_argv(name)], input=json.dumps(payload), capture_output=True, text=True, env=env)


def gate(name, payload, env, rc=None):
    """Run the hook with telemetry on, then off: output must match; returns the gate lines of the first run."""
    before = len(telemetry.read_events())
    on = run_hook(name, payload, env)
    lines = telemetry.read_events()[before:]
    off = run_hook(name, payload, {**env, "SUPERLITE_TELEMETRY": "0"})
    assert (on.returncode, on.stdout, on.stderr) == (off.returncode, off.stdout, off.stderr)
    assert len(telemetry.read_events()) == before + len(lines)  # the off run wrote nothing
    if rc is not None:
        assert on.returncode == rc, on.stderr
    return lines, on


def one(lines, hook):
    assert len(lines) == 1, lines
    line = lines[0]
    assert telemetry.validate(line) == []
    assert line["kind"] == "gate" and line["hook"] == hook and line["session"] == SID
    return line


def test_kind_gate_block_coordinator_edits(proj_gates):
    payload = {"session_id": SID, "tool_name": "Write", "tool_input": {"file_path": str(proj_gates / "app.py"), "content": "x"},
               "cwd": str(proj_gates)}
    lines, _ = gate("block-coordinator-edits", payload, env_for(proj_gates), rc=2)
    line = one(lines, "block-coordinator-edits")
    assert (line["decision"], line["rule"], line["tool"]) == ("block", "code", "Write")
    assert line["target"].endswith("app.py")


def test_kind_gate_block_unsafe_kill(proj_gates):
    payload = {"session_id": SID, "tool_name": "Bash", "tool_input": {"command": "pkill -f node"}, "cwd": str(proj_gates)}
    lines, _ = gate("block-unsafe-kill", payload, env_for(proj_gates), rc=2)
    line = one(lines, "block-unsafe-kill")
    assert (line["decision"], line["rule"], line["tool"], line["target"]) == ("block", "kill-pattern", "Bash", "pkill -f node")


def test_kind_gate_rewrite_test_runs_rewrite(proj_gates):
    payload = {"session_id": SID, "tool_name": "Bash", "tool_input": {"command": "pytest"}, "cwd": str(proj_gates)}
    lines, _ = gate("rewrite-test-runs", payload, env_for(proj_gates), rc=0)
    line = one(lines, "rewrite-test-runs")
    assert (line["decision"], line["rule"], line["tool"]) == ("rewrite", "raw-test-run", "Bash")
    assert line["target"].startswith("pytest -> ") and "run_tests" in line["target"]


def test_kind_gate_rewrite_test_runs_deny(proj_gates):
    payload = {"session_id": SID, "tool_name": "Bash", "tool_input": {"command": "pytest"}, "agent_id": "a1", "cwd": str(proj_gates)}
    lines, _ = gate("rewrite-test-runs", payload, env_for(proj_gates), rc=2)
    line = one(lines, "rewrite-test-runs")
    assert (line["decision"], line["rule"], line["tool"], line["target"]) == ("deny", "subagent-full-suite", "Bash", "pytest")


def test_kind_gate_inline_worktree_guard(tmp_path):
    repo = tmp_path / "repo"
    (repo / ".superlite").mkdir(parents=True)
    (repo / "src").mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / ".superlite" / "inline-flow.json").write_text(json.dumps({"flow": "small", "at": 1, "inplace": None}))
    payload = {"session_id": SID, "tool_name": "Edit", "tool_input": {"file_path": str(repo / "src" / "a.py")}, "cwd": str(repo)}
    env = env_for(repo, SUPERLITE_STATE_DIR=str(repo / ".superlite"))
    lines, _ = gate("inline-worktree-guard", payload, env, rc=2)
    line = one(lines, "inline-worktree-guard")
    assert (line["decision"], line["rule"], line["tool"], line["target"]) == ("block", "inline-main-checkout", "Edit", "src/a.py")


def test_kind_gate_deny_worker_permission(proj_gates):
    payload = {"session_id": SID, "hook_event_name": "PermissionRequest", "tool_name": "Bash", "cwd": str(proj_gates)}
    lines, r = gate("deny-worker-permission", payload, env_for(proj_gates, SUPERLITE_FLEET_WORKER="W1"), rc=0)
    line = one(lines, "deny-worker-permission")
    assert (line["decision"], line["rule"], line["tool"]) == ("deny", "worker-permission", "Bash")


def test_kind_gate_final_review_check(tmp_path):
    repo = tmp_path / "fr"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    (repo / "base.txt").write_text("x\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-m", "c")
    git(repo, "switch", "-c", "feat")
    for i in range(6):
        (repo / f"f{i}.py").write_text("x\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-m", "big")
    payload = {"session_id": SID, "cwd": str(repo)}
    env = env_for(repo, SUPERLITE_STATE_DIR="")
    # the warning is shown once per branch: the off run only compares after the on run, so run on a copy of the marker state
    on = run_hook("final-review-check", payload, env)
    lines = telemetry.read_events()
    line = one(lines, "final-review-check")
    assert on.returncode == 0 and json.loads(on.stdout)["decision"] == "block"
    assert (line["decision"], line["rule"], line["target"]) == ("warn", "final-review-missing", "feat")
    warned = [p for p in repo.rglob("final-review-warned")]
    assert warned
    for p in warned:
        p.unlink()
    off = run_hook("final-review-check", payload, {**env, "SUPERLITE_TELEMETRY": "0"})
    assert (on.returncode, on.stdout, on.stderr) == (off.returncode, off.stdout, off.stderr)
    assert len(telemetry.read_events()) == 1


def test_kind_gate_outputs_unchanged(proj_gates):
    """Every decision case above compares its exit code, stdout and stderr with SUPERLITE_TELEMETRY=0 inside gate()."""
    payload = {"session_id": SID, "tool_name": "Bash", "tool_input": {"command": "pkill -f node"}, "cwd": str(proj_gates)}
    lines, on = gate("block-unsafe-kill", payload, env_for(proj_gates), rc=2)
    assert lines and "kills processes by name" in on.stderr
    # an unwritable home changes nothing either
    bad = env_for(proj_gates, SUPERLITE_HOME=str(proj_gates / ".superlite" / "pool.json" / "nope"))
    r = run_hook("block-unsafe-kill", payload, bad)
    assert (r.returncode, r.stdout, r.stderr) == (on.returncode, on.stdout, on.stderr)


def test_kind_gate_allow_writes_nothing(proj_gates):
    before = len(telemetry.read_events())
    docs = {"session_id": SID, "tool_name": "Write", "tool_input": {"file_path": str(proj_gates / "docs" / "plans" / "p.md"), "content": "x"},
            "cwd": str(proj_gates)}
    assert run_hook("block-coordinator-edits", docs, env_for(proj_gates)).returncode == 0
    ls = {"session_id": SID, "tool_name": "Bash", "tool_input": {"command": "ls"}, "cwd": str(proj_gates)}
    assert run_hook("block-unsafe-kill", ls, env_for(proj_gates)).returncode == 0
    r = run_hook("rewrite-test-runs", ls, env_for(proj_gates))
    assert (r.returncode, r.stdout) == (0, "")
    assert run_hook("deny-worker-permission", {"session_id": SID}, env_for(proj_gates)).returncode == 0
    assert len(telemetry.read_events()) == before


# --- telemetry_session_933 ------------------------------------------------------------------------------------------
# Session, invoke and mode events from session-start, session-end and mark-inline-flow (#933).

SID_SESSION = "sess-1"


def run_session(hook, payload, tmp_path, **env):
    e = {k: v for k, v in os.environ.items()
         if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "SUPERLITE_TELEMETRY", "CLAUDE_ENV_FILE",
                      "CLAUDE_CODE_SESSION_ID", "SUPERLITE_SESSION_ID", "SUPERLITE_FLEET_WORKER")}
    e.update({"CLAUDE_PROJECT_DIR": str(tmp_path), "CLAUDE_PLUGIN_ROOT": str(ROOT), **env})
    return subprocess.run([BASH, *hook_argv(hook)], input=json.dumps(payload), capture_output=True, text=True,
                          cwd=tmp_path, env=e)


def sfile(ext) -> Path:
    return home() / "telemetry" / "sessions" / f"{SID_SESSION}.{ext}"


def lines_session(kind):
    out = [e for e in telemetry.read_events() if e["kind"] == kind]
    for e in out:
        assert telemetry.validate(e) == []
    return out


def start(tmp_path, source, **env):
    return run_session("session-start", {"session_id": SID_SESSION, "source": source, "cwd": str(tmp_path)}, tmp_path, **env)


def prompt(tmp_path, text, **extra):
    return run_session("mark-inline-flow", {"session_id": SID_SESSION, "hook_event_name": "UserPromptSubmit", "prompt": text,
                                    "cwd": str(tmp_path), **extra}, tmp_path)


def skill(tmp_path, name, **extra):
    return run_session("mark-inline-flow", {"session_id": SID_SESSION, "hook_event_name": "PreToolUse", "tool_name": "Skill",
                                    "tool_input": {"skill": name}, "cwd": str(tmp_path), **extra}, tmp_path)


def test_kind_session_start_startup(tmp_path):
    r = start(tmp_path, "startup")
    assert r.returncode == 0
    (line,) = lines_session("session_start")
    assert line["source"] == "startup" and line["duration_s"] is None and line["session"] == SID_SESSION
    first = sfile("start").read_text().strip()
    assert first.isdigit()
    sfile("start").write_text("1000\n")
    start(tmp_path, "compact")
    assert sfile("start").read_text().strip() == "1000"
    assert [e["source"] for e in lines_session("session_start")] == ["startup", "compact"]


def test_kind_session_end_duration(tmp_path):
    sfile("start").parent.mkdir(parents=True)
    sfile("start").write_text(f"{int(time.time()) - 120}\n")
    sfile("mode").write_text("feature\n")
    r = run_session("session-end", {"session_id": SID_SESSION, "reason": "other", "cwd": str(tmp_path)}, tmp_path)
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    (line,) = lines_session("session_end")
    assert line["reason"] == "other" and 119 <= line["duration_s"] <= 125
    assert not sfile("start").exists() and not sfile("mode").exists()
    run_session("session-end", {"session_id": SID_SESSION, "reason": "clear", "cwd": str(tmp_path)}, tmp_path)
    assert lines_session("session_end")[-1]["duration_s"] is None


def test_kind_invoke_skill(tmp_path):
    r = skill(tmp_path, "superlite:brainstorming", agent_id="a1")
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    (line,) = lines_session("invoke")
    assert (line["name"], line["via"]) == ("superlite:brainstorming", "skill")


def test_kind_invoke_command(tmp_path):
    prompt(tmp_path, "/superlite:feature add x secretword")
    (line,) = lines_session("invoke")
    assert (line["name"], line["via"]) == ("superlite:feature", "command")
    assert "secretword" not in (home() / "events.jsonl").read_text()


def test_kind_mode_from_command(tmp_path):
    prompt(tmp_path, "/superlite:mvp")
    (line,) = lines_session("mode")
    assert line["mode"] == "mvp"
    assert sfile("mode").read_text().strip() == "mvp"


def test_kind_mode_start_word(tmp_path):
    prompt(tmp_path, "/superlite:start debug fix y")
    (line,) = lines_session("mode")
    assert line["mode"] == "debug"
    assert sfile("mode").read_text().strip() == "debug"


def test_refactor_command_sets_mode(tmp_path):
    prompt(tmp_path, "/superlite:refactor tidy the store secretword")
    (line,) = lines_session("invoke")
    assert (line["name"], line["via"]) == ("superlite:refactor", "command")
    (m,) = lines_session("mode")
    assert m["mode"] == "refactor"
    assert sfile("mode").read_text().strip() == "refactor"


def test_start_refactor_sets_mode(tmp_path):
    prompt(tmp_path, "/superlite:start refactor tidy y")
    (line,) = lines_session("mode")
    assert line["mode"] == "refactor"
    assert sfile("mode").read_text().strip() == "refactor"


def test_kind_mode_regular_once(tmp_path):
    skill(tmp_path, "superlite:brainstorming")
    assert [e["mode"] for e in lines_session("mode")] == ["regular"]
    sfile("mode").unlink()
    prompt(tmp_path, "/superlite:feature add x")
    assert [e["mode"] for e in lines_session("mode")] == ["regular", "feature"]
    skill(tmp_path, "superlite:brainstorming")
    assert [e["mode"] for e in lines_session("mode")] == ["regular", "feature"]


def test_non_superlite_skill_ignored(tmp_path):
    r = skill(tmp_path, "other:brainstorming")
    assert r.returncode == 0
    assert not (home() / "events.jsonl").exists()


def test_session_hooks_output_unchanged(tmp_path):
    on = start(tmp_path, "startup")
    off = start(tmp_path, "startup", SUPERLITE_TELEMETRY="0")
    assert on.returncode == 0 and on.stdout == off.stdout and on.stdout.startswith("{")
    assert on.stderr == off.stderr == ""


def test_hooks_json_session_end_entry():
    data = legacy_hooks()["hooks"]
    (entry,) = data["SessionEnd"]
    assert "matcher" not in entry
    (h,) = entry["hooks"]
    assert h["command"] == 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/session-end"'


# --- telemetry_set_eu_1036 ------------------------------------------------------------------------------------------
# hooks/telemetry.sh under a `set -euo pipefail` caller (#1036): session-start stays fail-open.

SID_SET_EU = "sess-1036"
DROP = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "SUPERLITE_TELEMETRY", "CLAUDE_ENV_FILE", "CLAUDE_PID",
        "CLAUDE_CODE_SESSION_ID", "SUPERLITE_SESSION_ID", "SUPERLITE_STATE_DIR", "SL_SD", "SL_TEL_SESSION",
        "SL_TEL_CWD", "SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_AGENT",
        "SUPERLITE_FLEET_PARENT_DIR", "PYTEST_CURRENT_TEST")
# Every public call at the top level of a strict shell: bash 3.2 applies errexit inside a sourced file even where
# the caller's `{ ...; } || true` suppresses it in bash 5, so a top-level `set -e` is the portable stand-in.
CALLS = (r'SL_TEL_SESSION=s1; _sl_tel_on; sl_tel_session_file s1 start; sl_tel_json v ""; '
         r'sl_tel_emit mode "\"mode\":\"regular\""; sl_tel_gate h allow r Bash ls; echo ok')


def env(tmp_path, home=None, **extra):
    e = {k: v for k, v in os.environ.items() if k not in DROP}
    e.update(SUPERLITE_HOME=str(home or tmp_path / "home"), CLAUDECODE="1", **extra)
    return e


def events_set_eu(tmp_path):
    f = tmp_path / "home" / "events.jsonl"
    return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []


def plugin_copy(tmp_path) -> Path:
    """hooks/ and the using-superlite skill, without package.json beside them."""
    plugin = tmp_path / "plugin"
    shutil.copytree(HOOKS, plugin / "hooks")
    skill = plugin / "skills" / "using-superlite"
    skill.mkdir(parents=True)
    shutil.copy(ROOT / "skills" / "using-superlite" / "SKILL.md", skill / "SKILL.md")
    assert not (plugin / "package.json").exists()
    return plugin


def start_set_eu(tmp_path, plugin, **extra):
    proj = tmp_path / "proj"
    proj.mkdir(exist_ok=True)
    payload = {"session_id": SID_SET_EU, "source": "startup", "cwd": str(proj)}
    return subprocess.run([BASH, str(plugin / "hooks" / "session-start")], input=json.dumps(payload),
                          capture_output=True, text=True, cwd=proj,
                          env=env(tmp_path, CLAUDE_PLUGIN_ROOT=str(plugin), CLAUDE_PROJECT_DIR=str(proj), **extra))


def session_line(tmp_path, r):
    assert r.returncode == 0, r.stderr
    ctx = json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
    assert "superlite:using-superlite" in ctx
    (line,) = [e for e in events_set_eu(tmp_path) if e["kind"] == "session_start"]
    assert line["session"] == SID_SET_EU and line["source"] == "startup"
    return line


def test_session_start_without_package_json(tmp_path):
    line = session_line(tmp_path, start_set_eu(tmp_path, plugin_copy(tmp_path)))
    assert line["version"] is None


def test_session_start_state_dir_without_stable_json(tmp_path):
    sd = tmp_path / "sd"
    sd.mkdir()
    line = session_line(tmp_path, start_set_eu(tmp_path, ROOT, SUPERLITE_STATE_DIR=str(sd)))
    assert line["run"] is None


@pytest.mark.parametrize("case", ["pkg", "no-pkg", "sd-no-stable", "sd-stable", "home-not-dir"])
def test_library_under_set_euo_pipefail(tmp_path, case):
    lib = (plugin_copy(tmp_path) if case == "no-pkg" else ROOT) / "hooks" / "telemetry.sh"
    extra, home = {}, None
    if case.startswith("sd-"):
        sd = tmp_path / "sd"
        sd.mkdir()
        if case == "sd-stable":
            (sd / "stable.json").write_text('{"run_id": "r-1"}\n')
        extra["SUPERLITE_STATE_DIR"] = str(sd)
    if case == "home-not-dir":
        (tmp_path / "file").write_text("")
        home = tmp_path / "file" / "home"
    r = subprocess.run([BASH, "-c", f"set -euo pipefail; . '{lib}'; {CALLS}"], capture_output=True, text=True,
                       cwd=tmp_path, env=env(tmp_path, home=home, **extra))
    assert (r.returncode, r.stdout, r.stderr) == (0, "ok\n", "")
    got = events_set_eu(tmp_path)
    if case == "home-not-dir":
        assert got == []
        return
    assert [e["kind"] for e in got] == ["mode", "gate"]
    version = json.loads((ROOT / "package.json").read_text())["version"]
    assert got[0]["version"] == (None if case == "no-pkg" else version)
    assert got[0]["run"] == ("r-1" if case == "sd-stable" else None)


# --- telemetry_stopped_939 ------------------------------------------------------------------------------------------

SID_STOPPED = "0b8c1d2e-3f40-4a5b-9c6d-7e8f90a1b2c3"


def seed(w, **workers):
    d = fleet.fs.default(); d.update(on=True, workspace_id="w6", root_pane="w6:p1", accounts=["claude1"], next=len(workers) + 1)
    d["workers"] = {wid: {"name": f"sl-proj-{wid.lower()}", "pane_id": f"w6:p{i + 1}", "account": "claude1", "agent": "superlite:implementer",
                          "tier": "sonnet", "state": "ready", "task": None, "started": 1000, **kw} for i, (wid, kw) in enumerate(workers.items())}
    fleet.fs.save(w.sd, d)


def test_kind_agent_stop_stopped_once(world):
    seed(world, W1={"session": SID_STOPPED}, W2={})
    assert fleet.stop(world.sd, ["W1"]) == ["W1"]
    assert fleet.stop(world.sd, ["W1"]) == []
    assert fleet.stop(world.sd, all_=True) == ["W2"]
    a, b = lines("agent_stop")
    assert telemetry.validate(a) == [] and telemetry.validate(b) == []
    assert (a["status"], a["task"], a["role"], a["model"], a["account"], a["machine"], a["effort"], a["duration_s"]) == \
        ("STOPPED", None, "implementer", "sonnet", "claude1", None, None, None)
    assert (a["tokens"], a["cost_usd"], a["tool_calls"], a["agent_session"]) == (None, None, None, SID_STOPPED)
    assert b["status"] == "STOPPED" and "agent_session" not in b
    assert list(a)[-1] == "agent_session"


def test_kind_agent_stop_stopped_busy_worker(world, monkeypatch):
    monkeypatch.setattr(fleet_wire, "now_ms", lambda: 2_005_000)
    seed(world, W1={"state": "busy", "task": "T3,T4", "sent": 2_000_000, "role": "package-reviewer", "model": "opus", "session": SID_STOPPED})
    fleet.stop(world.sd, ["W1"])
    (e,) = lines("agent_stop")
    assert telemetry.validate(e) == []
    assert (e["status"], e["task"], e["role"], e["model"], e["duration_s"], e["agent_session"]) == ("STOPPED", "T3", "package-reviewer", "opus", 5.0, SID_STOPPED)
    assert lines("review") == []


def test_kind_agent_stop_stopped_fleet_off(world):
    seed(world, W1={"session": SID_STOPPED}, W2={"state": "stopped", "dead": True, "session": "other"})
    assert fleet.main(["off"]) == 0
    (e,) = lines("agent_stop")
    assert telemetry.validate(e) == [] and (e["status"], e["agent_session"]) == ("STOPPED", SID_STOPPED)


def test_kind_agent_stop_dead_carries_agent_session(world):
    seed(world, W1={"session": SID_STOPPED})
    fleet.mark_dead(world.sd, "W1")
    fleet.stop(world.sd, all_=True)
    (e,) = lines("agent_stop")
    assert telemetry.validate(e) == [] and (e["status"], e["agent_session"]) == ("DEAD", SID_STOPPED)


def test_kind_agent_stop_report_carries_agent_session(world):
    seed(world, W1={"state": "busy", "task": "T3", "sent": 1, "session": SID_STOPPED})
    stale = {k: v for k, v in fleet.fs.load(world.sd)["workers"]["W1"].items() if k != "session"}
    fleet_io._tel_finish(world.sd, "W1", stale, {"status": "DONE", "findings": []}, "T3")
    (e,) = lines("agent_stop")
    assert telemetry.validate(e) == [] and (e["status"], e["task"], e["agent_session"]) == ("DONE", "T3", SID_STOPPED)


def test_kind_agent_stop_no_session_key_left_out(world):
    seed(world, W1={"session": ""})
    fleet.stop(world.sd, ["W1"])
    (e,) = lines("agent_stop")
    assert telemetry.validate(e) == [] and "agent_session" not in e


def test_validate_rejects_other_unknown_keys():
    line = telemetry._build("agent_stop", None, None, None, {"status": "STOPPED", "agent_session": SID_STOPPED})
    assert telemetry.validate(line) == []
    assert telemetry.validate({**line, "worker_session": SID_STOPPED}) == ["agent_stop: unexpected worker_session"]
    run = telemetry._build("tests", None, None, None, {"mode": "fast", "agent_session": SID_STOPPED})
    assert "agent_session" not in run


def test_stop_fails_open(world, monkeypatch):
    def boom(*a, **k): raise SystemExit(3)
    monkeypatch.setattr(telemetry, "emit", boom)
    seed(world, W1={"session": SID_STOPPED})
    assert fleet.stop(world.sd, ["W1"]) == ["W1"]
    assert fleet.fs.load(world.sd)["workers"]["W1"]["state"] == "stopped"


def test_kind_agent_stop_stopped_off_switch(world, monkeypatch):
    monkeypatch.setenv("SUPERLITE_TELEMETRY", "0")
    seed(world, W1={"session": SID_STOPPED})
    fleet.stop(world.sd, ["W1"])
    assert lines("agent_stop") == []


def test_docs_name_stopped_and_agent_session():
    doc = (SCRIPTS.parents[2] / "docs" / "telemetry.md").read_text(encoding="utf-8")
    assert "`STOPPED` when superlite stops a fleet worker on purpose" in doc
    assert "`agent_session` (kind `agent_stop`" in doc
    row = next(l for l in doc.splitlines() if l.startswith("| `agent_stop` |"))
    assert "`fleet_remote_worker.py`" in row


# --- telemetry_stopped_remote_939 -----------------------------------------------------------------------------------

SID_STOPPED_REMOTE = "5d6e7f80-9a1b-4c2d-8e3f-405162738495"


def with_session(w, wid="W1"):
    with fleet_state.locked(w.sd):
        d = fleet_state.load(w.sd); d["workers"][wid]["session"] = SID_STOPPED_REMOTE; fleet_state.save(w.sd, d)


def test_kind_agent_stop_stopped_remote_once(fleet_remote_worker_world):
    started(fleet_remote_worker_world); with_session(fleet_remote_worker_world)
    fleet_remote_worker.stop(fleet_remote_worker_world.sd, "W1")
    with contextlib.suppress(Exception):
        fleet_remote_worker.stop(fleet_remote_worker_world.sd, "W1")
    fleet.stop(fleet_remote_worker_world.sd, ["W1"])
    (e,) = lines("agent_stop")
    assert telemetry.validate(e) == []
    assert (e["status"], e["role"], e["machine"], e["agent_session"]) == ("STOPPED", "research", "box", SID_STOPPED_REMOTE)


def test_kind_agent_stop_stopped_remote_via_fleet_stop(fleet_remote_worker_world):
    started(fleet_remote_worker_world); with_session(fleet_remote_worker_world)
    assert fleet.stop(fleet_remote_worker_world.sd, ["W1"]) == ["W1"]
    (e,) = lines("agent_stop")
    assert telemetry.validate(e) == [] and (e["status"], e["machine"], e["agent_session"]) == ("STOPPED", "box", SID_STOPPED_REMOTE)
