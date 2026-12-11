"""Batch leads and plan leads."""
import json
import os
import pytest
import subprocess
import sys
import time
from pathlib import Path

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from helpers import SCRIPTS
from helpers.fleet import fleet, REAL, world
from helpers.workflow import lead

from unit.fleet_support import (
    _three_accounts, env_plan_lead, lead_shell, MSG, script_spawn_shell_retry as script, starts,
)

from superlite.backlog import brief as backlog_brief
from superlite.core import machine_load, state
from superlite.fleet import (
    cli as fleet_cli, io as fleet_io, lead as fleet_lead, mcp as fleet_mcp, panes as fleet_panes, mcp_check,
)
from superlite.gitops import trees
from superlite.orchestrator import orchestrator
from helpers.workflow import make_run


# --- fleet_finished_lead_1471 ---------------------------------------------------------------------------------------
# fleet stop archives a done lead's run by the plan it built; kept-open lines name takeover and end (#1471).

TASKS = "# Build B\n\n%% taskgraph\n"


def write_b(lead, report=True):
    b = lead.wt / "docs" / "plans" / "b.md"
    b.write_text(TASKS + "b text\n")
    if report:
        rep = b.with_name("b.build-report.md")
        rep.write_text("report")
        t = time.time() + 5
        os.utime(rep, (t, t))
    return b


def test_archives_the_plan_the_lead_built(world, lead, capsys):
    design = lead.wt / "docs" / "design.md"
    design.write_text("# design\n")
    lead.report.unlink()
    lead.record(plan=str(design))
    b = write_b(lead)
    (lead.sd / "stable.json").write_text(json.dumps({"plan": str(b)}))
    fleet.stop(world.sd, ["W1"])
    assert "W1 lead run archived:" in capsys.readouterr().err
    assert not (lead.sd / "orchestrator.json").exists()
    runs = list(lead.runs.iterdir())
    assert len(runs) == 1
    assert "b text" in (runs[0] / "plan.md").read_text()


def test_archives_a_plan_written_since_the_spawn(world, lead, capsys):
    lead.report.unlink()
    (lead.sd / "stable.json").unlink()
    lead.record(plan=None, spawned=int((time.time() - 3600) * 1000))
    # a plan lead has the spawn plan: a design file with no tasks
    design = lead.wt / "docs" / "design.md"
    design.write_text("# design\n")
    lead.record(plan=str(design), spawned=int((time.time() - 3600) * 1000))
    write_b(lead)
    fleet.stop(world.sd, ["W1"])
    assert "W1 lead run archived:" in capsys.readouterr().err
    assert len(list(lead.runs.iterdir())) == 1


def test_spawn_plan_report_still_archives(world, lead, capsys):
    fleet.stop(world.sd, ["W1"])
    assert "W1 lead run archived:" in capsys.readouterr().err


def test_archive_releases_the_dead_leads_session(world, lead, monkeypatch):
    (lead.sd / "session").write_text("lead-sess")
    monkeypatch.setattr(orchestrator, "alive_owner", lambda sd: None)
    assert state.owner(lead.sd) == "lead-sess"
    fleet.stop(world.sd, ["W1"])
    assert len(list(lead.runs.iterdir())) == 1
    assert state.owner(lead.sd) is None


def test_kept_open_lines_name_takeover_and_end(world, lead, monkeypatch, capsys):
    lead.report.unlink()
    fleet.stop(world.sd, ["W1"])
    lsd = lead.sd
    assert (f"lead run {lsd} kept open: no build report of this run yet; to archive it anyway: "
            f"sl orchestrator takeover --plan {lsd}, then sl orchestrator end --plan {lsd}") in capsys.readouterr().err


def test_live_owner_kept_open_line(world, lead, monkeypatch, capsys):
    from superlite.fleet import lead as fl
    monkeypatch.setattr(orchestrator, "alive_owner", lambda sd: ("s1", 4242))
    monkeypatch.setattr(fl, "_sleep", lambda s: None, raising=False)
    fleet.stop(world.sd, ["W1"])
    lsd = lead.sd
    assert (f"lead run {lsd} kept open: its session s1 still runs (pid 4242); once that session ended: "
            f"sl orchestrator takeover --plan {lsd}, then sl orchestrator end --plan {lsd}") in capsys.readouterr().err


def test_lead_plan_error_falls_back_to_the_spawn_plan(world, lead, monkeypatch, capsys):
    from superlite.fleet import lead_view

    def boom(w):
        raise RuntimeError("x")
    monkeypatch.setattr(lead_view, "lead_plan", boom)
    fleet.stop(world.sd, ["W1"])
    assert "W1 lead run archived:" in capsys.readouterr().err


# --- fleet_lead -----------------------------------------------------------------------------------------------------

