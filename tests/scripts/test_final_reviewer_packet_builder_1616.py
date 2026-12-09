from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AGENT = (ROOT / "agents" / "final-reviewer.md").read_text(encoding="utf-8")
INLINE = "`sl plan_tools packet --inline --spec <spec.md> --base <start-sha>`"


def description():
    head = AGENT.split("---\n", 2)[1]
    line = next(l for l in head.splitlines() if l.startswith("description: "))
    return line[len("description: "):]


def test_description_names_the_packet_builder_1616():
    d = description()
    assert "Reviews from .superlite/review-packet.md, written by `sl plan_tools packet` (an inline build runs " + INLINE + ")," in d
    assert ": " not in d and " #" not in d


def test_body_names_the_packet_builder_1616():
    body = AGENT.split("---\n", 2)[2]
    assert "`sl plan_tools packet` writes `.superlite/review-packet.md`; an inline build runs " + INLINE + "." in body
    assert "$SL" not in AGENT


def test_later_round_never_takes_the_fast_path_1604():
    fast = next(l for l in AGENT.splitlines() if l.startswith("- Fast path:"))
    assert fast.endswith("A packet with section 0b (a later round) never takes it either.")
