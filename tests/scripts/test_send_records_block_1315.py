"""Every send records the block as sent: fleet send, remote send and the dispatch CLI call plan_tools.record_sent (#1315)."""
import json
import sys

import pytest

from helpers.fleet import plan_for, rw, fleet_remote_worker_world as world  # noqa: F401 (fixture)
from helpers import make_plan
import dispatch
from superlite.fleet import wire as _fleet_wire  # noqa: E402
import fleet_io as io
import plan_tools


@pytest.fixture
def calls(monkeypatch):
    log = []
    spy = lambda sd, plan, ids: log.append(("record", sd, plan, ids))  # noqa: E731
    from superlite.orchestrator import plan_ops
    # another test file may re-register sys.modules["plan_tools"]; patch every copy a send path can hold
    for mod in {id(m): m for m in (plan_tools, plan_ops, io.pt, rw.pt, sys.modules["plan_tools"])}.values():
        monkeypatch.setattr(mod, "record_sent", spy, raising=False)
    return log


def local_send(tmp_path, monkeypatch, deliver):
    sd = tmp_path / "sd"; sd.mkdir()
    (sd / "fleet.json").write_text(json.dumps({"on": True, "label": "l", "workspace_id": "w", "root_pane": "w:p1", "accounts": ["c"], "next": 2,
        "workers": {"W1": {"name": "n", "pane_id": "w:p1", "account": "c", "agent": "superlite:implementer", "tier": "sonnet", "state": "ready", "task": None, "started": 1}}}))
    monkeypatch.setattr(_fleet_wire, "task_message", lambda *a, **k: "msg")
    monkeypatch.setattr(_fleet_wire, "_deliver", deliver)
    for mod, name in ((_fleet_wire, "_busy"), (_fleet_wire, "pane_label"), (_fleet_wire, "pane_title"), (io, "_tel_dispatch")):
        monkeypatch.setattr(mod, name, lambda *a, **k: None)
    return sd


def test_fleet_send_records_after_delivery(tmp_path, monkeypatch, calls):
    sd = local_send(tmp_path, monkeypatch, lambda *a, **k: calls.append(("deliver",)))
    plan = tmp_path / "p.md"
    io.send(sd, plan, "W1", ["T1"], "/sl/sl", "/sl")
    assert calls == [("deliver",), ("record", sd, str(plan), ["T1"])]


def test_fleet_send_failed_delivery_records_nothing(tmp_path, monkeypatch, calls):
    def boom(*a, **k):
        raise OSError("no pane")
    sd = local_send(tmp_path, monkeypatch, boom)
    with pytest.raises(OSError):
        io.send(sd, tmp_path / "p.md", "W1", ["T1"], "/sl/sl", "/sl")
    assert calls == []


def test_remote_send_task_records(world, monkeypatch, calls):  # noqa: F811
    plan = plan_for(world)
    plan.write_text(plan.read_text().replace("### T3", "### T1"))
    rw.spawn(world.sd, "implementer", "sonnet", world.proj, "box", task="T1", plan=str(plan))
    real = rw._prompt
    monkeypatch.setattr(rw, "_prompt", lambda *a, **k: (real(*a, **k), calls.append(("prompt",))))
    rw.send_task(world.sd, "W1", str(plan), ["T1"], str(rw.SUPERLITE_ROOT) + "/sl")
    assert calls == [("prompt",), ("record", world.sd, str(plan), ["T1"])]


def run_folder(tmp_path, monkeypatch):
    plan = make_plan(tmp_path, [{"id": "T1"}, {"id": "T2"}])
    sd = tmp_path / ".superlite"; sd.mkdir()
    (sd / "pool.json").write_text(json.dumps({"agents": []}))
    (sd / "progress.md").write_text("")
    (sd / "stable.json").write_text(json.dumps({"stable": ["T1", "T2"]}))  # the lint baseline: a run folder lint reads
    monkeypatch.setattr(dispatch, "disk_check", lambda sd_: "ok")
    monkeypatch.setattr(dispatch, "reap_trees", lambda *a, **k: [])
    import orchestrator
    monkeypatch.setattr(orchestrator, "require", lambda *a, **k: 0)
    return plan, sd


def argv(plan, sd):
    return ["--plan", str(plan), "--pool", str(sd / "pool.json"), "--ledger", str(sd / "progress.md"), "--batch", "1"]


