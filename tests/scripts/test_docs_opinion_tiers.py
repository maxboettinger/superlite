"""The skill and reference text of the opinion pass (`sl opinion`) and the Opus implementer tier."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SDD = "skills/subagent-driven-development"


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def line_with(rel: str, *needles: str) -> str:
    return next((ln for ln in read(rel).splitlines() if all(n in ln for n in needles)), "")


def test_plan_pass_text():
    text = read("skills/writing-plans/split.md")
    for s in ("sl opinion run --stage plan", "run_in_background: true", "timeout: 1800000"):
        assert s in text, s


def test_review_pass_text():
    text = read(f"{SDD}/fixing.md")
    for s in ("sl opinion run --stage review", "--full-diff", "sl opinion reject", "report: none", "timeout: 1800000"):
        assert s in text, s


def test_backlog_rule():
    assert "sl opinion run --stage plan" in read(f"{SDD}/backlog.md")


def test_reference_rows():
    t3 = "skills/using-superlite/references/t3-tools.md"
    assert line_with(t3, "| ", "sl opinion run", "t3_background_wait")
    claude = read("skills/using-superlite/references/claude-code-tools.md")
    assert "sl opinion run" in claude and "codex exec" in claude
    assert "delegate_task" in line_with(t3, "| Another provider or model |")


def test_sdd_pointer_and_retry():
    text = read(f"{SDD}/SKILL.md")
    assert len(text) <= 13500, len(text)
    assert "opinion pass (`fixing.md`)" in line_with(f"{SDD}/SKILL.md", "fleet spawn --role final-reviewer")
    assert "routing retry" in line_with(f"{SDD}/SKILL.md", "never overridden")
    assert "routing retry" in line_with(f"{SDD}/SKILL.md", "BLOCKED: log it")
    assert "routing retry --task" in read(f"{SDD}/fleet.md")


def test_retry_frees_the_sonnet_agent_first():
    """`dispatch` never offers a task that is still an agent's `current`, so the text frees it before the retry."""
    skill = line_with(f"{SDD}/SKILL.md", "BLOCKED: log it")
    assert "before commit): `pool remove ID`, `routing retry --task Tn` once" in skill
    fleet = line_with(f"{SDD}/fleet.md", "routing retry --task")
    assert "not yet committed" in fleet
    assert -1 < fleet.find("fleet stop Wn") < fleet.find("routing retry --task")


def test_pool_json_fields_are_named():
    assert "`.superlite/pool.json` (agents:" in read(f"{SDD}/SKILL.md")


def test_cleanup_commands_run_as_written():
    """`cleanup` requires --plan, and --wait polls 120 s: Bash's default limit would kill it before it reports."""
    row = line_with("skills/using-superlite/references/t3-tools.md", "sl opinion run")
    assert "sl opinion cleanup --plan P --wait" in row
    assert "timeout: 300000" in line_with(f"{SDD}/fixing.md", "opinion cleanup --wait --plan $PLAN")


def test_task_template_model_row():
    row = line_with("skills/writing-plans/task-template.md", "| `Model` |")
    for s in ("`opus` for one hard task", "failed before", "rejects `fable`", "4.2x"):
        assert s in row, s
