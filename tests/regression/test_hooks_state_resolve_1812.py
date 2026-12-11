"""#1812 parity for the Python hooks: `superlite.hooks.state.resolve` (the gating checks in hooks/dispatch) picks the folder
`hooks/superlite-state.sh` picks after a rejected SUPERLITE_STATE_DIR or session binding, and rejects a probe folder
outside git the way core.state.foreign_project does."""
import json
import os
import subprocess

import pytest
from test_state_hook_order import BASH, HOOK, SID, fp, hooked
from test_state_hook_rejected_1812 import RC_SNIPPET, bind

from superlite.hooks import state as hook_state


def _py(cwd):
    """(sd, env) of superlite.hooks.state.resolve for the hook input hooked() sends; None for another session's folder."""
    got = hook_state.resolve(json.dumps({"session_id": SID, "cwd": str(cwd)}))
    return None if got is None else (got.sd, got.env)


def _foreign_env(tmp_path, monkeypatch):
    cwd, sd, run = fp.checkout(tmp_path / "other"), fp.run_of(fp.checkout(tmp_path / "run")), tmp_path / "run"
    return cwd, hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch=run)


def _foreign_binding(tmp_path, monkeypatch):
    cwd, sd, run = fp.checkout(tmp_path / "other"), fp.run_of(fp.checkout(tmp_path / "run")), tmp_path / "run"
    bind(tmp_path / "home", sd)
    return cwd, hooked(monkeypatch, cwd, tmp_path / "home", sid=SID, launch=run)


def _probe_env(tmp_path, monkeypatch):
    cwd, sd, run = fp._probe(tmp_path)
    return cwd, hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch=run)


def _probe_binding(tmp_path, monkeypatch):
    cwd, sd, run = fp._probe(tmp_path)
    bind(tmp_path / "home", sd)
    return cwd, hooked(monkeypatch, cwd, tmp_path / "home", sid=SID, launch=run)


def _probe_superlite_project_dir(tmp_path, monkeypatch):
    cwd, sd, run = fp._probe(tmp_path)
    return cwd, hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch=run, launch_var="SUPERLITE_PROJECT_DIR")


def _probe_is_launch(tmp_path, monkeypatch):
    cwd, sd, _ = fp._probe(tmp_path)
    return cwd, hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch=cwd)


def _probe_without_launch(tmp_path, monkeypatch):
    cwd, sd, _ = fp._probe(tmp_path)
    return cwd, hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch_var=None)


def _probe_launch_in_plugin(tmp_path, monkeypatch):
    cwd, sd, _ = fp._probe(tmp_path)
    return cwd, hooked(monkeypatch, cwd, tmp_path / "home", env_sd=sd, launch=HOOK.parents[1] / "skills" / "subagent-driven-development")


def _nothing_rejected(tmp_path, monkeypatch):
    launch = fp.checkout(tmp_path / "launch")
    (launch / "src").mkdir()
    return launch / "src", hooked(monkeypatch, launch / "src", tmp_path / "home", launch=launch)


def _cwd_in_plugin_skills(tmp_path, monkeypatch):
    cwd = HOOK.parents[1] / "skills" / "subagent-driven-development"
    launch = fp.checkout(tmp_path / "launch")
    return cwd, hooked(monkeypatch, cwd, tmp_path / "home", env_sd=fp.run_of(launch), launch=launch)


CASES = [_foreign_env, _foreign_binding, _probe_env, _probe_binding, _probe_superlite_project_dir, _probe_is_launch,
         _probe_without_launch, _probe_launch_in_plugin, _nothing_rejected, _cwd_in_plugin_skills]


@pytest.mark.parametrize("case", CASES, ids=[c.__name__.lstrip("_") for c in CASES])
def test_python_hook_state_matches_the_shell(tmp_path, monkeypatch, case):
    cwd, (sh, env, _, _) = case(tmp_path, monkeypatch)
    assert _py(cwd) == (sh, env)


def test_rejected_cwd_takes_the_cwd_folder(tmp_path, monkeypatch):
    cwd, (sh, env, _, py) = _foreign_env(tmp_path, monkeypatch)
    assert _py(cwd) == (str(cwd / ".superlite"), "") == (sh, env)
    assert py == cwd / ".superlite"


def test_probe_is_rejected(tmp_path, monkeypatch):
    cwd, (sh, env, _, _) = _probe_env(tmp_path, monkeypatch)
    assert _py(cwd) == (str(cwd / ".superlite"), "") == (sh, env)


@pytest.mark.parametrize("owner_binding", ["here", "here-spelled", "elsewhere", None])
def test_rejected_cwd_live_owner_matches_the_shell(tmp_path, monkeypatch, owner_binding):
    """Another live session owns the rejected cwd's folder only while its binding names that folder (normalized)."""
    cwd, sd, run = fp.checkout(tmp_path / "other"), fp.run_of(fp.checkout(tmp_path / "run")), tmp_path / "run"
    (cwd / ".superlite").mkdir()
    (cwd / ".superlite" / "session").write_text("owner-2\n", encoding="utf-8")
    home = tmp_path / "home"
    target = {"here": cwd / ".superlite", "here-spelled": f"{cwd}/x/../.superlite/", "elsewhere": cwd / "elsewhere"}
    if owner_binding is not None:
        bind(home, target[owner_binding], sid="owner-2")
    monkeypatch.chdir(cwd)
    for var in ("SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "SUPERLITE_PROJECT_DIR"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("PWD", str(cwd))
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(sd))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(run))
    r = subprocess.run([BASH, "-c", RC_SNIPPET, "_", json.dumps({"session_id": SID, "cwd": str(cwd)}), str(HOOK)],
                       capture_output=True, text=True, env=dict(os.environ, PATH=""), cwd=cwd, timeout=60)
    rc, sh = r.stdout.split("|")
    got = _py(cwd)
    if owner_binding in ("here", "here-spelled"):
        assert (rc, sh, got) == ("1", "", None)
    else:
        assert (rc, sh) == ("0", str(cwd / ".superlite"))
        assert got == (sh, "")
