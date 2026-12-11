"""The sl launcher and the packaged CLI: root flags, subcommands, printed tool names, and the documented commands
checked against the real parsers."""
from __future__ import annotations

import ast
import atexit
import copy
import doc_contract_parsers as dcp
import importlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from tools.golden import golden_remote

import pytest

from superlite.orchestrator import budget
from superlite.reporting import status
from superlite.workflow import finish
from superlite.workflow import plan_tools

import _fixtures  # noqa: F401  drops the host vars, sets the disk floor 0 and a git identity, copies the fixtures
from _fixtures import HOST_VARS

# a session home at import: module-level ENV dicts and subprocesses never see the real ~/.superlite (#550)
_SESSION_HOME = tempfile.mkdtemp(prefix="sl-home-")
os.environ["SUPERLITE_HOME"] = _SESSION_HOME
atexit.register(shutil.rmtree, _SESSION_HOME, True)
os.environ["SUPERLITE_GUARD_SECONDS"] = "30"  # the judge's wall-clock budget under suite load (#739)
QUIET = {"SUPERLITE_AUTOCOMMIT": "1", "SUPERLITE_DISK_FLOOR_GB": "0", "SUPERLITE_DISK_WARN_GB": "0",
         "SUPERLITE_DISK_REMEASURE_S": "0", "SUPERLITE_FORECAST_LIVE": "0", "SUPERLITE_MACHINE_LIMIT": "0",
         "SUPERLITE_MACHINE_FLOOR": "0", "SUPERLITE_MCP_CHECK": "0", "SUPERLITE_LEAD_CAP_LIVE": "0",
         "SUPERLITE_IN_PROGRESS_LIVE": "0", "SUPERLITE_AUTH_STATUS_LIVE": "0"}


@pytest.fixture(autouse=True)
def _isolated_superlite_home(tmp_path, monkeypatch):
    """The user's ~/.superlite, real machine load, MCP servers and host session stay out of every test."""
    homes = {"SUPERLITE_HOME": "_sl_home", "SUPERLITE_USER_TEST_CMD": "_user_test_cmd.json",
             "SUPERLITE_DERIVED_DATA_HOME": "_derived_data", "SUPERLITE_SCRATCH_HOME": "_scratch"}
    for k, v in {**QUIET, **{k: str(tmp_path / v) for k, v in homes.items()}}.items():
        monkeypatch.setenv(k, v)
    for var in HOST_VARS:
        monkeypatch.delenv(var, raising=False)



# --- doc_contract
REPO = Path(__file__).resolve().parents[2]
ALLOWLIST = REPO / "tests" / "scripts" / "doc_contract_allowlist.txt"
MAX_ALLOWED = 25
# --- extraction -------------------------------------------------------------------------------
_PATH_PART = r"""(?:<[^<>\s`]*>|[^\s`"'<>|;()])"""
LAUNCHER = (
    r"""(?:(?<![\w\-./$<>"'])sl"""  # bare sl, not inside a word, not sl-x
    r"""|"?\$\{?SL\}?"?"""  # "$SL" $SL ${SL}
    rf"""|"?{_PATH_PART}*/sl"?"""  # a path ending in /sl, quoted or not
    r"""|<[^<>`]*\bsl>)"""  # <abs sl>
)
CALL_RE = re.compile(LAUNCHER + r"""(?=\s)\s+(?P<tool>[a-z][a-z0-9_]*)(?![\w\-])""")
TOKEN_RE = re.compile(r"""\"[^\"]*\"|'[^']*'|\S+""")
SPAN_RE = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")
BARE_END = {"|", ";", "&&", ">", ")", "||", "&"}
def _tokens(rest: str, strict: bool) -> list[str]:
    out: list[str] = []
    for raw in TOKEN_RE.findall(rest):
        if raw in BARE_END or re.match(r"^\d*>", raw):
            break
        end = False
        tok = raw
        if not tok.startswith(("'", '"')):
            while tok and tok[-1] in ";)":
                end = True
                tok = tok[:-1]
            if not strict:
                while tok and tok[-1] in ".,:":
                    end = True
                    tok = tok[:-1]
            else:
                tok = tok.rstrip(".,:")
            tok = tok.lstrip("([")
            while tok.endswith("]") and "[" not in tok:
                tok = tok[:-1]
        if tok:
            out.append(tok)
        if end:
            break
    return out
def _calls_in(segment: str, strict: bool) -> list[tuple[bool, list[str]]]:
    found = []
    matches = list(CALL_RE.finditer(segment))
    for k, m in enumerate(matches):
        stop = matches[k + 1].start() if k + 1 < len(matches) else len(segment)
        rest = segment[m.start("tool"):stop]
        found.append((strict, _tokens(rest, strict)))
    return found
def extract_calls(text: str) -> list[tuple[int, bool, list[str]]]:
    calls = []
    fenced = False
    for no, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if fenced:
            calls += [(no, s, t) for s, t in _calls_in(line, True)]
            continue
        spans = [(m.start(), m.group(1)) for m in SPAN_RE.finditer(line)]
        for _, span in spans:
            calls += [(no, s, t) for s, t in _calls_in(span, True)]
        prose = SPAN_RE.sub(" ; ", line)
        calls += [(no, s, t) for s, t in _calls_in(prose, False)]
    return calls
# --- checking ---------------------------------------------------------------------------------
_PLACEHOLDERS = [
    r"<.*>", r"\$\{?\w+\}?", r"[A-Z][A-Z0-9_]*(?:[,.\-][A-Z0-9_]+)*", r"[TW]\d+", r"\d+(?:\.\d+)?",
    r"\.\.\.|…", r"\*", r"[\"'].*",
]
_PLACEHOLDER_RE = re.compile("^(?:" + "|".join(_PLACEHOLDERS) + ")$")
def _placeholder(tok: str) -> bool:
    return bool(_PLACEHOLDER_RE.match(tok))
def _alternatives(tok: str) -> list[str]:
    if _placeholder(tok):
        return [tok]
    m = re.match(r"^(.*)\{([^{}]*,[^{}]*)\}(.*)$", tok)
    if m:
        return [m.group(1) + a + m.group(3) for a in m.group(2).split(",")]
    if "|" in tok:
        return [a for a in tok.split("|") if a]
    return [tok]
def _source(tool: str) -> str:
    if tool in dcp.PACKAGED:  # a packaged tool: its module's source
        return dcp.module_path(tool).read_text(encoding="utf-8", errors="replace")
    for d in dcp.SCRIPT_DIRS:
        p = d / f"{tool}.py"
        if p.exists():
            return p.read_text(encoding="utf-8", errors="replace")
    return ""
