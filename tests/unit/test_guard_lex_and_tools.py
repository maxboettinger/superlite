"""The guard's readers, called directly: lex.split (command text to segments), files.targets (what a file command
writes), tools.targets (what git, archives, interpreter code and PowerShell write), links, causes and script helpers."""
import json
import os
import tempfile
import time
from pathlib import Path

import pytest

from superlite.guard import files, judge, lex, tools
from superlite.guard.types import Redirect, Segment


@pytest.fixture(autouse=True)
def _guard_budget(monkeypatch):
    monkeypatch.setenv("SUPERLITE_GUARD_SECONDS", "30")  # the judge's wall-clock budget under suite load (#739)


# --- guard_capture_hint_1069
SL = "SL=/u/skills/subagent-driven-development/scripts/sl; "
def test_eval_of_captured_wait_line():
    cmd = SL + "w=$(\"$SL\" run_tests --full --background 2>&1 | sed -n 's/^wait: //p'); eval \"$w\""
    assert tools.capture_hint(cmd, "eval $w: text the guard cannot resolve") == tools.RUN_TESTS_CAPTURE_HINT
def test_route_brief_through_a_second_variable():
    cmd = SL + "OUT=$($SL findings route --plan P r.json); B=$(echo \"$OUT\" | sed -n 's/.*brief=\\([^ ]*\\).*/\\1/p'); echo x >> \"$B\""
    assert tools.capture_hint(cmd, "$B") == tools.ROUTE_CAPTURE_HINT
def test_absolute_sl_path_and_braces():
    cmd = "R=$(/u/skills/subagent-driven-development/scripts/sl findings route --plan P r.json | tail -1); cat >> \"${R}\""
    assert tools.capture_hint(cmd, "${R}") == tools.ROUTE_CAPTURE_HINT
def test_backtick_capture():
    cmd = "w=`sl run_tests --full --background | grep wait:`; eval \"$w\""
    assert tools.capture_hint(cmd, "eval $w: text the guard cannot resolve") == tools.RUN_TESTS_CAPTURE_HINT
def test_for_loop_over_route_output():
    cmd = SL + "for id in $($SL findings route --plan P r.json | grep -o 'F-[^ ]*'); do echo x > .superlite/briefs/fix-$id.md; done"
    assert tools.capture_hint(cmd, ".superlite/briefs/fix-$id.md") == tools.ROUTE_CAPTURE_HINT
def test_other_sl_tool():
    cmd = "T=$(sl plan_tools packet --plan P); cat \"$T\" > x"
    assert tools.capture_hint(cmd, "$T") == tools.SL_CAPTURE_HINT.format(tool="plan_tools")
def test_not_from_sl():
    assert tools.capture_hint("B=$(awk '{print $1}' f); echo x > \"$B\"", "$B") == ""
    assert tools.capture_hint("echo x > \"$B\"", "$B") == ""
    assert tools.capture_hint("B=$(slow run_tests); echo > $B", "$B") == ""
def test_chain_depth_cap():
    cmd = "A=$(sl run_tests --full); B=$(echo $A); C=$(echo $B); D=$(echo $C); E=$(echo $D); F=$(echo $E); eval \"$F\""
    assert tools.capture_hint(cmd, "eval $F: text the guard cannot resolve") == ""
    assert tools.capture_hint(cmd, "eval $D: text the guard cannot resolve") == tools.RUN_TESTS_CAPTURE_HINT
def test_quoted_paren_in_substitution():
    cmd = "B=$(sl findings route --plan \"P (1)\" r.json | tail -1); echo x >> \"$B\""
    assert tools.capture_hint(cmd, "$B") == tools.ROUTE_CAPTURE_HINT
def test_garbage_never_raises():
    for cmd, word in (("B=$(", "$B"), ("", ""), ("B=`sl run_tests", "$B"), ("$(((", "$(")):
        assert isinstance(tools.capture_hint(cmd, word), str)
# --- guard_file_dunder_693
F = "/p/s/m.py"
def py(code, **kw):
    return tools.targets(["python3", "-c", code], **kw)
FORMS = [
    ("Path(__file__).parent / 'o.json'", "/p/s/o.json", True),
    ("Path(__file__).parent.parent / 'src' / 'a.py'", "/p/src/a.py", True),
    ("Path(__file__).resolve().parent.joinpath('o.json')", "/p/s/o.json", True),
    ("Path(__file__).with_name('o.json')", "/p/s/o.json", True),
    ("os.path.join(os.path.dirname(__file__), 'o.json')", "/p/s/o.json", False),
    ("os.path.realpath(__file__)", "/p/s/m.py", False),
    ("os.path.dirname(os.path.abspath(__file__)) + '/o.json'", "/p/s/o.json", False),
    ("pathlib.Path(__file__).parent / 'o.json'", "/p/s/o.json", True),
]
@pytest.mark.parametrize("expr,want,is_path", FORMS)
def test_file_dunder_forms(expr, want, is_path):
    head = "import os, pathlib\nfrom pathlib import Path\n"
    assert py(head + f"open({expr}, 'w')", file=F) == [want]
    if is_path:
        assert py(head + f"({expr}).write_text('x')", file=F) == [want]
def test_path_calls_on_literals():
    head = "import os\nfrom pathlib import Path\n"
    assert py(head + "open(Path('/a/b/c.py').parent / 'o.txt', 'w')") == ["/a/b/o.txt"]
    assert py(head + "open(os.path.join(os.path.dirname('/a/b/c.py'), 'o.txt'), 'w')") == ["/a/b/o.txt"]
    assert py(head + "open(os.path.normpath('/a/b/../c'), 'w')") == ["/a/c"]
    assert py(head + "open(Path('s/m.py').parent / 'o', 'w')") == ["s/o"]
@pytest.mark.parametrize("expr,want,is_path", FORMS)
def test_file_unknown_without_file(expr, want, is_path):
    head = "import os, pathlib\nfrom pathlib import Path\n"
    assert py(head + f"open({expr}, 'w')") == ["?"]
def test_file_unknown_in_node_code():
    assert tools.targets(["node", "-e", "require('fs').writeFileSync(__filename, 'x')"], file=F) == ["?"]
    assert tools.targets(["node", "-e", "require('fs').writeFileSync(__filename, 'x')"]) == ["?"]
def test_file_dunder_reassigned():
    code = "import os\n__file__ = input()\nopen(os.path.realpath(__file__), 'w')"
    assert py(code, file=F) == ["?"]
# --- guard_files
def test_files_examples():
    assert files.targets(["cp", "-r", "a", "b", "dst/"]) == ["dst/"]
    assert files.targets(["cp", "-t", "dst", "a", "b"]) == ["dst/"]
    assert files.targets(["sed", "-i", "s/a/b/", "x.py"]) == ["x.py"]
    assert files.targets(["sed", "-i", "", "s/a/b/", "x.py"]) == ["x.py"]
    assert files.targets(["sed", "s/a/b/", "x.py"]) == []
    assert files.targets(["tee", "-a", "log.txt", "docs/a.md"]) == ["log.txt", "docs/a.md"]
    assert files.targets(["dd", "if=a", "of=src/b"]) == ["src/b"]
    assert files.targets(["rm", "-rf", "--", "-x", "y"]) == ["-x", "y"]
def test_getopt_clusters():
    assert files.targets(["rm", "-rfv", "a"]) == ["a"]
    assert files.targets(["cp", "-av", "a", "b"]) == ["b"]
    assert files.targets(["mv", "-fT", "a", "b"]) == ["a", "b"]  # the source is removed, the target written
    assert files.targets(["sed", "-Ei.bak", "s/x/y/", "f"]) == ["f"]
    assert files.targets(["perl", "-pi", "-e", "s/x/y/", "f"]) == ["f"]
    assert files.targets(["perl", "-i.orig", "-pe", "1", "f"]) == ["f"]
def test_each_command():
    assert files.targets(["cp", "a", "b"]) == ["b"]
    assert files.targets(["mv", "a", "b"]) == ["a", "b"]
    assert files.targets(["mv", "-t", "d", "a", "b"]) == ["a", "b", "d/"]
    assert files.targets(["rm", "-r", "a", "b/"]) == ["a", "b/"]
    assert files.targets(["rmdir", "-p", "a/b"]) == ["a/b"]
    assert files.targets(["unlink", "a"]) == ["a"]
    assert files.targets(["shred", "-n", "3", "-u", "a"]) == ["a"]
    assert files.targets(["shred", "--iterations=3", "a"]) == ["a"]
    assert files.targets(["tee", "a"]) == ["a"]
    assert files.targets(["install", "-D", "-m", "755", "a", "b/c"]) == ["b/c"]
    assert files.targets(["install", "-t", "dst", "a", "b"]) == ["dst/"]
    assert files.targets(["install", "-d", "x", "y/z"]) == ["x", "y/z"]
    assert files.targets(["ln", "-s", "a", "b"]) == ["b"]
    assert files.targets(["ln", "-sf", "-t", "dst", "a", "b"]) == ["dst/"]
    assert files.targets(["ln", "-s", "dir/a"]) == ["a"]  # one operand: the link is created in the working directory
    assert files.targets(["touch", "a", "b"]) == ["a", "b"]
    assert files.targets(["touch", "-t", "202001010000", "a"]) == ["a"]
    assert files.targets(["touch", "-r", "ref", "a"]) == ["a"]
    assert files.targets(["dd", "of=out.bin", "bs=1M", "if=in"]) == ["out.bin"]
    assert files.targets(["truncate", "-s", "0", "f"]) == ["f"]
    assert files.targets(["rsync", "-a", "src/", "dst/"]) == ["dst/"]
    assert files.targets(["rsync", "-a", "a", "b", "dst"]) == ["dst"]
    assert files.targets(["patch", "-o", "out", "f"]) == ["out"]
    assert files.targets(["patch", "-p1", "f", "x.diff"]) == ["f"]
    assert files.targets(["patch", "f"]) == ["f"]
    assert files.targets(["patch"]) == ["?"]
    assert files.targets(["patch", "-p1", "-i", "x.diff"]) == ["?"]
    assert files.targets(["patch", "-d", "sub", "-p1", "-i", "x.diff"]) == ["?"]
    assert files.targets(["sed", "--in-place", "s/a/b/", "f"]) == ["f"]
    assert files.targets(["sed", "--in-place=.bak", "s/a/b/", "f", "g"]) == ["f", "g"]
    assert files.targets(["perl", "-i", "-pe", "1", "f", "g"]) == ["f", "g"]
    assert files.COMMANDS == frozenset({"cp", "mv", "rm", "rmdir", "unlink", "shred", "tee", "install", "ln", "touch",
                                  "dd", "truncate", "rsync", "patch", "sed", "perl"})
    for name in files.COMMANDS:  # every listed name is handled (no operand: nothing written, nothing raised)
        assert isinstance(files.targets([name]), list)
def test_long_options_with_values():
    assert files.targets(["cp", "--target-directory=d", "a"]) == ["d/"]
    assert files.targets(["cp", "--target-directory", "d", "a"]) == ["d/"]
    assert files.targets(["install", "--mode", "644", "a", "d/"]) == ["d/"]
    assert files.targets(["rsync", "-e", "ssh", "a", "d/"]) == ["d/"]
    assert files.targets(["rsync", "--exclude", "*.o", "a", "d/"]) == ["d/"]
    assert files.targets(["truncate", "--size", "0", "f"]) == ["f"]
    assert files.targets(["touch", "--date", "yesterday", "f"]) == ["f"]
    assert files.targets(["cp", "--sparse", "always", "a", "b"]) == ["b"]
    assert files.targets(["patch", "--output", "out"]) == ["out"]
    assert files.targets(["patch", "--output=out", "f"]) == ["out"]
def test_read_only_forms():
    assert files.targets(["sed", "-n", "p", "f"]) == []
    assert files.targets(["cp", "--help"]) == []
    assert files.targets(["rm"]) == []
    assert files.targets(["touch", "-r", "ref"]) == []
    assert files.targets(["cp", "a"]) == []  # missing destination
    assert files.targets(["mv", "a"]) == []
    assert files.targets(["rsync", "a"]) == []  # a listing
    assert files.targets(["rm", "--version"]) == []
    assert files.targets(["patch", "--dry-run", "f"]) == []
    assert files.targets(["patch", "--help"]) == []
    assert files.targets(["sed", "-i", "s/a/b/"]) == []  # no file
    assert files.targets(["sed", "-n", "-e", "p", "f", "g"]) == []
    assert files.targets(["perl", "-ne", "print", "f"]) == []
    assert files.targets(["perl", "script.pl", "f"]) == []
    assert files.targets(["truncate", "-s", "0"]) == []
    assert files.targets(["dd", "if=a"]) == []
    assert files.targets([]) == []
    assert files.targets(["ls", "-la"]) == []
def test_dash_and_dev_are_not_targets():
    assert files.targets(["tee", "-"]) == []
    assert files.targets(["tee", "/dev/null", "a"]) == ["a"]
    assert files.targets(["dd", "of=/dev/null"]) == []
    assert files.targets(["dd", "of=/dev/stdout", "if=x"]) == []
    assert files.targets(["cp", "a", "/dev/null"]) == []
    assert files.targets(["rm", "-f", "/dev/null"]) == []
    assert files.targets(["touch", "-"]) == []
    assert files.targets(["rm", ""]) == []
    assert files.targets(["cp", "-t", "/dev/shm", "a"]) == []
    assert files.targets(["sed", "-i", "s/a/b/", "-"]) == []
def test_command_word_forms():
    assert files.targets(["/bin/rm", "a"]) == ["a"]
    assert files.targets(["rm.exe", "a"]) == ["a"]
    assert files.targets(["/usr/bin/env"]) == []
def test_option_terminator_and_permuted_options():
    assert files.targets(["rm", "--", "-rf", "-x"]) == ["-rf", "-x"]
    assert files.targets(["rm", "a", "-f", "b"]) == ["a", "b"]  # GNU permutes options after operands
    assert files.targets(["cp", "a", "b", "-v"]) == ["b"]
    assert files.targets(["cp", "--", "-a", "-b"]) == ["-b"]
    assert files.targets(["touch", "--", "-t"]) == ["-t"]
    assert files.targets(["sed", "s/a/b/", "-i", "f"]) == ["f"]
    assert files.targets(["perl", "-pe", "1", "-i", "f"]) == ["f"]  # perl reads switches until the first file
    assert files.targets(["perl", "-i", "-pe", "1", "f", "-w"]) == ["f", "-w"]  # after it they are file names
def test_sed_script_forms_never_hide_the_file():
    for words in (["sed", "-ie", "s/a/b/", "f"], ["sed", "-i.bak", "s/a/b/", "f"], ["sed", "-i", "", "s/a/b/", "f"],
                  ["sed", "-i", "-e", "s/a/b/", "f"], ["sed", "-e", "s/a/b/", "-i", "f"],
                  ["sed", "-ie", "-e", "s/a/b/", "f"], ["sed", "-i", "-es/a/b/", "f"],
                  ["sed", "-n", "-i", "-es/a/b/p", "f"], ["sed", "-i", "--expression=s/a/b/", "f"],
                  ["sed", "--in-place", "--expression=s/a/b/", "f"], ["sed", "-i", "--file=s.sed", "f"],
                  ["sed", "-i", "--file", "s.sed", "f"], ["sed", "-i", "-f", "s.sed", "f"],
                  ["sed", "-Ei", "", "s/a/b/", "f"], ["sed", "-i", "-E", "s/a/b/", "f"],
                  ["perl", "-i", "-pes/a/b/", "f"], ["perl", "-pi", "-E", "s/a/b/", "f"],
                  ["perl", "-0pi", "-e", "s/a/b/", "f"], ["perl", "-0777", "-pi", "-e", "1", "f"],
                  ["perl", "-lpi.bak", "-e", "1", "f"], ["perl", "-Ilib", "-Mstrict", "-pi", "-e", "1", "f"],
                  ["perl", "-pi", "script.pl", "f"]):
        assert files.targets(words) == ["f"], words
    assert files.targets(["sed", "-i", "-e", "s/a/b/", "-e", "s/c/d/", "f", "g"]) == ["f", "g"]
def test_ln_single_operand_edge_forms():
    assert files.targets(["ln", "a/b/"]) == ["b"]
    assert files.targets(["ln", "-s", "/"]) == []
    assert files.targets(["ln", "-s", ".."]) == []
    assert files.targets(["ln", "-sT", "a", "b"]) == ["b"]
