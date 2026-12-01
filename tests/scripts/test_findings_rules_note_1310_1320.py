"""#1310 #1320: fix briefs copy the lead brief's worker-brief sentences; `findings route --note FILE` adds coordinator notes."""
import json
import sys

from test_plan_tools import SCRIPTS
from test_findings_route import f, run  # noqa: F401  (the fixture)

sys.path.insert(0, str(SCRIPTS))
import backlog_brief as bb  # noqa: E402
import findings  # noqa: E402

BUILD = "Builds: the verdict is `sl run_tests`; copy this sentence into every worker brief."
SIMS = "Simulators: append each UDID to /w/.superlite/simulators.txt; copy this sentence into every worker brief."
LINES = [f"Build: x, the test layers. {BUILD}", SIMS, "Other."]
NOTE = f"{bb.NOTE_HEAD}\n    run_tests -m is refused for now\n"
HEADING = "## Coordinator notes\n\nThese notes add to the fix brief above; fix only the findings it lists all the same.\n"


def lead(sd, text, name="lead.md"):
    (sd / "briefs").mkdir(exist_ok=True)
    (sd / "briefs" / name).write_text(text, encoding="utf-8")


def test_worker_rules_from_lead_md(tmp_path):
    lead(tmp_path, "\n".join(LINES) + "\n")
    assert findings.worker_rules(tmp_path) == [BUILD, SIMS]


def test_worker_rules_prefers_lead_build(tmp_path):
    lead(tmp_path, "Simulators: A; copy this sentence into every worker brief.\n")
    lead(tmp_path, "Simulators: B; copy this sentence into every worker brief.\n", "lead-build.md")
    assert findings.worker_rules(tmp_path) == ["Simulators: B; copy this sentence into every worker brief."]


def test_worker_rules_none(tmp_path):
    assert findings.worker_rules(tmp_path) == []


def test_worker_rules_skip_note_block(tmp_path):
    lead(tmp_path, f"{bb.NOTE_HEAD}\n    Note: x; copy this sentence into every worker brief.\n{SIMS}\n")
    assert findings.worker_rules(tmp_path) == [SIMS]


def test_worker_rules_dedup(tmp_path):
    lead(tmp_path, f"{SIMS} {BUILD}\n{SIMS}\n")
    assert findings.worker_rules(tmp_path) == [SIMS, BUILD]


def test_with_note():
    assert findings.with_note("# Fix\n", "Rule A\n") == f"# Fix\n\n{HEADING}\nRule A\n"
    assert findings.with_note("# Fix\n", "  \n") == "# Fix\n"
    assert findings.with_note("# Fix\n", None) == "# Fix\n"


def test_fix_brief_rules_after_note(run):
    root, sd, plan, report = run
    lead(sd, NOTE + "\n".join(LINES) + "\n")
    findings.route(sd, plan, [report("FR1", [f("src/a.py", 1, 1)])], "/sl/sl")
    text = (sd / "briefs" / "fix-F-T1-1.md").read_text(encoding="utf-8")
    block = f"{NOTE}\n{BUILD}\n{SIMS}\n"
    assert block in text and text.index(block) < text.index("Findings:")


def test_fix_brief_rules_without_note(run):
    root, sd, plan, report = run
    lead(sd, "\n".join(LINES) + "\n")
    findings.route(sd, plan, [report("FR1", [f("src/a.py", 1, 1)])], "/sl/sl")
    text = (sd / "briefs" / "fix-F-T1-1.md").read_text(encoding="utf-8")
    assert f"\n\n{BUILD}\n{SIMS}\n\nFindings:" in text


def test_coordinator_brief_rules(run):
    root, sd, plan, report = run
    lead(sd, NOTE + "\n".join(LINES) + "\n")
    (sd / "fleet.json").write_text(json.dumps({"workers": {"W1": {"state": "busy", "role": "implementer", "task": "T1"}}}))
    findings.route(sd, plan, [report("FR1", [f("src/a.py", 1, 1)])], "/sl/sl")
    text = (sd / "briefs" / "fix-F-C-1.md").read_text(encoding="utf-8")
    block = f"{NOTE}\n{BUILD}\n{SIMS}\n"
    assert block in text and text.index(block) < text.index("Findings:")


def test_route_note_every_brief(run):
    root, sd, plan, report = run
    note = root / "notes.md"
    note.write_text("Rule A\n", encoding="utf-8")
    r = report("FR1", [f("src/a.py", 1, 1), f("src/d.py", 2, 1)])
    assert findings.main(["route", "--plan", str(plan), "--note", str(note), r]) == 0
    briefs = sorted(sd.glob("briefs/fix-*.md"))
    assert len(briefs) == 2
    for b in briefs:
        assert b.read_text(encoding="utf-8").endswith(f"\n\n{HEADING}\nRule A\n")


def test_route_note_missing_file_exits_2(run, capsys):
    root, sd, plan, report = run
    r = report("FR1", [f("src/a.py", 1, 1)])
    assert findings.main(["route", "--plan", str(plan), "--note", "nope.md", r]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: note not found:") and "--note takes the path of a notes file, not inline text" in err
    assert sorted(sd.glob("briefs/fix-*.md")) == []


def test_route_note_outside_path_exits_2(run, capsys, tmp_path):
    root, sd, plan, report = run
    other = tmp_path / "other"
    other.mkdir()
    (other / "x.md").write_text("s", encoding="utf-8")
    note = root / "notes.md"
    note.write_text(f"Compare with {other}/x.md.\n", encoding="utf-8")
    r = report("FR1", [f("src/a.py", 1, 1)])
    assert findings.main(["route", "--plan", str(plan), "--note", str(note), r]) == 2
    err = capsys.readouterr().err
    assert "names paths outside the project" in err and f"{other}/x.md" in err
    assert sorted(sd.glob("briefs/fix-*.md")) == []


def test_route_note_not_utf8_exits_2(run, capsys):
    root, sd, plan, report = run
    note = root / "notes.md"
    note.write_bytes(b"\xff\xfe")
    r = report("FR1", [f("src/a.py", 1, 1)])
    assert findings.main(["route", "--plan", str(plan), "--note", str(note), r]) == 2
    assert capsys.readouterr().err.startswith(f"error: cannot read note {note.resolve()}: ")
    assert sorted(sd.glob("briefs/fix-*.md")) == []


def test_route_empty_note_no_section(run):
    root, sd, plan, report = run
    note = root / "notes.md"
    note.write_text(" \n", encoding="utf-8")
    r = report("FR1", [f("src/a.py", 1, 1)])
    assert findings.main(["route", "--plan", str(plan), "--note", str(note), r]) == 0
    assert "## Coordinator notes" not in (sd / "briefs" / "fix-F-T1-1.md").read_text(encoding="utf-8")


def test_unquoted_blanks_worker_rule_sentences(run, tmp_path):
    root, sd, plan, report = run
    other = tmp_path / "other"
    other.mkdir()
    rule = f"Write results to {other}/x.md; copy this sentence into every worker brief."
    lead(sd, rule + "\n")
    assert findings.unquoted(f"intro\n{rule}\nend", sd) == "intro\n\nend"
