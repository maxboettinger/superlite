"""B427: docs/tools.md and the task template name the final-tree apply, the archive subject, the lint fixes and the task digest."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def row(name):
    rows = [ln for ln in (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines() if ln.startswith(f"| `{name}` |")]
    assert len(rows) == 1, name
    return rows[0]


def test_autocommit_row_names_final_tree_apply():
    r = row("autocommit")
    assert "each task committed from the final tree" in r
    assert "`--no-squash` keeps" in r and "checkpoints" in r


def test_finish_row_names_conventional_archive_subject():
    assert "chore(superlite): archive run" in row("finish")


def test_plan_tools_row_names_lint_fixes():
    r = row("plan_tools")
    assert "(existing)" in r and "**Coverage:** off" in r and "PRIME:" in r


def test_finish_row_says_commitlint_counts_by_presence():
    assert "or the git root has a commitlint config or a package.json `commitlint` key" in row("finish")


def test_autocommit_row_names_shared_file_and_skipped_task():
    r = row("autocommit")
    assert "a shared file goes with the first task that touched it" in r
    assert "`apply: skipped <title> (no change left)`" in r


def test_plan_tools_row_names_none_forms_both_fixes_and_missed_target_parts():
    r = row("plan_tools")
    assert "`(exists)`, `existing X` or `none (why)`" in r
    assert "the Consumes error and the `EXAMPLE:` line name" in r
    assert "`(build B + tail T min; the gantt draws the build only)`" in r


def test_task_row_names_stale_prime():
    r = row("task")
    assert "stale" in r and "current Global constraints" in r


def test_template_rows():
    text = (ROOT / "skills" / "writing-plans" / "task-template.md").read_text(encoding="utf-8")
    cp = [ln for ln in text.splitlines() if ln.startswith("| `Consumes`/`Produces` |")][0]
    assert "(existing)" in cp and "none (why)" in cp
    tk = [ln for ln in text.splitlines() if ln.startswith("| `Ticket` |")][0]
    assert "own `**Commit:**` wins over the header's" in tk
