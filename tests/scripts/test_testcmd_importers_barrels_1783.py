"""#1783: testcmd.importers follows `export ... from` re-export chains (index.ts barrels)."""
import json
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import testcmd  # noqa: E402

TS_CFG = {"language": "typescript", "test": "npx vitest run", "test_file": "npx vitest run {files}"}
LIB_TEST = 'import { a } from "../src/lib"\n'
BARREL = "export * from './a'\nexport { b } from \"./b\"\n"


def project(tmp_path, files, cfg=TS_CFG):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(cfg))
    for name, body in files.items():
        f = tmp_path / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body if isinstance(body, str) else json.dumps(body))
    return str(tmp_path)


def lib(tmp_path, **extra):
    files = {"src/lib/index.ts": BARREL, "src/lib/a.ts": "export {}\n", "src/lib/b.ts": "export {}\n", "test/lib.test.ts": LIB_TEST}
    files.update(extra)
    return project(tmp_path, files)


def test_closure_examples(tmp_path):
    root = project(tmp_path, {"src/lib/index.ts": BARREL, "src/u/a.ts": "export {}\n"})
    m = testcmd.JsModules(root)
    assert m.file_of("src/lib") == "src/lib/index.ts"
    assert m.file_of("src/u/a.js") == "src/u/a.ts"
    assert m.closure({"src/lib"}) == {"src/lib", "src/lib/a", "src/lib/b"}


def test_barrel_export_star(tmp_path):
    root = lib(tmp_path)
    for s in ("src/lib/a.ts", "src/lib/b.ts", "src/lib/index.ts"):
        assert testcmd.importers(root, [s]) == {s: ["test/lib.test.ts"]}


def test_chain_two_levels_and_forms(tmp_path):
    root = project(tmp_path, {"src/index.ts": "export * as lib from './lib'\n",
                              "src/lib/index.ts": "export type { T } from './types'\nexport {\n  c,\n} from './c.js'\n",
                              "src/lib/types.ts": "export {}\n", "src/lib/c.ts": "export {}\n",
                              "test/lib.test.ts": 'import x from "../src"\n'})
    for s in ("src/lib/types.ts", "src/lib/c.ts"):
        assert testcmd.importers(root, [s]) == {s: ["test/lib.test.ts"]}


def test_plain_import_in_barrel_not_followed(tmp_path):
    root = lib(tmp_path, **{"src/lib/index.ts": "import { a } from './a'\nexport { a }\nimport { z } from './z'\nexport const y = z\n",
                            "src/lib/z.ts": "export {}\n"})
    for s in ("src/lib/a.ts", "src/lib/z.ts"):
        assert testcmd.importers(root, [s]) == {s: []}


def test_reexport_cycle_terminates(tmp_path):
    root = project(tmp_path, {"src/a/index.ts": "export * from '../b'\n", "src/b/index.ts": "export * from '../a'\nexport * from './leaf'\n",
                              "src/b/leaf.ts": "export {}\n", "test/lib.test.ts": 'import x from "../src/a"\n'})
    assert testcmd.importers(root, ["src/b/leaf.ts"]) == {"src/b/leaf.ts": ["test/lib.test.ts"]}


def test_barrel_through_alias_and_workspace(tmp_path):
    root = project(tmp_path, {"packages/core/package.json": {"name": "@acme/core", "main": "src/index.ts"},
                              "packages/core/tsconfig.json": {"compilerOptions": {"paths": {"@core/*": ["./src/*"]}}},
                              "packages/core/src/index.ts": "export * from '@core/util'\n", "packages/core/src/util.ts": "export {}\n",
                              "apps/web/test/c.test.ts": 'import c from "@acme/core"\n'})
    assert testcmd.importers(root, ["packages/core/src/util.ts"]) == {"packages/core/src/util.ts": ["apps/web/test/c.test.ts"]}


def test_commented_and_string_reexports_ignored(tmp_path):
    root = lib(tmp_path, **{"src/lib/index.ts": "// export * from './x'\nconst s = \"export * from './y'\"\n",
                            "src/lib/x.ts": "export {}\n", "src/lib/y.ts": "export {}\n"})
    for s in ("src/lib/x.ts", "src/lib/y.ts"):
        assert testcmd.importers(root, [s]) == {s: []}


def test_deleted_member_still_maps(tmp_path):
    root = lib(tmp_path, **{"src/lib/index.ts": "export * from './gone'\n"})
    assert testcmd.importers(root, ["src/lib/gone.ts"]) == {"src/lib/gone.ts": ["test/lib.test.ts"]}


def test_affected_import_reason_for_barrel_member(tmp_path):
    root = project(tmp_path, {"src/lib/index.ts": "export * from './parser'\n", "src/lib/parser.ts": "export {}\n",
                              "test/lib.test.ts": "import { run } from '../src/lib'\n"})
    assert testcmd.select_affected(root, ["src/lib/parser.ts"])["reasons"] == {"test/lib.test.ts": "import"}


def test_barrel_read_once(tmp_path, monkeypatch):
    root = lib(tmp_path)
    texts: dict[str, str] = {}
    cands = ["test/lib.test.ts"]
    testcmd.importers(root, ["src/lib/a.ts"], cands, texts)
    assert "src/lib/index.ts" in texts

    def boom(*a, **k):
        raise OSError("read again")

    monkeypatch.setattr(Path, "read_text", boom)
    assert testcmd.JsModules(root, texts).closure({"src/lib"}) == {"src/lib", "src/lib/a", "src/lib/b"}
