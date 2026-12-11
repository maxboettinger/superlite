"""#1864: a lead that stops on a lapsed subscription restarts on another account; the account is skipped for 24 h."""
import sys

import pytest
from test_backlog_run import bk, get, run, running, br, bs  # noqa: F401
import orchestrator
import usage_limits

LAPSED = "Claude Code can't use your Claude subscription, usually because a payment is past due"


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(usage_limits, "_now", lambda: 5000)


def lapsed(bk, account="c3", profile="claude3", text=LAPSED, **kw):
    wt = running(bk, branch="superlite/b1-t", phase="single", **kw)
    bk.n[0] = 1
    if account:
        bk.fleets[str(bk.sd)] = {"workers": {"W1": {"account": account, "profile": profile}}}
    bk.stops["W1"] = {"t": 2000, "last": text}
    return wt


def test_lapsed_stop_matcher():
    assert br.lapsed_stop({"last": LAPSED})
    assert br.lapsed_stop({"last": LAPSED.replace("'", "’")})
    assert not br.lapsed_stop({"last": "Status: DONE\n" + LAPSED})
    assert not br.lapsed_stop({"last": "x " + LAPSED})
    assert not br.lapsed_stop({"last": LAPSED + " " + "y" * 300})
    assert not br.lapsed_stop(None) and not br.lapsed_stop({})


def test_lapsed_stop_moves_the_lead(bk, capsys):
    wt = lapsed(bk)
    rc, out = run(capsys, "wait", "--timeout", "0")
    until = 5000 + br.LAPSE_MS
    assert f"B1 moved: lead W1 stopped: account c3 cannot use its subscription; skipped until {usage_limits.clock(until)}; lead W2 runs on account c3" in out
    assert not br.urgent(next(x for x in out.splitlines() if x.startswith("B1 moved:")))
    x = get(bk, "B1")
    assert x["state"] == "running" and x["lead"] == "W2" and x["agent"] == "sl-m-W2" and x["moved_from"] == ["c3"]
    assert not x.get("reprompted") and x["since"] == 5000 and x["leads"][-1]["id"] == "W2"
    assert usage_limits.active(5000) == {"c3": until, "claude3": until}
    assert usage_limits.reasons(5000) == {"c3": "subscription unusable", "claude3": "subscription unusable"}
    calls = [c for c in bk.calls if c[0] in ("spawn", "send", "stop", "text")]
    assert calls == [("stop", ["W1"]), ("spawn", wt.name), ("send", "W2", "lead.md", "B1")]
    brief = (wt / ".superlite" / "briefs" / "lead.md").read_text()
    assert "resume=True" in brief or "Resume: this batch was parked (lead stopped: account c3" in brief


def test_lapsed_stop_passes_the_background_gate(bk, capsys):
    lapsed(bk)
    bk.stops["W1"]["bg"] = True
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert "B1 moved: lead W1" in out


def test_second_lapse_on_a_left_account_parks(bk, capsys):
    lapsed(bk, moved_from=["c3"])
    run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert x["state"] == "parked" and x["reason"] == "lead stopped again: account c3 cannot use its subscription"
    assert not any(c[0] == "spawn" for c in bk.calls)


def test_unknown_account_parks(bk, capsys):
    lapsed(bk, account=None)
    run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert x["state"] == "parked" and x["reason"] == "lead stopped: its account cannot use its subscription (account unknown)"
    assert usage_limits.active(5000) == {} and not any(c[0] == "spawn" for c in bk.calls)


def test_no_other_account_parks(bk, capsys, monkeypatch):
    lapsed(bk)

    def none(*a, **k):
        print("BLOCKED: no account with headroom")
        raise SystemExit(3)
    monkeypatch.setattr(sys.modules["superlite.fleet.lead"], "spawn_lead", none)
    run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert x["state"] == "parked" and x["reason"] == "lead stopped: account c3 cannot use its subscription; no lead started on another account"
    assert "c3" in usage_limits.active(5000)


