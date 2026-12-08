# tests/scripts/test_fleet_t3_cli.py: fleet commands under the T3 backend (T10)
import json
import pytest
from test_fleet import fleet, world  # noqa: F401  (world is a fixture; the import also sets sys.path)
import fleet_state as fs  # noqa: E402
import pool  # noqa: E402
import t3_accounts  # noqa: E402
import t3_projects  # noqa: E402
import t3_registry  # noqa: E402
import worker_backend as wb  # noqa: E402

STOP1 = "t3-stop: call t3_thread_interrupt threadId=thr-1 stop=true"


class FakeT3:
    name = "t3"

    def __init__(self, result="stopped", st=None, gone=False):
        self.calls, self.result, self.st, self.is_gone = [], result, st or {}, gone

    def stop(self, sd, wid, w): self.calls.append(("stop", wid)); return self.result

    def gone(self, sd, wid, w): self.calls.append(("gone", wid)); return self.is_gone

    def states(self, sds): self.calls.append(("states",)); return dict(self.st), True


def _use(monkeypatch, fake):
    monkeypatch.setattr(wb, "get", lambda name, client=None: fake if name == "t3" else wb.HerdrBackend(client))


def _rec(**kw):
    return {"name": "sl-proj-main-w1", "state": "ready", "role": "implementer", "backend": "t3", "thread": "thr-1", "account": "claude1", "task": None, **kw}


def _fleet(world, workers=None, backend="t3", pooled=()):
    (world.sd / "fleet.json").write_text(json.dumps({"on": True, "backend": backend, "workers": workers or {}}))
    if pooled:
        data = pool.load(world.sd / "pool.json")
        for wid in pooled:
            pool.add(data, wid, "sonnet", "T1").update({"backend": "t3", "account": "claude1"})
        pool.save(world.sd / "pool.json", data)


def _workers(world):
    return json.loads((world.sd / "fleet.json").read_text())["workers"]


def _pooled(world):
    return [a["id"] for a in json.loads((world.sd / "pool.json").read_text())["agents"]]


def _no_problems(monkeypatch):
    monkeypatch.setattr(t3_accounts, "launcher_problems", lambda *a, **k: [])


def test_on_default_backend(world, monkeypatch, capsys):
    _no_problems(monkeypatch)
    monkeypatch.setenv("SUPERLITE_HARNESS", "t3")
    assert fleet.main(["on"]) == 0
    assert "fleet: on accounts=auto backend=t3" in capsys.readouterr().err
    assert json.loads((world.sd / "fleet.json").read_text())["backend"] == "t3"
    monkeypatch.setenv("SUPERLITE_HARNESS", "claude-code")
    assert fleet.main(["on"]) == 0
    assert json.loads((world.sd / "fleet.json").read_text())["backend"] == "herdr"
    assert "backend=" not in capsys.readouterr().err
    (world.sd / "fleet.json").unlink()
    for prof in ("t3-child", "t3-unknown"):
        monkeypatch.setenv("SUPERLITE_HARNESS", prof)
        assert fleet.main(["on"]) == 2
        assert capsys.readouterr().err.strip() == f"error: fleet on: this T3 thread is {prof}; fleet runs only in a top-level T3 thread"
        assert not (world.sd / "fleet.json").exists()
        assert fleet.main(["on", "--backend", "herdr"]) == 2
        assert "fleet runs only in a top-level T3 thread" in capsys.readouterr().err
        assert not (world.sd / "fleet.json").exists()


def test_on_backend_flag(world, monkeypatch, capsys):
    monkeypatch.setenv("SUPERLITE_HARNESS", "t3")
    assert fleet.main(["on", "--backend", "herdr"]) == 0
    assert json.loads((world.sd / "fleet.json").read_text())["backend"] == "herdr"
    capsys.readouterr()
    (world.sd / "fleet.json").unlink()
    monkeypatch.setattr(t3_accounts, "launcher_problems", lambda *a, **k: ["claudeAgent_c1: /b/claude-t3 does not run the launcher"])
    assert fleet.main(["on", "--backend", "t3"]) == 2
    assert "claudeAgent_c1: /b/claude-t3 does not run the launcher" in capsys.readouterr().err
    assert not (world.sd / "fleet.json").exists()
    assert fleet.main(["on", "--backend", "pi"]) == 2
    assert capsys.readouterr().err.startswith("error: ")
    assert not (world.sd / "fleet.json").exists()
    _no_problems(monkeypatch)
    monkeypatch.setenv("SUPERLITE_HARNESS", "claude-code")
    assert fleet.main(["on", "--backend", "t3"]) == 0
    assert json.loads((world.sd / "fleet.json").read_text())["backend"] == "t3"