@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_lead_argv_and_env(tmp_path):
    assert fleet_lead.lead_argv("/p/sl", "opus") == ["--model", "opus", "--permission-mode", "auto", "--allowedTools", "Bash(maxapp ship *)",
                                             "Bash(/p/sl backlog ship *)", "--disallowedTools", "AskUserQuestion"]
    m, l = tmp_path / "m" / ".superlite", tmp_path / "wt" / ".superlite"
    assert fleet_lead.lead_env(m, l, "W2", "/u/.claude-account3", {"HOME": "/u", "CLAUDE_CODE_PLUGIN_CACHE_DIR": "/c"}, ["claude1", "claude3"]) == {
        "SUPERLITE_FLEET_WORKER": "W2", "SUPERLITE_FLEET_AGENT": "lead", "SUPERLITE_FLEET_ROLE": "lead", "SUPERLITE_STATE_DIR": str(l.resolve()),
        "SUPERLITE_FLEET_PARENT_DIR": str(m.resolve()), "CLAUDE_CODE_ENABLE_PROMPT_SUGGESTION": "0", "SUPERLITE_FLEET_ACCOUNTS": "claude1,claude3",
        "CLAUDE_CONFIG_DIR": "/u/.claude-account3", "CLAUDE_CODE_PLUGIN_CACHE_DIR": "/c",
        "SUPERLITE_DISK_FLOOR_MIN_GB": "20"}
    assert not {"SUPERLITE_FLEET_ACCOUNTS", "CLAUDE_CONFIG_DIR", "SUPERLITE_FINAL_REVIEW"} & set(fleet_lead.lead_env(m, l, "W2", "/u/.claude", {"HOME": "/u"}, []))


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_spawn_lead_starts_in_the_worktree_without_prime(world, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    wt = tmp_path / "wt"; wt.mkdir()
    fleet.main(["on", "--accounts", "claude1,claude3"])
    rc = fleet_lead.run_config.resolve()
    r = fleet_lead.spawn_lead(world.sd, wt, "opus", env={"HOME": "/u"}, rc=rc)
    lsd, name = str((wt / ".superlite").resolve()), fleet.fs.agent_name(world.sd, "W1", root=wt, ident="lead")
    assert r == {"id": "W1", "name": name, "account": "claude3", "pane_id": "w6:p1", "agent": "lead", "model": "opus", "role": "lead", "lead_sd": lsd, "config": rc["id"]}
    sl = str(fleet_lead.SCRIPTS / "sl")
    assert ("start_agent", name, fleet_lead.lead_argv(sl, "opus", 400000, "xhigh", list(rc["lead"]["deny"]))) in world.fh.calls and not any(c[0] == "prompt" for c in world.fh.calls)
    env = next(c for c in world.fh.calls if c[0] == "create_workspace")[2]
    assert (env["SUPERLITE_FLEET_ROLE"], env["SUPERLITE_STATE_DIR"], env["SUPERLITE_FLEET_PARENT_DIR"]) == ("lead", lsd, str(world.sd.resolve()))
    w = json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]
    assert (w["state"], w["role"], w["one_turn"], w["lead_sd"], w["worktree"]) == ("ready", "lead", False, lsd, str(wt.resolve()))
    assert not (world.sd / "pool.json").exists() or json.loads((world.sd / "pool.json").read_text())["agents"] == []
    assert "W1 account=claude3 pane=w6:p1 agent=lead role=lead" in capsys.readouterr().out
    assert json.loads((world.sd / "metrics.jsonl").read_text().splitlines()[0])["type"] == "fleet:lead"


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_trust_dialog_and_stopping_a_lead_stops_its_fleet_first(world, tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    fleet.main(["on"]); world.fh.start_error = "agent_not_ready"; world.fh.screen = "Quick safety check\n   Yes, I trust this folder\n"
    wt = tmp_path / "wt"; fleet_lead.spawn_lead(world.sd, wt, "opus", env={"HOME": "/u"})
    name = fleet.fs.agent_name(world.sd, "W1", root=wt, ident="lead")
    assert ("send_keys", name, ["Down", "Enter"]) in world.fh.calls
    lsd = wt / ".superlite"
    fleet.fs.save(lsd, {**fleet.fs.default(), "on": True, "workspace_id": "w9", "workers": {"W1": {"name": "sl-wt-ab12-w1", "pane_id": "w9:p1", "state": "busy"}}})
    fleet.stop(world.sd, ["W1"])
    assert [c[1] for c in world.fh.calls if c[0] == "exit_agent"] == ["sl-wt-ab12-w1", name]
    assert fleet.fs.load(lsd)["workers"]["W1"]["state"] == "stopped"


# (#1041)
SEALED = {"GH_TOKEN": "", "GITHUB_TOKEN": "", "GH_ENTERPRISE_TOKEN": "", "GITHUB_ENTERPRISE_TOKEN": ""}
OFF = {"SUPERLITE_FEEDBACK_FILING": "off"}  # a sealed env never files feedback (#1646)


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_gh_seal_env_clears_the_tokens_the_spawner_lacks():
    assert fleet_lead.GH_TOKENS == ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")
    assert fleet_lead.gh_seal_env({"HOME": "/u"}) == {} and fleet_lead.gh_seal_env({"GH_CONFIG_DIR": "", "GH_TOKEN": ""}) == {}
    assert fleet_lead.gh_seal_env({"HOME": "/u", "GH_CONFIG_DIR": "/e"}) == {**SEALED, "GH_CONFIG_DIR": "/e", **OFF}
    kept = fleet_lead.gh_seal_env({"GH_CONFIG_DIR": "/e", "GH_TOKEN": "t", "GITHUB_TOKEN": ""})
    assert kept == {"GITHUB_TOKEN": "", "GH_ENTERPRISE_TOKEN": "", "GITHUB_ENTERPRISE_TOKEN": "", "GH_CONFIG_DIR": "/e", **OFF}
    assert "t" not in kept.values()


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_write_gh_seal_writes_the_settings_file_only_when_sealed(tmp_path):
    assert fleet_lead.write_gh_seal(tmp_path, {"HOME": "/u"}) is None and not (tmp_path / fleet_lead.GH_SEAL_FILE).exists()
    p = fleet_lead.write_gh_seal(tmp_path, {"GH_CONFIG_DIR": "/e"})
    assert p == tmp_path / fleet_lead.GH_SEAL_FILE == tmp_path / "gh-seal-settings.json"
    assert json.loads(p.read_text(encoding="utf-8")) == {"env": {**SEALED, "GH_CONFIG_DIR": "/e", **OFF}}


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_lead_argv_puts_settings_after_the_permission_mode():
    base = fleet_lead.lead_argv("/p/sl", "opus")
    assert fleet_lead.lead_argv("/p/sl", "opus", settings=None) == base and "--settings" not in base
    assert fleet_lead.lead_argv("/p/sl", "opus", settings="/w/s.json") == base[:4] + ["--settings", "/w/s.json"] + base[4:]


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_sealed_lead_starts_with_the_gh_seal_settings(world, tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    wt, gh = tmp_path / "wt", tmp_path / "gh"
    wt.mkdir(); gh.mkdir()
    fleet.main(["on", "--accounts", "claude1,claude3"])
    r = fleet_lead.spawn_lead(world.sd, wt, "opus", env={"HOME": "/u", "GH_CONFIG_DIR": str(gh)}, rc=fleet_lead.run_config.resolve())
    argv = next(c[2] for c in world.fh.calls if c[0] == "start_agent" and c[1] == r["name"])
    f = (wt / ".superlite").resolve() / fleet_lead.GH_SEAL_FILE
    assert argv[argv.index("--settings") + 1] == str(f)
    assert json.loads(f.read_text(encoding="utf-8")) == {"env": {**SEALED, "GH_CONFIG_DIR": str(gh), **OFF}}
    env = next(c for c in world.fh.calls if c[0] == "create_workspace")[2]
    assert env["GH_CONFIG_DIR"] == str(gh) and not set(SEALED) & set(env)
    assert json.loads((world.sd / "fleet.json").read_text())["workers"][r["id"]]["launch"]["argv"] == argv


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_unsealed_lead_starts_without_settings(world, tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    wt = tmp_path / "wt"; wt.mkdir()
    fleet.main(["on", "--accounts", "claude1,claude3"])
    r = fleet_lead.spawn_lead(world.sd, wt, "opus", env={"HOME": "/u", "GH_TOKEN": "t"}, rc=fleet_lead.run_config.resolve())
    argv = next(c[2] for c in world.fh.calls if c[0] == "start_agent" and c[1] == r["name"])
    assert "--settings" not in argv and not (wt / ".superlite" / fleet_lead.GH_SEAL_FILE).exists()


# (#1051)
@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_plugin_dir_is_the_checkout_with_a_plugin_manifest(tmp_path):
    assert fleet_lead.PLUGIN_ROOT == Path(fleet_lead.__file__).resolve().parents[3]
    assert (fleet_lead.PLUGIN_ROOT / ".claude-plugin" / "plugin.json").is_file() and fleet_lead.plugin_dir() == fleet_lead.PLUGIN_ROOT
    assert fleet_lead.plugin_dir(tmp_path) is None
    (tmp_path / ".claude-plugin").mkdir(); (tmp_path / ".claude-plugin" / "plugin.json").write_text("{}")
    assert fleet_lead.plugin_dir(tmp_path) == tmp_path


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_lead_argv_puts_plugin_dir_after_the_settings():
    base = fleet_lead.lead_argv("/p/sl", "opus")
    assert fleet_lead.lead_argv("/p/sl", "opus", plugin_dir=None) == base and "--plugin-dir" not in base
    assert fleet_lead.lead_argv("/p/sl", "opus", settings="/w/s.json", plugin_dir="/src") == base[:4] + ["--settings", "/w/s.json", "--plugin-dir", "/src"] + base[4:]
    assert fleet_lead.lead_argv("/p/sl", "opus", plugin_dir=Path("/src")) == base[:4] + ["--plugin-dir", "/src"] + base[4:]


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_sealed_lead_loads_the_plugin_of_its_scripts_checkout(world, tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    wt, gh = tmp_path / "wt", tmp_path / "gh"
    wt.mkdir(); gh.mkdir()
    fleet.main(["on", "--accounts", "claude1,claude3"])
    r = fleet_lead.spawn_lead(world.sd, wt, "opus", env={"HOME": "/u", "GH_CONFIG_DIR": str(gh)}, rc=fleet_lead.run_config.resolve())
    argv = next(c[2] for c in world.fh.calls if c[0] == "start_agent" and c[1] == r["name"])
    assert argv.count("--plugin-dir") == 1 and argv[argv.index("--plugin-dir") + 1] == str(fleet_lead.PLUGIN_ROOT)
    assert argv.index("--plugin-dir") == argv.index("--settings") + 2
    assert json.loads((world.sd / "fleet.json").read_text())["workers"][r["id"]]["launch"]["argv"] == argv


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_unsealed_lead_loads_the_installed_plugin(world, tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    wt = tmp_path / "wt"; wt.mkdir()
    fleet.main(["on", "--accounts", "claude1,claude3"])
    r = fleet_lead.spawn_lead(world.sd, wt, "opus", env={"HOME": "/u"}, rc=fleet_lead.run_config.resolve())
    argv = next(c[2] for c in world.fh.calls if c[0] == "start_agent" and c[1] == r["name"])
    assert "--plugin-dir" not in argv


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_sealed_lead_without_a_plugin_manifest_loads_the_installed_plugin(world, tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(fleet_panes, "PLUGIN_ROOT", tmp_path / "bare")
    wt, gh = tmp_path / "wt", tmp_path / "gh"
    wt.mkdir(); gh.mkdir()
    fleet.main(["on", "--accounts", "claude1,claude3"])
    r = fleet_lead.spawn_lead(world.sd, wt, "opus", env={"HOME": "/u", "GH_CONFIG_DIR": str(gh)}, rc=fleet_lead.run_config.resolve())
    argv = next(c[2] for c in world.fh.calls if c[0] == "start_agent" and c[1] == r["name"])
    assert "--settings" in argv and "--plugin-dir" not in argv


# (#1049)
@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_gh_seal_lives_in_fleet_beside_pass_through():
    assert fleet_lead.gh_seal_env is fleet.gh_seal_env and fleet_lead.write_gh_seal is fleet.write_gh_seal and fleet_lead.plugin_dir is fleet.plugin_dir
    assert (fleet_lead.GH_TOKENS, fleet_lead.GH_SEAL_FILE, fleet_lead.PLUGIN_ROOT) == (fleet.GH_TOKENS, fleet.GH_SEAL_FILE, fleet.PLUGIN_ROOT)
    assert fleet.gh_seal_env({"GH_CONFIG_DIR": "/e", "GH_TOKEN": "t"}, gh_dir="/r/gh") == {
        "GITHUB_TOKEN": "", "GH_ENTERPRISE_TOKEN": "", "GITHUB_ENTERPRISE_TOKEN": "", "GH_CONFIG_DIR": "/r/gh", **OFF}
    assert fleet.gh_seal_env({"HOME": "/u"}, gh_dir="/r/gh") == {}


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_sealed_lead_worker_starts_with_the_gh_seal_settings(world, tmp_path):
    gh = tmp_path / "gh"; gh.mkdir()
    fleet.main(["on", "--accounts", "claude1,claude3"])
    r = fleet.spawn(world.sd, world.plan, "sonnet", world.proj, env={"HOME": "/u", "GH_CONFIG_DIR": str(gh), **SEALED})
    argv = next(c[2] for c in world.fh.calls if c[0] == "start_agent")
    f = world.sd.resolve() / fleet.GH_SEAL_FILE
    assert argv[argv.index("--settings") + 1] == str(f)
    assert json.loads(f.read_text(encoding="utf-8")) == {"env": {**SEALED, "GH_CONFIG_DIR": str(gh), **OFF}}
    assert not list(world.sd.glob(fleet.GH_SEAL_FILE + ".*"))
    assert json.loads((world.sd / "fleet.json").read_text())["workers"][r["id"]]["launch"]["argv"] == argv


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_sealed_lead_worker_loads_the_plugin_of_its_scripts_checkout(world, tmp_path):
    gh = tmp_path / "gh"; gh.mkdir()
    fleet.main(["on", "--accounts", "claude1,claude3"])
    fleet.spawn(world.sd, world.plan, "sonnet", world.proj, env={"HOME": "/u", "GH_CONFIG_DIR": str(gh)})
    argv = next(c[2] for c in world.fh.calls if c[0] == "start_agent")
    assert argv.count("--plugin-dir") == 1 and argv[argv.index("--plugin-dir") + 1] == str(fleet.PLUGIN_ROOT)
    assert argv.index("--plugin-dir") == argv.index("--settings") + 2


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_unsealed_worker_starts_without_settings_or_plugin_dir(world):
    fleet.main(["on", "--accounts", "claude1,claude3"])
    fleet.spawn(world.sd, world.plan, "sonnet", world.proj, env={"HOME": "/u", "GH_TOKEN": "t"})
    argv = next(c[2] for c in world.fh.calls if c[0] == "start_agent")
    assert "--settings" not in argv and "--plugin-dir" not in argv and not (world.sd / fleet.GH_SEAL_FILE).exists()


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_sealed_worker_without_a_plugin_manifest_loads_the_installed_plugin(world, tmp_path, monkeypatch):
    monkeypatch.setattr(fleet_panes, "PLUGIN_ROOT", tmp_path / "bare")
    gh = tmp_path / "gh"; gh.mkdir()
    fleet.main(["on", "--accounts", "claude1,claude3"])
    fleet.spawn(world.sd, world.plan, "sonnet", world.proj, env={"HOME": "/u", "GH_CONFIG_DIR": str(gh)})
    argv = next(c[2] for c in world.fh.calls if c[0] == "start_agent")
    assert "--settings" in argv and "--plugin-dir" not in argv


# (#1341)
@pytest.fixture
def clean_inflight():
    fleet._INFLIGHT.clear()
    yield
    fleet._INFLIGHT.clear()


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_lead_start_whose_record_vanishes_leaves_its_pane_in_flight(world, tmp_path, monkeypatch, capsys, clean_inflight):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    fleet.main(["on"])
    wt = tmp_path / "wt"; wt.mkdir()
    def read_screen(name, lines=40, source="visible"):
        with fleet.fs.locked(world.sd):
            d = fleet.fs.load(world.sd); d["workers"].pop("W1", None); fleet.fs.save(world.sd, d)
        return "READY\n"
    monkeypatch.setattr(world.fh, "read_screen", read_screen)
    with pytest.raises(fleet.fs.Gone):
        fleet_lead.spawn_lead(world.sd, wt, "opus", env={"HOME": "/u"})
    assert fleet._INFLIGHT == {"sd": world.sd, "wid": "W1", "pane": "w6:p1"}
    capsys.readouterr()
    assert fleet._stopped_line(None, 0, "fleet spawn: x") == 3
    assert capsys.readouterr().out.endswith("; W1 pane closed\n")
    assert ("close_pane", "w6:p1") in world.fh.calls


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_lead_start_clears_inflight(world, tmp_path, monkeypatch, clean_inflight):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    fleet.main(["on"])
    wt = tmp_path / "wt"; wt.mkdir()
    fleet_lead.spawn_lead(world.sd, wt, "opus", env={"HOME": "/u"})
    assert fleet._INFLIGHT == {}


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_failed_lead_start_clears_inflight(world, tmp_path, monkeypatch, clean_inflight):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    fleet.main(["on"])
    wt = tmp_path / "wt"; wt.mkdir()
    world.fh.start_error = "boom"
    with pytest.raises(SystemExit) as e:
        fleet_lead.spawn_lead(world.sd, wt, "opus", env={"HOME": "/u"})
    assert e.value.code == 3 and fleet._INFLIGHT == {}


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_plan_lead_brief_send_with_vanished_record_raises_gone(tmp_path, monkeypatch, clean_inflight):
    from superlite.fleet import io as fleet_io
    from superlite.core import machine_load
    from superlite.gitops import trees
    a, b = tmp_path / "a", tmp_path / "b"
    for d in (a, b):
        (d / ".git").mkdir(parents=True)
    (a / ".superlite").mkdir()
    sd = a / ".superlite"
    (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {}}))
    plan = b / "docs" / "plans" / "p.md"
    plan.parent.mkdir(parents=True)
    plan.write_text("%% taskgraph\n# p\n")
    stops = []
    monkeypatch.setattr(fleet_lead, "spawn_lead", lambda *a, **k: {"id": "W2", "pane_id": "w6:p9", "lead_sd": str(b / ".superlite")})
    def send(*a, **k): raise KeyError("W2")
    monkeypatch.setattr(fleet_io, "send_brief", send)
    monkeypatch.setattr(fleet_io, "stop", lambda *a, **k: stops.append(a))
    monkeypatch.setattr(machine_load, "gate", lambda *a, **k: None)
    monkeypatch.setattr(trees, "disk_gate", lambda p: ("ok", "disk: fine"))
    with pytest.raises(fleet.fs.Gone):
        fleet_lead.start_plan_lead(sd, str(plan))
    assert fleet._INFLIGHT == {"sd": sd, "wid": "W2", "pane": "w6:p9"}
    assert stops == []


# --- fleet_lead_b87 -------------------------------------------------------------------------------------------------

@pytest.mark.skipif(REAL, reason="scripted herdr replies need the in-process fake")
def test_main_window(tmp_path):
    assert fleet_lead.main_window({"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "300000"}, "opus") == 300000
    d = tmp_path / "cfg"; d.mkdir()
    (d / "settings.json").write_text(json.dumps({"autoCompactWindow": 250000}))
    assert fleet_lead.main_window({"CLAUDE_CONFIG_DIR": str(d)}, "opus") == 250000
    (d / "settings.json").write_text(json.dumps({"modelSettings": {"claude-opus-5-5": {"autoCompactWindow": 350000}}}))
    assert fleet_lead.main_window({"CLAUDE_CONFIG_DIR": str(d)}, "opus") == 350000
    (d / "settings.json").write_text(json.dumps({"autoCompactWindow": True}))
    assert fleet_lead.main_window({"CLAUDE_CONFIG_DIR": str(d)}, "opus") == 400000
    (d / "settings.json").write_text("{not json")
    assert fleet_lead.main_window({"CLAUDE_CONFIG_DIR": str(d)}, "opus") == 400000
    h = tmp_path / "home"; (h / ".claude").mkdir(parents=True)
    (h / ".claude" / "settings.json").write_text(json.dumps({"autoCompactWindow": 200000}))
    assert fleet_lead.main_window({"HOME": str(h)}, "opus") == 200000
    assert fleet_lead.main_window({"HOME": str(tmp_path / "none")}, "opus") == 400000


@pytest.mark.skipif(REAL, reason="scripted herdr replies need the in-process fake")
def test_lead_argv_window():
    base = fleet_lead.lead_argv("/p/sl", "opus")
    assert fleet_lead.lead_argv("/p/sl", "opus", 400000) == base + ["--autocompact", "400k"]
    assert fleet_lead.lead_argv("/p/sl", "opus", 123456) == base + ["--autocompact", "123456"]
    assert fleet_lead.lead_argv("/p/sl", "opus", None) == base


def _lead(world, tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)
    fleet.main(["on", "--accounts", "claude1,claude3"])
    return tmp_path / "wt"


@pytest.mark.skipif(REAL, reason="scripted herdr replies need the in-process fake")
def test_slow_start_retried_on_another_account(world, tmp_path, monkeypatch, capsys):
    wt = _lead(world, tmp_path, monkeypatch)
    world.fh.start_error = "timeout"
    r = fleet_lead.spawn_lead(world.sd, wt, "opus", env={"HOME": "/u"})
    assert (r["id"], r["account"]) == ("W2", "claude1")
    assert "W1 account claude3 startup: READY; retrying on account claude1" in capsys.readouterr().err
    assert json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]["state"] == "blocked"


@pytest.mark.skipif(REAL, reason="scripted herdr replies need the in-process fake")
def test_second_slow_start_blocks(world, tmp_path, monkeypatch, capsys):
    wt = _lead(world, tmp_path, monkeypatch)
    def always(name, pane_id, argv, timeout_ms=90000):
        raise world.fh.HerdrError("timeout", "blocked during startup")
    world.fh.start_agent = always
    with pytest.raises(SystemExit) as e:
        fleet_lead.spawn_lead(world.sd, wt, "opus", env={"HOME": "/u"})
    assert e.value.code == 3
    out = capsys.readouterr().out
    assert "BLOCKED:" in out and out.strip().endswith("; retried after W1 on claude3")


@pytest.mark.skipif(REAL, reason="scripted herdr replies need the in-process fake")
def test_other_start_error_not_retried(world, tmp_path, monkeypatch):
    wt = _lead(world, tmp_path, monkeypatch)
    world.fh.start_error = "agent_not_ready"; world.fh.screen = "Select login method\n"
    with pytest.raises(SystemExit) as e:
        fleet_lead.spawn_lead(world.sd, wt, "opus", env={"HOME": "/u"})
    assert e.value.code == 3
    assert sum(1 for c in world.fh.calls if c[0] == "start_agent") == 1


@pytest.mark.skipif(REAL, reason="scripted herdr replies need the in-process fake")
def test_trust_dialog_after_start_accepted(world, tmp_path, monkeypatch):
    wt = _lead(world, tmp_path, monkeypatch)
    world.fh.screen = "Quick safety check\n > No, exit\n   Yes, I trust this folder\n"
    fleet_lead.spawn_lead(world.sd, wt, "opus", env={"HOME": "/u"})
    name = fleet.fs.agent_name(world.sd, "W1", root=wt, ident="lead")
    assert ("send_keys", name, ["Down", "Enter"]) in world.fh.calls
    assert json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]["state"] == "ready"


@pytest.mark.skipif(REAL, reason="scripted herdr replies need the in-process fake")
def test_ready_screen_sends_no_keys(world, tmp_path, monkeypatch):
    wt = _lead(world, tmp_path, monkeypatch)
    world.fh.screen = "Yes, I trust this folder\nREADY\n"
    fleet_lead.spawn_lead(world.sd, wt, "opus", env={"HOME": "/u"})
    assert not any(c[0] == "send_keys" for c in world.fh.calls)


# --- fleet_lead_config_681 ------------------------------------------------------------------------------------------

ENV = {"HOME": "/u"}


def _start(world, tmp_path, monkeypatch, rc, env=ENV):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    fleet.main(["on", "--accounts", "claude1,claude3"])
    wt = tmp_path / "wt"; wt.mkdir()
    r = fleet_lead.spawn_lead(world.sd, wt, None, env=env, rc=rc)
    argv = next(c for c in world.fh.calls if c[0] == "start_agent")[2]
    return wt, r, argv


def _cfg(**lead):
    rc = fleet_lead.run_config.resolve()
    rc["lead"] = {**rc["lead"], **lead}
    return rc


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_old_argv_kept():
    assert fleet_lead.lead_argv("/p/sl", "opus") == ["--model", "opus", "--permission-mode", "auto", "--allowedTools", "Bash(maxapp ship *)",
                                             "Bash(/p/sl backlog ship *)", "--disallowedTools", "AskUserQuestion"]


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_lead_argv_lean_forms():
    base = ["--allowedTools", "Bash(maxapp ship *)", "Bash(/p/sl backlog ship *)"]
    assert fleet_lead.lead_argv("/p/sl", "opus", 400000, "xhigh", ["Artifact"]) == [
        "--model", "opus", "--effort", "xhigh", "--permission-mode", "auto", *base, "--strict-mcp-config", "--no-chrome",
        "--disallowedTools", "AskUserQuestion", "Artifact", "--autocompact", "400k"]
    assert fleet_lead.lead_argv("/p/sl", "opus", None, "high", [], "/s/mcp.json") == [
        "--model", "opus", "--effort", "high", "--permission-mode", "auto", *base, "--strict-mcp-config", "--mcp-config", "/s/mcp.json",
        "--no-chrome", "--disallowedTools", "AskUserQuestion"]


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_spawn_argv_from_config(world, tmp_path, monkeypatch):
    rc = fleet_lead.run_config.resolve()
    _, _, argv = _start(world, tmp_path, monkeypatch, rc)
    assert argv[argv.index("--effort") + 1] == "xhigh"
    assert argv.count("--strict-mcp-config") == 1 and argv.count("--no-chrome") == 1
    for d in rc["lead"]["deny"]:
        assert argv.count(d) == 1
    assert "--disable-slash-commands" not in argv


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_spawn_ttl_env(world, tmp_path, monkeypatch):
    rc = fleet_lead.run_config.resolve()
    _, _, _ = _start(world, tmp_path, monkeypatch, rc)
    assert next(c for c in world.fh.calls if c[0] == "create_workspace")[2]["CLAUDE_CODE_PROMPT_CACHE_TTL"] == "1h"
    w = json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]
    assert w["launch"]["env"]["CLAUDE_CODE_PROMPT_CACHE_TTL"] == "1h"


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_no_ttl_sets_no_key(world, tmp_path, monkeypatch):
    rc = fleet_lead.run_config.resolve()
    rc["cache_ttl"] = {**rc["cache_ttl"], "lead": None}
    _start(world, tmp_path, monkeypatch, rc)
    w = json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]
    assert "CLAUDE_CODE_PROMPT_CACHE_TTL" not in w["launch"]["env"]


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_config_window_beats_main_window(world, tmp_path, monkeypatch):
    _, _, argv = _start(world, tmp_path, monkeypatch, _cfg(autocompact=300000), env={"HOME": "/u", "CLAUDE_CODE_AUTO_COMPACT_WINDOW": "400000"})
    assert argv[argv.index("--autocompact") + 1] == "300k"


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_snapshot_and_record(world, tmp_path, monkeypatch):
    rc = fleet_lead.run_config.resolve()
    wt, r, _ = _start(world, tmp_path, monkeypatch, rc)
    assert json.loads((wt / ".superlite" / "run-config.json").read_text()) == rc
    assert json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]["run_config"] == rc["id"] == r["config"]


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_mcp_list_from_config(world, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(mcp_check, "check", lambda n, d, sd, project: None)
    wt, _, argv = _start(world, tmp_path, monkeypatch, _cfg(mcp=["xcode"]))
    path = argv[argv.index("--mcp-config") + 1]
    assert path.startswith(str(wt.resolve() / ".superlite" / "fleet" / "mcp-")) or path.startswith(str(wt / ".superlite" / "fleet" / "mcp-"))
    assert "xcode" in json.loads(open(path).read())["mcpServers"]


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_mcp_failing_check_left_out(world, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(mcp_check, "check", lambda n, d, sd, project: "no desktop session")
    _, _, argv = _start(world, tmp_path, monkeypatch, _cfg(mcp=["xcode"]))
    assert "--mcp-config" not in argv and "--strict-mcp-config" in argv
    assert capsys.readouterr().err.count("mcp: xcode left out: no desktop session") == 1


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_mcp_error_never_blocks(world, tmp_path, monkeypatch, capsys):
    def boom(*a, **k): raise RuntimeError("bad")
    monkeypatch.setattr(fleet_mcp, "named", boom)
    _, _, argv = _start(world, tmp_path, monkeypatch, _cfg(mcp=["xcode"]))
    assert "--mcp-config" not in argv and "--strict-mcp-config" in argv
    assert "mcp: none: bad" in capsys.readouterr().err


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_named_list():
    P = "/nonexistent-project"
    assert fleet_mcp.named(["xcode"], P, None) == ({"xcode": fleet_mcp.XCODE}, [])
    kept, notes = fleet_mcp.named(["nope"], P, None)
    assert kept == {} and notes == [f"mcp: nope left out: no definition in {P}/.mcp.json, None or the built-in list"]


# --- fleet_lead_floor_1374 ------------------------------------------------------------------------------------------

SL = "/s/sl"


def test_lead_env_pins_main_floor():
    m, l = Path("/m/.superlite"), Path("/wt/.superlite")
    assert fleet_lead.lead_env(m, l, "W2", "/u/.claude", {"HOME": "/u"}, [])["SUPERLITE_DISK_FLOOR_MIN_GB"] == "20"
    assert fleet_lead.lead_env(m, l, "W2", "/u/.claude", {"SUPERLITE_DISK_FLOOR_GB": "12"}, [])["SUPERLITE_DISK_FLOOR_MIN_GB"] == "12"
    assert fleet_lead.lead_env(m, l, "W2", "/u/.claude", {"SUPERLITE_DISK_FLOOR_GB": "0"}, [])["SUPERLITE_DISK_FLOOR_MIN_GB"] == "0"


def test_plan_brief_carries_rules():
    t = fleet_lead.plan_brief(Path("/r/b/docs/plans/p.md"), Path("/r/b"), SL).split("\n")
    i = t.index(backlog_brief.CODE_RULE.format(sl=SL))
    assert t[i + 1:i + 4] == [backlog_brief.HOST_RULE.format(sl=SL), backlog_brief.GATE_RULE.format(sl=SL), backlog_brief.CONFLICT_RULE]


# --- fleet_lead_handover_1367 ---------------------------------------------------------------------------------------
# `fleet_lead.release_run` (#1367): the spawner hands the lead's run folder over so the lead's `orchestrator set` succeeds.

SL_LEAD_HANDOVER = fleet_lead.SCRIPTS / "sl"


def folder(tmp_path):
    lsd = tmp_path / "wt" / ".superlite"
    lsd.mkdir(parents=True)
    return lsd


def own(monkeypatch, lsd, sid, pid):
    """Bind `sid` to lsd as the process `pid`, then leave the environment as session main."""
    monkeypatch.setenv("CLAUDE_PID", str(pid))
    assert state.bind(lsd, sid) == sid
    monkeypatch.setenv("CLAUDE_PID", str(os.getpid()))
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "main")


def dead_pid():
    p = subprocess.Popen([sys.executable, "-c", ""])
    p.wait(timeout=30)
    return p.pid


def test_release_spawner_owned_folder(tmp_path, monkeypatch):
    lsd = folder(tmp_path)
    own(monkeypatch, lsd, "main", os.getpid())
    assert fleet_lead.release_run(lsd) == "main"
    assert not (lsd / "session").exists() and not state._binding("main").exists()


def test_release_dead_owner(tmp_path, monkeypatch):
    lsd = folder(tmp_path)
    own(monkeypatch, lsd, "planner", dead_pid())
    assert fleet_lead.release_run(lsd) == "planner"
    assert not (lsd / "session").exists() and not state._binding("planner").exists()


@pytest.mark.skipif(os.name == "nt", reason="no owner counts as alive on Windows")
def test_keep_live_other_owner(tmp_path, monkeypatch):
    lsd = folder(tmp_path)
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        own(monkeypatch, lsd, "other", p.pid)
        assert fleet_lead.release_run(lsd) is None
        assert state.owner(lsd) == "other" and state._binding("other").exists()
    finally:
        p.kill()
        p.wait(timeout=30)


def test_no_owner_returns_none(tmp_path):
    assert fleet_lead.release_run(folder(tmp_path)) is None


def test_set_succeeds_after_release(tmp_path, monkeypatch):
    lsd = folder(tmp_path)
    own(monkeypatch, lsd, "main", os.getpid())
    fleet_lead.release_run(lsd)
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    env.update(SUPERLITE_SESSION_ID="lead-1", CLAUDE_PID="")
    r = subprocess.run([str(SL_LEAD_HANDOVER), "orchestrator", "set", "ai", "--plan", str(lsd)], env=env, cwd=lsd.parent,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert state.owner(lsd) == "lead-1"


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_spawn_lead_releases_and_records_spawned(world, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    lsd = folder(tmp_path)
    own(monkeypatch, lsd, "main", os.getpid())
    fleet.main(["on", "--accounts", "claude1,claude3"])
    r = fleet_lead.spawn_lead(world.sd, lsd.parent, "opus", env={"HOME": "/u"})
    assert not (lsd / "session").exists()
    assert f"lead run {lsd}: released from session main" in capsys.readouterr().err
    assert type(fleet.fs.load(world.sd)["workers"][r["id"]]["spawned"]) is int


# --- fleet_lead_record_577 ------------------------------------------------------------------------------------------

def _spawn(world, tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    wt = tmp_path / "wt"; wt.mkdir()
    fleet.main(["on", "--accounts", "claude1,claude3"])
    fleet_lead.spawn_lead(world.sd, wt, "opus", env={"HOME": "/u"})
    return wt, json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_lead_records_launch(world, tmp_path, monkeypatch):
    wt, w = _spawn(world, tmp_path, monkeypatch)
    name = w["name"]
    argv = next(c for c in world.fh.calls if c[0] == "start_agent" and c[1] == name)[2]
    env = next(c for c in world.fh.calls if c[0] == "create_workspace")[2]
    assert w["launch"] == {"argv": argv, "env": env, "cwd": str(wt.resolve())}


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_lead_records_session(world, tmp_path, monkeypatch):
    monkeypatch.setattr(world.fh, "agent_session", lambda name: "sid-9", raising=False)
    wt, w = _spawn(world, tmp_path, monkeypatch)
    assert w["session"] == "sid-9"


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_lead_without_agent_session_still_starts(world, tmp_path, monkeypatch):
    wt, w = _spawn(world, tmp_path, monkeypatch)
    assert w["state"] == "ready" and w.get("session") is None


# --- fleet_lead_shell_551 -------------------------------------------------------------------------------------------
# #551: a lead pane that is not a shell yet gets one more start after a pause, then one start in a fresh pane.

SHELL = ("agent_start_failed", MSG)


@pytest.fixture
def pauses(monkeypatch):
    p = []
    monkeypatch.setattr(fleet_panes, "_pause", p.append)
    return p


def panes_opened(world):
    return [c for c in world.fh.calls if c[0] in ("create_workspace", "split_pane", "create_tab")]


@pytest.mark.skipif(REAL, reason="scripted start failures need the in-process fake")
def test_start_on_shell_first_start_works(world, pauses):
    assert fleet.start_on_shell("a", "w6:p1", ["x"]) == "" and len(starts(world)) == 1 and pauses == []


@pytest.mark.skipif(REAL, reason="scripted start failures need the in-process fake")
def test_start_on_shell_retries_once_after_a_pause(world, pauses):
    script(world, {1: SHELL})
    assert fleet.start_on_shell("a", "w6:p1", ["x"]) == "; retried once"
    assert len(starts(world)) == 2 and pauses == [fleet.SHELL_PAUSE_S]


@pytest.mark.skipif(REAL, reason="scripted start failures need the in-process fake")
def test_start_on_shell_second_failure_carries_retried(world, pauses):
    script(world, {1: SHELL, 2: SHELL})
    with pytest.raises(world.fh.HerdrError) as e:
        fleet.start_on_shell("a", "w6:p1", ["x"])
    assert e.value.retried == "; retried once" and e.value.message == MSG and len(pauses) == 1


@pytest.mark.skipif(REAL, reason="scripted start failures need the in-process fake")
def test_start_on_shell_non_shell_error_is_not_retried(world, pauses):
    script(world, {1: ("agent_not_ready", "blocked during startup")})
    with pytest.raises(world.fh.HerdrError) as e:
        fleet.start_on_shell("a", "w6:p1", ["x"])
    assert getattr(e.value, "retried", "") == "" and pauses == [] and len(starts(world)) == 1


@pytest.mark.skipif(REAL, reason="scripted start failures need the in-process fake")
def test_lead_retries_the_same_pane_after_a_pause(world, tmp_path, monkeypatch, pauses):
    wt = lead_shell(world, tmp_path, monkeypatch); script(world, {1: SHELL})
    r = fleet_lead.spawn_lead(world.sd, wt, "opus", env={"HOME": "/u"})
    assert r["id"] == "W1" and len(starts(world)) == 2 and pauses == [fleet.SHELL_PAUSE_S] and len(panes_opened(world)) == 1
    assert json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]["state"] == "ready"


@pytest.mark.skipif(REAL, reason="scripted start failures need the in-process fake")
def test_lead_starts_in_a_fresh_pane_after_two_shell_failures(world, tmp_path, monkeypatch, pauses, capsys):
    wt = lead_shell(world, tmp_path, monkeypatch); capsys.readouterr(); script(world, {1: SHELL, 2: SHELL})
    r = fleet_lead.spawn_lead(world.sd, wt, "opus", env={"HOME": "/u"})
    out, err = capsys.readouterr()
    workers = json.loads((world.sd / "fleet.json").read_text())["workers"]
    assert r["id"] == "W2" and (workers["W1"]["state"], workers["W2"]["state"]) == ("blocked", "ready")
    assert ("close_pane", "w6:p1") in world.fh.calls and len(panes_opened(world)) == 2 and len(starts(world)) == 3
    assert pauses == [fleet.SHELL_PAUSE_S] and "BLOCKED" not in out
    assert f"W1 startup: {MSG}; retried once; retrying in a fresh pane" in err


@pytest.mark.skipif(REAL, reason="scripted start failures need the in-process fake")
def test_lead_blocks_after_the_fresh_pane_fails_too(world, tmp_path, monkeypatch, pauses, capsys):
    wt = lead_shell(world, tmp_path, monkeypatch); capsys.readouterr(); script(world, {1: SHELL, 2: SHELL, 3: SHELL, 4: SHELL})
    with pytest.raises(SystemExit) as e:
        fleet_lead.spawn_lead(world.sd, wt, "opus", env={"HOME": "/u"})
    line = [x for x in capsys.readouterr().out.splitlines() if x.startswith("BLOCKED: ")][0]
    assert e.value.code == 3 and line.startswith("BLOCKED: W2 account ")
    assert line.endswith(f"startup: {MSG}; retried once; retried in a fresh pane after W1")
    assert len(starts(world)) == 4 and len(pauses) == 2


@pytest.mark.skipif(REAL, reason="scripted start failures need the in-process fake")
def test_other_lead_startup_errors_get_no_fresh_pane(world, tmp_path, monkeypatch, pauses, capsys):
    wt = lead_shell(world, tmp_path, monkeypatch); capsys.readouterr()
    world.fh.start_error = "agent_not_ready"; world.fh.screen = "Select login method\n"
    with pytest.raises(SystemExit):
        fleet_lead.spawn_lead(world.sd, wt, "opus", env={"HOME": "/u"})
    out, err = capsys.readouterr()
    assert out.startswith("BLOCKED: W1 ") and "fresh pane" not in out + err
    assert len(starts(world)) == 1 and pauses == [] and len(panes_opened(world)) == 1


# --- fleet_lead_signed_out_880 --------------------------------------------------------------------------------------
# #880: a lead start that lands on Claude Code's sign-in screen marks the account signed out and retries once on another.

SIGN_IN = " Select login method:\n\n ❯ 1. Claude account with subscription\n"
READY = "READY\n"


def lead_signed_out(world, tmp_path, monkeypatch, screens, errors=()):
    """Accounts claude1, claude2; the screen read after start number n is screens[n-1]; start n raises HerdrError(errors[n-1]) when set."""
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    _three_accounts(world, monkeypatch)
    fleet.main(["on", "--accounts", "claude1,claude2"])
    n = [0]
    orig = world.fh.start_agent

    def start(*a, **k):
        n[0] += 1
        err = errors[n[0] - 1] if n[0] <= len(errors) else None
        if err:
            world.fh.calls.append(("start_agent", a[0], a[2]))
            raise world.fh.HerdrError(err, "blocked during startup")
        return orig(*a, **k)
    world.fh.start_agent = start
    world.fh.read_screen = lambda name, lines=40, source="visible": screens[min(max(n[0], 1), len(screens)) - 1]
    wt = tmp_path / "wt"; wt.mkdir(exist_ok=True)
    return wt


def workers(world):
    return json.loads((world.sd / "fleet.json").read_text())["workers"]


def run(world, wt):
    return fleet_lead.spawn_lead(world.sd, wt, "opus", env={"HOME": "/u"})


@pytest.mark.skipif(REAL, reason="scripted screens need the in-process fake")
def test_lead_signed_out_retries_on_another_account(world, tmp_path, monkeypatch, capsys):
    wt = lead_signed_out(world, tmp_path, monkeypatch, [SIGN_IN, READY]); capsys.readouterr()
    r = run(world, wt)
    out, err = capsys.readouterr()
    assert r["account"] == "claude2" and "BLOCKED" not in out
    assert "W1 account claude1 signed out: Claude Code sign-in screen; retrying on account claude2" in err
    assert fleet.signed_out_accounts(world.sd) == {"claude1"}
    assert (workers(world)["W1"]["state"], workers(world)["W2"]["state"]) == ("blocked", "ready")
    assert ("close_pane", "w6:p1") in world.fh.calls


@pytest.mark.skipif(REAL, reason="scripted screens need the in-process fake")
def test_lead_signed_out_twice_blocked_with_hint(world, tmp_path, monkeypatch, capsys):
    wt = lead_signed_out(world, tmp_path, monkeypatch, [SIGN_IN, SIGN_IN]); capsys.readouterr()
    with pytest.raises(SystemExit) as e:
        run(world, wt)
    lines = [x for x in capsys.readouterr().out.splitlines() if x.startswith("BLOCKED: ")]
    assert e.value.code == 3 and len(lines) == 1
    assert lines[0].startswith("BLOCKED: W2 account claude2 signed out: Claude Code sign-in screen; sign in once (")
    assert "claude, then /login), then rerun" in lines[0] and lines[0].endswith("; retried after W1 on claude1")
    assert fleet.signed_out_accounts(world.sd) == {"claude1", "claude2"}


@pytest.mark.skipif(REAL, reason="scripted screens need the in-process fake")
def test_lead_sign_in_screen_on_start_error(world, tmp_path, monkeypatch, capsys):
    wt = lead_signed_out(world, tmp_path, monkeypatch, [SIGN_IN, READY], errors=["agent_not_ready"]); capsys.readouterr()
    r = run(world, wt)
    out, err = capsys.readouterr()
    assert r["account"] == "claude2" and "startup:" not in out + err
    assert "W1 account claude1 signed out: Claude Code sign-in screen; retrying on account claude2" in err
    assert fleet.signed_out_accounts(world.sd) == {"claude1"}


@pytest.mark.skipif(REAL, reason="scripted screens need the in-process fake")
def test_lead_quoted_mark_is_not_signed_out(world, tmp_path, monkeypatch, capsys):
    wt = lead_signed_out(world, tmp_path, monkeypatch, ["see the docs: Select login method: ...\nREADY\n"]); capsys.readouterr()
    r = run(world, wt)
    assert r["id"] == "W1" and workers(world)["W1"]["state"] == "ready"
    assert fleet.signed_out_accounts(world.sd) == set()


# --- fleet_plan_lead_906 --------------------------------------------------------------------------------------------

SL_PLAN_LEAD = str(fleet_lead.SCRIPTS / "sl")


def _workers(env, ws):
    (env.sd / "fleet.json").write_text(json.dumps({"on": True, "workers": ws}))


def test_plan_brief_names_plan_and_steps():
    t = fleet_lead.plan_brief(Path("/r/b/docs/plans/p.md"), Path("/r/b"), "/s/sl")
    for s in ("/r/b/docs/plans/p.md", "`/s/sl orchestrator set ai --plan .superlite`, then `/s/sl fleet on --plan .superlite`",
              "Status: NEEDS_DECISION", "Never push, merge", "/s/sl fleet wait --wave", "/r/b/.superlite/simulators.txt"):
        assert s in t
    assert "backlog ship" not in t


def test_lead_argv_without_ship():
    a = fleet_lead.lead_argv("/s/sl", "opus", ship=False)
    assert "--allowedTools" not in a and "Bash(maxapp ship *)" not in a and "Bash(/s/sl backlog ship *)" not in a
    b = fleet_lead.lead_argv("/s/sl", "opus")
    assert "--allowedTools" in b and "Bash(maxapp ship *)" in b and "Bash(/s/sl backlog ship *)" in b


def test_start_refuses_missing_plan(env_plan_lead, capsys):
    assert fleet_lead.start_plan_lead(env_plan_lead.sd, str(env_plan_lead.a / ".." / "nope.md")) == (2, None)
    err = capsys.readouterr().err
    assert "error: --role lead --plan" in err and "not found" in err
    assert not env_plan_lead.calls["spawn"]


def test_start_refuses_outside_git(env_plan_lead, capsys, monkeypatch):
    monkeypatch.setattr(state, "git_root", lambda p: None)
    assert fleet_lead.start_plan_lead(env_plan_lead.sd, str(env_plan_lead.plan)) == (2, None)
    assert "not inside a git checkout" in capsys.readouterr().err


def test_start_refuses_own_worktree(env_plan_lead, capsys):
    p = env_plan_lead.a / "docs" / "plans" / "x.md"
    p.parent.mkdir(parents=True)
    p.write_text("x")
    assert fleet_lead.start_plan_lead(env_plan_lead.sd, str(p)) == (2, None)
    assert "this run's own worktree" in capsys.readouterr().err


def test_start_refuses_second_live_lead(env_plan_lead, capsys):
    w = {"role": "lead", "state": "busy", "lead_sd": str(env_plan_lead.b / ".superlite")}
    _workers(env_plan_lead, {"W1": w})
    assert fleet_lead.start_plan_lead(env_plan_lead.sd, str(env_plan_lead.plan)) == (2, None)
    assert f"error: W1 already leads {env_plan_lead.b}; stop it first: sl fleet stop W1" in capsys.readouterr().err
    _workers(env_plan_lead, {"W1": {**w, "state": "stopped"}})
    assert fleet_lead.start_plan_lead(env_plan_lead.sd, str(env_plan_lead.plan)) == (0, "W2")


def test_start_refuses_non_plan_without_brief(env_plan_lead, capsys):
    assert fleet_lead.start_plan_lead(env_plan_lead.sd, str(env_plan_lead.b)) == (2, None)
    assert "pass a plan file, or --brief F" in capsys.readouterr().err


def test_start_blocked_by_gate_writes_nothing(env_plan_lead, capsys, monkeypatch):
    monkeypatch.setattr(machine_load, "gate", lambda *a, **k: "memory pressure high")
    assert fleet_lead.start_plan_lead(env_plan_lead.sd, str(env_plan_lead.plan)) == (3, None)
    assert f"BLOCKED: lead for {env_plan_lead.b} not started: memory pressure high; rerun, or --over-limit" in capsys.readouterr().out
    assert not (env_plan_lead.b / ".superlite" / "briefs" / "lead.md").exists() and not env_plan_lead.calls["spawn"]
    monkeypatch.setattr(trees, "disk_gate", lambda p: ("refuse", "disk: 12 GB free"))
    assert fleet_lead.start_plan_lead(env_plan_lead.sd, str(env_plan_lead.plan)) == (3, None)
    assert f"BLOCKED: lead for {env_plan_lead.b} not started: 12 GB free" in capsys.readouterr().out
    assert not (env_plan_lead.b / ".superlite" / "briefs" / "lead.md").exists() and not env_plan_lead.calls["spawn"]


def test_start_writes_brief_and_sends(env_plan_lead, capsys):
    assert fleet_lead.start_plan_lead(env_plan_lead.sd, str(env_plan_lead.plan)) == (0, "W2")
    brief = env_plan_lead.b / ".superlite" / "briefs" / "lead.md"
    assert brief.read_text() == fleet_lead.plan_brief(env_plan_lead.plan.resolve(), env_plan_lead.b.resolve(), SL_PLAN_LEAD)
    _, _, kw = env_plan_lead.calls["spawn"][0]
    assert kw["plan"] == env_plan_lead.plan.resolve() and kw["ship"] is False
    assert env_plan_lead.calls["send"] == [(env_plan_lead.sd, "W2", str(brief), "lead-b")]
    b = env_plan_lead.b
    assert (f"W2 lead {b}: progress: sl fleet status; run state: sl status --plan {b}/.superlite; wait: sl fleet wait W2 "
            "--timeout 0 as a background command (no time limit; returns at DONE, NEEDS_DECISION or BLOCKED); answer: sl fleet send W2 --text T") in capsys.readouterr().out


def test_start_with_brief_sends_it_unchanged(env_plan_lead, tmp_path):
    f = tmp_path / "brief.md"
    f.write_text("do it")
    assert fleet_lead.start_plan_lead(env_plan_lead.sd, str(env_plan_lead.b), brief=str(f)) == (0, "W2")
    assert env_plan_lead.calls["send"][0][2] == str(f.resolve())
    assert (env_plan_lead.b / ".superlite" / "briefs" / "lead.md").read_text() == "do it"


def test_start_brief_not_sent_stops_lead(env_plan_lead, capsys, monkeypatch):
    def boom(*a):
        raise fleet.hc.HerdrError("x", "pane gone")
    monkeypatch.setattr(fleet_io, "send_brief", boom)
    assert fleet_lead.start_plan_lead(env_plan_lead.sd, str(env_plan_lead.plan)) == (3, None)
    assert env_plan_lead.calls["stop"] == [(env_plan_lead.sd, ["W2"])]
    assert "BLOCKED: W2 lead-b not sent (pane gone); lead stopped" in capsys.readouterr().out


def test_start_spawn_blocked_passes_exit(env_plan_lead, monkeypatch):
    def boom(*a, **k):
        raise SystemExit(3)
    monkeypatch.setattr(fleet_lead, "spawn_lead", boom)
    assert fleet_lead.start_plan_lead(env_plan_lead.sd, str(env_plan_lead.plan)) == (3, None)


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_spawn_lead_records_plan(world, tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    wt = tmp_path / "wt"
    wt.mkdir()
    fleet.main(["on", "--accounts", "claude1,claude3"])
    fleet_lead.spawn_lead(world.sd, wt, "opus", env={"HOME": "/u"}, plan="/r/b/p.md", ship=False)
    rec = json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]
    assert rec["plan"] == str(Path("/r/b/p.md").resolve())
    assert "--allowedTools" not in rec["launch"]["argv"]


# --- fleet_trust_plan_b87 -------------------------------------------------------------------------------------------

D = "Quick safety check\n > No, exit\n   Yes, I trust this folder\n"
needs_fake = pytest.mark.skipif(REAL, reason="scripts herdr replies")


def test_trust_open():
    assert fleet_cli._trust_open(D) is True
    assert fleet_cli._trust_open("Yes, I trust this folder\nREADY\n") is False
    assert fleet_cli._trust_open("READY\n") is False


def _worker(world):
    return json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]


@needs_fake
def test_trust_after_prime_accepted_and_prime_resent(world):
    fleet_cli.main(["on"])
    world.fh.screen, world.fh.screen_after, world.fh.prompt_state = D, "⏺ READY\n", "idle"
    assert fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)["id"] == "W1"
    calls = world.fh.calls
    name = next(c[1] for c in calls if c[0] == "start_agent")
    assert ("send_keys", name, ["Down", "Enter"]) in calls
    prompts = [c for c in calls if c[0] == "prompt"]
    assert len(prompts) == 2 and prompts[0][2] == prompts[1][2]
    assert _worker(world)["state"] == "ready"


@needs_fake
def test_trust_dialog_stays_open_names_it(world, capsys):
    fleet_cli.main(["on"])
    world.fh.screen = world.fh.screen_after = D
    world.fh.prompt_state = "idle"
    with pytest.raises(SystemExit) as e:
        fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert e.value.code == 3
    out = capsys.readouterr().out
    assert f"BLOCKED: W1 no READY: the folder trust dialog is still open in {world.proj}" in out
    assert "accept it once per account" in out
    assert _worker(world)["state"] == "blocked"


@needs_fake
def test_no_dialog_keeps_no_ready(world, capsys):
    fleet_cli.main(["on"])
    world.fh.screen = "nothing\n"
    world.fh.prompt_state = "idle"
    with pytest.raises(SystemExit) as e:
        fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert e.value.code == 3
    assert "BLOCKED: W1 no READY (pane 64 rows, 73 cols)" in capsys.readouterr().out
    assert not [c for c in world.fh.calls if c[0] == "send_keys"]


@needs_fake
def test_ready_with_trust_text_sends_no_keys(world):
    fleet_cli.main(["on"])
    world.fh.screen = "Yes, I trust this folder\nREADY\n"
    world.fh.prompt_state = "idle"
    assert fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)["id"] == "W1"
    assert not [c for c in world.fh.calls if c[0] == "send_keys"]
    assert len([c for c in world.fh.calls if c[0] == "prompt"]) == 1
    assert _worker(world)["state"] == "ready"


@needs_fake
def test_one_turn_role_accepts_trust_after_start(world):
    fleet_cli.main(["on"])
    world.fh.screen = D
    fleet_cli.spawn(world.sd, world.plan, "1", world.proj, role="fixer")
    calls = world.fh.calls
    names = [c[0] for c in calls]
    assert "prompt" not in names
    i = names.index("start_agent")
    keys = [c for c in calls[i:] if c[0] == "send_keys"]
    assert keys and keys[0][2] == ["Down", "Enter"]


@needs_fake
@pytest.mark.parametrize("flag,attr", [(["--for-dispatch"], "for_dispatch"), (["--for-review", "T1"], "for_review")])
def test_for_dispatch_resolves_run_folder(world, monkeypatch, flag, attr):
    fleet_cli.main(["on"])
    (world.sd / "stable.json").write_text(json.dumps({"plan": str(world.plan)}))
    seen = []
    monkeypatch.setattr(fleet_cli, attr, lambda sd, plan, *a, **k: seen.append(plan) or 0)
    fleet_cli.main(["spawn", *flag, "--plan", str(world.sd)])
    assert seen == [str(world.plan)]


@needs_fake
def test_run_folder_without_plan_is_exit_2(world, monkeypatch, capsys):
    fleet_cli.main(["on"])
    (world.sd / "prime.md").unlink(missing_ok=True)
    assert fleet_cli.main(["spawn", "--for-dispatch", "--plan", str(world.sd)]) == 2
    err = capsys.readouterr().err
    assert (f"error: --plan {world.sd} is a run folder with no plan file (stable.json, pool.json and plan.md name none); "
            "pass the plan file") in err
    assert not [c for c in world.fh.calls if c[0] == "start_agent"]
    assert not json.loads((world.sd / "fleet.json").read_text()).get("workers")


@needs_fake
def test_one_turn_role_failed_screen_read_does_not_block_spawn(world, monkeypatch):
    fleet_cli.main(["on"])

    def boom(*a, **k):
        raise fleet_cli.hc.HerdrError("read_failed", "no screen")

    monkeypatch.setattr(fleet_cli.hc, "read_screen", boom)
    assert fleet_cli.spawn(world.sd, world.plan, "1", world.proj, role="fixer")["id"] == "W1"


# --- from test_fleet_lead_brief_copy_1796.py ------------------------------------------------------------------
# #1796: `fleet spawn --role lead --brief F` also copies F to the lead's .superlite/briefs/lead.md.
@pytest.fixture
def env(tmp_path, monkeypatch):
    fleet._INFLIGHT.clear()
    a, b = tmp_path / "a", tmp_path / "b"
    for d in (a, b):
        (d / ".git").mkdir(parents=True)
    sd = a / ".superlite"
    sd.mkdir()
    (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {}}))
    plan = b / "docs" / "plans" / "p.md"
    plan.parent.mkdir(parents=True)
    plan.write_text("%% taskgraph\n# p\n")
    sent = []
    monkeypatch.setattr(fleet_lead, "spawn_lead", lambda *a, **k: {"id": "W2", "pane_id": "w6:p9", "lead_sd": str(b / ".superlite")})
    monkeypatch.setattr(fleet_io, "send_brief", lambda *a, **k: sent.append(a))
    monkeypatch.setattr(machine_load, "gate", lambda *a, **k: None)
    monkeypatch.setattr(trees, "disk_gate", lambda p: ("ok", "disk: fine"))
    yield sd, plan, b, tmp_path, sent, monkeypatch
    fleet._INFLIGHT.clear()


