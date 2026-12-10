"""#1693: `fleet spawn --role final-reviewer --brief F --note FILE` appends FILE to F under ## Coordinator notes."""
from pathlib import Path
from test_fleet import SCRIPTS  # noqa: F401
from helpers.fleet import world  # noqa: F401
import fleet  # noqa: E402

USAGE = "error: --note is for --for-review, --package or --role final-reviewer --brief F"
HEAD = "## Coordinator notes"


def _setup(world, monkeypatch):
    import fleet_io
    fleet.main(["on"])
    packet, note = world.proj / "packet.md", world.proj / "n.md"
    packet.write_text("PACKET\n")
    note.write_text("check the seam X\n")
    seen = {"spawn": [], "send": []}

    def spawn(*a, **k):
        seen["spawn"].append(packet.read_text())
        return {"id": "W1"}

    def send_brief(sd, wid, brief, *a, **k):
        seen["send"].append(Path(brief).read_text())

    monkeypatch.setattr(fleet, "spawn", spawn)
    monkeypatch.setattr(fleet_io, "send_brief", send_brief)
    monkeypatch.setattr(fleet, "_placed", lambda *a, **k: None)
    args = ["spawn", "--role", "final-reviewer", "--brief", str(packet), "--note", str(note), "--plan", str(world.sd)]
    return packet, note, seen, args


def test_add_note_examples(tmp_path):
    p = tmp_path / "b.md"
    p.write_text("PACKET\n")
    assert fleet.add_note(p, "check X\n") is True
    want = f"PACKET\n\n{HEAD}\n\nThese notes add to the review packet above; review everything it lists all the same, and answer each note in a finding or a Checked: line.\n\ncheck X\n"
    assert p.read_text() == want
    assert fleet.add_note(p, "check X\n") is False
    assert p.read_text() == want
    assert fleet.add_note(p, "  \n") is False
    assert p.read_text() == want


def test_final_reviewer_note_reaches_sent_brief(world, monkeypatch):
    _, _, seen, args = _setup(world, monkeypatch)
    assert fleet.main(args) == 0
    sent = seen["send"][0]
    assert sent.startswith("PACKET")
    assert sent.endswith(f"{HEAD}\n\n{fleet.FINAL_NOTE_INTRO}\n\ncheck the seam X\n")


def test_note_is_in_brief_before_spawn(world, monkeypatch):
    _, _, seen, args = _setup(world, monkeypatch)
    assert fleet.main(args) == 0
    assert "check the seam X" in seen["spawn"][0]


def test_note_stays_last_after_plan_constraints(world, monkeypatch):
    plan = Path(world.plan)
    plan.write_text("Global constraints:\n- Every check runs on the build machine.\n\n" + plan.read_text())
    _, _, seen, args = _setup(world, monkeypatch)
    args[args.index("--plan") + 1] = str(plan)
    assert fleet.main(args) == 0
    sent = seen["send"][0]
    assert "- Every check runs on the build machine." in sent
    assert sent.endswith(f"{HEAD}\n\n{fleet.FINAL_NOTE_INTRO}\n\ncheck the seam X\n")


def test_second_spawn_same_note_adds_one_block(world, monkeypatch):
    packet, _, _, args = _setup(world, monkeypatch)
    assert fleet.main(args) == 0
    assert fleet.main(args) == 0
    assert packet.read_text().count(HEAD) == 1


def test_final_reviewer_note_without_brief_is_exit_2(world, capsys):
    fleet.main(["on"])
    note = world.proj / "n.md"
    note.write_text("x\n")
    n = len(world.fh.calls)
    assert fleet.main(["spawn", "--role", "final-reviewer", "--note", str(note), "--plan", str(world.sd)]) == 2
    assert USAGE in capsys.readouterr().err
    assert len(world.fh.calls) == n


def test_research_note_is_exit_2(world, capsys):
    fleet.main(["on"])
    note, brief = world.proj / "n.md", world.proj / "brief.md"
    note.write_text("x\n")
    brief.write_text("Look.\nOutput: out.md\n")
    assert fleet.main(["spawn", "--role", "research", "--brief", str(brief), "--note", str(note), "--plan", str(world.sd)]) == 2
    assert USAGE in capsys.readouterr().err
    assert brief.read_text() == "Look.\nOutput: out.md\n"


def test_unwritable_brief_is_exit_2(world, monkeypatch, capsys):
    packet, _, seen, args = _setup(world, monkeypatch)

    def deny(*a, **k):
        raise PermissionError("denied")

    monkeypatch.setattr(fleet, "add_note", deny)
    assert fleet.main(args) == 2
    assert f"error: cannot add the note to brief {packet.resolve()}: denied" in capsys.readouterr().err
    assert seen["spawn"] == []


def test_add_note_keeps_private_brief_mode(tmp_path):
    import os
    p = tmp_path / "b.md"
    p.write_text("PACKET\n")
    p.chmod(0o600)
    old = os.umask(0o022)
    try:
        assert fleet.add_note(p, "check X\n") is True
    finally:
        os.umask(old)
    assert (p.stat().st_mode & 0o777) == 0o600
