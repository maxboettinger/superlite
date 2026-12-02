# tests/scripts/test_fleet_docs_1366.py - docs/fleet.md holds the wait/report/stop/spawn sentences and the timeout unit table (#1366)
from pathlib import Path

DOC = (Path(__file__).resolve().parents[2] / "docs" / "fleet.md").read_text(encoding="utf-8")

SENTENCES = [
    "- A done or idle worker without a stop record for the send is read from its transcript first (its newest turn, when it began after the send and holds a status); the screen is the fallback, and a screen report whose capture fills the 80 lines wait reads starts with `cut: screen capture, start may be missing (last 80 pane lines; the transcript held no report)` (#1366).",
    "- `Wn T3 IDLE-BG (its turn ended while its own background work runs: <command>; ...)`: the turn ended while the worker's own background shell runs, named from the process list when one is found; a stop record at least 5 min old whose transcript holds a complete report (a Status line and the JSON block) is collected then (#1366).",
    "- `fleet report <label>` reads the run folder of the worker that held the label (its `state_dir`); `fleet report Wn` for a worker stopped before its report was collected prints `error: Wn L was stopped before its report was collected; transcript: <path>` (exit 1) instead of an older report (#1366).",
    "- Stopping a worker whose report was not collected prints `Wn L: stopped before its report was collected; transcript: <path>` on stderr (#1366).",
    "- A spawn that sends a brief prints `Wn L report: <run>/fleet/reports/<id>.json` after its `Wn L sent` line (#1366).",
    "Timeout units (#1366):",
]
TABLE = [
    "| Flag | Unit |",
    "| `fleet wait --timeout`, `fleet spawn --wait --timeout` | ms; a bare 1 to 999 is seconds (`fleet wait` adds a note), a bare 1000 to 59999 is refused, `580s`, `9m` and `1500ms` work, `0` waits without a limit; default 540000 |",
    "| `fleet spawn --machine-wait` | seconds (default 100) |",
    "| `run_tests --wait --timeout` | seconds |",
    "| `backlog wait --timeout`, `backlog run --timeout` | seconds |",
    "| `golden run --timeout` | seconds |",
]


def test_fleet_docs_1366_sentences():
    assert [DOC.count(s) for s in SENTENCES] == [1] * len(SENTENCES)


def test_fleet_docs_timeout_table():
    lines = DOC.splitlines()
    assert [lines.count(r) for r in TABLE] == [1] * len(TABLE)
