"""Plan lint import origin: a dotted signature type is one type (#1317); the TypeScript IMPORT check warns only on a clear, unreachable origin (#1318)."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
_spec = importlib.util.spec_from_file_location("plan_tools", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "plan_tools.py")
plan_tools = importlib.util.module_from_spec(_spec)
sys.modules["plan_tools"] = plan_tools
_spec.loader.exec_module(plan_tools)

PLAN = '''# Plan
**Goal:** test.

### T1 producer · Complexity 3 (O-1) · Est. context 40k
**Owns:** {t1}
**Produces:** {item}
**Consumes:** none

### T2 consumer · Complexity 3 (O-1) · Est. context 40k
**Owns:** {t2}
**Produces:** Model()
**Consumes:** {item} (T1)
'''
SWIFT_MANIFEST = '''// swift-tools-version: 5.9
import PackageDescription
let package = Package(
    name: "Kit",
    targets: [
        .target(name: "Core"),
        .target(name: "Lake"),
        .target(name: "Features", dependencies: ["Core"]),
    ]
)
'''
TS_ITEM = "run(ctx: Context) -> string"
CORE_DECL = "export type Context = { id: string }\n"
TS_WARN = (f"WARNING: IMPORT: T2 consumes {TS_ITEM} from T1, but Context is declared in @shop/core, "
           "which package @shop/web may not import (packages/web/package.json) dependencies: @shop/api")


def write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def plan_in(root: Path, t1: str, t2: str, item: str):
    write(root / "plan.md", PLAN.format(t1=t1, t2=t2, item=item))
    return plan_tools.Plan.load(str(root / "plan.md"))


def pkg(root: Path, rel: str, name: str, **extra) -> None:
    write(root / rel / "package.json", json.dumps({"name": name, **extra}))


def swift_kit(root: Path, item: str):
    write(root / "Packages/Kit/Package.swift", SWIFT_MANIFEST)
    write(root / "Packages/Kit/Sources/Core/Ticker.swift", "public struct Ticker {}\n")
    write(root / "Packages/Kit/Sources/Features/Runner.swift", "")
    write(root / "Packages/Kit/Sources/Lake/Context.swift", "public struct Context {}\n")
    return plan_in(root, "Packages/Kit/Sources/Core/Ticker.swift", "Packages/Kit/Sources/Features/Runner.swift", item)


def ts_three(root: Path, api: str = "", web: str = ""):
    """@shop/web depends on @shop/api only; @shop/core declares Context."""
    pkg(root, "packages/core", "@shop/core")
    pkg(root, "packages/api", "@shop/api")
    pkg(root, "packages/web", "@shop/web", dependencies={"@shop/api": "*"})
    write(root / "packages/core/src/context.ts", CORE_DECL)
    write(root / "packages/api/src/index.ts", api)
    write(root / "packages/web/src/page.tsx", web)
    return plan_in(root, "packages/api/src/run.ts", "packages/web/src/page.tsx", TS_ITEM)


def test_signature_types_dotted():
    f = plan_tools.signature_types
    assert f({"args": "font: Font.Context", "ret": "Outer.Inner.Leaf"}) == ["Font", "Outer"]
    assert f({"args": "p: os.PathLike, u: models.User.Kind", "ret": "list[Font.Context]"}) == ["PathLike", "User", "Font"]
    assert f({"args": "x: Dict[str, Card]", "ret": "React.FC<Props>"}) == ["Dict", "Card", "React", "Props"]
    assert f(plan_tools.parse_signature("run(x: int) -> str")) == []


def test_swift_dotted_type_no_import_warning(tmp_path):
    plan = swift_kit(tmp_path, "render(font: Font.Context) -> Ticker")
    assert plan_tools.swift_import_issues(plan, tmp_path) == []


def test_swift_bare_type_still_warns(tmp_path):
    warns = plan_tools.swift_import_issues(swift_kit(tmp_path, "render(ctx: Context) -> Ticker"), tmp_path)
    assert len(warns) == 1 and "Context is declared in Lake" in warns[0]


def test_types_dotted_name_not_flagged(tmp_path):
    write(tmp_path / "plan.md", '''# Plan
**Goal:** test.

### T1 declares · Complexity 3 (O-1) · Est. context 40k
**Owns:** a.py
**Produces:** Context()
**Consumes:** none

### T2 unrelated · Complexity 3 (O-1) · Est. context 40k
**Owns:** b.py
**Produces:** f(c: Font.Context) -> int
**Consumes:** none
''')
    plan = plan_tools.Plan.load(str(tmp_path / "plan.md"))
    issues = plan_tools.types_issues(plan, {"T1": [], "T2": []}, None)
    assert [str(i) for i in issues if "Context" in str(i)] == []


def test_ts_reexport_through_dependency_no_warning(tmp_path):
    plan = ts_three(tmp_path, api="export type { Context } from 'hono'\n")
    assert plan_tools.ts_import_issues(plan, tmp_path) == []


def test_ts_unreachable_unique_origin_still_warns(tmp_path):
    assert plan_tools.ts_import_issues(ts_three(tmp_path), tmp_path) == [TS_WARN]


@pytest.mark.parametrize("line, expected", [
    ("import type { Context } from 'hono'\n", []),
    ("import type { Context } from './ctx'\n", []),
    ("import type { Context } from '@shop/api'\n", []),
    ("import D, {\n  A as Context,\n} from \"../ctx\"\n", []),
    ("import { Context } from '@shop/core'\n", [TS_WARN]),
    ("import { Context as Other } from 'hono'\n", [TS_WARN]),
    ("// import { Context } from 'hono'\n", [TS_WARN]),
])
def test_ts_consumer_import_resolves_origin(tmp_path, line, expected):
    assert plan_tools.ts_import_issues(ts_three(tmp_path, web=line), tmp_path) == expected


def test_ts_ambiguous_origin_no_warning(tmp_path):
    plan = ts_three(tmp_path)
    for name in ("core", "util"):
        pkg(tmp_path, f"packages/{name}", f"@shop/{name}")
        write(tmp_path / f"packages/{name}/src/context.ts", "export interface Context {}\n")
    assert plan_tools.ts_import_issues(plan, tmp_path) == []


@pytest.mark.parametrize("api, expected", [
    ("export * from '@shop/core'\n", []),
    ("export { Ctx as Context } from 'hono'\n", []),
    ("export * from './local'\n", [TS_WARN]),
    ("export { Context as Other } from 'hono'\n", [TS_WARN]),
])
def test_ts_star_reexport_of_declaring_package(tmp_path, api, expected):
    assert plan_tools.ts_import_issues(ts_three(tmp_path, api=api), tmp_path) == expected
