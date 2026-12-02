"""#1383: the lead progress line names the final-review round from the FR label review_gap records."""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "subagent-driven-development" / "scripts"))
import review_gap  # noqa: E402
import status  # noqa: E402
from test_status_lead_titles_1384 import three  # noqa: E402


def record(sd, label):
    (Path(sd) / review_gap.RECORD).write_text(json.dumps({"head": "1a2b3c4", "root": str(sd), "label": label, "t": 1}) + "\n", encoding="utf-8")


def test_round_of_reads_the_fr_label(tmp_path):
    record(tmp_path, "FR3")
    assert review_gap.round_of(tmp_path) == 3
    record(tmp_path, "")
    assert review_gap.round_of(tmp_path) is None
    (tmp_path / review_gap.RECORD).write_text("{bad", encoding="utf-8")
    assert review_gap.round_of(tmp_path) is None
    assert review_gap.round_of(tmp_path / "none") is None


def test_lead_progress_names_the_round(tmp_path, monkeypatch):
    wt, sd, w = three(tmp_path)
    monkeypatch.setattr(review_gap, "line", lambda d: None)
    record(sd, "FR2")
    assert re.search(r"workers busy \d+; final review round 2; question: none", status.lead_progress("W4", w))
