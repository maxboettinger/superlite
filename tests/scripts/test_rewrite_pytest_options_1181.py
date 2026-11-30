"""hooks/rewrite-test-runs (#1181): a coordinator's raw pytest run keeps its verdict options after `--` on the
rewritten `sl run_tests`; output, report, cache and worker options run_tests sets itself are dropped, and the
additionalContext names what passed and what dropped. The rule-rewrite target starts with the test segment."""
import json

import pytest
from test_rewrite_test_runs import SLFAST, SLFULL, proj, rewritten, run  # noqa: F401  (proj is a fixture)

BASE = ("raw test run rewritten to a background sl run_tests --{mode}; its result arrives as a notification and in "
        ".superlite/test-summary.json; use `sl run_tests --wait` only at the final gate")
PASSED = "; passed to pytest after --: {words} (run_tests counts a run with pass-through args as a fast run)"
DROPPED = "; dropped: {words} (not passed on; to pass one, run `sl run_tests --full -- <args>`)"


def ctx(r):
    return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]


def rows(proj):
    return [json.loads(ln) for ln in (proj / ".superlite" / "incidents.jsonl").read_text().splitlines()]


def test_issue_command_keeps_the_coverage_gate(proj):
    r = run(proj, "uv run pytest -q --cov=pkg --cov-fail-under=90 2>&1 | tail -2")
    assert rewritten(r).strip() == f"{SLFULL} -- --cov=pkg --cov-fail-under=90 | tail -2"
    assert ctx(r) == (BASE.format(mode="full") + PASSED.format(words="--cov=pkg --cov-fail-under=90")
                      + DROPPED.format(words="-q"))


@pytest.mark.parametrize("cmd,mode,want", [
    ("pytest -x", "full", f"{SLFULL} -- -x"),
    ("pytest -xq", "full", f"{SLFULL} -- -xq"),
    ("pytest --maxfail=2 tests/test_a.py", "fast", f"{SLFAST} tests/test_a.py -- --maxfail=2"),
    ("pytest --maxfail 2 tests/test_a.py", "fast", f"{SLFAST} tests/test_a.py -- --maxfail 2"),
    ("pytest -k smoke tests/test_a.py", "fast", f"{SLFAST} tests/test_a.py -- -k smoke"),
    ("pytest -p myplugin", "full", f"{SLFULL} -- -p myplugin"),
    ("pytest --cov src/pkg tests/test_a.py", "fast", f"{SLFAST} tests/test_a.py -- --cov src/pkg"),
    ("pytest --ignore tests/slow", "full", f"{SLFULL} -- --ignore tests/slow"),
    ("pytest -W error --strict-markers", "full", f"{SLFULL} -- -W error --strict-markers"),
    ("pytest -m slow -x tests/test_a.py", "fast", f"{SLFAST} tests/test_a.py -m slow -- -x"),
    ("python -m pytest --cov=pkg --cov-report=term-missing", "full",
     f"{SLFULL} -- --cov=pkg --cov-report=term-missing"),
])
def test_verdict_options_pass_after_double_dash(proj, cmd, mode, want):
    r = run(proj, cmd)
    assert rewritten(r, mode=mode).strip() == want
    assert "; passed to pytest after --: " in ctx(r) and "; dropped:" not in ctx(r)


@pytest.mark.parametrize("cmd,dropped", [
    ("pytest -q", "-q"),
    ("pytest -vv -rA --tb=short", "-vv -rA --tb=short"),
    ("pytest --tb short -s", "--tb short -s"),
    ("pytest -n 4 --lf", "-n 4 --lf"),
    ("pytest --junitxml=out.xml -p no:cacheprovider", "--junitxml=out.xml -p no:cacheprovider"),
    ("uv run python -m pytest tests", "tests"),
    ("pytest -q >out.log", "-q >out.log"),
    ("pytest > out.log", "> out.log"),
])
def test_output_options_drop_and_keep_the_full_run(proj, cmd, dropped):
    r = run(proj, cmd)
    assert rewritten(r).strip() == SLFULL
    assert ctx(r) == BASE.format(mode="full") + DROPPED.format(words=dropped)


def test_fd_duplication_is_not_listed(proj):
    r = run(proj, "pytest 2>&1")
    assert rewritten(r).strip() == SLFULL
    assert ctx(r) == BASE.format(mode="full")


def test_plain_paths_keep_the_old_context(proj):
    r = run(proj, "pytest tests/test_a.py tests/test_b.py")
    assert rewritten(r, mode="fast").strip() == f"{SLFAST} tests/test_a.py tests/test_b.py"
    assert ctx(r) == BASE.format(mode="fast")


@pytest.mark.parametrize("cmd,mode,want,dropped", [
    ("npm run test -- --watch=false", "full", SLFULL, "-- --watch=false"),
    ("go test ./... -run TestX -count=1", "fast", f"{SLFAST} ./...", "-run TestX -count=1"),
    ("cargo test foo", "full", SLFULL, "foo"),
])
def test_other_runners_list_what_they_drop(proj, cmd, mode, want, dropped):
    r = run(proj, cmd)
    assert rewritten(r, mode=mode).strip() == want
    assert ctx(r) == BASE.format(mode=mode) + DROPPED.format(words=dropped)


