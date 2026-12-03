"""#1495: a checker captures by window id only, and never boots a clone that still holds its source's sign-ins."""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SDD = ROOT / "skills" / "subagent-driven-development"
sys.path.insert(0, str(SDD / "scripts"))
import backlog_brief as bb  # noqa: E402
import fleet_lead  # noqa: E402

CAPTURE = "a window of the checked process, by its window id (`screencapture -x -l <window id> <file>`)"
CLONE = "erase a clone before its first boot (`xcrun simctl erase <udid>`)"
KILL_HOOK = ROOT / "hooks" / "block-unsafe-kill"
BASH = shutil.which("bash")


def checker(name):
    text = (ROOT / "agents" / "checker.md").read_text(encoding="utf-8")
    m = re.search(rf"^## {re.escape(name)}\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    assert m, name
    return m.group(1)


def fleet_bullet():
    lines = (SDD / "fleet.md").read_text(encoding="utf-8").splitlines()
    return next(x for x in lines if x.startswith("- Checker: `--role checker`"))


def limits():
    return (ROOT / "docs" / "simulator-limits.md").read_text(encoding="utf-8")


def test_checker_captures_only_the_window_id():
    s = checker("macOS apps")
    assert f"Capture only {CAPTURE}: the one allowed form." in s
    assert "another app's window can be in that picture" in s
    assert "No window id (no window on screen) makes the check NOT REACHABLE" in s


def test_checker_region_and_full_screen_forbidden():
    s = checker("macOS apps")
    for part in ("Never the full screen (no `-l`)", "a region (`-R`)", "a display (`-D`)", "`-i`", "`-v`"):
        assert part in s, part
    assert "else a region" not in s and "-R x,y,w,h" not in s
    assert len(re.findall(r"`-R", (ROOT / "agents" / "checker.md").read_text(encoding="utf-8"))) == 1


def test_window_ids_come_from_the_checked_process():
    s = checker("macOS apps")
    assert "`pgrep -nf <app>/Contents/MacOS`" in s
    assert "CGWindowListCopyWindowInfo" in s and 'w["kCGWindowOwnerPID"] as? Int == <PID>' in s


@pytest.mark.skipif(BASH is None, reason="needs bash")
def test_window_id_command_passes_the_hook():
    s = checker("macOS apps")
    cmds = [c for c in re.findall(r"`([^`]+)`", s) if c.startswith(("swift -e ", "pgrep ", "screencapture -x -l", "open -n "))]
    assert len(cmds) == 4, cmds
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_FLEET_")}
    env.update(SUPERLITE_FLEET_WORKER="1", SUPERLITE_FLEET_ROLE="checker")
    for cmd in cmds:
        for a, b in (("<PID>", "4242"), ("<window id>", "81883"), ("<file>", "/tmp/C1.png"), ("<app>", "/tmp/A.app")):
            cmd = cmd.replace(a, b)
        raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})
        r = subprocess.run([BASH, str(KILL_HOOK)], input=raw, capture_output=True, text=True, env=env)
        assert r.returncode == 0, (cmd, r.stderr)


def test_clone_erased_before_first_boot():
    s = checker("Simulators (iOS, iPadOS, watchOS, visionOS)")
    assert CLONE in s
    assert "also when the project's own instructions make one" in s
    assert s.index("xcrun simctl create") < s.index(CLONE)


def test_start_state_before_any_input():
    s = checker("Simulators (iOS, iPadOS, watchOS, visionOS)")
    assert "Before you enter or send anything, the app's first screenshot must show it signed out and unpaired" in s
    assert "enter and send nothing" in s
    assert "a fresh `sl-check-<basename of ROOT>-<n>`" in s


def test_signed_in_only_with_brief_test_data():
    s = checker("Simulators (iOS, iPadOS, watchOS, visionOS)")
    assert "uses only the test data your brief names" in s
    assert "none named: NOT REACHABLE, naming what is missing" in s


def test_same_clauses_everywhere():
    assert CAPTURE in limits() and CLONE in limits()
    assert CAPTURE in fleet_bullet() and CLONE in fleet_bullet()
    assert "the test data a signed-in check may use" in fleet_bullet()


def test_limits_offer_no_bare_screencapture():
    assert "captures it with `screencapture -x` (" not in limits()
    for m in re.finditer(r"`screencapture[^`]*`", limits()):
        assert m.group(0) in ("`screencapture`", "`screencapture -x -l <window id> <file>`"), m.group(0)


@pytest.mark.parametrize("mod", [bb, fleet_lead])
def test_lead_brief_sentence_names_the_clone_rule(mod):
    src = Path(mod.__file__).read_text(encoding="utf-8")
    joined = re.sub(r'"\s*\n\s*f?"', "", src)
    sims = [x for x in joined.splitlines() if "Simulators: append the UDID" in x]
    assert len(sims) == 1
    assert f"never list one you did not create; {CLONE}; " in sims[0]
    assert "copy this sentence into every worker brief" in sims[0]
