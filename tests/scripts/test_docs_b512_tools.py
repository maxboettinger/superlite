"""docs/tools.md and commands/commit.md describe findings route targets, fix commits and --final-tree (#1590, #1605, #1623)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")
AUTOCOMMIT = (ROOT / "src" / "superlite" / "gitops" / "autocommit.py").read_text(encoding="utf-8")  # autocommit moved there (W2-B)


def paragraph(start):
    rows = [ln for ln in TOOLS.split("\n") if ln.startswith(start)]
    assert len(rows) == 1, start
    return rows[0]


def test_route_paragraph():
    p = paragraph("`sl findings route` (#1590)")
    assert "--claim" in p and "review-Tn" in p and "coordinator" in p


def test_fix_paragraph():
    p = paragraph("`sl commit_task Tn --fix` (#1605)")
    assert "fix(" in p and "findings.jsonl" in p and "(+N more)" in p


def test_final_tree_paragraph():
    p = paragraph("`sl autocommit apply --final-tree` (#1623)")
    assert "--no-squash" in p and "autocommit status" in p


def test_commit_command_names_final_tree():
    c = (ROOT / "commands" / "commit.md").read_text(encoding="utf-8")
    assert "--final-tree" in c and "apply leaves out of every commit" in c


def test_quoted_messages_exist():
    for m in ("--final-tree: each task committed from the final tree", "apply: --final-tree and --no-squash cannot be combined", "apply commits an earlier version of:"):
        assert m in AUTOCOMMIT


def test_commit_command_step3_carries_final_tree():
    c = (ROOT / "commands" / "commit.md").read_text(encoding="utf-8")
    step3 = c.split("3. On yes,", 1)[1]
    assert "autocommit apply --final-tree" in step3
