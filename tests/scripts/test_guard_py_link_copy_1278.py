"""#1278: a link the shell or another code block made, then copied by Python with links kept or moved, is an alias at the copy."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

import guard_judge  # noqa: E402
import guard_tools  # noqa: E402
from guard_judge import judge  # noqa: E402

S = ".superlite/scratch"
PRE = "ln -s \"{P}/src\" {S}/l; mkdir -p {S}/d; ln -s \"{P}/src\" {S}/d/l; "


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", S + "/a/b"):
        (p / d).mkdir(parents=True)
    (p / "src" / "a.py").write_text("x = 1\n")
    return str(p)


def run(cmd, P):
    return judge(cmd.format(P=P, S=S), P, P, "active")


def pyc(code):
    return 'python3 -c "' + code + '"'


@pytest.mark.parametrize("code, write", [
    ("import shutil; shutil.copy('{S}/l', '{S}/n', follow_symlinks=False)", "{S}/n/a.py"),
    ("import shutil; shutil.copy2('{S}/l', '{S}/n', follow_symlinks=False)", "{S}/n/a.py"),
    ("import shutil; shutil.copyfile('{S}/l', '{S}/n', follow_symlinks=False)", "{S}/n/a.py"),
    ("import shutil; shutil.copytree('{S}/d', '{S}/e', symlinks=True)", "{S}/e/l/a.py"),
    ("import shutil; shutil.copy('{S}/l', '{S}/a', follow_symlinks=False)", "{S}/a/l/a.py"),
    ("import os; os.rename('{S}/d', '{S}/e')", "{S}/e/l/a.py"),
    ("import shutil; shutil.move('{S}/d', '{S}/e')", "{S}/e/l/a.py"),
    ("from pathlib import Path; Path('{S}/d').rename('{S}/e')", "{S}/e/l/a.py"),
    ("import shutil; shutil.copytree(x, '{S}/e', symlinks=True)", "{S}/e/l/a.py"),
])
def test_python_copy_or_move_of_a_shell_link_is_an_alias(P, code, write):
    v = run(PRE + pyc(code) + "; echo y > " + write, P)
    assert v is not None, v


def test_copy_of_another_code_blocks_link_is_an_alias(P):
    cmd = (pyc("import os; os.symlink('{P}/src', '{S}/l')") + "; "
           + pyc("import shutil; shutil.copy('{S}/l', '{S}/n', follow_symlinks=False)") + "; echo y > {S}/n/a.py")
    v = run(cmd, P)
    assert v is not None, v


def test_write_in_the_same_code_after_the_copy_is_judged(P):
    v = run(PRE + pyc("import shutil; shutil.copytree('{S}/d', '{S}/e', symlinks=True); open('{S}/e/l/a.py', 'w')"), P)
    assert v is not None, v


def test_shell_mv_of_a_folder_holding_a_link_is_an_alias(P):
    v = run(PRE + "mv {S}/d {S}/e; echo y > {S}/e/l/a.py", P)
    assert v is not None, v


def test_shell_mv_into_an_existing_folder_is_an_alias(P):
    v = run(PRE + "mv {S}/d {S}/a; echo y > {S}/a/d/l/a.py", P)
    assert v is not None, v


@pytest.mark.parametrize("cmd", [
    "mv -t {S}/a {S}/d; echo y > {S}/a/d/l/a.py",
    "mv {S}/l {S}/n; echo y > {S}/n/a.py",
    pyc("import shutil; shutil.move('{S}/d', '{S}/e'); shutil.move('{S}/e', '{S}/f')") + "; echo y > {S}/f/l/a.py",
    pyc("from pathlib import Path; p = Path('{S}/d'); p.replace('{S}/e')") + "; echo y > {S}/e/l/a.py",
])
def test_further_moves_of_a_link_are_aliases(P, cmd):
    v = run(PRE + cmd, P)
    assert v is not None, v


def test_copy_by_a_script_file_of_this_session_is_an_alias(P, monkeypatch):
    monkeypatch.setattr(guard_judge, "_session_written", lambda real, ctx: True)
    Path(P, S, "c.py").write_text(f"import shutil\nshutil.copytree('{S}/d', '{S}/e', symlinks=True)\n")
    v = run(PRE + "python3 {S}/c.py; echo y > {S}/e/l/a.py", P)
    assert v is not None, v


@pytest.mark.parametrize("cmd", [
    "ln -s a/x.txt {S}/f; " + pyc("import shutil; shutil.copy('{S}/f', '{S}/g')") + "; echo y > {S}/g",
    pyc("import shutil; shutil.copytree('{S}/a', '{S}/c', symlinks=True)") + "; echo y > {S}/c/b/x.txt",
    "ln -s \"{P}/src\" {S}/l; " + pyc("import shutil; shutil.copytree('{S}/a', '{S}/c', symlinks=True)") + "; echo y > {S}/c/b/x.txt",
])
def test_copies_that_keep_no_link_of_the_call_pass(P, cmd):
    assert run(cmd, P) is None


@pytest.mark.parametrize("cmd", [
    "ln -s \"{P}/src\" {S}/l; mv {S}/a {S}/c; echo y > {S}/c/b/x.txt",
    "ln -s \"{P}/src\" {S}/l; " + pyc("import tempfile, os; fd, t = tempfile.mkstemp(dir='{S}'); os.replace(t, '{S}/out')") + "; echo y > {S}/out",
])
def test_moves_that_keep_no_link_of_the_call_pass(P, cmd):
    assert run(cmd, P) is None


def test_copies_reports_python_copies_and_moves():
    guard_tools.targets(["python3", "-c", "import shutil, os; shutil.move('a', 'b'); shutil.copytree('c', 'd', symlinks=True); os.rename('e', 'f'); shutil.copy('g', 'h')"])
    assert guard_tools.copies() == [("a", "b", True), ("c", "d", False), ("e", "f", False)]


def test_copies_keeps_call_order_across_path_and_module_calls():
    guard_tools.targets(["python3", "-c", "import shutil; from pathlib import Path; shutil.move('a', 'b'); Path('c').rename('d')"])
    assert guard_tools.copies() == [("a", "b", True), ("c", "d", False)]
    guard_tools.targets(["ls"])
    assert guard_tools.copies() == []


def test_too_many_copies_are_one_unread_record():
    guard_tools.targets(["python3", "-c", "import os; " + "; ".join(f"os.rename('a{i}', 'b{i}')" for i in range(257))])
    assert guard_tools.copies() == [("?", "?", False)]
