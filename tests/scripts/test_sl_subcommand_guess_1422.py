"""#1422: `sl WORD` for a word that is a tool's subcommand suggests `sl TOOL WORD` before any tool-name guess."""
from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SL = ROOT / "skills" / "subagent-driven-development" / "scripts" / "sl"


def sl(*args):
    return subprocess.run(["bash", str(SL), *args], capture_output=True, text=True, encoding="utf-8", timeout=60)


def guesses(err):
    return [x for x in err.splitlines() if x.startswith("did you mean")]


def test_lint_suggests_plan_tools_lint():
    r = sl("lint")
    assert r.returncode == 2
    assert "sl: unknown tool 'lint'" in r.stderr
    assert guesses(r.stderr) == ["did you mean 'sl plan_tools lint'?"]
    assert "'split'" not in r.stderr
    assert r.stderr.splitlines()[-1].startswith("tools: ")


def test_spawn_suggests_fleet_spawn():
    assert guesses(sl("spawn").stderr) == ["did you mean 'sl fleet spawn'?"]


def test_word_of_several_tools_lists_each_sorted():
    assert guesses(sl("prune").stderr) == ["did you mean one of 'sl plan_tools prune', 'sl pool prune'?"]


def test_routed_words_name_the_routing_tool():
    assert guesses(sl("wait").stderr) == ["did you mean one of 'sl backlog wait', 'sl fleet wait'?"]
    assert guesses(sl("tell").stderr) == ["did you mean 'sl backlog tell'?"]


def test_helper_module_word_is_not_suggested():
    err = sl("stopped").stderr
    assert "fleet_io" not in "\n".join(guesses(err))
    assert "'sl fleet stopped'" not in err


def test_misspelt_tool_keeps_the_name_guess():
    r = sl("plan_tool")
    assert r.returncode == 2
    assert guesses(r.stderr) == ["did you mean 'plan_tools'?"]


def test_no_match_prints_no_guess():
    r = sl("zzqqxxj")
    assert r.returncode == 2 and guesses(r.stderr) == []
    assert r.stderr.splitlines()[-1].startswith("tools: ")
