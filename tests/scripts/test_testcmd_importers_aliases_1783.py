"""#1783: testcmd.importers follows tsconfig/jsconfig paths aliases, baseUrl and workspace package names."""
import json
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import testcmd  # noqa: E402

TS_CFG = {"language": "typescript", "test": "npx vitest run", "test_file": "npx vitest run {files}"}


def project(tmp_path, files, cfg=TS_CFG):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(cfg))
    for name, body in files.items():
        f = tmp_path / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body if isinstance(body, str) else json.dumps(body))
    return str(tmp_path)


def paths_cfg(paths, **opts):
    return {"compilerOptions": {"paths": paths, **opts}}


def test_keys_examples(tmp_path):
    root = project(tmp_path, {"tsconfig.json": paths_cfg({"@/*": ["src/*"]}),
                              "packages/utils/package.json": {"name": "@acme/utils", "main": "dist/index.js"}})
    m = testcmd.JsModules(root)
    assert m.keys("./a", "test/x.test.ts") == ["test/a"]
    assert m.keys("@/lib/a", "test/x.test.ts") == ["src/lib/a"]
    assert m.keys("@acme/utils", "apps/web/test/u.test.ts") == ["packages/utils/dist/index.js", "packages/utils/index", "packages/utils/src/index"]
    assert m.keys("react", "test/x.test.ts") == []
    assert m.keys("/abs/a", "test/x.test.ts") == []


def test_paths_alias_star(tmp_path):
    root = project(tmp_path, {"tsconfig.json": paths_cfg({"@/*": ["src/*"]}), "src/lib/a.ts": "export {}\n",
                              "test/a.test.ts": 'import { a } from "@/lib/a"\n'})
    assert testcmd.importers(root, ["src/lib/a.ts"]) == {"src/lib/a.ts": ["test/a.test.ts"]}


def test_paths_with_base_url(tmp_path):
    root = project(tmp_path, {"tsconfig.json": paths_cfg({"~lib/*": ["lib/*"]}, baseUrl="src"),
                              "src/lib/a.ts": "export {}\n", "src/lib/b.ts": "export {}\n",
                              "test/a.test.ts": 'import a from "~lib/a"\n', "test/b.test.ts": 'import b from "lib/b"\n'})
    assert testcmd.importers(root, ["src/lib/a.ts"]) == {"src/lib/a.ts": ["test/a.test.ts"]}
    assert testcmd.importers(root, ["src/lib/b.ts"]) == {"src/lib/b.ts": ["test/b.test.ts"]}


def test_extends_and_jsonc(tmp_path):
    root = project(tmp_path, {"tsconfig.json": '// root\n{"extends": "./config/tsconfig.base.json", /* c */ "compilerOptions": {"strict": true,},}',
                              "config/tsconfig.base.json": paths_cfg({"#app/*": ["../src/*"]}),
                              "src/x.ts": "export {}\n", "test/x.test.ts": 'import x from "#app/x"\n'})
    assert testcmd.importers(root, ["src/x.ts"]) == {"src/x.ts": ["test/x.test.ts"]}


def test_longest_prefix_wins(tmp_path):
    root = project(tmp_path, {"tsconfig.json": paths_cfg({"@/*": ["src/*"], "@/lib/*": ["vendor/lib/*"]}),
                              "src/lib/a.ts": "export {}\n", "vendor/lib/a.ts": "export {}\n",
                              "test/a.test.ts": 'import a from "@/lib/a"\n'})
    assert testcmd.importers(root, ["src/lib/a.ts"]) == {"src/lib/a.ts": []}
    assert testcmd.importers(root, ["vendor/lib/a.ts"]) == {"vendor/lib/a.ts": ["test/a.test.ts"]}


