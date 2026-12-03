"""Runtime bugs the strict ty set exposed in finish (#1360)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

import finish  # noqa: E402


def test_log_auto_never_raises_on_a_malformed_first_stop(monkeypatch):
    import feedback

    added = []
    monkeypatch.setattr(feedback, "version", lambda: "0")
    monkeypatch.setattr(feedback, "add_auto", lambda *a, **k: added.append(a) or True)
    assert finish.log_auto([("rule-block",), ("no-result", "run_tests", "t")]) == 1
    assert added == [("run_tests", "no-result", "t", "0")]