def _check_one(tokens: list[str], trees: dict, strict: bool) -> list[str]:
    tool = tokens[0]
    tools = trees["tools"]
    if tool not in tools:
        return [f"unknown tool '{tool}'"] if strict else []
    node = tools[tool]
    problems: list[str] = []
    if node is None:
        src = _source(tool)
        for tok in tokens[1:]:
            if tok == "--":
                break
            if _placeholder(tok):
                continue
            word = tok.split("=")[0] if tok.startswith("--") else tok
            if (strict or tok.startswith("--")) and word not in src:
                problems.append(f"{tool}: '{word}' appears nowhere in {tool}.py")
        return problems
    chain = [node]
    path = [tool]
    label = lambda: " ".join(path)  # noqa: E731
    sub_phase = bool(node["subs"])
    i = 1
    while i < len(tokens):
        tok = tokens[i]
        i += 1
        if tok == "--":
            break
        if tok.startswith("--"):
            flag, eq, val = tok.partition("=")
            if not any(flag in n["flags"] for n in chain):
                problems.append(f"{label()}: no flag {flag}")
                sub_phase = False
                continue
            sub_phase = False
            choices = next((n["choices"][flag] for n in reversed(chain) if flag in n["choices"]), None)
            if choices is not None:
                if not eq:
                    if i >= len(tokens):
                        continue
                    val = tokens[i]
                    i += 1
                if val and not _placeholder(val) and val not in choices:
                    problems.append(f"{label()} {flag}: '{val}' is not one of {choices}")
            continue
        if tok.startswith("-") or _placeholder(tok):
            sub_phase = False
            continue
        if sub_phase and chain[-1]["subs"]:
            subs = chain[-1]["subs"]
            if tok in subs:
                chain.append(subs[tok])
                path.append(tok)
                sub_phase = bool(subs[tok]["subs"])
                continue
            if strict:
                problems.append(f"{label()}: '{tok}' is not a subcommand ({', '.join(sorted(subs))})")
            sub_phase = False
            if not strict:
                break
            continue
        sub_phase = False
    return problems
def check_call(tokens: list[str], trees: dict, strict: bool = True) -> list[str]:
    if not tokens:
        return []
    for i, tok in enumerate(tokens):
        alts = _alternatives(tok)
        if len(alts) > 1:
            seen: list[str] = []
            for alt in alts:
                for p in check_call(tokens[:i] + [alt] + tokens[i + 1:], trees, strict):
                    if p not in seen:
                        seen.append(p)
            return seen
    return _check_one(tokens, trees, strict)
# --- the doc scan -----------------------------------------------------------------------------
def _doc_files() -> list[Path]:
    files = sorted((REPO / "skills").rglob("*.md"))
    files += sorted((REPO / "commands").glob("*.md")) + sorted((REPO / "agents").glob("*.md"))
    files += sorted((REPO / "docs").glob("*.md")) + [REPO / "README.md"]
    return [f for f in files if f.is_file()]
def _scan(trees: dict) -> tuple[int, list[tuple[str, str, str]]]:
    count, found = 0, []
    for f in _doc_files():
        rel = f.relative_to(REPO).as_posix()
        for no, strict, tokens in extract_calls(f.read_text(encoding="utf-8")):
            if strict or tokens[0] in trees["tools"]:
                count += 1
            call = " ".join(tokens)
            for p in check_call(tokens, trees, strict):
                found.append((rel, call, f"{rel}:{no}: sl {call} -> {p}"))
    return count, found
def _allowlist() -> list[tuple[str, str, str]]:
    entries: list[tuple[str, str, str]] = []
    for raw in ALLOWLIST.read_text(encoding="utf-8").splitlines():
        if raw.strip() and not raw.lstrip().startswith("#"):
            parts = [p.strip() for p in raw.split(" | ", 2)]
            a, b, c = (parts + ["", "", ""])[:3]
            entries.append((a, b, c))
    return entries
def test_every_sl_call_in_the_docs_is_real():
    trees = dcp.parser_trees()
    count, found = _scan(trees)
    assert count > 150, f"only {count} calls found"
    allowed = {(p, c) for p, c, _ in _allowlist()}
    bad = sorted(line for p, c, line in found if (p, c) not in allowed)
    assert not bad, "doc calls the parsers do not know:\n" + "\n".join(bad)
def test_allowlist_is_reasoned_and_live():
    entries = _allowlist()
    assert len(entries) <= MAX_ALLOWED
    for e in entries:
        assert len(e) == 3 and all(x.strip() for x in e), f"entry needs 'path | call | reason': {e}"
    _, found = _scan(dcp.parser_trees())
    live = {(p, c) for p, c, _ in found}
    dead = [e for e in entries if (e[0], e[1]) not in live]
    assert not dead, f"allowlist entries that match no problem: {dead}"
# --- unit tests -------------------------------------------------------------------------------
def _trees():
    return dcp.parser_trees()
def test_renamed_flag_fails():
    call = ["fleet", "wait", "--wave", "--timeout", "540000", "--plan", ".superlite"]
    trees = copy.deepcopy(_trees())
    flags = trees["tools"]["fleet"]["subs"]["wait"]["flags"]
    flags[flags.index("--wave")] = "--wave-all"
    assert check_call(call, trees) == ["fleet wait: no flag --wave"]
    assert check_call(call, _trees()) == []
def test_made_up_calls_fail():
    t = _trees()
    assert check_call(["notatool"], t) == ["unknown tool 'notatool'"]
    bad = check_call(["backlog", "nosuchsub"], t)
    assert len(bad) == 1 and bad[0].startswith("backlog: 'nosuchsub' is not a subcommand (")
    assert check_call(["dispatch", "--no-such-flag"], t) == ["dispatch: no flag --no-such-flag"]
    assert check_call(["backlog", "ship", "B", "lock", "--wait", "500"], t) == []
    assert check_call(["orchestrator", "status"], t) == []
    assert check_call(["version"], t) == []
def test_extractor_reads_every_launcher_form():
    text = "\n".join([
        "run `sl fleet on --plan X` and `\"$SL\" pool busy ID Tn` then `$SL dispatch --cap 10`",
        "`<skill-dir>/../subagent-driven-development/scripts/sl orchestrator status` and `<abs sl> run_tests --full`",
        "```",
        '"/abs/scripts/sl" fleet off',
        "```",
    ])
    got = [(s, t) for _, s, t in extract_calls(text)]
    assert got == [
        (True, ["fleet", "on", "--plan", "X"]),
        (True, ["pool", "busy", "ID", "Tn"]),
        (True, ["dispatch", "--cap", "10"]),
        (True, ["orchestrator", "status"]),
        (True, ["run_tests", "--full"]),
        (True, ["fleet", "off"]),
    ]
    assert extract_calls("run `sl fleet wait --wave --plan .superlite` now") == [
        (1, True, ["fleet", "wait", "--wave", "--plan", ".superlite"])]
