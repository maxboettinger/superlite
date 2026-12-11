"""Fleet dispatch rounds, queues and review holds."""
import json
import os
import pytest
import sys
import types

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from helpers import make_plan, SCRIPTS
from helpers.fleet import (
    _go, acc, brief_calls, dwld, FakeHerdr, fleet_for_review_rw, fleet_io_world, io, PLAN, REAL, world,
)
from helpers.workflow import REVIEW_HOLD_PLAN as PLAN_REVIEW_HOLD

from unit.fleet_support import _sleep, FINDINGS, fleet_wait_wave as fleet, FRESH, stop_wait_wave as stop

from superlite.core import machine_load
from superlite.fleet import (
    cli as fleet_cli, io as fleet_io, remote_worker as fleet_remote_worker, state as fleet_state, wire as fleet_wire,
)
from superlite.orchestrator import pool
from superlite.workflow import assign, dispatch, hints as workflow_hints


# --- fleet_dispatch_round -------------------------------------------------------------------------------------------
# Fleet dispatch round fixes (#203-#206): prime check before a pane, no cap, evicted idle workers stopped, baseline in the pool and status.

REAL_DISPATCH_ROUND = os.environ.get("SUPERLITE_REAL") == "1"


def _next(sd):
    return json.loads((sd / "fleet.json").read_text()).get("next")


@pytest.mark.skipif(REAL_DISPATCH_ROUND, reason="scripted fakes need the in-process fake")
def test_spawn_without_prime_refuses_before_pane(world, capsys):
    fleet_cli.main(["on"]); (world.sd / "prime.md").unlink(); before = _next(world.sd); world.fh.calls.clear()
    with pytest.raises(SystemExit) as e:
        fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert e.value.code == 3
    assert capsys.readouterr().out.splitlines() == [f"BLOCKED: no {world.sd.resolve()}/prime.md; run build_prime --plan PLAN first, or pass --brief FILE for a brief-only task outside a plan run"]
    assert world.fh.calls == [] and _next(world.sd) == before


@pytest.mark.skipif(REAL_DISPATCH_ROUND, reason="scripted fakes need the in-process fake")
def test_haiku_spawn_names_prime_haiku(world, capsys):
    fleet_cli.main(["on"]); (world.sd / "prime-haiku.md").unlink()
    with pytest.raises(SystemExit) as e:
        fleet_cli.spawn(world.sd, world.plan, "haiku", world.proj)
    assert e.value.code == 3
    assert capsys.readouterr().out.splitlines() == [f"BLOCKED: no {world.sd.resolve()}/prime-haiku.md; run build_prime --tier haiku --plan PLAN first, or pass --brief FILE for a brief-only task outside a plan run"]


@pytest.mark.skipif(REAL_DISPATCH_ROUND, reason="scripted fakes need the in-process fake")
def test_for_dispatch_without_prime_blocks_each_line(dwld, capsys):
    fleet_cli.main(["on"]); (dwld.sd / "prime.md").unlink(); dwld.fh.calls.clear()
    dwld.lines = [("T2", FRESH), ("T3", FRESH)]
    assert _go(dwld) == 3
    p = f"{dwld.sd.resolve()}/prime.md"
    assert capsys.readouterr().out.splitlines() == [f"BLOCKED: T2 not sent (no {p}; run build_prime --plan PLAN first)", f"BLOCKED: T3 not sent (no {p}; run build_prime --plan PLAN first)"]
    assert "start_agent" not in [c[0] for c in dwld.fh.calls]


@pytest.mark.skipif(REAL_DISPATCH_ROUND, reason="scripted fakes need the in-process fake")
def test_no_ready_names_missing_prime(world, capsys):
    fleet_cli.main(["on"]); fh = world.fh; fh.screen = "nothing here\n"
    orig = fh.prompt
    def prompt(name, text, until, timeout_ms):
        (world.sd / "prime.md").unlink(); return orig(name, text, until, timeout_ms)
    fh.prompt = prompt
    with pytest.raises(SystemExit):
        fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    out = capsys.readouterr().out
    assert "no READY" in out and f"no {world.sd.resolve()}/prime.md" in out


@pytest.mark.skipif(REAL_DISPATCH_ROUND, reason="scripted fakes need the in-process fake")
def test_for_dispatch_passes_no_cap(dwld, monkeypatch):
    fleet_cli.main(["on"])
    seen = {}
    def run(*a, **k):
        seen.update(k); return [], {}
    monkeypatch.setattr(dispatch, "run", run)
    assert _go(dwld) == 0
    assert seen.get("cap") == sys.maxsize


@pytest.mark.skipif(REAL_DISPATCH_ROUND, reason="scripted fakes need the in-process fake")
def test_for_dispatch_stops_evicted_ready_worker(dwld, capsys):
    fleet_cli.main(["on"]); fleet_cli.spawn(dwld.sd, dwld.plan, "sonnet", dwld.proj); fleet_cli.spawn(dwld.sd, dwld.plan, "sonnet", dwld.proj); capsys.readouterr()
    fleet_cli.fs.set_state(dwld.sd, "W2", "busy")
    dwld.evict = {"W1": "context over 80k", "W2": "context over 80k"}; dwld.lines = [("T3", FRESH)]
    dwld.fh.calls.clear()
    assert _go(dwld) == 0
    cap = capsys.readouterr()
    assert cap.out.splitlines() == ["stopped W1", "W3 T3 sent"]
    workers = json.loads((dwld.sd / "fleet.json").read_text())["workers"]
    assert workers["W1"]["state"] == "stopped" and workers["W2"]["state"] == "busy"
    assert [c[1] for c in dwld.fh.calls if c[0] == "exit_agent"] == [fleet_cli.fs.agent_name(dwld.sd, "W1")]
    assert "evict=W1 context over 80k" in cap.err


