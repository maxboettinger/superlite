"""#1812: after `hooks/superlite-state.sh` rejects an inherited SUPERLITE_STATE_DIR or a session binding, it picks the
folder `state.resolve()` picks: the cwd's `.superlite`, not the launch folder's, and a probe folder outside git with its
own `.superlite` is rejected as state.foreign_project rejects it."""
import json
import os
import subprocess

from test_state_hook_order import BASH, HOOK, SID, fp, hooked, state

RC_SNIPPET = r'''input="$1"; . "$2"; superlite_state; printf '%s|%s' "$?" "$SL_SD"'''


def bind(home, sd, sid=SID):
    (home / "sessions").mkdir(parents=True, exist_ok=True)
    (home / "sessions" / sid).write_text(f"{sd}\n", encoding="utf-8")


def _foreign(tmp_path):
    run = fp.checkout(tmp_path / "run")
    return fp.checkout(tmp_path / "other"), fp.run_of(run), run


def test_foreign_env_launch_in_run(tmp_path, monkeypatch):
    cwd, sd, run = _foreign(tmp_path)
    sh, env, _, py = hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch=run)
    assert env == ""
    assert sh == str(cwd / ".superlite") == str(py)


def test_foreign_binding_launch_in_run(tmp_path, monkeypatch):
    cwd, sd, run = _foreign(tmp_path)
    home = tmp_path / "home"
    bind(home, sd)
    sh, env, _, py = hooked(monkeypatch, cwd, home, sid=SID, launch=run)
    assert env == ""
    assert sh == str(cwd / ".superlite") == str(py)


def test_probe_env_ignored(tmp_path, monkeypatch):
    cwd, sd, run = fp._probe(tmp_path)
    sh, env, _, py = hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch=run)
    assert env == ""
    assert sh == str(cwd / ".superlite") == str(py)


def test_probe_binding_skipped(tmp_path, monkeypatch):
    cwd, sd, run = fp._probe(tmp_path)
    home = tmp_path / "home"
    bind(home, sd)
    sh, env, _, py = hooked(monkeypatch, cwd, home, sid=SID, launch=run)
    assert (sh, env) == (str(cwd / ".superlite"), "")
    assert py == cwd / ".superlite"


def test_probe_launch_from_superlite_project_dir(tmp_path, monkeypatch):
    cwd, sd, run = fp._probe(tmp_path)
    sh, env, _, py = hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch=run,
                            launch_var="SUPERLITE_PROJECT_DIR")
    assert env == ""
    assert sh == str(cwd / ".superlite") == str(py)


def test_probe_is_the_launch_folder_keeps_env(tmp_path, monkeypatch):
    cwd, sd, _ = fp._probe(tmp_path)
    sh, env, _, py = hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch=cwd)
    assert sh == env == str(sd)
    assert py == sd


def test_probe_without_launch_keeps_env(tmp_path, monkeypatch):
    cwd, sd, _ = fp._probe(tmp_path)
    sh, env, _, py = hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch_var=None)
    assert sh == env == str(sd)
    assert py == sd


def test_nothing_rejected_keeps_launch(tmp_path, monkeypatch):
    launch = fp.checkout(tmp_path / "launch")
    (launch / "src").mkdir()
    sh, env, _, _ = hooked(monkeypatch, launch / "src", tmp_path / "home", launch=launch)
    assert (sh, env) == (str(launch / ".superlite"), "")


def test_rejected_cwd_in_plugin_skills_keeps_launch(tmp_path, monkeypatch):
    cwd = HOOK.parents[1] / "skills" / "subagent-driven-development"
    launch = fp.checkout(tmp_path / "launch")
    sd = fp.run_of(launch)
    sh, env, _, py = hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch=launch)
    assert env == ""
    assert sh == str(py)
    if state.worktree_run() is None:  # a plugin checkout that is a linked worktree with its own run resolves to that run
        assert sh == str(launch / ".superlite")


def test_rejected_cwd_owned_by_live_session_returns_1(tmp_path, monkeypatch):
    cwd, sd, run = _foreign(tmp_path)
    (cwd / ".superlite").mkdir()
    (cwd / ".superlite" / "session").write_text("owner-2\n", encoding="utf-8")
    home = tmp_path / "home"
    bind(home, cwd / ".superlite", sid="owner-2")
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PROJECT_DIR", "SUPERLITE_PROJECT_DIR")}
    env.update(PATH="", SUPERLITE_HOME=str(home), SUPERLITE_STATE_DIR=str(sd), CLAUDE_PROJECT_DIR=str(run),
               PWD=str(cwd))
    r = subprocess.run([BASH, "-c", RC_SNIPPET, "_", json.dumps({"session_id": SID, "cwd": str(cwd)}), str(HOOK)],
                       capture_output=True, text=True, env=env, cwd=cwd, timeout=60)
    assert r.stdout == "1|", r.stderr


def test_no_spawn_on_fast_path(tmp_path, monkeypatch):
    cwd, sd, run = fp._probe(tmp_path)
    sh, env, err, _ = hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch=run)
    assert err == ""
    assert "cd -P" not in err
    assert sh == str(cwd / ".superlite")


def test_probe_launch_in_plugin_skills_is_no_launch_folder(tmp_path, monkeypatch):
    """state.session_project skips a launch folder whose `.superlite` lies in the plugin: no launch folder, so the probe keeps env."""
    cwd, sd, _ = fp._probe(tmp_path)
    launch = HOOK.parents[1] / "skills" / "subagent-driven-development"
    sh, env, _, py = hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch=launch)
    assert sh == env == str(sd)
    assert py == sd


def test_rejected_cwd_in_a_copied_plugin_skills_keeps_launch(tmp_path):
    """A plugin copy outside any linked worktree: the hook (no state.py here) keeps the launch folder for a cwd in its skills."""
    plugin = tmp_path / "plugin"
    (plugin / "hooks").mkdir(parents=True)
    hook = plugin / "hooks" / "superlite-state.sh"
    hook.write_bytes(HOOK.read_bytes())
    cwd = plugin / "skills" / "x"
    cwd.mkdir(parents=True)
    _, sd, run = _foreign(tmp_path)
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PROJECT_DIR", "SUPERLITE_PROJECT_DIR")}
    env.update(PATH="", SUPERLITE_HOME=str(tmp_path / "home"), SUPERLITE_STATE_DIR=str(sd),
               CLAUDE_PROJECT_DIR=str(run), PWD=str(cwd))
    r = subprocess.run([BASH, "-c", RC_SNIPPET, "_", json.dumps({"session_id": SID, "cwd": str(cwd)}), str(hook)],
                       capture_output=True, text=True, env=env, cwd=cwd, timeout=60)
    assert r.stdout == f"0|{run / '.superlite'}", r.stderr
