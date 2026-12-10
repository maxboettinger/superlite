"""#1589: testcmd.importers maps a source file to the test files that import it; select_affected reports reason import."""
import json
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import testcmd  # noqa: E402

TS_CFG = {"language": "typescript", "test": "npx vitest run", "test_file": "npx vitest run {files}"}
PY_CFG = {"language": "python", "test": "pytest"}


def project(tmp_path, cfg, files):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(cfg))
    for name, body in files.items():
        f = tmp_path / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body)
    return str(tmp_path)


def test_ts_relative_import(tmp_path):
    root = project(tmp_path, TS_CFG, {"src/cli/args.ts": "export const parseArgs = 1\n",
                                      "test/args.test.ts": 'import { parseArgs } from "../src/cli/args";\n'})
    assert testcmd.importers(root, ["src/cli/args.ts"]) == {"src/cli/args.ts": ["test/args.test.ts"]}


def test_index_and_js_suffix(tmp_path):
    root = project(tmp_path, TS_CFG, {"src/cli/index.ts": "export {}\n", "src/lonely.ts": "export {}\n", "src/util.ts": "export {}\n",
                                      "test/cli.test.ts": "import { x } from '../src/cli'\n",
                                      "test/util.test.ts": 'import { u } from "../src/util.js"\n'})
    assert testcmd.importers(root, ["src/cli/index.ts", "src/lonely.ts"]) == {"src/cli/index.ts": ["test/cli.test.ts"], "src/lonely.ts": []}
    assert testcmd.importers(root, ["src/util.ts"]) == {"src/util.ts": ["test/util.test.ts"]}


def test_every_js_form(tmp_path):
    files = {f"src/{n}.ts": "export {}\n" for n in "abcdef"}
    files["test/forms.test.ts"] = ("export * from '../src/a'\nconst b = require('../src/b')\nconst c = await import(\"../src/c\")\n"
                                   "import {\n  d,\n} from '../src/d'\nimport '../src/e'\nvi.mock('../src/f')\n")
    root = project(tmp_path, TS_CFG, files)
    got = testcmd.importers(root, [f"src/{n}.ts" for n in "abcdef"])
    assert got == {f"src/{n}.ts": ["test/forms.test.ts"] for n in "abcdef"}


def test_bare_specifier_ignored(tmp_path):
    root = project(tmp_path, TS_CFG, {"src/args.ts": "export {}\n", "test/x.test.ts": 'import y from "@scope/args"\nimport z from "args"\n'})
    assert testcmd.importers(root, ["src/args.ts"]) == {"src/args.ts": []}


def test_python_forms(tmp_path):
    root = project(tmp_path, PY_CFG, {"pkg/__init__.py": "", "pkg/mod.py": "f = 1\n", "pkg/other.py": "",
                                      "tests/test_a.py": "from pkg.mod import f\n", "tests/test_b.py": "import pkg.mod as m\n",
                                      "tests/test_c.py": "from pkg import mod\n", "tests/test_d.py": "import mod\n",
                                      "tests/test_e.py": "from pkg import other\n"})
    got = testcmd.importers(root, ["pkg/mod.py", "pkg/__init__.py", "pkg/other.py"])
    assert got["pkg/mod.py"] == ["tests/test_a.py", "tests/test_b.py", "tests/test_c.py", "tests/test_d.py"]
    assert got["pkg/__init__.py"] == ["tests/test_a.py", "tests/test_b.py", "tests/test_c.py", "tests/test_e.py"]
    assert got["pkg/other.py"] == ["tests/test_e.py"]


def test_python_relative(tmp_path):
    root = project(tmp_path, PY_CFG, {"tests/pkg/__init__.py": "", "tests/pkg/helpers.py": "h = 1\n",
                                      "tests/pkg/test_r.py": "from .helpers import h\n"})
    assert testcmd.importers(root, ["tests/pkg/helpers.py"]) == {"tests/pkg/helpers.py": ["tests/pkg/test_r.py"]}


def test_affected_import_reason(tmp_path):
    root = project(tmp_path, TS_CFG, {"src/cli/index.ts": "export {}\n", "test/cli.test.ts": "import { x } from '../src/cli'\n"})
    assert testcmd.select_affected(root, ["src/cli/index.ts"])["reasons"] == {"test/cli.test.ts": "import"}


def test_name_reason_still_first(tmp_path):
    root = project(tmp_path, TS_CFG, {"src/cli/args.ts": "export {}\n", "test/args.test.ts": 'import { a } from "../src/cli/args";\n'})
    assert testcmd.select_affected(root, ["src/cli/args.ts"])["reasons"] == {"test/args.test.ts": "name"}


def test_cands_given_skips_walk(tmp_path, monkeypatch):
    root = project(tmp_path, TS_CFG, {"src/a.ts": "export {}\n", "test/forms.test.ts": "import '../src/a'\n"})

    def boom(_root):
        raise AssertionError("walked")
    monkeypatch.setattr(testcmd, "_tree_files", boom)
    assert testcmd.importers(root, ["src/a.ts"], cands=["test/forms.test.ts"]) == {"src/a.ts": ["test/forms.test.ts"]}


def test_query_specifier_raises_no_warning(tmp_path):
    import warnings
    root = project(tmp_path, TS_CFG, {"src/a.ts": "export {}\n", "test/a.test.ts": "import a from '../src/a?raw'\n"})
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert testcmd.importers(root, ["src/a.ts"]) == {"src/a.ts": ["test/a.test.ts"]}