def test_new_lead_without_brief_parks(bk, capsys, monkeypatch):
    lapsed(bk)

    def fail(sd, wid, brief, label=""):
        raise sys.modules["superlite.fleet.cli"].hc.HerdrError("pane gone")
    monkeypatch.setattr(sys.modules["superlite.fleet.io"], "send_brief", fail)
    run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert x["state"] == "parked" and x["reason"] == "lead stopped: account c3 cannot use its subscription; new lead W2 got no brief"
    assert ("stop", ["W2"]) in bk.calls


def test_new_lead_send_errors_park(bk, capsys, monkeypatch):
    lapsed(bk)

    def fail(sd, wid, brief, label=""):
        raise KeyError(wid)
    monkeypatch.setattr(sys.modules["superlite.fleet.io"], "send_brief", fail)
    run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert x["state"] == "parked" and x["reason"] == "lead stopped: account c3 cannot use its subscription; new lead W2 got no brief"
    assert ("stop", ["W2"]) in bk.calls


def test_unrecorded_skip_parks(bk, capsys, monkeypatch):
    lapsed(bk)
    monkeypatch.setattr(usage_limits, "mark", lambda *a, **k: None)
    run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert x["state"] == "parked" and x["reason"] == "lead stopped: account c3 cannot use its subscription; its skip could not be recorded"
    assert not any(c[0] == "spawn" for c in bk.calls)


def test_since_is_taken_before_the_spawn(bk, capsys, monkeypatch):
    lapsed(bk)
    last = [0]
    ticks = iter(range(7000, 100000))

    def now():
        last[0] = next(ticks)
        return last[0]
    monkeypatch.setattr(br, "_now_ms", now)
    seen = []
    real = sys.modules["superlite.fleet.lead"].spawn_lead

    def spawn(*a, **k):
        seen.append(last[0])
        return real(*a, **k)
    monkeypatch.setattr(sys.modules["superlite.fleet.lead"], "spawn_lead", spawn)
    run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert x["lead"] == "W2" and x["since"] == seen[0]


def test_short_old_mark_is_no_recorded_skip(bk, capsys, monkeypatch):
    lapsed(bk)
    usage_limits.mark("c3", 6000)
    monkeypatch.setattr(br.usage_limits, "mark", lambda *a, **k: None)
    run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert x["state"] == "parked" and x["reason"] == "lead stopped: account c3 cannot use its subscription; its skip could not be recorded"
    assert not any(c[0] == "spawn" for c in bk.calls)


def test_failed_profile_mark_parks(bk, capsys, monkeypatch):
    lapsed(bk)
    real = usage_limits.mark
    monkeypatch.setattr(br.usage_limits, "mark", lambda a, u, why=None: real(a, u, why) if a == "c3" else None)
    run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert x["state"] == "parked" and x["reason"] == "lead stopped: account c3 cannot use its subscription; its skip could not be recorded"
    assert not any(c[0] == "spawn" for c in bk.calls)


def test_live_old_owner_parks(bk, capsys, monkeypatch):
    lapsed(bk)
    monkeypatch.setattr(orchestrator, "alive_owner", lambda d: ("s1", 123))
    monkeypatch.setattr(br, "OWNER_WAIT_S", 0, raising=False)
    run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert x["state"] == "parked" and x["reason"] == "lead stopped: account c3 cannot use its subscription; old lead session s1 still runs (pid 123)"
    assert not any(c[0] == "spawn" for c in bk.calls)


def test_old_owner_gone_after_a_poll(bk, capsys, monkeypatch):
    lapsed(bk)
    seen = iter([("s1", 123)])
    monkeypatch.setattr(orchestrator, "alive_owner", lambda d: next(seen, None))
    monkeypatch.setattr(br.time, "sleep", lambda s: None)
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert "B1 moved: lead W1" in out and get(bk, "B1")["lead"] == "W2"