@pytest.mark.skipif(REAL_DISPATCH_ROUND, reason="scripted fakes need the in-process fake")
def test_for_dispatch_writes_baselines_into_pool(dwld, monkeypatch):
    fleet_cli.main(["on"]); fleet_cli.spawn(dwld.sd, dwld.plan, "sonnet", dwld.proj); fleet_cli.spawn(dwld.sd, dwld.plan, "sonnet", dwld.proj)
    monkeypatch.setattr(fleet_io, "baseline_k", lambda sd, wid: {"W1": 14.4}.get(wid), raising=False)
    assert _go(dwld) == 0
    ag = {a["id"]: a for a in json.loads((dwld.sd / "pool.json").read_text())["agents"]}
    assert ag["W1"]["baseline_k"] == 14.4 and "baseline_k" not in ag["W2"]


@pytest.mark.skipif(REAL_DISPATCH_ROUND, reason="scripted fakes need the in-process fake")
def test_status_shows_context_and_baseline(world, capsys, monkeypatch):
    fleet_cli.main(["on"]); fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj); fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    fleet_cli.spawn(world.sd, world.plan, "1", world.proj, role="fixer"); capsys.readouterr()
    p = world.sd / "pool.json"; d = json.loads(p.read_text())
    d["agents"][0]["context_k"] = 52.3; d["agents"][1].pop("context_k")  # unknown value
    p.write_text(json.dumps(d))
    monkeypatch.setattr(fleet_io, "baseline_k", lambda sd, wid: {"W1": 14.4}.get(wid), raising=False)
    fleet_cli.main(["status"]); lines = capsys.readouterr().out.splitlines()
    w = {l.split()[0]: l for l in lines[1:]}
    assert w["W1"].endswith(" context_k=52.3 baseline_k=14.4")
    assert w["W2"].endswith(" context_k=- baseline_k=-")
    assert "context_k=" not in w["W3"]


@pytest.mark.skipif(REAL_DISPATCH_ROUND, reason="scripted fakes need the in-process fake")
def test_eligibility_uses_baseline():
    lim = {"max_context_k": 80}
    assert assign.eligibility({"context_k": 70, "baseline_k": 30, "tasks": [], "idle_min": 0}, 20, lim, 5.0) is None
    assert assign.eligibility({"context_k": 70, "tasks": [], "idle_min": 0}, 20, lim, 5.0) == "context over 80k"
    assert assign.eligibility({"context_k": 70, "baseline_k": None, "tasks": [], "idle_min": 0}, 20, lim, 5.0) == "context over 80k"


@pytest.mark.skipif(REAL_DISPATCH_ROUND, reason="scripted fakes need the in-process fake")
def test_status_and_dispatch_survive_pool_without_agents_key(world, capsys):
    fleet_cli.main(["on"]); fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj); capsys.readouterr()
    (world.sd / "pool.json").write_text("{}")
    assert fleet_cli.main(["status"]) == 0
    assert "W1" in capsys.readouterr().out


@pytest.mark.skipif(REAL_DISPATCH_ROUND, reason="scripted fakes need the in-process fake")
def test_spawn_passes_new_flags_only_as_keywords_when_set(world, monkeypatch):
    seen = []

    def old(sd, plan, tier, project, cfg, env, role, after, output=None):  # the signature before brief and plain
        seen.append(after)
        return {"id": "W1"}
    monkeypatch.setattr(fleet_cli, "_spawn", old)
    assert fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)["id"] == "W1"
    kw = []
    monkeypatch.setattr(fleet_cli, "_spawn", lambda *a, **k: kw.append(k) or {"id": "W2"})
    fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj, brief=True, plain=False)
    assert kw == [{"brief": True, "plain": False}]


# --- fleet_evict_dropped_424 ----------------------------------------------------------------------------------------
# #424: `fleet spawn --for-dispatch` also stops the ready implementers an earlier dispatch dropped from pool.json.

def drop(sd, *ids):
    """What dispatch.drop_evicted does in an earlier `commit_task --dispatch`: the ids leave pool.json, their panes stay."""
    p = sd / "pool.json"
    data = pool.load(p)
    for i in ids:
        pool.remove(data, i)
    pool.save(p, data)


def workers(sd):
    return json.loads((sd / "fleet.json").read_text())["workers"]


def spawn(w, n):
    for _ in range(n):
        fleet_cli.spawn(w.sd, w.plan, "sonnet", w.proj)


def exits(w):
    return [c[1] for c in w.fh.calls if c[0] == "exit_agent"]


@pytest.mark.skipif(REAL_DISPATCH_ROUND, reason="scripted dispatch lines need the in-process fake")
def test_ready_workers_an_earlier_dispatch_dropped_are_stopped(dwld, capsys):
    fleet_cli.main(["on"]); spawn(dwld, 3); capsys.readouterr()
    drop(dwld.sd, "W1", "W2")
    dwld.lines = [("T3", "agent=W3 tier=sonnet")]; dwld.fh.calls.clear()
    assert _go(dwld) == 0
    assert capsys.readouterr().out.splitlines() == ["stopped W1", "stopped W2", "W3 T3 sent"]
    ws = workers(dwld.sd)
    assert ws["W1"]["state"] == "stopped" and ws["W2"]["state"] == "stopped" and ws["W3"]["state"] != "stopped"
    assert exits(dwld) == [fleet_cli.fs.agent_name(dwld.sd, "W1"), fleet_cli.fs.agent_name(dwld.sd, "W2")]


