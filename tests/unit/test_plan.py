"""Plan reading: brief check, coverage, split, task blocks and the sections they name, fences, signatures, chain ids, size bands."""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import random
import re
import subprocess
import sys
import time
import types
import warnings
from pathlib import Path

import pytest

from helpers import SCRIPTS, make_plan, pt
from helpers.chain_scripts import run as run_script
from helpers.run_scripts import ENV, git as rgit, make_repo, run as run_tool, write
from helpers.state_dirs import plug  # noqa: F401
from superlite import cli
from superlite.fleet import report as fleet_report
from superlite.gitops import autocommit, trees
from superlite.orchestrator import predict, shape
from superlite.plan import brief_check as bc, coverage as cov, next_tasks, split
from superlite.testing import testcmd
from superlite.workflow import commit_task, plan_tools, pt_review, task

cli.wire()
HOST_VARS = ("CLAUDE_CODE_SESSION_ID", "SUPERLITE_SESSION_ID", "SUPERLITE_STATE_DIR", "CLAUDE_PROJECT_DIR", "CLAUDE_ENV_FILE",
             "SUPERLITE_PROJECT_DIR", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_FORK_SUBAGENT", "SUPERLITE_FLEET_WORKER",
             "SUPERLITE_FLEET_AGENT", "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "T3CODE_THREAD_ID", "T3CODE_CLI_PATH",
             "SUPERLITE_DISK_FLOOR_MIN_GB")
OFF = ("SUPERLITE_DISK_FLOOR_GB", "SUPERLITE_DISK_WARN_GB", "SUPERLITE_DISK_REMEASURE_S", "SUPERLITE_FORECAST_LIVE", "SUPERLITE_MACHINE_LIMIT",
       "SUPERLITE_MACHINE_FLOOR", "SUPERLITE_MCP_CHECK", "SUPERLITE_LEAD_CAP_LIVE", "SUPERLITE_IN_PROGRESS_LIVE", "SUPERLITE_AUTH_STATUS_LIVE")


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    """The tests/scripts isolation: a test home, no host session, no live machine probes."""
    for var in OFF:
        monkeypatch.setenv(var, "0")
    for var, sub in (("SUPERLITE_HOME", "_sl_home"), ("SUPERLITE_USER_TEST_CMD", "_user_test_cmd.json"),
                     ("SUPERLITE_DERIVED_DATA_HOME", "_derived_data"), ("SUPERLITE_SCRATCH_HOME", "_scratch")):
        monkeypatch.setenv(var, str(tmp_path / sub))
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "1")
    for var in HOST_VARS:
        monkeypatch.delenv(var, raising=False)


ROOT = Path(__file__).resolve().parents[2]

# --- brief check (#794) -----------------------------------------------------------------------------------------------------
MISSING = "ROOT=/no/such/tree names a folder that does not exist"


