"""#1693: constraints and coordinator notes go before a review packet's `End of packet (N lines)` footer, with the counts updated."""
import os
import re
from pathlib import Path

import pytest
from test_fleet import SCRIPTS  # noqa: F401
from helpers.fleet import world  # noqa: F401
import fleet  # noqa: E402

HEAD = "## Coordinator notes"
RULE = "- Every check runs on the build machine."
SECTION = f"## Global constraints\n\nGlobal constraints:\n{RULE}\n"
NOTE = "check the seam X"


def block():
    return f"{HEAD}\n\n{fleet.FINAL_NOTE_INTRO}\n\n{NOTE}\n"


def packet(title="REVIEW REQUIRED", body="body"):
    """A packet as pt_review builds it: head line, body, footer."""
    text = (f"# Review packet: {title}\n"
            "This packet has {N} lines and ends with `End of packet ({N} lines)`; when one Read stops early, Read on with an offset.\n"
            f"{body}")
    n = str(text.count("\n") + 1 + 2)
    return text.replace("{N}", n) + f"\n\nEnd of packet ({n} lines)\n"


def assert_footer(text):
    n = len(text.splitlines())
    assert text.endswith(f"\n\nEnd of packet ({n} lines)\n")
    assert f"This packet has {n} lines and ends with `End of packet ({n} lines)`" in text


@pytest.fixture
def plan(tmp_path):
    p = tmp_path / "cplan.md"
    p.write_text(f"# Plan\n**Goal:** test.\n\nGlobal constraints:\n{RULE}\n\n"
                 "### T1 first · Complexity 3 (O-1) · Est. context 40k\n**Owns:** src/a.py\n")
    return p


def _setup(world, monkeypatch, text=None, placed=None):
    import fleet_io
    fleet.main(["on"])
    plan = Path(world.plan)
    plan.write_text(f"Global constraints:\n{RULE}\n\n" + plan.read_text())
    pk, note = world.proj / "packet.md", world.proj / "n.md"
    pk.write_text(packet() if text is None else text)
    note.write_text(NOTE + "\n")
    seen = {"spawn": [], "send": [], "remote": []}

    def spawn(*a, **k):
        remote = k.get("remote_brief")
        seen["remote"].append(remote)
        seen["spawn"].append(Path(remote).read_text() if remote else None)  # no local fallback: a dropped remote_brief must show
        return {"id": "W1"}

    def send_brief(sd, wid, brief, *a, **k):
        seen["send"].append(Path(brief).read_text())

    monkeypatch.setattr(fleet, "spawn", spawn)
    monkeypatch.setattr(fleet_io, "send_brief", send_brief)
    monkeypatch.setattr(fleet, "_placed", lambda *a, **k: placed)
    args = ["spawn", "--role", "final-reviewer", "--brief", str(pk), "--note", str(note), "--plan", str(plan)]
    return pk, seen, args


def test_before_footer_examples():
    t = "# Review packet: X\nThis packet has 5 lines and ends with `End of packet (5 lines)`; read on.\nbody\n\nEnd of packet (5 lines)\n"
    assert fleet.before_footer(t, "## Coordinator notes\n\nn\n") == (
        "# Review packet: X\nThis packet has 9 lines and ends with `End of packet (9 lines)`; read on.\n"
        "body\n\n## Coordinator notes\n\nn\n\nEnd of packet (9 lines)\n")
    assert fleet.before_footer("PACKET\n", "## B\n\nx\n") == "PACKET\n\n## B\n\nx\n"
    assert fleet.with_note(t, "  \n") == t


def test_with_constraints_goes_before_footer(plan):
    out = fleet.with_constraints(packet(), plan)
    assert out.index(SECTION) < out.index("\nEnd of packet (")
    assert_footer(out)


def test_with_constraints_without_footer_unchanged_bytes(plan):
    assert fleet.with_constraints("BRIEF\n", plan) == "BRIEF\n\n" + SECTION


def test_note_and_constraints_before_footer_counts_match(world, monkeypatch):
    _, seen, args = _setup(world, monkeypatch)
    assert fleet.main(args) == 0
    sent = seen["send"][0]
    assert 0 < sent.index("## Global constraints") < sent.index(HEAD) < sent.index("\nEnd of packet (")
    assert RULE in sent and NOTE in sent
    assert_footer(sent)


def test_same_note_twice_one_block_before_footer(world, monkeypatch):
    pk, _, args = _setup(world, monkeypatch)
    assert fleet.main(args) == 0
    assert fleet.main(args) == 0
    text = pk.read_text()
    assert text.count(HEAD) == 1
    assert text.count("## Global constraints") == 1
    assert re.search(re.escape(block()) + r"\nEnd of packet \(\d+ lines\)\n\Z", text)
    assert_footer(text)


def test_quoted_block_in_excerpt_does_not_count(world, monkeypatch):
    pk, _, args = _setup(world, monkeypatch)
    pk.write_text(packet(body=f"```\n{block()}```\nmore"))
    assert fleet.main(args) == 0
    text = pk.read_text()
    assert text.count(block()) == 2
    assert block() + "\nEnd of packet (" in text
    assert_footer(text)


def test_remote_brief_holds_constraints_and_note(world, monkeypatch):
    pk, seen, args = _setup(world, monkeypatch, placed="mxn")
    assert fleet.main(args) == 0
    assert seen["remote"] == [str(pk)]  # the placed spawn hands over this packet
    first = seen["spawn"][0]
    assert 0 < first.index(RULE) < first.index(NOTE) < first.index("\nEnd of packet (")
    assert_footer(first)


def test_write_failure_keeps_original_bytes(world, monkeypatch, capsys):
    pk, seen, args = _setup(world, monkeypatch)
    before = pk.read_bytes()
    real = os.replace

    def replace(src, dst, **k):
        if Path(dst).name == pk.name:
            raise PermissionError("denied")
        return real(src, dst, **k)

    monkeypatch.setattr(fleet.os, "replace", replace)
    assert fleet.main(args) == 2
    assert "error: cannot add the note to brief" in capsys.readouterr().err
    assert pk.read_bytes() == before
    assert seen["spawn"] == []
    assert not list(pk.parent.glob(".packet.md.*.tmp"))


def test_fast_path_packet_keeps_note_before_footer(world, monkeypatch):
    pk, _, args = _setup(world, monkeypatch, text=packet(title="FAST PATH"))
    assert fleet.main(args) == 0
    text = pk.read_text()
    assert text.splitlines()[0] == "# Review packet: FAST PATH"
    assert block() + "\nEnd of packet (" in text
    assert_footer(text)
