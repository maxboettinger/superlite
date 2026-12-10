# tests/scripts/test_inline_red_gaps_1793.py - inline_red_gaps lists the missing red runs of an inline run (#1793)
import json
import os
import time
from pathlib import Path

from test_fleet_io import world, io  # noqa: F401  (io is the module)

WHEN = time.strftime("%Y-%m-%d %H:%M", time.localtime(0))
OWN = f"no failing run_tests run logged since {WHEN} for tests/test_a.py: take your fix out, run the test red, put it back (a fixer's fix shows it in its `- red:` line)"


def report(sd, label, text, role="fixer", mtime=None):
    d = Path(sd) / "fleet" / "reports"; d.mkdir(parents=True, exist_ok=True)
    md = d / f"{label}.md"; md.write_text(text)
    js = d / f"{label}.json"
    js.write_text(json.dumps({"id": label, "label": label, "role": role, "status": "DONE", "report": str(md)}))
    if mtime is not None:
        os.utime(js, (mtime, mtime)); os.utime(md, (mtime, mtime))


def incidents(sd, *entries):
    (Path(sd) / "incidents.jsonl").write_text("".join(json.dumps(e) + "\n" for e in entries))


def inc(file="tests/test_a.py", kind="test-failure", resolution="open", epoch=5.0, agent="run_tests"):
    return {"file": file, "kind": kind, "resolution": resolution, "epoch": epoch, "agent": agent}


def test_fixer_line_without_red(tmp_path):
    report(tmp_path, "F1", "FIXED - x off by one\n")
    assert io.inline_red_gaps(tmp_path, 0.0, []) == ["fixer F1: `FIXED - x off by one` has no `- red:` line"]


def test_fixer_red_without_failure(tmp_path):
    report(tmp_path, "F1", "FIXED - x - red: 3 passed\n")
    assert io.inline_red_gaps(tmp_path, 0.0, []) == ["fixer F1: `FIXED - x` red `3 passed` names no failing test"]


def test_fixer_proven_red_and_no_test_lines_pass(tmp_path):
    report(tmp_path, "F1", "FIXED - x - red: 1 failed, 2 passed\n- FIXED - y - no test: doc-only\n")
    assert io.inline_red_gaps(tmp_path, 0.0, []) == []


def test_not_fixed_and_implementer_reports_ignored(tmp_path):
    report(tmp_path, "F1", "NOT_FIXED - z - reason\n")
    report(tmp_path, "T1", "FIXED - q\n", role="implementer")
    assert io.inline_red_gaps(tmp_path, 0.0, []) == []


def test_old_fixer_report_ignored(tmp_path):
    report(tmp_path, "F1", "FIXED - x\n", mtime=100)
    assert io.inline_red_gaps(tmp_path, 200.0, []) == []


def test_own_test_without_incident(tmp_path):
    incidents(tmp_path)
    assert io.inline_red_gaps(tmp_path, 0.0, ["tests/test_a.py"]) == [OWN]


def test_open_incident_proves_red(tmp_path):
    for f in ("tests/test_a.py", "./tests/test_a.py", "/w/x/tests/test_a.py"):
        incidents(tmp_path, inc(file=f))
        assert io.inline_red_gaps(tmp_path, 0.0, ["tests/test_a.py"]) == []


def test_fixed_or_old_incident_does_not_count(tmp_path):
    incidents(tmp_path, inc(resolution="fixed"))
    assert io.inline_red_gaps(tmp_path, 0.0, ["tests/test_a.py"]) == [OWN]
    incidents(tmp_path, inc(epoch=5.0))
    got = io.inline_red_gaps(tmp_path, 10.0, ["tests/test_a.py"])
    assert len(got) == 1 and got[0].startswith("no failing run_tests run logged since ")


def test_non_test_files_ignored(tmp_path):
    assert io.inline_red_gaps(tmp_path, 0.0, ["src/a.py", "README.md"]) == []


def test_files_cut_after_five(tmp_path):
    files = [f"tests/test_{i}.py" for i in range(7)]
    got = io.inline_red_gaps(tmp_path, 0.0, files)
    assert len(got) == 1 and "for tests/test_0.py, tests/test_1.py, tests/test_2.py, tests/test_3.py, tests/test_4.py and 2 more:" in got[0]


def test_bad_json_skipped(tmp_path):
    d = tmp_path / "fleet" / "reports"; d.mkdir(parents=True)
    (d / "bad.json").write_text("{nope")
    (tmp_path / "incidents.jsonl").write_text("not json\n[1]\n")
    assert io.inline_red_gaps(tmp_path, 0.0, ["tests/test_a.py"]) == [OWN]


