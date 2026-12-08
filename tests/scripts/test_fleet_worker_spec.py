# tests/scripts/test_fleet_worker_spec.py: fleet.worker_spec, the account filter and T3 workers in the counts (T9)
import json
import pytest
from test_fleet import REAL, fleet, world  # noqa: F401  (world is a fixture; the import also sets sys.path)
from test_fleet_for_dispatch import dwld, _go  # noqa: F401  (fixtures)
import fleet_io  # noqa: E402
import worker_backend  # noqa: E402

KEYS = {"wid", "name", "account", "cdir", "shared", "agent", "model", "effort", "launch", "argv", "wenv", "cwd", "record", "names", "note", "prime", "solo", "pool_tier", "tail"}
HEAD = ["--agent", "superlite:implementer", "--model", "sonnet", "--effort", "medium", "--strict-mcp-config", "--no-chrome", "--disable-slash-commands", "--allowedTools"]
TAIL = ["--disallowedTools", "AskUserQuestion", "Bash(git checkout *)", "Bash(git restore *)", "Bash(git stash)", "Bash(git stash *)", "Artifact", "ArtifactComments", "ArtifactData", "ListAgents", "ReadNotifications", "ReportFindings"]


def test_worker_spec_keys_and_values(world):
    s = fleet.worker_spec(world.sd, world.plan, None, world.proj, {}, {"HOME": "/u"}, "implementer", None)
    assert set(s) == KEYS
    assert (s["wid"], s["name"], s["account"], s["cdir"], s["shared"]) == ("W1", "sl-proj-main-w1", "claude3", "/u/.claude-account3", "claude3")
    assert (s["agent"], s["model"], s["effort"], s["prime"], s["solo"], s["pool_tier"], s["tail"], s["names"], s["note"]) == ("superlite:implementer", "sonnet", "medium", "prime.md", False, "sonnet", "", [], "")
    assert s["cwd"] == str(world.proj) and s["record"]["launch"] == {"argv": s["argv"], "env": s["wenv"], "cwd": s["cwd"]}


def test_choose_account_instances_filter(world):
    got = fleet.choose_account(world.sd, "sonnet", {"HOME": "/u"}, instances={"c1": "/u/.claude-account1"})
    assert got == ("claude1", "/u/.claude-account1", "claude1")
    assert fleet.choose_account(world.sd, "sonnet", {"HOME": "/u"})[0] == "claude3"


def test_choose_account_no_instance_blocked(world, capsys):
    with pytest.raises(SystemExit) as e:
        fleet.choose_account(world.sd, "sonnet", {"HOME": "/u"}, instances={"c9": "/u/.claude-account9"})
    assert e.value.code == 3 and "BLOCKED: no account with headroom" in capsys.readouterr().out


def test_retry_account_keeps_instances(world):
    assert fleet._retry_account(world.sd, "sonnet", {"HOME": "/u"}, "claude1", instances={"c1": "/u/.claude-account1"})[0] == "claude1"


def test_spawn_unchanged_after_extraction(world):
    fleet.main(["on", "--accounts", "claude1,claude3"])
    fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    w = json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]
    argv = w["launch"]["argv"]
    if not REAL:  # the seam check (SUPERLITE_REAL=1) runs the real herdr_client: no in-process call list
        start = next(c for c in world.fh.calls if c[0] == "start_agent")
        assert start[1] == "sl-proj-main-w1" and start[2] == argv
    assert argv[:10] == HEAD and argv[10].startswith("Read(//") and argv[11:] == TAIL
    assert {k: v for k, v in w.items() if k not in ("launch", "run_config")} == {"name": "sl-proj-main-w1", "account": "claude3", "agent": "superlite:implementer", "tier": "sonnet", "model": "sonnet", "state": "ready", "task": None, "role": "implementer", "one_turn": False, "pane_id": "w6:p1"}
    assert w["launch"]["env"]["CLAUDE_CONFIG_DIR"] == "/u/.claude-account3" and w["launch"]["env"]["SUPERLITE_FLEET_WORKER"] == "W1"


def test_own_counts_t3_threads(world, monkeypatch):
    fleet.main(["on"])
    data = json.loads((world.sd / "fleet.json").read_text())
    data["workers"]["W5"] = {"backend": "t3", "thread": "thr-1", "state": "busy", "account": "claude1"}
    (world.sd / "fleet.json").write_text(json.dumps(data))
    seen = []
    monkeypatch.setattr(worker_backend, "live_by_account", lambda own, client=None: seen.append(set(own)) or {})
    fleet.choose_account(world.sd, "sonnet", {"HOME": "/u"})
    assert "thr-1" in seen[0]


def test_baseline_reads_t3_entries(dwld, monkeypatch):  # noqa: F811
    fleet.main(["on"]); fleet.spawn(dwld.sd, dwld.plan, "sonnet", dwld.proj)
    p = dwld.sd / "pool.json"; d = json.loads(p.read_text()); d["agents"][0]["backend"] = "t3"; p.write_text(json.dumps(d))
    monkeypatch.setattr(fleet_io, "baseline_k", lambda sd, wid: 14.4, raising=False)
    assert _go(dwld) == 0
    assert json.loads(p.read_text())["agents"][0]["baseline_k"] == 14.4
