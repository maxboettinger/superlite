"""#1677: the research brief check finds prose run steps of interpreters and build or test tools and names who can run them."""
import time

import pytest
from test_plan_tools import ROOT  # noqa: F401  puts the scripts folder on sys.path
import fleet_roles as fr
from test_fleet import world  # noqa: F401

TAIL = ("; a fleet research worker runs only git and gh reads, ls, cd and xcrun simctl list and searches with its Grep and Glob tools, "
        "so run them yourself, or spawn an implementer to run them (`sl fleet spawn --role implementer --brief <file>`; its brief names "
        "the output file), and put their output, or a file holding it, into the research brief (#1610)")
HEAD = "warning: the brief asks for commands a research worker cannot run: "
W43 = ("- A starter scanner is at /tmp/t3-subagents/ctxscan.py (`python3 ctxscan.py <files>`). Fix its category rules where they misfile; it is a sketch.\n"
       "- Tool-result characters in main by category: council round or findings files, plan-phase source reads, skill or template reads "
       "(SKILL.md, references/), orientation notes (max-core AGENTS.md, TOOLS.md, environment, workflow, stacks), web, ssh, git/gh, sl output, other.\n")


@pytest.fixture
def no_path(monkeypatch):
    monkeypatch.setattr(fr.shutil, "which", lambda n, *a, **k: None)


@pytest.fixture
def on_path(monkeypatch):
    monkeypatch.setattr(fr.shutil, "which", lambda n, *a, **k: "/usr/bin/" + n if n in {"python3", "ssh", "git", "ls"} else None)


@pytest.mark.parametrize("text,cmds", [
    ("Run python3 ctxscan.py on the transcript files and report the numbers.", ["python3 ctxscan.py"]),
    ("Measure the context with python3 ctxscan.py <files>.", ["python3 ctxscan.py <files>"]),
    ("Run pytest on tests/scripts and report failures.", ["pytest"]),
    ("Run pytest -q tests/scripts/test_x.py.", ["pytest -q tests/scripts/test_x.py"]),
    ("Run make test, then read the log.", ["make test"]),
    ("Run node bench.js and record the time.", ["node bench.js"]),
    ("Run bash script.sh.", ["bash script.sh"]),
    ("Execute python3 -m pytest -x.", ["python3 -m pytest -x"]),
    ("Invoke cargo test --release once.", ["cargo test --release"]),
    ("Then sh scripts/count.sh <dir> gives the totals.", ["sh scripts/count.sh <dir>"]),
    ("Run the pytest suite.", ["pytest"]),
])
def test_prose_run_steps(no_path, text, cmds):
    assert fr.brief_commands(text) == cmds


@pytest.mark.parametrize("text", [
    "The python3 interpreter and pytest are installed.",
    "Count the make targets and the node modules.",
    "Do not run pytest.",
    "Never run node bench.js.",
    "Do not run python3 x.py.",
    "The pytest run failed in CI.",
    "Read ctxscan.py and explain its python3 rules.",
    "Run each node of the graph once.",
])
def test_tool_nouns_are_not_commands(no_path, text):
    assert fr.brief_commands(text) == []


def test_w43_brief_warns_on_the_script_only(on_path):
    assert fr.brief_warnings(W43, "research", False) == [HEAD + "`python3 ctxscan.py <files>` (not on the allowlist)" + TAIL]


def test_prose_warning_names_the_implementer(no_path):
    got = fr.brief_warnings("Run python3 ctxscan.py on the files.", "research", False)
    assert got == [HEAD + "`python3 ctxscan.py` (not on the allowlist)" + TAIL]


def _best(fn, arg):
    best = None
    for _ in range(3):
        t0 = time.perf_counter()
        fn(arg)
        d = time.perf_counter() - t0
        best = d if best is None else min(best, d)
    return best


@pytest.mark.parametrize("unit,role", [
    ("Run python3 -m x.py --a <b> ./c with node d.js then ", "research"),
    ("Kinds: web, ssh, git/gh; run ssh mac2 and the ssh output.\n", "checker"),
])
def test_scans_are_linear(no_path, unit, role):
    fn = lambda t: fr.brief_warnings(t, role, True)  # noqa: E731
    t1, t2 = _best(fn, unit * 5000 + "\n"), _best(fn, unit * 10000 + "\n")
    assert t2 < 3 * t1 + 0.05 and t2 < 10.0, (t1, t2)


@pytest.mark.parametrize("text", ["Run node health checks.", "Run go fast."])
def test_ambiguous_runner_alone_is_a_noun(no_path, text):
    assert fr.brief_commands(text) == []


def test_w43_brief_warns_without_python3_on_path(no_path):
    assert fr.brief_warnings(W43, "research", False) == [HEAD + "`python3 ctxscan.py <files>` (not on the allowlist)" + TAIL]


def test_path_argument_counts_mid_clause(no_path):
    assert fr.brief_commands("Run pytest -q tests/a.py and report.") == ["pytest -q tests/a.py"]


def test_brief_check_cli_warns_on_prose_run_and_not_on_ssh_noun(world, capsys, no_path):
    import fleet
    (world.sd / "briefs").mkdir(exist_ok=True)
    b = world.sd / "briefs" / "R1.md"
    b.write_text(f"Output: {world.sd}/briefs/R1-out.md\nRun python3 ctxscan.py on the transcripts.\nCount tool output by kind (web, ssh, git/gh).\n")
    assert fleet.main(["brief", "check", str(b), "--role", "research", "--plan", str(world.sd)]) == 0
    err = capsys.readouterr().err
    assert "(#1610)" in err and "`python3 ctxscan.py`" in err and "--role implementer" in err and "(#1385)" not in err


@pytest.mark.parametrize("text,cmds", [
    ("Measure with node --no-warnings bench.js.", ["node --no-warnings bench.js"]),
    ("Measure with node\tbench.js.", ["node bench.js"]),
    ("Then bun  run.ts gives the totals.", ["bun run.ts"]),
    ("Then deno --quiet main.ts gives the totals.", ["deno --quiet main.ts"]),
    ("Run node `bench.js` and record the time.", ["node bench.js"]),
    ("Run the command python3 ctxscan.py.", ["python3 ctxscan.py"]),
])
def test_interpreter_options_tabs_and_spans(no_path, text, cmds):
    assert fr.brief_commands(text) == cmds


@pytest.mark.parametrize("text", [
    "Do not run the command python3 ctxscan.py.",
    "Never execute the script python3 ctxscan.py.",
    "Read `bench.js` and explain it.",
])
def test_negated_or_standalone_file_is_quiet(no_path, text):
    assert fr.brief_commands(text) == []


def test_option_values_naming_the_interpreter_scale_linearly(no_path):
    fn = fr.brief_commands
    unit = "python3 " + "--tag=python3 " * 8
    t1, t2 = _best(fn, unit * 300 + "stop"), _best(fn, unit * 600 + "stop")
    assert t2 < 3 * t1 + 0.05, (t1, t2)
    fn2 = lambda n: fr.brief_commands("python3 " + "--tag=python3 " * n + "stop")  # noqa: E731
    u1, u2 = _best(fn2, 1000), _best(fn2, 2000)
    assert u2 < 3 * u1 + 0.05, (u1, u2)


def test_ssh_output_span_is_no_command_with_ssh_on_path(on_path):
    assert fr.brief_warnings("The `ssh output` category grew.", "research", False) == []
    assert any(w.startswith(HEAD + "`ssh mxn uptime`") for w in fr.brief_warnings("Run `ssh mxn uptime`.", "research", False))
