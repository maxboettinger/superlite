"""Every prime kind and every review brief copy the lead brief's "copy this sentence into every worker brief." sentences (#1310)."""
from __future__ import annotations

import sys

from helpers.fleet import world  # noqa: F401
from helpers.fleet import fleet_for_review_rw as rw  # noqa: F401
from helpers import SCRIPTS
from test_prime_corrections import HEAD as CORRECTIONS, put
from test_prime_standing_note_738 import kinds
from test_slim_prime import make

sys.path.insert(0, str(SCRIPTS))
import backlog_brief as bb  # noqa: E402
import build_prime  # noqa: E402
import fleet  # noqa: E402

BUILDS = "Builds: the verdict is `sl run_tests`; copy this sentence into every worker brief."
SIMS = "Simulators: S; copy this sentence into every worker brief."
RULES = "## Worker rules (from the lead brief)\n\n"
NOTE = f"{bb.NOTE_HEAD}\n    first rule of main"
LEAD = f"# Lead\n{NOTE}\nBuild: x, the test layers. {BUILDS}\n{SIMS}\nOther.\n"


def lead(sd, text=LEAD):
    (sd / "briefs").mkdir(parents=True, exist_ok=True)
    (sd / "briefs" / "lead.md").write_text(text, encoding="utf-8")
    return sd


def constrain(plan, *lines):
    old = "- Numbers are always float64.\n"
    plan.write_text(plan.read_text(encoding="utf-8").replace(old, old + "".join(x + "\n" for x in lines), 1), encoding="utf-8")


def check_placed(text, after):
    assert text.count(RULES) == 1
    assert f"## Standing note\n\n{NOTE}\n\n{RULES}{BUILDS}\n{SIMS}\n\n" in text
    assert text.index(RULES) < text.index(CORRECTIONS) < text.index(after)


def test_rules_section_text(tmp_path):
    sd = lead(tmp_path / ".superlite", SIMS + "\n")
    assert build_prime.rules_section(sd) == RULES + SIMS
    assert build_prime.rules_section(sd, skip=[f"- {SIMS}"]) == ""
    assert build_prime.rules_section(None) == ""
    assert build_prime.rules_section(tmp_path / "none") == ""


def test_slim_prime_rules_after_note(tmp_path):
    plan = make(tmp_path)
    sd = lead(tmp_path / ".superlite")
    put(tmp_path, "Use uv, never pip")
    check_placed(build_prime.build_slim(str(plan), sd).decode("utf-8"), "## Background")


def test_full_prime_rules(tmp_path):
    plan = make(tmp_path)
    sd = lead(tmp_path / ".superlite")
    put(tmp_path, "Use uv, never pip")
    check_placed(build_prime.build(str(plan), None, [], sd).decode("utf-8"), "## Plan")


def test_mini_prime_rules(tmp_path):
    plan = make(tmp_path)
    sd = lead(tmp_path / ".superlite")
    put(tmp_path, "Use uv, never pip")
    check_placed(build_prime.build_mini(str(plan), "haiku", sd).decode("utf-8"), "## Constraints")


def test_rules_stand_alone_without_a_standing_note(tmp_path):
    plan = make(tmp_path)
    sd = lead(tmp_path / ".superlite", SIMS + "\n")
    for data in kinds(plan, sd):
        text = data.decode("utf-8")
        assert f"{RULES}{SIMS}\n\n" in text and "## Standing note" not in text
        assert text.index("Rules:") < text.index(RULES)


def test_rules_skip_constraint_duplicate(tmp_path):
    plan = make(tmp_path)
    constrain(plan, f"- {SIMS}")
    sd = lead(tmp_path / ".superlite")
    for data in kinds(plan, sd):
        text = data.decode("utf-8")
        assert f"{RULES}{BUILDS}\n\n" in text
        assert text.count(SIMS) == 1


def test_rules_skip_sentence_inside_a_longer_constraint_line(tmp_path):
    plan = make(tmp_path)
    constrain(plan, f"- Build: x, the test layers. {BUILDS}")
    sd = lead(tmp_path / ".superlite")
    for data in kinds(plan, sd):
        text = data.decode("utf-8")
        assert f"{RULES}{SIMS}\n\n" in text
        assert text.count(BUILDS) == 1


def test_rules_all_duplicates_no_section(tmp_path):
    plan = make(tmp_path)
    constrain(plan, f"- {BUILDS}", f"- {SIMS}")
    sd = lead(tmp_path / ".superlite")
    for data in kinds(plan, sd):
        assert b"## Worker rules" not in data


def test_no_lead_md_prime_unchanged(tmp_path):
    plan = make(tmp_path)
    sd = tmp_path / ".superlite"
    without = kinds(plan, None)
    assert kinds(plan, sd) == without
    lead(sd, "# Lead\nno rule here\n")
    assert kinds(plan, sd) == without
    assert all(b"## Worker rules" not in x for x in without)


def review(rw, *a):
    assert fleet.main(["spawn", "--for-review", "T3", "--plan", str(rw.plan), *a]) == 0
    return (rw.sd / "briefs" / "review-T3.md").read_text(encoding="utf-8")


def test_review_brief_rules_before_coordinator_notes(rw):  # noqa: F811
    lead(rw.sd)
    (rw.sd / "notes.txt").write_text("my note", encoding="utf-8")
    text = review(rw, "--note", str(rw.sd / "notes.txt"))
    assert f"\n\n{NOTE}\n\n{BUILDS}\n{SIMS}\n\n## Coordinator notes\n\n" in text
    assert text.count(BUILDS) == 1 and text.count(SIMS) == 1
    assert text.endswith("my note\n")


def test_review_brief_rules_without_standing_note(rw):  # noqa: F811
    plain = review(rw)
    lead(rw.sd, SIMS + "\n")
    assert review(rw) == plain.rstrip("\n") + f"\n\n{SIMS}\n"


def test_review_brief_without_lead_md_unchanged(rw):  # noqa: F811
    plain = review(rw)
    lead(rw.sd, "# Lead\nno rule here\n")
    assert review(rw) == plain
    assert "worker brief" not in plain


def test_unreadable_note_is_refused_without_traceback(rw, capsys):  # noqa: F811
    note = rw.sd / "notes.txt"
    note.write_bytes(b"\xff\xfe bad")
    assert fleet.main(["spawn", "--for-review", "T3", "--plan", str(rw.plan), "--note", str(note)]) == 2
    assert f"error: cannot read note {note.resolve()}: " in capsys.readouterr().err
    assert not (rw.sd / "briefs" / "review-T3.md").exists()