def test_extractor_skips_prose():
    text = "the host `sl:<repo>-w1` and `sl's` name, sl-w1 and the sl that runs it."
    calls = extract_calls(text)
    assert not [c for c in calls if c[1]]
    assert [p for _, s, t in calls for p in check_call(t, _trees(), s)] == []
def test_call_ends_at_pipes_and_spans():
    assert [t for _, _, t in extract_calls("`sl metrics | head`")] == [["metrics"]]
    assert [t for _, _, t in extract_calls("`sl orchestrator status; sl metrics`")] == [["orchestrator", "status"], ["metrics"]]
    assert [t for _, _, t in extract_calls("`sl metrics && sl dispatch`")] == [["metrics"], ["dispatch"]]
    assert check_call(["orchestrator", "set", "human|ai"], _trees()) == []
def _choice_flag():
    def walk(node, path):
        for flag, ch in node["choices"].items():
            yield path, flag, ch
        for name, sub in node["subs"].items():
            yield from walk(sub, path + [name])
    for tool, node in _trees()["tools"].items():
        if node:
            for hit in walk(node, [tool]):
                return hit
    raise AssertionError("no flag with choices")
def test_placeholders_and_alternatives():
    t = _trees()
    assert check_call(["backlog", "ship", "<B>", "lock", "--wait", "N"], t) == []
    assert check_call(["run_tests", "--fast", "PATHS", "--", "--anything"], t) == []
    path, flag, choices = _choice_flag()
    got = check_call(path + [flag, f"{choices[0]}|bogus"], t)
    assert len(got) == 1 and "'bogus'" in got[0] and "is not one of" in got[0]


# --- doc_contract_parsers
# real subparsers with positionals only (or no arguments): no flag, not a routing placeholder
NO_ARGS = {("backlog", "skip"), ("backlog", "note"), ("backlog", "unskip"), ("experiment", "show"), ("experiment", "clear"), ("history", "import"), ("golden_case", "verify"), ("golden_case", "list"), ("mutate", "end")}
def _tools():
    return dcp.parser_trees()["tools"]
def test_flat_and_sub_parsers():
    t = _tools()
    assert {"--reset", "--add", "--github", "--max-batches", "--issues", "--jql", "--proposal"} <= set(t["backlog"]["subs"]["plan"]["flags"])
    assert {"--accounts", "--plan", "--config"} <= set(t["fleet"]["subs"]["on"]["flags"])
def test_routed_subcommands_follow_the_route():
    t = _tools()
    assert {"--wave", "--timeout"} <= set(t["fleet"]["subs"]["wait"]["flags"])
    assert {"--layer", "--plan"} <= set(t["fleet"]["subs"]["run"]["flags"])
    ship = t["backlog"]["subs"]["ship"]
    assert {"--wait", "--version", "--title"} <= set(ship["flags"])
    assert t["backlog"]["subs"]["notes"] == ship
    assert {"--plan", "--base"} <= set(t["plan_tools"]["subs"]["packet"]["flags"])
    assert {"--note", "--cap"} <= set(t["backlog"]["subs"]["start"]["flags"])
def _walk(node, path=()):
    yield path, node
    for name, sub in node["subs"].items():
        yield from _walk(sub, path + (name,))
def test_choices_are_read():
    t = _tools()
    assert "--wait" not in t["backlog"]["subs"]["ship"]["choices"]
    found = [(n, p) for n, tree in t.items() if tree for p, node in _walk(tree) if node["choices"]]
    assert found, "no flag with choices anywhere in the tree"
    # incident add --kind and plan_tools taskgraph --format have fixed choices
    assert t["incident"]["subs"]["add"]["choices"]["--kind"][:2] == ["test-failure", "exception"]
    assert "verified" in t["incident"]["subs"]["add"]["choices"]["--kind"]
    assert t["plan_tools"]["subs"]["taskgraph"]["choices"]["--format"] == ["graph", "full"]
def test_no_placeholder_left_unrouted():
    for name, tree in _tools().items():
        if not tree:
            continue
        for path, node in _walk(tree):
            if len(path) == 1 and set(node["flags"]) <= {"-h", "--help"} and not node["subs"]:
                key = (name, path[0])
                assert key in dcp.ROUTES or key in NO_ARGS, f"placeholder left unrouted: {key}"
def test_hand_parsed_and_libraries():
    t = _tools()
    for name in ("trees", "render_edit", "autocommit"):
        assert t[name] is None
    assert t.get("fleet_state") is None and t.get("guard_tools") is None
    assert not [k for k in t if k.startswith("_")]
    assert t["version"] == {"flags": [], "choices": {}, "subs": {}}
def test_no_capture_errors():
    assert dcp.parser_trees()["errors"] == {}
def _status():
    return subprocess.run(["git", "status", "--porcelain"], cwd=REPO, capture_output=True, text=True,
                          env={k: v for k, v in __import__("os").environ.items()
                               if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}).stdout
def test_capture_leaves_the_repo_alone():
    before = _status()
    dcp.capture_uncached()
    assert _status() == before


# --- no_fixed_tool_name_1648
SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
SL = SCRIPTS / "sl"
LAYOUT_HELPERS = ("remote_home", "_repo_name")
def _script_files():  # the runtime: the superlite package (the flat scripts it replaced are gone)
    return sorted((SCRIPTS.parents[2] / "src" / "superlite").rglob("*.py"))
def _docstring_nodes(tree):
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                docs.add(first.value)
    return docs
def test_no_tool_literal():
    offenders = []
    for path in _script_files():
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
        lines = source.splitlines()
        docs = _docstring_nodes(tree)
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and node not in docs
                and "maxapp" in node.value.lower()
            ):
                offenders.append(f"{path.name}:{node.lineno}: {lines[node.lineno - 1].strip()}")
    assert not offenders, "\n".join(offenders)
def test_no_layout_helpers():
    offenders = []
    for path in _script_files():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in LAYOUT_HELPERS:
                offenders.append(f"{path.name}:{node.lineno}: def {node.name}")
    assert not offenders, "\n".join(offenders)
def test_shell_scripts():
    offenders = []
    for number, line in enumerate(SL.read_text(encoding="utf-8").splitlines(), start=1):
        if line.lstrip().startswith("#"):
            continue
        if "maxapp" in line.lower():
            offenders.append(f"sl:{number}: {line.strip()}")
    assert not offenders, "\n".join(offenders)


