"""#178 (T6 concern): `hooks/superlite-state.sh` resolves the run folder in the same order as `state.resolve()`: the cwd's
linked worktree run (a run marker in its .superlite) before the session's binding, so hooks and `sl` write to one run.
#1229: the hooks also ignore SUPERLITE_STATE_DIR and a binding that lead into another project than the cwd's."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from hook_cmd import hook_argv

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
from test_run_scripts import SCRIPTS  # noqa: E402

sys.path.insert(0, str(SCRIPTS))
import state  # noqa: E402
import test_state_foreign_project_1221 as fp  # noqa: E402

HOOK = SCRIPTS.parents[2] / "hooks" / "superlite-state.sh"
GUARD = hook_argv("block-coordinator-edits")
_GIT_BASH = r"C:\Program Files\Git\bin\bash.exe"
BASH = _GIT_BASH if os.name == "nt" and os.path.exists(_GIT_BASH) else shutil.which("bash")
SID = "hook-order-1"
SNIPPET = r'''input="$1"; . "$2"; superlite_state; printf '%s' "$SL_SD"'''
# a `cd` call (the resolved-path subshell) leaves a line on stderr, through fd 3: the hook runs it under `2>/dev/null`
ENV_SNIPPET = (r'''exec 3>&2; cd() { echo "cd $*" >&3; builtin cd "$@"; }; input="$1"; . "$2"; superlite_state; '''
               r'''printf '%s|%s' "$SL_SD" "$SL_ENV"''')


def world(tmp_path):
    main = tmp_path / "main"
    (main / ".git").mkdir(parents=True)
    wa = main / ".claude" / "worktrees" / "wa"
    (wa / "src").mkdir(parents=True)
    (wa / ".git").write_text(f"gitdir: {main}/.git/worktrees/wa\n", encoding="utf-8")
    other = tmp_path / "other"
    (other / ".superlite").mkdir(parents=True)
    return main, wa, other


def both(monkeypatch, tmp_path, cwd, bound_to):
    home = tmp_path / "home"
    (home / "sessions").mkdir(parents=True)
    if bound_to is not None:
        (home / "sessions" / SID).write_text(f"{bound_to}\n", encoding="utf-8")
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    monkeypatch.setenv("SUPERLITE_SESSION_ID", SID)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)
    monkeypatch.chdir(cwd)
    py = state._abs(state.resolve(strict=False))
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(cwd))
    r = subprocess.run([BASH, "-c", SNIPPET, "_", json.dumps({"session_id": SID, "cwd": str(cwd)}), str(HOOK)],
                       capture_output=True, text=True, env=env, cwd=cwd)
    return Path(r.stdout) if r.stdout else None, py


@pytest.mark.parametrize("marker", ["stable.json", "prime.md", "pool.json"])
@pytest.mark.parametrize("sub", ["", "src"])
def test_worktree_run_beats_the_binding(tmp_path, monkeypatch, marker, sub):
    main, wa, other = world(tmp_path)
    (wa / ".superlite").mkdir()
    (wa / ".superlite" / marker).write_text("{}", encoding="utf-8")
    sh, py = both(monkeypatch, tmp_path, wa / sub, other / ".superlite")
    assert py == wa / ".superlite"
    assert sh == py


def test_worktree_without_a_marker_keeps_the_binding(tmp_path, monkeypatch):
    main, wa, other = world(tmp_path)
    (wa / ".superlite").mkdir()
    sh, py = both(monkeypatch, tmp_path, wa, other / ".superlite")
    assert py == other / ".superlite"
    assert sh == py
    with pytest.raises(state.Foreign):
        state.resolve()


def test_main_checkout_marker_does_not_beat_the_binding(tmp_path, monkeypatch):
    main, wa, other = world(tmp_path)
    (main / ".superlite").mkdir()
    (main / ".superlite" / "pool.json").write_text("{}", encoding="utf-8")
    sh, py = both(monkeypatch, tmp_path, main, other / ".superlite")
    assert py == other / ".superlite"
    assert sh == py


def test_no_binding_no_marker_uses_the_launch_folder(tmp_path, monkeypatch):
    main, wa, other = world(tmp_path)
    sh, py = both(monkeypatch, tmp_path, wa, None)
    assert py == wa / ".superlite"
    assert sh == py


def hooked(monkeypatch, cwd, home, env_sd=None, sid=None, launch=None, launch_var="CLAUDE_PROJECT_DIR"):
    """(SL_SD, SL_ENV, the hook's stderr, state.resolve()) for one cwd and environment; the hook runs without a PATH.
    `launch` is the session's launch folder, the cwd when None, set in `launch_var` (CLAUDE_PROJECT_DIR or
    SUPERLITE_PROJECT_DIR); launch_var=None leaves both unset."""
    monkeypatch.setattr(state, "_ENV_SAID", set())
    monkeypatch.chdir(cwd)
    monkeypatch.setenv("PWD", str(cwd))
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    for var in ("SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "SUPERLITE_STATE_DIR", "CLAUDE_PROJECT_DIR",
                "SUPERLITE_PROJECT_DIR"):
        monkeypatch.delenv(var, raising=False)
    if launch_var:
        monkeypatch.setenv(launch_var, str(cwd if launch is None else launch))
    if sid:
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", sid)
    if env_sd is not None:
        monkeypatch.setenv("SUPERLITE_STATE_DIR", str(env_sd))
    py = state._abs(state.resolve(strict=False))
    r = subprocess.run([BASH, "-c", ENV_SNIPPET, "_", json.dumps({"session_id": SID, "cwd": str(cwd)}), str(HOOK)],
                       capture_output=True, text=True, env=dict(os.environ, PATH=""), cwd=cwd, timeout=60)
    assert r.returncode == 0, r.stderr
    sd, env = r.stdout.split("|")
    return sd, env, r.stderr, py


def test_drive_letter_paths_compare_without_case():
    """_sl_same on pure strings: a drive-letter cwd ignores letter case (WindowsPath, as state.py), a POSIX one does not;
    the resolved (/c/...) paths of Git Bash follow SL_CWD; the caller's nocasematch setting stays."""
    script = r'''. "$1"
same() { _sl_same "$@"; printf '%s ' "$?"; shopt -q nocasematch && printf 'leaked '; }
same C:/Run C:/run C:/x/repos '' ''
same /Run /run /x/repos '' ''
same C:/a C:/b C:/x/repos C:/R/.git c:/r/.git
same C:/x/Repos/t C:/other C:/x/repos '' ''
SL_CWD=C:/Run; same /c/Run /c/run /c/x/repos '' ''
SL_CWD=/Run; same /Run /run /x/repos '' ''
shopt -s nocasematch; _sl_same C:/a C:/a '' '' ''; shopt -q nocasematch && printf kept'''
    r = subprocess.run([BASH, "-c", script, "_", str(HOOK)], capture_output=True, text=True, timeout=60)
    assert r.stdout == "0 1 0 0 0 1 kept", r.stderr


