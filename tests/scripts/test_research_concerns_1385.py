# tests/scripts/test_research_concerns_1385.py: research reports carry their concerns; an empty list on DONE_WITH_CONCERNS is flagged (#1385)
import json
import pytest
from helpers.fleet import fleet_io_world as world, io  # noqa: F401
import fleet_report

ADDED = "`concerns` holds each concern or unchecked claim, one line each; DONE_WITH_CONCERNS needs at least one."


def set_role(world, wid, role):
    p = world.sd / "fleet.json"
    d = json.loads(p.read_text())
    d["workers"][wid]["role"] = role
    p.write_text(json.dumps(d))


def finish(world, role, text):
    set_role(world, "W1", role)
    w = json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]
    w["task"] = "R1"
    return io._finish(world.sd, "W1", w, text, "transcript")


def reply(status, **extra):
    return f"Status: {status}\n```json\n" + json.dumps({"status": status, **extra}) + "\n```"


def test_research_contract():
    key = '"concerns": ["<one line per concern or unchecked claim>"], '
    assert fleet_report.WORK.count('"summary"') == 1
    want = fleet_report.WORK.replace('"summary"', key + '"summary"') + " " + ADDED
    assert fleet_report.RESEARCH_WORK == want
    assert fleet_report._brief_line("research", "/p/R1.md") == "Read /p/R1.md and do what it says. " + want


def test_other_roles_unchanged():
    work, not_run = fleet_report.WORK, fleet_report.NOT_RUN
    assert "concerns" not in work
    for role in ("implementer", "fixer", "writer"):
        assert fleet_report._brief_line(role, "/p/b.md") == f"Read /p/b.md and do what it says. {work}"
        assert io.report_contract({"role": role, "task": "T3"}) == work
    assert fleet_report._brief_line("package-reviewer", "/p/b.md") == f"Read /p/b.md and do what it says. {work} {not_run}"
    assert io.report_contract({"role": "package-reviewer"}) == f"{work} {not_run}"


def test_report_contract_research():
    assert io.report_contract({"role": "research", "task": "R1"}) == fleet_report.RESEARCH_WORK


@pytest.mark.parametrize("extra", [{}, {"concerns": []}])
def test_note_empty_concerns(world, capsys, extra):
    finish(world, "research", reply("DONE_WITH_CONCERNS", **extra))
    lines = capsys.readouterr().out.splitlines()
    at = next(i for i, x in enumerate(lines) if x.startswith("W1 R1 DONE_WITH_CONCERNS findings=0 "))
    assert lines[at + 1] == f"W1 R1 DONE_WITH_CONCERNS without concerns: read {world.sd}/fleet/reports/R1.md"


def test_no_note_with_concerns(world, capsys):
    finish(world, "research", reply("DONE_WITH_CONCERNS", concerns=["c1"]))
    out = capsys.readouterr().out
    assert " concerns=1 " in out and "without concerns" not in out


def assert_no_note(world, capsys, role, status):
    finish(world, role, reply(status))
    out = capsys.readouterr().out
    assert f"W1 R1 {status} " in out and "without concerns" not in out


def test_no_note_other_roles(world, capsys):
    assert_no_note(world, capsys, "implementer", "DONE_WITH_CONCERNS")


def test_no_note_done(world, capsys):
    assert_no_note(world, capsys, "research", "DONE")
