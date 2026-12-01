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
