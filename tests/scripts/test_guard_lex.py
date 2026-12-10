"""guard_lex.split: command text to segments (words, redirects, heredocs, substitution bodies, subshells)."""
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import guard_lex  # noqa: E402
from guard_lex import Redirect, Segment, split  # noqa: E402


def seg(words=(), dyn=None, redirects=(), heredocs=(), bodies=(), subshell=None, sep=""):
    words = list(words)
    return Segment(words, [False] * len(words) if dyn is None else list(dyn), list(redirects), list(heredocs),
                   list(bodies), subshell, sep)


def words_of(text):
    return [s.words for s in split(text)]


def test_example_redirect_and_chain():
    assert split("cp a 'b c' > out.txt && cd src") == [
        seg(["cp", "a", "b c"], redirects=[Redirect(">", "out.txt")], sep="&&"),
        seg(["cd", "src"]),
    ]


def test_example_heredoc():
    assert split("cat <<'EOF' > f\nhi $x\nEOF\n") == [
        seg(["cat"], redirects=[Redirect("<<", "EOF"), Redirect(">", "f")], heredocs=["hi $x\n"]),
    ]


def test_example_dollar_quote_substitution_comment():
    assert split("echo $'a\\tb' x=$(rm -rf src) # c") == [
        seg(["echo", "a\tb", "x=$(rm -rf src)"], dyn=[False, False, True], bodies=["rm -rf src"]),
    ]


def test_example_attached_redirect_and_subshell():
    assert split("rm>/dev/null x; (cd y && rm z) | sh") == [
        seg(["rm", "x"], redirects=[Redirect(">", "/dev/null")], sep=";"),
        seg(subshell="cd y && rm z", sep="|"),
        seg(["sh"]),
    ]


def test_redirect_forms():
    (s,) = split("a 2>&1 >>log &>all >|clob <in <<<word 3<>rw")
    assert s.words == ["a"]
    assert [(r.op, r.target) for r in s.redirects] == [
        (">&", "1"), (">>", "log"), ("&>", "all"), (">|", "clob"), ("<", "in"), ("<<<", "word"), ("<>", "rw"),
    ]


def test_unterminated_quote_is_one_dyn_word():
    (s,) = split("rm 'src/a.py")
    assert len(s.words) == 2 and s.words[0] == "rm"
    assert "src/a.py" in s.words[1] and s.dyn == [False, True]
    (s,) = split('rm "src/a.py; touch b')
    assert len(s.words) == 2 and s.dyn[1] is True
    (s,) = split("echo $(rm src/a.py")
    assert s.dyn[-1] is True


def test_heredoc_dash_and_order():
    a, b = split("cat <<-A >x; cat <<B\n\tone\nA\ntwo\nB\n")
    assert a.heredocs == ["one\n"] and b.heredocs == ["two\n"]
    assert a.sep == ";" and b.sep == ""


def test_backslash_and_dollar_quotes():
    (s,) = split(r'''printf x\ y "a\"b" $'\x41' "$HOME/x"''')
    assert s.words == ["printf", "x y", 'a"b', "A", "$HOME/x"]
    assert s.dyn == [False, False, False, False, True]


def test_continuation_and_comments():
    assert words_of("rm \\\n  a # rm b") == [["rm", "a"]]
    assert words_of("echo a#b") == [["echo", "a#b"]]
    assert words_of("# only a comment\nrm x") == [["rm", "x"]]


def test_braces_flatten():
    assert words_of("{ cd x; rm y; }") == [["cd", "x"], ["rm", "y"]]
    assert words_of("echo {} '{' x") == [["echo", "{}", "{", "x"]]


def test_backticks_and_procsub():
    (s,) = split("a `rm b` <(rm c) >(tee d)")
    assert s.bodies == ["rm b", "rm c", "tee d"]
    assert s.words[0] == "a" and all(s.dyn[1:]) and s.redirects == []


def test_crlf():
    assert split("rm a\r\nrm b\r\n") == split("rm a\nrm b\n")
    assert [s.words for s in split("rm a\r\nrm b\r\n")] == [["rm", "a"], ["rm", "b"]]


def test_separators():
    segs = split("a && b || c ; d | e & f\ng")
    assert [s.sep for s in segs] == ["&&", "||", ";", "|", "&", "\n", ""]
    assert [s.sep for s in split("a |& b")] == ["|", ""]
    assert [s.sep for s in split("a;\n\nb &&\nc")] == [";", "&&", ""]
    assert [s.sep for s in split("a\n")] == [""]


def test_empty_and_blank():
    assert split("") == [] and split("  \n \t ") == [] and split("# x") == []


def test_single_quote_dollar_is_literal():
    (s,) = split("echo '$HOME' \"\\$HOME\" \"$HOME\" `x` $((1+2)) ${a:-b} $1 $")
    assert s.words == ["echo", "$HOME", "$HOME", "$HOME", "`x`", "$((1+2))", "${a:-b}", "$1", "$"]
    assert s.dyn == [False, False, False, True, True, True, True, True, False]


def test_nested_substitution_bodies():
    (s,) = split('echo "$(echo $(rm a))" ${x:-$(rm b)} "${y:-`rm c`}"')
    assert s.bodies == ["echo $(rm a)", "rm b", "rm c"]
    assert s.words[1] == "$(echo $(rm a))"


def test_substitution_body_hides_operators_and_quotes():
    (s,) = split("echo $(echo ')' ; rm 'a b') after")
    assert s.words == ["echo", "$(echo ')' ; rm 'a b')", "after"]
    assert s.bodies == ["echo ')' ; rm 'a b'"]