# --- printed_tool_name_1648
def reload(name):
    if name == "superlite.backlog.brief":  # its ship-tool rules (BUILD_TAIL ...) moved to fleet_brief_rules (W2.0), read once at import too
        importlib.reload(importlib.import_module("superlite.fleet.brief_rules"))
    return importlib.reload(importlib.import_module(name))
def test_stamp_line_other_tool(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "acme")
    (tmp_path / ".acme").write_text("test_paths=Sources\n", encoding="utf-8")
    line = finish.stamp_line(tmp_path, "abcdef0123456789", "none")
    assert "run acme test in" in line and "acme ship needs" in line and "maxapp" not in line
    (tmp_path / ".acme").write_text("x=1\n", encoding="utf-8")
    assert finish.stamp_line(tmp_path, "abc") == f"stamp: none (no ship gate: {tmp_path}/.acme sets no test_paths and no smoke_plan with ui_paths)"
def test_stamp_line_unset(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "")
    assert finish.stamp_line(tmp_path, "abc").startswith("stamp: none (no ship tool configured")
def test_brief_names_tool(monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "acme")
    bb = reload("superlite.backlog.brief")
    try:
        assert "acme ship" in bb.CI_RULE and "`.acme` runs `acme test`" in bb.BUILD_TAIL and "maxapp" not in bb.BUILD_TAIL
        assert "{sl}" in bb.CI_RULE
        monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "")
        bb = reload("superlite.backlog.brief")
        assert "the ship tool ship" in bb.CI_RULE and "maxapp" not in bb.CI_RULE
    finally:
        monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "maxapp")
        reload("superlite.backlog.brief")
def test_golden_remote_follows_tool(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "acme")
    shim = str(tmp_path / "scripts" / "ci" / "acme")
    assert golden_remote.shim_paths(tmp_path)[0] == shim
    cfg = json.dumps({"test": f"{shlex.quote(shim)} remote 'pytest'"}).encode()
    got = json.loads(golden_remote.portable_test_cmd(cfg, golden_remote.shim_paths(tmp_path)))
    assert got == {"test": "acme remote 'pytest'"}
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "")
    assert golden_remote.shim_paths(tmp_path) == []
def test_repo_ship_lint_names_tool(monkeypatch):
    from types import SimpleNamespace
    task = SimpleNamespace(id="T1", repo={"root": "../other", "test": "make", "ship": ""}, fields={})
    plan = SimpleNamespace(tasks=[task], path=None)
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "acme")
    msgs = [str(i) for i in plan_tools.repo_issues(plan)]
    assert any("e.g. acme ship -C {tree}" in m for m in msgs) and not any("maxapp" in m for m in msgs)
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "")
    msgs = [str(i) for i in plan_tools.repo_issues(plan)]
    assert any("e.g. the ship tool ship -C {tree}" in m for m in msgs)
def test_wave_wait_without_tool_names_no_remote_command(monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "")
    bb = reload("superlite.backlog.brief")
    try:
        text = bb.WAVE_WAIT.format(sl="/s/sl")
        assert "a one-off remote run) that fits one Bash call" in text and "maxapp" not in text and "remote '<command>'" not in text
    finally:
        monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "maxapp")
        reload("superlite.backlog.brief")
def test_build_tail_without_tool_has_no_marker_file_clause(monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "")
    bb = reload("superlite.backlog.brief")
    try:
        assert "a project with `." not in bb.BUILD_TAIL and "the ship tool test" not in bb.BUILD_TAIL
        assert "the verdict is `sl run_tests` (the project's test command; a full run whose tree a green test stamp covers returns" in bb.BUILD_TAIL
    finally:
        monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "maxapp")
        reload("superlite.backlog.brief")


# --- sl_form
ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_slform = ROOT / "skills" / "subagent-driven-development" / "scripts"
SL_slform = SCRIPTS_slform / "sl"
BASH_FORM = re.compile(r'bash ("?\$SL"?|<abs|<skill-dir>|"<superlite-root>)')
def owned_docs():
    files = list((ROOT / "agents").glob("*.md"))
    files += list((ROOT / "skills").glob("*/SKILL.md"))
    files.append(ROOT / "skills" / "subagent-driven-development" / "fixing.md")
    files += list((ROOT / "commands").glob("*.md"))
    files.append(ROOT / "docs" / "tools.md")
    return files
def test_no_bash_form_in_owned_docs():
    for f in owned_docs():
        text = f.read_text(encoding="utf-8")
        assert not BASH_FORM.search(text), f.relative_to(ROOT).as_posix()
def test_wave0_prompt_executable():
    src = (SCRIPTS_slform / "../../../src/superlite/orchestrator/wave0.py").read_text(encoding="utf-8")
    assert "bash {sl}" not in src
    assert 'bash "$SL"' not in src
def test_prime_task_line_executable():
    src = (SCRIPTS_slform / "../../../src/superlite/workflow/build_prime.py").read_text(encoding="utf-8")
    assert "bash $SUPERLITE" not in src
def test_wait_line_executable(monkeypatch):
    from superlite.workflow import run_tests
    monkeypatch.setattr(run_tests, "SCRIPTS", Path("/x"))  # the sl folder (W3.9: superlite.core.harness.SCRIPTS)
    assert run_tests.wait_line("/p/s.json").startswith("wait: /x/sl run_tests --wait")
    monkeypatch.setattr(run_tests, "SCRIPTS", Path("/a b"))
    assert run_tests.wait_line("/p/s.json").startswith('wait: "/a b/sl" run_tests --wait')
@pytest.mark.skipif(os.name == "nt", reason="POSIX exec bit")
def test_sl_has_exec_bit():
    assert os.access(SL_slform, os.X_OK)
def test_fallback_named():
    for rel in ("skills/using-superlite/references/claude-code-tools.md", "docs/tools.md"):
        t = (ROOT / rel).read_text(encoding="utf-8")
        assert "Permission denied" in t and "bash" in t, rel
def test_using_superlite_under_cap():
    assert len((ROOT / "skills" / "using-superlite" / "SKILL.md").read_text(encoding="utf-8")) < 1500


# --- sl_launcher_path_1599
LAUNCHER_sllaun1599 = "skills/subagent-driven-development/scripts/sl"
def _agents() -> str:
    return (ROOT / "AGENTS.md").read_text(encoding="utf-8")
