"""#1217: a variable set from $(mktemp ...) names a fresh folder below the temp root."""
import sys
from pathlib import Path

import pytest

from test_block_coordinator_edits import ROOT, bash, proj  # noqa: F401

sys.path.insert(0, str(ROOT / "skills" / "subagent-driven-development" / "scripts"))
import guard_judge  # noqa: E402
from guard_judge import judge  # noqa: E402


@pytest.fixture
def T(tmp_path_factory, monkeypatch):
    t = tmp_path_factory.mktemp("T").resolve()
    monkeypatch.setenv("TMPDIR", str(t) + "/")
    return t


@pytest.fixture
def P(tmp_path, T):
    p = (tmp_path / "p").resolve()
    (p / "src").mkdir(parents=True)
    (p / "src" / "x.py").write_text("x = 1\n")
    return str(p)


def run(cmd, P):
    return judge(cmd, P, P, "active")


INCIDENT = (
    "set -eu\n"
    "t=$(mktemp -d)\n"
    'mkdir -p "$t/.local/bin"\n'
    "cat > \"$t/.local/bin/uv\" <<'EOF'\n#!/bin/sh\necho stub\nEOF\n"
    'chmod +x "$t/.local/bin/uv"\n'
    'rm -rf "$t"\n'
)


def test_incident_shape_passes(P):
    assert run(INCIDENT, P) is None


@pytest.mark.parametrize("assign", [
    "t=$(mktemp -d)", 't="$(mktemp -d)"', "t=`mktemp -d`", "t=$(mktemp -d -t sl)",
    "t=$(mktemp -dt sl.run)", "t=$(mktemp -q -d)", "export t=$(mktemp -d)", "local t=$(mktemp -d)",
])
def test_dir_forms_pass(P, assign):
    assert run(assign + '; echo a > "$t/x.txt"; mkdir -p "$t/a/b" && echo b > "$t/a/b/y"', P) is None


@pytest.mark.parametrize("assign", ["f=$(mktemp)", "f=$(mktemp -t sl)", 'f="$(mktemp -q)"'])
def test_file_forms_pass(P, assign):
    assert run(assign + '; echo a > "$f"; echo b >> "$f"; rm -f "$f"', P) is None


@pytest.mark.parametrize("assign", [
    "t=$(mktemp -p /tmp -d)", "t=$(mktemp --tmpdir -d)", "t=$(mktemp -d /tmp/x.XXXXXX)",
    "t=$(mktemp src/x.XXXXXX)", "t=$(mktemp -t ../x)", 't=$(mktemp -t "a b")', "t=$(mktemp -u)",
    "t=$(TMPDIR=src mktemp -d)", "t=$(mktemp -d 2>/dev/null)", "t=$(mktemp -d || mktemp -d -t x)",
    "t=$(mktemp -d)/sub", "t=x; t+=$(mktemp -d)", "t=$(mktemp -d; true)",
])
def test_other_forms_stay_unknown(P, assign):
    assert run(assign + '; echo a > "$t/y.py"', P) is not None


@pytest.mark.parametrize("pre", [
    'export TMPDIR="$CLAUDE_PROJECT_DIR/src"; ', "TMPDIR=/elsewhere; ", "unset TMPDIR; ",
    "declare -x TMPDIR=src; ", ": ${TMPDIR:=src}; ",
])
def test_tmpdir_set_keeps_unknown(P, pre):
    assert run(pre + 't=$(mktemp -d); echo a > "$t/y.py"', P) is not None


def test_tmpdir_reads_keep_resolution(P):
    cmd = 'echo "${TMPDIR:-/tmp}" "$TMPDIR" "${TMPDIR}"; t=$(mktemp -d); echo a > "$t/y.txt"'
    assert run(cmd, P) is None


def test_tmpdir_unset_uses_fallback(P, T, monkeypatch):
    assert guard_judge.MKTEMP_FALLBACK == "/tmp"
    monkeypatch.delenv("TMPDIR")
    monkeypatch.setattr(guard_judge, "MKTEMP_FALLBACK", str(T))
    assert run('t=$(mktemp -d); echo a > "$t/x.txt"', P) is None