@pytest.mark.skipif(REAL, reason="spawn and send are faked in-process")
def test_given_brief_is_copied_and_sent(env, capsys):
    sd, plan, b, tmp, sent, _ = env
    f = tmp / "mybrief.md"
    f.write_text("# Lead brief: plan x\nbody\n")
    assert fleet_lead.start_plan_lead(sd, str(plan), brief=f) == (0, "W2")
    lead = b / ".superlite" / "briefs" / "lead.md"
    assert lead.read_bytes() == f.read_bytes()
    assert sent[0][2] == str(f.resolve())
    assert orchestrator.lead_brief_hash(b / ".superlite") is not None


@pytest.mark.skipif(REAL, reason="spawn and send are faked in-process")
def test_brief_already_in_place_is_not_copied(env):
    sd, plan, b, tmp, sent, _ = env
    lead = b / ".superlite" / "briefs" / "lead.md"
    lead.parent.mkdir(parents=True)
    lead.write_text("keep me\n")
    assert fleet_lead.start_plan_lead(sd, str(plan), brief=lead)[0] == 0
    assert lead.read_text() == "keep me\n"


@pytest.mark.skipif(REAL, reason="spawn and send are faked in-process")
def test_gate_refusal_writes_no_brief(env):
    sd, plan, b, tmp, sent, mp = env
    mp.setattr(trees, "disk_gate", lambda p: ("refuse", "disk: low"))
    f = tmp / "mybrief.md"
    f.write_text("x\n")
    assert fleet_lead.start_plan_lead(sd, str(plan), brief=f)[0] == 3
    assert not (b / ".superlite" / "briefs" / "lead.md").exists()