def test_unquoted_heredoc_runs_substitutions():
    (s,) = split("cat <<EOF\nhi $(rm -rf src) `rm b` \\$(no)\nEOF\n")
    assert s.bodies == ["rm -rf src", "rm b"] and len(s.heredocs) == 1
    (s,) = split("cat <<'EOF'\nhi $(rm -rf src)\nEOF\n")
    assert s.bodies == []


def test_heredoc_ends_only_on_exact_delimiter():
    a, b = split("cat <<EOF\n EOF\nEOF x\nEOF\nrm y\n")
    assert a.heredocs == [" EOF\nEOF x\n"] and a.sep == "\n"
    assert b.words == ["rm", "y"]
    (s,) = split("cat <<EOF\nabc")
    assert s.heredocs == ["abc\n"]
    (s,) = split("cat <<-E\n\t\tx\n\tE\n")
    assert s.heredocs == ["x\n"]


def test_two_heredocs_on_one_line():
    (s,) = split("cat <<A <<B\n1\nA\n2\nB\n")
    assert s.heredocs == ["1\n", "2\n"]


def test_fd_prefix_dropped_only_when_glued():
    (s,) = split("echo 2 >f a2>g '3'>h {fd}>i")
    assert s.words == ["echo", "2", "a2", "3"] and [r.target for r in s.redirects] == ["f", "g", "h", "i"]
    (s,) = split("echo 2>f")
    assert s.words == ["echo"]


def test_redirect_target_substitution_is_a_body():
    (s,) = split("echo x > $(echo f)")
    assert s.redirects == [Redirect(">", "$(echo f)")] and s.bodies == ["echo f"]


def test_subshell_forms():
    (s,) = split("(cd y; rm z) > out")
    assert s.subshell == "cd y; rm z" and s.redirects == [Redirect(">", "out")]
    a, b = split("(cat <<EOF\n)\nEOF\n); rm x")
    assert a.subshell == "cat <<EOF\n)\nEOF" and b.words == ["rm", "x"]
    assert words_of("f() { rm x; }") == [["f"], ["rm", "x"]]


def test_case_patterns_split_commands():
    assert words_of("case $x in a) rm y;; (b) rm z;; esac") == [
        ["case", "$x", "in", "a"], ["rm", "y"], [], ["rm", "z"], ["esac"],
    ]


def test_quote_escapes_in_ansi_c():
    (s,) = split(r"""echo $'\\' $'\'' $'\101\x4a\u00e4' $'\xc3\xa4' $'a\0b' $'\q'""")
    assert s.words == ["echo", "\\", "'", "AJä", "ä", "a", "\\q"]


def test_deep_nesting_does_not_raise():
    for text in ("echo " + "$(" * 3000 + "x" + ")" * 3000, "(" * 3000 + "x" + ")" * 3000):
        segs = split(text)
        assert any(s.subshell is not None or any(s.dyn) for s in segs)


def test_types_are_shared():
    assert guard_lex.Segment is Segment and guard_lex.Redirect is Redirect


def test_single_quote_in_dquoted_brace_is_literal():
    segs = split("echo \"${a:-'}\"; rm x; echo '}'")
    assert [s.words[0] for s in segs] == ["echo", "rm", "echo"]


def test_function_keyword_and_control_brace_group():
    assert [s.words for s in split("function f { rm x; }; f")] == [["function", "f"], ["rm", "x"], ["f"]]
    assert [s.words for s in split("if t; then { rm y; }; fi")] == [["if", "t"], ["then", "rm", "y"], ["fi"]]
    assert split("time { rm x; }")[0].words == ["time", "rm", "x"]


def test_deep_quote_brace_nesting_does_not_raise():
    segs = split('"${a:-' * 3000)
    assert segs and any(s.dyn and s.dyn[-1] for s in segs)


def test_brace_expansion_and_command_glob_are_dyn():
    assert split("{rm,x} y")[0].dyn == [True, False]
    assert split("x=1 /bin/r? y")[0].dyn == [False, True, False]
    assert split("ls *.py")[0].dyn == [False, False]


def test_glob_and_brace_flags_per_word_and_redirect():
    s = split("tee .superlite/{a,b} x 'q*' a{b}c > .superlite/o*")[0]
    assert s.globs == ["", "b", "", "", "b"]
    assert s.redirects[0].glob == "g"
    assert split("[ -f x ] && [[ -d y ]]")[0].globs == ["", "", "", ""]
    assert split("[ -f x ]")[0].dyn == [False, False, False, False]  # a lone `[` is the test command, no glob
    assert split("echo 'a'{b,c} \"{a,b}\" x[ab]")[0].globs == ["", "u", "", "g"]
    assert split("cat <(rm x) 2>/dev/null y*")[0].globs == ["", "", "g"]


# --- #665: per word, does an expansion sit outside double quotes? ----------------------------------------------
def test_bare_marks_expansions_outside_double_quotes():
    (s,) = split('cp "$S/x.pdf" $T/y "$A"$B \'$C\' "a b" `pwd`/z "`pwd`/q" ${D}/w "${E:-x}"')
    assert s.bare == [False, False, True, True, False, False, True, False, True, False]
    (s,) = split("echo $'a b' \\$x $(date) \"$(date)\"")
    assert s.bare == [False, False, False, True, False]


def test_redirect_bare_flag():
    (s,) = split('echo hi > "$T/x.log" 2> $U/e >> plain')
    assert [r.bare for r in s.redirects] == [False, True, False]