def bgit(repo, *a):
    r = subprocess.run(["git", "-c", "commit.gpgsign=false", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=repo, capture_output=True,
                       text=True, env={**ENV, "GIT_CONFIG_NOSYSTEM": "1"})
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def bcommit(repo, lines, msg):
    (repo / "a.txt").write_text("".join(x + "\n" for x in lines))
    bgit(repo, "add", "a.txt")
    bgit(repo, "commit", "-m", msg)
    return bgit(repo, "rev-parse", "HEAD")


@pytest.fixture
def brepo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    bgit(repo, "init", "-q")
    bcommit(repo, ["one", "two", "three"], "c1")
    return repo, bcommit(repo, ["one", "TWO", "three"], "c2")


def brief(tmp_path, text, name="brief.md"):
    (tmp_path / name).write_text(text)
    return str(tmp_path / name)


def test_brief_check_roots_and_limits(tmp_path):
    assert bc.problems(brief(tmp_path, "ROOT=/no/such/tree\n")) == [MISSING]
    assert bc.problems(brief(tmp_path, "Root: /no/such/tree\n")) == ["Root: /no/such/tree names a folder that does not exist"]
    assert bc.problems(brief(tmp_path, "ROOT=trees/T1\n")) == []
    assert bc.problems(str(tmp_path / "nope.md")) == [] and bc.problems(str(tmp_path)) == []
    assert len(bc.problems(brief(tmp_path, "".join(f"ROOT=/no/such/tree{i}\n" for i in range(7))))) == 5
    assert bc.note([]) == "" and bc.note(["a", "b"]) == "Brief check (sl, before sending): a; b."
    assert bc.problems.__annotations__["return"] in (list[str], "list[str]") and bc.note.__annotations__["problems"] in (list[str], "list[str]")


def test_brief_check_recipes(tmp_path, brepo):
    repo, c2 = brepo
    assert bc.problems(brief(tmp_path, f"ROOT={repo}\nRun `git show {c2} | git apply -R`\n")) == []
    assert bc.problems(brief(tmp_path, f"ROOT={repo}\n`git diff --output=out.txt HEAD~1 | git apply -R`\n`git show {c2} | git apply -R; rm -rf x`\n")) == []
    assert not (repo / "out.txt").exists() and not (tmp_path / "out.txt").exists()  # a writing producer never runs
    marker = tmp_path / "textconv-ran"
    (repo / ".gitattributes").write_text("*.txt diff=probe\n")
    bgit(repo, "config", "diff.probe.textconv", f"sh -c 'touch {marker}; cat \"$1\"' sh")
    assert bc.problems(brief(tmp_path, f"ROOT={repo}\n`git show {c2} | git apply -R`\n")) == [] and not marker.exists()
    (repo / ".gitattributes").unlink()
    assert bc.problems(brief(tmp_path, f"ROOT={repo}\n`git apply -R {c2}`\n")) == [
        f"recipe `git apply -R {c2}` names a commit, not a patch file (`git show {c2} | git apply -R` applies it)"]
    bcommit(repo, ["one", "zwei", "three"], "c3")
    out = bc.problems(brief(tmp_path, f"ROOT={repo}\nRun `git show {c2} | git apply -R`\n"))
    assert len(out) == 1 and out[0].startswith(f"recipe `git show {c2} | git apply -R` does not apply in {repo}: ")
    assert out[0].endswith("(a later commit rewrote those lines: build the mutation by hand)")
    (repo / "brief.md").write_text(f"`git show {c2} | git apply -R`\n")  # a brief inside the tree names its root
    assert "does not apply in" in bc.problems(str(repo / "brief.md"))[0]
    out = bc.problems(brief(tmp_path, f"ROOT={repo}\n`git apply -R {c2}`\n`git show {c2} | git apply -R`\n"))
    assert len(out) == 2 and "names a commit" in out[0] and "does not apply in" in out[1]
    for prod in (f"git show {c2} --ext-diff", f"git show --textconv {c2}", f"git show -c {c2}"):  # options off the allow list: not run
        assert bc.problems(brief(tmp_path, f"ROOT={repo}\n`{prod} | git apply -R`\n")) == []
    assert "does not apply in" in bc.problems(brief(tmp_path, f"ROOT={repo}\n`git show --format= {c2} | git apply -R`\n"))[0]
    patch = bgit(repo, "format-patch", "-1", c2, "-o", str(tmp_path / "p"))
    bgit(repo, "reset", "-q", "--hard", c2)
    assert bc.problems(brief(tmp_path, f"ROOT={repo}\n`git apply -R {patch}`\n")) == []


def test_brief_message_runs_the_check_for_workers_only(tmp_path, capsys):
    p = brief(tmp_path, "ROOT=/no/such/tree\n")
    assert fleet_report.brief_message("implementer", p) == f"Read {p} and do what it says. {fleet_report.WORK} Brief check (sl, before sending): {MISSING}."
    assert capsys.readouterr().err.strip() == f"brief check: {p}: {MISSING}"
    clean = brief(tmp_path, "nothing here\n", "clean.md")
    assert fleet_report.brief_message("implementer", clean) == f"Read {clean} and do what it says. {fleet_report.WORK}"
    assert fleet_report.brief_message("final-reviewer", p) == f"Review the packet {p} as your instructions say. {fleet_report.REVIEW}"
    assert capsys.readouterr().err == ""


# --- coverage --------------------------------------------------------------------------------------------------------------
NR = Path("/nonexistent-root")
TABLE = "`| Category | State | Basis |`"
NOTE = "NOTE: no ## Coverage section; brainstorming's coverage pass writes it (sl coverage prints the table), or set **Coverage:** off"
NAMES = [n for n, _ in cov.categories(root=NR)]


def full(skip=(), override=None):
    rows = [(n, *(override or {}).get(n, ("settled", "spec 1"))) for n in NAMES if n not in skip]
    return "## Coverage\n\n| Category | State | Basis |\n|---|---|---|\n" + "".join(f"| {a} | {b} | {c} |\n" for a, b, c in rows)


def two(cells=None):
    return "## Coverage\n\n| Category | State |\n|---|---|\n" + "".join(f"| {n} | {(cells or {}).get(n, 'settled: spec 2')} |\n" for n in NAMES)


def chk(text, **kw):
    return cov.check(text, root=NR, **kw)


def no_row(name):
    return f"COVERAGE: no row for '{name}'; add it as settled, ruled, n/a, spike or open (`sl coverage` prints the {TABLE} table with every row)"


def no_basis(name):
    return f"COVERAGE: '{name}' is settled but gives no basis; write it in the Basis column of a {TABLE} table"


def test_coverage_categories_off_and_section_span():
    c = cov.categories(root=NR)
    assert len(c) == 14 and c[0] == ("Scope and success criteria", "what is in, what is out (non-goals), how success is measured")
    assert c[-1][0] == "Research unknowns"
    assert (cov.coverage_off("**Coverage:** off\n"), cov.coverage_off("**Coverage:** on\n"), cov.coverage_off("Coverage: off")) == (True, False, False)
    assert cov.coverage_off("﻿**Coverage:** off\n")
    assert cov.section_span(["# P", "## Coverage", "| a | b | c |", "## Next"]) == (1, 3)
    assert cov.section_span(["```", "## Coverage", "```"]) is None and cov.section_span(["### Coverage"]) is None
    assert cov.section_span(["## Coverage table", "x"]) == (0, 2)


@pytest.mark.parametrize("text, want", [
    ("# P\n", ([], [NOTE])), ("**Coverage:** off\n", ([], [])), ("```\n## Coverage\n```\n", ([], [NOTE])), (full(), ([], [])),
    ("﻿" + full(), ([], [])), (two(), ([], [])), (two({"Rollout": "**Settled**: spec 2", "Observability": "`ruled`: default 3"}), ([], [])),
    (full(skip=("UI states", "Rollout")) + "| **UI states** | N/A | CLI only |\n| `Rollout` | Ruled | Ruling: ship dark |\n", ([], [])),
    (full(skip=("Rollout",)) + "| Rollout | ruled | Ruling: a \\| b |\n", ([], [])),
    (full(skip=("Persistence and migration",), override={"Error handling and recovery": ("open", "what if the file is corrupt?")}),
     ([no_row("Persistence and migration"), "COVERAGE: 'Error handling and recovery' is open; ask it or rule it (what if the file is corrupt?)"], [])),
    (full(override={"Rollout": ("maybe", "x"), "Observability": ("settled", "")}),
     ([no_basis("Observability"), f"COVERAGE: 'Rollout' has state 'maybe'; use settled, ruled, n/a, spike or open in the State column of a {TABLE} table"], [])),
    (two({"Rollout": "open: who signs in?"}), (["COVERAGE: 'Rollout' is open; ask it or rule it (who signs in?)"], [])),
    (full(override={"Rollout": ("open: a", "b")}), (["COVERAGE: 'Rollout' is open; ask it or rule it (b)"], [])),
    (two({"Rollout": "settled:"}), ([no_basis("Rollout")], [])), (two({"Rollout": "**settled:**"}), ([no_basis("Rollout")], [])),
    (two({"Rollout": "`settled:`"}), ([no_basis("Rollout")], [])),
    (two({"Rollout": "maybe: later"}), ([f"COVERAGE: 'Rollout' has state 'maybe: later'; use settled, ruled, n/a, spike or open in the State column of a {TABLE} table"], [])),
    (full(skip=("Rollout",)), ([no_row("Rollout")], []))])
def test_coverage_check(text, want):
    assert chk(text) == want


@pytest.mark.parametrize("head, has_issues", [("## 8. Coverage", True), ("## 8) Coverage", True), ("## Coverage of tests", True),
                                              ("## Discoverage", False), ("### Coverage", False)])
def test_coverage_heading_forms(head, has_issues):
    body = "\n\n| Topic | Answer |\n|---|---|\n| Storage | files |\n"
    got = chk(head + body)
    assert (got[0][0].startswith("COVERAGE: no row for 'Scope and success criteria'") if has_issues else got == ([], [chk("## Plan\n")[1][0]]))


def test_coverage_spike_crlf_extras_and_skeleton(tmp_path):
    for text in (full(override={"Research unknowns": ("spike", "S1")}), two({"Research unknowns": "spike: S1"})):
        assert chk(text, task_ids={"S1", "T1"})[0] == [] and chk(text, task_ids=None)[0] == []
        assert chk(text, task_ids={"T1"})[0] == ["COVERAGE: 'Research unknowns' is spike but names no task of this plan"]
    crlf = full(override={"Rollout": ("open", "q?")})
    assert chk(crlf.replace("\n", "\r\n")) == chk(crlf) and chk(crlf)[0]
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "coverage.md").write_text("| Category | Asks about |\n|---|---|\n| Billing | invoices and refunds |\n")
    assert cov.categories(root=tmp_path)[-1] == ("Billing", "invoices and refunds") and len(cov.categories(root=tmp_path)) == 15
    assert cov.check(full(), root=tmp_path) == ([no_row("Billing")], [])
    none = tmp_path / "none.md"
    assert cov.check("## Coverage\n", root=NR, source=none) == ([f"COVERAGE: category list not found: {none}"], [])
    sk = cov.skeleton(root=NR)
    issues, notes = chk("## Coverage\n\n" + sk)
    assert sk.splitlines()[0] == "| Category | State | Basis |" and len(issues) == 14 and all("is open" in i for i in issues) and notes == []


def test_coverage_compact_keeps_only_applicable_rows():
    """#1949: **Coverage:** compact lists the rows that apply plus Persistence and migration as n/a; a missing row reads as n/a."""
    short = ("**Coverage:** compact\n\n## Coverage\n\n| Category | State | Basis |\n|---|---|---|\n"
             "| Scope and success criteria | settled | spec 1 |\n| Persistence and migration | n/a | no stored data changes |\n")
    assert cov.coverage_compact(short) and not cov.coverage_compact("**Coverage:** on\n") and not cov.coverage_compact("```\n**Coverage:** compact\n```\n")
    assert chk(short) == ([], [])
    assert chk(short.replace("| n/a | no stored data changes |", "| N/A: no stored data |")) == ([], [])
    body = short.split("\n\n", 1)[1]  # the table without the switch: full mode, so every other row is missing
    assert len(chk(body)[0]) == 12 and chk(body, compact=True) == ([], [])  # the spec's switch, passed in by lint


@pytest.mark.parametrize("persistence", ["", "| Persistence and migration | settled | migrate users table |\n",
                                         "| Persistence and migration | open | which store? |\n"])
def test_coverage_compact_with_a_migration_runs_the_full_check(persistence):
    """#1949: a compact table whose Persistence row is missing or not n/a gets every missing row reported."""
    text = ("**Coverage:** compact\n\n## Coverage\n\n| Category | State | Basis |\n|---|---|---|\n"
            "| Scope and success criteria | settled | spec 1 |\n" + persistence)
    issues = chk(text)[0]
    assert issues[0] == ("COVERAGE: **Coverage:** compact needs 'Persistence and migration' as n/a; a plan that migrates "
                         "stored data writes the full table, so every row is checked")
    assert no_row("Rollout") in issues and len([i for i in issues if i.startswith("COVERAGE: no row")]) == (12 if persistence else 13)


