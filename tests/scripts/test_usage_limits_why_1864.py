"""#1864: a usage-limits mark carries its reason; status_line groups the accounts by reason."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))
import usage_limits as ul  # noqa: E402

REF = 1796810400000  # Dec 09 10:00 UTC
T1 = 1796826000000  # Dec 09 14:20 UTC
T2 = 1796896800000  # Dec 10 10:00 UTC


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(ul.time, "time", lambda: REF / 1000)


def test_reason_stored_and_read():
    ul.mark("c3", T2, why="subscription unusable")
    ul.mark("c1", T1)
    assert ul.reasons(REF) == {"c1": "usage limit", "c3": "subscription unusable"}
    data = json.loads(ul._path().read_text())
    assert data["accounts"] == {"c1": T1, "c3": T2} and data["why"] == {"c3": "subscription unusable"}


def test_status_line_groups_by_reason():
    ul.mark("c3", T2, why="subscription unusable")
    ul.mark("c1", T1)
    assert ul.status_line(REF, "UTC") == "accounts limited: c1 until Dec 09 14:20 (usage limit); c3 until Dec 10 10:00 (subscription unusable)"


def test_status_line_unchanged_without_reasons():
    ul.mark("c3", T1)
    ul.mark("c1", T1)
    assert ul.status_line(REF, "UTC") == "accounts limited: c1 until Dec 09 14:20, c3 until Dec 09 14:20 (usage limit)"


def test_reason_follows_the_later_time():
    ul.mark("c3", T2, why="subscription unusable")
    ul.mark("c3", T1)
    assert ul.active(REF) == {"c3": T2} and ul.reasons(REF) == {"c3": "subscription unusable"}
    ul.mark("c3", T2 + 1)
    assert ul.reasons(REF) == {"c3": "usage limit"}


def test_expired_entry_drops_its_reason(monkeypatch):
    ul.mark("c3", T1, why="subscription unusable")
    monkeypatch.setattr(ul.time, "time", lambda: (T1 + 1) / 1000)
    ul.mark("c1", T2)
    data = json.loads(ul._path().read_text())
    assert data["accounts"] == {"c1": T2} and data.get("why", {}) == {}


def test_old_file_without_why():
    p = ul._path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"accounts": {"c3": T1}}))
    assert ul.active(REF) == {"c3": T1} and ul.reasons(REF) == {"c3": "usage limit"}
