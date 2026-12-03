"""A malformed stop must not undo the count of the stop logged before it (#1360)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

import finish  # noqa: E402


def test_log_auto_keeps_the_earlier_count_when_a_later_stop_is_malformed(monkeypatch, tmp_path):
    import feedback

    added = []
    monkeypatch.setattr(feedback, "version", lambda: "0")
    monkeypatch.setattr(feedback, "add_auto", lambda *a, **k: added.append(a) or True)
    stops = [("no-result", "run_tests", "t"), ("rule-block",)]
    run = str(tmp_path / "incidents.jsonl")
    assert finish.log_auto(stops, run) == 1
    assert finish.log_auto(stops, run) == 0
    assert len(added) == 1