@pytest.mark.parametrize("value", ["rel/tmp", "/no/such/folder/T"])
def test_tmpdir_relative_or_missing_stays_unknown(P, monkeypatch, value):
    monkeypatch.setenv("TMPDIR", value)
    assert run('t=$(mktemp -d); echo a > "$t/x.txt"', P) is not None


def test_tmpdir_inside_project_blocks(P, monkeypatch):
    monkeypatch.setenv("TMPDIR", P + "/src/")
    assert run('t=$(mktemp -d); echo a > "$t/y.py"', P) is not None


def test_cd_into_fresh_folder_passes(P):
    assert run('t=$(mktemp -d); cd "$t"; echo a > x.txt; mkdir -p sub && echo b > sub/y', P) is None


@pytest.mark.parametrize("body", [
    'echo "echo y > src/x.py" > "$t/w.sh"; bash "$t/w.sh"',
    "cat > \"$t/w.sh\" <<'EOF'\necho y > src/x.py\nEOF\nbash \"$t/w.sh\"",
    'cp src/x.py "$t/w.sh"; sh "$t/w.sh"',
    'echo y > "$t/../x.py"',
    'cd "$t" && echo y > ../x.py',
    'cd "$t/.." && echo y > x.py',
    'echo y > src/x.py',
])
def test_escapes_and_scripts_below_still_judged(P, body):
    assert run("t=$(mktemp -d); " + body, P) is not None


def test_heredoc_script_below_judged_by_text(P):
    assert run("t=$(mktemp -d); cat > \"$t/w.sh\" <<'EOF'\necho hi\nEOF\nbash \"$t/w.sh\"", P) is None


def test_link_never_looser_than_a_literal_folder(P, T):
    body = 'ln -s "$CLAUDE_PROJECT_DIR/src" "$t/l"; echo y > "$t/l/x.py"'
    mk = run("t=$(mktemp -d); " + body, P)
    lit = run(f"t={T}/abc; mkdir -p $t; " + body, P)
    assert mk is not None or lit is None


def test_session_script_with_mktemp_passes(proj, T, tmp_path_factory):  # noqa: F811
    out = tmp_path_factory.mktemp("out")
    (out / "one").mkdir()
    (out / "one" / "test.sh").write_text(INCIDENT)
    r = bash(proj, f"for a in one; do bash {out}/$a/test.sh; done")
    assert r.returncode == 0, r.stderr


def test_session_script_tmpdir_prefix_blocks(proj, T, tmp_path_factory):  # noqa: F811
    out = tmp_path_factory.mktemp("out")
    (out / "s.sh").write_text('t=$(mktemp -d)\necho y > "$t/a.py"\n')
    r = bash(proj, f"TMPDIR={proj}/src bash {out}/s.sh")
    assert r.returncode == 2, r.stderr


def test_session_script_writing_project_still_blocks(proj, T, tmp_path_factory):  # noqa: F811
    out = tmp_path_factory.mktemp("out")
    (out / "s.sh").write_text(INCIDENT + "echo y > src/a.py\n")
    r = bash(proj, f"bash {out}/s.sh")
    assert r.returncode == 2, r.stderr
    assert r.stderr.splitlines()[-1] == "Blocked target: src/a.py"


# Review T1: each command below writes into the project in a real shell.


@pytest.mark.parametrize("cmd", [
    't=$(mktemp -d); cd "$t/nosuch"; echo y > src/x.py',
    'f=$(mktemp); cd "$f"; echo y > src/x.py',
    'f=$(mktemp); mkdir -p "$f"; cd "$f"; echo y > src/x.py',
    'f=$(mktemp); mkdir -p "$f/s"; cd "$f/s"; echo y > src/x.py',
    't=$(mktemp -d); f=$(mktemp); cd "$f"; echo y > src/x.py',
    't=$(mktemp -d); u=$(mktemp -d); mkdir -p "$t/sub"; cd "$u/sub"; echo y > src/x.py',
    't=$(mktemp -d); mkdir -p "$t/sub"; t=$(mktemp -d); cd "$t/sub"; echo y > src/x.py',
])
def test_cd_that_may_fail_keeps_the_project(P, cmd):
    assert run(cmd, P) is not None


def test_cd_into_a_folder_made_below_passes(P):
    assert run('t=$(mktemp -d); mkdir -p "$t/sub"; cd "$t/sub"; echo a > x.txt', P) is None


