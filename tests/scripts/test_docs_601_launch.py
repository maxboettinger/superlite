"""B143 (#601): setup, writing-plans and checker texts name the launch entry."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _t(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


SETUP_BULLET = "- for a project with an app, widget, app extension or web UI target: whether its `.superlite/test-cmd.json` (the main checkout's from a linked worktree) holds a `launch` entry, which says per platform whether a worker may launch the app and with which data."
SETUP_TAIL = "`build_prime` copies it into every implementer's prime, and plans name its launch arguments and fixtures in their `## Running-app checks` `reach:` parts;"
REACH = "- **Reach.** `reach:` names how the changed state is reached in the running app: a launch argument, fixture, URL or UI path from the project's `launch` entry in `.superlite/test-cmd.json`"
REACH_TAIL = "Never leave the way in for the checker to find: it reports such a check NOT REACHABLE."
FLAG = "| \"The checker will find a way into that state\" | `reach:` names the launch argument, fixture, URL or preview, or a task adds one. |"
CHECKER = "- Read the `launch` entry in `<ROOT>/.superlite/test-cmd.json` (the main checkout's when ROOT has none): never launch the app on a platform it marks `\"worker\": false` (its Debug build shares the user's own app data). A check there passes only through a preview or snapshot render (below); else it is NOT REACHABLE, naming that entry."


def test_setup_texts():
    s = _t("commands/setup.md")
    assert SETUP_BULLET in s
    assert SETUP_TAIL in s
    assert s.index("find it;") < s.index(SETUP_BULLET)


def test_setup_launch_example_parses():
    s = _t("commands/setup.md")
    m = re.search(r'`("launch": \{.*?\}\})`', s)
    assert m
    d = json.loads("{" + m.group(1) + "}")["launch"]
    workers = {k: v["worker"] for k, v in d.items()}
    assert True in workers.values() and False in workers.values()
    assert all(v.get("why") for v in d.values() if v["worker"] is False)


def test_writing_plans_texts():
    s = _t("skills/writing-plans/SKILL.md") + _t("skills/writing-plans/probe-plan.md")
    assert REACH in s and REACH_TAIL in s
    assert FLAG in s
    assert s.rstrip().index(FLAG) > s.index("## Red flags")


def test_reach_rule_after_running_app_checks():
    lines = _t("skills/writing-plans/probe-plan.md").splitlines()
    i = next(n for n, l in enumerate(lines) if l.startswith("- **Running-app checks.**"))
    assert lines[i + 1].startswith("- **Reach.**")


def test_checker_text():
    s = _t("agents/checker.md")
    assert CHECKER in s
    sec = s.split("## Every check runs")[1].split("\n## ")[0].rstrip().splitlines()
    assert sec[-1] == CHECKER
