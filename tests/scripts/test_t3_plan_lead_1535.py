# tests/scripts/test_t3_plan_lead_1535.py: a T3 main starts a plan lead in a Herdr pane, as backlog mode starts its batch leads (#1535)
import json
from helpers.fleet import world  # noqa: F401  (world is a fixture; the import also sets sys.path)
import fleet  # noqa: E402
import fleet_io  # noqa: E402
import machine_load  # noqa: E402
import trees  # noqa: E402
import worker_backend as wb  # noqa: E402
from superlite.fleet import adapters as fa  # noqa: E402


class NoT3:
    name = "t3"

    def spawn(self, *a, **k):
        raise AssertionError("a lead never starts as a T3 thread")

    def live(self, own):
        return {}


def test_plan_lead_under_t3_starts_in_a_herdr_pane(world, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    (world.sd / "fleet.json").write_text(json.dumps({"on": True, "backend": "t3", "workers": {}}))
    other = tmp_path / "other"
    (other / ".git").mkdir(parents=True)
    (other / ".superlite").mkdir()
    brief = tmp_path / "lead.md"
    brief.write_text("# Lead brief\nBuild the plan in its worktree.\n")
    monkeypatch.setattr(machine_load, "gate", lambda *a, **k: None)
    monkeypatch.setattr(trees, "disk_gate", lambda p: ("ok", "disk: fine"))
    sent = []
    monkeypatch.setattr(fleet_io, "send_brief", lambda sd, wid, b, label="", **k: sent.append((wid, b, label)))
    monkeypatch.setattr(wb, "get", lambda name, client=None: NoT3() if name == "t3" else fa.HerdrBackend(client))
    assert fleet.main(["spawn", "--role", "lead", "--plan", str(other / ".superlite"), "--brief", str(brief)]) == 0
    cap = capsys.readouterr()
    assert "Herdr-only" not in cap.err and "W1 lead " in cap.out
    w = json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]
    assert w["role"] == "lead" and wb.of_worker(w) == "herdr" and w["pane_id"] and w["lead_sd"] == str((other / ".superlite").resolve())
    assert any(c[0] == "start_agent" for c in world.fh.calls)
    assert sent == [("W1", str(brief.resolve()), "lead-other")]