def test_cd_into_each_of_two_fresh_folders_passes(P):
    assert run('t=$(mktemp -d); u=$(mktemp -d); cd "$u"; echo a > x.txt', P) is None


@pytest.mark.parametrize("platform,prefix,passes", [
    ("linux", "sl", False), ("linux", "sl.XXXXXX", True), ("darwin", "sl", True),
])
def test_prefix_without_xs_fails_outside_macos(P, monkeypatch, platform, prefix, passes):
    # GNU mktemp rejects `-t sl`: the value is empty and `cd ""` stays in the project
    monkeypatch.setattr(guard_judge.sys, "platform", platform)
    v = run(f't=$(mktemp -d -t {prefix}); cd "$t"; echo a > x.txt', P)
    assert (v is None) == passes


EVIL = "cat > \"$t/w.sh\" <<'EOF'\necho y > src/x.py\nEOF\n"
BENIGN = "cat > \"$u/w.sh\" <<'EOF'\necho hi\nEOF\n"


@pytest.mark.parametrize("body", [
    EVIL + BENIGN,
    'echo "echo y > src/x.py" > "$t/w.sh"\n' + BENIGN,
    'cp -R payload/. "$t/"\n' + BENIGN,
    EVIL + 'cd "$u"\ncp PROJECT/README w.sh\n',
    EVIL + 'cd "$u"\ncat PROJECT/README > w.sh\n',
])
def test_second_folder_never_vouches_for_the_first_ones_script(P, body):
    (Path(P) / "README").write_text("echo hi\n")
    cmd = "t=$(mktemp -d); u=$(mktemp -d)\n" + body.replace("PROJECT", P) + 'bash "$t/w.sh"'
    assert run(cmd, P) is not None


@pytest.mark.parametrize("cmd", [
    't=$(mktemp -d); mkdir -p "$t/p"; cd "$t/p"; while read x; do :; done; echo a > f',
    "c() { :; }; t=$(mktemp -d)\ncat > \"$t/w.sh\" <<'EOF'\necho hi\nEOF\nbash \"$t/w.sh\"",
])
def test_one_mktemp_walked_twice_is_still_one_folder(P, cmd):
    assert run(cmd, P) is None


@pytest.mark.parametrize("cmd", [
    'm() { t=$(mktemp -d); }; m; mkdir -p "$t/s"; m; cd "$t/s"; echo y > src/x.py',
    "m() { { :; }; t=$(mktemp -d); }; m; a=$t\ncat > \"$t/w.sh\" <<'EOF'\necho y > src/x.py\nEOF\n"
    "m\ncat > \"$t/w.sh\" <<'EOF'\necho hi\nEOF\nbash \"$a/w.sh\"",
    'for i in 1 2; do t=$(mktemp -d); [ $i = 1 ] && mkdir -p "$t/s"; done; cd "$t/s"; echo y > src/x.py',
    'while read i; do t=$(mktemp -d); [ $i = 1 ] && mkdir -p "$t/s"; done; cd "$t/s"; echo y > src/x.py',
    'a=$(mktemp -d) b=$(mktemp -d); mkdir -p "$a/s"; cd "$b/s"; echo y > src/x.py',
])
def test_one_mktemp_site_run_twice_makes_two_folders(P, cmd):
    assert run(cmd, P) is not None


def test_copy_through_the_second_folder_gets_no_earlier_text(P, T):
    # the second folder has no w.sh: cp fails and dest.sh keeps whatever an earlier call left there
    dest = T / "dest.sh"
    cmd = ("t=$(mktemp -d)\ncat > \"$t/w.sh\" <<'EOF'\necho hi\nEOF\n"
           f'u=$(mktemp -d); cd "$u"; cp w.sh {dest}; bash {dest}')
    assert run(cmd, P) is not None


@pytest.mark.parametrize("pre", [
    "mktemp() { echo src; }; ",
    "function mktemp { echo src; }; ",
    "eval 'mktemp () { echo src; }'; ",
    "shopt -s expand_aliases; alias mktemp='echo src'\n",
    "hash -p ./bin/mktemp mktemp; ",
    'PATH="$PWD/bin:$PATH"; ',
    'export PATH="$PWD/bin:$PATH"; ',
    'if true; then PATH="$PWD/bin:$PATH"; fi; ',
    'true && export PATH="$PWD/bin:$PATH"; ',
])
def test_replaced_mktemp_stays_unknown(P, pre):
    assert run(pre + 't=$(mktemp -d); echo y > "$t/y.py"', P) is not None


