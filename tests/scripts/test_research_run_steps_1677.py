"""#1677: the research brief check finds prose run steps of interpreters and build or test tools and names who can run them."""
import time

import pytest
from test_plan_tools import ROOT  # noqa: F401  puts the scripts folder on sys.path
import fleet_roles as fr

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