@pytest.mark.parametrize("argv", [
    ["spawn", "--machine", "box"],
    ["spawn", "--role", "lead", "--plan", "P"],
    ["restore"],
    ["resume", "W1", "--text", "x"],
    ["keys", "W1", "Enter"],
    ["run", "--layer", "headless"],
    ["spawn"],
])
def test_refusals_under_t3(world, monkeypatch, capsys, argv):
    _fleet(world, {"W1": _rec()})
    if argv == ["spawn"]:
        monkeypatch.setenv("GH_CONFIG_DIR", "/empty-gh")
    if "--plan" in argv:
        argv = argv[:-1] + [str(world.plan)]
    assert fleet.main(argv) == 2
    cap = capsys.readouterr()
    lines = cap.err.strip().splitlines()
    assert len(lines) == 1 and lines[0].startswith("error: ")
    if argv[0] == "run":
        assert "scripts/test_layers.py run headless" in lines[0] and "t3_background_wait" in lines[0]
    assert fs.load(world.sd)["workers"]["W1"]["state"] == "ready"


def test_refusal_table_has_every_command():
    assert set(fleet.T3_REFUSALS) >= {"machine", "lead", "restore", "resume", "keys", "run", "sealed"}
    assert all(v.startswith("error: ") and "\n" not in v for v in fleet.T3_REFUSALS.values())


def test_stop_stopping(world, monkeypatch, capsys):
    fake = FakeT3("stopping"); _use(monkeypatch, fake)
    _fleet(world, {"W1": _rec(state="busy", task="T1", sent=5)}, pooled=["W1"])
    assert fleet.main(["stop", "W1"]) == 3
    out = capsys.readouterr().out
    assert f"W1 stopping: {STOP1}" in out and "stopped W1" not in out
    w = _workers(world)["W1"]
    assert (w["state"], w["task"]) == ("stopping", "T1")
    assert _pooled(world) == ["W1"]
    assert fleet.stop(world.sd, ["W1"]) == []


def test_stop_idle_t3(world, monkeypatch, capsys):
    fake = FakeT3("stopped"); _use(monkeypatch, fake)
    _fleet(world, {"W1": _rec()}, pooled=["W1"])
    assert fleet.main(["stop", "W1"]) == 0
    assert "stopped W1" in capsys.readouterr().out
    assert _workers(world)["W1"]["state"] == "stopped"
    assert _pooled(world) == []


def test_finish_stopping(world, monkeypatch):
    n1, n2 = t3_registry.new_nonce(), t3_registry.new_nonce()
    for n in (n1, n2):
        t3_registry.write(n, {}, [], {})
    ws = {"W2": _rec(state="stopping", task="T2", thread="thr-2", nonce=n1), "W3": _rec(state="stopping", task="T3", thread="thr-3", nonce=n2)}
    fake = FakeT3(st={"t3:thr-2": "idle", "t3:thr-3": "working"}); _use(monkeypatch, fake)
    _fleet(world, ws, pooled=["W2", "W3"])
    assert fleet.finish_stopping(world.sd) == ["W2 stopped (thread thr-2 idle)"]
    got = _workers(world)
    assert (got["W2"]["state"], got["W2"]["task"]) == ("stopped", None)
    assert got["W3"]["state"] == "stopping" and got["W3"]["task"] == "T3"
    assert _pooled(world) == ["W3"]
    assert t3_registry.retired(n1) and not t3_registry.retired(n2)
    assert fleet.finish_stopping(world.sd) == []
    fake.st = {}  # a successful list without the thread: gone
    fake.st = {"t3:thr-3": "gone"}
    assert fleet.finish_stopping(world.sd) == ["W3 stopped (thread thr-3 gone)"]
    assert t3_registry.retired(n2) and _pooled(world) == []


def test_finish_stopping_unknown_keeps_stopping(world, monkeypatch):
    fake = FakeT3(st={"t3:thr-2": "unknown"}); _use(monkeypatch, fake)
    _fleet(world, {"W2": _rec(state="stopping", thread="thr-2")})
    assert fleet.finish_stopping(world.sd) == []
    assert _workers(world)["W2"]["state"] == "stopping"