@pytest.mark.skipif(REAL_DISPATCH_ROUND, reason="scripted dispatch lines need the in-process fake")
def test_busy_and_starting_workers_outside_the_pool_are_kept(dwld, capsys):
    fleet_cli.main(["on"]); spawn(dwld, 2); capsys.readouterr()
    fleet_cli.fs.set_state(dwld.sd, "W1", "busy"); fleet_cli.fs.set_state(dwld.sd, "W2", "starting")
    drop(dwld.sd, "W1", "W2"); dwld.lines = []; dwld.fh.calls.clear()
    assert _go(dwld) == 0
    assert capsys.readouterr().out == "" and exits(dwld) == []
    ws = workers(dwld.sd)
    assert ws["W1"]["state"] == "busy" and ws["W2"]["state"] == "starting"


@pytest.mark.skipif(REAL_DISPATCH_ROUND, reason="scripted dispatch lines need the in-process fake")
def test_ready_worker_of_another_role_is_kept(dwld, capsys):
    fleet_cli.main(["on"]); fleet_cli.spawn(dwld.sd, dwld.plan, None, dwld.proj, role="research"); spawn(dwld, 1); capsys.readouterr()
    dwld.lines = []; dwld.fh.calls.clear()
    assert _go(dwld) == 0
    assert capsys.readouterr().out == "" and exits(dwld) == []
    assert workers(dwld.sd)["W1"]["state"] == "ready"


@pytest.mark.skipif(REAL_DISPATCH_ROUND, reason="scripted dispatch lines need the in-process fake")
def test_this_rounds_evict_and_an_earlier_drop_stop_each_worker_once(dwld, capsys):
    fleet_cli.main(["on"]); spawn(dwld, 2); capsys.readouterr()
    drop(dwld.sd, "W1"); dwld.evict = {"W1": "context over 80k", "W2": "context over 80k"}; dwld.lines = []
    dwld.fh.calls.clear()
    assert _go(dwld) == 0
    assert capsys.readouterr().out.splitlines() == ["stopped W1", "stopped W2"]
    assert len(exits(dwld)) == 2


@pytest.mark.skipif(REAL_DISPATCH_ROUND, reason="scripted dispatch lines need the in-process fake")
def test_no_pool_file_stops_nothing(dwld, capsys):
    fleet_cli.main(["on"]); spawn(dwld, 1); (dwld.sd / "pool.json").unlink(); capsys.readouterr()
    dwld.lines = []; dwld.fh.calls.clear()
    assert _go(dwld) == 0
    assert capsys.readouterr().out == "" and workers(dwld.sd)["W1"]["state"] == "ready"


@pytest.mark.skipif(REAL_DISPATCH_ROUND, reason="scripted dispatch lines need the in-process fake")
def test_spawn_writes_the_pool_entry_before_the_worker_reads_ready(world, monkeypatch):
    fleet_cli.main(["on"]); seen = []
    orig = fleet_cli.fs.set_state
    def spy(sd, wid, state, task=None):
        if state == "ready":
            p = fleet_cli.Path(sd) / "pool.json"
            seen.append([a["id"] for a in pool.load(p).get("agents") or []] if p.exists() else [])
        return orig(sd, wid, state, task)
    monkeypatch.setattr(fleet_cli.fs, "set_state", spy)
    fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert seen == [["W1"]]


# --- fleet_for_dispatch ---------------------------------------------------------------------------------------------
# `fleet spawn --for-dispatch` (#181): one call per dispatch round runs dispatch, spawns a worker per `fresh` line and sends each line's tasks.

def _sent(w):
    """[(worker agent name, task message)] of every send, told apart from the prime prompt by the task heading."""
    return [(c[1], c[2]) for c in w.fh.calls if c[0] == "prompt" and c[2].startswith("# Task")]


@pytest.mark.skipif(REAL, reason="scripted dispatch lines need the in-process fake")
def test_for_dispatch_spawns_per_line(dwld, capsys):
    fleet_cli.main(["on", "--accounts", "claude1,claude3"]); fleet_cli.spawn(dwld.sd, dwld.plan, "sonnet", dwld.proj); capsys.readouterr()  # W1 is already there
    dwld.lines = [("T2,T4", FRESH), ("T3", FRESH), ("T5", "agent=W1 tier=sonnet")]
    assert _go(dwld) == 0
    out = capsys.readouterr().out.splitlines()
    assert out == ["W2 T2,T4 sent", "W3 T3 sent", "W1 T5 sent"]
    sent = _sent(dwld)
    assert [(n, m.splitlines()[0]) for n, m in sent] == [(fleet_cli.fs.agent_name(dwld.sd, "W2"), "# Tasks T2, T4"), (fleet_cli.fs.agent_name(dwld.sd, "W3"), "# Task T3"), (fleet_cli.fs.agent_name(dwld.sd, "W1"), "# Task T5")]
    workers = json.loads((dwld.sd / "fleet.json").read_text())["workers"]
    assert {k: (v["state"], v["task"]) for k, v in workers.items()} == {"W1": ("busy", "T5"), "W2": ("busy", "T2,T4"), "W3": ("busy", "T3")}
    assert [c[0] for c in dwld.fh.calls].count("start_agent") == 3  # W1 before the call, two fresh workers inside it


@pytest.mark.skipif(REAL, reason="scripted failure needs the in-process fake")
def test_blocked_spawn_continues(dwld, capsys):
    fleet_cli.main(["on"]); dwld.fh.start_error = "agent_not_ready"; dwld.fh.screen = "Select login method\n"
    orig, starts = dwld.fh.start_agent, []
    def start(*a, **k):
        starts.append(a)
        if len(starts) == 2: dwld.fh.screen = "READY\n"  # only the first start sees the login screen
        return orig(*a, **k)
    dwld.fh.start_agent = start
    dwld.lines = [("T2,T4", FRESH), ("T3", FRESH)]
    assert _go(dwld) == 3
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("BLOCKED: T2,T4 not sent (") and "Select login method" in out[0] and out[0].endswith(")")
    assert out[1:] == ["W2 T3 sent"]
    assert [n for n, _ in _sent(dwld)] == [fleet_cli.fs.agent_name(dwld.sd, "W2")]