def test_coverage_cli(tmp_path, capsys):
    assert cov.main(["--root", str(NR)]) == 0 and capsys.readouterr().out.startswith("| Category | State | Basis |")
    f = tmp_path / "d.md"
    f.write_text(full(override={"Rollout": ("open", "when?")}))
    assert cov.main(["check", str(f), "--root", str(NR)]) == 1 and "COVERAGE: 'Rollout' is open; ask it or rule it (when?)" in capsys.readouterr().out
    assert cov.main(["check", str(tmp_path / "gone.md")]) == 2 and "coverage: not found:" in capsys.readouterr().err
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "coverage.md").write_text("| Category | Asks about |\n|---|---|\n| Billing | invoices and refunds |\n")
    assert cov.main(["--root", str(tmp_path)]) == 0 and "| Billing | open | invoices and refunds |" in capsys.readouterr().out
    cp = subprocess.run(["bash", str(SCRIPTS / "sl"), "coverage"], capture_output=True, text=True, timeout=120, cwd=ROOT)
    assert cp.returncode == 0 and "| Category | State | Basis |" in cp.stdout


BASE = (Path(__import__("_fixtures").FIXTURES) / "plans" / "minisheet.md").read_text(encoding="utf-8")


def cov_table(states=None):
    return "## Coverage\n\n| Category | State | Basis |\n|---|---|---|\n" + "\n".join(f"| {n} | {(states or {}).get(n, 'settled')} | spec section 1 |" for n in NAMES) + "\n"


def test_open_coverage_is_a_plan_level_lint_issue(tmp_path, monkeypatch):
    p = tmp_path / "plan.md"
    p.write_text(BASE + "\n" + cov_table({"Error handling and recovery": "open"}))
    monkeypatch.setitem(sys.modules, "coverage", types.ModuleType("coverage"))  # a foreign coverage package never shadows it
    plan = plan_tools.Plan.load(str(p))
    issues, _ = plan_tools.lint_plan(plan, plan_tools.build_parser().parse_args(["lint", "--plan", str(p)]))
    hits = [i for i in issues if str(i).startswith("COVERAGE: 'Error handling and recovery' is open")]
    assert len(hits) == 1 and hits[0].scope == "plan" and tuple(hits[0].tasks) == ()
    assert "T1" in plan_tools.stable_partition(plan, issues, [])[0]
    cp = pt("lint", "--plan", p)
    assert cp.returncode == 1 and "ISSUE: COVERAGE:" in cp.out
    plain = tmp_path / "plain.md"
    plain.write_text(BASE)
    cp = pt("lint", "--plan", plain)
    assert cp.returncode == 0 and "NOTE: no ## Coverage section" in cp.out
    clean = tmp_path / "clean.md"
    clean.write_text(BASE + "\n" + cov_table())
    assert "COVERAGE" not in pt("lint", "--plan", clean).out and "NOTE: no ## Coverage" not in pt("lint", "--plan", clean).out
    off = tmp_path / "off.md"
    off.write_text(BASE + "\n**Coverage:** off\n")
    assert "COVERAGE" not in pt("lint", "--plan", off).out
    spec = tmp_path / "spec.md"
    spec.write_text("# Spec\n\n**Coverage:** off\n")
    assert "NOTE: no ## Coverage" not in pt("lint", "--plan", plain, "--spec", spec).out
    spec.write_text("# Spec\n\n## Coverage\n\n| a | b |\n")
    assert "SPEC section 'Coverage'" not in pt("lint", "--plan", plain, "--spec", spec).out


PACKET_PLAN = "# p\n\n### T1 thing · Complexity 1\n**Owns:** src/a.py\n\n## Review Focus\n- none\n"


def packet(tmp_path, text, inline=False):
    (tmp_path / ".superlite").mkdir(exist_ok=True)
    if not (tmp_path / ".git").exists():
        bgit(tmp_path, "init", "-q")
    f = tmp_path / ("spec.md" if inline else "plan.md")
    f.write_text(text)
    args = ["--plan", str(f)]
    if inline:
        (tmp_path / "x.txt").write_text("x\n")
        bgit(tmp_path, "add", "x.txt")
        bgit(tmp_path, "commit", "-qm", "base")
        args = ["--inline", "--spec", str(f), "--base", bgit(tmp_path, "rev-parse", "HEAD")]
    assert pt_review.main(["packet", "--root", str(tmp_path), "--out", str(tmp_path / "packet.md"), "--wait-timeout", "1", *args]) == 0
    return (tmp_path / "packet.md").read_text(encoding="utf-8")


def test_packet_section_0c_carries_coverage(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "coverage", types.ModuleType("coverage"))
    for d in "abcd":
        (tmp_path / d).mkdir()
    s = packet(tmp_path / "a", PACKET_PLAN + "\n" + cov_table({"Rollout": "ruled"}))
    assert "## 0c. Coverage (decision categories from the plan)" in s and "| Rollout | ruled |" in s
    assert "## 0c." not in packet(tmp_path / "b", PACKET_PLAN)
    s = packet(tmp_path / "c", "# Spec\n\nRuling: flat.\n\n" + cov_table() + "\n## Review Focus\n\n- a: b\n", inline=True)
    assert "## 0c." not in s and s.count("| Rollout | settled |") == 1
    big = PACKET_PLAN + "\n## Coverage\n\n" + "\n".join(f"| row{i} | settled | " + "x" * 80 + " |" for i in range(200)) + "\n"
    sec = packet(tmp_path / "d", big).split("## 0c.", 1)[1].split("\n## ", 1)[0]
    assert len(sec) < 3300 and "truncated" in sec


# --- split ------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("ms, busy, n, want, finish", [
    ([100] * 4, (), 2, [2, 2], 200), ([100] * 5, (), 3, [1, 2, 2], 200), ([60] * 16, (), 4, [4, 4, 4, 4], 240),
    ([60] * 17, (), 5, [3, 3, 3, 4, 4], 240), ([60] * 20, (), 5, [4] * 5, 240), ([60] * 21, (), 5, [4, 4, 4, 4, 5], 300),
    ([60] * 25, (), 5, [5] * 5, 300), ([60] * 26, (), 6, [4, 4, 4, 4, 5, 5], 300), ([60] * 100, (), 10, [10] * 10, 600),
    ([100, 40, 30, 30], (), 2, [1, 3], 100), ([100, 60, 60], (), 2, [1, 2], 120), ([300, 100, 100, 100, 80, 60, 40, 20], (), 2, [3, 5], 400),
    ([300] + [20] * 12, (), 1, [13], 540), ([300] + [20] * 20, (), 2, [4, 17], 360), ([100] + [10] * 8, (), 1, [9], 180),
    ([40, 20, 20], (), 2, [1, 2], 40), ([60] * 3, (200,), 1, [3], 200), ([60] * 3, (200, 150, 120, 80), 1, [3], 200),
    ([30] * 10, (300,), 1, [10], 300), ([60] * 4, (120, 50), 1, [4], 240)])
def test_split_scenarios(ms, busy, n, want, finish):
    r = split.choose(ms, busy)
    assert (r[2], sorted(len(b) for b in r[3]), r[1]) == (n, sorted(want), finish) and all(r[3])