def _private(tmp_path):
    home = fp.checkout(tmp_path / "h") / "home"
    sd = home / "sessions" / f"{SID}.d" / ".superlite"
    sd.mkdir(parents=True)
    return fp.checkout(tmp_path / "c"), sd, home


@pytest.mark.parametrize("layout", [fp._same, fp._linked_outside, fp._external_repo_tree, fp._submodule,
                                    fp._remote_tree, fp._symlinked_run, fp._cwd_outside_git, fp._state_outside_git,
                                    fp._cwd_holds_sd, fp._own_symlinks_to_sd, fp._own_is_a_file,
                                    fp._own_is_home, _private])
def test_hook_keeps_the_env(tmp_path, monkeypatch, layout):
    cwd, sd, *home = layout(tmp_path)
    sh, env, err, py = hooked(monkeypatch, cwd, home[0] if home else tmp_path / "home", env_sd=sd)
    assert env == sh == str(sd)
    assert py == sd
    if layout is fp._symlinked_run:  # only paths that differ logically are resolved, in a subshell
        assert "cd -P" in err  # the positive control: the detector sees the spawn
    else:
        assert err == ""


def test_hook_ignores_the_env_for_a_probe_outside_git(tmp_path, monkeypatch):
    """A probe folder outside git with its own `.superlite`, the launch folder another one: state.py and the hook both
    ignore the variable and use the probe's folder (#1221, #1812)."""
    cwd, sd, run = fp._probe(tmp_path)
    sh, env, err, py = hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch=run)
    assert (sh, env, err) == (str(cwd / ".superlite"), "", "")
    assert py == cwd / ".superlite"


