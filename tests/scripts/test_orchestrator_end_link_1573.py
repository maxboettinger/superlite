"""`orchestrator end` removes worktree.json with the inline-flow marker (#1573)."""
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"


def test_end_removes_link_with_marker(tmp_path):
    sys.path.insert(0, str(SCRIPTS))
    import orchestrator
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "orchestrator.json").write_text("{}", encoding="utf-8")
    (sd / "inline-flow.json").write_text('{"flow":"small"}', encoding="utf-8")
    (sd / "worktree.json").write_text('{"path": "/w", "at": 1}\n', encoding="utf-8")
    orchestrator.end(sd)
    assert not (sd / "inline-flow.json").exists()
    assert not (sd / "worktree.json").exists()
