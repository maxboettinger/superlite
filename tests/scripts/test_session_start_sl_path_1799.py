# tests/scripts/test_session_start_sl_path_1799.py: session-start puts the shim folder (only `sl`) on the Bash tool's PATH (#1799)
import json, os, subprocess, sys
import pytest
from test_session_state import BASH, ROOT

SHIM = ROOT / "skills" / "subagent-driven-development" / "shim"


def hook(tmp_path, source="startup", cmd=None, cwd=None, env_extra=None):
    env_file = tmp_path / "env.sh"
    env = dict(os.environ, CLAUDE_ENV_FILE=str(env_file), CLAUDE_PLUGIN_ROOT=str(ROOT), **(env_extra or {}))
    env.pop("CLAUDE_PROJECT_DIR", None)
    r = subprocess.run(cmd or [BASH, str(ROOT / "hooks" / "session-start")], input=json.dumps({"session_id": "s1", "source": source}),
                       capture_output=True, text=True, env=env, cwd=cwd)
    assert r.returncode == 0, r.stderr
    return env_file


def source(env_file, script):
    return subprocess.run([BASH, "-c", 'PATH=/usr/bin:/bin; . "$1"; . "$1"; ' + script, "_", str(env_file)],
                          capture_output=True, text=True)


def test_env_file_puts_shim_on_path(tmp_path):
    f = hook(tmp_path)
    r = source(f, 'command -v sl; printf "%s\\n" "$PATH"')
    assert r.stdout.splitlines() == [f"{SHIM}/sl", f"/usr/bin:/bin:{SHIM}"]


def test_bare_sl_runs_the_launcher(tmp_path):
    r = source(hook(tmp_path), "sl version")
    assert r.returncode == 0 and str(ROOT) in r.stdout, r.stderr


@pytest.mark.parametrize("src", ["startup", "clear", "compact"])
def test_sources_write_it(tmp_path, src):
    assert str(SHIM) in hook(tmp_path, src).read_text()


def test_resume_leaves_no_env_file(tmp_path):
    assert not hook(tmp_path, "resume").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="symlink")
def test_root_with_space(tmp_path):
    link = tmp_path / "p q"
    link.symlink_to(ROOT)
    f = hook(tmp_path, cmd=[BASH, str(link / "hooks" / "session-start")])
    assert source(f, "command -v sl").stdout.strip() == f"{link}/skills/subagent-driven-development/shim/sl"


def test_relative_hook_path(tmp_path):
    f = hook(tmp_path, cmd=[BASH, "hooks/session-start"], cwd=ROOT)
    assert source(f, 'printf "%s" "$PATH"').stdout == f"/usr/bin:/bin:{SHIM}"


def test_builtins_only(tmp_path):
    f = hook(tmp_path, cmd=[BASH, str(ROOT / "hooks" / "session-start")], env_extra={"PATH": ""})
    assert str(SHIM) in f.read_text()


def test_shim_folder_holds_only_sl():
    assert [p.name for p in SHIM.iterdir()] == ["sl"]
    if sys.platform != "win32":
        assert os.access(SHIM / "sl", os.X_OK)


def test_shim_runs_from_its_folder():
    for arg in ("sl", "./sl"):
        r = subprocess.run([BASH, arg, "version"], cwd=SHIM, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("zero", ["C:/plugin/hooks/session-start", "C:\\plugin\\hooks\\session-start"])
def test_drive_letter_hook_path_gets_no_path_line(tmp_path, zero):
    # $0 set through `bash -c TEXT $0`: the hook text runs with a drive-letter $0 and a /-absolute PWD (Git Bash)
    text = (ROOT / "hooks" / "session-start").read_text()
    f = hook(tmp_path, cmd=[BASH, "-c", text, zero], cwd=tmp_path)
    assert "PATH" not in (f.read_text() if f.exists() else "")
