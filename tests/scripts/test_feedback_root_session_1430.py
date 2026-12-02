"""A lead's worker carries main's session: worker_env passes it, the entry stores it as root_session, list --session matches it (#1430)."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"
SCRIPT = SCRIPTS / "feedback.py"
sys.path.insert(0, str(SCRIPTS))
import feedback  # noqa: E402
import fleet  # noqa: E402
import fleet_lead  # noqa: E402

AGENT = "superlite:implementer"
VAR = "SUPERLITE_FLEET_ROOT_SESSION"


def run_dir(tmp_path, name, owner=None, raw=None):
    """A run folder whose fleet.json names `owner` as owner_session (`raw` text wins)."""
    d = tmp_path / name / ".superlite"
    d.mkdir(parents=True)
    data = {"on": True, "workers": {}}
    if owner is not None:
        data["owner_session"] = owner
    (d / "fleet.json").write_text(raw if raw is not None else json.dumps(data), encoding="utf-8")
    return d


def lead_worker_env(tmp_path, main_owner="main-1", raw=None):
    """The env `fleet spawn` gives a worker inside a batch lead: base = HOME plus fleet_lead.lead_env(main, lead)."""
    main = run_dir(tmp_path, "main", owner=main_owner, raw=raw)
    lead = run_dir(tmp_path, "lead", owner="lead-1")
    base = {"HOME": "/u", **fleet_lead.lead_env(main, lead, "W3", "/u/.claude", {"HOME": "/u"}, [])}
    return lead, fleet.worker_env(lead, "W1", AGENT, "/u/.claude", base)


def run(tmp_path, *args, env=None):
    e = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_FLEET_")}
    e["SUPERLITE_HOME"] = str(tmp_path / "home")
    e.update({k: str(v) for k, v in (env or {}).items()})
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                          cwd=tmp_path, env=e, encoding="utf-8")


def add(tmp_path, text, env):
    r = run(tmp_path, "add", text, "--kind", "bug", env=env)
    assert r.returncode == 0, r.stderr
    rows = [json.loads(x) for x in (tmp_path / "home" / "feedback.jsonl").read_text(encoding="utf-8").splitlines()]
    return [e for e in rows if e["text"] == text][-1]


def worker_add(tmp_path, text):
    """An entry `sl feedback add` writes from a lead's worker (session wk-2)."""
    _, wenv = lead_worker_env(tmp_path)
    env = {**{k: v for k, v in wenv.items() if k.startswith("SUPERLITE_")}, "SUPERLITE_SESSION_ID": "wk-2"}
    return add(tmp_path, text, env)


def ids_listed(out):
    return [ln.split()[0] for ln in out.splitlines()[1:] if ln.strip()]


def test_worker_env_in_a_lead_carries_mains_session(tmp_path):
    lead, env = lead_worker_env(tmp_path)
    assert env[VAR] == "main-1"
    assert env["SUPERLITE_STATE_DIR"] == str(lead.resolve())
    assert "SUPERLITE_FLEET_PARENT_DIR" not in env


def test_main_worker_env_has_no_root_session(tmp_path):
    main = run_dir(tmp_path, "main", owner="main-1")
    env = fleet.worker_env(main, "W1", AGENT, "/u/.claude", {"HOME": "/u", "SUPERLITE_STATE_DIR": str(main)})
    assert VAR not in env


@pytest.mark.parametrize("raw", [None, "{not json", '{"on": true, "owner_session": 7}',
                                 '{"on": true, "owner_session": ""}', '{"on": true, "owner_session": "  "}', "[1, 2]"])
def test_unknown_main_owner_sets_no_root_session(tmp_path, raw):
    _, env = lead_worker_env(tmp_path, main_owner=None, raw=raw)
    assert VAR not in env