def test_rsync_remote_destination_is_not_local():
    assert files.targets(["rsync", "-a", "src/", "host:dst/"]) == []
    assert files.targets(["rsync", "-a", "src/", "user@host:/srv/x"]) == []
    assert files.targets(["rsync", "-a", "src/", "rsync://host/mod/"]) == []
    assert files.targets(["rsync", "-a", "src/", "host::mod"]) == []
    assert files.targets(["rsync", "-a", "host:src", "dst/"]) == ["dst/"]
    assert files.targets(["rsync", "-a", "src/", "C:/out"]) == ["C:/out"]
    assert files.targets(["rsync", "-a", "src/", "./a:b"]) == ["./a:b"]
def test_target_directory_trailing_slash_not_doubled():
    assert files.targets(["cp", "-t", "dst/", "a"]) == ["dst/"]
    assert files.targets(["cp", "-t", ".", "a"]) == ["./"]
    assert files.targets(["install", "-t", "d", "a"]) == ["d/"]
    assert files.targets(["cp", "-t"]) == []  # -t without its value
def test_module_exports():
    assert callable(files.targets)
    assert isinstance(files.COMMANDS, frozenset)
def test_review_sed_w_command_writes_file():
    assert files.targets(["sed", "-n", "w src/x", "f"]) == ["src/x"]
    assert files.targets(["sed", "s/a/b/w src/x", "f"]) == ["src/x"]
    assert files.targets(["sed", "-n", "/a/w src/x", "f"]) == ["src/x"]
    assert files.targets(["sed", "-e", "1,3w src/x", "-e", "p", "f"]) == ["src/x"]
    assert files.targets(["sed", "-n", "p;w /dev/stdout", "f"]) == []
    assert files.targets(["sed", "s/a/w b/", "f"]) == []
    assert files.targets(["sed", "1e rm x", "f"]) == ["?"]
    assert files.targets(["sed", "s/a/b/e", "f"]) == ["?"]
    assert files.targets(["sed", "-i", "w src/x", "f"]) == ["src/x", "f"]
def test_review_dev_dotdot_is_not_dev():
    assert files.targets(["tee", "/dev/../tmp/x"]) == ["/dev/../tmp/x"]
    assert files.targets(["tee", "/dev/null"]) == []
def test_review_rsync_remove_source_files_names_sources():
    assert files.targets(["rsync", "--remove-source-files", "a", "d/"]) == ["a", "d/"]
    assert files.targets(["rsync", "-a", "a", "d/"]) == ["d/"]
def test_unknown_option_word_may_be_a_writing_option_727():
    assert files.targets(["sed", "?", "s/a/b/", "src/a.py"]) == ["src/a.py"]  # ? may be -i
    assert files.targets(["sed", "$F", "s/a/b/", "src/a.py"], [False, True, False, False]) == ["src/a.py"]
    assert files.targets(["sed", "$F", "s/a/b/", "src/a.py"]) == []  # no dyn flags: a literal word
    assert files.targets(["sed", "-n", "?", "?", "src/a.py"]) == ["src/a.py"]  # one is -i, the other -e SCRIPT
    assert files.targets(["sed", "-n", "?", "src/a.py"]) == []  # read as -i, src/a.py is the script
    assert files.targets(["sed", "-n", "?", "?"]) == []
    assert files.targets(["sed", "?", "s/a/b/", "?"]) == ["?", "s/a/b/"]
    assert files.targets(["sed", "--", "?", "s/a/b/", "src/a.py"]) == []  # after --: an operand
    assert files.targets(["sed", "-e", "?", "src/a.py"]) == []  # the value of -e, not an option
    assert files.targets(["sed", "-$X", "s/a/b/", "f"], [False, True, False, False]) == ["f"]
    assert files.targets(["sed", "--expression=$S", "f"], [False, True, False]) == []
    assert files.targets(["sed", "-n", "1p", "src/$X.py"], [False, False, False, True]) == []  # literal first character
    assert files.targets(["perl", "?", "-pe", "s/a/b/", "src/a.py"]) == ["src/a.py"]
    assert files.targets(["perl", "-pe", "s/a/b/", "src/a.py", "?"]) == []  # after perl's first operand: an argument
    assert files.targets(["sed"] + ["?"] * 9 + ["f"]) == ["?"]  # over 8 unknown option words
def test_unknown_option_word_of_copy_commands_727():
    assert files.targets(["cp", "?", "src", "n.py"]) == ["n.py", "src/"]  # ? may be -t
    assert files.targets(["cp", "?", ".superlite/scratch/"]) == [".superlite/scratch/"]
    assert files.targets(["install", "?", "a", "b"]) == ["b", "a/", "a"]  # -t a, or -d
    assert files.targets(["mv", "?", "d", "f"]) == ["?", "d", "f", "d/"]
    assert files.targets(["ln", "?", "src", "x"]) == ["x", "src/"]
    assert files.targets(["rsync", "-a", "?", "src/", "/tmp/b/"]) == ["/tmp/b/", "src/"]  # may remove its sources
    assert files.targets(["rm", "?", "a"]) == ["?", "a"]
    assert files.targets(["tee", "a", "a"]) == ["a", "a"]  # no unknown word: unchanged
    assert files.link_sources(["cp", "?", "src/a.py", "l.py"]) == ["src/a.py"]  # ? may be -s
    assert files.link_sources(["cp", "?", "?", "d", "src/a.py"]) == ["?", "d", "src/a.py"]  # -s with -t
    assert files.link_sources(["ln", "?", "src", "x"]) == ["?", "src", "x"]
    assert files.link_sources(["cp", "-s", "src/a.py", "l.py"], [False] * 4) == ["src/a.py"]
# --- guard_lex
def seg(words=(), dyn=None, redirects=(), heredocs=(), bodies=(), subshell=None, sep=""):
    words = list(words)
    return lex.Segment(words, [False] * len(words) if dyn is None else list(dyn), list(redirects), list(heredocs),
                   list(bodies), subshell, sep)
def words_of(text):
    return [s.words for s in lex.split(text)]
def test_example_redirect_and_chain():
    assert lex.split("cp a 'b c' > out.txt && cd src") == [
        seg(["cp", "a", "b c"], redirects=[lex.Redirect(">", "out.txt")], sep="&&"),
        seg(["cd", "src"]),
    ]
def test_example_heredoc():
    assert lex.split("cat <<'EOF' > f\nhi $x\nEOF\n") == [
        seg(["cat"], redirects=[lex.Redirect("<<", "EOF"), lex.Redirect(">", "f")], heredocs=["hi $x\n"]),
    ]
def test_example_dollar_quote_substitution_comment():
    assert lex.split("echo $'a\\tb' x=$(rm -rf src) # c") == [
        seg(["echo", "a\tb", "x=$(rm -rf src)"], dyn=[False, False, True], bodies=["rm -rf src"]),
    ]
def test_example_attached_redirect_and_subshell():
    assert lex.split("rm>/dev/null x; (cd y && rm z) | sh") == [
        seg(["rm", "x"], redirects=[lex.Redirect(">", "/dev/null")], sep=";"),
        seg(subshell="cd y && rm z", sep="|"),
        seg(["sh"]),
    ]
def test_redirect_forms():
    (s,) = lex.split("a 2>&1 >>log &>all >|clob <in <<<word 3<>rw")
    assert s.words == ["a"]
    assert [(r.op, r.target) for r in s.redirects] == [
        (">&", "1"), (">>", "log"), ("&>", "all"), (">|", "clob"), ("<", "in"), ("<<<", "word"), ("<>", "rw"),
    ]
def test_unterminated_quote_is_one_dyn_word():
    (s,) = lex.split("rm 'src/a.py")
    assert len(s.words) == 2 and s.words[0] == "rm"
    assert "src/a.py" in s.words[1] and s.dyn == [False, True]
    (s,) = lex.split('rm "src/a.py; touch b')
    assert len(s.words) == 2 and s.dyn[1] is True
    (s,) = lex.split("echo $(rm src/a.py")
    assert s.dyn[-1] is True
def test_heredoc_dash_and_order():
    a, b = lex.split("cat <<-A >x; cat <<B\n\tone\nA\ntwo\nB\n")
    assert a.heredocs == ["one\n"] and b.heredocs == ["two\n"]
    assert a.sep == ";" and b.sep == ""
def test_backslash_and_dollar_quotes():
    (s,) = lex.split(r'''printf x\ y "a\"b" $'\x41' "$HOME/x"''')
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
    (s,) = lex.split("a `rm b` <(rm c) >(tee d)")
    assert s.bodies == ["rm b", "rm c", "tee d"]
    assert s.words[0] == "a" and all(s.dyn[1:]) and s.redirects == []
def test_crlf():
    assert lex.split("rm a\r\nrm b\r\n") == lex.split("rm a\nrm b\n")
    assert [s.words for s in lex.split("rm a\r\nrm b\r\n")] == [["rm", "a"], ["rm", "b"]]
def test_separators():
    segs = lex.split("a && b || c ; d | e & f\ng")
    assert [s.sep for s in segs] == ["&&", "||", ";", "|", "&", "\n", ""]
    assert [s.sep for s in lex.split("a |& b")] == ["|", ""]
    assert [s.sep for s in lex.split("a;\n\nb &&\nc")] == [";", "&&", ""]
    assert [s.sep for s in lex.split("a\n")] == [""]
def test_empty_and_blank():
    assert lex.split("") == [] and lex.split("  \n \t ") == [] and lex.split("# x") == []
def test_single_quote_dollar_is_literal():
    (s,) = lex.split("echo '$HOME' \"\\$HOME\" \"$HOME\" `x` $((1+2)) ${a:-b} $1 $")
    assert s.words == ["echo", "$HOME", "$HOME", "$HOME", "`x`", "$((1+2))", "${a:-b}", "$1", "$"]
    assert s.dyn == [False, False, False, True, True, True, True, True, False]
def test_nested_substitution_bodies():
    (s,) = lex.split('echo "$(echo $(rm a))" ${x:-$(rm b)} "${y:-`rm c`}"')
    assert s.bodies == ["echo $(rm a)", "rm b", "rm c"]
    assert s.words[1] == "$(echo $(rm a))"
def test_substitution_body_hides_operators_and_quotes():
    (s,) = lex.split("echo $(echo ')' ; rm 'a b') after")
    assert s.words == ["echo", "$(echo ')' ; rm 'a b')", "after"]
    assert s.bodies == ["echo ')' ; rm 'a b'"]
def test_unquoted_heredoc_runs_substitutions():
    (s,) = lex.split("cat <<EOF\nhi $(rm -rf src) `rm b` \\$(no)\nEOF\n")
    assert s.bodies == ["rm -rf src", "rm b"] and len(s.heredocs) == 1
    (s,) = lex.split("cat <<'EOF'\nhi $(rm -rf src)\nEOF\n")
    assert s.bodies == []
def test_heredoc_ends_only_on_exact_delimiter():
    a, b = lex.split("cat <<EOF\n EOF\nEOF x\nEOF\nrm y\n")
    assert a.heredocs == [" EOF\nEOF x\n"] and a.sep == "\n"
    assert b.words == ["rm", "y"]
    (s,) = lex.split("cat <<EOF\nabc")
    assert s.heredocs == ["abc\n"]
    (s,) = lex.split("cat <<-E\n\t\tx\n\tE\n")
    assert s.heredocs == ["x\n"]
def test_two_heredocs_on_one_line():
    (s,) = lex.split("cat <<A <<B\n1\nA\n2\nB\n")
    assert s.heredocs == ["1\n", "2\n"]
def test_fd_prefix_dropped_only_when_glued():
    (s,) = lex.split("echo 2 >f a2>g '3'>h {fd}>i")
    assert s.words == ["echo", "2", "a2", "3"] and [r.target for r in s.redirects] == ["f", "g", "h", "i"]
    (s,) = lex.split("echo 2>f")
    assert s.words == ["echo"]
def test_redirect_target_substitution_is_a_body():
    (s,) = lex.split("echo x > $(echo f)")
    assert s.redirects == [lex.Redirect(">", "$(echo f)")] and s.bodies == ["echo f"]
def test_subshell_forms():
    (s,) = lex.split("(cd y; rm z) > out")
    assert s.subshell == "cd y; rm z" and s.redirects == [lex.Redirect(">", "out")]
    a, b = lex.split("(cat <<EOF\n)\nEOF\n); rm x")
    assert a.subshell == "cat <<EOF\n)\nEOF" and b.words == ["rm", "x"]
    assert words_of("f() { rm x; }") == [["f"], ["rm", "x"]]
def test_case_patterns_split_commands():
    assert words_of("case $x in a) rm y;; (b) rm z;; esac") == [
        ["case", "$x", "in", "a"], ["rm", "y"], [], ["rm", "z"], ["esac"],
    ]
def test_quote_escapes_in_ansi_c():
    (s,) = lex.split(r"""echo $'\\' $'\'' $'\101\x4a\u00e4' $'\xc3\xa4' $'a\0b' $'\q'""")
    assert s.words == ["echo", "\\", "'", "AJä", "ä", "a", "\\q"]
def test_deep_nesting_does_not_raise():
    for text in ("echo " + "$(" * 3000 + "x" + ")" * 3000, "(" * 3000 + "x" + ")" * 3000):
        segs = lex.split(text)
        assert any(s.subshell is not None or any(s.dyn) for s in segs)
def test_types_are_shared():
    assert lex.Segment is Segment and lex.Redirect is Redirect  # one type shared by lex and the judge
def test_single_quote_in_dquoted_brace_is_literal():
    segs = lex.split("echo \"${a:-'}\"; rm x; echo '}'")
    assert [s.words[0] for s in segs] == ["echo", "rm", "echo"]
def test_function_keyword_and_control_brace_group():
    assert [s.words for s in lex.split("function f { rm x; }; f")] == [["function", "f"], ["rm", "x"], ["f"]]
    assert [s.words for s in lex.split("if t; then { rm y; }; fi")] == [["if", "t"], ["then", "rm", "y"], ["fi"]]
    assert lex.split("time { rm x; }")[0].words == ["time", "rm", "x"]
def test_deep_quote_brace_nesting_does_not_raise():
    segs = lex.split('"${a:-' * 3000)
    assert segs and any(s.dyn and s.dyn[-1] for s in segs)
def test_brace_expansion_and_command_glob_are_dyn():
    assert lex.split("{rm,x} y")[0].dyn == [True, False]
    assert lex.split("x=1 /bin/r? y")[0].dyn == [False, True, False]
    assert lex.split("ls *.py")[0].dyn == [False, False]
def test_glob_and_brace_flags_per_word_and_redirect():
    s = lex.split("tee .superlite/{a,b} x 'q*' a{b}c > .superlite/o*")[0]
    assert s.globs == ["", "b", "", "", "b"]
    assert s.redirects[0].glob == "g"
    assert lex.split("[ -f x ] && [[ -d y ]]")[0].globs == ["", "", "", ""]
    assert lex.split("[ -f x ]")[0].dyn == [False, False, False, False]  # a lone `[` is the test command, no glob
    assert lex.split("echo 'a'{b,c} \"{a,b}\" x[ab]")[0].globs == ["", "u", "", "g"]
    assert lex.split("cat <(rm x) 2>/dev/null y*")[0].globs == ["", "", "g"]
# --- #665: per word, does an expansion sit outside double quotes? ----------------------------------------------
def test_bare_marks_expansions_outside_double_quotes():
    (s,) = lex.split('cp "$S/x.pdf" $T/y "$A"$B \'$C\' "a b" `pwd`/z "`pwd`/q" ${D}/w "${E:-x}"')
    assert s.bare == [False, False, True, True, False, False, True, False, True, False]
    (s,) = lex.split("echo $'a b' \\$x $(date) \"$(date)\"")
    assert s.bare == [False, False, False, True, False]
def test_redirect_bare_flag():
    (s,) = lex.split('echo hi > "$T/x.log" 2> $U/e >> plain')
    assert [r.bare for r in s.redirects] == [False, True, False]
