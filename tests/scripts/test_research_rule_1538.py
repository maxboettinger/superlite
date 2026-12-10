"""#1538: the research rule sits in four skill files."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SK = ROOT / "skills"
RULE = ("Research or a finding check that spans more than 3 sources goes to a research agent with a pointed brief (fleet on: `sl fleet spawn --role research`, `--web` for web pages; off: `superlite:researcher`; Explore only before a human orchestrator approves the plan); keep only its conclusions and its evidence (file:line, or URL and section).")


def _read(rel):
    return (SK / rel).read_text(encoding="utf-8")


def test_rule_in_sdd():
    text = _read("subagent-driven-development/SKILL.md")
    assert RULE in text.split("## Coordinator batching", 1)[1].split("\n## ", 1)[0]


def test_rule_in_using_superlite():
    text = _read("using-superlite/SKILL.md")
    for s in ("more than 3 sources", "superlite:researcher", "--role research", "file:line"):
        assert s in text
    assert ("Coordinator: fact reads or finding checks over more than 3 sources: `superlite:researcher`, never `general-purpose` (fleet: `--role research`); cite file:line or URL and section.") in text
    assert "**" not in text
    assert len(text) < 1500


def test_rule_in_split_and_fixing():
    for rel, line in (("writing-plans/split.md", "Check each finding"), ("subagent-driven-development/fixing.md", "Check each sol finding")):
        hit = [ln for ln in _read(rel).splitlines() if line in ln]
        assert hit and "Coordinator batching" in hit[0], rel


def test_cut_red_flag_rules_live_elsewhere():
    """The four red-flag rows cut from SDD: each rule keeps a home."""
    sdd = _read("subagent-driven-development/SKILL.md")
    step2 = next(ln for ln in sdd.splitlines() if ln.startswith("2. Per line:"))
    assert "reply READY" in step2 and "never paste the prime" in step2
    assert "only after its reply `READY`" in step2
    assert "never offers a busy agent" in step2
    step4 = next(ln for ln in sdd.splitlines() if ln.startswith("4. Record DONE tasks"))
    assert "commit_task T3 T5 --plan $PLAN --dispatch" in step4
    for rel in ("agents/implementer.md", "agents/fixer-opus.md"):
        assert "by PID" in (ROOT / rel).read_text(encoding="utf-8"), rel
    assert "Kill processes by PID only" in (ROOT / "src/superlite/workflow/build_prime.py").read_text(encoding="utf-8")  # moved there (W3.9)


def test_feature_and_refactor_read_step_names_researcher():
    for rel in ("commands/feature.md", "commands/refactor.md"):
        line = next(ln for ln in (ROOT / rel).read_text(encoding="utf-8").splitlines() if ln.startswith("- Read before designing:"))
        for s in ("more than 3 files", "`superlite:researcher`", "never `general-purpose`", "--role research", "file:line"):
            assert s in line, (rel, s)
