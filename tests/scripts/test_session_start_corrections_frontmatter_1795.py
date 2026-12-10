"""#1795: session-start skips a leading corrections.md frontmatter block, as corrections.lines does."""
import sys
from pathlib import Path

import pytest
from test_session_start_corrections import CAPTURE, HEAD, ctx, put
from test_session_start_main_checkout_1479 import repos

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))
import corrections  # noqa: E402


def rules(text):
    """The `- ` lines after the head; empty when there is no head."""
    after = text.split(HEAD, 1)[1] if HEAD in text else ""
    return [ln for ln in after.split("\n\n")[0].split("\n") if ln.startswith("- ")]


def test_frontmatter_items_skipped(tmp_path):
    put(tmp_path, "---\ntags:\n- yaml-item\n---\n- real rule\n")
    t = ctx(tmp_path)
    assert HEAD + "\n- real rule" in t and "yaml-item" not in t


def test_crlf_frontmatter_skipped(tmp_path):
    (tmp_path / "docs" / "superlite").mkdir(parents=True)
    (tmp_path / "docs" / "superlite" / "corrections.md").write_bytes(b"---\r\ntags:\r\n- yaml-item\r\n---\r\n- real rule\r\n")
    t = ctx(tmp_path)
    assert HEAD + "\n- real rule" in t and "yaml-item" not in t


def test_closing_line_trailing_blanks(tmp_path):
    put(tmp_path, "---\n- yaml\n--- \t\n- rule\n")
    assert rules(ctx(tmp_path)) == ["- rule"]


def test_unclosed_block_reads_all(tmp_path):
    put(tmp_path, "---\n- a\n- b\n")
    assert rules(ctx(tmp_path)) == ["- a", "- b"]


def test_leading_blank_line_is_no_frontmatter(tmp_path):
    put(tmp_path, "\n---\n- a\n---\n- b\n")
    assert rules(ctx(tmp_path)) == ["- a", "- b"]


def test_indented_closing_line_does_not_close(tmp_path):
    put(tmp_path, "---\n- a\n ---\n- b\n")
    assert rules(ctx(tmp_path)) == ["- a", "- b"]


def test_frontmatter_only_file_adds_no_head(tmp_path):
    put(tmp_path, "---\n- a\n---\n")
    t = ctx(tmp_path)
    assert "Project corrections" not in t and CAPTURE in t


def test_frontmatter_counts_toward_cap(tmp_path):
    put(tmp_path, "---\nnote: " + "x" * 2100 + "\n---\n- rule\n")
    t = ctx(tmp_path)
    assert "Project corrections" not in t and CAPTURE in t


def test_main_checkout_frontmatter_skipped(tmp_path):
    _, wt = repos(tmp_path)
    put(tmp_path / "main", "---\n- m-yaml\n---\n- m-rule\n")
    t = ctx(wt)
    assert "- m-rule" in t and "m-yaml" not in t


@pytest.mark.parametrize("text", [
    "---\ntags:\n- yaml-item\n---\n- real rule\n",
    "---\n- yaml\n--- \t\n- rule\n",
    "---\n- a\n- b\n",
    "\n---\n- a\n---\n- b\n",
    "---\n- a\n ---\n- b\n",
    "---\n- a\n---",
    "---\n- a\n---\n- x\n---\n- y\n",
])
def test_parity_with_python_reader(tmp_path, text):
    put(tmp_path, text)
    assert rules(ctx(tmp_path)) == ["- " + x for x in corrections.lines(tmp_path)]