def test_plugin_root_has_no_bin_folder():
    # `claude plugin validate --strict .` fails on any file in the plugin root's bin/ (claude.ai refuses such a
    # plugin), and `sl release` runs that check before its golden batches (#1253).
    assert not (ROOT / "bin").exists()
    text = _agents()
    assert "- The plugin root has no `bin/` folder." in text
    assert "So no plugin `bin/` puts `sl` on PATH (#1599); in Claude Code, hooks/session-start appends " \
           "`skills/subagent-driven-development/shim/`, which holds only `sl`, to the Bash tool's PATH (#1799)." in text
def test_feedback_loop_names_the_launcher():
    text = _agents()
    assert f"Each `sl` in this file is the launcher `{LAUNCHER_sllaun1599}`. In a Claude Code session with this plugin a bare `sl` " \
           "runs the installed copy (#1799). To run this checkout's copy, run " in text
    assert f"`bash {LAUNCHER_sllaun1599} feedback add" in text
    assert (ROOT / LAUNCHER_sllaun1599).is_file()
def test_quoted_session_start_line_is_the_hook_text():
    hook = (ROOT / "hooks" / "session-start").read_text(encoding="utf-8")
    assert "run its tools as ${root}/" + LAUNCHER_sllaun1599 + " <tool>" in hook
    assert "`run its tools as <root>/" + LAUNCHER_sllaun1599 + " <tool>`" in _agents()


# --- sl_root_811
SL_slroot811 = ROOT / "skills" / "subagent-driven-development" / "scripts" / "sl"
pytestmark = pytest.mark.skipif(os.name == "nt", reason="the fake interpreter is a POSIX shell script")
def _sl(tmp_path, *args, cwd=None):
    fake = tmp_path / "fakepy"
    fake.write_text('#!/bin/sh\nprintf "%s\\n" "$(pwd -P)" "$@"\n', encoding="utf-8")
    fake.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k != "SUPERLITE_SL"}
    env.update(SUPERLITE_PYTHON=str(fake), SUPERLITE_CACHE_DIR=str(tmp_path / "cache"))
    return subprocess.run([shutil.which("bash"), str(SL_slroot811), *args], capture_output=True, text=True, env=env, cwd=cwd or tmp_path)
@pytest.mark.parametrize("opt", [["-C", "{d}"], ["--root", "{d}"], ["--root={d}"]])
def test_option_runs_the_tool_in_dir(tmp_path, opt):
    d = tmp_path / "wt"
    d.mkdir()
    r = _sl(tmp_path, *[o.format(d=d) for o in opt], "metrics", "--plan", ".superlite")
    assert r.returncode == 0, r.stderr
    out = r.stdout.splitlines()
    assert out[0] == os.path.realpath(d) and out[1].endswith("/hooks/_entry.py") and out[2:] == ["metrics", "--plan", ".superlite"]
def test_repeated_c_is_relative(tmp_path):
    (tmp_path / "a" / "b").mkdir(parents=True)
    r = _sl(tmp_path, "-C", str(tmp_path / "a"), "-C", "b", "metrics")
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[0] == os.path.realpath(tmp_path / "a" / "b")
def test_bad_dir_exits_2_and_runs_nothing(tmp_path):
    missing = tmp_path / "nope"
    r = _sl(tmp_path, "-C", str(missing), "metrics")
    assert r.returncode == 2 and r.stdout == ""
    assert f"sl: -C {missing}: not a directory" in r.stderr
    r = _sl(tmp_path, f"--root={missing}", "metrics")
    assert r.returncode == 2 and f"sl: --root {missing}: not a directory" in r.stderr
@pytest.mark.parametrize("args,msg", [(["-C"], "sl: -C needs a directory"), (["--root"], "sl: --root needs a directory"),
                                      (["--root=", "metrics"], "sl: --root needs a directory"), (["-C", "", "metrics"], "sl: -C needs a directory")])
def test_missing_dir_exits_2(tmp_path, args, msg):
    r = _sl(tmp_path, *args)
    assert r.returncode == 2 and r.stdout == "" and msg in r.stderr
def test_no_option_keeps_cwd(tmp_path):
    d = tmp_path / "here"
    d.mkdir()
    r = _sl(tmp_path, "metrics", "x", cwd=d)
    assert r.returncode == 0 and r.stdout.splitlines()[0] == os.path.realpath(d) and r.stdout.splitlines()[2:] == ["metrics", "x"]
def test_version_and_usage_after_c(tmp_path):
    r = _sl(tmp_path, "-C", str(tmp_path), "version")
    assert r.returncode == 0 and r.stdout.startswith("superlite ")
    r = _sl(tmp_path, "-C", str(tmp_path))
    assert r.returncode == 2 and "usage: sl [-C DIR | --root DIR] <tool> [args...]" in r.stderr


# --- sl_start_1529
SCRIPTS_slstar1529 = ROOT / "skills" / "subagent-driven-development" / "scripts"
SL_slstar1529 = SCRIPTS_slstar1529 / "sl"
BASH = shutil.which("bash")
pytestmark_slstar1529 = pytest.mark.skipif(not BASH or os.name == "nt", reason="needs POSIX bash")
def base_env(tmp, **extra):
    env = {k: v for k, v in os.environ.items()
           if k not in ("SUPERLITE_PYTHON", "SUPERLITE_SL", "VIRTUAL_ENV")}
    env["SUPERLITE_CACHE_DIR"] = str(tmp / "cache")
    env.update(extra)
    return env
def sl(args, cwd, env, script=SL_slstar1529):
    return subprocess.run([BASH, str(script), *map(str, args)], cwd=cwd, env=env,
                          capture_output=True, text=True, encoding="utf-8")
def fake_python(tmp):
    f = tmp / "fake.sh"
    f.write_text('#!/bin/sh\necho "$1"\necho "$PWD"\n')
    f.chmod(0o755)
    return f
def spy_python(tmp):
    spy = tmp / "spy"
    spy.mkdir(exist_ok=True)
    p = spy / "python3"
    p.write_text(f'#!/bin/sh\n[ "$1" = -c ] && echo x >> "{tmp}/probes"\n'
                 f'exec "{sys.executable}" "$@"\n')
    p.chmod(0o755)
    return str(spy)
def probes(tmp):
    f = tmp / "probes"
    return len(f.read_text().splitlines()) if f.exists() else 0
def cache_lines(tmp):
    f = tmp / "cache" / "python"
    return f.read_text().split("\n")[:-1] if f.exists() else []
def spy_env(tmp):
    spy = spy_python(tmp)
    return base_env(tmp, PATH=spy + os.pathsep + os.environ["PATH"]), spy
