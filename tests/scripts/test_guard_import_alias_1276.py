"""#1276: Python function aliases, module rebinding and dynamic imports are read like the module call they reach."""
import ast
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

import guard_tools  # noqa: E402
from guard_judge import judge  # noqa: E402

S = ".superlite/scratch"


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", S):
        (p / d).mkdir(parents=True)
    (p / "src" / "a.py").write_text("x = 1\n")
    return str(p)


def run(cmd, P):
    return judge(cmd.format(P=P, S=S), P, P, "active")


def pyc(code):
    return 'python3 -c "' + code + '"'


def py(code):
    return guard_tools.targets(["python3", "-c", code])


@pytest.mark.parametrize("code, want", [
    ("from os import remove as r; r('src/a.py')", ["src/a.py"]),
    ("from shutil import rmtree as r; r('src')", ["src"]),
    ("from os import rename as mv; mv('src/a.py', '/tmp/x')", ["src/a.py", "/tmp/x"]),
    ("from subprocess import run as go; go(['rm', '-rf', 'src'])", ["src"]),
    ("from os import (remove as r,\n    getcwd)\nr('src/a.py')", ["src/a.py"]),
    ("from os import getcwd, unlink as u; u('src/a.py')", ["src/a.py"]),
    ("from pathlib import Path as Q; Q('src/a.py').unlink()", ["src/a.py"]),
    ("import os; o = os; o.remove('src/a.py')", ["src/a.py"]),
    ("import shutil; s = shutil; s.rmtree('src')", ["src"]),
    ("import os; o = os.remove; o('src/a.py')", ["src/a.py"]),
    ("import os as m; n = m; n.unlink('src/a.py')", ["src/a.py"]),
    ("__import__('os').remove('src/a.py')", ["src/a.py"]),
    ("import importlib; importlib.import_module('shutil').rmtree('src')", ["src"]),
    ("from importlib import import_module; import_module('os').remove('src/a.py')", ["src/a.py"]),
    ("m = __import__('os'); m.remove('src/a.py')", ["src/a.py"]),
    ("import importlib; sh = importlib.import_module('shutil'); sh.rmtree('src')", ["src"]),
])
def test_alias_rebinding_and_literal_import_are_read_like_the_module(code, want):
    assert py(code) == want


@pytest.mark.parametrize("code", [
    "__import__(x).remove('src/a.py')",
    "import importlib; importlib.import_module(name).rmtree('src')",
    "import importlib; m = importlib.import_module(n); m.remove('a')",
    "__import__('os', None, None, ['remove']).remove('a')",
])
def test_dynamic_import_of_an_unread_module_is_unknown(code):
    assert "?" in py(code)


@pytest.mark.parametrize("code", [
    "from os import remove as r; from shutil import rmtree as r; r('src')",
    "import os, shutil; o = os; o = shutil; o.rmtree('src')",
])
def test_one_name_for_two_targets_is_unknown(code):
    assert py(code) == ["?"]


@pytest.mark.parametrize("code, want", [
    ("from os import remove as r; r('src/a.py')", "src/a.py"),
    ("import os; o = os; o.remove('src/a.py')", "src/a.py"),
    ("__import__('shutil').rmtree('src')", "src"),
    ("import os; f = os.unlink; f('src/a.py')", "src/a.py"),
])
def test_guard_blocks_aliased_writes(P, code, want):
    v = run(pyc(code), P)
    assert v is not None and v.rel.startswith(want), v


@pytest.mark.parametrize("code", [
    "from os import remove as r; r('{S}/x')",
    "from os.path import join as j; print(j('src', 'a.py'))",
    "import os; o = os; print(o.getcwd())",
    "import os; o = os.remove; o('{S}/x')",
    "__import__('os').remove('{S}/x')",
    "import json as j; d = j.loads('1'); print(d)",
    "from os import getcwd as cwd; print(cwd())",
    "import sys; a = sys.argv; print(a)",
])
def test_harmless_aliases_pass(P, code):
    assert run(pyc(code), P) is None


def test_binding_sites_stay_and_the_rewritten_code_still_parses():
    code = ("from os import (remove as r)\nimport os as o\nn = o\n"
            "def r(x):\n    pass\nclass n(object):\n    pass\nr('a'); n.getcwd()\n")
    out, clash = guard_tools._unaliased(code)
    assert clash is False
    ast.parse(out)
    for kept in ("(remove as r)", "import os as o", "n = o", "def r(x)", "class n(object)", "os.remove('a'); os.getcwd()"):
        assert kept in out


def test_a_long_alias_chain_is_unknown_and_quick():
    code = "import os\na0 = os\n" + "".join(f"a{i} = a{i - 1}.x\n" for i in range(1, 1500)) + "a1499.y()\n"
    start = time.monotonic()
    assert py(code) == ["?"]
    assert time.monotonic() - start < 5
