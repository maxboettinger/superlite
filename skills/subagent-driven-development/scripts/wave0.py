#!/usr/bin/env python3
"""Build the Wave 0 (skeleton) brief from the plan alone; the coordinator authors nothing.

    wave0.py --plan PLAN [--out .superlite/briefs/wave0.md]

Writes `.superlite/briefs/wave0.md` (+ `wave0.json`: task id and owned paths) and prints the exact
Agent call line for superlite:implementer-haiku. The brief holds: the plan's Global constraints and
stack lines, the language facts the plan states (or the rule to infer them from the repo's marker
files), the Wave 0 task's Owns (the plan's own mechanical skeleton task, else a synthesized T0),
a language-neutral YAML stub spec from every task's Produces lines, and the done criteria.
Nothing here assumes a language. Stdlib only.
"""
from __future__ import annotations
import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package
from superlite.core import plan as core_plan  # noqa: E402
from superlite.core import git as core_git  # noqa: E402

SUPERLITE = Path(__file__).resolve().parents[3]  # plugin root
MANIFESTS = ("package.json", "pyproject.toml", "go.mod", "Cargo.toml", "Makefile", "pom.xml", "build.gradle", "Gemfile")
TEST_PATH = re.compile(r"(^|/)(tests?|__tests__)/|\.(test|spec)\.|(^|/)test_")
# Lockfile -> the command that installs from it, in the order the first match wins (#141); nothing is copied or installed globally.
LOCKFILES = [("uv.lock", "uv sync"), ("package-lock.json", "npm ci"), ("pnpm-lock.yaml", "pnpm install --frozen-lockfile"),
             ("bun.lock", "bun install --frozen-lockfile"), ("bun.lockb", "bun install --frozen-lockfile"),
             ("yarn.lock", "yarn install --frozen-lockfile")]
SKELETON = re.compile(r"wave\s*0|skeleton|scaffold|bootstrap", re.I)
LANGS = [("TypeScript", r"typescript|\btsc\b|\.tsx?\b"), ("JavaScript", r"javascript|\bnode(?:\.js)?\b|\.m?jsx?\b"),
         ("Python", r"python|pyproject|pytest|\.py\b"), ("Go", r"\bgolang\b|\bgo\.mod\b|\.go\b"),
         ("Rust", r"\brust\b|cargo|\.rs\b"), ("C#", r"c#|(?<!\w)\.net\b|\bdotnet\b|csproj|\.cs\b"), ("Java", r"\bjava\b|\.java\b"),
         ("Ruby", r"\bruby\b|\.rb\b"), ("Swift", r"\bswift\b|\.swift\b|xcodebuild|xcodeproj"),
         ("Kotlin", r"\bkotlin\b|\.kts?\b"), ("PHP", r"\bphp\b|composer\.json|\.php\b")]
# `sl testcmd` language id -> display name
PRETTY = {"python": "Python", "typescript": "TypeScript", "javascript": "JavaScript", "go": "Go", "rust": "Rust", "swift": "Swift",
          "csharp": "C#", "kotlin": "Kotlin", "php": "PHP", "java": "Java", "ruby": "Ruby"}
# Root-level and glob paths a synthesized T0 owns (commit_task matches `*` patterns; files another task owns are left alone).
SYNTH_OWNS = ["package.json", "package-lock.json", "tsconfig*.json", "pyproject.toml", "uv.lock", "go.mod", "go.sum", "Cargo.toml",
              "Cargo.lock", "Makefile", "*.csproj", "*.sln", "pom.xml", "build.gradle", "Gemfile", ".gitignore",
              "jest.config.*", "vitest.config.*", "pytest.ini", "tox.ini", "conftest.py", ".eslintrc*",
              "**/__init__.py", "**/errors.*", "**/types.*", "**/models.*"]


def bootstrap_lock(root: Path) -> tuple[str, str] | None:
    """(lockfile, command) for a linked worktree `root` that holds a known lockfile, else None."""
    if not core_git.is_linked(root):
        return None
    return next(((lock, cmd) for lock, cmd in LOCKFILES if (Path(root) / lock).is_file()), None)


def bootstrap_command(root: Path) -> str | None:
    """The install command for the lockfile in a linked worktree (`uv sync`), None in a main checkout or without a lockfile."""
    found = bootstrap_lock(root)
    return found[1] if found else None


def sl_dir(plan_path: str) -> Path:
    return core_plan.stable_root(plan_path) / ".superlite"


def is_wave0(task: core_plan.Task) -> bool:
    if task.field_text("kind").strip().lower() != "mechanical":
        return False
    owns = task.owns
    return bool(SKELETON.search(task.heading + " " + task.title)
                or any(o.rsplit("/", 1)[-1] in MANIFESTS for o in owns))