def test_script_path_identical_for_every_form(tmp_path):
    fake = fake_python(tmp_path)
    env = base_env(tmp_path, SUPERLITE_PYTHON=str(fake))
    want = str(ROOT / "hooks" / "_entry.py")  # sl runs every packaged tool through the entry file
    link = tmp_path / "link"
    link.symlink_to(ROOT)
    rel = "skills/subagent-driven-development/scripts/sl"
    forms = [
        (SL_slstar1529, ROOT, want),
        (rel, ROOT, want),
        (f"{ROOT}/skills/using-superlite/../subagent-driven-development/scripts/sl", ROOT, want),
        ("../" + rel, ROOT / "docs", want),
        ("./sl", SCRIPTS_slstar1529, want),
        (f"{link}/{rel}", tmp_path, f"{link}/hooks/_entry.py"),
    ]
    for script, cwd, expect in forms:
        r = sl(["pool"], cwd, env, script=script)
        assert r.returncode == 0, (script, r.stderr)
        assert r.stdout.splitlines()[0] == expect, script
def test_relative_sl_with_C_runs_in_dir(tmp_path):
    fake = fake_python(tmp_path)
    env = base_env(tmp_path, SUPERLITE_PYTHON=str(fake))
    work = tmp_path / "w"
    work.mkdir()
    r = sl(["-C", work, "pool"], ROOT, env,
           script="skills/subagent-driven-development/scripts/sl")
    assert r.stdout.splitlines() == [str(ROOT / "hooks" / "_entry.py"), str(work)]
def test_clean_path_runs_no_dirname(tmp_path):
    fake = fake_python(tmp_path)
    spy = tmp_path / "spy"
    spy.mkdir()
    real = shutil.which("dirname")
    (spy / "dirname").write_text(f'#!/bin/sh\necho x >> "{tmp_path}/dn"\nexec "{real}" "$@"\n')
    (spy / "dirname").chmod(0o755)
    env = base_env(tmp_path, SUPERLITE_PYTHON=str(fake),
                   PATH=str(spy) + os.pathsep + os.environ["PATH"])
    rel = "skills/subagent-driven-development/scripts/sl"
    dn = tmp_path / "dn"
    for script, cwd, n in [(SL_slstar1529, ROOT, 0), (rel, ROOT, 0), ("../" + rel, ROOT / "docs", 1),
                           ("./sl", SCRIPTS_slstar1529, 0),
                           (f"{ROOT}/skills/using-superlite/../subagent-driven-development/scripts/sl",
                            ROOT, 1)]:
        dn.unlink(missing_ok=True)
        r = sl(["pool"], cwd, env, script=script)
        assert r.returncode == 0, r.stderr
        assert (len(dn.read_text().splitlines()) if dn.exists() else 0) == n, script
def test_version_by_relative_absolute_and_symlink(tmp_path):
    ver = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["version"]
    env = base_env(tmp_path)
    link = tmp_path / "link"
    link.symlink_to(ROOT)
    rel = "skills/subagent-driven-development/scripts/sl"
    for script, cwd in [(SL_slstar1529, ROOT), (rel, ROOT), (f"{link}/{rel}", tmp_path)]:
        r = sl(["version"], cwd, env, script=script)
        assert r.returncode == 0, r.stderr
        assert r.stdout.splitlines()[0] == f"superlite {ver} at {ROOT.resolve()}"
def test_alternating_folders_probe_once_each(tmp_path):
    env, _ = spy_env(tmp_path)
    a, b = tmp_path / "A", tmp_path / "B"
    a.mkdir()
    b.mkdir()
    for d in (a, b, a, b):
        assert sl(["pool", "--help"], d, env).returncode == 0
    assert probes(tmp_path) == 2
    lines = cache_lines(tmp_path)
    assert len(lines) == 2
    p = env["PATH"]
    assert lines[0].split("\t")[0] == f"{p}|{b}|"
    assert lines[1].split("\t")[0] == f"{p}|{a}|"
    assert all(os.access(x.split("\t")[1], os.X_OK) for x in lines)
def test_cap_keeps_newest_32(tmp_path):
    env, _ = spy_env(tmp_path)
    a = tmp_path / "A"
    a.mkdir()
    (tmp_path / "cache").mkdir()
    (tmp_path / "cache" / "python").write_text(
        "".join(f"k{i}\t{sys.executable}\n" for i in range(40)))
    assert sl(["pool", "--help"], a, env).returncode == 0
    lines = cache_lines(tmp_path)
    assert len(lines) == 32
    assert lines[0].split("\t")[0] == f"{env['PATH']}|{a}|"
    assert [x.split("\t")[0] for x in lines[1:]] == [f"k{i}" for i in range(31)]
def test_old_two_line_format_is_a_miss(tmp_path):
    env, _ = spy_env(tmp_path)
    a = tmp_path / "A"
    a.mkdir()
    (tmp_path / "cache").mkdir()
    (tmp_path / "cache" / "python").write_text(f"{sys.executable}\n{env['PATH']}|{a}|\n")
    assert sl(["pool", "--help"], a, env).returncode == 0
    assert probes(tmp_path) == 1
    lines = cache_lines(tmp_path)
    assert len(lines) == 1 and lines[0].startswith(f"{env['PATH']}|{a}|\t")
def test_stale_entry_reprobes_and_keeps_others(tmp_path):
    env, _ = spy_env(tmp_path)
    a, b = tmp_path / "A", tmp_path / "B"
    a.mkdir()
    b.mkdir()
    ka, kb = f"{env['PATH']}|{a}|", f"{env['PATH']}|{b}|"
    (tmp_path / "cache").mkdir()
    (tmp_path / "cache" / "python").write_text(
        f"{ka}\t/no/such/python\n{kb}\t{sys.executable}\n")
    assert sl(["pool", "--help"], a, env).returncode == 0
    assert probes(tmp_path) == 1
    lines = cache_lines(tmp_path)
    assert lines[0].split("\t")[0] == ka and os.access(lines[0].split("\t")[1], os.X_OK)
    assert lines[1] == f"{kb}\t{sys.executable}"
def test_hit_does_not_rewrite(tmp_path):
    env, _ = spy_env(tmp_path)
    a = tmp_path / "A"
    a.mkdir()
    assert sl(["pool", "--help"], a, env).returncode == 0
    f = tmp_path / "cache" / "python"
    before = (f.stat().st_ino, f.read_bytes())
    assert sl(["pool", "--help"], a, env).returncode == 0
    assert (f.stat().st_ino, f.read_bytes()) == before
    assert probes(tmp_path) == 1
