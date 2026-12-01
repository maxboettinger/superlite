"""The standing note is never a #1015 refusal, wherever a brief, the packet or the Global constraints carry it (#1264)."""
import sys, types
import pytest
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog_brief as bb  # noqa: E402
import findings  # noqa: E402
import fleet  # noqa: E402
import fleet_io  # noqa: E402
import fleet_roles  # noqa: E402


@pytest.fixture
def r(tmp_path, monkeypatch):
    tmp = tmp_path.resolve(); home = tmp / "home"; home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(fleet_roles, "SKILLS", tmp / "plug" / "skills")
    proj = tmp / "proj"; sd = proj / ".superlite"; sd.mkdir(parents=True)
    other = home / "github" / "other"; (other / "src").mkdir(parents=True)
    (other / "src" / "a.py").write_text("a\n"); (other / "src" / "b.py").write_text("b\n")
    (home / ".local" / "share").mkdir(parents=True)
    return types.SimpleNamespace(home=home, proj=proj, sd=sd, other=other)


def note(r, *body):
    (r.sd / "briefs").mkdir(exist_ok=True)
    (r.sd / "briefs" / "lead.md").write_text("# Lead brief\n" + bb.NOTE_HEAD + "\n" + "".join(f"    {b}\n" for b in body) + "Rulings from shipped batches: none\n")


def lock(r):
    return f"Lock: {r.other}/src/a.py before the suite"


def test_note_in_global_constraints_without_header_is_text(r):
    note(r, lock(r))
    assert fleet_io.brief_outside(f"# Brief\n\n## Global constraints\n\n- {lock(r)}\n", r.proj, r.sd) == []


def test_reindented_listed_and_quoted_copies_are_text(r):
    note(r, lock(r))
    for prefix in ["", "  ", "\t", "- ", "  * ", "> ", "> - ", "+ "]:
        assert fleet_io.brief_outside(f"{prefix}{lock(r)}  \n", r.proj, r.sd) == []


def test_header_with_reindented_body_is_text(r):
    note(r, lock(r), f"Also see {r.other}/src/b.py")
    text = f"{bb.NOTE_HEAD}\n  {lock(r)}\n  Also see {r.other}/src/b.py\n"
    assert fleet_io.brief_outside(text, r.proj, r.sd) == []


def test_other_lines_naming_the_note_path_are_still_refused(r):
    note(r, lock(r))
    assert fleet_io.brief_outside(f"- {lock(r)}\nRead {r.other}/src/a.py\n", r.proj, r.sd) == [f"{r.other}/src/a.py"]
    assert fleet_io.brief_outside(f"- {lock(r)} and edit it\n", r.proj, r.sd) == [f"{r.other}/src/a.py"]


def test_no_lead_brief_keeps_todays_check(r):
    assert fleet_io.brief_outside(f"- {lock(r)}\n", r.proj, r.sd) == [f"{r.other}/src/a.py"]


def test_unquoted_blanks_matching_lines_and_keeps_line_count(r):
    note(r, "Lock: /o/l.lock first", "")
    assert findings.unquoted("x\n- Lock: /o/l.lock first\n\ny", r.sd) == "x\n\n\ny"
    assert findings.unquoted("x\n- Lock: /o/l.lock first\ny") == "x\n- Lock: /o/l.lock first\ny"
    assert findings.unquoted(f"- {bb.NOTE_HEAD}", r.sd) == ""


def test_packet_with_plan_constraints_passes_the_note(r):
    note(r, lock(r))
    plan = r.proj / "docs" / "plans" / "p.md"; plan.parent.mkdir(parents=True)
    head = "# P\n\n**Goal:** g\n\n## Global constraints\n\n"
    tail = "\n### T1 x\n**Owns:** a.py\n"
    plan.write_text(head + f"- {lock(r)}\n" + tail)
    packet = r.sd / "review-packet.md"; packet.write_text("# Review packet\n")
    assert fleet_io.brief_refusal(r.sd, packet, "final-reviewer", plan=plan) is None
    plan.write_text(head + f"- {lock(r)}\n- Read {r.other}/src/b.py\n" + tail)
    got = fleet_io.brief_refusal(r.sd, packet, "final-reviewer", plan=plan)
    assert isinstance(got, str) and "src/b.py" in got
    assert lock(r) in fleet.with_constraints("# Review packet\n", plan)


def test_header_block_with_another_body_stays_blank(r):
    note(r, lock(r))
    older = f"{bb.NOTE_HEAD}\n    Read {r.other}/src/b.py first\n"
    assert fleet_io.brief_outside(older, r.proj, r.sd) == []
    longer = f"{bb.NOTE_HEAD}\n    {lock(r)}\n    Read {r.other}/src/b.py first\n"
    assert fleet_io.brief_outside(longer, r.proj, r.sd) == []


@pytest.mark.parametrize("mark,opening,closing", [("```", "```python", "```"), ("~~~", "~~~sh", "~~~"), ("```python", "```python", "```")])
def test_note_code_block_leaves_a_briefs_fences_alone(r, mark, opening, closing):
    note(r, mark, "make lock")
    text = f"{opening}\nls\n{closing}\nRead {r.other}/src/b.py\n"
    assert fleet_io.brief_outside(text, r.proj, r.sd) == [f"{r.other}/src/b.py"]


def test_undecodable_lead_brief_is_no_note(r):
    (r.sd / "briefs").mkdir()
    (r.sd / "briefs" / "lead.md").write_bytes(b"\xff\xfe\n")
    assert findings.standing_note(r.sd) == []
    assert fleet_io.brief_outside(f"Read {r.other}/src/b.py\n", r.proj, r.sd) == [f"{r.other}/src/b.py"]