def test_ts_comment_and_string_imports_are_no_dependency(tmp_path):
    body = ("// import '../src/a'\n/* import x from '../src/a'\n   require('../src/a') */\n"
            "const s = \"from '../src/a'\"\nconst t = `import '../src/a'`\nconst u = 'vi.mock(\"../src/a\")'\n"
            "import real from '../src/b'\n")
    root = project(tmp_path, TS_CFG, {"src/a.ts": "export {}\n", "src/b.ts": "export {}\n", "test/x.test.ts": body})
    assert testcmd.importers(root, ["src/a.ts", "src/b.ts"]) == {"src/a.ts": [], "src/b.ts": ["test/x.test.ts"]}


def test_ts_real_import_after_string_with_comment_marker(tmp_path):
    body = "const u = 'http://x'\nimport a from '../src/a' // import '../src/b'\nconst c = require('../src/c')\n"
    root = project(tmp_path, TS_CFG, {"src/a.ts": "", "src/b.ts": "", "src/c.ts": "", "test/x.test.ts": body})
    got = testcmd.importers(root, ["src/a.ts", "src/b.ts", "src/c.ts"])
    assert got == {"src/a.ts": ["test/x.test.ts"], "src/b.ts": [], "src/c.ts": ["test/x.test.ts"]}


def test_python_multiline_string_import_is_no_dependency(tmp_path):
    body = 'DOC = """\nfrom pkg import mod\nimport pkg.mod\n"""\nS = \'\'\'\nimport pkg.mod\n\'\'\'\n# import pkg.mod\nimport pkg.other  # import pkg.mod\n'
    root = project(tmp_path, PY_CFG, {"pkg/__init__.py": "", "pkg/mod.py": "", "pkg/other.py": "", "tests/test_s.py": body})
    got = testcmd.importers(root, ["pkg/mod.py", "pkg/other.py"])
    assert got == {"pkg/mod.py": [], "pkg/other.py": ["tests/test_s.py"]}


def test_ts_helper_under_test_dir_is_a_source(tmp_path):
    root = project(tmp_path, TS_CFG, {"test/helpers.ts": "export const h = 1\n", "test/a.test.ts": "import { h } from './helpers'\n",
                                      "src/__tests__/b.ts": "export {}\n", "spec/c_spec.ts": "export {}\n", "test/d.spec.tsx": "export {}\n"})
    assert testcmd.test_files(root) == ["spec/c_spec.ts", "src/__tests__/b.ts", "test/a.test.ts", "test/d.spec.tsx"]
    assert testcmd.importers(root, ["test/helpers.ts"]) == {"test/helpers.ts": ["test/a.test.ts"]}
    got = testcmd.select_affected(root, ["test/helpers.ts"])
    assert got["selected"] == ["test/a.test.ts"] and got["untested"] == []


def test_fast_ts_helper_under_test_dir_maps_to_importers(tmp_path, monkeypatch):
    import run_tests
    project_files = {"test/helpers.ts": "export const h = 1\n", "test/a.test.ts": "import { h } from './helpers'\n"}
    root = project(tmp_path, TS_CFG, project_files)
    monkeypatch.chdir(root)
    assert run_tests.expand_fast_paths(["test/helpers.ts"]) == ["test/a.test.ts"]
    assert run_tests.expand_fast_paths(["test/a.test.ts"]) == ["test/a.test.ts"]


def test_build_precedence_needs_a_failed_marker():
    cause = testcmd.no_count_cause
    text = "** BUILD SUCCEEDED **\nNo test files found\n"
    assert cause(1, {"marker": "** BUILD SUCCEEDED **"}, text)[0] == "filter matched no test"
    assert cause(1, {"marker": "** TEST FAILED **"}, "** TEST FAILED **\nNo test files found\n")[0] == "filter matched no test"
    assert cause(1, {"marker": "** BUILD FAILED **"}, "** BUILD FAILED **\nNo test files found\n")[0] == "build failed before the tests"
    assert cause(1, {"marker": "** BUILD FAILED **"}, "No test files found\n")[0] == "build failed before the tests"


def test_mocha_and_node_test_keep_plain_test_dir_files_as_tests(tmp_path):
    for i, cmd in enumerate(("npx mocha", "node --test")):
        cfg = {"language": "javascript", "test": cmd, "test_file": cmd + " {files}"}
        sub = tmp_path / f"r{i}"
        sub.mkdir()
        root = project(sub, cfg, {"test/util.js": "exports.u = 1\n", "test/a.test.js": "require('./util')\n", "src/m.js": "exports.m = 1\n"})
        assert testcmd.test_files(root) == ["test/a.test.js", "test/util.js"]
        assert testcmd.select_affected(root, ["test/util.js"])["reasons"]["test/util.js"] == "changed"


def test_vitest_from_package_json_script_keeps_the_name_rule(tmp_path):
    root = project(tmp_path, {"language": "typescript", "test": "npm test", "test_file": "npm test -- {files}"},
                   {"package.json": json.dumps({"scripts": {"test": "vitest run"}, "devDependencies": {"vitest": "1"}}),
                    "test/helpers.ts": "export {}\n", "test/a.test.ts": "import './helpers'\n"})
    assert testcmd.test_files(root) == ["test/a.test.ts"]


def _pkg_root(tmp_path, monkeypatch, script, deps):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    proj = tmp_path / "proj"
    (proj / "test").mkdir(parents=True)
    (proj / "package.json").write_text(json.dumps({"scripts": {"test": script}, "devDependencies": deps}))
    (proj / "test" / "helpers.js").write_text("exports.h = 1\n")
    return str(proj)


def test_js_name_rule_reads_package_script_first(tmp_path, monkeypatch):
    cases = (("vitest run", {"vitest": "1"}, True), ("bun test", {}, True), ("mocha", {"mocha": "1", "jest": "1"}, False))
    for i, (script, deps, want) in enumerate(cases):
        root = _pkg_root(tmp_path / f"c{i}", monkeypatch, script, deps)
        assert testcmd._js_name_rule(root) is want, script