def test_row_target_starts_with_the_test_segment(proj):
    cmd = "S=/x; cd app && uv run pytest -q --cov=pkg --cov-fail-under=90 2>&1 | tail -2"
    rewritten(run(proj, cmd))
    rec = rows(proj)[-1]
    assert rec["target"] == ("uv run pytest -q --cov=pkg --cov-fail-under=90 2>&1 -> "
                             "sl run_tests --full -- --cov=pkg --cov-fail-under=90")
    assert rec["command"] == cmd
    assert rec["rewritten"].startswith("S=/x; cd app && sl run_tests --full -- --cov=pkg")


def test_row_target_survives_a_long_prefix(proj):
    rewritten(run(proj, "echo " + "x" * 300 + " && pytest -x"))
    assert rows(proj)[-1]["target"] == "pytest -x -> sl run_tests --full -- -x"


def test_two_test_segments(proj):
    r = run(proj, "pytest -x tests/test_a.py && npm test -- --ci")
    assert rewritten(r, mode="fast").strip() == f"{SLFAST} tests/test_a.py -- -x && {SLFULL}"
    assert ctx(r) == BASE.format(mode="fast") + PASSED.format(words="-x") + DROPPED.format(words="-- --ci")
    assert rows(proj)[-1]["target"] == ("pytest -x tests/test_a.py -> sl run_tests --fast tests/test_a.py -- -x; "
                                       "npm test -- --ci -> sl run_tests --full")


def test_monitor_deny_names_the_pass_through(proj):
    raw = json.dumps({"tool_name": "Monitor", "tool_input": {"command": "pytest --cov=pkg --cov-fail-under=90"}})
    r = run(proj, raw=raw)
    assert r.returncode == 2 and "run_tests --full -- --cov=pkg --cov-fail-under=90" in r.stderr


def test_outside_path_as_option_value_still_left_as_written(proj):
    r = run(proj, "pytest --rootdir /elsewhere/proj")
    assert (r.returncode, r.stdout) == (0, "")


@pytest.mark.parametrize("cmd,mode,want,passed,dropped", [
    ("pytest --keyword smoke tests/test_a.py", "fast", f"{SLFAST} tests/test_a.py -- --keyword smoke",
     "--keyword smoke", None),
    ("pytest --pythonwarnings error", "full", f"{SLFULL} -- --pythonwarnings error", "--pythonwarnings error", None),
    ("pytest --junit-prefix x", "full", SLFULL, None, "--junit-prefix x"),
    ("pytest --doctest-glob *.md", "full", f"{SLFULL} -- --doctest-glob *.md", "--doctest-glob *.md", None),
    ("pytest --log-format %(message)s", "full", f"{SLFULL} -- --log-format %(message)s",
     "--log-format %(message)s", None),
    ("pytest --pdbcls pkg.dbg:Pdb --log-file-mode a", "full",
     f"{SLFULL} -- --pdbcls pkg.dbg:Pdb --log-file-mode a", "--pdbcls pkg.dbg:Pdb --log-file-mode a", None),
    ("pytest --reruns 3", "full", f"{SLFULL} -- --reruns 3", "--reruns 3", None),
    ("pytest --strict-markers tests/test_a.py", "fast", f"{SLFAST} tests/test_a.py -- --strict-markers",
     "--strict-markers", None),
])
def test_long_value_options_keep_their_value(proj, cmd, mode, want, passed, dropped):
    r = run(proj, cmd)
    assert rewritten(r, mode=mode).strip() == want
    assert ctx(r) == (BASE.format(mode=mode) + (PASSED.format(words=passed) if passed else "")
                      + (DROPPED.format(words=dropped) if dropped else ""))


@pytest.mark.parametrize("cmd,mode,want,dropped", [
    ("pytest --html out/r.html", "full", SLFULL, "--html out/r.html"),
    ("pytest --alluredir out/allure tests/test_a.py", "fast", f"{SLFAST} tests/test_a.py",
     "--alluredir out/allure"),
    ("pytest --json-report-file out/r.json --report-log out/log.jsonl", "full", SLFULL,
     "--json-report-file out/r.json --report-log out/log.jsonl"),
])
def test_plugin_report_options_drop_with_their_value(proj, cmd, mode, want, dropped):
    r = run(proj, cmd)
    assert rewritten(r, mode=mode).strip() == want
    assert ctx(r) == BASE.format(mode=mode) + DROPPED.format(words=dropped)


def test_second_marker_stays_a_pass_through_option(proj):
    r = run(proj, "pytest -m a -m b tests/test_a.py")
    assert rewritten(r, mode="fast").strip() == f"{SLFAST} tests/test_a.py -m a -- -m b"
    assert ctx(r) == BASE.format(mode="fast") + PASSED.format(words="-m b")


@pytest.mark.parametrize("cmd,mode,want,passed,dropped", [
    ("pytest -q>out.log", "full", SLFULL, None, "-q >out.log"),
    ("pytest -x>out.log", "full", f"{SLFULL} -- -x", "-x", ">out.log"),
    ("pytest -q 2>&1", "full", SLFULL, None, "-q"),
    ("pytest -x 2>&1", "full", f"{SLFULL} -- -x", "-x", None),
])
def test_option_with_a_glued_redirect_splits_at_the_operator(proj, cmd, mode, want, passed, dropped):
    r = run(proj, cmd)
    assert rewritten(r, mode=mode).strip() == want
    assert ctx(r) == (BASE.format(mode=mode) + (PASSED.format(words=passed) if passed else "")
                      + (DROPPED.format(words=dropped) if dropped else ""))
