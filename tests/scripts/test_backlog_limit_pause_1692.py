"""#1692: a lead that stopped on a usage limit pauses its batch until the reset, then gets a resume message."""
import pytest
from helpers.backlog import backlog_run_bk as bk, get, run, running, br, bs  # noqa: F401
from test_backlog_run_loop_673 import clock  # noqa: F401
from helpers.fleet import REAL, world  # noqa: F401
from superlite.fleet import panes as _fleet_panes  # noqa: E402
import usage_limits

LIMIT = "You've hit your 5-hour limit, resets 2:20pm"


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))


def limited(bk, account="c3@mxn", text=LIMIT):
    running(bk)
    if account:
        bk.fleets[str(bk.sd)] = {"workers": {"W1": {"account": account}}}
    bk.stops["W1"] = {"t": 2000, "last": text}


def sends(bk):
    return [c for c in bk.calls if c[0] in ("text", "stop")]


def test_limit_stop_pauses_not_parks(bk, capsys):
    limited(bk)
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert "B1 paused:" in out
    x = get(bk, "B1")
    assert x["state"] == "running" and not x.get("reprompted")
    assert x["limited_until"] == usage_limits.limit_until(LIMIT, 2000) and x["limited_account"] == "c3"
    assert "c3" in usage_limits.active(5000)
    assert sends(bk) == []


def test_paused_batch_waits_before_reset(bk, capsys):
    limited(bk)
    run(capsys, "wait", "--timeout", "0")
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert "B1" not in out and sends(bk) == []


def test_resume_after_reset(bk, capsys, monkeypatch):
    limited(bk)
    run(capsys, "wait", "--timeout", "0")
    until = get(bk, "B1")["limited_until"]
    monkeypatch.setattr(br, "_now_ms", lambda: until + br.RESUME_MS)
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert f"B1 resumed: usage limit of c3 reset at {usage_limits.clock(until)}" in out
    x = get(bk, "B1")
    assert "limited_until" not in x and "limited_account" not in x and x["since"] == until + br.RESUME_MS
    t = [c for c in bk.calls if c[0] == "text"]
    assert len(t) == 1 and t[0][1][:2] == ["send", "W1"] and t[0][1][3].startswith(br.LIMIT_RESUME[:40])


def test_resume_send_fails_parks(bk, capsys, monkeypatch):
    limited(bk)
    run(capsys, "wait", "--timeout", "0")
    until = get(bk, "B1")["limited_until"]
    monkeypatch.setattr(br, "_now_ms", lambda: until + br.RESUME_MS)
    monkeypatch.setattr(__import__("sys").modules["superlite.fleet.io"], "main", lambda argv: 1)
    run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert x["state"] == "parked" and x["reason"].startswith("usage limit reset: resume not delivered")
    assert "limited_until" not in x


def test_unknown_account_still_pauses(bk, capsys):
    limited(bk, account=None)
    rc, out = run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert "B1 paused:" in out and "account unknown" in out
    assert x["state"] == "running" and "limited_account" not in x and x["limited_until"]
    assert usage_limits.active(5000) == {}


def test_quoted_limit_parks_by_status(bk, capsys):
    limited(bk, text="Status: BLOCKED x\nYou've hit your limit, resets 2pm")
    rc, out = run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert x["state"] == "parked" and "limited_until" not in x and "paused" not in out


def test_new_limit_after_resume_pauses_again(bk, capsys, monkeypatch):
    limited(bk)
    run(capsys, "wait", "--timeout", "0")
    until = get(bk, "B1")["limited_until"]
    now = until + br.RESUME_MS
    monkeypatch.setattr(br, "_now_ms", lambda: now)
    run(capsys, "wait", "--timeout", "0")
    bk.stops["W1"] = {"t": now + 10, "last": "You've hit your 5-hour limit, resets 9pm"}
    monkeypatch.setattr(br, "_now_ms", lambda: now + 20)
    rc, out = run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert "B1 paused:" in out and x["limited_until"] == usage_limits.limit_until(bk.stops["W1"]["last"], now + 10)


def test_park_clears_limit_keys(bk, capsys):
    running(bk, limited_until=123, limited_account="c3")
    out = []
    br._park(bs.path(bk.root), bk.sd, "o/r", get(bk, "B1"), "r", out)
    x = get(bk, "B1")
    assert x["state"] == "parked" and "limited_until" not in x and "limited_account" not in x


def test_background_limit_stop_passes_the_gate(bk, capsys):
    limited(bk)
    bk.stops["W1"] = {"t": 2000, "last": LIMIT, "bg": True}
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert "B1 paused:" in out and get(bk, "B1")["limited_until"]


def test_report_with_status_after_limit_quote_parks(bk, capsys, monkeypatch):
    limited(bk, text="You have hit your limit, resets 2pm ...")
    bk.stops["W1"]["transcript"] = "t.jsonl"
    monkeypatch.setattr(__import__("sys").modules["superlite.fleet.io"], "report_text", lambda t: "You have hit your limit, resets 2pm\nmore\nStatus: BLOCKED x", raising=False)
    rc, out = run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert x["state"] == "parked" and "limited_until" not in x and "paused" not in out


