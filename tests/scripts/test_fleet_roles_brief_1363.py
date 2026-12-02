# tests/scripts/test_fleet_roles_brief_1363.py: the Output: line parser, argv reader, brief warnings (#1363)
import sys
import pytest
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import fleet_roles as fr  # noqa: E402

UDID = "0A1B2C3D-0000-1111-2222-333344445555"


@pytest.mark.parametrize("line,path", [
    ("Output: a.md\n", "a.md"), ("- Output: a.md", "a.md"), ("* Output: a.md", "a.md"), ("1. Output: a.md", "a.md"),
    ("> Output: a.md", "a.md"), ("**Output:** a.md", "a.md"), ("**Output**: a.md", "a.md"), ("__Output:__ a.md", "a.md"),
    ("- **Output:** `docs/r.md` (the answer)\n", "docs/r.md"), ("Output: \"docs/r.md\"", "docs/r.md"),
    ("Output: docs/r.md, then stop", "docs/r.md"), ("Output: docs/r.md.", "docs/r.md"), ("Output: /p/r.md (note)", "/p/r.md")])
def test_output_line_forms(line, path):
    assert fr.output_line(line) == (path, None)


@pytest.mark.parametrize("line", ["Output:", "Output: none", "Output: docs/", "Output: ..", "**Output:** a table"])
def test_output_line_bad_lines(line):
    assert fr.output_line(line + "\n") == (None, line.strip())


def test_output_line_is_line_local():
    assert fr.output_line("Output:\na.md\n") == (None, "Output:")


def test_output_line_first_label_wins():
    assert fr.output_line("Output: a.md\nOutput: b.md\n") == ("a.md", None)
    assert fr.output_line("Output:\nOutput: b.md\n") == (None, "Output:")


def test_output_line_lowercase_is_no_label():
    assert fr.output_line("output: a.md\n") == (None, None)
    assert fr.output_line("no label\n") == (None, None)


def test_argv_rules_reads_allowed_slice_only():
    argv = ["claude", "--allowedTools", "Read", "--disallowedTools", "Edit(//x)", "WebSearch"]
    assert fr.argv_rules(argv) == (None, False)


def test_argv_rules_examples():
    assert fr.argv_rules(["claude", *fr.research_tail("/p/r.md", True)]) == ("/p/r.md", True)
    assert fr.argv_rules(["claude", *fr.research_tail()]) == (None, False)
    assert fr.argv_rules([]) == (None, False)


@pytest.mark.parametrize("text", ["Use WebSearch", "use webfetch", "do web research", "WEB SEARCH it", "official docs", "Official Documentation"])
def test_web_warning_terms(text):
    got = fr.brief_warnings(text, "research", False)
    assert len(got) == 1 and "--web (#1363)" in got[0]
    assert fr.brief_warnings(text, "research", True) == []
    assert fr.brief_warnings(text, "checker", False) == [] and fr.brief_warnings(text, "implementer", False) == []


def test_web_warning_text():
    assert fr.brief_warnings("Use WebSearch for the docs.", "research", False) == [
        "warning: the brief asks for web access ('WebSearch') but the research worker has no WebSearch or WebFetch; spawn it with --web (#1363)"]


def test_udid_warning_and_preface():
    assert fr.brief_warnings(f"Check on {UDID}.", "checker", False) == [
        f"note: the brief names simulator {UDID}; informational only, no brief wording turns it off: a checker uses only its own "
        "sl-check-<ROOT folder name> simulator, never one with another name (agents/checker.md, Simulators), so a brief can ask for "
        "a device type, launch arguments or a URL, not that device or its state; the checker names the device it used on its "
        "report's first line (#1363)"]
    assert fr.checker_preface(f"Check on {UDID}.") == (
        f"Your brief names simulator {UDID}: say on your report's first line which device you checked on and, if it is not that one, why (#1363).")
    assert fr.checker_preface("no device") == ""


def test_udid_lowercase_is_no_simulator():
    t = "session 0a1b2c3d-0000-1111-2222-333344445555"
    assert fr.brief_warnings(t, "checker", False) == [] and fr.checker_preface(t) == ""


def test_two_udids_one_warning():
    other = "FFFFFFFF-0000-1111-2222-333344445555"
    got = fr.brief_warnings(f"{UDID} and {other} and {UDID}", "checker", False)
    assert len(got) == 1 and f"simulator {UDID}, {other};" in got[0]


def test_brief_rules_text():
    assert fr.BRIEF_RULES == (
        "brief rules (#1363): the brief file lies in the project, the run folder or the plugin skills folder; it names no existing path outside them, "
        "except in a fenced code block, on a line that starts with \"Do not touch:\" or \"Off-limits:\", in the copied standing note or as a shared "
        "machine-wide path the lead brief lists; it never names the worker's report file (<run folder>/fleet/reports/<label>.md or .json); a writer's "
        "or research worker's one writable file is the brief's Output: <file> line, inside the project or the run folder, fixed when the worker is "
        "spawned; a research worker has WebSearch and WebFetch only when spawned with --web.")
