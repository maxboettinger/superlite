import sys
from pathlib import Path

SD = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SD))
import corrections  # noqa: E402

FM = "---\nname: corrections\ndescription: d\n---\n"
H = corrections.HEADER


def put(root, text):
    p = root / corrections.FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text.encode("utf-8"))
    return p


def test_frontmatter_examples():
    assert corrections._frontmatter("---\ntitle: C\n---\n# Corrections\n") == "---\ntitle: C\n---\n"
    assert corrections._frontmatter("---\ntags:\n- a\n---") == "---\ntags:\n- a\n---\n"
    assert corrections._frontmatter("# Corrections\n---\nx\n---\n") == ""
    assert corrections._frontmatter("") == ""
    assert corrections._frontmatter("---\nno end\n") == ""


def test_add_keeps_frontmatter(tmp_path):
    p = put(tmp_path, FM + H + "- one\n")
    assert corrections.add(tmp_path, "two", commit=False)[0] == 0
    assert p.read_text() == FM + H + "- one\n- two\n"


def test_rm_keeps_frontmatter(tmp_path):
    p = put(tmp_path, FM + H + "- one\n- two\n")
    assert corrections.remove(tmp_path, 1, commit=False)[0] == 0
    assert p.read_text() == FM + H + "- two\n"


def test_add_then_rm_with_crlf(tmp_path):
    p = put(tmp_path, (FM + H + "- one\n").replace("\n", "\r\n"))
    corrections.add(tmp_path, "two", commit=False)
    corrections.remove(tmp_path, 2, commit=False)
    assert p.read_text() == FM + H + "- one\n"


def test_yaml_list_in_frontmatter_is_no_correction(tmp_path):
    put(tmp_path, "---\ntags:\n- notes\n---\n" + H + "- one\n")
    assert corrections.lines(tmp_path) == ["one"]
    assert "notes" not in (corrections.section(tmp_path) or "")
    assert corrections.main(["--root", str(tmp_path), "list"]) == 0


def test_list_prints_one(tmp_path, capsys):
    put(tmp_path, "---\ntags:\n- notes\n---\n" + H + "- one\n")
    corrections.main(["--root", str(tmp_path), "list"])
    assert capsys.readouterr().out.strip() == "1. one"


def test_cap_counts_frontmatter(tmp_path):
    fm = "---\nx: " + "a" * (1900 - 12) + "\n---\n"
    assert len(fm) == 1900
    text = fm + H + "- one\n"
    p = put(tmp_path, text)
    code, msg = corrections.add(tmp_path, "b" * 100, commit=False)
    assert code == 2 and "byte cap" in msg
    assert p.read_text() == text


def test_no_frontmatter_unchanged_bytes(tmp_path):
    p = put(tmp_path, H + "- one\n")
    corrections.add(tmp_path, "two", commit=False)
    assert p.read_text().startswith("# Corrections\n\n")
    assert p.read_text() == H + "- one\n- two\n"


def test_rm_over_cap_refused_unchanged(tmp_path, capsys):
    fm = "---\nx: " + "a" * 1686 + "\n---\n"
    keep = "c" * (2000 - len(fm) - len("- b\n- \n"))
    text = fm + "- b\n- " + keep + "\n"
    assert len(text.encode()) == 2000
    p = put(tmp_path, text)
    before = p.read_bytes()
    assert corrections.main(["--root", str(tmp_path), "rm", "1"]) == 2
    size = len(corrections._render([keep], fm).encode())
    assert size > 2048
    assert capsys.readouterr().err.strip() == (
        f"corrections: refused: the file would pass the 2048-byte cap ({size} bytes); edit it by hand")
    assert p.read_bytes() == before


def test_frontmatter_keeps_closing_line():
    assert corrections._frontmatter("---\na: 1\n---  \nrest") == "---\na: 1\n---  \n"
    assert corrections._frontmatter("---\na: 1\n---") == "---\na: 1\n---\n"
