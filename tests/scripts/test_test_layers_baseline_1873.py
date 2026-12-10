"""#1873: SessionStart records a content baseline; the Stop gate compares with it instead of reading file times."""
import importlib.util
import json
import os
import sys
import time

import pytest

from test_test_layers import SCRIPT, cli, git, repo, session_log, stamp_all, store_file  # noqa: F401

SETTINGS = SCRIPT.parents[1] / ".claude" / "settings.json"
STOP_COMMAND = 'python3 "$CLAUDE_PROJECT_DIR/scripts/test_layers.py" check --hook'


@pytest.fixture(autouse=True)
def no_fleet(monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)


def start(repo, sid, source="startup", env=None):
    payload = {"hook_event_name": "SessionStart", "source": source, "cwd": str(repo)}
    if sid is not None:
        payload["session_id"] = sid
    return cli(repo, "check", "--hook", stdin=json.dumps(payload), env=env)


def stop(repo, sid, transcript):
    return cli(repo, "check", "--hook", stdin=json.dumps({"hook_event_name": "Stop", "stop_hook_active": False,
                                                          "session_id": sid, "cwd": str(repo),
                                                          "transcript_path": str(transcript)}))


def sessions(repo):
    return store_file(repo).parent / "sessions"


def silent(r):
    assert (r.returncode, r.stdout) == (0, "")


def blocked(r):
    assert r.returncode == 0
    assert json.loads(r.stdout)["decision"] == "block"


def edit(repo, text="changed\n"):
    (repo / "agents" / "a.md").write_text(text)


def set_mtime(repo, when):
    os.utime(repo / "agents" / "a.md", (when, when))


def test_session_start_prints_nothing(repo):
    stamp_all(repo)
    silent(start(repo, "s1"))
    data = json.loads((sessions(repo) / "s1.json").read_text())
    assert data["root"] == str(repo.resolve())
    assert "agents/a.md" in data["files"]
    assert len(data["files"]["agents/a.md"]) == 16


def test_stop_with_baseline_gates_on_content_not_clock(repo, tmp_path):
    stamp_all(repo)
    start(repo, "s1")
    edit(repo)
    started = time.time() + 60  # every file time, ctime included, lies before the session start: a backward clock step
    set_mtime(repo, started - 3600)
    blocked(stop(repo, "s1", session_log(tmp_path, started)))


def test_stop_with_baseline_silent_after_forward_clock(repo, tmp_path):
    stamp_all(repo)
    edit(repo)
    start(repo, "s1")
    set_mtime(repo, time.time() + 3600)
    silent(stop(repo, "s1", session_log(tmp_path, time.time())))


def test_edit_undone_in_session_is_silent(repo, tmp_path):
    stamp_all(repo)
    edit(repo)
    start(repo, "s1")
    transcript = session_log(tmp_path, time.time() - 60)
    edit(repo, "again\n")
    edit(repo)
    silent(stop(repo, "s1", transcript))


def test_keyword_dropped_before_session_is_silent(repo, tmp_path):
    note = repo / "docs" / "n.md"  # in a layer only through its keyword line
    note.parent.mkdir()
    note.write_text("agent_summary\n")
    stamp_all(repo)
    note.write_text("gone\n")
    start(repo, "s1")
    transcript = session_log(tmp_path, time.time() - 60)  # before the keyword edit: the file times alone would block
    silent(stop(repo, "s1", transcript))
    blocked(stop(repo, "s9", transcript))  # the same transcript without a baseline blocks


def test_file_replaced_by_folder_blocks(repo, tmp_path):
    stamp_all(repo)
    start(repo, "s1")
    (repo / "hooks" / "x").unlink()
    (repo / "hooks" / "x").mkdir()
    blocked(stop(repo, "s1", session_log(tmp_path, time.time() + 60)))  # a start after every file time: only the baseline can see it


