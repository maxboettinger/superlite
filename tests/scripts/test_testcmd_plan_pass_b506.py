"""B506 plan pass: build beats a zero-test line, importers for support modules, testcmd.test_files."""
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import testcmd  # noqa: E402
from test_testcmd_importers_1589 import PY_CFG, TS_CFG, project  # noqa: E402

BUILD_KIND = "build failed before the tests"
ZERO = "Executed 0 tests, with 0 failures\n"


def test_build_marker_beats_zero_tests():
    text = ZERO + "error: no such module 'Foo'\n** BUILD FAILED **\n"
    assert testcmd.no_count_cause(65, {"marker": "** BUILD FAILED **"}, text)[0] == BUILD_KIND
    assert testcmd.no_count_cause(1, {"error": "A.swift:3: error: x"}, ZERO)[0] == BUILD_KIND
    assert testcmd.no_count_cause(1, {}, ZERO + "maxapp: xcodebuild failed\n")[0] == BUILD_KIND
    assert testcmd.no_count_cause(1, {}, "error: no tests matched\n")[0] == "filter matched no test"
    assert testcmd.no_count_cause(0, {"marker": "** BUILD FAILED **"}, text)[0] != BUILD_KIND


def py_project(tmp_path):
    return project(tmp_path, PY_CFG, {
        "tests/pkg/__init__.py": "", "tests/pkg/helpers.py": "h = 1\n", "tests/pkg/test_r.py": "from .helpers import h\n",
        "tests/test_a.py": "def test_a():\n    pass\n", "tests/support/__init__.py": "",
        "tests/support/zz_util.py": "q = 1\n", "tests/test_q.py": "from tests.support.zz_util import q\n"})


def test_affected_test_dir_helper(tmp_path):
    root = py_project(tmp_path)
    assert "tests/pkg/test_r.py" in testcmd.select_affected(root, ["tests/pkg/helpers.py"])["selected"]
    got = testcmd.select_affected(root, ["tests/support/zz_util.py"])
    assert got["selected"] == ["tests/test_q.py"]  # the import line names the stem, so mention (listed first) is the reason
    assert testcmd.importers(root, ["tests/support/zz_util.py"]) == {"tests/support/zz_util.py": ["tests/test_q.py"]}


def test_test_files(tmp_path):
    assert testcmd.test_files(py_project(tmp_path))[:1] == ["tests/pkg/test_r.py"]
    assert "tests/pkg/helpers.py" not in testcmd.test_files(str(tmp_path))
    assert "tests/test_a.py" in testcmd.test_files(str(tmp_path))
    other = tmp_path / "ts"
    other.mkdir()
    root = project(other, TS_CFG, {"src/cli/args.ts": "export {}\n", "test/args.test.ts": 'import "../src/cli/args";\n'})
    assert testcmd.test_files(root) == ["test/args.test.ts"]