# --- guard_link_code_883
L = ".superlite/scratch/l"
@pytest.mark.parametrize("words", [
    ["python3", "-c", f"import os; os.symlink('a.sh', '{L}')"],
    ["python3", "-c", f"import os; os.link('a.sh', '{L}')"],
    ["python3", "-c", f"from os import symlink; symlink('a.sh', '{L}')"],
    ["python3", "-c", f"from pathlib import Path; Path('{L}').symlink_to('a.sh')"],
    ["python3", "-c", f"from pathlib import Path; Path('{L}').hardlink_to('a.sh')"],
    ["python3", "-c", f"from pathlib import Path; Path('a.sh').link_to('{L}')"],
    ["python3", "-c", "import shutil; shutil.copytree('.superlite/a', '.superlite/b', symlinks=True)"],
    ["python3", "-c", f"import os; os.system('ln -s a.sh {L}')"],
    ["python3", "-c", f"import subprocess; subprocess.run(['cp', '-l', 'a.sh', '{L}'])"],
    ["python3", "-c", "import subprocess; subprocess.run(['rsync', '-a', '--link-dest=../a', 'x/', 'y/'])"],
    ["node", "-e", f"require('fs').linkSync('a.sh', '{L}')"],
    ["node", "-e", f"const fs = require('fs'); fs.symlinkSync('a.sh', '{L}')"],
    ["node", "-e", f"const fs = require('fs-extra'); fs.ensureSymlinkSync('a.sh', '{L}')"],
    ["perl", "-e", f"link 'a.sh', '{L}'"],
    ["perl", "-e", f"symlink('a.sh', '{L}')"],
    ["ruby", "-e", f"File.symlink('a.sh', '{L}')"],
    ["ruby", "-e", f"require 'fileutils'; FileUtils.ln_s('a.sh', '{L}')"],
    ["php", "-r", f"symlink('a.sh', '{L}');"],
])
def test_code_that_makes_a_link_is_reported(words):
    tools.targets(words)
    assert tools.makes_link() is True
@pytest.mark.parametrize("words", [
    ["python3", "-c", f"import os; os.unlink('{L}')"],
    ["python3", "-c", f"import os; print(os.readlink('{L}'), os.path.islink('{L}'))"],
    ["python3", "-c", "print('os.symlink(a, b)')"],
    ["python3", "-c", "import shutil; shutil.copytree('.superlite/a', '.superlite/b')"],
    ["python3", "-c", "import shutil; shutil.copytree('.superlite/a', '.superlite/b', symlinks=False)"],
    ["python3", "-c", "import os; os.system('cp a.sh .superlite/scratch/b.sh')"],
    ["node", "-e", f"require('fs').unlinkSync('{L}')"],
    ["perl", "-e", f"unlink '{L}'"],
    ["ls", "-l"],
])
def test_code_without_a_link_is_not_reported(words):
    tools.targets(words)
    assert tools.makes_link() is False
def test_flag_resets_on_the_next_call():
    tools.targets(["python3", "-c", f"import os; os.symlink('a.sh', '{L}')"])
    tools.targets(["python3", "-c", "print(1)"])
    assert tools.makes_link() is False
@pytest.mark.parametrize("code,want", [
    ("from pathlib import Path; Path('src/a.py').symlink_to('/tmp/x')", "src/a.py"),
    ("from pathlib import Path; Path('src/a.py').hardlink_to('/tmp/x')", "src/a.py"),
    ("from pathlib import Path; Path('/tmp/x').link_to('src/a.py')", "src/a.py"),
    ("from pathlib import Path\np = Path('src/b.py')\np.symlink_to('/tmp/x')", "src/b.py"),
])
def test_path_link_methods_name_the_link(code, want):
    assert any(t.endswith(want) for t in tools.targets(["python3", "-c", code], text=code))
@pytest.mark.parametrize("code", [
    "import os as o\no.symlink('a.sh', 'b')",
    "from os import symlink as s\ns('a.sh', 'b')",
    "import os\nf = os.link\nf('a.sh', 'b')",
    "import os; os.system('cp -s a.sh b')",
    "import os; os.system('cp --symbolic-link a.sh b')",
])
def test_aliased_and_symbolic_copy_link_makers_are_reported(code):
    tools.targets(["python3", "-c", code])
    assert tools.makes_link() is True
@pytest.mark.parametrize("code", [
    "import os; os.system('rsync -a .superlite/a/ .superlite/b/')",
    "import os; os.system('rsync -avz .superlite/a/ .superlite/b/')",
    "import os; os.system('rsync --links .superlite/a/ .superlite/b/')",
    "import os; os.system('cp -r .superlite/a .superlite/b')",
    "import os; os.system('cp -a .superlite/a .superlite/b')",
    "import os; os.system('cp -P .superlite/a/x .superlite/b/x')",
    "import os; os.system('cp --no-dereference .superlite/a/x .superlite/b/x')",
])
def test_copies_that_keep_symlinks_in_code_are_link_makers(code):
    tools.targets(["python3", "-c", code])
    assert tools.makes_link() is True
# --- guard_rebind_stash_750
def test_walrus_joins_values():
    assert "src/a.py" in py('s = "docs/x"\n(s := "src")\nopen(s + "/a.py", "w")')
    assert "?" in py('s = "docs/x"\nif (s := input()):\n    pass\nopen(s + "/a.py", "w")')
    assert "?" in py('s = "docs/x"\nys = [y for y in range(3) if (s := input())]\nopen(s + "/a.py", "w")')
    assert "?" in py('s = "docs/x"\nprint((s := input()))\nopen(s + "/a.py", "w")')
def test_two_literal_bindings_union_and_third_unknown():
    out = py('s = "docs/x"\n(s := "src")\nopen(s + "/a.py", "w")')
    assert {"docs/x/a.py", "src/a.py"} <= set(out)
    assert "?" in py('s = "docs/x"\n(s := "src")\ns = input()\nopen(s + "/a.py", "w")')
@pytest.mark.parametrize("code", [
    'import __main__\ns = "docs/x"\n__main__.s = "src"\nopen(s + "/a.py", "w")',
    'import sys\ns = "docs/x"\nsys.modules[__name__].s = "src"\nopen(s + "/a.py", "w")',
    's = "docs/x"\nglobals()["s"] = "src"\nopen(s + "/a.py", "w")',
    'import sys\ns = "docs/x"\nsetattr(sys.modules[__name__], "s", "src")\nopen(s + "/a.py", "w")',
    's = "docs/x"\nfrom cfg import s\nopen(s + "/a.py", "w")',
    's = "docs/x"\nimport cfg as s\nopen(s + "/a.py", "w")',
])
def test_rebinding_makes_name_unknown(code):
    assert "?" in py(code)
def test_unrelated_rebinding_keeps_value():
    assert py('class C: pass\nc = C()\nc.t = "src"\ns = "docs/x"\nopen(s + "/a.py", "w")') == ["docs/x/a.py"]
def git(*words):
    return tools.targets(["git", *words], cwd=os.getcwd())
