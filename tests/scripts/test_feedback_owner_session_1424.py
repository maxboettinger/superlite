"""A fleet worker's feedback entry carries its fleet owner's session; list --session matches either (#1424)."""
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


def run_dir(tmp_path, name, owner=None, raw=None):
    """A run folder whose fleet.json names `owner` as owner_session (`raw` text wins)."""
    d = tmp_path / name / ".superlite"
    d.mkdir(parents=True)
    data = {"on": True, "workers": {}}
    if owner is not None:
        data["owner_session"] = owner
    (d / "fleet.json").write_text(raw if raw is not None else json.dumps(data), encoding="utf-8")
    return d


def run(tmp_path, *args, **env):
    e = dict(os.environ, SUPERLITE_HOME=str(tmp_path / "home"))
    e.update({k: str(v) for k, v in env.items()})
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                          cwd=tmp_path, env=e, encoding="utf-8")


def entries(tmp_path):
    f = tmp_path / "home" / "feedback.jsonl"
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]


def add(tmp_path, text, **env):
    r = run(tmp_path, "add", text, "--kind", "bug", **env)
    assert r.returncode == 0, r.stderr
    return [e for e in entries(tmp_path) if e["text"] == text][-1]


def ids_listed(out):
    return [ln.split()[0] for ln in out.splitlines()[1:] if ln.strip()]


def test_worker_entry_carries_owner_session(tmp_path):
    main = run_dir(tmp_path, "main", owner="main-1")
    e = add(tmp_path, "worker found a bug", SUPERLITE_FLEET_WORKER="W1", SUPERLITE_STATE_DIR=main,
            SUPERLITE_SESSION_ID="wk-1")
    assert e["session"] == "wk-1"
    assert e["owner_session"] == "main-1"
    assert list(e).index("owner_session") == list(e).index("session") + 1


def test_lead_entry_names_the_parent_runs_owner(tmp_path):
    main = run_dir(tmp_path, "main", owner="main-1")
    lead = run_dir(tmp_path, "lead", owner="lead-1")
    e = add(tmp_path, "lead found a bug", SUPERLITE_FLEET_WORKER="W3", SUPERLITE_STATE_DIR=lead,
            SUPERLITE_FLEET_PARENT_DIR=main, SUPERLITE_SESSION_ID="lead-1")
    assert e["owner_session"] == "main-1"


def test_lead_worker_names_the_lead(tmp_path):
    lead = run_dir(tmp_path, "lead", owner="lead-1")
    e = add(tmp_path, "lead worker found a bug", SUPERLITE_FLEET_WORKER="W1", SUPERLITE_STATE_DIR=lead,
            SUPERLITE_SESSION_ID="wk-2")
    assert e["owner_session"] == "lead-1"


@pytest.mark.skipif(os.name == "nt", reason="symlink")
def test_owner_read_through_a_linked_fleet_file(tmp_path):
    target = tmp_path / "fleets" / "s" / "fleet.json"
    target.parent.mkdir(parents=True)
    target.write_text(json.dumps({"on": True, "owner_session": "main-2"}), encoding="utf-8")
    sd = tmp_path / "linked" / ".superlite"
    sd.mkdir(parents=True)
    (sd / "fleet.json").symlink_to(target)
    e = add(tmp_path, "linked fleet", SUPERLITE_FLEET_WORKER="W2", SUPERLITE_STATE_DIR=sd,
            SUPERLITE_SESSION_ID="wk-3")
    assert e["owner_session"] == "main-2"


@pytest.mark.parametrize("case", ["not a worker", "no state dir", "no fleet file", "no owner",
                                  "broken fleet file", "own session"])
def test_no_owner_session_key(tmp_path, case):
    env = {"SUPERLITE_FLEET_WORKER": "W1", "SUPERLITE_SESSION_ID": "wk-1"}
    if case == "not a worker":
        del env["SUPERLITE_FLEET_WORKER"]
        env["SUPERLITE_STATE_DIR"] = run_dir(tmp_path, "main", owner="main-1")
    elif case == "no fleet file":
        sd = tmp_path / "empty" / ".superlite"
        sd.mkdir(parents=True)
        env["SUPERLITE_STATE_DIR"] = sd
    elif case == "no owner":
        env["SUPERLITE_STATE_DIR"] = run_dir(tmp_path, "main")
    elif case == "broken fleet file":
        env["SUPERLITE_STATE_DIR"] = run_dir(tmp_path, "main", raw="{not json")
    elif case == "own session":
        env["SUPERLITE_STATE_DIR"] = run_dir(tmp_path, "main", owner="wk-1")
    e = add(tmp_path, f"case {case}", **env)
    assert "owner_session" not in e
    assert e["session"] == "wk-1"


def test_owner_session_helper(tmp_path, monkeypatch):
    main = run_dir(tmp_path, "main", owner="main-1")
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W1")
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(main))
    assert feedback.owner_session("wk-1") == "main-1"
    assert feedback.owner_session("main-1") == ""
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER")
    assert feedback.owner_session("wk-1") == ""


def test_auto_entry_carries_owner_session(tmp_path, monkeypatch):
    main = run_dir(tmp_path, "main", owner="main-1")
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W1")
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(main))
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "wk-1")
    assert feedback.add_auto("guard", "blocked", "x/y", "1.7.40") is True
    [e] = entries(tmp_path)
    assert e["kind"] == "auto" and e["session"] == "wk-1" and e["owner_session"] == "main-1"


def entry(eid, session, owner=None):
    e = {"v": 1, "id": eid, "date": f"2026-12-02T10:00:0{eid[-1]}Z", "host": "near-box", "kind": "bug",
         "text": f"text {eid}", "version": "1.7.40", "harness": "claude-code", "project": "p", "session": session,
         "plan": ""}
    if owner is not None:
        e["owner_session"] = owner
    return e


LISTED = [entry("e1", "main-1"), entry("e2", "wk-1", "main-1"), entry("e3", "wk-2", "other-1"),
          entry("e4", "lead-1", "main-1")]


@pytest.mark.parametrize("sid, want", [("main-1", ["e1", "e2", "e4"]), ("wk-1", ["e2"]), ("other-1", ["e3"]),
                                       ("lead-1", ["e4"]), ("nobody", [])])
def test_list_session_matches_session_or_owner(tmp_path, sid, want):
    home = tmp_path / "home"
    home.mkdir()
    (home / "feedback.jsonl").write_text("".join(json.dumps(e) + "\n" for e in LISTED), encoding="utf-8")
    r = run(tmp_path, "list", "--session", sid)
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[0] == f"feedback list: {len(want)} entries"
    assert ids_listed(r.stdout) == want


def test_owner_lists_what_its_worker_logged(tmp_path):
    main = run_dir(tmp_path, "main", owner="main-1")
    e = add(tmp_path, "worker entry for main", SUPERLITE_FLEET_WORKER="W1", SUPERLITE_STATE_DIR=main,
            SUPERLITE_SESSION_ID="wk-1")
    r = run(tmp_path, "list", "--session", "main-1")
    assert r.returncode == 0, r.stderr
    assert ids_listed(r.stdout) == [e["id"]]


def test_docs_name_the_owner_match(tmp_path):
    line = next(ln for ln in (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines() if "#1424" in ln)
    assert "owner_session" in line and "--session" in line
    assert "owner_session" in feedback.__doc__
    assert "fleet" in run(tmp_path, "list", "--help").stdout
