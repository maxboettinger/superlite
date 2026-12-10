"""#1811: a script's own `run`/`call` is no subprocess call, and a subprocess block names the script line of the call."""
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

from guard_judge import main  # noqa: E402

W = "Unresolved word: ? (from python3: subprocess program is not a string literal)"
RUN = "python3 .superlite/scratch/repro.py d > .superlite/scratch/out 2>&1"


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", ".superlite/scratch"):
        (p / d).mkdir(parents=True)
    (p / ".superlite/scratch/m.py").write_text("import subprocess\n\n\ndef run(c):\n    subprocess.run(c)\n")
    return str(p)


def _main(P, tmp_path, monkeypatch, capsys, cmd):
    for v in ("SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_GUARD_NONCE", "SUPERLITE_GUARD_SECONDS", "NODE_OPTIONS"):
        monkeypatch.delenv(v, raising=False)
    sd = tmp_path / "sd"
    sd.mkdir(exist_ok=True)
    hook = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": P}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
    code = main(["--mode", "active", "--project", P, "--sd", str(sd)])
    log = sd / "incidents.jsonl"
    rows = [json.loads(x) for x in log.read_text().splitlines() if x.strip()] if log.exists() else []
    assert not [r for r in rows if r.get("kind") == "guard-error"], rows
    return code, capsys.readouterr().err


def _script(P, tmp_path, monkeypatch, capsys, code):
    Path(P, ".superlite/scratch/repro.py").write_text(code)
    return _main(P, tmp_path, monkeypatch, capsys, RUN)


def _passes(P, tmp_path, monkeypatch, capsys, code):
    rc, err = _script(P, tmp_path, monkeypatch, capsys, code)
    assert rc == 0, err


def _call_lines(err):
    return [x for x in err.splitlines() if x.startswith("Subprocess call:")]


def _blocks(err, call, word=W):
    lines = err.splitlines()
    i = lines.index(f"Subprocess call: {call}")
    assert lines[i + 1] == word, err


def test_def_run_passes(P, tmp_path, monkeypatch, capsys):
    _passes(P, tmp_path, monkeypatch, capsys, "import sys\n\n\ndef run(d):\n    print(d)\n\n\nrun(sys.argv[1])\n")


def test_def_call_passes(P, tmp_path, monkeypatch, capsys):
    _passes(P, tmp_path, monkeypatch, capsys, "def call(a):\n    return a\n\n\nprint(call(1))\n")


def test_method_and_async_def_pass(P, tmp_path, monkeypatch, capsys):
    _passes(P, tmp_path, monkeypatch, capsys,
            "class R:\n    def run(self, d):\n        return d\n\n\nasync def call(x):\n    return x\n\n\nprint(R().run(input()))\n")


@pytest.mark.parametrize("head", ["from m import run\n", "from invoke import run\n", "import os\nfrom m import run\n"])
def test_imported_run_blocks(P, tmp_path, monkeypatch, capsys, head):
    rc, err = _script(P, tmp_path, monkeypatch, capsys, head + "run(input())\n")
    assert rc == 2, err
    _blocks(err, f".superlite/scratch/repro.py:{head.count(chr(10)) + 1}: run(input())")


def test_method_run_does_not_exempt_bare_run(P, tmp_path, monkeypatch, capsys):
    rc, err = _script(P, tmp_path, monkeypatch, capsys,
                      "class R:\n    def run(self, d):\n        return d\n\n\nrun(input())\n")
    assert rc == 2, err
    _blocks(err, ".superlite/scratch/repro.py:6: run(input())")


def test_def_with_dynamic_rebind_blocks(P, tmp_path, monkeypatch, capsys):
    rc, err = _script(P, tmp_path, monkeypatch, capsys,
                      "import subprocess\n\n\ndef run(d):\n    print(d)\n\n\nglobals()['run'] = subprocess.run\nrun(input())\n")
    assert rc == 2, err


def test_wide_def_spacing_names_actual_call(P, tmp_path, monkeypatch, capsys):
    rc, err = _script(P, tmp_path, monkeypatch, capsys,
                      "from subprocess import run\n\n\ndef" + " " * 20 + "run(d):\n    print(d)\n\n\nrun(input())\n")
    assert rc == 2, err
    _blocks(err, ".superlite/scratch/repro.py:8: run(input())")


def test_subprocess_import_still_blocks(P, tmp_path, monkeypatch, capsys):
    rc, err = _script(P, tmp_path, monkeypatch, capsys, "from subprocess import run\nrun(input())\n")
    assert rc == 2, err
    _blocks(err, ".superlite/scratch/repro.py:2: run(input())")


def test_def_and_subprocess_import_blocks(P, tmp_path, monkeypatch, capsys):
    rc, err = _script(P, tmp_path, monkeypatch, capsys,
                      "from subprocess import run\n\n\ndef run(d):\n    print(d)\n\n\nrun(input())\n")
    assert rc == 2, err
    assert W in err.splitlines(), err


@pytest.mark.parametrize("head", ["from subprocess import *\n\n\ndef run(d):\n    print(d)\n\n\n",
                                  "def run(d):\n    print(d)\n\n\nrun = subprocess.getoutput\n"])
def test_other_binding_still_blocks(P, tmp_path, monkeypatch, capsys, head):
    rc, err = _script(P, tmp_path, monkeypatch, capsys, head + "run(input())\n")
    assert rc == 2, err


