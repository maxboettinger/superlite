import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = (Path(__file__).resolve().parents[2] / "skills"
          / "subagent-driven-development" / "scripts" / "feedback.py")


def load():
    sys.path.insert(0, str(SCRIPT.parent))
    spec = importlib.util.spec_from_file_location("feedback_t2_1601", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def entry(eid, session, **extra):
    return {"v": 1, "id": eid, "date": "2026-12-01T10:00:00Z", "host": "near-box", "kind": "bug", "text": "t " + eid,
            "version": "1.6.0", "harness": "claude-code", "project": "p", "session": session, "plan": "", **extra}


def home_of(tmp_path):
    home = tmp_path / "home"
    (home / "sessions").mkdir(parents=True, exist_ok=True)
    return home


def fsid(tmp_path, monkeypatch, sid):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    home_of(tmp_path)
    return load().session_ids(sid)


def bind(home, a, b, make=True):
    if make:
        (home / "sessions" / f"{b}.d" / ".superlite").mkdir(parents=True, exist_ok=True)
    (home / "sessions" / a).write_text(f"{home / 'sessions' / (b + '.d') / '.superlite'}\n123\n/x\n", encoding="utf-8")


def owner_file(home, b, a):
    d = home / "sessions" / f"{b}.d" / ".superlite"
    d.mkdir(parents=True, exist_ok=True)
    (d / "session").write_text(a + "\n", encoding="utf-8")


def run(tmp_path, *args):
    env = dict(os.environ, SUPERLITE_HOME=str(tmp_path / "home"))
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                          cwd=tmp_path, env=env, encoding="utf-8")


def test_session_ids_forward_binding(tmp_path, monkeypatch):
    home = home_of(tmp_path)
    bind(home, "A", "B")
    assert fsid(tmp_path, monkeypatch, "A") == {"A", "B"}


def test_session_ids_backward_owner_file(tmp_path, monkeypatch):
    owner_file(home_of(tmp_path), "B", "A")
    assert fsid(tmp_path, monkeypatch, "B") == {"B", "A"}


def test_session_ids_plain(tmp_path, monkeypatch):
    assert fsid(tmp_path, monkeypatch, "A") == {"A"}


def test_session_ids_binding_to_project_folder(tmp_path, monkeypatch):
    home = home_of(tmp_path)
    (home / "sessions" / "A").write_text("/repo/.superlite\n123\n/x\n", encoding="utf-8")
    assert fsid(tmp_path, monkeypatch, "A") == {"A"}


def test_session_ids_bad_ids_read_nothing(tmp_path, monkeypatch):
    home = home_of(tmp_path)
    (home / "sessions" / "A").write_text(f"{home / 'sessions' / '..' / 'evil.d' / '.superlite'}\n", encoding="utf-8")
    assert fsid(tmp_path, monkeypatch, "A") == {"A"}
    for bad in ("../etc", "", "a/b", "x" * 129):
        assert fsid(tmp_path, monkeypatch, bad) == {bad}


def fixture(tmp_path):
    home = home_of(tmp_path)
    bind(home, "A", "B")
    owner_file(home, "B", "A")
    return home


def test_list_session_finds_alias_entries(tmp_path):
    home = fixture(tmp_path)
    es = [entry("b1", "B"), entry("b2", "B"), entry("b3", "B"), entry("z1", "Z")]
    (home / "feedback.jsonl").write_text("".join(json.dumps(e) + "\n" for e in es), encoding="utf-8")
    for s in ("A", "B"):
        r = run(tmp_path, "list", "--session", s)
        assert r.returncode == 0, r.stderr
        assert r.stdout.splitlines()[0] == "feedback list: 3 entries"
        assert {ln.split()[0] for ln in r.stdout.splitlines()[1:] if ln.strip()} == {"b1", "b2", "b3"}


def test_list_session_alias_matches_owner_and_root(tmp_path):
    home = fixture(tmp_path)
    es = [entry("o1", "W", owner_session="B"), entry("r1", "W", root_session="B"), entry("z1", "Z")]
    (home / "feedback.jsonl").write_text("".join(json.dumps(e) + "\n" for e in es), encoding="utf-8")
    r = run(tmp_path, "list", "--session", "A")
    assert r.stdout.splitlines()[0] == "feedback list: 2 entries"


def test_session_ids_forward_needs_live_folder(tmp_path, monkeypatch):
    home = home_of(tmp_path)
    bind(home, "A", "B", make=False)
    assert fsid(tmp_path, monkeypatch, "A") == {"A"}
    (home / "sessions" / "B.d" / ".superlite").mkdir(parents=True)
    assert fsid(tmp_path, monkeypatch, "A") == {"A", "B"}
    owner_file(home, "B", "A")
    assert fsid(tmp_path, monkeypatch, "A") == {"A", "B"}
    owner_file(home, "B", "C")
    assert fsid(tmp_path, monkeypatch, "A") == {"A"}


def test_session_ids_directions_independent(tmp_path, monkeypatch):
    home = home_of(tmp_path)
    (home / "sessions" / "A").write_bytes(b"\xff\xfe")
    owner_file(home, "A", "C")
    assert fsid(tmp_path, monkeypatch, "A") == {"A", "C"}


def test_list_session_skips_non_string_fields(tmp_path):
    home = fixture(tmp_path)
    es = [entry("n1", ["A"], owner_session={"x": 1}), entry("v1", "A")]
    (home / "feedback.jsonl").write_text("".join(json.dumps(e) + "\n" for e in es), encoding="utf-8")
    r = run(tmp_path, "list", "--session", "A")
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[0] == "feedback list: 1 entries"
    assert "v1" in r.stdout


def test_session_ids_forward_rejects_unreadable_owner_file(tmp_path, monkeypatch):
    home = home_of(tmp_path)
    bind(home, "A", "B")
    (home / "sessions" / "B.d" / ".superlite" / "session").mkdir()  # exists, but read_text raises an OSError
    owner_file(home, "A", "C")  # a valid backward alias still works
    assert fsid(tmp_path, monkeypatch, "A") == {"A", "C"}


def test_session_ids_forward_with_relative_home(tmp_path, monkeypatch):
    home = home_of(tmp_path)
    bind(home, "A", "B")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SUPERLITE_HOME", "home")
    assert load().session_ids("A") == {"A", "B"}