WAVE0 = "wave0 tier=haiku agent=superlite:implementer-haiku"


@pytest.mark.skipif(REAL, reason="scripted dispatch lines need the in-process fake")
def test_wave0_line_spawns_haiku_and_sends_brief(dwld, capsys, brief_calls):
    fleet_cli.main(["on"])
    sd = dwld.sd.resolve(); (sd / "briefs").mkdir(); (sd / "briefs" / "wave0.md").write_text("wave 0 brief\n")
    dwld.lines = [("T0", WAVE0), ("T1", FRESH)]
    assert _go(dwld) == 0
    assert capsys.readouterr().out.splitlines() == ["W1 T0 sent", "W2 T1 sent"]
    assert brief_calls == [(sd, "W1", str(sd / "briefs" / "wave0.md"), "T0")]
    starts = [c for c in dwld.fh.calls if c[0] == "start_agent"]
    assert len(starts) == 2 and "haiku" in starts[0][2] and "superlite:implementer-haiku" in starts[0][2]
    assert any(c[0] == "prompt" and "prime-haiku.md" in c[2] for c in dwld.fh.calls)


@pytest.mark.skipif(REAL, reason="scripted dispatch lines need the in-process fake")
def test_wave0_line_without_brief_is_blocked_and_the_rest_goes_on(dwld, capsys, brief_calls):
    fleet_cli.main(["on"])
    dwld.lines = [("T0", WAVE0), ("T1", FRESH)]
    assert _go(dwld) == 3
    assert capsys.readouterr().out.splitlines() == ["BLOCKED: T0 not sent (no .superlite/briefs/wave0.md; run wave0 --plan PLAN)", "W1 T1 sent"]
    assert brief_calls == [] and [c[0] for c in dwld.fh.calls].count("start_agent") == 1  # no worker for a brief that is not there


@pytest.mark.skipif(REAL, reason="scripted dispatch lines need the in-process fake")
@pytest.mark.parametrize("line, why", [(("T5", "agent=W9 tier=sonnet"), "unknown worker W9"), (("T5", "poll W1,W2 tier=sonnet"), "no fleet decision: poll W1,W2 tier=sonnet")])
def test_unsendable_line_is_blocked_not_dropped(dwld, capsys, line, why):
    fleet_cli.main(["on"]); dwld.lines = [line, ("T3", FRESH)]
    assert _go(dwld) == 3
    assert capsys.readouterr().out.splitlines() == [f"BLOCKED: T5 not sent ({why})", "W1 T3 sent"]


@pytest.mark.skipif(REAL, reason="scripted failure needs the in-process fake")
def test_failed_send_is_blocked_and_the_rest_goes_on(dwld, capsys):
    fleet_cli.main(["on"]); dwld.lines = [("T2", FRESH), ("T3", FRESH)]
    orig = dwld.fh.prompt
    def prompt(name, text, until, ms):
        if text.startswith("# Task T2"): raise dwld.fh.HerdrError("agent_prompt_stalled", "stalled")
        return orig(name, text, until, ms)
    dwld.fh.prompt = prompt
    assert _go(dwld) == 3
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("BLOCKED: T2 not sent (") and "stalled" in out[0] and out[1:] == ["W2 T3 sent"]


@pytest.mark.skipif(REAL, reason="scripted dispatch lines need the in-process fake")
def test_evictions_go_to_stderr(dwld, capsys):
    fleet_cli.main(["on"]); dwld.lines = [("T1", FRESH)]; dwld.evict = {"A": "no task fits"}
    assert _go(dwld) == 0
    cap = capsys.readouterr()
    assert "evict=A no task fits" in cap.err and "evict" not in cap.out


def test_real_dispatch_run_feeds_for_dispatch(world, monkeypatch, capsys):
    """No scripted lines: the real dispatch.run decides, one ready task starts one worker. Runs in both modes."""
    if not REAL:
        monkeypatch.setattr(fleet_io, "hc", world.fh)
        monkeypatch.setattr(fleet_wire, "hc", world.fh)
    fleet_cli.main(["on"])
    assert fleet_cli.main(["spawn", "--for-dispatch", "--plan", str(world.plan)]) == 0
    assert capsys.readouterr().out.splitlines() == ["W1 T1 sent"]
    assert json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]["task"] == "T1"


def test_fleet_md_names_for_dispatch():
    text = (SCRIPTS.parent / "fleet.md").read_text(encoding="utf-8")
    assert "fleet spawn --for-dispatch" in text and "one call per dispatch round" in text


def test_for_dispatch_refuses_while_fleet_is_off(world, monkeypatch, capsys):
    """#355: no `fleet on` in this run: no dispatch round, no worker, one BLOCKED line with the hint, exit 3. Runs in both modes."""
    calls = []
    monkeypatch.setattr(dispatch, "run", lambda *a, **k: calls.append(a) or ([], {}))
    sd = world.sd.resolve()
    assert fleet_cli.main(["spawn", "--for-dispatch", "--plan", str(world.plan)]) == 3
    assert capsys.readouterr().out.splitlines() == [f"BLOCKED: fleet is off in {sd}; run sl fleet on --plan {world.plan} first (a worktree run keeps its own fleet.json)"]
    assert calls == [] and world.fh.calls == []
    assert fleet_cli.fs.load(sd)["workers"] == {}