def test_tab_in_folder_name_hits(tmp_path):
    env, _ = spy_env(tmp_path)
    d = tmp_path / "a\tb"
    d.mkdir()
    assert sl(["pool", "--help"], d, env).returncode == 0
    assert sl(["pool", "--help"], d, env).returncode == 0
    assert probes(tmp_path) == 1
def test_newline_in_folder_name_runs_uncached(tmp_path):
    env, _ = spy_env(tmp_path)
    d = tmp_path / "a\nb"
    d.mkdir()
    r = sl(["pool", "--help"], d, env)
    assert r.returncode == 0, r.stderr
    assert cache_lines(tmp_path) == []
def test_unwritable_cache_dir_still_runs(tmp_path):
    env, _ = spy_env(tmp_path)
    blocker = tmp_path / "file"
    blocker.write_text("x")
    env["SUPERLITE_CACHE_DIR"] = str(blocker / "sub")
    assert sl(["pool", "--help"], tmp_path, env).returncode == 0
    assert not list(tmp_path.rglob("python.*"))


# --- sl_status_386
SCRIPTS_slstat386 = ROOT / "skills" / "subagent-driven-development" / "scripts"
SL_slstat386 = SCRIPTS_slstat386 / "sl"
PLAN = "# Plan\n\n**Goal:** g\n\n" + "".join(
    f"### T{i} task {i}\n**Owns:** src/f{i}.py\n**Tests:** fast\n\n" for i in range(1, 6))
def run_folder(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    plan = tmp_path / "p.md"
    plan.write_text(PLAN, encoding="utf-8")
    (sd / "stable.json").write_text(json.dumps({"plan": str(plan)}), encoding="utf-8")
    (sd / "orchestrator.json").write_text(json.dumps({"mode": "ai", "approved": True, "by": "user",
                                                      "time": "2026-11-10T09:00:00"}), encoding="utf-8")
    (sd / "progress.md").write_text("- commit T1 abc1234def one\n- Hold T4: waiting on Max\n", encoding="utf-8")
    (sd / "pool.json").write_text(json.dumps({"agents": [{"id": "a1", "tier": "sonnet", "busy": True, "current": "T2"},
                                                         {"id": "a2", "tier": "sonnet", "busy": False}]}), encoding="utf-8")
    (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {
        "W1": {"agent": "superlite:implementer", "tier": "sonnet", "state": "busy", "task": "T3"},
        "W2": {"agent": "superlite:researcher", "tier": "sonnet", "state": "ready", "task": None},
        "W3": {"agent": "superlite:implementer", "tier": "sonnet", "state": "stopped", "task": None}}}), encoding="utf-8")
    (sd / "test-summary.json").write_text(json.dumps({"passed": 7, "failed": 1, "skipped": 0, "mode": "fast"}), encoding="utf-8")
    return sd, plan
def ended(sd):
    return datetime.fromtimestamp((sd / "test-summary.json").stat().st_mtime).strftime("%H:%M:%S")
def clean_env(monkeypatch, tmp_path):
    for k in [k for k in os.environ if k.startswith("SUPERLITE_")]:
        monkeypatch.delenv(k)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "me")
