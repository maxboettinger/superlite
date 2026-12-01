"""#1263: an aliased module is read like the module; pax extraction is unknown; links renamed or copied by
interpreter code keep their alias."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

import guard_tools  # noqa: E402
from guard_judge import judge  # noqa: E402

S = ".superlite/scratch"


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", "docs/plans", S + "/a/b"):
        (p / d).mkdir(parents=True)
    (p / "src" / "a.py").write_text("x = 1\n")
    return str(p)


def run(cmd, P):
    return judge(cmd.format(P=P, S=S), P, P, "active")


def pyc(code):
    return 'python3 -c "' + code + '"'


def links(code):
    guard_tools.targets(["python3", "-c", code])
    return guard_tools.links()


@pytest.mark.parametrize("code, want", [
    ("import os as o; o.remove('src/a.py')", "src/a.py"),
    ("import os as o; o.system('rm src/a.py')", "src/a.py"),
    ("import shutil as sh; sh.rmtree('src')", "src"),
    ("import subprocess as sp; sp.run(['rm', 'src/a.py'])", "src/a.py"),
    ("import os.path as op, os as o2; o2.unlink('src/a.py')", "src/a.py"),
    ("import json, os as o; o.rename('{S}/x', 'src/a.py')", "src/a.py"),
])
def test_aliased_module_call_is_read_like_the_module(P, code, want):
    v = run(pyc(code), P)
    assert v is not None and v.rel.startswith(want), v


@pytest.mark.parametrize("code", [
    "import os as o; o.remove('{S}/x')",
    "import os as o; print(o.getcwd())",
    "import shutil as sh; sh.rmtree('{S}/a')",
    "import subprocess as sp; sp.run(['ls', 'src'])",
])
def test_aliased_module_harmless_calls_pass(P, code):
    assert run(pyc(code), P) is None


def test_aliased_os_symlink_is_read_as_a_link():
    assert links("import os as o; o.symlink('a.sh', 'b')") == [("a.sh", "b", True)]


@pytest.mark.parametrize("code", [
    "import os as o\nf = o.symlink\nf('a.sh', 'b')",
    "import os as o\nlist(map(o.link, ['a.sh'], ['b']))",
])
def test_uncalled_aliased_link_function_is_unreadable(code):
    assert ("?", "?", True) in links(code)
    assert guard_tools.makes_link() is True


def test_write_through_an_aliased_os_symlink_is_judged_at_its_source(P):
    v = run(pyc("import os as o; o.symlink('{P}/src', '{S}/l')") + "; echo y > {S}/l/a.py", P)
    assert v is not None and v.rel.startswith("src"), v


@pytest.mark.parametrize("words", [
    ["pax", "-r", "-f", "x.pax"],
    ["pax", "-r"],
    ["pax", "-rv", "-f", "x.pax"],
    ["pax", "-rw", "a", "b"],
    ["pax", "-r", "-w", "a", "b"],
    ["pax", "-f", "x.pax", "-r"],
    ["pax", "-s", ",^/,,", "-r", "-f", "x.pax"],
    ["pax", "?", "-f", "x.pax"],
])
def test_pax_read_or_copy_is_unknown(words):
    assert guard_tools.targets(words) == ["?"]


@pytest.mark.parametrize("words, want", [
    (["pax", "-w", "-f", "out.pax", "src"], ["out.pax"]),
    (["pax", "-wf", "out.pax", "src"], ["out.pax"]),
    (["pax", "-w", "-a", "-f", "out.pax", "src"], ["out.pax"]),
    (["pax", "-w", "-x", "ustar", "-f", "out.pax", "src"], ["out.pax"]),
    (["pax", "-w", "src"], []),
    (["pax", "-w", "-f", "-", "src"], []),
    (["pax", "-f", "x.pax"], []),
    (["pax", "-v", "-f", "x.pax"], []),
])
def test_pax_archive_write_and_list(words, want):
    assert guard_tools.targets(words) == want


@pytest.mark.parametrize("cmd", [
    "pax -r -f {S}/x.pax",
    "cd {S} && pax -r < x.pax",
    "pax \"$o\" -f {S}/x.pax",
    "ln -s \"{P}/src\" {S}/l; pax -rw {S}/l {S}/m",
    pyc("import os; os.system('pax -r -f x.pax')"),
])
def test_pax_extraction_is_unknown(P, cmd):
    v = run(cmd, P)
    assert v is not None and v.rel == "?", v


@pytest.mark.parametrize("cmd, want", [
    ("pax -w -f {S}/x.pax src", None),
    ("pax -f {S}/x.pax", None),
    ("pax -w -f src/x.pax {S}", "src/x.pax"),
])
def test_pax_archive_write_is_judged_at_its_file(P, cmd, want):
    v = run(cmd, P)
    assert (v.rel if v else None) == want, v


@pytest.mark.parametrize("code", [
    "import os; os.symlink('{P}/src', '{S}/l'); os.rename('{S}/l', '{S}/n')",
    "import os; os.symlink('{P}/src', '{S}/l'); os.replace('{S}/l', '{S}/n')",
    "import os; os.symlink('{P}/src', '{S}/l'); os.renames('{S}/l', '{S}/n')",
    "import os, shutil; os.symlink('{P}/src', '{S}/l'); shutil.move('{S}/l', '{S}/n')",
    "import os; from pathlib import Path; os.symlink('{P}/src', '{S}/l'); Path('{S}/l').rename('{S}/n')",
    "import os, shutil; os.symlink('{P}/src', '{S}/l'); shutil.copy('{S}/l', '{S}/n', follow_symlinks=False)",
    "import os, shutil; os.symlink('{P}/src', '{S}/l'); shutil.copy2('{S}/l', '{S}/n', follow_symlinks=False)",
    "import os, shutil; os.symlink('{P}/src', '{S}/l'); shutil.copyfile('{S}/l', '{S}/n', follow_symlinks=False)",
    "import os; from pathlib import Path; Path('{S}/l').symlink_to('{P}/src'); os.rename('{S}/l', '{S}/n')",
    "import os as o; o.symlink('{P}/src', '{S}/l'); o.rename('{S}/l', '{S}/n')",
])
def test_moved_or_link_keeping_copy_of_a_code_link_keeps_its_alias(P, code):
    v = run(pyc(code) + "; echo y > {S}/n/a.py", P)
    assert v is not None and v.rel.startswith("src"), v


@pytest.mark.parametrize("code, write", [
    ("import os, shutil; os.makedirs('{S}/d'); os.symlink('{P}/src', '{S}/d/l'); shutil.copytree('{S}/d', '{S}/e', symlinks=True)", "{S}/e/l/a.py"),
    ("import os, shutil; os.makedirs('{S}/d'); os.symlink('{P}/src', '{S}/d/l'); shutil.move('{S}/d', '{S}/e')", "{S}/e/l/a.py"),
    ("import os, shutil; os.makedirs('{S}/d'); os.symlink('{P}/src', '{S}/d/l'); shutil.move('{S}/d', '{S}/a/')", "{S}/a/d/l/a.py"),
    ("import os; os.makedirs('{S}/d'); os.symlink('{P}/src', '{S}/d/l'); os.rename('{S}/d', '{S}/e')", "{S}/e/l/a.py"),
])
def test_moved_or_copied_folder_holding_a_code_link_keeps_its_alias(P, code, write):
    v = run(pyc(code) + "; echo y > " + write, P)
    assert v is not None and v.rel.startswith("src"), v


def test_write_in_the_same_code_through_the_moved_link_is_judged_at_its_source(P):
    v = run(pyc("import os; os.symlink('{P}/src', '{S}/l'); os.rename('{S}/l', '{S}/n'); open('{S}/n/a.py', 'w')"), P)
    assert v is not None and v.rel.startswith("src"), v


def test_moved_relative_symlink_is_read_from_its_new_folder(P):
    v = run(pyc("import os; os.symlink('../../src', '{S}/a/b/l'); os.rename('{S}/a/b/l', '{S}/n')") + "; echo y > {S}/n/a.py", P)
    assert v is not None and v.rel.startswith("src"), v


def test_moved_link_to_a_shell_link_follows_the_chain(P):
    cmd = "ln -s \"{P}/src\" {S}/a1; " + pyc("import os; os.symlink('{P}/{S}/a1', '{S}/b'); os.rename('{S}/b', '{S}/c')") + "; echo y > {S}/c/a.py"
    v = run(cmd, P)
    assert v is not None and v.rel.startswith("src"), v


@pytest.mark.parametrize("cmd", [
    "ln -s \"{P}/src\" {S}/l; " + pyc("import os; os.rename('{S}/l', '{S}/n')") + "; echo y > {S}/n/a.py",
    "ln -s \"{P}/src\" {S}/l; " + pyc("import shutil; shutil.move('{S}/l', '{S}/n')"),
    pyc("import os; os.symlink('{P}/src', '{S}/l')") + "; " + pyc("import os; os.replace('{S}/l', '{S}/n')"),
])
def test_rename_of_a_link_made_earlier_in_the_call_is_judged_at_its_source(P, cmd):
    v = run(cmd, P)
    assert v is not None and v.rel.startswith("src"), v


@pytest.mark.parametrize("code", [
    "import os; os.rename('src/a.py', '{S}/a.py')",
    "import os; os.replace('src/a.py', '{S}/a.py')",
    "import shutil; shutil.move('src/a.py', '{S}/')",
    "from pathlib import Path; Path('src/a.py').rename('{S}/a.py')",
])
def test_python_rename_source_is_a_target(P, code):
    v = run(pyc(code), P)
    assert v is not None and v.rel == "src/a.py", v


def test_unknown_move_source_after_a_code_link_is_unknown(P):
    v = run(pyc("import os, shutil; os.symlink('{P}/src', '{S}/l'); shutil.move(s, '{S}/n')"), P)
    assert v is not None and v.rel == "?", v


@pytest.mark.parametrize("cmd", [
    pyc("import os; os.rename('{S}/x', '{S}/y')") + "; echo y > {S}/y/a.py",
    pyc("import os; os.symlink('{P}/src', '{S}/l'); os.rename('{S}/x', '{S}/y')") + "; echo y > {S}/y/a.py",
    pyc("import os, shutil; os.makedirs('{S}/d'); os.symlink('{P}/src', '{S}/d/l'); shutil.copytree('{S}/d', '{S}/e')") + "; echo y > {S}/e/l/a.py",
])
def test_plain_moves_and_copies_pass(P, cmd):
    assert run(cmd, P) is None


@pytest.mark.parametrize("code, want", [
    ("import os; os.symlink('/p/src', '/t/l'); os.rename('/t/l', '/t/n')",
     [("/p/src", "/t/l", True), ("/p/src", "/t/n", True)]),
    ("import os; os.link('/p/a.py', '/t/h'); os.replace('/t/h', '/t/k')",
     [("/p/a.py", "/t/h", False), ("/p/a.py", "/t/k", False)]),
    ("import os, shutil; os.symlink('/p/src', '/t/l'); shutil.move('/t/l', '/u')",
     [("/p/src", "/t/l", True), ("/p/src", "/u", True), ("/p/src", "/u/l", True)]),
    ("import os, shutil; os.symlink('../src', '/t/d/l'); shutil.copytree('/t/d', '/u/e', symlinks=True)",
     [("../src", "/t/d/l", True), ("../src", "/u/e/l", True)]),
    ("import os, shutil; os.link('/p/a.py', '/t/h'); shutil.copy('/t/h', '/t/k', follow_symlinks=False)",
     [("/p/a.py", "/t/h", False)]),
    ("import os, shutil; os.symlink('/p/src', '/t/l'); shutil.copy('/t/l', '/t/k')", [("/p/src", "/t/l", True)]),
    ("import os; os.rename('/t/l', '/t/n'); os.symlink('/p/src', '/t/l')", [("/p/src", "/t/l", True)]),
])
def test_links_report_the_new_name_of_a_moved_or_copied_code_link(code, want):
    assert links(code) == want


def test_a_relative_move_source_matches_the_tail_of_an_absolute_link():
    code = "import os; os.symlink('/p/src', '/t/s/l'); os.rename('s/l', 's/n')"
    assert links(code) == [("/p/src", "/t/s/l", True), ("/p/src", "s/n", True)]


def test_moves_that_multiply_a_code_link_become_unreadable():
    moves = "".join("shutil.move('d', 'd/m" + str(i) + "'); " for i in range(8))
    got = links("import os, shutil; os.symlink('/p/src', 'd/l'); " + moves)
    assert ("?", "?", True) in got and len(got) <= guard_tools._MOVED_CAP + 2, len(got)


def test_aliased_call_inside_run_text_is_read(P):
    v = run(pyc("import os as o; exec(\\\"o.remove('src/a.py')\\\")"), P)
    assert v is not None and v.rel.startswith("src"), v


@pytest.mark.parametrize("code", [
    "import os as o; import shutil as o; o.rmtree('src')",
    "import subprocess as o; import os as o; o.remove('src/a.py')",
])
def test_one_alias_for_two_modules_is_unknown(code):
    assert guard_tools.targets(["python3", "-c", code]) == ["?"]


def test_positional_symlinks_true_copytree_keeps_the_link():
    got = links("import os, shutil; os.makedirs('s/d'); os.symlink('/p/src', 's/d/l'); shutil.copytree('s/d', 's/e', True)")
    assert ("/p/src", "s/e/l", True) in got


def test_positional_symlinks_false_copytree_follows_the_link():
    got = links("import os, shutil; os.makedirs('s/d'); os.symlink('/p/src', 's/d/l'); shutil.copytree('s/d', 's/e', False)")
    assert not any(t[1].startswith("s/e") for t in got)


def test_relative_folder_source_matches_an_absolute_link_below_it():
    got = links("import os, shutil; os.symlink('/p/src', '/p/s/l'); shutil.move('s', 't')")
    assert ("/p/src", "t/l", True) in got


def test_pax_archive_given_as_its_own_unknown_word_is_unknown():
    assert guard_tools.targets(["pax", "-w", "-f", "$o", "src"]) == ["?"]


def test_copytree_keyword_in_third_place_is_not_positional_symlinks():
    got = links("import os, shutil; os.makedirs('s/d'); os.symlink('/p/src', 's/d/l'); shutil.copytree('s/d', 's/e', dirs_exist_ok=True)")
    assert got == [("/p/src", "s/d/l", True)]


def test_unknown_move_source_is_unknown(P):
    v = run(pyc("import shutil; shutil.move(x, '{S}/b')"), P)
    assert v is not None and v.rel == "?", v


# #1286: a shell mv, or a cp/rsync that keeps links, run from interpreter code keeps the link's alias


def copies(argv):
    guard_tools.targets(argv)
    return guard_tools.copies()


@pytest.mark.parametrize("code", [
    "import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {S}/d {S}/e')",
    "import os; os.system('ln -s {P}/src {S}/d; mv {S}/d {S}/e')",
    "import os; os.system('ln -s {P}/src {S}/d'); os.system('mv {S}/d {S}/e')",
    "import os, subprocess; os.symlink('{P}/src', '{S}/d'); subprocess.run(['mv', '{S}/d', '{S}/e'])",
    "import os, subprocess; os.symlink('{P}/src', '{S}/d'); subprocess.run(['mv', 'd', 'e'], cwd='{S}')",
    "import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {S}/d {S}/b'); os.rename('{S}/b', '{S}/e')",
    "import os; os.symlink('{P}/src', '{S}/d'); os.rename('{S}/d', '{S}/b'); os.system('mv {S}/b {S}/e')",
])
def test_shell_move_run_from_code_keeps_a_code_link_alias(P, code):
    v = run(pyc(code) + "; echo y > {S}/e/a.py", P)
    assert v is not None and v.rel.startswith("src"), v


@pytest.mark.parametrize("code, write", [
    ("import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {S}/d {S}/a')", "{S}/a/d/a.py"),
    ("import os; os.symlink('{P}/src', '{S}/d'); os.system('mv -t {S}/a {S}/d')", "{S}/a/d/a.py"),
    ("import os; os.symlink('{P}/src', '{S}/a/d'); os.system('mv {S}/a {S}/f')", "{S}/f/d/a.py"),
])
def test_shell_move_into_a_folder_or_of_a_folder_keeps_a_code_link_alias(P, code, write):
    v = run(pyc(code) + "; echo y > " + write, P)
    assert v is not None and v.rel.startswith("src"), v


def test_write_in_the_same_code_after_a_shell_move_is_judged_at_its_source(P):
    v = run(pyc("import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {S}/d {S}/e'); open('{S}/e/a.py', 'w')"), P)
    assert v is not None and v.rel.startswith("src"), v


@pytest.mark.parametrize("cmd", [
    "ruby -e \"File.symlink('{P}/src', '{S}/d'); system('mv {S}/d {S}/e')\"",
    "ruby -e 'File.symlink(\"{P}/src\", \"{S}/d\"); `mv {S}/d {S}/e`'",
    "perl -e \"symlink('{P}/src', '{S}/d'); system('mv {S}/d {S}/e')\"",
    "node -e \"require('fs').symlinkSync('{P}/src', '{S}/d'); require('child_process').execSync('mv {S}/d {S}/e')\"",
])
def test_shell_move_run_from_other_languages_keeps_a_code_link_alias(P, cmd):
    v = run(cmd + "; echo y > {S}/e/a.py", P)
    assert v is not None and v.rel.startswith("src"), v


@pytest.mark.parametrize("code", [
    "import os; os.symlink('{P}/src', '../a/d'); os.system('mv {P}/{S}/a/d {P}/{S}/a/e')",
    "import os; os.symlink('{P}/src', '{P}/{S}/a/d'); os.system('mv ../a/d ../a/e')",
])
def test_shell_move_and_link_spelled_with_leading_dotdot_keep_the_alias(P, code):
    v = run("cd {P}/{S}/a; " + pyc(code) + "; echo y > {P}/{S}/a/e/a.py", P)
    assert v is not None and v.rel.startswith("src"), v


@pytest.mark.parametrize("code", [
    "import os; os.system('mv {S}/a {S}/f')",
    "import subprocess; subprocess.run(['mv', '{S}/a', '{S}/f'])",
])
def test_shell_move_run_from_code_of_a_folder_holding_a_shell_link_is_an_alias(P, code):
    v = run("ln -s \"{P}/src\" {S}/a/d; " + pyc(code) + "; echo y > {S}/f/d/a.py", P)
    assert v is not None, v


@pytest.mark.parametrize("cmd", [
    pyc("import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {S}/d {S}/e')") + "; echo y > {S}/z.txt",
    pyc("import os; os.system('mv {S}/x {S}/y')") + "; echo y > {S}/y/a.py",
    pyc("import os; os.system('mv {S}/d {S}/e'); os.symlink('{P}/src', '{S}/d')") + "; echo y > {S}/e/a.py",
    "ln -s \"{P}/src\" {S}/l; " + pyc("import os; os.system('mv {S}/a {S}/f')") + "; echo y > {S}/f/b/x.txt",
])
def test_shell_moves_run_from_code_that_carry_no_link_pass(P, cmd):
    assert run(cmd, P) is None


@pytest.mark.parametrize("code, want", [
    ("import os; os.symlink('/p/src', '/t/l'); os.system('mv /t/l /u')",
     [("/p/src", "/t/l", True), ("/p/src", "/u", True), ("/p/src", "/u/l", True)]),
    ("import os; os.system('ln -s /p/src /t/l; mv /t/l /u')",
     [("/p/src", "/t/l", True), ("/p/src", "/u", True), ("/p/src", "/u/l", True)]),
    ("import subprocess; subprocess.run(['ln', '-s', '/p/src', 'l'], cwd='/t'); subprocess.run(['mv', 'l', 'n'], cwd='/t')",
     [("/p/src", "/t/l", True), ("/p/src", "/t/n", True), ("/p/src", "/t/n/l", True)]),
    ("import os; os.system('mv /t/l /t/n'); os.symlink('/p/src', '/t/l')", [("/p/src", "/t/l", True)]),
])
def test_links_report_the_new_name_of_a_code_link_a_shell_move_took(code, want):
    assert links(code) == want


@pytest.mark.parametrize("argv, want", [
    (["python3", "-c", "import os; os.system('mv a b')"], [("a", "b", True)]),
    (["python3", "-c", "import os; os.system('mv a b d')"], [("a", "d", True), ("b", "d", True)]),
    (["python3", "-c", "import os; os.system('mv -t d a b')"], [("a", "d", True), ("b", "d", True)]),
    (["python3", "-c", "import subprocess; subprocess.run(['mv', 'a', 'b'], cwd='/w')"], [("/w/a", "/w/b", True)]),
    (["python3", "-c", "import os; os.system('cp -a a b; cp a c; cp -R d e; rsync -a f g; rsync f h')"],
     [("a", "b", True), ("d", "e", True), ("f", "g", True)]),
    (["python3", "-c", "import os; os.system('cd /w && mv a /x/b')"], [("?", "/x/b", True)]),
    (["ruby", "-e", "system('mv a b')"], [("a", "b", True)]),
    (["perl", "-e", "`mv a b`"], [("a", "b", True)]),
    (["git", "-c", "alias.m=!mv a b", "m"], []),
])
def test_copies_report_shell_moves_and_link_keeping_copies_run_from_code(argv, want):
    assert copies(argv) == want


@pytest.mark.parametrize("code, write", [
    ("import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {P}/{S}/d {P}/{S}/e')", "{S}/e/a.py"),
    ("import os; os.symlink('{P}/src', '{S}/d'); os.system('cd /tmp && mv {P}/{S}/d {P}/{S}/e')", "{S}/e/a.py"),
    ("import os, subprocess; os.symlink('{P}/src', '{S}/d'); subprocess.run(['mv', 'd', 'e'], cwd='{P}/{S}')", "{S}/e/a.py"),
    ("import os; os.symlink('{P}/src', '{S}/a/d'); os.system('mv {P}/{S}/a {P}/{S}/f')", "{S}/f/d/a.py"),
    ("import os; os.symlink('{P}/src', '{S}/d'); os.rename('{P}/{S}/d', '{P}/{S}/e')", "{S}/e/a.py"),
])
def test_absolute_move_of_a_link_made_by_a_relative_path_keeps_its_alias(P, code, write):
    v = run(pyc(code) + "; echo y > " + write, P)
    assert v is not None and v.rel.startswith("src"), v


@pytest.mark.parametrize("code, write", [
    ("import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {S}/d* {S}/e')", "{S}/e/a.py"),
    ("import os; os.symlink('{P}/src', '{S}/a/d'); os.system('mv {S}/a/* {S}/f')", "{S}/f/d/a.py"),
    ("import os; os.symlink('{P}/src', '{S}/a/d'); os.system('mv {S}/[a] {S}/f')", "{S}/f/d/a.py"),
    ("import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {P}/{S}/d* {P}/{S}/e')", "{S}/e/a.py"),
    ("import os; os.symlink('{P}/src', '{P}/{S}/d'); os.system('mv {S}/d* {S}/e')", "{S}/e/a.py"),
])
def test_shell_glob_move_run_from_code_keeps_a_code_link_alias(P, code, write):
    v = run(pyc(code) + "; echo y > " + write, P)
    assert v is not None and v.rel.startswith("src"), v


def test_move_spelled_in_another_case_keeps_a_code_link_alias(P):
    v = run(pyc("import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {S}/D {S}/e')") + "; echo y > {S}/e/a.py", P)
    assert v is not None and v.rel.startswith("src"), v


@pytest.mark.parametrize("code", [
    "import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {P}/{S}/x {P}/{S}/y')",
    "import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {P}/{S}/a/b {P}/{S}/y')",
    "import os; os.symlink('{P}/src', '{S}/d'); os.system('mv {S}/x* {S}/y')",
    "import os; os.symlink('{P}/src', '{S}/a/d'); os.system('mv {S}/a/*.log {S}/y')",
])
def test_absolute_and_glob_moves_of_paths_holding_no_link_pass(P, code):
    assert run(pyc(code) + "; echo y > {S}/y/a.py", P) is None


@pytest.mark.parametrize("move", [
    "mv {S}/a/* {S}/g",
    "mv {S}/a/* {S}/g/",
    "mv {S}/a/d* {S}/g",
    "python3 -c \"import os; os.system('mv {S}/a/* {S}/g')\"",
    "python3 -c \"import subprocess; subprocess.run('mv {S}/a/* {S}/g', shell=True)\"",
])
def test_glob_move_of_a_link_made_by_the_outer_shell_keeps_its_alias(P, move):
    v = run('ln -s "{P}/src" {S}/a/d; ' + move + "; echo y > {S}/g/d/a.py", P)
    assert v is not None and v.rel == "?", v  # the moved link has an unknown source


@pytest.mark.parametrize("cmd", [
    'mkdir -p {S}/bb; ln -s "{P}/src" {S}/a/d; mv {S}/b* {S}/g; echo y > {S}/g/x.txt',
    'ln -s "{P}/src" {S}/l; mv {S}/a/* {S}/g; echo y > {S}/g/b/x.txt',
])
def test_glob_move_matching_no_link_of_the_call_passes(P, cmd):
    assert run(cmd, P) is None
