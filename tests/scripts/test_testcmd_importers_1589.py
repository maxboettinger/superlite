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
