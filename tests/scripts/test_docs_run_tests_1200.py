"""docs/tools.md: the run_tests rows name #1200, #1199, #1203 and #1197."""
from test_docs_b16 import TOOLS, row


def record_row():
    return next(ln for ln in TOOLS.splitlines() if ln.startswith("| `run_tests --task Tn --record` (#1176) |"))


def test_exit_4_clause_follows_missing_path_clause():
    assert ("no incident); a pytest exit 4 (a path, node id or option pytest cannot use) is a usage error "
            "(exit 2, `pytest usage error (exit 4): <pytest's ERROR: line> (cwd C)`, no incident; #1173); "
            "a non-Python run") in row("run_tests")


def test_gate_args_clause():
    text = row("run_tests")
    assert "gate options alone" in text
    assert "#1199" in text
    assert "only when the runner is pytest" in text
    assert "pytest exit 1 with no failing test" in text
    assert "makes the run a narrowed fast run)" not in text


def test_artifacts_clause():
    text = row("run_tests")
    assert "<tree>/.build/snapshot-artifacts" in text
    assert "#1203" in text


def test_record_row_names_fleet_wait():
    assert "fleet wait --tests" in record_row()
    assert "#1197" in record_row()


def test_rows_stay_one_line():
    assert row("run_tests").endswith(" |")
    assert record_row().endswith(" |")
