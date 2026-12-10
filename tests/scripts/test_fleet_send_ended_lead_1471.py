"""fleet send --text to a lead whose run ended starts with a reopen line (#1471)."""
import json
from datetime import datetime

from helpers.fleet import fleet_io_world as world  # noqa: F401
import fleet_io as io
import run_archive
from superlite.core.stores import archive as archive_store  # noqa: E402 | run_dirs moved there (W2.0); fleet_io reads it there

SPAWNED = 1_764_700_000_000  # ms
START = "Your run has ended: before this work reopen it with "


def setup(w, role="lead", archive_ended=SPAWNED / 1000 + 600, orch=False):
    lsd = w.proj / "wt" / ".superlite"
    lsd.mkdir(parents=True)
    if orch:
        (lsd / "orchestrator.json").write_text("{}")
    if archive_ended is not None:
        run = lsd / "runs" / "r1"
        run.mkdir(parents=True)
        (run / "run.json").write_text(json.dumps({"ended": datetime.fromtimestamp(archive_ended).isoformat(timespec="seconds")}))
    data = json.loads((w.sd / "fleet.json").read_text())
    data["workers"]["W1"].update({"role": role, "lead_sd": str(lsd), "spawned": SPAWNED})
    (w.sd / "fleet.json").write_text(json.dumps(data))
    return lsd


def sent(w):
    return [c[2] for c in w.fh.calls if c[0] == "prompt"][-1]


def test_send_to_ended_lead_starts_with_reopen_line(world):
    setup(world)
    io.send_text(world.sd, "W1", "fix X")
    t = sent(world)
    assert t.startswith(START) and "orchestrator set ai --plan .superlite" in t and "fix X" in t


def test_send_to_open_lead_has_no_reopen_line(world):
    setup(world, orch=True)
    io.send_text(world.sd, "W1", "fix X")
    assert "Your run has ended" not in sent(world)


def test_lead_without_archive_has_no_reopen_line(world):
    setup(world, archive_ended=None)
    io.send_text(world.sd, "W1", "fix X")
    assert "Your run has ended" not in sent(world)


def test_archive_before_the_spawn_does_not_count(world):
    setup(world, archive_ended=SPAWNED / 1000 - 60)
    io.send_text(world.sd, "W1", "fix X")
    assert "Your run has ended" not in sent(world)


def test_implementer_gets_no_reopen_line(world):
    setup(world, role="implementer")
    io.send_text(world.sd, "W1", "fix X")
    assert "Your run has ended" not in sent(world)


def test_lookup_error_sends_plain_text(world, monkeypatch):
    setup(world)

    def boom(sd):
        raise RuntimeError("x")
    monkeypatch.setattr(run_archive, "run_dirs", boom)
    monkeypatch.setattr(archive_store, "run_dirs", boom)
    io.send_text(world.sd, "W1", "fix X")
    assert "Your run has ended" not in sent(world) and "fix X" in sent(world)


def test_reopen_line_names_the_commands():
    t = io.reopen_line()
    assert t.startswith(START) and "finish --plan .superlite" in t and "orchestrator end --plan .superlite" in t
