"""The review packet keeps an added line, and a -/+ pair's changed span, whole up to 2000 chars (#1248)."""
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))
import pt_review  # noqa: E402

clip = pt_review.clip_diff_lines
mark = pt_review.cut_mark
REST = " [+{n} chars; read the file for the rest]"


def test_added_line_of_560_chars_is_whole():
    ln = "+" + "w" * 559
    assert clip([ln]) == [ln]
    assert clip([ln])[0] is ln


def test_added_line_at_the_cap_is_whole():
    ln = "+" + "w" * 1999
    assert clip([ln])[0] is ln


def test_added_line_over_the_cap_keeps_2000():
    assert clip(["+" + "w" * 2000]) == ["+" + "w" * 1999 + REST.format(n=1)]


def test_removed_and_context_lines_keep_400():
    assert clip(["-" + "r" * 559]) == ["-" + "r" * 399 + REST.format(n=160)]
    assert clip([" " + "c" * 559]) == [" " + "c" * 399 + REST.format(n=160)]


def test_pair_span_of_610_is_whole():
    head, tail = "h" * 50, "t" * 50
    old = "-" + head + "A" * 300 + "OLD" + "B" * 307 + tail
    new = "+" + head + "C" * 300 + "NEW" + "D" * 307 + tail
    a, b = clip([old, new])
    assert "A" * 300 + "OLD" + "B" * 307 in a
    assert "C" * 300 + "NEW" + "D" * 307 in b
    assert "chars cut" not in a and "chars cut" not in b
    assert a.endswith(" [line of 710 chars, changed at col 51]")
    assert b.endswith(" [line of 710 chars, changed at col 51]")


def test_pair_span_over_2000_keeps_first_and_last_1000():
    head, tail = "h" * 50, "t" * 50
    old = "-" + head + "A" * 1245 + "OLD" + "B" * 1252 + tail
    new = "+" + head + "C" * 1245 + "NEW" + "D" * 1252 + tail
    a, b = clip([old, new])
    note = " [line of 2600 chars, changed at col 51; read the file for the rest]"
    assert b == "+" + head + "C" * 1000 + mark(500) + "D" * 1000 + tail + note
    assert a == "-" + head + "A" * 1000 + mark(500) + "B" * 1000 + tail + note


def test_lone_added_line_beside_a_pair():
    lines = ["-" + "o" * 500, "+" + "o" * 500 + "X", "+" + "z" * 900]
    assert clip(lines)[2] is lines[2]


def test_packet_shows_a_new_560_char_doc_line_whole(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

    def git(*a):
        subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                       check=True, capture_output=True, env=env)
    git("init", "-q")
    (tmp_path / "doc.md").write_text("# t\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "base")
    base = subprocess.run(["git", "-C", str(tmp_path), "rev-parse", "HEAD"], capture_output=True, text=True,
                          check=True, env=env).stdout.strip()
    (tmp_path / "doc.md").write_text("# t\n" + "word " * 112 + "\n", encoding="utf-8")
    sec = pt_review.source_excerpts(tmp_path, base, ["doc.md"])
    assert ("+" + "word " * 112) in sec
    assert "read the file for the rest" not in sec