def find_wave0(plan: core_plan.Plan) -> core_plan.Task | None:
    for t in plan.tasks:
        if is_wave0(t):
            return t
    return None


def constraint_lines(plan: core_plan.Plan) -> list[str]:
    """Global constraints, Tech stack and Architecture lines as the plan states them, plus a `## Global constraints` section."""
    out: list[str] = []
    in_sec, bullets = False, False
    for ln in plan.lines:
        if bullets and re.match(r"^\s*[-*]\s+\S", ln):  # a bullet under a label line is part of it
            out.append(ln.rstrip())
            continue
        bullets = False
        if re.match(r"^#{1,4}\s+global constraints", ln, re.I):
            in_sec = True
            continue
        if in_sec and re.match(r"^#{1,4}\s", ln):
            in_sec = False
        if in_sec or re.match(r"^(?:\*\*)?(?:Global constraints|Tech stack|Architecture|Stack|Language)\b", ln, re.I):
            if ln.strip():
                out.append(ln.rstrip())
                bullets = not in_sec
        if ln.startswith("```mermaid") or re.match(r"^###\s+T\d+", ln):  # constraints precede the diagram and tasks
            if out:
                break
    return out


def resolved_language(root: Path | None) -> str:
    """The language `sl testcmd` resolves for `root` (config file or marker files), "" when none."""
    if root is None:
        return ""
    try:
        import testcmd
        found: dict[str, Any] | None = testcmd.resolve(root)
    except Exception:  # an unreadable root never stops the brief
        return ""
    lang: str = ((found or {}).get("language") or "").strip()
    return "" if lang.lower() == "unknown" else lang


def language_facts(lines: list[str], plan: core_plan.Plan, root: Path | None = None) -> str:
    lang = resolved_language(root)
    if lang:  # the repo's own resolved language names it alone
        return (f"The project's language: {PRETTY.get(lang.lower(), lang)} (its resolved test command, `sl testcmd`). "
                "Use the tooling the plan's constraints name; where they are silent, "
                "use the project's own declared tooling found in the repo (package.json, go.mod, Cargo.toml, pyproject.toml, "
                "*.csproj, Makefile).")
    stated = " ".join(lines)
    if not stated.strip():
        stated = " ".join(plan.lines[:40])
    names = [n for n, rx in LANGS if re.search(rx, stated, re.I)]
    if names:
        return ("The plan names: " + ", ".join(names) + ". Use the tooling the plan's constraints name; where they are silent, "
                "use the project's own declared tooling found in the repo (package.json, go.mod, Cargo.toml, pyproject.toml, "
                "*.csproj, Makefile).")
    return ("The plan and SPEC name no language. Infer it from the repo's marker files and the project's own declared tooling "
            "(package.json, go.mod, Cargo.toml, pyproject.toml, *.csproj, Makefile) and the file extensions the tasks' Owns lines use. "
            "Do not assume Python.")


def raw_items(task: core_plan.Task, name: str) -> list[str]:
    """A task field's items as the plan writes them: split on ` · `, bullet marks dropped, backticks kept (balanced)."""
    out: list[str] = []
    for raw in task.fields.get(name, []):
        for part in re.split(r"\s+·\s+", raw.strip()):
            part = part.lstrip("-* ").strip()
            if part:
                out.append(part)
    return out


def raw_examples(task: core_plan.Task) -> list[str]:
    return [x.strip() for x in task.fields.get("e.g.", []) if x.strip()]


def quote(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)  # JSON strings are valid YAML


def seam_names(plan: core_plan.Plan) -> set[str]:
    """Names (full and last segment) of every Consumes item: the cross-task seams that need a stub."""
    names: set[str] = set()
    for t in plan.tasks:
        for it in t.consumes:
            sig = core_plan.parse_signature(it)
            if sig:
                names.update((sig["name"], sig["name"].rsplit(".", 1)[-1]))
            names.add(core_plan.strip_ticks(it))
    return names


def stub_items(task: core_plan.Task, seams: set[str]) -> list[str]:
    """The task's Produces items another task consumes, as the plan writes them (backticks kept)."""
    return [it for it in raw_items(task, "produces")
            if core_plan.strip_ticks(it) in seams or ((core_plan.parse_signature(it) or {}).get("name") in seams)]


def exists_under(root: Path | None, path: str) -> bool:
    """A plain path (no `*`, no trailing `/`) that is a file under `root`; nothing exists without a root."""
    if root is None or "*" in path or path.endswith("/"):
        return False
    return (Path(root) / path).is_file()