def test_dispatch_cli_records_offered_tasks(tmp_path, monkeypatch, calls, capsys):
    plan, sd = run_folder(tmp_path, monkeypatch)
    assert dispatch.main(argv(plan, sd)) == 0
    firsts = [ln.split()[0] for ln in capsys.readouterr().out.splitlines() if ln.startswith("T")]
    offered = [t for first in firsts for t in first.split(",") if t != "T0"]
    assert sorted(offered) == ["T1", "T2"]
    assert calls == [("record", plan_tools.stable_root(str(plan.resolve())) / ".superlite", str(plan.resolve()), offered)]


def test_dispatch_cli_leaves_synthetic_wave0_out(tmp_path, monkeypatch, calls, capsys):
    plan, sd = run_folder(tmp_path, monkeypatch)
    monkeypatch.setattr(dispatch, "run", lambda *a, **k: ([("T0", "wave0 tier=haiku"), ("T1,T2", "fresh tier=sonnet")], {}))
    assert dispatch.main(argv(plan, sd)) == 0
    assert "T0 wave0" in capsys.readouterr().out
    assert calls == [("record", plan_tools.stable_root(str(plan.resolve())) / ".superlite", str(plan.resolve()), ["T1", "T2"])]


def test_dispatch_cli_outside_a_run_writes_nothing(tmp_path, monkeypatch, calls):
    plan, sd = run_folder(tmp_path, monkeypatch)
    (sd / "stable.json").unlink()
    ledger_dir = tmp_path / "elsewhere"; ledger_dir.mkdir()
    (ledger_dir / "progress.md").write_text("")
    args = ["--plan", str(plan), "--pool", str(sd / "pool.json"), "--ledger", str(ledger_dir / "progress.md"), "--batch", "1"]
    assert dispatch.main(args) == 0
    assert calls == []
    assert not list(tmp_path.rglob("sent.json*"))


def test_dispatch_run_records_nothing(tmp_path, monkeypatch, calls):
    plan, sd = run_folder(tmp_path, monkeypatch)
    lines, _ = dispatch.run(str(plan), str(sd / "pool.json"), str(sd / "progress.md"), batch=1, gate=False)
    assert lines and calls == []


def test_send_then_lint_stable_end_to_end(tmp_path, monkeypatch):
    """Real record_sent: a block edited before the send is no FROZEN after it; one edited after is."""
    from helpers import pt
    p = make_plan(tmp_path, [{"id": "T1", "time": 2}, {"id": "T2", "time": 2}])
    assert "FROZEN" not in pt("lint", "--stable", "--plan", p).out
    owns = "**Owns:** src/pkg/t1.py, tests/test_t1.py\n"
    p.write_text(p.read_text(encoding="utf-8").replace(owns, owns + "**Notes:** before send\n"), encoding="utf-8")
    sd = tmp_path / ".superlite"
    sd.mkdir(exist_ok=True)
    (sd / "fleet.json").write_text(json.dumps({"on": True, "label": "l", "workspace_id": "w", "root_pane": "w:p1", "accounts": ["c"], "next": 2,
        "workers": {"W1": {"name": "n", "pane_id": "w:p1", "account": "c", "agent": "superlite:implementer", "tier": "sonnet", "state": "ready", "task": None, "started": 1}}}))
    monkeypatch.setattr(_fleet_wire, "task_message", lambda *a, **k: "msg")
    monkeypatch.setattr(_fleet_wire, "_deliver", lambda *a, **k: None)
    for name in ("_busy", "pane_label", "pane_title", "_tel_dispatch"):
        monkeypatch.setattr(io, name, lambda *a, **k: None)
    io.send(sd, p, "W1", ["T1"], "/sl/sl", "/sl")
    record = json.loads((sd / "sent.json").read_text(encoding="utf-8"))["T1"]
    assert record["block"] == plan_tools.block_hash(plan_tools.Plan.load(str(p)).by_id["T1"])
    (sd / "progress.md").write_text("# Progress ledger\n\n- unblocked: dispatched T1 \n", encoding="utf-8")
    assert "FROZEN" not in pt("lint", "--stable", "--plan", p).out
    p.write_text(p.read_text(encoding="utf-8").replace("before send", "after send"), encoding="utf-8")
    assert "FROZEN: T1 block changed after dispatch" in pt("lint", "--stable", "--plan", p).out
