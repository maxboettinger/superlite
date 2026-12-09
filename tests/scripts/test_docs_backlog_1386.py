from pathlib import Path

from _fixtures import FIXTURES

ROOT = Path(__file__).resolve().parents[2]
SDD = ROOT / "skills" / "subagent-driven-development"
MAIN = (SDD / "backlog-main.md").read_text(encoding="utf-8")
LEAD = (SDD / "backlog.md").read_text(encoding="utf-8")
CMD = (ROOT / "commands" / "backlog.md").read_text(encoding="utf-8")
FIX = (FIXTURES / "rules_684" / "backlog.txt").read_text(encoding="utf-8")
FILE_OTHER = "when the user asks, main files each in that repository's tracker (`gh issue create -R <owner>/<repo>`)"


def test_other_repository_filed_on_request():
    for t in (MAIN, CMD, FIX):
        assert "file none of them here; the user takes each to that repository's tracker" not in t
        assert FILE_OTHER in t
        assert "`B follow-up: other repository <owner>/<repo>: ...`" in t


def test_ship_lock_wait_flag():
    assert "A `WAIT:` line (exit 0) means run it again, or add a bare `--wait` to queue until the ship lock is free." in MAIN
    assert "A `RERUN:` line (exit 0) means run the same merge command again." in MAIN


def test_main_helpers_name_brief_rules():
    line = next(l for l in MAIN.splitlines() if "Main's helpers:" in l)
    for s in ("fleet brief check", "--web", "brief rules (#1363):", "research worker: writes", "Output:",
              "write rule is fixed at spawn", "names simulator"):
        assert s in line, s


def test_owed_done_and_status_lines():
    for s in ("backlog owed --done", "undone:", "re-check failed:", "wrote question.json, still running",
              "needs_decision and parked only when not 0"):
        assert s in MAIN, s
    for s in ("owed --done", "undone:", "re-check failed:", "wrote question.json, still running"):
        assert s in CMD, s


def test_acceptance_deploy_ships_without_question():
    bullet = next(l for l in LEAD.splitlines() if l.startswith("- Acceptance:"))
    assert "with ship approved, a step needing a deploy, production data or the user's own device ships without the question" in bullet
    assert "(ACCEPT_DEPLOY of the lead brief)" in bullet
    assert "Refs #N" in bullet and "Unverified: <step> (#N)" in bullet
    assert "with ship approved, a step needing a deploy, production data or the user's own device ships without the question" in FIX


def test_brief_not_found_gets_no_closing_line():
    line = next(l for l in MAIN.splitlines() if "Main's helpers:" in l)
    assert "(a brief that is not found gets no closing line; spawn and `send --brief` print it too)" in line