def sl_slstat386(tmp_path, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") and k != "CLAUDE_CODE_SESSION_ID"}
    env.update(SUPERLITE_HOME=str(tmp_path / "home"), SUPERLITE_CACHE_DIR=str(tmp_path / "cache"), SUPERLITE_SESSION_ID="me")
    return subprocess.run(["bash", str(SL_slstat386), *args], capture_output=True, text=True, cwd=tmp_path, env=env)
def test_overview_lines(tmp_path, monkeypatch):
    clean_env(monkeypatch, tmp_path)
    sd, plan = run_folder(tmp_path)
    assert status.overview(sd, plan) == [
        f"run: {sd}; owner: none",
        "orchestrator: AI (set 2026-11-10T09:00:00 by user)",
        f"plan: {plan}: 5 tasks",
        "tasks: checkpointed 1: T1; running 2: T2 (a1), T3 (W1); held 1: T4 (waiting on Max); open 1: T5",
        "fleet: on; W1 implementer busy T3, W2 researcher ready; stopped: W3",
        "budget: no metrics yet",
        f"last test run: fast, 7 passed, 1 failed, ended {ended(sd)}",
        f"after a crash: sl orchestrator resume --plan {sd}",
    ]
def test_overview_without_a_run(tmp_path, monkeypatch):
    clean_env(monkeypatch, tmp_path)
    sd = tmp_path / ".superlite"
    assert status.overview(sd, None) == [
        f"run: {sd}; owner: none",
        "orchestrator: not set (ungated)",
        "plan: none found (pass --plan <plan.md>)",
        "fleet: off",
        "budget: no plan",
        f"last test run: none in {sd}",
    ]
def test_owner_names_the_session(tmp_path, monkeypatch):
    clean_env(monkeypatch, tmp_path)
    sd, plan = run_folder(tmp_path)
    (sd / "session").write_text("me\n", encoding="utf-8")
    assert status.overview(sd, plan)[0] == f"run: {sd}; owner: this session"
    (sd / "session").write_text("old-lead\n", encoding="utf-8")
    assert status.overview(sd, plan)[0] == f"run: {sd}; owner: session old-lead"
def test_idle_run_has_no_crash_hint(tmp_path, monkeypatch):
    clean_env(monkeypatch, tmp_path)
    sd, plan = run_folder(tmp_path)
    (sd / "pool.json").write_text(json.dumps({"agents": [{"id": "a2", "busy": False}]}), encoding="utf-8")
    (sd / "fleet.json").write_text(json.dumps({"on": False, "workers": {}}), encoding="utf-8")
    lines = status.overview(sd, plan)
    assert lines[3] == "tasks: checkpointed 1: T1; held 1: T4 (waiting on Max); open 3: T2, T3, T5"
    assert lines[4] == "fleet: off"
    assert not any(ln.startswith("after a crash") for ln in lines)
def test_budget_line_comes_from_budget(tmp_path, monkeypatch):
    clean_env(monkeypatch, tmp_path)
    sd, plan = run_folder(tmp_path)
    (sd / "metrics.jsonl").write_text("", encoding="utf-8")
    monkeypatch.setattr(budget, "compute", lambda p, d: {"plan": p, "dir": d})
    monkeypatch.setattr(budget, "line", lambda b: f"budget: from {b['plan']} in {b['dir']}")
    assert f"budget: from {plan} in {sd}" in status.overview(sd, plan)
    monkeypatch.setattr(budget, "compute", lambda p, d: 1 / 0)
    assert "budget: unavailable (ZeroDivisionError: division by zero)" in status.overview(sd, plan)
def test_sl_status_prints_the_overview(tmp_path):
    sd, plan = run_folder(tmp_path)
    r = sl_slstat386(tmp_path, "status", "--plan", str(sd))
    assert r.returncode == 0, r.stderr
    out = r.stdout.splitlines()
    assert out[0] == f"run: {sd}; owner: none"
    assert out[2] == f"plan: {plan}: 5 tasks"
    assert "unknown tool" not in r.stderr
def test_sl_status_with_a_plan_file(tmp_path):
    sd, plan = run_folder(tmp_path)
    (sd / "stable.json").unlink()
    r = sl_slstat386(tmp_path, "status", "--plan", str(plan))
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[2] == f"plan: {plan}: 5 tasks"
def test_corrupt_pool_json_does_not_stop_status(tmp_path, monkeypatch):
    clean_env(monkeypatch, tmp_path)
    sd, plan = run_folder(tmp_path)
    (sd / "pool.json").write_text("{bad", encoding="utf-8")
    lines = status.overview(sd, plan)
    assert lines[2] == f"plan: {plan}: 5 tasks"
    assert any(ln.startswith("last test run:") for ln in lines)
def test_malformed_pool_and_fleet_shapes_do_not_raise(tmp_path, monkeypatch):
    clean_env(monkeypatch, tmp_path)
    sd, plan = run_folder(tmp_path)
    (sd / "pool.json").write_text(json.dumps({"agents": [1, "x", {"id": "a1", "busy": True, "current": "T2"}]}), encoding="utf-8")
    (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {"W1": 5}}), encoding="utf-8")
    assert "running 1: T2 (a1)" in status.overview(sd, plan)[3]
    (sd / "pool.json").write_text(json.dumps({"agents": 5}), encoding="utf-8")
    (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": [1]}), encoding="utf-8")
    assert status.overview(sd, plan)[2] == f"plan: {plan}: 5 tasks"


# --- sl_subcommand_guess_1422
SL_slsubc1422 = ROOT / "skills" / "subagent-driven-development" / "scripts" / "sl"
def sl_slsubc1422(*args):
    return subprocess.run(["bash", str(SL_slsubc1422), *args], capture_output=True, text=True, encoding="utf-8", timeout=60)
def guesses(err):
    return [x for x in err.splitlines() if x.startswith("did you mean")]
def test_lint_suggests_plan_tools_lint():
    r = sl_slsubc1422("lint")
    assert r.returncode == 2
    assert "sl: unknown tool 'lint'" in r.stderr
    assert guesses(r.stderr) == ["did you mean 'sl plan_tools lint'?"]
    assert "'split'" not in r.stderr
    assert r.stderr.splitlines()[-1].startswith("tools: ")
def test_spawn_suggests_fleet_spawn():
    assert guesses(sl_slsubc1422("spawn").stderr) == ["did you mean 'sl fleet spawn'?"]
def test_word_of_several_tools_lists_each_sorted():
    assert guesses(sl_slsubc1422("prune").stderr) == ["did you mean one of 'sl plan_tools prune', 'sl pool prune'?"]
def test_routed_words_name_the_routing_tool():
    assert guesses(sl_slsubc1422("wait").stderr) == ["did you mean one of 'sl backlog wait', 'sl fleet wait'?"]
    assert guesses(sl_slsubc1422("tell").stderr) == ["did you mean 'sl backlog tell'?"]
def test_helper_module_word_is_not_suggested():
    err = sl_slsubc1422("stopped").stderr
    assert "fleet_io" not in "\n".join(guesses(err))
    assert "'sl fleet stopped'" not in err
def test_misspelt_tool_keeps_the_name_guess():
    r = sl_slsubc1422("plan_tool")
    assert r.returncode == 2
    assert guesses(r.stderr) == ["did you mean 'plan_tools'?"]
def test_no_match_prints_no_guess():
    r = sl_slsubc1422("zzqqxxj")
    assert r.returncode == 2 and guesses(r.stderr) == []
    assert r.stderr.splitlines()[-1].startswith("tools: ")


# --- sl_tools
SL_sltool = ROOT / "skills" / "subagent-driven-development" / "scripts" / "sl"
_GIT_BASH = r"C:\Program Files\Git\bin\bash.exe"
def _sl_sltool(tmp_path, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("SUPERLITE_SL", "SUPERLITE_PYTHON")}
    env["SUPERLITE_CACHE_DIR"] = str(tmp_path / "cache")
    return subprocess.run([BASH, str(SL_sltool), *args], capture_output=True, text=True, env=env, encoding="utf-8")
def test_bare_sl_lists_tools(tmp_path):
    r = _sl_sltool(tmp_path)
    assert r.returncode == 2
    assert "usage: sl" in r.stderr
    for name in ("orchestrator", "metrics", "dispatch", "probe_run"):
        assert name in r.stderr.split()
    assert "_pyrun" not in r.stderr
def test_typo_suggests_nearest(tmp_path):
    r = _sl_sltool(tmp_path, "metrcs")
    assert r.returncode == 2
    assert "did you mean 'metrics'?" in r.stderr
    assert "sl: unknown tool 'metrcs'" in r.stderr
def test_unknown_without_match(tmp_path):
    r = _sl_sltool(tmp_path, "zzzz")
    assert r.returncode == 2
    assert "did you mean" not in r.stderr
    assert "metrics" in r.stderr.split()
def test_status_is_a_tool(tmp_path):
    r = _sl_sltool(tmp_path, "status", "--plan", str(tmp_path / ".superlite"))
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[0].startswith("run: ")
    assert "unknown tool" not in r.stderr


# --- stale_tool_names_895
SDD = "skills/subagent-driven-development"
def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")
def test_no_sl_lint_stable():
    for rel in ("src/superlite/plan/next_tasks.py", f"{SDD}/SKILL.md", "docs/tools.md"):
        assert "sl lint --stable" not in read(rel), rel
    assert "rerun sl plan_tools lint --stable" in read("src/superlite/plan/next_tasks.py")
def test_no_sl_setup():
    for rel in ("src/superlite/core/compact_due.py", "docs/config.md", "docs/hooks.md"):
        text = read(rel)
        assert "sl setup" not in text, rel
        assert "/superlite:setup" in text, rel
def test_allowlist_has_no_setup_or_lint_lines():
    text = read("tests/scripts/doc_contract_allowlist.txt")
    assert "| lint --stable |" not in text
    assert "| setup |" not in text
def test_config_names_remote_write_grant():
    text = read("docs/config.md")
    section = text.split("## Permissions (Claude Code)")[1].split("\n## ")[0]
    assert "ssh <host> bash -s < script" in section