@pytest.mark.skipif(REAL, reason="scripted dispatch lines need the in-process fake")
def test_fleet_json_on_false_refuses_until_fleet_on(dwld, capsys):
    """#355 as seen: the worktree's fleet.json says on=false: both spawn forms refuse; after `fleet on` the same round goes out."""
    sd = dwld.sd.resolve()
    (sd / "fleet.json").write_text(json.dumps({"on": False, "workers": {}, "next": 1}) + "\n")
    dwld.lines = [("T2", FRESH)]
    assert _go(dwld) == 3
    assert fleet_cli.main(["spawn", "--tier", "sonnet"]) == 3
    assert capsys.readouterr().out.splitlines() == [
        f"BLOCKED: fleet is off in {sd}; run sl fleet on --plan {dwld.tasks_plan} first (a worktree run keeps its own fleet.json)",
        f"BLOCKED: fleet is off in {sd}; run sl fleet on first (a worktree run keeps its own fleet.json)"]
    assert dwld.fh.calls == [] and fleet_cli.fs.load(sd)["workers"] == {}
    fleet_cli.main(["on"])
    assert _go(dwld) == 0
    assert capsys.readouterr().out.splitlines() == ["W1 T2 sent"]


@pytest.fixture
def rw(world, tmp_path, monkeypatch, capsys):
    """#1057: fleet on, placement off; frw.spawn writes a remote record like the real one
    (machine, state_dir <sd>/remote/<wid>, state ready); send_task marks it busy through fleet_io._busy as the real one does."""
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    if not REAL:
        monkeypatch.setattr(fleet_io, "hc", world.fh)
        monkeypatch.setattr(fleet_wire, "hc", world.fh)
    fleet_cli.main(["on"]); capsys.readouterr()
    r = types.SimpleNamespace(**vars(world), remote=[], stopped=[])

    def rspawn(sd, role, tier, project, label, cfg=None, task=None, plan=None, brief=None):
        wid = fleet_cli.fs.next_id(sd); r.remote.append((role, tier, label, task))
        d = fleet_cli.fs.load(sd)
        d["workers"][wid] = {"name": f"remote-{wid}", "account": "claude1", "tier": tier or "sonnet", "state": "ready", "task": None,
                             "role": role, "machine": label, "state_dir": str(sd / "remote" / wid)}
        fleet_cli.fs.save(sd, d)
        return {"id": wid, "account": "claude1"}

    def rstop(sd, wid):
        r.stopped.append(wid); fleet_cli.fs.set_state(sd, wid, "stopped")
    monkeypatch.setattr(fleet_remote_worker, "spawn", rspawn)
    monkeypatch.setattr(fleet_remote_worker, "stop", rstop)
    monkeypatch.setattr(fleet_remote_worker, "send_task", lambda sd, wid, plan, tasks, sl: fleet_io._busy(sd, wid, ",".join(tasks), fleet_io.now_ms()))
    return r


def _pool(sd):
    p = sd / "pool.json"
    return {a["id"]: a for a in json.loads(p.read_text())["agents"]} if p.exists() else {}


def _workers(sd, **records):
    d = fleet_cli.fs.load(sd); d["workers"].update(records); fleet_cli.fs.save(sd, d)


def test_remote_dispatch_worker_gets_a_pool_entry_and_its_task_is_not_sent_twice(rw, capsys):
    """#1057: W1 on box holds T1; the next round (local, real dispatch.run) must not hand T1 to a second worker."""
    assert fleet_cli.main(["spawn", "--for-dispatch", "--machine", "box", "--plan", str(rw.plan)]) == 0
    assert capsys.readouterr().out.splitlines() == ["W1 T1 sent machine=box"]
    ag = _pool(rw.sd)["W1"]
    assert (ag["backend"], ag["account"], ag["machine"], ag["current"], ag["busy"]) == ("herdr", "claude1", "box", "T1", True)
    assert fleet_cli.main(["spawn", "--for-dispatch", "--plan", str(rw.plan)]) == 0
    assert [x for x in capsys.readouterr().out.splitlines() if " sent" in x] == []
    assert [x[3] for x in rw.remote] == ["T1"] and set(fleet_cli.fs.load(rw.sd)["workers"]) == {"W1"}


def test_pruned_remote_entry_comes_back_before_dispatch(rw, capsys):
    """`orchestrator resume` prunes a remote entry as gone from Herdr: the next round re-adds it and still sends T1 to nobody."""
    assert fleet_cli.main(["spawn", "--for-dispatch", "--machine", "box", "--plan", str(rw.plan)]) == 0
    (rw.sd / "pool.json").write_text(json.dumps({"agents": []}))
    capsys.readouterr()
    assert fleet_cli.main(["spawn", "--for-dispatch", "--plan", str(rw.plan)]) == 0
    assert [x for x in capsys.readouterr().out.splitlines() if " sent" in x] == []
    ag = _pool(rw.sd)["W1"]
    assert (ag["machine"], ag["current"], ag["busy"]) == ("box", "T1", True)


def test_sync_remote_pool_adds_drops_and_skips(rw):
    sd = rw.sd
    _workers(sd,
             W1={"state": "busy", "task": "T1", "role": "implementer", "machine": "box", "tier": "sonnet", "account": "claude1", "state_dir": str(sd / "remote" / "W1")},
             W2={"state": "ready", "task": "T2", "role": "implementer", "machine": "box", "tier": "sonnet", "state_dir": str(sd / "remote" / "W2")},
             W3={"state": "busy", "task": "T3", "role": "implementer", "machine": "box", "tier": "sonnet", "state_dir": str(sd.parent / "other" / "remote" / "W3")},
             W4={"state": "ready", "task": None, "role": "implementer", "tier": "sonnet"},
             W5={"state": "stopped", "task": "T5", "role": "implementer", "machine": "box", "tier": "sonnet", "state_dir": str(sd / "remote" / "W5")},
             W6={"state": "busy", "task": "R1", "role": "research", "machine": "box", "state_dir": str(sd / "remote" / "W6")})
    (sd / "pool.json").write_text(json.dumps({"agents": [
        {"id": "W2", "tier": "sonnet", "tasks": ["T2"], "files": [], "context_k": 20, "idle_min": 0, "busy": False, "backend": "herdr", "machine": "box"},
        {"id": "W4", "tier": "sonnet", "tasks": [], "files": [], "context_k": 20, "idle_min": 0, "busy": False, "backend": "herdr"}]}))
    assert fleet_cli._sync_remote_pool(sd) == (["W1"], ["W2"])
    pool = _pool(sd)
    assert set(pool) == {"W1", "W4"}
    assert (pool["W1"]["current"], pool["W1"]["busy"], pool["W1"]["machine"], pool["W1"]["tier"], pool["W1"]["account"]) == ("T1", True, "box", "sonnet", "claude1")
    assert fleet_cli._sync_remote_pool(sd) == ([], [])


