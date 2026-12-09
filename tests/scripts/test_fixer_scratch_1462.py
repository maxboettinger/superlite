"""B460: the fixers keep their scratch out of the shared tree, as the package reviewer does (#1462)."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REVIEWER = ROOT / "agents" / "package-reviewer.md"
FIXERS = ("agents/fixer-opus.md", "agents/fixer-sonnet.md", "agents/fixer-sonnet-high.md")
REVIEWER_CLAUSE = "one that needs the reviewed checkpoint, in a `mutate start` tree (the `Mutation checks:` rule)"
FIXER_CLAUSE = (
    "one that needs the reviewed version, in a mutation tree of the "
    "`Reviewed version:` checkpoint (the `Experiments:` rule)"
)
REVIEWER_TREE = "besides a mutation tree"
FIXER_TREE = "besides a mutation tree"
REVIEWER_END = "and any mutation tree (`mutate end`) before you report"
FIXER_END = "and any mutation tree (`mutate end`) before you report"


def lines(path):
    return path.read_text(encoding="utf-8").splitlines()


def fixer_line():
    found = [line for line in lines(REVIEWER) if line.startswith("- Scratch:")]
    assert len(found) == 1
    assert found[0].count(REVIEWER_CLAUSE) == 1
    for old in (REVIEWER_TREE, REVIEWER_END):
        assert found[0].count(old) == 1
    return (
        found[0]
        .replace(REVIEWER_CLAUSE, FIXER_CLAUSE)
        .replace(REVIEWER_TREE, FIXER_TREE)
        .replace(REVIEWER_END, FIXER_END)
    )


def test_fixer_scratch_line_is_the_reviewers_with_the_fixer_clause():
    line = fixer_line()
    for rel in FIXERS:
        ls = lines(ROOT / rel)
        assert ls.count(line) == 1, rel
        assert len([each for each in ls if each.startswith("- Scratch:")]) == 1, rel


def test_fixer_scratch_after_experiments():
    line = fixer_line()
    for rel in FIXERS:
        ls = lines(ROOT / rel)
        at = ls.index(line)
        assert ls[at - 1].startswith("- Experiments:"), rel
        assert ls[at + 1].startswith("- For each finding:"), rel


def test_fixer_scratch_names_no_reviewer_only_rule():
    for rel in FIXERS:
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "`Mutation checks:`" not in text, rel
        assert sum(each.startswith("- Experiments:") for each in text.splitlines()) == 1, rel
        assert "`Reviewed version:`" in text, rel
