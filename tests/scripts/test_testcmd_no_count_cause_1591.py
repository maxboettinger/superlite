"""#1591: testcmd.no_count_cause names why a run ended with no test count."""
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import testcmd  # noqa: E402

JSON = '{\n  "summary" : {\n    "linker_errors" : 0,\n    "errors" : 0,\n    "warnings" : 0,\n    "failed_tests" : 0\n  },\n  "status" : "success"\n}\n'
GATE = "maxapp: waiting for the build gate (queue; 3 running, 2 waiting)\n"
ONLY = ("maxapp: --only ran 0 tests on platform=macOS: DesignSystemTests/AppKitBlinkFillTests (a parameterized test needs its labels, "
        "Target/Suite/test(label:); Suite is the type name)")
REAL = JSON + GATE + ONLY + "\n"
BUILD = "Compiling A\nerror: no such module 'Foo'\n** BUILD FAILED **\n"
BUILD_KIND = "build failed before the tests"


def test_real_maxapp_log():
    got = testcmd.no_count_cause(1, {"empty": "xcsift summary: 0 passed, 0 failed tests"}, REAL)
    assert got == ("filter matched no test", "the filter matched no test", [ONLY[:120]])


def test_filter_lines():
    for line in ["Executed 0 tests, with 0 failures", "no tests ran in 0.01s", "No test files found, exiting with code 1",
                 "collected 0 items", "error: no tests matched"]:
        assert testcmd.no_count_cause(1, {}, f"x\n{line}\ny\n") == ("filter matched no test", "the filter matched no test", [line])


def test_build_cases():
    assert testcmd.no_count_cause(65, {"marker": "** BUILD FAILED **"}, BUILD) == (
        BUILD_KIND, "the build failed before the tests ran", ["error: no such module 'Foo'", "** BUILD FAILED **"])
    assert testcmd.no_count_cause(1, {"error": "A.swift:3: error: x"}, "")[0] == BUILD_KIND
    got = testcmd.no_count_cause(1, {}, JSON.replace('"errors" : 0', '"errors" : 2'))
    assert got[0] == BUILD_KIND and got[2] == ['"errors" : 2']
    assert testcmd.no_count_cause(1, {}, "maxapp: xcodebuild failed\n")[0] == BUILD_KIND


def test_build_needs_red_exit():
    assert testcmd.no_count_cause(0, {"marker": "** BUILD FAILED **"}, BUILD)[0] != BUILD_KIND


def test_unreadable():
    text = "Test Case '-[A.B testX]' passed (0.001 seconds).\nTest Case '-[A.B testY]' failed (0.002 seconds).\n"
    assert testcmd.no_count_cause(1, {}, text) == (
        "summary not read", "the output holds test results run_tests cannot read", text.strip().split("\n"))


def test_fallback():
    assert testcmd.no_count_cause(1, {}, "something odd\n\nlast line\n") == ("no test count", "its filter may select nothing", ["something odd", "last line"])


def test_json_lines_never_named():
    assert testcmd.no_count_cause(1, {}, JSON) == ("no test count", "its filter may select nothing", [])


def test_run_tests_lines_skipped():
    assert testcmd.no_count_cause(1, {}, "run_tests: x\nreal\n")[2] == ["real"]


def test_ansi_and_cap():
    assert testcmd.no_count_cause(1, {}, "\x1b[31mred\x1b[0m\n")[2] == ["red"]
    long = "x" * 200
    assert testcmd.no_count_cause(1, {}, f"a\nb\n{long}\n")[2] == ["b", "x" * 120]
    text = "Test Case 'a' passed\nTest Case 'b' passed\nTest Case 'c' passed\nTest Case 'd' passed\n"
    assert len(testcmd.no_count_cause(1, {}, text)[2]) == 3


def test_importers_shares_texts(tmp_path, monkeypatch):
    (tmp_path / "src").mkdir()
    (tmp_path / "test").mkdir()
    (tmp_path / "src/a.ts").write_text("export {}\n")
    (tmp_path / "test/a.test.ts").write_text("nothing\n")
    real = Path.read_text

    def guarded(self, *a, **k):
        if self.name == "a.test.ts":
            raise AssertionError("read")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", guarded)
    texts = {"test/a.test.ts": "import '../src/a'\n"}
    assert testcmd.importers(str(tmp_path), ["src/a.ts"], cands=["test/a.test.ts"], texts=texts) == {"src/a.ts": ["test/a.test.ts"]}