def test_missing_parent_run_sets_no_root_session(tmp_path):
    lead = run_dir(tmp_path, "lead", owner="lead-1")
    base = {"HOME": "/u", "SUPERLITE_STATE_DIR": str(lead), "SUPERLITE_FLEET_PARENT_DIR": str(tmp_path / "gone" / ".superlite")}
    assert fleet.root_session(base) == ""
    assert VAR not in fleet.worker_env(lead, "W1", AGENT, "/u/.claude", base)


def test_fleet_root_session_helper(tmp_path):
    main = run_dir(tmp_path, "main", owner="main-1")
    assert fleet.root_session({"SUPERLITE_FLEET_PARENT_DIR": str(main)}) == "main-1"
    assert fleet.root_session({"SUPERLITE_STATE_DIR": str(main)}) == ""
    assert fleet.root_session({}) == ""


def test_lead_worker_entry_stores_root_session(tmp_path):
    e = worker_add(tmp_path, "lead worker found a bug")
    assert (e["session"], e["owner_session"], e["root_session"]) == ("wk-2", "lead-1", "main-1")
    assert list(e).index("root_session") == list(e).index("owner_session") + 1


@pytest.mark.parametrize("sid", ["main-1", "lead-1", "wk-2"])
def test_list_session_finds_the_lead_workers_entry(tmp_path, sid):
    e = worker_add(tmp_path, "entry for every session up the chain")
    r = run(tmp_path, "list", "--session", sid)
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[0] == "feedback list: 1 entries"
    assert ids_listed(r.stdout) == [e["id"]]


def test_list_session_skips_other_sessions(tmp_path):
    worker_add(tmp_path, "entry nobody else owns")
    r = run(tmp_path, "list", "--session", "other-1")
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[0] == "feedback list: 0 entries"


@pytest.mark.parametrize("case", ["not a worker", "unset", "blank", "own session", "owner session"])
def test_no_root_session_key(tmp_path, case):
    lead = run_dir(tmp_path, "lead", owner="lead-1")
    root = {"blank": "  ", "own session": "wk-2", "owner session": "lead-1"}.get(case, "main-1")
    env = {"SUPERLITE_FLEET_WORKER": "W1", "SUPERLITE_STATE_DIR": lead, "SUPERLITE_SESSION_ID": "wk-2", VAR: root}
    if case == "not a worker":
        del env["SUPERLITE_FLEET_WORKER"]
    if case == "unset":
        del env[VAR]
    e = add(tmp_path, f"case {case}", env)
    assert "root_session" not in e
    assert e["session"] == "wk-2"


def test_feedback_root_session_helper(monkeypatch):
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W1")
    monkeypatch.setenv(VAR, " main-1 ")
    assert feedback.root_session("wk-1", "lead-1") == "main-1"
    assert feedback.root_session("main-1", "") == ""
    assert feedback.root_session("wk-1", "main-1") == ""
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER")
    assert feedback.root_session("wk-1", "lead-1") == ""


def test_auto_entry_stores_root_session(tmp_path, monkeypatch):
    lead = run_dir(tmp_path, "lead", owner="lead-1")
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR", raising=False)
    for k, v in {"SUPERLITE_HOME": str(tmp_path / "home"), "SUPERLITE_FLEET_WORKER": "W1", "SUPERLITE_STATE_DIR": str(lead),
                 "SUPERLITE_SESSION_ID": "wk-2", VAR: "main-1"}.items():
        monkeypatch.setenv(k, v)
    assert feedback.add_auto("guard", "blocked", "x/y", "1.7.40") is True
    [e] = [json.loads(x) for x in (tmp_path / "home" / "feedback.jsonl").read_text(encoding="utf-8").splitlines()]
    assert (e["kind"], e["owner_session"], e["root_session"]) == ("auto", "lead-1", "main-1")


def test_docs_name_the_root_session(tmp_path):
    line = next(ln for ln in (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines() if "#1430" in ln)
    assert "root_session" in line and VAR in line and "#1424" in line
    assert "root_session" in (feedback.__doc__ or "")
    assert "#1430" in run(tmp_path, "list", "--help").stdout