def test_split_critical_path_context_cap_brute_force_and_speed():
    r = split.choose([40, 20, 20], (), [0, 0, 0], float("inf"), cp={0})
    assert r[2] == 2 and [b for b in r[3] if 0 in b] == [[0]]
    r = split.choose([10, 10], (), [60, 60], cap=100)  # minutes fit on one, context does not
    assert r[2] == 2 and sorted(len(b) for b in r[3]) == [1, 1]
    random.seed(7)
    for _ in range(300):
        n = random.randint(1, 6)
        ms = [random.choice([10, 20, 30, 40, 50, 60, 80, 100]) for _ in range(n)]
        busy = tuple(b for b in (random.choice([0, 50, 120, 200]) for _ in range(random.randint(0, 2))) if b)
        ctx, cap = [random.choice([10, 20, 30, 40]) for _ in range(n)], random.choice([float("inf"), 80, 60])
        cp = set(random.sample(range(n), random.randint(0, min(1, n))))
        e, b = split.choose(ms, busy, ctx, cap, cp), split.brute(ms, busy, ctx, cap, cp)
        assert (e is None) == (b is None)
        if e:
            assert abs(e[0] - b[0]) < 1e-9 and abs(e[1] - b[1]) < 1e-9 and e[2] == b[2] and sorted(i for g in e[3] for i in g) == list(range(n))
    random.seed(3)
    t0 = time.perf_counter()
    assert all(split.choose([random.randint(15, 60) for _ in range(60)])[3]) and time.perf_counter() - t0 < 1.0
    assert (split.tenths(2.354), split.tenths(2.35), split.tenths(1.0)) == (24, 24, 10)
    coef = predict.load_coef(ROOT / "skills/subagent-driven-development/config/predictor.json")
    raw = 1.0813 + 0.405 + 0.6068 + 0.002178 * 120
    assert abs(predict.time_from({"components": 1, "loc": 120, "tests": "slow"}, "sonnet", predict.load_models(), coef) - raw) < 1e-3


# --- slow tests and the size band (#1121) -----------------------------------------------------------------------------------
SHIPPED = predict.CONFIG_DIR / "predictor.json"
SLOW = {"id": "T1", "owns": "Sources/App/A.swift, Tests/AppTests/ATests.swift", "components": 1, "loc": 25, "tests": "slow", "model": "sonnet"}


def coef_file(tmp_path):
    coef = json.loads(SHIPPED.read_text())
    coef["time"]["slow_tests_min"] = 7.0
    (tmp_path / "predictor.json").write_text(json.dumps(coef))
    return tmp_path / "predictor.json"


def predicted(tmp_path, coef, live=False, **kw):
    if live:
        coef = predict.apply_live(coef, {"tests": {"fast_min": 1.0, "case_s": 0.2, "case_source": "prior"}, "contention": {"factor": 1.0},
                                         "root": str(tmp_path)})
    sub = tmp_path / f"p{len(list(tmp_path.iterdir()))}"
    sub.mkdir()
    return predict.predict_task(plan_tools.Plan.load(str(make_plan(sub, [dict(SLOW, **kw)]))).by_id["T1"], predict.load_models(), coef)


def test_slow_minutes_join_extra_min(tmp_path):
    coef = predict.load_coef(str(coef_file(tmp_path)))
    got, twin = predicted(tmp_path, coef), predicted(tmp_path, coef, tests="fast")
    assert (got["slow_min"], got["extra_min"]) == (7.0, 7.0) and got["est_time_min"] == pytest.approx(8.541, abs=0.001)
    assert got["est_time_min"] - got["extra_min"] == pytest.approx(twin["est_time_min"], abs=0.002) and "extra_min" not in twin
    assert "slow_min" not in predicted(tmp_path, coef, tests="build")
    shipped = predicted(tmp_path, predict.load_coef(str(SHIPPED)))
    assert shipped["slow_min"] == pytest.approx(0.607, abs=0.001) and shipped["extra_min"] == shipped["slow_min"]
    got, twin = predicted(tmp_path, coef, live=True), predicted(tmp_path, coef, live=True, tests="fast")
    assert (got["slow_min"], got["test_min"]) == (5.5, 0.0) and got["est_time_min"] - got["extra_min"] == pytest.approx(twin["est_time_min"], abs=0.002)
    assert "slow_min" not in predicted(tmp_path, predict.load_coef(str(SHIPPED)), live=True)


def test_lint_size_band_leaves_slow_minutes_out(tmp_path):
    cp = pt("lint", "--plan", make_plan(tmp_path, [SLOW]), "--coef", coef_file(tmp_path))
    assert "SIZE: T1" not in cp.out and "NOTE: T1 predicted 8.5 min, 7.0 of it outside the size band (slow tests); splitting does not shrink it" in cp.out
    (tmp_path / "big").mkdir()
    assert "SIZE: T1 predicted 6.9 min > 6 max" in pt("lint", "--plan", make_plan(tmp_path / "big", [dict(SLOW, loc=2500)]), "--coef", coef_file(tmp_path)).out
    plan = plan_tools.Plan.load(str(make_plan(tmp_path, [SLOW])))
    ex, why = {}, {}
    plan_tools.effective_times(plan, plan_tools.parse_taskgraph(plan), argparse.Namespace(coef=str(coef_file(tmp_path))), extra=ex, parts=why)
    assert (ex, why) == ({"T1": 7.0}, {"T1": ["slow tests"]})
    assert plan_tools.extra_parts({"review": {"min": 5.0}, "suite": {"cases": 9}, "slow_min": 1.0}) == ["slow tests", "existing tests", "review rounds"]
    assert plan_tools.extra_parts({"est_time_min": 2.0}) == []


# --- signatures (#1578, #1596) and chain ids (#635) ------------------------------------------------------------------------
def test_signature_keeps_only_the_signature():
    s = plan_tools.parse_signature("`DayString.monthEnd(d: Date) -> String?` (public nonisolated enum `DayString` in `Core`)")
    assert (s["name"], s["args"], s["ret"], s["cls"], s["member"], s["item"]) == (
        "DayString.monthEnd", "d: Date", "String?", "DayString", "monthEnd", "DayString.monthEnd(d: Date) -> String?")
    s = plan_tools.parse_signature("`slug(title: str) -> str`: lower case, dashes")
    assert (s["ret"], s["item"]) == ("str", "slug(title: str) -> str")
    assert (plan_tools.parse_signature("`load(path: str)` -> `Config`")["args"], plan_tools.parse_signature("`load(path: str)` -> `Config`")["ret"]) == ("path: str", "Config")
    item = "minisheet.server.create_server(wb, port: int = 0) -> HTTPServer"
    assert plan_tools.parse_signature(item)["item"] == item


@pytest.mark.parametrize("item, ret", [("SeedBudget.count(full: Int, pr: Int) -> Int (the printed line only)", "Int"), ("f(x) -> int: the count", "int"),
                                       ("f() -> dict[str, int] (cached)", "dict[str, int]"), ("f() -> String? (nil when empty)", "String?"),
                                       ("f(x) -> int (T4, T5)", "int")] + [(f"f() -> {r}", r) for r in (
                                           "(Int, String)", "(Int) -> (String)", "[String: Int]", "string | (() => void)",
                                           "Result<(Int, Int), Error>", "Callable[[int], str]")])
def test_signature_return_note_is_cut_and_types_kept(item, ret):
    assert plan_tools.parse_signature(item)["ret"] == ret


@pytest.mark.parametrize("produces, consumes, gone, present", [
    ("`DayString.monthEnd(d: Date) -> String?` (public nonisolated enum `DayString` in `Core`)", "DayString.monthEnd(d: Date) -> String? (T1)",
     "ISSUE: T2 consumes", None),
    ("SeedBudget.count(full: Int, pr: Int, environment: [String: String] = ProcessInfo.processInfo.environment) -> Int (the printed line only)",
     "SeedBudget.count(full: Int, pr: Int, environment: [String: String] = ProcessInfo.processInfo.environment) -> Int (T1, the printed line only)",
     "T2 consumes", None),
    ("`slug(title: str) -> str`: lower case", "slug(title: str) -> str (T1)", "EXAMPLE: T2", None),
    ("f(a: int, b: int) -> int", "f(a: int) -> int (T1)", None, "T2 consumes f(a: int) -> int but T1 produces f(a: int, b: int) -> int")])
def test_lint_matches_noted_signatures(tmp_path, produces, consumes, gone, present):
    out = pt("lint", "--plan", make_plan(tmp_path, [{"id": "T1", "time": 2, "produces": produces}, {"id": "T2", "time": 2, "consumes": consumes}],
                                         [("T1", "T2")])).out
    assert (gone is None or gone not in out) and (present is None or present in out)