def test_stash_unknown_subcommand_is_whole_tree(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for w in (["$s"], ["-q", "$s"], ["$sub", "stash@{0}"]):
        assert git("stash", *w) == ["."]
def test_stash_message_values_pass(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for w in (["-m", "$msg"], ["--message=$m"], ["push", "-m", "$m", "--", "$f"], ["list"], []):
        assert git("stash", *w) == [], w
    assert git("stash", "pop") == ["."]
# --- guard_script_causes_1503
def pyc(code):
    ts = tools.targets(["python3", "-c", code])
    return ts, tools.unresolved()
def test_write_of_function_result_names_its_line():
    assert pyc('import os\nd = f()\nopen(os.path.join(d, "x"), "w")\n') == (["?"], 'script line 3: open(os.path.join(d, "x"), "w")')
def test_multiline_call_names_its_first_line():
    assert pyc('import os\nopen(\n    os.path.join(f(), "x"),\n    "w")\n') == (["?"], "script line 2: open(")
def test_path_call_names_its_line():
    assert pyc('import shutil\nshutil.copy("a", d)\n') == (["?"], 'script line 2: shutil.copy("a", d)')
def test_method_write_names_its_line():
    assert pyc('from pathlib import Path\n\nPath(f()).write_text("x")\n') == (["?"], 'script line 3: Path(f()).write_text("x")')
def test_js_write_names_its_line():
    ts = tools.targets(["node", "-e", 'const fs = require("fs");\n  fs.writeFileSync(p, "x");\n'])
    assert (ts, tools.unresolved()) == (["?"], 'script line 2: fs.writeFileSync(p, "x");')
def test_long_line_is_cut_at_80():
    line = 'open(os.path.join(f(), "' + "a" * 100 + '"), "w")'
    assert pyc("import os\n" + line + "\n") == (["?"], "script line 2: " + line[:80] + "...")
def test_existing_cause_wins_and_keeps_its_text():
    code = 'import subprocess, os\nsubprocess.run([os.environ["X"], "a"])\nopen(f(), "w")\n'
    assert pyc(code) == (["?"], "subprocess program is not a string literal")
def test_first_line_cause_wins():
    assert pyc('open(f(), "w")\nopen(g(), "w")\n') == (["?"], 'script line 1: open(f(), "w")')
def test_resolved_target_records_no_cause():
    ts, why = pyc('open(".superlite/scratch/a.txt", "w")\n')
    assert "?" not in ts and why == ""
@pytest.mark.parametrize("code", [
    "from guard_replay import corpus, decode\nentries, report = decode.extract(decode.read_events(paths), a, b)\n",
    "import decode\ndecode.extract(x)\n",
    "import pkg.decode as d\nd.extractall(q)\n",
    "from pkg import tools as t\nt.extract(q, 'src')\n",
])
def test_extract_on_an_imported_module_is_no_archive_call(code):
    assert pyc(code) == ([], "")
@pytest.mark.parametrize("code, want", [
    ('import zipfile\nzipfile.ZipFile(a).extractall("src")\n', ["src"]),
    ("import tarfile\nwith tarfile.open(a) as t:\n    t.extractall()\n", ["./"]),
])
def test_archive_extract_keeps_its_target(code, want):
    assert pyc(code)[0] == want
def test_archive_extract_of_unknown_folder_names_its_line():
    assert pyc("import tarfile\nt = tarfile.open(a)\nt.extractall(p)\n") == (["?"], "script line 3: t.extractall(p)")
@pytest.mark.parametrize("code", [
    "import decode\ndecode = tarfile.open(a)\ndecode.extractall(p)\n",
    "import decode\nwith tarfile.open(a) as decode:\n    decode.extractall(p)\n",
    "from x import decode\nfor decode in archives:\n    decode.extractall(p)\n",
])
def test_rebound_import_name_is_an_archive_again(code):
    assert pyc(code)[0] == ["?"]
def test_cause_line_and_excerpt_come_from_the_received_code():
    assert pyc('from os import (\n path as p,\n)\nopen(p.join(f(), "x"), "w")\n') == (["?"], 'script line 4: open(p.join(f(), "x"), "w")')
def test_cause_line_survives_a_literal_import_spanning_lines():
    code = 'import os\nx = __import__(\n "os"\n)\nopen(os.path.join(f(), "x"), "w")\n'
    assert pyc(code) == (["?"], 'script line 5: open(os.path.join(f(), "x"), "w")')
@pytest.mark.parametrize("code", [
    "import decode\ndef f(decode):\n    decode.extractall(p)\n",
    "import decode\na, decode = x\ndecode.extractall(p)\n",
    "import pkg\npkg.sub.extractall(p)\n",
    "import decode\ntry:\n    pass\nexcept E as decode:\n    decode.extractall(p)\n",
    "import decode\ng = lambda decode: decode.extractall(p)\n",
    "import decode\nclass decode:\n    pass\ndecode.extractall(p)\n",
    "import decode\nf().decode.extractall(p)\n",
    "import decode\nx[0].decode.extract(p)\n",
])
def test_shadowed_or_dotted_receiver_is_an_archive(code):
    assert pyc(code)[0] == ["?"]
def test_nested_script_line_does_not_mask_an_explicit_cause():
    code = 'import subprocess\nsubprocess.run(["python3", "-c", "open(f(), \'w\')"])\nsubprocess.run([p, "x"])\n'
    assert pyc(code) == (["?"], "subprocess program is not a string literal")
def test_earliest_script_line_wins_across_call_patterns():
    assert pyc('from pathlib import Path\nPath(f()).write_text("x")\nopen(g(), "w")\n') == (["?"], 'script line 2: Path(f()).write_text("x")')
# --- guard_script_helpers_693
def _w(tmp_path, data, name="f"):
    p = tmp_path / name
    p.write_bytes(data)
    return str(p)
def test_script_text_reads_and_limits(tmp_path):
    assert files.script_text(_w(tmp_path, b"wc -l src/a.py\n")) == ("wc -l src/a.py\n", None)
    assert files.script_text(_w(tmp_path, b"a" * 65536)) == ("a" * 65536, None)
    assert files.script_text(_w(tmp_path, b"a" * 65537)) == (None, "over 65536 characters")
    three = "€" * 30000
    assert files.script_text(_w(tmp_path, three.encode())) == (three, None)
    assert files.script_text(_w(tmp_path, b"a" * 11), limit=10) == (None, "over 10 characters")
def test_script_text_binary_and_errors(tmp_path):
    for magic in (b"\x7fELF\x02\x01", b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe",
                  b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"MZ\x90\x00"):
        assert files.script_text(_w(tmp_path, magic)) == (None, "binary")
    assert files.script_text(_w(tmp_path, b"echo a\x00b")) == (None, "binary")
    assert files.script_text(_w(tmp_path, b"\xff\xfe x")) == (None, "not UTF-8 text")
    text, why = files.script_text(str(tmp_path / "missing"))
    assert text is None and why.startswith("unreadable: ")
    text, why = files.script_text(str(tmp_path))
    assert text is None and why.startswith("unreadable: ")
    real = _w(tmp_path, b"echo hi\n", "real.sh")
    os.symlink(real, tmp_path / "link.sh")
    assert files.script_text(str(tmp_path / "link.sh")) == ("echo hi\n", None)
@pytest.mark.parametrize("text,want", [
    ("#!/bin/bash -eu\n", ("sh", "bash")),
    ("#!/bin/sh\n", ("sh", "sh")),
    ("#!/usr/bin/env zsh\n", ("sh", "zsh")),
    ("#!/usr/bin/env python3\n", ("py", "python3")),
    ("#!/usr/local/bin/python3.12\n", ("py", "python3.12")),
    ("#!/usr/bin/env -S uv run --script\nprint(1)\n", ("py", "uv")),
    ("#!/usr/bin/env node\n", ("js", "node")),
    ("#!/usr/bin/env bun\n", ("js", "bun")),
    ("#!/usr/bin/perl -w\n", ("pl", "perl")),
    ("#!/usr/bin/env ruby\n", ("rb", "ruby")),
    ("#!/usr/bin/env php\n", ("php", "php")),
    ("#!/usr/bin/env -i FOO=1 python3\n", ("py", "python3")),
    ("#!/usr/bin/env -u FOO python3\n", ("py", "python3")),
    ("#!/usr/bin/env swift\nprint(1)\n", (None, "swift")),
    ("#!\n", (None, "")),
    ("echo hi\n", ("sh", "sh")),
    ("", ("sh", "sh")),
])
def test_script_lang_cases(text, want):
    assert files.script_lang(text) == want
def _t(tmp_path, lines):
    p = tmp_path / "t.jsonl"
    p.write_text("\n".join(lines) + "\n")
    return p
def test_session_start_cases(tmp_path):
    assert files.session_start(None) is None
    assert files.session_start(str(tmp_path / "missing.jsonl")) is None
    p = _t(tmp_path, [json.dumps({"type": "user", "timestamp": "2020-11-13T02:41:07.427Z"})])
    assert files.session_start(str(p)) == pytest.approx(1605235267.427)
    p = _t(tmp_path, [json.dumps({"type": "x"}), json.dumps({"timestamp": "2020-11-13T02:41:07Z"})])
    assert files.session_start(str(p)) == pytest.approx(1605235267.0)
    p = _t(tmp_path, ["not json", json.dumps({"timestamp": "2020-11-13T04:41:07+02:00"})])
    assert files.session_start(str(p)) == pytest.approx(1605235267.0)
    p = _t(tmp_path, [json.dumps({"type": "x"})])
    if hasattr(os.stat(p), "st_birthtime"):
        assert files.session_start(str(p)) == pytest.approx(os.stat(p).st_birthtime)
    else:
        assert files.session_start(str(p)) is None
# --- guard_subprocess_names_780
def _py(code):
    return tools.targets(["python3", "-c", code], text=code)
@pytest.mark.parametrize("code", [
    "import subprocess\ncmd = ['ls', '-l']\nsubprocess.run(cmd)\n",
    "import subprocess\ncmd = ('git', 'status')\nsubprocess.run(cmd, capture_output=True)\n",
    "import subprocess\nbase = ['git', 'status']\nsubprocess.run([*base, '--short'])\n",
    "import subprocess\nbase = ['git', 'log']\nfor i in range(3):\n    subprocess.run([*base, '-1'])\n    subprocess.run(base)\n",
    "import subprocess\nsubprocess.run([*['git', 'log'], '-1'])\n",
    "import subprocess, sys\nsubprocess.run([sys.executable, '-c', 'print(1)'])\n",
    "import subprocess, sys\nsubprocess.run([sys.executable, '-V'], check=True)\n",
])
def test_readable_program_passes_like_a_literal_list(code):
    assert _py(code) == []
@pytest.mark.parametrize("code,want", [
    ("import subprocess\ncmd = ['rm', 'src/a.py']\nsubprocess.run(cmd)\n", ["src/a.py"]),
    ("import subprocess\nbase = ['cp', 'x']\nsubprocess.run([*base, 'src/a.py'])\n", ["src/a.py"]),
    ("import subprocess, sys\nsubprocess.run([sys.executable, '-c', \"open('src/a.py', 'w')\"])\n", ["src/a.py"]),
])
def test_resolved_program_is_judged_by_its_words(code, want):
    assert _py(code) == want
@pytest.mark.parametrize("code", [
    "import subprocess\ncmd = ['ls']\ncmd.append('src')\nsubprocess.run(cmd)\n",
    "import subprocess\ncmd = ['ls']\ncmd += ['x']\nsubprocess.run(cmd)\n",
    "import subprocess\ncmd = ['ls']\ncmd[0] = 'rm'\nsubprocess.run(cmd)\n",
    "import subprocess\ncmd = ['ls']\ncmd = ['rm', 'src/a.py']\nsubprocess.run(cmd)\n",
    "import subprocess\ndef f(c):\n    c.append('x')\ncmd = ['ls']\nf(cmd)\nsubprocess.run(cmd)\n",
    "import subprocess\nfor cmd in (['ls'], ['rm', 'src/a.py']):\n    subprocess.run(cmd)\n",
    "import subprocess\nwith open('x') as cmd:\n    subprocess.run(cmd)\n",
    "import subprocess\ncmd = ['ls']\nif (cmd := ['rm', 'src/a.py']):\n    subprocess.run(cmd)\n",
    "import subprocess, sys\ncmd = sys.argv[1:]\nsubprocess.run(cmd)\n",
    "import subprocess, sys\ncmd = [sys.argv[1], 'x']\nsubprocess.run(cmd)\n",
    "import subprocess\ncmd = ['ls']\nglobals()['cmd'] = ['rm', 'src/a.py']\nsubprocess.run(cmd)\n",
    "import subprocess, sys\nsubprocess.run(['git', *sys.argv[1:]])\n",
    "import subprocess, sys\nsys.executable = '/bin/sh'\nsubprocess.run([sys.executable, '-c', 'rm -rf src'])\n",
    "import subprocess\nimport os as sys\nsubprocess.run([sys.executable, '-c', 'print(1)'])\n",
    "import subprocess, sys, builtins\nbuiltins.setattr(sys, 'executable', '/bin/sh')\nsubprocess.run([sys.executable, '-c', 'rm -rf src'])\n",
    "import subprocess, builtins\ncmd = ['ls']\ngetattr(builtins, 'setattr')(__import__('sys'), 'x', 1)\nsubprocess.run(cmd)\n",
    "import subprocess, __main__\ncmd = ['ls']\n__main__.cmd[:] = ['rm', 'src/a.py']\nsubprocess.run(cmd)\n",
    "import subprocess, sys\ncmd = ['ls']\nsys.modules[__name__].cmd[:] = ['rm', 'src/a.py']\nsubprocess.run(cmd)\n",
    "import subprocess, inspect\ncmd = ['ls']\ninspect.currentframe().f_globals['cmd'][:] = ['rm', 'src/a.py']\nsubprocess.run(cmd)\n",
    "import subprocess, sys\ncmd = ['ls']\nsys.modules['x'].f_globals['cmd'][:] = ['rm']\nsubprocess.run(cmd)\n",
    "import subprocess, sys\ncmd = ['ls']\nx = sys.getattr\nsubprocess.run(cmd)\n",
    "import subprocess, sys\ncmd = ['ls']\nsys.foo.cmd[:] = ['rm', 'src/a.py']\nsubprocess.run(cmd)\n",
    "import subprocess, sys\ncmd = ['ls']\nd = {'cmd': 1}\nsubprocess.run(cmd)\n",
])
def test_unreadable_program_stays_unknown(code):
    assert "?" in _py(code)
def test_scratch_script_with_a_splat_passes(tmp_path):
    p = tmp_path / "p"
    (p / ".superlite" / "scratch").mkdir(parents=True)
    cmd = ("cat > .superlite/scratch/b.py <<'EOF'\nimport subprocess\nbase = ['git', 'status']\n"
           "subprocess.run([*base, '--short'])\nEOF\npython3 .superlite/scratch/b.py")
    assert judge.judge(cmd, str(p), str(p), "active", (str(p / ".superlite"),)) is None
@pytest.mark.parametrize("code", [
    "import subprocess, sys\nsys.__dict__['executable'] = '/bin/sh'\nsubprocess.run([sys.executable, '-c', 'rm src/a.py'])\n",
    "import subprocess, sys\nsys.__setattr__('executable', '/bin/sh')\nsubprocess.run([sys.executable, '-c', 'rm src/a.py'])\n",
])
def test_sys_executable_rewritten_through_a_dunder_stays_unknown(code):
    assert "?" in _py(code)
@pytest.mark.parametrize("code", [
    "import subprocess\ncmd = ['ls']\nmatch sys_x:\n    case [*cmd]:\n        pass\nsubprocess.run(cmd)\n",
    "import subprocess\ncmd = ['ls']\nmatch y:\n    case [1] as cmd:\n        pass\nsubprocess.run(cmd)\n",
    "import subprocess\ncmd = ['ls']\nmatch y:\n    case {'a': 1, **cmd}:\n        pass\nsubprocess.run(cmd)\n",
])
def test_match_bindings_make_a_list_name_unknown(code):
    assert "?" in _py(code)
@pytest.mark.parametrize("code", [
    "import subprocess\ndef run(c):\n    c.append('src')\ncmd = ['ls']\nrun(cmd)\nsubprocess.run(cmd)\n",
    "import subprocess\ndef run(c):\n    c.append('src')\ncmd = ['ls']\nrun(cmd)\n",
    "import subprocess\nsubprocess = obj\ncmd = ['ls']\nsubprocess.run(cmd)\n",
])
def test_unbound_subprocess_name_leaves_a_list_name_unknown(code):
    assert "?" in _py(code)
def test_shell_true_judges_the_first_word_as_shell_text():
    assert "src" in " ".join(_py("import subprocess\nsubprocess.run(['rm -rf src', 'x'], shell=True)\n"))
    assert "src" in " ".join(_py("import subprocess\ncmd = ['rm -rf src', 'x']\nsubprocess.run(cmd, shell=True)\n"))
    assert _py("import subprocess\nsubprocess.run(['ls -l', 'x'], shell=True)\n") == []
@pytest.mark.parametrize("code", [
    "import subprocess, importlib\ncmd = ['ls']\ngetattr(importlib.import_module('__ma'+'in__'), 'c'+'md')[:] = ['rm', 'src/a.py']\nsubprocess.run(cmd)\n",
    "import subprocess\ncmd = ['ls']\ngetattr(m, 'cmd')[:] = ['rm', 'src/a.py']\nsubprocess.run(cmd)\n",
    "import subprocess, sys, gc\ngc.get_referents(sys)[0]['executable'] = '/bin/sh'\nsubprocess.run([sys.executable, '-c', 'rm src/a.py'])\n",
    "import subprocess, sys, importlib\nimportlib.import_module('sys').executable = '/bin/sh'\nsubprocess.run([sys.executable, '-c', 'rm src/a.py'])\n",
    "import subprocess, sys, ctypes\nsubprocess.run([sys.executable, '-c', 'rm src/a.py'])\n",
])
def test_getattr_gc_importlib_keep_names_unknown(code):
    assert "?" in _py(code)
# --- guard_tools
def test_tools_examples():
    assert tools.targets(["git", "checkout", "--", "src/a.py"]) == ["src/a.py"]
    assert tools.targets(["git", "reset", "--hard"]) == ["."]
    assert tools.targets(["git", "status"]) == []
    assert tools.targets(["git", "-C", "sub", "restore", "x"]) == ["sub/x"]
    assert tools.targets(["python3", "-c", "open('src/a.py','w').write('x')"]) == ["src/a.py"]
    assert tools.targets(["python3", "-c", "p=input(); open(p,'w')"]) == ["?"]
    assert tools.targets(["node", "-e", "require('fs').renameSync('/tmp/s','.superlite/orchestrator.json')"]) == [
        ".superlite/orchestrator.json"
    ]
    assert tools.targets(["tar", "-xf", "/tmp/x.tar", "-C", "src"]) == ["src/"]
    assert tools.targets(["unzip", "a.zip", "-d", "out"]) == ["out/"]
def test_commands_and_names():
    assert {"git", "tar", "unzip", "node", "python3", "ruby", "php", "set-content"} <= tools.COMMANDS
    assert tools.targets(["/usr/bin/git", "reset", "--hard"]) == ["."]
    assert tools.targets(["GIT.exe", "reset", "--hard"]) == ["."]
    assert tools.targets([]) == []
    assert tools.targets(["ls", "a"]) == []
def test_review_149_items():
    # 1: node renameSync
    assert tools.targets(["node", "-e", "require('fs').renameSync('/tmp/s','.superlite/orchestrator.json')"]) == [
        ".superlite/orchestrator.json"
    ]
    # 2: move APIs imported by name
    dst = [".superlite/orchestrator.json"]
    assert tools.targets(["python3", "-c", "from shutil import move; move('/tmp/s', '.superlite/orchestrator.json')"]) == ["/tmp/s"] + dst
    assert tools.targets(["python3", "-c", "from os import replace; replace('/tmp/s', '.superlite/orchestrator.json')"]) == ["/tmp/s"] + dst
    assert tools.targets(["python3", "-c", "from shutil import copyfile; copyfile('/tmp/s', '.superlite/orchestrator.json')"]) == dst
    assert tools.targets(["python3", "-c", "x.replace('a', 'b')"]) == []
    # 6-8: a no-value option that is a prefix of a value option takes no value, the member lands in the shell's directory
    for opt in ("--xattrs", "--checkpoint", "--inc"):
        assert tools.targets(["tar", "-xf", "/tmp/x.tar", opt, "a.py", "-C", "/tmp"]) == ["a.py", "/tmp/"]
    # 9: value options missing from the table
    for opt in ("--older-than", "--older", "--older-mtime", "--older-mtime-than", "--newer-mtime-than",
                "--sparse-version", "--exclude-ignore", "--exclude-ignore-recursive", "--set-mtime-format"):
        assert tools.targets(["tar", "-x", opt, "2020-01-01", "-C", "/tmp"]) == ["/tmp/"], opt
def test_tar_reading():
    assert tools.targets(["tar", "xf", "a.tar"]) == ["./"]
    assert tools.targets(["tar", "xCf", "src", "a.tar"]) == ["src/"]
    assert tools.targets(["tar", "-xzf", "a.tgz", "--directory=out"]) == ["out/"]
    assert tools.targets(["tar", "-xf", "a.tar", "-C", "a", "-C", "b"]) == ["a/b/"]
    assert tools.targets(["tar", "-xf", "a.tar", "--strip-components", "1", "-C", "src"]) == ["src/"]
    assert tools.targets(["tar", "-xf", "a.tar", "--strip-components=1"]) == ["./"]
    assert tools.targets(["tar", "-tf", "a.tar"]) == []
    assert tools.targets(["tar", "-cf", "a.tar", "src"]) == []
    assert tools.targets(["tar", "-xOf", "a.tar"]) == []
    assert tools.targets(["tar", "-xPf", "a.tar"]) == ["?"]
    assert tools.targets(["tar", "-xf", "a.tar", "-I", "zstd", "-C", "x"]) == ["x/"]
def test_unzip():
    assert tools.targets(["unzip", "a.zip"]) == ["./"]
    assert tools.targets(["unzip", "-odout", "a.zip"]) == ["out/"]
    assert tools.targets(["unzip", "-d", "out", "a.zip"]) == ["out/"]
    assert tools.targets(["unzip", "-l", "a.zip"]) == []
    assert tools.targets(["unzip", "-p", "a.zip"]) == []
    assert tools.targets(["unzip", "-:", "a.zip"]) == ["?"]
def test_git_writers():
    assert tools.targets(["git", "checkout", "HEAD", "--", "a", "b"]) == ["a", "b"]
    assert tools.targets(["git", "restore", "a", "b"]) == ["a", "b"]
    assert tools.targets(["git", "restore", "--staged", "a"]) == []
    assert tools.targets(["git", "restore", "-S", "-W", "a"]) == ["a"]
    assert tools.targets(["git", "restore", "--source", "HEAD~1", "a"]) == ["a"]
    assert tools.targets(["git", "rm", "-r", "a"]) == ["a"]
    assert tools.targets(["git", "rm", "--cached", "a"]) == []
    assert tools.targets(["git", "mv", "a", "b"]) == ["a", "b"]
    assert tools.targets(["git", "clean", "-n"]) == []
    assert tools.targets(["git", "clean", "-f", "x"]) == ["x"]
    for words in (
        ["git", "checkout", "-f"],
        ["git", "switch", "--discard-changes", "main"],
        ["git", "switch", "-f", "main"],
        ["git", "reset", "--hard"],
        ["git", "reset", "--har", "HEAD~1"],
        ["git", "reset", "--merge"],
        ["git", "stash", "pop"],
        ["git", "stash", "apply"],
        ["git", "stash", "branch", "b"],
    ):
        assert tools.targets(words) == ["."], words
    assert tools.targets(["git", "-C", "sub", "reset", "--hard"]) == ["sub"]
    assert tools.targets(["git", "clean", "-fd"]) == ["./?"]  # any file below the directory it runs in, not the folder itself
    assert tools.targets(["git", "-C", "sub", "clean", "-f"]) == ["sub/?"]
    assert tools.targets(["git", "apply", "p.diff"]) == ["."]
    assert tools.targets(["git", "am", "p.mbox"]) == ["."]
    assert tools.targets(["git", "-C", "/tmp/o", "am", "p.mbox"]) == ["/tmp/o"]
    assert tools.targets(["git", "restore", "--pathspec-from-file=l"]) == ["?"]
    assert tools.targets(["git", "restore", ":(glob)*.py"]) == ["?"]
    assert tools.targets(["git", "-c", "alias.zz=!rm a", "zz"]) == ["a"]
    for sub in ("log", "diff", "show", "status", "branch", "fetch"):
        assert tools.targets(["git", sub]) == [], sub
    assert tools.targets(["git", "stash"]) == []
    assert tools.targets(["git", "reset", "--soft", "HEAD~1"]) == []
    assert tools.targets(["git", "checkout", "-b", "new"]) == []
    assert tools.targets(["git", "checkout", "main"]) == [] or Path("main").exists()
def test_interpreter_writers():
    py = lambda code: tools.targets(["python3", "-c", code])  # noqa: E731
    for mode in ("w", "a", "x", "r+", "wb"):
        assert py(f"open('p', '{mode}')") == ["p"], mode
    assert py("open('p', mode='w')") == ["p"]
    assert py("open('p')") == []
    assert py("open('p', 'r')") == []
    assert py("open(p, 'w')") == ["?"]
    assert py("open('p', m)") == ["p"]
    assert py("from pathlib import Path; Path('p').write_text('x')") == ["p"]
    assert py("Path('p').write_bytes(b'x')") == ["p"]
    assert py("Path('p').open('w')") == ["p"]
    assert py("Path('p').open()") == []
    assert py("Path(d).write_text('x')") == ["?"]
    assert py("(Path('a')/'b').write_text('x')") == ["a/b"]
    assert py("import shutil; shutil.copy('a', 'b')") == ["b"]
    assert py("shutil.copy2('a', 'b')") == ["b"]
    assert py("shutil.copyfile('a', 'b')") == ["b"]
    assert py("shutil.move('a', 'b')") == ["a", "b"]
    assert py("shutil.copytree('a', 'b')") == ["b"]
    assert py("import os; os.rename('a', 'b')") == ["a", "b"]
    assert py("os.replace('a', 'b')") == ["a", "b"]
    assert py("os.remove('a')") == ["a"]
    assert py("os.unlink('a')") == ["a"]
    assert py("Path('a').unlink()") == ["a"]
    assert py("Path('a').rename('b')") == ["a", "b"]
    assert py("shutil.move(a, 'b')") == ["?", "b"]
    assert py("shutil.move('a', b)") == ["a", "?"]
    assert py("print(open('f').read()); x = s.replace('a','b')") == []
    assert py("print(1)") == []
    assert tools.targets(["python3", "-Bc", "open('p','w')"]) == ["p"]
    assert tools.targets(["python3", "-copen('p','w')"]) == ["p"]
    assert tools.targets(["python3", "x.py"]) == []
    assert tools.targets(["python3.11", "-c", "os.remove('a')"]) == ["a"]
    node = lambda code: tools.targets(["node", "-e", code])  # noqa: E731
    assert node("fs.writeFileSync('p', 'x')") == ["p"]
    assert node("fs.appendFileSync('p', 'x')") == ["p"]
    assert node("fs.copyFileSync('a', 'p')") == ["p"]
    assert node("fs.rmSync('p', {recursive: true})") == ["p"]
    assert node("fs.unlinkSync('p')") == ["p"]
    assert node("require('fs').promises.writeFile('p', 'x')") == ["p"]
    assert node("fs.writeFileSync(p, 'x')") == ["?"]
    assert node("fs.writeFileSync(`${d}/x`, 'x')") == ["?"]
    assert node("console.log(fs.readFileSync('p'))") == []
    assert node("x.rename('a')") == []
    assert tools.targets(["node", "--eval=fs.rmSync('p')"]) == ["p"]
    assert tools.targets(["node", "-p", "fs.rmSync('p')"]) == ["p"]
    rb = lambda code: tools.targets(["ruby", "-e", code])  # noqa: E731
    assert rb("File.write('p', 'x')") == ["p"]
    assert rb("File.write 'p', 'x'") == ["p"]
    assert rb("File.open('p', 'w') { |f| f << 1 }") == ["p"]
    assert rb("File.open('p') { |f| f.read }") == []
    assert rb("FileUtils.cp('a', 'b')") == ["b"]
    assert rb("FileUtils.mv 'a', 'b'") == ["b"]
    assert rb("FileUtils.rm('p')") == ["p"]
    assert rb("FileUtils.rm_rf(d)") == ["?"]
    assert rb("File.write(\"#{d}/p\", 1)") == ["?"]
    assert rb("puts File.read('p')") == []
    php = lambda code: tools.targets(["php", "-r", code])  # noqa: E731
    assert php("file_put_contents('p', 'x');") == ["p"]
    assert php("file_put_contents($p, 'x');") == ["?"]
    assert php("file_put_contents(\"a$b\", 'x');") == ["?"]
    assert php("copy('a', 'b');") == ["b"]
    assert php("unlink('p');") == ["p"]
    assert php("$f = fopen('p', 'w');") == ["p"]
    assert php("$f = fopen('p', 'r');") == []
    assert php("echo file_get_contents('p');") == []
def test_powershell_cmdlets():
    cases = [
        ["Set-Content", "-Path", "a", "-Value", "x"],
        ["Set-Content", "a", "x"],
        ["Add-Content", "a", "x"],
        ["Out-File", "-FilePath", "a"],
        ["Out-File", "a"],
        ["New-Item", "a"],
        ["New-Item", "-ItemType", "File", "-Path", "a"],
        ["Remove-Item", "a"],
        ["Remove-Item", "-Recurse", "-Force", "a"],
        ["Remove-Item", "-LiteralPath:a"],
        ["Copy-Item", "x", "-Destination", "a"],
        ["Copy-Item", "-Path", "x", "-Destination", "a"],
        ["Copy-Item", "x", "a"],
        ["Move-Item", "x", "a"],
        ["Move-Item", "-Path", "x", "-Dest", "a"],
        ["sEt-cOnTeNt", "-Path", "a"],
    ]
    for words in cases:
        assert tools.targets(words) == ["a"], words
    assert tools.targets(["New-Item", "-Path", "d", "-Name", "f"]) == ["d/f"]
    assert tools.targets(["Remove-Item", "a,b"]) == ["a", "b"]
    assert tools.targets(["Set-Content", "$p", "x"]) == ["?"]
    assert tools.targets(["Get-Content", "a"]) == []
def test_other_archives():
    assert tools.targets(["7z", "x", "a.7z", "-oout"]) == ["out/"]
    assert tools.targets(["7z", "x", "a.7z"]) == ["./"]
    assert tools.targets(["7za", "e", "a.7z", "-aoa"]) == ["./"]
    assert tools.targets(["7z", "l", "a.7z"]) == []
    assert tools.targets(["cpio", "-i"]) == ["?"]
    assert tools.targets(["cpio", "-idv"]) == ["?"]
    assert tools.targets(["cpio", "--extract"]) == ["?"]
    assert tools.targets(["cpio", "-o"]) == []
    assert tools.targets(["cpio", "-t"]) == []
@pytest.mark.parametrize("cmd", sorted(tools.COMMANDS))
def test_every_command_runs_without_error(cmd):
    assert isinstance(tools.targets([cmd]), list)
    assert isinstance(tools.targets([cmd, "-x", "--", ""]), list)
def test_review_tar_aliases():
    assert tools.targets(["bsdtar", "-xf", "a.tar", "-C", "src"]) == ["src/"]
    assert tools.targets(["gtar", "-xf", "a.tar"]) == ["./"]
def test_review_rmtree_is_one_target():
    assert tools.targets(["python3", "-c", "import shutil; shutil.rmtree('/tmp/x')"]) == ["/tmp/x"]
@pytest.mark.parametrize("code,expected", [
    ("import os; os.system('rm src/a')", ["src/a"]),
    ("import os; os.system('echo x > src/a')", ["src/a"]),
    ("import os; os.system('ls; cp /tmp/x src/a')", ["src/a"]),
    ("import os; os.system('sudo -u x rm src/a')", ["src/a"]),
    ("import os; os.system('echo hi')", []),
    ("import os; os.system(cmd)", ["?"]),
    ("import subprocess; subprocess.run(['rm','src/a'])", ["src/a"]),
    ("import subprocess; subprocess.run(['bash','-c','rm src/a'], check=True)", ["src/a"]),
    ("import subprocess; subprocess.run(['ls','-l'])", []),
    ("import subprocess; subprocess.run(['rm', x])", ["?"]),
    ("import os; os.system('find . -delete')", ["?"]),
])
def test_review_python_embedded_shell(code, expected):
    assert tools.targets(["python3", "-c", code]) == expected
def test_review_other_interpreters_embedded_shell():
    assert tools.targets(["node", "-e", "require('child_process').execSync('rm src/a')"]) == ["src/a"]
    assert tools.targets(["node", "-e", "require('child_process').spawnSync('rm',['src/a'])"]) == ["src/a"]
    assert tools.targets(["node", "-e", "cp.execSync(`rm ${x}`)"]) == ["?"]
    assert tools.targets(["ruby", "-e", "system('rm','src/a')"]) == ["src/a"]
    assert tools.targets(["ruby", "-e", "`rm src/a`"]) == ["src/a"]
    assert tools.targets(["ruby", "-e", "x=%x(rm y)"]) == ["?"]
    assert tools.targets(["php", "-r", "system('rm src/a');"]) == ["src/a"]
    assert tools.targets(["php", "-r", "echo `rm src/a`;"]) == ["src/a"]
def test_review_perl_inline_code():
    assert tools.targets(["perl", "-e", "unlink 'x'"]) == ["x"]
    assert tools.targets(["perl", "-e", "unlink('a','b'); rename 'c','d'"]) == ["a", "b", "d"]
    assert tools.targets(["perl", "-e", "open(F, '>>src/a')"]) == ["src/a"]
    assert tools.targets(["perl", "-e", "open(my $fh, '>', 'src/a')"]) == ["src/a"]
    assert tools.targets(["perl", "-e", "open(my $fh, '<', 'src/a')"]) == []
    assert tools.targets(["perl", "-e", 'open(F, "> $x")']) == ["?"]
    assert tools.targets(["perl", "-e", "system('rm src/a')"]) == ["src/a"]
    assert tools.targets(["perl", "-E", "say 1"]) == []
def test_review_python_extract_and_download():
    assert tools.targets(["python3", "-c", "import zipfile; zipfile.ZipFile('a.zip').extractall('src')"]) == ["src"]
    assert tools.targets(["python3", "-c", "urllib.request.urlretrieve('http://x','src/a')"]) == ["src/a"]
    assert tools.targets(["python3", "-c", "fileinput.input('src/a', inplace=True)"]) == ["src/a"]
def test_review_git_output_files():
    assert tools.targets(["git", "diff", "--output=src/x"]) == ["src/x"]
    assert tools.targets(["git", "log", "--output", "src/x"]) == ["src/x"]
    assert tools.targets(["git", "show", "HEAD:f", "--out=src/a"]) == ["src/a"]
    assert tools.targets(["git", "format-patch", "-o", "src/p", "HEAD~1"]) == ["src/p"]
    assert tools.targets(["git", "archive", "-o", "src/a.tar", "HEAD"]) == ["src/a.tar"]
    assert tools.targets(["git", "-C", "sub", "diff", "--output=x"]) == ["sub/x"]
    assert tools.targets(["git", "diff", "--stat"]) == []
    assert tools.targets(["git", "checkout-index", "--prefix=src/", "f"]) == ["src/"]
    assert tools.targets(["git", "checkout", "--theirs", "f"]) == ["f"]
    assert tools.targets(["git", "checkout", "main"]) == []
def test_review_powershell_aliases_and_cmdexe():
    assert tools.targets(["del", "/q", "src\\a.py"]) == ["src\\a.py"]
    assert tools.targets(["rd", "/s", "/q", "src"]) == ["src"]
    assert tools.targets(["ri", "-Recurse", "src/a"]) == ["src/a"]
    assert tools.targets(["ri", "-LiteralPath", "src/a"]) == ["src/a"]
    assert tools.targets(["Remove-Item", "a", "b"]) == ["a", "b"]
    assert tools.targets(["Rename-Item", "-Path", "docs/a.md", "-NewName", "a.py"]) == ["docs/a.md", "docs/a.py"]
    assert tools.targets(["Expand-Archive", "a.zip", "-DestinationPath", "src"]) == ["src/"]
    assert tools.targets(["iwr", "http://x", "-OutFile", "src/a"]) == ["src/a"]
    assert tools.targets(["iwr", "http://x"]) == []
    assert tools.targets(["Tee-Object", "-FilePath", "src/a"]) == ["src/a"]
@pytest.mark.parametrize("code,expected", [
    ("p='docs/plans/a.md'; open(p,'w').write('x')", ["docs/plans/a.md"]),
    ("p='src/a.py'; open(p,'w')", ["src/a.py"]),
    ("p='a'\np='b'\nopen(p,'w')", ["a", "b"]),
    ("p='a'\np=input()\nopen(p,'w')", ["?"]),
    ("p='a'\np+='x'\nopen(p,'w')", ["?"]),
    ("p='a'+x\nopen(p,'w')", ["?"]),
    ("p=Path('src/a'); p.write_text('x')", ["src/a"]),
    ("p='src/a'; Path(p).write_text('x')", ["src/a"]),
    ("p=Path('src')/'a'; p.write_text('x')", ["src/a"]),
    ("m='r'; p='src/a'; open(p,m)", []),
    ("import os; p='src/a'; os.remove(p)", ["src/a"]),
])
def test_review_name_assigned_literals_python(code, expected):
    assert tools.targets(["python3", "-c", code]) == expected
def test_review_name_assigned_literals_other_languages():
    assert tools.targets(["node", "-e", "const p='x/y'; fs.writeFileSync(p,'z')"]) == ["x/y"]
    assert tools.targets(["node", "-e", "let p='x'; p=q; fs.writeFileSync(p,'z')"]) == ["?"]
    assert tools.targets(["node", "-e", "fs.writeFileSync(p,'z')"]) == ["?"]
    assert tools.targets(["ruby", "-e", "p='x'; File.write(p,'z')"]) == ["x"]
    assert tools.targets(["php", "-r", "$p='x'; file_put_contents($p,'z');"]) == ["x"]
def test_git_alias_is_judged_as_what_it_runs():
    t = lambda *w, **kw: tools.targets(["git", *w], **kw)  # noqa: E731
    assert t("-c", "alias.st=status", "st") == []
    assert t("-c", "alias.co=checkout", "co", "--", "src/a.py") == ["src/a.py"]
    assert t("-c", "alias.x=checkout -f", "x") == ["."]
    assert t("-c", "alias.x=!rm", "x", "src/a.py") == ["src/a.py"]
    assert t("-c", "alias.x=!echo hi > docs/p.md", "x", top="/p") == ["/p/docs/p.md"]  # a ! alias runs at the top
    assert t("-c", "alias.x=!echo hi > docs/p.md", "x", top="/p", cwd="/elsewhere") == ["docs/p.md"]
    assert t("-c", "alias.x=!echo hi > docs/p.md", "-C", "/elsewhere", "x", top="/p", cwd="/elsewhere") == ["/p/docs/p.md"]  # -C names the repo
    assert t("-c", "alias.a=b", "-c", "alias.b=status", "a") == ["?"]  # an alias of an alias is not followed
    assert t("-c", "alias.x=x", "x") == ["?"]
def test_git_config_the_guard_cannot_read_makes_an_unknown_subcommand_unknown():
    assert tools.targets(["git", "--config-env=alias.x=CMD", "x"]) == ["?"]
    assert tools.targets(["git", "--config-env", "alias.x=CMD", "x"]) == ["?"]
    assert tools.targets(["git", "-c", "include.path=/tmp/c", "x"]) == ["?"]
    assert tools.targets(["git", "-c", "includeIf.gitdir:/a.path=/c", "x"]) == ["?"]
    assert tools.targets(["git", "x"], text="GIT_DIR=/p/.git git x") == ["?"]
    assert tools.targets(["git", "x"], text="GIT_CONFIG_PARAMETERS=\"'alias.x=!rm a'\" git x") == ["?"]
    assert tools.targets(["git", "w"], text="git config alias.w '!rm a' && git w") == ["?"]
    assert tools.targets(["git", "--git-dir=/p/.git", "x"]) == ["?"]
    assert tools.targets(["git", "x"]) == []  # no config read from elsewhere: a plain unknown word writes nothing
    assert tools.targets(["git", "status"], text="git config user.name x && git status") == []
    assert tools.targets(["git", "config", "user.name", "x"], text="git config user.name x") == []
def test_git_work_tree_from_the_environment_and_config():
    co = ["git", "checkout", "--", "src/a.py"]
    assert tools.targets(co, env={"GIT_WORK_TREE": "/p"}) == ["/p/src/a.py"]
    assert tools.targets(co, env={"GIT_WORK_TREE": "/tmp/x"}) == ["/tmp/x/src/a.py"]
    assert tools.targets(["git", "--work-tree=/tmp/x", *co[1:]], env={"GIT_WORK_TREE": "/p"}) == ["/tmp/x/src/a.py"]
    assert tools.targets(["git", "-c", "core.worktree=/p", *co[1:]]) == ["/p/src/a.py"]
    assert tools.targets(co, env={"GIT_WORK_TREE": None}) == ["$GIT_WORK_TREE/src/a.py"]  # a variable: unknown
    assert tools.targets(co, text="export GIT_WORK_TREE=$X; git checkout -- src/a.py") == ["$GIT_WORK_TREE/src/a.py"]
    assert tools.targets(co, text="git config core.worktree /p && git checkout -- src/a.py") == ["$GIT_WORK_TREE/src/a.py"]
    assert tools.targets(["git", "-C", "$X", "checkout", "HEAD", "--", "SPEC.md"]) == ["$X/SPEC.md"]
def test_git_checkout_operand_is_a_path_when_it_exists_below_cwd(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x")
    assert tools.targets(["git", "checkout", "src/a.py"], cwd=str(tmp_path)) == ["src/a.py"]
    assert tools.targets(["git", "checkout", "a.py"], cwd=str(tmp_path / "src")) == ["a.py"]
    assert tools.targets(["git", "checkout", "main"], cwd=str(tmp_path)) == []
    assert tools.targets(["git", "-C", "src", "checkout", "a.py"], cwd=str(tmp_path)) == ["src/a.py"]
    assert tools.targets(["git", "-C", "$X", "checkout", "a.py"], cwd=str(tmp_path)) == []
def test_literal_path_compositions_name_the_path():
    py = lambda code: tools.targets(["python3", "-c", code])  # noqa: E731
    assert py("import os; open(os.path.join('/tmp/s','x'),'w')") == ["/tmp/s/x"]
    assert py("import os; open(os.path.join('/tmp/s','/p/src/a.py'),'w')") == ["/p/src/a.py"]  # an absolute part starts over
    assert py("(Path('/tmp/s') / 'x.json').write_text('x')") == ["/tmp/s/x.json"]
    assert py("(Path('/tmp/s') / 'a' / 'x').write_text('x')") == ["/tmp/s/a/x"]
    assert py("(Path('/tmp/s') / '/p/src/a.py').write_text('x')") == ["/p/src/a.py"]
    assert py("d = Path('/tmp/s')\n(d / 'x.json').write_text('x')") == ["/tmp/s/x.json"]
    assert py("d = Path('/tmp/s')\ne = d / 'a'\nopen(e / 'x', 'w')") == ["/tmp/s/a/x"]  # a name joined from literal names
    assert py("d = '/tmp/s'\nopen(f'{d}/a.py', 'w')") == ["/tmp/s/a.py"]
    assert py("Path(os.path.join('/tmp/s', 'x')).write_text('x')") == ["/tmp/s/x"]
    assert py("open(str(Path('/tmp/s') / 'x'), 'w')") == ["/tmp/s/x"]
def test_an_unknown_piece_is_a_question_mark_component_below_an_absolute_prefix():
    py = lambda code: tools.targets(["python3", "-c", code])  # noqa: E731
    assert py("open(f'/tmp/s/{x}.json','w')") == ["/tmp/s/?"]
    assert py("open(f\"/tmp/s/{1}.json\",'w')") == ["/tmp/s/?"]
    assert py("import os; open(os.path.join('/tmp/s', x),'w')") == ["/tmp/s/?"]
    assert py("(Path('/tmp/s') / x).write_text('x')") == ["/tmp/s/?"]
    assert py("open(f'/tmp/s/ab{x}','w')") == ["/tmp/s/?"]
    # a relative prefix, or an unknown first piece, may be anything: all unknown
    assert py("open(f'src/{n}.py','w')") == ["?"]
    assert py("open(f'{d}/a.py','w')") == ["?"]
    assert py("open(os.path.join(x, 'a'),'w')") == ["?"]
    assert py("p = Path('.') / sys.argv[1]\np.write_text('x')") == ["?"]
    assert py("p = 'docs/plans/' + sys.argv[1]\nopen(p, 'w')") == ["?"]  # a string `+` is not followed
    assert py("open('p', m)") == ["p"]  # an unknown mode still counts as a write
def test_a_for_loop_rebinding_a_name_yields_every_value():
    py = lambda code: tools.targets(["python3", "-c", code])  # noqa: E731
    assert py("for p in ('a','b'): open(p,'w')") == ["a", "b"]
    assert py("f = '.superlite/n.md'\nfor f in ['src/a.py']:\n    open(f,'w')") == [".superlite/n.md", "src/a.py"]
    assert py("[open(x, 'w') for x in ['a', 'b']]") == ["a", "b"]
    assert py("for p in files: open(p,'w')") == ["?"]
    assert py("for p in ('a', q): open(p,'w')") == ["?"]
    assert py("for a, b in (('x', 'y'),): open(a,'w')") == ["?"]
def test_str_replace_on_a_name_bound_to_strings_is_no_move():
    py = lambda code: tools.targets(["python3", "-c", code])  # noqa: E731
    # final review: `s = 'see X'; s.replace(...)` is str.replace; it named 'X' as a moved-onto file and blocked.
    assert py("s = 'see X'\nt = s.replace('X', '.superlite/orchestrator.json')\nopen('/tmp/o/c.md','w').write(t)") == [
        "/tmp/o/c.md"]
    assert py("s = f'{a}/x'\nu = s.replace('a', 'b')") == []
    assert py("s = os.path.join('a', b)\nu = s.replace('a', 'b')") == []
    # a Path, a for-loop name or an unknown binding keeps the move reading
    assert py("p = Path('/tmp/t')\np.replace('b')") == ["/tmp/t", "b"]
    assert py("p = 'a' / Path('q')\np.replace('b')") == ["a/q", "b"]
    assert py("s = 'a'\ns = Path(s)\ns.replace('b')") == ["a", "b"]
    assert py("for p in ('a',): p.replace('b')") == ["a", "b"]
# --- #478: Python string literals and comments are data; helper parameters take their call literals ---------------
DATA_PROG = "\n".join([
    "from pathlib import Path",
    "p = Path('docs/a.md')",
    "s = p.read_text()",
    's += """',
    "def test_x(tmp_path):",
    "    (tmp_path / '.superlite' / 'orchestrator.json').write_text('{}')",
    "    open(name, 'w').write('x')",
    "    p = something()",
    "a run (main or a lead) and subprocess.run(x)",
    '"""',
    "p.write_text(s)",
    "",
])
HELPER = "\n".join([
    "from pathlib import Path",
    "def sub(path, old, new, count=1):",
    "    p = Path(path); s = p.read_text(encoding='utf-8')",
    "    assert s.count(old) == count",
    "    p.write_text(s.replace(old, new), encoding='utf-8')",
    "sub('docs/hooks.md', 'a', 'b')",
    "sub(path='README.md', old='c', new='d', count=2)",
    "",
])
def test_write_calls_in_strings_and_comments_are_data():
    assert tools.targets(["python3", "-c", DATA_PROG]) == ["docs/a.md"]
    assert tools.targets(["python3", "-c", "# open('src/a.py', 'w')\nprint(1)  # shutil.rmtree('src')\n"]) == []
def test_fstring_fields_and_unreadable_code_stay_visible():
    assert tools.targets(["python3", "-c", "x = f\"{open('src/a.py', 'w').write('x')}\"\n"]) == ["src/a.py"]
    assert tools.targets(["python3", "-c", "s = '''open('src/a.py', 'w')\n"]) == ["src/a.py"]   # tokenize fails
@pytest.mark.parametrize("runner", [
    "exec(s)", "eval(s)", "compile(s, 'x', 'exec')", "__import__('os')", "getattr(os, 'remove')",
    "import builtins", "import runpy", "import importlib", "os.system('true')", "import pickle",
    "from os import system as sh\nsh('true')", "from os import popen as po", "from os import execv",
    "from os import (\n    spawnl,\n)", "import timeit\ntimeit.timeit(s)", "import cProfile\ncProfile.run(s)",
    "import profile\nprofile.run(s)", "import pdb\npdb.run(s)", "import doctest",
    "import asyncio\nasyncio.create_subprocess_shell(s)", "import asyncio\nasyncio.create_subprocess_exec(s)",
    "import sys\nsys.modules['builtins'].exec(s)", "x.eval(s)", "globals()['f'](s)", "vars()", "locals()",
    "import sys\nsys.modules", "k.__dict__", "f.__globals__", "object.__subclasses__()", "import operator",
    "import os as o\no.system('true')",
    "import sys\nsys.path.insert(0, '/tmp/x')", "os.chdir('/tmp/x')", "import imp", "import zipimport",
    "import pkgutil", "import site\nsite.addsitedir('/tmp/x')",
])
def test_code_that_can_run_text_keeps_strings_visible(runner):
    code = "import os\ns = \"open('src/a.py', 'w').write('x')\"\n" + runner + "\n"
    assert "src/a.py" in tools.targets(["python3", "-c", code])
@pytest.mark.parametrize("other", ["r = re.compile('x')", "v = ast.literal_eval('1')", "print(code)"])
def test_lookalike_names_are_no_runners(other):
    code = "import re, ast\ns = \"open('src/a.py', 'w').write('x')\"\n" + other + "\n"
    assert tools.targets(["python3", "-c", code]) == []
def test_helper_parameter_takes_the_literals_of_its_calls():
    assert sorted(tools.targets(["python3", "-c", HELPER])) == ["README.md", "docs/hooks.md"]
    gate = HELPER + "sub('.superlite/orchestrator.json', 'x', 'y')\n"
    assert ".superlite/orchestrator.json" in tools.targets(["python3", "-c", gate])
@pytest.mark.parametrize("extra", [
    "import sys\nsub(sys.argv[1], 'e', 'f')\n",
    "f = sub\n",
    "sub(*['docs/x.md', 'a', 'b'])\n",
])
def test_helper_parameter_with_an_unreadable_use_stays_unknown(extra):
    assert "?" in tools.targets(["python3", "-c", HELPER + extra])
@pytest.mark.parametrize("code", [
    "from pathlib import Path\ndef main():\n    def w(path):\n        Path(path).write_text('x')\n    w('docs/a.md')\nmain()\n",
    "from pathlib import Path\ndef w(path, *rest):\n    Path(path).write_text('x')\nw('docs/a.md')\n",
    "from pathlib import Path\nclass K:\n    def w(self, path):\n        Path(path).write_text('x')\nK().w('docs/a.md')\n",
    "from pathlib import Path\ndef w(path):\n    Path(path).write_text('x')\nw('docs/a.md')\ndef broken(:\n",
    "from pathlib import Path\n@deco\ndef w(path):\n    Path(path).write_text('x')\nw('docs/a.md')\n",
])
def test_only_plain_module_level_helpers_are_bound(code):
    assert tools.targets(["python3", "-c", code]) == ["?"]
def test_issue_478_programs_pass_while_idle(tmp_path):
    P = str(tmp_path.resolve())
    (tmp_path / ".superlite").mkdir()
    sd = (P + "/.superlite",)
    gate = "(tmp_path / '.superlite' / 'orchestrator.json').write_text('{}')"
    cmd = ("cat > tests/test_x.py <<'EOF'\ndef test_a(tmp_path):\n    " + gate + "\nEOF\n"
           "python3 - <<'EOF'\nfrom pathlib import Path\np = Path('tests/test_y.py')\ns = p.read_text()\n"
           "s += '''\ndef test_b(tmp_path):\n    " + gate + "\n'''\np.write_text(s)\nEOF")
    assert judge.judge(cmd, P, P, "idle", sd) is None
    doc = "'the gate file .superlite/orchestrator.json, a run (main or a lead)'"
    cmd2 = "python3 - <<'EOF'\n" + HELPER + "sub('docs/hooks.md', 'x', " + doc + ")\nEOF"
    assert judge.judge(cmd2, P, P, "idle", sd) is None
    unknown = ("python3 - <<'EOF'\nimport os\nname = 'orchestrator.json'\n"
               "open(os.path.join(os.environ['D'], name), 'w')\nEOF")
    v = judge.judge(unknown, P, P, "idle", sd)
    assert v is not None and v.kind == "protected"
# --- #458: tempfile's temp root ----------------------------------------------------------------------------------
@pytest.fixture
def troot(monkeypatch, tmp_path):
    r = tmp_path / "troot"
    r.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(r))
    return str(r)
def test_temp_root_reads_the_command_text(troot):
    assert tools.temp_root("python3 x.py") == troot
    assert tools.temp_root("cp a $TMPDIR/b; ls ${TMPDIR} $TMP") == troot
    for text in ("TMPDIR=/p python3 x.py", "export TEMP=/p", "unset TMP", "tempfile.tempdir = '/p'",
                 "os.environ['TMPDIR'] = '/p'", "echo ${TMPDIR:-/p}", None):
        assert tools.temp_root(text) is None, text
def test_mkdtemp_and_gettempdir_name_the_temp_root(troot):
    assert _py("import tempfile, os\nd = tempfile.mkdtemp()\nopen(os.path.join(d, 'a.txt'), 'w').write('x')\n") == [
        troot + "/?/a.txt"]
    assert _py("import tempfile\nfrom pathlib import Path\n"
               "(Path(tempfile.mkdtemp(prefix='sl-', suffix='.d')) / 'a.txt').write_text('x')\n") == [troot + "/?/a.txt"]
    assert _py("import tempfile, os\nopen(os.path.join(tempfile.gettempdir(), 'sl-a.json'), 'w')\n") == [
        troot + "/sl-a.json"]
    assert _py("import tempfile\nopen(tempfile.gettempdir() + '/a', 'w')\n") == [troot + "/a"]
@pytest.mark.parametrize("code", [
    "import tempfile, os\nd = tempfile.mkdtemp(dir='src')\nopen(os.path.join(d, 'a'), 'w')\n",
    "import tempfile, os\nd = tempfile.mkdtemp('', '', 'src')\nopen(os.path.join(d, 'a'), 'w')\n",
    "import tempfile, os\nd = tempfile.mkdtemp(prefix='../x')\nopen(os.path.join(d, 'a'), 'w')\n",
    "import tempfile, os\nd = tempfile.mkdtemp(prefix=p)\nopen(os.path.join(d, 'a'), 'w')\n",
    "import tempfile, os\ntempfile.tempdir = 'src'\nopen(os.path.join(tempfile.gettempdir(), 'a'), 'w')\n",
    "import tempfile, os\nos.environ['TMPDIR'] = 'src'\nd = tempfile.mkdtemp()\nopen(os.path.join(d, 'a'), 'w')\n",
    "from tempfile import mkdtemp\nimport os\nopen(os.path.join(mkdtemp(), 'a'), 'w')\n",
    "import tempfile\nopen(tempfile.gettempdir('x') + '/a', 'w')\n",
])
def test_temp_folders_the_guard_cannot_place_stay_unknown(troot, code):
    assert _py(code) == ["?"]
def test_without_the_command_text_the_temp_root_is_unknown(troot):
    assert tools.targets(["python3", "-c", "import tempfile\nopen(tempfile.gettempdir() + '/a', 'w')\n"]) == ["?"]
BIG_HELPER = "from pathlib import Path\ndef sub(path, old, new):\n    Path(path).write_text(old + new)\n"
@pytest.mark.parametrize("extra", [
    "exec(\"sub('src/a.py', 'a', 'b')\")\n",
    "globals()['sub']('src/a.py', 'a', 'b')\n",
    "import sys\ngetattr(sys.modules[__name__], 'sub')('src/a.py', 'a', 'b')\n",
    "vars()['sub']('src/a.py', 'a', 'b')\n",
    "locals()['sub']('src/a.py', 'a', 'b')\n",
    "import sys\nsys.modules['__main__'].sub('src/a.py', 'a', 'b')\n",
    "sub.__dict__\nexec('x')\n",
])
def test_helper_parameter_stays_unknown_when_the_code_can_reach_the_helper_indirectly(extra):
    assert "?" in tools.targets(["python3", "-c", BIG_HELPER + "sub('docs/a.md', 'a', 'b')\n" + extra])
def test_a_large_program_with_many_helpers_and_calls_stays_fast():
    defs = "".join(f"def h{i}(path, a):\n    Path(path).write_text(a)\n" for i in range(200))
    calls = "".join(f"h{i % 200}('docs/f{i % 20}.md', x{i} + 'y')\n" for i in range(2000))
    code = "from pathlib import Path\n" + defs + calls
    t = time.monotonic()
    out = tools.targets(["python3", "-c", code])
    assert time.monotonic() - t < 2.0
    assert "docs/f0.md" in out and "docs/f19.md" in out
# --- #665: git config named only in a read-only command's words; why a git target is unknown ------------------
def test_git_config_in_a_grep_argument_is_data():
    for t in ("git lfs env 2>&1 | grep -i -e A -e B -e 'git config filter'", 'git lfs env | grep -e "git config filter"',
              "echo 'git config x y'; git lfs env", "printf '%s' GIT_DIR=/x; git lfs env"):
        assert tools.targets(["git", "lfs", "env"], text=t) == [], t
def test_git_config_that_runs_keeps_alias_unknown():
    for t in ("git config alias.lfs '!rm -rf src'; git lfs env", "bash -c 'git config alias.lfs x'; git lfs env",
              "echo $(git config --get alias.lfs); git lfs env", "git -c x=y config filter.a b && git lfs env",
              "GIT_DIR=/x git lfs env", "cat <<EOF | sh\ngit config alias.lfs x\nEOF\ngit lfs env"):
        assert tools.targets(["git", "lfs", "env"], text=t) == ["?"], t
def test_why_names_the_token():
    w = ["git", "lfs", "env"]
    assert tools.why(w, text="git config alias.lfs x; git lfs env") == \
        "lfs: no git command, read as an alias while the command names git config"
    assert tools.why(w, text="GIT_DIR=/x git lfs env") == "lfs: no git command, read as an alias while the command names GIT_DIR"
    assert tools.why(["git", "-c", "include.path=x", "lfs"]) == \
        "lfs: no git command, read as an alias while the command names -c include."
    assert tools.why(w, text="git lfs env | grep -e 'git config filter'") == ""
    assert tools.why(["git", "add", "--pathspec-from-file=f"]) == "--pathspec-from-file"
    assert tools.why(["python3", "-c", "open(input(), 'w')"]) == ""
def test_rg_pre_runs_its_command_so_git_config_stays_live():
    for t in ("rg --pre 'git config alias.lfs x' foo; git lfs env", "rg --pre='git config alias.lfs x' foo; git lfs env",
              "rg --hostname-bin 'git config alias.lfs x' foo; git lfs env"):
        assert tools.targets(["git", "lfs", "env"], text=t) == ["?"], t
    assert tools.targets(["git", "lfs", "env"], text="rg -e 'git config x' foo; git lfs env") == []
def test_deeply_nested_substitutions_are_capped_and_stay_fast():
    deep = "git lfs env; " + "$(" * 400 + "git config alias.lfs x" + ")" * 400
    t0 = time.monotonic()
    assert tools.targets(["git", "lfs", "env"], text=deep) == ["?"]  # the raw body past the cap still names git config
    assert time.monotonic() - t0 < 1.5
    calm = "git lfs env; " + "$(" * 400 + "echo " + ")" * 400
    t0 = time.monotonic()
    assert isinstance(tools.targets(["git", "lfs", "env"], text=calm), list)  # no RecursionError
    assert time.monotonic() - t0 < 1.5
def test_read_only_command_words_stay_live_where_their_output_is_consumed():
    f = ["git", "f"]
    for t in ("eval \"$(echo git config alias.f '!rm -rf src')\"; git f",
              "eval \"`echo git config alias.f '!rm -rf src'`\"; git f",
              "echo git config alias.f x | sh; git f"):
        assert tools.targets(f, text=t) != [], t
    assert tools.targets(["git", "lfs", "env"], text='git lfs env | grep "git config filter"') == []
@pytest.mark.parametrize("code, want", [
    ("import os; src = input(); os.rename(src, 'out.txt')", {"?", "out.txt"}),
    ("import shutil; shutil.move(a, 'b')", {"?", "b"}),
    ("import os; os.replace(p, 'b')", {"?", "b"}),
    ("import os, tempfile; fd, p = tempfile.mkstemp(); p = input(); os.replace(p, 'b')", {"?", "b"}),
    ("from pathlib import Path; p = Path('src/a.py'); p.rename('/tmp/x')", {"src/a.py", "/tmp/x"}),
    ("from pathlib import Path; p = Path('src/a.py'); p.replace('/tmp/x')", {"src/a.py", "/tmp/x"}),
    ("from pathlib import Path; q = Path(input()); q.rename('/tmp/x')", {"?", "/tmp/x"}),
])
def test_rename_sources_1276(code, want):
    assert set(tools.targets(["python3", "-c", code])) == want
@pytest.mark.parametrize("code", [
    "import os, tempfile; fd, p = tempfile.mkstemp(dir='.superlite/scratch'); os.write(fd, b'x'); os.close(fd); os.replace(p, '.superlite/scratch/out.json')",
    "import os, tempfile; p = tempfile.mkstemp()[1]; os.rename(p, '.superlite/scratch/o')",
    "from tempfile import mkstemp; import os; fd, tmp = mkstemp(); os.replace(tmp, '.superlite/scratch/o')",
    "import os, tempfile\nwith tempfile.NamedTemporaryFile('w', delete=False, dir='.superlite/scratch') as f:\n    f.write('x')\nos.replace(f.name, '.superlite/scratch/out.json')",
    "import os, tempfile; f = tempfile.NamedTemporaryFile(delete=False); f.close(); os.replace(f.name, '.superlite/scratch/o')",
    "import shutil, tempfile; fd, p = tempfile.mkstemp(); shutil.move(p, '.superlite/scratch/o')",
    "import tempfile; from pathlib import Path; fd, p = tempfile.mkstemp(); Path(p).replace('.superlite/scratch/o')",
])
def test_tempfile_rename_source_is_left_out_1276(code):
    assert "?" not in tools.targets(["python3", "-c", code])
@pytest.mark.parametrize("code", [
    "def f(p): os.rename(p, 'o')\nfd, p = tempfile.mkstemp()\nf(sys.argv[1])",
    "fd, p = tempfile.mkstemp(); g = lambda p: os.rename(p, 'o'); g(sys.argv[1])",
    "fd, p = tempfile.mkstemp(); [p] = sys.argv[1:]; os.rename(p, 'o')",
    "fd, p = tempfile.mkstemp(); (p, q) = sys.argv[1:]; os.rename(p, 'o')",
    "fd, p = tempfile.mkstemp(); p, *q = sys.argv[1:]; os.rename(p, 'o')",
    "fd, p = tempfile.mkstemp(); p: str = sys.argv[1]; os.rename(p, 'o')",
    "fd, p = tempfile.mkstemp(); from cfg import p; os.rename(p, 'o')",
    "p = tempfile.mktemp() and sys.argv[1]; os.rename(p, 'o')",
    "p = tempfile.mkstemp()[1] or sys.argv[1]; os.rename(p, 'o')",
    "f = tempfile.NamedTemporaryFile(); f.name = sys.argv[1]; os.rename(f.name, 'o')",
    "def mkstemp(): return ('', sys.argv[1])\nfd, p = mkstemp(); os.rename(p, 'o')",
    "from cfg import mkstemp; fd, p = mkstemp(); os.rename(p, 'o')",
    "from cfg import mktemp; p = mktemp(); os.rename(p, 'o')",
    "from cfg import NamedTemporaryFile; f = NamedTemporaryFile(); os.rename(f.name, 'o')",
    "from cfg import tempfile; fd, p = tempfile.mkstemp(); os.rename(p, 'o')",
    "def tempfile(): pass\nfd, p = tempfile.mkstemp(); os.rename(p, 'o')",
])
def test_a_rebound_tempfile_name_is_not_exempt_1276(code):
    assert set(tools.targets(["python3", "-c", "import os, sys, tempfile\n" + code])) == {"?", "o"}
def test_many_renames_are_judged_in_linear_time_1276():
    code = "from pathlib import Path\n" + "".join(f"q{i} = Path(input())\nq{i}.rename('o')\nos.rename(v{i}, 'o')\n" for i in range(1500))
    start = time.monotonic()
    assert set(tools.targets(["python3", "-c", code])) == {"?", "o"}
    assert time.monotonic() - start < 8
# --- guard_tools_dyn_705
HEAD = "import os, subprocess, sys\np = input()\n"
def pyd(code):
    return tools.targets(["python3", "-c", HEAD + code])
@pytest.mark.parametrize("code", [
    'subprocess.run(["git", "show", f"HEAD:{p}"])',
    'subprocess.run(["git", "show", "HEAD:" + p])',
    'subprocess.check_output(["wc", "-c", str(p)])',
    'subprocess.run(["git", "show", p], capture_output=True, text=True)',
    'subprocess.Popen(["git", "log", "--format=%H", f"{p}..HEAD"])',
    'subprocess.run(["git", "show", d["k]"]])',
    'subprocess.run(["bash", p], input="{}")',
    'subprocess.run(["python3", p])',
    'subprocess.run(["python3", "-c", "print(1)", p])',
    'subprocess.run(["timeout", p, "git", "status"])',
    'subprocess.run(\n    ["git", "diff", "--stat", p],\n    check=True,\n)',
    'HOOK = "hooks/x"\nsubprocess.run([HOOK, "--flag"])',
])
def test_dynamic_argument_judged_by_program(code):
    assert pyd(code) == []
    assert tools.unresolved() == ""
@pytest.mark.parametrize("code,why", [
    ('subprocess.run([p, "x"])', "subprocess program is not a string literal"),
    ('subprocess.run(p, shell=True)', "subprocess program is not a string literal"),
    ('subprocess.run(f"git show {p}", shell=True)', "subprocess program is not a string literal"),
    ('os.system("git show " + p)', "subprocess program is not a string literal"),
    ('from subprocess import run\nrun(p)', "subprocess program is not a string literal"),
    ('subprocess.run(["cp", "a", p])', "subprocess argument 3 is not a string literal"),
    ('subprocess.run(["rm", f"src/{p}"])', "subprocess argument 2 is not a string literal"),
    ('subprocess.run(["python3", "-c", p])', "subprocess argument 3 is not a string literal"),
    ('subprocess.run(["bash", "-c", p])', "subprocess argument 3 is not a string literal"),
    ('subprocess.run(["bash", p, "x"])', "subprocess argument 2 is not a string literal"),
    ('subprocess.run(["node", p, "-e", "1"])', "subprocess argument 2 is not a string literal"),
    ('subprocess.run(["bash", *sys.argv[1:]])', "subprocess argument 2 is not a string literal"),
    ('subprocess.run(["git", "show"] + sys.argv[1:])', "subprocess argument 3 is not a string literal"),
    ('subprocess.run(["env", p, "x"])', "subprocess argument 2 is not a string literal"),
    ('subprocess.run(["find", p, "-name", "x"])', "subprocess argument 2 is not a string literal"),
])
def test_unknown_names_the_cause(code, why):
    assert pyd(code) == ["?"]
    assert tools.unresolved() == why
@pytest.mark.parametrize("argv,shell", [
    ('["git", "checkout", f"{p}"]', 'git checkout "$x"'),
    ('["git", "show", f"{p}:a"]', 'git show "$x"'),
    ('["rm", p]', 'rm "$x"'),
    ('["cp", "a", p]', 'cp a "$x"'),
])
def test_same_targets_as_shell_word(argv, shell):
    assert pyd(f"subprocess.run({argv})") == pyd(f"os.system({shell!r})")
@pytest.mark.parametrize("shell", ['env "$P" x', 'bash "$o" "$c"', 'python3 -c "$X"', 'find . "$o"', 'perl "$o" "$c"'])
def test_shell_word_that_may_run_text_is_unknown(shell):
    assert pyd(f"os.system({shell!r})") == ["?"]
@pytest.mark.parametrize("shell", ['nohup ./run.sh "$a"', 'timeout 5 git show "$r"', 'bash -c "echo hi"'])
def test_shell_word_as_operand_still_passes(shell):
    assert pyd(f"os.system({shell!r})") == []
def test_reason_is_per_call():
    assert pyd('subprocess.run([p, "x"])') == ["?"]
    assert tools.targets(["python3", "-c", "import sys\nopen(sys.stdin.readline() + '.md', 'w')"]) == ["?"]
    assert tools.unresolved() == "script line 2: open(sys.stdin.readline() + '.md', 'w')"
def test_literal_lists_unchanged():
    assert pyd('subprocess.run(["rm", "src/a"])') == ["src/a"]
    assert pyd('subprocess.run(["bash", "-c", "rm src/a"], check=True)') == ["src/a"]
    assert pyd('subprocess.run(["git", "show", "HEAD:src/a.py"])') == []
# B188: git checkout with an unknown operand, a git subcommand that is not a literal (#726), subprocess cwd= (#728)
CO = "checkout operand {} may be a path; git switch takes only a branch"
@pytest.mark.parametrize("words,op", [
    (["git", "checkout", "$x"], "$x"),
    (["git", "checkout", "?"], "?"),
    (["git", "checkout", "src/$x"], "src/$x"),
    (["git", "checkout", "$(cat b)"], "$(cat b)"),
    (["git", "checkout", "`cat b`"], "`cat b`"),
    (["git", "checkout", "-q", "$x"], "$x"),
    (["git", "-C", "sub", "checkout", "$x"], "$x"),
])
def test_checkout_unknown_operand_may_be_a_path_726(words, op):
    assert tools.targets(words) == ["?"]
    assert tools.why(words) == CO.format(op)
def test_checkout_unknown_first_of_two_operands_726():
    assert tools.targets(["git", "checkout", "$x", "$y"]) == ["$y", "?"]
@pytest.mark.parametrize("words", [
    ["git", "checkout", "-b", "$x"],
    ["git", "checkout", "--orphan", "$x"],
    ["git", "checkout", "main"],
    ["git", "switch", "$x"],
    ["git", "-C", "$X", "checkout", "a.py"],
    ["git", "-C", "$d", "status"],
])
def test_branch_and_start_point_operands_stay_no_write_726(words, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert tools.targets(words) == []
@pytest.mark.parametrize("words,want", [
    (["git", "checkout", "$x", "--", "src/a.py"], ["src/a.py"]),
    (["git", "checkout", "--", "$x"], ["$x"]),
    (["git", "checkout", "--ours", "$x"], ["$x"]),
    (["git", "checkout", "~/x"], ["~/x"]),
    (["git", "restore", "$x"], ["$x"]),
    (["git", "restore", "?"], ["?"]),
])
def test_path_operands_keep_their_word_726(words, want):
    assert tools.targets(words) == want
@pytest.mark.parametrize("words,sub", [
    (["git", "$s", "x"], "$s"),
    (["git", "?", "x"], "?"),
    (["git", "-C", "d", "$s"], "$s"),
    (["git", "${S}"], "${S}"),
])
def test_unknown_subcommand_is_unknown_726(words, sub):
    assert tools.targets(words) == ["?"]
    assert tools.why(words) == f"subcommand {sub} is not a literal"
@pytest.mark.parametrize("code,why", [
    ('subprocess.run(["git", "checkout", p])', "subprocess argument 3 is not a string literal"),
    ('subprocess.run(["git", p, "src/a.py"])', "subprocess argument 2 is not a string literal"),
    ("os.system('git checkout \"$x\"')", "script line 3: os.system('git checkout \"$x\"')"),
    ("os.system('git \"$s\" x')", "script line 3: os.system('git \"$s\" x')"),
])
def test_unknown_checkout_operand_or_subcommand_in_scripts_726(code, why):
    assert pyd(code) == ["?"]
    assert tools.unresolved() == why
@pytest.mark.parametrize("code", [
    'subprocess.run(["git", "checkout", "-b", p])',
    'subprocess.run(["git", "switch", p])',
    "os.system('git switch \"$b\"')",
])
def test_branch_forms_in_scripts_still_pass_726(code):
    assert pyd(code) == []
@pytest.mark.parametrize("code,want", [
    ('subprocess.run(["rm", "a.py"], cwd="src")', ["src/a.py"]),
    ('subprocess.run(["rm", "a.py"], check=True, cwd="src")', ["src/a.py"]),
    ('subprocess.Popen(["rm", "a.py"], cwd="src")', ["src/a.py"]),
    ('subprocess.run("rm a.py", shell=True, cwd="src")', ["src/a.py"]),
    ('subprocess.run(["rm", "a.py"], cwd="/abs/d")', ["/abs/d/a.py"]),
    ('subprocess.run(["rm", "/abs/a.py"], cwd="src")', ["/abs/a.py"]),
    ('D = "src"\nsubprocess.run(["rm", "a.py"], cwd=D)', ["src/a.py"]),
    ('subprocess.run(["rm", "a.py"], cwd=os.path.join("src", "lib"))', ["src/lib/a.py"]),
    ('subprocess.run(["git", "clean", "-fd"], cwd="src")', ["src/?"]),
    ('subprocess.run(["git", "reset", "--hard"], cwd="src")', ["src"]),
    ('subprocess.run(["tar", "xf", "a.tar"], cwd="src")', ["src/"]),
    ('subprocess.run(["git", "-C", "lib", "checkout", "--", "a.py"], cwd="src")', ["src/lib/a.py"]),
    ('os.system("rm a.py")', ["a.py"]),
])
def test_literal_cwd_resolves_relative_targets_728(code, want):
    assert pyd(code) == want
    assert tools.unresolved() == ""
@pytest.mark.parametrize("code", [
    'subprocess.run(["rm", "a.py"], cwd=p)',
    'subprocess.run(["rm", "a.py"], cwd=f"src/{p}")',
    'subprocess.run(["rm", "a.py"], cwd="~/x")',
    'subprocess.run(["rm", "a.py"], cwd="")',
])
def test_unknown_cwd_makes_relative_target_unknown_728(code):
    assert pyd(code) == ["?"]
    assert tools.unresolved() == "subprocess cwd= is not a string literal"
@pytest.mark.parametrize("code,want", [
    ('subprocess.run(["rm", "/abs/a.py"], cwd=p)', ["/abs/a.py"]),
    ('subprocess.run(["git", "status"], cwd=p)', []),
])
def test_unknown_cwd_keeps_absolute_and_empty_targets_728(code, want):
    assert pyd(code) == want
    assert tools.unresolved() == ""
def test_argument_cause_comes_before_cwd_728():
    assert pyd('subprocess.run(["rm", p], cwd=p)') == ["?"]
    assert tools.unresolved() == "subprocess argument 2 is not a string literal"
def test_checkout_operand_looked_up_in_cwd_728(tmp_path, monkeypatch):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = 1\n")
    monkeypatch.chdir(tmp_path)
    assert pyd('subprocess.run(["git", "checkout", "a.py"], cwd="src")') == ["src/a.py"]
    assert pyd('subprocess.run(["git", "checkout", "a.py"])') == []
    assert pyd('subprocess.run(["git", "checkout", "a.py"], cwd=p)') == []
    assert tools.targets(["git", "checkout", "src/a.py"]) == ["src/a.py"]
# --- guard_tools_links_1242
def made(words):
    tools.targets(words)
    return tools.links()
@pytest.mark.parametrize("words, want", [
    (["python3", "-c", "import os; os.symlink('/p/src', '/t/l')"], [("/p/src", "/t/l", True)]),
    (["python3", "-c", "import os; os.link('/p/a.py', '/t/h')"], [("/p/a.py", "/t/h", False)]),
    (["python3", "-c", "from os import symlink; symlink('/p/src', '/t/l')"], [("/p/src", "/t/l", True)]),
    (["python3", "-c", "from pathlib import Path; Path('/t/l').symlink_to('/p/src')"], [("/p/src", "/t/l", True)]),
    (["python3", "-c", "from pathlib import Path; Path('/t/h').hardlink_to('/p/a.py')"], [("/p/a.py", "/t/h", False)]),
    (["python3", "-c", "from pathlib import Path; Path('/p/a.py').link_to('/t/h')"], [("/p/a.py", "/t/h", False)]),
    (["python3", "-c", "import os; os.system('ln -s /p/src /t/l')"], [("/p/src", "/t/l", True)]),
    (["python3", "-c", "import subprocess; subprocess.run(['ln', '/p/a.py', '/t/h'])"], [("/p/a.py", "/t/h", False)]),
    (["python3", "-c", "import subprocess; subprocess.run(['cp', '-rs', '/p/src', '/t/c'])"], [("/p/src", "/t/c", True)]),
    (["node", "-e", "require('fs').symlinkSync('/p/src', '/t/l')"], [("/p/src", "/t/l", True)]),
    (["node", "-e", "require('fs').linkSync('/p/a.py', '/t/h')"], [("/p/a.py", "/t/h", False)]),
    (["node", "-e", "const fs = require('fs-extra'); fs.ensureSymlinkSync('/p/src', '/t/l')"], [("/p/src", "/t/l", True)]),
    (["perl", "-e", "symlink('/p/src', '/t/l')"], [("/p/src", "/t/l", True)]),
    (["perl", "-e", "link '/p/a.py', '/t/h'"], [("/p/a.py", "/t/h", False)]),
    (["ruby", "-e", "File.symlink('/p/src', '/t/l')"], [("/p/src", "/t/l", True)]),
    (["ruby", "-e", "require 'fileutils'; FileUtils.ln_s('/p/src', '/t/l')"], [("/p/src", "/t/l", True)]),
    (["php", "-r", "symlink('/p/src', '/t/l');"], [("/p/src", "/t/l", True)]),
])
def test_code_link_is_reported(words, want):
    assert made(words) == want
@pytest.mark.parametrize("words, want", [
    (["python3", "-c", "import os; os.symlink(input(), '/t/l')"], [("?", "/t/l", True)]),
    (["python3", "-c", "import os; os.symlink('src', 'l')"], [("src", "l", True)]),
    (["python3", "-c", "import subprocess; subprocess.run(['ln', '-s', 'src', 'l'], cwd='/t')"], [("src", "/t/l", True)]),
    (["python3", "-c", "import subprocess; subprocess.run(['ln', 'a.py', 'h'], cwd='/t')"], [("/t/a.py", "/t/h", False)]),
    (["python3", "-c", "from os import symlink as s; s('/p/src', '/t/l')"], [("/p/src", "/t/l", True), ("?", "?", True)]),
    (["python3", "-c", "import os; os.symlink('/p/a', '/t/a'); os.symlink('/p/b', '/t/b')"],
     [("/p/a", "/t/a", True), ("/p/b", "/t/b", True)]),
])
def test_unknown_relative_and_unreadable_links(words, want):
    assert made(words) == want
@pytest.mark.parametrize("words", [
    ["python3", "-c", "import shutil; shutil.copytree('/a', '/b', symlinks=True)"],
    ["python3", "-c", "import subprocess; subprocess.run(['rsync', '-a', '--link-dest=../a', 'x/', 'y/'])"],
    ["python3", "-c", "import os; os.readlink('/t/l'); os.unlink('/t/l')"],
    ["python3", "-c", "open('/t/x', 'w')"],
])
def test_no_link_reported(words):
    assert made(words) == []
def test_each_call_clears_the_links():
    made(["python3", "-c", "import os; os.symlink('/p/src', '/t/l')"])
    assert made(["ls"]) == []
# ---- Review Focus: every flagged link yields a triple or unknown
UNKNOWN = ("?", "?", True)
def pyl(code):
    return made(["python3", "-c", code])
@pytest.mark.parametrize("code", [
    "from os import symlink as s\ns('a.sh', 'b')",
    "from os import link as l\nl('a.sh', 'b')",
    "import os\nf = os.link\nf('a.sh', 'b')",
    "from os import symlink\nf = symlink\nf('a.sh', 'b')",
    "from os import symlink\nlist(map(symlink, ['a.sh'], ['b']))",
    "import os; os.system('cp -r .superlite/a .superlite/b')",
    "import os; os.system('cp -a .superlite/a .superlite/b')",
    "import os; os.system('rsync -a .superlite/a/ .superlite/b/')",
    "import os, shutil; shutil.copytree('a', 'b', copy_function=os.link)",
])
def test_unreadable_link_is_unknown(code):
    assert UNKNOWN in pyl(code)
    assert tools.makes_link() is True
@pytest.mark.parametrize("hidden", [
    "from os import link as l; l('x', 'y')",
    "f = os.link; f('x', 'y')",
    "os.system('cp -a x y')",
])
def test_a_readable_link_does_not_hide_an_unreadable_one(hidden):
    got = pyl(f"import os\nos.symlink('/p/a', '/t/a')\n{hidden}")
    assert ("/p/a", "/t/a", True) in got and UNKNOWN in got
def test_an_exempt_link_does_not_hide_an_unreadable_one():
    got = pyl("import os, shutil\nshutil.copytree('a', 'b', symlinks=True)\nf = os.link\nf('x', 'y')")
    assert got == [("x", "y", False), UNKNOWN]
@pytest.mark.parametrize("words", [
    ["python3", "-c", f"from pathlib import Path; Path('{L}').hardlink_to('a.sh')"],
    ["python3", "-c", f"import subprocess; subprocess.run(['cp', '-l', 'a.sh', '{L}'])"],
    ["python3", "-c", "import os; os.system('ln --help')"],
    ["python3", "-c", "import os; os.system('cp --symbolic-link a.sh b')"],
    ["python3", "-c", "import os; os.symlink(*pair)"],
    ["node", "-e", "require('fs').symlinkSync(...pair)"],
    ["ruby", "-e", "File.symlink?('/t/l')"],
    ["perl", "-e", "symlink(@pair)"],
    ["php", "-r", "link($a, $b);"],
])
def test_every_flagged_call_yields_a_link(words):
    got = made(words)
    assert tools.makes_link() is True and got
# ---- Review Focus: argument order per language, the link is the destination
@pytest.mark.parametrize("words, want", [
    (["python3", "-c", "import os; os.symlink(dst='/t/l', src='/p/src')"], [("/p/src", "/t/l", True)]),
    (["python3", "-c", "from pathlib import Path\np = Path('/t/l')\np.symlink_to(target='/p/src')"], [("/p/src", "/t/l", True)]),
    (["python3", "-c", "from pathlib import Path; Path(x).symlink_to('/p/src')"], [("/p/src", "?", True)]),
    (["python3", "-c", "import os; os.symlink(f'/p/{x}', f'/t/{y}')"], [("/p/?", "/t/?", True)]),
    (["python3", "-c", "import os\nfor n in ['/t/a', '/t/b']:\n    os.link('/p/f', n)"],
     [("/p/f", "/t/a", False), ("/p/f", "/t/b", False)]),
    (["python3", "-c", "from pathlib import Path; import os; Path('/t/a').symlink_to('/p/a'); os.link('/p/b', '/t/b')"],
     [("/p/a", "/t/a", True), ("/p/b", "/t/b", False)]),
    (["node", "-e", "fs.link('/p/a', '/t/h', cb)"], [("/p/a", "/t/h", False)]),
    (["node", "-e", "fse.ensureLink('/p/a', '/t/h')"], [("/p/a", "/t/h", False)]),
    (["node", "-e", "fse.createSymlinkSync('/p/a', '/t/l')"], [("/p/a", "/t/l", True)]),
    (["node", "-e", "require('child_process').execSync('ln -s /p/a /t/l')"], [("/p/a", "/t/l", True)]),
    (["ruby", "-e", "File.link '/p/a', '/t/h'"], [("/p/a", "/t/h", False)]),
    (["ruby", "-e", "FileUtils.ln('/p/a', '/t/h')"], [("/p/a", "/t/h", False)]),
    (["ruby", "-e", "FileUtils.ln_sf('/p/a', '/t/l', force: true)"], [("/p/a", "/t/l", True)]),
    (["ruby", "-e", "FileUtils.ln_sr('p/a', '/t/l')"], [("?", "/t/l", True)]),
    (["php", "-r", "link('/p/a', '/t/h');"], [("/p/a", "/t/h", False)]),
    (["php", "-r", "symlink(link: '/t/l', target: '/p/a');"], [("/p/a", "/t/l", True)]),
    (["perl", "-e", "`ln -s /p/a /t/l`"], [("/p/a", "/t/l", True)]),
    (["python3", "-c", "import os; os.system('link /p/a /t/h')"], [("/p/a", "/t/h", False)]),
    (["python3", "-c", "import os; os.system('ln -s /p/a /p/b /t/d/')"], [("/p/a", "/t/d/", True), ("/p/b", "/t/d/", True)]),
    (["python3", "-c", "import os; os.system('ln -st /t/d /p/a')"], [("/p/a", "/t/d/", True)]),
    (["python3", "-c", "import os; os.system('ln -s /p/a')"], [("/p/a", "a", True)]),
    (["python3", "-c", "import os; os.system('cp --link /p/a /t/h')"], [("/p/a", "/t/h", False)]),
])
def test_argument_order(words, want):
    assert made(words) == want
# ---- Review Focus: relative paths under cwd= and cd
@pytest.mark.parametrize("code, want", [
    ("import subprocess; subprocess.run(['ln', '-s', '../src', 'l'], cwd='/t')", [("../src", "/t/l", True)]),
    ("import subprocess; subprocess.run(['ln', '/p/a', 'h'], cwd=d)", [("/p/a", "?", False)]),
    ("import subprocess; subprocess.run(['ln', '-s', 'src', '/t/l'], cwd=d)", [("?", "/t/l", True)]),
    ("import subprocess; subprocess.run('cd /x && ln a.py h', shell=True)", [("?", "?", False)]),
    ("import os; os.system('cd /x; ln -s /p/a l')", [("/p/a", "?", True)]),
    ("import os; os.system('cd /x; eval ln /p/a h')", [("/p/a", "?", False)]),
    ("import os; os.system('cd /x; sh -c \"ln /p/a h\"')", [("/p/a", "?", False)]),
    ("import os; os.system('ln /p/a h; cd /x')", [("/p/a", "h", False)]),
    ("import os; os.symlink('src', 'l', dir_fd=fd)", [("src", "?", True)]),
    ("import os; os.link('a', 'h', src_dir_fd=fd)", [("?", "h", False)]),
])
def test_relative_paths_and_folders(code, want):
    assert pyl(code) == want
@pytest.mark.parametrize("name", ["ensureSymlink", "ensureLink", "createSymlink", "createLink",
                                  "ensureSymlinkSync", "ensureLinkSync", "createSymlinkSync", "createLinkSync"])
def test_fs_extra_links_name_their_destination_as_a_target(name):
    assert tools.targets(["node", "-e", f"fse.{name}('/p/a', '/t/l')"]) == ["/t/l"]
# ---- reading an attribute named link is no link (coordinator finding)
@pytest.mark.parametrize("code", [
    "x = object(); print(x.link)",
    "items = []\nfor it in items: print(it.link)",
    "node = object(); s = node.link; print(s)",
])
def test_link_attribute_read_is_no_link(code):
    assert made(["python3", "-c", code]) == []
@pytest.mark.parametrize("code", [
    "from os import symlink as s; s('/p/src', '/t/l')",
    "import os; l = os.symlink; l('/p/src', '/t/l')",
])
def test_aliased_link_function_is_read_and_its_binding_stays_unknown(code):
    assert made(["python3", "-c", code]) == [("/p/src", "/t/l", True), ("?", "?", True)]
# ---- F-T2-1: a multi-line parenthesised import list
@pytest.mark.parametrize("code", [
    "from os import (\n    symlink as s,\n)\ns('a.sh', 'b')",
    "from os import (path,\n    link as l)\nl('a.sh', 'b')",
    "from os import (\n    symlink,\n)\nf = symlink\nf('a.sh', 'b')",
])
def test_parenthesised_import_of_a_link_function_is_unknown(code):
    assert UNKNOWN in pyl(code)
    assert tools.makes_link() is True
@pytest.mark.parametrize("code", [
    "from os import (path, sep)",
    "from os import (\n    path,\n    sep,\n)\nprint(path, sep)",
    "from os import (\n    readlink, unlink)\nlink = 1",
])
def test_parenthesised_import_without_link_functions_is_no_link(code):
    assert pyl(code) == []
# ---- F-T2-2: uncalled JS references and Ruby include FileUtils / cp_lr
@pytest.mark.parametrize("code", [
    "const s = fs.symlinkSync; s('/p/a', '/t/l')",
    "const s = fs.symlink; s(a, b)",
    "const s = fs.linkSync; s(a, b)",
    "const s = fse.ensureSymlink; s(a, b)",
    "const s = fse.ensureLinkSync; s(a, b)",
    "const s = fse.createSymlinkSync; s(a, b)",
    "const s = fse.createLink; s(a, b)",
    "const { symlinkSync: s } = require('fs'); s(a, b)",
    "import { symlink as s } from 'fs'; s(a, b)",
    "const {symlinkSync} = require('fs'); [x].map(v => v); run(symlinkSync)",
    "const l = fs.link; l(a, b)",
    "const l = fsp.link; l(a, b)",
    "const l = fse.link; l(a, b)",
    "const l = fs.promises.link; l(a, b)",
    "const l = require('fs').link; l(a, b)",
    "const l = require('node:fs/promises').link; l(a, b)",
    "const l = require(\"fs-extra\").link; l(a, b)",
])
def test_uncalled_js_link_reference_is_unknown(code):
    assert UNKNOWN in made(["node", "-e", code])
    assert tools.makes_link() is True
@pytest.mark.parametrize("code", [
    "const link = el.href; console.log(link)",
    "const x = a.link; open(x.link)",
    "if (t === 'symlink') console.log(\"fs.symlinkSync\") // fs.link",
    "const opts = { symlink: true, linkSync: false }",
    "fs.readlinkSync(p); const u = fs.unlinkSync",
])
def test_js_data_read_is_no_link(code):
    assert made(["node", "-e", code]) == []
def test_destructured_js_link_that_is_called_stays_readable():
    got = made(["node", "-e", "const {symlinkSync} = require('fs'); symlinkSync('/p/a', '/t/l')"])
    assert got == [("/p/a", "/t/l", True)]
@pytest.mark.parametrize("code, want", [
    ("include FileUtils; ln_s('/p/a', '/t/l')", ("/p/a", "/t/l", True)),
    ("include FileUtils\nln '/p/a', '/t/h'", ("/p/a", "/t/h", False)),
    ("include FileUtils; ln_sf '/p/a', '/t/l'", ("/p/a", "/t/l", True)),
    ("include FileUtils; ln_sr('p/a', '/t/l')", ("?", "/t/l", True)),
    ("include FileUtils; symlink('/p/a', '/t/l')", ("/p/a", "/t/l", True)),
    ("include FileUtils; ln(a, b)", UNKNOWN),
    ("include FileUtils; ln_s a, b", UNKNOWN),
    ("FileUtils.cp_lr('/p/src', '/t/c')", ("/p/src", "/t/c", False)),
    ("FileUtils.cp_lr(a, b)", UNKNOWN),
])
def test_ruby_included_and_cp_lr_links(code, want):
    assert made(["ruby", "-e", code]) == [want]
    assert tools.makes_link() is True
@pytest.mark.parametrize("code", [
    "ln = 1; puts ln",
    "include FileUtils\nln = 1\nputs 'ln a b'",
    "include FileUtils; x.ln_s(a, b); y = :ln_s",
])
def test_ruby_non_calls_are_no_link(code):
    assert made(["ruby", "-e", code]) == []