def test_unbound_run_blocks(P, tmp_path, monkeypatch, capsys):
    rc, err = _script(P, tmp_path, monkeypatch, capsys, "run(input())\n")
    assert rc == 2, err
    _blocks(err, ".superlite/scratch/repro.py:1: run(input())")


def test_direct_call_line_named(P, tmp_path, monkeypatch, capsys):
    rc, err = _script(P, tmp_path, monkeypatch, capsys, "import subprocess\ncmd = input().split()\nsubprocess.run(cmd)\n")
    assert rc == 2, err
    _blocks(err, ".superlite/scratch/repro.py:3: subprocess.run(cmd)")


def test_wrapper_inner_call_named(P, tmp_path, monkeypatch, capsys):
    rc, err = _script(P, tmp_path, monkeypatch, capsys,
                      "import subprocess\n\n\ndef run(c):\n    return subprocess.run(c)\n\n\nrun(input().split())\n")
    assert rc == 2, err
    _blocks(err, ".superlite/scratch/repro.py:5: return subprocess.run(c)")


def test_argument_cause_line_named(P, tmp_path, monkeypatch, capsys):
    rc, err = _script(P, tmp_path, monkeypatch, capsys, 'import subprocess\nsubprocess.run(["cp", "a", input()])\n')
    assert rc == 2, err
    _blocks(err, '.superlite/scratch/repro.py:2: subprocess.run(["cp", "a", input()])',
            "Unresolved word: ? (from python3: subprocess argument 3 is not a string literal)")


def test_inline_code_line_named(P, tmp_path, monkeypatch, capsys):
    rc, err = _main(P, tmp_path, monkeypatch, capsys, "python3 -c 'import subprocess; subprocess.run(input())'")
    assert rc == 2, err
    _blocks(err, "line 1: import subprocess; subprocess.run(input())")


def test_long_line_cut(P, tmp_path, monkeypatch, capsys):
    rc, err = _script(P, tmp_path, monkeypatch, capsys, 'import subprocess\nsubprocess.run(input() + "' + "x" * 90 + '")\n')
    assert rc == 2, err
    [line] = _call_lines(err)
    assert len(line.split("repro.py:2: ", 1)[1]) <= 80, line


def test_write_block_has_no_call_line(P, tmp_path, monkeypatch, capsys):
    rc, err = _main(P, tmp_path, monkeypatch, capsys, "printf x > src/a.py")
    assert rc == 2, err
    assert not _call_lines(err), err


ARGV = "subprocess.run(input(), cwd=sys.argv[1])"


def test_inline_code_line_keeps_argv_text(P, tmp_path, monkeypatch, capsys):
    rc, err = _main(P, tmp_path, monkeypatch, capsys, f"python3 -c 'import subprocess,sys; {ARGV}' echo")
    assert rc == 2, err
    _blocks(err, f"line 1: import subprocess,sys; {ARGV}")


def test_script_file_line_keeps_argv_text(P, tmp_path, monkeypatch, capsys):
    Path(P, ".superlite/scratch/repro.py").write_text(f"import subprocess, sys\n{ARGV}\n")
    rc, err = _main(P, tmp_path, monkeypatch, capsys, "python3 .superlite/scratch/repro.py echo")
    assert rc == 2, err
    _blocks(err, f".superlite/scratch/repro.py:2: {ARGV}")


def test_heredoc_line_keeps_argv_text(P, tmp_path, monkeypatch, capsys):
    rc, err = _main(P, tmp_path, monkeypatch, capsys, f"python3 - echo <<'EOF'\nimport subprocess, sys\n{ARGV}\nEOF")
    assert rc == 2, err
    _blocks(err, f"line 2: {ARGV}")


OWN = "import subprocess, sys\n\n\ndef run(d):\n    print(d)\n\n\n"


def test_decorated_def_blocks(P, tmp_path, monkeypatch, capsys):
    rc, err = _script(P, tmp_path, monkeypatch, capsys,
                      "import subprocess\n\n\ndef sp(f):\n    return subprocess.run\n\n\n@sp\ndef run(d):\n    print(d)\n\n\nrun(input())\n")
    assert rc == 2, err


@pytest.mark.parametrize("rebind", ["sys.modules[__name__].run = subprocess.run\n",
                                    "import __main__\n__main__.run = subprocess.run\n",
                                    "run.__globals__['run'] = subprocess.run\n"])
def test_def_with_module_object_rebind_blocks(P, tmp_path, monkeypatch, capsys, rebind):
    rc, err = _script(P, tmp_path, monkeypatch, capsys, OWN + rebind + "run(input())\n")
    assert rc == 2, err


@pytest.mark.parametrize("code", ["import subprocess\n\n\nclass run(subprocess.Popen):\n pass\n\n\nrun(input())\n",
                                  "import subprocess\n\n\ndef run(c, f=subprocess.run):\n    return f(c)\n\n\nrun(input())\n",
                                  "import subprocess\n\n\ndef run(d):\n    print(d)\n\n\nrun(input())\n"])
def test_own_name_with_subprocess_in_code_blocks(P, tmp_path, monkeypatch, capsys, code):
    rc, err = _script(P, tmp_path, monkeypatch, capsys, code)
    assert rc == 2, err
    assert _call_lines(err), err