def test_hook_ignores_the_binding_for_a_probe_outside_git(tmp_path, monkeypatch):
    cwd, sd, run = fp._probe(tmp_path)
    home = tmp_path / "home"
    (home / "sessions").mkdir(parents=True)
    (home / "sessions" / SID).write_text(f"{sd}\n", encoding="utf-8")
    sh, env, err, py = hooked(monkeypatch, cwd, home, sid=SID, launch=run)
    assert (sh, env, err) == (str(cwd / ".superlite"), "", "")
    assert py == cwd / ".superlite"


def _sibling(tmp_path):
    run = fp.checkout(tmp_path / "run")
    return fp.checkout(tmp_path / "other"), fp.run_of(run), run


@pytest.mark.parametrize("layout", [_sibling, *fp.NESTED])
def test_hook_ignores_a_foreign_env(tmp_path, monkeypatch, layout):
    cwd, sd, _ = layout(tmp_path)
    sh, env, _, py = hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd)
    assert env == ""
    assert sh == str(cwd / ".superlite")
    assert py == cwd / ".superlite"


def test_hook_skips_a_foreign_binding(tmp_path, monkeypatch):
    run = fp.checkout(tmp_path / "run")
    sd = fp.run_of(run)
    n = fp.checkout(run / ".build" / "n")
    (run / "src").mkdir()
    home = tmp_path / "home"
    (home / "sessions").mkdir(parents=True)
    (home / "sessions" / SID).write_text(f"{sd}\n", encoding="utf-8")
    sh, env, _, py = hooked(monkeypatch, n, home, sid=SID)
    assert (sh, env) == (str(n / ".superlite"), "")
    assert py == n / ".superlite"
    sh, env, err, py = hooked(monkeypatch, run / "src", home, sid=SID)
    assert (sh, env, err) == (str(sd), "", "")
    assert py == sd


def test_guard_rule4_reads_the_worktree_fleet_when_the_env_is_ignored(tmp_path):
    y = fp.checkout(tmp_path / "y")
    (y / ".superlite").mkdir()
    w = fp.linked(y / ".claude" / "worktrees" / "w", y / ".git")
    (w / ".superlite").mkdir()
    (w / ".superlite" / "fleet.json").write_text('{"on": true}\n', encoding="utf-8")
    x = fp.run_of(fp.checkout(tmp_path / "x"))
    raw = json.dumps({"tool_name": "Agent", "cwd": str(w),
                      "tool_input": {"subagent_type": "superlite:implementer", "description": "x", "prompt": "x"}})
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("SUPERLITE_FLEET_") and k not in ("SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID")}
    env.update(CLAUDE_PROJECT_DIR=str(y), SUPERLITE_HOME=str(tmp_path / "home"))

    def guard(sd):
        return subprocess.run([BASH, *GUARD], input=raw, capture_output=True, text=True,
                              env=dict(env, SUPERLITE_STATE_DIR=str(sd)), cwd=w, timeout=60)

    r = guard(x)
    assert r.returncode == 2, r.stderr
    assert "fleet is on" in r.stderr and f"{w / '.superlite' / 'fleet.json'}" in r.stderr, r.stderr
    r = guard(y / ".superlite")
    assert r.returncode == 0, r.stderr
