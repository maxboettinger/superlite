"""#1503, #1423: a `?` that script code yields names its script line; an imported module's extract() is no archive call."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

import guard_tools  # noqa: E402


def py(code):
    ts = guard_tools.targets(["python3", "-c", code])
    return ts, guard_tools.unresolved()


def test_write_of_function_result_names_its_line():
    assert py('import os\nd = f()\nopen(os.path.join(d, "x"), "w")\n') == (["?"], 'script line 3: open(os.path.join(d, "x"), "w")')


def test_multiline_call_names_its_first_line():
    assert py('import os\nopen(\n    os.path.join(f(), "x"),\n    "w")\n') == (["?"], "script line 2: open(")


def test_path_call_names_its_line():
    assert py('import shutil\nshutil.copy("a", d)\n') == (["?"], 'script line 2: shutil.copy("a", d)')


def test_method_write_names_its_line():
    assert py('from pathlib import Path\n\nPath(f()).write_text("x")\n') == (["?"], 'script line 3: Path(f()).write_text("x")')


def test_js_write_names_its_line():
    ts = guard_tools.targets(["node", "-e", 'const fs = require("fs");\n  fs.writeFileSync(p, "x");\n'])
    assert (ts, guard_tools.unresolved()) == (["?"], 'script line 2: fs.writeFileSync(p, "x");')


def test_long_line_is_cut_at_80():
    line = 'open(os.path.join(f(), "' + "a" * 100 + '"), "w")'
    assert py("import os\n" + line + "\n") == (["?"], "script line 2: " + line[:80] + "...")


def test_existing_cause_wins_and_keeps_its_text():
    code = 'import subprocess, os\nsubprocess.run([os.environ["X"], "a"])\nopen(f(), "w")\n'
    assert py(code) == (["?"], "subprocess program is not a string literal")


def test_first_line_cause_wins():
    assert py('open(f(), "w")\nopen(g(), "w")\n') == (["?"], 'script line 1: open(f(), "w")')


def test_resolved_target_records_no_cause():
    ts, why = py('open(".superlite/scratch/a.txt", "w")\n')
    assert "?" not in ts and why == ""


@pytest.mark.parametrize("code", [
    "from guard_replay import corpus, decode\nentries, report = decode.extract(decode.read_events(paths), a, b)\n",
    "import decode\ndecode.extract(x)\n",
    "import pkg.decode as d\nd.extractall(q)\n",
    "from pkg import tools as t\nt.extract(q, 'src')\n",
])
def test_extract_on_an_imported_module_is_no_archive_call(code):
    assert py(code) == ([], "")


@pytest.mark.parametrize("code, want", [
    ('import zipfile\nzipfile.ZipFile(a).extractall("src")\n', ["src"]),
    ("import tarfile\nwith tarfile.open(a) as t:\n    t.extractall()\n", ["./"]),
])
def test_archive_extract_keeps_its_target(code, want):
    assert py(code)[0] == want


def test_archive_extract_of_unknown_folder_names_its_line():
    assert py("import tarfile\nt = tarfile.open(a)\nt.extractall(p)\n") == (["?"], "script line 3: t.extractall(p)")


@pytest.mark.parametrize("code", [
    "import decode\ndecode = tarfile.open(a)\ndecode.extractall(p)\n",
    "import decode\nwith tarfile.open(a) as decode:\n    decode.extractall(p)\n",
    "from x import decode\nfor decode in archives:\n    decode.extractall(p)\n",
])
def test_rebound_import_name_is_an_archive_again(code):
    assert py(code)[0] == ["?"]


def test_cause_line_and_excerpt_come_from_the_received_code():
    assert py('from os import (\n path as p,\n)\nopen(p.join(f(), "x"), "w")\n') == (["?"], 'script line 4: open(p.join(f(), "x"), "w")')


def test_cause_line_survives_a_literal_import_spanning_lines():
    code = 'import os\nx = __import__(\n "os"\n)\nopen(os.path.join(f(), "x"), "w")\n'
    assert py(code) == (["?"], 'script line 5: open(os.path.join(f(), "x"), "w")')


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
    assert py(code)[0] == ["?"]


def test_nested_script_line_does_not_mask_an_explicit_cause():
    code = 'import subprocess\nsubprocess.run(["python3", "-c", "open(f(), \'w\')"])\nsubprocess.run([p, "x"])\n'
    assert py(code) == (["?"], "subprocess program is not a string literal")


def test_earliest_script_line_wins_across_call_patterns():
    assert py('from pathlib import Path\nPath(f()).write_text("x")\nopen(g(), "w")\n') == (["?"], 'script line 2: Path(f()).write_text("x")')
