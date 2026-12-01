"""#1312: every sl tool accepts --plan P (anywhere) and ignores it; graphify_gate did not.

The walk drives every tool and every subcommand the doc-contract parser capture finds:
`<tool> [sub ...] --help --plan x` in one child Python, with ArgumentParser.parse_known_args
recorded. A leaf rejects --plan when the last parser called received it and has no --plan
option (a tool that strips it first, as autocommit.split_plan callers do, passes). --help
ends each parse before the tool acts; a tool that acts before parsing (backlog start) writes
only into the child's temporary HOME and cwd. A leaf that never reaches argparse is not walked.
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

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import doc_contract_parsers as dcp  # noqa: E402

GATE = dcp.SKILL / "scripts" / "graphify_gate.py"
EPILOG = "--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)"

# Leaves that still reject --plan (measured 2026-12-01, B406 follow-up).
# Fix one: give it --plan (accepted and ignored), then drop it here.
KNOWN_GAPS = {
    "accounts",
    "backlog answer", "backlog decide", "backlog note", "backlog park", "backlog plan",
    "backlog reset", "backlog run", "backlog skip", "backlog status", "backlog tell",
    "backlog unskip", "backlog wait",
    "backlog_run answer", "backlog_run run", "backlog_run start", "backlog_run tell",
    "backlog_run wait",
    "corrections add", "corrections list", "corrections rm",
    "coverage",
    "experiment clear", "experiment next", "experiment report", "experiment set",
    "experiment show",
    "feedback mark", "feedback triage",
    "fleet_io stopped",
    "golden attempt", "golden history", "golden run",
    "golden_case list", "golden_case make", "golden_case verify",
    "history derive", "history import", "history read",
    "mutate end", "mutate start",
    "pool add", "pool busy", "pool free", "pool list", "pool prune", "pool remove",
    "pool sync",
    "release",
    "remote_apply snapshot",
    "run_config list", "run_config show",
    "scoreboard",
    "telemetry agent-stop", "telemetry export",
    "telemetry_export",
}


def _leaves(node, path):
    if not node["subs"]:
        yield path
        return
    for sub, child in sorted(node["subs"].items()):
        yield from _leaves(child, path + [sub])


def _walk() -> dict:
    """In this process: every tool leaf driven with --help --plan x."""
    tree = dcp._capture_all()["tools"]
    sys.path[:0] = [str(d) for d in dcp.SCRIPT_DIRS]
    rejects, checked = [], []
    for name, path in dcp._tool_files().items():
        node = tree.get(name)
        if node is None:
            continue
        for leaf in _leaves(node, []):
            seen = []
            orig = argparse.ArgumentParser.parse_known_args

            def rec(self, args=None, namespace=None, _orig=orig, _seen=seen):
                _seen.append((self, list(sys.argv[1:] if args is None else args)))
                return _orig(self, args, namespace)

            argparse.ArgumentParser.parse_known_args = rec
            try:
                sys.argv = [str(path), *leaf, "--help", "--plan", "x"]
                dcp._isolated(lambda: runpy.run_path(str(path), run_name="__main__"))
            except Exception:
                continue
            finally:
                argparse.ArgumentParser.parse_known_args = orig
            if not seen:
                continue
            key = " ".join([name, *leaf])
            checked.append(key)
            parser, args = seen[-1]
            got = any(a == "--plan" or a.startswith("--plan=") for a in args)
            if got and "--plan" not in parser._option_string_actions:
                rejects.append(key)
    return {"rejects": sorted(rejects), "checked": sorted(checked)}


def _run_walk() -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
        env.update({"HOME": tmp, "XDG_CACHE_HOME": tmp, "SUPERLITE_CACHE_DIR": tmp, "PYTHONUTF8": "1"})
        r = subprocess.run([sys.executable, str(Path(__file__).resolve())], cwd=tmp, env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-800:]
    return json.loads(r.stdout)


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


def test_every_tool_accepts_plan():
    data = _run_walk()
    rejects, checked = set(data["rejects"]), set(data["checked"])
    new = sorted(rejects - KNOWN_GAPS)
    assert not new, f"these sl tools reject --plan; give each --plan (accepted and ignored, #336): {new}"
    fixed = sorted((KNOWN_GAPS & checked) - rejects)
    assert not fixed, f"these now accept --plan; drop them from KNOWN_GAPS: {fixed}"
    assert "graphify_gate" in checked
    assert len(checked) >= 50, sorted(checked)


if __name__ == "__main__":
    real = sys.stdout
    data = _walk()
    real.write(json.dumps(data))
    real.flush()
