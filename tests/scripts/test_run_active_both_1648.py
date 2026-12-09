"""`sl run active --session SID --plan DIR` checks the session's folder and DIR's folder (#1648)."""
import json
import subprocess

from test_run_active_671 import SL, env_for, jwrite, repo, sl


def test_session_idle_checkout_active(tmp_path):
    idle = repo(tmp_path)
    act = tmp_path / "other"
    act.mkdir()
    jwrite(act / ".superlite/stable.json", {})
    p = sl(tmp_path, idle, "active", "--session", "s1", "--plan", str(act), "--json")
    d = json.loads(p.stdout)
    assert p.returncode == 0 and d["active"] is True
    assert len(d["checked"]) == 1


def test_both_idle(tmp_path):
    idle = repo(tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    p = sl(tmp_path, idle, "active", "--session", "s1", "--plan", str(other), "--json")
    assert p.returncode == 1 and json.loads(p.stdout)["active"] is False


def test_session_only_unchanged(tmp_path):
    r = repo(tmp_path)
    p = sl(tmp_path, r, "active", "--session", "s1", "--json")
    d = json.loads(p.stdout)
    assert p.returncode == 1 and "checked" not in d
    jwrite(r / ".superlite/stable.json", {})
    assert sl(tmp_path, r, "active", "--session", "s1").returncode == 0


def test_binding_read_independently_of_state_dir_env(tmp_path):
    r = repo(tmp_path)
    bound = r / "bound" / ".superlite"
    jwrite(bound / "stable.json", {})
    (tmp_path / "home" / "sessions").mkdir(parents=True)
    (tmp_path / "home" / "sessions" / "s1").write_text(f"{bound}\n", encoding="utf-8")
    other = tmp_path / "other"
    other.mkdir()
    env = env_for(tmp_path)
    env["SUPERLITE_STATE_DIR"] = str(r / "elsewhere" / ".superlite")
    (r / "elsewhere").mkdir()
    cmd = ["bash", str(SL), "run", "active", "--session", "s1", "--plan", str(other), "--json"]
    p = subprocess.run(cmd, capture_output=True, text=True, cwd=r, env=env)
    d = json.loads(p.stdout)
    assert p.returncode == 0 and d["active"] is True
    assert str(bound) in d["checked"]


def test_unbound_session_ignores_cwd_checkout(tmp_path):
    r = repo(tmp_path)
    jwrite(r / ".superlite/stable.json", {})
    idle = tmp_path / "idle"
    idle.mkdir()
    p = sl(tmp_path, r, "active", "--session", "s1", "--plan", str(idle), "--json")
    d = json.loads(p.stdout)
    assert p.returncode == 1 and d["active"] is False
    assert len(d["checked"]) == 1
