"""#1533: a research role's fixture carries the researcher agent type for any rule, and corpus files are private (0o600, 0o700 folders)."""
from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

BENCH = Path(__file__).resolve().parents[2] / "bench"
sys.path.insert(0, str(BENCH))
from guard_replay import corpus  # noqa: E402


def test_fixture_for_research_role_any_rule():
    fx = corpus.fixture_for("kill-pattern", "research", "W2", "Bash", "pkill x")
    assert fx.agent_type == "superlite:researcher"
    assert fx.agent_id is None
    assert fx.role == "research"
    assert fx.worker == "W2"

    fx = corpus.fixture_for("kill-pattern", "implementer", "W1", "Bash", "pkill x")
    assert fx.agent_type is None


def test_write_jsonl_private_modes(tmp_path):
    path = tmp_path / "a" / "b" / "rows.jsonl"
    corpus.write_jsonl(path, [{"x": 1}])
    assert stat.S_IMODE(os.stat(path.parent).st_mode) == 0o700
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_write_jsonl_rows_never_hit_a_readable_file(tmp_path, monkeypatch):
    # An existing folder keeps its mode, so the file must be private before any row is written.
    folder = tmp_path / "shared"
    folder.mkdir(mode=0o755)
    os.chmod(folder, 0o755)
    seen: list[int] = []
    real_dumps = corpus.json.dumps

    def spy(*args, **kwargs):
        seen.extend(stat.S_IMODE(os.stat(p).st_mode) for p in folder.iterdir())
        return real_dumps(*args, **kwargs)

    monkeypatch.setattr(corpus.json, "dumps", spy)
    corpus.write_jsonl(folder / "rows.jsonl", [{"x": 1}, {"x": 2}])
    assert seen
    assert all(mode == 0o600 for mode in seen)
