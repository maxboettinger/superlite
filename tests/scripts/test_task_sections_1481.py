"""#1481: `sl task Tn` adds the longest heading a mention names, never the shorter heading inside its text."""
import sys

import pytest

from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import task  # noqa: E402
import plan_tools as pt  # noqa: E402

SHORT = "## Snippet rules\nrun it once"
LONG = "## Measurement snippet rules\nrun it five times"


def mk(sections: str, body: str = "") -> pt.Plan:
    return pt.Plan(
        f"# Plan\n\n{sections}\n\n## Package\n\n### T1 First\n**Owns:** a.py\n\n### T2 Second\n**Owns:** b.py\n{body}\n"
    )


def secs(sections: str, body: str) -> list[str]:
    plan = mk(sections, body)
    return task.referenced_sections(plan, plan.by_id["T2"])


@pytest.mark.parametrize("sections", [f"{SHORT}\n\n{LONG}", f"{LONG}\n\n{SHORT}"])
@pytest.mark.parametrize("head", ["Measurement snippet rules", "`## Measurement snippet rules`", "`Measurement snippet rules`",
                                  "**Measurement** snippet rules", "measurement  snippet rules"])
def test_only_the_named_one(sections, head):
    assert secs(sections, f"**Plan sections:** {head}") == [LONG]


@pytest.mark.parametrize("sections", [f"{SHORT}\n\n{LONG}", f"{LONG}\n\n{SHORT}"])
@pytest.mark.parametrize("head", ["Snippet rules", "`## Snippet rules`", "snippet rules"])
def test_only_the_named_short_one(sections, head):
    assert secs(sections, f"**Plan sections:** {head}") == [SHORT]


@pytest.mark.parametrize("body", ["**Plan sections:** Measurement snippet rules, Snippet rules",
                                  "**Plan sections:** `## Snippet rules`; `## Measurement snippet rules`",
                                  "**Plan sections:** Snippet rules\n**Notes:** obey the measurement snippet rules"])
def test_both_named(body):
    assert secs(f"{SHORT}\n\n{LONG}", body) == [SHORT, LONG]


def test_render_and_cli_print_only_the_named_one(tmp_path, capsys):
    plan = mk(f"{SHORT}\n\n{LONG}", "**Plan sections:** Measurement snippet rules")
    assert task.render(plan, "T2").endswith(f"## Plan sections this task names\n\n{LONG}\n")
    f = tmp_path / "plan.md"
    f.write_text(plan.text)
    assert task.main(["T2", "--plan", str(f)]) == 0
    out = capsys.readouterr().out
    assert LONG in out and SHORT not in out


def test_short_name_outside_the_long_one():
    body = "First the measurement snippet rules, then the plain snippet rules."
    assert secs(f"{SHORT}\n\n{LONG}", body) == [SHORT, LONG]


@pytest.mark.parametrize("long", ["## Snippet rules for tests\nx", "## All snippet rules here\nx", "## Snippet rules: tests\nx"])
def test_short_name_at_every_place_in_the_long_one(long):
    name = long[3:-2]
    assert secs(f"{SHORT}\n\n{long}", f"**Plan sections:** {name}") == [long]
    assert secs(f"{SHORT}\n\n{long}", "**Plan sections:** Snippet rules") == [SHORT]


def test_three_names_in_one_another():
    big = "## New measurement snippet rules\nx"
    three = f"{SHORT}\n\n{LONG}\n\n{big}"
    assert secs(three, "see New measurement snippet rules") == [big]
    assert secs(three, "see Measurement snippet rules") == [LONG]
    assert secs(three, "see Snippet rules") == [SHORT]


DESIGN, RULES = "## Design\nd", "## Design rules\nr"


@pytest.mark.parametrize("body", ["per Design rules", "section Design rules", "§ Design rules", "read ## Design rules",
                                  "the Design rules section", "**Plan sections:** Design rules"])
def test_one_word_heading_inside_a_longer_name(body):
    assert secs(f"{DESIGN}\n\n{RULES}", body) == [RULES]


@pytest.mark.parametrize("body", ["per Design", "section Design", "§ Design", "read ## Design now", "the Design section", "both Designs"])
def test_one_word_heading_named_alone(body):
    assert secs(f"{DESIGN}\n\n{RULES}", body) == [DESIGN]


def test_one_word_heading_named_beside_the_longer_name():
    assert secs(f"{DESIGN}\n\n{RULES}", "per Design rules and Design") == [DESIGN, RULES]
    assert secs(f"{DESIGN}\n\n{RULES}", "per Design rules, design sections 1 to 3") == [DESIGN, RULES]