def test_path_change_after_mktemp_survives_the_second_walk(P):
    cmd = 'c() { :; }; t=$(mktemp -d); export PATH="$t/bin:$PATH"; echo a > "$t/x.txt"'
    assert run(cmd, P) is None


def test_path_change_inside_a_loop_reaches_the_next_mktemp(P):
    cmd = 'while read x; do t=$(mktemp -d); echo y > "$t/y.py"; PATH="$PWD/bin:$PATH"; done'
    assert run(cmd, P) is not None


def test_path_prefix_on_another_command_keeps_resolution(P):
    assert run('t=$(mktemp -d); PATH="$t/bin:$PATH" ls; echo a > "$t/x.txt"', P) is None


@pytest.mark.parametrize("prefix", ["PATH={out}/bin:$PATH", "env PATH={out}/bin"])
def test_session_script_path_prefix_blocks(proj, T, tmp_path_factory, prefix):  # noqa: F811
    out = tmp_path_factory.mktemp("out")
    (out / "s.sh").write_text('t=$(mktemp -d)\necho y > "$t/a.py"\n')
    r = bash(proj, f"{prefix.format(out=out)} bash {out}/s.sh")
    assert r.returncode == 2, r.stderr


@pytest.mark.parametrize("cmd", [
    "touch $t/{..,a}/{..,a}/p/src/x.py",
    'rm -rf "$t"/{..,a}/{..,a}/p/src',
    "touch $t/.{.,x}/.{.,x}/p/src/x.py",
    "rm -f $t/.?/.?/p/src/x.py",
])
def test_brace_or_dot_glob_that_may_climb_stays_unknown(P, cmd):
    assert run("t=$(mktemp -d); " + cmd, P) is not None


def test_braces_and_globs_staying_below_pass(P):
    assert run('t=$(mktemp -d); touch $t/{a,b}.txt; rm -f "$t"/*.log $t/.cache', P) is None


@pytest.mark.parametrize("fn", [
    "m() { echo '}'; t=$(mktemp -d); }",
    "m() { { { { :; }; }; }; t=$(mktemp -d); }",
])
def test_function_body_with_quoted_brace_or_deep_nesting_repeats(P, fn):
    cmd = (fn + "; m; a=$t\ncat > \"$t/w.sh\" <<'EOF'\necho y > src/x.py\nEOF\n"
           "m\ncat > \"$t/w.sh\" <<'EOF'\necho hi\nEOF\nbash \"$a/w.sh\"")
    assert run(cmd, P) is not None


def test_large_input_with_many_do_lines_decides_repeats_in_time():
    import time
    big = "for i in 1 2; do :; done\n" * 8000 + "m() { :; }\n" * 8000 + "t=$(mktemp -d)"
    assert len(big) > 200_000
    t0 = time.monotonic()
    assert guard_judge._repeats(big) is True
    assert guard_judge._repeats(big.replace("do ", "xx ")) is False
    assert time.monotonic() - t0 < 2


@pytest.mark.parametrize("pre", [
    "declare -n p=PATH; p=\"$PWD/bin:$PATH\"",
    "n=PA; export ${n}TH=\"$PWD/bin\"",
    "n=TMP; export ${n}DIR=src",
])
def test_dynamic_or_nameref_path_and_tmpdir_stay_unknown(P, pre):
    assert run(pre + '; t=$(mktemp -d); echo a > "$t/y.py"', P) is not None


def test_function_mktemp_before_a_later_top_level_mktemp_repeats(P):
    cmd = ("m() { t=$(mktemp -d); }; m; a=$t\ncat > \"$t/w.sh\" <<'EOF'\necho y > src/x.py\nEOF\n"
           "m\ncat > \"$t/w.sh\" <<'EOF'\necho hi\nEOF\nbash \"$a/w.sh\"; u=$(mktemp -d)")
    assert run(cmd, P) is not None


def test_function_mktemp_before_a_later_top_level_mktemp_is_a_repeat():
    assert guard_judge._repeats("m() { t=$(mktemp -d); }; m; m; u=$(mktemp -d)") is True