def test_exact_alias_and_js_suffix(tmp_path):
    root = project(tmp_path, {"tsconfig.json": paths_cfg({"config": ["src/config/index.ts"], "#u/*": ["src/u/*"]}),
                              "src/config/index.ts": "export {}\n", "src/u/a.ts": "export {}\n",
                              "test/a.test.ts": 'import c from "config"\nimport a from "#u/a.js"\n'})
    assert testcmd.importers(root, ["src/config/index.ts"]) == {"src/config/index.ts": ["test/a.test.ts"]}
    assert testcmd.importers(root, ["src/u/a.ts"]) == {"src/u/a.ts": ["test/a.test.ts"]}


def test_nearest_config_and_references(tmp_path):
    root = project(tmp_path, {"tsconfig.json": paths_cfg({"@/*": ["other/*"]}),
                              "apps/web/tsconfig.json": {"files": [], "references": [{"path": "./tsconfig.app.json"}]},
                              "apps/web/tsconfig.app.json": paths_cfg({"@/*": ["./src/*"]}),
                              "apps/web/src/a.ts": "export {}\n", "other/a.ts": "export {}\n",
                              "apps/web/test/a.test.ts": 'import a from "@/a"\n'})
    assert testcmd.importers(root, ["apps/web/src/a.ts"]) == {"apps/web/src/a.ts": ["apps/web/test/a.test.ts"]}
    assert testcmd.importers(root, ["other/a.ts"]) == {"other/a.ts": []}


def test_jsconfig_paths(tmp_path):
    root = project(tmp_path, {"jsconfig.json": paths_cfg({"@/*": ["src/*"]}), "src/a.js": "export {}\n",
                              "test/a.test.js": 'import a from "@/a"\n'}, cfg={"language": "javascript", "test": "npx vitest run"})
    assert testcmd.importers(root, ["src/a.js"]) == {"src/a.js": ["test/a.test.js"]}


def test_broken_configs_ignored(tmp_path):
    root = project(tmp_path, {"tsconfig.json": "{", "packages/bad/package.json": "not json", "src/a.ts": "export {}\n",
                              "test/a.test.ts": 'import a from "../src/a"\nimport b from "@x/y"\n'})
    assert testcmd.importers(root, ["src/a.ts"]) == {"src/a.ts": ["test/a.test.ts"]}


def test_workspace_package_entry(tmp_path):
    root = project(tmp_path, {"packages/utils/package.json": {"name": "@acme/utils", "main": "dist/index.js"},
                              "packages/utils/src/index.ts": "export {}\n", "packages/utils/src/fmt.ts": "export {}\n",
                              "apps/web/test/u.test.ts": 'import u from "@acme/utils"\n',
                              "apps/web/test/fmt.test.ts": 'import f from "@acme/utils/fmt"\n'})
    assert testcmd.importers(root, ["packages/utils/src/index.ts"]) == {"packages/utils/src/index.ts": ["apps/web/test/u.test.ts"]}
    assert testcmd.importers(root, ["packages/utils/src/fmt.ts"]) == {"packages/utils/src/fmt.ts": ["apps/web/test/fmt.test.ts"]}


def test_workspace_exports_map(tmp_path):
    exports = {".": {"types": "./src/main.ts", "default": "./dist/main.js"}, "./button": "./src/button/Button.tsx", "./icons/*": "./src/icons/*.tsx"}
    srcs = ["packages/ui/src/main.ts", "packages/ui/src/button/Button.tsx", "packages/ui/src/icons/star.tsx"]
    files = {"packages/ui/package.json": {"name": "@acme/ui", "exports": exports}, "test/ui.test.ts":
             'import a from "@acme/ui"\nimport b from "@acme/ui/button"\nimport c from "@acme/ui/icons/star"\n'}
    files.update({s: "export {}\n" for s in srcs})
    root = project(tmp_path, files)
    assert testcmd.importers(root, srcs) == {s: ["test/ui.test.ts"] for s in srcs}


def test_fixture_package_json_skipped(tmp_path):
    root = project(tmp_path, {"test/fixtures/pkg/package.json": {"name": "fx", "main": "index.js"}, "test/fixtures/pkg/index.js": "",
                              "test/a.test.ts": 'import f from "fx"\n'})
    assert testcmd.JsModules(root).keys("fx", "test/a.test.ts") == []
