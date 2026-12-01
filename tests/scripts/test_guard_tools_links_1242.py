"""#1242: guard_tools reports each link interpreter code makes as (source, destination, symbolic)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

import guard_tools  # noqa: E402


def made(words):
    guard_tools.targets(words)
    return guard_tools.links()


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


def py(code):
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
    assert UNKNOWN in py(code)
    assert guard_tools.makes_link() is True


@pytest.mark.parametrize("hidden", [
    "from os import link as l; l('x', 'y')",
    "f = os.link; f('x', 'y')",
    "os.system('cp -a x y')",
])
def test_a_readable_link_does_not_hide_an_unreadable_one(hidden):
    got = py(f"import os\nos.symlink('/p/a', '/t/a')\n{hidden}")
    assert ("/p/a", "/t/a", True) in got and UNKNOWN in got


def test_an_exempt_link_does_not_hide_an_unreadable_one():
    got = py("import os, shutil\nshutil.copytree('a', 'b', symlinks=True)\nf = os.link\nf('x', 'y')")
    assert got == [("x", "y", False), UNKNOWN]


L = ".superlite/scratch/l"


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
    assert guard_tools.makes_link() is True and got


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
    assert py(code) == want


@pytest.mark.parametrize("name", ["ensureSymlink", "ensureLink", "createSymlink", "createLink",
                                  "ensureSymlinkSync", "ensureLinkSync", "createSymlinkSync", "createLinkSync"])
def test_fs_extra_links_name_their_destination_as_a_target(name):
    assert guard_tools.targets(["node", "-e", f"fse.{name}('/p/a', '/t/l')"]) == ["/t/l"]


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
    assert UNKNOWN in py(code)
    assert guard_tools.makes_link() is True


@pytest.mark.parametrize("code", [
    "from os import (path, sep)",
    "from os import (\n    path,\n    sep,\n)\nprint(path, sep)",
    "from os import (\n    readlink, unlink)\nlink = 1",
])
def test_parenthesised_import_without_link_functions_is_no_link(code):
    assert py(code) == []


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
    assert guard_tools.makes_link() is True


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
    assert guard_tools.makes_link() is True


@pytest.mark.parametrize("code", [
    "ln = 1; puts ln",
    "include FileUtils\nln = 1\nputs 'ln a b'",
    "include FileUtils; x.ln_s(a, b); y = :ln_s",
])
def test_ruby_non_calls_are_no_link(code):
    assert made(["ruby", "-e", code]) == []
