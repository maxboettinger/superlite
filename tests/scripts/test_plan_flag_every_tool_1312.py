"""#1312, #1346: every sl tool leaf accepts --plan P and ignores it.

The walk drives every leaf of every tool the doc-contract parser capture finds as
`<tool> [sub ...] [LEAF_ARGS] --help --plan P` in one child Python, with
ArgumentParser.parse_known_args recorded, in two passes: P=x in an empty temporary folder, and
P=<repo>/.superlite in a temporary git repository holding that run folder (fleet resolves --plan
as a run folder before argparse; backlog start reads the repository first). A leaf rejects --plan
when the last parser a pass called received it and has no --plan option; it is reached when a
pass called a parser. Every leaf of a tool that builds an ArgumentParser must be reached and
accept. --help ends each parse before the tool acts; a tool that acts before parsing writes only
into the child's temporary HOME and cwd. Tools without an ArgumentParser parse by hand.
"""
from __future__ import annotations

import argparse
import json
import os
import runpy
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import doc_contract_parsers as dcp  # noqa: E402

SCRIPTS = dcp.SKILL / "scripts"
GATE = SCRIPTS / "graphify_gate.py"
EPILOG = "--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)"
LEAF_ARGS = {"backlog notes": ["B1"]}  # backlog notes takes its batch before any option
TOOLS = sorted(n for n, p in dcp._tool_files().items() if "ArgumentParser(" in p.read_text(encoding="utf-8"))


def _env(home: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SUPERLITE_", "GIT_"))}
    env.update({"HOME": str(home), "XDG_CACHE_HOME": str(home), "SUPERLITE_CACHE_DIR": str(home), "PYTHONUTF8": "1"})
    return env


def _leaves(node, path):
    if not node["subs"]:
        yield path
        return
    for sub, child in sorted(node["subs"].items()):
        yield from _leaves(child, path + [sub])


def _walk(plan: str) -> dict:
    """In this process: every leaf driven with --help --plan PLAN -> {"tool sub": accepts|rejects|unreached}."""
    tree = dcp._capture_all()["tools"]
    sys.path[:0] = [str(d) for d in dcp.SCRIPT_DIRS]
    out = {}
    for name, path in dcp._tool_files().items():
        node = tree.get(name)
        if node is None:
            continue
        for leaf in _leaves(node, []):
            key = " ".join([name, *leaf])
            seen = []
            orig = argparse.ArgumentParser.parse_known_args

            def rec(self, args=None, namespace=None, _orig=orig, _seen=seen):
                _seen.append((self, list(sys.argv[1:] if args is None else args)))
                return _orig(self, args, namespace)

            argparse.ArgumentParser.parse_known_args = rec
            try:
                sys.argv = [str(path), *leaf, *LEAF_ARGS.get(key, []), "--help", "--plan", plan]
                dcp._isolated(lambda: runpy.run_path(str(path), run_name="__main__"))
            except Exception:
                seen.clear()
            finally:
                argparse.ArgumentParser.parse_known_args = orig
            if not seen:
                out[key] = "unreached"
                continue
            parser, args = seen[-1]
            got = any(a == "--plan" or a.startswith("--plan=") for a in args)
            out[key] = "rejects" if got and "--plan" not in parser._option_string_actions else "accepts"
    return out


def _run_walk(home: Path, cwd: Path, plan: str) -> dict:
    r = subprocess.run([sys.executable, str(Path(__file__).resolve()), plan], cwd=cwd, env=_env(home),
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-800:]
    return json.loads(r.stdout)


@pytest.fixture(scope="module")
def walk() -> dict:
    """Both passes merged: rejects when a pass saw it reject, else accepts when a pass reached it."""
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        for d in ("home1", "home2", "bare", "repo/.superlite"):
            (t / d).mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(t / "repo")], check=True, capture_output=True, env=_env(t / "home2"))
        passes = [_run_walk(t / "home1", t / "bare", "x"),
                  _run_walk(t / "home2", t / "repo", str(t / "repo" / ".superlite"))]
    merged = {}
    for key in set().union(*passes):
        states = {p.get(key, "unreached") for p in passes}
        merged[key] = next(s for s in ("rejects", "accepts", "unreached") if s in states)
    return merged


def _gate(tmp_path, *args):
    env = {k: v for k, v in os.environ.items() if k != "SUPERLITE_ALLOW_INSTALL"}
    r = subprocess.run([sys.executable, str(GATE), *args], cwd=tmp_path, env=env,
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout, r.stderr


def test_graphify_gate_accepts_plan_anywhere(tmp_path):
    root = str(tmp_path)
    code, base, err = _gate(tmp_path, "--root", root)
    assert code == 0, err
    assert json.loads(base)["reason"] == "small repo"
    for args in (["--plan", "x", "--root", root],
                 ["--root", root, "--plan=x"],
                 ["--min-files", "50", "--plan", ".superlite", "--root", root]):
        code, out, err = _gate(tmp_path, *args)
        assert code == 0, (args, err)
        assert json.loads(out) == json.loads(base), args


def test_graphify_gate_help_names_plan(tmp_path):
    code, out, err = _gate(tmp_path, "--help")
    assert code == 0, err
    assert EPILOG in " ".join(out.split())


def test_walk_reaches_the_leaves_1346_names(walk):
    for key in ("fleet wait", "fleet spawn", "fleet status", "backlog start", "backlog notes", "plan_tools packet"):
        assert walk.get(key, "unreached") != "unreached", key
    assert walk.get("graphify_gate") == "accepts"
    assert len(walk) >= 130, len(walk)


@pytest.mark.parametrize("tool", TOOLS)
def test_tool_takes_plan(walk, tool):
    mine = {k: v for k, v in walk.items() if k.split(" ", 1)[0] == tool}
    assert mine, f"{tool}: no leaf walked, though it builds an ArgumentParser"
    rejects = sorted(k for k, v in mine.items() if v == "rejects")
    assert not rejects, f"these leaves reject --plan; give each --plan (accepted and ignored, #336): {rejects}"
    unreached = sorted(k for k, v in mine.items() if v == "unreached")
    assert not unreached, f"the walk does not reach these leaves; give them LEAF_ARGS: {unreached}"


def _corrections(tmp_path, *args):
    r = subprocess.run([sys.executable, str(SCRIPTS / "corrections.py"), *args], cwd=tmp_path, env=_env(tmp_path),
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout


def test_plan_anywhere_is_ignored_by_a_subcommand_tool(tmp_path):
    base = _corrections(tmp_path, "list")
    assert base == (0, "corrections: none\n")
    for args in (["--plan", "x", "list"], ["list", "--plan", "x"], ["list", "--plan=.superlite"],
                 ["--plan", "x", "list", "--plan", "y"]):
        assert _corrections(tmp_path, *args) == base, args


def test_backlog_notes_takes_plan_before_the_batch(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import backlog
    import backlog_ship
    got = []
    monkeypatch.setattr(backlog_ship, "main", lambda argv: got.append(list(argv)) or 0)
    for argv in (["notes", "--plan", "x", "B7"], ["notes", "--plan=x", "B7"], ["--plan", "x", "notes", "B7"]):
        got.clear()
        assert backlog.main(argv) == 0, argv
        assert got and got[0][:2] == ["B7", "notes"], (argv, got)


if __name__ == "__main__":
    real = sys.stdout
    data = _walk(sys.argv[1] if len(sys.argv) > 1 else "x")
    real.write(json.dumps(data))
    real.flush()
