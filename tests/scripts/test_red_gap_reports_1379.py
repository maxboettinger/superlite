# tests/scripts/test_red_gap_reports_1379.py - a red run in any implementer report of a task counts, also after a follow-up overwrote the report (#1379)
import json
import os
from pathlib import Path

from helpers.fleet import fleet_io_world as world, io  # noqa: F401  (world is a fixture)

OWNS = ["tests/test_a.py"]
NONE = "none - no test"


def put(sd, name, label, role="implementer", mtime=None, **rep):
    d = Path(sd) / "fleet" / "reports"; d.mkdir(parents=True, exist_ok=True)
    p = d / name; p.write_text(json.dumps({"label": label, "role": role, **rep}))
    if mtime is not None:
        os.utime(p, (mtime, mtime))


def test_red_gap_any_report_counts(tmp_path):
    put(tmp_path, "T1.json", "T1,T2", mtime=1000, red="", reds={"T2": "1 failed"})
    put(tmp_path, "T2.json", "T2", mtime=2000, red=NONE)
    assert io.red_gap(tmp_path, "T2", OWNS) is None


def test_red_gap_newest_gap_when_none_proves(tmp_path):
    put(tmp_path, "T2.json", "T2", red=NONE)
    assert io.red_gap(tmp_path, "T2", OWNS) == f"its report says `{NONE}`, but it owns test files (tests/test_a.py)"


def test_overwrite_carries_reds_before(world):
    w = {"role": "implementer", "task": "T2"}
    d = world.sd / "fleet" / "reports"; d.mkdir(parents=True, exist_ok=True)
    jp, mp = d / "T2.json", d / "T2.md"
    body = lambda red: "Status: DONE\n```json\n" + json.dumps({"status": "DONE", "files": ["a.py"], "tests": "3 passed", "red": red, "findings": [], "summary": "ok"}) + "\n```"
    io._result(world.sd, "W1", w, body("1 failed"), "transcript", "T2", jp, mp)
    io._result(world.sd, "W1", w, body(NONE), "transcript", "T2", jp, mp)
    assert json.loads(jp.read_text())["reds_before"] == {"T2": "1 failed"}
    assert io.red_gap(world.sd, "T2", OWNS) is None


def test_red_gap_fixer_red_ignored(tmp_path):
    put(tmp_path, "T2f.json", "T2", role="fixer", mtime=3000, red="1 failed")
    put(tmp_path, "T2.json", "T2", mtime=1000, red=NONE)
    assert io.red_gap(tmp_path, "T2", OWNS) == f"its report says `{NONE}`, but it owns test files (tests/test_a.py)"


def test_red_gap_reds_before_survives_label_overwrite(tmp_path):  # a T1-only overwrite of the batch T1.json keeps T2's proven red
    put(tmp_path, "T1.json", "T1", mtime=2000, red="1 failed", reds_before={"T1": "1 failed", "T2": "1 failed"})
    put(tmp_path, "T2.json", "T2", mtime=3000, red=NONE)
    assert io.red_gap(tmp_path, "T2", OWNS) is None