def test_record_baseline_survives_prune_race_and_read_error(repo, tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("test_layers_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(SCRIPT.parent))
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.path.remove(str(SCRIPT.parent))
    state = store_file(repo)
    sessions(repo).mkdir(parents=True)
    for i in range(25):  # a listed file unlinked before its stat, as a concurrent prune leaves it
        (sessions(repo) / f"d{i:02}.json").symlink_to(tmp_path / "gone")
    mod.record_baseline(repo, state, "s1")
    assert (sessions(repo) / "s1.json").exists()
    monkeypatch.setattr(mod, "raw_digest", lambda root, path: (_ for _ in ()).throw(PermissionError(path)))
    mod.record_baseline(repo, state, "s2")  # a read error leaves no baseline, no crash
    assert not (sessions(repo) / "s2.json").exists()


def test_removed_file_in_session_blocks(repo, tmp_path):
    stamp_all(repo)
    start(repo, "s1")
    (repo / "hooks" / "x").unlink()
    blocked(stop(repo, "s1", session_log(tmp_path, time.time() + 60)))


def test_no_baseline_keeps_mtime_rule(repo, tmp_path):
    stamp_all(repo)
    edit(repo)
    silent(stop(repo, "s9", session_log(tmp_path, time.time() + 60)))
    blocked(stop(repo, "s9", session_log(tmp_path, time.time() - 60)))


@pytest.mark.parametrize("source", ["resume", "compact"])
def test_resume_and_compact_write_no_baseline(repo, source):
    stamp_all(repo)
    silent(start(repo, "s2", source=source))
    assert not (sessions(repo) / "s2.json").exists()


def test_session_start_keeps_first_baseline(repo, tmp_path):
    stamp_all(repo)
    start(repo, "s1")
    first = (sessions(repo) / "s1.json").read_bytes()
    edit(repo)
    silent(start(repo, "s1", source="clear"))
    assert (sessions(repo) / "s1.json").read_bytes() == first
    blocked(stop(repo, "s1", session_log(tmp_path, time.time() + 60)))


def test_unsafe_or_missing_session_id_writes_nothing(repo, tmp_path):
    before = sorted(p for p in tmp_path.rglob("*") if ".git" not in p.parts)
    store_before = sorted(store_file(repo).parent.rglob("*"))
    for sid in ("../x", "", None, "a" * 129):
        silent(start(repo, sid))
    assert sorted(p for p in tmp_path.rglob("*") if ".git" not in p.parts) == before
    assert not list(sessions(repo).glob("*.json")) if sessions(repo).exists() else True
    assert sorted(store_file(repo).parent.rglob("*")) == store_before


def test_other_root_baseline_falls_back(repo, tmp_path):
    stamp_all(repo)
    edit(repo)
    sessions(repo).mkdir(parents=True)
    (sessions(repo) / "s1.json").write_text(json.dumps({"root": str(tmp_path / "other"), "files": {}}))
    silent(stop(repo, "s1", session_log(tmp_path, time.time() + 60)))


@pytest.mark.parametrize("content", ["{not json", "[]", '{"root": null}'])
def test_broken_baseline_falls_back(repo, tmp_path, content):
    stamp_all(repo)
    edit(repo)
    sessions(repo).mkdir(parents=True)
    (sessions(repo) / "s1.json").write_text(content)
    blocked(stop(repo, "s1", session_log(tmp_path, time.time() - 60)))


def test_keeps_newest_20_baselines(repo):
    ids = [f"s{i:02}" for i in range(25)]
    for i, sid in enumerate(ids):
        start(repo, sid)
        os.utime(sessions(repo) / f"{sid}.json", (1000 + i, 1000 + i))  # distinct, ordered mtimes
    assert sorted(p.name for p in sessions(repo).iterdir()) == [f"{sid}.json" for sid in ids[-20:]]


@pytest.mark.parametrize("env", [{"SUPERLITE_FLEET_WORKER": "W1"}, {"SUPERLITE_TEST_LAYERS": "off"}])
def test_session_start_silent_for_worker_and_off(repo, env):
    silent(start(repo, "s1", env=env))
    assert not (sessions(repo) / "s1.json").exists()


def test_settings_registers_session_start():
    hooks = json.loads(SETTINGS.read_text(encoding="utf-8"))["hooks"]
    entry = [{"hooks": [{"type": "command", "command": STOP_COMMAND, "timeout": 20}]}]
    assert hooks["Stop"] == entry
    assert hooks["SessionStart"] == entry


def test_testing_md_names_the_baseline():
    text = (SCRIPT.parents[1] / "docs" / "testing.md").read_text(encoding="utf-8")
    para = text.split("\n## Stop hook\n", 1)[1].split("\n## ", 1)[0]
    for phrase in ("`SessionStart`", "sessions/<session_id>.json", "compares the contents"):
        assert phrase in para, phrase