def stub_picks(plan: core_plan.Plan, root: Path | None = None) -> list[tuple[core_plan.Task, list[str], list[str]]]:
    """(task, consumed Produces items, files to stub) per task that needs a stub: at least one signature item and one
    non-test Owns file that does not exist yet."""
    out: list[tuple[core_plan.Task, list[str], list[str]]] = []
    seams = seam_names(plan)
    for t in plan.tasks:
        items = stub_items(t, seams)
        files = [o for o in t.owns if not TEST_PATH.search(o) and not exists_under(root, o)]
        if files and any(core_plan.parse_signature(it) for it in items):
            out.append((t, items, files))
    return out


def stubbed_ids(plan: core_plan.Plan, root: Path | None = None) -> set[str]:
    """Ids of the tasks Wave 0 stubs: none when the plan header says `**Wave0:** none`, else the `stub_picks` tasks
    that have a file in the run's Wave 0 record `stubs` list (all of them when there is no usable record)."""
    if plan.header_wave0_off():
        return set()
    rec = pending_info(str(plan.path)) if getattr(plan, "path", None) else None
    listed = rec.get("stubs") if rec else None
    picks = stub_picks(plan, root)
    if not isinstance(listed, list):
        return {t.id for t, _, _ in picks}
    return {t.id for t, _, files in picks if any(f in listed for f in files)}


def stub_files(plan: core_plan.Plan, root: Path | None = None) -> list[str]:
    """Non-test files of every task that needs a stub, in plan order, deduped."""
    out: list[str] = []
    for _, _, files in stub_picks(plan, root):
        out += [f for f in files if f not in out]
    return out


def wait_tasks(plan: core_plan.Plan, stubs: list[str], wid: str) -> list[str]:
    """Ids of the tasks (not `wid`) that own a stub file: they wait until T0 commits."""
    from superlite.core import git as core_git
    return [t.id for t in plan.tasks if t.id != wid and any(core_git.owns_match(f, t.owns) for f in stubs)]


def stub_spec(plan: core_plan.Plan, root: Path | None = None) -> str:
    """Language-neutral YAML: per producing task, its files and the signatures another task consumes."""
    out = ["tasks:"]
    for t, items, files in stub_picks(plan, root):
        out.append(f"  - id: {t.id}")
        out.append(f"    contract: {quote(t.title or t.id)}")
        out.append(f"    files: [{', '.join(quote(o) for o in files)}]")
        out.append("    produces:")
        for it in items:
            sig = core_plan.parse_signature(it)
            if not sig:  # no full signature: nothing to stub
                out.append(f"      - {{no_stub: {quote(it)}}}")
                continue
            params = [p.strip() for p in core_plan.split_top_level(sig["args"]) if p.strip()]
            out.append(f"      - name: {quote(sig['name'])}")
            out.append(f"        params: [{', '.join(quote(p) for p in params)}]")
            out.append(f"        returns: {quote(sig['ret'] or '')}")
        if raw_examples(t):  # the plan's hand-built examples: what the producer returns
            out.append("    examples:")
            out += [f"      - {quote(ex)}" for ex in raw_examples(t)]
    return "\n".join(out) + "\n"


OWNS_SYNTH = ("manifest, package/module initialisers, test-runner config, shared error and data types "
              "(only the files the stub spec below needs to import)")


