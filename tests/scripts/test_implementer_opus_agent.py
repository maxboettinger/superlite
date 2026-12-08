from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def split(p):
    text = (ROOT / p).read_text(encoding="utf-8")
    _, front, body = text.split("---\n", 2)
    return front, body


def test_opus_agent_matches_implementer():
    front, body = split("agents/implementer-opus.md")
    base_front, base_body = split("agents/implementer.md")
    assert body == base_body
    lines = front.splitlines()
    assert "name: implementer-opus" in lines
    assert "model: opus" in lines
    assert "effort: medium" in lines
    disallowed = [l for l in base_front.splitlines() if l.startswith("disallowedTools:")]
    assert disallowed and disallowed[0] in lines
