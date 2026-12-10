"""Opus implementer tier: `Model: opus` routing, the one-shot `routing.py retry`, history rows and the fleet argv."""
from __future__ import annotations

import json
import sys

from helpers.workflow import setup_run
from helpers import SCRIPTS, run
from test_routing import ROUTING, mixed, tiers
from helpers.workflow import mech_plan, routing_plan as plan

sys.path.insert(0, str(SCRIPTS))
import fleet_roles  # noqa: E402
import history  # noqa: E402
import routing  # noqa: E402

CONFIG = SCRIPTS.parent / "config" / "routing.json"
RETRY_LINE = "{t} retry -> tier=opus agent=superlite:implementer-opus (one Opus attempt; a second failure goes to a fixer)"


def design(tid, model, kind="design"):
    return (f"### {tid} task {tid.lower()} · Complexity 3 · Est. context 30k\n**Owns:** src/pkg/{tid.lower()}.py, tests/test_{tid.lower()}.py\n"
            f"**Est. time:** 3 min\n**Kind:** {kind}\n**Model:** {model}\n**Components:** 3\n**LOC owned:** 300\n**Tests:** slow\n\n")


def mech(tid, model, mins=1.5):
    return (f"### {tid} task {tid.lower()} · Complexity 3 · Est. context 30k\n**Owns:** src/pkg/{tid.lower()}.py, tests/test_{tid.lower()}.py\n"
            f"**Est. time:** {mins} min\n**Kind:** mechanical\n**Model:** {model}\n**Components:** 1\n**LOC owned:** 60\n**Tests:** fast\n"
            f"Tests: `test_{tid.lower()}` asserts `{tid.lower()}(2) == 4`.\n\n")


def test_config_has_opus_tier():
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    assert cfg["tiers"]["opus"] == {"agent": "superlite:implementer-opus", "prime": "slim", "max_tasks": 20, "max_context_k": 80, "max_idle_min": 50}
    assert cfg["default_tier"] == "sonnet"
    assert cfg["rules"] == [{"tier": "haiku", "when": {"mechanical": True, "critical_path": False}}, {"tier": "sonnet", "when": {}}]


def test_model_opus_routes_opus(tmp_path):
    p = plan(tmp_path, [design("T1", "sonnet"), design("T2", "opus")], [])
    assert tiers(p) == {"T1": "sonnet", "T2": "opus"}
    assert routing.tier_agent(routing.load_cfg(), "opus") == "superlite:implementer-opus"


def _ft(**kw):
    base = {"task": "T1", "band": "design-m-slow", "kind": "design", "model": "opus", "focus": set(), "critical_path": False, "mechanical": False}
    return {**base, **kw}


def test_model_opus_bypasses_rules_and_stats_gate():
    cfg = routing.load_cfg()
    stats = {"bands_by_tier": {"opus|design-m-slow": {"n": 10, "ftp_rate": 0.1}, "sonnet|design-m-slow": {"n": 10, "ftp_rate": 0.9}}}
    gated: list = []
    assert routing.pick_tier(_ft(), cfg, stats, gated) == "opus"
    assert gated == []
    assert routing.pick_tier(_ft(critical_path=True), cfg, stats) == "opus"
    no_opus = {**cfg, "tiers": {k: v for k, v in cfg["tiers"].items() if k != "opus"}}
    assert routing.pick_tier(_ft(), no_opus, stats) == "sonnet"


def test_model_opus_on_mechanical_routes_as_today(tmp_path):
    p = plan(tmp_path, [mech("T1", "opus"), design("T9", "sonnet").replace("3 min", "6 min")], [])
    assert tiers(p) == {"T1": "haiku", "T9": "sonnet"}


def test_model_haiku_on_critical_path_stays_sonnet(tmp_path):
    p = plan(tmp_path, [design("T1", "haiku"), mech("T2", "haiku")], [("T1", "T2")])
    assert tiers(p) == {"T1": "sonnet", "T2": "sonnet"}


def test_model_sonnet_mechanical_routes_haiku(tmp_path):
    p = plan(tmp_path, [mech("T1", "sonnet"), design("T9", "sonnet").replace("3 min", "6 min")], [])
    assert tiers(p)["T1"] == "haiku"


def retry(p, tid, *extra, cwd):
    return run(ROUTING, "retry", "--task", tid, "--plan", p, *extra, cwd=cwd)


def test_retry_moves_task_to_opus_once(tmp_path):
    p = mixed(tmp_path)
    assert routing.read_tiers(str(p))["T2"] == "sonnet"
    cp = retry(p, "T2", cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert cp.out.strip() == RETRY_LINE.format(t="T2")
    log = (tmp_path / ".superlite" / "incidents.jsonl").read_text(encoding="utf-8")
    assert "opus-retry T2: BLOCKED or red after DONE" in log
    assert routing.retried_tasks(str(p)) == {"T2"}
    assert routing.read_tiers(str(p))["T2"] == "opus"
    assert routing.read_tiers(str(p))["T1"] == "sonnet"
    cp = retry(p, "T2", "--reason", "red again", cwd=tmp_path)
    assert cp.returncode == 2
    assert "T2 already had its Opus retry; send it to a fixer (fixing.md)" in cp.both
    assert cp.out == ""


def test_retry_reason_is_logged(tmp_path):
    p = mixed(tmp_path)
    assert retry(p, "T4", "--reason", "BLOCKED: needs design", cwd=tmp_path).returncode == 0
    assert "opus-retry T4: BLOCKED: needs design" in (tmp_path / ".superlite" / "incidents.jsonl").read_text(encoding="utf-8")


def test_retry_refuses_other_tiers(tmp_path):
    p = mech_plan(tmp_path, 1)
    cp = retry(p, "T1", cwd=tmp_path)
    assert cp.returncode == 2
    assert "T1 runs on haiku; use routing miss" in cp.both
    assert routing.retried_tasks(str(p)) == set()
    q = tmp_path / "o"
    q.mkdir()
    p2 = plan(q, [design("T1", "opus")], [])
    cp = retry(p2, "T1", cwd=q)
    assert cp.returncode == 2
    assert "T1 already runs on opus; send it to a fixer (fixing.md)" in cp.both
    assert routing.retried_tasks(str(p2)) == set()


def test_retry_unknown_task_exits_2(tmp_path):
    p = mixed(tmp_path)
    cp = retry(p, "T7", cwd=tmp_path)
    assert cp.returncode == 2
    assert "T7" in cp.err


def test_history_logs_opus(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    p = mech_plan(tmp_path, 2)
    sl = setup_run(tmp_path)
    assert retry(p, "T9", cwd=tmp_path).returncode == 0
    rows = {r["task"]: r for r in history.run_rows(p, sl)}
    assert rows["T9"]["tier"] == "opus"
    f = tmp_path / "bench.json"
    f.write_text(json.dumps({"tasks": [{"task": "T1", "model": "opus"}, {"task": "T2", "model": "haiku"}, {"task": "T3", "model": "sonnet"}]}), encoding="utf-8")
    assert [r["tier"] for r in history.import_file(f)] == ["opus", "haiku", "sonnet"]


def test_fleet_opus_argv():
    r = fleet_roles.launch("implementer", "opus", routing.load_cfg())
    assert r["argv"][:6] == ["--agent", "superlite:implementer-opus", "--model", "opus", "--effort", "medium"]
