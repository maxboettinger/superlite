# B9: testcmd.importers follows tsconfig paths aliases, workspace package names and re-export chains (#1783)

**Goal:** `testcmd.importers` (used by `run_tests --fast SRC` and `--affected` through `select_affected`) maps a changed JS/TS source to the test files that reach it through a tsconfig or jsconfig `paths` alias or `baseUrl`, a workspace package name, or a chain of `export ... from` re-exports (index.ts barrels), as well as by a relative specifier as today.
**Architecture:** testcmd.py gains one class, `JsModules`, built once per `importers` call: `keys` turns one specifier into root-relative module keys (T1), `closure` adds the keys reached through re-export chains (T2). `importers` keeps its signature, its Python branch and its source lookup.
**Tech stack:** Python 3.10+ standard library; pytest through `sl run_tests`.
**Spec:** issue #1783; the Design section of this file.
**Detail:** contracts
**Wave0:** none
**Coverage:** off
**Edges:** hard
**Max chars:** 24000

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/testcmd.py, docs/tools.md (T2), new test files under tests/scripts/, docs/plans/2026-12-10-importer-aliases-and-barrels-b9.*. Never edit plan_tools.py, run_tests.py or any other file (other batches hold some of them).
- Every new or edited line in testcmd.py keeps the trailing `# O(...)` comment style. `uv run ruff check` and `uv run ty check` stay clean for the touched files.
- The tests in tests/scripts/test_testcmd_importers_1589.py and tests/scripts/test_testcmd_affected_847.py stay green unchanged.
- tsconfig reading reuses `plan_tools.jsonc_loads` and `plan_tools._ts_config` through an import inside the function that needs them (plan_tools costs about 80 ms to import; a project with no tsconfig.json or jsconfig.json never imports it).
- Run tests only as `sl run_tests --fast <files> --task Tn --background`, then the printed `wait:` line in the foreground.
- Standing note from main (follow it): Run the unit layer through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`, once per batch. While editing, run only the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. Other projects' test runs share this machine. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a full run whose tree a green test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /home/max/github/superlite/.claude/worktrees/superlite-b9-importer-aliases-and-barrels/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

Today `importers` keys each JS/TS test by its relative specifiers only (`_js_specs`), resolved against the test's folder; a source matches a key equal to the source, to its stem, to its stem with `.js/.mjs/.cjs/.jsx` for `.ts/.mts/.cts/.tsx`, or to its folder for an `index` file. That lookup stays. What changes is which keys a test holds.

### 1 Aliases

A non-relative specifier resolves through the config that applies to the importing file: the nearest `tsconfig.json` in its folder or a parent folder up to the project root, else a `jsconfig.json` there. Its `paths` and `baseUrl` are read through relative `extends` (`plan_tools._ts_config`); the configs its `references` list name (a `.json` path, or a folder whose `tsconfig.json` is meant) add their `paths` patterns. Paths resolve against `baseUrl` when set, else against the folder of the config that defines `paths`. A pattern without `*` matches the specifier exactly; `pre*suf` matches a specifier that starts with `pre` and ends with `suf`. The match with the longest `pre` wins (TypeScript's rule); every substitution of that pattern, its `*` replaced, is a key. With `baseUrl` set, `<baseUrl>/<specifier>` is a key too. A config that does not parse, a package `extends` (`@tsconfig/node20`) and vite or jest alias settings are not read.
Ruling: union the nearest config's patterns with its references' (because a Vite project keeps `paths` in the `tsconfig.app.json` its root `tsconfig.json` references; cost if wrong: a test is selected for a pattern its own config does not hold).

### 2 Workspace packages

A workspace package is any `package.json` in the tree's file list (`_tree_files`: git's list, so `node_modules` stays out; a folder in `DATA_DIRS` is skipped) whose `name` is a non-empty string; a file that does not parse is skipped. A specifier equal to a name names the package entry: every string leaf of `exports` (a string, the `.` entry, or a top-level condition object), `source`, `types`, `typings`, `module` and `main`, plus `index` and `src/index`, each relative to the package folder. A specifier `<name>/<sub>` names the `exports` entry `./<sub>` (an exact key, else a key with one `*`, longest prefix first, its leaves with `*` replaced), else `<sub>` and `src/<sub>` in the package folder.
Ruling: no `workspaces` field or pnpm-workspace.yaml is read (because every named package.json in git's list is a package a test can import by name; cost if wrong: a fixture package outside `DATA_DIRS` maps a name).
Ruling: `src/index` and `src/<sub>` stand in for a build output such as `dist/index.js` (because internal packages build `src/` into `dist/`, which git does not track; cost if wrong: an extra test is selected).

### 3 Re-export chains

For every key a test holds, the tree file it resolves to (the key itself when it has a JS/TS extension; the `.js/.mjs/.cjs/.jsx` to `.ts/.mts/.cts/.tsx` swap; the key plus `.ts .tsx .mts .cts .js .jsx .mjs .cjs` in that order; then `<key>/index` plus the same) is read once per `importers` call (the shared `texts` cache), and the specifiers of its `export * from`, `export * as ns from`, `export { ... } from` and `export type { ... } from` statements (after `strip_js`) resolve as in 1 and 2, from that file. The test holds those keys too, through any number of files; each file is visited once per test, so a cycle ends. A barrel's plain `import` and an `import { a } from './a'; export { a }` pair are not followed.
Ruling: only `export ... from` statements (because following every import would select most tests for a core module; cost if wrong: the two-statement barrel form is missed).
Ruling: JS/TS only; Python keeps module-name matching and does not follow `__init__.py` re-exports (because #1783 names tsconfig, workspaces and index.ts barrels).

### 4 Docs and cost

docs/tools.md's `run_tests` importing tests row (#1589) drops its last sentence ("Aliases ... are not followed.") and names the three new routes. Cost: a project with no JS/TS candidate never builds `JsModules`; the tree list, the package list and each folder's config are read at most once per call and only on first need. Baseline on this repository (Python, median of 5): `select_affected(["skills/subagent-driven-development/scripts/testcmd.py"])` 0.373 s, `importers` 0.298 s; the lead measures the same after T2.

## Main diagram

```mermaid
flowchart LR
  SA["select_affected"] --> IMP["importers"]
  FAST["run_tests --fast SRC"] --> IMP
  IMP -->|"JS/TS test text"| SPEC["JS_SPEC specifiers"]
  SPEC --> KEYS["JsModules.keys"]
  KEYS --> TSC["nearest tsconfig/jsconfig paths"]
  KEYS --> PKG["workspace package.json names"]
  KEYS --> CL["JsModules.closure"]
  CL -->|"export ... from"| KEYS
  CL --> HITS["key -> tests"]
  HITS --> LOOKUP["source lookup (unchanged)"]