def test_sync_remote_pool_creates_no_pool_without_work(rw):
    assert fleet_cli._sync_remote_pool(rw.sd) == ([], []) and not (rw.sd / "pool.json").exists()


def test_failed_remote_send_leaves_no_pool_entry(rw, capsys, monkeypatch):
    def boom(sd, wid, plan, tasks, sl):
        raise fleet_io.hc.HerdrError("agent_not_found", "gone")
    monkeypatch.setattr(fleet_remote_worker, "send_task", boom)
    assert fleet_cli.main(["spawn", "--for-dispatch", "--machine", "box", "--plan", str(rw.plan)]) == 3
    assert "BLOCKED: T1 not sent" in capsys.readouterr().out
    assert rw.stopped == ["W1"] and "W1" not in _pool(rw.sd)


# --- fleet_for_review_422 -------------------------------------------------------------------------------------------
# `fleet spawn --for-review Tn.. | --package X` (#422): brief file, package-reviewer worker, send, review list; `--for-dispatch` prints `review:` hints.

PLAN2 = PLAN.replace("## cli", "## Core lib", 1).replace("## Core lib\n\n### T4", "## other\n\n### T4")  # T3 and T4 in different sections


def _go_for_review(r, *args):
    return fleet_cli.main(["spawn", *args, "--plan", str(r.plan)])


def test_for_review_passes_machine_flags(fleet_for_review_rw):
    assert _go_for_review(fleet_for_review_rw, "--for-review", "T3", "--over-limit", "--machine-wait", "7") == 0
    assert fleet_for_review_rw.gates == [(True, 7.0)]


def test_for_review_spawns_a_package_reviewer_and_sends_the_brief(fleet_for_review_rw, capsys):
    assert _go_for_review(fleet_for_review_rw, "--for-review", "T3") == 0
    assert fleet_for_review_rw.spawns == ["package-reviewer"]
    f = fleet_for_review_rw.sd / "briefs" / "review-T3.md"
    assert f.read_text() == "BRIEF ['T3'] None\n"
    assert fleet_for_review_rw.sends == [(fleet_for_review_rw.sd, "W4", str(f), "review-T3")]
    assert fleet_for_review_rw.sd.resolve() == fleet_for_review_rw.sends[0][0].resolve()


def test_for_review_ids_by_comma_and_space(fleet_for_review_rw):
    (fleet_for_review_rw.plan).write_text(PLAN)
    (fleet_for_review_rw.sd / "progress.md").write_text("- commit T3 abc1234 a\n- commit T4 bcd2345 b\n")
    assert _go_for_review(fleet_for_review_rw, "--for-review", "T3,T4") == 0
    assert _go_for_review(fleet_for_review_rw, "--for-review", "T3", "T4") == 0
    assert [b[0] for b in fleet_for_review_rw.briefs] == [["T3", "T4"], ["T3", "T4"]]
    assert [s[3] for s in fleet_for_review_rw.sends] == ["review-T3,T4"] * 2
    assert (fleet_for_review_rw.sd / "briefs" / "review-T3-T4.md").is_file()


def test_for_review_package_reviews_its_committed_tasks(fleet_for_review_rw):
    fleet_for_review_rw.plan.write_text(PLAN.replace("## cli", "## Core lib", 1).replace("## Core lib\n\n### T4", "## other\n\n### T4"))
    assert _go_for_review(fleet_for_review_rw, "--package", "Core lib") == 0
    assert _go_for_review(fleet_for_review_rw, "--for-review", "--package", "Core lib") == 0
    assert fleet_for_review_rw.briefs == [(["T3"], "Core lib")] * 2
    assert fleet_for_review_rw.sends[0][3] == "review-core-lib" and fleet_for_review_rw.sends[0][2].endswith("review-core-lib.md")


def test_for_review_refuses_unknown_and_uncommitted(fleet_for_review_rw, capsys):
    capsys.readouterr()
    assert _go_for_review(fleet_for_review_rw, "--for-review", "T9") == 2
    assert "error: unknown task T9" in capsys.readouterr().err
    assert _go_for_review(fleet_for_review_rw, "--package", "nope") == 2
    assert "error: unknown package nope (packages: cli, Core lib)" in capsys.readouterr().err
    assert _go_for_review(fleet_for_review_rw, "--for-review", "T4") == 3
    assert "BLOCKED: T4 has no commit line in progress.md; run commit_task T4 first" in capsys.readouterr().out
    assert _go_for_review(fleet_for_review_rw, "--package", "Core lib") == 3
    assert "BLOCKED: no committed task in package Core lib" in capsys.readouterr().out
    assert fleet_for_review_rw.spawns == [] and fleet_for_review_rw.sends == []


def test_for_review_takes_ids_or_package_not_both(fleet_for_review_rw, capsys):
    capsys.readouterr()
    assert _go_for_review(fleet_for_review_rw, "--for-review", "T3", "--package", "cli") == 2
    assert "error: --for-review takes task ids or --package, not both" in capsys.readouterr().err
    assert _go_for_review(fleet_for_review_rw, "--for-review") == 2
    assert "error: --for-review needs task ids or --package" in capsys.readouterr().err
    assert fleet_for_review_rw.spawns == []