def test_chain_id_is_stable_across_minutes_and_order(tmp_path):
    assert shape.chain_id(["T1", "T2", "T3"], [1.0, 2.0, 3.0]) == shape.chain_id(["T3", "T1", "T2"], [4.0, 5.5, 9.0])
    assert shape.chain_id(["T2", "T1", "T3"]) == "chain-" + hashlib.sha1(b"T1|T2|T3").hexdigest()[:4]
    assert shape.chain_id(["T1", "T2", "T4"]) != shape.chain_id(["T1", "T2", "T3"])
    plan = make_plan(tmp_path, [{"id": f"T{i}", "time": 5} for i in range(1, 11)], [("T1", "T2"), ("T2", "T3"), ("T3", "T4")])
    args = ("plan_tools", "lint", "--plan", plan, "--stated", "--max-task-min", "10")
    out = run_script(*args).stdout
    assert "CHAIN [chain-" in out and "critical path T1 -> T2 -> T3 -> T4 is 20.0 min" in out
    cid = re.search(r"CHAIN \[(chain-[0-9a-f]{4})\]", out).group(1)
    plan.write_text(plan.read_text() + f"\nRuling: sequential [{cid}] - one shared parser\n")
    plan.write_text(re.sub(r"(### T2 .*?\*\*Est\. time:\*\* )5 min", r"\g<1>8 min", plan.read_text(), count=1, flags=re.S))
    out = run_script(*args).stdout
    assert "CHAIN [" not in out and f"NOTE: accepted Ruling: sequential [{cid}]" in out


@pytest.mark.parametrize("owns, tests, flagged", [("docs/guide.md", "fast cmd=bunx prettier --check docs", False),
                                                  ("src/a.py", "fast cmd=bunx prettier --check docs", True), ("docs/guide.md", "fast", True)])
def test_a_docs_only_task_with_a_cmd_check_can_be_mechanical(tmp_path, owns, tests, flagged):
    p = tmp_path / "plan.md"
    p.write_text("# Plan\n**Goal:** test.\n\n```mermaid\n%% taskgraph\nflowchart LR\n  T1\n```\n\n### T1 docs · Complexity 1 · Est. context 10k\n"
                 f"**Owns:** {owns}\n**Kind:** mechanical\n**Tests:** {tests}\n**Components:** 1\n**LOC owned:** 20\n")
    out = run_script("plan_tools", "lint", "--plan", p, "--max-task-min", "10").stdout
    assert ("KIND: T1 is not mechanical: no test code or contract with exact inputs and outputs" in out) == flagged


# --- fences (#263, #941) -------------------------------------------------------------------------------------------------------
def fenced(tmp_path, body):
    (tmp_path / "plan.md").write_text("# Plan\n\n## 9. Implementation plan\n\n" + body)
    return next_tasks.parse_plan(tmp_path / "plan.md")


def test_parse_plan_ignores_fenced_headings_and_fields(tmp_path):
    t = fenced(tmp_path, "### T1 · real · Est. time 1 min\n\n**Owns:** src/a.py\n\n```markdown\n### T1 fake\n**Owns:** fake.py\n```\n")["T1"]
    assert (t["owns"], t["title"]) == (["src/a.py"], "real") and "### T1 fake" in t["body"]
    for body in ("### T1 · real\n\n```\n**Owns:** fake.py\n```\n**Owns:** src/a.py\n",
                 "### T1 · real\n\n```bash\n# setup\n## notes\n```\n**Owns:** src/a.py\n",
                 "### T1 · real\n\n~~~\n**Owns:** fake.py\n~~~\n````\n```\n**Owns:** fake.py\n```\n````\n**Owns:** src/a.py\n"):
        assert fenced(tmp_path, body)["T1"]["owns"] == ["src/a.py"]
    out = fenced(tmp_path, "### T1 · real\n\n**Owns:** src/a.py\n\n```\n### T9 fake\n**Owns:** fake.py\n```\n")
    assert "T9" not in out
    t = fenced(tmp_path, "### T1 · real\n\n```\n**Est. time:** 9 min\n**Est. context:** 90k\n```\n**Est. time:** 2.5 min\n**Est. context:** 30k\n**Owns:** src/a.py\n")["T1"]
    assert (t["est_time"], t["est_context"]) == (2.5, 30)
    out = fenced(tmp_path, "### S3 storage\n\n```\n**Owns:** fake.py\n```\n\n### S4 real\n\n**Owns:** src/b.py\n")
    assert "S3" not in out and out["S4"]["owns"] == ["src/b.py"]
    assert next_tasks._field("```\n**Owns:** x.py\n```\n**Owns:** y.py", "Owns") == "y.py" and next_tasks._field("```\n**Owns:** x.py\n```", "Owns") == ""
    fenced(tmp_path, "### T1 · one\n\n**Owns:** a.py\n```\nopen\n\n### T2 · two\n\n**Owns:** b.py\n")
    assert set(next_tasks.parse_plan(tmp_path / "plan.md")) == {t.id for t in plan_tools.Plan.load(tmp_path / "plan.md").tasks}