```

## File structure

- skills/subagent-driven-development/scripts/testcmd.py: `JsModules` (T1 `keys`, T2 `file_of` and `closure`), `importers` JS branch.
- tests/scripts/test_testcmd_importers_aliases_1783.py: aliases and workspace packages (T1).
- tests/scripts/test_testcmd_importers_barrels_1783.py: re-export chains (T2).
- docs/tools.md: the #1589 row (T2).

## Task graph

```mermaid
flowchart LR
  T1[aliases and workspace packages]
  T2[re-export chains and docs]
  %% taskgraph
  T1 --> T2
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 aliases and workspace packages :t1, 0, 123s
  T2 re-export chains and docs :t2, 123, 111s
```

critical path: T1 → T2 (3.9 min) · peak width 1 · predicted build 3.9 min · predicted total ≈ 10.5 min

## Package: testcmd importers

**Probe entry:** none (importers reads a project tree and `JsModules.keys` takes two arguments; the cases are named tests)

### T1 aliases and workspace packages · Complexity 5 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/testcmd.py, tests/scripts/test_testcmd_importers_aliases_1783.py
**Components:** 1
**LOC owned:** 260
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 1 Aliases, 2 Workspace packages
**Consumes:** none (existing _tree_files, strip_js, JS_SPEC, DATA_DIRS, importers, plan_tools.jsonc_loads, plan_tools._ts_config)
**Produces:** testcmd.JsModules(root: str, texts: dict[str, str] | None = None) · JsModules.keys(spec: str, importer: str) -> list[str]
  e.g. JsModules(root).keys("./a", "test/x.test.ts") -> ["test/a"]
  e.g. JsModules(root).keys("@/lib/a", "test/x.test.ts") -> ["src/lib/a"] (root tsconfig.json `{"compilerOptions": {"paths": {"@/*": ["src/*"]}}}`)
  e.g. JsModules(root).keys("@acme/utils", "apps/web/test/u.test.ts") -> ["packages/utils/dist/index.js", "packages/utils/index", "packages/utils/src/index"] (packages/utils/package.json `{"name": "@acme/utils", "main": "dist/index.js"}`)
  e.g. JsModules(root).keys("react", "test/x.test.ts") -> [] (no config, no package named react)
**Review Focus:** deep, encoding, file: `test_extends_and_jsonc`, `test_broken_configs_ignored`, `test_longest_prefix_wins`
**Test code:** tests/scripts/test_testcmd_importers_aliases_1783.py loads testcmd and builds tmp projects (no git, so `_tree_files` walks) as tests/scripts/test_testcmd_importers_1589.py does, with its `TS_CFG`. `keys` returns a sorted list without duplicates, every key `posixpath.normpath`ed and root-relative. Each case names `importers(root, [src])` results as exact dicts:
- `test_keys_examples`: the four e.g. lines, exact lists.
- `test_paths_alias_star`: tsconfig `@/*` -> `src/*`, `src/lib/a.ts`, `test/a.test.ts` holding `import { a } from "@/lib/a"`: `{"src/lib/a.ts": ["test/a.test.ts"]}`.
- `test_paths_with_base_url`: tsconfig `{"compilerOptions": {"baseUrl": "src", "paths": {"~lib/*": ["lib/*"]}}}`; `test/a.test.ts` imports `~lib/a`, `test/b.test.ts` imports `lib/b`: importers of `src/lib/a.ts` -> `["test/a.test.ts"]`, of `src/lib/b.ts` -> `["test/b.test.ts"]`.
- `test_extends_and_jsonc`: tsconfig.json `// root\n{"extends": "./config/tsconfig.base.json", /* c */ "compilerOptions": {"strict": true,},}` and config/tsconfig.base.json `{"compilerOptions": {"paths": {"#app/*": ["../src/*"]}}}`; `test/x.test.ts` imports `#app/x`: importers of `src/x.ts` -> `["test/x.test.ts"]`.
- `test_longest_prefix_wins`: paths `{"@/*": ["src/*"], "@/lib/*": ["vendor/lib/*"]}`, test imports `@/lib/a`: importers of `src/lib/a.ts` -> `[]`, of `vendor/lib/a.ts` -> `["test/a.test.ts"]`.
- `test_exact_alias_and_js_suffix`: paths `{"config": ["src/config/index.ts"], "#u/*": ["src/u/*"]}`, test imports `config` and `#u/a.js`: importers of `src/config/index.ts` and of `src/u/a.ts` each -> `["test/a.test.ts"]`.
- `test_nearest_config_and_references`: root tsconfig.json paths `{"@/*": ["other/*"]}`; apps/web/tsconfig.json `{"files": [], "references": [{"path": "./tsconfig.app.json"}]}`; apps/web/tsconfig.app.json paths `{"@/*": ["./src/*"]}`; `apps/web/test/a.test.ts` imports `@/a`: importers of `apps/web/src/a.ts` -> `["apps/web/test/a.test.ts"]`, of `other/a.ts` -> `[]`.
- `test_jsconfig_paths`: jsconfig.json paths `{"@/*": ["src/*"]}`, `test/a.test.js` imports `@/a`: importers of `src/a.js` -> `["test/a.test.js"]`.
- `test_broken_configs_ignored`: tsconfig.json holds `{`, packages/bad/package.json holds `not json`; `test/a.test.ts` imports `../src/a`: importers of `src/a.ts` -> `["test/a.test.ts"]`, no exception.
- `test_workspace_package_entry`: packages/utils/package.json `{"name": "@acme/utils", "main": "dist/index.js"}`, packages/utils/src/index.ts, packages/utils/src/fmt.ts; `apps/web/test/u.test.ts` imports `@acme/utils`, `apps/web/test/fmt.test.ts` imports `@acme/utils/fmt`: importers of `packages/utils/src/index.ts` -> `["apps/web/test/u.test.ts"]`, of `packages/utils/src/fmt.ts` -> `["apps/web/test/fmt.test.ts"]`.
- `test_workspace_exports_map`: packages/ui/package.json `{"name": "@acme/ui", "exports": {".": {"types": "./src/main.ts", "default": "./dist/main.js"}, "./button": "./src/button/Button.tsx", "./icons/*": "./src/icons/*.tsx"}}`; one test imports `@acme/ui`, `@acme/ui/button` and `@acme/ui/icons/star`: importers of `packages/ui/src/main.ts`, `packages/ui/src/button/Button.tsx` and `packages/ui/src/icons/star.tsx` each -> that test.
- `test_fixture_package_json_skipped`: test/fixtures/pkg/package.json `{"name": "fx", "main": "index.js"}` and test/fixtures/pkg/index.js; a test imports `fx`: `JsModules(root).keys("fx", "test/a.test.ts") == []`.
**Steps:** 1 write the tests, 2 run: FAIL, 3 implement `JsModules` and switch the JS branch of `importers` to `keys` for every `JS_SPEC` specifier (after the `?`/`#` cut), 4 run the new file plus test_testcmd_importers_1589.py and test_testcmd_affected_847.py: PASS
**Notes:** `JsModules` reads the tree list, the package list and each folder's config lazily, at most once per instance. `importers` builds one instance only when a JS/TS candidate exists. Remove `_js_specs` when `importers` no longer calls it (grep shows no other caller). `importer` is root-relative; a relative specifier resolves against its folder exactly as `_js_specs` did, and a specifier starting with `/` gives no key.

