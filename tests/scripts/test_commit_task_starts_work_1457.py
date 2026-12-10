"""#1457: commit_task's import check compiles, never imports, a file whose module-level code starts work."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_commit_pix_v2 import commit, repo_with, task  # noqa: E402
from helpers import SCRIPTS  # noqa: E402
from helpers.run_scripts import write  # noqa: E402

sys.path.insert(0, str(SCRIPTS))
import commit_task  # noqa: E402

REPO = HERE.parent.parent
W = "top-level code starts work: "
G = ' outside if __name__ == "__main__"'


def exp(marker):  # a script that writes marker (an absolute path) when it runs
    return ("import subprocess, sys\nsubprocess.run([sys.executable, \"-c\", "
            + repr(f"open({str(marker)!r}, 'w').write('x')") + "])\n")


EXP_WHY = "compiled only: top-level code starts work: subprocess.run at line 2"

FLAGS = [
    ('import subprocess\nsubprocess.run(["true"])\n', W + "subprocess.run at line 2"),
    ('from subprocess import Popen as P\nx = P(["true"])\n', W + "subprocess.Popen at line 2"),
    ('import os\nos.system("true")\n', W + "os.system at line 2"),
    ("from concurrent.futures import ThreadPoolExecutor\nwith ThreadPoolExecutor(2) as ex:\n    pass\n",
     W + "concurrent.futures.ThreadPoolExecutor at line 2"),
    ("import concurrent.futures as cf\nPOOL = cf.ProcessPoolExecutor()\n",
     W + "concurrent.futures.ProcessPoolExecutor at line 2"),
    ("import threading\nthreading.Thread(target=print).start()\n", W + "threading.Thread at line 2"),
    ("import multiprocessing as mp\np = mp.Pool(2)\n", W + "multiprocessing.Pool at line 2"),
    ("import asyncio\nasync def main():\n    pass\nasyncio.run(main())\n", W + "asyncio.run at line 4"),
    ('import subprocess\nif True:\n    OUT = subprocess.check_output(["true"])\n', W + "subprocess.check_output at line 3"),
    ('import subprocess\nclass C:\n    v = subprocess.run(["true"])\n', W + "subprocess.run at line 3"),
    ('import subprocess\nif __name__ == "__main__":\n    pass\nelse:\n    subprocess.call(["true"])\n',
     W + "subprocess.call at line 5"),
    ('from pathlib import Path\nOUT = Path("r")\nOUT.mkdir(exist_ok=True)\nfrom concurrent.futures import ThreadPoolExecutor\n'
     "with ThreadPoolExecutor(4) as ex:\n    list(ex.map(str, [1]))\n",
     W + "concurrent.futures.ThreadPoolExecutor at line 5"),
    ("def main():\n    pass\nmain()\n", "top-level call main at line 3" + G),
    ('print("hi")\n', "top-level call print at line 1" + G),
    ('import sys\nsys.path.insert(0, ".")\nfrom pathlib import Path\nout = Path("r")\nout.mkdir(exist_ok=True)\n',
     "top-level call out.mkdir at line 5" + G),
    ("import time\ntime.sleep(60)\n", "top-level call time.sleep at line 2" + G),
    ("for n in range(2):\n    print(n)\n", "top-level call print at line 2" + G),
    # decorators and default values run at import
    ("import subprocess\ndef f(rev=subprocess.check_output(['true'])):\n    pass\n",
     W + "subprocess.check_output at line 2"),
    ("import subprocess\ndef deco(x):\n    return lambda f: f\n@deco(subprocess.run(['true']))\ndef g():\n    pass\n",
     W + "subprocess.run at line 4"),
    ("import subprocess\nh = lambda x=subprocess.call(['true']): x\n", W + "subprocess.call at line 2"),
    ("import subprocess\ndef k(*, v=subprocess.getoutput('true')):\n    pass\n", W + "subprocess.getoutput at line 2"),
    # a pool or process built through a context
    ("import multiprocessing\nPOOL = multiprocessing.get_context('spawn').Pool(4)\n",
     W + "multiprocessing.get_context().Pool at line 2"),
    ("import multiprocessing as mp\nmp.get_context().Process(target=print).start()\n",
     W + "multiprocessing.get_context().Process at line 2"),
    # a context held in a name
    ("import multiprocessing\nCTX = multiprocessing.get_context('spawn')\nwith CTX.Pool(4) as p:\n    pass\n",
     W + "multiprocessing.get_context().Pool at line 3"),
    ("import multiprocessing as mp\nctx = mp.get_context()\nPOOL = ctx.Pool(2)\n",
     W + "multiprocessing.get_context().Pool at line 3"),
    # an import in a def body binds nothing at module level
    ("import subprocess as sp\nOUT = sp.check_output(['true'])\ndef f():\n    import json as sp\n",
     W + "subprocess.check_output at line 2"),
]

NONE = [
    "def f():\n    from subprocess import run\nX = run()\n",
    'import subprocess\ndef f():\n    subprocess.run(["true"])\n',
    'import subprocess\nif __name__ == "__main__":\n    subprocess.run(["true"])\n    main()\n',
    "import threading\n_LOCK = threading.Lock()\n",
    "import multiprocessing\nCTX = multiprocessing.get_context('spawn')\n",
    'import sys, os, logging, warnings\nsys.path.insert(0, "x")\nos.environ.setdefault("A", "1")\nlogging.basicConfig()\n'
    'warnings.filterwarnings("ignore")\n',
    'PROBES = []\nPROBES.append(dict(a=1))\n__all__ = []\n__all__.extend(["x"])\n',
    '"""doc"""\nimport re\nPAT = re.compile("x")\n',
    'import subprocess\nrunner = lambda: subprocess.run(["true"])\n',
    'import subprocess\n@staticmethod\ndef f(x=1):\n    subprocess.run(["true"])\n',
    "def (:\n",
    "import logging\nlogging.getLogger(__name__).addHandler(logging.NullHandler())\n",
    "import logging\nlog = logging.getLogger(__name__)\nlog.setLevel(logging.INFO)\n",
]


@pytest.mark.parametrize("src,why", FLAGS)
def test_starts_work_flags(tmp_path, src, why):
    p = tmp_path / "m.py"
    p.write_text(src)
    assert commit_task.starts_work(p) == why


@pytest.mark.parametrize("src", NONE)
def test_starts_work_leaves_modules_alone(tmp_path, src):
    p = tmp_path / "m.py"
    p.write_text(src)
    assert commit_task.starts_work(p) is None


def test_starts_work_missing_path(tmp_path):
    assert commit_task.starts_work(tmp_path / "nope.py") is None


def test_superlite_modules_keep_the_import_check():
    for p in [REPO / "src/superlite/workflow/commit_task.py", REPO / "src/superlite/orchestrator/predict.py",  # moved there (W3.9)
            REPO / "src/superlite/testing/pyroots.py", REPO / "src/superlite/core/proc.py",
            REPO / "skills/subagent-driven-development/probes/pack/deep.py"]:
        assert commit_task.starts_work(p) is None, p
    for rel in ("skills/subagent-driven-development/scripts/commit_task.py", "bench/experiments/common.py"):
        assert commit_task.imports_work(rel, REPO) is None, rel


def test_experiment_scripts_are_compiled_only(tmp_path):
    # the bench/experiments shapes at the time of the incident, as fixtures: the live scripts change
    head = ("import sys, tempfile\nfrom pathlib import Path\nsys.path.insert(0, str(Path(__file__).parent))\n"
            "from common import run_claude\n")
    write(tmp_path, "bench/experiments/e4.py",
               "import json, sys\nfrom concurrent.futures import ThreadPoolExecutor\nfrom pathlib import Path\n"
               "sys.path.insert(0, str(Path(__file__).parent))\nfrom common import run_claude\n"
               "OUT = Path(__file__).parent / 'results'\ndef review(m):\n return run_claude(m)\n"
               "with ThreadPoolExecutor(max_workers=4) as ex:\n recs = list(ex.map(review, ['a']))\n")
    write(tmp_path, "bench/experiments/e2.py",
               head + "out = Path(__file__).parent / 'results'\nout.mkdir(exist_ok=True)\n"
               "r = run_claude('p', cwd=Path(tempfile.mkdtemp()))\nprint(r)\n")
    write(tmp_path, "bench/experiments/common.py",
                   "import subprocess\ndef run_claude(p, **kw):\n return subprocess.run(['claude', '-p', p])\n")
    why4 = W + "concurrent.futures.ThreadPoolExecutor at line 9"
    why2 = "top-level call out.mkdir at line 6" + G
    d = tmp_path / "bench/experiments"
    assert commit_task.starts_work(d / "e4.py") == why4
    assert commit_task.starts_work(d / "e2.py") == why2
    assert commit_task.starts_work(d / "common.py") is None
    batch = ["bench/experiments/e4.py", "bench/experiments/e2.py", "bench/experiments/common.py"]
    assert checked(tmp_path, batch) == (
        [], [("skip", batch[0], 0, f"compiled only: {why4}"), ("skip", batch[1], 0, f"compiled only: {why2}")])


def test_import_errors_notes_compiled_only(tmp_path, monkeypatch):
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    marker = tmp_path / "marker.txt"
    write(tmp_path, "exp.py", exp(marker))
    write(tmp_path, "helper.py", "def f():\n    return 1\n")
    notes = []
    assert commit_task.import_errors(["exp.py", "helper.py"], [], root=tmp_path, notes=notes) == []
    assert notes == [("skip", "exp.py", 0, EXP_WHY)]
    assert not marker.exists()
    assert not (cwd / "MARKER").exists()


def test_all_work_files_start_no_process(tmp_path, monkeypatch):
    write(tmp_path, "exp.py", exp(tmp_path / "marker.txt"))

    def boom(*a, **k):
        raise AssertionError("started a process")
    monkeypatch.setattr(commit_task.subprocess, "run", boom)
    monkeypatch.setattr(commit_task._pyrun, "project_env", boom)
    notes = []
    assert commit_task.import_errors(["exp.py"], [], root=tmp_path, notes=notes) == []
    assert notes == [("skip", "exp.py", 0, EXP_WHY)]


def test_broken_import_still_fails_beside_a_work_file(tmp_path):
    marker = tmp_path / "marker.txt"
    write(tmp_path, "exp.py", exp(marker))
    write(tmp_path, "app/mod.py", "import does_not_exist_1457\n")
    notes = []
    errs = commit_task.import_errors(["exp.py", "app/mod.py"], [], root=tmp_path, notes=notes)
    assert errs == [("app/mod.py", 1, "ModuleNotFoundError: No module named 'does_not_exist_1457'")]
    assert ("skip", "exp.py", 0, EXP_WHY) in notes
    assert not marker.exists()


def test_argv_script_keeps_its_1068_note(tmp_path):
    write(tmp_path, "scripts/s.py", 'import subprocess, sys\nN = int(sys.argv[1])\nsubprocess.run(["true"])\n')
    notes = []
    commit_task.import_errors(["scripts/s.py"], [], root=tmp_path, notes=notes)
    assert notes == [("skip", "scripts/s.py", 0, "script: top-level code runs the program")]


def test_marker_script_never_runs_in_commit(tmp_path):
    repo = repo_with(tmp_path, task(1, ["bench/exp.py"]))
    marker = tmp_path / "marker.txt"
    write(repo, "bench/exp.py", exp(marker))
    r = commit(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"import check skipped ({EXP_WHY}): bench/exp.py" in r.stderr
    assert not marker.exists()
    assert not list(Path(repo).rglob("MARKER"))


def test_docs_row_names_compiled_only():
    rows = [ln for ln in (REPO / "docs/tools.md").read_text().splitlines()
            if ln.startswith("| `commit_task` import check, work starters (#1457) |")]
    assert len(rows) == 1
    for s in ("compiled only", "starts_work", "subprocess", "concurrent.futures", 'if __name__ == "__main__"', "sys.path"):
        assert s in rows[0], s


WORK_AT = "top-level code starts work: subprocess.run at line 2"


def via(path):  # the compiled-only reason of a file whose import would run the marker script at `path`
    return f"compiled only: imports {path} ({WORK_AT})"


def checked(root, batch):  # (errors, notes) of one import check
    notes = []
    return commit_task.import_errors(batch, [], root=root, notes=notes), notes


def test_package_init_that_starts_work_keeps_its_module_out(tmp_path):
    marker = tmp_path / "marker.txt"
    write(tmp_path, "pkg/__init__.py", exp(marker))
    write(tmp_path, "pkg/mod.py", "X = 1\n")
    assert checked(tmp_path, ["pkg/mod.py"]) == ([], [("skip", "pkg/mod.py", 0, via("pkg/__init__.py"))])
    assert not marker.exists()
    assert checked(tmp_path, ["pkg/__init__.py", "pkg/mod.py"]) == (
        [], [("skip", "pkg/__init__.py", 0, EXP_WHY), ("skip", "pkg/mod.py", 0, via("pkg/__init__.py"))])
    assert not marker.exists()


def test_module_importing_a_work_file_is_compiled_only(tmp_path):
    marker = tmp_path / "marker.txt"
    write(tmp_path, "exp.py", exp(marker))
    write(tmp_path, "report.py", "import exp\nX = 1\n")
    assert checked(tmp_path, ["report.py"]) == ([], [("skip", "report.py", 0, via("exp.py"))])
    assert not marker.exists()
    assert checked(tmp_path, ["exp.py", "report.py"]) == (
        [], [("skip", "exp.py", 0, EXP_WHY), ("skip", "report.py", 0, via("exp.py"))])
    assert not marker.exists()


def test_import_closure_is_transitive(tmp_path):
    marker = tmp_path / "marker.txt"
    write(tmp_path, "a.py", "import b\n")
    write(tmp_path, "b.py", "from c import f\n")
    write(tmp_path, "c.py", exp(marker) + "def f():\n    pass\n")
    assert checked(tmp_path, ["a.py"]) == ([], [("skip", "a.py", 0, via("c.py"))])
    assert not marker.exists()


def test_relative_import_of_a_work_file(tmp_path):
    marker = tmp_path / "marker.txt"
    write(tmp_path, "pkg/__init__.py", "")
    write(tmp_path, "pkg/a.py", "from . import exp\n")
    write(tmp_path, "pkg/exp.py", exp(marker))
    assert checked(tmp_path, ["pkg/a.py"]) == ([], [("skip", "pkg/a.py", 0, via("pkg/exp.py"))])
    assert not marker.exists()


def test_imports_that_do_not_run_at_import_are_ignored(tmp_path):
    marker = tmp_path / "marker.txt"
    write(tmp_path, "exp.py", exp(marker))
    write(tmp_path, "report.py", "def f():\n    import exp\n")
    write(tmp_path, "report2.py", 'if __name__ == "__main__":\n    import exp\n')
    assert checked(tmp_path, ["report.py", "report2.py"]) == ([], [])
    assert not marker.exists()


def test_import_cycle_ends(tmp_path):
    write(tmp_path, "a.py", "import b\n")
    write(tmp_path, "b.py", "import a\n")
    assert commit_task.imports_work("a.py", tmp_path) is None


def test_stdlib_names_resolve_to_nothing(tmp_path):
    write(tmp_path, "m.py", "import json, subprocess, os.path\n")
    assert commit_task.imports_work("m.py", tmp_path) is None


def test_package_logging_setup_keeps_the_check(tmp_path):
    write(tmp_path, "pkg/__init__.py", "import logging\nlogging.getLogger(__name__).addHandler(logging.NullHandler())\n")
    write(tmp_path, "pkg/mod.py", "import does_not_exist_1457\n")
    errs, notes = checked(tmp_path, ["pkg/mod.py"])
    assert errs == [("pkg/mod.py", 1, "ModuleNotFoundError: No module named 'does_not_exist_1457'")]
    assert not [n for n in notes if n[0] == "skip"]


@pytest.mark.parametrize("head,guard", [
    ("from typing import TYPE_CHECKING", "TYPE_CHECKING"),
    ("import typing", "typing.TYPE_CHECKING"),
    ("import typing as t", "t.TYPE_CHECKING"),
])
def test_type_checking_imports_are_ignored(tmp_path, head, guard):
    marker = tmp_path / "marker.txt"
    write(tmp_path, "exp.py", exp(marker))
    write(tmp_path, "m.py", f"{head}\nif {guard}:\n    import exp\n")
    assert checked(tmp_path, ["m.py"]) == ([], [])
    assert not marker.exists()
    # the body never runs at import, the else branch does
    write(tmp_path, "n.py", f'{head}\nimport subprocess\nif {guard}:\n    subprocess.run(["true"])\nelse:\n    import exp\n')
    assert commit_task.starts_work(tmp_path / "n.py") is None
    assert commit_task.imports_work("n.py", tmp_path) == f"imports exp.py ({WORK_AT})"


def test_deep_elif_chain_is_read(tmp_path):
    branches = "".join(f"elif x == {n}:\n    pass\n" for n in range(1, 3000))
    chain = "x = 1\nif x == 0:\n    pass\n" + branches
    write(tmp_path, "gen.py", chain)
    write(tmp_path, "m.py", "import gen\n")
    assert commit_task.starts_work(tmp_path / "gen.py") is None
    assert commit_task.imports_work("m.py", tmp_path) is None
    work = "import subprocess\n" + chain.removesuffix("    pass\n") + '    subprocess.run(["true"])\n'
    write(tmp_path, "gen.py", work)
    why = f"{W}subprocess.run at line {len(work.splitlines())}"
    assert commit_task.starts_work(tmp_path / "gen.py") == why
    assert commit_task.imports_work("m.py", tmp_path) == f"imports gen.py ({why})"


def test_regular_package_beats_a_plain_folder(tmp_path):
    marker = tmp_path / "marker.txt"
    write(tmp_path, "app/notes.txt", "data\n")
    write(tmp_path, "src/app/__init__.py", exp(marker))
    write(tmp_path, "m.py", "import app\n")
    assert checked(tmp_path, ["m.py"]) == ([], [("skip", "m.py", 0, via("src/app/__init__.py"))])
    assert not marker.exists()


def test_sibling_module_does_not_hide_a_root_work_file(tmp_path):  # `import exp` in pkg/a.py runs the root exp.py
    marker = tmp_path / "marker.txt"
    write(tmp_path, "pkg/__init__.py", "")
    write(tmp_path, "pkg/exp.py", "X = 1\n")
    write(tmp_path, "exp.py", exp(marker))
    write(tmp_path, "pkg/a.py", "import exp\n")
    assert checked(tmp_path, ["pkg/a.py"]) == ([], [("skip", "pkg/a.py", 0, via("exp.py"))])
    assert not marker.exists()


@pytest.mark.parametrize("root_app", ["app/notes.txt", "app/__init__.py"])  # a plain folder, a harmless package
def test_config_root_work_file_is_found(tmp_path, root_app):
    marker = tmp_path / "marker.txt"
    write(tmp_path, "backend/pytest.ini", "[pytest]\npythonpath = src\n")
    write(tmp_path, "backend/src/app/__init__.py", exp(marker))
    write(tmp_path, root_app, "")
    write(tmp_path, "backend/m.py", "import app\n")
    assert checked(tmp_path, ["backend/m.py"]) == (
        [], [("skip", "backend/m.py", 0, via("backend/src/app/__init__.py"))])
    assert not marker.exists()


@pytest.mark.parametrize("error", [RecursionError, MemoryError])
def test_unparsable_depth_is_like_a_syntax_error(tmp_path, monkeypatch, error):
    write(tmp_path, "m.py", "import os\n")

    def too_deep(*a, **k):
        raise error()
    monkeypatch.setattr(commit_task, "ast", SimpleNamespace(parse=too_deep))  # not ast itself: pytest parses with it
    assert commit_task.starts_work(tmp_path / "m.py") is None
    assert commit_task.imports_work("m.py", tmp_path) is None


def test_deep_callee_still_gets_a_reason(tmp_path):  # the reason's source text is built recursively
    write(tmp_path, "gen.py", '("a"' + ' + "a"' * 3000 + ").strip()\n")
    assert commit_task.starts_work(tmp_path / "gen.py") == "top-level call strip at line 1" + G


def test_deep_touched_file_does_not_crash_runs_on_import(tmp_path):
    branches = "".join(f"elif x == {n}:\n    pass\n" for n in range(1, 3000))
    chain = "x = 1\nif x == 0:\n    pass\n" + branches
    work = "import subprocess\n" + chain.removesuffix("    pass\n") + '    subprocess.run(["true"])\n'
    write(tmp_path, "gen.py", work)
    assert commit_task.runs_on_import(tmp_path / "gen.py") is False
    why = f"compiled only: {W}subprocess.run at line {len(work.splitlines())}"
    assert checked(tmp_path, ["gen.py"]) == ([], [("skip", "gen.py", 0, why)])


def test_closure_ignores_unguarded_setup_calls(tmp_path):  # a top-level call in an imported file starts no work
    write(tmp_path, "config.py", "def load_env():\n    pass\nload_env()\n")
    write(tmp_path, "mod.py", "import config\nimport does_not_exist_1457\n")
    broken = [("mod.py", 2, "ModuleNotFoundError: No module named 'does_not_exist_1457'")]
    errs, notes = checked(tmp_path, ["mod.py"])
    assert errs == broken
    assert not [n for n in notes if n[0] == "skip"]
    errs, notes = checked(tmp_path, ["config.py", "mod.py"])
    assert errs == broken
    assert [n for n in notes if n[0] == "skip"] == [
        ("skip", "config.py", 0, "compiled only: top-level call load_env at line 3" + G)]


def test_closure_walks_through_a_rule_2_file(tmp_path):
    marker = tmp_path / "marker.txt"
    write(tmp_path, "a.py", "import b\n")
    write(tmp_path, "b.py", 'print("x")\nimport c\n')
    write(tmp_path, "c.py", exp(marker))
    assert checked(tmp_path, ["a.py"]) == ([], [("skip", "a.py", 0, via("c.py"))])
    assert not marker.exists()


def test_package_init_with_a_setup_call_keeps_the_check(tmp_path):
    write(tmp_path, "pkg/__init__.py", "def setup():\n    pass\nsetup()\n")
    write(tmp_path, "pkg/mod.py", "X = 1\n")
    assert checked(tmp_path, ["pkg/mod.py"]) == ([], [])