def build_brief(plan: core_plan.Plan, plan_path: str, task: core_plan.Task | None, tid: str) -> str:
    root = core_plan.stable_root(plan_path)
    lines = constraint_lines(plan)
    if task is not None:
        owns_txt = "The plan's own Wave 0 task, verbatim:\n\n" + task.text.strip() + "\n"
    else:
        owns_txt = (f"The plan has no Wave 0 task, so you own: {OWNS_SYNTH}. Project manifest, package/module "
                    "initialisers, test-runner config, and one file of shared error/data types per source directory the stub spec names.\n")
    found = bootstrap_lock(core_plan.stable_root(plan_path))  # the plan's root, when it is a linked worktree
    boot = f"Bootstrap: run `{found[1]}` in the worktree before anything else (lockfile {found[0]}).\n\n" if found else ""
    return f"""# {tid}: Wave 0 skeleton

You are {tid}, a one-off skeleton task. This message is your whole task, not the shared plan: do not reply READY. Plan: `{plan_path}`. Edit only the files you own.

{boot}## Global constraints and stack (as the plan states them)

{chr(10).join(lines) if lines else "(the plan states none)"}

## Language and layout

{language_facts(lines, plan, root)}

## What you own

{owns_txt}
## Stub spec (language-neutral)

Write one stub per `produces` item below that has a `name` (a `no_stub` item has no full signature: write nothing for it; only the signatures another task consumes; an empty list means no stubs) in the project's own language, in the files listed, with exactly these names, parameters and return types (map the types to the language). Each stub fails with a clear not-implemented error naming its task id (never returns a plausible value). Keep it to signatures: no logic. Everything you need is in this brief: read no SPEC or plan section, search nothing, and create the files in as few tool calls as you can. If a listed file already exists, an implementer is building it: leave it untouched, never overwrite.

```yaml
{stub_spec(plan, root)}```

## Done when

1. The project installs (the manifest is valid and dependencies resolve with the project's own tool).
2. Check the stubs, not the suite: run the fastest import or compile check the language has on the files you wrote (Python: `python -m py_compile` plus an import of each module; TypeScript: `tsc --noEmit`; Go: `go build ./...`; Rust: `cargo check`). It takes seconds; never run the test suite or `run_tests`.
3. Run `"$SL" testcmd` (it resolves the test command and runs nothing). It prints a command: run_tests already detects the stack, so never create, change or narrow `.superlite/test-cmd.json`. It prints null: write `.superlite/test-cmd.json`: `{{"language","test","test_file","junit","setup"}}` (JSON; `test` runs everything, `test_file` takes `{{files}}`, `junit` is the report path or `{{junit}}` for the one run_tests supplies, `setup` installs dependencies). When the package root is neither the repository root nor `src/`, add `"pythonpath": ["<repo-relative dir>", ...]` so every check can import it. Run `"$SL" testcmd` again: it must print your command.
4. Never run `git add`, `commit`, `switch` or `checkout`; the coordinator runs `"$SL" commit_task {tid} --plan PLAN`.

Reply in at most 200 words: Status (DONE, DONE_WITH_CONCERNS, NEEDS_CONTEXT or BLOCKED), files changed (paths only), test or build command and its result line, concerns.
"""


def synth_info(plan_path: str) -> dict[str, Any] | None:
    """{"id", "title", "owns"} of a synthesized T0 recorded by `wave0`, else None."""
    f = sl_dir(plan_path) / "briefs" / "wave0.json"
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if d.get("synthetic") else None


def pending_info(plan_path: str) -> dict[str, Any] | None:
    """The `wave0.json` record `wave0` wrote (a synthesized T0 or the plan's own Wave 0 task, with `id`), else None."""
    f = sl_dir(plan_path) / "briefs" / "wave0.json"
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and isinstance(d.get("id"), str) else None


def agent_line(brief: Path, tid: str) -> str:
    sl = (SUPERLITE / "skills" / "subagent-driven-development" / "scripts" / "sl").as_posix()
    prompt = (f"Your sl command is `{sl}`; type that absolute path in every command (on Permission denied, prefix bash to it). This message is your whole task, not the shared plan: do not reply READY. "
              f"Read {brief.as_posix()} and do it. Reply in the implementer report format.")
    return f'Agent(subagent_type="superlite:implementer-haiku", description="{tid} Wave 0 skeleton", prompt={json.dumps(prompt)})'


def write_brief(plan_path: str, out_path: str | None = None) -> tuple[str, str, core_plan.Task | None, Path]:
    """Write the brief and its json; (agent line, task id, plan task or None, brief path)."""
    plan = core_plan.Plan.load(plan_path)
    task = find_wave0(plan)
    tid = task.id if task else "T0"
    out = Path(out_path) if out_path else sl_dir(plan_path) / "briefs" / "wave0.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(build_brief(plan, plan_path, task, tid), encoding="utf-8", newline="\n")
    stubs = stub_files(plan, core_plan.stable_root(plan_path))
    meta = {"id": tid, "synthetic": task is None, "title": "Wave 0 skeleton", "owns": SYNTH_OWNS if task is None else task.owns,
            "stubs": stubs, "wait": wait_tasks(plan, stubs, tid)}
    out.with_suffix(".json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return agent_line(out.resolve(), tid), tid, task, out


def main(argv: Sequence[str] | None = None) -> int:
    t0 = time.perf_counter()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--plan", required=True)
    ap.add_argument("--out", help="brief path (default .superlite/briefs/wave0.md next to the plan's root)")
    a = ap.parse_args(argv)
    import orchestrator
    blocked = orchestrator.require(a.plan, "wave0")  # human mode waits for approval
    if blocked:
        return blocked
    try:
        line, tid, task, out = write_brief(a.plan, a.out)
    except (core_plan.PlanError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(line)
    print(f"wave0: {tid} brief {out.as_posix()} ({'plan task' if task else 'synthesized'}) in {(time.perf_counter() - t0) * 1000:.0f} ms")
    return 0


if __name__ == "__main__":
    sys.exit(main())