def test_for_review_records_the_reviewed_tasks_after_the_send(fleet_for_review_rw, capsys, monkeypatch):
    monkeypatch.setattr(fleet_io, "stop", lambda *a, **k: None)
    assert _go_for_review(fleet_for_review_rw, "--for-review", "T3") == 0
    assert json.loads((fleet_for_review_rw.sd / "fleet.json").read_text())["workers"]["W4"]["review"] == ["T3"]
    d = fleet_state.load(fleet_for_review_rw.sd); d["workers"].pop("W4"); fleet_state.save(fleet_for_review_rw.sd, d)
    fleet_for_review_rw.err = fleet_io.hc.HerdrError("agent_prompt_stalled", "stalled")
    capsys.readouterr()
    assert _go_for_review(fleet_for_review_rw, "--for-review", "T3") == 3
    assert "BLOCKED: W4 review-T3 not sent (stalled)" in capsys.readouterr().out
    assert "review" not in json.loads((fleet_for_review_rw.sd / "fleet.json").read_text())["workers"]["W4"]


def test_for_review_stops_the_reviewer_when_the_send_fails(fleet_for_review_rw, capsys, monkeypatch):
    stopped = []
    monkeypatch.setattr(fleet_io, "stop", lambda sd_, ids=None, *a, **k: stopped.append(list(ids)))
    fleet_for_review_rw.err = fleet_io.hc.HerdrError("agent_prompt_stalled", "stalled")
    capsys.readouterr()
    assert _go_for_review(fleet_for_review_rw, "--for-review", "T3") == 3
    assert "BLOCKED: W4 review-T3 not sent (stalled)" in capsys.readouterr().out
    assert stopped == [["W4"]]
    assert "review" not in json.loads((fleet_for_review_rw.sd / "fleet.json").read_text())["workers"]["W4"]


def test_for_dispatch_prints_review_hints(fleet_for_review_rw, capsys, monkeypatch):
    from superlite.workflow import dispatch
    monkeypatch.setattr(dispatch, "run", lambda *a, **k: ([], {}))
    monkeypatch.setattr(fleet_io, "review_hints", lambda sd, plan: [("T3", ["Complexity 6", "seam T1↔T3"])])
    monkeypatch.setattr(workflow_hints, "review_hints", lambda sd, plan: [("T3", ["Complexity 6", "seam T1↔T3"])])
    capsys.readouterr()
    assert _go_for_review(fleet_for_review_rw, "--for-dispatch") == 0
    sl = str(fleet_io.HERE / "sl")
    assert f"review: T3 (Complexity 6; seam T1↔T3); run {sl} fleet spawn --for-review T3 --plan {fleet_for_review_rw.plan}" in capsys.readouterr().out
    def bad(sd, plan): raise ValueError("bad")
    monkeypatch.setattr(fleet_io, "review_hints", bad)
    monkeypatch.setattr(workflow_hints, "review_hints", bad)
    assert _go_for_review(fleet_for_review_rw, "--for-dispatch") == 0
    assert "warning: no review hints (bad)" in capsys.readouterr().err


# --- fleet_review_hold_1373 -----------------------------------------------------------------------------------------
# #1373: a held task does not block its sharers' review; a released hold waits again.

def _go_review_hold(rw):
    return fleet_cli.main(["spawn", "--for-review", "T1", "--plan", str(rw.plan)])


def test_for_review_skips_held_sharer(fleet_for_review_rw, capsys):
    fleet_for_review_rw.plan.write_text(PLAN_REVIEW_HOLD)
    (fleet_for_review_rw.sd / "progress.md").write_text("- commit T1 abc1234 x\n- commit T3 abc1235 y\n- Hold T2: human\n")
    assert _go_review_hold(fleet_for_review_rw) == 0
    assert fleet_for_review_rw.spawns == ["package-reviewer"]


def test_for_review_released_hold_blocks_again(fleet_for_review_rw, capsys):
    fleet_for_review_rw.plan.write_text(PLAN_REVIEW_HOLD)
    (fleet_for_review_rw.sd / "progress.md").write_text("- commit T1 abc1234 x\n- commit T3 abc1235 y\n- Hold T2: x\n- Release T2\n")
    capsys.readouterr()
    assert _go_review_hold(fleet_for_review_rw) == 3
    assert "not committed yet" in capsys.readouterr().out
    assert fleet_for_review_rw.spawns == []


# --- fleet_round_queue_916 ------------------------------------------------------------------------------------------
# #916 item 3: a dispatch round starts the workers that fit and queues the rest while a worker is busy, instead of
# BLOCKED for every task; #917: the BLOCKED line says when every account's usage is unreadable.

BUSY = "machine busy after 0 s: memory pressure warn, 12% free, floor 15% (9 agents, about 0.4 GB each); largest non-agent process bigd 20.0 GB"
TAIL = "the next round sends it once a worker finishes, or pass --over-limit"


def gate(monkeypatch, answers):
    """ml.gate answers from the list (the last repeats); returns the recorded (what, wait_s) calls."""
    calls = []
    def fake(what, wait_s, over=False, poll_s=10.0, **k):
        calls.append((what, wait_s))
        return answers[min(len(calls) - 1, len(answers) - 1)]
    monkeypatch.setattr(machine_load, "gate", fake)
    return calls