def test_no_headroom_refusal_retries_only_under_a_limit():
    other = "BLOCKED: B1 lead did not start; B1 keeps its state, rerun it"
    headroom = f"BLOCKED: B1 lead did not start{br.NO_HEADROOM}B1 keeps its state, rerun it"
    for line in ("BLOCKED: no account with headroom", other, headroom):
        assert not br.retry_refusal(line)
    usage_limits.mark("c3", 10 ** 15)
    for line in ("BLOCKED: no account with headroom", headroom):
        assert br.retry_refusal(line)
    assert not br.retry_refusal(other)
    assert not br.retry_refusal("BLOCKED: B1 not started: run config: x")


def spawn_fails(monkeypatch, lines):
    import sys

    def boom(*a, **k):
        for x in lines:
            print(x)
        raise SystemExit(3)
    monkeypatch.setattr(sys.modules["superlite.fleet.lead"], "spawn_lead", boom)


def test_start_names_a_headroom_failure(bk, capsys, monkeypatch):
    from backlog_fixtures import batch as b
    from helpers.backlog import put
    put(bk, b("B2", ["b.py"]))
    spawn_fails(monkeypatch, ["BLOCKED: no account with headroom"])
    out = run(capsys, "start", "B2", "--cap", "2")[1]
    assert f"BLOCKED: B2 lead did not start{br.NO_HEADROOM}B2 keeps its state" in out


def test_other_start_failure_is_fatal_under_a_limit(bk, capsys, monkeypatch, clock):
    from backlog_fixtures import batch as b
    from helpers.backlog import put
    put(bk, b("B2", ["b.py"]))
    usage_limits.mark("c3", 10 ** 15)
    spawn_fails(monkeypatch, [])
    rc, out = run(capsys, "run", "--cap", "2", "--timeout", "60", "--poll", "0")
    assert rc == 2 and "B2 lead did not start; B2 keeps its state" in out


def test_start_clears_stale_limit_and_bg_keys(bk, capsys):
    from backlog_fixtures import batch as b
    from helpers.backlog import put
    put(bk, b("B2", ["b.py"], limited_until=123, limited_account="c3", bg_at_park=["npm run dev"]))
    rc, out = run(capsys, "start", "B2", "--cap", "2")
    x = get(bk, "B2")
    assert x["state"] == "running" and not {"limited_until", "limited_account", "bg_at_park"} & set(x)


def test_lead_profile_marks_both_names(bk, capsys, monkeypatch):
    monkeypatch.setattr(usage_limits, "_now", lambda: 5000)
    running(bk)
    bk.fleets[str(bk.sd)] = {"workers": {"W1": {"account": "current", "profile": "claude3"}}}
    bk.stops["W1"] = {"t": 2000, "last": LIMIT}
    run(capsys, "wait", "--timeout", "0")
    assert {"current", "claude3"} <= set(usage_limits.active(5000))
    assert get(bk, "B1")["limited_account"] == "current"


def test_lead_record_without_profile_marks_only_the_account(bk, capsys):
    limited(bk, account="current")
    run(capsys, "wait", "--timeout", "0")
    assert set(usage_limits.active(5000)) == {"current"}


@pytest.mark.skipif(REAL, reason="the in-process fake herdr")
def test_spawn_lead_stores_the_profile(world, tmp_path, monkeypatch):
    import json
    import fleet
    import fleet_lead
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(_fleet_panes, "choose_account", lambda *a, **kw: ("current", "/u/.claude", "claude3"))
    wt = tmp_path / "wt"
    wt.mkdir()
    fleet.main(["on"])
    fleet_lead.spawn_lead(world.sd, wt, "opus", env={"HOME": "/u"}, rc=fleet_lead.run_config.resolve())
    w = json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]
    assert (w["account"], w["profile"]) == ("current", "claude3")


def test_self_park_with_empty_capture_drops_old_bg_key(bk, capsys, monkeypatch):
    from backlog_fixtures import batch as b
    from helpers.backlog import put
    wt = bk.root / ".claude" / "worktrees" / "superlite-b1-t"
    (wt / ".superlite").mkdir(parents=True, exist_ok=True)
    put(bk, b("B1", ["a.py"], "parked", reason="stuck", lead="W1", agent="sl-m-W1", worktree=str(wt), bg_at_park=["old cmd"]))
    bk.states["sl-m-W1"] = "working"
    monkeypatch.setattr(br, "_bg_at_park", lambda sd, lead: [])
    run(capsys, "wait", "--timeout", "0")
    assert "bg_at_park" not in get(bk, "B1")


@pytest.mark.parametrize("cmd, layer", [
    ("python3  scripts/test_layers.py  stamp   evals --ruling 'x'", "evals"),
    ("python3 scripts/test_layers.py stamp evals", "evals"),
    ("python scripts/test_layers.py stamp tui --red a --ruling x", "tui"),
    ("python3 scripts/test_layers.py stamp headless --red 'a b' --ruling 'x y'", "headless"),
    ("bash -c 'python3 scripts/test_layers.py stamp unit'", None),
    ("python3 scripts/test_layers.py stamp evals; rm -rf x", None),
    ("python3 scripts/test_layers.py run unit", None),
    ("python3 scripts/test_layers.py stamp 'unterminated", None),
])
def test_stamp_layer_parses_the_command_as_argv(cmd, layer):
    assert br.stamp_layer({}, "Wait", {"runs": "main", "command": cmd}) == layer


def test_recommended_stamp_option_stamps():
    q = {"question": "Evals red", "options": [{"label": "Main stamps evals by ruling (Recommended)"}, {"label": "Wait"}]}
    assert br.stamp_layer(q, "Main stamps evals by ruling", None) == "evals"
