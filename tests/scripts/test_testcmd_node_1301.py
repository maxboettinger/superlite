"""#1301: run_tests reads node --test summary blocks, spec (`ℹ`) and TAP (`#`) form."""
from __future__ import annotations

import json
import os
import subprocess
import sys

from _fixtures import DISK_FREE
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import testcmd  # noqa: E402


def lines(*items):
    return "\n".join(items) + "\n"


def summary(prefix, tests, passed, failed, cancelled=0, skipped=0, todo=0, ms="83.651917"):
    keys = [("tests", tests), ("suites", 0), ("pass", passed), ("fail", failed), ("cancelled", cancelled), ("skipped", skipped), ("todo", todo), ("duration_ms", ms)]
    return [f"{prefix} {k} {v}" for k, v in keys]


SPEC_GREEN = lines("✔ adds (0.26ms)", "﹣ skipped one (0.04ms) # SKIP", "✔ todo one (0.03ms) # TODO",
                   *summary("ℹ", 3, 1, 0, skipped=1, todo=1))
TAP_GREEN = lines("TAP version 13", "# Subtest: adds", "ok 1 - adds", "  ---", "  duration_ms: 0.26", "  ...",
                  "ok 2 - skipped one # SKIP", "ok 3 - todo one # TODO", "1..3",
                  *summary("#", 3, 1, 0, skipped=1, todo=1, ms="86.51"))
SPEC_RED = lines("✔ adds (0.27ms)", "✖ breaks (0.90ms)", *summary("ℹ", 2, 1, 1, ms="94.6"), "", "✖ failing tests:", "",
                 "test at r.test.mjs:4:1", "✖ breaks (0.90ms)", "  AssertionError [ERR_ASSERTION]: 1 == 2")
TAP_RED = lines("ok 1 - adds", "not ok 2 - breaks", "  ---", "  error: '1 == 2'", "  ...", "1..2",
                *summary("#", 2, 1, 1, ms="91.6"))


def triple(r):
    return (r["passed"], r["failed"], r["skipped"])


def test_spec_green():
    r = testcmd.parse_output(SPEC_GREEN, 0)
    assert triple(r) == (1, 0, 2) and r["counted"] is True and r["names"] == []


def test_tap_green_no_double_count():
    assert triple(testcmd.parse_output(TAP_GREEN, 0)) == (1, 0, 2)


def test_spec_red_names():
    r = testcmd.parse_output(SPEC_RED, 1)
    assert (r["passed"], r["failed"]) == (1, 1) and r["names"] == ["breaks"]


def test_tap_red_names():
    r = testcmd.parse_output(TAP_RED, 1)
    assert (r["passed"], r["failed"]) == (1, 1) and r["names"] == ["breaks"]


def test_tap_skip_and_todo_not_ok_are_no_names_and_nested_ones_count():
    text = lines("    not ok 1 - inner", "not ok 2 - later # TODO", "not ok 3 - off # SKIP why", *summary("#", 3, 0, 1, skipped=1, todo=1))
    assert testcmd.parse_output(text, 1)["names"] == ["inner"]


def test_names_only_on_a_red_exit():
    assert testcmd.parse_output(SPEC_RED, 0)["names"] == []


def test_two_blocks_sum():
    r = testcmd.parse_output(SPEC_GREEN + SPEC_RED, 1)
    assert (r["passed"], r["failed"]) == (2, 1)


def test_back_to_back_blocks_sum():
    text = lines(*summary("ℹ", 2, 2, 0), *summary("ℹ", 3, 3, 0))
    assert triple(testcmd.parse_output(text, 0)) == (5, 0, 0)


def test_cancelled_counts_failed():
    r = testcmd.parse_output(lines(*summary("ℹ", 3, 1, 1, cancelled=1)), 1)
    assert triple(r) == (1, 2, 0)


def test_zero_block_not_counted():
    r = testcmd.parse_output(lines(*summary("ℹ", 0, 0, 0)), 0)
    assert r["counted"] is False and triple(r) == (0, 0, 0)


def test_red_exit_with_green_block_is_one_failure():
    assert testcmd.parse_output(SPEC_GREEN, 1)["failed"] == 1


VITEST_RED = lines(" FAIL  src/a.test.ts > adds", "      Tests  3 failed | 15 passed (18)")


def test_vitest_total_is_not_replaced_by_a_node_block():
    for text in (VITEST_RED + SPEC_GREEN, SPEC_GREEN + VITEST_RED):
        r = testcmd.parse_output(text, 1)
        assert triple(r) == (16, 3, 2) and r["names"] == ["src/a.test.ts > adds"]


def test_red_node_block_adds_to_a_green_jest_total():
    r = testcmd.parse_output(lines("Tests:       15 passed, 15 total") + SPEC_RED, 1)
    assert (r["passed"], r["failed"]) == (16, 1) and r["names"] == ["breaks"]


def test_block_needs_tests_pass_and_fail():
    r = testcmd.parse_output("# tests 3\nok 1 - a\n", 0)
    assert r["passed"] == 1  # the generic count: one `ok N` line


def test_tape_two_space_unchanged():
    r = testcmd.parse_output("# tests 3\n# pass  3\n", 0)
    assert triple(r) == (0, 0, 0) and r["counted"] is False


def test_run_tests_counts_node_spec(tmp_path):
    proj = tmp_path / "proj"
    (proj / ".superlite").mkdir(parents=True)
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps({"test": "cat out.txt"}), encoding="utf-8")
    (proj / "out.txt").write_text(SPEC_GREEN, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") or k == "SUPERLITE_HOME"}
    env.update(SUPERLITE_USER_TEST_CMD=str(tmp_path / "none.json"), **DISK_FREE)
    cp = subprocess.run([sys.executable, str(SCRIPTS / "run_tests.py")], cwd=proj, capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    data = json.loads((proj / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert data["passed"] == 1
    assert "no tests ran" not in cp.stdout + cp.stderr
