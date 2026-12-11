"""Shared test helpers that more than one Wave 5 track uses. This module: the plan-tool runner and plan writer."""

import os
from pathlib import Path
import subprocess
import sys

import _fixtures  # noqa: F401 | first: drops the host session vars before any helper snapshots os.environ

SRC = Path(__file__).resolve().parents[2] / "src"  # the superlite package, for a process that imports helpers without pytest's pythonpath
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from superlite.cli import wire_hooks  # noqa: E402 | the late-bound providers the packaged modules look up, as `sl` binds them

wire_hooks()
TESTS_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"  # moved code that names files beside the tests


# --- from test_plan_tools.py ----------------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parents[2]

SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"  # the folder of the `sl` launcher

ENTRY = ROOT / "hooks" / "_entry.py"  # `python ENTRY <tool> [args...]` runs one packaged command, as `sl <tool>` does

PLAN_TOOLS = "plan_tools"

PREDICT = "predict"


def tool(name: str) -> list[str]:
    """The command line that runs one packaged tool: [python, hooks/_entry.py, name]."""
    return [sys.executable, str(ENTRY), name]


def run(script: str | Path, *args, cwd=None):
    """Run a packaged tool by name (a str), or a Python script by path."""
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    cmd = tool(script) if isinstance(script, str) else [sys.executable, str(script)]
    cp = subprocess.run([*cmd, *map(str, args)], capture_output=True, cwd=cwd,
                        env=env, timeout=120)
    cp.out = cp.stdout.decode("utf-8")
    cp.err = cp.stderr.decode("utf-8")
    cp.both = cp.out + cp.err
    return cp


def pt(*args, **kw):
    return run(PLAN_TOOLS, *args, **kw)


def make_plan(tmp_path, tasks, edges=(), header="", name="plan.md"):
    """tasks: list of dicts with id, and optional time, ctx (k), owns, produces, consumes, features."""
    out = ["# Generated Plan", "**Goal:** test.", header, "", "```mermaid", "%% taskgraph", "flowchart LR"]
    out += [f"  {a} --> {b}" for a, b in edges]
    out += ["```", ""]
    for t in tasks:
        tid = t["id"]
        out.append(f"### {tid} {t.get('title', 'task ' + tid.lower())} · Complexity 3 (O-1) · Est. context {t.get('ctx', 40)}k")
        out.append(f"**Owns:** {t.get('owns', f'src/pkg/{tid.lower()}.py, tests/test_{tid.lower()}.py')}")
        if "time" in t:
            out.append(f"**Est. time:** {t['time']} min")
        if "features" in t:
            out.append(f"**Features:** {t['features']}")
        for key, label in (("components", "Components"), ("loc", "LOC owned"), ("tests", "Tests"), ("model", "Model")):
            if key in t:
                out.append(f"**{label}:** {t[key]}")
        if "produces" in t:
            out.append(f"**Produces:** {t['produces']}")
        if "consumes" in t:
            out.append(f"**Consumes:** {t['consumes']}")
        if "removes" in t:
            out.append(f"**Removes:** {t['removes']}")
        out.append("")
    p = tmp_path / name
    p.write_text("\n".join(out), encoding="utf-8")
    return p