@pytest.mark.skipif(REAL, reason="scripted dispatch lines need the in-process fake")
def test_round_starts_what_fits_and_queues_the_rest(dwld, monkeypatch, capsys):
    fleet_cli.main(["on", "--accounts", "claude1,claude3"]); capsys.readouterr()
    calls = gate(monkeypatch, [None, BUSY])
    dwld.lines = [("T2", FRESH), ("T3", FRESH), ("T4", FRESH)]
    assert _go(dwld) == 0
    assert capsys.readouterr().out.splitlines() == ["W1 T2 sent", f"QUEUED: T3 not sent ({BUSY}); {TAIL}", f"QUEUED: T4 not sent ({BUSY}); {TAIL}"]
    assert [w for _, w in calls][1:] == [0.0]  # W1 is busy: no wait for room, and T4 is not tried again


@pytest.mark.skipif(REAL, reason="scripted dispatch lines need the in-process fake")
def test_a_busy_worker_of_an_earlier_round_queues_without_waiting(dwld, monkeypatch, capsys):
    fleet_cli.main(["on", "--accounts", "claude1,claude3"])
    gate(monkeypatch, [None])
    dwld.lines = [("T2", FRESH)]
    assert _go(dwld) == 0
    capsys.readouterr()
    calls = gate(monkeypatch, [BUSY])
    dwld.lines = [("T3", FRESH), ("T4", "agent=W9 tier=sonnet")]
    assert _go(dwld) == 3
    assert capsys.readouterr().out.splitlines() == [f"QUEUED: T3 not sent ({BUSY}); {TAIL}", "BLOCKED: T4 not sent (unknown worker W9)"]
    assert calls == [("fleet spawn (implementer)", 0.0)]


@pytest.mark.skipif(REAL, reason="scripted dispatch lines need the in-process fake")
def test_no_busy_worker_still_blocks_after_the_wait(dwld, monkeypatch, capsys):
    fleet_cli.main(["on", "--accounts", "claude1,claude3"]); capsys.readouterr()
    calls = gate(monkeypatch, [BUSY])
    dwld.lines = [("T2", FRESH), ("T3", FRESH)]
    assert _go(dwld) == 3
    out = capsys.readouterr().out.splitlines()
    assert out == [f"BLOCKED: T2 not sent (fleet spawn: {BUSY}; rerun later, or pass --over-limit)", f"BLOCKED: T3 not sent (fleet spawn: {BUSY}; rerun later, or pass --over-limit)"]
    assert calls[0][1] > 99  # nothing in flight frees room: the round waits its budget first


@pytest.mark.skipif(REAL, reason="scripted dispatch lines need the in-process fake")
def test_every_account_unreadable_says_so(world, monkeypatch, capsys):
    fleet_cli.main(["on", "--accounts", "claude1,claude3"])
    bad = [acc("claude1", 1), acc("claude3", 3)]
    for a in bad:
        a["error"], a["limits"] = "claude exit 1: boom", []
    monkeypatch.setattr(fleet_cli.ac, "read_usage", lambda env=None: {"accounts": bad})
    with pytest.raises(SystemExit) as e:
        fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    out = capsys.readouterr().out.splitlines()
    assert e.value.code == 3
    assert out[0] == "BLOCKED: usage unreadable for every account (claude-profile usage failed); rerun when sl accounts shows a reading"
    assert "claude1: usage unreadable: claude exit 1: boom" in out


@pytest.mark.skipif(REAL, reason="scripted dispatch lines need the in-process fake")
def test_a_full_account_among_unreadable_ones_keeps_the_headroom_line(world, monkeypatch, capsys):
    fleet_cli.main(["on", "--accounts", "claude1,claude3"])
    bad = acc("claude3", 3); bad["error"], bad["limits"] = "boom", []
    monkeypatch.setattr(fleet_cli.ac, "read_usage", lambda env=None: {"accounts": [acc("claude1", 1, session=99), bad]})
    with pytest.raises(SystemExit):
        fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert capsys.readouterr().out.splitlines()[0] == "BLOCKED: no account with headroom"


# --- fleet_wave_research_903 ----------------------------------------------------------------------------------------

def set_role(world, wids, role):
    p = world.sd / "fleet.json"
    d = json.loads(p.read_text())
    for w in wids:
        d["workers"][w]["role"] = role
    p.write_text(json.dumps(d))


@pytest.mark.usefixtures("_sleep")
@pytest.mark.parametrize("r,want", [
    ({"status": "DONE", "findings": 3, "role": "research"}, False),
    ({"status": "DONE", "findings": 3, "role": "writer"}, False),
    ({"status": "DONE", "findings": 3, "role": "package-reviewer"}, True),
    ({"status": "DONE", "findings": 3}, True),
    ({"status": "BLOCKED", "findings": 0, "role": "research"}, True),
    ({"status": "APPROVED", "findings": 0, "partial": True, "role": "final-reviewer"}, True),
])
def test_wave_failure_examples(r, want):
    assert io.wave_failure(r) is want


@pytest.mark.usefixtures("_sleep")
def test_finish_result_carries_role(fleet_io_world, tmp_path):
    fleet(fleet_io_world, 2)
    set_role(fleet_io_world, ["W1"], "research")
    w = json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]
    assert io._finish(fleet_io_world.sd, "W1", w["W1"], "Status: DONE", "transcript")["role"] == "research"
    assert io._finish(fleet_io_world.sd, "W2", w["W2"], "Status: DONE", "transcript")["role"] == "implementer"


@pytest.mark.usefixtures("_sleep")
def test_wave_waits_for_both_research_workers(fleet_io_world, tmp_path):
    fleet(fleet_io_world, 2)
    set_role(fleet_io_world, ["W1", "W2"], "research")
    stop(fleet_io_world, tmp_path, "W1", 10, FINDINGS)
    stop(fleet_io_world, tmp_path, "W2", 40, "Status: DONE")
    out = io.wait(fleet_io_world.sd, None, 600000, wave=True)
    assert [r["id"] for r in out] == ["W1", "W2"] and out[0]["findings"] == 2
