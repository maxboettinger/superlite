# tests/scripts/test_fleet_restore_rearm_1584.py: the re-arm lines of sl fleet restore fit the fleet and name the session (#1584, #1603)
import sys

from test_fleet_restore_577 import SL, fr, w, worker, idle_agent  # noqa: F401
import fleet_io  # noqa: E402

OWNER = "abcdef1234"


def lead_rec(lsd):
    return worker(name="sl-a-lead", role="lead", agent="lead", lead_sd=str(lsd), session="ls1", pane_id="w6:p1")


def test_leads_only_no_wave(w):
    lsd = w.sd.parent / "wt" / ".superlite"
    w.save({"W1": lead_rec(lsd)})
    w.save({}, sd=lsd)
    lines, _ = w.run()
    assert f"re-arm: {SL} backlog run" in lines
    assert not any("fleet wait --wave" in x for x in lines)


def test_lead_prompt_has_no_owner_line(w):
    lsd = w.sd.parent / "wt" / ".superlite"
    w.save({"W1": lead_rec(lsd)}, owner_session=OWNER)
    w.save({"W2": worker(name="sl-a-w2", pane_id="w6:p2", session="s2")}, sd=lsd)
    w.run()
    prompt = next(c for c in w.fake.calls if c[0] == "prompt" and c[1] == "sl-a-lead")[2]
    assert "re-arm by:" not in prompt


def test_worker_and_lead_both(w):
    lsd = w.sd.parent / "wt" / ".superlite"
    w.save({"W1": lead_rec(lsd), "W2": worker(name="sl-a-w2", pane_id="w6:p2", session="s2")})
    w.save({}, sd=lsd)
    lines, _ = w.run()
    assert f"re-arm: {SL} fleet wait W2 --wave --timeout 540s --plan {w.sd}" in lines and f"re-arm: {SL} backlog run" in lines


def test_wave_line_explicit_unit(w):
    lines, _ = w.run()
    assert f"re-arm: {SL} fleet wait --wave --timeout 540s --plan {w.sd}" in lines
    assert fleet_io.parse_timeout(fr.WAIT) == 540000


def by_line(lines):
    return [x for x in lines if x.startswith("re-arm by:")]


def test_owner_in_pane(w, monkeypatch):
    monkeypatch.delenv("SUPERLITE_SESSION_ID", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    w.save({"W1": worker()}, owner_session=OWNER)
    w.fake.agents = [{"name": "me", "pane_id": "w9:p1", "agent_session": {"kind": "id", "value": OWNER}}]
    lines, _ = w.run()
    i = next(k for k, x in enumerate(lines) if x.startswith("re-arm:"))
    assert lines[i - 1] == "re-arm by: session abcdef12 in pane w9:p1" and by_line(lines) == [lines[i - 1]]
    assert fr._owner_line(w.sd, w.fake) == "re-arm by: session abcdef12 in pane w9:p1"


def test_owner_no_live_pane(w, monkeypatch):
    monkeypatch.delenv("SUPERLITE_SESSION_ID", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    w.save({"W1": worker()}, owner_session=OWNER)
    assert fr._owner_line(w.sd, w.fake) == "re-arm by: session abcdef12 (no live Herdr pane holds it)"


def test_owner_other_session(w, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "99887766aa")
    w.save({"W1": worker()}, owner_session=OWNER)
    assert fr._owner_line(w.sd, w.fake).endswith("; this session is 99887766")


def test_owner_unknown(w, monkeypatch):
    monkeypatch.delenv("SUPERLITE_SESSION_ID", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    assert fr._owner_line(w.sd, w.fake) == "re-arm by: the coordinator (fleet.json names no owner_session)"


def test_no_owner_line_without_rearm(w):
    w.save({"W1": worker(state="ready", task=None)})
    lines, _ = w.run()
    assert by_line(lines) == []


def test_mixed_wave_names_ids(w):
    lsd = w.sd.parent / "wt" / ".superlite"
    w.save({"W1": lead_rec(lsd), "W3": worker(name="sl-a-w3", pane_id="w6:p2", session="s3"), "W5": worker(name="sl-a-w5", pane_id="w6:p2", session="s5")})
    w.save({}, sd=lsd)
    lines, _ = w.run()
    assert f"re-arm: {SL} fleet wait W3 W5 --wave --timeout 540s --plan {w.sd}" in lines
    w.save({"W3": worker(name="sl-a-w3", pane_id="w6:p2", session="s3")})
    lines, _ = w.run()
    assert f"re-arm: {SL} fleet wait --wave --timeout 540s --plan {w.sd}" in lines


def test_wave_ignores_other_run_workers(w):  # a foreign busy worker is no part of this run's wave (F-T2-6)
    lsd = w.sd.parent / "wt" / ".superlite"
    foreign = {**worker()["launch"], "env": {"SUPERLITE_STATE_DIR": str(w.sd.parent / "elsewhere" / ".superlite")}}
    w.save({"W1": lead_rec(lsd), "W3": worker(name="sl-a-w3", pane_id="w6:p2", session="s3"), "W9": worker(name="sl-a-w9", pane_id="w6:p2", session="s9", launch=foreign)})
    w.save({}, sd=lsd)
    lines, _ = w.run()
    assert f"re-arm: {SL} fleet wait W3 --wave --timeout 540s --plan {w.sd}" in lines
    assert not any(" W9 " in x for x in lines)
    w.save({"W1": lead_rec(lsd), "W9": worker(name="sl-a-w9", pane_id="w6:p2", session="s9", launch=foreign)})
    lines, _ = w.run()
    assert not any("fleet wait" in x for x in lines)
