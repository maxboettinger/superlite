"""Shared helpers: hook runners and hook checks."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import pytest

from helpers import ROOT, SCRIPTS

sys.path.insert(0, str(SCRIPTS))  # the flat script modules

from hook_cmd import hook_argv


# --- from test_block_coordinator_edits.py ---------------------------------------------------------------------

HOOK = hook_argv("block-coordinator-edits")

_GIT_BASH = r"C:\Program Files\Git\bin\bash.exe"

BASH = _GIT_BASH if os.name == "nt" and os.path.exists(_GIT_BASH) else shutil.which("bash")


# --- from test_fleet_hooks.py ---------------------------------------------------------------------------------


def run_hook(name, stdin, env, cwd):
    e = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}; e.update(env); e["CLAUDE_PLUGIN_ROOT"] = str(ROOT)
    return subprocess.run(["bash", *hook_argv(name)], input=stdin, capture_output=True, text=True, env=e, cwd=cwd)


@pytest.fixture
def sd(tmp_path):
    d = tmp_path / "proj" / ".superlite"; d.mkdir(parents=True); (d / "stable.json").write_text("{}"); return d


# --- from test_guard_fleet_agents.py --------------------------------------------------------------------------


def agent_call(sd, agent, **extra):
    ti = {"subagent_type": agent, "description": "d", "prompt": "p", **({"model": "sonnet"} if agent == "Explore" else {})}
    return json.dumps({"session_id": "s1", "tool_name": "Agent", "cwd": str(sd.parent), "tool_input": ti, **extra})


def fleet(sd, on=True):
    (sd / "fleet.json").write_text(json.dumps({"on": on, "label": "sl:proj", "next": 2,
                                               "workers": {"W1": {"one_turn": True, "state": "ready"}}}, indent=2))


def guard(sd, agent, env=None, **extra):
    return run_hook("block-coordinator-edits", agent_call(sd, agent, **extra), {"SUPERLITE_STATE_DIR": str(sd), **(env or {})}, sd.parent)


# --- from test_hooks_bash32.py --------------------------------------------------------------------------------

# (pattern, what to use instead)
BANNED = [
    (r"\$\{[A-Za-z0-9_@*\[\]]+(,,?|\^\^?)\}", "case change: printf '%s' \"$x\" | LC_ALL=C tr '[:upper:]' '[:lower:]'"),
    (r"\$'[^']*\\[uU][0-9A-Fa-f]", "$'\\u' escape: write the UTF-8 bytes, $'\\xe2\\x80\\x99'"),
    (r"\b(declare|local|typeset)\s+-[A-Za-z]*[An]", "associative array / nameref"),
    (r"\b(mapfile|readarray|coproc)\b", "while read loop"),
    (r"\bEPOCHSECONDS\b", "$(date +%s)"),
    (r"\$\{[A-Za-z_][A-Za-z0-9_]*@[QEPAaKUuL]\}", "parameter transformation"),
    (r"\$\{[A-Za-z_][A-Za-z0-9_]*\[-[0-9]+\]\}", "negative array index"),
    (r"\$\{[A-Za-z_][A-Za-z0-9_]*:[^}:]*:-[0-9]", "negative substring length"),
    (r"\[\[\s+-v\s", "[[ -v ]]: use [ -n \"${x+set}\" ]"),
    (r"(^|\s)\|&\s|&>>|;;&", "bash 4 redirection / case fallthrough"),
    (r"printf\s+(-v\s+\S+\s+)?['\"]?[^'\"]*%\(", "printf %(...)T: use date"),
    (r"\bshopt\s+-s\s+(globstar|lastpipe|direxpand)\b", "bash 4 shopt"),
    (r"\bwait\s+-n\b", "wait -n"),
]


def offences(text):
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        code = re.sub(r"(^|\s)#.*$", "", line)  # drop comments; good enough for these scripts
        for pat, hint in BANNED:
            if re.search(pat, code):
                out.append(f"{n}: {line.strip()[:100]}  -> {hint}")
    return out
