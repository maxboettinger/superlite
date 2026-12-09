"""B505: the docs name the packet's run folder, test result, `--since` pass, shard end and the seam `--after` run."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SDD = ROOT / "skills" / "subagent-driven-development"


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def test_tools_doc_names_the_new_packet_flags():
    doc = read(ROOT / "docs" / "tools.md")
    for want in ("--since", "review-since.diff", "section 0e", "End of shard", "seen failing, then fixed", "--plan <run folder>"):
        assert want in doc, want


def test_tools_doc_names_the_seam_changes():
    doc = read(ROOT / "docs" / "tools.md")
    for want in ("--after", "awaits", "RULED:"):
        assert want in doc, want


def test_sdd_final_review_names_since():
    sdd = read(SDD / "SKILL.md")
    assert "--since <sha>" in sdd and "--plan <run folder>" in sdd and "reviewed head:" in sdd


def test_later_round_docs_name_since():
    for p in (ROOT / "skills" / "brainstorming" / "SKILL.md", SDD / "fixing.md", SDD / "fleet.md"):
        assert "--since <reviewed head>" in read(p), p.name
