"""#1249: a brace group's heredoc feeds only its own commands; pipes into and out of a group reach the commands they feed."""
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

from guard_judge import judge  # noqa: E402
from guard_lex import split  # noqa: E402


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", "docs", ".superlite"):
        (p / d).mkdir(parents=True)
    (p / "src" / "x.py").write_text("x = 1\n")
    return str(p)


def run(cmd, P):
    return judge(cmd, P, P, "active")


PAD = "x" * 60


def _groups(kind, size=200_000):
    out, n, i = [], 0, 0
    while n < size:
        if kind == "heredoc":
            s = f'{{ echo "{PAD}" > docs/g{i}.md; cat; }} <<EOF\nline {i}\nEOF\n'
        elif kind == "herestring":
            s = f'{{ echo "{PAD}" > docs/h{i}.md; cat; }} <<< "line {i}"\n'
        else:
            s = f'{{ for v in a; do echo "{PAD}" > docs/l{i}.md; done; }} <<EOF\nline {i}\nEOF\n'
        out.append(s)
        n += len(s)
        i += 1
    return "".join(out)


@pytest.mark.parametrize("kind", ["heredoc", "herestring", "loop"])
def test_many_heredoc_groups_judge_fast(P, kind):
    cmd = _groups(kind) + "rm src/x.py"
    t = time.process_time()
    v = run(cmd, P)
    took = time.process_time() - t
    assert v is not None and v.rel == "src/x.py", v
    assert took < 5, f"{kind}: {took:.1f} s CPU"


@pytest.mark.parametrize("cmd", [
    "sh; { :; } <<EOF\nrm src/x.py\nEOF",
    "{ sh; }; { :; } <<EOF\nrm src/x.py\nEOF",
    "sh\n{ cat; } <<EOF\nrm src/x.py\nEOF",
    "{ sh; } && { :; } <<< 'rm src/x.py'",
])
def test_group_heredoc_does_not_feed_earlier_commands(P, cmd):
    assert run(cmd, P) is None


@pytest.mark.parametrize("cmd", [
    "{ sh; echo; } <<EOF\nrm src/x.py\nEOF",
    ":; { :; sh; } <<EOF\nrm src/x.py\nEOF",
    "{ :; { sh; }; } <<EOF\nrm src/x.py\nEOF",
    "{ { :; }; sh; } <<EOF\nrm src/x.py\nEOF",
    "if true; then { sh; } <<EOF\nrm src/x.py\nEOF\nfi",
    "for v in a b; do { sh; } <<EOF\nrm src/x.py\nEOF\ndone",
    "{ sh; } <<< 'rm src/x.py'",
    "while true; do :; done; { :; sh; } <<EOF\nrm src/x.py\nEOF",
    "sh; } <<EOF\nrm src/x.py\nEOF",
])
def test_group_heredoc_feeds_its_own_commands(P, cmd):
    v = run(cmd, P)
    assert v is not None and v.rel == "src/x.py", v


@pytest.mark.parametrize("cmd", [
    '{ echo "rm src/x.py"; } | sh',
    '{ :; } | { echo "rm src/x.py"; } | sh',
    "{ cat <<'EOF'; } | sh\nrm src/x.py\nEOF",
    '{ echo "rm src/x.py"; echo ls; } |& bash',
    'echo "rm src/x.py" | { read x; sh; }',
    'echo "rm src/x.py" | { :; { sh; }; }',
])
def test_pipe_into_or_out_of_a_group_reaches_the_shell(P, cmd):
    assert run(cmd, P) is not None


def test_cat_heredoc_piped_into_a_group_is_judged(P):
    v = run("cat <<EOF | { :; sh; }\nrm src/x.py\nEOF", P)
    assert v is not None and v.rel == "src/x.py", v


@pytest.mark.parametrize("cmd", [
    "{ echo a; echo b; } | sort",
    "{ echo hi; } | tee docs/a.md",
    'echo hi | { read x; echo "$x" > docs/a.md; }',
    "{ for v in a b; do echo hi > docs/$v.md; done; } > .superlite/g.log",
    "{ echo a; } 2>&1 | grep a",
])
def test_harmless_group_pipes_pass(P, cmd):
    assert run(cmd, P) is None


def test_lexer_marks_group_bounds():
    segs = split("a; { b; c; } <<EOF\nx\nEOF\nd")
    assert [s.words for s in segs] == [["a"], ["b"], ["c"], [], ["d"]]
    assert [s.group for s in segs] == [-1, -1, -1, 1, -1]
    segs = split("{ a; } | b")
    assert [s.words for s in segs] == [["a"], [], ["b"]]
    assert segs[1].group == 0 and segs[1].sep == "|"
    segs = split("x | { a; b; }")
    assert [s.words for s in segs] == [["x"], ["a"], ["b"], []]
    assert segs[3].group == 1
    assert [s.words for s in split("{ a; }; b")] == [["a"], ["b"]]
    assert [s.words for s in split("function f { rm x; }; f")] == [["function", "f"], ["rm", "x"], ["f"]]
    segs = split("{ { a; } <<E\nE\n}")
    assert [(s.words, s.group) for s in segs] == [(["a"], -1), ([], 0)]
    assert split("b; } <<E\nE")[1].group == 0
