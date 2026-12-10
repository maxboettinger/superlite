# tests/scripts/test_fleet_lead_brief_copy_1796.py
import json
import pytest
from test_fleet import REAL, fleet  # noqa: F401
import fleet_lead as fl  # noqa: E402

pytestmark = pytest.mark.skipif(REAL, reason="spawn and send are faked in-process")


@pytest.fixture
def env(tmp_path, monkeypatch):
    import fleet_io, machine_load, trees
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
    monkeypatch.setattr(fl, "spawn_lead", lambda *a, **k: {"id": "W2", "pane_id": "w6:p9", "lead_sd": str(b / ".superlite")})
    monkeypatch.setattr(fleet_io, "send_brief", lambda *a, **k: sent.append(a))
    monkeypatch.setattr(machine_load, "gate", lambda *a, **k: None)
    monkeypatch.setattr(trees, "disk_gate", lambda p: ("ok", "disk: fine"))
    yield sd, plan, b, tmp_path, sent, monkeypatch
    fleet._INFLIGHT.clear()


def test_given_brief_is_copied_and_sent(env, capsys):
    import orchestrator
    sd, plan, b, tmp, sent, _ = env
    f = tmp / "mybrief.md"
    f.write_text("# Lead brief: plan x\nbody\n")
    assert fl.start_plan_lead(sd, str(plan), brief=f) == (0, "W2")
    lead = b / ".superlite" / "briefs" / "lead.md"
    assert lead.read_bytes() == f.read_bytes()
    assert sent[0][2] == str(f.resolve())
    assert orchestrator.lead_brief_hash(b / ".superlite") is not None


def test_brief_already_in_place_is_not_copied(env):
    sd, plan, b, tmp, sent, _ = env
    lead = b / ".superlite" / "briefs" / "lead.md"
    lead.parent.mkdir(parents=True)
    lead.write_text("keep me\n")
    assert fl.start_plan_lead(sd, str(plan), brief=lead)[0] == 0
    assert lead.read_text() == "keep me\n"


def test_gate_refusal_writes_no_brief(env):
    import trees
    sd, plan, b, tmp, sent, mp = env
    mp.setattr(trees, "disk_gate", lambda p: ("refuse", "disk: low"))
    f = tmp / "mybrief.md"
    f.write_text("x\n")
    assert fl.start_plan_lead(sd, str(plan), brief=f)[0] == 3
    assert not (b / ".superlite" / "briefs" / "lead.md").exists()


def test_without_brief_still_writes_plan_brief(env):
    sd, plan, b, tmp, sent, _ = env
    assert fl.start_plan_lead(sd, str(plan))[0] == 0
    assert (b / ".superlite" / "briefs" / "lead.md").read_text().startswith("# Lead brief: plan")


def test_hard_linked_brief_is_not_copied(env):
    import os
    sd, plan, b, tmp, sent, _ = env
    lead = b / ".superlite" / "briefs" / "lead.md"
    lead.parent.mkdir(parents=True)
    f = tmp / "linked.md"
    f.write_text("keep me\n")
    os.link(f, lead)
    assert fl.start_plan_lead(sd, str(plan), brief=f)[0] == 0
    assert lead.read_bytes() == b"keep me\n"


def test_brief_copy_lets_set_reopen_the_run(env, capsys, monkeypatch):
    import orchestrator
    from test_orchestrator_end_archive_843 import make_run
    sd, _plan, _b, tmp, sent, _ = env
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "sess-a")
    (tmp / "r").mkdir()
    main, wt, wsd, wplan = make_run(tmp / "r", brief="")
    wplan.write_text("%% taskgraph\n# p\n")
    (wsd / "briefs" / "lead.md").unlink(missing_ok=True)
    f = tmp / "mybrief.md"
    f.write_text("# Lead brief: plan x\nbody\n")
    monkeypatch.setattr(fl, "spawn_lead", lambda *a, **k: {"id": "W2", "pane_id": "w6:p9", "lead_sd": str(wsd)})
    assert fl.start_plan_lead(sd, str(wplan), brief=f) == (0, "W2")
    assert orchestrator.main(["set", "ai", "--plan", str(wsd)]) == 0
    orchestrator.end(wsd)
    capsys.readouterr()
    assert orchestrator.main(["set", "ai", "--plan", str(wsd)]) == 0
    assert "run reopened" in capsys.readouterr().out


def test_copy_does_not_write_through_links_on_lead_md(env):
    sd, plan, b, tmp, sent, _ = env
    old = tmp / "old.md"
    old.write_text("older caller brief\n")
    lead = b / ".superlite" / "briefs" / "lead.md"
    lead.parent.mkdir(parents=True)
    lead.hardlink_to(old)
    f = tmp / "mybrief.md"
    f.write_text("new brief\n")
    assert fl.start_plan_lead(sd, str(plan), brief=f)[0] == 0
    assert lead.read_text() == "new brief\n"
    assert old.read_text() == "older caller brief\n"
    lead.unlink()
    lead.symlink_to(old)
    assert fl.start_plan_lead(sd, str(plan), brief=f)[0] == 0
    assert not lead.is_symlink() and lead.read_text() == "new brief\n"
    assert old.read_text() == "older caller brief\n"