### T2 re-export chains and docs · Complexity 4 (O-1) · Est. context 42k
**Owns:** skills/subagent-driven-development/scripts/testcmd.py, tests/scripts/test_testcmd_importers_barrels_1783.py, docs/tools.md
**Components:** 1
**LOC owned:** 170
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 3 Re-export chains, 4 Docs and cost
**Consumes:** JsModules.keys(spec: str, importer: str) -> list[str] (T1) · testcmd.JsModules(root: str, texts: dict[str, str] | None = None) (T1)
**Produces:** JsModules.file_of(key: str) -> str | None · JsModules.closure(keys: set[str]) -> set[str]
  e.g. JsModules(root).file_of("src/lib") -> "src/lib/index.ts" (tree holds src/lib/index.ts)
  e.g. JsModules(root).file_of("src/u/a.js") -> "src/u/a.ts"
  e.g. JsModules(root).closure({"src/lib"}) -> {"src/lib", "src/lib/a", "src/lib/b"} (src/lib/index.ts holds `export * from './a'` and `export { b } from "./b"`)
**Review Focus:** deep, state: `test_reexport_cycle_terminates`, `test_plain_import_in_barrel_not_followed`, `test_barrel_read_once`
**Test code:** tests/scripts/test_testcmd_importers_barrels_1783.py, same setup as T1's file:
- `test_closure_examples`: the three e.g. lines, exact values.
- `test_barrel_export_star`: src/lib/index.ts `export * from './a'\nexport { b } from "./b"\n`, src/lib/a.ts, src/lib/b.ts; `test/lib.test.ts` holds `import { a } from '../src/lib'`: importers of `src/lib/a.ts`, `src/lib/b.ts` and `src/lib/index.ts` each -> `["test/lib.test.ts"]`.
- `test_chain_two_levels_and_forms`: src/index.ts `export * as lib from './lib'`; src/lib/index.ts `export type { T } from './types'\nexport {\n  c,\n} from './c.js'\n`; src/lib/types.ts, src/lib/c.ts; the test imports `../src`: importers of `src/lib/types.ts` and `src/lib/c.ts` each -> `["test/lib.test.ts"]`.
- `test_plain_import_in_barrel_not_followed`: src/lib/index.ts `import { a } from './a'\nexport { a }\nimport { z } from './z'\nexport const y = z\n`: importers of `src/lib/a.ts` and `src/lib/z.ts` -> `[]`.
- `test_reexport_cycle_terminates`: src/a/index.ts `export * from '../b'`; src/b/index.ts `export * from '../a'\nexport * from './leaf'`; src/b/leaf.ts; the test imports `../src/a`: importers of `src/b/leaf.ts` -> `["test/lib.test.ts"]`.
- `test_barrel_through_alias_and_workspace`: packages/core/package.json `{"name": "@acme/core", "main": "src/index.ts"}`; packages/core/tsconfig.json paths `{"@core/*": ["./src/*"]}`; packages/core/src/index.ts `export * from '@core/util'`; packages/core/src/util.ts; `apps/web/test/c.test.ts` imports `@acme/core`: importers of `packages/core/src/util.ts` -> `["apps/web/test/c.test.ts"]`.
- `test_commented_and_string_reexports_ignored`: src/lib/index.ts `// export * from './x'\nconst s = "export * from './y'"\n`: importers of `src/lib/x.ts` and `src/lib/y.ts` -> `[]`.
- `test_deleted_member_still_maps`: src/lib/index.ts `export * from './gone'`, no src/lib/gone.ts: importers of `src/lib/gone.ts` -> `["test/lib.test.ts"]`.
- `test_affected_import_reason_for_barrel_member`: src/lib/index.ts `export * from './parser'`, src/lib/parser.ts; `test/lib.test.ts` holds `import { run } from '../src/lib'` and no word `parser`: `select_affected(root, ["src/lib/parser.ts"])["reasons"] == {"test/lib.test.ts": "import"}`.
- `test_barrel_read_once`: after `importers(root, ["src/lib/a.ts"], cands, texts)` with `texts = {}`, `"src/lib/index.ts" in texts`; a second `JsModules(root, texts).closure({"src/lib"})` with `Path.read_text` monkeypatched to raise still returns `{"src/lib", "src/lib/a", "src/lib/b"}`.
**Steps:** 1 write the tests, 2 run: FAIL, 3 implement `file_of` and `closure`, have `importers` index each test's `closure` of its keys, 4 update the docs/tools.md row, 5 run the new file plus T1's file, test_testcmd_importers_1589.py and test_testcmd_affected_847.py: PASS
**Notes:** the re-export regex runs on `strip_js` text and takes `export` + optional `type` + (`*`, `* as <name>` or `{ ... }`) + `from` + a quoted specifier; `{ ... }` may span lines. `closure` memoizes each file's re-export keys on the instance, so `importers` reads a barrel once for all tests. The docs/tools.md row (`run_tests` importing tests (#1589)) keeps its text up to its last sentence and replaces that sentence with: aliases (the nearest tsconfig.json or jsconfig.json `paths` and `baseUrl`, through relative `extends` and its `references`), workspace package names (a named package.json: its entry fields and `exports`, else `index`, `src/index`, `<sub>`, `src/<sub>`) and `export ... from` re-export chains are followed for JS/TS; a barrel's plain imports and Python `__init__.py` re-exports are not.

## Review Focus

Package testcmd importers: library / resolver. Categories: deep (extends chains, re-export cycles), encoding (JSONC comments, trailing commas, BOM through `_ts_config`'s utf-8-sig), file (missing or broken configs and manifests), state (the per-call caches). Specific risks: a cycle that recurses without end; a broken config that raises and loses today's relative matches; a Python project that pays for JS work.

## Self-review

Covers: 1 and 2 in T1, 3 and 4 in T2. No placeholders. T2 consumes T1's exact names. T1 and T2 share testcmd.py, so the edge orders them. No running-app check: no UI.