def test_overlapping_explicit_forms_each_count():
    two = "## Main section\nm\n\n## Design\nd"
    assert secs(two, "main section design section") == ["## Main section\nm", DESIGN]


@pytest.mark.parametrize("body", ["see `task.py` Changes", "see task.py Changes", "**Notes:** the `task.py` Changes apply"])
def test_code_span_in_the_longer_name(body):
    two = "## Changes\nall\n\n## `task.py` changes\none"
    assert secs(two, body) == ["## `task.py` changes\none"]


def test_code_span_after_the_one_word():
    two = "## Design\nd\n\n## Design `rules`\nr"
    assert secs(two, "per Design `rules`") == ["## Design `rules`\nr"]
    assert secs(two, "per Design `x`") == [DESIGN]


def test_field_label_is_still_no_mention():
    assert secs("## Notes\nshared notes", "**Notes:** do x") == []
    assert secs("## Notes\nshared notes", "**Notes:** see Notes above") == ["## Notes\nshared notes"]


ONE, MANY = "## Shared helper\none", "## Shared helpers\nmany"


@pytest.mark.parametrize("sections", [f"{ONE}\n\n{MANY}", f"{MANY}\n\n{ONE}"])
def test_plural_pair(sections):
    assert secs(sections, "use the shared helper") == [ONE]
    assert secs(sections, "use the Shared helpers") == [MANY]
    assert sorted(secs(sections, "the shared helper is one of the shared helpers")) == [ONE, MANY]


def test_plural_pair_of_one_word():
    two = "## Rule\none\n\n## Rules\nmany"
    assert secs(two, "per Rule") == ["## Rule\none"]
    assert secs(two, "per Rules") == ["## Rules\nmany"]


def test_plural_of_the_longer_name_claims_too():
    long = "## Measurement snippet rule\nx"
    assert secs(f"{SHORT}\n\n{long}", "the measurement snippet rules") == [long]


def test_plural_alone_is_unchanged():
    assert secs(ONE, "see shared helpers") == [ONE]
    assert secs(MANY, "see shared helper") == [MANY]


def test_partial_overlap_keeps_both():
    two = "## Snippet rules\na\n\n## Rules table\nb"
    assert secs(two, "the snippet rules table") == ["## Snippet rules\na", "## Rules table\nb"]


def test_same_text_twice_keeps_both():
    two = "## 1. Snippet rules\na\n\n## 2. Snippet rules\nb"
    assert secs(two, "the snippet rules") == ["## 1. Snippet rules\na", "## 2. Snippet rules\nb"]


def test_nested_headings():
    tree = "## Snippet rules\nintro\n### Measurement snippet rules\nfive times"
    assert secs(tree, "see Measurement snippet rules") == ["### Measurement snippet rules\nfive times"]
    assert secs(tree, "see Snippet rules") == [tree]
    assert secs(tree, "see Snippet rules and Measurement snippet rules") == [tree]


def test_a_name_printed_inside_its_parent_still_claims():
    tree = "## Shared notes\nintro\n### Measurement snippet rules\nfive times"
    assert secs(f"{tree}\n\n{SHORT}", "shared notes: the measurement snippet rules") == [tree]


def test_deeper_heading_leaves_its_parent_named():
    tree = "## Snippet rules\nintro\n#### Measurement snippet rules\nfive times"
    assert secs(tree, "see Measurement snippet rules") == [tree]


@pytest.mark.parametrize("other", ["## Task graph\ng", "## Global constraints\n- c", "## Empty snippet rules"])
def test_heading_that_prints_nothing_still_claims(other):
    name = other.split("\n")[0][3:]
    short = f"## {name.split(' ', 1)[1].capitalize()}\ns"
    body = f"per {name.title()}"
    assert secs(f"{short}\n\n{other}", body) == []
    assert secs(short, body) == [short]


def test_task_headings_claim_nothing():
    plan = pt.Plan(f"# Plan\n\n{SHORT}\n\n### T1 New snippet rules\n**Owns:** a.py\n")
    assert task.referenced_sections(plan, plan.by_id["T1"]) == [SHORT]


def test_fenced_longer_heading_claims_nothing():
    fenced = "```\n## Measurement snippet rules\nx\n```"
    assert secs(f"{SHORT}\n\n{fenced}", "see Measurement snippet rules")[0].startswith("## Snippet rules\n")


def test_letters_that_change_length_in_lower_case():
    two = "## Design\nd\n\n## İstanbul Design\ni"
    assert secs(two, "İ İ İ İ per İstanbul Design") == ["## İstanbul Design\ni"]
    assert secs(two, "İ İ İ İ per Design") == [DESIGN]