def test_accepted_closing_row_alone_does_not_count(tmp_path):
    for res in ("accepted", "wontfix", "fixed"):
        incidents(tmp_path, inc(resolution=res))
        assert io.inline_red_gaps(tmp_path, 0.0, ["tests/test_a.py"]) == [OWN]


def test_open_row_then_fixed_row_counts(tmp_path):
    incidents(tmp_path, inc(), inc(resolution="fixed"))
    assert io.inline_red_gaps(tmp_path, 0.0, ["tests/test_a.py"]) == []


def test_manual_incident_does_not_count(tmp_path):
    incidents(tmp_path, inc(agent="coordinator"))
    assert io.inline_red_gaps(tmp_path, 0.0, ["tests/test_a.py"]) == [OWN]


def test_same_name_in_two_packages_needs_its_own_run(tmp_path):
    incidents(tmp_path, inc())
    files = ["packages/a/tests/test_a.py", "packages/b/tests/test_a.py"]
    got = io.inline_red_gaps(tmp_path, 0.0, files)
    assert len(got) == 1 and "for packages/a/tests/test_a.py, packages/b/tests/test_a.py:" in got[0]


def test_unique_suffix_matches(tmp_path):
    incidents(tmp_path, inc())
    assert io.inline_red_gaps(tmp_path, 0.0, ["packages/a/tests/test_a.py"]) == []


def test_four_field_summary_red(tmp_path):
    report(tmp_path, "F1", "FIXED - x - red: 0 1 0 0.4\n")
    assert io.inline_red_gaps(tmp_path, 0.0, []) == []


def test_four_field_summary_green(tmp_path):
    report(tmp_path, "F1", "FIXED - x - red: 3 0 0 0.4\n")
    assert io.inline_red_gaps(tmp_path, 0.0, []) == ["fixer F1: `FIXED - x` red `3 0 0 0.4` names no failing test"]


def test_zero_failure_forms_are_gaps(tmp_path):
    for red in ("failed=0", "no failures"):
        report(tmp_path, "F1", f"FIXED - x - red: {red}\n")
        assert io.inline_red_gaps(tmp_path, 0.0, []) == [f"fixer F1: `FIXED - x` red `{red}` names no failing test"]


def test_remote_fixer_red_covers_its_test(tmp_path):
    report(tmp_path, "F1", "FIXED - x - red: 1 failed, 2 passed\nregression test tests/test_a.py\n")
    incidents(tmp_path)
    got = io.inline_red_gaps(tmp_path, 0.0, ["tests/test_a.py", "tests/test_b.py"])
    assert len(got) == 1 and " for tests/test_b.py:" in got[0]


def test_fixer_without_proven_red_covers_nothing(tmp_path):
    report(tmp_path, "F1", "FIXED - x - red: 3 passed\nregression test tests/test_a.py\n")
    incidents(tmp_path)
    got = io.inline_red_gaps(tmp_path, 0.0, ["tests/test_a.py"])
    assert got[0].startswith("fixer F1:") and got[1] == OWN


def test_red_gap_unchanged():
    import test_red_gap_reports_1379 as t
    assert io.red_gap("/nonexistent", "T1", ["tests/test_a.py"]) is None


def test_precollection_failure_is_a_gap(tmp_path):
    report(tmp_path, "F1", "FIXED - x - red: run_tests failed before collecting tests\n")
    assert io.inline_red_gaps(tmp_path, 0.0, []) == ["fixer F1: `FIXED - x` red `run_tests failed before collecting tests` names no failing test"]


def test_code_formatted_summary_is_proven(tmp_path):
    report(tmp_path, "F1", "FIXED - x - red: `0 1 0 0.4`\nFIXED - y - red: `tests (fast): 2 passed, 4 failed`\n")
    assert io.inline_red_gaps(tmp_path, 0.0, []) == []


def test_no_test_marker_wins_over_red_marker(tmp_path):
    report(tmp_path, "F1", "FIXED - x - no test: doc-only - red: none\n")
    assert io.inline_red_gaps(tmp_path, 0.0, []) == []


def test_absolute_path_credits_longest_changed_file_only(tmp_path):
    incidents(tmp_path, inc(file="/r/pkg/tests/test_a.py"))
    got = io.inline_red_gaps(tmp_path, 0.0, ["pkg/tests/test_a.py", "tests/test_a.py"])
    assert len(got) == 1 and " for tests/test_a.py:" in got[0]


def test_relative_path_ambiguous_before_filtering(tmp_path):
    report(tmp_path, "F1", "FIXED - x - red: 1 failed\nregression pkg/tests/test_a.py\n")
    incidents(tmp_path, inc(file="tests/test_a.py"))
    got = io.inline_red_gaps(tmp_path, 0.0, ["pkg/tests/test_a.py", "other/tests/test_a.py"])
    assert len(got) == 1 and " for other/tests/test_a.py:" in got[0]