@pytest.mark.skipif(REAL, reason="spawn and send are faked in-process")
def test_without_brief_still_writes_plan_brief(env):
    sd, plan, b, tmp, sent, _ = env
    assert fleet_lead.start_plan_lead(sd, str(plan))[0] == 0
    assert (b / ".superlite" / "briefs" / "lead.md").read_text().startswith("# Lead brief: plan")


@pytest.mark.skipif(REAL, reason="spawn and send are faked in-process")
def test_hard_linked_brief_is_not_copied(env):
    import os
    sd, plan, b, tmp, sent, _ = env
    lead = b / ".superlite" / "briefs" / "lead.md"
    lead.parent.mkdir(parents=True)
    f = tmp / "linked.md"
    f.write_text("keep me\n")
    os.link(f, lead)
    assert fleet_lead.start_plan_lead(sd, str(plan), brief=f)[0] == 0
    assert lead.read_bytes() == b"keep me\n"


@pytest.mark.skipif(REAL, reason="spawn and send are faked in-process")
def test_brief_copy_lets_set_reopen_the_run(env, capsys, monkeypatch):
    sd, _plan, _b, tmp, sent, _ = env
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "sess-a")
    (tmp / "r").mkdir()
    main, wt, wsd, wplan = make_run(tmp / "r", brief="")
    wplan.write_text("%% taskgraph\n# p\n")
    (wsd / "briefs" / "lead.md").unlink(missing_ok=True)
    f = tmp / "mybrief.md"
    f.write_text("# Lead brief: plan x\nbody\n")
    monkeypatch.setattr(fleet_lead, "spawn_lead", lambda *a, **k: {"id": "W2", "pane_id": "w6:p9", "lead_sd": str(wsd)})
    assert fleet_lead.start_plan_lead(sd, str(wplan), brief=f) == (0, "W2")
    assert orchestrator.main(["set", "ai", "--plan", str(wsd)]) == 0
    orchestrator.end(wsd)
    capsys.readouterr()
    assert orchestrator.main(["set", "ai", "--plan", str(wsd)]) == 0
    assert "run reopened" in capsys.readouterr().out


@pytest.mark.skipif(REAL, reason="spawn and send are faked in-process")
def test_copy_does_not_write_through_links_on_lead_md(env):
    sd, plan, b, tmp, sent, _ = env
    old = tmp / "old.md"
    old.write_text("older caller brief\n")
    lead = b / ".superlite" / "briefs" / "lead.md"
    lead.parent.mkdir(parents=True)
    lead.hardlink_to(old)
    f = tmp / "mybrief.md"
    f.write_text("new brief\n")
    assert fleet_lead.start_plan_lead(sd, str(plan), brief=f)[0] == 0
    assert lead.read_text() == "new brief\n"
    assert old.read_text() == "older caller brief\n"
    lead.unlink()
    lead.symlink_to(old)
    assert fleet_lead.start_plan_lead(sd, str(plan), brief=f)[0] == 0
    assert not lead.is_symlink() and lead.read_text() == "new brief\n"
    assert old.read_text() == "older caller brief\n"
