# tests/scripts/test_fleet_restore_ready_1620.py: restore leaves a lead's ready workers to the lead (#1620)
import pytest

from test_fleet_restore_577 import SL, fr, idle_agent, w, worker  # noqa: F401
import fleet  # noqa: E402
import fleet_report  # noqa: E402

LEFT = "left to its lead (ready when Herdr restarted; not relaunched)"


def lead_world(w, sub):
    lsd = w.sd.parent / "wt" / ".superlite"
    w.save({"W1": worker(name="sl-a-lead", role="lead", agent="lead", lead_sd=str(lsd), session="ls1", pane_id="w6:p1")})
    w.save(sub, sd=lsd)
    fleet._register_pool(lsd, "W2", "sonnet", "a")
    return lsd


def starts(w, name):
    return [c for c in w.fake.calls if c[0] == "start_agent" and c[1] == name]


def lead_prompt(w):
    return next(c for c in w.fake.calls if c[0] == "prompt" and c[1] == "sl-a-lead")[2]


def test_lead_ready_worker_left(w):
    lsd = lead_world(w, {"W2": worker(name="sl-a-w2", state="ready", task=None, session="s2", pane_id="w6:p2"), "W3": worker(name="sl-a-w3", pane_id="w6:p3", session="s3")})
    lead_pool_before = (lsd / "pool.json").read_text()
    lines, blocked = w.run()
    assert not blocked and f"W1 W2 {LEFT}" in lines
    rec = w.data(lsd)["workers"]["W2"]
    assert (rec["state"], rec["dead"], rec["was"]) == ("stopped", True, "ready")
    assert "W2" not in (lsd / "pool.json").read_text() and "W2" in lead_pool_before
    assert starts(w, "sl-a-w2") == []
    p = lead_prompt(w)
    wave = f"re-arm: {SL} fleet wait --wave --timeout 540s --plan {lsd}"
    note = "Not relaunched (ready when Herdr restarted): W2."
    assert p.index(wave) < p.index(note) < p.index(fr.LEAD_TAIL)


def test_lead_dead_ready_worker_stays(w):
    lsd = lead_world(w, {"W2": worker(name="sl-a-w2", state="stopped", dead=True, was="ready", task=None, session="s2")})
    before = w.data(lsd)["workers"]["W2"]
    lines, _ = w.run()
    assert f"W1 W2 {LEFT}" in lines and w.data(lsd)["workers"]["W2"] == before and starts(w, "sl-a-w2") == []


def test_main_ready_worker_relaunched(w):
    w.save({"W4": worker(name="sl-a-w4", state="ready", task=None, session="s4", pane_id="w6:p1")})
    lines, _ = w.run()
    assert lines[0].startswith("W4 restored pane=") and lines[0].endswith("ready")


def test_no_left_line_without_ready(w):
    lead_world(w, {"W3": worker(name="sl-a-w3", pane_id="w6:p3", session="s3")})
    w.run()
    assert "Not relaunched" not in lead_prompt(w)


def test_lead_prompt_pins_hold(w):
    lead_world(w, {"W2": worker(name="sl-a-w2", state="ready", task=None, session="s2", pane_id="w6:p2")})
    w.run()
    p = lead_prompt(w)
    assert p.startswith(fr.LEAD_CONTINUE) and p.endswith(fr.LEAD_TAIL + "\n\n" + fleet_report.LEAD_WORK)


def ready_live(w, monkeypatch, drift):
    lsd = lead_world(w, {"W2": worker(name="sl-a-w2", state="ready", task=None, session="s2", pane_id="w6:p2")})
    monkeypatch.setattr(fr, "_drift", lambda pane, argv: drift)
    w.fake.agents = [idle_agent(pane="p8", session="s2", name="sl-a-w2")]
    w.fake.panes.add("p8")
    return lsd


def test_lead_ready_live_kept(w, monkeypatch):
    lsd = ready_live(w, monkeypatch, [])
    before = w.data(lsd)["workers"]["W2"]
    lines, blocked = w.run()
    assert not blocked and "W1 W2 kept (ready; its agent is live in pane p8)" in lines
    assert w.data(lsd)["workers"]["W2"] == before
    assert ("close_pane", "p8") not in w.fake.calls and starts(w, "sl-a-w2") == []
    assert "Not relaunched" not in lead_prompt(w)


@pytest.mark.parametrize("drift", [["--agent"], None])
def test_lead_ready_bare_closed(w, monkeypatch, drift):
    lsd = ready_live(w, monkeypatch, drift)
    lines, _ = w.run()
    assert f"W1 W2 {LEFT}" in lines and ("close_pane", "p8") in w.fake.calls
    rec = w.data(lsd)["workers"]["W2"]
    assert (rec["state"], rec["dead"], rec["was"]) == ("stopped", True, "ready")
    assert "Not relaunched (ready when Herdr restarted): W2." in lead_prompt(w)


def test_lead_ready_other_run_untouched(w):
    other = {**worker()["launch"], "env": {"SUPERLITE_STATE_DIR": str(w.sd.parent / "elsewhere" / ".superlite")}}
    lsd = lead_world(w, {"W4": worker(name="sl-a-w4", state="ready", task=None, session="s4", pane_id="w6:p4", launch=other)})
    fleet._register_pool(lsd, "W4", "sonnet", "a")
    rec, pool = w.data(lsd)["workers"]["W4"], (lsd / "pool.json").read_text()
    lines, _ = w.run()
    assert not any("W4" in x for x in lines)
    assert w.data(lsd)["workers"]["W4"] == rec and (lsd / "pool.json").read_text() == pool


def test_lead_dead_ready_live_record_back(w, monkeypatch):
    lsd = lead_world(w, {"W2": worker(name="sl-a-w2", state="stopped", dead=True, was="ready", task=None, session="s2", pane_id="w6:p2")})
    monkeypatch.setattr(fr, "_drift", lambda pane, argv: [])
    w.fake.agents = [idle_agent(pane="p8", session="s2", name="sl-a-w2")]
    w.fake.panes.add("p8")
    lines, _ = w.run()
    assert "W1 W2 kept (ready; its agent is live in pane p8)" in lines
    rec = w.data(lsd)["workers"]["W2"]
    assert (rec["state"], rec["pane_id"], rec.get("dead"), rec.get("was")) == ("ready", "p8", None, None)
    assert "W2" in (lsd / "pool.json").read_text()
