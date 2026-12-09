from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SDD = (ROOT / "skills" / "subagent-driven-development" / "SKILL.md").read_text(encoding="utf-8")
OPINION = "`\"$SL\" opinion run --stage review --plan $PLAN --round N --input <abs>/.superlite/review-packet.md --member sol`"


def final_review():
    return SDD.split("## Final review\n", 1)[1].split("\n## ", 1)[0]


def step(n):
    return next(l for l in final_review().splitlines() if l.startswith(f"{n}. "))


def test_step3_names_the_opinion_run_command_1595():
    line = step(3)
    assert "Round 1 and `--full` start the opinion pass (`fixing.md`) with it, in the background: " + OPINION + "." in line
    assert "Plus opinion pass" not in line


def test_step2_packet_names_round_flags_1595():
    assert "round 1 and `--full` add `--full-diff`, later rounds add `--since <sha>` (prior `reviewed head:`) with `--previous <rounds.md>`" in step(2)


def test_step4_points_to_the_round_rule_1604():
    assert "one more `run_tests --background`; next round: `verification-before-completion`." in step(4)


def test_diagram_loops_fixers_back_to_the_full_run_1604():
    assert "  V -- yes --> FX[fixers] -- up to round 3 --> ST\n" in final_review()
    assert "ST2[" not in SDD


def test_plan_names_the_run_folder_without_a_plan_1595():
    assert "`PLAN` = the plan file (no plan: `.superlite`); pass `--plan $PLAN` everywhere." in SDD