def test_commit_task_commits_the_real_owns_beside_a_fenced_one(tmp_path):
    repo = make_repo(tmp_path)
    (repo / "plan.md").write_text("# Plan\n\n## 9. Implementation plan\n\n### T1 · real · Complexity 3 · Est. context 20k · Est. time 1 min\n\n"
                                  "**Owns:** `src/a.py`\n**Produces:** none\n\n```markdown\n### T1 fake\n**Owns:** fake.py\n```\n")
    rgit(repo, "add", "-A")
    rgit(repo, "commit", "-q", "-m", "plan")
    write(repo, "src/a.py", "A = 1\n")
    r = run_tool("commit_task", "T1", "--plan", "plan.md", cwd=repo, env={**ENV, "SUPERLITE_AUTOCOMMIT": "0"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert "src/a.py" in json.loads((repo / ".superlite" / "checkpoints.json").read_text())["entries"][-1]["files"]


OPEN = "# Plan\n\n### T1 a\n**Owns:** a.py\n```python\nx = 1\n\n### T2 b\n**Owns:** b.py\n\n### T3 c\n**Owns:** c.py\n"
CLOSED = "# Plan\n\n### T1 a\n**Owns:** a.py\n```python\nx = 1\n```\n\n### T2 b\n**Owns:** b.py\n```python\ny = 2\n```\n"


def test_task_stops_when_an_unclosed_fence_hides_task_headings(tmp_path, capsys):
    assert plan_tools.hidden_tasks(plan_tools.Plan(CLOSED)) is None and plan_tools.hidden_tasks(plan_tools.Plan(OPEN)) == (5, ["T2", "T3"])
    assert plan_tools.hidden_tasks(plan_tools.Plan("# Plan\n\n### T1 a\n**Owns:** a.py\n\n### T2 b\n**Owns:** b.py\n```python\nx = 1\n")) is None
    p = tmp_path / "plan.md"
    p.write_text(OPEN)
    for tid in ("T1", "T2"):
        assert task.main([tid, "--plan", str(p)]) == 2
        cap = capsys.readouterr()
        assert cap.out == "" and "line 5" in cap.err and "never closed" in cap.err and "T2, T3" in cap.err
    p.write_text(CLOSED)
    assert task.main(["T1", "--plan", str(p)]) == 0 and capsys.readouterr().out.startswith("### T1")


# --- task blocks: constraints (#285) and named sections (#268, #333, #1481) --------------------------------------------------
HEAD = "# Plan\n**Tech stack:** Python\n\nGlobal constraints:\n- stdlib only.\n- No version edits.\n\n"
TASKS = "### T1 First\n**Owns:** a.py\n**Produces:** a.f() -> int\n\n### T2 Second\n**Owns:** b.py\n**Consumes:** a.f() -> int (T1)\nsee the Design section\n"
CONSTRAINTS = "## Global constraints\n\n**Tech stack:** Python\nGlobal constraints:\n- stdlib only.\n- No version edits.\n"


def test_task_render_constraints_and_part_order(tmp_path, capsys):
    p = plan_tools.Plan(HEAD + "## Design\nbody\n\n## Package\n\n" + TASKS)
    assert task.render(p, "T1").endswith(CONSTRAINTS) and task.render(p, "T1").count("## Global constraints") == 1
    out = task.render(p, "T2")
    assert out.index("## Consumed interfaces") < out.index("## Plan sections this task names") < out.index("## Global constraints")
    assert "## Global constraints" not in task.render(p, "T1", constraints=False)
    q = plan_tools.Plan("# Plan\n\n## Global constraints\n- Numbers are float64.\n\n### T1 First\n**Owns:** a.py\nobey the global constraints\n")
    assert task.render(q, "T1").count("## Global constraints\n\n- Numbers are float64.\n") == 1 and task.referenced_sections(q, q.by_id["T1"]) == []
    assert "## Global constraints" not in task.render(plan_tools.Plan("# Plan\n\n### T1 First\n**Owns:** a.py\n"), "T1")
    r = plan_tools.Plan(HEAD + "## Design\nbody\n\n### T1 First\n**Owns:** a.py\n\n### T2 Second\n**Owns:** b.py\n## Design\n**Steps:** x\n")
    assert "**Steps:** x" in task.render(r, "T2") and task.referenced_sections(r, r.by_id["T2"]) == ["## Design\nbody"]
    f = tmp_path / "plan.md"
    f.write_text(HEAD + TASKS)
    assert task.main(["T2", "--plan", str(f)]) == 0  # the CLI prints a pointer; --constraints brings the section back
    out = capsys.readouterr().out
    assert "- stdlib only." not in out and out.rstrip("\n").endswith(task.CONSTRAINTS_POINTER.format(tid="T2")) and "## Consumed interfaces" in out
    assert task.main(["T2", "--plan", str(f), "--constraints"]) == 0
    out = capsys.readouterr().out
    assert out.count("## Global constraints") == 1 and out.endswith(CONSTRAINTS) and "--constraints" not in out
    f.write_text("# Plan\n\n" + TASKS)
    assert task.main(["T1", "--plan", str(f)]) == 0 and "Global constraints" not in capsys.readouterr().out
    assert not re.search(r"^#{1,4}\s+Global constraints", task.CONSTRAINTS_POINTER.format(tid="T1"), re.I | re.M)


def test_next_tasks_keeps_fields_after_a_section_reference(tmp_path):
    f = tmp_path / "plan.md"
    f.write_text("# P\n\n## Design\nbody\n\n### T1 First\n**Owns:** a.py\n\n### T2 Second\n**Kind:** design\n## Design\n**Owns:** b.py\n")
    assert next_tasks.parse_plan(f)["T2"]["owns"] == ["b.py"] and plan_tools.Plan.load(str(f)).by_id["T2"].owns == ["b.py"]
    f.write_text(HEAD + TASKS)
    got = next_tasks.parse_plan(f)
    assert list(got) == ["T1", "T2"] and got["T2"]["owns"] == ["b.py"]


def mk(sections, body="", extra=""):
    return plan_tools.Plan(f"# Plan\n\n{sections}\n\n## Package\n\n### T1 First\n**Owns:** a.py\n**Produces:** a.f() -> int\n\n"
                           f"### T2 Second\n**Owns:** b.py\n{extra}\n{body}\n")


def secs(sections, body="", extra=""):
    p = mk(sections, body, extra)
    return task.referenced_sections(p, p.by_id["T2"])


SHORT, LONG, DESIGN, RULES = "## Snippet rules\nrun it once", "## Measurement snippet rules\nrun it five times", "## Design\nd", "## Design rules\nr"
ONE, MANY = "## Shared helper\none", "## Shared helpers\nmany"
SEC = "## Design\nbody"
SECTION_CASES = [
    ('## Shared helper\n`fmt_row(cells) -> str` joins with " | ".', "Use the shared helper fmt_row.", ['## Shared helper\n`fmt_row(cells) -> str` joins with " | ".']),
    ("### 2. The `fmt_row` Helper:\nbody", "Call the fmt_row helper.", ["### 2. The `fmt_row` Helper:\nbody"]),
    ("## Shared helpers\nx", "see shared helper", ["## Shared helpers\nx"]), ("## Shared helper\nx", "see shared helpers", ["## Shared helper\nx"]),
    ("## Wire format\nx", "nothing here", []), ("## Review Focus\nrf\n\n## Coverage\ncov", "coverage table", []),
    ("```\n## Shared helper\nfake\n```", "use shared helper", []), ("## Shared helper\nreal", "```\nshared helper\n```", []),
    ("## Notes\nintro\n### Retry policy\nthree tries", "notes section and retry policy", ["## Notes\nintro\n### Retry policy\nthree tries"]),
    ("## Notes\nintro\n### Retry policy\nthree tries", "see retry policy", ["### Retry policy\nthree tries"]),
    ("## Shared helper\nx\n### Sub\ny\n## Other\nz", "use shared helper", ["## Shared helper\nx\n### Sub\ny"]),
    ("## Top\n### Shared helper\nx\n## Next\nz", "use shared helper", ["### Shared helper\nx"]),
    (SEC, "**Notes:** implement per Design.", [SEC]), *[(SEC, b, [SEC]) for b in (
        "**Covers:** Design 1", "sections 1 to 6 under Design.", "see Design 2)", "the Design's rule", "both Designs", "(Design)",
        "see the Design section", "section Design", "§ Design", "read ## Design now")],
    *[(SEC, b, []) for b in ("**Kind:** design", "design the parser", "a redesign", "the Designer", "Design-time check",
                             "call `Design.render()` here", "```\nper Design\n```")],
    ("## Notes\nshared notes", "**Notes:** do x", []), ("## Notes\nshared notes", "**Notes:** see Notes above", ["## Notes\nshared notes"]),
    ("## design\nbody", "per Design", []), ("## design\nbody", "per design", []), ("## design\nbody", "design section", ["## design\nbody"]),
    ("## design\nbody", "design sections 1 to 7", ["## design\nbody"]), ("## design\nbody", "sections design", ["## design\nbody"]),
    ("## API\nGET /x", "call the API", ["## API\nGET /x"]), ("## API\nGET /x", "call the api", []), ("## API\nGET /x", "the APIs", ["## API\nGET /x"]),
    ("## Coverage\ncov\n\n## Self-review\nsr", "per Coverage and Self-review", []), ("## Shared helper\nx", "Shared", []),
    *[(s, f"**Plan sections:** {h}", [LONG]) for s in (f"{SHORT}\n\n{LONG}", f"{LONG}\n\n{SHORT}") for h in (
        "Measurement snippet rules", "`## Measurement snippet rules`", "`Measurement snippet rules`", "**Measurement** snippet rules",
        "measurement  snippet rules")],
    *[(s, f"**Plan sections:** {h}", [SHORT]) for s in (f"{SHORT}\n\n{LONG}", f"{LONG}\n\n{SHORT}") for h in (
        "Snippet rules", "`## Snippet rules`", "snippet rules")],
    *[(f"{SHORT}\n\n{LONG}", b, [SHORT, LONG]) for b in (
        "**Plan sections:** Measurement snippet rules, Snippet rules", "**Plan sections:** `## Snippet rules`; `## Measurement snippet rules`",
        "**Plan sections:** Snippet rules\n**Notes:** obey the measurement snippet rules",
        "First the measurement snippet rules, then the plain snippet rules.")],
    *[(f"{SHORT}\n\n{long}", f"**Plan sections:** {long[3:-2]}", [long]) for long in (
        "## Snippet rules for tests\nx", "## All snippet rules here\nx", "## Snippet rules: tests\nx")],
    (f"{SHORT}\n\n## All snippet rules here\nx", "**Plan sections:** Snippet rules", [SHORT]),
    *[(f"{SHORT}\n\n{LONG}\n\n## New measurement snippet rules\nx", f"see {n}", [w]) for n, w in (
        ("New measurement snippet rules", "## New measurement snippet rules\nx"), ("Measurement snippet rules", LONG), ("Snippet rules", SHORT))],
    *[(f"{DESIGN}\n\n{RULES}", b, [RULES]) for b in ("per Design rules", "section Design rules", "§ Design rules", "read ## Design rules",
                                                     "the Design rules section", "**Plan sections:** Design rules")],
    *[(f"{DESIGN}\n\n{RULES}", b, [DESIGN]) for b in ("per Design", "section Design", "§ Design", "read ## Design now", "the Design section", "both Designs")],
    (f"{DESIGN}\n\n{RULES}", "per Design rules and Design", [DESIGN, RULES]), (f"{DESIGN}\n\n{RULES}", "per Design rules, design sections 1 to 3", [DESIGN, RULES]),
    ("## Main section\nm\n\n## Design\nd", "main section design section", ["## Main section\nm", DESIGN]),
    *[("## Changes\nall\n\n## `task.py` changes\none", b, ["## `task.py` changes\none"]) for b in (
        "see `task.py` Changes", "see task.py Changes", "**Notes:** the `task.py` Changes apply")],
    ("## Design\nd\n\n## Design `rules`\nr", "per Design `rules`", ["## Design `rules`\nr"]), ("## Design\nd\n\n## Design `rules`\nr", "per Design `x`", [DESIGN]),
    *[(s, "use the shared helper", [ONE]) for s in (f"{ONE}\n\n{MANY}", f"{MANY}\n\n{ONE}")],
    *[(s, "use the Shared helpers", [MANY]) for s in (f"{ONE}\n\n{MANY}", f"{MANY}\n\n{ONE}")],
    ("## Rule\none\n\n## Rules\nmany", "per Rule", ["## Rule\none"]), ("## Rule\none\n\n## Rules\nmany", "per Rules", ["## Rules\nmany"]),
    (f"{SHORT}\n\n## Measurement snippet rule\nx", "the measurement snippet rules", ["## Measurement snippet rule\nx"]),
    (ONE, "see shared helpers", [ONE]), (MANY, "see shared helper", [MANY]),
    ("## Snippet rules\na\n\n## Rules table\nb", "the snippet rules table", ["## Snippet rules\na", "## Rules table\nb"]),
    ("## 1. Snippet rules\na\n\n## 2. Snippet rules\nb", "the snippet rules", ["## 1. Snippet rules\na", "## 2. Snippet rules\nb"]),
    ("## Snippet rules\nintro\n### Measurement snippet rules\nfive times", "see Measurement snippet rules", ["### Measurement snippet rules\nfive times"]),
    *[("## Snippet rules\nintro\n### Measurement snippet rules\nfive times", b, ["## Snippet rules\nintro\n### Measurement snippet rules\nfive times"])
      for b in ("see Snippet rules", "see Snippet rules and Measurement snippet rules")],
    (f"## Shared notes\nintro\n### Measurement snippet rules\nfive times\n\n{SHORT}", "shared notes: the measurement snippet rules",
     ["## Shared notes\nintro\n### Measurement snippet rules\nfive times"]),
    ("## Snippet rules\nintro\n#### Measurement snippet rules\nfive times", "see Measurement snippet rules",
     ["## Snippet rules\nintro\n#### Measurement snippet rules\nfive times"]),
    *[(f"## {o.split(chr(10))[0][3:].split(' ', 1)[1].capitalize()}\ns\n\n{o}", f"per {o.split(chr(10))[0][3:].title()}", [])
      for o in ("## Task graph\ng", "## Global constraints\n- c", "## Empty snippet rules")],
    ("## Graph\ns", "per Task Graph", ["## Graph\ns"]), ("## Constraints\ns", "per Global Constraints", ["## Constraints\ns"]),
    ("## Snippet rules\ns", "per Empty Snippet Rules", ["## Snippet rules\ns"]),
    ("## Design\nd\n\n## İstanbul Design\ni", "İ İ İ İ per İstanbul Design", ["## İstanbul Design\ni"]),
    ("## Design\nd\n\n## İstanbul Design\ni", "İ İ İ İ per Design", [DESIGN])]


@pytest.mark.parametrize("sections, body, want", SECTION_CASES)
def test_task_names_plan_sections(sections, body, want):
    assert secs(sections, body) == want


def test_task_section_edges(tmp_path, capsys):
    assert secs(SEC, extra="**Kind:** design") == [] and secs(SEC, extra="```\nper Design\n```") == []
    assert sorted(secs(f"{ONE}\n\n{MANY}", "the shared helper is one of the shared helpers")) == [ONE, MANY]
    assert secs("## Shared helper\nx", "uses the shared helper", extra="**Consumes:** a.f() -> int") == ["## Shared helper\nx"]
    p = mk("## Shared helper\nx", "uses the shared helper", extra="**Consumes:** a.f() -> int")
    assert task.render(p, "T2").index("## Consumed interfaces") < task.render(p, "T2").index("## Plan sections this task names")
    for plan, tid, want in ((plan_tools.Plan("## Package A\nShared: X = 1\n\n### T1 One\n**Owns:** a.py\n\n### T2 Two\n**Owns:** b.py\nuse package a\n"), "T2",
                             ["## Package A\nShared: X = 1"]),
                            (plan_tools.Plan("## Package B\n### T3 Three\n**Owns:** c.py\nuse package b\n"), "T3", []),
                            (plan_tools.Plan("### T1 One\n**Owns:** a.py\nuse tail notes\n\n## Tail notes\nlast line\n\n"), "T1", ["## Tail notes\nlast line"]),
                            (plan_tools.Plan(f"# Plan\n\n{SHORT}\n\n### T1 New snippet rules\n**Owns:** a.py\n"), "T1", [SHORT])):
        assert task.referenced_sections(plan, plan.by_id[tid]) == want
    fenced_long = secs(f"{SHORT}\n\n```\n## Measurement snippet rules\nx\n```", "see Measurement snippet rules")
    assert fenced_long[0].startswith("## Snippet rules\n")
    plan = mk(f"{SHORT}\n\n{LONG}", "**Plan sections:** Measurement snippet rules")
    assert task.render(plan, "T2").endswith(f"## Plan sections this task names\n\n{LONG}\n")
    f = tmp_path / "plan.md"
    f.write_text(plan.text)
    assert task.main(["T2", "--plan", str(f)]) == 0
    out = capsys.readouterr().out
    assert LONG in out and SHORT not in out
    assert plan_tools.heading_phrase("2. The `Design`:", lower=False) == "The Design" and plan_tools.heading_phrase("2. The `Design`:") == "the design"
    assert plan_tools.heading_phrase("**Design**") == "design" and plan_tools.heading_phrase("1.2 Wire  Format", lower=False) == "Wire Format"


# --- project-root defaults (#1131) ------------------------------------------------------------------------------------------
def test_root_defaults_from_the_plugin_folder_land_in_the_project(plug, monkeypatch, tmp_path):  # noqa: F811
    tmp, _, _, proj = plug
    monkeypatch.setenv("SUPERLITE_PROJECT_DIR", str(proj))
    testcmd.main(["--write", "--test", "pytest -q", "--test-file", "pytest {files}", "--language", "python"])
    assert (proj / ".superlite" / "test-cmd.json").exists() and trees.main(["clean"]) == 0
    (proj / ".git").rmdir()
    subprocess.run(["git", "init", "-q", str(proj)], check=True, env=ENV)
    autocommit.main(["on"])
    assert (proj / ".superlite" / "autocommit.json").exists()
    with pytest.raises(SystemExit):
        commit_task.main(["T9"])
    assert Path.cwd().resolve() == proj.resolve() and not any((tmp / "plugin" / "skills").rglob(".superlite"))


def test_root_defaults_outside_the_plugin_keep_the_cwd(tmp_path, monkeypatch):
    w = tmp_path / "w"
    w.mkdir()
    subprocess.run(["git", "init", "-q", str(w)], check=True, env=ENV)
    monkeypatch.chdir(w)
    monkeypatch.setenv("PWD", str(w))
    testcmd.main(["--write", "--test", "pytest -q", "--test-file", "pytest {files}", "--language", "python"])
    assert (w / ".superlite" / "test-cmd.json").exists()
    with pytest.raises(SystemExit):
        commit_task.main(["T9"])
    assert Path.cwd().resolve() == w.resolve()


# --- repository hygiene and skill text -----------------------------------------------------------------------------------------
def test_re_count_and_flags_are_keywords():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert plan_tools.Plan("**Wave0:** none\n## T1\n").header_wave0_off() is True
    r = subprocess.run(["git", "ls-files", "*.py"], cwd=ROOT, capture_output=True, text=True)
    files = r.stdout.split() if r.returncode == 0 else [str(p.relative_to(ROOT)) for p in ROOT.rglob("*.py") if ".git" not in p.parts]
    bad = []
    for f in files:
        try:
            tree = ast.parse((ROOT / f).read_text(encoding="utf-8"), f)
        except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
            continue
        for node in ast.walk(tree):
            fn = getattr(node, "func", None)
            if isinstance(node, ast.Call) and isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name) and fn.value.id == "re":
                if (fn.attr == "split" and len(node.args) > 2) or (fn.attr in ("sub", "subn") and len(node.args) > 3):
                    bad.append(f"{f}:{node.lineno} re.{fn.attr}")
    assert not bad, "\n".join(bad)


def doc(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


BRAINSTORM, COVERAGE_MD = doc("skills/brainstorming/SKILL.md"), doc("skills/brainstorming/coverage.md")
WRITING = "\n".join(p.read_text() for p in sorted((ROOT / "skills/writing-plans").glob("*.md")))


@pytest.mark.parametrize("rel, needles", [
    ("skills/brainstorming/SKILL.md", ("coverage.md", "**Coverage:** off", "## Coverage", "spike", "Read `coverage.md` in this skill's folder",
                                       "A ruled row's basis is the decision itself (a number, a step), not \"none needed\".")),
    ("skills/brainstorming/coverage.md", ("`settled`", "`ruled`", "`n/a`", "`spike`", "`open`", "## Coverage", "AskUserQuestion", "**Coverage:** off",
                                          ".superlite/coverage.md", "sl coverage check", "COVERAGE:", "Unattended",
                                          "A user who says they are present is attended", "rule only when the call fails")),
    ("skills/writing-plans/split.md", ("1. **Root tasks first, then the rest.** Write the plan in two Writes",
                                       "Run `prune` and `lint --stable` on it and dispatch its `DISPATCH NOW:` line.",
                                       "Declare a task in the taskgraph only in the Write that adds its block",
                                       "a later consumer of a root task keeps its edge and waits for that task's commit", "**Interface stubs in Wave 0.**",
                                       "**Contract examples.**")),
    ("skills/writing-plans/SKILL.md", ("the seven rules (root tasks first, producers first,", "`sl task Tn --constraints` prints them",
                                       "`**Read first:** a, b` (files every primed implementer reads in full before its first task)",
                                       "task-template.md", "probe-plan.md", "split.md", "review-plan.md", "no runnable entry, see `probe-plan.md`)")),
    ("skills/writing-plans/task-template.md", ("| `Owns` |", "(see `probe-plan.md`)")),
    ("skills/writing-plans/probe-plan.md", ("| App type | Generic categories |", "implementer, fixer or package-reviewer", "xcode")),
    ("skills/writing-plans/review-plan.md", ("orchestrator approve --review", "in the order of `SKILL.md` Plan shape"))])
def test_skill_text_states_its_rules(rel, needles):
    text = doc(rel)
    for n in needles:
        assert n in text, n


@pytest.mark.parametrize("rel, absent", [("skills/brainstorming/SKILL.md", "../brainstorming/coverage.md"), ("skills/writing-plans/split.md", "One Write"),
                                         ("skills/writing-plans/SKILL.md", "one Write"), ("skills/writing-plans/SKILL.md", "Task briefs point here"),
                                         ("skills/writing-plans/SKILL.md", "no runnable entry, see above"), ("skills/writing-plans/task-template.md", "(see below)"),
                                         ("skills/writing-plans/review-plan.md", "in the order below"), ("commands/mvp.md", "Ask the orchestrator choice"),
                                         ("docs/simulator-limits.md", "fleet workers start without")])
def test_skill_text_drops_stale_lines(rel, absent):
    assert absent not in doc(rel)


def test_skill_sizes_order_and_coverage_categories():
    assert len(BRAINSTORM) <= 10600 and len((ROOT / "skills/writing-plans/SKILL.md").read_bytes()) < 11960
    for name in ("coverage.md", "../writing-plans/review-plan.md"):
        assert (ROOT / "skills" / "brainstorming" / name).resolve().is_file()
    review = doc("skills/writing-plans/review-plan.md")
    d = review.index("`## Decisions you can change`")
    assert d < review.index("`## Coverage`", d) < review.index("`## Risks`", d) and not re.search(r"^ +\d\. ", review, re.M)
    table = COVERAGE_MD.split("## Categories", 1)[1]
    names = [n for n in (ln.split("|")[1].strip() for ln in table.splitlines() if ln.startswith("| ")) if n.lower() != "category"]
    assert len(names) == 14 and names[0] == "Scope and success criteria" and names[13] == "Research unknowns"
    m = re.search(r"none merged or dropped: (.+?)\. A ruled row", BRAINSTORM)
    assert m and [re.sub(r"\s*\(.*?\)", "", x).strip().lower() for x in m.group(1).split("; ")] == [n.lower() for n in names]
    steps = {n: next(ln for ln in COVERAGE_MD.splitlines() if ln.startswith(f"{n}. ")) for n in (5, 6)}
    assert "gets no line" in steps[6] and steps[5].count("plain words") == 1
    assert "Coverage table" in next(ln for ln in review.splitlines() if ln.startswith("1. "))
    row = next(ln for ln in doc("docs/tools.md").split("\n") if ln.startswith("| `task`"))
    assert "Global constraints" in row
    mvp = doc("commands/mvp.md")
    steps = [ln for ln in mvp.splitlines() if ln[:3] in {f"{n}. " for n in range(1, 10)}]
    assert len(steps) == 7 and steps[0].startswith("1. First, before you write the plan or ask anything, load `superlite:brainstorming`")
    for s in ("reads the orchestrator choice (`sl orchestrator status`)", "AskUserQuestion is withheld", "go on to step 2 in the same turn"):
        assert s in steps[0]
    assert mvp.count("superlite:brainstorming") == 1 and steps[1].startswith("2. Write the MVP plan")
    rule = next(ln for ln in WRITING.splitlines() if ln.startswith("2. **A task waits only"))
    assert "On pytest projects" in rule and rule.index("On pytest projects") < rule.index("SUPERLITE_REAL") and "Other stacks have no such rerun" in rule


def test_writing_plans_split_lost_no_rule_sentence():
    from _fixtures import FIXTURES
    mark, cut = re.compile(r"^\s*(?:#+\s+|[-*]\s+|\d+[a-z]?\.\s+)"), re.compile(r"(?<=[.!?])\s+(?=[A-Z`\"(*\[])")
    have = set()
    for n in ("SKILL.md", "task-template.md", "probe-plan.md", "split.md", "review-plan.md"):
        for line in doc(f"skills/writing-plans/{n}").splitlines():
            line = mark.sub("", line)
            if line.strip() and line.strip() != "---":
                have |= {" ".join(p.split()) for p in cut.split(line) if len(" ".join(p.split())) >= 12}
    want = {x for x in (FIXTURES / "rules_684" / "writing_plans.txt").read_text().splitlines() if x.strip()}
    assert not want - have, sorted(want - have)