def test_finish_stopping_runs_once_under_a_race(world, monkeypatch):
    n = t3_registry.new_nonce()
    t3_registry.write(n, {}, [], {})
    retired, inner = [], []
    monkeypatch.setattr(t3_registry, "retire", lambda nonce: retired.append(nonce))

    class Racing(FakeT3):
        def states(self, sds):
            if not inner:  # a second caller finishes the worker between this one's read and write
                inner.append(None)
                inner[0] = fleet.finish_stopping(world.sd)
            return super().states(sds)

    _use(monkeypatch, Racing(st={"t3:thr-2": "idle"}))
    _fleet(world, {"W2": _rec(state="stopping", task="T2", thread="thr-2", nonce=n)}, pooled=["W2"])
    got = [fleet.finish_stopping(world.sd), inner[0]]
    assert sorted(map(len, got)) == [0, 1]
    assert retired == [n]


def test_off_waits_for_stopping(world, monkeypatch, capsys):
    fake = FakeT3("stopping"); _use(monkeypatch, fake)
    monkeypatch.setattr(t3_projects, "remove_ours", lambda sd: pytest.fail("projects removed while a worker is stopping"))
    _fleet(world, {"W1": _rec(state="stopping", task="T1")}, pooled=["W1"])
    assert fleet.main(["off"]) == 3
    out = capsys.readouterr().out
    assert f"W1 stopping: {STOP1}" in out and "fleet: off" not in out
    assert fs.is_on(world.sd) and _workers(world)["W1"]["state"] == "stopping"
    assert _pooled(world) == ["W1"]


def test_off_removes_projects(world, monkeypatch, capsys):
    fake = FakeT3("stopped"); _use(monkeypatch, fake)
    monkeypatch.setattr(t3_projects, "remove_ours", lambda sd: ["t3: removed project proj-1 (/r)"])
    _fleet(world, {"W1": _rec()}, pooled=["W1"])
    assert fleet.main(["off"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines.index("t3: removed project proj-1 (/r)") < lines.index("fleet: off")
    assert not fs.is_on(world.sd)


def test_status_t3_line(world, monkeypatch, capsys):
    fake = FakeT3(); _use(monkeypatch, fake)
    _fleet(world, {"W1": _rec(state="busy", task="T1", sent=1 << 60), "W2": _rec(thread="thr-2", name="sl-proj-main-w2")}, pooled=["W1"])
    assert fleet.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "W2 ready account=claude1 thread=thr-2 task=-" in out and "pane=" not in out
    assert "restore:" not in out and "dead:" not in out
    got = _workers(world)
    assert (got["W1"]["state"], got["W1"]["task"]) == ("busy", "T1") and got["W2"]["state"] == "ready"
    fake.is_gone = True
    assert fleet.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "dead: W2" in out and "restore:" not in out
    assert _workers(world)["W2"]["state"] == "stopped"


def test_status_finishes_stopping(world, monkeypatch, capsys):
    fake = FakeT3(st={"t3:thr-2": "idle"}); _use(monkeypatch, fake)
    _fleet(world, {"W2": _rec(state="stopping", thread="thr-2", name="sl-proj-main-w2")})
    assert fleet.main(["status", "--all"]) == 0
    out = capsys.readouterr().out
    assert "W2 stopped (thread thr-2 idle)" in out
    assert _workers(world)["W2"]["state"] == "stopped"


def test_placement_skipped_under_t3(world, monkeypatch):
    import fleet_placement as fp
    monkeypatch.setattr(fp, "enabled", lambda sd: True)
    monkeypatch.setattr(fp, "choose", lambda sd, role, project, brief=None: "box")
    _fleet(world, backend="herdr")
    assert fleet._placed(world.sd, "implementer", world.proj) == "box"
    _fleet(world, backend="t3")
    assert fleet._placed(world.sd, "implementer", world.proj) is None


def test_spawn_machine_local_not_refused(world, monkeypatch, capsys):  # local is this machine: only another machine is Herdr-only
    _fleet(world, {"W1": _rec()})
    with pytest.raises(SystemExit):  # it fails later for other reasons
        fleet.main(["spawn", "--machine", "local"])
    assert fleet.T3_REFUSALS["machine"] not in capsys.readouterr().err
    assert fleet._t3_refusal(["spawn", "--machine", "local"]) is None
    assert fleet._t3_refusal(["spawn", "--machine", "box"]) == fleet.T3_REFUSALS["machine"]
