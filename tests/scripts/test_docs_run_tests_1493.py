from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines()
AGENTS = (ROOT / "AGENTS.md").read_text(encoding="utf-8").splitlines()
RUN_TESTS = (ROOT / "skills" / "subagent-driven-development" / "scripts" / "../../../src/superlite/workflow/run_tests.py").read_text(encoding="utf-8")

RT_1491 = ("A test command that exits nonzero while its JUnit report or output holds no failed test is red for every"
           " runner (#1491): one failure names the cause from pytest's own output (`pytest interrupted (exit N): ...`,"
           " `pytest collection error (exit N): ...`, `pytest usage error (exit N): ...`, `pytest internal error"
           " (exit N): ...`), else ``exit code N from `<cmd>`: <last line>``; such a run writes no `verified`"
           " incident, closes no failure and takes no unit stamp; the built-in pytest runner's exit 2 or 3 after its"
           " JUnit report counted a test is such a red result (exit 1), not the no-result stop, which stays for a run"
           " that counted no test.")
FEEDBACK_SHOW = ("`show ID... [--host H]...` (read-only, #1496) prints each entry in full: id, kind, date, version,"
                 " status (`triaged` or `untriaged`), every other stored field and the whole text; an id prefix"
                 " matches, each argument is split on whitespace, this machine's inbox is read first and the hosts"
                 " (each `--host H`, else `feedback-hosts`) only for an id that matched nothing there; an unknown id"
                 " (`feedback show: unknown feedback id X`) or an ambiguous prefix (`feedback show: ambiguous"
                 " feedback id X: matches N entries: ...`) exits 2 after the entries it found are printed; a `list`"
                 " that cut an entry ends with `next: K of N entries cut at 100 characters; sl feedback show <id>"
                 " [<id> ...] prints an entry in full (an id prefix works)`;")
AGENTS_SHOW = ("Before drafting, check each group for a duplicate issue: `sl feedback show <id>...` prints an entry"
               " in full (an id prefix works).")


def row(name):
    return next(l for l in TOOLS if l.startswith(f"| `{name}`"))


def test_run_tests_row_ends_with_the_1491_rule():
    assert row("run_tests").endswith(" (#1413). " + RT_1491 + " |")


def test_run_tests_row_1491_causes_exist_in_run_tests():
    for s in ('f"pytest interrupted (exit {rc}): ', 'f"pytest collection error (exit {rc}): ',
              'f"pytest usage error (exit {rc}): ', 'f"pytest internal error (exit {rc}): ',
              'f"exit code {rc} from `{command}`: {last}"'):
        assert s in RUN_TESTS, s


def test_feedback_row_names_show_1496():
    assert "`(triaged)` marks triaged ones); " + FEEDBACK_SHOW + " `triage --since VERSION`" in row("feedback")


def test_agents_triage_names_show_1496():
    line = next(l for l in AGENTS if l.startswith("- Triage:"))
    assert "sorted by count. " + AGENTS_SHOW + " The repo is public" in line
